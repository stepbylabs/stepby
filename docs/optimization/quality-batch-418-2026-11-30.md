# 质量批次 b418（2026-11-30）

> 开轮基线：`run-gates.py` 全量电池 **PASS 119 / FAIL 0 / UNRUN 8（127 把）**，与 b417 收口一致，无回归。
> 节奏：本轮为变化面轮；因动了共享仓储（`sys_task` 三个咽喉）与初始化时序，后端跑**全量 libtest**（纪律要求：改共享写入点必须全量）。
> 用户当轮追加口径：**项目未上线，不考虑向后兼容**——旧的兼容代码经评估后直接移除（§一 表 5–7）。

## 一、立案（真机取证）

| # | 缺陷 | 取证 | 根因 |
|---|------|------|------|
| 1 | **WebHook 导出忽略「事件类型」筛选** | 回码：`views/system/webHook/index.vue` 的搜索表单里 `v-model="searchEventTypes"`（独立 `ref`），而 `useCrudTable` 导出只拼 `queryParams` ⇒ 用户筛了事件类型，导出仍是全量 | b372 已登记 config/dict/role 三页同族缺陷，WebHook 是**第四页**（当时采集面只认 `dateRange` 文本，没有"搜索表单内其它状态"这一维） |
| 2 | **`sys_task` 孤儿 `pending/running` 行无收敛通道** | 真机：手工植入两行 `running`（2 小时前 / 1 分钟前）→ 重启后端 → 只有陈旧行变 `failed`，新鲜行保持 `running`（§五）。回码：b407 注释声称"各自链路负责"，实际**只有 replay 域**有回收器（`op_recording_replay::reclaim_stale_run`），导出/备份/告警等类型的行一旦创建方进程消失就永久 `running` | 三类后果同源：任务中心永远转圈（不可重试）、保留期清理按"未终态"跳过（永不清理）、批量删除只收终态（不可删除）。归属声明写在注释里，没有任何锁把它变成事实 |
| 3 | **未知 `report_type` 静默产出 null 快照** | 回码：`generate_snapshot` 的 `match` 兜底 `_ => Value::Null`；订阅指向未知类型时**推送一张空报表 + 任务标成功 + 推进 `last_run_time`** | b414「未知值 ⇒ 静默 false」同族：同一份白名单在写侧校验、读侧不校验，绕过 API 的坏行（改库/导入/旧版本遗留）在订阅链上永久静默 |
| 4 | **任务中心 `pending` 不轮询** | 回码：`hasRunningTask` 判据 `t.status === 'running'`；后端 `OPEN_STATUSES = ["pending","running"]` ⇒ 任务创建后到首次上报进度之间的窗口里列表不刷新，"刚发起的任务"要手动刷新才出现 | 前端同一语义用了比后端更窄的判据，两个事实源 |
| 5 | **WS 鉴权保留 `?token=` 兼容面** | 回码：`ws_handler` 同时接受子协议与 query token；query token 会进访问日志/Referer/浏览器历史 | 未上线不存在存量客户端；两条入口意味着"其中一条永远没人测"（本轮真机探针即证实：改子协议后旧探针只测死分支） |
| 6 | **`OnlineQueryDto` 的 `serde(alias)` 是死代码** | 回码：`#[serde(rename_all = "camelCase")]` + `#[serde(alias = "userName")]`——别名与主名**逐字相同**，永远不生效，只会让读者以为"两种拼写都支持" | 历史兼容代码 + 命名规则变更后的残留 |
| 7 | **前端 `/user → /index` 兼容重定向是假路由** | 回码：`router/index.ts` 里该条重定向既不在菜单、也不在任何后端契约里；未上线无存量书签 | 同上 |
| 8 | **真机探针 `ws` 段三处缺陷（探针自身，非被测系统）** | 真机首跑：`造数：新增 WS 测试用户 status=400 用户名不能重复` + `ws 执行异常 too many values to unpack (expected 2)` | ① `st, user_token = ctx.http(...)` 按**两元组**解包，而 `http()` 自 b415 入库起就返回三元组 ⇒ 每次都在登录处抛异常，**WS 段所有断言从未执行过**；② 缺"先清同名残留"（其它子命令都有），上一轮中断留下的 `b999probews` 直接把本轮"新增"挡死；③ 收到推送的判据是"首个业务帧"，而升级成功服务端立刻推 `type=system/kind=connected` ⇒ "收到推送"恒绿（假绿）；随后的"不回传正文"又在搜 `"probe"`，命中自己造的标题 `b999probe-ws-notice`（假红） |

## 二、修法（全部真实现，无占位）

| # | 落点 | 说明 |
|---|------|------|
| 1 | `stepby-vue/src/views/system/webHook/index.vue:596` | `exportParams: () => ({ ...queryParams.value, eventTypes: searchEventTypes.value.join(',') \|\| undefined })`——与列表查询（`:676`）同一口径 |
| 1 | `stepby-vue/src/views/exportParamsWiring.guard.test.ts:38` | 采集面从"只认 `dateRange`"泛化为 `searchFormBindings()`：解析 `<el-form :model="queryParams">` 到首个 `</el-form>`，取出**一切非 `queryParams` 的裸标识符绑定**（排除 `UI_ONLY_BINDINGS = {showSearch}` 这类纯 UI 状态）；登记面 3 页 → **4 页**（config/dict/role/webHook），新增 WebHook 双向夹具（缺 `exportParams` ⇒ 红；补上 ⇒ 绿）+"对话框 v-model 不算搜索状态"用例 |
| 2 | `stepby-axum/src/repository/sys_task.rs:245` | `settle_stale_open_tasks(stale_before, exclude_types, result_msg, now)`：**单条原子 UPDATE**，谓词 `Status.is_in(OPEN_STATUSES) AND CreateTime < cutoff AND TaskType NOT IN 豁免`；`result_msg` 过 `text_limit::clamp_chars`（b417 单源）；`progress/current` 保留原值（不伪造进度）；`create_time IS NULL` 保守不动 |
| 2 | `stepby-axum/src/service/sys_task_service.rs:131,142,149,540,569` | 常量 + 收敛入口 + 周期回收器：`DOMAIN_SETTLED_TASK_TYPES = ["replay"]`（域内自管豁免）、`STALE_TASK_AFTER_SECS = 1800`、`STALE_TASK_RECLAIM_INTERVAL_SECS = 300`、`const _: () = assert!(interval < stale)`；`spawn_stale_task_reclaimer` 走 `common::background::run_tracked` + `MissedTickBehavior::Delay`（不补拍堆积） |
| 2 | `stepby-axum/src/initialize/mod.rs:656` / `src/main.rs:85` | 启动期兜底（4.2c-b，失败不阻断启动）+ 周期回收（启动期只覆盖"进程被杀后重启"这一种死法） |
| 2 | 判据（同文件 `:617` / `:678`） | `every_task_type_declares_an_orphan_policy`：每个 `TASK_TYPES` 成员必须有归属（域内豁免或通用线），豁免项必须真实存在（防悬空）、收敛入口必须把常量传给仓储、仓储不得硬编码 `"replay"`、`is_not_in` 必须存在；`stale_line_matches_the_audit_horizon`：**运行时读 `../scripts/db_state_audit.py`** 解析 `dt.timedelta(minutes=N)` 与 1800 对账（注释声称"同源"不算判据） |
| 3 | `stepby-axum/src/service/sys_report_service.rs:1050,1069` | 生成前 `validate_report_type(&report.report_type)?`（与写侧同一白名单）⇒ 未知类型 400 点名；兜底分支 `_ =>` 改 `other =>`（`tracing::error` + `bad_request`），防御纵深不再"静默 null" |
| 3 | 判据 `:2155` | `unknown_report_type_is_never_folded_into_an_empty_snapshot`：白名单调用必须在 `match` 之前、match body 不含 `Value::Null`、`validate_report_type("bogus").is_err()` |
| 4 | `stepby-vue/src/views/system/task/index.vue:553` | `OPEN_TASK_STATUSES = ['pending','running']`（与后端 `OPEN_STATUSES` 同集合），`hasRunningTask` 用集合判定 |
| 5 | `stepby-axum/src/handler/ws_handler.rs:334` | token **只**从 `Sec-WebSocket-Protocol: bearer.<jwt>` 取，缺失即 401；删除 `WsAuthQuery` 与 `Query(query)` 提取器 |
| 5 | `stepby-axum/src/integration_tests/ws.rs:93,242` | 新增 `ws_request` 助手（统一子协议握手）；新增 "2b"：**合法** token 仅放 query 必须 401；模块文档写明"token 不得出现在 URL" |
| 5 | `scripts/realtime_probe.py:834` | 探针握手改子协议——探针与真实前端（`utils/websocket.ts`）必须走同一条路径，否则"探针绿"只证明死分支 |
| 6 | `stepby-axum/src/handler/monitor_online_handler.rs:47` | 删除与 camelCase 主名逐字相同的 `serde(alias)`（两处），注释说明为何删 |
| 7 | `stepby-vue/src/router/index.ts:127` | 删除 `/user → /index` 重定向并注明理由（未上线、无存量链接） |
| 8 | `scripts/realtime_probe.py:65,935,942,965,1002` | ① 登录改用 `ctx.login(..., tok_holder=False)`（三元组契约的唯一入口，同时不污染管理员令牌）；② 造数前按**精确名**清同名残留（b416 教训：`userName` 查询是 LIKE）；③ 推送判据只认 `type == "notice"` 并断言 `action == "published"`（区分"新公告入通知中心"与"刷新铃铛"）；④ 正文哨兵改独立常量 `SECRET-BODY-b418-DO-NOT-ECHO`，并断言 `noticeContent` 键不存在；⑤ "关闭连接"断言 detail 改 `closed={closed}`（fail 文案不再在 PASS 行里冒充结论） |

## 三、同类横向检索（四维，AGENTS 铁律 3）

| 维度 | 检索键 | 命中 | 判定 |
|---|---|---|---|
| 同一判据 | `status === 'running'`（前端未终态判定） | `views/system/task/index.vue`（缺陷，已改集合）、`components/TaskProgress/index.vue:109,173,193,229,257`（**本就** pending+running）、`composables/useCommandRun.ts:164` 与 `views/tool/recording/index.vue:1385`（单次运行轮询） | 后两类**非缺陷**：回放运行态只有 `running/success/failed/partial`（`op_recording_replay.rs:29`），无 `pending` 阶段；且两处把未知状态显式映射成 `error` 而非静默成功 |
| 同一判据 | `Value::Null` 作为兜底返回值 | 仅剩 `sys_report_service.rs` 的两处**注释**（判据文本），生产代码 0 处 | 单点已收口，无第二处"未知 ⇒ null" |
| 同一判据 | `#[serde(alias = ...)]` 与 `rename_all` 重名 | 全仓 20+ 处 alias，除已删的两处外全部是 `params[beginTime]` / `params[endTime]`（驼峰推导不出来的查询位）与一处测试守卫内的 `history_id` | 后者是**必要**别名（query 参数名带方括号），非死代码 |
| 同一入口 | `useCrudTable({` + `exportUrl` 的页面 | 全仓登记面 4 页（config/dict/role/webHook） | 4/4 均有 `exportParams`；守卫覆盖采集面，新增页面未登记会红（`views` 目录扫描） |
| 同一入口 | `sys_task` 的写入咽喉 | `advance_progress_if_open` / `settle_if_open` / `settle_stale_open_tasks` 三条 | 三条共用 `Status.is_in(OPEN_STATUSES)`；新增第四条会被 `settle_stale_open_tasks` 的形状锁（仓储为唯一常量出处）与 b407 的咽喉注释同时提醒 |
| 同一入口 | 任务类型的归属声明 | `TASK_TYPES` 全量（形状锁逐项检查） | 每个类型要么进 `DOMAIN_SETTLED_TASK_TYPES`（有自管回收器），要么归通用线；新增类型忘了声明 ⇒ 编译期常量断言 + 单测双红 |
| 同一渲染分支 | 任务状态渲染（标签/进度/按钮） | `views/system/task/index.vue:449,464`（颜色/文案）、`TaskProgress`（浮层） | 与轮询判据读同一字段，集合语义一致（`pending` 也显示"进行中"样式） |
| 共享工具全部调用方 | `ctx.http(` 两元组解包 | 全脚本仅 `cmd_ws` 一处（已改）；其余全部 `st, j, _` / `st, body, hdrs` | 该类缺陷只有一处，且已由 `ctx.login` 收敛（令牌获取唯一入口） |
| 共享工具全部调用方 | WS 客户端实现 | `scripts/*.py` 仅 `realtime_probe.py` 一份（`_ws_handshake`），`stepby-vue/src/utils/websocket.ts` 为唯一前端实现 | 两处都走子协议；无第三条路径 |

## 四、候选排除（扫描后证伪，附证据）

| 候选 | 结论 |
|---|---|
| 其它页面导出漏搜索条件 | **已收敛**：4 页全部有 `exportParams`；守卫采集面泛化后对"搜索表单内新增独立状态"默认报错，属"结构上不可再犯" |
| 其它 `match` 兜底静默返回空值 | **证伪**：全仓生产代码 `_ => Value::Null` 0 处（grep 命中均为本轮的判据注释）；`sys_report_service` 之外无同类 |
| 其它死 `serde(alias)` | **证伪**：剩余 alias 全部是 `params[...]` 形态的查询位（驼峰推导不出来）与一处测试守卫 |
| 其它兼容重定向/假路由 | **证伪**：`router/index.ts` 仅剩布局默认 `redirect: '/index'`（合法），无第二条兼容路由 |
| 其它"声称已回收"的注释 | **证伪**：任务域只有 `sys_task` 一处假声明（已修）；`replay`/`webhook`/`chunk` 三处的回收器都有对应 `spawn_*` 与单测 |
| 前端单次运行轮询是否也该收 `pending` | **证伪**：运行态枚举无 `pending`（§三），且未知状态已显式映射 `error`；把 `pending` 加进去会让"刚启动"被当作终态 |

## 五、验证

| 项 | 结果 |
|---|---|
| 新增/受影响单测 | `repository::sys_task::stale_open_settle` 3 例（6 行种子：陈旧导出→收、陈旧 other→收、陈旧 replay→豁免、新鲜→不动、终态→不动、`create_time NULL`→不动；断言 `settled=2` 且 `progress=40` 保留 / 收口后保留期清理可见 / 原因串被钳制）；`sys_task_service` 2 例（类型归属 + 审计阈值同源）；`sys_report_service` 1 例；`ws_handler` 1 例；`integration_tests::ws` 新增 1 例 |
| 变异（判据有效性，三次，全部 `cp` 还原 + `touch` 复绿） | ① 删 WebHook `exportParams` ⇒ 守卫红 `页面有独立搜索状态 searchEventTypes`；② `settle_stale_open_tasks` 的 `CreateTime.lt(stale_before)` 换成 `TaskId.gt(0)` ⇒ `assert_eq! left: 4 right: 2` 红；③ 删 `validate_report_type(...)` ⇒ "快照生成必须先过白名单校验" 红 |
| 全量 libtest | **2938 passed / 0 failed / 1 ignored**（EXIT=0，332.91s，`/tmp/b418_libtest_full.log`；b417 为 2931/0/1 ⇒ +7 例） |
| WS 集成测试 | `integration_tests::ws` **8 passed / 0 failed**（含"合法 token 仅在 query ⇒ 401"） |
| 真机 · 孤儿收敛 | 植入 `task_id=73`（2 小时前 `running`）、`74`（1 分钟前 `running`）→ 重启 → `73=('failed','任务执行方已消失…请重新发起',progress=40)`、`74=('running',NULL)`；日志两行：`sys_task_service.rs:554 … settled=1 stale_after_secs=1800`、`initialize/mod.rs:669 启动期收敛孤儿任务行 1 条` |
| 真机 · WS 链路 | `python scripts/realtime_probe.py ws` **12 PASS / 0 FAIL**：`seen_types=['system','notice']`、`action='published'`、载荷无 `noticeContent`、停用后一个心跳拍内 Close + `sessionExpired` 原因帧 |
| 真机 · 业务流程 | `python scripts/realtime_probe.py ws flows`：`flows` 段 48 条全 PASS（含 `导出任务的操作人是真实用户 operator='admin'`） |
| 前端 | `vue-tsc` 通过；prettier / eslint 干净；受影响测试集（导出守卫 + `useCrudTable` ×2 + `TaskProgress`）**112 passed / 0 failed** |
| 静态 | `cargo check` 通过；`cargo fmt --check` FMT=0；`cargo clippy --workspace --all-targets` CLIPPY=0（首跑 101 是 `assertions_on_constants`，见 §八） |
| 文档/卫生门禁 | `doc / heading / mdtable / nclaim / dupdoc / docnum / eol / docdelta / hyg / sensit / console / rusthyg / iflet / pcd / recover` 两批 **27 PASS / 0 FAIL / 0 UNRUN**（`/tmp/b418_gates_docs.log`） |
| 全量门禁电池（127 把） | **PASS 119 / FAIL 0 / UNRUN 8**，与开轮基线逐项一致（无回归），1374s，`/tmp/b418_gates_baseline.log`（仓根 `_b418_baseline.*` 已 gitignore）。8 项 UNRUN 均为设计内：`docdelta`（提交前判据，提交后无差异对象）、`actsynth/actgate/perfthrottle/backendlog/operlog/endpcov/clickfail`（需 e2e/后端运行窗口）。电池在**代码终态**上整跑；此后仅文档增量（台账回填 + 基线数字），文档族门禁已在提交前（18 PASS）与提交后（10 PASS / docdelta UNRUN）各复跑一次 |
| 探针残留 | 按形状谓词（`realtime_probe.exec` 调 `residue-cleanup.mjs` 的 `probeSweepSteps`）实删 **11 行 / 6 表**（users 5、depts 2、role 1、post 1、dict_type 1、dict_data 1），来源是 b415–b417 期间中断的探针轮次 |

## 六、落地与收口

| 仓 | 提交 |
|---|---|
| stepby-axum | `95f7b4d` fix(task,report,ws,b418)：孤儿任务行收敛 + 未知报表类型点名 + WS 只走子协议（9 文件，+600/−38） |
| stepby-vue | `a10964d` fix(frontend,b418)：导出补事件类型 + 任务页 pending 轮询 + 删假路由（5 文件，+140/−30） |
| 根仓 | `29c7fe6` docs(quality,b418)：台账 + CHANGELOG + 基线同步 + 探针修复 + 子仓指针（11 文件，+181/−21） |

- **悬挂提交**：vue 提交时 lint-staged 留下 **3 枚**备份（两次 commitlint 失败 + 一次成功提交各 1 枚，三枚 `^{tree}` 均 = `7cd4f74` = HEAD `a10964d` 整树、`git diff` 空输出）——已按 b86 顺序「先归档、再登记」并入 `refs/archive/lint-staged-backups`（链尾 `e581fd0`），逐枚证据写入 baseline `dispositions`；`--update-baseline` 后复审 **27 枚 = 基线，无新增**。
- **运行期资源**：本轮启动的后端进程已停止（8080 无监听）；`/tmp` 下的日志不入库。
- **基线同步**：`AGENTS.md` / `TESTING.md` / `docs/optimization/current-baselines.json` 同批更新为 **2938**。
- **CHANGELOG**：按既有惯例只在**根仓** `CHANGELOG.md` 增补（子仓 CHANGELOG 只在发版时汇总；b416/b417 同样未改子仓）。

## 七、挂账

无。

## 八、过程记录

- **探针"从没跑过"比"跑红"更危险**：`ws` 段的 `st, user_token = ctx.http(...)` 是 b415 入库时写的，而同一提交里 `http()` 已经是三元组——两者一起进来的不匹配让该段**每一轮都在登录处抛异常**，异常文本 `too many values to unpack` 看起来像"环境问题"。修完解包后立刻暴露第二个问题（残留同名用户）和第三个问题（首帧假绿）。教训与 b416 的 429 假绿同族：**工具自己失败时，先证明它真的跑到了断言**。
- **假绿与假红可以同时存在于一条断言链**：`公告发布后收到 WS 推送` 因为连接建立帧而恒绿；紧随其后的 `推送载荷不回传公告正文` 因为搜 `"probe"` 命中自己造的标题而恒红。前者掩盖了"notice 帧从未到达"，后者让人以为"载荷泄露正文"。**断言的观测对象必须是契约帧，判据串必须与被测数据无关**。
- **`clippy::assertions_on_constants` 把"同源"判据逼成了真判据**：最初 `assert!(STALE_TASK_AFTER_SECS == 1800)` 直接写常量比较，clippy 101 拒绝；改为**运行时读 `scripts/db_state_audit.py`** 解析 `timedelta(minutes=N)` 再比对——反而把"注释声称同源"变成了"脚本一改就红"。
- **形状锁自伤一次**：`!body.contains("Value::Null")` 命中了我自己写的注释 `_ => Value::Null`；把注释改写成"其它 ⇒ JSON null"后复绿。**写"字面必须不在"的锁之前，先确认自己不会写下那个字面**。
- **旧文档里的数字要跟着改**：`db_state_audit.py` 的 WARN 文案原本写"各自链路负责"（b407 的假声明），本轮同步改为"孤儿收敛器未生效或回收失败"，否则运维照着文案排查会找错方向。
