# 质量批次 b172 台账（2026-11-08）

> 主题：**任务 ↔ 录制跨链缝合 + 同录制回放并发守卫**。
> 上一批（b171）给录制链路补了 UI 采集通道；本批处理两个批次体检留下的结构性断点：
> ① 任务页的 replay 任务行**跳不回录制**（跨链断点）；② 同一录制可被并发回放（重活闸
> 只限全局 2，不限"同一条"）。全部真实实现，无占位/mock。

## 1 立项依据（四维体检结论）

- **可靠性**：`POST /tool/recording/{id}/replay` 无同录制防重——双击/两用户同时回放
  同一条录制 ⇒ 目标 API 收到两轮同样的写操作、两条运行记录交错推进。全局重活闸
  （`resource_gate`，RecordingReplay 上限 2 + 429 退避）管"整机最多几个在跑"，
  不管"同一条不被重复执行"。
- **功能/方法**：`op_replay_run.task_id` 是唯一的结构化关联，但任务侧没有取数端点；
  任务名里的「回放：X」是文案不是数据，不能当查询键。
- **界面**：任务页 failed 行的 `resultMsg`（错误本身）与普通文本同色；replay 行
  无任何"回到来源"的出口（backup 行有「查看备份」先例）。
- **体验**：回放对话框失败时 `replayError` 被写成笼统的「回放请求失败」——409/429
  这类"要等一等或自行纠正"的具体原因被吞掉；导出文件名 `recording-7.sh` 是
  opaque 串。

## 2 后端（stepby-axum）

| 项 | 实现 |
|---|---|
| `ServiceError::conflict` / `AppError::conflict` | 新增 409 构造器（两侧 impl 对称；与 400 的分界写进 doc：400=请求不合法，409=请求合法但此刻执行会打架） |
| `find_running_run_of(recording_id, scope)` | repo 新查询：该录制当前 `running` 的回放。判据可信前提：孤儿 running 已由 b140 启动收敛兜底 |
| `find_run_by_task(task_id)` | repo 新查询：按任务行找回放（取 RunId 最大的一条）；与 `find_run` 同风格——不在 repo 层做租户过滤，服务层统一判 |
| `start()` 并发守卫 | 放在 **dry_run 分支之后**（预检只是字符串渲染，不占执行通道）、**create_task 之前**（守卫失败不留"任务行建了却没跑"的孤儿）；命中 ⇒ 409 双语消息点名 run #N。残余竞态（判据与落库非原子）如实写注释：跨 PG/MySQL/SQLite 无统一部分唯一索引可用，双击同刻穿透概率与代价极低，全局闸仍在兜底 |
| `replay_ref_by_task(task_id, scope)` | 服务新方法，可见性三关：① 任务行下真的挂过回放（404「该任务没有关联的回放记录」）；② run 在调用方租户内（跨租户一律 404，不回答"存在但你看不见"）；③ 录制本体可见（`purge_children` 两删之间的时间窗，宁可多拦一道） |
| `GET /system/task/{taskId}/replay-ref` | 新端点 + `ReplayRefVo`（只给 recordingId/recordingName/runId/runStatus 四字段——跨链端点做**指路**不是搬运，步骤明细仍由录制侧接口把关）；权限挂 `system:task:list`（能看见任务行的人就能拿引用），前端按钮另挂 `tool:recording:list` 纵深防御 |

- `middleware/permission.rs` 两处清单同步：权限映射表 + 测试级路由清单
  （`test_scanned_protected_routes_are_registered` 首跑红=结构性弱点被锁抓到，
  登记后 49/49 绿——这正是该锁存在的意义）。
- `cargo check` / `cargo clippy`（0 warning）/ `cargo test --lib` 2334 通过
  （唯一红为上述未登记锁，登记后复绿）。

## 3 前端（stepby-vue）

| 项 | 实现 |
|---|---|
| `api/system/task.ts` | `getTaskReplayRef(taskId)` + `TaskReplayRef` 类型（后端 VO 镜像） |
| 任务页「查看录制」 | replay 行 link 按钮（`VideoCamera`，逐行 loading 锁 `refLoadingId`）；成功 ⇒ `router.push('/tool/recording?recordingId=N')`；404 三种来路（run 未挂/跨租户/录制已删）由拦截器统一提示，catch 只保证拒绝不逸出全局——同一次失败不响两声 |
| 任务页 failed 红字 | `resultMsg` 列 scoped template：failed 行 `text-red-500`，与状态列 danger 标签同色，失败行与它的原因一眼连线 |
| 录制页深链落点 | onMounted 读 `route.query.recordingId`（数组形态取首元、非法值直接 return）⇒ `getRecording(id)` ⇒ `openDetail(row)`。**按 id 直拉不走列表分页**（目标可能在第 N 页，靠列表找会"看起来像不存在"）；落地即 `router.replace` 清 query（刷新/分享不反复弹抽屉）；404 降级如实（拦截器提示 + 保持正常列表，不假装打开了什么） |
| 回放失败保真 | `submitReplay` catch 改为 `(e as Error)?.message \|\| t('recording.replayRequestFailed')`——409「已有回放正在运行（运行 #N）」、429 闸满 Retry-After 留驻对话框内（与 b171 `stepEditError` 同款先例：拦截器弹一次，对话框留得住那份） |
| 导出文件名 | `slugifyFilename`（与后端 `sanitize_filename` 同语义：`\p{L}\p{N}` 保留、其余折叠 `-`、去首尾、截 60）⇒ `recording-{id}-{slug}.{ext}`；纯符号名回退旧形态 |

- i18n：zh-CN/en-US `task.btn.viewRecording` 各 +1 键。
- 单测：`detailDrawerFailure.test.ts` 补 `vue-router` **局部** mock（页面 import 链
  会拉起真实 `@/router` 的 `createRouter`，整体替换会把它一起抹掉——首跑实证）；
  录制 6 + 采集 22 例全绿、unhandled errors 清零。

## 4 E2E（main F158 ⑲⑳）

- **⑲ 并发守卫**：新建 R4（12 步 GET，把 running 窗口拉宽到可观测）→ 首发 replay →
  密集轮询观测 `running` → 第二发 ⇒ **断言 409 + 消息点名**（`/已有回放正在运行|
  already running/` 双形态防 locale 漂移）→ 等首发终态（不给级联删留在跑孤儿）。
- **⑳ 跨链**：任务页按 `回放：e2e-并发-{stamp}` 定位行 → 点「查看录制」→
  断言 URL 落 `/tool/recording` 且详情抽屉可见含录制名（深链直开，不等列表分页）。

## 5 门禁与验证（变化面）——执行记录

- **后端**：`cargo check` ✅ / `cargo clippy` ✅（首跑 1 条 needless_borrow：`&pick(...)`
  的多余借用，按建议去掉外层 `&` 后 0 warning）/ `cargo test --lib` **2334 通过**
  （唯一红 `test_scanned_protected_routes_are_registered`＝新路由未登记权限映射，
  结构性弱点被锁抓到——两处清单登记后 49/49 绿）。
- **前端单测**：录制族 6 例 + 采集 22 例全绿、unhandled errors 清零（首跑 6 个
  unhandled＝新深链的 `useRoute` 注入缺失，补 vue-router **局部** mock 后清零）。
- **E2E**：F158 定向 `--feature=158` 首跑 20/21（⑳ 红＝e2e 自身把任务页路由写成
  `/system/task`，实为 `/monitor/task`——feature 6/25293 行先例），修正复跑
  **21 判定全绿**：⑲ `sawRunning=true second=409 msg=该录制已有回放正在运行
  （运行 #45）… firstFinal=success`；⑳ `path=/tool/recording drawer=true`。
  后端日志窗口内无 ERROR/WARN；console 镜像 19 条 = 已知噪声 18 + 资源 404 1（⑰-d
  故意形状，已由网络通道对账）。
- **endpcov**：新端点是 GET，不在写路由域（202 条写路由同窗扫描逐条一致，重生基线
  仅 generatedAt 差异——按"纯时间戳差异回退"纪律 checkout，不制造噪声提交）。
- **actgate**：`--gate` 全站复跑 **PASS 354.7s**；对账口径 `463 动作 / 覆盖 462（99.8%）/
  backlog 42 / stateLocked 26` 与基线逐页**完全一致**——「查看录制」是数据相关行内
  动作（仅 replay 行渲染），与「查看备份」同款条件形态，扫描时点无 replay 行即不出现。
- **vuetsc**：首跑 **红**——我在任务页新增的 `handleViewRecording(scope.row)` 引入
  1 条 TS2345（`DefaultRow` ⇒ `SysTask`，基线内 2 条是既有债）。**修实现不抬基线**：
  `scope.row as SysTask` 收窄，复跑 PASS（502=基线，零新增）。该修复为纯编译期
  收窄（运行时零差异），重建嵌入产物保持"源码-产物"新鲜一致（入口
  `index-BMw0kC7d.js` → 重建后以服务入口为准）。
- **prettier / prettiersynth**：PASS（i18n 键插入首跑缺逗号被 prettier 抓到——
  python 注入逐字拼串不感知宿主文件风格，补逗号后清零）。
- **产物链**：源码改动 ⇒ build:embedded + sync:embedded ×2（actgate 跑前一次、
  vuetsc 修复后一次），后端按既定约定重启加载新二进制（`EMBEDDED_FRONTEND=true
  SSO_ENABLED=true cargo run`；首跑 build 撞旧进程锁 exe 的 os error 5，停旧进程
  PID 17024 → 重建 → 新进程就绪后服务入口哈希一致）。

## 6 剩余挂账

- N-167-A / N-169-A：维持（cargo 瞬态连续多轮未复现；类型欠债 502 属跨批工程）。
- **N-172-A** 新立：并发守卫的判据-落库间隙为咨询式防重（跨库无部分唯一索引），
  若未来回放量级上升可升级为"起点登记 + 唯一约束"双保险——当前量级不值得。

## 7 悬挂提交审计

lint-staged 两条备份（e800507 / 53f18e7）逐条回查后归档：

- **e800507**（decdd4b 提交时的备份）：**staged 面树哈希尺成立**——`git diff
  e800507 decdd4b -- src/` 空输出；整树差 2 files/119- 为当时尚未提交的
  tests/e2e（后由 f465a9a 落库），与 3563057（b171 feat 备份）同款尺；
- **53f18e7**（f465a9a 提交时的备份）：**整树树哈希尺成立**——diff 空输出；
- 归档链父辈 = 旧 ref（b185e82）+ 各自备份（**累积覆盖**，rev-list 覆盖
  archived 段 114 枚逐枚核对通过）；archived 112→114、dispositions 114→117；
- 复审：`✅ 无新增不可达提交`（其余为基线在册成员）。
