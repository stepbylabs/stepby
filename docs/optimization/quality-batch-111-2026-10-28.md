# 批一百一十一（b111）——剪贴板单一通道、指令真语义与浏览器级复制判据

- **轮次档位**：**增量轮**（下一次全量 = b120）。本轮只跑受影响链路与静态面；未整跑 main / deep / a11y / 80 把电池，理由见 §4.3（附文件集合证据）。
- **范围**：`stepby-vue`（11 个调用点、1 个新工具模块、1 个指令、3 个测试文件、e2e `main.mjs`）；`stepby-axum` **零改动**。
- **主题**：浏览器"能力"通道的第二族——剪贴板。b89 已把存储收成 `utils/webStorage` 一条通道，
  本轮把散在 11 个文件里的 11 份剪贴板写入实现收成 `utils/clipboard` 一条，并给指令补上
  "真实结果回调 + 跟住绑定值"两项语义；最后用 e2e 把"失败必须报失败 / 降级成功必须报成功"
  钉进真浏览器。

## 0. 本轮改了什么（一览）

| # | 面 | 原缺陷（诚实描述） | 落地 |
|---|---|---|---|
| T1 | 新增 `utils/clipboard.ts` | 全仓 11 份实现、姿势互不相同：3 份忽略 `execCommand` 返回值（假成功）、5 份只调 `navigator.clipboard`（非安全上下文永远复制不了）、1 份连存在性都没判（同步抛 `TypeError`）、1 份不自更新 | 单一实现：现代 API → 降级通道，返回**真实布尔**、**绝不抛错**、空文本判失败、降级后复原焦点 |
| T2 | `directive/common/copyText.ts` | 回调签名只有 `value`（调用方**只能**报成功）；没有 `updated` 钩子（切换语言页签后仍复制上一个文件）；失败无任何提示 | 回调改 `(ok, value)`；补 `updated`（值与回调都跟住）；无回调时失败弹 `common.copyFail`；卸载解绑保留 |
| T3 | `views/system/file/index.vue` | "复制链接"直调 `navigator.clipboard.writeText` 且 `Promise` 无人接住 ⇒ 自托管 `http://内网IP` 下事件处理器同步抛 `TypeError`，ErrorBoundary 接管，**整页被卸载** | 走通道，按布尔分支提示；e2e 加了"失败必须可见且表格还在"的回归锁 |
| T4 | `views/system/tenant/TenantDomainPanel.vue` | 只走现代 API，`else` 直接抛错 ⇒ http 部署下该按钮**永远复制不了** | 走通道；成功/失败按真实结果提示 |
| T5 | `monitor/frontendError/detail.vue`、`monitor/operlog/detail.vue` | 降级分支忽略 `execCommand` 返回值 ⇒ 剪贴板没写进去照样弹"复制成功" | 走通道；`ok` 分支提示（两页共 4 个按钮） |
| T6 | `tool/about`、`tool/build`、`tool/http-debugger`、`tool/shortcuts` | 只走现代 API（无降级），自托管 http 下四个工具页的复制入口全部失效 | 走通道，保留各自文案与 `errorHub` 上报口径 |
| T7 | `profile/patToken.vue`、`system/oauth/client/index.vue` | 这两处**原本语义正确**（有降级、看返回值），只是各写一份实现 | 并入单一通道，**无行为变化**（密钥类文案与分支原样保留） |
| T8 | `tests/e2e/main.mjs` | 复制按钮在全套 e2e 里零判据：假成功、无降级、整页卸载三种缺陷都只能靠人点 | 新增 `stubClipboard`/`restoreClipboard`/`waitToast`/`waitToastsCleared`；F66（指令路径）+3、F141（工具路径）+3，失败/成功/还原三向都判 |
| T9 | 测试 | 通道与指令此前无任何单测；静态面也没有"剪贴板只能走一条通道"的守卫 | `utils/clipboard.test.ts` 15 例 + `directive/common/copyText.test.ts` 10 例 + `utils/clipboard.guard.test.ts` 8 例 |

## 1. 立项依据（先量后写，逐条指到证据）

### 1.1 改造前清单：`git grep` HEAD 实测 11 个文件 / 11 份实现 / 17 个用户入口

| 类别 | 文件 | 实测形状 | 用户看到什么 |
|---|---|---|---|
| 假成功 | `directive/common/copyText.ts` | `isSuccess = document.execCommand('copy')` 算出来后**丢弃**，回调只传 value | 复制失败也弹"复制成功"（`totp` / `gen/preview` 两页） |
| 假成功 | `monitor/frontendError/detail.vue` | `else` 分支 `document.execCommand('copy')` 不看返回值，随后 `msgSuccess` | 同上（消息/堆栈两个按钮） |
| 假成功 | `monitor/operlog/detail.vue` | 同形状（参数/结果两个按钮） | 同上 |
| 无降级 | `tool/about`、`tool/build`、`tool/http-debugger`、`tool/shortcuts` | `try { await navigator.clipboard.writeText(…) }` | 非安全上下文下 `navigator.clipboard` 为 `undefined` ⇒ 抛错/失败，复制永远不成功 |
| 无降级 | `system/tenant/TenantDomainPanel.vue` | `if (navigator.clipboard?.writeText) … else throw` | 同上，只是失败提示是"操作失败" |
| 硬 TypeError | `system/file/index.vue` | `navigator.clipboard.writeText(fullUrl).then(…)`，无存在性判断 | 点一下"复制链接"，**整页被 ErrorBoundary 卸载** |
| 旧值 | `directive/common/copyText.ts` | 无 `updated` 钩子 | `gen/preview` 切换语言页签后复制的是上一个文件的内容 |
| 正确但重复 | `profile/patToken.vue`、`system/oauth/client` | 自带降级且看返回值 | 无缺陷，属"两份实现必漂"的隐患 |

17 个用户入口 = `totp` 1 + `gen/preview` 1 + `frontendError` 2 + `operlog` 2 + 文件页 1 +
OAuth 2 + 租户域名 1 + PAT 3（含创建后自动复制）+ 关于 1 + 构建 1 + HTTP 调试 1 + 快捷键 1。

### 1.2 为什么 e2e 不能用真实剪贴板当判据

headless 浏览器是否放行 `navigator.clipboard` 由浏览器策略/权限决定（安全上下文、焦点、
`clipboard-read/write` 权限）。把判据建在它上面，等于让门禁绿红由运行环境决定——AGENTS
测试门禁全景 前言 ④ 明令禁止。本批要证的也不是"浏览器会复制"，而是**我们这一侧的分支**：
两条通道都失败时必须报失败、降级返回 `true` 时必须报成功。所以 e2e 把两条通道都换成
页面内可控实现，产品代码与点击链路原样执行。

### 1.3 方括号写法：判据必须落在"掩码后仍然存在的痕迹"上

守卫第一版把 `document['execCommand']` 写成字面正则，合成用例**恒打不中**：`muteNonCode`
会把字符串内容抹成等长空格，掩码后的代码视图是 `document[          ]('copy')`。
改成"字符串键调用"形状 `document[<空白>](`（`/\bdocument\s*\[\s*\]\s*\(/`）后命中，
且不会误报 `document.querySelector`。这与 `webStorage` 那批"别名取值绕过字面判据"同族：
**判据读的是代码视图，形状必须按掩码后的样子设计**。

### 1.4 同时扫过并排除的面（不是"感觉没有问题"）

- `createObjectURL` / `revokeObjectURL`：`git grep` 实测 4 处创建、4 处撤销，成对存在，无泄漏。
- `Editor` 的 `clipboardData`：那是**粘贴读取**，不是写入通道；守卫判据只认 `navigator.clipboard`
  与 `document.execCommand`，并把该形状写进合成反例（不得误报）。
- i18n 文案里的 "clipboard"：字符串被掩码器抹掉，不参与判定（合成反例已钉）。
- 其余浏览器能力通道（`Notification` / `share` / `window.print`）本仓生产码零调用，不立项。

## 2. 判据（新增 3 个文件 / 33 例 + e2e 6 条）

### 2.1 单测（33 例）

| 文件 | 例数 | 锁的是什么 |
|---|---|---|
| `src/utils/clipboard.test.ts` | 15 | 现代 API 成功不碰降级；拒绝/同步抛错/形状残缺都**真的**换降级；`execCommand` 返回 `false`/`undefined`/非布尔真值一律 `false`（假成功回归锁）；两通道都不可用 ⇒ `false` 且不 reject；降级后 textarea 移除、焦点复原、复制源正确；空文本不写剪贴板；数字归一成字符串 |
| `src/directive/common/copyText.test.ts` | 10 | 回调拿到 `(true/false, 当前值)`；无回调时失败必弹 `common.copyFail`、成功不弹；`updated` 跟住值与回调；`null/undefined` 归一空串；卸载后点击不再写入；重复卸载不抛错；只挂 callback 分支不装监听 |
| `src/utils/clipboard.guard.test.ts` | 8 | 真实树 508 文件裸写 0 处；通道自身两条路径都在（掩码后判）；13 条接线反查（10 处 import + 2 处 `v-copyText` + 指令本体）；指令 `updated` 形状；7 种合成违规必抓（含可选链、`window.` 前缀、方括号、解构别名）；6 类反例不误报；**刀口活性 507/508 文件各 +1**（另 1 个纯展示 SFC 无 `<script>`，逐条核对成因） |

### 2.2 盘上变异证伪（四组，各只红自己那条腿；还原后 `diff -q` 逐字节一致 + `cp -p` 保留 mtime）

| 变异 | 期望红 | 实测 |
|---|---|---|
| M1 文件页加回 `navigator.clipboard.writeText(fullUrl)` | 守卫"真实树 0 处" | ✅ 点名 `views/system/file/index.vue:362（navigator.clipboard）` |
| M2 通道改成 `document.execCommand('copy'); ok = true`（丢弃返回值） | 单测三例 | ✅ `false` / `undefined` / 非布尔真值三例全红 |
| M3 指令 `updated` 体掏空 | 指令单测三例 + 守卫 `updated` 形状 | ✅ 三条 `updated` 用例 + 守卫"updated 必须真的刷新"同时红 |
| M4 通道把 `document.execCommand` 写成 `document['execCommand']` | 守卫"通道自身两条路径" | ✅ 该条红（同时证明方括号形状只在合成用例里判——通道文件本身在面外） |

### 2.3 e2e 判据（真浏览器，桩掉通道）

| 功能 | 新增 | 判什么 |
|---|---|---|
| F66 代码生成预览（指令路径） | 3 | 两通道都失败 ⇒ 弹"复制失败"且**弹窗还在**；降级返回 `true` ⇒ 弹"复制成功"；桩已还原 |
| F141 文件页（工具路径） | 3 | 同上，附加"**表格还在**"（旧实现此处整页被 ErrorBoundary 卸载）；桩已还原 |
| 辅助函数 | 4 | `stubClipboard`（返回是否装上，装不上即判红）/ `restoreClipboard`（返回是否还原）/ `waitToast`（按 `.el-message` 文案精确等，整页文本不算）/ `waitToastsCleared`（清场，见 §4.4） |

## 3. 边界与登记

- **动态拼接不判**：`document['exec' + 'Command']` 与任意表达式键属控制流可达性，静态判据不判
  （同 `e2e_flag_discipline` R1 的边界：判它要么误报一片、要么写成一堆特例）；由 review 兜底。
- **模板不进面**：与 `webStorage.guard.test.ts` 同前提（Vue 3 实例代理不回落全局对象，
  模板里取不到 `navigator`；`globalProperties` 也未挂它）。
- **真实剪贴板内容不判**：见 §1.2；e2e 判的是分支与提示，不是浏览器实现的复制。
- **两处无行为变化**：`patToken` / `oauth client` 只是并入单一通道，文案与分支未改。
- **toast 属信息性输出**：跑批汇总里的"可疑反馈 Toast ×2 复制失败"是本批**刻意构造的失败态**，
  只进报告 JSON（`suspiciousToasts`），不影响退出码；与既有负路径用例同类。

## 4. 本轮验证（增量口径）

### 4.1 静态与单测（最终字节）

| 面 | 命令 / 日志 | 结果 |
|---|---|---|
| 前端单测 | `npx vitest run` → `/tmp/b111_vitest2.log` | `Test Files 158 passed (158)` / `Tests 1651 passed (1651)`，27.76s，EXIT=0（相对 b110 **+3 文件 / +33 例**，逐条见 §2.1；这是**提交前 `prettier --write` + `eslint --fix` 之后**的权威轮，格式化前同数 32.76s `/tmp/b111_vitest.log`） |
| ESLint（全量） | `npx eslint .` → `/tmp/b111_eslint2.log` | **0 problems**，EXIT=0（格式化后复跑） |
| 类型检查 | `npx vue-tsc --noEmit` → `/tmp/b111_tsc2.log` | **0 error**，EXIT=0（格式化后复跑） |
| 断言棘轮 | `python scripts/e2e_assertion_scan.py --strict --baseline scripts/e2e-assertion-baseline.json` | 违规 **0 处** / `对账基线 0 → 当前 0：+0`，EXIT=0 |
| 旗标纪律 | `python scripts/e2e_flag_discipline.py` | 94 个 `.mjs`，EXIT=0 |
| e2e 套件形状锁 | `npx vitest run src/utils/e2eBrowserBoundary.guard.test.ts src/utils/e2eCwdPath.guard.test.ts` | 10 例全绿（扫描面 95 个 `.mjs` / cwd 0 处） |
| 产物新鲜度 | `node tests/e2e/build-freshness.mjs` | `✅ 产物新鲜且服务即产物`（入口 `/static/js/index-Bw1tVNAW.js` / **5,844,428** 字节；格式化后复跑同数） |
| 悬挂审计 | `python scripts/dangling_audit.py` + `--selftest`；`run-gates.py --only dangsynth --only dangaudit` | 三仓 0 / 0 / 0 枚、归档 45 枚逐枚核对、`SYNTH_OK` **38 条双向**；电池两把 `PASS 2 / FAIL 0 / UNRUN 0`（8s） |

产物重建：`npm run build:embedded` + `npm run sync:embedded`（20 个文件，跳过 0 个 `.map`）。
`stepby-axum` 未改：debug 后端用 `ServeDir` 服务 `frontend-dist`，**不需要重启**；同批
`build-freshness` 与四个浏览器入口的段首预检各自读到同一枚 chunk。

### 4.2 浏览器面（受影响 13 个功能 + 3 个 deep 模块）

主套件（**提交前格式化之后的权威轮**）：`_logs/b111_main_subset4.log`（EXIT=0，
`--feature=4,5,34,36,51,53,66,67,101,108,114,139,141`，06:45:48–06:51:01Z，段首预检"入口
`index-Bw1tVNAW.js` / 5,844,428 字节 — 新鲜且与服务一致"；汇总行 `总计: 147  通过: 147  失败: 0`，
工具栏 `点击落地失败：共 0 条（未被后续同键点击救回 0 条，形状 0 类）`）。格式化前同一子集另有一轮
`_logs/b111_main_subset3.log` = 147/147（06:34:25–06:39:40Z，同一枚 chunk），用于跨字节对照。

| 功能 | 覆盖页面 | 断言 |
|---|---|---|
| F0 | 注册表自检 | 1 |
| F4 / F5 | 操作日志列表与详情（复制参数/结果） | 4 / 13 |
| F34 | 关于系统（复制系统信息） | 10 |
| F36 | 快捷键中心（复制组合键） | 11 |
| F51 | OAuth 客户端（复制 clientId/Secret） | 24 |
| F53 | 前端错误页与详情（复制消息/堆栈） | 29 |
| F66 | 代码生成预览（**指令路径复制** +3） | 15 |
| F67 | 个人中心（资料/改密；PAT 入口所在页） | 7 |
| F101 / F108 / F114 | HTTP 调试器 / 表单构建 / 工具页 | 13 / 3 / 3 |
| F139 | 域名管理（复制验证值） | 6 |
| F141 | 文件管理（**复制链接** +3） | 8 |
| 合计 | 13 功能 + F0 | **147 / 147，❌0**，与汇总行 `总计: 147 通过: 147 失败: 0` 同源 |

点击落地采集：探针 OK（locator / `page.click` / `handle.click` 各 +1）；数据集
`full=false / modulesPlanned=modulesAttempted=13 / envNetworkAbort=0`；
`点击落地失败：共 0 条（未救回 0 / 形状 0 类）`。

deep：`M2 / M3 / M4` = **109 ✅ / ❌0 / EXIT=0**（`_logs/b111_deep_234.log`，133.9s；
逐模块 55 / 29 / 25，段首读到同一枚 chunk）。

### 4.3 未跑项与"为什么不跑"（按文件集合，不按"上次是绿的"）

| 面 | 结论 | 依据 |
|---|---|---|
| a11y 560 | 不跑 | 本批生产码改动全部落在 `<script>` 区间（11 个视图只改函数体），模板、`aria-label`、可访问名零改动；`a11y-full` 的判据面正是模板与可访问名 |
| 80 把门禁电池 | 不跑 | 未增删门禁（`run-gates.py --count` 仍 80），本轮改动不触碰电池任一脚本；受影响的静态判据已逐把单跑（§4.1） |
| 后端 libtest / fmt / clippy | 不跑 | `stepby-axum/**` 与 `migration/**`、`governance/**` 零改动（`git status` 可证），依赖关系上不受本批影响 |
| main 全量 144 | 不跑 | 增量轮口径；受影响 13 个功能已跑（§4.2）。新增 6 条断言 ⇒ **下一次全量轮预期 1272**（本轮不做全量实测，不把推算写成本轮数字） |

### 4.4 失败与修正（本轮真实发生，不是预设）

- **空跑一次不作数**：首轮 `b111_main_subset.log` 在 import 期退出（未带
  `STEPBY_TEST_USER`/`STEPBY_TEST_PASS`），零断言产生 ⇒ 按"空跑不作数"重跑。
- **新判据污染别人的判据**：F66 首跑 23/24，红的是既有"取消同步：0 Toast"——
  新加的"复制失败" toast 在 06:31:58 出现、既有判据在 06:32:00 数**当前可见**消息，
  `err=1`。修法不是放宽既有判据，而是**断言自己清场**：新增 `waitToastsCleared` 并在
  F66/F141 收尾等待消息自消；复跑 24/24（`b111_main_copy2.log`）。
  教训与 b85 的 `set_var` 同族：**验证行为会改变共享状态，副作用必须由制造者收走**。
- **`unmounted` 类型写宽**：`copyText.test.ts` 初版把 `unmounted` 也断言成两参数钩子，
  `vue-tsc` 报 `TS2554`（Expected 2 arguments, but got 1）⇒ 按真实签名收窄。

## 5. 收口

### 5.1 文档与基线

- `AGENTS.md`：新增前言 ㊹（掩码后的判据形状 / 断言副作用清场 / 桩必须还原）；更新 vitest 行
  （158 / 1651 与 +33 逐条）、main 行（b111 增量 147/147 + 下次全量预期 1272）、deep 行
  （M2/M3/M4 = 109/0）、悬挂行（本轮处置）。
- `TESTING.md`：新增 b111 条目（增量轮口径与未跑项）。
- `docs/optimization/current-baselines.json`：`frontend` 155/1618 → **158/1651**；
  其余沿用 b110 全量轮基线（本轮未整跑），`source` 写明这一点。
- `stepby-vue/tests/e2e/RUN-RECIPE.md`：新增 §3.114（剪贴板单通道配方：桩、清场、三向判据）。

### 5.2 三仓提交与树哈希

| 仓 | 提交 | 树哈希 | 证据 |
|---|---|---|---|
| `stepby-vue` | `4d44165` | `11bf84423be7ce7d11b8a1351c2a2818e179e62c` | 提交前 `git write-tree` 与提交后 `git rev-parse HEAD^{tree}` **逐字符相同** ⇒ pre-commit 钩子（lint-staged）在提交时一字未改；工作树 `git status` 为空 |
| 根仓 | `0457abd` | `b9520e8b9103e0bd1c945f9b63b0c542aad37af3` | 同上（根仓无钩子）；`stepby-vue` gitlink 一并前移到 `4d44165` |
| `stepby-axum` | `d1f65d5` | —（未变） | 本批零 Rust 改动（`git status` 为空）⇒ 不提交 |

提交前手动执行了钩子要做的事（`prettier --write` + `eslint --fix`，实际改写 3 个文件：`clipboard.guard.test.ts` /
`main.mjs` / `RUN-RECIPE.md`），然后**重建前的判据全部复跑**：vitest 全量 158/1651（27.76s）、
`vue-tsc` 0、`eslint .` 0、main 受影响 13 功能 147/147（`_logs/b111_main_subset4.log`，同一枚 chunk）、
`build-freshness` 通过。产物未变（本批格式化只碰测试与文档，不碰打包源）⇒ 无需重建 `frontend-dist`。

### 5.3 悬挂提交审计

- `stepby-vue` 提交 `4d44165` 时 lint-staged 留下备份 `426d29156c75f71f7f95de764f7aee1a54e180fe`。
  定性：`^{tree}` = `11bf84423be7ce7d11b8a1351c2a2818e179e62c`，与提交后 `HEAD^{tree}` **逐字符相同**，
  且 `git diff --name-only 426d291 HEAD` = **0 文件** ⇒ 结构上不可能携带未提交内容。
- 归档：`git commit-tree HEAD^{tree} -p 25bdee74 -p 426d291` → `c79b5cec`，再接一枚规范命名的
  `233d70baf06e79c3a1d644edb2022e984f96797d`（`archive: …`，第一父为 `c79b5cec`），
  `refs/archive/lint-staged-backups` 前移到 `233d70ba`；基线 `archived` **44 → 45 枚**，逐枚 `rev-list` 核对；
  证据写进 `dispositions`（45 条）后 `--update-baseline` 落盘。
- 复跑审计：三仓不可达提交 **0 / 0 / 0**，`✅ 无新增不可达提交`，归档覆盖 45 枚。

**本轮自曝并修好的判据缺陷（N-111-C）**：第一次归档提交的 subject 写成 `archive(lint-staged): …`，
而 `archived_backup_tips` 只认 `archive:` 前缀 ⇒ 这枚归档**对登记通道不存在**：`--update-baseline`
照打"基线已更新"而 `archived` 段仍是 44。这正是 N-107-F 的形状（归档事实没有生效路径），
只是换在"写法"这一层。修法两条并做：① 识别前缀放宽到 `archive`（`archive:` 与 `archive(...):` 都算，
`chore(archive):` 仍不算——它的备份当年是人工登记的）并写成具名函数 `is_archive_commit`；
② 新增反方向判据 `missing_archive_registrations`：归档引用里被识别到的备份若不在 `archived` 段，
**门禁直接红**并给出动作（先 `--update-baseline`，仍缺则检查 subject 约定）。自检 35 → **38 条双向**，
盘上变异：把 `426d291` 从基线 `archived` 段删掉 ⇒ 当场红并点名"1 枚已归档的备份没有登记进 archived 段"，
`cp -p` 还原后 `diff -q` 逐字节相同、复跑 0。

### 5.4 遗留与边界

- **N-111-A**：动态拼接的 `execCommand` 调用不判（§3 已登记；判它需要控制流分析）。
- **N-111-B**：e2e 只覆盖"工具路径"（F141）与"指令路径"（F66）两条代表性链路；
  其余 9 个调用点由静态守卫的接线反查 + 单测覆盖，未逐页加浏览器判据（避免 11 份近似断言）。
- **N-111-C（本轮已收口）**：见 §5.3 末段——归档命名约定与"归档了但没登记"的反方向判据。
