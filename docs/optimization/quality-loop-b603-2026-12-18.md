# b603 质量循环：批量下载资源闸与列表服务端排序补齐

日期：2026-12-18

## 1. 发现与方案比较

| 候选 | 真实缺口 | 方案比较 | 采用方案 |
| --- | --- | --- | --- |
| 后端资源闸 | `POST /system/file/batch-download` 最多读取 100 个文件 / 64 MB 进内存并在 `spawn_blocking` 同步构建 ZIP，只有 per-user 频率锁与体量上限，没有全局并发上限 | 方案 A：继续加 per-user 限频，无法覆盖多管理员/多标签页并发；方案 B：复用 `common::resource_gate::HeavyEntry` 统一信号量，闸满 429 + Retry-After，与既有 18 个重资源入口同源；方案 C：限制每次文件数，不能阻止 64 MB 级内存峰叠加且改变功能契约 | 采用 B：新增 `HeavyEntry::FileBatchDownload`（label `file:batch-download`，permits=2）；许可在请求校验之后、存储读取与 `spawn_blocking` 之前取得并持有到响应完成 |
| 前端列表排序 | 后端已声明排序白名单但 8 个列表页表头未接 `sortable="custom"` / `@sort-change` / `supportsSort`，用户点表头无反应 | 方案 A：前端对当前页本地排序，会绕过服务端白名单导致 total 与分页错位；方案 B：复用后端既有 `orderByColumn` / `isAsc` 白名单与 `useCrudTable.supportsSort`、`useSortArrow`，手写页（字典数据）走 `applySortChange` 并在重置时清空排序字段 | 采用 B：零后端协议改动、旧客户端不传排序参数行为不变 |

## 2. 落地明细

### 2.1 后端：批量下载接入统一资源闸

- `stepby-axum/src/common/resource_gate.rs`：新增 `HeavyEntry::FileBatchDownload`，`ENTRY_COUNT` 18→19，`ALL` 19 项，label 分支 `file:batch-download`，permits=2（正常用户一次只点一个批量下载，2 路已覆盖正常交付；64 MB 级包并发驻留会争抢内存与阻塞线程池，而下载可重来 ⇒ 闸满拒绝符合 fail-closed）。
- `stepby-axum/src/handler/file_handler.rs`：`batch_download` 在请求体与文件名校验之后、存储读取之前调用 `resource_gate::try_enter(HeavyEntry::FileBatchDownload)`；响应文档补充 429 说明。
- 接线反查表新增 `file_handler.rs` 的 `build_zip_archive(entries)` 顺序锁；`files.len()` 21→22；`ENTRY_COUNT` 断言 18→19。
- `AGENTS.md` 同步工程基线数字：重资源入口扩到 19 个，现 22 个接线文件 / 31 条接线点；`scripts/doc_num_guard.py` 对账通过。

### 2.2 前端：8 个列表页补齐服务端排序

| 页面 | 排序接入 | 可排序列（与后端白名单对齐） |
| --- | --- | --- |
| `src/views/system/backup/index.vue` | `useCrudTable.supportsSort` + `handleSortChange` + `useSortArrow`；自定义 `resetQuery` 显式清空排序字段 | `backupId`、`fileName`、`fileSize`、`backupType`、`status`、`createTime` |
| `src/views/system/rateLimit/index.vue` | `supportsSort` + `handleSortChange` + `useSortArrow` | `id`、`routePattern`、`capacity`、`refillPerSecond`、`enabled`、`createTime` |
| `src/views/system/message/channel/index.vue` | `supportsSort` + `handleSortChange` + `useSortArrow` | `channelName`、`channelCode`、`channelType`、`status`、`createTime` |
| `src/views/system/message/template/index.vue` | `supportsSort` + `handleSortChange` + `useSortArrow` | `templateName`、`templateCode`、`channelCode`、`status`、`createTime` |
| `src/views/system/dict/data.vue` | 手写 `handleSortChange` 调用 `applySortChange(queryParams.value, column)`；`resetQuery` 清空排序字段 | `dictCode`、`dictLabel`、`dictValue`、`dictSort`、`status`、`createTime` |
| `src/views/system/report/index.vue` | `supportsSort` + `handleSortChange` + `useSortArrow` | `reportCode`、`reportName`、`reportType`、`status`、`createTime` |
| `src/views/system/report/sub/index.vue` | `supportsSort` + `handleSortChange` + `useSortArrow` | `subName`、`reportId`、`cron`、`status`、`lastRunTime` |
| `src/views/tool/recording/index.vue` | `supportsSort` + `handleSortChange` + `useSortArrow` | `name`、`stepCount`、`source`、`status`、`lastRunTime`、`createTime` |

- 补齐 `BackupLogQueryParams` 与 `RateLimitQueryParams` 的 `orderByColumn` / `isAsc` 可选字段；其余页面查询类型已继承 `PageDomain`。
- 为缺 `prop` 的状态/派生列补 `prop`（`status`、`fileSize`、`backupType`、`source`、`lastRunTime`，`report`/`report/sub` 状态列），避免表头排序取不到字段名。
- 新增 `src/views/listSortCoverage.guard.test.ts` 逐页锁定排序事件、`supportsSort`、`useSortArrow` 与逐列 `sortable="custom"`，并校验备份/限流查询类型的排序字段。

### 2.3 同类横向检索

- **检索键**：`resource_gate::try_enter`、`HeavyEntry`、`spawn_blocking`、`build_zip_archive`、`supportsSort`、`useSortArrow`、`applySortChange`、`sortable="custom"`、`SORT_REQUIRED_ROUTES`、`resetQuery`。
- **同一判据**：资源闸的唯一判据是 `common::resource_gate::try_enter`。扫描 `build_zip_archive` 只被 `batch_download` 调用；同族 `spawn_blocking` 重活（Excel 导出、代码生成批处理、上传分块、备份/恢复、录制回放等）均已登记在 `HeavyEntry::ALL`。单文件 `common_handler::download` 整读但属于普通预览/下载通道，不加 64 MB 批量闸语义，避免误伤文件管理正常下载。
- **同一入口**：`POST /system/file/batch-download` 在路由表中唯一，处理器唯一；`heavy_entries_are_wired_into_handlers_before_their_work` 反向锁登记该文件并验证取闸先于 ZIP 构建；`file_common::test_file_batch_download_zip_chain` 仍为既有集成链（本机无 Redis 环境，见第 3 节说明），运行态用 `batch-download-check.mjs` 验证真实登录下载返回 ZIP。
- **同一渲染分支**：对全部 `useCrudTable` 与手写列表页扫描排序接线，缺排序的 8 页全部纳入本批；此前已接线的 `system/config`、`system/task`、`system/message/log`、`system/file`、`system/oauth/provider` 保持使用同一 `useSortArrow`/`applySortChange` 机制。`sortWiring.guard.test.ts` 采集面 31 个 `.vue` 全部通过；新增 8 页后 `SORT_REQUIRED_ROUTES` 共 14 条，并由 `--selftest` 校验全部属于 72 条路由清单。
- **共享工具调用方**：`applySortChange` 与 `useSortArrow` 无第二份实现；7 个 `useCrudTable` 页面打开 `supportsSort` 后由统一 `handleSortChange` 负责方向翻转与 `pageNum=1`，字典数据手写处理器在 `resetQuery` 中清空排序；备份页自定义重置同步清空排序，均不新建页面级排序状态。

## 3. 变化面验证

| 检查 | 结果 |
| --- | --- |
| 后端 `cargo test --lib common::resource_gate::tests` | 11 passed、0 failed（含 19 槽位自洽、指标覆盖、接线顺序与 429 契约） |
| 后端 `cargo test --lib handler::file_handler::` | 7 passed、0 failed（含批量下载请求边界与 ZIP 构建） |
| 后端 `integration_tests::file_common::test_file_batch_download_zip_chain` | 本机 `127.0.0.1:6379` 无 Redis 服务，测试启动重试 3 次后失败，未伪造通过；改用运行态真实登录下载与本轮单元/接线锁覆盖 |
| 后端 `cargo fmt --all -- --check` | EXIT=0 |
| 后端 `cargo clippy --all-targets -- -D warnings` | EXIT=0，零 warning |
| 后端 `cargo build` | EXIT=0（2m30s），重启后 `/health` 返回 `code=200`、`data.status=UP`、`data.db=UP`、`data.redis=UP`（pid 34344） |
| 前端守卫 `npx vitest run src/views/listSortCoverage.guard.test.ts src/utils/sortWiring.guard.test.ts` | 2 files passed、6 tests passed |
| 前端页面关联测试 | 7 files passed、32 tests passed（backupPage、previewRace、optionRace、detailDrawerFailure、msgChannelCodeSemantics、timeColumnFormat、dictDetailStats） |
| 前端 `npm run typecheck` | EXIT=0 |
| 前端 `npm run lint` | EXIT=0（`eslint . --max-warnings=0`） |
| 前端 Prettier `--check`（变更文件） | 全部匹配 |
| 前端 `npm run build:prod` / `build:embedded` + `sync:embedded` + `check:embedded` | EXIT=0；嵌入产物 1074 文件、`.map=0`，入口 chunk `static/js/index-CkfOshsS.js` |
| 逐页探针 `page-loop-probe.mjs --selftest` | `ok=true`，72 路由、10 组无重无漏、`sortRequired=14` |
| 逐页探针 8 条 b603 路由定向回归 | 8/8 通过，`sortReq=2`、`sig=0`、`backendWarnError=0`、`dbErrors=0`；真实请求例：`GET /system/msg/channel/list?...&orderByColumn=channelName&isAsc=desc`、`GET /system/report/list?...&orderByColumn=reportCode&isAsc=desc`、`GET /monitor/backup/list?...&orderByColumn=backupId&isAsc=asc`、`GET /system/dict/data/list?...&orderByColumn=dictCode&isAsc=descending` |
| 批量下载运行态 `batch-download-check.mjs` | EXIT=0：真实登录下载首行文件返回 HTTP 200、`application/zip`、197 bytes、ZIP 魔数 `80,75` |
| 文档门禁与悬挂审计 | 见第 5 节收尾记录（文档门禁结果在提交前写入） |

## 4. 文件清单

- 后端修改：`stepby-axum/src/common/resource_gate.rs`、`stepby-axum/src/handler/file_handler.rs`
- 前端修改：`stepby-vue/src/types/api/system/backup.ts`、`stepby-vue/src/types/api/system/rateLimit.ts`、`stepby-vue/src/views/system/backup/index.vue`、`stepby-vue/src/views/system/rateLimit/index.vue`、`stepby-vue/src/views/system/message/channel/index.vue`、`stepby-vue/src/views/system/message/template/index.vue`、`stepby-vue/src/views/system/dict/data.vue`、`stepby-vue/src/views/system/report/index.vue`、`stepby-vue/src/views/system/report/sub/index.vue`、`stepby-vue/src/views/tool/recording/index.vue`、`stepby-vue/tests/e2e/page-loop-probe.mjs`、`stepby-vue/tests/e2e/RUN-RECIPE.md`
- 前端新增：`stepby-vue/src/views/listSortCoverage.guard.test.ts`、`stepby-vue/tests/e2e/batch-download-check.mjs`
- 根仓修改：`AGENTS.md`、`CHANGELOG.md`、`docs/optimization/admin-console-audit-2026-12-18.md`、`docs/optimization/quality-loop-b603-2026-12-18.md`、`docs/optimization/dangling-audit-baseline.json`（若本轮归档 lint-staged 备份）

## 5. 收尾记录

- 后端提交：`e98a26f2dd6e4a3bdef0b701596f583dc4c09e15` `feat(backend,b603): add resource gate for batch file download`（2 文件，+33 / -5；工作树 clean）。
- 前端提交：`16641563d14feba3d6f204e8b27f95c3e23c73fb` `feat(frontend,b603): enable server-side sorting on remaining list pages`（14 文件，+584 / -43；工作树 clean）。
- 根仓提交：本轮 b603 文档与 gitlink 同步提交包含本文件、`CHANGELOG.md`、`docs/optimization/admin-console-audit-2026-12-18.md`、`AGENTS.md` 与两个子仓 gitlink；提交后核对根仓 gitlink 指向后端 `e98a26f2dd6e4a3bdef0b701596f583dc4c09e15`、前端 `16641563d14feba3d6f204e8b27f95c3e23c73fb`，三仓工作树 clean。
- 文档门禁：`python scripts/run-gates.py --only doc --log _b603_docgate.log` 结果 **PASS 7 / FAIL 0 / UNRUN 0（331s）**（`docgate` 319.2s、`dupdoc` 1.4s、`docdeltasynth` 7.8s、`docdelta` 0.6s、`metricsdoc` 0.8s、`docnumsynth` 1.4s、`docnum` 0.2s）；11 项手工守卫（`md_table_guard.py`、`doc_heading_guard.py`、`eol_discipline.py`、`doc_entry_glue_scan.py --gate`、`doc_dup_guard.py --gate`、`doc_num_guard.py`、`n_claim_check.py`、`md_surface.py --consistency`、`doc_baseline_check.py --gate`、`n_ref_check.py --gate`、`doc_delta_guard.py`）全部 EXIT=0；`scripts/doc_num_guard.py` 确认资源闸数字与代码一致。
- 悬挂提交审计：前端提交时 lint-staged 生成备份 `182f3a433628b952fa47979c349d68d80c46d7da`（tree `eafab8c6e4edd6ebfd0f3c2362e14d8db1d91f13`，与前端 HEAD `16641563d14feba3d6f204e8b27f95c3e23c73fb` 的 tree 逐字符相同，`git diff --name-only 182f3a4 HEAD` 为空）；已以旧归档 tip `b9b85af09ce48cf9f53835500515167ff914a7af` 与本枚为父生成归档包装 `9fe431cdb1bb95396abe7b5b83c2d3a074737531` 并前移 `refs/archive/lint-staged-backups`，旧 tip 与本枚均经 `merge-base --is-ancestor` 核对可达；在 `docs/optimization/dangling-audit-baseline.json` 写入逐枚 disposition 并执行 `dangling_audit.py --update-baseline`（archived 段覆盖 stepby-vue 381 枚），复跑 `dangling_audit.py` EXIT=0（三仓不可达合计 43 枚，全部在既有基线内）。