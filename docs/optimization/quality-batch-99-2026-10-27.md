# 批九十九质量收口（2026-10-27）

> 范围：备份/恢复链路的**可恢复性、原子性与可观测性**（SQLite 重建库+指纹替换、PostgreSQL
> 单事务+遇错即停、MySQL 流式喂入、文件大小护栏、下载流式化、恢复后权限缓存失效）；
> 前端长任务/下载超时契约（全局 30s 对后端 300s）与备份页恢复进行中态 + 成功强制重登录。
> 全部改动均为真实实现（无占位/TODO/假功能），每条新判据都配了反证或对照组。

## 1. 结论

本轮共落地七组改动：

| 编号 | 改动 | 关键风险/缺陷（b99 取证） |
|---|---|---|
| N-99-1 | SQLite 恢复：临时库重建 → 完整性/核心表校验 → `user_version` 指纹 + Backup API 原子替换 | 旧实现把 `.dump` 文本 `.read` 回**非空库** ⇒ 第一条 `CREATE TABLE` 就报 `table already exists`，而 sqlite3 CLI 遇错继续、退出码 0 ⇒ 任何真实数据库都恢复不了，却留半恢复现场 |
| N-99-2 | PostgreSQL 恢复原子性 + 备份可恢复性 | psql 默认**遇错继续且退出码 0** ⇒ 半写被记成功；pg_dump 不带 `--clean --if-exists` ⇒ 产出的备份在非空库上不可重放（与 SQLite 同一族缺陷） |
| N-99-3 | MySQL 流式喂入 + 字符集/可重放口径 | 注释写着"流式喂入"，实现却是把整份 dump 读进 `Vec<u8>` 再写 stdin（内存 = dump 大小）；恢复侧未指定字符集 |
| N-99-4 | 备份文件大小护栏 + 恢复失败码保留 + 错误截断 | 0 字节/截断/被替换的备份文件此前能"恢复成功"；恢复失败被 `internal()` 包成 500，前端拿不到 400 的真实原因；子进程 stderr 可无界进日志 |
| N-99-5 | 下载流式化 + 恢复后权限缓存失效 | 下载把整文件读进内存再回写；恢复后只清业务缓存，**漏了 `perm:user:*`**（Redis 档下旧权限最长可继续生效一个 TTL） |
| N-99-6 | 前端长任务/下载超时契约（单一常量 + 形状锁） | 全局 axios timeout 30s，后端备份/恢复子进程硬超时 300s ⇒ 大库备份在第 30 秒被前端 abort；恢复被 abort 后服务端仍在跑，重试即撞「恢复进行中」互斥锁 |
| N-99-7 | 备份页恢复进行中态 + 成功强制重登录 | 恢复全程无任何进行中状态（可并发点第二次、可在途中删掉正在被读的文件）；成功后只弹"恢复成功"，而整库已被替换——前端 store 里仍是旧的角色/权限/动态路由 |

## 2. 取证与修法

### 2.1 N-99-1 SQLite 恢复：为什么不能 `.read` 回在线库

三条各自独立的实测事实把旧实现钉死：

1. **`.read` 回非空库必然失败**：dump 开头是 `CREATE TABLE`，在线库表已存在 ⇒ `-bail` 下第一条即失败；
   不 `-bail` 则 CLI 继续执行余下语句并返回 0 ⇒ 恢复"成功"而数据半新半旧。
2. **`.backup` 的退出码 0 不足以证明替换落地**：点命令解析器在**引号内仍处理反斜杠转义**。
   受控复现（Python 起 `sqlite3` 喂 `.backup "D:\\…\\x.db"`）：退出码 0、在线库行数纹丝不动、
   目标目录找不到任何新文件——路径被转义吃成了另一条路径。Windows 下 `\U`、`\t` 都会被吃掉。
3. **替换是否落地只能查事实**：实测"未应用"时 `page_count` 与替换前**相同**（文件布局未变），
   `schema_version` 会漂移（不可当稳定指纹）⇒ 选用永不被业务使用的 `user_version` 作 canary：
   临时库写一枚随机指纹 → `.backup` → **在在线库读回**；读不到即"没落地"，整条恢复判失败。

现实现（`restore_sqlite_from_dump`）：
`-safe -bail` 构建临时库（stdin 直接接 dump 文件句柄，dump 多大都不进内存）→
`PRAGMA integrity_check` 必须 `ok` + `sqlite_master` 必须含 `sys_user`/`sys_menu` →
写 canary → `.timeout 10000` + `.backup "<live>"`（非 safe 模式，输入只有这一条自造点命令）→
读回 canary → 还原原 `user_version`（失败只 WARN）→ **无条件**清理临时库三件套（主文件 + `-wal` + `-shm`）。
路径侧：Windows 把 `\` 归一成 `/`；Unix 含 `\` 直接拒绝（`error.backup.sqlite_path_unsupported`）；
两种引号都含时同样拒绝——不做"猜路径"的转义。
卫生：`sweep_stale_restore_temps` 只删**同目录 + `.stepby-restore-` 前缀 + `.db/.db-wal/.db-shm` 后缀 +
年龄 ≥2h** 的残留（目录不可枚举只 WARN——回收是卫生不是判据，不能让它伪装成产品缺陷）。

端到端锁 `test_backup_restore_rolls_back_and_rejects_broken_dump`（真实 sqlite3 子进程）：
① 截断 dump（大小与登记不符）⇒ 400 + 在线库 marker 仍在 + `restore/failed` 日志留痕；
② 同长度脏 dump（SQL 解析失败）⇒ 400 + 在线库未改动；
③ 合法 dump ⇒ 200 + 备份之后的 marker 被整体回滚 + 恢复后应用仍能读库；
④ 库目录无 `.stepby-restore-*` 残留。

### 2.2 N-99-2 PostgreSQL：原子性与"备份本身可恢复"

- 恢复：`psql --single-transaction --set=ON_ERROR_STOP=1`。**默认行为是遇错继续且退出码 0**，
  旧实现会把"第 3 条语句失败、前 2 条已生效"记成恢复成功。
- 备份：`pg_dump --clean --if-exists`。没有它，产出的 dump 在**非空库**上重放会撞
  `already exists`，与 SQLite 那条是同一族缺陷（备份做出来了、但恢复不了）。
两者由纯函数单测钉住（`pg_restore_args_are_atomic_and_fail_closed` / `pg_dump_args_make_backup_restorable_on_non_empty_db`）。

### 2.3 N-99-3 MySQL：流式喂入与口径

旧代码注释写"输入流式喂入、不会整份进内存"，实现是 `tokio::fs::read` 后一次写 stdin——
注释与事实相反。现改为 `tokio::fs::File` + 独立写任务 `tokio::io::copy`：
写侧在子进程提前退出时拿到 EPIPE 不 panic，结论以子进程退出码为准；只有"子进程成功但没读完"
才判失败（数据不完整不得记成功）。超时/异常时 `writer.abort()`。
写侧任务加了 panic 隔离（`catch_unwind`）——**这是本批被门禁抓回来的**：
`background_spawn_tasks_are_guarded_or_explicitly_exempted` 当场点名 `sys_backup_service.rs` 的
裸 `tokio::spawn`（panic 隔离=false），按 AGENTS B.6 补齐而不是登记豁免。
口径：`mysqldump --add-drop-table`（默认开启，显式钉住）+ `--default-character-set=utf8mb4`，
恢复侧同字符集；恢复端 `mysql` 默认遇错中止，dump 自带 `DROP TABLE IF EXISTS` ⇒ 可重放。

### 2.4 N-99-4 大小护栏、错误码与错误截断

- `validate_backup_file_size`：`actual == 0` ⇒ `dump_empty`；`recorded > 0 && actual != recorded` ⇒
  `dump_size_mismatch`（带 `%{expected}/%{actual}`）；`recorded <= 0`（早期行无登记大小）只判空，不误杀。
  创建成功但产物 0 字节 ⇒ 判失败并删除产物；下载同样校验（把截断件当成功件带离现场，
  等于把唯一可用的恢复材料也弄没）。
- 恢复失败**保留原始业务码**：旧实现 `ServiceError::internal(error_msg)` 把 400 包成 500，
  响应体里出现 `ServiceError(code=400,…)` 字符串。现只截断 message（按**字符**截断，
  不超过 4000 字符，超限加 `…`），`code`/`retry_after` 原样返回。
- 子进程 stderr 一律经 `truncate_restore_error` 再进错误体/日志。
- 大小校验失败也写一条 `restore/failed` 恢复日志（此前"文件坏了"连审计行都没有），
  恢复行记录**实际**文件大小。

### 2.5 N-99-5 下载流式化与权限缓存失效

- 下载：`open_backup_file` 返回 `(File, size, name)`，handler 用 `try_unfold` 按 64KiB 分块
  转成 `Body::from_stream`，`Content-Length` 用**实际**大小。旧实现整文件进内存再回写。
- 恢复后清理：`clear_business_caches`（dict/config/rate_limit）+ 限流服务进程内 local cache +
  本轮新增 `common::perm_cache::invalidate_all_perm_cache(…, "备份恢复")`。
  此前漏掉 `perm:user:*` ⇒ Redis 档下恢复前的权限最长继续生效一个 TTL，
  与"数据库已回滚"这一事实直接冲突。

### 2.6 N-99-6 前端长任务/下载超时契约

`utils/request.ts` 新增两个**单一事实源**常量并导出：

- `LONG_TASK_TIMEOUT = 330_000`（后端 `BACKUP_TIMEOUT_SECS = 300` + 30s 余量）；
- `FILE_DOWNLOAD_TIMEOUT = 600_000`。

刻意**不用** `timeout: 0`：`download()` 会开全屏 loading，连接挂死时无限等待 = 用户只能刷新页面；
有限上限能让挂死连接最终落到可重试的错误提示。
接线：`createBackup` / `restoreBackup` / `selfExportTenantPackage` 走长任务上限；
`downloadBackup` / `downloadArchiveFile` / `exportAuditChange` / `downloadFileBlob` 与 `download()` 默认
走下载上限（`download()` 的 `timeout` 写在 `...config` **之前**，调用点仍可覆盖）。
形状锁 `src/api/blobTimeout.guard.test.ts`（6 条）：真实树每个 `responseType: 'blob'` 请求必须写
`timeout: FILE_DOWNLOAD_TIMEOUT`（禁字面量、禁 `0`）、`download()` 默认值位置、**跨仓对账**
（读 `sys_backup_service.rs` 的 `BACKUP_TIMEOUT_SECS`，读不到即失败——"取不到"不得读成"没有约束"）、
长任务三端点声明、7 条合成双向（含嵌套对象参数仍能识别、注释反例不算站点）、真实文件差异法活性。
采集面自证：53 个 `.ts` / blob 站点 4 / 违规 0。

### 2.7 N-99-7 备份页恢复：进行中态与成功强制重登录

- `restoringId`（单值而非布尔）：被恢复那一行挂 `loading`，表格 `v-loading` + 文案；
  创建/删除/自助导出/下载/其它行恢复**全部禁用**——恢复途中删掉正在被读的备份文件、
  或并发再点一次（服务端只会回「恢复进行中」）都是纯自伤。
- 成功后：`msgSuccess` → 全屏 `ElLoading`（文案"正在退出登录以便重新加载权限"）→
  `userStore.logOut()` → `goLogin()`。**不做 sleep**：文案由全屏 loading 持续展示，
  等待只为让用户看清一句话而空转 1.5s 与此相悖。
- 失败/取消：不登出、不跳转，`restoringId` 复位允许重试——把一次可重试失败升级成踢下线是最坏处置。
- 单测 `backupPage.test.ts` 3 条：成功链（进行中态 → 全屏提示 → logOut → **goLogin 必须晚于 logOut 完成**）、
  失败链（不登出/不跳转/可重试）、取消链（不发请求）。

## 3. 变异证伪（每条都打到"被真正执行的那份文件"上）

| 变异 | 期望 | 实测 |
|---|---|---|
| `backup.ts` 的下载超时改回字面量 `30000` | 形状锁转红 | `blobTimeout.guard.test.ts` 2 条红（真实树 + 活性），文案点名第 58 行 |
| 删掉 `logOut` 调用（恢复成功后只提示） | 页面单测转红 | 1 条红（`logOut` 未被调用） |
| 删掉 `restoringId.value = row.backupId` | 页面单测转红 | 1 条红（"恢复请求在飞时必须处于进行中态"） |
| 不修 spawn 的 panic 隔离 | 既有守卫转红 | `background_spawn_tasks_are_guarded_or_explicitly_exempted` 点名 `sys_backup_service.rs:L1079`，补 `catch_unwind` 后绿 |

SQLite `.backup` 的"退出码 0 但没落地"由受控复现取证（见 §2.1），并在实现里变成
**每次恢复都做一次读回校验**——不再依赖任何一次人工取证。

## 4. 门禁与浏览器全量（权威轮）

- `main.mjs` 全量单轮：`_logs/_main_b99_full.log`，`.exit`=0，段首预检"入口
  `/static/js/index-CoIDG-sZ.js` / 5,826,330 字节 — 新鲜且与服务一致"，`✅ PASS` 1257 + `⏭ SKIP` 8 = 1265，
  与汇总行 `总计: 1265 通过: 1265 失败: 0 其中 SKIP: 8` 同源；clickfail 0 条；窗口 05:25:48–05:58:47Z。
- `deep-e2e` 全量单轮：`_logs/_b99_deep_full.log`，`.exit`=0，93 模块 / `✅ 1366 / ❌ 0` / 3146.6s；
  数据集自证窗口 2026-10-27 05:59:04.427–06:51:36.011，`full=true / modulesPlanned=modulesAttempted=93 /
  totalVerdictRows=1398 / envNetworkAbort=0`（1398 = 1366 + 32 SKIP，轮内自洽）。
- `a11y-full`：`_a11y_r22.log`，56 路由 / `PASS=560 FAIL=0 RECORDS=560`（06:51:52–06:56:18Z，同一入口 chunk）。
- 80 把门禁电池：`stepby-vue/_logs/b99_gates_final2.log`，**PASS 80 / FAIL 0 / UNRUN 0**，761s；
  段内读数：libtest 1786/1 ignored（189.62s）、vitest 133/1495、actgate 404 动作/覆盖 100%/backlog 44/
  stateLocked 22/行内动作面 Σt=Σc=59（`✅ 逐页明细与基线完全一致`）、backendlog 2267 条/未登记 0
  （窗 05:22–07:12Z）/允许表 25、operlog 555 条/失败 94/未登记 0/允许表 83。
  ⚠ 首轮 77/1/2 的三条非绿**都不是产品回归**，逐条定性：backendlog 的"未命中 1"是本批窗口起点
  05:25:48 晚于主套件 `oper_log 截断` 那条 WARN 0.5 秒（日志实测 05:25:47.470）⇒ 起点改取后端启动
  时刻 05:22:50 后归零；operlog 是 UNRUN（电池首轮没给 `--since`，"没跑"不得冒充）；endpcov 是
  基线窗口陈旧（01:51–02:45 vs 本轮 05:59–06:51）⇒ 同批 `--update-baseline` 重生成（106→106，无放松）。
- 单测：`cargo test -j 4 --lib` **1786 passed / 1 ignored**（+7 = `backup_restore_contract_tests` 6 +
  `test_backup_restore_rolls_back_and_rejects_broken_dump` 1；`integration_tests::` 唯一名 351）；
  vitest **133 文件 / 1495 例**（+2 文件 / +9 例 = `blobTimeout.guard` 6 + `backupPage` 3；
  ⚠ AGENTS 里 b98 行原记的 129/1479 是最终跑批早于 `eb100c9` 两个测试文件提交的旧断面，
  `current-baselines.json` 记的 131/1486 才是 b98 提交树实测）。
- `-p governance` 24 / `-p migration` 12 单独整跑 EXIT=0；`cargo fmt --all` 无改动；
  `clippy -j 4 --all-targets -- -D warnings` EXIT=0（32.19s）。
- `seed_diff`：夹具按当前 exe 重建（`rm data/seed-check.db` → `SERVER_PORT=8094` 第二实例 →
  起来即写完种子后杀掉）后 **漂移 0 / 豁免 89 / PENDING 0**（夹具新鲜度闸通过：迁移账本与仓内文件数一致）。
- 悬挂提交审计：本批新增 1 枚 lint-staged 备份 `731333d`（树与提交后 HEAD 逐字符相同、
  差异 0 文件 ⇒ 未携带未提交内容），已归档（30 → 31 枚）；复跑 0 枚新增，详见 §6。

## 5. 未收口 / 明确取舍

- **恢复互斥只防并发恢复，不防并发写**：恢复期间的业务写会落在替换前或替换后（SQLite `.backup`
  是库级原子替换，不做语句级合并）。这是"整库覆盖"语义的固有边界，页面上以全屏 loading +
  "请勿关闭或刷新"提示承担，不做第二套写冻结机制（冻结必须与所有写路径联动，属另立批次影响面）。
- **备份闸 1 permit 不放宽**：并行集成测试撞 429 的解法是文件内用模块级互斥串行化两条用例，
  而不是为测试调大 `BackupCreate` 的 permits（默认安全态由代码保证）。
- 恢复行的 `user_version` 还原失败只 WARN：该字段不参与业务，失败不影响数据正确性。

## 6. 提交面（树哈希与悬挂）

三仓按 `stepby-axum → stepby-vue → 根仓` 顺序提交，均不 push（根仓无 remote）。

| 仓 | 提交 | 树哈希（提交前 `git write-tree` / 提交后 `HEAD^{tree}`） |
|---|---|---|
| stepby-axum | `f8f79e9` | `a0fbf5ff91d37582715b7477ba36ae00260ef30f` / 同 |
| stepby-vue | `f5d9db5` | `a4d6cf9d0d540d7f42346f77592a21824585522f` / 同 |
| 根仓 | `781c5cb` | `d0b567e0cba713200cba87c1cc68de7f496f7cd5` / 同（该值同时写进提交信息，提交后逐字符比对） |

- lint-staged 备份：`stepby-vue` 提交 `f5d9db5` 时新增不可达提交
  `731333d2a48706689df5b1b276ad4e3bacc8f575`。定性走 b89 那条**最便宜的尺**：其 `^{tree}`
  与提交后 `HEAD^{tree}` 逐字符相同（均为 `a4d6cf9d…`）且 `git diff --name-only 731333d HEAD`
  为 0 文件 ⇒ 结构上不可能携带未提交内容。`git commit-tree` 以旧归档 tip `91bc979` 与本枚为父
  生成 `d9a8204`（tree = `HEAD^{tree}`），`refs/archive/lint-staged-backups` 前移，
  `archived` 30 → **31 枚**逐枚 `rev-list` 核对。
- 悬挂审计复跑：根仓 0 / stepby-axum 0 / stepby-vue 0 枚不可达提交，`✅ 无新增不可达提交`。
- 未做任何不可逆清理（`git gc --prune` 一律禁止，清理留人工裁定）。
