# 批一百三十六（b136）质量台账 — 「上次的选择」冒充了「这次的选择」（工具页跨开窗残留 + 抽屉关闭语义）

- 批次：b136（增量轮；下一次全量为 b140）
- 日期：2026-10-30
- 范围：前端 `stepby-vue`（4 个视图修复 + 3 个新测试文件 + 关闭语义守卫扩 `el-drawer`）；后端 `stepby-axum` 零改动
- 结论：把 b135 立的「覆盖层关闭必须问一句」补到 `el-drawer`，并清掉工具页三处**跨开窗残留**——它们共同的特征是：界面显示的是"这一次的输入"，而提交/生成用的是"上一次留下的值"。盘上变异 **8 条**各自只红自己那条腿（MUT4B / MUT5 各 2 条红，同属一条腿），全部 `cp -p` 还原且 `diff -q` 逐字节一致；受影响面 main 6 功能 **42/42**（3 SKIP）、deep 5 模块 **74✅/0❌**、a11y 3 路由 **30/0**、vitest **218 文件 / 2066 例**、perf-budget **10/10**、静态与文档面 **11 项 PASS**、`tenant --full --gate` PASS。

## §0 一句话

**"页面看起来是什么"和"实际提交了什么"必须同源**：`destroy-on-close` 重建表格时 Element Plus **只在选中集非空才 emit `selection-change`**，于是"上次勾的表"在屏幕上消失、却仍留在 `tables` 里；节点值类型与代码形态则相反——上一次的单选留在页面上，用户以为那是默认值。抽屉这一侧是同一句话的另一面：`el-drawer` 的属性与关闭链路整体复用 `dialog`，b135 的守卫却只扫了 `<el-dialog>`。

## §1 立项与取证（HEAD / 运行库实测）

### 1.1 本轮先做了一遍"是否还有更好的解法"的勘察（逐项结论）

| 候选面 | 实测结论 | 处置 |
|---|---|---|
| 时间格式化 `parseTime` | UTC 与本地口径已分开处理，无隐式偏移 | 不动 |
| 列表排序参数 | 后端按白名单映射列名，无注入面 | 不动 |
| `update_time` 维护 | 仓储层写入路径完整覆盖 | 不动 |
| 权限缓存失效 | 授权/菜单变更后的 `perm_cache` 失效接线完整 | 不动 |
| 安全响应头 / 幂等中间件 | 均已接线并有集成用例 | 不动 |
| `useCrudTable.getList` | 已有 `loadError` + `createLatestGuard` + `finally` 关 loading | 不动 |

### 1.2 四处真实缺陷（HEAD 断面，均已复现）

| # | 站点 | HEAD 行为 | 后果 |
|---|---|---|---|
| 1 | `views/tool/gen/importTable.vue` `show()` | 只 `getList()`，**不归零 `tables`**；表格 `destroy-on-close` 重建后 EP 只在选中集非空时 emit `selection-change`（`element-plus/es/components/table/src/store/watcher.mjs`），**不补发 `[]`** | 上次勾过、这次一个都没勾 ⇒ 屏幕空白但 `tables` 仍是旧值，点确定**再导一遍上次的表** |
| 2 | 同上 `handleImportTable` | 无在途闸、无 loading | 连点两次发两次 `POST /tool/gen/importTable` |
| 3 | 同上 失败分支 | 页面 `.catch(msgError)` + 拦截器 `errorHub.report` 各弹一条 | 同一次失败两条提示（b125 §(d)「同一次失败只许一条提示」的反例） |
| 4 | `views/tool/build/TreeNodeDialog.vue` | `onOpen` 不复位 `dataType`；数字值走 `parseFloat`，NaN 时**静默 return** | 上次选「数字」后这次输入 `001` 被静默改成 `1`；`12abc`→12、`0x10`→0；非法值点确定**毫无反应** |
| 5 | `views/tool/build/CodeTypeDialog.vue` | `onOpen` 只（在需要时）重置 `fileName`，`type` 沿用上次 | 上次选了「弹窗(dialog)」⇒ 这次"复制代码 / 下载文件"产出的仍是弹窗形态，而对话框里只有一个小单选提示 |
| 6 | `views/system/scimGroup/index.vue` 编辑抽屉 | 未绑 `:before-close` | ×/遮罩/Esc 静默丢弃刚改的映射类型与绑定目标 |
| 7 | 同上「取消」按钮 | `@click="editVisible = false"` 直接置假 | 即使补了 `:before-close`，「取消」也会**绕过**未保存确认 |

第 6/7 条的根因是采集面：`dialogProps` 被 `drawerProps` 整体展开（`element-plus/es/components/drawer/src/drawer.mjs:2,4`），`useDialog` 的 `handleClose()` 统一走 `beforeClose`（`dialog/src/use-dialog.mjs:105-113`），默认值 `closeOnClickModal: true` / `closeOnPressEscape: true`（`dialog/src/dialog.mjs:135-136`）——**dialog 与 drawer 是同一条关闭链路**，而 b135 的守卫只扫 `<el-dialog>`。

### 1.3 三个候选按 ⑯(c) 主动否决（前置条件不成立，加了就是噪声）

- **`Crontab` 选择器弹窗**：它是"选一个值带回父组件"的选择器，取消即丢弃是契约的一部分，不是"未保存的编辑"——加脏保护等于每次取消都要确认。
- **表单构建器页面级离开保护**：页面自带默认示例组件，画布在进页时**本来就不是空的**；而 main 套件无 `beforeunload` 处理器，F108 结束时画布非空会阻塞下一功能的导航。登记为 **N-136-A**。
- **`empty()` 后 `activeData` 悬空**：`RightPanel` 由 `:show-field="!!drawingList.length"` 门控，画布清空时属性面板不渲染，**不存在读悬空对象的路径**（源码事实证伪，不改）。

## §2 实施

### 2.1 `views/tool/gen/importTable.vue`（3 处）

```ts
function show(): void {
  tables.value = []      // ← 选择集随开窗归零（EP 不补发 selection-change，注释写明出处）
  getList()
  visible.value = true
}

function handleImportTable(): void {
  if (importBusy) return           // 同步闸：loading 是响应式的，同一 tick 的第二次点击看不到它
  ...
  importBusy = true; importing.value = true
  importTable({ ... })
    .then((res) => { modal.msgSuccess(res.msg); if (res.code === 200) { markSaved(); visible.value = false; emit('ok') } })
    .catch((err: unknown) => { if (import.meta.env.DEV) console.error('[gen/importTable] import:', err) })
    .finally(() => { importBusy = false; importing.value = false })
}
```

- 失败提示改由拦截器统一给出（`errorHub.report`，见 `utils/request.ts:499`），此处只留痕；`finally` 保证失败后闸释放、可重试。
- 按钮加 `:loading="importing"`（可见反馈）。

### 2.2 `views/tool/build/TreeNodeDialog.vue`（2 处）

- `onOpen()` 增加 `dataType.value = 'string'`，并在复位之后 `snapshot()`（复位发生在开窗基准之后，不重拍会"一开窗即判脏"）。
- 数字校验从 `parseFloat` 换成**严格十进制**（`/^-?\d+(\.\d+)?$/`，先 `trim`），非法时 `modal.msgError(t('build.treeNodeDialog.validate.valueMustBeNumber'))` 并复位 `submitLoading`——原实现是**静默 return**。

### 2.3 `views/tool/build/CodeTypeDialog.vue`（1 处）

```ts
function onOpen(): void {
  formData.value = { fileName: undefined, type: 'file' }
  if (props.showFileName) formData.value.fileName = `${+new Date()}.vue`
  snapshot()
}
```

### 2.4 `views/system/scimGroup/index.vue`（抽屉关闭语义）

```ts
const { beforeClose: beforeEditClose, cancel: cancelEdit } = useDialogDirtyGuard(editVisible, editForm)
```

模板：`:before-close="beforeEditClose"`，「取消」改 `@click="cancelEdit"`。

### 2.5 判据

- `src/utils/dialogCloseSemantics.guard.test.ts` 扩面：新增抽屉采集（`blocksOf(text,'el-drawer')`）、`DRAWER_ALLOWLIST`、`MIN_FORM_DRAWERS = 2`、`missing[].tag`；新增第 4 条判据「**取消按钮不得绕开 before-close**」（纯函数 `modelVar()` / `hasBareClose(body, varName)`，`@click="x = false"` / `@click="x.value = false"` 两种形态）。真实树：**201 个 `.vue` / 45 个表单对话框 / 2 个表单抽屉 / 未绑 2 处（`notice/ReadUsers.vue` 只读查看器、报告设计器属性抽屉——就地编辑 `activeData` 即时生效，均豁免且理由自足）**；已绑 `:before-close` 的覆盖层块内**裸关闭 0 处**（全仓 51 处 `:before-close`）；27 个消费 `useDialogDirtyGuard` 的视图 **0 处**。合成用例 9 条（4 dialog + 2 drawer + 注释里提到不算 + 整块注释不算 + 嵌套外层不吞内层）。
- 新增组件级单测 3 个文件 **9 例**：`importTable.test.ts` 4（正控真发请求 / 重开不带旧选择 / 双击只发一次 / 失败只留一条提示且闸释放）、`treeNodeDialog.test.ts` 3（类型复位保 `001` / 非数字必提示 / 严格十进制拒 `12abc`·`0x10`）、`codeTypeDialog.test.ts` 2（形态复位 / 文件名每次重生成）。

## §3 变异证伪（盘上 8 条，逐条只红自己那条腿）

| 变异 | 改回缺陷形状 | 红在哪条 | 计数 |
|---|---|---|---|
| MUT1 | 开窗不归零 `tables` | importTable「重开不带旧选择」 | 1 failed / **3 passed** |
| MUT2 | 拿掉 `if (importBusy) return` | importTable「双击只发一次请求」 | 1 failed / **3 passed** |
| MUT3 | 失败分支改回 `modal.msgError(...)` | importTable「失败只留一条提示」 | 1 failed / **3 passed** |
| MUT4 | 删掉 `dataType.value = 'string'` | treeNodeDialog「类型随开窗复位」 | 1 failed / **2 passed** |
| MUT4B | 校验退回 `parseFloat` + 静默 return | treeNodeDialog「非数字必提示」+「严格十进制」 | **2 failed** / 1 passed（同一条校验腿） |
| MUT5 | 删掉 `formData.value = {…}` 复位 | codeTypeDialog 两条（形态复位 + 文件名重生成） | **2 failed**（同一条复位腿） |
| MUT6 | 抽屉删掉 `:before-close` | 守卫「真实树：缺 before-close 的覆盖层为 0」 | 1 failed / **4 passed** |
| MUT7 | 「取消」改回 `@click="editVisible = false"` | 守卫「取消按钮不得绕开 before-close」 | 1 failed / **4 passed** |

八条均 `MUT_APPLIED=YES occurrences=1`、`RESTORED_BYTE_IDENTICAL=YES`；还原后 `build-freshness` 复跑 **EXIT=0**（入口 `index--BTYWZT1.js` / 162,722 字节）⇒ 变异没有把源码 mtime 留在产物之后（㉖）。

## §4 验证矩阵（增量轮：本批变化 / 受影响 / 收口静态与数据面）

| 面 | 读数 | 凭证 |
|---|---|---|
| vitest（最终字节，格式化之后） | **218 文件 / 2066 例** EXIT=0 | `/tmp/b136_vitest_final.log`（相对 b135 的 215/2056 **+3 文件 / +10 例** = 三个新文件 9 例 + 守卫 4→5 例） |
| `vue-tsc --noEmit` / `eslint`（10 个改动文件）/ `prettier --check` | 全部 EXIT=0 | `/tmp/b136_vuetsc_final.log`、`/tmp/b136_eslint_final.log`、`/tmp/b136_prettier_final.log` |
| 构建 + 镜像 + 产物新鲜度 | 入口 `/static/js/index--BTYWZT1.js` / **162,722 字节** — 新鲜且与服务一致 | `/tmp/b136_freshness.log` |
| main 受影响 6 功能（F66 / F92 / F101 / F108 / F118 / F119） | **42 通过 / 0 失败 / 3 SKIP**（F0 1 + F66 15 + F92 3 + F101 13 + F108 3 + F118 5 + F119 2；3 条 SKIP 全为 SCIM 前置：无 `SCIM_BEARER_TOKEN`、无组数据行，与 b103/b127 同因） | `/tmp/b136_main_subset.log`，段首预检同读入口 `index--BTYWZT1.js`；clickfail **0 失败 / 0 未救回 / 0 形状** |
| deep 定点 5 模块（M3 / M15 / M17 / M72 / M76） | **74 ✅ / 0 ❌**（29 / 14 / 10 / 10 / 11）EXIT=0 | `/tmp/b136_deep_subset.log`；M15/M17 正是在 `/tool/build` 上开 `TreeNodeDialog` / `CodeTypeDialog` 的模块 |
| a11y 3 条受影响路由（`/tool/build`、`/tool/gen`、`/system/oauth/scimGroup`） | **各 10/10，合计 30 / 0 FAIL** | `/tmp/b136_a11y_{build,gen,scim}.log` |
| perf-budget | **10/10**（首屏 432.9 / 480KB gzip、CSS 34.9 / 40、全部 JS 1883.8 / 1950、单 chunk 258.4 / 300、两枚哨兵 0） | `/tmp/b136_perf.log` |
| 静态与文档面 11 项（mdtable / headingsynth / heading / docnumsynth / docnum / recover / assertscan / flagdisc / nclaimsynth / nclaim / pcdisc） | **PASS 11 / FAIL 0 / UNRUN 0** | `/tmp/b136_gates_static.log` |
| `tenant --full --gate` | PASS（全量扫 **538** 文件 / 候选 8 条 / 基线差集 **0**，R6=1 R8=7） | `/tmp/b136_tenant.log` |
| `deps:check` | 无重复依赖（68 条声明） | `/tmp/b136_deps.log` |
| backendlog / operlog | **诚实 UNRUN（EXIT=2）**：窗口 `12:26–12:33Z` 与最近一次全量轮自证窗口不相交，窗口内只有分段轮流量（5 模块 `12:29:06 → 12:31:52Z`）⇒ 按 ㊱ 不作数，文案点名"跑一轮全量 deep-e2e（分段轮不算）" | `/tmp/b136_backendlog.log`、`/tmp/b136_operlog.log` |
| 门禁电池 | **未整跑**（增量轮；未增删门禁，仍 82 把） | 本批影响面已逐把实跑（见上） |

## §5 文档与基线

- `AGENTS.md`：main 行补 b136 受影响 6 功能 42/42（3 SKIP，注册表 156 不变、断言总数仍 b130 全量断面 1322）；vitest 行由 215/2056 刷新为 **218/2066**；deep / a11y 行的"本批定点"上下文补 b136。
- `TESTING.md`：前端单测现状行刷新为 218 / 2066（+3 文件 / +10 例）。
- `docs/optimization/current-baselines.json`：`frontend.files=218` / `frontend.cases=2066`，`source` 追加 b136 段。
- 本台账 + `docs/optimization/current-baselines.json` 由 `docnum` 与 `docnumSynth` 双向对账（`mdtable` / `heading` 同批复跑）。

## §6 提交面闭环（AGENTS ㊲）

- **钩子先手跑**：提交前对 10 个改动 / 新增文件手跑 `eslint --fix` 与 `prettier --write`（两把 EXIT=0），前后两次 `git diff` 的 sha256 均为 `6f4bbe4e17620fc161b99ec48b1e249b7a5d933a307ed0cffe94d507ded00a69` ⇒ **钩子对这批字节一字未改**，无需重建产物。
- **树哈希**：`stepby-vue` 提交前 `TB=04c64c35e28263ee5b051dc76ab47bbec22cc1b2`，提交 **`d65367b`** 后 `HEAD^{tree}` 同为 `04c64c35…`；根仓 `TB=eb5478ed935dbdc87acc1d091e83f222abb7144b`，提交 **`8f77a79`** 后 `HEAD^{tree}` 同为 `eb5478ed…`（根仓无钩子）。
- **产物**：源码字节未变 ⇒ 产物仍是浏览器三路读到的那一枚；`build-freshness` 复跑 **EXIT=0**（入口 `/static/js/index--BTYWZT1.js` / 162,722 字节 — 新鲜且与服务一致）。
- **悬挂提交**：本次提交新留下 1 枚 lint-staged 备份 **`bba1d6b`**——其 `^{tree}` = `04c64c35…`（与提交前 `git write-tree` 及提交后 `HEAD^{tree}` 逐字符相同）且 `git diff --name-only bba1d6b HEAD` 为 **0 文件** ⇒ 结构上未携带任何未提交内容；已用 `git commit-tree HEAD^{tree} -p <旧 tip> -p bba1d6b` 并入 `refs/archive/lint-staged-backups`（archived **70 → 71** 枚），证据写进 `dispositions`（72 条）后走 `--update-baseline` 登记通道落盘，复跑审计 **0 枚新增**（`/tmp/b136_dang2.log`）。
- **stepby-axum 零改动**（`git status` 干净，本批未触碰后端与嵌入产物）。

## §7 已知边界与待处置

- **N-136-A**：表单构建器**页面级**离开保护（切路由 / 刷新的未保存确认）仍未做。前提不成立：页面进页即带默认示例组件，"画布非空"不能当脏判据；且 main 套件无 `beforeunload` 处理器，F108 结束时的非空画布会阻塞后续功能导航。要做必须先有"脏"的显式定义（用户操作过而非默认填充）。
- **N-136-B**：scimGroup 抽屉的脏保护**没有浏览器级判据**——F118/F119 的编辑链路因本环境无 SCIM 组数据行（组由 IdP 同步产生）而 SKIP。当前由 `useDialogDirtyGuard.test.ts`（组件级）+ 关闭语义守卫（静态）+ 守卫的合成 drawer 用例覆盖；有组数据的环境应补一条 Esc 通道的 e2e。
- **N-136-C**：`Crontab` 选择器弹窗按 ⑯(c) **刻意不加**脏保护（选择器语义）。
- **N-136-D**：两处豁免（`notice/ReadUsers.vue` 只读对话框、报告设计器属性抽屉）——后者就地编辑 `activeData`、改动即时生效，关闭不需要确认；守卫的豁免表要求"每条必须仍命中 + 理由 ≥12 字符且禁指代"。
