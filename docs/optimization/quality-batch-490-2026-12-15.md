# 质量批次 b490 — blob 直连下载不得把错误体当文件落盘

- 日期：2026-12-15
- 起点：根 `c72588c` / 后端 `459c3ac` / 前端 `5a9d90b`（三仓 clean）
- 性质：前端下载链路可靠性 + lint 门禁；后端无改动

## 1. 立案

导出族有两条通道：

1. 通用通道：`utils/request.download()` 与 `plugins/download.runDownload()`；
2. 直连通道：调用方自己发 `responseType: 'blob'`，拿到 Blob 后手工 `saveBlob`。

第 1 条通道在保存前调用 `blobValidate`，遇到 HTTP 200 + JSON 错误体会报错并拒绝落盘
（`plugins/download.ts:96-99`、`utils/request.ts:921-935`）。第 2 条通道没有这道判据：

- `src/api/system/auditChange.ts`：GET `/system/audit-change/export` 取 CSV；
- `src/views/monitor/aiHistory/index.vue`：`blobRequest` GET `/system/ai/history/admin/export` 取 xlsx。

`src/utils/request.ts:531-550` 对 `responseType === 'blob'` 的响应**直接返回 `res.data`**，
在 `code` 判断之前。因此 `200 application/json` 的 `AjaxResult` 在这里同样是一个非空
Blob；`saveBlob` 只判空载荷（`src/utils/saveBlob.ts:34`），于是：

- 审计页得到一个名为 `audit_change_<ts>.csv`、内容为 `{"code":500,...}` 的文件；
- AI 历史页得到一个名为 `ai_history_<date>.xlsx`、打开即报损坏的文件；
- 页面还会说"导出已开始"（AI 历史）或完全无提示（审计页）。

这不是"少一条提示"：用户拿到的是一份**看起来成功的错误文件**，而真正的失败原因与
追踪号被一个 Blob 包住，`errorHub` 从未看见。

### 为什么不能改 `saveBlob` 本身

`saveBlob` 同时服务本地生成的 CSV/PNG/JSONL 与合法 JSON 下载（租户数据包 `.json`、
操作归档 `.jsonl`、`/common/download` 的任意文件）。把"JSON = 错误"写进 `saveBlob`
会把合法 JSON 文件判坏。判据必须只加在"响应只可能是表格/二进制"的出口。

## 2. 方案比较

| 方案 | 做法 | 结论 |
| --- | --- | --- |
| A. 每个调用点内联 `blobValidate` + `readBlobErrorBody` | 两处各写一份 | 重复度高；b125 已因两份错误解析漂移收过一次口，不再新增第二份 |
| B. 改 `saveBlob` 全局拒绝 `application/json` | 一处判据 | **不可行**：租户包/归档 JSONL/任意文件下载都是合法 JSON |
| C. 新增 `utils/saveHttpBlob.ts`，只给"必为表格/二进制"的直连出口用 | 单一实现 + 文档写明排除项 | **采用** |

## 3. 落地

### F1 `utils/saveHttpBlob.ts`

- 先 `blobValidate`：非文件错误体不落盘；
- 错误体经 `readBlobErrorBody` 解析，文案优先后端 `msg`、其次按 `code` 映射、最后通用
  `common.downloadError`；`trace_id` 一并进 `errorHub`（与 `plugins/download.printErrMsg`
  同一优先级）；
- 保存失败只报一次，返回 `false`；成功返回 `true`（口径同 b112：`true` 不等于已落盘）；
- 模块头写明**不得用于**合法 JSON/JSONL 下载（租户包、归档、任意文件）。

### F2 审计 CSV 出口

`api/system/auditChange.ts`：

- `exportAuditChange` 返回类型由 `Promise<Blob>` 改为 `Promise<boolean>`（唯一消费页
  `views/system/auditChange/index.vue` 不读返回值，无需改页面）；
- 保存走 `saveHttpBlob`；
- 截断提示改为 `saved && _truncated` 才提示——文件没交出去时再说"仅导出部分"是自相矛盾。

### F3 AI 历史 xlsx 出口

`views/monitor/aiHistory/index.vue`：

- `saveBlob` → `await saveHttpBlob`；
- 失败直接 `return`，不再补一条页面级"导出失败"（helper 已报一次，避免同一次失败两条措辞）；
- 截断/成功提示保持原路径，但只在保存成功后执行。

### F4 lint 门禁（修警告，不是放宽规则）

- `tests/e2e/action-inventory.mjs:1386` 的 JSDoc 里写了 `/^\s*\*/ ;`，其中 `*/` 提前
  终止了块注释，后续说明变成代码（ESLint `no-unused-expressions` 警告）。改为
  `/^\s*\*\//`（字符序列中不再出现 `*/`）。
- `eslint.config.mjs` 的 `ignores` 补 `_*.cjs`，与 `.gitignore:84` 的 `/_*.cjs` 同义。
  此前根目录一次性取证件 `_tmp_i18n_real.cjs` 被 ESLint 扫描，贡献 6 条 console/转义
  警告，把真实警告淹没。
- `package.json` 的 `lint` 改为 `eslint . --max-warnings=0`：警告从此是失败，防止
  "本次修完、下次又混进来"。

## 4. 验证

| 项 | 命令 | 结果 |
| --- | --- | --- |
| 变化面单测 | `npx vitest run src/utils/saveHttpBlob.test.ts src/api/system/auditChange.test.ts src/views/monitor/aiHistory/aiHistoryPage.test.ts` | **3 files / 15 tests passed** |
| 下载族守卫 | `npx vitest run src/utils/downloadOutcome.guard.test.ts src/utils/blobDownload.guard.test.ts src/api/blobTimeout.guard.test.ts src/utils/exportTruncation.guard.test.ts` | 见 §4.1 |
| lint | `npm run lint` | **0 errors / 0 warnings**（`--max-warnings=0`） |
| 类型 | `npm run typecheck` | PASS（`vue-tsc --noEmit` 无输出） |
| 生产构建 | `npm run build:prod` | PASS（`✓ built in 21.38s`，无循环依赖/打包错误） |
| 体积预算 | `npm run check:budget` | PASS（首屏 JS 435.1/480KB，全部 JS 1901.8/1950KB） |

### 4.1 下载族守卫复跑

`npx vitest run src/utils/downloadOutcome.guard.test.ts src/utils/blobDownload.guard.test.ts src/api/blobTimeout.guard.test.ts src/utils/exportTruncation.guard.test.ts`：
**4 files / 33 tests passed**。

- `blobDownload` 扫描面 599 个 `.ts/.vue`，裸下载 0 处，接线反查 8 条；
- `blobTimeout` 采集面 600 个文件，blob 站点 8 个，违规 0；
- 本轮把 `auditChange.ts` / `aiHistory/index.vue` 的接线登记从 `saveBlob` 改为
  `saveHttpBlob`，守卫的 import 判据随 `fn` 派生，避免“改走新出口后反查恒红/恒绿”。

## 5. 同类横向检索

全仓 `responseType: 'blob'` 站点与处置：

| 站点 | 响应类型 | 处置 |
| --- | --- | --- |
| `api/system/auditChange.ts` | CSV | **本轮修**：`saveHttpBlob` |
| `views/monitor/aiHistory/index.vue`（`blobRequest`） | xlsx | **本轮修**：`saveHttpBlob` |
| `api/system/backup.ts::downloadBackup` | `.sql` / `.zip` / **`.json`** | **b491 更正**：成功分支固定 `application/octet-stream`（`sys_backup_handler` 显式设置），已接 `saveHttpBlob`；租户 `.json` 包的 MIME 不是 `application/json`，不会被误杀 |
| `api/system/file.ts::downloadFileBlob` | 任意文件 | 不改：用户可能下载 `.json` 文件 |
| `api/monitor/operlog.ts::downloadArchiveFile` | JSONL | **b493 更正**：后端成功分支固定 `application/octet-stream`（`sys_oper_log_handler.rs`），JSONL 正文不会被 `blobValidate` 误判；已接 `saveHttpBlob`，200 JSON/HTML 错误体不再存成 `.jsonl` |
| `utils/request.download` / `plugins/download` | 表格/二进制 | 已有 `blobValidate`，本轮只抽公共 helper，不回改两处既有实现 |

b491 复核：上表对备份下载的"不改"结论把**合法 `.json` 包**与**错误体的 `application/json`**
混为一谈。后端下载 handler 对成功响应一律写 `Content-Type: application/octet-stream`
（`stepby-axum/src/handler/sys_backup_handler.rs` 的 `download`），租户 `.json` 包也不会带
`application/json`；因此该出口可以安全接 `saveHttpBlob`，由 b491 修正。

b493 复核：归档下载同理。`sys_oper_log_handler.rs` 的 `download` 成功分支显式写
`application/octet-stream`，所以"JSONL 可能是 `application/json`"不是该端点的实际契约；
`saveHttpBlob` 已接入，并同时收口 `application/problem+json` 等结构化 JSON 错误体。

## 6. 已知边界

- `blobValidate` 已覆盖 `application/json` 及 `+json` 后缀族（b493），但通用下载通道仍
  不判 `text/html`：那里 HTML 文件可能是合法下载目标。b492 已让 `saveHttpBlob` 对
  HTML/XHTML 单独判错；通用通道的该边界仍在。
- `saveHttpBlob` 只适用于**成功响应 MIME 不是 JSON（含 `+json`）** 的端点。新增下载端点时
  必须先判断成功响应的 MIME，再决定是否套用；内容是否为 JSON 不是判据（b491 的备份
  下载、b493 的归档 JSONL 都是 `application/octet-stream` 下发 JSON 内容）。模块文档已写明。
- 审计 API 的返回类型由 `Blob` 改为 `boolean`。当前唯一消费方不读返回值；若未来新增
  消费方需要 Blob，应改为返回 `{ saved, blob }`，不得回退成"返回 Blob 就算成功"。

## 7. 悬挂提交

提交前基线 40 枚、无新增。提交后 lint-staged 产生 1 枚 WIP 备份 `355bf54`
（`355bf54^{tree}` = `a65e847` 与 `000e413^{tree}` = `03c21ad` 只差两个文件末尾换行，
`git diff 355bf54 000e413` 仅 2 行，无内容缺失）。已以旧归档 tip `2666baf` 与本枚为父
生成归档包装 `dea905d`，`refs/archive/lint-staged-backups` 前移；`archived` 306 → **307** 枚、
`dispositions` 371 → **372** 枚，逐枚 `rev-list` 核对。

复跑：**合计 40 枚；基线=有 / ✅ 无新增不可达提交**
（归档引用覆盖 307 枚）。本轮未 amend 已提交基线，备份登记走独立提交。

## 7.1 graphify

- 已安装 `graphify 0.9.130`（`graphifyy v0.9.130`），无需安装。
- 首次 `graphify update .` 因节点数从 44008 降到 43859 拒绝覆盖（提示“可能缺上一轮
  chunk 文件”）；本轮确实改了前端树，按工具提示改用 `graphify update --force .` 重建。
- 重建结果：**43860 nodes / 92560 edges / 1689 communities**（`graph.html` 聚合视图
  1689 个社区节点 / 6335 条跨社区边）；两条 warning 是 SQL 解析器未装（2 个 `.sql`）
  与 90 个非符号文件（Cargo.toml/fuzz 入口等），不影响 TS/Vue 图。`graphify-out/` 不入库。

## 8. 文件清单

- 新增：`stepby-vue/src/utils/saveHttpBlob.ts`
- 新增：`stepby-vue/src/utils/saveHttpBlob.test.ts`
- 修改：`stepby-vue/src/api/system/auditChange.ts`
- 修改：`stepby-vue/src/api/system/auditChange.test.ts`
- 修改：`stepby-vue/src/views/monitor/aiHistory/index.vue`
- 修改：`stepby-vue/src/views/monitor/aiHistory/aiHistoryPage.test.ts`
- 修改：`stepby-vue/src/utils/blobDownload.guard.test.ts`
- 修改：`stepby-vue/eslint.config.mjs`
- 修改：`stepby-vue/package.json`
- 修改：`stepby-vue/tests/e2e/action-inventory.mjs`
- 修改：`docs/optimization/dangling-audit-baseline.json`（归档 `355bf54` 与逐枚证据）
- 文档：`CHANGELOG.md`、本台账

## 9. 复跑命令

```powershell
cd D:\Projects\stepby\stepby-vue
npx vitest run src/utils/saveHttpBlob.test.ts src/api/system/auditChange.test.ts src/views/monitor/aiHistory/aiHistoryPage.test.ts
npx vitest run src/utils/downloadOutcome.guard.test.ts src/utils/blobDownload.guard.test.ts src/api/blobTimeout.guard.test.ts src/utils/exportTruncation.guard.test.ts
npm run lint
npm run typecheck
```