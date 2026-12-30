# b685：RabbitMQ / Kafka / NATS JetStream 可选外部 MQ 驱动（R1 M4）

- 时间：2026-12-31（本机本地时间；UTC 日志为 2026-12-30 晚）
- 范围：`stepby-axum`（`Cargo.toml`/`Cargo.lock`、`config/settings.rs`、`config/config_schema.rs`、`config/external_secrets.rs`、`config/config.toml.example`、`initialize/helpers.rs`、`service/mod.rs`、`service/mq_drivers.rs` 新建、`service/mq_service.rs`、`service/mq_admin_service.rs` 注释）、`stepby-vue`（`src/api/monitor/mq.ts` 注释）、根仓文档（报告/主台账/路线图/CHANGELOG/deploy README/testing-guide）
- 前置：b682 M1–M3、b684 M5；三仓基线 root `6fb5221` / axum `619d836` / vue `83bd0ac7`
- 结论：**R1 M4 已闭环，MQ 路线图全部阶段（M1–M5）完成**。三个外部 broker 驱动按独立 Cargo feature 条件编译并默认不编入；未编译 feature 启动 fail-closed 点名 feature；配置经 env / `[secrets]` 注入且 Debug/日志掩码；三驱动对真实 RabbitMQ 3.13 / Kafka 3.9 KRaft / NATS JetStream 全部集成验证通过（非 mock）。真实 broker 联调抓到并修正一个导致消息静默丢失的 RabbitMQ 通配符缺陷（`>`→`#`）。

## 1. 方案核查与比选

| 议题 | 候选方案 | 取舍与落地 |
| --- | --- | --- |
| 外部驱动接入形态 | A. 一律编入依赖，运行时再判断；B. 运行时插件动态加载；C. 每驱动独立 Cargo feature 条件编译，默认关闭 | **选 C**（路线图 M4 要求）：默认构建不引入 lapin/rdkafka/async-nats、不编入任何 provider 分支，保持单文件零依赖部署与编译体积；需要哪个 broker 由部署方显式 `--features mq-rabbitmq` / `mq-kafka` / `mq-nats`。未编译 feature 的 provider 在 `MqProvider::parse_strict` 阶段直接返回点名 feature 的错误（启动拒绝），不暴露空壳分支。 |
| RabbitMQ 可靠性拓扑 | A. 默认 exchange + 队列名直投；B. 持久 topic exchange + 耐久队列 + 路由前缀绑定 + publisher confirms；C. 仅 fire-and-forget basic_publish | **选 B**：`durable` topic exchange、耐久队列 `{exchange}.queue`、绑定 `{topic_prefix}.#`、`delivery_mode=2`、`basic_publish` 后等待 PublisherConfirm 且仅 ack 才算成功，nack/超时/连接错误均丢弃缓存连接交 outbox 退避重试；`message_id=event_id`、`type=event_type` 供下游识别与幂等。**关键修正**：AMQP topic 通配符是 `*`/`#`（`>` 是 NATS 语法）——首版误写 `{prefix}.>` 会被当字面绑定，交换机对真实路由键无法匹配而静默丢弃，且 publisher confirm 仍返回 ack（不报错）；真实 broker 集成测试首跑即暴露（队列 0 条、超时），改为 `{prefix}.#` 后实测收到消息。 |
| Kafka 可靠性 | A. 默认 `acks=1` 异步发送；B. `acks=all` + 幂等生产者 + 5s 发送超时；C. 自研事务发件箱 | **选 B**：`acks=all` + `enable.idempotence=true` 防 broker 侧重试重复与丢确认；`FutureProducer` 返回 partition/offset 才标记成功，`message.timeout.ms=5000` 与 `MQ_DRIVER_TIMEOUT=5s` 双限；消息 key = `{event_type}:{tenant_id}` 保证同事件类型同租户同分区有序。**边界**：当前仅 PLAINTEXT 内网形态（`rdkafka` 未启用 TLS/SASL 原生特性，避免引入 OpenSSL/SASL 构建链），不宣称覆盖 TLS/SASL。 |
| NATS 可靠性 | A. core NATS publish（至多一次）；B. JetStream Stream + `get_or_create_stream`（File 存储）+ `Nats-Msg-Id` 去重 | **选 B**：core NATS 不满足持久投递；首次发布懒建连创建/复用 File 持久流 `{name}`，subjects `["{subject}.>"]`（NATS `>` 为正确通配符），发布带 `Nats-Msg-Id = event_id` 做 broker 端重复抑制；`subject` 必须严格等于 `[mq].topic_prefix`（否则发布主题 `{topic_prefix}.{event}` 不被流捕获会静默丢消息，校验期直接拒启）。真实 JetStream 集成验证同 event_id 二次发布后流内 `messages==1`。 |
| 凭据与目标展示 | A. URL 原样进 Debug/日志；B. 手动字段掩码 + 仅输出非敏感目标摘要；C. 不展示任何目标信息 | **选 B**：`MqConfig`/`MqRabbitmqConfig`/`MqNatsConfig` 手动 `Debug`（URL 固定打印 `<redacted>`），驱动错误信息经 `redact_credentials` 掩码 `scheme://user:pass@`；启动日志 `public_target_summary()` 只报 broker 数量/名称/topic 等非敏感摘要；`[secrets]` 受管字段增至 6 个（新增 `mq_rabbitmq_url`/`mq_nats_url`，file/vault 注入后写回配置，不打印值）。 |
| 租户维度传递 | A. 仅写进 payload；B. `MessageQueuePublisher::publish` 增 `tenant_id`，各驱动按需用于分区键/字段 | **选 B**：Kafka key 用 `{event_type}:{tenant_id}`、Redis Stream XADD 增 `tenant` 字段、RabbitMQ/NATS 保持 payload 内已有 tenantId + 消息头 id/type/subject；一次改签名覆盖所有驱动/桩实现，避免只有 Kafka 需要租户又靠解析 payload。 |

## 2. 落地内容

- `stepby-axum/Cargo.toml`：新增 `[features] default = []`、`mq-rabbitmq = ["dep:lapin"]`、`mq-kafka = ["dep:rdkafka"]`、`mq-nats = ["dep:async-nats"]`；optional 依赖：`lapin 4.13`（`rustls--aws_lc_rs`, `tokio`）、`rdkafka 0.40`（`tokio`, `cmake-build`）、`async-nats 0.53`（`jetstream`, `ring`, `nkeys`, `crypto`）。`Cargo.lock` 离线锁定（`rdkafka-sys` 通过手工下载 crate 放入 cargo cache 后 `cargo fetch --offline` 成功；Windows 下用 VS2022 BuildTools CMake + `CMAKE_GENERATOR='Visual Studio 17 2022'` 编译通过）。
- `src/config/settings.rs`：
  - `MqConfig` 新增 `rabbitmq: MqRabbitmqConfig { url, exchange }`、`kafka: MqKafkaConfig { brokers: Vec<String>, topic }`、`nats: MqNatsConfig { url, subject }`（默认 exchange/topic/subject `"stepby.events"`，url 空、brokers 空）；手动 `Debug` 掩码 URL。
  - `MqProvider` 增 `Rabbitmq`/`Kafka`/`Nats`，`ALL` 五档；`parse_strict` 按 `#[cfg(feature)]` 解析，未编译时 `uncompiled_err(provider, feature)` 点名；`validate_self` 三分支严格校验（URL 协议/占位符/空白/控制字符、exchange/topic 长度与字符集、Kafka broker 必须 `host:port`、NATS subject 字符集/点规则且等于 `topic_prefix`）。
  - 派生 helper：`rabbitmq_queue_name()`、`rabbitmq_binding_key()`（`{topic_prefix}.#`）、`nats_stream_name()`、`nats_stream_subject_wildcard()`、`public_target_summary()`；`apply_env_overrides` 增 `MQ_RABBITMQ_URL`/`MQ_KAFKA_BROKERS`/`MQ_NATS_URL`。
- `src/config/external_secrets.rs`：`SECRET_FILE_NAMES` 4→6，新增 `mq_rabbitmq_url`/`mq_nats_url`，`ResolvedSecrets`/`apply_resolved` 写回配置并新增单测 `file_provider_reads_mq_broker_urls_without_logging_values`（解析、names、Debug 不泄密）。
- `src/service/mq_drivers.rs`（新建，默认无 feature 时仅留空占位注释函数，不算 provider 实现）：
  - 顶层 `MQ_DRIVER_TIMEOUT=5s`、`redact_credentials`；三驱动均懒建连、失败/超时丢弃缓存连接。
  - RabbitMQ `RabbitMqPublisher`：connect → channel → durable topic exchange → durable queue → `queue_bind({prefix}.#)` → `confirm_select`；publish 带 `delivery_mode=2`/`content_type`/`message_id`/`type`，等待 confirm ack。
  - Kafka `KafkaPublisher`：`FutureProducer` + `acks=all` + `enable.idempotence=true` + 短超时参数；publish `FutureRecord` key `{event_type}:{tenant_id}`，成功返回 delivery partition/offset。
  - NATS `NatsPublisher`：`async_nats::connect` → JetStream → `get_or_create_stream`（File、subjects `{subject}.>`、容量/条数上限）；publish 带 `Nats-Msg-Id` header。
  - 单测：配置 Debug 掩码与派生名、`redact_credentials`、三 feature 各自严格校验、真实 outbox `dispatch_once` 通路；三条 `#[ignore]` 真实 broker 集成测试（RabbitMQ 独立连接 `basic_get` 校验 routing_key/message_id/payload/ack；Kafka 独立 `StreamConsumer` 20s 内消费校验 payload/key；NATS 同 event_id 二次发布 `stream.info().state.messages==1` 去重 + PullConsumer ack）。
- `src/service/mq_service.rs`：`MessageQueuePublisher::publish` 增 `tenant_id` 参数（dispatcher 传 `row.tenant_id`；Redis Stream XADD 增 `tenant` 字段；桩实现同步）；`start_dispatcher` 增三驱动分支（feature 开构造驱动，未开记 ERROR 并拒绝启动）；旧测试 `config_provider_is_fail_closed_and_default_off` 按 `cfg!(feature)` 区分未编译解析拒绝与已编译空配置校验拒绝。
- `src/service/mod.rs` 注册 `pub mod mq_drivers`；`initialize/helpers.rs` 启动日志目标改用 `public_target_summary()`；`mq_admin_service.rs` / 前端 `mq.ts` provider 注释五档；`config/config.toml.example` 增 `[mq.rabbitmq]`/`[mq.kafka]`/`[mq.nats]` 与说明；`config_schema.rs` 由 `config_parity_scan.py --emit-schema` 重生成（路径 240/开放前缀 1）。

## 3. 同类横向检索（四维）

1. **同判据**：provider 解析/校验唯一事实源 `MqProvider::parse_strict` + `MqConfig::validate_self`；检索 `"kafka"|"rabbitmq"|"nats"` 全仓代码，旧断言 `config_provider_is_fail_closed_and_default_off` 已按 feature 区分，无其它硬编码“未实现 provider”判据（注释与 docs 全部五档同步）；三驱动错误文案统一经 `redact_credentials`、目标展示统一 `public_target_summary`（`redis_stream_key()` 不再被启动日志误用于非 Redis provider）。
2. **同入口**：事件出站唯一入口 `dispatch_once` → `MessageQueuePublisher::publish`（签名统一带 `tenant_id`），`NeverPublisher`/`OkPublisher`/Redis/RabbitMQ/Kafka/NATS 全部同步；`start_dispatcher` 的 match 对五个 `MqProvider` 穷尽；`apply_env_overrides` 与 `[secrets]` 两条配置注入通道均写同一 `Settings.mq.*` 字段；`[mq.nats].subject` 与 `dispatch_once` 的 `topic_prefix` 用同一等式约束（校验期拦截）。
3. **同渲染分支**：前端 MQ 监控页按 `overview.provider` 字符串直出无硬编码分支，本轮仅更新 `stepby-vue/src/api/monitor/mq.ts` 注释；启动日志/管理面/探针/告警全部走 `MqProvider::as_str`/`public_target_summary` 或 DB，不新增分支；`config.toml.example` 与 `config_schema.rs` 由 `config_parity_scan.py --gate` 对账零漂移。
4. **共享工具调用方**：`redact_credentials` 被 RabbitMQ/Kafka/NATS 全部错误出口与自测调用；`public_target_summary` 仅启动日志一处消费；`rabbitmq_binding_key` 仅 `RabbitMqPublisher::new` 一处消费（联调后修正为 `#`）；`nats_stream_subject_wildcard` 仅 `NatsPublisher::new` 一处消费（NATS 用 `>` 正确保留）；`config_schema.rs` 为生成物，未手改。

## 4. 验证

- **真实 broker 集成（非 mock，`--ignored`）**：RabbitMQ 3.13.7 临时容器 `stepby-test-rabbit-b685`（`127.0.0.1:5673`）、NATS JetStream 临时容器 `stepby-test-nats-b685`（`127.0.0.1:4223`）、本地 Apache Kafka 3.9.0 KRaft（`127.0.0.1:19092`，Java 25）三实例在线；`mq_driver_it_ --ignored --nocapture` **3 passed / 0 failed（0.85s，`_logs/b685_mq_it.log`）**。首跑 RabbitMQ 失败（消息未入队，`_logs/b685_mq_it.log` 首轮记录）定位为绑定键误用 NATS 通配符 `>`，修正 `#` 后复跑三驱动全过。
- **MQ 定向单测 + Redis 集成**：全特性测试二进制 `mq` 过滤 13 条单测通过（含三 feature 严格校验、配置 Debug 脱敏、外部密钥注入、真实 outbox `dispatch_once` 桩）；`integration_tests::mq_outbox` 在临时密码 Redis 容器下 **4 passed / 0 failed（`_logs/b685_mq_outbox_it.log`）**；`external_secrets` 过滤 **13 passed / 0 failed（`_logs/b685_secrets.log`）**。
- **默认 feature 构建兼容性**：默认 feature（无外部驱动）`cargo test --offline --lib mq -- --nocapture` **14 passed / 0 failed（6.58s 运行，编译 18m07s，`_logs/b685_default_mq_tests2.log`，stderr 0 条编译告警/0 错误）**：包含旧的未编译 provider 严格拒绝断言（按 `cfg!(feature)` 区分）+ 配置 Debug 脱敏/`redact_credentials` + 4 条 Redis/outbox 集成测试；首版默认构建暴露两处 dead_code 告警（`MqKafkaConfig`/`MqProvider` 导入与 `MQ_DRIVER_TIMEOUT`），已按 cfg 门控修复并复跑清零。
- **静态门禁**：`config_parity_scan.py --gate` EXIT=0（结构体 49 / 代码键 240 / 模板键 212，已知路径 240 / 开放前缀 1，`_logs/b685_config_parity.log`）；`doc_num_guard.py` EXIT=0（限流档位 80，`_logs/b685_doc_num.log`）；`openapi_route_audit.py` EXIT=0（`_logs/b685_openapi.log`）；`cargo fmt --all` EXIT=0。
- **文档门禁/提交/清理**：全特性终版源码 `cargo check --offline --lib --features mq-rabbitmq,mq-kafka,mq-nats` **Finished dev profile，0 warning / 0 error（6m44s，`_logs/b685_check_all.log.err`）**；`cargo fmt --all -- --check` EXIT=0；提交前 `dangling_audit.py` EXIT=0（20 枚既有基线无新增，`_logs/b685_dangling_pre.log`）；临时容器 RabbitMQ/NATS/Redis 已 `docker rm -f`、本地 Kafka 进程 PID 30248 已终止，生产四容器保持运行。提交后 `dangling_audit.py` 抓到 stepby-vue lint-staged 备份 `ecafbaa2`（仅末尾空行差异，无未提交内容），已生成归档包装 `705babcf`（tree=HEAD^{tree}，父旧 tip `8217dfea` + 本枚）、前移 `refs/archive/lint-staged-backups`、写入 dispositions 并经 `--update-baseline` 登记 archived 438 枚，复核 EXIT=0（`_logs/b685_dangling_post2.log`）。三仓提交与收尾：stepby-axum `93be24307cd90888fc0cdd044679a4eb6686e55d`；stepby-vue `00816a7f55d4aad0b70128466bf16f02b990fa8a`；root 主提交 `6f7ceac8ca4d3d2f79ce51aa7f302c9594cff70f`（本收尾提交紧随其后回填哈希与悬挂基线）

## 5. 未覆盖边界（如实声明）

- Kafka 驱动当前仅支持 PLAINTEXT 内网形态；TLS/SASL 认证需在 `rdkafka` 增加原生依赖特性并补配置项，属后续按需；文档未宣称已覆盖。
- 真实 broker 验证为本机临时容器/本地 KRaft 进程；远端 CI 容器化（E1）未做（根仓无 remote），测试用例与文档命令已可复现。
- 三驱动均为至少一次语义（outbox + 持久确认/幂等/去重），不宣称 exactly-once；下游仍以事件顶层 `id` 幂等。
- 前端仅注释变更，无页面/类型改动，未重跑前端构建；本轮不涉及 UI 分支。
