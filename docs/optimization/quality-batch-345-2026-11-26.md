# 质量批次 b345（2026-11-26）— 出站闸收口 + 终态 CAS + 失败不关窗 + 守卫计数绑定

> 轮次定位：**变化面轮**（上一次全量 b337；b338–b345 均为变化面，全量留给 b347 前后）。
> 起点：根仓 `66db862` / axum `9bfb3f8` / vue `534de2a`，三仓干净、gitlink 一致、悬挂 `red=[]`。

## 〇、深审与裁决

三路只读深审（后端 / 前端 / 门禁），候选逐条回码到 `file:line`；门禁路后台任务结果丢失，已补跑一轮，结果并入本节。

| 路线 | 候选 | 裁决 |
|---|---|---|
| 后端 | 不可恢复行落终态用旧快照无条件全行 update | **成立并落地**（B2） |
| 主审自查 | WebHook 16 permits 投递闸只在两处派发取，测试发送/样例发送/失败重试绕闸 | **成立并落地**（B1） |
| 前端 | 个人中心改资料后权限/路由不刷新 | **证伪**：后端 `update_profile` 只写 nick/email/phone/sex，无权限缓存或系统通知副作用 |
| 前端 | 通知详情标记已读失败仍关窗 | **成立并落地**（F1） |
| 前端 | AI 面板 `onChatError` 双提示 | **证伪**：文件 `src/views/ai/panel/index.vue` 无该回调（深审路径与机制均失准），错误提示走本地 `errorMsg` 状态 |
| 主审自查 | b344 双 toast 白名单按文件整片豁免、数的是命中块数而非调用次数 | **成立并落地**（G1，预存问题当轮修） |
| 门禁 | 补跑深审：门禁 124 条、GATES 脚本路径、e2e 166 features、21/29 数字契约 | **查无缺陷**（逐项实跑/落盘核对，覆盖 `scripts/`、`.github/workflows/`、b342–b344 台账、AGENTS 数字契约） |
| 主审自查 | `test_webhook_event_enabled_chain` 清理阶段重复删除载体 hook | **成立并落地**（T1，预先存在的测试缺陷） |

继续印证 b321/b324/b339/b344 的纪律：深审报告给出路径失准 1 次、机制失准 2 次，未回码前一律不进裁决。

## 一、落地项

### B1（P2）WebHook 出站闸收敛到唯一构造点

AGENTS A.2 明载"WebHook 投递 16 permits（排队语义）"，但 `webhook_delivery_gate()` 只在 `dispatch_event` 与事件目录派发两处 `tokio::spawn` 前取；`test_connection`、事件样例发送、`retry_logs` 直接调 `deliver_body()`，完全绕闸——两个管理员同时重试两批即可各自并发打爆接收方。

**修法**：把取闸下沉到 `deliver_body()` 顶部，**在插入 `status='0'` 日志行之前**（闸关闭时若先落行再跳过，会留下 b272 同型的永久"进行中"死信）；删除派发侧两处重复取闸，四条链路共用一份上限。许可随整个投递（含写日志）持有，panic 时随任务栈自动归还。

**守卫** `every_webhook_outbound_takes_the_shared_delivery_gate`：生产码里 `let gate = webhook_delivery_gate();` 与 `acquire_owned().await` 各恰好 1 次，且取闸在日志插入锚点之前；花括号配对取体（b324 取体陷阱）。变异（移除中心取闸）→ "取闸点必须唯一 left:0 right:1" 红。

**同类横查（四维度）**：① 同一判据——全仓 `acquire_owned().await` / `webhook_delivery_gate()` 调用点逐条核，派发两处已删、其余无副本；② 同一入口——`deliver()` 包装层与 `deliver_body()` 是唯一出站构造点（源码注释逐字确认），手动测试/样例/重试/派发四路都经它；③ 渲染分支——无；④ 共享工具——`tokio::spawn` 豁免登记仍在，任务栈归还许可的注释同步改指向中心闸。

### B2（P2）消息终态落库加版本号 CAS

`terminate_unrecoverable_row()` 拿加载时的 `retry_count` 全行 `update`，两个调度实例各自读 `retry_count=N` 后互相覆盖，后写者的 `status='1'` 会盖掉另一路已经成功投递写回的 `status='0'`（收件人确实收到了，管理端显示永久失败），`retry_count` 也丢一次。

**修法**：仓储新增 `terminate_unrecoverable(log_id, expected, reason)`——`update_many` 同时过滤 `status='2'` 与加载时版本号（与 `claim_retry` 同构，NULL/0 视同 0），只让 CAS 赢家写终态；service 辅助函数返回 `bool`，孤儿行与坏快照行两处**只数赢家**，被并发推进的行由另一路负责，返回值不再虚报。

**守卫** `terminate_unrecoverable_uses_the_repository_cas`：辅助函数体必须走仓储 CAS、不得出现 `.update(`、expected 取加载快照、两个调用方都按 CAS 结果计数。变异（换回旧全行 update）→ "终态写入必须走仓储 CAS 方法" 红。

**同类横查（四维度）**：① 同一判据——`claim_retry` / `mark_pending_retry` / 新 CAS 三处状态谓词逐个对，终态 CAS 刻意带 `status='2'`，因手动显式重发走 `AbortBatch` 不调本方法；② 同一入口——`retry_loaded_logs` 两个 `FailRow` 分支（渠道缺失/坏快照）统一经同一 helper；③ 渲染分支——无；④ 共享工具——`update_many`/`Expr::col(...).if_null(0).add(1)` 与既有 CAS 同源，`SysMsgSendLogActiveModel` 在投递回写处仍正常使用。

### F1（P2）通知详情标记已读失败仍关窗

`handleDialogMarkRead` 无条件 `await handleMarkRead(row); detailVisible.value = false`，而 `handleMarkRead` 的 catch 吞掉失败（request 层 errorHub 已弹）⇒ API 失败时对话框照样消失，用户看不到仍为未读的那行，误以为已处理完。

**修法**：`handleMarkRead` 返回 `Promise<boolean>`（成功 true / 无 id 或失败 false），对话框只在 `ok` 为真时关窗。保留 `msgSuccess(t('common.success'))`——它是成功确认而非错误重复提示，与 errorHub 不冲突。

**守卫**：`noDoubleToast.guard.test.ts` 新增形状锁钉住 `if (ok) detailVisible.value = false`，并反向排除"await 后无条件关窗"，同时验证上游确有 true/false 两出口（防恒 true 洗绿）。变异（改回无条件关窗）→ 形状锁红。

**同类横查（四维度）**：① 同一判据——通知中心其余三个动作（批量/全部/铃铛 markRead）不关窗，无同族；② 同一入口——`handleDialogMarkRead` 是详情弹窗唯一标记按钮的处理器；③ 渲染分支——表格行标记与弹窗标记同走 `handleMarkRead`，修一处覆盖两处；④ 共享工具——`noticeStore.markRead` 的失败回滚与 errorHub 单通道未改。

### G1（P2，b344 残留当轮修）双 toast 白名单从"整片豁免"改为"精确调用数"

b344 把守卫扩到 catch 内任意错误提示，但白名单仍是 `rel in LOCAL_ONLY_ALLOW` 的整片豁免，且统计用的是"命中过的 catch 块数"——同一文件新增第二条错误提示、或同一 catch 里写两条，都仍假绿（与 b343 ㊼ contains 判据同族）。

**修法**：每条登记改带 `expected` 命中数（五处均为 1），判据改为 `countErrorCalls()` 数实际调用次数，必须**恰好**等于登记值；新增双向夹具（一个 catch 两条提示必须数成 2）与真实文件变异（在白名单文件加回一条 `msgError`）实证转红。

**同类横查（四维度）**：① 同一判据——全仓 `.vue` 的 catch 块重扫，8 处命中逐条判定（5 处合法例外各 1 次、3 处已修归零）；② 同一入口——`errorHub` 与 `modal.msgError` 的单通道纪律未变，白名单只登记"失败源不在拦截器面内"的文件；③ 渲染分支——无；④ 共享工具——`maskVueForScan`/`catchBodies` 复用不变，`countErrorCalls` 只新增计数维度。

### T1（测试缺陷）WebHook 事件链清理重复删除载体 hook

`test_webhook_event_enabled_chain` 先用 hookName 循环删除"停用测试载体"，随后又按 `carrier_id` 删同一行——第二次必 404，用例恒红（且掩盖"按名循环漏删"的真问题）。修法：清理只保留按名循环，删掉重复的按 id 删除；顺带验证该用例从红转绿。这是预先存在的测试缺陷，不涉及生产码。

## 二、证伪与不立项

| 候选 | 结论 | 证据 |
|---|---|---|
| 改资料后权限残留 | 证伪 | `sys_user_service.rs::update_profile` 仅 nick/email/phone/sex + update_by/time，无权限缓存/通知副作用 |
| AI `onChatError` 双提示 | 证伪 | 深审给的路径不存在；真实文件 `views/ai/panel/index.vue` 无该回调，错误进入本地 `errorMsg` |
| 通知中心成功 toast 是噪声 | 不立项 | `msgSuccess` 是成功确认，与 errorHub 错误通道不重叠；可见状态反馈与确认提示可共存 |

## 三、验证断面（变化面轮）

- axum：`cargo fmt --check` 0；`cargo clippy --lib --tests -- -D warnings` 0 warning；三把新形状锁 3/3 绿；消息集成 13/13、WebHook 集成 6/6 绿（测试 Redis 用空 `REDIS_PASSWORD` 与独立空目录启动，避开本机陈旧 RDB 的版本不兼容；这是环境处置，不涉及生产码）。
- 变异实证 4 次：删 WebHook 中心取闸 → "取闸点必须唯一 left:0" 红；换回旧全行 update → "终态写入必须走仓储 CAS" 红；通知对话框改回无条件关窗 → 形状锁红；白名单文件加回第二条 `msgError` → "调用次数必须与登记值相等 2≠1" 红。全部还原并复绿（备份 `D:\tmp\b345_mutation`）。
- vue：变化面 vitest 3 文件 / 30 例绿；`vue-tsc` 0、eslint 0、prettier 0。
- 门禁：静态子集 9/9 PASS（docdelta/docnum/eolcheck/pcdisc/nclaim/rusthyg 及 selftest）；三仓 eol 合规。
- 测试清理缺陷 T1 修复后 `test_webhook_event_enabled_chain` 单跑绿，整模块 6/6 绿。

## 四、经验

- ㊽ **出站闸要打在唯一构造点**：派发侧各自取闸时，任何新增调用方（测试发送/重试）都是默认绕闸的；下沉到 `deliver_body()` 并把"落日志行"排到取闸之后，才同时堵住并发上限与死信两个面。
- ㊾ **终态写入也要版本号**：不可回滚投递的结局不能被"另一路拿旧快照写终态"覆盖；计数只数 CAS 赢家，否则返回值会虚报处理数。
- ㊿ **白名单要计数绑定，不是整片豁免**：`rel in ALLOW` + 命中块数在"多写一条"变异下仍绿；逐文件 expected 次数 + 调用次数才是可证伪判据。
- ㊿+1 **失败分支的 UI 收尾必须由结果驱动**：catch 吞错后无条件关窗/跳转，会把失败伪装成完成；helper 返回 bool 是最小的结构性修正。

## 五、终态

axum `6dc1d75` / vue `d115634` / 根仓 `7489e33`（台账+gitlink）+ `b807ceb`（悬挂归档补记）。三仓干净、gitlink 一致、悬挂 `red=[]`；本笔为终态哈希回填。
