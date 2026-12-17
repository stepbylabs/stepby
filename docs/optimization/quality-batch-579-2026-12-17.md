# 质量批次 b579 — 用户全写面与代码生成表快照 CAS、显式列与并发冲突治理

- 日期：2026-12-17
- 起点：根 `7585a723ed6caaa56ee3292f92fb78805284adc7` / 后端 `8c4680c6a87555ec84a4b21cfe7efe733229e282` / 前端 `b2a66e38f14c5fca76fb430621c4aa02333b5c71`（三仓 clean，b578 终态）
- 性质：P1 `sys_user` 全部写入口按主键无条件回写、整行覆盖与并发覆盖；P1 SCIM/注销擦除旁路写绕过并发裁决；P1 `gen_table` 主表更新/删除无快照判据；P1 用户写面与 RBAC 关联写闸缺口

## 1. 扫描取证

| 扫描面 | 结果 | 判定 |
| --- | --- | --- |
| `sys_user_service.rs` 中 `base().update_conn(` | 4 处命中：`edit_user`、`delete_user`、`delete_users`、`import_users` 更新分支均在事务外读取 `Model` 后 `into()` 整行回写，仅按主键更新，无 `update_time` 快照 CAS、无存活过滤与影响行数判据。 | 确认真实缺陷（P1 账号并发覆盖/已删行改写/审计失真） |
| `sys_user` 实体其余平台写入口 | 扩大扫描同一实体的写面，另发现 `update_profile`、`reset_user_pwd`、`update_user_password`、`update_user_status`、`upgrade_password_hash`、`update_avatar` 6 处无条件按主键更新；并发改密/启停/改资料可互相覆盖，迟到写还可改写已删用户。 | 确认真实缺陷（P1 账号安全与资料并发覆盖） |
| `scim_service.rs` 用户写路径 | `put_user` / `patch_user` / `delete_user` 读取 `Model` 后 `m.into()` 整行 `ActiveModel`，经 `write_user_with_audit` 无条件写回；整行回写还会用旧快照覆盖 `login_ip`/`login_date` 等旁路列。 | 确认真实缺陷（P1 SCIM 并发覆盖/旁路列回退） |
| `user_erasure_service.rs` 注销擦除 | `anonymize_user_locked` 读取目标行后 `target.clone().into()` 整行 `ActiveModel` 并 `am.update(&txn)`，无快照判据；并发编辑/启停/删除可被匿名化覆盖，反向也会覆盖并发胜者。 | 确认真实缺陷（P1 不可逆擦除交叉写并发） |
| `auth_service::update_login_info` 旁路写 | 登录信息只更新 `login_ip`/`login_date`，不推进 `update_time`，因此仅靠快照 CAS 无法防止整行旧模型回写把新登录信息覆盖；用户服务各入口改为显式列可避免该旁路丢失。 | 确认真实耦合面（显式列的必要性） |
| `gen_table_service.rs::update_table` | 1 处 `base().update_conn(`：事务外读取 `Model` 后整行回写，仅按 `table_id` 更新，无 `update_time` 快照 CAS 与影响行数判据。 | 确认真实缺陷（P1 代码生成配置并发覆盖/审计失真） |
| `gen_table_service.rs::delete_tables` | 使用 `repo.delete_by_ids_conn` 按主键批量删除，未比较预读快照；并发更新后迟到删除会删掉新版本，且逐表审计仍按旧 `before_snapshot` 记录。 | 确认真实缺陷（P1 陈旧快照误删/审计不一致） |
| 用户写面与 RBAC 关联闸 | `delete_user` / `delete_users` 未持 `rbac_bind` 闸；`reset_user_pwd` / `update_user_status` 也未持该闸，与角色/部门关联写入口并发时可能在校验后写入新绑定再遇到删号/状态切换；静态登记表仅 23 项。 | 确认真实缺口（P1 引用完整性写闸登记） |
| 既有守卫与写站点锁 | 用户服务已有垂直越权、超管保护、导入列宽与格式校验、写站点口令年龄测试；`pwd_policy` 活性正控锚点仍匹配旧的 `am.pwd_update_time = Set(...)` 赋值形态，显式结构体字段后需更新锚点。 | 已核对；同步更新锚点并新增 b579 真库回归与形状锁 |
| 剩余同族候选 | 其他服务仍存在 `existing.into()` 或 `am.update(txn)` 形态：`data_rule_service`、`report_dataset_service`、`scim_group_service`、`sso_service`、`sys_backup_service`、`sys_oauth_service`、`sys_report_service`、`sys_web_hook_service`（含已有部分 CAS/形状锁，需后续逐文件核实）。 | 本批不扩展修改，登记为后续批次扫描输入 |

## 2. 方案比较

| 方案 | 做法 | 结论 |
| --- | --- | --- |
| A. 只在旧实现上补 `rows_affected` | 保留 `Model.into()` 与按主键整行更新，仅检查影响行数是否 0 | 不采用：陈旧快照仍覆盖并发胜者字段，仍可改写已删行，审计 after 失真，且整行回写覆盖登录信息等旁路列 |
| B. 为用户/SCIM/擦除/gen_table 新增全局或按行写锁串行化 | 仿照 PAT 写闸为所有入口加锁 | 不采用：新增锁序与 Redis 依赖面过大，无法覆盖后台任务/外部直写，且不能替代数据库快照判据；保留现有必要 RBAC 闸即可 |
| C. 显式列 `ActiveModel` + `update_time` 快照 CAS（含 NULL）+ 存活/存在过滤 + 行数判据 + 事务内重读裁决与权威审计（采用） | 在 `sys_user_service` 新增共享 `update_user_if_snapshot_unchanged` 与 `classify_user_write_miss`/`user_write_miss_error`；10 个用户写入口改显式列 CAS；SCIM 与注销擦除复用同一辅助；`delete_user`/`delete_users`/`reset_user_pwd`/`update_user_status` 补 `acquire_rbac_bind` 闸；`gen_table` 主表更新/删除新增独立快照 CAS 辅助；冲突落败统一区分 409/404 并回读权威行写审计；新增中英文冲突文案。 | **采用**：零新依赖、兼容存量 `update_time IS NULL`、消除整行回写旁路覆盖，保持既有成功响应与事务/审计口径 |

## 3. 落地（`stepby-axum` 8 文件 + 根仓台账/CHANGELOG）

### F1 用户写面快照 CAS、RBAC 闸与导入裁决（`service/sys_user_service.rs`、`locales/*.yml`）

- 新增 `pub(crate) enum UserWriteMiss { Conflict, NotFound }`、`classify_user_write_miss`、`user_write_miss_error` 与 `pub(crate) async fn update_user_if_snapshot_unchanged`：`sys_user::Entity::update_many().set(am)` 仅写显式 Set 列，过滤 `user_id` + `user_alive_condition()` + `update_time` 快照等值/NULL，返回影响行数。
- `edit_user` / `delete_user` / `delete_users` / `update_profile` / `reset_user_pwd` / `update_user_password` / `update_user_status` / `upgrade_password_hash` / `update_avatar` / `import_users` 10 个写入口全部改显式 `SysUserActiveModel` + 快照 CAS；落败重读区分 409 `error.user.conflict` 与 404 `error.user.not_found`（批量删除保留 `"{not_found}: {id}"` 文案）。
- `delete_user` / `delete_users` 批量路径新增 `acquire_rbac_bind` 闸；`reset_user_pwd` / `update_user_status` 在昂贵哈希之后、垂直越权校验之前抢同一 RBAC 闸，与角色/部门绑定写入口统一串行；`rbac_binding_integrity` 静态登记表由 23 项扩到 27 项。
- `edit_user` / `reset_user_pwd` / `update_user_status` / `delete_user` / `delete_users` 在 CAS 命中后于事务内回读权威行写 UPDATE/DELETE 审计；`update_profile` / `update_user_password` / `upgrade_password_hash` / `update_avatar` 直连数据库做 CAS 并回读裁决，保持既有审计口径。
- `reset_user_pwd` / `update_user_password` / `upgrade_password_hash` / `update_avatar` 显式推进 `update_time`；`upgrade_password_hash` 仍不刷新 `pwd_update_time`，保留口令过期策略豁免语义。
- `import_users` 更新分支在事务内逐行快照 CAS；落败行计入 `error_list` 且不计 success，不覆盖并发胜者；仅对 CAS 成功且停用的行收集 `deactivated_user_ids`，提交后再执行撤权。

### F2 SCIM 与注销擦除复用快照 CAS 与显式列（`service/scim_service.rs`、`service/user_erasure_service.rs`）

- `put_user` / `patch_user` / `delete_user` 在构造显式列 `sys_user::ActiveModel` 前固化 `snapshot_update_time = m.update_time`；不再 `m.into()` 整行回写，避免覆盖 `login_ip`/`login_date` 等旁路列。
- `write_user_with_audit` 增加 `snapshot_update_time` 参数并返回权威 `sys_user::Model`，内部复用 `update_user_if_snapshot_unchanged`，落败经 `classify_user_write_miss` 返回 409“用户信息已被其他操作修改，请刷新后重试”或 404 `User not found`；成功后事务内重读权威行写审计并返回调用方，PUT/PATCH/DELETE 据此裁决停用撤权，取消写后二次 `find_active`。
- `anonymize_user_locked` 固化 `target.update_time` 后构造显式擦除列 `SysUserActiveModel`（用户名/昵称/联系方式/头像/备注/登录信息/外部标识/口令/状态/删除标记/审计列），复用同一快照 CAS；落败映射 409 `error.user.conflict` / 404 `error.user.not_found`；成功后事务内重读 `saved` 写 `user_erasure_after` 审计；移除不再使用的 `ActiveModelTrait` 导入。

### F3 代码生成表更新/删除快照 CAS（`service/gen_table_service.rs`、`locales/*.yml`）

- 新增 `update_gen_table_if_snapshot_unchanged`（`table_id` + `update_time` 快照含 NULL）与 `classify_gen_table_write_miss`（409 `error.gen.conflict` / 404 `error.gen.table_not_found`）。
- `update_table` 改显式 `GenTableActiveModel`，经上述辅助 CAS 落笔；落败在事务内回读裁决；成功后事务内回读权威行写 UPDATE 审计。
- 新增 `delete_gen_table_if_snapshot_unchanged`（`table_id` + `update_time` 快照含 NULL）与 `delete_tables` 逐表 CAS 删除；任一表落败整批回滚，裁决区分 409 冲突 / 404 `error.gen.table_id_not_found`，审计 `before` 与命中行一致；不再调用 `repo.delete_by_ids_conn`（仓库方法保留）。
- `locales/zh-CN.yml` / `en-US.yml` 新增 `error.user.conflict` 与 `error.gen.conflict` 中英文案。

### F4 测试与守卫（`sys_user_service.rs`、`gen_table_service.rs`、`scim_service.rs`、`user_erasure_service.rs`、`rbac_binding_integrity.rs`、`pwd_policy.rs`）

- 新增真迁移 SQLite 回归 `b579_user_write_snapshot_cas_only_hits_matching_row`：验证用户快照 CAS 仅命中匹配版本存活行，错版本/错 ID/已删行 0 行，NULL 快照兼容，陈旧请求不覆盖新值。
- 新增形状锁 `b579_sys_user_writes_use_snapshot_cas_and_conflict_guards`：锁定 10 个用户写入口使用快照 CAS 与冲突裁决、无回退 `base().update_conn(`/`am.update(txn)`，并校验中英文新文案。
- 新增真迁移 SQLite 回归 `b579_gen_table_update_snapshot_cas_only_hits_matching_row` 与形状锁 `b579_gen_table_update_uses_snapshot_cas_and_conflict_guard`：覆盖主表更新 CAS/删除 CAS 行数判据与冲突文案。
- 新增形状锁 `b579_scim_user_writes_use_snapshot_cas` 与 `b579_anonymize_user_uses_snapshot_cas`：锁定快照在写前固化、复用共享 CAS/裁决辅助，且不再整行 `m.into()` / `target.clone().into()` 回写。
- `rbac_binding_integrity` 新增 4 个用户入口闸序检查（`delete_user` / `delete_users` / `reset_user_pwd` / `update_user_status`），总数 23 → 27；`pwd_policy` 活性正控锚点改为显式结构体字段 `pwd_update_time: Set(Some(now))` 与 `must_change_pwd: Set(Some("0".to_string()))`，保持变异可证伪性。

## 4. 验证

| 命令 | 结果 |
| --- | --- |
| 后端 `cargo test --lib b579` | 6 passed、0 failed |
| 后端 `cargo test --lib 'service::sys_user_service::'` | 31 passed、0 failed（含新增真库与形状锁、导入/掩码/列宽既有守卫） |
| 后端 `cargo test --lib 'service::gen_table_service::'` | 14 passed、0 failed（含新增真库与形状锁、生成代码模板既有守卫） |
| 后端 `cargo test --lib 'service::scim_service::'` | 8 passed、0 failed |
| 后端 `cargo test --lib 'service::user_erasure_service::'` | 5 passed、0 failed |
| 后端 `cargo test --lib 'common::pwd_policy::'` | 9 passed、0 failed（更新锚点后复跑） |
| 后端 `cargo test --lib 'common::i18n::'` | 26 passed、0 failed（新增文案影响面） |
| 后端 `cargo test --lib integration_tests::rbac_binding_integrity::every_binding_writer_holds_the_gate_before_db_access` | 1 passed、0 failed（27 项登记表） |
| 后端 `cargo test --lib integration_tests::rbac_binding_integrity::ordered_gate_is_not_reported` | 1 passed、0 failed（反向控制） |
| 后端 `cargo test --lib handler::no_panic_guard::no_panic_mod::gen_table_service_must_not_panic_on_empty_import_result` | 1 passed、0 failed |
| 后端 `cargo test --lib 'handler::status_enum_guard::'` | 5 passed、0 failed |
| 后端 `cargo test --lib 'handler::api_contract_guard::'` | 24 passed、0 failed |
| 后端 `cargo test --lib 'handler::fail_closed_guard::'` | 11 passed、0 failed |
| 后端 `cargo test --lib 'handler::contact_format_guard::'` | 5 passed、0 failed |
| 后端 `cargo fmt -- --check` | FMT_CHECK_EXIT=0 |
| 后端 `cargo clippy --all-targets -- -D warnings` | CLIPPY_EXIT=0，零 warning |
| 后端 `cargo test --lib 'integration_tests::i18n_keys::'` | 2 passed、1 failed：`middleware_rejection_messages_follow_negotiated_locale` 连接 Redis 6379 超时（已知环境边界，非代码缺陷） |
| 后端完整集成套件 | 按每十轮全量约定本轮未跑；依赖本机 Redis 6379 的 HTTP/集群集成用例沿用环境边界未执行，本批以真迁移 SQLite 服务回归 + 纯形状锁覆盖变更链路 |
| 前端 | 本批未改前端文件，无需前端测试 |

## 5. 同类横向检索

| 维度 | 检索键 | 命中与判定 |
| --- | --- | --- |
| 无条件基仓更新 | `src` 中 `base().update_conn(` | 生产代码 0 处；剩余命中均为测试反向断言或注释（`gen_table_service`、`sys_dict_service`、`sys_menu_service`、`sys_notice_service`、`sys_user_service` 测试/注释） |
| `sys_user` 实体其余写面 | `SysUserActiveModel` / `sys_user::ActiveModel` / `m.into()` / `target.clone().into()` | 生产写面全部显式列 CAS；其余命中为 `data_rule_service:811` 测试夹具、`sys_oauth_service:1657` 自动建号插入、`sys_tenant_service:1581` 租户管理员插入、`scim_service:516` create 插入，均为插入不是更新 |
| 用户写入入口覆盖 | `edit_user` / `delete_user` / `delete_users` / `update_profile` / `reset_user_pwd` / `update_user_password` / `update_user_status` / `upgrade_password_hash` / `update_avatar` / `import_users` | 10 个入口均显式列 + 快照 CAS；SCIM 3 条与注销擦除共用同一辅助；导入逐行裁决；`add_user` 为插入路径不在更新治理面 |
| RBAC 写闸与关联完整性 | `acquire_rbac_bind`、`rbac_binding_integrity` 登记表 | 新增 4 个用户入口登记（23 → 27）；既有闸序为 `rbac_binding_integrity` 两条静态守卫覆盖通过 |
| 审计接线 | 用户服务/SCIM/擦除/代码生成中的 `snapshot_or_null`、`audit_update`、`record_change` | 既有审计入口均在 CAS 命中后回读权威行写同事务审计，落败回滚不写虚假审计；`update_profile` 等既有直写自助入口保持不写审计口径仅补 CAS |
| 登录信息旁路列 | `auth_service::update_login_info`、`login_ip`/`login_date` | 不推进 `update_time`；本批 SCIM/擦除改为显式列，用户服务各入口也用显式列，陈旧模型不再整行回写覆盖登录信息 |
| 处理器与前端 | `sys_user_handler.rs`、`gen_table_handler.rs`、`scim` 路由、`stepby-vue` | 成功响应结构不变；新增并发冲突按 409 透传、已删/不存在 404；SCIM 冲突文案与既有 409 语义一致；前端未改，沿用统一错误 `message` 链路 |
| 同族剩余候选（后续批次登记） | `existing.into()` / `am.update(txn)` 生产扫描 | `data_rule_service`、`report_dataset_service`、`scim_group_service`、`sso_service`、`sys_backup_service`、`sys_oauth_service`、`sys_report_service`、`sys_web_hook_service` 仍待逐文件核实治理；本批不改动未登记候选 |

## 6. 已知边界

- 本机未安装/未启动 Redis 6379，依赖 `TestContext` 的 HTTP/集群集成套件沿用已知环境边界未执行；`integration_tests::i18n_keys::middleware_rejection_messages_follow_negotiated_locale` 实测因 Redis 连接超时失败，其余 2 条 i18n 键完整性用例通过。本批以真迁移 SQLite 服务回归 + 共享快照 CAS 辅助真库回归 + 纯形状锁覆盖变化链路，未使用 mock 或占位实现。
- 用户/代码生成表采用数据库单行 `update_time` 快照 CAS；不新增共享写闸，保留既有 RBAC 关联闸与各入口既有业务闸；`update_time IS NULL` 存量行通过 `is_null()` 分支兼容，首次成功写入后推进为具体时间。
- `upgrade_password_hash` 仍不刷新 `pwd_update_time`（口令未变，仅哈希算法升级，避免登录重置口令过期时钟）；其余改密/重置/资料/头像写入均推进会话与快照语义所需时间。
- 成功响应字段未变；`reset_user_pwd` / `update_user_password` / `update_avatar` 等失败裁决从旧行为改为 404/409 冲突语义；导入失败行写入 `error_list` 并保持行号映射。
- 登录信息更新不推进 `update_time`，本批通过全部用户写面显式列避免覆盖旁路列；后续新增用户更新入口必须复用 `update_user_if_snapshot_unchanged` 并显式列构造。
- 本批未改前端文件，前端 HEAD 维持 `b2a66e38f14c5fca76fb430621c4aa02333b5c71`，不触发 lint-staged 备份。

## 7. 提交、悬挂提交与 graphify

- 起点基线三仓 clean：根 `7585a723ed6caaa56ee3292f92fb78805284adc7`、后端 `8c4680c6a87555ec84a4b21cfe7efe733229e282`、前端 `b2a66e38f14c5fca76fb430621c4aa02333b5c71`。
- 后端提交 `3d1df748b4515f3b04b7181891d559ac07b614e6` `fix(backend,b579): guard user and gen_table writes with snapshot CAS`（8 文件 +1230/−284）。
- 根仓首提交由本台账与 CHANGELOG 首次落库时生成；收尾记录补充提交哈希、门禁/守卫/graphify/悬挂实测结果。
- 收尾复跑在追加本段与收尾记录形成的未提交 .md 差异上执行，使 `docdelta` 有真实判据对象。

### 收尾记录

- 根仓首提交 `4de2215f47edca46393d140ac933aab97468dc1a` `docs(quality,b579): record user and gen_table write governance batch` 已落库；收尾复跑在追加本段形成的未提交 .md 差异上执行，使 `docdelta` 有真实判据对象。
- 文档门禁 `python scripts\run-gates.py --only doc --log _b579_docgate.log`：PASS 7 / FAIL 0 / UNRUN 0（`docgate` 251.1s、`dupdoc` 2.2s、`docdeltasynth` 11.4s、`docdelta` 0.8s、`metricsdoc` 1.0s、`docnumsynth` 2.0s、`docnum` 0.6s，共 269s，7 项全 EXIT=0；`docdelta` 采集到 1 份未提交 .md 差异（新增 1 行 / 删除 0 行）并判定 R1 0 处 / R2 0 处）。
- 11 项手工守卫全部 EXIT=0：`md_table_guard.py`、`doc_heading_guard.py`、`doc_entry_glue_scan.py --gate`、`doc_dup_guard.py --gate`、`md_surface.py --consistency`、`doc_delta_guard.py`、`doc_baseline_check.py --gate`、`n_claim_check.py`、`doc_num_guard.py`、`n_ref_check.py --gate`、`eol_discipline.py`（收尾记录写入后复跑仍全部 EXIT=0）。
- graphify 已执行 `graphify update . *> _b579_graphify.log`（EXIT=0）：增量重提取 21/2780 个扫描文件，重建 46485 nodes / 96437 edges / 1721 communities（b578 为 46446 / 96364 / 1726）；保留 380 saved labels，社区集合变化后按 hub 重命名 299 个 community；warning 为 55 个不支持扩展跳过、2 个 `.sql` 缺 `tree_sitter_sql`；`graphify-out` 已被 ignore。
- 悬挂审计初判与终检均 EXIT=0：不可达 43 枚（根仓 11、后端 6、前端 26），archived 375 枚，无新增不可达提交；前端无代码改动，未产生新的 lint-staged 备份。
- 终态核验：三仓 `git status --short` 均空；根仓 `git ls-tree HEAD stepby-axum stepby-vue` 分别指向 `3d1df748b4515f3b04b7181891d559ac07b614e6` / `b2a66e38f14c5fca76fb430621c4aa02333b5c71`，与子仓 HEAD 一致。

## 8. 文件清单

- 修改：`stepby-axum/locales/en-US.yml`
- 修改：`stepby-axum/locales/zh-CN.yml`
- 修改：`stepby-axum/src/common/pwd_policy.rs`
- 修改：`stepby-axum/src/integration_tests/rbac_binding_integrity.rs`
- 修改：`stepby-axum/src/service/gen_table_service.rs`
- 修改：`stepby-axum/src/service/scim_service.rs`
- 修改：`stepby-axum/src/service/sys_user_service.rs`
- 修改：`stepby-axum/src/service/user_erasure_service.rs`
- 新增：`docs/optimization/quality-batch-579-2026-12-17.md`
- 修改：`CHANGELOG.md`