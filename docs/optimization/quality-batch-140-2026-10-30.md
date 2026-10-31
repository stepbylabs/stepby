# b140 质量批次 —— 请求层超时分档（长任务不再被 120 秒腰斩）、重资源入口补闸、"占闸必须早于任何 await" 做成守卫、表头排序点不出反方向与"UI 删除从未发生"（全量轮抓出）

> 轮次：**b140 全量轮**（每十轮一次的口径，见 AGENTS《测试门禁全景》轮次节奏）。
> 本轮跑 main / deep / a11y 三套全量 + 84 把门禁电池整跑，并在 §4 逐把写凭证。
> 时间：2026-10-30（UTC）。HEAD 起点：根仓 `b41f0ff` / axum `0fec63a` / vue `e525b21`（b139 收口轮）。

## §0 一句话

一条 120 秒的**全局**请求超时，罩着代码自己承认可以跑 300 秒的三类操作 ——
备份子进程被 `kill_on_drop` 腰斩在"灌 restore 灌到一半"，而紧随其后的 `lock_release` 因为
handler future 被丢弃而**永不执行**，恢复锁挂到 600 秒 TTL，期间所有恢复请求都被告知"另一个恢复正在进行"
（而并没有）。本轮把这一族"用户动作到结果之间少了一层"的缺陷按五个面收口：
超时分档 + 重资源入口补闸 + 群发离开请求路径 + 五处失败态与能力位混淆 + 七处"先 await 才占闸"的二次提交，
并把最后这一族**做成常驻守卫**（新判据 `busyGateOrder`），顺带把列表页失败态守卫的采集面从"按函数名"
改成"按事实"，让它多覆盖两个页面、少放过一类形状。

全量轮本身又抓出两条**只在整轮负载下成立**的真实缺陷，都不是"测试不稳"：
**① 表头点第二下没有反应**（§1.7 → §2.9 → §3.3）——列表页每次取数重挂载 `el-table`，而 EP 把排序状态
存在实例里，于是轮转起点每次被洗回 `default-sort`：同一列点 N 次，`isAsc` 一次都不变，
箭头还停在另一个方向。裁定与箭头各收成一条实现（`utils/sortDirection` + `composables/useSortArrow`），
15 个页面 + 组合子接线由新守卫 `sortWiring` 按事实派生判住，deep M84 的方向行**从软断言升为硬判据**。
**② M85 的"UI 删除"从未发生**（§3.4）——作用域锚写成整页不存在的 `.app-container`，
被"按可见文本找按钮"的 DOM 兜底洗成"已救回"，而清理段页面还在编辑模式，连兜底都找不到目标；
结论此前全靠 API 兜底撑起。这一条同时留下 N-140-I：套件里还有 **94 处**同型锚。
另外收掉一条"策略写在文件里但没有载体"：三仓 `.gitattributes` 都声明 `* text=auto eol=lf`，
**没有任何判据读它** ⇒ 根仓 16 个跟踪文件（其中 8 个是判据脚本本体）在工作树里漂成 CRLF 而 `git status`
一字不显；新增 `scripts/eol_discipline.py`（电池 82 → **84** 把），并把一次把治理文档
喂给 markdown 格式化器的事故（AGENTS 膨胀到 1,277,565 字符 / 70.3% 空格）做成 `docnum` 的
**空白膨胀诊断**——让下一次这类漂移点名真因，而不是报成"数字不一致"。

## §1 立项与取证（HEAD 断面）

### 1.1 传输层的 120 秒罩住了三个 300 秒的内部预算

| 事实             | HEAD 断面                                                                           | 出处                                                               |
| ---------------- | ----------------------------------------------------------------------------------- | ------------------------------------------------------------------ |
| 应用外层超时     | `REQUEST_TIMEOUT_SECS = 120`，`.timeout(…)` 挂在 router 最外层，**覆盖全部路由**    | `git show HEAD:src/router/mod.rs` 第 134 / 398 行                  |
| 备份与恢复子进程 | `BACKUP_TIMEOUT_SECS = 300`                                                         | `git show HEAD:src/service/sys_backup_service.rs` 第 37 行         |
| IP 库镜像下载    | 两处 `reqwest::Client::builder().timeout(Duration::from_secs(300))`（字面量，两份） | `git show HEAD:src/service/ip_location_service.rs` 第 439 / 487 行 |
| 恢复互斥锁 TTL   | `lock_acquire(restore_lock_key, 600)`，注释自陈"防卡死"                             | `git show HEAD:src/handler/sys_backup_handler.rs` 第 252 行        |
| 子进程终止方式   | `.kill_on_drop(true)`（三处）                                                       | `src/service/sys_backup_service.rs:477/1072/1127`                  |

**代码自己承认这些操作可以跑到 300 秒，而传输层在 120 秒就把 handler 的 future 丢弃了。** 后果两条，方向相反却同源：

1. `mysql < dump.sql` / `psql -f` 灌到一半被杀 ⇒ 库处于**部分恢复态**（恢复本来就是逐语句外部进程，没有事务回滚）；
2. handler future 被丢弃 ⇒ 其后那句 `lock_release(&lock_handle)`（HEAD 第 270 行）**永不执行**
   ⇒ 恢复锁泄漏到 600 秒，期间所有恢复请求一律 400，而运维读到的话是"另一个恢复正在进行"。

调大全局超时会让普通接口失去 Slowloris 防护；调小内部预算会让大库备份做不完。
所以落地形态是**分档**，不是"折中一个数"。

### 1.2 站内重资源入口的三个缺口（同一个语义两种严格度）

| 入口                                          | HEAD 断面                                             | 为什么算缺陷                                                                                |
| --------------------------------------------- | ----------------------------------------------------- | ------------------------------------------------------------------------------------------- |
| `GET /system/backup/download/{backupId}`      | 无任何并发上限（GB 级快照流式读盘）                   | 与 `backup:create`（有闸）争抢同一块磁盘，却不在同一个观测面上                              |
| `GET /system/report/board/source/{sourceKey}` | 无上限。前端一屏按白名单数据源 `Promise.all` **扇出** | 同一类聚合在报表预览侧早已进 `report:snapshot`（AGENTS ㉘：同一句纪律写两遍就有两个严格度） |
| `POST /system/dict/type/refreshCache`         | 无闸，而**参数侧** `refresh_cache` 有闸               | 两条链都是无上限 SCAN + 整批 DEL；字典刷新比参数刷新更频繁（每次字典增删改都触发）          |

### 1.3 公告邮件群发挂在"新增公告"的请求上

`sys_notice_service` 的创建路径写的是 `self.send_notice_email(…).await`：公告行**早已提交**，
一条按租户人数群发的 SMTP 批量投递却留在请求 future 里 —— 默认档 120 秒足以砍断它，
操作人看到失败而公告已存在，"再点一次"就造出重复公告 + 第二轮群发；被砍断那批也没有任何留痕能说明"发到第几封"。

### 1.4 趋势统计把整行读进内存

`sys_report_board_service::src_user_growth` 只需要 `create_time` 一列做按日计数，
而用的是未投影的 `SysUser::find()` ⇒ 每行都带 `password` 的 argon2 摘要与手机号/邮箱进内存。
同一口径的列投影在 `sys_notice_service::find_active_user_email_pairs`（b74 §一.16）早已存在 —— 又一处两个严格度。

### 1.5 前端五处"失败"被显示成"空态 / 能力位关闭 / 成功"

| 页面                                 | HEAD 断面                                           | 用户读到什么                                                       |
| ------------------------------------ | --------------------------------------------------- | ------------------------------------------------------------------ |
| `monitor/job/JobStatsPanel.vue`      | 后端 200 但载荷为 `null` 时直接交给 `v-if="stats"`  | 无限骨架屏（b133 规则②：空值不得冒充真实状态），且没有任何失败出口 |
| `flow/designer/index.vue`            | 列表取数失败与"没有流程"共用 `el-empty`             | 一次网络抖动 = "系统里没有任何流程定义"                            |
| `system/tenant/nav/index.vue`        | catch 把**任何**失败折算成 403「能力位未开启」      | 用户去提工单要求开启一个本来已经开启的功能                         |
| `system/user/profile/userAvatar.vue` | `getInfo()` fire-and-forget，其后无条件报"修改成功" | 提示说成功、屏幕还是旧头像                                         |
| `system/user/profile/patToken.vue`   | 轮换成功但响应缺明文时仍打开"一次性明文"弹窗        | 用户复制走两个空串，而旧 AK/SK 已在服务端失效                      |

`system/oauth/client/index.vue` 的密钥轮换另有第二条：`rotateLoading.value = row.ssoClientId` 写在
`await modal.confirm()` **之后**，与下面 §1.6 同一族。

### 1.6 七处"先 await 才占闸"的二次提交

`useRowActionGuard` 的注释早就把这条纪律写清楚了：`busy` 必须是**同步** Set，
"只靠响应式 `runningIds` 不行，它在 `await confirm()` 之后才置位，连点会弹出两个确认框"。
但**页面自己手写**的提交闸（`saving/submitting/creating/removing.value = true`）散落在各处，
而这一族的坏形状恰好是最直觉的写法：

```ts
async function handleSubmit() {
  if (!(await validateForm(formRef.value))) return; // ← 先等校验
  submitting.value = true; // ← 才占闸
  await save(form.value);
}
```

两次点击都停在 `await` 上、都还没占闸 ⇒ 两次校验都过 ⇒ **同一份数据提交两次**；
按钮上的 `:loading` 挡不住，因为第一次点击时那个标志还是 `false`。
HEAD 实测七处（`git show HEAD` 逐页读 `await` 与置位的先后）：
`system/tenant/nav`、`system/tenant`、`system/tenant/TenantDomainPanel`、`monitor/ip-location`、
`system/flow`、`report/designer`（新建大屏 + 删除大屏，两处）。

其中两处还叠着第二个洞：`system/tenant/index.vue::saveForm` 与 `TenantDomainPanel.vue::saveAdd`
写的是 `try { … } finally { … }` 而**没有 `catch`** —— 接口失败时拒绝直接逸出，
经 Vue 的错误处理链走到 ErrorBoundary 把整张表单卸载（b107 同一形状）。

### 1.7 表头点第二下没有反应：SKIP 棘轮把一条长期"没结论"的判据抓成了真实功能缺陷

M84 的「升降序方向切换」两行自 b73 起一直是**软断言**，失败时落 SKIP，凭证文案写着
"属点击/捕获竞态，改由下方单调性验收"。本批把它升成硬判定行之后，全量轮读到的不再是
"这条没有结论"而是"这条错了"——**棘轮的作用域恰好覆盖了这条长期无人判的判据**：

| 断面                                             | 实测读数                                                                                    |
| ------------------------------------------------ | ------------------------------------------------------------------------------------------- |
| deep 全量 `tests/e2e/_logs/b140_deep_full.log`   | `✅ 1407 / ❌ 0`，但 `跳过(SKIP): 35` > 基线 32 ⇒ **EXIT=1**（`.exit` = 1，耗时 2667.1s）    |
| 多出的 3 条                                      | 全部是 M84 方向行：登录日志·访问时间、登录日志·用户名称、操作日志·操作日期                  |
| 三条的凭证逐字同形                               | `desc=loginTime/ascending \| asc=loginTime/ascending` / `desc=userName/descending\|asc=…` / `desc=operTime/asc \| asc=operTime/asc` |

⇒ **两次点击下发同一个方向**，也就是"用户点不出反方向"。归因链做了两轮才落到产品身上：

1. **先怀疑判据**（⑭/㉖）：把点击后的等待从"响应"改成"请求"（新增 `waitForSortRequest`，
   `tests/e2e/deep-e2e.mjs:20338`）——独跑 M84 仍是 `✅ 13 / ❌ 3` ⇒ "捕获归因错"这一支**排除**。
   这一步的产物是 `/tmp/b140_deep_m84_fix.log`（23:21:58，三条红仍在）。
2. **再量事实**：一次性探针（`/tmp/b140_probe_m84.log`，同一份产物 `index-DNEe9Hd9.js`）在真浏览器里
   逐次点击打印三件事——`.el-table` 的组件实例 id **每次都换**（`同实例=false`）、
   `aria-sort` **恒为 `descending`**、已发请求的 `isAsc` **三连 `ascending`**。
   事实链由此闭合：列表页统一是 `<SkeletonTable v-if="loading">` + `<el-table v-else>`，
   **每次取数表格都重新挂载**；而 Element Plus 把排序状态存在表格实例里（`states.sort` / 列的 `order`），
   重挂载即退回 `default-sort` ⇒ `handleSortClick` 的 `toggleOrder()` 每次从同一起点轮转。
   屏幕上同时出现两个谎：**点不出反方向**，而箭头（`descending`）与数据（`ascending`）互相矛盾。

b73 轮 14 当时在 `logininfor` / `operlog` 各写了一段"把 `defaultSort` 回灌成 URL 里的排序"，
注释里那句"多半是点击轮转与请求捕获的竞态"是**错的归因**（已在 `deep-e2e.mjs:20462` 附近订正）。
那段回灌也只修住了"从分享链接进来再点"这一支：普通两次点击照样点不出反方向，
而且它会把 `defaultSort` 这个**回退值**改写成上一次的方向——清空排序之后箭头指向的不再是页面默认列。

## §2 落地

### 2.1 超时分档：`src/middleware/request_timeout.rs`（新）

- 默认档仍是 120s（普通接口不失 Slowloris 防护）；长任务档 **由内部预算派生**：
  `LONG_RUNNING_TIMEOUT_SECS = max(BACKUP_TIMEOUT_SECS, IP_DOWNLOAD_TIMEOUT_SECS) + 60`。
  余量 60s 的理由写在注释里：预算只覆盖"子进程/下载本体"，handler 在预算之外还要落库、清缓存、写审计。
- **关系由编译期钳住**，不是靠人记住：
  `const _: () = assert!(LONG_RUNNING_TIMEOUT_SECS > BACKUP_TIMEOUT_SECS)` 与 IP 侧同形各一条 ——
  任何人把某个内部预算调到 ≥ 长任务档，**构建即失败**，而不是等到某次真实恢复被腰斩。
- 长任务档路由模板集合 `LONG_RUNNING_ROUTES` 只有三条（`POST /system/backup`、
  `POST /system/backup/restore/{backupId}`、`POST /system/ipLocation/update`），并由形状锁
  `long_running_routes_are_registered_in_the_router` 逐条对账 `src/router/**` 的真实注册
  （模板写错一个字 = 该路由静默回到 120s 档 = 本批修的那个缺陷复活）。
- 刻意**不**登记的同类：`backup/download`、`backup/self-export`、归档下载 —— 流式出 body 时
  `next.run()` 的 future 只到响应头就绪为止，body 不在本层计时，把下载卷进来只会让档位失去意义。
- 未命中一律默认档（fail-closed 取更严的一侧），`path_matches_template` 逐段匹配且 `{x}` 必须
  匹配**非空**一段 —— 前缀匹配等于给 `/system/backup/restore/1/extra` 这种不存在的路径发放 360s 挂起窗口。
- `IP_DOWNLOAD_TIMEOUT_SECS` 抽成常量，两处 `300` 字面量收编（AGENTS ㉘）。
- 前端同步：`utils/timeouts.ts` 的 `LONG_RUNNING_TIMEOUT_SECS` 与后端同派生式，
  `api/monitor/ipLocation.ts` 的镜像更新请求改用 `LONG_TASK_TIMEOUT`（改造前 30s 就 abort，
  而后端仍在下载 —— 前端把"正常执行中"报成失败，用户重复点击会起第二份下载）。

**收口期三处（全部由这条链自己的单测跑出来，不是想出来的）**：

| #  | 事实（发现方式）                                                                                                                                     | 修法与判据                                                                                                                                             |
| -- | ---------------------------------------------------------------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------- |
| ①  | `trim_slashes` 原先**只剥模板侧**、回落写回原始路径串 ⇒ 尾斜杠请求（`/system/backup/restore/7/`）两侧段数不等、恒不命中 ⇒ 该请求静默拿默认 120s 档     | 两侧同一份归一；判据取**走真实函数**那一侧（见 ③）。**常量断言对这一支永远绿**——它比的是 `LONG_RUNNING_TIMEOUT_SECS` 与预算，不经过匹配函数             |
| ②  | `template_matching_shapes` 里 `assert!(!path_matches_template("/x/{id}", "/x/{id}"))` **这句期望本身是错的**：axum 的 `{id}` 是一个参数段，而 `{id}` 这三个字符本身就是一个合法段值（`GET /x/%7Bid%7D` 解码后正是它，未认证者也构造得出来）。判"带花括号就不算命中"看着像防呆，实际是**给一次真实存在的请求降档**——若那条路由恰在长档名单里，它会被砍在默认档上，正是本模块要防的事 | 断言**倒置**为 `assert!(…)` 并写明成因（`request_timeout.rs:254`）。⚠ 这条断言此前从未执行过：同一条用例里排在它**前面**的那句尾斜杠断言（`request_timeout.rs:244`）在旧的不对称归一下先 panic 了，所以"套件绿"从来没证明过这一支（前言 ⑥ 的反面：**一条走不到的断言等于没写**） |
| ③  | 两枚编译期断言只钉"长档 > 每一项预算"，钉不到"登记表 + 匹配函数串起来之后**实际**拿到的档位仍 > 它自己的预算"——① 那个缺陷恰好躲在这一层                | 第三枚余量下限 `assert!(TIMEOUT_SLACK_SECS >= 30)`（余量调到 0 ⇒ 预算用完那次仍被本层判超时）+ 新用例 `tier_relations_are_derived_not_remembered`：**真调用** `timeout_budget(&Method::POST, "/system/backup")` 与 `"/system/ipLocation/update"`，拿返回值与各自的服务层常量比 |

### 2.2 重资源入口补闸：13 → 15 个成员

| 新增/补齐 | 变体                                                  | permits   | 理由（写进 `permits()` 的注释）                                                                                |
| --------- | ----------------------------------------------------- | --------- | -------------------------------------------------------------------------------------------------------------- |
| 新增      | `HeavyEntry::BackupDownload` → `backup:download`      | 2         | GB 级快照**读盘带宽**，与 `backup:create`（CPU + 写盘）是两种资源，共用一桶会让"下载中"把"新建备份"挡在闸外    |
| 新增      | `HeavyEntry::BoardSourceData` → `report:board-source` | 8         | 一屏按白名单数据源扇出；下限由编译期不变式 `assert!(permits >= SOURCES.len())` 钳住 ⇒ 这道闸不会把首屏判成超载 |
| 补接线    | `cache:maintenance`（既有闸）                         | 2（不变） | 字典侧 `refreshCache` 接进同一条闸，与参数侧同严格度                                                           |

`ENTRY_COUNT` 同时成为 `SLOTS` / `ADMITTED` / `REJECTED` 三张表的**唯一长度事实源**
（`[const { OnceLock::new() }; ENTRY_COUNT]`）—— 改造前四处各写一遍长度，
扩员时少改一处就是"标签与数组错位"（`gate()` 与两张计数表同理由写在注释里）。
接线反查表现 **26 行 / 20 个文件 / 15 个 label**，由 `heavy_entries_are_wired_into_handlers_before_their_work`
逐行反查并断言"label 去重后 ⊆ `ALL`、`ALL` ⊆ label 集合"两个方向。

### 2.3 公告邮件群发离开请求路径

- 渲染（主题/正文/兜底文案，取 `crate::tr!` 的请求 locale）留在请求作用域；
  收件人枚举、偏好过滤与 SMTP 交给 `common::background::spawn_tracked("notice_email_dispatch", …)`
  （AGENTS B.6：超时 + panic 隔离 + 结局留痕 + `bg:` 指标）。
- 预算 `NOTICE_EMAIL_BUDGET = 30min` 是**止损**不是耗时预估，取值由一条容量式给出：
  最坏情况（每封都打满 `MAIL_SEND_TIMEOUT` = 10s）下 `30×60 / 10 × 5 = 900` 封。
- 该关系由 `const _: () = assert!(容量 >= 500)` **编译期**钳住；并发度 `MAIL_BATCH_CONCURRENCY = 5`
  从 `mailer_service` 的 `buffer_unordered(5)` 字面量提升为公有常量 —— 它是那条容量式的输入，不再是纯实现细节。
- **收件人上限刻意不设**：上限意味着有人收不到公告邮件，那是把功能砍掉而不是加护栏（AGENTS 项目定位）。
  超出容量的表现是 `bg:notice_email_dispatch{outcome="timeout"}` 那条 WARN，而不是静默少发。

### 2.4 敏感列投影

`src_user_growth` 改 `select_only().column(UserColumn::CreateTime)` + `into_tuple()`：
凭据摘要没有任何理由出现在一条趋势查询的内存里（同一条链路将来加日志或序列化就是凭据外泄面）。

**同一族在补面当天又露出三处**（§3.5）——把锁的接收者从字面 `sys_user::Entity::find()` 改成
"由导入行派生"之后，真实树当场报出三条**一直在跑**的未投影整行读，全部按根修：

| 断面                                       | 原形状与结局                                                                                     | 修法                                                                                     |
| ------------------------------------------ | ------------------------------------------------------------------------------------------------ | ---------------------------------------------------------------------------------------- |
| `sys_dept_service::remove` 事务内第 3 步   | `find_many_conn(txn, SysUser::find()…)` 取**整行**再 `.len()`——只为回答"这个部门还有没有人"        | 存在性下推 SQL：新增 `RepositoryBase::count_conn`，三处相邻的"数行"检查（子部门/角色/用户）同时并轨 |
| `sys_tenant_service` 全量吊销的 legacy 映射 | `SysUser::find().filter(UserId.is_in(…)).all(db)` 读整行，只用 `user_id` 与 `tenant_id` 两列        | `select_only().column(UserId).column(TenantId).into_tuple::<(i64, i64)>()`                |
| `sys_report_service::snapshot_user`        | 与 §2.4 主段**同一条趋势**的第二副样子：读整行只为把 `create_time` 按天分桶                        | 同上投影；NULL 分支从内存 `if let Some` 下推成 `CreateTime.is_not_null()`，语义逐条等价    |

`snapshot_user` 这一条值得单独记：**b74 修了看板那条 source，快照这条同口径链路没人知道它也在读整行**——
因为锁的采集面看不见别名（§3.5）。"修一处不是修一类"在本批第二次成立（第一次是 b88 的 `ListEmpty`）。

### 2.5 分片放弃路径的失效留痕

`chunk_abort` 的 `let _ = store.del(…).await` 改为 `if let Err(e) = … { tracing::warn!(…) }`：
方向取 WARN 不取 500 —— 放弃动作的主要意图（不再占用暂存分片）已达成，报成失败会让人以为还得再点一次；
**键名不进日志**（可能含会话标识，C.9）。这是 b90 §4 那条"判据不是这算不算错误，而是失败之后谁能看见什么"的第三面。

### 2.6 前端：五处失败态 / 能力位（§1.4 逐条）

- `JobStatsPanel`：`loadError` + `el-alert type="error"` 失败出口，**后端 200 但载荷为 `null` 同样算"没读到"**；
- `flow/designer`：`#empty` 槽接 `ListEmpty`（`:load-error` + `@retry`），与 b105 的 `ListEmpty` 分形同源；
- `tenant/nav`：新增单一实现 `utils/requestError.ts::httpStatusOf(err)`，**只有 403 才叫能力位关闭**；
  其余失败落 `loadFailed`（红色 alert）/ `tenantOptionsFailed`，且未就绪时 `submitForm` 有闸（b133 规则①）；
  取不到状态一律记 **0**（"无法证明是哪一类失败"），不得回落 200 或 500；
- `userAvatar`：提示由 `getInfo()` 的结果驱动；服务端已存新头像而刷新失败时说的是
  "已上传、没能刷新"（报失败会诱导重复上传，报成功会和界面矛盾）；
- `patToken`：明文缺失时**不得**打开"一次性明文"弹窗，改报 `pat.rotateFailed`
  （「服务端未返回新的 AK/SK，旧密钥已失效，请重新开通后再配置」）；
- `oauth/client`：密钥轮换迁进 `useRowActionGuard` 的同步互斥（`runningIds` 在 `await confirm()` **之前**置位），
  并按 `httpStatusOf` 分「能力位关闭 / 失败」两档。

### 2.7 前端：七处占闸顺序 + 两处缺失的 catch

七处统一改成"占闸是函数体第一件事，校验/确认/取数全部排在它之后的 `try` 里"；
`system/tenant/index.vue::saveForm` 与 `TenantDomainPanel.vue::saveAdd` 补上原本缺失的 `catch`
（提示由拦截器统一给，页面侧的职责是不让拒绝逸出 + 回滚本地乐观状态；DEV 侧保留 `console.error` 定位）。

同族的另两处顺带收口：

- `system/config` 与 `system/dict` 的「刷新缓存」：原先①无在途状态（连点各发一次无上限 SCAN，第二次撞 429）
  ②`invalidateConfigCache()` 排在请求**之前**（请求失败时前端缓存已清、后端一字未动）——
  现走 `useRowActionGuard`，失效动作挪进成功分支；
- `composables/useTreeTableSort.ts`：保存失败的 `.catch(() => {})` 只吞拒绝，
  而 `el-input-number` 是 v-model 直写 `row.orderNum` ⇒ 失败后表格显示的是**没存上的**新顺序。
  现按实测值回滚（AGENTS ㊶④），并刻意**不再补一条 toast**（拦截器已提示，同一次失败只许一条，b125 ⑤）。

### 2.8 立项第一问（多租户与权限）

- **权限**：本轮**没有新增路由、没有新增 perm 键**。三条闸全部落在既有受保护路由的 handler 首行
  （auth + permission + oper_log 之后、真实工作之前），`PERM_ROUTE_TABLE` / `PROTECTED_ROUTES` 无变化；
  `report:board-source` 走的是 `report-board` 既有读权限面，`backup:download` 沿用 b139 的平台专属收口。
- **多租户**：补闸只改并发上限，**不改读侧谓词** —— 看板取数的 `tenant_scope` 仍在 service 内
  （`resolve_source(…, operator.tenant_id())`），字典/参数缓存维护是键空间操作（按既有 `dict:*` 前缀口径）。
  公告邮件那条是本轮唯一"把读侧移出请求"的改动，也是最需要看的一条：
  **`operator_tid` 必须在 `spawn_tracked` 之前捕获并作为实参传入 `deliver_notice_emails(host, tenant_id, mail)`**，
  因为后台任务里没有 `RequestParts`，"从上下文重新推断租户"在这一族等于跨租户；
  收件人枚举侧 `find_active_user_email_pairs` 的过滤仍是 `Status/DelFlag/Email` + `tenant_scope(tenant_id)`
  （`src/service/sys_notice_service.rs:608-613`），与改造前逐字同集合。
- **派生记录的成立前提**：`src_user_growth` 的列投影把"整行读进内存"缩到 `create_time` 一列，
  按日计数的口径（`del_flag != '2'` + `create_time >= begin` + 租户谓词）**一字未改**，
  因此趋势数字与 dashboard / 报表快照的同口径关系不受影响（这是"投影改动"最容易破坏的隐式契约）。

### 2.9 表头排序：裁定与箭头各收成一条实现

- **`src/utils/sortDirection.ts`（新，纯函数、零 Vue 依赖）**：`resolveSortChange` 把裁定权从
  EP 实例状态交回页面事实（页面当前真正下发的 `orderByColumn` / `isAsc`），四条规则只做必要的事
  ——①取消排序 ⇒ 清空两参数（后端回退默认排序）；②换列 ⇒ 照 EP 给的方向；
  ③**同列且 EP 给的方向与当前参数相同** ⇒ 取反（这一支正是重挂载洗状态那一型）；④其余照给。
  `normalizeSortOrder` 同时认 `ascending|asc` 两种风格（两种风格本批都在仓内真实存在，
  只认一种会让规则 ③ 在 URL 恢复后结构性失效）；`applySortChange` 负责写参数并按风格转换。
- **`src/composables/useSortArrow.ts`（新）**：箭头值**由下发参数派生**而不是绑常量，
  `fallback` 取**函数**——页面的"默认按时间倒序"会被 `resetQuery` 改写，传值就是把一次性快照当事实。
  派生同时覆盖 URL 恢复、翻页保留、重置清空三种来源，因此 logininfor / operlog 的两段手工回灌**删除**。
- **接线 15 个页面**（`git grep -l '@sort-change="' src` 的全部，逐页由守卫反查，见 §3.3）：
  12 页手写的 `handleSortChange` 改调 `applySortChange`，其中 `monitor/operlog`、
  `monitor/logininfor/MyLoginPanel` 用 `'short'` 风格（存量参数是 `asc|desc`）；
  `useCrudTable` 的组合子处理器收进 `applySortChange`，`monitor/alert`、`system/auditChange`、
  `system/notice` 三页只派生箭头（处理器来自组合子）；15 页的 `:default-sort` 一律改绑 `sortArrow`。
  组合子页中 `monitor/alert` 与 `system/auditChange` 此前绑的是**静态** `defaultSort`
  （两页，重挂载后同样会与数据矛盾），本轮一并改派生；
  HEAD 断面实测 **7 页根本没有** `:default-sort`（`monitor/frontendError`、
  `monitor/logininfor/MyLoginPanel`、`system/notice`、`system/role`、`system/task`、`system/user`、
  `system/webHook/EventCatalogSection`，`git show HEAD:<file> | grep -c ':default-sort'` 逐页为 0），
  于是"重挂载后箭头消失、用户看不见当前方向"这一支同时闭合——这条不是顺手加装饰，
  而是守卫 L2 的第二条腿（缺绑定即红，见 §3.3）。
- **立项第一问**：本项**只在前端展示层裁定方向**——无新路由、无新 perm 键、不改任何读侧谓词；
  `orderByColumn` 仍经后端 `PageDomain::is_valid_order_by_column`
  （`stepby-axum/src/common/page.rs:107`）按标识符形状校验，非法即整条排序参数丢弃并回落默认排序，
  因此"可排序列"的集合与租户边界一字未动。



## §3 判据侧落地（新增一把守卫、改写一把采集面、给两条腿各配一支变异）

> 三节同一条取向：**判据的红必须是产品事实，判据自己的洞必须点名到行**。因此每一节都带
> “摘掉它必须红”的盘上变异，也带“判据第一次红在自己身上”的记录（§3.2 的面口径、§3.3 的 `functionBody`
> 与行尾折叠），而不是只写结论。

### 3.1 新守卫：`src/utils/busyGateOrder.guard.test.ts`（"占闸必须早于任何 await"）

判据形状**按事实派生**，不维护文件清单、不认函数名：

1. **闸位来自模板**：`:loading="IDENT"` / `:disabled="IDENT"` / `v-loading="IDENT"` 的**裸标识符**绑定
   —— 那才是"用户看得见的那个闸"；成员路径（`runningIds.includes(row.id)`）不进面，那一路由
   `useRowActionGuard` 自己保证同步占位；
2. **占闸点来自脚本**：同一文件里 `IDENT.value = true` 的写入，且**必须落在检测到的函数体内**；
3. **违规 ⇔ 在该写入的任一 enclosing 函数体内，写入之前出现过 `await`**。
   取"任一层"而不是"最内层"：`async () => (flag.value = true)` 这个回调由一个已经 `await` 过的处理器
   发起时，点击路径上照样先等了 —— 那一层才是事实。

四条腿：① 真实树 0 违规；② 体量自证（`src` 201 个 `.vue` ≥ 180、有函数内占闸点的页面 54 个 ≥ 40）

- **掩码长度等长不变式**逐文件断言（判据的下标直接切原文，靠的就是这条契约）；③ 合成双向
  （late / nested 必抓；first / release / owned / member / nestedClean / staticTable / noAwait / deadFlag 不误报）；
  ④ 差异法活性：对**每个**受约束页面把 `await tick();` 插到占闸语句之前，该页必须转为违规。

两条自曝（都是判据自己的洞，不是产品的）：

- 占闸点第一版按"任意 `.value =` 写入"取，把 `multiple.value = !selection.length` 这类**选中态**布尔量
  当成在途闸 ⇒ 面被灌到 85 个页面、活性探针 32 个"逃过"。收成 `= true` + 必须在函数体内 ⇒ 54 个 / 逃过 0。
- 活性探针第一版把 `await tick();` 插在**行首**，单行函数（`async function f() { x.value = true }`）
  因此把 await 落到函数体之外 ⇒ 32 个页面"插了也不报"。改插在**语句起点**（掩码与原文等长才切得准）。

盘上变异（两支各只红自己那条腿）：

| 变异                                                                                                                  | 结果                                                                                                                                       |
| --------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------ |
| A：`views/system/tenant/nav/index.vue` 改回 HEAD 的真实缺陷形状（`await validateForm` 在 `saving.value = true` 之前） | **只红 ①**，违规 1 处并点名 `src/views/system/tenant/nav/index.vue: saving.value = true 之前已经 await（函数体起于第 358 行）`；②③④ 照常绿 |
| B：判据侧把位置比较 `script.slice(r.start, at)` 改成整个函数体 `slice(r.start, r.end)`                                | **红 ① 与 ③**（真实树 45 处误报 + `first.vue`「先占闸不得误报」断言转红），证明"位置"这一维是承重的                                        |

⚠ 变异 A 的第一次尝试**没有红**：我当时把占闸移到 `try` 块内部，而 `await validateForm` 仍排在它之后 ——
那是"占闸更早"的合规形状，不是缺陷形状。**判据没红时先怀疑变异，再怀疑判据**（前言 ㉖），
第二次改成 HEAD 的真实两行序才红。

### 3.2 改写：`listEmptyLoadError` 的失败出口判据（采集面按事实、严格度取最严）

- 采集面从"`getList` 命名 + await 过 API"改为**两条事实**：页面渲染 `el-table`、且**行集来自请求结果**
  （`rowsFedFromRequest`：`X.value = await …` / `X.value = <await 结果标识符>.…` / `.then` 体内赋值 /
  裸 `:data="X"` 的 `X` 在脚本里被赋过值或作为裸实参传给骨架）。19 个自取数列表页进面、17 个受约束。
- 失败出口认两条腿，任一成立即合规：`ListEmpty`/`list-empty` 的 `:load-error` 绑定被脚本驱动；
  或 `el-alert` 的 `v-if` 被脚本驱动**且**（`type="error"` 或文案含 `common.loadFailed` / `common.staleDataHintAt`）。
  `isDrivenFromScript` **刻意排除声明**（`const failed = ref(false)` 不算"驱动"），否则一个从不赋值的死标志
  会被当成已接线。
- 两条前置条件不成立的页面**按实登记在判据代码里**（不是豁免）：
  `tool/gen/createTable.vue`（建表弹窗的行由用户逐条录入，页面唯一的 `await` 是提交而不是取数）、
  `tool/http-debugger/index.vue`（`:data="headers"` 是本地解析结果）。
  给它们装失败态就是为不会发生的形状编理由（前言 ⑯(c)）。
- 新增 ⑩ **文件级差异法活性**：对每个受约束页面调 `stripFailureOutlets`（只动模板：`list-empty`→`el-empty`、
  `ListEmpty`→`ElEmpty`、失败文案→`common.empty`、`type="error"`→`type="info"`、
  `:type="…"`→`:type="'info'"`、catch 标志名整体替换），摘掉两条出口后该页必须转为违规。本轮 **17/17 全部转为违规**。
- 三条新增反证夹具（各自挡一种退化）：`skeletonWired` / `skeletonInvisible`（同名配对看不见骨架回写，
  但失败出口腿必须认它；失败态没上模板必须被抓）、`deadFlag`（死出口不得算接线）、
  `warningUnrelated`（**"页面上有 alert" ≠ "失败有出口"** —— `type="warning"` + 与失败无关的待办计数提醒，
  正是流程页那一形状；把它认成出口等于允许任何常驻提醒顶掉失败态）。
- 盘上变异三支，各只红自己那条：
  · 产品侧（`stripFailureOutlets` 的手工版）→ 只红 ⑦ 真实树；
  · 判据侧 `isDrivenFromScript` 去掉声明排除 → 只红 ⑧ 的「死出口不得算接线」；
  · 判据侧把 el-alert 的两个内容检查放宽成"绑了就算出口" → 红 ⑧ 的「warning 档 + 与失败无关的文案不得被算作失败出口」
  **且** ⑩ 当场报「17 个受约束页面，摘掉出口后仍不报 = 9」（`ai/panel`、`flow/designer`、`monitor/health`、
  `monitor/logininfor/MyLoginPanel`、`monitor/observability` 等）—— 同一放宽在两条腿上分别露馅。

### 3.3 表头排序：三条判据 + 两支"各自单独都能修好"的实测归因

| 载体                                                       | 条数                        | 判的事                                                                                                                                                     |
| ---------------------------------------------------------- | --------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `src/utils/sortDirection.test.ts`                          | 8                           | 四条规则各一条 + `normalizeSortOrder` 的双风格与"取不到不是有方向" + **⑥ 三连点在修前形状一次不变 / 修后必须交替** + ⑦ 两种参数风格与"清空"结局 + ⑧ 无参数时不得翻转 |
| `src/composables/useSortArrow.test.ts`                     | 6                           | 箭头由参数派生（两种风格）、参数变化跟随、半截事实（只有列名没有方向）必须回退、`fallback` 取函数、reactive 对象入参、非字符串列名不得当成列名             |
| `src/utils/sortWiring.guard.test.ts`                       | 4                           | ① 面由事实派生（`@sort-change="` 的表格开标签）+ 15 页 must-hit 正控；② 真实树 0 违规；③ 六类缺陷形状必抓 / 五类合规写法不误报；④ 差异法活性            |
| deep M84（`tests/e2e/deep-e2e.mjs:20474`）                 | 3 行由软断言升为硬判定      | 两次真实点击的**请求**方向必须相反（登录日志两列 + 操作日志一列，两种 `isAsc` 风格各覆盖一页）                                                            |

**M84 的两处判据改动**（都是判据自己的洞，不是放宽）：

1. 等待从"响应"改成"请求"（新增 `waitForSortRequest`，`tests/e2e/deep-e2e.mjs:20338`）。
   旧写法按 `response` 匹配，两次点击的响应可能互相顶位 ⇒ 同一方向被读成"捕获竞态"。
   换成按请求捕获之后，"同向"只剩一种解释：产品真的没切换 ⇒ 于是把 `recordSoft` 升成 `record`。
2. 原注释里那句"多半是点击轮转与请求捕获的竞态"是**错的归因**，就地订正为实测事实
   （探针量到 `.el-table` 实例每次点击都换 + `aria-sort` 恒 `descending` + `isAsc` 三连 `ascending`）。

**两条腿各自单独都能修好"点不出反方向"**——这一条不是推理，是两次盘上变异的读数：

| 变异 | 落法                                                             | 浏览器面（deep M84 独跑）                                                                 | 单元面                                     |
| ---- | ---------------------------------------------------------------- | ----------------------------------------------------------------------------------------- | ------------------------------------------ |
| D    | 摘掉规则 3（同列同向取反），**保留**箭头派生                     | `✅ 16 / ❌ 0`（入口 `index-DnIl-4AE.js`）⇒ 箭头派生一支就能让 EP 的轮转基线跟上事实      | `sortDirection` ④⑥⑦ 三条同时红，守卫 4 条绿 |
| E    | `logininfor` 的 `:default-sort` 退回静态常量，**保留**规则 3     | `✅ 16 / ❌ 0`，且 `第1次 ascending / 第2次 descending` + 单调性两轮真的不同              | —（产品形状由守卫 L2 判，见下）            |

⇒ 结论必须按实写：**方向切换不是"只有规则 3 才修得好"**，箭头派生一支也够；而箭头不说谎只有 L2 能保证
（E 那一轮屏幕上的箭头是静态常量的方向，数据却是另一个方向）。因此两支都留着，但**分工不同**：
L1 的规则 3 在 L2 在位时对当前 15 页**没有浏览器可及的触发路径**（D 实测），它唯一的载体是单测 ④/⑥——
这条按实登记为 **N-140-H**，不写成"已被浏览器面覆盖"。

**盘上变异与活性（三支各红自己那条腿）**：

| 变异 | 落法                                                                       | 实测结局                                                                                                     |
| ---- | -------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------ |
| A    | `monitor/logininfor/index.vue` 的处理器退回 HEAD 的裸赋值                  | 守卫 **②** 红并逐字点名该文件"函数体内未调用 applySortChange"，①③④ 绿（改前的 ④ 曾因记死下限 12 一起红，见下） |
| C    | 判据侧把 L2 的派生校验摘掉（`if (false)`）                                 | **③** 红（`synth/constant.vue` 期望的派生腿消息缺失）+ **④** 红并点名 `monitor/alert/index.vue`；① ② 绿      |
| D    | 见上                                                                       | 单元 3 条红、浏览器绿 ⇒ **两条载体判的是两件事**                                                              |

**两条判据自身的洞，都是盘上抓出来的**：

- **函数体定界**：`handlerBody` 第一版复用 `listPageSurface.functionBody`，而排序处理器的形参带
  对象类型注解 —— `function handleSortChange(column: { prop: string | null; order: string | null })`
  里**第一个花括号是参数类型**，于是 12 个页面全部误报"未调用 applySortChange"。
  修法是先按括号深度跳过形参列表再取块体，并补"箭头表达式体"两支夹具（合规一支 + 缺陷一支）钉住第二定界路径。
- **活性下限不得记 HEAD 的文件数**：④ 原先写 `handlerBroken >= 12`，变异 A 让产品少一处调用点时
  它跟着红并报"expected 11 to be greater than or equal to 12"——那是**把产品的改动读成探针的问题**。
  现改成"面上有调用点的全部都得摘、每一支都必须被抓且红的必须是自己那条腿"，下限只问"有没有空跑"。
- **批量编辑脚本的行尾副作用**（本批工具链自曝，不是产品缺陷但代价真实）：用 python
  `read_text` / `write_text` 批量改 15 个页面时，Windows 写侧把 `\n` 折叠成 `\r\n`，
  **19 个文件**因此变成 CRLF（`.prettierrc` 是 `endOfLine:"auto"`，只跟随现状、不会替你转换；
  pre-commit 钩子同样不会）。后果不是格式问题而是**判据红在自己的输入上**：
  `src/api/tool/gen.test.ts` 用 `'\n}\n'` 定界函数体，CRLF 下 `indexOf` 取 -1 ⇒ 函数体被切成两个字符
  ⇒ `expected 0 to be greater than or equal to 2`，与 b139 那条判据毫无关系。
  处置两步：19 个文件归一 LF；读侧折叠 CRLF（`gen.test.ts` 的 `readSrc` 与新守卫的 `surfaceFiles`），
  理由写在代码里。这是 ⑰"陈旧性只能判语义，不能判字节"在**行尾**这一面上的断面——
  纪律形态：**批量改文件的脚本必须保持行尾**，判据读源码必须先折叠行尾。

### 3.4 M85 的"UI 删除"从未发生：一条按文本兜底的救援通道把写错的作用域锚洗成"已救回"

收口期读权威轮的点击落地数据集（`tests/e2e/screenshots/deep-e2e-clickfails.json`，
发现轮断面 `2026-10-30 22:33:14 → 23:17:47Z`）时抓到的第二条真实缺陷，**与排序无关、由同一轮的面板顺带掀开**：

| 断面                     | 实测读数                                                                                                                                    |
| ------------------------ | ------------------------------------------------------------------------------------------------------------------------------------------- |
| `totals`                 | 失败 **9** / 未救回 **3** / 形状 **3** —— 而 b120 断面是 9 / **1** / 3，**同一份选择器、不同结局**                                            |
| 三条未救回的形状          | `deep\|M81\|…取 消`（已在册）+ `deep\|M85\|click\|.app-container button:has-text("新增") >> nth=N` + 同型 `"搜索"`                            |
| M85 的 8 条失败           | `新增` 2 条 + `搜索` 6 条，其中 **6 条带 `landedByFallback: true`**、尾部清理那 **2 条连这个字段都没有**                                       |
| M85 的结论               | `✅ 13 / ❌ 0`，而"清理: 版本行全删"的凭证是 `API删v1=200; API兜底删v2=200; 剩余=0` —— **注释里承诺的 `UI删v2` 一个字符都没出现**              |

归因分两层，两层都得改：

1. **作用域锚写错**：M85 打 `/system/flowDefinition`，该路由的组件是 `src/views/flow/designer/index.vue`，
   根节点 `<div class="p-4">` —— **整页没有 `.app-container`**（`grep -c app-container` = 0）。于是
   `clickButton` 的第 1/2 腿（真 Playwright 点击）结构上永远命不中，只能靠第 3 腿"**按可见文本找按钮**"落地。
   这一腿是 b83 ⑭ 有意留的 DOM 兜底，且兜底成功会把前两次失败标成"已被同键救回"⇒
   **写错的作用域锚与一次合规的点击，在数据集里逐字节同形**（前言 ⑥"一条都没采与零失败同形"的第四个断面）。
   同文件里另一条锚 `input[aria-label="按编码搜索"]` 一直是好的 —— 一个模块内两种严格度（㉘ 的同族）。
2. **模式没切回来**：85.6 把页面留在**编辑模式**（工具条只存在于列表模式），
   所以清理段的两次"搜索"连按文本兜底都找不到目标 ⇒ 那一步的 UI 删除根本没发生，
   而 `cleanOk` 由 API 兜底撑起 ⇒ 模块照常绿。**"兜底成了主通道"正是 console 豁免账那条纪律的同型**。

落法三条（都在 `tests/e2e/deep-e2e.mjs::testModule85`，产品码零改动）：

- 四处作用域锚 `.app-container` → **`.app-main`**（b89 ㊴ 定的采集根，56/56 页都存在），
  并在那一段写明"不得写 `.app-container`"的成因 —— 让真点击命中，让"点不到"重新变成可见的失败。
- 清理段先**返回列表**（`返回` / `Back` + 脏保护确认框），并以"搜索工具条可见"为一条硬判据；
  `UI删v2` 的证据改取 **`method === 'DELETE'` 的响应**，不再取 `/system/flow/definition/` 前缀的任意响应
  （列表请求 `/system/flow/definition/list` 同样含该前缀 —— 用它会"把一次没发生的删除读成 200"）。
- 新增两条判定：`清理: 从编辑模式返回列表（搜索工具条可见）` 与 `清理: UI 行内删除 v2 真的发生（DELETE 200）`，
  使"UI 路径没走通"必须产生红，而不是躲在 API 兜底后面。

| 验证                     | 读数                                                                                                                                       |
| ------------------------ | ------------------------------------------------------------------------------------------------------------------------------------------ |
| 修复后独跑 M85           | `✅ 15 / ❌ 0`、`M85_EXIT=0`（`/tmp/b140_deep_m85_final.log`，01:19:54→01:20:51Z）；凭证 `UI删v2=200; API删v1=200; 剩余=0` —— **API 兜底一次都没跑** |
| **盘上变异 A**           | 摘掉"返回列表"那两行 ⇒ `✅ 13 / ❌ 2` + `MUT_EXIT=1`，红的恰是两条新判（`工具条可见=false`、`UI删v2=未发生`），而 `版本行全删` **照常绿**（`API兜底删v2=200`）；点击数据集回到"2 失败 / 2 未救回 / 1 类" —— 与发现轮同形 |
| 还原                     | `cp -p` 复原（内容 `diff -q` 相同 + mtime 回到 09:18:10.974），`node --check` EXIT=0，`grep -c "MUT-B140-A"` = 0                             |
| 独立于排序修复           | 变异 A 只动清理段 ⇒ §3.3 的 M84 三条判据不受影响；改动只在 `tests/e2e/deep-e2e.mjs`，**不进应用 bundle** ⇒ 权威轮 main（#4）与 a11y 的字节结论不因此作废 |

### 3.5 投影锁的采集面按事实派生：别名洗掉整把锁，补面当天抓出三处真缺陷

§2.4 的三处洞不是靠"再找一个模式"找到的，而是把锁的**采集面**从字面量改成事实派生之后自己冒出来的。
改造前后各一版判据，逐条说明为什么旧形状必然看不见它们：

| 维度     | 改造前（HEAD 形状）                                                    | 为什么漏                                                                                                     | 改造后（本批）                                                                 |
| -------- | ---------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------ | ------------------------------------------------------------------------------ |
| 接收者   | 字面 `sys_user::Entity::find()`                                        | 本仓主流写法是 `use stepby_axum::entity::sys_user::{Entity as SysUser, Column as UserColumn}` ⇒ **别名一出现，整把锁对该文件失效**，且"扫不到"与"干净"在报告里逐字节同形 | `sys_user_entity_receivers(text)`：**由该文件的 `use` 行派生**接收者名集合（`Entity as X` / 裸 `Entity` 都认），未导入该实体的文件结构性不进面 |
| 行列表形态 | `.all(` / `.paginate(`                                                  | `find_many(conn, …)` / `find_many_conn(conn, …)` 这两个仓储透传包装同样产整行，**形态少一种就少一片采集面**        | `ROW_LIST_FORMS` 四形态，取区间内**最先出现**的那个（先遇投影即不算违规，先遇列表即判违规）  |
| 区间终点 | 声明后"第一个花括号"（复用 `functionBody`）                             | 命中了**形参的对象类型注解** ⇒ 12 页假红（§3.3 那条同族教训的第四次复发）                                       | `fn_item_ranges(text)` 按花括号配平取函数体；再叠加"下一个 `::find(` 位置"作为硬终点，两条独立查询不得串成一个区间 |
| 豁免     | 按目录名（`src/repository/`）整批放行                                   | 那是**豁免名单**不是契约；仓储里"读整行返回 `Model`"是它声明的契约，而"读整行数一下"在同一个目录里就没人管       | 双向都判：仅当 `rel` 在 `src/repository/` **且**本条所在函数签名声明 `Model` 才放行，两个条件缺一即报，并在文案里打出 `in_repo=` / `model_contract=` 两个实测值 |
| 行号     | 直接打视图行号                                                          | `scan_cfg` 用 `Comments::Drop`，**视图行号 ≠ 文件行号**（实测报 703、真身 808）⇒ 人照着提示去改另一行（⑨"错误提示把人支使去把事实签反"） | `real_line_of(rel, text, view_line)`：按 `trim` 相等 + 同文本出现次序回映真实行号，并把该行正文一并打出；回映不到时退回视图行并写明原因 |

**补面当天真实树报出的三处**（逐条按根修，见 §2.4 的表）说明这条判据此前**不是"弱"而是"瞎"**：
`snapshot_user` 与 §2.4 主段是同一条趋势的第二副样子，b74 当年修了看板那一条，锁却因为它用了别名而从未看过它一眼。

判据侧的新增合成对照组（`projection_guard_catches_synthetic_violation` 9 ⇒ **12 支**）：
⑩ `find_many_conn` 形态必须被抓（新形态不是装饰）；⑪ 同一份夹具喂两侧，**repository 侧必须为空、service 侧必须报**
（"豁免仅限仓储的 Model 契约"这一条是双向的，只判一个方向就退化成目录白名单）；⑫ 一个函数里两条查询
（先 `.one()` 后未投影 `.all()`）**恰好报 1 条**（区间终点失效会把两条并成一条、或把第二条的合法投影读成第一条的违规）。

| 验证                                       | 读数                                                                                                                   |
| ------------------------------------------ | ------------------------------------------------------------------------------------------------------------------------ |
| 改造前真实树                              | **0 条**报出 —— 三处真缺陷在旧采集面下结构性不可见（不是"判据宽容"，是根本没进面）                                       |
| 改造后真实树                              | 3 条，逐条点名文件与真实行号；修完 3 处后 **0 条**，`cargo test -j 4 --lib` 1914/0/1                                    |
| **盘上变异 A/B/C**（三处产品修复各改回旧形状） | **各自只红真实树那一条**（`user_table_reads_must_project_columns`），合成组保持绿 ⇒ 三处是三个独立断面，没有一处靠别处兜住 |
| **盘上变异 D**（豁免放宽成只看 `model_contract`） | 只红合成组：夹具里"service 侧签名带 `Model` 也不得放行"那一支当场转红；真实树**照常绿**（放宽方向不新增违规 ⇒ 真实树对这一支**不敏感**，只能由合成证明） |
| **盘上变异 E**（`ROW_LIST_FORMS` 摘掉 `find_many_conn(`） | 只红合成组 ⑩ ⇒ 新登记的形态**确实承重**，不是顺手多写的一项                                                               |
| **盘上变异 F**（区间终点改成 `tail.len()`）  | **合成组与真实树同时红**：把两条独立查询并成一个区间后，第一条的 `.one()` 投影被第二条的列表形态"借用"，判据当场失去逐查询归因能力 |
| 还原                                       | 六个文件逐一 `diff -q` 字节相同 + `touch` 到当下（Rust 侧配方 §3.99），末轮 libtest/clippy/fmt/doc 全绿                    |

> ⚠ **一条自曝，形状与前言 ⑧ 完全相同（标签与计数不同源）**：这套变异脚本第一次跑，六条腿的
> `red=[...]` **逐条都记对了**，`FINAL` 却把六条全打成 `MISMATCH` —— 因为期望值写的是短名
> （`user_table_reads_must_project_columns`），而 libtest 报的是全路径
> （`test handler::api_contract_guard::api_contract_mod::user_table_reads_must_project_columns`）。
> 拿它当证据就是"6 支变异全部没红"，而事实是"6 支变异各红自己那条"。**判据的比对端必须与产出端同形**：
> 这一条不修脚本就写进台账，是因为它的教训不止本次——收口期任何"取集合差/按名字对账"的判据都会撞到这里。
> 上表的读数取自日志的 `red=[...]` 原文逐条核对，不取自 `FINAL` 那行。

## §4 验证矩阵（**全量轮**：三套浏览器全量 + 84 把电池整跑 + 收口必跑静态与数据面）

### 4.1 e2e 主套件（main.mjs，全量 1..157 单轮）

> ⚠ **这一节有五轮，只有第五轮算结论。** 前四轮的作废原因各不相同，都写在这里而不是抹掉：
>
> - **轮 #1（`_logs/b140_main_full.log`，20:14:33→20:49:48Z，入口 `index-DTLBWbs2.js`，`.exit`=0，1387/1387/0）**
>   作废原因：**跑完之后我又改了 `src/**`**。那只是一段注释（把 N-140-C 的"4 个页面"改成由守卫自打的打印事实），
>   但产物新鲜度闸随即把紧随其后的 deep 全量**拦在启动预检**（`_logs/b140_deep_full_blocked.log`：
>   `❌ 启动预检失败: 产物陈旧…首推 src\utils\listPageSurface.ts（比产物新 15.1 分钟）` + `.exit` = 2，
>   **一个模块都没跑** ⇒ 没有半轮结论残留）。重建并镜像后（入口 `index-DTLBWbs2.js` → `index-DNEe9Hd9.js`，
>   两枚各 162,183 字节，逐字节对账 **110 字节 / 14 个区间，全部是 chunk 文件名引用**、非文件名差异 0 处），
>   按 ㊲ 已跑完的那一轮不再成立。教训的形状：**"闸拦住了下一轮"不等于"上一轮还有效"**——㊲ 要的是
>   "结论所在的轮 = 最终字节"，而不是"每一轮开头自己新鲜"。结构性代价按实登记为 N-140-G（§7）。
> - **轮 #2（`_logs/b140_main_full2.log`，21:04:35→21:39:27Z，入口 `index-DNEe9Hd9.js`，`.exit`=1）**
>   唯一一条红：`❌ FAIL [功能130] ③ 未登录访问 /sso-consent：守卫重定向到登录页 - url=http://localhost:8080/sso-consent`。
>   **这条红是判据自己的环境耦合，不是产品回归**（下面单列一节，含变异证伪）。它使 #2 不能当权威轮：
>   判据脚本改过一次，结论必须跑在改之后的字节上。
>   ⚠ 这一行原先在"`index-DNEe9Hd9.js` = **最终字节**"后面打了等号——**该断言已被轮 #4 推翻**：
>   排序修复之后同一枚入口换名成 `index-C0ZjDtir.js`。"最终"只有在收口那一刻才是最终，
>   把它写进凭证行等于把时间相关的推断当事实签下来（前言 ⑩ 的又一形态）。
> - **轮 #3（`_logs/b140_main_full3.log`，21:57:44→22:32:30Z，入口 `index-DNEe9Hd9.js`，`.exit`=0，1387/1387/0）**
>   作废原因：这一轮跑完之后，全量轮的 deep 断面（`_logs/b140_deep_full.log`，22:33:14→23:17:47Z）
>   用 M84 的方向判据抓出了**表头点不出反方向**这个真实功能缺陷（§1.7），修复动了 `src/**`
>   （15 个视图 + `utils/sortDirection.ts` + `composables/useSortArrow.ts` + `useCrudTable.ts` + `useTreeTableSort.ts`）。
>   ⇒ 按 ㊲，#3 测的字节不再是提交面字节，权威读数必须重取。这一轮与 #4 的判定集合**逐数相同**
>   （1379 条 `✅ PASS [功能…]` + 8 SKIP = 1387），所以它同时是"排序修复对 main 判据零漂移"的证据——
>   **作废轮不是废纸，它是对照组**（b100/b99 那两对同码轮的既有做法）。
> - **轮 #4（`_logs/b140_main_final.log`，00:36:17→01:11:13Z，入口 `index-C0ZjDtir.js`，`.exit`=0，1387/1387/0）**
>   作废原因：**跑完之后两条腿都换了字节**。① 后端生产码又动了三处（§3.5 的投影锁补面：部门删除的存在性检查、
>   全量吊销的 legacy 映射、报表快照的分桶）+ `trim_slashes` 的归一缺陷修复 ⇒ exe 重建；② 前端走完 pre-commit
>   那套动作（`eslint --fix` + `prettier --write`，实际改写 52 个 Vue 文件）并 `build:embedded` 重建 ⇒ 入口
>   `index-C0ZjDtir.js` → **`index-BPbrVPwx.js`**（两枚各 162,183 字节）。㊲ 要的是"结论所在的轮 = 提交面字节"，
>   #4 只满足"那一轮开头自己新鲜"。它与 #5 的判定集合同样**逐数相同**（1387/1387/0），所以也是对照组。
> - **轮 #5（`_logs/b140_main_final2.log`，05:02:56→05:38:12Z，入口 `index-BPbrVPwx.js`，`.exit`=0，1387/1387/0）**
>   **= 权威轮**。此后只有文档与判据脚本增量（§6 的 `run-gates` 观察通道、EOL 判据、声明册锚点腿）再没有产品码改动，
>   且这些增量都不进应用 bundle；收口期树哈希对账见 §5。

**F130 ③ 的假红：一把 8 秒的尺，和它缺的归因**（`main.mjs::testFeature130`）

| 步骤         | 实测                                                                                                                                                                                                                    |
| ------------ | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| 独跑复现     | `node tests/e2e/main.mjs --feature=130` ⇒ **8/8 绿**，凭证 `url=…/login?redirect=/sso-consent` ⇒ 守卫正常，差异只在负载                                                                                                   |
| 找同族口径   | 全站 `waitForURL` 同族两处（`main.mjs:12559`、`main.mjs:12628`）都用 **20000**，而这一条写死 **8000** ⇒ 它是**唯一例外**，不是"环境慢"                                                                                     |
| 动作         | **并轨到全站口径**（20000），不是给这一条开小灶、更不是放宽判定。独跑实测重定向在 `等待耗时=3ms` 就绪 ⇒ 预算只在整轮负载下才吃紧                                                                                          |
| 补归因       | 凭证加"等待耗时"与"应用已挂载"（`!!document.querySelector('#app')?.children.length`，**两侧都实测**，成功分支不得白给 true）——否则"守卫没跳"（产品缺陷）与"页面没起来"（环境）在同一句 `url=…` 里逐字节同形                |
| 变异 M-F     | 把 `goto` 目标由受守卫的 `/sso-consent` 换成白名单页 `/oauth-login` ⇒ **恰这一条红、其余 7 条绿**，凭证打 `等待耗时=20004ms, 应用已挂载=true` ⇒ 红出来的正是"页面活着、守卫没跳"这一型，证明归因字段承重                     |
| 复跑与影响面 | 还原后 `--feature=130` 8/8；`run-gates.py --only assertscan` PASS（该脚本在恒真断言扫描面内）；vitest 侧六个 e2e 守卫 36 例全绿。**改动只在 `tests/e2e/main.mjs` 的一个断言块内** ⇒ 其余 156 个功能与 deep/a11y 的判据输入面不变（脚本不进应用 bundle，前端新鲜度腿也不因它要求重构建） |

对照组凭证（轮 #4）：`stepby-vue/tests/e2e/_logs/b140_main_final.log`（脱离启动器，supervisor PID 7020，`.exit` = 0）。

| 事实                       | 本轮读数                                                                                                                                                                                                                                                                              |
| -------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| 段首产物预检               | `产物预检：…\frontend-dist（入口 /static/js/index-C0ZjDtir.js / 162183 字节）— 新鲜且与服务一致`（00:36:17Z 起跑，会话至 01:11:13Z）——**排序修复之后的最终字节**                                                                                                                       |
| 汇总行                     | `总计: 1387  通过: 1387  失败: 0  其中 SKIP: 8`                                                                                                                                                                                                                                       |
| 逐条判定行对账             | `✅ PASS [功能…]` 行 **1379** + SKIP **8** = 1387，与汇总行同源互证，也与作废的 #3 **逐数相同**（⇒ 修复没有改变 main 的判定集合）。⚠ SKIP 行在日志里出现 **16** 次：跑批时逐条打一次、结尾复盘块再打一次（`^\[..\]   ⏭ SKIP` 那 8 条是复盘）——**同一份日志里汇总行与逐条目行同形，聚合前必须剔除**（前言 ⑧ 的第三个断面，本轮实测形状是"尾部复盘"） |
| 源码检查采集面             | `469 个 JS chunk / 5.57MB`（b120 的分包面自证，仍在下限之上；#3 断面是 467，+2 枚来自排序修复后的 chunk 切分）                                                                                                                                                                          |
| capture-hub                | 镜像 console error 共 40 条 = 已知环境噪声 38 + 资源状态码 2，**未分类 0 条**；网络错误 17 条全部是设计内负路径（含本轮新增判据要的那两条：`GET /common/download?...zip&delete=false` ⇒ 403、`GET /tool/gen/genCode/sys_notice?path=..%2Fetc` ⇒ 400）                                      |
| 点击落地数据集             | `screenshots/main-clickfails.json`：`full=true`、计划=入场=**157**、`modulesWithZeroVerdicts=[]`、`envNetworkAbort=0`、通道 `methodsPatched=12 === expectedPatched`、探针 OK；失败 **1** / **未救回 0** / 形状 1；窗口 `00:36:14.157 → 01:11:12.876`                                        |
| F130 ③（本轮修的那一条）   | `✅ PASS … url=http://localhost:8080/login?redirect=/sso-consent, 等待耗时=3ms, 应用已挂载=true` ⇒ 归因字段在绿的一侧同样是实测值                                                                                                                                                    |
| 与 b130 断言总数对账       | 1322 → **1387（+65）**，逐功能差异恰好 9 项，全部是 b131–b139 六批新增判据，本批（未新增 main 判据）零漂移：`功能3 +4 / 功能52 +1 / 功能74 +2 / F152 +9 / F153 +6 / F154 +4 / F155 +9 / F156 +18 / F157 +12` ⇒ `4+1+2+9+6+4+9+18+12 = 65` 逐条闭合                                    |
| SKIP 棘轮                  | 8 == b130 全量轮同数（`功能2` 兜底 API、`功能80` 掩码前置、`功能106/129` passkeys 能力位、`功能118/119` SCIM 前置、`功能129` 原头像不可取）                                                                                                                                           |

权威轮凭证（轮 #5）：`stepby-vue/tests/e2e/_logs/b140_main_final2.log`（脱离启动器，supervisor PID 3424，`.exit` = 0）。

| 事实                       | 本轮读数                                                                                                                                                                                                                                                                                                              |
| -------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| 段首产物预检               | `[05:02:56] 产物预检：…\frontend-dist（入口 /static/js/index-BPbrVPwx.js / 162183 字节）— 新鲜且与服务一致` ——**pre-commit 格式化 + 重建之后的最终字节**                                                                                                                                                                |
| 汇总行                     | `总计: 1387  通过: 1387  失败: 0  其中 SKIP: 8`                                                                                                                                                                                                                                                                      |
| 逐条判定行对账             | `✅ PASS [功能…]` **1379** + `⏭ SKIP` **8** = 1387（`⏭ SKIP` 行在整份日志里出现 16 次 = 逐条 8 + 结尾复盘 8，聚合前必须剔除，同 §4.1 前言 ⑧ 的第三断面）；与 #3/#4 **逐数相同** ⇒ 两条腿（后端投影/超时修复、前端格式化重建）对 main 判据零漂移                                                                     |
| 源码检查采集面             | `469 个 JS chunk / 5.57MB`（与 #4 同数；分包面自证仍在下限之上）                                                                                                                                                                                                                                                       |
| capture-hub                | 镜像 console error 共 **40** 条 = 已知环境噪声 38 + 资源状态码 2，**未分类 0 条**；网络错误 **17** 条全部是设计内负路径；`pageErrors` **0**                                                                                                                                                                              |
| 点击落地数据集             | `main-clickfails.json`：`full=true / featuresRun=157 / modulesPlanned=modulesAttempted=157 / envNetworkAbort=0 / window 05:02:52→05:38:12`；三面探针各 +1（`locator` / `page.click` / `handle.click`）；`totals = failures 1 / unrecovered 0 / shapes 1` ⇒ **未救回 0 条**（唯一那一类在设计内且已被同键成功救回） |
| 残留自清理                 | `e2e 残留自清理完成：1009 行`；`上传残留清理：已删除 5 个文件，释放 11.00 MB（预跳过 205 个应用产物）`                                                                                                                                                                                                                  |
| 与 b130 断言总数对账       | 1322 → **1387（+65）**，逐功能差异恰好 9 项，全部是 b131–b139 六批新增判据，本批（未新增 main 判据）零漂移：`功能3 +4 / 功能52 +1 / 功能74 +2 / F152 +9 / F153 +6 / F154 +4 / F155 +9 / F156 +18 / F157 +12` ⇒ `4+1+2+9+6+4+9+18+12 = 65` 逐条闭合                                                                     |
| SKIP 棘轮                  | 8 == b130 全量轮同数（`功能2` 兜底 API、`功能80` 掩码前置、`功能106/129` passkeys 能力位、`功能118/119` SCIM 前置、`功能129` 原头像不可取）                                                                                                                                                                              |

### 4.2 deep-e2e（96 模块全量单轮，不可分段）

权威轮：`stepby-vue/tests/e2e/_logs/b140_deep_final.log`（脱离启动器，supervisor PID 18056，`.exit` = 0）。

| 事实                   | 本轮读数                                                                                                                                                                                                             |
| ---------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| 段首产物预检           | `[07:42:54] 产物预检：…\frontend-dist（入口 /static/js/index-BPbrVPwx.js / 162183 字节）— 新鲜且与服务一致`（与 main #5、a11y 同一枚入口）                                                                              |
| 汇总行                 | `耗时: 2755.0s \| 模块: 96 \| 检查: ✅ 1412 / ❌ 0` + `✅ 全部模块通过`                                                                                                                                                |
| 判定行对账             | 逐条 **1444 = PASS 1412 + SKIP 32 + FAIL 0**（轮内自洽）；96 条"模块结束"行逐条 `❌ 0`                                                                                                                                  |
| SKIP 棘轮              | 32 == 基线（`--update-skip-baseline-from=tests/e2e/_logs/b140_deep_final.log` 复证"收紧为 32（原 32）"，基线 `note` 现指向本轮日志）                                                                                     |
| 数据集                 | `deep-e2e-reqstats.json`：`full=true / modulesPlanned=modulesAttempted=96 / totalVerdictRows=1444 / envNetworkAbort=0`，自证窗口 `07:42:54.998 → 08:28:55.761Z`                                                          |
| 与 b130 的**逐条差集** | `deep-verdict-diff`：共同 1442 条**翻转 0 / 消失 0**，仅本轮 +2 = `M85\|清理: 从编辑模式返回列表（搜索工具条可见）` 与 `M85\|清理: UI 行内删除 v2 真的发生（DELETE 200）`（§3.4 新增的两条硬判，均 ✅）⇒ 1410 + 2 = 1412 逐条闭合 |
| 排障面                 | `被吞掉的异常种类: 0`；`后端日志 ERROR/WARN 种类: 6`（窗口内 7 条 / 窗口前已排除 90 条）                                                                                                                                 |
| 点击落地数据集         | `deep-e2e-clickfails.json`：`full / 96=96 / envAbort 0`，三面探针各 +1；**4 类形状 / 6 条失败 / 未被救回 1 条 / 已登记 1 类 / 未登记 0 类**。未救回那一类仍是 b83 登记的 `deep\|M81\|…取 消`（对话框关闭动画）；M85 的 `返回`/`搜索` 各 2 次点击被同键救回（新增的 `.app-main` 锚在收引导遮罩后重试成功，属设计内） |
| 本批两条修复的浏览证据 | **M84 = 16 / ❌ 0**：三条方向行实测 `ascending→descending`、`descending→ascending`、`asc→desc`（修复前同一表头连点 `isAsc` 一次不变，§1.7）；**M85 = 15 / ❌ 0**：`UI删v2=200` 真发生、API 兜底一次没跑（§3.4）                                       |

### 4.3 a11y 全站（56 路由）

`stepby-vue/tests/e2e/_logs/b140_a11y.log`（supervisor PID 17104，`.exit` = 0）：段首预检同读 `index-BPbrVPwx.js`，`[08:29:15]` 起跑、`[08:33:30]` 收尾，汇总行 **`总计：PASS=560 FAIL=0 RECORDS=560`**，逐路由求和 56 行 == 560（前言 ⑧：求和前剔除 `总计：` 同形行）。本批改了 15 个页面的表格排序绑定与 5 处失败态，模板结构与可访问名零改动 ⇒ 清单零漂移。

### 4.4 门禁电池（84 把整跑）与数据面

`tests/e2e/_logs/b140_gates_final.log`（脱离启动器，supervisor PID 10724，`.exit` = 0）：
**`PASS 84 / FAIL 0 / UNRUN 0 （共 84，806s）`**；每把的正文在 `%TEMP%/stepby-gates.log`（前言 ⑫ 的观察通道，本轮因 `line_buffering` 改为实时可见）。

| 面               | 读数                                                                                                                                                                                                                                                         |
| ---------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| 后端单测 / 静态   | `libtest` **1914 passed / 0 failed / 1 ignored**（174.38s）；`fmt` / `clippy -D warnings` / `docgate` 全 PASS（后端生产码与本批 §3.5 修复后的最终字节一致，之后只有脚本与文档增量）                                                                              |
| 前端单测         | `vitest` **226 文件 / 2131 例** EXIT=0（相对 b139 的 222/2104 = **+4 文件 / +27 例**，四个新文件正是本批的判据侧落地：`busyGateOrder.guard` / `sortWiring.guard` / `sortDirection` / `useSortArrow`）                                                              |
| actgate          | 56/56 页；覆盖率 **100%**；`backlog 44 → 40`、`stateLocked 22 → 22`（各自只许降）；行内动作面 **59/59 = 100%**；逐页明细 4 处差异全部是 `点击 +1`（取证行增多，动作与覆盖不变）                                                                                   |
| backendlog       | 窗口 `04:56:32 → 08:40:00Z`（覆盖 main/a11y/deep 三轮与电池），**2316 条记录 / 未登记 0 / 非 tracing 行 0 / 允许表未命中 0**（允许表 25 条逐条带理由；3 条条件型豁免未触发但生产者仍在）                                                                          |
| operlog          | 同窗口，**597 条操作 / 失败 94 / 已登记 94 / 未登记 0 / 未命中 0**（允许表 83 条）；与 deep 数据集自证窗口 `07:42:54→08:28:55Z` **相交**（㊱ 口径闸放行）                                                                                                          |
| endpcov          | 同批重生成基线（窗口取自数据集自证字段）后 `--gate` **EXIT=0**：未触达 **106 → 106**（`kind=todo` 欠账 0、登记可退役 0）⇒ 换窗口没有放松                                                                                                                         |
| storm            | 基线 230 键 → 本轮 **713 键 / 总 105712 次**；**无密度退步**；已声明轮询 5 条本轮全部命中（`/monitor/server` `/health` `/monitor/db-pool` `/monitor/metrics-summary` `/system/task/list`）                                                                          |
| clickfail        | 4 类形状 / 6 条失败 / **未被救回 1 条（已登记 1 类、未登记 0 类）** / 被同键救回 3 类；两路断面 main `05:02–05:38` 与 deep `07:42–08:28`（跨度 3.4h < 8h）                                                                                                         |
| consolexempt     | 表 **11** 条逐条带理由；本轮 **11 条全部命中 / 合计 12 次 / 主通道 12 / 整页兜底 0**                                                                                                                                                                          |
| testdata / dbstate | `testdata` 全部判据 0，且时序前置成立（距最近一条 `sys_oper_log` 写入 **17 分钟**）；`dbstate` **CRIT 0 / WARN 0 / INFO 4**（66 张表）                                                                                                                          |
| EOL / 悬挂 / 租户面 | `eolcheck` 三仓 **205 / 705 / 1080** 个跟踪文件行尾全部等于声明（不判行尾 2 / 0 / 116 已计数留痕）；`dangaudit` **0 枚新增**（新备份已归档 + 登记）；`tenant --full --gate` PASS（541 文件 / 候选 8 条 / 差集 0）                                              |
| 体积预算         | `perfbudget` **10/10**：首屏 **432.7/480KB(gzip)**、CSS **34.9/40**、全部 JS **1887.3/1950**、单 chunk **258.4/300**、单图 126.4/140，两枚哨兵命中 **0**                                                                                                          |

## §5 提交面闭环（㊲：被测字节 = 提交字节）

### 5.1 提交前的"钩子动作"先手跑一遍

`stepby-vue` 的 pre-commit 是 lint-staged（`eslint --fix` + `prettier --write`），它会**改写已 staged 的文件再提交**。按 ㊲ 的顺序，先手动执行同一动作再提交：

- `npx lint-staged --verbose` 在全部 53 个 staged 文件上跑完，**逐条打印 `(unchanged)`**（日志 `/tmp/b140_lintstaged.log`），`git status` 在前后同为 `A 6 / M 47`、无第二列改动 ⇒ 工作树已经是钩子的最终形状（b140 的分析链在收口前已经格式化过一次，本轮没有新的未格式化改动）。
- 被测产物与工作树同源：`node tests/e2e/build-freshness.mjs --base-url=http://localhost:8080` ⇒ `✅ 产物新鲜且服务即产物：…rontend-dist（入口 /static/js/index-BPbrVPwx.js / 162183 字节）`——这正是 main #5 / deep / a11y 三段段首预检读到的那一枚入口，**提交前没有任何 `src/**` 晚于产物**。

### 5.2 三仓的树哈希（提交前 `git write-tree` == 提交后 `HEAD^{tree}`）

按 `stepby-axum → stepby-vue → 根仓` 的顺序提交；每仓提交前先把 `git write-tree` 的结果写进变量，提交后取 `HEAD^{tree}` 逐字符比对：

| 仓 | 提交 | 提交前 `write-tree` | 提交后 `HEAD^{tree}` | 相等 |
|---|---|---|---|---|
| `stepby-axum` | `98b883a` fix(backend): b140 传输层超时分档、重资源闸补齐与采集面按事实派生 | `a674f950043104138a8d92f0b8e1ee174cae21b0` | `a674f950043104138a8d92f0b8e1ee174cae21b0` | ✅ |
| `stepby-vue` | `e4f961d` fix(frontend): b140 占闸先于 await、失败态可见可重试、表头排序方向由页面参数派生 | `01c1741dc85eac85d53f869575619dfe95a32baa` | `01c1741dc85eac85d53f869575619dfe95a32baa` | ✅ |
| 根仓 | `03f967e` docs(quality): b140 传输层超时分档、背压扩员与采集面派生（全量轮 84 把通过） | `85b00ea8deb7b22850017a3b1cd7d8fcc9c6a0f0` | `85b00ea8deb7b22850017a3b1cd7d8fcc9c6a0f0` | ✅ |

三仓的钩子在提交时**一字未改**（`stepby-vue` 的两个钩子 `pre-commit` / `commit-msg` 都跑了：lint-staged 无改写、commitlint 通过）。根仓无 remote ⇒ 不推送。

### 5.3 lint-staged 备份的两枚新悬挂（按 ㉙ / ㉚ 定性并归档）

两次 lint-staged 执行（5.1 的手工预跑、`git commit` 时的 pre-commit）各留下 `git stash create` 备份，提交后审计报"新增 2 枚"。两枚都用**比树更便宜的尺**定性——树哈希逐字符等于提交树，差异文件为 0 ⇒ 结构上不可能携带未提交内容：

| 备份 | 产生时刻 | `^{tree}` | 与 `HEAD^{tree}` | `git diff --name-only <sha> HEAD` |
|---|---|---|---|---|
| `7f8664c8f65bdab295c08150dc4f103316ab6459` | 2026-10-31T16:52:48+08:00（5.1 手工预跑） | `01c1741d…` | 相同 | 0 文件 |
| `3db68c923a18d5901810edf9ae4224f82c10d496` | 2026-10-31T16:53:29+08:00（`git commit` 钩子） | `01c1741d…` | 相同 | 0 文件 |

处置：`git commit-tree HEAD^{tree} -p <旧tip> -p <备份>` 依次并入 `refs/archive/lint-staged-backups`（旧 tip `42c0bf8` → 新 tip `**351def9**`，`rev-list` 核对覆盖 **77** 枚），两枚证据写进基线 `dispositions`（**76 → 78**，逐条自足），`--update-baseline` 走登记通道落盘（工具先打「ℹ 归档事实待登记：2 枚（首枚 3db68c923）⇒ 由 archived 段的自动并集写入」），复跑 **0 枚新增**、`✅ 无新增不可达提交`；仍剩的 1 枚 `b4cf85f` 是 b119 已登记的归档提交。全程只读/可逆，**未做任何 `git gc --prune`**（清理不可逆，处置留人工裁定）。

### 5.4 提交后的接线复核

- 提交后重跑文档/格式面 **11 把**（`mdtable` / `heading` / `headingsynth` / `docnum` / `docnumsynth` / `recover` / `flagdisc` / `nclaim` / `nclaimsynth` / `pcdisc` / `eolcheck`）⇒ `PASS 11 / FAIL 0 / UNRUN 0`（`/tmp/b140_docgates2.log`）；提交前的 13 把（同一组再加 `assertscan` / `eolsynth`）同样全绿（`/tmp/b140_docgates.log`）；`dangling_audit.py` 三仓 0 枚新增。
- 基线 JSON 由 `json.dump(..., newline="
")` 写出，`eolcheck` 对三仓跟踪文件 **205 / 705 / 1080** 的判定仍为全绿（写入器此前会把 LF 折成 CRLF，本轮已在 `dangling_audit.py` 里按根修，见 §6）。
- 本节的哈希与提交号都是**已发生的事实**；补记提交自身只追加这一节，不改任何生产码与判据（其自身树哈希记录在紧随其后的补记行）。
- 补记提交 `ce464d7`（本节落盘那次）的 `git write-tree` 与 `HEAD^{tree}` 同为 `6919a1ba54a0c5f1375b76c603e4fd563eb1d182` ⇒ 补记本身也没有绕过任何钩子改写（`stepby-vue` 无改动，根仓无钩子）。

## §6 门禁与文档增量

| 增量                                       | 落地与自证                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                   |
| ------------------------------------------ | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| **电池 82 → 84 把**                       | 新增 `eolsynth`（`scripts/eol_discipline.py --selftest`）与 `eolcheck`（本体）。条数一律由 `python scripts/run-gates.py --count` 现打，`docnum` 与 `TESTING.md` 同一条事实对账（本行不抄总数）                                                                                                                                                                                                                                                                                                                                  |
| 工作树行尾对账                             | 判"工作树/索引是否等于**声明的**行尾"，而不是判"是不是 LF"：**豁免通道就是 `.gitattributes` 本身**，不建第二张表（同一件事写两份必然漂）。四条规则按 ⑨ 排序（口径闸 R5「`* text=auto eol=lf` 必须在册」与采集面下限排在内容闸之前）：R5 → R1（工作树 == 声明，`w/mixed` 任何期望下都不合法）→ R2（`-text`/gitlink **计数并打印**，"一条都没判"与"判了且干净"不得同形）→ R3（每个跟踪文件必须有规则命中；git 把未命中报成 `attr/` **空值**而非字面 `unspecified`，落在 `core.eol`/`core.autocrlf` 上 = 随机器变 ⇒ 红）。**曾写下、被盘上证伪后撤掉的一条**：R4「文本 blob 必须 `i/lf`」——三条探针实测含 NUL 的文件无论规则有无、autocrlf 开关一律 `i/-text`，纯文本在 `autocrlf=true` 下恒 `i/lf` ⇒ `i/crlf` 对文本**结构上不可达**，唯一能造出它的是显式 `-text`（那正是合法意图）⇒ 按 ⑯(c) 撤判据，并把该形状签成自检里一条"不得报"的反证 |
| 判据读源码先折叠行尾                       | `src/api/tool/gen.test.ts:28-31`：定界靠 `'\n}\n'` 这类换行哨兵，Windows 工作副本漂成 CRLF 后 `indexOf` 取 -1 ⇒ 函数体被切成两个字符、判据红在**行尾**而不是代码上（本批全量 vitest 的那一条假红）。读侧折叠不放松任何语义——**blob 恒 LF，折叠只是把工作副本视图还原成被测的那个视图**（⑰ 的同一课在输入侧）                                                                                                                                                                                                                   |
| `docnum` 的**空白膨胀诊断**                | 一次把治理文档喂给 markdown 格式化器的事故让 AGENTS 膨胀到 1,277,565 字符（70.3% 是空格）。这类漂移原先报成"数字不一致"，人照着提示去改数字就是把事实签反（⑨）。现在数字对不上之前先判文档形状，让下一次点名真因                                                                                                                                                                                                                                                                                                              |
| 路由解析器的**两条采集面腿**               | `scripts/verify/link-audit.mjs`：① **字符串里的 `.route(` 不是注册**——判据自己的 needle 就长这样（`rest.find(".route(")`），把它计进"审计破洞"等于扫描器抓到自己的源码，每加一个解析器就多一条永久红（b85 用 `concat!` 拆模式串只保得住一个文件，掩码保的是整张采集面）；② **原始串形态认全**——旧实现只认 `r"…"`，`r#"…"#` 会被当普通串，串里的 `.route("…", get(h))` 因此被解析成一条**不存在的路由**；本仓 `common/redact.rs` 的 `r#"(?P<boundary>…)"#` 就是这个形状。另加 **空实参 `route()` 不是注册**（`kind.route()` / `self.route()` 是方法调用，axum 注册必须带路径实参）。同批重生成基线 **426 → 427**，差的那一条是 b138 的 `GET /monitor/metrics-summary`（基线自该端点上线起未被刷新）；**新旧解析器在本轮真实树上都数出 427**（把 HEAD 版脚本临时落到 `scripts/verify/` 跑同一棵树，`--json` 的 `counts` 逐字段相同）⇒ 计数变化不是本次口径改动造成的，`L1/L2 = 0` 且 `rawRouteDecls` 与解析面一致 |
| 出站风暴的**声明册**                       | `tests/e2e/polling-declarations.json`：本轮把 `GET /metrics`（自 b138 起被 `GET /monitor/metrics-summary` 取代）**经退役通道真删**，并登记新端点与 `useAutoRefresh`/`useVisiblePolling` 的四个周期源。新增一条**锚点内容**腿：`source` 指向的那一行既不能是注释/空行，也必须**看得出任一周期的形态**（`poll`/`Interval`/`Refresh`/`tick`/`setTimeout`）——只判"行号在文件长度内"是形式闸，指到注释行照样通过。自检加两支必抛夹具（锚点是注释行 / 锚行看不出任一周期形态），并新增 **⑭b 真实登记册正控**（`live.size < 4` ⇒ 采集面坏了；已退役的 `/metrics` 仍在册 ⇒ 退役通道没走完；健康页真在轮询的 `metrics-summary` 未登记 ⇒ 下轮判成风暴）。⚠ 合成夹具的锚点**不得再写死本文件自己的行号**（本轮第一次跑到 `--selftest` 直接崩在未处理的 throw 上：那条"合法声明"锚在 `request-storm.mjs:60`，而我正在编辑这份文件 ⇒ 行号一漂判据红在自己身上）；现由 `loadDeclarations()` 派生（`liveSources` 取真表前两枚） |
| 电池的观察通道                             | `run-gates.py` 的 stdio 由"只设编码"改成**同时设 `line_buffering=True`**：stdout 接管道时 Python 默认块缓冲（8KB），12 分钟的整轮里"当前跑到哪一把"完全看不见，只能事后读 `%TEMP%\stepby-gates.log`（前言 ⑫ 讲的是同一件事的另一半——**拿不到实时进度，就会去拿一个更迟、且不属于这个进程的信号**）。`py_console_discipline` 的正则 `\.reconfigure\s*\(\s*encoding\s*=` 仍命中（新增的是关键字参数，不是新写法），本轮复跑 `--selftest` **47 条双向** EXIT=0、`pcdisc` PASS（作用域 29 个 `.py`） |
| 长任务前置：防睡眠                       | Windows Modern Standby 会**回收后台进程**（本批实测两轮全量被打断的既有形状，前言 ⑪）。收口期用 `SetThreadExecutionState(ES_CONTINUOUS \| ES_SYSTEM_REQUIRED)` 起一个 keep-awake 进程覆盖整轮窗口，跑完即释放。**这一条目前没有判据载体**，按实登记为 N-140-J |
| 脱离启动器的**重复目录闸**               | `run-detached.mjs` 的 `--log` 与 `--` 之后的命令都以**本仓根**为基准解析，而 `mkdirSync` 会把缺的目录一路建出来 ⇒ 在根仓里传 `stepby-vue/tests/e2e/_logs/x.log` 会**静默造出** `stepby-vue/stepby-vue/…` 这棵重复树、启动行还报成功。同一个错误 b98 / b110 / b140 **各犯一次**（三份 120 字节的失败日志躺在重复树里，`.log` 全被 gitignore ⇒ 没有任何门禁看得见；`--wait` 只探 PID，红不出来）。现按响亮失败处理（`EXIT=2` + 点名落点 + 写出正确写法），并进 `--selftest` 两条（⑫ 带重复前缀必须拒 / ⑫b 绝对路径正控不得被误拦） |
| 台账自身                                    | 前言 68(i) 把"策略写在文件里 ≠ 策略有载体"这一族收进 AGENTS；本轮新增的 N-140-A…K 逐条带"为什么不顺手改掉"，不做"已覆盖"表述                                                                                                                                                                                                                                                                                                                                                                                                             |

## §7 已知边界与待处置（按实登记，不写成"已覆盖"）

| 编号    | 事实                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                    | 为什么不顺手改掉                                                                                                                                                                                                                                                                                                                                                                                                                                                                                 |
| ------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| N-140-A | **"`LONG_RUNNING_ROUTES` 少登记一条"没有判据**。形状锁 `long_running_routes_are_registered_in_the_router` 只判"已登记的模板在 router 里真实存在"（写错字 → 静默回 120s 档），不判"存在长预算的端点是否都进了名单"。新写一条 `Duration::from_secs(≥ 默认档)` 的请求内等待，判据看不见                                                                                                                                                                                                                                                                                                                                                                                    | 要做的是从生产码派生"在请求 future 内等待 ≥ 默认档的调用点"候选集再与名单做集合差 —— 采集面口径（哪些调用点算"在请求内等待"）需要先定，属另批判据扩张。本轮的缓解是两条编译期断言 + 未命中取更严档，它们保证的是"不会更长"，不是"不会漏"                                                                                                                                                                                                                                                         |
| N-140-B | `busyGateOrder` 的面边界：闸位只认模板里的**裸标识符**绑定，派生表达式（`:disabled="!canSubmit"`）与跨文件/store 持有的闸不在这一面上                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                   | 这是刻意取舍（成员路径归 `useRowActionGuard`，组合子持有的 `submitLoading` 归组合子自己的单测）；把面扩到表达式 = 把"谁保证同步占位"重新变成 Each-page-remember-to-do-it                                                                                                                                                                                                                                                                                                                         |
| N-140-C | **两面不合并**：失败态面（本批改成按事实派生，17 页受约束）比竞态面（仍按 `declaresGetList` 取体，13 页）宽。差集里的页面已经保证"失败看得见"，但**不保证**"后发先回不污染表格"                                                                                                                                                                                                                                                                                                                                                                                                                                                                                         | `latestRequest` 的形状锁要从"函数名叫 `getList`"换成"任一 async 取数体"，必须先给这些页面装上 `createLatestGuard` —— 那是产品改动，不是放宽尺。取舍理由与"4 个页面"这一实测数写在 `src/utils/listPageSurface.ts` 头注释里（两面的条数各自由守卫自打：`[listEmptyGuard] … 受约束面 17 个` 与 `[latestRequestGuard] 手写列表页采集面 13 个`）                                                                                                                                                      |
| N-140-D | 公告邮件后台投递只有**整体**结局留痕（`bg:notice_email_dispatch{outcome}` + 超时 WARN），没有"发到第几封 / 哪些收件人失败"的逐项记录                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                    | 逐项记录要写库（`sys_msg_send_log` 那一族已有形状），涉及新的写入面与保留期；本轮只把"被砍断且无痕"这一半修掉，另一半按实登记                                                                                                                                                                                                                                                                                                                                                                    |
| N-140-E | `report:board-source` 的 permits=8 由"不得少于一屏扇出的白名单数据源数"这条编译期不变式托底。**将来一屏数据源超过 8 个时构建会红**，需要人裁定"扩 permits"还是"分页取数"                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                | 这是刻意的：宁可让改动者在构建时停下来做选择，也不要闸在运行期把首屏判成超载                                                                                                                                                                                                                                                                                                                                                                                                                     |
| N-140-F | **收口期回头复查同一族时新量到的一处面**：全仓 `src/**` 的 `.vue` 里 **12 处** `try { … } finally { … }` 而**没有** `catch`（本轮在 `system/tenant/index.vue::saveForm` 与 `TenantDomainPanel.vue::saveAdd` 抓到两处同形状并按根补了 catch，于是用同一把尺把整仓量了一遍）。站点：`components/UserPrefsDialog/index.vue:109`、`views/monitor/ip-location/index.vue:372`、`views/report/dataset/index.vue:322`、`views/report/view/index.vue:125`、`views/system/scimGroup/index.vue:316`、`views/system/tenant/index.vue:540/561/795`、`views/tool/build/CodeTypeDialog.vue:104`、`views/tool/build/TreeNodeDialog.vue:135`、`views/tool/reportBoard/index.vue:250/456` | **本轮不动**，两个理由都是实测的：① 逐处读 `await` 链的失败归属是必要前置（其中至少 3 处的 try 块内没有任何 `await`，同步 try/finally 不构成拒绝逸出；另有几处 await 的是**自带 catch 的内部 loader**，把它们判成缺陷就是给不会发生的形状编理由 ⑯(c)）；② 权威全量轮正在进行，改任何产品码都会让这一轮的字节结论失效（㊲）。下一批的正确动作：逐处定性 + 把"async 事件处理器里 await 了可拒绝的调用而 try/finally 无 catch"做成**派生采集面的守卫**（与 `busyGateOrder` 同形状），而不是逐页记得 |
| N-140-G | **新鲜度采集面用的是"名字规则"而不是"构建事实"**：`build-freshness.mjs` 排除 `*.test.ts` 与生成的类型目录，于是 `src/utils/listPageSurface.ts` 这类**只被守卫引用、从不进应用模块图**的模块也算"源码变了 ⇒ 必须重构建"。本轮的实测代价是**一整轮 main 全量作废重跑（约 36 分钟）**（见 §4.1 的自曝）                                                                                                                                                                                                                                                                                                                                                                    | 方向是换采集面而不是放宽闸：从构建产物反推"真正进入 bundle 的模块集合"（vite/rolldown 的模块图），用它当新鲜度的面，其余 `src/**` 变更只要求重跑判据本身。**本轮不动它**——改判据本体同样会让已跑完的字节结论再次作废；且"按名字排除"正是 b84 记过的失效形状（名字规则永远落后于事实一种写法），换尺必须先有一条能自证的采集面对账，不能顺手替换                                                                                                                                                  |
| N-140-H | **规则 3（同列同向取反）在当前 15 页没有浏览器可及的触发路径**：`:default-sort` 改由下发参数派生之后，EP 重挂载的轮转基线始终等于"上一次真正下发的方向"，于是 `column.order` 不可能再等于当前参数 —— 盘上变异 D（摘掉规则 3）在 deep M84 上**照常 `✅ 16 / ❌ 0`**（`/tmp/b140_mutD_deep_m84.log`）。它唯一的载体是 `sortDirection.test.ts` 的 ④/⑥ 两条单测 | 两支的分工不同，不是重复：L2 保证"箭头不说谎"（变异 E 那一轮箭头与数据就是两个方向），L1 保证"守卫被放宽或新页面绑静态常量时仍点得动"。留着它的条件是**它的语义有单测钉住**且**不假装被浏览器面覆盖**；反过来现在就删它等于把"15 页之外/未来的绑定形状"交回运气。下一批若把 L2 的守卫判据放宽，必须同时把 M84 的方向判据扩到能命中规则 3 的那一支（例如给某页刻意保留静态绑定并让它进面）——那需要先在产品里造出这个形状，不该顺手做 |
| N-140-I | **`.app-container` 型作用域锚在 deep 套件里还有 94 处，本批只修了被点击数据集点名的 M85**（`grep -cE "clickButton\(page, '\.app-container\|locator\('\.app-container" tests/e2e/deep-e2e.mjs` = **94**；全文含该类名 131 行）。第 3 腿 DOM 兜底按**可见文本**找按钮，所以"锚写错"与"点击合规"在数据集里同形——只有当页面**连该文本都没有**时才露馅（§3.4）。⇒ 这一族的检测面目前是**被动的**（靠某轮出现未救回），不是常驻判据 | 做成主动判据需要"这一页有没有该容器类"的**运行时事实**，而静态守卫不知道每个模块打的是哪个路由；把它做成"每个模块记一份作用域根存在性"要动 runner 的采集形状（与 b89 ㊴ 的 `pageScopeFailure` 同形，但那是 action-inventory 的采集器，不是 deep 的）。**下一批的正确动作**：让 `clickButton` 在 selector 以类锚开头时先探一次"该容器在页面上存在"，不存在 ⇒ 把这条点击记成**作用域坏**（进数据集新字段、归因独立于"未救回"）而不是交给兜底；先量这 94 处里有多少落在没有该类的面板上，再决定是并轨到 `.app-main` 还是逐处改 |
| N-140-J | **长轮次的"活着"目前没有判据，只有人工前置**。本轮的两次被打断都归因到 Windows Modern Standby 回收后台进程（前言 ⑪ 立的案），而现在的对策是收口期手工起一个 `SetThreadExecutionState` keep-awake 进程 —— 它**不被任何东西检查**：忘记起、起了又退出、或换成台式机息屏策略，症状与"套件自己不稳"逐字节同形（`run-detached --wait` 只会返回"进程没了"，那个 0 按定义也只是"可以去读日志"） | 做成判据要先回答"检查什么"：判据脚本没法阻止主机睡眠，只能判"这一轮的日志里有没有一段静默 + 恢复瞬间成簇超时"（那是 `backendlog` 的 `detectStalls`，已有）与"启动时 keep-awake 是否在跑"。后者需要一个跨会话的稳定标识（文件名/注册表/命名事件）并让 `run-detached.mjs` 在启动路径上探一次 —— 探不到 ⇒ **EXIT=2 UNRUN 并写出需要的动作**（⑳ 的第三种结局），而不是判红产品。下一批做，且必须先量"忘记起"的真实频率再决定是闸还是提示 |
| N-140-K | **声明册的 `source` 锚点判的是"这一行像代码、且看不出任一周期的形态"，不判"这一行确实属于该 key 的那次轮询"**。把两条轮询的行号互换（服务器页那条指到健康页、健康页那条指到服务器页），两支都能通过 —— 因为两侧都是真实的周期取数代码行 | 要把锚点判成**归属**，必须把 key 的 `METHOD /path` 与锚行所在调用的**请求路径**对上，而路径写在 `src/api/**` 那一层（锚行只有函数名，如 `refreshServerInfo()`）⇒ 需要一次跨文件解析（调用点 → api 导出 → 路径字面量）。可行（本仓 api 层形状统一），但它是**另一把判据**，先例是 `blobTimeout.guard` 的跨仓对账口径。本轮落"内容腿"是为了让"指到注释 / 指到空行 / 指到与周期无关的行"这三种最省事的失效形态先红；归属这一维按实登记 |
| N-140-L | **投影锁的 Model 契约证据取的是签名字样，不是类型事实**：`model_contract =` 本条所在函数签名含 `Model`。它足以挡住"service 侧顺手读整行"（变异 D 那一支当场红），但挡不住反方向 —— 仓储里某个签名带 `Model` 的函数，若它其实只把结果 `.len()` 一下而从不返回 `Model`，会被放行 | 判"这个函数的产出类型真的是 `Vec<Model>`"需要类型级信息，而 `syn` 只 parse 不 resolve（跨 crate 名称解析的代价与脆度都高）。现取的折中是**方向严格不放松**：两个条件缺一即报（在 `src/repository/` **且** 签名含 `Model`），并把两个布尔值一起打进文案让人能复核。下一批要收紧的正确动作是给"仓储返回 `Vec<Model>` 的函数"做一份由 `sea_orm::Model` 导入派生的**事实清单**、与签名字样做集合差 —— 而不是删掉这一维 |
