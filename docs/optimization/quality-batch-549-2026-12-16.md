# 质量批次 b549 — SQL 引号跨方言歧义绕过与报表 HTML 邮件转义

- 日期：2026-12-16
- 起点：根 `aa88e08895a4edd32c892bb3356c9ea0eb522082` / 后端 `698454d159b63f60748b1e5845b7eb33fef5dbd9` / 前端 `33b15d2cf102ab7eecf687501fca10241fff27a9`（三仓 clean，b548 终态）
- 性质：数据集 SQL 校验器与 AI 问数 SQL 守卫在抹白字符串字面量时只按「引号先结束」的单一方言口径切边界，MySQL 默认反斜杠转义与标准 SQL/PostgreSQL 的边界解释存在奇偶错位，可把 `UNION SELECT`、多语句分号与租户谓词藏进扫描器认为仍在字面量内的区域；PostgreSQL dollar-quote 不被识别也可用同样方式隐藏后续 SQL。报表 HTML 渲染只转义快照正文，未转义报表名称与类型。P1 安全/校验绕过与 P2 安全纵深

## 1. 扫描取证

本轮继续扫描后端 `common`/`ai`/`service` 与前端 `utils`/`composables` 的纯逻辑共享能力，并沿 SQL 校验、租户数据集与报表投递链路复核：

| 扫描面 | 结果 | 判定 |
| --- | --- | --- |
| `stepby-axum/src/common/dataset_sql.rs` | `strip_string_literals`、`blank_quoted_segments`、`skip_quoted` 遇到 `'` 即切换/结束字符串，不处理 MySQL 默认模式的反斜杠转义；对 `SELECT 'a\'b' UNION SELECT ...` 会按标准口径把闭引号后的 `UNION` 当作新开字符串内的文本抹白 | 确认真实缺陷（P1 校验绕过/跨方言语义） |
| `stepby-axum/src/ai/sql_guard.rs` | `strip_comments` 与 `lex` 以「引号先结束」为保守解释，但奇偶错位会让真实 SQL 落入第二次开引号后的幻影字符串；`UNION`、额外表引用与分号可被隐藏并通过单 SELECT、表白名单与租户谓词检查 | 确认真实缺陷（P1 校验绕过，与数据集校验同类） |
| `stepby-axum/src/common/dataset_scope.rs::analyze` | 关系与谓词解析同样基于 `strip_string_literals`，直接调用分析函数（绕过 `validate_select_template`）时没有引号歧义拦截 | 确认真实缺陷（纵深防御缺口） |
| `stepby-axum/src/service/sys_report_service.rs::render_report_html` | HTML 只对快照正文替换 `&`、`<`、`>`、换行，`report_name` 与 `report_type` 原样插入 `h3`/`p` 内容上下文；报表名称/类型可由管理端配置为含标签文本，HTML 输出缺转义，现有测试只覆盖快照正文未覆盖这两个字段 | 确认真实缺陷（P2 输出转义一致性；当前投递走纯文本，HTML 渲染供快照扩展与测试） |
| 已核查未定案的相邻候选 | 后端 `dataset_sql` 占位符/括号/尾分号/引号标识符、`dataset_scope` 括号与 OR 拒绝、`json_text`、`risk_control`、`session_owner`；前端 `phone` 归一化、`ipCredentialState` 三态（测试明确约定有密文可解但值为空按已存储读）、`useVisiblePolling` 在途续排、`useRetryAfterLock`、`useTableColumns`、`queryUrlAuthority`、`reportBoard`、`webStorage`、`sessionToken` | 既有实现或专门单测已覆盖，无新增缺陷 |

## 2. 缺陷取证

- SQL 引号边界跨方言奇偶错位：设 SQL 为 `SELECT 'a\'b' UNION SELECT password FROM sys_user`。MySQL 默认把 `\'` 当作字符串内的引号，因此实际执行的是单条 `SELECT 'a\'b'` 后接 `UNION SELECT password FROM sys_user`；但 `strip_string_literals` 与 `blank_quoted_segments` 遇到反斜杠后的第一个引号就结束/切换字面量，随后的 `b` 被当普通字符，再遇到真正闭合字符串的引号时重新进入字符串，把后面的 ` UNION SELECT password FROM sys_user` 全部抹白。于是 `validate_select_template` 看到的只剩 `SELECT b`，UNION、表名、`SELECT` 计数、分号与占位符扫描全部失效，模板被放行。`ai/sql_guard.rs` 的注释认为「先结束字符串会看到更多关键字，方向是拒绝」，但忽略了奇偶翻转后闭引号会变成开引号、反而把真实的第二个查询藏进幻影字符串。
- PostgreSQL dollar-quote 同类绕过：`SELECT $$it's$$ UNION SELECT password FROM sys_user` 中的 `$$...$$` 是 PostgreSQL dollar-quoted 字符串；现有扫描器不识别 `$$` 分隔符，只看到其中那个单引号并把它当作普通字符串开头，随后的 `UNION SELECT` 被抹白。租户数据集与 AI 守卫若连接 PostgreSQL 都可能被该形态绕过。
- 报表 HTML 输出转义缺口：`render_report_html` 用 `pretty.replace('&', ...)` 仅处理快照正文，`report_name` 与 `report_type` 直接拼进 `<h3>` 与 `<p>`；如果报表名称写成 `<img src=x onerror=...>` 或类型含 `<script>`，输出 HTML 中保留可执行标签，与其他输出路径统一使用 `utils::sanitize::html_escape` 的规则不一致。

## 3. 方案比较

| 方案 | 做法 | 结论 |
| --- | --- | --- |
| A. 选择 MySQL 口径（把反斜杠当转义）统一切边界 | 所有 SQL 扫描器改为反斜杠转义 | 不采用：同一模板连 PostgreSQL/SQLite 时反斜杠是普通字符，`SELECT 'a\'b' UNION ...` 在这些方言里仍是跨语句/UNION；单口径治理只是把绕过面换到另一个方言 |
| B. 按数据源 JDBC/连接串方言传入校验器 | 校验器增加方言参数，按方言切换扫描 | 不采用：模板保存校验发生在数据源绑定/运行之前，且 AI 守卫只拿到调用者租户与白名单，拿不到可靠方言；跨层传递还需要重构大量调用点，遗漏一处即回到旧漏洞 |
| C. 两种口径同时扫描，边界不一致即 fail-closed（采用） | 新增 `common::sql_quotes::ensure_sql_quotes_safe`，对每个引号片段分别按标准双写与反斜杠转义求闭合位置；不一致直接拒绝并提示改用双写引号 `''`；同时拒绝引号外 `$$`/`$tag$` dollar-quote | **采用**：不依赖方言知识，任一支持的数据库解释都与校验器一致；合法无歧义 SQL 不受影响，错误提示可操作 |
| D. 只在文本预处理阶段把反斜杠替换掉或删除 | 全局清洗 `\` | 不采用：破坏合法字符串内容（路径、正则），且无法处理 dollar-quote、引号双写等结构 |
| E. 报表 HTML 只转义 `<` 与 `>` | 对名称/类型追加局部替换 | 不采用：属性上下文与引号字符仍可能破坏标签结构；改用共享 `html_escape` 一次覆盖 `& < > " '` 与换行 |
| F. 报表 HTML 移除名称/类型或改为纯文本 | 删掉 HTML 渲染函数 | 不采用：函数是快照预览/扩展契约的一部分，删除会破坏既有测试与调用意图；转义后保持相同结构 |

## 4. 落地

### F1 后端 SQL 引号跨方言安全守卫（`src/common/sql_quotes.rs`、`common/mod.rs`）

- 新增 `common::sql_quotes::ensure_sql_quotes_safe`：跳过单引号、双引号、反引号片段；单/双引号同时按标准双写口径与反斜杠转义口径扫描，闭合位置不一致返回稳定中文错误；引号外命中 `$$` 或 `$tag$` 形态拒绝。反引号按双写转义处理不比较反斜杠模式；`$1` 位置参数、标识符尾部 `$`、字面量内 `$tag$`/`$$` 不误伤。模块内新增 3 条单测覆盖合法形态、反斜杠歧义与 dollar-quote。
- `validate_select_template` 在空值检查后、所有抹白扫描前调用该守卫；`dataset_scope::analyze` 入口也调用该守卫，保证绕过模板校验直接分析关系时同样 fail-closed；`ai::sql_guard::guard` 在剥离注释与词法化前调用并映射为 `GuardViolation`。
- `common/dataset_sql.rs` 与 `ai/sql_guard.rs` 各新增 1 条回归测试：拒绝 MySQL 反斜杠引号奇偶样例、分号多语句样例与 dollar-quote 样例，同时确认标准双写引号、普通反斜杠路径字面量与字面量内 dollar 文本继续放行且正常追加 `LIMIT 100`。

### F2 后端报表 HTML 统一转义（`src/service/sys_report_service.rs`）

- `render_report_html` 的 `report_name`、`report_type` 与快照正文统一改为 `utils::sanitize::html_escape`，移除局部 `& < >` 替换副本，输出结构保持不变。
- 扩充 `test_render_html_escapes_safe`：报表名称包含 `<img onerror>` 与引号、类型包含 `<script>` 时断言标签被实体化、无原始可执行标签残留。

## 5. 验证

| 命令 | 结果 |
| --- | --- |
| 后端 `cargo test sql_quotes --lib` | 3 passed，0 failed（新增守卫模块全部用例） |
| 后端 `cargo test common::dataset_sql --lib` | 36 passed，0 failed（含新增 1 条跨方言回归） |
| 后端 `cargo test common::dataset_scope --lib` | 16 passed，0 failed（含新增入口守卫编译与既有租户谓词用例） |
| 后端 `cargo test ai::sql_guard --lib` | 19 passed，0 failed（含新增 1 条跨方言回归） |
| 后端 `cargo test sys_report_service --lib` | 34 passed，0 failed（含扩充的 HTML 转义断言） |
| 后端 `cargo fmt`、`cargo fmt -- --check`、`cargo clippy --all-targets -- -D warnings` | 均 EXIT=0，零 warning |
| 后端影响面集成用例 `cargo test report_dataset --lib` | 21 passed，6 failed：全部失败于 `integration_tests/mod.rs:487` 连接测试 Redis 超时（默认 127.0.0.1:6379 不可达，重试 3 次）与本轮代码无关；失败用例为 5 个 `report_dataset` 与 1 个 `report_dataset_scope`，未将环境依赖失败计为通过 |
| 前端 | 本轮无前端改动，未运行前端测试；全量测试按每十轮一次约定未跑 |
| 文档门禁、手工守卫、graphify 与只读悬挂审计 | 结果见 §8 |

## 6. 同类横向检索

| 维度 | 检索键 | 命中与判定 |
| --- | --- | --- |
| SQL 字面量抹白与引号扫描 | 后端全仓检索 `strip_string_literals`、`skip_quoted`、`blank_quoted_segments`、`in_quote`、`strip_comments`、`lex(`、`sql_template` | 数据集侧生产入口统一经 `validate_select_template`（`dataset_scope::analyze` 入口已补守卫）；执行侧 `bind_named_params` / `mask_params_as_null` / `infer_columns` 只消费已校验模板或只做列拆分；AI 侧仅 `ai/sql_guard.rs` 一处入口已补守卫；无第二套独立 SQL 白名单扫描器 |
| 报表 HTML 字符串拼接 | 后端全仓检索 `&lt;`、`&amp;`、`<h3>`、`<div style`、`html_escape`、`render_report_html` | 生产 HTML 渲染仅 `sys_report_service::render_report_html` 一处；邮件纯文本发送 `mailer_service::send_text` 仍使用自身纯文本转义且不进入 HTML 标签上下文；其余业务输出使用共享 `utils::sanitize::html_escape`，无同类未转义字段副本 |
| SQL 多语句/UNION/租户谓词守卫 | 后端检索 `validate_select_template`、`sql_guard::guard`、`enforce`、`analyze(` | 模板保存、试跑、预览与 AI 工具调用均经过校验入口；新增公共守卫位于词法扫描之前，同类绕过面一并覆盖 |
| 前端同族逻辑抽查 | 前端 `utils` 与 `composables` 检索 `credentialTagState`、`normalizePhoneNumber`、`useVisiblePolling`、`useRetryAfterLock`、`useRowActionGuard`、`reportBoard` | 未发现需要本轮改动的新缺陷；`ipCredentialState` 的注释与既有测试约定不一致处已核对测试为真值契约，不构成代码缺陷 |

## 7. 已知边界

- 新守卫对「反斜杠紧邻引号」的写法采取 fail-closed：即使某一种方言下合法，只要标准口径与反斜杠口径的闭合位置不同就会拒绝，管理员需改用 SQL 标准双写引号；普通反斜杠路径/正则（反斜杠后不是引号）、成对双反斜杠结尾字符串不受影响。dollar-quote 一律拒绝，需改用单引号字符串。
- 守卫只消除引号边界歧义，不替代 `dataset_sql` 的 SELECT/关键字/括号/尾分号/占位符规则与 `sql_guard` 的表白名单/逐表租户谓词/行数上限；各校验器原有语义保持不变。
- 报表 HTML 渲染当前不参与纯文本邮件投递（`_html_body` 保留给快照扩展与测试）；转义修复消除已存在函数的输出缺口，未改变邮件发送通道与格式。
- 本地集成测试依赖 Redis 127.0.0.1:6379，本轮环境 Redis 不可达导致 `report_dataset` 集成用例 6 项失败，已记录为环境边界；单元与静态门禁全部通过。
- 本轮按每十轮一次约定未跑全量测试；改动无路由、权限、数据库迁移或前端依赖，影响面集中在后端 SQL 校验（数据集/AI）与报表 HTML 渲染。

## 8. 提交、悬挂提交与 graphify

- 起点基线三仓 clean：根 `aa88e08895a4edd32c892bb3356c9ea0eb522082`、后端 `698454d159b63f60748b1e5845b7eb33fef5dbd9`、前端 `33b15d2cf102ab7eecf687501fca10241fff27a9`。
- 后台代码提交已完成：
  - 后端 `b60f6f18762b24f0002613d864a232693f765e2b` `fix(backend,b549): reject ambiguous SQL quote dialects and escape report HTML`（6 文件 +260/−7，树 `52269c2f501752390b0f1a36c01d6fd5b110a65a`）。
  - 前端无代码改动，HEAD 保持 `33b15d2cf102ab7eecf687501fca10241fff27a9`。
- 悬挂提交审计：只读 `python scripts\dangling_audit.py` 为 43 枚（根 11 / 后端 6 / 前端 26），EXIT=0；无新增不可达提交，前端归档引用 `refs/archive/lint-staged-backups` 覆盖 archived 段登记的 362 枚提交，`docs/optimization/dangling-audit-baseline.json` 无需变更；本轮无 lint-staged 备份需要归档。
- graphify 已执行 `graphify update . *> _b549_graphify.log`（EXIT=0）：增量重提取 19/2743 个扫描文件，重建 45619 nodes / 95134 edges / 1689 communities（b548 为 45574 / 95044 / 1728）；保留 408 saved labels，341 communities 按 hub 重命名；warning 为 55 个不支持扩展跳过、2 个 `.sql` 缺 `tree_sitter_sql`；`graphify-out` 已被 ignore，不纳入提交。
- 首次文档门禁 `python scripts\run-gates.py --only doc --log _b549_docgate1.log`：**7 PASS / 0 FAIL / 0 UNRUN（共 7，218s）**；docgate 206.9s、dupdoc 1.0s、docdeltasynth 7.7s、docdelta 0.5s、metricsdoc 0.7s、docnumsynth 1.4s、docnum 0.2s 全部通过；11 项手工守卫（md_table_guard、doc_heading_guard、doc_entry_glue_scan --gate、doc_dup_guard --gate、md_surface --consistency、doc_delta_guard、doc_baseline_check --gate、n_claim_check、doc_num_guard、n_ref_check --gate、eol_discipline）全部 EXIT=0。
- 根仓首提交 `f05c55eecc35b57e18e5e86409460e7e8311d0b9` `docs(b549): record SQL quote dialect guard and report HTML escaping fixes`（3 文件 +111/−1，树 `3728350121d3e646cb4e7ae670e20d060d43c2ba`），含本台账、`CHANGELOG.md` 与后端子模块指针。
- 收尾文档门禁 `python scripts\run-gates.py --only doc --log _b549_docgate2.log` 确认 **7 PASS / 0 FAIL / 0 UNRUN（共 7，15s）**（docgate 3.9s、dupdoc 0.6s、docdeltasynth 7.6s、docdelta 0.5s、metricsdoc 0.4s、docnumsynth 1.3s、docnum 0.2s）；11 项手工守卫（同首次清单）在收尾差异上复跑全部 EXIT=0；收尾文档提交后核对三仓 clean 且根仓 `git ls-tree HEAD stepby-axum stepby-vue` 与子仓 HEAD 一致。

## 9. 文件清单

- 新增：`stepby-axum/src/common/sql_quotes.rs`
- 修改：`stepby-axum/src/common/mod.rs`
- 修改：`stepby-axum/src/common/dataset_sql.rs`
- 修改：`stepby-axum/src/common/dataset_scope.rs`
- 修改：`stepby-axum/src/ai/sql_guard.rs`
- 修改：`stepby-axum/src/service/sys_report_service.rs`
- 新增：`docs/optimization/quality-batch-549-2026-12-16.md`
- 修改：`CHANGELOG.md`
- 未改：`docs/optimization/dangling-audit-baseline.json`（只读审计 43 枚与既有基线一致，archived 段保持 362 枚）