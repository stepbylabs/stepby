# 批九十一：导出前置背压、缓存运维失败态、静默失败收口与悬挂备份合并归档

- 批次：b91（2026-10-25）
- 上游：b90 台账 §9 的 N-90-1（`export:excel` 闸门在 DB 全量读之后）与 N-90-4（缓存页刷新失败态只在空列表时可见）；用户本批指令中的"深入分析所有项是否有更好的解决方案"与"分析是否有悬挂提交问题，如果有则合并处理"
- 范围：`stepby-axum`（重资源闸门前置拒绝、导出路由接线、任务终态/TOTP/上传目录的静默失败）、`stepby-vue`（缓存运维页失败态与键值详情）、根仓（悬挂提交审计与归档、台账/基线文档）
- 不做：N-90-2（调度器全表评估占闸，需先设计"闸满延后"语义）、N-90-3（N-F/N-G 测试域采集面迁移，改 N-F 必须重签 deep 全量）——理由见 §7

## 1. 本批结论先行

| 项 | 结论 | 证据 |
|---|---|---|
| 导出前置背压（N-90-1 收口） | `export:excel` 闸满时在**入口**返回 429，DB 全量读不再开始；前置层**不持有许可**，构造点仍由 `try_enter` 持有许可并覆盖 xlsx 构建段 | 新 `precheck` + `middleware/export_gate.rs` + 受保护路由最内层接线；16 条导出路由由路由源码派生；2 条中间件单测 + 1 条集成闭环 |
| 缓存运维失败态（N-90-4 收口） | 列表非空时刷新失败**保留旧数据**并出现持续可见的顶部错误条；空列表失败仍走 `ListEmpty` 的"加载失败 + 重试"；键值详情失败**清掉上一个键的内容**并给重试 | `CacheKeys.vue` / `CacheStats.vue`；`cachePages.test.ts` 8 例（真实组件逻辑、只 mock API/modal/i18n） |
| 后端静默失败收口 | 导出任务的 4 处 `let _ = state.task_service…` 改为带 `action` 的 WARN；TOTP 3 处失败计数 WARN、pending 删除 DEBUG；上传目录兜底创建失败 WARN（路径只打最后一段） | 三把形状锁（真实树 0 静默 + 合成双向），逐处保留业务语义（best-effort 不阻断） |
| 死代码清理 | `monitor_log_handler::tail` 的 `size` 只被 `let _ = size` 消费，随本次重构删除（不是"保留一个占位字段"） | 闭包返回类型由 `(Vec<LogLine>, u64)` 收成 `Vec<LogLine>` |
| 悬挂提交（用户指令） | `stepby-vue` 的 **21 枚** lint-staged 备份（历史 20 枚 + 本批提交自身新增 1 枚）合并进归档引用下；`git fsck --dangling --no-reflogs` 的 dangling **commit = 0** | 初始归档 `0d370c0b3fece4d8b120d21c0cc16040b0e9ba21`（20 个 parent，tree `1b5b643a…`）+ 追加归档 `0972a0ef3fe70bcf2c23f8d256e374b0408909cb`（parent = 旧 tip + `249fd9d`）；`refs/archive/lint-staged-backups` |
| 悬挂审计（判据侧） | 审计学会"归档"这一合法成因：基线 `archived` 段逐枚用 `rev-list` 核对；引用被删但对象还在 ⇒ **红**；新克隆里对象与引用都不在 ⇒ 明确记"核对不适用"，不得读成覆盖通过 | `scripts/dangling_audit.py` 新增 `archive_commits` / `commit_object_exists` / `missing_archive_verdict` / `gone_is_explained` / `archived_integrity_failures`；`--selftest` 25 → **30 条双向** |
| 不做 | 调度器占闸、N-F/N-G 采集面迁移、`git gc --prune` | §7 |

## 2. 导出前置背压（b90 N-90-1）

### 2.1 立项事实

`common::resource_gate` 的 `export:excel` 许可原先只在 `common::excel::export_to_excel_with_fields` 的**构造点**获取。那时 handler 已经把最多 `EXPORT_MAX_ROWS` 行读进内存——闸门保护了 xlsx 构建，却让"闸满时的一次全量 DB 读"照常发生。b90 把这条登记为 N-90-1：**若观测到 `export:excel` 的 rejected 与 DB 池等待同时上升，再给导出路由加一层前置闸**。b91 直接收口，而不是等观测：闸满时让重活根本开始，是这条闸本来就想表达的语义；观测不到不代表并发导出不会先把连接池打满。

### 2.2 落法：非持有式前置拒绝

`common::resource_gate::precheck(entry)`：

```rust
pub fn precheck(entry: HeavyEntry) -> Result<(), AppError> {
    if precheck_verdict(entry.available()) {
        Ok(())
    } else {
        record_decision(entry, false);
        Err(rejected(entry))
    }
}
```

- **不取许可**：请求占用时间不被拉长，既有 `export:excel` 的 8 路并发语义不变；真正覆盖 xlsx 构建段的许可仍由构造点 `try_enter` 获取。
- **拒绝契约与 `try_enter` 同源**：共用 `rejected()` ⇒ 429 / `Retry-After: 30` / 文案点名 `export:excel`。
- **竞态窗口内 fail-closed**：前置检查通过后、构造点取闸失败的那条路径仍会 429，没有"放行到无上限"的分支。

接线：`middleware/export_gate.rs` 的 `is_export_path`（`/export` 后缀）+ `export_gate_middleware`；挂在受保护路由 `route_layer` 的**第一条**（最内层）⇒ 在 auth → rate_limit → idempotency → pwd_gate → permission → oper_log → response_cache 全部通过之后、handler 之前执行。未认证请求不会被前置闸抢先返回 429（先 401）。

路径判据取"以 `/export` 结尾"而不是 16 条硬编码：新增导出端点沿用既有命名即自动进闸；不沿用命名的会被判据从路由源码里抓出来。

### 2.3 判据

| 判据 | 钉住什么 |
|---|---|
| `export_path_predicate_covers_registered_routes` | 从 `src/router/*.rs` 的引号串里派生全部 `/export` 路径，**16 条**；少于 16 条即判据拒绝（扫不全 ≠ 没缺口）；相似但非导出路径（`/exportAll`、`/exporters`、文件 URL）不得误伤 |
| `export_gate_is_mounted_and_runs_before_the_handler` | 路由源码里必须有真实的 `.route_layer(from_fn(export_gate_middleware))`（注释里的同形文本不算）；生产码视图里 `precheck(` 必须排在 `next.run(req)` 之前；顺序反例必须能被同一条判据抓到 |
| `precheck_rejects_with_the_same_429_contract_without_taking_a_permit` | 可用数 >0 放行 / =0 拒绝；拒绝响应 429 + `Retry-After` + 点名入口。**刻意不占全局闸**（占满会让并行导出用例偶发 429） |
| `integration_tests::resource_gate::export_route_is_not_broken_by_the_precheck_layer` | 空闸时 `GET /system/ai/history/admin/export` 必须 200 + xlsx content-type；同样不占满闸 |
| 接线反查表新增一行 | `export:excel` 的第二条接线点 `src/middleware/export_gate.rs` / `next.run(req)`；反查文件数 15 → **16**，同一入口多行在去重后仍恰好等于 `HeavyEntry::ALL` 的成员数 |

## 3. 缓存运维页的失败态（b90 N-90-4）

### 3.1 立案事实

b90 已把"列表为空时的加载失败"接进 `ListEmpty`，但**列表非空时的刷新失败**只弹一个 5 秒 Toast、旧数据留在原地。缓存页是运维排障入口：网络故障时页面既没有持续可见的"这是旧数据"信号，也没有重试入口。键值详情更糟：点 B 键失败时右侧继续显示 A 键的值——页面把两个键的内容绑在了一起。

### 3.2 行为矩阵

| 场景 | 旧行为 | 现行为 |
|---|---|---|
| 初次加载失败（空列表） | `ListEmpty` 加载失败态 + 重试 | 不变 |
| 成功后再刷新失败（非空列表） | 清空成"暂无数据"或只弹 Toast | **保留旧数据** + 顶部 `el-alert` 错误条（含重试）；错误条只在"有旧数据"时出现 |
| 切换到另一个缓存失败 | 旧缓存的键可能挂在新缓存名下 | 换目标时先清空键与错误；失败后键列表为空、`ListEmpty` 显示加载失败 |
| 同一缓存刷新失败 | 清空键列表 | 保留旧键 + 顶部错误条；重试目标仍是同一缓存（选中即记 `nowCacheName`） |
| 键值详情失败 | `.catch(() => {})`，右侧继续显示上一个键 | **先清空 `cacheForm`** 再发请求（表单卸载，旧值不可见）；取值期间显示独立加载态（`valueLoading`）；失败显示错误块 + 重试；重试目标记在 `lastValueKey` |
| 重试成功 | — | 清掉错误态与错误条，数据回到新结果 |

### 3.3 测试

`src/views/monitor/cache/cachePages.test.ts` 共 **8 例**，覆盖上表全部行：初次失败走 `ListEmpty`、非空刷新失败保留旧数据并出现错误条、换目标失败清键、同目标失败保留键、键值详情失败清旧值并可重试、缓存统计两表各自保留旧数据并各出一条错误条、取值期间只显示加载态且不显示上一个键的内容、统计页初次失败走加载失败态。只 mock 重依赖（API / modal / i18n），页面自身逻辑真实执行。

## 4. 后端静默失败收口

判据不是"这算不算错误"，而是**失败之后谁能看见什么**。

### 4.1 导出任务终态（`sys_oper_log_handler.rs`）

任务一旦创建就必须落终态。原实现四处 `let _ = state.task_service.{fail_task,update_progress,complete_task}(…).await` 把错误吞掉 ⇒ 任务中心永远停在 running，而 `db_state_audit` 的卡死判据只能看到症状、看不到成因。现四处均改为：

```rust
if let Some(tid) = task_id
    && let Err(err) = state.task_service.fail_task(…).await
{
    tracing::warn!(task_id = tid, action = "fail_task", error = %…, "导出失败终态未能落库（任务会停在 running）");
}
```

错误串过 `redact::fold_abs_paths`（C.9：日志不带绝对路径）。锁 `task_transitions_must_not_be_silently_ignored`：生产码视图 0 处 `let _ = state`、`.task_service` 至少 5 处（创建 + 四处终态）、`action = "fail_task"` 恰 2 处、`update_progress` / `complete_task` 各 1 处，配合成双向。

### 4.2 TOTP best-effort 写（`totp_handler.rs`）

三处失败计数（verify / disable 密码错 / disable 验证码错）是防暴力限流的 best-effort 写，失败不阻断业务是对的；但**必须留痕**——否则限流降级时运维只看到"验证码总是错"，看不到存储故障。现三处 `incr_with_ttl` 的 Err 均 WARN；pending 键删除失败只记 DEBUG（键会随 TTL 过期，不构成安全面）。锁 `totp_best_effort_writes_must_leave_a_trace` 钉 0 处 `let _ = state`、3 处失败计数留痕、1 处 pending 留痕。

### 4.3 上传目录兜底创建（`common/upload.rs`）

兜底目录创建失败原为 `.ok()`。后续写入本来就会返回具体错误，但"目录建不出来"这条成因必须留在日志里。现 WARN，且路径只打 `file_name()`（C.9）。锁 `fallback_dir_creation_failure_must_leave_a_trace` 钉缺陷形状不得回归 + 合规写法不得误报。

### 4.4 死代码

`handler/monitor_log_handler.rs` 的 `tail` 曾把文件大小一路带出闭包，最后只有 `let _ = size;`。本次把闭包返回类型收成 `Vec<LogLine>`，删除该字段与占位行——不是新增一个"以后可能用"的字段。

## 5. 悬挂提交：合并归档而不是不可逆清理

### 5.1 事实

`stepby-vue` 累计 **20 枚** lint-staged 用 `git stash create` 留下的备份提交不可达（b86 的 13 枚 + b87/b88/b89/b90 各批新增）。每枚的内容定性已写进基线 `dispositions`（b86 集体分层回查 + 后续树哈希比对），但"不可达"这件事本身一直在（b86 N-5 明确禁止 `git gc --prune`）。

**b91 自己的那次前端提交（`2d201c4`）又产生 1 枚备份 `249fd9d`**——这正好说明"归档一次就永久干净"是错的：钩子每提交一次就留一枚。处置按同一通道走到 21 枚（先登记证据 → 归档 → 基线并入 `archived`），并把"每批提交后复跑审计"作为纪律而不是一次性动作。

### 5.2 处置

用 `git commit-tree` 造一枚**归档提交**，把 20 枚全部作为 parent：

- 提交：`0d370c0b3fece4d8b120d21c0cc16040b0e9ba21`（`archive: b91 合并归档 lint-staged 不可达备份（20 枚；逐枚证据见 docs/optimization/dangling-audit-baseline.json）`）
- 引用：`refs/archive/lint-staged-backups`
- 父提交：**20**；tree：`1b5b643a6545341b3b51cd608011b196ba81d6f5`（与 b90 提交后的 `HEAD^{tree}` 相同 ⇒ 归档提交本身不引入任何新内容）
- 结果：`git fsck --dangling --no-reflogs` 的 dangling **commit = 0**；20 枚及其全部 tree/blob 从此可达，任何 `git gc` 都不会清除它们
- **b91 提交后追加**：`249fd9d`（`2d201c4` 的 lint-staged 备份，其 `^{tree}` 与新 `HEAD^{tree}` 逐字符相同（`e7b4ce7f…`）、`git diff --name-only 249fd9d HEAD` = 0 文件）已作为第二 parent 并入新的归档提交 `0972a0ef3fe70bcf2c23f8d256e374b0408909cb`（第一 parent 是 `0d370c0`），引用指向新 tip；`archived` 段 20 → **21**，`--update-baseline` 两次（登记 → 并入归档）均走工具通道，无手工改集合

为什么不是 `git gc --prune`：清理不可逆，且 b86 N-5 把处置权留给人工裁定；归档把"不可达"变成"可达但不在分支上"，既消除了悬挂，又保留了内容与逐枚 SHA 的可核对性。

### 5.3 审计判据的配套改造

原审计只认"集合差"：基线里消失的 SHA 一律打"被 gc 或恢复可达"的提示，且**三仓悬挂为空 + 基线非空 ⇒ 判红"采集面坏了"**。归档之后这一句会把合法处置报成故障。改造如下：

| 函数 | 作用 |
|---|---|
| `ARCHIVE_REFS` | 仓 → 归档引用名（当前只有 `stepby-vue`） |
| `archive_commits(repo, ref=None)` | 引用覆盖的提交集合；引用不存在/取不到 ⇒ **None**（不得返回空集冒充"引用存在但为空"） |
| `commit_object_exists(_at)` | `git cat-file -e <sha>^{commit}`：判断对象是否还在本仓 |
| `missing_archive_verdict(any_object_present)` | 缺引用时定性：对象还在 ⇒ `lost`（引用被删，必须红）；对象也不在 ⇒ `absent`（新克隆/已不可逆清理，核对不适用，只留痕） |
| `gone_is_explained(gone, archived)` | 基线里消失的提交是否**全部**落在归档引用内；`None` 或空消失集一律不算解释 |
| `archived_integrity_failures(baseline)` | 每轮逐枚核对基线 `archived` 段：引用存在且 `rev-list` 覆盖全部登记提交；引用缺失但对象还在 ⇒ 红 |
| `missing_archive_evidence(payload)` | `archived` 段里没有逐枚证据的提交一律点名——归档不能成为"绕过 `dispositions`"的通道（`--update-baseline` 拒绝落盘） |

基线新增 `archived` 段（`ref` + 20 个完整 SHA，b91 追加后 21 个），`--update-baseline` 在归档解释成立时自动把消失枚并入该段；`dispositions` 原样保留（21 条证据不因归档丢失）。`audit()` 返回值由 4 元组扩为 5 元组（新增消失枚的分因），正控的"空集合 + 基线非空"只在**归档未解释**时判红。

### 5.4 变异证伪

| 变异 | 结果 |
|---|---|
| 把 `archived.stepby-vue.ref` 改成不存在的引用 | `EXIT=1`：`归档引用 refs/archive/does-not-exist 不存在 ⇒ …失去载体` |
| 把 `archived` 里一枚 SHA 改成 `f…f` | `EXIT=1`：`归档引用 … 不再覆盖 …（首枚 fffffffff）⇒ 归档被动过` |
| 还原后 `md5sum` | 与变异前逐字节一致（`bdef0895…`） |

`--selftest` 新增：解析器活体正控（临时仓里 A/B 两枚必须被 `dangling_commits_at` 数到）、挂 `refs/stash` 后 A 不再 dangling 而 B 仍是、`commit_object_exists_at` 真/假双侧、`gone_is_explained` 四向、`missing_archive_verdict` 两向、真仓归档引用覆盖 21 枚。条数由脚本自打：**30 条双向**。

### 5.5 边界（按实登记）

- **只判 commit**：本仓仍有 **40** 个 dangling blob/tree（`git fsck --dangling` 的其它行）。它们没有提交元数据、没有"内容有没有着落"的判定对象，不在本审计的采集面；`git gc --prune` 仍禁止（不可逆，处置留人工）。
- **归档引用是本仓本地的**：新克隆不会带上 `refs/archive/*`，也不会带上这些对象。此时审计明确打"本仓没有归档对象 ⇒ 核对不适用"，**不读成"归档覆盖通过"**；若对象还在而引用没了，则照旧判红。
- **不改变 CI 边界**：`dangaudit` 本体仍不进 `ci.yml`（新克隆的 `.git/objects` 不含这些对象，集合差在 CI 里无意义）；`dangsynth` 自检不受影响。

## 6. 验证

> 收口期按下面的顺序在**最终字节**上跑完并回填：main 全量 → 后端单测/前端单测与构建 → deep 全量 → a11y → 80 把电池 → backendlog/operlog → 三仓提交与树哈希。本节数字必须在提交前从日志正文重新取一次，不沿用任何未跑完的中间值。

| 门禁 | 结果 | 凭证 |
|---|---|---|
| 后端 fmt / clippy | `cargo fmt --all -- --check` EXIT=0；`cargo clippy -j 4 --all-targets -- -D warnings` EXIT=0（26.47s） | `_scratch_b91_fmt_check.log` + `_logs/b91_clippy.log` |
| 后端 lib tests | **1733 passed / 0 failed / 1 ignored / EXIT=0**（194.62s；`--list` 1734；`integration_tests::` 唯一名 341 = 340 执行 + 1 ignored；相对 b90 +7 / 消失 0） | `_logs/b91_libtest.log` + `_logs/b91_libtest_list.log` |
| 前端 vitest | **118 文件 / 1424 例 / EXIT=0**（21.29s；+1 文件 / +8 例 = `cachePages.test.ts`） | `_logs/b91_vitest.log` |
| 前端 eslint | 全仓 EXIT=0，0 warning / 0 error | `_logs/b91_eslint.log` |
| 前端 typecheck | `vue-tsc --noEmit` EXIT=0 | `_logs/b91_typecheck.log` |
| 前端构建 | `npm run build:embedded` EXIT=0；入口 `index-l-YxQqNU.js` / **5,815,378 B** | `_logs/b91_build_vue2.log` |
| 后端构建/重启 | `cargo build -j 4` EXIT=0（37.89s）；`:8080` PID 19300，`/captchaImage` 200 | `_scratch_b91_build.log` + `_logs/b91_start_backend.log` |
| main 全量 | **144 功能 / 1265 断言（1257 ✅ + 8 SKIP + ❌0）/ EXIT=0**；汇总行 `总计: 1265 通过: 1265 失败: 0 其中 SKIP: 8` 同源；clickfail 0、pageErrors 0、bizPartial 0、console 未分类 0；浏览器会话 09:58:27–10:30:44 UTC | `stepby-vue/tests/e2e/_logs/_main_b91_full3.log`（`.exit`=0）+ `stepby-vue/tests/e2e/screenshots/test-report.json` |
| deep 全量 | **93 模块 / 1366 ✅ / ❌0 / 32 SKIP / EXIT=0**（3061.9s；数据集自证窗口 2026-10-25 10:37:32.769–11:28:40.214 UTC；需求集 `totalVerdictRows=1398 / planned=93 / attempted=93 / 零判据模块 0 / envNetworkAbort 0 / rows 2297`；93 条模块结束行求和 1366/❌0；段首预检"入口 `index-l-YxQqNU.js` / 5,815,378 字节 — 新鲜且服务一致"；对同批 b90 full4 跑 `deep-verdict-diff`：两轮各 1398 条逐条一致、翻转 0） | `stepby-vue/tests/e2e/_logs/_deep_b91_full.log`（`.exit`=0）+ `screenshots/deep-e2e-reqstats.json` + `_logs/b91_deepdiff.log` |
| a11y | **56 路由 / PASS=560 / FAIL=0 / EXIT=0**（14:36:24–14:41:03 UTC；逐路由求和 56 行 = 560 = 汇总行；段首预检"入口 `index-l-YxQqNU.js` / 5,815,378 字节 — 新鲜且服务一致"） | `_logs/b91_a11y.log` |
| 80 把门禁 | **PASS 80 / FAIL 0 / UNRUN 0**（785s；电池内 libtest 同数 1733/1 ignored（188.04s）、vitest 118 文件/1424 例；actgate 56 页/404 动作/覆盖 100%/点击证据 338（83.7%）/backlog 44→44/stateLocked 22→22/行内动作面 100%（Σ59）/56:56 落定/逐页明细与基线完全一致；perfthrottle 两档全达标；endpcov 197 写路由/106 触达/106 未触达逐条已签名、与基线逐条一致；storm 230 键→230/7229 次无退步；clickfail deep 9/未救回 1/已登记 1、main 0；console 11 条/命中 11/16 次/兜底 0；dangaudit 三仓 0 枚；tenant 611 文件/候选 8/PASS；docnum 12 项一致） | `_logs/_gates_b91.log` + `_logs/b91_gates_inner.log`（`.exit`=0） |
| backendlog / operlog | **backendlog：窗口 09:47–14:45Z，窗口内 2578 条（INFO 2519 + WARN 58 + ERROR 1，全文件 5806、窗口外 3228 不参与判定）/ 扫描 59 / 已登记 59 / 未登记 0 / 非 tracing 行 0 / 允许表未命中 0 / 条件型豁免未触发但生产者仍在 6 / 整机停顿 0 / 允许表 24 条 / EXIT=0；operlog：同一窗口 638 条操作 / 110 条失败 / 已登记 110 / 未登记 0 / 允许表未命中 0 / 允许表 84 条 / EXIT=0** | `_logs/b91_gates_inner.log`（`backendlog` / `operlog` 段） |
| 悬挂提交 | 三仓 dangling commit **0**；基线 `archived` 段 **21 枚**挂 `refs/archive/lint-staged-backups`（初始 `0d370c0` + 追加 `0972a0e`），逐枚 `rev-list` 核对；新增的 `249fd9d` 先按树哈希定性（`^{tree}` = `2d201c4^{tree}` 且 diff 0 文件）再登记/归档；`--selftest` 30 条双向；两处盘上变异各判红后按 md5 还原 | `_logs/b91_dang_after_archive2.log` / `_logs/b91_dang_update_step2.log` / `_logs/b91_dang_selftest5.log` |

两处已知中间态：`main` 首轮（`_main_b91_full2.log`）因发现 `valueLoading` 在清空表单后不可见而主动中止并重建前端；`full3` 是重建后 `index-l-YxQqNU.js` 上的权威轮，产物预检"新鲜且与服务一致"。

## 7. 待处置

| 编号 | 事项 | 建议 |
|---|---|---|
| N-91-1 | `git fsck --dangling` 里仍有 40 个非 commit 对象（blob/tree） | 无提交元数据、无内容着落判定对象；`git gc --prune` 不可逆，处置留人工裁定（b86 N-5） |
| N-90-2 | `alert:evaluate` 的调度器全表评估未占闸 | **已于 b92 收口**：`alert_eval_once` 现在持有 `alert:evaluate` 许可覆盖整轮评估，闸满 ⇒ 本轮跳过 + WARN + 下一轮重试（规则不丢），见 `quality-batch-92-2026-10-25.md` §2 与接线反查 16 → 17 文件 |
| N-90-3 | N-F / N-G 仍留给后续批次 | 理由见 b90 §6；改 N-F 必须重签 deep 全量 |
| N-90-1 | ✅ b91 收口：导出路由前置拒绝（不持有许可） | 见 §2；构造点许可仍在，前置层只做 fail-closed 早拒 |
| N-90-4 | ✅ b91 收口：缓存页非空刷新失败的错误条 + 键值详情清旧值 | 见 §3 |
| b88 N-H / N-I | 非行内控件面动作总数无闸 / 测试库单轮积压 | 继承项，未在本批动；动之前先答"这一面按什么尺守恒"与"回收作用面" |

## 8. 提交面

| 仓 | 提交 | 树哈希对账 |
|---|---|---|
| `stepby-axum` | `92277ab752f6fdb6119be85891c4f9877bb8e32b`（`feat(quality): 批九十一后端——导出族前置背压（不持有许可）、任务终态/TOTP/上传目录静默失败收口`） | 提交前 `git write-tree` = `a75e9049d1f8889ac5c284971f924cddcf6706a4`；提交后 `HEAD^{tree}` 逐字符相同（钩子一字未改）；提交后工作树干净 |
| `stepby-vue` | `2d201c45c25db51640da3a6af9cd9311b93f7210`（`feat(quality): 批九十一前端——缓存运维页失败态与键值详情清旧值；e2e 基线同批重生成`） | 提交前 `git write-tree` = `e7b4ce7fe123091936905300a7f9f4c738602f26`；提交后 `HEAD^{tree}` 逐字符相同（lint-staged 未改任何字节）；提交后工作树干净 |
| 悬挂归档 | 追加归档 `0972a0ef3fe70bcf2c23f8d256e374b0408909cb`（parent = `0d370c0` + `249fd9d`），`refs/archive/lint-staged-backups` 指向新 tip | `249fd9d^{tree}` = `2d201c4^{tree}` = `e7b4ce7f…` 且 `git diff --name-only 249fd9d HEAD` = 0 文件 ⇒ 归档前已完成内容定性；基线 `archived` 20 → 21，两步 `--update-baseline` 均走工具通道 |
| 根仓 | `c217129c2127ce42ff32fdba285a89e9f98a6754`（`docs(quality): 批九十一收口——台账/AGENTS 凭证回填、悬挂备份合并归档与三仓树哈希对账`） | 提交前 `git write-tree` = `a91a5f84ec0ec195b1a39e8246d8adfa70a0abf8`；提交后 `HEAD^{tree}` 逐字符相同；提交后工作树干净 |

> 三仓提交前均手跑了钩子要做的事（`stepby-vue`：`eslint --fix` + `prettier --write` 全部 unchanged；`stepby-axum`：`cargo fmt --all` 无差异），所以树哈希相等不是"钩子恰好没跑"，而是"将要测的字节就是将要提交的字节"。
