# 质量批次 b526 — 数据集 SQL 函数内子查询绕过、SSRF 精确网段、出站失败脱敏、UNC 路径折叠与过期 URL 守卫

- 日期：2026-12-16
- 起点：根 `761aef03` / 前端 `5e61ae7b` / 后端 `d909994d`（三仓 clean）
- 性质：租户数据集模板可用函数括号藏 `SELECT`/`TABLE` 绕过关系解析与租户过滤（P1）；SSRF 保留网段判定误封相邻公网网段；出站响应体读失败日志/哨兵绕过脱敏；Windows UNC 共享路径未折叠；b524 遗留 `url_format_guard` 形状锁红灯

## 1. 扫描取证

本轮扫描后端 `common`、`utils`、`ai` 与前端 `utils`，并复核 b524 变更后的守卫与既有测试：

| 扫描面 | 结果 | 判定 |
| ---------------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `common/dataset_sql.rs::validate_select_template` 与 `validate_parens` | 括号策略只回看 `(` 紧邻前导词并按黑名单放行；`ARRAY(SELECT user_name FROM sys_user)` 的前导词是 `ARRAY`，不在 `PAREN_INTRODUCERS` 内，校验通过 | 确认真实缺陷（P1，安全）：`dataset_scope::tokenize` 会跳过括号内全部 token，关系解析为空后租户数据源谓词零命中仍全通过，形成跨租户读取 |
| 同上，`ARRAY(TABLE sys_user)` | PG 表表达式不含 `SELECT` 字样，且 `TABLE` 不在括号前导词黑名单；括号内 `TABLE sys_user` 同样被 `dataset_scope` 跳过 | 确认真实缺陷（P1，同族绕过）；单判 `SELECT` 计数不足以覆盖，需同时拦截括号内 `TABLE` 表表达式 |
| 同上，引号标识符内括号 | `validate_parens` 只看裸字节，`SELECT 1 AS \"a(b)\"` 中标识符内 `(` 被当语法括号，报“左括号未闭合” | 确认真实缺陷（P2，误拒合法模板）；与子查询绕过同一扫描器，一并改为引号感知 |
| `common/ssrf.rs::is_blocked_ipv4` | 注释写 `192.0.0.0/24` 实际判 `a == 192 && b == 0`（封了 /16）；写 `192.0.2.0/24` 实际判 `a == 192 && b == 2`（整段写错第三段）；写 `198.51.100.0/24` 实际判 `a == 198 && b == 51`（封了 /16） | 确认真实缺陷（P2，功能/可用性）：`192.2.x`、`192.0.1.x`、`198.51.0.x` 等正常公网目标在 HTTP 调试器/出站校验被误拒 |
| `common/outbound_error_body.rs::unreadable_sentinel` 与 `read_error_body` | 成功读取的响应体经过 `mask_and_clip`（路径折叠 + 查询脱敏 + JSON 脱敏），但读取失败分支把 `e.to_string()` 直接写日志并拼进哨兵 | 确认真实缺陷（P1，C.9 脱敏旁路）：`reqwest::Error` 可能回显带凭据的 URL，IO 错误可能带部署路径，失败路径泄露面比摘要更宽 |
| `common/redact.rs::fold_abs_paths` | 仅覆盖盘符路径与 POSIX 已知根；WebDAV、SMB 网络盘部署的错误日志里 `\\\\server\\share\\...` 原样保留 | 确认真实缺陷（P2，目录结构泄露）：Windows UNC 绝对路径未纳入同一折叠器，`contains_abs_path` 同源漏报 |
| `handler/url_format_guard.rs::url_gate_definition_is_alive_with_its_criteria` | 仍钉旧实现字样 `starts_with(\"http://\")`、`starts_with(\"https://\")`、`Url::parse`；b524 已把 `validate_provider_urls` 收口到 `common::url_check::is_http_url` | 确认真实缺陷（P1，既有红灯）：该守卫测试直接失败，说明 b524 改闸后未同步形状锁；已与源码口径对齐 |
| `common/dataset_scope.rs` 影响复核 | `tokenize` 在 `depth > 0` 时整体跳过，确认租户模板顶层关系来自深度 0；修复点必须在模板校验侧 fail-closed，scope 层未单独改 | 已确认调用链与修复落点；`report_dataset_service` 保存与执行均调用 `validate_select_template` |
| `utils/crypto.rs`、`utils/tree.rs`、`utils/sanitize.rs`、`utils/text_norm.rs`、`common/excel.rs`、`common/image.rs`、`common/http_download.rs` 等 | 逐项复核边界与既有测试 | 未发现新的确定缺陷；不改动既有契约 |
| 前端 `utils/csv.ts`、`printTable.ts`、`clipboard.ts`、`saveBlob.ts`、`saveHttpBlob.ts`、`blobRequest.ts`、`telemetrySanitize.ts` | 与后端脱敏/CSV/下载口径交叉核对 | 本轮无前端契约变化，零改动 |

## 2. 缺陷取证

- 数据集模板子查询绕过：`validate_parens` 只对 `(` 前一个词查 `PAREN_INTRODUCERS`；`SELECT ARRAY(SELECT user_name FROM sys_user)` 中 `ARRAY` 不是保留字，括号校验通过，关键字黑名单也不含内层 `SELECT`。`dataset_scope::tokenize` 遇到 `(` 后 `depth += 1` 并跳过全部内层 token，最终 `relations` 为空；`analyze` 对空关系没有可挂谓词的目标，租户隔离校验通过，实际 SQL 却从 `sys_user` 全表取数。若内层用 `TABLE sys_user`，连 `SELECT` 字样都没有。
- 引号标识符误拒：`validate_parens` 逐字节只看 `(` 与 `)`，不区分 `"a(b)"` 这类 SQL 标识符；合法别名/列名会触发括号不平衡错误。修子查询扫描时需要同等跳过单引号、双引号和反引号段（含双写转义）。
- SSRF 网段错位：三个保留段的注释与判据不一致：`192.0.0.0/24` 与 `198.51.100.0/24` 退化成 /16，`192.0.2.0/24` 写成 `b == 2` 而非 `b == 0 && o[2] == 2`。结果 `validate_url(\"http://192.2.0.1\")`、`http://192.0.1.1`、`http://198.51.0.1` 被拒，属于过度拦截而非漏拦，但会破坏 HTTP 调试器与出站目标可用性。
- 出站读失败脱敏旁路：`read_error_body` 处理 `Err(e)` 时直接 `tracing::warn!(... {e})`，并调用 `unreadable_sentinel(&e.to_string())`；后者只截断不脱敏。`reqwest::Error` 在连接失败时可能带 URL（含查询串 token/code），也许多行；应复用 C.9 的路径折叠 + 查询值遮蔽 + 单行化后再截断。
- UNC 路径：`ABS_PATH_RE` 只有 `^|空白 + POSIX` 与 `盘符:` 两条分支；`\\\\fileserver\\stepby\\backups\\2026.db` 两条都不命中，`fold_abs_paths` 原样返回，`contains_abs_path` 也返回 false。
- 过期守卫：b524 已删除 `validate_provider_urls` 的手写 scheme 判断并改为 `url_check::is_http_url(value)`，但 `url_format_guard` 仍要求函数体含 `starts_with(\"http://\")` 与 `Url::parse`，测试红灯并非本轮改动引入，按“既有问题一并修复”处理。

## 3. 方案比较

| 方案 | 做法 | 结论 |
| -------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| A. 仅扩充 `PAREN_INTRODUCERS` | 把 `ARRAY`、`ROW`、`JSON_AGG` 等函数名逐一列入黑名单 | 不采用：函数名与保留字不同、无界且可被新函数/表表达式绕过；与 `ai::sql_guard` 单 SELECT 策略不一致 |
| B. 句式计数 + 括号深度词法扫描（采用） | `stripped` 字符串上提取“大写词 + 括号深度”，跳过引号段（单/双/反引号及双写转义）；要求全句 `SELECT` 恰一个，且深度大于 0 不得出现 `TABLE`；与既有黑名单括号校验叠加 | **采用**：不依赖函数名枚举，`ARRAY(SELECT ...)`、`ARRAY(TABLE ...)` 都被 fail-closed；正常 `COUNT(*)`/聚合/引号别名不受影响 |
| C. 在 `dataset_scope::tokenize` 层补括号内关系解析 | 让 scope 扫描函数括号内表引用 | 不采用：括号内子查询/表表达式语义复杂，且允许其存在本身就会破坏“顶层 AND 链”前提；在模板校验侧拒绝是更小且更安全的闭环 |
| D. SSRF 保留段改成精确四段判定（采用） | `192.0.0.0/24`、`192.0.2.0/24`、`198.51.100.0/24` 都按 `a/b/o[2]` 精确比较，补边界反证 | **采用**：与注释、IANA 特殊用途地址表一致；新增 `192.0.1.1`、`192.2.0.1`、`198.51.0.1` 放行与 TEST-NET 命中测试 |
| E. 读失败原因先脱敏再记录（采用） | 抽出 `sanitize_failure_detail`：`fold_abs_paths` → `redact_query_values` → 空白折叠单行化 → 160 字符截断；日志与 `unreadable_sentinel` 共用 | **采用**：与成功响应体摘要复用同一把脱敏尺，失败路径不再更宽；外层哨兵文案保持既有区分度 |
| F. UNC 路径加入同一正则（采用） | Windows UNC 分支 `\\\\server\\share` 及后续段与盘符/POSIX 分支并列；文档与测试同步 | **采用**：只扩展 `ABS_PATH_RE` 一处，`fold_abs_paths` 与 `contains_abs_path` 自动同源；不匹配 `https://` 与路由模板 |
| G. 删除过期守卫或只改断言为通过 | 移除 `url_gate_definition_is_alive_with_its_criteria`，或同时接受旧新两套字样 | 不采用：前者失去防闸退化能力，后者允许第二套手写 URL 判据回潮；改为钉新单一事实源并反查旧形态不得出现 |
| H. 前端同步改遥测正则 | 扩展前端路径/脱敏逻辑 | 不采用：本轮前端扫描未发现确定缺陷，跨仓契约无变化，保持前端零改动 |

## 4. 落地

### F1 数据集 SQL 子查询与引号感知括号扫描（`common/dataset_sql.rs`）

- 新增 `words_with_depth(sql)`：扫描大写词元与当前括号深度，跳过单引号、双引号、反引号段及双引号/反引号双写转义；数字 token 整体跳过避免误切词。
- `validate_select_template` 在 `validate_parens` 后新增两道 fail-closed：`SELECT` 词计数大于 1 拒绝（错误文案明确内层查询会绕过关系解析与租户过滤，建议改用 JOIN）；括号深度大于 0 出现 `TABLE` 词拒绝（拦截 `ARRAY(TABLE sys_user)` 表表达式）。
- `validate_parens` 改为带引号跳过的 while 扫描，双写引号按转义处理；保留函数调用括号白名单与 `PAREN_INTRODUCERS` 黑名单顺序，既有 `IN (SELECT)` 等测试的错误语义不变。
- 单测新增 `subqueries_hidden_in_function_parens_are_rejected`（覆盖 `ARRAY(SELECT ...)`、带别名、嵌套 `COALESCE(ARRAY(...))`、`ARRAY(TABLE ...)` 拒绝，以及字符串字面量与 `\"select\"` 反证放行）与 `quoted_identifiers_with_parens_are_not_mistaken_for_syntax`（`\"a(b)\"`、`\"a)b\"`、反引号列名、双写引号放行；真实语法括号不配对仍拒绝）。

### F2 SSRF 保留网段精确判定（`common/ssrf.rs`）

- `is_blocked_ipv4` 修正三条判据为 `192.0.0.0/24`（`a==192 && b==0 && o[2]==0`）、`192.0.2.0/24`（`a==192 && b==0 && o[2]==2`）、`198.51.100.0/24`（`a==198 && b==51 && o[2]==100`），与既有注释及 IANA 特殊用途地址一致。
- 既有 `blocked_ipv4_remaining_ranges` 扩充边界：明确断言 `192.0.1.1`、`192.0.3.1`、`192.2.0.1`、`198.51.0.1`、`198.51.99.1`、`198.51.101.1`、`203.0.112.1` 不被误封，`192.0.2.9`、`192.0.0.1/255`、`198.18/19`、`198.51.100.7`、`203.0.113.9` 仍拦截。
- `validate_url` 既有测试补 `http://192.2.0.1` 与 `http://198.51.0.1` 放行反证，确保 HTTP 调试器与出站校验回归通过。

### F3 出站读失败路径统一脱敏（`common/outbound_error_body.rs`）

- 新增私有 `sanitize_failure_detail(detail)`：依次调用 `redact::fold_abs_paths`、`redact::redact_query_values`，把空白折叠为单行，再经 `oper_log::safe_truncate` 截到 160 字符。
- `unreadable_sentinel` 改用该函数；`read_error_body` 的 `Err` 分支先构造 `sanitized` 写 warn 日志，再以原始 `detail` 交给哨兵（内部再脱敏一次，保持公开 API 对任意调用方都安全）。
- 新增 `unreadable_failure_detail_is_redacted_before_truncation`：验证 Windows 部署路径被折成 `<path>`、带 `token=secret123` 的 URL 不泄露明文、多行原因被压成单行；既有空响应体/真实服务器读取/死代码守卫测试保持通过。

### F4 UNC 共享路径折叠（`common/redact.rs`）

- 扩充 `ABS_PATH_RE` 增加 UNC 分支 `\\\\\\\\server\\\\share(\\\\...)*`，与盘符、POSIX 分支并列；`fold_abs_paths` 与 `contains_abs_path` 共用同一正则自动同源，文件头口径说明同步更新。
- `folds_windows_and_posix_absolute_paths` 新增 `\\\\fileserver\\stepby\\backups\\2026.db` 与 `\\` 两段形式 `\\\\fileserver\\share` 折叠断言。

### F5 过期 URL 形状锁同步（`handler/url_format_guard.rs`）

- `url_gate_definition_is_alive_with_its_criteria` 改为钉 b524 后的单一事实源判据：`crate::common::url_check::is_http_url(value)`、trim 回写与 `redirect_uri` 可空语义；新增反向断言，函数体不得再出现 `starts_with(\"http://\")`、`starts_with(\"https://\")`、`Url::parse` 旧手写判据。
- 文件头说明同步 b524 收口与 b526 守卫更新，避免文档与锁口径漂移。

### F6 判据与验证口径

- 后端变化面与直接调用面 **9 组定向过滤 175 tests passed**：`common::ssrf::tests` 19、`common::dataset_sql::tests` 31、`common::outbound_error_body::tests` 10、`common::redact::tests` 20、`common::dataset_scope` 15、`common::fuzz_invariants` 4、`service::report_dataset_service` 16、`handler::url_format_guard` 5、`middleware::oper_log::tests` 55。
- 额外影响面守卫 **4 组 38 tests passed**：`handler::api_contract_guard` 24、`service::sys_http_debug_service` 8、`common::upload_scan` 4、`common::webhook` 2。
- `cargo fmt -- --check`、`cargo check --lib`、`cargo clippy --lib -- -D warnings` 均 PASS 且零 warning；本轮前端零改动；全量测试按每十轮一次约定未跑。

## 5. 验证

| 命令 | 结果 |
| ------------------------------------------------------------------------ | ---------------------------------------------------------------------------------------------------------- |
| 后端 `cargo fmt -- --check` | PASS |
| 后端 `cargo check --lib` | PASS；0 warning / 0 error |
| 后端 `cargo clippy --lib -- -D warnings` | PASS；0 warning / 0 error |
| 后端 `cargo test --lib common::ssrf::tests` | **19 tests passed** |
| 后端 `cargo test --lib common::dataset_sql::tests` | **31 tests passed** |
| 后端 `cargo test --lib common::outbound_error_body::tests` | **10 tests passed** |
| 后端 `cargo test --lib common::redact::tests` | **20 tests passed** |
| 后端 `cargo test --lib common::dataset_scope` | **15 tests passed** |
| 后端 `cargo test --lib common::fuzz_invariants` | **4 tests passed** |
| 后端 `cargo test --lib service::report_dataset_service` | **16 tests passed** |
| 后端 `cargo test --lib handler::url_format_guard` | **5 tests passed**（修复 b524 遗留红灯后复跑） |
| 后端 `cargo test --lib middleware::oper_log::tests` | **55 tests passed** |
| 后端 `cargo test --lib handler::api_contract_guard` | **24 tests passed** |
| 后端 `cargo test --lib service::sys_http_debug_service` | **8 tests passed** |
| 后端 `cargo test --lib common::upload_scan` | **4 tests passed** |
| 后端 `cargo test --lib common::webhook` | **2 tests passed** |
| 后端测试日志 `_b526_*.log` | 均为 PASS，未见 warning 或 error |
| 文档门禁 | 写文档后执行 `python scripts\\run-gates.py --only doc` 与 11 把手工文档守卫，结果见 §8 |
| 全量测试 | 按“每十轮一次”约定本轮仅跑变化面与影响面，未跑全量 |

## 6. 同类横向检索

| 维度 | 检索键 | 命中与判定 |
| ------------------------ | ---------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| SQL 括号内子查询 | `validate_parens`、`PAREN_INTRODUCERS`、`dataset_scope`、`ai::sql_guard` | 数据集模板唯一校验器为 `dataset_sql`；b526 补词深度校验与单 SELECT 判据，与 `ai::sql_guard` 同向。`report_dataset_service` 保存/试跑/查询三链路均调用该校验器，修复覆盖全部执行入口；`dataset_scope` 无需放宽。 |
| SSRF 特殊网段 | `is_blocked_ipv4`、`validate_url`、`guard_gateway_url`、`is_never_gateway_ip` | 检查 `common/ssrf.rs` 全部 IPv4/IPv6 判据与调用方 `sys_http_debug_service`、`webhook`、`upload_scan`；仅 IPv4 保留段存在 /16 误封，其余掩码与网段未发现同类错位。 |
| 失败路径脱敏 | `unreadable_sentinel`、`read_error_body`、`mask_and_clip`、`fold_abs_paths` | 成功读取摘要已统一脱敏；本轮把读失败日志与哨兵收口到 `sanitize_failure_detail`。`egress_audit`、`outbound_client` 复查未发现直接拼接未脱敏错误体的第二出口；`oper_log` 55 测试全绿。 |
| 绝对路径折叠 | `ABS_PATH_RE`、`fold_abs_paths`、`contains_abs_path` | 同一正则一处扩展覆盖盘符/POSIX/UNC；`file_name_of` 与 `contains_abs_path` 自动同源，未发现第二套路径检测器。 |
| URL 形状锁 | `validate_provider_urls`、`url_format_guard`、`url_check` | 源码已全部走 `url_check`；仅守卫文件残留旧字样，本轮更新并加反向防回潮断言，`api_contract_guard` 24 测试同步通过。 |
| 前端候选复核 | `utils` | 与 b525 相同结论：无确定缺陷、零改动。 |

## 7. 已知边界

- 数据集模板仍只支持单条 `SELECT`，禁止任何第二处 `SELECT` 词与括号内 `TABLE`；依赖数据库方言特有表表达式（如 `ARRAY(TABLE ...)`）的模板将明确报错，需要改写成 JOIN 或普通字面量/子查询外置方案。
- 括号扫描跳过双引号/反引号标识符中的内容，不再误拒带括号的列别名；但标识符里出现保留字本身仍受既有全文关键字黑名单约束，本轮未改变该历史口径。
- SSRF 保留网段按 exact /24 判定，192.0.1.0/24、192.0.3.0/24、192.2.0.0/16、198.51.0.0/16 等公网邻段恢复放行；该判定只解决“误封”，不会放行真正的环回/私网/保留地址。
- 读失败原因的脱敏在 160 字符截断之前执行，极长 URL 被折叠为 `<path>` 后不保留原始后缀；查询参数值统一替换为 `***`，不再展示原值用于排障。
- UNC 分支段字符集与盘符分支一致（ASCII 字母数字与 `._$-`），含空格/非 ASCII 的共享名仍可能不被完整折叠；受限于既有紧凑正则口径，未扩大到全 Unicode。
- `handler/url_format_guard` 反向断言要求 `validate_provider_urls` 不出现旧 `starts_with`/`Url::parse`；后续若需引入自定义补充校验，应落在 `url_check` 单一事实源并在本锁同步登记。
- 按约定本轮不跑全量测试套件；前端无改动，未重复执行前端构建与性能预算。

## 8. 提交、悬挂提交与 graphify

- 后端代码提交：`f9297a51cef62b20dbd4c485b2ee285ea5852c11` `fix(backend,b526): block function-hidden dataset subqueries and harden URL/redaction guards`（5 文件，+204/−21）；后端树 `021adc794607f90dd5eeaab479685a0a1a90aff5`。
- 前端提交：本轮前端零改动，沿用起点 `5e61ae7b96e49d553dbb5334b44f65586cc8dca5`，未触发 lint-staged 备份，无新增悬挂。
- 文档门禁：写文档后执行 `python scripts\\run-gates.py --only doc` 首跑 **7 把全 PASS**（docgate 59.3s、dupdoc 1.0s、docdeltasynth 7.4s、docdelta 0.5s、metricsdoc 0.6s、docnumsynth 1.6s、docnum 0.2s，共 71s）；11 把手工文档守卫（md_table_guard、doc_heading_guard、doc_entry_glue_scan --gate、doc_dup_guard --gate、md_surface --consistency、doc_delta_guard、doc_baseline_check --gate、n_claim_check、doc_num_guard、n_ref_check --gate、eol_discipline）全部 **EXIT=0**；回填本段后复跑仍 **7/7 PASS** 且 11 把守卫全部 **EXIT=0**。
- 根仓文档首次提交：`50a41cb9765a9223bf23843698c424efab4b7294` `fix(b526): block hidden dataset subqueries and document batch`（本台账 + `CHANGELOG.md` + 后端子模块指针 `f9297a51`，3 文件 +157/−1，树 `6057fdeebc576fe59a20c341cf0fb5ca45ceeeb5`）；本段实测值回填后再做一次根仓文档提交。
- graphify：根仓首次提交后执行 `graphify update .`，增量重提取 **18/2717** 个扫描文件（AST 缓存 0/51），重建 **45000 nodes / 94346 edges / 1689 communities**（b525 为 44975 / 94328 / 1703）；427 个已保存标签，249 个社区按 hub 重命名；warning 为 55 个无受支持扩展名文件跳过、2 个 `.sql` 缺 `tree_sitter_sql`；`graphify-out/graph.json` **50,045,752 bytes**，产物被 `.gitignore` 忽略，不入库。
- 只读悬挂审计：`python scripts\\dangling_audit.py` 在提交后复核，输出根仓 **11**、前端 **26**、后端 **4**，合计 **41 枚**；归档引用 `refs/archive/lint-staged-backups` 逐枚覆盖 archived 段登记的 **345 枚**；baseline 已存在且无新增不可达提交，无需 `--update-baseline`，审计绿灯；回填提交后终态复核仍为 41 枚、baseline 未改。

## 9. 文件清单

- 修改：`stepby-axum/src/common/dataset_sql.rs`
- 修改：`stepby-axum/src/common/outbound_error_body.rs`
- 修改：`stepby-axum/src/common/redact.rs`
- 修改：`stepby-axum/src/common/ssrf.rs`
- 修改：`stepby-axum/src/handler/url_format_guard.rs`
- 新增：`docs/optimization/quality-batch-526-2026-12-16.md`
- 修改：`CHANGELOG.md`