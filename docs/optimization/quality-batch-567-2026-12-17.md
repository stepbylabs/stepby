# 质量批次 b567 — WebHook 写路径与 SSO 客户端批量软删并发竞态（删后改写、重复 DELETE 审计、半一致级联）

- 日期：2026-12-17
- 起点：根 `db74af2a586a18c48952f3f5d0fa2b5c51d453f6` / 后端 `ace9365e2830c3663b44edb4d55d61291c388692` / 前端 `b2a66e38f14c5fca76fb430621c4aa02333b5c71`（三仓 clean，b566 终态）
- 性质：P1 回调配置与 SSO 凭据配置写路径并发正确性、审计幂等与级联一致性

## 1. 扫描取证

| 扫描面 | 结果 | 判定 |
| --- | --- | --- |
| `service/sys_web_hook_service.rs::edit` | 事务外读取 `existing` 后转为 ActiveModel，事务内 `hook_repo.base().update_conn(txn, am)` 仅按主键无条件覆盖。并发删除提交后仍改写已删回调并写 UPDATE 审计；并发编辑静默覆盖先写者；事务返回的错误类型是 `DbErr`，无法表达 404/409。 | 确认真实缺陷（P1 回调配置并发覆盖与审计失真） |
| `service/sys_web_hook_service.rs::change_status` | 事务外 `get_by_id` 后，事务内直接按主键更状态/时间，无 `del_flag` 条件、无 `update_time` 快照、无 `rows_affected` 校验。并发删除后仍可启停已删回调，并发编辑/启停互相覆盖且无感知。 | 确认真实缺陷（P1 启停覆盖已删行） |
| `service/sys_web_hook_service.rs::remove` | 事务外读取 `existing` 后，事务内先物理删除推送日志，再 `soft_delete_by_ids_conn` 按 id 集合无校验软删并逐行写 DELETE 审计。并发双删两个请求都命中已删行并重复写 DELETE 审计；若与编辑交错，陈旧快照覆盖新值；日志已删后配置软删失败则留下半一致。 | 确认真实缺陷（P1 重复审计与级联原子性） |
| `repository/sys_oauth_client.rs::find_by_pks_conn` | 只按 `sso_client_id IN (...)` 查询，漏掉 `del_flag != '2'` 过滤；唯一调用方 `delete_clients` 会把已软删客户端当存活行返回，导致重复删除再次进入软删/审计链路。 | 确认真实缺陷（P1 存活判定缺口） |
| `service/sso_service.rs::delete_clients` | 事务内批查 `found` 后直接 `soft_delete_by_ids_conn(&txn, ids)` 按 id 集合无校验软删，未校验影响行数；随后按 `found` 全量写 DELETE 审计、删同意记录、收集待吊销项。并发双删重复写 DELETE 审计并重复清理同意记录；并发编辑与删除静默交错。 | 确认真实缺陷（P1 SSO 凭据表审计幂等与级联一致性） |
| 其它写路径横向面 | 全仓 `soft_delete_by_ids_conn` 调用点只剩各 repository 自身定义与包装方法，service 层已无调用；`find_by_pks_conn` 只被 `sso_service::delete_clients` 调用。报表/订阅（b566）、数据规则（b565）、流程定义（b564）已在前批收紧。 | 已核查，本批聚焦两处残留写路径 |

## 2. 方案比较

| 方案 | 做法 | 结论 |
| --- | --- | --- |
| 只补 `del_flag != '2'` 条件 | 只在软删 WHERE 加存活过滤，不校验影响行数、不比较快照 | 不采用：并发双删第二请求影响 0 行但仍容易继续写审计/删同意记录；编辑/启停仍可覆盖已删行 |
| 引入跨实例全局写闸 | 用 `SharedStore` 按表或按租户串行化读-改-写 | 不采用：WebHook 与 SSO 写路径当前无写闸依赖注入，单行状态机用同库行级条件更新即可跨实例生效，改造面更小 |
| 事务内 `update_time` 快照 CAS + 存活条件 + `rows_affected == 1`（采用） | 单行编辑/启停直接条件更新；批量删除逐行条件认领；落空回读存活行区分 404/409；SSO 已删行幂等跳过，仅对真正认领的 `claimed` 行做后续级联与审计 | **采用**：与 b564/b565/b566 同一把 CAS 尺；正常路径返回契约不变；避免删后改写、重复审计和半一致级联；不新增外部依赖 |

## 3. 落地（`stepby-axum` 5 文件）

### F1 WebHook 编辑 CAS（`src/service/sys_web_hook_service.rs::edit`）

- 在 `existing` 被 move 前保存 `snapshot_update_time` 与 `before_snapshot`；事务内改为 `sys_web_hook::Entity::update_many().set(am)`，WHERE 限定 `id = hook_id`、`del_flag != '2'`，并按快照匹配 `update_time`（有值 `eq`，存量 NULL 用 `is_null()`）。
- `changed.rows_affected != 1` 时回读存活行：已删/不存在返回 404 `error.web_hook.not_found`；仍存活返回 409 `error.web_hook.conflict`，事务回滚不写审计。
- 成功后 `find_by_id + del_flag != '2'` 回读库内真值行写 UPDATE 审计，不再依赖旧 ActiveModel 返回值。

### F2 WebHook 启停 CAS（`sys_web_hook_service.rs::change_status`）

- 事务内用 `update_many` 条件更新 `status` 与 `update_time = now`，WHERE `id = id` + `del_flag != '2'` + `update_time` 快照匹配（含 NULL 分支）。
- 影响行数不足时回读存活行区分 404 `error.web_hook.not_found` / 409 `error.web_hook.conflict`；保持原实现无审计的契约不变。

### F3 WebHook 批量删除逐行认领（`sys_web_hook_service.rs::remove`）

- 事务闭包错误类型由 `DbErr` 改为 `ServiceError`，事务错误统一映射 `TransactionError::Transaction` / `Connection`，保证 404/409 不被折叠成 500。
- 对 `existing` 逐行执行 CAS 软删：`del_flag='2'`、`update_time=now`，WHERE `id` + `del_flag != '2'` + `hook.update_time` 快照匹配（含 NULL 分支）。
- 任一行影响行数不为 1：回读存活行，已删返回带 id 的 404，仍存活返回 409 `error.web_hook.conflict`，整批回滚；全部认领成功后才物理清理推送日志并逐行写 DELETE 审计。移除旧 `soft_delete_by_ids_conn` 调用，避免先删日志后失败留下半一致。

### F4 SSO 客户端存活过滤（`src/repository/sys_oauth_client.rs::find_by_pks_conn`）

- 增加 `.filter(Column::DelFlag.ne("2"))`，只返回存活客户端；重复删除已软删客户端时不再被视为“存在”。

### F5 SSO 客户端批量软删 CAS 与幂等（`src/service/sso_service.rs::delete_clients`）

- 对 `found` 逐行事务内 CAS 软删：`del_flag='2'`、`update_time=now`，WHERE `sso_client_id` + `del_flag != '2'` + 快照匹配（含 NULL 分支）。
- 影响行数为 1 的行加入 `claimed`（保留删除前 `Model` 用于审计快照）；影响行数为 0 时回读存活：仍存活返回 409 `error.sso.client_conflict` 并整批回滚，已删则幂等 `continue`。
- 仅对 `claimed` 计算 `client_ids`：非空时才批查/物理删同意记录并收集 `pending_revocations`；仅对 `claimed` 逐行 `audit_delete`。已删行不写第二条 DELETE 审计、不重复删同意、不加入待吊销集。事务提交后 store 侧吊销顺序保持不变。

### F6 双语文案

- `locales/zh-CN.yml`：`error.web_hook.conflict: 回调配置已被其他操作修改或删除，请刷新后重试`，`error.sso.client_conflict: 客户端已被其他操作修改或删除，请刷新后重试`。
- `locales/en-US.yml`：对应英文文案 `The webhook configuration was modified or deleted by another operation; please refresh and retry` 与 `The client was modified or deleted by another operation; please refresh and retry`。

### F7 守卫与回归测试

- 后端形状锁 `webhook_writes_use_cas_and_verify_affected_rows`：按方法切片断言 `edit` / `remove` / `change_status` 均含 `update_many()`、`DelFlag.ne("2")`、`snapshot_update_time`、`UpdateTime.eq(t)` / `is_null()`、`changed.rows_affected != 1`、冲突文案，禁止回退 `.update_conn(txn, am)` 与 `soft_delete_by_ids_conn`；并校验中英文文案存在。
- 后端形状锁 `delete_clients_and_client_lookup_use_alive_cas_guards`：断言 `delete_clients` 使用逐行 CAS、影响行数校验、冲突文案、仅对 `claimed` 做级联与审计，禁止回退 `soft_delete_by_ids_conn`；断言 `find_by_pks_conn` 含 `DelFlag.ne("2")`。
- 后端真迁移库回归 `webhook_edit_status_and_repeat_remove_keep_single_audits_and_refresh_snapshot`：插入回调并拨旧 `update_time`，编辑后刷新快照、保留创建人、仅 1 条 UPDATE 审计；再次拨旧后启停刷新快照并落状态；首次删除成功、重复删除 404、仅 1 条 DELETE 审计；删除后再编辑 404 且不追加 UPDATE 审计。
- 后端真迁移库回归 `delete_clients_repeat_is_idempotent_and_single_audit`：插入两个客户端并拨旧 `update_time`；首次删除刷新快照、`find_by_pks_conn` 不再返回已删行；重复删除幂等且仍仅 1 条 DELETE 审计；已删 + 存活混合批删只给存活行新增 1 条审计。

## 4. 验证

| 命令 | 结果 |
| --- | --- |
| 后端 `cargo test --lib service::sys_web_hook_service::tests::` | 30 passed、0 failed（8.10s；含新增 2 项） |
| 后端 `cargo test --lib service::sso_service::tests::` | 32 passed、0 failed（12.42s；含新增 2 项） |
| 后端 `cargo fmt -- --check` | FMT_EXIT=0 |
| 后端 `cargo clippy --all-targets -- -D warnings` | CLIPPY_EXIT=0，59.82s 零 warning |
| 后端完整集成套件 | 按每十轮全量约定本轮未跑；本机 Redis 6379 未启动，沿用前几批边界 |
| 前端 | 本批未改前端文件，无需前端测试 |

## 5. 同类横向检索

| 维度 | 检索键 | 命中与判定 |
| --- | --- | --- |
| 无校验批量软删 | `soft_delete_by_ids_conn` 全仓扫描 | service 层已无调用，仅剩 repository 定义/包装（`sys_oauth_client`、`sys_report`、`sys_report_sub`、`sys_web_hook`）；本批两处残留 service 调用已改逐行 CAS，形状锁禁止回退 |
| 按主键集合批查存活 | `find_by_pks_conn` 全仓扫描 | 仅 `sso_service::delete_clients` 一处调用；已将存活过滤下沉到 repository，防止未来调用方复用缺过滤查询 |
| WebHook 写路径 | `sys_web_hook_service` 中 `update_conn` / `update_many` / `remove` / `change_status` | `edit` / `change_status` / `remove` 已全部 CAS；`add` 为插入路径不涉及更新竞态；日志删除 `delete_by_hook_ids_conn` 仅在认领成功后事务内执行 |
| SSO 客户端写路径 | `delete_clients` / `toggle_client` / `edit_client` / `rotate_client_secret` | b337/b460 已覆盖轮换 CAS 与事务内审计；本批补齐批量删除；b460 形状锁 `every_oauth_client_write_audits_inside_its_transaction` 继续通过 |
| 前端回调/SSO 管理页 | WebHook 与 SSO 客户端删除、启停、编辑入口 | 本批只改后端并发语义与 409 文案，前端统一拦截器按既有错误码提示；未发现需同步改动的租户过滤或连点守卫缺口 |

## 6. 已知边界

- 完整集成套件按每十轮全量约定及本机 Redis 未启动边界未跑；本批仅跑变化面模块测试与全目标 clippy。
- `add_report` / `edit_report` 编码唯一性并发、`edit_sub` 改挂目标报表并发删除仍沿用 b566 登记边界，未在本批扩大改动面。
- SSO `delete_clients` 的并发已删行现按“幂等跳过”处理：若两请求同时删除同一客户端，落败请求不再删同意记录/写审计/吊销令牌，赢家事务提交后完成级联吊销；该语义与既有“不存在的 id 幂等跳过”一致。
- repository 中 `soft_delete_by_ids_conn` 公共方法仍保留，供未来显式批量场景使用；两处服务层调用已移除并由形状锁守住。
- 本批未改前端文件，前端 HEAD 维持 `b2a66e38f14c5fca76fb430621c4aa02333b5c71`，不触发 lint-staged 备份。

## 7. 提交、悬挂提交与 graphify

- 起点基线三仓 clean：根 `db74af2a586a18c48952f3f5d0fa2b5c51d453f6`、后端 `ace9365e2830c3663b44edb4d55d61291c388692`、前端 `b2a66e38f14c5fca76fb430621c4aa02333b5c71`。
- 后端提交 `4301f8e02c343ccd613c5cd772255811b9b2f969` `fix(backend,b567): guard webhook and sso client writes against concurrent mutations`（5 文件 +643/−33）。
- 前端无代码改动，未产生新的 lint-staged 备份；`dangling_audit.py` 初判 EXIT=0：不可达维持 43 枚，archived 维持 375 枚，无新增不可达提交。
- graphify 已执行 `graphify update . *> _b567_graphify.log`（EXIT=0）：增量重提取 17/2767 个扫描文件，重建 46079 nodes / 95896 edges / 1724 communities（b566 为 46053 / 95856 / 1752）；保留 395 saved labels、245 communities 按 hub 重命名；warning 为 55 个不支持扩展跳过、2 个 `.sql` 缺 `tree_sitter_sql`；`graphify-out` 已被 ignore。

### 收尾记录

- 根仓首提交 `252ee0cd88a4058941731be15b8b4c2fed09651c` 已落库；收尾复跑在追加本段形成的未提交 .md 差异上执行，使 `docdelta` 有真实判据对象。
- 文档门禁 `python scripts\run-gates.py --only doc --log _b567_docgate2.log`：PASS 7 / FAIL 0 / UNRUN 0（`docgate` 176.1s、`dupdoc` 1.3s、`docdeltasynth` 8.2s、`docdelta` 0.6s、`metricsdoc` 0.8s、`docnumsynth` 1.5s、`docnum` 0.2s，共 189s）。
- 11 项手工守卫全部 EXIT=0：`md_table_guard.py`、`doc_heading_guard.py`、`doc_entry_glue_scan.py --gate`、`doc_dup_guard.py --gate`、`md_surface.py --consistency`、`doc_delta_guard.py`、`doc_baseline_check.py --gate`、`n_claim_check.py`、`doc_num_guard.py`、`n_ref_check.py --gate`、`eol_discipline.py`。
- 终态核验：三仓 `git status --short` 均空；根仓 `ls-tree HEAD` 的 `stepby-axum` / `stepby-vue` 分别指向 `4301f8e02c343ccd613c5cd772255811b9b2f969` / `b2a66e38f14c5fca76fb430621c4aa02333b5c71`，与子仓 HEAD 一致；`python scripts\dangling_audit.py` 维持 EXIT=0（不可达 43 枚、archived 375 枚、无新增不可达提交）。

## 8. 文件清单

- 修改：`stepby-axum/locales/zh-CN.yml`
- 修改：`stepby-axum/locales/en-US.yml`
- 修改：`stepby-axum/src/repository/sys_oauth_client.rs`
- 修改：`stepby-axum/src/service/sso_service.rs`
- 修改：`stepby-axum/src/service/sys_web_hook_service.rs`
- 新增：`docs/optimization/quality-batch-567-2026-12-17.md`
- 修改：`CHANGELOG.md`