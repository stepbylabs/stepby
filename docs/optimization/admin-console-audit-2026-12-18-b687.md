# b687：E3 Redis TLS/mTLS 真实联调（rustls 进程级 CryptoProvider 缺陷修复 + 8 场景差分验证）

- 时间：2026-12-31（本机本地时间；容器内/UTC 日志跨到 2026-12-30 晚）
- 范围：`stepby-axum`（`src/utils/tls.rs`、`src/db/redis.rs`、`src/initialize/mod.rs`、`docs/testing-guide.md`、`docs/deployment.md`）；根仓文档（本报告、主台账 §96、`CHANGELOG.md`、`TESTING.md`、`deploy/README.md`、MQ 路线图 E3 进展）。`stepby-vue` 零改动。
- 前置：b649（基础设施 TLS/mTLS 配置与证书材料校验）、b685（MQ M4）、b686（UI E2E 补齐，三仓基线 root `c565f82` / axum `93be243` / vue `0af6901e`）。
- 结论：**b649 只覆盖了 Redis TLS 配置解析与材料校验，从未与真实 TLS Redis 做过握手级联调**；本轮用 3 台真实 Redis 7 TLS/mTLS 容器（非 mock）首跑即复现生产级真缺陷——依赖图同时启用 `aws-lc-rs` 与 `ring` 时，redis-rs 走 rustls 默认 builder 直接 panic、进程未监听即退出。已真实修复并完成 8 个场景（正向 3 + 负向 5）差分验证，全部通过；缓存/限流/会话/在线态/配置等共享态写入 Redis TLS 实例有键值证据，`/login` + `/getInfo` 业务链路全通。

## 1. 方案核查与比选

| 议题 | 候选方案 | 取舍与落地 |
| --- | --- | --- |
| 验证方式 | A. 只补单测看配置字段（b649 已做过，漏过真实握手）；B. 真实 TLS Redis 容器 + 多端点（普通 TLS / 强制 mTLS / 错误主机名证书）+ 差分负向场景；C. 依赖外部云 Redis | **选 B**：本机 Docker 可用且已有 `redis:7-alpine`；用 OpenSSL 生成测试 CA/服务端/客户端/错主机名/错 CA 证书；三个真实容器同密码，正向与负向只差证书材料或 URI，差分结论可归因，非 mock 替身 |
| CryptoProvider 修复策略 | A. 从依赖图去掉 `ring`（改动 sqlx/lettre 特性链，范围大且离线锁定）；B. 进程启动时一次性安装 `aws-lc-rs` 默认 provider（与既有显式 provider 同源、幂等、零依赖变更）；C. 只在 redis.rs 局部装 | **选 B + C 双保险**：`utils::tls::install_crypto_provider_once()` 以 `Once` 安装 `aws-lc-rs`（与 `build_rustls_client_config` / `outbound_client` 已显式使用的 provider 一致）；`AppInitializer::run` 入口先安装覆盖 main 进程所有默认 builder 路径，`build_redis_client` 入口再安装覆盖直接库调用/测试/其它入口；不修改 Cargo 特性与 Cargo.lock |
| 失败语义 | A. TLS 拒绝时继续启动降级；B. fail-closed 启动退出且日志不泄连接串/密码 | **选 B**：现有 `init_redis` 已有 5s 建连预算 + 通用错误文案（不输出 URL/密码）；本轮实测 4 个握手/信任拒绝场景均在预算内退出（rc=1、未监听、未 panic）；`disable` 与 `rediss://` 冲突在配置校验层即拒绝并点名冲突 |
| 回归固化 | A. 仅保留 `_logs` 临时脚本；B. 仓库内补单元测试 + `#[ignore]` 真实 TLS 集成测试（环境变量注入材料） | **选 B**：`utils::tls` 新增 provider 幂等单测；`db::redis::tests::redis_tls_it_real_handshake` 支持 `EXPECT` 取 `ok` 或 `reject` 由真实 `init_redis` 走 `build_redis_client` 握手并做 PING/SET/GET/DEL，全套命令与矩阵写入本报告 §4 与 `testing-guide.md` 附录，不依赖 `_logs` 私有脚本才能复现 |

## 2. 落地内容

- **`stepby-axum/src/utils/tls.rs`**：新增 `static RUSTLS_PROVIDER_INIT: Once` 与 `pub fn install_crypto_provider_once()`，`Once::call_once` 内调用 `rustls::crypto::aws_lc_rs::default_provider().install_default()`（忽略返回值：已由他人安装时保持现有默认 provider）；新增单测 `crypto_provider_install_is_idempotent_and_leaves_default_available` 连续调用两次并断言 `CryptoProvider::get_default().is_some()`。
- **`stepby-axum/src/db/redis.rs`**：`build_redis_client` 首行调用 `crate::utils::tls::install_crypto_provider_once()`（Redis TLS/mTLS 建连前必装）；新增 `#[ignore]` 真实集成测试 `redis_tls_it_real_handshake`（环境变量：`STEPBY_REDIS_TLS_IT_URL` 必填，`_MODE` 默认 `verify_full`，`_CA_FILE`/`_CERT_FILE`/`_KEY_FILE` 可空，`_EXPECT` 默认 `ok`；`ok` 走真实 `init_redis` + PING/SET/GET/DEL 往返，`reject` 断言 8s 内返回 Err（不接受成功或 panic））。
- **`stepby-axum/src/initialize/mod.rs`**：`AppInitializer::run` 第一行（加载配置之前）调用 `install_crypto_provider_once()`，覆盖主进程初始化及后续任何依赖默认 provider 的 TLS 客户端（SMTP/lettre 等）。
- **无其它行为/契约变更**：不新增依赖、配置项、环境变量、表、迁移、HTTP 路由、权限键或前端改动；`verify_full` 自动升级、`disable` 冲突拒绝、`url` 档材料约束均保持 b649 语义。

## 3. 真实环境、首跑缺陷与修复验证

- **证书与容器（临时，`_logs/b687_redis_tls`，不进仓）**：OpenSSL 生成 `ca.pem`、`server.pem`（CN=localhost，SAN `DNS:localhost, IP:127.0.0.1`）、`client.pem`（CN=stepby-client-b687）、`badhost.pem`（SAN 仅 `DNS:redis.internal`）、`wrong-ca.pem`。三台 `redis:7-alpine` 容器均挂载证书只读、`--port 0`、`--save '' --appendonly no`、密码 `tls-secret`：`stepby-test-redis-tls-b687`（`127.0.0.1:16379`，`--tls-auth-clients no`）、`stepby-test-redis-mtls-b687`（`127.0.0.1:16380`，`--tls-auth-clients yes`）、`stepby-test-redis-badhost-b687`（`127.0.0.1:16381`，服务端证书 SAN 仅 `redis.internal`）。生产四容器与 8080/主库未触碰。
- **隔离应用运行目录**：`_logs/b687_redis_tls/run`（b686 隔离库快照副本、端口 `18097`、cwd 固定以加载 `config/config.toml` 与 `data/stepby.db`，env 覆盖 `REDIS_URL`/`CACHE_MODE=redis`/`RATE_LIMIT_MODE=redis`/`REDIS_TLS_*`/`SERVER_HOST=127.0.0.1`/`SERVER_PORT=18097`/`SSO_ENABLED=true`；密码不写入日志）。
- **首跑真实缺陷**：修复前旧二进制在场景 A 启动阶段直接 `EXIT_EARLY rc=101`，`_logs/b687_redis_tls/run/a.stdout.log` 末尾：
  - `ERROR panic: src\main.rs:226: panic occurred location=...rustls-0.23.46\src\crypto\mod.rs:249:14`
  - `Could not automatically determine the process-level CryptoProvider from Rustls crate features. Call CryptoProvider::install_default() before this point...`
  - 根因：`cargo tree -e features -i rustls` 显示 rustls 同时启用 `aws-lc-rs` 与 `ring`；redis-rs 1.7.1 `connection.rs:1189` 使用 `rustls::ClientConfig::builder()` 依赖进程级默认 provider；此前 `outbound_client`/`utils::tls` 都显式 `builder_with_provider`，生产入口未安装默认 provider，导致真实 Redis TLS 必崩。修复后新二进制在场景 A 正常监听、登录成功。
- **场景矩阵（脚本输出原文见 `_logs/b687_redis_tls/run/*.stdout.log` 与命令汇总记录；全部真实启动进程）**：

| 场景 | 启动参数（mode / URL / 材料） | 预期 | 实测结果 |
| --- | --- | --- | --- |
| A `verify_full_upgrade` | `verify_full` / `redis://:tls-secret@localhost:16379/0` / CA=ca.pem | 成功（自动升级 rediss） | **PASS** `up=true login_code=200 getInfo=200 token=true` |
| B `url_rediss_ca` | `url` / `rediss://:tls-secret@localhost:16379/0` / CA=ca.pem | 成功 | **PASS** `up=true login_code=200 getInfo=200 token=true` |
| C `mtls_ok` | `verify_full` / `rediss://:tls-secret@localhost:16380/0` / CA=ca.pem + client.pem/client.key | 成功 | **PASS** `up=true login_code=200 getInfo=200 token=true` |
| D `mtls_missing_client_cert` | `verify_full` / `rediss://...:16380/0` / CA=ca.pem，无客户端证书 | 拒绝启动 | **PASS** `expected_fail rc=1`（5s 建连预算内退出，无 panic） |
| E `wrong_ca` | `verify_full` / `rediss://...:16379/0` / CA=wrong-ca.pem | 拒绝启动 | **PASS** `expected_fail rc=1`（5s 建连预算内退出） |
| F `hostname_mismatch` | `verify_full` / `rediss://...:16381/0` / CA=ca.pem（badhost 证书） | 拒绝启动 | **PASS** `expected_fail rc=1`（主机名校验生效） |
| G `url_without_ca` | `url` / `rediss://...:16379/0` / 无 CA | 拒绝启动（自签不在默认信任库） | **PASS** `expected_fail rc=1` |
| H `disable_conflict` | `disable` / `rediss://...:16379/0` | 配置层拒绝 | **PASS** `expected_fail rc=1`，日志含 `[redis.tls].mode = "disable" 与 redis.url 的 rediss:// 冲突` |

- **负向归因与日志观察**：D/E/F/G 日志末行为 `ERROR ... src\db\redis.rs:169: Redis 连接建立超时（>5s）...`，外层 Error 为通用文案；差分对照为同端点同密码同实现，仅变更 CA/客户端证书/主机名或缺失 CA 即失败，证明拒绝来自 TLS 信任/客户端认证/主机名校验而非连线或密码错误；配置冲突 H 在配置层即拒绝。失败路径均未出现 panic、未监听 `/health`、未输出连接串或密码。
- **共享态键值证据**：场景 A 后经 `redis-cli --tls --cacert /tls/ca.pem` 查 16379 `DBSIZE=20`，`--scan` 实见 `user_sessions:1:...`、`rate_limit:config:/login`、`rate_limit:0:127.0.0.1`、`online:<hash>`、`config:def:...`、`perm:user:1`、`tenant:*` 等键；场景 C 后 mTLS 实例 16380 `DBSIZE=19`（客户端证书 mTLS 通道实际承载登录/限流/会话写入）。说明 `redis` 缓存档与 `rate_limit` 档均真实走 TLS/mTLS Redis，而非仅初始化探活。

## 4. 同类横向检索（四维）

1. **同判据（rustls 默认 CryptoProvider）**：全仓 `src` 检索 `ClientConfig::builder|ServerConfig::builder|CryptoProvider|install_default|builder_with_provider|rustls::`：
   - `utils/tls.rs::build_rustls_client_config`、`common/outbound_client.rs::bundled_client_config`、`build_h2_rustls_config`（OTLP gRPC 复用）均显式 `builder_with_provider(aws_lc_rs)`；`service/siem_export_service.rs` 的 TLS 来自 `utils::tls::build_rustls_client_config`；无其它生产侧 `.builder()` 默认 provider 调用点。
   - 外部 crate 中唯一确认走默认 builder 的生产 TLS 路径是 redis-rs `connection.rs:1189`（本轮复现）；其它依赖（lettre/sqlx）在 `AppInitializer::run` 入口安装之后才运行，均被进程级 provider 覆盖。
   - 测试内 `service/mailer_service.rs::b659_tls_acceptor` 与 `integration_tests/siem.rs::tls_acceptor` 已有局部 `install_default()`（测试自包含，不会影响生产行为）；未改其现有契约。
2. **同入口（Redis 客户端/连接构造）**：全仓检索 `build_redis_client|init_redis(|redis::Client::|ConnectionManager::new|get_connection_manager|multiplexed_connection`：
   - 生产调用点全部收口：`initialize/mod.rs:680 init_redis`、`initialize/mod.rs:683` Pub/Sub 专用 `build_redis_client`、`service/mq_service.rs:173` Redis Stream publisher `build_redis_client`、`config/settings.rs:1252` 启动配置校验 `build_redis_client`；B 轮登录/限流验证了 cache/rate_limit 两档真实连接，其余 Pub/Sub 与 MQ Stream 共用同一构造函数并自动继承 provider 安装。
   - `integration_tests/sys_msg.rs:2369` 的 `redis::Client::open` 仅为测试内本机明文 Redis 客户端的双实例夹具（非生产路径、无 TLS）。
3. **同渲染/拒绝分支**：前端零改动（无需浏览器构建）；启动失败分支（TLS 证书链/主机名/mTLS/无 CA/disable 冲突）在本轮矩阵全部覆盖；错误日志不泄 URL 密码的既有脱敏口径在 4 个失败场景实测保持。
4. **同共享工具调用方**：`install_crypto_provider_once()` 统一入口被 `AppInitializer::run`、`build_redis_client` 两处调用，`Once` 保证幂等且不覆盖已有安装（`let _ = install_default()`）；`tls.rs` 单测、`redis.rs` ignored 集成测试均复用生产路径；无新增配置/依赖/表/路由/权限/前端改动。

## 5. 验证与收尾

- **编译**：`cargo build --offline --bin stepby-axum`（新源码）Finished dev profile（6m32s，`_logs/b687_build.log`）；新 `stepby-axum.exe` 时间戳 2026-12-31 02:39:08，随后完成 A–H 全矩阵。
- **Rust 定向单测**：`cargo test --offline --lib utils::tls::tests` **4 passed / 0 failed（0.01s，`_logs/b687_unit_tls.log`）**，含新增 `crypto_provider_install_is_idempotent_and_leaves_default_available`；`cargo test --offline --lib db::redis::tests` **2 passed / 0 failed / 1 ignored（0.00s，`_logs/b687_unit_redis.log`）**（原有两条超时契约单测通过，ignored 为真实 TLS 集成测试）；`cargo test --offline --lib config::settings::b649_tls_validation_tests::redis_tls_mode_conflicts_are_rejected_and_verify_full_upgrades -- --exact` **1 passed / 0 failed（0.06s，`_logs/b687_settings_tls.log`）**。库测试二进制编译 Finished test profile（10m19s，`_logs/b687_test_build.log`，0 error / 0 compiler warning）。
- **`#[ignore]` 真实 TLS 集成测试（走生产 `build_redis_client` → `init_redis` 同一路径）**：`cargo test --offline --lib db::redis::tests::redis_tls_it_real_handshake -- --ignored --exact` 在 6 组环境变量下逐一实跑全部 PASS（`_logs/b687_it_verify_full.log`、`b687_it_mtls_ok.log`、`b687_it_mtls_missing.log`、`b687_it_wrong_ca.log`、`b687_it_badhost.log`、`b687_it_no_ca.log`）：`EXPECT=ok` 的 `verify_full`（PING/SET/GET/DEL 往返 0.21s）与 mTLS（0.10s）成功；`EXPECT=reject` 的 mTLS 缺客户端证书（5.02s）、错 CA（5.06s）、错主机名（5.04s）、无 CA（5.07s）均在 8s 断言窗口内返回 Err 且无 panic。
- **格式/静态**：`cargo fmt --all -- --check` EXIT=0（`_logs/b687_fmt.log`）；`python scripts/config_parity_scan.py --gate` EXIT=0（结构体 49 / 代码键 240 / 模板键 212，已知路径 240 / 开放前缀 1，`_logs/b687_config_parity.log`）；`python scripts/doc_num_guard.py` EXIT=0（限流 80 等手册数字与代码事实一致，`_logs/b687_doc_num_guard.log`）；`python scripts/openapi_route_audit.py` EXIT=0（文档出口 495 / 声明 495 / 响应契约 495 / 运行面 path 419，`_logs/b687_openapi.log`）。- **Clippy 与连带预置修复**：`cargo clippy --offline --lib --tests --bins -- -D warnings` 首跑 EXIT=101（`_logs/b687_clippy.log`），唯一错误为既有 b685 测试代码 `src/service/mq_drivers.rs:521` 的 `clippy::field_reassign_with_default`；按 clippy 建议改为完整结构体字面量 + `..Default::default()`（语义不变），复跑 **CLIPPY_RC=0 / 0 error / 0 clippy warning（7m59s，`_logs/b687_clippy2.log`**；仅 cargo 对 3 个依赖 crate 的增量缓存 GC 提示，非编译 lint）。连带验证：`cargo test --offline --lib service::mq_drivers::tests::mq_config_debug_redacts_broker_urls_and_nats_derived_names -- --exact` **1 passed / 0 failed（4m23s 重编译，`_logs/b687_mq_debug_test.log`）**。
- **文档门禁**：`python scripts/run-gates.py --only doc` 预跑 **PASS 7 / FAIL 0 / UNRUN 0（119s，EXIT=0，`_logs/b687_gates_doc_pre.log`）**（docgate/dupdoc/docdeltasynth/docdelta/metricsdoc/docnumsynth/docnum 全绿）；哈希回填后终跑 **PASS 7 / FAIL 0 / UNRUN 0（94s，EXIT=0，`_logs/b687_gates_doc2.log`）**。
- **悬挂审计与三仓提交**：提交前 `python scripts/dangling_audit.py` EXIT=0（20 枚既有基线无新增，`_logs/b687_dangling_pre.log`）；`stepby-axum` 提交 `0d39241d6e29fa3550c51f8cfce183e6f559ce7b`（`0d39241`，6 files / +131 / -9，含代码、测试、testing-guide/deployment 文档及 `src/service/mq_drivers.rs` 预置 Clippy 修复）；`stepby-vue` 无改动保持 `0af6901ede60cd6e76fd7380685d563b9f1ec18a`；root 主提交 `62fcff0aad1804b77c26d74bb90713f06f95a1c5`（`62fcff0`，7 files / +103 / -7，含 gitlink `stepby-axum → 0d39241`、本报告、主台账 §96、CHANGELOG、TESTING、deploy README、MQ 路线图）；提交后 `python scripts/dangling_audit.py` EXIT=0（20 枚既有基线无新增、无 lint-staged 备份，`_logs/b687_dangling_post.log`），三仓 clean、stash=0、gitlink 一致；本段哈希与终跑门禁回填随紧随的 docs 提交落地。
- **清理**：三台临时容器 `stepby-test-redis-tls-b687` / `stepby-test-redis-mtls-b687` / `stepby-test-redis-badhost-b687` 已 `docker rm -f`（`_logs/b687_container_cleanup.log`，RM_RC=0，`LEFTOVER=[]`）；生产四容器 `stepby-backend`（healthy）/ `stepby-frontend` / `stepby-postgres-prod`（healthy）/ `stepby-redis-prod`（healthy）保持运行；端口 18097 无监听、无 b687 探针进程残留；测试证书/隔离目录/日志仅保留在 `_logs`（未进仓）。

## 6. 未覆盖边界与剩余项

- 本轮为单机三容器/单端点 `ConnectionManager` TLS 联调，不包含多主机跨网络 Redis Cluster/Sentinel 拓扑（应用当前单端点连接模型未改，无集群路由语义）；也不包含云托管 Redis（如 ElastiCache/MemoryDB）的真实 CA 差异验证。
- 负向 TLS 握手失败日志目前表现为 5s 建连预算后的通用超时文案；底层 rustls 握手拒绝原因未单独上抛（现有 `ConnectionManager` 重试与防泄密文案共同决定），满足 fail-closed 与脱敏，但不提供细粒度诊断码——后续如需排障可另立项增强，不在本轮改契约。
- E1（远端 CI 实跑）、E2（真实外部账号/试点验收）、Kafka TLS/SASL、R3/R4/R5/R6、E3 剩余边界（真实多主机集群拓扑、F167 租户 403/菜单不可见浏览器面、F168 WebSocket `siteMessage` 实时刷新 Navbar 角标浏览器面）仍未完成；本轮按惯例只跑本会话定向测试，未跑全量（按十轮节奏留待下一全量轮）。
