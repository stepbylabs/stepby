# 质量批次 b525 — 脱敏短值边界、上传限长精确边界、原子写并发与既有权限、邮箱控制符与 SQL 占位符解析

- 日期：2026-12-16
- 起点：根 `b7fd1e1e` / 前端 `5e61ae7b` / 后端 `48198c9b`（三仓 clean）
- 性质：脱敏短值等长边界零掩码/明文回显；上传流式限长恰好超 1 字节漏过；流式私有文件覆盖既有 0644 文件权限未收敛；Windows 并发原子写 rename 瞬时 AccessDenied（既有并发用例偶发失败）；严版邮箱放行控制字符；Postgres 占位符改写误改注释/双引号标识符内 `?`

## 1. 扫描取证

本轮继续扫描后端 `common`、`utils`、`service`、`ai`、`handler` 与前端 `utils`、`composables`，复核既有测试与守卫，并对已定案候选做反证复测：

| 扫描面 | 结果 | 判定 |
| ---------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------ | ------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `utils/masking.rs::log_mask_phone` 与 `log_mask_bankcard` | 手机号阈值为 `chars.len() < 7`，恰好 7 位走“前 3 后 4”输出 `123****4567`，完整原值逐字符保留；银行卡阈值为 `< 8`，恰好 8 位时中间 `*` 数量为 0，直接原样返回 8 位卡号 | 确认真实缺陷；日志脱敏等长边界零掩码，属脱敏失效 |
| `service/upload_config_service.rs::mask_keep` 与 `ai/config_service.rs::masked` | 同类凭据短值边界：上传 AK/SK 7/8 位按前 2 后 2 暴露 4/7 至 4/8；AI `api_key` 用 `mask_keep(3, 4)`，8 位 key 输出 `123*5678` 暴露 7/8 | 确认真实缺陷（与 b149 `encrypted_value` 的 ≤8 整值掩码口径同族遗漏） |
| `common/upload.rs::read_field_limited` | 剩余额度初始化为 `max_size + 1`，且仅在 chunk 长度大于剩余时拒绝；当总量恰好为 `max_size + 1` 时恰好耗尽额度并正常返回，未按自述在超过 `max_size` 时中止 | 确认真实缺陷（限长 off-by-one；虽然多个调用方会在下游二次校验，但共享函数契约已被破坏，用户导入路径直接消费返回值） |
| `common/atomic_write.rs::create_private_file` | Unix 使用 `OpenOptions::mode(0600)` 只对新建 inode 生效；目标路径已有 0644 旧文件时直接打开沿用旧权限，与函数“返回已按 0600 打开句柄”的承诺不符 | 确认真实缺陷（流式备份/还原临时明文写在覆盖残留文件时权限不收敛） |
| `common/atomic_write.rs::write_atomic_sync` | Windows 下并发 `MoveFileEx(REPLACE_EXISTING)` 替换同一目标偶发返回系统错误 5（拒绝访问）；既有并发用例在 6 线程/8 线程压力下稳定复现失败 | 确认真实缺陷（既有偶发失败，本轮已复现并修复） |
| `common/contact.rs::is_valid_email` | 只拒绝 `char::is_whitespace()`；NUL/BEL/DEL 等 ASCII 控制字符不是空白，`a\0b@example.com` 等可通过严版校验并落库 | 确认真实缺陷（与 `garde(email)` 及 HTML5 口径漂移） |
| `common/sql_dialect.rs::to_pg_placeholders` | 只跳过单引号字面量；行注释 `--`、块注释 `/* */`、双引号标识符内出现 `?` 会被当作占位符改写并递增 `$n`，导致后续真实占位符序号错位 | 确认真实缺陷（共享占位符改写器，影响所有 Postgres 查询构造） |
| `utils/dns_txt.rs::normalize_resolver`（候选复核） | 裸 IPv6 生成 `::1:53` / `2001:db8::1:53`；b520 已用 `ToSocketAddrs` 证实 Rust 将其解析为 `[::1]:53` / `[2001:db8::1]:53`，本轮复测一致 | 非缺陷，维持 b520 决定不改，避免为形态改写既有锁定输出 |
| `utils/password.rs::password_strength_score`（候选复核） | 按字节计长；常量注释明确写明“按 bytes 而非 chars，安全侧不收紧”，且仅测试/初始化使用 | 非缺陷，维持既有约定不改 |
| 前端 `utils` / `composables` 候选 | 已发现项均有既有测试或跨仓守卫钉住；本轮无前端契约变化 | 前端本轮零改动 |

## 2. 缺陷取证

- 日志脱敏：`log_mask_phone("1234567")` 拼接 `head="123"`、`****`、`tail="4567"`，结果包含完整原手机号 `1234567` 的全部字符；`log_mask_bankcard("12345678")` 中 `chars.len() - 8 == 0`，`repeat(0)` 为空，输出仍是 `12345678`。两者都是“边界处没有字符进入掩码”的脱敏失效，且 `oper_log.rs` 通过别名直接消费。
- 凭据掩码：`upload_config_service::mask_keep` 在 7 位输入输出 `ab****cd`（4/7 明文可见）；`ai::config_service::masked` 对 `api_key` 调通用 `masking::mask_keep(3, 4)`，该底座只保证 `总长 > 7` 时有至少 1 位星号，8 位 key 输出 `123*5678`（7/8 明文可见）。应遵循 b149 已验证的“可见位数不得大于隐藏位数”凭据边界。
- 上传限长：原代码在循环中仅在 `chunk_len > remaining` 时返回 413；`remaining` 初值 `max_size + 1`，总量恰好 `max_size + 1` 最后一块 `chunk_len == remaining` 被接受并扣除到 0，随后循环结束返回 `Ok`。另一条方向是 `remaining = max_size`，任何超过上限的下一块都会使 `chunk_len > remaining` 成立。
- 私有文件权限：`create_private_file` 使用 `open(path, O_CREAT|O_TRUNC, 0o600)`；POSIX 的 `mode` 仅在新建文件时生效。已有 0644 的 `out` 或 `file_path`（例如上次失败残留/重试复用路径）会被截断后继续以 0644 写全库明文。调用点 `sys_backup_service` 两处均需权限承诺成立。
- Windows 原子写竞争：`write_atomic_sync` 先写独立临时文件再 `rename(tmp, path)`；Windows `MoveFileExW(MOVEFILE_REPLACE_EXISTING)` 在另一线程同时替换同目标时会瞬时返回 `ERROR_ACCESS_DENIED(5)`，原实现对任何 rename 错误直接删除临时文件并返回失败。既有 `concurrent_writes_keep_payload_atomic_and_leak_no_temp_files` 可通过单跑，但连续压测第 2 次即复现 `Os { code: 5, kind: PermissionDenied }`。
- 邮箱控制字符：`is_valid_email` 旧判据只拦 `is_whitespace`；Unicode 空白包含换行/制表，但 NUL、BEL、DEL 等 C0/C1 控制符不是空白，会通过结构检查并进入账号/联系邮箱字段。
- SQL 占位符：旧扫描器只维护 `in_literal` 一个布尔，遇到 `-- 注释?`、`/* 注释? */`、`"列?名"` 会把问号改写为 `$1`，真实 `WHERE id = ?` 随后变成 `$2`，导致 Postgres 绑定参数个数或序号对不上。

## 3. 方案比较

| 方案 | 做法 | 结论 |
| -------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------ | ------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| A. 日志脱敏按保留位数之和 fail-closed | 手机号 `chars.len() <= 7`、银行卡 `chars.len() <= 8` 整值返回 `***`；正常 11 位/16+ 位输出形态不变 | **采用**：恰好等长时原形态无任何字符被替换，必须整值掩码；既有 `oper_log` 正常样本不受影响 |
| B. 凭据短值按“隐藏位数不少于可见位数”收敛 | 上传配置保留本地固定 4 星形态，阈值从 ≤6 调到 ≤8 整值掩码；AI key 保留前 3 后 4 形态，但总长不足 14 整值同长星号；长 key 形态不变 | **采用**：与 b149 `encrypted_value` 已定口径一致；不把两种原本刻意的显示形态强行合并，避免 UI 形态变化过大 |
| C. 上传限长去掉 `+1` 哨兵 | `remaining = max_size`，循环内 `chunk_len > remaining` 即 413；恰好等于 `max_size` 接收，恰好 `max_size + 1` 拒绝 | **采用**：chunk 是整块判断，不需要多留 1 字节缓冲；既保留原 413 错误路径也修正精确边界 |
| D. 私有流式句柄打开后显式收敛权限 | Unix 分支打开后调用 `file.set_permissions(0600)`（fchmod），再返回句柄；保留 Windows 无 POSIX 位的原行为 | **采用**：按句柄收敛无路径二次查找竞态；新建与覆盖旧文件两条路径统一满足 0600 |
| E. Windows 原子写 rename 有界重试 | 仅当原始系统错误为 5 或 32 且目标不是目录时，最多 64 次、每次间隔 1ms 重试同一临时文件；耗尽或确定性错误立即清理临时文件并返回 | **采用**：覆盖并发替换竞争窗口，避免把权限/目标为目录/跨挂载点错误误判为可重试；重试不改变原子替换语义 |
| F. 严版邮箱增加控制字符拒绝 | 在空白预检处合并空白与控制字符两判据，保持多 `@`、点规则与既有合法样本不变 | **采用**：最小口径补齐；通知收件邮箱宽松版仍与前端镜像绑定，不在本轮改动范围 |
| G. Postgres 占位符扫描器补词法状态 | 状态区分普通、单引号、双引号、行注释、块注释（支持嵌套与 `''`/`""` 转义）；引号/注释内原样输出且不递增序号 | **采用**：修复注释与双引号标识符内问号导致的参数错位；dollar-quoted 与 PG jsonb 操作符维持既有 pinned 限制 |
| H. 仅放宽既有测试断言或删除并发用例 | 接受 Windows 偶发 rename 失败；保留旧脱敏输出 | 不采用：掩盖真实脱敏失效与生产并发写失败，违背质量批次要求 |

## 4. 落地

### F1 日志脱敏边界（`utils/masking.rs`）

- `log_mask_phone` 阈值改为 `chars.len() <= 7` 整值 `***`；`log_mask_bankcard` 阈值改为 `chars.len() <= 8` 整值 `***`，函数注释写明“保留串不得包含完整原值”。
- 单测补充恰好 7 位手机号返回 `***`、8 位手机号首次恢复常规形态；恰好 8 位银行卡返回 `***`、9 位输出 `1234*6789`。
- 模块内分层说明与日志口径小节标题同步注明 b525 短串边界 fail-closed 收紧。

### F2 凭据短值掩码（`service/upload_config_service.rs`、`ai/config_service.rs`）

- `upload_config_service::mask_keep` 阈值 `<= 6` 改为 `<= 8`，保留 7/8 位 AK/SK 整值等长星号，9 位起仍保持前 2 后 2 固定 4 星；新增 `credential_mask_short_values_fail_closed` 单测覆盖空串、3/7/8/9 位与 `stored-sk`。
- `ai/config_service.rs` 抽出 `mask_api_key`：先 trim 计字符数，空串返回空，长度 `< 14` 返回同长 `*`（可见 7 位前 3 后 4 会超过隐藏位数），长度 ≥14 委托 `masking::mask_keep(3, 4)`；`masked()` 改用该函数，新增 `api_key_mask_hides_short_keys_and_keeps_long_shape` 单测覆盖 8/13/14 位与长 key 中段不泄漏。

### F3 上传流式限长精确边界（`common/upload.rs`）

- `read_field_limited` 初始化改为 `remaining = max_size as u64`，删除不必要的 `saturating_add(1)`；循环内保持 `chunk_len > remaining` 返回 413，通过后 `remaining -= chunk_len`。
- 新增 `read_field_limited_enforces_exact_limit_boundary`：恰好 10 字节在 `max_size=10` 时返回原始字节，恰好 11 字节必须返回 413。

### F4 原子写既有权限与 Windows 并发 rename 重试（`common/atomic_write.rs`）

- `create_private_file` Unix 分支在 `OpenOptions.mode(0600)` 打开后增加 `file.set_permissions(Permissions::from_mode(0600))`；新增 `#[cfg(unix)]` 单测 `create_private_file_converges_existing_loose_mode` 预置 0644 旧文件验证收敛到 0600，并验证新建文件为 0600（Windows 宿主编译时该 Unix 断言跳过）。
- `write_atomic_sync` 增加 rename 有界重试：`RENAME_RETRY_LIMIT = 64`，`is_transient_rename_conflict` 仅在 Windows 原始系统错误 5/32 为真；目标为目录时不重试；重试耗尽或确定性失败都删除临时文件后返回错误；模块头补充说明。既有 `common::atomic_write` 8 tests 通过，并以直接可执行压力循环验证并发用例 40/40 通过。

### F5 严版邮箱控制字符（`common/contact.rs`）

- `is_valid_email` 空白检查合并 `is_control()`，函数注释与模块说明更新 b525 依据。
- `account_email_is_strict` 单测增加 NUL、BEL、DEL 在 local 与 domain 的反证样本，既有合法样本与多 `@`/点规则断言保持通过。

### F6 Postgres 占位符词法扫描（`common/sql_dialect.rs`）

- `to_pg_placeholders` 改为 `Mode::{Normal, SingleQuote, DoubleQuote, LineComment, BlockComment}` 状态机：单引号 `''` 与双引号 `""` 转义留在对应区段，行注释到换行结束，块注释支持嵌套深度；仅 `Normal` 状态下的 `?` 改写为 `$n`。
- 模块文档说明覆盖面，并通过新增 `keeps_question_marks_inside_comments_and_quoted_identifiers` 覆盖行注释、嵌套块注释、双引号标识符与未闭合块注释；真实 PG 占位符从 `$1`/`$2` 连续递增，不受注释中问号干扰。

### F7 判据与验证口径

- 后端变化面与直接调用方共 11 组定向过滤 **109 tests passed**（`common::contact::tests` 11、`utils::masking` 26、`common::upload::tests` 29、`common::sql_dialect` 8、`common::atomic_write` 8、`handler::contact_format_guard` 5、`middleware::oper_log::tests::test_mask` 8、`service::sys_user_service::tests::validate_import_row_accepts_valid_and_rejects_bad_phone_email` 1、`service::sys_backup_service::backup_restore_contract_tests::backup_writes_all_go_through_private_file_writer` 1、`service::upload_config_service` 9、`ai::config_service` 3）。
- `common::atomic_write::tests::concurrent_writes_keep_payload_atomic_and_leak_no_temp_files` 额外 40 次直接可执行压力循环 40/40 通过。
- `cargo fmt -- --check`、`cargo check --lib`、`cargo clippy --lib -- -D warnings` 全 PASS 且零 warning。本轮未改前端，前端按零改动处理；全量测试按“每十轮一次”约定本轮不跑。

## 5. 验证

| 命令 | 结果 |
| --------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------- |
| 后端 `cargo fmt -- --check` | PASS |
| 后端 `cargo check --lib` | PASS；0 warning / 0 error |
| 后端 `cargo clippy --lib -- -D warnings` | PASS；0 warning / 0 error |
| 后端 `cargo test --lib common::contact::tests` | **11 tests passed** |
| 后端 `cargo test --lib utils::masking` | **26 tests passed** |
| 后端 `cargo test --lib common::upload::tests` | **29 tests passed** |
| 后端 `cargo test --lib common::sql_dialect` | **8 tests passed** |
| 后端 `cargo test --lib common::atomic_write` | **8 tests passed**（Windows 宿主；Unix 专属时序断言仅编译） |
| 后端 `cargo test --lib handler::contact_format_guard` | **5 tests passed** |
| 后端 `cargo test --lib middleware::oper_log::tests::test_mask` | **8 tests passed** |
| 后端 `cargo test --lib service::sys_user_service::tests::validate_import_row_accepts_valid_and_rejects_bad_phone_email` | **1 test passed** |
| 后端 `cargo test --lib service::sys_backup_service::backup_restore_contract_tests::backup_writes_all_go_through_private_file_writer` | **1 test passed** |
| 后端 `cargo test --lib service::upload_config_service` | **9 tests passed** |
| 后端 `cargo test --lib ai::config_service` | **3 tests passed** |
| 并发原子写压力循环 | **40/40 passed** |
| 后端测试日志 `_b525_*.log` | 未见 warning 或 error |
| 文档门禁 | 写文档后执行 `python scripts\run-gates.py --only doc` 与 11 把手工文档守卫，结果见 §8 |
| 全量测试 | 按“每十轮一次”约定本轮仅跑变化面与影响面，未跑全量 |

## 6. 同类横向检索

| 维度 | 检索键 | 命中与判定 |
| -------------------- | ---------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| 脱敏短值边界 | `mask_keep`、`mask_phone`、`log_mask_`、`masked()` | 日志手机号/银行卡已修；业务展示 `mask_phone` 的 3 位 `1*3` 与 `mask_email` 首字符保留有既有测试锁定，保持原契约；`encrypted_value` 已是 ≤8 整值掩码；`upload_config_service` 与 `ai::config_service` 两处凭据调用已收口，`masking::mask_keep` 不再被凭据场景直接裸用 |
| 上传与请求体限长 | `read_field_limited`、`save_upload_bytes`、`remaining` | 统一函数修复后，common/file/avatar/user-import/chunk 五个调用方同享精确边界；`save_upload_bytes` 的 `bytes.len() > max_size` 二次校验仍在，未发现其他 `max_size + 1` 限长写法 |
| 原子写入与私有权限 | `write_atomic_sync`、`write_atomic_private`、`create_private_file`、`std::fs::rename` | Windows 下公有/私有原子写均回调 `write_atomic_sync`，同享 rename 重试；Unix 异步临时文件使用 `create_new` 新 inode 无需收敛既有 mode；`create_private_file` 两处调用方均由统一打开函数保证 0600 |
| 邮箱校验 | `is_valid_email`、`is_control`、`is_valid_recipient_email` | 严版单源仅在 `common/contact.rs`，用户导入/联系邮箱共享修复；通知收件邮箱宽松版与前端镜像守卫仍是独立既定契约，未改且 `contact_format_guard` 通过 |
| SQL 方言改写 | `to_pg_placeholders`、`stmt_vec`、`stmt` | 所有 Postgres 参数化构造均经同一 `to_pg_placeholders`；无第二套扫描实现；单测覆盖字面量、双引号标识符、行/嵌套块注释与既有 pinned 操作符限制 |
| 前端候选复核 | `utils`、`composables` | 本轮无前端契约变化、零改动；无 lint-staged 备份与构建影响 |

## 7. 已知边界

- 日志脱敏固定星号形态对正常长度保持不变；仅手机号恰好 7 位、银行卡恰好 8 位及更短值由旧输出改为整值 `***`，此前这类值并未真正隐藏原字符。
- AI `api_key` 总长不足 14 时整值同长星号，管理页不再展示前后各 3/4 字符；真实 API key 通常远长于该阈值，短测试 key 选择 fail-closed。
- 上传 `read_field_limited` 现在严格拒绝恰好 `max_size + 1` 字节；等于 `max_size` 的上传保持成功。
- `create_private_file` 权限收敛在 Unix 生效；Windows 无 POSIX 权限位沿用系统 ACL，且本轮宿主为 Windows，Unix 专属权限测试仅编译未在 Linux 执行。
- Windows rename 重试仅针对系统错误 5/32 且目标不是目录，最多 64 次、每次 1ms；若外部长期占用目标超过窗口仍会失败并清理临时文件，保持原错误返回语义。
- Postgres 占位符扫描覆盖单/双引号、行注释与嵌套块注释；dollar-quoted 字符串、`E'...'` 反斜杠转义字符串及 PG jsonb `?`/`?|`/`?&` 操作符仍不在猜测范围，出现即应在 SQL 写法层规避。
- 按约定本轮不跑全量测试套件；前端无改动，未重复执行前端构建与性能预算。

## 8. 提交、悬挂提交与 graphify

- 后端代码提交：`d909994d92f9bfcfaea201bba1033a47fae8a32f` `fix(backend,b525): harden masking/upload/email boundaries and atomic writes`（7 文件，+277/−48）；后端树 `487414e3487500df9481e8ce02274820c3b0efc6`。
- 前端提交：本轮前端零改动，沿用起点 `5e61ae7b96e49d553dbb5334b44f65586cc8dca5`，未触发 lint-staged 备份，无新增悬挂。
- 文档门禁：写文档后执行 `python scripts\run-gates.py --only doc` 首跑 **7 把全 PASS**（docgate 3.3s、dupdoc 0.7s、docdeltasynth 8.2s、docdelta 0.6s、metricsdoc 0.6s、docnumsynth 1.7s、docnum 0.2s，共 15s），11 把手工文档守卫（md_table_guard、doc_heading_guard、doc_entry_glue_scan --gate、doc_dup_guard --gate、md_surface --consistency、doc_delta_guard、doc_baseline_check --gate、n_claim_check、doc_num_guard、n_ref_check --gate、eol_discipline）全部 **EXIT=0**；回填本段后复跑仍 **7/7 PASS** 且 11 把守卫全部 **EXIT=0**。
- 根仓文档首次提交：`c3028def59a5d680bd54620e62d4a4bae6b640bc` `fix(b525): harden masking/upload/atomic boundaries and document batch`（本台账 + `CHANGELOG.md` + 后端子模块指针 `d909994d`，3 文件 +168/−1，树 `8fc3f423266ea279741369bc76822c42d3c342d5`）；本段实测值回填后再做一次根仓文档提交。
- graphify：根仓首次提交后执行 `graphify update .`，增量重提取 **20/2716** 个扫描文件（AST 缓存 0/55），重建 **44975 nodes / 94328 edges / 1703 communities**（b524 为 44945 / 94296 / 1664）；428 个已保存标签，263 个社区按 hub 重命名；warning 为 55 个无受支持扩展名文件跳过、2 个 `.sql` 缺 `tree_sitter_sql`；`graphify-out/graph.json` **50,096,655 bytes**，产物被 `.gitignore` 忽略，不入库。
- 只读悬挂审计：`python scripts\dangling_audit.py` 在提交后复核，输出根仓 **11**、前端 **26**、后端 **4**，合计 **41 枚**；归档引用 `refs/archive/lint-staged-backups` 逐枚覆盖 archived 段登记的 **345 枚**；baseline 已存在且无新增不可达提交，无需 `--update-baseline`，审计绿灯；回填提交后终态复核仍为 41 枚、baseline 未改。

## 9. 文件清单

- 修改：`stepby-axum/src/utils/masking.rs`
- 修改：`stepby-axum/src/service/upload_config_service.rs`
- 修改：`stepby-axum/src/ai/config_service.rs`
- 修改：`stepby-axum/src/common/upload.rs`
- 修改：`stepby-axum/src/common/atomic_write.rs`
- 修改：`stepby-axum/src/common/contact.rs`
- 修改：`stepby-axum/src/common/sql_dialect.rs`
- 新增：`docs/optimization/quality-batch-525-2026-12-16.md`
- 修改：`CHANGELOG.md`