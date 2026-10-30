# 批一百三十四（b134）质量台账 — 候选源分页口径、读失败闸与 UNRUN 文案指向

- 批次：b134（增量轮；下一次全量为 b140）
- 日期：2026-10-30
- 范围：前端 `stepby-vue`（10 个视图 + 6 个 i18n 文件 + 2 个公共件 + 4 个新测试文件 + 2 个改测试文件 + `dataset-window.mjs` 与两侧日志判据）；后端 `stepby-axum` 零改动
- 结论：把「服务端把 pageSize 静默钳到 100」这一事实做成了**跨仓单一常量 + 按 `total` 判截断**的契约，10 个候选源全部迁到共用实现；两处上级树读失败仍开表单的缺口按 b133 家族补闸；`UNRUN` 文案从"先跑一轮浏览器套件"改为"跑一轮**全量** deep-e2e"。新增 4 个测试文件 / 24 例并逐条盘上变异证伪；受影响面 vitest 213 文件 / 2042 例、main 11 功能 102/102、deep 7 模块 232✅/0❌、a11y 8 路由 80/0、perf-budget 10/10。

## §0 一句话

**「请求 500 拿 100」不会报错，只会让"我拿全了"这句话变成假的**：本轮取证 `GET /monitor/operlog/list?pageSize=500` ⇒ `HTTP 200 / rows=100 / total=15247`。由此两种形状都是结构性错误——请求超过上限（意图是拉全量，实际永远少拿）、按请求值判截断（请求 500 时 `rows.length >= 500` **永不成立**；请求 100 且总数恰 100 时又**误报**）。修法不是把 100 调大，而是上限做成跨仓单一常量、截断锚在 `total` 上，并让"只拉到一页"在界面上看得见。

## §1 立项与取证（HEAD 实测）

### 1.1 服务端钳制（真机）

- 后端常量：`stepby-axum/src/common/page.rs:39` `pub const MAX_PAGE_SIZE: u64 = 100;`
- 真机取证（admin 登录后）：`GET /prod-api/monitor/operlog/list?pageNum=1&pageSize=500` ⇒ `HTTP 200 / code=200 / rows=100 / total=15247`（`/tmp/b134_clamp.json`）。
- 推论：任何"用大 pageSize 拉全量"的调用点，实际都只拿到前 100 行，且**没有任何信号**。

### 1.2 超过上限的请求（HEAD 行号，逐站点）

| 站点 | HEAD 行 | 请求 | 实际后果 |
|---|---|---|---|
| `views/system/webHook/EventCatalogSection.vue` | `:143` `pageSize: 500` | 事件目录下拉 | 只拿到前 100 个事件；`:148` 的"可能截断"提示只在 `import.meta.env.DEV`（生产不存在） |
| `views/system/scimGroup/index.vue` | `:261` `pageSize: 500` | 角色下拉 | 只拿到前 100 个角色 |
| `views/system/report/sub/index.vue` | `:265` `pageSize: 200` | 报表下拉 | 只拿到前 100 个报表 |
| `views/report/designer/index.vue` | `:311` `pageSize: 200` | 数据集下拉 | 只拿到前 100 个数据集 |
| `views/system/report/SubReportSection.vue` | `:222` `pageSize: 100` | 订阅列表 | 请求值合法，但截断判据见 1.3 |
| `views/system/dict/detail.vue` | `:126` `pageSize: 50` + `pageNum: 1` | 字典数据统计 | 统计卡显示的是**首页行数**，条目超过 50 时静默少算 |
| `views/monitor/alert/index.vue` | `:519/:547` `DROPDOWN_PAGE_SIZE` | 渠道/模板下拉 | 一次性拉一页，见 1.3 |

### 1.3 按请求值判截断（结构性失效）

- `scimGroup/index.vue:263` `r.rows.length >= 500` —— 请求被服务端钳到 100 ⇒ 行数永远 < 500 ⇒ **这条判据永不成立**（截断永不提示）。
- `SubReportSection.vue:227` 与 `alert/index.vue:526/:554` `>= DROPDOWN_PAGE_SIZE` —— 行数恰好等于上限时**误报**（100/100 是完整一页）；总数恰好 100 时同样误报。
- 一般形状：**用请求值当分母**，而服务端可以单方面把它改小（本轮 500 → 100）。

### 1.4 读失败仍开表单（b133 家族在"上级树"上的第二面）

- `dept/index.vue:300` `function loadDeptOptions(excludeId?: number): void`，`:306` `.catch(() => {})`；`:324` / `:333` 的 `handleAdd` / `handleUpdate` **不判结果** ⇒ 上级部门树为空时表单照常打开，`parentId` 只能落默认值（或行内旧值），保存会把部门建到错误层级。
- `menu/index.vue:515` `function getTreeselect()`，`:523` 同款 catch；`:570` / `:586` 的 `handleAdd` / `handleUpdate` 同样不判结果 ⇒ 上级菜单树为空时保存会把菜单挂到根。
- 与 b133 的三处（角色授权树 / 消息偏好 / 个人主页）同族：**读失败被当成"空数据"，随后一次写把空数据提交上去**。

### 1.5 UNRUN 文案指向错误动作（判据自己）

- `dataset-window.mjs` 的 `overlapGapDetail` 只说"先跑一轮浏览器套件"。而增量轮里 main + deep 定点 + a11y **已经跑过**（浏览器确实跑过），真正缺的是**全量** deep 轮 —— 照文案做就是重跑一遍刚跑完的套件，下一轮仍会被判"不相交"。
- 实测对照（**同一窗口、同一分段轮断面**）：
  - 改造前（`/tmp/b134_backendlog2.log`，窗口 `22:38–22:50Z`）：`… 或先跑一轮浏览器套件`
  - 改造后（`/tmp/b134_real_blwa.log`，窗口 `22:40–22:50Z`）：`需要的动作：跑一轮**全量** deep-e2e（分段轮不算），或把窗口给成覆盖最近一次全量轮的范围`
  - 两把都指向 `deep-e2e-reqstats.incremental.json` 自证的同一个分段轮（1 个模块 / `2026-10-29T22:44:49Z → 22:45:05Z`）⇒ 差异只在文案，不在断面。

## §2 实施

### 2.1 公共件 `src/utils/paging.ts`（新建）

```ts
export const SERVER_MAX_PAGE_SIZE = 100     // 必须等于后端 common/page.rs::MAX_PAGE_SIZE
export const FETCH_ALL_MAX_ROWS = 1000      // 全量拉取的硬上限（防无界循环）
export async function fetchAllPages<T>(fetchPage, options = {}): Promise<AllRowsResult<T>>
```

- `pageSize` 先 `Math.min(Math.max(1, x), SERVER_MAX_PAGE_SIZE)` —— **超过上限的意图在这里就被折成合法值**，而不是交给服务端静默钳制。
- `total` 取服务端声明值（非数字 / 负数回退为已取行数），循环终止三条件：取够 `total`、达到 `maxRows`、**空页止损**（防止服务端 `total` 与实际行数不一致时死循环）。
- 返回值 `truncated = total > rows.length` —— 截断只由 `total` 与已取行数决定，**与请求值无关**。

### 2.2 公共件 `src/composables/useRemoteOptions.ts`（新建）

远程搜索型下拉的四条义务一次收齐：

1. 单次只拉一页且不超过服务端上限（`pageSize` 在组合子内做同一道钳制）；
2. 截断按 `total` 判（`truncated.value = total.value > rows.length`）；
3. 失败清空候选并置 `loadError`（"没有可选项"与"取不到"不得同形），`retry()` 复用最后关键字；
4. `createLatestGuard` 后发先回：数据落地、错误落地、`finally` 关 loading **三处都判票**；`reset()` 调 `guard.invalidate()` 让在飞响应立刻失去写权。

### 2.3 十个站点迁移

| 站点 | 改造后 | 可见出口 |
|---|---|---|
| `views/system/flow/index.vue` | 加签/转办用户搜索 → `useRemoteOptions<SysUser>` | `data-test="flow-user-search-error"` / `"flow-user-truncated"`；`openAct` 调 `resetUserSearch()` |
| `views/system/report/sub/index.vue` | 报表下拉 → `useRemoteOptions<SysReport>` + `filterable remote` | `report-options-error` / `report-options-truncated`；`ensureReportOption()` 让"编辑不在首页的报表"仍能回显 |
| `views/monitor/alert/index.vue` | 渠道/模板两处手写下拉 → `useRemoteOptions<SysMsgChannel>` / `<SysMsgTemplate>` | `channel-truncated` / `template-truncated`（文案 `common.optionsTruncated` 带 `count/total`） |
| `views/system/scimGroup/index.vue` | 角色下拉 → `fetchAllPages` | `scim-role-truncated` |
| `views/report/designer/index.vue` | 数据集下拉 → `fetchAllPages` | `datasets-truncated` |
| `views/system/webHook/EventCatalogSection.vue` | 事件目录 → `fetchAllPages`，`expose({ optionsTotal, optionsTruncated })` | 父组件 `views/system/webHook/index.vue` 显示 `event-catalog-truncated` |
| `views/system/report/SubReportSection.vue` | 订阅列表 → `fetchAllPages` | `sub-list-load-error`（可重试） / `sub-list-truncated` |
| `views/system/dict/detail.vue` | 统计 → `fetchAllPages` + `statsTotal` | `dict-detail-stats-truncated`（带已取行数 / 总数） |
| `views/system/dept/index.vue` | `loadDeptOptions(): Promise<boolean>`，失败置 `[]` + `return false` | `handleAdd` / `handleUpdate` 均 `if (!(await loadDeptOptions(...)))` ⇒ `msgError` + return |
| `views/system/menu/index.vue` | `getTreeselect(): Promise<boolean>`，同款 | `handleAdd` / `handleUpdate` 均 `if (!(await getTreeselect()))` ⇒ `msgError` + return |

i18n（zh/en 对等）：新增 `common.optionsTruncated`、`dict.detail.loadFailed` / `statsTruncated`、`dept.tip.parentTreeLoadFailed`、`menuModule.tip.parentTreeLoadFailed`、`report.sub.reportOptionsFailed` / `listLoadFailed`、`flow.userOptionsFailed`；删除 `alert.form.optionsTruncated`（已被 `common.optionsTruncated` 取代，全仓零引用后删除）。

### 2.4 字典数据抽屉：统计必须基于全量、失败不得冒充空

- `dataList` / `statsTotal` / `statsTruncated` / `loadFailed` 四态；`loadGuard = createLatestGuard()` 三处判票（`.then/.catch/.finally`）。
- `.then`：`statsTotal.value = res.total`（**服务端声明值**，不是 `res.rows.length`），`statsTruncated.value = res.truncated`。
- `.catch`：清空数据 **且** `loadFailed.value = true` —— 模板在 `v-else-if="loadFailed"` 分支给出告警 + 重试，不再落到"暂无字典数据"。
- `watch` 加 `{ immediate: true }`，抽屉首次打开即取数。

### 2.5 `UNRUN` 文案：单一入口 + 两侧脚本接线

- `tests/e2e/dataset-window.mjs` 新增：
  - `partialRunDetail(win, partial)`：点名"窗口内只有**分段轮**流量（来源：N 个模块 / 起止）"并写出动作"跑一轮**全量** deep-e2e（分段轮不算）"。
  - `windowGapDetail(win, dsWin, partialWin = null)`：**两条不相交文案的唯一派发点**（分段轮命中 ⇒ 新文案，否则退回 `overlapGapDetail`）。
  - `readPartialRunWindow(dir)`：读 `screenshots/deep-e2e-reqstats.incremental.json`；`full === true`、窗口不可解析、字段缺失一律返回 `null`（不得把"全量轮"误当分段轮）。
- `backend-log-audit.mjs` / `oper-log-audit.mjs` 的 `gateState` 都改走 `windowGapDetail`；两处 `main()` 各自在判定前读 `partialWin` 并传入。这样"未登记清单"与"未命中清单"在 UNRUN 时依旧整段跳过（顺序不变，口径闸仍在内容闸之前）。

### 2.6 判据（4 个新文件 / 24 例 + 2 个改文件）

| 文件 | 例数 | 判据 |
|---|---|---|
| `utils/pageSizeLimit.guard.test.ts`（新） | 7 | L1 `pageSize > 100` 必抓（含赋值形态、注释反例不误报）；L2 `length >= 50+`/`>= *PAGE_SIZE` 常量形态必抓、`length < total` 与密码长度阈值不误报；L3 `*Truncated.value =` 右侧必须含 `total` / `.truncated` / `false`；**跨仓对账**（去 Rust 读 `MAX_PAGE_SIZE`，读不到直接失败）；**接线反查**（10 站点 × needle，计数形态 `atLeast`，含合成反证）；**差异法活性**（每份被扫文件末尾插三条合成违规必须全被抓） |
| `utils/paging.test.ts`（新） | 7 | 按 `total` 拉全量；`total` 远超 `maxRows` ⇒ 只取到上限并标 `truncated`；请求值超上限 ⇒ 实际按 100 请求；空页止损；`total` 非法回退；`maxRows` 下限夹取 |
| `composables/useRemoteOptions.test.ts`（新） | 7 | 成功（关键字 trim 透传 / 未截断）；`total > 行数` ⇒ `truncated`；**100/100 ⇒ 未截断**（按请求值判会误报）；失败 ⇒ 清空 + `loadError` + loading 复位；`retry` 复用最后关键字；后发先回；`reset` 让在飞响应失去写权 |
| `views/system/dict/dictDetailStats.test.ts`（新） | 3 | 统计按全量 + 服务端 `total`；超 `1000` 硬上限 ⇒ 截断提示可见且总数仍为 `total`；读失败 ⇒ 告警可见（不显示"暂无数据"）且重试恢复 |
| `views/monitor/alert/alertOptions.test.ts`（改） | 5 | 两路远程搜索接 `useRemoteOptions`（trim 后下发 / `pageSize=100`）；截断按 `total` 判（**total 恰等于行数不提示**）；后发先回；失败 ⇒ 两路都可重试 |
| `utils/loadBeforeWrite.guard.test.ts`（改） | 9 | 新增第二安全形状：catch 体必须 `return false`，且**每个** `await fn(` 调用点都必须被 `if (!(await fn(` 闸住（`enclosingFunctionName` + `failureIsGatedByCallers`）；坏样本 +2（无调用点闸门 / catch 声称成功）、合规反例 +2（两条调用点都闸住） |

## §3 变异证伪（盘上，7 条，逐条还原并 md5 + mtime 双校验）

脚本 `_scratch/b134_mutate.py`（每条：精确单点替换 → 跑判据 → `copy2` 还原 → `diff` 字节 + md5 + mtime 三重校验）。七条全部 **rc=1**、七条全部 `RESTORE same=True md5_ok=True mtime_ok=True`。

| 变异 | 刀口 | 实测转红（原文用例名） |
|---|---|---|
| **A1** | `useRemoteOptions.ts` 截断改回按请求值判 `rows.length >= pageSize` | 3 条：`useRemoteOptions > total 恰等于行数（100/100）⇒ 未截断（按请求值判会误报）`；`pageSizeLimit > 真实树：…不以请求值判截断…`；`alertOptions > 截断按服务端 total 判定…total 恰好等于行数不提示` |
| **A2** | `paging.ts` 常量漂移 `100 → 500` | 5 条：`L1 合成`（`expected +0 to be 1`）；`跨仓对账`（`expected 500 to be 100`）；`差异法活性`（`expected +0 to be 450`）；`paging > total 远超 maxRows ⇒ 只取到上限并标 truncated`；`paging > 请求值超过服务端上限 ⇒ 实际按 100 请求` |
| **B1** | `dept/index.vue` 删掉 `handleAdd` 的读成功闸（只删一处） | 1 条：`pageSizeLimit > 接线反查` ⇒ 2 条缺口（`if (!(await loadDeptOptions` 要求 ≥2 处、实际 1 处） |
| **B2** | `menu/index.vue` 的 catch 由 `return false` 改 `return true`（读失败声称成功） | 1 条：`loadBeforeWrite > R1 真实树：catch 清空授权族数据必须同时标记未就绪` |
| **C1** | `useRemoteOptions.ts` 删掉数据落地处的 `if (!guard.isCurrent(ticket)) return` | 2 条：`后发先回 ⇒ 旧关键字的结果不得覆盖新关键字`（`expected ['old-row'] to deeply equal ['new-row']`）；`reset ⇒ 清空并让在飞响应失去写权` |
| **D1** | `dataset-window.mjs` 摘掉 `windowGapDetail` 的分段轮分支 | 1 条：`SYNTH_FAIL 后端日志判据 1 条 · 不相交且窗口里跑过分段轮 ⇒ 文案点名"分段轮"并要求跑一轮全量 deep-e2e`，且实测文案退回 `…或先跑一轮浏览器套件` |
| **E1** | `dict/detail.vue` 的 `statsTotal = res.total` 改成 `res.rows.length` | 1 条：`dictDetailStats > 超过全量硬上限 1000 ⇒ 显示截断提示，总数仍为服务端 total`（`expected '1000' to be '1500'`） |

**首跑没红的那一次（判据自己的洞，已修）**：接线反查最初对 menu/dept 只要求 needle"出现过一次"，于是撤掉 `handleAdd` 那一处闸之后 `handleUpdate` 的另一处仍满足 ⇒ 照常绿。修法是把接线表升级为**计数形态** `{ needle, atLeast }`（menu/dept 各要求 ≥2 处），并补一条合成反证断言"只出现 1 次必须点名『至少 2 处，实际 1』"。B1 就是这条修好之后的复验。教训与 AGENTS ⑬ 同源：**"存在一次"与"每个入口都有"是两个判据，后者才能抓住"漏了一个入口"**。

## §4 验证矩阵（增量轮：本批变化 / 受影响 / 收口静态与数据面）

| 项 | 结果 | 凭证 |
|---|---|---|
| `vitest run`（全量，最终字节 = 格式化之后） | **213 文件 / 2042 例 EXIT=0**（b133 209/2018，**+4 文件 / +24 例** = 新增 4 文件 24 例、改文件净 0） | `/tmp/b134_vitest_final.log` |
| `vue-tsc --noEmit` | EXIT=0 | `/tmp/b134_vuetsc.log` |
| `eslint` + `prettier --check`（全部 28 个改动/新增文件） | EXIT=0、`All matched files use Prettier code style!` | `/tmp/b134_eslint_check.log` / `/tmp/b134_prettier_check.log` |
| `npm run build:embedded` + `sync:embedded` | EXIT=0，入口 `index-vgNuEZzp.js` / 162,757 字节，镜像 **1023 文件 / `.map`=0** | `/tmp/b134_build.log` / `/tmp/b134_sync3.log` |
| `perf-budget --gate` | **10/10**：首屏 432.8/480KB、CSS 34.9/40、全部 JS 1881.2/1950、单 chunk 258.4/300、CSS 总 111.6/120、单图 126.4/140、字体 0/100、第三方 0、两枚哨兵 0 | `/tmp/b134_perf.log` |
| `build-freshness` | 通过：`产物新鲜且服务即产物（入口 /static/js/index-vgNuEZzp.js / 162757 字节）` | `/tmp/b134_fresh.log` |
| `check:embedded`（收口复跑） | `入口 chunk=static/js/index-vgNuEZzp.js，.map=0，共 1023 个文件` | `/tmp/b134_checkemb_final.log` |
| main 受影响 11 功能（21 核心 CRUD / 23 用户角色菜单 / 58 报表数据集 / 60 报表管理 / 103 WebHook / 107 报表管理 UI / 109 监控 / 110 流程设计器 / 118 scimGroup / 119 / 126 告警规则） | **102/102 通过、❌0、3 SKIP**；段首预检「入口 `/static/js/index-vgNuEZzp.js` / 162757 字节 — 新鲜且与服务一致」；clickfail 0 失败 / 0 未救回 / 0 形状 | `/tmp/b134_main_subset.log` |
| deep 定点 7 模块（M9 / M76 / M77 / M78 / M79 / M87 / M88） | **12 + 11 + 15 + 19 + 17 + 95 + 63 = 232 ✅ / ❌0 / EXIT=0**；失败请求 2 条均为设计内负路径（`POST /system/user` 403 权限拒绝、`POST /tool/http-debug/execute` 400 保留域名） | `/tmp/b134_deep_subset.log` |
| a11y 受影响 8 条路由（`/system/dept` `/system/menu` `/system/dict` `/system/dict-data/index/1` `/system/report/index` `/system/report/sub` `/system/webHook/index` `/system/flow/todo`） | 各 **10/10**，合计 **80 检查 / 0 FAIL / `A11Y_EXIT=0`** | `/tmp/b134_a11y_system_dept.log` 等 8 份 |
| `backendlog --selftest` / `operlog --selftest` | **101 条** / **48 条** 双向 SYNTH_OK（b133 的 94 / 46，**+7 / +2**） | `/tmp/b134_blwa_selftest2.log` / `/tmp/b134_ola_selftest2.log` |
| backendlog / operlog 本体 | **诚实 UNRUN（EXIT=2）**：窗口 `2026-10-29T22:40:00Z → 22:50:00Z` 与最近一次全量轮自证窗口（`14:45:56Z → 15:32:09Z`）不相交、但与分段轮（1 模块 / `22:44:49Z → 22:45:05Z`）相交 ⇒ 文案点名"跑一轮**全量** deep-e2e（分段轮不算）"；backend 窗口内 0 条记录 / WARN 0 / 未登记 0 / 非 tracing 0 / 停顿 0；oper 窗口内 57 条操作 / 失败 5 / 已登记 5 / 未登记 0；两张"未命中"清单（15 / 79 条）按口径闸跳过 | `/tmp/b134_real_blwa.log` / `/tmp/b134_real_ola.log` |
| 静态/文档面门禁 | **11 项 PASS**（`mdtable` / `headingsynth` / `heading` / `docnumsynth` / `docnum` / `recover` / `assertscan` / `flagdisc` / `nclaimsynth` / `nclaim` / `pcdisc`）；台账补写后复跑 9 项仍 PASS | `/tmp/b134_gates_static2.log` / `/tmp/b134_gates_static3.log` |
| `tenant --full --gate` | PASS：全量扫 **538 文件** / 候选 8 条（R6=1、R8=7）/ 基线差集 0（`stepby-axum` 零改动，按影响面复核；结论未变，报告保持原样） | `/tmp/b134_tenant.log` |
| 真机钳制取证 | `pageSize=500` ⇒ `rows=100 / total=15247` | `/tmp/b134_clamp.json` |

## §5 文档与基线

- `AGENTS.md`：新增第 66 条（本族纪律：服务端上限是单方面事实 / 截断锚 `total` / "存在一次"不等于"每个入口都有" / UNRUN 文案必须指向真缺的那一轮）；改写门禁表 `vitest`、`backendlog`、`operlog` 三行的现行数字。
- `TESTING.md`：单测断面刷新为 213 / 2042。
- `docs/optimization/current-baselines.json`：`frontend` 与 `source` 同批刷新（`docnum` 对账通过）。
- `stepby-vue/tests/e2e/RUN-RECIPE.md`：新增 `§3.127`（本批判据配方 + 七条变异 + "接线表要计数不要存在"的教训）。
- `deploy/README.md` 无需改动（无新增配置项、无新增开关）。

## §6 提交面闭环（AGENTS ㊲）

- **提交前 `git write-tree`**（`stepby-vue`）：`889b45a914d05c398813dad11b178ed2d7f3f8e3`；**提交后 `HEAD^{tree}`**：`42d0f252bff50521fd82b6e35f4224bd05d7dbcd` —— **不相等**。
- **差异唯一且只在文档**：`git diff --name-only <TB> <HEAD^{tree}>` = 仅 `tests/e2e/RUN-RECIPE.md`（10 增 / 11 删 = prettier 把 `§3.127` 的变异表列宽对齐、行内注释双空格折成单空格、删末尾空行）。`git diff --stat <TB> <HEAD^{tree}> -- src vite.config.ts vitest.config.ts package.json tsconfig.json tests/e2e/main.mjs tests/e2e/deep-e2e.mjs tests/e2e/backend-log-audit.mjs tests/e2e/oper-log-audit.mjs tests/e2e/dataset-window.mjs` **为空** ⇒ §4 的全部浏览器/单测读数在**提交字节**上成立，无需重建产物（入口仍 `index-vgNuEZzp.js` / 162,757 字节，`check:embedded` 收口复跑同数）。
- **根仓**：提交前 `git write-tree` 与提交后 `HEAD^{tree}` **均为 `ae86a9e9f06d4a68ec638d58b333520829dfa693`**（根仓无任何实际钩子，`.git/hooks` 全是 `.sample`）。
- **lint-staged 备份**：`stepby-vue` 提交 `73a48c1` 留下 `e710a84b7b3ab89194126b1fde13ec4947b4da5d`，其 `^{tree}` = `889b45a9…` —— **正是提交前的被测树**；与 `HEAD^{tree}` 的差异只有上述 `RUN-RECIPE.md` 一个文件 ⇒ 结构上未携带任何未提交内容。已 `git commit-tree HEAD^{tree} -p 7bf0084 -p e710a84` 归档为 `71a1bcc42edd080d3779639a9bf5bde89e698a9d`（`refs/archive/lint-staged-backups` 前移，归档下共 564 个提交），基线 `archived` **68 → 69 枚**、`dispositions` **69 → 70 条**逐枚带证据。
- **悬挂审计**：三仓 **0 枚新增**（根仓 0 / axum 0 / vue 仅剩既有的归档提交 `b4cf85f`），`dangling_audit.py` EXIT=0（`/tmp/b134_dang_final.log`）。
- **三仓落点**：`stepby-vue` = `73a48c1`（树 `42d0f252…`）；根仓 = `69a9fcf`（树 `ae86a9e9…`）；`stepby-axum` 零改动（仍 `6903737`，gitlink 未变，工作树 0 改动）；三仓工作树均干净。

## §7 已知边界与后续

- **N-134-A**：`fetchAllPages` 的硬上限 `FETCH_ALL_MAX_ROWS = 1000` 是前端选择（不是服务端契约）。超过 1000 行的候选源会标 `truncated` 并显示提示，但**不会**阻止用户选择；若将来确有 >1000 的必要（如超大租户的部门树），应改为"服务端搜索 + 分页"而不是继续抬高上限。
- **N-134-B**：`useRemoteOptions` 只做**单页**（100 条）+ 截断提示，不做"自动翻页"——翻页会把"下拉打开一次"变成 N 次请求，且用户看不到进度。搜索是更合理的通道（`filterable remote` 已接）。
- **N-134-C**：`pageSizeLimit.guard` 的 L2 只收 ≥50 的数字阈值与 `*PAGE_SIZE/LIMIT/MAX/SIZE` 常量形态；`rows.length >= someVariable` 结构上判不出（变量可能是 total，也可能是请求值）。这一支由 L3（截断赋值必须锚 `total`）与 L1（请求值不得超上限）两条腿共同覆盖，登记为已知局限。
- **N-134-D**：`webHook/index.vue` 与 `EventCatalogSection.vue` 的截断提示靠父组件读取子组件 `expose` 的两个 ref；若将来子组件改为 `defineModel` 或 store，需同步父组件的读取方式（接线表已把两处 needle 都登记）。
