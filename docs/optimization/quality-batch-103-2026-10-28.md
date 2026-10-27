# 批一百零三（b103）质量收口 —— 租户写面事务化、接口拒绝不再拆页面、判据窗口相交闸共享（2026-10-28）

> **轮次档位：增量轮**（按 2026-10-27 福哥定的节奏，全量测试每十轮一次；下一次全量在 **b110**）。
> 本批只跑 ① 本批变化链路的判据 ② 改动公共件（`dataset-window.mjs`）的影响面 ③ 静态与数据面收口，
> 并在台账里逐条说明"没跑的那部分为什么不受本批影响"。所有"现行基线"数字已同步
> `docs/optimization/current-baselines.json`，由 `doc_baseline_check.py --gate` 对账（EXIT=0）。

## 0. 结论表

| 编号 | 结论 | 关键证据 |
|---|---|---|
| N-103-1 | 租户**停用**与撤销该租户全部 PAT 收进同一事务；重新启用不复活 PAT | 形状锁 + `test_change_status_revokes_pats_with_the_status_change` |
| N-103-2 | 租户**删除**在同一事务内先撤 PAT 再删租户；**编辑租户/改套餐能力位**与角色菜单收敛同事务，perm cache 只在提交后失效 | `test_set_package_features_converges_every_tenant_of_the_package` + 既有 converge 测试 |
| N-103-3 | webhook 日志清理的两条 DELETE（到期 + 清空）收进**一个**事务，且两条共用同一租户谓词 | `test_web_hook_log_clean_is_tenant_scoped_and_reports_both_counts` |
| N-103-4 | 接口失败/用户取消**不再卸载整页**：请求层统一打标 → ErrorBoundary 分类 → 全局 `unhandledrejection` 同步分类；真错误照旧卸载并上报 | 单测 14 例 + deep M95（11 条）+ 两组盘上变异 |
| N-103-5 | 流程页取数竞态（四路列表 + 计数）用序号守卫收敛；提交/加签/详情/撤回的拒绝不再逸出，撤回补确认框 | main 子集 F69 等 74/74 + vitest |
| N-103-6 | 三处裸 `permissions.includes()` 改 `checkPermi`（在线用户/登录日志/快捷入口），不再把超管判成无权限 | 静态守卫既有采集面 + main 子集 F1/F22/F136-140 |
| N-103-7 | **oper-log-audit 缺窗口相交闸**：部分轮窗口下会把 82 条负路径登记报成"未命中须撤销"，而 `--retire-stale` 只在 code=2 拒写 ⇒ 照提示做会一次删光真在用的登记。现与 backend-log-audit 共用 `dataset-window.mjs` 实现 | 真实运行 EXIT=2（不可逆动作被挡住）+ selftest 41→46 + 盘上变异两消费方各自转红 |
| N-103-8 | 手工退役 1 条日落豁免（`uk_flow_task_biz` 在 b103 日志 0 次）；backend-log 允许表 26→25 | `grep -c uk_flow_task_biz b103_r1.log` = 0 |
| N-103-9 | deep 新增 M95（接口失败/取消对话框不得卸载整页），注册表 93/94→**95**；全量口径仍记 b100 的 93 模块，**不得把 93 的结论套到 95 上** | `_logs/b103_deep_93_95b.log` = 19✅/0 |
| N-103-10 | 数据面两把日志判据本轮 **UNRUN（EXIT=2）**：部分轮窗口（22:20–22:45Z）与最近一次全量轮自证窗口（10-27 12:28–13:21Z）不相交，口径闸按前言 ㊱ 判"本轮不作数"——不是缺陷，也不是通过 | `_logs/b103_{backendlog_gate,operlog_gate2}.log` |

## 1. 立项取证与落法

### 1.1 后端：租户三条写链的"半应用状态"（N-103-1/2）

立项形态：**状态改了、凭据/授权没跟上**，而且两半各自都"成功"。

- `change_status` 原先只写 `sys_tenant.status`，随后**另起**一轮 `sync_runtime_keys` / `revoke_tenant_sessions`。
  租户被停用时，它名下的 PAT 仍然有效——停用语义对"用令牌调 API"这条通道不成立。
  失败点还在于：租户行已改成停用、PAT 撤权若失败，调用方看到 500，却处于"停用了但令牌还能用"的半应用态。
- `edit` 与 `set_package_features` 修改套餐后调用 `converge_tenant_role_menus`（收回越出套餐的菜单授权），
  但收敛当时走 `&DatabaseConnection` 独立执行：套餐已改、收敛失败 ⇒ 越权菜单留在角色上（"能力位天花板"只在新请求时被校验，
  存量 `sys_role_menu` 行仍然存在，任何绕过服务层校验的路径都还能命中）。
- `set_package_features` 更严重：更新套餐行与"逐个租户收敛"是两条链，中途失败会让**一部分租户收敛、一部分没有**，
  且没有可重放的标记。

落法（`src/service/sys_tenant_service.rs`）：

1. 新增 `pub(crate) async fn revoke_tenant_pats_conn(conn: &impl ConnectionTrait, tenant_id: i64) -> Result<u64, DbErr>`，
   作为**唯一**的 PAT 撤权实现（`update_many` 置 `status='1'`，只命中 `status='0'` 的行，返回真实影响行数）。
2. `change_status`：租户更新 + `revoke_tenant_pats_conn(txn, tid)` 同一个 `db.transaction`；提交后再做
   `sync_runtime_keys` 与 `revoke_tenant_sessions`（后两者是**缓存/会话**的失效面，必须在提交后做，不能在事务里做）。
3. `remove`：在既有的删除事务里、删租户行**之前**调用同一函数。
4. `converge_tenant_role_menus_conn` 的形参由 `&DatabaseConnection` 改为 `&impl ConnectionTrait`（两个调用点都在写事务内），
   删掉不再被使用的 `converge_tenant_role_menus` 方法；`edit` 的事务返回值改为收敛行数，提交后
   `if removed_menus > 0 { self.invalidate_all_perm_cache().await; }`。
5. `set_package_features` 合并为**一个事务**：更新套餐 → 重新读回套餐 → 查该套餐下全部租户 → 逐个收敛；
   提交后统一失效 perm cache。返回 `(Model, u64)` 便于调用方观测真实影响面。

形状锁 `tenant_write_paths_keep_credential_and_grant_changes_inside_the_transaction`：用 `include_str!` 读本文件，
按 `body(name)` 截取各写路径函数体（边界取下一个 `\n    ///` / `\n    pub ` / `\n    pub(crate) ` / `\n    async fn ` / `\n    fn `），
断言 `revoke_tenant_pats_conn(txn` 与 `converge_tenant_role_menus_conn(txn` 在体内、`self.db()` 形态**不在**体内，
并保留 `revoke_tenant_sessions` 作正控（证明"提交后失效"这条腿还在）。锁的取向是"未来谁把写操作挪出事务，就红"。

集成用例（`src/integration_tests/capability_features.rs`）：

- `test_change_status_revokes_pats_with_the_status_change`：租户 9051 + raw SQL 播种一枚有效 PAT；
  停用 ⇒ 租户 `status='1'` 且 PAT `status='1'`；重新启用 ⇒ 租户 `status='0'` 而 PAT **保持** `'1'`（不复活）。
- `test_set_package_features_converges_every_tenant_of_the_package`：套餐 9251 + 两个租户 9052/9053 + 各自角色 9262/9263，
  把套餐能力位改成空集后，两个租户的域菜单授权都被收回（覆盖"一次事务收敛全租户"这一支）。
- 既有 ④ 组改为驱动 `set_package_features`（原 `converge_*` 方法删除后的唯一入口）。

### 1.2 后端：webhook 日志清理的两条 DELETE（N-103-3）

`clean_logs` 原先依次调用 `delete_older_than` 与 `delete_all`：到期清理成功、清空失败时，调用方拿到 500，
但到期行已经删了；两条语句还各自拼租户谓词（两份实现必漂的风险）。落法（`src/repository/sys_web_hook_log.rs`）：

- `delete_all_conn(txn, scope)` / `delete_older_than_conn(txn, cutoff, scope)` 两个自由函数（不捕获 `&self`，
  满足 `transaction` 回调 `'static` 的约束）；
- `clean_retention_and_all(cutoff, scope)` 在一个事务里先后执行，返回 `(expired, all)` 两个真实计数；
- `ServiceError` 映射保留（`TransactionError::{Transaction, Connection}` 两支都展开成 `DbErr`）。

集成用例 `test_web_hook_log_clean_is_tenant_scoped_and_reports_both_counts`：夹具用 raw SQL 播种
（实体的 `before_save` 会覆盖 `create_time`，用 ActiveModel 播不出"到期"行），断言 `(expired, all) = (1, ≥1)`、
本租户行全清、他租户行存活。

### 1.3 前端：接口拒绝与"取消"不再拆页面（N-103-4）

立项形态（根因级）：拦截器**已经**弹了错误提示，但同一个拒绝继续向上冒泡。Vue 3 会把
async 事件处理器里的拒绝交给 `app.config.errorHandler` 与 `ErrorBoundary`，后者的默认反应是
**卸载整页**——用户看到"这次操作没成功"之后，页面与已填表单一起消失。取消确认框（`ElMessageBox` 的
`cancel` / `close`）同样会走到这里，而它是正常分支。

落法（一条根，不是逐页补 `catch`）：

1. `src/utils/requestError.ts`（新）：`REQUEST_ERROR_FLAG` 非枚举属性 + `markRequestLayerError` /
   `isRequestLayerError` / `isDialogCancel`（Set：`cancel`、`close`）。
2. `src/utils/request.ts`：在响应拦截器**末尾**再挂一层 `interceptors.response.use(undefined, onRejected)`，
   对**所有**经 service 的拒绝打标后原样 reject。放在末尾是刻意的——它观察到的是前一个拦截器
   **处理之后**的错误形状（包括 401 重写成的 Error、`httpStatus` 标记），不去改第一个拦截器的语义。
3. `src/components/ErrorBoundary/index.vue`：`onErrorCaptured` 对请求层错误与对话框取消**先返回 `false`**
   （页面保留、不上报；DEV 下 `console.warn`），真错误照旧 `hasError=true` + 上报。
4. `src/main.ts`：`unhandledrejection` 同一分类——取消直接 `preventDefault()`；请求层错误按
   `level: 'warning'` 上报（`type: 'Unhandled Rejection (api)'`），不冒充页面崩溃。

判据（两条腿各自独立，盘上变异证明互不顶班）：

- `src/utils/requestError.test.ts`（5 例，真实 service + 桩适配器）：HTTP 400 / `body.code=500` / 401 /
  网络故障四类拒绝都必须带标记，普通 `Error` 必须不带。
- `src/components/ErrorBoundary/errorBoundary.test.ts`（9 例）：手动标记、cancel/close、真错误卸载并上报、
  非取消字符串不误伤，以及**真实请求链**（子组件 `onClick` 返回 `service.get('/__probe_boundary__')`，
  适配器回 `{code:500}`；轮询到 `calls===1` 再等 60ms）断言边界不出现、上报未被调用。
- 变异 A（删掉 `markRequestLayerError(error)` 一行）⇒ `requestError.test.ts` **4 条正例红**、普通 Error 反证仍绿；
- 变异 B（`if (false && isRequestLayerError(err))`）⇒ `errorBoundary.test.ts` **恰 2 条请求层用例红**、
  cancel 组 7 条仍绿。两次还原后 `diff -q` 逐字节一致、两文件合计 14 例全绿。

端到端：新 deep 模块 **M95**（`tests/e2e/modules/errorBoundarySurvival.mjs`，browser-first），
11 条判据覆盖：挂载、取消后页面仍在且无 Toast、失败注入后请求数 ≥1 + Toast ≥1 + `.error-boundary` 计数 0、
失败之后仍可交互。注册进 `deep-e2e.mjs` 与 `runner.mjs` 的 `BROWSER_FIRST_MODULES`。

### 1.4 前端：流程页取数竞态与静默失败（N-103-5/6）

- `views/system/flow/index.vue`：四路列表（待办/我的/已办/全部）各带 `seq` 序号，响应回来时
  `seq !== listSeq[key]` 直接丢弃（旧响应不得覆盖新筛选）；`pendingLoads` 计数驱动 `loading`，
  并发加载时不会提前关掉骨架。`handleSubmit` / `searchUsers` / `openDetail` / `loadPendingCount` 的拒绝
  不再逸出（接口提示由拦截器统一负责），DEV 下留日志；撤回补确认框（i18n `flow.confirmWithdraw`，中英各一条）。
- 权限判定统一：`views/monitor/online/index.vue`、`views/monitor/logininfor/index.vue`、
  `views/dashboard/QuickEntryPanel.vue` 的裸 `permissions.includes(...)` 改 `checkPermi([...])`
  （超管 `*:*:*` 才不会被误判成无权限；AGENTS 全局铁律 2）。logininfor 顺带删掉未使用的 `userStore`。

### 1.5 判据自身：oper-log-audit 的窗口相交闸（N-103-7）

立案是**实测**，不是推演：b103 收口跑数据面时，`oper-log-audit --gate` 在窗口 `22:20–22:45Z`
（本轮只跑 main 子集 + M93/M95，没有全量浏览器轮次）上报

```
窗口内操作 22 条 / 失败未登记 0 条 / 允许表未命中 82 条   ⇒ EXIT=1
```

而同一个窗口在 `backend-log-audit` 里因为 b88 ㊱ 的口径闸判的是 **EXIT=2（本轮不作数）**。
两者对"没出现"的解释完全不同，且**后果不对称**：`--retire-stale` 只在 code=2 时拒绝写文件，
code=1 时会照常把 82 条"未命中"删掉——那 82 条正是 deep/main 的负路径 witness，删掉之后下一轮
浏览器套件当场判成"未登记 82 条"，且撤销不可逆。

落法（共享实现，禁止两份必漂）：

1. `tests/e2e/dataset-window.mjs` 追加 `windowToEpoch` / `windowsOverlap` / `fmtWindow` /
   `overlapGapDetail` / `readFullRunWindow` 五个导出（原先是 `backend-log-audit.mjs` 的局部实现）；
   模块头那句"共享的只能是纯函数"改成准确口径：**约束是 import 时无副作用，不是禁 IO**。
2. `backend-log-audit.mjs`：删掉本地五份实现，改为 import；`windowFromDataset()` → `readFullRunWindow(HERE)`。
3. `oper-log-audit.mjs`：`gateState` 增加 `win`/`dsWin`，**口径闸排在"零操作"与逐条清单之前**
   （AGENTS ⑨；未对齐时 82 条"未命中"会先被打印出来，等于把人支使去撤销）；`main()` 构造
   `winMs`（`until` 缺省时记 `null` = 到末尾）与 `dsWin`；`--retire-stale` 的 code=2 拒写分支因为
   判定提前而结构上不可达，删掉并写明理由；照常打印"全量轮自证窗口"作凭证。
4. 自检从 41 → **46 条双向**：不相交 ⇒ 2 且点名"不相交" / 不相交且零操作 ⇒ 报"窗口选错"而不是
   "没跑/读错库" / **正控**"窗口盖住那轮时同样的未命中必须照常判 1" / 缺数据集不触发 / NaN 不触发。
5. 盘上变异：把共享的 `windowsOverlap` 改成 `if (true) return true` ⇒ backend 自检**恰红 1 条**
   （它原有的"窗口整段早于那套件"用例）、oper 自检**恰红 2 条**（新增用例），两侧正控与反脆弱保持绿；
   还原后 `diff -q` 逐字节一致，两侧 94 / 46 全绿。两个消费方同时转红，证明 import 的确实是同一份实现。

真实运行（不是自检）：窗口 `22:20–22:45Z` ⇒ `EXIT=2`，只打一句"不相交"，**
允许表未改动**（`_logs/b103_operlog_gate2.log`）；backend-log 同窗口 `EXIT=2`
（窗口内 271 条 / WARN 10 已登记 / 未登记 0 / 非 tracing 0 / 停顿 0，`_logs/b103_backendlog_gate.log`）。

## 2. 证据（本轮实测）

### 2.1 静态与单测

| 项目 | 结果 | 日志 |
|---|---|---|
| `cargo test -j 4 --lib` | **1799 passed / 0 failed / 1 ignored**，126.37s；`--list` 1800；`integration_tests::` 唯一名 **357**（356 执行 + 1 ignored）；相对 b102 **+4 / 消失 0** | `_logs/b103_libtest.log` |
| `cargo test -p governance` / `-p migration` | 24 / 12，EXIT=0 | `_logs/b103_gov.log` / `_logs/b103_mig.log` |
| `cargo fmt --all -- --check` | EXIT=0 | `_logs/b103_fmt.log` |
| `cargo clippy -j 4 --all-targets -- -D warnings` | EXIT=0 | `_logs/b103_clippy.log` |
| `cargo doc`（RUSTDOCFLAGS） | 0 警告 | `_logs/b103_docgate.log` |
| `vitest run`（最终字节） | **140 文件 / 1546 例**，22.67s，EXIT=0；相对 b102 **+2 文件 / +14 例** | `_logs/b103_vitest2.log` |
| `vue-tsc --noEmit` | EXIT=0 | `_logs/b103_tsc.log` |
| `eslint`（19 个改动/新增文件，含 `--fix` 复跑） | EXIT=0 | `_logs/b103_eslint*.log` |
| 前端变异 A/B | A：4 红（请求标记正例）；B：2 红（请求层用例）、cancel 组 7 绿；还原逐字节一致、14 例全绿 | `_logs/b103_mut_{marker,boundary,restore_check}.log` |
| `docnum --gate` | JSON 12 项 + 派生 1 组（覆盖 2 个文档行）一致 | `_logs/b103_docnum.log` |

### 2.2 浏览器面（**最终包 + 最终后端**，含钩子后重建）

`stepby-vue` 的 pre-commit 钩子（`eslint --fix` + `prettier --write`）在收口前手跑过一遍；
按 ㊲ 的顺序重建嵌入产物（`build:embedded` → `sync:embedded`）后，**在最终产物上重跑**三条浏览器判据：

| 判据 | 钩子前（`index-Cw4qLraV.js`） | **钩子后重建（权威，`index-DGyAEIPz.js` / 5,830,150 字节）** | 日志 |
|---|---|---|---|
| main 子集 `--feature=1,22,69,136,137,138,139,140` | 74/74、❌0 | **74/74、❌0**，clickfail 0 / pageErrors 0 / 残留自清理 258 行 | `_logs/b103_main_subset2.log` |
| deep `--feature=93,95` | 19/0（M93 8 + M95 11） | **19/0**，20.8s | `_logs/b103_deep_93_95b.log` |
| a11y 全站 | 560/0 | **560/0**（56 路由，逐路由求和 == 汇总行） | `_logs/b103_a11y2.log` |
| `build-freshness` | — | ✅ 产物新鲜且服务即产物（入口 `index-DGyAEIPz.js` / 5,830,150 字节） | `_logs/b103_freshness2.log` |

选这三条的依据：本批前端改动落在请求层、ErrorBoundary、流程页与三处权限判定 ⇒ 受影响的是
main 的 F1（在线用户）、F22（登录日志）、F69（流程）、F136-140（页面覆盖），以及 M93（列表失败/空态分形，
与本批"失败态不拆页面"同域）和新 M95。未受影响的 main 功能与 deep 模块本批不跑（增量轮口径），
全量在 b110。

### 2.3 数据面（两把判据都是**诚实的 UNRUN**）

| 判据 | 结果 | 说明 |
|---|---|---|
| backendlog `--gate` | **EXIT=2**（窗口不相交） | 窗口内 **271** 条（INFO 261 / WARN 10）/ 扫描 10 / 已登记 10 / 未登记 0 / 非 tracing 0 / 停顿 0；未登记与未命中两张清单按口径闸跳过 |
| operlog `--gate` | **EXIT=2**（窗口不相交） | 22 条操作 / 失败 1 / 已登记 1 / 未登记 0；`允许表未命中 82` 是"窗口选错"的结构性结果，**未据此退役任何条目** |
| `test-data-audit` | 全部判据 0 | 时序前置：最近 `oper_log` 写入距今 7 分钟 ⇒ 证得了"没人在写库"（`_logs/b103_testdata.log`） |

**为什么这不是"没测"**：这两把判据回答的是"本轮浏览器流量产生的 WARN/失败写操作是否都登记过"，
而本轮根本没有全量浏览器轮次。全量口径的最近证据是 b100（backendlog 4427 条 / 未登记 0；
operlog 1113 条 / 失败 188 / 未登记 0），b103 不重跑全量就不产生新的全量证据——把部分轮窗口
硬凑成"通过"才是假的。允许表本批只手动退役了 1 条日落豁免（`uk_flow_task_biz`，b103 日志 0 次命中；
该条带 `until 2026-10-27 23:59:59`，结构上已不可能再命中），其余 82 条一条未动。

### 2.4 影响面（共享模块的四个消费方）与其余收口门禁

`dataset-window.mjs` 被 `endpoint-coverage` / `request-storm` / `console-allowlist-audit` /
`click-failure-audit` 四个脚本 import；改动后四把自检全部复跑：

| 门禁 | 结果 | 日志 |
|---|---|---|
| `endpoint-coverage --selftest` | **67 条双向**（正控：合成 121 条 / 真仓 197 条写路由） | `_logs/b103_endpcov_synth.log` |
| `request-storm --selftest` | **20 组双向**，口径 `density-per-nav-endpoint-v2` | `_logs/b103_storm_synth.log` |
| `console-allowlist-audit --selftest` | **30 条双向**（真实树 11 条 / 最短理由 57 字符 / 遮蔽 0） | `_logs/b103_consolesynth.log` |
| `click-failure-audit --selftest` | **34 条双向** | `_logs/b103_clicksynth.log` |
| `backend-log-audit --selftest` | **94 条双向** | `_logs/b103_blau_synth2.log` |
| `oper-log-audit --selftest` | **41 → 46 条双向** | `_logs/b103_oplau_synth3.log` |
| `tenant-audit --full --gate` | **PASS**：534 文件 / 候选 8（R6=1、R8=7）/ 基线差集 0 | `_logs/b103_tenant.log` |
| `e2e_assertion_scan --strict --baseline` | 合计 **0** 处（对账基线 0 → 0） | `_logs/b103_assertscan.log` |
| `e2e_flag_discipline` | 94 个 `.mjs` 合规 | `_logs/b103_flagdisc.log` |
| `md_table_guard` | 80 个文件列数一致、无字面竖线 | `_logs/b103_mdtable.log` |
| `doc_heading_guard` | 25 份现行文档、115 个可解析引用、无重号无悬空 | `_logs/b103_heading.log` |
| `py_console_discipline` | 28 个 `.py` 合规 | `_logs/b103_pcdisc.log` |
| `recovery_gap --gate --strict-docs` | 阻断 0；文档级悬挂 36（已定性 36 / 未定性 0） | `_logs/b103_recover.log` |
| `docnum --gate` | 12 项 + 派生 1 组一致 | `_logs/b103_docnum.log` |

`action-inventory` / `consolexempt` / `clickfail` / `endpcov` / `storm` 的**本体**需要全量轮数据集，
本批不跑（仍是 b100/b102 断面），其自检已跑（见上表）。

## 3. 复核但未改动（预存项，读实现后判定）

| 事项 | 读到的语义 | 为什么本批不改 |
|---|---|---|
| 报表订阅"部分成功仍推进 `last_run_time`" | `run_subscription` 只在 `delivery_attempts > 0 && 成功数 == 0` 时**不**推进（b98 已修）；部分成功照常推进 | 这是产品语义：有一个收件人收到了就算本轮已执行，否则会在每个 cron 周期对同一批收件人重复轰炸；"逐收件人重试"由站内信重试链承担（`sys_msg_send_log` status=2） |
| `retry_logs` 批量重发 | 只把 `status='1'`（失败终态）的行交回队列，并把 `retry_count` 归零；成功行不动 | 两个条件缺一都会出事：无 `status='1'` 过滤会给已成功收件人重复发送；不归零会让死信变成死循环（注释与代码一致，本轮逐行复核） |
| SCIM `admin_batch_delete` | 逐个 `admin_delete`，每个组各自在一个事务里软删 + 清成员/绑定 + 撤 scim 来源授权；中途失败即返回错误，已删的组不回滚 | SCIM 批量删除按资源语义处理，单个组的 teardown 已原子；改成跨资源大事务会把 N 个组的锁持有时间线性放大，且部分失败信息反而丢失。若产品要求"全有或全无"，需先定 API 契约（登记为观察项，不在本批） |

## 4. 未决事项

| 编号 | 事项 | 处置 |
|---|---|---|
| N-103-A | 两把日志判据本轮 UNRUN ⇒ 本批没有新的全量数据面证据 | b110 全量轮重跑并按数据集自证窗口判 |
| N-103-B | deep 注册表已到 **95 个模块**（M94/M95），而现行全量基线仍是 b100 的 **93 模块 / 1366✅ / 32 SKIP** | b110 全量重生成；在此之前任何引用都必须带"93 是 b100 口径" |
| N-103-C | SCIM 批量删除是否要跨资源原子 | 需产品定契约；当前按资源语义保留 |
| N-103-D | `main`/`clickfail`/`consolexempt`/`endpcov`/`storm`/`action-inventory` 的本体本轮未跑 | b110 全量轮；本批只跑自检证明共享模块没有把它们的输入弄坏 |

## 5. 提交面闭环（树哈希 + 悬挂处置）

| 仓 | 提交 | 提交前 `git write-tree` = 提交后 `HEAD^{tree}` | 文件数 |
|---|---|---|---|
| stepby-axum | `e5c00e4` | `b232e9adf750f3e0eeb2d952d0df6ae39c174fd2`（逐字符相同） | 5（+483 / −115） |
| stepby-vue | `ba763c3` | `989c4aeedfc6e7d715df4820cb784f7b507e8928`（逐字符相同） | 19（+938 / −155，含 4 个新文件） |
| 根仓 | `27d7d34` | `310ff4b20111ad3e656f335686883b6030488c6c`（逐字符相同） | 6（含两个 gitlink） |

**lint-staged 一字未改**：`stepby-vue` 的 pre-commit 钩子（`eslint --fix` + `prettier --write`）
在提交时跑了 18 个代码文件 + 1 个 JSON，而提交前 `git write-tree` 与提交后 `HEAD^{tree}`
逐字符相同 ⇒ 本批"权威轮测的那棵树"就是"提交进去的那棵树"（b88 ㊲）。为做到这一点，
收尾前已手跑同一组钩子命令、按 ㊲ 的顺序重建嵌入产物（`build:embedded` → `sync:embedded`），
三条浏览器判据**在重建后的包上重跑**（`_logs/b103_{main_subset2,deep_93_95b,a11y2}.log`，
入口 `index-DGyAEIPz.js` / 5,830,150 字节；`build-freshness` 报"产物新鲜且服务即产物"）。

**mtime 陷阱（㉖）的第二次实操**：前端两条腿的盘上变异（请求层标记 / ErrorBoundary 分类）
还原时用 `cp` 只还原内容、mtime 被推到重建之后 ⇒ `build-freshness` 会报假"产物陈旧"。
按配方把两文件 `touch -d` 回变异前实测值（`06:11:42`，早于产物 `06:48:31`）后复跑
`build-freshness` = ✅；**不得靠重建产物消化**（那会让"测过的包"与"提交的码"再次错位，
且代价是多一轮全量）。Rust 侧方向相反：变异还原后按配方 `touch` 到当下（b88 ㉟ 那次
"复用变异体旧二进制"的假红就是反例）。

钩子留下 1 枚 `git stash create` 备份 `dd9f32c`：其 `^{tree}` 与 `ba763c3` 的 `HEAD^{tree}`
逐字符相同（`989c4aee…`）且 `git diff --name-only dd9f32c HEAD` 为 **0 文件**
⇒ 结构上未携带任何未提交内容（比 b86 §12 的四层行级回查便宜得多，因为比的是树不是行，
两条纪律在同一个事故面上咬合——㉟ 与 ㊲）。处置：`git commit-tree` 以旧归档 tip `b44777d`
与本枚为父生成 `b8b8836`（tree = `HEAD^{tree}`），`refs/archive/lint-staged-backups` 前移，
基线 `archived` 36 → **37 枚**（逐枚 `rev-list` 核对）、`dispositions` 写入逐枚证据；
三仓 `dangling_audit.py` 复跑 = **0 枚不可达**、`✅ 无新增不可达提交`。

> 归档顺序的可复跑说明：`--update-baseline` 只把"基线里曾经有过、本轮已不可见且落在归档引用内"
> 的枚并入 `archived`，所以**先归档再登记**会让新枚从两侧都看不见（它既不再悬挂、也不曾进基线）。
> 本批先归档一次、发现 `archived` 仍 36 枚后，改为**手工把该枚写进 `archived.commits` 并保留
> `dispositions` 证据**，再跑 `--update-baseline` 让工具逐枚核验（打印"覆盖 37 枚"）——
> 归档不是绕过证据的通道（`missing_archive_evidence` 仍然要求逐枚证据）。
