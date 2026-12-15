# 质量批次 b492 — HTML 网关错误页不得被存成表格/备份

- 日期：2026-12-15
- 起点：根 `8d294a7` / 后端 `459c3ac` / 前端 `ace509b`（三仓 clean）
- 性质：前端下载链路可靠性；后端零改动

## 1. 扫描取证

b490 已知边界：`blobValidate` 只认 `application/json`，网关/SPA 回退页常以
`200 text/html` 返回。b490/b491 的三个 `saveHttpBlob` 出口（审计 CSV、AI 历史 xlsx、
备份下载）成功时都不可能返回 HTML，但当时判据没有覆盖这一支：

- `utils/saveHttpBlob.ts` 只调 `blobValidate`，HTML Blob 会被当成文件交给 `saveBlob`；
- 用户得到 `audit_change_*.csv`、`ai_history_*.xlsx` 或 `backup-*.sql`，双击是
  `<!doctype html>...`；
- `readBlobErrorBody` 的 JSON 解析对 HTML 返回 `undefined`，若不拦截，`trace_id`
  与失败原因都不会进入 `errorHub`。

这三个出口的契约不同：它们的成功 MIME 分别是 CSV / spreadsheet / octet-stream，
HTML 不可能是合法成功载荷；因此可以把 HTML 判据加在 **helper**，不能加在通用
`blobValidate`（那里 HTML 文件可能是合法下载目标）。

## 2. 方案比较

| 方案 | 做法 | 结论 |
| --- | --- | --- |
| A. 改 `blobValidate` 全局拒绝 HTML | 一处判据 | **不可行**：任意文件/HTML 文件下载会被误杀 |
| B. 每个调用点各判 HTML | 局部精确 | **不可行**：三个出口重复，且新出口容易漏 |
| C. 在 `saveHttpBlob` 判 `text/html` / `application/xhtml+xml` | 只覆盖契约明确的直连出口 | **采用** |
| D. 只按 body 内容判 `<!doctype` / `<html` | 不依赖响应头 | **不采用**：文件内容可能合法包含 HTML 文本，MIME 才是传输层判据；响应头判据与 b490 一致 |

## 3. 落地

### F1 `saveHttpBlob` 增加 HTML/XHTML 判据

- 新增私有 `isMarkupErrorBody`：取 MIME 分号前的 essence，兼容
  `text/html; charset=UTF-8` 与 `application/xhtml+xml`。
- `if (!blobValidate(data) || isMarkupErrorBody(data))` 进入同一错误体分支：
  - 不调用 `saveBlob`；
  - 能解析出后端 JSON `msg` 时仍使用 `msg` / `code` / `trace_id`；
  - HTML 解析不出 JSON 时回通用 `common.downloadError`；
  - 只上报一次。
- 模块头更新为 JSON/HTML 双判据，并写明通用下载通道**不**跟着判 HTML，避免误伤
  合法 HTML 文件下载。

### F2 判据与测试

- `saveHttpBlob.test.ts` 增加 2 条：
  - `text/html` 错误页拒绝落盘、只报一次通用失败；
  - `text/html; charset=UTF-8` 与 `application/xhtml+xml` 都按 MIME essence 拦截。
- 原有 7 条（CSV、octet-stream JSON 包、JSON 错误体、无 msg、仅 trace、0 字节、
  保存抛错）保持通过，合计 **9 条**。
- 调用点测试（审计、AI 历史、备份）不需要改：它们已经断言失败时不提示成功/截断，
  由 helper 统一报错。

## 4. 验证

| 命令 | 结果 |
| --- | --- |
| `npx vitest run src/utils/saveHttpBlob.test.ts src/api/system/backupDownload.test.ts src/api/system/auditChange.test.ts src/views/monitor/aiHistory/aiHistoryPage.test.ts src/utils/blobDownload.guard.test.ts` | **5 files / 30 tests passed** |
| 扩展受影响面（再加 `downloadOutcome.guard`、`backupPage`、`capabilityGuard`） | **8 files / 54 tests passed** |
| `npm run lint` | 0 errors / 0 warnings（`--max-warnings=0`） |
| `npm run typecheck` | PASS（`vue-tsc --noEmit` 无输出） |
| `npm run build:prod` | PASS（`✓ built in 18.10s`） |
| `npm run check:budget` | PASS（首屏 JS 435.1/480KB，全部 JS 1901.9/1950KB，单 chunk 257.9/300KB） |
| `blobDownload.guard` 扫描面 | 599 文件 / 8 条接线 / 0 违规 |

## 5. 同类横向检索

| 维度 | 检索键 | 命中与判定 |
| --- | --- | --- |
| 同一 helper 调用点 | `saveHttpBlob(` | 审计 CSV、AI 历史 xlsx、备份下载三处；b493 增加操作日志归档 JSONL，共 4 处 |
| 通用下载通道 | `blobValidate` / `request.download` / `plugins/download` | 仍只判 JSON。HTML 文件可能是合法下载目标，不能全局拒绝；b492 只在 helper 收口 |
| 任意文件服务 | `downloadFileBlob` | 可能返回 HTML 文件，保持原样；不接 `saveHttpBlob` |
| 操作日志归档 | `downloadArchiveFile` | **b493 更正**：后端成功分支固定 `application/octet-stream`，JSONL 正文不会被误判；已接 `saveHttpBlob`，200 JSON/HTML 错误体不再落盘 |
| MIME 形状 | `text/html` / `application/xhtml+xml` | 仅 helper 判；按分号前 essence 比较，覆盖 charset 参数 |

## 6. 已知边界

- HTML 错误页没有结构化 `msg` / `trace_id`，只能报通用下载失败；不再把错误页当文件，
  但无法从页面里恢复后端追踪号。
- 通用下载通道仍不判 HTML（避免误伤 HTML 文件下载）；b490 的该边界继续存在。
- b493 起 `saveHttpBlob` 的 JSON 判据扩到 `application/problem+json` 等 `+json` 后缀族，
  并接入操作日志归档 JSONL（后端成功分支固定 octet-stream）。
- 如果某个 `saveHttpBlob` 出口未来合法返回 HTML，必须改用 `plugins/download` 的文件
  通道或自带 `Content-Disposition` 判据，不能放宽本 helper 的 MIME 白名单。

## 7. 悬挂提交与 graphify

- 提交前 `python scripts\dangling_audit.py`：基线 40 枚、无新增。
- graphify `0.9.130` 执行 `graphify update .`：**43917 nodes / 92408 edges /
  1662 communities**。warning 仍是 2 个 `.sql` 缺解析器与 55 个非符号文件，不影响
  TS/Vue 图；`graphify-out/` 未入库。
- 提交后 `lint-staged` 产生 1 枚 WIP 备份 `53aebff`（WIP on main: `ace509b`）。
  `53aebff^{tree}` 与 `586208b^{tree}` 都是 `760da83`，`git diff --name-only` 为空，
  备份内容 100% 已着落到 HEAD。已以旧归档 tip `8c82d06` 与本枚为父生成归档包装
  `68d8fca`，`refs/archive/lint-staged-backups` 前移；`archived` 308 → **309**、
  `dispositions` 373 → **374**，逐枚 `rev-list` 核对。
- 提交后复跑：**合计 40 枚；基线=有 / ✅ 无新增不可达提交**（归档引用覆盖 309 枚）。

## 8. 文件清单

- 修改：`stepby-vue/src/utils/saveHttpBlob.ts`
- 修改：`stepby-vue/src/utils/saveHttpBlob.test.ts`
- 修改：`docs/optimization/quality-batch-490-2026-12-15.md`（HTML 边界标注 b492 已收口）
- 修改：`docs/optimization/quality-batch-491-2026-12-15.md`（同上）
- 修改：`docs/optimization/dangling-audit-baseline.json`（归档 `53aebff` 与逐枚证据）
- 文档：`CHANGELOG.md`、本台账

## 9. 复跑命令

```powershell
cd D:\Projects\stepby\stepby-vue
npx vitest run src/utils/saveHttpBlob.test.ts src/api/system/backupDownload.test.ts src/api/system/auditChange.test.ts src/views/monitor/aiHistory/aiHistoryPage.test.ts src/utils/blobDownload.guard.test.ts
npx vitest run src/utils/downloadOutcome.guard.test.ts src/views/system/backup/backupPage.test.ts src/views/system/tenant/capabilityGuard.test.ts
npm run lint
npm run typecheck
npm run build:prod
```