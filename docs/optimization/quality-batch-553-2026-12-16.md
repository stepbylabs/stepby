# 质量批次 b553 — URL fragment 凭据脱敏、出站响应读错脱敏与分页截断/WS 帧边界

- 日期：2026-12-16
- 起点：根 `bd1997871e86ac549afd0137e03c359c9885abd9` / 后端 `1119e948948dac9dd4804a6dc0e303c8663302f8` / 前端 `e9afc24f9a47999f14d8d7a5b22cbc2fe262c987`（三仓 clean，b552 终态）
- 性质：URL fragment 中的查询凭据（OAuth 回调 `#access_token=...`）未被自由文本脱敏覆盖；出站响应体读失败错误文本直接透传 `reqwest::Error` 可回显带凭据 URL 与部署路径；分页合成在服务端 total 小于实际返回行数时会静默丢行且误报未截断；通知 store 的 WS 帧处理缺少畸形 data 兜底且先连接后挂监听。P2 隐私/安全/正确性/可靠性

## 1. 扫描取证

本轮继续扫描后端 `common` 共享能力与前端 `utils`、`composables`、`store/modules` 链路，重点核对脱敏口径一致性、出站错误文本边界、分页边界与事件总线帧处理：

| 扫描面 | 结果 | 判定 |
| --- | --- | --- |
| `stepby-axum/src/common/redact.rs` | `redact_query_values` 只把 `?` 与 `&` 当查询对起始符，且无 `?`/`&` 时提前返回；URL fragment 形如 `#access_token=SECRET` / `#token=SECRET&state=x` 的第一个凭据参数不会被遮蔽 | 确认真实缺陷（P2 隐私：fragment 凭据进入错误日志与响应文本） |
| `stepby-axum/src/common/http_body_limit.rs` | 文档声明 `Read` 变体已脱敏为错误文本，但实现直接 `BodyLimitError::Read(e.to_string())`；`reqwest::Error` 文本可能回显带查询/fragment 凭据的 URL 与绝对路径，并被日志/错误体继续传递 | 确认真实缺陷（P2 安全/隐私：出站读错明细未脱敏） |
| `stepby-vue/src/utils/telemetrySanitize.ts` | `redactTelemetryText` 的 `QUERY_PAIR_RE` 只匹配 `[?&]`，前端遥测与错误上报对 fragment 查询凭据存在与后端同源的漏遮蔽缺口 | 确认真实缺陷（P2 隐私：前后端脱敏口径不一致） |
| `stepby-vue/src/utils/paging.ts` | `fetchAllPages` 最终用 `Math.max(total, capped.length)` 算总数、却用原始 `total > capped.length` 判截断；服务端声明 `total` 小于实际返回行数且首屏超过 `maxRows` 时会静默截掉行并返回 `truncated=false` | 确认真实缺陷（P2 正确性/UX：静默丢数据且无截断提示） |
| `stepby-vue/src/store/modules/notification.ts` | `onNotice`/`onOperLog`/`onSystem` 直接读取 `msg.data.action`/`msg.data.title`/`msg.data.kind`，缺 `data` 或 `data` 非对象的畸形 WS 帧会在事件总线回调内抛 `TypeError`，中断后续订阅者派发；`init()` 先 `wsService.connect()` 再挂 `open`/消息监听，若连接在 `connect()` 内同步派发 `open` 会漏接 | 确认真实缺陷（P2 可靠性：单条坏帧自毁通知与连接状态链路，监听注册时序脆弱） |
| 已核查未定案的相邻候选 | 后端 `common/ssrf.rs`、`common/upload_scan.rs`、`common/outbound_error_body.rs`、`common/http_download.rs`、`common/dataset_sql.rs`、`common/custom_scope.rs`、`common/idempotency_slot.rs`、`common/page.rs`、`common/cleanup_range.rs`、`common/order_num.rs`、`common/cron_compat.rs`；前端 `utils/queryUrl.ts`、`utils/apiCache.ts`、`utils/webStorage.ts`、`utils/sessionExpiry.ts`、`utils/wsSessionEvents.ts`、`utils/retryAfter.ts`、`utils/requestAbort.ts`、`composables/useCommandRun.ts`、`useVisiblePolling.ts`、`useActivatedEvents.ts`、`useMobileTableCards.ts`、`useSessionTimeout.ts`、`store/modules/notice.ts`、`tagsView.ts` 等 | 均已核对；`sanitize_telemetry_page_url` 已丢弃整段 hash，`outbound_error_body` 复用共享脱敏会同步获得 fragment 修复；其余候选无同轮必须修复的确定缺陷 |

## 2. 缺陷取证

- fragment 查询对漏脱敏：`redact_query_values("OAuth failed: https://h/cb#access_token=SECRET&state=xyz")` 在旧实现中包含 `?` 与 `&`，循环从 `&state=` 开始遮蔽，仅把 `#access_token=SECRET` 原样保留；单参数 `"#token=SECRET"` 更因不含 `?`/`&` 直接提前返回。前端 `redactTelemetryText` 的同一正则在遇到 `#access_token=` 时完全无匹配。OAuth 隐式回调、密码重置落地页等常把凭据放在 fragment 中，错误上报、AI 请求明细与操作审计都会承接这类字符串。
- 出站读错文本透传：`read_response_limited` 的 `resp.chunk().await.map_err(|e| BodyLimitError::Read(e.to_string()))` 没有走 `redact::fold_abs_paths` 与 `redact::redact_query_values`，与同目录 `outbound_error_body` 的“读失败先脱敏再截断”口径分叉；调用方会把该文本拼进日志/响应原因，带签名的 URL 查询参数、fragment 参数与服务器绝对路径会原样出现在错误明细中。
- 分页截断误判：`fetchAllPages` 在 `first` 返回 `rows.length=3`、声明 `total=1`、`maxRows=2` 时，`capped` 长度为 2，但 `total=max(1,2)=2`、`truncated = 1 > 2 = false`；调用方收到 2 行且认为数据完整，第 3 行被静默丢弃。声明值偏小也可能是后端聚合统计延迟或兼容接口漏填 total。
- WS 畸形帧：`onNotice` 访问 `msg.data.action`，`onOperLog` 访问 `msg.data.title`/`businessType`，`onSystem` 访问 `msg.data.kind`/`message`；帧仅带 `{type:"notice"}` 或 `data:null` 时回调抛 `TypeError`。`websocket.ts` 的 `onmessage` 仅包住单次 `emit`，异常会中断同帧其他订阅者与通用消息派发；`init()` 中 `wsService.connect()` 位于 `wsService.on(...)` 之前，同步 open 替身（测试/嵌入环境）下会丢失连接状态初始化。
- 同类扫描：前端 `utils/telemetrySanitize.ts` 的 `sanitizePageUrl` 已把 hash 整体丢弃，不受 fragment 泄漏影响；`utils/frontendErrorReporter.ts` 复用 `redactTelemetryText`，修复后自动覆盖；后端 `outbound_error_body` 已复用 `redact_query_values`，修复后同步覆盖；其余 WS 订阅方 `TaskProgress` 已有 `!data` 守卫，`flow` 不读取 `msg.data`，未发现同族裸访问。

## 3. 方案比较

| 方案 | 做法 | 结论 |
| --- | --- | --- |
| A. 只在单个调用点手写补充正则 | 在 OAuth/错误上报等少数已知入口分别替换 `#token=` | 不采用：分散口径，后续调用点继续漏，且难以覆盖 AI/操作审计等公共通道 |
| B. 共享脱敏原语把 `#` 纳入查询对起始符（采用） | 后端 `redact_query_values` 对 `?` / `&` / `#` 同权扫描，提前返回条件同步加入 `#`；前端 `QUERY_PAIR_RE` 改为 `([?&#])`；保留键名只遮蔽值，幂等且不影响无 `=` 的普通 anchor/CSS 色值 | **采用**：一处修复同时覆盖后端错误日志、外呼响应体、前端遥测；与既有脱敏口径一致，测试可证伪 |
| C. 出站读取仅在 `BodyLimitError::Display` 输出固定文案 | 丢弃所有底层 reason | 不采用：排障需要的错误原因（超时、连接重置、协议错误）会丢失；应脱敏后保留可用诊断 |
| D. 复用路径折叠与查询脱敏原语构造读错明细（采用） | `http_body_limit.rs` 新增 `sanitize_read_detail`，先 `fold_abs_paths` 再 `redact_query_values` 并压成单行，所有 `chunk()` 读错统一经此出口 | **采用**：与 `outbound_error_body` 同源同口径，保留诊断信息同时消除路径与凭据泄漏 |
| E. 服务端返回 total 偏小时取 `rows.length` 兜底并据此判截断（采用） | `observedTotal = Math.max(total, rows.length)`，返回 `total: observedTotal`，`truncated: observedTotal > capped.length` | **采用**：声明值可信时行为不变；声明值小于实际观测时以已见行数为下界，超过 `maxRows` 时如实标记截断 |
| F. 分页遇到矛盾直接抛错 | total 小于 rows.length 时拒绝返回 | 不采用：会把可恢复的分页读取变成页面报错，且不同后端接口对 total 的定义存在历史差异 |
| G. 通知监听回调先归一 data/timestamp 并调整注册顺序（采用） | 新增 `messageData`/`messageTimestamp`，缺 data 或非对象回落 `{}`、时间戳非法回落 `Date.now()`；`init()` 先注册六个监听再 `connect()` | **采用**：单条坏帧不再抛错或中断总线，同步 open 也不丢监听；保留原有正常帧行为与默认 action |
| H. 在 websocket.ts 的事件发射层统一 try/catch 隔离所有监听 | 每个订阅回调包 try/catch | 不采用：治标且隐藏各订阅者自身的输入契约缺陷；仍在各订阅方做归一化，websocket 解析层已有 JSON 兜底 |

## 4. 落地

### F1 后端自由文本脱敏覆盖 fragment 查询对（`src/common/redact.rs`）

- `redact_query_values` 的快速返回条件补齐 `#`，扫描循环接受 `#` 作为查询对起始符；`is_query_value_end` 已把 `#` 作为值终止符，因此 `?x=1#token=SECRET` 会同时遮蔽两段值。补充 fragment 凭据、单 fragment 参数、`?` 后紧邻 `#` 以及 CSS 色值反证单测。

### F2 后端出站响应读错明细共享脱敏（`src/common/http_body_limit.rs`）

- 新增 `sanitize_read_detail`，统一执行 `fold_abs_paths` 与 `redact_query_values`，再把连续空白压成单行；`read_response_limited` 的 `resp.chunk()` 失败改用 `BodyLimitError::Read(sanitize_read_detail(&e.to_string()))`。新增 `read_failure_detail_is_redacted_before_surfacing` 断言带查询/fragment 凭据与 Windows 绝对路径的读错明细被脱敏、路径折为占位且错误 Display 不含泄露值。

### F3 前端遥测自由文本脱敏覆盖 fragment 查询对（`src/utils/telemetrySanitize.ts`、`src/utils/telemetrySanitize.test.ts`）

- `QUERY_PAIR_RE` 起始符扩为 `[?&#]`，更新注释与函数文档；新增 fragment 查询对、单 fragment 参数、`?` 后接 `#` 与 CSS 颜色反证用例，验证与后端同口径。

### F4 前端分页 total 矛盾时以已取行数兜底截断（`src/utils/paging.ts`、`src/utils/paging.test.ts`）

- `fetchAllPages` 末尾改为 `observedTotal = Math.max(total, rows.length)` 并据此返回 `total` 与 `truncated`；新增 `服务端 total 小于实际返回行数 ⇒ 以已取行数兜底并如实标注截断` 用例覆盖 `maxRows` 截断与完整返回两种分支。

### F5 前端通知 WS 帧防御与监听注册顺序（`src/store/modules/notification.ts`、`src/store/modules/notification.test.ts`）

- 新增 `messageData` 与 `messageTimestamp`，`onNotice`/`onOperLog`/`onSystem` 统一归一 `data` 与时间戳；`init()` 先注册 `open`/`close`/`notice`/`operLog`/`system`/`reconnectFailed` 监听再调用 `wsService.connect()`。新增监听先于连接与缺 data 帧不抛错且保默认字段两条回归测试。

## 5. 验证

| 命令 | 结果 |
| --- | --- |
| 后端 `cargo test common::redact:: --lib` | 20 passed，0 failed，3303 filtered out（含新增 fragment 回归） |
| 后端 `cargo test common::http_body_limit:: --lib` | 5 passed，0 failed，3318 filtered out（含新增读错脱敏回归） |
| 后端 `cargo test common::outbound_error_body:: --lib`（影响面） | 10 passed，0 failed，3313 filtered out |
| 后端 `cargo fmt -- --check`、`cargo clippy --all-targets -- -D warnings` | 均 EXIT=0，零 warning |
| 前端变化面与影响面 4 个测试文件（`frontendErrorReporter.test.ts`、`telemetrySanitize.test.ts`、`paging.test.ts`、`notification.test.ts`） | 72 passed，0 failed（17 + 14 + 11 + 30） |
| 前端 `npm run typecheck`、`npm run lint`、改动 6 文件 `prettier --check` | 均 EXIT=0，ESLint 零 warning，Prettier 全部符合 |
| 前端 pre-commit lint-staged | 提交 `b81ab5c` 时对 6 个暂存文件执行 `eslint --fix` 与 `prettier --write` 成功；钩子自动备份 `a6b1e31` 已按树哈希尺归档 |
| 文档门禁、手工守卫、graphify 与只读悬挂审计 | 结果见 §8 |

## 6. 同类横向检索

| 维度 | 检索键 | 命中与判定 |
| --- | --- | --- |
| 后端自由文本查询脱敏 | 后端检索 `redact_query_values(`、`split_once('?')`、`contains('?')` | `redact_query_values` 是自由文本唯一公共入口，已覆盖 `?`/`&`/`#`；调用方 `outbound_error_body`、AI 错误构造点与 `http_body_limit` 自动继承；`sanitize_oper_url` 仅处理 HTTP 请求 URI（无 fragment），`sanitize_telemetry_page_url` 整段丢弃 hash，无同族泄漏 |
| 后端响应体读错明细 | 后端检索 `BodyLimitError::Read`、`read_response_limited`、`unreadable_sentinel` | `read_response_limited` 所有读取失败分支均已走 `sanitize_read_detail`；`outbound_error_body` 继续使用自己的可读失败哨兵与共享脱敏；`upload_scan`/`ip_location` 等非响应体读错不传带凭据 URL 到用户文本，未发现同族漏口 |
| 前端遥测自由文本脱敏 | 前端检索 `redactTelemetryText(`、`QUERY_PAIR_RE`、`sanitizePageUrl` | 唯一正则已扩 `#`；`redactTelemetryText` 被 `frontendErrorReporter.ts` 与 `errorHub` 上报链复用，修复自动覆盖；`sanitizePageUrl` 仍按 URL 解析后丢弃 hash，不需改动 |
| 前端分页截断判据 | 前端检索 `fetchAllPages(`、`truncated:`、`Math.max(total` | 分页合成仅 `utils/paging.ts` 一处，所有导出/列表 consumer 共用；无其它 totals 判断旁路；新增归一修复覆盖所有调用方 |
| 前端 WS 订阅输入防御 | 前端检索 `wsService.on(`、`msg.data`、`handlers.get(` | `notification.ts` 三处裸访问已归一；`TaskProgress` 已有 `data`/`taskId` 缺失早退守卫，`flow/index.vue` 不读取 data，`wsSessionEvents.ts` 仅读 type；`websocket.ts` JSON.parse 已有兜底，无其它同族缺陷 |
| 监听注册与连接顺序 | 前端检索 `wsService.connect(`、`wsService.on(` | 生产调用仅在通知 store 首次初始化与重连路径/登出路径；本轮统一先挂监听再建连接，避免同步事件漏接 |

## 7. 已知边界

- fragment 查询对脱敏采用启发式 `#key=value` 识别，因此错误文本里形如 `#a=b` 的普通文本也会把值替换为 `***`；与既有 `&k=v` 误伤口径一致，换取凡是 URL 片段凭据都不落地，测试已覆盖无等号 CSS 色值不受影响。
- `sanitize_read_detail` 保留底层网络错误原因并压成单行，不含字节级截断；`BodyLimitError::Display` 仍带固定前缀，调用方若需长度上限可按既有响应体截断策略继续裁剪。
- 分页 total 兜底只保证返回结构如实标记 `truncated` 与已观测总数，不自动追加请求去补齐服务端矛盾声明；调用方仍按 `truncated` 提示用户或缩小条件。
- 通知帧缺少 data 时按空对象处理：notice 进入默认 `published` 通知中心条目（内容为 `{}`），operLog/system 生成空字段条目；这是为了保持旧帧兼容与可观测性，正常帧不受影响。
- 本轮按每十轮一次全量测试的约定只跑变化面/影响面测试，未跑全量测试；改动无数据库迁移、路由变更或新增依赖。

## 8. 提交、悬挂提交与 graphify

- 起点基线三仓 clean：根 `bd1997871e86ac549afd0137e03c359c9885abd9`、后端 `1119e948948dac9dd4804a6dc0e303c8663302f8`、前端 `e9afc24f9a47999f14d8d7a5b22cbc2fe262c987`。
- 后端代码提交 `22b809c4f0eeaf9dae82a46a42136aac840304cb` `fix(backend,b553): redact fragment credentials and sanitize body read errors`（2 文件 +53/−4）。
- 前端代码提交 `b81ab5c2ecdb3db001ae66f4aca8b7498a40d35c` `fix(frontend,b553): redact fragment queries, fix paging truncation and harden WS frames`（6 文件 +80/−17）。
- 根仓首提交 `a452514ffd1466f03cf1ec308384effc68cf24d0` `docs(b553): record fragment redaction, body read sanitization and pagination/WS fixes`（5 文件 +139/−4），含本台账、`CHANGELOG.md`、悬挂基线归档登记与两个子模块指针。
- 首次文档门禁 `python scripts\run-gates.py --only doc --log _b553_docgate1.log`：**7 PASS / 0 FAIL / 0 UNRUN（共 7，192s）**；docgate 173.1s、dupdoc 1.7s、docdeltasynth 13.2s、docdelta 0.9s、metricsdoc 0.8s、docnumsynth 2.1s、docnum 0.4s 全部通过；11 项手工守卫首次运行发现本台账 §6 表格单元格内代码片段含字面竖线（`md_table_guard` EXIT=1），已改为文字描述并复跑全部 11 项（md_table_guard、doc_heading_guard、doc_entry_glue_scan --gate、doc_dup_guard --gate、md_surface --consistency、doc_delta_guard、doc_baseline_check --gate、n_claim_check、doc_num_guard、n_ref_check --gate、eol_discipline）全部 EXIT=0。
- 悬挂提交审计：前端新增 lint-staged 备份 `a6b1e31a63718257a6d3ea602224bfc51f145c6a`（`^{tree}` 与前端 HEAD `b81ab5c^{tree}` 相同 `647dd930bc3b2f98636f39c2e6bef0279cb981d1`，`git diff --name-only` 为空 ⇒ 无独有内容缺失）。已以旧归档 tip `c581b61f51460d7f997dee2a4efb38316e922005` 与本枚为父生成归档包装 `f5a4dd52014a50625f58c424cdca4947a77d7226`，`refs/archive/lint-staged-backups` 前移并核对可达；基线 dispositions 已登记证据并执行 `--update-baseline`，archived 段由 365 枚增至 366 枚，只读 `dangling_audit.py` 恢复 43 枚 EXIT=0。
- graphify 已执行 `graphify update . *> _b553_graphify.log`（EXIT=0）：增量重提取 22/2748 个扫描文件，重建 45733 nodes / 95424 edges / 1691 communities（b552 为 45690 / 95323 / 1690）；保留 404 saved labels，246 communities 按 hub 重命名；warning 为 55 个不支持扩展跳过、2 个 `.sql` 缺 `tree_sitter_sql`、1 个 `telemetrySanitize.test.ts` 无声明符号；`graphify-out` 已被 ignore，不纳入提交。
- 收尾文档门禁 `python scripts\run-gates.py --only doc --log _b553_docgate2.log` 确认 **7 PASS / 0 FAIL / 0 UNRUN（共 7，19s）**（docgate 5.8s、dupdoc 0.9s、docdeltasynth 9.6s、docdelta 0.6s、metricsdoc 0.6s、docnumsynth 1.5s、docnum 0.2s）；11 项手工守卫（同首次清单）在收尾差异上复跑全部 EXIT=0；提交后核对三仓 clean 且根仓 `git ls-tree HEAD stepby-axum stepby-vue` 与子仓 HEAD 一致。

## 9. 文件清单

- 修改：`stepby-axum/src/common/redact.rs`
- 修改：`stepby-axum/src/common/http_body_limit.rs`
- 修改：`stepby-vue/src/utils/telemetrySanitize.ts`
- 修改：`stepby-vue/src/utils/telemetrySanitize.test.ts`
- 修改：`stepby-vue/src/utils/paging.ts`
- 修改：`stepby-vue/src/utils/paging.test.ts`
- 修改：`stepby-vue/src/store/modules/notification.ts`
- 修改：`stepby-vue/src/store/modules/notification.test.ts`
- 新增：`docs/optimization/quality-batch-553-2026-12-16.md`
- 修改：`CHANGELOG.md`
- 修改：`docs/optimization/dangling-audit-baseline.json`（archived 365 → 366，新增备份 `a6b1e31` 的逐枚证据；只读审计维持 43 枚）