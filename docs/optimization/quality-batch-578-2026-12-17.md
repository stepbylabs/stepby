# 质量批次 b578 — 租户生命周期写并发、根部门同步与快照 CAS 治理

- 日期：2026-12-17
- 起点：根 `2c0b08d06314eb6271d298dea6652639d48c6149` / 后端 `b7eadc1e5c499de1ca37e97002e605398619edca` / 前端 `b2a66e38f14c5fca76fb430621c4aa02333b5c71`（三仓 clean，b577 终态）
- 性质：P1 租户新增回填整行覆盖；P1 租户编辑/删除/恢复按主键无条件回写、并发覆盖与已删行污染；P1 租户编辑根部门同步陈旧快照覆盖

## 1. 扫描取证

| 扫描面 | 结果 | 判定 |
| --- | --- | --- |
| `sys_tenant_service.rs::add` 回填 | 同事务插入租户行与根部门后，以 `tenant.clone().into()` 构造整行 `TenantActiveModel` 再 `base().update_conn(txn, am)` 回填 `dept_id`；无显式列约束与影响行数判据。 | 确认可收敛写面（P1 写纪律，新行事务内不可见但保留整行覆盖坏范式） |
| `sys_tenant_service.rs::edit` 租户行 | 事务外 `load_tenant` 读取活跃行，`tenant.clone().into()` 后事务内 `update_conn(txn, am)` 仅按主键更新；无 `update_time` 快照 CAS、无 `del_flag='0'` 过滤、无 `rows_affected` 判据。并发编辑互相覆盖；并发删除后迟到编辑仍改写已删行并写虚假 UPDATE 审计。 | 确认真实缺陷（P1 租户配置并发覆盖/已删行写入/审计失真） |
| `sys_tenant_service.rs::edit` 根部门同步 | 事务外 `base().find_by_id` 可读回软删部门并 `dept.into()` 搬运整行；事务内 `update_conn(txn, dam)` 仅按主键写，并发改部门/删部门后可被租户编辑陈旧快照覆盖或改写已删行。 | 确认真实缺陷（P1 根部门并发覆盖/已删行改写） |
| `sys_tenant_service.rs::remove` | 事务外读取活跃租户并构造整行 `ActiveModel`；事务内复检用户数后按主键 `update_conn(txn, am)` 软删，无 `update_time` 快照 CAS、无 `del_flag='0'` 过滤、无行数判据。并发编辑/启停可被删除覆盖，迟到编辑/删除也可覆盖对方或双写审计。 | 确认真实缺陷（P1 删除与并发写互相覆盖/双审计） |
| `sys_tenant_service.rs::restore` | `find_by_id_any` 读取回收站行后整行 `into()`，事务内 `update_conn(txn, am)` 仅按主键恢复；无 `del_flag='2'` 与 `update_time` 快照判据、无行数校验，并发恢复/外部改写可重复恢复或覆盖。 | 确认真实缺陷（P1 回收站恢复并发/状态机判据缺失） |
| 既有守卫与写闸 | `change_status` 已用状态 CAS 且形状锁断言无 `update_conn`；`remove`/`restore` 入口已持 `acquire_tenant_domain` 租户域名写闸；所有写路径审计在同事务；b336 形状锁锚定复检在租户行软删前。 | 已核对；本批保留写闸与审计同事务，同步更新 b336 锚点并新增 b578 形状锁与真库回归 |
| 剩余同族候选 | `base().update_conn(` 生产代码 10 处：本批清零 `sys_tenant_service` 5 处后剩余 `sys_user_service` 4 处（编辑/单删/批删/导入更新）与 `gen_table_service` 1 处（主表更新）；`sys_dict_service`/`sys_notice_service`/`sys_menu_service`/`sys_report_service`/`sys_web_hook_service` 等命中为测试反向断言字符串。 | 本批清零租户 5 处，剩余 5 处登记为后续批次扫描输入 |

## 2. 方案比较

| 方案 | 做法 | 结论 |
| --- | --- | --- |
| A. 只在旧实现上补 `rows_affected` | 保留 `Model.into()` 与按主键更新，仅检查影响行数是否 0 | 不采用：无法区分并发冲突与已删，陈旧快照仍可覆盖胜者字段，审计 after 仍失真 |
| B. 为租户生命周期新增全局或按租户写闸串行化所有写入口 | 仿照 PAT/域名写闸给编辑/启停/删除/恢复统一加锁 | 不采用：`edit`/`change_status` 等入口与后台任务、外部直写仍须数据库 CAS 兜底；新增锁序会扩大改动面，且无法解决租户外直接改写行的陈旧快照覆盖 |
| C. 显式列 `ActiveModel` + `update_time` 快照 CAS（含 NULL）+ 存活/回收站过滤 + 行数判据 + 事务内重读裁决与权威审计（采用） | 新增租户在册/回收站与根部门三个 `update_many().set(am)` 快照 CAS 辅助；`add` 只回填 `dept_id` 并校验行数；`edit` 租户行与根部门分别 CAS，落败区分 404/409；`remove` 落败区分 409 冲突与 404 已删；`restore` 仅命中 `del_flag='2'` 且快照一致行，落败区分 400 未删/409 冲突/404 不存在；成功回读权威行写同事务审计；新增中英文冲突文案。 | **采用**：零新外部依赖、兼容存量 `update_time IS NULL`、保留成功响应字段与既有写闸/审计口径，收敛租户生命周期并发覆盖与已删行污染 |

## 3. 落地（`stepby-axum` 3 文件 + 根仓台账/CHANGELOG）

### F1 租户行快照 CAS 辅助与新增回填收敛（`service/sys_tenant_service.rs`）

- 新增自由函数 `update_tenant_if_snapshot_unchanged`：`SysTenant::update_many().set(am)` 仅写显式 Set 列，过滤 `tenant_id` + `del_flag='0'` + `update_time` 快照等值/NULL，返回 `rows_affected`。
- 新增 `update_tenant_deleted_if_snapshot_unchanged`：过滤 `tenant_id` + `del_flag='2'` + `update_time` 快照等值/NULL，仅回收站恢复路径可用。
- `add` 回填 `dept_id` 改为显式 `TenantActiveModel { dept_id: Set(Some(...)), ..Default::default() }` 经快照 CAS 写入并校验 `rows_affected == 1`；事务错误类型切到 `ServiceError`，保留业务错误并映射连接错误。

### F2 租户编辑/删除/恢复与根部门同步 CAS（`service/sys_tenant_service.rs`、`locales/*.yml`）

- `edit` 改显式 `TenantActiveModel`，仅写名称、平台分配项（三态保持 `NotSet` 不覆盖）、联系信息部分更新/显式清空、备注、`update_by`、`update_time`；事务内 CAS 落败回读活跃行区分 409 `error.tenant.conflict` 与 404 `error.tenant.not_found`，成功回读权威行写 UPDATE 审计。
- `edit` 根部门同步预读改用 `find_active_by_id`，显式 `sys_dept::ActiveModel` 只写部门名/负责人/电话/邮箱/可选排序/审计列；事务内 `update_dept_if_snapshot_unchanged`（存活条件含 `del_flag IS NULL` + `update_time` 快照）落笔；落败回读仍存活返回 409 `error.tenant.dept_conflict`，已被并发删除则跳过同步且不写审计；成功回读权威部门写 UPDATE 审计；套餐收敛仍在同事务且错误统一映射 `ServiceError`。
- `remove` 改显式租户软删列 `ActiveModel`，事务内快照 CAS 落笔；落败回读区分仍活跃 409 `error.tenant.conflict` 与已删 404 `error.tenant.not_found`；保留事务内用户数复检先于软删、级联软删与 PAT 吊销同事务。
- `restore` 改显式恢复列 `ActiveModel`，事务内仅命中回收站且快照一致行；落败回读区分已非删除态 400 `error.tenant.not_deleted`、仍为删除态但快照已变 409 `error.tenant.conflict`、行不存在 404 `error.tenant.not_found`；事务改返回 `ServiceError` 并保留级联恢复同事务。
- `locales/zh-CN.yml` / `en-US.yml` 新增 `error.tenant.conflict` 与 `error.tenant.dept_conflict` 中英文案。

### F3 测试与守卫（`service/sys_tenant_service.rs`）

- 新增真迁移 SQLite 回归 `b578_tenant_lifecycle_snapshot_cas_only_hits_matching_row`：覆盖租户在册/回收站与根部门三类辅助；陈旧快照、错态、重复提交均 0 行，匹配快照命中 1 行并推进时间，NULL `update_time` 快照可用，已删部门与已删租户不被误写，陈旧请求不覆盖已提交新值。
- 新增形状锁 `b578_tenant_lifecycle_writes_use_snapshot_cas_and_conflict_guards`：锁定 `add`/`edit`/`remove`/`restore` 分别调用对应快照 CAS 辅助、不得回退 `update_conn`、落败带冲突裁决；根部门同步走 `update_dept_if_snapshot_unchanged` 与 `dept_conflict`；辅助同时支持等值/NULL 快照并回传影响行数；中英文新文案齐备。
- 同步更新 b336 形状锁 `tenant_remove_rechecks_users_inside_transaction_before_soft_delete` 的软删落笔锚点为 `update_tenant_if_snapshot_unchanged(`，保留事务错误类型、事务内 count 与“复检先于软删”顺序断言。

## 4. 验证

| 命令 | 结果 |
| --- | --- |
| 后端 `cargo test --lib 'service::sys_tenant_service::'` | 24 passed、0 failed（含新增真库与形状锁、b336 守卫、b475 CAS 守卫） |
| 后端 `cargo test --lib 'common::i18n::'` | 26 passed、0 failed（新增文案影响面） |
| 后端 `cargo test --lib 'handler::status_enum_guard::'` | 5 passed、0 failed |
| 后端 `cargo test --lib 'handler::api_contract_guard::'` | 24 passed、0 failed |
| 后端 `cargo test --lib 'service::sys_dept_service::'` | 7 passed、0 failed（根部门同步关联面） |
| 后端 `cargo fmt -- --check` | FMT_EXIT=0 |
| 后端 `cargo clippy --all-targets -- -D warnings` | CLIPPY_EXIT=0，零 warning（首轮修复 `redundant_locals` 后复跑通过） |
| 后端完整集成套件 | 按每十轮全量约定本轮未跑；依赖本机 Redis 6379 的 HTTP/集群集成用例沿用环境边界未执行，本批以真迁移 SQLite 服务回归覆盖变更链路 |
| 前端 | 本批未改前端文件，无需前端测试 |

## 5. 同类横向检索

| 维度 | 检索键 | 命中与判定 |
| --- | --- | --- |
| 本批服务无条件更新 | `sys_tenant_service.rs` 中 `update_conn(` | 生产代码清零；剩余 2 处命中均为形状锁中的反向断言字符串 |
| 租户生命周期写入口 | `add` / `edit` / `change_status` / `remove` / `restore` / `set_package_features` | `add` 回填、`edit` 租户行与根部门、`remove`、`restore` 全部改为显式列快照 CAS；`change_status` 沿用状态 CAS；`set_package_features` 不写租户行，套餐收敛保持同事务 |
| 租户域名写闸与级联 | `acquire_tenant_domain`、`revoke_tenant_pats_conn`、`converge_tenant_role_menus_conn` | `remove`/`restore` 仍持域名写闸；级联软删/恢复与 PAT 吊销/套餐收敛仍在各自事务内，b576 域名写入口回归未受影响 |
| 审计接线 | `sys_tenant_service.rs` 中 `audit_update(` / `audit_delete(` / `audit_insert(` | 所有写入口保持同事务审计；`edit` 租户行与根部门、`remove` 的 before/after 均与快照 CAS 命中行一致，跳过根部门同步时不写虚假审计 |
| 同族剩余候选（后续批次登记） | `base().update_conn(` 生产代码（测试断言字符串与已迁移 helper 不计） | 10 → 5 处：`sys_user_service` 4、`gen_table_service` 1；本批不改动未治理候选，登记为后续扫描输入 |
| 处理器与前端 | `sys_tenant_handler.rs`、`stepby-vue` | 成功响应结构不变；新增并发冲突按 409 透传、恢复前置不满足仍 400、已删 404；前端未改，沿用统一错误 `message` 链路 |

## 6. 已知边界

- 本机未安装/未启动 Redis 6379，依赖 `TestContext` 的 HTTP/集群集成套件沿用已知环境边界未执行；本批以真迁移 SQLite 服务回归同一服务链路，未使用 mock 或占位实现。
- 租户生命周期采用数据库单行 `update_time` 快照 CAS，不新增共享态写闸；`remove`/`restore` 已有租户域名写闸做同租户域名级联串行，其余并发由 CAS 与存活/回收站过滤兜底。
- 存量行 `update_time IS NULL` 通过 `is_null()` 分支兼容；首次成功写入后推进为具体时间，后续按等值快照比较。
- 根部门同步预读若部门已不存在/已软删则跳过同步，与旧语义“dept 不存在跳过”一致；若预读后并发改/删根部门，CAS 落败后仍存活返回 409，已删则跳过同步。
- 成功响应字段未变；`edit` 不传备注仍按既有语义写 NULL（`remark` 不在显式清空白名单）；冲突文案仅新增键，不改既有 `status_conflict` 等键。
- 本批未改前端文件，前端 HEAD 维持 `b2a66e38f14c5fca76fb430621c4aa02333b5c71`，不触发 lint-staged 备份。

## 7. 提交、悬挂提交与 graphify

- 起点基线三仓 clean：根 `2c0b08d06314eb6271d298dea6652639d48c6149`、后端 `b7eadc1e5c499de1ca37e97002e605398619edca`、前端 `b2a66e38f14c5fca76fb430621c4aa02333b5c71`。
- 后端提交 `8c4680c6a87555ec84a4b21cfe7efe733229e282` `fix(backend,b578): guard tenant lifecycle writes with snapshot CAS`（3 文件 +675/−114）。
- 根仓首提交由本台账与 CHANGELOG 首次落库时生成；收尾记录补充提交哈希、门禁/守卫/graphify/悬挂实测结果。
- 收尾复跑在追加本段与收尾记录形成的未提交 .md 差异上执行，使 `docdelta` 有真实判据对象。

### 收尾记录

- 根仓首提交 `405bd5e59520502e9c058cb3162bfdc8ccb6737b` `docs(quality,b578): record tenant lifecycle write governance batch` 已落库；收尾复跑在追加本段形成的未提交 .md 差异上执行，使 `docdelta` 有真实判据对象。
- 文档门禁 `python scripts\run-gates.py --only doc --log _b578_docgate.log`：PASS 7 / FAIL 0 / UNRUN 0（`docgate` 221.3s、`dupdoc` 1.6s、`docdeltasynth` 10.2s、`docdelta` 0.8s、`metricsdoc` 1.1s、`docnumsynth` 2.3s、`docnum` 0.3s，共 238s，7 项全 EXIT=0；`docdelta` 采集到 1 份未提交 .md 差异（新增 3 行 / 删除 1 行）并判定 R1 0 处 / R2 0 处）。
- 11 项手工守卫全部 EXIT=0：`md_table_guard.py`、`doc_heading_guard.py`、`doc_entry_glue_scan.py --gate`、`doc_dup_guard.py --gate`、`md_surface.py --consistency`、`doc_delta_guard.py`、`doc_baseline_check.py --gate`、`n_claim_check.py`、`doc_num_guard.py`、`n_ref_check.py --gate`、`eol_discipline.py`（收尾记录写入后复跑仍全部 EXIT=0）。
- graphify 已执行 `graphify update . *> _b578_graphify.log`（EXIT=0）：增量重提取 16/2779 个扫描文件，重建 46446 nodes / 96364 edges / 1726 communities（b577 为 46422 / 96332 / 1730）；保留 382 saved labels、社区集合变化后按 hub 重命名 292 个 community；warning 为 55 个不支持扩展跳过、2 个 `.sql` 缺 `tree_sitter_sql`；`graphify-out` 已被 ignore。
- 悬挂审计初判与终检均 EXIT=0：不可达 43 枚（根仓 11、后端 6、前端 26），archived 375 枚，无新增不可达提交；前端无代码改动，未产生新的 lint-staged 备份。
- 终态核验：三仓 `git status --short` 均空；根仓 `git ls-tree HEAD stepby-axum stepby-vue` 分别指向 `8c4680c6a87555ec84a4b21cfe7efe733229e282` / `b2a66e38f14c5fca76fb430621c4aa02333b5c71`，与子仓 HEAD 一致。

## 8. 文件清单

- 修改：`stepby-axum/locales/zh-CN.yml`
- 修改：`stepby-axum/locales/en-US.yml`
- 修改：`stepby-axum/src/service/sys_tenant_service.rs`
- 新增：`docs/optimization/quality-batch-578-2026-12-17.md`
- 修改：`CHANGELOG.md`