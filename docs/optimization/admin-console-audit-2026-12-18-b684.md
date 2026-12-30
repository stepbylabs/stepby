# b684：MQ 管理面 / 死信重放 / 租户能力位 / 健康探针 / 积压告警（R1 M5）

- 时间：2026-12-30
- 范围：`stepby-axum`（MQ 能力位与管理面、菜单/权限/限流/审计/探针/告警 + 集成测试）、`stepby-vue`（MQ 监控页 + 告警指标选项 + 双语）、根仓文档（报告/主台账/路线图/CHANGELOG/deploy README/AGENTS/testing-guide/link-audit 基线）
- 前置：b681 路线图、b682 M1–M3（outbox + Redis Stream）、b683 R2；三仓基线 root `57d108b` / axum `02181cf` / vue `01693161`
- 结论：**R1 M5 已闭环**。本批补齐 b682 outbox 的运维闭环：租户出站能力位 `mq.outbound`、平台专属 MQ 管理面（概览/只读列表/死信人工重放）、菜单与权限种子、独立敏感限流、审计台账、`/health` `mq` 被动探针、3 个站内告警指标（`mq_pending`/`mq_dead`/`mq_oldest_pending_age_seconds`）、前端「MQ 监控」页与部署 runbook。MQ 路线图代码侧只剩 M4 外部 broker 驱动。

## 1. 方案核查与比选

| 议题 | 候选方案 | 取舍与落地 |
| --- | --- | --- |
| 租户出站门控 | A. 只看 `[mq].provider`；B. 新增独立 `mq.enabled` 裸 bool；C. 平台 `[features] mq.outbound` 天花板 ∩ 租户套餐 `features`（`narrowed_by` 语义） | **选 C**：符合项目「三层开关收敛 + 模式而非裸 bool」；`provider` 决定这个部署能否跑 MQ，能力位决定租户事件是否入队。平台事件 `tenant_id=0` 只受 `provider` 约束（平台自身运维事件不因租户能力位关闭而丢失）；租户事件先判平台层 on，再读租户 `package_id` 与套餐 `features`，以 `platform_features.narrowed_by(package_features).is_on("mq.outbound")` 判定。故意不过滤租户 `del_flag`（`tenant.deleted` 事件在事务内先软删租户再入队）；租户行不存在 fail-closed 丢弃、不回落平台层。套餐显式 off 可收窄平台 on，缺省跟随平台（复用既有 `FeatureSet::narrowed_by` 单源语义）。 |
| 死信重放语义 | A. 物理删除 dead 行让业务重发；B. 批量把任意状态重置 pending；C. 仅 dead 行在写闸内单事务逐行 CAS 重置 pending（`attempts=0`/清 lease/清 `last_error`/清 `published_at`，保留 `event_id`） | **选 C**：A 会丢事件且下游无幂等键；B 会把仍在途/已投递行重复投递。C 保留 `event_id` 让下游按既有幂等键去重；非 dead/不存在/并发落败逐条 `skipped`（幂等且不写审计，避免无动作记录）；整批包在 `write_guard::acquire_named_lock("mq:outbox:replay", 30s)`，写闸占用 429、存储不可用 503 fail-closed。 |
| 管理面可见范围 | A. 租户可见本租户 outbox；B. 仅平台管理员可见全部 outbox（列表/概览 DTO 不含 payload） | **选 B**：outbox 是跨租户平台基础设施，payload 可能含业务敏感字段；管理面只做平台运维排障，不暴露 payload。租户侧可见性以未来按需单独立项，不提前制造租户入口。三层平台守卫：路由组 `platform_only_guard` + 服务层 `operator_tid != 0 → 403` + `PLATFORM_ONLY_PERM_PREFIXES` 增加 `monitor:mq:`（授权治理/菜单剪除）。 |
| 重放审计 | A. 不审计（操作日志已记请求）；B. 审计整行（含 payload）；C. 写 `sys_audit_change`，before/after 仅状态机字段、无 payload | **选 C**：`sys_event_outbox` 状态变化改变出站补投决定，属治理面；沿用 `audit_tables.rs` 台账机制登记 `Governance/Update`；payload 不进审计快照（管理面/health/audit 全链不泄 payload）。dispatcher 自动状态流转属数据面，不逐条留痕。 |
| 健康探针 | A. 主动连 Redis/Stream 探活；B. 被动读 outbox 计数 | **选 B**：`/health` 是免鉴权公开端点，主动探活构造出站负载且可能放大请求；被动读库零副作用、无需新增依赖。`provider=off` ⇒ SKIPPED；启用时 `dead>0` 或最老 pending > 300s ⇒ DEGRADED，detail 只报数字。沿用 `BASIC_PROBES` + `probe_inner` 既有探针框架与 `guarded_probe` 超时/panic 隔离/脱敏。 |
| 积压与延迟告警 | A. 只靠 Prometheus 外部规则；B. 新增独立 MQ 告警表/轮询线程；C. 接入现有 `sys_alert_service` 指标引擎 | **选 C**：复用既有每分钟评估/静默期/通知渠道/`alert.triggered` 事件闭环，不改评估架构；后端 `AlertMetric` 枚举新增 3 项（穷尽 match 强制采集实现），复用 `mq_admin_service::counters` 与 `/metrics` 同口径；前端告警页选项与双侧 i18n 由既有契约测试对齐。 |

## 2. 落地内容

### 2.1 能力位与出站闸

- `governance/src/lib.rs`：FEATURES 按 key 字典序在 `flow.designer` 与 `nav.l3` 之间新增 `mq.outbound`（`modes = [OFF, "on"]`、默认 off、`unlocked = []`）。
- `src/service/mq_service.rs`：`MqService` 新增实例级 `platform_features: FeatureSet`（构造参数来自 `state.rs` 的 `FeatureSet::sanitized(config.features.0.clone())`，避免全局 `OnceLock` 导致测试串档）；`enqueue_envelope_conn` 入队前在同一事务连接执行 `tenant_outbound_allowed`：`tenant_id == 0` 直接放行（只受 provider 约束）；平台层未开启直接拒绝；读取租户 `package_id`（不过滤 `del_flag`）与套餐 `features`（`del_flag='0'`），`narrowed_by` 后判定；租户行不存在 fail-closed。单测 `tenant_outbound_requires_capability_and_platform_ceiling` 覆盖平台 off/平台 on/套餐 off 收窄/租户不存在/平台事件旁路。
- `config/config.toml.example`：`[features]` 增 `"mq.outbound" = "off"` 注释与 `[mq]` 能力位/管理面说明；`src/state.rs` 构造参数同步。

### 2.2 平台 MQ 管理面

- 新增 `src/service/mq_admin_service.rs`：
  - `counters(&db)`：pending/dead/published 行数与最老 pending 秒数（管理面概览、健康探针、3 个告警指标共用同一查询口径）。
  - `overview`：provider 状态 + 计数，平台守卫 + 不读 payload。
  - `list_outbox`：状态（`pending|dead|published`，非法 400）、事件类型包含、租户 ID 精确过滤；`page_args_capped` 分页上限 100；`MqOutboxRowVo` 故意无 payload 字段。
  - `replay_outbox`：平台守卫、非空/批量 ≤100 双检（garde + 服务层 `ensure_id_list_len` + `MQ_OUTBOX_MAX_REPLAY_BATCH`）、去重保序、`write_guard::acquire_named_lock("mq:outbox:replay", 30s)`、单事务逐行 CAS（`id + status='dead'`）、重置状态机字段并保留 `event_id`、非 dead/不存在/CAS 落败逐条 skipped、真实重放写 `audit_update(&txn, "sys_event_outbox", ...)`（before/after 取事务内真值且为不含 payload 的 `audit_view`，after 取重查真值）、失败整批回滚。
- 新增 `src/handler/monitor_mq_handler.rs`（`MqReplayBody` garde 1..=100 + `MAX_BATCH_DELETE_SIZE == 100` 编译期断言）与 `src/router/monitor_mq_router.rs`（3 路由 `.route_layer(platform_only_guard)`）；注册到 `handler/mod.rs`、`service/mod.rs`、`router/mod.rs`，并在 `src/docs.rs` 注册 OpenAPI 路径与 schema。
- 权限与守卫：`middleware/permission.rs` `PERM_ROUTE_TABLE` 新增 3 条（`monitor:mq:list`/`monitor:mq:replay`）并同步 `PROTECTED_ROUTES` 测试清单；`common/tenant.rs` `PLATFORM_ONLY_PERM_PREFIXES` 增 `monitor:mq:`。
- 菜单与兜底：新迁移 `migration/src/migrations/m20261230_000002_mq_menu.rs`（4220「MQ 监控」页面 `monitor/mq/index` + 4221「死信重放」按钮，`menu_seed_bodies(now)` 三方言 INSERT 体；不向 common 发授权）并登记 `migration/src/{migrations/mod.rs,lib.rs}`；`initialize/menu.rs` 新增 `ensure_mq_menu`（表存在/占用检查/`flow_insert`，与迁移共用 `menu_seed_bodies` 防漂移；不写 `sys_role_menu`）；`initialize/mod.rs` 排在 `ensure_recycle_menu` 之后、`ensure_tenant_role_menu_governance` 之前（治理晚于全部发放兜底）；`initialize/tests.rs` harness 调用并登记 `ensure_mq_menu`。
- 限流与国际化：`initialize/rate_limit.rs` 追加 `/monitor/mq/outbox/replay` 档位（capacity 5、refill 0.05/s）；`AGENTS.md` 档位计数 79→80、`deploy/README.md` 旧计数 67→80；`locales/{zh-CN,en-US}.yml` 增 `error.mq.*` 6 键（platform_only/ids_required/invalid_status/invalid_tenant/skip_not_found/skip_not_dead）。
- 审计台账：`common/audit_tables.rs` 登记 `sys_event_outbox`（`Governance`，`acts: &[Update]`，说明人工重放是治理动作、dispatcher 自动流转属数据面不留痕）。该登记同时修复 `audit_ledger_covers_schema` 暴露的 b682 遗留未登记表。

### 2.3 健康探针与告警指标

- `src/handler/health_probes.rs`：`BASIC_PROBES` 5→6 追加 `"mq"`，`probe_inner` 增 `"mq" => probe_mq`；`provider=off` 返回 SKIPPED（带可读 detail，满足 `common_handler` 探针约定），启用时读 `mq_admin_service::counters`，`dead > 0 || oldest_pending_age_seconds > 300` ⇒ DEGRADED，否则 UP；detail 仅 `dead=/pending=/oldestPendingAgeSeconds=` 数字；模块文档表格与单测条目数 5→6 同步；`deploy/README.md` 探针表由五个改为六个并写明 `mq` 语义。
- `src/service/sys_alert_service.rs`：`AlertMetric` 新增 `MqPending` / `MqDead` / `MqOldestPendingAgeSeconds`（`ALL` 14→17、`as_str`/`parse`/`metric_value` 穷尽实现），`metric_value` 复用 `mq_admin_service::counters` 并映射标准错误 `error.alert.metric_fetch_failed`。
- `stepby-vue/src/views/monitor/alert/index.vue` 的 `metricOptions` 末尾按后端 `ALL` 顺序追加 3 项；`stepby-vue/src/i18n/locales/{zh-CN,en-US}/monitor.ts` 的 `alert.metric.*` 增三项标签（通过既有 `frontend_options_match_backend_allowlist` 契约测试）。

### 2.4 前端「MQ 监控」页

- 新增 `stepby-vue/src/api/monitor/mq.ts`（`getMqOverview` / `listMqOutbox` / `replayMqOutbox` + 类型）。
- 新增 `stepby-vue/src/views/monitor/mq/index.vue`：
  - Tailwind 工具类概览卡片（provider 状态 + pending/dead/published/最老 pending 秒数），`overviewLoadError` 失败态带重试；
  - 筛选（状态下拉 / 事件类型 / 租户 ID 数值输入）与刷新/重置；服务端分页（`pageAfterEmptyResult` 空页回退，翻页专用 `handlePageChange` 不重置页码且清空选择）；
  - 列表列完整：ID、事件 ID、租户 ID、事件类型、状态 tag、尝试次数、下次重试（`parseTime`）、最近错误（tooltip 截断）、创建/投递时间（`parseTime`），空态区分加载失败与暂无数据；
  - 仅 `dead` 行可勾选（`:selectable="isReplayable"`），重放按钮 `v-hasPermi="['monitor:mq:replay']"`、`replaying` 同步早退闸在确认弹窗之前占位、确认后展示逐条重放结果（replayed/skipped + reason）并刷新概览与列表；
  - `createLatestGuard` 防护列表/概览竞态，所有落地与 `finally` 判票；
  - i18n：`zh-CN/monitor.ts`、`en-US/monitor.ts` 增 `mq.*`；`system.ts` 的 `menu.mq` 中英文；菜单由后端动态路由 `component='monitor/mq/index'`、`path='mq'` 挂到父菜单 2。

### 2.5 文档与基线

- `docs/optimization/message-queue-roadmap-2026-12-25.md`：M5 行标 ✅ 与落地内容、§3 R1 剩余仅 M4、§4 多维排序更新；`CHANGELOG.md` Unreleased 顶部新增 b684 条目；`deploy/README.md` 重写 M5 runbook（启用顺序、能力位语义、切回 off、管理面/重放步骤与幂等审计语义、探针、告警指标建议阈值与 Prometheus 提示、回退）；`AGENTS.md` 敏感限流计数 79→80；`stepby-axum/docs/testing-guide.md` 追加 b684 附录；`scripts/link-audit-baseline.json` 刷新为 `{tables:70,routes:502,apis:414,pages:137}`（补 b682 outbox 表与本批 3 路由/1 API/1 页面，修复既有基线漂移）。

## 3. 兼容性与边界

- **默认关闭态**：`[mq].provider = "off"`（默认）+ `mq.outbound = "off"`（默认），不建连、不启 worker、租户事件不入队；`/health` `mq` 探针 SKIPPED；管理面仍可访问但显示未启用与零计数（不泄露 payload）；告警指标返回 0。
- **切换语义**：关闭 `mq.outbound` 仅停止新租户事件入队，已有 outbox 行仍由 dispatcher 补投；要完全停投用 `provider = "off"`（历史行保留）。两项均为 `config.toml` 启动期只读配置，改后重启生效。
- **既有 webhook 兼容**：`[events].outbound = "webhook"` 路径未改动；MQ 是独立出口，双开时分别投递，下游按 `event_id` 幂等。
- **边界**：M4 RabbitMQ/Kafka/NATS 外部驱动不在本轮（未暴露假 provider）；租户侧 MQ 管理面不做（平台专属）；管理面不展示 payload；重放不保证 exactly-once（保留 `event_id` 由下游幂等吸收极端重复窗口）。
- **未验证边界**：真实外部 broker（M4 未实现）；真实多主机 TLS Redis 集群（本批仍用单机临时密码 Redis 验证）；真实浏览器 E2E（前端页面由类型检查/构建/静态守卫覆盖）；GitHub 远端 CI（根仓无 remote）。

## 4. 同类横向检索（四维）

1. **同一判据**：
   - 租户出站能力位判定唯一入口 `MqService::tenant_outbound_allowed`（`enqueue_envelope_conn` 内调用）；平台事件 `tenant_id == 0` 旁路、租户行不存在 fail-closed、套餐 `narrowed_by` 语义全部收在该函数；`FeatureSet::narrowed_by/is_on` 是既有能力位单一事实源，未新写字符串比较。检查 `MqService::new` 全部调用方（`state.rs` + 单测）均已传入 `platform_features`；检查所有租户四写入口（`add`/`change_status`/`remove`/`restore`）仍经同一 `enqueue_envelope_conn`，没有旁路直插 outbox 的第 5 入口。
   - 平台专属判定：`monitor:mq:` 进 `PLATFORM_ONLY_PERM_PREFIXES`；服务层三函数（overview/list/replay）都调 `ensure_platform_operator`；路由组 3 条路由统一 `route_layer(platform_only_guard)`；平台守卫集成测试清单 `PLATFORM_ONLY_ENDPOINTS` 加入 `/monitor/mq/overview` 并追加租户 `getRouters` 剪除断言；菜单不向 common 授权（避免授权治理把平台专属洗回 role 2）。
   - 探针/告警计数判定复用 `mq_admin_service::counters(&db)` 唯一查询口径：overview、probe_mq、`mq_pending`/`mq_dead`/`mq_oldest_pending_age_seconds` 四个消费方共用，不出现"探针说 dead=1、告警说 0"的分裂。
   - 菜单种子 SQL 体仅在迁移 `menu_seed_bodies` 定义，`ensure_mq_menu` 复用，无第二份 INSERT 字面量；`initialize_menu` harness 顺序与 `mod.rs` 一致（治理调用在最后）。
2. **同一入口**：
   - MQ 出站入库唯一 `enqueue_envelope_conn`；管理面 3 端点全部经 `monitor_mq_router` 的同一 `platform_only_guard` 层；重放审计唯一写点 `audit_update(&txn, "sys_event_outbox", ...)`，同事务且 after 取事务内重查真值，skipped 不写审计；重放锁唯一 `mq:outbox:replay` 命名锁。
   - 健康探针：`BASIC_PROBES` 与 `probe_inner` 双边同步（`registered_probes_are_all_implemented` 锁），`plan(Basic)` 长度断言 6；`common_handler` 的 `basic` 档外部探针测试按 `BASIC_PROBES` 长度自动覆盖 `mq` 探针（SKIPPED 路径）。
   - 告警指标：`AlertMetric::ALL`/`as_str`/`parse`/`metric_value` 穷尽同步；`sys_alert_service` 既有契约测试校验前端 `metricOptions` 集合/顺序与双语标签，3 处同步改齐。
   - 权限路由：`PERM_ROUTE_TABLE` 与 `PROTECTED_ROUTES` 同步新增 3 条；OpenAPI `docs.rs` paths/schemas 同步注册（`openapi_route_audit` 495/495/495/419 通过）。
3. **同一渲染分支**：
   - 告警下拉 `metricOptions` 与后端 `AlertMetric::ALL` 顺序一致（末尾追加 3 项），双语 `alert.metric.*` 两侧齐备；MQ 页面状态 tag 覆盖 pending/published/dead 三态 + 未知防御回退原值；时间列（createdAt/nextRetryAt/publishedAt）全部走 `parseTime`（`timeColumnFormat` 守卫通过）；空态复用 `loadError` 与 `el-empty` 区分（`listEmptyLoadError` 守卫通过）；按钮 `:loading` 动作处理器加同步早退闸（`buttonActionGate` 守卫通过，首跑暴露 `getList`/`loadOverview` 缺同步闸已修复，递归空页回退前释放 `loading` 避免自锁）。
   - 列表/结果 DTO、审计快照、探针 detail 三条输出分支均不含 payload 字段/原文（集成测试以唯一 marker 断言 HTTP、审计、`/health` 全链不泄露）。
4. **共享工具全部调用方**：
   - `mq_admin_service::counters` 调用方 = overview + probe_mq + 3 个告警指标（经 `metric_value`）；`write_guard::acquire_named_lock` 沿用既有共享态写闸调用范式；`audit_update` 沿用既有审计唯一入口；`page_args_capped`/`pageAfterEmptyResult`/`createLatestGuard` 复用既有共享工具，未新写分页收敛或竞态防护逻辑。
   - `LINK_AUDIT_BASELINE` 计数刷新（`scripts/verify/link-audit.mjs --baseline`），门禁 L0/L1/L2 全 0；`doc_num_guard.py` 校验 `SENSITIVE_LIMIT_TIERS` 80 与 AGENTS 一致；`config_parity_scan.py --gate` 234 已知路径/1 开放前缀通过（`mq.outbound` 在 features 开放前缀下）；`metrics_doc_coverage.py` 不涉及新 `# HELP`（M5 未新增 Prometheus 指标族，复用既有 `stepby_mq_*`）。
   - 连带修复（同类问题）：b682 遗留的 `sys_event_outbox` 未登记审计台账（`audit_ledger_covers_schema` 会红）已补登记；deploy README 旧敏感档位计数 67 与代码不符已更新 80；b682/b684 新增表/路由/API/页面导致 `link-audit-baseline.json` 计数漂移已刷新；测试内既有的 `mq_outbox` 集成用例在能力位默认 off 后需显式开通 `[features] ("mq.outbound","on")`，已同步修正（未放宽服务端判定）。

## 5. 验证与收尾

### 5.1 后端定向测试

- 临时密码 Redis 容器 `stepby-test-redis-b684` 下 `cargo test --offline --lib mq -- --nocapture`：**11 passed / 0 failed / 3742 filtered**（运行 3.78s；编译 19m38s 受并行窗口 CPU 竞争；`_logs/b684_mq_tests.log`）。其中单测 7 条（含新增 `tenant_outbound_requires_capability_and_platform_ceiling`）、集成 4 条（默认 off 零 outbox、Redis Stream 生命周期 XADD、管理面列表/死信重放/审计/告警评估、健康探针降级且全链不泄 payload）。
- 同一最终测试二进制分 filter 跑 15 组受改动影响的定向守卫：**218 passed / 0 failed**（`_logs/b684_guard_tests.log`）：`frontend_options_match_backend_allowlist` 1、`handler::health_probes` 13、`audit_ledger` 3、`schema_equivalence_lock_tests` 8、`migration_registry` 4、`middleware::permission` 61、`integration_tests::platform_guard` 5、`api_contract_guard` 24、`fail_closed_guard` 11、`docs::tests` 7、`initialize::tests` 49、`service::sys_alert_service` 17、`handler::health::tests` 1、`integration_tests::common_handler` 8、`event_outbox` 6。加 MQ 定向 11 条，本轮后端定向合计 **229 passed / 0 failed**。首次从根仓 cwd 直接跑二进制时 `platform_guard` 5 条与 `common_handler` 8 条因未加载 `stepby-axum/.env` 密码导致 Redis 连接失败；切回 `stepby-axum` 目录复跑全绿（非代码断言失败）。
- `cargo fmt --all -- --check` 首跑暴露 2 个文件格式差异，执行 `cargo fmt --all` 后复核 **EXIT=0**（`_logs/b684_fmt.log`）。
- `cargo clippy --offline --lib --tests --bins -- -D warnings`：**EXIT=0，0 warning / 0 error（8m01s，`_logs/b684_clippy.log`）**。

### 5.2 静态审计与文档门禁

- `python scripts/openapi_route_audit.py`：文档出口 495 / 声明 495 / 响应契约 495 / 运行面 path 419（`_logs/b684_openapi_audit.log`）。
- `python scripts/config_parity_scan.py --gate`：结构体 46 / 代码侧键 234 / 模板键 206 / 未知路径 0 / 开放前缀 1（`_logs/b684_config_parity.log`）。
- `python scripts/doc_num_guard.py`：22 接线文件 / 32 接线点 / ENTRY_COUNT=20 / 限流档位=80，与手册一致（`_logs/b684_doc_num_guard.log`）。
- `node scripts/verify/link-audit.mjs --baseline` 刷新 `scripts/link-audit-baseline.json` 为 `{tables:70,routes:502,apis:414,pages:137}`；`--gate` 复跑 L0/L1/L2 全 0（L3/L4 信息级）。
- `python scripts/md_table_guard.py`（685 文件）与 `doc_heading_guard.py` EXIT=0；文档门禁组结果见 `_logs/b684_gates_doc.log`。

### 5.3 前端验证

- 19 个相关守卫文件（首轮 18 passed / 1 failed：`buttonActionGate` 抓到 `monitor/mq/index.vue#getList`/`#loadOverview` 缺同步早退闸，已修复并复跑）：**19 files / 124 tests passed / 0 failed（`_logs/b684_vitest_guards2.log`）**。
- `npx vue-tsc --noEmit` **EXIT=0**（`_logs/b684_typecheck2.log`）。
- 变更文件 `npx eslint` **EXIT=0**（`_logs/b684_eslint.log`）。
- `npm run build:prod` **EXIT=0**（`_logs/b684_vite_build.log`，含 Tailwind 生产编译）。

### 5.4 收尾

- `stepby-axum` `619d836`（28 files / +1352 / -15）、`stepby-vue` `83bd0ac7`（7 files / +583 / -3）、`root` 主提交 `37dcb43`（9 files / +188 / -21，含双 gitlink）与收尾文档回填提交；提交前后悬挂审计 EXIT=0（20 枚既有基线无新增，lint-staged 两枚备份已归档包装 `974d1df5`/`8217dfea` 并登记 archived 437）；临时 Redis 容器已移除；三仓 clean / stash 空 / gitlink 一致见 `_logs/b684_git_verify.log`；未验证边界：M4 外部 broker 驱动未实现（不暴露假 provider）、真实多主机 TLS Redis 集群、真实浏览器 E2E、GitHub 远端 CI（根仓无 remote）。
