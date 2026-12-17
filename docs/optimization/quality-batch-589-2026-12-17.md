# 质量批次 b589 — 本地文件读列竞态、幂等删除、备份目录权限收敛与路径脱敏治理

- 日期：2026-12-17
- 起点：根 `bfd58da3cb29990058fa7a1445a5d02a595430b5` / 后端 `8c3583473ef100e683c5e3da96fbfc0137e9ecf6` / 前端 `3593ab3367d6d661bc7050706eac8f44a63b6433`（三仓 clean，b588 终态）
- 性质：P1/P2 可靠性/并发幂等/权限收敛/日志脱敏治理（本地存储与日志目录 exists→IO 的 TOCTOU、上传文件 canonicalize→remove 竞态、日志清理错误串与告警路径泄露、备份目录既有 0755 权限未收敛、备份/健康探针日志输出绝对路径）

## 1. 扫描取证

| 扫描面 | 结果 | 判定 |
| --- | --- | --- |
| `storage/local.rs::read` | `spawn_blocking` 内先 `if !path.exists()` 再 `std::fs::read(&path).map(Some)`；两次 syscall 之间文件被并发删除会把本应 `Ok(None)` 的幂等缺失变成 internal 500。 | 确认真实缺陷（P2 竞态/可靠性） |
| `storage/local.rs::collect_top_level_files` / `list` | 先 `if !dir.exists()` 再 `std::fs::read_dir(dir)?`；目录在间隙消失会把空列举误报成 `list_failed` 500。`list` 截断告警 `dir = %dir.display()` 直接输出文件系统路径（违反 C.9）。 | 确认真实缺陷（P2 竞态/脱敏） |
| `handler/monitor_log_handler.rs::files` | `spawn_blocking` 内同样先 `if !dir.exists()` 再 `read_dir`；目录在首次启动/清理时消失会把空文件列表误报 500。 | 确认真实缺陷（P2 竞态/可靠性） |
| `common/log_file.rs::cleanup_expired_log_files` | 目录不可读错误串 `format!("读取日志目录 {}: {e}", root.display())` 把绝对路径交给调度器 failures/日志；单文件删除失败 WARN `entry.path().display()` 同样输出完整路径。 | 确认真实缺陷（P2 脱敏/可观测性） |
| `common/upload.rs::delete_upload_file` | 文档声明「文件不存在视为成功」，但 `canonicalize` 成功后与 `remove_file` 之间目标被并发删除时 `remove_file?` 会把幂等删除误报 500；缺失根目录错误文案拼入 `{root}` 绝对路径并经 `with_source` 进 tracing。 | 确认真实缺陷（P2 幂等/脱敏） |
| `service/sys_backup_service.rs::ensure_backup_dir` / 日志 | `if !dir.exists()` 跳过 `ensure_private_dir`：升级前按默认 umask 建出的既有 0755 备份目录永远得不到 b402 承诺的 0700 幂等收紧，且 exists→mkdir 存在竞态。`TempPlainFileGuard` 告警、加密产物 info 日志、磁盘余量 WARN 均用 `.display()` 输出完整路径。 | 确认真实缺陷（P1 权限收敛/脱敏/竞态） |
| `handler/health_probes.rs::writable_probe` | 探针清理失败 WARN `path = %path.display()` 输出探针临时文件完整路径；`/health` 是公开端点链路，日志文件路径属内部部署结构。 | 确认真实缺陷（P2 脱敏） |
| 同族横向排查 | 全仓生产 `if !...exists()` 仅剩 `config/settings.rs` 启动引导密钥与 `initialize/tenant.rs` 启动迁移两类初始化路径（单线程启动阶段，不在请求读列链路）；请求链路命中点全部收口。`display()` 在上述 5 个生产模块清零。 | 同族缺陷共 6 个文件 8 处收口 |
| 文档与形状锁 | 既有 `storage/local` b402 只锁私有写入；`sys_backup_service` b402 形状锁只检查 `ensure_private_dir(&dir)` 在场、未检查是否被 exists 门控；`monitor_log_handler`/`log_file`/`health_probes` 无路径脱敏或 NotFound 分流锁。 | 需新增/扩展形状锁与真文件行为回归 |

## 2. 方案比较

| 方案 | 做法 | 结论 |
| --- | --- | --- |
| A. 只把各处 `exists()` 换成 `try_exists()` | 保留两次 syscall，仅把探测失败折成 false 或上抛 | 不采用：仍存在 check-then-use 窗口，目录/文件在两次 syscall 间消失时行为不变；且不解决日志路径泄露与备份目录权限跳过 |
| B. 抽一套跨模块通用「安全读/列/删」抽象 | 为所有文件操作增加统一包装层与错误类型 | 不采用：各模块需要区分 `Ok(None)`/空列表/400/500 的语义不同，强行统一会引入转换层与错误折叠风险；当前改动点少且判据清晰 |
| C. 直接以目标 IO 的 NotFound 分支判定缺失 + 抽出可测 helper + 形状锁 + 统一路径脱敏/权限助手（采用） | `read`/`read_dir`/`remove_file` 直接 match `NotFound` 返回幂等语义，其它错误原样上抛；`monitor_log_handler` 抽出 `collect_log_files` helper 便于单测；`ensure_backup_dir` 抽 `ensure_backup_dir_at` 并无条件调用幂等 `ensure_private_dir` 收紧既有目录；日志/错误只留 `file_name_of` 并用 `fold_abs_paths` 折叠；各模块补形状锁与真文件/目录行为测试 | **采用**：结构上消除 exists→IO 竞态与权限门控；非 NotFound 错误不被吞；日志不含部署路径；helper 与形状锁使旧写法回归即红 |

## 3. 落地（`stepby-axum` 6 文件 + 根仓台账/CHANGELOG）

### F1 本地存储与日志列表按目标 IO 的 NotFound 分流

- `storage/local.rs::read`：删除 `path.exists()` 前置判断，改为直接 `match std::fs::read(&path)`：`Ok` 返回 `Some`、`NotFound` 返回 `None`、其它错误上抛；目录路径仍按 500 报错，不被折成缺失。
- `storage/local.rs::collect_top_level_files`：删除 `dir.exists()`，直接 `match std::fs::read_dir(dir)`，仅 `NotFound` 返回 `(空, false)`；普通文件路径（非目录）错误上抛。`list` 截断 WARN 改为 `dir = %file_name_of(&dir)` 并补 `tenant_id` 字段。
- `handler/monitor_log_handler.rs`：抽出私有 `collect_log_files(dir)`（原 closure 逻辑原样收口），`read_dir` 的 `NotFound` 返回空列表、其它错误上抛；`files` 的 `spawn_blocking` 只调用该 helper。

### F2 日志清理错误/告警与上传删除幂等/错误脱敏

- `common/log_file.rs`：目录读取失败错误串改为 `file_name_of(&root)` 目录名 + `fold_abs_paths(&e.to_string())`；单文件删除失败 WARN 改为 `file` 文件名 + 折叠错误字段，不再 `display()` 绝对路径。
- `common/upload.rs::delete_upload_file`：`remove_file` 改为 `match`，`NotFound` 视为幂等成功（消除 canonicalize→remove 竞态 500），其它错误仍上抛；缺失根目录错误文案去掉 `{root}` 绝对路径，保留可辨识原因。

### F3 备份目录权限无条件收紧与备份链路路径脱敏

- `service/sys_backup_service.rs`：抽出 `ensure_backup_dir_at(dir)` 直接调用 `ensure_private_dir(dir)`；`ensure_backup_dir` 删除 `if !dir.exists()` 门控并无条件调用 helper，使既有 0755 备份目录每次调用都幂等收敛为 0700，同时消除 exists→mkdir 竞态。
- `service/sys_backup_service.rs` 日志脱敏：`TempPlainFileGuard::drop` 告警改 `file_name_of(&self.0)` + `fold_abs_paths(error)`；加密产物 info 的 `file=` 改 `file_name_of(file_path)`；`ensure_disk_headroom` 的 WARN 改 `dir = %file_name_of(&dir)`。

### F4 健康探针告警路径脱敏

- `handler/health_probes.rs::writable_probe`：清理失败 WARN 由 `path = %path.display()` 改为 `file = %file_name_of(&path)`、`error = %fold_abs_paths(&e.to_string())`，与同文件响应 detail 脱敏口径一致。

### F5 测试与形状锁

- `storage/local.rs`：新增 `read_missing_is_none_and_directory_path_error_propagates`（缺失→None、目录→500）与 `b589_local_storage_never_exists_then_io_and_logs_sanitized_dir` 形状锁（禁止 `.exists()`、要求两处 NotFound 分流、`file_name_of(&dir)`、禁止 `.display()`）；扩展截断用例断言普通文件路径 `collect_top_level_files` 报错。
- `handler/monitor_log_handler.rs`：新增 `collect_log_files_handles_missing_and_non_directory_paths`（白名单过滤、子目录/杂文件跳过、缺失空集、普通文件报错）与 `b589_log_files_listing_never_exists_then_read_dir` 形状锁。
- `common/log_file.rs`：新增 `cleanup_error_is_sanitized_and_prod_never_logs_abs_path`（真文件路径触发目录读取失败，断言错误含目录名不含父路径；形状锁禁止 `.display()`、要求两处 `file_name_of` 与 `fold_abs_paths`）。
- `common/upload.rs`：新增 `b589_delete_upload_file_directory_target_still_errors`（目录目标仍报错、NotFound 分支不吞其它错误）与 `b589_delete_upload_file_is_race_idempotent_and_sanitized` 形状锁（禁止错误文案拼 `{root}`、要求 canonicalize 与 remove 两处 NotFound 分支）。
- `service/sys_backup_service.rs`：扩展 b402 形状锁（禁止生产段 `.exists()` 与 `.display()`、断言 `ensure_backup_dir` 委托 helper、要求至少 3 处 `file_name_of`），并新增 `b589_ensure_backup_dir_at_creates_and_tightens_existing_dir`（创建/幂等、Unix 下断言既有 0755 收敛 0700）。
- `handler/health_probes.rs`：新增 `b589_writable_probe_warn_logs_sanitized_path_only` 形状锁（禁止 `.display()`，要求 `file_name_of(&path)` 与 `fold_abs_paths`）。

## 4. 验证

| 命令 | 结果 |
| --- | --- |
| 后端 `cargo test --lib storage::local::` | 9 passed、0 failed（含新增缺失/目录分流与形状锁） |
| 后端 `cargo test --lib handler::monitor_log_handler::` | 6 passed、0 failed（含新增 helper 真目录回归与形状锁） |
| 后端 `cargo test --lib common::log_file::` | 7 passed、0 failed（含新增脱敏回归与形状锁） |
| 后端 `cargo test --lib common::upload::` | 37 passed、0 failed（含新增目录目标与形状锁） |
| 后端 `cargo test --lib service::sys_backup_service::` | 40 passed、0 failed（含权限收敛与形状锁；clippy 修复后已复跑） |
| 后端 `cargo test --lib handler::health_probes::` | 13 passed、0 failed（含新增探针告警脱敏形状锁） |
| 后端 `cargo test --lib handler::api_contract_guard::` | 24 passed、0 failed |
| 后端 `cargo test --lib handler::fail_closed_guard::` | 11 passed、0 failed |
| 后端 `cargo fmt -- --check` | FMT_CHECK_EXIT=0 |
| 后端 `cargo clippy --all-targets -- -D warnings` | CLIPPY_EXIT=0，零 warning（首次发现 `file_name_of(&file_path)` needless_borrow，已改并复跑通过） |
| 后端 `cargo doc --no-deps` | DOC_EXIT=0，零 warning |

## 5. 同类横向检索

| 维度 | 检索键 | 命中与判定 |
| --- | --- | --- |
| `exists()` 前置判断 | `if !.*\\.exists\\(\\)` / `\\.exists\\(\\)\\s*\\{`（`stepby-axum/src` 生产） | 请求读列链路命中 `storage/local.rs` 2 处、`monitor_log_handler.rs` 1 处、`sys_backup_service.rs` 1 处，已全部删除并改直接 IO 分流/无条件幂等助手；余下命中为 `config/settings.rs` 启动引导密钥与 `initialize/tenant.rs` 启动迁移（单线程启动期），以及 `outbound_metrics_guard.rs`/`sys_alert_service.rs` 测试夹具，不属请求并发路径 |
| canonicalize→remove 窗口 | `delete_upload_file` 函数体 + `remove_file(&canonical_path)` | `common/upload.rs` 唯一命中已改 NotFound 幂等；`storage/local.rs::delete` 复用它后自动继承幂等，无第二套删除实现 |
| 目录列表/尾部读取 | `read_dir(`（`storage/local.rs`、`monitor_log_handler.rs`、`common/log_file.rs`） | 三处生产 `read_dir` 均已显式处理 NotFound（存储/日志列表按空集、日志清理按空统计）；`common/log_file.rs` 已有 NotFound 分支无需改语义，仅补脱敏 |
| 生产日志绝对路径 | `.display()` / `path = %` / `dir = %`（`storage/local.rs`、`monitor_log_handler.rs`、`log_file.rs`、`sys_backup_service.rs`、`health_probes.rs` 生产视图） | 5 个文件生产段 `.display()` 全部清零；日志/错误统一走 `common::redact::file_name_of` 与 `fold_abs_paths`，复用既有单源（无新增第二份正则/截断工具）；`health_probes.rs` 响应 detail 既有脱敏保持不变 |
| 私有目录权限收紧 | `ensure_private_dir` 全仓调用方 | 仅 `sys_backup_service::ensure_backup_dir` 与 `atomic_write` 自身测试两处；前者已改为无条件调用并抽 `ensure_backup_dir_at` 真目录回归；全仓无其它 `if !...exists()` 包裹权限助手的写法 |
| 上传删除调用方 | `delete_upload_file(` 全仓调用 | `storage/local.rs::delete`、头像/附件清理等既有调用方均受益于同一函数内 NotFound 幂等；未发现绕过该函数的裸 `remove_file` 删除用户上传路径 |

## 6. 已知边界

- 本机为 Windows 宿主，`b589_ensure_backup_dir_at_creates_and_tightens_existing_dir` 的 `#[cfg(unix)]` 0755→0700 断言块未在 Windows 实际执行；该分支直接调用既有 `common::atomic_write::ensure_private_dir`（其 Unix 0700 幂等收紧由既有 `private_files_get_owner_only_mode` 测试覆盖），Windows 上已验证创建与重复调用幂等。
- 本批未改动前端文件与接口协议，前端 HEAD 维持 `3593ab3367d6d661bc7050706eac8f44a63b6433`；未执行依赖本机 Redis 6379 的 HTTP/集群集成用例（沿用已知环境边界）。
- 测试均为真实文件系统/真实目录行为回归与形状锁，未使用 mock、占位或假功能。
- `config/settings.rs` 启动引导密钥读取与 `initialize/tenant.rs` 启动存量迁移仍有 `exists()` 前置判断；二者只在进程启动/迁移单线程阶段执行且不在请求并发路径，本批不动其启动语义，留作后续若迁移并发化时同口径收口。

## 7. 提交、悬挂提交与 graphify

- 起点基线三仓 clean：根 `bfd58da3cb29990058fa7a1445a5d02a595430b5`、后端 `8c3583473ef100e683c5e3da96fbfc0137e9ecf6`、前端 `3593ab3367d6d661bc7050706eac8f44a63b6433`。
- 后端提交 `07ebeffe0dc00dd8b981b2ec9ee6218dec7c461a` `fix(backend,b589): make file IO idempotent and sanitize path logs`（6 文件 +412/−76）。
- 根仓首提交 `0c463a7df8377ba3a6c8d000ee7131dbb6abc00f` `docs(quality,b589): record file IO and path redaction governance batch`（3 文件 +125/−1，含 CHANGELOG、台账与后端 gitlink 更新至 `07ebeffe0dc00dd8b981b2ec9ee6218dec7c461a`）。
- 收尾复跑在追加本段形成的未提交 .md 差异上执行，使 `docdelta` 有真实判据对象。

### 收尾记录

- 后端修复提交 `07ebeffe0dc00dd8b981b2ec9ee6218dec7c461a` 与根仓首提交 `0c463a7df8377ba3a6c8d000ee7131dbb6abc00f` 已落库；收尾复跑在追加本段形成的未提交 .md 差异上执行，使 `docdelta` 有真实判据对象。
- `python scripts/run-gates.py --only doc --log _b589_docgate.log`：**PASS 7 / FAIL 0 / UNRUN 0（282s）**；`docgate` 270.6s、`dupdoc` 1.5s、`docdeltasynth` 7.2s、`docdelta` 0.5s、`metricsdoc` 0.7s、`docnumsynth` 1.6s、`docnum` 0.2s；`docdelta` 采集面为 1 份未提交 .md（新增 6 行 / 删除 0 行），R1 缺失标题 0 处、R2 无出处抄本 0 处。
- `graphify update .`：EXIT=0；增量重提取 20/2790 文件，AST 缓存 0/52（52 全量提取），重建后 46747 nodes / 96872 edges / 1684 communities，375 保存标签保留、按 hub 重命名 282 个社区，curated graph 已备份到 `2026-12-17/`；2 个 `.sql` 因未安装 `tree_sitter_sql` 未入图（既有依赖告警）。
- 悬挂审计：初始运行 EXIT=0，三仓不可达提交根仓 11 / 后端 6 / 前端 26 共 43 枚均在既有基线内；归档引用 `refs/archive/lint-staged-backups` 覆盖 archived 段登记的 376 枚逐枚 `rev-list` 核对通过。本批未改前端文件、无新 lint-staged 备份，基线 JSON 无需变更。
- 11 项手工守卫复跑：`md_table_guard.py`、`doc_heading_guard.py`、`doc_entry_glue_scan.py --gate`、`doc_dup_guard.py --gate`、`md_surface.py --consistency`、`doc_delta_guard.py`、`doc_baseline_check.py --gate`、`n_claim_check.py`、`doc_num_guard.py`、`n_ref_check.py --gate`、`eol_discipline.py` 均 EXIT=0。
- 收尾提交前状态：后端工作树 clean（HEAD `07ebeffe0dc00dd8b981b2ec9ee6218dec7c461a`）、前端 clean（HEAD `3593ab3367d6d661bc7050706eac8f44a63b6433`）；根仓待提交本台账收尾记录，根仓 gitlink 已指向后端 `07ebeffe0dc00dd8b981b2ec9ee6218dec7c461a`、前端 `3593ab3367d6d661bc7050706eac8f44a63b6433`。

## 8. 文件清单

- 修改：`stepby-axum/src/common/log_file.rs`
- 修改：`stepby-axum/src/common/upload.rs`
- 修改：`stepby-axum/src/handler/health_probes.rs`
- 修改：`stepby-axum/src/handler/monitor_log_handler.rs`
- 修改：`stepby-axum/src/service/sys_backup_service.rs`
- 修改：`stepby-axum/src/storage/local.rs`
- 新增：`docs/optimization/quality-batch-589-2026-12-17.md`
- 修改：`CHANGELOG.md`