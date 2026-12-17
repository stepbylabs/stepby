# 质量批次 b573 — 岗位管理与定时任务管理写并发、唯一冲突与软删幂等

- 日期：2026-12-17
- 起点：根 `de15b5087f9a2e28b240327a5df5f9084220d003` / 后端 `da16580b2bb78da6a1baeea851db0834642d822a` / 前端 `b2a66e38f14c5fca76fb430621c4aa02333b5c71`（三仓 clean，b572 终态）
- 性质：P1 岗位/定时任务管理写并发覆盖、跨实例互斥缺失与审计幂等 + P2 唯一冲突具体文案与软删影响行数校验

## 1. 扫描取证

| 扫描面 | 结果 | 判定 |
| --- | --- | --- |
| `service/sys_post_service.rs::edit_post` | 事务外 `get_post_by_id` 读旧行后执行 `existing.into()`，事务内 `base().update_conn(txn, am)` 仅按主键无条件整行更新；无 `update_time` 快照 CAS 与影响行数校验。旧 ActiveModel 还携带 `del_flag`/`create_*` 列，并发删除后旧快照可把软删行写回存活并照写 UPDATE 审计；并发双改互相覆盖。 | 确认真实缺陷（P1 岗位并发覆盖/复活/审计失真） |
| `sys_post_service.rs::add_post` / `edit_post` 唯一编码 | 唯一编码预检与写库不在共享互斥临界区；并发同名可撞 `uk_sys_post_code` 退化为通用 500/重复错误；编辑改名撞码也无事务内唯一冲突映射。 | 确认真实缺陷（P2 唯一冲突错误语义） |
| `sys_post_service.rs::delete_posts` | 已持 `rbac_bind` 共享闸但忽略 `soft_delete_with_rename_conn` 返回的 `rows_affected`；仓储 `soft_delete*` SQL 无存活过滤。并发/重复删除可重复命中已删行、改写删除时刻与重命名并重复写 DELETE 审计。 | 确认真实缺陷（P1 删除幂等/审计重复） |
| `service/sys_job_service.rs` 写互斥 | `JOB_SCHED_GATE` 仅为进程内 `tokio::sync::Mutex`，多实例部署下编辑/删除/启停/重建互不互斥；`edit_job` 无改名/改组唯一性预检，撞 `uk_sys_job_name_group` 返回 500。 | 确认真实缺陷（P1 跨实例并发/P2 错误语义） |
| `sys_job_service.rs::edit_job` | 显式 ActiveModel 未设置 `update_time`（编辑时间不刷新），事务内无条件 `base().update_conn` 且无 CAS/行数；并发删除后仍可写 0 行并写 UPDATE 审计，全字段编辑可覆盖并发状态跃迁。 | 确认真实缺陷（P1 任务并发覆盖/审计失真） |
| `sys_job_service.rs::add_job` | 查重与插入分离且无共享写闸，跨实例并发同名撞唯一索引未映射具体文案；插入未设置 `create_time`/`update_time`/`update_by`（时间与操作人列缺省为空）。 | 确认真实缺陷（P1 数据完整性/P2 错误语义） |
| `sys_job_service.rs::delete_jobs` 与仓储软删 | 忽略 `soft_delete_with_rename_conn` 的 `rows_affected`，且 `repository/sys_job.rs` 三个 `soft_delete*` 方法 SQL 无存活过滤；重复/并发删除会改写删除时刻、重复记账。 | 确认真实缺陷（P1 删除幂等/审计重复） |
| 写闸基线 | 岗位写与 `sys_user_service` 的 `sys_user_post` 分配同属 RBAC 绑定关系面，现有 `rbac_bind` 共享闸已覆盖用户分配写；任务管理尚无共享闸。两类管理写均为低频操作，适合全局串行化。 | 岗位复用 `rbac_bind`；任务新增独立 `job:write` 闸 |
| 同族横向面 | `sys_user_service` 仅 `add_user`/`edit_user` 写 `sys_user_post` 且均持 `rbac_bind`，岗位新增/编辑/删除复用同闸即与用户分配严格互斥；`sys_post`/`sys_job` 生产写入均收敛在各自 service 与仓储。其余 service 仍有 24 处生产 `base().update_conn` 候选（role/tenant/user/dept/menu/msg/pat/tenant_domain 等），登记后续批次。 | 已核查；不改表结构、不加外键、响应字段不变 |

## 2. 方案比较

| 方案 | 做法 | 结论 |
| --- | --- | --- |
| A. 只加 CAS 与影响行数校验 | 不引入共享写闸 | 不采用（保留为兜底）：能拦并发覆盖与重复审计，但拦不住跨实例「查重/唯一预检 → 插入」竞态与「读旧态 → 写库 → 同步调度器」序错位 |
| B. 任务沿用进程内 `JOB_SCHED_GATE`，岗位沿用 `rbac_bind` | 不增加跨实例闸 | 不采用：进程内锁只在单实例内有效，多实例下任务编辑/删除/启停仍可交错；岗位已持有 `rbac_bind` 可复用，但任务必须跨实例互斥 |
| C. 为任务按 job_id 分片锁 | 细粒度锁 | 不采用：新增查重跨键、批量删除跨多键、调度器同步需要保持全序，多锁排序成本高且易死锁 |
| D. 岗位复用 `rbac_bind`，任务新增全局共享写闸 `lock:job:write`（锁序固定为进程内 `JOB_SCHED_GATE` 先、共享写闸后）+ 编辑 `update_time` 快照 CAS/存活过滤/行数 + 删除校验影响行数 + 唯一冲突具体 400 + 仓储软删存活过滤（采用） | 采用方案 | **采用**：沿用 b570–b572 范式；现有写闸三档语义（占用 429/存储不可用 503 fail-closed/fencing token 释放）；低频管理写全局串行化可接受，CAS/唯一索引/行数继续兜底租约失效或外部写入 |

## 3. 落地（`stepby-axum` 9 文件）

### F1 新增定时任务管理共享写闸（`src/common/write_guard.rs`）

- 新增 `job_write_key()` → `lock:job:write`、`JOB_WRITE_TTL_SECS = 60`、`acquire_job_write(store)`，委托唯一 `acquire_named_lock` 三档语义。
- 将 `acquire_job_write` 纳入 `lock_acquire_semantics_have_a_single_implementation` 单实现判据；新增键隔离测试 `job_write_key_is_distinct_and_readable`，校验可读前缀且不与 config/alert/rate_limit/report_dataset/report_config/oauth/msg_channel/rbac_bind/notice/dict 全部既有闸键冲突。
- 岗位不新增键：复用既有 `rbac_bind`（`lock:rbac:bind`），与 `sys_user_service` 的用户岗位分配严格互斥。

### F2 岗位管理写并发、唯一冲突与软删幂等（`sys_post_service.rs`、`repository/sys_post.rs`）

- `add_post`：校验后抢 `acquire_rbac_bind` 再执行唯一编码预检；事务闭包改为 `ServiceError`，`insert_conn` 命中唯一索引冲突映射 400 `error.post.code_exists`，同事务 `audit_insert`；事务连接错误映射 `error.common.tx_failed` 并保留 `with_source`。
- `edit_post`：抢 `rbac_bind` 再读取/越权校验/唯一预检；记录 `snapshot_update_time` 与变更前快照；显式 `SysPostActiveModel` 仅写 `post_code`/`post_name`/`post_sort`/`status`/`update_by`/`update_time`/`remark`，保留缺省排序/状态/备注部分更新语义；事务内 `SysPostEntity::update_many()` + `PostColumn::UpdateTime` 快照条件（`Some(eq)` / 存量 `None(is_null)`）+ `del_flag` 存活过滤，唯一冲突映射 400 `error.post.code_exists`；`rows_affected != 1` 回读存活区分 400 `error.post.conflict` / 404 `error.post.not_found`；成功后回读 `saved` 写 UPDATE 审计。
- `delete_posts`：去重后空列表 early return；逐项 `soft_delete_with_rename_conn` 取返回结果并校验 `rows_affected == 1`，不足 404 `error.post.not_found` 整批回滚（含审计），防止并发双删重复记账与改写删除时刻。
- 仓储：`soft_delete`、`soft_delete_conn`、`soft_delete_with_rename_conn` 全部补 `del_flag_alive_condition(Column::DelFlag)` 存活过滤；新增事务内 `find_active_by_id_conn` 供 CAS 落空回读区分 404/400。

### F3 定时任务管理写并发、唯一冲突与软删幂等（`sys_job_service.rs`、`repository/sys_job.rs`、`state.rs`、`initialize/mod.rs`）

- 注入共享存储：`SysJobService` 新增 `store: Arc<dyn SharedStore>`，构造函数改为 `new(db, scheduler, store)`；`state.rs` 与 `initialize/mod.rs` 两个生产构造点同步传入 `store.clone()`。
- 锁序固定：五个写入口均先持进程内 `JOB_SCHED_GATE`（调度器动作序），再抢共享 `acquire_job_write(&self.store)`（跨实例管理写序），覆盖：`add_job` 查重→插入→注册、`edit_job` 读旧态→CAS→同步、`delete_jobs` 批量读取→软删→审计→移除、`change_status` 幂等短路→状态 CAS→调度器动作、`resync_jobs_after_restore` 全量重载。
- `add_job`：共享闸内查重；新增 `now` 并写入 `create_time`/`update_time`/`update_by`；事务闭包改为 `ServiceError`，`insert_conn` 唯一冲突映射 400 `error.job.name_exists`，同事务 `audit_insert`。
- `edit_job`：共享闸内读取/租户校验/cron 与调用目标档位校验；改名或改组时先预检同组唯一性（排除自身），撞码 400 `error.job.name_exists`；显式 ActiveModel 只写 `job_name`/`job_group`/`invoke_target`/`cron_expression`/`misfire_policy`/`concurrent`/`status`/`update_by`/`update_time`/`remark`，保留缺省枚举/备注的部分更新语义并刷新 `update_time`；事务内 `Entity::update_many()` + `JobColumn::UpdateTime` 快照（含存量 NULL）+ 存活过滤，唯一冲突映射 400；行数落空回读存活区分 400 `error.job.conflict` / 404 `error.task.not_found`；成功后回读 `saved` 写 UPDATE 审计。
- `delete_jobs`：去重保序、空列表 early return；事务内逐项软删取结果并校验 `rows_affected == 1`，不足 404 整批回滚（含审计与调度器移除）。
- `change_status`：保留既有幂等短路、状态 CAS（`cas_job_status` 已含 `update_time` 与存活过滤）与调度器动作，新增共享写闸与全字段编辑互斥；`resync_jobs_after_restore` 持共享写闸，存储不可用映射 `SchedulerError::SchedulerInternal`。
- 仓储：`soft_delete`、`soft_delete_conn`、`soft_delete_with_rename_conn` 全部补 `del_flag_alive_condition` 存活过滤；新增事务内 `find_active_by_id_conn`。

### F4 文案与测试

- `locales/zh-CN.yml` / `locales/en-US.yml` 新增 `error.post.conflict`、`error.job.conflict` 中英文齐备。
- 形状锁 `post_writes_share_rbac_guard_cas_and_delete_row_count_contract`：断言岗位新增/编辑/删除均持 `rbac_bind`、编辑含快照 CAS/显式列更新/落空区分 400/404 且无 `update_conn(txn` 回退、新增唯一冲突映射、删除 early return 与行数校验、仓储三个软删 SQL 带存活过滤、中英文案存在。
- 形状锁 `job_writes_share_guard_cas_unique_and_delete_rows_contract`：断言五个写入口锁序（本地闸早于共享闸）、显式 ActiveModel + `update_time` 快照 CAS/行数/唯一冲突文案、删除行数校验、`resync` 错误映射、仓储三个软删 SQL 带存活过滤、中英文案存在。
- 真迁移库回归 `b573_post_writes_unique_cas_delete_and_audit_on_migrated_db`：新增重复编码 400 具体文案；拨旧 `update_time` 后 CAS 编辑成功推进时间、保留缺省排序/状态/备注与 `create_by`、UPDATE 审计 1 条；改名撞码 400 且原行/时间/审计不变；批量删除重复 id 去重、改名软删、DELETE 审计 1 条、他岗位不受影响；重复删除 404 且不改删除时刻/不重复审计；直调软删 SQL 对已删行命中 0 行。
- 真迁移库回归 `b573_job_writes_unique_cas_delete_and_audit_on_migrated_db`：新增写入 `create_time`/`update_time`/`create_by`/`update_by`；同名同组重复新增 400；拨旧 `update_time` 后 CAS 编辑成功推进时间、保留缺省策略/并发/状态/备注与 `create_by`、UPDATE 审计 1 条；改名撞同组已有任务 400 且原行/时间/审计不变；批量删除重复 id 去重、改名软删、DELETE 审计 1 条；重复删除 404 且不改删除时刻/不重复审计；删后编辑 404；直调软删 SQL 命中 0 行；验证任务调度器构建与清理走真实组件。

## 4. 验证

| 命令 | 结果 |
| --- | --- |
| 后端 `cargo test --lib service::sys_post_service::` | 7 passed、0 failed（12.27s；原 5 + 新增 2） |
| 后端 `cargo test --lib service::sys_job_service::` | 20 passed、0 failed（8.74s；原 18 + 新增 2） |
| 后端 `cargo test --lib common::write_guard::` | 18 passed、0 failed（20.38s；原 17 + 新增 1） |
| 后端 `cargo test --lib common::i18n::` | 26 passed、0 failed（5.21s；新增中英文案键影响面） |
| 后端 `cargo test --lib handler::status_enum_guard::` | 5 passed、0 failed（2.09s；写形态守卫影响面） |
| 后端 `cargo fmt -- --check` | FMT_EXIT=0 |
| 后端 `cargo clippy --all-targets -- -D warnings` | CLIPPY_EXIT=0，2m01s（增量编译），零 warning |
| 后端完整集成套件 | 按每十轮全量约定本轮未跑；本机 Redis 6379 未启动，沿用前几批边界 |
| 前端 | 本批未改前端文件，无需前端测试 |

## 5. 同类横向检索

| 维度 | 检索键 | 命中与判定 |
| --- | --- | --- |
| 岗位生产写入口 | `SysPostRepository`、`SysPostService::new`、`sys_post` 原始 SQL 全仓 | 岗位写全部位于 `sys_post_service.rs` 新增/编辑/删除三个入口，均已持 `rbac_bind` 共享闸；用户侧 `sys_user_post` 仅 `add_user`/`edit_user` 写且已持同闸，删除岗位与用户分配严格互斥；仓储软删 SQL 全部补存活过滤；`schema.rs` 原始 SQL 仅迁移/初始化 |
| 定时任务生产写入口 | `SysJobService::new`、`JobScheduler`、`sys_job` 原始 SQL 全仓 | `SysJobService::new` 生产构造点仅 `state.rs`、`initialize/mod.rs` 两处，均传入 `store.clone()`；写入口 `add_job`/`edit_job`/`delete_jobs`/`change_status`/`resync_jobs_after_restore` 全部持共享 `job:write` 闸且锁序固定；调度器启动加载/手动执行不写 `sys_job` 管理行，沿用既有语义 |
| 写闸键空间 | `write_guard.rs` 全部 `*_key` | 新键 `lock:job:write` 与告警、限流、报表配置/数据集、消息渠道、OAuth、RBAC、参数配置、公告、字典等既有闸键互不重叠；`acquire_job_write` 纳入单实现判据并委托 `acquire_named_lock` |
| 软删 SQL 存活过滤 | `soft_delete*` 定义与调用方 | `sys_post` 与 `sys_job` 仓储各三个软删方法均带 `del_flag_alive_condition`，调用方校验 `rows_affected == 1`；同批核查的其它表已在前几批收口 |
| 同族剩余候选（后续批次登记） | `base().update_conn(` 生产代码（排除测试字符串断言） | 仍命中 24 处：`sys_role_service` 5、`sys_tenant_service` 5、`sys_user_service` 4、`sso_service` 2、`sys_dept_service` 2、`sys_menu_service` 2、`sys_msg_service` 2、`sys_pat_service` 2、`sys_tenant_domain_service` 2、`gen_table_service` 1；本批不改动，登记为下批扫描输入 |
| 处理器与前端 | `handler/sys_post_handler.rs`、`handler/sys_job_handler.rs`、`stepby-vue` | 处理器按既有 `ServiceError` 透传 400/404；成功响应字段未变，前端未改，错误 `message` 沿用统一响应链路 |

## 6. 已知边界

- 完整集成套件按每十轮全量约定及本机 Redis 未启动边界未跑；本批跑了岗位/任务服务、写闸、国际化、状态枚举守卫单测及全目标 clippy。
- 写闸为共享态租约锁，TTL 60s 仅兜持锁方崩溃止损；若持锁进程卡顿超 60s，后继者可进入，编辑仍由 `update_time` 快照 CAS 兜底，删除由存活过滤 + `rows_affected` 兜底，极端租约失效下任务调度器动作序仍可能跨实例交错，成本与同范式批次一致。
- 写闸被占用时岗位/任务管理写返回 429 + `Retry-After`；沿用统一并发冲突语义，不改变成功响应。
- 任务调度器仍为「DB 为 source of truth、同步失败仅 warn」既有容错策略；本批不改变跨实例调度器最终一致语义，亦不引入分布式调度器。
- 新增策略：任务五个写入口的锁序固定为进程内 `JOB_SCHED_GATE` 先、共享写闸后；后续修改需保持该顺序避免跨实例死锁风险。
- 本批未改前端文件，前端 HEAD 维持 `b2a66e38f14c5fca76fb430621c4aa02333b5c71`，不触发 lint-staged 备份。

## 7. 提交、悬挂提交与 graphify

- 起点基线三仓 clean：根 `de15b5087f9a2e28b240327a5df5f9084220d003`、后端 `da16580b2bb78da6a1baeea851db0834642d822a`、前端 `b2a66e38f14c5fca76fb430621c4aa02333b5c71`。
- 后端提交 `0448a1532465761a660d7305a5acf3638d416f45` `fix(backend,b573): guard post and job writes with CAS, row counts and shared locks`（9 文件 +970/−57）。

### 收尾记录

- 根仓首提交 `029147cc092d2f2ecd4384e1d89db271d70de21b` `docs(quality,b573): record post and job write governance batch` 已落库；收尾复跑在追加本段形成的未提交 .md 差异上执行，使 `docdelta` 有真实判据对象。
- 前端无代码改动，未产生新的 lint-staged 备份；`dangling_audit.py` 初判 EXIT=0：不可达维持 43 枚，archived 维持 375 枚，无新增不可达提交。
- 文档门禁 `python scripts\run-gates.py --only doc --log _b573_docgate.log`：PASS 7 / FAIL 0 / UNRUN 0（`docgate` 285.7s、`dupdoc` 1.5s、`docdeltasynth` 9.7s、`docdelta` 0.7s、`metricsdoc` 0.9s、`docnumsynth` 1.9s、`docnum` 0.3s，共 300.7s，7 项全 EXIT=0；`docdelta` 采集到 1 份未提交 .md 差异并判定 R1 0 处 / R2 0 处）。
- 11 项手工守卫全部 EXIT=0：`md_table_guard.py`、`doc_heading_guard.py`、`doc_entry_glue_scan.py --gate`、`doc_dup_guard.py --gate`、`md_surface.py --consistency`、`doc_delta_guard.py`、`doc_baseline_check.py --gate`、`n_claim_check.py`、`doc_num_guard.py`、`n_ref_check.py --gate`、`eol_discipline.py`。
- graphify 已执行 `graphify update . *> _b573_graphify.log`（EXIT=0）：增量重提取 22/2774 个扫描文件，重建 46288 nodes / 96327 edges / 1744 communities（b572 为 46254 / 96235 / 1724）；保留 387 saved labels、按 hub 重命名 262 个 community；warning 为 55 个不支持扩展跳过、2 个 `.sql` 缺 `tree_sitter_sql`；`graphify-out` 已被 ignore。
- 终态核验：三仓 `git status --short` 均空；根仓 `ls-tree HEAD` 的 `stepby-axum` / `stepby-vue` 分别指向 `0448a1532465761a660d7305a5acf3638d416f45` / `b2a66e38f14c5fca76fb430621c4aa02333b5c71`，与子仓 HEAD 一致；`python scripts\dangling_audit.py` 维持 EXIT=0（不可达 43 枚、archived 375 枚、无新增不可达提交）。

## 8. 文件清单

- 修改：`stepby-axum/src/common/write_guard.rs`
- 修改：`stepby-axum/locales/zh-CN.yml`
- 修改：`stepby-axum/locales/en-US.yml`
- 修改：`stepby-axum/src/repository/sys_post.rs`
- 修改：`stepby-axum/src/repository/sys_job.rs`
- 修改：`stepby-axum/src/service/sys_post_service.rs`
- 修改：`stepby-axum/src/service/sys_job_service.rs`
- 修改：`stepby-axum/src/state.rs`
- 修改：`stepby-axum/src/initialize/mod.rs`
- 新增：`docs/optimization/quality-batch-573-2026-12-17.md`
- 修改：`CHANGELOG.md`