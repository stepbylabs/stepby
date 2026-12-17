# 质量批次 b575 — 部门与菜单管理写并发、关联闸、软删幂等与权限查重口径治理

- 日期：2026-12-17
- 起点：根 `73f8bd9acaaf402abb7df132109a782d2bd19175` / 后端 `7ae7d2ec4a18cdc1a61b726935084ecd8749f69f` / 前端 `b2a66e38f14c5fca76fb430621c4aa02333b5c71`（三仓 clean，b574 终态）
- 性质：P1 部门/菜单写并发覆盖、复活与软删重复记账、部门删除与 RBAC 关联写入竞态 + P2 权限查重口径、批量排序改写已删行

## 1. 扫描取证

| 扫描面 | 结果 | 判定 |
| --- | --- | --- |
| `service/sys_dept_service.rs::edit_dept_locked` | 事务内用 `existing.into()` 把锁内读到的整行转 `ActiveModel`，再 `base().update_conn(txn, am)` 无条件整行更新；无 `update_time` 快照 CAS、存活过滤与 `rows_affected` 判据。并发 `update_dept_sort` 改了 `order_num` 会被旧快照覆盖，并发软删后仍返回成功并写 UPDATE 审计。 | 确认真实缺陷（P1 部门并发覆盖/复活/审计失真） |
| `sys_dept_service.rs::delete_dept` | 锁外读取 `existing` 后在事务内继续使用该旧行：审计前快照可能落后于等待树闸期间发生的编辑；软删用 `existing.into()` 整行回写，会把旧字段一并写回；无存活过滤/行数校验，并发双删第二个仍会命中并重复写 DELETE 审计。删除只持 `dept_tree_key`，未与用户新增/编辑、角色数据权限等持 `rbac_bind` 的 `sys_role_dept` / `sys_user_dept` 写入互斥。 | 确认真实缺陷（P1 删除幂等/审计快照/关联完整性） |
| `sys_dept_service.rs::update_dept_sort` | 租户归属预检 `find_many` 取含软删全集；`repository/sys_dept.rs::update_sort_conn` 只按 `dept_id` 更新，已软删部门仍会被改写 `order_num` / `update_by` / `update_time`。 | 确认真实缺陷（P2 排序污染回收站快照） |
| `service/sys_menu_service.rs::edit_menu_locked` | 同样使用 `existing.into()` + 无条件 `base().update_conn`，无 CAS/存活/行数校验；并发批量排序会被旧快照回滚。此外 perms 查重排在 `menu_type` 白名单与 `apply_menu_type_rules` 之前：把目录（M）请求里注定被清空的 `perms` 也拿去撞库，合法改目录会被误报「权限标识已存在」。 | 确认真实缺陷（P1 菜单并发覆盖 + P2 权限查重口径） |
| `sys_menu_service.rs::delete_menu` | 锁外 `existing` 在事务内作为快照与整行回写来源，等待 `nav_cascade` / `menu_tree` / `rbac_bind` 期间的编辑会被旧行覆盖；无存活过滤/行数校验，重复删除第二次仍成功并重复写 DELETE 审计；子菜单计数用 `find_many_conn(txn, child_select).await?.len()` 把整行搬进内存。既有闸序 cascade→menu_tree→rbac_bind→事务与租户导航级联必须保留。 | 确认真实缺陷（P1 菜单删除幂等/并发 + P2 子菜单计数） |
| `repository/sys_menu.rs::update_sort_conn` | 只按 `menu_id` 更新，软删菜单仍会被批量排序改写。 | 确认真实缺陷（P2 排序污染回收站快照） |
| 部门/菜单仓储活跃读 | `repository/sys_dept.rs` 缺少活跃点查、事务内活跃点查与活跃批量读；`repository/sys_menu.rs` 的 `find_by_id` 已是活跃读但缺少事务内活跃回读供 CAS 落空判别与删前权威复核。 | 确认真实缺陷（P2 写路径缺少统一存活口径） |
| 共享写闸与调用方基线 | `SysDeptService` / `SysMenuService` 均已持 `Arc<dyn SharedStore>`；`dept_tree_key`（按租户分片）与 `menu_tree_key`（全局）、`nav_cascade_key`、`rbac_bind` 均已存在；用户新增/编辑、角色数据权限、菜单删除等 RBAC 关联写入口持 `rbac_bind`。部门删除复用现有 `rbac_bind` 并排在树键之后即可与关联写者互斥，无需新增锁键。 | 复用现有写闸，不改锁键空间 |
| 守卫锚点基线 | `sys_dept_service::tests::dept_tree_three_writers_share_one_guard_key` 断言 `edit_dept_locked(` 2 次、`add_dept_locked(` 2 次、`with_write_guard(` 2 次、`dept_tree_key(` 3 次、`acquire_named_lock(` 1 次，且删除体保留 `dept_tree_key(existing.tenant_id)`；`sys_menu_service` 形状锁断言删除体闸序与 `sys_tenant_menu::Entity::update_many()` 级联；`api_contract_guard` 要求两服务各保留至少 2 处 `audit_snapshot::snapshot_or_null(`；`rbac_binding_integrity` 登记表要求写入口持闸早于 `transaction::<`。 | 已核对；本批改动全部保留锚点并扩展部门删除登记 |

## 2. 方案比较

| 方案 | 做法 | 结论 |
| --- | --- | --- |
| A. 只补 `rows_affected` 校验 | 保留 `existing.into()` 整行回写与旧快照，仅判断影响行数 | 不采用：并发软删可被行数拦住，但并发排序/编辑仍会被旧快照静默覆盖，审计前快照仍可能失真 |
| B. 为部门/菜单各新增独立全局写闸 | 不复用既有树键与 `rbac_bind` | 不采用：部门树写/菜单树写已有专门树键，RBAC 关联写已有 `rbac_bind`，新键会失去与既有写者的互斥并扩大锁序面 |
| C. 让批量排序也抢树键 | `update_dept_sort` / `update_menu_sort` 全程持树锁 | 不采用：排序不改树结构、不改权限键，持全局树键会把批量调序与所有编辑串行化；改由仓储存活过滤 + 编辑/删除的 `update_time` 快照 CAS 兜底，并发调序导致编辑 CAS 落空时返回 400 冲突提示刷新重试 |
| D. 写路径统一活跃重读 + 显式列更新 + `update_time` 快照 CAS + 存活过滤 + `rows_affected == 1`；部门删除追加 `rbac_bind`（树键 → RBAC 闸）；删除快照改在闸内事务取活跃行；排序 SQL 补存活过滤并保留 silent skip；菜单查重改按归一后的有效 perms（采用） | 采用方案 | **采用**：延续 b570–b574 范式；不改变成功响应与既有锁键空间，兼容存量 `update_time IS NULL`、NULL `del_flag` 存活口径与重复删除 404 语义 |

## 3. 落地（`stepby-axum` 7 文件 + 根仓台账/CHANGELOG）

### F1 部门仓储活跃读、写 CAS 与关联闸（`repository/sys_dept.rs`、`service/sys_dept_service.rs`）

- 仓储新增 `find_active_by_id`、`find_active_by_id_conn`、`find_active_by_ids`，全部经 `del_flag_alive_condition`（NULL-safe）；`update_sort_conn` 补同一存活谓词，已软删行返回 0 行且不再改写 `order_num` / `update_by` / `update_time`。
- 新增 `map_dept_tx_error`：事务闭包统一返回 `ServiceError`，保留业务错误，仅把连接层错误折成 500 `error.common.tx_failed` 并保留 `with_source`。
- `edit_dept` / `edit_dept_locked`：锁外读只用于锁键分片且改走活跃点查；闸内改走 `find_active_by_id`；显式 `SysDeptActiveModel` 仅写 `parent_id`、`ancestors`、可选的 `dept_name`/`order_num`/`leader`/`phone`/`email`/`status`、`update_by`、`update_time`，完整保留 `tenant_id`/`create_*`/`leader_user_id`/`del_flag`；事务内 `SysDept::update_many()` + `UpdateTime` 快照条件（`Some(eq)` / 存量 `None(is_null)`）+ 存活过滤 + `rows_affected != 1` 回读活跃行区分 400 `error.dept.conflict` / 404 `error.dept.not_found`；回读 `updated` 后写 UPDATE 审计并执行父变更的递归 ancestors 更新。
- `delete_dept`：锁外只取分片键与提前拒绝明显越权；随后按 `dept_tree_key(existing.tenant_id)` → `rbac_bind` 顺序持锁（与菜单删除同纪律，无反向嵌套调用方）；事务内权威重读活跃行、复核租户、校验子部门/角色/用户关联后，取闸内 `before_snapshot` 与 `update_time` 快照，显式写 `del_flag='2'`、`update_by`、`update_time` + 存活过滤 + `rows_affected == 1`；落空回读区分 400 `error.dept.conflict` / 404；成功后才物理清理 `sys_user_dept` 并写 DELETE 审计；重复删除第二次闸内重读为 None ⇒ 404，不重复记账。
- `update_dept_sort`：租户归属预检改为 `find_active_by_ids`，只对仍存活的目标判租户；`update_sort_conn` 未命中/已删保持 silent skip。

### F2 菜单仓储活跃读、写 CAS、删除幂等与权限查重口径（`repository/sys_menu.rs`、`service/sys_menu_service.rs`）

- 仓储新增 `find_active_by_id_conn`（NULL-safe 存活读）；`update_sort_conn` 补存活过滤，软删菜单不再被批量排序改写。
- 新增 `map_menu_tx_error` 与 `ensure_perm_available` 单一查重出口；`add_menu_locked` 的查重改调 `ensure_perm_available(perms_val.as_deref(), None)`（只按归一后的有效 perms 判定）。
- `edit_menu_locked`：改走活跃读；先做 `menu_type` 白名单与 `apply_menu_type_rules`，再调用 `ensure_perm_available(perms_val.as_deref(), Some(dto.menu_id))`——目录（M）已清空 perms，不再被残留的已占用 perms 误拦；显式 `SysMenuActiveModel` 仅写 `parent_id`、`menu_type`、`path`、`component`、`perms`、可选的名称/排序/query/route_name/yn 旗标/visible/status/icon/i18n_key/remark、`update_by`、`update_time`，保留 `create_*`/`del_flag`/缺省字段；事务内 `SysMenu::update_many()` + `UpdateTime` 快照 CAS + 存活过滤 + 行数校验，落空回读区分 400 `error.menu.conflict` / 404 已删；回读后写 UPDATE 审计，提交后全量失效权限缓存。
- `delete_menu`：闸外仅快速 404；保留 cascade→menu_tree→rbac_bind→事务闸序；事务内 `find_active_by_id_conn` 权威重读，子菜单计数改 `count_conn(txn, child_select)` 下推 SQL，角色分配校验后取闸内快照与 CAS 基线，显式列软删 + 存活过滤 + `rows_affected == 1`；落空区分 400/404；成功后才写 DELETE 审计、清理 `sys_role_menu` 并级联软删 `sys_tenant_menu`（保留 b341/b350 语义与 `update_time` 回填）；重复删除返回 404。
- `update_menu_sort`：仓储存活过滤后保持 silent skip。

### F3 文案、守卫登记与测试

- `locales/zh-CN.yml` / `locales/en-US.yml` 新增 `error.dept.conflict` 与 `error.menu.conflict` 中英文文案。
- `integration_tests/rbac_binding_integrity.rs`：`cases` 数组 22 → 23，新增 `sys_dept_service::delete_dept`（`acquire_rbac_bind` 早于 `transaction::<`）登记。
- 新增真迁移库回归 `b575_dept_writes_cas_delete_audit_and_sort_alive_only`：新增/部分编辑保留缺省字段并推进 `update_time`；换父后后代 ancestors 同步；删除子部门后重复删除 404 且仅 1 条 DELETE 审计；已删行排序零副作用（`order_num` 与 `update_time` 均不变）；存活行排序生效；`rbac_bind` 被占时删除 429 且行不动，释放后删除成功且仅 1 条 DELETE 审计。
- 新增真迁移库回归 `b575_menu_writes_cas_perm_scope_delete_idempotent_and_sort_alive_only` 与形状锁 `b575_menu_delete_counts_via_sql_and_never_full_row_updates`：新增/重复 perms 400；部分编辑保留全部缺省字段；目录 M 携带已占用 perms 不再误报且落库 perms/component 归一为 None；C 菜单撞 perms 编辑 400 且原值不变；删除菜单重复删除 404 且仅 1 条 DELETE 审计；已删菜单排序零副作用；存活菜单排序生效；`rbac_bind` 被占 429 零改动；形状锁确认子菜单计数不再用 `find_many_conn(txn, child_select)`、生产码无 `base().update_conn(txn, am)`、编辑/删除均有 `rows_affected != 1` 判据且编辑查重基于归一后的 perms。

## 4. 验证

| 命令 | 结果 |
| --- | --- |
| 后端 `cargo test --lib 'service::sys_dept_service::'` | 7 passed、0 failed（4.82s；原 6 + 新增 1） |
| 后端 `cargo test --lib 'service::sys_menu_service::'` | 6 passed、0 failed（4.34s；原 4 + 新增 2） |
| 后端 `cargo test --lib 'repository::sys_dept::'` / `'repository::sys_menu::'` | 无独立仓储测试被过滤命中，EXIT=0、0 failed（仓储行为在服务回归的真实迁移库上覆盖） |
| 后端 `cargo test --lib 'handler::api_contract_guard::'` | 24 passed、0 failed（9.67s；两服务快照接线各维持 2 处） |
| 后端 `cargo test --lib 'integration_tests::rbac_binding_integrity::' -- --skip test_b338` | 2 passed、0 failed（0.02s；新增部门删除登记后静态守卫全绿） |
| 后端 `cargo test --lib 'handler::status_enum_guard::'` | 5 passed、0 failed（1.15s） |
| 后端 `cargo test --lib 'handler::identity_trim_guard::'` | 8 passed、0 failed（1.46s） |
| 后端 `cargo test --lib 'handler::json_id_list_cap_guard::'` | 6 passed、0 failed（1.44s） |
| 后端 `cargo test --lib 'handler::contact_format_guard::'` | 5 passed、0 failed（7.29s） |
| 后端 `cargo test --lib 'handler::sort_range_guard::'` | 4 passed、0 failed（2.69s） |
| 后端 `cargo test --lib 'common::i18n::'` | 26 passed、0 failed（3.08s；新增中英文案键影响面） |
| 后端 `cargo test --lib 'common::write_guard::'` | 18 passed、0 failed（8.05s） |
| 后端 `cargo test --lib 'common::batch_ids::'` | 9 passed、0 failed（1.63s） |
| 后端 `cargo test --lib 'integration_tests::sys_menu_dept::'` | 0 passed、4 failed（17.55s；4 个用例均在 `TestContext::new` 连接本机 Redis 6379 时 5s 超时，未进入业务断言，沿用已知环境边界） |
| 后端 `cargo fmt -- --check` | FMT_EXIT=0 |
| 后端 `cargo clippy --all-targets -- -D warnings` | CLIPPY_EXIT=0，零 warning |
| 后端完整集成套件 | 按每十轮全量约定本轮未跑；Redis 6379 未启动导致 `sys_menu_dept` 4 个与 `test_b338_*` 4 个集成用例无法执行，本批以真迁移 SQLite + `LocalStore` 服务回归覆盖变更链路 |
| 前端 | 本批未改前端文件，无需前端测试 |

## 5. 同类横向检索

| 维度 | 检索键 | 命中与判定 |
| --- | --- | --- |
| 部门/菜单服务生产写路径 | `sys_dept_service.rs` / `sys_menu_service.rs` 中 `base().update_conn(` | 两服务生产代码均已无整行 `base().update_conn`（仅测试断言字符串保留反例 needle）；部门 `edit_dept_locked`/`delete_dept` 与菜单 `edit_menu_locked`/`delete_menu` 全部显式列 + `update_time` CAS + 存活过滤 + `rows_affected` 判据 |
| 部门/菜单仓储排序 | `sys_dept.rs::update_sort_conn`、`sys_menu.rs::update_sort_conn` | 两处均补 `del_flag_alive_condition`；调用方 `update_dept_sort` 预检按活跃行取租户；silent skip 语义保持 |
| 部门删除关联面 | `SysRoleDept::find`、`SysUser::find`、`SysUserDeptRepository::delete_by_dept_id_conn` 与用户/角色写入口 | 用户新增/编辑与角色数据权限均持 `rbac_bind`；部门删除持 `dept_tree_key → rbac_bind` 且事务内校验/删除/清理同事务；`rbac_binding_integrity` 登记表新增该入口并修正数组长度 23 |
| 菜单删除关联面 | `count_conn` 子菜单计数、`role_menu_repo.count_by_menu_id_conn`、`delete_by_menu_id_conn`、`sys_tenant_menu::Entity::update_many()` | 子菜单计数已下推 SQL；闸序 cascade→menu_tree→rbac_bind→事务保持不变；租户导航级联与 b456 删除时刻回填仍在同一事务；`sys_tenant_menu.del_flag` 迁移定义为 `NOT NULL DEFAULT '0'`，保留 `.ne("2")` 口径 |
| 权限标识唯一性 | `ensure_perm_available` 全部调用点 | 仅 `add_menu_locked` 与 `edit_menu_locked` 两处调用，均在 `menu_tree_key` 闸内且传入归一后的 `perms_val`；仓内无菜单权限标识数据库唯一索引，依靠闸内查重串行化，未改表结构 |
| 审计快照接线 | `api_contract_guard.rs::SNAPSHOT_WIRING` 与两服务 `audit_snapshot::snapshot_or_null(` | `sys_dept_service.rs` 仍为 2 处（edit 1 + delete 1），`sys_menu_service.rs` 仍为 2 处（edit 1 + delete 1），与登记表一致；`handler::api_contract_guard::` 24 passed |
| 守卫锚点 | `dept_tree_three_writers_share_one_guard_key`、`delete_menu_holds_the_nav_cascade_gate_in_consistent_order`、`delete_menu_cascades_tenant_nav_refs_in_same_transaction`、`status_enum_guard`、`identity_trim_guard`、`sort_range_guard`、`contact_format_guard` | `edit_dept_locked(` 2 / `add_dept_locked(` 2 / `with_write_guard(` 2 / `dept_tree_key(` 3 / `acquire_named_lock(` 1 均保持；`dept_tree_key(existing.tenant_id)` 保留；菜单删除体保留级联块与闸序；两服务 `ensure_yn_*`、`trim_*`、`ensure_order_nums_in_range`、`validate_phone_by_region` 计数全部通过对应守卫 |
| 同族剩余候选（后续批次登记） | `base().update_conn(` 生产代码（测试断言字符串与已迁移 helper 不计） | 仍命中 18 处：`sys_user_service` 4、`sys_tenant_service` 5、`sys_tenant_domain_service` 2、`sso_service` 2、`gen_table_service` 1、`sys_pat_service` 2、`sys_msg_service` 2；本批不改动，登记为后续扫描输入 |
| 处理器与前端 | `handler/sys_dept_handler.rs`、`handler/sys_menu_handler.rs`、`stepby-vue` | 处理器按既有 `ServiceError` 透传 400/404/429，未改成功响应字段；前端未改，错误 `message` 沿用统一响应链路 |

## 6. 已知边界

- 本机未安装/未启动 Redis 6379，`integration_tests::sys_menu_dept::` 的 4 个用例与 `rbac_binding_integrity` 的 4 个 `test_b338_*` 在 `TestContext::new` 连接 Redis 时即超时，未进入业务断言；完整集成套件按每十轮全量约定本轮未跑，本批以真迁移 SQLite + `LocalStore` 的服务回归覆盖新增写路径、删除幂等、排序存活过滤与写闸占用 429。
- `dept_tree_key` 与 `rbac_bind` 均为共享态租约锁，TTL 仅兜持锁进程崩溃止损；租约失效或存在绕过锁的外部写入时，编辑/删除仍由 `update_time` 快照 CAS + 存活过滤 + `rows_affected == 1` 兜底并返回 400 冲突提示刷新重试，不会静默覆盖或复活软删行。
- 部门删除新增 `dept_tree_key → rbac_bind` 锁序；菜单删除维持 `nav_cascade_key → menu_tree_key → rbac_bind`。全仓不存在先持 `rbac_bind` 再调用部门/菜单写入口的嵌套路径，无锁序环；后续若新增跨域写入口必须沿用该顺序。
- 批量排序不持树键（见 §2 方案 C）：排序与编辑/删除并发时，排序本身只改 `order_num/update_by/update_time` 且跳过已软删行；编辑/删除的 CAS 若因排序推进了 `update_time` 而落空则返回 400 `error.dept.conflict` / `error.menu.conflict`，由客户端刷新后重试。
- 菜单权限标识唯一性没有数据库唯一索引（与既有基线一致），依赖 `menu_tree_key` 闸内查重；外部脚本绕过服务直写数据库仍可能制造重复 perms，本批未改表结构。
- 审计快照在闸内事务中取权威存活行，删除/编辑失败回滚不会留下假 UPDATE/DELETE 审计；重复删除第二次为 404 且不追加审计。新增 `error.dept.conflict` / `error.menu.conflict` 仅影响并发冲突错误文案，成功响应形态不变。
- 本批未改前端文件，前端 HEAD 维持 `b2a66e38f14c5fca76fb430621c4aa02333b5c71`，不触发 lint-staged 备份。

## 7. 提交、悬挂提交与 graphify

- 起点基线三仓 clean：根 `73f8bd9acaaf402abb7df132109a782d2bd19175`、后端 `7ae7d2ec4a18cdc1a61b726935084ecd8749f69f`、前端 `b2a66e38f14c5fca76fb430621c4aa02333b5c71`。
- 后端提交 `829c6d055248e2a0dc0be3690253a139132bfa0f` `fix(backend,b575): guard dept and menu writes with CAS, locks and alive filters`（7 文件 +965/−202）。
- 根仓首提交 `2d8919fd9396d4bee1ea7e8da9c2611bf10bd639` `docs(quality,b575): record dept and menu write governance batch` 已落库；收尾复跑在追加本段形成的未提交 .md 差异上执行，使 `docdelta` 有真实判据对象。

### 收尾记录

- 根仓首提交 `2d8919fd9396d4bee1ea7e8da9c2611bf10bd639` `docs(quality,b575): record dept and menu write governance batch` 已落库；收尾复跑在追加本段形成的未提交 .md 差异上执行，使 `docdelta` 有真实判据对象。
- 前端无代码改动，未产生新的 lint-staged 备份；`dangling_audit.py` 初判 EXIT=0：不可达提交维持 43 枚（根仓 11、后端 6、前端 26），archived 维持 375 枚，无新增不可达提交。
- 文档门禁 `python scripts\run-gates.py --only doc --log _b575_docgate.log`：PASS 7 / FAIL 0 / UNRUN 0（`docgate` 170.7s、`dupdoc` 1.0s、`docdeltasynth` 6.3s、`docdelta` 0.5s、`metricsdoc` 0.7s、`docnumsynth` 1.3s、`docnum` 0.2s，共 181s，7 项全 EXIT=0；`docdelta` 采集到 1 份未提交 .md 差异（新增 2 行 / 删除 2 行）并判定 R1 0 处 / R2 0 处）。
- 11 项手工守卫全部 EXIT=0：`md_table_guard.py`、`doc_heading_guard.py`、`doc_entry_glue_scan.py --gate`、`doc_dup_guard.py --gate`、`md_surface.py --consistency`、`doc_delta_guard.py`、`doc_baseline_check.py --gate`、`n_claim_check.py`、`doc_num_guard.py`、`n_ref_check.py --gate`、`eol_discipline.py`（收尾记录写入后复跑仍全部 EXIT=0）。
- graphify 已执行 `graphify update . *> _b575_graphify.log`（EXIT=0）：增量重提取 20/2776 个扫描文件，重建 46355 nodes / 96207 edges / 1716 communities（b574 为 46320 / 96200 / 1697）；保留 386 saved labels、社区集合变化后按 hub 重命名 294 个 community；warning 为 55 个不支持扩展跳过、2 个 `.sql` 缺 `tree_sitter_sql`；`graphify-out` 已被 ignore。
- 终态核验：三仓 `git status --short` 均空；根仓 `ls-tree HEAD` 的 `stepby-axum` / `stepby-vue` 分别指向 `829c6d055248e2a0dc0be3690253a139132bfa0f` / `b2a66e38f14c5fca76fb430621c4aa02333b5c71`，与子仓 HEAD 一致；`python scripts\dangling_audit.py` 维持 EXIT=0（不可达 43 枚、archived 375 枚、无新增不可达提交）。

## 8. 文件清单

- 修改：`stepby-axum/locales/zh-CN.yml`
- 修改：`stepby-axum/locales/en-US.yml`
- 修改：`stepby-axum/src/integration_tests/rbac_binding_integrity.rs`
- 修改：`stepby-axum/src/repository/sys_dept.rs`
- 修改：`stepby-axum/src/repository/sys_menu.rs`
- 修改：`stepby-axum/src/service/sys_dept_service.rs`
- 修改：`stepby-axum/src/service/sys_menu_service.rs`
- 新增：`docs/optimization/quality-batch-575-2026-12-17.md`
- 修改：`CHANGELOG.md`