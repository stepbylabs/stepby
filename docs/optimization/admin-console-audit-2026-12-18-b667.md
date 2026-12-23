# Stepby 后台管理全链路核查优化方案（2026-12-24 b667）

> 本轮性质：按推荐顺序继续推进 **P2「通知渠道生产化剩余项」最后一块闭环——把通知渠道失败 / WebHook 死信接入现有站内告警事件联动，形成“自动重试 → 死信 → 告警”闭环**。b659 已落地 SMTP STARTTLS/465 隐式 TLS 双模式、通知渠道 Prometheus 指标与 `stepby-notify` 告警规则，b661 已落地 WebHook 死信重放；本轮核查确认**站内告警规则引擎 `AlertMetric` 看不到任何通知渠道失败/死信信号**（Prometheus 规则只在外部监控栈生效，站内告警规则/站内信/`alert.triggered` 事件无法表达），导致消息重试耗尽与 WebHook 死信的终态失败不会触发任何站内告警。全部为真实实现，无占位/TODO/mock；不改数据库 schema/迁移/权限键/菜单/路由注册表，主库与 8080 零写入。
>
> P1 说明：P1「UNRUN 项 CI 化与运行态数据集刷新」依赖可登录测试账号（`STEPBY_TEST_USER`/`STEPBY_TEST_PASS`）、Playwright 浏览器模块与 `helm` 可执行文件，本机均不具备（只读探测：`stepby-vue/node_modules/playwright` 不存在、`helm` 不在 PATH、`STEPBY_TEST_USER` 未设置），按“不 mock、不改写历史证据”原则继续登记为未验证边界，因此本轮推进 P2 剩余闭环。

## 1. 现状复核、方案比较与同类检索

### 1.1 起点与现状取证

起点三仓 clean、stash 0：root `7e5257893bdc9629f5380e527d30f725e4294218`、stepby-axum `a4301fa7bbec585a8fdb0a33434a6c0722cf15d1`、stepby-vue `1c1e2d3346d3202ef3863bfe2528c1ea2b60b987`。

| 对象 | 旧实现（回码取证） | 缺口/结论 |
| --- | --- | --- |
| 站内告警规则指标白名单 | `sys_alert_service.rs::AlertMetric` 仅 11 项（`login_failed_5m`/`http_5xx_5m`/`job_failed_24h`/`online_users`/`cpu_usage`/`mem_usage`/`disk_usage`/`backup_failed_24h`/`https_rejected_5m`/`otlp_export_errors_5m`/`otlp_export_dropped_5m`） | **无任何通知渠道失败/死信/连续失败指标**：站内告警规则无法表达“死信告警”或“渠道持续失败告警”，`POST /monitor/alert` 会用 400 拒绝这些 metric |
| 通知渠道计量（b659） | `stepby_notify_channel_deliveries_total` / `_health` / `_consecutive_failures` / `_dead_letters_total` 四族 Prometheus 指标 + `notify_health`/`notify_deliveries`/`notify_dead_letters` 进程内计数；`record_notify_channel_delivery(_, false)` 与 `record_notify_channel_dead_letter` 单点记账 | 只有 Prometheus 族和累计 counter，**没有近期事件窗口**，无法被站内告警指标（300s 窗口）读取；`deploy/prometheus/rules.yml` 的 `stepby-notify` 规则只在外部监控栈生效，不产生站内信/`alert.triggered` 事件 |
| 告警事件联动（b648） | `evaluate_rule_detailed` → claim-fire → `notify()` 站内信/邮件 → `emit_alert_triggered` 派发平台 `alert.triggered` WebHook 事件 | 链路完整，但入口只有告警规则命中；没有指标可配 ⇒ 死信/持续失败不会进入这条链路 |
| 埋点覆盖面 | `record_notify_channel_delivery` 调用方：`mailer_service.rs`（email 两处：正常发送与 `Broken` 前置补记）、`sys_msg_service.rs::dispatch`（非 email 渠道）、`sys_web_hook_service.rs::record_webhook_outcome`（WebHook）；`record_notify_channel_dead_letter` 调用方：`sys_web_hook_service.rs` 两处（首次投递即死信 + 自动重试耗尽）、`sys_msg_service.rs`（消息重试达上限终态） | 埋点已在两个函数单点收敛 ⇒ 把近期事件窗口写进这两个函数即可自动覆盖 SMTP/短信/IM/WebHook 全部渠道，不需要各调用方逐个补记（否则必漏） |
| 前端与生成类型 | 告警规则页 `metricOptions` 11 项与中英文 `alert.metric.*` 11 条；`SysAlertRule.ts` 由 ts-rs 从实体注释生成 | 新增指标必须四处同步（后端 enum/`ALL`/`parse`/`as_str` + 前端下拉 + 双语 + 实体注释/生成类型），既有 `frontend_options_match_backend_allowlist` 形状锁把后端 `AlertMetric::ALL` 与前端 `metricOptions` 双向对账 |

### 1.2 方案比较与采用

| 编号 | 方案 | 比较与取舍 | 采用 |
| --- | --- | --- | --- |
| A | 死信点直接派发新 WebHook 事件（如 `notify.dead_letter`） | 需扩事件目录 seed（迁移 + initialize 19→20 与 LEGACY_KEYS 同步）；**递归/风暴风险**：订阅全部事件（`subscribed_events=NULL`）的 hook 自身投递失败→死信→再派发死信事件→再次投递同一失败的 hook……形成自我再生的事件风暴；且“连续失败”无法用单个死信事件表达 | 不采用 |
| B | 死信点直接调 `SysMsgService` 发站内通知/邮件 | 需要自建静默期、去重（claim-fire）、通知渠道/模板解析、事件载荷与失败兜底，等于在规则引擎外复制一套告警系统；多副本下还会重复通知 | 不采用 |
| C | 新增 3 项 `AlertMetric` 接入现有规则引擎：`notify_failed_5m`（5min 投递失败次数）、`notify_dead_letter_5m`（5min 死信/重试耗尽终态次数）、`notify_consecutive_failures`（全渠道最大连续失败次数）；近期事件窗口埋点收回 `record_notify_channel_delivery` / `record_notify_channel_dead_letter` 两个单点 | 复用现有规则引擎的评估、claim-fire CAS、静默期、站内信/邮件通知与 `alert.triggered` 事件；无需新表/迁移/权限/路由；失败埋点单点覆盖全部渠道；三项指标分别对应“量（失败次数）/ 终态（死信）/ 持续性（连续失败）”，与既有 Prometheus 族一一映射 | **采用** |
| D | 在 C 之上 seed 一条默认启用的死信告警规则 | 升级后默认行为变化（无人配置也突然发通知/事件），违反“默认值 = 现状（关闭态即安全态）”；若再做启动兜底还会把管理员删除的规则复活 | 不采用；改为在 `deploy/README.md` 给出推荐规则组合（含阈值与静默期），由管理员在「监控 → 告警规则」自建 |

### 1.3 横向同类检索与影响面（四维）

| 修复点 | 检索键 | 四维命中与逐点判定 | 影响面/验证 |
| --- | --- | --- | --- |
| 指标白名单四端同步 | `AlertMetric`、`metricOptions`、`alert.metric.`、`SysAlertRule.ts` | 同一判据：后端 `AlertMetric::{parse,as_str,ALL}` 与前端下拉/双语/实体注释/生成类型四端同步（`frontend_options_match_backend_allowlist` 双向对账锁）；同一入口：`POST /monitor/alert` 校验 + `metric_value` 计算；同一渲染分支：告警规则表单下拉选项与列表指标 label；共享工具：`AlertMetric::parse` 是唯一白名单来源 | 后端 `ALL` 11→14 项、`parse` 接受 3 个新名、`metric_value` 3 个新分支；前端 `metricOptions` 3 项 + 中英双语 3 条；`SysAlertRule.ts` 经 `export_ts` 重新生成（89 类型，仅注释两行变化） |
| 通知失败/死信窗口埋点 | `record_notify_channel_delivery`、`record_notify_channel_dead_letter`、`count_recent_event` | 同一判据：窗口写入收回两个单点函数内部，全部调用方（`mailer_service.rs` 2 处、`sys_msg_service.rs::dispatch`、`sys_web_hook_service.rs::record_webhook_outcome`；死信 3 处：WebHook 首次即死信/自动重试耗尽、消息重试终态）自动覆盖，逐一复核无漏；同一入口：成功不写失败窗口，失败/死信各写自己的常量键；同一渲染分支：无；共享工具：`recent_events` 环形窗口键为 `&'static str` 常量（每键 4096 上限），无业务值入键/入标签 | 失败窗口：`RECENT_EVENT_NOTIFY_FAILED="notify_channel_failed"`；死信窗口：`RECENT_EVENT_NOTIFY_DEAD_LETTER="notify_channel_dead_letter"`；未知渠道类型仍归一 `other` 计 Prometheus 族，窗口键不含渠道名 |
| 连续失败取数口径 | `notify_channel_consecutive_failures`、`notify_channel_max_consecutive_failures` | 同一判据：`notify_consecutive_failures` 指标取全渠道**最大值**（某渠道成功只归零自己），与单渠道 Prometheus gauge 同源同一 `notify_health` 状态表；同一入口：`metric_value` 唯一读出口；同一渲染分支：无；共享工具：复用既有 `NotifyChannelState.consecutive_failures`，不新增平行计数 | 全渠道最大连续失败 4 ≥ 3 在探针中真实触发；单测覆盖“email 成功归零后 max 仍由 sms=3 保持” |
| `count_recent_event` 共享工具调用方 | `RECENT_EVENT_`、`count_recent_event(` | 同一判据：既有 4 个窗口键（OTLP error/dropped、https rejected、备份未落行）与新 2 个键同走 `record_recent_event`/`count_recent_event`，`recent_events` 注释已列出全部 6 个键；同一入口：`sys_alert_service::metric_value` 各读各的常量（测试内形状锁钉住不得读错窗口）；同一渲染分支：`/metrics` 不输出窗口键，无泄漏；共享工具：窗口上限 4096/键、惰性清理过期项不变 | `b667_notify_failures_and_dead_letters_feed_recent_event_windows` 覆盖成功不计失败窗口、两键隔离、死信累计与窗口同步、max 连续失败跨渠道 |
| 实体注释 → 生成类型 | `SysAlertRule.ts`、`export_ts` | 同一判据：实体 `metric` 字段注释枚举 14 项；同一入口：`cargo run --bin export_ts` 重新导出 89 个类型；同一渲染分支：无；共享工具：ts-rs 导出链路 | `git diff` 显示 `SysAlertRule.ts` 仅注释追加 3 项，无类型形状变化 |

## 2. 本轮改动文件与实现

| 仓库 | 文件/分组 | 改动 |
| --- | --- | --- |
| axum | `src/observability/metrics.rs` | 新增 `RECENT_EVENT_NOTIFY_FAILED="notify_channel_failed"` 与 `RECENT_EVENT_NOTIFY_DEAD_LETTER="notify_channel_dead_letter"` 常量，`recent_events` 注释列出全部键；`record_notify_channel_delivery` 先释放写锁，失败时 `record_recent_event(RECENT_EVENT_NOTIFY_FAILED)`；`record_notify_channel_dead_letter` 写 `RECENT_EVENT_NOTIFY_DEAD_LETTER`；新增 `notify_channel_max_consecutive_failures()`（全渠道最大连续失败，成功归零由既有 `record_notify_channel_delivery` 负责）；单测 `b667_notify_failures_and_dead_letters_feed_recent_event_windows` |
| axum | `src/service/sys_alert_service.rs` | `AlertMetric` 追加 `NotifyFailed5m`/`NotifyDeadLetter5m`/`NotifyConsecutiveFailures`（`ALL: [Self; 14]`、`as_str` 返回 `notify_failed_5m`/`notify_dead_letter_5m`/`notify_consecutive_failures`）；`metric_value` 三个分支分别读 300s 失败窗口、300s 死信窗口、`notify_channel_max_consecutive_failures()`；`metric_value` 文档注释补三项口径；单测 `notify_alert_metrics_read_real_notify_failure_and_dead_letter_sources`（全局注册表增量断言 + 形状锁钉住读取常量/函数 + `AlertMetric::parse` 接受 3 名） |
| axum | `src/entity/sys_alert_rule.rs` | `metric` 字段注释枚举补齐 3 个新指标（ts-rs 生成源） |
| vue | `src/views/monitor/alert/index.vue`、`src/i18n/locales/zh-CN/monitor.ts`、`src/i18n/locales/en-US/monitor.ts`、`src/types/api/generated/SysAlertRule.ts` | `metricOptions` 追加 3 项；中英文 `alert.metric.notify_failed_5m` / `notify_dead_letter_5m` / `notify_consecutive_failures` 文案；重新导出生成类型 |
| root | `deploy/README.md` | 在「通知渠道健康与失败告警（b659）」下新增「站内告警规则联动（b667）」段：3 项指标读法、口径边界（重启清零、不含租户门禁跳过/未启用停重试）、推荐规则组合（死信 `notify_dead_letter_5m gt 0` 静默 30m；连续失败 `notify_consecutive_failures ge 3` 静默 10m；失败量 `notify_failed_5m gt 5` 静默 10m）、与 `stepby-notify` PromQL 规则互补关系 |
| root | `stepby-axum/scripts/verify_b667_notify_deadletter_alert_smoke.py`、`_logs/b667_probe_prep.py`（本地夹具） | 独立运行态探针（隔离 SQLite 快照 + `127.0.0.1:18094` + 本地 STARTTLS SMTP 桩 18032 + 本地 WebHook 收件桩 18096 + 本地 CA）；不写主库/8080 |
| root | `docs/optimization/admin-console-audit-2026-12-18-b667.md`、`docs/optimization/admin-console-audit-2026-12-18.md` §76、`CHANGELOG.md`、`stepby-axum/docs/testing-guide.md` | 本报告、主台账、变更日志与测试指南附录 |

## 3. 验证证据

- **后端定向单测**：`cargo test --lib --offline -- sys_alert_service::tests` **17 passed / 0 failed**（3674 filtered，`_logs/b667_alert_tests.log`）；`cargo test --lib --offline -- observability::metrics::tests` **14 passed / 0 failed**（3677 filtered，`_logs/b667_metrics_tests.log`）。其中 `frontend_options_match_backend_allowlist` 通过（后端 14 项与前端下拉/双语双向一致）、`b667_notify_failures_and_dead_letters_feed_recent_event_windows` 覆盖窗口/隔离/跨渠道 max、`notify_alert_metrics_read_real_notify_failure_and_dead_letter_sources` 覆盖三项 `metric_value` 真实数据源与读取形状锁。
- **运行态隔离探针**：`_logs/b667_probe_prep.py` 准备 `_logs/b667_probe_run`（主库只读快照 `data/stepby.db` → 隔离库、`captchaEnabled=false`、`[mail]` 指向 `127.0.0.1:18032` STARTTLS=true、`egress_tls custom_ca` 本地 CA、库侧平台 WebHook `b667_hook` 订阅 `alert.triggered`）；`python stepby-axum/scripts/verify_b667_notify_deadletter_alert_smoke.py` **36/36 PASS**（`_logs/b667_probe_run.log`、`_logs/b667_http_probe.json`）：
  - 真实 API 建 2 个消息渠道（`b667_email` email / `b667_site` site）、2 个模板（`b667_tpl` / `b667_alert`）、3 条告警规则（`notify_failed_5m gt 0`、`notify_dead_letter_5m gt 0`、`notify_consecutive_failures ge 3`，均挂站内信渠道 `b667_site` 与 `b667_alert` 模板），规则以 `code=200` 接受并精确落库；
  - 负向基线：无失败时 `notify_dead_letter_5m` / `notify_consecutive_failures` 评估 `metricValue=0, fired=false`；
  - 真实 STARTTLS SMTP 桩拒收 `fail-b667@example.com` 的 RCPT（550）→ `POST /system/msg/send` 落 `status='2', retry_count=0, max_retry_count=3` → `notify_failed_5m` 规则评估 `metricValue=1.0, fired=true` → 站内信 `b667_alert`（`to_addr=1, status='0'`）+ `alert.triggered` WebHook 签名 `sha256=`、负载 `ruleId/ruleName/metric=notify_failed_5m/value=1/notifyStatus=delivered/tenantId=0/time` + `sys_web_hook_log` 200/`status='0'`；
  - `POST /system/msg/log/retry/{id}` 连续 3 次（每次 SMTP 再拒收）→ `status='1', retry_count=3` 终态死信 → `notify_dead_letter_5m` 规则评估 `metricValue=1.0, fired=true` → 站内信 + `alert.triggered`（`metric=notify_dead_letter_5m, value=1`）；
  - 连续失败累积 4 次 → `notify_consecutive_failures` 规则评估 `metricValue=4.0, fired=true`（ge 3）→ 站内信 + `alert.triggered`（`metric=notify_consecutive_failures, value=4`）；
  - 静默期二次评估 `fired=false`（`规则处于静默期内（30 分钟），跳过本次通知`），站内信 3→3、该规则 WebHook post 1→1 无重复；3 条规则 `last_fired_at` 均写入；
  - `/metrics`：`stepby_notify_channel_deliveries_total{channel_type="email",outcome="failed"}=4`、`stepby_notify_channel_dead_letters_total{channel_type="email"}=1`、`stepby_notify_channel_consecutive_failures{channel_type="email"}=4`，且不含收件人邮箱、`b667_probe_secret`、`b667_hook`；SMTP 桩观测到明文 EHLO 宣告 STARTTLS → TLS 建连 → 加密阶段 RCPT；后端日志无 `panicked at`、无 `JWT_SECRET`。
- **前端定向测试与类型检查**：`npx vitest run src/views/monitor/alert/alertOptions.test.ts src/i18n/i18n-keys.test.ts src/i18n/locales/i18n.test.ts` **3 files / 58 tests passed**（`_logs/b667_vitest.log`）；`npm run typecheck`（`vue-tsc --noEmit`）**EXIT=0**（`_logs/b667_vitest.log`）。
- **类型导出/格式/静态/构建**：`cargo run --offline --bin export_ts` 完成 `89 个类型已全部导出`，`SysAlertRule.ts` 差异仅注释两行；`cargo fmt --all -- --check` **EXIT=0**；`cargo clippy --lib --tests --offline -- -D warnings` **EXIT=0**（`_logs/b667_clippy.log`）；`cargo build --bin stepby-axum` **EXIT=0**（`_logs/b667_build.log`）。

## 4. 影响面与边界

- **无 schema/迁移/权限键/菜单/路由注册表/OpenAPI 路由改动**；改动仅枚举值、metrics 单点埋点、实体/生成类型注释、前端选项与双语文案、部署读法文档与探针脚本。
- **进程内口径**：3 项新指标与既有 4 个窗口指标（b648）同口径——均为进程内窗口/计数，进程重启清零；多副本部署时各副本窗口独立，跨副本聚合口径以 `stepby_notify_channel_*` Prometheus 族与 `deploy/prometheus/rules.yml` 的 `stepby-notify` 组为准（两者互补，不重复记账：PromQL 面向外部监控栈，`AlertMetric` 面向站内告警规则/站内信/`alert.triggered`）。
- **死信口径**：`notify_dead_letter_5m` 与 `stepby_notify_channel_dead_letters_total` 同一埋点（WebHook 死信/重试耗尽 + 消息重试达上限 `status='1'`），不含租户门禁跳过或“未启用”停重试路径（与 b659 文档一致）。
- **默认不建规则**：不 seed 默认告警规则（默认值 = 现状），需管理员按 `deploy/README.md` 推荐组合在「监控 → 告警规则」自建；静默期复用规则 `silent_minutes` 语义，防止持续失败刷屏。
- **未验证边界**：P1 运行态 deep-e2e 数据集刷新（缺 `STEPBY_TEST_USER`/`STEPBY_TEST_PASS` 与 Playwright 模块、缺 `helm`）、GitHub 远端 CI 实际触发、真实外部 SMTP/IM/WebHook/Alertmanager 联调均未进行，不 mock、不改写历史证据。

## 5. 收尾门禁、悬挂审计与三仓提交

- **静态矩阵 39 节全部 EXIT=0**（`_logs/b667_run_static.ps1` → `_logs/b667_static_audits.log`）：OpenAPI 文档出口 488 / 声明 488 / 响应契约 488 / 运行面 path 412、无文档端点 0；metrics 54 族 / 未说明 0 条；link-audit GATE PASS（tables 69 / routes 495 / APIs 407 / pages 135，L1/L2=0）；view 152/152；db_state 71 表 CRIT 0 / WARN 1 / INFO 5；recovery_gap 阻断 0（文档级悬挂 49 已定性 49 / 未定性 0）；ts_export 89 声明 / 89 实出 / 89 前端库内 / 89 可比对正文；probe_path_audit、py_console_discipline 通过。
- **文档门禁与手工守卫**：`python scripts/run-gates.py --only doc --log _logs/b667_gates_doc.log` **PASS 7 / FAIL 0 / UNRUN 0**；11 项手工守卫 `_logs/b667_run_guards.ps1` 全部 EXIT=0（`_logs/b667_manual_guards.log`）。首轮暴露两处并当轮修复：`doc_heading_guard` R2 报 `testing-guide.md` 引用本报告 §5 但当时尚未写出该节（本批 §5 补齐后复跑通过）；`eol_discipline` 报主台账与本指南追加段落后文件为 mixed 行尾（按 `.gitattributes` 归一 LF 后复跑三仓 OK）。
- **Graphify 与悬挂审计**：`graphify update .` EXIT=0（`_logs/b667_graphify.log`：51515 nodes / 108322 edges / 1784 communities，产物不入库）；提交前 `python scripts/dangling_audit.py` EXIT=0（`_logs/b667_dangling_pre.log`：合计 20 枚与基线一致、无新增，stepby-vue archived 431 枚逐枚核对通过）；提交后首跑捕获 lint-staged 备份 `3153927d`（树哈希 `6f116c9` 与 HEAD `82c46fe2` 整树逐字符相同、diff 0 文件），已归档包装 `aec1ff87` 并入 `refs/archive/lint-staged-backups`（432 枚）并更新基线（`_logs/b667_dangling_update.log`），复跑 EXIT=0 无新增（`_logs/b667_dangling_post.log`）。
- **三仓提交**：stepby-axum `10d19f4c73253ed35d29ec90f709d8244de3c9f8`；stepby-vue `82c46fe29267807b5463ac77671042f2bedcdef7`；root 文档/脚本/子模块指针提交 `c56aa4be5388619b700e9e6dbbdfe1dc825aa0e9`（+ 收尾哈希记录补提交）。三仓 clean、stash 0、根仓 gitlink 与子仓 HEAD 一致。