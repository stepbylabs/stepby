# Stepby 后台管理全链路核查优化方案（2026-12-20 b648）

> 本专题为 b647 §7 优先级排序中的 **P1（下一批首项）：异常事件告警联动闭环**。
> 主题：把 OTLP 导出 error/dropped、备份失败、HTTPS 强约束拒绝、安全事件接入现有告警规则引擎，
> 复用站内信/邮件消息渠道与平台 WebHook 事件，全部真实实现，无占位/TODO/假功能/mock。

## 1. 现状复核、方案比较与本轮结论

### 1.1 现状复核

- 告警引擎（`service/sys_alert_service.rs`）已有 7 项指标（`login_failed_5m`、`http_5xx_5m`、`job_failed_24h`、`online_users`、`cpu_usage`、`mem_usage`、`disk_usage`）、比较器白名单、静默期 CAS 抢占 `claim_fire`、定时 `alertEvalTask` 与手动 `/monitor/alert/{id}/evaluate` 两条评估入口、以及 `SysMsgService::resolve_send_targets`/`send_resolved` 真实通知投递（站内信/邮件渠道 + 模板 + 发送日志 + 状态 '2' 待重试兜底）。
- 可观测性（`observability/otlp.rs`、`observability/metrics.rs`）已有 `stepby_otlp_exports_total{signal,outcome}`（ok/error/dropped）与 `stepby_https_rejections_total` 缺失；`middleware/https_enforcement.rs` 拒绝明文/不可信协议时只回 403，没有任何累计计数或告警输入；`sys_backup_service.rs` 只有落库后的 `sys_backup_log` 失败行，前置失败（磁盘余量闸/路径校验/数据库类型解析）没有落行也无告警输入。
- WebHook 平台回调（`SysWebHookService`）已有目录事件种子 18 项与 `emit_event` 投递/签名/日志链路，但告警触发不是目录事件、平台运维无法用现成通道订阅。
- 结论：告警引擎已有真实通知/去抖/幂等链路，缺口只是**新指标源**与**WebHook 事件联动**；不应另建事件总线、重复去抖或新增通知队列。

### 1.2 方案比较

- A **新建独立告警事件总线 + 单独去抖表/队列 + 新路由/页面**：与现有 `SysAlertService` 的静默期 CAS/通知链路重复，回归面（迁移/审计/权限/前端）大，否决。
- B **扩展现有 `AlertMetric` 枚举（7→11）+ `MetricsRegistry` 进程内近期事件窗口（每键上限 4096）+ 既有 `SysMsgService` 通知 + 抢占成功后派发 `alert.triggered` 平台 WebHook 事件 + WebHook 事件目录种子 18→19 + 前端告警页选项/双语文案同步**：单一去抖/幂等/通知事实源，无新表/迁移/权限键/菜单/新路由，**采纳**。
- C **只在 `/metrics` 暴露指标由外部 Prometheus/Alertmanager 告警**：系统内已有告警规则页与站内信渠道，外部 APM 可选且默认 off，内部无告警闭环，否决。
- D **备份失败仅查 `sys_backup_log`，不覆盖前置失败**：前置失败不落行会永久漏告警，否决。

### 1.3 横向同类问题与边界

- **同一判据**：四项新指标全部经 `AlertMetric::parse` 枚举白名单 + `metric_value` 穷尽匹配，新增变体不处理即编译失败；前端下拉顺序由现有 `frontend_options_match_backend_allowlist` 契约测试对齐 `AlertMetric::ALL`。
- **同一入口**：手动评估 `evaluate_one` 与定时 `evaluate_all` 都汇入 `evaluate_rule_detailed`，WebHook `alert.triggered` 只在 `claim_fire` 抢占成功之后派发，静默期/并发淘汰路径提前返回，不会重复派发。
- **同一渲染分支**：前端告警页 `metricOptions` 与中英文 `monitor.ts` 文案同步四项；生成类型 `SysAlertRule.ts` 注释同步 11 项（手工与 ts-rs 导出对齐，由 `ts_export_audit.py` 校验）。
- **共享工具全部调用方**：`with_event_context` 为 WebHook 事件负载统一补齐 `eventKey`/`time`（已有值不覆盖、非对象透传），既有 `emit_event` 复用；`SysWebHookService::emit_event` 供不持有 `AppState` 的 `SysAlertService` 复用同一投递/签名/日志链路；`record_https_rejection` 同时写累计 counter 与近期窗口供 Prometheus 与告警指标消费。
- 边界：告警规则仍为平台运维面（`sys_alert_rule` 无 `tenant_id`，路由挂 `platform_only_guard`），`alert.triggered` 事件租户固定 `ALERT_OPERATOR_TID=0`，只有平台租户启用回调收到；payload 只含 ruleId/ruleName/metric/comparator/threshold/value/notifyStatus/tenantId/time，不含收件人邮箱、消息正文或密钥；WebHook 投递异步不阻断评估结果；进程内窗口指标重启清零（与 `http_5xx_5m`/`https_rejected_5m` 同口径），`backup_failed_24h` 的落库失败行按 DB 口径跨重启保留并叠加未落行近期事件。

## 2. 本轮改动面与基线

| 项 | 值 |
| --- | --- |
| 起点基线 | 三仓 clean：根 `2274191`、axum `5eccd8a`、vue `571e006`（b647） |
| 盘点复核 | 实体 69 / views 151 无变化；无新表/迁移/权限键/菜单/前端路由/OpenAPI 路由；OpenAPI 文档出口 366 / 声明 462 / 运行面 409（欠账 93 不扩大）；敏感限流保持 79 条；配置面结构体 35 / 代码键 171 / 模板键 144 / 模板段 34 |
| 后端改动 | `src/observability/metrics.rs`、`src/observability/otlp.rs`、`src/middleware/https_enforcement.rs`、`src/service/sys_backup_service.rs`、`src/service/sys_web_hook_service.rs`、`src/service/sys_alert_service.rs`、`src/entity/sys_alert_rule.rs`、`migration/src/migrations/m20261003_000002_webhook_event.rs`、`src/initialize/tests.rs` |
| 前端改动 | `stepby-vue/src/views/monitor/alert/index.vue`、`src/i18n/locales/{zh-CN,en-US}/monitor.ts`、`src/types/api/generated/SysAlertRule.ts` |
| 文档改动 | `docs/optimization/admin-console-audit-2026-12-18-b648.md`、主台账 §57、`CHANGELOG.md`、`stepby-axum/docs/testing-guide.md`、`deploy/README.md` |
| 明确不做 | 新告警事件总线/独立通知队列/新表/迁移；外部 Prometheus Alertmanager 直连；OTLP protobuf/gRPC；密钥外部化；占位/TODO/假功能/mock |

## 3. 实体表 → 后端 → 前端逐项核查记录

- 受影响表 5 张：`sys_alert_rule`（metric 白名单 7→11，触发器事件只读规则行）；`sys_backup_log`（只读统计最近 24h `status='failed'` 行数，不新增列/写入语义不变）；`sys_webhook_event`（目录种子 18→19 追加 `alert.triggered`，启动幂等补种）；`sys_web_hook`/`sys_web_hook_log`（平台租户启用回调订阅 `alert.triggered`，走既有异步投递与日志，不新增列）；通知侧复用 `sys_msg_channel`/`sys_msg_template`/`sys_msg_send_log`（既有规则已配渠道/模板的真实发送链路，不改 schema）。
- 逐表向前追到界面：`sys_alert_rule.metric` → `AlertMetric::parse`（枚举即白名单，11 项）→ `SysAlertService::metric_value`（穷尽匹配：DB 计数 + 近期事件窗口）→ `evaluate_rule_detailed`（`claim_fire` 静默期 CAS → `notify` 既有站内信/邮件 → `emit_alert_triggered` 平台 WebHook）→ `/monitor/alert` 列表/新增/修改/手动评估 → 前端 `views/monitor/alert/index.vue` 指标下拉与中英文文案。
- 逐界面向后追到表：告警规则页创建 `backup_failed_24h`/`https_rejected_5m`/`otlp_export_errors_5m`/`otlp_export_dropped_5m` 规则 → `POST /monitor/alert` 白名单校验写入 `sys_alert_rule` → 定时 `alertEvalTask` 或手动 `POST /monitor/alert/{id}/evaluate` → 采集真实数据源（`sys_backup_log` 计数 + `MetricsRegistry` 进程内事件窗口）→ 命中后写 `sys_msg_send_log` 并异步投递 WebHook 写 `sys_web_hook_log`；WebHook 事件目录页读取 `sys_webhook_event` 可见 `alert.triggered` 及负载样例。

## 4. 前端界面 → API → 后端 → 实体表反向核查记录

- 告警规则页（`views/monitor/alert/index.vue`）：指标下拉 `metricOptions` 追加 `backup_failed_24h`/`https_rejected_5m`/`otlp_export_errors_5m`/`otlp_export_dropped_5m`，顺序与 `AlertMetric::ALL` 一致；新增规则经 `POST /monitor/alert` 校验并落库，已有规则显示/编辑兼容旧 7 项值。
- 文案：`zh-CN/monitor.ts` 新增「24小时内备份失败次数 / 5分钟内 HTTPS 强约束拒绝次数 / 5分钟内 OTLP 导出错误次数 / 5分钟内 OTLP 队列丢弃次数」；`en-US/monitor.ts` 对应英文；`i18n-keys.test.ts` 与 `alertOptions.test.ts` 6+ 项通过。
- WebHook 配置页（既有，无改动）：事件目录 API `GET /system/webhook/event/list` 启动后返回 19 项，含 `alert.triggered` 与含 `metric`/`notifyStatus` 的 `payloadExample`，前端既有目录渲染自动可见；订阅该事件的平台租户回调在告警抢占成功后收到签名请求头 `X-Webhook-Event: alert.triggered` 与 `X-Webhook-Signature: sha256=...`。
- 类型同步：`types/api/generated/SysAlertRule.ts` metric 注释列 11 项，与后端实体注释/ts-rs 声明一致（`ts_export_audit.py` 校验 89/89）。

## 5. 中间层专项核查（指标窗口、事件派发与通知安全）

- **指标窗口**：`MetricsRegistry` 新增 `recent_events: Mutex<HashMap<&'static str, VecDeque<Instant>>>`，键为 `&'static str` 编译期常量（`RECENT_EVENT_OTLP_ERROR`/`RECENT_EVENT_OTLP_DROPPED`/`RECENT_EVENT_HTTPS_REJECTED`/`RECENT_EVENT_BACKUP_FAILURE_UNLOGGED`），每键上限 4096（与 5xx 缓冲同口径），`count_recent_event` 惰性清理过期项；`https_rejections_total` counter 与近期窗口双写，`render_prometheus` 输出 `stepby_https_rejections_total`（HELP/TYPE counter），已在 `deploy/README.md` 补充读法与处置方向。
- **OTLP 埋点**：`enqueue_or_count` 队列满/try_send 失败路径记录 `otlp_export_dropped` 近期事件（保留既有 `record_otlp_export(signal,"dropped")` 与 `record_outbound`）；`post_signal` 在 `outcome != "ok"` 记录 `otlp_export_error`（保留 60s 限频 WARN 与恢复 info）；新增真实容量 1 mpsc 单测触发丢弃分支。
- **HTTPS 拒绝**：`https_enforcement_middleware` 拒绝分支调用 `record_https_rejection()` 并打 debug 日志（避免每拒绝请求 warn 刷屏）；单测断言累计 counter 与窗口至少增加被拒数量；被拒请求仍在 `monitoring` 层之前，故 `/metrics` 的 `stepby_https_rejections_total` 是观察该拒绝面的唯一指标。
- **备份失败**：`create_backup` 在写入 running 日志行之前的 3 个前置失败点（`parse_db_kind`、`ensure_disk_headroom`、`validate_backup_path`）用 `inspect_err` 记录 `backup_failure_unlogged` 近期事件；已落库失败行走 `sys_backup_log` 统计，两者在 `backup_failed_24h` 合并口径中不重不漏（单测插入现在失败/现在成功/25h 前失败三条日志断言只计 1，并验证 3 个近期事件指标真实增量）。
- **WebHook 事件**：`with_event_context` 统一补齐 `eventKey`/`time` 不覆盖已有键；`SysWebHookService::emit_event` 复用 `self.emit` 的平台回调投递与日志；`ALERT_TRIGGERED_EVENT_KEY = "alert.triggered"` 常量单一来源；告警触发负载只含规则配置与数值/状态，不含敏感信息；投递失败按既有 WebHook 重试/日志机制处理，不影响评估结果。
- **通知联动**：`evaluate_rule_detailed` 在 `notify` 后计算 `notifyStatus`（未配渠道/模板=`unconfigured`，发送正常=`delivered`，有说明=`attention`）随事件下发，站内信/邮件仍走 `SysMsgService::resolve_send_targets`/`send_resolved` 既有模板渲染与 `sys_msg_send_log` 日志/待重试兜底，不新增发送实现。

## 6. 国内外开源后台与专业后台管理功能对标

| 能力 | 开源后台常见现状 | 专业后台常见现状 | 本项目 b647 后缺口 | b648 处置与后续 |
| --- | --- | --- | --- | --- |
| 告警规则引擎 | 部分有简易阈值规则，通知单一 | 多指标阈值 + 比较器 + 静默期去抖 + 多通道 | 已有 7 项指标与站内信/邮件，但无 OTLP/备份/HTTPS 事件指标 | 扩展 11 项指标，四项异常事件全部接入既有规则/静默期/通知链路 |
| 可观测性异常告警 | 指标面板靠外部系统 | 自监控异常（导出失败/队列丢弃/安全拒绝）主动告警 | `stepby_otlp_exports_total` 只能被抓取，无主动投递 | 进程内近期事件窗口 + `otlp_export_errors_5m`/`otlp_export_dropped_5m` 规则真实评估 |
| 安全事件告警 | 多数只记录日志 | 强约束拒绝/异常流量计数 + 可订阅事件 | HTTPS 强约束拒绝无计数/无告警输入 | `stepby_https_rejections_total` + `https_rejected_5m` 规则 + 读法文档 |
| 备份运维告警 | 备份失败只在列表可见 | 失败统计 + 未落行前置失败可观测 | 仅有落库失败行，前置失败静默 | `sys_backup_log` 24h 计数 + 前置失败近期事件合并 `backup_failed_24h` |
| 集成事件 | 少部分支持 Webhook | 目录化事件 + 签名 + 投递日志 + 订阅 | 18 项目录事件无告警触发 | 追加 `alert.triggered`（18→19，旧顺序不变），复用签名/日志/租户隔离 |

借鉴结论：参考专业后台「统一告警规则引擎 + 目录化集成事件 + 自监控异常主动告警」做法，在现有 `SysAlertService`/`SysWebHookService`/`SysMsgService` 上真实闭环，不引入外部依赖与新表；告警规则仍平台专属，避免租户跨收平台告警。

## 7. 后台管理整体分析、优先级排序与执行结果

| 优先级 | 专题 | 价值/缺口 | 方案比较 | 状态 |
| --- | --- | --- | --- | --- |
| P1（本轮已完成） | 异常事件告警联动闭环（OTLP error/dropped、备份失败、HTTPS 拒绝复用站内信/邮件/WebHook） | 高：已有规则引擎/通知渠道，异常事件此前只能被动查询 | 事件总线/队列（否决）vs 扩枚举 + 事件窗口 + 既有通知 + `alert.triggered` WebHook（采纳）vs 仅外部 Alertmanager（否决）vs 备份仅查落库行（否决） | 已完成真实实现并验证，详见 §8/§9 |
| P2（建议下一批） | 密钥外部化与基础设施 TLS/KMS（Vault/KMS/HSM 托管 `CONFIG_ENC_KEY`/备份密钥、Redis TLS、DB TLS、出站 mTLS） | 高（生产化与强合规）；当前仅 env/文件密钥与轮换回退 | 需接口/轮换/降级方案评审与真实外部环境验证，不占位 | 建议下一专题，先复核 `stepby-axum/docs/deployment.md` 4.1.2 与 b647 边界 |
| P3 | OTLP protobuf/gRPC/官方 SDK 互操作、Exemplars、采样策略 | 中（HTTP JSON 已覆盖 Collector/APM 主流接入） | 新增 OTel crate/feature 与兼容测试；保持 Collector 单一出口 | 后续保留独立立项 |
| P3 | 多后端直连（Loki/Elasticsearch/ClickHouse/Mimir） | 低中 | 每种协议鉴权/批量/重试/脱敏各异，建议由 Collector 扇出 | 不立项应用内多协议 |
| P3 | 国密 TLCP 应用内直连 | 中低（已有外部国密网关矩阵） | 纯 Rust 生态不成熟，维持外部网关终止 | 不立项应用内自建 |

说明：b648 不新增 schema/迁移/权限键/菜单/前端路由/OpenAPI 路由；WebHook 目录事件 18→19 旧顺序不变；每项修复均横向核查同类：四项新指标共享同一枚举/采集/契约测试；告警触发只在抢占成功路径派发；WebHook 负载上下文补齐集中 `with_event_context`；指标文档覆盖由 `metrics_doc_coverage.py` 门禁守护（48 族）。

## 8. b648 落地明细（真实实现与横向核查）

### 8.1 后端实现

- `src/observability/metrics.rs`：新增 `recent_events` 环形窗口（每键 4096 上限）、`RECENT_EVENT_*` 四个常量、`record_recent_event`/`count_recent_event`、`record_https_rejection`/`https_rejections_total`、`render_prometheus` 输出 `stepby_https_rejections_total`；单测 `test_recent_event_window_and_https_rejection_metric`（键隔离、零窗清理、counter/Prometheus）。
- `src/observability/otlp.rs`：入队丢弃路径记录 `RECENT_EVENT_OTLP_DROPPED`，`post_signal` 非成功结局记录 `RECENT_EVENT_OTLP_ERROR`；既有错误单测追加增量断言，新增 `queue_full_records_recent_dropped_event_for_alert_metric` 用容量 1 mpsc 真实触发丢弃。
- `src/middleware/https_enforcement.rs`：拒绝分支记录 `record_https_rejection()` + debug 日志；既有拒绝单测追加累计 counter 与窗口增量断言（`>= before + rejected` 防并行干扰）。
- `src/service/sys_backup_service.rs`：`create_backup` 三处未落日志前置失败点 `.inspect_err` 记录 `RECENT_EVENT_BACKUP_FAILURE_UNLOGGED`。
- `src/service/sys_web_hook_service.rs`：抽出 `with_event_context`（缺省注入 `eventKey`/`time`、已有值不覆盖、非对象透传）；新增 `ALERT_TRIGGERED_EVENT_KEY` 与 `SysWebHookService::emit_event`；单测 `with_event_context_injects_event_key_and_time_without_overwriting`。
- `migration/src/migrations/m20261003_000002_webhook_event.rs`：`WEBHOOK_SEED_EVENTS` 追加第 19 项 `alert.triggered`（payload 样例含 ruleId/ruleName/metric/comparator/threshold/value/notifyStatus/tenantId/time），模块文档同步；`src/initialize/tests.rs` LEGACY_KEYS/长度断言 18→19，既有启动幂等补种覆盖存量库。
- `src/service/sys_alert_service.rs`：`AlertMetric` 扩 11 项（原 7 项顺序不变 + 4 项新指标）；`metric_value` 新增 4 分支真实读取 `sys_backup_log` 计数、全局近期事件窗口；`evaluate_rule_detailed` 抢占并通知后计算 `notifyStatus` 并调用 `emit_alert_triggered`（租户固定 0、异步派发不阻断）；单测 `new_alert_metrics_read_real_backup_log_and_recent_event_sources` + 形状锁断言抢占成功调用事件派发、payload 字段齐全。
- `src/entity/sys_alert_rule.rs`：metric 列注释同步 11 项。

### 8.2 前端实现

- `stepby-vue/src/views/monitor/alert/index.vue`：`metricOptions` 追加四项，顺序与后端 `AlertMetric::ALL` 一致。
- `src/i18n/locales/zh-CN/monitor.ts`、`en-US/monitor.ts`：四项指标标签双语同步。
- `src/types/api/generated/SysAlertRule.ts`：metric 注释同步 11 项。
- 无新增页面/路由/API；既有告警页规则创建/编辑/评估/WebHook 目录页自动可见新指标与新事件。

### 8.3 横向同类与影响面

- 新指标统一走枚举 + 穷尽 `match` + 前端契约测试 `frontend_options_match_backend_allowlist`；WebHook 事件在迁移种子、实体/测试断言（19）、`deploy/README.md` 与专题文档同步；告警事件负载补齐与投递复用单一 `with_event_context`/`emit_event`。
- 对既有链路影响：告警评估结果结构 `{metricValue, fired, reason}` 不变；静默期 CAS 语义不变；站内信/邮件发送函数/模板/日志不变；WebHook 投递层/签名/重试/租户过滤不变；OTLP `mode="off"` 默认行为不变；HTTPS 强约束默认关闭时零行为变化；备份创建流程仅增加前置失败事件记录，不改成功/失败日志写入语义。
- `metrics_doc_coverage.py` 方向 A：新增 `stepby_https_rejections_total` 必须在 `deploy/README.md` 有读法说明，已补（拒绝面唯一指标、先查代理头/trusted_proxies、结合 `https_rejected_5m` 告警与 IP 封禁）。

## 9. 验证、审计与门禁

### 9.1 后端验证

- `cargo fmt --all -- --check` EXIT=0、`cargo clippy --all-targets -- -D warnings` EXIT=0（`_logs/b648_final_checks.log`）。
- 定向/影响面 filter（见 `_logs/b648_final_checks.log`，**13/13 EXIT=0，合计 234 passed / 0 failed**）：`service::sys_alert_service::tests` 16、`observability::metrics::tests` 10、`observability::otlp` 11（含新丢弃单测）、`middleware::https_enforcement::tests` 4、`service::sys_web_hook_service::tests` 31、`service::sys_backup_service` 40、`initialize::tests` 49、`handler::fail_closed_guard` 11、`handler::json_id_list_cap_guard` 6、`handler::outbound_metrics_guard` 11、`handler::text_length_unit_guard` 6、`common::prod_scan::selftests` 19、`common::fold_scan::tests` 20。首次汇总时 `non_2xx_and_redirect_do_not_follow_or_leak_headers` 用 `MetricsRegistry::global()` 断言隔离 `registry` 上的近期事件而误报（生产 worker 使用 global，无产品缺陷），改为断言 `registry.count_recent_event` 后全绿。
- 前端：`npx vitest run src/views/monitor/alert/alertOptions.test.ts src/i18n/i18n-keys.test.ts` 2 文件 12 passed EXIT=0（`_logs/b648_vue_vitest.log`）；`npm run typecheck` EXIT=0（`_logs/b648_vue_typecheck.log`）；未改嵌入产物/未新增路由，无嵌入构建必要。
- 此前排查记录：首次探针脚本发现两处探针自身假设错误（`sys_webhook_event` 无 `del_flag` 列；本地 127.0.0.1 回调目标被公开 API 的 SSRF 守卫正确拒绝，改为同 b643 从探针库侧种入平台回调；WebHook 头实际为 `X-Webhook-Event`/`X-Webhook-Signature`；OTLP 规则可能被每分钟 `alertEvalTask` 抢先触发进入静默期，成功判据兼容调度触发）。均为探针/测试脚本修正，非产品缺陷。

### 9.2 运行态探针（独立探针库 18081，`_logs/b648_probe.py`）

- 环境：`REQUIRE_HTTPS=true`、`TRUSTED_PROXIES=127.0.0.1`、`OTEL_EXPORTER_OTLP_ENDPOINT=http://127.0.0.1:18597`（故意未监听）、`OTEL_SERVICE_NAME=stepby-axum-b648`、`OTEL_METRIC_EXPORT_INTERVAL=1000`、`OTEL_EXPORTER_OTLP_TIMEOUT=1000`；`_logs/b648_probe_prep.py` 复制主库、关验证码、清 `b648_*` 残留、插 1 条当前失败 `sys_backup_log`（`create_by='b648_probe'`）、从库侧种入平台 WebHook `b648_alert_hook`（订阅 `alert.triggered`，target `http://127.0.0.1:18598/hook`，secret `b648_probe_secret`）。
- 结果：**22/22 PASS**（`_logs/b648_probe_run.log`，收尾 `DONE 8080up=True` 恢复主库 8080 `/health` 200）：
  1. `/health` 免 XFP 200；明文 `/prod-api/getInfo` 403 JSON + HSTS；
  2. 可信 `X-Forwarded-Proto: https` 登录 admin 200；`/metrics` 输出 `stepby_https_rejections_total >= 1`；
  3. 事件目录 API 返回 `alert.triggered`（payloadExample 含 metric/notifyStatus），DB `sys_webhook_event` 19 项；
  4. 创建站内信渠道 `b648_site`、模板 `b648_alert`（`{{rule_name}}`/`{{metric}}`/`{{value}}`/`{{comparator}}`/`{{threshold}}`）；公开 API 对 127.0.0.1 目标返回 400「禁止访问内网/保留地址 127.0.0.1」验证 SSRF 守卫；探针库种入的平台回调订阅/启用/租户 0 正确；
  5. 创建四条规则 `b648_rule_backup`/`b648_rule_https`/`b648_rule_otlp_err`/`b648_rule_otlp_drop` 均 200 且 DB metric 顺序精确匹配；drop 规则评估返回 `metricValue=0/fired=false`（无丢弃不误报）；
  6. backup 规则评估 `fired=true/metricValue>=1`：站内信 `sys_msg_send_log`（template `b648_alert`、channel `b648_site`、to_addr `1`、status `0`、content 含规则名与 `backup_failed_24h`）；WebHook 接收端收到 `X-Webhook-Event: alert.triggered`、`X-Webhook-Signature: sha256=...`，body 含 ruleId/ruleName/metric/comparator/threshold/value/notifyStatus=delivered/tenantId=0/time/eventKey；`sys_web_hook_log` 该 hook event_type `alert.triggered` status `0` status_code `200` payload 含 metric；
  7. 静默期内二次评估 `fired=false`，站内信与 WebHook 日志计数不增（无重复派发）；
  8. https 规则评估 `fired=true/metricValue>=1`：站内信日志 + WebHook 收到 `https_rejected_5m`；
  9. OTLP 规则：真实 worker 向未监听 18597 导出失败产生错误窗口计数，手动评估/调度触发（轮询至多 30s，兼容每分钟 `alertEvalTask` 抢占触发）后站内信 status `0` 且 WebHook 收到 `otlp_export_errors_5m`。

### 9.3 静态审计

- 结果见 `_logs/b648_static_audits.log`、`_logs/b648_config_parity_gate.log`：`perm_key_audit.py`、`openapi_route_audit.py`（366/462/409，欠账 93）、`view_reachability_scan.py`（151/151，孤儿 0 断链 0）、`metrics_doc_coverage.py`（新增后 48 族全覆盖）、`config_parity_scan.py --gate`（35/171/144/34，零漂移）、`helm_values_audit.py`（0 条反例）、`ts_export_audit.py`（89/89）全部通过；`helm_nginx_conf_render_check.py` 因本机 Docker daemon 不可用记录 UNRUN（本轮无 Nginx/Helm 改动）。
- 环境限制：原生集成 harness 需本机 Redis 6379，当前未运行记录 UNRUN（非代码断言失败）；按规则本轮只测变化/影响面，未执行全量测试。

### 9.4 文档门禁、守卫、graphify、悬挂审计与三仓收尾

- `python scripts/run-gates.py --only doc --log _logs/b648_gates_doc.log` 结果见该日志；11 项手工守卫（`md_table_guard.py`/`doc_heading_guard.py`/`eol_discipline.py`/`doc_entry_glue_scan.py --gate`/`doc_dup_guard.py --gate`/`doc_num_guard.py`/`n_claim_check.py`/`n_ref_check.py --gate`/`md_surface.py --consistency`/`doc_baseline_check.py --gate`/`doc_delta_guard.py`）日志 `_logs/b648_manual_guards.log`；`graphify update .` 日志 `_logs/b648_graphify.log`；提交前后 `python scripts/dangling_audit.py` 日志 `_logs/b648_dangling_pre.log`/`_logs/b648_dangling_post.log`；三仓提交与子模块指针一致性日志 `_logs/b648_git_*.log`。