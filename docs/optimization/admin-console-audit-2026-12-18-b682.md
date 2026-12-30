# b682：可插拔消息队列 M1–M3（`[mq]` 配置契约 + 事务型 outbox/dispatcher + Redis Stream 真实驱动）

> 日期：2026-12-30　基线：root `0be5f98`／axum `bfa492d`／vue `01693161`
> 路线图：`docs/optimization/message-queue-roadmap-2026-12-25.md`（b681）

## 1. 选型与方案比较

b681 综合建议的下一批本地代码首选是 **R1 MQ M1–M2**。核查发现：若只落 M1+M2 而把 M3 留到下一轮，则运行期允许 provider 只有 `off`（路线图明确“仅已实现驱动可选、不暴露假 provider”），配置看似可配却没有真实可用实现，容易沦为“只有空骨架”的半成品。因此本轮把 **M1 配置契约 + M2 持久化 outbox/dispatcher + M3 Redis Stream 真实驱动** 合并为一次可验收的纵向闭环（仍默认 `off`，零新依赖）。

| 方案 | 说明 | 取舍 |
| --- | --- | --- |
| A. 只做 M1+M2，provider 仅 `off` | 不新增 Redis Stream | 不能满足“可配置选择真实实现”，`redis_stream` 不能暴露，验收只有关态，产不出端到端证据；弃选 |
| B. M1+M2+M3 纵向闭环（采用） | `[mq].provider` 取值 off / redis_stream；同事务 outbox；真实 `XADD`；默认 off | 复用现有 `redis` 1.3 + `build_redis_client`，不新增依赖/不改默认部署；非法/未实现 provider（rabbitmq/kafka/nats）严格拒启，不造假分支；真实 Redis 可本机验证 |
| C. 先做 R2 WS 指标 | 小体量低风险 | 与批注要求的“MQ 进路线图后落地”顺序不一致；R2 仍保留为下一项 |
| D. 直接把租户事件 fire-and-forget 发 MQ | 不改事务 | 业务提交/回滚与投递状态不一致，会丢事件；弃选 |

## 2. 落地内容

### 2.1 M1 配置契约（`stepby-axum/src/config/settings.rs`、`config/config.toml.example`、`config_schema.rs`、`initialize/helpers.rs`）

- 新增 `MqConfig`（`provider`、`topic_prefix`、`max_attempts`、`batch_size`、`lease_secs`、`poll_interval_ms`、`[mq.redis_stream] stream/max_len`），`MqProvider` 枚举只有 `Off` 与 `RedisStream` 两个已实现档位；默认 `off`：不建连、不启 worker、不写 outbox。
- `MqProvider::parse_strict`：`off` / `redis_stream` 以外（含空串、`rabbitmq`/`kafka`/`nats` 等未实现 provider）一律返回 `Err`；`validate_secrets` 末尾调用 `MqConfig::validate_self`，对非法枚举、参数越界、缺/占位 Redis URL、非 redis(s) 协议、TLS 配置冲突 **启动 fail-closed 拒绝并点名字段**。broker 暂时不可达不阻断启动（后台 dispatcher 重试 + 指标暴露积压）。
- 配置示例与 `config_schema.rs`（由 `scripts/config_parity_scan.py --emit-schema` 重生成，新增 8 条 `mq.*` 已知路径，总 234 条）；`init_mq_output` 启动打印有效姿态（不打印连接串/凭据）。

### 2.2 M2 事务型 outbox + dispatcher（迁移/实体/服务/租户事务/指标）

- **表结构与迁移**：新增 `sys_event_outbox`（`id`、`event_id` 唯一、`tenant_id`、`event_type`、`payload`、`status ∈ pending/published/dead`、`attempts`、`next_retry_at`、`lease_owner`、`lease_until`、`last_error`、`created_at`、`published_at`）与三索引；迁移 `m20261230_000001_event_outbox` 已登记 `migration/src/{migrations/mod.rs,lib.rs}`；启动兜底 `initialize::schema::ensure_event_outbox_table`（三方言 `CREATE TABLE IF NOT EXISTS` + `ensure_index_ddl` 幂等建索引）已接 `initialize/mod.rs`、`initialize/tests.rs` harness 与兜底清单，双写等价。
- **同事务入队**：`SysTenantService` 新增可选 `mq` 句柄（`with_mq`，默认 `None` 等价 off），在 `add` / `change_status` / `remove` / `restore` 的**业务事务闭包内**调用 `MqService::enqueue_envelope_conn`；`provider = off` 时显式 `Ok(false)` 零 SQL，启用时 INSERT 与业务写共用同一 `txn`，回滚共沉（单测 `transaction_rollback_also_rolls_back_outbox` 验证）。`change_status` 同时把状态 CAS、停用 PAT 吊销与事件入队收进同一事务：CAS 落败（并发方已完成同一跃迁）不写审计/事件也不重复吊销，状态相反则 409（保持原语义）。
- **dispatcher 与状态机**（`src/service/mq_service.rs`）：`MessageQueuePublisher` 端口 + `RedisStreamPublisher` 真实驱动；候选行查询后逐行以 `lease_owner`/`lease_until` CAS 领取（多实例不重复领取，租约到期可接管）；投递成功按 `lease_owner` 条件写回 `published`（`attempts+1`、`published_at`、清租约/错误），失败按指数退避 `5s→…→300s` 重排，达到 `max_attempts` 进入 `dead` 并保留 `last_error`；线消息保留既有信封四字段并追加顶层 `id` / `attempt` / `topic`（下游按 `id` 幂等）。`start_dispatcher` 仅启用态派生后台 worker（`common::shutdown` 优雅停机、单轮 `AssertUnwindSafe + catch_unwind` 隔离、失败退避且 `stepby_mq_*` 指标留痕），`fail_closed_guard` EXEMPT 表已登记自足理由。
- **AppState/启动接线**（`src/state.rs`、`src/initialize/mod.rs`）：`mq_service: Arc<MqService>` 注入 `SysTenantService` 同一实例；`initialize` 在 `AppState` 组装后启动 dispatcher 并日志 `mq_dispatcher_enabled`（off=false）。
- **指标**（`src/service/mq_service.rs::metrics` + `handler/health.rs` `/metrics` 拼接）：`stepby_mq_events_total{outcome=enqueued|published|failed|retry|dead}`、`stepby_mq_dispatch_errors_total`、`stepby_mq_pending`、`stepby_mq_oldest_pending_age_seconds`（固定指标族，无高基数标签，不暴露 payload/连接串）。

### 2.3 M3 Redis Stream 内置驱动（`mq_service.rs`）

- 复用 `[redis]` / `[redis.tls]` 经 `db::redis::build_redis_client` 构造客户端（与 `[cache].mode` 解耦，`local` 档只要显式提供可用 Redis URL 也可启用 MQ）；每次发布用 `get_multiplexed_async_connection` + 5s 连接/命令超时，`XADD <stream> MAXLEN ~ <max_len> * id <event_id> event <type> topic <topic> message <wire_json>`；连接/命令失败转为可重试错误，由 dispatcher 退避重试/死信，不阻塞业务。
- 不替代 b680 的 WS Pub/Sub 实时总线；当前只发布已冻结的四个租户生命周期事件；`event_outbox_service` 的既有 `[events]` webhook fire-and-forget 路径保留，行为不变。

## 3. 同类横向检索（四维）

- **同判据（同一正则/谓词/校验逻辑副本）**：枚举严格解析只有 `MqProvider::parse_strict` 一处，`is_enabled`/`provider_enum`/`validate_self` 全部委托；唯一目标路由键 `redis_stream_key()` 被校验与驱动共用；`build_redis_client` 是 TLS/URL 唯一构造点（未新增旁路）；`tenant_status` 跃迁 CAS 仍唯一走 `SysTenantRepository::cas_update_status`，事件入队只在事务获胜分支发生。
- **同入口（同一业务键/端点前后端层次口径）**：租户生命周期 4 个写入口（`SysTenantService::{add,change_status,remove,restore}`）逐一接入同事务 enqueue；无其它租户生命周期写入口（handler `outbox::spawn_emit` 仍是既有 `[events]` webhook 路径，未重复发 MQ）；`initialize` 只有一处启动 dispatcher；`MqService` 常驻 AppState，无测试替身进入生产路径。
- **同渲染分支（同 UI/响应模式副本）**：`/metrics` 仅一个渲染出口（`handler/health.rs`），新增固定指标族追加在既有 `render_prometheus()` 后；不改 `/health` 默认响应契约（外部探活保持 `off` 基线）；前端无改动，不涉及界面分支。
- **同共享工具调用方**：新 `sys_event_outbox` 表只在 `mq_service`（enqueue/dispatch）与迁移/schema 兜底读写，无其它仓储绕过；`build_envelope` 复用既有信封构造，未复制四字段拼装；`ensure_event_outbox_table` 已按仓库兜底总锁登记 harness/清单；配置 schema 已重生成，`config_parity` 与文档守卫覆盖。

## 4. 兼容矩阵（b681 §2.2 的落地核对）

| 场景 | 行为 |
| --- | --- |
| 未配置 / `provider = "off"`（默认） | 与改造前等价：不建连、不启 worker、业务事务零 outbox 写入（集成测试 `test_mq_off_tenant_create_writes_no_outbox_and_stays_green`） |
| 非法值 / 未实现 provider（rabbitmq/kafka/nats 等） | 启动 `validate_secrets` fail-closed 拒绝，不静默降级 off |
| 启用 `redis_stream` 但 Redis 暂不可达 | 启动仅校验配置形态，不连 broker；业务写入 outbox 不丢；dispatcher 退避重试，`stepby_mq_*` 暴露积压与失败 |
| 事务回滚 | outbox INSERT 随业务事务一起回滚（单测覆盖） |
| 多实例 | 领约 CAS（`lease_owner` + `lease_until`）确保有效租约内只有一个实例领取；租约过期可接管 |
| 投递失败 | 指数退避重试；超过 `max_attempts` 进入 `dead` 保留行与 `last_error` |
| `off → redis_stream` / `redis_stream → off` | 不回溯历史事件；已入 outbox 的未完成/死信行保留（切换后新 driver 继续处理 pending，dead 不自动复活） |
| 至少一次语义 | `XADD` 与标记 `published` 之间存在窄重复窗口，线消息顶层 `id` 是下游幂等键 |

### 本轮范围边界（仍在路线图后续阶段）

- `[mq]` 当前只暴露真实可用的 `off` + `redis_stream`；RabbitMQ/Kafka/NATS 驱动（M4）不暴露假 provider，待依赖审批与真实 broker 联调后按 feature 接入。
- 租户维度能力位 `mq.outbound`、管理面死信/待投递查询与人工重放、权限/审计/限流、健康检查降级、完整运维 runbook 属 M5（本轮四类事件均为平台触发的租户生命周期事件，尚不存在租户自治事件入口；不提前造空权限入口）。
- `[events].outbound` 严格度书面例外：它是既有 fire-and-forget webhook 契约（非法值按历史 fail-safe 回落 `off` + WARN），本轮不改其行为以免破坏存量配置；`[mq].provider` 作为新契约严格 fail-closed（非法/未实现 provider 启动拒绝）。两者均为独立出口、默认 `off`，不存在两套默认值。

## 5. 验证与收尾

- **MQ 定向单测 + 真实 Redis 端到端集成（最终字节，临时密码 Redis 容器 `stepby-test-redis-b682`）**：`cargo test --lib --offline mq_ -- --nocapture` **8 passed / 0 failed（2.98s，`_logs/b682_mq_tests3.log`）**。单测 6 条：配置严格拒启（空串/未知/未实现 provider）、`off` 零 outbox 写入、事务回滚共沉、失败退避重试→死信、成功标记 `published`、租约防第二实例领取、线消息顶层 `id`/`attempt`/`topic` 且保留信封四字段；集成 2 条：默认 `off` 下真实 HTTP `POST /system/tenant` 成功且 outbox 零行；启用 `redis_stream` 后真实 HTTP 建租户 + 停用租户在业务事务内写两行 outbox（`tenant.created` / `tenant.status_changed`），启动 dispatcher 轮询真实 Redis `XRANGE` 验证 `XADD` 线消息字段、outbox 最终 `published` 且 `attempts=1`，`/metrics` 暴露 `stepby_mq_*` 指标族。
- **受改动影响的定向守卫（最终测试二进制，同一 exe 分 filter 执行）**：9 组 **144 passed / 0 failed（`_logs/b682_guard_tests.log`）**：`schema_equivalence_lock_tests` 8（新迁移↔兜底等价性）、`migration_registry` 4、`ddl_dialect_discipline` 6、`env_discipline` 3、`config::settings::tests` 42（含 MQ 严格校验）、`fail_closed_guard` 11（dispatcher EXEMPT 登记）、`api_contract_guard` 24、`handler::health` 14（`/metrics` 拼接）、`service::sys_tenant_service` 32。首跑曾抓到 `tenant_change_status_gates_side_effects_behind_cas` 失败（b475 形状锁按旧文本匹配 `if !cas_won` 而 `change_status` 已重构为事务内 `if !won` 裁决）：已按新的事务结构更新锁（改钉事务内落败分支 `if !won` + 吊销/事件入队排在其后 + 禁止 `update_conn(`），并在最终字节复跑 32 passed / 0 failed（`_logs/b682_tenant_tests.log`、`_logs/b682_guard_tests.log`）。
- **格式与 Clippy**：`cargo fmt --all -- --check` EXIT=0（`_logs/b682_fmt2.log`）；`cargo clippy --offline --lib --tests --bins -- -D warnings` **EXIT=0，0 warning / 0 error（48.27s，`_logs/b682_clippy3.log`）**（中途中修掉测试里 1 处 `unused_assignments` 与 1 处 `collapsible_if`，未放宽 lint）。
- **文档门禁**：首跑 `PASS 6 / FAIL 1`（`metricsdoc` 点名 4 条新指标在 `deploy/README.md` 未写动作方向），已补全四条指标档位/方向与 `[events]` 严格度例外后复跑 **PASS 7 / FAIL 0 / UNRUN 0（59s，EXIT=0，`_logs/b682_gates_doc3.log`）**。手工守卫：`md_table_guard` EXIT=0（683 文件）、`doc_heading_guard` EXIT=0。
- **收尾**：提交前/后 `dangling_audit.py` 均 **EXIT=0**（合计 20 枚既有基线无新增，`_logs/b682_dangling_pre.log`、`_logs/b682_dangling_post.log`）；临时 Redis 容器 `stepby-test-redis-b682` 已 `docker rm -f`（`LEFTOVER=[]`，`_logs/b682_container_cleanup.log`），生产四容器保持运行未触碰；`stepby-axum` 提交 `f254252`（21 files / +1880 / -42），根仓主提交 `c6b5d74`（6 files / +118 / -13，含 gitlink），最终文档回填为紧随的 docs 提交；`stepby-vue` 本轮零改动（`01693161` clean），三仓无遗留 modify/untracked。
- **未验证边界**：真实外部 broker（RabbitMQ/Kafka/NATS，属 M4 未接入）、多主机 TLS Redis 集群联调、真实浏览器 E2E（本轮前端零改动）；GitHub 远端 CI（根仓无 remote）。

