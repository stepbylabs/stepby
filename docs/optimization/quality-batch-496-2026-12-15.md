# 质量批次 b496 — 单请求上传的完整生命周期取消域

- 日期：2026-12-15
- 起点：根 `e9851bf` / 前端 `784fd8a` / 后端 `459c3ac`（三仓 clean）
- 性质：前端上传链路生命周期与用户体验；后端零改动

## 1. 扫描取证

| 扫描 | 结果 | 判定 |
| --- | --- | --- |
| 生产码占位能力位 | `placeholder_flag_scan.py --gate`：0 处 | 通过 |
| 视图可达性 | 151/151 可达，孤儿 0，断链 0 | 通过 |
| ts-rs 导出消费 | 89/89 声明有实出、库内无孤儿 | 通过 |
| `uploadViaRequest` 生产消费点 | `FileUpload` / `ImageUpload` / `Editor` / `ExcelImportDialog` 四个，b495 时全部没有 signal | 本轮缺口 |
| `uploadFile(` 生产消费点 | 文件页、`MarkdownEditor`；前者 b495 已接，后者未接 | 本轮缺口 |
| 直接上传 API | `uploadAvatar` 仍走 `request` 直传，无取消入口 | 本轮缺口 |

b495 只把文件页的 ≤8MB 单请求与 PDF 预览接上 `AbortSignal`，留下了三类同族边界：

1. **`uploadViaRequest` 的四个消费点都没有生命周期信号**。Element Plus 的
   `http-request` 没有销毁钩子；弹窗关闭、路由切换后，`FileUpload` / `ImageUpload` /
   `Editor` / `ExcelImportDialog` 的请求仍会跑完。Excel 导入尤其严重：请求可能在用户
   关框后继续写库，界面却已经离开。
2. **`uploadAvatar` 是第五条生产上传链**。头像裁剪弹窗关闭后，`request` 直传仍在飞；
   成功回调还会在已经关闭的弹窗上改 `open` / 刷新用户信息。
3. **`MarkdownEditor` 批量插图逐张串行上传**，组件卸载后循环仍会继续发下一张。
4. **`useUploadAbort` 只处理“已经登记”的 controller**。图片 magic bytes、Excel 选文件
   等异步校验可能在组件卸载/keep-alive 失活之后才走到 `begin()`；此时 `abortAll()` 已经
   跑过，新 controller 若照常入 Set 就再也没有人 abort，形成新的孤儿请求。
5. **取消一旦接线，`uploadViaRequest` 会把取消折成 `failed` outcome**。b495 的请求层已经
   静默取消，但组件层仍会把它当业务失败补红条；必须让原始取消异常透出。

## 2. 方案比较

| 方案 | 做法 | 结论 |
| --- | --- | --- |
| A. 只给四个 `uploadViaRequest` 消费点补 signal | 逐组件加 controller | 不采用：漏掉 `uploadAvatar` 与 `MarkdownEditor`；`begin()` 的卸载后竞态仍在 |
| B. 扩展统一取消域 + 五条上传链全部接线 + 取消原样透出 | `useUploadAbort` 管理生命周期，`uploadViaRequest` 只做传输；调用方按 `isRequestAborted` 抑制提示 | **采用**：取消判据单一，新增上传链复用同一入口 |
| C. 取消时吞成 resolve / 空响应 | UI 看不到失败 | 不采用：调用方无法区分“取消”和“成功”，EP 的 `onSuccess` 会收到假响应 |
| D. 用 `window.stop()` 或路由守卫统一中断 | 浏览器级停止 | 不采用：会波及同页其它请求，无法精确到单次上传 |

## 3. 落地

### F1 传输层：signal 透传，取消不折成失败（`utils/uploadRequest.ts`）

- `UploadOnceInit` 新增 `signal?: AbortSignal`，`request` 调用透传。
- `catch` 最前面用 `isRequestAborted(err)` 判断：取消时**原样抛出**
  `AbortError` / `CanceledError`，不构造 `{ failed: true }` outcome。
- 普通业务失败仍返回 `{ failed: true, sessionExpired, error }`；401 仍由请求层会话框处理，
  其它失败仍由 `errorHub` 统一提示，消费方不重复补 toast。
- 这样 `el-upload` 的 `onError` 只负责状态收尾，组件可以用同一个判据抑制“取消红条”。

### F2 生命周期：卸载/失活后的迟到请求也必须被收口（`composables/useUploadAbort.ts`）

- 新增 `disposed` / `inactive` 两态：
  - `onBeforeUnmount` 置 `disposed = true` 后 `abortAll()`；
  - `onDeactivated` 置 `inactive = true` 后 `abortAll()`；
  - `onActivated` 恢复 `inactive = false`。
- `begin()` 在 `disposed || inactive` 时返回**已经 abort 的 controller**，不再登记到 Set。
  这覆盖“异步校验在卸载后才走到 `http-request`”的竞态：请求一发出就取消，不会成为
  无人回收的新孤儿。
- 重新激活（keep-alive 返回）后 `begin()` 恢复可用，不能一失活就永久拒收。

### F3 `FileUpload`：分片与单请求共用同一个取消域

- `chunkUploads` 更名 `uploads`，分片与 ≤8MB 单请求都从同一个 composable `begin()`。
- `handleHttpRequest` 创建 controller，传给 `uploadViaRequest`，`finally` 归还。
- 分片 catch 继续用 `isUploadAborted(err) || controller.signal.aborted` 抑制取消提示；
  单请求取消由 F1 原样抛出，`handleUploadError` 仍执行计数/列表收尾，但不再写伪错误日志。
- 真实失败仍提示 `fileUpload.uploadFailed`，不因取消分支误伤。

### F4 `ImageUpload`：同一套 signal + 收尾

- 新增 `uploads = useUploadAbort()`；`handleHttpRequest` 同上透传 signal。
- `handleUploadError` 对取消跳过 DEV 错误日志，但 `endUploadMask()` /
  `uploadedSuccessfully()` 照常执行，避免上传计数与列表长度失配。
- 新增的 `isRequestAborted` import 只服务日志抑制，不改变真实失败的提示路径。

### F5 `Editor`：工具栏选择与粘贴两条通道都接线

- 工具栏 `handleHttpRequest`：controller + signal + `finally` 归还。
- 粘贴 `insertImage`：`uploadImage(file, signal)` 透传；响应回来先判
  `controller.signal.aborted`，已卸载就不再写 Quill；取消不弹“图片插入失败”。
- `handleUploadError` 对取消直接 return，不产生 DEV 伪错误日志。
- 公告弹窗使用 `destroy-on-close`，关闭动画结束卸载组件时由 `onBeforeUnmount` 统一
  abort；不额外暴露没有消费方的 `abortPendingUploads` 公共 API，避免“看似可调用、
  实际无人调用”的假能力位（b496 实现时曾加过，复核后删除）。

### F6 `ExcelImportDialog`：关闭即放弃在途导入

- 新增 `uploads = useUploadAbort()`；`handleHttpRequest` 传 signal。
- `handleClose()` 与 `open()` 都 `abortAll()`：关闭对话框立即中止传输；重新打开前清掉
  上一次脏守卫取消留下的在途请求。
- `finally` 同时清 `isUploading` 与归还 controller，取消后不会把提交按钮永远留在 loading。
- 已到达服务端的请求无法回滚，但浏览器侧必须停止继续上传/等待；这与 b494 的
  “complete 之后无法撤销”同一口径。

### F7 `userAvatar`：头像直传也纳入取消域

- `api/system/user.ts::uploadAvatar(file, signal?)` 透传 signal。
- `userAvatar.vue` 新增 `uploads`；`uploadImg` 创建 controller，响应后先判
  `controller.signal.aborted`，已取消就不再关框、不再 `getInfo`。
- `closeDialog()` 调 `uploads.abortAll()`；`catch` 对取消不补提示，真实失败仍由请求层提示；
  `finally` 归还 controller 并清 `submitLoading`。

### F8 `MarkdownEditor`：批量插图逐张可中止

- 新增 `uploads`；批量循环把同一个 controller 的 signal 传给每张
  `uploadFile(formData, signal)`。
- 捕获到取消后 `break`，不再继续发剩余文件；循环结束若已 abort 直接 return，
  不回调 `callback(urls)`、不弹成功/失败提示。
- 普通失败仍累计 `failCount` 并在结束后统一 `errorHub.report`，成功仍 `ElMessage.success`。
- `index.a11y.test.ts` 补 `Range.prototype.getClientRects` 空实现，消除 CodeMirror 在 jsdom
  的 `getClientRects is not a function` stderr 噪声；断言仍只覆盖 aria/role，不放宽。

## 4. 验证

| 命令 | 结果 |
| --- | --- |
| 变化面 + 扩展受影响面：`FileUpload` / `ImageUpload` / `Editor` / `ExcelImportDialog` / `MarkdownEditor` / `profile` / 上传 API / `uploadRequest` / `requestAbort` / `useUploadAbort` | **19 files / 68 tests passed** |
| `npm run typecheck` | PASS（`vue-tsc --noEmit` 无输出） |
| `npm run lint` | 0 errors / 0 warnings（`--max-warnings=0`） |
| `npm run build:prod` | PASS（`✓ built in 22.10s`） |
| `npm run check:budget` | PASS（首屏 JS 435.3/480KB，全部 JS 1902.7/1950KB，单 chunk 257.9/300KB，首屏 CSS 36.6/40KB） |
| 占位/视图/导出扫描 | 0 占位；151/151 视图可达；89/89 导出有消费 |
| 文档门禁（doc/heading/mdtable/nclaim/eol/prettier） | **17 PASS / 0 FAIL / 0 UNRUN** |
| 后端 | 零改动（`459c3ac` 不变） |

新增/更新的判据：

- `utils/uploadRequest.test.ts` 9 条：新增「signal 透传 + 取消原样抛出，不折成业务失败」。
- `composables/useUploadAbort.test.ts` 2 条：卸载后 `begin()` 立即 abort；keep-alive 失活期间
  `begin()` abort，重新激活恢复。
- `components/FileUpload/singleAbort.test.ts` 3 条：卸载 abort 且不弹红条、真实失败仍提示、
  卸载后才启动的请求 signal 已 abort。
- `components/ImageUpload/singleAbort.test.ts` 2 条：同族图片链的 abort 与真实失败提示。
- `components/Editor/uploadGuard.guard.test.ts` 增至 4 条：工具栏与粘贴两条链的 signal /
  abort 判据 / finally 归还接线锁。
- `components/ExcelImportDialog/importResult.test.ts` 增至 8 条：关闭对话框 abort 在途导入。
- `components/MarkdownEditor/uploadAbort.guard.test.ts` 1 条：批量上传 signal 接线锁。
- `components/MarkdownEditor/index.a11y.test.ts` 3 条：补 Range stub 后仍全绿。
- `api/system/user.uploadAvatar.test.ts` 1 条：头像 API signal 透传。
- `views/system/user/profile/userAvatar.uploadAbort.test.ts` 1 条：头像弹窗关闭 abort 接线锁。

## 5. 同类横向检索

| 维度 | 检索键 | 命中与判定 |
| --- | --- | --- |
| 单请求上传编排 | `uploadViaRequest(` | 生产消费点 4 个：`FileUpload` / `ImageUpload` / `Editor` / `ExcelImportDialog`，全部已传 signal |
| 类型化上传 API | `uploadFile(` | 文件页（b495 已接）、`MarkdownEditor`（本轮接）；其余为测试夹具 |
| 头像直传 | `uploadAvatar(` | `userAvatar.vue` 唯一生产消费点，已接 signal + 关闭 abort |
| FormData 直传 | `new FormData()` | 生产上传统一走 `uploadFile` / `uploadViaRequest` / `uploadAvatar`；`Editor.uploadImage` 透传 signal |
| 取消判据 | `isRequestAborted` / `isUploadAborted` | 请求域与上传域同一实现；组件只用于抑制取消提示/日志，不改变收尾 |
| 生命周期取消域 | `useUploadAbort()` | `FileUpload` / `ImageUpload` / `Editor` / `ExcelImportDialog` / `MarkdownEditor` / `userAvatar` / 文件页 |
| 卸载后迟到请求 | `begin()` | disposed/inactive 两态已覆盖；新增上传链无需各自再写卸载标志 |

## 6. 已知边界

- `AbortController` 只能中止浏览器侧传输；服务端若已经收完整包并落盘/写库，无法撤销。
  Excel 导入的部分成功结果仍以服务端事务为准。
- `FileUpload` / `ImageUpload` 当前未在 `views` 模板中直接检索到使用点，但它们是全局注册的
  公开组件，仍按生产组件处理；其取消域由组件自身生命周期负责。
- `MarkdownEditor` 当前不在生产视图挂载面上，已补接线与守卫，避免将来挂载时回退。
- `Editor` 的公告弹窗使用 `destroy-on-close`，关闭动画结束才卸载；动画期间请求仍可能完成。
  这是 Element Plus 的关闭时序，不属于“组件已消失仍写 UI”的泄漏；真正的卸载路径已 abort。
- `useUploadAbort` 的 `disposed` 是永久态，符合组件实例不可复用的语义；keep-alive 只使用
  `inactive`，重新激活会恢复。

## 7. 悬挂提交与 graphify

- 提交前 `python scripts\dangling_audit.py`：**合计 40 枚；基线=有；无新增不可达提交**。
  归档引用 `refs/archive/lint-staged-backups` 覆盖 **312 枚**，逐枚 `rev-list` 核对通过。
- 本批 lint-staged 备份 `be4af83`（WIP on main: `784fd8a`）已按既有流程归档：
  `be4af83^{tree}` 与 `f0e579c^{tree}` 均为 `81a53ff9…`，`git diff --name-only` 为 0 文件；
  以旧归档 tip `fcbe2bf` 与本枚为父生成包装 `d8484a4`，`refs/archive/lint-staged-backups`
  前移，逐枚证据写入 `docs/optimization/dangling-audit-baseline.json` 的 `archived` 与
  `dispositions`（登记数 312 → **313**）。同时修正基线里遗留的过期 `tip` 元数据
  （原停在 `2666baf`，实际引用 tip 为 `fcbe2bf`；现登记 `d8484a4`）。
- `graphify update .`：**44158 nodes / 92565 edges / 1639 communities**；产物在
  `graphify-out/`（被 `.gitignore` 忽略，不入库）。warning 仍是 2 个 `.sql` 缺解析器、
  55 个非符号文件跳过；不影响 TS/Vue 图。

## 8. 文件清单

- 修改：`stepby-vue/src/utils/uploadRequest.ts`（signal 透传 + 取消原样抛出）
- 修改：`stepby-vue/src/utils/uploadRequest.test.ts`（新增取消用例）
- 修改：`stepby-vue/src/composables/useUploadAbort.ts`（disposed/inactive + onActivated）
- 新增：`stepby-vue/src/composables/useUploadAbort.test.ts`
- 修改：`stepby-vue/src/components/FileUpload/index.vue`（单请求取消）
- 新增：`stepby-vue/src/components/FileUpload/singleAbort.test.ts`
- 修改：`stepby-vue/src/components/ImageUpload/index.vue`（单请求取消）
- 新增：`stepby-vue/src/components/ImageUpload/singleAbort.test.ts`
- 修改：`stepby-vue/src/components/Editor/index.vue`（两条上传链取消）
- 修改：`stepby-vue/src/components/Editor/uploadGuard.guard.test.ts`
- 修改：`stepby-vue/src/components/ExcelImportDialog/index.vue`（关闭 abort）
- 修改：`stepby-vue/src/components/ExcelImportDialog/importResult.test.ts`
- 修改：`stepby-vue/src/components/MarkdownEditor/index.vue`（批量取消）
- 新增：`stepby-vue/src/components/MarkdownEditor/uploadAbort.guard.test.ts`
- 修改：`stepby-vue/src/components/MarkdownEditor/index.a11y.test.ts`（Range stub）
- 修改：`stepby-vue/src/api/system/user.ts`（`uploadAvatar(file, signal?)`）
- 新增：`stepby-vue/src/api/system/user.uploadAvatar.test.ts`
- 修改：`stepby-vue/src/views/system/user/profile/userAvatar.vue`（头像取消）
- 新增：`stepby-vue/src/views/system/user/profile/userAvatar.uploadAbort.test.ts`
- 修改：`CHANGELOG.md`
- 新增：`docs/optimization/quality-batch-496-2026-12-15.md`

## 9. 后端

- 零改动；后端仍为 `459c3ac`。上传/导入端点契约不变，取消只发生在客户端。