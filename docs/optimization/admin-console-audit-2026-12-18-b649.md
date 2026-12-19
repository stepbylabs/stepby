# Stepby 后台管理全链路核查优化方案（2026-12-20 b649）

> 本专题为 b648 §7 优先级排序中的 **P2 首项：密钥外部化与基础设施 TLS / KMS**。
> 主题：把配置加密/备份加密密钥从纯 env/文件升级为可插拔来源（env | file | Vault KV v2），
> 为数据库/Redis/统一出站 HTTP/SMTP/Vault 补齐 custom_ca 与 mTLS，真实实现，无占位/TODO/假功能/mock。

## 1. 现状复核、方案比较与本轮结论

### 1.1 现状复核

- b647 后密钥来源仅有 `CONFIG_ENC_KEY`/`CONFIG_ENC_KEY_PREVIOUS`/`BACKUP_ENCRYPTION_KEY`/`BACKUP_ENCRYPTION_KEY_PREVIOUS` 环境变量或配置文件明文字段；容器/Helm 只能把密钥塞进 env，轮换与托管依赖人工，生产不满足密钥与配置分离、审计与最小暴露面要求。
- 数据库/Redis 连接此前只接受 URL 自身参数（`?sslmode=...` / `rediss://`），没有应用级 CA 信任、客户端证书与显式模式收敛；SQLite 与 TLS 材料组合无守卫。
- 出站 HTTP（OTLP、WebHook、S3、AI、OAuth 等）统一经 `common/outbound_client.rs` 构造，但只能使用系统根证书；SMTP（lettre）与 Vault 客户端没有统一 CA/mTLS 注入点；运维在私有 CA/零信任 mTLS 环境无法让服务端到端连通，也无法在启动期发现证书路径/私钥不匹配。
- 结论：缺口是**密钥来源单一**与**基础设施 TLS 无应用级统一入口**，而不是缺少某个云厂商 SDK；应按"可插拔来源 + 真实 PEM/rustls 解析 + 统一出站客户端注入 + 启动期 fail-closed"补齐。

### 1.2 方案比较

- A **直接接 AWS KMS / 阿里云 KMS / 腾讯云 KMS / PKCS#11 HSM SDK**：每家鉴权、签名、网络与错误模型不同，依赖面与凭据链复杂，且私有化/离线部署不可用；否决为默认路径。
- B **统一 `[secrets].provider = env | file | vault` + `[database.tls]`/`[redis.tls]`/`[egress_tls]` 显式模式 + `utils/tls.rs` 真实 PEM/rustls 校验 + `outbound_client` 统一注入（HTTP/SMTP/Vault 共用）+ 迁移 CLI 共用 `DATABASE_TLS_*`**：默认 env/system/url 零行为变化，file 档承接 K8s Secret / Vault Agent / 云 KMS CSI / external-secrets 写盘，vault 档直连 HashiCorp KV v2，KMS/HSM 通过标准 secret-sync 等价接入，**采纳**。
- C **仅补文档说明用外部环境变量，不做应用内接线**：数据库/Redis/出站 TLS 与密钥托管仍分裂，启动期无 fail-closed，否决。
- D **只在 `config.toml` 加字段不接 env/Helm/Compose**：容器与 Helm 形态无法启用，运维只能改镜像内文件，否决。

### 1.3 横向同类问题与边界

- **同一判据**：TLS 模式统一枚举 `url | disable | verify_full`（`system | custom_ca | mtls` 为出站三档），`parse_mode()` 返回 `Option`，非法值在配置校验与使用点双重拒绝（不靠裸字符串相等）；所有证书路径错误只枚举 `file_name()`，不输出绝对路径。
- **同一入口**：`utils/tls.rs` 是 PEM 加载、证书/私钥匹配、CA 信任链与 rustls `ClientConfig` 的唯一构造点；`outbound_client::init_egress_tls` 是出站 TLS 运行期配置的唯一注入口，HTTP 客户端、SMTP 与 Vault 客户端全部复用它；`Settings::validate_secrets` 统一校验三组 TLS 配置。
- **同一渲染分支**：`Settings`/`SecretsConfig`/`InfraTlsConfig`/`EgressTlsConfig` 手写 `Debug`，只打印模式与 `<set:文件名>`；Vault/文件解析日志只记录 provider 与键名，不记录 token/密钥值/URL 查询。
- **共享工具全部调用方**：`from_file_async`/`from_file`/`from_env_only` 三条配置入口全部走同一 `resolve_external_secrets_async`（同步入口遇 vault 明确拒绝而非静默跳过）；`db/pool.rs` 的 PG/MySQL、`db/redis.rs` 的 rediss、`mailer_service.rs` 的 SMTP、`external_secrets.rs` 的 Vault HTTP 客户端全部消费同一份 TLS 类型；`migration/src/main.rs` 对 `DATABASE_TLS_*` 采用同一组选项映射，避免迁移容器与后端两套严格度。
- 边界：不伪造/直连云厂商 KMS/HSM SDK（由 CSI/Vault Agent/secret-sync 写盘为 file 档或由 Vault 托管）；file 目录/证书必须位于进程可见文件系统（容器需挂载卷或 Secret 投影）；本机无 Docker daemon、无外部 Vault/真实 PG/MySQL/Redis TLS 服务，外部集群与 Helm 渲染记为 UNRUN，由本地真实 HTTPS Collector、本地真实 Vault KV v2 HTTP 服务与真实 exe 进程覆盖协议与拒绝矩阵。

## 2. 本轮改动面与基线

| 项 | 值 |
| --- | --- |
| 起点基线 | 三仓 clean：根 `2b4866f`、axum `abe1f60`、vue `82337e8`（b648） |
| 盘点复核 | 实体 72 / views 151 不变；无新表/迁移/权限键/菜单/前端路由/OpenAPI 路由；OpenAPI 文档出口 366 / 声明 462 / 运行面 409（欠账 93 不扩大）；敏感限流保持 79 条；配置面结构体 38 / 代码键 192 / 模板键 165 / 模板段 38（schema 已知路径 192 / 开放前缀 1） |
| 后端改动 | `src/utils/tls.rs`（新）、`src/utils/mod.rs`、`src/config/external_secrets.rs`（新）、`src/config/mod.rs`、`src/config/settings.rs`、`src/config/config_schema.rs`、`src/common/outbound_client.rs`、`src/handler/outbound_metrics_guard.rs`、`src/db/pool.rs`、`src/db/redis.rs`、`src/db/limits.rs`、`src/service/mailer_service.rs`、`src/initialize/mod.rs`、`migration/src/main.rs`、`Cargo.toml`、`Cargo.lock`、`config/config.toml.example` |
| 部署/脚本改动 | `deploy/docker-compose.prod.yml`、`deploy/helm/stepby/{values.yaml,templates/_helpers.tpl,README.md}`、`scripts/config_parity_scan.py`、`scripts/helm_values_audit.py`、`deploy/README.md` |
| 文档改动 | `docs/optimization/admin-console-audit-2026-12-18-b649.md`、主台账 §58、`CHANGELOG.md`、`stepby-axum/docs/testing-guide.md`、`stepby-axum/docs/deployment.md`（4.1.2 边界 + 4.1.3） |
| 明确不做 | 云厂商 KMS/HSM SDK 直连；TLCP/SM2 握手；密钥自动热轮换调度器；占位/TODO/假功能/mock |

## 3. 实体表 → 后端 → 前端逐项核查记录

- 本轮无新增/修改表结构与迁移；受影响读取面：`sys_config`（敏感项信封解密带 `CONFIG_ENC_KEY`/`CONFIG_ENC_KEY_PREVIOUS`）、`sys_backup_log`（备份加密算法/密钥来自 `[secrets]` 解析后的 `backup_encryption_key`/`backup_encryption_key_previous`）、`sys_oauth_client`/`sys_web_hook`/AI/存储等外部出站（消费 `[egress_tls]`）。
- 逐表向前追到界面：`sys_config` 敏感值写入/读取 → `utils::crypto` 运行期注入的 `CONFIG_ENC_KEY` → `Settings::from_file_async` 先从 `env | file | vault` 解析四密钥并写回 `Settings` → `initialize::run` 注入 crypto/备份/出站 TLS；`sys_backup_log` 列表/下载由备份服务按同一密钥读取；前端无新增字段/页面，既有配置、备份、告警/任务页面行为不变。
- 逐界面向后追到表：管理面现有「参数设置/备份管理」写入 → 后端启动解析的密钥来源对 `sys_config` 敏感值加解密、对备份产物加解密（`SBEN1`/`SBEN2` 自动识别）→ 落库/落盘；运维经 Helm values 或 Compose env 选择 file/vault/TLS 档位，不进入数据库行。
- 其他持久化/中间件：解析结果仅驻留进程内存 `Settings`，不落库、不写日志；启动失败直接退出，不产生半初始化数据。

## 4. 前端界面 → API → 后端 → 实体表反向核查记录

- 前端本轮无改动：未新增管理页面或 API（密钥托管属于部署配置面，由 `config.toml`/env/Helm/Compose 管理，不经浏览器暴露密钥值）。
- 既有管理面反向核查：`/system/backup` 创建/下载 → `sys_backup_service` 读取启动解析后的密钥 → `sys_backup_log` 记录与磁盘 `SBEN1`/`SBEN2` 产物；`/system/config` 敏感项 → `utils::crypto` 信封 → `sys_config`；`/monitor/alert`、`/monitor/task` 等既有界面不感知 TLS/密钥来源变化。
- 两侧契约一致性：`Settings` 字段序列化/手写 Debug 与 OpenAPI/前端无交叉；`deploy/helm/stepby/values.yaml` 的 `secrets`/`tls` 值块与 `_helpers.tpl` 注入的 20 个 env、后端 `env_non_empty`/`env_bool`/`std::env::var` 读取名由 `helm_values_audit.py` 三方对账，前端无对应渲染分支需同步。

## 5. 中间层专项核查（密钥解析、TLS 校验与出站注入）

- **密钥外部化**：`external_secrets.rs` 支持 `env`（零 I/O 默认）、`file`（`file_dir` 下四个固定文件名，逐个 trim 换行，空目录/空文件/零受管键拒绝，日志只打键名）与 `vault`（KV v2 `GET {addr}/v1/{mount}/data/{path}`、`X-Vault-Token` 支持 `vault_token`/`vault_token_file` + `X-Vault-Namespace`、远程必须 https/回环允许 http、禁重定向、响应 256KiB 流式累积上限、非 2xx/缺 `data.data`/非字符串值/超限/零受管键 fail-closed；`VAULT_MOUNT`/`VAULT_PATH` 组件拒绝路径穿越与空白，`validate_vault_addr` 禁 userinfo/query/fragment）。解析结果仅覆盖四个受管密钥字段，空值不覆盖已有配置，`Debug` 脱敏。
- **TLS 工具**：`utils/tls.rs` 用 rustls-pemfile 真解析 PEM，校验私钥与证书公钥匹配、CA 根解析与 `ClientConfig` 构造；错误只带文件名与 `io::ErrorKind`，不输出绝对路径/私钥内容。
- **数据库**：`db/pool.rs` 按 `[database.tls].mode` 对 PG 设 `PgSslMode` + `ssl_root_cert`/client cert+key，对 MySQL 设 `Disabled`/`VerifyIdentity` + `ssl_ca`/client cert+key（并保留慢日志/语句超时选项）；SQLite 带材料或 `verify_full` 直接拒绝；`db/limits.rs` 快照同步。`migration/src/main.rs` 读取同一组 `DATABASE_TLS_*` 环境变量并复用同款 sqlx 选项，模式非法/材料不成对/URL `sslmode|ssl-mode` 与显式模式冲突/SQLite 不支持组合都在执行迁移前拒绝。
- **Redis**：`Cargo.toml` 为 redis 增加 `tokio-rustls-comp` 特性；`db/redis.rs` 在 `verify_full` 档升级为 `rediss://` 并挂 CA/client cert+key，`disable` 与 `rediss://` 冲突启动拒绝，`url` 档保留 URL 语义。
- **统一出站与 SMTP/Vault**：`outbound_client.rs` 新增 `EGRESS_TLS_RUNTIME`（`init_egress_tls` 一次注入，默认 `system` 零变化），`build_system`/`client_with_rustls`/`build_with_policy` 依 `system | custom_ca | mtls` 构造 rustls 配置；`mailer_service.rs` 的 lettre SMTP 与 `external_secrets.rs` 的 Vault 客户端复用同一 TLS 材料；`handler/outbound_metrics_guard.rs` 登记新构造点（`build_system`×2、`client_with_rustls`×1），启动期非法模式/缺 CA/custom_ca 带客户端证书/mtls 缺 cert 或 key/不匹配均 fail-closed。
- **配置校验与脱敏**：`settings.rs` 新增 `SecretsConfig`/`InfraTlsConfig`/`EgressTlsConfig` 与 `validate_tls_settings` 矩阵；手写 `Debug` 只展示模式与 `<set:文件名>`；新增 21 个 env（20 个统一 `env_non_empty("NAME")` 字面量形状 + 数值 `VAULT_TIMEOUT_SECS` 走 `std::env::var`，`helm_values_audit.py` 静态采集），空串不覆盖配置文件；`config/config.toml.example` 四段与 `config_schema.rs` 同步。
- **迁移/兼容**：`Settings::from_file_async` 顺序为读文件 → env 覆盖 → 外部密钥解析 → `validate_secrets`；默认 `env`/`url`/`system` 零 I/O、零行为变化；旧 `from_file`/`from_env_only` 遇 `provider=vault` 明确报错而非静默回退 env。

## 6. 国内外开源后台与专业后台管理功能对标

| 能力 | 开源后台常见现状 | 专业后台常见现状 | 本项目 b648 后缺口 | b649 处置与后续 |
| --- | --- | --- | --- | --- |
| 主密钥托管 | 多为 env/配置文件明文 | Vault/KMS/HSM 托管 + 轮换双密钥 | 仅 env/配置字段 | env（默认）/ file（K8s Secret、Vault Agent、KMS CSI）/ Vault KV v2 三档，四密钥统一解析 |
| 密钥无明文日志 | 常直接 Debug 打印结构 | 自定义 Debug 脱敏、日志只记键名 | `Settings` 派生 Debug 会带明文 | 手写 Debug 只输出模式/`<set:文件名>`；解析日志只记 provider/键名 |
| 数据库/Redis TLS | 依赖 URL 参数，无统一校验 | 显式 sslmode + CA + mTLS + fail-closed | 仅连接串参数，SQLite 组合无守卫 | `url / disable / verify_full` + CA/client cert/key，SQLite/冲突拒绝，迁移 CLI 同口径 |
| 出站 TLS/mTLS | 系统根证书或各自实现 | 统一 CA/mTLS 注入，覆盖 HTTP/SMTP/Vault | 仅系统根 | `system / custom_ca / mtls` 统一 `outbound_client` + `utils/tls.rs`，HTTP/SMTP/Vault 共用 |
| 部署接线 | 手动改配置文件 | Helm values/Secret/Compose env 完整透传 | Helm 无 secrets/tls 块、Compose 清单未透传 | Helm `secrets`/`tls` 模板 + fail 校验；Compose 透传 b647/b649 env；三方静态对账 |

借鉴结论：参考 Vault/Stalwart/Vaultwarden 的"密钥后端可插拔 + 配置文件与密钥分离 + 启动 fail-closed + 只报告键名"做法，用标准 file/Vault 协议承接云 KMS/HSM 生态，不引入多套云 SDK；应用层不宣称替代硬件密码机。

## 7. 后台管理整体分析、优先级排序与执行结果

| 优先级 | 专题 | 价值/缺口 | 方案比较 | 状态 |
| --- | --- | --- | --- | --- |
| P2（本轮已完成） | 密钥外部化与基础设施 TLS/KMS（Vault/KMS/HSM 等价接入 + DB/Redis/出站 HTTP/SMTP/Vault TLS/mTLS） | 高（生产化与强合规）；此前仅 env/文件密钥与 URL 级 TLS | 云厂商 KMS SDK 直连（否决）vs env/file/vault + 统一 TLS 注入 + 迁移同口径（采纳）vs 仅文档（否决）vs 仅配置文件（否决） | 已完成真实实现并验证，详见 §8/§9 |
| P3（建议下一批） | OTLP protobuf/gRPC/官方 SDK 互操作、Exemplars、采样策略 | 中（HTTP JSON 已覆盖 Collector/APM 主流接入） | 新增 OTel crate/feature 与兼容测试；保持 Collector 单一出口 | 后续独立立项 |
| P3 | 多后端直连（Loki/Elasticsearch/ClickHouse/Mimir） | 低中 | 每种协议鉴权/批量/重试/脱敏各异，建议由 Collector 扇出 | 不立项应用内多协议 |
| P3 | 国密 TLCP 应用内直连 | 中低（已有外部国密网关矩阵） | 纯 Rust 生态不成熟，维持外部网关终止 | 不立项应用内自建 |

说明：b649 不新增 schema/迁移/权限键/菜单/前端路由/OpenAPI 路由；每项修复均横向核查同类：四密钥来源共享同一解析出口与真实实现；TLS 模式统一枚举且读取点 fail-closed；PEM 解析/证书匹配/ClientConfig 收敛到 `utils/tls.rs` 唯一入口；出站客户端、SMTP、Vault、DB、Redis、迁移 CLI 全部消费同一类型与路径校验；Helm/Compose/配置模板/env 由静态审计对账；默认档位零行为变化。

## 8. b649 落地明细（真实实现与横向核查）

### 8.1 后端与迁移实现

- `src/config/external_secrets.rs`：新增 `resolve_external_secrets_async`（env/file/vault）、`validate_vault_addr`、`validate_vault_component`、`vault_kv_v2_body` 限长解析、文件四槽读取与空值拒绝；单测 12 个（含真实本地 HTTP Vault 成功路径断言请求路径/token/namespace、302 不跟随、403、超限、路径穿越、空目录/空文件）。日志 `密钥外部化解析完成（只记录键名，不记录密钥值）`，`OutboundGuard::start("secrets:vault")` 纳入出站指标。
- `src/utils/tls.rs`：新增 `load_certified_key`/`build_client_config` 等真实 PEM 加载与匹配校验，证书错误只输出文件名；3 个单测覆盖 CA/客户端证书构造、私钥不匹配、缺失文件脱敏。
- `src/config/settings.rs`、`src/config/mod.rs`：新增 `SecretsProvider`、`InfraTlsMode`、`EgressTlsMode`、`SecretsConfig`、`InfraTlsConfig`、`EgressTlsConfig`；21 个 env 覆盖（`SECRETS_*`/`VAULT_*`/`DATABASE_TLS_*`/`REDIS_TLS_*`/`EGRESS_TLS_*`）；`validate_tls_settings` 矩阵与手写脱敏 `Debug`；`b649_tls_validation_tests` 5 个单测覆盖模板默认、非法模式、system 带材料、custom_ca 缺 CA/带客户端证书、mtls 缺件、SQLite、redis 冲突等。
- `src/common/outbound_client.rs`：`EGRESS_TLS_RUNTIME` 与 `init_egress_tls`/`build_system`/`client_with_rustls`/`build_with_policy`，自定义 CA 与 mTLS 客户端证书注入全部出站（OTLP/WebHook/S3/AI/OAuth/短信/IM 等）构造点；默认 `system` 不改变既有构造行为。
- `src/db/pool.rs`、`src/db/redis.rs`、`src/db/limits.rs`：PG/MySQL TLS 选项与 SQLite 拒绝；Redis `verify_full` 升级 `rediss://` 并加载 CA/client cert/key；`Cargo.toml` redis 特性增加 `tokio-rustls-comp`。
- `src/service/mailer_service.rs`：lettre SMTP 使用统一出站 TLS 材料（custom_ca 自定义 CA、mtls 客户端证书），默认 system 不变。
- `src/initialize/mod.rs`：配置加载后调用 `outbound_client::init_egress_tls(&settings.egress_tls).map_err(anyhow::Error::msg)?`，fail-closed 退出；启动日志只记模式/键名。
- `migration/src/main.rs`：迁移 CLI 与容器读取 `DATABASE_TLS_*`，校验模式/证书成对/文件可读/与 URL `sslmode|ssl-mode` 冲突/SQLite 限制后，将同一组 sqlx PG/MySQL TLS 选项挂到 `ConnectOptions` 执行迁移。
- `src/config/config_schema.rs`、`config/config.toml.example`：配置模板新增 `[database.tls]`、`[redis.tls]`、`[secrets]`、`[egress_tls]` 四段，schema 重新生成。

### 8.2 部署与脚本实现

- `deploy/helm/stepby/values.yaml`：新增 `secrets`（provider=env、fileDir、vaultAddr/vaultNamespace/vaultMount/vaultPath/vaultTimeoutSecs/vaultTokenExistingSecret/vaultTokenSecretKey）与 `tls`（database/redis/egress 的 mode/caFile/clientCertFile/clientKeyFile，默认 url/url/system）。
- `deploy/helm/stepby/templates/_helpers.tpl`：`CONFIG_ENC_KEY` 仅在 provider=env 注入；新增 20 个 env 注入与 required/fail 校验（file 缺 fileDir、vault 缺 vaultAddr/Secret、egress custom_ca 缺 CA、mtls 缺证件、system 带材料拒绝、非法 provider/mode 拒绝），外部 Secret 承载 `VAULT_TOKEN`（`VAULT_TOKEN_FILE` 不走 Helm env）。
- `deploy/docker-compose.prod.yml`：backend 显式 environment 清单补齐 b647（`ENCRYPTION_ALGORITHM`/`REQUIRE_HTTPS`/`BACKUP_ENCRYPTION*`）与 b649 全部 env 透传；migrate 容器透传 `DATABASE_TLS_*`，避免 Compose 形态旋钮被容器环境过滤或迁移与后端 TLS 口径分裂。
- `scripts/config_parity_scan.py`：修复共享嵌套结构体只展开一次（祖先栈 `active` 区分路径与递归）缺陷并新增自检 ①e；重新生成 `config_schema.rs` 后 `--gate` 通过（结构体 38 / 代码键 192 / 模板键 165 / 模板段 38 / schema 192 路径 / 开放前缀 1），`--selftest` 54 条通过。
- `scripts/helm_values_audit.py`：扩展后端 env 采集正则识别 `env_non_empty("KEY")` 顶层函数形状并新增 selftest 探针；`--gate` 四类反例 0、`--selftest` 通过。
- `deploy/helm/stepby/README.md`、`deploy/README.md`、`stepby-axum/docs/deployment.md` 4.1.3：同步三档密钥源、TLS 档位、21 env/Helm 20 env 三方对账、卷挂载要求与边界。

### 8.3 横向同类与影响面

- 同一判据：`SecretsProvider`/`InfraTlsMode`/`EgressTlsMode` 全部枚举解析，非法值在 `validate_tls_settings` 与使用点（`db/pool.rs::init_database` 等）双重拒绝；`migration` 采用同组 `DATABASE_TLS_*` 与冲突规则；证书错误只露文件名，`Debug` 不露密钥。
- 同一入口：所有外部密钥解析汇入 `resolve_external_secrets_async`；所有 PEM/ClientConfig 汇入 `utils/tls.rs`；所有出站 TLS 运行期状态汇入 `EGRESS_TLS_RUNTIME`；所有 DB TLS 选项由 `db/pool.rs` 与 `migration/src/main.rs` 同口径映射；所有环境变量声明收敛在 `settings.rs::apply_env_overrides` 的 `env_non_empty("KEY")` 字面量，供 Helm 静态审计采集。
- 同一渲染分支/部署面：Helm `_helpers.tpl`、Compose environment 清单、`config.toml.example`、`deployment.md` 4.1.3、`deploy/README.md` 同步 21 个 env（Helm 20 个）与四组配置段；`Settings` 手写 `Debug` 覆盖全部新结构体，避免派生 Debug 泄露密钥。
- 共享工具全部调用方：`outbound_client` 的 `build_system`/`client_with_rustls`/`build_with_policy` 被 OTLP、WebHook、S3、AI、OAuth、短信/IM、Vault 等所有出站消费；`handler/outbound_metrics_guard.rs` 登记构造点计数；SMTP 与 Vault 复用 `utils/tls.rs`；`config_parity_scan.py` 祖先栈修复同时覆盖所有共享嵌套结构体（如 `InfraTlsConfig` 在 database/redis 共用），`helm_values_audit.py` 正则扩展覆盖所有 `env_non_empty` 调用点。
- 对既有链路影响：默认 `provider=env` 零 I/O；默认 DB/Redis `mode=url` 不改 URL 语义；默认出站 `mode=system` 保持既有客户端构造；旧 `config.toml` 无新段时 serde default 兼容；备份 `SBEN1`/`SBEN2` 识别/下载明文语义不变；配置加密 `/system/config` 敏感项信封与轮换回退不变。

## 9. 验证、审计与门禁

### 9.1 后端验证

- 定向/影响面测试（`_logs/b649_final_tests.log`）：定向 5 个 filter 共 **48 passed / 0 failed**（`config::external_secrets` 12、`b649_tls_validation_tests` 5、`utils::tls` 3、`outbound_metrics_guard` 11、`common::outbound_client` 17）；影响面 6 个 filter 共 **125 passed / 0 failed**（`config::settings::` 50、`config_paths` 12、`db::pool::` 2、`db::redis::` 2、`service::mailer_service` 10、`initialize::tests::` 49）；合计 173 passed / 0 failed；clippy 修复 `db/pool.rs` 后 `db::pool::` 复测 2 passed（`_logs/b649_pool_retest.log`）。
- `cargo fmt --all -- --check` EXIT=0（`_logs/b649_fmt_final.log`）；迁移 CLI `cargo check --manifest-path stepby-axum/migration/Cargo.toml --bin migration` EXIT=0（`_logs/b649_migration_check.log`）；`cargo clippy --all-targets --offline -- -D warnings` EXIT=0（`_logs/b649_clippy_final.log`，修复 6 处 `unnecessary_to_owned` 后复跑）。
- 迁移 CLI 真实运行（隔离目录 `_logs/b649_mig_app`）：全新 SQLite 库前向迁移 EXIT=0，日志 `迁移完成（实进 143 条）：待执行 0`、`sqlite_master` 建表 72 张（`_logs/b649_migration_run.log`）；`DATABASE_TLS_MODE=bogus` 与 `DATABASE_TLS_MODE=verify_full` + SQLite 均退出 1 且错误点名具体项（`_logs/b649_migration_bad_mode.log`/`_logs/b649_migration_sqlite_vf.log`），未进入迁移执行。
- 运行态探针暴露并修复 1 项真实缺陷：`resolve_external_secrets_async` 的 `tracing::info!` 在 `logger::init_logger` 之前执行导致启动日志丢失；在 `Settings` 增加 `#[serde(skip)] resolved_secret_key_names` 暂存键名（仅键名不含值），`initialize::run` 在日志系统初始化后输出，并在 `file_provider_reads_all_four_slots_and_trims_newlines` 补断言。其余两处为探针侧修正（Vault 响应键名改 snake_case、场景间清理 60s 手动备份限流键），非产品缺陷。

### 9.2 运行态探针（独立探针库 18082，`_logs/b649_probe.py`）

- 环境：`_logs/b649_probe_prep.py` 复制主库并瘦身、关验证码、生成自签 CA/serverSAN(localhost/127.0.0.1)/client(CN=b649-client)；本地 Python HTTPS Collector 18597（普通/`CERT_REQUIRED` mTLS 模式记录请求行、`/v1/metrics`、peer subject、body_len）与本地 Vault KV v2 HTTP 服务 18499（成功 JSON 四键/403 模式，记录 path/token/namespace）。
- 结果：**31/31 PASS**（`_logs/b649_probe_run.log`），场景 A（file 四槽 + custom_ca OTLP + AES-256-GCM 备份创建/磁盘 `SBEN1`/下载解密明文/新文件、解析启动日志存在且不泄密钥值）、场景 B（Vault KV v2 路径/Token/Namespace 校验、成功解析日志、备份加密解密）、场景 C（Vault 403 拒绝启动且不泄 token/密钥）、场景 D（egress mTLS OpenSSL `CERT_REQUIRED` Collector 收到 `/v1/metrics` 且 peer subject 含 `b649-client`、日志无客户端私钥）、场景 E 9 项启动拒绝矩阵（system 带 CA、custom_ca 缺 CA/带客户端证书、mtls 证书与私钥不匹配不泄私钥、缺失 CA 不泄绝对路径、SQLite+verify_full、rediss+disable 冲突、file_dir 不存在、远程 Vault http）全部通过。
- 首轮 21/23 的两个失败根因：①解析日志在日志订阅者创建前输出（真实产品缺陷，已在 §9.1 修复）；②探针 Vault 响应键名用了 camelCase（产品契约是同名 snake_case 四键，修探针）。另探针场景间复用同一本地库与同一管理员触发 60s 手动备份限流（产品预期行为），已在场景间清理 `sys_shared_kv` 的 `backup:%` 键；runner 修复 migration 检查 cwd 并在收尾恢复 8080 `/health` 200。

### 9.3 静态审计

- `config_parity_scan.py --gate`/`--selftest` 通过（结构体 38 / 代码键 192 / 模板键 165 / 模板段 38 / schema 192 路径 / 开放前缀 1；selftest 54 条）；`helm_values_audit.py --gate`/`--selftest` 通过（四类反例 0、值域 2/2）；`perm_key_audit.py`、`openapi_route_audit.py`、`view_reachability_scan.py`、`metrics_doc_coverage.py`、`ts_export_audit.py` 见 `_logs/b649_static_audits.log`。
- 环境限制：本机无 helm CLI，Helm 模板未做 `helm template` 渲染（UNRUN，由 `helm_values_audit.py` 静态三方对账覆盖键名/环境名/值域）；本机无 Docker daemon、无外部 Vault 集群、无真实 PG/MySQL/Redis TLS 服务，相关外部集成记为 UNRUN；按规则本轮只测变化/影响面，未执行全量测试。

### 9.4 文档门禁、守卫、graphify、悬挂审计与三仓收尾

- 文档门禁 `python scripts/run-gates.py --only doc --log _logs/b649_gates_doc.log`：**PASS 7 / FAIL 0 / UNRUN 0**（docgate `cargo doc` EXIT=0、dupdoc、docdeltasynth 31 条、docdelta、metricsdoc 48 族、docnumsynth 24 项、docnum）；11 项手工守卫（`md_table_guard.py`/`doc_heading_guard.py`/`eol_discipline.py`/`doc_entry_glue_scan.py --gate`/`doc_dup_guard.py --gate`/`doc_num_guard.py`/`n_claim_check.py`/`n_ref_check.py --gate`/`md_surface.py --consistency`/`doc_baseline_check.py --gate`/`doc_delta_guard.py`）全部 EXIT=0（`_logs/b649_manual_guards_final.log`）；静态审计 9 项全部 EXIT=0（`_logs/b649_static_audits.log`）；`db::pool::` 在 clippy 修复后复测 2 passed（`_logs/b649_pool_retest.log`），最新二进制重编并恢复 8080 `/health` 200（`_logs/b649_pool_retest_build.status`）；`graphify update .` 日志 `_logs/b649_graphify.log`；提交前后 `python scripts/dangling_audit.py` 日志 `_logs/b649_dangling_pre.log`/`_logs/b649_dangling_post.log`；三仓提交与子模块指针一致性日志 `_logs/b649_git_*.log`。