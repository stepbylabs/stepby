# Stepby 后台管理全链路核查优化方案（2026-12-24 b672）

## 1. 现状取证、方案比较与落地

### 1.1 起点：P3 能力型增强按需立项核查，选定 SIEM 安全日志导出

推荐顺序中 P1（b664/b668/b669/b670）、P2（b659/b665/b666/b667/b660）与 P3 首项 WebAuthn 多信任入口（b671）均已收口，本轮继续 **P3 能力型增强**。只读核查 b659/b660 等台账中登记为“按需立项 / 外部承接”的候选：

| 候选 | 现状证据 | 结论 |
| --- | --- | --- |
| gRPC OTLP 导出 | 现有链路是 OTLP/HTTP（JSON + 手写 protobuf 编码）；`grpc` 被明确拒绝并 fail-closed；`tonic`/`h2`/`prost` 重依赖且本机离线环境不可验证 | **不选** |
| 云 KMS SDK | `[secrets] provider = env\|file\|vault` 已有文档化的云 CSI / Vault Agent / secret-sync 落盘后走 `file` 等价比路径；非法 provider fail-closed | 无本地凭据且会引入多套云厂商依赖；**不选** |
| ABAC / OPA | 现有权限链为菜单/角色/字段权限 + 租户运行态门禁，外接策略引擎需改变全部鉴权判定点 | 对既有权限链侵入大、离线无法验证策略分发；**不选** |
| 风险自适应认证 | 需跨登录链路实时评分与策略中心，牵动密码/Passkey/OAuth/TOTP 全部入口 | 影响面大且无明确产品口径；**不选** |
| **SIEM 安全日志导出** | 审计变更 `sys_audit_change`、登录日志 `sys_logininfor`、操作日志 `sys_oper_log` 已长期落库，但仓内没有任何标准外发通道（仅 OTLP 遥测，不含完整审计/操作事件）；企业合规接入 Splunk / Elastic / QRadar / rsyslog 是真实缺口 | **选定：b672 SIEM 安全日志导出（平台级只读出站合规能力，默认 off）** |

### 1.2 方案比较与采用

| 议题 | 方案比较 | 采用与理由 |
| --- | --- | --- |
| 集成形态 | A 内置 SIEM 存储与查询 UI（重复造轮子、扩大攻击面）；B 提供入站拉取 API（需新建鉴权/分页/大结果集契约，租户与平台边界复杂）；C 只做**出站推送到外部 syslog 接收端**，配置在 `config.toml` 启动只读，无入站 API、无前端 | **采用 C**：本仓定位是“提供集成点/开关”而非内置专业系统；只读出站最小权限面，默认 `mode = "off"` 零动作 |
| 传输与分帧 | A UDP syslog（丢包无反馈，与“游标只在成功后推进”矛盾）；B TCP/TLS + 换行分帧 RFC6587 §3.4.1（每条事件一行 + `\n`，RFC5424 头）；C 批量 HTTP Webhook（需额外签名/重试任务与公网 SSRF 面） | **采用 B**：`protocol = "tls"` 默认（复用 `[egress_tls]` 的 `system`/`custom_ca`/`mtls` 三档信任策略），`tcp` 仅限内网受控链路；TLS 下主机名/IP 严格作 `ServerName` 校验，不自签降级 |
| 报文格式 | A 仅 JSON（部分传统 SIEM 解析不便）；B 仅 CEF（丢失嵌套 JSON 字段）；C `json`（默认）与 `cef` 二选一，共用同一份归一化事件事实，CEF 的 `msg=` 携带完整 JSON 扩展 | **采用 C**：同一事件映射产出两种格式，杜绝字段漂移；CEF 头/扩展值转义反斜线、等号、竖线及控制字符，按转义后长度迭代收缩 JSON 预算，接收端反解仍是合法 JSON |
| 事件字段与数据最小化 | A 全部表字段原样导出（`before_data`/`after_data`/`oper_param` 可能含 PII 与业务快照）；B 固定最小字段不提供完整档；C `payload_mode = "summary"`（默认，不导出快照/操作参数/结果原文）与 `"full"`（显式追加，仍受单条报文长度上限截断） | **采用 C**：默认少披露；`full` 由平台管理员在配置文件显式开启；每条事件带稳定 `eventId`（`<table>:<id>`）与 UTC RFC3339 `occurredAt` 供 SIEM 侧按 `eventId` 去重 |
| 游标与失败方向 | A 放进程内存（重启从 head 重放或丢事件）；B 用无 TTL 共享态持久游标，键含数据源与租户过滤签名 `siem_export:cursor:<source>:<sig>`；游标损坏/读取失败 **fail-closed 返回错误**，不按“无游标”处理；表清空/重建（最新主键回退或同主键时间戳变化）自动归零重扫；发送成功后才推进游标 | **采用 B**：`SharedStore` 新增 `set_persistent`（local 档 `expire_at=NULL` 持久 KV；redis 档裸 `SET` 无 TTL），两实现全接线；网络失败/超时/游标写失败 ⇒ 下一轮重发（at-least-once，稳定 `eventId` 幂等）；`initial_position = "tail"`（默认）首次只记当前位置、`"head"` 才回填存量 |
| 多租户过滤 | A 只支持全部租户；B `tenant_ids = []` 默认全部、非空最多 64 个非负 ID，三类查询共用同一归一化产物 `ResolvedSiemConfig::tenant_ids`，游标键带过滤签名；改过滤不会误用旧过滤的游标 | **采用 B**：读侧租户谓词只有一处归一化来源；配置面在服务器文件（高于任何租户接口权限），请求期无租户可改此段，不存在租户越权开启外发路径 |
| 轮询、并发与容错 | A 无界并发/无超时（SIEM 端不响应时拖死任务）；B 单 worker 长驻循环 + `common::shutdown` 停机订阅 + 指数退避（上限 300s）+ 单轮 DNS/TCP/TLS/写各带超时（总连接预算共用 deadline）+ `ClusterLock` 按 `scheduler.cluster_mode` 整轮互斥 + 统一 `OutboundGuard::start("siem")` 出站指标；批次按启用源均分配额并轮转起点 | **采用 B**：长驻循环不套外层固定总超时（避免截断合法长批次），由 EXEMPT 表逐条登记并说明理由；单轮所有网络操作都有上限，失败有 ERROR 日志与 `stepby_outbound_requests_total{component="siem"}` |

### 1.3 实际落地清单

- `stepby-axum/src/config/settings.rs`：
  - 新增 6 组枚举（`SiemMode` / `SiemProtocol` / `SiemFormat` / `SiemSource` / `SiemPayloadMode` / `SiemInitialPosition`，均 `parse(&str) -> Option<Self>` + `as_str()`，非法值不静默回落）；常量 `SIEM_*` 区间与 `SIEM_MAX_TENANT_FILTER_IDS = 64`、`SIEM_FACILITY_MAX = 23`。
  - 新增 `SiemConfig`（16 字段：`mode/protocol/format/address/facility/app_name/hostname/sources/payload_mode/initial_position/tenant_ids/batch_size/poll_seconds/connect_timeout_seconds/io_timeout_seconds/max_message_bytes`，全部带 serde 默认）与 `ResolvedSiemConfig`；`resolved()` 在 `mode=off` 返回 `Ok(None)`（关闭态即现状、不校验其余字段），开启后逐项校验：枚举非法/地址缺失或格式非法（拒绝无方括号 IPv6、端口 0、空白控制字符）/facility 超 23/头 token 非法/`sources` 为空/租户 ID 负数或超 64/批次与轮询与超时与报文长度越界一律返回带字段名的 `Err`。
  - `validate_secrets` 增加 `self.siem.validate_self()?`（启动期拒绝非法配置）；3 处 `Settings` 构造器补 `siem: SiemConfig::default()`；`config.toml.example` 新增 `[siem]` 段（默认 `mode = "off"`）与完整注释。
- `stepby-axum/src/shared_store/mod.rs` / `local_store.rs` / `redis_store.rs`：
  - `SharedStore` trait 新增 `set_persistent(&self, key, value) -> Result<(), SharedStoreError>`；local 档 upsert `sys_shared_kv`（`expire_at = NULL`，覆盖写），redis 档裸 `SET` 无 TTL；local 单测 `set_persistent_writes_no_expiry_and_overwrites_value` 钉住“无过期 + 覆盖写”。
- `stepby-axum/src/service/siem_export_service.rs`（新建）：
  - `SiemExporter::{from_settings, new, export_round, render_event, render_cef, send_payload}`：RFC5424 头 + 换行分帧；JSON 逐级截断并标 `truncated:true`，极端大量超长键退化为最小核心字段且始终合法 JSON；CEF 头 `CEF:0|Stepby|Stepby|<version>|<eventType>|<title>|<severity>|<extensions> msg=<escaped JSON>`，转义与预算迭代保证单行且 ≤ `max_message_bytes`。
  - 游标 `SiemCursor { id, ts_us }` 持久化于 `siem_export:cursor:<source>:<sig>`；`tenant_filter_signature` 空=`all`、非空对排序去重 ID 做 SHA-256 前 16 hex；`load_cursor` 损坏 fail-closed；`latest_cursor_for`/`fetch_rows` 三源共用 `tenant_ids` 过滤与严格 `id > cursor.id` 增量；`export_round` 先处理全部 tail 初始化（**to_process 为空直接返回，修复了 `.max(1)` 索引越界 panic**），按批次均分并轮转起点，发送成功后统一持久化游标。
  - 事件映射：audit `audit.change`（INSERT 3 / UPDATE 5 / DELETE 7，summary 不含 before/after，full 追加）；login `auth.login`（`status="0"` ⇒ success/2，非 0 ⇒ failure/7，缺省 unknown/5）；oper `audit.operation`（`status="0"` ⇒ success/3，否则 failure/7，缺省 unknown/5；summary 不含 operParam/operBefore/operDiff/jsonResult，full 追加）；syslog severity 由事件 severity 派生（≥8→3、≥5→4、否则 6）。
  - worker：`start_from_settings`（off ⇒ `Ok(false)`；配置/TLS 非法 ⇒ `Err` 由 `initialize` 拒绝启动）→ `spawn_siem_export_worker` → `run_worker`（shutdown watch + 指数退避最多 300s）→ `run_locked_round`（`ClusterLock::acquire(store, "lock:siem_export_round", round_lock_needed, 120, "siem_export")`，释放后返回结果）。单测 6 条。
- `stepby-axum/src/initialize/mod.rs`：在启动期自愈/审计链校验与重算**之后**、`Ok(state)` 之前调用 `start_from_settings(&state).await.map_err(anyhow::Error::msg)?`（避免首轮导出读到未回填的旧链哈希）。
- `stepby-axum/src/config/config_schema.rs`：`python scripts/config_parity_scan.py --emit-schema` 重新生成（已知路径 **207 → 223 条**，开放前缀仍 1 条 `features`）；`--gate` 通过。
- `stepby-axum/src/integration_tests/siem.rs`（新建）+ `integration_tests/mod.rs`：新增 2 条真实本地 TCP/TLS 接收桩集成测试；测试 harness 在基线钳制段登记 `settings.siem = SiemConfig::default()`（AGENTS 开关规范⑧），用例在 `configure` 闭包内显式开启。
- `stepby-axum/Cargo.toml`：`tokio-rustls = "0.26"` 从 `[dev-dependencies]` 移到 `[dependencies]`。取证：首次 clippy（以及静态矩阵 `ts_export_audit` 的 `cargo run --bin export_ts`）报 `error[E0432]: unresolved import tokio_rustls` —— 该依赖此前仅因 b659 SMTP 测试收件桩放在 dev-dependencies，生产 lib/bin 目标无法解析；SIEM 生产 TLS 客户端与既有 `rustls 0.23` 依赖树同源复用之（零新增 crate、离线可用），移动后生产 lib/bin 编译通过。
- `stepby-axum/src/handler/fail_closed_guard.rs`：EXEMPT 表登记 SIEM 长驻 worker（`spawn_siem_export_worker` 内 `run_worker(...)`），理由：带 shutdown watch + 单轮所有网络操作超时，不套外层固定总超时截断合法长批次，失败有 ERROR 日志与出站指标。
- `stepby-axum/src/handler/json_id_list_cap_guard.rs` / `text_length_unit_guard.rs`：全量回归首跑暴露两条结构锁未登记新配置项（`3712 passed / 2 failed / 1 ignored`）——① JSON id 数组锁要求 `SiemConfig.tenant_ids` 登记进 `JSON_ID_ARRAY_FIELDS`，并在 `CAP_WIRING` 钉住 `SiemConfig::resolved` 对 `SIEM_MAX_TENANT_FILTER_IDS` 的判据出现 2 次（比较处 1 + 错误文案 1）；② 文本长度单位锁要求 `validate_siem_header_token` 的 `token` 以 `Unit::Bytes` 登记（RFC5424 APP-NAME/HOSTNAME 头 token 限定 ASCII 字母数字与 `.` `-` `_`，协议字节上限且 ASCII 下字节==字符）。两条均为**登记真实上限事实**，未放宽守卫；重跑两条锁及全量回归见 §4。
- 文档：`deploy/README.md` 增 SIEM 配置能力矩阵、上线核对与 `component="siem"` 出站指标说明；`stepby-axum/docs/testing-guide.md` 增 b672 附录；本报告与主台账 §81、`CHANGELOG.md` 同步。

**边界与默认值**：`mode = "off"` 默认 ⇒ 不启动 worker、不读三张日志表、不建连接、不发一个字节，存量部署行为等价；`sources` 默认三源全开、`payload_mode` 默认 `summary`、`initial_position` 默认 `tail`、`protocol` 默认 `tls`、`tenant_ids` 默认空=全部；无 schema/迁移/权限键/路由注册表/前端源码变更；不新增任何入站接口或租户可写配置入口。

## 2. 同类横向检索（四维）

- **同判据 1（枚举解析与配置 fail-closed）**：全仓检索 `SiemMode::parse` / `SiemProtocol::parse` / `SiemFormat::parse` / `SiemSource::parse` / `SiemPayloadMode::parse` / `SiemInitialPosition::parse` 只在 `settings.rs` 定义并由 `SiemConfig::resolved` 经 `require_siem_enum` 单点调用；全仓 `settings.siem` 读取点仅 `initialize/mod.rs::start_from_settings` → `SiemExporter::from_settings` 一处（测试/模板/`config_schema` 除外），不存在第二个解析/校验副本；非法枚举/地址/区间均返回 `Err` 由 `validate_secrets` 在启动期拒绝（`siem_validate_secrets_fails_closed` 与 `siem_rejects_invalid_values_with_field_name` 钉住），关闭态 `mode=off` 不校验其余字段为显式默认安全态。
- **同入口 2（SharedStore 持久化能力与写入方）**：全仓 `impl SharedStore for` 仅 `local_store.rs` 与 `redis_store.rs` 两处，均实现 `set_persistent`；`set_persistent` 调用点只有 `siem_export_service` 两处（tail 初始游标 / 发送成功后游标）与其单测；local 档走 `sys_shared_kv` upsert（`expire_at=NULL`）、redis 档裸 `SET` 无 TTL，两档语义一致；原有 `set_ex`（带 TTL）未改动，不存在把持久键误设过期的旁路。
- **同渲染分支 3（输出格式与转义）**：JSON 与 CEF 共用 `NormalizedEvent` 单一映射（`audit_event`/`login_event`/`oper_event` 各自只有一份），`render_cef` 的 `msg` 复用 `fit_json_to_budget` 而非另写一套截断；`cef_escape_header` 与 `cef_escape_extension` 是唯一转义实现（头字段不含控制字符/竖线/反斜线，扩展值转义 `\` `=` `|` 及换行/制表符/控制字符）；全仓没有第二处 SIEM 报文渲染或 syslog 头拼接实现。
- **共享工具全部调用方 4（TLS/出站指标/集群锁/日志）**：SIEM TLS 复用 `utils::tls::build_rustls_client_config`（`tokio-rustls` 由 dev-dependencies 提升为正式依赖，生产 TLS 客户端与既有 `rustls`/SMTP 测试共用同一依赖树，全仓无第二份 TLS 流实现） 按 `EgressTlsConfig::parse_mode() -> Option<EgressTlsMode>` 三档（`system`/`custom_ca`/`mtls`）构造，非法 mode 启动拒绝（未新写 TLS 信任逻辑）；出站指标统一 `OutboundGuard::start("siem")`（成功 `succeeded()`，所有失败出口由 RAII Drop 计 `outcome="error"`，无手写计数遗漏）；集群锁复用 `ClusterLock::acquire/release`（与调度器同一把锁语义，多实例整轮互斥）；长驻 worker 已在 `fail_closed_guard` EXEMPT 表登记并通过 `background_spawn_tasks_are_guarded_or_explicitly_exempted`（11 项守卫测试全过）；前端与路由零改动（无 SIEM UI/API）。

## 3. 测试与可证伪判据

- **配置解析单测（`settings.rs::b649_tls_validation_tests`，4 条）**：`siem_defaults_off_and_resolves_valid_syslog`（默认 off 返回 None；开启后 host/port/sources/租户排序去重/区间解析正确）；`siem_rejects_invalid_values_with_field_name`（非法 mode/protocol/format/sources/payload_mode/initial_position/address/facility/app_name/hostname/batch_size/poll_seconds/timeout/max_message_bytes/tenant_ids 负数与超限逐一报错并点名字段）；`siem_template_defaults_off_and_validates`（模板 `[siem]` 默认 `mode = "off"` 且整段解析通过）；`siem_validate_secrets_fails_closed`（`validate_secrets` 在非法配置下拒绝，合法配置通过）。
- **服务层单测（`siem_export_service.rs::tests`，6 条）**：`audit_json_summary_and_full_mapping`（summary 无 before/after、full 追加；RFC5424 PRI/头/UTC 时间）；`login_and_oper_mapping_and_severity`（login 成功/失败/unknown 与 PRI、oper summary 无参数/快照、full 追加）；`cef_escapes_header_and_extension_and_keeps_valid_json_msg`（扩展值转义、单行、反解 `msg` 仍为合法 JSON）；`oversized_messages_are_truncated_within_limit_and_stay_one_line`（超长报文截断到 ≤1024 字节、单行、`truncated:true`、核心字段保留）；`minimum_budget_and_huge_key_fallback_never_emit_invalid_json`（预算 32/极端大量超长键退化最小 JSON 仍合法）；`tenant_filter_signature_is_stable_and_filter_sensitive`（空过滤 `all`、顺序无关、不同集合签名不同、游标键变化）。
- **集成测试（`src/integration_tests/siem.rs`，真实 TCP/TLS 接收桩 + 隔离 DB/Redis，2 条）**：
  - `tcp_json_export_round_cursor_tail_retry_and_corrupt_cursor`：三源首轮各 1 条导出、RFC5424 头/JSON 载荷/eventId 唯一/租户过滤生效/summary 不导出快照；游标持久化后无新数据不重发；新增审计只补发新行；`initial_position=tail` 只记录当前租户最新位置、不导出存量、新增后只发新行；目标不可达 `127.0.0.1:1` 返回 Err 且不推进游标，换可达地址重试重发成功；损坏游标 fail-closed 不按缺失处理、不发送不覆盖。
  - `tls_cef_custom_ca_verification_and_truncation`：临时 CA 文件；`[egress_tls].mode="system"` 对自签服务器握手失败且不写游标；`custom_ca` 校验成功；CEF 行 ≤1024 字节、单行、`<108>1`、host `edge-01`、`CEF:0|Stepby|Stepby|`、反解 `msg` 为 JSON 且 `truncated=true`、before.blob 已截断、游标成功持久化。
- **定向运行记录**：临时密码 Redis 容器 `stepby-test-redis-b672`（`redis:7-alpine`，密码取 `stepby-axum/.env` 同值，映射 `127.0.0.1:6379`，收尾移除）下 `cargo test --lib --offline siem`：首跑暴露 `export_round` 在全部源 tail 初始化后 `to_process` 为空却按 `.max(1)` 索引越界 panic（`siem_export_service.rs:251`）；改为 `to_process.is_empty()` 提前返回后重跑 **12 passed / 0 failed / 0 ignored（6.33s，`_logs/b672_siem_unit3.log`）**。`cargo test --lib --offline set_persistent` **1 passed**（`_logs/b672_shared_store.log`）；`cargo test --lib --offline fail_closed_guard` **11 passed**（`_logs/b672_fail_closed_guard.log`）。

## 4. 验证、文档门禁与三仓提交

- 后端全量：测试 harness 的 `dotenvy` 会加载 `stepby-axum/.env` 的 `REDIS_PASSWORD`，故临时容器 `stepby-test-redis-b672` 必须以同密码启动（`redis:7-alpine --requirepass <同值>`，映射 `127.0.0.1:6379`，收尾移除）。首轮 `cargo test --lib --offline` 得 **3712 passed / 2 failed / 1 ignored（510.84s，EXIT=101，`_logs/b672_full_backend.log`）**，2 条失败均为新增配置项未登记结构锁（§1.3 已按真实上限补登 `json_id_list_cap_guard` + `text_length_unit_guard`，未放宽守卫）；两条锁模块复跑各 **6 passed** 后重跑全量得 **3714 passed / 0 failed / 1 ignored（534.13s，EXIT=0，`_logs/b672_full_backend2.log`）**，相对 b671 基线 3701 passed **+13 / 消失 0**（4 settings 单测 + 6 服务单测 + 2 集成测试 + 1 SharedStore local 单测）。
- 格式与静态检查：`cargo fmt --all -- --check` RC=0（`_logs/b672_fmt.log/.exit`）；`cargo clippy --offline --lib --tests --bins -- -D warnings` EXIT=0（`Finished dev profile` 4m27s，`_logs/b672_clippy.log/.exit`；修复 4 处 `-D warnings`：`large_enum_variant`（`SourceRow::Oper` 装箱）、`collapsible_if`、测试中 `needless_update` 与 `field_reassign_with_default`）；`python scripts/config_parity_scan.py --gate` RC=0（结构体 44 / 代码侧键 223 / 模板键 195 / 模板段 41 / 不可判定 94，已知路径 223 / 开放前缀 1，双向对账零漂移）。
- 静态矩阵：`_logs/b672_run_static.ps1` → `_logs/b672_static_audits.log` 39 节全部 EXIT=0（含 OpenAPI/db_state 71 表/ts_export 89 声明=89 实出=89 前端库内且逐字一致/config parity selftest/全套；首轮 `ts_export_audit` 的 `cargo run --bin export_ts` 与 clippy 同样暴露 `tokio-rustls` dev-dependency E0432，提升为正式依赖后重跑 39/39 全绿）。
- 手工守卫：`_logs/b672_run_guards.ps1` → `_logs/b672_manual_guards.log` 11 项全部 EXIT=0（md_table/doc_heading/eol_discipline/doc_entry_glue/doc_dup/doc_num/n_claim_check/n_ref_check/md_surface/doc_baseline_check/doc_delta_guard；首跑 md_table_guard 抓出本报告 §1.2 表格单元格内字面竖线 1 处，改为文字表述后全绿）。
- 文档门禁：`python scripts/run-gates.py --only doc --log _logs/b672_gates_doc.log` → **PASS 7 / FAIL 0 / UNRUN 0（270s，`_logs/b672_gates_doc.log`：docgate 250.2s / dupdoc / docdeltasynth / docdelta / metricsdoc 54 族 / docnumsynth / docnum）**。
- Graphify：`graphify update .` EXIT=0（`_logs/b672_graphify.log`：51883 nodes / 109084 edges / 1811 communities）。
- 悬挂审计（提交前）：`python scripts/dangling_audit.py` EXIT=0（`_logs/b672_dangling_pre.log`：合计 20 枚，均为既有基线、无新增不可达提交）。
- 前端：本轮未改 `stepby-vue` 源码（无 SIEM UI/API），沿用 b670 全量基线 470 files / 4242 tests；未重复跑全量前端。
- 临时 Redis `stepby-test-redis-b672` 收尾移除；未触碰生产容器、主库与 8080 端口，不 mock、不改写历史证据。

## 5. 收尾、三仓提交与未验证边界

- 收尾：文档定稿后复跑文档门禁 **PASS 7 / FAIL 0 / UNRUN 0（261s，`_logs/b672_gates_doc_final.log`）**、手工守卫 11/11 EXIT=0（`_logs/b672_manual_guards_final.log`）；三仓提交：stepby-axum `051168295f77dead6b94cac3bab388cf053b7697`、stepby-vue 无变更（保持 b671 HEAD `1f27969d54f6fbbec408e2ef606006fe21c3a29b`）、root 主提交 `16d88fd22d7914ed75c77d82c28b6e0e2214293a` + 收尾哈希记录补提交（三仓 clean / stash 0 / gitlink 与子仓 HEAD 一致，核验 `_logs/b672_git_verify.log`）；提交后悬挂审计 EXIT=0（`_logs/b672_dangling_post.log`：合计 20 枚无新增（root 14 / stepby-axum 6 / stepby-vue 0），archived 433 枚逐枚核对）；临时容器 `stepby-test-redis-b672` 已移除。
- 未验证边界：外部真实 SIEM 产品（Splunk/Elastic/QRadar）解析器端到端验收未在本地执行（由真实本地 TCP/TLS RFC5424 接收桩与 CEF 反解断言覆盖协议契约）；真实外部 CA 链/mTLS 客户端证书与云端远端 syslog 未在本机验证（本机无凭据）；真实 PG/MySQL 上三张日志表的增量查询与游标持久化未在本机重跑（SQLite 集成测试 + SeaORM 方言一致查询覆盖）；GitHub 远端 CI 未触发（根仓无远端）。