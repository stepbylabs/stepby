# b678 · 站内信（site 渠道）收件人「我的消息」收件箱（发送记录已读态 + 登录态收件箱 + 偏好抑制语义）

> 轮次：b678（2026-12-25）｜范围：`stepby-axum`（迁移/实体/仓储/服务/处理器/路由/权限/OpenAPI/启动兜底/单测/集成测试）+ `stepby-vue`（个人中心「我的消息」页签、API/类型、Navbar 未读角标、i18n、单测/守卫锁）+ 文档。
> 约束：所有优化必须真实实现，不允许占位/TODO/假功能/mock；真实 HTTP 链路集成测试；四维同类横向检索；不触碰生产容器/主库/8080。

## 1. 核查、方案比较与落地

### 1.1 候选复核与选型

| 候选 | 核查结论 | 证据位置 | 判定 |
| --- | --- | --- | --- |
| P1 运行态/UNRUN 项（本轮不选） | 真实外部账号、平台凭据、试点用户验收与远端 CI 仍阻塞，本机无法真实闭环；不选 | b663 §7 / b677 报告未验证边界 | 维持阻塞 |
| P2 站内信收件人收件箱（选中） | 站内信发送端全链完整（模板/渠道/发送/重试/偏好/指标/管理端日志），但收件人没有任何「我的消息」入口：`sys_msg_send_log` 无已读态，路由/页面均不存在，用户只能看邮件/短信，站内信实际不可消费 | `src/router/sys_user_pref_router.rs`（仅偏好两路由）、`src/entity/sys_msg_send_log.rs`（无 read_time）、`stepby-vue/src/views/system/user/profile/index.vue`（无消息页签）、`layout/components/Navbar.vue`（无消息入口） | **本轮实现** |
| P3 公告收件箱（参考对照） | 公告 `sys_notice` 已有 `system/notice/*` 管理端 + 顶栏 `HeaderNotice` 公告中心，有独立已读表；本轮不重复造公告功能，把站内信（模板驱动、审批/报表/告警/流程共用通道）补齐为同一收件模型 | `HeaderNotice/index.vue`、`sys_notice_service.rs` | 参照，不动 |

### 1.2 方案比较与采用

| 方案 | 取舍 | 结论 |
| --- | --- | --- |
| A：只读已读状态表（新建 `sys_msg_read`），发送日志仍只由管理端维护 | 已读态与发送状态双源：管理端清理/重试发送日志后已读记录成孤儿；收件箱还得再查发送日志拼接正文，两表一致性无约束 | 弃 |
| B：前端直接聚合管理端 `GET /system/msg/log/list` 再按 toAddr 过滤 | 暴露管理端权限与全量发送日志（含他人记录），越权读取；非登录用户也可窥探；无租户/用户收件谓词 | 弃 |
| C：复用 `sys_msg_send_log` 增可空 `read_time` + 登录态收件箱接口（收件人由登录态决定，无 IDOR 面）+ 真实 `send_time` 区分已送达/被偏好抑制 + 个人中心页签与 Navbar 角标 | 不建新表不迁历史已读（原本就没有），发送日志清理即收件箱清理；所有读取/标已读共用一份仓储谓词（列表/未读数/批量已读/全部已读四路径同源）；被偏好抑制写 `status='0'` 但不写 `send_time`（不重试、不进收件箱、不污染渠道投递指标）；真实链路集成测试可证伪 | **采用** |

### 1.3 缺陷、根因与落地位置

| 面 | 根因与证据 | 落地实现 |
| --- | --- | --- |
| 数据模型缺已读态 | `sys_msg_send_log` 只有发送状态/重试/发送时间，没有收件人已读时刻；若用 `status` 兼任会把"发送成功"与"收件人已读"混为一谈 | 迁移 `migration/src/migrations/m20261225_000001_msg_send_log_read_time.rs` 增可空 `read_time`（MySQL `AFTER send_time DATETIME NULL` / PG `TIMESTAMP NULL` / SQLite `DATETIME NULL`，`has_column` 幂等；down：MySQL/PG DROP COLUMN、SQLite WARN 跳过），登记 `migrations/mod.rs` 与 `migration/src/lib.rs`；启动兜底 `initialize/schema.rs::ensure_msg_send_log_read_time_column` 并在 `initialize/mod.rs`（`ensure_sms_cloud_columns` 之后）调用；实体 `src/entity/sys_msg_send_log.rs` 增 `read_time: Option<NaiveDateTime>`（serde datetime，`#[ts(as = "Option<String>")]`） |
| 收件箱无谓词 | 发送日志混有 email/sms/IM/site 与不同收件人（toAddr 邮箱/手机号/user_id 字符串），直接按 `to_addr` 过滤会把邮箱恰好等于 uid 字符串的邮件也吸进来；渠道可自定义编码 | 仓储 `src/repository/sys_msg_send_log.rs` 新增 `site_channel_code_subquery()` 与 `my_site_message_condition(user_id)`：`to_addr = user_id 字符串` AND `status='0'` AND `send_time IS NOT NULL` AND (`channel_code='site'` OR `channel_code IN (SELECT channel_code FROM sys_msg_channel WHERE channel_type='site')`)；不按 `tenant_id` 过滤（发送记录归模板租户，平台模板为 0，而 user_id 全局唯一）；四条路径（分页/未读数/批量已读/全部已读）共用同一谓词 |
| 偏好抑制被写成"已送达" | 旧 `dispatch` site 分支在 `allows_delivery(Sysmsg)` 为 false 时写日志 `status='0'` 且 `send_time=Some(now)`，与真实送达形状相同，且计入渠道投递成功指标；收件箱若复用 `send_time` 判定"已送达"会把被抑制消息展示给用户 | `src/service/sys_msg_service.rs` 新增 `DispatchOutcome { Delivered, Suppressed }`；`dispatch`/`dispatch_inner` 返回 `Result<DispatchOutcome, ServiceError>`，各渠道成功 arm 为 `Delivered`，site 偏好抑制为 `Suppressed`；`send_resolved` 与重试路径处理 `Suppressed`（写 `status='0'` 但 `send_time=None`、不重试、不计渠道投递指标）；仅真实投递写 `send_time=Some(now)`，收件箱以 `send_time IS NOT NULL` 判定可见 |
| 接口与权限 | 新增 4 个端点均以登录态用户为收件人，不应要求任何 `system:msg:*` 管理权限，否则普通用户看不到自己的消息（假入口）；批量 ID 不能用 JSON `Vec<i64>`（项目有入参守卫） | `src/handler/sys_msg_handler.rs` 新增 `parse_my_message_ids`（复用 `SysMsgService::parse_ids` + 空列表 400 + `MAX_BATCH_DELETE_SIZE` 上限）与 4 个 handler：`GET /system/profile/messages`（分页，`MyMessageQueryDto`/`MyMessageVo`）、`GET /system/profile/messages/unread-count`（`MyMessageUnreadVo`）、`POST /system/profile/messages/read/{logIds}`（路径 ID 列表，返回实际由未读转已读条数）、`POST /system/profile/messages/read-all`；路由注册 `src/router/sys_user_pref_router.rs`（4 条，`post` 复用导入）；`src/middleware/permission.rs` login-only 白名单加 4 条并在 `test_pref_routes_login_only` 增断言；`src/docs.rs` paths/schemas 注册 4 handler + 3 schema；OpenAPI 静态审计由 488/412 同步增至 492/416 |
| 收件箱服务 | 需要真实分页、未读计数、批量幂等已读、全部已读；重复标记不得重复累加或刷新已读时刻 | `SysMsgService::{my_message_page, my_message_unread_count, mark_my_messages_read, mark_all_my_messages_read}`；`mark_my_messages_read` 去重保序后走单条 UPDATE（`read_time IS NULL` 才更新 ⇒ 返回实际影响行数，重复标记返回 0，幂等）；`mark_all` 返回实际从未读转已读条数；`MyMessageVo.isRead = readTime.is_some()`，`readTime` 为空即未读 |
| 管理端/其他路径的影响 | `DispatchOutcome` 改变了内部签名，所有调用点与既有测试构造的 `sys_msg_send_log::ActiveModel` 必须同步 | 全仓 `dispatch(`/`dispatch_inner`/`send_resolved` 调用点已复核（`sys_msg_service.rs` 内发送/重试路径与 handler 手动发送返回 `status` 仍为 `"0"`，对外响应结构不变）；`src/integration_tests/retention_cleanup.rs` 与 `src/service/sys_msg_service.rs` 测试构造补 `read_time`；新增 `test_my_site_message_inbox_chain`（真实 HTTP）覆盖发送→列表/未读→跨用户/重复/噪声 ID 标已读→全部已读幂等→关闭 `sysmsgNotify` 发送抑制（status=0、sendTime=null、不进收件箱）→恢复偏好 |
| 前端消息中心 | 个人中心此前只有资料/密码/第三方/通知偏好/操作日志等页签，无消息页签；顶栏无未读入口 | 新建 `stepby-vue/src/views/system/user/profile/messages.vue`（加载失败态与空态可区分、重试、分页、未读点、详情弹窗自动标已读、全部已读、失败保留原状态；快速翻页/并发响应走 `createLatestGuard` 只认最后一次；并发会话已先标已读（`affected=0`）时本地对齐已读并回读未读权威数）；`profile/index.vue` 新增恒可见 `name="messages"` `lazy` 页签；`layout/components/Navbar.vue` 头像下拉新增「我的消息」入口 + 未读角标（挂载与下拉展开时刷新，`createLatestGuard` 代次守卫，不轮询）；`api/system/msg.ts` 增 4 个 API；`types/api/system/msg.ts` 增 `MyMessageItem/MyMessageUnreadVo/MyMessageQueryParams` 与 `SysMsgSendLog.readTime`；`types/api/generated/SysMsgSendLog.ts` 补 `readTime`；i18n zh/en 的 `system.ts profile.messages` 与 `common.ts layout.navbar.myMessages` 对称补齐 |
| 前端守卫锁 | 新增页签/组件/取数触发了 6 条仓库既有静态形状锁（b119 自建序号、b341 裸时间插值、b501 role=button 双键、b606 :loading 同步早退、b602 页签计数、b347 layout 取数代次守卫） | 按仓库单一原语修正：改用 `createLatestGuard`；模板直接 `parseTime(...)`；`role=button` 的 `<li>` 补 `@keydown.space.prevent`；重试按钮改 `:disabled="loading"`（并发安全由 latestGuard 保证，不用 loading 作为互斥）；`profileTabLazy.guard.test.ts` 页签计数 8→9 并注明 b678 新页签；Navbar 的未读数读取接 `createLatestGuard`；补单测覆盖 affected=0 对齐与快速翻页迟到响应（7 条） |

### 1.4 同类横向检索（四维）

- **同判据**：`site_channel_code_subquery()` / `my_site_message_condition(user_id)` 是收件箱唯一可见性判据，分页/未读数/批量已读/全部已读四条路径全部调用同一 helper（无第二份谓词副本）；全仓检索 `send_time` 判定投递成功的位置：`sys_msg_service.rs` 发送/重试路径统一由 `DispatchOutcome` 决定真实 `send_time`，`terminal_send_log_condition`（管理端终态判定）保持 `status` 维度不动（管理端语义是"发送处理终态"，与"收件人可见"维度不同，已在代码注释写明）；`read_time` 写入只在 `mark_my_site_read`/`mark_all_my_site_read` 两处（同一仓储文件）。`createLatestGuard` 全仓既有单源未被绕开（本轮前端新代码均使用该原语，自建计数器零残留）。
- **同入口**：`/system/profile/messages*` 4 条路由唯一注册在 `sys_user_pref_router.rs`（合并进 `router/mod.rs`），无第二处注册；login-only 白名单唯一在 `middleware/permission.rs`，测试 `test_pref_routes_login_only` 逐条断言；`initialize/schema.rs` 启动兜底与迁移 `m20261225_000001` 是 `read_time` 唯一 DDL 两处（`has_column` 幂等，迁移不含 UPDATE/DELETE，无需 `data_migrations_must_declare_a_startup_fallback` 登记）；前端 `listMyMessages/getMyMessageUnreadCount/markMyMessagesRead/markAllMyMessagesRead` 定义唯一在 `api/system/msg.ts`，页面与 Navbar 均从该文件导入；消息页签只在 `profile/index.vue` 挂载一次。
- **同渲染分支**：站内信模板驱动投递来自 `sys_flow_service`（审批抄送）、`sys_report_service`（报表订阅 `report_push`）、`alertmanager_service`（告警通知）与 `sys_msg_handler`（手动发送），全部经 `SysMsgService::dispatch`/`send_resolved` 落 `sys_msg_send_log`（`channel_code="site"` 或 `channel_type='site'` 自定义编码），均被同一收件箱谓词覆盖；公告 `HeaderNotice` 是独立公告中心（`sys_notice` + 独立已读表），与站内信不共享数据源，本轮不合并、不重复实现。
- **同共享工具/配置**：`DispatchOutcome` 签名变更影响的所有 `dispatch`/`dispatch_inner`/`send_resolved` 调用点与两处 `ActiveModel` 测试夹具已全量编译/测试覆盖；`SysMsgSendLog.ts` 由 ts-rs 生成（已手补与生成器同形，`export_ts` 校验通过）；未新增配置项/环境变量/依赖/Redis 键；`SysMsgSendLog` 非治理表（数据面发送日志，不涉 `audit_tables` 治理审计；读状态变更属数据面高频写不加治理审计）。前端 `profileTabLazy` 计数锁同步更新为 9，新页签声明 `lazy` 保证进入个人中心不会一次性触发全部子页请求（b602 429 回归锁仍有效）。

## 2. 测试、门禁与验证

- 定向集成测试（后端）：`cargo test --lib --offline integration_tests::sys_msg::test_my_site_message_inbox_chain -- --exact --nocapture` 首跑因未起测试 Redis 连接超时重试 3 次失败（17.74s，EXIT=101，`_logs/b678_inbox_test.log`）；启动临时密码容器 `stepby-test-redis-b678` 后直接运行测试二进制定向用例 → **1 passed / 0 failed / 0 ignored，4.35s，EXIT=0（`_logs/b678_inbox_test2.log`）**。
- 全量后端回归：临时密码 Redis 容器 `stepby-test-redis-b678` 下 `cargo test --lib --offline` 首轮 **3729 passed / 1 failed / 1 ignored（525.61s，EXIT=101，`_logs/b678_full_backend.log`）**——唯一失败为 `initialize::tests::schema_equivalence_lock_tests::fallback_harness_covers_all_ensure_calls_in_run`（新兜底 `ensure_msg_send_log_read_time_column` 已接 `initialize/mod.rs` 但未登记测试 harness 名单）；补齐 `src/initialize/tests.rs` 的 `run_all_initialize_fallbacks` 与 `harness_covers` 后增量重建（6m05s，`_logs/b678_norun2.log`）并重跑 → **3730 passed / 0 failed / 1 ignored（505.25s，EXIT=0，`_logs/b678_full_backend2.log`）**，较 b677 3729 passed **+1 / 消失 0**（新增收件箱集成测试 1 条）。
- 格式：`cargo fmt --all -- --check` EXIT=0（`_logs/b678_fmt.log`）；本轮修文档注释后再次 `cargo fmt --all -- --check` EXIT=0（`_logs/b678_fmt2.log`）。
- Clippy：`cargo clippy --offline --lib --tests --bins -- -D warnings` 首跑 EXIT=101（`_logs/b678_clippy.log`，1 条 `clippy::doc_lazy_continuation`：`sys_msg_service.rs:1929` 文档列表续行缺缩进）；修正文档注释后重跑 → **EXIT=0，0 warning / 0 error（4m54s，`_logs/b678_clippy2.log`）**。
- OpenAPI 审计：`python scripts/openapi_route_audit.py` → **文档出口 492 / 声明 492 / 响应契约 492 / 运行面 path 416**，基线内无文档端点 0，EXIT=0（`_logs/b678_openapi_audit.log`）；`--selftest` 见静态矩阵。
- 前端定向单测：`messages.test.ts` **7 passed / 0 failed**（`_logs/b678_vitest_messages2.log`）；6 个被新代码触发的守卫单测连同消息组件复跑 **7 files / 43 tests passed / 0 failed**（`_logs/b678_vitest_guards.log`）。
- 前端全量单测：`npx vitest run` **471 files / 4249 tests passed / 0 failed（202.39s，EXIT=0，`_logs/b678_vitest_full2.log`）**，较 b677 基线 470 files / 4242 tests **+1 file / +7 tests / 消失 0**。
- 前端静态与构建：`npm run typecheck` EXIT=0（`_logs/b678_typecheck3.log`）；变更文件 `npx eslint` EXIT=0 无告警（`_logs/b678_eslint4.log`）；`npm run build:prod` EXIT=0（`_logs/b678_build_prod.log`）。
- 静态矩阵：`_logs/b678_run_static.ps1` → **39/39 步骤全部 EXIT=0（`_logs/b678_static_audits.log`，末尾 `STATIC_SCRIPT_EXIT=0`，`^EXIT=[1-9]` 无命中；步骤标题 40 行含头部标题行）**；含 `openapi_route_audit --selftest`、`ts_export_audit`、`config_parity --gate`、`doc_num_guard` 等全部通过。
- 手工守卫：`_logs/b678_run_guards.ps1` → **11/11 EXIT=0（`_logs/b678_manual_guards.log`）**：md_table_guard、doc_heading_guard、eol_discipline、doc_entry_glue_scan --gate、doc_dup_guard --gate、doc_num_guard、n_claim_check、n_ref_check --gate、md_surface --consistency、doc_baseline_check --gate、doc_delta_guard。
- 文档门禁：`python scripts/run-gates.py --only doc --log _logs\b678_gates_doc.log` 首跑 **PASS 6 / FAIL 1（docgate EXIT=101，333.8s，`_logs/b678_gates_doc.log`）**——唯一失败为 `rustdoc::private_intra_doc_links`：`repository/sys_msg_send_log.rs:309` 公共方法 `find_my_site_page` 的文档注释用 intra-doc 链接指向同模块私有 helper `my_site_message_condition`；改为同模块纯文本说明后重跑 **PASS 7 / FAIL 0 / UNRUN 0（99s，EXIT=0，`_logs/b678_gates_doc2.log`）**（`_logs/b678_gates_doc2.log`；其余 dupdoc/docdeltasynth/docdelta/metricsdoc/docnumsynth/docnum 6 把首跑均 PASS）。
- Graphify：`C:\Users\Jeff\.local\bin\graphify.exe update .` → **EXIT=0**（`_logs/b678_graphify.log`，52176 nodes / 109631 edges / 1856 communities，graphify-out 不入 git）。
- 悬挂审计：提交前 `_logs/b678_dangling_pre.log`、提交后 `_logs/b678_dangling_post.log` → **【待填：悬挂】**。
- 未触碰：生产容器、主库 `stepby.db` 与 8080 端口；仅本地临时测试 Redis 容器 `stepby-test-redis-b678`，收尾移除（`_logs/b678_container_cleanup.log`）。

## 3. 影响面、文档与未验证边界

- 文档同步：新建本报告；主台账 `docs/optimization/admin-console-audit-2026-12-18.md` 新增 §87；`CHANGELOG.md` 顶部新增 b678 条目；`stepby-axum/docs/testing-guide.md` 追加 b678 附录。
- 代码影响面：`stepby-axum` 14 个文件（13 改 + 1 新迁移）与 `docs/testing-guide.md`；`stepby-vue` 13 个文件（9 改 + 2 新组件/单测 + 守卫锁 `profileTabLazy.guard.test.ts` 计数与其它调整）；无新配置项/依赖/权限键。
- 兼容性：`sys_msg_send_log.read_time` 可空，存量行全部为未读（`NULL`）；b678 之前被偏好抑制的旧 site 记录 `send_time` 已写为发送时刻，在新收件箱中会显示为历史消息（无法追溯当时是否被抑制，属历史数据边界，不伪造回填）；新发送的抑制记录写 `status='0'` + `send_time=NULL`，不重试、不进收件箱、不计渠道投递指标。`DispatchOutcome` 为内部签名，对外 `/system/msg/send` 响应结构（status/sendTime/logId）保持兼容。管理端发送日志接口与 `retry/markPending` 语义不变。
- 未验证边界：GitHub 远端 CI（根仓无远端）未触发；P1 真实外部账号/平台凭据/试点用户验收仍阻塞；未做真实浏览器 E2E（前端以组件行为锁 + 仓库全量静态守卫 + 生产构建验证，未触碰正在运行的服务）。

## 4. 三仓提交与收尾

- 【待填：三仓提交哈希/文件数/统计/收尾核验】