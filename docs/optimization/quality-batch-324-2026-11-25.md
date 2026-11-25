# 质量轮台账 b324（2026-11-25）

本轮主题：**跨轮遗留半成品收口 + 未探测域深审**（后端可靠性：停机/临时资源；前端交互态：守卫/竞态/失败态）。开场先收 b323 遗留的 `page.rs` 深翻页半成品（2 测试未同步编译红），随后 Explore×2 双路深审 + 全量 lib 双失败修复。

## 一、开场收口：b323 遗留半成品（page.rs 深翻页钳制）

**背景**：b323 台账 P2-3 将"深翻页 keyset 化"记档 defer（改动面 4 repo+4 handler+4 前端页）。但工作树里已有一份**更轻的替代方案**写了一半——`MAX_PAGE_NUM=1000` 页码钳制，经 `offset_of` 单一事实源自动覆盖**全部** offset 点位（1 文件改动 vs keyset 化的 12 文件），与已落地的三表 keyset（b286/b311）不冲突。本轮判定：钳制方案优于 defer 的 keyset 化（扫描代价有上界即可，无需逐表游标化），补全执行。

- `offset_of` 页码先钳 `MAX_PAGE_NUM`（边界页语义：超界页返回第 1000 页内容而非空集——钳制点是扫描代价上界不是数据边界）
- 同步 2 个旧语义测试（`page_args_pairs_offset_with_clamped_limit` / 改名 `page_domain_offset_clamps_page_num_before_overflow_saturation`）：页码钳制先于溢出饱和、limit 侧 saturating 链+i64 上界防护活性保留
- **同类横向检索（四维度）**：
  - ① 同一判据：`offset_of` 是唯一页码→offset 换算点，形状守卫 `no_handrolled_page_offset_anywhere` 全仓绿 = 无裸算副本；
  - ② 同一入口：`page_args` / `page_args_capped` / `PageDomain::offset` 全部收敛到 `offset_of`，raw SQL 点位（repository::sys_notice_read）的 offset 值同源；
  - ③ 同一渲染分支：前端 el-pagination 用户手输超总页数由组件自身 clamp，URL 直改大页码由后端钳制兜底（边界页无害）；
  - ④ 共享工具全部调用方：**`fetchAllPages`（前端全量拉取工具）审查**——maxRows（默认 1000=10 页）+ 空页止损 + truncated 标记三重保险，与钳制交互安全（超 10 万行时第 1000 页后返回重复边界页内容，不死循环、truncated 如实标记），无需连带修复；
  - 判定：四维度无同缺陷点，**零连带修复**。验证：`cargo test --lib common::page` 19 绿 + 前端分页口径 3 文件 21 绿。

## 二、全量 lib 双失败（b322 教训再现：新迁移漏 down + 形状守卫存量红）

后端全量 lib 单测（铁律：改共享工具必须全量级联）抓出 2 个失败，都是**变化面轮结构性盲区**：

1. **`m20261125_000002_msg_send_log_send_time_idx` 缺 `async fn down()`**（b323 新增迁移漏网，`test_every_migration_implements_down` 红）——补 `down()`（MySQL `DROP INDEX ... ON <table>` / PG·SQLite `DROP INDEX IF EXISTS` 方言分支，与同款 `m20260926_000008_flow_log_operator_index` 同形状）。
2. **`user_table_reads_must_project_columns` 形状守卫红**：`scim_group_service.rs:1288`（b323 批量化改造的 `validate_members_batch`）`sys_user::Entity::find()` 未投影就 `.all()` 取整行——password 摘要读进 SCIM 链路内存。修复：`select_only` 投影 (user_id, tenant_id) + `into_tuple`（与 `sys_flow_service.rs:935` 同款形状）。
   - **同类横向检索**：SCIM 域内 5 个 `sys_user::Entity::find()` 点位逐一判定——168/233/843 为 b74 已治理投影（带注释）、424 为 b74 治理（带 NULL 语义注释）、1288 本轮修复；守卫本身是全仓扫描刀口，转绿即无其它漏点。零遗漏。

## 三、深审发现与修复

### 后端（Explore 路 A：可靠性域）

| # | 级 | 发现 | 处置 |
|---|----|------|------|
| B-1 | P1 | **SIGTERM 优雅停机在 WS 活跃连接时永久挂起**：axum 0.8.9 源码核实——信号后 serve 停止 accept 并等所有连接任务结束（每连接持 `close_rx`），hyper 对升级连接的 `graceful_shutdown()` 不管辖已升级的 WS 读循环；活跃客户端每 30s 回 pong ⇒ 业务 `select!` 循环永不退出 ⇒ graceful future 永不返回。docker/k8s 的强杀超时把每次滚动发布变成 SIGKILL（导出/投递任务腰斩） | **双层修复**：① `common/shutdown.rs` 新模块——OnceLock watch 通道，`shutdown_signal()`（Ctrl+C/SIGTERM）置位全局信号；`handle_ws` 的 select! 新增 shutdown 臂：发 GoingAway(1001) Close 后退出（优雅优先：客户端可感知停机）；② main.rs serve future 包 30s drain 超时兜底（顽固连接——半开 socket 写卡死——强制收敛保证进程必然退出）。测试：shutdown 模块 5 测试（watch 语义 3 + main/ws 双侧形状锁 2） |
| B-2 | P2 | **`.tmp` 孤儿文件永久堆积**：`atomic_write` 失败路径会清理自己的临时文件，但进程硬杀（SIGKILL/OOM/断电）发生在 create 与 rename 之间时 `.tmp` 永久残留——落在**最终对象目录**（avatar/file），不在分片暂存区 ⇒ `chunk_cleanup` 的目录级扫描永远碰不到 | `upload_chunk.rs` 新增 `sweep_stale_tmp_files`（显式栈 DFS、跳过 `__chunks` 职责分离、只删文件、复用 `stale_verdict` 单一判据 + `classify_remove` 结局归类），`TmpSweep` 每数各自可归因；接线进 chunk_cleanup 任务同一 spawn_blocking（24h 超龄线，写盘窗口三个数量级余量）；测试：行为 3（混合态/阈值方向/Absent 安静）+ 形状锁 2（计数器递增点/detail 可见性——后者立即抓出 detail 漏 `unreadable_dirs` 的真缺陷并修复） |

### 前端（Explore 路 B：交互态域）

| # | 级 | 发现 | 处置 |
|---|----|------|------|
| F-1 | P1 | **tool/gen/editTable 无未保存守卫**：整页可编辑（列注释/rustType/开关列/拖排序/两子表单），三条离开路径全无提示，一次误点丢全部改动 | `useUnsavedChangesGuard` 登记（与 flow/report 设计器同款）：快照脏判定（加载成功存基线，离开时比对）、保存成功先复位基线再 close()；文案复用 `common.unsavedConfirm`（单一事实源） |
| F-2 | P2 | **editTable 详情加载失败呈"可编辑空表单"假象**：catch 只弹 toast，`info` 保持 `{}`，用户在空表单编辑提交会写垃圾数据（b105 口径违例） | `loadFailed` 失败态整卡替换（el-result + 重试 + 返回）；`loadDetail` 抽取复用（首载/重试共用）；失败可见性交 errorHub（去页面级重复 toast） |
| F-3 | P2 | **editTable 提交失败双重报错**（b125 口径违例核实属实）：request 层 errorHub 已 toast（聚合窗口+traceId），页面 catch 再弹 `common.failed` | 去掉 `updateGenTable` 的 catch/业务码失败两处页面级 msgError（保留 DEV console），成功提示保留 |
| F-4 | P2 | **gen/preview 无请求票据**：A 表预览未返回时点 B 表，两响应都写 dataMap，先到的 B 数据被后到的 A 覆盖（弹窗开着内容却是另一张表）；且页面 catch 的 `gen.preview.loadFailed` toast 与 errorHub 双重 | `createLatestGuard` 判票（b119 单一实现，禁手写序号）三段落地（数据/失败/loading）全裁决；去页面级重复 toast |
| F-5 | P2 | **ai/panel ask/replay 跨写者竞态**：两个闸独立（loading/replaying），ask 进行中可点 replay（旧结果被覆盖）、反向亦然，且都写同一结果区 | 共享 `aiBusy` computed 互斥闸 + 两按钮 disabled 互判（ask 禁于 replaying、replay 禁于 loading） |
| F-6 | P2 | **monitor/health 手动刷新与轮询并发无票据**：autoRefresh 轮询的陈旧响应覆盖刚点出来的手动刷新（healthData/serverData/loadError/lastUpdate/uptime 基准五组状态） | `createLatestGuard` 判票：两个 await 断点后各判一次 + catch/finally 落地处判票（旧请求不得点亮新请求的错误标记/关掉新请求的 loading） |

Explore 报告失准核实记录（b321 教训）：F-1/F-3 的路径报告为 `src/views/gen/...`，实际在 `src/views/tool/gen/`（目录核实后修正）；F-3 "可能双重"经 errorHub 源码核实为**确定双重**（report('error','api') 默认走 ElMessage toast）。

## 四、同类横向检索（本轮汇总）

| 修复项 | 检索键 | ① 同一判据 | ② 同一入口 | ③ 同一渲染分支 | ④ 共享工具调用方 | 连带修复 |
|--------|--------|-----------|-----------|----------------|-----------------|----------|
| MAX_PAGE_NUM 钳制 | `offset_of` / 手写 offset | 形状守卫绿=无副本 | page_args 家族+PageDomain 同源 | el-pagination 自 clamp + 后端兜底 | fetchAllPages 判安全（三重保险） | 无 |
| 迁移 down() | `grep -L "async fn down"` 最近迁移 | 最近 3 个迁移全有 down（含本修复） | migration_registry 守卫单点 | — | — | 无 |
| sys_user 投影 | `sys_user::Entity::find` | SCIM 域 5 点全投影 | 守卫全仓扫描转绿 | — | — | 无 |
| 停机信号 | `select!` 循环 shutdown 臂 | background.rs 的 spawn_tracked 任务随 runtime 死、不需优雅收敛（与升级连接不同类：serve graceful 只追踪升级连接） | main.rs serve 单点 | 前端 WS 重连有 maxReconnectCount 上界（停机窗口重连有界） | shutdown::subscribe 唯一点 ws_handler | 无 |
| .tmp 清扫 | `sweep/clean` 实现 | stale_verdict/classify_remove 复用=判据无副本 | chunk_cleanup 任务同轮（同锁同 spawn_blocking） | atomic_write 调用方仅 upload.rs/local.rs 两处、全落 uploads 根 | — | 无 |
| latestGuard 竞态 | `createLatestGuard` 引用 | b119 形状锁禁手写序号（三处全用单一实现） | preview/health 各自请求链单点 | — | — | 无 |
| aiBusy 互斥 | ask/replay 写者 | 共享 computed 闸（无第二份写者） | — | 两按钮 disabled 同步 | — | 无 |

## 五、验证断面

- 后端：`cargo test --lib common::page` 19 绿 / `common::shutdown` 5 绿 / `tmp_sweep` 5 绿 / `upload_chunk` 41 绿 / `scheduler::` 45 绿 / `migration_registry` 4 绿 / 投影守卫 1 绿；全量 lib 后台复跑（见收口记录）。
- 前端：`vue-tsc --noEmit` 零错误；守卫族 5 文件 30 绿（latestRequest/aliveGuardWiring/listFailureWiring/useUnsavedChangesGuard/widgetLoadWiring）。
- 悬挂核查：主仓 dangling commit `3faf36da` 已在基线；子模块 dangling blob/tree 为编辑碎片（cat-file 核实无害），`dangaudit` 门禁 PASS。
