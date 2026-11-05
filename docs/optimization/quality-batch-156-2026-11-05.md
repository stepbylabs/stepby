# 批次一百五十六（b156）· 增量轮 · 2026-11-05

> 主题：**「读失败不得折成空值 / 默认值 / 0 / 未配置 / 没残留」**——把 AGENTS 69(a) 那一族在
> **文件系统侧、共享态写侧、WS 背压侧、看板聚合侧、令牌归属侧**的五个残余断面一次照亮，
> 并把"后端已经交对了、界面又说回去"的最后一层收掉。
> 轮次档位：**增量轮**（按 `AGENTS §测试门禁全景` 的轮次节奏，全量轮排在 b160）。

## 0 本轮的立项问法

上一批（b155）照亮的是"读失败折成空集合"在 **DB 查询侧**的三族，并留下三条按实登记：
**N-155-E**（WS 定向队列是 `unbounded`，"这一帧没人接"与"这一帧进了队列"逐字节同形）、
**N-155-G**（"文档少了一级标题"这一维至今无载体）、**N-155-H**（一次性取证件没有可复跑标识集合）。
本批的问法因此有两条：

1. 同一句纪律还有哪些**层**没被照亮？——答案是"不在 SQL 上的读点"：`std::fs::read_dir`、
   `DriverApi` 的写回执、`mpsc` 的投递结局、`serde_json::from_str` 的归属判定、
   `/metrics` 取数后的**本地 tick 计数**。这一族的共同形状是"结局被丢在地上，
   而默认值替它把话说圆"。
2. 判据面自己有没有"只覆盖了 SQL 那一层"的结构性盲区？——有，且本批由**产品改动倒逼**出来两条：
   `common/fold_scan` 的两把既有尺都按"同句有 `.await` / 同句有 `.lock()`"收窄，
   对同步 fs 扫描**结构性抓不到**（§6.3）；`main.mjs` F42 的页面轴 needle 被上一批搬家后**静默失效**（§10）。

## 1 后端项1：WS 定向队列的有界化与三结局观测（收台账 b155 N-155-E）

### 1.1 立案

`broadcast_to_user` / `broadcast_to_tenant` 两个发送点此前对 `mpsc::UnboundedSender` 调 `send`，
`.is_err()` 只打一条 `debug!`。两条事实互相顶住：容量侧"永不失败"（除了对端已 drop），
结局侧"失败只写在默认日志级别以下"。`MAX_WS_CONN_PER_USER` 限的是**连接数**，
不是每条连接的排队字节 ⇒ 一个卡在 TCP 反压上的客户端把自己的队列无限拉长，
运维收到的症状只有"通知不来了"，且没有任何累计量能证明溢出发生过。

### 1.2 落法

- `src/common/ws_queue.rs`：`USER_QUEUE_CAPACITY = 256`（**唯一**一处容量字面量）、
  `Scope { User, Tenant }`、`QueueOutcome { Delivered, DroppedFull, Closed }`、
  `classify()`（把 `TrySendError` 折成结局）与 `deliver()`（入队 + 计数 + 首告 WARN 一次做完）。
  两个发送点**只经这一条通道**，"两处各写一遍就有两个严格度"（㉘）。
- 背压取**丢弃 + 计数 + 首告**，不取阻塞/排队：AGENTS A.2 的口径是"取拒绝还是排队取决于能否重来"，
  而本仓 WS 帧一律是**提示**——撤权权威在共享态（下一次请求撞 401）、进度权威在 `sys_task`、
  公告权威在 `listTop` / `list`（b116 / b154）。错过一帧的代价是一次额外取数，
  为这一帧把发送方卡住的代价是请求路径被慢客户端拖死；何况两个发送点都在**同步**函数里，
  本就没有 await 通道可阻塞。理由逐条写在模块文档里。
- 首告 WARN 按「作用域 × 结局」分槽去重（一次公告风暴涉及成百上千条连接，逐条 WARN
  会把真实信号刷成流水——b69 那条纪律的第三次落地）。
- 观测（AGENTS B.4）：`/metrics` 同屏四条——承诺 `stepby_ws_queue_capacity`、
  事实 `stepby_ws_queue_live_connections` + `stepby_ws_queue_min_remaining_frames`
  （**最紧**那条队列还剩几格：平均数会把一条堵死的连接摊平）、结局 `stepby_ws_queue_total{scope,outcome}`。
  快照由 `AppState::ws_queue_snapshot()` 在**渲染时现取**——缓存一份"上一次的排队深度"
  会把观测面变回一个静默的闸。

### 1.3 判据与变异

- `common::ws_queue::tests` **+10**（三档分类各一支、容量字面量唯一、`ALL × ALL` 派生渲染、
  渲染文本里的族名逐条对账、首告分槽只打一次等）。
- `handler::ws_handler::tests` **+3**：`directed_ws_queue_contracts_are_all_closed`（接线反查）、
  `directed_ws_queue_lock_is_falsifiable`（合成双向）、`every_ws_scope_is_wired_in_production_code`
  （**枚举扩员必须有生产消费点**——只加 `Scope` 不接线，`/metrics` 就产出一条恒 0 的档，看着像"有观测"，㉜(a)）。
- `ws_queue_gaps(ws_view, state_view, health_view)` 把三份**生产码视图**交进同一条判据：
  通道在用 / 连接注册处用的是有界端点 / 渲染确实接了 `handler/health.rs`——三条腿各自独立转红。
- 盘上变异 MA–MF（台账 §11 的日志 `D:/tmp/b156_ws_mut_all.log`）逐支只红自己该红的：
  摘掉 `health.rs` 的渲染 ⇒ 只红"渲染腿"；把 `deliver` 的计数跳过 ⇒ 只红"结局计数"；
  `Scope` 新增一档不接线 ⇒ 只红"逐变体反查"。

## 2 后端项2：看板/用户统计 14 个聚合读点的结局通道

### 2.1 立案

`dashboard_service.rs` 的读点此前一律 `.. .await.unwrap_or(0)` /
`.ok().and_then(..).unwrap_or((0,0))` / `.all(db).await.unwrap_or_default()`。
一次数据库抖动在首页产出的症状是「用户总数 0 / 最近操作日志空表 / 创建趋势全是 0」——
与"这个租户真的没有数据"逐像素同形，而**界面、日志、`/metrics` 三层同时全绿**（㊷① 在后端产出侧的断面）。
最贵的一处是 `count_online_sessions`：Redis `scan` / `get_many` 失败时 `return 0`，
首页于是写着「当前 0 人在线」——这句话对租户管理员的含义是"我们的人都不在线"，
而事实是共享态读不出来（AGENTS 铁律「多租户」的读侧断面）。

### 2.2 落法

- `src/common/dashboard_outcome.rs`：`Item` **14 档**（逐读点名，含在线数的两次读
  `online_scan` / `online_mget` 分档——两次的动作方向不同，合并就把"哪一路坏了"洗掉）、
  `Outcome { Read, Failed }`、`resolve_read()` → `Option<T>`、按站点分槽的首告 WARN、
  `stepby_dashboard_read_total{item,outcome}` 由 `Item::ALL × Outcome::ALL` **派生**渲染。
- **为什么是逐点 `Option` 而不是整块抛**：一次 `dashboard_stats` 里六条查询互不依赖，
  让任何一条失败把看板判成 500 = 用最坏的那一路绑架其余五路已经读到的事实
  （用户看到整页空白，而其中五个数本来是好的）。
- 序列化契约：`null` ⇔ 从未读到，`0` ⇔ 真的读了是 0（`handler/common_handler` 原样下发）。
- 留痕只报**哪个读点 + 为什么**，不带租户/用户标识（C.9）；错误串先折叠绝对路径
  （`local` 档是 SQLite，`DbErr` 串里带库文件全路径）。

### 2.3 判据与变异

`common::dashboard_outcome::tests` **+11**、`service::dashboard_service::tests` **+7**：
`dashboard_reads_never_fold_errors_into_defaults`（生产码形状锁）、
`read_point_labels_cover_the_enumeration_exactly`（标签集合 ⇔ 枚举，两侧都不许多不许少）、
`every_read_goes_through_the_channel`（逐读点必须经 `resolve_read`）、
`online_count_keeps_the_two_shared_store_reads_apart`（两次读各一档，不得合并）、
`week_new_user_count_has_one_implementation_and_three_owners`、
`trend_window_is_declared_once_and_used_by_both_products`、`count_clamping_is_centralised`。
变异（`D:/tmp/b156_43_mut_all2.log` 与 `D:/tmp/b156_mut_run.log` 族）逐支只红自己那条。

## 3 后端项3：令牌绑定归属判定的五档结局（吊销链的批处置）

### 3.1 立案

SSO 的 access / refresh token 都是**不透明令牌**，唯一载体是 store 里那条绑定 JSON。
凡是"按客户端/租户筛令牌"的地方都要先解开它比对。改造前四处站点写的是同一个形状
（`Ok(v) => v.and_then(|j| from_str::<Binding>(&j).ok()).map(|b| b.client_id == cid).unwrap_or(false)`
及其 `let Ok(…) else { continue }` 变体）：`false` 同时表示**四件不同的事**——
键不存在、确实属于别的客户端、**绑定解不开**、**存储读失败**。
后两支是"判不了"，却与"判过且不是它的"共用一个值 ⇒ 漏吊销既不进计数也不进日志：
用户自助撤销授权、删除客户端、停用租户级联三条路径**都照常返回成功**，界面写着"已撤销"，
而归属不明的那条令牌根本没被处置，且没人知道有几条（69(a) 在吊销面上的断面）。

### 3.2 落法与两条刻意的取舍

- `src/common/token_binding.rs`：`Site` 4 档（两条 SSO 吊销臂 + 两条踢线臂）、
  `Verdict { Absent, NotTarget, Target, Unreadable, ReadFailed }`、`BindingRead<T>`、
  `RevokeTally`（含"批读整体失败"这条独立通道 `record_batch_read_failure`）、
  `unresolved_detail()`（把"有几条判不了"写成可行动的一句话，**永不报键名/哈希**）、
  `stepby_token_binding_total{site,verdict}` 由 `Site::ALL × Verdict::LABELS` 派生。
- **判不了不删**：删一条归属不明的绑定 = 对**另一个客户端**的令牌做不可逆动作，
  而本次操作的对象是"这个客户端的授权"——替换掉用户要操作的东西是 AGENTS 78(a) 明令禁止的方向。
  留着它至多让一条本来就不可用的键多活一个 TTL。
- **判不了不报错**：解不开的绑定在三条消费路径上（`introspect` / `userinfo` / `token_refresh`）
  结构上已经不可用，这一前提由本模块单测 + SSO 集成用例钉住，**不写在注释里**（㉘）。
- 结果：`target` 照常删；`unreadable` / `read_failed` **计数 + 首告 + 写进响应说明**，
  吊销的 HTTP 结局仍是 200（RFC 7009 的恒成功只覆盖"令牌合不合法"，b126 那条纪律），
  但"有几条没被处置"必须可见。

### 3.3 判据与变异

`common::token_binding::tests` **+20**（五档各有构造点、逐档断言排在计数之前以保证归因粒度、
`unresolved_detail` 不含键名、批读失败与逐条解不开分家、渲染族名对账）；
`integration_tests::sso` **+2**：`test_client_revoke_keeps_unreadable_binding_and_counts_it`、
`test_tenant_kick_keeps_unreadable_bindings_and_counts_both_axes`（两条轴 = rt + online）。
变异 MB/MC/…（`D:/tmp/b156_48_mut_all.log`）各自只红自己那条，还原 `diff -q` 逐字节一致。

## 4 后端项4：`local` 档过期键惰性清理的单一实现与写侧计数通道

### 4.1 立案

`shared_store/local_store.rs` 的 `get()` 与 `ttl()` 各手写同一条"发现过期 ⇒ DELETE"：
一处失败记 `debug`、一处 `let _ =` 完全无痕。于是**"清理根本没在发生"与"清理得干干净净"
在观测面上逐字节同形**——`sys_shared_kv` 只会一直长，症状是磁盘占用而不是正确性，
谁都不会去查这张表（AGENTS ㉘：同一句纪律写两遍就有两个严格度）。

### 4.2 落法

- `purge_expired_key()` 成**唯一实现**，`get` / `ttl` 共用；结局交给
  `common::store_outcome::note_delete(Site::LocalKeyPurge, ..)`（失败留痕 + 计数，首告分槽）。
- `classify_delete()`：**`Ok(0)` 算 `Done`**——这一族问的是"这次删除 attempt 有没有出错"，
  不是"有没有删到东西"；把幂等成功折进 `Failed` 会让每次正常清理都变告警，结局是被放宽（⑯(c)）。
- `Site::ALL.len() == 8` 由 `const _: () = assert!(…)` **编译期**钳住；条数**不在运行时再抄一遍**
  （72(a)：记下来的数漂的时候不报错）。
- `write_count()` 读数存在的理由：判据必须能证明"通道真的被走了一次"（⑥ 零捕获 ≠ 干净），
  而 `/metrics` 渲染文本里的数字在同一进程里会被别的用例推动。
- 顺手按 verify-then-delete 删掉 `Site::from_label`（**只由它自己的测试供养、生产码零消费点**），
  连带删除用例 `label_roundtrip_is_closed`——这就是 §12.1 那枚"消失 1"（改名之外唯一的真删除，
  ⑮ 的反面：写了没人接 = 没写）。同一族还有 `BindingRead::ReadFailed` 的死支核查（§6.1 第④条）。

### 4.3 判据与变异

`shared_store::local_store::tests` **+2**：`expired_purge_has_exactly_one_implementation`
（`get`/`ttl` 体内都只出现这一条通道）、`expired_purge_is_observed_through_the_shared_channel`；
`common::store_outcome::tests` **+2**（`classify_delete_treats_idempotent_zero_as_success`、
`note_delete_advances_the_site_counters`）。变异 G/H/I（`D:/tmp/b156_49_mut_all.log`）
各 3–4 条红且都点名本支该红的腿，还原逐字节一致。

## 5 后端项5：分片暂存区清理的目录读结局 + scheduler 并轨

### 5.1 立案（三处折叠叠在同一段）

`scheduler/mod.rs` 的孤儿分片兜底任务改造前：
① `let Ok(tenant_dirs) = read_dir(&chunks_root) else { return 0 }` ⇒ 权限被拒 / 盘满 / 句柄耗尽
读成"暂存区干净"；② 逐租户 `let Ok(session_dirs) = … else { continue }` ⇒ 该租户下的残留
**一个都没检查**，却与"该租户没有残留"同一结局；③ mtime 的 `.ok().and_then(…).is_some_and(…)`
把"时刻读不出来"折成"还新鲜、不删"，`if stale && remove_dir_all(..).is_ok()` 让删除失败一次痕迹都不留。
表现是运维看到的"孤儿文件已兜底清理"根本没发生。

另一半是**路径字面量有两份**：scheduler 另写了一遍 `root.join("__chunks")`。两份字面量就是两份
布局事实源——它们今天恰好一致，而"恰好一致"不是保证：改名那天写入侧照常写、清理侧扫空目录，
孤儿文件无限堆积且**没有任何判据会红**。

### 5.2 落法

- 全部收进 `src/common/upload_chunk.rs`：`CHUNKS_DIR_NAME` 唯一字面量 + `chunks_root()` 唯一路径构造，
  `DirRead { Present, Absent, Unreadable }`（"目录不存在"与"读不出来"是两件事——`NotFound` 之外
  的 errno 一律 `Unreadable`）、`list_dir()` → `DirListing`、`stale_verdict()`（时刻取不到 ⇒
  **不删且不静默**，单独计数）、`RemoveOutcome { Removed, Gone, Failed }`、`StaleSweep`（逐档计数）。
- 结局三档进 WARN/计数："本轮没删东西"的两种相反成因必须可区分（真的没有残留 / 根本没检查成功）。
- scheduler 只保留调用点与"清理任务应当报告什么"的文案，不再自己扫目录。

### 5.3 判据与变异（本批变异通道自曝最多的一支，见 §11.3）

`common::upload_chunk::tests` **+11**，含 `not_found_arm_feeds_the_presence_probe_into_the_decision`、
`not_found_outcome_separates_absent_from_present_but_unreadable`、
`absent_root_is_quiet_but_unreadable_root_is_not`、`every_sweep_counter_has_an_increment_point`、
`unreadable_tenant_is_counted_without_stopping_the_round`、`remove_outcome_separates_removed_gone_and_failed`。
最终四支（MA1/MA2/MA3 + MB–MH）各自只红自己那条腿：`D:/tmp/b156_50_ma_mut_all3.log`、
`D:/tmp/b156_50_mut_all.log`（`DRIVER_RC=0`，还原逐字节一致）。

## 6 后端项6：复核处置八条 + 三条同批落地的形状锁 + 一处同名不同值并轨

### 6.1 复核（对未提交差异的独立复核 agent 提的 8 条，逐条核证后按根处置）

| # | 发现 | 核证结论 | 处置 |
|---|---|---|---|
| ① | 健康页取数失败的那一轮仍在重新校准基准 | 成立 | `metricsOk` 闸：只有**成功**采样才覆盖基准；失败保留旧值（㊷①）。盘上变异只红 `healthPage` 那一支 |
| ② | 缺 success→failure 的过渡判据 | 成立 | 补第三支用例（成功一次、失败一次、屏上仍是那次成功的数） |
| ③ | 注释声称"0 与还没取到分家"，界面上没分家 | 成立，且是**注释与事实相反**的数据版 | 把区分做成真事实：通道暴露 `calibrated`，占位只由"有没有取到过采样"决定，**不由 `uptimeSeconds <= 0` 决定** |
| ④ | `BindingRead::ReadFailed` 从不被构造 | 成立（死支） | 删支并在 §12.1 的名字集合里留痕；不做"留着以后可能用" |
| ⑤ | `from_label` / `write_count` / `UNKNOWN_METRIC` 有没有消费面 | 逐条核：`from_label` 零消费点（见 §4.2），其余两处有 | verify-then-delete 只用于证得住的那一条 |
| ⑥ | `purge_expired_key` 返回 `WriteAck` 被两处丢弃且无 `#[must_use]` | 成立 | **改成不返回结局**：调用点对 `Failed` 能做的动作是"无"，而"无"正是通道自己已做完的事；挂一个没有消费点的返回值 = 把"调用点会处置它"写成假承诺（⑮ 反面） |
| ⑦ | WS scope 形状锁的 needle 被 `TaskScope` / `DomainScope` 同前缀洗绿 | 成立 | needle 收窄到带接收者的完整路径；配一条"同前缀他物必须不命中"的反证 |
| ⑧ | `sys_tenant_service` 把 `token_hash` 原样写进日志字段 | 成立，且与本批 `token_binding` 模块文档那句"永不报键名"直接矛盾 | 换成"计数 + 客户端/租户"这种**不是标识符**的归因；同批立一条通用锁（§6.2） |

### 6.2 新形状锁：会话标识不得作为日志字段（`common/redact.rs`）

哈希不可逆，却是一枚**稳定的**会话标识——同一会话在任何一条日志里都是同一串，
一次存储抖动就把整批会话标识写进日志面，拿到日志的人能把它跨批次串起来。
判据 `session_identifiers_are_never_logged_as_fields`（+ `identity_names()` / 
`identity_log_hits_is_falsifiable_on_both_sides()` + `local_store_retry_exhaustion_messages_stay_identifier_free`）：

- 两型匹配：`标识符 = %expr`（tracing 字段）与 `, %标识符` / `( %标识符`（`%` 简写）；
- **匹配读掩码后的生产码视图，给人看的那一行取原文**（⑯(a)）——实测原文命中的一整批全是两类
  合法形状：参数化 SQL 里的 `token_hash = ?`（字符串内容）与描述被禁形状的注释
  （`sys_tenant_service.rs:2485` 正是本批留下的取证句）。读原文的锁会**红在自己的文档上**（74(d)）；
- needle 的名字类分段拼出，判据源码里不出现连续被禁词（㉔ 在本仓的第四次复发）；
- 全 `src` 生产码今天恰好 2 处、两处都已改 ⇒ 能立**通用锁**判 0 违规，而不是逐点记得。

### 6.3 新尺：同步 fs 扫描的静默吞掉（`common/fold_scan.rs::silent_folds`）

既有两把尺分别按"同句有 `.await`"与"同句有 `.lock()`"收窄，**同步目录扫描的四种折叠形状
都不在它们的匹配面上**：`is_ok()` 当布尔分流、`ok().and_then().is_some_and()` 链式折叠、
`flat_map(|e| e.ok())` 的双层折叠、`let _ = remove_dir(t)` 显式丢结局。
所以独立成第三把尺（⑯(c)：把"已有覆盖"记在一张结构性抓不到的表上，比不覆盖更坏）。
它**没有可收窄的代理证据**，收窄责任落在调用方：采集面必须只取被约束的那一段
（b150(g)：写全文计数型判据之前先问"这个数为什么会变"）。逐支各有"必须被抓 / 不得误报"双向用例。

### 6.4 一处同名不同值的并轨 + 一处文档事实订正

- `service/sys_report_service.rs` 的 `snapshot_user` 自建了一份 `sys_user` 过滤（私有 `count_of`），
  并给"本周新增"额外加了 `status='0'`，而产出的键名与工作台/用户统计页的 `newUsersThisWeek`
  **完全相同** ⇒ 同一个名字两个数（㉘）；模块文档还写着"复用 dashboard 聚合"而并不复用（注释与事实相反）。
  并轨到 `dashboard_service` 的那一组聚合原语，判据
  `snapshot_user_reads_the_shared_user_aggregates` + `snapshot_user_shared_aggregate_lock_is_falsifiable`。
- `handler/monitor_server_handler.rs` 的 `dbKind` 文档写着"连接不可用时为 unknown"——**事实不是**：
  值由 `get_database_backend()` 派生，恒为 `sqlite | mysql | postgres` 三者之一，未知变体在
  `db_pool_gauges` 的兜底臂里带 `{backend:?}` 直接 panic。文档按事实改，并说明
  "`Disconnected / Mock / Proxy` 在本应用结构上到不了 ⇒ 不为它建通道"（⑯(c)），
  该前提由"三个真实变体各自取 `Pool::size()` / `num_idle()`"逐臂断言承担（6 族的归因粒度纪律）。

## 7 前端项7：运行时长读数改由「采样 + 墙钟差」，并收进 `useVisiblePolling`

### 7.1 立案（同一份读数有两个相反方向的错，都由环境决定）

`views/monitor/health/index.vue` 此前是 `setInterval(() => uptimeSeconds.value += 1, 1000)`
——把"服务端启动到现在过了多久"交给**本地数了几次 tick**：

1. **偏小**：隐藏标签页的定时器被浏览器节流（Chrome 至少拉到 1 次/分钟），而该页的 `/metrics`
   校准同样在隐藏时暂停 ⇒ 回到页面时屏上的秒数比真实运行时长少了一整个隐藏时长，且没有任何一处说出来；
2. **偏大**：keep-alive 接通后切到别的页（标签页仍可见）组件**不卸载**，定时器全速自增，
   回来时那个数"更新"了，但它数的是"我这边过了多少拍"，不是"服务端过了多久"（b154 那条轴的孪生）。

### 7.2 落法

`src/composables/useUptimeClock.ts`：取样的那一刻记下 `(秒数, 墙钟时刻)`，之后每次只加**墙钟差**
⇒ "漏了几拍"与读数无关，两个方向一起消掉。周期推进走 `useVisiblePolling`
（隐藏即停 / 可见补采 / 失活即停 / 在途闸四条纪律已在那一条实现里，两处各写一份必然漂）。
每次**成功**采样都必须覆盖基准（旧写法刻意"不重置"是因为本地按 tick 计数、重置就会把时长
永远压在刷新间隔以内；换成墙钟差后那个理由不成立）。
`visiblePolling.guard.test.ts` 的承诺面同步搬家：`views/monitor/health/index.vue` 从
`SELF_TIMERS` 豁免表**删除**（豁免表今天为空），`composables/useUptimeClock.ts` 进 `WIRED`——
判据问的是"这件事会不会在页面看不见/已失活时继续跑"，**而不是它有没有出网**。

## 8 前端项8：后端交对了，界面不得再说回去（`apiField` 与三张卡）

`src/utils/apiField.ts`（`requireField` / `readOptional`）只提供一条通道：**字段缺席即抛错**，
让组件的失败态（`useWidgetLoad` 的 `loadError`、`useEchartsWidget` 的 `error`）成为唯一的"取不到"出口。
`0`、空串、空数组都是**读到了的事实**，一律照常返回——把空集合也抛出去就是拿"永远报错"
冒充"诚实归因"，而真正的空数据反而再也没人看得见。

三处消费点逐条对齐（都是 b90/b107/b118/b133 那条纪律在"后端已经交对了"之后的新断面）：

- `widgets/StatCardsWidget.vue`：原先 `EMPTY_STATS` + `|| 0` 把 `null` 折回 0；现在逐字段 `?? null`，
  取不到由 `StatCards.vue` 渲染 `-` 并配一条"有几项没取到"的告警；整个载荷缺席 ⇒ 契约坏了，
  交回失败通道（"某项没取到"与"一项都没取到"是两种界面）。
- `widgets/RecentOperLogWidget.vue`：`recentOperLogs: null` 是**取数失败**，不是"今天没有操作日志"。
- `widgets/UserTrendWidget.vue`：`createTrend: null` 是"这一项后端没读到"，不是"这 30 天没人注册"——
  后者在趋势卡上的读法是"业务没有增长"，比缺一张图更坏的方向。
- i18n 两语言各加一条 `dashboard.*` 键（`i18n-keys` 的 zh/en 叶子集合对等锁覆盖）。
- 判据：`useUptimeClock.test.ts` + `apiField.test.ts` 两枚新文件单跑 **19 例**
  （条数由 runner 给），`widgetsLoadFailure.test.ts` / `echartsWidgetFailure.test.ts` /
  `healthPage.test.ts` 在既有用例体内加断言（不新增名字 ⇒ 条数只能由 runner 给，㉘）。

## 9 判据面：文档差异守卫 `scripts/doc_delta_guard.py`（收 N-155-G / N-155-H）

### 9.1 立案事实

b155 收口期两次 `Edit` 以**标题行**作 `old_string` 结尾、`new_string` 没把标题带回去 ⇒ 吞掉
`### 6.6 悬挂提交审计` 与一段口径正文，而**文档族在那份缺标题的字节上全绿**——
"少一行"这一维从来没人判（`mdtable` 只比同表列数、`heading` 判 `§编号` 唯一、
`docnum` 判现行行数字、`dupdoc` 判整行级粘贴块；逐把实测见台账 b155 §5.6 与本批 §9.2）。

### 9.2 先量后写：四条"判语料"的候选形态**全部被实测证伪**

| 候选形态 | 实测结局 | 为什么不能用 |
|---|---|---|
| 标题 gap 不连续 / 编号必须连续 | 87 份文档里 **82 份**红 | 台账与配方本来就有跳号（历史批次删节留下的洞是事实，不是缺陷） |
| `§N.k` 的父号必须出现在本文 `##` 面里 | **几乎每份**台账都违反 | 跨文档引用（"见台账 b154 §5.7"）是常态 |
| 裸 `§N.k` 按本文标题面回查 | 现行文档 **14 处** + 历史台账 **74 处**误报 | 同一文件里有历次批次的断面，旧引用指向的旧标题早已被删 |
| 抄本与**任一**台账对账 | 50 处里 **24 处**找不到读数 | "任一"是假集合：同一句话在两份文档里的断面本来就不同 |

⇒ 事故是"**本次写入**"的属性，不是"这份文档"的属性 ⇒ **判据输入只能取本轮相对 HEAD 的 .md 差异**。
于是本体（`docdelta`）**也**进电池：主跑批正好处在"文档写完、尚未提交"那一刻，正是事故存在的时刻；
提交之后无对象可判 ⇒ **必须**返回 2（UNRUN）并写明需要的动作（⑳/⑥：没跑 ≠ 跑干净）。

### 9.3 判据两条 + 自检

R1「差异里不得有被静默删掉的标题」（删掉的标题行若没在同批被等价加回 ⇒ 红，逐条点名文件与标题文本）；
R2「抄本必须有出处」（差异里新增的"数字句"必须能在一份被指名的凭证/日志/台账段落里找到同一读数）。
`--selftest` 由脚本自打条数，九支盘上变异（`D:/tmp/b156_43_mut_all2.log`）各自只红自己那条，
含两支**方向相反**的入口腿：N7「无未提交差异时必须返回 2 而不是崩栈」+「在被吞标题上必须返回 1
（判出来的红，不是自己的栈）」；N8/N9「自检结论行必须由 `synth_label` 给」+「有失败时标签必须是
SYNTH_FAIL」——这两支钉的是 ⑧"标签与计数同源"，摘掉任何一支都会让"红着也打 OK"复活。

## 10 判据面：F42 的采集锚搬家与一条"注释就能满足"的 needle

### 10.1 现象

本批浏览器受影响面第一次跑到功能 42 时红：
`❌ FAIL [功能42] U18 ECharts resize 防抖 150ms … pagesBound=3/4`（`D:/tmp/b156_main_subset2.log`）。
产品一字未改。b150 全量断面同一判据打的是 `pagesBound=6/4`
（`stepby-vue/tests/e2e/_logs/b150_main_final4.log:11:47:39`）。

### 10.2 归因（两件事叠在一起，方向不同）

1. **采集锚搬家**：b155 项2 把三枚消费页改成经 `useWindowResize()` 通道，而 `main.mjs` F42 的
   页面腿仍只认字面 `addEventListener('resize')` ⇒ 三页同时从"命中"变"不命中"。
   这条判据在 b155 之后**从未被执行过**（b155 的影响面不含功能 42），所以红在本批第一次跑到它时。
2. **手抄分母**：`/4` 与真实消费者数无关（今天派生出来是 6 个页）——"分母来自别处"的形状本身
   就是 72(a) 那条"记下来的数会漂"的又一断面。

**为什么增量轮没能在 b155 抓住它**：影响面当时按"我改了哪一类文件"选（改了视图 ⇒ 跑那几个视图的
功能），而不是按"**哪些判据读这些文件的文本**"选。F42 的输入面正是 `src/views/**` 的源码文本，
它属于影响面却没被算进去。⇒ 本批把这条写进 AGENTS 前言（条目 81），
并把"判据的输入面"作为影响面的第二个派生来源。

### 10.3 落法（三条都是加闸，不是放宽）

- 页面腿从"只认手写监听"改成**通道 OR 配对监听**，且配对那一支仍要求 `addEventListener` 与
  `removeEventListener` **同时**在场（"接了不摘"照样红）；
- 分母一律**由派生集合给**（`echartsConsumers.length`），并加一条**面自证**下限
  （`>= 4`）——采集面缩到认不出消费者 = 判据读不到东西，不得读成"全部合规"（⑥）；
- 归因打**相对路径 + 机制**（`src/views/index.vue=channel`）而不是 basename：三枚都叫 `index.vue`，
  只打名字就归不了因（68(j)①）；
- **不再加"必须有人在用通道"这一条**：那份承诺的唯一载体是
  `src/composables/windowResizeAxis.guard.test.ts` 的 WIRED 表（单测面）。在这里抄第二份 = 同一件事
  写两遍必然漂（㉘），且当前树上它被 `axisAllBound` 顶住——删掉通道调用会同时落进 `NONE`，
  **一条结构上不可能独立转红的 leg 是每轮产出假安全感的负资产**（⑯(c)）。
  反过来记一笔：*配对*那一支**只有** F42 这一把载体（守卫判的是通道轴），所以它的文本 leg 必须留着。

### 10.4 盘上变异把第二条洞照出来：needle 能被注释满足

- MUT-1（把 `useWindowResize(x)` 整行注释掉）⇒ 判据**照常绿**（`=channel`）。
  根因：`main.mjs` 这一族读源码文本的 leg **从来没有掩码**——守卫侧自 b82 起就有
  `muteNonCode`，e2e 侧没有；这正是 ㉔/㊴②"正向 needle 必须落在掩码后的代码文本上"在
  **e2e 载体**上的第一个断面（此前所有同类事故都长在守卫或 Python 判据上）。
- 修法是给两条 leg 共用一份本地 `codeOnly()` 掩码（`//` / `/* */` / `<!-- -->` → 等长空白，
  字符串保留），并加一条**掩码自证**判据（五向对账：行注释剔 / 块注释剔 / 代码留 / 长度守恒 /
  字符串留）。"字符串里的关键字仍会被读成代码"按实登记为**已声明局限**，
  且自证里那条"字符串必须**不**被剔"的判据方向刻意与局限一致——**声明与判据必须互相咬合**，
  否则下一批有人以为掩码覆盖了字符串。
- MUT-1 修后 ⇒ 红 `src/views/index.vue=NONE`、`页面轴=5/6`；
  MUT-2（删掉 CacheStats 的 `removeEventListener` 行）⇒ 红 `CacheStats.vue=NONE`、`页面轴=5/6`。
  两支各自只红自己那一页 + 汇总（`D:/tmp/b156_f42_mut1b.log`、`D:/tmp/b156_f42_mut2.log`）。
- 权威腿：干净字节 `总计: 12 通过: 12 失败: 0`（`D:/tmp/b156_f42_fix2.log`），
  收口轮 `页面轴=6/6`（`D:/tmp/b156_main_subset3.log:12:12:52`）。
  两次变异都按前端侧口径**连 mtime 一起还原**（㉖：`cp -p` + `touch -d` 记下的原时刻），
  还原后 `build-freshness` RC=0 且仍读到同一枚 chunk（`D:/tmp/b156_fresh_after_restore.log`）。

## 11 本批自曝（都是取证与变异通道自己的洞）

1. **两把浏览器腿被"没带凭据"空跑**：`main.mjs` / `deep-e2e.mjs` 在 import 期就
   `throw new Error('必须设置环境变量 STEPBY_TEST_USER …')`，第一轮两腿 `RC=1` 且**零判定行**
   （`D:/tmp/b156_main_subset.log` 只有 620 字节、`D:/tmp/b156_deep_m2_m5.log` 623 字节）。
   处置：按"空跑不作数"记档重发（带凭据），**不把退出码非零读成产品红**——
   这一支的诚实结论是"什么都没判"，而不是"判出了问题"。
2. **`--only` 的取码方式**：本批全程 `python scripts/run-gates.py … --log=D:/tmp/…` 由汇总器取码，
   但手工复跑 `node … | tail` 的老毛病仍在：一次把 `npx prettier --check` 接到管道右侧，
   读到的是 `tail` 的码。之后一律 `cmd > log 2>&1; rc=$?`（⑫）。
3. **一支变异落在不执行的路径上**：分片清理那支的 MA 第一版 `RC=0 失败=0`
   （`D:/tmp/b156_50_mut_all.log`）——它改的那一行根本不在被断言的分支上。
   按 ㉖ 先怀疑变异：拆成 MA1/MA2/MA3 三支各自把缺陷形状放进**被判的那一支**；
   第二次驱动仍报"还原逐字节一致=False"，因为**校验端在还原之前比较**，
   第三次驱动改判"变异当前在文件中=True"才得到 `三支各自只红自己那条腿`（`DRIVER_RC=0`）。
   ⇒ 新形态一句：**变异的判定必须包含"变异此刻确实落在文件上"，否则还原校验与红绿校验互相冒充**。
4. **判据红在自己的转义/引号上**：`prettier --check` 先在 `main.mjs` 上报不合规（新写代码 3 行），
   按 ㊲ 先手跑钩子要做的事（`--write`）再取权威读数，而不是把这一维留到提交时由钩子改写
   ——那样"权威轮测的字节"与"提交的字节"就又不是同一枚。
5. **`cargo test` 一次真失败被下一轮覆盖**：19:27 那一把红在
   `service::sys_tenant_service::tests::revocation_owner_lookup_uses_the_repository_single_source`
   （`2288 passed; 1 failed`，`D:/tmp/b156_backend_final.log`），19:45 那把 2289/0
   （`D:/tmp/b156_backend_final2.log`）。中间是一次**真实修复**（§6.1 第⑧条把哈希换成计数归因后，
   那条回查用例的期望必须跟着改成"判不了不删且计数"），**不是重跑碰运气**；
   两把之间的差异由 `libtest_diff` 之外的失败行文本给出，故本条按实留痕而不是只留终值。

## 12 权威读数（最终字节）

> 最终字节 = 三仓工作树在 §12.5 门禁电池开跑时刻的字节；后端 exe 与嵌入产物在该时刻之后未再改动
> （`main.mjs` 的那次修复只动 e2e 脚本，不进包）。

### 12.1 后端

`cargo fmt --all -- --check` / `clippy --all-targets -D warnings` / `docgate` / `libtest` / `migtest`
同一串跑在 `D:/tmp/b156_backend_final2.log`，逐把 EXIT 标记：
`fmt EXIT=0`（2.4s）、`clippy EXIT=0`（31.3s）、`docgate EXIT=0`（104.8s）、
`libtest EXIT=0`（290.4s）、`migtest EXIT=0`（2.7s）。

- **libtest `2289 passed; 0 failed; 1 ignored`（187.83s）**；`-p migration` 15、`-p governance` 24。
- 相对上一行断面（b155 的 2215）**新增 75 / 消失 1，逐名闭合**——由常驻工具给而不是由
  `2289 > 2215` 推：`python scripts/libtest_diff.py <b155 日志> <b156 日志>` ⇒
  `对账通过：passed=2289 failed=0 ignored=1（与名字集合同数）`，
  新增分布 = `token_binding 20 + dashboard_outcome 11 + upload_chunk 11 + ws_queue 10 +
  dashboard_service 7 + redact 3 + ws_handler 3 + fold_scan 2 + store_outcome 2 +
  integration_tests::sso 2 + sys_report_service 2 + local_store 2 = 75`。
  消失那一枚 `common::store_outcome::tests::label_roundtrip_is_closed` 是**真删除**而非改名，
  理由见 §4.2（verify-then-delete：生产码零消费点）。

### 12.2 前端

| 门禁 | 读数 | 出处 |
|---|---|---|
| `vitest` 全量 | **269 文件 / 2629 例 / 0 失败**（EXIT=0） | `D:/tmp/b156_vitest_full.log`；收口后在最终字节上再跑一把**同数**（`D:/tmp/b156_gates_static_after_f42.log`） |
| 相对 b155 断面（267 / 2598） | **+2 文件 / +31 例** | 两枚新文件单跑实测 **19 例**（`D:/tmp/b156_vitest_new2.log`：`Test Files 2 passed / Tests 19 passed`），余 **+12** 加在四枚改动的既有测试文件里 |
| 逐文件 delta | 本轮**未单独测** | 归因依据是一条封闭事实：`git status --porcelain src` 里除这两枚新文件与这四枚改动文件外没有任何 `.test.ts` 变化（㉘ + ⑯(c)：不给自己造假的精确度） |
| `vue-tsc`（棘轮 + 活性） | **522 条 / 112 个文件，持平**；探针 **2/2 命中** ⇒ 类型面是活的 | `D:/tmp/b156_vuetsc.log`（按码：`TS2322=307 TS2345=156 TS2339=14 TS18047=12 TS18048=10 TS2353=6`） |
| `eslint .` | EXIT=0（收口期在最终字节上复跑同数） | `D:/tmp/b156_eslint.log`、`D:/tmp/b156_eslint_final.log` |
| `prettier --check`（本批 15 枚改动 src 文件） | **All matched files use Prettier code style!** RC=0 | `D:/tmp/b156_prettier_changed.log` |
| `perf-budget` | **10/10**：首屏 JS **438.6/480**KB(gzip)、CSS 35.2/40、全部 JS 1909.5/1950、单 chunk 258.4/300、两枚懒加载哨兵首屏命中各 0 | `D:/tmp/b156_perfbudget.log` |
| `assertscan` / `flagdisc` | 均 PASS（恒真断言面 0 处） | `D:/tmp/b156_assertscan.log`、`D:/tmp/b156_flagdisc.log` |

### 12.3 浏览器面（四路段首预检**同读**入口 `index-DMZ8rNi7.js` / 163287 字节 — ㉕）

| 腿 | 读数 | 出处 |
|---|---|---|
| `main.mjs --feature=16,33,34,36,37,38,41,42,49,75,120,125` | `MAIN_RC=0`，**129 判定 / 129 通过 / ❌0 / 0 SKIP**（正文 `⏭ SKIP` 0 行、`❌` 0 行）；逐功能 **0:1 16:3 33:16 34:10 36:11 37:14 38:11 41:5 42:11 49:8 75:25 120:5 125:9**（由 `grep -oE "PASS \[功能[0-9]+\]" \| sort \| uniq -c` 现打，不手算），求和 `1+3+16+10+11+14+11+5+11+8+25+5+9 = 129` ⇒ 与汇总行 `总计: 129 通过: 129 失败: 0` 同源互证（⑧）。**功能 42 = 11 条**含本批新增的「U18 尺寸轴判据的掩码自证」一条（§10.3） | `D:/tmp/b156_main_subset3.log`、rc 汇总 `D:/tmp/b156_browser_rc.txt` |
| main 点击落地通道 | `main-clickfails.incremental.json`：`full=false`、featuresRun=129、**失败 0 / 未救回 0 / 形状 0**、`envNetworkAbort=0`、探针 OK（三面各 +1）、`rows.length=0` | `stepby-vue/tests/e2e/screenshots/main-clickfails.incremental.json` |
| `deep-e2e --module 2,5` | `DEEP_RC=0`，**82✅ / ❌0 / SKIP 0**（M2 55 + M5 27）；失败请求 **0**、被吞异常 **0** 种、后端 ERROR/WARN 种类 **0**、console 豁免命中 **0**、点击 **0/0/0**、残留自清理 **51** 行 | `D:/tmp/b156_deep_m2_m5b.log` |
| `a11y --route=/dashboard` | `PASS=10 FAIL=0 RECORDS=10`，`未发现无障碍问题`，`A11Y_/dashboard_RC=0` | `D:/tmp/b156_a11y_dashboard.log` |
| `a11y --route=/monitor/health` | `PASS=10 FAIL=0 RECORDS=10`，`未发现无障碍问题`，`A11Y_/monitor/health_RC=0` | `D:/tmp/b156_a11y_monitorhealth.log` |
| `action-inventory --gate` | `ACT_RC=0`：**58 页 / 413 动作 / 覆盖 413（100.0%）/ 点击证据 351（85.0%）/ backlog 40→40 / stateLocked 22→22 / 行内动作面 100%（分母固定 Σt=59，本轮该面上 59 个）/ 58:58 页落定**（最慢 `/monitor/server` 3909ms，通道=请求静默 58、时间兜底 0；数据事件 1096 次、下溢 0 次）+ `✅ 逐页明细与基线完全一致` | `D:/tmp/b156_actgate.log` |

### 12.4 为什么这些是"受影响面"，不跑的那部分为什么不受影响

- **main**：功能 42（U18 尺寸轴判据本体，§10）、41/49/75/120/125（看板与统计卡的取数链路 + 健康页
  所在导航面）、16/33/34/36/37/38（首页工作台与 Dashboard 组件面——本批改了三个 widget 与 StatCards）。
- **deep M2**（系统监控页与 `/metrics`、健康检查消费面——项7 直接落在 `monitor/health`）、
  **M5**（Dashboard 与工作台深度模块——项8 的三个 widget 全在这一条上）。
- **a11y** 取两条：`/dashboard`（widget 文案与告警条新增）、`/monitor/health`（运行时长列的
  占位语义改动）。路由名**一律取自 `tests/e2e/route-list.mjs`**，不手抄（72(b)）。
- **actgate 全站 58 页**：本批改了 `App` 级消费不到的公共件（`apiField`）与看板组件族，
  而动作清单逐页走"导航 → 落定 → 点每个动作"，是"改动有没有把某个控件弄没"的最便宜全站尺；
  读数与 b155 权威轮**逐数相同**（413 动作 / 覆盖 413 / Σt=59 / backlog 40 / stateLocked 22，
  逐页明细与基线完全一致）⇒ 这条"没变"由同一轮实测给出，不是由"我没改控件"推（㉑/㊴③）。
- **没跑的 96 个 deep 模块 / 其余 a11y 路由 / main 的其余 151 个功能**：本批未新增路由、
  未改任何可访问名、未改任何请求契约的**方法/路径**（只改可空语义与结局），
  且后端五族改动都在读侧/结局侧，不触碰任何页面控件；
  `backendlog` / `operlog` 需要的窗口在 §12.5 一并说明。
  **"只跑变化"不等于"少证明"**：这一句就是那一半证明。

### 12.5 门禁电池（103 把整跑）

**权威读数**：`PASS 101 / FAIL 0 / UNRUN 2 （共 103，1116s）`，`BATTERY_RC=1`
（1 是两把 UNRUN 的既定折算，不是 FAIL，㊸）。正文 `D:/tmp/b156_gates.log`、
汇总 `D:/tmp/b156_gates_outer.log`。逐把 `--- <name> EXIT=… ---` 标记共 **103** 枚、
唯一名 **103** 个，其中 `EXIT=0` **101** / `EXIT=2` **2**（`backendlog`、`operlog`）
⇒ 与汇总三数一一对上（⑧ 标签与计数同源）。

- 把数：**103** = b155 的 101 + 本批新增 `docdeltasynth`（自检）+ `docdelta`（本体，§9）。
  `run-gates.py --count` 现打 103，`docnum` 的派生腿与之对账。
- 本批**未**增删其它门禁；其余新增判据全部长在既有用例文件与既有门禁里。
- ⚠ **取数第一次踩在自己身上**：按 `^--- (\S+) EXIT=(-?\d+) ---$` 切标记数出 **0** 枚，
  而真实格式是 `--- gatesynth EXIT=0 (0.2s) ---`（标记末尾还跟着耗时）——"零捕获"与
  "没有失败"同形（⑥）。修成 `EXIT=(-?\d+)[^\n]*---$` 之后才是上面那 103 枚。

| 把 | 电池内读数 | 与 §12.1–§12.4 独立轮的关系 |
|---|---|---|
| `libtest` | **2289 passed / 0 failed / 1 ignored**（原始 208.03s，电池内 307.8s 含编译） | 与独立轮 187.83s **同数** ⇒ 条数不是单源自说自话（㉑） |
| `migtest` | `test result: ok. 15 passed`（取**第一段**；后面另有两段 `running 0 tests` 是别的 test target） | 同 `D:/tmp/b156_backend_final2.log` 的 15；`-p governance` **24** 不在电池里，由 `D:/tmp/b156_governance.log` 作证 |
| `fmt` / `clippy` / `docgate` / `eslint` | 逐条 `EXIT=0` | 与 §12.1 / §12.2 同一串 |
| `vitest` | **269 文件 / 2629 例**（`Tests 2629 passed (2629)`，Duration 82.76s） | 与独立轮 **逐数相同**（㉑） |
| `vuetsc` | **522 条 / 112 个文件**、探针 **2/2 命中** ⇒「✅ 类型债持平」 | 与 §12.2 同数；按码 `TS2322=307 TS2345=156 TS2339=14 TS18047=12 TS18048=10 TS2353=6` |
| `actgate` | 段首预检同读入口 `index-DMZ8rNi7.js` / 163287 字节 — 新鲜且与服务一致；**58 页 / 413 动作 / 覆盖 413（100.0%）/ 点击证据 351（85.0%）/ backlog 40→40 / stateLocked 22→22 / 行内动作面 100%（分母固定 59，本轮该面上 59 个）/ 58:58 页落定**（最慢 `/tool/swagger` 4219ms，通道=请求静默 58、时间兜底 0；数据事件 **1078** 次、下溢 0）+ `✅ 逐页明细与基线完全一致` | **四条判据量与独立把逐字相同**，只有量级观测不同（最慢页 `/tool/swagger` 4219ms vs `/monitor/server` 3909ms；数据事件 1078 vs 1096）⇒ 两把独立读数互证，**权威取电池那一把**（b154/b155 同一口径）；`--update-baseline` **刻意没跑**（㉗） |
| `perfbudget` | **10/10**：首屏 JS 438.6/480KB(gzip)、CSS 35.2/40、全部 JS 1909.5/1950、单 chunk 258.4/300、全部 CSS 112/120、单图 126.4/140、字体 0/100、第三方 0/0、两枚懒加载哨兵首屏命中各 0 | 同 §12.2 |
| `tenant` | `[gate] PASS：无新增候选（基线键 0 → 当前 0，本轮全量扫 **562** 文件 / 候选 8 条）`，规则命中 `R6=1，R8=7` | **559 → 562** = 本批三枚新文件 `src/common/{dashboard_outcome,token_binding,ws_queue}.rs` 进面；"扫得更多而候选没变"正是这把门禁应有的形状（b145 同形）⇒ AGENTS 那一行现行值按实测刷新 |
| `docnum` | ✅ 文档现行基线一致（**JSON 22 项 + 派生 1 组**，覆盖 2 个文档行） | 派生腿 = `run-gates.py --count` 的 103 |
| `docdelta` | 采集面：本轮未提交差异里 **3 份 .md**（新增 521 行 / 删除 13 行）⇒ `R1 缺失标题 0 处；R2 无出处抄本 0 处` | 本批新门禁的第一次真跑（本体判"少一行"这一维，§9） |
| `recover` | `RECOVERY_GAP 通过（阻断 0 项）｜基线缺失 0 / 代码级悬挂 0 / 文档级悬挂 35（已定性 35 / 未定性 0）｜观察：可退役 0 / 本机产物必须在册 1 / 证不了 0` | `stepby-vue/dist/perf-budget-report.json` 按 75(h) 判"存在但被忽略 ⇒ 必须在册" |
| `ncite` | 引用面 27 个不同编号 / 107 处；定义面 190 条在册；**未在册引用 0 个** | 本批新增的 `N-156-A…D` 四条都在 §14 表里在册 |
| `assertscan` | 扫描面 20 个含记录点的 `.mjs`；**合计 0 处**；对账基线 0 → 当前 0：**+0** | 恒真断言面没有因本批新增判据而涨 |
| `eolcheck` | 三仓：根 228（gitlink 2）/ axum 728 / vue 1140（不判 116，声明 `eol=crlf` 3）⇒ `[OK] 三仓工作树/索引行尾全部等于 .gitattributes 声明` | 与 b155 同结论 |
| `endpcov` | 写路由 202 条 / 触达到的写端点类型 113 种 / 未触达 **105** 条，`105/105 条已签名（kind=todo 欠账 0；登记可退役 0）`，基线 105 → 本轮 105 | 窗口与基线逐字符相同 ⇒ ⑩ 放行 |
| `storm` | ✅ 无出网密度退步（基线 230 键 → 本轮 **721** 键 / 总 107078 次）；已声明轮询 5 条全命中；ℹ 另有 1 项相对翻倍但整轮增量 < 25 次（`GET /system/notice/N` 多 5 次） | 读 b150 全量断面（㉑㊱） |
| `clickfail` | 两路断面 deep `11-02 12:23–13:11` / main `11-02 11:38–12:14`（跨度 1.5h < 8h 闸）⇒ 形状 5 类 / 失败 8 条 / 未被救回 1 条已登记 / **未登记 0 类** / 全部被救回 4 类 | 本轮自己的两份 incremental 数据集：main `0/0/0`、deep `0/0/0`（§12.3）⇒ 本批未产生新形状，**不把 b150 断面当本批证据**（⑲） |
| `consolexempt` | 表 11 条 / 命中条目 11 / 条目命中合计 **12** 次 / 主通道 12 / 兜底 **0** | 读 b150 断面；本批 deep 定点轮 console 豁免命中 **0** |
| `testdata` / `dbstate` / `tzaudit` / `pgscan` | `✅ 全部判据为 0`（时序提示：最近 oper_log 写入 `12:13:43Z`，距今 52 分钟 ⇒ 未拒）/ `CRIT 0 / WARN 0 / INFO 4（表 69）` / utc 9、local 0、unknown 38（本机分离度 8.0h）/ 裸 SQL 未声明方言安全 **0 处** | 同 b155 形态 |
| `placeholderbg` / `sensit` / `cfgparitygate` / `dialect` / `iflet` | 占位能力位 0 处、未命中豁免 0 条（面 431 个生产文件）/ 敏感写端点全部拥有自有档位 / 配置面双向对账零漂移（结构体 30 / 代码键 147 / 模板键 130 / 段 29 / 不可判定 64）/ 方言分支合规 token 287 条 / `Err` 静默折叠站点 = 0（面 419 个文件） | `helmmatrix` 10 条形态全部符合、`nginx` 判据①②通过、`tsexport` 86↔86 正文逐字相同、`linkaudit` PASS `{tables:68, routes:441, apis:357, pages:134}` L1/L2 均 0 |
| `plan` | 功能总数 **163**，分片口径尾段 `--feature=145-163` | 与 §12.3 的 main 子集启动口径同源 |
| `dangaudit` | 根仓 0 枚 / `stepby-axum` 0 枚 / `stepby-vue` 1 枚（`b4cf85f`，已登记的归档提交）；归档引用覆盖在册 **93** 枚 ⇒ `✅ 无新增不可达提交` | §13 |
| 自检族 | `gatesynth` 61 条、`freshsynth` 29 组、`docnumsynth` 24 项、`docdeltasynth` **29 条**（本批新增）、`dangsynth` 43 条、`libdiffsynth` 8 条、`consolesynth` 30 条、`backendlogsynth` 101 条、`operlogsynth` 49 条、`envabortsynth` 13 条、`tenantsynth` 37 条、`vuetscsynth` 41 条、`actsynth` 逐页补测队列族、`preflightsynth` 48 条 —— 全部 `SYNTH_OK`/PASS，**条数一律由脚本自打**（72(a)） | 本批新增的自检只有 `docdeltasynth` 一把 |

**两把 UNRUN 的补跑（按 ㊱，诚实记 101 / 0 / 2，不写成"等价 103 / 0 / 0"）**：电池不带窗口与
日志路径是设计（路径与窗口"是这一批的事实"，写死就是拿上一批的断面冒充本批）。带显式输入补跑：

- `backendlog`（`STEPBY_BACKEND_LOG=stepby-axum/logs/app.log.2026-11-05`，窗口
  `2026-11-05T11:50:30Z → 13:08:00Z`；起点取本批唯一后端进程的启动接缝 `11:50:29.729Z`
  之后、终点早于读数时刻 13:10Z 且盖住 main/deep/a11y/actgate 与电池四轮，㉑）：
  窗口内 **656** 条（INFO 648 / WARN 8；全文件 1453、**窗口外 797 条不参与判定**）/
  扫描 **8** / 已登记 **8** / **未登记 0** / **非 tracing 行 0** / 允许表未命中 14
  （按口径闸跳过清单，不作撤销依据）/ 条件型豁免未触发但生产者仍在 9 / **整机停顿 0**
  ⇒ 结局**照常 `EXIT=2`**：判定窗口与最近一次 deep **全量**轮自证窗口
  （b150：`11-02 12:23→13:11Z`）不相交，窗口内只有**分段轮**流量
  （`deep-e2e-reqstats.incremental.json` 自证 **2 个模块** / `11:54:59→11:56:23Z`）。
  **窗口内 8 条 WARN 全部在册** ⇒ 本批没有新形状，也**未新增一条豁免**。
  `D:/tmp/b156_backendlog_window.log`
- `operlog`（同一窗口口径，读运行库 `stepby-axum/data/stepby.db`）：窗口内 **49** 条操作 /
  失败 **4** / 已登记 **4** / **未登记 0** / 允许表未命中 83（跳过）/ 条件型未触发但生产者仍在 1
  ⇒ 同样 `EXIT=2`。`D:/tmp/b156_operlog_window.log`
- 这一对在本轮**没有"补跑成 PASS"这条路**（需要的动作按文案是"跑一轮**全量** deep-e2e"，
  而那正是排在 b160 的事）。

## 13 悬挂提交审计

判据本体 `python scripts/dangling_audit.py`，基线 `docs/optimization/dangling-audit-baseline.json`；
可达性一律 `--branches --tags`（b86 实测 `--all` 会把 `refs/stash` 算进参考集合 ⇒ "从未提交"
看起来"已着落"），全程只读（`--lost-found` 会往 `.git/lost-found/` 写派生文件）；
**不可逆清理一律禁止**（`git gc --prune`，b86 N-5）。

### 13.1 提交前实测（门禁电池里那一把）

根仓 **0** 枚 / `stepby-axum` **0** 枚 / `stepby-vue` **1** 枚（`b4cf85f`——已登记的归档提交，
非新增）；归档引用 `refs/archive/lint-staged-backups` 覆盖 `archived` 段在册 **93** 枚
（逐枚 `rev-list` 核对）⇒ **`✅ 无新增不可达提交`**，不需要重做 b86 §12 那套分层内容回查。
`--selftest`（`dangsynth`）**43 条双向** PASS。

### 13.2 本批提交动作与处置

`stepby-vue` 的 pre-commit 钩子是 lint-staged（`eslint --fix` + `prettier --write`），它会改写
**已 staged** 的文件再提交，因此每次提交都可能留下一枚 `git stash create` 备份。本批按 ㊲ 的
三步口径走：**先手做钩子要做的事**（改动文件 `eslint` + `prettier --check` 均已 RC=0，见 §12.2）
→ 提交后用 `git write-tree` 与 `HEAD^{tree}` 逐字符对账 ⇒ 若相等，备份的内容回查退化成一次
哈希比对（㊲ 的推论，b149/b155 均实测如此）→ 以
`git commit-tree HEAD^{tree} -p <旧 tip> -p <备份>` 归档，`--update-baseline` 走登记通道落盘，
`archived` **93 → 94**，证据逐枚自足写进 `dispositions`。

### 13.3 实测（逐枚 SHA 与树哈希对账，写在归档动作之后而不是之前）

本批 `stepby-vue` 提交 `0db001c` 时钩子打印 `Done backing up original state (b3fdac4)`，
落下一枚两父备份。逐枚定性（全部为只读核对）：

- 备份全号 `b3fdac43a32e5b6d5c12da2bf4c5b787677ff44b`，两父形状
  `826205d`（提交前 HEAD，即 b155 那枚前端提交）+ `cca8889`（其 index 提交）
  ⇒ `git stash create` 的标准形状，与 b153/b154/b155 三枚同类。
- **最便宜也最强的一把尺**：`b3fdac4^{tree}` = `94844579b4b2862eeaa0c06fef85f9f0d8ff991a`，
  与提交后 `HEAD^{tree}` **逐字符相同**，且与提交前在 `git add` 之后抢先算的那枚
  `git write-tree`（`VUE_TB`）是同一枚；`git diff --name-only b3fdac4 HEAD` 为 **0 文件**
  ⇒ 结构上不可能携带任何未提交内容，不需要做 b86 §12 的分层内容回查。
- ㊲ 第一步在**提交字节**上复核过：本批提交前按钩子同一口径对 16 枚改动文件先手跑
  `prettier --check`（RC=0，`All matched files use Prettier code style!`）；提交后同一批
  16 枚文件复跑 `eslint` 与 `prettier --check` **双双 RC=0**（`/tmp/b156_vue_eslint_post.log`、
  `/tmp/b156_vue_prettier_post.log`）⇒ 钩子无事可改，㊲ 那条纪律把内容回查降成了一次哈希比对。
- 后端仓那枚提交（`stepby-axum` `5a6ff2d`）**没有** lint-staged 钩子，提交前后同样按
  `TB=d9c17089154c1a8f538f42cd4efd05f3d4951401` 与 `HEAD^{tree}` 对账相等 ⇒ 该仓本批零备份。

归档与登记两步都留下了各自的证据行，顺序不可换：

1. 归档：`git commit-tree 'HEAD^{tree}' -p 9a4be038… -p b3fdac4… -m "archive: b3fdac4 b156
   lint-staged backup"` ⇒ 新 tip **`89abe2603b8a38ca7b7244e2c392c164e894e88b`**，
   `update-ref refs/archive/lint-staged-backups` 前移；复核两件事——新 tip 的
   `^{tree}` 仍是 `9484457…`（归档提交不得改树）、`git merge-base --is-ancestor b3fdac4`
   归档 tip ⇒ **yes**（备份由不可达变可达）。
2. 登记前先跑门禁本体，它**如实报红**并给出动作（这一步是本批对"归档事实没有生效路径"
   这一族的活体正控，不是缺陷）：`EXIT=1` ·
   `1 枚已归档的备份没有登记进 archived 段（首枚 b3fdac43a）`
   （`/tmp/b156_dang_pre.log`）。subject 以 `archive` 开头是自动并集的前提（b111 那条
   命名放宽），所以这里按约定拼消息而不是事后手工补 `archived`。
3. 逐枚证据先写进 `dispositions`（登记通道只拒绝**没证据**的那几枚，这是 b88 修好的方向），
   再 `--update-baseline` ⇒ `ℹ 归档事实待登记：stepby-vue 1 枚（首枚 b3fdac43a） ⇒ 本轮由
   archived 段的自动并集写入` + `✅ 基线已更新`，`EXIT=0`（`/tmp/b156_dang_update.log`）。
4. 复跑门禁本体：**`✅ 无新增不可达提交`**，`archived` 段 **94** 枚、`dispositions` **95** 条、
   `archived` 中缺证据的枚数 **0**；`--selftest` 复跑 **SYNTH_OK 43 条双向**（本批未改工具本体）。
   基线 diff 恰三处：`generatedAt`、`archived.stepby-vue.commits` 多一枚、`dispositions` 多一条。

**没有执行任何不可逆清理**（`git gc --prune` 一律禁止，b86 N-5）。


## 14 按实登记（不改尺、不放宽）

| 编号 | 事项 | 为什么本批不动 |
|---|---|---|
| N-156-A | `prettier --check src` 今天有 **44 个既有文件**不合规（实测：`D:/tmp/b156_prettier_final.log` "Code style issues found in 44 files"），且这一维**没有任何判据**——`package.json` 只有 `format`（写），没有 `format:check`，CI 与电池都不读它 | 两件事都成立但都要单独立项：① 全量格式化会改变**进包字节** ⇒ 按 ㊲ 必须重建嵌入产物并把 main / deep / a11y / actgate 四腿在新 chunk 上重跑，与本批"读失败折叠"的主题混在一次提交里会让逐名对账失效；② 给它加棘轮判据之前要先答"这一栏按什么尺守恒"（b87 那条）。本批只把 15 枚**改动文件**做到合规（实测 RC=0） |
| N-156-B | `main.mjs` 的 `codeOnly()` 掩码**不覆盖字符串内容**（已声明局限，并有自证腿钉住"字符串必须不被剔"） | 收紧到"字符串也剔"会让 F42 的 `setTimeout(` 一类文本 leg 语义变化，且仓内同类掩码（`e2eSuiteScanKit` / `muteNonCode`）口径就是"字符串保留"；两把尺各判各的字符串语义=㉘ 的又一形态。要改就并轨着改，属判据扩张 |
| N-156-C | 「e2e 判据的影响面应按**判据输入面**派生」目前没有静态载体（§10.2 的成因），只有本轮写进前言的一条纪律 | 做这把锁要先能回答"这条判据读哪些文件"——现状是各 leg 用 `path.join(uiRoot, …)` 散写，抽得出采集面声明才有可对账的两侧；属工具面扩张，另行立项 |
| N-156-D | `token_binding` 的"判不了不删"意味着：**解不开的绑定会活到 TTL 自然到期**，而不是被立即清掉 | 立即清 = 对归属不明的键做不可逆动作（78(a)），而它本就不可用；把这一维做成告警已有载体（`unreadable` / `read_failed` 计数 + 首告）。要改成"可配置的清理"须先有能力位与守卫设计，本批不做 |


## 15 文档面权威轮（两把对照，差在 `docdelta` 那一路的对象存不存在）

新判据自己第一次参与收口，所以两把都留：

| 把 | 时刻 | 结局 | `docdelta` 正文 |
|---|---|---|---|
| 第一把 | 文档写完、**尚未提交**（本批最后一段正文 §13.3 已落盘，三仓尚未提交） | `PASS 29 / FAIL 0 / UNRUN 0`（33s，`C:/Users/Jeff/AppData/Local/Temp/b156_docface_final.log`，`DOC_RC=0`） | 采集面 **4 份 .md**（新增 638 行 / 删除 16 行）⇒ `R1 缺失标题 0 处；R2 无出处抄本 0 处` ✅ |
| 第二把 | **提交字节**（根仓 `0a8e958` + `51b1ed7` 之后） | `PASS 28 / FAIL 0 / UNRUN 1`（32s，`…/b156_docface_committed.log`，`DOC_RC=1`） | 采集面 **0 份 .md** ⇒ `ℹ 没有未提交的 .md 差异 ⇒ 无可判对象：本判据要在 git commit 之前跑` + **EXIT=2** |

**文档面的权威读数取第一把**（29 把全绿），第二把只作证 §9 那条方向：提交之后差异不存在，
跑一次等于没跑，所以诚实结局是 UNRUN 而不是"判过了"（前言 ⑳/⑥）。第二把整体 `RC=1` 是
UNRUN 的既定折算而不是 FAIL（㊸），其余 28 把在两把里逐数相同，关键几条：
`docnum` ✅ JSON 22 项 + 派生 1 组（覆盖 2 个文档行）、`docdeltasynth` SYNTH_OK **29 条双向**
（R1 5 / R2 4 / 结局与通道 20）、`dangsynth` SYNTH_OK **43 条双向**、`dangaudit` ✅ 无新增不可达提交、
`mdsurfface` 三把消费者同一份面 **165 份 .md**、`recover` 阻断 0 / 文档级悬挂 35（已定性 35 /
未定性 0）/ 可退役 0 / 本机产物必须在册 1、`ncite` 27 编号 107 处引用全在册、`assertscan`
面 20 个 `.mjs` / 恒真断言 **0 处**、`eolcheck` 三仓行尾全等于声明、`linkaudit` PASS、
`plan` 现打 163 功能（分片尾段 `145-163`）。

**这一节的落盘本身**：它是本批最后一次文档写入，写完即重跑第一把——顺序不可换：先写、
再用"未提交差异"这一维判它、最后提交（改文档与跑门禁不得并发，b150 那条；这里全程串行）。
重跑实测 **`PASS 29 / FAIL 0 / UNRUN 0`**（34s，`…/b156_docface_final3.log`，`DOC_RC=0`），
`docdelta` 采集面 **1 份 .md（新增 24 行 / 删除 0 行）** ⇒ `R1 缺失标题 0 处；R2 无出处抄本 0 处` ✅
——**这把新判据第一次判的对象，就是记录它自己上线的那一段正文**。
