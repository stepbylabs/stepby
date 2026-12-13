# 质量批次 b481：前端竞态/分页判据的采集面缺口 + 后端裸 `cfg(test)` 剥离收敛

**日期**：2026-12-14
**起点**：b480 已提交（三仓干净）。根仓 `b02c8df` / axum `5eb235b` / vue `37f30ba`。
**立项来源**：b480 台账 §6.1 留的 2 项 + 本轮广域扫描（后端 + 前端 + 门禁三路）。

---

## 1. 立项依据

### 1.1 b480 留的两项

| # | 留项 | 本轮结局 |
|---|---|---|
| 1 | 前端 `useCrudTable` 的 `getList` 清选对**本地切片分页**的语义是否需要区分 | **已闭环**：本地切片分页另有一条判据面，且发现 2 页缺页码收敛（§3.3） |
| 2 | `ensure_platform` 只有 8 处调用，平台门控主要靠 perms 清单 | **证伪不成立**：平台门控是「perms 清单 + 请求层 `platform_only_guard` + handler 内 `tenant_id==0`」三层，8 处 `ensure_platform` 是**第三层**（`ai/handler`、`upload_config_handler`），`sys_oper_log_handler` / `sys_config_handler` 另有 5 处同型；判据 `platform_only_guard` 反向锁已钉"挂守卫的路由 perms 必须平台专属" |

### 1.2 本轮广域扫描的取证

三路并行扫描（后端可靠性 / 前端体验 / 门禁脚本）+ 逐条回码核实。**代理报告的候选一律回码验证**，本轮证伪 4 条：

| 候选 | 核实结果 |
|---|---|
| `export_gate` / `platform_guard` 未调 `normalize_api_prefix`（闸装错层） | **证伪**：b478 已修 `request_timeout_guard`；`export_gate` 用 `ends_with("/export")`（前缀不影响后缀判定）、`platform_guard` 挂在 `route_layer`（nest 内层，路径已剥前缀）。回码 `router/mod.rs:259/356` 确认 |
| `EventCatalogSection` 缺删空回退 | **证伪**：该页只有启停、**没有删除操作**，行数不会变短 |
| `authRole` 缺 `clampPageToRowCount` 会停在空页 | **部分成立**：当前无删除操作、`roles` 只在重取时整体替换 ⇒ 今天不可复现；但 `.catch` 置空 + 改 `pageSize` 两条路径是结构性缺口 ⇒ 按防御修（§3.3） |
| `recycle` 分页回调绑 `handleQuery` | **成立且更严重**：不只是"绑错"，是**已有判据把缺陷钉成了正确形态**（§3.1） |

---

## 2. 修复总览

| # | 项 | 严重度 | 判据 |
|---|---|---|---|
| F1 | 回收站分页器绑 `handleQuery` ⇒ **翻页失效** | P1 | `recycleSelection.guard.test.ts` ②-a/②-b/②-c/②-d（4 条新判据） |
| F2 | `handleAdd` 未取票 ⇒ 新增弹窗被编辑响应污染 | P1 | `latestRequest.guard.test.ts` ⑪（派生面，2 站点点名） |
| F3 | 本地切片分页缺页码收敛 | P2 | `localSlicePagination.guard.test.ts`（新文件，3 条） |
| F4 | 事件目录裸计数器 + 缺 `invalidate()` | P2 | `latestRequest.guard.test.ts` ③ 形状锁扩 `xxxReqId` 一族 |
| F5 | 流程设计器删除后停在空页 | P2 | `rowShrinkPagination.guard.test.ts`（新文件，4 条） |
| F6 | 竞态守卫采集面 25 页盲区 | — | 同一判据的采集面自检（§3.6） |
| F7 | 后端 9 处裸 `find("#[cfg(test)]")` | P2 | `prod_scan::selftests::bare_cfg_test_stripping_is_not_used_in_judges` |

**变异验证合计 11/11 全红**（F1 5 条 / F2 2 条 / F3 2 条 / F4 1 条 / F5 豁免腐化 1 条 / F7 1 条）。

变异脚本：`stepby-vue/scripts/verify_b481_recycle_mutations.py`（F1 的 5 条；**放在被测对象所在的 vue 仓**——
本轮先放在 `stepby-axum/scripts/` 下，提交前自查发现后迁移，避免重犯「台账引子仓脚本漏前缀」的坑）。
其余各项的变异是单条临时注入 + 还原，命令记在对应小节。

---

## 3. 逐项落地

### 3.1 F1：回收站翻页失效（P1）——已有判据把缺陷钉成了"正确形态"

**取证**：`src/views/system/recycle/index.vue:128` 的 `@pagination="handleQuery"`，
而 `handleQuery` 内有 `queryParams.pageNum = 1`（筛选语义）。

**失败序**：分类有 21 条、pageSize=20 → 点「下一页」→ `v-model:page` 先把 pageNum 写成 2
→ `Pagination` 在 nextTick emit `pagination` → `handleQuery` 改回 1 并重取
⇒ **表格永远停在第 1 页，用户翻不到第 2 页**。

**全仓横向检索**：41 处 `@pagination` 里 40 处绑 `getList`/`load*`，**唯一绑错的一处就是它**。

**关键发现（比缺陷本身更值得记）**：已有判据 `recycleSelection.guard.test.ts:60-64`
明确断言「分页回调**不得**直接绑 `getList`，**必须**走 `handleQuery`」——
b437 立这条判据是为了"翻页后不得留上一页的选择"（不可逆的彻底删除不能带上看不见的行），
但它**钉的是实现方式**，于是把一个功能缺陷钉成了"正确形态"：修缺陷（让翻页能用）必须先改判据，
而判据当时要求代码**保留缺陷形态**才能过。

这与 AGENTS「判据钉字面量会把修复判红」（b478 实证）是同型，只是方向相反：
b478 是"把裸比较换成枚举后判据红"，本轮是"把绑错的回调换掉后判据红"。

**方案对比**：

| 方案 | 问题 |
|---|---|
| A. 分页回调绑 `getList` | ❌ 绕过 b437 的清选择 ⇒ 翻页后还能删到上一页看不见的行 |
| B. 保持绑 `handleQuery` | ❌ 翻页失效（现状） |
| C. 拆出只清选择、不重置页码的专用回调 | ✅ **采用**：两个约束同时成立 |

**落地**：新增 `handlePageChange()`（`clearSelection` + 清 `selectedIds` + `getList`，**不动 pageNum**），
`handleQuery` 保留给搜索/回车。判据改为守**行为不变式**四条：
②-a 分页回调不得是重置页码的函数 / ②-b 必须清选择 / ②-c 不得重置页码 / ②-d 采集面自检。

**变异 5/5 全红**：绑回 `handleQuery` / 绑回 `getList` / 内加 `pageNum=1` / 删清 `selectedIds` / 绑 `handleCategoryChange`。

### 3.2 F2：`handleAdd` 未取票（P1）——"单条修了、批量漏了"第 N 次

**取证**：⑩ 判据的 `INVALIDATE_SITES` 有 10 个站点，其中 4 个「新增」类
（user / menu / rateLimit / dict/data / job / SubReportSection / tenant / role）。
逐个核「invalidate 之后还有没有在飞请求」：

| 站点 | invalidate 后有在飞请求？ | 判定 |
|---|---|---|
| `role/index.vue::handleAdd` | ✅ 有（`await getMenuTreeselect()`） | **b478 已修**（取票 + 判票） |
| `user/index.vue::handleAdd` | ✅ 有（`getUser().then(...)`） | ❌ **本轮修** |
| `menu/index.vue::handleAdd` | ✅ 有（`await getTreeselect()`） | ❌ **本轮修** |
| `rateLimit` / `dict/data` / `job` / `SubReportSection` / `tenant` | ❌ 无（纯同步开框） | 不同：无在飞请求，`invalidate` 已足够 |

**失败序（menu）**：点「新增」→ `await getTreeselect()` 在飞 → 立刻点行内「编辑 B」
（`invalidate` + `begin`，`form`=B、标题=编辑）→ 新增的树返回 → **无任何判票**，
照样 `open = true` + `title = 新增` ⇒ 标题显示「新增」、表单里是 B（含 `menuId`）
⇒ 提交按主键分流到**更新 B**，用户以为在新建。

**为什么做成派生面而不是加站点表**：站点表只能覆盖"已经被人想到"的站点，新写的
`handleAdd` 不会自动进表 ⇒ 同一个缺陷会一次次以"漏一处"的形式重现
（b478 修 role、b481 才发现 user/menu）。判据 ⑪ 按事实派生：
「本文件里 invalidate 了某个守卫、且其后仍有在飞请求」的函数都必须在同一守卫上 `begin` + `isCurrent`。

**判据第一次跑就红，先怀疑判据自己**（本轮实证）：⑪ 第一版采集面前置条件写
「函数体里有 `await`」，自检点名 `user/index.vue::handleAdd` 时当场红——
而那页**已经修了**。回码发现它用的是 `.then()` 链、函数体里**没有 `await` 字面**，
且 `maskVueScript` 把注释置空。修正为「invalidate 调用点**之后**有 `await` 或 `.then(`」：
- 为什么必须"之后"：`flow/designer` 与 `report/dataset` 的 `openEdit` 把 `invalidate` 写在
  **else（新建）分支**，await 在 **if（编辑）分支** ⇒ 按"函数体里有没有 await"判会误报这两页。
- 为什么必须认 `.then(`：`user` 页是 promise 链。

**变异 2/2 全红**（删 user 的 `begin` / 删 menu 的 `begin`，各自命中目标文案）。

### 3.3 F3：本地切片分页的页码收敛（P2）

**取证**：全仓只有 3 个本地切片分页页面（`X.slice((page-1)*size, page*size)` 形态），
其中 `monitor/online` 早已用 `clampPageToRowCount`，另 2 页没有：

- `monitor/cache/CacheKeys.vue`：`handleClearCacheKey` 清除成功后调 `getCacheKeys()`
  （**无参** ⇒ `targetChanged === false` ⇒ 不重置 `keyPage`），而清除让 `cacheKeys` 变短
  ⇒ **末页最后一条清掉后停在空页**（可复现）。
- `system/user/authRole.vue`：今天不可复现（无删除操作），但 `.catch` 置空 + 改 `pageSize`
  两条路径是结构性缺口。

**服务端分页的空页回退看不见这种越界**：行数仍非 0，只是不再填满当前页。

**新判据** `localSlicePagination.guard.test.ts`（3 条）：采集面自检（≥3 页 + 点名 2 修 + 正控 online）/
必须调 `clampPageToRowCount(` **且包在 `watch(` 回调体内**（按括号配对取 watch 整段参数）/ 反向不误报。

**判据自纠错一次**：② 第一版用 `watch\s*\(\s*\[[^\]]*\][^)]*=>` 匹配，三页全红——
`[^)]*` 跨不过空参 `()`，判据自己写错却被当成"三页都没接"。改按括号配对。

**变异 2/2 全红**：去掉 clamp 调用 / clamp 移出 watch（后者证明"只有 import 行满足"这条假绿被挡住）。

### 3.4 F4：事件目录裸计数器（P2）

**取证**：`EventCatalogSection.vue:111` 的 `let eventCatalogReqId = 0` 是**全仓最后一处**裸请求计数器。
形状锁 C 之所以没抓到它：那条锁的采集面是 `let xxxSeq = 0` / `++xxxSeq` / `listRequestId`
三种形状，而它叫 `eventCatalogReqId`——**名字对得上、形态对不上**。

**换 `createLatestGuard()` 补的是第三条义务**：`@open` 每次打开都重拉（换查询身份），
裸计数器没有 `invalidate()` ⇒ 上一次关闭前在飞的响应在对话框重开后仍可落地。

**形状锁扩族**：`AD_HOC_RES` 补 `xxxReqId` / `xxxRequestId` / `xxxReqSeq` 的声明与自增两形态，
并配反向断言（局部变量名 `const reqId = guard.begin()` 不得误报）。

**变异 1/1 红**（换回裸计数器 → 形状锁当场点名 `EventCatalogSection.vue:120/121`）。

### 3.5 F5：流程设计器删空回退（P2）

**取证**：`flow/designer/index.vue::handleRemove` 删除成功后调 `load()`，无 `pageAfterEmptyResult`
⇒ 21 条 / pageSize=20 时翻到第 2 页删掉唯一一条 ⇒ 停在空页（可复现）。

**为什么此前没被 B 规则抓到**：那条规则的采集面要求页面**声明 `getList`**，而本页的取数函数叫 `load`
（`listPageSurface.ts` 的注释已承认这个盲区："竞态判据要定位取数函数体并逐块判票，目前只能按声明名取体"）。

### 3.6 F6：竞态守卫采集面 25 页盲区——先量后写

**实测**：`isHandwrittenListPage` 要求「声明 `getList`」，而 39 个渲染 `<el-table>` 的非组合子页面里
**只有 14 个在面内**，25 个整页在判据视野外，其中 8 个带 `<pagination>`。

**逐页核实（不假设"盲区 = 缺陷"）**：8 页里 3 页本轮已修（F3 的 2 页 + F5）、
1 页早就有（`dataRule`）、4 页**证伪**：

| 页 | 为何不需要 |
|---|---|
| `aiHistory` | 无删除操作 |
| `observability` | `clearSlowSql`/`clearErrorLog` 是**整表清空**，清空后 `total=0` ⇒ `pageAfterEmptyResult` 本身不动，停在空页是正确语义 |
| `flow/index.vue` | 只有 `clearValidate` / `removeEventListener`（本地操作），无删行 |
| `EventCatalogSection` | 只有启停，无删除 |

**结论：8 个盲区页当前无业务缺陷，缺的只是防复发机制。**

**判据形式三选一（先量后写，AGENTS 收尾第五问）**：

| 形式 | 候选面 | 差集 | 结论 |
|---|---|---|---|
| ① 渲染 el-table + pagination + 非组合子 + 出现 `del/remove/clear/…` 调用 | 15 | 2 | 假阳性（`clearValidate` / `removeEventListener` 不是删行） |
| ② ① ∧ 值导入 `@/api/*` ∧ 被 `await` | 9 | 1 | 漏 `recycle`（用 `.then` 不用 `await`） |
| ③ ② ∧ 被调用（`await` 或 promise 链都算） | **10** | **1** | ✅ 采用 |

形式 ① 的教训与 b479「`grep useCrudTable` 数出 5 个 vs 实际 1 个」同源：**模式写宽一格，
结论就从"1 页"变成"2 页"**。差集恰为 1 且那一页已证伪 ⇒ 这条判据**当前恒绿**，
它守的是"下一个新增的删除操作"（防复发）。正因如此，判据必须配 ① 采集面自检
② 豁免腐化检查（未命中的豁免必须报撤销）。

**新判据** `rowShrinkPagination.guard.test.ts`（4 条）：采集面自检（≥8 页 + 4 页点名）/
面内每页必须有回退 / 豁免表不得腐化（登记页必须仍在面内且真的没做回退，理由 ≥20 字且不得"同上"）/
判据形式自检（宽口径会误报的页必须不在面内）。

**变异 2/2 全红**：去掉 `flow/designer` 的回退（命中 ②）/ 给 `observability` 加回退（命中豁免腐化）。

### 3.7 F7：后端 9 处裸 `find("#[cfg(test)]")`（P2）

**取证**：`prod_scan::cut_at_test_attr` 在 b365 已正确处理 item 级 vs mod 级
（item 级剥本体、其后生产码照常保留、500 行失控保险），但一直是**私有**的；
于是全仓另有 **9 处判据各自写了裸 `find`**：

`ai/gate.rs:211`、`common/audit_tables.rs:1018`、`common/datetime.rs:983/1080`、
`handler/health_probes.rs:607/626/784`、`service/sys_tenant_service.rs:3466`、
`service/sys_user_service.rs:4325`。

**逐处核实：今天全部安全**（各自被扫文件里首个 `#[cfg(test)]` 恰好都是 mod 级，
`ai/handler.rs` 与 `sys_notice_read.rs` 甚至 0 处该标记）。但那是**"碰巧没坏"不是"结构上不能坏"**：
只要有人在 `ai/handler.rs` 或 `sys_notice_read.rs` 中间加一个 **item 级** `#[cfg(test)]`
（b362 在 `sys_msg_service.rs:129` 就这么做过一次），那两条判据会**静默切掉其后全部生产码**。
AGENTS 记着这个坑已踩三次（b368/b472 都是它）。

**落地**：`cut_at_test_attr` 提升为 `pub fn`，9 处全部收敛（`Cow` 借用形态适配 `sys_tenant_service` 的 `rest`）。

**判据 `bare_cfg_test_stripping_is_not_used_in_judges` 的自纠错（重要）**：
第一版用 `Scan::default()`（`strip_test_code: true`）⇒ 扫描面在 `#[cfg(test)]` 处截断
⇒ 而那 9 处裸剥离**本身就在测试段里** ⇒ 判据永远扫不到它们。
**变异验证当场证伪**：把 `ai/gate.rs` 回退成裸剥离，判据仍报 `1 passed`。

这是「判据是采集面问题」的教科书案例：不是判据写得不对，是**它扫不到**。
修正为 `strip_test_code: false` + `include_integration_tests: true`，
并加一条采集面自检（带 `#[cfg(test)]` 段的文件 ≥200，否则报"测试段不在面里 ⇒ 判据恒绿"）。
重做变异 → 命中 `src/ai/gate.rs:215`。

---

## 4. 同类横向检索（四维度）

| 维度 | 检索键 | 命中点与逐点判定 |
|---|---|---|
| ① 同判据 | `@pagination="…"` 绑定；`invalidate()` 调用点；`X.slice((page-1)*size…)`；`find("#[cfg(test)]")`；`let xxxReqId = 0` | 41 处 `@pagination`（1 处同缺陷已修，其余 40 处绑 `getList`/`load*` 正确）；34 处 `invalidate()`（8 个站点逐个核在飞请求，2 处同缺陷已修，1 处委托豁免，5 处无在飞请求）；3 处本地切片（2 处已修）；9 处裸剥离（全部收敛）；1 处裸请求计数器（已换原语） |
| ② 同入口 | 分页回调 / 新增按钮 / 删除后重取 / 生产视图剥离 | 分页：recycle 修 + flow/designer 补回退；新增：user/menu 修（role 已由 b478 修）；删除后重取：CacheKeys 修 + 4 处证伪；生产视图：9 处收敛到单一函数 |
| ③ 同渲染分支 | 本地切片分页 vs 服务端分页的页码收敛；promise 链 vs await 的在飞判定 | 两个分支各有一条判据（`localSlicePagination` / `rowShrinkPagination`）；判据 ⑪ 同时认 `await` 与 `.then(`（第一版只认 await，漏了 user 页） |
| ④ 共享工具全部调用方 | `cut_at_test_attr`（提升为 pub 后 9 个新调用方）；`clampPageToRowCount`（3 个调用方）；`createLatestGuard`（新增 1 个调用方） | 全部跑过：后端 `cargo test --lib`（受影响 6 组 111 passed + prod_scan 19 passed）+ clippy 零警告；前端 vitest 全量（见 §6） |

---

## 5. 变化面测试

| 面 | 结果 |
|---|---|
| `cargo test --lib common::prod_scan` | 19 passed（含新判据） |
| `cargo test --lib` 受影响 6 组 | 111 passed |
| **`cargo test -j 4 --workspace --lib`（全量）** | **3189 passed / 0 failed / 1 ignored**（470s，比 b480 基线 +1 = 新增判据） |
| `cargo clippy -j 4 --workspace --all-targets -D warnings` | 零警告 |
| `cargo fmt --all -- --check` | 0 差异 |
| **vitest 全量（`--maxWorkers=4`）** | **388 文件 / 3502 用例全通过**（354s） |
| vitest 变化面（4 个判据文件） | 25 passed |
| `node scripts/check-vuetsc.mjs` | 0 条（基线 0），活性探针 2/2 命中 |
| `node node_modules/eslint/bin/eslint.js .` | 0 error（7 warning，均为既有 e2e 脚本的 `no-console`） |
| 变异验证 | **11/11 全红** |
| `dangling_audit.py` | 无新增不可达提交（32 枚已归档，基线在） |

### 5.1 静态门禁（逐把跑，非退出码）

| 门禁 | 结果 |
|---|---|
| `md_table_guard` | ✅ 491 文件表格列数一致 |
| `doc_heading_guard` | ✅ 无重号、无悬空引用 |
| `doc_dup_guard --gate` | ✅ 红文件 0 |
| `doc_entry_glue_scan --gate` | ✅ 粘连 0 处 |
| `doc_num_guard` | ✅ 手册数字与代码事实一致（21 文件 / 30 点 / 18 入口 / 69 档） |
| `eol_discipline` | ✅ 三仓行尾全部等于 `.gitattributes` 声明 |
| `py_console_discipline` | ✅ 94 个 .py 全部设置 stdio 编码 |
| `recovery_gap --gate --strict-docs` | ✅ 阻断 0 项（文档级悬挂 45 已定性 45，未定性 0） |
| `prettier_ratchet` | ✅ 0 不合规（**本轮新增的 2 个判据文件首跑被抓红，已格式化**） |
| `perm_key_audit` | ✅ 前端 175 键全部能在后端找到有效发放点 |
| `openapi_route_audit` | ✅ 文档声明与运行路由表一致 |
| `ts_export_audit` | ✅ 通过 |
| `dialect_audit --gate` | ✅ 无 FINDING |
| `rust_hygiene_scan` / `iflet_ok_scan` | ✅ 面 601 文件 / Err 静默折叠 0 处 |
| `sensitive_route_audit` | ✅ 敏感写端点全部拥有自有档位 |
| `placeholder_flag_scan --gate` | ✅ 占位能力位 0 处、未命中豁免 0 条 |
| `tz_column_audit` | ✅ 通过 |
| `tenant`（LIVE_DB） | 本轮未改租户谓词，按设计跳过（需真机库） |

### 5.2 悬挂提交（b481 归档 5 枚 + 一次事故与修复）

5 次 vue 提交各留 1 枚 lint-staged stash WIP（已知现象），共 5 枚。
**逐枚内容核**：每枚 WIP 相对其父改了哪些文件、每个文件的 blob 与 HEAD 逐一比对
⇒ **26 个文件全部一致，零内容损失**。归档进 `refs/archive/lint-staged-backups`
并写 dispositions 证据（每条点名具体 sha / tree / 文件数）。

**事故与修复（值得记）**：归档时用了 `git update-ref <ref> <new>`，而 `<new>` 是
`commit-tree HEAD^{tree} -p <wip>`——**只挂了新 WIP 一个父，没挂旧归档 tip**
⇒ 旧的 **296 枚登记提交整条脱链**（对象仍在但不可达）。
`dangling_audit.py --update-baseline` 当场判红「归档引用不再覆盖 archived 段登记的
296 枚提交」——**这条判据救了这批归档**，否则 296 枚会在下次 gc 时被清掉。

修法不能"再覆盖一次"（那会再脱一次），正确形状是**串成链**：每枚挂前一枚之上、
最后一枚成为 tip ⇒ `rev-list` 能到达全部。串回后自证 296/296 + 5/5 全部可达。

**教训**：归档引用是**累积**的，任何 `update-ref` 都必须先确认新 tip 能到达旧 tip
的全部历史（`git rev-list <old-tip>` ⊆ `git rev-list <new-tip>`），而不是只看
"新加的那几枚在不在"。

### 5.3 门禁自身抓到的一处（已修）

`prettier_ratchet` 首跑报「基线外的新增不合规文件 2 个」——
正是本轮新增的 `latestRequest.guard.test.ts`（改）与 `rowShrinkPagination.guard.test.ts`（新）。
格式化后棘轮归 0，且 25 条判据仍全绿。
**这条棘轮是"只许降 + 基线外新增即红"，所以新增文件必须先过格式化再进判据。**

---

## 6. 结论

- b480 留的 2 项**全部闭环**（1 项落地、1 项证伪）
- 7 项修复 + **6 条新判据**（4 条判据文件 + 2 条扩既有判据）
- 变异验证 **11/11 全红**，其中 3 条是判据自己的错被变异/自检抓回后修正的
  （⑪ 漏 `.then(` 形态、localSlice 的 watch 正则、F7 的 `strip_test_code` 口径）
- **最有价值的两个发现**：
  1. 已有判据可以把缺陷钉成"正确形态"（F1 的 `recycleSelection.guard.test.ts`）——
     判据要守行为不变式、不守实现方式，否则修缺陷必须先改判据。
  2. 判据扫不到 = 判据失效（F7 的 `strip_test_code`）——采集面自检必须**真的**覆盖被审对象
     所在的区段，而不只是"扫到了多少文件"。
