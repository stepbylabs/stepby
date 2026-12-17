# 质量批次 b568 — 报表配置编码并发、订阅孤儿引用与级联删除时刻

- 日期：2026-12-17
- 起点：根 `200552c774066fe97f86c267876feefd365186ae` / 后端 `4301f8e02c343ccd613c5cd772255811b9b2f969` / 前端 `b2a66e38f14c5fca76fb430621c4aa02333b5c71`（三仓 clean，b567 终态）
- 性质：P1 引用完整性/并发（报表删除 vs 订阅新增/改挂）+ P2 唯一编码冲突文案 + P2 级联软删时刻口径

## 1. 扫描取证

| 扫描面 | 结果 | 判定 |
| --- | --- | --- |
| `service/sys_report_service.rs::add_report` | `report_code` 全局唯一性由 `exists_by_code` 预检后再 INSERT，预检与写事务之间无互斥；并发两个同码新增都能通过预检，后者撞唯一索引，旧实现经 `From<DbErr>` 只得到通用 `error.common.duplicate`（不是带具体 code 的报表文案）。 | 确认真实缺陷（P2 并发错误语义/UX） |
| `sys_report_service.rs::edit_report` | 读旧行、`exists_by_code` 改名预检、`update_time` 快照 CAS 事务三者之间无互斥；并发新增/改名同码或两请求互改成同一码时，CAS 更新撞唯一索引，旧 `.exec(txn).await?` 映射为通用重复错误；且错误文案不点名具体编码。 | 确认真实缺陷（P2 并发唯一冲突） |
| `sys_report_service.rs::add_sub` | `validate_sub` 在事务外 `get_report_by_id` 校验目标报表存活，随后才另开事务 INSERT 订阅；与 `delete_report` 交错时，删除方可先读存活报表、订阅方校验通过后插入并提交、删除方再提交级联软删（看不到刚提交的新订阅），终态留下 `sys_report_sub.report_id` 指向已删 `sys_report` 的存活订阅。 | 确认真实缺陷（P1 引用完整性：孤儿订阅，定时推送空转/失败） |
| `sys_report_service.rs::edit_sub` | 同上：`validate_sub` 校验目标报表存活与 `get_sub_by_id` 在事务外，CAS 改挂事务在另一窗口；与目标报表删除交错可把存活订阅改挂到已删报表。 | 确认真实缺陷（P1 跨报表引用竞态） |
| `sys_report_service.rs::delete_report` | 读存活报表集合 `find_by_ids` 在事务外，事务内逐行 CAS 软删报表后调用 `soft_delete_by_report_ids_conn` 级联软删订阅；与订阅写入无互斥（见上）；级联读取与订阅写入之间存在 check-then-act 窗口。 | 确认真实缺陷（P1 并发窗口） |
| `repository/sys_report_sub.rs::soft_delete_by_report_ids_conn` | 级联更新只按 `report_id IN (...)` 写 `del_flag='2'` 与 `update_time=now`，未过滤已删订阅；先前已单独删除的订阅会被删报表再次改写删除时刻，破坏首次删除时刻口径（与 b566 删除审计/快照口径漂移）。 | 确认真实缺陷（P2 级联软删时刻） |
| 已有写闸与同族入口 | `report_dataset_refs_key` 已覆盖数据集引用；`msg_channel_ref_key` 已覆盖消息渠道-模板（b563）；报表配置-订阅引用当前无闸。`SysReportService` 配置写入口为 `add_report` / `edit_report` / `delete_report` / `add_sub` / `edit_sub` / `delete_sub` / 两个启停；删除订阅与启停已有 b566 CAS，不参与编码/父引用校验。 | 需新增报表配置-订阅引用写闸，并纳入 5 个入口 |
| 其它调用方 | 全仓 `SysReportService` 仅 scheduler `run_due_subscriptions` 只读/更新到期执行，不写配置或订阅挂载关系；`soft_delete_by_report_ids_conn` 唯一调用方是 `delete_report`。 | 无第二套配置写入口，横向收口 |

## 2. 方案比较

| 方案 | 做法 | 结论 |
| --- | --- | --- |
| A. 数据库外键 `sys_report_sub.report_id -> sys_report.report_id` | 由数据库约束阻止悬空引用 | 不采用：报表/订阅均为软删 + 多方言（SQLite/MySQL/PG），软删父行下外键仍指向存在行，无法阻止孤儿；迁移成本与历史行清理面大 |
| B. 仅在 `add_sub` / `edit_sub` 事务内重查报表存活 | 把校验塞进写入事务 | 不采用：删除方仍可在校验读完后才删；SQLite 无 `FOR UPDATE` 行锁，跨实例并发下仍可交错，且需新增多条 conn 查询方法 |
| C. 单进程 `Mutex` 串行化 | 进程内锁 | 不采用：部署支持多实例 + Redis 共享态，进程内锁不能跨实例 |
| D. 唯一索引冲突只统一改文案、不加锁 | 捕获 DbErr 映射 400 具体文案 | 不采用（作为兜底保留）：只能改错误语义，无法阻止孤儿订阅引用竞态 |
| E. 新增全局报表配置/订阅引用写闸（采用）+ 唯一冲突具体文案兜底 + 级联过滤已删行 | `write_guard::report_config_refs_key()` 全局一把，5 个配置/订阅写入口在读库校验前抢闸；`add_report`/`edit_report` 写事务处识别唯一索引冲突兜底具体 400 文案；级联软删过滤 `del_flag != '2'` | **采用**：与 b563 消息引用闸、既有数据集引用闸同范式；不改变成功响应与表结构；同时覆盖编码并发与父引用完整性；级联过滤保留首次删除时刻 |

## 3. 落地（`stepby-axum` 3 文件）

### F1 新增报表配置-订阅引用写闸（`src/common/write_guard.rs`）

- 新增 `report_config_refs_key()` → `lock:report:config:refs`，与 `lock:report:dataset:refs`、`lock:msg:channel:ref` 键空间隔离。
- 新增 `REPORT_CONFIG_REFS_TTL_SECS = 60` 与 `acquire_report_config_refs(store)`，复用唯一 `acquire_named_lock` 三档语义（占用退避 3×200ms 后 429 + Retry-After；存储不可用 503 fail-closed；`HeldLock` 按 fencing token CAS 释放）。
- 全局一把的原因：`report_code` 全局唯一；`delete_report` 按 id 集合级联订阅；`edit_sub` 可跨报表改挂；管理面低频写，临界区为若干次库读 + 单事务。

### F2 五个写入口接入同一把写闸（`src/service/sys_report_service.rs`）

- `add_report`：i18n/类型/config 校验后、`exists_by_code` 预检前抢闸，串行化预检与 INSERT，消除并发同码撞唯一索引窗口。
- `edit_report`：校验后、`get_report_by_id` 与改名 `exists_by_code` 预检前抢闸，串行化读旧行、查重与 CAS 更新事务；与 `delete_report` 的编码释放/删除也互斥。
- `delete_report`：去重与 `find_by_ids` 前抢闸，使存活集合读取、逐行 CAS 软删、订阅级联软删与订阅方校验-写入互斥。
- `add_sub`：i18n 校验后、`validate_sub` 读目标报表存活前抢闸，防止校验通过后报表被删仍插入孤儿订阅。
- `edit_sub`：i18n 校验后、`validate_sub` 与 `get_sub_by_id` 前抢闸，防止把订阅改挂到并发删除中的报表。
- 闸在函数作用域内 RAII 持有，覆盖事务提交之后才释放；`change_*` / `delete_sub` 不涉及编码唯一性或父引用挂载，维持 b566 CAS 即可。

### F3 报表编码唯一冲突具体文案兜底（`sys_report_service.rs`）

- 新增 `report_code_duplicate_error(code)`，统一返回 400 `error.report.code_duplicate`（中英双语文案已带 `%{code}` 点名具体编码）。
- `add_report` 的 `insert_conn` 与 `edit_report` 的 `update_many().exec(txn)` 对 `crate::common::db_error::is_unique_violation(&e)` 单独匹配并返回上述 400；其他数据库错误保持原错误映射。兜底覆盖租约超时或外部写入等预检之外的极端唯一索引冲突；失败改名事务回滚且不写 UPDATE 审计、不刷新 `update_time`。

### F4 级联软删过滤已删订阅（`src/repository/sys_report_sub.rs::soft_delete_by_report_ids_conn`）

- 在 `report_id IN (...)` 条件上增加 `.filter(Column::DelFlag.ne("2"))`：删除报表时只软删仍存活的订阅，已先单独删除的订阅保留首次删除的 `update_time`，不再被级联改写删除时刻。

### F5 守卫与回归测试

- 形状锁 `report_config_writes_share_reference_guard_and_specific_duplicate_errors`：按方法切片断言 `add_report` / `edit_report` / `delete_report` / `add_sub` / `edit_sub` 五个入口均含 `write_guard::acquire_report_config_refs(&self.store)` 且抢闸位置早于各自首个读库锚点（`exists_by_code` / `get_report_by_id` / `find_by_ids` / `validate_sub`）；断言 `add_report` / `edit_report` 含 `is_unique_violation` 与 `report_code_duplicate_error` 兜底，辅助函数使用 `error.report.code_duplicate`；断言写闸文件存在独立键与入口。
- 写闸单测 `report_config_refs_key_is_distinct_and_readable`：键带 `lock:` 前缀、可读且不与数据集引用/消息引用闸撞键；`lock_acquire_semantics_have_a_single_implementation` 纳入 `acquire_report_config_refs` 不得自带抢锁循环。
- 真迁移库回归 `report_code_conflicts_return_specific_error_and_delete_keeps_cascade_consistent`：
  - 同编码新增返回 400 且消息包含具体 `b568_dup`；
  - 改名撞已有编码返回 400 含具体 code，原报表编码与 `update_time` 均不变；
  - 给报表挂订阅并先单独删除、把其 `update_time` 拨旧后再删除报表：订阅仍为已删且 `update_time` 保持旧值（级联不改写删除时刻）；
  - 已删订阅不可改挂（404）、已删报表不可再挂订阅（400 `report_sub.report_not_found`），该报表下存活订阅数为 0；
  - 删除释放编码后可用同编码重新新增表单（编码复用正常）。

## 4. 验证

| 命令 | 结果 |
| --- | --- |
| 后端 `cargo test --lib service::sys_report_service::tests::` | 39 passed、0 failed（5.53s；原 37 + 新增 2） |
| 后端 `cargo test --lib common::write_guard::` | 13 passed、0 failed（10.61s；含新增键测试） |
| 后端 `cargo test --lib handler::status_enum_guard::` | 5 passed、0 failed（1.31s；报表入口未破坏状态枚举守卫） |
| 后端 `cargo test --lib service::dashboard_service::tests::` | 9 passed、0 failed（0.02s；看板测试会扫描报表生产源码，确认无错误折叠回归） |
| 后端 `cargo fmt -- --check` | FMT_EXIT=0 |
| 后端 `cargo clippy --all-targets -- -D warnings` | CLIPPY_EXIT=0，44.81s 零 warning |
| 后端完整集成套件 | 按每十轮全量约定本轮未跑；本机 Redis 6379 未启动，沿用前几批边界 |
| 前端 | 本批未改前端文件，无需前端测试 |

## 5. 同类横向检索

| 维度 | 检索键 | 命中与判定 |
| --- | --- | --- |
| 报表配置写入口 | `sys_report_service.rs` 中 `add_report` / `edit_report` / `delete_report` / `add_sub` / `edit_sub` / `delete_sub` / `change_*` | 涉及 `report_code` 唯一预检的 `add_report`/`edit_report` 与涉及 `report_id` 父引用挂载的 `add_sub`/`edit_sub`/`delete_report` 共 5 个已全部纳入同一把闸；`delete_sub`/两个状态启停不触碰这两类关系，保留 b566 CAS |
| 写闸键空间 | `write_guard.rs` 全部 `*_key` | 新键 `lock:report:config:refs` 与 `lock:report:dataset:refs`、`lock:msg:channel:ref`、`lock:flow:node:*`、`lock:rbac:bind` 等互不重叠；无嵌套抢闸（报表配置写入口不调用其它抢闸方法） |
| 级联软删调用点 | `soft_delete_by_report_ids_conn` 全仓扫描 | 唯一调用方 `delete_report`；已加 `DelFlag.ne("2")` 过滤 |
| 报表配置外部写入 | 全仓 `SysReportService::` 与 `sys_report_service.` 调用 | 仅 scheduler `run_due_subscriptions` 跑到期推送，不写 `report_code`/`report_id` 挂载关系；无第二套配置写入口 |
| 其它引用闸同族 | `dataset_service` / `dashboard_service` / `sys_msg_service` | 分别已有 b338 数据集引用闸与 b563 消息引用闸；本批沿用同范式补齐报表配置-订阅关系 |
| 前端 | 报表/订阅页面错误提示与字段消费 | 成功响应字段与 HTTP 错误码不变（重复编码仍 400，文案更具体），前端按后端 `message` 展示即可；无前端改动 |

## 6. 已知边界

- 完整集成套件按每十轮全量约定及本机 Redis 未启动边界未跑；本批跑了报表服务、写闸、状态枚举守卫与看板服务测试及全目标 clippy。
- 写闸为共享态租约锁，TTL 60s 仅兜持锁方崩溃止损；正常路径由 `HeldLock` 在函数结束时按 fencing token CAS 释放。若持锁进程卡顿超 60s，后继者可进入；此时编码唯一索引与 b566 `update_time` CAS 仍能阻止重复写入/静默覆盖，但极端超时下订阅校验方仍可能基于过期报表校验写入，属租约锁通用边界（与 b563 同口径）。
- 回收站 `recycle_service` 的恢复/清除路径针对已软删行，走自身 `del_flag <> '0'` 原子条件更新与父存在校验，不经过本批配置写闸；其报表恢复改名已由既有 `unrename`/占用判重逻辑处理。
- 本批未改前端文件，前端 HEAD 维持 `b2a66e38f14c5fca76fb430621c4aa02333b5c71`，不触发 lint-staged 备份。

## 7. 提交、悬挂提交与 graphify

- 起点基线三仓 clean：根 `200552c774066fe97f86c267876feefd365186ae`、后端 `4301f8e02c343ccd613c5cd772255811b9b2f969`、前端 `b2a66e38f14c5fca76fb430621c4aa02333b5c71`。
- 后端提交 `e88813d560916692938d86e40ae7f9dededd1aa9` `fix(backend,b568): serialize report config writes and keep subscription cascade consistent`（3 文件 +356/−11）。
- 前端无代码改动，未产生新的 lint-staged 备份；`dangling_audit.py` 初判 EXIT=0：不可达维持 43 枚，archived 维持 375 枚，无新增不可达提交。
- graphify 已执行 `graphify update . *> _b568_graphify.log`（EXIT=0）：增量重提取 15/2768 个扫描文件，重建 46107 nodes / 95960 edges / 1662 communities（b567 为 46079 / 95896 / 1724）；保留 395 saved labels、1662 communities 按 hub 重命名 266 个；warning 为 55 个不支持扩展跳过、2 个 `.sql` 缺 `tree_sitter_sql`；`graphify-out` 已被 ignore。

### 收尾记录

- 根仓首提交 `77debc8599ee45c69767301f8c5dbb8396b8144e` 已落库；收尾复跑在追加本段形成的未提交 .md 差异上执行，使 `docdelta` 有真实判据对象。
- 文档门禁 `python scripts\run-gates.py --only doc --log _b568_docgate2.log`：PASS 7 / FAIL 0 / UNRUN 0（`docgate` 137.0s、`dupdoc` 1.2s、`docdeltasynth` 6.6s、`docdelta` 0.5s、`metricsdoc` 0.7s、`docnumsynth` 1.2s、`docnum` 0.2s，共 147s）。
- 11 项手工守卫全部 EXIT=0：`md_table_guard.py`、`doc_heading_guard.py`、`doc_entry_glue_scan.py --gate`、`doc_dup_guard.py --gate`、`md_surface.py --consistency`、`doc_delta_guard.py`、`doc_baseline_check.py --gate`、`n_claim_check.py`、`doc_num_guard.py`、`n_ref_check.py --gate`、`eol_discipline.py`。
- 终态核验：三仓 `git status --short` 均空；根仓 `ls-tree HEAD` 的 `stepby-axum` / `stepby-vue` 分别指向 `e88813d560916692938d86e40ae7f9dededd1aa9` / `b2a66e38f14c5fca76fb430621c4aa02333b5c71`，与子仓 HEAD 一致；`python scripts\dangling_audit.py` 维持 EXIT=0（不可达 43 枚、archived 375 枚、无新增不可达提交）。

## 8. 文件清单

- 修改：`stepby-axum/src/common/write_guard.rs`
- 修改：`stepby-axum/src/repository/sys_report_sub.rs`
- 修改：`stepby-axum/src/service/sys_report_service.rs`
- 新增：`docs/optimization/quality-batch-568-2026-12-17.md`
- 修改：`CHANGELOG.md`