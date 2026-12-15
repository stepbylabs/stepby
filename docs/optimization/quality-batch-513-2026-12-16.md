# 质量批次 b513 — 同意状态回退、头像换址回退、导出同步异常收口与初始开窗基准

- 日期：2026-12-16
- 起点：根 `0e9b9cb` / 前端 `8f75761` / 后端 `459c3ac`（三仓 clean）
- 性质：前端存储/媒体降级、导出守卫与对话框关闭语义；后端零改动

## 1. 扫描取证

本轮沿着 b512 之后的共享工具、composable 与调用链路继续全面扫描（含 `utils/*`、`composables/*` 与导出/头像/对话框调用点），重点核对“双通道存储降级是否真的会回退”“元素复用后的一次性守卫是否过粘”“按钮 loading 闸在同步异常下是否有出口”“组件初始即打开时基准是否建立”：

| 扫描面 | 结果 | 判定 |
| ---------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------- |
| `utils/cookieConsent.ts::readConsentState` | 只有 `!raw`（本地键不存在）时才读 cookie；本地存在但内容损坏时直接返回 `defaultState()` | 本地键被写坏/截断/存成非对象 JSON 时，即使 cookie 腿仍保存着用户的有效同意决定，也会被丢回未决策 |
| `utils/avatarFallback.ts::createAvatarErrorHandler` | 布尔 `data-avatar-fallback` 一旦置位永久不再回退，第二次 error 直接摘除 `src` | 同一 `<img>` 复用并换成新头像地址后若新地址加载失败，不尝试回退图而直接变空图 |
| `utils/request.ts::download` | `ElLoading.service()` 与 `service.post()` 在 Promise 链之外，未包裹同步异常 | loading 构造或请求构造同步抛错时遮罩不关闭，且抛给调用方而不是给出 `Promise<boolean>` 失败结局 |
| `composables/useExport.ts::handleExport` | `downloadLoading` 只在 Promise 的 `.finally` 复位 | `download()` 同步抛错时同步重入闸永久为 true，本页导出再也点不动 |
| `composables/useCrudTable.ts::exportRaw` | `exportLoading` 与 300ms `notifyStart` 定时器只在 Promise 的 `.finally` 清理 | 同上；同步抛错后 loading 永真，300ms 后还会弹出“导出中”悬挂提示 |
| `composables/useDialogDirtyGuard.ts` | 仅监听 `false → true` 的打开跃迁，初始 `visible=true` 不拍基准 | 组件以打开状态挂载时未改动直接关闭也弹未保存确认（基准为空串，任何表单 JSON 都判脏） |
| `composables/useVisibilityPause.ts` | 使用 `watch` 但未显式从 `vue` 导入 | 仓内 Vue 全局 API 由 unplugin-auto-import 提供（同族 `useMenuFavorites`/`useRecentViews` 亦同），非运行期缺陷，按既有约定不改 |

## 2. 缺陷取证

- `cookieConsent.readConsentState` 先 `getItem(CONSENT_KEY)`，仅 `if (!raw)` 才进入 cookie 解析分支。`readConsentState` 随后对 `raw` 走 `JSON.parse`，`catch` 直接 `return base`；对 `null`、数组、数字、字符串等合法但非对象 JSON，旧代码同样落到默认态。`writeConsentState` 本来就是 localStorage + cookie 双写，b448 的单测只覆盖了“localStorage 被清空（键不存在）”场景，未覆盖“键存在但内容损坏”。因此一旦本地键被截断、被其他脚本写成非同意 JSON 或配额写坏，用户在有效 cookie 里的 rejected/accepted 决定会被当作未决策。
- `avatarFallback` 的 `AVATAR_FALLBACK_FLAG` 是纯布尔终态标记：第一次头像失败标记 1 并切到回退图，回退图失败后摘除 `src`；之后 DOM 元素被 Vue 复用、用户上传新头像或重新登录换图，新地址首次加载失败时处理器只看到 flag=1 就再次摘除 `src`，从不设置回退图。b448 的“必须能停”仍然要保住，但不能把“换了新地址”误判为“同一地址重入”。
- `download()` 在旧实现中先 `ElLoading.service(...)`，再 `service.post(...)`，两条都在返回 Promise 链之前；若 loading 服务或请求构造同步抛错（配置/转换器构造异常或运行环境异常），`loadingInstance.close()` 不会执行，调用方也拿不到 `boolean` 结局。`useExport` 与 `useCrudTable` 的 `download(...).then(...).finally(...)` 结构同理，一旦同步抛错 loading 闸永不复位；`useCrudTable` 还多留一个 300ms 的“导出中”提示定时器。
- `useDialogDirtyGuard` 的 `wasOpen = !!unref(visible)` 在初始 true 时直接跳过 watch 的回调；内部 `snapshot` 仍是 `''`，`confirmLeave` 用 `JSON.stringify(form)` 与 `''` 比较必不相等，即使用户从未改动表单也会触发 `ElMessageBox.confirm`。正常 `v-model` 初始 false 的页面不受影响，但 `v-if` 打开后挂载或受控初始打开的对话框会误报脏。

## 3. 方案比较

| 方案 | 做法 | 结论 |
| ------------------------------------------------------------------------------ | -------------------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------- |
| A. `readConsentState` 仅补 `if (raw)` 的异常分支返回 cookie | 直接把 `JSON.parse` 失败接回 cookie 读取 | 不采用：非对象 JSON、字段类型错误的占位对象仍不一定被识别为损坏，且容易把“字段缺失的新状态”误判成损坏 |
| B. 抽出 `parseConsentRaw(raw): ConsentState \| null`，逐项校验对象/字段类型；本地不可用则回退 cookie，均不可用才默认值 | 非法 JSON、非对象、空对象、字段类型错误均返回 null；字段缺失按默认补齐；本地合法未决策状态优先于旧 cookie | **采用**：回退语义完整，同时保住“非必要默认关闭”和本地较新状态优先；行为可单测锁定 |
| C. `avatarFallback` 去掉布尔标记，每次错都重新回退 | 只按当前 URL 与回退值比较 | 不采用：回退图本身失败时会重新赋同一地址或与摘 src 逻辑打架，破坏 b448“必须能停”的核心判据 |
| D. 布尔标记之外记录最近触发地址 `data-avatar-fallback-src`；无 src 终态和同址失败直接停止，非空新地址允许新一轮回退 | 归一 URL 后比较；同址重入与回退失败仍至多赋值一次 | **采用**：新头像失败可回退，旧自激循环防线不放松；四处头像调用点共用工厂自动受益 |
| E. 仅在 `useExport`/`useCrudTable` 各加 try/catch，`download()` 仍允许同步抛错 | 调用点各自防御 | 不足：页面直调 `download(...).finally(...)` 的站点仍会被同步异常打断；根因应在 `download()` 收口 |
| F. `download()` 把 loading 与 `service.post` 一起包进 try/catch，同步失败关闭 loading、上报 `errorHub` 并返回 `Promise.resolve(false)`；两个 composable 同步防御复位 loading 与定时器 | 形成“根通道永不同步抛 + 集中守卫自愈”双保险 | **采用**：直调页面依赖根通道返回 Promise；composable 在 mock/未来改动同步抛错时仍能解锁并清定时器 |
| G. `useDialogDirtyGuard` 初始 `visible=true` 时在 setup 立即 `snapshot()` | 与组件挂载时的表单初值对齐；用户再改动仍照常确认 | **采用**：语义最小、零侵入；不改变 `flush:'post'` 的 false→true 行为 |

## 4. 落地

### F1 `utils/cookieConsent.ts` 损坏本地值回退 cookie

- 新增 `parseConsentRaw(raw): ConsentState | null`：兼容裸字符串 `accepted`/`rejected`；JSON 必须是普通对象（排除 `null`/数组/数字/字符串），字段存在但类型错误（`decision` 非三态、`categories` 非对象、`decidedAt` 非有限数字）或空对象一律视为损坏返回 null；合法对象的 `categories` 仍只接受布尔并缺项回落默认关闭。
- 新增 `readCookieRaw()` 只负责解析 cookie 原文；`readConsentState` 先读本地并解析，本地为 null 时再解析 cookie，本地合法但 `decision:null` 的显式未决策状态仍优先于旧 cookie；两条通道均无效才返回默认态。
- 测试新增“本地损坏（截断 JSON / `null` / 数组 / 字符串 / 数字 / 非法 decision / 空对象）仍读取 cookie 有效决策”“本地与 cookie 都损坏安全回落”“本地合法未决策优先于旧 cookie”三组用例。

### F2 `utils/avatarFallback.ts` 新头像地址可获得一轮回退

- 新增 `AVATAR_FAILED_SRC_FLAG = 'avatarFallbackSrc'` 记录最近触发回退/终止的归一地址。处理顺序：已标记且 `src` 已摘除 ⇒ 保持终止；已标记且当前地址等于上次触发地址 ⇒ 摘除 `src` 终止（回退图失败/重入自激兜底）；已标记但换成新的非空地址 ⇒ 清除旧一轮的粘滞，重新登记并允许一次回退。
- 首次失败仍先写标记与触发地址再赋 `src`；当前地址与回退值归一相同时直接摘除；`__resetAvatarFallback` 同步清理两个 dataset 键。
- 测试新增“旧地址失败→回退失败摘除→换新头像地址→新地址失败仍回退一次→回退再失败再次摘除停止”完整用例。

### F3 `utils/request.ts` + `composables/useExport.ts` + `composables/useCrudTable.ts` 同步异常收口

- `download()`：把 `ElLoading.service()` 与 `service.post()` 放入同一个 try；同步异常关闭已创建的 loading（若已创建）、DEV 打日志、`errorHub.report('error','download',t('common.downloadError'))` 并 `return Promise.resolve(false)`；后续 `.then`/`.catch` 使用确认存在的 `activeLoading.close()`。`download()` 现在在同步阶段也保证返回 `Promise<boolean>`。
- `useExport.handleExport`：把 `download(...)` 调用及 Promise 链包进 try/catch；同步抛错立即 `downloadLoading=false`、DEV 记录 `[useExport] ...`，不弹虚假成功/失败；之后可立即重试。
- `useCrudTable.exportRaw`：抽出 `finishExport()` 统一清理 `notifyStart` 定时器并把 `exportLoading=false`；`.finally(finishExport)` 与同步 catch 复用同一出口，同步抛错不再留下永真 loading 和 300ms 后“导出中”提示；`exportParams` 先算参数的既有抛错语义保持不变。
- 测试：`request.download.test.ts` 新增 `service.post` 同步抛错（关闭 loading、上报一条、resolve false）与 `ElLoading.service` 同步抛错（resolve false、上报一条、不抛）两用例；`useExport.test.ts` 与 `useCrudTable.test.ts` 各新增同步抛错复位 loading、DEV 日志与可重试用例。

### F4 `composables/useDialogDirtyGuard.ts` 初始打开基准

- `let wasOpen = !!unref(visible)` 之后若初始即打开，立刻 `snapshot()` 以挂载时的表单建立基准；保留原有 `watch(..., { flush: 'post' })` 处理 false→true 以及异步载入后手动 `snapshot()` 的语义。
- 测试新增“初始 `visible=true` 未改动关闭直通不弹确认；初始打开后再改动仍触发确认”用例。

### F5 判据

- 核心变化面 6 个测试文件 **167 tests passed**（cookieConsent 17、avatarFallback 11、useExport 12、request.download 12、useDialogDirtyGuard 11、useCrudTable 104）。
- 变化面 + 守卫/影响面 12 文件 **211 tests passed**（另含 useCrudTable.stubApi.guard、downloadOutcome.guard、exportReentry.guard、blobTimeout.guard、blobDownload.guard、dialogCloseSemantics.guard）。
- 整仓全量测试按“每十轮一次”约定本轮未跑。

## 5. 验证

| 命令 | 结果 |
| ------------------------------------------------------------------------ | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| 核心变化面测试（6 文件） | **167 tests passed**（cookieConsent 17、avatarFallback 11、useExport 12、request.download 12、useDialogDirtyGuard 11、useCrudTable 104） |
| 变化面 + 影响面合跑（12 文件） | **211 tests passed**（含 6 个相关守卫，导出重入/下载结局/超时/单点保存/对话框关闭语义全绿） |
| 定向 `vue-tsc`（cookieConsent、avatarFallback 源/测 + global.d.ts） | PASS（临时 `_tsconfig_b513.json` 跑完已删除，不入库；包含 `request.ts` 会拉入全项目 auto-import 全局声明并出现既有文件错误，故 `request.ts`/composables 由 ESLint 与完整 `vite build` 覆盖，同 b512 边界） |
| `npx prettier --check` / `npx eslint --max-warnings=0` | 12 个改动前端文件 PASS；0 errors / 0 warnings |
| `npx vite build` | PASS；**3676 modules transformed**，24.87s |
| `node scripts/check-perf-budget.mjs` | PASS：首屏 JS 438.2/480KB、首屏 CSS 36.6/40KB、全部 JS 1908.7/1950KB、单 chunk 258.1/300KB、全部 CSS 114.3/120KB、单图 126.4/140KB、字体 0/100KB、第三方脚本 0/0、设计器图标目录/布局树首屏命中 0 |
| 文档门禁 | 写文档后执行 `python scripts\run-gates.py --only doc` 与 11 把手工文档守卫，结果见 §8 |
| 全量测试 | 按“每十轮一次”约定，本轮仅跑变化面与影响面，未跑全量 |
| 后端 | 零改动（`459c3ac` 不变） |

## 6. 同类横向检索

| 维度 | 检索键 | 命中与判定 |
| ---------------------- | ---------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Cookie 双存储读取 | `document.cookie`（生产 `src`） | 仅 `utils/cookieConsent.ts` 一个文件使用 cookie；不存在第二个 localStorage→cookie 双读实现，修复已覆盖唯一入口 |
| 头像回退处理器 | `createAvatarErrorHandler` / `AVATAR_FALLBACK_FLAG` | 生产调用点 4 处（`Navbar.vue`、`user/profile/userAvatar.vue`、`workbench/index.vue`、`lock.vue`）全部走共享工厂；新标记逻辑自动覆盖四处，无手写旧版 `if (img.src !== defAva)` 残留 |
| 导出 loading 重入闸 | `download(` / `downloadLoading` / `exportLoading` / `exportInFlight` | 集中封装 `useExport` 与 `useCrudTable.exportRaw` 已加同步兜底；页面直调站点（`job/log.vue`、`operlog/index.vue`、`flow/index.vue`、`user/index.vue`、`ExcelImportDialog`）的 `.finally`/直接调用依赖 `download()` 现在结构上永不同步抛错的契约，已由 `request.download.test.ts` 两条同步抛错用例锁定；`plugins/download.ts` 属独立 axios 下载通道，不受影响 |
| 对话框脏检查 | `useDialogDirtyGuard(` | 生产调用点 35 处全部使用同一 composable，初始打开基准修复统一生效；`dialogCloseSemantics.guard` 真实树与豁免活性全绿 |
| Vue 自动导入 | `watch(` 无显式 import | 命中 `useVisibilityPause.ts`/`useMenuFavorites.ts`/`useRecentViews.ts` 等，仓内既有 unplugin-auto-import 约定（Vue 组件同族普遍如此），非运行时缺陷，不纳入本轮改动 |

## 7. 已知边界

- `parseConsentRaw` 对“合法对象但所有已知字段均缺失（`{}`）”按损坏处理并回退 cookie；如果未来希望把 `{}` 当成显式未决策，需要同步调整此判据与用例。
- 头像回退只针对“上一轮已结束后换成的新的非空 src”开放新一轮；同一地址反复 error 仍立即摘除 `src`，不会重新引入 b448 的自激循环；异常情况下移除属性期间派发的重复 error 也保持终止。
- `download()` 的 `activeLoading` 在 `ElLoading.service()` 返回空值时直接返回 `Promise.resolve(false)`；正常浏览器走 Element Plus 实例，不会命中该保护分支。
- `useExport`/`useCrudTable` 的同步 catch 只打印 DEV 日志，不自行弹失败提示；真实导出失败的文案仍由 `download()` 内部 `errorHub` 单通道给出，避免同一次失败双提示。
- 整仓 `npm run typecheck` 在当前 Windows 会话仍受既有 OOM 环境限制；本轮以独立 utils 定向 `vue-tsc`、12 文件 ESLint 与完整 `vite build` 覆盖类型与模板编译。
- 按约定本轮不跑全量测试套件；验证集中于改动文件、导出/头像/存储/对话框调用链、相关守卫与构建体积。

## 8. 提交、悬挂提交与 graphify

- 前端提交：`3e8dde6c8375a20dce85c16343a3dc9fd8495149` `fix(frontend,b513): harden consent/avatar fallbacks, export guards and dirty snapshot`。
- 根仓首次提交：`3e292a36dad4f38783ae8a78ed5eb6244f447a27` `docs(b513): record consent, avatar, export sync and initial dialog guard batch`（本台账 + `CHANGELOG.md` + `docs/optimization/dangling-audit-baseline.json` + 前端子模块指针 `3e8dde6`）；本段 graphify 实测值回填后再做一次根仓文档提交。
- 后端零改动，`459c3ac` 保持 clean。
- 悬挂提交：前端提交时 `lint-staged` 留下 1 枚 pre-commit 备份 `12549c8500bf89870be526ebeef141c6962a0315`（树 `69d472d6b568d729bd02246dcc62de1eb65fdd79` 与最终提交 `3e8dde6` 逐字节相同，`git diff HEAD 12549c8` 为空）；已造归档 wrapper `bd09fe2c421f985da7a538b0a016525130318dc7`（父提交为旧 wrapper `856dedd` 与本备份）接入 `refs/archive/lint-staged-backups`，baseline `dispositions` 登记后执行 `--update-baseline`。最终 `python scripts\dangling_audit.py`：根仓 11、前端 26、后端 4，合计 **41 枚**；归档引用逐枚覆盖 **336 枚**（b512 为 335），无新增不可达提交，审计绿灯。
- 文档门禁：`python scripts\run-gates.py --only doc` 7 把全 PASS（docgate、dupdoc、docdeltasynth、docdelta、metricsdoc、docnumsynth、docnum）；11 把手工文档守卫（md_table_guard、doc_heading_guard、doc_entry_glue_scan --gate、doc_dup_guard --gate、md_surface --consistency、doc_delta_guard、doc_baseline_check --gate、n_claim_check、doc_num_guard、n_ref_check --gate、eol_discipline）全部 EXIT=0。
- graphify：根仓首次提交后执行 `graphify update .`，增量重提取 **26/2701** 个扫描文件，重建 **44637 nodes / 93752 edges / 1686 communities**（b512 为 44614 / 93691 / 1666）；445 个已保存标签，248 个社区按 hub 重命名；warning 为 2 个 `.sql` 缺 `tree_sitter_sql`；`graphify-out/graph.json` **49,566,713 bytes**，产物被 `.gitignore` 忽略，不入库。

## 9. 文件清单

- 修改：`stepby-vue/src/utils/cookieConsent.ts`
- 修改：`stepby-vue/src/utils/cookieConsent.test.ts`
- 修改：`stepby-vue/src/utils/avatarFallback.ts`
- 修改：`stepby-vue/src/utils/avatarFallback.test.ts`
- 修改：`stepby-vue/src/utils/request.ts`
- 修改：`stepby-vue/src/utils/request.download.test.ts`
- 修改：`stepby-vue/src/composables/useExport.ts`
- 修改：`stepby-vue/src/composables/useExport.test.ts`
- 修改：`stepby-vue/src/composables/useCrudTable.ts`
- 修改：`stepby-vue/src/composables/useCrudTable.test.ts`
- 修改：`stepby-vue/src/composables/useDialogDirtyGuard.ts`
- 修改：`stepby-vue/src/composables/useDialogDirtyGuard.test.ts`
- 新增：`docs/optimization/quality-batch-513-2026-12-16.md`
- 修改：`CHANGELOG.md`
- 修改：`docs/optimization/dangling-audit-baseline.json`