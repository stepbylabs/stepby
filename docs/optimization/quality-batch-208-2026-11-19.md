# 质量批次 b208 台账（2026-11-19）— i18n 选项 label 冻结全仓收口 + 门禁末字段/正则字面量假绿根治

## 0 起点与三路深审裁决总览

- **起点**：b207 收口态（根仓 `8ffcdbe` / axum `9b60c02` / vue `db10803`），三仓干净、
  无遗留半成品、gitlink 一致、无 stash。上轮登记的 F1 残留风险（js_comment 跨行字符串状态）
  列为本轮"更好方案分析"专项。
- **三路深审**（并行，主审逐条回码取证 + 对照实验复现后才立项，不采信描述）：

| 方向 | 结论 | 核心证据 |
|---|---|---|
| 后端 | 0 立项 | 全局搜索/域名/PAT/幂等/SCIM 批删等 8 面回码证伪，与 b205~b207 一致 |
| 前端 | 1 个 P2 立项 | 选项数组 `label: t()` setup 期冻结，切语言中英混杂；项目自身 useTableColumns P2a 先例 |
| 门禁 | 2 个 P2 立项 + F1 分析 | placeholder 末字段无尾逗号漏检、assertscan 正则字面量切碎断言；F1 判"不值得修" |

- **立项总计**：3 项（前端 1 + 门禁 2），全部主审独立复现后落地。

---

## 1 前端 P2：选项数组 `label: t()` setup 期冻结（全仓 8 处）

### 1.1 缺陷与触发链
`const xxxOptions = [{ label: t('k') }]` 在 setup 期求值成**普通字符串快照**，数组不是 computed；
`setLanguage`（`i18n/index.ts:241` writeLocale）只改 locale，而 `AppMain.vue:14` 的 keep-alive key
是 `route.path`（不含 locale）⇒ 页面不重挂载 ⇒ 表头/表单 label 跟随新语言，选项 label 停在旧语言
（同屏中英混杂，用户可见）。

**同仓铁证**：`useTableColumns.ts:21-23` 的 P2a 修复明确记载"页面 label 若为 setup 时 `t()` 快照，
切语言后不更新"，并造 `bindLabels` 随 locale 重算——但只补了表格列一条路径，选项数组是漏网同类。

**与 b206 的边界**：b206 guard（`i18nRuleMessage.guard.test.ts`）只扫 `*Rules` 容器 + `message: t(`，
本项是普通选项数组 + `label: t(`，判据/容器名/渲染分支均不同，不重复。

### 1.2 影响面（同类横向全量，8 处 7 文件）
| 文件:行 | 声明 | 渲染点 |
|---|---|---|
| `message/channel/index.vue:286` | `channelTypeOptions`（5 label） | DictTag + el-option |
| `message/log/index.vue:288,295` | `channelTypeOptions` / `logStatusOptions`（各 3） | DictTag + el-option |
| `message/template/index.vue:341` | `channelTypeOptions`（3） | DictTag |
| `monitor/operlog/index.vue:717` | `exportColumns`（11） | ExportDialog 勾选框 label |
| `tool/build/CodeTypeDialog.vue:84` | `typeOptions`（`ref`，2） | el-radio-button `{{ item.label }}` |
| `tool/build/TreeNodeDialog.vue:107` | `dataTypeOptions`（`ref<any[]>`，2） | el-option v-for |
| `system/dict/data.vue:304` | `listClassOptions`（`ref<[]>`，6） | el-option v-for |

**手工扫描漏网、守卫补出**：`TreeNodeDialog`（`ref<any[]>` 带类型参数形态）由新守卫抓出。

### 1.3 修复
全部改为 `computed(() => [...])` / `computed<T>(() => [...])`——computed 每次重算 `t()` 天然跟随 locale。
同仓 `alert/index.vue`(metricOptions)、`report/index.vue`(reportTypeOptions)、`observability/index.vue`、
`DataScopeDialog.vue` 早已用此写法，是项目已验证的标准方案。
**边界核实**：`operlog.exportColumns` 改 computed 安全——ExportDialog 只按 `col.field` 读、勾选态由
其独立 `selectedFields` 持有（每次开窗 reset），重算不丢勾选（与同文件 `columns` 必须保持 ref 的情形不同）。

### 1.4 守卫测试（更新测试脚本）
新增 `src/utils/i18nOptionLabel.guard.test.ts`：判据锚定"setup 顶层静态数组（含 ref/reactive/带类型 ref）
的 `label: t(`"，豁免 computed / 函数内 / template / Rules 容器。5 条测试：
①采集面自证（≥190 .vue）；②真树 0 违规；③合成坏形状（4 种）必抓；④合成好形状（含 computed 体内
局部数组不误报）不报；⑤刀口活性（每个文件注入违规必被抓）。
**误报修正实证**：首版 decl 正则误抓 `workbench/index.vue` 的 `shortcuts = computed(() => { const list = [...] })`
体内局部数组；新增 `blankComputedBodies` 把 computed 整体抹白后再扫，误报消除并固化反例夹具。

---

## 2 门禁 P2-1：placeholder 末字段无尾逗号漏检

- **文件**：`scripts/placeholder_flag_scan.py` 的 `R2`/`R3_VALUE` 正则。
- **缺陷**：`R2` 强制 `(true|false)\s*,`、`R3_VALUE` 强制 `:\s*(false|...)\s*,`。Rust 结构体字面量
  **末字段允许省略尾逗号**，此类占位能力位整类逃逸。主审复现：`totp_enabled: false,`（有逗号）命中 R2，
  `totp_enabled: false`（末字段无逗号）漏检；R3 自曝注释 + 末字段无逗号同样漏。
- **修复**：改边界前瞻 `(?=\s*[,}\]\n]|$)` 替代强制逗号；`false` 用 `\b` 防 `falsehood` 前缀误收；
  空串 `""` 以非单词字符结尾故用纯前瞻（`_LIT`）。`R1` 独立正则不受影响。
- **验证**：selftest 22 条双向全过（含 3 条新增：末字段无逗号必抓 / 有逗号仍抓+前缀不误收 /
  R3 末字段无逗号必抓），`--gate` 真实树 435 文件 0 违规、EXIT=0。
- **双向变异实证**：修复版末字段无逗号命中 `['R2']`，旧正则 `[]`。

---

## 3 门禁 P2-2：assertscan `_call_args` 正则字面量切碎断言

- **文件**：`scripts/e2e_assertion_scan.py` 的 `_call_args`，新增辅助 `_regex_can_start`。
- **缺陷**：`_call_args` 只对 `"'\`` 做字符串跳过，正则字面量 `/.../` 内的 `,` `)` 参与顶层
  深度计数，把判据实参切碎。主审复现（对比 HEAD 旧版）：
  - 旧版：`record(1,'t', /a,b/.test(s) >= 0, 'x')` → args=`['1',"'t'",' /a','b/.test(s) >= 0',...]`，
    judge=`' /a'`，ge-zero=0（**真恒真断言永久假绿**）。
  - `/a)b/` 含右括号时更早返回，同样逃逸。
- **修复**：`_call_args` 加正则字面量跳过分支——仅当 `/` 处于"表达式开始位"（前驱为
  `(,=:!?&|{;[+` 或 `return/case/throw` 等关键字）且同行能找到闭合 `/` 时跳过（字符类 `[...]`
  内 `/` 不算闭合，跳过 flag 后缀）；保守策略：宁可少跳（退回旧行为）不可多跳（误吞真代码）。
  用空格占位保长度避免实参错位。
- **反向对照**：除号 `total / count >= 0` 前驱是标识符 → 判为除号不跳过，判据完整保留。
- **验证**：selftest 全过（含 3 条新增：正则含逗号/右括号必抓 + 除号不误跳），真实树 strict
  门禁基线 0→当前 0（无假红），EXIT=0。
- **同类横向**：`_call_args` 被 literal-true / ge-zero / check 判据共用，修复对全部调用方生效；
  真实树 23 个目标文件复扫无新命中。

---

## 4 F1 残留风险更好方案分析（本轮专项，结论：不值得修）

上轮 b207 回退的 F1（js_comment 每行重置 quote → 跨行模板串续行被当声明 → 合成假绿），本轮深审
系统探针 5 种方案（不改磁盘文件，真实树 23 目标文件 + 148 个 mjs 对照）：

| 方案 | 合成假绿 | 真实树对照 | 判定 |
|---|---|---|---|
| b207 掩码共享器 | 修复 | 0→2 假红 | 已回退 |
| A-v1 反引号奇偶+行内引号 | 修复 | 0→2 假红（模板续行裸引号粘住闭合反引号） | 证伪放弃 |
| J 跨度正则标记 | 修复 | 0→1 假红，误删 17 真名 | 证伪放弃 |
| A-v2 仅 neg_names 栈式词法 | 修复 | 0 假红、neg_names 差异 0 | 真树通过但有潜在面 |
| A-v3 = v2 + 正则字面量跳过 | 修复 | 0 假红、差异 0、对抗输入 OK | 真树通过但启发式 |

**结论：不值得修（维持回退状态）**。理由：① 148 个 mjs 无"跨行模板续行伪声明"真实 victim，
合成假绿是纯理论构造（该形态运行期 `hit` 未定义会直接崩，非静默假绿）；② 唯一不引入假红的 v3
等于在门禁内嵌带正则字面量启发的 JS 词法器（约 70 行），其前驱字符启发式仍有 `)/`、除号、`??`、
跨关键字等未穷尽边界，本质是**把已证伪的 b207 假红面换入口重新引入**；③ 净收益为负，违反
"修一处不得引入新假红面"纪律。若日后坚持修，唯一可辩护形态是 v3 局部化（只改
`_negative_capable_names`，不碰 js_comment/e2e_flag_discipline）且正则识别须是真词法。

---

## 5 同类横向检索（全局铁律强制，一处修必连带）

| 修复项 | 检索键 | 四维度命中点与逐点判定 |
|---|---|---|
| 前端 label 冻结 | `label: t(` + setup 顶层数组 | ①同一判据：普通数组/ref/reactive/带类型 ref 全覆盖（守卫③）；②同一入口：8 处渲染点全改 computed，function 内/workbench computed 体经回码判定不同故不改；③渲染分支：DictTag/el-option/el-radio-button/ExportDialog 四种全覆盖；④共享工具：新守卫与 i18nRuleMessage.guard 判据不重叠、不误报（守卫④）。 |
| 门禁 R2/R3 尾逗号 | `R2` / `R3_VALUE` 正则 | ①同一判据：R2/R3 两正则同改，R1 用独立正则不受影响（⑤正控）；②同一入口：scan_text 唯一入口；③渲染分支：N/A；④共享工具：正则仅本脚本用。 |
| 门禁 _call_args 正则 | `_call_args` / 正则字面量 | ①同一判据：literal-true/ge-zero/check 三判据共用 _call_args，一次修复全覆盖；②同一入口：三处调用点均经真实树 strict 验证；③渲染分支：N/A；④共享工具：_regex_can_start 为新增辅助无其它调用方。 |
| F1（不落地） | strip_js_comments 调用方 | 5 方案真树对照全部记录（§4），真实树无 victim，维持回退，无遗留未修同类点。 |

**结论**：三落地项同类点全扫；两处疑似误报（workbench list、函数名 list）经回码判定不同；F1 有完整方案
对照账，非漏改。

---

## 6 变化面验证（本轮增量，非第十轮）

- **门禁子集**（本轮改动 2 把 × synth/gate 共 4）：placeholder/placeholderbg/assertscan/assertscansynth
  全 PASS（4/4）。
- **EOL gate**：PASS（eolsynth/eolcheck）；改动 .py 与 .vue 在 git 层均为 LF（`git diff --check` 干净，
  新增行含 CR 数 0）。
- **vue-tsc**：EXIT=0（两轮：7 处 computed 改动后 + TreeNodeDialog 追加修复后，均 0 类型债）。
- **前端全量 vitest**（改 7 个 .vue + 新增守卫，按同类横向纪律跑全量级联）：
  **292 文件 / 2829 测试全绿**，EXIT=0（较 b206 的 291/2824 增 1 文件 5 测试 = 新守卫）。
- **后端 cargo**：本轮未改 axum 源码，不重跑。
- **全量门禁套件**：本轮为增量轮且未改共享工具的通用语义（R2/R3 是本脚本私有正则、_call_args 是本
  脚本私有函数），按"每十轮全量"纪律不在本轮跑；受影响门禁已单独验证无回归。
- **悬挂提交**：三仓审计无新增不可达提交（vue 13 枚均历史归档 WIP，全在基线内），无需合并；无 stash。

---

## 7 提交与终态

- **子模块 vue**：`9bc8e88`（7 文件 8 处修复 + 新守卫；lint-staged 跑 eslint+prettier 后复验守卫
  5/5、computed 写法完好，diff 干净无无关重排）。
- **根仓 fix**：`2ea84ef`（两门禁脚本 + gitlink→9bc8e88）。
- **根仓 docs**：台账 + 悬挂基线提交。
- **子模块 axum**：本轮无源码改动，gitlink 保持 `9b60c02`。
- **工作区**：三仓 tracked 干净、无 stash；未跟踪 `_b*.stdout` 为门禁过程日志，历史惯例不提交。
- **悬挂**：vue `9bc8e88` 提交时 lint-staged 留 WIP `56ce4e4`——回查其 tree 与最终 HEAD tree 逐字符
  相同（`aeb2720`）、diff 零输出，带证据写入 dispositions 并 `--update-baseline` 归档（vue 13→14），
  复检 red=[]。
