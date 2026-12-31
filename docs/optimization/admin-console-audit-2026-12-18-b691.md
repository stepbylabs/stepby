# 管理台审计 b691：E3 Redis 启动失败细粒度诊断 + 根仓真实 Redis TLS/mTLS 联调脚本 + CI `redis-integration` job（2026-12-31）

> 批次：b691 ｜ 范围：`stepby-axum/src/db/redis.rs`、`stepby-axum/src/service/mq_drivers.rs`（预存测试编译缺陷）、根仓 `scripts/redis_it_ci.sh`、`.github/workflows/ci.yml`、README/deploy/CHANGELOG/TESTING/路线图/testing-guide ｜ `stepby-vue` 零改动。
> 结论：E3 剩余可本机闭环的「Redis TLS 握手失败原因细粒度诊断」与「CI 载体」已真实落地并验证——`RedisInitFailureKind` 11 类稳定诊断码 + `init_redis` 单次预检 fail-fast（`ConnectionManager` 6 次退避重试前先归类原因）；根仓 `bash scripts/redis_it_ci.sh run` 对真实 `redis:7-alpine` 三容器（普通 TLS / 强制 mTLS / 错主机名证书）**9/9 PASS / EXIT=0**，退出后零残留；默认 feature Redis 定向单测 **4 passed / 0 failed / 1 ignored**；CI 新增 `redis-integration` job（14 job / `release-gate` 12 阻断）。多主机 Cluster/Sentinel、真实云托管 CA、根仓远端 CI 实跑仍为外部/设计边界（不伪造）。

## §1 问题与方案比选

### 1.1 现状与根因（b687 报告 §6 遗留）

- b687 已修复 rustls CryptoProvider 启动 panic 并完成单端点 TLS/mTLS 8 场景真实联调，但 `init_redis` 外层用 5s `timeout` 包住 `ConnectionManager::new_with_config`（库内部默认 6 次指数退避重试），导致错 CA / 主机名不符 / 缺客户端证书 / 错口令 / 端口拒绝连接全部表现为同一条通用超时/连接失败，排障无法定位，也浪费 ~5s 重试窗口。
- b687 负向真实握手实测约 5.02–5.07s（`_logs/b687_it_*.log`），说明确定性 TLS/认证失败被退避重试掩盖。
- b691 编译默认 feature `cargo test --lib` 时暴露预存缺陷：`src/service/mq_drivers.rs` 测试模块将 `MqKafkaConfig` 导入置于 `#[cfg(feature = "mq-kafka")]` 下，但测试无条件构造该配置结构体（结构体所有 feature 均有定义），默认 feature 下 E0422（`_logs/b691_build_redis_tests.log`）。

### 1.2 方案比选

| 维度 | 候选 A | 候选 B（采用） | 候选 C |
|---|---|---|---|
| 错误分类位置 | 继续依赖 `ConnectionManager` 返回的通用错误/超时，仅改外层超时文案 | `init_redis` 在进入 `ConnectionManager` 重试前做**单次带超时预检** `preflight_redis_connect`（`Client::get_multiplexed_async_connection_with_config(&AsyncConnectionConfig)`，`connection_timeout=5s`、`response_timeout=cmd_timeout`），按错误链与文案分类后 fail-fast | 自建完整连接池/重试器替换 redis-rs `ConnectionManager` |
| 取舍 | 无法区分 TLS/认证/网络原因；仍是笼统超时 | 复用既有 `ConnectionManager` 语义与 `build_redis_client` provider 安装；分类集中在 `classify_redis_error` 单一入口；仅多一次轻量建连（成功路径随后 `ConnectionManager` 建连可接受，启动一次性） | 改动连接模型面大、风险高，与 b687/b649 兼容性成本高 |
| 分类依据 | 仅 HTTP/启动日志字符串 | 优先沿 `source()` 链下钻并解包 redis-rs `&Arc<dyn Error>`，对 `io::Error::get_ref()` 内 `rustls::Error` 精确映射 6 类 TLS 原因；`ErrorRepr::General` 无 source 时用 Display 文案兜底（rustls 文本如 `invalid peer certificate: Expired`） | 仅匹配错误文案（脆弱、版本敏感） |
| 对外文案 | 可能暴露原始连接串/路径 | 稳定诊断码 `[redis.tls.ca_not_trusted]` 等 + 安全中文修复建议，不含 URL/口令/绝对路径；原始错误仅 tracing 记录 | 原样输出库错误 |
| 联调验证 | 只加配置单测 | 根仓 `scripts/redis_it_ci.sh` 以真实 Docker 容器执行正向 3 / 负向 6 的 9 场景矩阵并接入 CI | 依赖外部云 Redis 或 mock |

最终采用 **B**：单次预检 + 统一分类 + 安全文案 + 真实容器矩阵脚本 + CI job。脚本与测试同时保留 per-scenario `EXPECT_REASON`（断言诊断码）与 `EXPECT_MAX_MS`（fail-fast）双判据。

## §2 落地内容

### 2.1 `stepby-axum/src/db/redis.rs`

- 新增 `pub(crate) enum RedisInitFailureKind` 11 变体（`ALL` 全集），`code()` 固定映射：
  `TlsCaNotTrusted → redis.tls.ca_not_trusted`、`TlsHostnameMismatch → redis.tls.hostname_mismatch`、`TlsClientCertificate → redis.tls.client_certificate`、`TlsCertificateExpired → redis.tls.certificate_expired`、`TlsCertificateInvalid → redis.tls.certificate_invalid`、`TlsHandshakeRejected → redis.tls.handshake_rejected`、`AuthFailed → redis.auth_failed`、`ConnectionRefused → redis.connection_refused`、`DnsResolution → redis.dns_resolution_failed`、`Timeout → redis.timeout`、`Other → redis.connection_failed`。
- `message()` 返回 `Redis 连接失败[<code>]：<修复建议>`，文案不含 URL/口令/绝对路径；`fail_redis_init(stage, kind, raw)` 用 `tracing` 记录阶段+原始错误+分类码，对外只返回安全文案。
- 分类链：`classify_redis_error` 先识别认证错误 → `classify_error_sources` 沿 `source()` 下钻 → `classify_error_node` 解包 redis-rs `source()` 返回的 `&Arc<dyn Error + Send + Sync>`（`Arc` 自身实现 `Error`，直接 `downcast_ref::<io::Error>()` 会失败），再对 `io::Error::get_ref()` 内的 `rustls::Error` 做 `classify_rustls_error`（`UnknownIssuer` → ca_not_trusted、`NotValidForName` → hostname_mismatch、`Expired` → certificate_expired、`BadSignature` → certificate_invalid、`CertificateRequired`/`NoCertificatesPresented` → client_certificate、其余握手错误 → handshake_rejected）→ `classify_error_text` 文案兜底（`hostname`/`expired`/`unknown issuer`/`client cert`/`invalid peer cert`/`handshake`/`auth`/`refused`/`dns`/`timeout` 等）。
- `preflight_redis_connect` 使用 `build_redis_client`（继承 b687 的 `install_crypto_provider_once`）建立单次连接，`AsyncConnectionConfig` 设 `connection_timeout=5s`、`response_timeout=redis_cfg.command_timeout`；失败经 `fail_redis_init("preflight", ...)` 返回分类错误，不进入 `ConnectionManager` 重试。`init_redis` 成功预检后创建 `ConnectionManager` 并 `PING`，两层错误统一分类（`ConnectionManager`/`PING` 失败走 `fail_redis_init("connection_manager"/"ping", ...)`）。
- 新增单测：
  - `redis_init_failure_classifier_maps_tls_and_network_errors`：覆盖 `Internal` 源链与 `General` 纯文案两种 rustls 错误形态（`UnknownIssuer`/`NotValidForName`/`Expired`/`BadSignature`/`CertificateRequired`/`HandshakeFailure`）及 auth/refused/timeout/dns/other 归类。
  - `redis_init_failure_messages_are_stable_and_safe`：11 变体 code 唯一且文案携带自身 `[code]`，不含 `://` 与 `password=` 等敏感串。
- `#[ignore]` 真实握手测试 `redis_tls_it_real_handshake` 扩展：支持 `STEPBY_REDIS_TLS_IT_EXPECT=ok|reject`、`STEPBY_REDIS_TLS_IT_EXPECT_REASON`（断言结果消息含 `[code]`）、`STEPBY_REDIS_TLS_IT_EXPECT_MAX_MS`（reject 必须 ≤ 阈值），reject 成功打印 `REJECT verified: ... (Nms)`。

### 2.2 预存缺陷修复：`stepby-axum/src/service/mq_drivers.rs`

默认 feature `cargo test --lib` 编译失败 E0422（`MqKafkaConfig` not found，`_logs/b691_build_redis_tests.log`）。根因：tests 模块把 `use crate::config::settings::MqKafkaConfig;` 放在 `#[cfg(feature = "mq-kafka")]` 下，但默认 feature 测试也无条件使用该结构体（结构体本身所有 feature 均存在，仅驱动实现按 feature 编译）。修复：并入无条件导入 `use crate::config::settings::{MqConfig, MqKafkaConfig, MqNatsConfig, MqRabbitmqConfig};` 并加中文注释。回归 `mq_config_debug_redacts_broker_urls_and_nats_derived_names` 1 passed。

### 2.3 根仓 `scripts/redis_it_ci.sh`（新增，287 行 / 11189 bytes / LF / `bash -n` OK）

- 子命令 `run|up|test|down`；默认容器 `stepby-redis-it-tls`（127.0.0.1:16479，普通 TLS）、`stepby-redis-it-mtls`（16480，`--tls-auth-clients yes`）、`stepby-redis-it-badhost`（16481，服务端证书 SAN 仅 `DNS:localhost`）；拒绝连接测试端口 16499 固定无监听；镜像 `redis:7-alpine`（已有镜像，不额外拉外部服务）。
- 运行时 `openssl` 生成 CA / 服务端（SAN `DNS:localhost,IP:127.0.0.1`）/ 客户端 / 错 CA / 错主机名证书；三容器均 `--port 0 --tls-port 6379 --requirepass stepby-test-redis-password --save '' --appendonly no`，mTLS 追加 `--tls-auth-clients yes`；容器就绪用容器内 `redis-cli --tls --cacert /tls/ca.pem ... -h localhost` 轮询（非固定 sleep）。
- `run_case` 以 `cargo test --locked --lib db::redis::tests::redis_tls_it_real_handshake -- --exact --ignored --nocapture --test-threads=1` 执行环境变量矩阵，逐场景打印 `==> redis_it_ci: <name>` / `PASS [redis-it] <name>`；失败计数汇总，退出 trap 清理容器、端口与工作目录（`REDIS_IT_KEEP=1` 保留排障）；支持 `REDIS_IT_*` 覆盖端口/镜像/工作目录/前缀/超时。
- 9 场景：正向 `verify_full_upgrade`（`[redis.tls].mode=verify_full` + `ca_file` + url）、`url_rediss_ca`（`rediss://` URL + `ca_file`）、`mtls_ok`（强制 mTLS + client cert/key）；负向 `wrong_ca`、`url_without_ca`、`hostname_mismatch`、`mtls_missing_client_cert`、`wrong_password`、`connection_refused`，均以 `EXPECT_REASON` 断言诊断码并以 `EXPECT_MAX_MS` 断言 fail-fast（默认 `REDIS_IT_FAIL_FAST_MAX_MS=3500`）。

### 2.4 `.github/workflows/ci.yml`

- 顶部 `Jobs（14）`；`mq-integration` 后、`release-gate` 前新增 `redis-integration` job（name `Redis TLS integration (TLS / mTLS / startup diagnostics)`，`needs: [prepare, frontend-dist]`，ubuntu-latest，`timeout-minutes: 45`，9 steps：root checkout、pinned axum checkout、pinned vue checkout、download `frontend-dist` artifact、verify `index.html`、Rust stable、Swatinem/rust-cache key `redis-integration`、`cargo fetch --locked`、`bash scripts/redis_it_ci.sh run`，无额外 apt 步骤）。
- `release-gate.needs` 新增 `redis-integration` → 12 个阻断 job。
- 文档同步：`README.md`（14 job 列表 + 本地复现 `bash scripts/redis_it_ci.sh run` 指向 testing-guide b691 附录）、`deploy/README.md`（b691 诊断更新段、M4/CI 门禁 14 job / 18 处子仓 checkout / `frontend-dist` 消费清单加 `redis-integration` / 阻断 12 / 本地验证读数）、`CHANGELOG.md`、`TESTING.md`、路线图 E3/4.1/4.2、`stepby-axum/docs/testing-guide.md` 末尾 b691 附录、本报告与主台账 §100。

## §3 真实环境验证与排障记录

### 3.1 默认 feature 单测与格式

- `cargo test --locked --lib db::redis::tests:: -- --nocapture`：**4 passed / 0 failed / 1 ignored**（`_logs/b691_unit_redis3.log`，UNIT_EXIT=0；ignored 为真实握手测试）。4 passed = `redis_init_failure_classifier_maps_tls_and_network_errors`、`redis_init_failure_messages_are_stable_and_safe`、`connection_manager_timeouts_follow_application_config`、`default_command_budget_is_not_the_library_default`。
- `cargo test --locked --lib service::mq_drivers::tests::mq_config_debug_redacts_broker_urls_and_nats_derived_names -- --exact --nocapture`：1 passed（`_logs/b691_unit_mq_redact.log`，MQREDACT_EXIT=0）。
- `cargo fmt --all -- --check`：EXIT=0（`_logs/b691_fmt_final.log`）；`cargo clippy --locked --lib --tests -- -D warnings` 首跑 3 处告警同轮修复后 EXIT=0（5m23s，`_logs/b691_clippy.log`）。

### 3.2 真实 Docker Redis TLS/mTLS 矩阵

**最终全流程 `bash scripts/redis_it_ci.sh run`：9/9 PASS / EXIT=0**（`_logs/b691_redis_run.log`；测试后 `docker ps -a --filter name=stepby-redis-it` 为空）：

| 场景 | 方向 | 判据 / 诊断码 | 实测握手时延（cargo finished） |
|---|---|---|---|
| `verify_full_upgrade` | 正 | PING/SET/GET/DEL 成功（`verify_full` + CA） | 0.10s |
| `url_rediss_ca` | 正 | `rediss://` + CA 成功 | 0.06s |
| `mtls_ok` | 正 | 强制 mTLS + client cert 成功 | 0.08s |
| `wrong_ca` | 负 | `[redis.tls.ca_not_trusted]` | 51ms（0.05s） |
| `url_without_ca` | 负 | `[redis.tls.ca_not_trusted]` | 45ms（0.05s） |
| `hostname_mismatch` | 负 | `[redis.tls.hostname_mismatch]` | 46ms（0.05s） |
| `mtls_missing_client_cert` | 负 | `[redis.tls.client_certificate]` | 44ms（0.05s） |
| `wrong_password` | 负 | `[redis.auth_failed]` | 45ms（0.05s） |
| `connection_refused` | 负 | `[redis.connection_refused]` | 2030ms（2.03s） |

日志尾部：`redis_it_ci: 全部真实 Redis TLS 场景通过（正向 3 / 负向 6，均含细粒度诊断码与 fail-fast 校验）`、`RUN_EXIT=0`。上表为最终复跑读数（clippy 清理后再次执行 `run`）；此前一轮读数为正向 0.11s/0.07s/0.09s、负向 117/103/87/132/115/2051ms，诊断码与 fail-fast 结论一致。

### 3.3 排障与修正（均为真实证据驱动）

1. **首跑 `wrong_ca` 误判 `connection_refused`（`_logs/b691_redis_test1.log`）**：3 正向与 mTLS 正向通过，但错 CA 场景返回 `[redis.connection_refused]`。用 127.0.0.1 探针（`_logs/b691_probe_wrongca_ip.log`）197ms 得到正确的 `[redis.tls.ca_not_trusted]`。根因：脚本 URL 使用 `localhost`，Windows 解析双栈地址，redis-rs `select_ok` 并行连接多个地址，IPv6 拒绝连接（无监听）先于 IPv4 TLS 校验失败返回。修正：脚本全部连接 URL 统一改为 `127.0.0.1`（服务端证书 SAN 同时包含 `DNS:localhost,IP:127.0.0.1`；`badhost` 证书 SAN 仅 `DNS:localhost`，故用 127.0.0.1 连接仍触发主机名不符）。修正后 9/9 通过。
2. **分类器对 `Arc` 包装与 `General` 文案失效（首跑单测红）**：`classify_error_sources` 只沿 `source()` 下钻，但 redis-rs `RedisError::source()` 返回 `&Arc<dyn Error + Send + Sync>`（`Arc` 自身实现 `Error`），`downcast_ref::<io::Error>()` 失败；且 `ErrorRepr::General` 无 source 只有 Display 文案。另 rustls `Expired` 的 Display 为 `invalid peer certificate: Expired`（不含 `certificate expired`）。修正：抽 `classify_error_node`（拆 `Arc` + `io::Error::get_ref()`）与 `classify_error_text` 文案兜底，并用独立 rustc probe 验证 `Arc` 包装现象；单测覆盖 Internal 源链与 General 文案两种形态。
3. **Windows 拒绝连接耗时与 fail-fast 阈值**：本机 Windows 对 127.0.0.1:16499 拒绝连接约 2.05s（SYN 重试），`REDIS_IT_FAIL_FAST_MAX_MS` 初值 2500ms 余量过小，调至默认 **3500ms**（旧 b687 通用失败约 5.05s，仍可区分 fail-fast）。
4. **预存编译缺陷**：`MqKafkaConfig` 导入 feature 门控（见 §2.2）。

## §4 同类横向检索（四维，强制）

修复/改动落地后按 AGENTS 铁律 3 的四个维度全仓检索并逐点判定：

1. **同一判据（错误分类 / 诊断码 / 脱敏文案）**
   - 检索键：`RedisInitFailureKind`、`classify_redis_error`、`fail_redis_init`、`preflight_redis_connect`、`ConnectionManager::new_with_config`、`RedisError`、`Client::get_multiplexed_async_connection`。
   - 命中与判定：全仓 Redis 生产建连点仅 `src/db/redis.rs::init_redis`（启动主链）与 `build_redis_client`（PubSub/MQ Stream/配置校验共用）；`build_redis_client` 无直接握手分类需求，所有启动路径经 `init_redis` 继承 `preflight_redis_connect` + 分类；集成测试内 `redis::Client::open`（`integration_tests/sys_msg` 等）仅测试夹具不属启动诊断面，判定不同（不改）。`classify_error_node`/`classify_error_text` 为 redis 模块私有单源，无第二份副本；`fail_redis_init` 为唯一失败出口（preflight / connection_manager / ping 三阶段均经它）。同判据无未修同类点。
2. **同一入口（启动主链 / MQ / PubSub / 配置校验）**
   - 检索键：`init_redis(`、`build_redis_client(`、`mq_drivers.rs`、`MqKafkaConfig`。
   - 命中与判定：`AppInitializer::run` → `initialize` 调 `init_redis`；MQ Redis Stream 与 Pub/Sub 走 `build_redis_client`（b687 已确认 provider 单源）；配置校验 `settings.rs` 调 `build_redis_client`。本轮只改 `init_redis` 失败出口与测试导入，所有入口行为统一收敛到 `fail_redis_init` 安全文案；`mq_drivers.rs` 测试导入修复使默认 feature `cargo test --lib` 恢复可编译，不影响生产代码。无未修同类点。
3. **同一渲染分支（文档/CI 口径/诊断输出）**
   - 检索键：`Jobs（\d+）`、`13 job`、`14 job`、`release-gate`、`阻断`、`子仓 checkout`、`redis-integration`。
   - 命中与判定：`.github/workflows/ci.yml` 顶部注释、README.md（3 处）、deploy/README.md、TESTING.md、CHANGELOG.md、路线图、testing-guide 附录统一为 14 job / 18 处子仓 checkout / release-gate 12 阻断 / 新增 `redis-integration` 9 steps；`CHANGELOG.md`/`TESTING.md` 中 b690 历史条目保留当时 13 job 事实不改写（历史快照，非现行口径）。最终静态守卫见 §5。
4. **共享工具的全部调用方**
   - 检索键：`redis_it_ci.sh`、`redis_tls_it_real_handshake`、`install_crypto_provider_once`、`redact_credentials`。
   - 命中与判定：`scripts/redis_it_ci.sh` 仅根仓 CI 与本地共用（`redis-integration` job `bash scripts/redis_it_ci.sh run`），函数 `docker`/`host_path`/`cleanup`/`exit_guard`/`run_case` 均在脚本内单文件闭环；`redis_tls_it_real_handshake` 只被该脚本调用（`#[ignore]` 测试，手动/CI 均以 `EXPECT_REASON`/`EXPECT_MAX_MS` 参数化）；`install_crypto_provider_once` b687 已单源（`utils/tls.rs`，`build_redis_client` 与 `AppInitializer::run` 双点幂等调用，本轮未改）；`redact_credentials` 未改（b689 修复非 ASCII 截断，b691 未新增调用方）。`cargo fmt` 改动无调用方影响；`mq_drivers.rs` 仅测试导入语句。无同类遗漏。

## §5 验证与收尾

- 静态与 CI 守卫（最终脚本/CI 之后重跑记录于 `_logs/b691_guards_final.log`）：PyYAML 解析 14 jobs、`redis-integration` 9 steps、`release-gate.needs` 12；`ci_checkout_guard.py --selftest` + 本体 PASS；`ci_gate_coverage_guard.py --selftest` + 本体 PASS；`ci_lockfile_guard.py --selftest` + 本体 PASS。
- 代码质量：`cargo fmt --all -- --check` EXIT=0（`_logs/b691_fmt_final.log`）；`cargo clippy --locked --lib --tests -- -D warnings` 首跑 EXIT=101 抓到 3 处告警（`RedisInitFailureKind::ALL` dead_code、`AlertReceived` 嵌套 match 可合并、`classify_error_node` 与 `EXPECT_MAX_MS` 两处 collapsible if），同轮修复（`ALL` 改 `#[cfg(test)]`、合并 match 分支、`classify_error_node` 直接返回 `Arc` 递归结果、`EXPECT_MAX_MS` 改 `Option` 链）后复跑 **CLIPPY_EXIT=0 / 0 error / 0 warning（5m23s，`_logs/b691_clippy.log`）**；修复后重跑定向单测 4 passed / 1 ignored（`_logs/b691_unit_redis3.log`）与真实脚本 9/9 PASS（`_logs/b691_redis_run.log`，§3.2 表为最终读数）。
- 文档门禁：`python scripts/doc_num_guard.py` EXIT=0；`python scripts/run-gates.py --only doc` 提交前有未提交 `.md` diff **PASS 7 / FAIL 0 / UNRUN 0 / EXIT=0（184s，`_logs/b691_gates_doc_pre.log`）**；提交后按门禁设计复跑 **PASS 6 / FAIL 0 / UNRUN 1（仅 `docdelta` 因无未提交 `.md` 差异交回 UNRUN，退出码 1，83s，`_logs/b691_gates_doc_post.log`，如实记录）**。
- 悬挂提交：`python scripts/dangling_audit.py` 提交前后（`_logs/b691_dangling_pre.log` / `_logs/b691_dangling_post.log`），不得新增不可达提交；检查 root/axum/vue 三仓 stash/未合并分支/悬挂提交，有则合并处理。
- `git diff --check` 根仓与 axum 均为 0；所有改动文件 CRLF=0（LF 保持）。
- 三仓提交：`stepby-axum` 提交 `18ed37fba2cd4419eb5dc1cd5081f1eb6640d39c`（`18ed37f`，3 files / +577 / -26，含 `src/db/redis.rs`、`src/service/mq_drivers.rs`、`docs/testing-guide.md`）；根仓主提交 `f4d6148887d53882cb03080728706824802f0749`（`f4d6148`，10 files / +511 / -19，含 `scripts/redis_it_ci.sh` 100755、`.github/workflows/ci.yml`、README/deploy/CHANGELOG/TESTING/路线图/b691 报告/主台账 §100 与 gitlink `stepby-axum → 18ed37f`）；紧随 docs 哈希回填提交 `ac0f9cb362674955f96fb3033c8944d6577a9b34`（`ac0f9cb`）记录上述哈希；收尾文档提交补记提交后门禁（PASS 6 / FAIL 0 / UNRUN 1，退出码 1 仅 `docdelta`，`_logs/b691_gates_doc_post.log`）、`dangling_audit.py` EXIT=0（21 枚既有基线无新增，`_logs/b691_dangling_post.log`）、三仓 clean、stash=0、无未合并分支、gitlink 一致，不改代码/脚本；`_logs` 不提交；`stepby-vue` 零改动保持 `6e70799a80fc1546dae15e5f731991df2e66f32c`。

## §6 未覆盖边界与剩余项

- 多主机 Redis Cluster/Sentinel：当前应用为单端点 `ConnectionManager` 语义，需集群连接模型设计或外部代理，不在本轮范围。
- 真实云托管 Redis CA 差异：需外部账号/凭据（E2 同类外部前置），禁止 mock 冒充。
- 根仓远端 CI 实跑（E1）：根仓无 remote，`redis-integration`/`mq-integration` 仅完成本地脚本真实容器验证与 YAML 静态守卫；待远端 runner 配置后实跑。
- `localhost` 双栈主机在 redis-rs `select_ok` 并发连接下的错误归因可能受 IPv6/IPv4 竞态影响：生产建议显式配置可达地址/代理（脚本已统一 127.0.0.1 规避）。
- 默认只跑本会话定向测试，未跑全量（按每十轮全量节奏保留下一全量轮）。
