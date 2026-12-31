# 管理台审计 b692：E3 Redis Sentinel 多主机发现与故障切换透明恢复（2026-12-31）

> 批次：b692 ｜ 范围：`stepby-axum/Cargo.toml`、`Cargo.lock`、`src/db/redis.rs`、`src/config/settings.rs`、`config/config.toml.example`、`src/config/config_schema.rs`、`src/initialize/mod.rs`、`src/shared_store/redis_store.rs`、`src/service/{mq_service,mq_drivers}.rs`、`src/{state,middleware/rate_limit,utils/redis}.rs`、`src/integration_tests/{mod,ws}.rs`、根仓 `scripts/redis_sentinel_it_ci.sh`、`.github/workflows/ci.yml`、README/deploy/CHANGELOG/TESTING/路线图/testing-guide ｜ `stepby-vue` 零改动。
> 结论：E3 遗留的「应用单端点 `ConnectionManager`、无法对接多主机 Sentinel 拓扑与故障切换」已真实闭环——采用 `redis` crate 1.7.1 内置 `sentinel` feature + `RedisConnection`/`RedisClientProvider` 统一抽象，新增零行为变化的 `[redis.sentinel]` 配置（+4 环境变量）与 12 类诊断；真实 **1 主 1 从 2 哨兵 TLS** 容器拓扑下触发 `SENTINEL FAILOVER`，旧主降级为副本后既有 `RedisConnection` 捕获 `READONLY` 自动刷新到新主并写入成功（`old_port=16482 new_port=16483 keys_after_failover=ok`），未知 `master_name` 85ms fail-closed 返回 `[redis.sentinel.discovery_failed]`；根仓 `bash scripts/redis_sentinel_it_ci.sh run` **2/2 PASS / EXIT=0**，退出后容器/网络零残留；`redis-integration` job 追加 Sentinel step（10 steps，14 job / `release-gate` 12 阻断不变）。剩余仅 Redis Cluster 分片拓扑、云托管 CA 真实环境与根仓无 remote 的远端 CI 实跑（不伪造）。

## §1 问题与方案比选

### 1.1 现状与根因（b691 报告 §5 遗留）

- b687/b690/b691 已闭环单端点 Redis TLS/mTLS、Broker/Kafka TLS/SASL、CI 容器矩阵与启动失败 11 类诊断，但 `init_redis` 与全应用共享态只接受单个 `redis::Client` + `ConnectionManager`，`[redis].url` 只能指向一个固定节点；主节点切换后旧连接持续报错，调用方无法透明恢复。
- `redis` 1.7.1 提供 `sentinel` feature（`SentinelClientBuilder` / `SentinelClient::async_get_client`）可发现当前主节点，但若直接用 `ConnectionManager` 包裹 Sentinel 解析出的 `Client`，其内部重连仍会退避重试**旧主节点**，直到外层 5s 预算耗尽，不能把 READONLY/主从切换当作刷新信号。
- 直接全仓把 `redis::aio::ConnectionManager` 替换为新类型会触及共享态、限流、工具函数、初始化 Pub/Sub、MQ Redis Stream drain/发布与测试夹具；必须保持直连模式（`[redis.sentinel]` 为空）语义逐字节兼容。

### 1.2 方案比选

| 维度 | 候选 A（外部代理/单端点） | 候选 B（采用）：`sentinel` feature + 统一连接抽象 | 候选 C：引入独立 Redis 集群客户端库/连接池 |
|---|---|---|---|
| 拓扑支持 | 需外部 HAProxy/云代理，应用仍单端点，故障切换依赖代理健康检查 | 原生多 Sentinel 节点发现，应用直连当前主节点；TLS/ACL/DB 由既有 `[redis]`/`[redis.tls]` 配置派生 | Redis Cluster 分片或第三方池，能力更强但依赖与行为面大 |
| 切换恢复 | 代理切换窗口内仍报错 | Sentinel 失败按连接断开/超时/`READONLY`/`MASTERDOWN`/`LOADING` 判据刷新当前主节点并重试一次；代际号去重并发刷新 | 需重写所有调用点语义 |
| 兼容性 | 零代码但非真实多主机 | 缺省 `[redis.sentinel]` 空 = 直连 `ConnectionManager` 零行为变化；`build_redis_client` 在请求 Sentinel 时 fail-closed 防误用 | 侵入面高、风险大 |
| 可验证性 | 依赖外部代理不可本机闭环 | 真实 `redis:7-alpine` 1 主 1 从 2 哨兵 TLS 容器 + `SENTINEL FAILOVER`，本机/CI 可复现 | 需外部集群环境 |

采用 **B**：复用上游协议实现与现有 `[redis].url` 认证/DB/TLS 解析；新增 `RedisConnection` enum 统一句柄（`Direct(ConnectionManager)` / `Sentinel(Arc<SentinelRuntime>)`）与 `RedisClientProvider`（Pub/Sub 与 MQ 发布器共用），`SentinelRuntime` 不自带隐式重试，失败显式刷新并重试一次；`SentinelClientBuilder` 配置数据与 Sentinel 两侧 TLS 模式/DB/用户名/口令/CA 证书，全部错误经既有 `classify_redis_error`/`fail_redis_init` 输出稳定诊断码与安全文案。

## §2 落地内容

### 2.1 配置与 schema（默认零行为变化）

- `stepby-axum/src/config/settings.rs`：
  - 新增 `RedisSentinelConfig { master_name, nodes, username, password }`（`#[serde(default)]`，手写 `Debug` 对 `password` 脱敏、`nodes` 只输出数量）；`is_requested()` 任一字段非空，`validate_shape()` 要求 `master_name` 与 `nodes` 同时非空。
  - `RedisConfig` 新增 `#[serde(default)] pub sentinel: RedisSentinelConfig`；`apply_env_overrides` 新增 `REDIS_SENTINEL_MASTER_NAME` / `REDIS_SENTINEL_NODES`（逗号分隔）/ `REDIS_SENTINEL_USERNAME` / `REDIS_SENTINEL_PASSWORD`；MQ `redis_stream` 校验改走 `validate_redis_client_config`（支持直连/Sentinel 两形态）。
- `stepby-axum/config/config.toml.example` 新增 `[redis.sentinel]` 段与说明；`scripts/config_parity_scan.py --emit-schema` 更新 `src/config/config_schema.rs`（已知路径 248→252，新增 `redis.sentinel.{master_name,nodes,password,username}`）。

### 2.2 `stepby-axum/src/db/redis.rs`（核心）

- `Cargo.toml`：`redis` features 追加 `"sentinel"`；`Cargo.lock` 仅随 redis 依赖列表新增 `log` 与 `rand 0.10.3`（离线可解，`--locked` 通过）。
- `RedisInitFailureKind` 扩为 **12 变体**：新增 `SentinelDiscoveryFailed`（诊断码 `redis.sentinel.discovery_failed`、安全中文文案“无法通过 Sentinel 发现主节点，请检查 [redis.sentinel] 的 master_name/nodes、Sentinel 服务状态与认证/TLS 配置”）；`classify_redis_error` 将 `ErrorKind::{MasterNameNotFoundBySentinel, EmptySentinelList, NoValidReplicasFoundBySentinel}` 归类到该变体。
- 抽出 `resolve_redis_target(config)`（b649 URL/TLS 升级/证书材料校验单一事实源），`build_redis_client` 保持直连兼容；**若 `[redis.sentinel]` 被请求则 fail-closed 报“Sentinel 模式不能直接构造单端点 Redis 客户端”**。
- `RedisSentinelSpec` / `build_redis_sentinel_spec`：校验 `[redis.sentinel]` 形态；`[redis].url` 仅提供认证用户名/口令/DB 号/TLS 方案（`url` 的 host:port 不参与选址）；`nodes` 接受 `redis://` 或 `rediss://`，统一为 `ConnectionAddr::Tcp` 或 `TcpTls { insecure: false }`，拒绝半截配置、协议混用、`#insecure`、Unix socket、Sentinel 用 `rediss` 而数据连接非 TLS。
- `build_sentinel_client`（`SentinelClientBuilder::new(addrs, master_name, Master)`，配置 data/sentinel 的 TLS、db、username、password、CA 证书）与 `resolve_sentinel_master_client`（在 `REDIS_CONN_TIMEOUT_SECS` 预算内调用 `async_get_client()`）。
- `SentinelRuntime`：持 `spec` + `tokio::sync::RwLock<SentinelConnState { conn: MultiplexedConnection, generation: u64 }>` + `refresh_lock`；`open_multiplexed_to` 用 `AsyncConnectionConfig` 施加上游响应/连接超时；`attempt_timeout = max(cmd_timeout - 500ms, 500ms)` 保证外层超时前能完成刷新重试；`sentinel_should_refresh` 判据 = 断连/IO/超时或 `err.code()` 为 `READONLY`/`MASTERDOWN`/`LOADING`；`refresh(failed_generation)` 以代际号去重并发刷新（多个并发失败只触发一次重新发现）；`ConnectionLike` 的 `req_packed_command`/`req_packed_commands`/`get_db` 在失败后刷新并重试一次（命令与 pipeline 均支持）。
- 新增公开 `RedisConnection`（`Clone`，`Direct(ConnectionManager)` / `Sentinel(Arc<SentinelRuntime>)`，`is_sentinel()`）与 `init_redis(config) -> anyhow::Result<RedisConnection>`：Sentinel 分支按阶段 `sentinel_discovery` → `preflight` → `sentinel_connect` → `ping` 分类 fail-fast；直连分支行为保持原样。
- 新增公开 `RedisClientProvider`（`Direct(Box<redis::Client>)` / `Sentinel(Arc<RedisSentinelSpec>)`，`direct()`、`from_config()` 同步不建连、`client().await` 每次向 Sentinel 解析当前主节点）与 `build_redis_client_provider`/`validate_redis_client_config`。
- 新增单测：`redis_sentinel_config_shape_validation_rejects_partial_and_mixed_modes`（半截配置/混用/缺数据 TLS/合法 spec/禁止直连）与 `redis_sentinel_error_classification_and_refresh_predicate`（`SentinelDiscoveryFailed`/READONLY/IO/WRONGTYPE）；`#[ignore]` 真实集成测试 `redis_sentinel_it_real_failover`（环境变量 `STEPBY_REDIS_SENTINEL_IT_{URL,MASTER_NAME,NODES,CA_FILE,EXPECT,EXPECT_REASON,EXPECT_MAX_MS}`，`reject` 校验诊断码与 fail-fast；`ok` 验证初始化 PING/SET、触发 `SENTINEL FAILOVER`、轮询新主端口与旧主降级、复用既有 `RedisConnection` SET/GET/ROLE 验证透明刷新、清理键）。

### 2.3 接入面横向替换（统一抽象，不留单端点旁路）

- `stepby-axum/src/state.rs`（3 处）、`src/integration_tests/{mod.rs,ws.rs}`、`src/middleware/rate_limit.rs`、`src/utils/redis.rs`：`redis::aio::ConnectionManager` → `crate::db::redis::RedisConnection`。
- `stepby-axum/src/shared_store/redis_store.rs`：`conn: RedisConnection`；`pubsub_client: Option<RedisClientProvider>`；`with_pubsub_client` 保留包装直连 `Client`，新增 `with_pubsub_provider`；`subscribe_realtime` 每次订阅/重连先 `client().await` 解析当前主节点再 `get_async_pubsub()`（仍在既有超时内）。
- `stepby-axum/src/initialize/mod.rs`：Redis 档 Pub/Sub 改走 `build_redis_client_provider(&settings.redis)?.with_pubsub_provider(...)`。
- `stepby-axum/src/service/mq_service.rs`：`RedisStreamPublisher` 改持 `RedisClientProvider` + 缓存 `cached_client: RwLock<Option<redis::Client>>`；`resolve_client` 走 provider 发现；`publish` 在 Sentinel 模式失败清缓存并重试一次（`max_attempts=2`），直连模式保持单次语义不变；`publish_once` 保留既有 `redis_connect_timeout/redis_connect_failed/redis_xadd_timeout/redis_xadd_failed` 文案。

### 2.4 真实拓扑脚本与 CI

- 新增根仓 `scripts/redis_sentinel_it_ci.sh`（`run|up|test|down`，LF，chmod 755）：
  - 自定义桥接网络 `stepby-redis-sentinel-it-net` 子网 `172.30.92.0/24`，静态 IP：master `.21` / replica `.22` / sentinel1 `.11` / sentinel2 `.12`；宿主发布端口 `16482` / `16483` / `16484` / `16485`；`redis:7-alpine`。
  - 自签 CA + 服务端证书（CN `host.docker.internal`，SAN 含 `DNS:localhost,DNS:host.docker.internal,DNS:<announce_host>,IP:127.0.0.1` 与 4 个静态 IP 或 announce IP）；容器挂载 `/etc/redis` 配置：`port 0`、`tls-port 6379/26379`、`tls-cert-file/tls-key-file/tls-ca-cert-file`、`tls-auth-clients no`、`tls-replication yes`、`requirepass/masterauth`（测试凭据）、`replica-announce-ip/port`、`sentinel monitor stepby-master <announce_host> <MASTER_PORT> 2`、`sentinel auth-pass`、`down-after 2000`、`failover-timeout 15000`、`sentinel resolve-hostnames/announce-hostnames yes`、`sentinel announce-ip <静态IP>`、`sentinel announce-port 26379`。
  - 就绪轮询（循环最大 60/90 次、无固定长 sleep）：`wait_redis_tls` 对 master/replica `PING`（`--tls --cacert` + 认证）；`wait_sentinel_ready` 检查 Sentinel `get-master-addr-by-name` 返回 `MASTER_PORT`、`SENTINEL replicas` 含 `REPLICA_PORT`、replica `INFO replication` 为 `master_link_status:up`。
  - `run_tests`：先跑正向 `sentinel_tls_failover_readonly`（`EXPECT=ok`，测试内部 `SENTINEL FAILOVER`），再跑负向 `sentinel_unknown_master_name`（`EXPECT=reject`，期望 `[redis.sentinel.discovery_failed]`，`EXPECT_MAX_MS` 默认 4000ms）。
  - Windows Git Bash / Docker Desktop 使用 `ANNOUNCE_HOST=stepby-docker-host.localhost`：宿主解析 `*.localhost` 为回环 `127.0.0.1/::1` 直接访问 Docker 发布端口；容器经 `--add-host <alias>:host-gateway` 把同一名字解析到宿主网关（Linux 仍由网关 IP 承担 announce host，证书 SAN 自动加 IP）。`exit_guard` 在 `run` 失败或成功时清理 4 容器 + 网络（`up` 成功保留供 `test` 复用，可用 `down` 清理；`REDIS_SENTINEL_IT_KEEP=1` 失败时保留排障）。
- `.github/workflows/ci.yml`：`redis-integration` job 名称更新为 `Redis TLS + Sentinel integration (TLS / mTLS / startup diagnostics / failover)`，在 `bash scripts/redis_it_ci.sh run` 后追加 step `Run real Redis Sentinel TLS failover integration (multi-host / transparent refresh)` → `bash scripts/redis_sentinel_it_ci.sh run`；job 步数 9→10，总 job 仍 14，`release-gate.needs` 仍 12。
- 未改 `stepby-vue`；无新业务路由/权限键/表/迁移。

### 2.5 排障与修复记录（真实证据）

- 首跑真实集成测试直接以旧脚本拓扑连接 `host.docker.internal:16482` 失败：测试报 `Redis 连接失败[redis.timeout]`（2.06s，`_logs/b692_sentinel_ok.log`）。定位为 Windows 宿主把 `host.docker.internal` 解析到 LAN 地址 `192.168.0.35`，该接口入站被本机防火墙拒绝（`TcpClient` 连接 false），而 `127.0.0.1` 发布端口可连；非产品 Redis 逻辑缺陷。修正脚本 Windows announce host 为 `stepby-docker-host.localhost` + 容器 `--add-host` 网关映射并重签 SAN 后，正向 1.66s 通过、旧主降级写入透明恢复成功（`_logs/b692_sentinel_run.log`）。
- 静态检查首跑：`cargo clippy --offline --locked --lib --tests -- -D warnings` 报 `large_enum_variant`（`RedisClientProviderInner::Direct(redis::Client)` 224 字节 vs Sentinel 8 字节）→ 改 `Direct(Box<redis::Client>)`（`_logs/b692_clippy.log`）；二跑 3 处 `collapsible_if`（真实测试轮询与降级判断）→ 改 let-chain/`is_some_and`（`_logs/b692_clippy2.log`）；三跑 **CLIPPY_EXIT=0**（5m16s，`_logs/b692_clippy3.log`；仅依赖 crate 的 Windows 增量目录清理提示，`stepby-axum` 本身 0 warning / 0 error）。
- 工作区另一窗口并行运行其它项目 Rust 构建导致多次 cargo build 锁等待/CPU 竞争；未终止他人进程，按先后顺序等待锁完成。

## §3 同类横向检索（四维）

检索键：`RedisConfig`、`RedisSentinelConfig`、`build_redis_client`、`RedisClientProvider`、`RedisConnection`、`redis::aio::ConnectionManager`、`redis::Client`、`init_redis`、`subscribe_realtime`、`RedisStreamPublisher`、`[redis.sentinel]`。

1. **同一判据**：`is_requested()`/`validate_shape()`/`build_redis_sentinel_spec`/`resolve_redis_target`/`classify_redis_error`/`sentinel_should_refresh` 各仅一份定义；全仓 `RedisConfig { ... }` 字面量（settings.rs 4 处、mq_drivers.rs、mq_service.rs、db/redis.rs 测试）均已补 `sentinel: RedisSentinelConfig::default()`；`redis` feature 仅在 `Cargo.toml` 单一处声明。
2. **同一入口**：应用 Redis 生产入口共 5 类，全部收敛：① `init_redis`（直连 `ConnectionManager` / Sentinel `SentinelRuntime`，启动预检+分类）；② `initialize` Pub/Sub（`build_redis_client_provider` → `with_pubsub_provider`，每次订阅解析当前主节点）；③ `mq_service::RedisStreamPublisher`（`RedisClientProvider::from_config`，失败清缓存重试一次）；④ `mq` 配置校验（`validate_redis_client_config`，支持两形态）；⑤ `build_redis_client` 仍可被测试/直连构造调用，但 `[redis.sentinel]` 被请求时 fail-closed 防旁路。检索 `redis::Client` 其余出现仅测试断言/`with_pubsub_client` 兼容注入口。
3. **同一渲染分支**：本批无前端渲染改动；配置面 `config.toml.example`、`config_schema.rs`、`settings.rs` Deserialize/Env 覆盖三处字段名一致（`master_name/nodes/username/password`）；`RedisSentinelConfig` Debug 与 `RedisConfig` Debug 均输出脱敏形态（不含 password 明文）。
4. **共享工具的全部调用方**：`ConnectionManager` 类型在生产代码仅剩 `src/db/redis.rs` 内部 `Direct` 变体及注释/预检说明；`state.rs`/`integration_tests`/`ws.rs`/`rate_limit.rs`/`utils/redis.rs` 全部改成 `RedisConnection`；`RedisStore` 仅持 `RedisConnection` + `RedisClientProvider`；无遗留直接 `redis::aio::ConnectionManager` 参数；`stepby-vue` 零变更无需前端验证。

## §4 验证与落地核查

- **配置对账**：`python scripts/config_parity_scan.py --gate` EXIT=0（配置面：结构体 50 / 代码侧键 252 / 模板键 224 / 模板段 47 / 不可判定 112；已知路径 252 / 开放前缀 1）；`--selftest` EXIT=0（合成 49 + 真实正控 5 = 54 条双向）。
- **默认 feature 定向单测**：`cargo test --offline --lib db::redis::tests -- --nocapture --test-threads=1` **6 passed / 0 failed / 2 ignored**（`_logs/b692_unit_redis.log`；含 4 个既有 Redis 诊断测试 + 2 个新增 Sentinel 测试；2 ignored 为真实 TLS/Sentinel 集成测试）。最终源码在 clippy 修复后重跑记录见 `_logs/b692_unit_redis_final.log`。
- **真实 Sentinel TLS 拓扑**：`bash scripts/redis_sentinel_it_ci.sh run` **2/2 PASS / EXIT=0**（最终源码日志 `_logs/b692_sentinel_run_final.log`）：拓扑就绪 `announce=stepby-docker-host.localhost subnet=172.30.92.0/24`；正向 `sentinel_tls_failover_readonly` 输出 `SENTINEL FAILOVER verified: old_port=16482 new_port=16483 keys_after_failover=ok`；负向 `sentinel_unknown_master_name` 输出 `Redis 连接失败[redis.sentinel.discovery_failed]… (85ms)`（≤4000ms）；退出后 `docker ps -a` / `docker network ls` 无 `stepby-redis-sentinel-it*` 残留。
- **格式与静态检查**：`cargo fmt --all -- --check` EXIT=0；`cargo clippy --offline --locked --lib --tests -- -D warnings` 最终 **CLIPPY_EXIT=0**（5m16s，`_logs/b692_clippy3.log`；首跑/二跑告警均已修复）。
- **CI 守卫与 YAML**：PyYAML 读取 `.github/workflows/ci.yml` = 14 jobs / `redis-integration` 10 steps / `release-gate.needs` 12；`python scripts/ci_checkout_guard.py --selftest` + 本体 EXIT=0；`ci_gate_coverage_guard.py --selftest` + 本体 EXIT=0（GATES 脚本门禁 128 + 非脚本 6 = 134）；`ci_lockfile_guard.py --selftest` + 本体 EXIT=0（10 条受管 cargo 命令全部 `--locked`）。
- **文档门禁**：`python scripts/doc_num_guard.py` EXIT=0（代码事实 22 接线文件 / 32 接线点 / ENTRY_COUNT=20 / ALL=20 / label=20 / 限流 80 与手册一致）；`python scripts/run-gates.py --only doc` 提交前 PASS 7 / FAIL 0 / UNRUN 0（`_logs/b692_gates_doc_pre.log`）。
- **悬挂提交**：提交前后 `python scripts/dangling_audit.py` EXIT=0、既有基线无新增（`_logs/b692_dangling_pre.log` / `_logs/b692_dangling_post.log`）。
- **三仓提交与清洁度**：见 §6 收尾记录；`stepby-vue` 保持原 HEAD，无改动。

## §5 未覆盖边界与剩余项推荐顺序（b692 后）

- 本批已闭环：E3 Sentinel 多主机发现与真实故障切换透明恢复（代码/配置/真实 1 主 1 从 2 哨兵 TLS 容器/CI step 全链）。未覆盖：Redis **Cluster** 分片拓扑（需按槽路由/多客户端模型或外部代理）、云托管 Redis CA 真实环境（需外部云凭据）、根仓无 remote 的 GitHub Actions 远端实跑（E1）。
- 推荐顺序：① **E1 远端 CI 实跑**（P1，根仓无 remote，需配置远端/runner 触发 14 job，含 `mq-integration` 与 `redis-integration` 10 steps）；② **E2 真实外部账号/平台凭据/试点用户验收**（P1，业务方前置，禁止 mock/夹具冒充）；③ **E3 Redis Cluster 分片拓扑**（P2，需分槽/多主路由设计）与云托管 CA 真实环境（外部凭据）；④ **R3 ABAC/OPA、R4 云 KMS SDK、R5 高级 BPMN/BI**（P3，需产品立项/外部凭据）；⑤ **R6 NL2SQL 暂缓**。默认只跑本会话定向测试，未跑全量（按十轮节奏留待下一全量轮）。

## §6 收尾提交记录

- `stepby-axum`：`591097b3ceaeac9dc1c5a19ecb56ed035af1e0e1`（commit `591097b`，16 files / +1227 / -58，含 `Cargo.toml`/`Cargo.lock`、`config.toml.example`、`config_schema.rs`、`settings.rs`、`db/redis.rs`、接入面 8 文件与 `docs/testing-guide.md` b692 附录）。
- `root` 主提交：`e2cb1f0c190cf22bfaa94d3174d947702058ee28`（commit `e2cb1f0`，11 files / +514 / -11，含新增 `scripts/redis_sentinel_it_ci.sh`、`.github/workflows/ci.yml` Sentinel step、`README.md`/`deploy/README.md`/`CHANGELOG.md`/`TESTING.md`/路线图、报告 b692、主台账 §101、b687 台账表格裸竖线修复与 `stepby-axum` gitlink → `591097b`）；紧随 docs 哈希回填提交（本文件回填 + `git update-index --chmod=+x scripts/redis_sentinel_it_ci.sh` 修正脚本可执行位 100755）。
- `stepby-vue`：零改动，保持 `6e70799a80fc1546dae15e5f731991df2e66f32c`；顺带修复工作树 `src/api/monitor/mq.ts` 预存 CRLF（blob 本为 LF，仅归一工作树并刷新索引，索引 blob 哈希不变，`eol_discipline.py` 三仓 OK）。
- 收尾核验：三仓 clean、stash 0、root gitlink 与 axum HEAD 一致（`_logs/b692_git_verify.log`）；提交前后 `dangling_audit.py` 均 EXIT=0、既有基线无新增（`_logs/b692_dangling_post.log`）；`rediss://` Sentinel 容器/网络零残留，无遗留 `stepby-redis-sentinel-it*`。
