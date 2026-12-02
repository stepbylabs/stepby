# 质量批次 b451（2026-12-03）：主域名并发闸 + 写闸横向审计

> 变化面轮。本轮唯一真缺陷在**多租户域名链路**，其余候选面全部证伪并留反证。
> 细节纪律沿用 AGENTS.md；本文件只记「能改变行为」的结论与取证。

---

## 1. 立案：每租户「至多一个主域名」无任何保护

### 1.1 缺陷本体

`SysTenantDomainService::add`（`src/service/sys_tenant_domain_service.rs`）的业务序列是：

```
读同租户主域名 (find_primary_by_tenant)
  → 判 is_primary 该给谁（existing_primary.is_none() ⇒ '0'，否则 '1'）
    → 插入
```

三个环节之间**既无事务、也无锁**。

而数据库侧**没有任何约束**能表达「每租户至多一个主域名」：

| 索引 | 定义 | 管得住主域名唯一吗 |
|---|---|---|
| `uk_sys_tenant_domain_domain` | UNIQUE (domain) | ❌ 只管域名全局唯一 |
| `idx_sys_tenant_domain_tid` | INDEX (tenant_id) | ❌ 普通索引 |

### 1.2 真机取证（修复前）

8 线程 `threading.Barrier` 同时放行，全部申请 `isPrimary='0'`：

```
8 并发 add：成功 6 / 拒绝 2
主域名数量 = 6  （业务约束：至多 1）
FAIL: 违反『单主域名』约束
```

库内取证（`sys_tenant_domain`，tenant_id=2712）：

```
(518, 'b451-race-6.example.com', '0', '0', '0')
(519, 'b451-race-0.example.com', '0', '0', '0')
(520, 'b451-race-1.example.com', '0', '0', '0')
(521, 'b451-race-3.example.com', '0', '0', '0')
(522, 'b451-race-2.example.com', '0', '0', '0')
(523, 'b451-race-5.example.com', '0', '0', '0')
```

### 1.3 为什么这是「有后果」而不是「多一行数据」

1. **主域名是租户默认入口**（host→tid 解析第一跳）。多个主域名 ⇒ 解析结果取决于
   扫描顺序，同一租户被随机导向不同站点。
2. **「设为主域名」会连带毁掉入口**：该接口把同租户 `is_primary='0'` 的行**批量降级**
   为 `'1'`，再升级目标行。N 个主域名存在时，点一次「切换主域名」⇒ 全部降级，
   若目标行同时失败，租户**没有任何默认入口**。
3. 用户无法自查：界面「主域名」标记只会显示多行都带标记，看上去像功能而非故障。

### 1.4 为什么不加唯一索引（备选方案与取舍）

| 方案 | 结论 | 理由 |
|---|---|---|
| 部分唯一索引 `WHERE is_primary='0' AND del_flag='0'` | ❌ 否决 | **MySQL 不支持 filtered index**，三方言无法统一表达。本仓默认部署档是 SQLite，而跨方言契约必须一致（AGENTS A.2 同族取舍） |
| `(tenant_id, is_primary)` 复合唯一 | ❌ 否决 | `is_primary` 是 `'1'`（附加域名）为主的三态，复合唯一会把「一个租户只能有一个附加域名」焊死，业务上完全错误 |
| `write_guard` 按租户分片闸 | ✅ 采纳 | 跨方言（SQLite 表 / Redis SETNX 两档都提供原子抢占），且能用「预占键」在串行测试里构造断面 —— 与 b129/b348 同一套取舍 |

### 1.5 修法

`src/common/write_guard.rs` 新增：

- `tenant_domain_key(tenant_id)` → `lock:tenant:domain:{tid}`（按租户分片）
- `TENANT_DOMAIN_LOCK_TTL_SECS = 30`

`SysTenantDomainService::add` 改为：

```rust
let key = write_guard::tenant_domain_key(dto.tenant_id);
write_guard::with_write_guard(&self.store, &key, TTL, || ServiceError::new(429, ...),
    self.add_locked(dto, operator, operator_tid)).await
```

原实现函数体整体下沉为 `add_locked`（私有，注释标注「只能经 add 调用」）。

**锁必须抢在任何校验读之前** —— 否则「读到 None 就判我没主域名」的那份快照仍在锁外
取得（`write_guard` 契约第 1 条：锁覆盖整个读-判断-写窗口）。

### 1.6 修复后取证

```
8 并发 add：成功 1 / 拒绝 7
OK   8 个并发主域名申请只能有 1 个成功  实际成功 1 个 → [4]
OK   被拒请求必须是 429/400（不得 500）  异常: {}
OK   库内该租户主域名行数 ≤ 1  实际 1 条 → ['b451guard-4.example.com']
OK   已有主域名时再申请 ⇒ 400（业务语义不变）
OK   清场后行数回到基线  before=0 after=0
=== FAILED: 0 ===
```

---

## 2. 判据（新增 3 例）

| 用例 | 位置 | 钉住什么 |
|---|---|---|
| `test_tenant_domain_add_rejected_while_guard_held` | `integration_tests/write_guards.rs` | 闸被占 ⇒ **429 + 零副作用**；释放后对照组必须**成功且 +1 行** |
| `test_tenant_domain_key_is_sharded_by_tenant` | 同上 | 键按租户分片（`7 ≠ 8`，`7 == 7`），且带可辨识前缀 |
| （端到端） | `stepby-axum/scripts/verify_b451_tenant_domain_guard.py` | 真实 HTTP + 8 线程：只允许 1 个赢家 |

### 2.1 变异验证（三处，全部当场红）

| 变异 | 手段 | 结果 |
|---|---|---|
| A：去掉闸 | `add` 直接调 `add_locked` | **8/8 全成功，库内 8 个主域名** ⇒ 端到端判据红（2 项 FAILED） |
| B：键不分片 | `tenant_domain_key` 返回常量键 | `test_tenant_domain_key_is_sharded_by_tenant` 红（`left == right`） |
| C：集成判据自身 | 同 A | `test_tenant_domain_add_rejected_while_guard_held` 红（期望 429 实得 200） |

**教训复述**：端到端探针必须**同时**钉「赢家数量」与「库内终态」——只钉前者时，
若闸把它变成 400（业务判重）也能"恰好 1 个成功"，判据就测不到闸本身。

---

## 3. 夹具缺陷（本轮自伤一处，如实记录）

首版集成测试写：

```rust
let tid: i64 = query_scalar(&ctx,
    "SELECT tenant_id AS v FROM sys_tenant WHERE del_flag='0' ORDER BY tenant_id LIMIT 1").await;
```

跑出 `夹具行必须存在` panic —— `query_scalar` 内部 `expect("夹具行必须存在")` 要求
**至少一行**，而测试库的 `sys_tenant` 不一定有种子行。

改为**自建租户**（`INSERT INTO sys_tenant ... VALUES (9451, ...)`，与
`clear_fields.rs` / `sort_order_num_b374.rs` 同款），不依赖任何种子。固定 id 同时让
锁键可预测。`TestContext::new()` 走 `build_isolated_state_with`，每测试独立库，固定 id 安全。

---

## 4. 横向检索：四维逐点判定（同类问题是否还有别处）

| 维度 | 检索方式 | 结论 |
|---|---|---|
| **同判据**（"至多一个 X"的语义单例） | `grep "至多\s*1\|只允许一个\|唯一的主"` 全仓 + 28 个唯一索引全量清单 | 仅 `sys_op_recording_run` 的 `uk_op_recording_run_active` 是**部分唯一索引**（`WHERE status='running'`），语义精确、无需闸。其余单例语义均由普通唯一索引或闸覆盖 |
| **同入口**（14 个导出端点） | 对比 `export` handler 与 `list` handler 的 DTO | 全部复用同一个 `XxxQueryDto`，无独立筛选副本；`post`/`user` 更直接收主 DTO。operlog 的 `OperLogExportDto` 有 `page_size.clamp(...)` **死计算**（未传给 service），但结果仍是 `EXPORT_MAX_ROWS` 全量导出，**用户可见行为无差** ⇒ 记为低优先清理项，不在本轮改（改它要动 14 个端点的契约，收益不足） |
| **同渲染分支**（导出列 vs 界面列） | 三组 pair 比对 `el-table-column prop` 与 `ExcelColumn key` | `post`/`job` 完全一致；`role` 的 `fieldKey` 差异经回码确认是**弹窗内字段权限子表格**，不是角色列表列 ⇒ 导出本就不该含 |
| **共享工具全部调用方**（`write_guard`） | `grep with_write_guard` + 各 service 的 `matches()` 计数锁 | 新增第 24 个调用点（`sys_tenant_domain_service`），其它 23 个调用的键/TTL/文案均未受影响 |

### 4.1 其它已扫并证伪的面（留反证，避免下轮重复投入）

| 候选面 | 证伪依据 |
|---|---|
| 16 个 service「有 create 无 write_guard」 | 逐个回码：9 个是纯插入（靠唯一索引），7 个已用事务；精确筛出「读判后写且无事务/无冲突处理」8 处，再逐点排除（config 已有 `uk_sys_config_tenant_key` 复合唯一索引覆盖、gen_table 有 `find_by_name` + 事务、backup 是导出读路径等） |
| `set_primary` 是否也有同类竞态 | 真实并发实测（Barrier 双线程同时设主）：**终态 1 个主域名，PASS** —— 它在事务内先降级后升级，两个事务串行化后自然收敛 |
| 软删行占唯一键值（13 张表） | 项目已有系统性解法：删除时把唯一键改写为 `{原名}_deleted_{主键}`（`sys_post` 实测 `b451probe_deleted_1105`），`recycle_service` 有反解与复活逻辑。**不是缺陷** |
| 提交后仍有校验（2 处） | 回码：`op_recording.rs:1133` 与 `sys_tenant_domain_service.rs:754` 都是「提交后开始下一个独立函数的自身校验」，非「提交后才判成败」 |
| 13 处 `let _ = <写操作>` | 逐点：WS `send_with_deadline`（连接已断时的静默关闭是正确语义）、`on_conflict_do_nothing`（`?` 仍上抛，只丢返回值）、`txn.commit()`（TEMP VIEW 会话级对象，DDL 不写用户表，有明确注释）。**无吞关键错误** |
| 8 个视图「手写取数无竞态守卫」 | 逐个回码：全是无筛选参数的配置页/详情页（`ip-location`/`aiConfig`/`tenant/domain`/`uploadConfig`/4 个 profile 子页），不存在「筛选快速切换」竞态 |
| 27 处删除无重入闸 | 抽样回码：`confirmAction` / `guardDelete` / `guardBatchLogout` 统一封装，重入由确认框阻断，批量路径用 `Promise.allSettled` 正确统计部分失败 |
| 87 个 settings 字段「未引用」 | 抽查 5 个（`auto_purge_mode` / `docs_enabled` / `dept_cte_max_depth` / `error_capacity` / `auto_purge_retention_days`）全部有 2–15 处真实引用 —— 我的正则覆盖不了嵌套访问，属**扫描器假阳性** |
| 2 处 N+1 | 回码：都是 `chunks(IN_CHUNK)` 分片批量读（避免 SQLite 32766 参数上限），是**优化**不是 N+1 |
| 越权 / 未授权（10 项真实探测） | 无 token 5 项全 401；不存在 id ⇒ 404；非法 `domainType`/协议/超长 remark ⇒ 400。**全部正确拒绝** |

---

## 5. 文件改动

| 文件 | 改动 |
|---|---|
| `src/common/write_guard.rs` | +`tenant_domain_key` / +`TENANT_DOMAIN_LOCK_TTL_SECS`（含立案注释与三种备选方案的否决理由） |
| `src/service/sys_tenant_domain_service.rs` | `add` 加闸，原函数体下沉为 `add_locked` |
| `src/integration_tests/write_guards.rs` | +2 例（闸占用 429 零副作用 + 键分片） |
| `stepby-axum/scripts/verify_b451_tenant_domain_guard.py` | 新增（真实 HTTP 8 线程并发复验，6 项判据） |

---

## 6. 终态

- 后端变化面测试：`integration_tests::write_guards` **10 例全绿**（原 8 + 新增 2）。
- `cargo fmt --all -- --check`：PASS。
- `cargo clippy -j 4 --workspace --all-targets -- -D warnings`：零警告。
- 真机端到端：`verify_b451_tenant_domain_guard.py` **6 项全绿 / FAILED: 0**。
- 变异 3 处全红（去闸 → 8/8 成功且库内 8 主域名；键不分片 → 分片判据红；集成判据自身亦红）。

## 7. 挂账

无。
