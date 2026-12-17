# 质量批次 b580 — SCIM 组写并发、幂等删除、管理端审计与守卫锚点治理

- 日期：2026-12-17
- 起点：根 `a96af3d74ff2a34daa6095deea1030ad1702d2e5` / 后端 `3d1df748b4515f3b04b7181891d559ac07b614e6` / 前端 `b2a66e38f14c5fca76fb430621c4aa02333b5c71`（三仓 clean，b579 终态）
- 性质：P1 SCIM 组写入口整行回写、无快照 CAS、并发删除复活与重复删除重复审计；P1 管理端改绑定/映射无审计留痕；P1 守卫登记锚点与当前代码形态失配

## 1. 扫描取证

| 扫描面 | 结果 | 判定 |
| --- | --- | --- |
| `service/scim_group_service.rs` 写更新面 | `put_group` / `patch_group` / `admin_update` / `teardown_group` 均以事务外读取的 `Model` 整行 `into()` 后 `am.update(txn)` 无条件按主键回写，无 `update_time` 快照 CAS、无存活过滤与影响行数判据。 | 确认真实缺陷（P1 组信息并发覆盖、已删组复活、审计 after 失真） |
| `put_group` 并发删除窗口 | 事务外 `find_active` 命中组后进入事务；并发删除提交后迟到 PUT 仍整行写回 `del_flag='0'`，复活已删组并继续成员 diff 授权。 | 确认真实缺陷（P1 授权面复活/并发覆盖） |
| `patch_group` 并发写窗口 | 事务外读 `m`，事务内循环成员增删后以 `current.clone().into()` 整行更新组行，无快照 CAS；审计 after 用内存 `current` 而非库内权威行。 | 确认真实缺陷（P1 并发覆盖/审计失真） |
| `admin_update` 审计与租户过滤 | 仅 `mapping_type.is_some()` 时整行更新组行；只改绑定时不推进组 `update_time`；管理端改 `mappingType` 或绑定集合无 `record_change` 审计留痕；`binding_target_ids` 未去重；旧逻辑未传真实操作人。 | 确认真实缺陷（P1 权限变更无审计、重复 target 放大写入） |
| `teardown` / `delete_group` / `admin_delete` / `admin_batch_delete` | `teardown_group` 先撤授权再整行软删，无 CAS/存活过滤；并发或重复删除时事务内 `find_by_id` 未过滤 `del_flag`，后到请求可能再次 teardown、重复写 DELETE 审计或返回成功而非 404；批量删除审计操作人为 `scim` 而非真实管理员。 | 确认真实缺陷（P1 删除幂等/审计操作人失真） |
| 既有守卫登记锚点 | `common::soft_delete_policy` 中 `sys_user` 锚点仍为旧赋值语句 `am.scim_external_id = Set(Some(ext))`、`sys_dict_type` 锚点缺 `&`，与 b572/b579 显式列改造后代码形态失配；`text_length_unit_guard` 未登记 `common/upload.rs` 的 UTF-8 字节快速拒绝，且仍登记已改等值判断的 `captcha.rs code` 字节形态。 | 确认真实守卫失配（预先存在问题，本批一并修复） |
| 同族剩余候选（后续批次登记） | 继续扫描 `src/service/*.rs` 的 `.update(` 与整行回写：`sys_backup_service.rs` 4 处 `backup_repo.update(...)`、`sys_msg_service.rs` `send_log_repo.update(am)`、`sys_oauth_service.rs` 单处 `ActiveModel.update`、`ip_location_service.rs`、`recording_command_service.rs`；`data_rule` / `oauth` / `report` / `web_hook` 仍有 `existing.into()` 整行回写遗留（部分已具备 CAS）。 | 本批不改动未登记候选，保留为下一批扫描输入 |

## 2. 方案比较

| 方案 | 做法 | 结论 |
| --- | --- | --- |
| A. 仅补 `rows_affected` 判据 | 保留 `Model.into()` 整行 `am.update(txn)`，只检查影响行数 | 不采用：陈旧快照仍覆盖并发胜者字段，仍可把已删行写活，审计 after 失真，且无法定位 409/404 |
| B. 给 SCIM 组全部写入口增加独立内存锁 | 在现有 `rbac_bind` 闸外再建按组锁 | 不采用：新增锁序与多实例一致性复杂度，无法覆盖外部直写，且不能替代数据库快照判据 |
| C. 显式列 `ActiveModel` + `update_time` 快照 CAS（含 NULL）+ 存活/行数判据 + 事务内权威重读与 409/404 裁决 + 管理端审计（采用） | 新增共享 `update_group_if_snapshot_unchanged`（`group_id` + `del_flag` 存活条件 + `update_time` 等值/NULL）与 `classify_group_write_miss`；put/patch/admin_update/teardown_group 全走 CAS；管理端更新写 before/after 复合快照并传真实操作人；删除重复幂等为 404；同步更新失配守卫锚点。 | **采用**：零新依赖，兼容 `update_time IS NULL`、`del_flag IS NULL` 存量口径，保持既有成功响应、RBAC 闸与审计语义 |

## 3. 落地（`stepby-axum` 4 文件 + 根仓台账/CHANGELOG）

### F1 SCIM 组写快照 CAS 与冲突裁决（`service/scim_group_service.rs`）

- 新增常量 `GROUP_WRITE_CONFLICT_MSG`、`GROUP_NOT_FOUND_MSG`，以及共享辅助 `update_group_if_snapshot_unchanged`（`ScimGroup::update_many().set(am)` 仅写显式 Set 列，过滤主键 + `del_flag_alive_condition(GroupCol::DelFlag)` + `update_time` 快照等值/NULL，返回 `rows_affected`）、`classify_group_write_miss`（活跃行→409 冲突，不存在或已删→404 `Group not found`）。
- 新增 `binding_ids_of`（组绑定 target 升序去重）与 `snapshot_group_with_bindings`（在 `snapshot_with_members` 复合快照上追加 `_binding_targets` 升序去重数组），供管理端更新审计记录成员与绑定 diff。
- `put_group`：新增事务外固化 `snapshot_update_time = m.update_time`；事务内先读 `before_members`，以显式 `GroupAM { display_name, external_id, update_time }` 走 CAS（唯一冲突映射 409 `externalId 已存在`）；0 行命中经 `classify_group_write_miss` 裁决；CAS 成功后按 id 重读存活权威 `group`，用其 `mapping_type` 执行 `diff_members`；审计仍用 `scim_group_put_before/after` 并返回权威 `group`。
- `patch_group`：固化 `snapshot_update_time`；事务内先读 `before_members`，先以仅 `update_time` 的显式 `GroupAM` 抢占并推进组版本（落败 409/404），再重读存活权威 `current` 执行 ops 循环；若 `display_name` 变化则用显式列 `update_many` + 存活过滤落库；随后重读 `saved` 权威行构造 patch after 审计与返回，原末尾整行 `current.clone().into()`/`am.update(txn)` 已删除。

### F2 管理端更新去重、版本推进与权限变更审计（`service/scim_group_service.rs`、`handler/sys_scim_group_handler.rs`）

- `admin_update` 签名新增 `operator_id: i64`、`operator_name: &str`；抢闸后对 `binding_target_ids` 经 `batch_ids::dedupe_preserving_order` 去重，保留原有长度上限、合法性、存在性与租户归属校验。
- 无任何写项时直接返回 `admin_detail`，不空跑事务、不失效权限缓存；有写项时以显式 `GroupAM`（`mapping_type` 可选 Set、`update_time=now`）走快照 CAS 推进组版本，落败经 `classify_group_write_miss` 裁决；事务内重读存活权威行，`mapping_type` 变更时在事务内复检 `GroupBinding` 必须为空。
- 事务内读取改前成员与绑定集合，按目标集合调用 `apply_bindings_diff` 联动成员授权/撤销，再读改后权威组行、成员集合与绑定集合，构造站点 `scim_group_admin_update_before` / `scim_group_admin_update_after` 复合快照（含 `_members` 与 `_binding_targets`），以 `ACTION_UPDATE` 写 `record_change`，操作人经 `resolve_operator(txn, Some(operator_id), Some(operator_name))` 记录真实管理员；提交后失效权限缓存并返回最新 `admin_detail`。
- `sys_scim_group_handler::edit` 同步传入 `operator.user_id_i64()?` 与 `operator.username()`；`remove` 调用 `admin_batch_delete` 同步传入操作人。

### F3 删组幂等、软删 CAS 与批量删除原子性（`service/scim_group_service.rs`）

- `teardown` 签名新增 `operator_id: Option<i64>` 与 `operator_name: &str`；事务内先按主键读取且过滤已删行，已删/不存在直接 404；`before_snapshot` 仍在 `teardown_group` 清成员前读取，`record_change` 使用传入操作人；保持 `lock_rbac_bind` 早于 `transaction::<` 的既有 RBAC 闸序与提交后权限缓存失效。
- `teardown_group` 改为先读活跃组行（已删/不存在 404），显式 `GroupAM { del_flag, external_id(释放唯一键), update_time }` 走 `update_group_if_snapshot_unchanged` CAS，落败裁决 409/404；CAS 命中后才物理清理本组 source 的 `sys_user_role` / `sys_user_dept` 授权与兼职、组成员与组绑定。
- `delete_group` 调 `teardown(group_id, None, "scim")`；`admin_delete` 新增操作人参数并调 `teardown(group_id, Some(operator_id), operator_name)`；`admin_batch_delete` 新增操作人参数，事务内逐 id 读活跃行（已删即 404 整批回滚）并逐组写 DELETE 审计记真实操作人，重复 id 去重保序。

### F4 预先存在守卫失配修复（`common/soft_delete_policy.rs`、`handler/text_length_unit_guard.rs`）

- `soft_delete_policy`：`sys_user` 锚点更新为 `anchor2("src/service/sys_user_service.rs", "scim_external_id: match deleted_scim_external_id")`（覆盖单删与批量删两处显式列释放 SCIM externalId）；`sys_dict_type` 锚点更新为 `soft_delete_key::freed_key(&dict_type, *dict_id, 100)`，与 b572 显式列重构后的真实落地一致。
- `text_length_unit_guard`：登记 `src/common/upload.rs` `file_name` 为 `Unit::Bytes`（UTF-8 最坏 4 字节/字符的 O(1) 快速拒绝，真正上限仍由紧随其后的 `chars().count() <= 255` 判定）；移除已改为等值判断、不再产生字节长度比较的 `src/utils/captcha.rs code` 陈旧登记。

### F5 测试与形状锁（`service/scim_group_service.rs`）

- 新增真迁移 SQLite 回归 `b580_group_write_snapshot_cas_only_hits_matching_row`：验证组快照 CAS 匹配快照命中、陈旧快照 0 行且不覆盖新值、已软删行即便快照一致也不复活、NULL 快照按 `IS NULL` 精确命中，并验证裁决 409/404。
- 新增真迁移服务回归 `b580_delete_group_is_idempotent_and_audited_once`：验证删组释放 externalId、清理成员/绑定与本组 source 授权、保留管理员手授行、第二次删除 404 且 DELETE 审计仅 1 条。
- 新增真迁移服务回归 `b580_admin_update_bindings_and_delete_are_audited_with_operator`：验证管理端绑定去重、推进组 `update_time`、成员获得绑定角色、UPDATE 审计含 `_members`/`_binding_targets` 与真实操作人，随后 `admin_delete` 留痕真实操作人且重复 404。
- 新增真迁移服务回归 `b580_admin_batch_delete_audits_operator_and_rejects_already_deleted`：验证批量删除逐组 DELETE 审计与真实操作人，含已删组批次整笔回滚且不追加审计。
- 新增形状锁 `b580_group_writes_use_snapshot_cas_and_admin_update_is_audited`：锁定 `update_group_if_snapshot_unchanged(` 恰 4 处、生产段无 `.update(txn)` 整行回写、CAS 落败点均有冲突裁决、管理端 before/after 审计站点与复合快照接线存在。
- 同步更新 b472 形状锁中 patch 权威当前行锚点（由 `m.clone()` 改为重读权威行 `current` 的形态），保留 before_members 早于 diff/op 循环的断言。

## 4. 验证

| 命令 | 结果 |
| --- | --- |
| 后端 `cargo test --lib 'service::scim_group_service::'` | 13 passed、0 failed（含新增 4 条真库回归与 1 条 b580 形状锁、b472 既有形状锁） |
| 后端 `cargo test --lib 'common::soft_delete_policy::'` | 7 passed、0 failed（修复失配锚点后复跑） |
| 后端 `cargo test --lib 'handler::text_length_unit_guard::'` | 6 passed、0 failed（登记 upload 字节预算并移除陈旧 captcha 登记后复跑） |
| 后端 `cargo test --lib 'service::scim_service::'` | 8 passed、0 failed |
| 后端 `cargo test --lib 'common::tenant::'` | 31 passed、0 failed（grant_ends_match 4 处计数与租户边界） |
| 后端 `cargo test --lib 'common::page::'` | 22 passed、0 failed |
| 后端 `cargo test --lib 'handler::api_contract_guard::'` | 24 passed、0 failed |
| 后端 `cargo test --lib 'handler::fail_closed_guard::'` | 11 passed、0 failed |
| 后端 `cargo test --lib 'handler::json_id_list_cap_guard::'` | 6 passed、0 failed |
| 后端 `cargo test --lib 'handler::no_panic_guard::'` | 7 passed、0 failed |
| 后端 `cargo test --lib 'common::alive::'` | 2 passed、0 failed |
| 后端 `cargo test --lib 'integration_tests::rbac_binding_integrity::'` | 2 passed、4 failed：仅依赖测试 Redis 6379 的 4 条 HTTP 闸门用例超时（已知环境边界），两条静态守卫（27 项登记与反向控制）通过 |
| 后端 `cargo fmt -- --check` | FMT_EXIT=0 |
| 后端 `cargo clippy --all-targets -- -D warnings` | CLIPPY_EXIT=0，零 warning |
| 后端完整集成套件 | 按每十轮全量约定本轮仅测变化面/影响面；依赖本机 Redis 6379 的 HTTP/集群集成用例沿用环境边界未执行，本批以真迁移 SQLite 服务回归 + 纯形状锁覆盖变更链路 |
| 前端 | 本批未改前端文件，无需前端测试 |

## 5. 同类横向检索

| 维度 | 检索键 | 命中与判定 |
| --- | --- | --- |
| `scim_group_service` 生产段整行更新 | `.update(txn)` / `am.update` | 0 处；四个组写入口均走 `update_group_if_snapshot_unchanged` 快照 CAS（恰 4 处） |
| 组写入口越权/存活读 | `find_by_id` + `del_flag` 内存过滤 | put/patch/admin_update/teardown/teardown_group 均在事务内重读并按 `del_flag != Some("2")` 判活；落败统一 `classify_group_write_miss` |
| 组写入口 RBAC 闸与缓存失效 | `lock_rbac_bind` / `.transaction::<` / `self.invalidate_perms().await` | 既有 7 处写事务与 7 处提交后失效一一对应，`every_group_write_invalidates_perm_cache_after_commit` 通过；`rbac_binding_integrity` 登记表 27 项与 `teardown` 闸序静态守卫通过 |
| 组管理端审计接线 | `snapshot_group_with_bindings` / `record_change` / `scim_group_admin_update_before` / `after` | before/after 均含 `_members` 与 `_binding_targets`；UPDATE/DELETE 审计操作人为传入管理员；`scim_sources_have_no_raw_internal_error_format` 与 `api_contract_guard` 通过 |
| 软删唯一键锚点 | `soft_delete_key::freed_key` | 组删除锚点 `soft_delete_key::freed_key(ext, group_id, 255)` 原样保留；`sys_user` 与 `sys_dict_type` 失配锚点修复后全部 7 条守卫用例通过 |
| 长度单位守卫 | `file_name` / `code` | `upload.rs` 字节快速拒绝已登记；`captcha.rs` 陈旧字节形态登记已移除，6 条守卫用例通过 |
| 同族剩余候选（后续批次） | `src/service/*.rs` `.update(` / `existing.into()` | `sys_backup_service.rs`（4 处 `backup_repo.update`）、`sys_msg_service.rs` `send_log_repo.update(am)`、`sys_oauth_service.rs` 单处 `ActiveModel.update`、`ip_location_service.rs`、`recording_command_service.rs` 及 `data_rule` / `oauth` / `report` / `web_hook` 整行回写遗留登记后续批次逐文件核实 |

## 6. 已知边界

- 本机未安装/未启动 Redis 6379，依赖 `TestContext` 的 HTTP/集群集成套件沿用已知环境边界未执行；`integration_tests::rbac_binding_integrity::` 中 4 条需测试 Redis 的 HTTP 闸门用例实测连接超时失败，其余静态守卫通过；`integration_tests::scim_groups` 依赖同一 Redis，本批改用真迁移 SQLite + `LocalStore` 覆盖同一服务写链路，未使用 mock 或占位实现。
- SCIM 组迁移表 `sys_scim_group.del_flag` 为 `NOT NULL DEFAULT '0'`，真库夹具按真实约束验证存活/已删分支；CAS 辅助仍保留 `del_flag_alive_condition` 对 NULL 兼容口径，与全仓一致。
- 管理端只改绑定时也会推进组 `update_time` 并写 UPDATE 审计；无写项请求返回只读详情且不空闲事务/不失效缓存；SCIM PUT/PATCH 并发冲突返回 409、组已删/不存在返回 404，与既有外部协议错误体一致。
- 成功响应字段不变；前端未改，前端 HEAD 维持 `b2a66e38f14c5fca76fb430621c4aa02333b5c71`，不触发 lint-staged 备份。

## 7. 提交、悬挂提交与 graphify

- 起点基线三仓 clean：根 `a96af3d74ff2a34daa6095deea1030ad1702d2e5`、后端 `3d1df748b4515f3b04b7181891d559ac07b614e6`、前端 `b2a66e38f14c5fca76fb430621c4aa02333b5c71`。
- 后端提交 `4014ffe62b1e53743bb41e02d0a17bbe60df6bb5` `fix(backend,b580): guard scim group writes with snapshot CAS and admin audit`（4 文件 +748/−66）。
- 根仓首提交由本台账与 CHANGELOG 首次落库时生成；收尾记录补充提交哈希、门禁/守卫/graphify/悬挂实测结果。
- 收尾复跑在追加本段与收尾记录形成的未提交 .md 差异上执行，使 `docdelta` 有真实判据对象。

### 收尾记录

- 根仓首提交 `255fb5f18ced0b8e09c5d76cbe13e51150429c0e` `docs(quality,b580): record scim group write governance batch` 已落库；收尾复跑在追加本段形成的未提交 .md 差异上执行，使 `docdelta` 有真实判据对象。
- 文档门禁 `python scripts\run-gates.py --only doc --log _b580_docgate.log`：PASS 7 / FAIL 0 / UNRUN 0（`docgate` 1154.7s、`dupdoc` 1.6s、`docdeltasynth` 10.2s、`docdelta` 0.8s、`metricsdoc` 1.0s、`docnumsynth` 2.0s、`docnum` 0.3s，共 1171s，7 项全 EXIT=0；`docdelta` 采集到 1 份未提交 .md 差异（新增 2 行 / 删除 1 行）并判定 R1 0 处 / R2 0 处）。
- 11 项手工守卫全部 EXIT=0：`md_table_guard.py`、`doc_heading_guard.py`、`doc_entry_glue_scan.py --gate`、`doc_dup_guard.py --gate`、`md_surface.py --consistency`、`doc_delta_guard.py`、`doc_baseline_check.py --gate`、`n_claim_check.py`、`doc_num_guard.py`、`n_ref_check.py --gate`、`eol_discipline.py`（收尾记录写入后复跑仍全部 EXIT=0）。
- graphify 已执行 `graphify update . *> _b580_graphify.log`（EXIT=0）：增量重提取 17/2781 个扫描文件，重建 46521 nodes / 96467 edges / 1706 communities（b579 为 46485 / 96437 / 1721）；保留 380 saved labels，社区集合变化后按 hub 重命名 303 个 community；warning 为 55 个不支持扩展跳过、2 个 `.sql` 缺 `tree_sitter_sql`；`graphify-out` 已被 ignore。
- 悬挂审计初判与终检均 EXIT=0：不可达 43 枚（根仓 11、后端 6、前端 26），archived 375 枚，无新增不可达提交；前端无代码改动，未产生新的 lint-staged 备份。
- 终态核验：三仓 `git status --short` 均空；根仓 `git ls-tree HEAD stepby-axum stepby-vue` 分别指向 `4014ffe62b1e53743bb41e02d0a17bbe60df6bb5` / `b2a66e38f14c5fca76fb430621c4aa02333b5c71`，与子仓 HEAD 一致。

## 8. 文件清单

- 修改：`stepby-axum/src/common/soft_delete_policy.rs`
- 修改：`stepby-axum/src/handler/sys_scim_group_handler.rs`
- 修改：`stepby-axum/src/handler/text_length_unit_guard.rs`
- 修改：`stepby-axum/src/service/scim_group_service.rs`
- 新增：`docs/optimization/quality-batch-580-2026-12-17.md`
- 修改：`CHANGELOG.md`