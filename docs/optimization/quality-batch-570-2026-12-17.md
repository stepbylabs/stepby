# 质量批次 b570 — 告警规则与限流配置管理写并发、告警通知引用完整性与评估快照守卫

- 日期：2026-12-17
- 起点：根 `c089c715408a2f6df5e280b5b4fd45f6b1b8372d` / 后端 `7ae53189c802b8c59181e15ff85458ada5c6a3ce` / 前端 `b2a66e38f14c5fca76fb430621c4aa02333b5c71`（三仓 clean，b569 终态）
- 性质：P1 安全配置并发覆盖/审计一致性（告警规则、限流配置）+ P1 告警通知引用完整性（渠道/模板删除与模板换渠道）+ P1 评估旧快照误触发 + P2 错误语义

## 1. 扫描取证

| 扫描面 | 结果 | 判定 |
| --- | --- | --- |
| `service/sys_alert_service.rs::edit` | 事务外 `get_by_id` 后事务内重读 `before`，主体无条件 `update_conn(&txn, am)` 按主键覆盖；并发编辑/启停可静默互相覆盖，审计 before 与真实落库版本漂移；并发删除在重读后发生可更新 0 行仍提交 UPDATE 审计。 | 确认真实缺陷（P1 并发覆盖/虚假审计） |
| `sys_alert_service.rs::change_enabled` | 同上：无条件 `update_conn`，无 `updated_at` 快照 CAS/影响行数；并发启停与编辑互相覆盖，删后启停仍可写 0 行命中审计。 | 确认真实缺陷（P1 安全开关审计一致性） |
| `sys_alert_service.rs::remove` | 事务外 `find_by_ids` 生成 `existing`，事务内先逐行写 `audit_delete` 再 `delete_by_ids_conn` 且忽略 `rows_affected`；并发双删/外部删除可对 0 行命中提交并重复写 DELETE 审计。 | 确认真实缺陷（P1 审计幂等） |
| `repository/sys_alert_rule.rs::claim_fire` + `evaluate_rule_detailed` | 评估按 `find_enabled` 快照判定后，`claim_fire` 只按 id + 静默条件抢占并顺带写 `updated_at`；评估途中规则被停用/修改/删除时仍可按旧阈值/旧启用态抢占并发送通知；`claim_fire` 写 `updated_at` 还会污染管理面版本时间。 | 确认真实缺陷（P1 旧快照误触发） |
| `service/sys_alert_service.rs::add` / `edit` + `service/sys_msg_service.rs::delete_channel` / `delete_template` / `edit_template` | 告警规则以 `notify_channel_id` / `notify_template_id` 引用消息渠道/模板并依赖 `validate_notify_targets` 在写前解析配对；消息侧删除渠道/模板与模板换渠道仅检查模板/渠道自身，不检查告警规则，且告警写与消息删除未共享互斥：可删除被告警引用的渠道/模板，或把引用模板切到其它渠道导致配置期校验通过后触发期持续失败。 | 确认真实缺陷（P1 通知链路悬空/失配） |
| `service/sys_rate_limit_service.rs::add` / `edit` | `route_pattern` 全局唯一，预检与 INSERT/UPDATE 在无互斥下分离；并发同码新增/改名撞唯一索引走 `?` 映射成通用重复错误，而非 `error.rate_limit.pattern_exists`；`edit` 事务内 `update_conn` 无条件按主键更新，无 `update_time` 快照 CAS/影响行数，并发编辑/删除覆盖或写 0 行命中审计。 | 确认真实缺陷（P1 防护强度配置并发覆盖 + P2 文案） |
| `sys_rate_limit_service.rs::remove` | 事务外读 `models`，事务内忽略 `delete_by_ids_conn` 的 `rows_affected` 并逐行写 DELETE 审计；并发双删可重复记账并对 0 行命中返回成功。 | 确认真实缺陷（P1 审计幂等） |
| 写闸与消息引用既有基线 | `write_guard.rs` 已有消息渠道引用闸（b563）、报表配置引用闸（b568）、OAuth 提供商引用闸（b569）；告警规则与限流配置无独立写闸；告警规则写路径也未持消息引用闸，无法与消息侧删除/换渠道互斥。 | 需新增两把独立写闸并固定锁序 `alert_rule -> msg_channel` |

## 2. 方案比较

| 方案 | 做法 | 结论 |
| --- | --- | --- |
| A. 仅给管理写加进程内锁 | 单进程串行编辑/删除 | 不采用：多实例部署无法互斥，且不解决消息侧跨服务引用竞争 |
| B. 仅加数据库唯一索引与 CAS，不加写闸 | 靠唯一冲突与 `updated_at`/`update_time` 兜底 | 不采用（保留为兜底）：能阻止静默覆盖与重复审计，但无法阻止“删除渠道查无告警引用 → 告警保存引用”以及模板换渠道与告警校验交错；并发重复删除仍可能都进入事务后再靠行数失败，浪费且错误语义不稳 |
| C. 给消息渠道/模板加数据库外键到告警规则 | 强约束 | 不采用：`notify_channel_id` / `notify_template_id` 可为空且跨表软删/历史数据清理成本高，无法覆盖“模板换渠道后配对失配”语义，也改表结构 |
| D. 告警规则单独写闸 + 管理写 CAS/影响行数；告警 `add`/`edit` 额外持消息引用闸；消息删除/换渠道侧查询告警引用阻断；限流配置独立写闸 + CAS/影响行数 + 唯一冲突具体文案；评估 `claim_fire` 增加启用态与 `updated_at` 快照条件且不再写 `updated_at` | 采用方案 | **采用**：与 b563/b568/b569 同范式；锁序固定 `alert_rule -> msg_channel`，消息侧只持 `msg_channel` 并只读查询告警规则（无反向抢锁）；不改表结构与成功响应字段，前端继续按后端 `message` 展示 |

## 3. 落地（`stepby-axum` 8 文件）

### F1 新增两把独立写闸（`src/common/write_guard.rs`）

- 新增 `alert_rule_refs_key()` → `lock:alert:rule:refs`、`ALERT_RULE_REFS_TTL_SECS = 60`、`acquire_alert_rule_refs(store)`，复用唯一 `acquire_named_lock` 三档语义（占用 3×200ms 退避后 429 + Retry-After；存储不可用 503 fail-closed；`HeldLock` 按 fencing token CAS 释放）。
- 新增 `rate_limit_config_key()` → `lock:rate_limit:config`、`RATE_LIMIT_CONFIG_TTL_SECS = 60`、`acquire_rate_limit_config(store)`，同口径委托 `acquire_named_lock`。
- 两键与报表引用、OAuth 提供商引用、消息渠道引用、消息重试等既有键空间互不重叠；新增键隔离测试 `alert_rule_and_rate_limit_keys_are_distinct_and_readable` 并纳入单实现判据清单。

### F2 告警规则管理写 CAS/影响行数与写闸（`sys_alert_service.rs`、`repository/sys_alert_rule.rs`）

- `add` / `edit`：基础校验后按固定锁序先抢 `acquire_alert_rule_refs` 再抢 `acquire_msg_channel_refs`，随后执行 `validate_notify_targets` 并写库，保证配置期解析与落库期间渠道/模板不被删改；保留原有“校验早于 ActiveModel 构造”形状。
- `edit`：去掉事务外 `existed` 读；事务内读取 `before` 取得 `snapshot_updated_at`，`AlertRuleActiveModel` 仅写配置列与 `updated_at`（继续不碰 `last_fired_at` / `created_at` 引擎/创建归属列），主体更新改为 `SysAlertRule::update_many().set(am)` + `Id` + `UpdatedAt` 快照条件（`Some(t)` 用 `eq(t)`、存量 `None` 用 `is_null()`）；`rows_affected != 1` 回读存活区分 400 `error.alert.conflict` / 404 `error.alert.rule_not_found` 并回滚整事务；成功后事务内回读 `saved` 写 UPDATE 审计。
- `change_enabled`：抢告警规则写闸后，事务内读取 `before` 并以同款 `updated_at` 快照 CAS 更新 `enabled` + `updated_at`；落空回读区分 400 冲突 / 404 已删；成功回读 `saved` 写 UPDATE 审计；保留 `let next_enabled = dto.enabled.clone();` 目标态日志修复。
- `remove`：空列表 early return 后抢告警规则写闸；事务闭包 `delete_by_ids_conn` 先删并校验 `deleted.rows_affected == expected`，不足即 404 整批回滚（不写审计），命中后逐行 `audit_delete`；事务连接错误统一映射 `error.common.tx_failed`。
- `repository::claim_fire`：签名新增 `expected_updated_at: Option<NaiveDateTime>`；条件增加 `Enabled.eq("1")` 与 `UpdatedAt` 快照过滤（`Some(eq)` / `None(is_null)`）；只更新 `col_expr(LastFiredAt, fired_at)`，不再触碰 `UpdatedAt`，使 `updated_at` 只作为管理面配置版本。
- `evaluate_rule_detailed`：调用 `claim_fire(rule.id, rule.updated_at, ...)`；`claimed == 0` 时回读当前行区分“快照已失效（编辑/停用/删除）”与真正静默期，前者返回新增文案 `alert.evaluate.stale`，不再误报静默或按旧阈值发送。

### F3 告警通知引用完整性（`sys_alert_service.rs` / `sys_msg_service.rs` / `repository/sys_alert_rule.rs`）

- `SysAlertRuleRepository` 新增 `find_by_notify_channel_ids` / `find_by_notify_template_ids`（按 id 升序取首条用于点名阻断）。
- `SysMsgService` 新增 `alert_rule_repo` 字段并在 `new` 中初始化（无循环依赖：仅复用 Repository 层查询）。
- `delete_channel`：在租户校验后、模板引用校验前查询告警引用；命中即 400 `error.msg.channel_in_use_by_alert`（点名渠道名与告警规则名），不写 DELETE 审计。
- `delete_template`：在租户校验后查询告警引用；命中即 400 `error.msg.template_in_use_by_alert`（点名模板名与规则名）。
- `edit_template`：切换 `channel_code` 前查询告警引用；命中即 400 `error.msg.template_channel_locked_by_alert`，不允许把被引用模板切到其它渠道破坏配对；不改渠道的正文/主题编辑仍允许。
- 互斥闭环：消息侧方法均已在 b563 持有 `msg_channel` 写闸；告警 `add` / `edit` 持 `alert_rule -> msg_channel`；告警 `remove` 只持 `alert_rule` 且删除引用后即释放，消息侧查询不抢告警闸，无环。

### F4 限流配置管理写并发与唯一冲突（`sys_rate_limit_service.rs` / `repository/sys_rate_limit.rs`）

- `add`：校验后抢 `rate_limit_config` 写闸再执行 `find_by_route_pattern` 预检；事务内 `insert_conn` 识别唯一索引冲突（`common::db_error::is_unique_violation`）映射 400 `error.rate_limit.pattern_exists`，其余错误保持原映射；提交后保留缓存失效。
- `edit`：抢配置写闸后读取 `existing` 与唯一性预检；保存 `snapshot_update_time` 与 `before`，主体更新改为 `SysRateLimit::update_many().set(am)` + `Id` + `UpdateTime` 快照（`Some(eq)` / `None(is_null)`）；唯一冲突映射 400 具体文案；`rows_affected != 1` 回读存活区分 400 `error.rate_limit.conflict` / 404 `error.rate_limit.not_found` 并回滚；成功后事务内回读最新行写 UPDATE 审计；提交后清缓存。
- `remove`：空列表 early return 后抢配置写闸；事务内先 `delete_by_ids_conn` 并校验 `deleted.rows_affected == expected`，不足即 404 整批回滚不写审计，命中后逐行 `audit_delete`；提交后失效全部限流缓存。
- `SysRateLimitRepository` 新增 `find_by_id_conn` 供事务内 CAS 回读/审计回读。

### F5 文案与测试

- `locales/zh-CN.yml` / `locales/en-US.yml` 新增：`error.alert.conflict`、`alert.evaluate.stale`、`error.rate_limit.conflict`、`error.msg.channel_in_use_by_alert`、`error.msg.template_in_use_by_alert`、`error.msg.template_channel_locked_by_alert`（中英文齐备）。
- 形状锁 `alert_rule_writes_use_guards_cas_and_notify_reference_locks`：断言 add/edit 固定锁序 `alert_rule -> msg_channel` 且早于目标校验；edit/change_enabled CAS 字段、影响行数与冲突文案、无 `update_conn` 回退；remove 先删后审计与行数校验；评估传 `rule.updated_at` 并返回 stale 文案；`claim_fire` 含启用态/版本过滤且不写 `UpdatedAt`；消息侧删除/换渠道阻断键与中英文案齐备。
- 形状锁 `rate_limit_writes_share_config_guard_and_cas_contract`：断言 add/edit/remove 抢闸早于预检/读库；edit 的 `UpdateTime` 快照、影响行数、唯一冲突具体文案与无 `update_conn` 回退；remove 行数校验；写闸键与中英文案存在。
- 真迁移库回归 `alert_rule_cas_claim_guard_and_notify_reference_lifecycle_work_on_migrated_db`：建站点渠道与模板、无通知/带通知规则；被告警引用的渠道/模板删除返回 400 且点名；模板换渠道 400、仅编辑正文成功；拨旧 `updated_at` 后 edit 成功推进快照；旧版本 `claim_fire` 返回 0 不写 `last_fired_at`；当前版本返回 1 只推进 `last_fired_at` 而不改 `updated_at`；停用后 `claim_fire` 返回 0 且旧触发时间不变；删除后 DELETE 审计 1 条、重复删除 404 审计仍 1、删后编辑 404；删除带通知规则后模板与渠道可按序删除。
- 真迁移库回归 `rate_limit_admin_cas_unique_delete_and_cache_invalidation_work_on_migrated_db`：重复编码新增 400 具体文案；改名撞码 400 且原行编码/`update_time` 不变；拨旧 `update_time` 并预置旧路由缓存后 edit 成功推进快照并清空旧缓存；删除后物理不存在、DELETE 审计 1 条、重复删除 404 审计仍 1、删后编辑 404。

## 4. 验证

| 命令 | 结果 |
| --- | --- |
| 后端 `cargo test --lib service::sys_alert_service::tests::` | 15 passed、0 failed（9.40s；原 13 + 新增 2） |
| 后端 `cargo test --lib service::sys_rate_limit_service::tests::` | 4 passed、0 failed（3.92s；原 2 + 新增 2） |
| 后端 `cargo test --lib service::sys_msg_service::tests::` | 28 passed、0 failed（8.00s；影响面回归） |
| 后端 `cargo test --lib common::write_guard::` | 15 passed、0 failed（10.64s；原 14 + 新增 1） |
| 后端 `cargo test --lib handler::status_enum_guard::` | 5 passed、0 failed（1.44s） |
| 后端 `cargo fmt -- --check` | FMT_EXIT=0 |
| 后端 `cargo clippy --all-targets -- -D warnings` | CLIPPY_EXIT=0，编译 1m10s，零 warning |
| 后端完整集成套件 | 按每十轮全量约定本轮未跑；本机 Redis 6379 未启动，沿用前几批边界 |
| 前端 | 本批未改前端文件，无需前端测试 |

## 5. 同类横向检索

| 维度 | 检索键 | 命中与判定 |
| --- | --- | --- |
| 告警规则生产写入口 | `SysAlertRuleActiveModel` / `SysAlertRule::update_many` / `delete_by_ids_conn` 全仓 | 生产写全部位于 `sys_alert_service.rs` 与 `repository/sys_alert_rule.rs`（add/edit/change_enabled/remove/claim_fire）；管理写已入闸+CAS/行数，评估写已加启用态/版本快照且仅写 `last_fired_at`；`find_enabled` 只读 |
| 限流配置生产写入口 | `SysRateLimitActiveModel` / `SysRateLimit::update_many` / `delete_by_ids_conn` 全仓 | 生产写全部位于 `sys_rate_limit_service.rs` 与 `repository/sys_rate_limit.rs`（add/edit/remove）；全部已入配置写闸并补 CAS/影响行数；`resolve_tier_for_route` 只读缓存/DB |
| 消息渠道/模板引用方 | `find_by_notify_channel_ids` / `find_by_notify_template_ids`、`notify_channel_id` / `notify_template_id` 全仓 | 告警规则是唯一带这两个通知引用列的表；消息侧 `delete_channel` / `delete_template` / `edit_template` 已接入查询；告警 `add`/`edit` 侧持同一 `msg_channel` 写闸，锁序固定无环 |
| 写闸键空间 | `write_guard.rs` 全部 `*_key` | 新键 `lock:alert:rule:refs` 与 `lock:rate_limit:config` 互不重叠，且不复用 report/oauth/msg/rbac 等键；`acquire_alert_rule_refs` / `acquire_rate_limit_config` 纳入单实现判据，均委托 `acquire_named_lock` |
| 审计事务边界 | `sys_alert_service.rs` / `sys_rate_limit_service.rs` 写方法 `audit_*` | 两个服务三个写入口均在 `transaction::<` 闭包内写审计；告警 remove 与限流 remove 改为删除成功后才写审计，事务失败全部回滚 |
| 前端 | `stepby-vue/src/views/monitor/alert/index.vue`、`stepby-vue/src/views/system/rateLimit/index.vue` | 成功响应字段与父级业务语义不变；前端已有行级动作守卫与 `message` 展示，新增 400/409 文案由后端返回，无需前端改动 |

## 6. 已知边界

- 完整集成套件按每十轮全量约定及本机 Redis 未启动边界未跑；本批跑了告警、限流、消息服务、写闸、状态枚举守卫单测与全目标 clippy。
- 写闸为共享态租约锁，TTL 60s 仅兜持锁方崩溃止损；若持锁进程卡顿超 60s，后继者可进入，管理写仍由 `updated_at`/`update_time` 快照 CAS、删除 `rows_affected` 与唯一索引兜底部分重复写；极端租约失效下消息/告警引用一致性成本同 b563/b569。
- `claim_fire` 对已停用/被修改/被删除的规则不再抢占，评估途中的旧快照会返回 stale 文案并放弃本次触发；下一轮定时评估将按最新启用规则重新计算。此语义改变仅影响评估途中管理员改配置的竞态窗口，不改变正常静默期判定。
- 消息渠道被停用（不是删除）时其引用仍保留，告警触发会按既有 `resolve_notify_route` 记录待重试/不可用结局，管理员可修好配置后重试；本批仅阻断不可逆的删除与模板跨渠道迁移。
- 历史数据中已存在的悬空告警通知引用（若存）不在本批自动清理；告警校验与触发解析仍按既有 fail-closed 返回明确失败并留痕。
- 本批未改前端文件，前端 HEAD 维持 `b2a66e38f14c5fca76fb430621c4aa02333b5c71`，不触发 lint-staged 备份。

## 7. 提交、悬挂提交与 graphify

- 起点基线三仓 clean：根 `c089c715408a2f6df5e280b5b4fd45f6b1b8372d`、后端 `7ae53189c802b8c59181e15ff85458ada5c6a3ce`、前端 `b2a66e38f14c5fca76fb430621c4aa02333b5c71`。
- 后端提交 `5597cfb136a1e4b573729832ddb57ff0969b4c08` `fix(backend,b570): serialize alert and rate-limit admin writes and guard alert notify refs`（8 文件 +1255/−105）。
- 前端无代码改动，未产生新的 lint-staged 备份；`dangling_audit.py` 初判 EXIT=0：不可达维持 43 枚，archived 维持 375 枚，无新增不可达提交。
- graphify 已执行 `graphify update . *> _b570_graphify.log`（EXIT=0）：增量重提取 19/2770 个扫描文件，重建 46162 nodes / 96085 edges / 1731 communities（b569 为 46132 / 96010 / 1689）；保留 388 saved labels、1731 communities 按 hub 重命名 236 个；warning 为 55 个不支持扩展跳过、2 个 `.sql` 缺 `tree_sitter_sql`；`graphify-out` 已被 ignore。

### 收尾记录

- 根仓首提交 `0eca2e5a10a0931e9ac159e01bc972cccd9eef6f` 已落库；收尾复跑在追加本段形成的未提交 .md 差异上执行，使 `docdelta` 有真实判据对象。
- 文档门禁 `python scripts\run-gates.py --only doc --log _b570_docgate2.log`：PASS 7 / FAIL 0 / UNRUN 0（`docgate` 155.6s、`dupdoc` 1.2s、`docdeltasynth` 7.1s、`docdelta` 0.5s、`metricsdoc` 0.7s、`docnumsynth` 1.3s、`docnum` 0.2s，共 166.6s，7 项全 EXIT=0）。
- 11 项手工守卫全部 EXIT=0：`md_table_guard.py`、`doc_heading_guard.py`、`doc_entry_glue_scan.py --gate`、`doc_dup_guard.py --gate`、`md_surface.py --consistency`、`doc_delta_guard.py`、`doc_baseline_check.py --gate`、`n_claim_check.py`、`doc_num_guard.py`、`n_ref_check.py --gate`、`eol_discipline.py`。
- 终态核验：三仓 `git status --short` 均空；根仓 `ls-tree HEAD` 的 `stepby-axum` / `stepby-vue` 分别指向 `5597cfb136a1e4b573729832ddb57ff0969b4c08` / `b2a66e38f14c5fca76fb430621c4aa02333b5c71`，与子仓 HEAD 一致；`python scripts\dangling_audit.py` 维持 EXIT=0（不可达 43 枚、archived 375 枚、无新增不可达提交）。

## 8. 文件清单

- 修改：`stepby-axum/src/common/write_guard.rs`
- 修改：`stepby-axum/src/repository/sys_alert_rule.rs`
- 修改：`stepby-axum/src/repository/sys_rate_limit.rs`
- 修改：`stepby-axum/src/service/sys_alert_service.rs`
- 修改：`stepby-axum/src/service/sys_msg_service.rs`
- 修改：`stepby-axum/src/service/sys_rate_limit_service.rs`
- 修改：`stepby-axum/locales/zh-CN.yml`
- 修改：`stepby-axum/locales/en-US.yml`
- 新增：`docs/optimization/quality-batch-570-2026-12-17.md`
- 修改：`CHANGELOG.md`