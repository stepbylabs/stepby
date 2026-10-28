# 批一百零七（b107）质量收口 —— 首页/工作台的取数失败必须有结局：8 处小组件不再把失败显示成 0 / 空 / 隐藏

> 档位：**增量轮**（全量 main/deep/a11y + 80 把电池排在 b110）。
> 本批是**纯前端**批次：`stepby-axum` 零改动（`git status` 为空），Rust 未重跑。

## 0. 结论表

| 项 | 落点 | 结果 |
|---|---|---|
| 小组件取数状态单一实现 | 新组合子 `useWidgetLoad` | `loaded` / `loadError` / 后发先回丢弃旧响应 / `load` 不抛 |
| 看板三小组件 | `StatCardsWidget` / `RecentOperLogWidget` / `FlowTodoWidget` | 失败不再显示成"全是 0 / 空表 / 整块隐藏"；首载失败给失败态 + 重试，刷新失败保留上次数据并标注 |
| 图表三小组件 | `LoginTrend` / `OperPie` / `UserTrend` | 失败态补重试出口（复用 `useEchartsWidget.refresh`） |
| 工作台三项统计 | `workbench/index.vue` | 失败值显示 `—`（不是 0）+ 页级"部分统计加载失败"+ 一键重试；未读通知区块同口径 |
| AI 面板 | `ai/panel/index.vue` | 历史与白名单表范围的失败不再扮成"暂无"；各自给重试 |
| 判据 | `useWidgetLoad.test.ts` / `widgetLoadWiring.guard.test.ts` / `widgetsLoadFailure.test.ts` / `workbenchRender.test.ts` | 行为 6 + 形状锁 2 + 组件失败态 3 + 页面渲染冒烟 2 |
| 单测 | vitest 全量 | **144 文件 / 1571 例**全绿（+4 文件 / +13 例） |
| 浏览器面（最终产物 `index-Ddps7JrA.js`） | main 33/34/36/86 + deep M5 + a11y 全站 | main **46/46**、deep M5 **27✅/❌0**、a11y **560/0** |

## 1. 立项取证（为什么是这一族）

b105 已把**列表页**的"失败装成空"收口，但判据的采集面是"`getList` + `el-table`"派生的，
**卡片/图表/统计型小组件**整族在面外。逐处读代码后取证的原始形态：

| 组件 | 失败时的表现 | 用户读到的结论 |
|---|---|---|
| `StatCardsWidget` | `stats` 保持全 0，无任何提示 | "在线用户 0、今日登录 0" |
| `RecentOperLogWidget` | `rows` 保持空数组 | "最近没有任何操作" |
| `FlowTodoWidget` | `loaded=false` ⇒ `v-if` 整块隐藏 | 看不到"我的待办"入口，也就看不到"这里有失败" |
| `workbench` 三项统计 | 全 0 / 空列表，catch 只打 DEV console | "本周没人登录、没有未读、没有会话" |
| `ai/panel` 历史 | `historyRows` 空 + "暂无查询历史" | "我从没问过" |
| `ai/panel` 表范围 | `tables=[]` + "未获取到白名单表" | "系统没有白名单表" |

共同点：**服务抖动与真实空数据在界面上同形**（AGENTS ㊶ 的同族，只是面从列表页换到了小组件）。
另外 `FlowTodoWidget` 的隐藏语义更糟——它连"有失败"这个入口都不给。

## 2. 落法

### 2.1 单一实现 `useWidgetLoad`（`src/composables/useWidgetLoad.ts`）

```ts
const { data, loading, loaded, loadError, load } = useWidgetLoad(fetcher, initialValue)
```

- `loaded` = **至少成功过一次**（模板据此决定"从未有过数据 ⇒ 显示失败态"）；
- `loadError` = **最近一次失败**（已成功过再失败时保留旧值，界面标注"显示上次数据"）；
- 请求序号 `seq`：后发请求先回时丢弃先发的迟到响应（自动刷新与手动重试可能重叠）；
- `load` 自己不抛：取数发生在 mounted / 自动刷新回调里，拒绝逸出只会变成全局未处理拒绝，
  而不是用户可见的结局。

### 2.2 八个接入点

- 看板三件（`StatCards` / `RecentOperLog` / `FlowTodo`）：首载失败渲染
  `el-empty + 重试`，成功过再失败渲染 `el-alert(common.staleDataHint) + 重试`；
  `FlowTodo` 不再 `v-if` 隐藏，未加载完成时数量显示 `—`。
- 图表三件：`useEchartsWidget` 本来就有 `error` 态，本批补重试按钮（`refresh`）。
- 工作台：三项统计各自 `useWidgetLoad`；值为 `—` 直到成功加载；页级
  `workbench.statsPartialFail` + 重试全部；未读通知区块失败时显示
  `workbench.unreadLoadFail + 重试`（此前失败会显示"所有通知均已阅读"）。
- AI 面板：历史失败显示 `aiPanel.history.loadFail + 重试`（与"暂无查询历史"分形）；
  表范围懒加载失败显示 `aiPanel.tablesLoadFail + 重试`。

新增 i18n 键 5 条（zh/en 同批）：`dashboard.statsLoadFail` / `dashboard.recentOperLogLoadFail` /
`dashboard.flowTodoLoadFail` / `workbench.statsPartialFail` / `workbench.unreadLoadFail` /
`aiPanel.tablesLoadFail` / `aiPanel.history.loadFail`（共 7 条）。

### 2.3 判据三层

1. **行为**（`useWidgetLoad.test.ts`，6 例）：首次失败不清数据 / 成功后失败保留旧值 /
   重试清错 / 并发后发先回不覆盖 / 迟到失败不改 `loadError` / `load` 不 reject。
2. **形状锁**（`widgetLoadWiring.guard.test.ts`，2 例）：
   - 采集面**由事实派生**：`src/views/dashboard/widgets/*.vue` 中凡出现 `request(` 或
     `from '@/api/` 的文件一律进面，必须满足：走 `useWidgetLoad` 或 `useEchartsWidget`、
     模板有失败态分支（`v-if` 绑定 `error|loadError|…Fail`）、有 `common.retry` 出口；
   - **承诺面** 8 条（6 个 widgets + workbench + ai panel）逐条校验，页面改名/删除必须重新登记；
   - 合成双向：无通道 / 模板无失败分支 / 无重试三支必抓，图表族与纯展示组件不得误报。
3. **组件层**（`widgetsLoadFailure.test.ts` 3 例 + `workbenchRender.test.ts` 2 例）：
   真实组件 + 桩传输；断言"失败 ⇒ 失败文案 + 重试 ⇒ 成功恢复"，
   以及**页面模板引用的变量确实存在**（后者正是本轮真缺陷的回归锁，见 §3.3）。

## 3. 测试与变异证伪

### 3.1 用例增量（条数由 runner 自打）

`npx vitest run`：**144 文件 / 1571 例**全绿。相对 b106 的 140/1558 **+4 文件 / +13 例**：

- `useWidgetLoad.test.ts` 6；
- `widgetLoadWiring.guard.test.ts` 2；
- `widgetsLoadFailure.test.ts` 3；
- `workbenchRender.test.ts` 2。

### 3.2 盘上变异（各自只红自己那条腿，还原逐字节一致）

| 变异 | 改动 | 转红证据 | 说明 |
|---|---|---|---|
| A | `StatCards` 首载失败分支 `v-if="loadError && !loaded"` → `v-if="false"` | 组件失败态用例红（`首载失败 ⇒ …`）；**形状锁保持绿** | 诚实记录：锁只判"模板里存在失败分支"，`el-alert` 那条残留分支仍命中；行为由组件用例兜住 |
| B | `FlowTodo` 移除两处重试按钮 | 形状锁红：`失败态没有重试入口（common.retry）`，点名 `FlowTodoWidget.vue` | 锁的"出路"契约有效 |
| C | `useWidgetLoad` 去掉 `loadError.value = true` | 组合子 3 条 + 组件 2 条同时红 | 证明行为用例不是空跑 |
| D | 把工作台模板的 `unreadData.length` 改回已删除的 `unreadNotices.length` | `workbenchRender` 两条红，报错与真机一致：`TypeError: Cannot read properties of undefined (reading 'length')` | 证明渲染冒烟能复现本轮真缺陷 |

### 3.3 浏览器面抓到的真缺陷（本批最重要的自曝）

第一轮 main 子集（`_logs/b107_main_subset.log`，产物 `index-BFpaXL8g.js`）**43/46**：

- `功能 36 个人工作台页面渲染 - 内容匹配=false, body长度=192`；
- 页面被 `ErrorBoundary` 整页卸载，console 有两条
  `TypeError: Cannot read properties of undefined (reading 'length')`；
- 根因：迁移三项统计时删掉了 `unreadNotices` ref，但"未读通知"区块的模板仍写着
  `unreadNotices.length === 0` / `unreadNotices.slice(0, 5)`。
- **为什么 `vue-tsc` 没拦住**：未开启 `strictTemplates`，模板里未定义的标识符被当成 `any`，
  `.length` 合法。这条缺口正是"分层验证"存在的理由——浏览器轮把它抓了出来
  （而不是被当成"参数或数据问题"绕过）。

修复：该区块改用 `unreadData`，并把失败态一并接上（`unreadLoadFail + 重试`）；
新增 `workbenchRender.test.ts`（变异 D 复现同一句 TypeError），
重跑 main 子集 **46/46**（`_logs/b107_main_subset2.log`，产物 `index-Ddps7JrA.js`）。

同轮自曝：i18n 键最初误加在 `dashboard.layout.*` 下（层级错），由 `i18n-keys.test.ts`
当场点名 `dashboard.statsLoadFail` 等 3 键缺失，已移到 `dashboard.*`。

## 4. 影响面与"为什么没跑全量"

- 改动面只有 `stepby-vue`：`useWidgetLoad`（新）、6 个看板小组件、工作台、AI 面板、
  4 条 i18n 键（zh/en）、4 个测试文件；`stepby-axum` 工作树为空。
- 受影响浏览器面：
  - main `33/34/36/86`（Dashboard 路由页 / 快捷入口 / 个人工作台 / AI 面板历史）；
  - deep **M5**（Dashboard 与工作台深度模块，27 条）；
  - a11y 全站（未新增路由、未改可访问名）。
- 刻意不跑的：Rust 测试（零字节变化）、80 把电池（b110）、两把日志判据
  （部分轮窗口与最近全量轮不相交 ⇒ 按前言 ㊱ 诚实 UNRUN）。

## 5. 收口数字与门禁（最终产物 `index-Ddps7JrA.js`）

| 门禁 | 结果 |
|---|---|
| vitest（全量，最终字节） | **144 文件 / 1571 例**全绿（`Test Files 144 passed` / `Tests 1571 passed` 由 runner 给，`/tmp/b107_vitest_final2.log`） |
| `vue-tsc --noEmit` / `eslint src --max-warnings 0`（最终字节） | EXIT=0（`/tmp/b107_tsc_final2.log` / `/tmp/b107_eslint_final2.log`） |
| `build:embedded` + `sync:embedded` + `check:embedded` | EXIT=0；入口 `index-Ddps7JrA.js`（5,837,673 字节），20 文件、`.map=0` |
| main 受影响 4 功能（33/34/36/86） | **46 检查 / 0 失败**，EXIT=0（`_logs/b107_main_subset2.log`，01:53:01–01:54:19，段首预检"新鲜且与服务一致"；clickfail 数据集 full=false / planned=attempted=4 / zero=[] / envAbort=0 / probe ok / totals 全 0） |
| deep M5（Dashboard + 工作台） | **27 ✅ / 0 ❌**，EXIT=0（`_logs/b107_deep_m5.log`，01:54:37–01:55:07，同一枚入口 chunk） |
| a11y 全站 | **56 路由 / PASS=560 / FAIL=0**（`_logs/b107_a11y.log`；逐条 560 行求和 == 汇总行） |
| 文档/基线锁 | 见 §7 补记 |

钩子前准备按 ㊲：① 手跑 `eslint --fix` + `prettier --write`（首轮改写
`widgetLoadWiring.guard.test.ts` 与 `workbench/index.vue` 的格式；修复后第二轮无改动）
→ ② 在最终字节上重跑 vitest / vue-tsc / eslint 并重建产物 → ③ 三轮浏览器面都打在同一枚
`index-Ddps7JrA.js` 上（各自段首预检同数）。

## 6. 遗留与风险（按实登记）

- **N-107-A**：形状锁只判"模板里存在失败分支"，判不出"首载失败分支被别的分支遮蔽/短路"
  （变异 A 的形态由组件用例兜住）。新增取数组件时**同时**补一条组件级失败用例是硬要求，
  仅靠锁会漏。
- **N-107-B**：`vue-tsc` 未开 `strictTemplates`，模板未定义标识符不报错。开它会牵出全仓
  存量问题（属另一批的影响面），当前以"渲染冒烟 + 浏览器轮"两层兜住；登记为观察项。
- **N-107-C**：`useWidgetLoad` 的 `—` 占位只表示"从未加载成功"；已成功过的旧值没有时效标记
  （刷新失败时有 `staleDataHint` 文案，但值本身不标时间）。若后续需要"数据截止时刻"，
  应在组合子里加 `lastSuccessAt`。
- **N-107-D**：图表族的 `error` 态由 `useEchartsWidget` 维护，与 `useWidgetLoad` 是两套语义
  （失败时它隐藏图表而非保留旧图）。本批只补了重试；统一语义需要动图表组合子，属下一批。
- **N-107-E**：deep/main 全量口径仍为 b100（93 模块 / 1366 / 32 SKIP；main 144/1265），
  b110 重生成前引用都要带批次口径。

## 7. 提交面闭环（树哈希 + 悬挂处置）

### 7.1 三仓提交与树哈希（AGENTS ㊲）

（补记写入）

### 7.2 悬挂提交处置（AGENTS ㉙/㊲）

（补记写入）

### 7.3 收口后的状态

（补记写入）
