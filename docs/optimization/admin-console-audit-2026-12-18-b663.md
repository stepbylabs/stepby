# Stepby 后台管理全链路核查优化方案（2026-12-23 b663）

> 本轮性质：承接 b662 §7 的 **P2「Alertmanager 路由模板增强」**——将单条路由升级为有序多路由规则（`[[alertmanager.routes]]`，按 receiver/status/severity/alertname 映射不同模板/渠道），兼容单条 legacy `[alertmanager.route]`，命中路由解析失败 fail-closed 且不回溯改道；补齐恢复通知 seed 模板 `alertmanager_recovered`、示例配置/schema 对账、单测/隔离 HTTP 探针/静态门禁与三仓交付。全部为真实实现，无占位/TODO/mock；无 schema 迁移/新权限键/前端变更，主库与 8080 零写入。

## 1. 现状复核、方案比较与同类检索

### 1.1 起点复核与方案选择

b662 收尾后三仓 clean：root `aa999db61d1e641900fe974fa62463b934384a62`、stepby-axum `4bd8b1dc2e6ae8b71a4c962b6ae34ad5c03b5f37`、stepby-vue `5d2ea623b3ce4f36981071f59c94ab1b5c55dee7`。b662 的单条 `[alertmanager.route]` 只能把一个 receiver 映射到一个固定模板，无法让同一 receiver 的 firing/resolved 或不同 severity/alertname 分流到不同模板；对 b662 §7 路由增强候选比较如下：

| 编号 | 候选 | 价值与改动面 | 取舍 |
| --- | --- | --- | --- |
| A | 有序 `[[alertmanager.routes]]` 多路由（首条命中）+ 保留 legacy `[alertmanager.route]` 回落 | 直接补齐按 receiver/status/severity/alertname 映射不同渠道/模板能力；保持旧配置零破坏；配置/schema/单测/探针可离线闭环 | **采用**：语义与 Alertmanager 路由直觉一致，顺序明确，可与既有消息中心模板/投递链复用 |
| B | 以路由名为 key 的 map 配置 | 无声明顺序语义（首条命中不可控），与 `config_parity_scan.py` 的 `Vec<T>` 叶子键及模板行结构不兼容 | 不采用：顺序语义缺失且配置门禁需额外特例 |
| C | 注入既有 `sys_alert_rule` 告警规则引擎 | 规则引擎为指标阈值拉模式，与 Alertmanager 推模式、fingerprint/恢复语义冲突；b662 已否决 | 不采用：语义错配，避免双份静默/双份恢复 |
| D | 应用层实现静默与分组汇总 | 静默/分组是 Alertmanager 原生职责（silence、group_by、group_wait/interval），应用层重复实现无权威状态且需产品口径 | 本轮不纳入：由 Alertmanager 原生承担；若未来需站内聚合视图另立批次设计，不构成多路由缺口 |

### 1.2 缺口与修复设计

| 缺口/风险 | 根因与风险 | 方案比较与采用 | 落地 |
| --- | --- | --- | --- |
| 单条路由无法分流 | 同一 receiver 的 firing/resolved、不同 severity/alertname 全部落同一模板，运营无法区分告警与恢复 | A 有序多路由首条命中 + legacy 回落 vs B 无序 map；采用 A | `AlertmanagerConfig.routes: Vec<AlertmanagerRouteConfig>`，`effective_routes()` 在 routes 非空时返回声明顺序列表、为空返回单条 `route` |
| 路由匹配维度不足 | 仅有 receiver/status/severity，无法按告警名分流 | A 增加 `alertname` 精确/通配过滤（默认 `*`）vs B 把 alertname 塞进 severity 或模板参数；采用 A | 新字段 `alertname`（默认 `*`，≤128 字符）；`route_matches` 依次校验 receiver、status、severity、alertname；severity 保持忽略大小写 |
| 配置拼错静默失效 | 多路由逐条校验遗漏或坏 status 被运行期跳过，会产生 503 或静默丢告警 | A 启动校验逐条 active 路由 + 运行期解析失败整体 503 vs B 运行期跳过坏路由；采用 A（fail-closed） | `validate_self` 限制 ≤`ALERTMANAGER_MAX_ROUTES`（32），逐条校验 `alertmanager.routes[i]`；`effective_routes_with_filters()` 任一条 status 非法返回 None，process 计 `misconfigured` 并 503 |
| 命中路由错误被后续通配路由掩盖 | 模板/渠道/收件人不可用时若继续试后面路由，会把告警静默改道到非预期模板或接收人 | A 命中路由解析失败直接 503 并让 Alertmanager 重试 vs B 回溯下一条路由；采用 A | `resolved: Vec<Option<ResolvedRoute>>` 按路由下标缓存；命中路由 `resolve_route` 失败返回 `Misconfigured`，不尝试后续路由 |
| 恢复通知缺少模板 | 仅 seed `alertmanager_alert`，resolved 告警无专用恢复文案 | A 新增幂等 seed `alertmanager_recovered`（site）vs B 复用告警模板靠参数区分；采用 A | `ensure_msg_template_seeds` 追加 `alertmanager_recovered`，含 status_label/恢复时间等信息；探针验证主题 `[已恢复]` 与恢复正文 |
| 配置出口漂移 | 新键 `routes`、`alertname` 未进示例/schema 会导致运行时“拼错键”或配置门禁漂移 | 五处同键集：Settings 结构体、默认值、`validate_self`、`config_schema.rs`、`config.toml.example`；`config_schema.rs` 由 `--emit-schema` 生成 | `config_parity_scan.py --gate` EXIT=0（206 已知路径 / 1 开放前缀）；模板 `routes = []` 生效行 + `[[alertmanager.routes]]` 示例 |
| 去重键与路由模板耦合 | 多路由后若去重键不含路由目标，同一指纹在不同路由/模板下会被误判重复 | 维持 `sha256(receiver、fingerprint、status、channel、template)` 维度（既有 b662 判据），按命中路由的 channel/template 解析后生成 | 探针验证 mixed batch 两模板各落一条、重复键跳过、去重键数量随路由目标增加 |

### 1.3 横向同类检索与影响面

| 修复点 | 检索键 | 四维命中与处置 | 影响面/验证 |
| --- | --- | --- | --- |
| 多路由配置结构 | `AlertmanagerConfig`、`AlertmanagerRouteConfig`、`effective_routes`、`route_status_filter`、`routes` | 同一判据：配置默认值/反序列化/启动校验/schema/示例五处同键集；同一入口：仅 `Settings.alertmanager` 消费；同一渲染分支：Debug 脱敏 token 且不输出 bearer_token；共享工具：无新增解析器，沿用 `AlertmanagerStatusFilter::parse` 单一事实源 | `settings::tests` 42 passed（含 TOML `[[routes]]` 解析、缺省字段默认、逐条失败文案、超 32 条、legacy 回落、routes 非空忽略坏 legacy）；`config_paths::tests` 11 passed；`config_parity --gate` 206/1 |
| 路由匹配与首条命中 | `matching_route_index`、`route_matches`、`AlertmanagerRouteConfig.alertname` | 同一判据：receiver/status/severity/alertname 集中在单一 `route_matches`；同一入口：仅 `AlertmanagerService::process` 调用；同一渲染分支：无前端；共享工具：`effective_routes_with_filters` 为唯一解析入口，`route_status_filter` 仅兼容旧调用取首条 | `alertmanager` 8 passed（首条命中、alertname 不匹配回落/无命中、坏 status、legacy 回落、>32 拒绝）；探针 27/27 |
| 路由级解析与失败语义 | `resolve_route`、`ResolvedRoute`、`Misconfigured`、`resolved[` | 同一判据：命中路由自身 template/channel 参与 `resolve_send_targets`；同一入口：`process` 唯一解析点；同一渲染分支：无；共享工具：沿用 `resolve_send_targets` + `send_resolved` + `SendLogPersistFailed`，未复制投递尾 | 探针验证 route0 `alertmanager_alert`、route1 `alertmanager_recovered`、route3 通配、模板停用 503 不回退、恢复后成功；b662 形状锁 1 passed 仍绿 |
| seed 模板与发送日志 | `ensure_msg_template_seeds`、`alertmanager_alert`、`alertmanager_recovered`、`sys_msg_send_log` | 同一判据：seed 列表唯一入口、site 渠道、模板参数名与 `template_params` 对齐；同一入口：`resolve_send_targets` 唯一模板解析；同一渲染分支：无前端；共享工具：`send_resolved` 唯一投递尾 | 探针验证两 seed 存在、6 条发送日志（alert/recovered 交替预期）status='0' 且 remark operator=alertmanager、主题/正文匹配；`delivery_tail_has_exactly_one_implementation` 1 passed |
| OpenAPI/指标/链接出口 | `alertmanager_webhook`、`stepby_alertmanager_webhook_events_total`、`scripts/link-audit-baseline.json` | 同一判据：OpenAPI 文档出口与运行路由对账；同一入口：无新增路由；同一渲染分支：无；共享工具：指标固定枚举口径不变 | OpenAPI 482/482/411 无文档 0；link 69/494/407/135 L0/L1/L2=0；metrics 54 族/59 token 通过 |
| 前端/权限/租户影响面 | `checkPermi`、`PROTECTED_ROUTES`、`sys_menu`、`sys_msg_template` | 本批无新增公开/管理路由与权限键，公开 webhook 仍走 b662 限流与 Bearer 鉴权；无菜单/页面/前端调用变化；多路由配置不含租户 ID，投递仍走既有消息中心与租户边界 | stepby-vue 无 diff；permission 审计通过；db_state 71 表 CRIT 0/WARN 1/INFO 5；主库零写入 |

## 2. 本轮改动文件与实现

| 仓库 | 文件 | 改动 |
| --- | --- | --- |
| stepby-axum | `src/config/settings.rs` | 新增 `ALERTMANAGER_MAX_ROUTES: usize = 32`；`AlertmanagerRouteConfig` 增加 `alertname`（默认 `*`）；`AlertmanagerConfig` 增加 `routes: Vec<AlertmanagerRouteConfig>`；新增 `effective_routes`/`effective_routes_with_filters`，保留 `route_status_filter` 兼容；`validate_self` 逐条校验 active 路由并拒绝超 32 条；Debug 增加 routes；新增 `alertmanager_multi_routes_parse_validate_and_fallback` 单测 |
| stepby-axum | `src/service/alertmanager_service.rs` | `process` 改为多路由首条命中 + `Vec<Option<ResolvedRoute>>` 按路由下标缓存；`resolve_route(&route)` 使用命中路由模板/渠道；新增 `matching_route_index`、`route_matches` alertname 过滤；命中路由解析失败 503 不回退；单测更新为 8 条（含 `multi_route_first_match_and_legacy_fallback`） |
| stepby-axum | `src/initialize/schema.rs` | seed 追加幂等 `alertmanager_recovered`（site，主题 `[{{status_label}}] {{alert_name}} ({{severity}})`，正文含恢复信息与恢复=ends_at），更新 seed 文档注释 |
| stepby-axum | `config/config.toml.example` | Alertmanager 段补充多路由语义、`[[alertmanager.routes]]` 示例、`routes = []` 生效行与 `[alertmanager.route] alertname = "*"` |
| stepby-axum | `src/config/config_schema.rs` | 由 `python scripts/config_parity_scan.py --emit-schema` 重新生成，包含 `alertmanager.routes` 与 `alertmanager.route.alertname` |
| root | `deploy/README.md` | 能力矩阵 alertmanager 行升级为 b662/b663 多路由、恢复 seed 与 fail-closed 口径；指标说明同步多路由；link 基线无新增路由保持 494（未改 `scripts/link-audit-baseline.json`） |
| root | 本报告、主台账 §72、`CHANGELOG.md`、`stepby-axum/docs/testing-guide.md` | 文档与测试口径同步 |

> 未改 schema/迁移/权限键/前端；仅新增 seed 模板（幂等）；无新增公开路由（`POST /public/alertmanager/webhook` 沿用 b662 注册）。

## 3. 实体表 → 后端 → 前端与前端 → 实体表影响面复核

- 实体表：`sys_msg_template` 新增 seed `alertmanager_recovered`（幂等 `ensure_msg_template_seeds`，与 `alertmanager_alert` 并存）；`sys_msg_channel` 的 site 渠道不变；`sys_msg_send_log` 记录多路由投递（remark=operator=alertmanager）；SharedStore 去重键 `alertmanager:dedup:<sha256>` 按路由目标/状态生成；无新表/列/迁移。
- 后端链路：启动 `Settings::validate_self` 逐条校验 active 路由（坏 status/空字段/超 32 条拒绝启动）→ 公开路由（限流、关闭态 404、Bearer）→ `AlertmanagerService::process`（payload 校验 → `effective_routes_with_filters` 解析 → `matching_route_index` 首条命中 → 按路由下标解析模板/渠道/收件人 → `set_nx_ex` 去重 → `send_resolved`）→ 既有消息模板渲染/发送日志/重试链；命中路由解析失败 503 `misconfigured` 且不回溯。
- 前端链路：无前端变更；公开端点由 Alertmanager 侧配置 Bearer 调用；无菜单/权限/固定路由变化；stepby-vue 无 diff。
- 中间层：配置 schema 对账 206/1、Debug token 脱敏、OpenAPI 482/482/411 无文档 0、link 69/494/407/135、db_state 71 表 CRIT 0/WARN 1/INFO 5、metrics 54/59。

## 4. 十轮循环核查记录

| 轮次 | 方向 | 实际检查与发现 | 处置与结果 |
| --- | --- | --- | --- |
| R1 | 候选与语义 | 对比有序多路由、路由名 map、告警规则引擎、应用层静默/分组；确认 map 无顺序语义、规则引擎拉推冲突、静默/分组属 Alertmanager 原生 | 采用有序 `[[alertmanager.routes]]` + legacy 回落；静默/分组明确不重复实现并写入 §1.1 |
| R2 | 配置结构与反序列化 | 检查 TOML `[[routes]]` 数组表、缺省字段默认、`routes` 空回落 legacy、routes 非空忽略 legacy 单条；发现 clippy `field_reassign_with_default` 告警 | 增加 `alertmanager_multi_routes_parse_validate_and_fallback` 覆盖解析/缺省/失败文案/>32/回落；将测试初始化改为结构体更新语法，clippy 转 EXIT=0 |
| R3 | 路由匹配与顺序 | 检查 receiver/status/severity/alertname 四维匹配与首条命中；确认 severity 忽略大小写、alertname 精确/通配、receiver 精确/通配、status 严格解析 | `matching_route_index` 按声明顺序 `position`；单测验证重叠路由首条命中、无 catch-all 返回 None、坏 status 整体 None |
| R4 | 路由级解析与 fail-closed | 检查单条 legacy 路径与多路由模板/渠道选择；发现必须按命中路由而非全局 `route` 解析 | `resolve_route(&route)` 使用传入路由；`resolved` 按路由下标缓存；命中失败 503 不尝试后续路由；探针模板停用 503 后恢复成功 |
| R5 | 同批多告警与去重 | 检查同一 payload 内不同告警命中不同路由时模板/去重是否正确 | 探针 mixed batch 3 告警得到 sent=2 ignored=1，发送日志分别落 `alertmanager_alert` 与 `alertmanager_recovered`；重复指纹仅 skipped 不新增日志 |
| R6 | seed 模板与渲染 | 检查 `alertmanager_recovered` 幂等 seed、site 渠道、参数名与 `template_params` 对齐；检查恢复主题/正文/HTML 转义 | seed 列表追加模板；探针验证模板表存在、主题 `[已恢复] HighErrorRate (critical)`、正文含“Alertmanager 恢复通知” |
| R7 | 配置出口/示例/schema | 检查 `routes` 为 `Vec<T>` 时配置门禁的叶子键语义与模板生效行；schema 重新生成是否漂移 | 模板增加 `routes = []` 生效行与 `[[alertmanager.routes]]` 示例；`--emit-schema` 生成后 `--gate` 206/1 EXIT=0；`config_paths::tests` 11 passed |
| R8 | 静态检查/构建/定向测试 | `cargo fmt --check`、`cargo clippy --lib --tests --offline -- -D warnings`、`cargo build --offline`；定向 alertmanager/settings/config_paths/docs/bearer/形状锁/指标测试 | 首跑 clippy 因测试 `field_reassign_with_default` 红，修复后 fmt/clippy/build 全 EXIT=0；去重后 **68 passed / 0 failed** |
| R9 | 隔离运行态探针与回归 | 独立 SQLite + 127.0.0.1:18099 配置 4 条有序路由，覆盖首条命中、恢复模板、通配 receiver、不匹配 ignored、混合批次、模板停用 503 不回退、指标/日志无 token；同时复跑 b662 legacy 探针 | b663 探针 **27/27 PASS**（`_logs/b663_http_probe.json`）；b662 回归 **30/30 PASS**（`_logs/b663_b662_regression.log`）；主库与 8080 零写入 |
| R10 | 静态矩阵/文档/收尾 | 静态矩阵 39 节、文档门禁、手工守卫、Graphify、悬挂审计与三仓 Git；检查基线是否需要刷新 | 静态矩阵 39 节全部 EXIT=0；文档/守卫/Graphify/悬挂与三仓提交结果见 §6 |

## 5. 验证结果汇总（真实输出）

| 验证项 | 命令/材料 | 结果 |
| --- | --- | --- |
| 后端定向单测 | `cargo test --lib --offline` 过滤 alertmanager / settings::tests / config::config_paths::tests / docs::tests / common::bearer_auth::tests / `delivery_tail_has_exactly_one_implementation` / `alertmanager_webhook_metrics_use_bounded_outcomes` | 去重后 **68 passed / 0 failed**（alertmanager 8、settings 42、config_paths 11、docs 4、bearer_auth 1、sys_msg 形状锁 1、metrics 1）；日志 `_logs/b663_alertmanager_test.log`、`b663_settings_test.log`、`b663_config_paths_test.log`、`b663_docs_test.log`、`b663_bearer_test.log`、`b663_shape_lock.log`、`b663_metrics_test.log` |
| 格式/静态检查/构建 | `cargo fmt --all -- --check`、`cargo clippy --lib --tests --offline -- -D warnings`、`cargo build --offline` | **均 EXIT=0**；日志 `_logs/b663_fmt_check.log`、`b663_clippy.log`、`b663_build.log` |
| 隔离 HTTP 运行态探针 | `_logs/b663_probe_prep.py` + `_logs/b663_probe.py`（独立 SQLite + 127.0.0.1:18099，4 条有序路由） | **27/27 PASS**（`_logs/b663_http_probe.json`）：OpenAPI path、seed 两模板、首条命中 route0 用 `alertmanager_alert`、重复去重不新增日志、resolved 用 `alertmanager_recovered`、receiver=other 通配、alertname/severity/receiver 不匹配 ignored、mixed batch 逐告警路由、命中模板停用 503 不回退、恢复后 sent=1、指标固定 outcome 且无 payload 标签、6 条发送日志模板/主题/正文正确、去重键≥6、token 不落日志、无 panic |
| b662 legacy 回归 | `_logs/b662_probe_prep.py` + `_logs/b662_probe.py`（127.0.0.1:18098 单条 `[alertmanager.route]`） | **30/30 PASS**（`_logs/b663_b662_regression.log`）：旧配置零破坏 |
| 静态审计矩阵 | `_logs/b663_run_static.ps1` | **39 节全部 EXIT=0**：config_parity 206 已知路径 / 1 开放前缀；OpenAPI 482/482/411 无文档 0；link 69/494/407/135 L0/L1/L2=0；view 152/152；metrics 54 族/59 token；db_state 71 表 CRIT 0/WARN 1/INFO 5；recovery_gap 未定性 0 |
| 文档门禁 | `python scripts/run-gates.py --only doc --log _logs/b663_gates_doc.log` | 结果见 §6 |
| 手工守卫 | `_logs/b663_run_guards.ps1` | 结果见 §6 |
| Graphify | `graphify update .` | 结果见 §6 |
| 悬挂提交审计 | `python scripts/dangling_audit.py` | 结果见 §6 |
| UNRUN 边界 | 依赖本机 Redis 的集成测试套件（127.0.0.1:6379 不可达）、真实 Alertmanager 实例与外部 SMTP/IM 服务未运行 | 不 mock、不宣称通过；仅报告离线单测、独立 HTTP 探针与静态审计实测 |

## 6. 收尾校验与提交

- 文档门禁：`python scripts/run-gates.py --only doc --log _logs/b663_gates_doc.log` **PASS 7 / FAIL 0 / UNRUN 0**（EXIT=0，`docgate`/`dupdoc`/`docdeltasynth`/`docdelta`/`metricsdoc`/`docnumsynth`/`docnum` 全绿）。
- 11 项手工守卫：`_logs/b663_run_guards.ps1`（`md_table_guard`、`doc_heading_guard`、`eol_discipline`、`doc_entry_glue_scan --gate`、`doc_dup_guard --gate`、`doc_num_guard`、`n_claim_check`、`n_ref_check --gate`、`md_surface --consistency`、`doc_baseline_check --gate`、`doc_delta_guard`）**全部 EXIT=0**（`_logs/b663_manual_guards.log`）。首跑 `eol_discipline` 报主台账混用 LF/CRLF（追加章节时引入），按 `.gitattributes` 归一为 LF 后复跑全绿。
- Graphify：`graphify update .` **EXIT=0**（`_logs/b663_graphify.log`：51296 nodes / 107750 edges / 1775 communities，产物不入库）。
- 悬挂审计：提交前 `python scripts/dangling_audit.py` **EXIT=0**（`_logs/b663_dangling_pre.log`：合计 20 枚与基线一致无新增，stepby-vue archived 430 枚逐枚核对通过）。
- 三仓提交：stepby-axum **`aaeb8749b2d6f18159613f25e1c00947fee04910`**（6 files）；stepby-vue 保持 `5d2ea623b3ce4f36981071f59c94ab1b5c55dee7`（无 diff）；root 文档提交 **`8da9e94e79449ab675b450906af9a71255f6f475`**（本报告、主台账 §72、`CHANGELOG.md`、`deploy/README.md`、`stepby-axum` gitlink；link 基线未变保持 494） + 收尾记录补提交；三仓 clean、stash 为空，根仓 gitlink 与子仓 HEAD 一致（最终 HEAD 与完整核验见 `_logs/b663_git_verify.log`）。

## 7. 结论与后续优先级建议

本轮完成 b662 §7 的 P2「Alertmanager 路由模板增强」：有序多路由 `[[alertmanager.routes]]`（receiver/status/severity/alertname，首条命中、上限 32 条）与单条 legacy `[alertmanager.route]` 兼容；命中路由模板/渠道解析结果按路由下标缓存复用，解析失败 503 fail-closed 不回溯改道；新增幂等恢复通知 seed `alertmanager_recovered`；配置示例/schema/文档/测试/探针同步。无 schema 迁移/新权限键/前端变更，主库与 8080 零写入。静默与分组汇总由 Alertmanager 原生承担，若需站内聚合视图另立产品批次设计。

下一批优先级建议：

1. **P1：运行态与 UNRUN 项 CI 化**——具备 Docker/Redis/Helm/浏览器与 `STEPBY_TEST_USER` 的环境刷新全量 deep-e2e 数据集并运行 UNRUN 门禁；不 mock。
2. **P2：OpenAPI 质量二期**——将 `serde_json::Value` 响应逐步收敛为具名 VO，补充权限/租户元数据与生成式客户端契约测试。
3. **P2：告警与消息高级路由统一审查**——复核 `sys_alert_rule` 外发、导出订阅通知、WebHook 事件与 Alertmanager 入站的模板/渠道选择是否存在同类“解析失败静默改道”缺口，按同一 fail-closed 判据收敛。
4. **P3：通知渠道真实外部验证**——真实 SMTP 商与第三方 WebHook/Alertmanager 实例联调（需外部环境与凭据，不以 mock 替代）。