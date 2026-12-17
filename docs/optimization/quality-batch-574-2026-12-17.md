# 质量批次 b574 — 角色管理写并发、唯一冲突、软删幂等与授权绑定真实 diff 审计

- 日期：2026-12-17
- 起点：根 `e0d4184b8224aadb8fca967810e20ad33b708384` / 后端 `0448a1532465761a660d7305a5acf3638d416f45` / 前端 `b2a66e38f14c5fca76fb430621c4aa02333b5c71`（三仓 clean，b573 终态）
- 性质：P1 角色管理写并发覆盖/复活、跨实例互斥缺失、软删重复记账与授权绑定假审计 + P2 唯一冲突与 404/400 语义 + 预存契约守卫登记漂移修复

## 1. 扫描取证

| 扫描面 | 结果 | 判定 |
| --- | --- | --- |
| `service/sys_role_service.rs::edit_role` | 事务外 `base().find_by_id` 读旧行后执行 `existing.into()`，事务内 `base().update_conn(txn, am)` 整行无条件更新；无 `update_time` 快照 CAS、存活过滤与行数校验；唯一键预检还在 `rbac_bind` 抢闸之前；UPDATE 审计写在更新后但更新可能写 0 行。旧 ActiveModel 携带 `del_flag`/`create_*` 列，可复活并发软删行并覆盖并发修改。 | 确认真实缺陷（P1 角色并发覆盖/复活/审计失真） |
| `sys_role_service.rs::add_role` / `edit_role` 唯一键 | `rbac_bind` 闸内虽有预检，但事务闭包返回 `DbErr`，INSERT/UPDATE 撞 `uk_sys_role_tenant_key (tenant_id, role_key)` 未映射 400；角色菜单 JSON 数组未去重，重复 `menu_id` 可撞 `sys_role_menu` 复合主键 500。 | 确认真实缺陷（P2 唯一冲突/边界错误语义） |
| `sys_role_service.rs::delete_role` | 旧行在事务外读取并用于改名、快照与 `existing.into()`；事务内无存活过滤与行数校验，并发/重复删除可重复命中已删行、改写删除时刻或复活；业务错误经 `DbErr::Custom` 折回 400，缺失语义不统一；审计先于更新。 | 确认真实缺陷（P1 删除幂等/审计重复） |
| `sys_role_service.rs::delete_roles` | 存在性/租户预检在抢闸之前；事务内 `find_many_conn` 查含软删全集再逐条判断；逐角色 `update_conn` 无 CAS/行数；审计在更新前写；缺失/分配错误折成 400。 | 确认真实缺陷（P1 批量删除并发/审计/错误码） |
| `sys_role_service.rs::update_role_status` / `update_data_scope` | 两条独立写路径均未持 `rbac_bind` 共享闸（状态写全无闸，数据权限闸在读角色/租户校验之后）；均先读旧行再整行 `update_conn`，无 CAS/存活/行数校验，可覆盖并发改动或复活软删行。 | 确认真实缺陷（P1 独立端点并发/锁序） |
| 角色授权用户入口 | `cancel_auth_user` 无 `rbac_bind` 共享闸；`cancel_all_auth_users` / `select_all_auth_users` 闸在 `ensure_role_in_operator_tenant` 读之后；单条/批量取消未检查删除影响行数并对未绑定用户无条件写 DELETE 审计；批量授予对冲突忽略的 `to_insert` 无条件写 INSERT 审计；授予入口对已软删角色缺少拒绝。 | 确认真实缺陷（P1 授权绑定并发/假审计/已删角色授权） |
| `repository/sys_role.rs` | 已有 `find_by_ids` 等活跃读，但缺少活跃点查/事务内活跃读/唯一键事务读；`soft_delete` SQL 无存活过滤，重复删除仍命中已删行。 | 确认真实缺陷（P2 仓储读点与软删幂等） |
| 共享写闸基线 | `SysRoleService` 已持有 `Arc<dyn SharedStore>`；角色/菜单/字段权限/用户角色绑定写入共同使用 `rbac_bind`（`lock:rbac:bind`），`SysUserService::assign_user_roles`、字段权限矩阵、SCIM 组写入等已持同闸。角色管理复用同闸即可与全部关联写者互斥，无需新增闸键。 | 复用现有 `rbac_bind`，不改锁键空间 |
| 契约守卫基线（预存问题） | `handler/api_contract_guard.rs` 的 `SNAPSHOT_WIRING` 仍登记 `sys_config_service`(3)、`sys_dict_service`(2)、`sys_notice_service`(1) 直接调用 `audit_snapshot::snapshot_or_null(`；b571/b572 已把这三处改为 `audit_insert/audit_update/audit_delete` 辅助函数（序列化统一收敛到 `sys_audit_change_service.rs` 已登记的 4 处出口），导致 `api_contract_guard::` 实测失败。 | 确认真实守卫登记漂移（预存失败一并修复） |
| 同族横向面 | 角色服务 5 处生产 `base().update_conn` 全部收敛后，`base().update_conn(` 生产代码仍余 22 处：`sys_user_service` 4、`sys_tenant_service` 5、`sys_tenant_domain_service` 2、`sso_service` 2、`gen_table_service` 1、`sys_pat_service` 2、`sys_msg_service` 2、`sys_menu_service` 2、`sys_dept_service` 2（另有 3 处为测试断言字符串，不计生产）。 | 已核查；登记后续批次，不改表结构/不加外键/响应字段不变 |

## 2. 方案比较

| 方案 | 做法 | 结论 |
| --- | --- | --- |
| A. 只加 CAS 与影响行数校验 | 不落实共享写闸或仅依赖单条 `update_conn` | 不采用（保留为兜底）：能拦旧快照覆盖，但拦不住跨实例「唯一预检 → 插入」竞态、授权绑定与角色删除交错，以及审计先写后改的假记账 |
| B. 为角色新增独立全局写闸 | 不复用 `rbac_bind` | 不采用：角色写与用户角色分配/字段权限/SCIM 组写本就是同一关联面，新键反而失去与既有写者的互斥 |
| C. 按 role_id 分片锁 | 细粒度锁 | 不采用：唯一键查重跨 role_key、批量删除跨多 ID、角色与用户绑定需同锁，排序与死锁成本高 |
| D. 全部角色写与授权绑定入口复用 `rbac_bind` 并把抢闸提前到所有读/预检之前；显式列更新 + `update_time` 快照 CAS + 存活过滤 + 行数校验；缺失 404/冲突 400 `error.role.conflict`；软删成功后写审计；授权绑定以事务内前后 diff 仅记真实变更；仓储补活跃读与软删过滤；同步修正快照契约守卫登记（采用） | 采用方案 | **采用**：延续 b570–b573 范式；`rbac_bind` 覆盖角色、菜单分配、用户角色、字段权限等关联面；CAS/唯一索引/行数继续兜底租约失效或外部写入；低频管理写全局串行化可接受 |

## 3. 落地（`stepby-axum` 5 文件 + 根仓台账/CHANGELOG）

### F1 角色仓储活跃读与软删存活过滤（`src/repository/sys_role.rs`）

- 新增 `find_active_by_id`、`find_active_by_id_conn`、`find_active_by_ids_conn`、`find_by_role_key_in_tenant_conn`，全部经 `role_alive_condition()`（兼容 `del_flag='0'` 与存量 NULL 存活口径）。
- `soft_delete` 的 `update_many()` 补 `role_alive_condition()`，重复/并发软删不再命中已删行改写删除时刻；新增回归测试验证软删行不命中活跃点查/事务批查/唯一键读、NULL 存活行命中、首次软删 1 行且二次软删 0 行。

### F2 角色 CRUD 与数据权限写并发（`sys_role_service.rs`）

- 事务错误统一映射：新增 `map_role_tx_error`，保留闭包内 `ServiceError` 业务错误，仅将事务连接层错误折叠为 500 `error.common.tx_failed` 并保留 `with_source`；角色各写入口事务闭包由 `sea_orm::DbErr` 统一改为 `ServiceError`。
- `add_role`：`menu_ids` 在长度上限校验后去重保序，避免重复菜单撞复合主键；`insert_conn` 命中唯一索引冲突映射 400 `error.role.perm_key_exists`。
- `edit_role`：`rbac_bind` 抢闸提前到读取 `existing`、唯一预检之前；`menu_ids` 去重；只认活跃行；显式 `SysRoleActiveModel` 仅写 `role_name`/`role_key`/`role_sort`/`data_scope`/`menu_check_strictly`/`dept_check_strictly`/`status`/`remark`/`update_by`/`update_time`，完整保留缺省字段部分更新语义与 `tenant_id`/`is_system`/`custom_sql`/`create_*`/`del_flag`；事务内 `SysRoleEntity::update_many()` + `UpdateTime` 快照条件（`Some(eq)` / 存量 `None(is_null)`）+ `role_alive_condition()`，唯一冲突映射 400 `error.role.perm_key_exists`；`rows_affected != 1` 回读存活区分 400 `error.role.conflict` / 404 `error.role.not_found`；回读 `updated` 后重分配菜单并写 UPDATE 审计，提交后全量失效权限缓存。
- `delete_role`：超管保护后立即抢 `rbac_bind` 再读活跃行/租户校验；事务内重新读活跃行、统计用户关联、校验超管与归属后，以显式 ActiveModel 写 `del_flag='2'`、`freed_key` 改名、`update_by`/`update_time` + 时间快照 CAS + 存活过滤 + `rows_affected == 1`；落空回读区分 400 `error.role.conflict` / 404；成功后才写 DELETE 审计并级联清理 `role_menu`/`role_field_perm`/`role_dept`/`user_role`；拒绝已分配用户返回 400 `error.role.assigned_to_user`。
- `delete_roles`：多 ID 路径把 `rbac_bind` 提前到目标读取之前；去重/超管保护/单 ID 委托保持不变；事务内用 `find_active_by_ids_conn` 只读活跃行、批量用户计数，逐角色 `freed_key` + 显式 CAS 软删 + 行数校验，成功后才 `audit_delete`，缺失为 404 `error.role.not_found_by_id`、并发冲突为 400 `error.role.conflict`，任一失败整批回滚；最后批量清理四类关联并失效缓存。
- `update_role_status`：新增 `rbac_bind` 抢闸且早于读取；只认活跃行；显式 ActiveModel + `UpdateTime` 快照 CAS + 存活过滤 + 行数校验；回读 `saved` 写 UPDATE 审计；落空区分 400 `error.role.conflict` / 404；提交后失效缓存。
- `update_data_scope`：把 `rbac_bind` 从租户校验后前移到角色读取之前；显式 ActiveModel 更新 `data_scope`/可选 `dept_check_strictly`/`update_by`/`update_time` + 时间快照 CAS + 存活过滤 + 行数校验；回读 `saved` 后再重分配 `sys_role_dept` 并写 UPDATE 审计；落空区分 400/404；保留 `dept_ids` 去重、存在性点名 400 与跨租 403 校验；提交后失效缓存。

### F3 角色授权绑定写闸与真实 diff 审计（`sys_role_service.rs`）

- `cancel_auth_user`：新增 `rbac_bind` 抢闸且早于角色/用户读取；事务返回是否真实解绑：仅当原角色集合包含目标 `role_id` 时删除并校验 `rows_affected == 1`（不足报 400 `error.role.conflict`），随后重读集合写 DELETE 审计并返回 `true`；未绑定保持幂等成功、不写审计、不失效缓存。
- `cancel_all_auth_users`：`rbac_bind` 提前到 `ensure_role_in_operator_tenant` 之前；事务内先算 `changed_ids`，无变更直接成功返回，批量删除后校验 `rows_affected == changed_ids.len()`，仅对真实解绑用户逐个写 DELETE 审计；仅真实变更时全量失效权限缓存。
- `select_all_auth_users`：`rbac_bind` 提前到角色读取之前；角色读取改用 `find_active_by_id` 并拒绝已软删角色（404 `error.role.not_found`），同时保留 `cancel_*` 对已删角色脏绑定的清理容忍；事务内先读各用户改前角色集合、幂等插入后重读集合，仅对「改前无、改后有」的真实新增用户写 INSERT 审计，提交后仅在真实新增时全量失效权限缓存。

### F4 文案与测试

- `locales/zh-CN.yml` / `locales/en-US.yml` 新增 `error.role.conflict` 中英文文案（角色已被其他操作修改，请刷新后重试 / The role was modified by another operation; please refresh and retry）。
- 新增真迁移库回归 `b574_role_writes_cas_delete_and_audit_on_migrated_db`：新增角色与重复 `role_key` 400；拨旧 `update_time` 后 CAS 编辑成功推进时间并保留缺省字段与 `create_by`；撞 `role_key` 400 且原行不变；启停与数据权限更新生效；已分配用户拒绝删除 400 且角色存活；单条软删释放唯一 key、DELETE 审计 1 条；重复删除/启停/改数据权限/编辑均 404 且不追加 DELETE 审计；批量混入已删角色整体 404 且存活角色不被动到；重复 ID 批量删除归一成功且审计 1 条。
- 新增真迁移库回归 `b574_role_auth_bindings_audit_only_real_changes_on_migrated_db`：批量授予重复 ID 去重后两用户各 1 条 INSERT 审计；重复授予不新增审计；单条取消真实解绑写 1 条 DELETE 审计、重复取消不加；批量取消仅对真实解绑用户写审计、未绑定用户不写；已软删角色拒绝授予 404，但历史脏绑定仍可由取消入口清理。
- 形状与守卫影响面：`repository::sys_role::`（3 passed）、`service::sys_role_service::`（7 passed）、`handler::api_contract_guard::`（24 passed）、`handler::status_enum_guard::`（5 passed）、`handler::identity_trim_guard::`（8 passed）、`handler::json_id_list_cap_guard::`（6 passed）、`common::i18n::`（26 passed）、`common::write_guard::`（18 passed）、`common::batch_ids::`（9 passed）、`integration_tests::rbac_binding_integrity::` 静态守卫（2 passed）。

### F5 预存审计快照契约守卫登记漂移修复（`src/handler/api_contract_guard.rs`）

- 发现 `SNAPSHOT_WIRING` 仍把已迁移到 `audit_*` 辅助函数的 `sys_config_service`(3)、`sys_dict_service`(2)、`sys_notice_service`(1) 登记为直接消费者，导致 `audit_snapshot_serialization_must_be_traced` 实测 0 处并失败（b571/b572 遗留）。
- 同步登记表为当前直接消费者集合 15 个文件 / 60 处，编译期断言 `SNAPSHOT_WIRING.len() == 15`，并在注释说明三服务已由 `sys_audit_change_service.rs` 已登记的 4 处 `snapshot_or_null` 出口统一覆盖；`handler::api_contract_guard::` 24 passed。

## 4. 验证

| 命令 | 结果 |
| --- | --- |
| 后端 `cargo test --lib 'repository::sys_role::'` | 3 passed、0 failed（5.28s；原 2 + 新增 1） |
| 后端 `cargo test --lib 'service::sys_role_service::'` | 7 passed、0 failed（14.44s；原 5 + 新增 2） |
| 后端 `cargo test --lib 'handler::api_contract_guard::'` | 24 passed、0 failed（10.05s；修复预存登记漂移后全绿） |
| 后端 `cargo test --lib 'integration_tests::rbac_binding_integrity::' -- --skip test_b338` | 2 passed、0 failed（0.02s；4 个 `test_b338_*` 需本机 Redis 6379，已知环境边界） |
| 后端 `cargo test --lib 'handler::status_enum_guard::'` | 5 passed、0 failed（1.38s） |
| 后端 `cargo test --lib 'handler::identity_trim_guard::'` | 8 passed、0 failed（1.39s） |
| 后端 `cargo test --lib 'handler::json_id_list_cap_guard::'` | 6 passed、0 failed（1.35s） |
| 后端 `cargo test --lib 'common::i18n::'` | 26 passed、0 failed（2.88s；新增中英文案键影响面） |
| 后端 `cargo test --lib 'common::write_guard::'` | 18 passed、0 failed（9.80s） |
| 后端 `cargo test --lib 'common::batch_ids::'` | 9 passed、0 failed（2.92s） |
| 后端 `cargo fmt -- --check` | FMT_EXIT=0 |
| 后端 `cargo clippy --all-targets -- -D warnings` | CLIPPY_EXIT=0，零 warning |
| 后端完整集成套件 | 按每十轮全量约定本轮未跑；本机 Redis 6379 未启动，4 个依赖 Redis 的 `test_b338_*` 未执行，静态绑定守卫全过 |
| 前端 | 本批未改前端文件，无需前端测试 |

## 5. 同类横向检索

| 维度 | 检索键 | 命中与判定 |
| --- | --- | --- |
| 角色服务生产写入口 | `SysRoleRepository`、`SysRoleService::new`、`sys_role_service.rs` 生产 `base().update_conn` | 角色服务生产代码已无 `base().update_conn` 旧路径；9 个写入口（`add_role`/`edit_role`/`delete_role`/`delete_roles`/`update_role_status`/`update_data_scope`/`cancel_auth_user`/`cancel_all_auth_users`/`select_all_auth_users`）全部持 `rbac_bind` 且闸早于写读；异常路径由 CAS/唯一索引/行数/事务回滚兜底 |
| 角色关联清理 | `sys_role_menu` / `sys_role_dept` / `sys_role_field_perm` / `sys_user_role` 仓储 | 单条事务内按同角色清理，批量路径在全部角色 CAS 软删成功后统一批删；失败整批回滚不写审计 |
| 角色授权绑定写入面 | `SysRoleFieldPermService::save_matrix`、`SysUserService::assign_user_roles`、SCIM 组写入、`SysRoleService` 三个授权入口 | 全部使用 `rbac_bind` 共享闸；角色侧三个入口已把抢闸提前到所有读之前；`ensure_role_in_operator_tenant` 对已删角色保持容忍以支持取消清理，`select_all_auth_users` 单独拒绝已删角色授予 |
| 软删 SQL 存活过滤 | `repository/sys_role.rs::soft_delete` 与调用方 | `soft_delete` 带 `role_alive_condition()`；角色单条/批量写路径均用存活过滤 + 行数校验；仓储回归验证二次软删命中 0 行 |
| 审计快照接线 | `api_contract_guard.rs::SNAPSHOT_WIRING` 与全仓 `audit_snapshot::snapshot_or_null(` | 直接消费者 15 文件 / 60 处与登记逐条一致；`sys_role_service.rs` 保持 8 处直接出口（另有 `audit_delete` 走集中 helper）；`sys_config`/`sys_dict`/`sys_notice` 经 helper 统一出口，不再在登记表重复计数 |
| 守卫锚点 | `common/batch_ids.rs`、`common/soft_delete_policy.rs`、`handler/status_enum_guard.rs`、`handler/identity_trim_guard.rs`、`rbac_binding_integrity.rs` | 保留 `delete_roles` 的 `for role_id in role_ids`、`select_all_auth_users` 的 `let to_insert: Vec<i64> =`、`cancel_all_auth_users` 的 `delete_by_role_and_users_conn(`、`update_data_scope` 的 `let models: Vec<SysRoleDeptActiveModel> =`、`freed_key(&existing.role_key, role_id, 100)`、三入口 `ensure_yn_status` 各 1 次、add/edit 各 2 次 `trim_*`；相关守卫单测全绿 |
| 同族剩余候选（后续批次登记） | `base().update_conn(` 生产代码（排除测试字符串断言） | 仍命中 22 处：`sys_user_service` 4、`sys_tenant_service` 5、`sys_tenant_domain_service` 2、`sso_service` 2、`gen_table_service` 1、`sys_pat_service` 2、`sys_msg_service` 2、`sys_menu_service` 2、`sys_dept_service` 2；本批不改动，登记为下批扫描输入 |
| 处理器与前端 | `handler/sys_role_handler.rs`、`stepby-vue` | 处理器按既有 `ServiceError` 透传 400/404，未改成功响应字段；前端未改，错误 `message` 沿用统一响应链路 |

## 6. 已知边界

- 完整集成套件按每十轮全量约定及本机 Redis 6379 未启动边界未跑；本批执行角色仓储/服务、契约/枚举/裁剪/ID 上限/绑定静态守卫、国际化与写闸/批量 ID 单测，以及全目标 clippy；4 个依赖 Redis 的 `test_b338_*` 沿用前几批环境边界未执行。
- `rbac_bind` 为共享态租约锁，TTL 60s 仅兜持锁方崩溃止损；若持锁进程卡顿超 60s，后继者可进入，编辑/启停/数据权限/删除仍由 `update_time` 快照 CAS + 存活过滤 + `rows_affected == 1` 兜底，唯一键由数据库唯一索引兜底并映射具体 400。
- 写闸被占用时角色管理写返回 429 + `Retry-After`；并发修改/删除冲突返回 400 `error.role.conflict`，与岗位/任务批次同一并发语义，不改变成功响应。
- 已软删角色的授权绑定取消保持容忍（用于清理历史脏关联与解除错误授权），授予入口则明确 404 拒绝；该安全语义有意保留，后续改动不得把取消路径误收紧为硬拒绝。
- `select_all_auth_users` 的事务内追加「插入后重读」以确认真实 diff 审计，极端非闸写入者并发插入时最多跳过重复审计，不产生假记账；`insert_many_idempotent_conn` 既有返回约定未变。
- 本批同时修复预存 `api_contract_guard` 登记漂移，不改变审计数据写入行为（三服务仍通过 `audit_insert/audit_update/audit_delete` 走 `snapshot_or_null`）。
- 本批未改前端文件，前端 HEAD 维持 `b2a66e38f14c5fca76fb430621c4aa02333b5c71`，不触发 lint-staged 备份。

## 7. 提交、悬挂提交与 graphify

- 起点基线三仓 clean：根 `e0d4184b8224aadb8fca967810e20ad33b708384`、后端 `0448a1532465761a660d7305a5acf3638d416f45`、前端 `b2a66e38f14c5fca76fb430621c4aa02333b5c71`。
- 后端提交 `7ae7d2ec4a18cdc1a61b726935084ecd8749f69f` `fix(backend,b574): guard role writes with CAS, row counts and shared locks`（5 文件 +1056/−342）。
- 根仓首提交 `e827d535fd0d97c17a2705f7fc6b5884338d5380` `docs(quality,b574): record role write governance batch` 已落库；收尾复跑在追加本段形成的未提交 .md 差异上执行，使 `docdelta` 有真实判据对象。

### 收尾记录

- 根仓首提交 `e827d535fd0d97c17a2705f7fc6b5884338d5380` `docs(quality,b574): record role write governance batch` 已落库；收尾复跑在追加本段形成的未提交 .md 差异上执行，使 `docdelta` 有真实判据对象。
- 前端无代码改动，未产生新的 lint-staged 备份；`dangling_audit.py` 初判 EXIT=0：不可达维持 43 枚，archived 维持 375 枚，无新增不可达提交。
- 文档门禁 `python scripts\run-gates.py --only doc --log _b574_docgate.log`：PASS 7 / FAIL 0 / UNRUN 0（`docgate` 134.6s、`dupdoc` 1.0s、`docdeltasynth` 6.9s、`docdelta` 0.5s、`metricsdoc` 0.8s、`docnumsynth` 1.3s、`docnum` 0.2s，共 145s，7 项全 EXIT=0；`docdelta` 采集到 1 份未提交 .md 差异（新增 2 行 / 删除 1 行）并判定 R1 0 处 / R2 0 处）。
- 11 项手工守卫全部 EXIT=0：`md_table_guard.py`、`doc_heading_guard.py`、`doc_entry_glue_scan.py --gate`、`doc_dup_guard.py --gate`、`md_surface.py --consistency`、`doc_delta_guard.py`、`doc_baseline_check.py --gate`、`n_claim_check.py`、`doc_num_guard.py`、`n_ref_check.py --gate`、`eol_discipline.py`（收尾记录写入后复跑仍全部 EXIT=0）。
- graphify 已执行 `graphify update . *> _b574_graphify.log`（EXIT=0）：增量重提取 18/2775 个扫描文件，重建 46320 nodes / 96200 edges / 1697 communities（b573 为 46288 / 96327 / 1744）；保留 387 saved labels、社区集合变化后按 hub 重命名 247 个 community；warning 为 55 个不支持扩展跳过、2 个 `.sql` 缺 `tree_sitter_sql`；`graphify-out` 已被 ignore。
- 终态核验：三仓 `git status --short` 均空；根仓 `ls-tree HEAD` 的 `stepby-axum` / `stepby-vue` 分别指向 `7ae7d2ec4a18cdc1a61b726935084ecd8749f69f` / `b2a66e38f14c5fca76fb430621c4aa02333b5c71`，与子仓 HEAD 一致；`python scripts\dangling_audit.py` 维持 EXIT=0（不可达 43 枚、archived 375 枚、无新增不可达提交）。

## 8. 文件清单

- 修改：`stepby-axum/locales/zh-CN.yml`
- 修改：`stepby-axum/locales/en-US.yml`
- 修改：`stepby-axum/src/handler/api_contract_guard.rs`
- 修改：`stepby-axum/src/repository/sys_role.rs`
- 修改：`stepby-axum/src/service/sys_role_service.rs`
- 新增：`docs/optimization/quality-batch-574-2026-12-17.md`
- 修改：`CHANGELOG.md`