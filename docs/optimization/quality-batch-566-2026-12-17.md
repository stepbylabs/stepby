# 质量批次 b566 — 报表定义/订阅编辑、启停、删除并发竞态（删后改写、重复 DELETE 审计、启停审计交错）

- 日期：2026-12-17
- 起点：根 `433ca7a5c20a0328ad159fde77a4212d232ce77e` / 后端 `38abb0478fa12a3a156228916e732b310394e8b7` / 前端 `b2a66e38f14c5fca76fb430621c4aa02333b5c71`（三仓 clean，b565 终态）
- 性质：P1 报表配置/订阅并发正确性与数据外流通道审计（删后改写、重复 DELETE 审计、启停审计交错、批量删除半一致）

## 1. 扫描取证

| 扫描面 | 结果 | 判定 |
| --- | --- | --- |
| `service/sys_report_service.rs::edit_report` | 事务外读 `existing` 后构造 ActiveModel，在事务内 `repo.base().update_conn(txn, am)` 按主键无条件覆盖。并发删除提交后仍改写已删报表并写 UPDATE 审计；若改 `report_code` 还会试图占用已释放唯一编码或撞索引；并发两编辑静默覆盖先写者。 | 确认真实缺陷（P1 报表定义/数据口径并发正确性 + 审计） |
| `service/sys_report_service.rs::change_report_status` | 事务外读状态并做「状态相同则跳过」判断，事务内 `update_status_conn` 仅 WHERE `report_id` 且不校验影响行数，after 快照是内存拼装而非回读真值。并发启停可各写一条基于交错的审计，与最终库内状态不一致；并发删除后仍可改已删行。 | 确认真实缺陷（P1 启停审计一致性） |
| `service/sys_report_service.rs::delete_report` | `existing` 在事务外读取；事务内逐行 `update_many()` 只按 `report_id` 过滤，无 `del_flag!='2'`、无 `update_time` 快照、无 `rows_affected` 校验。并发双删两个请求都命中已删行（再次改名/刷新删除时刻），逐行各写一条 DELETE 审计；并发编辑刚提交时用陈旧快照覆盖并误记审计。 | 确认真实缺陷（P1 并发审计幂等/状态一致） |
| `service/sys_report_service.rs::edit_sub` | 与 `edit_report` 同型：事务外读订阅，事务内 `base().update_conn(txn, am)` 按主键无条件覆盖。并发删除后仍改已删订阅并写 UPDATE 审计；并发编辑丢失更新。订阅承载「数据定期发到哪、多久发一次」，属数据外流通道核心参数。 | 确认真实缺陷（P1 数据外流配置并发正确性） |
| `service/sys_report_service.rs::delete_sub` | `existing` 事务外读取；事务内 `soft_delete_by_ids_conn(txn, &ids)` 批量 `UPDATE ... WHERE sub_id IN (...)` 无存活条件、无快照、无影响行数校验。并发双删重复刷新删除时刻并逐行重复写 DELETE 审计。 | 确认真实缺陷（P1 重复审计） |
| `service/sys_report_service.rs::change_sub_status` | 事务外读订阅与状态后，事务内 `base().update_conn(txn, am)` 仅按主键更新 status/update_time；与 `change_report_status` 同型，并发启停审计交错、并发删除后仍改已删行。 | 确认真实缺陷（P1 调度启停一致性） |
| 其它软删/批量写调用点 | 全仓 `soft_delete_by_ids_conn` 仍命中 `sys_web_hook_service::remove` 与 `sso_service` 批量吊销；二者与报表域无直接耦合，且涉及物理删日志/外部会话语义，留待后续批次按同尺单独收口。报表数据集/看板已有 `dataset_conflict`/`dashboard_conflict` 与 b338 引用写闸。 | 已核查，本批聚焦报表定义/订阅 |

## 2. 方案比较

| 方案 | 做法 | 结论 |
| --- | --- | --- |
| 仅给删除加 `del_flag` 条件 | 修重复 DELETE 审计，不修编辑/启停覆盖 | 不采用：编辑/启停仍可改写已删行并写错误审计，且并发编辑仍丢更新 |
| 引入按行/按租户写闸 | 服务层串行化读-改-写 | 需注入 SharedStore 改造构造点，且单行状态机用同库行级 CAS 跨实例即生效无额外依赖 |
| 统一为事务内条件 UPDATE：`update_time` 快照 CAS + `del_flag!='2'` + `rows_affected == 1`（采用） | 编辑/启停/删除全部条件认领当前行；落空回读存活行区分 404（已删）与 409（并发改，新文案 `error.report.conflict` / `error.report_sub.conflict`）；成功后回读库内真值行写审计；批量删除任一行失败整批回滚 | **采用**：与 b564 流程定义、b565 数据规则同一 CAS 尺，覆盖单写与批删且不改变正常路径返回契约 |

## 3. 落地（`stepby-axum/src/service/sys_report_service.rs`）

### F1 报表定义编辑 CAS

- 保存 `before_report.update_time` 快照与 `rid`；事务内改为 `sys_report::Entity::update_many().set(am)`，WHERE 限定 `report_id = rid`、`del_flag != '2'`，按快照匹配 `update_time`（有值 `eq`，存量 NULL 用 `is_null()`）。
- `rows_affected != 1` 时回读存活行：已删/不存在返回 404 `error.report.not_found`；仍存活返回 409 `error.report.conflict`，事务回滚不写审计。
- 成功后按 `find_by_id + del_flag != '2'` 回读真值行写 `audit_update`，不再用旧 ActiveModel 返回值。

### F2 报表定义启停 CAS

- `change_report_status` 保存快照，事务内 `update_many` 条件更新 `status` 与 `update_time = now`（WHERE `report_id` + `del_flag != '2'` + 快照匹配）；落空区分 404/409，回滚不写审计。
- 成功后回读库内真值行作为 `audit_update` 的 after 快照，替换原先手工克隆改字段的拼装值。

### F3 报表定义批量删除逐行认领

- `freed` 每项携带 `(report_id, freed_key, update_time快照)`；事务内级联软删订阅后，逐行条件更新：`del_flag='2'`、`report_code=freed_key`、`update_time=now`，WHERE `report_id` + `del_flag != '2'` + 快照匹配。
- 任一行 `rows_affected != 1`：回读存活行，已删返回 404、并发改返回 409，整个事务回滚（包括已执行的级联订阅软删与前面行更新/审计）。
- 事务错误类型由 `DbErr` 改为 `ServiceError` 并按其它方法同款 `TransactionError` 映射，保证 404/409 语义不被折叠成 500。审计仍按预先读取的行逐条写入。

### F4 订阅编辑 CAS

- `edit_sub` 与 F1 同尺：事务内 `sys_report_sub::Entity::update_many().set(am)`，WHERE `sub_id` + `del_flag != '2'` + `update_time` 快照匹配；落空区分 404 `error.report_sub.not_found` 与 409 `error.report_sub.conflict`；成功回读真值行写 `audit_update`。

### F5 订阅批量删除逐行认领

- `delete_sub` 事务内逐行条件更新 `del_flag='2'`、`update_time=now`，WHERE `sub_id` + `del_flag != '2'` + `update_time` 快照匹配；任一行落空即 404/409 并回滚整批（含前面已软删行与审计）。
- 成功后逐行写 `audit_delete`，快照用事务前读取的存活行；移除原 `soft_delete_by_ids_conn` 无校验批量软删调用。

### F6 订阅启停 CAS

- `change_sub_status` 事务内条件更新 `status`、`update_by`、`update_time=now`，WHERE `sub_id` + `del_flag != '2'` + 快照匹配；落空区分 404/409 回滚不写审计；成功后回读真值行写 after 快照。

### F7 双语文案

- `locales/zh-CN.yml`：`error.report.conflict: 报表已被其他操作修改或删除，请刷新后重试`，`error.report_sub.conflict: 订阅已被其他操作修改或删除，请刷新后重试`。
- `locales/en-US.yml`：对应英文文案 `The report was modified or deleted by another operation; please refresh and retry` 与 `The subscription was modified or deleted by another operation; please refresh and retry`。

### F8 守卫与回归测试

- 后端形状锁 `report_and_sub_writes_use_cas_and_verify_affected_rows`：逐方法切片断言六个写口都包含 `update_time` 快照 CAS（含 NULL 分支）、`DelFlag.ne("2")`、`changed.rows_affected != 1`、各自 409 conflict 文案；禁止回退到 `.update_conn(txn, am)`、`update_status_conn(txn`、`soft_delete_by_ids_conn`。
- 后端真迁移库回归 `report_and_sub_delete_emit_single_audit_under_repeat_delete`：新建报表→首次删除成功→重复删除必须 404→`sys_audit_change` 中该报表 DELETE 审计恰好 1 条；再建报表与订阅→首次删除订阅成功→重复删除 404→订阅 DELETE 审计恰好 1 条。

## 4. 验证

| 命令 | 结果 |
| --- | --- |
| 后端 `cargo test --lib service::sys_report_service::tests::` | 37 passed、0 failed（3.07s；含新增 2 项；修正形状锁切片断言后通过） |
| 后端 `cargo fmt -- --check` | FMT_EXIT=0 |
| 后端 `cargo clippy --all-targets -- -D warnings` | CLIPPY_EXIT=0，39.04s 零 warning |
| 后端完整集成套件 | 按每十轮全量约定本轮未跑；本机 Redis 6379 未启动，沿用前几批边界 |
| 前端 | 本批未改前端文件，无需前端测试 |

## 5. 同类横向检索

| 维度 | 检索键 | 命中与判定 |
| --- | --- | --- |
| service 单行无条件写 | `.update(&txn)` / `.update(&self.db)` / `update_conn(txn, am)` 全量扫描 | 报表定义/订阅两处 `update_conn`、一处 `update_status_conn` 已改 CAS；data_rule_service（b565）与 flow_definition_service（b564）已收紧；scim/user_erasure 为独立统一出口，未扩大 |
| 批量软删无影响行数 | `soft_delete_by_ids_conn` / `soft_delete_by_report_ids_conn` 全量扫描 | 报表订阅批量软删已换逐行 CAS；报表删订阅的级联软删仅在报表主体 CAS 成功的事务内执行，无需单独行级认领；`sys_web_hook_service::remove` 与 `sso_service` 批量软删留待后续批次 |
| 状态启停写审计 | `change_*_status` 中 `update_status_conn`/手工 after 快照 | 报表定义与订阅两处已改回读真值 + CAS；其它模块（如 alert/tenant domain）在更早批次已改用局部列更新/事务内重读 |
| 批量删除整批原子性 | `delete_report` / `delete_sub` 事务闭包错误类型 | 两处均升为 `ServiceError` 并保留 `TransactionError` 映射，单行冲突整体回滚 |
| 前端报表页 | `views/system/report/index.vue`、`sub/index.vue` 的删除/启停/立即推送 | 均已有 `useRowActionGuard` 与 `latestRequest` 守卫，无同页遗漏；后端 409 文案按统一拦截器展示 |

## 6. 已知边界

- `add_report` 与 `edit_report` 的编码唯一性仍是「应用层 exists 预检 + 数据库唯一索引兜底」，极端并发同 code 可能落入 DbErr 500；不在本批单行状态机 CAS 范围内，留待后续批次按写闸收口。
- `edit_sub` 将订阅改挂到另一报表时，`validate_sub` 对目标报表的存在性检查是事务外读；若目标报表在提交前被并发删除，仍可能出现指向已删报表的孤儿订阅（无数据泄露，列表不可用）。完整收口需报表删除与订阅改挂共享写闸，留待后续批次。
- `sys_web_hook_service::remove` 与 `sso_service` 的批量软删同型竞态已登记为下一候选，不在本批改动面内。
- 完整集成套件按每十轮全量约定及本机 Redis 边界未跑；本批未改前端文件。

## 7. 提交、悬挂提交与 graphify

- 起点基线三仓 clean：根 `433ca7a5c20a0328ad159fde77a4212d232ce77e`、后端 `38abb0478fa12a3a156228916e732b310394e8b7`、前端 `b2a66e38f14c5fca76fb430621c4aa02333b5c71`。
- 后端提交 `ace9365e2830c3663b44edb4d55d61291c388692` `fix(backend,b566): guard report and subscription writes against concurrent mutations`（3 文件 +446/−34）。
- 前端无代码改动，未产生新的 lint-staged 备份；`dangling_audit.py` 复判 EXIT=0：不可达维持 43 枚，archived 维持 375 枚，无新增不可达提交。
- graphify 已执行 `graphify update . *> _b566_graphify.log`（EXIT=0）：增量重提取 15/2766 个扫描文件，重建 46053 nodes / 95856 edges / 1752 communities（b565 为 46032 / 95817 / 1701）；保留 395 saved labels、262 communities 按 hub 重命名；warning 为 55 个不支持扩展跳过、2 个 `.sql` 缺 `tree_sitter_sql`；`graphify-out` 已被 ignore。
- 根仓文档与子模块指针提交：`ff9ac33b526e888fe0e8e29e30a3afddf4977ddb` `docs(b566): record report and subscription concurrency guards`（本台账、`CHANGELOG.md`、`stepby-axum`；3 文件 +126/−1）。

### 收尾记录

- 根仓首提交 `ff9ac33b526e888fe0e8e29e30a3afddf4977ddb` 已落库；收尾复跑在追加本段形成的未提交 .md 差异上执行，使 `docdelta` 有真实判据对象。
- 文档门禁 `python scripts\run-gates.py --only doc --log _b566_docgate2.log`：PASS 7 / FAIL 0 / UNRUN 0（`docgate` 126.3s、`dupdoc` 1.0s、`docdeltasynth` 6.3s、`docdelta` 0.6s、`metricsdoc` 0.7s、`docnumsynth` 1.5s、`docnum` 0.2s，共 137s）。
- 11 项手工守卫全部 EXIT=0：`md_table_guard.py`、`doc_heading_guard.py`、`doc_entry_glue_scan.py --gate`、`doc_dup_guard.py --gate`、`md_surface.py --consistency`、`doc_delta_guard.py`、`doc_baseline_check.py --gate`、`n_claim_check.py`、`doc_num_guard.py`、`n_ref_check.py --gate`、`eol_discipline.py`。
- 终态核验：三仓 `git status --short` 均空；根仓 `ls-tree HEAD` 的 `stepby-axum` / `stepby-vue` 分别指向 `ace9365e2830c3663b44edb4d55d61291c388692` / `b2a66e38f14c5fca76fb430621c4aa02333b5c71`，与子仓 HEAD 一致；`python scripts\dangling_audit.py` 维持 EXIT=0（不可达 43 枚、archived 375 枚、无新增不可达提交）。

## 8. 文件清单

- 修改：`stepby-axum/locales/zh-CN.yml`
- 修改：`stepby-axum/locales/en-US.yml`
- 修改：`stepby-axum/src/service/sys_report_service.rs`
- 新增：`docs/optimization/quality-batch-566-2026-12-17.md`
- 修改：`CHANGELOG.md`