# b138 质量批次 —— 前端直连通道收编、超时口径单一事实源、外带审计与中间件共用脱敏（增量轮）

> 轮次：**b138 增量轮**（下一次全量轮为 b140）。依据 AGENTS《测试门禁全景》轮次节奏：
> 本轮只跑**本批产生变化的判据 + 影响面 + 收口静态/数据面**，并在 §4 逐项写清"为什么它不受影响"。
> 时间：2026-10-30。HEAD 起点：根仓 `2c5c7a4` / axum `ace5d80` / vue `1a0a6a6`（b137 收口轮）。

## §0 一句话

本仓有两条请求栈（`utils/request` 拦截器栈、`utils/blobRequest` 直连原语），**旁路上的每一条纪律都要单独补一遍**——本轮把最后四条旁路收编进同一份实现，并给一条"看起来像脱敏"的后端旁路接上中间件同款脱敏与截断；收口期按 `grep` 实测又扩大了第五族——四个 `el-upload` 组件的 `:action`（EP 内部 XHR）也统一收编到请求层。

## §1 立项与取证（HEAD 断面）

### 1.1 下载族三处超时写着 `60000`，统一口径是 `600_000`（差 10 倍）

`src/plugins/download.ts` 改造前三处 `axios({ ..., timeout: 60000 })`；`src/utils/request.ts` 的
`download()` 早就用 `FILE_DOWNLOAD_TIMEOUT = 600_000`（b99 立的案：备份 43MB+ 时 60s 必然 abort）。
下载族**不走** `request()`，所以 b99 的口径从未覆盖到它。后果：大文件在第 60 秒被前端 abort，
用户看到"下载失败"，而服务端流仍在发。b138 的 `blobTimeout.guard` 采集面扩张（只扫 `src/api/**` → 全 `src/**`）
第一次真跑把这条盘出来。

### 1.2 `views/monitor/aiHistory` 的导出是裸 `fetch`，四项纪律全缺

| 纪律 | 裸 fetch 的现状 | 后果 |
| --- | --- | --- |
| 超时 | `fetch` 默认**无超时** | 后端卡住时全屏 loading 永不结束 |
| 后端理由 | 只读 `res.ok`，不读错误体 `msg` | b137 刚给该端点加了 5/s 独立外带限流，用户只看到"导出失败" |
| 追踪号 | 完全不读 `trace_id` / `X-Request-Id` | b124 的排障闭环在这一条链上断掉 |
| 429 退避 | 丢掉 `Retry-After` | 用户不知道要等 1 秒还是 10 分钟 |
| 401 | 不触发会话失效 | 令牌过期时用户看到的是一句"导出失败"而不是"是否重新登录" |

### 1.3 `views/monitor/health` 的指标区在配置 `metrics_token` 后永久空白

`GET /metrics`（`handler/health.rs`）在 `[monitor].metrics_token` 非空时**只接受
`Authorization: Bearer <metrics_token>`**——那是给 Prometheus/运维脚本的令牌，**不是用户 JWT**。
浏览器的任何页面都拿不到它，所以健康页的 `fetch('/metrics')` 在这些部署上恒 401，
指标区永久空白，而旧注释把这种失效写成"best-effort"。

**修法不是给前端发运维令牌**（那等于把令牌发给每个登录用户），而是新增平台专属 JSON 端点
`GET /monitor/metrics-summary`：鉴权走 `platform_only_guard` + `monitor:health:list`，
返回同一批指标的结构化字段；`/metrics` 保持原样（Prometheus 通道不变）。

### 1.4 `src/api/upload.ts` 五处裸 axios 都是 `timeout: 0`（永不超时）

分片链的失败分级权在编排器（单片静默 → 续传轮收敛 → 最终只报一次），这条语义**确实**不能用
拦截器栈（可自愈的单片失败会被记进错误面板）。但五处裸 axios 都没有 `timeout`：
链路挂死时 `uploadFileChunked` 停在「上传中」，用户只能刷新页面。本轮按请求性质给三档上限
（片 120s / 合并 330s / 控制 30s），并在 `directChannel.guard` 里逐条登记理由。

### 1.5 后端：同一张 `sys_oper_log` 有两条严格度不同的写入路径

`middleware::oper_log` 写 `oper_param` / `json_result` 时会脱敏（password/token/phone/email/nickname/avatar…）
并按 `MAX_LOG_FIELD_LEN` 截断；b137 新增的 `common::egress_audit::compose_record`（四条数据外带出口）
直接把 `Value::to_string()` 落库。同一张表两套严格度 = AGENTS ㉘ 的"同一句纪律写两遍就有两个严格度"，
而外带审计恰恰是最该脱敏的一条链（整库备份的参数与摘要）。

## §2 实施

### 2.1 前端直连原语 `utils/blobRequest.ts`（新建）

把"第二条通道"的四项纪律收成一份实现：

| 纪律 | 实现 |
| --- | --- |
| 显式超时 | `BlobRequestInit.timeout` **必填**，调用点必须引用 `utils/timeouts` 常量（守卫按对象字面量判） |
| 后端理由优先 | `resolveBlobFailure()` 复用 `readBlobErrorBody` + `resolveApiErrorMessage`（b125 的单一出口） |
| 追踪号 | `pickTraceId(body, headers)` —— 体优先、头兜底（网关 HTML 页只有头） |
| 会话失效 | 401 → 动态 `import('@/utils/request').notifySessionExpired()`（`utils/request` 新增该导出，内部复用 `triggerReloginDialog`，与主通道同一个对话框与并发合并队列） |

失败一律返回 `{ ok: false, failure }` 而不是抛：调用方要 `finally` 关 loading，抛错会让收尾分叉。
`utils/timeouts.ts` 同时从 `utils/request` 迁出（`LONG_TASK_TIMEOUT` / `FILE_DOWNLOAD_TIMEOUT` +
新增 `CONTROL_REQUEST_TIMEOUT` / `CHUNK_PART_TIMEOUT`），`utils/request` 原样 re-export 既有常量，
旧导入点不变；`service` 的全局 30s 也改为引用 `CONTROL_REQUEST_TIMEOUT`。

### 2.2 下载族三通道收编（`plugins/download.ts`）

`name` / `resource` / `zip` 三条通道合并到 `runDownload()` 骨架（请求 + 失败 + 非 blob 错误体 + 文件名 +
loading 配对）。重写中保留了两处既有语义：

- **zip 的命名语义**：调用方给定名优先、响应头不参与（`useHeaderName: false`）。首版统一成"头优先"时
  `download.test.ts` 的 zip 用例当场红（期望 `任务日志.zip`、实测 `ignored-by-zip.pdf`）——判据在起作用，
  改回按通道区分而不是放宽断言。
- **loading 局部实例**：并发下载时模块级单例会被后者覆盖引用（b71 实测遮罩关不掉）。

### 2.3 `views/monitor/aiHistory` 导出改走原语

裸 `fetch` → `blobRequest`，四项纪律一次性补齐；失败文案按"有响应听后端（含 429 的 N 秒）/ 无响应落
导出动作自己的文案"分叉（网络中断时后端理由不存在，不能拿通用「下载失败」顶替）。成功改为
`aiHistory.exportStarted`（"已发起下载，请留意浏览器下载记录"）——`saveBlob` 的 `true` 只证明载荷非空
且通道未抛错，**不证明已落盘**（b112 口径）。

### 2.4 `views/monitor/health` 指标改走后端 JSON 端点

后端新增 `GET /monitor/metrics-summary`：

- `src/handler/health.rs::metrics_summary`：复用 `/metrics` 的同一批取值函数（`uptime_seconds` /
  `process_memory` / `db_backend_name` / `db_is_connected`），返回 camelCase JSON；
- `src/router/monitor_server_router.rs`：与 `/monitor/server` 同一个 `platform_only_guard`；
- `src/middleware/permission.rs`：`("GET", "/monitor/metrics-summary", "monitor:health:list")`
  （与 `/monitor/server`、`/monitor/db-pool` 同键，菜单契约测试自动覆盖）。

`/metrics` 保持原样：它是 Prometheus/运维脚本通道，`metrics_token` 语义不变。前端 `loadMetrics()`
改为 `getMetricsSummary()`，失败仍置 `available=false`（可见失败态），注释写明"为什么不能复用 /metrics"。

### 2.5 `el-upload` 的 `:action` 通道全部收编（4 个组件 · 公共件 `utils/uploadRequest.ts`）

改造前的形状不是"一处漏网"，而是**四份各自的旁路**：`components/Editor`（工具栏图片按钮）、
`ImageUpload`（头像/图片卡）、`FileUpload`（文件列表）、`ExcelImportDialog`（Excel 导入）四个组件都用
`<el-upload :action="…">`，由 **EP 内部的 XHR** 发请求——源码里连 `fetch(`/`axios(` 都没有，所以
`directChannel.guard` 的静态面**结构上看不见它们**（该守卫文件头把这条登记为已知局限）。
后果与前四条通道完全相同：令牌过期不触发会话失效、失败无追踪号、超时口径由 EP 默认（无上限）。

落法是把收编放在**接线处**，并把实现收成一份：

| 文件 | 变更 |
| --- | --- |
| `src/utils/uploadRequest.ts`（新） | `uploadViaRequest(options, init)`：`FormData`（文件字段 `file`）+ `options.data` 与 `init.fields` 合并（组件自有字段优先，`null`/`undefined` 不入表）+ `init.params`（Excel 导入的 `updateSupport`）；走 `utils/request` ⇒ 令牌/超时/追踪号/401 会话失效统一。返回 `{ failed, sessionExpired }` 而不是抛。另导出 `toUploadFailure`（三个字段取真实值，类型从 `Parameters<UploadRequestOptions['onError']>[0]` 派生）与 `isSessionExpiryError` |
| `components/Editor` | 工具栏通道接 `:http-request`，并删掉 `:action`/`uploadUrl`（EP 的 `action` 默认 `'#'`、提供 `http-request` 时根本不参与传输，留着它会让 `grep ':action='` 看起来还有第二条通道）；粘贴通道本来就走 `uploadImage()` → 请求层，两条现在共用同一套结局 |
| `components/ImageUpload` | 接 `:http-request`；删 `:action`/`:headers`/`getToken`/`headers`/`uploadImgUrl`/`useUserStore`/`goLogin`（401 分支整段交给拦截器） |
| `components/FileUpload` | 同上；大文件（>8MB）仍在 `before-upload` 分流到分片链（返回 `false`，不走这里）。**顺带修掉一处真缺陷**：失败路径原先不减 `number`，一次失败会让后续成功文件永远等不到 `number === uploadList.length`（列表不刷新、遮罩不关）——现在失败也从在飞计数里扣掉并跑一次 `uploadedSuccessfully()` |
| `components/ExcelImportDialog` | 接 `:http-request`（`auto-upload=false` + `submit()` 语义不变）；覆盖开关改走 query；删 `:action`/`:headers`/`:on-progress`/`handleProgress`/`getToken`/`headers`/`uploadUrl`，进度态由 `handleHttpRequest` 自己置位 |

两条**刻意的设计选择**：

1. **不 reject**：EP 对返回 Promise 的 `http-request` 会自行 `.then(onSuccess, onError)`，抛出会让同一次失败
   既走 EP 的 `onError` 又走调用方提示（两条措辞不同的 toast）。
2. **失败必须可见，401 除外**：拦截器对 400/403/500/503 只进错误面板、**不弹 toast**（b125 口径），所以上传组件
   必须自己给一次可见结局；而 401 已由拦截器弹出统一重新登录框，再补一句"上传失败"只是噪声。
   收尾（计数/遮罩/列表同步）统一放在 EP 随后必然触发的 `handleUploadError` 里，避免两处各减一次计数。

### 2.6 `src/api/upload.ts` 三档超时 + 常量单一事实源

五处裸 axios 全部补 `timeout`：片 `CHUNK_PART_TIMEOUT`（120s，按 50KB/s 慢网下限推导）/ 合并
`LONG_TASK_TIMEOUT`（330s，与备份同属服务端同步长任务）/ 控制 `CONTROL_REQUEST_TIMEOUT`（30s）。
这一族**保留直连**（理由写进模块注释与守卫登记：单片失败必须静默、由续传轮收敛，走拦截器会把可自愈
的失败刷进错误面板；重试判据还依赖原始 `e.response.status`）。

### 2.7 后端：外带审计与中间件共用脱敏与截断（`common/egress_audit.rs`）

`compose_record` 的 `oper_param` / `json_result` 改为调用 `middleware::oper_log` 的
`sanitize_param` / `sanitize_response_body` / `safe_truncate`（四个助手由私有提为 `pub(crate)`，
带 b138 理由注释）——顺序与中间件一致：**先脱敏再截断**。

### 2.8 判据

| 载体 | 条数 | 覆盖 |
| --- | --- | --- |
| `src/utils/directChannel.guard.test.ts`（新） | 4 例 | 真实树 0 未登记（采集面 540 个 .ts/.vue / 直连站点 7）、登记表活性 + 理由自足、差异法、10 条控制组 |
| `src/api/blobTimeout.guard.test.ts`（扩面） | 6 例 | 采集面 `src/api/**` → 全 `src/**`（含 .vue），算子改按"含 `responseType: 'blob'` 的对象字面量"（排除 interface/type 体）；真实树 540 文件 / 8 站点 / 0 违规 |
| `src/utils/blobRequest.test.ts`（新） | 8 例 | 成功通道的 config 形状；403 后端理由优先 + 体追踪号；429 带/不带 `Retry-After`（对照组）；网络中断；401 触发会话失效（含通知本身抛错的吞掉分支）；网关 HTML 页的头追踪号 |
| `src/api/upload.test.ts`（+2） | 12 例 | 直连调用数 === timeout 常量数（≥5）；三档上限各自落在正确函数体（按函数名取块，不按路径字符串——第一版按 `indexOf('/common/upload/chunk/part')` 命中了文件头注释） |
| `common::egress_audit::tests`（+4） | 9 例 | 敏感键掩码（含嵌套，对照组保非敏感事实）；复用中间件四个助手的接线反查；超长截断不破坏 UTF-8；短摘要不加截断标记；同步函数体提取的活性 |

### 2.9 `views/system/flow/index.vue`：形参 `fetch` 遮蔽全局（守卫误判的根因在产品侧）

`loadList(key, fetch: () => Promise<…>, …)` 的形参名遮蔽了全局 `fetch`。这不只是可读性问题：
"生产码禁裸 fetch"的判据（`directChannel.guard`）按 `(?<![\w$])fetch\s*\(` 扫时，`await fetch()`
与真实网络调用**逐字符同形**，结构上无法区分。两条出路里选"改产品"——形参改名 `loader`，
而不是给守卫加一条"前面有 `const fetch` 就放过"的上下文豁免（那会给真正的裸 fetch 留下同一形状的洗白通道，
正是 AGENTS ⑯(c)"给不可能的形状编理由"的反面：这里形状是可能的，所以正确动作是消除它）。

### 2.10 i18n 键：新增 2 条、改写 3 条

| 键 | 变更 | 理由 |
| --- | --- | --- |
| `common.retryAfterSeconds` | 新增（zh/en） | 429 的剩余时长只在响应头里，`msg` 是固定的"请求过于频繁"；不补这句用户不知道等 1 秒还是 10 分钟（b137 新增的 5/s 外带限流让这条路径真的会走到） |
| `system.aiHistory.exportStarted` | 新增（zh/en） | `saveBlob` 的 `true` 不证明已落盘（b112 口径），成功文案只能说到"已发起下载" |
| `monitor.metricsTitle/Desc/Unavailable` | 改写（zh/en） | 指标不再来自 Prometheus 文本端点，文案里的 `/metrics` 与"未开放或已配置访问令牌"已与事实相反 |

`i18n-keys.test.ts`（zh/en 叶子集合对等 + 键字面量可解析）在同一次全量里覆盖了这五条 —— 221 文件 / 2089 例。

## §3 变异证伪（盘上 7 条，逐条只红自己那条腿）

每条都是**把缺陷形状改回去**再跑对应用例；前端还原用 `cp -p` 保住 mtime，Rust 侧还原后 `touch` 到当下
（AGENTS ㉖ 的两侧配方相反），每条还原后 `diff -q` 逐字节一致。

| # | 变异（改回缺陷形状） | 期望红的判据 | 实测 |
| --- | --- | --- | --- |
| A | `plugins/download.ts` 的 `timeout: FILE_DOWNLOAD_TIMEOUT` → `60_000` | `blobTimeout.guard` 真实树 | **恰红 1 条**（`采集面 540 / blob 站点 8 / 违规 1`），其余 5 绿 |
| B | `aiHistory` 导出退回裸 `fetch` | `directChannel.guard` 真实树 | **红 2 条**：真实树点名「第 153 行 fetch(」+ 差异法活性（该夹具就取此页，断言"当前必须干净"⇒ 设计内连带），另 2 绿 |
| C | `compose_record` 的 `oper_param` 不再走 `sanitize_param` | `egress_audit` 掩码 + 接线反查 | **恰红 2 条**（`oper_param 泄漏 p@ssw0rd: {"accessToken":"eyJ…","password":"p@ssw0rd",…}` / `未复用 sanitize_param`），7 绿 |
| D | `compose_record` 去掉 `safe_truncate` | `egress_audit` 截断 + 接线反查 | **恰红 2 条**（`超长 json_result 必须带截断标记（实测 6011 字节）` + `未复用 safe_truncate`），7 绿 |
| E | `health` 的指标取数改回裸 `fetch` | `directChannel.guard` 真实树 | **恰红 1 条**（点名「第 531 行 fetch(」），3 绿 |
| F | `upload.ts` 删掉 `timeout: CHUNK_PART_TIMEOUT` | `upload.test.ts` 超时契约 | **恰红 2 条**（`每一处直连都必须引用 utils/timeouts 的常量: expected 4 to be 5` + 三档上限），10 绿 |
| G | `Editor` 的 `uploadImage` 改回裸 `axios.post` | `directChannel.guard` 真实树 | **恰红 1 条**（点名「第 388 行 axios.<verb>(」），3 绿 |

**同批自曝（判据自己的两个洞，都已按根修）**：

1. `upload.test.ts` 的"三档上限"第一版用 `src.indexOf('/common/upload/chunk/part')` 定位——命中的是
   **文件头部的协议注释**（注释里也写着该路径），于是断言在注释段上跑。改为按函数名取块
   （`export async function uploadPart(` → 下一个 `\n}`），与 AGENTS ⑬"刀口只能落在代码上"同一课。
2. `egress_audit::tests::fn_body` 只认 `async fn`，而 `compose_record` 是**同步**函数 ⇒ 接线反查在真实树上
   恒返回 `None`，测试红的是一句"采集面失效"而不是真正的断线。改为同时认 `[async] fn`，并补一条
   "同步函数体也能提取"的活性用例。
3. **`vue-tsc` 抓回本轮自己引入的类型缺陷**（前两轮 `EXIT=2`）：`handleHttpRequest` 的 catch 里写
   `options.onError(err as Error)`，而 EP 的 `onError` 形参是 `UploadAjaxError`（`Error` + `status/method/url`）。
   直接断言 `as Error` 通不过类型检查——**修法不是 `as unknown as`**（那只是让编译器闭嘴，EP 拿到的仍是
   缺字段的对象），而是补一个 `toUploadFailure()`：三个字段取真实值（`status` 来自拦截器附加的
   `httpStatus`，拿不到记 0；`method`/`url` 与 `uploadImage` 一致），类型由
   `Parameters<UploadRequestOptions['onError']>[0]` 派生（不深导入 `element-plus/es/…/ajax`——包内部路径
   版本升级会漂）。第一版用 `Error & Record<string, unknown>` 断言仍被判"不足以断言"，改成
   `Object.assign(new Error(msg), {…})` 后结构直接兼容，`EXIT=0`。
4. **收口期 `eslint` 抓回本批自己留下的三处死代码**（`0 error / 3 warning`，而门禁口径是 0 warning）：
   `blobTimeout.guard.test.ts` 的 `matchParen`（改用 `matchBrace` 后旧括号匹配器没了调用点）与
   `healthPage.test.ts` 的 `okFetch` / `failFetch`（指标取数改走后端 JSON 端点后，旧的两个 `fetch` 桩没人用了）。
   处置是**删掉**而不是加 `_` 前缀豁免——它们承载的是已被替换的旧实现。删后 `npx eslint .` EXIT=0（0 warning）、
   用例数不变（三者都是辅助函数，不是用例）。
5. **同一次收口 grep 又抓到一处「注释与事实相反」**：`Editor` 里还留着 `:action="uploadUrl"` 与一行注释
   「action 仅满足 EP 的必填契约」。查 EP 源码 `upload.mjs` 的 `action` 是 `default: "#"`（**不是必填**），
   且提供 `http-request` 时 `action` 只在 EP 内置 ajax 分支里被读 ⇒ 这个 prop 与 `uploadUrl` 都是死代码。
   删掉后 `grep -rn ':action=' src/` 才真的为 **0 处**（`grep` 退出码 1），台账 §7 那句结论才成立。
   教训与 AGENTS ㉜ 同族：**先查第三方实现再写注释**，否则"为满足契约"只是给自己的将就编理由。


## §4 验证矩阵（增量轮：本批变化面 + 影响面 + 收口必跑）

> 轮次档位：**增量轮**（下一次全量轮 b140）。`stepby-axum` 与 `stepby-vue` 都有改动，
> 且后端新增了一条路由 ⇒ 重构建 exe 并重启 `:8080`（旧进程 PID 11528 停于 15:05，新进程 PID 7128）。

### 4.1 后端

| 判据 | 实测 | 凭证 |
| --- | --- | --- |
| `cargo test -j 4 --lib` | **1894 passed / 0 failed / 1 ignored**，EXIT=0，170.35s；`--list` **1895** = 1894 + 1 条 `#[ignore]` 活库方言 smoke | `/tmp/b138_libtest.log` |
| 相对 b137（1890） | **+4 / 消失 0** = `common::egress_audit::tests` 5 → 9（掩码 / 接线反查 / 截断 / 短摘要 / 同步函数体活性） | `git show HEAD:src/common/egress_audit.rs \| grep -c '#\[test\]'` = 5 vs 当前 9 |
| `cargo fmt --all -- --check` | EXIT=0 | `/tmp/b138_fmt.log` |
| `cargo clippy -j 4 --all-targets -- -D warnings` | EXIT=0（32.19s） | `/tmp/b138_clippy.log` |
| `docgate`（`RUSTDOCFLAGS=-D warnings cargo doc`） | PASS（79.1s） | `/tmp/b138_docgate.log` |
| `cargo test -p governance` | **24 passed**，EXIT=0 | `/tmp/b138_gov.log` |
| `cargo test -p migration` | **12 passed**，EXIT=0 | `/tmp/b138_mig.log` |

### 4.2 前端

| 判据 | 实测 | 凭证 |
| --- | --- | --- |
| `vitest run` | **221 文件 / 2089 例**，EXIT=0（格式化与死代码清理**之后**再跑一轮，同数） | `/tmp/b138_vitest_final3.log`（前一轮 `/tmp/b138_vitest_postfmt.log` 同数） |
| 相对 b137（218 / 2066） | **+3 文件 / +23 例**，逐文件对账：`blobRequest.test.ts` +8（新）、`directChannel.guard.test.ts` +4（新）、`uploadRequest.test.ts` +8（新）、`upload.test.ts` +2、`download.test.ts` +1 ⇒ `2066 + 23 = 2089`（runner 同数） | 三个新文件单跑 8/8、4/4、8/8；`git show HEAD:… \| grep -c "it("` vs 当前 |
| `vue-tsc --noEmit` | EXIT=0（第三轮；前两轮的 `EXIT=2` 是 §3 自曝 3 的真实类型缺陷） | `/tmp/b138_vuetsc3.log` |
| `eslint --fix` + `prettier --write`（全部改动文件） | EXIT=0 | 见 §6 提交面 |
| `perf-budget` | **10/10**：首屏 **432.2/480KB(gzip)**、CSS 34.9/40、全部 JS 1884.2/1950、单 chunk 258.4/300、全部 CSS 111.6/120、单图 126.4/140、字体 0/100、第三方脚本 0/0、两枚哨兵（图标目录 / 布局树）首屏命中 **0** | `/tmp/b138_final_perf.log`（最终产物上） |
| 构建（最终） | `build:embedded` + `sync:embedded` → 入口 **`index-DIWEiX3d.js` / 162,183 字节**，1023 个文件、目标内 `.map` **0** 个；`build-freshness` 通过（"产物新鲜且服务即产物"） | `/tmp/b138_build_final2.log` / `/tmp/b138_sync_final2.log` / `/tmp/b138_freshness_final2.log` |

### 4.3 浏览器面（全部跑在最终产物 `index-DIWEiX3d.js` / 162,183 字节上）

| 套件 | 实测 | 凭证 |
| --- | --- | --- |
| main `--feature=3,52,100,116,141,149` | **59/59 通过 / 0 失败 / 0 SKIP**（F0 注册表自检 1 + F3 11 + F52 20 + F100 5 + F116 3 + F141 12 + F149 8；会话 15:52:43–15:55:14） | `/tmp/b138_final_main.log`，段首预检「入口 `/static/js/index-DIWEiX3d.js` / 162183 字节 — 新鲜且与服务一致」 |
| deep `--module 1`（用户/角色/菜单/限流/文件） | **86 ✅ / 0 ❌** | `/tmp/b138_final_deep_m1.log` |
| deep `--module 2`（系统监控与健康检查） | **55 ✅ / 0 ❌** | `/tmp/b138_final_deep_m2.log` |
| deep `--module 22`（通知中心，含 `<Editor>` 富文本） | **16 ✅ / 0 ❌** | `/tmp/b138_final_deep_m22.log` |
| deep `--module 28`（实时通信与动态数据） | **17 ✅ / 0 ❌** | `/tmp/b138_final_deep_m28.log` |
| a11y `/monitor/health` `/monitor/aiHistory` `/system/file` | 各 **10/10**，`A11Y_EXIT=0` | `/tmp/b138_final_a11y_*.log` |

四段 deep 合计 **174 ✅ / 0 ❌**，每段段首预检同读入口 `index-DIWEiX3d.js` / 162,183 字节。

关键判据逐条读数（main）：
- F3「下载失败：后端理由在提示里且只一条」`count=1`、`toast=b137 注入：备份文件不存在或无权下载（追踪号：b137-backup-…）`；对照组撤掉故障后仍能下载 —— 这是 `plugins/download` 收编到 `blobRequest` 之后**同一条失败结局**仍在位。
- F116 ③「download 事件触发（xlsx 物证）」`ai_history_2026-10-30.xlsx` —— aiHistory 从裸 `fetch` 改走 `blobRequest` → `saveBlob` → `<a download>` 的真实链。
- F149 ④⑤⑥ 后端理由 + 同一条追踪号 + 只一条提示，⑧ 对照组仍能下载。

### 4.4 运行时取证（重启后的 :8080）

`GET /monitor/metrics-summary`（管理员 JWT）⇒ **200** `{"code":200,"data":{"dbBackend":"sqlite","dbConnected":true,"uptimeSeconds":10,"rssBytes":57020416,"vmsBytes":21250048}}`；
`GET /monitor/server` ⇒ 200；`GET /metrics`（未带令牌，本机未配置 `metrics_token`）⇒ 200。
新端点与既有平台运维面同键同守卫，前端健康页第一次拿到结构化 JSON 而不是解析 Prometheus 文本。

### 4.5 数据面判据

| 判据 | 结论 | 说明 |
| --- | --- | --- |
| `backendlog --gate` | **EXIT=2（诚实 UNRUN）** | 窗口 `14:50→16:10Z`（覆盖到最终权威轮结束）与最近一次 deep **全量**轮（2026-10-29 14:45–15:32Z）不相交，窗口内只有分段轮流量 ⇒ 按 ㊱ 判"本轮不作数"；判据照常扫描：**958 条**（INFO 949 + WARN 9；全文件 959、窗口外 1 条不参与判定）/ 扫描 9 / 已登记 9 / **未登记 0** / 非 tracing 行 0 / 整机停顿 0（`/tmp/b138_backendlog_final.log`；早一轮窗口 14:50→15:25Z 的 277 条 / WARN 6 同结论，`/tmp/b138_backendlog.log`） |
| `operlog --gate` | **EXIT=2（诚实 UNRUN）** | 同口径（窗口 `14:50→16:10Z`）；窗口内 **68 条操作 / 失败 0 / 未登记 0**，允许表 83 条（`/tmp/b138_operlog_final.log`；早一轮窗口 12 条 / 失败 0，`/tmp/b138_operlog.log`） |
| `clickfail --gate` | **EXIT=0**（读 b130 全量断面：deep 9 失败 / 1 未救回 / 已登记 1 类；main 0；两路跨度 1.6h < 8h 闸） | 本轮增量数据集（`*-clickfails.incremental.json`）自证 `full=false / planned=attempted / envAbort=0 / 探针 OK / failures 0 / unrecovered 0 / shapes 0`。**不把 b130 断面当本批证据**（b114 先例），本批的结论是"没有产生新形状" |
| `actgate`（action-inventory） | **EXIT=0**（最终产物上）：56 页 / **404 动作 / 覆盖 404（100.0%）/ 点击证据 342（84.7%）/ 行内 59/59**；`backlog 44 → 40`、`stateLocked 22 → 22`；56/56 页落定（最慢 `/monitor/server` 3639ms、通道=请求静默 56、时间兜底 0）；`ℹ 逐页明细与基线有 4 处差异`（`/system/file` 点击 8→9、`/system/notice` 11→12、`/system/role` 14→15、`/system/user` 17→18，动作数与覆盖数逐页不变 ⇒ 差异全在"点击证据 +1"，正是本批把四个 `el-upload` 从 EP 内部 XHR 改走请求层之后点击通道能记到账的直接结果） | `/tmp/b138_final_actgate.log` |

### 4.6 静态与文档面门禁（逐把实跑）

| 族 | 实测 |
| --- | --- |
| 静态/文档面 | `mdtable` / `headingsynth` / `heading` / `recover` / `assertscan` / `flagdisc` / `nclaimsynth` / `nclaim` / `pcdisc` **9 项 PASS**（`/tmp/b138_static1.log`） |
| 后端源码扫描族 | `pgscan` / `tzaudit` / `prodsynth` / `hygsynth` / `ifletsynth` / `hygqualified` / `tenant --full --gate` **7 项 PASS**（`/tmp/b138_backscan.log`） |
| 文档基线对账 | `docnumsynth` + `docnum` **2 项 PASS**（`/tmp/b138_docnum.log`） |
| 产物新鲜度 | 五套件段首预检各自读到同一枚入口 `index-DIWEiX3d.js` / 162,183 字节（main / deep ×4 / a11y ×3 / actgate / perf）；`build-freshness` 前端两腿与后端腿均通过 |
| 采集面/一致性 | `deps:check` 无重复、`i18n-keys`（含 zh/en 叶子集合对等）随 vitest 全量通过 |

## §5 文档与基线

- `AGENTS.md`：门禁表六处**现行值**刷新 —— 后端 lib（1890 → **1894**）、前端单测（218/2066 → **221/2089**）、
  main（新增 b138 段：注册表 156 不变 / 受影响 6 功能 **59/59**）、deep（新增 b138 段：M1/M2/M22/M28 = **174✅**）、
  a11y（新增 b138 段：三条路由 **30/0**）、门禁电池总条数（82 把不变，新增 b138 的"未整跑电池"说明与逐把实跑清单）。
- `docs/optimization/current-baselines.json`：`backend.libPassed` 1890 → **1894**、`frontend` 218/2066 → **221/2089**，
  `source` 追加 b138 段（含最终产物名与字节数）。
- `TESTING.md`：`cargo test --lib` 基线行与 vitest 基线行同步（1894 / 221 文件 2089 例）。
- 由 `docnum` 三向对账（AGENTS / TESTING / JSON）钉住，`--selftest` 通过。

## §6 提交面闭环（钩子改写的不是工作树，是结论）

`stepby-vue` 的 pre-commit 是 lint-staged（`eslint --fix` + `prettier --write`），它会**改写已 staged 的文件再提交**
（AGENTS ㊲）。本批 29 个改动/新增文件全在前端仓，且其中 8 个是 `.test.ts`、1 个是 `tests/e2e/main.mjs`，
格式化一定会碰。顺序按 ㊲ 三步走，一步不换：

1. **先手跑钩子要做的事**：对 `git status` 列出的那 29 个文件逐个跑 `eslint --fix` + `prettier --write`
   （命令见下），然后 `eslint .` 全仓复核 **0 error / 0 warning**、`prettier --check` 这 29 个文件全通过。
   - 这一步抓回两处本批自己的残留：`blobTimeout.guard.test.ts` 的 `matchParen` 与 `healthPage.test.ts` 的
     `okFetch`/`failFetch` 成了死代码（3 条 warning）⇒ 直接删掉（§3 自曝 4）；`Editor` 的 `:action="uploadUrl"`
     与"满足 EP 必填契约"那行注释与事实相反（EP 的 `action` 默认 `'#'`，提供 `http-request` 时不被读）⇒ 删掉
     （§3 自曝 5）。
2. **重建受影响产物并重跑整轮门禁**：删/改源码后 `npm run build:embedded` + `npm run sync:embedded`
   ⇒ 入口 **`index-DIWEiX3d.js` / 162,183 字节**、1023 个文件、目标内 `.map` **0**；`build-freshness` 通过
   （"新鲜且服务即产物"）。浏览器面（main / deep / a11y / actgate / perf）与 `vitest` / `vue-tsc` 全部在
   这枚产物与这批最终字节上重跑，读数见 §4。
3. **用树哈希作证**：`git add` 之后、`git commit` 之前取 `TB=$(git write-tree)`，提交后取
   `git rev-parse HEAD^{tree}`，两枚逐字符相同才算"钩子在提交时一字未改"。

本批实测：

| 仓 | 提交 | `git write-tree`（提交前） | `HEAD^{tree}`（提交后） | 结论 |
| --- | --- | --- | --- | --- |
| `stepby-axum` | `9ecc145` | 未取（Rust 仓无 lint-staged 钩子，`git commit` 不改写工作树） | 未取 | 6 文件 / +219 −19 |
| `stepby-vue` | `d5360bd` | `6c1dfdd548a99286e293a5e2194d5bf296f159f3` | `6c1dfdd548a99286e293a5e2194d5bf296f159f3` | **逐字符相同** ⇒ 钩子（29 文件 eslint --fix + prettier --write）一字未改 |
| 根仓 | `58a2858` | `0927f0d2f6facc8e2638b0fe9e0e63fef812efbe` | `0927f0d2f6facc8e2638b0fe9e0e63fef812efbe` | **逐字符相同** ⇒ 6 文件（台账 / AGENTS / TESTING / 基线 / 两个子仓指针） |
| 根仓（补记 1） | `005c1a5` | `fbf64f6aa85145b0a5fa5dfc288a306d6ddb24fb` | `fbf64f6aa85145b0a5fa5dfc288a306d6ddb24fb` | **逐字符相同** ⇒ 台账 §6 + 悬挂基线 |
| 根仓（补记 2） | `221a308` | `02f123fbac81351880fb9c834d4514e8a37147d2` | `02f123fbac81351880fb9c834d4514e8a37147d2` | **逐字符相同** ⇒ 台账 §4.5 + AGENTS 数据面数字 |

钩子留下的一枚 `git stash create` 备份 `2e56462`（`stepby-vue` 对象库）按 AGENTS ㉙ 处置：其
`^{tree}` = `6c1dfdd…`（与提交前后逐字符相同）、`git diff --name-only 2e56462 HEAD` = **0 文件**
⇒ 结构上未携带任何未提交内容；已并入 `refs/archive/lint-staged-backups`（归档 tip `dd1e95d`，父为
该备份与旧 tip `79992c2`），证据写进 `dispositions`（74 条）后 `--update-baseline` 落盘。复跑三仓审计：
根仓 0 / axum 0 / vue 1（`b4cf85f`，历史归档提交）⇒ **无新增不可达提交**，不需要重做内容回查。

命令（前端仓根）：

```
FILES=$(cat /tmp/b138_stage_all.txt | tr '
' ' ')
npx eslint --fix $FILES && npx prettier --write $FILES
npx eslint . && npx prettier --check $FILES     # 均须 EXIT=0（含 0 warning）
npx vue-tsc --noEmit && npx vitest run          # 221 文件 / 2089 例
npm run build:embedded && npm run sync:embedded
```

## §7 已知边界与待处置

1. **`el-upload` 的 `:action` 通道静态守卫看不见**（`directChannel.guard.test.ts` 文件头已登记）：EP 内部用
   自己的 XHR 发请求，源码里没有 `fetch(`/`axios(`。本批把仓内**四个** `:action` 组件（`Editor` /
   `ImageUpload` / `FileUpload` / `ExcelImportDialog`）全部改走 `:http-request` + `utils/uploadRequest`，
   实测 `grep -rn ':action=' src/` 现为 **0 处**；但这条**局限**是判据级的：将来别处再写 `:action`，守卫
   结构上抓不到 ⇒ 只能靠这条登记 + 评审时 `grep ':action='` 兜住（`utils/generator/html.js` 里那条
   `:action="${el.vModel}Action"` 是**代码生成器的输出模板**，不属本仓运行码）。
2. **四个上传组件没有浏览器级判据**：`utils/uploadRequest.ts` 由 8 条单测钉住契约（成功/附加字段/query/
   失败不抛/401/网络中断/两个纯函数），接线由 `vue-tsc` 的类型面 + 既有上传链路用例（F141 文件页 UI 上传、
   F25 头像）间接覆盖；`deep M22` 只证明通知页的 `<Editor>` 能正常挂载。
   补一条"注入 403 → 只一条提示 + 带追踪号"的浏览器判据需要模拟文件投放（`setInputFiles` + 按 EP 内部
   input 定位），登记为下次全量轮（b140）的候选。
3. **`/metrics` 的 `metrics_token` 分支本轮未做双档实测**：本机未配置该令牌，运行时只证到"新端点 200 +
   旧端点 200"。代码事实（`health.rs` 在配置令牌后对无令牌请求直接 401 + 前端原先裸 `fetch` 不带
   `Authorization`）与 `healthPage.test.ts` 的失败态用例共同支撑修复方向；双档端到端留 b140（要改配置 +
   两次重启，属部署态开关，按《开关规范》⑧ 应在集成测试声明而不是在跑批现场改配置）。
4. **`utils/request` 与 `utils/blobRequest` 仍是两条通道**：前者是 JSON 主通道（拦截器 + 会话失效 + 追踪号），
   后者是二进制直连。本轮把后者的四项纪律收成一份实现并用 `directChannel.guard` 把"新增旁路"变成会红的事，
   但**没有**把二者合并成一条（blob 响应不能走 JSON 拦截器，强行合并会把 8 个下载点拖进解析分支）。
