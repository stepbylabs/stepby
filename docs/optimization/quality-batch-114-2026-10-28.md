# 批一百一十四（b114）——键盘输入纪律：全局快捷键尊重焦点 / 输入法组合态的 Enter·Esc 属于输入法

- **轮次档位**：**增量轮**（下一次全量 = b120）。本轮只跑受影响链路与静态/文档/数据面判据；
  未整跑 main / deep / a11y / 80 把电池中的非受影响项，理由与文件集合证据见 §4.3、§6。
- **范围**：`stepby-vue`（1 个新 util + 1 个新静态守卫 + 5 个站点接线 + 1 处应用安装 + 1 个 e2e 模块的两段判据）；
  `stepby-axum` **零改动**（后端未重建、未重启，`:8080` 仍是同一进程）。
- **主题**：**同一个物理按键被三层互不知情的机制各消费一次**——全局快捷键（VueUse `useMagicKeys`）只看组合键、
  不看焦点落在哪；组件级 `@keyup.enter` 靠 DOM 冒泡；Element Plus 的对话框靠在 **document 级 keydown** 上关自己。
  于是"用户在输入框里打字"和"用户正在用输入法"这两个最普通的状态下，三条链路各抢一次按键，
  表现为**字符丢失**（`?` 进了帮助框而不是输入框）、**全局副作用被误触发**（输入框里 Ctrl+Shift+D 切暗色）、
  **误提交**（组合态 Enter 发出列表查询）、**误关闭**（组合态 Esc 关掉正在填的对话框）。

## 0. 本轮改了什么（一览）

| # | 面 | 原缺陷（诚实描述） | 落地 |
|---|---|---|---|
| T1 | 新增 `utils/keyboard.ts` | "什么算文本输入面"与"这次按键是否仍归输入法"两个判据此前**根本不存在**：`Tour` 里手写 `tagName === 'INPUT' \|\| 'TEXTAREA' \|\| isContentEditable`，其余站点一个都不判 | 四个出口收成一处：`EDITABLE_SELECTOR` / `isEditableElement` / `isEditableTarget` / `isImeComposing`，加 `shouldIgnoreGlobalHotkey`（事件目标 **或** 当前焦点任一落在输入面就抑制） |
| T2 | 新增 `installImeKeyGuard()`（`main.ts` 安装一次） | 组合态的 Enter/Escape **在 keyup 层无人拦截**：全仓约 140 处 `@keyup.enter`（其中约 50 处挂在列表搜索框上）会把"上屏回车"当成"提交查询" | 捕获阶段装 keyup 守卫：可编辑目标上的 Enter/Escape，组合进行中或刚结束（`IME_TAIL_MS` 尾窗内）⇒ 吞掉 |
| T3 | 同上的 keydown 腿 | Element Plus 的对话框/抽屉/下拉在 **document 级 keydown** 上关自己（`hooks/use-escape-keydown` 不判组合态）⇒ 组合态 Esc 会把对话框一起关掉、已填内容全丢 | 捕获阶段只拦**正在组合**的 Escape，且**只 stopPropagation 不 preventDefault**（preventDefault 会让输入法收不到"取消候选"） |
| T4 | `composables/useGlobalHotkeys.ts` | `useMagicKeys` 对焦点**没有任何过滤**（读 `node_modules/@vueuse/core/dist/index.js:4753` 确认）：搜索框里按 `?` 弹帮助框、`Ctrl+Shift+D` 切暗色、`Alt+T` 换主题色 | 两道腿：① `onEventFired` 里可编辑目标不抢 `preventDefault`（Quill 的 Ctrl+K 是"插入链接"）；② **唯一出口 `bindRef`** 内用 `shouldIgnoreGlobalHotkey` 抑制动作（`bind` 与 `bindWithMeta` 都经它） |
| T5 | `CommandPalette` / `TagsView` / `HeaderNotice` / `Tour` | 命令面板的 Enter 执行命令、TagsView 与 HeaderNotice 的 Esc 关闭、Tour 的 Esc 退出——四处都在 keydown/keyup 上，且都不判组合态 | 逐站点 `isImeComposing(e)` 早退；`Tour` 顺带把手写的 tagName 三元换成 `isEditableTarget(e.target)`（与 T1 同源） |
| T6 | 新增 `utils/keyboard.guard.test.ts` | 上述"安装一次 + 唯一出口"是**承诺**，没有任何判据；将来新增一个 `document.addEventListener('keydown')` 就会重开同一个洞 | 真实树反查：每个全局 keydown 监听点的**处理器函数体内**必须判组合态（刀口收窄到函数体，见 §3）、`main.ts` 必须安装守卫、`useGlobalHotkeys` 里 `whenever(` 恰好 1 处且 `bindRef(` ≥ 3 处、命令面板 handler 体内含 `isImeComposing(`；另配 6 条合成样本双向 |
| T7 | `tests/e2e/deep-e2e.mjs` M35 | 缺陷只在真浏览器里成立（jsdom 没有真实输入法、没有 EP 的 document 级 keydown 链） | 35.6 四条（`?` 不弹帮助框 / `?` 落进输入框 / 输入框内 Ctrl+Shift+D 不切暗色 / 组合态 Enter 不触发查询）+ 一条对照（body 上 `?` 仍打开帮助框）；35.7 两腿（**普通 Esc 先量**：必须关；再 CDP `Input.imeSetComposition` 造组合态 + 真实 Esc：必须留） |

## 1. 立项依据（先量后写，逐条指到证据）

### 1.1 三条真机读数（修复前 → 修复后）

探针 `tests/e2e/_tmp/probe-b114-hotkeys3.mjs` 与 `probe-b114-ime-escape2.mjs` / `-ime-escape3.mjs`
（Playwright + 真实构建产物，登录后 `localStorage` 标记三处 Tour 已完成，避免遮罩吞点击）：

| 判据 | 修复前 | 修复后 |
|---|---|---|
| 「用户名称」搜索框内按 `?` ⇒ 帮助框数量 | 1 | 0 |
| 同上，`?` 是否落进输入框（`inputValue`） | `""` | `"?"` |
| 搜索框内按 `Ctrl+Shift+D` ⇒ `documentElement` 是否变暗 | `true` | `false` |
| 搜索框内按 `Alt+T` ⇒ 主题色 | `#409EFF → #13ce66` | `#409EFF → #409EFF` |
| 输入法组合态按 Enter ⇒ `/system/user/list` 请求数 | 3 | 0 |
| **对照**：焦点在 body 上按 `Ctrl+K` ⇒ 命令面板 | 1 | 1 |
| 输入法组合态按 Esc ⇒ 配置「新增」对话框是否关闭 | `true` | `false` |
| **对照**：普通 Esc ⇒ 对话框关闭 | `true` | `true` |

对照两行是本批要点：修复的判据是"**输入面/组合态下不抢**"，不是"把快捷键删掉"。

### 1.2 `useMagicKeys` 确实不看焦点

`node_modules/@vueuse/core/dist/index.js:4753` 起的 `useMagicKeys` 只做键名匹配与按下集合维护，
`onEventFired` 是它给出的唯一回调口——没有任何"目标是否可编辑"的判断。
于是"在输入框里不触发"这件事**只能由调用方补**，而调用方此前一个都没补。

### 1.3 Element Plus 的 Esc 关窗是 document 级、且不判组合态

`node_modules/element-plus/es/hooks/use-escape-keydown/index.mjs` 直接
`onMounted(() => on(document, 'keydown', handler))`，`dialog/src/use-dialog.mjs:135` 的
`onCloseRequested` 走 `handleClose`。**没有任何 `isComposing` 检查** ⇒ 输入法用 Esc 取消候选
时，对话框会同时收到这条 keydown 并关掉自己。这条链路用组件内的 `@keyup.esc` 拦不住（层级不同）。

### 1.4 组合态的按键顺序实测（决定了"在哪一层拦"）

Chrome 里一次"用回车上屏"的事件顺序是：

```
keydown (isComposing=true, keyCode=229)
compositionend
keyup   (isComposing=false)        ← 只判 isComposing 会漏掉这一次
```

实测依据：`probe-b114-hotkeys3.mjs` 的 `listReqsAfterImeEnter=3`（只靠 `isComposing` 的站点全漏），
以及单测 `keyboard.test.ts` 第 ⑤ 条（构造 `compositionend` 后紧跟一次 `isComposing=false` 的 keyup，
断言仍必须被吞）。⇒ keyup 层需要一个**短暂的尾窗**（`IME_TAIL_MS = 50`）。
而 Escape 的 keydown 发生在 `compositionend` **之前**，所以尾窗**只用于 keyup**（见 §2.2）。

## 2. 设计取舍（每条都写了"不这么做会怎样"）

### 2.1 为什么 keyup 用捕获 + 尾窗，而不是逐站点加判断

keyup **不承载默认动作**：Enter 在 textarea 换行、候选词上屏都由浏览器/输入法自己完成，
吞掉 keyup 不会破坏输入。而站点侧约 140 处 `@keyup.enter` 逐个改造是**永久税**：
漏一处就复现，且新增页面会再漏。捕获阶段装在 `window` 上，早于 document 上的 EP 处理器与
组件上的 `@keyup`，一处生效覆盖全部现有与未来站点。

尾窗 50ms 的取法：同一物理按键的 keyup 紧跟 `compositionend`（实测个位数毫秒）；
50ms 足够覆盖"同一次按下"，又不会伤到用户紧接着按的第二次 Enter。

反向的两条纪律写进了单测（**守卫不得退化成"吞掉所有按键"**）：
普通 Enter/Escape 必须放行；`focusout` 时清 `composing`（元素在组合中被移除时浏览器可能不补
`compositionend`，否则会把 `composing` 永久钉在 true）。

### 2.2 为什么 keydown 只拦 Escape、且不 preventDefault

- **只拦 Escape**：Enter 的 keydown 必须留着（输入法提交候选词、表单默认提交都要它），
  所以"组合态 Enter 不触发查询"落的是 **keyup 腿**；
- **不 preventDefault**：Esc 的默认动作在输入法侧是"取消候选"，preventDefault 会让部分内核收不到，
  用户会看到候选词取消不掉。我们只需要它**别到达 document 上的关窗处理器** ⇒ 只停传播；
- **不套尾窗**：如果 keydown 也吃尾窗，"用户刚取消组合、紧接着想关对话框"的那次 Esc 会被一起吞掉
  （本模块第一版就是这么写的，单测第 ⑫ 条把它钉住了）。

### 2.3 为什么 Enter 的 keydown 留给站点自己判

命令面板的 Enter 是 keydown（要执行选中命令）、TagsView/HeaderNotice 的 Esc 是 keydown。
这些位置需要的是"**不要执行动作**"，而不是"停传播"（停传播会让别处的合法处理器也收不到）。
所以这四处改为在 handler 开头 `if (isImeComposing(e)) return`，并由守卫断言
**命令面板 handler 函数体内**必须出现 `isImeComposing(`。

### 2.4 `bindWithMeta` 必须共用 `bindRef`（本批自己踩的坑）

第一版把守卫写在 `bind()` 里，`bindWithMeta()` 的 macOS `meta_*` 分支直接 `whenever(metaRef, handler)`
⇒ **在 Mac 上守卫等于不存在**（`Cmd+Shift+D` 照样切暗色）。
修法是把两个函数都收敛到 `bindRef`，并让守卫断言 `useGlobalHotkeys.ts` 里 `whenever(` **恰好 1 处**——
比"检查每个绑定函数都有守卫"更便宜且不可绕过。变异 B 就是把这处改回直接 `whenever`，
当场红在 `expected 2 to be 1`。

### 2.5 为什么 `shouldIgnoreGlobalHotkey` 同时看"事件目标"与"当前焦点"

快捷键由 keydown 触发，但处理器可能已经改了焦点（例如打开对话框后焦点移到输入框），
此时 `document.activeElement` 才是"用户正在输入"的事实。两个条件任一成立即抑制：
只判目标会漏"程序转发按键"的场景，只判焦点会漏"目标在输入面但焦点已被挪走"的场景。

## 3. 判据与变异（A–F，各自只红自己那条腿）

新增两个测试文件共 **17 例**（`keyboard.test.ts` 12 + `keyboard.guard.test.ts` 5）。
变异一律改在**被真正执行的那份文件**上（㊲/⑫），`cp` 还原后 `diff -q` 逐字节相同：

| 变异 | 改动 | 实测（红在哪） | 证明什么 |
|---|---|---|---|
| A | `main.ts` 去掉 `installImeKeyGuard()` | guard 5 条里恰红「守卫本体被安装」（`1 failed \| 4 passed`） | 守卫"写了但没装"会被抓到 |
| B | `bindWithMeta` 的 meta 分支改成直接 `whenever` | 恰红「只经 bindRef 一个出口」（`expected 2 to be 1`） | macOS 变体绕过守卫会被抓到 |
| D | `IME_TAIL_MS` 尾窗去掉（`suppressUntil` 恒 0） | `keyboard.test.ts` 12 条里恰红「compositionend 之后紧跟的 Enter 也被吞」（`expected 1 to be +0`） | 尾窗不是装饰：没有它，真机上屏回车会触发查询 |
| E | 命令面板 `handleKeydown` 去掉 `isImeComposing` 早退 | 恰红「命令面板的 keydown Enter 自己判组合态」 | 全局 keyup 守卫管不到 keydown，站点侧必须自己判 |
| F | 删掉 `win.addEventListener('keydown', …)` 接线 | 恰红「组合态 Esc 不得到达 document 级处理器」（`expected 1 to be +0`） | keydown 腿真的接在 window 捕获上，不是"写了个函数" |

盘上变异只跑被改的那两个文件（`npx vitest run src/utils/keyboard*.test.ts`），
`/tmp/b114mut/{A,B,D,E,F}.log` 逐条留档；每条变异只红自己 1 条，其余保持绿 ⇒ 五条腿互不顶班。

## 4. 验证（增量轮证据）

### 4.1 静态与单测

| 判据 | 结果 |
|---|---|
| `vitest run`（全量） | **171 文件 / 1748 例** 通过，27.45s（`/tmp/b114_vitest4.log`，**最终字节**；格式化前同数 34.28s `/tmp/b114_vitest3.log`；相对 b113 的 169/1731 = **+2 文件 / +17 例**） |
| 新增两文件单跑（verbose） | 17 例全绿，EXIT=0（`/tmp/b114_kbd_tests.log`） |
| `vue-tsc --noEmit` | 0 错误（**收口期这一把抓到一处真错**：`keyboard.test.ts` 的 `keyup` 辅助函数返回类型写成 `EventTarget`，而 DOM 的 `Event` **不继承** `EventTarget` ⇒ `TS2739`；改成 `void` 后 0。取证见 §6 的"收口期自查"） |
| `eslint` | 0 问题（新增文件无 any、无未用导出） |
| `e2e_assertion_scan.py --strict --baseline` | 扫描面 16 个含记录点的 `.mjs` / **0 处** / 基线 0 → 0（**+0**） |
| `perf-budget` | 10/10 通过（单 JS chunk gzip 1703.6KB / 1800KB） |
| `deps:check` | 68 个依赖声明、无重复 |
| `build-freshness`（每段段首预检） | 入口 `index-DUmv5T4o.js` / **5,847,417 字节** — 新鲜且服务一致 |

### 4.2 浏览器面（真构建 + 真浏览器）

| 套件 | 结果 | 备注 |
|---|---|---|
| `main.mjs --feature=21,35,56` | **50 / 50**，❌0 | 覆盖核心 CRUD 搜索框、通知中心/主题、用户管理行内开关与分页 |
| `deep-e2e M35` | **13 ✅ / ❌0**（65.5s） | 权威轮跑在**格式化后的脚本**上（`_logs/b114_deep_m35c.log`，段首预检同一枚 `index-DUmv5T4o.js`）；b110 全量时该模块为 6 ✅ ⇒ 本批 **+7 条**（35.6 的五条 + 35.7 的两条） |
| `deep-e2e M22` | **16 ✅ / ❌0**（27.1s） | TagsView / HeaderNotice 的 Esc 判据在这两处模块 |
| `deep-e2e M36` | **9 ✅ / ❌0**（36.2s） | TagsView 管理 |
| `a11y-full` | **560 / 0**（56 路由） | 四个被改组件都在每条路由的壳层里，故全站复跑而非按"可访问名没变"推断 |
| 点击落地（main 子集） | 0 条失败 / 0 未救回 / 形状 0 类 | 段内自证三通道各 +1 |
| console / pageErrors | 18 条已知环境噪声 + 0 未分类；pageErrors 0 | 与 b110 同口径 |

### 4.3 未跑面与理由（按文件集合与依赖关系，不是"上次是绿的"）

| 判据 | 未跑理由 |
|---|---|
| `libtest` / `clippy` / `fmt` / `docgate` / `cfgparity` / `prodsynth` / `hyg*` / `iflet*` / `tzaudit` | `stepby-axum`、`governance`、`migration` 三 crate **零改动**（`git -C stepby-axum status --porcelain` 为空），exe 未重建、未重启；这些判据的采集面全部是 `.rs` |
| `actgate`（action-inventory） | 本批改动**没有一处模板/控件增删**（全部是 `<script>` 内的 keydown/keyup 判据与 utils），逐页控件名集合 `perRoute.k` 与基线无交集 |
| `backendlog` / `operlog` | 增量轮没有全量浏览器轮次 ⇒ 判定窗口与最近一次全量轮（b110 04:42–05:33Z）**不相交**，按 AGENTS ㊱ 是 UNRUN，而不是"通过" |
| `seed_diff` / `dbstate` | 种子与迁移零改动；本批不新增任何写路径。`dbstate` 的读数是运行库卫生，与本批改动无因果 |
| `clickfail --gate` | 实跑 EXIT=0，但它读的是 **b110 全量轮**的两份数据集（增量轮的 `*.incremental.json` 只有 1 模块 + 3 功能，`full=false`）；本批真实数据集读数为 deep 1 模块 / main 3 功能 / 两轮各 0 失败 0 未救回 |
| 80 把电池整跑 | 增量轮纪律：下一次全量 = b120 |

## 5. 负结论：移动端表格卡片的"一次性注入"怀疑被证伪

**立案**：移动端表格卡片靠"给单元格挂 `data-label`"渲染列名，而实现是**一次性注入**
（`useMobileTableCards` 在挂载/更新时遍历表体打标）。怀疑：翻页或数据更新后表体行被替换，
标签不再补 ⇒ 卡片模式下列名丢失。

**取证（三步，全部在真浏览器 + 真构建上）**：

1. `probe-b114-mobile-cards.mjs`：390px 视口进列表页，翻到第 2 页，读 `.has-mobile-cards` 单元格的
   `data-label` 覆盖情况；
2. `probe-b114-mobile-columns.mjs`：把"怀疑的缺陷形状"（回到旧的一次性写法）**编进产物**再测，
   探针读数 `mismatched: 0`——每一可见单元格的列名都在；
3. `probe-b114-mobile-empty2data.mjs`：构造"空表 → 有数据"（延迟响应），验证"表体被整体重建"这条路径。

**结论**：缺陷**不可复现**。机制层面的解释是可查证的：列表页统一是
`<Transition>` + `<SkeletonTable v-if="loading" />` + `<el-table v-else>`——
每次取数都先把表格**卸载**成骨架屏，数据回来时 `<el-table>` 是**新挂载**的，
一次性注入在真实链路上恰好覆盖了每一次数据更新；"空表到有数据"更是根本不存在"旧表体被替换"这一支。

**处置**：改动与 `useMobileTableCards.test.ts` 全部回退（`git checkout` + 删除），
不留"看起来更健壮"的额外代码——按 ⑯(c)，**前置条件在本仓不成立的判据/改动是负资产**：
它会让下一个人以为那条路径有回归风险，并为一处不会发生的事故维护一份更复杂的实现。
探针保留在 `tests/e2e/_tmp/`（gitignore）作为可复跑配方；
变异构建 `index-Bpch7ahs.js` 里 `has-mobile-cards` 出现 4 处即"旧写法已在产物里"的正控。

## 6. 收口

- **前端提交**：`stepby-vue`（10 个文件：`src/utils/keyboard.ts` / `keyboard.test.ts` /
  `keyboard.guard.test.ts` / `composables/useGlobalHotkeys.ts` / `main.ts` /
  `components/CommandPalette/index.vue` / `components/Tour/index.vue` /
  `layout/components/TagsView/index.vue` / `layout/components/HeaderNotice/index.vue` /
  `tests/e2e/deep-e2e.mjs`），提交前后树哈希逐字符相同（㊲），实测值见补记。
- **根仓提交**：本台账 + `AGENTS.md`（新增教训 ㊼ 与五行基线）+ `TESTING.md`（171/1748）+
  `docs/optimization/current-baselines.json`（`frontend` 171/1748）+ `docs/optimization/dangling-audit-baseline.json`
  （本批 lint-staged 备份的归档与 dispositions），实测树哈希见补记。
- **悬挂提交**：前端提交的 lint-staged 备份按"树哈希 == `HEAD^{tree}` 且 `git diff --name-only` 为 0 文件"
  定性为未携带任何未提交内容 ⇒ `git commit-tree` 并入 `refs/archive/lint-staged-backups`，
  登记进基线的 `archived` 段与 `dispositions`，末次 `dangling_audit.py` 三仓 0 枚。逐条证据见补记。
- **遗留（N-114-A）**：模板级 `@keydown.enter`（不是 DOM 监听）不在守卫的采集面里——
  它由 Vue 编译成组件上的监听，静态扫描只能看到模板文本。本批把命令面板这类 keydown 站点
  逐个加了 `isImeComposing` 早退并由守卫反查**函数体**，但"新增页面写 `@keydown.enter` 且不判组合态"
  仍无锁。判它需要模板 AST + 事件修饰符语义，属另一批次的采集面扩张，先登记不先做。

### 6.1 收口期自查（两处，都是判据先红、不是我先想到）

1. **`vue-tsc` 抓到 `keyboard.test.ts` 的返回类型写错**：`keyup` 辅助函数声明返回 `EventTarget`，
   而 DOM 的 `Event` **不继承** `EventTarget`（`addEventListener` / `dispatchEvent` / `removeEventListener`
   都不在 `Event` 上）⇒ `TS2739`。这个错误在单元测试里**完全不可见**（返回值根本没人用），
   只有类型检查会红 ⇒ 改成 `void` 并复跑 `vue-tsc` 0 错误。教训与 ⑯(c) 同向：
   **"单测绿"与"类型对"是两条腿**，收口必须两条都跑。
2. **提交前按 ㊲ 手跑钩子要做的事**（`prettier --write` + `eslint --fix`）时，`prettier` 改写了
   两个文件：`src/utils/keyboard.guard.test.ts` 与 `tests/e2e/deep-e2e.mjs`。
   两个都是**测试侧**（前者被 `build-freshness` 的 `*.test.ts` 排除面覆盖、后者不进包）⇒
   生产产物 `index-DUmv5T4o.js` 不受影响（`find src -newer frontend-dist/index.html` 只剩那个测试文件）；
   但**判据必须在新字节上重跑**：`keyboard*.test.ts` 17 例、`deep M35`（格式化后的脚本）13✅/0、
   `assertscan --strict` 0 处、`flagdisc` 94 个 `.mjs` 全绿、全量 `vitest` 171/1748。
   这正是 ㊲"钩子改写的不是工作树、是结论"的日常形态：**改写发生在提交前，重跑就必须发生在提交前**。

## 7. 收口补记（提交、树哈希、归档与审计终值）

### 7.1 三仓提交

| 仓 | 提交 | 提交前 `git write-tree` | 提交后 `HEAD^{tree}` | 结论 |
|---|---|---|---|---|
| `stepby-vue` | `6656cb8` | `8f42e6804b9020715fa828c8c811f0ba6894431c` | `8f42e6804b9020715fa828c8c811f0ba6894431c` | 逐字符相同 ⇒ lint-staged 钩子（`eslint --fix` + `prettier --write`，10 文件）在提交时一字未改（㊲） |
| 根仓 | `2e371fd` | `6d8664a123e31e8a933a17f71766d1366cb2dec0` | `6d8664a123e31e8a933a17f71766d1366cb2dec0` | 逐字符相同 |
| `stepby-axum` | — | — | — | **零改动**（`git -C stepby-axum status --porcelain` 为空），`:8080` 进程与 exe 未动 |

### 7.2 悬挂提交处置

前端提交留下的 lint-staged 备份 **`1c8997f92f9b221286c9ab95be59c5fa0ef54718`**（`WIP on main: 7f5487f`）：

- `^{tree}` = `8f42e6804b9020715fa828c8c811f0ba6894431c`，与提交后 `HEAD^{tree}` **逐字符相同**；
- `git diff --name-only 1c8997f HEAD` = **0 文件** ⇒ 结构上未携带任何未提交内容
  （这条判定比 b86 §12 那套分层回查便宜得多，因为它比的是树不是行）；
- `git commit-tree HEAD^{tree} -p 08384875 -p 1c8997f` ⇒ 新归档 tip **`249e4a9f`**，
  `refs/archive/lint-staged-backups` 前移；基线 `archived` 47 → **48 枚**、`dispositions` 48 条
  （逐枚证据自足，无"同上"指代）；
- **未做任何不可逆清理**（`git gc --prune` 一律禁止，b86 N-5）。

**审计终值**（`python scripts/dangling_audit.py`，只读）：

```
根仓：不可达提交 0 枚
stepby-axum：不可达提交 0 枚
stepby-vue：不可达提交 0 枚
ℹ stepby-vue：归档引用 refs/archive/lint-staged-backups 覆盖 archived 段登记的 48 枚提交（逐枚 rev-list 核对）
✅ 无新增不可达提交
```

### 7.3 最终字节上的复跑（提交前）

| 判据 | 终值 | 日志 |
|---|---|---|
| `vitest run` | 171 文件 / 1748 例，27.45s，EXIT=0 | `/tmp/b114_vitest4.log` |
| `keyboard*.test.ts` | 17 例，EXIT=0 | `/tmp/b114_kbd_tests2.log` |
| `vue-tsc --noEmit` | 0 错误（修完 `keyup` 返回类型之后） | `/tmp/b114_tsc4.log` |
| `eslint`（10 个改动文件） | 0 问题 | `/tmp/b114_eslint_check.log` |
| `prettier --check`（同上） | 全部一致 | `/tmp/b114_prettier3.log` |
| `deep M35`（格式化后的脚本） | 13✅ / ❌0 / 65.5s，EXIT=0 | `_logs/b114_deep_m35c.log` |
| `e2e_assertion_scan --strict --baseline` | 16 个 `.mjs` / 0 处 / 基线 0 → 0 | `/tmp/b114_assertscan3.log` |
| `e2e_flag_discipline` | 94 个 `.mjs` 全绿 | `/tmp/b114_flagdisc2.log` |
| 文档门禁 12 把（mdtable / heading / docnum / recover / nclaim / pcdisc / flagdisc 及各 `--selftest`） | PASS 12 / FAIL 0 / UNRUN 0 | `/tmp/b114_docgates.out`、`/tmp/b114_docgates2.out` |

**一句话**：本轮把"用户在输入框里打字 / 正在用输入法"从"三条链路各抢一次按键"变成
"只有输入面与输入法自己消费这次按键"，并把这条口径做成**一处实现 + 三层接线 + 五条盘上变异**；
移动端表格卡片那条立案被真机证伪后按纪律撤销，不留无前提的"更健壮"代码。
