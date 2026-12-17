# 质量批次 b582 — 租户套餐能力位写并发 CAS、软删防复活与缺失文案治理

- 日期：2026-12-17
- 起点：根 `f292a98fd699008007f9fcf2b6118bb6285c6867` / 后端 `c593b6269c66f430a5655540ebaab55551dac440` / 前端 `b2a66e38f14c5fca76fb430621c4aa02333b5c71`（三仓 clean，b581 终态）
- 性质：P1 套餐能力位整行无条件回写导致并发覆盖/已软删套餐复活；P2 缺失/已删套餐误报“租户不存在”

## 1. 扫描取证

| 扫描面 | 结果 | 判定 |
| --- | --- | --- |
| `service/*.rs` 写面全量复核 | `sys_flow_service.rs` 3 处 `Entity::update(am)` 均为仅 Set 投影列的 ActiveModel 且处于任务状态 CAS 事务链内；`data_rule`/`flow_definition`/`oauth`/`report`/`web_hook` 的 `existing.into()` 后均走 `update_many().set(am)` + `update_time` 快照 CAS；`sys_msg_service` 重试末次回写在写闸 + claim_retry 闸内；`ip_location_service` 为配置 upsert。 | 仅 `sys_tenant_service::set_package_features` 仍存在整行无条件 `SysTenantPackage::update(am).exec(txn)` |
| `sys_tenant_service::set_package_features` 读后写 | 事务外 `load_package` 后把整行 `package.into()` 成 `PkgActiveModel`，仅改 `features/update_by/update_time` 但 ActiveModel 其余列保持旧快照 Set，`SysTenantPackage::update(am)` 按主键覆盖全部列：并发编辑改名/改 menu_ids/停用会被旧值静默覆盖；并发软删会被写回旧 `del_flag='0'` 复活，且事务内 before/after 重读只过滤 package_id 未过滤存活。 | 确认真实缺陷（P1 并发覆盖/已删行复活） |
| `set_package_features` 缺失/已删错误语义 | `load_package` 过滤 `del_flag='0'` 但缺失时抛 `error.tenant.not_found`（“租户不存在”），套餐管理页会显示误导性文案；事务内更新落败也未区分 409 并发冲突与 404 已删/缺失。 | 确认 UX 缺陷（P2 错误语义/文案） |
| 同族套餐写入口 | 全仓检索 `sys_tenant_package` 写面仅此一处生产写入口（套餐列表/查询只读）；套餐种子与租户初始化只读 `features`。 | 收口本函数即覆盖全部套餐能力位写面 |
| 同族快照 CAS 形状 | 同文件已有 `update_tenant_if_snapshot_unchanged` / `update_dept_if_snapshot_unchanged` / `update_tenant_deleted_if_snapshot_unchanged`（b578），均显式列 + `update_time` 快照 + `del_flag` 存活过滤。 | 复用同源形状，可审阅、可锁 |

## 2. 方案比较

| 方案 | 做法 | 结论 |
| --- | --- | --- |
| A. 保留 `SysTenantPackage::update(am)` 仅补 before/after 过滤 | 不改写语句，只在事务内查存活行 | 不采用：整行旧快照仍覆盖并发修改，软删窗口内仍可复活；无法按影响行数区分并发冲突 |
| B. 为套餐表新增 version 列做乐观锁 | 迁移新增 version 并改实体/迁移/种子 | 不采用：`update_time` 已是全仓统一快照列且写入必推进；额外列需迁移与跨表一致性成本 |
| C. 新增 `update_package_if_snapshot_unchanged` 显式列 CAS + 存活过滤 + 事务内 409/404 裁决 + 专属文案（采用） | 仅写 `features/update_by/update_time` 三列，过滤 `package_id` + `del_flag` 存活 + `update_time` 快照（含 NULL）；影响行数 != 1 时重读存活行区分 409 `error.tenant.package_conflict` / 404 `error.tenant.package_not_found`；`load_package` 与事务 before 统一存活过滤并使用套餐专属文案；租户菜单收敛与审计继续同事务。 | **采用**：零迁移、与 b578 同源形状、影响行数判据可回归、冲突/缺失文案准确 |

## 3. 落地（`stepby-axum` 3 文件 + 根仓台账/CHANGELOG）

### F1 套餐能力位快照 CAS 与存活过滤（`service/sys_tenant_service.rs`）

- 在 `set_package_features` 预读套餐时记录 `snapshot_update_time = package.update_time`，不再 `package.into()` 构造整行 ActiveModel；事务内只构造 `PkgActiveModel { features, update_by, update_time, ..Default::default() }` 三列。
- 新增辅助 `update_package_if_snapshot_unchanged(conn, package_id, snapshot_update_time, am)`：`SysTenantPackage::update_many().set(am)` + `package_id` + `del_flag_alive_condition(PkgColumn::DelFlag)`（`del_flag IS NULL OR del_flag='0'`）+ `UpdateTime.eq(t)` / `UpdateTime.is_null()`（含存量 NULL 快照），返回 `rows_affected`。
- 事务内 before 快照读取改为存活过滤 + 套餐专属 404；CAS 影响行数 != 1 时重读存活行，行仍在线返回 409 `error.tenant.package_conflict`，已删返回 404 `error.tenant.package_not_found`；事务映射 `TransactionError<ServiceError>` 保留类型化错误码，提交后才失效权限缓存。
- `load_package` 统一使用 `del_flag_alive_condition` 与 `error.tenant.package_not_found`，修复缺失/已删套餐误报“租户不存在”。

### F2 文案与测试（`locales/zh-CN.yml`、`locales/en-US.yml`、`service/sys_tenant_service.rs`）

- 中英文新增 `error.tenant.package_conflict`。
- 新增真迁移 SQLite 回归 `b582_package_features_snapshot_cas_only_hits_matching_row`：陈旧快照落败、已软删套餐不复活、NULL 快照只能被 `is_null` 快照命中、匹配快照仅命中一次且二次落败、仅显式列写入保留套餐名/menu_ids/配额/状态/备注。
- 新增真服务链路回归 `b582_set_package_features_updates_only_feature_columns_and_rejects_deleted`：全默认能力位落 NULL 且审计列推进、套餐其它列不变；已软删套餐 404 且整行（含 update_time）不变；缺套餐 `package_features` 返回 404。
- 新增形状锁 `b582_package_features_write_uses_snapshot_cas_and_conflict_guard`：函数体必须含快照/CAS/冲突与缺失文案/存活过滤，禁止 `SysTenantPackage::update(` 与整行 `PkgActiveModel = package.into()`；辅助函数必须含 `update_many`、`UpdateTime.eq(t)`、`is_null()`、存活过滤；`load_package` 使用套餐专属文案；中英文键存在。

## 4. 验证

| 命令 | 结果 |
| --- | --- |
| 后端 `cargo test --lib 'service::sys_tenant_service::tests::b582'` | 3 passed、0 failed（2 条真迁移 SQLite 语义/服务回归 + 1 条形状锁） |
| 后端 `cargo test --lib 'service::sys_tenant_service::'` | 27 passed、0 failed（含新增 3 条与既有 b578 租户/部门 CAS 形状锁） |
| 后端 `cargo test --lib 'common::i18n::'` | 26 passed、0 failed |
| 后端 `cargo test --lib 'handler::api_contract_guard::'` | 24 passed、0 failed |
| 后端 `cargo test --lib 'handler::fail_closed_guard::'` | 11 passed、0 failed |
| 后端 `cargo test --lib 'common::soft_delete_policy::'` | 7 passed、0 failed |
| 后端 `cargo fmt -- --check` | FMT_EXIT=0 |
| 后端 `cargo clippy --all-targets -- -D warnings` | CLIPPY_EXIT=0，零 warning |
| 后端完整集成套件 | 按每十轮全量约定本轮仅测变化面/影响面；依赖本机 Redis 6379 的 HTTP/集群集成用例沿用环境边界未执行，本批以真迁移 SQLite 服务回归 + 纯形状锁覆盖变更链路 |
| 前端 | 本批未改前端文件，无需前端测试 |

## 5. 同类横向检索

| 维度 | 检索键 | 命中与判定 |
| --- | --- | --- |
| 套餐能力位生产写面 | `SysTenantPackage::update` | 已全部替换为 `update_package_if_snapshot_unchanged` 显式列 CAS；全仓生产段无整行套餐 update |
| 套餐写入入口 | `set_package_features` / `PkgActiveModel` | 仅服务层 1 处写入口；`load_package` 读路径存活过滤 + 专属 404 文案统一 |
| 同文件租户/部门快照 CAS | `update_tenant_if_snapshot_unchanged` / `update_dept_if_snapshot_unchanged` | b578 已落；b582 套餐 helper 与其同构（update_time 快照含 NULL、存活过滤、rows_affected 判据） |
| 同族事务错误裁决 | `error.tenant.package_conflict` / `error.tenant.package_not_found` | 409 仅行仍在线时返回；404 仅缺失/已删时返回；事务整体回滚不写审计、不改授权、不提前清缓存 |
| 缺失套餐文案 | `load_package` | 从 `error.tenant.not_found` 改为 `error.tenant.package_not_found`（“指定套餐不存在或已停用”），中英文键已核验存在 |
| 软删存活判据 | `del_flag_alive_condition(PkgColumn::DelFlag)` | 兼容存量 `del_flag IS NULL` 与 `'0'`；已软删 `'2'` 不命中、不复活；`sys_tenant_package.del_flag` 列当前 NOT NULL，NULL 分支由形状锁与公共 alive 测试覆盖 |

## 6. 已知边界

- 本机未安装/未启动 Redis 6379，依赖 `TestContext` 的 HTTP/集群集成套件沿用已知环境边界未执行；本批以真迁移 SQLite 服务回归 + 纯形状锁覆盖同一服务写链路，未使用 mock 或占位实现。
- 套餐并发冲突以 `update_time` 快照为判据：两请求在预读后同一快照上竞速，数据库层仅一个更新命中，后到者 409；调用方刷新后重试即可。
- `sys_tenant_package.del_flag` 当前迁移为 NOT NULL，`del_flag_alive_condition` 的 NULL 兼容分支为本仓统一存活判据，不在本批单独放宽列约束。
- 前端未改，前端 HEAD 维持 `b2a66e38f14c5fca76fb430621c4aa02333b5c71`，不触发 lint-staged 备份。

## 7. 提交、悬挂提交与 graphify

- 起点基线三仓 clean：根 `f292a98fd699008007f9fcf2b6118bb6285c6867`、后端 `c593b6269c66f430a5655540ebaab55551dac440`、前端 `b2a66e38f14c5fca76fb430621c4aa02333b5c71`。
- 后端提交 `7f455c0ca973c15a4ef47c44025fb8cadee1a54a` `fix(backend,b582): guard tenant package features with snapshot CAS`（3 文件 +361/−17）。
- 根仓首提交由本台账与 CHANGELOG 首次落库时生成；收尾记录补充提交哈希、门禁/守卫/graphify/悬挂实测结果。
- 收尾复跑在追加本段与收尾记录形成的未提交 .md 差异上执行，使 `docdelta` 有真实判据对象。

### 收尾记录

- 根仓首提交 `b12194e8f73eb62e06b7c4bef8edca1801b00899` `docs(quality,b582): record tenant package features governance batch` 已落库；收尾复跑在追加本段形成的未提交 .md 差异上执行，使 docdelta 有真实判据对象。
- 文档门禁 `python scripts\run-gates.py --only doc --log _b582_docgate.log`：PASS 7 / FAIL 0 / UNRUN 0（`docgate` 244.5s、`dupdoc` 1.6s、`docdeltasynth` 8.2s、`docdelta` 0.6s、`metricsdoc` 0.9s、`docnumsynth` 1.8s、`docnum` 0.2s，共 257.8s，7 项全 EXIT=0；`docdelta` 采集到 1 份未提交 .md 差异（新增 2 行 / 删除 1 行）并判定 R1 0 处 / R2 0 处）。
- 11 项手工守卫全部 EXIT=0：`md_table_guard.py`、`doc_heading_guard.py`、`doc_entry_glue_scan.py --gate`、`doc_dup_guard.py --gate`、`md_surface.py --consistency`、`doc_delta_guard.py`、`doc_baseline_check.py --gate`、`n_claim_check.py`、`doc_num_guard.py`、`n_ref_check.py --gate`、`eol_discipline.py`（收尾记录写入后复跑仍全部 EXIT=0）。
- graphify 已执行 `graphify update . *> _b582_graphify.log`（EXIT=0）：增量重提取 16/2783 个扫描文件，重建 46570 nodes / 96551 edges / 1702 communities（b581 为 46547 / 96513 / 1765）；保留 378 saved labels，社区集合变化后按 hub 重命名 264 个 community；warning 为 55 个不支持扩展跳过、2 个 `.sql` 缺 `tree_sitter_sql`；`graphify-out` 已被 ignore。
- 悬挂审计初判与终检均 EXIT=0：不可达 43 枚（根仓 11、后端 6、前端 26），archived 375 枚，无新增不可达提交；前端无代码改动，未产生新的 lint-staged 备份。
- 终态核验：三仓 `git status --short` 均空；根仓 `git ls-tree HEAD stepby-axum stepby-vue` 分别指向 `7f455c0ca973c15a4ef47c44025fb8cadee1a54a` / `b2a66e38f14c5fca76fb430621c4aa02333b5c71`，与子仓 HEAD 一致。

## 8. 文件清单

- 修改：`stepby-axum/locales/en-US.yml`
- 修改：`stepby-axum/locales/zh-CN.yml`
- 修改：`stepby-axum/src/service/sys_tenant_service.rs`
- 新增：`docs/optimization/quality-batch-582-2026-12-17.md`
- 修改：`CHANGELOG.md`