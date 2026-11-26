# 质量批次 b344（2026-11-26）— 出站闸同入口补线 + 会话边界主题标记 + 双 toast 守卫收紧

> 轮次定位：**变化面轮**（上一次全量 b337；b338–b344 均为变化面，全量留给 b347 前后）。
> 起点：根仓 `0e59273` / axum `4afb57c` / vue `4e3b2eb`，三仓干净、gitlink 一致、悬挂 `red=[]`、门禁 124。

## 〇、深审与裁决

三路只读深审（后端 / 前端 / 门禁脚本）共 9 条候选，主审逐条回码到 `file:line`：

| 路线 | 候选 | 裁决 |
|---|---|---|
| 后端 | 手动 `retry_logs` 可重发成功行 | **证伪**：`quality-batch-152` N-152-B 已裁决为既有显式能力，`claim_retry` 版本号 + b331 写闸收敛并发重复；仓储注释逐字记录该契约，不重复立案 |
| 后端 | 手动 `retry_logs` 未接 `msg:outbound` 闸 | **成立并落地**（下文 B1） |
| 前端 | 侧栏主题"用户显式选过"标记未随会话清理 | **成立并落地**（F1） |
| 前端 | 改密页 1500ms timer 是模块级共享 | **证伪**：`let logoutTimer` 位于 `<script setup>` 顶层，编译进每个实例，且 `onBeforeUnmount` 已清 |
| 前端 | 改密页 / 备份恢复页 catch 双 toast | **证伪**：两处已是 `DEV console` + `useRowActionGuard.onError` 只留痕 |
| 前端 | 调度日志 / 缓存概览 / createTable catch 双 toast | **成立并落地**（F2） |
| 门禁 | `callee => caller` 白名单无活性判据 | **证伪**：`tenant-audit.mjs` 的 `callSiteLivenessViolations` 已在 R10 双侧判活（b341 落地） |
| 门禁 | `iflet_ok_scan.py` 用 `latin-1` 读致假红 | **证伪**：`scan_crate` 实为 `read_text(encoding="utf-8", errors="replace")`，无解码异常 |
| 门禁 | `LIVE_DB_GATES` 指向不存在的 `db_up` | **证伪**：真实集合为 `{viewreach,dbstate,testdata,endpcov,operlog,tzaudit}`，且 `manifest_gaps` 对不存在的名字有硬断言 |

深审结论中路径失准 1 处（备份页实际在 `views/system/backup/`）、机制失准 3 处（上表后三条）——按 b321/b324/b339 纪律，候选必须逐字回码后才进裁决。

## 一、落地项

### B1（P2）手动重试批次绕过 `msg:outbound` 单闸

`POST /system/msg/log/retry/{ids}` 一次最多点名 100 条、逐条真实投递短信/邮件，是同一条不可回滚出站通道；但此前只有 `retryPending` 接了 `HeavyEntry::MsgOutbound`（`permits=1`），两个管理员对不同批次同时点重试即可各自并发投递，"整机同时只有一批出站重投"的契约从未成立。

**修法**：handler 在参数校验后、服务调用前 `try_enter(MsgOutbound)`，许可由 `_gate` 持至服务返回；接线登记表新增第二行（`src/handler/sys_msg_handler.rs` / `.retry_logs(ids,`），手册数字 21 文件 / 28 点 → 21 / 29（`doc_num_guard.py` 同步改自述）。

**顺带修掉守卫自身的假绿**：`heavy_entries_are_wired_into_handlers_before_their_work` 旧版用 `text.find(gate_needle)` 取**第一处**取闸，同文件第二条接线（`retryPending`）即便被删也会借第一处闸照常绿。改为按每个重活点取它前面**最近**的闸，并要求同一 `(文件, 闸)` 的消费位置严格递增 ⇒ 每条接线必须各有一把闸；登记表两行按源码先后排。

**测试侧**：三个打手动 retry 的集成用例中两个原本没持有 `MSG_OUTBOUND_TEST_LOCK`，并行会拿到产品闸的 429；补串行（闸是护栏，不放宽生产 permits），顶部注释同步改成"四条用例共闸"。

**同类横查（四维度）**：① 同一判据——全仓 `try_enter(` 调用点逐条看是否覆盖"会扇出真实外部副作用"的入口：`send` 单条出站不是重资源、`batchLogout` 已有 `BATCH_LOGOUT_CONCURRENCY` 有界并发（会话吊销非出站投递）、WebHook/告警/导出/回放已登记，只有手动 retry 漏网；② 同一入口——`retry_logs`/`retryPending` 两路均汇入 `retry_loaded_logs`，闸按 handler 入口双接线覆盖；③ 渲染分支——无；④ 共享工具——`resource_gate` 的 `ALL`/`permits`/`render_prometheus`/反查表全部随之核对，`ENTRY_COUNT=17` 不变、观测面不缺项。

### F1（P2）会话边界未清"侧栏主题显式选择"标记

`stepby_sidetheme_user_set` 是不带 uid 的全局键，`applyPlatformSideTheme()` 见到它就永久让位。`resetLayoutSettings()`（b333 建，接在 `clearLocalSession()`）只删 `layout-setting`、复位 store，却没删这个标记：账号 A 手选过主题后，账号 B 登进同一浏览器，平台刚下发的 `sys.index.sideTheme` 新缺省被无声忽略——"参数页可见可编辑的死旋钮"复辟。

**修法**：`sideTheme.ts` 增 `clearUserChosenSideTheme()`（走 `webStorage.removeItem` 单一通道），`resetLayoutSettings()` 调用；行为测试先 `setUserSideTheme` 置标记 → 复位 → 断言标记消失且 `applyPlatformSideTheme('theme-dark')` 重新生效。

**同类横查**：① 同一判据——会话绑定的"显式选择"标记还有 `stepby_fsd_user_set`，`resetUserPrefs()` b326 已清，逐个核对无第三处；② 同一入口——`clearLocalSession()` 是登出与跨页签 session-ended 的唯一出口，一条接线覆盖两条链；③ 渲染分支——侧栏 `Sidebar/index.vue` 只读 store.sideTheme，不读标记，无需改；④ 共享工具——`webStorage` 的 `getItem/setItem/removeItem` 调用方全部保持同一通道（不裸用 localStorage）。

### F2（P2/P3）三处 request 失败的 catch 再弹第二条提示 + 守卫刀口收紧

调度日志 `listJobLog`、缓存概览 `getCache`、代码生成 `createTable` 的 catch 都走 request 层——网络/业务码失败已由 `errorHub` 弹（含追踪号、聚合窗口），页面再 `modal.msgError(...)` 就是同一次失败两条措辞。前两处已有可见失败面（`loadError` 空态 / `chartError` 横幅），第三处对话框保持打开可改后重提，因此只保留 DEV 日志不会静默吞错。

**守卫升级**：`doubleToast.guard.test.ts` 旧刀口只认字面 `t('common.failed')`，`cache.tip.loadFailed` / `gen.createTable.msg.createFail` 这类同义不同键全部逃逸。改为 catch 块内**任意** `msgError(...)`/`message.error(...)`，白名单逐条带失败源理由（本地校验、裸 axios 分片链、本地 PDF 打印）。可证伪夹具改用非 `common.failed` 键。

**同类横查**：① 同一判据——全 src `.vue` 的 catch 块逐块枚举，命中 8 处：3 处修、5 处登记为合法例外（2 处裸 axios、1 处本地 action、1 处本地打印、1 处本地表单校验）；② 同一入口——`t('common.failed')` 旧守卫只扫一个键，本次扩到所有键并逐文件判定；③ 渲染分支——失败提示另有空态/横幅，逐个确认没有因删 toast 变成"什么都没发生"；④ 共享工具——`maskVueForScan` / `catchBodies` / `errorHub` 的其它调用点未改，白名单"语料迁走即红"仍生效。

## 二、证伪与不立项

| 候选 | 结论 | 证据 |
|---|---|---|
| 手动 retry 成功行 | 不立项（既有裁决） | `docs/optimization/quality-batch-152-2026-11-03.md` N-152-B；b129/b331 双重收敛 |
| 改密 timer 模块级共享 | 证伪 | `<script setup>` 顶层 = 每实例；`onBeforeUnmount` 已清 |
| 改密 / 备份恢复双 toast | 证伪 | `resetPwd.vue:130` / `backup/index.vue:305` 均为 DEV 留痕 |
| 门禁 callSites 无活性 | 证伪 | `tenant-audit.mjs:390` 双侧 `staleFnRef`，R10 在 1355 接线 |
| iflet 解码假红 | 证伪 | `iflet_ok_scan.py:270` `errors="replace"` |
| `db_up` 幽灵门禁 | 证伪 | `run-gates.py:1307` 真实集合；`manifest_gaps` ③ 有硬断言 |

## 三、验证断面（变化面轮）

- axum：`cargo fmt --check` 0 / `cargo test --lib heavy_entries_are_wired_into_handlers_before_their_work` 1/1 绿 / `cargo clippy --lib --tests -- -D warnings` 0 warning；消息模块集成用例 13/13 绿（含手动 retry 的三条与 retryPending 的四条，本机测试 Redis 在位，无 429 假失败）。变异（移除手动 retry 取闸）精确转红后还原（备份 `D:\tmp\b344_mutation`）。
- 手册数字：`python scripts/doc_num_guard.py` 代码/手册双 21 文件 / 29 点；`--selftest` 6 条双向 + 2 解析失败夹具绿。
- vue：变化面 vitest 4 文件 / 48 例绿（settings 32、doubleToast 守卫 5、cacheOverview 3、cachePages 8）；两次变异实证：`resetLayoutSettings` 去掉标记清理 → 新增用例红；`job/log.vue` 加回 msgError → 全仓守卫点名该文件红；均已还原。
- 悬挂：`python scripts/dangling_audit.py` 起点 `red=[]`；提交后若 lint-staged 留 WIP，按既有 `commit-tree` 归档 + 完整 sha disposition 流程处理。

## 四、经验

- ㊿ **同一条闸的多个接线点必须用"每个重活点各有一把闸"判据**：`text.find(gate)` 的首处匹配会让删除第二处取闸假绿——这与 b343「contains 判据在删一处变异下仍绿」是同一族。
- ㊹ **"显式选择"标记是会话态，不是账号偏好**：删了存档不删标记 = 平台旋钮对下一个人永久失效；与 `followSystemDark` 同判据。
- ㊺ **双 toast 守卫不能只认一个文案键**：同义不同键是零成本逃逸；判据要打在"行为"（catch 内调错误提示）而不是"某个字符串"。
- ㊻ **深审报告的机制描述仍不可直接采信**：本轮 9 条候选中 6 条证伪（3 条已修、3 条门禁机制失准），逐字回码是唯一裁决入口。

## 五、终态

axum `9bfb3f8` / vue `534de2a` / 根 `271e19c`（台账与悬挂基线补记见紧随其后的一笔）。三仓干净、gitlink 一致、`cargo fmt/clippy` 0、vue-tsc/eslint/prettier/eol 0、静态门禁 8/8、悬挂 `red=[]`（新 WIP `4f48d691c05218f68729f6baa91f22b8abbefd60` 已双父归档 `c090a999ea212891eb30ea9377feef01fe468744` 并登记完整 sha 证据）。
