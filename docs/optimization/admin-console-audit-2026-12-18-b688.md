# b688：E3 浏览器残余小边界（F168 真实 WebSocket `siteMessage` 推送刷新 Navbar 角标 + F167 租户 403/菜单不可见浏览器面）

- 时间：2026-12-31
- 范围：`stepby-vue/tests/e2e/main.mjs`（仅测试脚本；产品代码零改动）；根仓文档（本报告、主台账 §97、`CHANGELOG.md`、`TESTING.md`、`deploy/README.md`、MQ 路线图 E3 进展）。
- 前置：b686（F167/F168 首版，30 检查）、b687（E3 单端点 Redis TLS/mTLS 8 场景，三仓基线 root `62fcff0`/axum `0d39241`/vue `0af6901e`）。
- 结论：**b686 留下的两处浏览器面盲区已补齐并用真实隔离后端 + 真实 Playwright Chromium 验证通过**——F168 驱动真实 `POST /system/msg/send`（`report_push` + `site` 渠道）经 WebSocket `siteMessage` 帧刷新 Navbar 未读角标（0→1）并验证收件箱页内监听同步刷新列表/未读（2 条未读）；F167 通过真实租户创建接口拿到一次性租户管理员凭据，验证租户 API 概览/列表/重放均 403、`getRouters` 无 MQ 菜单、浏览器侧栏无 MQ 入口、直达 `/monitor/mq` 落 404 且零 MQ 后端接口请求、临时租户与管理员零残留。合并 `--feature=167,168` **36 passed / 0 failed / 0 SKIP**（F0 1 + F167 24 + F168 11），无产品行为缺陷。

## 1. 方案核查与比选

| 议题 | 候选方案 | 取舍与落地 |
| --- | --- | --- |
| F168 真实推送验证方式 | A. 仅用前端 mock/单测断言 `siteMessage` 回调；B. 真实调用 `POST /system/msg/send` 发送 `report_push` 站内信，由后端真实 `notify_site_delivered` 经 `/ws` 推帧，浏览器真实消费并回源 `unread-count`；C. 直接手工调用 `ws_hub` 广播 | **选 B**：全链路真实（HTTP 发送 → 模板渲染 → `sys_msg_send_log` 落库 → WS 推送 → Navbar/messages 回源刷新 → DB `send_time` 非空且 `read_time` 为空）；A 不算真实实现，C 绕过发送业务入口 |
| 推送消费者覆盖 | A. 只测 Navbar；B. Navbar + 收件箱页两个 `siteMessage` 监听点都测 | **选 B**：`Navbar.vue`（`handleSiteMessage` → `loadMyMessageUnread`）与 `messages.vue`（`onSiteMessage` → `loadUnread` + `loadList`）是同一判据的两个真实订阅点，必须同批覆盖（为是否漏刷新的两个不同用户可见出口）；前者验证角标 0→1，后者验证列表/未读数在页内实时刷新 |
| 租户浏览器面夹具 | A. 在 E2E 库预置固定租户/账号；B. 运行时通过真实 `POST /system/tenant` 创建临时租户并取一次性管理员凭据，真实 `/login` 登录浏览器，结束后真实 DELETE 清理 | **选 B**：与真实运营流程一致，不依赖数据库静态种子，也不污染主库；清理走公开 API 并回查租户列表零残留（沿用 F69 清理口径） |
| 租户直达 404 判据 | A. 只看 URL 字符串；B. 等 `is404Page(page)`（组件级 404）+ 断言页面无 MQ 业务文案 + 统计非 document 的 MQ 后端接口请求为 0 + 侧栏链接/文本均无 MQ 入口 | **选 B**：仅看 URL 可能漏判前端 catch-all 未注册/加载到业务页；四重判据互补（菜单不可见、接口边界 403、直达 404、零业务接口请求） |
| 验证环境 | A. 直接用生产 8080；B. 隔离 SQLite + 隔离端口 18098 + 隔离前端 dist + 隔离日志目录 | **选 B**：主库/生产容器不动；隔离库快照自 `stepby-axum/data/stepby.db`，显式注入 `STEPBY_DB`/`E2E_DB_PATH`/`STEPBY_BACKEND_LOG_DIR` 保证夹具与日志采集都落在隔离目录 |

## 2. 落地内容

- **F168 扩展（`stepby-vue/tests/e2e/main.mjs`）**：
  - 新增 `apiPost(pathname, payload)`（Bearer `authToken`）与 `wsListener` 帧收集（`page.on('websocket')` / `framereceived` 解析 JSON 帧），记录 `/ws` 首帧 `type=system,data.kind=connected` 与后端推送的 `type=siteMessage,data={action:'received',logId}`。
  - **⑦ Navbar 真实推送**：打开 `/index` 等待新 WS `connected` 帧；展开头像下拉捕获 `GET /system/profile/messages/unread-count` 200 且 `unreadCount=0`、`[data-test="navbar-my-messages"]` 可见、`[data-test="navbar-my-messages-badge"]` 不存在（0 不渲染）；真实 `POST /system/msg/send`（`templateCode:'report_push'`、`channelCode:'site'`、`toAddr=adminUserId`、唯一 `report_name`）→ 等待回源 `unread-count` 响应=1、角标文本 `1`、收到 `siteMessage` 帧且 `data.logId=sendLogId`、DB `send_time` 非空且 `read_time` 为空。
  - **⑦b 收件箱页内同类横向**：全页跳 `/user/profile/messages`，等新 WS `connected` 与首屏 4 条消息（3 条夹具 + 第 1 条推送）、`unread-count=1`、页面角标 `1`；再发第二条真实站内信，等待页面 WS 触发 `list` + `unread-count` 回源（unread=2、列表响应含新 logId）、DOM 变为 5 条且含第二条 subject、`[data-test="my-messages-unread-count"]` 显示 `2 条未读`、收到第二条 `siteMessage` 帧、DB `send_time` 非空且 `read_time` 为空。
  - **⑧ 清理**：先 `page.off('websocket', wsListener)`、卸载 500 注入 route，再清理初始夹具 + 两条真实发送日志、恢复基线未读行；DB 关闭后经 `apiGet('/system/profile/messages/unread-count')` 断言未读数回到 `baseUnread`。
- **F167 扩展（同文件）**：
  - 顶部新增租户夹具状态（`tenantId/tenantName/tenantCode/tenantAdminUserName/tenantAdminUserId/tenantCleaned`）与 `loginWithCreds(username,password)`（真实 `/login` 取 token）。
  - **⑮ 创建临时租户**：真实 `POST /system/tenant`（`tenantCode=mq<stamp 后 8 位>`、唯一中文名、`status=0`），取得 `tenantId/adminUserName/adminInitPassword`（凭据不落日志）。
  - **⑯ 租户 API 边界**：租户 token 调 `GET /monitor/mq/overview`、`GET /monitor/mq/outbox/list`、`POST /monitor/mq/outbox/replay` 均断言 HTTP 403；`GET /getRouters` 200 且响应 JSON 不含 `monitor/mq` / `MQ 监控`。
  - **⑰ 租户浏览器面**：`logout` + `loginWithCreds` 浏览器登录临时租户管理员；轮询 `.sidebar-container` 链接非空后断言侧栏文本不含 `MQ 监控`、无链接包含 `/monitor/mq`；挂 request 监听（排除 `resourceType==='document'` 的页面导航，只统计 MQ 后端接口）后直达 `/monitor/mq`，`is404Page(page)` 为真、MQ 接口请求数 0、页面文本不含 `MQ 监控|死信重放|Provider 状态`。
  - **⑱ 清理**：`cleanupTenantFixture()` 先删管理员用户再删租户（`tenantWrite` 走 429 退避），再查 `/system/tenant/list?tenantCode=...` 断言该 `tenantId` 不在列表；`finally` 兜底补清未清理夹具；feature 循环 `finally` 仍恢复 admin storage state，合并跑验证不污染 F168。
- **无产品代码/契约变更**：未改后端、前端源码、配置、路由、权限键、数据库或依赖；仅扩展 E2E 脚本与文档。

## 3. 真实环境、首跑修正与验证过程

- **隔离环境（`_logs/b688_e2e_run`，脚本 `_logs/b688_prep.py` / `_logs/b688_start_backend.ps1`）**：主库只读快照 → `_logs/b688_e2e_run/data/stepby.db`（`DB_SNAPSHOT ok users=2`）、关闭 captcha、改写 config 端口 **18098**、复制 `stepby-vue/dist` 到隔离 `frontend-dist`（`PREP_OK port=18098 fe_entries=1095`）；隔离后端 `http://127.0.0.1:18098` PID 27556，日志写 `_logs/b688_e2e_run/logs/app.log`；生产 8080 与主库未触碰。旧二进制与源码新鲜度首跑被预检拦下后，`cargo build --offline --bin stepby-axum` 重建（1m48s，`_logs/b688_build.log`，0 error）。
- **首跑环境问题（非产品缺陷）**：第一次 F168 命令漏设 `STEPBY_DB`/`E2E_DB_PATH`，`e2eDbPath()` 落到主库 `stepby-axum/data/stepby.db`（主库 `sys_msg_send_log` 尚未跑 b686 之后的迁移列 `read_time`）而早退 `no such column: read_time`；补设隔离库路径与 `STEPBY_BACKEND_LOG_DIR` 后正常（主库结构未被该次运行修改）。同次日志采集通道失效提示亦因未设 `STEPBY_BACKEND_LOG_DIR`（默认找 `stepby-axum/logs`，隔离后端实际写 `_logs/b688_e2e_run/logs`），补设后后端日志窗口正常采集。
- **F168 首跑修正（测试断言口径）**：首轮 ⑦ 通过、⑦b 失败 `inboxReady=false rows=5 ui=null`。核对代码后确认收件箱页展示的是全部站内信（3 条夹具行 + 第 1 条推送 = 4 条，再推第 2 条 = 5 条），首版断言误写为「仅 1 条 / 推到 2 条」；改为首屏 4 条且含第 1 条 subject/角标 1、推送后 5 条且含第 2 条 subject/角标 2。属测试期望修正，不是前端或 WS 行为缺陷（⑦ 的 WS 真实帧、回源响应 1、角标 1、DB 字段均已通过）。
- **F167 首跑修正（测试统计口径）**：首轮 ⑰ 失败 `mqRequests=1 direct404=true menuHidden=true`。原因是 request 监听把浏览器导航 `GET /monitor/mq`（document 资源本身）也计入「MQ 接口请求」；按「接口请求」定义排除 `request.resourceType()==='document'` 后复跑 0 次，其余租户菜单隐藏/直达 404/无业务文案全部通过。属测试判据统计口径修正，不是产品缺陷。
- **最终运行结果**：
  - F168 单跑（`_logs/b688_e2e_f168.log`）：**12 passed / 0 failed / 0 SKIP**（F0 注册表自检 1 + F168 11，含新增 ⑦/⑦b），点击落地失败 0、capture-hub 未分类 0、后端日志窗口无异常。
  - F167 单跑（`_logs/b688_e2e_f167.log`）：**25 passed / 0 failed / 0 SKIP**（F0 1 + F167 24），新增 ⑮–⑱ 全绿；⑱ 清理 `tenantId=2714 removed=true userDeleted=true left=0`。
  - 合并跑 `--feature=167,168`（`_logs/b688_e2e_merged.log`）：**36 passed / 0 failed / 0 SKIP**（F0 1 + F167 24 + F168 11），点击落地失败 0、capture-hub 未分类 0；F168 注入的 1 次 HTTP 500 为 `page.route` 主动验证失败态；后端日志窗口 **0 ERROR + 3 条预期 403 权限拒绝 WARN**（来自 ⑯ 的真实 403 负向断言，`permission.rs` 正常安全日志，非异常）。
  - 合并跑后清理：E2E 自清理物理清除软删测试数据 `role_menu=92, users=1, depts=1, roles=1, tenants=1, shared_kv_expired=49`，无夹具/租户/日志残留。

## 4. 同类横向检索（四维）

1. **同判据（`siteMessage` 订阅判据）**：全仓检索 `siteMessage`，命中生产订阅点 2 处——`stepby-vue/src/layout/components/Navbar.vue`（`wsService.on('siteMessage', handleSiteMessage)` → 回源 `unread-count`）与 `stepby-vue/src/views/system/user/profile/messages.vue`（`wsService.on('siteMessage', onSiteMessage)` → `loadUnread()` + `loadList()`）；两处均已由 b688 E2E ⑦/⑦b 真实浏览器拦截 WebSocket 帧并验证 DOM/API/DB 三方结果，发现为同判据不同渲染分支、无遗漏第三订阅点；既有 Vitest `messages.test.ts` 仅覆盖页内组件逻辑，不替代真实 WS 链路。
2. **同入口（未读回源/发送入口）**：`Navbar.vue::loadMyMessageUnread` 三个调用点（`onMounted`、头像下拉展开、`siteMessage`）均被 E2E 覆盖（③ 深链后基线角标、⑦ 展开下拉回源=0、⑦ 推送回源=1）；`messages.vue` 首屏 `refreshAll`（列表 + 未读）与 WS `loadUnread/loadList` 均在 ⑦b 验证；后端发送入口 `POST /system/msg/send` 为唯一真实站内信发送 API（`SysMsgService::send` → `notify_site_delivered` → `broadcast_to_user(..., "siteMessage", {action:'received', logId})`），未走其它绕过发送日志的测试后门。
3. **同渲染分支（Menu/403/404 与角标显示）**：角标 `v-if="myMessageUnread > 0"` 的 0 隐藏与 `1` 显示、消息页 `2 条未读` 展示均被真实 DOM 断言；租户菜单隐藏（侧栏文本 + href 双判据）、直达 `/monitor/mq` 的 catch-all 404、页面无 MQ 文案/无 MQ 业务接口请求四层判据同时覆盖，避免「菜单不可见但 URL 可达」或「404 仍偷偷发接口」的假安全；`99+` 截断分支因需构造 100+ 条真实消息且与行/分页上限耦合，仍由既有单测覆盖，不在本轮 E2E 造大数据。
4. **同共享工具调用方**：复用既有 `poll`/`is404Page`/`openPage`/`login`/`logout`/`tenantWrite`/`apiLogin`/`apiGet`/`assert`/`record` 共享测试工具，未修改其实现；新增的 `loginWithCreds`/`apiPost`/`cleanupTenantFixture` 为本 feature 局部闭包，作用域不泄漏；`page.on('websocket')` 在 ⑧/finally 成对 `page.off`，`page.route` 500 注入在 finally `unroute`，合并跑（F167 → F168）验证路由/WS 监听/会话存储无串扰（F168 会话基线 admin 正常恢复）。

## 5. 验证与收尾

- `node --check stepby-vue/tests/e2e/main.mjs` 通过（多次修改后复跑）；F0 注册表自检 168 项连续、无重复。
- E2E 结果见 §3：F168 12 passed、F167 25 passed、合并 36 passed / 0 failed / 0 SKIP（日志 `_logs/b688_e2e_f168.log`、`_logs/b688_e2e_f167.log`、`_logs/b688_e2e_merged.log`）。
- 代码改动仅 `stepby-vue/tests/e2e/main.mjs`（+421/-4），`stepby-axum` 无改动；文档与测试脚本同步见提交。
- 提交与悬挂收尾：`stepby-vue` 提交 `6e70799a80fc1546dae15e5f731991df2e66f32c`（`6e70799a`）；`stepby-axum` 保持 `0d39241d6e29fa3550c51f8cfce183e6f559ce7b` 无改动；root 主提交 `ef8481acc8afcd07d5dceaf02ccf61e0447dfb8e`（`ef8481a`）。提交时 husky/lint-staged 自动产生的备份 `974baf9d` 已归档进 `refs/archive/lint-staged-backups`（包装 `b65aa904`；与最终 HEAD 仅差 eslint `let→const tenantAdminUserId` 一行，无未提交内容丢失），逐枚证据写入 `dangling-audit-baseline.json` 的 `dispositions`，`archived` 439→440；`dangling_audit.py` 复跑 EXIT=0（20 枚既有基线无新增）。哈希回填与基线更新随紧随 docs 提交落地。
- 清理：隔离后端进程（PID 27556，端口 18098）已停止，端口 18098 无监听；隔离库/日志保留在 `_logs/b688_e2e_run` 供复核，不进仓。本轮仅操作隔离目录/端口与主库只读快照，未启动、停止或改动任何生产容器与生产 8080 端口（收尾未触碰 Docker）。

## 6. 未覆盖边界与剩余项（按推荐顺序）

1. **E3 多主机跨网络 Redis Cluster/Sentinel 拓扑**（P2，外部环境/设计）：应用当前单端点 `ConnectionManager` 语义未改；需先定集群连接模型或由外部代理提供单端点；云托管 Redis CA 差异与 TLS 握手失败原因细粒度诊断同样保留。
2. **Kafka TLS/SASL**（P2，中高）：M4 当前 Kafka 仅 PLAINTEXT；需新增原生依赖特性并起真实 TLS/SASL Kafka 联调（rlwrap/openSSL 证书与 SASL 凭据），默认 feature 不引入。
3. **E1 远端 CI 实跑 / M4 CI 容器化**（P1，外部阻塞）：根仓无 remote，需远端 runner 与 Docker/Redis/Helm/浏览器环境。
4. **E2 真实外部账号/平台凭据/试点用户验收**（P1，业务方前置）：禁止 mock/夹具冒充外部验收。
5. **R3 ABAC/OPA、R4 云 KMS SDK、R5 高级 BPMN/BI**（P3，需产品/外部凭据立项）；**R6 NL2SQL** 业主明示暂缓。
6. 本轮默认只跑本会话相关 E2E 与文档门禁/定向静态检查，未跑全量测试（按十轮节奏留待下一全量轮）。
