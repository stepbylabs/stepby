# 质量批次 b533 — 下载文件名清洗先于扩展名继承、响应拦截器空体与适配器稳健性、下载 MIME 保留、错误中心订阅隔离

- 日期：2026-12-16
- 起点：根 `9456e34dfc92a48e0b23d5c578de76c223eba009` / 前端 `7d8d7468c4f07c398672c372da299fc1cdb85c3a` / 后端 `303aced6530535d7d5e33ed151155dc85f33d14e`（三仓 clean）
- 性质：后端响应头构造顺序缺陷与前端传输/错误中心健壮性缺陷（脏文件名生成隐藏文件 `.xlsx`、合法空 JSON 响应或缺失适配器字段导致成功拦截器抛错、下载重包 Blob 丢失 MIME、订阅者抛错中断错误上报链路；P1/P2 可靠性与用户体验）

## 1. 扫描取证

本轮覆盖后端通用模块（`common/http_download.rs`、`excel.rs`、`query_norm.rs`、`page.rs`、`custom_scope.rs`、`risk_control.rs`、`breaker.rs`、`write_guard.rs`、`resource_gate.rs`、`config_policy.rs`、`audit_snapshot.rs`、`db_error.rs`、`http_status.rs` 及下载构造点）与前端通用工具及请求链路（`utils/request.ts`、`utils/errorHub.ts`、`plugins/download.ts`、`utils/blobRequest.ts`、`utils/blobError.ts`、`utils/saveBlob.ts`、`utils/saveHttpBlob.ts`、`utils/webauthn.ts`、`utils/validate.ts`、`utils/queryUrl.ts`、`utils/formValidate.ts`、`utils/safeI18n.ts`、`utils/cronPreview.ts`、`utils/stepby.ts`、`utils/telemetrySanitize.ts` 等），并对跨端下载头/下载通道与错误上报做同口径检索：

| 扫描面 | 结果 | 判定 |
| -------------------------------------------------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| 后端 `common/http_download.rs::apply_download_headers` | 旧顺序先 `ensure_extension(filename, fallback)` 再交给两个 `*_header` 内部调用 `sanitize_filename`。清洗后为空的脏基名（如引号/CRLF 或纯空白）在补扩展名时被当成非空基名，拼出 `<脏串>.xlsx`，随后清洗成隐藏文件 `.xlsx` 而非回落 `export.xlsx`；尾随空格基名变成 `report .xlsx`；fallback 尾随空白还会被继承进扩展名 | 确认真实缺陷（P2）：`/system/flow/export` 等 16 条导出与归档/备份/代码包下载共用此入口，异常文件名落到错误保存名，两个响应头一致地错 |
| 前端 `utils/request.ts` 响应成功拦截器 | 2xx 响应体为 `null` / `undefined`（合法 JSON null、空响应或网关兜底）时直接读 `data.code` 抛 TypeError；二进制分支直接读 `res.request.responseType`，axios fetch 适配器或自定义适配器未提供 `res.request` 时抛 TypeError；截断/文件名侧道写入也未判对象 | 确认真实缺陷（P1/P2）：成功响应在拦截器内变成异常，二进制下载在缺失适配器对象时 100% 失败；异常绕过统一错误分类/追踪号链路 |
| 前端 `utils/request.ts::download` 与 `plugins/download.ts::runDownload` | 两处保存前都用 `new Blob([data])` 重包 Blob，未传 `{ type }`，按规范新 Blob 的 `type` 为空串；同仓 `api/system/backup.ts` / `auditChange.ts` 已保留原 Blob 类型 | 确认真实缺陷（P2）：所有走下载通道的导出/资源文件丢失响应 Content-Type，浏览器/插件只能按扩展名猜，且与 `blobRequest` 通道保留类型不一致 |
| 前端 `utils/errorHub.ts` | `get issues()` 直接返回内部可变数组；`subscribe` 注册即回调和 `emit` 的 `listeners.forEach` 均无异常隔离，任一订阅者抛错会中断后续订阅者并反向把异常抛回 `record` / `report` 调用方 | 确认真实缺陷（P2）：错误监控本身位于请求失败/全局异常兜底链路，订阅者异常会把一次普通错误升级成拦截器异常并丢失其他订阅者通知；`request.ts` 的钳制事件广播已用同款 try/catch 隔离 |
| 其余后端/前端模块 | 复核 URL 校验、数据权限条件、限流/熔断/写闸、Excel 导入导出、CSV/缓存/存储/时区/校验等既有修复面 | 未发现新的确定缺陷，不改动 |

## 2. 缺陷取证

- 后端下载文件名：`sanitize_filename` 会删除 `"`、CR、LF、NUL、反斜杠并把其余控制字符替换为 `_`、再 trim；`ensure_extension` 仅当文件名没有 `Path::extension` 时从 fallback 继承扩展名。旧实现 `apply_download_headers` 先补扩展名：`filename = "\"\r\n"`、`fallback = "export.xlsx"` 时，先得到 `"\"\r\n.xlsx"`，清洗后变 `.xlsx`；`filename = "   "` 同样得到 `.xlsx`；`filename = "report "` 得到 `report .xlsx`；`fallback = " export.xlsx "` 的扩展名还带尾随空格。该入口是 9 处调用（8 个文件，`tool_gen_handler.rs` 两处）的唯一接线（16 条 xlsx 导出、审计 CSV、归档 JSONL、备份、代码包、录制脚本等均走 `apply_download_headers`），保存名错误会直接暴露给用户。
- 前端响应拦截器：axios 对 JSON 响应做 `JSON.parse`，空体可为 `undefined`/`''`，字面量 `null` 是合法 JSON 载荷；旧代码 `const data = res.data as { code?: number; msg?: string }` 后立即 `data.code`，对 `null`/`undefined` 直接抛 `Cannot read properties of null/undefined (reading 'code')`，把 2xx 成功变成异常（且此时进度条已收尾、调用方拿到的是 TypeError 而非统一文案）。二进制判定旧代码 `res.request.responseType` 无保护，fetch 适配器或测试/自定义适配器响应无 `request` 时同样抛错；随后 `_truncated` / `_filename` 侧道也假定 `res.data` 是对象，空二进制载荷会抛错。
- 下载 MIME：`new Blob([data])` 不传 `options` 时新 Blob `type === ''`，即使 `data` 原本是 `application/vnd.ms-excel` / `image/png`。`utils/request.ts::download()` 对所有保存文件重包，`plugins/download.ts::runDownload()` 只有 `zip()` 显式传 `application/zip`，`name()` 与 `resource()` 都丢类型；而 `api/system/backup.ts` 与 `auditChange.ts` 使用 `blob instanceof Blob ? blob : new Blob(...)` 保留原类型，四条下载通道口径分裂。文件类型丢失会影响浏览器按类型处理/显示与依赖 MIME 的保存行为。
- 错误中心订阅：`issues` getter 返回 `this.items` 本体，外部 `push`/`splice` 会直接污染监控列表；`subscribe` 的立即回调若抛错会从调用点抛出且留下已注册的坏订阅；`emit` 中 `forEach` 一旦某个回调抛错，后续订阅者收不到更新，异常还会从 `record`/`report` 抛出。`record`/`report` 的调用方包含响应拦截器与全局错误处理器，这条链路本身必须“尽力而为、不再制造新错误”。

## 3. 方案比较

| 方案 | 做法 | 结论 |
| ---------------------------------------------------------------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| A. 后端在 `ensure_extension` 内自行清洗输入 | 让补扩展名函数内部调用 `sanitize_filename` | 不采用：`ensure_extension` 是纯扩展名工具且单测直接断言原始输入形态，清洗责任属于响应头入口；分散后两个头与扩展名仍可能各用不同中间值 |
| B. `apply_download_headers` 入口先清洗 filename 与 fallback，再 `ensure_extension`，两个头共用最终名（采用） | 入口统一 `safe_name` / `safe_fallback` | **采用**：最小改动；脏基名清洗后为空自然走既有 fallback（含纯点号/空串），尾随空格基名在补扩展名之前去掉，fallback 空白不会进入扩展名；两个头仍共用同一最终名，现有 11 项下载头测试不回归 |
| C. 去掉扩展名继承或把异常文件名一律拒绝 | 不补 `.xlsx` 或返回 400 | 不采用：基名继承扩展开已由 b421 验收（Windows 双击打开需求），异常名应兜底而不是阻断下载 |
| D. 前端成功拦截器只加 try/catch 吞掉空体异常 | 捕获后返回原响应 | 不采用：会把真正的 `res.data` 结构错误也吞掉；且无法区分 HTML 200 判据/追踪号读取/业务码判断，后续逻辑仍缺值 |
| E. `res.data` 非对象按 `{}` 解析 envelope，返回仍沿用原始 `res.data`；`responseType` 回落 `res.config.responseType`，侧道写入判对象（采用） | 保留 primitive/空体成功语义，仅避免属性访问崩溃 | **采用**：对已有正常对象/HTML 200 路径逐字节等价；null/undefined 成功响应不再抛错，缺失 `res.request` 的适配器也可正确进入 blob 分支；HTML 200 仍在同一拦截器被拒绝 |
| F. 下载通道直接把原 Blob 交给 `saveAs` 或重包时传 `{ type }`（采用） | `new Blob([data], { type: 显式 mime 或 res.data.type })` | **采用**：保持现有重包形状（统一字节副本、避免把响应扩展属性带进保存对象），同时保留 MIME；`zip()` 的显式 `application/zip` 优先不变，`name()/resource()` 继承响应类型 |
| G. 错误中心回调逐个 try/catch 隔离并返回 issues 快照（采用） | 新增私有 `notify`，`issues` 返回浅拷贝 | **采用**：与 `request.ts` 钳制事件广播的既有纪律一致；订阅者异常只记录控制台不递归上报 errorHub（否则回调内错误会再次触发上报形成环）；列表项对象仍保持引用以维持既有去重合并语义 |
| H. 在调用方包住 `errorHub.subscribe/report` 或去掉订阅通知 | 调用方兜底或取消即时回调 | 不采用：调用方遍布布局/监控组件，无法穷尽；取消即时回调会破坏挂载前已产生问题的展示（b124 既有判据） |

## 4. 落地

### F1 下载响应头先清洗再继承扩展名（后端 `http_download.rs`）

- `apply_download_headers` 先对 `filename` 与 `fallback` 调用 `sanitize_filename`，再把清洗结果交给 `ensure_extension`，两个 `content_disposition_header` / `download_filename_header` 共用最终 `name` 与清洗后的 fallback。
- 新增单测 `apply_download_headers_sanitizes_before_inheriting_extension`：覆盖引号+CRLF 基名回落 `export.xlsx`（不生成 `.xlsx`）、纯空白基名回落、`report ` 尾随空格基名补成 `report.xlsx`、脏 fallback 尾随空格不进入扩展名；两个响应头同步断言。

### F2 响应成功拦截器空体与适配器稳健性（前端 `request.ts`）

- envelope 读取改为仅对非 null 对象读取 `code`/`msg`，其它响应体按缺省 `code=200` 继续后续判据并返回原始 `res.data`。
- 二进制判别改为 `const responseType = res.request?.responseType ?? res.config?.responseType`；截断标记与 `download-filename` 只写对象形态的 `res.data`，解码失败保留调用方兜底名。
- `request.htmlResponse.test.ts` 新增 3 条：JSON `null` 正常 resolve、`undefined` 空体正常 resolve 且不报错、缺失 `res.request` 时按 `config.responseType` 识别 blob 并挂载解码后的服务端文件名。

### F3 下载通道保留 MIME（前端 `request.ts` 与 `plugins/download.ts`）

- `utils/request.ts::download` 改用 `new Blob([data], { type: data.type })`。
- `plugins/download.ts::runDownload` 改用 `new Blob([res.data], { type: opts.mime || res.data.type })`，`zip()` 显式传入的 `application/zip` 仍优先。
- `request.download.test.ts` 真载荷用例断言保存 Blob 的 `type === 'application/vnd.ms-excel'`；`plugins/download.test.ts` 首条用例断言保存 Blob 保留 `application/octet-stream`。

### F4 错误中心订阅隔离与只读快照（前端 `errorHub.ts`）

- `issues` getter 返回 `[...this.items]` 浅拷贝快照；新增私有 `notify` 包装回调，`subscribe` 立即通知与 `emit` 全部经 `notify`，异常仅 `console.error` 记录，不向业务调用点抛出。
- `errorHub.test.ts` 新增 2 条：坏订阅者注册与后续 `record` / `report` 均不抛错且正常订阅者逐次收到通知；外部修改 `issues` 快照不影响内部记录。

## 5. 验证

| 命令 | 结果 |
| -------------------------------------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| 后端 `cargo fmt` / `cargo fmt -- --check` | PASS |
| 后端变化面 `cargo test --lib http_download` | **12 passed**（原 11 条 + 新增 `apply_download_headers_sanitizes_before_inheriting_extension` 1 条），0 failed |
| 后端 `cargo check --lib` 与 `cargo clippy --lib -- -D warnings` | 均 EXIT=0，零 warning |
| 前端变化面 `npx vitest run` 14 个请求/错误中心/下载相关测试文件 | **14 files / 153 tests passed**（含 request.htmlResponse 新增 3 条、request.download 新增断言、plugins/download 新增断言、errorHub 新增 2 条） |
| 前端影响面 `npx vitest run src/utils/persistResult.test.ts src/layout/components/ErrorMonitor/index.test.ts src/components/AnnouncementBanner/index.test.ts` | **3 files / 35 tests passed**（errorHub 订阅/快照消费方回归） |
| 前端 `npx eslint` 改动 7 文件 | EXIT=0 |
| 前端 `npx prettier --write` 改动 7 文件及 `npx prettier --check` | PASS（写入后检查全部匹配 Prettier 风格） |
| 前端提交钩子 lint-staged | PASS（eslint --fix、prettier --write） |
| 文档门禁与 11 把手工守卫 | 结果见 §8 |
| 全量测试 | 按“每十轮一次”约定本轮仅跑变化面与影响面，未跑全量 |

## 6. 同类横向检索

| 维度 | 检索键 | 命中与判定 |
| -------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| 下载头构造与清洗顺序 | 后端 `apply_download_headers`、`ensure_extension`、`sanitize_filename`、`content_disposition_header`、`download_filename_header` 全仓检索 | `apply_download_headers` 是 9 处调用（8 个文件，`tool_gen_handler.rs` 两处）的唯一配对入口（`audit/handler.rs`、`common/excel.rs`、`common_handler.rs`、`op_recording_handler.rs`、`tool_gen_handler.rs` 两处、`sys_user_handler.rs`、`sys_oper_log_handler.rs`、`sys_backup_handler.rs`）；`op_recording.rs::sanitize_filename` 是录制文件名 slug 的独立口径，不参与响应头与扩展名继承，无需同步改动；其余调用点已随唯一入口修复覆盖。 |
| 前端 Blob 重包 MIME | 前端 `new Blob([` 全仓检索 | 生产下载路径只有 `utils/request.ts::download` 与 `plugins/download.ts::runDownload` 两处会重包响应 Blob，均已改为传 `{ type }`；`api/system/backup.ts` 与 `api/system/auditChange.ts` 本来就对已为 Blob 的值原样透传；`utils/saveBlob.ts::saveDataUrl` 已显式传 mime；AI 导出 CSV、代码生成文本等本地生成 Blob 各自已有显式 type。未发现第三处丢失响应的 Blob MIME。 |
| 响应拦截器空体/适配器读取 | 前端 `res.request.responseType`、`res.data.code`、`service.interceptors.response` 全仓检索 | 生产响应拦截器只有 `utils/request.ts` 一处，空体读取与适配器读取均已处理；`utils/blobRequest.ts` 是裸 axios 下载通道，失败体解析经 `readBlobErrorBody`（对非对象/空体返回 undefined）与 `pickTraceId`（对象判定）保护；未发现第二套成功拦截器。 |
| 错误中心订阅与广播隔离 | 前端 `errorHub.subscribe`、`listeners.forEach`、`onPageNumClamped`、`onPageSizeClamped` 全仓检索 | `errorHub` 的即时回调与变更广播已统一经 `notify` 隔离；唯一生产订阅方 `layout/components/ErrorMonitor/index.vue` 正常退订；`request.ts` 两处钳制广播早已逐回调 try/catch；未发现其他模块级监听器循环缺少隔离。 |
| 前端下载名解码 | 前端 `download-filename`、`resolveFilename`、`decodeURIComponent` 全仓检索 | `request.ts` 拦截器解码失败已 try/catch 保留调用方名；`plugins/download.ts::resolveFilename` 既有非法百分号编码兜底测试；`blobRequest.ts` 仅读取失败响应头不做保存名覆盖；无新增解码崩溃面。 |

## 7. 已知边界

- `sanitize_filename` 仍保留 `/` 与分号等可见 ASCII（既有单测锁定 `evil"; rm -rf /` 清洗为 `evil; rm -rf /`），浏览器保存时按自身规则处理路径分隔符；本轮只修清洗与扩展名继承顺序，不改变清洗字符集。
- 前端成功拦截器对非对象 2xx 响应体（字符串/数字/布尔/空体）沿用既有“按缺省成功返回原值”语义，仅消除 `null` / `undefined` 的属性访问崩溃；HTML 200 仍由 content-type 判据单独拒绝。
- 下载 MIME 仅在响应 Blob 本身带 `type` 时保留；若服务端未下发 Content-Type 或适配器未填入 `Blob.type`，重包后的 `type` 仍为空串，不臆造类型。
- `errorHub` 对坏订阅者仅 `console.error` 留痕，不再次调用 `errorHub.report`（避免订阅回调异常递归进入上报链路）；订阅者自身异常不会弹窗。
- 本轮未跑全量测试；后端仅跑 `http_download` 变化面与 `check/clippy`，前端仅跑请求/下载/错误中心变化面及 errorHub 消费方影响面。

## 8. 提交、悬挂提交与 graphify

- 前端代码提交：`80ac7c2173019344f85618fde7bfb98147c5b94d` `fix(frontend,b533): harden response interceptor and preserve download MIME`（7 文件，+118/−17）；前端树 `3d4c8f8564488787dd687f3f78e52b42d6fa7da1`。
- 后端代码提交：`e6f7784ca1143cea7d1c593493a2d98da2249ccb` `fix(backend,b533): sanitize download names before inheriting extension`（1 文件，+81/−5）；后端树 `4c67a5431b9de19cc8ebd3fa69d14819dd8f624e`。
- 根仓文档首次提交：`564b67df456d2579d6dbb5551524ba0840964281` `fix(b533): harden download names, response interceptor and error hub`（本台账 + `CHANGELOG.md` + 前端/后端子模块指针，4 文件 +137/−2，树 `f828c21a5c7e4be1c3a734bf6fcfb9846c22b1d0`）；本条回填实测值与悬挂基线后做第二次根仓文档提交。
- 文档门禁：写文档后首跑 `python scripts\run-gates.py --only doc --log _b533_docgate1.log` **7 把全 PASS**（docgate 86.0s、dupdoc 1.0s、docdeltasynth 7.7s、docdelta 0.5s、metricsdoc 0.5s、docnumsynth 1.4s、docnum 0.2s，共 97s）；11 把手工文档守卫（md_table_guard、doc_heading_guard、doc_entry_glue_scan --gate、doc_dup_guard --gate、md_surface --consistency、doc_delta_guard、doc_baseline_check --gate、n_claim_check、doc_num_guard、n_ref_check --gate、eol_discipline）全部 **EXIT=0**（手工守卫合计约 10.4s，md_table_guard 扫描 543 份、doc_entry_glue_scan 与 md_surface 均为 543 份、doc_delta_guard 采集本轮 2 份未提交 .md 新增 135 行删除 0 行）。回填后复跑 `python scripts\run-gates.py --only doc --log _b533_docgate2.log` **仍 7 把全 PASS**（docgate 4.5s、dupdoc 1.0s、docdeltasynth 10.7s、docdelta 0.7s、metricsdoc 0.7s、docnumsynth 1.8s、docnum 0.3s，共 20s），11 把手工文档守卫全部 **EXIT=0**。
- graphify：根仓首次提交后执行 `graphify update .`，增量重提取 **22/2724** 个扫描文件（AST 缓存 0/163），重建 **45154 nodes / 94541 edges / 1647 communities**（b532 为 45133 / 94490 / 1715）；419 个已保存标签，1647 个社区按 hub 重命名 240 个；warning 为 55 个无受支持扩展名文件跳过、2 个 `.sql` 缺 `tree_sitter_sql`；`graphify-out/graph.json` **50,189,040 bytes**，产物被 `.gitignore` 忽略，不入库。
- 只读悬挂审计：首次审计发现 1 枚新增不可达提交 `bb8011b104aa1f0420190083201ced58ef8b7b4a`（前端 lint-staged 备份，两父为提交前 HEAD `7d8d7468c4f07c398672c372da299fc1cdb85c3a` 与 index `fc71562b894b0d7ac5522be4a4bc3c89ce02b733`，树 `3d4c8f8564488787dd687f3f78e52b42d6fa7da1`）；`git rev-parse bb8011b^{tree}` 与提交后 `80ac7c2173019344f85618fde7bfb98147c5b94d^{tree}` 逐字符相同、`git diff --name-only bb8011b 80ac7c2173019344f85618fde7bfb98147c5b94d` 为空（0 文件）⇒ 备份未携带任何未提交内容。以旧归档 tip `a87e99bdff55be046667acceb3408a59f442e07e` 与该枚为父生成归档包装 `2124e8c5b017bd2d83d680b6b4bc7cc70a5b346a`（tree=HEAD 树），前移前端 `refs/archive/lint-staged-backups` 并逐枚 `merge-base --is-ancestor` 验证旧 tip、本枚与 index `fc71562b` 均可达；基线 `dispositions` 补入该枚证据后运行 `python scripts\dangling_audit.py --update-baseline`（旧归档段 349 枚 → 新 350 枚），终态只读审计：根仓 **11**、前端 **26**、后端 **4**，合计 **41 枚**，无新增不可达提交，审计绿灯（EXIT=0）。

## 9. 文件清单

- 修改：`stepby-axum/src/common/http_download.rs`
- 修改：`stepby-vue/src/utils/request.ts`
- 修改：`stepby-vue/src/utils/errorHub.ts`
- 修改：`stepby-vue/src/plugins/download.ts`
- 修改：`stepby-vue/src/utils/request.htmlResponse.test.ts`
- 修改：`stepby-vue/src/utils/request.download.test.ts`
- 修改：`stepby-vue/src/utils/errorHub.test.ts`
- 修改：`stepby-vue/src/plugins/download.test.ts`
- 新增：`docs/optimization/quality-batch-533-2026-12-16.md`
- 修改：`CHANGELOG.md`
- 修改：`docs/optimization/dangling-audit-baseline.json`（登记 b533 lint-staged 备份 `bb8011b` 处置证据并更新归档基线）