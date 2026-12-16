# 质量批次 b534 — SQL 模板租户谓词边界与引号隔离、列回退推断、Cron 步长边界、预存门禁债清理

- 日期：2026-12-16
- 起点：根 `3a74d18d24547b19b30100f992a24f5985d56379` / 前端 `80ac7c2173019344f85618fde7bfb98147c5b94d` / 后端 `e6f7784ca1143cea7d1c593493a2d98da2249ccb`（三仓 clean）
- 性质：后端 SQL 模板校验/绑定/列推断的谓词边界与引号语义缺陷、前端 Cron 预览与后端 croner 步长口径不一致，以及验证时暴露的两处预存门禁债（前端类型检查、后端测试 clippy）；P1/P2 安全性与可靠性

## 1. 扫描取证

本轮覆盖后端 SQL 模板与数据集链路（`common/dataset_scope.rs`、`common/dataset_sql.rs`、`common/sql_funcs.rs`、`service/report_dataset_service.rs`、`ai/sql_guard.rs`、`common/cron_compat.rs`）与前端 Cron/工具链路（`utils/cronPreview.ts`、`utils/cronPreview.test.ts`、`utils/saveBlob.ts`、`useFaviconBadge.ts` 及 monitor/job 影响面）：

| 扫描面 | 结果 | 判定 |
| --- | --- | --- |
| 后端 `common/dataset_scope.rs::analyze` | 旧实现只识别 token 形状 `tenant_id = :__scope_tid`，不校验谓词前缀与后缀边界；`IS NOT TRUE`、`IS FALSE`、`IS NULL`、链式 `= 0`、算术 `+ 100`、`CASE WHEN` 等可被当作合法覆盖，与 `ai/sql_guard.rs::tenant_filter_matches` 既有严格边界口径不一致 | 确认真实缺陷（P1 安全）：保存/预览/执行共用该分析，可能把非合取或非布尔真值谓词误判为租户隔离已覆盖 |
| 后端 `common/dataset_sql.rs::validate_select_template` | 首词只用 `upper.starts_with("SELECT")`，`SELECTED`、`SELECT1`、`SELECT_x`、`SELECT$FROM` 均被保存校验放行，执行期才由数据库报 SQL 错 | 确认真实缺陷（P2）：模板保存契约与执行期不一致，错误延迟到查询运行期 |
| 后端 `common/dataset_sql.rs` 引号隔离与 `report_dataset_service.rs::infer_columns` / `bind_named_params` | 关键字、注释、分号扫描、占位符提取、`mask_params_as_null` 与 `bind_named_params` 只处理单引号或完全不跳过双引号/反引号；`split_top_level_commas` 不识别双引号/反引号标识符；探针失败回退用裸子串 `" FROM "`、`rfind(" AS ")`、`rfind('.')` | 确认真实缺陷（P1/P2）：合法标识符 `"delete"`、`"a;b"`、`"a--b"`、`"a:b"` 被误判关键字/多语句/参数，探针视图被掩码改坏，绑定器误认参数；跨行 FROM、`EXTRACT(YEAR FROM d)`、引号别名逗号、函数内点号会产出错误 `columns_meta` |
| 后端 `common/sql_funcs.rs::contains_func_call` | 漏检 `"pg_read_file"(...)` 与反引号 `` `load_file`( `` 这类引号包裹危险函数名；旧行为仅被括号校验偶然拒绝且错误归因错误 | 确认真实缺陷（P2 安全防线准确性）：危险函数拒绝理由与调用点不一致，且引号绕过依赖另一条校验偶然拦住 |
| 前端 `utils/cronPreview.ts::parseField` | slash 分支允许空起点 `/5` 当 `*/5`，步长不限 u16 上限；后端 croner `handle_stepping` 对空串 `parse::<u16>()` 失败、步长大于 65535 溢出，预览通过但保存失败 | 确认真实缺陷（P2 用户体验）：前后端口径分裂，用户看到可执行预览却无法保存任务 |
| 前端 `utils/saveBlob.ts` / 后端 `common/i18n.rs` 测试 | `npm run typecheck` 报 `saveBlob.ts(63,31)` TS2322（`Uint8Array<ArrayBufferLike>` 不能赋给 `BlobPart`）；`cargo clippy --lib --tests -- -D warnings` 报 b524 测试 `i18n.rs:846` 冗余闭包 | 确认真实预存门禁债（P2 工程质量）：全量 typecheck 与含测试 clippy 无法零告警通过，本轮一并清理 |
| 前端 `useFaviconBadge.ts` 及其测试 | 现有测试明确约定 favicon 加载超时/null 时保持原样并释放锁，`onerror` 同语义 | 未发现可无争议定案的新缺陷，本轮不改，保留既有行为边界 |
| 其余历史已扫模块 | 复核批量下载、CSV、缓存、存储、时区、校验、URL、限流等既有修复面 | 未发现新的确定缺陷，不改动 |

## 2. 缺陷取证

- 租户谓词边界：`dataset_scope::analyze` 按 token 识别 `tenant_id`、`=`、`:__scope_tid` 后直接收集覆盖项，没有验证该等值式是否处于 `WHERE`/`AND`/`ON` 合取位置，也没有验证右值在参数后是否立即到达子句边界。于是 `tenant_id = :__scope_tid IS NOT TRUE`、`tenant_id = :__scope_tid = 0`、`tenant_id = :__scope_tid + 100`、`CASE WHEN tenant_id = :__scope_tid THEN TRUE END` 等表达式在字符串层面都包含该 token 形状，被当作已完成租户覆盖；实际语义并不等价于“按当前租户取值过滤”，构成跨租读取绕过风险。`ai/sql_guard.rs::tenant_filter_matches` 已要求合取边界与右值边界，两处口径必须统一。
- SELECT 首词：`validate_select_template` 取 `upper.starts_with("SELECT")`，只要前缀匹配就进入后续校验；`SELECTED 1`、`SELECT1 FROM t`、`SELECT_x`、`SELECT$FROM` 都可能通过保存校验，真实执行时数据库返回语法错误，保存阶段没有履行模板合法性契约。
- 引号语义：旧 `validate_select_template` 的关键字/注释/分号扫描构造的 `upper` 未抹去双引号与反引号标识符，导致列别名 `"delete"` 被关键字禁令误杀、`"a;b"` 被当多语句、`"a--b"` 被当注释；占位符提取与 `mask_params_as_null` 也未跳过双引号/反引号，`"a:b"` 被当绑定参数、探针视图 SQL 被改写。`bind_named_params` 只复制单引号片段，双引号/反引号内的冒号仍会被重新编号，绑定位置与模板参数个数错位。`split_top_level_commas` 只数括号不识别引号，`"x,y" AS "quoted,alias"` 被拆成两列；`infer_columns` 探针失败回退的裸子串查找会把跨行 `FROM`、函数实参里的 `FROM`（如 `EXTRACT(YEAR FROM d)`）、函数调用里的点号（如 `t."user_id"` / `COUNT(t.id)`）误当投影边界或表限定符。
- 危险函数引号：`sql_funcs::contains_func_call` 在函数名后只跳过空白，未识别引号包裹的函数标识符；`"pg_read_file"('/etc/passwd')` 与 `` `load_file`('/etc/passwd') `` 不会被该函数禁令命中，只能依赖后续括号检查报“分组括号”之类的错误，安全拒绝理由与真实风险不一致，也留下后续放宽括号规则时误放行的隐患。
- Cron 步长：`cronPreview::parseField` 的 slash 分支旧实现把空起点 `body === ''` 当通配 `*`，把 `/5` 解析成 `*/5`；步长用 `Number.isInteger(step)` 且无上界。后端 croner `handle_stepping` 对空串 `parse::<u16>()` 失败，步长 65536 以上溢出，导致前端预览出时间而后端保存失败。`/5`、`*/99999`、`*/65536`、超长数字都应直接判非法。
- 预存门禁债：`saveBlob.ts` 的 `decodePercentEncodedData` 返回类型写成宽泛 `Uint8Array`，在 TypeScript 5.9 下推断为 `Uint8Array<ArrayBufferLike>`，`new Blob([bytes])` 报 TS2322；i18n b524 测试的 `|| current_locale()` 被 clippy 判为冗余闭包。二者与 b534 新逻辑无关，但阻塞“全部完成后修复错误和警告”的门禁目标，按最小改动清理。

## 3. 方案比较

| 方案 | 做法 | 结论 |
| --- | --- | --- |
| A. 仅禁用 `IS` 等少数后缀关键词 | 在旧 token 收集循环后补黑名单 | 不采用：链式比较、算术、`CASE`、括号包裹等组合仍可绕过，黑名单无法穷尽 |
| B. 要求合取前缀并校验后缀到达子句边界，允许可选 PG 类型转换（采用） | 新增 `is_scope_term_prefix`、`scope_term_suffix_ok`、`SCOPE_TERM_TAIL_STOP`；只接受 `WHERE`/`AND`/`ON` 引出的项，后缀只允许子句边界、末尾分号、`::type` 或 `::schema.type`，否则不收集该项 | **采用**：与 `ai/sql_guard.rs::tenant_filter_matches` 严格边界同口径，保留 `WHERE/AND/ON NOT` 的否定识别以维持既有 NOT 拒绝判据；合法 `AND`、`ORDER BY`、末尾分号、`::bigint` 均有正控 |
| C. 自研完整 SQL 表达式解析器 | 引入 AST 解析租户谓词 | 不采用：改动面大、依赖成本高，且现有模板语法受控；边界校验已足以消除 token 形状绕过 |
| D. SELECT 继续用前缀匹配，仅额外排除几个已知词 | 黑名单枚举 `SELECTED` 等 | 不采用：仍会漏掉新词；使用首词边界扫描更直接 |
| E. 首词严格等于 `SELECT`，扩充词法边界含 `$`（采用） | 扫描首词（字母/数字/下划线/`$`）后要求等于 `SELECT` | **采用**：拒绝 `SELECTED`/`SELECT1`/`SELECT_x`/`SELECT$FROM`，保留正常 `SELECT` 及大小写空白兼容 |
| F. 在各调用点逐个补引号判断 | 分散修改关键字扫描、占位符、掩码、绑定、列表切分 | 不采用：容易遗漏且口径漂移；集中到 `dataset_sql` 的 `skip_quoted`/`blank_quoted_segments` 与顶层定位 helper |
| G. `dataset_sql` 集中提供引号感知 helper，`report_dataset_service` 复用（采用） | `skip_quoted` 支持单/双/反引号双写转义；`blank_quoted_segments` 等长抹白；`find_top_level_word`/`rfind_top_level_word`/`rfind_top_level_dot`/`split_top_level_commas` 全部引号与括号感知；`infer_columns` 抽出纯函数 `infer_columns_from_sql` | **采用**：同时修模板校验、探针掩码、参数绑定与列回退推断，纯函数便于判据覆盖；保留既有 `validate_parens` 对引号标识符后跟 `(` 的拒绝测试 |
| H. 危险函数检测仅依赖括号检查兜底 | 不扩展 `contains_func_call` | 不采用：错误归因不准且防护脆弱；在函数名后跳过空白与引号字符，直接命中引号包裹的危险函数名 |
| I. Cron 预览直接调用后端校验接口 | 前端保存前请求后端 | 不采用：预览需本地即时计算；保持前后端语法边界镜像并补测试更符合现有架构 |
| J. 前端 slash 步长限制为安全整数 `1..65535`，空起点走数字校验（采用） | 删除 `body === ''` 通配特判，要求 `Number.isSafeInteger(step)` 且范围 `1..=65535` | **采用**：与 croner `u16` 及 `handle_stepping` 行为一致，`*/5`、`5/10`、`*/65535` 正控保留 |
| K. `saveBlob` 收窄解码返回类型、i18n 测试直接传函数引用（采用） | `decodePercentEncodedData` 返回 `Uint8Array<ArrayBuffer>`；闭包换 `current_locale` | **采用**：最小改动消除预存门禁错误与告警，不改变运行时行为 |

## 4. 落地

### F1 租户谓词合取前缀与后缀边界（后端 `common/dataset_scope.rs`）

- 新增 `SCOPE_TERM_TAIL_STOP`、`is_scope_term_prefix`（仅 `WHERE`/`AND`/`ON`）、`scope_term_suffix_ok`（允许子句边界、末尾分号、可选 PG 转换 `::type`、`::schema.type`，拒绝 `IS`、链式 `=`、算术等）；`analyze` 收集项前要求合取前缀，后缀失败不收集并由 uses/terms 不一致拒绝；保留 `WHERE/AND/ON NOT` 为否定项以维持既有 NOT 报错测试。
- 新增测试 `b534_scope_term_requires_conjunct_prefix_and_clause_boundary`：覆盖 `IS NOT TRUE`/`IS FALSE`/`IS NULL`/`= 0`/`+ 100`/`CASE`/`AND` 后坏尾，以及 `AND`、`ORDER`、末尾分号、`::bigint` 正控。

### F2 SELECT 词边界与引号感知 SQL 工具（后端 `common/dataset_sql.rs`）

- SELECT 首词严格等于 `SELECT`，首词扫描包含 `$` 字符边界，拒绝 `SELECTED`/`SELECT1`/`SELECT_x`/`SELECT$FROM`。
- `skip_quoted` 提升为 `pub(crate)` 并支持单引号 `''`、双引号 `""`、反引号双写转义；新增 `blank_quoted_segments`（等长抹白三类引号片段）、`find_top_level_word`、`rfind_top_level_word`、`rfind_top_level_dot`；`split_top_level_commas` 改为引号与括号感知。
- `validate_select_template` 的 `upper` 改用 `blank_quoted_segments`，分号/关键字/注释/禁止子句扫描不再误伤引号标识符；占位符提取与 `mask_params_as_null` 跳过全部引号片段；保留 `validate_parens` 原有行为以维持 `SELECT AS "x" (1)` 既有拒绝测试，危险引号函数由 `sql_funcs` 先一步按危险函数拒绝。
- 新增测试 `b534_select_prefix_requires_word_boundary`、`b534_split_top_level_commas_respects_quoted_identifiers`、`b534_top_level_word_helpers_ignore_quotes_and_nested_parens`、`b534_quoted_identifiers_are_not_keywords_params_or_semicolons`。

### F3 列回退推断与绑定引号隔离（后端 `service/report_dataset_service.rs`）

- 新增 `normalize_projection_ident` 与纯函数 `infer_columns_from_sql`，使用 `find_top_level_word`/`rfind_top_level_word`/`rfind_top_level_dot`/`split_top_level_commas`；`infer_columns` 委托该函数。
- `bind_named_params` 改为经 `dataset_sql::skip_quoted` 整段复制跳过单引号、双引号、反引号片段，避免字符串内冒号被误编号。
- 新增测试 `b534_infer_columns_handles_multiline_from_functions_and_quoted_commas`：覆盖跨行 FROM、`COALESCE`/`EXTRACT` 内层 FROM、`e AS "from"`、`"x,y" AS "quoted,alias"`、`t."user_id"`、`COUNT(t.id)`、无 FROM、非 SELECT；并在 `bind_named_params_ignores_colons_inside_string_literals` 追加双引号/反引号冒号用例。

### F4 引号包裹危险函数检测（后端 `common/sql_funcs.rs`）

- `contains_func_call` 在函数名后跳过空白与 `"`/反引号字符，命中 `"pg_read_file"(...)`、反引号 `` `load_file`( `` 等引号危险函数名（含 schema 限定、大写与空白变体）。
- 新增测试 `detects_quoted_function_names`，并保留“普通列名不误伤、前缀不同函数名不误伤”的反例。

### F5 Cron 步长与空起点边界（前端 `utils/cronPreview.ts`）

- slash 分支步长要求 `Number.isSafeInteger(step)` 且 `1..=65535`；删除 `body === ''` 静默当通配的分支，改为 `if (body !== '*')` 走数字校验，`/5` 被拒绝。
- `cronPreview.test.ts` 新增 `rejects malformed slash forms and u16 step overflow like backend croner`：验证 `/5`、`*/99999`、`*/65536`、超长数字返回 `null`，正控 `*/5`、`5/10`、`*/65535`（`*/65535` 匹配秒 0，基准 `10:30:20` 已过，预期次日 `2026-03-16 10:30:00`）。

### F6 前端类型门禁清理（`utils/saveBlob.ts`）

- `decodePercentEncodedData` 返回类型收窄为 `Uint8Array<ArrayBuffer>`，`new Blob([bytes], { type: mime })` 不再触发 TS2322；运行时解码路径不变，`saveBlob.test.ts` 11 条回归通过。

### F7 后端含测试 clippy 清理（`common/i18n.rs`）

- b524 嵌套 locale 测试的 `with_locale_sync("zh-CN", || current_locale())` 改为 `with_locale_sync("zh-CN", current_locale)`，消除 `redundant_closure` 告警；i18n 26 条测试通过。

## 5. 验证

| 命令 | 结果 |
| --- | --- |
| 后端 `cargo fmt -- --check` | PASS（EXIT=0） |
| 后端 `cargo test --lib b534` | **6 passed**（dataset_scope 1 + dataset_sql 4 + report_dataset_service 1），0 failed |
| 后端 `cargo test --lib common::dataset_sql::tests` | **35 passed**，0 failed |
| 后端 `cargo test --lib common::dataset_scope::tests` | **16 passed**，0 failed |
| 后端 `cargo test --lib common::sql_funcs::tests` | **5 passed**（含 `detects_quoted_function_names` 1 条新增），0 failed |
| 后端 `cargo test --lib service::report_dataset_service::tests` | **17 passed**，0 failed |
| 后端 `cargo test --lib common::i18n::tests` | **26 passed**，0 failed |
| 后端 `cargo clippy --lib --tests -- -D warnings` | EXIT=0，零 warning（修复 b524 测试冗余闭包后复跑） |
| 后端变化面合计 | 新增判据 7 条（b534 过滤命中的 6 条 + `detects_quoted_function_names`），各目标模块累计 **99 tests passed**（35 + 16 + 5 + 17 + 26，存在模块间独立计数） |
| 前端 `npm run typecheck` | PASS（修复 `saveBlob.ts` TS2322 后零 error） |
| 前端变化面 `npm exec -- vitest run src/utils/cronPreview.test.ts src/utils/saveBlob.test.ts` | **2 files / 23 tests passed**（cronPreview 12 + saveBlob 11） |
| 前端影响面 `npm exec -- vitest run src/views/monitor/job/detailViewGuard.guard.test.ts src/views/monitor/job/jobDetailStatus.test.ts src/views/monitor/job/JobStatsPanelRace.test.ts` | **3 files / 19 tests passed**（存在既有 Vue 未解析图标 warning，不影响断言） |
| 前端 `npm exec -- eslint` 与 `prettier --check` 改动 3 文件 | 均 PASS；提交钩子 lint-staged（eslint --fix、prettier --write）PASS |
| 全量测试 | 按“每十轮一次”约定本轮仅跑变化面与影响面，未跑全量；曾跑 `cargo test --lib dataset` 过滤命中 84 条，其中 74 条单元测试全通过，10 条 integration 测试因本机无 Redis（`127.0.0.1:6379` 三次超时、无 `redis-server` 与监听端口）失败，属环境前置不满足而非代码回归 |
| 文档门禁与 11 把手工守卫 | 结果见 §8 |
| graphify 与只读悬挂审计 | 结果见 §8 |

## 6. 同类横向检索

| 维度 | 检索键 | 命中与判定 |
| --- | --- | --- |
| 租户谓词识别 | 后端 `__scope_tid`、`tenant_id`、`dataset_scope::analyze`、`ai/sql_guard.rs::tenant_filter_matches` 全仓检索 | `dataset_scope` 是数据集模板保存/预览/执行与报表数据集探针共用的唯一分析入口，已补合取前缀与后缀边界；`ai/sql_guard.rs::tenant_filter_matches` 原本已有严格边界口径，不放松；未发现第二套按 token 形状收集租户谓词的实现 |
| SELECT 模板校验 | 后端 `validate_select_template`、`starts_with("SELECT")`、`SELECTED` 检索 | SELECT 首词边界只在 `common/dataset_sql.rs` 模板校验入口；报表数据集保存/预览与运行共用该入口，修复后同步覆盖；其它 SQL 查询校验入口不解析用户模板首词 |
| SQL 引号与顶层切分 | 后端 `skip_quoted`、`strip_string_literals`、`split_top_level_commas`、`mask_params_as_null`、`bind_named_params`、`validate_parens` 检索 | `dataset_sql` 的引号感知 helper 已统一服务模板关键字/分号/占位符/掩码/列表切分；`report_dataset_service::bind_named_params` 复用同一 `skip_quoted`；`validate_parens` 保留既有保守拒绝语义；未发现第二套未感知双引号/反引号的绑定或切分实现 |
| 列回退推断 | 后端 `infer_columns`、`rfind(" AS ")`、`" FROM "` 检索 | 探针失败回退仅 `report_dataset_service.rs` 一处，已抽出纯函数并改为顶层定位 helper；`columns_meta` 正常路径仍由探针结果优先，回退不再被函数内 FROM 或引号逗号误导 |
| 危险函数检测 | 后端 `contains_func_call`、`pg_read_file`、`load_file` 检索 | `sql_funcs` 是危险函数名单唯一匹配入口，已补引号包裹函数名检测；所有调用 `contains_func_call` 的模板校验同步获得准确拒绝；未发现第二份危险函数列表 |
| Cron 步长与空起点 | 前端 `parseField`、`cronPreview`、反引号 `*/` 与后端 croner `handle_stepping` 口径检索 | 前端唯一预览解析入口 `utils/cronPreview.ts::parseField` 已对齐 u16 步长与 slash 语法；后端 croner 行为由既有调度器使用；monitor/job 的 3 个测试文件回归通过；未发现第二份前端 cron 字段步长解析 |
| 预存门禁债 | 前端 `npm run typecheck`、后端 `cargo clippy --lib --tests -- -D warnings` | typecheck 唯一残留错误为 `saveBlob.ts` 返回类型；含测试 clippy 唯一残留告警为 `i18n.rs` 测试冗余闭包；修复后全量类型检查与含测试 clippy 均零错误零告警 |
| 候选 `useFaviconBadge.ts` | 现有 `useFaviconBadge` 测试与超时/null/`onerror` 分支 | 测试已锁定“加载超时/null 保持原样并释放锁、`onerror` 同语义”，未发现可无争议定案的新缺陷，本轮不改 |

## 7. 已知边界

- `dataset_scope` 仍是受控 SQL 模板的边界分析器，不是完整 SQL AST 解析器；按合取前缀与子句边界识别 `tenant_id = :__scope_tid` 及可选 PG 转换，`OR`、否定、链式比较、算术、`CASE` 等一律拒绝，合法位置的正控覆盖 `AND`、`ORDER BY`、末尾分号、`::bigint`。
- `dataset_sql` 的 `skip_quoted` 支持单引号/双引号/反引号及各自双写转义；不扩展支持 PostgreSQL dollar-quoted 字符串或反斜杠转义模式，保持既有词法范围。`validate_parens` 仍不允许引号标识符后紧跟 `(`，危险引号函数由 `sql_funcs` 先行拒绝并给出危险函数归因。
- `infer_columns_from_sql` 只在探针失败时作为 `columns_meta` 回退，按顶层 FROM/AS/点号与引号感知逗号切分投影；不承诺解析任意子查询或复杂表达式，正常配置仍优先使用探针返回的列元数据。
- Cron 预览只对齐 croner 的 slash 步长与 u16 上限；其它字段范围与 Quartz `?` 周字段转换沿用 b528 既有口径，本轮不扩展语法。
- `useFaviconBadge.ts` 的加载超时/null/`onerror` 保持现有行为边界，本轮无代码改动。
- 本轮未跑全量前后端测试，按每十轮一次约定仅测变化面与影响面；后端集成测试依赖本机 Redis 的 10 条用例因环境无 Redis 未计入通过结论，已单独记录。
- 前端 monitor/job 相关测试存在既有 Vue 图标组件未解析 warning，不影响断言通过，本轮未改动该业务组件范围。

## 8. 提交、悬挂提交与 graphify

- 后端代码提交：`9cb54f737c5c72e96aca5b055756585abd7aedac` `fix(backend,b534): harden SQL template validation and quoted SQL boundaries`（5 文件，+543/−83）；后端树 `7200af885da5ec4dba18090b1a889fd1254f1294`。
- 前端代码提交：`31e753d4f3c62644c2cb90c287f94801c6cfaffc` `fix(frontend,b534): align cron preview bounds and restore typecheck`（3 文件，+18/−3）；前端树 `20862297da652732030752adf0417b13314bea76`。
- 根仓文档首次提交：`98db06ff5c4354b67c3337a6fb5589c105488877` `fix(b534): harden SQL template boundaries, cron preview and gate debt`（本台账 + `CHANGELOG.md` + 前端/后端子模块指针，4 文件 +169/−2，树 `683d9451baa3da124a489b9065095abb572254b0`）；本条回填实测值与悬挂基线后做第二次根仓文档提交。
- 文档门禁：写文档后首跑 `python scripts\run-gates.py --only doc --log _b534_docgate1.log` **7 把全 PASS**（docgate 89.1s、dupdoc 1.0s、docdeltasynth 7.6s、docdelta 0.4s、metricsdoc 0.5s、docnumsynth 1.3s、docnum 0.2s，共 100s）；11 把手工文档守卫（md_table_guard、doc_heading_guard、doc_entry_glue_scan --gate、doc_dup_guard --gate、md_surface --consistency、doc_delta_guard、doc_baseline_check --gate、n_claim_check、doc_num_guard、n_ref_check --gate、eol_discipline）全部 **EXIT=0**（合计约 9.1s，md_table_guard、doc_entry_glue_scan、md_surface 均扫描 544 份；doc_delta_guard 采集本轮 2 份未提交 .md 新增 167 行删除 0 行）。回填后复跑结果记录于本段末。
- graphify：根仓首次提交后执行 `graphify update .`，增量重提取 **22/2725** 个扫描文件（AST 缓存 0/57），重建 **45194 nodes / 94602 edges / 1736 communities**（b533 为 45133 / 94490 / 1715）；418 个已保存标签，1736 个社区按 hub 重命名 286 个；warning 为 55 个无受支持扩展名文件跳过、2 个 `.sql` 缺 `tree_sitter_sql`；`graphify-out/graph.json` **50,270,328 bytes**，产物被 `.gitignore` 忽略，不入库。
- 只读悬挂审计：首次审计发现 1 枚新增不可达提交 `323d565ca57e853dd3c0e1fff79dca95f8ed5586`（前端 lint-staged 备份，两父为提交前 HEAD `80ac7c2173019344f85618fde7bfb98147c5b94d` 与 index `f387eb3ab810830f08219a893ef6d9d2aae88b4b`，树 `20862297da652732030752adf0417b13314bea76`）；`git rev-parse 323d565^{tree}` 与提交后 `31e753d4f3c62644c2cb90c287f94801c6cfaffc^{tree}` 逐字符相同、`git diff --name-only 323d565 31e753d4` 输出为空（0 文件）⇒ 备份未携带任何未提交内容。以旧归档 tip `2124e8c5b017bd2d83d680b6b4bc7cc70a5b346a` 与该枚为父生成归档包装 `fca05ee41ca9b01a0d99d615aa6108b1a8a050ad`（tree=HEAD 树），前移前端 `refs/archive/lint-staged-backups` 并逐枚 `merge-base --is-ancestor` 验证旧 tip、本枚与 index `f387eb3a` 均可达；基线 `dispositions` 补入该枚证据后运行 `python scripts\dangling_audit.py --update-baseline`（旧归档段 350 枚 → 新 351 枚），终态只读审计：根仓 **11**、前端 **26**、后端 **4**，合计 **41 枚**，无新增不可达提交，审计绿灯（EXIT=0）。
- 回填后文档门禁与手工守卫复跑：`python scripts\run-gates.py --only doc --log _b534_docgate2.log` **仍 7 把全 PASS**（docgate 2.7s、dupdoc 0.6s、docdeltasynth 7.2s、docdelta 0.4s、metricsdoc 0.4s、docnumsynth 1.2s、docnum 0.2s，共 13s）；11 把手工文档守卫全部 **EXIT=0**（合计约 7.7s）。

## 9. 文件清单

- 修改：`stepby-axum/src/common/dataset_scope.rs`
- 修改：`stepby-axum/src/common/dataset_sql.rs`
- 修改：`stepby-axum/src/common/sql_funcs.rs`
- 修改：`stepby-axum/src/service/report_dataset_service.rs`
- 修改：`stepby-axum/src/common/i18n.rs`（预存测试 clippy 清理）
- 修改：`stepby-vue/src/utils/cronPreview.ts`
- 修改：`stepby-vue/src/utils/cronPreview.test.ts`
- 修改：`stepby-vue/src/utils/saveBlob.ts`（预存 typecheck 清理）
- 新增：`docs/optimization/quality-batch-534-2026-12-16.md`
- 修改：`CHANGELOG.md`
- 修改：`docs/optimization/dangling-audit-baseline.json`（登记 b534 lint-staged 备份处置证据并更新归档基线）