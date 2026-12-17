# 质量批次 b576 — PAT 凭据写并发与租户域名写闸、复活 CAS 治理

- 日期：2026-12-17
- 起点：根 `e3d1d40eddb20b0227853f62c62868797d525e9c` / 后端 `829c6d055248e2a0dc0be3690253a139132bfa0f` / 前端 `b2a66e38f14c5fca76fb430621c4aa02333b5c71`（三仓 clean，b575 终态）
- 性质：P1 PAT 凭据轮换/吊销并发覆盖与凭据复活、重复吊销假审计；P1 租户域名复活/启停/删除整行回写与级联竞态、验证命中已删行

## 1. 扫描取证

| 扫描面 | 结果 | 判定 |
| --- | --- | --- |
| `sys_pat_service.rs::rotate_ak` | 锁外读 `SysPat` 整行，转 `ActiveModel` 后在事务内 `base().update_conn(txn, am)` 整行回写；无写闸、无 `update_time` CAS、无 `rows_affected` 判据；并发 `revoke_ak` 清空 AK/SK 或 `revoke_mine` 置 `status='1'` 后，轮换拿旧快照回写会把凭据/状态覆盖回旧值；已吊销或已过期令牌仍可换出不可用的新 SK。 | 确认真实缺陷（P1 凭据复活/并发覆盖/错误语义） |
| `sys_pat_service.rs::revoke_ak` | 同样锁外读整行 + 整行 `update_conn`；重复调用即使两列已空也会再写 `update_time` 与 UPDATE 审计，非真幂等。 | 确认真实缺陷（P1 并发覆盖 + P2 幂等/审计噪声） |
| `sys_pat_service.rs::revoke_with_audit` | 吊销前快照在事务外读取，事务内 `revoke_conn` 只按 id/属主更新，不校验 `status='0'` 与影响行数；重复吊销仍成功并重复写 UPDATE 审计，审计 before 可能落后于并发轮换。 | 确认真实缺陷（P1 审计失真/重复记账） |
| `sys_pat_service.rs::create` | 已有 `pat_create_key(user_id)` 配额写闸，但锁键只覆盖「查配额 + 插入」，轮换/吊销无任何互斥。 | 确认写闸覆盖缺口 |
| `sys_tenant_domain_service.rs::add_locked` 复活分支 | 将锁内读到的软删行 `existing.into()` 整行转 `ActiveModel` 后 `base().update_conn(txn, am)` 无条件回写；无 `update_time` 快照 CAS，且租户删除/恢复的域名级联不持同一把 `tenant_domain_key`，并发时旧快照可覆盖级联删除时刻/字段。 | 确认真实缺陷（P1 域名复活覆盖/级联竞态） |
| `sys_tenant_domain_service.rs::change_status` | 事务内重读后仍用 `DomainActiveModel` + `base().update_conn`，无 `update_time` 快照 CAS、无 `rows_affected` 判据；并发删除可被写回状态，并发改其他字段时审计可能基于旧快照。 | 确认真实缺陷（P1 启停并发/审计） |
| `sys_tenant_domain_service.rs::verify_locked`（原 `verify`） | CAS 谓词只有 `domain_id` + `verify_status <> '1'`，缺 `del_flag='0'` 存活过滤；DNS 查询窗口内域名被软删后，迟到的验证仍会改已删行。 | 确认真实缺陷（P1 已删行被验证改写） |
| `sys_tenant_domain_service.rs::set_primary_locked` | 目标域名置主 `update_many` 未校验 `rows_affected`；并发删除后仍继续写 UPDATE 审计并返回成功。 | 确认真实缺陷（P1 假成功/假审计） |
| `sys_tenant_domain_service.rs::remove` | 删除前 `before` 快照在锁外取得，`soft_delete_conn` 只按 `domain_id + del_flag='0'` 更新，无 `update_time` 快照 CAS；等待锁期间的修改会写进失真的 DELETE 审计，跨服务级联删除不互斥。 | 确认真实缺陷（P1 审计失真/删除并发） |
| `sys_tenant_service.rs::remove` / `restore` | 租户级联软删/恢复 `sys_tenant_domain` 不抢 `tenant_domain_key`，与域名 add 复活/启停/删除并发时互相越过「读-判断-写」窗口。 | 确认真实缺陷（P1 跨服务级联竞态） |
| 写闸基线 | 已有 `pat_create_key`（按用户配额）与 `tenant_domain_key`（按租户，TTL 30s）；PAT 缺按令牌凭据写键，租户域名缺对 verify/change_status/remove 与租户级联的公开抢锁入口。 | 确认需补两处键/入口，不改既有键语义 |
| 守卫锚点基线 | `sys_pat_service::tests` 断言 `with_write_guard(` 1 次、`pat_create_key(` 1 次、`create_locked(` 2 次与 4 个凭据写方法同事务审计；`sys_tenant_domain_service::tests` 断言 `change_status` 部分列、`verify` CAS 与事件受 `affected>0` 约束、5 个写方法同事务审计、add/set_primary 各一处 `with_write_guard`。 | 已核对；本批保留全部语义锚点并同步登记 `_locked` 方法 |

## 2. 方案比较

| 方案 | 做法 | 结论 |
| --- | --- | --- |
| A. 只补 `rows_affected` 校验 | 保留事务外旧快照与整行 `update_conn`，仅判断是否 0 行 | 不采用：并发写入仍可被旧快照覆盖字段，审计 before 仍失真 |
| B. PAT 全局一把锁、租户域名继续只用 add/set_primary 锁 | 所有 PAT 共用全局锁；域名其他写入口只做 CAS | 不采用：PAT 全局锁无谓串行跨用户令牌；域名 verify/change_status/remove 与租户级联仍可越过窗口 |
| C. 按令牌凭据锁 + 按租户域名锁覆盖全部写入口；显式列更新 + `update_time` 快照 CAS + 存活过滤 + `rows_affected` 判据；租户删除/恢复共享域名锁（采用） | 新增 `pat_credential_key(pat_id)` 与 `acquire_tenant_domain(store, tenant_id)`；PAT 四个凭据写方法各自入口抢锁并委派 `_locked`；租户域名五入口全部经租户锁；verify 补存活过滤、remove 用事务内快照 CAS、set_primary 校验目标行数；i18n 补冲突文案 | **采用**：延续 b570–b575 范式，按资源分片保留并发度，成功响应字段不变，兼容存量 `update_time IS NULL` |

## 3. 落地（`stepby-axum` 7 文件 + 根仓台账/CHANGELOG）

### F1 PAT 凭据写闸、显式列 CAS 与幂等（`common/write_guard.rs`、`service/sys_pat_service.rs`）

- 新增 `pat_credential_key(pat_id)`（`lock:pat:cred:{pat_id}`）与 `PAT_CREDENTIAL_LOCK_TTL_SECS=30`；`SysPatService::with_credential_guard` 统一经 `with_write_guard` 抢闸（占用 429、存储不可用 fail-closed 503），锁存活到事务提交之后。
- `revoke_mine` / `revoke_by_admin` → `revoke_with_audit`（闸）→ `revoke_with_audit_locked`：事务内 `find_by_id_scoped_conn` 权威重读；`status='1'` 幂等语义改为 404（无变更不重复留痕）；`SysPat::update_many()` 显式写 `status='1'` + `update_time`，带属主/租户与 `status='0'` + `update_time` 快照条件，`rows_affected != 1` 回读区分 404/400 `error.pat.conflict`，成功后才写 UPDATE 审计。
- `rotate_ak` → `rotate_ak_locked`：闸内事务重读本人令牌；已吊销 400 `error.ak.ak_revoked`、已过期 400 `error.ak.expired`、无 AK 404 `error.ak.not_enabled`；仅显式更新 `secret_key` 与 `update_time`，CAS 命中 1 行才返回新明文并写审计；审计快照经敏感列脱敏，SK 密文不落审计。
- `revoke_ak` → `revoke_ak_locked`：闸内重读；AK/SK 已空直接成功（不写库、不推进 `update_time`、不重复审计）；否则显式列清空 `access_key`/`secret_key` + `update_time` 快照 CAS，审计与清空同事务。
- 移除 `PatRevokeParts` 事务外快照结构；`locales/zh-CN.yml` / `en-US.yml` 新增 `error.pat.conflict`。

### F2 租户域名全入口串行化、复活显式列 CAS 与级联同闸（`write_guard.rs`、`repository/sys_tenant_domain.rs`、`service/sys_tenant_domain_service.rs`、`service/sys_tenant_service.rs`）

- 新增 `acquire_tenant_domain` 公开抢锁助手（键/TTL 复用 `tenant_domain_key`/`TENANT_DOMAIN_LOCK_TTL_SECS`，429/503 口径与 `acquire_rbac_bind` 相同）。
- `add` 复活分支不再 `existing.into()` + `update_conn`：改 `SysTenantDomain::update_many()` 显式写 `domain_type`/`is_primary`/`verify_status`/`verify_token`/`verified_at`/`status`/`del_flag`/`update_by`/`update_time`/`remark`，过滤 `domain_id + tenant_id + del_flag='2'` 与 `update_time` 快照 CAS；命中 0 行返回 400 `error.tenant.domain_write_conflict`；成功回读活跃行后写 UPDATE 审计。
- `verify` 拆公开入口（scope + 活跃探针 + `acquire_tenant_domain`）与 `verify_locked`；CAS UPDATE 补 `del_flag='0'` 存活过滤，已删行不再被改写或触发证书事件；错误映射统一走 `map_domain_tx_error`（业务错误保留，连接错误 500 `tx_failed` + source）。
- `change_status` 拆入口 + `change_status_locked`：入口校验 scope 与探针后抢租户锁；事务内重读活跃行，显式列 + `update_time` 快照 CAS + 存活过滤，落空回读区分 404/400，成功后构造精确 after 快照写 UPDATE 审计，再失效 host 缓存。
- `remove` 拆入口 + `remove_locked`：入口抢租户锁；事务内权威重读活跃行并以 `before.update_time` 调 `soft_delete_conn` 快照 CAS（仓储签名补 `Option<NaiveDateTime>`），落空区分 404/400；成功后才写 DELETE 审计、失效缓存并按原逻辑发 `cert.remove`。
- `set_primary_locked` 目标置主补 `update_time` 快照 CAS 与 `rows_affected != 1` 回滚 + 400 `error.tenant.domain_write_conflict`，不再写假成功审计。
- `SysTenantService::remove` / `restore` 在 `ensure_platform_operator` 后持 `acquire_tenant_domain(store, tenant_id)`，租户级联软删/恢复与域名管理全部写入口共用同一租户闸；`locales` 新增 `error.tenant.domain_write_conflict`。

### F3 测试与守卫

- PAT 新增形状锁 `credential_mutations_share_the_per_token_guard`（`pat_credential_key(` 1 处、三写入口均走 `with_credential_guard`）并更新配额闸计数为 2（create + 凭据闸 helper）、审计登记表改登记 `_locked` 方法。
- PAT 新增真迁移库回归 `b576_pat_credential_rotate_revoke_idempotent_and_locked`：创建 AK/SK → 轮换仅改 `secret_key/update_time` 且新 SK 可验签 → 越权 404 → 预占凭据闸 429 且零改动 → 吊销 AK 清空并留痕 → 重复吊销 AK 幂等不推进时间/不重复审计 → 重复吊销令牌 404 且单条审计 → 已吊销令牌轮换 400。
- 租户域名更新形状锁：启停断言显式列 + 快照 CAS + 存活过滤；`cert_issue` 守卫锚定 `verify_locked`；审计登记表登记五个 `_locked` 方法；新增 `all_domain_writes_are_serialized_with_explicit_column_updates`（生产码零 `update_conn(`、verify/change_status/remove 均先 `acquire_tenant_domain`、add/set_primary 两处 `with_write_guard` 保持）。
- 租户域名新增真迁移库回归 `b576_domain_revive_cas_change_status_locked_and_remove_idempotent`：软删行 add 复活保留主键/create_* 且重置验证态与主标记 → 预占租户域名闸 change_status 429 零改动 → 启停只改状态列并保留验证/备注字段、审计 +1 → remove 快照 CAS 改名软删 + 单条 DELETE 审计 → 重复删除 404 不重复审计。

## 4. 验证

| 命令 | 结果 |
| --- | --- |
| 后端 `cargo test --lib 'service::sys_pat_service::'` | 18 passed、0 failed（首轮形状锁计数/签名锚点失败已修复后复跑 0 failed） |
| 后端 `cargo test --lib 'service::sys_tenant_domain_service::'` | 14 passed、0 failed（含新增真迁移库回归与 b576 形状锁） |
| 后端 `cargo test --lib 'service::sys_tenant_service::'` | 22 passed、0 failed（remove/restore 新持租户域名闸未破坏既有单测） |
| 后端 `cargo test --lib 'common::write_guard::'` | 18 passed、0 failed |
| 后端 `cargo test --lib 'common::i18n::'` | 26 passed、0 failed（新增中英文案键影响面） |
| 后端 `cargo test --lib 'handler::api_contract_guard::'` | 24 passed、0 failed |
| 后端 `cargo test --lib 'handler::status_enum_guard::'` | 5 passed、0 failed |
| 后端 `cargo test --lib 'handler::identity_trim_guard::'` | 8 passed、0 failed |
| 后端 `cargo test --lib 'handler::json_id_list_cap_guard::'` | 6 passed、0 failed |
| 后端 `cargo test --lib 'handler::contact_format_guard::'` | 5 passed、0 failed |
| 后端 `cargo test --lib 'handler::sort_range_guard::'` | 4 passed、0 failed |
| 后端 `cargo test --lib 'integration_tests::rbac_binding_integrity::' -- --skip test_b338` | 2 passed、0 failed |
| 后端 `cargo fmt -- --check` | FMT_EXIT=0 |
| 后端 `cargo clippy --all-targets -- -D warnings` | CLIPPY_EXIT=0，零 warning |
| 后端完整集成套件 | 按每十轮全量约定本轮未跑；依赖本机 Redis 6379 的 HTTP/集群集成用例沿用环境边界未执行，本批以真迁移 SQLite + `LocalStore` 服务回归覆盖变更链路 |
| 前端 | 本批未改前端文件，无需前端测试 |

## 5. 同类横向检索

| 维度 | 检索键 | 命中与判定 |
| --- | --- | --- |
| PAT/租户域名生产写路径 | `sys_pat_service.rs` / `sys_tenant_domain_service.rs` 中 `base().update_conn(` | 两服务生产代码均已清零；PAT 轮换/吊销 AK 与域名复活/启停全部显式列 + 快照 CAS + 行数判据 |
| PAT 凭据入口 | `rotate_ak` / `revoke_ak` / `revoke_mine` / `revoke_by_admin` / `revoke_with_audit` | 三个公/私入口全部经 `with_credential_guard`；`create` 配额闸保持独立按用户分片；`touch_last_used` 只写 `last_used_at`，不会覆盖凭据列；`delete_user` 清理属用户级删除路径，无嵌套调用凭据闸 |
| 租户域名写入口 | `add` / `set_primary` / `verify` / `change_status` / `remove` 与 `SysTenantService::remove/restore` | 五入口 + 两级联全部经 `tenant_domain_key`（按租户）；`list/resolve_tenant_id_by_domain` 只读不持写闸；`soft_delete` 仓储调用面已同步新签名 |
| 锁序与嵌套 | `acquire_tenant_domain`、`with_write_guard`、`rbac_bind`、`tenant_domain_key` | 租户删除/恢复在入口先持域名闸，内部不再持 `rbac_bind` 或 `tenant_domain_key`；域名入口不调用租户删除/恢复；无锁序环 |
| 审计接线 | `api_contract_guard.rs::SNAPSHOT_WIRING`、两服务 `audit_snapshot::snapshot_or_null(` | `sys_pat_service.rs` 维持 2 处（create 1 + 吊销 1），`sys_tenant_domain_service.rs` 维持 2 处（add 1 + remove 1），与登记表一致 |
| 同族剩余候选（后续批次登记） | `base().update_conn(` 生产代码（测试断言字符串与已迁移 helper 不计） | 18 → 14 处：`sys_tenant_service` 5、`sys_user_service` 4、`sso_service` 2、`sys_msg_service` 2、`gen_table_service` 1；`sys_dict_service`(2)、`sys_notice_service`(1)、`sys_menu_service`(1) 的命中均为测试断言字符串，不计生产；本批不改动未治理候选，登记为后续扫描输入 |
| 前端与处理器 | `handler/sys_pat_handler.rs`、`handler/sys_tenant_domain_handler.rs`、`handler/sys_tenant_handler.rs`、`stepby-vue` | 处理器按 `ServiceError` 透传 400/404/429，成功响应字段不变；前端未改，错误 `message` 沿用统一响应链路 |

## 6. 已知边界

- 本机未安装/未启动 Redis 6379，依赖 `TestContext` 的 HTTP 集成套件（`sys_pat` / `tenant_domain_self_service` / `write_guards` / `test_b338_*`）沿用已知环境边界未执行；本批以真迁移 SQLite + `LocalStore` 对同一服务链路做零 mock 回归。
- `pat_credential_key` 与 `tenant_domain_key` 均为共享态租约锁，TTL 30s 只兜持锁方崩溃；正常路径显式释放并持有到事务提交之后。若租约过期或外部脚本绕过服务直写数据库，PAT/域名写仍由 `update_time` 快照 CAS + 存活过滤 + `rows_affected` 判据兜底并返回 400 冲突提示刷新。
- PAT 重复吊销令牌/重复吊销 AK 的幂等口径：重复吊销令牌返回 404 且不追加 UPDATE 审计（与部门/菜单/域名重复删除 404 一致）；重复吊销 AK 返回成功且不改 `update_time`、不追加审计。已吊销令牌轮换返回 400 `error.ak.ak_revoked`，已过期返回 400 `error.ak.expired`，不产出不可用新凭据。
- 租户域名验证 `verify` 在持租户域名闸期间执行 DNS TXT 查询（超时上限 5s），同租户域名管理在此期间最多等待租约后返回 429；这是为保证「读 DNS 结果 → CAS 写 → 失效缓存」整窗串行所接受的代价。
- 租户删除/恢复全程持租户域名闸并覆盖其原有多次事务与缓存失效；该路径原本就较重，本批未重构其事务边界，仅在其入口补共享闸以消除与域名管理写入口的竞态。
- 本批未改前端文件，前端 HEAD 维持 `b2a66e38f14c5fca76fb430621c4aa02333b5c71`，不触发 lint-staged 备份。

## 7. 提交、悬挂提交与 graphify

- 起点基线三仓 clean：根 `e3d1d40eddb20b0227853f62c62868797d525e9c`、后端 `829c6d055248e2a0dc0be3690253a139132bfa0f`、前端 `b2a66e38f14c5fca76fb430621c4aa02333b5c71`。
- 后端提交 `11dad6dbe7645c365c167d123dea8114e5da5a5d` `fix(backend,b576): serialize PAT and tenant domain writes with CAS`（7 文件 +1041/−246）。
- 根仓首提交 `cbbb9187d5c645651d71293a78b89d31e163d698` `docs(quality,b576): record PAT and tenant domain write governance batch`；根仓 `ls-tree HEAD stepby-axum stepby-vue` 指向 `11dad6dbe7645c365c167d123dea8114e5da5a5d` / `b2a66e38f14c5fca76fb430621c4aa02333b5c71`，与两子仓 HEAD 一致。
- 收尾复跑在追加本段与收尾记录形成的未提交 .md 差异上执行，使 `docdelta` 有真实判据对象。

### 收尾记录

- 根仓首提交 `cbbb9187d5c645651d71293a78b89d31e163d698` `docs(quality,b576): record PAT and tenant domain write governance batch` 已落库；收尾复跑在追加本段形成的未提交 .md 差异上执行，使 `docdelta` 有真实判据对象。
- 文档门禁 `python scripts\run-gates.py --only doc --log _b576_docgate.log`：PASS 7 / FAIL 0 / UNRUN 0（`docgate` 211.4s、`dupdoc` 1.4s、`docdeltasynth` 8.0s、`docdelta` 0.5s、`metricsdoc` 0.8s、`docnumsynth` 1.6s、`docnum` 0.2s，共 224s，7 项全 EXIT=0；`docdelta` 采集到 1 份未提交 .md 差异（新增 2 行 / 删除 1 行）并判定 R1 0 处 / R2 0 处）。
- 11 项手工守卫全部 EXIT=0：`md_table_guard.py`、`doc_heading_guard.py`、`doc_entry_glue_scan.py --gate`、`doc_dup_guard.py --gate`、`md_surface.py --consistency`、`doc_delta_guard.py`、`doc_baseline_check.py --gate`、`n_claim_check.py`、`doc_num_guard.py`、`n_ref_check.py --gate`、`eol_discipline.py`（收尾记录写入后复跑仍全部 EXIT=0）。
- graphify 已执行 `graphify update . *> _b576_graphify.log`（EXIT=0）：增量重提取 20/2777 个扫描文件，重建 46394 nodes / 96305 edges / 1719 communities（b575 为 46355 / 96207 / 1716）；保留 386 saved labels、社区集合变化后按 hub 重命名 285 个 community；warning 为 55 个不支持扩展跳过、2 个 `.sql` 缺 `tree_sitter_sql`；`graphify-out` 已被 ignore。
- 悬挂审计初判与终检均 EXIT=0：不可达 43 枚（根仓 11、后端 6、前端 26），archived 375 枚，无新增不可达提交；前端无代码改动，未产生新的 lint-staged 备份。
- 终态核验：三仓 `git status --short` 均空；根仓 `git ls-tree HEAD stepby-axum stepby-vue` 分别指向 `11dad6dbe7645c365c167d123dea8114e5da5a5d` / `b2a66e38f14c5fca76fb430621c4aa02333b5c71`，与子仓 HEAD 一致。

## 8. 文件清单

- 修改：`stepby-axum/locales/zh-CN.yml`
- 修改：`stepby-axum/locales/en-US.yml`
- 修改：`stepby-axum/src/common/write_guard.rs`
- 修改：`stepby-axum/src/repository/sys_tenant_domain.rs`
- 修改：`stepby-axum/src/service/sys_pat_service.rs`
- 修改：`stepby-axum/src/service/sys_tenant_domain_service.rs`
- 修改：`stepby-axum/src/service/sys_tenant_service.rs`
- 新增：`docs/optimization/quality-batch-576-2026-12-17.md`
- 修改：`CHANGELOG.md`