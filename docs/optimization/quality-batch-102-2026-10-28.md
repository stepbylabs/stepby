# 批一百零二（b102）质量收口 —— 静默失败与半应用清账、事务化写面、WS 到期端到端闭环（2026-10-28）

> 本批是 **增量轮**（按 2026-10-27 固化的轮次节奏：十的倍数轮跑全量，其余轮只跑
> ① 变化链路 ② 影响面 ③ 收口静态/数据面）。开工方向是"还有哪些地方会把失败装成成功"，
> 于是把**前后端两族**一并盘：后端的"半应用/静默降级"（SSO 会话判定、流程写面、匿名化、
> 裸 spawn），前端的"假成功/伪空态/状态不回滚"。收口期数据面审计又抓出一枚**独立的真缺陷**
> （flow 兜底索引与租户作用域兜底互相拆台），一并修掉并加了形状锁。

## 0. 结论表

| 编号 | 等级 | 问题（一句话） | 落法 | 凭证 |
|---|---|---|---|---|
| N-102-1 | 高 | SSO 访问令牌的会话判定**绕过统一闸门**：直接 `get("blacklist:…")` 读缓存键。`local` 档该键与吊销权威层（`sys_token_revocation`）不是同一张表 ⇒ 对普通登出拉黑完全失明；`redis` 档读失败被 `unwrap_or(None)` 当成"未拉黑"（**fail-open**） | 改走 `SharedStore::auth_gate_check`（黑名单 ∪ SSO AT 阻断 ∪ 口令版本 ∪ 租户运行时，与 auth 中间件同一事实源），查询超时/失败一律 **503 fail-closed**；登录会话索引写入失败留痕、按客户端撤权读索引失败升级为 ERROR（fail-visible）；`revoked/failed` 计数改为**真实结局**（原先是遍历计数，失败与跳过混在一起） | `sso_service.rs` 214 行改动；`cargo test -j 4 --lib` 1795 passed / 1 ignored；新增 `local_store` 用例钉住"SSO 黑名单必须走 `revocation_add` 而不是通用 `set_ex`" |
| N-102-2 | 高 | 流程定义发布**两步各自提交**：先下线旧版、再插入新版。插入失败（同租户同 `flow_code` 同版本号的唯一索引冲突）会留下"没有 latest"的定义仍在服务——新建实例取不到最新版，且无任何报错 | 旧版 UPDATE 与新版 INSERT 收进**同一事务**；唯一索引顺带成为并发发布的第二个序列化点（同版本号两条插入只能成一条，另一条整体回滚） | `flow_definition_service.rs`；`(tenant_id, flow_code, version)` 唯一索引 |
| N-102-3 | 高 | 审批"撤回 / 转办"的状态改写在事务内，但**流水写入用 `self.db` 另开连接**：流水失败时任务已改派、审计缺失（半应用）；且改派与 `sys_flow_log` 之间没有任何原子性 | 抽 `flow_log_model(...)` 自由函数在事务内构造流水 ActiveModel；仓储新增 `transfer_if_pending_conn` / `cancel_pending_by_biz_conn`（与旧方法**共用同一谓词实现**，两条路径不得各写一份）；服务层改写与流水同事务提交 | `sys_flow_service.rs` 225 行、`repository/sys_flow_task.rs` 29 行 |
| N-102-4 | 中 | 用户匿名化"字段置换"与"PAT 吊销"两次独立提交：用户行匿名化成功而 PAT 更新失败时**仍返回成功报告**，被匿名化用户的个人访问令牌继续可用（越权面） | 同一 DB 上两者并入一个事务（SSO 吊销属外部共享态，仍留在事务之后，理由写在调用点） | `user_erasure_service.rs` |
| N-102-5 | 中 | 裸 `tokio::spawn` 形状锁**采集面只认字面量**：`rt.spawn(` / `handle.spawn(` / `runtime.spawn(` / `tokio_handle.spawn(` 一条都看不见 ⇒ ACME 推送、领域事件出站、`ClusterLock` 的 Drop 兜底三处真派发长期在锁外（"有锁没采集面"） | `SPAWN_NEEDLES` 扩到五个**具名接收者**（刻意不认 `Command::spawn()` / `std::thread::Builder::spawn()`，那不是任务派生）；三处改走 `spawn_tracked` / `run_tracked`；见证量下限 8 → 11（"扫不到"不得读成"干净"） | `fail_closed_guard.rs`、`acme_service.rs`、`event_outbox_service.rs`、`scheduler/cluster.rs` |
| N-102-6 | 中 | 敏感写端点档位缺两条**平台代管写面**：`/system/tenant`（开户级联写部门+角色+菜单+管理员）与 `/system/config`（可改安全开关与密钥类配置）此前只有全局限流 | `SENSITIVE_LIMIT_TIERS` 增 5/min 与 10/min 两条（含理由），`scripts/sensitive_route_audit.py` 的桶同步扩面 | `initialize/rate_limit.rs`；`-p governance` 24 条、`-p migration` 12 条同轮全绿 |
| N-102-7 | **高（本轮数据面审计抓到）** | flow 兜底建索引段仍在创建**已被租户作用域取代**的旧全局唯一索引 `uk_flow_task_biz`：3.5b（`ensure_flow_indexes`）先整表重建，3.5g（`ensure_tenant_unique_scope`）几步之后又把它删掉 ⇒ **每次启动做一次无用功**，且期间多出一条本不该存在的全局唯一约束（跨租户同业务键会互相顶撞）。`sys_flow_task` 涨大后这条 DDL 越过 sqlx 慢语句阈值，被本轮审计当场记为 `未登记 1` | 从兜底清单撤除并抽成 `FLOW_INDEXES`（只剩 5 条非唯一性能索引），注释写清"唯一性由 `uk_flow_task_tenant_biz` 承载"；新增形状锁 `flow_fallback_ddls_must_not_resurrect_the_superseded_global_unique`（正向禁旧名 + 反向逐条点名 5 个性能索引 + 3.5g 两侧索引仍在）；`live_db_smoke` 的索引清单同步（19 → 18） | 取证：`b102_r1.log` 的 `19:26:18.789899Z WARN slow statement … CREATE UNIQUE INDEX uk_flow_task_biz`；修复后新进程 `b102_r2.log` 该串出现 **0** 次、slow statement **0** 条；运行库 `data/stepby.db` 实测只剩 `uk_flow_task_tenant_biz` |
| N-102-8 | 中 | 字典覆盖锁的动作抽取器只认 `write_log(`：撤回/改派改走事务写入口 `flow_log_model(...)` 之后，引擎动作全集只抽到 7 个（真值 9），锁红在"抽取器失效" | 抽取器按 `(needle, 实参位)` 表驱动两种写入口；`write_log` 体内的**转发**站点按"最近外层函数名"精确豁免，其它函数里的同名变量必须登记（三支合成双向各证伪一次；前端 `countersign.link.test.ts` 同形修复） | `flow_action_dict.rs`（+91 行）；`--list` 1796 / `integration_tests::` 唯一名 354 不变 |
| N-102-9 | 高 | 切片分页（在线用户）在数据缩水后**当前页不变**：`useCrudTable` 的"空页回退一页"看不见切片数据（它只知道服务端 total），删到只剩 1 页时表格空白而页码停在第 3 页 | 新增纯函数 `clampPageToRowCount(page, rows, size)`（只夹上限、不清零，`size<=0` 按 1 算）；页面 `watch([list, pageSize])` 夹取 | `useCrudTable.ts` + 5 条单测；`views/monitor/online/index.vue` |
| N-102-10 | 高 | 子报表「立即执行」可**双击重复投递**：确认框弹出期间的重复点击、以及执行中的重复点击都会各发一次请求 | 新增 `useRowActionGuard`：**同步** `Set` 挡"确认框在飞"的重复点击（只靠响应式标志在 `await confirm` 前尚未刷新），`runningIds` 给行内按钮上 `:loading`；`SubReportSection.vue` 与 `report/sub/index.vue` 两处接线 | 新增 `useRowActionGuard.ts` + 6 条单测（含两处接线的静态反查） |
| N-102-11 | 中 | 导出对话框的"导出中"由**自己**持有：父层 `await` 期间若接口抛错，子组件 `finally` 之外的复位路径漏掉 ⇒ 按钮永远转圈，用户只能刷新 | 改为**父层持有**（`loading` prop）：父层 `exporting` 在 `finally` 复位，子组件只消费；关闭对话框不再假装"已复位" | `ExportDialog/index.vue`（+4 条单测）、`views/monitor/operlog/index.vue` |
| N-102-12 | 中 | "加载失败"被装成"暂无数据"一族（与 b90 缓存页同形，换页复发）：我的登录面板、个人中心四个面板（SSO 授权/通行密钥/OAuth 绑定/PAT）、WebHook 事件目录、代码生成菜单树、租户域名面板 —— 取数失败时页面显示空态、无重试入口；刷新类操作**先弹"刷新成功"再发请求** | 统一走 `loadError` + `ListEmpty`（带重试）；取数函数返回 `Promise<boolean>`，提示只在成功后弹；`oauth.vue` 用 `Promise.all` 且任一失败即整面板失败（不得"部分成功"冒充成功）；租户域名面板的启用/停用失败**回滚本地开关** | 7 个视图；`MyLoginPanel.test.ts` 3 例 + 既有守卫 |
| N-102-13 | 中 | 确认框/接口拒绝**逸出到全局**：报表看板、流程设计器、SCIM 组、租户导航、流程定义五处把 `await confirm(...)` 与 `await api(...)` 裸写在点击处理器里——取消会走 `catch` 分支弹出"操作失败"，接口失败则整页被 ErrorBoundary 接管且本地状态不回滚 | 一律"取消即静默返回"，接口失败由拦截器统一提示、页面只回滚本地状态并留 DEV 日志 | 5 个视图（`flow/designer` 的脚本改动；其余为同形） |
| N-102-14 | 高 | b101 的"WS 会话到期统一登出"只有单测与静态反查，**没有端到端证据**（复位点在真实浏览器的第二次到期里能不能生效，单测证明不了） | 新增 deep 模块 **M94**：用 `page.routeWebSocket` 当**真服务器替身**（`system/sessionExpired` → 关连接），断言 ①令牌下发 ②WS 建立 ③`connected` 不得被误触发 ④提示文案 ⑤落 `/login?redirect=…&reason=session-expired` ⑥cookie 清空 ⑦2.5s 内不得重连 ⑧**SPA 表单登录**（不刷新页面，同一 JS 上下文）⑨第二次到期同样生效 ⑩复位点把幂等闸放开 | `modules/wsSessionExpiry.mjs`（10 条）+ `deep-e2e.mjs` 注册 + `runner.mjs` 的 `BROWSER_FIRST_MODULES` 增 94；`_logs/b102_deep_m94.log` = 10.2s / ✅10 / ❌0 |
| N-102-15 | 中 | b101 登记的 F35 缺陷（非连续 `--feature` 组合继承 F13 留下的 `stepby` 会话 ⇒ 3 条稳定判红）收口 | F35 开头加**会话身份前提**：读 `/getInfo` 的 `userName`，不是套件账号就先登出再登录，并把它记成一条判据（凭证写明"原 stepby"）；顺带删掉恒 false 的 `bundle` 诊断字段（本仓产物只有一个入口 chunk，`router-*.js` 结构上不存在） | `_logs/b102_main_13_35.log` = 14/14，凭证 `会话身份=admin（原 stepby）` |
| N-102-16 | 中（判据缺陷） | `backend-log-audit` 把**多进程拼接日志的接缝**判成"整机停顿"：实测 16787s 空洞 + 新进程启动时成簇打出 `fail-closed 模式已启用` + 冷启动 `slow statement` ⇒ 判 `本轮不作数`，给出的处置却是"确认主机没有并行负载然后重跑"——**指错方向**（当时主机好着，是后端被停掉去重建了） | 新增 `isProcessStartMarker`：恢复行是 `stepby_axum::logger` 初始化 ⇒ 上一个进程已退出，**只豁免"成簇"这一支**；某条自带 `latency=` 横跨整段停顿（进程一直在飞的硬证据）时照常判停顿。自检 91 → **94 条双向**（接缝不报 / 同形但恢复行不是启动标记必须照常报 / 硬证据优先） | `_logs/b102_backendlog_synth.log` = SYNTH_OK 94 条 |
| N-102-17 | 低（判据缺陷） | `recovery_gap` 的"未定性 1"：`stepby-vue/dist/perf-budget-report.json` 是 CI 的 perf-budget artifact，只在**跑过该门禁的**工作树里存在；本轮重建 `dist` 后从"存在⇒不报"翻回"不在⇒报出" | 重新登记为"门禁产物（运行时生成，不入版本库）"，理由写明生成者与 CI 引用点；**并修掉自己在理由里写错的脚本名**（`perf-budget.mjs` → `check-perf-budget.mjs`，是纪律"文档里只能写真实路径"的当场复发） | `recovery_gap --gate --strict-docs`：文档级悬挂 36（已定性 36 / 未定性 0）/ 阻断 0 |
| N-102-18 | 低（R9 复核提示） | `tenant-audit` 新增一条 R9：`find_pending_by_assignee` 的调用方 `sys_flow_service::handle_user_disabled` 函数体内不再有 tenant 证据（N-102-3 把租户证据收进了 `transfer_pending_atomic`：事务内以 `task.tenant_id` 写任务行与流水） | **先复核再登记**：确认 `handle_user_disabled` 的两条查库路径都是主键/全局唯一键收窄（`assignee_id` = user_id、`sys_dept::find_by_id`），改派目标必与离岗人同租户 ⇒ 登记 `callSites` 并写明理由；不改码（额外拼一个 `tenant_id` 参数只为喂正则属 cargo-cult） | `tenant-audit --full --gate` **PASS**：534 文件 / 候选 8 条（R6=1、R8=7）/ 基线差集 0 |

## 1. 立项取证与落法

### 1.1 后端：把"半应用"和"fail-open"两族一次清账

立项不是"看起来有问题"，四个缺陷都有可指认的代码路径：

1. **SSO 令牌校验（N-102-1）**：`sso_service` 判会话时读的是 `blacklist:{hash}` 缓存键。
   `local` 档的吊销权威层是 `sys_token_revocation`（`auth_gate_check` 才查它），缓存键里
   不会有普通登出的拉黑记录 ⇒ "用户在别处登出、SSO 侧仍认这条 AT"。改成语义方法后，
   两档共用同一判定；失败一律 503（与 auth 中间件一致），不再有 `unwrap_or(None)` 这条
   fail-open 分支。
2. **发布两步提交（N-102-2）**：唯一索引 `(tenant_id, flow_code, version)` 在并发发布时
   是天然的第二个序列化点——两个同版本号插入只能成一条。旧实现把"下线旧版"与"插入新版"
   分成两次提交，插入被索引拒绝时旧版已经下线。
3. **撤回/转办流水（N-102-3）**：状态改写已经用了事务，但流水构造走 `self.db`。抽取
   `flow_log_model` 之后，事务闭包内可以直接构造 ActiveModel；仓储新增的 `*_conn` 版本与
   旧方法**共用同一谓词实现**（两条物理路径不得各写一份 SQL——同 b74 的 `segment_chain_runs`）。
4. **匿名化与 PAT（N-102-4）**：同一张 DB 上的两次写没有任何理由分开提交。

### 1.2 数据面审计抓到的真缺陷（N-102-7，独立于上述立项）

收口期跑 `backend-log-audit` 时出现 `未登记 1`：
`19:26:18.789899Z WARN slow statement … CREATE UNIQUE INDEX uk_flow_task_biz`。
顺着这条 WARN 回代码，发现的是**两个兜底段互相拆台**：

- 3.5b `ensure_flow_indexes` 的 DDL 清单里仍有 `uk_flow_task_biz`（来自 flow 模块首个迁移）；
- 3.5g `ensure_tenant_unique_scope` 每次启动都 `drop` 它，再建 `uk_flow_task_tenant_biz`。

于是每次启动"整表重建 → 几步后删除"。`sys_flow_task` 小时只是白做功不报错，涨大后
越 sqlx 慢语句阈值才浮出来。**这不是噪声，是"启动期做多余的整表索引构建"**；更别说
中间那段时间多一条会让跨租户同业务键互相顶撞的全局唯一约束。

修复三条腿（缺一都不算闭合）：
① 清单撤旧索引并抽成常量 `FLOW_INDEXES`（只剩 5 条非唯一性能索引）；
② 形状锁 `initialize::tests::flow_index_scope_tests`：正向禁旧名、反向逐条点名 5 个性能
索引（防"删空整段让正向那条变绿"）、并断言 3.5g 两侧索引仍在（两边同时被删才是真缺口）；
③ `live_db_smoke` 的 `EXPECTED_INDEXES` 19 → 18（它原先断言旧索引"必须存在"，与租户化
契约相反）。

运行期证据（不是推断）：

```
grep -c "CREATE UNIQUE INDEX uk_flow_task_biz" logs/b102_r2.log   # 修复后新进程 = 0
grep -c "slow statement" logs/b102_r2.log                          # = 0
sqlite> select name from sqlite_master where type='index' and tbl_name='sys_flow_task'
        → idx_flow_task_assignee / idx_flow_task_due / uk_flow_task_tenant_biz
```

### 1.3 前端：把"失败装成成功"的三种面孔分开治

- **伪空态**（`catch {}` → 空列表）：用户看到"暂无数据"，以为真的没有。修法是失败态与空态
  **分形**（`loadError` + 重试入口），并把取数函数改成 `Promise<boolean>` 让调用方拿到结局。
- **假成功提示**：`refreshCacheNames()` 旧口径是"发请求 + 立刻弹刷新成功"。修法是提示由
  `then` 驱动。
- **拒绝逸出**：EP 的 `ElMessageBox.confirm` 取消时是 reject，裸 `await` 会把它当成"接口失败"
  甚至触发 ErrorBoundary。五处改成"取消即静默返回"，接口失败交给拦截器提示，页面只回滚本地状态。

双击重复投递（N-102-10）与导出按钮常转（N-102-11）是同一族的另一面：
**按钮的可交互性必须由真实结局驱动，而不是由"代码跑到了下一行"驱动**。

### 1.4 判据自身：接缝 ≠ 冻结（N-102-16）

多进程拼接日志是收口轮的常态（重启 `:8080` 之后要让窗口覆盖到前一轮的 witness 面，
见 AGENTS 前言 ㊱）。两段之间必然有空洞，而新进程启动恰好会成簇打出两条"超时/fail-closed 族"
（启动 WARN + 冷启动慢语句）⇒ 旧的停顿判据把人支使去查一台根本没冻住的主机。

判别证据是决定性的：**真冻结是同一进程被挂起后继续写，恢复行不可能是进程启动标记**。
所以豁免只落在"成簇"这一支；`latency=` 横跨整段停顿（在飞请求的计时字段证明进程一直活着）
时不豁免。三支自检同时进 `--selftest`：

- 接缝（恢复行是 `stepby_axum::logger`）→ 不报停顿；
- 同形但恢复行不是启动标记 → **必须照常报停顿**（缺这一支，豁免会退化成"有 gap 就不报"）；
- 接缝 + 一条 `latency` 横跨 → **必须照常报停顿**（标记不得洗掉硬证据）。

## 2. 证据（本轮实测）

### 2.1 静态与单测

| 项 | 结果 | 日志 |
|---|---|---|
| 后端 lib | **1795 passed / 1 ignored**（168.09s），`--list` 1796，`integration_tests::` 唯一名 354 | `stepby-axum/logs/b102_libtest2.log` |
| 新增/改动测试 | +1 = `initialize::tests::flow_index_scope_tests::flow_fallback_ddls_must_not_resurrect_the_superseded_global_unique`；`flow_action_dict` 两例（含 +3 支合成双向）；`live_db_smoke` 清单 19→18 | 同上 |
| `-p governance` / `-p migration` | 24 / 12，EXIT=0 | `logs/b102_gov2.log` / `logs/b102_mig2.log` |
| `cargo fmt --all --check` | EXIT=0（0 行差异） | `logs/b102_fmt4.log` |
| `clippy -j 4 --all-targets -D warnings` | EXIT=0（0 warning / 0 error） | `logs/b102_clippy3.log` |
| rustdoc（`-D warnings`） | EXIT=0 | `logs/b102_docgate2.log` |
| 前端 vitest | **138 文件 / 1532 例**（28.33s） | `stepby-vue/_logs/b102_vitest.log` |
| 产物新鲜度 + 服务即产物 | EXIT=0，入口 `index-BJwxbFj9.js` / 5,829,709 字节 | `_logs/b102_fresh.log` |

### 2.2 浏览器面（全部跑在**最终产物 + 最终后端**上）

| 套件 | 结果 | 日志 |
|---|---|---|
| 主套件受影响功能 66/75/78/92/101/107/112 | **77 / 77 / ❌0**（段首预检"新鲜且与服务一致"） | `_logs/b102_pages_final2.log` |
| 主套件 F13+F35（b101 登记的连跑缺陷） | **14 / 14**，凭证 `会话身份=admin（原 stepby）` | `_logs/b102_main_13_35.log` |
| deep M94（WS 到期闭环） | **✅10 / ❌0**，10.2s | `_logs/b102_deep_m94.log` |
| a11y 全站 | **56 路由 / PASS=560 / FAIL=0**，逐路由求和 == 汇总行 | `_logs/b102_a11y_final2.log` |
| action-inventory `--gate` | 56 页 / **404 动作** / 覆盖 100% / backlog 44 / stateLocked 22 / 56:56 落定（最慢 3687ms）/ `✅ 逐页明细与基线完全一致` | `_logs/b102_actgate_final2.log` |

### 2.3 数据面（本批唯一后端进程链，拼接日志）

输入 `stepby-axum/logs/b102_union3.log` = b100 进程日志（08:06–14:46Z）+ b101 进程日志
（14:47–18:34Z，经 `b101_union.log`）+ b102 预修复进程（19:26–19:40Z）+ b102 修复后进程
（20:10–20:23Z）；窗口 **08:06 → 20:25Z**（覆盖 b100 deep 全量轮 12:28–13:21Z 与本轮浏览器面）：

| 判据 | 结果 |
|---|---|
| backendlog `--gate` | 窗口内 **6314** 条（INFO 6184 / WARN 128 / ERROR 2）/ 扫描 130 / 已登记 130 / **未登记 0** / 非 tracing 行 0 / 未命中允许表 0 / **整机停顿 0 次** / 允许表 26 条 / 日落豁免命中 1 条（N-102-7 的历史慢语句） |
| operlog `--gate` | **1350** 条操作 / **失败 222** / 已登记 222 / **未登记 0** / 未命中允许表 0（允许表 83 条） |
| recovery_gap `--gate --strict-docs` | 基线缺失 0 / 代码级悬挂 0 / 文档级悬挂 36（已定性 36 / **未定性 0**）/ 阻断 0 |

> 三个跨进程空洞（14:46→14:47 84s、18:34→19:26 52min、19:40→20:10 30min）在本轮全部
> 是**重启接缝**（恢复行都是 `stepby_axum::logger` 初始化），按 N-102-16 的判据不计停顿；
> 20:25Z 之前无任何记录落在窗口之外（全文件 6314 == 窗口内 6314）。

### 2.4 其余收口门禁（全部实跑）

| 门禁 | 结果 | 日志 |
|---|---|---|
| `tenant-audit --full --gate` | **PASS**：534 文件 / 候选 8（R6=1、R8=7）/ 基线差集 0（N-102-18 的 R9 提示经复核登记 `callSites`） | `_logs/b102_tenant2.log` |
| `test-data-audit` | **全部判据 0**（软删残留/跨表孤儿/状态越界/未来时间）；时序前置：最近 `oper_log` 写入距今 16 分钟 ⇒ 证得了"没人在写库" | `_logs/b102_testdata.log` |
| `console-allowlist-audit --gate` | 表 11 条 / 命中 11 / 条目命中 16 次 / 主通道 16 / 整页兜底 0 ⇒ PASS（数据集 = b100 deep 全量轮断面，`full=true`） | `_logs/b102_consolexempt.log` |
| `click-failure-audit --gate` | 通过：未救回形状仅有已登记的 `deep\|M81\|click\|…取 消`（对话框关闭动画，两种凭证是同一件事的两个时刻），其余全部被后续同键成功救回；采集通道自证 OK | `_logs/b102_clickfail.log` |
| `endpoint-coverage --gate --operlog` | PASS（双源：客户端数据集 + `sys_oper_log` 窗口） | `_logs/b102_endpcov.log` |
| `request-storm --gate` | ✅ 无出网密度退步（基线 230 键 → 本轮 230 键 / 总 7177 次 / 1167 次导航） | `_logs/b102_storm.log` |
| `view_reachability_scan --strict` | views 144 / 可达 144 / 孤儿 0 / 断链 0 / 哨兵失配 0 | `_logs/b102_viewreach.log` |
| `db_state_audit` | CRIT 0 / WARN 0 / INFO 4（66 张表） | `_logs/b102_dbstate.log` |
| 静态扫描族 | `placeholderbg` 占位 0 / 豁免 0；`rusthyg` 395 文件（open 110 / qualified 50）；`iflet` 0 站；`dialect --gate` 无 FINDING；`sensitive_route_audit` 敏感写端点全部有自有档位；`e2e_assertion_scan --strict` 合计 0 处（面 15 文件，含 M94）；`e2e_flag_discipline` 93 个 `.mjs` 合规 | `_logs/b102_{placeholder,rusthyg,iflet,dialect,semroute,assertscan2,flagdisc}.log` |
| 文档族 | `docnum` 12 项一致 + 派生 1 组；`mdtable` 80 文件列数一致；`doc_heading` 无重号无悬空；`pcdisc` 28 个脚本；`n_claim` 未开工声明 0 处 | `_logs/b102_{docnum,mdtable,heading,pcdisc,nclaim}.log` |
| `vue-tsc --noEmit` | EXIT=0 | `_logs/b102_tsc.log` |

## 3. 未决事项

| 编号 | 事项 | 处置 |
|---|---|---|
| N-102-A | 本轮给 N-102-7 的历史慢语句登记了一条**日落豁免**（`until: 2026-10-27 23:59:59`）。下一轮窗口不再覆盖该行 ⇒ 条目会进"未命中"，**必须由退役通道删掉**，不得当永久白名单 | 下一批首轮 `--retire-stale` 处理 |
| N-102-B | 主套件的**非连续** `--feature` 组合仍建议用连续分段：F35 已能自愈会话身份，但其它模块是否也隐式依赖前序会话未经系统盘点（b101 只证明了 F35）（见 AGENTS 前言 ㊲"只修报错那一条"） | 观察项；若再现则按"每个模块自带前置"统一治理 |
| N-102-C | deep 注册表已到 **94 个模块**（M94 落地），而现行全量基线仍是 b100 的 **93 模块 / 1366✅ / 32 SKIP**。本轮 M94 只有增量证据（10/0），**不得把 93 的结论套到 94 上** | b110（下一个十的倍数轮）跑全量重生成 |
| N-102-D | `stepby-axum/logs/b102_*.log` 是临时证据文件，不入版本库 | 由 `.gitignore` 覆盖（logs/ 已忽略） |

## 4. 提交面闭环（树哈希 + 悬挂处置）

| 仓 | 提交 | 提交前 `git write-tree` = 提交后 `HEAD^{tree}` | 文件数 |
|---|---|---|---|
| stepby-axum | `09c3416` | `f6903849bd2ad1b61647d90d4bcc4ec96cde4e78`（逐字符相同） | 16（+848 / −352） |
| stepby-vue | `c46887c` | `0f35f3722ec659b14134d0fac00e53bfcb56ef6d`（逐字符相同） | 31（+1379 / −263） |
| 根仓 | `cc4c094` | `7a233bd937cfa55ec5a2558ff7a41a8812976f5a`（逐字符相同） | 9（含两个 gitlink） |

**lint-staged 一字未改**：`stepby-vue` 的 pre-commit 钩子（`eslint --fix` + `prettier --write`）
在提交时跑过 31 个文件，而提交前 `git write-tree` 与提交后 `HEAD^{tree}` 逐字符相同 ⇒
本批的"权威轮测的那棵树"就是"提交进去的那棵树"（b88 ㊲）。为做到这一步，收尾前已手跑
同一组钩子命令并重建嵌入产物，浏览器面五条判据全部跑在 `index-BJwxbFj9.js` 上。

钩子留下 1 枚 `git stash create` 备份 `bf374f7`：其 `^{tree}` 与 `HEAD^{tree}` 逐字符相同
（`0f35f372…`）且 `git diff --name-only bf374f7 HEAD` 为 0 文件 ⇒ 结构上未携带任何未提交
内容。处置：`git commit-tree` 以旧归档 tip `a6957b4` 与本枚为父生成 `b44777d`，
`refs/archive/lint-staged-backups` 前移，基线 `archived` 35 → **36 枚**（逐枚 `rev-list`
核对）并写入 `dispositions`；三仓 `dangling_audit.py` 复跑 **0 枚不可达**。
