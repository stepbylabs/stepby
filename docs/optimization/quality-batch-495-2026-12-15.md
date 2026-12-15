# 质量批次 b495 — 在飞请求的取消收口：PDF 预览与小文件上传

- 日期：2026-12-15
- 起点：根 `96cefa7` / 前端 `deae829` / 后端 `459c3ac`（三仓 clean）
- 性质：前端请求生命周期与用户体验；后端零改动

## 1. 扫描取证

| 扫描 | 结果 | 判定 |
| --- | --- | --- |
| 生产码 TODO/FIXME/占位 | 无真实待实现 TODO | 通过 |
| `placeholder_flag_scan.py --gate` | 0 处占位能力位 | 通过 |
| `view_reachability_scan.py` | 151/151 视图可达 | 通过 |
| `ts_export_audit.py` | 89/89 导出有消费 | 通过 |
| `pg_placeholder_scan.py` | 0 处方言不安全裸 SQL | 通过 |
| `rust_hygiene_scan.py` | open 183 / qualified 52；`fs_outside_blocking` 多为 `spawn_blocking` 闭包内一次性 IO，N+1 集中在批量删除审计 after 快照 | 非本轮最高价值，沿用 b494 定性 |

真实缺口集中在 b494 留下的两条边界：

1. **PDF 预览在页面销毁时只回收已生成的 objectURL，不处理在途请求**。
   `handlePdfPreview` 以 `createLatestGuard` 保证“只有最后一次响应能写屏”，但页面卸载时
   `previewGuard` 从未 `invalidate()`：响应回来时票据仍是最新、`pdfPreview.open` 仍为 true，
   会在已经卸载的组件里执行 `URL.createObjectURL(res)`。`@closed` 已过去、
   `onBeforeUnmount(revokePdfUrl)` 也已跑过，这枚句柄没有任何人再 revoke。
2. **≤8MB 的单请求上传没有取消入口**。b494 只给分片链接了 `AbortSignal`；
   文件页的小文件分支仍走 `uploadFile(formData)`，Element Plus 的 `http-request`
   在 SPA 路由切换时不会自动中止，用户切走后请求继续落盘成孤儿文件。
3. 两条取消一旦接线，会立刻撞上请求层的第三个缺口：
   `utils/request.ts` 的错误拦截器不认识 `CanceledError` / `ERR_CANCELED`。
   `classifyTransportFailure` 返回 `undefined`，取消落到最后的
   `errorHub.report('error', 'api', 'canceled')`——用户已经离开，却在下一页看到一条假失败。
   分片链因为走裸 axios 绕开了拦截器，所以 b494 的取消一直静默，掩盖了这个缺口。

## 2. 方案比较

| 方案 | 做法 | 结论 |
| --- | --- | --- |
| A. 只在 PDF 预览里加 `AbortController` | 局部修 | 不采用：小文件上传同族缺口仍在；且取消会弹“canceled”，只修一半 |
| B. 请求层识别取消 + 两条链路各自 abort | 请求层一个判据，消费点按生命周期 abort | **采用**：取消静默是全局契约，消费点各自负责“何时取消” |
| C. 取消时把错误吞成 resolve | 让 UI 看不到失败 | 不采用：调用方失去“已取消”的事实；预览/上传的 finally 与状态机无法区分取消和成功 |
| D. 页面卸载时只 `window.stop()` | 浏览器级停止 | 不采用：会波及同页其它请求，且 SPA 内无法精确到单个请求 |

## 3. 落地

### F1 请求层：取消不是失败（`utils/request.ts` + `utils/requestAbort.ts`）

- 新增 `utils/requestAbort.ts::isRequestAborted`，统一识别三种形态：
  `AbortError`、`CanceledError`、`code === 'ERR_CANCELED'`。
- `utils/uploadAbort.ts` 的 `isUploadAborted` 改为同一实现的再导出，上传域与请求域不再各写一份判据。
- `utils/request.ts` 的请求错误与响应错误拦截器都在最前面判取消：
  仍然 `doneProgress()`，然后原样 `reject`；不解析错误体、不弹 `errorHub`、不触发重试。
  优先级必须早于 401/403/404/429/500 与网络错误兜底——取消没有 `response`，
  落到任何一条都会被误判为失败。

### F2 PDF 预览：销毁时作废票据 + abort 在途下载

- `handlePdfPreview` 为每次预览创建 `AbortController`，`downloadFileBlob(fileName, signal)`。
- 换文件时先 abort 上一枚：旧票已经作废，继续下载整份 PDF 只是白占带宽。
- `catch` 增加取消判据：`isRequestAborted(err) || controller.signal.aborted` 时直接返回，
  不把 `pdfPreview.open` 改成 false（页面可能已经卸载），也不补错误提示。
- `finally` 只在 `previewController === controller` 时清空，避免旧请求把新请求的控制器抹掉。
- `onBeforeUnmount` 的顺序固定为：`previewGuard.invalidate()` → `abort()` → `revokePdfUrl()`。
  先作废票，保证任何后到的响应都失去写权；再 abort 停止网络；最后回收在屏句柄。
- 失活（`deactivated`）仍**不**回收：keep-alive 页面回来时框和 URL 还要能用（b154 口径不变）。

### F3 单请求上传：接入同一个上传取消域

- `api/system/file.ts::uploadFile(data, signal?)` 把信号透传给 `request`。
- `composables/useChunkUploadAbort.ts` 更名为 `useUploadAbort.ts`（接口不变：
  `begin/finish/abortAll`），因为它现在同时服务分片与单请求两条上传链。
  `FileUpload` 与文件页的导入同步更新。
- 文件页的 controller 在分支前创建：≤8MB 与 >8MB 都登记到同一个 Set，
  页面销毁/失活时统一 abort；`finally` 统一归还，不再只对分片分支生效。
- 响应回来后、写屏前再判一次 `signal.aborted`：取消恰好落在响应回来之后时，
  不再把“上传成功”弹到下一页，也不触发 `getList()`。
- 分片分支的“取消不补红条”判据保留；单请求分支的取消由请求层静默，
  真实失败仍由全局拦截器提示。

### F4 参数与测试夹具同步

- `api/system/file.ts` 的 `downloadFileBlob(fileName, signal?)` 同样透传信号。
- `api/system/file.test.ts` 的 `handleUpload` 形状锁从 `uploadFile(formData)` 更新为
  `uploadFile(formData, uploadController.signal)`，并新增两个 API 的 `AbortSignal` 形状断言。
- `views/system/file/index.guard.test.ts` 的分片接线锁更新为 `uploadController`，
  同时钉住单请求链也拿到同一个 signal。
- `pdfPreviewLifecycle.test.ts` 的既有调用断言补 `expect.any(AbortSignal)`。

## 4. 验证

| 命令 | 结果 |
| --- | --- |
| 变化面：`requestAbort` / `request` / `api/system/file` / `file index.guard` / `pdfPreviewLifecycle` / `chunkAbort` | **6 files / 45 tests passed** |
| `npm run lint` | 0 errors / 0 warnings（`--max-warnings=0`） |
| `npm run typecheck` | PASS（`vue-tsc --noEmit` 无输出） |
| `npm run build:prod` | PASS（`✓ built in 25.77s`） |
| `npm run check:budget` | PASS（首屏 JS 435.3/480KB，全部 JS 1902.2/1950KB，单 chunk 257.9/300KB，首屏 CSS 36.6/40KB） |
| 后端 | 零改动（`459c3ac` 不变） |

新增/更新的判据：

- `utils/requestAbort.test.ts` 5 条：三种取消形态、普通错误不误判、上传域别名同源。
- `utils/request.test.ts` 增加 1 条：`CanceledError` 原样 reject，`errorHub.report/record` 均不调用。
- `views/system/file/pdfPreviewLifecycle.test.ts` 增加 2 条：
  - ①c 连点两个文件，前一个在飞请求被 abort、当前请求不被误伤；
  - ⑤ 在途时页面销毁，请求被 abort，响应到达也不再造 objectURL。
- 同一文件增加 1 条 ⑥：≤8MB 单请求上传在页面销毁时 abort，abort 后返回成功也不再弹 toast。
- `api/system/file.test.ts` 增加 4 条形状断言（两个 API 的 `signal` 参数与透传）。

## 5. 同类横向检索

| 维度 | 检索键 | 命中与判定 |
| --- | --- | --- |
| 直接 objectURL | `URL.createObjectURL` | 生产码仅文件页 PDF 预览一处（`blobDownload.guard` 的登记豁免）；已覆盖卸载与换文件两条路径 |
| 长任务下载 | `downloadFileBlob` | 仅 PDF 预览一个消费点；已透传信号 |
| 上传取消域 | `useUploadAbort` / `begin()` | `FileUpload`（分片）与文件页（分片+单请求）两处；均走同一 composable |
| 上传 API | `uploadFile(` | 文件页与 `MarkdownEditor`；后者只读第一个参数，新增可选信号不改变其行为 |
| 取消判据 | `isUploadAborted` / `isRequestAborted` | 上传域与请求域已收敛到 `requestAbort.ts` 单一实现 |
| 请求取消 | `CanceledError` / `ERR_CANCELED` | 请求/响应两个拦截器都在最前面收口；不再落入失败兜底 |
| 其它上传通道 | `uploadViaRequest` | `FileUpload` / `ImageUpload` / `Editor` / `ExcelImportDialog` 共用；本轮未改其签名（能力位仍无消费），登记为后续项，避免“加了参数但没人传”的假接线 |

## 6. 已知边界

- PDF 预览关闭对话框仍**不**中止请求（b154 的既定语义：关框不等于取消，`finally` 还要负责
  关骨架屏）。请求结果到达时若框已关闭，代码仍走“不造 objectURL”的分支，不产生泄漏。
- 页面卸载时 `AbortController` 只能中止浏览器侧请求；服务端若已经收完整包并落盘，
  无法撤销已生成的文件。这与 b494 的“complete 之后无法撤销”同一口径。
- `uploadViaRequest` 驱动的四个组件仍是“无生命周期信号”的通道；它们中的活跃消费点
  `Editor` 位于通知公告弹窗内，关弹窗若不销毁组件，上传仍会继续。该链路的取消需要
  组件级 controller + 弹窗关闭钩子，涉及四个消费点，留待后续批次统一处理。
- `MarkdownEditor` 目前不在生产视图挂载面上；其 `uploadFile` 调用未传信号，新增参数向后兼容。

## 7. 悬挂提交与 graphify

- 提交前 `python scripts\dangling_audit.py`：**合计 40 枚；基线=有；无新增不可达提交**。
  归档引用 `refs/archive/lint-staged-backups` 覆盖 **312 枚**，逐枚 `rev-list` 核对通过。
- 本批 lint-staged 备份 `3ed1d37`（WIP on main: `deae829`）已按既有流程归档：
  `3ed1d37^{tree}` 与 `784fd8a^{tree}` 均为 `28411cbb…`，`git diff --name-only` 为 0 文件；
  以旧归档 tip `b569d02` 与本枚为父生成包装 `fcbe2bf`，`refs/archive/lint-staged-backups` 前移，
  逐枚证据写入 `docs/optimization/dangling-audit-baseline.json` 的 `archived` 与 `dispositions`。
- `graphify update .`：**44129 nodes / 92507 edges / 1662 communities**；产物在
  `graphify-out/`（被 `.gitignore` 忽略，不入库）。warning 仍是 2 个 `.sql` 缺解析器、
  1 个测试文件无符号（`requestAbort.test.ts`）、55 个非符号文件跳过；不影响 TS/Vue 图。
- `scan_out.txt` 为扫描器临时输出，提交前删除，不入库。

## 8. 文件清单

- 新增：`stepby-vue/src/utils/requestAbort.ts`
- 新增：`stepby-vue/src/utils/requestAbort.test.ts`
- 重命名：`stepby-vue/src/composables/useChunkUploadAbort.ts` → `useUploadAbort.ts`
- 修改：`stepby-vue/src/utils/request.ts`（两个拦截器识别取消）
- 修改：`stepby-vue/src/utils/uploadAbort.ts`（判据收敛到 requestAbort）
- 修改：`stepby-vue/src/components/FileUpload/index.vue`（composable 更名）
- 修改：`stepby-vue/src/views/system/file/index.vue`（小文件 signal、PDF abort、卸载顺序）
- 修改：`stepby-vue/src/api/system/file.ts`（uploadFile / downloadFileBlob 可选 signal）
- 修改：`stepby-vue/src/api/system/file.test.ts`（接线形状锁）
- 修改：`stepby-vue/src/views/system/file/index.guard.test.ts`（两条上传链接线）
- 修改：`stepby-vue/src/views/system/file/pdfPreviewLifecycle.test.ts`（①c / ⑤ / ⑥）
- 修改：`stepby-vue/src/utils/request.test.ts`（取消静默）
- 修改：`CHANGELOG.md`

## 9. 后端

- 零改动；后端仍为 `459c3ac`。上传/下载端点契约不变，取消只发生在客户端。