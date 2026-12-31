# 管理台审计 b693：E3 Redis Cluster 分片拓扑（cluster-async 统一连接 + 跨槽管道/SCAN/INFO 适配 + 真实 3 主 3 从 TLS 联调 + CI 第 11 step）（2026-12-31）

> 批次：b693 ｜ 范围：`stepby-axum/Cargo.toml`、`Cargo.lock`、`src/db/redis.rs`、`src/config/settings.rs`、`config/config.toml.example`、`src/config/config_schema.rs`、`src/service/mq_service.rs`、`src/service/mq_drivers.rs`、`src/shared_store/redis_store.rs`、`src/utils/redis.rs`、`docs/testing-guide.md`；根仓 `scripts/redis_cluster_it_ci.sh`（新增）、`scripts/redis_sentinel_it_ci.sh`、`scripts/redis_it_ci.sh`、`scripts/mq_it_ci.sh`、`.github/workflows/ci.yml` 与文档。
> 结论：b692 遗留的「应用只支持单端点 / Sentinel 动态主节点、无法对接 Redis Cluster 分片拓扑」已真实闭环——启用 `redis` crate 内置 `cluster-async` feature，统一 `RedisConnection`/`RedisClientProvider` 增 Cluster 分支（按槽路由 + MOVED/ASK 自动重定向；跨槽只读管道逐条路由保序；SCAN 按 `CLUSTER SLOTS` 全部主节点扇出；INFO 多主归一化为单主文本；MQ Redis Stream 发布缓存集群连接并刷新重试），配置面新增零行为变化的 `[redis.cluster]`（与 `[redis.sentinel]` 互斥 fail-closed），并以真实 `redis:7-alpine` 3 主 3 从 TLS 六节点拓扑完成 `init_redis` → 分片读写/MGET/管道/Lua/SCAN/PubSub/INFO/真实 `CLUSTER FAILOVER` 透明恢复 + 错口令/不可达种子负向共 3 场景闭环；同轮修复 Windows `*.localhost` 解析依赖、MSYS openssl 空 Subject/Issuer、集群聚合错误分类与测试选键/定向发布四类真实缺陷（含 sentinel/redis_it_ci/mq_it_ci 三份同族脚本）。

## §1 问题与方案比选

### 1.1 现状与根因（b692 报告 §5 遗留）

- b692 后 `init_redis` 与全应用共享态只支持 `Direct(ConnectionManager)` 与 `Sentinel(Arc<SentinelRuntime>)` 两种单主语义；`[redis]` 没有分片种子配置，生产若接 Redis Cluster 只能靠外部代理伪装单端点，或所有分片键落到一个节点。
- Redis Cluster 与单主语义有 5 类不兼容点：① 命令必须按槽位路由并处理 `MOVED`/`ASK` 重定向与拓扑刷新；② 跨槽多键命令与管道在原生集群客户端上会被拒绝（`CROSSSLOT`），而应用存在跨槽只读管道（`auth_gate_check` 的 blacklist/pwd_ver/sso:at 三键、`get_many`）；③ `SCAN` 只覆盖被路由到的单个节点，安全吊销类 `scan_keys_all`（`revoke_tenant_sessions` 等）会静默漏掉其它分片的凭证；④ `INFO` 在集群连接上聚合为「节点地址 → INFO 文本」的 Map，监控/健康页既有解析按单文本处理；⑤ Pub/Sub 订阅、MQ Redis Stream `XADD` 需要集群连接形态；此外一切既有配置缺省时行为必须逐字节不变。
- `redis` 1.7.1 提供 `cluster-async` feature（`ClusterClientBuilder` / `ClusterConnection` 实现 `ConnectionLike`，命令与 `EVAL/EVALSHA` 按首键路由、`MGET/DEL` 按多槽拆分、`SCRIPT LOAD`/`INFO`/`PING` 广播到主节点并聚合响应）；`redis-rs` 原生集群管道要求所有命令同槽，跨槽管道仍会 `CrossSlot`。

### 1.2 方案比选

| 维度 | 候选 A（外部代理 / 单端点） | 候选 B（采用）：`cluster-async` + 统一连接抽象 | 候选 C：引入独立分片客户端库/自研槽表 |
|---|---|---|---|
| 拓扑支持 | 需外部 Redis 代理/Proxy 组件，应用仍单端点 | 原生多主种子发现、槽位路由、MOVED/ASK 重定向与拓扑刷新 | 能力更强但依赖与行为面大 |
| 跨槽语义 | 代理可能替应用合并，行为不可控 | 多键 MGET 由库按多主拆分聚合；跨槽非事务管道由 `cluster_execute_pipeline` 逐条路由保序；事务仍原生拒绝 | 需重写所有调用点语义 |
| 既有兼容 | 零代码但非真实分片 | 缺省 `[redis.cluster]` 空 = 零行为变化；`build_redis_client` 对 Sentinel/Cluster 均 fail-closed 防旁路 | 侵入面高 |
| 可验证性 | 依赖外部代理不可本机闭环 | 真实 `redis:7-alpine` 3 主 3 从 TLS 容器 + 真实 `CLUSTER FAILOVER`，本机/CI 可复现 | 需外部集群环境 |

采用 **B**：复用上游协议实现与既有 `[redis].url` 认证/DB/TLS 解析；`RedisConnectionKind` 增 `Cluster(ClusterConnection)`，`RedisClientProvider` 增 `cluster_connection()` / 集群 `pubsub()`；仅对库能力缺口做最小适配（跨槽管道回退、SCAN 扇出、INFO 归一、MQ 发布缓存列新）。

## §2 落地内容

### 2.1 配置与 schema（默认零行为变化）

- `stepby-axum/src/config/settings.rs`：
  - 新增 `RedisClusterConfig { nodes: Vec<String> }`（`#[serde(default)]`，手写 `Debug` 只输出节点数量）；`is_requested()` = `nodes` 非空；`validate_shape()` 要求至少一个非空地址；`RedisConfig` 新增 `#[serde(default)] pub cluster: RedisClusterConfig`；`apply_env_overrides` 新增 `REDIS_CLUSTER_NODES`（逗号分隔、去空白）；`RedisConfig` Debug 增 `cluster` 字段（脱敏）。
  - 新增 `resolve_redis_topology(config)`（`Direct | Sentinel | Cluster`）：`[redis.sentinel]` 与 `[redis.cluster]` 同时启用时 fail-closed 报互斥；`build_redis_client` 在 Sentinel/Cluster 任一被请求时 fail-closed（防绕过拓扑发现直连单节点）；`validate_redis_client_config` 按拓扑分发（Cluster 走 `build_redis_cluster_spec`，启动校验不建连）。
- `config/config.toml.example` 新增 `[redis.cluster]` 段与说明（与 `[redis.sentinel]` 互斥、`[redis].url` 仅提供认证/DB 0/TLS 方案、REDIS_CLUSTER_NODES 覆盖）；`scripts/config_parity_scan.py --emit-schema` 更新 `src/config/config_schema.rs`（已知路径 252→253，新增 `redis.cluster.nodes`）。

### 2.2 `stepby-axum/src/db/redis.rs`（核心）

- `Cargo.toml`：`redis` features 追加 `"cluster-async"`；`Cargo.lock` 仅新增 `crc16 0.4.0`（redis 槽哈希依赖）与 redis 依赖列表一行，离线可解、`--locked` 通过。
- `RedisInitFailureKind` 扩为 **13 变体**：新增 `ClusterDiscoveryFailed`（诊断码 `redis.cluster.discovery_failed`，安全文案“无法连接 Redis Cluster 节点或集群状态异常，请检查 [redis.cluster].nodes 的主机/端口、集群 slot 覆盖（cluster_state:ok）与认证/TLS 配置”）；`classify_redis_error` 将 `ClusterConnectionNotFound` / `Server(ClusterDown)` 归为 ClusterDiscoveryFailed；`classify_error_text` 增加 `clusterdown` / `cluster down` / `connection to node in cluster not found` / `no connections found` 归为 ClusterDiscoveryFailed，并补 `authentication failed` / `authenticationfailed`（Cluster 全部种子建连失败时 redis-rs 把内层错口令折叠进 `General(Io)` 的 detail 文案，见 §2.5）。
- `RedisClusterSpec` / `build_redis_cluster_spec`：校验拓扑为 Cluster、`validate_shape()`；`[redis].url` 解析认证/DB/TLS 方案（DB 必须为 0，Cluster 仅支持 DB 0）；`nodes` 接受 `redis://`/`rediss://`，拒绝空条目、`#insecure`、Unix socket、`redis://` 与 `rediss://` 混用；节点 TLS 时要求数据连接也启用 TLS；每个种子统一继承 url 的 `redis_settings`，构造 `ClusterClientBuilder`（连接/响应超时与应用配置同源、挂载 `[redis.tls]` 证书材料与 TLS 模式）与同名 `pubsub_clients`。
- `open_cluster_connection`：`ClusterConfig` 连接超时 `REDIS_CONN_TIMEOUT_SECS=5s`、响应超时 `cmd_timeout_secs`；`init_redis_cluster`：外层 5s 建连超时 + `PING`（`cmd_timeout_secs` 超时）并用 `fail_redis_init` 输出稳定诊断码（原始错误仅进服务端 tracing，不外泄 URL/口令）；`init_redis` 按 `resolve_redis_topology` 分发。
- `RedisConnectionKind` 增 `Cluster(ClusterConnection)`；`RedisConnection` 增 `is_cluster()`、`cluster_scan` / `cluster_scan_inner`（先 `CLUSTER SLOTS` 解析全部主节点，再以 `RoutingInfo::SingleNode(ByAddress{host,port})` 逐主节点游标扫描汇总，达 `max_results` 时 `warn` 并截断）；实现 `ConnectionLike`：命令转发 `ClusterConnection::req_packed_command`（按槽路由，`EVALSHA` 走首键路由、`SCRIPT LOAD` 广播全节点）；pipeline 转发 `cluster_execute_pipeline`（非事务且整段调用时逐条经集群路由执行并保序汇总，语义等价“逐个命令”；同槽/事务/分段调用仍走库原生实现，跨槽事务保持显式报错）。
- `info_value_to_text(value)`：单端点 BulkString/SimpleString/VerbatimString 原样返回；Cluster `Value::Map<地址, INFO 文本>` 取地址字典序最小节点文本（监控按单主展示，避免多节点拼接重复键）。
- `RedisClientProvider`：`RedisClientProviderInner` 增 `Cluster(Arc<RedisClusterSpec>)`；`is_cluster()`；`client()` 在 Cluster 模式 fail-closed（无单端点语义）；新增 `cluster_connection()`（按 spec 开 `ClusterConnection`）；`pubsub()` 在 Cluster 模式按种子顺序尝试 `get_async_pubsub()`（单种子超时 5s）。
- 新增单测：`redis_cluster_config_shape_validation_rejects_partial_and_mixed_modes`（仅空条目/混用协议/`#insecure`/Unix socket/DB 非 0/与 Sentinel 互斥/合法 spec/禁止单端点直构）与 `redis_cluster_error_classification_and_info_normalization`（ClusterConnectionNotFound/CLUSTERDOWN/聚合错口令与连接拒绝文案归类、`info_value_to_text` 与 `parse_cluster_slots` 归一）；`#[ignore]` 真实集群测试 `redis_cluster_it_real_sharded_ops`（见 §2.4）。

### 2.3 接入面与共享工具（统一抽象，不留单端点旁路）

- `src/utils/redis.rs`：`scan_keys_inner` 在 `redis.cluster_scan(pattern, max_results)` 返回 `Some` 时直接用集群扇出结果（`scan_keys` 与不截断的 `scan_keys_all` 同受益，吊销/清理不再漏其它分片），非集群连接返回 `None` 继续原单端点 SCAN（零行为变化）。
- `src/shared_store/redis_store.rs`：`info_summary` 改用 `db::redis::info_value_to_text` 把集群 INFO Map 归一为文本（redis 档解析口径不变）；`subscribe_realtime` 走 `RedisClientProvider::pubsub()`（Cluster 订阅按种子节点建立，经典 Pub/Sub 在集群内经总线广播）。
- `src/service/mq_service.rs`：`RedisStreamPublisher` 增 `cached_cluster: RwLock<Option<ClusterConnection>>`、`resolve_cluster_connection`（MQ 超时内建连并缓存）、`publish_once_cluster`（与单端点同形 `XADD` 命令）；`publish` 在 `is_cluster()` 时先走集群连接，失败清缓存重试一次（等价 Sentinel 分支语义）。
- `src/service/mq_drivers.rs` 与 `src/config/settings.rs` 的 `RedisConfig { .. }` 字面量统一补 `cluster: Default::default()`（编译期保证无遗漏）。
- 未改 `stepby-vue`；无新业务路由/权限键/表/迁移。

### 2.4 真实拓扑脚本与 CI

- 新增根仓 `scripts/redis_cluster_it_ci.sh`（`run|up|test|down`，LF，chmod 755）：
  - 自定义桥接网络 `stepby-redis-cluster-it-net` 子网 `172.30.93.0/24`，6 节点静态 IP `172.30.93.21..26`，宿主发布端口 `16500..16505`（容器内 `tls-port` 与宿主端口一致，总线端口 = `tls-port+10000`），`redis:7-alpine`，`port 0`、全程 `tls-port`/`tls-cluster yes`/`tls-replication yes`/`requirepass+masterauth`，自签 CA（`basicConstraints=critical,CA:TRUE`、`keyUsage=critical,keyCertSign,cRLSign`）与服务端证书（SAN 含 `DNS:localhost,DNS:host.docker.internal,IP:127.0.0.1` 与 6 个节点 IP，EKU `serverAuth,clientAuth`）。
  - 拓扑编排：`CLUSTER MEET` 两两组网（等待 `cluster nodes` 6 节点）、`CLUSTER ADDSLOTSRANGE` 三段槽位（0-5460 / 5461-10922 / 10923-16383）、`CLUSTER REPLICATE` 把 node4..6 挂到 node1..3、等待三主 `cluster_state:ok` 与三从 `master_link_status:up`（全部循环轮询，无固定长 sleep）。
  - Windows Git Bash / Docker Desktop 端点策略：`ANNOUNCE_HOST=127.0.0.1` + `cluster-preferred-endpoint-type hostname`（`cluster-announce-hostname 127.0.0.1`，宿主按证书 IP SAN 校验；容器内集群总线/复制走 `cluster-announce-ip` 容器静态 IP）；Linux 用 `endpoint=ip`（`CLUSTER SLOTS` 返回容器 IP，宿主与容器均可达）。`exit_guard` 在 `run` 结束清理 6 容器 + 网络，`REDIS_CLUSTER_IT_KEEP=1` 失败保留排障，`REDIS_CLUSTER_IT_*` 可覆盖端口/镜像/工作目录/前缀。
  - `run_tests` 三场景（经 `init_redis` 生产入口）：正向 `cluster_tls_sharded_ops`（`EXPECT=ok`）与负向 `cluster_wrong_password`（期望 `[redis.auth_failed]`）、`cluster_unreachable_seed`（期望 `[redis.connection_refused]`，可用 `REDIS_CLUSTER_IT_UNREACHABLE_REASON` 覆盖），负向断言诊断码与 fail-fast ≤ `REDIS_CLUSTER_IT_FAIL_FAST_MAX_MS` 默认 4000ms。
  - 正向集成测试 `db::redis::tests::redis_cluster_it_real_sharded_ops` 断言：连接为 Cluster 形态；`CLUSTER SLOTS` 至少 3 段并挑出落在 3 个不同主节点的键；三键 `SET/GET` 分片路由；跨槽三键 `MGET` 聚合；跨槽只读管道（`auth_gate_check` 同形）逐条路由保序返回 3 值；同槽管道原生路径；Lua `EVALSHA` 首次 `NoScript` → `SCRIPT LOAD` 广播 → 重试成功且二次调用命中（独立计数器键，避免对字符串键 `INCR`）；`scan_keys`/`scan_keys_all` 扇出覆盖所有分片键；`provider.pubsub()` 订阅 + 定向到订阅节点的 `PUBLISH` 计数 ≥1 且集群广播收到消息；`INFO` 返回 Map 且 `info_value_to_text` 含 `redis_version`；对承载 `keys[0]` 的主节点副本执行真实 `CLUSTER FAILOVER`，拓扑收敛后既有 `RedisConnection` 不重建即以 `SET/GET/ROLE` 验证透明恢复。
- `.github/workflows/ci.yml`：`redis-integration` job 名称更新为 `Redis TLS + Sentinel + Cluster integration (TLS / mTLS / diagnostics / failover / sharding)`，在 Sentinel step 后追加 `Run real Redis Cluster TLS sharded integration (3 masters / 3 replicas / failover)` → `bash scripts/redis_cluster_it_ci.sh run`；job 步数 10→11，总 job 仍 14，`release-gate.needs` 仍 12。

### 2.5 排障与同族修复（真实证据）

- 首跑真实集群测试（00:38 测试二进制，旧脚本 Windows 通告 `stepby-docker-host.localhost`）即失败：`init_redis(cluster) 失败: Redis 连接失败[redis.timeout]`（0.02s 级返回，非真实 5s 超时）。定位：本机 Windows 解析器不解析 `*.localhost`（`[System.Net.Dns]::GetHostAddresses('stepby-docker-host.localhost')` 报“不知道这样的主机”，`socket.getaddrinfo` 11001），而 Docker Desktop 下宿主只有回环 `127.0.0.1` 可达发布端口（实测 `172.30.93.21:16500`、`192.168.0.35:16500`、`192.168.65.254:16500` 全部 2s 连接超时，仅 `127.0.0.1:16500` 0.02s 成功）。修正：集群脚本 Windows 通告 `127.0.0.1` + `cluster-preferred-endpoint-type hostname`（`CONFIG SET cluster-announce-hostname 127.0.0.1` 实测 `OK`、`CLUSTER SLOTS` 返回 `127.0.0.1`、`INFO replication` 的 `master_host` 仍为容器 IP `172.30.93.21` 证明总线/复制走 `cluster-announce-ip` 不受影响）；拓扑重建后正向首次通过（`_logs/b693_cluster_positive.log`：`CLUSTER FAILOVER verified: old=127.0.0.1:16502 new=127.0.0.1:16505 shard_key_ok=true pipelined_scan_pubsub_ok=true`）。
- 正向首跑第二处失败：Lua 脚本 `INCR` 作用在已 `SET` 成字符串的 `keys[0]` 上，Redis 报 `value is not an integer or out of range script: ... on @user_script:1`（脚本行为正确，是测试选键错误）→ 改用独立计数器键 `stepby-cluster-it:script:<pid>`，并补二次调用命中 `EVALSHA` 断言与清理 `DEL`；同时 `PUBLISH` 返回值在 Cluster 下只统计**发布节点本机**订阅者，把 `PUBLISH` 用 `ByAddress` 定向到 `provider.pubsub()` 所在的 seed 节点（由 `CLUSTER SLOTS` 反查其 host），使计数断言确定成立且仍验证集群广播送达。
- 负向错口令分类缺陷：首测报 `Redis 连接失败[redis.connection_failed]` 而非 `[redis.auth_failed]`（`_logs/b693_test_prev.exe` 复现，122ms 级）。根因：Redis Cluster 全部种子建连失败时 redis-rs 返回 `RedisError::from((ErrorKind::Io, "Failed to create initial connections", err.to_string()))`，内层 `Password authentication failed - AuthenticationFailed` 只存在于 detail 文案、`kind()` 为 Io 且无 source 链 → `classify_error_text` 未覆盖 `authentication failed` 落到 `Other`。修正：文案分类补 `authentication failed` / `authenticationfailed`，单测补聚合错口令（→ AuthFailed）与聚合 `Connection refused (os error 10061)`（→ ConnectionRefused）两条断言；最终重跑错口令得 `[redis.auth_failed]` 122ms。
- 负向不可达种子期望码修正：实得 `Redis 连接失败[redis.connection_refused]`（2073ms，与单端点连接拒绝分类一致且更精确）→ 脚本默认期望码由 `[redis.cluster.discovery_failed]` 改为 `[redis.connection_refused]`（保留 `REDIS_CLUSTER_IT_UNREACHABLE_REASON` 覆盖）。
- 同族修复 ①（Windows 主机名依赖，b692 Sentinel 脚本）：用同一判据复核，Sentinel 脚本仍依赖 `stepby-docker-host.localhost`，当前网络下宿主不解析该名（`redis.timeout`）。改为 **回环代理模式**（仅 `IS_MSYS=1` 且默认通告地址）：`ANNOUNCE_HOST=127.0.0.1`，容器改为以 `/etc/redis/loopback-entrypoint.sh` 启动——用镜像内置 busybox `nc -lk -p <port> -e /etc/redis/fwd-<port>.sh` 把容器回环上的宿主发布端口（`16482`/`16483`）转发到 `host-gateway` 同名端口（master 转发 replica 端口供降级后复制、replica 转发 master 端口、两哨兵两者都转发），主从/哨兵全部配置与 `replica-announce`/`sentinel monitor` 统一写 `127.0.0.1`，回环模式关闭 `sentinel announce-hostnames`（避免把 IP 字面量反查成主机名）；哨兵间仍走容器 IP 直连。复验：拓扑就绪 `loopback_proxy=1`，`SENTINEL FAILOVER verified: old_port=16482 new_port=16483 keys_after_failover=ok`，未知 master `[redis.sentinel.discovery_failed]` 58ms（`_logs/b693_sentinel_run.log`）。
- 同族修复 ②（MSYS openssl 空 Subject/Issuer，Sentinel + redis_it_ci + mq_it_ci 三脚本）：Python TLS 客户端连 Sentinel 报 `SSLCertVerificationError: certificate verify failed: Issuer name empty`；检查脚本证书 `subject=`/`issuer=` 为空。根因：Git Bash 下 `subject_arg()` 生成 `//CN=...`，本机 OpenSSL 3.5.7 收到后生成空 Subject/Issuer（独立复现：`-subj '//CN=double-slash'` → `subject=` 空；`MSYS_NO_PATHCONV=1 openssl ... -subj '/CN=single-noconv'` → `CN=single-noconv`），且 CA 证书缺 `basicConstraints: CA:TRUE`。修正：三脚本统一为 `winpath()`（`cygpath -m`）+ `openssl_cmd` 在 MSYS 下加 `MSYS_NO_PATHCONV=1` + 单斜杠 `-subj "/CN=..."` + CA 加 `-addext "basicConstraints=critical,CA:TRUE"` 与 `-addext "keyUsage=critical,keyCertSign,cRLSign"`、服务端证书 EKU 补 `clientAuth`；验证：三脚本证书 Subject/Issuer 均非空（`redis_it_ci.sh run` 9/9 PASS、`mq_it_ci.sh up` 成功且真实 Kafka 19093/19095 mTLS 握手 TLSv1.3 成功、错 CA 被拒、`server.p12` 含有效 CN/Issuer）。
- 构建环境排障（非产品缺陷）：本机 PowerShell 5.1 下 `Launch-VsDevShell.ps1` 因环境同时存在 `HTTPS_PROXY`/`https_proxy` 大小写重复键抛错致 `INCLUDE` 未设置，`sasl2-sys` 构建脚本 `nmake build failed: program not found`（`_logs/b693_mq_test.log`）；改由 `cmd /c call VsDevCmd.bat -arch=amd64 -no_logo` 提供完整 MSVC 环境（`_logs/b693_mq_test.cmd`）重跑。
- 工作区另一窗口并行运行其它项目 Rust 构建（toolchain `1.99.0`）导致 CPU/内存竞争与 cargo 锁等待；未终止他人进程，按先后顺序等待锁完成。

## §3 同类横向检索（四维）

检索键：`RedisClusterConfig`、`cluster-async`、`resolve_redis_topology`、`RedisTopology::Cluster`、`is_cluster`、`cluster_scan`、`cluster_execute_pipeline`、`info_value_to_text`、`cluster_connection`、`RedisConfig {`、`RedisInitFailureKind`、`subject_arg`、`//CN=`、`stepby-docker-host.localhost`、`redis.cluster.discovery_failed`、`[redis.cluster]`。

1. **同一判据**：`resolve_redis_topology` 为 Direct/Sentinel/Cluster 唯一分派点（互斥校验仅此一处）；`build_redis_client` 对两种动态拓扑均 fail-closed；`validate_redis_client_config` 按拓扑分发；`classify_redis_error`/`classify_error_text` 各一份；`RedisConfig { ... }` 字面量全仓 7 处（settings.rs 4、mq_drivers.rs、mq_service.rs、db/redis.rs 测试 3 处由编译期保证）均已补 `cluster`；`redis` feature 单一处声明。
2. **同一入口**：应用 Redis 生产入口 5 类全部覆盖：① `init_redis`（Direct/Sentinel/Cluster 三形态，Cluster 建连超时+PING+分类）；② `initialize` Pub/Sub（`RedisClientProvider::pubsub()`，Cluster 按种子顺序尝试）；③ `mq_service::RedisStreamPublisher`（`is_cluster()` 分支缓存集群连接、失败清缓存重试一次）；④ `mq` 配置校验（`validate_redis_client_config` 支持三形态）；⑤ `build_redis_client` 拒绝 Sentinel/Cluster 直连。共享工具：SCAN（`scan_keys`/`scan_keys_all` → `cluster_scan` 扇出，吊销类全量不再漏分片）；INFO（`health /metrics`、`monitor_cache_handler`、`monitor_observability_handler` 均经 `store.info_summary()` → `info_value_to_text` 归一）；会话吊销 Lua（`redis_store` 三键 `blacklist:{hash}` / `online:{hash}` / `sso:at:{hash}` 均带同槽 hash tag，`EVALSHA` 按首键路由天然同槽）；限流 Lua（单键 `KEYS[1]`）。
3. **同一渲染分支**：本批无前端改动；配置面 `config.toml.example`、`config_schema.rs`、`settings.rs` Deserialize/Env 覆盖三处字段名一致（`nodes`）；`RedisClusterConfig` Debug 只输出数量、`RedisConfig` Debug 含脱敏 `cluster`。
4. **共享工具的全部调用方**：`subject_arg` 同类点 3 份脚本（`redis_sentinel_it_ci.sh`、`redis_it_ci.sh`、`mq_it_ci.sh`）全部改为 `winpath()`+`MSYS_NO_PATHCONV` 形态并重验证（2/2、9/9、mq 见 §4）；`*.localhost` 依赖仅 `redis_cluster_it_ci.sh` 与 `redis_sentinel_it_ci.sh` 两处 → 分别改为 `127.0.0.1` 通告与回环代理+容器内转发；`ConnectionManager` 仍只在 `Direct` 变体与预检使用，无新旁路。

## §4 验证与落地核查

- **配置对账**：`python scripts/config_parity_scan.py --gate` EXIT=0（配置面：结构体 51 / 代码侧键 253 / 模板键 225 / 模板段 48 / 不可判定 113；已知路径 253 / 开放前缀 1）；`--selftest` EXIT=0。
- **默认 feature 定向单测**：`cargo test --offline --lib db::redis::tests -- --nocapture --test-threads=1` **8 passed / 0 failed / 3 ignored**（`_logs/b693_unit_redis.log`；含新增 2 个 Cluster 单测与聚合错误分类断言；3 ignored 为真实 TLS/Sentinel/Cluster 集成测试）。
- **真实 Redis Cluster 3 主 3 从 TLS**：`bash scripts/redis_cluster_it_ci.sh run` **3/3 PASS / RUN_EXIT=0**（`_logs/b693_cluster_run.log`）：拓扑 `endpoint=hostname announce=127.0.0.1 subnet=172.30.93.0/24`；正向 `cluster_tls_sharded_ops` 输出 `CLUSTER FAILOVER verified: old=127.0.0.1:16502 new=127.0.0.1:16505 shard_key_ok=true pipelined_scan_pubsub_ok=true`（0.57s）；负向 `cluster_wrong_password` `[redis.auth_failed]` 122ms；`cluster_unreachable_seed` `[redis.connection_refused]` 2073ms（≤4000ms）；退出后无 `stepby-redis-cluster-it*` 容器/网络残留。
- **Sentinel 复验（同族修复后）**：`bash scripts/redis_sentinel_it_ci.sh run` **2/2 PASS / RUN_EXIT=0**（`_logs/b693_sentinel_run.log`）：`announce=127.0.0.1 loopback_proxy=1`；正向 `SENTINEL FAILOVER verified: old_port=16482 new_port=16483 keys_after_failover=ok`；负向未知 master `[redis.sentinel.discovery_failed]` 58ms。
- **Redis TLS/mTLS 复验（证书修复后）**：`bash scripts/redis_it_ci.sh run` **9/9 PASS / RUN_EXIT=0**（`_logs/b693_redis_it_run.log`）：正向 3（verify_full 升级 0.15s / url+CA 0.08s / mTLS 0.10s）+ 负向 6（错 CA、未配 CA、主机名不符、缺客户端证书、错口令、端口拒绝）全部断言通过。
- **MQ 证书同族修复验证**：`MQ_IT_KEEP=1 bash scripts/mq_it_ci.sh up` EXIT=0（RabbitMQ/NATS/Kafka 三容器就绪）；以新证书对真实 Kafka mTLS 端口做 TLS 握手：19093 SSL mTLS / 19095 SASL_SSL mTLS 均 `TLS OK TLSv1.3`，`wrong-ca` 被拒（`SSLCertVerificationError`）；`server.p12` 中服务端与 CA 证书 Subject/Issuer 均非空。- **MQ 完整联调复验（证书同族修复后）**：`bash scripts/mq_it_ci.sh test` **8/8 场景 PASS / RUN_EXIT=0**（`_logs/b693_mq_test2.log`：RabbitMQ+Kafka PLAINTEXT+NATS 3 passed 6.85s、Kafka SSL mTLS 0.75s、SASL_PLAINTEXT PLAIN 0.66s、SCRAM-SHA-256 0.67s、SASL_SSL SCRAM-SHA-512+mTLS 0.79s、负向错口令/错 CA/缺客户端证书各 5.2s；本机需经 `cmd /c call VsDevCmd.bat` 并补 Windows SDK `Include`/`Lib`/`rc.exe` 路径后运行，详见 §2.5）。
- **格式与静态检查**：`cargo fmt --all -- --check` EXIT=0；`cargo clippy --offline --locked --lib --tests -- -D warnings` **CLIPPY_EXIT=0**（6m22s，`_logs/b693_clippy.log`，零告警）；`RUSTDOCFLAGS="-D warnings" cargo doc --offline --locked --no-deps --document-private-items` **DOCGATE_EXIT=0**（6m36s，`_logs/b693_docgate.log`）。
- **CI 守卫与 YAML**：PyYAML 读取 `.github/workflows/ci.yml` = 14 jobs / `redis-integration` 11 steps / `release-gate.needs` 12；`python scripts/config_parity_scan.py --gate/--selftest` EXIT=0、`ci_checkout_guard.py --selftest/本体` EXIT=0、`ci_gate_coverage_guard.py --selftest/本体` EXIT=0、`ci_lockfile_guard.py --selftest/本体` EXIT=0（`_logs/b693_guards.log`）。
- **文档门禁**：`doc_num_guard.py` EXIT=0；`md_table_guard.py` EXIT=0；`doc_heading_guard.py` EXIT=0；`doc_dup_guard.py --gate` EXIT=0；`doc_entry_glue_scan.py --gate` EXIT=0；`doc_delta_guard.py --selftest`/本体 EXIT=0；`doc_baseline_check.py --gate` EXIT=0；`eol_discipline.py` EXIT=0（`_logs/b693_doc_guards2.log`）。
- **悬挂提交**：提交前 `python scripts/dangling_audit.py` EXIT=0、既有基线无新增（`_logs/b693_dangling_pre.log`）；提交后复跑见 §6。

## §5 未覆盖边界与剩余项推荐顺序（b693 后）

- 本批已闭环：E3 Redis Cluster 分片拓扑（代码/配置/真实 3 主 3 从 TLS 容器/CI 第 11 step 全链）与两个同族脚本预存缺陷（Windows `*.localhost`、MSYS openssl 空 Subject/Issuer）。未覆盖：云托管 Redis（Sentinel/Cluster）真实 CA 环境（需外部云凭据）、根仓无 remote 的 GitHub Actions 远端实跑（E1）。
- 推荐顺序：① **E1 远端 CI 实跑**（P1，根仓无 remote，需配置远端/runner 触发 14 job，含 `mq-integration` 与 `redis-integration` 11 steps）；② **E2 真实外部账号/平台凭据/试点用户验收**（P1，业务方前置，禁止 mock/夹具冒充）；③ **E3 云托管 Redis CA/拓扑真实环境**（P2，需外部云凭据）；④ **R3 ABAC/OPA、R4 云 KMS SDK、R5 高级 BPMN/BI**（P3，需产品立项/外部凭据）；⑤ **R6 NL2SQL 暂缓**。默认只跑本会话定向测试，未跑全量（按十轮节奏留待下一全量轮）。

## §6 收尾提交记录

- `stepby-axum`：`ff3da748ef667454c75676be8ba7df755017e7a4`（commit `ff3da74`，11 files / +1375 / -53，含 `Cargo.toml`/`Cargo.lock`、`config.toml.example`、`config_schema.rs`、`settings.rs`、`db/redis.rs`、`mq_service.rs`/`mq_drivers.rs`、`redis_store.rs`、`utils/redis.rs` 与 `docs/testing-guide.md` b693 附录）。
- `root` 主提交：`d347208502b8d6fa91a96c90b582a050b2fd7b4f`（commit `d347208`，13 files / +779 / -88，含新增 `scripts/redis_cluster_it_ci.sh`、`.github/workflows/ci.yml` Cluster 第 11 step、同族修复 `scripts/redis_sentinel_it_ci.sh`/`redis_it_ci.sh`/`mq_it_ci.sh`、`README.md`/`deploy/README.md`/`TESTING.md`/`CHANGELOG.md`/路线图/报告 b693/主台账 §102 与 `stepby-axum` gitlink → `ff3da74`）；紧随 docs 哈希回填提交（本文件 §6 回填 + 主台账 §102 收尾 + `git update-index --chmod=+x scripts/redis_cluster_it_ci.sh` 修正脚本可执行位为 100755）。
- `stepby-vue`：零改动，保持原 HEAD `6e70799a80fc1546dae15e5f731991df2e66f32c`。
- 收尾核验：三仓 clean、stash 0、root gitlink 与 axum HEAD 一致；提交后 `dangling_audit.py` EXIT=0、既有基线无新增；真实集群/Sentinel/Redis TLS/MQ 容器与网络零残留（`stepby-redis-cluster-it*`/`stepby-redis-sentinel-it*`/`stepby-redis-it-*`/`stepby-mq-it-*` 均已清理）。
