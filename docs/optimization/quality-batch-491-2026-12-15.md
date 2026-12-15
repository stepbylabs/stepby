# 质量批次 b491 — 备份下载不得把 HTTP 200 错误体存成 .sql

- 日期：2026-12-15
- 起点：根 `92c5478` / 后端 `459c3ac` / 前端 `000e413`（三仓 clean）
- 性质：前端下载链路可靠性；后端零改动

## 1. 扫描取证

b490 的横向检索表把 `api/system/backup.ts::downloadBackup` 判为"不改"，理由是
"租户数据包合法 JSON，`blobValidate` 会误杀"。复核这条理由时发现它把两件事混在了一起：

1. 合法文件**内容**是 JSON（租户包 `.json`）；
2. 错误响应**MIME** 是 `application/json`。

后端 `GET /system/backup/download/{backupId}` 的成功分支显式写
`Content-Type: application/octet-stream`（`stepby-axum/src/handler/sys_backup_handler.rs`
的 `download`，第 477-491 行），租户包 `.json` / `.zip` 与普通 `.sql` 备份都走同一条
响应头；文件内容是不是 JSON 不影响 MIME。因此这个出口的 `application/json` 只可能是
网关或异常路径返回的错误体，`blobValidate` 不会误杀合法租户包。

旧实现的风险序：

- `src/utils/request.ts:531-550` 对 `responseType === 'blob'` 直接返回 `res.data`，
  在 `code` 判断之前；
- `downloadBackup` 只调 `saveBlob`；`saveBlob` 只判空载荷（`utils/saveBlob.ts:34`）；
- 于是 `HTTP 200 + application/json` 的 `AjaxResult` 被存成
  `backup-<id>.sql`（或服务端给的 `.json` / `.zip` 名），用户双击得到一个打不开的文件；
- 后端的 `msg` 与 `trace_id` 从未进入 `errorHub`，页面还可能继续提示"已开始下载"。

这不是"少一条提示"：用户拿到的是**看起来成功、实际不可用**的备份交付，且失败原因
无法从界面追溯。

### 为什么只改备份出口

`api/system/file.ts::downloadFileBlob` 是任意文件预览/下载，合法响应可以是
`application/json`；`api/monitor/operlog.ts` 的归档可以是 JSONL；通用
`utils/request.download` / `plugins/download` 已有 `blobValidate`。这些出口的"JSON
可能是真文件"前提成立，不能套用同一判据。备份下载的"成功 MIME 固定 octet-stream"
是后端 handler 的结构性事实，才是可安全收口的边界。

## 2. 方案比较

| 方案 | 做法 | 结论 |
| --- | --- | --- |
| A. 所有 `responseType: 'blob'` 出口统一套 `saveHttpBlob` | 一处判据、最省事 | **不可行**：任意文件/JSONL 的合法响应可能就是 `application/json` |
| B. 按文件名扩展名判断：`.sql` 拒绝 JSON、`.json` 放行 | 不改后端 | **不可行**：错误体可能伪装成 `.json` 名，且 `downloadBackup` 的 filename 来自业务记录，不能作为响应真伪判据 |
| C. 仅备份下载接 `saveHttpBlob` | 利用"成功分支固定 octet-stream"的结构事实 | **采用** |
| D. 改 `saveBlob` 全局拒绝 JSON | 一处判据 | **不可行**：b490 已证明会误杀合法 JSON/JSONL/任意文件 |

方案 C 还保留了 b146 的返回值契约：成功只表示"载荷已交给保存通道"，不表示已落盘。

## 3. 落地

### F1 备份下载出口

- `src/api/system/backup.ts`：`saveBlob` → `saveHttpBlob`，移除页面级重复的
  `errorHub.report`；函数签名保持 `Promise<boolean>`，`downloadOutcome.guard` 的
  R3 签名锁不需要放宽。
- 模块注释写明：成功分支固定 `application/octet-stream`；`application/json` 只可能是
  错误体；租户 `.json` 包不会被误杀。
- `utils/saveHttpBlob.ts` 无需改动：它已经承担"错误体解析一次、上报一次"的职责。

### F2 判据

- 新增 `src/api/system/backupDownload.test.ts`（3 条）：
  - 服务端 Blob 与调用方文件名原样交给保存通道；
  - 未给文件名时回落 `backup-<id>.sql`；
  - 保存失败透传 `false`，调用方不得再说"已开始下载"。
- `src/utils/saveHttpBlob.test.ts` 增加第 7 条：**JSON 内容但 MIME 为
  `application/octet-stream`** 时必须按合法文件保存（租户 `.json` 包），防止后续把
  "内容像 JSON"误当成错误体。
- `src/utils/blobDownload.guard.test.ts` 的接线反查表把
  `api/system/backup.ts` 从 `saveBlob` 改为 `saveHttpBlob`，import 判据随 `fn` 派生。

## 4. 验证

| 命令 | 结果 |
| --- | --- |
| `npx vitest run src/utils/saveHttpBlob.test.ts src/api/system/backupDownload.test.ts src/utils/blobDownload.guard.test.ts` | **3 files / 19 tests passed** |
| 受影响面：上述 3 文件 + `downloadOutcome.guard` + `backupPage` + `capabilityGuard` | **6 files / 43 tests passed** |
| `npm run lint` | 0 errors / 0 warnings（`--max-warnings=0`） |
| `npm run typecheck` | PASS（`vue-tsc --noEmit` 无输出） |
| `npm run build:prod` | PASS（`✓ built in 22.87s`） |
| `npm run check:budget` | PASS（首屏 JS 435.1/480KB，全部 JS 1901.6/1950KB，单 chunk 257.9/300KB） |
| `python scripts\doc_num_guard.py` | PASS（21 接线文件 / 30 接线点 / 18 入口 / 69 限流档位） |
| `python scripts\prettier_ratchet.py` | PASS（跟踪面 1008 文件 / 不合规 0） |
| 文档门禁 17 把（doc/heading/mdtable/nclaim/eol/prettier 及其 selftest） | **17 PASS / 0 FAIL / 0 UNRUN** |
| `blobDownload.guard` 扫描面 | 599 文件 / 8 条接线 / 0 违规 |

## 5. 同类横向检索

| 维度 | 检索键 | 命中与判定 |
| --- | --- | --- |
| 同一判据 | `blobValidate` / `saveHttpBlob` | `utils/request.download`、`plugins/download` 已有判据；`backup` 本轮接入；`file.ts` 因合法任意文件不接；`operlog` 经 b493 核实成功分支为 `application/octet-stream` 后接入 |
| 同一入口 | `/system/backup/download` | 两个消费页（`views/system/backup`、`views/system/tenant`）都读 `downloadBackup` 的 boolean；失败提示由 helper 统一上报，页面不补第二条 |
| 同一渲染分支 | 成功/截断提示 | `backup` 页成功分支不弹提示；`tenant` 页仅 `saved === true` 才提示，截断提示仍受 `created.truncatedTables` 约束；本轮不改文案 |
| 共享工具全部调用方 | `saveHttpBlob` | b493 后 4 个调用点：审计 CSV、AI 历史 xlsx、备份下载、操作日志归档 JSONL；四处均有各自契约测试，helper 自身 10 条 |

## 6. 已知边界

- `blobValidate` 现已覆盖 `application/json` 与 `+json` 后缀族（b493）；通用下载通道的
  `text/html` 网关错误页仍可能落盘（b492 已让 `saveHttpBlob` 拒绝 HTML/XHTML，通用通道
  不判，避免误伤 HTML 文件下载）。
- 若部署层把备份成功响应的 `Content-Type` 从 `application/octet-stream` 改写为
  `application/json`，租户 `.json` 包会被误判；当前后端 handler 显式设置该头，部署层
  不应覆盖。发现此类网关时必须改网关，不能回退成"JSON 一律放行"。
- 本轮未改后端；成功响应类型是既有 handler 契约，不新增兼容分支。

## 7. 悬挂提交与 graphify

- 提交前 `python scripts\dangling_audit.py`：**合计 40 枚；基线=有 / ✅ 无新增不可达提交**
  （归档引用覆盖 307 枚）。
- graphify `0.9.130` 已安装；提交前执行 `graphify update .`（增量重提取 19 / 2660 文件）：
  **43900 nodes / 92371 edges / 1731 communities**。两条 warning 为 SQL 解析器未装
  （2 个 `.sql`）与 55 个非符号文件（`.dockerignore` / `.gitignore` 等），不影响 TS/Vue 图。
  `graphify-out/` 未入库。
- 提交后 `lint-staged` 产生 1 枚 WIP 备份 `16c46d0`（WIP on main: `000e413`）。
  `16c46d0^{tree}` 与 `ace509b^{tree}` 都是 `4fb46db`，`git diff --name-only` 为空，
  备份内容 100% 已着落到 HEAD。已以旧归档 tip `dea905d` 与本枚为父生成归档包装
  `8c82d06`，`refs/archive/lint-staged-backups` 前移；`archived` 307 → **308**、
  `dispositions` 372 → **373**，逐枚 `rev-list` 核对。
- 提交后复跑：**合计 40 枚；基线=有 / ✅ 无新增不可达提交**（归档引用覆盖 308 枚）。

## 8. 文件清单

- 新增：`stepby-vue/src/api/system/backupDownload.test.ts`
- 修改：`stepby-vue/src/api/system/backup.ts`
- 修改：`stepby-vue/src/utils/saveHttpBlob.ts`（适用范围改为按成功响应 MIME 判定）
- 修改：`stepby-vue/src/utils/saveHttpBlob.test.ts`
- 修改：`stepby-vue/src/utils/blobDownload.guard.test.ts`
- 修改：`docs/optimization/quality-batch-490-2026-12-15.md`（更正备份下载横向结论）
- 修改：`docs/optimization/dangling-audit-baseline.json`（归档 `16c46d0` 与逐枚证据）
- 文档：`CHANGELOG.md`、本台账

## 9. 复跑命令

```powershell
cd D:\Projects\stepby\stepby-vue
npx vitest run src/utils/saveHttpBlob.test.ts src/api/system/backupDownload.test.ts src/utils/blobDownload.guard.test.ts
npx vitest run src/utils/downloadOutcome.guard.test.ts src/views/system/backup/backupPage.test.ts src/views/system/tenant/capabilityGuard.test.ts
npm run lint
npm run typecheck
npm run build:prod
npm run check:budget
```