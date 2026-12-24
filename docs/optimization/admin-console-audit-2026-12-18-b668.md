# Stepby 后台管理全链路核查优化方案（2026-12-24 b668）

## 1. 现状复核、方案比较与同类检索

### 1.1 起点与现状取证

b668 承接 P1-1（UNRUN 项运行态收口）。起点实测（`_logs/b668_gates_probe.log`）暴露三类 UNRUN，不是逻辑失败：

- `backendlog`：`EXIT=2 未提供日志`（缺 `STEPBY_BACKEND_LOG`）；
- `operlog`：`EXIT=2 必须给 --since=`（缺运行窗口）；
- `operlogprobe` / 浏览器门禁：`EXIT=2 缺少环境变量 STEPBY_TEST_USER`；
- `helm_render_matrix` / `helm_nginx_conf_render_check`：本机 PATH 无 `helm`。

同时，隔离环境实跑 deep/main 后暴露出一批**真实产品缺陷与判据/夹具缺陷**（不是环境噪声）：流程图前端校验漏掉后端“默认出边唯一性”规则、两处头像缺可访问名称、e2e 在 18095 隔离端口下写死 8080、若干入口选择器与响应信封已落后于 b432/b619/b620/b625 的契约，以及 `main.mjs` 的 `/prod-api` 前缀归一缺陷导致 F165 拦错接口并把遥测算进业务写。

本轮用隔离真实环境刷新运行态数据集，并让此前 UNRUN 的运行态门禁有可判定输入：

- `_logs/b668_e2e_prep.py`：从主库做只读快照到 `_logs/b668_e2e_run/data/stepby.db`（不改主库）；复制 `.env`，镜像 `backups`/`uploads`，生成隔离 `config/config.toml`（`captcha.enabled=false`），镜像静态 `frontend-dist`；
- 隔离后端 `http://127.0.0.1:18095`（最终轮 PID 104688，启动于 `2026-12-24 03:20:26 UTC`，`/health` 200，干净 `logs/`），前端静态与 API 同源；**主库 `stepby-axum/data/stepby.db` 与 8080 端口零写入**；首轮失败轮环境归档于 `_logs/b668_e2e_run_run1_20261224_1119`（未改写证据）；
- Helm 使用仓库内工具 `_logs/tools/helm/windows-amd64/helm.exe`（2024-11-14 官方二进制），渲染 11 条形态 + 2 条活性判据 + nginx 90 条指令与 `nginx -t` 全部通过（`_logs/b668_helm_matrix.log`、`_logs/b668_helm_nginx.log`）。

### 1.2 方案比较与采用

- **A. 直接对主库/8080 跑运行态门禁**：拒绝。会写主库、占用 8080，违反“主库零写入/不改写历史证据”。
- **B. 用静态夹具或 mock 替代真实后端/浏览器**：拒绝。用户硬约束禁止 mock/占位，且无法发现真实契约漂移。
- **C. 隔离真实后端 + 真实 Playwright + 隔离库门禁**：采用。快照真实主库到独立文件、独立端口，deep/main 与运行态门禁都打到同一份隔离库；所有结论可由日志与库行复核。
- **流程图校验漂移**：选项 A 只改 e2e 删默认边绕过；选项 B 前端补齐与后端同口径校验并加跨仓守卫。采用 **B**——只改测试会把“用户能在前端保存、后端 400 拒绝”的双端漂移留在产品里；同轮补 `multipleDefaultOutgoing` 双语文案、单测与跨仓 L6 守卫。
- **功能 52 确定按钮点不到**：定位为角色多选下拉选中后不自动收起，浮层恰压住 footer 按钮。采用在测试辅助 `pickFirstFromSelect` 选完统一收浮层（Escape，必要时点标题区），不改产品多选交互；避免后续任意多选表单复现。
- **功能 165 拦截错接口/写请求恒红**：选项 A 放宽 `写请求=0`；选项 B 把浏览器 URL 的 `/prod-api` 前缀统一归一化后再比较业务路径与遥测排除。采用 **B**——保留“主接口失败时零业务写”的真实判据，并让失败明细列出具体写请求。

### 1.3 横向同类检索与影响面（四维）

**检索键 1：`/prod-api` 前缀与 `pathname` 全等比较（功能 165）**

- 同判据：`main.mjs` F165 `findPrimary` / `isPrimary` / `onRequest` 三处比较均已改为 `apiPath()`（剥 `/prod-api` 一次）；四维 grep 全部 e2e `pathname ===` 命中中，F165 详情段 `onReq` 的 `TELEMETRY` 比较同步归一（其余 `endsWith('/system/user/profile')` 等尾部匹配不受前缀影响；`location.pathname === '/workbench/index'` 是浏览器路由无前缀，不同类）。
- 同入口：F165 的全部 10 页映射现在都能检到真实 `api`（不再回落到全局 `TaskProgress` 的 `/system/task/list`）；`aiConfig`/`uploadConfig` 仍保留 document 请求放行分支。
- 同渲染分支：不涉及。
- 共享工具调用方：`apiPath` 为 F165 局部纯函数，仅本功能使用，不扩散。

**检索键 2：多选下拉浮层遮住底部提交按钮**

- 同判据：`el-select-dropdown__item` 全仓 e2e 命中点（`main.mjs` 多处、`deep-e2e.mjs`、`modules/recycleRestore.mjs`）逐一核对；单选框选中后 ElSelect 自动收起，多选主要出现在用户角色、用户编辑等表单。当前只有 F52 的共享 `pickFirstFromSelect` 连续选部门/角色后立即点 footer，已统一收浮层；其余点选中后要么等待列表刷新/自动收起，要么本身在表格内无 footer 遮挡。F52 复跑通过且后续保存/编辑/删除全链路通过。
- 其余维度：测试辅助局部函数，仅本功能调用。

**检索键 3：`/monitor/my-login/list` 属主端点**

- 同判据：全仓 `logininfor/list?userName=` 检索，只有 F34 还走旧“全量按用户名筛选”路径，已改为 `/monitor/my-login/list`（属主由后端登录态定死）；与 deep M28 的口径一致。

**检索键 4：只读 input 误命中（`.locator('input').first()`）**

- 同判据：手机号区号 `el-select` 内部 combobox input 带 `readonly`；F52 改 `input:not([readonly])`。四维核对 `deep-e2e.mjs` M27/M46/M69 已使用 `:not([readonly])`；main 其余 `.locator('input').first().fill(...)` 目标均为普通文本/密码 input，无 `readonly` 前置控件。
- 同入口：`e2eDbPath()` 统一 `E2E_DB_PATH → STEPBY_DB → 开发库`，与 `db-path.mjs` 同口径，避免只设 `STEPBY_DB` 时直连夹具打到主库。

**检索键 5：固定测试邮箱/登录名与 `/el-link` 选择器**

- 同判据：`e2e_ui@example.com` / `e2e_sw@example.com` / `e2e_pwd@example.com` / `e2e_view@example.com` 全部改为基于本轮唯一 `uname` 的 `${uname}@example.com`；`main.mjs` 中 `'stepby'` 硬编码仅 F95/F96 两处，统一改为常量 `CONFIG.secondaryUsername` / `CONFIG.secondaryPassword`。
- 同入口：`.el-link` 旧选择器（任务名/用户账号名）在 EP 2.x 实际为 `.el-button.is-link`；F65/F104 统一为 `.el-button.is-link, .el-link, a`，并横向检查 main 其余 `.el-link` 命中不承担“行内首入口”。
- 共享工具调用方：`xlsx-fixture.mjs` 表头自检与 `writeEndpointBreadth.mjs` 导入夹具统一去 `*`，与后端 `import_template.rs` 字段表（`登录名称`/`用户姓名`）逐字一致。

**检索键 6：缓存响应信封 `CacheScanVo.rows`（b432 起）**

- 同判据：F22/F144 的 `getNames`/`getKeys` 全部兼容 `data.rows`（不再是裸数组），失败文案同步更新；`request-storm-baseline.json` 登记新增 `GET /system/profile/pref`（tour 巡检只读请求）并刷新密度基线。

**检索键 7：默认出边唯一性双端校验**

- 同判据：后端 `flow_graph.rs` 步 6 `e.condition.is_none() && !default_from.insert(e.from)` ↔ 前端 `flowGraph.ts` 步 6 `if (!e.condition) defaultFrom.has(e.from)`；`flowGraph.guard.test.ts` 新增 L6 跨仓守卫钉两端源码判据，防止只改一侧；网络/单测双证（`flowGraph.test.ts` 新增多条默认边报错用例，菱形汇聚改为一条带条件 + 一条默认）。

**检索键 8：开放重定向断言中的 8080 硬编码**

- 同判据：全仓 e2e grep `localhost:8080` / `127.0.0.1:8080`，只有 F142 把“跳回登录页”写死 8080；改 `new URL(finalUrl).origin === new URL(CONFIG.frontendUrl).origin`，保留真实前提“同源跳转”。

**检索键 9：导入模板表头 `*`**

- 同判据：后端实际模板表头与解析器早已无 `*`（`import_template.rs` 字段表 `登录名称`/`用户姓名`，`async_import_service.rs` 测试断言同）；缺口在 e2e 夹具 `writeEndpointBreadth.mjs` 的 `IMP_HEADERS` 与 `xlsx-fixture.mjs` selftest 仍按旧注释写 `登录名称*/用户姓名*`（旧表头会被后端“导入模板表头不完整”整单 400 拒绝）。故同步夹具去 `*`，并把 `sys_user_handler.rs`/`sys_user_service.rs` 两处过时注释改为与字段表逐字一致；运行态用户导入链路复验通过。

**检索键 10：骨架屏“loading 期间显示”的抓帧时序**

- 同判据：F40 TierB-5 旧写法是“拦截延迟 800ms + 固定 sleep(200) 抓一帧”，路由守卫/水合稍慢时 200ms 尚未挂到列表页，全量高负载轮会偶发 `loading时显示=false, 加载完成后消失=true`（b668 全量第三轮实测一次，前两轮均绿）。改用与 deep M25 相同的**确定性在途加载态**：按住 `/system/user/list` 响应，等 `.skeleton-table` 真正可见并测 boundingBox 后再放行，再用 `waitForFunction` 等骨架屏消失，不再靠固定 sleep 猜。
- 同入口：横向 grep `skeleton-table|SkeletonTable` 全仓 e2e，仅 main F40 仍用“延迟+sleep”抓帧；deep M25 已是按住响应构造加载态，其余仅为等待加载完成/源码静态检查，无同类竞态。

**检索键 11：生产构建 `/prod-api` 前缀与 e2e 路径判据（首轮 fresh deep 暴露）**

- 同判据：首轮隔离环境（`VITE_APP_BASE_API='/prod-api'`）下 M98 5 条失败与 fresh `deep-e2e-reqstats.json` 27221 行键全部带 `/prod-api`。`modules/editDetailFailure.mjs` 的 `DETAIL_PATH_RE` 精确锚定根路径且未剥前缀，计数与 `onRoute` 注入共用同一判据导致“点击落地→详情真实返回→对话框打开”但 `reqCount=0`；`capture-kit.normalizeEndpoint` 也未剥前缀，导致与 `endpoint-coverage.normPath` / `main.mjs apiPath` 的规范键口径分裂。统一收敛为同一纯谓词 `pathname.replace(/^\/prod-api(?=\/|$)/, '')`：M98 新增 `apiPath()` 同时供计数与注入守卫，`capture-kit` 在 UUID/数字归一前剥一次；`endpoint-coverage.normPath` 与 `main.mjs apiPath` 既有实现复核一致（全部仅剥 `/prod-api`，浏览器路由 `/login`、`/index` 是路由不是 API，不剥）。
- 同入口：全 e2e 锚定路径/精确 `pathname` 比较重扫（`deep-e2e.mjs`、`main.mjs`、`modules/*.mjs`、`capture-kit.mjs`），仅 `editDetailFailure.mjs` 使用 `^\/…$` 匹配 API 路径；`noticeDetailFailure.mjs` 结尾锚定、`listLoadFailure.mjs`/`errorBoundarySurvival.mjs` 用 `endsWith`、`wsSessionExpiry.mjs` 的 `/login`/`/index` 是浏览器路由，均不受 `/prod-api` 影响；`main.mjs` 的 profile/job/register 等尾部匹配亦天然兼容。`capture-kit` 是 reqstats 唯一键生产者，其全部调用方（`deep-e2e.mjs`/`main.mjs` 采集器）同点生效。
- 同渲染分支：M98 两条分支（计数 `onRequest`、故障注入 `onRoute`）已共用 `apiPath`；无其它页面注入分支使用根锚定 `pathname`。
- 共享工具调用方：`apiPath` 为 M98 模块局部纯函数；`normalizeEndpoint` 收敛后 fresh 增量采集 `deep-e2e-reqstats.incremental.json` 275 行键 `prod-api` 计数为 **0**，目标 M98 定向 **9/9 PASS**（`_logs/b668_m98_fix.log`）。验收口径：全量 fresh 重跑后 reqstats 键不带 `/prod-api`，且 request-storm 基线按规范键对账。

**检索键 12：干净快照缺发送记录导致 M80 重试链路恒 SKIP**

- 同判据：首轮 fresh deep 的 M80 发送记录页 `emptyState=true, 行数=0`（干净主库快照在 M80 时点尚无发送记录，后续其它模块写入的 2 行 `site/1` 发生在 M80 之后），使「重试行内按钮可点击」「重试-确认框」两条都走 SKIP；上一轮旧运行库存量恰好 1 行，SKIP 28 的棘轮在干净库上回退为 29。`sys_msg_send_log` 没有“创建发送记录”的管理 API（只能由真实投递/重试队列产生），既有 M88（批八十一）已用本地 SQLite 直连落一条 `remark='b81 e2e fixture'` 的夹具并用 `residue-cleanup.mjs::msg_send_log_fixture` 兜底。本轮沿用同一夹具族：M80 在打开页面前插入 `status='1'`（失败终态，行内重试按钮可点且 `handleRetry` 会弹确认框）一行，真实点击「重试」→确认框出现→取消，收尾物理删除并回查残留。
- 同入口：`deep-e2e.mjs` 的 `e2eDbPath()` 统一 `E2E_DB_PATH → STEPBY_DB → 默认库`，与 M88 夹具、`db-path.mjs` 同源；清理兜底复用 `residue-cleanup.mjs` 已有 `msg_send_log_fixture` 谓词（仅更新注释说明 M80 共用），不新增平行清理谓词；`sys_msg_send_log` 的页面状态机（`status==='0'` 禁用重试、`status==='1'` 弹确认）与后端表结构已在 M88 用例覆盖，本轮补的是 M80 UI 真实点击链路。
- 同渲染分支：模块 80 发送记录页此前无夹具、仅两处 SKIP；现在与 M88 夹具同表同标识，无其它分支依赖“库里恰好有数据”。
- 共享工具调用方：`residue-cleanup.mjs::RESIDUE_STEPS` 的 `msg_send_log_fixture` 是唯一清理谓词；目标 M80 定向 **21 PASS / 0 FAIL / 0 SKIP**（`_logs/b668_m80_fix.log`：`行数=1`、确认框已出现、夹具删除 `删除行数=1/残留=0`），定向后库查 `sys_msg_send_log=0` 行。

**检索键 13：`oper_log` 响应体审计盲区（`Content-Length` vs `Body::size_hint`）**

- 同判据：`middleware/oper_log.rs` 旧 b477 分支仅以响应头 `Content-Length` 判断可缓冲长度；Axum `Json`/`Bytes` 在真实 HTTP/1.1 分块传输常无该头，真实写操作 `json_result` 全部落成 `[streaming response, not buffered]`，`oper-log-audit` 读不到 `msg`。改为 `resolve_resp_body_len(header_len, &Body)`：`size_hint()` 的 lower==upper==Some(n) 为精确长度，与头取较大值；只有无头且 `size_hint` 不精确的真流式响应才返回 `None` 走直传；binary 占位长度、超大阈值判断与缓冲脱敏三路统一使用 `known_resp_len`。
- 同入口：全仓检索 `Content-Length`/`to_bytes`/`size_hint` 的响应缓冲判据，只有 `oper_log.rs` 这一处按响应体长度决定是否缓冲（其余导出/上传/流式分支不经审计响应体缓冲）；写操作审计的 `json_result` 唯一来源即此处；无其它入口平行判断。
- 同渲染分支：审计写库无 UI 分支；前端/日志消费侧 `oper-log-audit.mjs` 只读 `json_result` 业务 msg，无需为新逻辑改契约。
- 共享工具调用方：`resolve_resp_body_len` 为 `oper_log.rs` 私有纯函数，`cargo test --lib middleware::oper_log::tests` **56 passed**（含新增行为单测 `resolve_resp_body_len_distinguishes_exact_from_streaming` 四组及更新形状锁）；隔离 fresh 库存量 `sys_oper_log` 新行（如 154007–154014）`json_result` 实测为真实 JSON / `[binary: application/vnd.openxmlformats-officedocument.spreadsheetml.sheet, 5935 bytes, skipped]`，23 条新行 `streaming=0`；最终批 `oper-log-audit --gate` 读数见 §3。

**检索键 14：清理逻辑对“已物理删除/已吊销”对象再次 DELETE（404 噪声真缺陷）**

- 同判据：`recycleRestore.mjs` 模块 99 在调用方兜底路径中，对已经物理删除成功的角色 `idB` 末尾仍无条件再 `deleteRole(idB)`，稳定制造 `DELETE /system/role/{id}` 404；`main.mjs` 的 `mLevelCleanupPats` 只按列表行处理 PAT，未跳过 `status='1'` 已吊销记录，吊销后清理再 DELETE 同样稳定 404。两处均为测试/夹具缺陷（产品正确返回 404）。
- 同入口：M99 改为 `if (!delOkB) await deleteRole(idB)`（仅当软删本身未成功时才兜底）；`mLevelCleanupPats` 增加 `String(pat.status ?? '0') === '0'` 过滤并注释原因；e2e 全仓其他“清理循环 DELETE”逐项检查是否为条件兜底或按未删过滤（`residue-cleanup.mjs` 用直连 SQL 精确谓词，不产生 HTTP 404）。
- 同渲染分支：无 UI 分支；错误源自后端资源不存在（`sys_role`/PAT 不存在返回 404），产品侧行为正确不改。
- 共享工具调用方：定向复核 `deep-e2e.mjs --range=99` **19 PASS / 0 FAIL**（`_logs/b668_m99_fix2.log`）、`main.mjs --feature=48,79` **27/27 PASS**（`_logs/b668_main_f48_f79.log`）；历史窗口已发生的 404 行（role 94052、tokens `b2cf…`/`b7c2…`）只在 `oper-log-allowlist.json` 按精确 id 登记（无通配），并写明原因与修复位置。

**检索键 15：运行态门禁窗口时区与隔离快照外路径 WARN**

- 同判据：`_logs/b668_run_runtime_gates_final.ps1::UtcDate` 的 `ParseExact(..., AssumeUniversal)` 未调用 `AdjustToUniversal`，得到的 `DateTime` 仍为 Local 语义，格式化成 UTC 字符串时 +8h，导致 `backend-log-audit`/`oper-log-audit` 的窗口（11:20..13:08）与 deep 日志窗口（03:20..04:21）不相交。改为 `AssumeUniversal -bor AdjustToUniversal`；窗口与批日志统一 `03:20:24..05:08:02`。
- 同入口：`backend-log-audit` 报 2 条未登记 WARN `备份文件不在备份目录内，拒绝删除（记录仍会被清理）`——隔离快照里旧备份记录存父仓绝对路径，`cleanup` 时 `canonicalize` 落在隔离 `BACKUP_DIR` 外，路径守卫按设计拒绝；在 `backend-log-allowlist.json` 增带 producer `sys_backup_service.rs` 锚点与自足 why 的条目，不改产品守卫；`endpoint-coverage-reasons.json` 补 `DELETE /system/profile/filter-schemes/{schemeId}` 的自足理由（`needs-fixture`，后端单测覆盖）；`oper-log-allowlist.json` 4 条消息按真实契约校正（长度/下限校验、413 请求体上限、en-US 文案）。
- 同渲染分支：不涉及。
- 共享工具调用方：`oper-log-audit.mjs` 已走 `--db=` 与 `db-path.mjs` 同源路径；`backend-log-audit`/`endpoint-coverage`/`operlog-audit-probe`/`perf-throttle-check` 均针对隔离 `127.0.0.1:18095` 后端与文件窗口重跑，最终结果见 §3。

## 2. 本轮改动文件与实现

### 2.1 产品代码（stepby-vue / stepby-axum）

- `stepby-vue/src/views/flow/definition/flowGraph.ts`：`validateGraph` 增加第 6 步“默认边唯一性”，同一节点出现第二条无条件出边时报 `flowDef.validate.multipleDefaultOutgoing`；`flowGraph.test.ts` 调整菱形用例并新增多条默认边用例；`flowGraph.guard.test.ts` 新增 L6 后端/前端同判据守卫；`zh-CN/system.ts`、`en-US/system.ts` 增加双语文案。
- `stepby-vue/src/views/lock.vue`、`src/views/workbench/index.vue`：头像 `alt` 由空串改为可读名称（锁屏用 `layout.navbar.avatarAlt` 插值，工作台用已有 `avatarAlt`）。
- `stepby-axum/src/handler/sys_user_handler.rs`、`src/service/sys_user_service.rs`：两处模板列注释去掉 `*` 口径（模板实际表头由 `import_template.rs` 字段表决定、一直无 `*`；行为修复在 e2e 夹具侧），后端 exe 随源码重编。
- `stepby-axum/src/middleware/oper_log.rs`（b668 新根因）：b477 的“响应体不缓冲”分支只按 `Content-Length` 头判断，而 Axum `Json`/`Bytes` 响应在真实 HTTP/1.1 常不带该头（hyper chunked），导致几乎所有写操作 `sys_oper_log.json_result` 被记成 `[streaming response, not buffered]`，`oper-log-audit` 读不到业务 `msg`。新增 `resolve_resp_body_len(header_len, &Body)`：`Body::size_hint()` 精确（lower==upper）时得到确定长度，与头取较大值，只有无头且 size_hint 不精确的真流式响应才继续直传不缓冲；binary 占位长度、超大阈值、正常缓冲脱敏三路都改用 `known_resp_len`。同步更新形状锁 `missing_content_length_streams_past_instead_of_buffering`（锁 `fn resolve_resp_body_len(` 含 `.size_hint()`、`known_resp_len` 计算行、`else if known_resp_len.is_none()` 且窗口无 `to_bytes`）并新增行为单测 `resolve_resp_body_len_distinguishes_exact_from_streaming`（精确 `Body::from`、头/体较大者、空体+2MB 头、真流式 `Body::from_stream` 四组）。

### 2.2 E2E 脚本与夹具（stepby-vue/tests/e2e）

- `main.mjs`：
  - 缓存信封：F22/F144 读取 `data.rows`；
  - 登录/会话：F34 改用 `/monitor/my-login/list`；F33 适配 b625 错误口令 HTTP 400 + warning toast；F43 用可反序列化但 garde 失败的请求体验证 locale；F51 在 `end_session` 重登后刷新 `ADMIN_STORAGE_STATE`，解除后续身份级联；
  - 表单/入口：F52 排除只读区号 input、动态邮箱、选完多选下拉收浮层；F56/F62 动态邮箱；F65/F104 兼容 `.el-button.is-link`；F95/F96 使用 `CONFIG.secondaryUsername/Password`；
  - 业务契约：F78 WebHook 夹具显式 `timeoutSecs=2` 并断言 `data.ok` 布尔 + `logId>0`；F98 断言 `Math.max(ceil(total/parts), PART_SIZE)` 对齐 `common/upload_chunk.rs::part_size_limit`；F133 删默认直连边后再保存，验证新步 6 校验；F142 按 `CONFIG.frontendUrl` origin 判定开放重定向；F165 统一 `apiPath` 归一 + 写请求明细；F40 骨架屏判据改为按住 `/system/user/list` 响应构造确定性在途加载态（`waitFor` 骨架可见 + `waitForFunction` 消失，替代“延迟 800ms + sleep(200)”抓帧）；
  - 直连库路径：`e2eDbPath()` 增加 `STEPBY_DB` 兜底。
- `deep-e2e.mjs`：刷新运行态契约与稳定性夹具（M27/M28/M30/M46/M53/M67/M69/M71/M85/M86/M87/M88/M90/M92/M94/M96/M100/M101）：`realClick`、readonly、`/monitor/my-login/list`、操作列表头、job run 夹具、`STEPBY_DB`、模板表头、tour 偏好与 401 负向豁免、`ignoreVary`、`toolbarActionClicks` 模块、`waitListQuiet` 函数谓词与用户名 maxlength 语义；新增 `modules/toolbarActionClicks.mjs`；`tour.mjs` 兼容 `stepby-layout-tour:<userId>` 分区键并通过 `WeakMap` 缓存服务端已读版本，抑制高频 `GET /system/profile/pref`；`modules/securityMessageBox.mjs` 先为夹具账号写 `tourSeenVersion=1` 防止自动 Tour 关掉被测口令框；`modules/writeEndpointBreadth.mjs` 与 `xlsx-fixture.mjs` 同步模板表头；`modules/swCacheBoundary.mjs` 的 Cache 查询加 `ignoreVary:true`；`modules/wsSessionExpiry.mjs` 只豁免会话过期登出请求的 401 console error。
- `deep-e2e.mjs`（b668 首轮 fresh 运行后补修）：M80 发送记录页增加本地 SQLite 失败终态夹具（`status='1'`、`remark='b81 e2e fixture'`，与既有 M88 夹具同族），真实点击行内「重试」→确认框→取消，收尾物理删除并回查残留，消除干净快照下两条恒 SKIP；`residue-cleanup.mjs` 的 `msg_send_log_fixture` 同步更新注释（谓词本身复用已有，不新增平行清理）。
- `modules/editDetailFailure.mjs` / `capture-kit.mjs`（b668 首轮 fresh 运行后补修）：M98 新增 `apiPath()` 剥可选 `/prod-api` 前缀并同时用于 `onRequest` 计数与 `onRoute` 故障注入；`capture-kit.normalizeEndpoint` 在 UUID/数字归一前剥同一前缀，与 `endpoint-coverage.normPath`、`main.mjs apiPath` 统一判据，修复生产构建 `/prod-api` 下 M98 5 条全红与 reqstats 27221 行键系统漂移。
- 基线：`deep-e2e-skip-baseline.json` SKIP 32→28（首轮）→27（fresh 重跑修订后）；`request-storm-baseline.json` 按 fresh 全量规范键刷新密度，登记 `GET /system/profile/pref` 并刷新密度（0.5084→0.2697，b668 前序按当时全量；最终刷新值见 §3）。
- `tests/e2e/oper-log-audit.mjs`：DB 路径改为 `--db=` 或 `db-path.mjs` 的 `DB_PATH`（`STEPBY_DB`/`E2E_DB_PATH` 生效），不再固定读主库；与 `endpoint-coverage`/`check-db` 同一事实源。
- `tests/e2e/endpoint-coverage.mjs`：新增 `resolveNewUncovered(prevUncovered, curUncovered, accepted)` 与 `--accept-new-key=<METHOD /path>`（仅配合 `--update-baseline` 生效）。只吸收点名的新增未触达键，未点名仍拒绝落盘；吸收结果写基线 `acceptedNewKeys` 留痕；单独传该旗标或无 `--update-baseline` 时 EXIT=2。新增 4 组自检（吸收成功/未点名拒绝/旗标错用拒绝/覆盖回退仍不可豁免），`--selftest` 78 条双向通过。
- `tests/e2e/endpoint-coverage-reasons.json`：为 14 条新增写路由补真实自足理由（按证据分 `needs-fixture` / `other-suite`）：download-shares、export-subscriptions、export-templates 删除（缺已完成导出任务/模板/订阅夹具，由 `download_share_service.rs` 5 条、`sys_user_pref_service.rs` 25 条单测覆盖）；`/public/alertmanager/webhook`（外部推送无浏览器路径，`alertmanager_service.rs` 5 条单测）；async-import `template`/`precheck`/`submit`（无上传/预检夹具，`async_import_service.rs` 7 条单测 + `sys_task.rs` 集成测试）；`/system/msg/log/export`、`/system/task/{taskId}/cancel|retry`、`/tool/recording-command`（POST/PUT/execute）（由 Rust 集成测试 `sys_msg.rs`、`sys_task.rs`、`recording_command.rs` 直接调用，属 `other-suite`）。
- `tests/e2e/backend-log-allowlist.json`：新增 `报表订阅邮件推送跳过：平台邮件未启用`（带 producer 锚点 `sys_report_service.rs:1881`，b232-B1 `MailAvailability::Off` 的设计跳过需可观测）；退役 `JSON 请求体解析失败`（全量历史仅在 21:47:45 诊断轮出现，权威 deep/main 批次无发送方，`--retire-stale` 已在整批窗口核验后移除）。
- `tests/e2e/RUN-RECIPE.md`：§3.72 补 `--accept-new-key=` 用法与 78 条自检口径；§3.89 补隔离库 `STEPBY_DB`/`--db=`、整秒 UTC 窗口、跨午夜按权威轮派生批日志方法，以及 b668 `oper_log` 响应体捕获修复后的占位符判读。

## 3. 验证证据

- **后端定向单测与构建**：`cargo test --lib middleware::oper_log::tests` **56 passed / 0 failed**（`_logs/b668_operlog_test.log`，含新增 `resolve_resp_body_len_distinguishes_exact_from_streaming` 四组与更新形状锁）；`cargo fmt --all -- --check` RC=0（`_logs/b668_fmt_check.log`）；`cargo build --bin stepby-axum` **EXIT=0**（`_logs/b668_build_fix.log`，耗时 5m45s，产出 `target/debug/stepby-axum.exe` mtime 2026-12-24 03:18:12 UTC）。
- **前端定向与类型检查**：`npx vitest run src/views/flow/definition/flowGraph.test.ts src/views/flow/definition/flowGraph.guard.test.ts` **2 files / 28 tests passed**（`_logs/b668_vitest_flow.log`）；`npm run typecheck`（`vue-tsc --noEmit`）**EXIT=0**（`_logs/b668_vue_typecheck.log`）；生产构建 `pnpm build` 产出隔离静态 `frontend-dist`（`_logs/b668_vue_build.log`）。
- **Helm UNRUN 收口**：使用仓库内官方二进制 `_logs/tools/helm/windows-amd64/helm.exe`（2024-11-14），`_logs/b668_helm_matrix.log`：11 条渲染形态 + 3 条反例 + 2 条活性判据全过并输出 `HELM_MATRIX OK`；`_logs/b668_helm_nginx.log`：渲染 90 条 nginx 指令、`nginx -t` 通过、body limit 10m 与模板一致。
- **fresh deep 全量（隔离真实环境，PID 104688，`127.0.0.1:18095`）**：`_logs/b668_deep_final.log` / `.exit`（`FULL_DEEP_RC=0`）：**101 模块 / 检查 1521 PASS / 0 FAIL / SKIP 27**（耗时 3659.7s），权威窗口 `2026-12-24 03:20:35.686 .. 04:21:39.187 UTC`；`screenshots/deep-e2e-reqstats.json` **27210 行**、`/prod-api` 键 **0**、`full=true`、`modulesPlanned=modulesAttempted=101`、`modulesWithZeroVerdicts=[]`；`deep-e2e-skip-baseline.json` 从 28 收紧到 **27**（`SKIP 低于基线（27 < 28）`）；`request-storm-baseline.json` 刷新为 **776 键 / 122362 次请求**且 `--gate` **EXIT=0**（`_logs/b668_request_storm_update.log`、`_logs/b668_request_storm_gate.log`）。定向回归：M98 `_logs/b668_m98_fix.log` **9/9 PASS**、M80 `_logs/b668_m80_fix.log` **21 PASS / 0 FAIL / 0 SKIP**（夹具删除 `删除行数=1/残留=0`）。
- **fresh main 全量（同一隔离环境）**：`_logs/b668_main_final.log` / `.exit`（`FULL_MAIN_RC=0`）：汇总 **总计 1672 / 通过 1664 / 失败 0 / SKIP 8**，日志实测 **1664 条 `✅ PASS [功能N]` 行、0 条 `❌ FAIL`、8 条唯一 SKIP 明细**；权威窗口 `2026-12-24 04:28:03 .. 05:07:59 UTC`；`main-clickfails.json` 为本次全量产物（共 1 条，未被同键点击救回 0 条，形状 1 类）；上传残留清理“本次运行无新增上传文件（预跳过 626 个应用产物）”。
  - **报告文件覆盖的如实登记**：fresh main 结束时 `screenshots/test-report.json` 为 1672/1664/0（timestamp `2026-12-24T05:07:59.284Z`）；其后定向运行 `main.mjs --feature=48,79`（已同步按 `status='0'` 过滤已吊销 PAT）按既有固定落盘逻辑把该文件重写为局部 **27/27、timestamp `05:29:45.153Z`**。该局部报告已留档 `_logs/b668_main_f48_f79_test-report.json`，**fresh 全量汇总以 `_logs/b668_main_final.log` 的逐行计数与汇总行为准**，不以被覆盖的局部 `test-report.json` 冒充全量；`main-clickfails.json` 未被局部运行覆盖。
  - 定向回归：M99 `_logs/b668_m99_fix2.log` **19 PASS / 0 FAIL**（`if (!delOkB) await deleteRole(idB)` 后无多余 404）；`main.mjs --feature=48,79` `_logs/b668_main_f48_f79.log` **27/27 PASS**（PAT 清理不再 DELETE 已吊销项）。
- **运行态门禁 14 节全部 EXIT=0**（`_logs/b668_run_runtime_gates_final.ps1` → `_logs/b668_runtime_gates_final.log`，尾行 `=== ALL DONE failed=0 ===`；窗口固定 `backendLog 2026-12-24T03:20:24Z..05:08:02Z`、`operLog 2026-12-24 03:20:24..05:08:02`；可读复核日志 `_logs/b668_*_final_readable.log`，门禁完成后已停止隔离后端 PID 62344）：
  - `request-storm --gate`、`console-allowlist-audit --gate`、`action-inventory --gate`、`click-failure-audit --gate`、`operlog-audit-probe`、`perf-throttle-check`、`test-data-audit`、`view-reachability-scan --strict --db <隔离库>`、`db-state-audit <隔离库>`、`tz-column-audit --gate --db <隔离库>` 全部 **EXIT=0**；`perf-throttle-check` 实测 Slow 3G FCP/LCP 5108/5108、CPU 4x FCP/LCP 488/1520 均达标；`test-data-audit` 通过条件轮询（距最近 `sys_oper_log` ≥2 分钟）后执行，无固定空等。
  - `backend-log-audit --gate`：**2340 条记录 / 未登记 0 / 非 tracing 行 0 / 未命中允许表 0**，允许表 **30 条**逐条带理由且锚点活性校验通过（含隔离快照旧备份绝对路径 WARN `sys_backup_service.rs` 条目）。
  - `oper-log-audit --gate`：窗口内 **708 条操作 / 106 条失败 / 已登记 106 / 未登记 0 / 允许表未命中 0**，允许表 **91 条**（1 条条件型未触发但生产者仍在：备份 60s 频率锁）；历史窗口 404 仅按精确 id 登记（role 94052、tokens `b2cf…`/`b7c2…`）。
  - `endpoint-coverage --update-baseline --operlog` 与 `--gate --operlog` 均 **EXIT=0**：触达源 oper_log+reqstats / 写路由 **222** / 触达写端点 **121** / 未触达 **118**；**118/118 已签名**（todo 欠账 0、可退役 1）；基线与本轮窗口一致（`03:20:35.686 .. 04:21:39.187`），**118 → 118**，新增 0、消失 0。

## 4. 影响面与边界

- **产品面 4 处**：`flowGraph.ts` 增加“同一节点多条无条件默认出边”校验并配中英文案、单测与跨仓 L6 守卫（与后端 `flow_graph.rs` 步 6 同判据，前端不再允许保存后端必 400 的流程图）；`lock.vue`/`workbench/index.vue` 头像 `alt` 改为可读名称；axum `sys_user_handler.rs`/`sys_user_service.rs` 同步两处过时注释（后端导入模板表头与解析器本就没有 `*`，行为修复在 e2e 夹具）；`middleware/oper_log.rs` 修复 `Content-Length` 缺失时响应体不缓冲导致的 `json_result` 审计盲区（`resolve_resp_body_len(header_len, &Body)`，`size_hint` 精确长度与头取较大值，仅真流式响应直传）。**无 schema/迁移/权限键/菜单/路由注册表/OpenAPI 路由变更**。
- **E2E/夹具面**：`main.mjs`、`deep-e2e.mjs`、`tour.mjs`、`xlsx-fixture.mjs`、`capture-kit.mjs`、`oper-log-audit.mjs` 与 `modules/*.mjs` 修改测试脚本/夹具与基线；`deep-e2e-skip-baseline.json` 从 32 条收敛到 **27 条**（M80 发送记录页增加与 M88 同族的失败终态夹具后两条恒 SKIP 消除，fresh 实测 `SKIP 低于基线（27 < 28）` 并收紧）；`request-storm-baseline.json` 随 fresh deep 全量刷新为 **776 键 / 122362 次请求**（`/prod-api` 键 0），使后续门禁按当前真实端点面判密度回归。
- **运行态门禁输入面**：`endpoint-coverage-baseline.json` 随 fresh deep 窗口更新为 **118 条**（写路由 222 / 触达写端点 121 / 未触达 118，118/118 签名、新增/消失 0、todo 欠账 0）；`backend-log-allowlist.json` **30 条**（含隔离快照旧备份绝对路径 WARN）；`oper-log-allowlist.json` **91 条**（4 条按真实契约更新 + 2 条历史窗口 404 精确 id 登记，无通配）；`endpoint-coverage-reasons.json` 为 `DELETE /system/profile/filter-schemes/{schemeId}` 补自足理由。
- **隔离边界**：全部运行态 e2e 与门禁打在 `_logs/b668_e2e_run/data/stepby.db`（主库只读快照）与 `http://127.0.0.1:18095`；主库 `stepby-axum/data/stepby.db` 与 8080 端口零写入，历史证据日志不改写。fresh deep/main 窗口均为 UTC 同日（`2026-12-24 03:20:26 .. 05:08:00`），后端日志只有单份 `app.log.2026-12-24`。
- **环境处置**：`helm` 不在 PATH，使用仓库内 `_logs/tools/helm/windows-amd64/helm.exe` 实跑并保留日志；本机 pnpm 共享 store 曾被其它进程截断（`stepby-vue/node_modules` 出现 4079 个零字节 JS/JSON），清理 store 零内容文件后用隔离 store 重装依赖再跑 Vitest，`node_modules` 不入库、不影响三仓提交。
- **未验证边界**：本轮不推进 P1-2 发布级 CI workflow 的实际触发；真实外部 SMTP/IM/WebHook/Alertmanager、Docker/Redis 集成套件未在本批重跑（不 mock、不宣称通过）；主库历史数据与既有审计留痕保持只读。

## 5. 收尾门禁、悬挂审计与三仓提交

- **静态矩阵 39 节全部 EXIT=0**（`_logs/b668_run_static.ps1` → `_logs/b668_static_audits.log`）：OpenAPI 文档出口 488 / 声明 488 / 响应契约 488 / 运行面 path 412、无文档端点 0；metrics 54 族 / 未说明 0 条；link-audit GATE PASS（tables 69 / routes 495 / APIs 407 / pages 135，L1/L2=0）；view 152/152；db_state 71 表 CRIT 0 / WARN 1 / INFO 5；recovery_gap 阻断 0（文档级悬挂 49 已定性 49 / 未定性 0）；ts_export 89 声明 / 89 实出 / 89 前端库内 / 89 可比对正文；probe_path_audit、py_console_discipline 通过。
- **文档门禁与手工守卫**：`python scripts/run-gates.py --only doc --log _logs/b668_gates_doc.log` **PASS 7 / FAIL 0 / UNRUN 0**（226s，EXIT=0，`_logs/b668_gates_doc.exit` 为 `GATES_DOC_RC=0`；docgate 209.5s / dupdoc / docdeltasynth / docdelta / metricsdoc / docnumsynth / docnum 全部 PASS）；11 项手工守卫 `_logs/b668_run_guards.ps1` 全部 EXIT=0（`_logs/b668_manual_guards.log`）。收尾排查：临时独立 CARGO_HOME 副本 `_logs/b668_cargo_home` 曾实体落在仓内被 config_structure 采集面扫成 352 条（判据自身输入污染，非产品缺陷）；改用全局补齐的 crate 缓存并移除该临时树后，完整重跑静态矩阵 39 节全部 EXIT=0。
- **Graphify 与悬挂审计**：`graphify update .` EXIT=0（`_logs/b668_graphify.log`：51546 nodes / 108369 edges / 1827 communities；graph.html aggregated 1827 community nodes / 8237 cross-community edges；2 个 code file 未产出符号：`stepby-vue/src/i18n/locales/en-US/monitor.ts` 与 `zh-CN/monitor.ts`；归档备份 curated graph 4 文件；产物不入库）；提交后捕获 lint-staged 备份 `1f875ef6`（WIP on main: 82c46fe2，备份态树 `2ec6d7c`，prettier/eslint 格式化 4 个 e2e 文件后入 HEAD `acb4d4ad`，无独有未提交内容），已生成归档包装 `cc9e3120817714bdbb7d0d71d38f36b1b94f0e07`（父：旧 tip `aec1ff87` + 备份 `1f875ef6`）并入 `refs/archive/lint-staged-backups`，基线 `dangling-audit-baseline.json` 补 disposition 后更新（archived 432→433），`_logs/b668_dangling_post.log` 与收尾复跑 `_logs/b668_dangling_final.log` 均 **EXIT=0**（合计 20 枚无新增，archived 433 枚逐枚核对）。
- **三仓提交**：stepby-axum `e913ad43abc685d01d4f8f069cd3b5a7fa6449c9`；stepby-vue `acb4d4ad229ada6b2e7eaa2f0870d26e663a34e1`；root 文档/脚本/子模块指针提交 `b5bce445aa0b2f7b261d54da260ffb72ca87c0c0` + 收尾哈希记录补提交（三仓 clean、stash 0、root gitlink 与子仓 HEAD 一致，核验见 `_logs/b668_git_verify.log`）。