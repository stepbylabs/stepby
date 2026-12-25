# b679 · 站内信实时提醒（WsHub 共享 + 送达后定向 `siteMessage` 提示帧 + 前端回源刷新）

> 轮次：b679（2026-12-25）｜范围：`stepby-axum`（WsHub 抽取/注入/站内信送达推送/重试推送/测试）+ `stepby-vue`（WS 类型、Navbar 角标、我的消息页、守卫锁与单测）+ 文档。
> 约束：所有优化必须真实实现，不允许占位/TODO/假功能/mock；真实 HTTP+WS 链路集成测试；四维同类横向检索；不触碰生产容器/主库/8080。

## 1. 核查、方案比较与落地

### 1.1 候选复核与选型

| 候选 | 核查结论 | 证据位置 | 判定 |
| --- | --- | --- | --- |
| P1 运行态/UNRUN 项（本轮不选） | 真实外部账号、平台凭据、试点用户验收与远端 CI 仍阻塞，本机无法真实闭环；不选 | b663 §7 / b678 报告未验证边界 | 维持阻塞 |
| P2/P3 已完成项（本轮不选） | OpenAPI 已收口（b675）、告警路由审查已收口（b677）；P3 WebAuthn 多 rp_id（b671）、SIEM（b672）、风险自适应认证（b673）、OTLP gRPC（b674）、MySQL 8 smoke（b676）、站内信收件箱（b678）均已落地 | b671–b678 报告 | 保持 |
| b678 直接链路补全：站内信实时提醒（选中） | 站内信发送端已落库、收件箱可读，但真实送达后在线用户没有推送：Navbar 未读角标与「我的消息」页只能手动刷新/重进才更新，消息链路缺最后一段 | `src/service/sys_msg_service.rs`（送达只写日志）、`stepby-vue/src/layout/components/Navbar.vue`（仅挂载/展开取未读）、`profile/messages.vue`（仅挂载取数） | **本轮实现** |
| ABAC/OPA、云 KMS、高级 BPMN/BI | 超 1 小时或需外部凭据/服务，不满足本轮范围 | 历轮核查记录 | 不选 |

### 1.2 方案比较与采用

| 方案 | 取舍 | 结论 |
| --- | --- | --- |
| A：前端定时轮询未读数 | 有延迟与无谓请求，需新增生命周期与退出条件，管理端空闲时也持续打接口 | 弃 |
| B：复用全局 `broadcast` 广播站内信 | 会把含用户信息的帧发给所有在线者，违背 P0-2 越权广播修复（b676 前已收口的定向消息语义） | 弃 |
| C：复用现有 `WsHub` 定向推送 `siteMessage` 最小提示帧（只带 `action=received` + `logId`，不携带主题/正文），前端收到后回源拉取收件箱与未读数，权限/租户仍由 HTTP 登录态决定 | 无新增表/迁移/HTTP 路由/配置；不泄露正文；与既有 `flowTodo`/`taskProgress` 定向语义同源；多实例下只覆盖当前进程连接（与既有定向消息一致，不虚称跨实例）；离线/跨实例漏推由重进页面/下拉展开/重新进入收件箱时回源兜底 | **采用** |

### 1.3 缺陷、根因与落地位置

| 面 | 根因与证据 | 落地实现 |
| --- | --- | --- |
| 状态持有者绑定在 `AppState`，后台任务无法拿到同一份连接注册表 | `AppState.ws_users` 是 `RwLock<HashMap<i64, Vec<WsConn>>>`，调度器内建任务各自 `SysMsgService::new` 时没有 WS 连接表，站内信送达后无处推送；若各服务各建一份注册表则永远推不到真实连接 | `src/state.rs` 抽出 `pub struct WsHub`（保留原锁中毒容错与 `ws_queue::deliver` 唯一通道），方法 `register/unregister/broadcast_to_user/broadcast_to_tenant/queue_snapshot`；`AppState` 字段改为 `pub ws_hub: Arc<WsHub>` 并委托原方法；新增 `AppState::new_with_ws_hub(..., ws_hub)`，原 `AppState::new(...)` 委派并自建空 hub（集成测试调用点无需改动）；`AppState::new_with_ws_hub` 给 `alert_service`、`msg_service`、`flow_service`、`report_service` 注入同一 `Arc<WsHub>` |
| 站内信送达无提示 | `SysMsgService` 没有 WS 依赖，`send_resolved`（首投）与 `retry_loaded_logs`（重试）落库后只返回 | `src/service/sys_msg_service.rs` 新增 `ws_hub: Option<Arc<WsHub>>`、`with_ws_hub`/`set_ws_hub` 与私有 `notify_site_delivered(&self, channel, log_id, to_addr, delivered)`：仅 `channel.channel_type=="site"` 且 `delivered` 才向 `to_addr` 数字用户 id `broadcast_to_user(user_id, "siteMessage", json!({"action":"received","logId":log_id}))`；无 hub/非法 id 静默跳过。`send_resolved` 在 `insert` 成功、`deferred_error` 返回判断之后调用（`delivered = status=='0' && send_time.is_some()`）；`retry_loaded_logs` 重试循环在 `update` 成功后、`terminal_dead` 判断前以同样判据调用，覆盖 `retry_logs` 与 `retry_pending` 两条重试入口 |
| 后台任务与调度器未接线 | 消息重试、报表订阅、告警评估、流程超时扫描都在 `JobScheduler` 内置任务闭包里独立构造服务；`AlertmanagerService` 在 handler 每次请求构造 | 外层 Service 透传 builder：`SysAlertService::with_ws_hub`、`SysReportService::with_ws_hub`、`AlertmanagerService::with_ws_hub` 各调用 `msg_service.set_ws_hub`；`src/handler/alertmanager_handler.rs` 构造 `AlertmanagerService` 后接 `.with_ws_hub(state.ws_hub.clone())`；`src/service/sys_alert_service.rs::alert_eval_once(db, store, config, ws_hub)` 按 `Some` 构造带 hub 的 `SysAlertService`（保持 `try_enter`/`let _gate =`/`service.evaluate_all()` 形状锁不变），`register_alert_eval_task` 透传；`src/scheduler/mod.rs` 新增 `JobScheduler::new_with_ws_hub(...)`（保留 `new`/`new_without_builtin_crons` 自建空 hub），`build(..., ws_hub, register_builtin_crons)` 按 `bool` 在末尾保持既有形状锁判定（`builtin_cron_registration_has_two_explicit_entry_points` 断言同步改为 3 处 `Self::build(` 并增加 `new_with_ws_hub` 委派标志断言），`register_builtin_scheduled_jobs` 增参并克隆给 4 个内置任务（消息重试、报表订阅、告警评估、流程超时扫描）；`src/initialize/mod.rs` 先建 `let ws_hub = Arc::new(WsHub::default())`，调度器与 `AppState` 共用同一 `Arc` |
| 前端只支持旧 WS 消息类型且不刷新 | `stepby-vue/src/utils/websocket.ts` 的 `WsMessageType` 不含 `siteMessage`；`Navbar.vue` 只在挂载/下拉展开时取未读数；`profile/messages.vue` 只在挂载时拉取列表与未读数 | `websocket.ts` 增 `'siteMessage'`；`Navbar.vue` 导入 `wsService`，`handleSiteMessage` 触发 `loadMyMessageUnread()`（复用 `createLatestGuard`，不新增轮询），`onMounted` 订阅、`onUnmounted` 解绑；`messages.vue` 用 `useActivatedEvents()` 的 `guard('siteMessage', () => { void loadUnread(); void loadList() })` 生成处理器（缓存页失活期记账、回来补一轮），`onMounted` 订阅、`onUnmounted` 解绑；收到帧后回源调用登录态接口取权威未读数/列表；Navbar 为布局常驻组件，按 `activatedEvents.guard.test.ts` 既有豁免模型登记自足理由（结构上不会 deactivated 的全局入口） |

### 1.4 同类横向检索（四维）

- **同判据**：站内信推送判据唯一收敛在 `SysMsgService::notify_site_delivered`（仅 `channel_type=="site"` 且 `delivered`，`to_addr` 为合法数字用户 id 才推），`send_resolved` 与 `retry_loaded_logs` 共用同一函数与同一送达判据 `send_time.is_some()`（与 b678 收件箱同源，不写状态字面量比较，满足 b150 单源锁）；全仓检索站内信发送/重试入口仅此两处调用 `notify_site_delivered`；前端 `siteMessage` 帧不携带正文/计数，所有消费方（Navbar、messages 页）只把它当「有变化」信号回源取权威值，无第二套本地计算未读的判据。
- **同入口**：站内信模板驱动投递方（`sys_flow_service` 审批抄送、`sys_report_service` 报表订阅、`alertmanager_service` 告警通知、`sys_msg_handler` 手动发送、`export_preset_service` 导出订阅通知）全部经 `SysMsgService::send/dispatch/send_resolved` 或重试路径（同一 `SysMsgService` 实例）落库，因此统一受推送接线覆盖；`SysAlertService::new` / `SysReportService::new` / `AlertmanagerService::new` 的所有生产构造点（`state.rs`、`scheduler/mod.rs` 内置任务、`alertmanager_handler.rs`、`alert_eval_once`）已逐个复核并注入同一 `Arc<WsHub>`，单测/集成测试自建构造点保持不注入（空 hub，不推送）；`AppState::new` 与 `JobScheduler::new`/`new_without_builtin_crons` 保留原签名并自建空 hub，`initialize` 生产入口唯一使用 `new_with_ws_hub`。
- **同渲染分支**：前端所有 `wsService.on('siteMessage', ...)` 订阅点共 2 处：`Navbar.vue`（布局常驻全局角标，登记 `activatedEvents.guard.test.ts` EXEMPTIONS 并写自足理由）与 `profile/messages.vue`（可能被路由缓存，走 `useActivatedEvents` 守卫生成器，失活不丢帧、回屏补一轮）；两处均在 `onUnmounted` 用同一处理器引用 `off` 解绑，无残留监听；后端 `WsHub::broadcast_to_user` 仍只向目标 user_id 的连接写帧。
- **同共享工具/配置**：`WsHub` 是原 `AppState.ws_users` 同一实现的迁移（无第二份注册表、`ws_queue::deliver` 仍为唯一投递通道）；无新增表/迁移/HTTP 路由/权限键/配置项/环境变量/依赖/Redis 键；`AppState` 构造签名保持兼容（新增 `new_with_ws_hub` 供生产装配，测试沿用 `new`）；`JobScheduler::build` 签名顺序保持 `ws_hub` 在 `bool` 前以沿用既有形状锁的 `, true/false` 判定；`activatedEvents.guard` 豁免表新增 1 条并保持逐条自足与必须命中；static `cargo check` 曾报 `JobScheduler.ws_hub` 字段未读与测试未用 import，已在编译前修正（删除未读字段/ import，0 warning）。

## 2. 测试、门禁与验证

- 后端定向集成测试：`integration_tests::sys_msg::test_site_message_ws_push_chain` **1 passed / 0 failed（2.29s，`_logs/b679_ws_push_test.log`）**（真实 HTTP 服务 + 生产唯一握手方式 `Sec-WebSocket-Protocol: bearer.<jwt>`：① `POST /system/msg/send` 站内信真实送达后立即收到 `siteMessage` 帧且 `logId` 一致；② 插入待重试站内信后 `retry_pending` 真实送达后同样收到 `siteMessage`；③ 目标用户不存在的失败投递不推送）；`integration_tests::sys_msg::` 全模块 **15 passed / 0 failed（47.98s，`_logs/b679_sys_msg_all.log`）**。
- 全量后端回归：临时密码 Redis 容器 `stepby-test-redis-b679` 下 `cargo test --lib --offline` **3731 passed / 0 failed / 1 ignored（516.63s，EXIT=0，`_logs/b679_full_backend3.log`）**。过程：首轮因与前端全量/构建/静态矩阵并行触发 14 条 Redis 超时 + 3 条真实形状锁失败（3714 passed / 17 failed，`_logs/b679_full_backend.log`）；第二轮单独运行 3730 passed / 1 failed（仅 `delegated_flag` 尾逗号未剥，`_logs/b679_full_backend2.log`），修复 3 条形状锁（`WsHub::ws_queue_snapshot` 恢复方法名、`delegated_flag` 括号配平+去尾逗号+顶层末参字面量、送达判据去掉 `Some("0")` 比较）后定向通过（`_logs/b679_cron_shape.log`），最终全量全绿。
- 格式：`cargo fmt --all -- --check` EXIT=0（`_logs/b679_fmt4.log`）；Clippy：`**EXIT=0，0 warning / 0 error（4m53s，`_logs/b679_clippy.log`）**`。
- 前端定向：`messages.test.ts` 8 passed 含新增「收到 siteMessage 帧回源刷新未读数与列表、卸载取消订阅」；`activatedEvents.guard.test.ts` + `messages.test.ts` **2 files / 19 tests passed（`_logs/b679_vitest_guards.log`）**；全量 `npx vitest run` **471 files / 4250 tests passed / 0 failed（347.88s，EXIT=0，`_logs/b679_vitest_full2.log`）**，较 b678 471 files / 4249 tests **+0 files / +1 test / 消失 0**（首轮全量曾 1 failed / 4249 passed：`activatedEvents.guard.test.ts` 抓到两处新订阅未按 b154 走守卫；`messages.vue` 改 `useActivatedEvents` 守卫、`Navbar.vue` 按常驻布局豁免登记后复跑全绿，非放宽守卫）。
- 前端静态：`npm run typecheck` EXIT=0（`_logs/b679_typecheck3.log`；`b679_typecheck2.log` 因与生产构建并行写生成类型目录导致瞬态错误，构建完成后复跑通过）；变更文件 `npx eslint` EXIT=0（`_logs/b679_eslint2.log`）；`npm run build:prod` EXIT=0（`_logs/b679_build_prod.log`）。
- 静态矩阵：`_logs/b679_run_static.ps1` → **39/39 步骤 EXIT=0（`_logs/b679_static_audits.log`，`STATIC_SCRIPT_EXIT=0`）**，`config_parity --gate` 结构体 44 / 代码侧键 226 / 模板键 198 / 不可判定 95、OpenAPI 492/492/492/416、ts_export 89/89；首轮暴露既有基线漂移：`scripts/link-audit-baseline.json` 仍为 b666 的 495/407/135，而 b678 新增 4 条收件箱路由、4 个前端 API、1 个消息页面后当前为 499/411/136（b678 提交未刷新基线）；按脚本提示 `node scripts/verify/link-audit.mjs --baseline` 刷新为 69 tables / 499 routes / 411 apis / 136 pages 并复跑 `--gate` **PASS（L1/L2 均为 0，`_logs/b679_link_audit_gate.log`）**。
- 手工守卫：`11/11 EXIT=0（`_logs/b679_manual_guards.log`）`；文档门禁：`PASS 7 / FAIL 0 / UNRUN 0（183s，EXIT=0，`_logs/b679_gates_doc.log`）`；Graphify：`EXIT=0（52219 nodes / 109847 edges / 1834 communities，`_logs/b679_graphify.log`）`；悬挂审计：`提交前 20 枚既有基线无新增（EXIT=0，`_logs/b679_dangling_pre.log`）；提交后首跑抓到 stepby-vue lint-staged 自动备份 `097455eb` 1 枚（EXIT=1），已归档包装 `d359c64b`（tree=01693161^{tree}，父旧 tip `f7403a57` + `097455eb`，stepby-vue `refs/archive/lint-staged-backups` 前移）并写基线 archived 434→435 + dispositions 证据后重跑 EXIT=0（20 枚既有基线无新增，`_logs/b679_dangling_post.log`）`。
- 未触碰：生产容器、主库 `stepby.db` 与 8080 端口；仅本地临时测试 Redis 容器 `stepby-test-redis-b679`，收尾已 `docker rm -f` 移除，`stepby-backend/stepby-frontend/stepby-postgres-prod/stepby-redis-prod` 保持运行（`_logs/b679_container_cleanup.log`）。

## 3. 影响面、文档与未验证边界

- 文档同步：新建本报告；主台账 `docs/optimization/admin-console-audit-2026-12-18.md` 新增 §88；`CHANGELOG.md` 顶部新增 b679 条目；`stepby-axum/docs/testing-guide.md` 追加 b679 附录；`deploy/README.md` 补充 b679 站内信实时提醒本实例语义与回源兜底说明。
- 代码影响面：`stepby-axum` 9 个文件（+542 / -121：`state.rs`、`sys_msg_service.rs`、`sys_alert_service.rs`、`sys_report_service.rs`、`alertmanager_service.rs`、`alertmanager_handler.rs`、`scheduler/mod.rs`、`initialize/mod.rs`、`integration_tests/sys_msg.rs`）；`stepby-vue` 5 个文件（+86 / -2，含 lint-staged 对 `websocket.ts` 的 prettier 折行：`websocket.ts`、`Navbar.vue`、`profile/messages.vue`、`profile/messages.test.ts`、`activatedEvents.guard.test.ts`）；根仓 `deploy/README.md`、`scripts/link-audit-baseline.json`（刷新 b678 漏刷的既有基线）与文档。无新配置项/依赖/权限键/表/迁移/HTTP 路由。
- 兼容性：`AppState::new`、`JobScheduler::new`/`new_without_builtin_crons`、`SysMsgService::new`、`SysAlertService::new`、`SysReportService::new`、`AlertmanagerService::new` 保留原签名（默认无 hub，不推送），仅生产装配改走 `new_with_ws_hub`/`with_ws_hub`；`wsService` 消息类型新增 `'siteMessage'` 为向后兼容的联合类型扩展；未收到帧的旧客户端/离线用户仍按原方式读收件箱。
- 未验证边界：GitHub 远端 CI（根仓无远端）未触发；P1 真实外部账号/平台凭据/试点用户验收仍阻塞；多实例间 WS 定向推送仍只覆盖当前进程连接（既有单实例语义，未在本轮实现 Redis Pub/Sub 跨实例推送，前端回源接口在重进消息页/展开下拉时兜底）；未做真实浏览器 E2E（前端以组件行为锁 + 全量静态守卫 + 生产构建验证，未触碰正在运行的服务）。

## 4. 三仓提交与收尾

- `stepby-axum` 代码提交：`10d8b40878529af9e2f89b381ce0e330037cb2db`（commit `10d8b40`，9 files / +542 / -121：`state.rs`、`sys_msg_service.rs`、`sys_alert_service.rs`、`sys_report_service.rs`、`alertmanager_service.rs`、`alertmanager_handler.rs`、`scheduler/mod.rs`、`initialize/mod.rs`、`integration_tests/sys_msg.rs`）；`docs/testing-guide.md` 定稿补提交 `00c3fe8f991020593ba86f69d7d0c9964200c8fe`（commit `00c3fe8`，1 file / +9：回填全量/Clippy/门禁/悬挂与提交实测结果），最终 gitlink 指向 `00c3fe8`。
- `stepby-vue`：`01693161d28c77b95eaa17d4fc072c6b6b6e0960`（commit `01693161`，5 files / +86 / -2；lint-staged 的 prettier 仅把 `websocket.ts` 的 `WsMessageType` 联合类型折行，故统计由 +77/-2 变为 +86/-2，语义未变），gitlink 指向 `01693161`。
- `root` 主提交：`791a0e2e726473288ef2e3e7326e3d5e2e2aa940`（commit `791a0e2`，7 files / +113 / -6，含两子仓 gitlink、报告/台账/CHANGELOG、`deploy/README.md` 与 `scripts/link-audit-baseline.json`）；定稿提交（本次 `docs(root,b679)`）登记 lint-staged 备份归档（`097455eb` → 归档包装 `d359c64b`，archived 434→435 + dispositions 证据）、将 stepby-axum gitlink 更新为 `00c3fe8` 并回填本 §4 与 §88.4 实测结果；提交后三仓 clean、stash 空、`git ls-tree` 与子仓 HEAD 一致核验见 `_logs/b679_git_verify.log`。