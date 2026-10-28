# 批一百一十九质量台账（2026-10-29）——「后发先回」收成单一原语、11 个手写列表页接线、删空回退补齐

**档位：增量轮**（未整跑 80 把电池、未跑 main/deep 全量；受影响判据、静态面与新增判据逐把实跑，理由见 §5）。

## 1. 立项与取证

### 1.1 竞态：13 个手写列表页里 11 个没有任何「后发先回」守卫

「只让最后一次请求的结局生效」在本仓 HEAD 有 **13 个文件 / 14 个手写计数器 / 15 个发起点**（口径：`git grep -nE "\+\+\s*[A-Za-z_$][A-Za-z0-9_$]*" HEAD -- src ':!*.test.ts'` 再剔除 ID 生成器 `notificationId` 与 `tool/build` 的 `formId`；完整刀口说明见 `src/composables/latestRequest.ts` 文件头）：

| 文件 | 计数器 | 形态 |
|---|---|---|
| `composables/useCrudTable.ts` | `listRequestId` | `++x` + 三处比较（数据 / 错误态 / `finally`） |
| `composables/useWidgetLoad.ts` | `seq` | 裸名、函数内（每实例一个） |
| `composables/useEchartsWidget.ts` | `seq` | 裸名、函数内（每实例一个） |
| `views/index.vue` | `statsSeq` | 单键 |
| `views/monitor/audit-dashboard/index.vue` | `statsSeq` / `alarmSeq` | 两个计数器各一套 |
| `views/monitor/cache/CacheOverview.vue` | `seq` | 裸名、`<script setup>` 顶层 |
| `views/monitor/online/MySessionPanel.vue` | `requestSeq` | 两个发起点共用一个计数器 |
| `views/report/components/ChartCard.vue` | `seq` | 裸名、`<script setup>` 顶层 |
| `views/system/flow/index.vue` | `listSeq[key]` | **按 tab 分键**的映射 |
| `views/system/user/index.vue` | `listSeq` | 单键 |
| `views/tool/reportBoard/index.vue` | `refreshSeq` | 单键 |
| `components/AnnouncementBanner/index.vue` | `loadSeq` | 单键 |
| `components/CommandPalette/index.vue` | `searchSeq` | 单键 |

这 13 份各自能工作，但形态互不相同（模块级/实例级、单键/分键映射、裸名/带前缀），每新增一页就多一份抄写。

**真正的缺陷面在手写列表页**：按「自己声明 `getList` + 渲染 `<el-table>` + 不是 `useCrudTable` 调用方」派生出的 **13 页**里，**11 页没有任何守卫**（只有 `MySessionPanel` 与 `system/user` 自己写了计数器）。后果不是报错，而是：

- 用户连按两次回车/翻页，**先发的响应后到**，表格显示 A 条件的行而搜索框写着 B；
- 失败标记被旧请求改写（A 失败而 B 成功，页面显示"加载失败"；或反之失败被成功洗掉）；
- `finally` 里旧请求把新请求的 `loading` 关掉（转圈提前消失，用户以为没反应）。

竞态不报错、不留日志，只在慢网/后端抖动时出现，因此必须由**单一原语**承载，而不是靠每个页面记得写对三段判断。

### 1.2 删空回退：7 个带分页的手写页没有接

`pageAfterEmptyResult` 早在 `useCrudTable` 里（b90 ③），但**手写页没有接**。实测 13 个手写页里 11 个带 `<pagination>`：

- 已接：`monitor/job/log`、`system/dict/data`、`system/scimGroup`（3 页）；
- **未接**：`monitor/logininfor/MyLoginPanel`、`monitor/pat`、`system/notice/ReadUsers`、`system/role/authUser`、`system/role/selectUser`、`system/user/profile/patToken`、`tool/gen/importTable`（**7 页**）；
- 无分页：`system/tenant`（不适用）。

症状：删掉末页最后一条后 `getList()` 拿到 `rows=[] / total>0`，页面停在「暂无数据」，而前面还有数据。

### 1.3 为什么这一维一直没被判

前几批判的是「失败**看得见**」（b105 失败态接线）、「旧快照**不冒充现状**」（b107/b109）、「轮询**不空转**」（b113）。**顺序**这一维从来没有判据：既不报错，也不影响首屏正确性，只在对同一列表连续发起两次取数时出现。而它的两个面（数据/错误/收尾三处落地、换查询身份时的作废）在仓里各写各的，实际形态是 10 个计数器 + 4 个裸奔文件。

## 2. 实施

### 2.1 单一原语：`src/composables/latestRequest.ts`（新增）

```ts
export interface LatestGuard {
  begin(): number            // 开始新请求：此前在飞请求作废，返回本次票据
  isCurrent(ticket: number): boolean
  invalidate(): void         // 换查询身份：让所有在飞请求立刻失去写权，不开始新请求
}
export function createLatestGuard(): LatestGuard { /* 一个单调计数器 */ }
```

三条义务写进文件头（缺一条就不是本原语）：发起处 `begin()` 在第一个 `await` 之前；**每个落地处**判票（数据、错误态、`finally` 关 loading）；**换查询身份先 `invalidate()`**（那一刻没有新请求可发，但旧响应必须立刻失去写权）。

`invalidate()` 与 `begin()` 分开是语义差别：`ChartCard.resetSnapshot`、`reportBoard.resetSnapshots` 换数据集/换看板时先清屏，**没有任何新请求**要发（新看板可能没有卡片），若只靠 `begin()` 就没有可调用的时机，旧响应会把旧结论写回新标题下（b109 ① 的同一形态）。

### 2.2 采集面单一实现：`src/utils/listPageSurface.ts`（新增）

两条守卫（b105 失败态、b119 竞态）都要判「哪些页面是自己取数的列表页」。原来 b105 守卫里内联了一份派生，本轮抽出来共用（AGENTS ㉘：同一句纪律写几遍就有几个严格度）：

- `maskVueSource`（模板 + 脚本，HTML 注释与 JS 注释置空、**字符串保留**——空态绑定就长在属性字符串里）；
- `maskVueScript`（只取 `<script>` 块、字符串也置空——用于函数体定界，`${}` / 引号里的花括号不得干扰配对）；
- `declaresGetList` / `rendersTable` / `isHandwrittenListPage` / `functionBody`；`functionBody` 取不到声明或花括号不配对时返回 `null`，调用方必须按「输入坏了」响亮失败。

**为什么不用 shell 的 `grep -q useCrudTable` 排除**：本仓有 11 个页面在注释里提过组合子（"不走 `useCrudTable`"这类说明），按字面排除会把它们整页漏掉。实测两种口径：`grep` 面 **2 页**、派生面 **13 页**。

### 2.3 13 处迁移（全部改走 `createLatestGuard`）

| 文件 | 改造前 | 改造后 |
|---|---|---|
| `composables/useCrudTable.ts` | `listRequestId` + 三处比较 | `listGuard`（数据 / `loadError` / `loading` 三处判票） |
| `composables/useWidgetLoad.ts` | `seq`（函数内） | `guard` |
| `composables/useEchartsWidget.ts` | `seq`（函数内） | `guard` |
| `views/index.vue` | `statsSeq` | `statsGuard` |
| `views/monitor/audit-dashboard/index.vue` | `statsSeq` / `alarmSeq` | 两个 `createLatestGuard()` |
| `views/monitor/cache/CacheOverview.vue` | `seq`（`<script setup>` 顶层） | `refreshGuard` |
| `views/monitor/online/MySessionPanel.vue` | `requestSeq` ×2 发起点 | `requestGuard` |
| `views/report/components/ChartCard.vue` | `seq`（`<script setup>` 顶层） | `guard` + `resetSnapshot()` 内 `invalidate()` |
| `views/system/flow/index.vue` | `listSeq[key]` 映射 | `listGuards`（每个 key 一个实例） |
| `views/system/user/index.vue` | `listSeq` | `listGuard` |
| `views/tool/reportBoard/index.vue` | `refreshSeq` | `refreshGuard` + `resetSnapshots()` 内 `invalidate()` |
| `components/AnnouncementBanner/index.vue` | `loadSeq` | `loadGuard` |
| `components/CommandPalette/index.vue` | `searchSeq` | `searchGuard` |

（收编这 13 份的目的是让新增页面无处可抄：形状锁把 `let xxxSeq/seq = 0`、`++xxxSeq/++seq`、`listRequestId` 三类形态全部判红，新代码只能走单一原语。）

### 2.4 11 个手写列表页接线 + 7 页删空回退

接线（全部 `import { createLatestGuard } from '@/composables/latestRequest'`，`begin()` 在第一个 `await` 前，`.then/.catch/.finally` 三个落地处都判票）：

`monitor/job/log`、`monitor/logininfor/MyLoginPanel`、`monitor/pat`、`system/dict/data`、`system/notice/ReadUsers`、`system/role/authUser`、`system/role/selectUser`、`system/scimGroup`、`system/tenant`、`system/user/profile/patToken`、`tool/gen/importTable`。

删空回退（7 页补齐，`loaded` 分支里）：

```ts
const nextPage = pageAfterEmptyResult(queryParams.pageNum, res.rows?.length ?? 0, res.total ?? 0)
if (nextPage !== queryParams.pageNum) {
  queryParams.pageNum = nextPage
  getList()
  return
}
```

`tool/gen/importTable` 另补了自己的 `loading`（此前表格没有加载态，接线后 `.finally` 需要一个可判票的引用），`v-loading="loading"` 落到模板。

### 2.5 e2e：`main.mjs` 功能 145（新增）

`testFeature145` 用**浏览器级构造**判两件事（详细配方见 RUN-RECIPE §3.116）：

- **后发先回**：建 11 条 `e2e119-<uniq>-r01..r11` 字典数据，进 `/system/dict-data/index/{dictId}`，`page.route` 按住 r01 条件的列表响应 → 搜 r02 让新响应落地 → 放行 r01 → 等旧响应 + 两帧后读表格，断言「仍显示 r02、不含 r01」；
- **删空回退**：回到第 2 页（恰好 1 行）→ UI 删除并确认 → 断言「当前页=1、落地 10 行、无『暂无数据』」。

夹具自建自清：`DELETE /system/dict/data/{codes}` + `DELETE /system/dict/type/{dictId}`，`finally` 里执行。

## 3. 判据与盘上变异

### 3.1 单元判据：`src/composables/latestRequest.test.ts`（新增 6 例）

① `begin` 单调、`isCurrent` 只认最新票据（含 0/-1/未来票 false）；② 后发先回：旧响应不得写数据/错误态/loading 任一处；③ 旧请求失败不得污染新请求的成功态；④ **反证**：同一夹具去掉守卫后旧响应确实会写进去（证明夹具能造出重叠，不是"两条断言都恒真"）；⑤ `invalidate` 语义（在飞立即失权、下一次 `begin` 仍最新）；⑥ 每个实例互不影响（按 tab 分键时每键一个实例）。

### 3.2 静态守卫：`src/composables/latestRequest.guard.test.ts`（新增 6 例）

- ① 采集面自证：派生面 13 页、must-hit 11 页（本轮修复页必须真在面里）；
- ② 真实树 0 违规：每页接了原语、`begin()` 在体内、**每个落地块**都有 `isCurrent(`；带分页的页有删空回退；
- ③ 形状锁：生产码 `let (xxx)?seq = 0` / `++(xxx)?seq` / `listRequestId` 必须 **0 处**（豁免表为空，条目必须仍命中）；配一条反脆弱：`let seq = 0` + `++seq` 的合成源码必须命中 2 条规则——**第一版正则要求前缀必填**，而 HEAD 的 14 个计数器里有 4 个就叫 `seq`，那四份恰好从刀口下溜过去（"扫到了且干净"与"没扫到"必须可分）；
- ④ 组合子自己必须用同一份原语（删掉接线 = 锁失去输入，先红在这里）；
- ⑤ 合成双向：四种坏形状逐条点名、四类合规不误报；
- ⑥ **差异法活性**：逐页把接线改坏必须被抓。

**刀口取「落地块」**，由盘上变异逼出来：第一版只要求 `getList` 体内出现过 `isCurrent(`，于是把 `pat/index.vue` 的 `.then` 那一句拆掉、只留 `catch`/`finally` 的**照常绿**——而"数据落地处不判票、只在收尾处判"正是最典型的坏法。现按块判：`.then/.catch/.finally` 按**括号配对**取回调体（表达式回调 `(r) => (rows.value = r.rows)` 也进面）、`try/catch/finally` 按花括号取块体，块内只要有 `.value =` 就必须有 `isCurrent(`。

**三次盘上变异各自只红自己那条腿**：

| 变异 | 改动 | 结果 |
|---|---|---|
| A | 拆掉 `views/monitor/pat/index.vue` 的 `.then` 判票 | 只红 ②（"落地块未判 `guard.isCurrent`"），其余 5 条绿 |
| B | 在 `pat/index.vue` 塞 `let demoSeq = 0` | 只红 ③ 并点名 `views/monitor/pat/index.vue:128` |
| C | 删掉 `system/notice/ReadUsers.vue` 的回退 | 只红 ②（"删空回退"文案） |

还原用 `cp -p`（保留 mtime）并 `diff -q` 逐字节核对。

### 3.3 浏览器级变异：删掉 `dict/data.vue` 的两处判票

把 `views/system/dict/data.vue` 的 `.then` / `.catch` 里两处 `!isCurrent(ticket)` 删掉 → **重建嵌入产物** → 跑 F145：

- ② 红：`命中r02=false 命中r01=true`（旧响应覆盖了新结果）；
- ③ 保持绿（删空回退与本条无关）；
- 其余 4 条绿 ⇒ 两条判据各自独立。

还原 `cp -p` + 重建产物后权威轮 **6/6 绿**（入口 `index-BTCX_uCk.js` / 5,853,490 字节）。

### 3.4 已知局限（按实登记）

- 采集面只认 `getList` 这个名字：改名成 `loadList` 的手写页不会自动进面（`views/system/file/index.vue` 是 `useCrudTable` 页，不在本面）。真出现别名形态时，① 的体量下限（`MIN_SURFACE = 12`）会先把"面无端缩小"报出来。
- `useCrudTable` 页面由组合子统一守卫，不在本判据的双罚面里（组合子已由 ④ 反查）。
- 模板级 `.then(` 若将来出现在 `<template>` 里不进采集面（`maskVueScript` 只看 `<script>`）——当前仓内为 0 处，登记为边界而不是隐患。

## 5. 档位与未跑面

**本轮 = 增量轮**（用户的轮次节奏：全量轮每十轮一次，b120 为下一个全量轮）。未跑面与理由：

| 未跑 | 理由 |
|---|---|
| 80 把门禁电池整跑 | 未增删门禁（仍 80 把）；受影响与静态/文档面判据已逐把实跑；`actgate` / `clickfail` / `endpcov` / `storm` 依赖**全量浏览器断面**，两路数据集都是 partial ⇒ 按 ⑲ 的断面纪律不判 |
| main / deep 全量 | 轮次节奏；受影响面 22 个 main 功能 + 4 个 deep 模块已定点实跑 |
| Rust 族（libtest / clippy / fmt / docgate / cfgparity / prodsynth） | `stepby-axum` 三 crate 零改动（`git status` 空）；`latestRequest` 是纯前端原语 |
| `seed_diff` / `dangaudit` 本体 | 前者要第二实例占端口（种子/迁移零改动）；后者在 §7 按只读方式跑三仓 |
| backendlog / operlog 的"通过"结论 | 部分轮窗口与最近全量轮不相交 ⇒ 诚实 **UNRUN（EXIT=2）**，不是通过也不是缺陷（窗口内两张清单均 0 未登记，见 §4） |

## 6. 边界与已知局限

- 采集面只认 `getList`（改名成 `loadList` 的手写页不会自动进面；`views/system/file/index.vue` 是 `useCrudTable` 页，不在本面），由 ① 的体量下限兜住"面无端缩小"。
- `useCrudTable` 页面由组合子统一守卫（④ 反查其接线），不与手写页双罚。
- 模板里若出现 `.then(` 不进采集面（`maskVueScript` 只看 `<script>`）；当前仓内 0 处，登记为边界。
- 浏览器级竞态判据只覆盖 `system/dict/data` 一页——单个可构造断面证明的是"原语在真实页面上生效"，其余 12 页由静态守卫逐页判（两种判据各自独立证伪，见 §3.2 / §3.3）。
- `page.route` 的按住/放行依赖同一进程内两条请求的先后，若浏览器把两条请求串行化（HTTP/1.1 同源 6 连接上限内不会），`staleResp` 会超时并如实判红——判据失败文案里带 `请求数=…/…`，可区分"没构造出来"与"守卫失效"。

## 7. 收口

- 三仓提交：`stepby-vue` → 根仓 `stepby`（`stepby-axum` 零改动不提交）；提交前用 `git write-tree` 取树哈希，提交后取 `HEAD^{tree}` 逐字符比对（㊲）。
- 悬挂审计：只读跑 `scripts/dangling_audit.py`（`--branches --tags`，不用 `--lost-found`）。本轮判红 1 枚：`7d27dcb`（提交 `37b72ba` 时 lint-staged 生成的备份），其 `^{tree}` 与提交后 `HEAD^{tree}` **逐字符相同**（`cc5ddfa3481138814216685155da09e0ac89d07d`）且 `git diff --name-only 7d27dcb HEAD` 为 **0 文件** ⇒ 结构上未携带任何未提交内容；
  `git commit-tree` 以旧归档 tip `a5830b9` 与该备份为父生成新 tip `f846390`，`refs/archive/lint-staged-backups` 前移，`archived` **54 → 55 枚**逐枚 `rev-list` 核对；证据写进基线 `dispositions`（56 条）后 `--update-baseline` 走登记通道落盘，复跑三仓 **0 枚新增**、`✅ 无新增不可达提交`。
  **两次过程事故（按实登记）**：① 第一版归档提交用 `git commit-tree` 但**没给消息** ⇒ subject 为空，`archived_backup_tips` 只认以 `archive` 开头的 subject，归档事实没被登记（工具如实打"归档事实待登记 1 枚"）；② 证据键先写成了 7 位短号 ⇒ `dispositions` 被读成"证据为空"并拒绝落盘（b89 已记过这一课，本轮又踩一次）。两次都按提示改对：补 `archive:` 主题、键用**完整 40 位 SHA**。中间产物 `e8604f1`（第一枚无消息归档提交）已随新 tip 可达；`b4cf85f`（第二枚）仍是不可达对象，按"树哈希与 HEAD 逐字符相同 ⇒ 未携带内容"带完整 SHA 登记进 `dispositions`（工具判"无新增不可达提交"）。
  **不做任何 `git gc --prune`**（不可逆，处置留人工裁定）。
- 文档：本台账、`AGENTS.md`（前言 52 + 门禁表 b119 行）、`TESTING.md`（vitest 口径 + b119 增量轮小节）、`docs/optimization/current-baselines.json`、`stepby-vue/tests/e2e/RUN-RECIPE.md §3.116`。

## 4. 验证（增量轮，最终字节）

**产物**：`npm run build:embedded` → `sync-embedded` 镜像进 `stepby-axum/frontend-dist/`，入口 `index-CYfvirxN.js` / 5,853,490 字节；a11y 与 F145 两处段首预检都读到同一个入口（`— 新鲜且与服务一致`）。

| 面 | 判据 | 结果 | 凭证 |
|---|---|---|---|
| 前端单测 | `vitest run` | **181 文件 / 1815 例 / EXIT=0**（相对 b118 的 179/1803 **+2 文件 / +12 例**） | `/tmp/b119_vitest.log` |
| 类型 | `vue-tsc --noEmit` | EXIT=0 | `/tmp/b119_vuetsc.log` |
| Lint | `eslint .` | EXIT=0 | `/tmp/b119_eslint.log` |
| 主套件（受影响 22 功能） | 21/23/29/32/34/35/36/48/52/65/69/97/104/109/112/118/119/121/122/125/140/145 | **214 断言 / 214 通过 / 0 失败 / 3 SKIP**（入口 `index-B1pLJqhM.js`；clickfail 0/0/0） | `/tmp/b119_main_subset.log` |
| 新增判据 F145 | 6 条 | **7/7**（含 F0 注册表自检；② 放行到落地 31ms、命中 r02 不含 r01；③ 当前页 1 / 落地 10 行 / 空态 false） | `/tmp/b119_main_f145_final.log`、`/tmp/b119_main_f145_final2.log` |
| deep 定点 | M5 / M22 / M25 / M35 | **27 / 16 / 25 / 13 ✅，合计 81 ✅ / 0 ❌** | `/tmp/b119_deep_m5.log` 等 |
| a11y 全站 | 56 路由 | **PASS=560 / FAIL=0 / A11Y_EXIT=0** | `/tmp/b119_a11y.log` |
| 静态/文档门禁 | 11 把 | PASS 11 / FAIL 0 / UNRUN 0 | `/tmp/b119_gates_static2.log` |
| 体积预算 | `check:budget` | 6/6（JS gzip 1705.8/1800KB，CSS 79.8/85KB） | `/tmp/b119_perf.log` |
| 依赖重复 | `deps:check` | 无重复 | `/tmp/b119_deps.log` |
| 产物新鲜度 | 段首预检 | 通过（两处同读 `index-CYfvirxN.js`） | 预检行 |
| 后端日志 | `backend-log-audit --gate` | **UNRUN（EXIT=2）**：窗口 16:00–16:40Z 与最近全量轮 04:42–05:33Z 不相交；窗口内 221 条 / WARN 12 全部已登记 / 未登记 0 | `/tmp/b119_backendlog.log` |
| 失败操作 | `oper-log-audit --gate` | **UNRUN（EXIT=2）**：同窗口不相交；窗口内 158 条 / 失败 3 全部已登记 | `/tmp/b119_operlog.log` |
| 后端单测族 | — | **未跑**：`stepby-axum` 零改动（`git status` 空） | — |

**跨产物对照**：F145 在钩子前的产物（`index-BTCX_uCk.js`）与最终产物（`index-CYfvirxN.js`）上各跑一轮，逐条同结果（7/7、放行到落地 37ms / 31ms），两枚产物字节大小同为 5,853,490。两轮之间的源码改动只有注释与测试文件（不进包），**按实测记录**：不声称"字节差只在时间戳"（旧产物已被 sync 覆盖，无法再做逐字节对账）。
