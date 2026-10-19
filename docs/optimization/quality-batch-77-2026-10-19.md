# 批七十七台账：R-11 根因收口 + 索引兜底方言纪律（2026-10-19）

> 口径延续批七十四~七十六：**"文档写了但跑不出来的东西"一律按"没写"处理**；每条判据必须能被证伪，
> 每个"PASS"必须说清这一轮真的读了哪些输入、跑了多少条。
> 本批的起点是批七十六立案的 R-11（PG 全量回滚后再前滚中断），终点是**索引 DDL 幂等**这件事
> 在整个仓库里只剩一份实现、并且第一次在 MySQL/PostgreSQL 真库上跑通。
> 过程中照出并修好 3 类真实缺陷（R-11 / R-12 / R-13），全部按真实实现闭环（无占位、无豁免、无 mock）。
>
> 工作树说明：恢复项目已按用户指令迁回 `D:\Projects\stepby`，本批所有改动**直接落在 D 盘工作树**；
> `C:\stepby-restore` 只保留取证脚本与被隔离的临时文件。

## 1. R-11 根因：把"按错误文案判幂等"整族删除

### 1.1 为什么旧做法在 PG 上是结构性错误（不是"偶发"）

旧 `IndexDdlExt` 与 initialize 兜底副本的做法是「先执行，报错再看文案里有没有
`Duplicate key name` / `42P07` / `already exists`，有就当成功」。三库实测后的结论：

| 方言 | 重复建索引的实际返回 | 旧做法的后果 |
|---|---|---|
| MySQL 8.0.46 | `ERROR 1061 Duplicate key name` | 吞掉无害（唯一成立的方言） |
| PostgreSQL 17 | `ERROR 42P07 relation already exists`，**且本事务进入 aborted** | sea-orm 一条迁移一个事务 ⇒ 吞掉首错等于废掉本条迁移剩下的所有语句，报出来的是与首错无关的二级错 |
| SQLite | `index xxx already exists` | 吞掉无害 |

`git diff` 里删除的 3 处 `msg.contains("Duplicate key name")` 判据块分别位于
`initialize/flow.rs`（`uq_flow_def_code_ver`）、`initialize/oauth_sso.rs`
（`uq_sso_consent_user_client`）、`initialize/menu.rs`（report 两表唯一索引）；
另有 5 处 `if let Err(e) … tracing::debug!("…可能已存在")` 的无条件吞错
（`ensure_flow_indexes` / `ensure_sys_pat_table` / `ensure_sys_user_credential_table` /
`ensure_user_dept_table` / `ensure_scim_group_tables`）与 1 处 warn 级吞错
（`ensure_logininfor_user_id_column`）。**8 处全删，不留豁免**。

### 1.2 新执行器（`migration/src/lib.rs`，唯一一份实现）

`parse_index_ddl` → `index_exists`（方言探测）→ 必要时 `SAVEPOINT` 隔离：

- 探测 SQL 三支各自拼到最终形态：`sqlite_master` / `pg_indexes`（限 `current_schema()`） /
  `information_schema.statistics`（限 `DATABASE()`）；索引名一律走**绑定参数**，
  不再像旧 `ensure_tenant_index` 那样把索引名内联进 SQL 字符串；
- 判据用 `SELECT 1 … LIMIT 1` + 结果集是否为空，不取 `COUNT(*)`（数值解码类型在方言间不一致，
  取不到值会静默退化成"索引不存在"）；
- `ensure_index_ddl`（自动提交上下文，兜底段用）与 `ensure_index_ddl_in_tx`（事务内，迁移侧经
  `IndexDdlExt` 用）**两个入口，一份探测逻辑**；
- 形态不认识时**不猜**：原样执行让真实错误暴露，并由判据 D 静态盯着解析面（§4）。

### 1.3 收口后的三库实测（详见 §3 活库 smoke）

SQLite / MySQL 8.0.46 / PostgreSQL 17 全部 `up → down → up` 收敛（121 条），
兜底段 11 个函数连跑 4 轮幂等，19 个索引逐个回查数据字典确认存在。
批七十六记录的"PG 重放卡在 `m20260925_000004`"是**按已应用条数推断出来的错号**，
步进式 CLI 报出的真号是 `m20260925_000003_tenant_phase3`（`uk_sys_tenant_migration_map_old`
索引残留 → 首错即"索引已存在"）。订正已写回 b76 台账 §10.3 与 §7 的 R-11 行。

## 2. R-12：MySQL 存量库上「MySQL 跳过」= 索引/唯一约束永远缺失

立案证据（对真 MySQL 8.0.46 逐条实测，非文档推断）：

```text
CREATE INDEX IF NOT EXISTS idx_t1_name ON r11probe.t1 (name)
  → ERROR 1064 (42000): … right syntax … near 'IF NOT EXISTS idx_t1_name ON …'
CREATE INDEX idx_t1_name ON r11probe.t1 (name)      -- 第二次同名
  → ERROR 1061 (42000): Duplicate key name 'idx_t1_name'
DROP INDEX IF EXISTS idx_t1_name ON r11probe.t1
  → ERROR 1064 (42000)                               -- 同族，回滚侧（R-10 已修）
```

由此得到两个结论，都是**产品缺陷**而不是"写法不优雅"：

1. `ensure_flow_graph_doc_table` 无条件执行 `CREATE INDEX IF NOT EXISTS`，而启动链是
   `.map_err(...)?` ⇒ **MySQL 存量库每次启动都在这一段硬失败**（`初始化图驱动单据表失败`）。
   这一条此前从未暴露，因为集成测试环全在 SQLite 上跑（方言差异从没被执行过）。
2. 5 处 `if !matches!(backend, DatabaseBackend::MySql)` 的"MySQL 整段跳过、注释写交由
   migration 补齐"，与架构约定（**存量库启动不跑 `Migrator::up`**，见
   `initialize/mod.rs::run_migrator_if_fresh_db`）直接矛盾：
   `sys_pat.token_hash` 唯一索引、`sys_user_credential.credential_id` 唯一索引、
   `sys_user_dept` 两索引、`sys_scim_group.external_id` / `sys_scim_group_binding` 唯一索引、
   flow 六个索引，在只靠兜底段建表的 MySQL 库上**永远不存在**。

处置：11 处调用点全部改成 `migration::ensure_index_ddl`，删除所有按方言分支
（`git diff` 中移除 9 行 `DatabaseBackend::MySql` 分支），并同步订正 6 处描述旧策略的文档注释
（`schema.rs` 三处、`scim.rs`、`ledger.rs`、`flow.rs`）。

## 3. 活库方言 smoke：接入的第一轮就抓到 4 处真缺陷

新增 `stepby-axum/src/integration_tests/live_db_smoke.rs`（`#[ignore]`，靠
`STEPBY_SMOKE_DATABASE_URL` 指向真库）。一条生命周期用例：
迁移前滚 → 兜底两轮 + 索引存在性回查 + 种子计数 → 全量回滚 → 重放 → 兜底再来两轮。

**为什么只有一个测试函数**：两段都直接 ALTER 同一个 schema，cargo 默认并行时互相拆台
（实测：并行必挂、串行全绿）。合并成一条生命周期用例把"记得加 `--test-threads=1`"
这个口头约定从根上消掉，而不是靠注释提醒。

接入后当场照出的 4 处（每一处都是我原本写在代码里的断言，而不是产品既有行为）：

| # | 现象（原文报错） | 根因 | 修法 |
|---|---|---|---|
| 1 | MySQL `ERROR 1305 SAVEPOINT stepby_idx_ddl_sp does not exist` | MySQL 的 DDL 隐式提交会**抹掉会话内所有 SAVEPOINT**，`RELEASE SAVEPOINT` 因此在**成功路径**上失败。我原先注释写的"SAVEPOINT 对 MySQL 无害"是未验证推断 | MySQL 支不做 SAVEPOINT，直接执行（没有需要保住的事务） |
| 2 | PG `SAVEPOINT can only be used in transaction blocks` | 兜底段在**自动提交**上下文里每条语句自成事务，事务块外发 SAVEPOINT 被 PG 直接拒 | 拆成 `ensure_index_ddl`（不隔离）/ `ensure_index_ddl_in_tx`（隔离），迁移侧走后者 |
| 3 | MySQL `ERROR 1061 Duplicate key name 'uk_sys_pat_token_hash'` | `parse_index_ddl` 不认 `ON sys_pat(token_hash)`（列清单不带空格）→ 走"形态不认识"分支 → **探测被整段跳过** | `table_ident` 先按 `(` 截断再归一标识符；补 3 条解析单测 + 判据 D 静态盯全仓写法 |
| 4 | MySQL `ERROR 1064`（§2 的 smoke 前置取证） | 兜底段无条件写 `CREATE INDEX IF NOT EXISTS` | §2 的 11 处收口 |

实测数据（本机，scratch 库 `stepby_smoke` 每次重建）：

| 方言 | 生命周期用例 | 耗时 |
|---|---|---|
| MySQL 8.0.46（容器 stepby-mysql） | 1 passed | 82.22s |
| PostgreSQL 17（容器 stepby-postgres） | 1 passed | 7.50s |
| SQLite（migration CLI 三趟，`target/drill_b77.db`） | 实进 121 → 实退 121 → 实进 121 | — |

## 4. 三把新静态锁（`integration_tests/ddl_dialect_discipline.rs`，6 个测试）

判据全部是机械比对，不做人工清单：

- **A 错误文案容错**：`Duplicate key name` / `42P07` / `no such index` /
  `可能已存在`（本仓吞错日志的固定指纹）在 `src/` + `migration/src/` 的**代码行**上必须为零
  （注释行由 `code_of` 排除；扫描面 ≥150 个 .rs 防空洞）；
- **B `INDEX IF NOT EXISTS`**：`src/` 下任何代码行出现即判红（MySQL 1064 家族）；
- **C 执行器纪律**：索引 DDL 字面量不得由 `ensure_index_ddl` 之外的执行器发起
  （C1 紧贴语句正向窗口 + C2 变量来源反向窗口）；
- **D 解析面覆盖**：兜底段每条索引 DDL 字面量都必须真能被 `migration::parse_index_ddl` 解析
  ——判据 D 上线时**立刻抓到** `ensure_tenant_index` 的 `format!("CREATE {kind}INDEX …")`：
  插值出来的关键字使解析失败 → 执行器静默退化成"不探测直接执行" → 12 个调用点全部失去幂等。
  改为 `if unique {…} else {…}` 两条完整字面量后转绿。这是本批唯一一次"静态锁先于活库抓到缺陷"。

变异证伪与对照组（防空洞、防虚锁）：`test_scanners_flag_synthetic_violations` 用合成样本
断言 A 命中 4 个 marker、B 认得直写与拼子句两种形态且**不误伤** `CREATE TABLE IF NOT EXISTS`、
C 认出裸 `execute_raw` 直发、放过"数组 + 统一执行器"、并对"数组 + raw 执行器"的变异体判红；
`test_unified_executor_is_actually_adopted` 要求 initialize 下 ≥8 处真实调用点；
A/B/C/D 各自还带扫描面下限（≥150 文件 / ≥15 字面量）。

## 5. R-13：列补建的 debug 级吞错（同族，一并修）

`initialize/schema.rs` 的 `ai_chat_history` 三个 token 观测列此前是
「无条件 ALTER → `Err` 一律 `tracing::debug!("…可能已存在")`」，
而同一文件里 `ensure_user_password_version_column` 早就有正确范式（表存在检查 +
`sso_has_column` 检查 + ALTER + `?`）。按正确范式改写后，真失败（类型/权限/方言差异）
不再与"列已存在"混成同一条 debug。此处还有一个已被文档记录的先例：
§5.57 注释写着"ALTER 报错被吞 ⇒ 回填成死代码（schema 等价性总锁实测发现）"——
即这个吞错点**以前就咬过一口**，本批把它摘掉。

同族还有一处一并收了：`initialize/tenant.rs` 多租户索引回填里
`if let Err(e) = ensure_tenant_index(...) { tracing::debug!("…创建跳过") }`。
执行器改造后 `ensure_tenant_index` 只会在**真失败**时报错（已存在会被探测跳过），
继续用 debug 就是把失效藏进噪声；按仓内既有口径（Phase 3 / 性能索引兜底）升级为
`tracing::warn!("…创建失败（不阻断启动，请人工核查）")`。

## 6. CI 变更（`.github/workflows/ci.yml`，actionlint 1.7.7 干净）

`migration-matrix` 每个方言现在是四步：

1. `cargo run -p migration`（前滚）
2. `cargo run -p migration -- --down`（全量回滚，R-10 档位）
3. `cargo run -p migration`（**回滚后重放**——批七十六"故意不放"的第三趟，本批收口后进 CI）
4. `cargo test -j 4 --lib live_db_smoke -- --ignored`（活库方言 smoke，R-11/R-12 防回潮）

## 7. 门禁与验证清单（全部本轮实测）

| 项 | 命令 | 结果 |
|---|---|---|
| 后端全量单测 | `cargo test -j 4 --lib` | **1544 passed / 0 failed / 1 ignored**（138.68s；上批基线 1538） |
| 迁移 crate 单测 | `cargo test -j 4 -p migration` | 12 passed（含 3 条新增解析形态） |
| Clippy | `cargo clippy -j 4 --all-targets -- -D warnings` | 0 警告 |
| rustfmt | `cargo fmt --check`（主 crate + migration） | 干净 |
| 前端单测 | `npx vitest run --reporter=dot` | **99 files / 1246 tests 全绿**（17.45s；基线与上批一致，本批未改 vue 业务代码） |
| 活库 smoke | §3 表 | MySQL / PG 均 1 passed |
| dialect_audit | `python scripts/dialect_audit.py --gate` | 无 FINDING（590 文件，271 条合规方言 token） |
| recovery_gap | `python scripts/recovery_gap.py --strict-docs` | 基线缺失 0 / 代码级悬挂 0 / 文档级悬挂 32（未定性 0） |
| md_table_guard | `python scripts/md_table_guard.py` | 53 文件全通过 |
| rust_hygiene / iflet_ok | 各自脚本 | open 0 / qualified 0；if-let-Ok-with-await 0 |
| ts_export_audit | `python scripts/ts_export_audit.py --build` | 声明 86 = 实出 86 = 库内 86 |
| e2e_assertion_scan | `python scripts/e2e_assertion_scan.py` | 合计 0 处 |
| sensitive_route_audit | 脚本 | 敏感写端点全部拥有自有档位 |
| db_state_audit | 脚本 | CRIT 0 / WARN 0 / INFO 8（表 66） |
| view_reachability_scan | 脚本 | 144/144 可达，孤儿 0、断链 0 |
| config_structure_audit | `python scripts/config_structure_audit.py --gate` | 无 FINDING（**见 §8 的默认路径修复**） |
| tenant-audit | `node scripts/tenant-audit.mjs --full` | exit 0，候选 10 条（R5=2 / R6=1 / R8=7） |
| link-audit | `node scripts/verify/link-audit.mjs` | exit 0 |
| helm_values_audit / helm_render_matrix / nginx 渲染 | 三个脚本 | OK / 10 条形态全符 / `nginx -t` 通过 |

## 8. 顺手修掉的"门禁自己在骗人"问题（共 4 条）

1. **`scripts/config_structure_audit.py` 的 `--root` 默认值硬编码
   `C:\stepby-restore\merged`**——工作树迁回 D 盘后，它会一直审一棵过期树并给出假绿。
   改为从脚本位置反推仓库根（`--root` 仍可覆盖），文档行同步更新。
2. **`migration/src/lib.rs` 里 `Migrator` 的 `#[async_trait::async_trait]` 写了两遍**
   （HEAD 已提交状态就有，非本批引入）。重复 proc-macro 属性今天能编译，但它是
   "没人读过这段"的证据；摘掉一条。
3. **另外三把门禁的默认输入仍指向恢复树 `C:\stepby-restore\merged`**（§12.2 明细）：
   `helm_values_audit.py --root`、`helm_render_matrix.py` 的 `CHART_HOST`、
   `helm_nginx_conf_render_check.py` 的 `CHART`/`NGINX_CONF`、`recovery_gap.py` 的
   `--merged/--axum-clone/--vue-clone`。工作树迁回 D 盘后它们各自审一棵**过期副本**并打 OK，
   其中 `helm_nginx_conf_render_check.py` 更隐蔽——它的判据②是"Helm 变体与 `stepby-vue/nginx.conf`
   逐行等价"，两边都取旧树时**必然等价**，锁完全空转。已全部改为从脚本位置反推仓库根
   （历史/取证副本只能靠显式 flag 传入），并从 `D:\Projects\stepby` 重跑取净结果。
4. **判据源缺失时"返回空集合"就是第二层假绿**：`helm_values_audit.audit()` 原先在
   chart 目录不存在或未装 pyyaml 时 `return set(), set(), set()`，`--gate` 于是打印
   `HELM_VALUES_AUDIT OK`——"根本没跑"和"跑了且干净"不可区分。改为返回带
   `<无法核对：…>` 哨兵的集合（gate 判 FAIL），`--selftest` 缺 pyyaml 也从 `SKIP + 0`
   改成 `✘ + 1`（自检不得静默跳过）。

## 9. 一处未定性观察（诚实记录，不粉饰）

`integration_tests::ai_config::test_ai_config_platform_only` 在本批第一次全量跑时失败过一次；
随后的 5 次运行（1 次全量 + 3 次 `ai_config` 子集 + 1 次全量）**全部绿**，单条隔离跑也绿。
已排除：测试库路径由 `unique_temp_db_path()`（pid + 进程内单调计数）生成，不存在跨用例共用
同一 sqlite 文件的竞争面。未拿到那次失败的原始错误串（当时的命令没保留输出），
因此**不写成"已定位"**，也不加豁免：若下轮复现，先取错误原文再定性。

## 10. 本批改了哪些文件

`stepby-axum`：`migration/src/lib.rs`（执行器 + 解析器 + 3 条新单测）、
`migration/src/migrations/m20260924_000006_scim_external_id.rs` 与
`m20260925_000001_multitenant_phase2.rs`（rustfmt 归一，逻辑同 b76）、
`src/initialize/{flow,menu,oauth_sso,schema,scim,tenant,ledger}.rs`（11 处收口 + 6 处文档订正 +
R-13）、`src/integration_tests/{ddl_dialect_discipline.rs,live_db_smoke.rs,mod.rs,
flow_action_dict.rs,migration_registry.rs}`（两把新锁 + 活库 smoke + fmt）。

根仓：`.github/workflows/ci.yml`、`scripts/config_structure_audit.py`、
`scripts/tenant-audit.mjs`（R5 补 `stripTests` 口径 + 4 条双向自检）、
`TESTING.md`、`stepby-vue/tests/e2e/RUN-RECIPE.md`、本台账与 b76 台账的订正段；
`stepby-axum/docs/{deployment,checklist}.md` 里两处过期命令口径
（"`cd migration && cargo run` 已失效·migration crate 无 bin target"）已改为
`cargo run -p migration [-- --down]` 的四趟 CI 口径，并写明 SQLite 回滚不等价这条边界。

**已发布迁移的 `up()` 一律没动**（`grep` 确认 0 处）：存量库按其原样跑过，改动无法复验；
新执行器对 `IF NOT EXISTS` 形态兼容，留着无害——这条口径写进了新锁的文件头。

## 11. 遗留给下一轮（立案，不写成已完成）

| 编号 | 事项 | 现状与下一步 |
|---|---|---|
| R-14 | `index_exists` 的 MySQL 支把**表名**内联进 SQL | **本批收口**（选"绑定"而非"加锁"，理由见 §14）：MySQL 支改为 `table_name = ? AND index_name = ?` 双参数绑定，`migration/src/lib.rs` 的探测语句三库全为常量 SQL + 绑定值，源码里不再有 `format!` 拼 SQL 的形态。活库 smoke 在 MySQL 上真跑通过（121 迁移 up→down→up、19 索引四轮兜底后全在、83.81s） |
| R-15 | SQLite 的 `down()` 不是真逆操作 | **本批已写进文档**（`stepby-axum/docs/deployment.md` §3.4 警告 + `docs/checklist.md` §7.5 勾选项）：3 条迁移因 `DROP COLUMN` 不支持而 warn+skip，属方言事实；需真回滚预案的部署一律用 MySQL/PostgreSQL |
| R-16 | 回滚形态粗筛器未进门禁 | **本批定性收口**（见 §12.4）：`_probe/down_dialect_scan.py` 已加"作废"头注——它的 `ROOT` 还指向恢复树、假阳性 5/10（看不见方言分支，把 PG 支路里的合法写法报成违规）。同一判据现由两处**真跑**接管：CI `migration-matrix` 的三趟演练（up → `--down` → 重放 up，MySQL/PG 各一轮）与 `ddl_dialect_discipline` 四判据 + `live_db_smoke`。文件仅作 R-10 当时的取证记录留存，不再当"已知工具"引用 |
| R-17 | b76 遗留：字典 `sys_flow_action` 仍无前端消费方 | **本批收口**：定位明确为"运维/导出侧真值"，UI 时间线仍以 i18n 为单一事实源；关键是第 3 判据原先硬编码三个中文标签、只能自证"抄对了"，现改为读 `../stepby-vue/.../zh-CN/system.ts` 的 `flow.action` 块逐动作比对（种子有标签行 / 前端有键 / 两处标签相等），实测 9 个动作零漂移，两套真值不再有静默分叉的空间 |
| R-18 | 部署目录原地 release 构建 | **本批收口**（见 §13）：`scripts/build-all.ps1 -Release -Jobs 4` 在 `D:\Projects\stepby` 原地跑通，总用时 1875.9s（其中 `cargo build --release` 30m26s），产物 100 MB；启动 smoke 与四条业务链路全绿，判据见 §13 两张表 |
| R-19 | 浏览器级基线未在"新鲜服务"上复跑 | **主套件部分已收口**（§13.5：144 项六段全量 **1257 断言 / 0 失败 / 9 SKIP / 六段 EXIT=0**，服务与前端产物都是本轮在 D 盘重建的）。**仍欠 `deep-e2e.mjs` 86 模块与 `a11y-full.mjs` 全站**：两处的存量数（1053✅/48 SKIP、560 检查）分别来自 b72/b76 判据，下一轮第一件事就是把它们在新服务上复跑并与 `deep-e2e-skip-baseline.json` 对账 |

## 12. 恢复战役之后的环境体检（回答"项目文件夹正常了吗"）

恢复本身已完成（三仓干净、b77 提交在册），但"迁回 D 盘"这件事留下了**四类只影响可信度、
不影响代码正确性**的后遗症，全部在本轮定位并修掉。

### 12.1 :8080 被一棵过期树的 debug 进程占着（最要命的一条）

```
PID 30612  C:\stepby-restore\merged\stepby-axum\target\debug\stepby-axum.exe
CreationDate 2026-10-19 09:12:50   （恢复期验证环留下的我自己那个进程）
```

它从 09:12 起占着 8080，直到本轮 `Stop-Process` 才让位。**任何**打 `localhost:8080` 的浏览器级
验证在这段窗口内测的都是那棵树、那个时刻的代码，而 `start-backend.mjs` 的 `ALREADY_UP` 早退
分支连一声"这是别人"都不提示。时间线核对（避免把结论说过头）：

| 事实 | 依据 |
|---|---|
| 该进程属于恢复树 | `Get-CimInstance Win32_Process` 的 `ExecutablePath` = `C:\stepby-restore\merged\stepby-axum\target\debug\stepby-axum.exe`，CreationDate 09:12:50 |
| b76 的 a11y / deep-e2e 产物时间在窗口内 | `a11y-failures-*.json` 09:54 与 10:05、`deep-e2e-net-*.json` 10:24–11:10（epoch→本地） |
| **这些数字并没有测错** | merged → D 的部署在它们**之后**：`stepby-axum/data/stepby.db` 12:13、根仓首次提交 `d9b7fa1` 12:41、b77 侧部署日志 12:55/13:00；09:12–12:1x 期间 C 盘那棵树就是**当时唯一的工作树**，而它按 b76 §11.1 以 `robocopy /E`（219,814 文件、失败 0）原样成为今天的 D 盘 |
| b77 没有虚标 | §7 门禁表不含任何浏览器级数字；本批 Rust 改动（13:00 之后）只在 cargo/CI 层验证 |

⇒ 真正的缺陷不是"某批测错了"，而是**12:41 之后那个进程就变成了过期目标，却没有任何判据会告诉你**——
部署一旦发生，"8080 有人应答"就从"环境就绪"退化成"可能测的是上一棵树"，而两者在脚本输出里长得一模一样。
已把判据做进启动器（§13.4）。

### 12.2 判据工具的默认输入指向过期树（四把，全部改为本仓）

| 脚本 | 原默认 | 改后 | 从 D 盘重跑的结果 |
|---|---|---|---|
| `config_structure_audit.py` | `C:\stepby-restore\merged` | 脚本位置上溯仓库根 | 路径↔内容同源审计：无 FINDING |
| `helm_values_audit.py` | 同上（`--root`） | 同上 | 未消费 0 / 悬空引用 0 / 后端不认的 env 0，`HELM_VALUES_AUDIT OK` |
| `helm_render_matrix.py` | `CHART_HOST` 写死旧树 | 同上 | 10 条形态全符（含 3 条反例如期失败） |
| `helm_nginx_conf_render_check.py` | `CHART`/`NGINX_CONF` 写死旧树，产物写旧树目录 | 同上 + 产物落系统临时目录 | `nginx -t` 通过；与 `stepby-vue/nginx.conf` **71 条指令**逐条一致 |
| `recovery_gap.py` | `--merged/--axum-clone/--vue-clone` 全指旧树 | 默认对**当前工作树 + 两个子仓 HEAD** 对账（旧基线克隆仍可显式传入） | 基线缺失 0 / 代码级悬挂 0 / 文档级悬挂 32（未定性 0）|

`helm_nginx_conf_render_check.py` 的判据②是"两边逐行等价"，两处输入都取自旧树时**恒成立**——
这是本轮最典型的"虚锁"样本：锁没坏，喂给锁的数据是过期的。

### 12.3 `frontend-dist/` 落后一个前端构建（嵌入档真值）

`frontend-dist/`（12:10 那版）与刚重建的 `stepby-vue/dist/`（15:34）差 11 项，含入口 chunk 改名
（`index-Pk3JL6bv.js` vs `index-DrifpurU.js`）与 `sw.js`。因为 16:07 那次 release 是**单独**跑的
`cargo build --release`，rust-embed 扫到的是 12:10 的目录 ⇒ 产出"新后端 + 旧界面"，且全程零提示。
根因是绕开了仓内唯一编排脚本 `scripts/build-all.ps1`（它的顺序与镜像语义就是为这件事写的），
CI 两个 workflow 里 `rm -rf frontend-dist && mkdir && cp -r "$GITHUB_WORKSPACE/stepby-vue/dist/."`
本来就做对了——**本地文档没把这条前提写出来**，于是补进三处：

| 文档 | 补了什么 |
|---|---|
| `stepby-axum/docs/deployment.md` §3.3 | release 构建先决条件 + 实测踩坑记录 + 指定走 `build-all.ps1 -Release`；只有确认 `frontend-dist` 最新才允许单独 `cargo build --release` |
| `stepby-axum/Dockerfile` | 在 `cargo build --release` 前注明"本镜像没有 node 阶段，`frontend-dist` 全靠 `COPY . .`；缺失会 panic，过期则**静默**打进镜像" |
| `stepby-axum/README.md` 编译段 | 顺序纠正（原来先列后端、后列前端），并把 `npm` 换成本仓实际使用的 `pnpm` |

### 12.4 其它同批修掉的仓库卫生/文档失真

| 项 | 实测 | 处置 |
|---|---|---|
| `scripts/__pycache__/dialect_audit.cpython-314.pyc` **被 git 跟踪** | `git ls-files \| grep .pyc` 命中 1 条，`.gitignore` 无相关规则 | 取消跟踪（文件留在盘上）+ `.gitignore` 补 `__pycache__/`、`*.py[cod]` |
| `main.mjs` 横幅写死"142 个功能" | 注册表自检实打实输出 `144 项，编号 1..144`；同一文件注释里就写着"总数不在本行手写" | 横幅去掉手写数字，改为指向"注册表自检"一行 |
| RUN-RECIPE §3 称"不带 `--feature` = 跑全部 75 个功能"、把 `1-20/21-40/41-75` 三段与 775 写成**最新权威基线** | 注册数 144，三段区间根本不覆盖 76..144 | 改为"总数以自检行为准、按当前总数均分三段"，775 明确降级为"历史口径" |
| RUN-RECIPE §3.1 让带 `PLAYWRIGHT_BROWSERS_PATH=D:/Projects/.pw-browsers` | 该目录只有 `chromium*-1234`，而 `tests/e2e` 解析到的 playwright 要 `chromium_headless_shell-1228` ⇒ 起手 `Executable doesn't exist`，整套 e2e 直接跑不起来 | 补"构建号必须与解析到的版本核对，先读报错里的 `<N>` 再看两处目录"，并记录本轮实测（去掉该变量走默认缓存即通） |
| `topic-multitenant-sso-audit-2026-09-23.md` 称 `_start_server.py` 做了 `dist→frontend-dist` 的 robocopy /MIR | 回仓读全文：该脚本只固化 `EMBEDDED_FRONTEND=true`，**没有任何镜像同步** | 原文保留 + 加"2026-10-19 订正"括注，并说明照字面把 prod 档镜像进 `frontend-dist` 正是 build-all.ps1 禁止的顺序倒置 |
| `start-backend.mjs` 写死 `D:/Projects/stepby/...` 两处绝对路径 | recovery_gap 的"写死外部绝对路径"桶里就在 | 改 `import.meta.dirname` 推导（仓库搬家即失效这条面彻底去掉） |
| `_start_server.py` 的环境变量前缀还是旧项目名 `YEBOT_BACKEND_CWD` | 全仓 `grep YEBOT` 只有它自己两处，无任何调用方/文档设置它 | 改名 `STEPBY_BACKEND_CWD`（不留兼容分支：没人用过旧名） |
| R-16 粗筛器 | 见 §11 R-16 | 加"作废"头注，指明两处真跑判据接管 |

## 13. 原地 release 全链与"新鲜服务"补测（R-18 收口）

### 13.1 构建（`scripts/build-all.ps1 -Release -Jobs 4`，退出码 0）

| 阶段 | 实测 |
|---|---|
| `pnpm run build:embedded` | 3556 modules，`index-Hte4lhK_.js` 5,797.20 kB，15.45s |
| 镜像复制 `dist → frontend-dist` | 两侧 **23 个文件**一致（先清空，旧 hash 不残留） |
| `pnpm run build:prod` | 3556 modules，`index-CuDtd5tZ.js`，16.55s（反代档覆盖 `dist`，与嵌入档互不影响） |
| `cargo build --release` | `Finished release profile in 30m 26s` |
| 总计 / 产物 | 1875.9s；`target/release/stepby-axum.exe` **100 MB**（含嵌入前端） |

### 13.2 release 档启动 smoke（`_start_server.py` + `STEPBY_BACKEND_EXE` 指向 release 产物，存量 SQLite 库）

| 判据 | 实测 |
|---|---|
| 构建身份 | `main.rs:81 … (build_ts=1792398523, git=4cffaaeclean)` —— 即 axum HEAD `4cffaae` 且构建时工作树干净 |
| 存量库口径 | `检测到存量库（seaql_migrations 存在），启动不跑迁移`，随后走 `ensure_*` 兜底段 |
| 就绪耗时 | `captchaImage` 3s 内 200 |
| 启动窗口日志 | **ERROR 0 / WARN 3**：redis 配置被 `cache.mode=local` 忽略、`data/GeoLite2-City.mmdb` 缺失（IP 归属地返回空）、权限 fail-closed 提示——三条均为既定姿态，非缺陷 |
| 内嵌前端 | `GET /` 200 `text/html` 7299 B，入口引用 `static/js/index-Hte4lhK_.js`（**嵌入档**，非 prod 的 `CuDtd5tZ`）；该文件直取 200 / `text/javascript` / 5,797,204 B，与 `frontend-dist` 同字节 |
| SPA 深链回落 | `GET /system/user` 200 `text/html` 7299 B |
| 指标 | `/metrics` 有 `stepby_uptime_seconds 195`（release 档仍非 0，b72 的起算修复未回退）、`stepby_http_requests_total{path="/"} 1` |

### 13.3 鉴权业务链（同一个 release 进程）

`/login`（admin/admin123，`captchaEnabled=false`）→ 293 字符 JWT；带 token 依次
`/getInfo`（user 完整）、`/getRouters`（200，顶层路由 7）、`/system/user/list`（total=2）、
`/system/dict/data/type/sys_flow_action` ⇒ `submit / approve / reject / withdraw / transfer /
timeout_remind / delegate / countersign_add / countersign_del` **9 个值全在**（§1 的 R-1 落库真值）。

### 13.4 服务身份判据（新写的，含变异证伪）

`start-backend.mjs` 现在在 `ALREADY_UP` 分支比对"监听 8080 的进程镜像路径"与自己的
`target/debug/stepby-axum.exe`。三支真跑：

| 场景 | 结果 |
|---|---|
| release 进程占 8080（异产物） | `[FATAL] 8080 被另一个二进制占用…实际运行 …release… 本仓期望 …debug…`，**EXIT=1** |
| debug 进程占 8080（同产物） | `ALREADY_UP（…\target\debug\stepby-axum.exe，与本启动器同产物）`，EXIT=0 |
| 无服务 | spawn 后 2s `BACKEND_UP pid=29648`，EXIT=0 |

非 Windows / 取不到路径时只提示"跳过身份核对"，不误杀容器/远端场景（可 `--allow-remote` 显式接受）。
`/health` 里**没有**加构建身份信息：该端点未鉴权，暴露构建元数据属 C.9 的反面，且 off 档响应体
有逐字段契约锁——判据只能落在本地启动器一侧。

### 13.5 D 盘新鲜服务上的全量主套件复跑（R-19 主套件部分收口）

服务 = `start-backend.mjs` 起的 `target/debug/stepby-axum.exe`（pid 18508，本仓产物），
前端 = 本轮 16:28 重建的 `frontend-dist`。按 24 项一段、六段前台直跑直等：

| 段 | 断言 | 失败 | SKIP | EXIT |
|---|---|---|---|---|
| `--feature=1-24` | 186 | 0 | 1 | 0 |
| `25-48` | 222 | 0 | 0 | 0 |
| `49-72` | 337 | 0 | 0 | 0 |
| `73-96` | 223 | 0 | 1 | 0 |
| `97-120` | 139 | 0 | 4 | 0 |
| `121-144` | 150 | 0 | 2 | 0 |
| **合计** | **1257** | **0** | **9** | 六段全 0 |

注册表自检每段都打 `144 项，编号 1..144`；`capture-hub` 未分类 console error 0（40 条全为已知扩展噪声）；
后端窗口内 **ERROR 0**，WARN 逐条定性为设计内负路径：权限拒绝（`/system/ipLocation/{config,reload,reloadXdb}`、
`/monitor/...`、PAT 不得管理令牌）、危险扩展名拒收 `ext=exe`、JSON 体反序列化失败。
9 条 SKIP 全部是"能力位关 / 无凭据 / 库里没这种数据行"三类（passkeys 关、`SCIM_BEARER_TOKEN` 未注入、
无 SCIM 组行、原头像为空、掩码无可比对样本），无一条是工具自曝——按 b74 的 `TOOL_BROKEN_RE` 口径必须为 0，实测 0。

日志原件：`C:\stepby-restore\_b77_e2e_{1-24,25-48,49-72,73-96,97-120,121-144}.log`。

**仍未做**：`deep-e2e.mjs` 86 模块（约 40 分钟）与 `a11y-full.mjs` 全站——它们仍是 b72/b76 判据下的存量数，
留在 R-19。**今天日志里那两条 `SQLITE_FULL` ERROR 与本轮无关**：属 b76 §10.4 已定性的 C 盘写满环境事故
（当时 476G/476G、可用 0；腾空间后同段重跑 291✅/0❌，库 `PRAGMA integrity_check` ok），本轮 C 盘可用 54.6G。

## 14. R-14 收口：MySQL 探测语句的表名改为绑定参数

§11 给的是二选一（改成 `table_name = ?` 双参数绑定 / 给静态锁加"表名实参必须是字符串字面量"）。
**选了绑定**，理由是判据的维持成本不同：

- 加锁只是把"表名恒为常量"这个前提**再钉一遍**，前提本身仍然没有类型约束——下一个调用点只要
  传一个来自配置或入参的字符串，锁会红，但代码已经写出了一处 SQL 拼接；
- 改成绑定参数之后，**这个前提直接消失**：三条语句都是编译期常量 SQL，可变部分全在值里。
  少一个 `format!` 也就少一片 `dialect_audit` 需要认得的方言形态。

改后的三库形态（`migration/src/lib.rs::index_exists`）：

| 方言 | 谓词 | 绑定值 |
|---|---|---|
| SQLite | `sqlite_master WHERE type='index' AND name = $1` | 索引名 |
| PostgreSQL | `pg_indexes WHERE schemaname = current_schema() AND indexname = $1` | 索引名（模式内唯一，无需表名） |
| MySQL | `information_schema.statistics WHERE table_schema = DATABASE() AND table_name = ? AND index_name = ?` | 表名 + 索引名（该视图按 schema 聚合，两个都必须给） |

实测（本机）：

| 判据 | 结果 |
|---|---|
| `cargo fmt --check -p migration` | 干净 |
| `cargo clippy -j 4 -p migration --all-targets -- -D warnings` | 0 警告（54.94s） |
| `cargo test -j 4 -p migration` | 12 passed / 0 failed |
| **活库 smoke（MySQL）** | `STEPBY_SMOKE_DATABASE_URL=mysql://…@127.0.0.1:3306/stepby_smoke cargo test -j 4 --lib live_db_smoke -- --ignored` ⇒ **1 passed / 83.81s**：121 条迁移 up→down→up 收敛、11 个兜底段函数 4 轮全 Ok、**19 个索引回查数据字典全部存在**、`flow_definition` 种子恰 1 行 |
| 全量后端单测（改动后复跑） | `cargo test -j 4 --lib` ⇒ **1544 passed / 0 failed / 1 ignored**（142.14s）——与 §7 的 b77 基线同数，R-14 未改变任何行为，只是把拼接形态换成绑定 |

**如实标注的边界**：PG 支未在本机跑——`stepby-postgres-prod` 容器没有发布 5432 端口，
要跑得另起 throwaway 容器；该支由 CI `migration-matrix` 的同一 smoke 覆盖，
所以这里说的是"MySQL 本机已验证 + PG 有 CI 载体"，**不是**"三库本机均已验证"。
scratch 库 `stepby_smoke` 为本次判据所建，测试自身只在库内建表/删表，跑完已把库 DROP 复原环境。
