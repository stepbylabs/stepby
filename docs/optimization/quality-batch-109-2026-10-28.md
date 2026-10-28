# 批一百零九（b109）——报表/审计/缓存三域的"失败态与时效"收口

- **轮次档位**：**增量轮**（非十的倍数轮次，未跑全量；下一次全量 = **b110**）。
  只跑变化链路 + 影响面 + 静态面；全量口径仍为 b100。
- **范围**：`stepby-axum` 零改动，纯前端 + 组件/组件用例批次。
- **主题**：把 b107/b108 在"看板小组件 / 图表组合子 / 日志页"上立过的失败语义
  （失败保留旧值 + 陈旧横幅带截止时刻 + 后发先回 + 换查询身份先丢快照）
  收口到**报表看板、报表图表卡、审计大屏、缓存概览、经典首页**这五个此前漏掉的面。

## 0. 本轮改了什么（一览）

| # | 面 | 原缺陷（诚实描述） | 落地 |
|---|---|---|---|
| T1 | `views/tool/reportBoard/index.vue` | 刷新失败把该数据源数据清空 + 模板 `v-if="failedSources.has(key)"` 直接换"加载失败"占位 ⇒ **已画好的图连同旧结论一起消失**；换看板/换范围后失败，屏上留着另一个看板/另一个范围的数据且无任何标记；无序号守卫 | 新增 `sourceLoadedAt`（按数据源记录"几点取到的"）、`refreshSeq`、`resetSnapshots()`；失败且已有快照 ⇒ 旧图保留 + 左上角徽标「`reportBoard.staleSnapshot`（HH:mm:ss）」+ 重试；从未成功 ⇒ 失败占位 + 重试；换看板/换范围先清快照再取数 |
| T2 | `views/report/components/ChartCard.vue` | `loadError` 写进 ref 但**模板从不渲染**，同时 `rows=[]` ⇒ 取数失败显示成"无可渲染数据"（与真的没数据同形），旧表格/旧图/旧统计值一并被抹掉；无序号守卫；换数据集未区分查询身份 | 新增 `loaded`/`lastSuccessAt`/`seq`/`loadedDatasetId`；成功过再失败 ⇒ 旧值继续展示 + 横幅写明时刻 + 重试；从未成功 ⇒ 新增 `rp.chartLoadFail` 失败态（不再伪装空态）；换 `datasetId` 先丢快照；空态条件加 `!loadError` |
| T3 | `views/monitor/audit-dashboard/{index.vue,AlarmPanel.vue,useAuditCharts.ts}` | 告警接口失败只写 DEV console，面板落到 `alarmData=null` ⇒ 显示「暂无数据」——在**异常告警**卡片上会被读成"没有异常"；六块图表共用一句无时效的"图表加载失败"（且"操作类型分布"连错误块都没有）；换 7/14/30 天窗口不清旧图，失败时上一窗口曲线顶着新窗口标题；无序号守卫 | `AlarmPanel` 增 `alarmError`/`alarmStaleHint` + `retry` 事件，失败显式区分"从未取到（错误条 + `alarmDashboard.alarm.loadFail`）"与"成功过再失败（旧状态 + 时刻）"，`暂无数据` 只在无错时出现；`chartErrorText` 按 `statsLoaded` 给两种文案；`useAuditCharts` 新增 `clearAllCharts()`，换窗口先清画布与旧汇总；`statsSeq`/`alarmSeq` 守卫；两个聚合接口改并行（任一失败整次失败，杜绝"部分新 + 部分旧"混合断面） |
| T4 | `views/monitor/cache/CacheOverview.vue` + `views/index.vue` | 缓存概览初次取数失败走 `v-if="!cache?.info"` 的「Redis 未连接」空态 ⇒ 网络故障被显示成"Redis 未连接"；成功过再失败只是无时效的"图表加载失败"；经典首页登录统计同族（无时刻、无序号守卫） | 两处均加 `lastSuccessAt`/`staleHint`/`chartErrorText`/`seq`；缓存概览失败且从未取到 ⇒ 文案为「取数失败」而不是「未连接」；成功过再失败 ⇒ 顶部陈旧横幅（带 HH:mm:ss）+ 重试 |

i18n 新增三键（zh/en 各一）：`reportBoard.staleSnapshot`、`rp.chartLoadFail`、
`auditDashboard.alarm.loadFail`；沿用 b108 的 `common.staleDataHintAt` 与 `formatClockTime`。

## 1. 立项依据（逐条指到代码，不靠推断）

1. `reportBoard/index.vue`（改前）`refreshData` 的失败分支只把 key 塞进 `failedSources`，
   模板 `v-if="failedSources.has(c.sourceKey)"` 把图表容器整块换成 `el-empty` ——
   `dataMap` 里的旧值仍在内存，但**用户看不见**，且没有任何时刻信息。
2. `ChartCard.vue`（改前）`loadError` 是只写不读的 ref（全文件仅 3 处出现：声明 / 清空 / catch 赋值），
   `catch` 里 `rows.value = []`；空态 `v-if="!loading && !hasRenderable"` 对失败与"真的没数据"同形。
3. `AlarmPanel.vue`（改前）末行 `el-empty v-if="!alarmData && !alarmLoading"` 是**唯一**的"无告警"呈现；
   而 `loadAlarm` 的 catch 只有 `console.error`（无状态位），失败与空结果在 props 上不可区分。
4. `audit-dashboard/index.vue`（改前）`chartError` 的六处文案都是静态 `dashboard.chartLoadFail`；
   `typeStatsChartRef` 卡片没有任何错误块；`watch(days, () => loadStats())` 不清 `lastDaily` 等缓存。
5. `CacheOverview.vue`（改前）初次失败时 `cache` 为 null，空态分支 `v-if="!cache?.info"` 的
   `description` 恒为 `cache.tip.notConnected`。

## 2. 判据（新增 5 个文件 / 19 例）

| 文件 | 例数 | 钉住的事 |
|---|---|---|
| `views/tool/reportBoard/reportBoardSnapshot.test.ts` | 5 | 成功过再失败旧图保留 + 徽标含 `HH:mm:ss`；从未成功 ⇒ 失败占位；换看板先丢快照；换范围先丢快照；后发先回（晚到的成功与晚到的失败都不得改写结局） |
| `views/report/components/chartCardFailure.test.ts` | 4 | 失败不装成空态；旧表格保留 + 横幅带时刻；换 `datasetId` 先丢快照；后发先回 |
| `views/monitor/audit-dashboard/auditDashboardFailure.test.ts` | 4 | 告警失败显式可见且**不得**出现"暂无数据"，重试后恢复；图表成功过再失败带时刻；换窗口先清画布与旧汇总；后发先回 |
| `views/monitor/cache/cacheOverview.test.ts` | 3 | 初次失败不得冒充"未连接"；成功过再失败保留信息 + 横幅时刻；后发先回 |
| `views/homeStatsFailure.test.ts` | 3 | 成功过再失败带时刻；从未成功文案为"加载失败"；后发先回 |

### 2.1 盘上变异证伪（每条只红自己那条腿，还原后逐字节一致）

| 变异 | 改动 | 结果 |
|---|---|---|
| A | `reportBoard` 失败时无条件清数据（去掉"有快照才保留"的判断） | 恰「成功过再失败」1 条红 |
| B | `onRangeChange` 不调 `resetSnapshots()` | 恰「换范围先丢快照」1 条红 |
| C | 去掉 `refreshData` 的 `my !== refreshSeq` 守卫 | 恰「后发先回」1 条红 |
| D | `ChartCard` 失败时无条件清 `rows/columns` | 恰「旧值保留」1 条红（⚠ 首版断言用整页文本 `toContain('10')`，被时钟里的 `10` 洗绿 ⇒ 改为断言 `.table-stub` 内容后才抓住；**"用整页文本断言表格内容"本身是假绿形状**） |
| E | `ChartCard` 去掉成功分支的 `my !== seq` | 恰「后发先回」1 条红 |
| F | `ChartCard` 去掉"换数据集先 reset" | 恰「换数据集先丢快照」1 条红 |
| G | `ChartCard` 删掉失败块 | 2 条红（"从未成功失败态"与"换数据集失败态"共用该块，属预期） |
| H | `loadAlarm` 不再置 `alarmError` | 恰「告警失败可见」1 条红 |
| I | 审计大屏换窗口不清旧图/旧汇总 | 恰「换窗口先清旧图」1 条红 |
| J | 审计大屏去掉 `statsSeq` 守卫 | 恰「后发先回」1 条红 |
| K | `chartErrorText` 退回静态文案（无时刻） | 恰「成功过再失败带时刻」1 条红 |
| L | `AlarmPanel` 空态条件去掉 `!alarmError` | 恰「告警失败不得显示暂无数据」1 条红 |
| M | `CacheOverview` 空态文案退回"未连接" | 恰「初次失败不得冒充未连接」1 条红 |
| N | `CacheOverview` 不写 `lastSuccessAt` | 恰「成功再失败带时刻」1 条红 |
| O | 经典首页去掉 `statsSeq` 守卫 | 恰「后发先回」1 条红 |
| P | 经典首页不写 `lastSuccessAt` | 恰「失败带 HH:mm:ss」1 条红 |

## 3. 浏览器面（权威轮，三套件同读一枚产物）

产物：`index-C4OFiACz.js` / **5,844,694 字节**，20 文件、`.map=0`；
`build:embedded` + `sync:embedded` + `check:embedded` 均 EXIT=0。

| 套件 | 范围 | 结果 | 日志 |
|---|---|---|---|
| main | 功能 4（审计大屏）/ 11（合规报告导出）/ 22（日志模块+缓存监控）/ 32（大屏权限）/ 38（Tier S 含图表下载）/ 111（报表 dataset + 大屏 view） | **55 / 55**，❌0，EXIT=0（02:43:xx–02:44:27Z） | `_logs/b109_main_subset.log` |
| deep | M2 / M17 / M28 / M30 / M38 / M45 / M47 / M82 / M95（缓存、审计、路由广度、ErrorBoundary/reportBoard） | **9 模块 / 133 ✅ / ❌0 / EXIT=0 / 420.9s** | `_logs/b109_deep_modules.log` |
| a11y | 56 路由 | **PASS=560 / FAIL=0**，EXIT=0（02:52:08–02:56:37Z；逐路由 560 行求和 == 汇总行） | `_logs/b109_a11y2.log` |

- 三套件段首预检均打「入口 `/static/js/index-C4OFiACz.js` / 5,844,694 字节 — 新鲜且与服务一致」。
- 点击落地数据集：main `full=false / modulesPlanned=attempted=6 / envNetworkAbort=0 / probe ok / totals 全 0`；
  deep `full=false / planned=attempted=9 / envNetworkAbort=0 / probe ok / totals 全 0`（部分轮，`--gate` 不适用）。
- **一次空跑记档**：`_logs/b109_a11y.log` 因未带 `STEPBY_TEST_USER` 在 import 期即退（EXIT=1），
  按"空跑不作数"处理，不计入任何结论；带凭据的 `b109_a11y2.log` 才是本批权威轮。

## 4. 收口数字

| 门禁 | 结果 |
|---|---|
| vitest（全量，最终字节） | **152 文件 / 1604 例**全绿（runner 自打；相对 b108 147/1585 **+5 文件 / +19 例**；34.45s） |
| `vue-tsc --noEmit` | EXIT=0 |
| `eslint --fix`（改动文件）/ prettier | EXIT=0（先格式化再验证，提交时钩子不应再改） |
| `npm run build:embedded` / `sync:embedded` / `check:embedded` | 三者 EXIT=0；入口 `index-C4OFiACz.js`、20 文件、`.map=0` |
| 后端 | 本批零改动，未重跑 `cargo test`；`build-freshness` 的后端腿由浏览器套件段首预检自证 |

## 5. 已知边界与后续项

- **N-109-A（观察）**：`ChartCard` 的 `watch(() => props.chart, load, { deep: true })` 在**只改标题**时也会重新取数
  （既有行为，本批未动）。设计器属性面板逐字段编辑会放大请求数，但属"用户主动交互"且后端 `preview` 有
  LIMIT 100 + 资源闸（`report:snapshot` 2 permits）兜底；若要收敛需区分"影响查询的字段"与"仅展示字段"，
  属设计器数据流改造，单独立项。
- **N-109-B（观察）**：`ChartCard` / 报表看板的旧值只在**当前页面生命周期内**有效；整页刷新后首载失败
  没有任何旧值可留（无本地持久化）。这是"陈旧快照"语义的边界，不是缺陷；若将来要求跨刷新的旧值，
  须同时解决"持久化数据的归属与时效标注"，不在本批范围。
- **N-109-C（口径）**：审计大屏的 `/monitor/operlog/stats-by-type` 不带 `days` 参数（既有后端契约），
  因此"操作类型分布"图与其它五张图的统计窗口并不相同；本批只统一了**失败语义**，未改口径。
  要统一需后端给该接口加窗口参数并同步 `F22/F32` 的响应结构断言，属跨仓改动，登记待立项。
- **N-109-D（判据）**：本次 5 个组件用例都走"mock API + 真实组件逻辑"路线；
  其中 `reportBoard` 的徽标定位只断言文本与时刻形态，未断言其 CSS 层叠位置（徽标可能遮住图例）。
  已在浏览器侧以 `deep M95` 的 reportBoard 页渲染兜底，但**视觉遮挡类缺陷仍属 e2e 截图判据的空白**，
  与 b107 N-107-B（`strictTemplates` 未开）同族，登记为观察项。

## 6. 提交面闭环（树哈希 + 悬挂处置，AGENTS ㊲/㉙）

### 6.1 两仓提交与树哈希

| 仓 | 提交 | 树哈希 |
|---|---|---|
| `stepby-vue` | `6460da9` | `git write-tree`（提交前）= `f9c823dc2b4c07d3e1ce501c7bef4b1581312ca9` = `git rev-parse HEAD^{tree}`（提交后） |
| 根仓 | `a878000` | `git write-tree`（提交前）= `6a774dc79409468a6f3f5f7b689c14090a0186fa` = `git rev-parse HEAD^{tree}`（提交后） |

- **顺序不可换**：先手跑 `eslint --fix` + `prettier --write`（18 个改动文件）再 `git add`，然后才跑
  vitest / 构建 / 浏览器判据 —— 因此钩子在提交时**一字未改**，两枚树哈希逐字符相同即是判据
  （不是仪式的复述：钩子若改写了任何 staged 文件，`HEAD^{tree}` 必然与提交前那枚不同）。
- `stepby-axum` 本批零改动，无提交；`build-freshness` 的后端腿由三套件段首预检自证。

### 6.2 悬挂提交处置（AGENTS ㉙/㊲）

- 提交时 lint-staged 备份：**`6c11ed041047d71ca62115e9f064f8d4d626a995`**（`WIP on main: e64f16e`）。
- **内容定性（比树不比行）**：其 `^{tree}` = `f9c823dc2b4c07d3e1ce501c7bef4b1581312ca9`，与提交后
  `HEAD^{tree}` **逐字符相同**；`git diff --name-only 6c11ed0 HEAD` = **0 文件** ⇒ 结构上不可能携带未提交内容。
- **归档**：`git commit-tree HEAD^{tree} -p 2b17eb3 -p 6c11ed0 -m "archive: b109 lint-staged backup 6c11ed0"`
  ⇒ 新归档 tip `741ce9c540df91648364988838ae4b8c55096f43`，`refs/archive/lint-staged-backups` 前移。
- **基线**：`dispositions` 写入上面这句逐枚证据后 `--update-baseline`（工具按 `archived_backup_tips`
  把新归档枚并入 `archived.commits`）⇒ `archived 42 → 43`；复跑审计
  **三仓不可达提交 0 枚**、`✅ 无新增不可达提交`，`--selftest` 35 条双向保持通过。
- 全程只读取证（`git fsck` 不带 `--lost-found`），**未执行任何 `git gc --prune`**；清理不可逆，处置留人工裁定。
