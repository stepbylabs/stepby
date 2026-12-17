# 质量批次 b577 — SSO 客户端与消息渠道/模板配置写并发、快照 CAS 治理

- 日期：2026-12-17
- 起点：根 `1628438e37557dbdb48a36854ccbc7615d361391` / 后端 `11dad6dbe7645c365c167d123dea8114e5da5a5d` / 前端 `b2a66e38f14c5fca76fb430621c4aa02333b5c71`（三仓 clean，b576 终态）
- 性质：P1 SSO 客户端编辑/启停并发覆盖与密钥写入时间快照过期；P1 消息渠道/模板编辑按主键无条件回写、审计 before 失真与并发删除竞态

## 1. 扫描取证

| 扫描面 | 结果 | 判定 |
| --- | --- | --- |
| `sso_service.rs::edit_client` | 事务外读 `SysOauthClient`，`m.into()` 后事务内 `base().update_conn(txn, am)` 仅按主键更新；无写闸、无 `update_time` 快照 CAS、无 `del_flag` 存活过滤、无 `rows_affected` 判据。并发编辑/启停会互相覆盖 `enabled` 与配置字段，审计 before/after 取旧快照，删除后迟到请求仍可更新已删行。 | 确认真实缺陷（P1 授权配置并发覆盖/已删行写入/审计失真） |
| `sso_service.rs::toggle_client` | 同样锁外读 + `update_conn(txn, am)` 仅按主键改 `enabled`；未写 `update_by`，且提交后按入参 `enabled` 决定是否吊销令牌；并发启停时按陈旧状态误吊销或漏吊销。 | 确认真实缺陷（P1 启停并发/吊销判定/审计） |
| `sso_service.rs::rotate_client_secret` / `clear_previous_client_secret` | 已用 `client_secret_hash` 做 CAS，但 `update_client_if_secret_unchanged` 未过滤 `del_flag!='2'`，且两条路径都未推进 `update_time`（`UpdateMany::set` 不触发 `before_save`）。并发软删/编辑与密钥操作的时间快照不可互认，审计 after 的 `update_time` 与库内不一致。 | 确认真实缺陷（P1 凭据写与存活/快照一致性） |
| `sys_msg_service.rs::edit_channel` | 已有 `acquire_msg_channel_refs` 全局写闸，但 `existing.into()` + 事务内 `update_conn(txn, am)` 仅按主键更新，无 `update_time` 快照 CAS、无 `del_flag='0'` 过滤、无 `rows_affected` 判据；租约过期/外部写入或并发删除后仍覆盖旧快照，审计 after 取旧模型搬运结果；另存在 `get_channel_by_id` 与 `get_channel_model_by_id` 双读。 | 确认真实缺陷（P1 通知出口配置并发/已删行写入/额外查询） |
| `sys_msg_service.rs::edit_template` | 同样持引用写闸但仅按主键 `update_conn`，无快照 CAS 与行数判据；模板正文/渠道/启停并发修改时后写覆盖先写，删除后迟到编辑仍可写入或写虚假 UPDATE 审计。 | 确认真实缺陷（P1 通知内容并发覆盖/已删行写入/审计失真） |
| 审计与守卫基线 | 两服务所有写方法均要求审计在事务内（`every_*_write_audits_inside_its_transaction`）；`sys_msg_service` 的 b336 形状锁仍锚定 `update_conn(txn, am)`；`sso_service` 已登记 `edit_client` / `toggle_client` / `delete_clients` / `rotate_client_secret` / `clear_previous_client_secret` 审计同事务。 | 已核对；本批保留审计同事务锚点并同步更新 b336 形状锁与新增守卫 |
| 剩余同族候选 | `base().update_conn(` 生产代码 14 处：`sys_tenant_service` 5、`sys_user_service` 4、`sso_service` 2、`sys_msg_service` 2、`gen_table_service` 1；`sys_dict_service`(2)、`sys_notice_service`(1)、`sys_menu_service`(1) 为测试断言字符串。 | 本批清零 `sso_service` 2 处与 `sys_msg_service` 2 处，剩余 10 处登记为后续批次扫描输入 |

## 2. 方案比较

| 方案 | 做法 | 结论 |
| --- | --- | --- |
| A. 只在旧实现上补 `rows_affected` | 保留 `Model.into()` 与按主键更新，仅检查影响行数是否 0 | 不采用：无法区分并发冲突与已删，陈旧快照仍可覆盖胜者字段，审计 after 仍失真 |
| B. SSO 注入 `SharedStore` 后加全局或按客户端写闸 | 仿照消息引用闸串行化全部 SSO 管理写 | 不采用：`SsoService` 无共享态字段，注入会扩大构造与调用面；租约到期或外部写仍须数据库 CAS 兜底，消息侧已有写闸也仍需补快照判据 |
| C. 显式列 `ActiveModel` + `update_time` 快照 CAS（含 NULL）+ 存活过滤 + 行数判据 + 事务内重读审计（采用） | 两服务更新写统一改 `Entity::update_many().set(am)`，只写显式 Set 列；落败在事务内回读区分 404 已删与 409/400 并发冲突；成功回读权威行写审计；SSO 密钥写同步推进 `update_time` 并补存活过滤；消息侧补中英文冲突文案并更新 b336 守卫 | **采用**：零新外部依赖、兼容存量 `update_time IS NULL`、保留成功响应字段与既有写闸/审计口径，收敛并发覆盖与已删行污染 |

## 3. 落地（`stepby-axum` 4 文件 + 根仓台账/CHANGELOG）

### F1 SSO 客户端编辑/启停快照 CAS 与密钥写一致性（`service/sso_service.rs`、`locales/*.yml`）

- `edit_client` 改显式 `ClientActiveModel`（仅写名称、logo、redirect、scopes、grant_types、算法、可选 RSA 密钥/kid、subject、sector、consent、enabled、remark、`update_by`、`update_time`），不再 `m.into()` 搬运整行；事务内调用新增 `update_client_if_snapshot_unchanged`（`sso_client_id` + `del_flag!='2'` + `update_time` 快照等值/NULL 判定），`rows_affected != 1` 时事务内回读：存活返回 409 `error.sso.client_conflict`，已删返回 404 `error.sso.client_not_found`；成功回读权威行写 UPDATE 审计，再按落库后的 `saved.enabled` 决定是否级联吊销令牌。
- `toggle_client` 改为显式写 `enabled`、`update_by`、`update_time` 并复用同一快照 CAS；冲突/已删口径与编辑一致；提交后按落库后的 `saved.enabled`/`saved.client_id` 执行按客户端粒度的令牌吊销，不再按陈旧入参误判。
- `rotate_client_secret` / `clear_previous_client_secret` 显式推进 `update_time`（审计 after 同步该时间），`update_client_if_secret_unchanged` 补 `del_flag!='2'` 存活过滤，避免并发软删后仍改密钥列。
- `locales/zh-CN.yml` / `en-US.yml` 复用既有 `error.sso.client_conflict` 文案，无新增键。

### F2 消息渠道/模板编辑快照 CAS 与冲突文案（`service/sys_msg_service.rs`、`locales/*.yml`）

- 新增 `update_channel_if_snapshot_unchanged` 与 `update_template_if_snapshot_unchanged`：`update_many().set(am)` 仅写显式 Set 列，过滤主键 + `del_flag='0'` + `update_time` 快照（含 NULL）；返回 `rows_affected`。
- `edit_channel` 删除重复的 `get_channel_by_id` 预读，改为一次读取 Model 同时完成租户校验、部分更新快照与改名前 `old_code`；事务内 CAS 落空回读区分 404 `error.msg.channel_not_found` 与 400 `error.msg.channel_conflict`；成功回读权威行写 UPDATE 审计后再在同事务级联模板改码；事务错误统一映射 `ServiceError`（业务错误保留、连接错误 500 `tx_failed`）。
- `edit_template` 改显式 `SysMsgTemplateActiveModel` 写全部可编辑列（模板名/编码/渠道/主题/正文/云模板码/status/remark/update_by/update_time），事务内 CAS 落空回读区分 404 `error.msg.template_not_found` 与 400 `error.msg.template_conflict`；成功回读权威行写 UPDATE 审计。
- `locales/zh-CN.yml` / `en-US.yml` 新增 `error.msg.channel_conflict` 与 `error.msg.template_conflict` 中英文案。

### F3 测试与守卫

- SSO 新增真迁移库回归 `b577_client_edit_and_toggle_use_snapshot_cas`：带 CAS 编辑成功 → 启停推进 `update_time`/`update_by` → 陈旧快照写落败且不覆盖名称与启停结果 → 软删后 CAS 返回 0。
- SSO 新增形状锁 `b577_client_edit_toggle_and_secret_writes_are_guarded`：编辑/启停必须走快照 CAS、区分 409/404、不得回退 `update_conn(txn, am)`；helper 含 `DelFlag.ne("2")`、`UpdateTime.eq(t)`、`UpdateTime.is_null()`；密钥轮换/清空必须推进 `update_time`。
- 消息新增真迁移库回归 `b577_msg_edits_use_snapshot_cas`：渠道与模板各自匹配快照首次更新命中 1 行、陈旧快照命中 0 行且不覆盖胜者字段。
- 消息新增形状锁 `b577_msg_edit_writes_are_snapshot_cas_and_conflict_guarded`：编辑入口走 CAS、区分并发冲突与已删、不得回退 `update_conn(txn, am)`；helper 含存活过滤/等值/NULL 快照；中英文冲突文案齐备；同步更新 b336 形状锁事务错误类型与 CAS 更新锚点，保留 `txn < update < cascade` 顺序断言。

## 4. 验证

| 命令 | 结果 |
| --- | --- |
| 后端 `cargo test --lib 'service::sso_service::'` | 41 passed、0 failed（含新增真库与形状锁） |
| 后端 `cargo test --lib 'service::sys_msg_service::'` | 30 passed、0 failed（含新增真库与形状锁、b336 守卫） |
| 后端 `cargo test --lib 'common::i18n::'` | 26 passed、0 failed（新增/复用错误文案影响面） |
| 后端 `cargo test --lib 'handler::status_enum_guard::'` | 5 passed、0 failed |
| 后端 `cargo test --lib 'service::sys_alert_service::tests::alert_rule_cas_claim_guard_and_notify_reference_lifecycle_work_on_migrated_db'` | 1 passed、0 failed（真实调用 `edit_template` 的告警引用链回归） |
| 后端 `cargo fmt -- --check` | FMT_EXIT=0 |
| 后端 `cargo clippy --all-targets -- -D warnings` | CLIPPY_EXIT=0，零 warning（首轮修复 `field_reassign_with_default` 后复跑通过） |
| 后端完整集成套件 | 按每十轮全量约定本轮未跑；依赖本机 Redis 6379 的 HTTP/集群集成用例沿用环境边界未执行，本批以真迁移 SQLite + `LocalStore` 服务回归覆盖变更链路 |
| 前端 | 本批未改前端文件，无需前端测试 |

## 5. 同类横向检索

| 维度 | 检索键 | 命中与判定 |
| --- | --- | --- |
| 本批两服务无条件更新 | `sso_service.rs` / `sys_msg_service.rs` 中 `update_conn(txn, am)` | 生产代码清零；剩余 2 处命中均为新增形状锁中的反向断言字符串 |
| SSO 客户端写入口 | `edit_client` / `toggle_client` / `delete_clients` / `rotate_client_secret` / `clear_previous_client_secret` | 编辑/启停走 `update_time` 快照 CAS；删除沿用逐行 `update_time` 认领；密钥轮换/清空走 `client_secret_hash` CAS 并同步推进时间；五入口均事务内审计且过滤存活行 |
| 消息配置写入口 | `add_channel` / `edit_channel` / `delete_channel` / `add_template` / `edit_template` / `delete_template` | 六入口全部先抢 `acquire_msg_channel_refs` 全局引用写闸；编辑补快照 CAS + 冲突文案，删除保留逐行总数校验，模板改码级联仍在渠道更新同事务内 |
| 告警/模板联动 | `sys_alert_service.rs` 调用 `edit_template` | 既有告警引用锁定渠道与真实调用 `edit_template` 的迁移库回归通过，未破坏锁序与模板联动 |
| 审计接线 | 两服务 `audit_update(` 与形状锁登记表 | 所有写入口保持同事务 UPDATE 审计，after 改为事务内回读的权威行；未新增直接审计消费者文件 |
| 同族剩余候选（后续批次登记） | `base().update_conn(` 生产代码（测试断言字符串与已迁移 helper 不计） | 14 → 10 处：`sys_tenant_service` 5、`sys_user_service` 4、`gen_table_service` 1；本批不改动未治理候选，登记为后续扫描输入 |
| 处理器与前端 | `sso_handler.rs`、`sys_msg_handler.rs`、`stepby-vue` | 成功响应字段不变；SSO 冲突沿用 409、消息冲突按 400 透传；`toggle_client` 新增记录 `update_by` 仅补全审计归属；前端未改，沿用统一错误 `message` 链路 |

## 6. 已知边界

- 本机未安装/未启动 Redis 6379，依赖 `TestContext` 的 HTTP/集群集成套件（含 SSO、消息与 `test_b338_*`）沿用已知环境边界未执行；本批以真迁移 SQLite + `LocalStore` 回归同一服务链路，未使用 mock 或占位实现。
- SSO 客户端编辑/启停采用数据库单行 `update_time` 快照 CAS，不加共享态写闸；并发冲突返回 409 由调用方刷新重试，若外部脚本绕过服务直接改写行，同样由快照 CAS + 存活过滤 + 行数判据兜底。
- 消息渠道/模板编辑在既有全局引用写闸内再叠加 CAS 防御，用于覆盖租约到期、跨实例时钟窗口或外部直写；写闸持锁期间正常串行路径不会产生 CAS 冲突。
- 存量行 `update_time IS NULL` 通过 `is_null()` 分支兼容；首次成功写入后推进为具体时间，后续按等值快照比较。
- 成功响应结构未变；`toggle_client` 仍返回 `()`，仅新增落库 `update_by` 与按落库状态决定级联吊销。
- 本批未改前端文件，前端 HEAD 维持 `b2a66e38f14c5fca76fb430621c4aa02333b5c71`，不触发 lint-staged 备份。

## 7. 提交、悬挂提交与 graphify

- 起点基线三仓 clean：根 `1628438e37557dbdb48a36854ccbc7615d361391`、后端 `11dad6dbe7645c365c167d123dea8114e5da5a5d`、前端 `b2a66e38f14c5fca76fb430621c4aa02333b5c71`。
- 后端提交 `b7eadc1e5c499de1ca37e97002e605398619edca` `fix(backend,b577): guard SSO client and message config writes with CAS`（4 文件 +637/−79）。
- 根仓首提交 `255a78ff38d56907ac80eff184945a4ae37e34e0` `docs(quality,b577): record SSO and message config write governance batch`；根仓 `ls-tree HEAD stepby-axum stepby-vue` 指向 `b7eadc1e5c499de1ca37e97002e605398619edca` / `b2a66e38f14c5fca76fb430621c4aa02333b5c71`，与两子仓 HEAD 一致。
- 收尾复跑在追加本段与收尾记录形成的未提交 .md 差异上执行，使 `docdelta` 有真实判据对象。

### 收尾记录

- 根仓首提交 `255a78ff38d56907ac80eff184945a4ae37e34e0` `docs(quality,b577): record SSO and message config write governance batch` 已落库；收尾复跑在追加本段形成的未提交 .md 差异上执行，使 `docdelta` 有真实判据对象。
- 文档门禁 `python scripts\run-gates.py --only doc --log _b577_docgate.log`：PASS 7 / FAIL 0 / UNRUN 0（`docgate` 268.6s、`dupdoc` 1.4s、`docdeltasynth` 8.3s、`docdelta` 0.6s、`metricsdoc` 0.9s、`docnumsynth` 1.7s、`docnum` 0.2s，共 282s，7 项全 EXIT=0；`docdelta` 采集到 1 份未提交 .md 差异（新增 2 行 / 删除 1 行）并判定 R1 0 处 / R2 0 处）。
- 11 项手工守卫全部 EXIT=0：`md_table_guard.py`、`doc_heading_guard.py`、`doc_entry_glue_scan.py --gate`、`doc_dup_guard.py --gate`、`md_surface.py --consistency`、`doc_delta_guard.py`、`doc_baseline_check.py --gate`、`n_claim_check.py`、`doc_num_guard.py`、`n_ref_check.py --gate`、`eol_discipline.py`（收尾记录写入后复跑仍全部 EXIT=0）。
- graphify 已执行 `graphify update . *> _b577_graphify.log`（EXIT=0）：增量重提取 17/2778 个扫描文件，重建 46422 nodes / 96332 edges / 1730 communities（b576 为 46394 / 96305 / 1719）；保留 386 saved labels、社区集合变化后按 hub 重命名 287 个 community；warning 为 55 个不支持扩展跳过、2 个 `.sql` 缺 `tree_sitter_sql`；`graphify-out` 已被 ignore。
- 悬挂审计初判与终检均 EXIT=0：不可达 43 枚（根仓 11、后端 6、前端 26），archived 375 枚，无新增不可达提交；前端无代码改动，未产生新的 lint-staged 备份。
- 终态核验：三仓 `git status --short` 均空；根仓 `git ls-tree HEAD stepby-axum stepby-vue` 分别指向 `b7eadc1e5c499de1ca37e97002e605398619edca` / `b2a66e38f14c5fca76fb430621c4aa02333b5c71`，与子仓 HEAD 一致。

## 8. 文件清单

- 修改：`stepby-axum/locales/zh-CN.yml`
- 修改：`stepby-axum/locales/en-US.yml`
- 修改：`stepby-axum/src/service/sso_service.rs`
- 修改：`stepby-axum/src/service/sys_msg_service.rs`
- 新增：`docs/optimization/quality-batch-577-2026-12-17.md`
- 修改：`CHANGELOG.md`