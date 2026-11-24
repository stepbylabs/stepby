# 质量优化台账 b297（2026-11-24，第68轮变化面轮）

## 1 起点与基线

- 起点：根仓 `bc8f61d` / stepby-axum `360bcce` / stepby-vue `42ba63e`（b296 终态），三仓 tracked 干净、gitlink 逐字符一致、悬挂 23 枚无新增、无 stash、无残留进程。无未完成任务。
- 本轮性质：第 68 个质量轮（变化面轮，按用户本轮指示只测变化面，全量断面仍 b284）。主审亲自全码深审（agent 网络不稳，本轮不启动）。
- 基线门禁：`_b297_baseline.log` 21 把 **PASS 21 / FAIL 0 / UNRUN 0**（vitest 159.4s / vuetsc / eslint / dialect / pgscan / pcdisc / cfgstruct / linkaudit / tenant / rusthyg / iflet / docgate / docnum / dangaudit + 合成夹具）；起点 clippy `-D warnings` 全绿。
- 立项：1 项（后端 P2，预先存在的并发写竞态，两把锁键漂移导致跨入口无互斥）。

## 2 复核方法（候选回码坐实）

主审逐一深审前几轮未触及的安全边界：
- SSRF 模块（`common/ssrf.rs`）：IPv4/IPv6 阻断段完整（含 CGNAT 100.64/10、198.18/15、元数据 169.254、各类文档段）、`url::Url::parse` 规范化进制字面量、动态 DNS 层遍历全部 A/AAAA 且 fail-closed、重定向逐跳校验且比主机防漂移、网关 URL 与调试器两条判据刻意不同宽窄（注释有据）——成熟。
- 事件发件箱（`event_outbox_service.rs`）：fire-and-forget + RAII 指标 + 熔断 + fail-safe 配置——成熟。
- 前端敏感存储：token 走 Secure+SameSite Cookie、lock.ts 走 `webStorage` 包装、token 只在登录/登出变——成熟。
- **坐实**：`IpLocationService::update_now` 写固定路径 `{mmdb_path}.tmp` / `{mmdb_path}.bak`（备份→rename→恢复的复杂状态机），有两条独立调用路径：
  - handler 手动触发（`ip_location_handler.rs:299`）抢 `ip_location:update:lock`（TTL 600s）；
  - scheduler 定时触发（`scheduler/mod.rs:925`）抢 `lock:scheduler:mmdb_auto_update`（TTL 30min）。
  两把锁键不同⇒互不感知，手动与定时撞车时同时进入 `update_now`，踩踏同一临时文件（字节交错损坏 mmdb、rename/恢复互相踩踏）。
  更严重：scheduler 的锁是 `ClusterLock`，在默认 `single`/`all` 集群模式下 `requires_round_lock=false`⇒ acquire 返回未持锁占位者（`held=false`）⇒ **定时任务根本不抢锁**——此时与手动更新必然可并发。
  反证非有意分工：两条路径的注释都声称"防并发"（handler "防止连续点击重复执行"、scheduler "防止多实例并发下载"），是同一业务键（mmdb 文件）的两把锁漂移；台账 b82 只修了 handler 入参闸门，从未讨论跨入口互斥。

## 3 逐项落地与方案择优

### B1（后端 P2）IP 库更新的手动/定时两条路径用不同锁键，并发写损坏 mmdb

| 方案 | 做法 | 裁决 |
|---|---|---|
| A 把 scheduler 锁键改成 handler 键 | 一行改动 | 不采纳：single/all 模式下 ClusterLock 不抢锁，默认部署形态仍可并发 |
| B 把锁下沉到 `update_now` 内部 | service 内统一加锁 | 不采纳：handler 要区分"抢不到→400 update_in_progress"、scheduler 要"抢不到→跳过"，且 handler 的 b82 入参闸门必须在抢锁前——下沉打乱既有语义 |
| **C 统一锁键常量 + scheduler 额外无条件抢同一把 update 锁** | 两调用方共用单一常量；scheduler 在 cluster 锁内再抢 update 锁（与 cluster_mode 解耦） | **采纳**：cluster 锁防"多实例重复调度"、update 锁防"任何来源并发写同一文件"，两个不变量缺一不可，各自保留 |

**修法**：
1. `common/constants.rs` 新增单一事实源 `IP_LOCATION_UPDATE_LOCK_KEY = "ip_location:update:lock"` + `IP_LOCATION_UPDATE_LOCK_TTL_SECS = 600`。
2. handler 用常量替换裸字面量与裸 600。
3. scheduler 在执行 `update_now` 前**无条件**抢这把 update 锁（不受 cluster_mode 开关影响），抢不到跳过本轮（可等下轮 cron）；`HeldLock` RAII 持有，完成后显式 CAS 释放；提前 return 时 cluster 锁由 `ClusterLock::drop` 兜底释放（已确认含运行时收尾保护）。

**四维度横查**：
- ①同一判据（跨入口共享资源互斥）：全仓 `lock_acquire` 调用逐点判定——msg retry（scheduler `MSG_RETRY_LOCK_KEY` + handler `retry_pending` 无锁）靠 service 内 **CAS 快照版本号**幂等认领（b129 已修，两调用方并发不重复投递）、chunk_cleanup（scheduler 过期扫描 vs handler 取消特定 session，均 `remove_dir_all` 幂等删除）、backup restore（仅 handler 单入口）、oper_chain/service 各单一键——无同族漏网。mmdb 的 `.tmp`/`.bak` 写+rename+恢复状态机不具备这些幂等兜底，是唯一需要跨入口硬互斥的点。
- ②同一入口：`update_now` 全部调用方（handler + scheduler）已共用同一锁键常量。
- ③同一渲染分支：无 UI 分支。
- ④共享工具调用方：`HeldLock` / `SharedStore::lock_acquire` 实现未改，其它调用方不受影响。

**变异实证**：形状锁 `mmdb_update_lock_key_is_single_source_across_handler_and_scheduler` 的 4 条断言在修复前全部不成立——HEAD handler 裸字面量（常量计数 0、字面量 1）、scheduler 无 update 锁（常量 0、release 0）；修复后 handler=1 / scheduler=4，测试由红转绿。非虚锁。

## 4 挂账与证伪

- 长期挂账维持：Pagination 双请求、password 策略、AK 签名不含 query、配置 clamp、并发写唯一约束、租户配置兜底、`PROTECTED_ROUTES` 全量派生（需另案）、幂等 cancel-after-commit 窗口——本轮无新受害者，不动。
- 深审其它方向（SSRF/事件发件箱/前端敏感存储）均回码证伪，无立项。

## 5 验证（只测变化面，全量断面 b284）

| 项 | 命令 | 结果 |
|---|---|---|
| 变化面门禁基线 | `run-gates.py --only`（21 把，`_b297_baseline.log`） | PASS 21 / FAIL 0 / UNRUN 0 |
| 新形状锁 | `cargo test --lib ...mmdb_update_lock_key_is_single_source...` | 1/1 PASS |
| scheduler 单测 | `cargo test --lib scheduler::tests` | 39/39 PASS |
| handler 单测 | `cargo test --lib ip_location_handler::tests` | 4/4 PASS |
| clippy | `cargo clippy --workspace --all-targets -- -D warnings` | EXIT=0 |
| 变化面门禁 | `run-gates.py --only`（17 把，`_b297_verify1.log`） | PASS 17 / FAIL 0 / UNRUN 0 |
| 悬挂审计 | `python scripts/dangling_audit.py` | 23 枚已登记、无新增 |

## 6 提交

- 提交序：stepby-axum 先行（`common/constants.rs` + `handler/ip_location_handler.rs` + `scheduler/mod.rs`），根仓随后（本台账 + CHANGELOG + gitlink）。vue 无改动。
- 悬挂：终点审计无新增；三仓 tracked 干净、无残留进程。
