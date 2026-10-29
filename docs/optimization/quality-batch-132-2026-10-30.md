# 质量批次 b132（2026-10-30，增量轮）

> 档位：**增量轮**（b130 为全量轮，b131 增量，本批不重跑全量）。
> 口径：本批只跑**产生变化的判据 + 影响面 + 收口必跑的静态与数据面**；未跑的部分逐条写明为什么不受影响。
> 权威读数一律取自**最终字节**（pre-commit 钩子动作之后、重建嵌入产物之后）。

## 1. 立项（四条缺陷族，均先机械取证）

### 1.1 A：遥测通道把用户输入原样入库（`sys_frontend_error.page_url`）

- b131 把列表页筛选写进 URL（`syncUrlQuery`）后，`location.href` 里的查询值就是**用户输入**；
  而 `frontendErrorReporter` 上报的是原始 `location.href`。
- 开发库实测（`data/stepby.db`，只读 SQL）：
  - `sys_frontend_error` 共 **177,147** 行；
  - `page_url LIKE '%?%'` = **38,872** 行；`LIKE '%userName=%'` = **2,108** 行；`LIKE '%code=%'` = **197** 行（OAuth 回调码落进遥测）；
  - 去重后 **666** 个不同 URL，最长 358 字符。
- **先量后写的第二条**：同一库里 `message LIKE '%?%'` = 0、`stack LIKE '%?%'` = 0、`message/stack LIKE '%token=%'` = 0
  ⇒ **没有实测到 message/stack 泄漏**。对 message/stack 的遮蔽因此是**同族预防**（`context.message` 与 `err.stack`
  都是自由文本、都可能带 URL），不作为"已发生泄漏"记账。
- 风险形状：遥测是**跨租户可见面**（平台管理员可读），查询值里可能有手机号/用户名/工单号；`code=` 是凭据形态。

### 1.2 B：深链页码越界 ⇒ 逐页 -1 的请求风暴

- 修复前实现（`git show HEAD:src/composables/useCrudTable.ts`）：
  `return rowCount === 0 && total > 0 && pageNum > 1 ? pageNum - 1 : pageNum`。
- `?pageNum=9999` 且只有 3~4 行数据时，每轮只回退一页 ⇒ 要连发 **9998** 次列表请求才收敛；
  b131 让 URL 可分享之后，这条路径是"用户贴一条链接，服务端收一万次查询"。
- 与"删空末页回退"是同一个函数的两面：删除场景只该退 1 页，深链场景必须**一次性算到末页**（`ceil(total/pageSize)`）。

### 1.3 C：WebHook 事件目录的两处未转义 LIKE

- `repository/sys_webhook_event.rs` 的两处过滤用 `Column::*.contains(...)`：SeaORM 直接拼 `%value%`，
  用户输入 `%` 就变成 `%%%` ⇒ **命中整张表**，`total` 与分页一起失真（`_` 匹配任意单字符）。
- 同仓 28 个 repository 早已统一走 `common::like_escape`，这里是唯一例外（改造前统计：
  `src/repository/*.rs` 共 50 处 `.like(format!`，其余 48 处都带 `like_escape`）。

### 1.4 D：校验失败的"定位"只覆盖了组合子弹窗

- `validateForm`（b79 立）只负责"不让拒绝逸出"，失败后停在原地；
  `focusFirstError` 只存在于 `useCrudTable` 的弹窗提交里 ⇒ **5 个手写 `validateForm` 页面**
  （`system/flow`、`system/tenant`、`tenant/nav`、`TenantDomainPanel`、`tool/gen/createTable`）
  校验失败时既不滚动也不聚焦：长表单里红字在视口外，用户看到的是"点了没反应"。

## 2. 实施

### 2.1 A：入库侧脱敏（唯一事实源两侧各一份，判据三件事同判）

- 前端 `src/utils/telemetrySanitize.ts`（新）：`sanitizePageUrl(href)` 只保留
  `protocol//host/pathname`，查询串逐对改写为 `key=***`，**凭据键整条丢弃**
  （`code/state/token/access_token/refresh_token/id_token/ticket/password/secret/client_secret/api_key/authorization/session/sid/sig/...`），
  hash 丢弃，超 512 字符截断；`redactTelemetryText(text)` 遮蔽任意 `?k=v`/`&k=v` 的**值**（键名保留，排障不失真）。
- `src/utils/frontendErrorReporter.ts` 接线：`pageUrl: sanitizePageUrl(location.href)`；
  `message`/`stack` 过 `redactTelemetryText`。**不做截断**（过长由后端截断）——否则 70 KiB keepalive 分组用例会被前端悄悄改掉。
- 后端（**可绕过的通道必须由服务端兜底**）`src/common/redact.rs` 扩两个同源函数
  `sanitize_telemetry_page_url` / `redact_query_values`（C.9 单一事实源），
  `service/sys_frontend_error_service.rs` 在入库前对 `message/stack/page_url` 应用；
  删除旧的 `MAX_PAGE_URL_LEN`（被 512 上限取代）。
- 值形态：`***`，不是删除整条查询串 —— 保留键名才能回答"用户当时在哪一页、带了哪些筛选"。

### 2.2 B：一次性收敛到末页

- `pageAfterEmptyResult(pageNum, rowCount, total, pageSize?)`：给定 `pageSize` 时
  `lastPage = max(1, ceil(total/pageSize))`，返回 `min(pageNum, lastPage)`（**同时兼容"删空末页退 1 页"**）；
  不给 `pageSize` 的旧调用方保持 `pageNum-1` 语义（手写列表页三参签名不动）。
- `getList` 现在把 `pageSize`（缺省 10）一并传入。

### 2.3 C：LIKE 口径统一 + 形状锁

- 两处改为 `Column::*.like(format!("%{}%", like_escape(x.trim())))`，与全仓 28 个 repository 同口径。
- `_` 的取舍保持既有决定（`like_escape` 文档：SeaORM 的 `.like()` 无 `ESCAPE` 子句，SQLite 下转义 `_` 会让含下划线搜索失效）。

### 2.4 D：定位收敛进 `validateForm`

- `src/utils/formValidate.ts` 新增 `focusFirstError(scope)`（**单一实现**）：
  - 作用域优先 `formRef.$el`（多对话框叠着时不得跳到另一个表单）；
  - **仅在视口外才滚动**（`isOutOfViewport` 纯函数 + 16px 余量；视口取不到 ⇒ 不滚）；
  - 聚焦优先级：`input, textarea, select, [contenteditable]`，都没有才回落 `[tabindex]:not(-1)`；
  - `focus({ preventScroll: true })` 避免打断 smooth 滚动。
- `validateForm` 的 `catch` 里 `await focusFirstError(formRef)`；`useCrudTable` 删除本地实现并改调同一函数
  ⇒ 弹窗表单与 5 个手写页面共享一条定位通道。

## 3. 判据与盘上变异

### 3.1 遥测（前后端 + e2e 三件事同判）

- 前端单测 `telemetrySanitize.test.ts` **12 条**（源站与路径保留 / 值遮蔽 / 凭据键丢弃 / hash 丢弃 /
  相对 URL / 解析失败回落 / 空值参数丢弃 / 截断 / 文本遮蔽 / 幂等 / 大小写）；
  `frontendErrorReporter.test.ts` **+2**（`replaceState` 造真 URL ⇒ 上报体已脱敏；message/stack 值遮蔽）。
- 后端 `redact.rs` **+6 条**（与前端同形，含"不该折叠排障信息"的反例）；
  集成 `integration_tests/sys_frontend_error.rs` 新增 ingest 用例：**只扫 `page_url+message+stack` 三列**
  （扫整行会被标记列 `name` 自己命中，属判据自己的洞）。
- e2e `F74` 新增 **D5/D6**：D5 断言 `pageUrl === 'http://localhost:8080/system/user?pageNum=***&userName=***'`；
  D6 断言 `message` 含 `phonenumber=***`、`stack` 含 `token=***`，且三列里 `SECRET_PII/SECRET_CODE/code=/13800000000/STACK_SECRET` **一个都不出现**。
  实测 D5/D6 在最终字节上通过。

### 3.2 深链页码（F154，4 条）

`?pageNum=9999&pageSize=10` ⇒ ①有数据行 ②列表请求 **2 次**（`>0 && <=2`，对照组 1 次）③URL 收敛到真实末页 ④正常首页只发 1 次。
单测 +4：`9999→1`（total 4）/`9999→3`（total 21… 末页 3）/删空末页 3→2/`total=0`、`rows>0`、首页三类不触发。

### 3.3 LIKE 形状锁（两条腿 + 三个反例）

- 行为用例（真实迁移库）：未转义 `Column::EventKey.contains("%")` **必须命中整表**（缺陷形状的活体对照）；
  仓库路径 `%` 在 event_key / name 两条通道都返回 0；正常前缀/中文关键字/组合条件照常命中。
- 形状锁：采集面 = `src` 生产码视图里的 `src/repository/*.rs`（`prod_scan` 剥 `#[cfg(test)]`、注释置空），
  体量下限 45 文件 / 8,000 行；两条腿 = `Column::<列>.contains(`（regex，容忍折行）与
  `.like(...)` 实参含 `format!` 却无 `like_escape`（**括号配对取整段实参**，rustfmt 折行不影响）。
  真实树 0 违规；`.like(` 调用点计数 ≥40（实测 50）——"扫少了"与"干净"不同形。
- **自曝一（判据的 needle 自己失效）**：第一版把 needle 写成 `Column::` 紧跟 `.contains(`
  （漏了列名本身）⇒ 结构上永远打不中，而真实树**照样全绿**。是合成正控把它抓出来的
  （`fuzzy_violation_detector_is_falsifiable` 期望 2 条、实得 1 条）。修成 regex 后两条都中。
- **盘上变异**：把 `event_key` 那行退回 `.contains(k.trim())` ⇒ **恰两条红**
  （形状锁点名 `src/repository/sys_webhook_event.rs` 的那一行、行为用例红在"event_key 通道被 `%` 枚举"），
  正控与另一条保持绿；还原后 `diff -q` 逐字节相同 + `touch` 到当下，复跑 4/4 绿。

### 3.4 校验定位（F155，9 条 + 单测 13 条 + 3 枚变异）

F155 判据：①页面可达 ②新增按钮可见 ③对话框打开 ④空表单提交后字段级错误渲染 ⑤错误落在空白的必填字段上（规则文案非空）
⑥首个错误字段获得焦点（**要求 `tag=INPUT`**）⑦零新增请求 ⑧对话框仍在、页面未卸载 ⑨取消后重开无错误残留。

三条腿各自的盘上变异（单测层，每条只红自己那条）：

| 变异 | 只红的用例 | 其余 |
|------|-----------|------|
| 去掉 `outOfView` 判定（总是滚） | 已在视口内：聚焦但不滚动 | 全绿 |
| `root` 固定取 `document`（不限定表单） | 作用域优先：多对话框不得跳到别的表单 | 全绿 |
| 摘掉 `validateForm` 里的 `await focusFirstError(...)` | 校验失败：滚进视口并聚焦 | 全绿 |

- **自曝二（选择器列表按文档顺序取首个命中）**：第一版写成
  `querySelector('input, textarea, select, [tabindex]')` —— `querySelector` 的语义是"按**文档顺序**取第一个匹配任一选择器的元素"，
  不是"按选择器优先级"。真机实测 `activeElement` 是错误项里的一个 **DIV**（`tag=DIV`），用户看到"定位到了却没有光标"。
  改成"先查可编辑控件、再回落 `[tabindex]`"后 F155 ⑥ 读到 `tag=INPUT, cls=el-input__inner`。
  单测补两条（更靠前的 `div[tabindex]` 不得抢焦点 / 无输入控件时回落到复合控件）。
- **自曝三（文案渲染晚于 `is-error` 一帧）**：F155 ⑤ 第一次读 `.el-form-item__error` 文本为空，而 `is-error` 已在
  ⇒ 判据读得太早，**红在判据自己身上**。改为轮询文案（≤20×100ms）后稳定读到 `租户名称不能为空`。
  这一条与"格式化后位置变了"同族：**判定读的是哪一刻的哪一段文本**。

## 4. 增量轮读数（权威读数取自最终字节）

嵌入产物入口 `index-DeH-a9cJ.js` / 162,757 字节（`build-freshness` 段首预检"新鲜且与服务一致"）。
后端 exe 重建于 03:12 并重启 `:8080`（PID 31976，`start-backend.mjs` 校验镜像路径属于本仓）。

| 面 | 读数 | 说明 |
|----|------|------|
| main 受影响 A 组 | **65 / 65 / ❌0** | `--feature=74,53,154,155`；F0 注册表自检 1 + F53 29 + F74 22（含 D5/D6）+ F154 4 + F155 9 |
| main 受影响 B 组 | **44 / 44 / ❌0** | `--feature=66,69,103,110`（D 的其余手写页 / C 的 WebHook 页） |
| deep 定点 | **3 模块 / 63 ✅ / ❌0** | M5 27 + M25 25 + M95 11（全局 util 改动的代表面 + ErrorBoundary 分类） |
| a11y 全站 | **56 路由 / 560 / 0** | 前端改的是全局 util（`formValidate` / `useCrudTable` / reporter），模板与可访问名零改动 ⇒ 全站复跑而非按"没变"推断 |
| vitest | **205 文件 / 1998 例** | 相对 b131 的 203/1967 **+2 文件 / +31 例** = `telemetrySanitize` 12 + `formValidate` 13 + `frontendErrorReporter` +2 + `useCrudTable` +4 |
| 后端 lib | **1879 passed / 1 ignored** | 相对 b131 的 1868 **+11 / 消失 0** = `redact` +6 + ingest 集成 +1 + `repository::sys_webhook_event` +4 |
| fmt / clippy | `cargo fmt --check` EXIT=0；`clippy -j 4 --all-targets -D warnings` EXIT=0 | |
| vue-tsc / eslint | 均 EXIT=0 | 改动文件与全量 `vue-tsc --noEmit` |
| perf-budget | **10 / 10** | 首屏 432.5/480KB(gzip)、CSS 34.9/40、全部 JS 1877.7/1950；两枚哨兵 0 |
| 静态面 | `mdtable` / `assertscan` / `flagdisc` / `pcdisc` 4 项 PASS | `assertscan` 0 处恒真断言（F155 未引入 `catch(() => true)`） |
| clickfail 数据集 | main 4 功能（失败 0 / 未救回 0 / 形状 0）、deep 3 模块（同 0）；`full=false` | 部分轮不判 `--gate`（b115/b117 先例） |
| backendlog / operlog | **诚实 UNRUN** | 本轮无全量浏览器断面；按 ㊱ 的窗口闸不作数。抽样：窗口 19:12–19:40Z 共 363 行 / WARN 19 / **ERROR 0** |

## 5. 收口期发现并修好（预先存在的问题）

- **b131 遗留的租户隔离候选**：`tenant` 门禁本轮首次报出 `R1|repository/sys_config.rs::find_by_ids_conn`
  （基线 0 → 当前 1）。取证：该函数是 b131 提交 `4cda320` 为批量删除新增的**事务连接变体**，
  当时没有随同登记，而 b131 增量轮**没跑 `tenant` 门禁**（台账里零命中）⇒ 漂移留了一轮。
- 定性：不是缺陷。查询**刻意不带 tenant 过滤**——租户归属必须由调用方在同一事务内**读后判定**
  （`operator_tid != 0` 且任一行 `tenant_id=0` ⇒ 403；任一行 `tenant_allowed` 不成立 ⇒ 403）
  再 `delete_by_ids_conn`；若在查询里先按 tenant 过滤，跨租户行会退化成"不存在"，把 403 变成 404。
- 处置：`scripts/tenant-audit-allow.json` 的 `queries` + `callSites` 各登记一条并写理由
  （与该文件里 `find_by_ids` 同属"类 2：管理面批量按主键，调用方已 tenant_allowed"）。
  复跑 `node scripts/tenant-audit.mjs --full --gate` ⇒ **PASS（全量扫 538 文件 / 候选 8 条，R6=1、R8=7，基线差集 0）**，
  `run-gates.py --only tenant` PASS。报告与基线两份产物的差异只有 `generatedAt`（按 b84 N-32"结论未变不重写"已还原）。

## 6. 文档与基线同步

- `AGENTS.md`：main 行 `153 → 155 features`（新增 F154 / F155、F74 扩 D5/D6；断言总数仍是 b130 全量断面 1322，
  下一次全量轮预期 **1353 = 1338 + 2 + 4 + 9**）；deep / a11y / lib / vitest 现行行按本批读数更新；
  新增纪律条目 **#64**（遥测 PII 面 / 一次性收敛 / LIKE 口径 / 校验定位与两条自曝）。
- `TESTING.md`：lib 基线 **1879**、vitest **205 / 1998** 与逐文件增量。
- `docs/optimization/current-baselines.json`：`main.features=155`、`backend.libPassed=1879`、`frontend.files=205`、`frontend.cases=1998`，其余不变。
- `stepby-vue/tests/e2e/RUN-RECIPE.md`：新增 §3.125（遥测脱敏三件事同判 / 深链页码风暴 / 校验定位与"文案晚一帧"轮询 / LIKE 形状锁与 needle 自证）。

## 7. 悬挂提交审计与提交闭环

按 ㊲ 的顺序：① 先手跑钩子要做的事（`eslint --fix` + `prettier --write`，`ESLINT_FIX_EXIT=0` / `PRETTIER_WRITE_EXIT=0`，无文件被改写 ⇒ 产物新鲜度复检仍绿）；
② 提交前 `git write-tree` 与提交后 `HEAD^{tree}` 逐字符核对；③ 逐枚定性 lint-staged 备份再归档。

| 仓 | 提交 | 提交前 `git write-tree` | 提交后 `HEAD^{tree}` | 一致 |
|----|------|------------------------|---------------------|------|
| stepby-vue | `e855484` | `4c8bd7e06123234d1a14917cf980609da2910eb9` | `4c8bd7e06123234d1a14917cf980609da2910eb9` | ✅ |
| stepby-axum | `6903737` | `ff5a1271c8c060afab1f53802e1a13a82bcf4f67` | `ff5a1271c8c060afab1f53802e1a13a82bcf4f67` | ✅ |
| 根仓 | `eefdc36` | `ccced0dfb2e2bf95c84f50c353a683e5887b54e0` | `ccced0dfb2e2bf95c84f50c353a683e5887b54e0` | ✅ |

- **lint-staged 新增 1 枚备份 `e1a5d32295e70827f2979173844d2fe1b88b1901`**（`WIP on main: 29c1420`）：
  其 `^{tree}` = `4c8bd7e06123234d1a14917cf980609da2910eb9`，与**提交前 `git write-tree` 和提交后 `HEAD^{tree}` 三者逐字符相同**，
  `git diff --name-only e1a5d32 HEAD` = **0 文件** ⇒ 结构上不可能携带未提交内容（㊲ 那条"树哈希一旦相等，内容回查退化成一次哈希比对"）。
  处置：`git commit-tree HEAD^{tree} -p fa4e91dc -p e1a5d32` 生成新归档 tip **`32255fb624ed4520a9e031935e2ddefad3624832`**，
  `refs/archive/lint-staged-backups` 前移；`archived` 段 **66 → 67 枚**、`dispositions` **67 → 68 条**（`--update-baseline` 走登记通道自动并入，打印"归档事实待登记：1 枚"）。
- **悬挂审计三断面**：提交前 `0 枚新增`（`/tmp/b132_dang_pre.log`）→ 提交后恰 +1 枚（就是上面那枚，`/tmp/b132_dang_post.log`）→
  归档登记后 `✅ 无新增不可达提交`（`/tmp/b132_dang_final.log`；三仓合计仍 1 枚 = 已登记的归档提交 `b4cf85f`）。
- **收口期文档自伤一例**：`mdtable` 抓到我写进 AGENTS 租户行的候选名 `R1|repository/sys_config.rs::find_by_ids_conn`
  含**字面竖线**（会在渲染时撑破列），转义为 `R1\|…` 后 11 项静态/文档门禁 **PASS 11 / FAIL 0**
  （`/tmp/b132_gates_static2.log`）。这一条与 §3 的三条自曝同族：**判据先红在自己写的字面量上**，处置是改写法而不是加豁免。

### 7.1 补记（根仓提交）

- 根仓提交 **`eefdc36`**：提交前 `git write-tree` = 提交后 `HEAD^{tree}` = **`ccced0dfb2e2bf95c84f50c353a683e5887b54e0`**（✅ 一致）。
  该提交含 8 个路径：`AGENTS.md` / `TESTING.md` / `current-baselines.json` / `dangling-audit-baseline.json` / 本台账（新增）/
  `tenant-audit-allow.json` / 两个子模块指针（`stepby-axum → 6903737`、`stepby-vue → e855484`）。
- **本补记提交**：同样做"提交前 `write-tree` == 提交后 `HEAD^{tree}`"核对（凭证见收口报告）；SHA 由 `git log --oneline -1` 现取，
  不在文件里自我引用（自我引用会改变 tree、使那行立刻失效）。
- **补记内容**：`scripts/tenant-audit-allow.json` 上一笔提交把三处新增的**同时**顺带删掉了 5 处数组内空行
  （`_doc:` 分段标签前的空行，纯排版噪声）。已用 `git checkout HEAD~1 --` 取回原文后**重新只加三条**（queries / callSites / notes），
  `git diff HEAD~1` 现在恰是 3 条新增 + 3 行仅为补尾逗号的改写、**0 行内容删除**；复跑 `node scripts/tenant-audit.mjs --full --gate` ⇒ **PASS**（538 文件 / 候选 8 条 / 基线差集 0，
  "结论未变，报告保持原样"）。教训同 §7 的 `mdtable` 一条：**排版不是语义，但排版噪声会让下一次 review 读不出真实改动**。

## 8. 遗留与负结论

- **N-132-A（存量不回溯）**：已入库的 38,872 行带查询串的遥测记录**不改写**（与 b128 的"修复不回溯存量"同法）。
  缓解是保留期本身：`sys_frontend_error` 7 天清理窗口 ⇒ 存量在 7 天内自然退出。
  运维若要提前清理，应走"按 `page_url LIKE '%?%'` 删除历史行"的一次性脚本，**需人工裁定**（不可逆）。
- **N-132-B（`_` 仍是通配）**：`like_escape` 只转义 `\` 与 `%`，不转义 `_` —— 既有决定（SeaORM 无 `ESCAPE` 子句），
  本批只统一形态、不改语义。生产库（PG/MySQL）若有 ESCAPE 支持可另行立项。
- **N-132-C（全量断面待 b140）**：main 1353 / deep 96 模块 / a11y 560 的下一轮全量实测不在本批范围内；
  本批不把推算写成实测。
