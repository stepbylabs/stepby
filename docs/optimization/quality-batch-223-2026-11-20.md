# 质量批次 b223 台账（2026-11-20）— 报表数据集租户行级作用域落地（解 b217/b219/b220 挂账 P1）+ 报表 SQL 三道口径缺陷

> **起点**：b222 收口态（根仓 `34d343f` / axum `866fe8d` / vue `354a1a9`），三仓 tracked 干净、
> 悬挂 17 枚全在基线、gitlink 一致、无 stash。
>
> **未完成任务**：工作区里有 `_b223_cargo_baseline.stdout` / `_b223_init_test.stdout` /
> `_b223_vitest_baseline.stdout` 三份**基线读数**，但 `docs/optimization` 没有 b223 台账、
> tracked 面无任何改动 ⇒ 上一会话只跑到基线就中断了。本轮先复核"要不要按 b220 定稿的路径 C 做"，
> 再决定落地形态（§1），然后一次做完（P1 + 三道同类缺陷 + 前端提示）。
>
> **方案分析纪律**：每项先回码 + 可运行反例坐实根因，候选方案对拍后取最小侵入且结构根治的一条；
> 每项落地即触发四维度同类横向检索（全局铁律 3）。

## 0 裁决总览

| 来源 | 项 | 裁决 |
|---|---|---|
| 后端 P1（b217 立案 / b220 定稿挂账） | 报表数据集 SQL 跨租读：租户归属的数据集模板可 `SELECT … FROM sys_user` 读全平台行 | **真缺陷，本轮落地**；但**改方案**：豁免源从 `TENANT_FILTER_MATRIX` 换成数据库元数据（§1） |
| 能力面（用户要求"质量/UX 提升"） | 校验器**一律拒绝括号** ⇒ `COUNT(*)`/`SUM(x)` 全被拒 ⇒ "报表"不能做聚合 | **真缺陷（能力缺失）**，改为"只拒子查询/分组括号"，函数调用放行 |
| 可靠性（与 b75-B4 同类） | 模板自带 `LIMIT`/`OFFSET` ⇒ 试跑追加硬顶后拼成 `LIMIT 5 LIMIT 100` ⇒ 保存通过、试跑永久 500 | **真缺陷**，保存侧 400 |
| 用户体验 | 参数化模板的列名探针必然失败 ⇒ 带参数 + `SELECT *` 的数据集列名退化成 `col1` | **真缺陷**（同一模板"去掉参数就正常"，用户无从理解） |
| 正确性（同类横向检索命中） | 三处占位符/视图扫描器 `bytes[i] as char` ⇒ 多字节 UTF-8 被逐字节扩成 2 字节；`strip_string_literals` 对 `''` 转义还少 push 2 字节 | **真缺陷**（中文字面量被静默改写、偏移量漂移会让下游切片错位），三处一并修 |

## 1 方案分析与裁决：为什么不再用 `TENANT_FILTER_MATRIX` 当豁免源

b220 §3.2 定的"路径 C"用 `common/tenant.rs:361` 的 `TENANT_FILTER_MATRIX` 判断"哪些表是全局表"。
本轮复核后**不采用**，理由三条（可证伪）：

1. **它不是表结构事实**。该常量是按 **perms 前缀**登记的"某个业务域的服务层接没接 `tenant_id` 过滤"，
   列的是 `("system:dict:", "sys_dict_type/sys_dict_data", Covered)` 这种**斜杠复合值**——要拿它当
   表名录，得先按 `/` 拆一遍再反查 perms 前缀，等于给"表有没有 tenant_id"另建一份**会漂移的**副本。
2. **漂移方向是最坏的那种**。开源用户自己建表（本项目定位"大而全，用户自行扩展"）时，新表**不在**
   矩阵里 ⇒ 被当成"全局表"⇒ 免过滤 ⇒ 恰好把新表变成跨租读入口。
3. **反方向也不成立**：矩阵里未登记的既有表（`sys_logininfor`、`sys_oper_log` 等审计表）同样不在其中，
   但它们**带** `tenant_id`。

改用**数据库元数据**当事实源：`sqlite_master`（SQLite）/ `information_schema`（MySQL/PG）回答两件事——
"这张关系存不存在、是表还是视图"、"有没有 `tenant_id` 列"。分类三条腿：

- 基表 + 有 `tenant_id` ⇒ 必须被 `tenant_id = :__scope_tid` 过滤；
- 基表 + 无 `tenant_id` ⇒ 全局表（`sys_menu` / `sys_dict_data` 这类），免过滤；
- 视图 + 有 `tenant_id` ⇒ 同基表要求过滤；视图 + 无 `tenant_id` ⇒ **fail-closed 拒绝**
  （行级无法收窄的视图，租户数据集不得直接引用——DDL 属部署侧可信输入，但"看不见归属列"的视图
  无法证明可收窄）。

读不到元数据（驱动报错 / 未知方言）一律 fail-closed，**不得**读成"无需过滤"（全局铁律「多租户」：
范围读失败不得回退成"不限制"）。

另两条被否掉的方案：

- **服务端自动注入谓词**（改写成 `WHERE (原条件) AND t.tenant_id = ?`）：`LEFT JOIN` 下把谓词放进
  `WHERE` 会把左表行也筛掉（语义从"左连接"变成"内连接"），要正确处理就得做布尔树 + 连接类型分析；
  让作者显式写、服务端只判"有没有 + 落点对不对"，语义由作者掌握，判据可证伪。
- **只许平台建数据集（租户只读）**：直接砍掉租户设计器能力，违反项目定位第 1 条。

## 2 P1 落地：`common/dataset_scope.rs`（新模块，判据唯一事实源）

### 2.1 判据（三条同时成立）

1. 租户归属（`report_dataset.tenant_id != 0`）的数据集，引用的**每个带 `tenant_id` 列的关系**
   都必须被 `tenant_id = :__scope_tid` 过滤；
2. 落点必须对该行集生效：`FROM` 里的首个关系只能靠 `WHERE`，`JOIN` 进来的关系可靠 `WHERE`
   或**它自己那条 `ON`**（`LEFT JOIN` 把谓词放 `ON` 才不改变语义）；多关系时未限定前缀的
   `tenant_id` 不算覆盖（有歧义）；有别名时必须用别名限定；
3. 模板**不允许 `OR`**：校验器禁分组括号 ⇒ `(a OR b) AND t` 无法表达，而 `a OR b AND t`
   的优先级是 `a OR (b AND t)` ⇒ 谓词只覆盖一个分支。

`:__scope_tid` 是**服务端保留参数**：执行期按数据集归属租户注入，客户端同名传值**一律覆盖**。

### 2.2 实现要点（都是可判红的坑）

- 词法只取**深度 0 的 token**：`COUNT(a, b)` 里的逗号/关键字不参与关系解析与谓词判定
  （函数括号内不可能出现"对该行集生效"的租户谓词）。
- `::`（PG 类型转换）不是参数起点：`a::int` 不得被改写成 `a:NULL`（三处扫描器同步修，§3.4）。
- 谓词形态只认 `tenant_id = :__scope_tid` 等值：`!=` / `<>` / `>=`（前导字符不是 `=`）与
  `NOT tenant_id = …` 都不算覆盖；`NOT` 单独报错（取反即放行他租行）。
- 保留参数**出现次数必须等于命中数**：`WHERE status = :__scope_tid` 这种"错位使用"直接点名拒绝，
  不给"参数被绑上但没起过滤作用"的假象。
- 表名只允许 ASCII 标识符（`PRAGMA` 无法参数化），并支持 `schema.table` 一层前缀（元数据查最后一段）。

### 2.3 接入面（三处，缺一即"保存通过、执行放行"）

| 入口 | 判据用的租户 | 作用 |
|---|---|---|
| `add_dataset` | 操作者租户（= 新行归属） | 作者当场被拒，错误信息告诉他补什么 |
| `edit_dataset` | **行归属租户**（不是操作者） | 平台代管编辑也不能把租户数据集改成跨租读入口 |
| `preview_dataset` | **行归属租户** | 执行侧兜底：存量模板、以及绕过保存侧直接改库的行照样拦住 |

平台数据集（`tenant_id = 0`）不判定：b183/b186/b206 裁决的跨平台统计能力原样保留
（租户操作者本来也访问不到平台行——`tenant_allowed` 是单向的）。

## 3 三项同类缺陷（同一片代码面，一并收口）

### 3.1 函数调用括号（聚合能力）

`validate_select_template` 原为 `stripped.contains('(') ⇒ 拒绝`，于是 `COUNT(*)`/`SUM(amount)`/
`COALESCE(a,b)` 全被拒——"报表数据集"只能吐原始明细行。改为**括号策略** `validate_parens`：
`(` 紧邻的前导词若是保留字（`IN`/`FROM`/`AND`/`OR`/`NOT`/`EXISTS`/`SELECT`… 共 31 条）⇒ 拒绝
（子查询/分组），否则视为函数调用放行。黑名单自带自检
（`paren_policy_covers_keyword_introducers` 逐条断言"`<kw> (` 必须被判红"，防名单里写错一个字
就悄悄放行）；`infer_columns` 的投影列切分改为 `split_top_level_commas`（函数内逗号不切）。

### 3.2 模板自带 `LIMIT`/`OFFSET`

与 b75-B4（末尾分号）**同一类**："校验器放行的形态，执行侧无法安全追加子句"。保存侧直接 400，
文案点明"试跑会统一追加 LIMIT 硬顶"。字面量里的 `'LIMIT 10'` 不误伤（走 `has_word`）。

### 3.3 参数化模板的列名退化

`probe_columns_via_temp_view` 用未绑定参数的模板建临时视图，`CREATE VIEW … WHERE x = :p` 一律失败
⇒ 回退词法推断 ⇒ `SELECT *` + 任一带参数的数据集列名恒为 `col1`。新增
`dataset_sql::mask_params_as_null`：探针期把 `:name` 抹成 `NULL`（视图定义合法，且不执行任何行），
`SELECT *` 也能拿到引擎给的真实列名。

### 3.4 UTF-8 逐字节缺陷（三处，同类）

`strip_string_literals` / `bind_named_params` / 新增的 `mask_params_as_null` 原先都按
`bytes[i] as char` 逐字节"复制"：多字节 UTF-8 的每个字节被扩成 2 字节 ⇒
① 模板里的中文字面量被静默改写（`WHERE remark = '中文'` 查的就不是那个值）；
② `strip_string_literals` 的"等长"契约被打破 ⇒ `dataset_scope` 按字节偏移切片会错位（甚至 panic）。
`strip_string_literals` 另有一处独立缺陷：字面量内的 `''` 转义只 `i += 2` 不 push ⇒ 长度短 2。
三处统一改为 `Vec<u8>` 逐字节搬运 + 只在替换处写 ASCII，并补等长单测（含中文与 emoji）。

## 4 同类横向检索（全局铁律强制四维度）

| 维度 | 检索键 | 命中点与逐点判定 |
|---|---|---|
| ① 同一判据 | `tenant_id` 过滤判定 | 全仓唯一实现 `dataset_scope::violations`（新增）；`ai/sql_guard.rs` 的 `tenant_filter_matches` 是 **NL2SQL** 面，判据对象是"生成的 SQL 有没有 `tenant_id = <字面量>`"且执行前由同一函数 fail-closed，与数据集模板（保留参数形态）语义不同 ⇒ 不改；`TENANT_FILTER_MATRIX` 是 perms→表名映射，不是 SQL 判定 ⇒ 不承担本判据（§1） |
| ① 同一判据 | 占位符扫描（`:name`） | 三处：`validate_select_template` 参数收集、`bind_named_params`、`mask_params_as_null`。前者本来就按 `bytes[i] as char` 但只用于"取名字"（ASCII 边界安全）；后两处已统一为逐字节 + `::` 跳过；`validate` 也补了 `::` 跳过（否则 PG cast 会被当成缺失参数） |
| ② 同一入口 | `report_dataset.sql_template` 的执行点 | 全仓唯一"模板→行数据"执行点仍是 `preview_dataset`（b220 已确认）；另一条 `probe_columns_via_temp_view` 只建视图取列名（不返回行），且**同样**喂的是已过校验 + 已抹参数的模板 |
| ② 同一入口 | `add_dataset` / `edit_dataset` / `preview_dataset` | 三处都已接 `enforce`；`edit_dataset` 用**行归属租户**（平台代管是真实路径，b223 集成用例专门覆盖） |
| ③ 同一渲染分支 | 数据集设计器"查询参数"输入行 | `previewParams` 现在过滤掉 `SCOPE_PARAM`——否则作者若在 `paramsSchema` 里声明它，界面会给他一个"填了也不生效"的输入框（服务端覆盖）；`sqlRuleHint` 同步补规则文案（zh/en 两侧） |
| ④ 共享工具调用方 | `strip_string_literals` | 调用方两个：`validate_select_template`（关键字/分号位置）与 `dataset_scope::analyze`（字节切片）。改等长后两者同时受益；`strip_string_literals_keeps_byte_length` 三形态锁 + 既有 25 条校验器单测全绿 |
| ④ 共享工具调用方 | `split_top_level_commas` | 新公共函数，唯一调用方 `infer_columns`；`infer_columns` 的两个调用点（探针失败回退）未变 |

## 5 验证

### 5.1 单测（`cargo test --lib common::dataset_scope` / `common::dataset_sql`）

- `dataset_scope`：14 条（单表合规/缺谓词/全局表/别名与歧义/`JOIN ON` 覆盖/`ON` 不覆盖驱动表/
  `OR` 拒绝/`NOT` 与错位参数/视图无列/缺表/无 FROM/schema 前缀+逗号连接/聚合括号不干扰/读不出事实）。
- `dataset_sql`：25 条（含新增 9 条：函数括号放行、子查询括号 5 形态拒绝、分组括号 3 形态拒绝、
  括号不配对、黑名单自检、LIMIT/OFFSET、等长、抹 NULL、顶层逗号切分）。

### 5.2 集成（`integration_tests::report_dataset_scope`，真库 + 真服务）

11 段判据：平台数据集跨租可见 3 行 / 租户归属行无谓词保存侧 400 / 执行侧 400 / 带 scope 只回本租 /
客户端传 `__scope_tid=9054` 被覆盖 / 字面量伪作用域 400 / 两表 JOIN 各自带谓词 200 /
`COUNT(*)` 200 且列名 `cnt` / 自带 LIMIT 400 / 参数化 `SELECT *` 取到真实列名 /
视图两态（带 `tenant_id` 可跑、不带 fail-closed）/ 表名写错 400 而非 500。

> 说明：`report_dataset` 表本身带 `tenant_id`，被用作探针表（三租户同 code 各一行），
> 于是"只回本租"与"看得见全部"能用同一个 code 直接对照。

### 5.3 变异实证（判据活性，三次）

| 变异 | 期望 | 实测 |
|---|---|---|
| `enforce` 在 `B223_MUT` 下直接返回 Ok | 集成用例红 | 红在"租户归属行缺 tenant_id 过滤，保存侧必须拒"（`DatasetVo` 被返回） |
| `mask_params_as_null` 退化为恒等 | 列名段红 | 红在"参数化模板也必须取到真实列名"，实际 `["col1"]` |
| `validate_parens` 的关键字黑名单 + LIMIT 检查同时置 false | 5 条单测红 | `paren_policy_covers_keyword_introducers` / `limit_and_offset_in_template_rejected` / `grouping_parens_rejected` / `subquery_parens_still_rejected` / `test_subquery_paren_rejected` 全红 |

还原后同命令全绿（`report_dataset_scope` 1 passed；`dataset_sql` 25 passed）。

### 5.4 前端（改动面）

- `vitest run src/views/report/dataset/sqlBackfill.test.ts`：**6 passed**（原 4 条 + b223 新增 2 条：
  保留参数不得出现在查询参数输入行、SQL 规则提示双语写明租户过滤与聚合能力）；
- `eslint` 三个改动文件：**EXIT=0**；
- `vue-tsc`（门禁 `vuetsc`，活性 + 棘轮包装器）：**PASS**。

### 5.5 回归面

`integration_tests::report_dataset` 6 条（CRUD 全链 / 分号硬顶 / 空结果列采样 / 大屏写权限拆分 /
同码重建 / b223 作用域）全绿——平台数据集路径未被误伤。

## 6 兼容性与存量影响（必须说清）

- **平台数据集（`tenant_id = 0`）零变化**：不判定、不注入、跨租统计照旧。
- **租户归属数据集**：模板缺 `tenant_id = :__scope_tid` 的存量行，**试跑会 400**（保存侧也会拒），
  错误文案点名"哪张表缺过滤、谓词该写在哪（WHERE 或该表 JOIN ON）、有别名要用别名限定"。
  这是**预期的安全化**：这些模板在修复前是跨租读窗口。升级说明写在此处与
  `deploy/README.md`（§3.5 之后新增"升级到 b223+"小节），不另做自动迁移
  （自动改写会改变 `LEFT JOIN` 语义，§1 已否）。
- **模板自带 `LIMIT`/`OFFSET`** 的存量行同样会在试跑 400：它们此前是"保存成功、试跑 500"，
  现在错误提前到试跑且文案可行动。

## 7 门禁与终态

### 7.1 全量门禁（共享 SQL 守卫改动，按铁律跑全量；最终字节上复跑一次）

首轮（改动后首跑）**PASS 95 / FAIL 7 / UNRUN 9**，7 条 FAIL 全部是**本批自己引入**的，逐条按根修：

| FAIL | 根因 | 修法 |
|---|---|---|
| `fmt` | 新模块有两处 rustfmt 会重排的折行 | `cargo fmt --all`（0 差异） |
| `clippy` | `collapsible_if`（`if … { if let … }` 可折叠） | 改 `&& let Some(..)` 链式（项目既有写法） |
| `docgate` | 模块级文档链接指向**私有**项 `validate_parens`（`private_intra_doc_links`） | 改成行内代码而非链接 |
| `prettiersynth` | 新增前端用例文件未过 prettier | `prettier --write` |
| `placeholderbg` | 结构体字段 `has_tenant_id: false` 命中 `has_` 前缀能力名判据（**误报**） | 字段改名 `tenant_column`（它是"表有没有这一列"的事实，不是能力位；改名优于申请豁免——豁免表是"本轮对账"，会把永久白名单留下去） |
| `eolsynth` / `eolcheck` | 7 个文件被 Python 脚本写回 CRLF（`io.open(...,'w')` 的 Windows 默认换行翻译；blob 仍 LF ⇒ `git status` 看不见） | 逐字节归一为 LF |

复跑：**PASS 103 / FAIL 0 / UNRUN 8（111 把，699s）**。8 条 UNRUN 全为环境缺位
（docker 2 把：helmmatrix / nginx；需 :8080 在线服务与浏览器的 6 把：actgate / perfthrottle /
backendlog / operlog / endpcov / clickfail），不是"跑干净了"也不是回归。
`libtest` 全量：**2414 passed / 0 failed / 1 ignored**（`cargo test -j 4 --workspace --lib`，227.32s；
governance 24 / migration 15 独立二进制另计）；`vitest` 全量：**299 文件 / 2875 例**；
`vuetsc` / `eslint` / `migtest` / `tenant` / `dbstate` / `tzaudit` / `docnum` 全 PASS。

### 7.2 基线文档刷新（同一事实两处，必须同源）

`libtest` 实测比文档现行值（b180 的 2352）多 62 条、`vitest` 多 20 文件 / 123 例——这是
b204–b222 二十个增量轮累积的漂移（`docs/optimization/current-baselines.json` 的注释里
"每批收口时写入实测值"这条承诺此前二十批没被执行）。本批按工具读数刷新：
`AGENTS.md` 两行 + `TESTING.md` 两行 + JSON 三项，并跑 `doc_baseline_check.py` 对账 **PASS**
（JSON 22 项 + 派生 1 组）。历史数字保留在正文里（它们带批次号，是事实）。

### 7.3 文档门禁子集

`--only doc/heading/mdtable/nclaim/ncite/linkaudit/eol/prettier` 共 21 把：**PASS 21 / FAIL 0**。

### 7.4 悬挂提交与行尾

- `dangling_audit.py` 首跑**判红 1 枚**：`stepby-vue a6a4a07`——它是本批前端提交时
  husky/lint-staged 用 `git stash create` 生成的备份（subject `WIP on main: 354a1a9`）。
  **内容回查（树哈希尺）**：`git diff --stat a6a4a07 HEAD` **空输出** ⇒ 该备份整树 =
  已提交的 `9d3486e` 整树，lint-staged 的 `prettier --write` / `eslint --fix` 一个字节都没改。
  处置按 b86 §12 / b91 的既有通道：`commit-tree`（parent = 上一归档 tip + 该备份）生成
  `d310f91 archive(b223): …` 并 `update-ref refs/archive/lint-staged-backups`；再把逐枚证据写进
  baseline 的 `dispositions`（`--update-baseline` 会**拒绝**没有证据的登记，这正是 b107 立的口径）。
  复跑：**无新增不可达提交**（合计 17 枚全在基线、归档引用覆盖 147 枚逐枚 `rev-list` 核对）。
- `eol_discipline.py`：三仓工作树/索引行尾**全部等于 `.gitattributes` 声明**。
- `tenant-audit` 门禁**自动重生成**了 `docs/optimization/tenant-audit.{json,md}`：`scannedFiles`
  567→568（新模块进采集面），R8.7 的 evidence 列表自动带上 `common/dataset_scope.rs`，
  总数（R6=1 / R8=7）不变 ⇒ 属预期产物更新，随本批提交。

### 7.5 提交

- **stepby-axum** `4702249`：`common/dataset_scope.rs`（新）、`common/dataset_sql.rs`、`common/mod.rs`、
  `service/report_dataset_service.rs`、`integration_tests/{mod,report_dataset_scope}.rs`、
  `locales/{zh-CN,en-US}.yml`。
- **stepby-vue** `9d3486e`：`views/report/dataset/{index.vue,sqlBackfill.test.ts}`、
  `i18n/locales/{zh-CN,en-US}/system.ts`（husky 钩子跑过 eslint --fix + prettier --write，
  备份 `a6a4a07` 的树与提交树逐字节相同）。
- **根仓** `7491307`：本台账 + `CHANGELOG.md`（新增 `[Unreleased]` 段）+ `deploy/README.md`（升级小节）+
  `AGENTS.md` / `TESTING.md` / `current-baselines.json` 基线刷新 + 租户审计产物 + 两个 gitlink。
- 随后一枚 `fix(gates,b223)` `bc377e4`：`dangling-audit-baseline.json`（归档登记 + 逐枚证据）+ 本台账 §7.4/§7.5。
- 三仓 tracked 干净、gitlink 逐字符一致（`4702249` / `9d3486e`）、无 stash。
