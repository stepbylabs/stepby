# b141 质量批次 —— 「失败被谎报成空态/成功」的页面层收口，与「写在 await 之后的锁释放」的 RAII 收口（增量轮）

> 轮次：**b141 增量轮**（每十轮一次全量的口径见 AGENTS《测试门禁全景》轮次节奏；本批只跑
> 产生变化 / 受影响面 + 收口必跑的静态与数据面判据，凭证见 §4）。
> 时间：2026-10-31（UTC）。HEAD 起点：根仓 `b41f0ff` / axum `baca8d5` / vue `e389124`（b140 收口轮）。
> 本批不新增门禁电池条目（仍 84 把），新增的是 vitest 守卫与 Rust 单元锁。

## §0 一句话

两条同族缺陷各收一处口子。**前端**：`try { await api() } finally { loading = false }` 没有 `catch`
的 7 个页面站点会把请求失败变成「整页卸载 / 静默成功 / 空态」——b133 立过「读失败不等于空数据」，
但那一轮的修法是逐页接线，脚本层没有判据；本批新增**事实派生**守卫 `asyncApiRejection.guard`，
并把 6 个页面 / 组件的失败结局补成「错误提示 + 重试」或「保持打开 + 拒绝不逸出」，
用户偏好的写入失败也改成「本次会话已生效、但偏好未保存」。**后端**：
`sys_backup_handler::restore` / `ip_location_handler::update` / `sys_oper_log_service::attach_chain_hash`
都在业务 `await` **之后**才 `lock_release`，而 handler / 任务的 future 可以被丢弃（客户端断开、
b140 的 120s 止损层、进程收尾），错误早退的 `?` 同样会跳过释放 ⇒ 锁挂到 TTL（前两处 600s，
链锁 5s 且每次写审计都降级 NULL）。三处收成同一个 `common::held_lock::HeldLock`（显式释放 +
Drop 兜底 + `bg:heldLockRelease` 指标），形状锁逐文件反查「用了守卫且不再直接 release」。

## §1 立项与取证（HEAD 断面）

### 1.1 页面层：失败被显示成「空态 / 成功」，拒绝从 async 事件处理器逸出

HEAD 断面按 `.vue` / `.ts` 实测（`grep` + 逐个读实现，先量后写）：

| 站点 | HEAD 断面 | 用户读到什么 |
| --- | --- | --- |
| `views/tool/reportBoard/index.vue` `onMounted` | 拉数据源与看板清单失败无 catch | `!activeBoard` 直接渲染「暂无看板」——一次网络故障 = 本人没有任何看板 |
| 同上 `createBoard` / `saveBoard` | `ElMessageBox.prompt` 取消与 `addBoard` 失败均无 catch；`resp.data` 缺失时静默停在旧状态 | 点「新建」后取消/失败都可能在全局 ErrorBoundary 里变成整页错误；200 无载荷时界面什么都没发生 |
| `views/system/tenant/domain/index.vue` `loadTenantOptions` | 失败只清空 `tenantOptions` | 平台操作者看到「暂无数据」= 系统里一个租户都没有 |
| `views/system/tenant/index.vue` `loadCapabilities` / `saveCapabilities` | 读取失败把注册表清空且仍可打开并保存 | 保存等于把该套餐的能力位全部清掉（一次抖动撤销全部授权），或创建出没有能力位的套餐 |
| 同上 `handleExport` | `res.data.backupId` 缺失仍报「已导出」 | 界面提示成功而「数据备份」里没有对应记录 |
| `views/report/dataset/index.vue` `runPreview` | try/finally 无 catch | 试跑失败 ⇒ 预览表格 0 行（与「查询结果就是 0 行」逐像素同形），且拒绝可能卸载整页 |
| `views/report/designer/index.vue` `loadEditingColumns` | 失败置空列下拉 | 属性面板显示「没有字段」——用户会去改数据集，而真正原因是请求失败 |
| `views/system/scimGroup/index.vue` `saveEdit` | try/finally 无 catch | 保存失败时抽屉被整页错误接管，用户无法修正后重试 |
| `components/UserPrefsDialog/index.vue` + `store/modules/settings.ts` | `updateUserPrefs` 丢弃 `setJSON` 的布尔结果、无条件报成功 | 隐私模式 / 配额满下提示「偏好已保存」，下次启动退回旧值（b89/b121「不可观测/未落盘」口径） |

采集面：`src/views/**` 与 `src/components/**` 共 **179 个 `.vue`**（守卫自打），其中 100 个导入请求层；
`try` 块 178 个，`try+finally` 且体内 `await` 的站点 10 处（`.vue` 7 处，其余在 `utils` / `composables`
或已有外层 catch，属刻意的分层契约，不判）。

### 1.2 后端：写在 `await` 之后的释放不是清理保证

| 站点 | HEAD 断面 | 失败面 |
| --- | --- | --- |
| `sys_backup_handler::restore` | 抢到恢复锁 → `restore_backup(...).await` → `lock_release` | future 被丢弃（客户端断开 / b140 的超时层 / 进程收尾）⇒ 锁挂满 600s，期间所有恢复请求 400「另一个恢复正在进行」 |
| `ip_location_handler::update` | 同上（600s TTL） | 同上：IP 库更新永久「进行中」 |
| `sys_oper_log_service::attach_chain_hash` | 抢到链锁后有 **三处 `?`**（乱序探测 / 查前驱 / 回写）与末尾的 release | 任一 DB 错误早退或 future 丢弃 ⇒ 链锁挂满 5s；期间的审计链写入全部降级 NULL |

与 b126 的 `TokenRevokeOps` 同取舍：只抽「释放」一个动作（`LockReleaseOps`），
不伪造一个宽方法面的 `SharedStore`；单测用记录器构造「显式释放 / 只走 Drop / 释放失败」三种断面。

## §2 修复（逐文件）

**前端**

1. `src/views/tool/reportBoard/index.vue`：首载抽成 `loadPage()`（`onMounted` 直接调用），新增
   `pageLoadError`；模板在 `!activeBoard` 之前先判失败态（错误提示 + 重试），空态只在加载成功后显示。
   `createBoard` 的 prompt 取消静默返回、`addBoard` 失败不逸出且 `loading` 必复位、200 无载荷提示
   `reportBoard.createUnknown`；`saveBoard` 补 catch（提示由拦截器统一弹）。
2. `src/views/system/tenant/domain/index.vue`：新增 `tenantOptionsFailed`，失败清空列表并置位；
   模板先渲染错误提示 + 重试，`el-empty` 只在 `!tenantOptionsFailed` 时渲染。
3. `src/views/system/tenant/index.vue`：能力位读取失败 ⇒ 清空表单 + 置 `capabilityLoadFailed`，
   `saveCapabilities` 首行拒绝执行、保存按钮同时 disabled（函数是安全边界，按钮只是 UI 约定）；
   套餐下拉读取失败 ⇒ 清空 + 行内提示 + 重试；导出缺少 `backupId` ⇒ 警告「结果未知」且不下载，
   导出请求失败不逸出、`exportingId` 在 `finally` 复位。
4. `src/store/modules/settings.ts`：`updateUserPrefs` 返回 `setJSON` 的布尔结果（内存合并照旧生效，
   调用方据此决定能不能报「已保存」）。`src/components/UserPrefsDialog/index.vue`：
   未落盘时提示 `userPrefs.saveNotPersisted`（本次会话已生效）而不是成功。
5. `src/views/report/dataset/index.vue`：新增 `previewError`，失败与「0 行」可区分，预览对话框内
   错误提示 + 重试；拒绝不逸出。
6. `src/views/report/designer/index.vue`：新增 `editingColumnsError`，字段下拉失败在属性面板内
   提示 + 重试（换数据集重试复用 `loadEditingColumns`）。
7. `src/views/system/scimGroup/index.vue`：`saveEdit` 补 catch（抽屉保持打开，失败理由由拦截器提示）。
8. 文案补齐（zh/en）：`reportBoard.createUnknown` / `rp.previewFailed` / `rp.fieldOptionsFailed` /
   `userPrefs.saveNotPersisted` / `tenant.capabilityLoadFailed` / `tenant.exportUnknown` /
   `tenant.packageOptionsFailed` / `tenantDomain.tenantListFailed`。

**后端**

9. 新增 `stepby-axum/src/common/held_lock.rs`：
   - `LockReleaseOps`（异步 trait，`impl for dyn SharedStore` 委托 `SharedStore::lock_release`）；
   - `HeldLock<S>`：`release().await` 先 disarm 再 CAS 释放（失败仅 WARN），`Drop` 在仍 armed 时
     `Handle::try_current()` 取运行时后 `background::run_tracked("heldLockRelease", LIGHT_DB_BUDGET, …)`
     ——超时 + panic 隔离 + `bg:` 指标；运行时已关闭时静默跳过（锁由 TTL 自然失效，Drop 中 spawn 会
     双重 panic abort）。
10. `sys_backup_handler::restore` / `ip_location_handler::update` / `sys_oper_log_service::attach_chain_hash`
    改为 `HeldLock::new(...)` + 显式 `release().await`；三处 `?` 早退与 future 丢弃统一由 Drop 兜底。
11. `src/common/mod.rs` 导出模块；形状锁 `high_risk_lock_sites_use_the_guard_and_never_release_directly`
    用 `include_str!` 逐文件断言「出现 `HeldLock::new(`」且「不再出现 `.lock_release(`」。

## §3 判据与盘上变异（13 条，各自只红自己那条腿）

新增前端判据：

- `src/utils/asyncApiRejection.guard.test.ts`（3 例）：采集面由事实派生（`src/views` + `src/components`
  的 `.vue`）、违规 = try 体内 await 请求层导入且该 try 无 catch（外层 try/catch 可接住 ⇒ 合规）、
  合成夹具覆盖「缺 catch 必抓 / 有 catch 合规 / 内部 loader 豁免 / 跨函数外层 catch 仍算违规 /
  同函数外层 try-catch 合规 / 只 finally 无 await 豁免」；采集面体量自证（>150 / >80 / >100）并由
  守卫自己打印；本批修复站点逐条 must-hit（文件被改名或移出采集面即红）。
- `src/components/UserPrefsDialog/userPrefsDialog.test.ts`（3 例）：成功提示 / 落盘失败提示
  `saveNotPersisted` / 载荷是整份偏好且对话框关闭。
- `src/store/modules/settings.test.ts`：`updateUserPrefs` 返回 `true`；新增「落盘失败返回 false，
  内存值仍生效」。
- `src/views/tool/reportBoard/reportBoardSnapshot.test.ts`：新增 5 例（首载失败不显示「暂无看板」且可重试、
  listSources 失败同判、创建弹窗取消不产生副作用、200 无载荷提示 `createUnknown`、`saveBoard` 失败
  不 reject）。
- `src/views/system/tenant/capabilityGuard.test.ts`（6 例）：读失败清空 + 置位 + 保存首行拒绝；
  重试恢复后保存失败不关闭/不提示成功；保存成功载荷与关闭；导出无 `backupId` 警告且不下载；
  导出失败不逸出且 loading 复位；正常导出带 `backupId`/`fileName`。
- `src/views/system/tenant/domain/domainLoadFailure.test.ts`（3 例）：读失败显示错误提示 + 重试且
  不显示「暂无数据」；重试恢复；成功但空 ⇒ 才显示「暂无数据」。

新增后端判据（`common::held_lock::tests`，5 例）：显式释放 disarm、Drop 仍会释放（记录器 + Notify +
2s 超时）、释放失败不重试、幂等、三处高危锁站点形状锁。

盘上变异（全部在真实树，还原后 `cp -p` / 内容比对 + `touch` 到当下）：

| # | 变异 | 预期 | 实测 |
| --- | --- | --- | --- |
| M1 | `scimGroup.saveEdit` 去掉 catch | 守卫点名 `src/views/system/scimGroup/index.vue:316 saveEdit` | 红（1 条），还原后 3/3 绿 |
| M4 | `updateUserPrefs` 不返回 `persisted`（回到 void + 丢弃） | settings 落盘失败用例红 | 红，还原后绿 |
| M5 | `UserPrefsDialog` 无条件报成功 | `saveNotPersisted` 用例红 | 红，还原后绿 |
| M6 | `reportBoard` 删 `pageLoadError` 分支 | 首载失败两例红 | 红（2 条），还原后绿 |
| M7 | `reportBoard` 删 `!created` 守卫 | `createUnknown` 用例红 | 红（恰 1 条），还原后绿 |
| M8 | `tenant.saveCapabilities` 删首行读失败闸 | 能力位读失败用例红（保存被调用） | 红（恰 1 条），还原后绿 |
| M9 | `tenant.handleExport` 删 `backupId` 守卫 | 「200 但无 backupId」用例红 | 红（恰 1 条），还原后绿 |
| M10 | `tenant/domain` 删 `tenantOptionsFailed = true` | 「失败不显示暂无数据」用例红 | 红（恰 1 条），还原后绿 |
| M11 | `HeldLock::drop` 在 disarm 后直接 return（不 spawn） | `drop_without_explicit_release_still_releases` 红，其余 4 条绿 | 红（恰 1 条），还原后 5/5 绿 |
| M12 | `ip_location_handler` 退回手工 `.lock_release(` | 形状锁点名 `ip_location_handler.rs` | 红（恰 1 条），还原后绿 |
| M13 | `attach_chain_hash` 退回手工 release（删 RAII 声明） | 形状锁点名 `sys_oper_log_service.rs` | 红（恰 1 条），还原后绿 |

## §4 增量轮测试凭证（权威读数取在最终字节上）

> **权威产物**：`stepby-axum/frontend-dist` 入口 `index-Dsbry7jF.js` / 162,183 字节。
> 收口时复跑 `build-freshness` 得 `✅ 产物新鲜且服务即产物`（`/tmp/b141_freshness_final.log`），
> 三个浏览器套件的段首预检各自读到**同一枚 chunk**（main `/tmp/b141_main_final.log`、
> deep `/tmp/b141_deep_final.log`、a11y `/tmp/b141_a11y_rep2.log` 与 `_final_*.log`）。
> 本批是**增量轮**：不整跑 84 把电池（未增删门禁，仍 84 把），按"本批变化 + 影响面 + 静态与数据面"取证；
> 下一轮全量在 b150。

| 面 | 权威读数 | 凭证 |
| --- | --- | --- |
| 后端单测 | **1919 passed / 0 failed / 1 ignored**，192.76s，EXIT=0；相对 b140 的 1914 = **+5 / 消失 0**（= `common::held_lock::tests` 五条） | `/tmp/b141_libtest_final.log` |
| Rust 静态 | `cargo fmt --all -- --check` / `clippy -j 4 --all-targets -- -D warnings`（0 warning）/ `docgate` 全 EXIT=0；`-p governance` **24** / `-p migration` **12** | `/tmp/b141_fmt3.log`、`/tmp/b141_clippy2.log`、`/tmp/b141_doc.log`、`/tmp/b141_gov.log`、`/tmp/b141_mig.log` |
| 前端单测 | **230 文件 / 2152 例**，EXIT=0，55.97s；相对 b140 的 226/2131 = **+4 文件 / +21 例**（4 个新文件 15 例 + `reportBoardSnapshot` +5 + `settings` +1） | `/tmp/b141_vitest_final.log` |
| 前端静态 | `vue-tsc --noEmit` / `eslint .` / `prettier --check` EXIT=0；`perf-budget` **10/10**（首屏 433/480KB gzip、CSS 34.9/40、全部 JS 1888.4/1950、单 chunk 258.4/300、图标与布局两枚哨兵各 0）；`deps:check` 无重复（68 条声明） | `/tmp/b141_vuetsc_final.log`、`/tmp/b141_eslint_final.log`、`/tmp/b141_prettier_final.log`、`/tmp/b141_perf.log`、`/tmp/b141_deps.log` |
| main（受影响 10 功能 + F0） | **74 通过 / 0 失败 / 3 SKIP**（F38 11 / F69 19 / F92 3 / F94 8 / F97 2 / F101 13 / F118 3 / F119 1 / F139 6 / F140 4 / F0 1），会话 10:09:25–10:11:44Z；clickfail 增量集 **0 失败 / 0 未救回 / 0 形状**（`main-clickfails.incremental.json`） | `/tmp/b141_main_final.log` |
| deep（7 模块） | **289✅ / 0❌**，366.1s（M1 86 / M31 13 / M44 6 / M76 11 / M77 15 / M87 95 / M88 63），数据集窗口 10:11:50–10:18:01Z；clickfail 增量集 **0/0/0**；后端 WARN/ERROR 3 条（webhook 重试 / 权限拒绝 / S3 未启动）均为设计内负路径 | `/tmp/b141_deep_final.log` |
| a11y（5 路由） | **50 PASS / 0 FAIL**（`/system/tenant`、`/system/oauth/scimGroup`、`/system/reportDataset`、`/system/reportDashboard`、`/tool/reportBoard`），`A11Y_EXIT=0`；`/tool/reportBoard` 10:08 首跑 8/10 抓到 `el-switch` 空可访问名（真实缺陷），修好后 10:09 复跑 **10/10**（同一枚 chunk） | `/tmp/b141_a11y_final_*.log`、`/tmp/b141_a11y_rep2.log` |
| action-inventory | **56 页 / 404 动作 / 覆盖 100% / backlog 44→40 / stateLocked 22 / 行内动作面 59/59**；逐页 4 处差异全部是「点击证据 +1」（/system/file 8→9、/system/notice 11→12、/system/role 14→15、/system/user 17→18），控件结构零变化 | `/tmp/b141_actgate.log` |
| 数据面 | `testdata` **67 表 / 111 候选列 / 全部判据 0**；`dbstate` **CRIT 0 / WARN 0 / INFO 4**；`endpcov --gate --operlog` **106 → 106**（基线窗口与本轮数据窗口逐字符相同 07:42:54–08:28:55Z）；`storm --gate` 无出网密度退步（读 b140 全量断面 230 键 → 713 键 / 105,712 次）；`clickfail --gate` EXIT=0（读 b140 全量断面：deep 5 失败 / 1 未救回已登记、main 1 失败 / 0 未救回，未登记 0） | `/tmp/b141_testdata.log`、`/tmp/b141_dbstate.log`、`/tmp/b141_endpcov.log`、`/tmp/b141_storm.log`、`/tmp/b141_clickfail.log` |
| 日志判据 | `backendlog` / `operlog` **诚实 UNRUN（EXIT=2）**：判定窗口 09:58–10:25Z 与最近一次全量轮 07:42:54–08:28:55Z **不相交**，窗口内只有分段轮流量（7 模块 10:11:50–10:18:01Z）⇒ 本轮不作数。窗口内读数：backendlog 559 条 / WARN 20 + ERROR 2 / 扫描 22 已登记 22 / 未登记 0 / 非 tracing 0 / 停顿 0；operlog 216 操作 / 失败 36 / 已登记 36 / 未登记 0 | `/tmp/b141_backendlog.log`、`/tmp/b141_operlog.log` |
| 静态 / 文档面 | **PASS 19 / FAIL 0 / UNRUN 0**：mdtable / headingsynth / docnumsynth / docnum / recover / assertscan / cfgparity / cfgparitygate / flagdisc / nclaimsynth / nclaim / pcdisc / eolcheck / tzaudit / prodsynth / hygsynth / ifletsynth / hygqualified / tenant | `/tmp/b141_gates_static.log` |
| 悬挂审计（提交前） | `dangsynth` / `dangaudit` PASS：三仓无新增不可达提交，`refs/archive/lint-staged-backups` 覆盖 `archived` 段 77 枚（逐枚 `rev-list` 核对）；提交后新增的 lint-staged 备份见 §6 | `/tmp/b141_dang.log`、`/tmp/stepby-gates.log` |

**未跑的面与理由**（"只跑变化"不等于"少证明"）：main 157 功能 / deep 96 模块 / a11y 56 路由的**全量**断面
按轮次节奏留待 b150；本批三套件只跑受影响面，均在同一枚最终产物上；`endpcov` / `storm` / `clickfail`
读的是 b140 全量断面，只作"本批改动没有改变这些面"的旁证，不当作 b141 自身的判据（⑩ / ⑲）。
`tenant --full --gate` 在静态面内（PASS：结论未变 ⇒ 报告只更新 `generatedAt` 与 `scannedFiles` 541→542，
新文件 `common/held_lock.rs` 进采集面，按 b84 N-32 随批提交）。

## §5 提交面闭环（㊲）

每仓在提交前跑 `TB=$(git write-tree)`，提交后用 `git rev-parse HEAD^{tree}` 与 `TB` 逐字符对账：

| 仓库 | 提交 | 提交前 `write-tree` | 提交后 `HEAD^{tree}` | 结论 |
| --- | --- | --- | --- | --- |
| `stepby-axum` | `8d09e2d` | `564aadd79d85c6eee8791ab622736d93ddf4e819` | `564aadd79d85c6eee8791ab622736d93ddf4e819` | **逐字符相同** ⇒ 5 文件 / +266 −22（Rust 仓无钩子） |
| `stepby-vue` | `bc2bbde` | `928dd1e6dcee61be491a866c73129b8ced79b3ae` | `928dd1e6dcee61be491a866c73129b8ced79b3ae` | **逐字符相同** ⇒ 18 文件 / 4 个新测试文件（`eslint --fix` + `prettier --write` 预跑后树哈希 `928dd1e6…` **前后一致** ⇒ 钩子一字未改） |
| 根仓（文档） | `c43d76b` | `399f9334f477b7610e1aff84c9ccb73f7f7eee71` | `399f9334f477b7610e1aff84c9ccb73f7f7eee71` | **逐字符相同** ⇒ 6 文件（台账 / AGENTS / TESTING / 基线 / 两个 tenant-audit 产物） |
| 根仓（子仓指针） | `0dbc58d` | `3330f4133c7656f7d32a2d3c7e701a6b931218c8` | `3330f4133c7656f7d32a2d3c7e701a6b931218c8` | **逐字符相同** ⇒ axum `8d09e2d` / vue `bc2bbde` |
| 根仓（补记 1） | `d4185b1` | `cb996e694c5c8b203e006f17dfc6fc2121bb8656` | `cb996e694c5c8b203e006f17dfc6fc2121bb8656` | **逐字符相同** ⇒ 台账 §5/§6 + 悬挂审计基线（`dispositions` 80 条、`archived` 79 枚） |

`stepby-vue` 的钩子动作在暂存前已手工跑过（`prettier --check` 全绿），实测 lint-staged 跑完后
**暂存树哈希不变**（`928dd1e6…` → `928dd1e6…`），因此 §4 三套浏览器断言的最终字节
（`index-Dsbry7jF.js` / 162,183 字节）就是本轮提交的字节；提交后复跑 `build-freshness`
仍为 `✅ 产物新鲜且服务即产物`。本轮补记提交（含台账 §5/§6 与悬挂审计基线）的树哈希见下一行记录。

## §6 悬挂提交审计

- 提交前：`dangsynth` / `dangaudit` PASS（三仓无新增不可达提交，归档引用覆盖 77 枚）。
- `stepby-vue` 提交 `bc2bbde` 后，pre-commit 钩子留下 **2 枚** `git stash create` 备份
  `9610e5511884f0237e133bbdb135d956133af32f` / `c847a88410b4a297963673619b7ac4a18af77d2e`：
  两枚的 `^{tree}` 均为 `928dd1e6dcee61be491a866c73129b8ced79b3ae`（与提交后 `HEAD^{tree}` 逐字符相同），
  `git diff --name-only <sha> HEAD` 均为 **0 文件** ⇒ 结构上未携带任何未提交内容。
- 归档：`git commit-tree HEAD^{tree} -p <旧tip> -p <备份>` 逐枚并入
  `refs/archive/lint-staged-backups`（新 tip `ef3150d7bb3516d3e73fe3067b34b0af6bcebc6c`）。
  **收口自曝**：第一次归档的节点用 `git commit-tree` 默认空提交信息，而 `archived_backup_tips`
  只认 `is_archive_commit(subject)`（`archive:` / `archive(…)` 前缀）⇒ 引用覆盖已 79 枚、
  `archived` 段仍停在 77，`--update-baseline` 打"并入 0 枚"（N-111-C 的同一形态：归档了但判据看不见）。
  补两枚带 `archive: b141 lint-staged backup <short>` 主题的节点后，`--update-baseline` 打
  `ℹ 归档事实待登记：stepby-vue 2 枚`，`archived` 77 → **79**。
- 证据写进基线 `dispositions`（78 → **80** 条，每条自足、无跨条目指代）。
- 最终审计：根仓 0 / `stepby-axum` 0 / `stepby-vue` 1（`b4cf85f` = 已登记的归档提交），
  归档引用覆盖 `archived` 段 **79 枚**（逐枚 `rev-list` 核对），`✅ 无新增不可达提交`。
- 全程只读审计（不带 `--lost-found`），**未做任何不可逆清理**（`git gc --prune` 禁止，留人工裁定）。

## §7 待处置 / 已知局限

- **N-141-A**：`asyncApiRejection.guard` 只看**文本嵌套**的外层 catch。若内层 try 长在外层 try 体内的
  一个嵌套 async 函数里、而该函数的 promise 没有被 await（如未等待的 `arr.map(async () => …)`），
  拒绝实际会逸出但判据会按「外层能接住」放过。真实树该形状 0 处；要判它需要控制流可达性分析，
  属另一批次的采集面扩张。
- **N-141-B**：`HeldLock` 的 Drop 兜底是**异步**的：进程在 runtime 关闭后（收尾阶段）丢弃锁时
  不 spawn，锁由 TTL 自然失效（前两处 600s）。这是刻意的安全边界（Drop 中 spawn 会双重 panic abort），
  不是修复遗漏；需要「进程退出前主动释放」的场景应走显式 `release().await`。
- **N-141-C**：后端三处锁的「future 被丢弃」路径由单元测试（记录器 + Drop）与形状锁覆盖，
  浏览器级无法构造「客户端断开时 handler future 被丢弃 + 锁仍被释放」的可观测判据；
  集成层只验证正常路径与错误响应契约，按实登记。
- **N-141-D**：`/my-domain`（「我的域名」自助页）受能力位 `tenant.domain_self_service` 门控，
  默认关闭且不在 a11y 基线路由表内；本批该页的错误提示 + 重试只有单测，没有浏览器级判据。
  开启能力位的部署需按 RUN-RECIPE §3.17 配方单独验证。
- **N-141-E**：`attach_chain_hash` 的三处 `?` 早退现在由 Drop 释放，但没有「注入 DB 错误并断言锁已释放」
  的行为级集成用例（需构造 repository 失败）；当前由形状锁 + Drop 单测覆盖机制、由既有链写入用例
  覆盖正常路径。下一批若给 repository 加可注入失败点，应补这条。
- **N-141-F**：其余修改用户偏好的入口（`ThemeEditor` / `useColumnPreferences` / 布局设置 /
  任务页列宽）仍不消费 `updateUserPrefs` 的布尔值——它们的失败在 `webStorage` 层留痕但不打扰用户，
  属刻意的取舍（这些偏好是隐式小状态，每次写失败弹提示会变成噪声）；只有显式「保存偏好」对话框
  需要「未保存」的提示。若将来某入口也承担显式承诺，必须消费返回值。
