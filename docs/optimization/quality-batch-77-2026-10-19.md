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

## 8. 顺手修掉的两个"门禁自己在骗人"问题

1. **`scripts/config_structure_audit.py` 的 `--root` 默认值硬编码
   `C:\stepby-restore\merged`**——工作树迁回 D 盘后，它会一直审一棵过期树并给出假绿。
   改为从脚本位置反推仓库根（`--root` 仍可覆盖），文档行同步更新。
2. **`migration/src/lib.rs` 里 `Migrator` 的 `#[async_trait::async_trait]` 写了两遍**
   （HEAD 已提交状态就有，非本批引入）。重复 proc-macro 属性今天能编译，但它是
   "没人读过这段"的证据；摘掉一条。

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
| R-14 | `index_exists` 的 MySQL 支把**表名**内联进 SQL | 索引名已走绑定参数，表名仍是 `table_name = '{table}'`。当前 11 个调用点传的全是源码内常量（判据 C/D 保证写法收敛），但"常量"是靠纪律而非类型保证的。下一步二选一：把 MySQL 支改成 `table_name = ?` 双参数绑定，或给静态锁加一条"表名实参必须是字符串字面量"的判据 |
| R-15 | SQLite 的 `down()` 不是真逆操作 | **本批已写进文档**（`stepby-axum/docs/deployment.md` §3.4 警告 + `docs/checklist.md` §7.5 勾选项）：3 条迁移因 `DROP COLUMN` 不支持而 warn+skip，属方言事实；需真回滚预案的部署一律用 MySQL/PostgreSQL |
| R-16 | 回滚形态粗筛器未进门禁 | `_probe/down_dialect_scan.py` 假阳性 5/10；要么把判据收敛成可门禁化的形状（同类 R-12 的静态判据），要么删除以免长期当"已知工具"挂着 |
| R-17 | b76 遗留：字典 `sys_flow_action` 仍无前端消费方 | **本批收口**：定位明确为"运维/导出侧真值"，UI 时间线仍以 i18n 为单一事实源；关键是第 3 判据原先硬编码三个中文标签、只能自证"抄对了"，现改为读 `../stepby-vue/.../zh-CN/system.ts` 的 `flow.action` 块逐动作比对（种子有标签行 / 前端有键 / 两处标签相等），实测 9 个动作零漂移，两套真值不再有静默分叉的空间 |
| R-18 | 部署目录原地 release 构建 | `D:\Projects\stepby` 内 `pnpm install` 已重建 node_modules，release 全链尚未在原地跑通（任务 #45） |
