# 质量批次 b538 — 数据库备份连接串解析、IPv6 地址拼接与脱敏形态识别修复

- 日期：2026-12-16
- 起点：根 `1e03b1cfa59be8f3abcdf9a028bc94bb1869de50` / 后端 `622f4c053bacca62466b98958666e121b53f42a3` / 前端 `9105ef02d0d8a3b7f8b23fccc1441369994171fd`（三仓 clean）
- 性质：数据库备份/恢复连接串是真实部署配置入口，手写切分在查询参数、百分号编码、IPv6 与默认端口上稳定产出错误参数；监听地址与 DNS 解析器对裸 IPv6 的 host:port 拼接会生成不可解析地址；脱敏形态识别误伤 RFC 5322 合法邮箱导致用户资料修改被静默忽略；同时修复两处预存测试/形状锁失效；P1 可靠性、正确性与 P2 工程门禁

## 1. 扫描取证

本轮扫描后端 `common/`、`utils/`、`service/`、`handler/`、`scheduler/`、`router/` 与 `main.rs`，并复核前端 `utils/`、`composables/` 的异步缓存、分页、导出、存储、WebAuthn、OAuth、Cron 预览、手机号、校验与头像回退等模块，重点检索外部输入解析、地址拼接、脱敏值识别与形状锁：

| 扫描面 | 结果 | 判定 |
| --- | --- | --- |
| `service/sys_backup_service.rs::parse_db_conn_info` | 用手写 `split("://")`、`rsplit_once(':')`、`split('/')` 拆连接串，无法隔离 query，不处理百分号编码，IPv6 与缺端口路径均有明确错误分支 | 确认真实缺陷（P1 正确性）：备份/恢复会连错库或认证失败 |
| `parse_db_kind` 与 `parse_sqlite_file_path` | scheme 匹配区分大小写且未 trim，与 `url::Url` 接受大写 scheme 的行为不一致 | 确认真实缺陷（P2 一致性） |
| `mysqldump_args` 与 `mysql_restore_args` | 无 `--protocol=TCP`，`--result-file` 位于库名之后 | 确认真实缺陷（P1 可靠性）：本地 socket 漂移与选项解析位置 |
| `main.rs` 监听地址与 `utils/dns_txt.rs::normalize_resolver` | 均以 `format!("{}:{}", host, port)` 拼地址，裸 IPv6 生成 `:::8080`、`::1:8080`、`::1:53` | 确认真实缺陷（P1 可靠性）：IPv6 部署无法启动或解析器不可达 |
| 全仓 `format!("{}:{}", ...)` 形态 | 其余命中均为日志/错误消息；`storage/s3.rs::parse_authority` 使用 `url::host_str()` 已带 IPv6 方括号 | 已收敛，无需扩散修改 |
| `utils/masking.rs::is_masked` 与所有调用点 | 仅以 `contains('*')` 判断掩码；`sys_user_service::edit_user` 会把合法含 `*` 邮箱当作未改动掩码并置 `None` | 确认真实缺陷（P1 正确性/UX）：用户修改邮箱静默不生效 |
| 预存测试 `common/extract.rs::tests::validation_failure_returns_400` | 仍断言字段原名 `name`，与 b482 字段展示名“名称”机制冲突 | 确认真实预存缺陷（P2 测试失效） |
| 预存形状锁 `router/mod.rs`、`scheduler/mod.rs` | 两处测试使用裸 `find("#[cfg(test)]")` 剥生产视图，被 `prod_scan::selftests` 判红 | 确认真实预存缺陷（P2 工程门禁） |
| 前端 `utils/` 与 `composables/` | 复核异步缓存、分页、导出、存储、WebAuthn、OAuth、Cron 预览、手机号、校验与头像回退，未发现与上述三族同等强度的真实缺陷 | 本轮不改前端代码 |

## 2. 缺陷取证

- 数据库备份连接串：`parse_db_conn_info` 旧实现把 `postgres://u:p@db.example.com/stepby?sslmode=require` 拆成库名 `stepby?sslmode=require`，`pg_dump` 连接不存在的数据库必然失败；用户名或密码中的 `%40`、`%3A`、`%2F` 保持字面量传给外部命令导致认证失败；`postgres://u:p@[::1]/db` 在 `rsplit_once(':')` 下被误拆成 host `[:` 与 port `1]`，带端口时又把 `[::1]` 方括号原样交给 `pg_dump --host`；`postgres://u:p@host/db` 缺端口时产出空 `--port`。这些路径在真实部署连接串上稳定触发，备份任务失败或恢复到错误目标。
- MySQL 外部命令：`mysqldump` 与 `mysql` 在 `--host=localhost` 时默认走 Unix socket 并忽略 `--port`，而应用侧 sqlx 始终走 TCP，可能备份到另一实例；`mysqldump [options] db_name` 的库名后参数会被视作表名，旧参数表把 `--result-file <file>` 放在库名后，存在解析偏差或回退 stdout 的风险。恢复端的 `mysql_restore_args` 也未显式指定 TCP 协议。
- IPv6 地址拼接：`main.rs` 在 `[server].host = "::"` 或 `"::1"` 时生成 `:::8080` / `::1:8080`，`TcpListener::bind` 解析失败，服务直接无法启动；`normalize_resolver` 把 `/etc/resolv.conf` 中 IPv6 `nameserver` 或 `TENANT_DNS_RESOLVERS=::1` 拼成 `::1:53`，`lookup_host` 无法按带端口地址解析，租户 DNS 解析失败；既有单测甚至把 `::1:53` 写成期望值，锁住了错误行为。
- 脱敏形态误伤：RFC 5322 邮箱本地部分允许 `*`，本仓 `is_valid_email` 亦接受 `a*b@example.com`、`ops*@example.com`。`is_masked` 仅判断 `contains('*')`，用户编辑资料时 `sys_user_service::edit_user` 把新填的这类合法邮箱当作“未改动掩码值”置 `None`，用户看到保存成功但邮箱仍为旧值。
- 预存测试/形状锁失效：`common/extract.rs` 校验失败消息在 b482 已改为展示名“名称”，旧断言仍找 `name`；`router/mod.rs::cors_exposes_pagination_clamp_headers` 与 `scheduler/mod.rs::job_lock_guard_finish_disarms_only_after_release_await` 使用裸 `#[cfg(test)]` 查找，被 `bare_cfg_test_stripping_is_not_used_in_judges` 判定为会误切 item 级标记后的生产代码。宽泛运行 `cargo test --lib common::` 时除两项预存失败外另有 8 个 Redis 集成测试因本机无 Redis 超时，属于既有环境限制。

## 3. 方案比较

| 方案 | 做法 | 结论 |
| --- | --- | --- |
| A. 在手写切分上继续打补丁 | 分别处理 `?`、`%`、`[` 与端口缺省 | 不采用：连接串语法细节多，手写分支难以覆盖 IPv6、userinfo 编码与拒绝非法输入，易再漏 |
| B. 用 `url::Url` 统一解析并提前拒绝非法连接串（采用） | 只接受 `postgres/postgresql/mysql`，`url::Host` 分类输出主机文本，默认端口按方言回落，user/password/db 百分号解码，query 自动隔离 | **采用**：与标准 URL 解析器口径一致，非法输入在调用外部命令前返回 `error.backup.db_url_invalid` |
| C. 对空端口继续传空字符串依赖客户端默认 | 少写分支 | 不采用：空 `--port` 参数在部分客户端/包装脚本下直接报错或行为不定，显式方言默认端口可测可控 |
| D. MySQL 恢复/备份依赖环境默认协议 | 不改参数表 | 不采用：`localhost` 自动走 socket 与 sqlx 的 TCP 行为不一致，备份到错误实例的失败方向最危险 |
| E. 仅修 `main.rs` 的 IPv6 拼接 | 在 `main.rs` 局部加方括号 | 不采用：`normalize_resolver` 存在完全相同的裸 IPv6 拼接缺陷；抽 `common::net_addr::format_host_port` 作为单一事实源，覆盖裸 IPv6、已带方括号与 zone id 形式 |
| F. 用 `ToSocketAddrs` 或要求用户必须手写方括号 | 启动直接拒绝裸 IPv6 | 不采用：IPv6 部署常见写法是 `::` / `::1`，应兼容裸字面量与已带方括号两种输入，同时修复 resolver 的同类输入 |
| G. 放宽 `is_masked` 只认整串星号 | 只有全 `*` 才判掩码 | 不采用：会破坏 `mask_email` 生成的 `a***@example.com`、`log_mask_email` 生成的 `a***` 等既有掩码识别，使掩码回传被当成真实值覆盖数据库；改为仅对邮箱形态收紧判据 |
| H. 邮箱分支按本地部分单字符加至少 3 个连续 `*` 判定（采用） | 整值 `***` 仍为掩码；含 `@` 时要求本地部分为单字符后全 `*` 且长度不少于 3；非邮箱保留 `contains('*')` | **采用**：兼容 3 星与 4 星脱敏输出，合法 `a*b@example.com`、`ops*@example.com` 不再误伤，域名含 `*` 也不影响 |
| I. 同步修复预存测试与形状锁（采用） | extract 断言改为“名称”和 `age`；两处形状锁改用 `prod_scan::cut_at_test_attr` | **采用**：与现行本地化字段展示名和统一生产视图切分 helper 对齐，恢复门禁全绿 |

## 4. 落地

### F1 数据库连接串 URL 解析与 MySQL 参数（`service/sys_backup_service.rs`）

- `parse_db_conn_info(raw_url)` 改用 `url::Url::parse(raw_url.trim())`，仅接受 `postgres`/`postgresql`/`mysql` scheme；host 支持 `Domain`/`Ipv4`/`Ipv6`，IPv6 通过 `IpAddr::to_string()` 输出不带方括号的主机文本；缺省端口回落 PG 5432 / MySQL 3306；端口 0、空 host、空库名与非法 scheme 提前返回 `error.backup.db_url_invalid`。
- user/password/database 使用 `percent_encoding::percent_decode_str(...).decode_utf8()` 解码，非法 UTF-8 同样返回 `db_url_invalid`；query 参数不再拼入库名。
- `parse_db_kind` 与 `parse_sqlite_file_path` 改为 trim 后按 ASCII 小写 scheme 匹配，与 `url::Url` 的大小写不敏感行为一致。
- `mysqldump_args` 参数顺序调整为 host/port/user/`--protocol=TCP`/single-transaction/routines/triggers/add-drop-table/default-character-set/result-file/file/db；`mysql_restore_args` 增加 `--protocol=TCP`，db 保持在末尾。
- 新增 `db_conn_info_parses_percent_query_ipv6_and_default_ports`、`db_kind_and_sqlite_path_accept_case_insensitive_scheme`，扩展 `mysql_args_align_charset_and_are_replayable` 断言协议、首选项顺序和库名位置。

### F2 统一 IPv6 host:port 拼接（`common/net_addr.rs`、`common/mod.rs`、`main.rs`、`utils/dns_txt.rs`）

- 新增 `common::net_addr::format_host_port(host, port)`：trim 输入，去掉已有方括号后判断 `Ipv6Addr` 可解析或包含冒号，输出 `[bare]:port`；否则输出 `host:port`。
- `main.rs` 监听绑定地址改用 `format_host_port(&host, port)`；`utils/dns_txt.rs::normalize_resolver` 复用同一 helper，修复裸 IPv6 resolver 生成 `::1:53` 的问题。
- `common/mod.rs` 在首个 `#[cfg(test)]` 之前注册 `pub mod net_addr;` 以保留生产视图；新增 `net_addr::tests` 两个用例覆盖 IPv4/主机名、裸与带方括号 IPv6、`2001:db8::10` 与 `fe80::1%eth0` zone id。
- 更新 `utils/dns_txt` 既有测试期望并补充 `2001:db8::1`、`[::1]` 断言。

### F3 邮箱形态脱敏识别收紧（`utils/masking.rs`）

- `is_masked` 调整：整值 `***` 仍判定为掩码；含 `@` 时取本地部分，仅当首字符后剩余部分长度不少于 3 且全部为 `*` 才判定为掩码；非邮箱形态（手机号、身份证等）保留 `contains('*')` 判定。
- 扩展 `test_is_masked`：保留既有掩码正例，增加 `a*b@example.com`、`ops*@example.com`、域名含 `*` 等合法邮箱反证，以及部分星号邮箱仍被正确识别的断言。

### F4 预存测试与形状锁修复（`common/extract.rs`、`router/mod.rs`、`scheduler/mod.rs`）

- `common/extract.rs::tests::validation_failure_returns_400` 断言改为检查本地化展示名“名称”与字段 `age`，与 b482 字段展示名机制一致。
- `router/mod.rs::cors_exposes_pagination_clamp_headers` 与 `scheduler/mod.rs::job_lock_guard_finish_disarms_only_after_release_await` 改用 `crate::common::prod_scan::cut_at_test_attr(src)` 剥生产视图，并按 clippy 提示去掉多余借用。

## 5. 验证

| 命令 | 结果 |
| --- | --- |
| 后端 `cargo fmt -- --check` | PASS（EXIT=0） |
| 后端模块单测 `common::net_addr` | 2 passed，0 failed |
| 后端模块单测 `utils::dns_txt` | 9 passed，0 failed |
| 后端模块单测 `utils::masking` | 26 passed，0 failed |
| 后端模块单测 `service::sys_backup_service` | 31 passed，0 failed |
| 后端模块单测 `common::extract::tests` | 14 passed，0 failed（含修复后的 `validation_failure_returns_400`） |
| 后端模块单测 `common::prod_scan::selftests` | 19 passed，0 failed |
| 后端精确单测 `masked_values_are_recognizable_for_edit_skip`、`cors_exposes_pagination_clamp_headers`、`job_lock_guard_finish_disarms_only_after_release_await`、`bare_cfg_test_stripping_is_not_used_in_judges` | 4 条逐条 PASS（均 EXIT=0） |
| 后端 `cargo clippy --all-targets -- -D warnings` | EXIT=0，零 warning（修复形状锁借用后复跑） |
| 宽泛过滤 `cargo test --lib common::` 说明 | 除上述两项已修复的预存失败外，另有 8 个 `integration_tests::file_common::*` 因本机无 Redis 连接超时，属既有环境限制，未改动这些集成测试 |
| 前端测试 | 本轮无前端文件改动，未跑前端测试；前端保持 b537 提交基线 clean |
| 全量测试 | 按「每十轮一次」约定本轮只跑变化面与影响面，未跑全量 |
| 文档门禁、手工守卫、graphify 与只读悬挂审计 | 结果见 §8 |

## 6. 同类横向检索

| 维度 | 检索键 | 命中与判定 |
| --- | --- | --- |
| host 与 port 文本拼接 | `format!("{}:{}"`、`host:port`、`normalize_resolver`、`TcpListener::bind` 全仓检索 | 生产命中仅 `main.rs` 与 `utils/dns_txt.rs`，均已改用 `format_host_port`；其余为日志/错误文案；`storage/s3.rs::parse_authority` 使用 `url::host_str()` 已自带方括号 |
| 数据库连接串解析 | `parse_db_conn_info`、`parse_db_kind`、`parse_sqlite_file_path`、`db_url_invalid` 检索 | 备份服务内 PG/MySQL/SQLite 三个入口已统一 URL scheme 大小写与 trim 口径；其它模块连接串交由 sqlx 解析，不手写切分 |
| MySQL 外部命令参数 | `mysqldump_args`、`mysql_restore_args`、`--protocol`、`--result-file` 检索 | 备份与恢复两侧均显式 TCP，备份侧选项全部前置到库名之前，恢复侧库名保持末尾；无第三处客户端参数构造函数 |
| 掩码值识别 | `is_masked`、`mask_email`、`log_mask_email`、`***` 全仓检索 | 调用点共享同一判据；邮箱脱敏输出仍满足单字符加至少 3 星，非邮箱星号判定保持不变，未出现第二套形态识别 |
| 裸 `#[cfg(test)]` 切分 | `find("#[cfg(test)]")` 及相关形状锁检索 | 仅 `router/mod.rs` 与 `scheduler/mod.rs` 两处命中，已改用 `prod_scan::cut_at_test_attr`，复跑 `prod_scan::selftests` 19 passed |
| 预存字段展示名断言 | `extract.rs` 校验失败用例、字段展示名检索 | 已同步为“名称”与 `age`，`common::extract::tests` 14 passed |

## 7. 已知边界

- `parse_db_conn_info` 已隔离 URL query 参数避免污染库名并拒绝空 host、空库名、端口 0 与非 PG/MySQL scheme，但尚未把 query 中的 `sslmode` 转发给 `PGSSLMODE` 等客户端环境变量；现有备份链路仍按数据库服务器与客户端默认 SSL 策略执行，后续如需强制 SSL 可另立批次扩展。
- `format_host_port` 对含冒号的未解析字面量（如带 zone id 的 `fe80::1%eth0`）也加方括号以避免歧义；该形式是否能被具体平台 `lookup_host` 接受取决于操作系统，本轮仅保证文本不再被拆成错误的 host 与 port。
- `is_masked` 仅收紧邮箱分支，非邮箱形态（手机号、身份证等）继续使用 `contains('*')`；合法手机号与身份证不含 `*`，不存在误伤面。
- `cors_exposes_pagination_clamp_headers` 改用生产视图后在 `prod` 内查找 `.expose_headers([`，若该清单被移到测试段会在 `expect` 处失败，符合形状锁只约束生产代码的目的。
- 宽泛过滤 `cargo test --lib common::` 会同时命中 `integration_tests::file_common::*`，其 Redis 连接失败属于本机无 Redis 的环境限制，与本轮改动无关。
- 本轮无前端代码改动，未跑前端测试；按每十轮一次约定未跑前后端全量测试。

## 8. 提交、悬挂提交与 graphify

- 后端代码提交：`dbacf4cc794d455aacda43300497611f1c6aa720` `fix(backend,b538): parse db urls, format IPv6 host ports, and preserve star emails`（9 文件，+291/−63）；后端树 `5ee9487bb9837d189e073769dc49723e95caa4b3`。
- 前端：本轮无改动，保持 `9105ef02d0d8a3b7f8b23fccc1441369994171fd`（树 `a529d7b5938fc75d40fe9250cf0e431c57843513`）。
- 根仓文档首次提交：`58b468f551735fcf216534b95345fe5664b92614` `fix(b538): parse db urls, format IPv6 host ports, and preserve star emails`（本台账 + `CHANGELOG.md` + 后端子模块指针，3 文件 +157/−1，树 `29bd1c69e59c3ea2eb3cf032cee19145b25c3e75`）；本条回填实测值与门禁结果后做第二次根仓文档提交。
- 文档门禁首次：`python scripts\run-gates.py --only doc --log _b538_docgate1.log` 为 **6 PASS / 0 FAIL / 1 UNRUN**（docgate 95.7s、dupdoc 1.1s、docdeltasynth 8.5s、docdelta UNRUN 0.2s、metricsdoc 0.6s、docnumsynth 1.3s、docnum 0.2s，共 108s）；`docdelta` 需在 `git commit` 前有未提交 `.md` 差异，故回填后复跑记录于本条末。
- graphify：根仓首次提交后执行 `graphify update .`（`_b538_graphify.log`），增量重提取 **22/2730** 个扫描文件（AST 缓存 0/57），重建 **45315 nodes / 94595 edges / 1694 communities**（b537 为 45287 / 94716 / 1676）；416 个已保存标签，1694 个社区按 hub 重命名 249 个；warning 为 55 个无受支持扩展名文件跳过、2 个 `.sql` 缺 `tree_sitter_sql`；`graphify-out/graph.json` **50,268,679 bytes**，产物被 `.gitignore` 忽略，不入库。
- 只读悬挂审计：本轮仅改后端与根仓文档、前端未改动，提交钩子未生成新的 lint-staged 备份；归档引用 `refs/archive/lint-staged-backups` 覆盖 baseline 登记 353 枚。只读运行 `python scripts\dangling_audit.py`（EXIT=0）：根仓不可达 **11**、后端 **4**、前端 **26**，合计 **41 枚**，基线一致，无新增不可达提交。
- 回填后文档门禁与手工守卫复跑：`python scripts\run-gates.py --only doc --log _b538_docgate2.log` **7 把全 PASS**（docgate 4.0s、dupdoc 0.7s、docdeltasynth 8.8s、docdelta 0.6s、metricsdoc 0.6s、docnumsynth 1.6s、docnum 0.2s，共 17s）；11 把手工文档守卫全部 **EXIT=0**（md_table_guard 548 份、doc_entry_glue_scan 548 份 0 粘连、doc_dup_guard 548 文件 0 红、md_surface 三把同面 548 份、doc_delta_guard 本轮 1 份 .md 差异 0 缺失/0 抄本、doc_baseline_check 基线一致、n_claim_check 472 份 quality-batch、doc_num_guard 一致、n_ref_check 未在册 0、eol_discipline 三仓 OK）。

## 9. 文件清单

- 新增：`stepby-axum/src/common/net_addr.rs`
- 修改：`stepby-axum/src/common/mod.rs`
- 修改：`stepby-axum/src/main.rs`
- 修改：`stepby-axum/src/utils/dns_txt.rs`
- 修改：`stepby-axum/src/service/sys_backup_service.rs`
- 修改：`stepby-axum/src/utils/masking.rs`
- 修改：`stepby-axum/src/common/extract.rs`
- 修改：`stepby-axum/src/router/mod.rs`
- 修改：`stepby-axum/src/scheduler/mod.rs`
- 新增：`docs/optimization/quality-batch-538-2026-12-16.md`
- 修改：`CHANGELOG.md`