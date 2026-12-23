# Stepby 后台管理全链路核查优化方案（2026-12-23 b662）

> 本轮性质：承接 b661 §7 的下一优先级 **P2「Alertmanager 入站 receiver / 告警通知路由模板」**——新增独立 `[alertmanager]` 配置段、公开 `POST /public/alertmanager/webhook`、Bearer 鉴权、单条可配路由模板（receiver/status/severity → channel_code + template_code）、SharedStore 去重、复用消息中心模板/渠道/投递/重试链、指标、seed 模板、运行态探针与文档门禁；同时把分散在 4 处实现/复制的常量时间比较收敛到 `utils::crypto::constant_time_eq`。全部为真实实现，无占位/TODO/mock；无 schema 迁移/新权限键/前端变更，主库与 8080 零写入。

## 1. 现状复核、方案比较与同类检索

### 1.1 起点复核与方案选择

b661 收尾后三仓 clean：root `ea25c48279bce54c0c9cfae4d73d95fa5c206ec2`、stepby-axum `fcc16b2f930198ccc2c3626f72b1cfd5d7c6eaef`、stepby-vue `5d2ea623b3ce4f36981071f59c94ab1b55dee7`。对 b661 §7 候选比较如下：

| 编号 | 候选 | 价值与改动面 | 取舍 |
| --- | --- | --- | --- |
| A | 独立 `[alertmanager]` 配置 + 公开 webhook + 单条路由模板 + SharedStore 去重 + 复用消息中心投递 | 补齐 Prometheus 告警到站内信/邮件/IM 的推送闭环；不改变既有告警规则引擎；配置/路由/指标/测试可离线与隔离全链路验证 | **采用**：真实缺口、边界清晰、可复用已有通知渠道与重试链 |
| B | 把 Alertmanager 告警注入既有 `sys_alert_rule` 规则引擎 | 规则引擎是指标阈值拉模式，与 webhook 推模式、指纹/静默/恢复语义不同，硬塞会制造伪指标规则 | 不采用：语义冲突、双份静默 |
| C | receiver 直连 SMTP/IM 协议 | 需要复制通知渠道配置、模板渲染、用户偏好、发送日志与重试实现 | 不采用：复制三套既有实现 |
| D | 自建 HMAC/mTLS 专用入站协议 | Alertmanager 原生 webhook 支持自定义 HTTP Header，部署层可终止 mTLS | 不采用：应用层不重复造证书/签名协议 |

### 1.2 缺口与修复设计

| 缺口/风险 | 根因与风险 | 方案比较与采用 | 落地 |
| --- | --- | --- | --- |
| 告警通知无入站入口 | `sys_alert_rule` 与外发 WebHook 均不能接收 Alertmanager 推送 | A 建立独立入站 receiver 并复用消息中心 vs B/C/D 见 §1.1；采用 A | 新增 `AlertmanagerService`、handler 与公开路由；关闭态 404、开启态 Bearer 鉴权 |
| 公开端点鉴权材料与比较散落 | SCIM/ak_sign/password/OAuth/download_share 各自复制 `constant_time_eq`，实现有漂移风险 | A 保留各自副本 vs B 抽到唯一 `utils::crypto::constant_time_eq`，Bearer 解析统一走 `common::bearer_auth`；采用 B | 新增 `common/bearer_auth.rs`，4 处删除本地副本并改为引用共享实现 |
| 重复推送导致重复消息 | Alertmanager 会重试同一告警；无去重会在 503 重试或重复投递时刷屏 | A 进程内 HashSet（多实例不共享、重启丢失）vs B SharedStore `set_nx_ex` 按 `receiver + fingerprint + status + channel + template` 的 SHA-256 去重，写失败 fail-closed 503；采用 B | `dedup_ttl_secs`（0 显式关闭），键不含 PII；仅发送日志落库失败时删键并 503，内部重试排队保留键防双投 |
| 投递失败后是否应答 200 | 消息中心失败时可能已落 `status='2'` 重试行（内部重试链兜底），也可能发送日志本身未落库（无重试载体） | A 一律 503（已排队者被 Alertmanager 重试双投）vs B 区分 `SendLogPersistFailed`（503）与已入重试队列（`queued` + 200 保留去重键）；采用 B | `sys_msg_service.rs` 新增 `SendLogPersistFailed` 包装保留 source；`sys_alert_service::recipient_for` 改 `pub(crate)` 复用收件人解析 |
| 告警字段为不可信外部输入 | annotations/labels 进入消息模板，若不转义会形成 HTML 注入/模板膨胀 | A 原样注入 vs B 全部 `html_escape` + 按字段截断（summary/description 1024、其余 256/128/64）；采用 B | `template_params` 统一 `bounded_escaped`；seed 模板 `alertmanager_alert` 另用既有模板引擎渲染 |
| 路由配置错误静默丢告警 | 模板/渠道停用或收件人不可用若返回 200 会让告警消失且无信号 | A 200 忽略 vs B 返回 503 `misconfigured` 并计数，让 Alertmanager 持续重试；采用 B | `resolve_route` 映射 `Misconfigured`，handler 503 统一错误体，指标 `misconfigured` |
| 关闭态端点可探测 | 关闭时先鉴权返回 401 会暴露端点存在性 | A 先鉴权 vs B `enabled=false` 先于鉴权返回 404 空 JSON；采用 B | handler 首行判定并实测关闭态带正确/错误 Bearer 均 404 |

### 1.3 横向同类检索与影响面

| 修复点 | 检索键 | 四维命中与处置 | 影响面/验证 |
| --- | --- | --- | --- |
| 常量时间比较收敛 | `constant_time_eq`、`token_hash`、`bearer_token_matches` | 同一判据：5 处常量时间比较全部收敛到 `utils::crypto::constant_time_eq`；同一入口：Bearer 解析统一走 `common::bearer_auth::bearer_token_matches`（空期望值/缺 Authorization/非 Bearer fail-closed）；同一渲染分支：无；共享工具：`download_share_service` 保留 `pub(crate) use` 兼容既有调用方路径 | `common::bearer_auth` 1 passed；`scim_handler.rs` 由 22 行本地实现减为共享调用；`docs/README` 记录新 helper |
| 入站 receiver 全链路 | `alertmanager`、`/public/alertmanager/webhook`、`alertmanager_alert` | 同一判据：配置校验 `validate_self`、payload 校验、路由匹配三层各自明确职责；同一入口：仅 `alertmanager_router` 注册公开 POST，`public.rs` merge；同一渲染分支：无前端；共享工具：模板渲染/渠道投递/消息重试链/SharedStore 去重/指标 `record_alertmanager_event` 全复用 | 6 条 alertmanager 单测 + 30/30 隔离 HTTP 探针；`docs::tests` 4 passed；`metrics_doc_coverage` 54 族通过；`config_parity_scan --gate` 通过 |
| 配置段与配置门禁 | `AlertmanagerConfig`、`ALERTMANAGER_*`、`config_schema.rs`、`config.toml.example` | 同一判据：`Settings` 默认值、环境变量覆盖、`validate_secrets` 启动校验、`config_schema` 已知路径、示例配置五处同键集；同一入口：`apply_env_overrides` 仅 `ALERTMANAGER_ENABLED` / `ALERTMANAGER_BEARER_TOKEN`；同一渲染分支：Debug 脱敏 `bearer_token`；共享工具：复用 `env_bool` | `settings::tests` 41 passed；`config_parity_scan --gate` EXIT=0（204 已知路径 / 1 开放前缀）；探针确认默认关闭、显式开启后鉴权生效 |
| Seed 模板与投递 | `ensure_msg_template_seeds`、`resolve_send_targets`、`send_resolved`、`recipient_for` | 同一判据：模板 seed 走既有幂等 seed 列表与 `site` 渠道；同一入口：`resolve_send_targets` + `recipient_for` + `send_resolved` 唯一投递链；同一渲染分支：无前端；共享工具：`SendLogPersistFailed` 仅作为无重试载体的语义标记，不改变 `send_resolved` 既有成功/重试分支 | 探针验证模板存在、站内信发送日志落库、HTML 转义、管理员收件人 `1`、无 `status='2'` 残留；`delivery_tail_has_exactly_one_implementation` 1 passed |
| OpenAPI/路由/指标/文档出口 | `alertmanager`、`public_alertmanager_routes`、`stepby_alertmanager_webhook_events_total` | 同一判据：`docs.rs` paths/schemas/tags 与 handler 注解一致；同一入口：路由唯一注册；同一渲染分支：无；共享工具：指标由 `MetricsRegistry` 统一 render；`deploy/README.md` 指标与能力矩阵同步 | OpenAPI 审计 482/482/411（无文档 0）；link-audit 69/494/407/135（L0/L1/L2=0，基线 routes 493→494）；指标文档门禁 54 族通过；`cargo clippy --lib --tests -D warnings` EXIT=0 |
| 前端/权限影响面 | `checkPermi`、`PROTECTED_ROUTES`、前端 API 目录 | 本批新增公开端点不挂管理端权限、无菜单/页面/历史数据回填；未改权限键与 `sys_menu` 种子 | stepby-vue 无 diff；permission 审计通过（`perm_key_audit` EXIT=0）；前端无需新增调用 |

## 2. 本轮改动文件与实现

| 仓库 | 文件 | 改动 |
| --- | --- | --- |
| stepby-axum | `src/utils/crypto.rs`、`src/common/bearer_auth.rs`、`src/common/mod.rs` | 新增共享 `constant_time_eq` 与 `bearer_token_matches`（`token_hash` + 常量时间比较，空期望/缺头/非 Bearer fail-closed，含单测） |
| stepby-axum | `src/handler/scim_handler.rs`、`src/middleware/ak_sign.rs`、`src/utils/password.rs`、`src/service/sys_oauth_service.rs`、`src/service/download_share_service.rs` | 删除本地 `constant_time_eq` 副本并引用共享实现；SCIM 改用 `bearer_token_matches` |
| stepby-axum | `src/config/settings.rs`、`config/config.toml.example`、`src/config/config_schema.rs` | 新增 `AlertmanagerConfig`/`AlertmanagerRouteConfig`/`AlertmanagerStatusFilter`（默认关、Bearer 脱敏 Debug、启动校验 token≥32 字节、max_alerts 1..=1000、dedup_ttl≤86400、route 字段非空/长度/status 合法）；环境变量 `ALERTMANAGER_ENABLED`/`ALERTMANAGER_BEARER_TOKEN`；示例配置与 schema 同步 |
| stepby-axum | `src/initialize/schema.rs` | 新增幂等 seed 模板 `alertmanager_alert`（site 渠道；subject/content 含 receiver/alert_name/status_label/severity/summary/description/fingerprint/starts_at/ends_at） |
| stepby-axum | `src/service/alertmanager_service.rs` | 新增 payload/alert DTO 与结果/错误枚举、payload 校验、路由匹配、指纹/去重键、HTML 转义模板参数、消息投递与失败区分；4 条单测 |
| stepby-axum | `src/handler/alertmanager_handler.rs` | 新增 `POST /public/alertmanager/webhook`：1 MiB 请求体上限（413）、关闭态 404 先于鉴权、Bearer 401、JSON/校验 400、misconfigured/storage 503、统一错误体；`utoipa::path` 注解 |
| stepby-axum | `src/router/alertmanager_router.rs`、`src/router/mod.rs`、`src/router/public.rs`、`src/handler/mod.rs`、`src/service/mod.rs` | 注册公开路由与限流中间件并 merge 到 public router；模块声明 |
| stepby-axum | `src/service/sys_alert_service.rs`、`src/service/sys_msg_service.rs` | `recipient_for` 改 `pub(crate)`；新增 `SendLogPersistFailed` 保留发送日志落库失败 source，供 receiver 区分 503 与已排队 |
| stepby-axum | `src/docs.rs`、`src/observability/metrics.rs` | OpenAPI path/schema/tag 登记；新增 `stepby_alertmanager_webhook_events_total{outcome}`（固定枚举 accepted/sent/duplicate/ignored/queued/send_failed/rejected/store_error/misconfigured/other）及单测 |
| root | `deploy/README.md`、`scripts/link-audit-baseline.json` | 指标说明与能力位矩阵新增 alertmanager 行；link 基线 routes 494 |
| root | 本报告、主台账 §71、`CHANGELOG.md`、`stepby-axum/docs/testing-guide.md` | 文档与测试口径 |

> 未改 schema/迁移/权限键/前端；仅新增 seed 模板（幂等）；公开路由纳入 link 基线。

## 3. 实体表 → 后端 → 前端与前端 → 实体表影响面复核

- 实体表：`sys_msg_template` 新增 seed `alertmanager_alert`（幂等 `ensure_msg_template_seeds`）；`sys_msg_channel` 的 `site` 渠道由既有 flow 种子提供；`sys_msg_send_log` 记录接收投递（`remark=operator=alertmanager`）；SharedStore 去重键 `alertmanager:dedup:<sha256>`。无迁移、无新表/列。
- 后端链路：公开路由（限流）→ handler（关闭态 404 / Bearer 401 / 体积 413 / JSON 400）→ `AlertmanagerService::process`（payload 校验 → 路由过滤 → SharedStore `set_nx_ex` 去重 → `resolve_send_targets` + `recipient_for` → `send_resolved`）→ 既有消息重试/发送日志链；失败分流 `SendLogPersistFailed`→503+删键 vs 已排队→200 `queued`+保留键；配置错误→503 `misconfigured`。
- 前端链路：本批无前端变更；公开端点仅由 Alertmanager 配置调用（Bearer header），不涉及菜单权限、固定路由或页面可达性。
- 中间层：配置 schema 对账（204/1）、`Settings::validate_secrets` 启动门禁、Debug 脱敏、OpenAPI 482/482/411 无文档 0、指标文档 54 族、link 基线 69/494/407/135、db_state 71 表 CRIT 0/WARN 1/INFO 5。

## 4. 十轮循环核查记录

| 轮次 | 方向 | 实际检查与发现 | 处置与结果 |
| --- | --- | --- | --- |
| R1 | 起点与候选比较 | 对比独立 receiver / 注入规则引擎 / 直连 SMTP/IM / 自建签名协议；确认规则引擎拉模式与告警推模式语义冲突 | 采用独立 receiver + 单路由模板 + 复用消息中心；取舍写入报告 §1 |
| R2 | 鉴权与关闭态 | 排查公开端点可探测性与常量时间比较副本；发现 4 处本地 `constant_time_eq` 副本与 SCIM 自带 Bearer 解析 | 抽共享 `constant_time_eq`/`bearer_token_matches`；关闭态先 404 再鉴权 |
| R3 | 配置/启动/安全 | 核对 Settings 默认值、Debug 脱敏、启动校验、env 覆盖、示例配置与 `config_schema` 五处 | `validate_self` 开启必须 token≥32 字节、边界范围钳制；`config_parity --gate` 首跑缺 9 键，重生成 schema 后通过 |
| R4 | payload 边界 | 检查空 alerts、非法 status、超量 alerts、labels/annotations 数量/长度、时间戳/fingerprint 长度、1 MiB 请求体 | 全部 400/413；探针逐项验证（空数组、非法 status、6>max_alerts=5、超 1 MiB） |
| R5 | 路由/去重 | 检查 receiver/status/severity 匹配、status 解析非法、无 fingerprint 稳定摘要、去重键维度与 TTL=0 关闭 | `AlertmanagerStatusFilter::parse` 严格解析；无指纹用排序后 labels 的 SHA-256；探针验证 receiver/severity/status 不匹配 ignored、重复 duplicates |
| R6 | 投递失败语义 | 核对 `send_resolved` 分支与 `SendLogPersistFailed`：已落 `status='2'` 重试与发送日志落库失败是两种不同结果 | 后者删去重键+503，前者 `queued`+保留键；探针验证停用模板 503 与恢复后成功 |
| R7 | 模板渲染与安全 | 检查 annotations/labels 进入模板的 XSS 与膨胀；seed 模板参数名与 `template_params` 对齐 | 全部 `html_escape` + 截断；探针验证 `<img>`/`<script>` 变为实体且参数渲染完整 |
| R8 | 指标/OpenAPI/文档 | 新增指标需有界标签、文档说明与 OpenAPI 登记；静态审计与 clippy | 指标固定枚举、`metrics_doc_coverage` 54 族通过、OpenAPI 482/482/411；`cargo fmt --check`/`clippy --lib --tests -D warnings` 修正测试 clippy 后均 EXIT=0 |
| R9 | 静态矩阵与基线 | 39 节静态审计首跑 link-audit 失败：新增 1 条公开路由使 routes 493→494 | 更新 `scripts/link-audit-baseline.json` 后 `link-audit --gate` EXIT=0（L0/L1/L2=0） |
| R10 | 隔离 HTTP 探针与收尾 | 独立 SQLite + 127.0.0.1:18098 两阶段（关闭态/开启态）真实 HTTP 探针 | **30/30 PASS**：关闭态 404、401、400、413、ignored、sent/duplicate、模板停用 503 与恢复、指标、OpenAPI、DB 发送日志/转义/去重键、token 不落日志、无 panic；主库与 8080 零写入 |

## 5. 验证结果汇总（真实输出）

| 验证项 | 命令/材料 | 结果 |
| --- | --- | --- |
| 后端定向单测 | `cargo test --lib --offline` 过滤 alertmanager / settings::tests / docs::tests / common::bearer_auth / `delivery_tail_has_exactly_one_implementation` / `alertmanager_webhook_metrics_use_bounded_outcomes` | 去重后 **54 passed / 0 failed**（alertmanager 6、settings 41、docs 4、bearer_auth 1、sys_msg 形状锁 1、metrics 1）；`_logs/b662_backend_targeted.log` |
| 格式/静态检查/构建 | `cargo fmt --all -- --check`、`cargo clippy --lib --tests --offline -- -D warnings`、`cargo build --offline` | **均 EXIT=0**；日志 `_logs/b662_fmt_check.log`/`b662_clippy.log`/`b662_build.log` |
| 隔离 HTTP 运行态探针 | `_logs/b662_probe_prep.py` + `_logs/b662_probe.py`（独立 SQLite + 127.0.0.1:18098 两阶段：关闭态/开启态） | **30/30 PASS**（`_logs/b662_http_probe.json`/`b662_probe_out.txt`）：关闭态正确/错误 Bearer 均 404 空 JSON；OpenAPI path+schema 且无悬空 ref；缺/错 Bearer 401、非法 JSON/空 alerts/非法 status/超量 400、超 1 MiB 413；receiver/severity/status 不匹配均 ignored；首条 sent=1、重复 duplicates=1 且不新增发送日志、不同指纹 sent=1；停用模板 503、恢复后 sent=1；指标暴露 sent/duplicate/ignored 且不含 payload 标签；DB seed 模板存在、3 条发送日志（含站内管理员 `1`、status='0'、remark operator=alertmanager）、HTML 实体化、参数渲染、SharedStore 去重键≥3、无 status='2' 残留；Bearer token 未进入 backend.log、无 panic；探针使用 ignored `_logs/b662_probe_run` 隔离副本，主库与 8080 零写入 |
| 静态审计矩阵 | `_logs/b662_run_static.ps1` | **39 节全部 EXIT=0**（首跑 link-audit 因 routes 493→494 失败，刷新基线后复跑通过；OpenAPI 482/482/411 无文档 0、link 69/494/407/135 L0/L1/L2=0、view 152/152、metrics 54 族/59 token、db_state 71 表 CRIT 0/WARN 1/INFO 5、recovery_gap 未定性 0、config_parity 204/1） |
| 文档门禁 | `python scripts/run-gates.py --only doc --log _logs/b662_gates_doc.log` | **PASS 7 / FAIL 0 / UNRUN 0**（最终复跑 11s，EXIT=0；首跑因 `deploy/README.md` 与报告/台账表格内字面竖线，`md_table_guard` 失败，修正转义后七道门禁全过） |
| 手工守卫 | `_logs/b662_run_guards.ps1` | **11 项全部 EXIT=0**（`_logs/b662_manual_guards.log`） |
| Graphify | `graphify update .` | **EXIT=0**（`_logs/b662_graphify.log`：51267 nodes / 107707 edges / 1815 communities，产物不入库） |
| 悬挂提交审计 | `python scripts/dangling_audit.py` | 提交前 **EXIT=0**（合计 20 枚与基线一致无新增、archived 430 枚逐枚核对通过，`_logs/b662_dangling_pre.log`）；提交后见 §6 |
| UNRUN 边界 | 依赖本机 Redis 的集成测试套件（127.0.0.1:6379 不可达）与真实 Alertmanager 实例/外部 SMTP/IM 服务未运行 | 不 mock、不宣称通过；仅报告离线单测、独立 HTTP 探针与静态审计实测 |

## 6. 收尾校验与提交

- 文档门禁：`python scripts/run-gates.py --only doc --log _logs/b662_gates_doc.log` **PASS 7 / FAIL 0 / UNRUN 0**（最终 11s，EXIT=0；首跑因 Markdown 表格单元格字面 `|` 被 `md_table_guard` 拦下 3 处，修正为等价文字后复跑通过）。
- 11 项手工守卫：`_logs/b662_run_guards.ps1` **全部 EXIT=0**（`_logs/b662_manual_guards.log`）。
- 静态矩阵：`_logs/b662_run_static.ps1` **39 节全部 EXIT=0**（`_logs/b662_static_audits.log`：OpenAPI 482/482/411、link 69/494/407/135 L0/L1/L2=0、view 152/152、metrics 54 族/59 token、db_state 71 表 CRIT 0/WARN 1/INFO 5、recovery_gap 未定性 0）。
- Graphify：`graphify update .` **EXIT=0**（`_logs/b662_graphify.log`：51267 nodes / 107707 edges / 1815 communities，产物不入库）。
- 悬挂审计：提交前 **EXIT=0**（20 枚与基线一致无新增、archived 430 枚核对通过，`_logs/b662_dangling_pre.log`）；提交后 **EXIT=0**（合计 20 枚、无新增，`_logs/b662_dangling_post.log`）。
- 三仓提交：stepby-axum **`4bd8b1dc2e6ae8b71a4c962b6ae34ad5c03b5f37`**（24 files）；stepby-vue 保持 `5d2ea623b3ce4f36981071f59c94ab1b5c55dee7`（无 diff）；root 文档提交 **`aaab1d711581ed9e5c133b9f1244eaee826d8bda`** + 本收尾记录补提交（最终 HEAD 见 `_logs/b662_git_verify.log`）。三仓 worktree clean、stash 为空，root `git ls-tree HEAD stepby-axum` / `stepby-vue` 与子仓 HEAD 一致。

## 7. 结论与后续优先级建议

本轮完成 b661 §7 的 P2「Alertmanager 入站 receiver / 告警通知路由模板」：新增独立 `[alertmanager]` 配置段（默认关闭、Bearer 启动校验、Debug 脱敏、示例与 schema 对账）、公开 `POST /public/alertmanager/webhook`（关闭态 404、Bearer 常量时间鉴权、1 MiB 体积上限、payload 边界校验）、单条可配路由模板（receiver/status/severity）、SharedStore `set_nx_ex` 去重、HTML 转义模板参数、复用消息中心模板/渠道/重试链、`SendLogPersistFailed` 失败分流、固定枚举指标、幂等 seed 模板 `alertmanager_alert`、OpenAPI/文档/静态门禁与 30/30 隔离 HTTP 探针；并横向收敛 5 处常量时间比较为唯一共享实现。无 schema 迁移/新权限键/前端变更，主库与 8080 零写入。

下一批优先级建议：

1. **P1：运行态与 UNRUN 项 CI 化**——具备 Docker/Redis/Helm/浏览器与 `STEPBY_TEST_USER` 的环境刷新全量 deep-e2e 数据集并运行 UNRUN 门禁；不 mock。
2. **P2：Alertmanager 路由模板增强**——多路由规则（按 receiver/severity 映射不同渠道/模板）与静默/分组汇总（需产品口径，建议作为独立批次设计）。
3. **P2：OpenAPI 质量二期**——将 `serde_json::Value` 响应逐步收敛为具名 VO，补充权限/租户元数据与生成式客户端契约测试。
4. **P3：通知渠道真实外部验证**——真实 SMTP 商与第三方 WebHook/Alertmanager 实例联调（需外部环境与凭据，不以 mock 替代）。