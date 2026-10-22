# 单文件零依赖部署方案 v5（2026-10-01 · 待拍板）

> 关联：`AGENTS.md` A1 / A2 / A3。演进：v1（缺口识别）→ v2（SharedStore + 引导）→ v3（S1–S4 安全分级）→
> v4（多租户 + SSO 全链路精读修正）→ **v5（初衷过滤 + LocalStore 纯 SQL 化）**。
> **v5 两个核心变化**：
> ① 以"单文件部署就能运行"初衷过滤问题清单——**真阻塞（G1/G4/G5/G6）必须解决；与初衷无关项（G7/R1-redis 档/G8/G9）解耦出方案范围**；
> ② LocalStore 从"moka+Mutex 混合内存 + 顺序性契约"（4 套机制）改为**纯 SQL 承载**（1 套机制）：S1/S2 全部落业务同库，
> S3 直通——三键 Lua 变**单事务真原子**，实现量与可证伪性全面优于混合方案。
> **v5.1 增补（档位切换，回应"运行后能否自选开启 Redis"）**：S1 权威层提升为**两档共用**——DB 永远是权威，
> redis 档 = 双写 DB（低频写）+ Redis 读缓存 + **启动期幂等回填**。效果：**单文件起步 → 一键开启 Redis → 不满意退回**，
> 全程重启即切、无需数据迁移、无需全员重登（S2 短期态除外，自然过期，见 §4.5）。

---

## 0. 目标与达成判定

空目录双击 `./stepby-axum` 即可跑通（无 Redis、无独立 DB 服务、无配置文件），同时不破坏存量多实例语义、不引入安全退化。

| # | 判定项 | 标准 |
|---|---|---|
| 1 | 零配置启动 | 空目录 + 无 config.toml + 无环境变量 → 启动成功，自动建 `data/`，打印访问地址与默认账号 |
| 2 | 存量零变更 | 配了 `[redis]` 的存量部署 → 行为逐字节等价（auto 档走 Redis，连不上仍 fail-fast） |
| 3 | 多实例守卫 | local 档 + 多实例信号 / 第二进程占同一 data 目录 → 拒绝启动 |
| 4 | 重启一致性（安全） | local 档重启后，已吊销/已改密/已停用/已删除/已停用租户的令牌**仍失效**（S1 不丢） |
| 5 | 双档语义一致 | redis 档与 local 档同操作序列 → 同结果（含多租户踢线、SSO RT 轮换重放、GDPR 吊销） |

---

## 1. 现状证据（grep + 真读取实测）

### 已具备
rust-embed 前端嵌入；SQLite 一等公民（`pool.rs` WAL + busy_timeout + max_conn=1）；`lto=fat/strip`；优雅关闭（SIGTERM+10s）；`/health`+`/metrics`；三大先例（`StorageBackend` 的 `Arc<dyn>`+async_trait、`[rate_limit].mode=local|redis` 默认 local、`cluster_mode` 模式开关）；`utils::redis::cmd_timeout` 统一 3s；moka（response_cache）；迁移种子 admin/admin123。

### 缺口
| # | 缺口 | 证据 |
|---|---|---|
| G1 | Redis 硬依赖 | `state.rs:31`；34 文件 `redis.clone()`（31 业务 + 3 测试） |
| G2 | 批量命令 | `redis::pipe()` 12 文件/13 处（auth 中间件每请求 5 键、`auth_service` 4 写、`sso_service` 2 键 GET、`sys_tenant_service` SETEX×2） |
| G3 | 跨键原子 | **三键 Lua ×3 处**：`monitor_online_handler`（强退）、`sys_tenant_service:2448`（REVOKE_SESSION_SCRIPT 租户踢线逐 token）、（logout 链路）；**四写 pipeline**：`auth_service:1228`（互踢） |
| G4 | 零配置引导缺失 | `settings.rs:2476-2485` REDIS_URL 必需 bail；`:2586` 占位符 bail |
| G5 | `data/` 未自建 | SQLite `mode=rwc` 不建目录 |
| G6 | JWT secret 无引导 | 缺失即拒绝启动 |
| G7 | `config_version` 未落地 | 全仓 0 命中 |
| G8/G9 | 并发上限缺失 / bench 占位 | Semaphore 仅测试；`[[bench]] example` |

---

## 1.5 初衷过滤（v5 新增：问题是否真实存在 × 是否属于"单文件部署"范畴）

以"空目录双击就能运行"为唯一判据，对 v4 问题清单逐项裁决（真读取证实）：

| 问题 | 真实性证据 | 对初衷裁决 |
|---|---|---|
| G1 Redis 硬依赖 | `main.rs:40` `AppInitializer::run(...).await?`（`init_redis` 失败即退出）；auth 中间件每请求 5 键 fail-closed 503 | **真阻塞，必须解决** |
| G4 零配置引导 | `settings.rs:2476-2485` `from_env_only` 把 `REDIS_URL` 列必需 bail；`JWT_SECRET`/占位符 bail；`.env` 证实当前开发环境靠 env 注入（无 .env 无 config 的空目录必然失败） | **真阻塞，必须解决** |
| G5 `data/` 目录 | SQLite `mode=rwc` 不建父目录；全仓 `create_dir_all` 无 `data/` | **真阻塞，一行修复** |
| G6 JWT secret 引导 | 缺失即 bail；`validate_secrets` deny-list 拒弱密钥（CSPRNG 生成不命中） | **真阻塞** |
| captcha/锁/幂等的承载 | 登录主链路（captchaEnabled 默认 on）+ job 防重入 + fail-closed | **真阻塞**（S2 必须有 local 承载） |
| G2 pipe 批量 | 12 文件/13 处 | 真约束（接口保留；local 档 S3 部分直通后工作量减半） |
| G3 三键原子 | 踢线/强退为管理操作，local 档必须可用 | 真约束（v5：DB 事务真原子，见 §3.4） |
| G7 `config_version` | A3 自定规则，与单文件部署无关 | **解耦**：独立小修，不捆绑本方案 |
| R1-redis 档（投影键重建） | 真实存在的存量窗口，但属 redis 档问题 | **解耦**：独立小修（local 档 DB 求值天然不受影响） |
| G8/G9 并发上限/bench | A2/D11 规则 | **解耦**：P1，不捆绑 |

> 新增键族发现：`ws_conn:{user_id}`（**第 17 类**，WebSocket 连接计数上限；`main.rs:42-47` 启动重置陈旧计数防 429）→ S2，丢失=防护重置，local 档内存/DB 均可。

---

## 2. 共享态全量键族（真读取后完整盘点）与四级分类

### 2.1 完整键族（v4 补全 SSO/多租户后共 17 类）

| 级别 | 键 | 语义（真读取证据） | 丢失后果 |
|---|---|---|---|
| **S1 安全态（持久化必须）** | `blacklist:{hash}` | 登出/踢线/租户停用写入；auth 中间件每请求查 | 复活方向：已吊销令牌复活 |
| | `pwd_ver:{uid}` | 改密/停用/删除 INCR；claim 版本比对（`auth.rs:83-85`；`sys_user_handler:737-756` 含 **DECR 回滚补偿**） | 复活方向：已失效用户令牌复活 |
| | `tenant:state:{tid}` / `tenant:exp:{tid}` | 租户停用/宽限/到期三态投影（`common/tenant.rs:17-45`）；**"键缺失视为 Active，事实源仍是库表"** | 复活方向：已停用租户存量令牌在键重建前复活（**存量缺陷窗口**，见 §3.6-R1） |
| | `sso:at:{hash}`（历史 JWT 型阻断用途） | v4-F1 双路径第二道阻断（第一道 = blacklist，转写 TTL≥24h） | 复活方向（第二道）；随 A 形态上线成死代码 |
| **S2 一次性/会话态** | `sso:code:{code}` | 授权码 GETDEL（60s） | 失效方向 |
| | `sso:rt:{hash}` | RT 绑定（RefreshBinding，GETDEL 轮换防并发双用/重放，`sso_service:1442-1548`） | 失效方向（用户重登） |
| | `sso:at:{hash}`（v5 不透明 AT 会话） | AT 绑定（AccessBinding；userinfo/introspect/revoke 权威结构） | 失效方向：SSO 会话掉线 |
| | `online:{hash}` | OnlineSession（含 `tenant_id`、`source`；租户在线列表/看板隔离承载，`TENANT_FILTER_MATRIX` 登记） | 失效方向 |
| | `user_sessions:{uid}:{ip}:{browser}` | **同设备互踢索引**（仅清 online 展示，JWT 刻意不进黑名单，`auth_service:1186-1190`） | 失效方向：同设备多会话并存 |
| | `captcha:{uuid}:{ip}` | GETDEL 防重放 | 失效方向 |
| | 幂等槽 `idempotency:*` | SETNX + 失败 DEL，fail-closed | 失效方向 |
| | 调度锁 `lock:*` / 整轮互斥 | **单实例 job 防重入也需要**；SETNX+UUID+Lua CAS+续期+RAII | 失效方向（可能重复执行一轮） |
| | `login_fail:{u}` / `totp:login_fail:{u}` | INCR+EXPIRE Lua（`auth_service:60-67`） | **防护重置**（变弱方向，可接受，文档明示） |
| | consent ticket / webauthn state | 一次性票据（默认 off） | 失效方向 |
| **S3 性能缓存** | 权限/配置/字典/菜单/角色/`totp:enabled:{uid}`/`tenant:host:{domain}`/user_sessions 之外的 cache-aside | 15+ service | 仅变慢 |
| **S4 观测运维** | health PING / metrics INFO / 缓存监控 scan / 启动期转写（`initialize` revoke_legacy SCAN） | — | 无 |

**分级判据（精确化）**：**丢失导致"复活/越权" ⇒ S1 必须持久化；丢失导致"失效/重置" ⇒ S2 可内存（须文档明示）；仅性能 ⇒ S3**。

### 2.2 关键语义（真读取确认，迁移必须保持）

1. **Set 集合索引**：`sso:user_rt:{uid}` / `sso:user_at:{uid}`（SADD + EXPIRE=ttl+60；SREM 移除），用于登出/强退/改密**全量吊销**；读路径有 **EXISTS 悬空自愈**（`sso_service:1285-1286`）。
2. **租户踢线**（`sys_tenant_service:1915-2115`）：SCAN `online:*` + SCAN `sso:rt:*` 均**不截断**（第九批修复过"截断漏清"P0 缺陷）→ MGET → 按 `tid` 过滤（**tid=0 legacy 回查 sys_user**）→ 逐 token 三键 Lua（SETEX blacklist + DEL online + DEL sso:at）→ RT 分批 DEL（500/批）→ **PAT 直接 UPDATE DB**（status '0'→'1'，PAT 吊销已落库）。
3. **D6 偏离登记**：项目曾评估 `tenant:sso_rt:{tid}` 索引并**判定不做**（三写入点一致性负担 > 净收益）——local 档同理：内存全量遍历即可，无需索引键。
4. **互踢**（`auth_service:1185-1269`）：GET user_sessions（条件依赖）→ 4 写 pipeline（**best-effort**，失败不阻断登录）。
5. **三键 Lua 顺序敏感性**：blacklist 必须先落（安全单调），online/sso:at 后清；反向会出"已显示下线但 token 仍活"。

---

## 3. `SharedStore` 抽象设计（v4）

### 3.1 形态与档位

`#[async_trait] trait SharedStore: Send + Sync` + `Arc<dyn SharedStore>`（对齐 StorageBackend 范式）。
`[cache].mode = auto | local | redis`（默认 auto；url 有效→redis 且连不上 fail-fast；缺省→local）。
**local 档 = S1 落 DB + moka 热读；S2/S3 进程内**。命名 `local` 对齐 `[rate_limit].mode=local` 口径。

### 3.2 接口清单（一次定稿；按语义建模，不按 Redis 命令建模）

```rust
#[async_trait]
pub trait SharedStore: Send + Sync {
    // ── S1 安全态（语义接口；实现内部保证持久化）──
    async fn revocation_get(&self, token_hash: &str) -> Result<bool, StoreError>;
    async fn revocation_add(&self, token_hash: &str, exp_at: i64) -> Result<(), StoreError>;
    async fn pwd_ver_get(&self, uid: &str) -> Result<u64, StoreError>;
    async fn pwd_ver_incr(&self, uid: &str) -> Result<u64, StoreError>;
    /// 租户三态求值：local = 读 sys_tenant + eval_tenant_runtime_state（消除键缺失窗口）
    async fn tenant_runtime(&self, tid: i64) -> Result<TenantRuntimeState, StoreError>;
    /// 踢线原语（覆盖三键 Lua）：S1 先行、S2 后置（§3.4 顺序性契约）
    async fn revoke_session(&self, token_hash: &str, blacklist_ttl: u64) -> Result<(), StoreError>;
    /// 全量吊销索引（覆盖 user_rt/user_at Set + SCAN 全量；local 档 = 内存遍历自愈）
    async fn revoke_all_for_user(&self, uid: &str) -> Result<u64, StoreError>;

    // ── S2 一次性态 ──
    async fn consume(&self, key: &str) -> Result<Option<String>, StoreError>;       // GETDEL
    async fn set_nx_ex(&self, key: &str, v: &str, ttl: u64) -> Result<bool, StoreError>;
    async fn lock(&self, key: &str, ttl: u64) -> Result<Option<LockGuard>, StoreError>;

    // ── S3 性能缓存 ──
    async fn get(&self, key: &str) -> Result<Option<String>, StoreError>;
    async fn set_ex(&self, key: &str, v: &str, ttl: u64) -> Result<(), StoreError>;
    async fn del(&self, key: &str) -> Result<(), StoreError>;
    async fn ttl(&self, key: &str) -> Result<Option<i64>, StoreError>;
    async fn incr_with_ttl(&self, key: &str, ttl: u64) -> Result<i64, StoreError>;

    // ── 批量与原子 ──
    async fn get_many(&self, keys: &[&str]) -> Result<Vec<Option<String>>, StoreError>;
    async fn del_many(&self, keys: &[&str]) -> Result<(), StoreError>;
    async fn set_ex_many(&self, items: &[(&str, &str, u64)]) -> Result<(), StoreError>;
    /// 仅同存储内原子（G3 的 online/user_sessions/login_fail 4 写；跨存储用 revoke_session）
    async fn atomic_multi(&self, ops: &[AtomicOp]) -> Result<(), StoreError>;

    // ── S4 运维 ──
    async fn scan(&self, pattern: &str, max: Option<usize>) -> Result<Vec<String>, StoreError>;
    async fn ping(&self) -> Result<(), StoreError>;
    async fn info_summary(&self) -> Result<Option<StoreInfo>, StoreError>;
    fn kind(&self) -> &'static str;
}
```

要点：`consume`/`set_nx_ex` 不可合并；`scan` 保留截断/全量双语义（`utils/redis.rs` 既有约束）；`LockGuard` 复用 `scheduler/mod.rs:1031` RAII 骨架；`revoke_session`/`revoke_all_for_user` 把 Set 索引与 SCAN 兜底**封进实现**（redis 档 = Set+EXISTS 自愈+SCAN，local 档 = 内存遍历），调用点不再感知索引。

### 3.3 LocalStore = 纯 SQL 承载（v5 核心简化：机制 4 套 → 1 套）

v4 的 LocalStore 混合了 moka（S3）+ `Mutex<HashMap>`（S2 原子）+ glob 扫描 + moka 热读（S1）共 4 套机制。
**v5 改为全部走业务同一个数据库**，单一机制：

| 级别 | 载体 | 说明 |
|---|---|---|
| S1 安全态 | `sys_user.password_version` 列（新增，AppInitializer 兜底）+ 新表 `sys_token_revocation(token_hash PK, exp_at, source)`（blacklist 与 sso:at 历史阻断同表，source 区分）+ `sys_tenant` 表求值（`expire_time` 字段已确认存在，`m20260925_000003:68`；配 `eval_tenant_runtime_state` 纯函数） | **每请求直接 PK 点查**（SQLite 本地 ~10-50μs，比 Redis RTT 0.1-1ms 更快）；无 moka / 无预热 / 无缓存失效广播问题 |
| S2 一次性态 | **一张** `sys_shared_kv(kv_key PK, kv_value, expire_at NULL)` 表承载全部（captcha/online/user_sessions/sso:code/sso:rt/sso:at 会话/幂等/ws_conn/login_fail/consent/webauthn state）+ **锁单独表** `sys_shared_lock(lock_key PK, lock_token, expire_at)`（acquire/release/renew 各为**单语句 CAS**） | GETDEL = `SELECT + DELETE` 同事务（跨方言统一，MySQL 无 DELETE RETURNING）；TTL = `expire_at` 列 + 读时惰性判定 + 定时 GC（**落地时改为 `shared_store::gc` 自己的 interval loop**，未复用 scheduler 内置任务：GC 与业务调度器共用任务表会把"调度器挂了"与"回收停了"两个故障面合成一个，且 cron 的最小粒度是分钟而这里要的是可配置周期；理由见 `gc.rs:12-16`，批八十五） |
| S3 性能缓存 | **直通 no-op**（get 恒 None、set_ex 忽略） | "不缓存不算失败"（§6）；首发不实现 moka，后续按需增强（读缓存无失效一致性问题） |

**代价（诚实评估）**：每请求 +1~2 次本地 DB 点查（微秒级；MySQL/PG 档亚毫秒，local 档定位单实例小部署可接受）；`scan` → `SELECT LIKE`（前缀走 PK 索引，GC 控制表规模）。

**收益**：实现量最小、可证伪性最好（SQL 断言直接）；且 **S1/S2 同库后天然支持多实例**（DB 共享，见 §4.2 守卫降级为 WARN）。

**S1 权威层两档共用（v5.1）**：上表 S1 载体不是 local 档专属，而是**两种档位共用的权威持久层**：

| 档位 | S1 写 | S1 读 |
|---|---|---|
| local | 写 DB（权威） | 读 DB（PK 点查） |
| redis | **双写**：Redis（现状命令，当期安全）+ DB INSERT/UPDATE（权威，幂等，低频写；DB 失败仅 WARN 不阻断——Redis 已保证当期安全） | 读 Redis GET（现状性能不变；miss 回源 DB 兜底） |

配套**启动期回填**（AppInitializer 幂等，`mode=redis` 时执行）：`sys_token_revocation` 未过期行 → SETEX Redis（已存在跳过）；pwd_ver 取 `max(Redis 现值, DB 列)` 回填。作用：档位切换无感（§4.5）、redis 档额外获得"吊销态持久化"（Redis 清空/故障不再丢黑名单——R1 思路推广到全部 S1）。
代价：redis 档 S1 低频写点（logout/踢线/改密 INCR/转写）各加一次幂等 DB 写——登出/踢线/改密均为低频操作，可接受。
S2 不做权威层（TTL 短、丢失方向=失效）：各档自持，切换自然过期重置（§4.5）。

### 3.4 原子性：DB 事务真原子（取代 v4 的"顺序性契约"）

v4 因"S1 在 DB、S2 在内存"发明了顺序性契约；**v5 S1/S2 同库后，三键 Lua 直接映射为单事务**：

```sql
-- revoke_session(token_hash)：一个事务，同生共死（强于 v4 的顺序性近似）
BEGIN;
  INSERT INTO sys_token_revocation(token_hash, exp_at, source) VALUES (?, ?, 'logout');  -- blacklist
  DELETE FROM sys_shared_kv WHERE kv_key IN ('online:{hash}', 'sso:at:{hash}');
COMMIT;
```

调用点迁移时三处三键 Lua（monitor 强退 / 租户踢线逐 token / logout）一律改走 `revoke_session`；
redis 档实现内部仍为原 Lua（行为零变更）。附带收益：R2 的 DECR 补偿整段删除（pwd_ver 与用户停用同事务）。

### 3.5 级联修复清单（"产生影响的地方同时优化修复"）

| # | 影响点 | 同步修复 |
|---|---|---|
| R1 | **存量缺陷**：tenant 投影键"缺失=Active"窗口（Redis 清空/驱逐/重启后，停用租户复活至下次登录闸门重写） | local 档 DB 求值**天然消除**；redis 档"启动全量重建投影键"**解耦为独立小修**（与单文件部署初衷无关，不捆绑本方案） |
| R2 | **存量复杂度**：停用/删除用户的 `INCR pwd_ver → UPDATE DB → 失败 DECR 回滚`两阶段补偿（`sys_user_handler:737-756`） | pwd_ver 落 `sys_user` 列后 **DECR 补偿整段删除，改单条 UPDATE 同事务** |
| R3 | 三键 Lua ×3 处 | 改走 `revoke_session`（§3.4 **DB 事务真原子**，强于原顺序性近似） |
| R4 | Set 索引（user_rt/user_at）+ EXISTS 悬空自愈 | 封进 `revoke_all_for_user`；local 档 SQL 遍历天然无悬空 |
| R5 | SCAN 全量吊销（不截断，第九批 P0 教训） | local 档 SQL 全量遍历（`SELECT ... LIKE`，前缀走 PK 索引）；**禁止引入截断**（保持 `scan_keys_all` 语义） |
| R6 | 互踢 4 写 pipeline（best-effort + 条件 DEL 依赖 GET） | 保持 best-effort 与条件顺序；local 档 get→事务批量写 |
| R7 | legacy tid=0 回查 sys_user（踢线/SSO 绑定） | local 档保留同款回查 |
| R8 | OnlineSession 租户过滤（`monitor:online`/dashboard 属租户隔离数据） | local 档 SQL 查询同过滤（`tenant_id` 列条件） |
| R9 | 登录失败/限流计数重启清零 | local 档 S2 落 DB 后**天然持久**（此项随 v5 自动消失，改为 GC 与 TTL 正常语义） |
| R10 | `initialize::revoke_legacy_sso_at_tokens`（SCAN 转写） | local 档适配（SQL 遍历 + 同事务写 revocation） |
| R11 | `ws_conn:{user_id}` WS 连接计数（`main.rs:42-47` 启动重置防 429） | local 档落 `sys_shared_kv`；启动重置逻辑改为 `DELETE WHERE kv_key LIKE 'ws_conn:%'` |

---

## 4. 配置、引导与守卫

### 4.1 `[cache]` 段

```toml
[cache]
mode = "auto"             # auto（默认）| local | redis
gc_interval_secs = 600    # local 档过期行 GC 周期：清 sys_shared_kv 与 sys_shared_lock（0 = 关闭，夹取 30..=86400）；sys_token_revocation 由每日 04:30 的 scheduler 任务清，不在这一条里
```

| 输入 | 行为 | 与现状 |
|---|---|---|
| url 有效 | redis 档；连不上 → 启动失败 | ✅ 逐字节等价 |
| url 缺省/占位符 | local 档（INFO 明示档位） | 新场景 |
| 显式 local 但 url 有效 | local + WARN（提示 Redis 被忽略） | 新增 |
| 显式 redis 但 url 无效 | 启动失败（fail-closed） | ✅ 更严 |

### 4.2 守卫（v5 大幅简化：从"拒绝启动"降为分级 WARN）

v4 因"S2 在进程内存"必须拒绝多实例；**v5 S1/S2 全落 DB 后天然共享**，守卫降级：

| 场景 | 行为 |
|---|---|
| local + `replicas>1` + DB=MySQL/PG | **INFO**：DB 共享档可支撑多实例；提示"WS 定向消息仅本实例（既有单实例语义）、GC 各实例幂等执行" |
| local + `replicas>1` + DB=SQLite | **WARN**：SQLite 单写者（`pool.rs` max_conn=1），多实例高并发写会触发 busy 等待，建议 MySQL/PG 或 redis 档 |
| local + `cluster_mode=leader` | INFO：整轮互斥走 `sys_shared_lock`（DB CAS），语义成立 |
| 显式 `mode="memory"` | **不提供**（v4 遗留命名，纯内存档因安全缺陷正式否决，见 §2.1 S1） |

> v4 的"运行时 pid 单实例锁"随之**取消**（DB 共享后第二进程合法）；SQLite 双进程写由 busy_timeout 兜底并由上表 WARN 引导。

### 4.3 零配置引导

`data/` 自建（连库前，幂等）；配置回退链补第三档（`config.toml` → `config.toml.prod` → **零配置默认**：`sqlite://./data/stepby.db?mode=rwc` + `[redis]` 缺省 + 既有默认端口等）；`data/secret.key`（0600，CSPRNG 32B base64，存在则复用，env `JWT_SECRET` 优先，WARN 提示生产应注入）；启动打印访问地址 + admin/admin123（首登强制改密已内置）。
`CONFIG_ENC_KEY` **保持现状语义**（缺省明文 + WARN，不自动生成——避免存量明文数据重加密复杂度）。

### 4.4 `config_version = 1` —— **解耦为独立小修**（A3 自定规则，与单文件部署初衷无关，不捆绑本方案）。

### 4.5 档位切换与成长路径（v5.1：回答"运行后能否自选开启 Redis"）

**可以，且切换 = 改配置 + 重启，无需数据迁移、无需全员重登**（S2 短期态除外）。

**用户操作路径（成长路径）**：

```
① 单文件起步：空目录 ./stepby-axum → local 档（SQLite + DB 共享态），零配置
② 需要时开启 Redis：
   a. 起 Redis（docker-compose.yml 已内置：docker compose up -d redis）
   b. 配置 [redis].url（config.toml 或环境变量 REDIS_URL）——[cache].mode 保持 auto 即自动切换
   c. 重启 → 启动期从 DB 权威层幂等回填 Redis → 无缝切换
   d. 多实例时顺带声明 replicas / cluster_mode=leader（及 RATE_LIMIT_MODE=redis）
③ 不满意退回：去掉 REDIS_URL 重启 → local 档，S1 无缝（DB 权威一直在）
```

**切换语义矩阵**（`[cache].mode` 为启动时只读配置，符合 AGENTS.md C7；**不做运行中热切换**——
共享态跨后端在线迁移的一致性复杂度不值得，Stalwart/Meilisearch 同为重启生效）：

| 切换方向 | S1 安全态 | S2 短期态 | S3 缓存 |
|---|---|---|---|
| local → redis | **无缝**（DB 权威一直在；启动回填 Redis） | 重置：在线会话/SSO 登录态失效，用户重新登录（一次性，TTL 短自然恢复） | 无（S3 本就不缓存） |
| redis → local | **无缝**（redis 档 S1 已双写 DB） | 同上（Redis 期 S2 不回填，过期自清；DB 侧 GC 清孤儿行） | 无 |
| redis → redis（Redis 换实例/故障重建） | **无缝**（启动回填从 DB 恢复——现状 redis 档做不到的增强） | 重置（同上） | 无 |

> S2 重置的用户影响面：在线列表清空、SSO/RP 需重新认证、进行中的幂等窗口失效——均为一次性体验损失，
> 无安全后果（丢失方向=失效）。文档需在切换指引中明示"建议低峰期执行"。

---

## 5. 落地批次（v5 重排：先定接口 → 纯 SQL 实现 → 引导 → 迁移）

| 批 | 内容 |
|---|---|
| B1 | trait 定稿 + **RedisStore**（现状命令搬运 + **S1 双写 DB 权威层（幂等低频）** + 启动期回填函数）+ StoreError；合入后 redis 档行为仅多"低频 S1 写落 DB"，读路径零变更 |
| B2 | **LocalStore 纯 SQL**：`sys_shared_kv` + `sys_shared_lock` + `sys_token_revocation` 表 + `password_version` 列（迁移 + AppInitializer 兜底）+ GC 内置任务 + **R2 删 DECR 补偿** + S3 直通 |
| B3 | 配置 `[cache]` 解析 + 引导（data 目录 / 零配置默认 / `data/secret.key` / 启动打印）+ 守卫（§4.2 分级 WARN） |
| B4 | 调用点迁移（34 文件，按级别分批、每批 grep 复核）：① auth 中间件 + auth_service（pipe 5 键 / 4 写互踢）② scheduler 锁 + 幂等 + captcha + ws_conn ③ SSO 全族（code/rt/at/用户集合/revoke/introspect/consent）④ 租户（运行时求值/踢线/host 缓存）⑤ 15 service S3（直通语义）⑥ 观测（health/metrics/monitor） |
| B5 | 验证（§6 + **切换专项**）+ `/health`/`/metrics` 档位适配 |

**解耦独立小修（不捆绑）**：`config_version`（A3）；R1-redis 档启动重建租户投影键。

---

## 6. 验收（按级别 + 多租户/SSO 专项）

| 层 | 用例 |
|---|---|
| S1 | 登出/踢线/改密/停用/删除/租户停用后令牌失效，**重启后仍失效**；DB 不可用 fail-closed |
| S2 | consume 并发一次成功（事务内 SELECT+DELETE）；set_nx_ex 并发一次 true；lock 单语句 CAS 不误删；**local 档 S2 落 DB ⇒ 重启不丢（全键重启一致性）** |
| S3 | 直通不缓存时功能仍正确（仅性能，不算失败） |
| **多租户专项** | 租户停用踢线：online + sso:rt 全量（含 legacy tid=0 回查）+ PAT 落库三路径全绿；宽限只读（写 403）重启后仍生效；monitor:online 租户过滤 |
| **SSO 专项** | RT 轮换 GETDEL 防并发双用；重放旧 RT 拒绝；RFC 7009 revoke；introspect 仅本客户端；consent ticket 一次性；local 档 SSO 会话落 DB 重启保留（按 binding 有效期自然过期） |
| 守卫 | local + SQLite + replicas=2 → WARN；local + MySQL/PG + replicas=2 → INFO（可支撑） |
| 回归 | 存量 redis 档全量 e2e 不变绿（读路径零变更；S1 写仅多幂等 DB 落库） |
| **切换专项（v5.1）** | local→redis：重启后已吊销令牌仍被拦（回填生效）、改密用户仍失效、在线会话按声明重置；redis→local 对称；redis 档 Redis 清空后启动回填恢复 blacklist；双向切换 e2e 各一轮 |
| CI 新增 | **不起 redis 容器的冷启动流水线**（空目录启动 + 核心链路 e2e） |

---

## 7. 治本路线与不做项

**治本（P2）**：auth 中间件每请求查 5 键换"即时吊销"；JWT claims 已含 `pwd_ver`/`tid`（`jwt/claims.rs:33`）→ 短 TTL AT + RT 检查点可把共享态移出热路径。接口已按语义建模，预留该演进。

**不做**：sled；6-crate 拆分；内嵌 Redis 协议；静默降级；sqlite 共享态第三档（S1 落 DB 后无收益）；WS 跨实例 Pub/Sub（P2）；`tenant:sso_rt:{tid}` 索引键（与 D6 偏离登记同口径）。

---

## 8. 待拍板

1. **LocalStore 纯 SQL 化**（v5 核心，推荐：是）——S1/S2 全落业务同库、S3 直通；相对 v4 混合内存方案实现更小、原子性更强（事务真原子）、且多实例天然可支撑。
2. 档位命名 `auto | local | redis`（默认 auto；local = 本地 DB 共享档）？
3. **S1 权威层两档共用**（v5.1，推荐：是）——redis 档 S1 低频写双写 DB + 启动回填，换来"单文件起步 → 一键开 Redis → 可退回"全程无缝；代价是 redis 档读路径之外的微小行为增量（幂等 DB 写）。
4. **S1 落 DB**（推荐：是，含 R2 删 DECR 补偿）。
5. 零配置引导含 `data/secret.key`（推荐：是）；`CONFIG_ENC_KEY` 保持现状语义（缺省明文 + WARN，不自动生成）。
6. **解耦项确认**：`config_version` 与 R1-redis 档投影键重建是否作为独立小修另行执行（推荐：是，不捆绑本方案）。
7. 节奏：B1–B5 一次全量 vs 先 B1–B3 出"可运行冷启动 + 可切换"再续 B4–B5。

