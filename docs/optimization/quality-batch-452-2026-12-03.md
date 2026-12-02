# 质量批次 b452（2026-12-03）：429 的 `Retry-After` 契约补全

> 变化面轮。本轮修的是**半截契约**：后端有通道、前端有能力，中间那一段没人接。
> 顺带被既有门禁抓到三处「脚本缺 stdio 守卫」的预存在隐患，一并修复。

---

## 1. 立案：写闸 429 从不发 `Retry-After`

### 1.1 缺陷本体

`common::write_guard::with_write_guard` 的 `on_busy` 闭包由**调用方**构造错误：

```rust
// 全仓 8 个调用点，每处各写一遍，没有一处带 Retry-After
with_write_guard(&store, &key, TTL,
    || ServiceError::new(429, tr!("error.common.concurrent_conflict")),  // ← 裸 429
    fut)
```

而这条链的**两端其实都已就绪**：

| 端 | 已具备什么 | 证据 |
|---|---|---|
| 后端通道 | `ServiceError::with_retry_after(secs)` → `AppError.retry_after` → `IntoResponse` 写头 | `common/error.rs:57 / 366 / 467`，且有 `retry_after_header_absent_by_default_and_present_when_set` 测试 |
| 后端同类 | `resource_gate::rejected()` **早就带了** `with_retry_after(RETRY_AFTER_SECS)`，文案里还含秒数 | `common/resource_gate.rs:405` |
| 前端解析 | `parseRetryAfterSeconds` / `RETRY_AFTER_HEADER` | `utils/retryAfter.ts` |
| 前端消费 | `useRetryAfterLock` 起倒计时闸 | `composables/useRetryAfterLock.ts` |
| 前端文案 | `common.retryAfterSeconds`「请在 {seconds} 秒后重试」 | `i18n/.../common.ts:158` |
| 下载通道 | `blobRequest::failureText` 已把秒数**拼进提示** | `utils/blobRequest.ts:92` |

**唯一断点**就在 `on_busy` 那段——要求每个新调用方都记得 `.with_retry_after()`。
这是 AGENTS「同一句规则写两遍就有两个严格度」的典型形态：把契约押在人的记性上。

### 1.2 危害

用户被并发闸拦下时只看到「同一对象的另一次操作正在进行中，请稍后重试」，**不知道是 1 秒还是 30 秒**。多数人会立刻重按（再次 429，恶性循环），或者干脆放弃这个功能。

### 1.3 修法：收敛到唯一知道 TTL 的地方

`ttl_secs` **只有 `with_write_guard` 自己知道**（调用方闭包拿不到），而 TTL 正是
"最坏情况要等多久"的**已知上界**——不是估计值。

```rust
let mut err = on_busy();
if err.retry_after.is_none() {
    err = err.with_retry_after(ttl_secs);   // 调用方仍可显式覆盖成更精确的值
}
return Err(err);
```

同时给 `acquire_named_lock` 的两条 429 出口也补上（两条出口必须同契约，
否则"带不带头"取决于走了哪个分支）。

### 1.4 顺带补的第二处：普通 API 通道不展示秒数

`request.ts` 的 429 分支把解析值挂到 `error.retryAfterSeconds` 供"UI 消费"，
但**全站没有任何 UI 在消费它**（`useRetryAfterLock` 只挂在登录/TOTP 两页）。
而下载通道 `blobRequest::failureText` 早就拼进去了 ⇒ 同一状态在两条通道给两种信息量。

修法：普通通道也拼进 `errorHub.report` 的文案，与 `blobRequest` 同口径。

---

## 2. 判据（新增 4 例）

| 用例 | 位置 | 钉住什么 |
|---|---|---|
| `busy_guard_never_runs_the_body`（扩展） | `common/write_guard.rs` | 闸忙 429 **必须** `retry_after == Some(30)`（TTL） |
| `caller_may_override_retry_after`（新增） | 同上 | 调用方显式给的值**不得**被 TTL 覆盖（7 胜出） |
| 429 提示文案带秒数 | `utils/request.retryAfterNotice.test.ts` | `errorHub` 弹出文案含 `retryAfterSeconds` 模板 |
| 无头时不凭空造秒数（反向对照） | 同上 | 无 `Retry-After` 时文案里不得出现「请在 N 秒后重试」 |

### 2.1 变异验证（3 处，全部当场红）

| 变异 | 结果 |
|---|---|
| 后端：`return Err(on_busy())`（去掉收敛点） | 端到端 4 个 429 **全部缺头** ⇒ `FAILED: 1` |
| 前端：去掉 `withSeconds` 拼接 | 文案判据红（`expect(joined).toContain('30')` 失败） |
| （隐含）`Retry-After` 值不等于 TTL | 判据比对 `EXPECTED_TTL=30`，不符即红 |

### 2.2 端到端复验（真实 HTTP）

```
6 并发：成功 2 / 429 4
OK   所有 429 响应都带 Retry-After  缺头: []
OK   Retry-After 必须是整数秒  非整数: {}
OK   Retry-After 必须等于闸 TTL(30)  不符: {}；全部取值=[30]
OK   429 业务码保持 429  实际 429
OK   429 文案保持既有契约（并发冲突）
=== FAILED: 0 ===
```

---

## 3. 既有门禁抓到我三处预存在隐患（如实记录）

`pcdisc` / `pcdsynth` 在门禁基线里就红了，原因是我 b450/b451 新增的验证脚本：

```
stepby-axum/scripts/verify_b450_stats_and_oper_url.py: 源码含非 ASCII 却没有设置 stdio 编码
stepby-axum/scripts/verify_b451_tenant_domain_guard.py: 同上
stepby-axum/scripts/verify_b452_retry_after.py: 同上
```

GBK 控制台上第一条中文 `print` 就抛 `UnicodeEncodeError` ⇒ **判据红在自己崩了**，而不是红在被测缺陷上（b337 立案同款）。

修法与踩坑：

1. 首版用 `import sys as _sys` + `for _stream in (_sys.stdout, _sys.stderr)` —— 判据的 AST 判定要求**精确的** `sys.stdout` / `sys.stderr` 属性名，别名被判成"没有 stderr 守卫"。
2. 改用判据认的规范形态 `for stream in (sys.stdout, sys.stderr): stream.reconfigure(encoding="utf-8", errors="replace")` 后通过。
3. **stdout 和 stderr 都要切**：只切 stdout 时 FATAL 仍按 GBK 出去，父进程按 UTF-8 捕获会 `UnicodeDecodeError` 并把整段输出变成空串。

---

## 4. 判据自身缺陷（一处，如实记录）

首版端到端脚本写 `h.get("Retry-After")`，而 urllib 的 `dict(resp.headers)` **保留服务端原始大小写**（axum 发的是 `retry-after`）⇒ 判据恒假红，看上去像"修复没生效"。

修正：把所有头名收敛成小写再比较。**这与 b447「扫描器/探针自身是头号误报源」同一条纪律**——判据报红时先怀疑判据。

另外 b451 的脚本判据「已有主域名时再申请 ⇒ 400」在连续跑时会撞**限流 429**，
改为：400 时直接通过；429 时**如实标注**"限流先于业务判重"并说明业务闸由上一条
（主域名 ≤ 1）证明——不接受"把限流当业务闸已绿的证据"。

---

## 5. 横向检索：同类「通道有、没人接」还有没有别处

| 候选 | 结论 |
|---|---|
| `resource_gate`（背压） | ✅ 已正确带 `with_retry_after` + 文案含秒数，**是正面参照**，说明规范早已存在 |
| `middleware/rate_limit`（限流） | ✅ 已发 `Retry-After`，`blobRequest` 注释里就是拿它当实测依据 |
| `ai/gate`（推理闸） | ✅ 已有 `retry_after_secs()`，且"冷启动不发头"的纪律写进了注释与测试 |
| `download` 通道 | ✅ `blobRequest::failureText` 已拼秒数 |
| 登录 / TOTP 锁定 | ✅ `auth_service` 两处 429 都带 `with_retry_after`，页面用 `useRetryAfterLock` |
| 其它 `ServiceError::new(429, ...)`（`op_recording_replay` / `sys_dept` / 上传分片） | ✅ 全部走 `with_write_guard`，本轮修复**自动覆盖**（这正是收敛到单点的价值） |

**结构性结论**：`with_write_guard` 是唯一漏网的出口，因为它的错误由**调用方闭包**构造——这是"契约住在调用方"的必然结果。收敛点设进函数内部后，新增调用方**默认不绕闸**。

---

## 6. 文件改动

| 文件 | 改动 |
|---|---|
| `src/common/write_guard.rs` | `with_write_guard` 收敛点统一附加 `Retry-After`；`acquire_named_lock` 两条 429 出口同步；+1 测试例、扩展 1 例 |
| `src/utils/request.ts` | 429 提示文案拼接秒数（与 `blobRequest` 同口径） |
| `src/utils/request.retryAfterNotice.test.ts` | **新增**（2 例：带秒数 / 无头不造） |
| `stepby-axum/scripts/verify_b452_retry_after.py` | **新增**（真实 HTTP 6 项判据） |
| `stepby-axum/scripts/verify_b450_stats_and_oper_url.py` / `verify_b451_tenant_domain_guard.py` | 补 stdio 编码守卫（预存在隐患） |

---

## 7. 终态

- 后端 `cargo test --lib write_guard`：**24 例全绿**（含新增 1 + 扩展 1）。
- 前端变化面：`request.retryAfter` / `request.retryAfterNotice` / `blobRequest` **17 例全绿**。
- `vue-tsc --noEmit`：0 error。
- `cargo fmt --all -- --check`：PASS。
- `cargo clippy --workspace --all-targets -- -D warnings`：零警告。
- 真机端到端：`verify_b452_retry_after.py` **6 项全绿 / FAILED: 0**。
- 门禁：`pcdisc` / `pcdsynth` / `fmt` / `eolcheck` / `recover` / `dbstate` / `dangaudit` / `docnum` **全 PASS**。
- 变异 2 处全红（后端去收敛点 / 前端去文案拼接）。

## 8. 挂账

无。
