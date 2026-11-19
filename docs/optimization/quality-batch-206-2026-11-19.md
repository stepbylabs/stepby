# 质量批次 b206 台账（2026-11-19）— 门禁扫描面按事实派生根治 + i18n 校验消息冻结全仓收口

> **起点**：b205 收口态（根仓 41794f3 / axum 9b60c02 / vue 1d54237），三仓 tracked 干净、
> 无 stash。悬挂审计 red=[]（vue 12 枚 WIP 全在基线 dispositions 内，归档引用覆盖 137 枚）。
> 本轮起点带**未提交的 b206 半成品**：`scripts/run-gates.py` 的 `derived_face_dirs` 与 vue 7 文件
> + 新守卫测试（i18n 冻结消息首版判据），均为上一会话中断点，本轮先核验其可证伪性再收口。
>
> **增量轮**（b204 已做第十轮全量断面；本轮按节奏只测变化面/增强/受影响处）。但改动了共享
> 扫描刀口（`run-gates.py::selftest_face` 与 `i18nRuleMessage.guard.test.ts::scanFrozenRuleMessages`），
> 按 b203 教训对前端跑**全量 vitest**验证级联；门禁本体跑 `--selftest` 全双向 + 关键把定向。
>
> **方案分析纪律**：三路深审并行只读，主审逐条回码取证不采信描述；每条候选先做对照实验/
> 合成探针确认"当前可构造假绿或真实缺口"，再选更优方案；落地项必带可证伪测试 + 双向变异
> 实证 + 同类横向检索（同一判据/入口/渲染分支/共享工具调用方全仓扫净）。

## 0 三路深审裁决总览

| 来源 | 结论 | 依据 |
|---|---|---|
| 门禁 agent | **2 个 P1 成立**（派生面白名单盲区 + 重复计数）；2 个 P2 报点经主审合成探针**回码证伪** | 白名单漏 `stepby-vue/scripts/` 致删 synth 载体仍全绿（对照实验复现）；P2（struct_fields 尾注释 / route 括号遇字符串括号）探针均正确，无触发面 |
| 前端 agent | **2 类盲区成立并连带修复**（reactive 嵌套 `rules:{}` 46 处 + `: FormRules` 类型标注 7 处） | 主审 shape-agnostic 原型命中 53 处真阳性、0 误报；逐文件回码确认为 setup 期冻结 |
| 后端 agent | 无新增立项（1 个 P1 候选经查为**已两次裁决的历史挂账**） | 报表数据集 SQL 跨租候选：b183 §6.1 与 b186 §3 已裁定"owner 归属 + 能力位三层守卫"是正确设计，注入谓词破坏"大而全/高危显式开"定位 |

**主审独立取证**：网关 P1 用内存探针复现"删 `vuetscsynth`/`perfbudgetsynth` 载体后旧口径全绿"；
前端按容器名锚定的新判据先在真树上扫出 53 处（分 17 文件），逐处核对容器上下文，仅 1 处
`ElNotification({message:t()})` 非规则被判据天然排除；后端 SQL 候选查历史台账确认挂账成立不重开。

## 1 门禁 P1-1：selftest 扫描面白名单漏 `stepby-vue/scripts/`（真实假绿根治）

### 1.1 根因（回码取证 + 对照实验）

- 规则④的立意是"扫描面独立于清单"，但 `selftest_face()` 旧实现只扫硬编码 `MANIFEST_FACES`
  （`scripts` / `stepby-vue/tests/e2e` / `stepby-axum/scripts` / `deploy/scripts`），
  **漏掉 `stepby-vue/scripts/`**——那里住着 `check-vuetsc.mjs` / `check-perf-budget.mjs`。
- 二者的 `--selftest` 派发对规则④完全隐形：对照实验（内存探针，不落盘）显示删掉 GATES 中
  `vuetscsynth` / `perfbudgetsynth` 两条 synth 载体后，三闸照常全绿——**删载体能绕过④-B = 假绿**。
- 起点 `run-gates.py` 已半成品实现 `derived_face_dirs(gates)`（从所有 GATES 条目的脚本目录
  派生面，并入固定面），本轮先验证其正确性（对照实验：删任一载体立刻报缺口，旧口径确实漏），
  再补齐它自身暴露的第二个缺陷（§1.2）。

### 1.2 P1-2：派生面与固定面分隔符不一致导致重复扫描（本轮新发现并连带修复）

- `MANIFEST_FACES` 旧用 `os.path.join(...)` 在 Windows 生成反斜杠，派生面归一为 posix，
  两口径并存 ⇒ 同一脚本被扫两遍（实测 19 条重复命中，计数膨胀且跨平台不可比）。
- 折叠嵌套面：派生出的 `scripts/verify` 被 `scripts` 完全包含、`tests/e2e/e2e/run` 被
  `tests/e2e` 包含，各再贡献 1 条重复。修法：固定面改 posix 字面量 + `derived_face_dirs`
  按 `startswith(other+"/")` 折叠被包含子目录。

### 1.3 落地

- `derived_face_dirs(gates)`：取全部 GATES（本体+synth 都算）脚本的 posix 父目录并入固定面，
  折叠嵌套面；纯函数不读盘，便于自检证伪。
- `selftest_face(root, gates=None)`：传 gates 用派生面（本体/采集调用），不传退固定面
  （自检"固定面仍在"对照腿）。`carrier_gaps` 与 `run_selftest` 真树面均改传 GATES。
- 新增 4 条自检断言（派生反脆弱 / 删载体不缩面 / 删载体报缺口 / 派生面去重无混合分隔符），
  `run-gates.py --selftest` 由 76 条升 **80 条双向**。

### 1.4 可证伪 + 同类横向检索

- 双向变异实证：删 `vuetscsynth` 载体 → ④-B 点名 `check-vuetsc.mjs`；删 `perfbudgetsynth`
  → 点名 `check-perf-budget.mjs`；旧口径（`gates=None`）确实漏 `check-vuetsc`；还原全绿。
- 去重断言先红后绿：折叠前 19 条重复命中使新断言变红，posix 化 + 折叠后 0 重复、80 条全 PASS。
- **同类横向检索**：①同一判据——`selftest_face` 全部 3 处调用（`carrier_gaps` / `run_selftest`
  真树面 / 自检对照腿）逐一核对接口径，本体两处均传 GATES、对照腿刻意不传；②共享工具
  `MANIFEST_FACES` 全部 2 处引用（定义 + 派生）统一 posix；③`--selftest` 派发面用同一函数
  派生，无第二套枚举；④前端 `check-vuetsc.mjs` / `check-perf-budget.mjs` 本体 synth 载体在
  GATES 中登记完好，无遗漏点。连带修复：分隔符统一 + 嵌套折叠（本 §1.2）。

## 2 前端 P2：i18n 校验消息 setup 期冻结（全仓 9 页 68 处收口）

### 2.1 根因（回码取证）

- `const { t } = useI18n()` 后写 `const rules = { field: [{ message: t('k') }] }`：`t('k')` 在
  setup 期求值为**普通字符串快照**，不携带 locale 响应式依赖。语言切换链
  `LangSelect → setLanguage → writeLocale` 只改 `i18n.global.locale.value`，而 `AppMain` 的
  keep-alive key 是 `route.path`（语言无关）⇒ 页面不重挂载 ⇒ 校验提示永久停在切换前的语言。
- async-validator 4.2.5 明确支持函数式 message（README: `"message: () => this.$t(...)"`；
  dist-node/index.js:1266 `typeof rule.message === 'function' ? rule.message(...)`），
  每次校验调用才求值 ⇒ 跟随最新 locale。同仓 tenant 3 页（函数式）与 login/role 等 9 页
  （computed 规则）两种正确写法证明是遗漏而非设计。

### 2.2 方案取舍（是否有更优方案）

- **起点半成品判据**（只扫 `const xxxRules = {`）漏 `ref({...})` 包裹——首版甚至把
  `ref({ message: t() })` 误列为"豁免"，而 ref/reactive 只让对象本身响应式、不重算已求值的
  字符串，是真缺陷。补 `ref/reactive/shallowRef` 后又被前端 agent 找出两类逃逸：
  `data = reactive({ ..., rules: {...} })` 嵌套属性（46 处）与 `const x: FormRules = {` 类型标注（7 处）。
- **拒绝继续枚举声明形状的打补丁路径**（每补一类漏一类）。改为按**规则容器名**锚定
  （`\w*[Rr]ules\w*` 具名绑定或对象属性 `xxxRules:`），声明语法怎么变都逃不掉；
  `computed(...)` 形态是 `= computed(` 不匹配，天然豁免（且它每次重算 `t()` 本就安全）；
  `ElNotification({ message: t() })` 等非规则容器名字不含 Rules ⇒ 不误报（真树 53 真阳性 0 误报）。
- 修法统一为惰性函数式 `message: () => t('k')`，对齐 async-validator 的 i18n 官方用法。

### 2.3 落地

- 新守卫 `stepby-vue/src/utils/i18nRuleMessage.guard.test.ts`（5 用例）：采集面自证（≥190 .vue）、
  真树零违规、合成坏/好形状（含 ref/reactive/shallowRef 包裹、reactive 嵌套、类型标注、
  函数式/computed 豁免、ElNotification 非规则豁免）、刀口活性（每文件注入违规必被抓）、
  运行时行为（切换 en-US 后冻结写法仍是旧值、函数式给出真实译文 `Search`）。
- 全仓修复：首版 7 页 15 处（个人资料/改密/代码类型/树节点/建表/IP位置/流程提交）+
  横向补 2 页 9 处（代码生成基本信息/信息）+ 前端 agent 补 17 页 53 处（部门/岗位/字典/菜单/
  配置/通知/消息渠道与模板/报表与子报表/定时任务/限流/WebHook/记录/TOTP）——去重后
  **共 26 vue 文件、68 处**统一改 `message: () => t(...)`。

### 2.4 可证伪 + 同类横向检索

- 双向变异实证三组：①回退 `resetPwd.vue` 一处 → 真树精确点名 `resetPwd.vue rules ×1`，还原绿；
  ②回退 `basicInfoForm.vue`（ref 包裹）一处 → 点名，还原绿；③回退 `notice/index.vue`
  （reactive 嵌套）与 `totp.vue`（类型标注）各一处 → 精确点名 `rules ×1` / `verifyRules ×1`，还原绿。
- **同类横向检索**：①同一判据——全仓枚举 `(const|let|var) *Rules* =` 形状（10 裸对象/9 computed/
  2 ref）+ `.ts` 规则声明（无真实冻结站点）+ 非 const 声明（0）+ 其它包裹函数（仅 2 ref，已修），
  最终按容器名一网打尽 68 处；②同一入口——语言切换链 `LangSelect→setLanguage→writeLocale`
  与 keep-alive key 口径确认；③同一渲染分支——两种正确写法（函数式/computed）在 12 个页面的
  副本逐一识别为豁免，不误伤；④共享工具——`scanFrozenRuleMessages` 合成夹具与真树共用同一
  纯函数入口，变更判据后按 b203 跑全量 vitest 验证级联。连带修复：68 处全改 + 判据三度收敛。

## 3 判定不落地 / 挂账（回码取证）

- **后端报表数据集 SQL 跨租候选（P1 口径）**：b183 §6.1 与 b186 §3 已两次裁决——`preview_dataset`
  有 `ensure_designer_read` 能力位 + `ensure_access(m.tenant_id, operator_tid)` owner 归属
  + 白名单复验三层守卫，数据集归属由实体 owner 决定而非 SQL 内拼 tenant 谓词；模板定位是
  "管理员预注册参数化报表"，跨租户统计是合法用例，强行注入谓词破坏"大而全 + 默认安全/
  高危显式开"定位。本轮不重开，维持挂账。
- **门禁 P2 两报点**：①`config_parity_scan::struct_fields` 尾注释——合成探针证明 `split_items`
  + 行过滤已正确剥离 `// 说明` 与 `/* */`，返回 `[('host','String',[])]`，无缺陷；②
  `sensitive_route_audit::parse_routes` 括号平衡遇字符串内括号——`route_head` 正则已先消费
  路径字符串，平衡从第二参数起点开始，且全树 `.route("...")` 路径模板用 `{}` 不含 `()`，
  0 触发面。两条**回码证伪**，不改代码。
- 历轮挂账（rules_for_roles 谓词 / 匿名化 count / SCIM 撞键 / 免打扰时区 / 分片 complete /
  BOM 失配残留）维持；8 枚不可达 blob 为历史文档旧版本，不归档；`git gc --prune` 不执行。

## 4 变化面验证（本轮增量，每十轮全量）

| 判据 | 读数 |
|---|---|
| `run-gates.py --selftest` | **80 条双向 PASS**（起点 76 → +4：派生反脆弱/不缩面/删载体报缺口/去重） |
| 门禁 P1 对照实验 | 删 vuetscsynth → 点名 check-vuetsc.mjs ✓；删 perfbudgetsynth → 点名 check-perf-budget.mjs ✓；旧口径漏 ✓ |
| 派生面去重 | 折叠前 19 条重复 → 折叠后 **0 重复**；面由 11 Directory（含混合分隔符）收敛为 6 个 posix 目录 |
| 门禁关键把 | `prettiersynth` 26 条双向 PASS（修复期一度因 basicInfoForm 行宽破格变红，prettier 折行后绿）；`--only synth` 本体 54 PASS |
| i18n 守卫 | 5/5 PASS；三组双向变异精确变红-还原绿；切 en-US 函数式返回真实 `Search` |
| 前端全量 vitest | **291 文件 / 2824 测试全绿**（起点 290/2819 + 新守卫 1 文件 5 用例；共享扫描判据变更按 b203 跑全量级联） |
| vue-tsc | EXIT=0（类型债 0） |
| ESLint | 改动文件 EXIT=0 |
| 相关定向 | formValidate guard+test / i18n index+lazyLocale / ipLocationPage 共 51/51 PASS |
| CRLF | 26 vue + 1 新 test 字节级 CRLF=0（符合 .gitattributes eol=lf）；prettier 折行后复检 0 |
| 悬挂 | dangling_audit EXIT=0，red=[]，无新增不可达提交 |

> 浏览器断面（main/deep/a11y/actgate）本轮不跑：改的是门禁文本判据 + 表单校验消息求值时机
> （文案内容与语言切换链路本身未变，仅从 setup 快照改惰性求值），全量断面属 b204（全绿），
> 按十轮节奏排在下一轮边界。axum 无源码改动：clippy/docgate 因门禁套件顺带跑过均 PASS，
> libtest 属仓库全量（~9min）非本轮变化面，由后台套件收尾，不单列。

## 5 提交与终态

- **提交**：stepby-vue **`db10803`**（27 文件 = 26 vue + 1 新守卫测试，261+/77-；lint-staged
  eslint+prettier 已跑，post-commit 定向 5/5 + 全量 vitest 291/2824 + vue-tsc EXIT=0 复验）；
  stepby-axum 无改动；根仓 fix **`f8dbac5`**（`scripts/run-gates.py` + 悬挂 baseline + gitlink→
  db10803）、docs **`98e6749`**（本台账）单独提交。
- **门禁数**：111 把不变（本轮未新增门禁把数；新守卫以 vitest 测试落地，由 `vitest` 把覆盖，
  与 b204/b205 守卫测试同类处理，不单列为门禁把）。完整套件 **PASS 102 / FAIL 0 / UNRUN 9**
  （954s；UNRUN 全为 docker/redis 环境缺位：libtest/actgate/perfthrottle/backendlog/operlog/
  endpcov/clickfail/helmmatrix/nginx，与历轮登记一致，无真红）。
- **悬挂**：提交 vue 时 lint-staged 留 WIP `f92b33d`（父 1d54237）。回查其 tree=`6e38d53`
  与最终提交 `db10803` 的 tree **完全相同**、`git diff` 零输出（本轮 lint-staged 格式化未改动
  任何文件）⇒ 零独有内容，带证据写入 `dispositions`（vue 12→13 枚）并 `--update-baseline` 归档，
  复检 red=[]。
- **三仓干净**：提交后 vue / axum 工作区干净；根仓 gitlink 指向 vue `db10803`，`git ls-tree` 核验一致。
  根仓 `_b*.stdout` 等门禁过程日志未跟踪、不提交（本轮已清理临时 `.bak`/探针文件）。
