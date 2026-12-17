# 质量批次 b581 — 备份日志生命周期状态机 CAS、在途删除保护与错误文本钳制治理

- 日期：2026-12-17
- 起点：根 `6cda199a51c933ddaddc02008d24e2a556f247dd` / 后端 `4014ffe62b1e53743bb41e02d0a17bbe60df6bb5` / 前端 `b2a66e38f14c5fca76fb430621c4aa02333b5c71`（三仓 clean，b580 终态）
- 性质：P1 备份日志整行无条件回写与并发覆盖/已删行复活；P1 并发删除在途备份/导出导致孤儿产物与终态缺行；P1 失败原因列宽钳制缺位；P1 删除在途任务未拒绝

## 1. 扫描取证

| 扫描面 | 结果 | 判定 |
| --- | --- | --- |
| `service/*.rs` 生产写面 `.update(` 复核 | `sys_backup_service.rs` 4 处 `backup_repo.update(...)`；`sys_msg_service.rs` `send_log_repo.update(am)` 位于写闸 + claim_retry 闸内；`sys_oauth_service.rs` 已有 provider 写闸；`ip_location_service.rs` 配置 upsert；`recording_command_service.rs` 3 处实为测试；`data_rule` / `flow_definition` / `oauth(edit_provider)` / `report` / `web_hook` 走 `update_many().set(am)` + `update_time` 快照 CAS。 | 确认备份服务 4 处为真实缺陷；其余候选登记后续批次，本批不改未登记候选 |
| `reconcile_interrupted_backups` 启动期收敛 | 扫描 stale running 后 `SysBackupLogActiveModel = row.into()` 整行 `backup_repo.update(am)` 按主键无条件覆盖：扫描与回写之间已 success/failed 的行会被覆盖回 failed，已删行可能被写回或报更新缺行。 | 确认真实缺陷（P1 并发覆盖/已删行复活） |
| `create_backup` 终态回写 | 结尾 `log_model.into()` 整行无条件回写 status/error_msg/file_size；并发删除/并发终态可被覆盖或复活。 | 确认真实缺陷（P1 并发覆盖/幂等） |
| `export_tenant_package` 失败/成功回写 | 写盘失败 `fail_am = log_model.into()` 与成功 `ok_am = log_model.into()` 均整行无条件回写；失败路径不钳制 `error_msg` 到列宽，成功路径会覆盖并发删除/终态。 | 确认真实缺陷（P1 并发覆盖/错误文本列宽） |
| `delete_backups` 在途删除 | 不校验 `status == "running"`，允许删除正在执行的备份/导出：删掉在途产物并让后台任务落终态缺行，留下孤儿文件。 | 确认真实缺陷（P1 在途任务完整性与孤儿产物） |
| `sys_backup_log` 表结构 | 无 `update_time` 列，生命周期状态仅有 `running → success/failed` 状态机可作 CAS 判据。 | 采用 `backup_id + status='running'` 状态机 CAS |
| 同族写入形状 | `sys_backup_log` 仅服务层与本仓 repository 使用，无其它模块直接写该表。 | 4 处写面全部收口后无旁路 |

## 2. 方案比较

| 方案 | 做法 | 结论 |
| --- | --- | --- |
| A. 仅补 `rows_affected` 判据 | 保留整行 `Model.into()` 无条件 `am.update`，只检查影响行数 | 不采用：陈旧快照仍覆盖并发胜者字段，仍可写回已删行，无法区分 409/404，且失败原因无列宽钳制 |
| B. 新增 `update_time` 列做快照 CAS | 迁移 `sys_backup_log` 增加 `update_time` 并改全部读写实体 | 不采用：新增迁移与实体/接口面扩散大，状态机天然只有 `running` 可推进到终态，无需额外版本列 |
| C. 新增 `finish_running` 状态机 CAS + 服务层权威重读/冲突裁决 + 在途删除保护（采用） | 仅写终态列（`status`/`error_msg`/可选 `file_size`），过滤 `backup_id + status='running'`，1 行才算推进；`error_msg` 统一按字符钳制；成功路径经 `finalize_running_log` 返回权威行，落败区分 409/404 并清理缺行孤儿产物；`delete_backups` 含 running 整批 409 拒绝。 | **采用**：零新依赖、零迁移，兼容存量行，保持既有成功响应与缺行幂等删除语义 |

## 3. 落地（`stepby-axum` 4 文件 + 根仓台账/CHANGELOG）

### F1 备份日志 repository 状态机 CAS 与错误文本钳制（`repository/sys_backup_log.rs`）

- 删除无条件整行 `update(&self, model)` 方法，新增 `finish_running(backup_id, status, error_msg, file_size) -> Result<bool, DbErr>`：`update_many().set(ActiveModel { status, error_msg, ..Default::default() })`，仅在传入 `file_size` 时设置该列，过滤 `BackupId.eq(backup_id)` + `Status.eq("running")`，`rows_affected == 1` 才返回 `true`；0 行表示已删或已终态，不覆盖、不复活。
- 新增 `clamp_error_text` 在 set 前对 `error_msg` 按字符钳制到 `LOG_TEXT_COLUMN_MAX_CHARS`；insert 路径保留 `clamp_error_msg`。

### F2 服务层写路径收口与权威结果裁决（`service/sys_backup_service.rs`）

- 新增私有 `finalize_running_log(backup_id, status, error_msg, file_size, orphan_cleanup_path)`：调 `finish_running`；命中后按 id 重读返回权威行；落败时再读区分——行仍在 ⇒ 409 `error.backup.record_state_changed`（不覆盖另一路已落库结局）；行不存在 ⇒ 清理旧路径上不再被记录引用的孤儿产物并 404 `error.backup.record_not_found`。
- `reconcile_interrupted_backups`：逐行调 `finish_running(..., "failed", Some(msg), None)`，仅命中行计入收敛数并 warn；0 行记录 info 跳过，不覆盖并发已 success/failed 或已删行。
- `create_backup` 终态回写改走 `finalize_running_log(backup_id, &status, error_msg, Some(file_size), Some(&file_path))`，失败返回权威行 `error_msg`；移除 `let mut update_am` 整行回写。
- `export_tenant_package`：写盘失败路径在 `remove_partial_backup(&file_path)` 后调 `finish_running(..., "failed", Some(truncate_restore_error(...)), None)`，命中 0 行或 DB 错误只 warn，不打断原写盘错误且不复活已删行；成功路径改走 `finalize_running_log(..., "success", None, Some(file_size), Some(&file_path))` 返回权威 `log_model`，移除 `fail_am`/`ok_am` 整行回写。
- `delete_backups`：`find_by_ids` 后、收集路径/删文件前检查 `logs.iter().any(|log| log.status == "running")`，命中整批 409 `error.backup.delete_running`，不部分删除、不删在途产物；终态删除与缺行幂等语义保持不变。

### F3 文案与测试（`locales/zh-CN.yml`、`locales/en-US.yml`、`service/sys_backup_service.rs`）

- 中英文新增 `error.backup.delete_running` 与 `error.backup.record_state_changed`。
- 新增真迁移 SQLite 回归 `finish_running_is_status_cas_and_clamps_error`（CAS 命中/迟到回写/已终态/缺行 0 行；超长错误按字符钳制到 1000 并补 `…`；未传 `file_size` 不覆盖原值）、`finalize_running_log_returns_authoritative_row_and_handles_conflict_or_missing`（权威行、409 冲突保留原结局、缺行清理临时孤儿产物并 404）、`reconcile_only_fails_stale_running_rows`（只收敛超时行、新任务保持 running、二次收敛 0）、`delete_backups_rejects_running_rows_without_partial_delete`（含在途整批 409 不部分删除、终态可删、缺行幂等）。
- 新增形状锁 `b581_backup_log_lifecycle_uses_running_state_cas`：生产段无 `self.backup_repo.update(` 与旧整行 ActiveModel 赋值；`finish_running(` ≥3 处直连（helper/reconcile/export 失败路径）、`finalize_running_log` helper 与 ≥2 处调用；`delete_backups` 含 running 判据与两条新文案键；repository 含 `finish_running`、`Status.eq("running")` 过滤且不再有 `update` 方法；中英文键存在。
- 同步更新既有形状锁 `tenant_export_registers_before_writing_file` 的 success 回写锚点为 `finalize_running_log(` 接线。

## 4. 验证

| 命令 | 结果 |
| --- | --- |
| 后端 `cargo test --lib 'service::sys_backup_service::'` | 36 passed、0 failed（含新增 4 条真库回归与 1 条 b581 形状锁、既有形状锁/保留测试） |
| 后端 `cargo test --lib 'common::text_limit::'` | 5 passed、0 failed |
| 后端 `cargo test --lib 'handler::api_contract_guard::'` | 24 passed、0 failed |
| 后端 `cargo test --lib 'handler::fail_closed_guard::'` | 11 passed、0 failed |
| 后端 `cargo test --lib 'common::i18n::'` | 26 passed、0 failed |
| 后端 `cargo test --lib 'integration_tests::batch_delete_semantics::'` | 2 passed、0 failed |
| 后端 `cargo fmt -- --check` | FMT_EXIT=0 |
| 后端 `cargo clippy --all-targets -- -D warnings` | CLIPPY_EXIT=0，零 warning |
| 后端完整集成套件 | 按每十轮全量约定本轮仅测变化面/影响面；依赖本机 Redis 6379 的 HTTP/集群集成用例沿用环境边界未执行，本批以真迁移 SQLite 回归 + 纯形状锁覆盖变更链路 |
| 前端 | 本批未改前端文件，无需前端测试 |

## 5. 同类横向检索

| 维度 | 检索键 | 命中与判定 |
| --- | --- | --- |
| 备份日志写面 | `backup_repo.update` / `SysBackupLogActiveModel` | 生产段 0 处整行回写；4 处旧写面全部改为 `finish_running`/`finalize_running_log` 状态机 CAS |
| 备份日志同族写入口 | `.update(` in `service/*.rs` | 剩余 `sys_msg_service.rs` 已在写闸+claim_retry 闸内、`sys_oauth_service.rs` 已有 provider 写闸、`ip_location_service.rs` 配置 upsert、`recording_command_service.rs` 为测试；`data_rule`/`flow`/`oauth`/`report`/`web_hook` 已有 `update_time` 快照 CAS；登记后续批次继续核查显式列遗留 |
| 在途删除与轮转 | `delete_backups` / `find_excess_*` | 手动批量删除对 running 整批 409；租户数据包轮转 `find_excess_tenant_export_ids` 只选 success，不触碰在途行；整库轮转 `find_excess_success_ids` 同样只选 success |
| 删除幂等语义 | `integration_tests::batch_delete_semantics` | `delete_backups` 仍在 IDEMPOTENT 白名单；缺行幂等删除语义保持，2 条守卫测试通过 |
| 错误文本列宽 | `finish_running` / `clamp_error_text` | 终态失败原因统一按 `LOG_TEXT_COLUMN_MAX_CHARS` 字符钳制；`common::text_limit::` 5 条测试通过 |
| 短窗口孤儿产物 | `remove_partial_backup` / `finalize_running_log` | 缺行 409/404 分支清理孤儿路径；写盘失败仍由 `remove_partial_backup(&file_path)` 清理，既有 cleanup 单一来源形状锁通过 |

## 6. 已知边界

- 本机未安装/未启动 Redis 6379，依赖 `TestContext` 的 HTTP/集群集成套件沿用已知环境边界未执行；本批以真迁移 SQLite 服务回归 + 纯形状锁覆盖同一服务写链路，未使用 mock 或占位实现。
- `sys_backup_log` 无 `update_time`，状态机 CAS 以 `status='running'` 为唯一前态判据；重复/迟到终态回写返回 0 行不覆盖，启动期收敛与后台任务并发时以先落库者为准。
- `delete_backups` 含 running 时整批拒绝（409），响应体错误文案中英文已补齐；终态记录删除与缺行幂等行为不变，成功响应结构不变。
- 前端未改，前端 HEAD 维持 `b2a66e38f14c5fca76fb430621c4aa02333b5c71`，不触发 lint-staged 备份。

## 7. 提交、悬挂提交与 graphify

- 起点基线三仓 clean：根 `6cda199a51c933ddaddc02008d24e2a556f247dd`、后端 `4014ffe62b1e53743bb41e02d0a17bbe60df6bb5`、前端 `b2a66e38f14c5fca76fb430621c4aa02333b5c71`。
- 后端提交 `c593b6269c66f430a5655540ebaab55551dac440` `fix(backend,b581): guard backup log lifecycle with running state CAS`（4 文件 +404/−42）。
- 根仓首提交由本台账与 CHANGELOG 首次落库时生成；收尾记录补充提交哈希、门禁/守卫/graphify/悬挂实测结果。
- 收尾复跑在追加本段与收尾记录形成的未提交 .md 差异上执行，使 `docdelta` 有真实判据对象。

### 收尾记录

- 根仓首提交 `c39241f0df06e7a3c6733afa58b129bec8fc4e8f` `docs(quality,b581): record backup log lifecycle governance batch` 已落库；收尾复跑在追加本段形成的未提交 .md 差异上执行，使 docdelta 有真实判据对象。
- 文档门禁 `python scripts\run-gates.py --only doc --log _b581_docgate.log`：PASS 7 / FAIL 0 / UNRUN 0（`docgate` 205.1s、`dupdoc` 1.5s、`docdeltasynth` 8.6s、`docdelta` 0.7s、`metricsdoc` 1.0s、`docnumsynth` 2.0s、`docnum` 0.3s，共 219.2s，7 项全 EXIT=0；`docdelta` 采集到 1 份未提交 .md 差异（新增 2 行 / 删除 1 行）并判定 R1 0 处 / R2 0 处）。
- 11 项手工守卫全部 EXIT=0：`md_table_guard.py`、`doc_heading_guard.py`、`doc_entry_glue_scan.py --gate`、`doc_dup_guard.py --gate`、`md_surface.py --consistency`、`doc_delta_guard.py`、`doc_baseline_check.py --gate`、`n_claim_check.py`、`doc_num_guard.py`、`n_ref_check.py --gate`、`eol_discipline.py`（收尾记录写入后复跑仍全部 EXIT=0）。
- graphify 已执行 `graphify update . *> _b581_graphify.log`（EXIT=0）：增量重提取 17/2782 个扫描文件，重建 46547 nodes / 96513 edges / 1765 communities（b580 为 46521 / 96467 / 1706）；保留 380 saved labels，社区集合变化后按 hub 重命名 269 个 community；warning 为 55 个不支持扩展跳过、2 个 `.sql` 缺 `tree_sitter_sql`；`graphify-out` 已被 ignore。
- 悬挂审计初判与终检均 EXIT=0：不可达 43 枚（根仓 11、后端 6、前端 26），archived 375 枚，无新增不可达提交；前端无代码改动，未产生新的 lint-staged 备份。
- 终态核验：三仓 `git status --short` 均空；根仓 `git ls-tree HEAD stepby-axum stepby-vue` 分别指向 `c593b6269c66f430a5655540ebaab55551dac440` / `b2a66e38f14c5fca76fb430621c4aa02333b5c71`，与子仓 HEAD 一致。

## 8. 文件清单

- 修改：`stepby-axum/locales/en-US.yml`
- 修改：`stepby-axum/locales/zh-CN.yml`
- 修改：`stepby-axum/src/repository/sys_backup_log.rs`
- 修改：`stepby-axum/src/service/sys_backup_service.rs`
- 新增：`docs/optimization/quality-batch-581-2026-12-17.md`
- 修改：`CHANGELOG.md`