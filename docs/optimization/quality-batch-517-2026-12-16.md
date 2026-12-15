# 质量批次 b517 — 追踪号头大小写、轮询非有限间隔、命令回调异常隔离、yn 状态精确校验、字符截断边界与出站地址判定

- 日期：2026-12-16
- 起点：根 `9d7d46c` / 前端 `59e8e6a` / 后端 `459c3ac`（三仓 clean）
- 性质：前端共享追踪号、轮询实现、命令执行回调；后端 yn 状态校验、文本字符截断、webhook 地址判定

## 1. 扫描取证

本轮扩大扫描到前端共享 composable 与后端公共校验/文本工具，重点核对"协议头大小写不敏感是否只覆盖 AxiosHeaders""定时器间隔是否校验有限性""UI 回调异常是否会污染业务状态机""借用型校验是否会放行未归一值""字符长度截断是否以字节作边界判断""出站 URL 判定是否与 RFC 协议名规则一致"：

| 扫描面 | 结果 | 判定 |
| ----------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `utils/traceId.ts::readTraceIdFromHeaders` | 优先调用 `headers.get('x-request-id')`，普通对象仅读取小写 `x-request-id` 与 `X-Request-Id` 两个键 | 非 AxiosHeaders 的普通响应头对象若使用 `X-Request-ID` / `x-REQUEST-id` 等大小写（HTTP 头名不区分大小写）会读不到追踪号，错误提示与报障复制缺失关联 ID |
| `composables/useVisiblePolling.ts` | `shouldPoll` 只判 `intervalMs() > 0`；`schedule` 用同一表达式裁决后直接把 `intervalMs()` 交给 `setTimeout` | `Infinity > 0` 为真而 `setTimeout(fn, Infinity)` 会溢出成近似 0ms 的忙轮询；`NaN` 行为依赖引擎；间隔 getter 若变化也会让裁决与排期不一致 |
| `composables/useCommandRun.ts` | `onStarted`、`onProgress` 直接调用，`onProgress` 位于网络请求 `try` 块内 | 回调抛错会被当成一次网络轮询错误（连续三次直接判 error 提前退出），`onStarted` 抛错会中断已启动任务的收口提示与轮询 |
| `common/yn_status.rs::ensure_yn_status` | 对 `v.trim()` 后等于 `"0"` / `"1"` 的值放行，但函数只借用 `&String`，调用方继续写入原始 DTO | `" 0 "`、`" 1 "` 通过校验后按原值落库，随后 `status = '0'` 精确过滤把该行藏掉，形成"写入合法、列表隐身"的数据污染 |
| `common/text_limit.rs::clamp_chars` | 先用 `s.len() <= max_chars` 做快速路径，再按字符截断并在末尾补 `…` | 多字节字符串字符数恰好等于上限但字节数大于上限时，仍进入截断分支并把最后一个完整字符换成省略号（如 4 个汉字上限 4 被改成 3 字 + 省略号） |
| `common/webhook.rs::url_is_http` | 仅 `starts_with("http://")` / `starts_with("https://")` | 协议名按 RFC 不区分大小写，`HTTPS://` 会被当成未配置；同时 `http://`、`https:///path` 等无主机地址也返回 true，直到发送阶段才报错 |

## 2. 缺陷取证

- `readTraceIdFromHeaders` 只在 `h.get` 不可用（普通对象）时回退到两个固定大小写键；`traceId.test` 原有用例只覆盖小写 `x-request-id` 与驼峰 `X-Request-Id`，未覆盖全大写/混合大小写。消费方 `request.ts` 的响应错误、`blobRequest.ts` 的下载错误与错误监控面板都依赖该函数，读不到头时只能退回 body `trace_id` 或干脆无追踪号。
- `useVisiblePolling` 为 b113 单一轮询实现，多个页面传入设置里的 `autoRefreshInterval * 1000` 或计算间隔；`shouldPoll` 未做 `Number.isFinite` 判定。极端配置或单位换算溢出成 `Infinity` 时，`shouldPoll` 返回真，`setTimeout(..., Infinity)` 在浏览器/Node 被夹到最小延迟，造成高频轮询；原 `visiblePolling.guard` 只校验四条纪律与字面条件形态，未覆盖有限性。
- `useCommandRun.runAndWatchInner`：启动后 `onStarted?.(started)` 在轮询 `try` 外，抛错直接 reject 且不展示终态通知；轮询循环内 `onProgress?.(...)` 被同一 `catch` 捕获，异常被计入 `consecutiveErrors`，与网络失败共用重试/退出逻辑。调用方回调若因渲染或状态更新异常抛错，会把真实运行中的任务误报为 `error`。
- `ensure_yn_status` 的注释声称能保证 `"0"` / `"1"` 语义，但只校验 `trim()` 结果而未回写归一值；服务层随后 `Set(dto.status...)` 原样落库。`status` 查询侧全是精确等值匹配，带空白值既不会被筛选命中，也会在导出/统计中与标准值分叉。`ensure_yn_status` 覆盖 30+ 写入口，属于单点闸门，必须在这里拒绝而非各调用方各自 trim。
- `clamp_chars` 的快速路径用 UTF-8 字节数比较字符上限：对 ASCII 安全，对多字节只保证"字节数 <= 上限 ⇒ 字符数 <= 上限"这一单向充分条件；当字符数恰等于上限且字节数更大时误入截断分支。现有测试只有 ASCII 恰好等于上限与超限多字节，漏掉多字节恰好等于上限。
- `url_is_http` 大小写敏感使配置 `HTTPS://ops.example.com/hook` 被 `effective_webhook()` 过滤为 `None`（静默不推送），且 `"http://"`、`"http:///path"` 通过判定后到 HTTP 客户端才失败；`fuzz_invariants` 的既有不变量也把"以 http:// 开头"写死，需同步到新口径。

## 3. 方案比较

| 方案 | 做法 | 结论 |
| ------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| A. 在 `readTraceIdFromHeaders` 为普通对象增加大小写不敏感遍历，保留 `get` 优先通道 | 新增 `Object.entries` 遍历，键转小写匹配 `x-request-id`，空值继续寻找下一个候选 | **采用**：兼容 AxiosHeaders、普通对象与任意大小写；不改变 Axios 正常路径，空白头不会遮蔽后续有效头 |
| B. 所有调用方先转小写再传 headers | 在各请求适配层归一 | 不采用：响应头来源多样（axios、fetch stub、测试桩），公共读取函数入口收口更可靠 |
| C. 轮询只用 `intervalMs() > 0` 并限制调用方传参 | 约定调用方永不传 Infinity/NaN | 不采用：设置/计算链跨模块，防御应落在唯一轮询实现；两个裁决点（`shouldPoll` 与 `schedule`）都需判有限性 |
| D. `shouldPoll` 增加 `Number.isFinite(ms)`，`schedule` 复核并拒绝非有限/非正值 | 保留原有四轴谓词与源码守卫，仅把间隔判定从 `> 0` 扩为有限正数 | **采用**：非法间隔等价关闭，不排期；恢复有效间隔后再次 `start()` 或可见/失活恢复可继续轮询 |
| E. `useCommandRun` 用安全调用助手包裹 `onStarted` 与 `onProgress`，DEV 记录异常、生产静默 | 回调异常不再进入网络错误计数或中断任务收口 | **采用**：状态机只由真实请求结果驱动，回调仅负责展示 |
| F. `useCommandRun` 去掉回调或要求调用方自行 try | 降低便利性且无法阻止第三方回调抛错 | 不采用 |
| G. `ensure_yn_status` 在函数内 trim 后放行但无法回写 DTO | 维持宽松入口 | 不采用：会继续把带空白值写库；改为逐字节严格匹配 `"0"` / `"1"`，带空白 400 明确拒绝 |
| H. 各写入口调用 `.trim()` 归一后入库 | 改动 30+ 服务层写入点 | 不采用：面广易漏且破坏单点闸门；严格拒绝是更小且可证明的修复 |
| I. `clamp_chars` 先按字符总数判断是否超限，再取 `max_chars - 1` 字符 + `…` | 去掉字节数快速路径 | **采用**：语义严格正确，最多遍历两遍字符串（原实现超限时也需 `chars().count()`），O(n) 不变 |
| J. 给截断循环加 `taken < max_chars` 并将计数与字节判断分离 | 仍需额外计数修正 | 不采用：直接按 `total_chars <= max_chars` 判断最清晰，避免双重口径 |
| K. `url_is_http` 按 `://` 拆协议，协议名 ASCII 大小写不敏感比较，并要求 authority 非空、不含空白/控制字符 | 同时更新单测与 fuzz 不变量 | **采用**：兼容 `HTTPS://`，拒绝无主机地址；完整 URL 合法性仍由 HTTP 客户端兜底 |
| L. 继续只做前缀判定并交给 reqwest | 配置阶段无法区分未配置与非法地址 | 不采用：会让无效推送目标进入“已启用但每次失败”状态，扩大运行时噪声 |

## 4. 落地

### F1 前端 `utils/traceId.ts` 响应头大小写不敏感

- `readTraceIdFromHeaders` 保持 `headers.get` 优先；普通对象先查 `x-request-id` / `X-Request-Id`，未命中后遍历自有键按小写匹配；空/空白候选继续尝试后续键，全部无效返回 `undefined`。
- `traceId.test.ts` 增加全大写 `X-Request-ID`、混合大小写 `x-REQUEST-id`、首键为空白时回退到后续有效键用例。

### F2 前端 `composables/useVisiblePolling.ts` 非有限间隔关闭

- `shouldPoll` 读取 `const ms = intervalMs()`，判定 `active && inTree && !document.hidden && ms > 0 && Number.isFinite(ms)`；`schedule` 继续先 `clearTimer()`、由 `if (!shouldPoll()) return` 单点裁决，排期前复核 `Number.isFinite(ms) && ms > 0` 后才 `setTimeout`。
- `visiblePolling.guard.test.ts` 的源码形态变异锚点同步到新谓词行（保持对 `inTree` 缺失的反脆弱覆盖）。
- `useVisiblePolling.test.ts` 新增 `Infinity` / `NaN` 不排期、隐藏恢复不取数、恢复有效间隔后重新启动成功用例。

### F3 前端 `composables/useCommandRun.ts` 回调异常隔离

- 新增 `invokeCallbackSafely(label, invoke)`：捕获回调异常，仅 `import.meta.env.DEV` 下 `console.error` 记录，不向上抛出。
- `onStarted` 与 `onProgress` 均经该助手调用；轮询状态机的 `consecutiveErrors` 只统计真实请求异常。
- `useCommandRun.test.ts` 新增 `onStarted` 抛错仍完成轮询与成功通知、`onProgress` 连续三次抛错不被记为三次网络失败且最终返回 `success` 用例。

### F4 后端 `common/yn_status.rs` 严格精确状态校验

- `ensure_yn_status` 不再 `trim` 后放行，改为逐字节匹配 `v == "0" || v == "1"`；带空白、空串、`"00"`、中文等全部返回 400 并点名字段；模块文档说明"只借用的校验不得放行无法回写的归一值"。
- `yn_status_boundary_table` 改为断言 `" 1 "`、`"0 "`、`" 0"`、`"\t1"` 全部拒绝；`status_enum_guard` 的判据本体存活锁继续覆盖白名单与点名字段。

### F5 后端 `common/text_limit.rs` 多字节精确长度

- `clamp_chars` 先 `let total_chars = s.chars().count()`，`total_chars <= max_chars` 时原样返回；超限时取 `max_chars - 1` 个字符再加 `…`，容量按 `max_chars.saturating_mul(4)` 上限估算。
- 测试新增 4 汉字 / 3 emoji 恰好等于上限保持原样、5 汉字上限 4 得 3 字 + 省略号、1000 个汉字恰好 1000 上限原样返回。

### F6 后端 `common/webhook.rs` 出站地址判定

- `url_is_http` 裁剪两端空白后按 `://` 拆分，协议名用 `eq_ignore_ascii_case("http" / "https")` 判定；`://` 后的 authority 段必须非空且不含空白或控制字符。
- `test_url_is_http` 新增 `HTTPS://` / `HtTp://` 合法，空 authority、空 query/fragment 开头、含空格主机、`httpx://` 非法用例；`fuzz_invariants` 的 webhook 不变量同步为“大小写不敏感 http(s) 前缀 + 非空合法 authority”。

### F7 判据与验证口径

- 前端核心变化测试 4 文件 **45 tests passed**（traceId、useVisiblePolling、visiblePolling.guard、useCommandRun）。
- 前端变化面与影响面 11 文件 **102 tests passed**（核心 4 文件 + request.traceId、useAutoRefresh、useUptimeClock、useVisibilityPause、swUpdateWiring.guard、recordingCommand store、recordingCommandScope）。
- 追踪号下游补齐 2 文件 **36 tests passed**（blobRequest、download）；本轮前端共 13 个去重测试文件 **138 tests passed**。
- 后端 6 组定向过滤 **57 tests passed**：text_limit 5、yn_status 2、webhook 2、fuzz webhook 不变量 1、status_enum_guard 5、config::settings 42。
- 整仓全量测试按“每十轮一次”约定本轮未跑。

## 5. 验证

| 命令 | 结果 |
| ----------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| 前端核心 + 影响面 `npx vitest run`（11 文件） | **11 files / 102 tests passed** |
| 前端下游补齐 `npx vitest run blobRequest.test.ts download.test.ts` | **2 files / 36 tests passed** |
| 前端 `npx prettier --check` / `npx eslint --max-warnings=0`（7 个改动文件） | PASS；0 errors / 0 warnings |
| 定向 `vue-tsc`（traceId 源测 + types/global.d.ts） | PASS（临时 `_tsconfig_b517.json` 跑完已删除；useVisiblePolling / useCommandRun 与守卫测试由 ESLint、vitest 与完整 `vite build` 覆盖） |
| `npx vite build` | PASS；**3676 modules transformed**，33.74s |
| `node scripts/check-perf-budget.mjs` | PASS：首屏 JS 438.5/480KB、首屏 CSS 36.6/40KB、全部 JS 1909.4/1950KB、单 chunk 258.1/300KB、全部 CSS 114.3/120KB、单图 126.4/140KB、字体 0/100KB、第三方脚本 0/0、设计器图标目录/布局树首屏命中 0 |
| 后端 `cargo fmt` | PASS；4 个改动文件格式收敛 |
| 后端 `cargo test --lib <filter>`（6 组） | **57 tests passed**（text_limit、yn_status、webhook、fuzz 不变量、status_enum_guard、config::settings） |
| 后端编译警告 | 定向测试构建未出现 warning/error |
| 文档门禁 | 写文档后执行 `python scripts\run-gates.py --only doc` 与 11 把手工文档守卫，结果见 §8 |
| 全量测试 | 按“每十轮一次”约定本轮仅跑变化面与影响面，未跑全量 |

## 6. 同类横向检索

| 维度 | 检索键 | 命中与判定 |
| -------------------------- | ----------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| 响应追踪号读取 | `x-request-id`、`X-Request-Id`、`X-Request-ID`、`readTraceIdFromHeaders` | 生产读取仅 `traceId.ts` 一处，`request.ts`、`blobRequest.ts`、`errorHub.ts` 透传；相关 `request.traceId`、`blobRequest`、`download` 测试全绿，无其它大小写敏感分支 |
| 周期轮询间隔 | `useVisiblePolling(` 调用点与定时器守卫 | 设置页 autoRefresh、服务器监控、日志追踪、报表看板、任务页、SW 更新、录制指示器均经统一实现；`visiblePolling.guard` 11 tests 与 `useAutoRefresh`、`useUptimeClock`、`useVisibilityPause` 等全绿 |
| 命令执行回调 | `useCommandRun(` 调用点 | 右键菜单与工作台共用 `useCommandRun`；`recordingCommand` store 与 scope 测试、组件调用相关测试全绿；回调异常不再与轮询错误计数共用通道 |
| yn 状态写入口 | `ensure_yn_status(` / `ensure_yn_flags(` | 30+ 服务写入口均走 `common::yn_status` 单源；`status_enum_guard` 5 tests 全绿，严格匹配对全部入口一致生效 |
| 字符截断工具 | `clamp_chars(` 调用点 | 任务结果、消息发送日志、webhook 日志、备份日志/恢复错误均经 `common::text_limit`；5 tests 全绿，多字节恰好等于上限不再被误截断 |
| 出站地址判定 | `url_is_http(` 调用点 | `[acme]` 与 `[events]` 两段配置共用判定；`config::settings` 42 tests + webhook 2 tests + fuzz 不变量 1 test 全绿 |

## 7. 已知边界

- 普通响应头对象的大小写遍历只覆盖自有可枚举键；浏览器原生 `Headers` 实例通过 `get()` 通道读取（AxiosHeaders 同样如此），不依赖枚举。
- 轮询间隔为 `Infinity`、`NaN`、0 或负数时按“关闭”处理；若运行时先关闭后恢复有效间隔，需要由调用方重新 `start()` 或由可见/失活恢复触发，已由测试覆盖恢复路径。
- `useCommandRun` 仅隔离调用方展示回调异常；真实网络错误、取消与 HTTP 错误仍按原在途互斥、连续错误上限与终态通知逻辑处理。
- `ensure_yn_status` 改为严格拒绝带空白状态，属于 API 契约收紧；既有数据库里历史遗留的带空白脏值不会自动清理，需要数据修复脚本另行处理（本轮不改迁移与存量数据）。
- `clamp_chars` 仍按 Unicode 标量值计字符（与原有语义一致），组合字符/零宽连接符不合并 grapheme；截断后仍保证不切在 UTF-8 边界。
- `url_is_http` 只做协议与 authority 基本合法性判定，不替代完整 URL 解析器与 DNS/SSRF 策略；非法主机名仍由请求客户端最终拒绝。
- 定向 `vue-tsc` 未覆盖引入路由/全局组件的 composable（会拉入仓库既有与本次无关的组件模板声明错误）；本轮以变化文件 ESLint、Vitest、完整 Vite 构建与运行时守卫测试覆盖。
- 按约定本轮不跑全量测试套件，后端仅跑 6 组定向 lib 测试过滤；前端跑变化面、影响面与下游 13 个测试文件。

## 8. 提交、悬挂提交与 graphify

- 前端提交：`ee383d02659946a28ae2513f78aaca0cd0875979` `fix(frontend,b517): harden trace headers, polling intervals and command callbacks`（7 文件，+114/−7，树 `bc73e6342f1b0eae9299824fea98cf0045d02521`）。
- 后端提交：`989f259278d38a48b14f73ccf598ce6e768a8ee4` `fix(backend,b517): reject yn status whitespace, fix char truncation and webhook URL checks`（4 文件，+69/−22，树 `a9408337cad30240c270b952de301b56b1d1253b`）。
- 悬挂提交：前端提交时 `lint-staged` 留下 1 枚 pre-commit 备份 `828259d22f24aa006030f897fd3e5f17a4dc10ca`（树 `bc73e6342f1b0eae9299824fea98cf0045d02521` 与最终提交 `ee383d0` 逐字节相同）；已造归档 wrapper `1e2a8b31a9ac905f8c1ea263cdf3e4c9169cb80b`（父提交为旧 wrapper `e2e6e29c3759cccfe375a97856db964fc23b48da` 与本备份）接入 `refs/archive/lint-staged-backups`，baseline `archived` 与 `dispositions` 登记后执行 `--update-baseline`。只读 `python scripts\dangling_audit.py`：根仓 11、前端 26、后端 4，合计 **41 枚**；归档引用逐枚覆盖 **340 枚**（b516 为 339），无新增不可达提交，审计绿灯。后端提交未触发 lint-staged 备份，后端无新增悬挂。
- 文档门禁：`python scripts\run-gates.py --only doc` 7 把全 PASS（docgate、dupdoc、docdeltasynth、docdelta、metricsdoc、docnumsynth、docnum）；11 把手工文档守卫（md_table_guard、doc_heading_guard、doc_entry_glue_scan --gate、doc_dup_guard --gate、md_surface --consistency、doc_delta_guard、doc_baseline_check --gate、n_claim_check、doc_num_guard、n_ref_check --gate、eol_discipline）全部 EXIT=0；回填本段后复跑仍全绿。
- 根仓文档首次提交：`5503443bed686f334177eb4d13bcb35de1903a0f` `docs(b517): record trace header, polling interval, callback and status validation batch`（本台账 + `CHANGELOG.md` + `docs/optimization/dangling-audit-baseline.json` + 前端子模块指针 `ee383d0` + 后端子模块指针 `989f259`，5 文件 +177/−4）；本段 graphify 实测值回填后再做一次根仓文档提交。
- graphify：根仓首次提交后执行 `graphify update .`，增量重提取 **25/2706** 个扫描文件（AST 缓存 0/58，58 枚未缓存文件全部重提取），重建 **44745 nodes / 94059 edges / 1664 communities**（b516 为 44720 / 94010 / 1665）；438 个已保存标签，211 个社区按 hub 重命名；warning 为 2 个 `.sql` 缺 `tree_sitter_sql` 及 1 个未产出符号文件（`stepby-vue/src/utils/traceId.test.ts`）；`graphify-out/graph.json` **49,716,645 bytes**，产物被 `.gitignore` 忽略，不入库。

## 9. 文件清单

- 修改：`stepby-vue/src/utils/traceId.ts`
- 修改：`stepby-vue/src/utils/traceId.test.ts`
- 修改：`stepby-vue/src/composables/useVisiblePolling.ts`
- 修改：`stepby-vue/src/composables/useVisiblePolling.test.ts`
- 修改：`stepby-vue/src/composables/visiblePolling.guard.test.ts`
- 修改：`stepby-vue/src/composables/useCommandRun.ts`
- 修改：`stepby-vue/src/composables/useCommandRun.test.ts`
- 修改：`stepby-axum/src/common/yn_status.rs`
- 修改：`stepby-axum/src/common/text_limit.rs`
- 修改：`stepby-axum/src/common/webhook.rs`
- 修改：`stepby-axum/src/common/fuzz_invariants.rs`
- 新增：`docs/optimization/quality-batch-517-2026-12-16.md`
- 修改：`CHANGELOG.md`
- 修改：`docs/optimization/dangling-audit-baseline.json`