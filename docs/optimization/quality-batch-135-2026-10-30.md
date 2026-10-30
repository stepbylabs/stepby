# 批一百三十五（b135）质量台账 — 未保存内容的离开通道（对话框 Esc / 设计器返回）

- 批次：b135（增量轮；下一次全量为 b140）
- 日期：2026-10-30
- 范围：前端 `stepby-vue`（1 个新公共件 + 1 个新守卫 + 26 个文件 / 30 个对话框接线 + 流程设计器页面级保护 + `main.mjs` 新增 F156）；后端 `stepby-axum` 零改动
- 结论：把「改了一半按 Esc / 点 × / 点遮罩就静默丢弃」这一族从"每个页面各自记得"变成**一个公共件 + 一条静态守卫**；流程设计器补上第四条离开路径（「返回」按钮）。顺带修出两处真实缺陷：创建令牌成功后对话框从不关闭（重复点＝重复建令牌）、角色授权选人框的选中集不随打开归零（上一次没提交的勾选会被授给另一个角色）。盘上变异 4 条各自只红自己那条腿；受影响面 main 191/191、vitest 215 文件 / 2056 例、deep 4 模块 171✅、a11y 560/0、perf-budget 10/10。

## §0 一句话

**"页面看起来保存了"的反方向是"页面看起来什么都没发生"**：Element Plus 的 `closeOnClickModal` / `closeOnPressEscape` 默认都是 `true`，而 × / 遮罩 / Esc 三条通道在 `use-dialog.mjs:105-113` 里统一汇入 `handleClose()` → `beforeClose`；本仓改造前**只设 `:close-on-click-modal="false"`**，等于三条里只封了一条，键盘按一下 Esc 就把整张表单丢掉，且没有任何提示。全仓 HEAD 实测 **45 个表单类对话框里有 27 个（24 个文件）连 `:before-close` 都没绑**。

## §1 立项与取证（HEAD 实测）

### 1.1 Element Plus 的三条关闭通道汇入同一入口

- `node_modules/element-plus/es/components/dialog/src/dialog.mjs:137-138`：`closeOnClickModal: true` / `closeOnPressEscape: true` 是默认值。
- `.../dialog/src/use-dialog.mjs:105-113`：`handleClose()` 先调 `beforeClose`，未被拦截才 `close()` ⇒ **一个拦截点覆盖三条通道**。
- 页脚「取消」按钮是**程序内改 v-model**，根本不走 `beforeClose` ⇒ 必须单独走 `cancel()`；否则"取消"会绕过确认（这是本批 `useDialogDirtyGuard` 返回两个入口的原因）。

### 1.2 HEAD 断面的静态复算（一次性取证脚本，口径与守卫同源）

对 `git ls-tree HEAD` 的每个 `src/**/*.vue` 跑同一套解析（模板区 → 注释掩码 → `<el-dialog>` 深度配对 → 剔掉嵌套子块后判自己块内有没有 `el-form-item` → 属性切分读 `:before-close`）：

| 指标 | HEAD 实测 |
|---|---|
| `.vue` 文件 | 201 |
| 含 `<el-dialog>` 的文件 | 56 |
| 表单类对话框 | **45** |
| 缺 `:before-close` 的对话框 | **27**（分布在 24 个文件；3 个文件各 2 处） |
| 扣除只读查看器豁免（`notice/ReadUsers.vue`） | **26 个 / 23 个文件是真缺口** |

其中 `components/ExcelImportDialog/index.vue` **已绑** `:before-close`，但处理器只做"关闭时清空选择"、**没有脏判断** ⇒ 它不在 27 里，问题却一样（这正是守卫的已知局限写在代码注释里的原因：静态判据只管"有没有绑"，行为由单测与 e2e 承担；本批把它换成了 `useDialogDirtyGuard`）。

### 1.3 流程设计器：四条离开路径全裸奔

`src/views/flow/designer/index.vue` 的编辑态全部是内存态（节点、连线、条件只在点「保存」时 `buildGraphJson()` 落库）：

| 路径 | HEAD 行为 | 后果 |
|---|---|---|
| 点侧栏去别的页 | 无任何守卫（`git show HEAD:…` 里 `useUnsavedChangesGuard` / `confirmAction` / `handleBack` 命中数 **0**） | 整张画布丢失 |
| 刷新 / 关标签 | 同上 | 整张画布丢失 |
| 点「返回」按钮 | `:109` `@click="mode = 'list'"` 直通 | 整张画布丢失，且**连"切回列表"这个动作都不问一句** |
| 点「保存」后 | 落库成功才回列表 | 安全 |

### 1.4 顺带查出的两处真实缺陷（与本批同源："对话框的打开/关闭状态没人负责"）

- `views/system/user/profile/patToken.vue`：创建令牌成功后的 `.then` 只打开明文展示框，**从不关创建表单** ⇒ 用户点「完成」后落在仍开着、值还在的创建表单上，看起来像没成功；再点一次就**重复创建一枚令牌**。
- `views/system/role/selectUser.vue`：`show()` 只设 `roleId` 后 `getList()`，**`userIds` 不归零** ⇒ 上一次给角色 A 勾了人却没提交（取消 / Esc），接着给角色 B 授权时页面一个勾都没有，`handleSelectUser` 却把上次的 id 一起提交。

## §2 实施

### 2.1 公共件 `src/composables/useDialogDirtyGuard.ts`（新建）

```ts
useDialogDirtyGuard(visible, form, { onClosed }) => {
  snapshot, markSaved, beforeClose(done), cancel()
}
```

四个刻意的设计点：

1. **`beforeClose` 与 `cancel` 是两个入口**：EP 的三条通道都进 `beforeClose`，页脚「取消」是程序内改 v-model，只有 `cancel()` 能覆盖它。
2. **基准在 `visible` 变 true 的那一帧之后拍**（`watch(..., { flush: 'post' })`）：`form.value = data; open.value = true` 同 tick 时，基准必须是"用户看到的值"。`flush: 'post'` 与默认 `pre` 的差别**只有一个场景能区分**——打开时由另一条 pre 通道写表单（`@open` 自动填默认文件名正是这个形状），pre 会在那条通道之前拍基准 ⇒ 开窗瞬间判脏。这条由 `useDialogDirtyGuard.test.ts` 的组件级用例钉住（见 §3 变异 B）。
3. **`snapshot()` 是给"打开后异步/事件回填"的显式出口**：详情异步到达后赋值、`@open` 里自动填值、字段权限树异步载入，都必须在赋值后补一次，否则基准落后于界面。本批有 4 处用到：`CodeTypeDialog`（自动填文件名）、`TreeNodeDialog`（每次打开重置）、`role/index.vue`（字段权限 `handleFieldPerm().then` 回填）、`dict/data.vue`（详情异步）。
4. **与 `useCrudTable.beforeDialogClose` 的分工写进注释**：组合子承载的页面用它（快照时机在 `handleAdd`/`handleUpdate` 里），手写页与独立对话框组件用本件。两者语义相同、入口不同，不互相替代。

### 2.2 接线矩阵（26 个文件 / 30 个对话框）

按"每处四步"统一落地：`import` → `const { beforeClose, cancel } = useDialogDirtyGuard(...)` → 对话框加 `:before-close` → 「取消」按钮从 `visible = false` 改成 `cancel`。

| 类别 | 文件（对话框数） |
|---|---|
| 独立对话框组件 | `CodeTypeDialog`、`TreeNodeDialog`、`ExcelImportDialog`、`ExportDialog`、`UserPrefsDialog`、`role/DataScopeDialog`、`role/selectUser`、`user/profile/userAvatar` |
| 手写 CRUD 页 | `monitor/ip-location`(2)、`tool/reportBoard`、`system/role/index`（字段权限）、`system/webHook`（测试推送）、`system/dict/data` |
| 流程 / 报表 / 租户 | `flow/designer`(2)、`system/flow`(2)、`report/dataset`、`report/designer`、`system/report/SubReportSection`、`system/tenant/index`(2)、`system/tenant/TenantDomainPanel`、`system/tenant/nav` |
| 代码生成 / 用户安全 | `tool/gen/createTable`、`tool/gen/importTable`、`user/profile/passkeys`、`user/profile/patToken`、`system/dataRule` |

另：`views/system/notice/ReadUsers.vue` 是**只读查看器**（搜索框只改本地筛选、表格纯展示、无保存动作），进守卫的豁免表并写明理由；豁免必须**仍命中**，接上之后要报红提醒撤销。

`useCrudTable` 承载的 CRUD 对话框（17 个文件）本来就有 `beforeDialogClose`，不在本批范围内、也未改动。

### 2.3 流程设计器的页面级保护

- `useUnsavedChangesGuard(isEditDirty, …)`：路由离开 + `beforeunload` 两条通道（b113 已有实现，这里首次用在设计器上）。
- `currentSnapshot()` = `{flowCode, flowName, buildGraphJson()}`——**与落库口径同源**，不另立启发式；`markEditBaseline()` 在 `openEdit()` 末尾（`mode='edit'` 之后）拍。
- 新增 `handleBack()`：脏则 `confirmAction`，模板 `@click` 从 `mode = 'list'` 改为 `handleBack`。
- `useUnsavedGuard` 的确认框加 `customClass: 'app-unsaved-confirm'`：给 e2e 一个与语言无关的抓手（zh 的「确 定」带空格、en 是另一套词）。

### 2.4 顺带修复（§1.4）

- `patToken.vue`：成功后 `markCreateSaved()` + `createVisible.value = false`（先关表单再开明文框）。
- `selectUser.vue`：`show()` 里 `userIds.value = []`。

### 2.5 判据

1. **静态守卫** `src/utils/dialogCloseSemantics.guard.test.ts`（4 例）：采集面由事实派生（201 个 `.vue` / 45 个表单对话框，下限 180 / 40）；判定读**属性**不读子串（`splitTagAttrs`，注释里提到不算）；嵌套时先剔子块再判"自己有没有表单"；豁免表逐条自足理由 + **必须仍命中**；差异法活性（每个含对话框的真实文件插一条合成违规，命中必须恰好 +1）。
2. **e2e F156**（18 条）：对话框通道 ①–⑧（可达 / 打开 / 值落到 model / 脏态 Esc 弹确认 / 取消保留 / 确认关闭 / **未改动直接关**）；「返回」通道 ⑨–⑭（脏态弹确认 / 取消保留 / 确认回列表 / **干净态直接回列表** 的负对照）；侧栏通道 ⑮–⑱（脏态弹确认 / 取消保留 / 确认真的导航走）。
3. `main.mjs` 的两处配套：`dismissAllOverlays()` 认识 `.el-message-box.app-unsaved-confirm` 并点「确定」（否则任何页面的引导遮罩回收都可能被未保存确认挡住）；`backToList()` 补"回答离开确认框"分支（F133 的返回动作会撞上新语义）。

## §3 变异证伪（盘上 4 条，各自只红自己那条腿）

| 变异 | 落法 | 实测结果 |
|---|---|---|
| A 静态守卫腿 | 删 `monitor/ip-location/index.vue:170` 的 `:before-close="beforeConfigClose"` | 守卫**恰红「真实树」1 条**并点名 `views/monitor/ip-location/index.vue:166`；豁免 / 合成 / 活性 3 条保持绿。还原 `cp -p` + `diff -q` 逐字节一致（mtime 一并还原 19:04:34） |
| B `flush:'post'` 腿 | 删 `useDialogDirtyGuard.ts` 的 `{ flush: 'post' }`（退回默认 `pre`） | 第一版 9 条单测**全绿** ⇒ 说明这条属性没有载体；补一条**组件级**用例（打开时另一条 pre 通道自动填值）后，该变异**恰红这一条**、其余 9 条全绿。还原后 10/10 绿 |
| C 页面级守卫腿 | `useUnsavedChangesGuard(isEditDirty, …)` → `() => false` + 重建产物 `index-BS6rt6gR.js` | F156 **恰红 ⑯⑰⑱**（侧栏通道），对话框 ①–⑧ 与「返回」 ⑨–⑭ 全绿 ⇒ 两条通道互不顶班 |
| D 「返回」按钮腿 | 模板改回 `@click="mode = 'list'"` + 重建产物 `index-epr6u4SR.js` | F156 **恰红 ⑪⑫⑬**（脏态直接回列表、不弹确认），其余 16 条全绿（含 ⑭ 干净态负对照与 ⑯–⑱ 侧栏） |

B 的自曝值得记下来：**第一版变异全绿时，先怀疑判据没有载体，而不是"这个属性不需要"**——`flush:'pre'` 与 `'post'` 在"没有组件、只 await nextTick"的用例里毫无差别，而真实产品里 `@open` 回填正是 pre 通道；补的用例同时成为 `CodeTypeDialog` / `TreeNodeDialog` 两处显式 `snapshot()` 的对照。

## §4 验证矩阵（增量轮：本批变化 / 受影响 / 收口静态与数据面）

| 判据 | 读数 | 凭证 |
|---|---|---|
| vitest 全量（最终字节） | **215 文件 / 2056 例全绿**，EXIT=0 | `/tmp/b135_vitest_full.log` |
| `vue-tsc --noEmit` | EXIT=0 | `/tmp/b135_vuetsc_final.log` |
| `eslint`（31 个改动文件） | EXIT=0、**0 warning**（首轮 4 条 `markSaved` 未使用 ⇒ 删解构而非留警告） | `/tmp/b135_eslint_final2.log` |
| `prettier --check`（31 个改动文件） | 全部符合 | `/tmp/b135_prettier_check.log` |
| 前端产物 | 入口 `index-C72Q3afJ.js` / 162,798 字节 / 1026 个文件，`.map` 0 | `b135_build_final.log` |
| `perf-budget` | **10/10**：首屏 433.1/480KB(gzip)（b133 432.6）、CSS 34.9/40、全部 JS 1883.9/1950、单 chunk 258.4/300、两枚哨兵 0 | `/tmp/b135_perfbudget.log` |
| main 受影响面（17 功能） | **191/191 通过 / ❌0**，段首预检"入口 `index-C72Q3afJ.js` / 162,798 字节 — 新鲜且与服务一致"；F156 18 条 + F0 注册表自检（156 项，编号 1..156） | `/tmp/b135_main_final.log` |
| deep 定点 M1/M2/M79/M85 | **171 ✅ / ❌0**（86 / 55 / 17 / 13），EXIT=0，295.6s | `/tmp/b135_deep.log` |
| a11y 全站 | **56 路由 / PASS=560 / FAIL=0**，`A11Y_EXIT=0`（本批改了 20+ 页面与全局确认框，按"全局件"全站复跑） | `/tmp/b135_a11y.log` |
| 静态/文档面 13 项 | `mdtable` / `headingsynth` / `heading` / `docnumsynth` / `docnum` / `recover` / `assertscan` / `flagdisc` / `nclaimsynth` / `nclaim` / `pcdisc` / `dangsynth` / `dangaudit` 全 PASS | `/tmp/b135_gates_static.log` |
| `tenant --full --gate` | PASS（全量扫 **538** 文件 / 候选 8 / 基线差集 0） | `/tmp/b135_tenant.log` |
| backendlog | **UNRUN（EXIT=2）**：窗口 11:40–11:55Z 与本轮仅 4 模块的分段轮流量不相交 ⇒ 判据自己判"本轮不作数"并写出需要的动作（跑一轮**全量** deep） | `/tmp/b135_backendlog2.log` |
| operlog | **UNRUN（EXIT=2）**：同一口径闸；窗口内 78 条操作 / 失败 7 条（均已登记），但口径闸排在内容闸之前 | `/tmp/b135_operlog.log` |

后端零改动 ⇒ `libtest` / `clippy` / `fmt` / `docgate` 结构性不受影响（下一轮全量 b140 重跑）。

## §5 文档与基线

- `AGENTS.md`：main 行 → 156 功能（新增 F156 18 条判据，断言总数仍记 b130 全量轮断面 1322，**预期 1340** 并标注未重跑全量）；vitest 行 → 215 文件 / 2056 例；门禁表新增本批"断言"不在电池里（守卫随 `vitest` 跑，不新增条目 ⇒ 仍 82 把）。
- `TESTING.md`：同步同两处数字（由 `docnum` 派生项对账）。
- `docs/optimization/current-baselines.json`：`frontend` 213/2042 → **215/2056**，`main.features` 155 → **156**（`checks` 保持 1322 并在 `source` 里写预期 1340）。
- `stepby-vue/tests/e2e/RUN-RECIPE.md`：新增 **§3.128**「未保存内容的离开通道：三条配置要点与四条变异配方」。

## §6 提交面闭环（AGENTS ㊲）

1. 先手跑钩子要做的事（`prettier --write` + `eslint --fix`），再重建产物（`build:embedded` + `sync:embedded`），再在**最终字节**上跑整轮判据。
2. 提交前 `TB=$(git write-tree)` = **`9e9b6052c63f48c0ae3fb94325c0aae64ac136db`**，提交后 `git rev-parse HEAD^{tree}` **逐字符相同** ⇒ lint-staged（本次实际跑了 31 个 `*.{ts,tsx,vue,js,mjs,cjs}` + 1 个 `*.md`，`eslint --fix` / `prettier --write` 全绿）**一字未改**，"被测的树"就是"提交的树"；提交后工作树干净。
3. lint-staged 备份 **`d36a04b`** 定性：`^{tree}` = `9e9b6052…`（与提交前后 `HEAD^{tree}` 逐字符相同）、`git diff --name-only d36a04b HEAD` = **0 文件** ⇒ 结构上未携带任何未提交内容；`git commit-tree HEAD^{tree} -p 71a1bcc -p d36a04b` 生成新归档 tip **`f2ea967`**，`refs/archive/lint-staged-backups` 前移（`rev-list` 覆盖 **70** 枚），证据写进 `dispositions`（71 条）后 `--update-baseline` 落盘，复跑 `dangling_audit.py` ⇒ **三仓均无新增不可达提交**（剩余 1 枚 `b4cf85f` 是基线内已登记的归档提交）。
4. 三仓提交：`stepby-vue` **`37ed6e5`**（32 文件 / +1343 −51）；根仓 **`5e66c76`**（台账 + AGENTS + TESTING + 基线）、**`368ae8a`**（前移 `stepby-vue` 指针）、**`ec0d435`**（悬挂基线）；`stepby-axum` 零改动、无提交。根仓 `TB` 与各自 `HEAD^{tree}` 亦逐字符相同（`20e34833…` / `04fff4a5…` / `adda07f7…`）。


## §7 已知边界与待处置

- **裁剪框的缩放/旋转不单独计入脏**（`userAvatar.vue`）：基准取"打开那一刻的 `options.img`"，即"换过图片才算脏"。把预览动作也算脏会让每次微调都弹确认（噪声），属刻意取舍，写在守卫注释与文件注释里。
- **静态守卫只管"有没有绑属性"**，不管处理器是否真的比较了脏值：`ExcelImportDialog` 改造前正是"绑了但没判"的形状。行为侧由 `useDialogDirtyGuard.test.ts`（10 例）与 F156（18 条）承担，两条腿各自被变异证伪。
- **`useCrudTable` 承载的 17 个 CRUD 对话框不在本批采集面内**（它们已有 `beforeDialogClose`）；若哪天组合子的快照时机改成异步，需要另一条判据盯着——当前由 `useCrudTable` 自己的用例与 F52/F108 等 CRUD 功能覆盖。
- **`beforeunload` 的文案由浏览器决定**（规范不允许自定义），e2e 无法断言提示语，只断言"脏时 `beforeunload` 被 `preventDefault`"（`useUnsavedChangesGuard.test.ts` 已有）；设计器侧的刷新提示因此不列入 F156。
- 台账自身 §3 变异 B 的教训已写进 RUN-RECIPE §3.128：**判据绿着死时先补载体，再决定要不要删属性**。
