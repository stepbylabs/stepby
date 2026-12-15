# 质量批次 b493 — 归档 JSONL 与结构化 JSON 错误体

- 日期：2026-12-15
- 起点：根 `18e3e2e` / 后端 `459c3ac` / 前端 `586208b`（三仓 clean）
- 性质：前端下载链路可靠性；后端零改动

## 1. 扫描取证

b490/b491 把 `saveHttpBlob` 接进了三条直连下载通道（审计 CSV、AI 历史 xlsx、备份下载），
b492 又补上 HTML/XHTML 判据。复核全仓 `responseType: 'blob'` 站点时发现两处仍会漏：

1. **操作日志归档 JSONL 仍直接 `saveBlob`**（`views/monitor/operlog/index.vue:919`）。
   后端成功分支固定写 `Content-Type: application/octet-stream`
   （`stepby-axum/src/handler/sys_oper_log_handler.rs:951-956`），正文是 JSONL；
   但 HTTP 200 仍可能带 `{"code":500,...}` 或网关 HTML 错误页。`saveBlob` 只判空载荷，
   会把错误体存成打不开的 `.jsonl`。
2. **`blobValidate` 只认 `application/json` 前缀**（`utils/stepby.ts:452-454`）。
   RFC 7807 的 `application/problem+json`、JSON:API 的 `application/vnd.api+json`
   会绕过通用下载通道与 `saveHttpBlob`，错误体再次落盘。

`saveHttpBlob` 与 `blobValidate` 各自写了一遍 MIME 分号解析；新增一种 MIME 就要靠人
记得改两处。归档端点的成功 MIME 是结构事实（octet-stream），不是"JSONL 可能是 JSON"
的猜测，因此可以安全接入 helper。

## 2. 方案比较

| 方案 | 做法 | 结论 |
| --- | --- | --- |
| A. 归档页自行判 `blob.size` / 内容前缀 | 局部修补 | **不可行**：又一份错误体判据，后端 `msg` / `trace_id` 仍取不到 |
| B. 给 `saveHttpBlob` 加 `allowJson` 开关 | 保留合法 JSONL | **不采用**：归档成功 MIME 已是 octet-stream，开关只会把 200 JSON 错误体重新放行 |
| C. 归档接 `saveHttpBlob`，并抽出共享 MIME 判据 | 复用 b492 的错误体路径 | **采用** |
| D. 改 `saveBlob` 全局拒绝 JSON | 一处判据 | **不可行**：合法 JSON/JSONL/任意文件下载会被误杀（b490 已证） |

MIME 判据单独放在 `utils/mime.ts`：`mimeEssence` / `isJsonMime` / `isMarkupMime`。
`blobValidate` 与 `saveHttpBlob` 都只调这一份实现，避免再次漂移。

## 3. 落地

### F1 共享 MIME 判据（`src/utils/mime.ts`）

- `mimeEssence`：取分号前 essence、trim、转小写；空值返回空串。
- `isJsonMime`：保留旧覆盖（`application/json`、带参数、`application/json-seq`），
  新增 `application/json-*` 与 `+json` 后缀族（problem+json、vnd.api+json、
  json-patch+json）。
- `isMarkupMime`：`text/html` / `application/xhtml+xml`，按 essence 比较。

### F2 `blobValidate` 改用 `isJsonMime`

- 通用 `request.download`、`plugins/download`、`saveHttpBlob` 同时获得 `+json` 覆盖；
- 不按内容猜，仍只看响应头；合法 octet-stream JSON 包不受影响。

### F3 归档 JSONL 接 `saveHttpBlob`

- `views/monitor/operlog/index.vue` 的 `downloadArchive` 改为 `async/await`：
  `downloadArchiveFile` → `saveHttpBlob(blob, 'anchor_<first>_<last>.jsonl')`。
- 200 JSON/HTML 错误体不落盘，理由与 `trace_id` 由 helper 只上报一次；
  HTTP/网络错误仍由全局响应拦截器提示，页面不再重复 `modal.msgError`。
- `blobDownload.guard` 接线表把该页从 `saveBlob` 改为 `saveHttpBlob`。

### F4 RFC 7807 文案

- `readBlobErrorBody` 在没有后端 `msg` 时接受 `detail` / `title`，优先级
  `msg` → `detail` → `title`；空串不算理由。这样 `application/problem+json`
  被拒绝时用户能看到 "upstream unavailable"，而不是一句通用"下载失败"。

## 4. 验证

| 命令 | 结果 |
| --- | --- |
| 变化面：`mime` / `blobError` / `stepby` / `saveHttpBlob` / `blobDownload.guard` / `archiveRace` | **6 files / 65 tests passed** |
| 扩展受影响面：再加 `plugins/download`、`request.download`、`request.blobError`、`blobRequest`、`backupDownload`、`auditChange`、`aiHistoryPage` | **13 files / 127 tests passed** |
| `npm run lint` | 0 errors / 0 warnings（`--max-warnings=0`） |
| `npm run typecheck` | PASS（`vue-tsc --noEmit` 无输出） |
| `npm run build:prod` | PASS（`✓ built in 19.00s`） |
| `npm run check:budget` | PASS（首屏 JS 435.2/480KB，全部 JS 1901.8/1950KB，单 chunk 257.9/300KB） |
| `blobDownload.guard` 扫描面 | 600 文件 / 8 条接线 / 0 违规 |
| 后端 | 零改动（`459c3ac` 不变） |

## 5. 同类横向检索

| 维度 | 检索键 | 命中与判定 |
| --- | --- | --- |
| 直连 blob 保存点 | `saveBlob(` | 审计 CSV / AI 历史 / 备份已接 helper；操作日志归档本轮接入；`ai/panel` 是本地生成 CSV，`plugins/download` 是文本代理，均不涉及 HTTP 错误体 |
| JSON MIME 判据 | `blobValidate(` | 3 个调用点（`request.download`、`plugins/download`、`saveHttpBlob`）统一受益；无第四份实现 |
| MIME essence 解析 | `split(';'` / `type.toLowerCase` | 原 `saveHttpBlob` 私有实现已删除，统一走 `utils/mime` |
| 归档端点契约 | `downloadArchiveFile` / `sys_oper_log_handler::download` | 成功固定 `application/octet-stream`，JSONL 正文安全；200 错误体被 helper 拒绝 |
| 通用下载通道 HTML 边界 | `request.download` / `plugins/download` | 仍不判 HTML：HTML 文件可能是合法下载目标；只在 helper 收口 |
| 任意文件服务 | `downloadFileBlob` | 可能返回合法 JSON/HTML，保持原样，不接 helper |

## 6. 已知边界

- 通用下载通道仍不判 HTML（避免误伤 HTML 文件下载）；b490 的该边界继续存在。
- 归档端点若未来把成功响应的 `Content-Type` 从 `application/octet-stream` 改成
  `application/json`，合法 JSONL 会被 `saveHttpBlob` 拒绝；必须同时改后端契约与前端
  判据，不能直接放宽 helper。
- HTML 错误页没有结构化 `trace_id`，只能报通用下载失败；这是错误页本身的限制，
  不是 helper 漏取。
- `application/json-seq` 仍按 JSON 错误体拒绝；如果未来要支持 JSON 文本序列下载，
  必须使用独立通道，不能放宽 `blobValidate` 的全局判据。

## 7. 悬挂提交与 graphify

- 提交前 `python scripts\dangling_audit.py`：**合计 40 枚；基线=有；无新增不可达提交**，
  归档引用覆盖 310 枚（逐枚 `rev-list` 核对），dispositions 375 条。
- lint-staged 备份 `2351e1d`（WIP on main: `586208b`）与提交 `affee83` 树逐字符相同
  （`1677a17…`），`git diff --name-only` 为 0 文件；已以旧归档 tip `68d8fca` 与本枚为父
  生成归档包装 `0f4a304`，`refs/archive/lint-staged-backups` 前移，可达性已核对。
- graphify `0.9.130` 执行 `graphify update .`：**43944 nodes / 92484 edges / 1748 communities**。
  warning 仍是 2 个 `.sql` 缺解析器、55 个非符号文件与 2 个测试文件无导出符号；
  不影响 TS/Vue 图，`graphify-out/` 未入库。

## 8. 文件清单

- 新增：`stepby-vue/src/utils/mime.ts`
- 新增：`stepby-vue/src/utils/mime.test.ts`
- 新增：`stepby-vue/src/utils/blobError.test.ts`
- 修改：`stepby-vue/src/utils/stepby.ts`（`blobValidate` 改用 `isJsonMime`）
- 修改：`stepby-vue/src/utils/saveHttpBlob.ts`（共享 `isMarkupMime`、归档边界文档）
- 修改：`stepby-vue/src/utils/blobError.ts`（RFC 7807 `detail` / `title`）
- 修改：`stepby-vue/src/views/monitor/operlog/index.vue`（归档接 `saveHttpBlob`）
- 修改：`stepby-vue/src/utils/blobDownload.guard.test.ts`（接线表）
- 修改：`stepby-vue/src/views/monitor/operlog/archiveRace.test.ts`（接线正控）
- 文档：`CHANGELOG.md`、本台账；b490/b491/b492 台账同步 b493 更正

## 9. 复跑命令

```powershell
cd D:\Projects\stepby\stepby-vue
npx vitest run src/utils/mime.test.ts src/utils/blobError.test.ts src/utils/stepby.test.ts src/utils/saveHttpBlob.test.ts src/utils/blobDownload.guard.test.ts src/views/monitor/operlog/archiveRace.test.ts
npx vitest run src/plugins/download.test.ts src/utils/request.download.test.ts src/utils/request.blobError.test.ts src/utils/blobRequest.test.ts src/api/system/backupDownload.test.ts src/api/system/auditChange.test.ts src/views/monitor/aiHistory/aiHistoryPage.test.ts
npm run lint
npm run typecheck
npm run build:prod
npm run check:budget
```