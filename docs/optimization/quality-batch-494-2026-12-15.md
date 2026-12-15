# 质量批次 b494 — 分片上传的取消语义真正接线

- 日期：2026-12-15
- 起点：根 `2fffff2` / 后端 `459c3ac` / 前端 `affee83`（三仓 clean）
- 性质：前端上传可靠性与用户体验；后端零改动

## 1. 扫描取证

本轮先复核了既有扫描器的输出，再对“能力已实现但生产零消费”做定向检索：

| 扫描 | 结果 | 判定 |
| --- | --- | --- |
| 生产码 TODO/FIXME/占位 | 无真实待实现 TODO | 通过 |
| `placeholder_flag_scan.py --gate` | 0 处占位能力位 | 通过 |
| `view_reachability_scan.py` | 151/151 视图可达，0 孤儿、0 断链 | 通过 |
| `ts_export_audit.py` | 89/89 导出有消费 | 通过 |
| `pg_placeholder_scan.py` | 0 处方言不安全裸 SQL | 通过 |
| `rust_hygiene_scan.py` | unwrap/expect 75、fs 46、silent_ok 15、N+1 5 | 抽查后多数 `fs_outside_blocking` 是 `spawn_blocking` 闭包内/一次性打开，静态误报；N+1 属批量删除审计的 after 快照，性能优化但非本轮最高价值，暂不立案 |

**真实缺口**：`api/upload.ts::uploadFileChunked` 从 b310 起接受 `AbortSignal`，
但全仓生产调用方没有一处传 `signal`，也没有任何 `.abort()`。两个消费点：

1. `components/FileUpload/index.vue` 约 224 行只传 `onProgress`，`onBeforeUnmount`
   只销毁 sortable，不中断在飞分片。关弹窗/切路由后上传继续跑，可能完整落盘成孤儿文件。
2. `views/system/file/index.vue` 约 346 行只传 `onProgress`，页面只有
   `onBeforeUnmount(revokePdfUrl)`，同样不中断上传。

此外，编排器的取消路径原先在 `catch` 中 `await abortChunk(sessionId)` 后才 rethrow。
取消请求走的是清理端点，若网络挂死，用户切页后全屏 loading 会一直停留到
`CONTROL_REQUEST_TIMEOUT`，与“用户已经离开”的意图相反。

这是个典型的“声明了参数但没人消费”问题：测试能证明 `uploadFileChunked` 支持取消，
却不能证明产品里任何一条路径真的会取消。

## 2. 方案比较

| 方案 | 做法 | 结论 |
| --- | --- | --- |
| A. 只在两个组件各写一个 `AbortController` | 局部接线 | 可行但重复；漏一处就回到“看起来支持取消、实际没接线” |
| B. 在路由守卫统一 abort | 全局拦截 | **不采用**：上传组件可能在弹窗内，路由不变时关弹窗不会触发；无法覆盖组件级销毁 |
| C. 共享 composable 管 Set + 生命周期 | `begin/finish/abortAll` | **采用**：两个消费点同一份实现，销毁/失活两条钩子一次接对 |
| D. 取消时继续等待 `abortChunk` | 保证清理完成 | **不采用**：清理是 best-effort，服务端有 `chunk_cleanup` 定时任务兜底；等待会把 UI 拖死 |

## 3. 落地

### F1 新增 `composables/useChunkUploadAbort.ts`

- `begin()` 创建并登记 controller；调用方拿 `signal` 传给编排器。
- `finish(controller)` 在上传结束（成功/失败/取消）后归还，重复调用安全。
- `abortAll()` 逐个 `abort()` 并清空 Set。
- 组合式生命周期：`onBeforeUnmount(abortAll)` + `onDeactivated(abortAll)`。
  后者覆盖 keep-alive 缓存页切走——没有 unmount，但同样应停止在飞上传。

### F2 `components/FileUpload/index.vue`

- 分片上传开始时 `chunkUploads.begin()`，把 `signal` 传给 `uploadFileChunked`。
- `finally` 归还 controller。
- 取消不再弹 `fileUpload.uploadFailed`：判据是 `isUploadAborted(err)` **或**
  `controller.signal.aborted`。后者处理“普通错误先发生、catch 后到”的竞态——
  用户已经关掉弹窗，不能把红条弹到别的页面。
- 取消仍执行 `endUploadMask()` 与 `uploadedSuccessfully()`，遮罩关闭、混合上传的
  收敛判据不被破坏。

### F3 `views/system/file/index.vue`

- 同一 composable；分片分支创建 controller 并传 `signal`。
- `finally` 归还 controller，并保留原有 `endChunkedMask()` 并发计数。
- 取消判据同上；普通错误仍提示，网络失败仍由全局拦截器承担。

### F4 `api/upload.ts` 取消立即返回 + 最后一跳复查

- 取消路径改为 `void abortChunk(sessionId).catch(() => {})` 后立即 `throw err`；
  非取消失败仍 `await abortChunk`，保留“最终失败先清理再返回”的既有语义。
- 清理请求仍在后台发起，服务端 `chunk_cleanup` 定时任务兜底；不再让 UI 等控制请求超时。
- `completeChunk` 返回后再 `assertActive()`：取消可能恰好落在合并响应回来后、调用方写屏前；
  此时仍抛 `AbortError`，不把“已取消”的上传报成成功。

### F5 测试夹具告警

- `views/system/file/pdfPreviewLifecycle.test.ts` 补 `el-alert` stub，消除 5 条用例重复的
  `Failed to resolve component: el-alert` 告警（预先存在，非 b494 引入）。

## 4. 验证

| 命令 | 结果 |
| --- | --- |
| 变化面：`upload` / `chunkAbort` / `chunkedProgress` / `disabledState` / `fileSizeGate` / `multiFileMask` / `file index.guard` / `pdfPreviewLifecycle` | **8 files / 47 tests passed** |
| `npm run lint` | 0 errors / 0 warnings（`--max-warnings=0`） |
| `npm run typecheck` | PASS（`vue-tsc --noEmit` 无输出） |
| `npm run build:prod` | PASS（`✓ built in 27.83s`） |
| `npm run check:budget` | PASS（首屏 JS 435.2/480KB，全部 JS 1902.2/1950KB，单 chunk 257.9/300KB） |
| 后端 | 零改动（`459c3ac` 不变） |

## 5. 同类横向检索

| 维度 | 检索键 | 命中与判定 |
| --- | --- | --- |
| 分片上传消费点 | `uploadFileChunked(` | 生产端仅 `FileUpload` 与 `system/file` 两处；本轮均已接 `signal`，其余为测试 |
| 取消能力声明 | `signal?: AbortSignal` | `api/upload.ts` 的 init/part/session/complete 为编排器内部链路，已由顶层 `signal` 透传；无第三个生产入口 |
| 全局 abort 使用 | `AbortController` / `.abort()` | 生产码只有新 composable；测试中的 controller 是行为断言夹具 |
| 组件销毁钩子 | `onBeforeUnmount` / `onDeactivated` | `FileUpload` 另有 sortable 销毁；`system/file` 另有 PDF objectURL 回收；两者与新钩子互不替代 |
| 取消错误判据 | `isUploadAborted` | 编排器与两个消费点统一复用 `utils/uploadAbort`，未新增第二份实现 |
| 清理端点 | `abortChunk` | 仅 `uploadFileChunked` 的最终失败/取消路径调用；取消改为非阻塞，失败路径仍等待 |

## 6. 已知边界

- 取消后的服务端清理是 best-effort：如果后台 `abortChunk` 也失败，暂存分片会留到
  `chunk_cleanup` 定时任务清理；这是“先保证用户界面立即返回”的取舍。
- 取消恰好落在 `completeChunk` 响应回来之后时，服务端可能已经生成最终文件；前端会再判
  一次信号、不向用户报成功，但 `abortChunk` 无法撤销已合并的最终对象。要彻底回收这类
  极小窗口的孤儿，需要后端增加“完成后再删除/标记”的清理策略，不在本轮范围。
- `onDeactivated` 只覆盖 keep-alive 子树；如果未来把上传组件放进未使用 keep-alive 的
  弹窗，仍由 `onBeforeUnmount` 覆盖关弹窗路径。
- 单请求小文件上传（≤8MB）走 Element Plus 内置通道，不在此次分片取消范围；它没有
  长任务遮罩，失败由全局拦截器提示。
- 组件卸载后异步回调仍会执行 `uploadedSuccessfully()`（收敛计数与 emit）；这是保留
  既有状态机的选择，不新增跨页副作用。

## 7. 悬挂提交与 graphify

- 提交前 `python scripts\dangling_audit.py`：**合计 40 枚；基线=有；无新增不可达提交**。
- lint-staged 备份 `df5e688`（WIP on main: `affee83`）覆盖本轮 8 个前端文件：
  `df5e688^{tree}` = `deae829^{tree}` = `b64f4b1…`，`git diff --name-only` 为 0 文件
  ⇒ 无独有内容。以旧归档 tip `0f4a304` 与本枚为父生成归档包装 `b569d02`，
  `refs/archive/lint-staged-backups` 前移；baseline `archived` 段由 310 增至 311，
  `dispositions` 增加本枚逐条证据；最终审计覆盖 311 枚（逐枚 `rev-list` 核对）。
- `graphify update .`：**43981 nodes / 92523 edges / 1685 communities**；产物在
  `graphify-out/`，被 `.gitignore` 忽略，不入库。warning 仍是 2 个 `.sql` 缺解析器、
  55 个非符号文件跳过、55 个变更文件无 AST 缓存；不影响 TS/Vue 图。
- `scan_out.txt` 为扫描器临时输出，已在提交前删除，不入库。

## 8. 文件清单

- 新增：`stepby-vue/src/composables/useChunkUploadAbort.ts`
- 新增：`stepby-vue/src/components/FileUpload/chunkAbort.test.ts`
- 修改：`stepby-vue/src/api/upload.ts`（取消不等待清理）
- 修改：`stepby-vue/src/api/upload.test.ts`（取消即时性用例）
- 修改：`stepby-vue/src/components/FileUpload/index.vue`（signal + 取消不报错）
- 修改：`stepby-vue/src/views/system/file/index.vue`（signal + 取消不报错）
- 修改：`stepby-vue/src/views/system/file/index.guard.test.ts`（接线守卫）
- 修改：`stepby-vue/src/views/system/file/pdfPreviewLifecycle.test.ts`（`el-alert` stub）
- 修改：`CHANGELOG.md`

## 9. 后端

- 零改动；后端仍为 `459c3ac`。分片清理端点与 `chunk_cleanup` 定时任务沿用既有实现。