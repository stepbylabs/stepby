# b683：跨实例 WebSocket 总线 Prometheus 指标闭环（R2）

- 时间：2026-12-30
- 范围：`stepby-axum`（新增 `src/common/ws_realtime_metrics.rs`，接线 `state.rs` / `service/ws_realtime_service.rs` / `handler/health.rs` / `integration_tests/sys_msg.rs`）+ 根仓文档；`stepby-vue` 零改动
- 前置：b680（跨实例 WS 总线）、b681（剩余项路线图 R2）、b682（MQ M1–M3，已提交）
- 结论：**R2 已闭环**。b680 的跨实例 WS 总线从"只有 WARN/ERROR 日志 + 重建连接"升级为 `/metrics` 上完整可读的 10 个指标族，并已用真实 Redis 两实例端到端集成验证；无新配置项、无新依赖、无新表/迁移、无新 HTTP 路由/权限键。

## 1. 方案核查：为什么选"指标族 + 实时事实 gauge + RAII 活跃订阅 + 发布订阅端数"

先比较三条候选：

| 方案 | 做法 | 取舍 |
| --- | --- | --- |
| A（只补计数） | 仅在发布失败/重连处加几条 `AtomicU64` 计数，`/metrics` 输出累计量 | 能回答"累计失败过几次"，但回答不了"现在队列是否在堆积""当前是否还有订阅在线""最近一次发布有没有订阅端收到"；运维看到 `publish_subscribers` 缺失会在多实例静默失效时无感 |
| B（推荐，已落地） | 固定枚举标签计数（发布队列/发布结局/订阅生命周期/重连/远端帧/远端逐连接投递）+ 渲染时现取事实 gauge（发布队列容量与深度）+ 活跃订阅 RAII gauge + 最近一次发布订阅端数 gauge；所有标签枚举化、无高基数 | 计数能看趋势、gauge 能看当下、`publish_subscribers` 直接暴露"多实例无人订阅"这一静默故障；不引入配置/依赖/存储，无破坏性；local 档仍输出 0 值族便于发现未启用 |
| C（把 b680 总线做成可配置/持久化 MQ 或新增健康探针） | 扩配置/provider、健康检查降级 | 超出 R2 可观测范围，且 b680 明确是 best-effort 提示通道；健康探针属 M5/另项，不宜在一个 S 体量项里夹带 |

**为什么不把指标塞进既有 `stepby_ws_queue_*`**：既有族统计的是"本机所有定向投递"（含本地广播），而跨实例链路有独立故障面（发布队列、Redis PUBLISH、Pub/Sub 订阅、远端帧解析）。若混账，"远端链路坏了"会和"本地连接慢了"共用同一个数，无法判断该查 Redis 还是查客户端。因此新建 `stepby_ws_realtime_*` 族，但远端逐连接投递复用 `ws_queue::QueueOutcome` 的三档语义（`delivered` / `dropped_full` / `closed`），保证两族可对齐不漂移。

**边界说明**：`handler::ws_handler::broadcast` 走 `state.ws_broadcast` 全局广播，b680 未将其纳入跨实例总线（仅 `WsHub::broadcast_to_user/tenant` 走总线）；本批只给已实现路径记账，不给不存在的能力造指标。

## 2. 落地内容

### 2.1 指标族（`src/common/ws_realtime_metrics.rs`，新增）

固定枚举 + `static` 原子累计量（编译期长度断言兜住 `ALL`），`render_prometheus(QueueGauges)` 输出：

| 指标 | 类型 / 标签 | 读法（动作方向） |
| --- | --- | --- |
| `stepby_ws_realtime_queue_capacity` | gauge | 本实例发布队列容量；`0` = 未启用跨实例总线（local 档正常），不是采集失败 |
| `stepby_ws_realtime_queue_depth` | gauge（渲染时从 `WsHub` 实时读取） | 当前排队帧数；持续逼近容量先查发布 worker/Redis，`dropped_full` 非零说明已有提示丢弃 |
| `stepby_ws_realtime_queue_total{outcome}` | counter：`enqueued` / `dropped_full` / `closed` | `enqueued` 正常入队；`dropped_full` 队列满丢提示；`closed` 发布 worker 已停止（查停机/启动失败） |
| `stepby_ws_realtime_publish_total{scope,outcome}` | counter：`scope`=`user` / `tenant` / `other`（防御桶），`outcome`=`published` / `failed` / `serialize_failed` / `too_large` / `panic` | `failed` 查 Redis 连通；`serialize_failed` / `too_large` 是本地拦截，查帧数据与 64KB 上限；`panic` 查 ERROR 日志 |
| `stepby_ws_realtime_publish_subscribers` | gauge | 最近一次成功 `PUBLISH` 返回的订阅端数；**多实例长期 0 ⇒ 无实例在订阅，跨实例推送静默失效**；单实例 0 正常 |
| `stepby_ws_realtime_subscribe_total{outcome}` | counter：`connected` / `connect_failed` / `connect_panic` / `disconnected` / `idle_timeout` / `frame_panic` | `connected` 正常建连；`connect_failed` / `connect_panic` 查 Redis/日志；`disconnected` 对端断开；`idle_timeout` 是 120s 空闲主动重建探测半开（正常维护）；`frame_panic` 查坏帧/日志 |
| `stepby_ws_realtime_reconnects_total{reason}` | counter：`connect_failed` / `connect_panic` / `disconnected` / `idle_timeout` | 即将进入退避重连的四类原因；持续增长查网络/broker；`idle_timeout` 偶发是维护，`connect_failed` 持续增长是故障 |
| `stepby_ws_realtime_active_subscriptions` | gauge（RAII 守卫） | 当前活跃订阅数；启用总线的实例应约等于副本数×1，掉 0 查订阅 worker；断线/空闲/停机/panic 展开均由 `Drop` 减 1 |
| `stepby_ws_realtime_remote_frames_total{outcome}` | counter：`applied` / `loopback_skipped` / `rejected` | `applied` 合法远端帧；`loopback_skipped` 同源回环正常去重；`rejected` 坏 JSON/超长/字段或目标非法，非零查消息来源 |
| `stepby_ws_realtime_remote_deliveries_total{scope,outcome}` | counter：`scope`=`user` / `tenant` / `other`，`outcome`=`delivered` / `dropped_full` / `closed` | 远端帧按每条本地目标连接的实际投递结局；与本地全部投递 `stepby_ws_queue_total` 分账 |

标签不含 `origin` / `user_id` / `target_id` / `msg_type` / payload / 错误原文；`other` 为防御桶（正常为 0）。

### 2.2 接线

- `src/state.rs`：`enqueue_fanout` 在 `Ok` / `Full` / `Closed` 三分支分别记 `queue_total`；`apply_remote_frame` 统一记 `loopback_skipped` / `rejected` / `applied` 与逐连接 `remote_deliveries_total`（`ws_queue::deliver` 的唯一返回结局被消费并记账）；新增 `WsHub::ws_realtime_queue_snapshot` 与 `AppState::ws_realtime_queue_snapshot` 实时计算容量/深度。
- `src/service/ws_realtime_service.rs`：发布 worker 在序列化失败、超限、`PUBLISH` 成功/失败/panic 五条路径记 `publish_total`（成功同时刷新 `publish_subscribers`）；订阅 worker 在建连成功/失败/panic、连接断开/空闲超时、帧处理 panic 记 `subscribe_total`，四种重连路径记 `reconnects_total`；连接成功创建 `subscription_guard()` 并把守卫持有到连接结束；`handle_realtime_payload` 把 origin 去重与目标校验统一交给 `apply_remote_frame` 记账，不重复判定。
- `src/handler/health.rs`：`/metrics` 在既有 `stepby_ws_queue_*` 之后拼接 `ws_realtime_metrics::render_prometheus(state.ws_realtime_queue_snapshot())`，单一出口。
- `src/common/mod.rs`：新增 `pub mod ws_realtime_metrics;`（位于生产视图刀口之前，接线反查可见）。
- 集成测试 `src/integration_tests/sys_msg.rs`：真实 Redis 两实例端到端用例追加 `/metrics` 断言（发布成功、订阅端数、2 条活跃订阅、远端帧 applied/loopback、远端投递 user/tenant、队列 enqueued 与 gauge 存在），并把收尾固定 `sleep(80ms)` 改为轮询 `active_subscriptions` 归零（3s 上限）。

## 3. 兼容性与边界

- 默认/local 档：`ws_hub.realtime_tx = None`，worker 不启动；`queue_capacity=0`、`queue_depth=0`，其余计数为 0 但指标族仍可发现；业务行为与 b680 逐字节等价。
- redis 档：仅新增 `/metrics` 文本段与原子计数，不改变总线帧格式、频道名、队列容量、重试退避、去重/目标校验规则；无新配置项、无新依赖、无新表/迁移、无新路由/权限键；前端零改动。
- 指标基数：所有标签来自编译期 `ALL` 枚举（`Scope` 3 × `PublishOutcome` 5 等），无用户/租户/实例维度的动态标签，Prometheus 序列数固定。
- 未验证边界：真实多主机 TLS Redis 集群的多实例指标汇聚（本批用单机临时密码 Redis 上两独立订阅客户端/实例验证）；真实浏览器 E2E（前端零改动）；全局 `ws_broadcast` 跨实例化不在 b680/R2 范围内。

## 4. 同类横向检索（四维）

1. **同一判据**：
   - `scope -> 固定桶` 只有 `Scope::from_label` 一处（`user`/`tenant`，其余 `other`）；`apply_remote_frame` 入口统一复用 `realtime_target_is_valid`，`handle_realtime_payload` 不再重复判断 origin/目标，避免两处判据漂移。
   - 远端投递结局复用 `ws_queue::QueueOutcome` 的 `ALL`/`label`/`index`，不另写一套标签映射；本地与远端两个族只在 `record_remote_delivery` 处分账。
   - 全部 `# HELP stepby_ws_realtime_*` 在 `deploy/README.md` 均有档位与动作方向（`metrics_doc_coverage.py` 68 族全通过）。
2. **同一入口**：
   - `WsHub::broadcast_to_user` 与 `WsHub::broadcast_to_tenant` 都走唯一 `enqueue_fanout`，两者入队结局均记账；没有第三条绕过 `enqueue_fanout` 的跨实例发布路径（`global broadcast` 不在总线语义内，已明确边界不造指标）。
   - 发布 worker 的五种结局与订阅 worker 的六种生命周期/四种重连/帧 panic 均逐一覆盖；没有遗漏的提前 `continue`/`break`/`return` 分支（`return` 停机由 RAII 守卫自动释放活跃订阅）。
   - 远端帧只经 `apply_remote_frame` 投本地 `ws_queue::deliver`，`loopback_skipped` / `rejected` 在函数入口分支统一计数，`applied` 后逐连接结局全部记账。
3. **同一渲染分支**：`/metrics` 仅在 `handler/health.rs` 单点追加 `ws_realtime_metrics::render_prometheus`；事实 gauge 由 `AppState` 现取 `ws_realtime_queue_snapshot`，不缓存旧值；local 档与测试应用也走同一分支输出 0 值族（集成测试真实 `/metrics` 已验证）。
4. **共享工具全部调用方**：`ws_queue::deliver` 调用方保持原样（本地广播与远端投递都已被既有 `stepby_ws_queue_*` 统计，本批只额外消费其返回值记远端分账，不改 `ws_queue` 契约）；`WsHub::apply_remote_frame` 唯一调用方是 `handle_realtime_payload`；`WsHub::realtime_tx` 仅 `with_realtime_bus`/`for_test_with_fanout` 构造，快照方法覆盖两者；无其它服务直接构造 `RealtimeFanoutFrame` 绕过队列（唯一构造点在 `enqueue_fanout`）。

## 5. 验证与收尾

- **定向测试（最终字节）**：`cargo test --lib --offline ws_realtime -- --nocapture` **10 passed / 0 failed（3.65s，`_logs/b683_all_ws_tests.log`）**：指标模块 5 条（枚举标签唯一/发布计数分桶/远端投递复用队列三档/活跃订阅守卫/10 族全标签渲染与队列 gauge）、`ws_realtime_service` 4 条（污帧拒绝、user 跨实例回环去重与发布/远端投递计数前进、tenant 同租户广播与 tid=0 平台公告、发布队列满/关闭与实时深度）、真实 Redis 两实例集成 1 条（跨实例推送 + `/metrics` 12 项断言 + 停机后轮询活跃订阅归零）。
- **定向守卫（最终测试二进制分 filter）**：6 组 **84 passed / 0 failed（`_logs/b683_guard_tests.log`）**：`handler::health` 14、`common::ws_queue` 10、`handler::ws_handler` 17、`api_contract_guard` 24、`fail_closed_guard` 11、`integration_tests::ws` 8。合计本会话定向 **94 passed / 0 failed**。
- **格式与 Clippy**：`cargo fmt --all -- --check` EXIT=0（`_logs/b683_fmt2.log`）；`cargo clippy --offline --lib --tests --bins -- -D warnings` 首跑 9 处 `clippy::int_plus_one`（`>= x + 1` 测试断言），改为 `> x` 后复跑 **EXIT=0 / 0 warning（2m18s，`_logs/b683_clippy3.log`）**。
- **文档与收尾**：`python scripts/md_table_guard.py` EXIT=0（684 文件，`_logs/b683_md_table.log`）、`doc_heading_guard.py` EXIT=0（`_logs/b683_doc_heading.log`）、`doc_delta_guard.py` EXIT=0（未提交差异 5 份 md / +119 -6，`_logs/b683_doc_delta.log`）、`metrics_doc_coverage.py` EXIT=0（代码侧 68 族 / 说明书 73 token 全覆盖，`_logs/b683_metrics_doc.log`）；文档门禁 `python scripts/run-gates.py --only doc --log _logs/b683_gates_doc.log` **PASS 7 / FAIL 0 / UNRUN 0（83s，EXIT=0）**；提交前/后 `python scripts/dangling_audit.py` 均 **EXIT=0**（合计 20 枚既有基线无新增，`_logs/b683_dangling_pre.log`、`_logs/b683_dangling_post.log`）；临时 Redis 容器 `stepby-test-redis-b683` 已 `docker rm -f` 并确认 `LEFTOVER=[]`，生产四容器（`stepby-backend`/`stepby-frontend`/`stepby-postgres-prod`/`stepby-redis-prod`）保持运行未触碰（`_logs/b683_container_cleanup.log`）；`stepby-axum` 提交 `02181cf`（7 files / +936 / -19，含新指标模块、测试与 testing-guide 附录），根仓主提交 `d49c9c4`（6 files / +119 / -7，含 gitlink 与报告/台账/路线图/CHANGELOG/deploy README），最终文档回填为紧随的 docs 提交；`stepby-vue` 本轮零改动（`01693161` clean），三仓无遗留 modify/untracked。未验证边界：真实多主机 TLS Redis 集群联调（本批以单机真实 Redis 两实例验证总线与指标闭环）、真实浏览器 E2E（本批无前端改动）。
