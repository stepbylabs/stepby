# 质量批次 b210 台账（2026-11-19）— i18n 文案工厂回调冻结第四族根治

## 0 起点与三路深审裁决总览

- **起点**：b209 收口态（根仓 `45c7d28` / axum `9b60c02` / vue `9973e50`），三仓 tracked 干净、
  悬挂 15 枚全在基线内无新增、gitlink 逐字符一致、无 stash。
- **基线快照**：vitest 293/2835 绿、cargo check 0、clippy 0 警告、vue-tsc 0 类型债、
  `cargo check --all-features`（otlp feature）EXIT=0、门禁真实树全绿、文档 111 把对账一致。起点全绿。
- **三路深审**（并行，主审逐条回码取证 + 真实树 victim 验证后才立项，不采信 agent 描述）：

| 方向 | agent 报候选 | 主审裁决 |
|---|---|---|
| 后端 | 9 个高价值面候选 | **0 立项**——逐面回码确认已有守卫/唯一约束/形状锁，与 b205~b209 一致 |
| 门禁 | 10 个审查面候选 | **0 立项**——对照实验真实树全 0 victim 或已有守卫/历史已裁定不改 |
| 前端 | 1 个 i18n 冻结新形态（F1） | **1 项 P2 立项**——主审回码 + 运行时对照实验确认真实 victim（详见 §1） |

- **立项总计**：1 项（前端 i18n 第四族），1 个新守卫 + 抹白单源导出。

---

## 1 前端 P2：文案工厂回调注入形态的 setup 期 i18n 冻结（第四族，4 处）

### 1.1 缺陷与触发链
表单构建器右侧属性面板 `tool/build/RightPanel.vue` 把选项文案下放到 `.ts` 纯工厂
（`rightPanelOptions.ts`），调用点写 `createXxx((key) => t(key))`。工厂在 setup 期**立即执行**，
`t(key)` 求值成普通字符串快照，无 locale 响应式依赖。`setLanguage` 只改 locale、
`AppMain` keep-alive key=`route.path` 不重挂载 ⇒ 切语言后：
- 「日期类型」下拉（`dateTypeOptions`/`dateRangeTypeOptions`）、「组件分组」标题（`tagList`）
  文案永久停在旧语言（同屏中英混杂）；
- 周格式串 `'YYYY 第 ww 周'`（`dateTimeFormat.week`）被写进生成的**表单配置**（`setTimeValue`），
  数据污染且切语言后仍带中文。

### 1.2 回码证据（4 处，全在 RightPanel.vue）
| 行 | 原写法 | 消费点 |
|---|---|---|
| 899 | `const dateTimeFormat = createDateTimeFormat((key) => t(key))` | `:1043/:1071` 写 value-format/format |
| 922 | `dateTypeOptions: createDateTypeOptions((key) => t(key))` | `dateOptions` computed 读 `.value` |
| 923 | `dateRangeTypeOptions: createDateRangeTypeOptions((key) => t(key))` | 同上 |
| 970 | `const tagList = ref(createTagList((key) => t(key)))` | 模板 `v-for` 分组标题 |

工厂定义在 `.ts`（`rightPanelOptions.ts:14/27/37/78`），注入 `t: (key)=>string` 回调，
体内 `t('build.rightPanel.*')` 在调用时求值——但调用点立即执行 ⇒ 冻结。

### 1.3 三守卫漏检（新形态的结构性原因）
b206(`message:t`)/b208(`label:t`)/b209(裸 `t:` + 工厂实参) 三守卫采集面**全是 `.vue`**，
且判据只认 `xxx: t(` 属性形态；本族文案在 `.ts` 工厂里、调用点是 `createXxx((key)=>t(key))`
回调形态，三个守卫全部盲。主审复刻三守卫判据扫描 RightPanel.vue 源码，全部 `NONE`。

### 1.4 主审对照实验（真实 vue-i18n 运行，不采信 agent 实验）
临时测试在 setup 期执行 `createDateTypeOptions(t)` + `createDateTimeFormat(t)`，切 en-US 后：
```
FROZEN options label: 日(date)      LIVE: Date (date)
FROZEN week format:   YYYY 第 ww 周  LIVE: YYYY Week ww
```
冻结快照停在中文、惰性写法跟随英文 ⇒ victim 真实、用户可见。双语键差异实证：
`zh-CN/tool.ts:746` vs `en-US/tool.ts:749`。

### 1.5 更好方案（≥2 方案对比）
- **方案 A（agent 首选，否）**：工厂内用 `useI18n()` + `computed`——破坏工厂纯函数性，且
  `dateTimeFormat`（普通对象索引）/`dateTypeOptions`（reactive+toRefs）/`tagList`（ref）三种消费
  形态各要改一遍，侵入大、易错。
- **方案 B（watch locale 重建）**：分散事实源、补丁式，与 `layout/index.vue` 已有 watch 重复。
- **方案 C（推荐，落地）**：**保留纯工厂**，调用点用 `computed(() => createXxx((key)=>t(key)))`
  包裹——与 b208/b209 的 `computed(() => ...)` 正解同构。Vue reactive 自动解包内嵌 computed，
  `toRefs` 与模板 `v-for` 消费点无需改；仅 `dateTimeFormat` 的 2 处索引加 `.value`。单一事实源、零新增纪律。

### 1.6 修复（4 处）
`dateTimeFormat` → `computed(...)` + `:1043/:1071` 加 `.value`；
`dateTypeOptions`/`dateRangeTypeOptions` → `computed(...)`（reactive 内自动解包）；
`tagList` → `computed(...)`（模板自动解包）。

---

## 2 新守卫 + 抹白单源（更新测试脚本）
- 新增 `src/utils/i18nFactoryTranslation.guard.test.ts`（12 条）：采集面扩展到 `src/**/*.ts + .vue`
  （三守卫此前只扫 .vue，这是本族逃逸的结构性原因）；判据 `create\w+(\s*(\w+)=>t\(` 立即求值形态，
  在抹白执行体后的视图上扫。含：采集面自证、真树 0 违规、合成坏形状必抓、好形状（computed/工厂定义/
  惰性 t()）不误报、**注释/字符串形态不误报**（本轮自曝固化）、刀口活性（逐文件注入）。
- **抹白单源**：把 b209 守卫的 `stripExecutableBodies` 导出，新守卫 import 复用——所有"执行体每次
  重算跟随 locale"的判据共用一把刀，避免两处正则漂移（AGENTS ㉘）。
- **守卫自曝两处修复**：① 守卫注释里写的工厂调用示例被当真代码 ⇒ 加注释掩码（行/块注释等长空格）；
  ② 注释里 literal `/* */` 提前闭合 JSDoc 致解析错误 ⇒ 改注释措辞；③ 字符串内的形态被扫 ⇒ 字符串
  内容也掩码；④ 刀口活性对 .ts 末尾注入时遇未闭合模板串状态机边界 ⇒ 改为注入文件开头。四处固化为反例夹具。

---

## 3 双向变异实证（项目铁律：可证伪）
把 4 处修复改回旧版（去掉 computed），守卫精确点名 4 处（RightPanel createDateTimeFormat/
createDateTypeOptions/createDateRangeTypeOptions/createTagList），`MUT_EXIT=1`；还原后 12/12 绿
`RESTORE_EXIT=0`。证明修的是真缺陷、守卫是真刀口，且注释/字符串掩码未引入假绿。

---

## 4 同类横向检索（全局铁律强制，四维度）

| 维度 | 检索键 | 命中点与逐点判定 |
|---|---|---|
| ①同一判据 | 回调注入 `=>t(` | 全树其它形态均为 `computed(()=>t())` / `()=>t()` 函数式（`modal.ts tipTitle`、各 dashboard staleHint、`useUnsavedChangesGuard(...,()=>t())`、规则 `message:()=>t()`）——惰性，**非缺陷**；立即求值工厂仅 4 处全修。 |
| ②同一入口 | 注入 `t` 参数的工厂 | `rightPanelOptions.ts` 4 个工厂定义（createDateTimeFormat/DateTypeOptions/DateRangeTypeOptions/TagList），调用方全在 RightPanel 4 处，全改。 |
| ③同一渲染分支 | 下拉选项/分组标题/周格式写入 | 三种分支全覆盖（dateTypeOptions/dateRangeTypeOptions/tagList/dateTimeFormat）。 |
| ④共享工具调用方 | `stripExecutableBodies` | 导出后两个调用方（b209 守卫 + 新守卫），b209 守卫随改动全绿（18/18 联合跑），无口径漂移。 |
| ①延伸 | 三守卫采集面 `.vue` only | 结构性原因已通过新守卫扩到 `.ts` 闭环；未改三守卫判据（不引入假红）。 |

**结论**：4 落地项同类点全扫，无遗留未修同类点。

---

## 5 三路深审不立项项（回码取证）

- **后端 9 面**（parse_menu_ids 三态 / domain+nav resolve_scope 三重门控 / report_dataset ensure_access /
  判重唯一索引 / scope_allows 形状锁 / 调度器 tenant_may_invoke / write_guard fail-closed+RAII /
  SharedStore trait / 字典复合唯一域）：逐面回码确认已有守卫或已裁决禁重开面，0 立项。
- **门禁 10 面**（prod_face 花括号配对 / iflet 行首锚点 / sensitive_route 437 路由 0 缺口 /
  placeholder 成员 crate 0 victim / pg_placeholder / e2e_flag_discipline / view_reachability /
  db_state_audit / dataset-window NaN（真实数据可解析）/ run-gates 80 自检）：对照实验全 0 victim
  或已有守卫，0 立项；b209 挂账/裁定项全部未重开。
- **cargo check --all-features**：otlp feature 真实编译 EXIT=0，无 feature 组合编译缺口。

---

## 6 变化面验证（本轮增量，非第十轮）

| 验证项 | 结果 |
|---|---|
| 全量 vitest（改共享抹白函数，按 b203 跑全量级联） | **294 文件/2847 测试全绿**，EXIT=0（基线 293/2835，+1 文件+12 测试=新守卫） |
| vue-tsc（reactive+computed 类型推断关键验证） | 类型债 0，EXIT=0 |
| eslint（3 变化文件） | EXIT=0 |
| EOL / git diff --check | 全绿 |
| cargo check / clippy / --all-features（基线，未改 axum） | 全 EXIT=0，0 警告 |
| 门禁真实树（深审期核验） | assertscan 0 / iflet 0 / placeholder 0 / EOL OK |
| 悬挂审计 | 15 枚全在基线内、无新增；gitlink 一致 |

- **全量门禁套件**：本轮增量、未改门禁脚本/后端源码，按"每十轮全量"纪律（上次 b204 全量，
  本轮第 6 轮增量）不跑。
- **浏览器断面**：仅文案响应性 + 周格式串来源改动，无页面结构/交互流程变化，属 b204 断面不重跑。
- **错误/警告**：全项 0，无遗留。

---

## 7 提交与终态

- **子模块 vue**：`968c7e7`（4 处修复 + 1 新守卫 + 导出抹白函数；lint-staged 跑 eslint+prettier，
  commit 后守卫 18/18 复验绿）。
- **根仓 fix**：`0e7f88c`（台账 + 悬挂基线 + gitlink→968c7e7）。
- **子模块 axum**：本轮无源码改动，gitlink 保持 `9b60c02`。
- **工作区**：三仓 tracked 干净、gitlink 逐字符一致、无 stash；未跟踪 `_b*.stdout`/`_scratch`
  为门禁与验证过程日志，历史惯例不提交。
- **悬挂**：vue 提交留 WIP `2e3b2ca`——回查其 tree=`32765dc`、最终提交 tree=`d504e9b`，diff 仅
  `i18nFactoryTranslation.guard.test.ts` 的 maskComments 内单行 if/while 被 prettier 展开（17+/4-、
  无语义变化），带证据写入 dispositions 并 `--update-baseline` 归档（vue 15→16），复检 red=[]、无新增不可达提交。
