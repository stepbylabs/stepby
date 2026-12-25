# b680 · 跨实例 WebSocket 实时推送总线（SharedStore Pub/Sub + 有界发布队列 + origin 去重）

> 轮次：b680（2026-12-25）｜范围：`stepby-axum`（共享态实时总线能力、`RedisStore` 专用 Pub/Sub 客户端、`WsHub` 跨实例扇出、启动接线、长驻订阅/发布 worker、真实 Redis 两端集成测试与单测）+ 文档。`stepby-vue` 零改动（帧格式与前端消费方不变）。
> 约束：所有优化必须真实实现，不允许占位/TODO/假功能/mock；真实 Redis Pub/Sub 双实例链路集成测试；四维同类横向检索；不触碰生产容器/主库/8080。

## 1. 核查、方案比较与落地

### 1.1 候选复核与选型

| 候选 | 核查结论 | 证据位置 | 判定 |
| --- | --- | --- | --- |
| P1 运行态/UNRUN 项（本轮不选） | 真实外部账号、平台凭据、试点用户验收与远端 CI 仍阻塞，本机无法真实闭环 | b663 §7 / b679 §3 | 维持阻塞 |
| P2/P3 已完成项（本轮不选） | 通知渠道/告警联动、WebHook 死信、Alertmanager 多路由、消息清理、告警与消息高级路由审查、WebAuthn 多 rp_id、SIEM、风险自适应认证、OTLP gRPC、OpenAPI 二期、三方言活库 smoke、站内信收件箱与实时提醒均已落地 | b659–b679 报告 | 保持 |
| b679 明确登记的跨实例推送缺口（选中） | b679 的 `WsHub` 仅覆盖**当前进程**连接：多副本部署时 A 实例产生的 `siteMessage`/`notice`/`flowTodo`/`taskProgress`/`forceLogout` 等推送到不了 B 实例上的在线连接；b679 报告 §3 与 `state.rs` 注释均把“Redis Pub/Sub 跨实例推送”列为未落地项 | `docs/optimization/admin-console-audit-2026-12-18-b679.md` §3；`src/state.rs` `WsHub` 注释；`deploy/README.md` 共享态档位告警段（b680 已更新） | **本轮实现** |
| ABAC/OPA、云 KMS、高级 BPMN/BI | 超 1 小时范围或需外部凭据/服务，无明确需求 | 历轮核查记录 | 不选 |

### 1.2 方案比较与采用

| 方案 | 取舍 | 结论 |
| --- | --- | --- |
| A：只在 `SysMsgService::notify_site_delivered` 里发布 `siteMessage` 帧 | 改动窄，但只补站内信一类推送；`notice`/`flowTodo`/`flowFinished`/`taskProgress`/`forceLogout` 等其它 `WsHub` 推送在多实例下仍只到本机，以后每加一类提示都要记得再写一次发布逻辑（同一判据多副本） | 弃 |
| B：`WsHub` 本地投递 + 有界队列自动扇出（`broadcast_to_user` / `broadcast_to_tenant` 两个唯一出口改一次，全部现有调用点零签名改动）；Redis 档经 Pub/Sub 发布最小帧，远端实例订阅后只投本地连接并按 `origin` 跳过发布者自己；local 档不启用总线（保持单进程语义） | 需要新增两个长驻 worker 与 Redis 专用订阅连接；但一次覆盖全部用户/租户定向推送入口，不重复造第二套发布路径，不改变任何业务 API/帧格式/前端消费方 | **采用** |
| C：引入消息队列/STOMP relay 等独立基础设施 | 新增外部依赖与运维面，超出“不新增配置/依赖、复用现有 Redis 共享态”的边界 | 弃 |

### 1.3 缺陷、根因与落地位置

| 面 | 根因与证据 | 落地实现 |
| --- | --- | --- |
| `SharedStore` 无实时总线能力，业务层不得裸用 Redis | AGENTS A.1：共享态用途必须先归入 `SharedStore` trait；`RedisStore` 只有命令 `ConnectionManager`（Pub/Sub 需要独占连接，混用会互相阻塞），且未保留可复用的 Pub/Sub 客户端；`build_redis_client` 原先私有，TLS 配置无法在订阅侧复用 | `src/shared_store/mod.rs` 增 `RealtimeSubscription`（封装 `BoxStream<'static, String>`，`recv()` 返回 `Option<String>`）与 trait 默认方法：`supports_realtime_bus() -> false`、`publish_realtime() -> Ok(0)`（local 档 no-op）、`subscribe_realtime() -> Err(...)`（默认 fail-closed，不伪装成功）；`src/shared_store/redis_store.rs` 增 `pubsub_client: Option<redis::Client>`、`with_pubsub_client` builder（保留 `new` 签名兼容全部测试替身）、`publish_realtime`（`PUBLISH` 走普通连接 + `utils::redis::cmd_timeout` 命令级超时）、`subscribe_realtime`（`get_async_pubsub` + `subscribe` 包在 `REDIS_CONN_TIMEOUT_SECS` 超时内；非 UTF-8 帧丢弃并 WARN，不中断订阅）；`src/db/redis.rs` 将 `build_redis_client` 放宽到 `pub(crate)`，`src/initialize/mod.rs` 用**同一份** `[redis]`/`[redis.tls]` 配置构造 Pub/Sub 客户端并 `.with_pubsub_client(...)` 注入 `RedisStore`（`rediss://` 与证书材料不绕过） |
| `WsHub` 只覆盖当前进程，且无实例标识/跨实例队列 | `src/state.rs` 的 `users: RwLock<HashMap<i64, Vec<WsConn>>>` 仅本进程连接；`broadcast_to_user`/`broadcast_to_tenant` 只遍历本地 `users`，多副本下其它实例在线用户收不到推送 | `src/state.rs` 增 `WS_REALTIME_CHANNEL = "stepby:ws:fanout"`、`WS_REALTIME_QUEUE_CAPACITY = 1024`、`WS_REALTIME_MAX_PAYLOAD_BYTES = 64*1024`、`RealtimeFanoutFrame { origin, scope, target_id, msg_type, data }`、唯一判据 `realtime_target_is_valid(scope, target_id)`（`user` 必须 `>0`；`tenant` 允许 `0` 平台租户、只拒负数；未知 scope 非法）；`WsHub` 增 `instance_id`（UUID v4）、`realtime_tx: Option<mpsc::Sender<RealtimeFanoutFrame>>`、`with_realtime_bus(&Arc<dyn SharedStore>) -> (Self, Option<Receiver>)`、`enqueue_fanout`（`try_send` 非阻塞，队列满 WARN 丢帧、worker 停止 debug）与 `apply_remote_frame`（同 `origin` 跳过防回环重复；按 scope 校验目标后只用 `ws_queue::deliver(Scope::User/Tenant)` 投本地连接）；`#[derive(Default)]` 改为手写 `Default`（随机 `instance_id`、无总线）；测试专用 `for_test_with_fanout`；`broadcast_to_user` 与 `broadcast_to_tenant` 在保持原函数体/`ws_queue::deliver` 形状锁不变的前提下，入口先 `enqueue_fanout` 再本地投递（本地即时性不受影响） |
| 缺少跨实例发布/订阅长驻 worker 与启动接线 | 需要发布队列消费者与 Pub/Sub 订阅循环；长驻循环必须可停机、单次操作有超时、panic 隔离、失败退避与留痕（AGENTS B.6），并登记 `fail_closed_guard` EXEMPT | 新增 `src/service/ws_realtime_service.rs`（`new_ws_hub`、`start_realtime_workers`、测试可停机版 `start_realtime_workers_with_shutdown`）：发布 worker 消费队列 → 序列化/大小上限校验 → `publish_realtime`（逐帧 `AssertUnwindSafe(..).catch_unwind()`，失败 WARN 不阻塞业务）；订阅 worker 建连（`REDIS_CONN_TIMEOUT_SECS`）→ 收帧（`SUBSCRIBE_IDLE_TIMEOUT=120s` 空闲看门狗，超时/`None` 重建连接探测半开连接）→ `parse_realtime_frame` fail-closed 校验（大小上限、origin ≤128、msg_type ≤64、scope/target 判据）→ 同源跳过 → `apply_remote_frame`；建连失败/断线按 `reconnect_backoff`（1s 起指数退避封顶 30s）重试并 WARN/ERROR 留痕；两个 worker 均订阅 `common::shutdown` 优雅停机。`src/initialize/mod.rs` 改为 `new_ws_hub(&store)` 并把队列接收端传给 `AppState` 组装后的 `start_realtime_workers(state.store.clone(), state.ws_hub.clone(), ws_realtime_rx)`（local 档返回 `false`，`rx=None` 零动作）；`src/service/mod.rs` 注册模块；`src/handler/fail_closed_guard.rs` EXEMPT 表新增 2 条自足理由 |
| 横向复核发现：平台租户 `tid=0` 公告会被正数校验误杀 | 初版 `apply_remote_frame`/`parse_realtime_frame` 写成 `target_id > 0`，而 `WsConn::tenant_id` 明确平台操作者为 `0`，`broadcast_to_tenant(0, "notice", ..)` 是平台公告合法路径；远端实例会把平台公告帧判非法丢弃（本机有、远端无，多实例行为分裂） | 抽出 `realtime_target_is_valid(scope, target_id)` 单源判据：`user` 要求 `>0`、`tenant` 要求 `>=0`；`parse_realtime_frame` 与 `apply_remote_frame` 共用；单测补平台租户帧解析合法与远端投递用例、负租户/零用户仍拒绝 |

### 1.4 同类横向检索（四维）

- **同判据**：目标合法性唯一收敛到 `src/state.rs::realtime_target_is_valid`（`parse_realtime_frame` 校验与 `apply_remote_frame` 投递共用，无第二份 scope/id 规则）；同源去重在 worker `handle_realtime_payload` 与 `WsHub::apply_remote_frame` 各守一道（外层快速跳过，内层防测试/其它调用者绕过）；帧大小上限 `WS_REALTIME_MAX_PAYLOAD_BYTES` 发布前与解析时双侧校验（发布侧防超限帧入频道、订阅侧防被污染频道占内存，双检为纵深防御非规则分叉）；`SharedStore` 新增两方法为默认实现，`LocalStore` 无需实现即保持 fail-closed/空操作，`RedisStore` 是唯一实现。
- **同入口**：全仓 `broadcast_to_user` / `broadcast_to_tenant` 调用点逐个复核——`handler/flow_handler.rs:44,57`（`flowTodo`/`flowFinished`）、`handler/monitor_online_handler.rs:552,738,910`（`forceLogout`）、`handler/sys_user_handler.rs:699`（`flowTodo`）、`service/sys_task_service.rs:445`（`taskProgress`）、`service/sys_notice_service.rs:489,769,867`（`notice`，含平台租户 0）、`service/sys_msg_service.rs:762`（`siteMessage`）、`integration_tests/ws.rs`（测试直调）、`handler/ws_handler.rs` 形状锁夹具（源码文本，不运行）；`AppState::broadcast_to_user` / `broadcast_to_tenant` 是 `WsHub` 同名方法的转发壳，所有入口自动获得跨实例扇出，无绕过 `WsHub` 的裸连接表读写；单测里自建的 `WsHub::default()` 无总线，保持纯本地语义。
- **同渲染分支**：前端帧格式不变（远端 `apply_remote_frame` 同样用 `WsMessage::new(msg_type, data)` 生成 `{"type","data","timestamp"}`，序列化时间戳按远端收到时重新生成），既有订阅方（`siteMessage` 的 Navbar/我的消息页、`notice`、`taskProgress`、`forceLogout`、`flowTodo`/`flowFinished`）零改动；`stepby-vue` 无文件修改、无需重跑前端构建/全量 vitest（b679 已验收的消费逻辑直接兼容）。
- **同共享工具/配置**：`SharedStore` trait 新方法带默认实现，未破坏任何测试替身；`RedisStore::new` 签名保留，新增 `with_pubsub_client` 仅生产 `initialize` 接线；不新增配置项/环境变量/依赖/Redis 键空间（仅新增一个 Pub/Sub 频道名，不落键、不占 DB 槽）；不新增表/迁移/HTTP 路由/权限键；`redis_conn` 仍仅限 `rate_limit` Lua 令牌桶，`ws_realtime_service` 全程走 `SharedStore` 不裸用 Redis；`build_redis_client` 是 TLS 唯一构造点（订阅客户端不绕过 `[redis.tls]`）；`fail_closed_guard` 两个新 spawn 以自足理由登记，`directed_ws_queue_contracts_are_all_closed` 形状锁通过（保留 `ws_queue::deliver` 与 `ws_queue_snapshot` 原名/原体）。

## 2. 测试、门禁与验证

- 单元测试：`cargo test --lib --offline ws_realtime_service` **3 passed / 0 failed（0.15s，`_logs/b680_unit_realtime2.log`）**——`parse_realtime_frame_rejects_dirty_payloads`（合法用户帧/平台租户 0 帧通过；非法 scope、零用户、负租户、空 origin、空 msg_type、坏 JSON、超 64KB 帧全部拒绝）、`user_broadcast_fans_out_to_remote_hub_and_skips_origin_loopback`（A 本机即时收 + 队列产出帧 → B 模拟远端收到同帧、A 同源回环跳过不重复、脏帧返回 false）、`tenant_broadcast_fans_out_only_to_remote_same_tenant_connections`（租户 7 两连接都收到、租户 8 不收到；平台租户 0 帧合法且远端 tenant_id=0 连接收到）。
- 真实 Redis 端到端集成测试：`cargo test --lib --offline integration_tests::sys_msg::test_ws_realtime_fanout_cross_instance_via_redis -- --nocapture` **1 passed / 0 failed（5.16s，`_logs/b680_ws_realtime_it2.log`）**。用例在临时密码 Redis 容器 `stepby-test-redis-b680`（`127.0.0.1:6379`，与生产容器无关）下构造两个独立 `RedisStore`（各自独立 `redis::Client` Pub/Sub 客户端）与两个 `WsHub`（独立 instance_id）并真实启动发布/订阅 worker：① 用循环重试就绪探测确认 B 已订阅后，A `broadcast_to_user` 同时命中 A 本机连接与 B 远端连接（`siteMessage`/`logId=680001` 一致），A 不因总线回环重复收到；② A `broadcast_to_tenant(900777, "notice", ..)` 只命中 B 上同租户两连接、租户 900778 连接不收到；结束发送独立 shutdown watch 优雅停止 worker。
- 既有回归：`test_site_message_ws_push_chain` **1 passed（4.53s，`_logs/b680_site_push_test.log`）**、`background_spawn_tasks_are_guarded_or_explicitly_exempted` **1 passed（1.63s）**、`directed_ws_queue_contracts_are_all_closed` **1 passed（0.09s）**。
- 全量后端回归：临时密码 Redis 容器 `stepby-test-redis-b680` 下单独运行 `cargo test --lib --offline` **3735 passed / 0 failed / 1 ignored（480.30s，TEST_EXIT=0，`_logs/b680_full_backend.log`）**（较 b679 的 3731 passed 净增 4：本批新增 3 条单测 + 1 条真实 Redis 集成测试）。
- 格式：`cargo fmt --all -- --check` EXIT=0（`_logs/b680_fmt.log`；Clippy 修复后复跑 `_logs/b680_fmt2.log` EXIT=0）。
- Clippy：`cargo clippy --offline --lib --tests --bins -- -D warnings` 首跑 EXIT=101，暴露 4 条**既有** lint（非 b680 新增代码）：`src/service/sys_oauth_service.rs` 3 处 `.ok_or_else(&state_invalid)` / `.ok_or_else(&handoff_invalid)` 对闭包多余借用（`clippy::needless_borrows_for_generic_args`），`src/utils/crypto.rs` 在 `#[cfg(test)] mod crypto_tests` 之后定义 `pub struct OnlineSession`（`clippy::items_after_test_module`）。已真实修复：三处去掉多余 `&`（闭包为 Copy，行为不变）；把 `OnlineSession` 定义连同文档注释移到 `crypto_tests` 之前（只调整项顺序，无逻辑改动）。复跑 **EXIT=0，0 warning / 0 error（2m58s，`_logs/b680_clippy2.log`）**；定向回归 `crypto_tests` **32 passed / 0 failed（`_logs/b680_crypto_tests.log`）**、`sys_oauth` **36 passed / 0 failed（`_logs/b680_oauth_tests.log`）**。
- 静态矩阵：`_logs/b680_run_static.ps1` → **39/39 步骤 EXIT=0（`_logs/b680_static_audits.log`，`STATIC_SCRIPT_EXIT=0`）**（Clippy 修复后复跑最终状态，含 `config_parity --gate` 结构体 44 / 代码侧键 226 / 模板键 198 / 不可判定 95、`openapi_route_audit`、`ts_export_audit` 89/89、`link-audit --gate`、`rust_hygiene --gate/--gate-qualified` 等全部通过；首轮与 cargo test 并发时 `ts_export_audit` 曾等待编译锁，非代码失败）。
- 手工守卫：**11/11 EXIT=0（`_logs/b680_manual_guards.log`）**——文档落盘后复跑，`doc_delta_guard` 采集到本轮未提交差异 4 份 `.md`（新增 109 行 / 删除 5 行，根仓视角）并 EXIT=0；首跑 EXIT=2 是当时尚无 `.md` 差异的“无可判对象”，非缺陷。
- 文档门禁：**PASS 7 / FAIL 0 / UNRUN 0（167s，EXIT=0，`_logs/b680_gates_doc.log`）**；Graphify：**EXIT=0（52284 nodes / 109939 edges / 1799 communities，`_logs/b680_graphify.log`）**；提交前悬挂审计：**EXIT=0（合计 20 枚既有基线无新增，`_logs/b680_dangling_pre.log`）**；提交后悬挂审计、容器清理与三仓核验见 §4。

## 3. 影响面、文档与未验证边界

- 文档同步：新建本报告；主台账 `docs/optimization/admin-console-audit-2026-12-18.md` 新增 §89；`CHANGELOG.md` 顶部新增 b680 条目；`stepby-axum/docs/testing-guide.md` 追加 b680 附录；`deploy/README.md` 共享态档位段更新跨实例 WS 总线说明（b679 原文“仅本实例”已修正）。
- 代码影响面：`stepby-axum` 共 12 个文件——b680 总线 9 个代码文件（`src/db/redis.rs`、`src/shared_store/mod.rs`、`src/shared_store/redis_store.rs`、`src/state.rs`、`src/service/ws_realtime_service.rs` 新增、`src/service/mod.rs`、`src/initialize/mod.rs`、`src/handler/fail_closed_guard.rs`、`src/integration_tests/sys_msg.rs`）+ 2 个既有 Clippy 修复文件（`src/service/sys_oauth_service.rs`、`src/utils/crypto.rs`）+ `docs/testing-guide.md` 附录；`stepby-vue` 零改动。无新配置项/环境变量/依赖/表/迁移/HTTP 路由/权限键；Redis 侧新增 1 个 Pub/Sub 频道 `stepby:ws:fanout`（无键、无持久化）。
- 兼容性：`SharedStore` 新方法带默认实现，`LocalStore` 与既有测试替身零改动；`RedisStore::new` 签名保留，仅 `initialize` 追加 `.with_pubsub_client(...)`；`WsHub::default()` 本地语义不变，新增 `with_realtime_bus` 仅生产 `initialize` 使用；`AppState` / `SysMsgService` / `JobScheduler` 等既有构造签名零改动（扇出发生在 `WsHub` 内部，b679 的 hub 注入链无需重接）；前端零改动。
- 行为边界：跨实例总线是 best-effort 提示通道——本地有界队列满或 Redis 不可用时仅丢弃该帧并 WARN，本机投递与业务请求不受影响；订阅断线按指数退避自动重连，空闲 120s 重建连接探测半开；远端实例按 `origin` 跳过发布者自己防重复；`local` 档（单进程/多副本共享 DB 但无 Redis）没有跨实例总线，保持既有本实例语义；`forceLogout`/`notice` 等既有帧的 `data` 现会经内部 Redis Pub/Sub 传输，信任边界与 Redis 共享态一致（Redis 本就承载会话/令牌状态）；`siteMessage` 仍只有 `action=received`+`logId`，权限与权威数据仍由登录态 HTTP 接口校验。
- 未验证边界：GitHub 远端 CI（根仓无远端）未触发；P1 真实外部账号/平台凭据/试点用户验收仍阻塞；真实多主机跨网络 Redis 集群（TLS/mTLS 集群形态）未做独立联调，仅验证了单机密码 Redis 上两个独立订阅客户端/实例的端到端链路与既有 TLS 构造点复用；未做真实浏览器 E2E（前端零改动）；未新增跨实例订阅指标（沿用既有 `stepby_ws_queue_total`，发布/订阅失败有 WARN/ERROR 日志与连接重建，不引入新 Prometheus 指标族）。

## 4. 三仓提交与收尾

- `stepby-axum`：代码提交 `a0e5e88899cd22f9d499c9ddf78b49ef5ed6b823`（`a0e5e88`，11 files / +1082 / -56，含 b680 总线 9 个代码文件 + `sys_oauth_service.rs` 3 处闭包多余借用修复 + `crypto.rs` `OnlineSession` 项顺序修复）；docs 回填提交 `0275309a7b34a951a7025083c11b8392be19f9f8`（`0275309`，1 file / +7，`docs/testing-guide.md` 回填全量/Clippy/门禁/悬挂与代码提交实测结果），最终 gitlink 指向 `0275309`。
- `stepby-vue`：无改动（保持 b679 基线 `01693161d28c77b95eaa17d4fc072c6b6b6e0960`，工作区 clean）。
- `root` 主提交：`33bc8b12d70bf40d918a02a3df1f3627250756bb`（`33bc8b1`，5 files / +115 / -6，含 gitlink `stepby-axum → 0275309`、`stepby-vue → 01693161`、新建本报告、主台账 §89、`CHANGELOG.md` 顶部 b680 条目、`deploy/README.md` 跨实例总线说明）。
- 提交后悬挂审计：**EXIT=0（合计 20 枚既有基线无新增，未产生 lint-staged 备份，`docs/optimization/dangling-audit-baseline.json` 未变，`_logs/b680_dangling_post.log`）**；临时 Redis 容器 `stepby-test-redis-b680` 已移除（`LEFTOVER` 为空，`stepby-backend`/`stepby-frontend`/`stepby-postgres-prod`/`stepby-redis-prod` 保持运行，`_logs/b680_container_cleanup.log`）。
- root 定稿文档提交（本轮 `docs(root,b680)` 收尾提交）：回填 root 主提交哈希 `33bc8b1`、提交后悬挂审计、容器清理与三仓 clean / stash 空 / gitlink 一致核验（`_logs/b680_git_verify.log`）。