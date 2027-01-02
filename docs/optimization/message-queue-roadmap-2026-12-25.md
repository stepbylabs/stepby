# 可插拔消息队列（MQ）集成路线图与当前未完成项优先级（2026-12-25）

> 性质：**路线图 / 规划文档**（不是已实现能力声明）。本轮不新增 MQ 配置键、不新增依赖、不暴露未实现的 provider 分支；代码、示例配置与主台账的现状描述保持一致。
> 关联依据：b680 报告 §1.2 / §3（跨实例 WS 采用 Redis Pub/Sub 缓存总线，未引入独立 MQ）
> 取舍订正：b680 当时把独立 MQ 列为该轮弃选是为守住单轮零新增依赖边界，并非永久排除；本轮按批注将其纳入路线图并分阶段实施，WS 仍保持 Redis Pub/Sub 提示通道不变。
、`src/service/event_outbox_service.rs`（既有 `[events]` webhook 出站契约）、`deploy/README.md` 出站领域事件段、b663 §7 与 b671 §1.1（当前剩余项与候选核查结论）、b680 收尾边界。

## 1. 现状取证与问题定义

| 现状事实 | 证据位置 | 对 MQ 路线图的约束 |
| --- | --- | --- |
| 既有 `[events]` 只有 `off` / `webhook` 两档，`webhook` 为 fire-and-forget：无持久化表、无重试与死信，失败只 WARN，调用不进入租户写事务 | `src/config/settings.rs` `EventsConfig` / `EventsOutboundMode`；`src/service/event_outbox_service.rs::spawn_emit`；调用点 `src/handler/sys_tenant_handler.rs` 4 处 | MQ 不能复用“发后不管”语义；要提供真实持久化 outbox、重试/死信与可观测，且开启失败不能静默丢事件 |
| 当前已发布领域事件冻结为 4 个租户生命周期事件，信封 `{ source, event, occurredAt, data }` | `event_outbox_service.rs::ALL_EVENTS` / `build_envelope` | MQ 消息需带稳定事件 id 作为幂等键；不得破坏既有 webhook 信封字段与消费者 |
| `SharedStore` 只承载 token/会话/锁/幂等等共享态（`local` / `redis` 双档）；b680 的 WebSocket 跨实例总线是 Redis Pub/Sub 的**易失提示通道**，队列满/Redis 不可用只丢提示帧并靠前端回源兜底 | `src/shared_store/mod.rs`；`src/service/ws_realtime_service.rs`；b680 报告 §3 | MQ 是**持久投递**语义，不能塞进 `SharedStore` 或复用 WS Pub/Sub 频道；两者开关互相独立、互不替代 |
| 仓内无 `mq` / `kafka` / `rabbitmq` / `nats` 依赖，也无消息队列表；`Cargo.toml` 以离线可构建为先 | `stepby-axum/Cargo.toml`、`src/entity/` 清单 | 每个 provider 必须有真实驱动与真实联调后才进入可选集合，禁止先放枚举再返回“未实现” |
| 平台配置分“启动只读（`config.toml`）”与“运行时热改（`sys_config`）”；能力位三层收敛为平台 `[features]` → 租户套餐 `sys_tenant_package.features` → 角色授权 | `AGENTS.md` 工程硬基线 A.3 / C.7、项目定位第 2 条；`config/config.toml.example` `[features]` | `[mq]` 连接与驱动属启动只读；若需要按租户控制是否允许出站，必须落到租户套餐能力位，不制造“菜单可见但发不出去”的假入口 |

**要解决的诉求**：运维/部署方能够显式选择“不启用消息队列”或“启用并选择某一种实现”，且启用与不启用两种运行态都保持既有行为可预期、可回退、可验证；不启用时维持默认零额外依赖/连接/worker 的现状。

## 2. 可插拔 MQ 目标设计

### 2.1 配置模型（启动只读、模式而非裸 bool）

规划中的配置面（**以最终实现轮的 `config.toml.example` 与 schema 对账为准**）：

```toml
[mq]
# off = 不启用（默认，与现状逐字节兼容）；启用时显式填写具体 provider
provider = "off"          # off | redis_stream | rabbitmq | kafka | nats
topic_prefix = "stepby.events"
max_attempts = 5
batch_size = 50
lease_secs = 30

[mq.redis_stream]
stream = "stepby:events"
max_len = 100000

[mq.rabbitmq]
# url 可用 MQ_RABBITMQ_URL 或 [secrets] 注入，日志/审计只打掩码
url = ""
exchange = "stepby.events"

[mq.kafka]
brokers = []
topic = "stepby.events"
# b689：默认 plaintext = 既有行为；ssl | sasl_plaintext | sasl_ssl 可选
security_protocol = "plaintext"
# 仅启用 SASL 时必填（plain | scram-sha-256 | scram-sha-512）；口令可走环境变量/[secrets]
# sasl_mechanism = ""
# sasl_username = ""
# sasl_password = ""
# 仅启用 TLS 时使用：ca_location 留空=系统信任库；cert/key 必须成对（mTLS）
# ssl_ca_location = ""
# ssl_certificate_location = ""
# ssl_key_location = ""
# ssl_key_password = ""

[mq.nats]
url = ""
subject = "stepby.events"
```

- **是否启用与选哪种实现是同一个决策**：`provider = "off"` 即不启用；`provider = "redis_stream" | "rabbitmq" | "kafka" | "nats"` 即启用对应实现。不增加独立的 `enabled = true/false` 布尔键，避免出现 `enabled = true` + `provider = "off"` 这类自相矛盾组合（沿用仓内“开关取模式而非裸 bool”的既有约定）。
- **配置层归属**：`[mq]` 是**启动只读**配置（连接池、dispatcher worker、编译特性都在启动期确定，不支持 `sys_config` 热改；避免“管理端显示已开启、进程实际未启 worker”的分裂）。环境变量覆盖优先级与既有配置一致；敏感 URL 走现有密钥/掩码口径，不落明文日志。
- **租户维度**：平台 `[mq].provider` 决定“这个部署能跑什么”；是否允许某租户的领域事件入队由**租户套餐能力位**（规划键 `mq.outbound`，默认 `off`）决定，服务层在入队前按租户校验；平台事件（`tenant_id=0`）只受平台配置约束。M5 若增加死信重放/查询管理界面，再按三层模型登记平台/租户权限键，不提前发明权限。
- **配置校验方向**：缺省整段 / `provider = "off"` ⇒ 关闭态；`provider` 取值非法、选了未编译进二进制的驱动、必填连接项缺失、URL 协议不合法 ⇒ **启动失败并点名配置项（fail-closed）**，不静默回落 `off`——运维显式写了 provider 却静默不投递是数据丢失型误导。broker 暂时不可达与“配置错误”分开：配置形态合法但连接探活失败时允许进程启动（WARN + 健康检查降级 + outbox 积压），由 dispatcher 自动重试恢复，避免 broker 抖动把管理后台整体拖垮。
- **与 `[events].outbound` 的关系**：两者是独立出口，不互相覆盖：`[events].outbound = "webhook"` 保持现状；`[mq].provider` 启用后新增 MQ 出口。同时开启时同一业务事件会分别进入 webhook 与 MQ，两侧失败隔离；下游按事件 id 幂等去重。实现 M1 时同步复核 `[events].outbound` 旧“非法值回落 off + WARN”与新 `[mq].provider` “非法值拒启”的严格度差异，按同一严格度口径收敛或给出书面例外，不能留下两套默认。**b682 已给书面例外**：`[events].outbound` 保持既有 fail-safe 回落 `off` + WARN（不改存量契约），`[mq].provider` 新契约严格 fail-closed；两者独立出口、默认均 `off`。

### 2.2 兼容矩阵（启用 / 不启用 / 切换 / 回退）

| 场景 | 行为与判据 | 验证要求 |
| --- | --- | --- |
| 未写 `[mq]` 或 `provider = "off"`（默认） | 现状等价：不建连接、不启 dispatcher、不写 outbox；无新增必需依赖/端口；`[events].outbound`、b680 WS 总线均按各自配置独立运行 | 关闭态回归：带开关与不带开关的配置解析结果一致；事件入口零 outbox 写入；全量既有测试通过 |
| `off → provider X`（首次开启） | 启动校验配置/驱动/依赖；通过后新事件在同一业务事务内写入 outbox，再由 dispatcher 投递；开启前的历史事件**不回溯补发**（文档明示） | 开启态集成：业务提交成功才产生待投递行；事务回滚则 outbox 行也回滚 |
| 启用态 broker 暂时不可达 | 业务写与 HTTP 响应不受影响；outbox 留存待重试；按退避重试至上限进死信；健康检查/指标可见积压；不允许丢事件或把失败伪装成成功 | 断连/恢复测试：恢复后按幂等键继续投递；超过 `max_attempts` 留死信可查/可重放 |
| `provider X → off`（回退/排障） | 停止 dispatcher，不再写新 outbox；**不删除**已有待投递与死信行，保留只读可观测；重新开启后继续消费未完成行（至少一次语义，重复由事件 id 幂等吸收） | 回退重启测试：行数不丢、不新增写入；再开启恢复投递 |
| `provider X → provider Y`（换实现） | outbox 行保持 provider 无关；先停旧 dispatcher 再以新 driver 接管未完成行；租约保证不会两实例并发抢同一行；已投递未标记的极端窗口按至少一次由下游按事件 id 去重 | 双实例租约测试 + 跨 provider 接管测试（真实驱动，不 mock） |
| 启用态但驱动未编译/配置缺失/枚举拼错 | 启动直接拒绝并点名字段；运行时不存在“假成功”分支 | 配置解析单测 + 启动失败断言 |
| `local` 缓存档（无 Redis） | `off` 正常工作；`redis_stream` 需显式可用的 `[redis]` 连接配置（与 `cache.mode` 解耦，`local` + 显式 Redis URL 可启用；无 Redis URL 则启动拒绝）；其它 broker 驱动不依赖本地缓存档 | 三档配置解析测试 + 仅 `off` 保证零 Redis 依赖 |
| 多实例部署 | outbox 取批用租约/CAS 保证同一行只被一个实例领取；b680 WS 总线不受 `[mq]` 开关影响，仍由 `cache.mode=redis` 决定 | 两实例并发 dispatch 测试；关闭 MQ 时 b680 集成测试仍通过 |

### 2.3 投递与存储模型

- **事务型 outbox（M2 核心）**：新增 provider 无关的 outbox 表（规划名 `sys_event_outbox`），至少包含：自增/雪花主键、唯一 `event_id`（UUID/ULID，幂等键）、`tenant_id`、`event_type`、`payload`（JSON）、`status`（pending/dead 等窄枚举）、`attempts`、`next_retry_at`、`lease_owner` / `lease_until`、`last_error`（脱敏摘要）、`created_at` / `published_at`。业务写与 outbox INSERT **必须在同一事务**（沿用 `*_conn` 事务写法；回滚共沉）；当前 `sys_tenant_handler` 在业务成功后调用 `spawn_emit`，实施时需把 outbox 入队下沉到同一事务，不能先提交再补写。
- **dispatcher**：长驻后台 worker（登记 `fail_closed_guard` EXEMPT，理由写明 shutdown、单批超时、panic 隔离、租约）；按 `batch_size` 领取到期行，租约 CAS 防并发重投，成功后标记已投递；失败按指数退避重试，超过 `max_attempts` 留死信并计数/告警；不因 broker 失败阻塞业务请求。按 `(event_type, tenant_id)` 做分片键/消息键，减少乱序。
- **消息契约**：MQ 线消息保留既有信封字段，并额外携带稳定 `id`（= outbox `event_id`）与可选 `attempt`；`source/event/occurredAt/data` 不改名不删除；下游按 `id` 幂等。既有 webhook body 仍保持原 4 字段不变，避免破坏已接入消费者。
- **驱动抽象**：拆出 `MessageQueuePublisher`（及仅在确有内部消费者时增加 consumer）trait；`off` 走快速返回而不是造一个“空驱动”对象；Redis Stream 复用 `db::redis::build_redis_client`（同一份 `[redis]` / `[redis.tls]` 配置，不绕 TLS），其它驱动放独立模块并按 Cargo feature 条件编译（如 `mq-rabbitmq` / `mq-kafka` / `mq-nats`），**只有真实实现并验收通过的 provider 才允许出现在运行期可选集合**。
- **外部驱动耐久性底线**：RabbitMQ 用 publisher confirms（并声明耐久队列）；Kafka 用 `acks=all` + 幂等生产者；NATS 用 JetStream 持久流（core NATS 不算耐久投递）；Redis Stream 用 `XADD` + 合理 `MAXLEN ~`。每条驱动都要有真实 broker/真实 Redis 集成测试，不用 mock 宣称通过。
- **可观测**：新增 `stepby_mq_*` 指标族承接待投递数、最老待投递时长（积压年龄）、投递成功/失败/重试/死信、断开重连；与既有 `stepby_outbound_*` 口径区分（MQ 队列积压不是 HTTP 出站），并接入 `/metrics` 与健康检查降级；标签不含 payload/密钥/原始错误。

### 2.4 分阶段落地与验收（每阶段默认关闭态可发布）

| 阶段 | 范围 | 主要改动面 | 验收判据 | 体量 |
| --- | --- | --- | --- | --- |
| **M1 配置与契约**（✅ b682 已落地） | `[mq]` 解析、provider 枚举（仅已实现驱动可选）、启动姿态校验/日志、配置示例与 schema 对账；`[events]` 严格度对齐复核 | `config/settings.rs`、`config/config.toml.example`、`config_schema.rs`、`initialize/helpers.rs`、启动校验测试 | 缺省=off 与现状等价；非法值/未编译驱动/缺必填项启动拒绝；schema/模板对账 PASS；无网络/无新驱动依赖 | S |
| **M2 持久化 outbox + dispatcher**（✅ b682 主体已落地：迁移/实体/同事务入队/租约/重试/死信/指标/EXEMPT；`mq.outbound` 能力位与健康探针随 M5 补齐） | `sys_event_outbox` 三方言迁移 + 实体/仓储 + 同事务入队 + 租约/重试/死信 dispatcher + 指标 + EXEMPT 登记 + 租户能力位 `mq.outbound` 接线 | migration、entity/repository、event_outbox_service（改造为入队 + 投递端口）、scheduler/initialize、每租户能力位与测试 | 关闭态零写入零 worker；事务回滚不残留 outbox；多实例租约不重复领取；重试退避与死信闭环；三方言迁移测试 | M |
| **M3 Redis Stream 内置驱动**（✅ b682 已落地并真实 Redis 集成验证） | 首个可离线真实联调的 provider：`XADD` 发布、确认后标记、连接失败重连与积压指标；可基于现有临时 Redis 容器做真实集成 | 新增 MQ driver 模块、依赖复用 `redis` crate、TLS 复用 `build_redis_client`、集成测试 | `off` 全量回归不回归；`redis_stream` 在真实 Redis 下：投递成功/断连重试/恢复续投/`MAXLEN` 边界/双实例竞争通过 | M |
| **M4 可选外部驱动**（✅ b685 已落地：`mq-rabbitmq`/`mq-kafka`/`mq-nats` 独立 feature + `src/service/mq_drivers.rs` 三驱动 + 真实 RabbitMQ 3.13 / Kafka 3.9 KRaft / NATS JetStream 集成测试 + `[secrets]` URL 注入；未编译 feature fail-closed 点名 feature；**b689 已补齐 Kafka TLS/SASL**：`plaintext\|ssl\|sasl_plaintext\|sasl_ssl` 四协议 + PLAIN/SCRAM-SHA-256/512 + CA/mTLS + 口令 `[secrets]`/env + 真实 Kafka 3.9.0 五正向三负向联调） | RabbitMQ / Kafka / NATS(JetStream) 按 Cargo feature 独立接入；每驱动独立特性、启动未编译即拒启、真实 broker 联调与 CI 容器验证 | 各 driver 模块 + Cargo feature + 依赖审批/离线 vendor + 真实集成测试 | 每个 provider 各自通过真实 broker 集成；feature off 的默认构建体积与依赖不变；不得出现未实现占位分支 | M×3（已完成） |
| **M5 管理面与运维手册**（✅ b684 已落地：`GET /monitor/mq/overview` / `GET /monitor/mq/outbox/list` / `POST /monitor/mq/outbox/replay` + 平台专属守卫/菜单 4220-4221/审计台账/独立限流/前端「MQ 监控」页；租户能力位 `mq.outbound`（FEATURES 注册 + `MqService` 同事务判定）；`/health` `mq` 协议探针；告警指标 `mq_pending`/`mq_dead`/`mq_oldest_pending_age_seconds`；runbook 见 `deploy/README.md`、报告 `admin-console-audit-2026-12-18-b684.md`） | 死信/待投递只读列表与人工重放（分页上限、权限键、审计、独立敏感操作限流）、积压与延迟告警、部署/切换/回退 runbook | 新查询/重放端点、权限种子与 `PERM_ROUTE_TABLE`、前端入口、docs/deploy | 平台/租户边界与权限前后端一致；重放幂等且受写闸/限流；文档门禁与静态矩阵全绿；不使用假入口 | S–M（已完成） |

> 依赖前置：M4 的第三方 crate 在离线环境需先确认可用/允许 vendor，不能为了填 enum 先合入空壳；若某驱动前置不具备，就停在 M1–M3 的 `off | redis_stream` 两档，仍满足“可配置是否启用以及选择实现”的最小闭环，其余 provider 在路线图保留但不暴露假分支。

### 2.5 非目标与风险

- **不替代 WebSocket 实时总线**：b680 的 Redis Pub/Sub 只做跨实例提示帧（best-effort、不持久、靠回源兜底）；`[mq]` 面向领域事件/异步投递，不改变 WS 行为，也不把 WS 通道改成消费 MQ。
- **不把站内信/通知发送直接改成 MQ 耦合**：现有通知中心与站内信链路仍走数据库投递/重试语义；未来若要让通知消费 MQ，需单独评估幂等与投递状态机，不混在本路线图内。
- **不承诺 exactly-once**：outbox + 至少一次投递；下游以事件 `id` 幂等；状态标记与外部 broker 提交之间存在极窄重复窗口，文档如实声明。
- **不改变默认部署形态**：默认 `off` 时仍可单文件 SQLite 零外部依赖启动；开启 MQ 是部署方显式决策，需自行提供并运维对应 broker。
- **风险**：新增外部驱动引入依赖与运维面；跨租户 outbox 扫描属平台级内部 worker，必须限制为内部循环且管理面按租户/平台权限隔离；payload 可能含敏感字段，入队前沿用既有脱敏/最小化口径，日志只打事件类型与 id；provider 切换与回退需按 runbook 操作，避免双写竞争。

## 3. 当前未完成项清单（按证据去重）

> 口径：只列**当前仍未闭环**的项；已由 b659–b680 收口的 P2/P3 项不重复列出（详见对应报告）。P1/P2/P3 沿用近期轮次优先级：P1=上线/验收阻塞或治理前置，P2=可明确增值且可在本地真实闭环，P3=按需立项/外部承接。

| 编号 | 未完成项 | 类别与现状证据 | 前置 / 阻塞 | 体量 | 可验证性 |
| --- | --- | --- | --- | --- | --- |
| E1 | 运行态门禁与 deep-e2e 数据集 CI 化刷新（含 UNRUN 项转常态巡检） | P1 治理前置；b663 §7 第 1 条、b668/b669 本地化收口、b670 回归；**b690 已将 M4 三 broker 真实联调固化 `scripts/mq_it_ci.sh` 并接入根仓 `ci.yml` `mq-integration` job，本地 Docker 真容器 `run` 8/8 通过**；**b691 已将 E3 Redis TLS/mTLS 握手诊断与 9 场景真实容器矩阵固化 `scripts/redis_it_ci.sh` 并接入 `redis-integration` job（现 14 job，`release-gate` 12 阻断项）；b692/b693 已把 Sentinel 与 Cluster 真实拓扑联调接入 `redis-integration`（现 11 steps）；**b694 已在公共根仓 `stepbylabs/stepby` 真实执行 GitHub Actions 多轮（run `53031454048` → `53034338032` → `53042285091` → `53043891254` → `53047432058` → 收敛轮 `53049874314` → `53053225923`（Doc & test-surface gates success）→ 终轮 `53053409693`）并逐条修复首跑暴露的跨仓 checkout、Linux runner 单测、doc-gates 无 playwright 依赖、Redis Cluster 拓扑竞态、clean-clone `recovery_gap.py` 目录排除未命中与 8 条 gitignored 产物定性、fresh-clone `view_reachability_selftest.py` 夹具 SQLite 库、`e2e_skip_anchor_audit.py` 锚点评分重标定、vue `main-feature-diff.mjs` 入库裁剪真实日志夹具、`MarkdownEditor` a11y 单测 jsdom teardown 竞态、gitleaks 测试夹具/截断 JWT 占位误报、根仓安全流水线配置与 RustSec 依赖漏洞、axum 独立仓 CI 补父仓 `docs`/`scripts` 契约文件 checkout 软链（详见 b694 报告）** | 根仓无 remote 阻塞已解除；剩余为 E2 真实外部凭据/账号与云托管 Redis CA 外部凭据（前端依赖告警已由 b695 治理：官方源 `pnpm audit` 全量 27→1 low、生产 8→1 low，仅余 `quill =2.0.3` 无上游补丁并登记；并闭合 js-beautify 2.1.0 引发的 CI 性能预算超限（1948.9/1950KB）） | M–L | 已由真实 GitHub-hosted Ubuntu runner 验证 14 job（含 `mq-integration` 与 `redis-integration` 11 steps）；E2/E3 云 CA 仍需外部环境，不在本机伪造通过 |
| E2 | 真实外部账号、平台凭据与试点用户验收（微信/企微/飞书/钉钉/IdP、真实 SMTP 商、第三方 WebHook/Alertmanager、5–10 名试点用户） | P1 上线阻塞；b663 §7 第 4 条、b678–b680 未验证边界；**b696 已完成 E2a 公开外部服务真实联调（Ethereal SMTP 发信+IMAP 收件、httpbin WebHook 回显、Duende demo OIDC 授权码登录/自动建用户/绑定、真实 Alertmanager 0.35.1 firing+resolved → 邮件 → IMAP 25/25 PASS），并修复真实复现的 Alertmanager 取消去重泄漏/丢告警（`spawn_tracked_capture` 取消安全 + `IdempotencySlot` RAII + status='2' 计 queued）** | E2a 已闭环；剩余 **E2b 业务方前置**：微信/企微/飞书/钉钉官方测试企业/测试号均需开发者后台登录/手机号验证/扫码或明确无沙箱（无匿名公开账号），真实企业 IdP 与 5–10 名试点用户需业务方提供凭据；禁止用公共 demo 冒充企业验收 | S（E2a 已闭环）/ L（E2b 外部阻塞） | E2a 已真实外部服务 25/25 验证（`docs/optimization/admin-console-audit-2026-12-18-b696.md`）；E2b 需凭据后同口径真实验收 |
| E3 | 多主机跨网络 TLS Redis 集群联调（含 mTLS/集群形态）与真实浏览器 E2E | P2 验证边界；b687 已用 3 台真实 Redis 7 TLS/mTLS 容器完成单端点 TLS/mTLS/主机名校验/错 CA/缺客户端证书等 8 场景真实联调并修复 rustls CryptoProvider panic；**b688 已补齐真实浏览器 E2E 残余小边界**（F168 真实 WebSocket `siteMessage` 推送刷新 Navbar 角标/收件箱页内同步刷新、F167 租户 API 403/菜单不可见/直达 `/monitor/mq` 404 且零 MQ 接口请求）。**b691 已闭环握手失败细粒度诊断（`RedisInitFailureKind` 11 类稳定诊断码 + `init_redis` 单次预检 fail-fast）与 `scripts/redis_it_ci.sh` 真实容器矩阵（正向 3 / 负向 6，本机 9/9），并接入 CI `redis-integration` job（14 job）**；**b692 已闭环 Sentinel 多主机发现与故障切换透明恢复（`redis` sentinel feature + `RedisConnection`/`RedisClientProvider` 统一抽象 + `[redis.sentinel]` 配置/schema/环境变量；真实 1 主 1 从 2 哨兵 TLS 容器触发 `SENTINEL FAILOVER` 后旧主降级、既有连接经 READONLY 自动刷新新主写入成功，未知 master_name 85ms fail-closed 带 `[redis.sentinel.discovery_failed]`；`scripts/redis_sentinel_it_ci.sh` 2/2 + CI 第 10 step，14 job / `release-gate` 12 阻断）**；**b693 已闭环 Redis Cluster 分片拓扑（`redis` crate `cluster-async` + `RedisConnection::Cluster` 按槽路由、跨槽只读管道逐条保序、SCAN 扇出、INFO 归一与 MQ 集群发布；真实 3 主 3 从 TLS 容器 `scripts/redis_cluster_it_ci.sh` 正向分片/跨槽/脚本/SCAN/PubSub/FAILOVER 透明恢复 + 负向错口令/不可达种子 3/3，CI 第 11 step，14 job / `release-gate` 12 阻断）**；剩余仅云托管 Redis CA 真实环境（需外部凭据） | Sentinel 与 Cluster 分片拓扑均已按统一连接模型落地，缺省配置零行为变化；剩余仅云托管 CA/外部凭据 | S（单端点 TLS/mTLS、浏览器残余、握手诊断与 CI 矩阵、Sentinel 多主机故障切换、Cluster 分片拓扑均已闭环） | 本机临时容器已验证 TLS/mTLS、b691 9 场景握手诊断/fail-fast、b692 真实 Sentinel 故障切换 2/2、b693 真实 Cluster 3/3、真实 Playwright 已验证浏览器残余；云托管 CA 待外部凭据 |
| R1 | 可插拔 MQ 路线图（b682 落地 M1+M2 主体+M3、b684 落地 M5、b685 落地 **M4 RabbitMQ/Kafka/NATS JetStream 可选外部驱动**：`[mq].provider` 五档 off / redis_stream / rabbitmq / kafka / nats，未编译 feature fail-closed；事务型 outbox+dispatcher；三外部驱动真实 broker 集成通过；**b689 已闭环 Kafka TLS/SASL**（四协议枚举 + PLAIN/SCRAM-SHA-256/512 + CA/mTLS + 安全校验/脱敏/密钥注入 + 真实 broker 五正向三负向）；**b690 已将三 broker 真实容器联调固化为 `scripts/mq_it_ci.sh` 并接入根仓 CI `mq-integration` job，本地 `run` 8/8 通过；b691 新增 `redis-integration` job 后根仓 CI 为 14 job**，MQ 路线图代码侧与 CI 载体全部闭环，远端 CI 实跑已由 b694 终轮 `53053409693` 验证） | P2 能力型增强；§2 全节；b682/b684/b685/b689/b690 报告 `admin-console-audit-2026-12-18-b{682,684,685,689,690}.md` | M4 依赖已审方离线拉取并锁定 `Cargo.lock`；真实 broker 于本机多协议 Kafka 3.9.0 验证，b690 容器编排脚本+CI job 已入仓并随 b694 终轮远端 CI `mq-integration` 通过 | M–L（已全部落地，剩余非阻塞外部边界） | M1–M5 与 b690 容器 `run` 8/8 已本机真实验证；b694 终轮 `53053409693` 已远端验证 `mq-integration` |
| R2 | 跨实例 WS 总线可观测性补齐：发布/订阅失败、重连次数、队列丢弃、远端投递等指标族（b680 当前仅 WARN/ERROR 日志与连接重建，沿用 `stepby_ws_queue_total`，未新增 Prometheus 指标） | P2 可观测增强；b680 报告 §3 未验证边界 | ✅ **b683 已落地**：`src/common/ws_realtime_metrics.rs` 10 族（队列容量/深度/结局、发布 scope×outcome、发布订阅端数、订阅生命周期、重连原因、活跃订阅、远端帧、远端逐连接投递）+ `/metrics` 接线 + 真实 Redis 两实例集成；无新配置/依赖/路由/前端 | S（已完成） | 本机可验证（b683 报告 §5） |
| R3 | ABAC / OPA 策略引擎 | P3 长期增强；b671/b673 候选复核：侵入全鉴权链，无明确业务需求 | 需产品需求与策略模型立项；涉及权限单一事实源评审 | L | 需先定策/产品口径 |
| R4 | 云 KMS SDK 原生 provider | P3 长期增强；b671 复核：现有 `[secrets] env\|file\|vault` + 云 CSI/Vault Agent/secret-sync 落盘等价路径，非法 provider 已 fail-closed | 需真实云凭据与依赖/许可审批；无本地凭据无法真实联调 | M | 需外部云环境 |
| R5 | 高级 BPMN 流程引擎 / BI 分析子系统 | P3 长期增强；b671/b673 复核：属全新子系统，超出既有增强边界 | 需独立立项与数据/前端配套 | XL | 需分阶段立项 |
| R6 | NL2SQL 专题（AI 助手） | **已实现、默认关闭，不再“暂缓/无代码”**：后端 7 模块 + b702 `stream.rs`、12 个 HTTP 操作（`/ai/chat`、`/ai/chat/stream`、`/ai/tables`、`/ai/replay`、本人/管理历史与导出、`/system/aiConfig` 读取/更新/测试连接）、三层开关（`[ai].enabled=false` → `ai.copilot` → `ai:chat`）、OpenAI 兼容 provider + `sys.ai.*` 热配置与密钥密封、SQL 守卫（单条 SELECT/表白名单/每表租户谓词/LIMIT 改写/禁子查询 UNION OR 与危险函数/执行超时+并发闸）、问数历史（窗口 500、重放、管理视图与导出、用户删除清理、token 留痕）、前端 AI 面板/配置页/历史页；**b698 已完成 R6-S 安全硬化（S1 敏感列防护 + 默认白名单 12→10 表收紧、M2 字段级隐藏列接入、S3 软删过滤、S2 角色 `data_scope` + `sys_data_rule` 行级权限注入；`policy.rs` 单一敏感列清单、`TablePolicy`/按别名隐藏列判定、`apply_data_rule_scope` fail-closed、结果集按引用表兜底过滤、chat/tables/replay 三入口加载隐藏列；新增迁移 `m20270101_000002_ai_allowed_tables_tighten` + 启动兜底；配置/种子/示例/前端候选五处同源；`cargo test --offline --lib ai::` 55 passed / 0 failed、migration 专项 3 passed、前端 `aiConfigPage.test.ts` 9 passed）**；**b699 已完成 R6-Q 配额与成本治理（租户/用户日请求数与 token 估算配额 + 429/Retry-After/fail-closed 503、`SharedStore::add_with_ttl` 原子计数、`AI_DURATION_BUCKETS_S` 秒级直方图、管理历史用量聚合、4 个 `sys.ai.*` 配额热键与治理注册、前端配置页/历史页用量卡片、`stepby-ai` 告警组；详见 `docs/optimization/nl2sql-review-2027-01-01.md` §9）**；**b700 已完成 R6-U 语义层与准确率增强（`ai_semantic_config` 单行表承载业务术语/示例/模板/字典映射，schema 注释与字典标签注入，守卫失败后至多一次受控重写并合并两次 token 用量；详见 `docs/optimization/nl2sql-review-2027-01-01.md` §10）**；**b701 已完成 R6-X1（多轮会话上下文 3 轮裁剪 + `ai_chat_history.conversation_id`、AI 常用问题收藏落 `sys_user_pref.extra.aiFavorites`、结果图表自动推荐/切换与懒加载 ECharts；详见同报告 §11）；b702 已完成 R6-X2 SSE 流式（`POST /ai/chat/stream` 四类事件 `stage`/`delta`/`result`/`error`、OpenAI 兼容上游 SSE 解析与非流式 JSON 兼容回退、`GuardedEventStream` 推理许可持有到响应体释放且客户端断开同步归还并中止上游、预检/配额/隐藏列/语义层/受控重写全链路复用、前端默认开启流式与停止取消并保留非流式回退；`ai::` 83 passed、前端 6 文件 68 passed，详见同报告 §12）**；**旧“暂缓”依据（`all-topics-open-items-2026-09-26.md` §5）是 2026-09-26 时点决定，后续 v4.1/AI-01/AI-02 已实现，`link-audit-2026-10-05.md` 已指出旧“0 code”记录失真**（b697 复核） | **安全硬化已完成（b698）；配额与成本治理已完成（b699）；语义层与准确率增强已完成（b700）；多轮/图表/收藏已完成（b701 R6-X1）；待真实外部端点冒烟与可选增强**（不重新立项）：R6-S ✅ b698、R6-Q ✅ b699、R6-U ✅ b700、R6-X1 ✅ b701、R6-X2 ✅ b702；b703 已完成 R6-P 原生 Anthropic Messages / Gemini generateContent provider（受控枚举 fail-closed、非流式/SSE 流式/JSON 回退、连接测试与健康探活按 provider 分派、前端选项与默认值联动；`ai::` 96 passed、前端 3 文件 64 passed，详见同报告 §13）；本机可执行代码项已清零（b704 质量扫描补齐 `/ai/chat` 长档与 3×timeout 时长预算、AI 面板卸载取消、管理端连通测试 60s 口径、SSRF DNS 5s 上限、SIEM/OTLP worker 可靠性；详见同报告 §14）；E2b 仍为 P1 业务方外部前置；真实 LLM 冒烟需真实 OpenAI 兼容/Anthropic/Gemini 端点 | M–L（已实现主体；安全硬化 b698、X1 b701、X2 b702、P 原生 provider b703 已完成） | 本地 `ai::` 单测 + migration 专项 + 前端回归 + 配置/历史/开关/租户隔离集成测试；安全硬化后多角色/敏感列/软删/行级规则真实查询由 b698 单测覆盖，R6-X1 由 b701 `ai::` 73 passed、migration 2 passed、前端 56 passed 覆盖，R6-X2 由 b702 `ai::` 83 passed（SSE 编码/许可生命周期/断流兜底/本地 axum 桩流式重写）、权限 61 passed、docs 7 passed、前端 6 文件 68 passed 覆盖，R6-P 由 b703 `ai::` 96 passed、outbound guard 12 passed、权限 61 passed、docs 7 passed、前端 3 文件 64 passed + 静态守卫 157 文件 905 passed 覆盖，详见 `docs/optimization/nl2sql-review-2027-01-01.md` §8/§11/§12/§13 |

## 4. 多维优先级排序

### 4.1 按不同维度分别排序

- **按阻塞度 / 上线紧迫性（先解决挡住验收与治理的）**：`E2b`（企业租户凭据与试点用户，业务方前置，P1；E1 与 E2a 已分别由 b694/b696 闭环）> `E3` 云托管 Redis CA 外部凭据 > `R4` 云 KMS 外部凭据 > ~~`R6-P`（provider 扩展，P3 本机可执行）~~ ✅ b703 已闭环 > `R3` ABAC/OPA > `R5` 高级 BPMN/BI（R1 全部阶段含 M4 与 b690 仓库内 CI 容器化已完成；R6-S/R6-Q/R6-U 已分别 b698/b699/b700 闭环，R6-X1 b701、R6-X2 b702、R6-P b703 闭环）。
- **按本机可真实闭环 / 投入产出（下一批代码优先做）**：**R6-S ✅ b698 已完成（S1 敏感列+白名单收紧、M2 隐藏列、S3 软删过滤、S2 DP-01 数据权限）** → **R6-Q ✅ b699 已完成（配额/token/指标告警/历史用量）** → **R6-U ✅ b700 已完成（语义层/注释/字典/受控一次重写；真实模型冒烟仍需真实 OpenAI 兼容端点）** → **R6-X1 ✅ b701 已完成（多轮会话上下文/AI 常用问题收藏/结果图表自动推荐与切换；详见同报告 §11）** → **R6-X2 ✅ b702 已完成（SSE 流式输出/许可生命周期/前端流式消费与停止取消；详见同报告 §12）** → **R6-P ✅ b703 已完成（原生 Anthropic/Gemini provider；详见同报告 §13）**；本机可执行代码项已清零，E3 云托管 CA（外部凭据）；历史已完成基线：R1 M5（b684）→ R2（b683）→ R1 M4（b685）→ E3 单端点 TLS/mTLS（b687）→ E3 浏览器残余（b688）→ Kafka TLS/SASL（b689）→ M4 CI 容器化（b690）→ E3 握手诊断/CI 矩阵（b691）→ Sentinel（b692）→ Cluster（b693）→ 根仓真实 GitHub Actions（b694）→ 前端依赖治理（b695）→ E2a 公开外部服务联调+Alertmanager 取消安全（b696）→ R6 复核（b697）→ R6-S 安全硬化（b698）→ R6-Q 配额与成本治理（b699）→ R6-U 语义层与准确率增强（b700）→ R6-X1 多轮/图表/收藏（b701）→ R6-X2 SSE 流式（b702）→ R6-P 原生 provider（b703）。
- **按复杂度与引入风险（越低越先）**：R6-Q（✅ b699 已完成）< R6-U（✅ b700 已完成，语义层/示例配置/受控重试）< R4（中，外部依赖）< R6-X1（中，✅ b701 已完成）< R6-X2（中高，✅ b702 已完成：SSE 取消语义与许可生命周期）< R6-P（中，✅ b703 已完成：三协议原生 provider）< R3（高，全鉴权链）< R5（很高，全新子系统）；R6-S（S1/S3/S2/M2 已 b698 落地）、R6-Q（b699 落地）、R6-U（b700 落地，独立语义表/提示词注入/受控重写）、R6-X1（b701 落地，多轮/图表/收藏）、R6-X2（b702 落地，SSE 流式）、R6-P（b703 落地，原生 provider）；R6 不再“暂不评估”。
- **按依赖类型**：本机代码/浏览器/容器编排/远端正向 CI 闭环=已清零（E3 浏览器残余 b688、Kafka TLS/SASL b689、M4 CI 容器化脚本+job b690、根仓真实 GitHub Actions 多轮 b694 已完成）；**本机可执行代码项=已清零（R6-X1 已 b701、R6-X2 已 b702、R6-P 已 b703 落地）；R6-S（b698）、R6-Q（b699）、R6-U（b700）、R6-X1（b701）、R6-X2（b702）与 R6-P（b703）已闭环**；外部运维/业务配合=`E2b`（企业凭据与试点用户；E2a 公开外部服务联调 b696 已闭环）；外部凭据/外部环境=`E3` 云托管 Redis CA 真实环境（Sentinel b692、Cluster b693 均已闭环）；外部凭据/商业评审=`R4`、`R3`、`R5`。

### 4.2 综合优先级与建议顺序

| 顺序 | 项 | 综合优先级 | 理由 |
| --- | --- | --- | --- |
| 1 | ~~**R6-S NL2SQL 安全硬化**（S1 敏感列防护 + 默认白名单收紧、S3 软删过滤、S2 接入 DP-01 数据权限、M2 字段级隐藏列）~~ **✅ b698 已完成** | **已完成（原 P1 本机可执行首位）** | b698 已真实落地：`policy.rs` 敏感列清单、默认白名单 12→10 表 + 迁移/启动兜底、`TablePolicy`/按表别名隐藏列守卫、软删谓词只注入 `exec_sql`、`apply_data_rule_scope` 注入角色 `data_scope` + `sys_data_rule`（多角色取最宽松档、无角色降级最严、读取失败 fail-closed、规则间 OR/表间 AND）、结果集兜底过滤、chat/tables/replay 三入口同步；`cargo test --offline --lib ai::` 55 passed / 0 failed、migration 3 passed、前端 9 passed。详见 `nl2sql-review-2027-01-01.md` §8 |
| 2 | ~~E1 根仓 GitHub Actions 远端实跑~~ ✅ b694 已完成；~~E2a 公开外部服务真实联调（SMTP/IMAP、WebHook、OIDC、真实 Alertmanager + 取消安全去重修复）~~ ✅ b696 已完成；**E2b（企业租户凭据与试点用户验收，业务方推动）** | E1/E2a 已完成 / **E2b P1 外部前置** | E1 公共根仓 `stepbylabs/stepby` 已真实执行 GitHub Actions 多轮并逐条修复（终轮 `53053409693`，b696 回填根仓/axum 最终 CI 17/17、5/5 success）；b696 以真实 Ethereal SMTP/IMAP、httpbin WebHook、Duende demo OIDC、真实 Alertmanager 0.35.1 完成 E2a 25/25 并修复取消丢告警/去重键泄漏；E2b 需业务方真实凭据，禁止 mock/夹具冒充；可与 R6-U/Q 并行推进 |
| 3 | ~~**R6-Q 配额与成本治理**~~ ✅ **b699 已完成**；~~**R6-U 语义层与准确率增强**~~ ✅ **b700 已完成**；~~**R6-X1 多轮会话上下文/图表推荐切换/常用问题收藏**~~ ✅ **b701 已完成**；~~**R6-X2 SSE 流式输出**~~ ✅ **b702 已完成** | **R6-Q ✅ b699 / R6-U ✅ b700 / R6-X1 ✅ b701 / R6-X2 ✅ b702 / R6-P ✅ b703 已完成；本机可执行代码项已清零** | b699 已落地 R6-Q；b700 已落地 R6-U（独立表 `ai_semantic_config` 固定 id=1 单行 TEXT 承载四项，`/system/aiConfig` GET/PUT 同事务更新；PG/MySQL 列/表注释、租户覆盖平台字典标签、强制规则之后的语义补充、守卫失败至多一次受控重写与两次 token 用量合并；空配置关闭零行为变化）；b701 已落地 R6-X1（`ai_chat_history.conversation_id` 最近 3 轮成功上下文注入与失败关闭、成功历史 await 落库防追问竞态、`sys_user_pref.extra.aiFavorites` 写闸幂等收藏上限 30、前端多轮开关/新对话/收藏与纯函数图表推荐+懒加载 ECharts；`ai::` 73 passed、migration 2 passed、前端 56 passed）；b702 已落地 R6-X2（`POST /ai/chat/stream` 独立 SSE 端点、`stage/delta/result/error` 协议、上游流式解析与 JSON 兼容回退、`GuardedEventStream` 许可持至流释放且断开即归还、前端默认流式与停止取消；`ai::` 83 passed、权限 61 passed、docs 7 passed、前端 6 文件 68 passed）；b703 已落地 R6-P（`provider` 受控枚举 `openai/custom/anthropic/gemini` fail-closed；Anthropic Messages API 与 Gemini generateContent 原生非流式/SSE/JSON 回退；连接测试与健康探活按 provider 分派鉴权头；前端四选项与默认值联动；`ai::` 96 passed、outbound guard 12 passed、权限 61 passed、docs 7 passed、前端 3 文件 64 passed + 静态守卫 157 文件 905 passed）；真实模型冒烟仍需真实 OpenAI 兼容/Anthropic/Gemini 端点（业务方 key 或本机兼容服务） |
| 4 | **E3 云托管 Redis CA 真实环境**（b687/b688/b691/b692/b693 已闭环单端点 TLS/mTLS、浏览器残余、握手诊断、CI 矩阵、Sentinel、Cluster 分片拓扑） | P2（外部云凭据） | 剩余仅云托管 Redis CA 真实环境；本机/容器矩阵与 CI 已清零 |
| 5 | **R4 云 KMS SDK 原生 provider** | P3（外部云凭据/依赖许可） | 现有 `[secrets] env\|file\|vault` + 云 CSI/Vault Agent 落盘等价可用；原生 SDK 需真实云凭据与依赖审批 |
| 6 | ~~**R6-X2 SSE 流式输出**（并发许可持至流结束、断开释放）~~ ✅ **b702 已完成** + ~~**R6-P 原生 provider**（Anthropic/Gemini）~~ ✅ **b703 已完成**；R6-X1 多轮/图表/收藏 ✅ b701 已完成 | P3（体验/按需）已完成 | R6-X2 已由 b702 真实落地（`POST /ai/chat/stream`、`GuardedEventStream` 许可生命周期、前后端流式协议与取消回归；`ai::` 83 passed、前端 68 passed）；R6-P 已由 b703 真实落地（受控枚举 + OpenAI 兼容/Anthropic Messages/Gemini generateContent 三协议原生非流式与 SSE 流式、连接测试/健康探活分派、前端配置联动；`ai::` 96 passed、前端 64 passed + 静态守卫 905 passed）；本机可执行代码项清零 |
| 7 | **R3 ABAC/OPA、R5 高级 BPMN/BI** | P3（需产品/商业立项） | 侵入全鉴权链或全新 XL 子系统，当前无明确需求；R6-S 复用既有 DP-01 不等于 ABAC/OPA 立项 |
| 8 | ~~R1 M1–M5、R2、Kafka TLS/SASL、M4 CI 容器化~~ | 已完成 | R1 全部阶段（b682/b684/b685/b689/b690）与 R2（b683）已闭环，远端 CI 由 b694 验证 `mq-integration` / `redis-integration` 通过 |

> 已完成基线：b682 落地 **R1 M1–M3 纵向闭环**，b683 落地 **R2（跨实例 WS 总线指标）**，b684 落地 **R1 M5（管理面/死信重放/能力位/健康探针/告警与 runbook）**，b685 落地 **R1 M4（RabbitMQ/Kafka/NATS JetStream 可选外部驱动，真实 broker 联调）**，b687 落地 **E3 单端点 Redis TLS/mTLS 真实联调与 rustls CryptoProvider 启动 panic 修复**，b688 落地 **E3 浏览器残余小边界（F168 真实 WebSocket `siteMessage` 推送刷新 Navbar 角标/收件箱同步刷新、F167 租户 403/菜单不可见/直达 404 且零 MQ 接口请求）**，**b689 落地 Kafka TLS/SASL（四协议枚举、PLAIN/SCRAM-SHA-256/512、CA/mTLS、密钥 env/file 注入、Debug/错误脱敏与真实 Kafka 3.9.0 五正向三负向联调）**，**b690 落地 M4 CI 容器化（`scripts/mq_it_ci.sh` 真实 RabbitMQ/NATS/Kafka 多协议容器 `run` 8/8 + 根仓 `ci.yml` `mq-integration` job），**b691 落地 E3 握手失败细粒度诊断（`RedisInitFailureKind` 11 类稳定诊断码 + `init_redis` 单次建连预检 fail-fast）、`scripts/redis_it_ci.sh` 真实 Redis TLS/mTLS 正向 3/负向 6 容器矩阵 9/9 与根仓 `ci.yml` `redis-integration` job（现 14 job / `release-gate` 12 阻断）**。结论：MQ 路线图全部阶段与仓库内 CI 载体闭环，E3 单端点握手诊断、CI 矩阵与本机可闭环浏览器面清零；E1 根仓 GitHub Actions 已由 b694 在公共根仓 `stepbylabs/stepby` 真实执行多轮（终轮 run `53053409693`）并逐条修复 Linux runner 专属失败、clean-clone/fresh-clone 文档门禁、axum 独立仓父仓契约软链与前端 teardown 竞态，若以全局上线为目标，后续优先推动 E2 外部凭据/账号与云托管 Redis CA 外部前置到位；，b692 已完成 Sentinel 多主机发现与真实故障切换透明恢复（真实 1 主 1 从 2 哨兵 TLS 容器 FAILOVER 后既有连接透明刷新 + 未知 master fail-fast 85ms，CI `redis-integration` 10 steps）；b693 已完成 Redis Cluster 分片拓扑（`cluster-async` + `RedisConnection::Cluster` + `scripts/redis_cluster_it_ci.sh` 真实 3 主 3 从 TLS 3/3 + CI 第 11 step）；剩余仅云托管 CA 真实环境待外部凭据。任何 provider 实现都基于真实驱动与真实联调，禁止以占位/假实现充数。b696 已完成 E2a 公开外部服务真实联调（25/25 PASS：Ethereal SMTP/IMAP、httpbin WebHook、Duende OIDC、真实 Alertmanager firing/resolved）并修复取消安全/去重键/queued 分类；剩余 E2b 企业凭据与试点用户、E3 云托管 Redis CA 外部凭据。**b697 复核纠正 R6 口径：NL2SQL 已在 v4.1/AI-01/AI-02 实现并默认关闭（后端 7 模块、11 个 HTTP 操作、三层开关、SQL 守卫、历史/导出/重放、前端面板/配置/历史页、`cargo test --lib ai::` 44 passed），不再“暂缓”；改为 R6-S 安全硬化（敏感列/默认白名单、DP-01 数据权限、软删过滤，P1 本机可执行优先）→ R6-U 语义增强 / R6-Q 配额与指标（P2）→ R6-X/R6-P 体验与 provider（P3），详见 `docs/optimization/nl2sql-review-2027-01-01.md`。**b698 已完成 R6-S 安全硬化（S1 敏感列+默认白名单 10 表收紧、M2 字段级隐藏列、S3 软删过滤、S2 DP-01 角色 data_scope + sys_data_rule 注入；`ai::` 55 passed / 0 failed、migration 3 passed、前端 9 passed，详见同报告 §8）；b699 已完成 R6-Q 配额与成本治理（`SharedStore::add_with_ttl` 原子加减（local CAS + Redis Lua）、租户/用户日请求数与 token 估算配额、429 + Retry-After / 503 fail-closed、`stepby_ai_requests_total`/`stepby_ai_tokens_total`/`stepby_ai_request_duration_seconds` 秒级直方图与 `stepby-ai` 告警组、管理历史用量聚合、`sys.ai.*` 四配额热键与治理登记、前端配置页配额表单与历史页用量卡片；详见同报告 §9）。b701 已完成 R6-X1（多轮会话上下文 3 轮裁剪、成功历史 await 落库、`sys_user_pref.extra.aiFavorites` 常用问题收藏、结果图表纯函数推荐/切换与懒加载 ECharts；`ai::` 73 passed / 0 failed、migration 2 passed、前端 56 passed，详见同报告 §11）；R6-X 拆分 X1 已交付后，b702 已完成 R6-X2 SSE 流式（`POST /ai/chat/stream` 四类事件、上游 OpenAI 兼容 SSE 解析与非流式 JSON 兼容、`GuardedEventStream` 许可持有至响应体释放且断开即归还并中止上游、预检/配额/守卫/受控重写/隐藏列/语义层全链路复用、前端默认开启流式与停止取消；`ai::` 83 passed / 0 failed、权限 61 passed、docs 7 passed、前端 6 文件 68 passed，详见同报告 §12）；b703 已完成 R6-P 原生 provider（受控枚举 `openai/custom/anthropic/gemini`、Anthropic Messages API 与 Gemini generateContent 原生非流式/SSE/JSON 回退、连接测试与健康探活按 provider 分派鉴权头、前端四选项与默认值联动；`ai::` 96 passed / 0 failed、outbound guard 12 passed、权限 61 passed、docs 7 passed、前端 3 文件 64 passed + 全量静态守卫 157 文件 905 passed，详见同报告 §13）；E2b 仍为 P1 业务方外部前置；本机可执行代码项已清零（真实 LLM 冒烟仍需真实端点凭据）。b704 质量扫描完成（会话/台账复核无本机未完成代码项后，全项目扫描修复 AI 问数预算 3×timeout+30s 与 `/ai/chat` 长档、`aiChat` 390s+AbortSignal 与面板卸载取消、连通测试统一 60s、SSRF DNS 5s 上限、SIEM 单轮 panic 隔离与 OTLP 关闭异常留痕；`ai::` 98 passed、timeout 12 passed、ssrf 20 passed、siem 7 passed、otlp 20 passed、前端 4 文件 21 passed + 静态守卫 158 文件 910 passed，详见同报告 §14）。**

### 4.3 b709 外部阻塞推进记录（2027-01-02）

- **G7 真实 LLM 端到端问数**：本机真实 Qwen2.5-1.5B-Instruct GGUF + node-llama-cpp OpenAI 兼容服务，入仓探针 `stepby-axum/scripts/verify_b709_g7_real_llm.py` **19/19 PASS**（`_logs/b709_g7_results.json`）：非流式问数真实生成并执行 `SELECT COUNT(*) AS total FROM sys_post LIMIT 100` → `total=5`（1283+14=1297 tokens）、SSE `stage/delta/result` 顺序与真实 delta/SQL/usage、历史 API/DB 双留痕均通过。修复真实缺陷：`POST /system/aiConfig/test` 草稿 provider/model 留空不再被 DTO `min=1` 拦 400，`update()` 显式拒绝空白、`test_connection` 空白回落已存值；探针在隔离库按生产 `enc3:k1` 信封封装 api_key，不放宽 `127.0.0.1` SSRF 拦截。R6 的“真实 LLM 冒烟”本机阻塞解除；生产仍建议企业真实模型端点做质量/容量评估。
- **R4 真实 Vault 外部密钥联调**：官方 HashiCorp Vault v2.2.3 dev TLS + KV v2 + token_file，入仓探针 `stepby-axum/scripts/verify_b709_r4_vault.py` **15/15 PASS**（`_logs/b709_r4_results.json`）：保存配置信封密封、同/跨重启解密掩码、换错主密钥不泄露旧 secret、错 token 403、错 CA/不可达 fail-closed。修复真实缺陷：`unseal_sensitive_for_credential` 严格凭据解密替代 AI 配置/上传 S3 secret_key 读路径的宽松展示解密，换错 `CONFIG_ENC_KEY` 不再把 `enc3:` 密文当明文凭据或回显密文片段。路线图 R4 原“云 KMS SDK 原生 provider / 无本地凭据无法真实联调”更新为：**既有 `[secrets].provider=vault` 已用真实 Vault 完整联调通过**；云 KMS 原生 SDK 仍属 P3，需真实云凭据/依赖审批。
- **E2b 企业通道与试点用户**：入仓 `stepby-axum/scripts/verify_b709_e2b_external_channels.py`，`--wecom-official-test` 用微信开放文档公开固定测试企业凭据真实调用企微 `gettoken` 成功（`errcode=0/expires_in=7200/token_len=214`，标记 `scope=vendor_public_test_credential`），结果 `ok=1 fail=0 blocked=7`（`_logs/b709_e2b_probe.json`）；企业应用凭据/群机器人 webhook/真实企业 IdP/5–10 名试点用户仍为业务方外部前置。能力边界：OAuth provider 为 `github/gitee/wecom/oidc`，消息通道为 `email/sms/site/wecom_robot/dingtalk_robot`；飞书/钉钉/公众号未实现用户 OAuth 登录，不承诺为试点登录通道。手册见 `docs/optimization/pilot-external-readiness-2027-01-02.md`。
- **E3 云托管 Redis TLS**：入仓 `stepby-axum/scripts/verify_b709_e3_cloud_redis_tls.py` 按 `STEPBY_REDIS_TLS_IT_*` 契约真实 TLS/CA/mTLS + AUTH/PING/SELECT/SET/GET/DEL，缺云连接串 `BLOCKED` 退出 2；本机隔离真实 Redis 7 TLS 容器正向 **9/9**（`_logs/b709_e3_local_tls_probe.json`）、`EXPECT=reject` **4/4**（`_logs/b709_e3_probe_reject.log`）；根仓 `scripts/redis_it_ci.sh` 证书补 SKI/AKI。云托管 Redis 连接串与 CA 仍为外部前置，未冒充云实例通过。
- **R3 / R5 定位复核**：新增 `docs/optimization/r3-r5-positioning-review-2027-01-02.md`；按项目定位本轮**不落地 ABAC/OPA 或 BPMN/BI 新引擎、空壳开关/配置项**，记录后续立项方向（R3 统一策略决策契约 + 可选 enforcement adapter + 三层开关，影子评估→enforce、fail-closed；R5 先做流程状态事件/Webhook 标准化与 report_dataset 只读导出/外部 BI 连接集成点）及触发条件。
- **本节与主表关系**：主表 E2b/E3/R4/R6/G7 历史行保持 b696 及之前基线不改写；本节记录 b709 最新推进与剩余外部前置，详细验证与 Git/CI 见主台账 §118。
