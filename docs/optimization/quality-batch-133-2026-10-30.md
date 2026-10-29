# 批一百三十三（b133）质量台账 — 「读失败」不得被当成「空数据」写回去

- 批次：b133（增量轮；下一次全量为 b140）
- 日期：2026-10-30
- 范围：前端 `stepby-vue`（4 个视图 + 4 个 i18n 键 + 4 个测试文件）；后端 `stepby-axum` 零改动
- 结论：三处「读失败 ⇒ 空数据 ⇒ 覆盖写」与一处「静默截断的下拉」已按根修，新增 20 条单测/守卫并逐条盘上变异证伪；受影响面 main 32/32、deep M1 86/0、a11y 30/30、vitest 209 文件 / 2018 例全绿。

## §0 一句话

**「读失败」与「读到了空」在界面上必须可分，在写路径上必须可分**：前者的正确动作是"禁止写 + 看得见 + 可重试"，后者的正确动作才是"按空状态处理"。本轮三处缺陷都是把前者当成后者——一次网络抖动就把角色授权清空、把用户偏好覆盖成默认值、把"你有资料"显示成"暂无数据"。

## §1 立项与取证（HEAD 实测）

### 1.1 角色授权树（`views/system/role/index.vue` + `DataScopeDialog.vue`）

- `getMenuTreeselect()` / `getRoleMenuTreeselect(id)` / `getDeptTree(id)` 的失败分支把 `menuOptions` / `deptOptions` 清成 `[]`，随后 `handleAdd` / `handleUpdate` / `handleDataScope` **照常打开对话框**。
- 保存提交的是 `menuIds` / `deptIds`（由树上勾选计算）。空树 + 提交 = `menuIds: []` / `deptIds: []`：
  - 新增角色 ⇒ 创建一个没有任何菜单授权的角色（菜单不可见，登录后只剩 401/403 页）；
  - 修改角色 ⇒ **把该角色已有的全部授权静默清空**；
  - 数据权限 ⇒ 把 `deptIds` 覆盖成空，自定义数据范围失效。
- 危害方向：一次读失败 = 一次破坏性写，而且**屏幕上看起来一切正常**（对话框有标题、有"确定"按钮）。

### 1.2 消息偏好（`views/system/user/profile/msgPref.vue`）

- `load()` 的 `.catch(() => {})` 吞掉失败，表单停在 `reactive` 默认值（通知全开、免打扰关），`saving` 照常可用。
- 用户点"保存" ⇒ 后端把**真实偏好覆盖成默认值**（用户特意关掉的邮件通知被重新打开、免打扰时段被清掉）。
- 默认值在这里恰好是"最吵"的一档，危害不是"偏好丢了"而是"用户为静音做的设置被静默撤销"。

### 1.3 个人主页（`views/system/user/profile/index.vue`）

- `getUser()` 的 catch 只把 `loading` 关掉：页面渲染 `<el-empty>`「暂无数据」，且没有任何重试入口。
- 与 b90 ① / b118（a）同族：**「加载失败」被显示成「你没有资料」**，用户只能整页刷新碰运气。

### 1.4 告警表单参考数据（`views/monitor/alert/index.vue`）

- 渠道/模板下拉一次拉 100 条（`pageSize: 100`），超出部分**静默截断**；唯一提示是 `import.meta.env.DEV` 的 `console.warn`（生产构建里根本不存在）。
- 两个下拉均不可搜索：渠道数超过 100 之后，新建的渠道在编辑规则时**永远选不到**，用户只能把规则存成"仅记录不通知"，而屏幕上没有任何线索说明"列表被截断了"。

### 1.5 自纠：告警页的失败态并非死状态（诚实记录）

- 立项时我先用 `grep channelLoadError|templateLoadError` 判断"失败态未接线"，据此**多加了一段每下拉各一条的错误提示**。
- 复核 HEAD 原文件后发现：`optionsLoadError = computed(() => channelLoadError || templateLoadError)` 在对话框顶部已有 `<el-alert v-if="optionsLoadError">` + `retryLoadOptions()`（HEAD 第 224/231/398/399 行），**我的判断是错的**（grep 口径太窄，漏了 computed 别名）。
- 处置：删掉我新增的重复告警，只保留"截断可见 + 远程搜索"；并把 `v-if="optionsLoadError"` 与 `retryLoadOptions` 写进守卫（`loadBeforeWrite.guard.test.ts` R3 第 9 条）当回归锁，防止下一次"重构"把它删掉。
- 教训与 AGENTS ⑯(a) 同源：**判据/结论读的必须是事实（computed 的消费点），不是一次 grep 的命中集合**。

## §2 实施

### 2.1 A：授权树「读成功」闸

- `role/index.vue`：新增 `menuTreeLoaded` / `deptTreeLoaded`；三个读取函数改为 `Promise<boolean>` / `Promise<... | null>`，成功置真、失败置假并返回失败信号；`handleAdd` 在读取失败时**不开对话框**；`handleUpdate` / `handleDataScope` 在 `null` 时直接 return（`Promise.all` 包 try/catch，拒绝不得逸出事件处理器）；`submitForm` 在 `!menuTreeLoaded` 时 `msgError` 并 return（按钮之外的第二道）。
- `DataScopeDialog.vue`：新增必填 prop `treeLoaded`，提交函数首行 `if (!props.treeLoaded) { msgError; return }`，确定按钮 `:disabled="!treeLoaded"` + `:title` 说明；两棵树的空态文案改为 `common.noData`（与"加载中/失败"区分由父级负责）。
- i18n：`role.tip.treeNotLoaded`（zh/en）。

### 2.2 B：偏好页「读成功前禁止写」

- `loaded` / `loadError` 两个状态；`load()` 成功置 `loaded = !!data`（**后端 200 但无 data 也算没读到**），失败置 `loadError = true; loaded = false`；`handleSave` 首行 `if (!loaded.value) return`；表单 `:disabled="!loaded"`、保存按钮 `:disabled="!loaded"`；失败态是可见告警 + 重试（`data-test="msg-pref-load-error"`）。
- i18n：`profile.pref.loadFailed`。

### 2.3 C：个人主页失败态

- `loadError` 状态 + 顶部错误告警（重试调用 `getUser`，保留上一次成功数据）；`<el-empty>` 只在 `!loading && !loadError` 时渲染——"失败"不再冒充"没有"。
- i18n：`profile.loadFailed`。

### 2.4 D：告警下拉可搜索 + 截断可见

- `searchChannels(keyword)` / `searchTemplates(keyword)`：`keyword.trim()` 作为 `channelName` / `templateName` 下发；各自 `createLatestGuard()` 票据，数据/错误/收尾三处判票（b119 原语，边输入边搜时慢响应不得覆盖新结果）；`rows.length >= 100` ⇒ `channelTruncated` / `templateTruncated`。
- 模板：两个 `el-select` 加 `filterable remote :remote-method`；命中上限时显示 `data-test="channel-truncated"` / `template-truncated` 提示（文案：仅显示前 100 条；输入名称可搜索全部）。
- i18n：`alert.form.optionsTruncated`。

### 2.5 E：判据（4 个文件 / 20 例）

| 文件 | 例数 | 判据 |
|---|---|---|
| `views/system/user/profile/msgPref.test.ts` | 3 | 失败 ⇒ 提示可见 + 保存禁用 + 零写；重试成功 ⇒ 表单值来自响应 + 保存可用且**真的提交**；200-无-data ⇒ 仍算没读到（防"永远禁用"与"默认值冒充"两向） |
| `views/system/role/dataScopeDialog.test.ts` | 3 | `treeLoaded=false` ⇒ 按钮禁用且点击不发请求（纵深防御在函数里）+ 一次错误提示；`true` ⇒ 勾选键（含半选）进 `deptIds` 并恰发一次；失败 ⇒ 不关闭、loading 复位 |
| `views/monitor/alert/alertOptions.test.ts` | 5 | 初始 `pageSize=100/status='0'` 且模板不随页面加载；远程搜索 trim 后下发；命中上限才显示截断提示；**后发先回**（慢的旧搜索不得覆盖）；任一失败 ⇒ 顶部告警 + 重试同时补两路 |
| `utils/loadBeforeWrite.guard.test.ts` | 9 | R1 授权族 catch 清空必须标记未就绪（真实树 0 违规 + 4 条合成违规 + 6 条合规反例）；R2 授权树读点必须有 loaded 闸与早退；R3 四个页面接线反查；差异法活性（每个真实文件插两条合成违规必须恰好 +2）；采集面自证（文件数 / catch 体数量下限） |

## §3 变异证伪（盘上，逐条还原并 `diff -q` 逐字节一致）

| 变异 | 改动 | 期望 | 实测 |
|---|---|---|---|
| M1b | `role/index.vue` 的 `getMenuTreeselect` catch 删掉 `menuTreeLoaded.value = false` | R1 真实树红 | ✅ `EXIT=1`，点名 `views/system/role/index.vue:603` |
| M2 | `DataScopeDialog.vue` 删掉 `if (!props.treeLoaded) {...}` | 守卫 R3 + 单测用例 1 红 | ✅ 2 条红（`matches /props.treeLoaded/` + `dataScope` 被调用 1 次） |
| M3 | `msgPref.vue` 删掉函数首行闸与按钮 `:disabled` | 守卫 R3 + 单测任意两条红 | ✅ 3 条红（守卫 + "失败禁用" + "200 无 data"） |
| M4 | `profile/index.vue` 的 `v-if="loadError"` 改 `v-if="false"` | 守卫 R3 红 | ✅ 1 条红 |
| M5 | 告警页 `data-test="channel-truncated"` 改名 | 守卫 R3 红 | ✅ 1 条红 |
| M6 | 告警页删掉 channel 的判票 + 截断赋值 | 单测"截断"与"后发先回"两红 | ✅ 2 条红 |

第一次做 M1 时**照常绿**——因为守卫当时只解析 `.catch(...)` 回调，而修复后的角色页写的是 `try/catch` 语句块（本仓主流形态）。补上语句块提取器后 M1b 才红：**判据的采集面必须覆盖产品实际使用的写法，只覆盖自己想到的写法等于没判**（AGENTS ⑬）。

## §4 验证矩阵（增量轮：本批变化 / 受影响 / 收口静态与数据面）

| 项 | 结果 | 凭证 |
|---|---|---|
| `vitest run`（全量，最终字节 = 钩子动作之后） | **209 文件 / 2018 例 EXIT=0**（b132 205/1998，**+4 文件 / +20 例**） | `/tmp/b133_vitest_final.log` |
| `vue-tsc --noEmit` | EXIT=0 | `/tmp/b133_tsc_final.log` |
| `eslint --fix` + `prettier --write`（13 个改动文件） | EXIT=0（提交前手工执行钩子动作） | `/tmp/b133_eslint_fix.log` / `/tmp/b133_prettier.log` |
| `npm run build:embedded` + `sync:embedded` | EXIT=0，入口 `index-DTlHMo3z.js` / 162,757 字节，镜像 1021 文件 / 0 `.map` | `/tmp/b133_build.log` / `/tmp/b133_sync.log` |
| main 受影响 4 功能（61 角色授权树+数据权限 / 120 工作台→个人中心 / 123 profile TOTP / 126 告警规则 UI） | **32/32 通过、❌0**；段首预检「入口 `/static/js/index-DTlHMo3z.js` / 162757 字节 — 新鲜且与服务一致」；clickfail 0 失败 / 0 未救回 / 0 形状 | `/tmp/b133_main_subset2.log` |
| deep 定点 M1（用户/角色/菜单/限流/文件） | **86 ✅ / 0 ❌ / 97.9s** | `/tmp/b133_deep_m1b.log` |
| a11y 三条受影响路由（`/system/role`、`/user/profile`、`/monitor/alert`） | 各 **10/10**，合计 30 检查 / 0 FAIL | `_tmp_b133_a11y_{role,profile,alert}.log` |
| `perf-budget --gate` | 10/10（首屏 432.6/480KB、CSS 34.9/40、总量 1878.6/1950、单 chunk 258.4/300、两枚哨兵 0） | `/tmp/b133_perf.log` |
| 静态/文档面门禁 | 见 §5 收口读数 | `/tmp/b133_gates_static.log` |
| `tenant --full --gate` | PASS（`stepby-axum` 零改动，仍按影响面复核） | `/tmp/b133_tenant.log` |
| backendlog / operlog | **诚实 UNRUN（EXIT=2）**——窗口取本批浏览器断面 `2026-10-29T21:35→21:50Z`，与最近一次全量轮自证窗口（`14:45→15:32Z`）不相交，按 AGENTS ㊱ 本轮不作数；窗口内实测 **76 条记录 / WARN 1（全部已登记）/ 非 tracing 行 0**、**9 条操作 / 失败 1（已登记）/ 未登记 0**，允许表未命中 14 / 82 条由口径闸跳过（"未命中"是窗口选错，不是豁免该撤销） | `/tmp/b133_backendlog2.log` / `/tmp/b133_operlog2.log` |

## §5 文档与基线

- `AGENTS.md` 新增第 65 条（本族纪律）并改写门禁表五行（电池 / main / deep / a11y / vitest）。
- `TESTING.md` 单测断面刷新为 209 / 2018。
- `docs/optimization/current-baselines.json` 的 `frontend` 与 `source` 同批刷新（`docnum` 对账通过）。
- `stepby-vue/tests/e2e/RUN-RECIPE.md` 新增 §3.126（判据配方与本批六个变异）。

## §7 已知边界与后续

- **N-133-A**：告警下拉的截断提示只说"仅显示前 100 条"，未显示"共 N 条"——后端 `list` 已返回 `total`，下一批可在提示里带上总数（属体验增强，不影响"选不到"这一缺陷的闭环：远程搜索已能命中全部）。
- **N-133-B**：`DataScopeDialog` 的 `treeLoaded` 是"打开时"的就绪判定；对话框打开后树是只读的（数据不会在打开期间被清空），故不需要"打开后再失效"的通道。若将来加入"对话框内刷新树"，必须同步重置该 prop。
- **N-133-C**：`msgPref` 把"后端 200 但无 data"按"没读到"处理，保存保持禁用——这是刻意选择（偏好缺失时后端会返回默认对象；返回 null 意味着契约异常）。若后端将来刻意为新用户返回 204/空体，需同时改前端与契约测试。

## §6 提交面闭环（AGENTS ㊲）

- **提交前 `git write-tree`**：`19fe98660434d1f40d423fb212e8ea0be43a1916`；**提交后 `HEAD^{tree}`**：`42131051afd768ad3ae53a7f07036bc2967fce52` —— **不相等**，原因是 pre-commit 钩子（lint-staged = `eslint --fix` + `prettier --write`）改写了 `tests/e2e/RUN-RECIPE.md` 的 Markdown 表格对齐与一段折行（6+/6-）。
- **钩子只动了文档，没动生产码**：`git diff --stat <write-tree> <HEAD^{tree}> -- src vite.config.ts vitest.config.ts package.json` **为空** ⇒ 本节 §4 的 vitest / main / deep / a11y / perf 读数所测字节与提交字节逐字节相同，无需重建产物（入口仍为 `index-DTlHMo3z.js` / 162,757 字节）。
- **提交后重跑**：`vitest run` 在最终字节上 **209 文件 / 2018 例 EXIT=0**（`/tmp/b133_vitest_aftercommit.log`）。
- **lint-staged 备份**：`stepby-vue` 提交 `5317eeb` 留下 `2b24400a6c73d2981c47db24a5f6851edae68974`，其 `^{tree}` = `19fe9866…`（**正是提交前的被测树**），与 `HEAD^{tree}` 只差该 Markdown 一个文件 ⇒ 结构上未携带任何未提交内容；已 `git commit-tree HEAD^{tree} -p 32255fb -p 2b24400` 归档为 `7bf0084fa960d28d292e26b7cdb009508b7fceb0`（`refs/archive/lint-staged-backups` 前移），基线 `archived` 67 → **68 枚**、`dispositions` 69 条逐枚带证据。
- **悬挂审计**：三仓 **0 枚新增**（根仓 0 / axum 0 / vue 仅剩已登记的归档提交 `b4cf85f`），`dangling_audit.py` EXIT=0（`/tmp/b133_dang2.log`）。
- **三仓落点**：`stepby-vue` = `5317eeb`（树 `42131051…`）；根仓 = `f7e0dc0`（提交前 `git write-tree` 与提交后 `HEAD^{tree}` **均为 `c080fb93…`**，根仓钩子一字未改）；`stepby-axum` 零改动（仍是 b132 的 `6903737`，gitlink 未变）；`npm run check:embedded` 复核"入口 chunk=static/js/index-DTlHMo3z.js，.map=0，1021 个文件"（`/tmp/b133_check_embed.log`）。
