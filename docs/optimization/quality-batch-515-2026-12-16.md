# 质量批次 b515 — 同步抛错回滚、数据规则校验对齐、重定向控制字符与徽标加载边界

- 日期：2026-12-16
- 起点：根 `fc96040` / 前端 `3fec51e` / 后端 `459c3ac`（三仓 clean）
- 性质：前端共享 composable、数据规则校验、开放重定向防护与展示工具边界；后端零改动

## 1. 扫描取证

本轮继续扫描共享 composable、表单规则与安全边界工具，重点核对“Promise 链遇到同步抛错是否会卡死 loading 或跳过回滚”“前端表单判据是否与后端校验逐条同尺”“浏览器 URL 归一化是否可能绕过重定向白名单”“异步加载失败路径是否都有超时释放”：

| 扫描面 | 结果 | 判定 |
| ------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------ | ---------------------------------------------------------------------------------------------------------------------------------------------- |
| `composables/useTreeTableSort.ts::handleSaveSort` | 直接 `sortApi(...).then(...).catch(...).finally(...)`，没有同步异常保护与重入闸 | `sortApi` 同步抛错时 `.finally` 不会执行，`sortLoading` 永久为 true 且本地顺序不回滚；保存中重复点击会并发放大请求并让先完成的响应提前清锁 |
| `composables/useCrudTable.ts::getList` / `handleUpdate` / `handleDelete` | 页面注入的 `listApi` / `getApi` 与 `modal.confirm` 直接挂 `.then` 链，同步抛错不进入失败/收尾链 | 与排序保存同族：同步抛错会卡死 `loading` / `updateBusy` / `deleteBusy`，失败态不显示、详情与删除按钮永久失灵 |
| `utils/dataRuleRules.ts` 与 `views/system/dataRule/index.vue` | 规则名只有 `required` 与 UTF-16 `max: 64`；规则值同样用 UTF-16 `max: 500`；值类型只校验白名单 | 纯空白规则名前端放行后端 trim 后判空返回 400；64 个 emoji 等增补平面字符被 UTF-16 长度误拒；`like` 搭配非 `fixed` 值类型后端 `like_requires_fixed` 拒绝但前端放行 |
| `utils/redirect.ts::isSafeRedirect` | 只检查第二个字符是否为 `/` 或 `\` | 浏览器 URL 解析会剥离 Tab/换行/回车，`/\t/evil.test` 会塌缩为 `//evil.test` 形成开放重定向；路径中间反斜杠同样未拒绝 |
| `composables/useFaviconBadge.ts` | `updateBadge` 直接写入原始 count；`loadOriginalFavicon` 只依赖 `onload` / `onerror` | NaN/负数/小数/Infinity 会被写入状态并参与绘制；favicon 图片挂起时 `refreshPromise` 永久 pending，后续所有红点更新被永久阻塞 |
| `utils/recordingCommandScope.ts::commandMatchesScope` | 前缀按 `endsWith('/') ? prefix : prefix + '/'` 处理 | 配置带尾斜杠且路由恰为去掉尾斜杠的同段路径（如 `/system/` 对 `/system`）不命中，尾斜杠配置语义不一致 |
| `utils/backupExport.ts::formatTruncatedTables` | `Math.max(1, max)` 直接把 NaN 传给 `slice` | `max=NaN` 时 `slice(0, NaN)` 得到空数组并返回孤立省略号；小数上限未取整 |
| `utils/reportBoard.ts::validateConfig` | 直接读取 `config.cards.length` | 传入 null/缺 `cards`/非数组等畸形配置时抛 TypeError，而不是落到既有错误码 |

## 2. 缺陷取证

- `useTreeTableSort.handleSaveSort` 旧实现先置 `sortLoading.value = true`，再同步调用 `sortApi`。若 `sortApi` 在构造参数或页面闭包阶段同步抛错（而非返回 rejected Promise），异常直接逸出函数，`.catch` 回滚与 `.finally` 复位都不会注册，加载态永久卡住；由于 `el-input-number` 是直接 v-model 写入行对象，失败后界面保留新顺序而数据库仍是旧值。此前也没有保存中重入判断，连续点击会发出多份排序而成功回调先落地者会提前清锁。
- `useCrudTable` 三个入口同样把页面注入函数当作“必定返回 Promise”的可信接口：`getList` 同步抛错会让 `loading` 永远为 true 且 `loadError` 不置真；`handleUpdate` 同步抛错会让 `updateBusy` 锁死，后续修改按钮无响应；`handleDelete` 的 `modal.confirm` 同步抛错会让 `deleteBusy` 锁死。`submitForm` 与 `exportRaw` 已在 b513 及更早批次纳入 try/catch，仅这三处遗漏。
- `dataRuleRules.ts` 文件头既声明“规则名 trim 后非空、字符数 <= 64”，又声明对齐后端 `validate_dto`；后端按 Rust `chars().count()` 计 Unicode 标量。Element Plus `required` 不拒绝纯空白字符串，`max` 又按 JS UTF-16 code unit 计数，导致 64 个 emoji 被算成 128 而误拒；`ruleValue` 的 500 字符上限同样口径不一致。后端 `validate_dto` 另有 `op == "like" && value_type != "fixed"` 拒绝分支，前端 `valueType` validator 只做白名单检查，组合非法会先通过前端再由接口返回 400。
- `isSafeRedirect` 只判断 `rest[0]`：`const rest = path.slice(1); if (rest[0] === '/' || rest[0] === '\\') return false`。对 `'/\t/evil.test'` 第二个字符是 Tab，检查放行；但 `new URL('https://host/\t/evil.test')` 的解析会剔除 ASCII Tab/换行/回车，路径塌缩为 `//evil.test`，浏览器将其视为协议相对主机跳转。路径中任意位置的反斜杠也会被浏览器当作 `/` 规范化，属于同一类注入面。
- `useFaviconBadge.updateBadge` 直接 `currentCount.value = count` 与 `instanceTracker.count = count`：`-5`、`NaN` 会保留负值/NaN 状态，`2.9` 会在 canvas 上画 `"2.9"` 文本，`Infinity` 进入 `> maxCount` 比较后触发异常分支。`loadOriginalFavicon` 的 Promise 只有 onload/onerror 两个出口，图片请求既不成功也不失败（弱网挂起、被浏览器丢弃、缓存层异常）时 `refreshPromise` 永不清理，之后每次 `updateBadge` 都复用在途 Promise，红点更新完全失效。
- `commandMatchesScope('/system/', '/system')`：`path === prefix` 为 false；`path.startsWith(prefix.endsWith('/') ? prefix : prefix + '/')` 判断 `/system`.startsWith('/system/') 也为 false。同一路由去掉尾斜杠的 scope `/system` 却能命中，说明只是归一缺口。
- `formatTruncatedTables` 的 `Math.max(1, Number.NaN)` 返回 NaN；`tables.slice(0, NaN)` 等价于 `slice(0, 0)`，结果 `visible=[]`，`tables.length > visible.length` 为真，返回只剩 `…` 的字符串。`validateConfig` 在循环前直接访问 `config.cards.length`，缺字段或 null 时直接抛 TypeError，而不是返回已有错误码。

## 3. 方案比较

| 方案 | 做法 | 结论 |
| ------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------- |
| A. 排序保存用 `Promise.resolve().then(() => sortApi(...))` 延迟发起 | 把调用挪进微任务 | 不采用：会改变现有“同步发起请求”的时序，既有契约测试要求调用后 sortApi 立即被调；应保持同步调用，只把同步异常转成 rejected Promise |
| B. `handleSaveSort` 用 try/catch 包住 `Promise.resolve(sortApi(...))`，并加 `if (sortLoading.value) return` 重入闸 | 同步调用保持不变，同步抛错走 `Promise.reject(e)` 同一回滚/收尾链 | **采用**：失败回滚与 finally 复位覆盖同步/异步两条异常路径，并发点击被忽略 |
| C. `useCrudTable` 三入口复用同族同步兜底 | `listApi`/`getApi`/`modal.confirm` 均在 try 中调用并 `Promise.resolve`，catch 转 `Promise.reject(e)` | **采用**：不改变票号判断、重试逻辑与调用时序，同步抛错同样走失败态与 finally 释放锁 |
| D. 数据规则只在页面里加 `whitespace: true` 与 trim | 页面级补丁 | 不采用：Unicode 长度差与 like 组合校验仍散落，且 `dataRuleRules` 的公共契约仍是错的 |
| E. `dataRuleRules` 自定义按 Unicode 码点计数 validator，并补 `like` 与 `fixed` 组合校验 | 新增 `unicodeLength`；规则名 validator 同时做 trim 非空与码点上限；规则值 validator 做码点上限；值类型 validator 读 `getForm().op` 判 `like`；原生 `maxlength` 放宽到 2 倍避免挡住增补平面字符输入 | **采用**：一处对齐后端 `chars().count()` 与 `like_requires_fixed`；原生上限仅作输入防线，真正判据在 validator，页面与 i18n 同步更新 |
| F. 重定向白名单按字符码显式拒绝 C0/DEL 与任意反斜杠 | 逐字符扫描，避免 ESLint control-regex 规则与编码差异 | **采用**：封堵 Tab/CR/LF 剥离绕过与反斜杠规范化绕过，正常 SPA query/hash 路径继续通过 |
| G. favicon 徽标计数归一并给原图加载加 3s 超时 | `normalizeBadgeCount` 非有限回落 0、负数钳 0、小数向下取整；加载 Promise 单一 settle，超时/成功/失败三路清理定时器与回调 | **采用**：脏计数不再进入绘制，挂起加载不会永久占用刷新锁，后续更新可重试 |
| H. 作用域前缀与路径双侧归一尾斜杠 | 去尾斜杠后按段边界比较，根路径保留 `/` | **采用**：`/system/` 与 `/system` 等价，仍保持 `/tool` 不误命中 `/toolbox` |
| I. 截断上限非有限回落默认 3，看板畸形配置返回错误码 | 小范围纯函数防御 | **采用**：消除孤立省略号与 TypeError 逸出，调用方无需额外判空 |

## 4. 落地

### F1 `composables/useTreeTableSort.ts` 同步异常回滚与重入闸

- `handleSaveSort` 入口新增 `if (sortLoading.value) return`，保存期间重复点击直接忽略。
- 调用 `sortApi` 保持同步发起，包在 `try/catch` 中并 `Promise.resolve(...)`；同步抛错转 `Promise.reject(e)`，与异步拒绝共用同一 `.catch`（递归回滚到 `originalOrders`）与 `.finally`（复位 `sortLoading`）。
- 测试新增同步抛错回滚与释放、保存中重入只发一次请求两组用例（该测试文件 12 tests）。

### F2 `composables/useCrudTable.ts` 三入口同步抛错保护

- `getList` 对 `listApi(queryParams.value)`、`handleUpdate` 对 `getApi(targetId)`、`handleDelete` 对 `modal.confirm(...)` 均改为 `try { request = Promise.resolve(...) } catch (e) { request = Promise.reject(e) }` 后再挂原有 `.then/.catch/.finally`。
- 既有 `listGuard` 票据、`detailGuard` 票据与 `deleteBusy`/`updateBusy` 互斥语义不变；同步抛错会走同一 catch 与 finally，清锁并进入失败态。
- 测试新增三组用例：listApi 同步抛错进入失败态并清 loading、getApi 同步抛错释放互斥锁且后续可打开详情、confirm 同步抛错释放 deleteBusy 且后续删除可执行（该测试文件 107 tests）。

### F3 `utils/dataRuleRules.ts` / 数据规则页 / 双语 i18n 校验对齐

- 新增 `unicodeLength(value)` 按 `[...String(value ?? '')].length` 计 Unicode 码点；规则名 validator 先判 `trim()` 非空，再判码点长度不超过 `RULE_NAME_MAX`；规则值 validator 判码点长度不超过 `RULE_VALUE_MAX`。
- `valueType` validator 保留白名单判断，追加 `getForm().op === 'like' && value !== 'fixed'` 时返回 `dataRule.validation.likeRequiresFixed`；文件头契约补充 like 与码点计数说明。
- 页面两个输入框原生 `maxlength` 改为 `RULE_NAME_MAX * 2` / `RULE_VALUE_MAX * 2`，容纳增补平面字符的 UTF-16 双 code unit，真实上限由 validator 按码点判；zh-CN 与 en-US 增加 `likeRequiresFixed` 文案。
- 守卫测试扩充 L5（纯空白拒绝、64/65 个 emoji 与 500/501 个 emoji 码点边界）与 L6（后端 `like_requires_fixed` 存在性 + 前端 like/current_user 拒绝、like/fixed 与 eq/current_user 放行），共 7 tests。

### F4 `utils/redirect.ts` 控制字符与反斜杠封堵

- `isSafeRedirect` 在单斜杠开头与 `//` 检查之外，逐字符检查 `charCodeAt(i) <= 0x1f || code === 0x7f || path[i] === '\\'`，命中即拒绝。
- 测试新增 Tab/换行/回车/NUL/DEL 控制字符与路径中反斜杠用例（该测试文件 9 tests）。

### F5 `composables/useFaviconBadge.ts` 计数归一与加载超时

- 新增 `normalizeBadgeCount`：非有限值返回 0，负数与 `-0` 钳到 0，小数向下取整；`updateBadge` 与 `instanceTracker.count` 均写入归一值。
- `loadOriginalFavicon` 新增 3000ms 定时器与 `settled` 单次收口：成功、失败、超时三路都会清定时器、摘 `onload/onerror` 后 resolve，超时与失败按空数据降级，`refreshPromise` 在 finally 中释放。
- 测试新增 NaN/负数/Infinity/小数归一，以及图片永不回调时推进 3000ms 释放锁、后续恢复加载可正常绘制红点两组用例（该测试文件 20 tests）。

### F6 `utils/recordingCommandScope.ts` 作用域尾斜杠归一

- 抽出 `trimTrailingSlash`（全部去尾斜杠，空串回落 `/`），路径与每个前缀双侧归一后比较；根前缀 `/` 匹配任意以 `/` 开头路径；段边界继续要求前缀后接 `/`。
- 测试新增 scope 带单/多尾斜杠命中同段精确路径、根前缀命中与 `/tool/` 不命中 `/toolbox` 用例（该测试文件 6 tests）。

### F7 `utils/backupExport.ts` 与 `utils/reportBoard.ts` 小边界加固

- `formatTruncatedTables` 对非有限 `max` 回落默认 3，其余 `Math.max(1, Math.floor(max))`；测试新增 NaN/Infinity/小数/0/负数上限用例（4 tests）。
- `validateConfig` 参数放宽为 `ReportBoardConfig | null | undefined`，入口 `!isRecord(config) || !Array.isArray(config.cards)` 返回 `'card'`，不再抛 TypeError；测试新增 null/undefined/缺 cards/非数组配置用例（25 tests）。

### F8 判据

- 核心变化面 8 个测试文件 **190 tests passed**：useFaviconBadge 20、useTreeTableSort 12、useCrudTable 107、backupExport 4、dataRuleRules.guard 7、recordingCommandScope 6、redirect 9、reportBoard 25。
- 直接守卫/页面/语言包 10 个测试文件 **92 tests passed**：dataRulePage 4、dataRuleEndpoint.guard 2、dataRulePayload.guard 3、dataRuleRace 2、reportBoardSnapshot 15、login.captcha 3、i18nRuleMessage.guard 5、i18n-keys 5、locales/i18n 46、recordingCommand 7。
- 间接守卫 9 个测试文件 **70 tests passed**：useCrudTable.stubApi.guard 6、latestRequest.guard 11、b478Guards.guard 7、listEmptyLoadError.guard 11、downloadOutcome.guard 8、routeParamNumber.guard 8、pageNumClamped.guard 6、pageSizeClamped.guard 9、unhandledPromise.guard 4。
- 合计 **27 files / 352 tests passed**；整仓全量测试按“每十轮一次”约定本轮未跑。

## 5. 验证

| 命令 | 结果 |
| -------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| 核心变化面 + 直接守卫 + 间接守卫（27 文件） | **352 tests passed**（核心 8 文件 190、直接/页面/语言包 10 文件 92、间接守卫 9 文件 70） |
| 定向 `vue-tsc`（redirect/backupExport/recordingCommandScope/dataRuleRules 源测 + global.d.ts） | PASS（临时 `_tsconfig_b515.json` 跑完已删除，不入库；reportBoard 及 composable/Vue 由 ESLint、vitest 与完整 `vite build` 覆盖） |
| `npx prettier --check` / `npx eslint --max-warnings=0` | 19 个改动前端文件 PASS；0 errors / 0 warnings |
| `npx vite build` | PASS；**3676 modules transformed**，22.53s |
| `node scripts/check-perf-budget.mjs` | PASS：首屏 JS 438.3/480KB、首屏 CSS 36.6/40KB、全部 JS 1909.1/1950KB、单 chunk 258.1/300KB、全部 CSS 114.3/120KB、单图 126.4/140KB、字体 0/100KB、第三方脚本 0/0、设计器图标目录/布局树首屏命中 0 |
| 文档门禁 | 写文档后执行 `python scripts\run-gates.py --only doc` 与 11 把手工文档守卫，结果见 §8 |
| 全量测试 | 按“每十轮一次”约定，本轮仅跑变化面与影响面，未跑全量 |
| 后端 | 零改动（`459c3ac` 不变） |

## 6. 同类横向检索

| 维度 | 检索键 | 命中与判定 |
| -------------------------- | ------------------------------------------------------------------------------------ | --------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| 同步抛错锁死 loading/busy | `src/composables` 中含 `.finally(` 且置 `Loading.value = true` 的文件 | 命中 useCrudTable、useTreeTableSort；useExport 已于 b513 用 try/catch 收口并复核；useCrudTable 三入口本轮补齐，排序保存补齐重入闸 |
| 路由回跳安全 | `isSafeRedirect(` / `resolveLoginTarget(` 生产调用 | 仅 `views/login.vue` 经 `resolveLoginTarget` 消费；登录页通过 `resolveLoginTarget` 统一走 `isSafeRedirect`；`login.captcha.test` 与 `redirect.test` 全绿 |
| 数据规则前后端口径 | 后端 `validate_dto` 与前端 `buildDataRuleRules` 对读 | 名称 trim 非空、`chars().count()` 上限、值类型/OPS 白名单、`ruleValueRequired`、`like_requires_fixed` 全部逐条对齐；`dataRulePage`/`dataRuleRace`/`dataRulePayload` 全绿 |
| 数据规则文案 | `likeRequiresFixed` 键引用 | zh-CN 与 en-US 同步新增，`i18n-keys.test` 与 `locales/i18n.test` 全绿 |
| 徽标加载状态 | `updateBadge(` 生产调用 | 仅 layout/header 等通知红点入口经 composable 调用；`useFaviconBadge.test` 20 tests 全绿，新增计数与超时用例覆盖挂起路径 |
| 作用域匹配 | `commandMatchesScope(` 生产调用 | 仅 `store/modules/recordingCommand.ts` 消费；`recordingCommand.test` 7 tests 全绿，尾斜杠配置统一归一 |
| 备份摘要截断 | `formatTruncatedTables(` 生产调用 | 仅备份页两处使用默认上限；新增非有限上限用例，默认行为不变 |
| 看板配置校验 | `validateConfig(` 生产调用 | 仅 `views/tool/reportBoard/index.vue` 消费，畸形配置返回 `'card'`；`reportBoard.test` 25 tests 与 `reportBoardSnapshot.test` 15 tests 全绿 |
| 共享 composable 影响面 | `useCrudTable` 调用页相关守卫 | `useCrudTable.stubApi.guard`、`latestRequest.guard`、`b478Guards.guard`、`listEmptyLoadError.guard` 等 9 个守卫文件全绿，票号与失败态语义未回退 |

## 7. 已知边界

- `useCrudTable` 的同步兜底对象是入口调用本身；`submitForm` 既有 `try/catch` 会复位提交标记后继续 rethrow 交给表单/调用方，本轮不改其原有语义；axios 正常请求仍以 rejected Promise 返回，不受影响。
- `dataRuleRules` 的原生 `maxlength` 放宽为 2 倍 code unit 仅作输入上限防线，允许临时输入超过 64/500 个 ASCII 字符，提交或失焦时由 validator 按 Unicode 码点拒绝；后端仍是最终权威校验。emoji 等等价于一个 Unicode 标量的字符现在与后端 `chars().count()` 同尺。
- `isSafeRedirect` 现在拒绝任何位置的反斜杠；SPA 路由全部使用正斜杠，不存在合法反斜杠路由依赖；query/hash 内的正常 URL 编码值继续放行。
- favicon 原图加载 3 秒超时按无原图降级，保留当前 favicon 不改；后续 `updateBadge` 会重新尝试加载。跨域画布污染仍走既有纯色降级。
- `formatTruncatedTables` 对 Infinity 也回落默认 3（不再是全量展示）；现有生产调用点都使用默认上限。
- `validateConfig` 的 `null`/畸形配置保护是运行时兜底，正常加载链路仍先经 `parseConfig` 过滤；页面错误提示沿用 `'card'` 对应文案。
- 整仓 `npm run typecheck` 仍受当前 Windows 会话既有 OOM 环境限制；本轮以独立 utils 定向 `vue-tsc`、19 文件 ESLint、完整 `vite build` 与 27 文件测试覆盖。
- 按约定本轮不跑全量测试套件；验证集中于改动文件、useCrudTable 共享链路、数据规则页与保存链路、登录回跳、favicon 红点、录制指令作用域、备份摘要与报表看板及相关守卫。

## 8. 提交、悬挂提交与 graphify

- 前端提交：`691ca35af569f8db302eefa6cd99ca0b7b868e6d` `fix(frontend,b515): harden sync throw recovery, data rule validation and URL safety`（19 文件，+367/−34）。
- 后端零改动，`459c3ace132fba44defda9434161cfa2659eee22` 保持 clean。
- 悬挂提交：前端提交时 `lint-staged` 留下 1 枚 pre-commit 备份 `141fdf54071d9fc308453b2cd46bb842a92f806e`（树 `9a7ff7939a3a814e0aad7e3cf94733b7f2cf01cd` 与最终提交 `691ca35` 逐字节相同，`git diff HEAD 141fdf5` 为空）；已造归档 wrapper `6d9eb965d3dcc91f889b2784a2c9ce162a784459`（父提交为旧 wrapper `ae6fbde586971874b2a27aed4fa794fa7ab6c0be` 与本备份）接入 `refs/archive/lint-staged-backups`，baseline `dispositions` 登记后执行 `--update-baseline`。只读 `python scripts\dangling_audit.py`：根仓 11、前端 26、后端 4，合计 **41 枚**；归档引用逐枚覆盖 **338 枚**（b514 为 337），无新增不可达提交，审计绿灯。
- 文档门禁：`python scripts\run-gates.py --only doc` 7 把全 PASS（docgate、dupdoc、docdeltasynth、docdelta、metricsdoc、docnumsynth、docnum）；11 把手写文档守卫（md_table_guard、doc_heading_guard、doc_entry_glue_scan --gate、doc_dup_guard --gate、md_surface --consistency、doc_delta_guard、doc_baseline_check --gate、n_claim_check、doc_num_guard、n_ref_check --gate、eol_discipline）全部 EXIT=0；回填本段后复跑仍全绿。
- 根仓文档首次提交：`7d4ab06f41f824ec79ccdd177922d16a1f6c980a` `docs(b515): record sync throw recovery, data rule validation and URL safety batch`（本台账 + `CHANGELOG.md` + `docs/optimization/dangling-audit-baseline.json` + 前端子模块指针 `691ca35`）；本段 graphify 实测值回填后再做一次根仓文档提交。
- graphify：根仓首次提交后执行 `graphify update .`，增量重提取 **33/2703** 个扫描文件，重建 **44689 nodes / 93914 edges / 1692 communities**（b514 为 44662 / 93841 / 1662）；442 个已保存标签，234 个社区按 hub 重命名；warning 为 2 个 `.sql` 缺 `tree_sitter_sql` 及 5 个未产出符号文件（`en-US/system.ts`、`zh-CN/system.ts`、`backupExport.test.ts`、`recordingCommandScope.test.ts`、`redirect.test.ts`）；`graphify-out/graph.json` **49,667,753 bytes**，产物被 `.gitignore` 忽略，不入库。

## 9. 文件清单

- 修改：`stepby-vue/src/composables/useCrudTable.ts`
- 修改：`stepby-vue/src/composables/useCrudTable.test.ts`
- 修改：`stepby-vue/src/composables/useFaviconBadge.ts`
- 修改：`stepby-vue/src/composables/useFaviconBadge.test.ts`
- 修改：`stepby-vue/src/composables/useTreeTableSort.ts`
- 修改：`stepby-vue/src/composables/useTreeTableSort.test.ts`
- 修改：`stepby-vue/src/i18n/locales/en-US/system.ts`
- 修改：`stepby-vue/src/i18n/locales/zh-CN/system.ts`
- 修改：`stepby-vue/src/utils/backupExport.ts`
- 修改：`stepby-vue/src/utils/backupExport.test.ts`
- 修改：`stepby-vue/src/utils/dataRuleRules.ts`
- 修改：`stepby-vue/src/utils/dataRuleRules.guard.test.ts`
- 修改：`stepby-vue/src/utils/recordingCommandScope.ts`
- 修改：`stepby-vue/src/utils/recordingCommandScope.test.ts`
- 修改：`stepby-vue/src/utils/redirect.ts`
- 修改：`stepby-vue/src/utils/redirect.test.ts`
- 修改：`stepby-vue/src/utils/reportBoard.ts`
- 修改：`stepby-vue/src/utils/reportBoard.test.ts`
- 修改：`stepby-vue/src/views/system/dataRule/index.vue`
- 新增：`docs/optimization/quality-batch-515-2026-12-16.md`
- 修改：`CHANGELOG.md`
- 修改：`docs/optimization/dangling-audit-baseline.json`