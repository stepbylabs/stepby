# 质量批次 b174 台账（2026-11-10）

轮次：**增量轮**（全量轮排在 b180；本轮只跑变化面 + 影响面 + 收口静态与数据面）。
变化面三族：**录制回放启动的「读-判断-写」原子化 + 陈旧 running 孤儿回收**（后端）、**类型债 395 → 316（−79，−20%）**（前端）、**跨仓契约两处「加了 Vo 没透传 / 没下发」**；另有浏览器能力通道的三处空值收口（canvas ctx、主题色归一、EP 上传 ref）。

## 1 家族分析与根修

### 1.1 回放启动：并发闸与孤儿回收（后端）

**立案的两种相反形态，共用一条因果链**：

1. **并发双发都能通过**：b172 落地的 `find_running_run_of` 409 守卫是「读一次 → 判断 → 再写」，两次 `start` 之间没有事务/锁/约束兜底（AGENTS A.1 b129 的判据三条同时成立：无原子兜底 + 并发下产生用户不可自行修复的重复副作用 + 修法只能是让判断与写成为同一个原子决定）。两条 `POST /tool/recording/{id}/replay` 在毫秒级同时到达时，各自读到「没有 running」⇒ 各建一条任务、各落一条运行行。
2. **崩溃留下 running 孤儿，且永远没有清理通道**：任务体在「已落运行行、未到终态」之间被进程杀死（或迁移/重启），该录制的 running 行永久在库 ⇒ 之后**每一次** start 都 409「已有回放正在运行（运行 #N）」，而那个运行号对应的任务早已不在跑、也没有任何入口能让它结束。用户唯一的出路是改库。

**落法（单一闸 + 惰性回收，两件事都必须做）**：

- `common::write_guard::recording_replay_key(recording_id)`：按**录制**分片（`recording_id` 是全局主键，平台代管与租户自管天然落同一条键）；分错键就等于没有互斥（b129 第二条铁律）。
- `start` 改为 `with_write_guard(store, &key, REPLAY_START_LOCK_TTL_SECS=30, || ServiceError::new(429, tr!("error.common.concurrent_conflict")), self.start_locked(..))`：**闸覆盖整个「读 running → 建任务 → 落运行行 → 提交」窗口**，业务闭包报错也释放，存储不可用 fail-closed 503（`write_guard` 既有语义）。
- `start_locked` **闸内**重读 running；「真在跑」与「陈旧孤儿」由 `running_run_is_stale(started_at, now)` 分档：
  - `None`（运行行时间读不出来）⇒ **按陈旧处理**（"取不到"不得读成"正在跑"，与 `NaN > 容差` 恒 false 同族）；
  - 未来时刻 ⇒ **不陈旧**（时钟回拨/跨机偏差下不得回收一条刚建的行）；
  - `age >= STALE_RUN_AFTER_SECS`（= `REPLAY_BUDGET_SECS + 180`）⇒ 陈旧；边界取 `>=`（恰好等于阈值即回收，由单测钉住）。
- 陈旧回收**保留证据**：`update_run(status='failed', finished_at=now)` + `task_service.fail_task(stale_task_id, "回放已被系统回收：…")`，**不删除**运行行与任务行——崩溃前的计数与明细是归因材料，删掉等于把"这轮留下了什么"变成不可复盘。
- **为什么是惰性回收而不是启动扫描**：多副本共库时，启动扫描会把「另一副本正在跑」误判成孤儿（除非再加 owner 心跳）；而「同一录制的下一次 start」是必然发生且**恰好就是受害入口**的点，在那里按「预算 + 180s」判定，单副本/多副本都成立。把这条取舍写进 `repository/op_recording.rs` 的注释，而不是留在脑子里。

**判据（三层，各自可证伪）**：

- 单测 `stale_running_run_verdict_is_boundary_exact`：`None` / 未来 / 恰好阈值 / 阈值前一秒 四档。
- 形状锁 `start_is_the_only_entry_into_the_replay_guard`：`start_locked(` 恰 2 处（定义 + 唯一调用）、`with_write_guard(` 恰 1 处、`recording_replay_key(` 恰 1 处、`start` 函数体内**必须**同时出现闸与键、且**不得**出现 `find_running_run_of(`（防止有人在闸外偷读一次当快速失败路径——那会把原子性重新拆掉）。
- 集成三条：闸被占用 ⇒ **429 且零落库**；running 存在 ⇒ **409 且消息点名运行号**；陈旧 running ⇒ 下次 start **回收后照常建行**。
- **盘上变异**：摘掉 `with_write_guard`（保留 `start_locked`）⇒ 形状锁红（期望 1 处，实测 0 处）**且** `test_replay_start_rejected_while_guard_held` 红（`left: 200, right: 429`），两条腿同时受力；还原后 `b174_guard_targeted.log` 11 条 write_guard 用例全绿。

### 1.2 类型债 395 → 316（−79，−20%；两段 -53 / -26）

**逐族根修，不做"整体 any 化"**：

| 族 | 落法 |
|---|---|
| 模板 `scope.row` 取不到 Vo 字段 | 模板内 `scope.row as <Vo>` 收窄（25 个视图约 55 处；不改 `useCrudTable` 泛型契约，避免"修一处、动 30 页") |
| 主题色可空 | `utils/theme.ts::normalizeThemeColor` 单一出口：`#RGB` 展开成 `#RRGGBB`、非法与 `null` 回落 `DEFAULT_PRIMARY_COLOR`；store 初值与**每一个写点**都经它，`handleThemeStyle` 只消费归一后的值 |
| EP 上传组件的 ref 类型 | `Editor` 的 `useTemplateRef<HTMLElement>('uploadRef')`（挂载点是组件内部的 DOM `<i>`，运行时根本不是组件实例）；`ExcelImportDialog` 的 `uploadRef.value!.submit()` 以结构存在性与 `visible` 同挂为前提 |
| OAuth provider 类型 | `EnabledOauthProvider.providerType` 与后端 Vo 同步（见 §1.3） |

- 判据：`check-vuetsc.mjs` 活性探针 **2/2** 命中（vue 与 pinia 各一枚，失明时计数会暴跌——不先证明"量得到"就不许解读"变少了"）；逐文件条数只许降；`--update-baseline` **先比后写**落盘 **316 条 / 101 文件**（上一断面 342，再上一段 395）。
- 清零的 5 个文件：`views/ai/panel`（1）、`views/flow/designer`（5）、`views/monitor/cache/CacheStats`（1）、`views/monitor/pat`（3）、`views/system/user/profile/passkeys`（1）——工具对"基线里的文件本轮零错误"只打 ℹ（那是修好了，不判红）。
- 剩余 316 条按族挂账 **N-174-A**（`TS2322=247` 为主）。

### 1.3 跨仓契约：加了 Vo 没透传 / 没下发

- **`deptName`**：`GetInfoVo` 加了 `dept_name`，而 handler 侧 `GetInfoResult` 是**另一份字段清单**，没有同步 ⇒ 前端 `res.deptName` 永远 `undefined`（类型层还声明成可选，缺陷完全静默）。修法是两层同时：Vo 构造（`vo.dept.as_ref().map(|d| d.dept_name.clone())`）+ Result 透传；集成断言 `deptName == "研发部门"`（admin 的 `dept_id=103`）。
- **`providerType`**：公开 OAuth 列表 `EnabledProviderVo` 补 `provider_type`，**两个构造点都补**（`list_enabled_providers` 与 `begin_oauth`）——只补一处会让"登录页能用、列表页缺字段"，这是同一字段的第二份真相。集成断言 `providerType == "github"`，并把 `providerCode` 故意写成 `it_oa_github`：**证明该字段不是从 code 反推出来的**。

### 1.4 浏览器能力通道与空值（三处）

- `views/lock.vue`：`canvas.getContext('2d')` 可以返回 `null`（内核裁剪/资源耗尽）⇒ 粒子装饰的失败**不得阻断锁屏聚焦**，守卫后直接 return。
- `ThemeEditor` 的取色器可以给出 `null` 与短写法 ⇒ 全部经 `normalizeThemeColor`（§1.2）。
- `Editor` / `ExcelImportDialog` 的 ref 类型（§1.2）。
- 依据是 AGENTS 前言 ㊹/㊺：浏览器给的能力是**会抛错/会返回 null 的通道**，守卫要覆盖"存在但会失败"。

### 1.5 后端连带

- `repository/op_recording.rs`：`find_running_run_of` 的注释改写——「同一时刻至多一条」由启动闸保证；孤儿由下次 `start` 按 `STALE_RUN_AFTER_SECS` 回收；调用方必须区分「真在跑」与「陈旧孤儿」。
- `handler/sys_task_handler.rs`：仅 rustfmt 折行（无行为变更）。

## 2 连带修复（守卫与门禁逼出来的）

1. **`main.mjs` F158 的清理恢复请求**：原先用 `auth` 头去 `PUT /system/profile/pref`（JSON 体），缺少 `Content-Type: application/json` ⇒ 恢复请求可能 415/解析失败，而它被 `.catch(() => null)` 吞掉，属"清理是卫生但不能静默失败"的一族；改用本套件既有的 `jsonHeaders`。
2. **`oper-log-allowlist.json` 新增两条设计内负路径**（逐条自足理由）：
   - `POST /tool/recording/{id}/replay` ⇒ 409「该录制已有回放正在运行（运行 #N）…」：F158 ⑲ 并发守卫负路径（b172 落地、b174 收进 `write_guard` 原子窗口），每轮必打 ⇒ **不挂 `producer`**（一旦哪天不再命中就必须红）。
   - `PUT /system/profile/pref` ⇒ 404「录制不存在」：F158 ⑰-d「删录制后下一次真实业务写自动摘徽标」的负路径，同样每轮必打。
   - 首轮 `[404] /system/profile/pref` 曾被当成可疑信号；经 grep + 日志凭证核对是**上述设计内负路径**（`put2=404 badgeGone=true`），不是缺陷，探针未复现也由此解释。
3. **`scripts/tenant-audit-allow.json` 收口 b172 遗留**：b172 落地 `find_run_by_task` 时没跑 `tenant` 门禁，候选积压到本批 `--full` 才 surfaced。逐条回代码复核：repo 层刻意不带租户过滤（与 `find_run` 同风格），租户归属由**唯一生产调用点** `replay_ref_by_task` 两道闭合（先按 `tenant_scope` 过滤 run 行 ⇒ 跨租 404 不泄露存在性；再经 `recorder.detail(.., tenant_scope)` 过录制本体闸门）。登记 `queries` + R9 `callSites` 各一条，理由逐条自足；**登记后复跑确认命中**（候选 12 → 8、差集 0）。
4. **`docnum` 的现行 action 行断了两批**：AGENTS 动作清单行自 b172 起写成 `**b172 定向批**（…`（`ACT_AGENTS_HEAD` 要求 `**b<批次> …：`，120 字符内必须出现冒号），于是「页面数 / 动作数 / backlog」三个抽取项连续两批报"现行行未匹配"。本批改写为 `**b174 定向批全站复跑：71 页 / …` 形态，三项恢复命中——判据没有放宽，是文档写法回到判据能读的形状（⑯(c) 的反面：不是给不可能的形状加豁免）。
5. **TESTING.md 类型门禁自检条数过期**：写着"`--selftest` 22 条双向"，而工具自打是 **41 条**（b154 扩过，文档没回写）。本批按工具实测改 41。
6. **收口期四把判据/文档缺陷（全部按根修，未加豁免、未放宽阈值）**：
   - `mdtable` 两处未转义竖线：`AGENTS.md` 前端类型门禁行 b173 历史段里的 `number|undefined` / `number|null` 把 3 列撑成 6 列；`quality-batch-173-2026-11-08.md:14` 表格单元里的 `modelValue: number | null` / emit `number | undefined` 同理（b173 预先存在的缺陷）。均改为 `\|` 转义。
   - `assertscan` 抓到本批新写的 `catch(() => true)`：`main.mjs` F158 ⑰-d 原写 `!(await indicator.isVisible().catch(() => true))`，属"读不到可见性即当成已消失"的异常即通过形状；改为三态轮询（`catch(() => null)`，仅 `visibleNow === false` 算证伪，未证伪继续轮询 12×300ms），失败方向 fail-closed。
   - `ncite`/`ncitesynth` 报 `N-172-A` 未在册：引用侧有 `write_guard.rs:47` 与 `write_guards.rs:317` 两处，而 b172 台账把它写成普通 bullet；按判据的定义形状（加粗段）改写为 `- **N-172-A** 新立：…`，未放宽登记判据。
   - `docnum` 6 处漂移（AGENTS/TESTING 各 3 项）随文档同步一并归零，见 §3 文档面。

## 3 验证（权威读数一律取在最终字节上）

**产物与进程**（㊲ 的前置）：

- 前端产物 `stepby-axum/frontend-dist`：17:28 构建，入口 `index-BWsoc9ZV.js` / **163,286 字节**（`stepby-vue/dist` 同内容）。
- 后端 exe：17:32 重建；`:8080` 由 **PID 3472** 承载 `D:\Projects\stepby\stepby-axum\target\debug\stepby-axum.exe`（CreationDate 17:32:10，与 exe mtime 同源）。
- main / deep / a11y / actgate 四路段首预检**同读该 chunk**（㉕ 的取证形态），F158 最终一把（10:09Z）亦同。
- 钩子口径先手跑：`eslint --fix` + `prettier --write` 覆盖全部改动文件，**md5 逐文件比对 0 处变化** ⇒ 被测字节 = 待提交字节（㊲ ①）。

**后端**：

| 判据 | 读数 |
|---|---|
| `cargo test -j 4 --lib` | **2339 passed / 0 failed / 1 ignored**，180.51s（`D:/tmp/b174_libtest_final.log`） |
| 逐名对账（`libtest_diff.py`，UTF-8） | **新增 5 / 消失 0**：`integration_tests::write_guards` +3（闸占用 429 / running 409 / 陈旧回收）+ `service::op_recording_replay::tests` +2（边界判定 / 形状锁）；`对账通过：passed=2339 failed=0 ignored=1` |
| `cargo fmt --all -- --check` | EXIT=0 |
| `clippy -j 4 --all-targets -- -D warnings` | EXIT=0（`D:/tmp/b174_clippy.log`） |
| `RUSTDOCFLAGS="-D warnings" cargo doc --no-deps --document-private-items` | EXIT=0（`D:/tmp/b174_docgate.log`） |
| `-p governance` / `-p migration` | **24** / **15** passed |

**前端**：

| 判据 | 读数 |
|---|---|
| `vitest run`（最终字节） | **273 文件 / 2704 例**，67.80s（`D:/tmp/b174_vitest_final.log`） |
| `eslint`（含 `--fix`） | EXIT=0 |
| `check-vuetsc.mjs` | **316 条 / 101 文件**，探针 **2/2**；`--selftest` **41 条双向**；基线已落（342 → 316） |

**浏览器面（变化面 + 影响面）**：

- **main 子集**：受影响 **23 功能 + F0 = 190/190 通过、❌0、6 SKIP**（`D:/tmp/b174_main_subset.log`，09:38:48→09:43:55Z；逐条 `✅ PASS [功能]` 184 + 正文 SKIP 6 = 190，报告块把 6 条 SKIP 各复述一遍，聚合前剔除同形行）。6 条 SKIP 逐条对因：功能 2 scheduler 无运行时兜底 API、功能 118 ×2 无 SCIM 凭据/组数据、功能 119 无组数据行、功能 129 ① 原头像为空、③ `auth.webauthn` 能力位关——均属 b103/b127/b134 起的既有数据·前置族，不是本批新形状。
- **F158**：**21/21**（20 判定 + F0，`D:/tmp/b174_main_f158_final.log`，10:09:02→10:09:46Z，入口 `index-BWsoc9ZV.js`）。⚠ 06:02/06:29 两把跑在旧产物 `index-B74uET3I.js` 上，只作过程记录、**不作为本批权威读数**（㊲：权威轮测的字节必须等于最终提交的字节）。收口期 ⑰-d 判据改写（`catch(() => true)` → 三态轮询，见 §2.6）之后在**最终判据字节**上复跑，同为 **21/21**（`D:/tmp/b174_f158_recheck.log`，10:23:31）⇒ 判据改动没有改变结论，权威读数取最新字节那一把。
- **deep 定点 3 模块（M1/M88/M90）**：**194✅ / ❌0 / 0 SKIP**，141.8s（`D:/tmp/b174_deep_subset.log`，逐模块 86 + 71 + 37；`full=false / modulesPlanned=modulesAttempted=3`）。选这三块的依据＝改动面：M1 覆盖用户/角色/菜单/文件（`getInfo.deptName` 的消费面）、M88 覆盖写入端点（回放启动与 429/409 的负路径）、M90 覆盖录制链（详情抽屉与运行行）。
- **a11y 全站**：**71 路由 / PASS=710 / FAIL=0 / RECORDS=710**，正文「未发现无障碍问题」（`D:/tmp/b174_a11y.log`）。
- **actgate 全站**：**71 页 / 463 动作 / 覆盖 462（99.8%）/ 点击证据 395（85.3%）/ backlog 42→42 / stateLocked 26→26 / 行内动作面 98.5%（Σt=65）/ 71:71 页落定**，`✅ 逐页明细与基线完全一致`（`D:/tmp/b174_actgate.log`；最慢 `/tool/swagger` 3729ms，通道=请求静默 71 / 时间兜底 0，数据事件 1285 次、下溢 0 次）。**刻意不跑 `--update-baseline`**：承诺面一字未动，把一次数据态签成更松的承诺正是 ㉗ 禁的那件事。
- **F158 的 404**：⑰-d 设计内负路径（见 §2.2），不是缺陷。

**文档与判据面**：

- 文档族 **20 把**（`mdtable` / `headingsynth` / `heading` / `entrygluesynth` / `entryglue` / `dupsynth` / `dupdoc` / `mdsurfsynth` / `mdsurfface` / `docdeltasynth` / `docdelta` / `docnumsynth` / `docnum` / `recoversynth` / `recover` / `assertscan` / `ncitesynth` / `ncite` / `eolsynth` / `eolcheck`）：**PASS 20 / FAIL 0 / UNRUN 0**（`D:/tmp/b174_docfamily2.log`，15s，20 条 `--- <name> EXIT=0` 逐条回数）。关键读数：`docnum` ✅ 22 项 + 派生 1 组一致；`mdtable` 0 处；`assertscan` 面 20 个 `.mjs` / 合计 **0 处：0 → 0（+0）**；`ncite` 引用面 41 编号 / 157 处、定义面 221 条在册、**未在册引用 0 个**；`eolcheck` 三仓行尾全等于声明。

**数据面与日志面**：

- `tenant-audit --full --gate`：**565 文件 / 候选 8 条（R6=1、R8=7）/ 基线差集 0 ⇒ PASS**（`D:/tmp/b174_tenant.log`）。采集面 562 → 565 的 +3 **不归给本批**：本批 `stepby-axum/src/**` 零新增文件（`git status` 只有 10 个修改），差额来自 b157–b173 之间新增、而期间没跑过 `--full` 的生产文件——聚合数可看不可分，不硬编成因（78(h)②）。
- `click-failure-audit --gate`：**PASS**（读两份全量断面：形状 5 类 / 失败 8 条 / 未被救回 1 条已登记 / **未登记 0 类** / 全部被救回 4 类；两路探针 OK）。
- `backend-log-audit`：窗口 `09:38:00→10:04:00Z`，窗口内 **465** 条（INFO 458 / WARN 6 / ERROR 1；全文件 1075、窗口外 610 不参与判定）/ 扫描 7 / 已登记 7 / **未登记 0** / **非 tracing 行 0** / 整机停顿 0 ⇒ 与 b170 全量轮自证窗口（2026-11-08 04:31–05:23Z）**不相交**（窗口内只有分段轮 3 模块 / 09:55:47–09:58:15Z）⇒ 按 ㊱ **诚实 EXIT=2**：不是通过，也不是产品红。
- `oper-log-audit`：同窗口 **144** 条操作 / 失败 **28** / 已登记 28 / **未登记 0** / 允许表未命中 61（按口径闸跳过）⇒ 同样 **EXIT=2（UNRUN）**，原因同上。需要的动作是"跑一轮**全量** deep-e2e（分段轮不算）"，这一句由工具自己给出。

## 4 剩余挂账

- **N-174-A**：类型债剩 **316 条 / 101 文件**（`TS2322=247` 为主）。清零 5 个文件；下一批继续按族收敛，不动"整体 any 化"。
- **N-174-B**：陈旧 running 只做**惰性回收**，没有后台巡检。若某录制长期不再被启动，孤儿会一直留在 running（只影响该录制的再次启动，不影响其它链路）。要做启动扫描的前提是「单副本」或「owner 心跳」，本批不做，理由写在 `repository/op_recording.rs` 注释里。
- **N-174-C**：`tenant-audit --full` 采集面 562 → 565 的差额未逐枚归因（b157–b173 之间没跑过 `--full`；本轮只如实取数）。要可归因得让报告存逐文件集合，属判据扩张，另行立项。
- **N-174-D**：回放的 409/404 两条负路径已登记；409 那条**不挂** `producer`（F158 ⑲ 每轮必打），404 那条同样每轮必打（⑰-d 每轮执行），两者一旦不再命中就必须红——这是刻意的，不挂条件型豁免。

## 5 悬挂提交审计

- 三仓提交：`stepby-axum` `93073e7` / `stepby-vue` `49f714c` / 根仓 `90c63d6`（台账与指针）+ `d4bda80`（审计收口）+ 本行所在的补记提交；每次提交的 `git write-tree` 与提交后 `HEAD^{tree}` 均**逐字符相同**（㊲：钩子在提交时一字未改）。
- 首轮 `python -X utf8 scripts/dangling_audit.py`：根仓 0 / axum 0 / vue 4 枚不可达提交 ⇒ 判红「新增 1 枚」= `c8c9199`（`WIP on main: 46e14ef`，两父形状：第一父＝提交前 HEAD `46e14ef`，第二父＝其 index 提交），即本次 `49f714c` 提交时 lint-staged 留下的备份。
- 定性（整树树哈希尺）：`c8c9199^{tree}` = `07a724d7b639a8e00518436d8323bb19c333598e`，与提交后 `HEAD^{tree}` **逐字符相同**；`git diff --name-only c8c9199 HEAD` **空输出** ⇒ 结构上不可能携带任何未提交内容（本批提交前已按钩子口径先手跑 `eslint --fix` + `prettier --write`，40 文件 diff 哈希 `b4ab88dd…` 前后不变，钩子无事可改）。
- 归档：`git commit-tree HEAD^{tree} -p 221c9fd -p c8c9199` 生成新 tip `fb233a8`，`refs/archive/lint-staged-backups` 前移；`archived` **118 → 119 枚**、`dispositions` **121 → 122 条**。证据先写入 `dispositions` 再走 `--update-baseline`：首跑被「已归档但没有合格证据」拒绝，按提示补齐后落盘——登记通道本身在起作用，不是提示没有动作通道。
- 复跑三仓：`根仓 0 / stepby-axum 0 / stepby-vue 3 枚`（全部在册：`4c3689d` 作废包装、`b4cf85f` 历史归档、`84e032f` 已定性），`✅ 无新增不可达提交`；**未执行任何不可逆清理**（`git gc --prune` 一律禁止，b86 N-5）。
- 日志：`D:/tmp/b174_dang1.log`（首轮判红）、`D:/tmp/b174_dang_update2.log`（登记落盘）、`D:/tmp/b174_dang_final.log`（复跑 PASS）。
