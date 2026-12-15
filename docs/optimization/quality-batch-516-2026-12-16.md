# 质量批次 b516 — 进度条名额守恒、Cron 解析边界、外链判定大小写、文件大小与图表卸载竞态

- 日期：2026-12-16
- 起点：根 `c1e4136` / 前端 `691ca35` / 后端 `459c3ac`（三仓 clean）
- 性质：前端请求进度登记、Cron 表达式解析、外链判定、文件大小格式化与图表生命周期；后端零改动

## 1. 扫描取证

本轮继续扫描共享请求链路与通用 composable / 工具函数，重点核对“进度条登记与归还是否严格成对”“解析器是否接受畸形输入或静默丢字段”“同族 URL 判据大小写是否一致”“数值边界是否产生 undefined”“组件卸载后异步初始化是否仍会创建实例或观察者”：

| 扫描面 | 结果 | 判定 |
| ----------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `utils/request.ts` 与 `utils/progress.ts` | 仅非 GET 请求调用 `startProgress()`，但请求拦截器 reject、响应成功、响应失败、取消都对所有请求无条件调用 `doneProgress()`；保险时限固定 35s，队列只按队首 shift | GET 响应会提前消耗慢写请求或路由切换的 pending 名额；重复提交在拦截器被拒也会误扣名额；35s 保险到期清理后在途上传/长任务迟到完成会继续消耗其它请求名额，上传 390s/600s 与长任务实际时限不匹配 |
| `composables/useCron.ts::parseCronExpression` / `parseList` | 直接按单空格切分且不校验字段数；列表项用 `Number()` 解析 | 前导空格会把 6 位表达式整体错位；多余字段静默丢弃；`Infinity`、`1e3`、`0x10` 等非十进制写法被当作合法字段值 |
| `utils/validate.ts::isExternal` | 外链正则缺少大小写不敏感标志（无 `/i`） | `HTTPS://`、`MAILTO:`、`TEL:` 与 `isHttp` / `isAbsoluteUrl` 判定不一致，外链在导航、命令面板与链接渲染链路表现漂移 |
| `utils/index.ts::formatFileSize` | 单位下标直接 `Math.floor(Math.log(n) / Math.log(1024))` | `0 < n < 1` 时下标为 -1，`sizes[-1]` 为 undefined，输出 `"0.5 undefined"` |
| `composables/useChart.ts` 异步初始化 | `waitForRef` / `waitForContainerReady` 等待期间未感知组件卸载 | 组件在等待零尺寸容器期间卸载时，卸载钩子执行完后异步续体仍会 `echarts.init` 并创建 `ResizeObserver`，实例与观察者失去清理机会 |

## 2. 缺陷取证

- 旧 `request.ts` 只在非 GET 请求通过请求拦截器后 `startProgress()`，但请求错误处理、响应成功、响应错误一律调用无参数 `doneProgress()`；`progress.ts` 的 `doneProgress()` 无条件 `queue.shift()` 并在计数归零时结束进度条。于是任一 GET 响应（或普通请求失败）都会挤掉最早登记的写请求或路由切换名额，使进度条提前结束或长期错位；重复提交拦截分支尚未登记也会误扣其它在途请求。
- 旧 `progress.ts` 只为每条 pending 记录 deadline，保险定时器按队首过期批量 `shift`；若某条请求已被 35s 保险清理，其迟到的成功/失败回调再次调用 `doneProgress()` 会消耗仍在途请求的名额。固定 35s 对 390s 上传、600s 长任务明显短于真实请求上限，保险一旦提前触发，名额与界面进度都失真。
- `parseCronExpression` 对 `' 0 15 10 ? * *'` 这类带前导空白的表达式切出空首项，六段全部左移；字段数超过 7 时直接取前 7 段继续解析，错误配置被静默接受。`parseList` 用 `Number(token)`，接受空串（Number('') 为 0 之外的分支由空串检查挡住但未挡科学计数/十六进制/Infinity），非有限值与负号也未统一拒绝。
- `isExternal` 无 `/i`，`isHttp` 在 b514 已改为 `/^(https?:\/\/|\/\/)/i`，同为外链判据却大小写口径不一致：大写协议头在侧栏、命令面板、帮助页与图片组件会落到内部路由分支。
- `formatFileSize(0.5)`：`Math.floor(Math.log(0.5) / Math.log(1024))` 为 -1，`sizes[-1]` 取到 undefined，拼接得到 `"0.5 undefined"`；字符串 `'0.25'` 同路径。
- `useChart` 的 `waitForRef` / `waitForContainerReady` 会在 `nextTick` 与循环轮询之间等待容器可渲染；若组件在这段时间执行了 `onBeforeUnmount` 并调用 `dispose()`，等待续体随后仍会继续初始化新图表并绑定观察者，而卸载钩子已经不会再执行，形成实例与监听器泄漏，旧测试只覆盖了已初始化实例的卸载清理。

## 3. 方案比较

| 方案 | 做法 | 结论 |
| ----------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------- |
| A. 仅在请求拦截器给 GET 也调用 `startProgress()` 以配对 done | 让所有请求都登记进度名额 | 不采用：GET 流量大，会把进度条拖成常驻并掩盖真实写操作；应明确“谁登记谁归还”，未登记的 GET 与重复提交被拒不触碰名额 |
| B. `progress.ts` 改为 token 登记表，`startProgress` 返回 token，`doneProgress(token)` 精确删条目；请求按 `config.timeout + 5000` 设置保险 | `startProgress(safetyTimeoutMs=35000): number` 分配递增 token 并按 deadline 保存；保险扫描最早条目到期清理；已清理 token 的迟到 done 为 no-op；无 token 调用保留旧语义供路由守卫使用 | **采用**：名额与请求一一对应，GET、取消、失败、重复提交拦截都不会误扣；上传 600s 计为 605s、控制请求 30s 计为 35s，迟到回调不再吞其它请求 |
| C. `request.ts` 用 `WeakMap<config, token>` 记录请求自身 token，统一在拦截器成功出口与响应/错误/取消出口成对 begin/finish | 新增 `progressTokenByConfig`、`progressSafetyTimeoutFor`、`beginRequestProgress`、`finishRequestProgress`；仅在真正返回 config 前 begin（含大请求体早返回分支），所有完成出口按 `error?.config` / `res.config` finish | **采用**：不改变 GET 语义与重复提交拦截时序，配置对象作为弱键不延长生命周期，避免跨请求串号 |
| D. Cron 解析只在调用页预处理字符串 | 页面 trim 后交给旧解析器 | 不采用：共享解析函数仍会接受 8 段与科学计数输入，其它消费方继续踩坑；应在解析器入口统一归一与拒绝 |
| E. `parseCronExpression` 先 trim 再切分并限制 6/7 段；`parseList` 只接受 `/^\d+$/` 纯十进制非负整数并过滤非有限值 | 空白字符统一识别，字段数越界返回 null；列表 token 改为严格十进制校验 | **采用**：7 段带年份兼容不变，前导/尾随空白与制表符正常解析，纯空白与 8 段明确拒绝，畸形 token 被过滤 |
| F. `isExternal` 正则补 `/i` 与既有外链判据对齐 | 仅大小写归一，不改协议集合 | **采用**：与大写协议识别一致，不扩大到协议相对之外的未知 scheme |
| G. `formatFileSize` 单位下标钳到非负 | `Math.max(0, Math.floor(...))` | **采用**：小于 1 字节的合法正数落在 B 单位，不改变其它量级输出 |
| H. `useChart` 增加卸载标记，在所有异步等待边界与初始化入口短路 | `scopeDisposed` 在 `onBeforeUnmount` 置真；`waitForRef`、`waitForContainerReady` 入口/nextTick 后/循环内/末尾、`getChart` 入口与等待容器就绪后均检查 | **采用**：组件卸载后不再 `echarts.init` 或创建观察者，无需调用方额外取消信号，已有正常初始化路径语义不变 |

## 4. 落地

### F1 `utils/progress.ts` token 登记表与到期保险

- 新增 `DEFAULT_PROGRESS_SAFETY_TIMEOUT_MS = 35000` 与 `PendingProgress { token, deadline }`；`startProgress(safetyTimeoutMs = 35000): number` 为每次登记分配递增 token，非法/非有限/非正时长回落 35s，按 deadline 记录条目并重新安排保险定时器。
- `doneProgress(token?)`：传入 token 时仅删除该 token 对应条目（不存在即 no-op）；未传 token 时保留旧语义消耗最早登记条目，供路由守卫等既有调用点兼容。
- `armSafetyTimer` 扫描最早 deadline，到期仅清理对应已到期条目，队列清空才触发结束回调；长任务可传自定义保险时长。
- `progress.test.ts` 扩至 **13 tests**：新增按 token 乱序归还、已过期 token 迟到 done 不吞其它在途请求、自定义 605000ms 长保险、非法保险时限回落 35s 用例。

### F2 `utils/request.ts` 请求进度按配置 token 成对收口

- 新增 `progressTokenByConfig = new WeakMap<object, number>()`、`PROGRESS_SAFETY_GRACE_MS = 5000`、`progressSafetyTimeoutFor(timeoutMs)`、`beginRequestProgress(config)`、`finishRequestProgress(config)`。
- 请求拦截器仅在真正放行前登记：大请求体早返回分支与最终 `return config` 前调用 `beginRequestProgress`（GET 不登记）；重复提交被拒分支尚未登记，不触碰进度名额。保险时长取 `config.timeout + 5000`，控制请求 30s 对应 35s、上传 600s 对应 605s。
- 请求错误处理、响应成功、响应错误统一通过 `error?.config` / `res.config` 调用 `finishRequestProgress`，删除旧的无条件 `doneProgress()`；取消与失败同样按 token 归还一次。
- 新增 `request.progress.test.ts` **7 tests**：GET 成功/网络失败/HTTP 4xx 均不 start/done；POST 成功以 35000 登记并按 token 归还；POST 网络失败/取消按 token 归还一次；FormData 上传以 `UPLOAD_TIMEOUT + 5000` 登记；重复提交被拒不再 start/done。

### F3 `composables/useCron.ts` 解析边界收紧

- `parseCronExpression` 先 `trim()` 再按空白切分，拒绝纯空白、字段数不足 6 或超过 7（6 位与带年份 7 位兼容）；前导/尾随空白与制表符不再造成字段错位，多余字段明确返回 null。
- `parseList` 改为只接受 `/^\d+$/` 的纯十进制非负整数 token，并过滤非有限值，拒绝 `Infinity`、`1e3`、`0x10` 等写法。
- `useCron.test.ts` 扩至 **38 tests**：新增前导/尾随空白与制表符解析、纯空白/8 位返回 null、parseList 畸形 token 过滤用例。

### F4 `utils/validate.ts::isExternal` 大小写对齐

- 外链正则改为 `/^(https?:|mailto:|tel:|\/\/)/i`，与 `isHttp`、`isAbsoluteUrl` 的大小写不敏感口径一致；`HTTPS://`、`MAILTO:`、`TEL:` 等大写 scheme 按外链处理。
- `validate.test.ts` 扩至 **72 tests**。

### F5 `utils/index.ts::formatFileSize` 单位下标钳制

- 单位下标改为 `Math.max(0, Math.floor(Math.log(n) / Math.log(1024)))`，修复 `0 < n < 1` 时 `sizes[-1]` 为 undefined 产生 `"undefined"` 后缀。
- `index.test.ts` 扩至 **30 tests**：新增 `0.5`、`'0.25'`、`0.99` 字节输出用例。

### F6 `composables/useChart.ts` 卸载后异步初始化短路

- 新增 `scopeDisposed`，`onBeforeUnmount` 置为 true；`waitForRef` 入口检查并返回 null，`waitForContainerReady` 在入口、`nextTick` 后、轮询循环与末尾均检查并返回 false，`getChart` 在入口及等待容器就绪后检查并返回 null。
- 组件在等待零尺寸容器期间卸载后不再调用 `echarts.init`、不再创建 `ResizeObserver`；正常挂载期间的初始化、复用与清理路径不变。
- `useChart.test.ts` 扩至 **39 tests**：新增等待期间卸载不 init/不建 observer、卸载后 `waitForRef` 立即返回 null 用例。

### F7 判据与验证口径

- 核心变化面 9 个测试文件 **240 tests passed**：progress 13、request.progress 7、request 15、useCron 38、validate 72、index 30、useChart 39、useEchartsWidget 6、permission 20。
- 请求与守卫影响面合跑 14 个测试文件 **108 tests passed**：request.test、request.blobError、request.download、request.htmlResponse、request.progress、request.relogin、request.retry、request.retryAfter、request.retryAfterNotice、request.sessionExpired、request.traceId、request.upload、externalLink.guard、formatFileSize.guard。
- 合计覆盖 19 个去重测试文件（核心 9 与影响面 14 有 4 个文件重叠：request.test、request.progress、externalLink.guard、formatFileSize.guard）；整仓全量测试按“每十轮一次”约定本轮未跑。

## 5. 验证

| 命令 | 结果 |
| -------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| 核心变化面（9 文件） | **240 tests passed**（vitest exit 0） |
| 请求与守卫影响面（14 文件） | **108 tests passed**（vitest exit 0） |
| `npx prettier --check` / `npx eslint --max-warnings=0` | 12 个改动前端文件 PASS；0 errors / 0 warnings |
| 定向 `vue-tsc`（progress/validate/index/useCron 源测 + types/global.d.ts） | PASS（临时 `_tsconfig_b516.json` 跑完已删除，不入库；composable/Vue 与 request.ts 由 ESLint、vitest 与完整 `vite build` 覆盖） |
| `npx vite build` | PASS；**3676 modules transformed**，22.96s |
| `node scripts/check-perf-budget.mjs` | PASS：首屏 JS 438.4/480KB、首屏 CSS 36.6/40KB、全部 JS 1909.3/1950KB、单 chunk 258.1/300KB、全部 CSS 114.3/120KB、单图 126.4/140KB、字体 0/100KB、第三方脚本 0/0、设计器图标目录/布局树首屏命中 0 |
| 文档门禁 | 写文档后执行 `python scripts\run-gates.py --only doc` 与 11 把手工文档守卫，结果见 §8 |
| 全量测试 | 按“每十轮一次”约定，本轮仅跑变化面与影响面，未跑全量 |
| 后端 | 零改动（`459c3ac` 不变） |

## 6. 同类横向检索

| 维度 | 检索键 | 命中与判定 |
| -------------------------- | ------------------------------------------------------------------------------------ | --------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| 进度登记与归还 | `startProgress(` / `doneProgress(` 生产调用点 | 仅 `permission.ts` 路由守卫与 `utils/request.ts` 消费；permission 守卫成对 begin/done 保持无 token 兼容语义，request 改为按 config token 精确归还；request 全量影响面 12 个测试文件与 permission 20 tests 全绿 |
| Cron 解析消费 | `parseCronExpression(` 生产调用 | 仅 `components/Crontab/index.vue` 经解析判断表达式合法性；38 tests 覆盖 6/7 段、空白与畸形输入，页面语义不变 |
| 外链判定 | `isExternal(` 生产调用 | 命令面板、帮助页、侧栏 SidebarItem 与 Link、图片上传/预览、HeaderSearch 等入口统一消费；`validate.test` 与 `externalLink.guard.test` 全绿，未出现协议相对与内部路由回退 |
| 文件大小格式化 | `formatFileSize(` 生产调用 | HTTP 调试器、可观测页、IP 位置、健康页、缓存统计、备份页等多处消费；`index.test` 30 tests 与 `formatFileSize.guard.test` 全绿，0 与负值/非法值行为未变 |
| 图表生命周期 | `useChart(` 生产调用 | 首页、报表看板、服务器监控、审计看板、前端错误、任务统计、缓存概览与 ChartCard 等消费；`useChart.test` 39 tests 与 `useEchartsWidget.test` 6 tests 全绿，正常初始化与卸载清理未回退 |
| 请求共享链路 | 请求拦截器、重试、重新登录、取消、上传等 | request 系列 12 个测试文件 + 两个工具守卫文件合跑 108 tests 全绿，GET 不占名额与重复提交不误扣在并发请求场景下保持一致 |

## 7. 已知边界

- `progress.ts` 无 token 的 `doneProgress()` 仍按最早登记条目消耗，用于兼容路由守卫现有调用；请求链路全部使用显式 token，二者混用在同一时刻时请优先使用 token 形态，后续如路由侧迁移不影响本批语义。
- 请求保险时限为 `config.timeout + 5000` 毫秒；axios 默认超时或调用方显式传入的更长 timeout 都会自动获得 5s 宽限，真正挂起请求仍由保险到期释放名额。
- Cron 解析只接受纯十进制数字 token；月份/星期英文缩写、L/W/# 等扩展语法原本就不在解析器支持范围内，本轮未扩大功能面。
- `isExternal` 的协议集合未改变，仅大小写不敏感；`javascript:` 等未列明协议仍按非外链处理，由既有调用方与后端链接校验负责拦截。
- `formatFileSize` 小于 1 字节的正数显示为小数 B 单位，未做取整；负值、非有限值与不可解析字符串仍显示占位符 `—`。
- `useChart` 的卸载标记只负责阻止卸载后新建实例；卸载前已创建的实例继续由既有 `onBeforeUnmount` 清理路径 dispose，不改变清理语义。
- 整仓 `npm run typecheck` 仍受当前 Windows 会话既有 OOM 环境限制；本轮以独立 utils 定向 `vue-tsc`、12 文件 ESLint、完整 `vite build` 与变化面/影响面测试覆盖。
- 按约定本轮不跑全量测试套件；验证集中于改动文件、共享请求链路、Cron 组件消费方、外链相关守卫、文件大小守卫与图表相关测试。

## 8. 提交、悬挂提交与 graphify

- 前端提交：`59e8e6a006107529ef55475ca450445a70be27a6` `fix(frontend,b516): harden progress accounting, cron parsing and chart lifecycle`（12 文件，+409/−55，含新增 `src/utils/request.progress.test.ts`）。
- 后端零改动，`459c3ace132fba44defda9434161cfa2659eee22` 保持 clean。
- 悬挂提交：前端提交时 `lint-staged` 留下 1 枚 pre-commit 备份 `8735fbec008298694fe8ca873632454edde0d3a6`（树 `53eb13940221e322bfee4fd614ab89d3961cea30` 与最终提交 `59e8e6a` 逐字节相同）；已造归档 wrapper `e2e6e29c3759cccfe375a97856db964fc23b48da`（父提交为旧 wrapper `6d9eb965d3dcc91f889b2784a2c9ce162a784459` 与本备份）接入 `refs/archive/lint-staged-backups`，baseline `archived` 与 `dispositions` 登记后执行 `--update-baseline`。只读 `python scripts\dangling_audit.py`：根仓 11、前端 26、后端 4，合计 **41 枚**；归档引用逐枚覆盖 **339 枚**（b515 为 338），无新增不可达提交，审计绿灯。
- 文档门禁：`python scripts\run-gates.py --only doc` 7 把全 PASS（docgate、dupdoc、docdeltasynth、docdelta、metricsdoc、docnumsynth、docnum）；11 把手写文档守卫（md_table_guard、doc_heading_guard、doc_entry_glue_scan --gate、doc_dup_guard --gate、md_surface --consistency、doc_delta_guard、doc_baseline_check --gate、n_claim_check、doc_num_guard、n_ref_check --gate、eol_discipline）首跑发现台账扫描面表格内联正则含字面竖线被 md_table_guard 拦下，改为文字描述后全部 EXIT=0；回填本段后复跑仍全绿。
- 根仓文档首次提交：`0a4a09fb0a6c73b3764882ffd368d33f2663fb2b` `docs(b516): record progress accounting, cron parsing and chart lifecycle batch`（本台账 + `CHANGELOG.md` + `docs/optimization/dangling-audit-baseline.json` + 前端子模块指针 `59e8e6a`）；本段 graphify 实测值回填后再做一次根仓文档提交。
- graphify：根仓首次提交后执行 `graphify update .`，增量重提取 **26/2705** 个扫描文件（AST 缓存 0/170，170 枚未缓存文件全部重提取），重建 **44720 nodes / 94010 edges / 1665 communities**（b515 为 44689 / 93914 / 1692）；439 个已保存标签，270 个社区按 hub 重命名；warning 为 2 个 `.sql` 缺 `tree_sitter_sql` 及 2 个未产出符号文件（`stepby-vue/src/composables/useCron.test.ts`、`stepby-vue/src/utils/index.test.ts`）；`graphify-out/graph.json` **49,705,292 bytes**，产物被 `.gitignore` 忽略，不入库。

## 9. 文件清单

- 修改：`stepby-vue/src/composables/useChart.ts`
- 修改：`stepby-vue/src/composables/useChart.test.ts`
- 修改：`stepby-vue/src/composables/useCron.ts`
- 修改：`stepby-vue/src/composables/useCron.test.ts`
- 修改：`stepby-vue/src/utils/index.ts`
- 修改：`stepby-vue/src/utils/index.test.ts`
- 修改：`stepby-vue/src/utils/progress.ts`
- 修改：`stepby-vue/src/utils/progress.test.ts`
- 修改：`stepby-vue/src/utils/request.ts`
- 新增：`stepby-vue/src/utils/request.progress.test.ts`
- 修改：`stepby-vue/src/utils/validate.ts`
- 修改：`stepby-vue/src/utils/validate.test.ts`
- 新增：`docs/optimization/quality-batch-516-2026-12-16.md`
- 修改：`CHANGELOG.md`
- 修改：`docs/optimization/dangling-audit-baseline.json`