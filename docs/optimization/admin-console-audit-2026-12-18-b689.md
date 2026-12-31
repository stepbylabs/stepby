# b689：Kafka TLS/SASL（四协议枚举 + PLAIN/SCRAM-SHA-256/512 + CA/mTLS + 安全校验/脱敏/密钥注入 + 真实多协议 Kafka 3.9.0 联调）

- 时间：2026-12-31
- 范围：`stepby-axum`（`src/config/settings.rs`、`src/config/external_secrets.rs`、`src/service/mq_drivers.rs`、`Cargo.toml`/`Cargo.lock`、`config/config.toml.example`、`src/config/config_schema.rs`）+ 根仓文档（本报告、主台账 §98、`CHANGELOG.md`、`TESTING.md`、`deploy/README.md`、MQ 路线图）。
- 前置：b688（三仓基线 root `b65de5f` / stepby-axum `0d39241` / stepby-vue `6e70799a`）；b685 首版 Kafka 驱动（仅 PLAINTEXT）。
- 结论：**Kafka 驱动已从「仅 PLAINTEXT」升级为完整 TLS/SASL 能力并保持默认关闭行为等价**——`security_protocol = plaintext | ssl | sasl_plaintext | sasl_ssl`（默认 `plaintext`），SASL 机制 `plain | scram-sha-256 | scram-sha-512` 必须显式配置，支持自定义 CA、mTLS 客户端证书/加密私钥口令，以及 `MQ_KAFKA_*` 环境变量与 `[secrets]` 两个新受管密钥注入；配置层对非法枚举/未启用却配置对应字段/缺机制或凭据/证书私钥不成对或不可读全部 fail-closed 拒绝，Debug/启动摘要/错误只暴露协议、机制与文件名，口令/用户名/绝对路径均掩码。真实 Apache Kafka 3.9.0 多监听器 broker 下 5 正向（PLAINTEXT、SSL mTLS、SASL_PLAINTEXT PLAIN、SASL_PLAINTEXT SCRAM-SHA-256、SASL_SSL SCRAM-SHA-512+mTLS）+ 3 负向（错口令、错 CA、缺客户端证书）**8/8 通过**，并顺带修复共享错误脱敏函数 `redact_credentials` 非 ASCII 字符边界截断 panic 的预存缺陷。

## 1. 方案核查与比选

| 议题 | 候选方案 | 取舍与落地 |
| --- | --- | --- |
| 原生 TLS/SASL 依赖 | A. `rdkafka` `ssl-vendored` + 系统 Perl；B. 系统 OpenSSL 开发库 + `sasl2-sys` vendored；C. 不引入 SASL 仅做 TLS | **选 B**：本机验证 A 因系统 Perl 缺 `Locale::Maketext::Simple` 且 GitHub/NuGet 拿不到可用 Strawberry Perl 失败；C 不满足 SCRAM/PLAIN 需求；B 在 Windows 用 VS Developer PowerShell（nmake/cl）+ OpenSSL 开发库（`OPENSSL_DIR`/`DEP_OPENSSL_ROOT`）可离线/在线真实构建，Linux 需 make/gcc/OpenSSL dev，且 `mq-kafka` 仍为可选 feature，默认构建零影响。`rdkafka` features 增 `ssl`/`sasl`，新增 optional `sasl2-sys`（vendored + plain + scram）。 |
| 配置形态 | A. 单条 JAAS/连接串塞全部凭据；B. 显式分字段 + 枚举 + 可选环境变量/密钥文件 | **选 B**：JAAS 单串易在日志/错误回显凭据且难以分字段校验；显式字段让枚举 fail-closed、口令可独立走 `[secrets]`/环境变量、Debug/摘要可逐字段掩码；默认 `security_protocol=plaintext` 与 b685 逐字段等价。 |
| 默认与校验严格度 | A. 启用 TLS/SASL 时自动默认 PLAIN、缺省信任系统 CA；B. SASL 机制必须显式、TLS 开关必须显式、CA 可留空用系统信任库，其余配置矛盾一律拒启 | **选 B**：SASL 机制隐式默认会掩盖拼写/协议错配；CA 留空沿用系统信任库是 TLS 常规预期；但未启用 SASL/TLS 却写 `sasl_*`/`ssl_*`、`ssl_certificate_location`/`ssl_key_location` 不成对、`ssl_key_password` 无 key、`ssl_ca_location`/证书不可读或私钥不匹配、SASL 缺机制/用户名/口令、broker 地址内嵌 `user:pass@` 均拒绝启动（错误只含文件名/字段名，不含口令或绝对路径）。 |
| 私钥口令与校验 | A. 所有私钥统一用 rustls 解析（加密私钥无法解析会误拒）；B. 无口令时用 `build_rustls_client_config` 做真实 CA+证书+私钥配对校验；有口令时用 `load_cert_chain` + `read_pem_bytes` 校验可读，具体解密交 librdkafka/OpenSSL | **选 B**：rustls 不支持加密 PEM 私钥，不能把合法运维形态拒掉；但无口令路径仍做真解析与配对校验，有口令路径至少校验文件可读与成对。 |
| 客户端安全参数 | A. 依赖 librdkafka/OpenSSL 默认；B. 启用 TLS 时显式设置 `ssl.endpoint.identification.algorithm=https`、`enable.ssl.certificate.verification=true`、`ssl.ca.location`/mTLS 证书/私钥/口令 | **选 B**：显式锁定主机名校验与证书链校验，避免不同平台默认差异造成降级；Broker 地址校验拒内嵌凭据，防 Debug/日志泄露；错误统一 `redact_credentials` + 原始口令替换为 `***`。 |
| 联调环境 | A. 仅配置单测/编译；B. 启动真实多监听器 Kafka 3.9.0 KRaft（PLAINTEXT/SSL mTLS/SASL_PLAINTEXT/SASL_SSL），自签 CA+服务端/客户端证书、PLAIN 用户与 SCRAM-SHA-256/512 凭据，正负向真实收发 | **选 B**：b685 的 PLAINTEXT 集成测试只覆盖单协议；本轮真实 broker 验证五项正向和三项负向，且以 outbox `dispatch_once` → publisher → 独立 consumer 校验 payload/key，避免 mock。 |

## 2. 落地内容

- **`src/config/settings.rs`**：
  - 新增 `MqKafkaSecurityProtocol`（`Plaintext|Ssl|SaslPlaintext|SaslSsl`，`ALL`、`parse` trim+大小写不敏感、`as_str`/`uses_tls`/`uses_sasl`，默认 `plaintext`）与 `MqKafkaSaslMechanism`（`Plain|ScramSha256|ScramSha512`，`ALL`、`parse`/`as_str`/`librdkafka_name`）。
  - `MqKafkaConfig` 扩展 8 个安全字段（`security_protocol`、`sasl_mechanism`、`sasl_username`、`sasl_password`、`ssl_ca_location`、`ssl_certificate_location`、`ssl_key_location`、`ssl_key_password`）；手写 `Debug` 掩码 broker URL/用户名/两个口令/私钥口令，路径经 `utils::tls::file_label` 只留文件名；`Default` 同步。
  - `validate_mq_kafka_security` 接入 `MqConfig::validate_self` 的 Kafka 分支（非法协议、plaintext/ssl 下配置 SASL 字段、sasl_* 下配置 ssl_*、缺机制/用户名/口令、控制字符/CHANGE_ME、证书私钥不成对、key_password 无 key、CA/证书/私钥不可读或私钥与证书不匹配均 fail-closed）；broker 校验加强：拒 `@` 与 `/`、`?`、`#`（禁止内嵌凭据/URL 路径）。
  - `apply_env_overrides` 新增 `MQ_KAFKA_SECURITY_PROTOCOL`、`MQ_KAFKA_SASL_MECHANISM`、`MQ_KAFKA_SASL_USERNAME`、`MQ_KAFKA_SASL_PASSWORD`、`MQ_KAFKA_SSL_CA_LOCATION`、`MQ_KAFKA_SSL_CERTIFICATE_LOCATION`、`MQ_KAFKA_SSL_KEY_LOCATION`、`MQ_KAFKA_SSL_KEY_PASSWORD`（口令保留原始内容，非敏感项空白不覆盖），并加单测 `test_mq_kafka_security_env_override`。
  - `public_target_summary` Kafka 分支改为 `brokers=N,topic=...,protocol=<as_str>`，SASL 时追加 `,mechanism=<as_str>`（不含用户名/口令）。
- **`src/config/external_secrets.rs`**：`SECRET_FILE_NAMES` 6→8 新增 `mq_kafka_sasl_password`、`mq_kafka_ssl_key_password`；`ResolvedSecrets`、`set`/`is_empty`/`apply_resolved` 同步写回 `settings.mq.kafka.*` 并计入 `resolved_secret_key_names`；扩展 `file_provider_reads_mq_broker_urls_without_logging_values` 断言 file 注入与 `Debug` 不泄露。
- **`src/service/mq_drivers.rs`**：
  - 新增 `build_kafka_client_config(cfg)`（brokers、`security.protocol`；TLS 时显式主机名校验/证书链校验与 CA/mTLS 证书/私钥/口令；SASL 时机制/用户名/口令）；`KafkaPublisher` 持有 `cfg: MqKafkaConfig` 并在 `new`/`publish` 错误出口经 `sanitize_kafka_error` 脱敏（先按原文把 SASL/私钥口令替换为 `***`，再走 `redact_credentials` 做 URL userinfo 脱敏与 240 字节截断，避免口令跨截断点留下前缀）。
  - 修复共享 `redact_credentials` 的 `String::truncate(240)` 非字符边界 panic（错误串含中文/非 ASCII 且超过 240 字节时会把可恢复错误升级为进程崩溃），改为回退到最近字符边界截断并补单测。
  - 单测：扩展 `mq_config_debug_redacts_broker_urls_and_nats_derived_names`（Kafka 口令/用户名/绝对路径不泄露、保留 `ca.pem` 文件名）；`kafka_provider_is_compiled_and_config_is_strict` 默认摘要断言；新增 `kafka_security_config_is_strict_and_fail_closed`（非法枚举/字段矛盾/缺材料/不成对/加密口令无 key/合法组合/摘要 mention mechanism/broker 内嵌凭据拒绝/错误不含口令）；新增 `kafka_error_sanitization_masks_secret_before_truncation`（口令前缀跨 240 字节截断点必须先整体掩码，不得残留 `secret-tail` 前缀）。
  - 集成测试：`kafka_it_config` 读取 `MQ_IT_KAFKA_*`（brokers + 可选 protocol/mechanism/username/password/CA/cert/key/key_password，默认 plaintext）；正向 `mq_driver_it_kafka_outbox_publish_acks_all_and_consume` 改用它且 consumer 共用 `build_kafka_client_config`；新增 `#[ignore]` 负向 `mq_driver_it_kafka_security_rejects_bad_credentials`（`MQ_IT_KAFKA_NEGATIVE_MODE=wrong_password|wrong_ca|missing_client_cert`，断言配置校验通过但真实发布/建连必须失败且不回显口令）。
- **`Cargo.toml`/`Cargo.lock`**：`mq-kafka = ["dep:rdkafka","dep:sasl2-sys"]`；`rdkafka` features 增 `ssl`/`sasl`；新增 optional `sasl2-sys 0.1.22`（`default-features=false, features=["vendored","plain","scram"]`），注释写明 Linux/Windows 构建前置。
- **`config/config.toml.example` 与 `src/config/config_schema.rs`**：`[mq.kafka]` 新增 8 字段与安全配置说明；`python scripts/config_parity_scan.py --emit-schema` 重生成，已知路径 240→**248** / 开放前缀 1；`--gate` 通过（结构体 49 / 模板键 220）。

## 3. 真实环境与验证过程

- **真实测试 broker（`_logs/b689_kafka_tls/`，不进仓）**：本机 Apache Kafka 3.9.0 KRaft（Java 25），`_logs/b689_kafka_tls/server.properties` 五个监听器：CONTROLLER `127.0.0.1:19091`、PLAINTEXT `127.0.0.1:19092`、SSL `127.0.0.1:19093`（`ssl.client.auth=required` mTLS）、SASL_PLAINTEXT `127.0.0.1:19094`、SASL_SSL `127.0.0.1:19095`（mTLS + SASL）；自签 CA/服务端/客户端/另一不受信 CA 证书（`_logs/b689_kafka_tls/certs/`），服务端证书 SAN 覆盖 `DNS:localhost, IP:127.0.0.1`；PLAIN 测试用户与 SCRAM-SHA-256/512 用户在 `kafka-storage format --add-scram` 写入。
- **首跑环境问题（非产品缺陷）**：首次 SSL 测试以 `localhost:19093` 连接时 broker 未记录客户端连接，5s 后 outbox 重试；定位为 Windows `localhost` DNS 返回 `::1` 在前而 Kafka 监听只绑定 IPv4 `127.0.0.1`，librdkafka 走 IPv6 连接被拒。将测试 broker 的 SSL/SASL_SSL 的 `listeners`/`advertised.listeners` 改为 `127.0.0.1`（证书 SAN 同时含 IP，主机名校验仍生效）后通过；非产品代码改动。
- **首跑负向夹具问题（测试口径）**：`missing_client_cert` 首跑报「正配置需先带客户端证书（mTLS）」是命令未把正配置的 `MQ_IT_KAFKA_SSL_CERTIFICATE_LOCATION`/`MQ_IT_KAFKA_SSL_KEY_LOCATION` 传入测试夹具（被测代码先断言正配置具备 mTLS 材料再清空）；补齐环境变量后通过，非产品缺陷。
- **真实多协议联调（最终构建二进制、真实 outbox `dispatch_once` + producer + 独立 StreamConsumer）**：
  - PLAINTEXT（19092）：`_logs/b689_it_plaintext.log` **1 passed / 0 failed**（1.14s，key=`tenant.created:7`、payload JSON 与 topic 校验）。
  - SSL mTLS（19093 + ca/client cert/key）：`_logs/b689_it_ssl_mtls.log` **1 passed / 0 failed**（1.07s）。
  - SASL_PLAINTEXT PLAIN（19094）：`_logs/b689_it_sasl_plain.log` **1 passed / 0 failed**（0.66s）。
  - SASL_PLAINTEXT SCRAM-SHA-256（19094）：`_logs/b689_it_sasl_scram256.log` **1 passed / 0 failed**（0.66s）。
  - SASL_SSL SCRAM-SHA-512 + mTLS（19095）：`_logs/b689_it_sasl_ssl_mtls.log` **1 passed / 0 failed**（0.71s）。
  - 负向错口令（SASL_SSL SCRAM-SHA-512 19095）：`_logs/b689_neg_wrong_password.log` **1 passed / 0 failed**（5.17s，拒投递且错误串不含口令）。
  - 负向错 CA（SSL 19093，CA 换为 `wrong-ca.crt`）：`_logs/b689_neg_wrong_ca.log` **1 passed / 0 failed**（5.14s）。
  - 负向缺 mTLS 客户端证书（SSL 19093，清空 cert/key）：`_logs/b689_neg_missing_client_cert.log` **1 passed / 0 failed**（5.12s）。
- **Rust 定向单测**：`cargo test --features mq-kafka --lib kafka -- --nocapture --test-threads=1` 在最终源码上结果见 `_logs/b689_unit_kafka_final.log`（**4 passed / 0 failed / 2 ignored**：env 覆盖、Kafka 严格校验、TLS/SASL fail-closed 单测、错误串先掩码口令再截断单测；两条 `#[ignore]` 为真实 broker 集成测试）；另跑 `redact_credentials_masks_userinfo_only`（含多字节边界回归）、`mq_config_debug_redacts_broker_urls_and_nats_derived_names`、`file_provider_reads_mq_broker_urls_without_logging_values` 各 1 passed（日志 `_logs/b689_unit_extra_tests.log`）；最终多协议联调使用最终二进制复跑结果见 §3 上条。
- **构建/静态检查**：`cargo fmt --all -- --check` EXIT=0；`config_parity_scan.py --gate` EXIT=0（248 已知路径 / 1 开放前缀，结构体 49 / 模板键 220）；`doc_num_guard.py` EXIT=0（限流 80）；默认 feature `cargo check --offline --lib` EXIT=0（`_logs/b689_check_default.log`）；`cargo clippy --offline --features mq-kafka --lib --tests -- -D warnings` 首跑抓到两处 `useless_format!`（`mq_drivers.rs` 集成测试里的主题字面量，其中一处在 b685 既有测试内，随本特性首次 clippy 暴露），修复并把 `sanitize_kafka_error` 调整为「先掩码口令再截断」后复跑 **EXIT=0 / 0 warning / 0 error（5m38s，`_logs/b689_clippy2.log`）**；文档门禁终跑见主台账 §98 收尾记录。

## 4. 同类横向检索（四维）

1. **同判据（安全协议/配置判据）**：全仓检索 `security.protocol`、`ClientConfig::new`、`ClientConfig::set`、`MqKafkaSecurityProtocol`、`plaintext`（`stepby-axum/src`），唯一 Kafka 客户端构造点在 `src/service/mq_drivers.rs::kafka::build_kafka_client_config`；生产路径与独立 consumer 集成测试均复用它，没有第二处硬编码 `plaintext`；RabbitMQ 用 `amqp://|amqps://` URL + rustls、NATS 用 `nats://|tls://` URL + async-nats，无同类 `security_protocol/sasl_mechanism` 字段与 Kafka 不同入口，未发现同缺陷点。配置校验为唯一入口 `validate_mq_kafka_security`（由 `MqConfig::validate_self` 调用），非法协议/字段矛盾全部 fail-closed。另检索 `MqConfig` 全部派生展示点（Debug、`public_target_summary`、env 覆盖、external_secrets、schema/template）均已同步。
2. **同入口（写/读/注入路径一致性）**：`KafkaPublisher::new` 与 `publish` 两处错误出口共用 `sanitize_kafka_error`；集成测试 consumer 与生产 producer 共用 `build_kafka_client_config`；口令注入 3 条入口（`config.toml` 字段、`MQ_KAFKA_*` env、`[secrets]` file/vault → `external_secrets`）最终都落到 `settings.mq.kafka.sasl_password`/`ssl_key_password` 同一字段，校验唯一；启动摘要与 Debug 共用同一份配置对象，不存在旁路读取。
3. **同渲染分支（日志/错误/摘要展示）**：`MqKafkaConfig` 手写 Debug 掩码口令、用户名、broker URL 及证书绝对路径（只留 `file_label` 文件名）；`public_target_summary` 只显示 brokers 数量、topic、protocol、mechanism（不含用户名/口令）；配置校验错误只报字段名/文件名；`sanitize_kafka_error` 先按原文替换 SASL/私钥口令再经 `redact_credentials` 脱敏截断（并有跨 240 字节截断点回归单测）；测试断言 Debug 不含用户名/口令/绝对路径、错误不含口令。
4. **共享工具全部调用方**：本次复用的 `redact_credentials` 被 RabbitMQ/Kafka/NATS/Redis Stream 全部错误出口调用；其 `String::truncate(240)` 非字符边界 panic 是共享预存缺陷，修复后对全部驱动同时生效，并新增多字节边界回归单测（`redact_credentials_masks_userinfo_only` 扩展）；复核其所有调用点（搜索 `redact_credentials(`）语义不变，仅截断更安全。复用 `utils::tls::{file_label, build_rustls_client_config, load_cert_chain, read_pem_bytes}` 未改签名/行为，调用方仅新增 Kafka 校验；`Cargo.toml` 仅给 `mq-kafka` 增加 optional 依赖，默认 feature 不受影响；`config_schema.rs` 由脚本生成未手改。

## 5. 验证与收尾

- 单测/集成测试结果、真实 broker 矩阵、格式/配置门禁结果见 §3 与 `_logs/b689_*` 日志。
- 文档同步：本报告、主台账 §98、`CHANGELOG.md`、`TESTING.md`、`deploy/README.md`（Kafka 安全字段/env/[secrets]/构建前置说明）、`docs/optimization/message-queue-roadmap-2026-12-25.md`（R1 M4 Kafka TLS/SASL 边界闭环、剩余仅远端 CI 容器化）、`stepby-axum/docs/testing-guide.md` b689 附录。
- 收尾：测试 broker 进程停止（端口 19091–19095 释放）；`_logs/b689_*` 测试产物保留备查、不进仓；`dangling_audit.py` 检查与三仓提交见主台账 §98 收尾记录。

## 6. 未覆盖边界与剩余项（按推荐顺序）

1. E1 远端 CI 实跑 / M4 CI 容器化（P1，根仓无 remote，需远端 runner 与 Docker/Redis/Helm/浏览器环境）。
2. E2 真实外部账号/平台凭据/试点用户验收（P1，业务方前置，禁止 mock/夹具冒充外部验收）。
3. E3 多主机跨网络 Redis Cluster/Sentinel 拓扑（P2，需应用集群连接模型或外部代理；云托管 CA 差异与握手失败细粒度诊断）。
4. R3 ABAC/OPA、R4 云 KMS SDK、R5 高级 BPMN/BI（P3，需产品/外部凭据立项）；R6 NL2SQL 暂缓。
5. Kafka 侧剩余边界：本机真实 broker 联调覆盖 PLAINTEXT/SSL mTLS/SASL_PLAINTEXT(PLAIN/SCRAM-SHA-256)/SASL_SSL(SCRAM-SHA-512+mTLS) 与错口令/错 CA/缺客户端证书；未覆盖加密私钥真实握手、Kerberos/GSSAPI、OAuthBearer 与远端托管 Kafka CA 差异；这些非本轮承诺范围，默认只跑本会话相关测试未跑全量。
