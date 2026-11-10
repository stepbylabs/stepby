# 质量批次 b175 台账（2026-11-10）

轮次：**增量轮**（全量轮排在 b180；本轮只跑变化面 + 影响面 + 收口静态与数据面）。
变化面四族：**回放运行「每录制至多一条 running」下沉为数据库约束（N-172-A 收口）**（后端）、**类型债 316 → 237（−79，−25%）**（前端）、**图标注册表采集面补齐 kebab-case 并登记四枚漏网图标**（前端）、**代码生成 ZIP 的跨次字节可复现**（后端）。

## 1 家族分析与根修

### 1.1 回放运行唯一性：应用层判据之外的硬约束（后端，N-172-A）

**立案的缺口**：b174 把「读 running → 建任务 → 落运行行」收进 `write_guard` 原子窗口，但窗口释放后只剩应用层判据——判据与落库之间没有任何违反唯一性的硬保证。任何绕过闸的旧版本实例、或闸后端短时不可用后恢复的并发请求，都能把第二条 `running` 写进去；两条运行记录交错推进时，目标 API 会收到两轮同样的写，且运行行本身没有唯一性判据能说清哪条结论算数。

**落法（DB 约束 + 存量收敛，两件事都必须做）**：

- 迁移 `m20261110_000001_op_recording_run_active_unique`：**同一 `recording_id` 至多一条 `status='running'`**。SQLite / PostgreSQL 走部分唯一索引（`WHERE status = 'running'`）；MySQL 8.0 不支持部分索引，用 STORED 生成列 `active_recording_id = CASE WHEN status='running' THEN recording_id ELSE NULL END` + 普通唯一索引——MySQL 的唯一索引允许多个 NULL，恰好等价于只约束 running 行。SeaORM 实体不认识这个生成列，这是刻意的：它只服务约束，不参与任何读写。
- **建约束前先收敛存量**：每录制保留 `MAX(run_id)`（最新那条），其余落 `failed` 并补 `finished_at`——**保留**已落库的计数与逐步骤明细（那是崩溃/旧版本留下的真实证据，迁移没有资格把它们换成 `[]`）。收敛读取失败一律上抛：这是唯一不可逆的一次性迁移，`Err` 折成「没有重复」会永久阻止重试（AGENTS 铁律·多租户第 1 条）。
- **交付口径**：`sys_op_recording*` 三张表在 `MIGRATION_ONLY_TABLES`（整模块由迁移管理、无 initialize 兜底），因此新约束也随迁移下发——补一条 initialize 兜底会与迁移形成第二事实源。

**应用层与之咬合的三层**：

- `repository::op_recording::find_running_run_of(recording_id)` **不按 tenant 过滤**（运行行的 `tenant_id` 是发起者租户，而「同一录制不重复执行」是录制维度全局不变量）；调用方拿到它只用于分流「真在跑 ⇒ 409」与「陈旧孤儿 ⇒ 回收」。
- `service::op_recording_replay::start_locked` 闸内重读、真在跑 ⇒ `conflict_already_running(run_id)`（409 点名运行号），陈旧 ⇒ `reclaim_stale_run`（只按主键改行、`fail_task` 留痕）；运行行插入的 `Err(e) if is_unique_violation(&e)` 再读一次分流，映射成同一个 409——判据漏了，写也进不去；写进去了，用户看到的仍是同一个可读的 409。
- `is_unique_violation` 提为 `pub(crate)`（仓储与服务层共用同一识别口径，不各写一份三方言字符串匹配）。

**判据（5 条新测，逐名）**：

- `integration_tests::write_guards::test_replay_start_conflict_is_global_across_operator_tenants`：租户 5 的录制 + 直插 `tenant_id=0` 的 running 夹具 ⇒ 租户令牌 start 必须 **409 且 msg 含运行号**、零新任务行、运行行仍 1。
- `integration_tests::write_guards::test_active_run_unique_index_exists_and_bounds_running`：`PRAGMA index_list('sys_op_recording_run')` 断言 `uk_op_recording_run_active` 在册；同录制第二条 running 被拒且报错含 `unique`；首条收口后可再插。
- `repository::op_recording::tests::active_run_unique_index_rejects_second_running_and_allows_after_settle`：同录制第二条 running 被拒且 `is_unique_violation` 认出；非 running 历史行不受约束；收口后可再开。
- `repository::op_recording::tests::find_running_run_of_is_global_across_operator_tenants`：录制属租户 7、运行行 `tid=0` 仍可见（判据不是「按租户查」）。
- `service::op_recording_replay::tests::running_run_lookup_is_recording_scoped_not_tenant_scoped`：形状锁——`find_running_run_of` 体内不得出现租户谓词、必须按 `recording_id` 过滤；`start_locked` 体内 `find_running_run_of(` 恰 2 处、`is_unique_violation(` 恰 1 处（防止有人在闸外偷读一次当快速失败路径，把原子性重新拆掉）。

### 1.2 类型债 316 → 237（−79，−25%）

**逐族根修，不做「整体 any 化」**：

| 族 | 落法 |
|---|---|
| 表格 `:row-key` 的类型面 | 约 30 个列表视图 **62 处** `:row-key="(row: X) => String(row.id)"`（operlog 取 `operId`、user 取 `userId`）；`authRole.vue` 抽 `getRowKey(row: SysRole)`。判据是 EP 的 row-key 契约本来就要求 string/number，模板里不再让 `row` 落成 `any` |
| `RightToolbar`（原 9 条） | 去 `eslint-disable vue/no-mutating-props`；`props.columns as ColumnsProp` 统一收窄、`transferData` / `dataChange` / 初始化 / `saveStorage` 同源；`printData as Record<string, unknown>[]` |
| `Settings`（原 10 条） | 所有 el-switch `v-model` 改 `:model-value` + `@update:model-value`；`BooleanLayoutKey` 条件类型把回调键限制在布尔字段；`setLayoutFlag(key, value) { settingsStore[key] = value === true }`；主题模式与页签样式各加只认合法值的回调整理 |
| `TagsView`（原 10 条） | `selectedTag = ref<View>({ path: '', meta: {} })`、`isActive(r: View)` / `isAffix(tag: View)`；新增 `tagIcon(tag: View): string`（`meta.icon` 为 string 且不为 `#`）；`toView(route)` 保留 `matched` 供 `viewKeepAliveName`；ScrollPane 的 `wrapper: HTMLElement = $scrollWrapper` 修 rAF 闭包窄化 |
| 其余散点 | `genInfoForm` 的 el-tree-select 改 `value-key="menuId"` + `:props="{ label: 'menuName', children: 'children' }"`（原 `:props.value` 是 EP 不认的键）；`GenTableColumn[]` / `SysMenu[]` / `PropType<GenTable[]>` 显式声明 |

**工具面读数**（`check-vuetsc.mjs`）：本轮 **237 条 / 89 文件**，活性探针 **2/2** 命中（「类型面是活的」先成立，条数下降才敢读成债下降）；按码 `TS2322=202 TS2345=22 TS2769=4 TS2339=3 TS18048=2 TS2353=1`（工具只列前 6 族，余 3 条为低频码）。**清零 12 个基线文件**：工具逐条点名 5 个（`ExcelImportDialog` 1、`ImagePreview` 1、`RightToolbar` 9、`Settings` 10、`TagsView` 10），另有 7 个同类文件本轮零错误（工具只打 ℹ，不判红）。**新增文件带新错误 0、变多个数 0**；`--update-baseline` 先比后写落新断面（316 → 237）。

### 1.3 图标注册表：采集面只认 PascalCase，kebab-case 从来不在面上（前端）

**立案的两件事**：① 守卫只扫 PascalCase 标签，而 `TagsView` 写的是 `<arrow-left />` / `<arrow-right />` ⇒ **kebab-case 用法结构上不在采集面里**；② `ImagePreview` 的 `<picture-filled />` 与 `ExcelImportDialog` 的 `<upload-filled />` 也没进注册表——EP 对未注册图标名是**静默**的（渲染空白，不抛错），门禁因此长期常绿。

**落法**：

- `svgicon.ts` + `vue-globals.d.ts` 三处同步登记 `ArrowLeft` / `ArrowRight` / `PictureFilled` / `UploadFilled`（import、elementIcons 映射、GlobalComponents 声明）。
- 守卫 `elementIcons.guard.test.ts`：新增 `KEBAB_TAG_RE = /<([a-z][a-z0-9]*(?:-[a-z0-9]+)+)(?=[\s/>])/g` + `pascalCase()`，`scanIconNames` 同时扫 PascalCase 与 kebab-case，且**只与真实导出比对**（`<el-button>` → `ElButton` 不在导出表里，不会误算）；must-hit 从 5 个名字扩到 **9 个**（含 ArrowLeft / ArrowRight / PictureFilled / UploadFilled）；单跑 8 tests 全过。

### 1.4 代码生成 ZIP：同输入两次生成必须逐字节相同（后端）

**立案**：`zip` 8.6 的 `SimpleFileOptions::default()` 中 `last_modified_time = DateTime::default_for_write()` 取**墙钟** ⇒ 跨秒两次生成的 ZIP 字节不同。`BTreeMap` 定序只是可复现的一半。

**落法**：两处打包站点（预览与整包下载）都钉 `.last_modified_time(zip::DateTime::DEFAULT)`（1980-01-01）；注释写明默认值取墙钟、定序不够。**这不是改判据**：同一份输入两次生成应当逐字节相同是交付语义，判据此前只是运气绿；修完 `tool_gen::test_gen_code_zip_entries_follow_path_prefix` 从偶发失败转稳。

## 2 连带修复（守卫与门禁逼出来的）

1. **`pgscan` 红在本批新迁移的裸 SQL 写法**：`information_schema.columns` 探测原写 `from_sql_and_values`，未声明方言安全（S1/S2/S3 无一条成立）。按既有形态改 `Statement::from_string(DatabaseBackend::MySql, format!(…常量内联…))`——这条只在 MySQL 支被调用、没有占位符可声明；复跑 **未声明方言安全的裸 SQL 站点 0 处**。
2. **`tenant` 红在三条真实新候选，逐条回代码定性后按类登记**（不是把缺陷签成白名单）：`queries` + `find_running_run_of`（录制维度全局不变量，刻意不收窄 tenant）、`writes` + `reclaim_stale_run`（只按主键回写状态，归属由闸内分流保证）、`uniques` + `sys_op_recording_run.(sql)`（约束键就是录制维度）。**登记后复跑确认命中**（候选 12 → 8、采集面 566 文件、基线差集 0）——装载不抛 ≠ 对得上事实（73(a)）。
3. **`linkaudit` 计数漂移不是本批新增**：routes 441→442、apis 357→358，追溯到基线停在 b149 而 b172 新增 `GET /system/task/{taskId}/replay-ref`（前端 `src/api/system/task.ts` + 后端 `sys_task_router.rs` 两端均在、L1 dangling-api=0）⇒ `--baseline` 刷新为 `{tables:68,routes:442,apis:358,pages:134}`，复跑 **GATE PASS，L1/L2 均为 0**。
4. **`docnum` 两处现行行漂移**：`backend.libPassed` 在 AGENTS/TESTING 已写 2344 而 `current-baselines.json` 仍是 2339。同步 JSON 后复跑 `✅ 文档现行基线一致（22 项 + 派生 1 组）`。
5. **首轮电池三条 FAIL 的定性**（`PASS 101 / FAIL 3 / UNRUN 3`，`D:/tmp/b175_gates_inner.log`，1247s）：`pgscan` / `tenant` / `linkaudit` 即上三条，**没有一条靠放宽消化**；修完把 9 把静态族复验 **PASS 9 / FAIL 0 / UNRUN 0**（`/tmp/b175_static_recheck.log`：pgscan / prodsynth / hygsynth / ifletsynth / hygqualified / tsexport / linkaudit / tenantsynth / tenant）。
6. **`RightToolbar` 的数组列勾选是预先存在的真实缺陷**：`String(item.key) === key` 与 number 永不相等 ⇒ 数组列的 visible 永远改不了（列显隐勾选静默失效）。类型收窄时被翻出来，改成 `String(item.key) === String(key)` / `columns[String(key)]`——**修产品，不修判据**。
7. **取证取码的自曝**：第一次用 `python … | tail -30; echo "EXIT=$?"` 取到的是 `tail` 的退出码（AGENTS ⑫ 同一条）。此后一律 `cmd > log 2>&1; rc=$?` 再读日志，本轮所有 EXIT 读数都来自这个形状。
8. **`backendlog` / `operlog` 带显式窗口仍 `EXIT=2` 不是缺陷**：判定窗口 `2026-11-10T14:24:33Z → 14:50:00Z` 与最近一次 deep **全量**轮自证窗口（`2026-11-08T04:31:49Z → 05:23:20Z`）不相交，窗口内只有本轮分段轮流量（6 模块 / 14:31:46→14:37:02Z）⇒ 按 ㊱ 诚实 UNRUN；工具文案自己给出需要的动作「跑一轮**全量** deep-e2e（分段轮不算）」。

## 3 验证（权威读数一律取在最终字节上）

**产物与进程**（㊲ 的前置）：

- 后端 exe：`D:\Projects\stepby\stepby-axum\target\debug\stepby-axum.exe`，mtime **22:24:27**、113,426,432 字节。
- `:8080` 由 **PID 6940** 承载该 exe（`Get-CimInstance` 的 `CreationDate = 2026/11/10 22:24:31`、`ExecutablePath` 在仓内）⇒ 进程即产物。
- 前端嵌入产物 `stepby-axum/frontend-dist/index.html` 21:15:15，入口 `index-Cn9El89n.js` / **163,286 字节**。
- main / deep / a11y / actgate 四路段首预检**同读该 chunk**（㉕ 的取证形态），审计窗口起点 14:24:33Z 在重启之后。

**后端**：

| 判据 | 读数 |
|---|---|
| `cargo test -j 4 --lib` | **2344 passed / 0 failed / 1 ignored**，185.67s（`/tmp/b175_libtest3.log`） |
| 逐名对账（`scripts/libtest_diff.py`） | **新增 5 / 消失 0**：`integration_tests::write_guards` +2、`repository::op_recording::tests` +2、`service::op_recording_replay::tests` +1；`对账通过：passed=2344 failed=0 ignored=1` |
| `cargo fmt --all -- --check` | EXIT=0 |
| `clippy -j 4 --all-targets -- -D warnings` | EXIT=0（`/tmp/b175_clippy3.log`，25.25s） |
| `RUSTDOCFLAGS="-D warnings" cargo doc --no-deps --document-private-items` | EXIT=0（`/tmp/b175_docgate2.log`） |
| `-p governance` / `-p migration` | **24** / **15** passed |
| 迁移实跑（SQLite） | up 实进 **129** 条 / 待执行 0；再 up **幂等**（实进 129 / 待执行 0）；`--down 200` 实退 **129** 条 / 已应用余 0（`D:/tmp/b175_mig_up1.log`、`_up2.log`、`_down.log`） |

**前端**：

| 判据 | 读数 |
|---|---|
| `vitest run`（最终字节） | **273 文件 / 2704 例**，60.95s（`/tmp/b175_vitest_final.log`） |
| `eslint`（含 `--fix`）/ `prettier` | EXIT=0 |
| `check-vuetsc.mjs` | **237 条 / 89 文件**，探针 **2/2**；基线已落（316 → 237） |

**浏览器面（变化面 + 影响面）**：

- **main 子集**：受影响 **20 功能 + F0 = 226/226 通过、❌0、3 SKIP**（`/tmp/b175_main_final.log`，14:25:50→14:31:39Z，入口 `index-Cn9El89n.js` / 163,286 字节 — 新鲜且与服务一致）。功能集合 `8,12,21,23,36,52,56,61,64,65,66,101,103,104,107,119,129,131,141,157`，按改动面选取（TagsView 图标与页签身份、Settings 开关回调、RightToolbar 列设置、约 30 个列表页 row-key、genInfoForm 树选择、ExcelImportDialog 图标）。3 条 SKIP 逐条对因：功能 119 ② 无 SCIM 组数据行、功能 129 ① 原头像为空、③ `auth.webauthn` 能力位关——均属 b103/b127/b134 起的既有数据·前置族，不是本批新形状；点击落地失败 0 条（未救回 0、形状 0 类）。
- **deep 定点 6 模块（M1/M3/M30/M36/M88/M90）**：**241✅ / ❌0 / 1 SKIP**，311.4s（`/tmp/b175_deep_final.log`，`full=false / modulesPlanned=modulesAttempted=6`）。依据＝改动面：M1 覆盖用户/角色/菜单/文件（row-key 与 RightToolbar 的消费面）、M3 代码生成（ZIP 修复）、M30 i18n + 暗色全页（Settings 回调）、M36 页签管理（TagsView `toView`/`tagIcon`）、M88 写端点补漏、M90 录制链（回放启动 409 与运行行）。1 条 SKIP = M1「任务进度: 进度条」表格无数据（行数=0），既有数据族。
- **a11y 全站**：**71 路由 / PASS=710 / FAIL=0 / RECORDS=710**，正文「未发现无障碍问题」（`/tmp/b175_a11y_final.log`，14:37:08→14:41:29Z，同读入口 `index-Cn9El89n.js`）。
- **actgate 全站**：**71 页 / 463 动作 / 覆盖 462（99.8%）/ 点击证据 395（85.3%）/ backlog 42→42 / stateLocked 26→26 / 行内动作面 98.5%（分母固定 Σt=65）/ 71:71 页落定**，`✅ 逐页明细与基线完全一致`（`/tmp/b175_actgate_final.log`；最慢 `/tool/swagger` 3791ms，通道=请求静默 71 / 时间兜底 0，数据事件 1291 次、下溢 0 次）。**刻意不跑 `--update-baseline`**：承诺面一字未动，把一次数据态签成更松的承诺正是 ㉗ 禁的那件事。

**文档与判据面**：

- `docnum --gate`：`✅ 文档现行基线一致（JSON 22 项 + 派生 1 组（覆盖 2 个文档行））`（`/tmp/b175_docnum2.log`）。
- **门禁电池（最终字节权威轮）**：**PASS 105 / FAIL 0 / UNRUN 2（共 107，753s）**（正文 `D:/tmp/b175_gates_final.log` + 汇总 `D:/tmp/b175_gates_final_outer.log`）。逐把 `--- <name> EXIT=` 标记 **107** 枚、唯一名 **107** 个，其中 `EXIT=0` 105 / `EXIT=2` 2 ⇒ 与汇总行三数一一对上（⑧；第一版取码正则写成 `EXIT=(\S+?)(?: \((\d+)s\))?`，因时长带小数把 107 条全漏读、打印"条数 0"——"一条都没采到"与"零失败"同形，改成 `EXIT=(\S+)\b` 后才取到数）。两条 UNRUN 是 `backendlog` / `operlog` 未给窗口（电池不带窗口是设计），本批已带显式窗口补跑且结局照常 EXIT=2（判定窗口与最近一次 deep **全量**轮自证窗口不相交，㊱），故如实记 105 / 0 / 2，不写成"等价 107 / 0 / 0"。
- 电池内关键把读数（与本节各表逐数相同）：`libtest` 2344 passed / 1 ignored、`vitest` 273 文件 / 2704 例、`vuetsc` 237 条且探针 2/2 命中、`actgate` 覆盖率 99.8% ≥ 基线且 `✅ 逐页明细与基线完全一致`、`tenant --full --gate` 566 文件 / 候选 8 / 差集 0、`linkaudit` **68 / 442 / 358 / 134**（L1/L2 均 0）、`tenantsynth` 37 条双向、`preflightsynth` 48 条双向（失败 0）、`dangaudit` ✅ 无新增不可达提交。
- **文档族 20 把复跑：PASS 20 / FAIL 0 / UNRUN 0（共 20，14s）**（`D:/tmp/b175_docs20.log` + 汇总 `D:/tmp/b175_docs20_outer.log`；`mdtable` / `headingsynth` / `heading` / `entrygluesynth` / `entryglue` / `dupsynth` / `dupdoc` / `mdsurfsynth` / `mdsurfface` / `docdeltasynth` / `docdelta` / `docnumsynth` / `docnum` / `recoversynth` / `recover` / `assertscan` / `ncitesynth` / `ncite` / `eolsynth` / `eolcheck` 逐把 EXIT=0）。`docdelta` 有对象可判（工作区仍有未提交的 `.md` 差异）；提交后该把按设计返回 UNRUN（"没东西可判"不得读成"判过了"）。⚠ 这一把之后还有文档写入（§5 回填），故按 b150 那条"改文档与跑门禁不得并发"：在**提交字节**上再复跑一遍文档族、以那一轮作为文档面的权威读数。

**数据面与日志面**：

- `tenant-audit --full --gate`：**566 文件 / 候选 8 条（R6=1、R8=7）/ 基线差集 0 ⇒ PASS**（`/tmp/b175_static_recheck.log`）。采集面 565 → 566 的 +1 **可逐枚归因**＝本批新增的迁移文件 `m20261110_000001_op_recording_run_active_unique.rs` 进面（b174 断面 565）。
- `link-audit`：**tables 68 / routes 442 / apis 358 / pages 134，L1/L2 均为 0**（`/tmp/b175_linkaudit_gate.log`）。
- `seed_diff`：**漂移 0 / 豁免 95 / PENDING 0 / 运行库独有 110289 行 ⇒ PASS**；夹具由当前 exe + 第二实例重建，`seaql_migrations` **129** 条 = 仓内迁移文件数，新唯一索引在种子库已建。
- `backend-log-audit`：窗口内 **603** 条（INFO 597 / WARN 5 / ERROR 1；全文件 3232、窗口外 2629 不参与判定）/ 扫描 6 / 已登记 6 / **未登记 0** / **非 tracing 行 0** / 允许表未命中 10（按口径闸跳过）/ 条件型豁免未触发但生产者仍在 10 / **整机停顿 0** ⇒ 按 ㊱ **诚实 EXIT=2（UNRUN）**，原因见 §2.8。
- `oper-log-audit`：同窗口 **179** 条操作 / 失败 **29** / 已登记 29 / **未登记 0** / 允许表未命中 60（跳过）/ 条件型未触发但生产者仍在 1 ⇒ 同样 **EXIT=2（UNRUN）**，原因同上。

## 4 剩余挂账

- **N-174-A（继续）**：类型债剩 **237 条 / 89 文件**（`TS2322=202` 为主）。本轮清零 12 个基线文件、0 新债；下一批继续按族收敛，不动「整体 any 化」。
- **N-175-A**：MySQL 生成列与部分唯一索引的三方言 DDL 本轮只在 **SQLite** 做了 up/幂等/down 实跑；MySQL / PostgreSQL 实库需要 `STEPBY_SMOKE_DATABASE_URL`（`live_db_smoke` 是 `#[ignore]`），本批未跑——不得把 SQLite 的绿读成三方言都已实测。
- **N-175-B**：图标守卫的采集面是**静态标签**；`:is="iconName"` 这类动态图标名与 `.ts` 渲染函数里的图标不在面上（动态名本来就无法静态判定，属已声明局限）。
- **N-174-B（不变）**：陈旧 running 只做惰性回收，没有后台巡检；长期不再被启动的录制会留孤儿（只影响该录制再次启动）。启动扫描的前提是单副本或 owner 心跳，本批不做。
- **N-174-C（不变）**：`tenant-audit --full` 采集面本轮 +1 已归因（新迁移文件）；更早批次的差额仍不可逐枚归因，要可归因得让报告存逐文件集合，属判据扩张。
- **N-174-D（不变）**：回放 409 与 404 两条负路径都在允许表里且**不挂** `producer`（每轮必打），一旦不再命中就必须红。

## 5 悬挂提交审计

**提交前**（三仓只读审计，基线 `docs/optimization/dangling-audit-baseline.json`）：根仓 **0 枚** / stepby-axum **0 枚** / stepby-vue **3 枚**（`4c3689d` / `b4cf85f` / `84e032f`，均在上轮基线 `archived` 段在册），归档引用 `refs/archive/lint-staged-backups` 逐枚 `rev-list` 核对覆盖 **119** 枚 ⇒ `✅ 无新增不可达提交`（`D:/tmp/b175_dang_pre.log`）。

**三仓提交与树哈希对账**（㊲：权威轮测的字节 = 最终提交的字节；三次都是提交前 `git write-tree` 与提交后 `HEAD^{tree}` 逐字符相同 ⇒ pre-commit 钩子在提交时一字未改）：

- **stepby-axum `86fd0bc`**：tree `d64cfac5f8f9be5ad3a34979aa084f3e14d542c4`，7 文件 +735/−93（新迁移 `m20261110_000001_op_recording_run_active_unique.rs` 入库）。`D:/tmp/b175_commit_axum.log`。
- **stepby-vue `1414f8c`**：tree `6dabe0e01664c25d7b96c19451175493ee8b9955`，46 文件 +272/−153。提交前**先手跑一遍钩子要做的事**（`npx eslint --fix` + `npx prettier --write` 覆盖全部 46 个暂存文件），`git hash-object` 前后逐文件相同、`git diff` 0 行 ⇒ 钩子无可改写，嵌入产物无需重建（本节之前 main / deep / a11y / actgate 与 vitest 的读数因此仍对最终字节成立）。`D:/tmp/b175_commit_vue.log`。
- **根仓 `2cbc948`**：tree `6ae00cfbbb6d731a9bf42241859e85bfabb564e5`，10 文件 +168/−28（台账、`AGENTS.md` / `TESTING.md` 现行行、`current-baselines.json`、`link-audit-baseline.json` 的 routes 441→442 / apis 357→358、`tenant-audit-allow.json` 三条登记、两份 tenant-audit 报告仅动 `generatedAt` 与 `scannedFiles` 565→566 两行、两个子仓指针）。`D:/tmp/b175_commit_root.log`。

**提交时新增的 lint-staged 备份 `54816bd`**（`stepby-vue` 提交输出自证「✔ Done backing up original state (54816bd)!」）：

- **树级定性**：`git rev-parse 54816bd^{tree}` = `6dabe0e01664c25d7b96c19451175493ee8b9955`，与提交后 `HEAD^{tree}` **逐字符相同**，且 `git diff --name-only 54816bd HEAD` 为 **0 文件** ⇒ 结构上不可能携带任何未提交内容。这把尺比 b86 §12 的四层行级回查便宜且更强——它比的是**树**不是行（b89 推论：树哈希成立时，内容回查退化成一次哈希比对）。
- **归档**：`git commit-tree HEAD^{tree} -p fb233a8 -p 54816bd` 生成新归档 tip `2cf346c3d0664769a2871eb3358362cd09e09a78`，`refs/archive/lint-staged-backups` 前移。证据写进基线 `dispositions`（键为完整 40 位 SHA，122→123 条）后由 `--update-baseline` 走登记通道落盘（工具先打「ℹ 归档事实待登记：stepby-vue 1 枚 ⇒ 本轮由 archived 段的自动并集写入」），`archived` **119 → 120 枚**（`D:/tmp/b175_dang_update.log`）。
- **复跑**：`python -X utf8 scripts/dangling_audit.py` ⇒ `✅ 无新增不可达提交`（`D:/tmp/b175_dang_final.log`；余下 3 枚均为基线内在册项）。**未执行任何不可逆清理**（`git gc --prune` 一律禁止，b86 N-5）；处置留人工裁定。

**文档面在提交字节上复跑**：文档族 20 把在本节写定后的字节上复跑 ⇒ **PASS 20 / FAIL 0 / UNRUN 0**（`D:/tmp/b175_docs20_final.log`；`docdelta` 有对象可判——工作区仍有未提交的 `.md` 差异；提交后该把按设计返回 UNRUN，"没东西可判"不得读成"判过了"）。
