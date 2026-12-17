# 质量批次 b572 — 通知公告与字典管理写并发、引用完整性与软删幂等

- 日期：2026-12-17
- 起点：根 `bf0d5037a024f96903317aac80bddb8cf521d4ba` / 后端 `b616bbd03d445273bc9ed47ea66906543b1c8190` / 前端 `b2a66e38f14c5fca76fb430621c4aa02333b5c71`（三仓 clean，b571 终态）
- 性质：P1 公告/字典管理写并发覆盖与审计幂等 + P1 公告已读/字典类型-数据引用竞态 + P2 唯一冲突文案与软删影响行数校验

## 1. 扫描取证

| 扫描面 | 结果 | 判定 |
| --- | --- | --- |
| `service/sys_notice_service.rs::edit_notice` | 事务外 `get_notice_by_id` 读旧行，随后把 `existing.into()` 成 ActiveModel，事务内 `update_conn` 仅按主键无条件覆盖；无 CAS 与影响行数校验。并发双改后写者覆盖先写者且审计 `before` 与真实库内版本漂移；并发删除后仍可写 0 行命中并提交 UPDATE 审计。 | 确认真实缺陷（P1 公告并发覆盖与审计失真） |
| `sys_notice_service.rs::delete_notice` | 事务外 `find_by_ids` 预读，事务内调用 `delete_by_ids_conn` 却忽略返回影响行数。并发双删/外部写入导致行缺失时仍可提交并逐行写 DELETE 审计，重复记账且级联清理与审计语义失真。 | 确认真实缺陷（P1 物理删除重复审计） |
| `sys_notice_service.rs::mark_read` / `mark_read_all` / `mark_all_unread_read` | `mark_read` / `mark_read_all` 在事务外先查公告存活/租户再另起连接写 `sys_notice_read`；`mark_read_all` 多租户分批写入也不在同一事务，中途失败会部分成功。删除侧「读公告 → 物理删公告并清已读」与读侧「查得公告存活 → 写已读」无共享互斥，可交错留下指向已删公告的孤儿已读记录（`mark_all_unread_read` 已单事务但仍与删除跨事务竞争）。 | 确认真实缺陷（P1 引用完整性/孤儿已读） |
| `service/sys_dict_service.rs::add_dict_type` / `edit_dict_type` | 类型与数据的全部写入口之间没有共享互斥；`add_dict_type` / `edit_dict_type` 的唯一性预检与写库分离，并发同名可撞 `(tenant_id, dict_type)` 唯一索引并退化为通用重复错误；`edit_dict_type` 把 `existing.into()` 后无条件 `update_conn`，无 `update_time` 快照 CAS/行数校验，并发改码或改名可互相覆盖，删后仍可写 UPDATE 审计。 | 确认真实缺陷（P2 并发错误语义 + P1 并发覆盖） |
| `sys_dict_service.rs::delete_dict_types` | 事务外 `find_active_by_ids` 预读，事务内 `soft_delete_with_rename_conn` 与 `soft_delete_by_dict_type_conn` 忽略影响行数；`soft_delete_with_rename_conn` 原 SQL 无存活过滤，重复/并发删除可再次命中已删行、改写删除时刻与重命名并重复写 DELETE 审计。 | 确认真实缺陷（P1 审计幂等/删除时刻） |
| `sys_dict_service.rs::add_dict_data` / `edit_dict_data` / `delete_dict_data` | 新增/编辑先查类型存活（含 `find_effective_by_dict_type` / `find_by_tenant_dict_type`）再写数据，与类型删除/改码级联无互斥，可交错产生 `sys_dict_data.dict_type` 指向已删/旧码的孤儿数据；`edit_dict_data` 整体 `.into()` 后无条件 `update_conn`，无 CAS/行数；`delete_dict_data` 事务外预读、忽略 `soft_delete_many_conn` 影响行数且原 SQL 无存活过滤，重复删除重复写 DELETE 审计；缓存失效依赖删除提交前的预读模型。 | 确认真实缺陷（P1 引用完整性/并发覆盖/重复审计） |
| 写闸基线 | `write_guard.rs` 已验证告警、限流、报表、消息渠道、OAuth、RBAC、参数配置等全局写闸范式；公告与字典尚无对应闸。生产写入均收敛在各自 service 与仓储，仓储写方法无其它 service 调用方。 | 需新增公告/字典两把独立写闸并覆盖全部写入口 |
| 同族横向面 | b571 §5 已登记 `sys_notice_service` / `sys_dict_service` 同族问题，本批按同尺收口；`recycle_service` 对字典表的恢复/彻底删除走通用表 SQL，不经过本批业务 service 写闸，属既有回收站通用架构边界。前端公告/字典页面未改，成功响应字段不变。 | 已核查，本批聚焦公告与字典管理 service |

## 2. 方案比较

| 方案 | 做法 | 结论 |
| --- | --- | --- |
| A. 仅把预读/预检搬进事务，不加跨请求互斥 | 依赖数据库默认隔离级别 | 不采用：读-校验-写仍可并发交错，公告已读与删除、类型改码与数据写可留下孤儿；SQLite 单写序列化不代表 PG/MySQL 一致 |
| B. 只加 CAS 与影响行数校验 | 不引入写闸 | 不采用（保留为兜底）：可拦并发覆盖与重复审计，但拦不住「读校验通过后父行被删/改码再写子行」的引用完整性竞态 |
| C. 按 `(tenant_id, dict_type)` / 公告 ID 分片锁 | 细粒度互斥 | 不采用：字典改码跨键、删除类型需级联多个数据键，公告批量删除/全部已读跨多条；多锁排序复杂且无法覆盖跨层类型可见性判断 |
| D. 公告与字典各一把全局写闸 + 编辑 `update_time` 快照 CAS/行数 + 删除校验实际影响行数 + 唯一冲突具体文案 + 软删 SQL 存活过滤（采用） | 采用方案 | **采用**：沿用 b570/b571 范式；两模块均为低频管理/已读操作，临界区为一次读取/校验 + 单事务（+ 提交后缓存失效），不改表结构、不新增外键、成功响应字段不变，CAS/唯一索引/行数继续兜底租约失效或外部写入 |

## 3. 落地（`stepby-axum` 10 文件）

### F1 新增公告与字典全局写闸（`src/common/write_guard.rs`）

- 新增 `notice_refs_key()` → `lock:notice:refs`、`NOTICE_REFS_TTL_SECS = 60`、`acquire_notice_refs(store)`；新增 `dict_refs_key()` → `lock:dict:refs`、`DICT_REFS_TTL_SECS = 60`、`acquire_dict_refs(store)`，均委托唯一 `acquire_named_lock` 三档语义（占用退避后 429 + Retry-After；存储不可用 503 fail-closed；`HeldLock` fencing token CAS 释放）。
- 两者纳入 `lock_acquire_semantics_have_a_single_implementation` 单实现判据；新增键隔离测试 `notice_and_dict_refs_keys_are_distinct_and_readable`，校验可读前缀且不与既有全部管理闸键冲突。

### F2 通知公告写并发、删除幂等与已读引用完整性（`sys_notice_service.rs`、`repository/sys_notice.rs`、`state.rs`、`scheduler/mod.rs`）

- 注入共享存储：`SysNoticeService` 新增 `store: Arc<dyn SharedStore>`，构造函数改为 `new(db, store)`；`state.rs` 与 `scheduler/mod.rs`（异常登录告警构造公告推送服务处）同步传入 `store.clone()`，`Clone` 共享不改变原调度器变量所有权。
- `edit_notice`：校验后抢 `acquire_notice_refs` 再 `get_notice_by_id`；改为显式 `SysNoticeActiveModel` 仅写可更新列（`notice_title`/`notice_type`/`notice_content`/`status`/`update_by`/`update_time`/`remark`），保留缺省正文/状态/备注部分更新语义；事务内 `SysNoticeEntity::update_many()` + `NoticeColumn::UpdateTime` 快照条件（`Some(eq)` / 存量 `None(is_null)`）+ `rows_affected == 1`，落空回读存活区分 400 `error.notice.conflict` / 404 `error.notice.not_found` 并回滚；成功后事务内回读 `saved` 写 UPDATE 审计。事务连接错误映射 `error.common.tx_failed`。
- `delete_notice`：去重保序且空列表 early return 后抢公告写闸；读取、存在性/租户校验、物理删除、行数校验、逐行 DELETE 审计与 `delete_by_notice_ids_conn` 已读级联清理全部收进同一事务；`deleted.rows_affected != expected` 即 404 `error.notice.not_found` 整批回滚（不写审计、不清已读），命中后才审计；返回 `existing` 供事务后租户广播。
- 已读入口：`mark_read` 抢公告写闸覆盖存活读取与写入窗口；`mark_read_all` 抢闸并把读取/越权校验/按租户分组 `mark_read_batch_conn` 收进单一事务，避免多租户分批部分成功；`mark_all_unread_read` 抢同一把闸，与删除互斥。
- `SysNoticeRepository` 新增 `find_by_id_conn`、`find_by_ids_conn` 事务内查询，原 `find_by_ids` 委托之。

### F3 字典类型/数据写并发、唯一冲突与软删幂等（`sys_dict_service.rs`、`repository/sys_dict_type.rs`、`repository/sys_dict_data.rs`）

- `add_dict_type`：校验后抢 `acquire_dict_refs` 再执行平台/本租户唯一性预检；事务闭包改为 `ServiceError`，`insert_conn` 识别唯一索引冲突映射 400 `error.dict.type_exists`，同事务 `audit_insert`，提交后失效对应层缓存。
- `edit_dict_type`：校验后抢字典写闸再读取/越权校验/改名预检；显式 ActiveModel 仅写 `dict_name`/`dict_type`/`status`/`update_by`/`update_time`/`remark`，保留缺省 status/remark；事务内 `SysDictTypeEntity::update_many()` + `DictTypeColumn::UpdateTime` 快照 CAS，唯一冲突映射 400 `error.dict.type_exists`，行数落空回读存活区分 400 `error.dict.type_conflict` / 404 `error.dict.type_not_found`；CAS 成功后若改码同事务调用 `update_dict_type_conn` 级联数据，回读 `saved` 写 UPDATE 审计，提交后失效新旧 `dict_type` 缓存。
- `delete_dict_types`：去重保序、空列表 early return 后抢闸；事务内 `find_active_by_ids_conn` 读取并校验存在性/平台行/跨租户；按输入顺序逐项 `soft_delete_with_rename_conn` 并校验 `rows_affected == 1`（不足 404 整批回滚），再限归属层级联软删关联数据并写 DELETE 审计；提交后按归属层分组失效缓存。
- `add_dict_data` / `edit_dict_data`：均抢字典写闸后再校验类型存活/同层归属；`edit_dict_data` 显式 ActiveModel 保留缺省排序/英文标签/样式/默认位/状态/备注，事务内 `SysDictDataEntity::update_many()` + `DictDataColumn::UpdateTime` 快照 CAS + `rows_affected == 1`，落空回读区分 400 `error.dict.data_conflict` / 404 `error.dict.data_not_found`，回读 `saved` 写 UPDATE 审计，提交后失效新旧类型缓存。
- `delete_dict_data`：去重保序、空列表 early return 后抢闸；事务内 `find_active_by_ids_conn` 校验存在性/平台行/跨租户，`soft_delete_many_conn` 校验 `rows_affected == expected` 否则 404 `error.dict.data_not_found` 整批回滚，命中后逐行 `audit_delete`；返回模型在提交后按 `(tenant_id, dict_type)` 失效缓存。
- 仓储：`SysDictTypeRepository` / `SysDictDataRepository` 新增事务内 `find_active_by_id_conn`、`find_active_by_ids_conn`（原方法委托之）；`soft_delete_conn`、`soft_delete_with_rename_conn`、`soft_delete_many_conn` 均加 `del_flag_alive_condition` 存活过滤，重复/并发删除不再命中已删行改写删除时刻。

### F4 文案与测试

- `locales/zh-CN.yml` / `locales/en-US.yml` 新增 `error.notice.conflict`、`error.dict.type_conflict`、`error.dict.data_conflict` 中英文齐备。
- 形状锁 `notice_writes_share_guard_cas_and_delete_row_count_contract`：断言 `edit_notice`/`delete_notice`/`mark_read`/`mark_read_all`/`mark_all_unread_read` 均持公告写闸，编辑含快照 CAS/行数/冲突文案且无 `base().update_conn(txn` 回退，删除事务内读取/行数/级联已读，批量已读事务内 `mark_read_batch_conn`，写闸键与中英文案存在。
- 形状锁 `dict_writes_share_guard_cas_and_delete_row_count_contract`：断言六个写入口均持字典写闸，新增预检早于闸后且唯一冲突映射，类型/数据编辑含快照 CAS/行数/冲突文案/级联且无无条件 `update_conn` 回退，两类删除事务内读取/行数校验/级联/审计，写闸键与中英文案存在。
- 真迁移库回归 `notice_admin_cas_delete_audit_and_read_cleanup_work_on_migrated_db`：编辑 CAS 推进 `update_time` 且保留缺省正文/状态/备注并写 1 条 UPDATE 审计；单条/批量已读写入成功；重复 id 删除去重、物理删除、级联清已读且不波及他公告、DELETE 审计仅 1 条；重复删除/删后编辑/删后标记已读均 404，审计与孤儿已读零增长。
- 真迁移库回归 `dict_admin_cas_unique_delete_cascade_and_cache_invalidation_work_on_migrated_db`：新增类型缺省 status 落 `0`、重复类型 400 具体文案；新增数据失效旧缓存；改名撞码 400 且原 `dict_type`/`update_time` 不变；拨旧 `update_time` 改码成功推进快照、保留缺省字段、级联更新数据 `dict_type`、新旧缓存均失效、UPDATE 审计 1 条；数据编辑 CAS 保留缺省字段并清新旧缓存；删除类型去重、重命名软删、级联软删数据、缓存失效、DELETE 审计 1 条、重复删 404 且直调软删 SQL 命中 0 行；批量删除数据去重、缓存失效、审计 1 条、重复删 404 且直调批量软删 SQL 命中 0 行。

## 4. 验证

| 命令 | 结果 |
| --- | --- |
| 后端 `cargo test --lib service::sys_dict_service::` | 10 passed、0 failed（6.95s；原 8 + 新增 2，首次编译 12m02s） |
| 后端 `cargo test --lib service::sys_notice_service::` | 13 passed、0 failed（4.72s；原 11 + 新增 2） |
| 后端 `cargo test --lib common::write_guard::` | 17 passed、0 failed（8.26s；原 16 + 新增 1） |
| 后端 `cargo test --lib common::i18n::` | 26 passed、0 failed（3.01s；新增中英文案键影响面） |
| 后端 `cargo test --lib handler::sys_dict_handler::b439_export_columns` | 2 passed、0 failed（0.01s；字典处理器影响面） |
| 后端 `cargo test --lib handler::status_enum_guard::` | 5 passed、0 failed（1.23s；写形态守卫影响面） |
| 后端 `cargo fmt -- --check` | FMTCHECK_EXIT=0 |
| 后端 `cargo clippy --all-targets -- -D warnings` | CLIPPY_EXIT=0，1m12s（增量编译），零 warning |
| 后端完整集成套件 | 按每十轮全量约定本轮未跑；本机 Redis 6379 未启动，沿用前几批边界 |
| 前端 | 本批未改前端文件，无需前端测试 |

## 5. 同类横向检索

| 维度 | 检索键 | 命中与判定 |
| --- | --- | --- |
| 公告生产写入口 | `SysNoticeRepository`、`SysNoticeService::new`、`notice_repo.`、`sys_notice` 原始 SQL 全仓 | 公告写入口全部在 `sys_notice_service.rs`（`add_notice` 无引用竞争未加闸，`edit_notice`/`delete_notice`/`mark_read`/`mark_read_all`/`mark_all_unread_read` 已持 `notice:refs` 闸）；构造点仅 `state.rs`、`scheduler/mod.rs` 与测试，均已注入 store；`schema.rs` 原始 SQL 仅初始化/测试夹具 |
| 字典生产写入口 | `SysDictTypeRepository::new`、`SysDictDataRepository::new`、`dict_type_repo.`、`dict_data_repo.`、`sys_dict_*` 原始 SQL 全仓 | 生产写全部位于 `sys_dict_service.rs` 的六个写入口，全部已持 `dict:refs` 闸；仓储事务内查询/软删方法补齐存活过滤与行数返回；`schema.rs` 原始 SQL 仅初始化/迁移，`recycle_service.rs` 为通用回收站恢复/彻底删除通道（见已知边界） |
| 写闸键空间 | `write_guard.rs` 全部 `*_key` | 新键 `lock:notice:refs`、`lock:dict:refs` 与告警、限流、报表配置/数据集、消息渠道、OAuth、RBAC、参数配置、租户域名等既有闸键互不重叠；两函数纳入单实现判据并委托 `acquire_named_lock` |
| 软删 SQL 存活过滤 | `soft_delete_with_rename_conn` / `soft_delete_many_conn` / `soft_delete_conn` 调用方 | 字典类型/数据服务仅各一处调用 `soft_delete_with_rename_conn` / `soft_delete_many_conn`，现调用方校验影响行数且 SQL 自带存活过滤；`soft_delete_by_dict_type_conn` 原已带存活过滤，类型删除级联保留其幂等语义 |
| 处理器与前端 | `handler/sys_notice_handler.rs`、`handler/sys_dict_handler.rs`、`stepby-vue/src/views/system/{notice,dict}/` | 处理器按既有 `ServiceError` 透传 400/404；成功响应字段未变，前端未改，错误 `message` 沿用统一响应链路 |
| 回收站影响 | `recycle_service.rs` 中 `sys_dict_type` / `sys_dict_data` 登记 | 字典类型/数据仍在回收站表登记内，服务新写入的软删行（`del_flag='2'` 与重命名）保持既有可恢复/彻底删除语义；回收站通用 SQL 与业务写闸未统一属既有架构边界 |

## 6. 已知边界

- 完整集成套件按每十轮全量约定及本机 Redis 未启动边界未跑；本批跑了公告/字典服务、写闸、国际化、相关处理器形状与状态枚举守卫单测及全目标 clippy。
- 写闸为共享态租约锁，TTL 60s 仅兜持锁方崩溃止损；若持锁进程卡顿超 60s，后继者可进入，编辑仍由 `update_time` 快照 CAS 兜底，删除由存活过滤 + `rows_affected` 兜底，已读/字典引用极端租约失效下仍可能出现并发写交错，成本与同范式批次一致。
- 写闸被占用时公告/字典管理写返回 429 + `Retry-After`，公告标记已读同样受公告写闸保护；沿用统一并发冲突语义，不改变成功响应。
- 回收站 `recycle_service` 的通用恢复/彻底删除 SQL 不经过业务 service 写闸，也不受本批仓储软删方法存活过滤影响；本批不扩大为 22 张回收站表引入业务锁，维持既有回收站边界。
- 字典数据编辑改挂类型仍限定同归属层，跨层搬迁语义不变；公告 `add_notice` 仅插入新行不与既有公告产生引用竞争，未纳入公告写闸。
- 本批未改前端文件，前端 HEAD 维持 `b2a66e38f14c5fca76fb430621c4aa02333b5c71`，不触发 lint-staged 备份。

## 7. 提交、悬挂提交与 graphify

- 起点基线三仓 clean：根 `bf0d5037a024f96903317aac80bddb8cf521d4ba`、后端 `b616bbd03d445273bc9ed47ea66906543b1c8190`、前端 `b2a66e38f14c5fca76fb430621c4aa02333b5c71`。
- 后端提交 `da16580b2bb78da6a1baeea851db0834642d822a` `fix(backend,b572): guard notice and dict writes with CAS, row counts and reference locks`（10 文件 +1463/−308）。
- 前端无代码改动，未产生新的 lint-staged 备份；`dangling_audit.py` 初判 EXIT=0：不可达维持 43 枚，archived 维持 375 枚，无新增不可达提交。
- graphify 已执行 `graphify update . *> _b572_graphify.log`（EXIT=0）：增量重提取 23/2773 个扫描文件，重建 46254 nodes / 96235 edges / 1724 communities（b571 为 46210 / 96154 / 1696）；保留 387 saved labels、按 hub 重命名 283 个 community；warning 为 55 个不支持扩展跳过、2 个 `.sql` 缺 `tree_sitter_sql`；`graphify-out` 已被 ignore。

### 收尾记录

- 根仓首提交 `1728af6389ae83cc5efd9f2a3a7347a2ff7ed2b4` `docs(quality,b572): record notice and dict write governance batch` 已落库；收尾复跑在追加本段形成的未提交 .md 差异上执行，使 `docdelta` 有真实判据对象。
- 文档门禁 `python scripts\run-gates.py --only doc --log _b572_docgate.log`：PASS 7 / FAIL 0 / UNRUN 0（`docgate` 151.0s、`dupdoc` 1.1s、`docdeltasynth` 6.6s、`docdelta` 0.6s、`metricsdoc` 0.7s、`docnumsynth` 1.4s、`docnum` 0.2s，共 162s，7 项全 EXIT=0；`docdelta` 采集到 1 份未提交 .md 差异并判定 R1 0 处 / R2 0 处）。
- 11 项手工守卫全部 EXIT=0：`md_table_guard.py`、`doc_heading_guard.py`、`doc_entry_glue_scan.py --gate`、`doc_dup_guard.py --gate`、`md_surface.py --consistency`、`doc_delta_guard.py`、`doc_baseline_check.py --gate`、`n_claim_check.py`、`doc_num_guard.py`、`n_ref_check.py --gate`、`eol_discipline.py`。
- 终态核验：三仓 `git status --short` 均空；根仓 `ls-tree HEAD` 的 `stepby-axum` / `stepby-vue` 分别指向 `da16580b2bb78da6a1baeea851db0834642d822a` / `b2a66e38f14c5fca76fb430621c4aa02333b5c71`，与子仓 HEAD 一致；`python scripts\dangling_audit.py` 维持 EXIT=0（不可达 43 枚、archived 375 枚、无新增不可达提交）。

## 8. 文件清单

- 修改：`stepby-axum/src/common/write_guard.rs`
- 修改：`stepby-axum/src/repository/sys_notice.rs`
- 修改：`stepby-axum/src/repository/sys_dict_type.rs`
- 修改：`stepby-axum/src/repository/sys_dict_data.rs`
- 修改：`stepby-axum/src/service/sys_notice_service.rs`
- 修改：`stepby-axum/src/service/sys_dict_service.rs`
- 修改：`stepby-axum/src/state.rs`
- 修改：`stepby-axum/src/scheduler/mod.rs`
- 修改：`stepby-axum/locales/zh-CN.yml`
- 修改：`stepby-axum/locales/en-US.yml`
- 新增：`docs/optimization/quality-batch-572-2026-12-17.md`
- 修改：`CHANGELOG.md`