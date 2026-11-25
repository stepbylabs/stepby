# 质量优化台账 b337（2026-11-26，第 110 轮全量测试）

## 1 起点与基线

- 起点：根仓 `fb4489c` / axum `5e34edc` / vue `6c114ea`（b336 终态，三仓均已提交）。
- 门禁数 **124**（`run-gates.py --count` 实测；本轮无增删）。
- 本轮性质：**全量测试轮**（按"每十轮全量"，b328 第 100 轮 → 本轮）+ 承接 b336 挂账三项 +
  前端交互深审五项 + 审计链锁一致性一项 + 全量跑抓出的门禁解码缺陷一项，共落地 **10 项**。

## 2 承接 b336 挂账：三项全部回码立案

b336 台账 §4 挂了三项"需先回码再动手"的候选。本轮逐条核实，**三项全部成立**（不是误报），
且都能给出可构造的失败序：

| 挂账项 | 回码结论 | 失败序（可构造） |
| --- | --- | --- |
| 定时任务启停与调度器同步 | 成立（`sys_job_service.rs` 四处写入口） | A 暂停 + B 恢复并发：DB 写序与前缀动作序相反 ⇒ 界面显示运行、调度器无此任务（永久不再触发）；反向则暂停后仍在跑 |
| SSO client secret 并发轮换 | 成立（`sso_service.rs::rotate_client_secret`） | 两请求同读 `H0`：A 写 (H1,H0) 返回 S1，B 写 (H2,H0) 返回 S2 ⇒ **S1 既非当前也不在双密钥期**，配了 S1 的 RP 立即断服，两个请求都回 200 |
| L3 租户导航改父成环 | 成立（`sys_tenant_nav_service.rs::edit` 无树写闸） | A→B 与 B→A 两个 `edit` 各自上溯到根判"无环" ⇒ 成环；读侧钳制静默回退两行的 L3 覆盖，`count_children` 又让双方互相挡住删除 |

## 3 逐项落地与四维度横查

### 3.1 任务写入口：状态 CAS + 「DB 写 → 调度器动作」单闸

- **命中点**：`src/service/sys_job_service.rs`（`add_job:439` / `edit_job:546` / `delete_jobs:678` /
  `change_status:761`）。
- **缺陷**：原 `change_status` 是"读旧态 → 无条件 `UPDATE status` → 按旧态分支动调度器"。
  `UPDATE` 不校验期望旧态 ⇒ 两个并发启停都以为自己是跃迁发起方；DB 写序与调度器动作序可以
  相反（`add_job` 先于 `remove_job` 执行完）⇒ 终态出现"界面显示运行、调度器里没有该任务"
  （任务自此不再触发，直到进程重启）或"界面显示暂停、调度器仍在跑"。
- **修复（两层，缺一不可）**：
  1. **单行状态机用 CAS**：`cas_job_status`（`sys_job_service.rs:859`）——
     `UPDATE sys_job SET status=?,update_time=? WHERE job_id=? AND status=? AND del_flag='0'`，
     `rows_affected==1` 才算跃迁成功；落败方重读，已是目标态则幂等返回，否则 **409 +
     `error.job.status_conflict`** 让用户刷新。
  2. **两阶段配对用进程内单闸**：`JOB_SCHED_GATE`（`sys_job_service.rs:39`）包住
     "读旧态 → 写库 → 动调度器"整窗。CAS 只能保证**行**的原子性，保证不了"谁最后改 DB、
     谁就最后动调度器"；而调度器是进程内对象，进程内互斥即可，不需要分布式锁
     （各实例各一套调度器，跨实例收敛靠启动装载与备份恢复 resync）。
  - 为什么用单把而不是按 `job_id` 分片：任务表是管理面低频写，临界区只有一次事务 + 一次
    内存调用；`delete_jobs` 是多键场景，分片锁还要排序加锁才不会死锁，复杂度换不到吞吐。
- **同类横向检索**：① 同一判据：全仓"按旧状态分支动外部资源"的写入口只有任务这一族
  （调度器是唯一进程内可变资源）；② 同一入口：`add_job/edit_job/delete_jobs/change_status`
  四个入口全部接线（形状锁逐入口钉住，变异自检）；③ 同一渲染分支：前端任务页启停按钮的
  `409` 走统一错误出口，无需改；④ 共享工具：新增 `cas_job_status` 仅本服务使用。
- **判据**：`cas_job_status_only_wins_from_expected_state`（真库：陈旧快照落败 / 匹配成功 /
  重复跃迁落败 / 软删行不命中 + 终态回查）；`every_job_write_holds_the_scheduler_gate_before_db_access`
  （四入口 `with_write_guard` 位置 + 变异自检）；`change_status_uses_cas_before_touching_scheduler`。

### 3.2 SSO client secret 轮换 / 结束过渡期：期望摘要 CAS

- **命中点**：`src/service/sso_service.rs::rotate_client_secret:2597`、`clear_previous_client_secret:2670`。
- **缺陷**：轮换是"读整行 → `update` 整行"。并发两次轮换时后写者把 `previous` 覆盖成同一份
  `H0`，先返回的那把明文**既不是当前密钥也不在双密钥读取期**；`clear_previous_client_secret`
  并发时还可能清掉刚写入的过渡密钥（旧密钥立刻失效、RP 断服）。两个请求都返回 200。
- **修复**：新增 `update_client_if_secret_unchanged`（`sso_service.rs:2651`）——
  `UPDATE sys_oauth_client … WHERE sso_client_id=? AND client_secret_hash=?` 的 CAS，
  影响 0 行即 **409 + `error.sso.secret_conflict`**；两条路径共用同一把 CAS（清空过渡期也
  必须验"当前密钥没被换过"，否则会抹掉新一轮刚写的 previous）。
- **为什么不用 `SELECT … FOR UPDATE`**：SQLite 方言不生成 `FOR UPDATE`，测试环境无法证伪
  （与 `write_guard` 文档 b129 同一条取舍）；单行状态机用条件更新在三方言同形。
- **同类横向检索**：① 同一判据：全仓"读整行 → 整行 update"的密钥类写入口——PAT 轮换走
  `pat_service` 的独立实现（b320 已按用户写闸保护），SSO 是唯一遗漏；② 同一入口：轮换与
  结束过渡期两条路径同 CAS；③ ④：`SysOauthClient` 的其它写入口（增删改）不涉及
  `client_secret_hash` 的并发语义。
- **判据**：`stale_rotation_loses_the_cas_and_keeps_the_winner_secret_valid`（真库：两个请求
  持同一份旧摘要 H0，A 跃迁成功、B 必须落败；回查胜者 current/previous 原样、`update_by`
  无落败方痕迹）+ 既有集成链路 `test_sso_d9_client_secret_rotation_dual_key_read_period`
  （顺序轮换的双密钥语义）复跑。

### 3.3 L3 租户导航树写闸（add / edit / remove 三入口）

- **命中点**：`src/service/sys_tenant_nav_service.rs::add:486` / `edit:585` / `remove:651`；
  新键 `src/common/write_guard.rs::nav_tree_key:81`。
- **缺陷**：`ensure_parent_valid` 是"读全表 → 内存上溯"的 check-then-act，校验与 `nav_repo.update`
  之间无互斥 ⇒ 双向改父成环。另两条同族路径：`add` 的父级校验通过后父行可被 `remove` 删掉
  （子行挂在已删父下）；`remove` 的 `count_children` 之后可并发挂上子（条件删除虽能拦，
  但 `add` 侧没有互斥，最终留下不可达孤儿）。
- **修复**：`nav_tree_key(tenant_id)`（与 `menu_tree_key` / `dept_tree_key` 同构，按租户分片），
  三个写入口统一改成"公开方法抢闸 → `*_locked` 实现"，闸覆盖"父级校验 → 查重/复活 → 落库"整窗；
  构造器新增 `store` 字段（`state.rs:374` 装配点同步）。
- **收口期自审补的一处（同族遗漏）**：`edit` / `remove` 原本在**闸外**取行快照（只用来算分片键），
  闸内直接拿它当 UPDATE 基线 ⇒ 闸只串行化了写序、没串行化"读的时点"：A 改排序与 B 改显隐并发时，
  后进闸者的 `into_active_model()` 会把先进闸者刚写的列按旧值回写（丢失更新）。
  现改为闸外快照只算键，`edit_locked` / `remove_locked` 进闸后按 `scope + id` **重读**再判定
  （删除侧顺带把"等闸期间已被删"从"有子节点"纠正为 `not_found`）。
- **同类横向检索**：① 同一判据：树形防环闸三处现已齐（menu 全局 / dept 按租户 / nav 按租户）；
  ② 同一入口：`apply_l3_overrides` 读侧环路钳制保留（写侧修好不等于可以撤掉读侧防御）；
  ③ ④：`L3` 的其它写路径（批量排序 `order_num`）不改变父子指针，不参与防环。
- **判据**：`all_nav_writes_hold_the_tree_gate_before_touching_rows`（三入口闸位 + `*_locked`
  只允许被入口调用一次 + 键函数变异自检）；既有 `add_wires_the_retry_helper` 仍绿。

### 3.4 审计链：删除/清理与挂链写入互斥

- **命中点**：`src/service/sys_oper_log_service.rs::lock_chain_for_delete:1418`，
  接线到 `delete_oper_logs:476` 与 `register_anchor_and_delete:687`。
- **缺陷**：`attach_chain_hash` 给行 X 挂链，与"删掉 X 并登记锚点"是**同一行**的两个写者。
  交错序：删除方 SELECT 时 X 的 `chain_hash` 仍是 NULL（判成无链行 ⇒ 不登记锚点）→ 挂链方
  UPDATE 成功（`H_X` 落库）→ 删除方提交，X 消失且无人认领 → 存活行 Y 的哈希按 `H_X` 算，
  verify 却从 X 的前驱 P 直接算到 Y ⇒ **误报 broken**；而 verify 遇错即短路，断点之后的
  真篡改从此永久不可见（审计链最贵的失效不是报错，是"报了错以后再也发现不了真的"）。
- **修复**：删除侧与链写入共用 `lock:oper_chain`（`lock_chain_for_delete`），闸覆盖
  "段切分 → 登记锚点 → 删除 → 提交"；`register_anchor_and_delete` 另在闸内**重算窗口统计**
  （首次统计在归档导出之前，大表可达数十秒，期间 NULL 行可能已被挂链，用旧统计切段会漏锚点）。
  三档语义与 `write_guard` 同口径：链未启用 ⇒ 不加锁照删；存储不可用 ⇒ 503 fail-closed；
  锁被占用 ⇒ 3×300ms 退避后 **429 + `error.oper_log.chain_busy`**（本次一行未删，可安全重试）。
- **落地过程的两处实证（都由全量跑抓出，不是预判）**：
  1. 首版单次抢锁直接 429，导致集成链路 `it_opl_archive_mode_exports_and_downloads` 红——
     `HeldLock` 的释放是 CAS 异步收尾，"记录日志 → 立即清理"会撞上一个还在收尾的键。
     加 3×300ms 退避后转绿（这条不是测试放宽，真实用户就是会写完立刻清）。
  2. 全量并行跑时该用例**再次**红：本模块有 7 个用例会走"段切分 → 登记锚点 → 删除"，
     `lock:oper_chain` 是全局键（集成测试固定 Redis 档，整个二进制共用一套键空间），
     并行时互相把对方挡成 429。按 b336 的分片合并闸同一条处置：**测试侧加
     `OPER_CHAIN_SERIAL` 串行临界区，生产语义（429 + 可重试）一条不放宽**。
- **补偿路径**：闸内重算后窗口已被并发清空时，本次写出的归档对象按与事务失败**同一条**
  路径删除（否则留下不可下载、不受轮转清理的无主对象，b310 同源）。
- **同类横向检索**：① 同一判据：全仓对 `lock:oper_chain` 的写入方只有 `attach_chain_hash`
  与本闸；② 同一入口：手工删除 / 时间范围清理 / 归档清理三条删除路径全部经
  `register_anchor_and_delete` 或 `delete_oper_logs`（既有 `deletes_outside_anchor_orchestration`
  锁钉住"不得绕过编排"）；③ ④：`HeldLock` 单点释放（`high_risk_lock_sites_*` 锁覆盖，测试
  源码同样不得裸 `lock_release`）。
- **判据**：`clean_oper_logs_refuses_while_chain_lock_is_held`（真库：持锁窗口 429 且 0 行被删 →
  释放后清理 3 行 + 锚点尾哈希/模式正确）；`it_opl_archive_mode_exports_and_downloads` 转绿。

### 3.5 一次性凭据对话框：× / Esc / 遮罩三通道全封

- **命中点**：`src/views/system/user/profile/patToken.vue`（PAT 明文 + AK/SK）、
  `src/views/system/oauth/client/index.vue`（client secret）、
  `src/plugins/modal.ts`（新增 `alertSecret`）、`src/views/system/tenant/index.vue:780`。
- **缺陷**：Element Plus 对话框默认 `showClose:true` / `closeOnPressEscape:true`；这两处只写了
  `:close-on-click-modal="false"`，Esc 与右上角 × 仍能关闭。凭据只存哈希、服务端不会再给第二份
  明文 ⇒ 误触即**不可逆的资产丢失**（轮换对已配置旧密钥的 RP 是立即断服）。租户管理员初始密码
  走 `$modal.alertSuccess`（`ElMessageBox` 同样默认 ×/Esc 可关）。
- **修复**：两个对话框补 `:show-close="false"` + `:close-on-press-escape="false"`；
  `modal.ts` 新增 `alertSecret`（`showClose:false` / `closeOnPressEscape:false` /
  `closeOnClickModal:false` / `type:'warning'`），租户初始密码改走它。
- **同类横向检索**：① 同一判据：全前端 grep `initPassword|recoveryCode|初始密码|incident` 类
  一次性凭据展示点——只有这三处（用户重置密码是管理员**自己输入**的新密码，不属此列）；
  ② 同一入口：`$modal` 四个 alert 方法并列，`alertSecret` 是唯一不可关的那一档；
  ③ 同一渲染分支：无。
- **判据**：新增 `src/utils/oneTimeSecret.guard.test.ts`（登记制 + 反查 + 合成双向：只封遮罩
  必报两件、一件不封报三件、三件齐不误报）；`modal.test.ts` 增 `alertSecret` 选项断言。

### 3.6 TaskProgress 的 WS `open` 监听泄漏

- **命中点**：`src/components/TaskProgress/index.vue:250`。
- **缺陷**：`wsService` 是模块级单例，登出只断连接、不清监听器；原代码 `on('open', () => …)`
  是匿名闭包，`onBeforeUnmount` 里拿不到同一引用 ⇒ 摘不掉。每「登出 → 登录」一次多一个孤儿
  监听，第 N 次登录后每次 WS 重连跑 N 遍对账（每遍 2 个 `GET /system/task`），旧闭包还把结果
  写进已卸载组件的 ref。
- **修复**：回调提成具名 `onWsOpen`，卸载时 `off('open', onWsOpen)`。
- **判据**：`index.test.ts` 首例改为"取挂载时注册的那一份引用，卸载必须用它取消"，并断言
  `off('open', …)` 恰好一次。

### 3.7 前端错误页统计：失败态不得冒充"暂无数据"

- **命中点**：`src/views/monitor/frontendError/index.vue`。
- **缺陷**：`loadStats` 的 `catch` 把 `stats` 置 null，模板 `v-else` 渲染 `<el-empty>暂无数据` ——
  接口 500/403/超时与"这 7 天确实没有前端错误"逐像素相同；且 `renderDailyChart()` 在 `try` 内，
  绘图抛错会把已取到的统计一并清空。
- **修复**：统计取数改走 `useWidgetLoad`（与工作台/看板同一实现，三态：从未成功 / 失败但保留
  旧值 / 成功），失败态渲染"加载失败 + 重试"，已成功过再失败时在标题旁标注
  `staleAt`（"显示 HH:mm:ss 的数据"）；`renderDailyChart` 自带 `try/catch`，绘图失败不影响统计。
- **同类横向检索**：① 同一判据：全前端"catch 里把数据置空 ⇒ 与空态同形"的统计卡——本轮
  只此一处（`CacheOverview`/`audit-dashboard` 已有 `chartError`）；② 同一入口：`useWidgetLoad`
  是唯一实现，不新增第二套；③ ④：`statsDays` 仍为常量 7，无分页/筛选联动。

### 3.8 录制回放轮询：卸载即作废票据

- **命中点**：`src/views/tool/recording/index.vue::pollRun`。
- **缺陷**：循环只靠 `replayGuard.isCurrent(ticket)` 退出，而全文件没有卸载钩子作废票据 ⇒
  启动一次长回放后关页签，仍每 1.5s 调 `getRun` 最多 60 次（≈90s），终态还会
  `ElMessage` + `reloadDetail()` + `getList()`（对已卸载组件写 ref）。
- **修复**：`onBeforeUnmount` 调 `replayGuard.invalidate()`（与工作台 `invalidateRun` 同款）。
  不 clearTimeout：`await new Promise(setTimeout)` 的句柄拿不到，代价是最多多等 1.5s，
  换来任何 await 点都能即时收手。
- **同类横向检索**：① 同一判据：全前端 `createLatestGuard` 的轮询循环——`workbench` 已有
  `invalidateRun`，`recording` 是第二处，其余（`task`/`logtail`）挂在全局 store；② ③ ④：无。

### 3.9 表单构建器：未保存离开守卫

- **命中点**：`src/views/tool/build/index.vue`。
- **缺陷**：画布 `drawingList` 只存在内存（无 localStorage、无后端草稿），侧栏跳转 / 关页签 /
  刷新三条路径全无提示。同仓 flow / report 设计器与 `gen/editTable` 都接了
  `useUnsavedChangesGuard`，唯独这个构建器没有（连"清空画布"都做了二次确认）。
- **修复**：`dirtySnapshot` + `useUnsavedChangesGuard`，快照含 `drawingList` 与 `formConf`
  （二者共同决定生成结果），挂载后取基线。
- **同类横向检索**：① 同一判据：全前端 `useUnsavedChangesGuard` 使用点四处齐（report / flow /
  gen / build）；② 同一入口：守卫本身唯一实现；③ 同一渲染分支：无。

### 3.10 门禁自检的 stderr 解码崩溃（全量跑抓出，门禁基础设施）

- **命中点**：`scripts/view_reachability_selftest.py::run`、`scripts/view_reachability_scan.py`、
  `scripts/py_console_discipline.py`（另 10 份只切 stdout 的判据脚本）。
- **缺陷**：扫描器只把 **stdout** 切到 UTF-8，而两条 FATAL（采集面下限、源文件不可读）都走
  **stderr**，在管道上仍按 ANSI 码页（GBK）编码；自检的 `run()` 用 `encoding="utf-8"` 捕获，
  读到 GBK 字节即 `UnicodeDecodeError`（reader 线程直接死掉）⇒ **输出变空串** ⇒ 两个变异夹具
  被误报成"未 FATAL"。方向最坏：判据其实跑了、也真报了 FATAL，但证据被解码器吃掉，
  读起来像"判据本身失效"。
- **为什么全量轮才暴露**：这是**执行通道**属性，不是代码回归——同一份脚本在 `PYTHONUTF8=1`/
  控制台直连时正常。门禁必须对这种输入断面有结论，而不是"我这台机器上是绿的"。
- **修复三层**：
  1. 扫描器 `stderr` 同口径 reconfigure；
  2. 自检 `run()` 用 `[sys.executable, "-X", "utf8", SCAN]` 强制子进程 UTF-8，并 `errors="replace"`
     ——万一还有非 UTF-8 字节，它变成可见的 `�` 而不是空串（"取不到数不得读成没有"）；
  3. `py_console_discipline` 新增 **R2b：stderr 也必须有守卫**（直接 reconfigure / TextIOWrapper /
     同一个 `for` 循环两条流三种写法都认），并修一个统计口径缺陷：`with_non_ascii` 原来只在
     "零违规"时补算，有违规时自检拿 `None` 比下限，把真违规淹没成"采集面可疑"。
- **实现取舍（两处踩过）**：① stderr 判定不能用"循环后 N 字符内出现 reconfigure"的窗口——
  `run-gates.py` 的 for 与调用之间夹着 6 行注释，窗口要么漏判要么误吞文件末尾无关调用；
  改用 **AST** 找 `for … in (sys.stdout, sys.stderr)` 且循环体含 `.reconfigure`。② AST 不能喂
  `code_only` 视图——字符串被抹成空白后 `encoding=     ,` 是语法错误，所有 for 写法会被
  误判成"没有守卫"（本轮实测）；AST 直接解析原文即可天然忽略注释/字符串。
- **同类横向检索**：① 同一判据：按新 R2b 重扫全仓 **52 个判据脚本**，命中 **12 份只切 stdout**
  （`config_structure_audit` / `dialect_audit` / `doc_dup_guard` / `helm_nginx_conf_render_check` /
  `helm_render_matrix` / `helm_values_audit` / `libtest_diff` / `recovery_gap` / `secret_argv_guard` /
  `ts_export_audit` / `view_reachability_scan` / `view_reachability_selftest`），全部补 stderr；
  ② 同一入口：所有"父进程按 UTF-8 捕获子进程输出"的入口只有该自检，已加 `-X utf8`；
  ③ 同一渲染分支：无；④ 共享工具：`py_console_discipline` 自检夹具 12 → 15 组（新增
  "只切 stdout 必报"、"双流直切正控"、"for 循环双流正控"），改判据必须同步改夹具。
- **判据**：`pcdsynth` 17 条双向全绿、`pcdisc` 真实树零违规、`viewsynth` 由 FAIL 转 PASS。

## 4 挂账（b338 当轮已全部闭环——本节保留为承接记录）

1. **大屏保存 vs 数据集删除**（后端深审 §5，本轮未动）：`save_dashboard` 的
   `validate_chart_refs` 与 INSERT 无事务/无锁，`remove_dataset` 的引用扫描在自身事务内
   （非锁定 SELECT）⇒ 可保存出"引用已删数据集"的大屏。**未修原因**：`layout_json` 是 JSON，
   数据库无法用外键约束；可行修法是按 `dataset_id` 分片的写闸，但保存侧是多数据集复合键、
   删除侧是批量，键设计要先定（排序拼接哈希 vs 逐个加锁）——需要与报表页的保存/删除并发
   用例同轮做，本轮上下文不足。**翻案条件**：报表页出现"图表提示数据集不存在"的用户报告，
   或数据集删除与保存的并发压测复现。
   → **b338 已闭环**：`lock:report:dataset:refs`（全局一把——平台看板可引用任意租户数据集，
   按租户分片会漏），`save_dashboard` 覆盖"校验 → 写入"、`remove_dataset` 覆盖"扫描 → 删除"；
   行为判据钉"闸被占 ⇒ 429 且零行落库/零行删除"。
2. **父资源删除 vs 子资源写入族**（后端深审 §3/§B 横向清单）：`sys_post_service::delete_posts`
   vs `add_user` 的 `sys_user_post`、`sys_role_service::delete_role` vs `assign_user_roles`、
   `sys_menu_service::delete_menu` vs 权限授予。`delete_role` 自身的"用户绑定"预检**已在事务内**
   （M-1 修复，回码核实），残余的是跨服务写入方没有共同临界区。**翻案条件**：出现"角色/岗位
   已删但用户仍持有绑定"的实际数据（可用一条对账 SQL 定期查）。
   → **b338 已闭环**：`lock:rbac:bind` 全局闸 + 18 个写入入口接线（用户三入口 / 角色四入口 /
   岗位删除 / 菜单删除 / 字段权限 / SCIM 六入口 / 建租户 / OAuth 自动建号），
   行为判据（预占闸 ⇒ 429 且零改动）+ 形状锁（写锚点必须在抢闸之后，含变异自检）。
3. **前端错误页统计的 `statsDays` 可调**：当前常量 7 天，与页面列表的时间筛选不联动。
   属产品口径问题（统计窗口是否跟随筛选），需产品确认，不是缺陷。
   → **b338 已闭环**：默认实现取"跟随列表日期筛选"（未选则最近 7 天），后端新增
   `beginTime/endTime`（与 `days` 二选一、只给一端 400），并把"来源分布"从全量改成**同一窗口**
   ——三个数字讲三个窗口本身就是缺陷，不需要产品确认。

## 5 验证断面（全量轮）

- **backend 全量 lib**：`cargo test -j 4 --workspace --lib` → **2638 passed / 0 failed / 1 ignored**
  （根 crate；`governance` 15 passed、`migration` 0。本轮新增 3 例：任务 CAS 真库四断面、
  SSO 轮换 CAS 落败判据、审计链持锁窗口清理；另合并 1 例旧断言进新用例）。
- **frontend 全量 vitest**：**343 文件 / 3147 测试全绿**（起点 342 / 3144；本轮 +1 文件
  `oneTimeSecret.guard.test.ts`，+3 例）。
- **变化面单测（收口复跑）**：前端 9 文件 66 例全绿（TaskProgress / modal / oneTimeSecret /
  frontendError / build / recording）；后端四族（`sys_job_service` / `sso_service` /
  `sys_tenant_nav_service` / `sys_oper_log_service` + `integration_tests::sys_oper_log`）
  由本轮 libtest 全量覆盖并同批全绿；`sys_tenant_nav_service` 另单独复跑 9/9
  （含收口期补的"闸内重读快照"改动）。
- **clippy**：`cargo clippy --all-targets -- -D warnings` 0；`cargo fmt --check` 0。
- **vue-tsc**：`npx vue-tsc --noEmit` 0。
- 全门禁 124 把见 §7。

## 6 悬挂提交与提交

- 起点三仓 tracked 干净（b336 收口）。
- 本轮新增悬挂：lint-staged 在 vue 提交时留下的 WIP 备份（每轮同形），按标准处置
  （归档包装 + ref 前移 + dispositions 证据 + `--update-baseline`）。
- 提交序：axum（9 项后端）→ vue（6 项前端）→ 根仓（台账 + CHANGELOG + 脚本 + 双 gitlink）。

## 7 终态（回填）

- **全量门禁扫（124 把）**：**PASS 116 / FAIL 0 / UNRUN 8**。
  - 8 把 UNRUN 均为"本轮证不了"而非缺陷：`actsynth` / `actgate`（缺 `STEPBY_TEST_USER`，
    需真实后端与测试账号）、`perfthrottle` / `backendlog` / `operlog`（同上，活服务断面）、
    `rdsynth`（`sh` 不在 PATH，要证的是 shell 包装层）、`endpcov` / `clickfail`（e2e 基线窗口
    与当前数据集断面不一致，须重跑全量 e2e 后 `--update-baseline`）。
  - 中途 `viewsynth` 曾 FAIL（§3.10 的 stderr 解码崩溃），修复后复跑 PASS；
    首轮全量跑在 `vuetsc` 处被外部终止（节点内存压力），该把与 `eslint` 单独复跑 PASS。
- **终态复跑**：`vuetsc` PASS 28.5s、`eslint` PASS 20.8s；改动脚本人相关的 21 把
  （cfgstruct / dialect / dupdoc / helmvalues / helmmatrix / nginx / libdiff / exediff /
  recover / secretargv / tsexport / eol 等）全 PASS；`viewsynth` / `pcdisc` / `pcdsynth` PASS；
  `docdelta` 提交前 PASS（提交后 UNRUN 属设计内）。
- **测试断面**：backend lib **2638 passed / 1 ignored**（+ governance 15）；frontend vitest
  **343 文件 / 3147 例**；变化面 9 文件 66 例。
- 三仓提交：axum `c4952fc`（9 文件：任务 CAS+调度闸 / SSO 轮换 CAS / L3 导航写闸 +
  闸内重读 / 审计链删除互斥 + 四组测试）、vue `ed87e42`（13 文件：一次性凭据三通道 /
  统计三态 / WS 监听与轮询卸载 / 未保存守卫 + 新守卫测试）、根仓 `9f645aa`（17 文件：
  12 份脚本 stderr 守卫 + 控制台纪律 R2b 与自检夹具 + 视图自检解码 + 台账 + CHANGELOG + 双 gitlink）；
  门禁数 124 不变。
- **提交后复跑**：`eolcheck` PASS、`recover` PASS、`tenant` PASS、`dangaudit` 首跑红
  （lint-staged 备份 `f33656c` 一枚，标准处置：树哈希与 HEAD 相同 + diff 空输出 → 并入
  `refs/archive/lint-staged-backups` → dispositions 登记完整 40 位 sha → `--update-baseline`）
  → 复跑 PASS。
