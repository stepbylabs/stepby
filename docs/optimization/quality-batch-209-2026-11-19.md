# 质量批次 b209 台账（2026-11-19）— setup 期 i18n 文案快照第三族根治（下一 new 守卫）

## 0 起点与三路深审裁决总览

- **起点**：b208 收口态（根仓 `dbb5a47` / axum `9b60c02` / vue `9bc8e88`），三仓 tracked 干净、
  无遗留半成品、gitlink 逐字符一致、无 stash。悬挂审计：vue 14 枚全在基线内、无新增不可达提交。
- **基线快照**：前端全量 vitest 292 文件/2829 测试绿、vue-tsc 类型债 0、cargo check EXIT=0、
  clippy 0 警告、EOL 门禁 EXIT=0——起点全绿，本轮为增量轮（距 b204 全量断面 5 轮）。
- **三路深审**（并行，主审逐条回码取证 + 对照实验复现后才立项，不采信 agent 描述）：

| 方向 | agent 报候选 | 主审裁决 |
|---|---|---|
| 后端 | 6 个高价值面候选 | **0 立项**——逐面回码确认已有守卫/谓词/闸保护，与 b205~b208 一致 |
| 前端 | 3 个 i18n 冻结（S1/S2/S3） | **3 项全立项**——主审回码确认是真缺陷、现有两守卫盲区（详见 §1） |
| 门禁 | 8 个假绿/假红候选（C1~C8） | **0 立项**——对照实验真实树 0 victim 或已有守卫或历史已裁定不改（详见 §4） |

- **立项总计**：3 项（全前端、同根因一族），1 个新守卫统一防漏。

---

## 1 前端 P2：setup 期立即求值容器的裸 `t()` 文案快照（第三族，3 处）

### 1.1 缺陷与触发链
`t('k')` 在 setup 期求值为**普通字符串快照**，不携带 locale 响应式依赖。`setLanguage`
（`i18n/index.ts:241` `writeLocale`）只改 `i18n.global.locale.value`，而 `AppMain.vue:14` 的
keep-alive key 是 `route.path`（不含 locale）⇒ 切语言后页面不重挂载 ⇒ 文案永久停在旧语言。

**与 b206 / b208 的边界**（同根因、不同族，三守卫互斥互补）：
- b206：`*Rules` 容器的 `message: t()`（`i18nRuleMessage.guard`）——本轮 `empty: t()` 非 message 键，不覆盖；
- b208：选项数组的 `label: t()`（`i18nOptionLabel.guard`）——本轮是普通对象属性 + 规则工厂实参，不覆盖；
- b209（本轮）：其它裸键 + 工厂实参里的 `t()`——新守卫 `i18nSetupMessage.guard`。

### 1.2 影响面（同类横向全量，3 处 3 文件）
| 文件:行 | 容器形态 | 渲染点 | 修复 |
|---|---|---|---|
| `message/template/index.vue:365` | `sampleVars: Record<string,string> = { userName: t(), content: t() }` | 模板预览 `renderPreview` 的 `{{var}}` 替换 | 改 `computed<Record<string,string>>(() => ({...}))`，消费处读 `.value` |
| `report/sub/index.vue:353` | `rules.receiveEmail: recipientRule(..., { empty: t() })` | 订阅表单收件人空值校验提示 | `empty: () => t()`（工具签名支持函数式） |
| `report/SubReportSection.vue:257` | `subRules.receiveEmail: recipientRule(..., { empty: t() })` | 内联订阅小节同项校验提示 | 同上 |

### 1.3 更好方案分析（≥2 方案对比）
- **方案 A（打补丁，否）**：逐处把 `t()` 改成惰性——但 `sampleVars` 是对象查表、`recipientRule.messages.empty`
  是公共工具入参签名，改函数式要动工具与全部调用方，零散且无防漏。
- **方案 B（推荐，落地）**：① `sampleVars` 用 `computed(() => ({...}))`（同仓 alert/report/observability 已验证的标准写法）；
  ② 公共工具 `recipientRule` 的 `empty` 类型收敛为 `RuleMessage = string | (() => string)`，validator 内惰性求值——
  **单一入口**改工具、两个调用方只改传参形态，string 形态向后兼容（守卫测试的命令式调用不变）。
  ③ 建通用守卫固化判据，防第三族再漏（b208 教训：守卫比人工全）。

### 1.4 守卫测试（更新测试脚本）
新增 `src/utils/i18nSetupMessage.guard.test.ts`，6 条：
①采集面自证（≥190 .vue）；②真树 0 违规；③合成坏形状（普通对象 + 工厂实参裸 t()）必抓；
④合成好形状（computed / 函数体内 / label / message / 函数式 empty）不误报；⑤刀口活性（每文件注入必被抓）；
⑥**运行时证据**——`recipientRule` 函数式 empty 切 en-US 后返回新文案（string 快照则相等，可证伪）。

**判据校准实证（b208 教训：守卫自身会误报，必须真树对照）**：首版探针抓 8 处，6 处（Breadcrumb homeItem /
OperPieWidget keyMap / server option / frontendError option / menu menu / 若干 ECharts name）经回码确认在
**函数体内**（每次调用重算、跟随 locale），判据升级为"抹白所有执行体（computed/function/箭头）后扫立即求值容器"，
误报全消，真树精确命中 3 处目标。`reactive({...})` 嵌套形态（report/sub）靠补判据 B（工厂实参）覆盖。

---

## 2 双向变异实证（项目铁律：可证伪）
把 3 处修复各自改回旧版（静态 sampleVars + 两处 `empty: t()`），守卫精确点名 4 处站点
（template sampleVars[object] + sub/subSection recipientRule[factory] + subSection subRules[object]），
`MUT_EXIT=1`；还原后守卫 6/6 绿 `RESTORE_EXIT=0`。证明修的是真缺陷、守卫是真刀口。

---

## 3 同类横向检索（全局铁律强制，四维度）

| 维度 | 检索键 | 命中点与逐点判定 |
|---|---|---|
| ①同一判据 | 裸 `t()` 属性值 | b206(message)/b208(label)/b209(其它键+工厂实参) 三守卫判据互斥；真树两两不误报（守卫④ 已验证好形状豁免）。已连带：新建 b209 守卫，未改另两守卫。 |
| ②同一入口 | `recipientRule` 公共工具 | 生产调用方 2 处（sub/subSection）全改函数式；工具签名收敛 `RuleMessage`，string 向后兼容（守卫测试 34/34 绿）。 |
| ③同一渲染分支 | 预览替换 / 表单校验提示 | 两种分支全覆盖（sampleVars + 2×empty）。 |
| ④共享工具调用方 | `emailRecipients` 导出函数 | 生产调用方仅 2 处（均改）；`recipientProblem`/`invalidRecipients` 未改签名不受影响，相关测试 34/34 绿。 |
| ①延伸扫描 | 其它工厂实参 `xxx: t()` | `ElLoading.service({text:t()})`（request.ts，下载函数内）、`ElMessageBox.confirm(...,{confirmButtonText:t()})`（pat，回调内）、CommandPalette category（computed 内）、各 dashboard ECharts name（buildOption 内）——回码确认全在执行体内、每次重算，**非缺陷**，不改。 |

**结论**：3 落地项同类点全扫，6 处疑似经回码判定为执行体内重算（不同），无遗留未修同类点。

---

## 4 三路深审不立项项（回码取证，避免虚报）

- **后端 6 面**：SCIM/域名/PAT/幂等/导入导出/定时任务等候选逐面回码确认已有守卫（租户谓词、
  write_guard、Semaphore、资源闸），与 b205~b208 判定一致，0 新增立项。
- **门禁 C1**（config_parity `parse_default_fns` 非贪婪 `\{(.*?)\}` 注释/字符串截断）：合成输入可构造假绿，
  但真实 settings.rs **0 victim**（对照实验：0 个 default 函数体含嵌套/提前闭合 `}`），属理论构造；
  修复需引入词法掩码，与 b207 F1 同族净收益为负——**不立项，挂账**。
- **门禁 C3**（e2e_assertion `neg_names` 文件级作用域串味）：deep-e2e `total >= 0` 的 `total` 来自
  `Number(j?.total ?? -1)` 确实可为 -1，是该机制**正确工作**的合法豁免，非假绿（strict 真实树 0 处）；
  按作用域收窄反而引入误报——**不立项**。
- **门禁 C2/C5~C8**：真实树 gate/strict 全 0（placeholder 0、pg_placeholder 0、iflet 0、flag discipline PASS、
  assertion strict 0），0 victim 或已有守卫；C4（pg_placeholder 行内 cfg 截断）b207 §5 已裁定"同入口不同语义、
  依赖截断副作用，改 prod_spans 反致假红"——**维持历史裁定不改**。

---

## 5 变化面验证（本轮增量，非第十轮）

| 验证项 | 结果 |
|---|---|
| 前端全量 vitest（新增守卫+改公共工具，按 b203 跑全量级联） | **293 文件/2835 测试全绿**，EXIT=0（基线 292/2829，+1 文件 +6 测试=新守卫） |
| vue-tsc | 类型债 0，EXIT=0 |
| eslint（5 个变化文件） | EXIT=0 |
| EOL 门禁 | EXIT=0（工作树/索引行尾全符合 .gitattributes） |
| git diff --check（三仓） | 0 空白错误 |
| cargo check（基线，未改 axum） | EXIT=0；clippy 0 警告 |
| 门禁真实树基线（深审期核验） | placeholder/pg_placeholder/iflet/assertion strict 全 0，flag discipline PASS |
| 悬挂审计 | 三仓无新增不可达提交，vue 14 枚全在基线内 |

- **全量门禁套件**：本轮增量、`未改任何门禁脚本/后端源码`（新守卫是前端 vitest 测试），按"每十轮全量"
  纪律（上次 b204 全量，本轮第 5 轮增量）不跑；受影响门禁已在深审期单独核验无回归。
- **浏览器断面**：无页面结构/交互流程变化（仅文案响应性与校验提示），属 b204 全量断面，不重跑。
- **错误/警告**：全项 0，无遗留。

---

## 6 提交与终态

- **子模块 vue**：`9973e50`（3 处修复 + 1 新守卫，4 改 1 新增；lint-staged 跑 eslint+prettier，
  commit 后守卫 28/28 复验绿）。
- **根仓 fix**：`bc5427f`（台账 + 悬挂基线 + gitlink→9973e50）。
- **子模块 axum**：本轮无源码改动，gitlink 保持 `9b60c02`。
- **工作区**：三仓 tracked 干净、gitlink 逐字符一致、无 stash；未跟踪 `_b*.stdout`/`_scratch`
  为门禁与验证过程日志，历史惯例不提交。
- **悬挂**：vue 提交留 WIP `866cb9f`——回查其 tree=`2d13986`、最终提交 tree=`410ee33`，diff 仅
  `i18nSetupMessage.guard.test.ts` 两处 prettier 折行（2+/7-、无语义变化），带证据写入 dispositions
  并 `--update-baseline` 归档（vue 14→15），复检 `red=[]`、无新增不可达提交。
