# 批一百一十（b110）——模板类型盲区补齐、取数身份拆分与全量回归

- **轮次档位**：**全量轮**（十的倍数轮次：main 144 功能 / deep 全模块 / a11y 全路由 / 80 把门禁电池 / 全套数据面审计）。
  上一次全量 = b100；本轮所有数字均为**当前字节**实测，不复用 b100 的 93 模块口径。
- **范围**：`stepby-vue` 前端（含 eslint / tsconfig / 4 个新测试文件）；`stepby-axum` 零改动。
- **主题**：把 b107 记在 `strictTemplates` 名下、实际**从未生效**的那条判据补上真正的载体，
  由此一次清出 6 处"页面看起来正常、功能实际失效"的缺陷；同时把 `ChartCard` 的
  "改了展示字段也重跑数据集查询"拆开。

## 0. 本轮改了什么（一览）

| # | 面 | 原缺陷（诚实描述） | 落地 |
|---|---|---|---|
| T1 | `stepby-vue/tsconfig.json` | b107 把"模板残留已删除变量 ⇒ 整页卸载"记在 `strictTemplates` 名下，而它当时**根本没开**；b110 打开后发现**即使开了也抓不到这一类**（见 §1.1 探针） | 开启 `strictTemplates` + `dataAttributes: ["data-*", "element-loading-*", "xlink:href"]`；用注释把**实测边界**写清（抓未注册组件/未知 prop，**不抓**插值与绑定里的未定义标识符），并把"真实载体是 lint"指到 `templateUndefined.guard.test.ts` |
| T2 | `stepby-vue/eslint.config.mjs` | 全仓没有一条规则管"模板里引用了 script setup 里不存在的名字" | `vue/no-undef-properties: ['error', { ignores: ['parseTime'] }]`（`parseTime` 是唯一的 `app.config.globalProperties` 例外，main.ts M-12）；一次扫出 36 处命中 = 30 处同一豁免 + **6 处真缺陷** |
| T3 | `views/ai/panel/index.vue` | `:data="tableRows"` —— `tableRows` 不存在，AI 结果表格**永远空白**（列头在、行不在），而 `el-empty` 只在"有列且 0 行"时出现 ⇒ 有数据时反而什么都不显示 | `:data="result.rows"` |
| T4 | `views/system/file/index.vue` | 刷新按钮 `@click="loadList"` —— 函数不存在，**刷新点了没反应** | `@click="getList"` |
| T5 | `views/system/user/authRole.vue` | `:loading="submitLoading"` —— 变量不存在 ⇒ 提交按钮永不转，`submitForm()` 也**没有在途闸**，双击会把同一份授权重复提交；顺带两处同族状态缺陷：加载失败被 `catch(() => {})` 吞成"该用户没有角色"、深链参数非法时 `loading` 初值 true **永不落地**（永久骨架） | 真 `submitLoading`（同步闸 + 失败复位）、`loadError` + `ListEmpty` 重试、`loadAuthRole()` 抽成可重试入口、非法参数直接落空态；模板 `#empty` 接 `ListEmpty` |
| T6 | `components/FileUpload/index.vue` | `v-if="!disable"` —— prop 实为 `disabled` ⇒ **禁用态下上传入口照常显示** | `v-if="!disabled"` |
| T7 | `layout/components/TagsView/index.vue` | `@dragend="onDragEnd"` —— 组合子导出了它、页面没解构 ⇒ 拖拽中途取消（Esc / 窗口外松开）时 `dragging`/`drag-over` 高亮**一直挂着**（`onDrop` 内部会复位，所以只有取消路径坏） | 解构 `onDragEnd` |
| T8 | `views/system/webHook/{index.vue,EventCatalogSection.vue}` | `:loading="eventCatalogLoading"` —— 变量不存在 ⇒ 订阅下拉无进度；且全量选项拉取 `catch(() => {})` 静默 ⇒ 失败时下拉是空的，用户看到"没有可订阅事件" | 子组件 `defineExpose` 出 `optionsLoading`/`optionsError`（单一数据源），父组件消费：下拉显示进度、失败时红字 + 重试 |
| T9 | `views/report/components/ChartCard.vue` | 一个 `deep` watch 监听整个 chart 对象 ⇒ 改标题/栅格宽度（**纯展示字段**，`buildChartOption` 根本不消费）也重跑 `previewDataset`：属性面板每敲一个字发一次数据集查询 | 拆成"取数身份"（`datasetId` ⇒ `load()`）与"展示身份"（`chartType`+四个字段 ⇒ `nextTick` 后本地重画）；切图型必须等 DOM 换分支 |
| T10 | `views/system/dict/data.vue` | `getTypes()` 失败 `catch(() => {})` ⇒ 既不 `getList()` 也没有任何错误态：页面落"暂无数据"，与"这个字典真的没有数据"同形 | 失败置 `loadError` + 清旧行；新增 `initPage()` 作为首载/重试同源入口（不拿空 `dictType` 去查列表） |
| T11 | `views/monitor/job/log.vue` | 深链 `getJob` 失败静默 ⇒ 不查日志、空表看起来像"这个任务没有执行日志" | `initPage()` 抽成首载/重试同源；失败置 `loadError`（**不得**用无过滤的日志列表冒充该任务的日志） |
| T12 | `tests/e2e/main.mjs` F69–F74 | b102 给 `/system/tenant` 加了敏感档（`SENSITIVE_LIMIT_TIERS`：容量 5 / 回填 0.05/s），而套件在同一秒内连续开户 + 编辑十余次 ⇒ 429 之后 `tenantId=null`，F70–F74 连锁"前置失败"（14 条 ❌）。**这不是产品缺陷**：429 的语义是"这次没有执行"，客户端该做的是按 `Retry-After` 等待重试（实测响应头给出 16~21s） | 新增 `tenantWrite()`：只拦**精确路径** `/system/tenant`（F71 要自己断言 429 契约，通配会把它一起吞掉）、按响应头等待、上限 180s；11 处直连 + F74 本地 `api()` 全走它。F69–F74 复跑 **104/104**（日志另含 F0 注册表自检 1 条 ⇒ 合计 105/105），过程中如实打印 11 次限流等待（不加假等待、不放宽判据） |
| T13 | `tests/e2e/main.mjs` F42 U5 | 判据按变量名锚定 `data.totalUsers`，而 b107 已重构成 `d.totalUsers` ⇒ **等价实现被永久判红**（`fields=false`） | 改为"四个聚合字段被以属性形式消费"（`.totalUsers` 等），不锚定承载变量名；F42 复跑 **10/10**（另 +F0 自检 ⇒ 日志合计 11/11） |
| T14 | `tests/e2e/main.mjs` F139 ⑤ | 判据要求 `el-empty`，只在"库里一个租户都没有"时成立；一旦有租户，页面渲染的是"请先选择目标租户"警告条 ⇒ **结论随数据态漂移**（本轮被我自己手工探针留下的 1 条租户撞红） | 真实不变式只有一条：**未选租户时域名面板不得渲染**，空态与警告条二选一；F139 复跑 **6/6**（另 +F0 自检 ⇒ 日志合计 7/7） |

i18n 新增一键（zh/en）：`webHook.eventCatalog.loadFail`。

## 1. 立项依据（先量后写，逐条指到证据）

### 1.1 `strictTemplates` 到底抓什么：探针实测（不是推断）

探针 SFC 同时放四类"名字不存在"，跑 `npx vue-tsc --noEmit`：

| 位置 | 内容 | 诊断 |
|---|---|---|
| 组件 | `<NoSuchCompB110 />` | ✅ `TS2339: Property 'NoSuchCompB110' does not exist on type '{}'` |
| 插值 | `{{ nopeB110 }}` | ❌ 无 |
| 指令值 | `v-if="nopeB110.length > 0"` | ❌ 无 |
| prop 绑定 | `:title="nopeB110.foo"` | ❌ 无 |

⇒ **b107 那条"strictTemplates 会抓住模板残留变量"的载体从来不存在**（当时也没开）。
把缺陷记在一个不会响的判据名下比不记更坏：下一批会据此不再补锁（⑯(c) 的镜像）。
真实载体只能是 lint（T2），本批同时把 tsconfig 注释改成上述实测口径。

### 1.2 打开 `strictTemplates` 后的 26 条报错，逐类定性

- **2 条是真缺陷**：`views/redirect/index.vue` 的 `<Loading/>` **从未 import**（图标不是自动注册的，
  运行时它就是一个未解析组件 ⇒ 跳转页什么都不显示）；`components/DictTag/index.vue` 给 `<span>`/`<el-tag>`
  挂了 `:index="index"`（`index` 只用于 v-for 键，落到 DOM 上是两个非法属性）。
- **其余 24 条**是"运行时真被消费、但不在 Vue 元素类型里"的属性：`element-loading-*`（Element Plus
  `v-loading` 指令按 `el.getAttribute('element-loading-text')` 读取，是 EP 公开用法）、`data-*`、
  `xlink:href`。这三类进 `dataAttributes` 精确豁免，**不放裸 `*`**（形状合法但等于把这条判据关掉）。

### 1.3 `vue/no-undef-properties` 全仓 36 处命中的分类

- **30 处 = `parseTime`**：唯一的 `app.config.globalProperties` 例外（main.ts M-12 注释写明"28 个 .vue / 31 处"，
  本次实测 30 个站点）。规则看不见 `globalProperties`，只能逐项放行；guard 测试断言 `ignores` **恰好**
  `['parseTime']`——放行面就是判据面。
- **6 处 = 真缺陷**（T3–T8），每一处都"页面看起来正常"。

### 1.4 `ChartCard` 为什么只需要按 `datasetId` 重新取数

`designer/chartOption.ts` 的 `buildChartOption` 只读 `chartType/xField/yField/nameField/valueField`，
`buildStatValue` 只读 `chartType/valueField`；`title`/`span` 不参与 option 构建（标题由模板渲染、
span 由父级栅格消费）。所以"展示字段变了要重画"这条也不成立——模板自身就是响应式的。

### 1.5 静默 catch 的取证面（不是"感觉还剩很多"）

`src/**`（排除测试）实测 **123 处** `.catch(() => {})` / `catch {}`（views 103 / 其余 20）。
按"这处失败会留下什么持久态"分类：

1. **写链尾**（`confirm → 写接口 → getList + msgSuccess`）：拦截器已弹错误 toast，页面职责只是不让
   拒绝逸出（AGENTS ㊶④）——合法，不改。
2. **对话框取数**（合规报告 / 校验链 / 归档列表 / 评估弹窗 / 编辑表单回填）：失败即不打开对话框 +
   toast，不产生"看起来正常"的持久态——可接受。
3. **列表主内容的初始化取数**：会让页面落成"没有数据"——**本轮修了 3 处**（T5 的加载失败态、
   T10、T11）。用"读动词 + then 里调 getList/refresh"的机械扫描复核同类，13 处候选逐条读过：
   除已修的 3 处外，其余是 1（缓存页已有 `listError`+错误条，b91）、2（下拉树选项 / 编辑回填）。
4. `webHook` 的选项拉取属第 3 类的一个变体（不是表格而是**订阅下拉**，失败时用户会以为"没有可订阅事件"），
   本轮补 `optionsError` + 重试（T8）。

## 2. 判据（新增 3 个文件 / 11 例 + 既有文件 +3 例）

| 文件 | 例数 | 钉住的事 |
|---|---|---|
| `src/utils/templateUndefined.guard.test.ts` | 5 | ①`strictTemplates===true` 且 `dataAttributes` 恰为三项、逐项非通配；②规则在册且 `ignores` 恰为 `['parseTime']`、规则挂在覆盖 `.vue` 的配置块上；③`typecheck` 走 `vue-tsc`；④⑤**两段活体 SFC**：未定义标识符（插值/v-if/v-model）必须各报一条、全部声明过的（含 `parseTime`）必须 0 报 |
| `src/views/system/user/authRolePage.test.ts` | 4 | 提交在途只发一次 + 按钮真 loading + 结束复位；提交失败不弹成功/不关页/复位；加载失败落"加载失败+重试"且重试后恢复；非法深链不发请求且不停在骨架 |
| `src/components/FileUpload/disabledState.test.ts` | 2 | `disabled=true` 必须收起上传入口；`disabled=false` 必须照常给出（对照组，防"永远不渲染"也能过） |
| `src/views/report/components/chartCardFailure.test.ts` | +3（共 7） | 只改标题 ⇒ 请求数不变、不重画；改字段绑定 ⇒ **不重新取数**但必须重画；改 `datasetId` ⇒ **必须重新取数**（对照组） |

### 2.1 盘上变异证伪（每条只红自己那条腿，还原后逐字节一致 + mtime 复原/前推）

| 变异 | 改动 | 结果 |
|---|---|---|
| A | `eslint.config.mjs` 把规则改成 `'off'` | guard 恰红 2 条（"规则在册"+"未定义必须各报一条"），"不误报"那条保持绿 |
| B | `tsconfig.json` 的 `strictTemplates` 改回 `false` | guard 恰红 1 条（开关在册） |
| C | 往真 `.vue`（`system/file/index.vue`）插一句 `{{ nopeRealB110 }}` | `eslint` 当场红并点名 `3:14 'nopeRealB110' is not defined`——门禁在位（合成夹具只证明规则会响） |
| D | 去掉 `authRole.submitForm` 的 `if (submitLoading.value) return` | 恰红 1 条（重复点击只发一次） |
| E | `authRole` 的加载失败分支不置 `loadError` | 恰红 1 条（失败态与"没有角色"分形） |
| F | `FileUpload` 的 `v-if` 改回 `!disable` | 恰红 1 条（禁用必须收起），对照组保持绿 |
| G | `ChartCard` 恢复成一个 `deep` watch | 恰红 2 条（纯展示字段 / 换绑定不重取），"换数据集必须重取"保持绿 |

> 还原纪律：前端文件一律 `cp -p` 连 mtime 一起复原（产物新鲜度闸会把"改过文件"判成陈旧）；
> 每次还原后 `diff -q` 逐字节比对（本轮 7 组全部一致）。

## 3. 边界与登记

- **N-110-A（按实登记）**：`vue/no-undef-properties` 只判"名字在不在 script setup 绑定里"，
  判不出"名字在但类型/形状错"——后者是 `strictTemplates` 的活。两者互补，缺一不可；
  若未来 Volar 支持插值未定义标识符诊断，可再加类型层锁（届时本守卫的 ② 仍应保留：
  lint 在编辑器与 CI 上都更快）。
- **N-110-B**：`parseTime` 是豁免面里唯一的条目。新增任何 `app.config.globalProperties`
  都会让模板里出现 lint 看不见的名字 ⇒ 必须同步进 `ignores` **并由 guard 的 `toEqual` 逼着改**；
  更好的方向是不再新增（main.ts M-12 已把另外 8 个删除）。
- **N-110-C**：`ChartCard` 的"换字段本地重画"依赖 `rows` 已在内存。若将来数据集支持服务端聚合参数
  （字段参与查询语义），字段变化就必须回到"取数身份"集合——判据里"换数据集必须重取"的对照组
  是这条边界的探针。
- **N-110-D**：静默 catch 分类口径（§1.5）写进本台账而不是散落在注释里；下一批若新增
  "列表主内容初始化取数"，按第 3 类处理（失败必须落 `loadError` + 重试）。
- **N-110-E（本轮自曝，已处置）**：为了验证"租户创建是否被限流"，我在**套件跑批期间**手工
  `POST /system/tenant` 建了一条租户（`probe110x`，2428）却没删——四分钟后的 F139 因此从
  "空态"翻成"警告条"而判红。这正是 AGENTS ㉟/㉗ 的同一条：**手工探针也是测试数据，必须自带回收**；
  而 F139 原来的判据把"数据态"写进了结论，才让这次污染变成一条红而不是一条噪声。
  处置：按 UI 的真实删除链（先删租户管理员用户 → 再删租户）把 2428 清干净并复核 `tenant/list` 为空；
  F139 判据按 T14 改成数据态无关的真实不变式。**下一批做手工探针时，探针命令必须自带 `finally` 清理**。

## 4. 本轮验证（全量口径）

**档位：全量轮**（十的倍数轮次；上一次全量 = b100）。下面每一项都是**当前字节**实测，日志路径逐条给出。

### 4.1 静态与单测（最终字节）

| 面 | 命令 / 日志 | 结果 |
|---|---|---|
| 前端单测 | `npx vitest run` → `_logs/b110_vitest.log` | `Test Files 155 passed (155)` / `Tests 1618 passed (1618)`，28.63s，EXIT=0（相对 b109 **+3 文件 / +14 例**，逐条见 AGENTS 的 vitest 行） |
| ESLint（全量） | `npx eslint .` → `/tmp/b110_eslint_all2.log` | **0 problems**（含新开的 `vue/no-undef-properties`；6 处真缺陷已根修，30 处 `parseTime` 走精确豁免） |
| 类型检查 | `npm run typecheck`（`vue-tsc --noEmit`）→ `/tmp/b110_check.log` | **0 error**（`strictTemplates` 开启后 26 条报错全部按 §1.2 定性并修完） |
| 断言棘轮 | `python scripts/e2e_assertion_scan.py --strict --baseline scripts/e2e-assertion-baseline.json` | 采集面 **16 个 `.mjs`** / 违规 **0 处** / `对账基线 0 → 当前 0：+0`，EXIT=0 |
| 旗标纪律 | `python scripts/e2e_flag_discipline.py` | 94 个 `.mjs`，EXIT=0 |
| 台账未开工声明 | `python scripts/n_claim_check.py` | 46 份台账，EXIT=0 |
| Windows 控制台纪律 | `python scripts/py_console_discipline.py` | 28 个 `.py`，EXIT=0 |
| Markdown 表格 | `python scripts/md_table_guard.py` | 88 个文件，EXIT=0 |
| 文档章节号/引用 | `python scripts/doc_heading_guard.py` | 25 份现行文档、123 份可解析引用目标，**无重号、无悬空引用**，EXIT=0 |
| 文档现行基线 | `python scripts/doc_baseline_check.py --gate` | JSON 12 项 + 派生 2 个文档行**一致**，EXIT=0 |
| 产物新鲜度（自检） | `node tests/e2e/build-freshness.mjs --selftest` | `SYNTH_OK 23 组双向`，EXIT=0 |

### 4.2 浏览器面（全量）

| 套件 | 日志 | 结果 |
|---|---|---|
| `main.mjs`（144 功能） | `tests/e2e/_logs/b110_main_full2.log` + `.exit` | 段首预检「入口 `/static/js/index-DdBPR_N_.js` / 5,845,609 字节 — 新鲜且与服务一致」；汇总行 `总计: 1266  通过: 1266  失败: 0  其中 SKIP: 8`，`.exit`=**0**，浏览器窗口 `04:00:08–04:37:00Z`。**逐功能对账 vs b100**：144 个功能里 **143 个逐条同数**，唯一差异 = F35 `10 → 11`（新增「会话身份前提（套件管理员账号）」一条，b101 收口加入）⇒ 1265 → 1266 归因闭合。点击取证数据集 `screenshots/main-clickfails.json`：`full=true`、`totals={failures:0,unrecovered:0,shapes:0}`、`channelProbe.ok=true`、`envNetworkAbort=0`。8 条 SKIP 全部是能力位关 / 无 IdP 凭据 / 无数据行三类（逐条见日志尾部汇总）。 |
| `a11y-full.mjs`（56 路由） | `tests/e2e/_logs/b110_a11y.log` | 产物预检读到**同一枚** chunk（`index-DdBPR_N_.js` / 5,845,609 字节）；`总计：PASS=560 FAIL=0 RECORDS=560`，56 条路由逐条 `PASS`，`A11Y_EXIT=0`，`04:37:28–04:41:57Z`。 |

| `deep-e2e.mjs`（95 模块） | `tests/e2e/_logs/b110_deep_full.log` + `.exit` | 产物预检同一枚 chunk；工具自打 `耗时: 3073.0s \| 模块: 95 \| 检查: ✅ 1387 / ❌ 0`，`.exit`=**0**；95 条「模块结束」行求和 `pass=1387 fail=0`（两源互证）。`screenshots/deep-e2e-reqstats.json`：`full=true / modulesPlanned=modulesAttempted=95 / totalVerdictRows=1419 / envNetworkAbort=0`，窗口 `04:42:04–05:33:22Z` ⇒ 轮内自洽 `1419 = 1387 + 32`，SKIP **32 == 棘轮基线**（`--update-skip-baseline-from=` 复证「收紧为 32（原 32）」）。点击取证 `screenshots/deep-e2e-clickfails.json`：`full=true / envNetworkAbort=0 / totals={failures:9, unrecovered:1, shapes:3}`（与 b95–b100 逐数相同；未救回那 1 条是已登记的 M81 对话框关闭动画）。 |

### 4.3 数据面与门禁电池（80 把）

电池命令（窗口显式给，且与 deep 全量自证窗口相交）：

```bash
STEPBY_BACKEND_LOG=stepby-axum/logs/b105_r1.log \
STEPBY_BACKEND_SINCE='2026-10-28 04:00:00' STEPBY_BACKEND_UNTIL='2026-10-28 05:40:00' \
STEPBY_OPER_SINCE='2026-10-28 04:00:00'    STEPBY_OPER_UNTIL='2026-10-28 05:40:00' \
STEPBY_TEST_USER=admin STEPBY_TEST_PASS=admin123 \
node stepby-vue/tests/e2e/run-detached.mjs --log=<abs>/_logs/b110_gates3.log -- python scripts/run-gates.py
```

| 面 | 实测 |
|---|---|
| 门禁电池（80 把） | **PASS 80 / FAIL 0 / UNRUN 0**，641s，`.exit`=0（`_logs/b110_gates3.log`）。首轮 `b110_gates2.log` 为 78/2/0（768s），两条红的定性与处置见 §4.4 |
| 后端日志 | 窗口 `04:00–05:40Z`：**2059** 条记录 / 扫描 46 / 已登记 46 / 未登记 0 / 非 tracing 行 0 / 允许表未命中 0 / 条件型生产者仍在 9 / 整机停顿 0（允许表 25 条） |
| 失败写操作 | 同窗口：**557** 条操作 / **94** 条失败 / 已登记 94 / 未登记 0 / 未命中 0（允许表 83 条） |
| 动作清单与行内面 | 56/56 页落定（最慢 `/monitor/server` 3677ms；通道=请求静默 56 / 时间兜底 0，数据事件 1117 / 下溢 0）；**404** 动作 / 覆盖 **100%** / 点击证据 338（83.7%）/ backlog 44→44 / stateLocked 22→22 / 行内面 59/59 / `✅ 逐页明细与基线完全一致` |
| 写端点触达 | 106/106 已签名（`kind=todo` 欠账 0 / 可退役 0）；基线**同批**重生成 106→106（无放松），`--gate --operlog` 输出"与基线逐条一致或更好" |
| 出站密度 | 口径 `density-per-nav-endpoint-v2`、窗口同数据集；PASS（无退步） |
| 点击落地 | 3 类形状 / 9 条失败 / 1 条未救回 / 已登记 1 类 / 未登记 0 类 / 救回 2 类（未救回仍是 M81 对话框关闭动画） |
| console 豁免 | 11 条命中 / 条目命中合计 16 次 / 主通道 16 / 整页兜底 0 ⇒ 无退役动作 |
| 其余 | `libtest` 187.7s（1805 passed / 1 ignored）、`vitest` 33.8s、`dbstate` / `testdata`（98 条双向）/ `tzaudit` / `viewreach` / `storm` / `helmmatrix` / `nginx` 全 PASS |

### 4.4 首轮两条红：都是**既有文档缺陷**，按"改写法/补事实"修，未加豁免

| 门禁 | 红的内容 | 定性 | 处置与复验 |
|---|---|---|---|
| `recover` | 文档级悬挂未定性 1 条：AGENTS 主套件行里写的**不存在的示范路径**（Vue 子仓根下的入口文件；`AGENTS.md:689`） | **既有**：b106 记录"首启空跑"时写了一个**不存在的示范路径**；上次整跑电池是 b100（早于 b106）⇒ 这条从未被判过（正是"棘轮只在整跑时收紧"的正常后果） | 改写成"被按 Vue 子仓根解析成该根下的入口路径"（不写路径字面量）；复跑 `RECOVERY_GAP 通过（阻断 0 项）`，未定性 36→**0** |
| `cfgstruct` | `docs/optimization/quality-batch-106-2026-10-28.md`：文件名日期 2026-10-28，正文唯一日期却是 2026-10-27 | **既有**：正文只引用了"2026-10-27 福哥定的节奏"，缺本批完成日期；事实是该台账提交于 `2026-10-28 09:37:36 +0800`、浏览器面 UTC `01:23–01:31` | 在档位引用块补"完成日期：**2026-10-28**"并附两份日志锚点；复跑"无 FINDING" |

> 两条都**没有登记豁免**：它们本身就是"文档里写了假路径/少了事实"，正确动作是改文本
> （AGENTS ㊳② 的同一条纪律：反例的字符必须落在掩码之外，文档里的路径都得真存在）。

## 5. 收口

## 5. 收口

### 5.1 三仓提交与树哈希

| 仓 | 提交 | 树哈希（提交前 `git write-tree` == 提交后 `HEAD^{tree}`） |
|---|---|---|
| `stepby-axum` | **无提交**（本批 Rust 零改动，`git status` 为空；`:8080` 仍是 b105 起的同一进程，前端产物由 `ServeDir` 直接读取） | — |
| `stepby-vue` | `1a57374` `fix(frontend): 模板未定义标识符一族根修、strictTemplates 与 lint 双载体、ChartCard 取数身份拆分（b110）`，24 文件 | `c0ebccbb944faef344affb11837e2e9b32dd3362`（前后逐字符相同 ⇒ 钩子一字未改） |
| 根仓 | `ddf1661` `docs(quality): 批一百一十收口——模板类型盲区补齐、取数身份拆分与全量回归（b110）`，6 文件 | `7c88b0a7a9acc3aff827e10d56e1d644733c5512`（前后逐字符相同） |

未推送：根仓无 remote；两子仓本轮未 push（推送由福哥决定）。

### 5.2 悬挂提交审计与归档

| 项 | 结果 |
|---|---|
| 本批新增不可达提交 | **1 枚**：`stepby-vue · a7b0271c5282f8cade66b00ff841ad047a78b979`（`WIP on main: 6460da9`，14:02:51 +08:00，由 `1a57374` 的 pre-commit 钩子生成） |
| 内容回查（最便宜的强尺） | 该枚 `^{tree}` 与提交后 `HEAD^{tree}` **逐字符相同**（`c0ebccbb944faef344affb11837e2e9b32dd3362`），且 `git diff --name-only a7b0271 HEAD` = **0 文件** ⇒ 结构上不可能携带未提交内容（不必做 b86 §12 那套分层回查） |
| 归档 | `git commit-tree HEAD^{tree} -p 741ce9c -p a7b0271` ⇒ 新 tip `25bdee74c4b7111f9bd1aea89d3347872b15bebd`；`refs/archive/lint-staged-backups` 前移，`archived` **43 → 44 枚**（逐枚 `rev-list` 核对） |
| 登记 | 证据写进 `docs/optimization/dangling-audit-baseline.json` 的 `dispositions`（44 条，逐条自足、无"同上"指代）后走 `--update-baseline`；复跑审计：三仓 **0 枚**、`✅ 无新增不可达提交` |
| 三条纪律 | 只读审计（不带 `--lost-found`）；`git gc --prune` 一律不做（清理不可逆，处置留人工裁定）；根仓 `--gate` 每批必跑，`ci.yml` 仍不接本体（新克隆不含这些不可达对象） |

### 5.3 遗留与边界

- §3 的 **N-110-A…E** 全部按实登记（其中 N-110-E 是本轮自曝：手工探针也是测试数据，必须自带回收）。
- 本轮顺带修掉**两条既有文档缺陷**（§4.4）——它们都是"上次整跑电池（b100）之后、本批之前"进入仓库的，
  再次印证"棘轮只在整跑时收紧"：增量轮不整跑电池，这类漂移就只能在下一个十轮被抓住。
- `endpcov` 基线按 ⑩ 同批重生成（106→106，无放松）；`deep` SKIP 基线由 `--update-skip-baseline-from=` 复证 32（原 32）。
- 前端产物未重建：本批 24 个文件在产物构建**之前**就已定稿，prettier/eslint 的 `--fix` 均未改写字节
  （`git diff --stat` 前后一致），四个浏览器入口的段首预检各自读到同一枚 `index-DdBPR_N_.js`（5,845,609 字节）。
