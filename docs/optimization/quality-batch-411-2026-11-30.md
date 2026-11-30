# 质量批次 b411（2026-11-30）

> 档位：**变化面轮**（b411）——上一轮 b410 已是全量轮，本轮只跑受影响判据 + 真实进程复核。
> 触发方式：b410 收尾时后台服务进程的退出日志暴露异常，顺线立案。
> 基线：`stepby-axum d838270`（b410 提交 e14c2ae）/ `stepby-vue` bdd1c79 / 根仓 f4854bd 之后。

## 一、立案：服务每 30 秒自杀一次（P0）

b410 收尾留下的后台服务日志尾部是：

```
04:56:53  服务启动于 http://0.0.0.0:8080 (build_ts=…, git=d838270dirty)
04:56:58  用户 admin … 重复登录，将清理旧会话
04:57:23  WARN stepby_axum: src\main.rs:146: HTTP 服务 drain 超时（>30s，存在未收敛的连接），强制退出
04:57:23  调度器已关闭 / 服务已优雅关闭
```

启动到退出 **30.01 秒**，全日志 91 行、零业务流量（只有一次登录）。这条链路此前的解读是
"停机时连接没收敛"，但时间差正好等于常量 `SERVE_DRAIN_TIMEOUT_SECS = 30`，指向另一种可能：
**预算从 serve 启动开始算，与信号无关**。

### 取证（可复现，不依赖信号）

| 步骤 | 命令/观察 | 结果 |
|---|---|---|
| ① 起二进制后**不发任何信号** | `./target/debug/stepby-axum.exe` + 每 3s `GET /health` | t+3…t+23s 全 200；**t+27s 进程消失**（轮询间隔内即第 30.0s） |
| ② 日志证据 | `/tmp/b411_boot.log` | 第 100 行 `drain 超时（>30s…）强制退出`，随后 `服务已优雅关闭`，退出码 **0** |
| ③ 时间差 | `05:48:16.30` 起 serve → `05:48:46.31` 告警 | **30.01s**，与任何外部信号无关（无人发送） |

**结论**：不是"停机时收敛失败"，而是**进程活着满 30 秒就被判 drain 超时并强制退出**。

### 根因

`main.rs` 的 b324 实现：

```rust
let serve_fut = axum::serve(...).with_graceful_shutdown(shutdown_signal());
const SERVE_DRAIN_TIMEOUT_SECS: u64 = 30;
match tokio::time::timeout(Duration::from_secs(SERVE_DRAIN_TIMEOUT_SECS), serve_fut).await { … }
```

`tokio::time::timeout` 的预算是从**创建那一刻**开始计的，与"信号之后才开始等连接收敛"的意图相反。
`serve_fut` 在服务正常运行时**永远 pending**，所以 30 秒后 timeout 必然返回 `Err`，走进
"强制退出"分支。注释写的是"兜底只在异常路径生效"，代码里却让它**每次都在第 30 秒生效**。

### 为什么 85 轮没被发现（三个采集面同时缺位）

1. **真机冒烟脚本全部短于 30 秒**：本轮之前每个探针脚本都是"起服务 → 打几十个端点 → 杀"，实测
   每个 backend 日志都只覆盖 ~30 秒（`_scratch_b410_backend.log` 91 行 / `_scratch_b410_smoke_backend.log`
   87 行）。跑得比预算短，就永远看不见超时。
2. **形状锁钉的是错误形态**：`main_serves_with_signal_broadcast_and_drain_timeout` 断言的正是
   `tokio::time::timeout(Duration::from_secs(SERVE_DRAIN_TIMEOUT_SECS), serve_fut)` 这一字面——
   等于给缺陷发了合格证（"判据钉错形状 ⇒ 错误实现恒绿"，AGENTS 已有多起同族教训）。
3. **日志表现完全正常**：走的是 `warn` 而非 `error`，退出码 0，最后一行是"服务已优雅关闭"。
   运维看到的是"正常停机"，看不到"每次启动 30 秒后必然停机"。

## 二、落地

### 1. 两阶段收敛器（唯一实现）

`src/common/shutdown.rs` 新增：

```rust
pub enum DrainOutcome { Converged, ForcedAfterTimeout }

pub async fn serve_with_drain_timeout<S, E>(
    serve: S,
    shutdown_rx: watch::Receiver<bool>,
    drain_timeout: Duration,
) -> Result<DrainOutcome, E>
where S: Future<Output = Result<(), E>>
```

- **阶段一（正常服务期）**：`select!` 等 `serve` 自结束 **或** 停机信号置位——这一段**没有任何超时**。
- **阶段二（drain）**：信号到达后才 `timeout(drain_timeout, …)`，预算耗尽返回 `ForcedAfterTimeout`。

`main.rs` 改为委派调用，并把误导性注释改成"预算只能从信号到达起算"，同时写明旧写法的症状。
`DrainOutcome` 让调用方**必须**区分"优雅收敛"与"强杀兜底"——上一版两者共用一句 warn，
强杀被播成优雅停机。

### 2. 依赖：dev 侧启用 `tokio/test-util`

`Cargo.toml` `[dev-dependencies]` 增 `tokio = { version = "1", features = ["test-util"] }`。
理由：这条缺陷的判据必须能表达"信号前推进 600 秒"——真实等待 30 秒的用例没人会在门禁里跑。
`test-util` 只在测试构建里并集生效，不进生产二进制。

## 三、判据（5 条新增，全部可证伪）

| 判据 | 断言 | 变异后 |
|---|---|---|
| `drain_budget_starts_at_signal_not_at_serve_start` | 暂停时钟：信号前推进 **600s** 必须仍 pending；信号后 **29s** 不超时；**31s** 判 `ForcedAfterTimeout` | 把预算套回整段 serve ⇒ 第①步 `try_recv` 立即拿到结局，**红**（panic 文案直接点名原缺陷） |
| `real_socket_stays_alive_past_the_drain_budget` | 预算压到 **300ms**，真实 TCP 每 300ms 探测一次共 3 次（累计 900ms > 预算），全部 `HTTP/1.1 200`；置位信号后判 `Converged` | 同上变异 ⇒ 第 2 次探测 `ConnectionReset`（code 10054），**红** |
| `drain_converging_within_budget_is_reported_as_converged` | 预算内收敛必须 `Converged`（不得误报强杀） | — |
| `serve_error_before_signal_propagates` | serve 自身错误（accept 失败）必须上抛，不得被吞成结局 | — |
| `main_serves_with_signal_broadcast_and_drain_timeout`（改写） | 正向：接 `shutdown_signal` + 委派 `serve_with_drain_timeout(` + 自订阅 `subscribe()`；**反向：禁止** `tokio::time::timeout(Duration::from_secs(SERVE_DRAIN_TIMEOUT_SECS), serve_fut)` 再出现 | 把 main 换回旧接线 ⇒ 正向断言 **红**；单独插入被禁字面 ⇒ 反向断言 **红**（两条各自验证过，不是死判据） |

`common::shutdown` 全族 **9 passed / 0 failed**。

## 四、真机复核（修复前后对照）

| 项 | 修复前 | 修复后 |
|---|---|---|
| 启动后不发信号 | **30.0s 被强杀**，日志 `drain 超时（>30s）` | 轮询 **74s** 全程 `GET /health = 200`，进程存活，`drain 超时` 计数 **0** |
| 退出码/日志 | 0 + "服务已优雅关闭"（伪装成正常停机） | 同上路径保留，但只有真信号才会进入 |

> 真机未注入 Ctrl+C：Git Bash 的 `kill -INT` 对原生 Windows 进程不支持（实测 `kill -INT unsupported`），
> `GenerateConsoleCtrlEvent` 会连带影响当前控制台。信号投递代码（`tokio::signal::ctrl_c`）本轮**未改动**，
> 其后的全部行为由 `watch` 置位驱动，已被上表两条判据直接覆盖（判据就是"置位之后"的完整路径）。

## 五、同类横向检索（AGENTS 铁律 3，四维）

检索键：`tokio::time::timeout` / `axum::serve(` / `SERVE_DRAIN_TIMEOUT_SECS` / `subscribe()` / `signal_shutdown`。

| 维度 | 命中 | 判定 |
|---|---|---|
| ① 同一判据（"超时预算从创建起算"） | `src/**` 共 32 处 `tokio::time::timeout`（`ai/service.rs:287`、`db/redis.rs:80/105`、`ws_handler.rs:69`、`middleware/request_timeout.rs:160`、`oper_log.rs:502`、`permission.rs:297`、`health_probes.rs:221/275`、`held_lock.rs:186`、`idempotency_slot.rs:213`、`background.rs:61`、`write_guard.rs` 测试 …） | 逐处核对语义：全部是**单次操作预算**（一次查询/一次投递/一次握手/一条请求），从创建起算正是期望语义 ⇒ **非缺陷**。唯一"长驻 future"是 main 的 serve，已修 |
| ② 同一入口（serve 收敛） | `main.rs:136`（生产唯一入口）、`integration_tests/ws.rs:58`（测试自己 `axum::serve(...).await`，无 timeout）、`storage/s3.rs:978`（S3 兼容测试桩） | 生产唯一入口已改；两处测试桩无超时包装，不存在同缺陷 |
| ③ 同一渲染分支 | 无 UI 面 | 不适用 |
| ④ 共享工具的全部调用方 | `common::shutdown`：`init()`（main）、`subscribe()`（ws_handler 每连接 + main 新增）、`shutdown_signal()`（main）、`signal_shutdown()`（shutdown_signal 内） | `init()` 在 main 是否被调用需确认——见下条说明；`subscribe()` 新增 main 调用方不会改变既有语义（watch 多订阅者）；WS 臂判据 `ws_loop_subscribes_and_closes_on_shutdown_signal` 复跑绿 |

**说明（第 ④ 维附带发现，已闭环）**：`init()` 的文档说"main 启动时调用一次"，但 `main.rs` 实际没有调用——
现网由 `subscribe()` 的自建兜底通道承接（b348 已把该退化路径修成"共享通道 + sender 常驻"，语义等价）。
本轮 main 新增的 `subscribe()` 与 WS 连接拿到的**是同一个权威通道**，不引入第二条信号源，故不改动 `init()` 接线
（改动它属于接线风格统一，不影响任何可观测行为，且会动到 b348 的竞态判据）。

## 六、验证与收尾

| 项 | 命令 | 结果 |
|---|---|---|
| 格式 | `cargo fmt --check` | 0 |
| 受影响判据 | `common::shutdown` 全族 | **9 passed / 0 failed** |
| 全量 libtest（改共享模块 + 依赖特性） | `cargo test -j 4 --workspace --lib`（门禁 `libtest`） | **2905 passed / 0 failed / 1 ignored**（335s） |
| 受影响门禁子集 | `clippy/fmt/eol/doc/md/docnum/link/iflet/hyg/prodsynth` | 首轮 `clippy` 红（`io::Error::new(ErrorKind::Other, …)` → `Error::other(…)`），修正后 **PASS 15 / FAIL 0 / UNRUN 0** |
| 真机存活 | 74s 轮询 `GET /health` | 全 200，0 次 drain 告警（修复前同一测法 30.0s 自杀） |

- **挂账：无**。
- 未做：真实 SIGTERM 注入（本机不可行，见 §四 说明；信号之后的路径已被判据完整覆盖）。
