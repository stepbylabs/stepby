# 质量批次 b537 — 极值时间运算饱和保护、保留期上限夹取与失效测试修复

- 日期：2026-12-16
- 起点：根 `27a7b8deb28c3717f2f7359f32fc1b622fd0a755` / 后端 `1c9f50f4d02796de22f08f263a672102164ec4a3` / 前端 `9105ef02d0d8a3b7f8b23fccc1441369994171fd`（三仓 clean）
- 性质：后端配置、数据库旧值与外部身份提供方返回的极大时间值可直接进入 `chrono::Duration` 与日期加减，导致 panic、清理轮中断、有效期倒挂与升级提醒误判；同时修复 b524 遗留的 OAuth URL 测试与现行统一判据不一致问题；P1 可靠性与 P2 正确性

## 1. 扫描取证

本轮扫描后端 `common/datetime.rs`、`config/settings.rs`、`scheduler/mod.rs` 清理轮、`repository` 清理断言、`service` 下日志清理/流程/PAT/告警/OAuth/租户状态、`jwt/claims.rs` 与 locale 文案，并对全仓 `Duration::days`、`Duration::hours`、`Duration::minutes`、`Duration::seconds` 及 `now + Duration` 形态逐条分类：

| 扫描面 | 结果 | 判定 |
| --- | --- | --- |
| 全仓 `*_retention_days` 与清理 cutoff | 7 个保留期访问器只拒绝 `<= 0`，`i64::MAX` 等极大正数原样返回；`scheduler`、`recycle_service` 与 6 个日志服务的 `now - Duration::days(...)` 会 panic（chrono 天数量级上限约 1.07 亿天）或截断整个每日清理轮；直接服务调用负数/零则把 cutoff 推到未来/现在，存在误清空风险 | 确认真实缺陷（P1 可靠性）：保留期配置极值与直接调用边界 |
| `service/sys_flow_service.rs` 流程超时与升级 | `timeout_hours` 直接进入 4 处 `now + Duration::hours(...)`；`remind_escalate_days` 为 `u64`，`as i64` 在超过 `i64::MAX` 时回绕成负数，`should_escalate` 与扫描候选 cutoff 都立即误判升级或构造未来 cutoff | 确认真实缺陷（P1 可靠性/正确性）：配置值 panic 与升级条件回绕 |
| `service/sys_pat_service.rs::resolve_expiry` | `max_expire_days <= 0`（允许永不过期）时 `Some(i64::MAX)` 进入 `now + Duration::days` 直接 panic；有效期请求由登录用户传入，可稳定触发请求崩溃 | 确认真实缺陷（P1 可靠性）：配额有效期内日期溢出 |
| `jwt/claims.rs::generate_token` 与 `JwtConfig` | `effective_expire_secs` 已把 `expire_hours` 钳制到 `[1, 8760]`，但签发 `exp` 仍裸用 `config.expire_hours`；TOML 或 `JWT_EXPIRE_HOURS` 正值极大时登录/刷新在 `Utc::now() + Duration::hours` panic，负数则签发已过期 token，且与在线 TTL 口径分裂 | 确认真实缺陷（P1 可靠性）：JWT 有效期钳制未共享 |
| `service/sys_alert_service.rs` 静默期 | DTO 有 `garde` 上限 14400，但库内旧值或坏值可超过安全分钟范围，`now - Duration::minutes` 缺少饱和兜底 | 确认真实缺陷（P2 防御性）：告警触发链路缺少底层保护 |
| `service/sys_oauth_service.rs` `expires_in` | 外部 IdP JSON 的 `expires_in` 以 `u64` 读取后 `as i64` 直接进入 `now + Duration::seconds`；超过 `i64::MAX` 回绕为负，极大正值触发 chrono panic | 确认真实缺陷（P2 可靠性）：外部响应时间值未做范围拒绝 |
| `common/tenant.rs::project_runtime_state` 宽限期 | 数据库 `expire_time` 接近 `NaiveDateTime::MAX` 时 `exp + Duration::days(7)` 溢出 panic，租户请求被中断 | 确认真实缺陷（P2 可靠性）：到期宽限期加法缺少饱和 |
| 全仓其它 `Duration` 站点 | 复核确认剩余生产命中为常量或已在入口钳制（`dashboard_service`、`log_file`、`health_probes`、`op_recording_replay`、`sys_task_service` 常量；`oper_log` 统计入口 `clamp(1, 365)`；`job` 统计 `clamp(1, 30)`；告警查询 `clamp(1, 1440)`），无第二类未保护外部值 | 已收敛，不再扩散修改 |
| `service/sys_oauth_service.rs` 既有测试 `test_provider_urls_accept_https_http_and_trim` | 测试仍断言 `https:///only-path` 合法，但 b524 的 `common::url_check` 已明确拒绝缺少显式 authority 的畸形 URL；本轮运行该模块测试实测该用例失败（17 passed / 1 failed） | 确认真实预存缺陷（P2 测试失效）：断言与统一 URL 判据冲突 |

## 2. 缺陷取证

- 保留期清理：`SysLogConfig` 各访问器通过 `effective_retention_days` 仅判定 `value > 0`，把 `i64::MAX` 原样交给 `scheduler::cleanup_expired_logs_inner`、`recycle_service::auto_purge`、`sys_audit_change_service::clean_expired`、`sys_frontend_error_service::clean` 与 `clean_split_vital`、`sys_msg_service::clean_send_logs_expired`、`sys_logininfor_service::cleanup_old_logs`、`sys_oper_log_service::clean_oper_logs` 与 `cleanup_old_logs`、`sys_web_hook_service::clean_logs`。`chrono::Duration::days` 在超出可表示范围时 panic；清理轮是一个顺序执行链，任一子清理 panic 会让当天后续类别全部跳过，日志/回放记录持续堆积。直接调用服务时 `days <= 0` 或负数也不受访问器保护，`now - Duration::days(-1)` 得到未来时间，删除条件会变成删除所有历史行。
- 流程时间：`FlowConfig.timeout_hours` 属于配置值，4 处 `now + Duration::hours(self.config.flow.timeout_hours)` 没有范围保护；`remind_escalate_days` 为 `u64`，`should_escalate` 旧实现 `(now - reminded_at) >= Duration::days(days as i64)` 与扫描候选 `now - Duration::days(escalate_days as i64)` 在 `days > i64::MAX` 时把天数回绕成负值：`Duration::days` 得到负时长，截止点反而落到未来，已提醒任务被立即判为升级；`i64::MAX` 附近则直接 panic。
- PAT 有效期：`resolve_expiry` 在 `config.max_expire_days <= 0` 时走 `days.max(1)`，用户请求 `expire_days = i64::MAX` 后 `now + chrono::Duration::days(days)` panic；`max_expire_days > 0` 时虽然会 `clamp` 到配置上限，但配置本身若为极大正数同样会溢出。函数返回 `Option`，没有错误通道可以把非法输入转成 400。
- JWT 有效期：`JwtConfig::effective_expire_secs` 已为在线会话 TTL 做了 `[1, 8760]` 钳制并 WARN，但 `JwtUtils::generate_token` 仍直接使用原始 `config.expire_hours`。TOML 配置或环境变量把 `expire_hours` 设为正值极大值（环境变量只拒绝 `<= 0`）时，签发 token 的请求 panic；设为负数时 `exp` 落到过去，用户登录后立即被判过期；同时 token 的有效期与在线会话 TTL 不一致。
- 告警静默期、OAuth `expires_in` 与租户宽限期：告警规则 `silent_minutes` 虽经 DTO 上限校验，但库内旧数据缺少最后一道饱和保护；OAuth `expires_in` 完全来自外部 IdP，`secs as i64` 对 `u64` 超界值回绕；租户 `expire_time` 来自数据库，接近 chrono 上界时加 7 天宽限期溢出。三者与保留期/流程/PAT 同属“外部或持久化数值直接参与时间运算”。 
- 预存测试失效：b524 把 OAuth 提供商 URL 校验收编到 `common::url_check::parse_http_url`，明确拒绝 `http(s):///path` 这类没有显式 authority 的写法；但 `test_provider_urls_accept_https_http_and_trim` 末尾仍按旧 URL crate 归一化行为断言 `https:///only-path` 合法。实际运行 `service::sys_oauth_service::tests::` 得到 17 passed / 1 failed，说明门禁曾未覆盖该变化面。

## 3. 方案比较

| 方案 | 做法 | 结论 |
| --- | --- | --- |
| A. 只在配置访问器 clamp，不保护服务函数 | 保留期/流程/PAT 都依赖入口钳制 | 不采用：服务可被内部调用或测试直接传入极值；库内旧值、外部响应仍会绕过配置层 |
| B. 捕获 panic 或重启清理任务 | 用 `catch_unwind` 包住每段清理 | 不采用：panic 仍会中断当段并污染状态，且不是每个调用点都适合 unwind；根因是时间运算本身不安全 |
| C. 共享饱和时间助手加配置上限夹取（采用） | 在 `common::datetime` 提供 `days_ago_saturating`、`cutoff_days_ago`、`add_hours_saturating`、`minutes_ago_saturating`、`elapsed_at_least_days`、`checked_add_seconds`；所有清理 cutoff 走 fail-closed 的 `NaiveDateTime::MIN`；配置层把极大保留期 WARN 后夹到 `MAX_RETENTION_DAYS = 36500`；流程超时饱和到上界、升级天数超界视为未到期 | **采用**：配置层保持“几乎永久保留/永不超时”的直觉，服务层再兜底不 panic；负数/零保留期不再误删数据 |
| D. 极大天数一律回落默认短保留期 | 把 `i64::MAX` 视为非法配置回落 90/30 天 | 不采用：运维写大数通常是希望长期保留，回落默认会突然清理原本想保留的数据，失败方向不安全 |
| E. PAT 极大有效期静默夹到上限 | 与 `max_expire_days > 0` 一样按天截断 | 不采用：无上限配置下用户明确填写的超大值无法兑现，静默签发不同的到期日会误导用户；改为 400 并给出中英文提示更诚实 |
| F. PAT 返回结构化 400（采用） | `resolve_expiry` 改为 `Result<Option<NaiveDateTime>, ServiceError>`，`try_days` 或 `checked_add_signed` 失败返回 `error.pat.expire_days_too_large`；调用点加问号，中英文 locale 同步新增 | **采用**：错误在请求入口显式反馈，不 panic、不静默改写 |
| G. JWT 签发与 TTL 各自钳制 | 在 `generate_token` 里另外写一份 clamp | 不采用：两处规则容易漂移；抽 `effective_expire_hours` 作为唯一事实源，`effective_expire_secs` 与 `generate_token` 共用，并补充极端值单测 |
| H. OAuth `expires_in` 饱和到 MAX 或转 400 | 返回 `NaiveDateTime::MAX` 或拒绝整个登录 | 不采用：写入极远未来会污染库与前端展示；`expires_at` 本就可空，无法表示时保留 `None` 表示未知到期，不中断登录 |
| I. 同步修复失效的 OAuth URL 断言（采用） | 裸主机名仍断言合法，畸形 `https:///only-path` 改为断言 400 且错误点名字段 | **采用**：与 b524 统一判据一致，恢复模块测试全绿且不放松安全边界 |

## 4. 落地

### F1 共享饱和时间助手（`common/datetime.rs`）

- 新增 `MAX_RETENTION_DAYS = 36_500`（约 100 年）。
- 新增 `days_ago_saturating(now, days)`：`days <= 0` 或 `try_days`/`checked_sub_signed` 失败返回 `NaiveDateTime::MIN`（清理 cutoff fail-closed，不删任何行）；新增 `cutoff_days_ago(days)` 作为 `now_naive()` 快捷入口。
- 新增 `add_hours_saturating(now, hours)`：使用 `Duration::try_hours` 与 `checked_add_signed`，正向溢出饱和到 `NaiveDateTime::MAX`，负向溢出到 `MIN`；新增 `minutes_ago_saturating` 处理静默期分钟值；新增 `elapsed_at_least_days(earlier, now, days: u64)`，`u64` 超出 `i64` 或 chrono 范围时返回 `false`；新增 `checked_add_seconds(now, seconds: u64)`，越界返回 `None`。
- 单测 `saturating_time_helpers_never_panic_on_extreme_values` 覆盖正常值、零/负值、`i64::MAX`/`i64::MIN`、`u64::MAX`、`(i64::MAX as u64) + 1` 与 `cutoff_days_ago(i64::MAX)`。

### F2 清理链与保留期配置（`scheduler`、`repository` 与 7 个服务）

- 配置层：`SysLogConfig::effective_retention_days` 与 `RecycleConfig::retention_days` 对超过 `MAX_RETENTION_DAYS` 的正数 WARN 后夹到 `MAX_RETENTION_DAYS`；`frontend_vital_retention_days` 复用同一 `effective_retention_days` 处理非法与超大值，夹取后与错误档相同仍回落单档。
- 服务/调度层：`scheduler/mod.rs` 的 job_log、web_hook_log、回放记录/终态任务 cutoff，以及 `recycle_service::auto_purge`、`sys_audit_change_service::clean_expired`、`sys_frontend_error_service::clean` 与 `clean_split_vital`、`sys_msg_service::clean_send_logs_expired`、`sys_logininfor_service::cleanup_old_logs`、`sys_oper_log_service::clean_oper_logs` 与 `cleanup_old_logs`、`sys_web_hook_service::clean_logs` 全部改用 `cutoff_days_ago` 或 `days_ago_saturating`。
- 更新两处源码形状锁（`scheduler/mod.rs` 与 `repository/sys_job_log.rs`）为断言 `cutoff_days_ago(retention_days)`，保留“必须读取 `retention_days`”原意；扩展 `sys_log_retention_days_never_resolve_to_non_positive` 与 `recycle_auto_purge_illegal_values_fall_back_to_safe_side` 覆盖 `i64::MAX` 与 vital 档夹取。

### F3 流程超时与升级提醒（`service/sys_flow_service.rs`）

- 4 处 `due_at = now + Duration::hours(self.config.flow.timeout_hours)` 改为 `add_hours_saturating`。
- `should_escalate` 改用 `elapsed_at_least_days`；超期待办扫描的 `escalate_cutoff` 用 `i64::try_from(escalate_days).unwrap_or(i64::MAX)` 后交给 `days_ago_saturating(now, ...)`，超出范围视为不升级而非立即升级。
- `should_escalate_covers_all_branches` 增加 `u64::MAX` 与 `(i64::MAX as u64) + 1` 断言，锁定不得回绕成立。

### F4 PAT 有效期 400 与双语提示（`service/sys_pat_service.rs`、`locales`）

- `resolve_expiry` 改为返回 `Result<Option<NaiveDateTime>, ServiceError>`，用 `Duration::try_days` 与 `checked_add_signed`，无法表示时返回 `ServiceError::bad_request` 与 `error.pat.expire_days_too_large`；`create_pat` 调用点加 `?`。
- `zh-CN.yml` 新增“有效期天数过大，超出支持范围”，`en-US.yml` 新增“Token expiry is too large or out of supported range”。
- 更新 `test_resolve_expiry` 与 `b473_policy_snapshot_matches_clamp_ceiling` 适配 `Result`，新增无上限配置下 `10_000` 天可用、`i64::MAX` 与超 chrono 天范围返回错误的断言。

### F5 JWT 有效期单一事实源（`config/settings.rs`、`jwt/claims.rs`）

- `JwtConfig` 新增 `effective_expire_hours()`，统一执行 `[1, 8760]` 钳制与 WARN；`effective_expire_secs()` 调用它，`JwtUtils::generate_token` 的 `exp` 也改用该小时数。
- 扩展 `effective_expire_secs_clamps_abnormal_values` 断言 `effective_expire_hours`；`jwt/claims.rs` 新增 `test_generate_token_clamps_extreme_expire_hours` 验证 `i64::MAX` 签发不超过一年、负值钳到 1 小时且不 panic。

### F6 告警、OAuth 与租户宽限期（`sys_alert_service.rs`、`sys_oauth_service.rs`、`common/tenant.rs`）

- 告警 `silence_before` 改用 `minutes_ago_saturating(now, i64::from(rule.silent_minutes.max(0)))`。
- OAuth `expires_in` 改用 `checked_add_seconds(now, secs)`，超出可表示范围时 `expires_at` 保持 `None`，不再 `as i64` 回绕或 panic。
- `project_runtime_state` 的宽限期截止计算改用 `checked_add_signed`，溢出饱和到 `NaiveDateTime::MAX`；`project_runtime_state_covers_all_expiry_tiers` 新增 `NaiveDateTime::MAX` 与接近上界时刻的断言。
- 同步修复预存失效测试 `test_provider_urls_accept_https_http_and_trim`：保留裸主机名 `https://intranet/authorize` 合法断言，`https:///only-path` 改为断言返回 400 且错误点名字段 `authorize_url`。

## 5. 验证

| 命令 | 结果 |
| --- | --- |
| 后端 `cargo fmt -- --check` | PASS（EXIT=0） |
| 后端精确单测 `saturating_time_helpers_never_panic`、`sys_log_retention_days_never_resolve_to_non_positive`、`recycle_auto_purge_illegal_values_fall_back_to_safe_side`、`effective_expire_secs_clamps_abnormal_values`、`test_generate_token_clamps_extreme_expire_hours`、`should_escalate_covers_all_branches`、`test_resolve_expiry`、`b473_policy_snapshot_matches_clamp_ceiling`、`project_runtime_state_covers_all_expiry_tiers`、`b397_cleanup_round_includes_job_log_branch`、`cleanup_inner_every_err_arm_records_failure_and_folds_outcome` | 11 条逐条 PASS（每次均 EXIT=0） |
| 后端模块单测 `common::datetime::tests` | **46 passed**，0 failed |
| 后端模块单测 `service::sys_pat_service::tests` | **10 passed**，0 failed |
| 后端模块单测 `service::sys_flow_service::tests` | **19 passed**，0 failed |
| 后端模块单测 `service::sys_oauth_service::tests::` | 修复后 **18 passed**，0 failed（修复前 17 passed / 1 failed） |
| 后端 i18n 单测 `every_i18n_key_literal_resolves_in_all_locales`、`locale_files_have_identical_key_sets` | 2 条均 PASS，双语 key 集合一致 |
| 后端 `cargo clippy --lib --tests -- -D warnings` | EXIT=0，零 warning |
| 前端测试 | 本轮无前端文件改动，未跑前端测试；前端保持 b536 提交基线 clean |
| 全量测试 | 按「每十轮一次」约定本轮只跑变化面与影响面，未跑全量；本机无 Redis 的环境限制沿用既有记录 |
| 文档门禁、手工守卫、graphify 与只读悬挂审计 | 结果见 §8 |

## 6. 同类横向检索

| 维度 | 检索键 | 命中与判定 |
| --- | --- | --- |
| 后端保留期清理 | `Duration::days`、`*_retention_days`、`delete_older_than`、`clean_*`、`auto_purge` 全仓检索 | 所有清理入口共 12 处生产站点已全部改用饱和 cutoff 助手；`log_file.rs` 既有 `checked_sub_signed` 保留；两处源码形状锁同步更新且仍约束读取 `retention_days` |
| 后端流程/配置时间加 | `Duration::hours`、`Duration::days`、`now +`、`timeout_hours`、`remind_escalate_days` 全仓检索 | 流程 4 处超时、升级判定与候选 cutoff 已修；JWT 签发改用共享钳制；OAuth 外部秒数改 `checked_add_seconds`；租户宽限期改 checked 加法 |
| 后端分钟/秒级外部值 | `Duration::minutes`、`Duration::seconds`、`silent_minutes`、`expires_in`、`window_minutes` 检索 | 告警静默期已修；OAuth `expires_in` 已修；`sys_oper_log` 告警窗口已由 handler 与配置读取 `clamp(1, 1440)` 限制，其余为常量窗口（24h、5m、23/25h、备份超时等）不需改 |
| 保留期配置归一化 | `effective_retention_days`、`frontend_vital_retention_days`、`RecycleConfig::retention_days` 检索 | 五类日志保留期与回收站保留期均补了极大值上限夹取；vital 档复用同一函数，不再存在绕过夹取的分支 |
| 外部响应时间解析 | `as i64` 与 `Duration::seconds`、`try_seconds` 检索 | 仅 OAuth token 交换的 `expires_in` 直接把外部 `u64` 转 `i64` 并加日期；已改为 `checked_add_seconds` 并返回 `None`，无第二处外部响应时间值直入日期运算 |
| 既有失效测试 | OAuth URL 测试、`url_check` 单测、`https:///` 检索 | `common::url_check` 已锁拒绝 `http:///path` 与 `https:///sector`；仅 OAuth 服务旧断言未同步；已改为双断言（裸主机名通过、畸形 URL 400 点名），模块测试恢复全绿 |

## 7. 已知边界

- 保留期极大正数在配置访问器层被夹到 36500 天（约 100 年）并打 WARN；实际清理时服务层仍以 `NaiveDateTime::MIN` 作为失败关闭截止点，直接传入零/负数不会删除数据。清理轮中真正存在的数据行删除仍按原谓词执行，未改变保留语义。
- 流程 `timeout_hours` 极大正数饱和到 `NaiveDateTime::MAX`，表示任务几乎不会到期；升级天数超出 `i64` 或 chrono 范围时视为永不升级而非立即升级。配置值本身未在启动时拒绝，仅做安全饱和。
- PAT 仅在请求的有效期无法表示时返回 400；正常 `max_expire_days` 裁剪行为与策略快照口径保持不变，前端上限仍读策略快照。`Some(0)` 仍表示永不过期。
- JWT `expire_hours` 继续允许 TOML 配置任意值，但签发与在线 TTL 均统一钳制到 `[1, 8760]` 并 WARN；对外表现与原 `effective_expire_secs` 完全一致，不改变合法配置行为。
- OAuth `expires_in` 超出 `i64`/chrono 范围时 `expires_at` 保留为空（未知到期），登录不中断；下游刷新策略按既有“无到期时间”语义处理。
- 租户宽限期仅对接近 `NaiveDateTime::MAX` 的库值饱和，不改变正常到期/宽限/停用三档判定。
- 本轮按每十轮一次约定未跑前后端全量测试；后端 Redis 集成测试本机无 Redis 未能执行；前端无改动因此未跑前端变化面。

## 8. 提交、悬挂提交与 graphify

- 后端代码提交：`622f4c053bacca62466b98958666e121b53f42a3` `fix(backend,b537): saturate extreme time calculations and clamp retention windows`（19 文件，+402/−62）；后端树 `9d3ba7de9479f9363368f4e41a471e2349c27448`。
- 前端：本轮无改动，保持 `9105ef02d0d8a3b7f8b23fccc1441369994171fd`（树 `a529d7b5938fc75d40fe9250cf0e431c57843513`）。
- 根仓文档首次提交：`8509bf22d39242200a01bcdae55d58eb7e9c5385` `fix(b537): saturate extreme time calculations and clamp retention windows`（本台账 + `CHANGELOG.md` + 后端子模块指针，3 文件 +167/−2，树 `6adc896b554a2c92487dd3b847952d868ab485bb`）；本条回填实测值与门禁结果后做第二次根仓文档提交。
- 文档门禁首次：`python scripts\run-gates.py --only doc --log _b537_docgate1.log` 为 **6 PASS / 0 FAIL / 1 UNRUN**（docgate 86.0s、dupdoc 0.7s、docdeltasynth 7.6s、docdelta UNRUN 0.2s、metricsdoc 0.6s、docnumsynth 1.4s、docnum 0.2s，共 97s）；`docdelta` 需在 `git commit` 前有未提交 `.md` 差异，故回填后复跑记录于本条末。
- graphify：根仓首次提交后执行 `graphify update .`（`_b537_graphify.log`），增量重提取 **32/2728** 个扫描文件（AST 缓存 0/71），重建 **45287 nodes / 94716 edges / 1676 communities**（b536 为 45254 / 94713 / 1715）；417 个已保存标签，1676 个社区按 hub 重命名 240 个；warning 为 55 个无受支持扩展名文件跳过、2 个 `.sql` 缺 `tree_sitter_sql`；`graphify-out/graph.json` **50,298,081 bytes**，产物被 `.gitignore` 忽略，不入库。
- 只读悬挂审计：本轮仅改后端与根仓文档、前端未改动，提交钩子未生成新的 lint-staged 备份；归档引用 `refs/archive/lint-staged-backups` 覆盖 baseline 登记 353 枚。只读运行 `python scripts\dangling_audit.py`（EXIT=0）：根仓不可达 **11**、后端 **4**、前端 **26**，合计 **41 枚**，基线一致，无新增不可达提交。
- 回填后文档门禁与手工守卫复跑：`python scripts\run-gates.py --only doc --log _b537_docgate2.log` **7 把全 PASS**（docgate 2.7s、dupdoc 0.7s、docdeltasynth 7.4s、docdelta 0.4s、metricsdoc 0.4s、docnumsynth 1.3s、docnum 0.2s，共 13s）；11 把手工文档守卫全部 **EXIT=0**（md_table_guard 547 份、doc_entry_glue_scan 547 份 0 粘连、doc_dup_guard 547 文件 0 红、md_surface 三把同面 547 份、doc_delta_guard 本轮 1 份 .md 差异 0 缺失/0 抄本、doc_baseline_check 基线一致、n_claim_check 471 份、doc_num_guard 一致、n_ref_check 未在册 0、eol_discipline 三仓 OK）。

## 9. 文件清单

- 修改：`stepby-axum/locales/en-US.yml`
- 修改：`stepby-axum/locales/zh-CN.yml`
- 修改：`stepby-axum/src/common/datetime.rs`
- 修改：`stepby-axum/src/common/tenant.rs`
- 修改：`stepby-axum/src/config/settings.rs`
- 修改：`stepby-axum/src/jwt/claims.rs`
- 修改：`stepby-axum/src/repository/sys_job_log.rs`
- 修改：`stepby-axum/src/scheduler/mod.rs`
- 修改：`stepby-axum/src/service/recycle_service.rs`
- 修改：`stepby-axum/src/service/sys_alert_service.rs`
- 修改：`stepby-axum/src/service/sys_audit_change_service.rs`
- 修改：`stepby-axum/src/service/sys_flow_service.rs`
- 修改：`stepby-axum/src/service/sys_frontend_error_service.rs`
- 修改：`stepby-axum/src/service/sys_logininfor_service.rs`
- 修改：`stepby-axum/src/service/sys_msg_service.rs`
- 修改：`stepby-axum/src/service/sys_oauth_service.rs`
- 修改：`stepby-axum/src/service/sys_oper_log_service.rs`
- 修改：`stepby-axum/src/service/sys_pat_service.rs`
- 修改：`stepby-axum/src/service/sys_web_hook_service.rs`
- 新增：`docs/optimization/quality-batch-537-2026-12-16.md`
- 修改：`CHANGELOG.md`