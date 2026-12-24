# b674 · OTLP/gRPC 传输（P3 能力型增强）

> 轮次：b674（2026-12-24）｜范围：`stepby-axum` 后端 OTLP 配置/传输/TLS 复用与测试、配置模板/部署文档；`stepby-vue` 零改动。
> 约束：默认 `mode = "off"` = 现状（不建连、不发字节）；不新增数据表/迁移/路由/权限/前端改动；仅新增直接依赖 `h2 = "0.4"`（复用既有 http/bytes/tokio/rustls/tokio-rustls，protobuf 继续由零依赖 `otlp_proto.rs` 编码）；不 mock，定向测试用真实 `h2::server` 接收端覆盖三信号链路。

## 1. 核查、方案比较与落地

### 1.1 缺口与方案选型

| 候选 / 缺口 | 核查结论 |
| --- | --- |
| P3 剩余候选：OTLP/gRPC 传输（本轮采用） | 本机离线 cargo 缓存已有 `h2 0.4.20` 与全部传递依赖；`observability/otlp_proto.rs` 已能零依赖编码官方 OTLP protobuf 请求与解码 protobuf `partial_success`；现有 `[monitor.otlp]` 仅支持 `off`/`otlp-http`（HTTP JSON/protobuf），`OTEL_EXPORTER_OTLP_PROTOCOL=grpc` 此前被明确拒绝并禁用外部导出；具备低侵入补齐标准 OTLP/gRPC 的条件 |
| tonic / prost 全套运行时 | 引入大量新依赖且离线缓存无法完整支撑，编译与供应链面显著扩大；弃（保留 h2 单依赖 + 既有零依赖 protobuf 编码） |
| 云 KMS | 无本地云凭据，且已有 env/file/vault + CSI 等密钥路径；无法做真实凭据闭环；弃 |
| ABAC / OPA | 侵入全鉴权链与数据权限模型，改动面与回归成本超过本轮一小时量级；弃 |
| 高级 BPMN / BI | 属于全新子系统，超出单项一小时约束；弃 |

**采用方案**：在既有 OTLP 导出器内补齐标准 OTLP/gRPC 传输，不另起第二套导出器/队列/指标：
- 配置层（`settings.rs`）把 `OtlpConfig.mode` 扩为 `off | otlp-http | otlp-grpc`，`protocol` 仅在 `otlp-http` 生效；`OTEL_EXPORTER_OTLP_PROTOCOL` 的映射抽成纯函数 `map_otel_protocol_env` / `apply_otel_protocol_override`（可单测、无环境竞态）。
- 传输层（`observability/otlp.rs`）新增 `OtlpWireFormat::Grpc`、`GrpcTarget` 与 HTTP/2 unary 调用；请求体 5 字节 gRPC 帧 + 既有 `otlp_proto::encode_request`；响应校验 HTTP 200 / `application/grpc` / 响应头或 trailers 的 `grpc-status`，复用 protobuf `partial_success` 解析。
- TLS 层复用 `[egress_tls]` 信任策略：`outbound_client` 新增 `build_h2_rustls_config()`（`custom_ca`/`mtls` 克隆启动期配置、默认档复用内嵌根，仅补充 ALPN `h2`），避免 gRPC 与 OTLP/HTTP/SIEM 出现"两套信任档位"。

### 1.2 配置契约、传输协议与落地位置

| 面 | 口径与实现 |
| --- | --- |
| `mode` 三档 | `off`（默认，零出站）；`otlp-http`（现有 HTTP JSON/protobuf）；`otlp-grpc`（固定 gRPC，忽略 `protocol` 字段，避免模板默认 `http-json` 与之冲突）；其他值 `resolve_config` 报错，`init_from_settings` WARN 并禁用外部导出（fail-safe，不阻断启动） |
| 环境变量覆盖 | `OTEL_EXPORTER_OTLP_ENDPOINT` 先覆盖 endpoint，且仅当 `mode=off` 时自动切到 `otlp-http`；随后 `OTEL_EXPORTER_OTLP_PROTOCOL` 经纯函数覆盖：`grpc` 把 `otlp-http`/`otlp-grpc` 切到 `otlp-grpc`，`http/json` 或 `http/protobuf` 把 `otlp-grpc` 切回 `otlp-http`；`mode=off` 与未知 mode 不被协议变量单独开启或静默修复；未知非空协议值原样小写存入 `protocol` 交 `resolve_config` 拒绝 |
| 冲突与端点校验 | `mode=otlp-http` + `protocol=grpc` 返回错误并提示改用 `mode="otlp-grpc"` 或 `OTEL_EXPORTER_OTLP_PROTOCOL=grpc`；endpoint 仅 `http`/`https`、必须有主机名、禁 userinfo/query/fragment；`otlp-grpc` 必须为基础地址（路径只允许空或 `/`），不自动追加路径；缺省端口按 URL 语义 `http=80`/`https=443`，Collector 常规 `4317` 需显式写出（模板与 README 已注明） |
| 请求帧与请求头 | 三信号官方 service 路径：`/opentelemetry.proto.collector.trace.v1.TraceService/Export`、`...metrics.v1.MetricsService/Export`、`...logs.v1.LogsService/Export`；请求体为 `1 字节压缩标志(0) + 4 字节大端长度 + protobuf`；强制 `content-type: application/grpc`、`te: trailers`、`user-agent: stepby-axum-otlp/<version>`、`grpc-timeout: <ms>m`；外部 headers 中的保留头（content-type/te/grpc-timeout/grpc-encoding/grpc-accept-encoding/host/connection/keep-alive/proxy-connection/transfer-encoding/upgrade）被跳过，业务鉴权头如 `authorization` 保留 |
| HTTP/2 与流控 | 每次 unary 调用单独建立 HTTP/2 连接；`tokio::select!` 同时驱动请求交换与 `h2::client::Connection`，不额外 spawn 任务；请求体按 `SendStream` 可用容量分片发送、容量为 0 时 `reserve_capacity` + `poll_capacity` 等待窗口更新，覆盖超过 h2 默认 64 KiB 流窗口的批量请求 |
| 响应与错误 | 要求 HTTP 200 且 `content-type` 以 `application/grpc` 开头；先收集响应体（复用 `MAX_OTLP_RESPONSE_BODY` 上限并释放流控容量），再读 trailers；优先级 trailers `grpc-status` > 响应头 `grpc-status`（覆盖 trailers-only 错误响应）；`grpc-status != 0` 映射状态名（1..=16）并对 `grpc-message` 做 percent-decode（最多 256 字符）；缺失 `grpc-status` 按协议错误；成功响应体按单条未压缩帧严格解码（空体允许；压缩/截断/多帧拒绝）；`partial_success` 的 rejected>0/message 复用既有失败计数（计入 `stepby_otlp_exports_total{outcome="error"}` 与 `stepby_outbound_requests_total{component="otlp",outcome="error"}`）；整次 TCP 连接/TLS 握手/请求交换受 `cfg.timeout` 约束 |
| TLS | `https` 使用 `tokio_rustls` 握手并强制 ALPN `h2`；`grpc_server_name` 对 DNS 名用 `ServerName::try_from`、对 IPv4/IPv6（含方括号形式）用 IP SAN；信任配置来自 `outbound_client::build_h2_rustls_config()`，与 `[egress_tls]` 的 `system`/`custom_ca`/`mtls` 同源（系统档为内嵌根，与既有 SIEM 原始 TLS 出站一致） |
| 工作器接线 | `WorkerConfig` 新增 `grpc_target: Option<GrpcTarget>` 与 `timeout: Duration`，`init_from_settings` 传入；`post_signal` 在 HTTP 路径之前按 `OtlpWireFormat::Grpc` 分支到 `post_signal_grpc`；HTTP JSON/protobuf 路径保持原行为；启动日志统一标注「OTLP 外部导出已启用（b646/b650/b674）」 |
| 实现位置 | `src/config/settings.rs`（`OtlpConfig` 文档、纯环境变量映射函数）、`src/common/outbound_client.rs`（`build_h2_rustls_config`）、`src/observability/otlp.rs`（`OtlpWireFormat::Grpc`、`GrpcTarget`、`parse_grpc_target`、`grpc_service_path`、`encode_grpc_frame`、`decode_grpc_single_message`、`decode_grpc_message_text`、`grpc_status_name/error`、`grpc_tls_config`、`grpc_server_name`、`is_reserved_grpc_header`、`send_grpc_body`、`grpc_exchange`、`post_signal_grpc`、`partial_success_detail` 的 `Grpc` 分支）、`Cargo.toml`/`Cargo.lock`（`h2 0.4.20`）、`config/config.toml.example`、`deploy/README.md` |

### 1.3 同类横向检索（四维）

- **同判据**：`OtlpWireFormat` 是唯一传输编码枚举，`resolve_config` 是唯一 mode/protocol/endpoint 合法性判据；`grpc_service_path` 是 gRPC 路径唯一来源；`grpc_status_name`/`grpc_status_error` 是状态码翻译与错误串唯一实现；`partial_success_detail` 的 `Protobuf | Grpc` 共用同一 protobuf 解码，不再有第二份拒绝判定；环境变量映射收敛到唯一纯函数 `apply_otel_protocol_override`（`apply_env_overrides` 只调用它）。全仓检索 `OtlpWireFormat`/`grpc_status`/`tonic`/`OTEL_EXPORTER_OTLP_PROTOCOL` 无第二份协议分支；`otlp_proto.rs` 未改动，HTTP protobuf 与 gRPC 共享同一编码结果。
- **同入口**：`post_signal` 是三信号唯一发送入口，gRPC 分支在函数首部统一分流，traces/metrics/logs 均走同一 `post_signal_grpc`；`init_from_settings` 是唯一 WorkerConfig 构造点；`grpc_exchange` 是唯一 HTTP/2 调用实现，无按信号复制的客户端代码；测试通过同一个 `post_signal` 顺序驱动三信号（成功空响应、`partial_success` 拒绝、trailers-only 错误）。
- **同配置**：`OtlpConfig::default()`、`config/config.toml.example`、`config_schema.rs` 三处字段名/默认值保持一致（`mode=off`、`protocol=http-json`、`timeout_secs=5` 仍在模板中）；无新增结构体字段，`config_parity_scan.py --gate` EXIT=0（结构体 44 / 代码侧键 226 / 模板键 198 / 模板段 41 / 不可判定 95，已知路径 226 / 开放前缀 1）；`mode=off` 不因 `OTEL_EXPORTER_OTLP_PROTOCOL` 开启导出，`mode=otlp-http` + `protocol=grpc` 明确报错而不是静默降级。
- **同基础设施**：TLS 信任策略与 OTLP/HTTP（`outbound_client::build_with`）、SIEM syslog 原始 TLS、全局 `[egress_tls]` 同源，gRPC 新增的 `build_h2_rustls_config` 只加 ALPN `h2` 不另建信任根；出站指标沿用 `record_outbound("otlp", ...)`/`record_otlp_failure`，不新增指标口径；队列、采样、health 状态、shutdown flush 均复用原实现；无新表/迁移/Redis 键/路由/权限/前端改动，`stepby-vue` 零 diff；`h2` 仅新增直接依赖一项（Cargo.lock 新增 `h2 0.4.20` 包条目与 stepby-axum 依赖引用）。

### 1.4 实测问题与处置

- **首轮 `cargo check` 失败（E0063）**：`WorkerConfig` 新增测试构造未补 `timeout` 字段（`_logs/b674_check1.log`）；补齐 `timeout: resolved.timeout` 后 `cargo check --offline --lib` EXIT=0（`_logs/b674_check2.log`，3m01s）。
- **首轮定向测试 1 failed（`_logs/b674_otlp_tests1.log`）**：20 项中 19 通过，`grpc_transport_exports_all_signals_over_real_h2` 的 traces 调用在 5s 超时（测试共耗时 5.08s）。定位为**测试接收端**缺陷：`h2::server` 在 `conn.accept().await` 返回请求后，单任务直接读 `body_stream.data().await`，没有继续轮询 `Connection`；400 条 trace 的请求体超过 h2 默认 64 KiB 流窗口后，接收端无法读走更多 DATA（也无法发出 WINDOW_UPDATE），发送端按流控等待容量，双方互等到超时。生产客户端 `grpc_exchange` 已用 `tokio::select!` 并发驱动 `conn`，不存在该问题。修复测试接收端为「每条连接独立任务持续 `conn.accept().await` 驱动连接 + 每请求独立任务读请求体/回响应」。
- **次轮定向测试 1 failed（`_logs/b674_otlp_tests2.log`）**：traces 已快速通过（耗时 0.13s），但 metrics 断言失败（返回成功而非 `partial_success` 失败）。用独立最小 `h2` 探针复现并定位为测试接收端的路径后缀写错：官方路径是 `/opentelemetry.proto.collector.metrics.v1.MetricsService/Export`，后缀是 `.MetricsService/Export`（点号连接 package 与 service），测试代码误写成 `/MetricsService/Export`（多了斜杠），导致 metrics/logs 落入默认空成功响应分支；生产侧 `grpc_service_path` 与单测均正确。改为 `.MetricsService/Export` / `.LogsService/Export` 后重跑（见 §2）。
- **TLS 口径不一致（实现自查修正）**：初版 gRPC TLS 直接调用 `utils::tls::build_rustls_client_config("", "", "")`，只走内嵌根，忽略已初始化的 `[egress_tls]` `custom_ca`/`mtls`，与 OTLP/HTTP/SIEM 出现两套信任档位。改为在 `outbound_client` 增加 `build_h2_rustls_config()`（读取全局 `EGRESS_TLS_RUNTIME`：`custom_ca`/`mtls` 克隆启动期配置，默认档复用内嵌根，再补 ALPN `h2`），`grpc_tls_config` 调用它；在 `grpc_framing_status_and_tls_helpers_are_strict` 断言 ALPN 为 `h2`。
- **模板编辑误删 `timeout_secs`（文档自查修正）**：更新 `config.toml.example` `[monitor.otlp]` 注释时误将 `timeout_secs = 5` 一行一并替换；审 diff 发现后恢复该行并补充 TLS 说明，`config_parity_scan.py --gate` 复跑 EXIT=0（模板键仍 198）。

## 2. 测试、门禁与验证

- 定向单测：`cargo test --lib --offline observability::otlp::tests::` **20 passed / 0 failed / 0 ignored**（`_logs/b674_otlp_tests3.log`）。新增 3 条：`resolve_config_grpc_transport_and_endpoint_contract`（三档 mode、gRPC 默认/HTTPS/IPv6/缺省端口、非法 endpoint、无信号、HTTP+grpc 冲突、未知 mode）、`grpc_framing_status_and_tls_helpers_are_strict`（三信号路径、5 字节成帧/严格解码、保留头、percent decode/状态名、Grpc partial_success、TLS ALPN h2、ServerName）、`grpc_transport_exports_all_signals_over_real_h2`（真实 `h2::server` 接收端：400 条 trace 请求体 >64 KiB 验证流控分片与逐字节帧相等；metrics 返回 protobuf `partial_success` rejected=2 计失败；logs trailers-only `grpc-status=7` + percent-encoded `grpc-message` 计失败；断言 POST/官方路径/四类请求头/鉴权透传与逐信号隔离、`stepby_otlp_exports_total` ok=1/error=1/1、`stepby_outbound_requests_total{component="otlp",outcome="error"} 2`）。
- 配置环境变量单测：`cargo test --lib --offline otel_protocol_env_maps_transport_without_enabling_off` **1 passed / 0 failed**（`_logs/b674_settings_env_test.log`）：grpc 升级、http/protobuf 回退、大小写/空白、`off` 不开启、未知 mode 不被修复、未知协议值原样保留交 resolve 拒绝。
- 配置对账：`python scripts/config_parity_scan.py --gate` EXIT=0（结构体 44 / 代码侧键 226 / 模板键 198 / 模板段 41 / 值不可判定 95，已知路径 226 / 开放前缀 1，`_logs/b674_config_parity.log`）。
- 全量后端回归：临时密码 Redis 容器 `stepby-test-redis-b674` 下 `cargo test --lib --offline` **3725 passed / 0 failed / 1 ignored（517.42s，TEST_EXIT=0，`_logs/b674_full_backend.log`）**；相对 b673 3721 passed **+4 / 消失 0**（`_logs/b674_test_diff.py`：新增 `otel_protocol_env_maps_transport_without_enabling_off`、`resolve_config_grpc_transport_and_endpoint_contract`、`grpc_framing_status_and_tls_helpers_are_strict`、`grpc_transport_exports_all_signals_over_real_h2`）。
- 格式与 Clippy：`cargo fmt --all -- --check` EXIT=0（`_logs/b674_fmt.log/.exit`）；`cargo clippy --offline --lib --tests --bins -- -D warnings` EXIT=0（9m13s，`_logs/b674_clippy.log`，`CLIPPY_EXIT=0`）。
- 静态矩阵 / 手工守卫 / 文档门禁 / Graphify：静态矩阵 39 节全部 EXIT=0（`_logs/b674_static_audits.log`，含 `ts_export_audit`，`STATIC_SCRIPT_EXIT=0`）；11 项手工守卫全部 EXIT=0（`_logs/b674_manual_guards.log`）；文档门禁 `python scripts/run-gates.py --only doc --log _logs/b674_gates_doc.log` **PASS 7 / FAIL 0 / UNRUN 0（189s，`GATE_EXIT=0`）**；Graphify `graphify update .` EXIT=0（`_logs/b674_graphify.log`：51994 nodes / 109304 edges / 1842 communities，graph.html aggregated 1842 community nodes / 7813 cross-community edges）。
- 三仓状态与悬挂审计：提交前 `python scripts/dangling_audit.py` EXIT=0，20 枚既有基线无新增（root 14 / stepby-axum 6 / stepby-vue 0，archived 433 枚逐枚核对，`_logs/b674_dangling_pre.log`）；三仓提交与提交后审计见 §4。

## 3. 影响面、文档与未验证边界

- 文档同步：`config/config.toml.example` `[monitor.otlp]`（三档 mode、protocol 冲突口径、endpoint 4318/4317 与缺省端口、HTTPS 复用 `[egress_tls]` 强制 ALPN h2、timeout 对 gRPC 的含义）；`deploy/README.md` OTLP 指标段（gRPC 配置、`grpc-status`、`partial_success` 与 TLS 策略）；`CHANGELOG.md` 顶部 b674 条目；`stepby-axum/docs/testing-guide.md` b674 附录；主台账 `docs/optimization/admin-console-audit-2026-12-18.md` §83。
- 代码影响面：`settings.rs` / `outbound_client.rs` / `otlp.rs` / `Cargo.toml` / `Cargo.lock`；无迁移、无路由/权限/前端改动（沿用 b670 前端基线 470 files / 4242 tests）。
- 未验证边界：真实外部 OTLP Collector 的 HTTPS/mTLS gRPC 握手未在本机执行（本地真实 `h2::server` 覆盖明文 HTTP/2 全链路，单测覆盖 TLS ALPN `h2` 与 ServerName；自定义 CA/mTLS 配置复用 `[egress_tls]` 既有 b649/b672 已验证路径）；真实外部 APM 平台对 `partial_success` 的实现差异未逐一验收；GitHub 远端 CI（根仓无远端）未触发。
- 启用前置与回退：`mode = "otlp-grpc"` 或已启用导出 + `OTEL_EXPORTER_OTLP_PROTOCOL=grpc`；endpoint 写 `http://collector:4317` 或 `https://collector:4317`（不带路径）；回退只需改回 `mode = "otlp-http"` / 删除协议环境变量并重启；非法配置 WARN 后禁用外部导出，不影响进程内可观测性与业务接口。

## 4. 三仓提交与收尾

- 三仓提交（b674）：stepby-axum `a920b06a0716f3ce56de71108849c76ad0bc3656`（`feat(backend,b674): OTLP/gRPC 传输（h2 单依赖 + 5 字节成帧，默认 off）`，7 files changed / 1016 insertions / 50 deletions）；stepby-vue 无变更（保持 b671 HEAD `1f27969d54f6fbbec408e2ef606006fe21c3a29b`）；root 主提交 `458d88d391508a1ac1ec44c8f210775b2b7d6979`（`feat(root,b674): OTLP/gRPC 传输落地、台账与测试口径更新`，5 files changed / 127 insertions / 4 deletions）+ 本收尾哈希记录提交（三仓 clean / stash 0 / gitlink 与子仓 HEAD 一致，核验 `_logs/b674_git_verify.log`）。
- 悬挂审计：提交前 `_logs/b674_dangling_pre.log` EXIT=0 合计 20 枚既有基线无新增（root 14 / stepby-axum 6 / stepby-vue 0，archived 433 枚逐枚核对）；提交后 `_logs/b674_dangling_post.log` EXIT=0，合计 20 枚无新增（root 14 / stepby-axum 6 / stepby-vue 0），archived 433 枚逐枚核对。