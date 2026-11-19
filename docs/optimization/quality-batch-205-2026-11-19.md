# 质量批次 b205 台账（2026-11-19）— 门禁注释刀口单源化根治 + 跨组件 disclosure a11y 收口

> **起点**：b204 完整收口（根仓 281a062 / axum 9b60c02 / vue ae5b451），三仓 tracked 干净、
> 无 stash。悬挂审计 `red=[]`、EXIT=0（vue 11 枚 WIP 全在基线 dispositions 内）；`git fsck`
> 另见 8 枚不可达 **blob**（历史台账 / AGENTS.md 旧版本：`b151`/`b154`/`b201` 文档与 AGENTS 快照），
> 非 commit、不在 `dangling_audit.py` 审查范围（它只审不可达 commit），逐枚回查无独有代码内容，
> 不归档（归档只对 commit，`git gc --prune` 属不可逆人工裁定，不执行）。
>
> **起点门禁基线**：111 把，关键 subset（assertscan / flag / dang / run-gates selftest）全 PASS；
> `assertscan` 真树 total=0。b204 刚做完第十轮全量断面（全绿），本轮按节奏为**增量轮**
> （只测变化面 / 优化增强 / 新功能 / 受影响点），全量排在下一轮第十轮边界；因改动了共享扫描
> 刀口（lib.js_comment）与 a11y 守卫判据，按 b203 教训仍跑**前端全量 vitest**验证级联。
>
> **方案分析纪律**：三路深审并行只读，主审逐条回码取证不采信描述；每条立项先做对照实验确认
> "当前可构造假绿/真实缺口"，再选更优方案落地；落地项必带可证伪测试 + 双向变异实证 +
> 级联收口（同类正则/入口/渲染分支全仓扫净）。

## 0 三路深审裁决总览

| 来源 | 结论 | 依据 |
|---|---|---|
| 门禁 agent | **1 个 P2 立项**（F6 挂账复核成立） | `e2e_assertion_scan` 的"可为负名字"例外集把行尾注释误当赋值语义，`ge-zero` 恒真断言在采集层逃逸，`--strict`/`--baseline` 两道下游闸全绿（彻底 fail-open）；对照实验 clean=1 / poison=0 复现 |
| 前端 agent | **1 个 P2 立项** | `RightToolbar` 搜索显隐切换按钮缺 `:aria-expanded`（b204 函数式 toggle 同族跨组件逃逸，37 视图共用） |
| 后端 agent | 无新增立项（P1/P2 均 0） | 18 个高价值面逐条回码证伪；5 项历轮挂账（rules_for_roles 谓词 / 匿名化 count / SCIM 撞键 / 免打扰时区 / 分片 complete）复核维持挂账 |

**主审独立取证**：门禁 F6 用 `python -B` 内存探针复现 clean=1 / poison=0；前端 P2-1 回码确认
`RightToolbar` 的 `toggleSearch` 名不含 b204 白名单关键词、受控区 `v-show` 在 37 个父视图而非本
SFC，两重逃逸成立。两条立项均先证伪"已被覆盖"才立项。

## 1 门禁 F6：行尾注释给"可为负"例外集开后门 —— 抽注释刀口单一事实源根治

### 1.1 根因（回码取证 + 对照实验）

- `e2e_assertion_scan.py::_negative_capable_names` 收集"取值可为 -1"的变量名，让 `n >= 0`
  这类可假判据不被误报成恒真（b79 订正）。
- 立据是"按同一文件内的赋值来源收集"，但旧实现的 `code_only` 只过滤 **纯注释行**
  （行首 `//` / `*`），**行尾注释残留**；`RE_DECL_START` 的 `(.*)$` 把行尾注释一并吞进 rhs，
  `RE_NEG_MARKER.search(rhs)` 在注释文字里匹配到 `findIndex(` / `indexOf(` / `default: -1`，
  于是 `const n = 3; // findIndex 找不到时返回 -1` 里的 `n` 被误登记成"可为负"。
- 后果：`record(1,'x', n >= 0, …)` 恒真断言在**采集层**消失，`--strict` 与 `--baseline`
  两道下游闸面对的 finding 总数为 0，无从察觉——是彻底 fail-open，非"报了被洗白"。
- 对照实验（修前）：`clean`（无注释）ge-zero=1（正确报红）、`poison`（带行尾 findIndex 注释）
  ge-zero=0（逃逸）。触发门槛低：开发者写说明性行尾注释是正常习惯，无需恶意构造。当前真树
  0 触发是"恰好没有这种注释"，不是判据正确——与 b204 对 F5 的处理同理，复核后立项。

### 1.2 方案取舍（是否有更优方案）

- **方案 A（补丁）**：在 `RE_NEG_MARKER` 前对 rhs 做 `re.sub(r'//.*$','',rhs)`。否决：`//` 可能
  在字符串字面量里（`prod_face.py:390` 踩过 `split("//")[0]` 的坑），`/* */` 块注释、`: -1`
  形态要分别处理，补丁越贴越多，且会造第四份注释刀口副本。
- **方案 B（采纳）**：抽 `scripts/lib/js_comment.py::strip_js_comments_keep_lines` 单一事实源
  （基于 `e2e_flag_discipline.py` 已有的、正确处理字符串字面量内 `//` 的纯函数），两把门禁
  import。`e2e_assertion_scan` 在 `scan_text` 入口对**原始全文一次剥注释**得到 `code_only`，
  `_negative_capable_names` 直接消费代码视图（rhs 多行续行拼接后不再二次剥）。
- **关键取舍**：剥注释必须在调用方对原始全文做一次，不能在 `_negative_capable_names` 内对
  已过滤的 `code_only` 再剥一次——**双重剥注释会打乱块注释状态机**，把真哨兵行
  `total: Number(j?.total ?? -1)` 一起吞掉，导致 `deep-e2e.mjs:9924` 由豁免变误报（本轮实测
  抓出并修正，见 §1.4）。

### 1.3 落地

- 新建 `scripts/lib/js_comment.py`：纯函数剥注释（保行/行结构、字符串内 `//` 不误伤、转义正确、
  同行/跨行块注释），内置 selftest 9 双向夹具 + 1 活性正控。
- `scripts/e2e_assertion_scan.py`：import 公共库；`scan_text` 用 `strip_js_comments_keep_lines(text)`
  构造 `code_only`（替换旧的"按行过滤 // 与 * 开头"）；`_negative_capable_names` 去掉二次剥；
  selftest 加 F6 六组夹具（行尾 findIndex / indexOf / default:-1 / 无注释正控 / 真哨兵带注释仍豁免 /
  跨行块注释）。
- `scripts/e2e_flag_discipline.py`：删除本地逐字符相同的 `_strip_js_comments_keep_lines` 实现，
  改为 `from lib.js_comment import … as _strip_js_comments_keep_lines`（兼容原调用点），消除第二份副本。

### 1.4 可证伪 + 同类横向检索

- **对照实验（修后）**：clean=1 / poison=1（行尾注释不再逃逸）/ 真 findIndex 哨兵=0（仍豁免）/
  对象成员 `?? -1` 哨兵=0。
- **双向变异实证**：临时把 `code_only` 改回旧的按行过滤（含行尾注释）→ selftest 里 3 条 F6 夹具
  精确变红（"应为 1，实得 0"，EXIT=1）；还原 → 绿。
- **回归实证**：中途曾把双重剥注释写进函数内部，真树 `deep-e2e.mjs:9924` 由 0 变 1（误报）；
  经 `RE_NEG_SOURCE_MEMBER` 视图对比定位为"块注释状态机被两次处理打乱"，改为调用方一次剥后消失，
  真树 total 回到 0。
- **同类横向检索（四维度）**：
  - ① 同一判据（注释过滤）：全仓扫 `startswith("//")`/`startswith("*")` 命中 5 处门禁。
    `config_parity_scan:286`、`placeholder_flag_scan:162`、`recovery_gap:356`、`run-gates:507` 的
    注释过滤方向为"增加命中/判 FATAL"，不构造例外集，F6 后门方向不同⇒不同类，不动。
  - ② 同一入口（剥注释工具）：`e2e_flag_discipline` 的本地实现已收敛到 lib（本次连带修复）；
    `dialect_audit.strip_comments` 是 SQL 注释且等长空格保列号、`placeholder_flag_scan.strip_comment_line`
    连字符串内容替换 `<str>` 哨兵——两者契约与 JS 截断保行不同⇒不同类，强行合并破坏其列号/哨兵，不动。
  - ③ 同一渲染分支：无（门禁为文本判据，无 UI 分支）。
  - ④ 共享工具调用方：`lib.js_comment` 两个调用方（assertscan / flag）selftest + 真树 gate 全跑；
    门禁清单 `--selftest` 76 条、`--count`=111 不变。

## 2 前端 P2-1：RightToolbar 搜索显隐缺 aria-expanded（b204 同族跨组件逃逸）

### 2.1 根因（回码取证）

- `src/components/RightToolbar/index.vue:12-17` 搜索按钮带动作三元 `:aria-label`（hideSearch/
  showSearch）+ `@click="toggleSearch()"`，但无 `:aria-expanded`。读屏用户听得到动作名，却拿不到
  disclosure 状态（WAI-ARIA 要求）；37 个视图共用该组件。
- b204 的 `a11yAriaExpanded` 函数式判据三件齐备才认 disclosure：①处理器名匹配
  `expand|collaps|visible|show|hide`（`toggleSearch` 的 `Search` 不在内）；②aria-label 状态三元；
  ③模板里 `v-show`/`v-if` 由该状态控制。RightToolbar ①和③都落空——③的受控区 `v-show="showSearch"`
  在 37 个父视图，本 SFC 只有 `emit('update:showSearch')`。两重逃逸⇒守卫全绿是假绿。

### 2.2 方案取舍

- **方案 A（最小）**：按钮加 `:aria-expanded="showSearch"`（1 行）。采用。
- **方案 B（完整 disclosure）**：另加 `aria-controls` 指向父组件搜索区，需改 37 个父视图传 id——
  收益边际（`aria-expanded` 才是状态核心；b204 已修 5 处也只补 `aria-expanded`）。否决。
- **方案 C（守卫补强，必须随 A）**：`DISCLOSURE_HANDLER_RE` 加 `search`；新增第二受控形态
  `propDeclaresState(src, state)`——状态名在本 SFC `defineProps({...})` 里声明即认定"受控区在父组件"
  （用括号平衡取 defineProps 对象体，兼容单行/多行）。仅在"处理器语义命中 + aria-label 状态三元"
  两件已成立时才调用，故 `toggleTheme`/`toggleEditing` 等无状态三元的普通开关不误报。采用。

### 2.3 落地

- `RightToolbar/index.vue`：搜索按钮加 `:aria-expanded="showSearch"`。
- `a11yAriaExpanded.guard.test.ts`：正则加 `search`；`propDeclaresState` 纯函数；函数式判据第③件
  改为 `stateControlsRegion(...) || propDeclaresState(...)`；bad 夹具加"跨组件 toggleSearch 缺
  aria-expanded"、good 夹具加"已声明"与"prop 但非 disclosure 处理器不进面"。

### 2.4 可证伪 + 同类横向检索

- **双向变异实证 1**：临时移除组件 `:aria-expanded` → 真实树守卫精确点名
  `components/RightToolbar/index.vue:12 缺 :aria-expanded="showSearch"`（EXIT=1）；还原绿。
- **双向变异实证 2**：临时移除守卫的 `propDeclaresState` 分支 → 合成夹具"跨组件 toggleSearch 缺
  aria-expanded"变红（EXIT=1），证明新判据是活性判据非空转；还原绿。
- **同类横向检索（四维度）**：
  - ① 同一判据：`DISCLOSURE_HANDLER_RE` 加 `search` 后全仓 `@click="toggleSearch"` 仅 RightToolbar
    一处（`grep` 实证），无第二漏网。
  - ② 同一入口：`emits('update:')` 组件全仓仅 RightToolbar 一处；其余跨组件 v-model 组件无
    aria-label 状态三元 ⇒ 不进面。
  - ③ 同一渲染分支：`aria-expanded` 现有组件 10 个（CommandPalette / Hamburger / HeaderSearch /
    TaskProgress / TreePanel / ai·panel / dashboard / login / frontendError / JobStatsPanel）逐一确认
    已声明；RightToolbar 为唯一缺漏，已补。
  - ④ 共享工具调用方：改了 `scanDisclosureStates` 判据，全量 vitest 290 文件 / 2819 测试绿（级联验证）。

## 3 预存问题一并修复：windowOpenNoopener.guard.test.ts 类型债

- vue-tsc 报 `error TS2554: Expected 1 arguments, but got 2`（b204 `ae5b451` 留下的类型债，
  b204 台账称"类型债持平 0"实为漏检）：`expect(withoutClear).not.toBe(hit!.src, '消息')` 把消息
  错传给 `toBe`（只收 1 参）。
- 修：消息移到 `expect` 第二参（`expect(withoutClear, '消息').not.toBe(hit!.src)`，vitest 支持）。
- 全仓扫 `toBe(..., '消息')` 仅此一处（另一命中 `useGlobalHotkeys:274` 是字符串内逗号误匹配）。
- 验证：vue-tsc EXIT=0（类型债 1→0），该文件定向测试 + 全量 vitest 绿。

## 4 判定不落地 / 挂账

- 后端 5 项（rules_for_roles 谓词 / 匿名化 count / SCIM 撞键 / 免打扰时区 / 分片 complete）经深审
  逐条回码复核，均维持挂账不升格（详见后端审计报告 §3.2–3.5）。
- 门禁 F3（BOM 失配残留）：b203 已修三处并加回归锁，scripts 侧无 BOM 敏感行首锚点，0 触发面，
  维持挂账。
- `git gc --prune` 不可逆人工裁定，不执行；8 枚不可达 blob 为历史文档旧版本，不归档。

## 5 变化面验证（本轮增量，每十轮全量）

| 判据 | 读数 |
|---|---|
| 门禁 F6 对照 | clean=1 / poison=1 / 真哨兵=0 / 对象哨兵=0 |
| 门禁 F6 双向变异 | 回退剥注释 → 3 条夹具精确变红 EXIT=1，还原绿 |
| 三把门禁 selftest | js_comment 9+1 / assertscan（含 6 F6 夹具）/ flag 12 组双向 全 PASS |
| assertscan strict 真树 / flag gate 真树 / dang | 全 EXIT=0；assertscan total=0；dang red=[] |
| 门禁清单 | `--selftest` 76 条双向 PASS、`--count`=111（未新增把数） |
| 前端定向 | a11yAriaExpanded 8/8 + windowOpenNoopener 6/6 = 14/14 |
| 前端全量 vitest | 290 文件 / 2819 测试全绿（共享扫描刀口 + 守卫判据变更，按 b203 跑全量级联） |
| vue-tsc | EXIT=0（类型债 1→0，预存 TS2554 已修） |
| CRLF | 改动文件 Python 字节级检查 CRLF=0（符合 .gitattributes eol=lf） |

> 浏览器断面（main/deep/a11y/actgate）本轮不跑：仅改门禁文本判据 + 一个组件 ARIA 属性 +
> 一处测试类型债，无页面可见行为/可访问名变化（`git diff` 可证），全量断面属 b204（全绿），
> 按十轮节奏排在下一轮边界。改动不涉及 Rust，后端 cargo/libtest 未跑并如实登记。

## 6 提交与终态

- **提交**：stepby-vue **`1d54237`**（3 文件 +61−4：RightToolbar aria-expanded + 跨组件 disclosure
  判据与夹具 + windowOpenNoopener 类型债；lint-staged eslint+prettier 已跑，post-commit 定向
  14/14 + vue-tsc EXIT=0 复验）；stepby-axum 无改动；根仓 fix **`4d6c775`**（2 py + 新 lib
  `js_comment.py` + 悬挂 baseline + gitlink→1d54237）、docs（本台账）单独提交。
- **门禁数**：111 把不变（本轮未新增门禁把数；新 `lib/js_comment.py` 作为被两把门禁 import 的库，
  判据经两个调用方 selftest 覆盖，与 b204 `lib/sensitive_tiers.py` 同类处理，不单列为门禁把）。
- **悬挂**：提交 vue 时 lint-staged 留 1 枚 WIP `950ff6f`（父 ae5b451）。回查其与最终提交 1d54237
  唯一差异是 `.test(propsBlock)` 调用的三行→单行 prettier 折行（1+/3-），逐字核对无独有内容丢失。
  带证据写入 `dangling-audit-baseline.json::dispositions`（vue WIP 11→12 枚），`--update-baseline`
  归档成功（归档引用覆盖 137 枚），复检 red=[]。
- **三仓干净**：提交后 vue / axum 工作区干净；根仓 gitlink 指向 vue `1d54237`，`git ls-tree` 核验一致。
  8 枚不可达 blob（历史文档旧版本）非 commit、不在 dang 审计范围，无独有代码内容，不归档。
