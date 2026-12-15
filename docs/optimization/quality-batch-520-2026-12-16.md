# 质量批次 b520 — 全量分页硬上限、Unicode 文件名口径、多 @ 邮箱、编码查询键脱敏与 IPv4 映射地址

- 日期：2026-12-16
- 起点：根 `a5e3c66d` / 前端 `d6dc8bc5` / 后端 `0f45b81a`（三仓 clean）
- 性质：前端分页硬上限被 pageSize 下限覆盖、文件名 slug 的 Unicode Alphabetic 记号与后端分叉；后端邮箱校验放行多个 `@`、自由文本脱敏跳过百分号编码键、双栈映射 IPv4 地址无法命中 IPv4 代理白名单与黑名单

## 1. 扫描取证

本轮继续扫描前端共享 utils 与后端 common/utils 公共模块，重点核对"`fetchAllPages` 的 maxRows 硬上限是否在小于 pageSize 时仍生效""前端 slug 保留字符是否与 Rust `char::is_alphanumeric` 逐码点同口径""严版邮箱是否只允许一个 `@`""错误文本脱敏是否覆盖百分号编码查询键""IPv4 映射 IPv6 是否与 IPv4 白名单/黑名单互通"：

| 扫描面 | 结果 | 判定 |
| ----------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `utils/paging.ts::normalizeMaxRows` | 显式 `maxRows` 经 `Math.max(pageSize, Math.floor(value))` 归一，小于 pageSize 时被抬高到整页大小 | 承诺"硬上限"却返回 pageSize 行：`pageSize=100, maxRows=5` 时首屏直接给出 100 行，调用方以为只取 5 行 |
| `utils/slugFilename.ts::slugifyFilename` | 用 `\p{L}` 与 `\p{N}` 并集判断保留字符，后端 `op_recording::sanitize_filename` 用 Rust `char::is_alphanumeric` | Rust Alphabetic 派生属性包含 Other_Alphabetic 组合记号（如梵文元音符 U+093F、泰文元音符 U+0E31），JS `\p{L}` 不包含，同一录制名两端文件名分叉 |
| `common/contact.rs::is_valid_email` | 用 `s.find('@')` 取第一个 `@` 后直接把剩余部分当 domain，未检查 domain 中残留 `@` | `a@b@example.com`、`a@@example.com` 的 domain 含 `@` 仍满足含点与点规则，被判合法；账号/部门/租户联系邮箱放行非法地址，与前端 `type: 'email'` 不一致 |
| `common/redact.rs::is_query_key_char` 与 `redact_query_values` | 查询键字符集不含 `%`，遇到 `access%5Ftoken=SECRET` 时键扫描在 `=` 前停止，整对跳过 | 自由文本（错误消息/堆栈）里的百分号编码凭据参数原样泄漏；同文件 `sanitize_oper_url`/遥测脱敏已按解码口径守卫，自由文本路径漏掉 |
| `utils/ip.rs::is_trusted_proxy`、`ip_matches_entry`、`ip_in_cidr`、`extract_client_ip` | 直接比较 `IpAddr` 枚举；双栈监听下 IPv4 对端为 `::ffff:a.b.c.d`，与 IPv4 精确/CIDR 条目跨族不匹配 | 可信代理白名单 `10.0.0.0/8` 对 `::ffff:10.0.0.1` 失效导致转发头被忽略；登录黑名单 `203.0.113.5` 对 `::ffff:203.0.113.5` 失效导致封禁绕过；返回形态也不统一 |
| `utils/dns_txt.rs::normalize_resolver`（候选复核） | 裸 IPv6 拼成 `::1:53` / `2001:db8::1:53`；实测 Rust `ToSocketAddrs` 能按最后一个冒号拆出 host 与 port | 经 `rustc` 探针实测 `::1:53` 与 `[::1]:53` 均解析为 `[::1]:53`、`2001:db8::1:53` 解析为 `[2001:db8::1]:53`，非缺陷，不改 |
| `utils/queryUrl.ts::coerceUrlQueryValue`（候选复核） | 目标字段初始为 `null` 时按原始标量接受字符串，未强转数字 | 注释明确记录"缺省值无法提供类型只接受原始标量"，测试与既定契约一致，非缺陷，不改 |

## 2. 缺陷取证

- `fetchAllPages` 是事件目录、数据集、角色列表、字典数据等多处全量下拉的统一入口。`maxRows` 是调用方可控的硬上限，注释明确"超过即如实标记 truncated，不静默丢数据"。旧归一 `Math.max(pageSize, Math.floor(value))` 让 `maxRows: 5` 且 `pageSize: 100` 时变成 100，首屏直接返回 100 行，超过调用方声明上限 20 倍，且仅当总行数大于 100 才标截断。
- 录制导出在前端生成下载文件名、后端生成 `Content-Disposition` 文件名，两端口径由 `slugFilename.test.ts` 钉住。Rust `char::is_alphanumeric` = Alphabetic 或 Numeric；JS `\p{L}` 只覆盖 General Category Letter，漏掉 Other_Alphabetic 的 Spacing Mark（Mc/Mn/Me 中派生属性为 Alphabetic 的码点）。Node 探针确认 U+093F 与 U+0E31 在 `\p{Alphabetic}` 为 true、在 `\p{L}` 为 false；前端会把它们折叠成 `-`，后端保留，下载名分叉。
- `is_valid_email` 的注释承诺 HTML5 dot-atom 家族与"仅一个 `@`"结构。旧实现只找首个 `@`：`a@b@example.com` 的 local 为 `a`、domain 为 `b@example.com`，`domain.contains('.')` 与点规则均通过，返回 true。联系邮箱校验入口 `ensure_contact_email` 与用户导入/资料保存都依赖它。
- `redact_query_values` 用于 `outbound_error_body` 与前端错误上报文本，把任意 `?k=v` 或 `&k=v` 的值换成 `***`，不区分键名。百分号编码键 `access%5Ftoken`、`x%20y` 在扫描键名时因 `%` 不是键字符，循环停在 `%`，不满足 `chars[key_end] == '='`，整个参数原样输出，凭据值泄漏到日志与错误消息。
- `ip.rs` 的三种匹配函数都用 `IpAddr` 枚举直接比较。IPv6 `::ffff:0:0/96` 映射地址在双栈套接字上是 IPv4 连接的常见表示。`ip_in_cidr` 跨族返回 false；精确匹配 `::ffff:10.0.0.1 != 10.0.0.1`；`extract_client_ip` 直接返回映射形式。结果 `trusted_proxies` 与登录黑名单对映射地址全部失配，且 `extract_client_ip` 调用方记录/限流的键形态不稳定。

## 3. 方案比较

| 方案 | 做法 | 结论 |
| ------------------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| A. `normalizeMaxRows` 显式有限值只按 `Math.max(1, Math.floor(value))` 归一 | 保留非有限值回默认硬上限；显式小上限保留真实值 | **采用**：`maxRows: 5` 真正截到 5 行并标 `truncated`；`maxRows: 250`、非有限默认、零/负数收敛为正整数均保持既有语义 |
| B. 在 `fetchAllPages` 返回前额外 `slice(0, options.maxRows)` | 归一函数保持旧值，再补刀 | 不采用：循环条件仍用被抬高的 maxRows，会多翻页甚至多请求数据，且规则两处分散 |
| C. 显式 maxRows 小于 pageSize 时把请求 pageSize 也钳到 maxRows | 少拉无用行 | 不采用：请求 pageSize 语义被暗改，影响调用方对 `fetchPage` 参数与分页载荷的预期；硬上限截断已在返回侧完成，保持请求口径稳定 |
| D. `slugFilename` 改用 `\p{Alphabetic}` 与 `\p{N}` 并集 | JS Unicode 二元属性与 Rust `char::is_alphabetic` 同为 Alphabetic 派生属性 | **采用**：Other_Alphabetic 组合记号与后端一致保留；非 Alphabetic 普通组合附标（U+0301）两端仍折叠；不扩大为全部 Mark |
| E. 用「所有 Mark 加字母数字」的宽口径 | 粗暴保留组合附标 | 不采用：U+0301 等非 Alphabetic Mark 后端会折叠，宽口径会引入新的两端漂移 |
| F. 前端增加特例映射 U+093F/U+0E31 | 只补实测样本 | 不采用：Other_Alphabetic 码点很多，特例表维护会再次漂移；用同一 Unicode 派生属性一次对齐 |
| G. `is_valid_email` 在切出 domain 后拒绝 `domain.contains('@')` | 取首个 `@` 后要求剩余部分不再含 `@`，等价于全串恰有一个 `@` | **采用**：结构判据最小且准确，保留既有大小写、Unicode、点规则，不误伤合法地址 |
| H. 把 `is_valid_email` 换成完整 RFC 5322 解析或额外字符集白名单 | 引入更严格 local 字符限制 | 不采用：超出本轮缺陷范围，可能拒绝现有账号/导入数据；多 `@` 是明确结构错误，应单独收口 |
| I. 复用 `sys_report_service::is_valid_recipient_email` 宽松判据 | 统一成一个邮箱函数 | 不采用：通知收件邮箱刻意允许 `ops@mail`/`root@localhost`，与账号严版语义不同，模块文档明确禁止收口 |
| J. `redact_query_values` 键字符集加入 `%` | 让百分号编码键完整扫描到 `=`，值与键一律遮蔽 | **采用**：覆盖 `%5F`/`%20`/大小写十六进制与畸形转义，不改变普通键与幂等性，不改键名保留行为 |
| K. 仅对已知敏感键做百分号解码后判断 | 只遮蔽凭据参数 | 不采用：`redact_query_values` 的契约是遮蔽所有查询值，且现有解码助手已用于另一路径；自由文本里逐键解码收益低、逻辑更复杂 |
| L. 在 `ip.rs` 增加 `canonical_ip`，匹配与返回统一归一映射地址 | 入口对 peer、XFF、X-Real-IP 与匹配条目都走同一归一助手 | **采用**：白名单、黑名单、提取返回、CIDR 判定四处同口径，IPv4 文本输出稳定；真实 IPv6 地址原样保留 |
| M. 仅在 `ip_in_cidr` 中归一映射地址 | 只修 CIDR | 不采用：精确代理条目、精确黑名单条目与提取返回值仍失配，问题会在别处复现 |
| N. 把 IPv4 映射地址当作跨族拒绝 | 保持现状并文档化 | 不采用：双栈部署下代理与封禁能力直接失效，且 `ssrf.rs` 已有映射地址归一先例 |

## 4. 落地

### F1 前端 `utils/paging.ts` 显式 maxRows 小上限生效

- `normalizeMaxRows` 对有限显式值改为 `Math.max(1, Math.floor(value))`；非有限值仍回 `Math.max(pageSize, FETCH_ALL_MAX_ROWS)` 默认硬上限。函数注释补充 b520 判据。
- `paging.test.ts` 新增"显式 maxRows 小于 pageSize ⇒ 按硬上限截断，不被抬回整页"：`pageSize: 100, maxRows: 5` 只请求一次、返回前 5 行、`total: 500`、`truncated: true`。

### F2 前端 `utils/slugFilename.ts` Unicode Alphabetic 口径对齐

- 保留字符判断由 `\p{L}` 与 `\p{N}` 并集改为 `\p{Alphabetic}` 与 `\p{N}` 并集；模块头注释记录与 Rust `char::is_alphanumeric` 的精确对应关系。
- `slugFilename.test.ts` 新增 Other_Alphabetic 用例：`कि`（U+0915 + U+093F）与 `ก\u0e31`（U+0E01 + U+0E31）完整保留；`a\u0301b` 中 U+0301 仍折叠为 `a-b`。

### F3 后端 `common/contact.rs` 多 `@` 邮箱拒绝

- `is_valid_email` 切出 `domain` 后增加 `if domain.contains('@') { return false; }`，并更新函数注释"仅一个 `@` 且不在首尾"。
- `account_email_is_strict` 新增 `a@b@example.com`、`a@@example.com`、`a@example.com@evil.com` 三个拒绝断言。

### F4 后端 `common/redact.rs` 百分号编码查询键进入脱敏

- `is_query_key_char` 增加 `%`，让 `access%5Ftoken`、`x%20y` 等编码键完整扫描到 `=` 并进入值遮蔽分支。
- `query_values_are_redacted_in_free_text` 新增编码键断言：`GET /a?access%5Ftoken=SECRET&x%20y=2 failed` 变为 `GET /a?access%5Ftoken=***&x%20y=*** failed`。

### F5 后端 `utils/ip.rs` IPv4 映射 IPv6 归一

- 新增 `canonical_ip`：`IpAddr::V6` 若 `to_ipv4_mapped()` 命中则转成 `IpAddr::V4`，否则保留；`extract_client_ip` 对 peer、XFF 候选、最左侧可信项、X-Real-IP 统一归一后返回。
- `is_trusted_proxy`、`ip_matches_entry`、`ip_in_cidr` 都先归一再做精确或 CIDR 匹配，条目里的映射写法与 IPv4 写法互通。
- 测试新增 `test_ipv4_mapped_ipv6_matches_ipv4_proxy_rules`（映射 peer 命中 `10.0.0.0/8` 与精确 `10.0.0.1`，XFF 提取返回 `203.0.113.5`，无转发头返回 `10.0.0.1`）以及黑名单用例（映射 IP 命中 IPv4 精确与 `/24`，IPv4 IP 命中映射条目）。

### F6 判据与验证口径

- 前端核心变化测试 3 文件 **25 tests passed**（paging 10、slugFilename 8、pageSizeLimit.guard 7）；合并影响面 4 文件 **40 tests passed**（再加 useRemoteOptions 15）；提交后复跑 4 文件 **40 tests passed**。
- 后端定向 5 组过滤 **51 tests passed**（contact 11、redact 20、ip 6、contact_format_guard 5、outbound_error_body 9）。
- 整仓全量测试按"每十轮一次"约定本轮未跑。

## 5. 验证

| 命令 | 结果 |
| ----------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| 前端定向 `npx vitest run`（核心 3 文件） | **3 files / 25 tests passed** |
| 前端影响面 `npx vitest run`（4 文件，含 useRemoteOptions） | **4 files / 40 tests passed** |
| 前端提交后复跑 `npx vitest run`（4 文件） | **4 files / 40 tests passed** |
| 前端 `npx prettier` 与 `npx eslint --max-warnings=0`（4 个改动文件） | PASS；0 errors / 0 warnings |
| `npx vite build` | PASS；**3676 modules transformed**，25.67s |
| `node scripts/check-perf-budget.mjs` | PASS：首屏 JS 438.7/480KB、首屏 CSS 36.6/40KB、全部 JS 1909.6/1950KB、单 chunk 258.1/300KB、全部 CSS 114.3/120KB、单图 126.4/140KB、字体 0/100KB、第三方脚本 0/0、图标目录与布局树首屏命中 0 |
| 后端 `cargo fmt -- --check` | PASS |
| 后端 `cargo test --lib common::contact::tests` | **11 tests passed**（含多 `@` 用例） |
| 后端 `cargo test --lib common::redact::tests` | **20 tests passed**（含编码查询键用例） |
| 后端 `cargo test --lib utils::ip::` | **6 tests passed**（含映射地址代理/黑名单/提取用例） |
| 后端 `cargo test --lib handler::contact_format_guard::` | **5 tests passed**（严版函数形状锁） |
| 后端 `cargo test --lib common::outbound_error_body::` | **9 tests passed**（脱敏下游接线） |
| 后端编译警告 | 定向测试日志未见 warning 或 error |
| 文档门禁 | 写文档后执行 `python scripts\run-gates.py --only doc` 与 11 把手工文档守卫，结果见 §8 |
| 全量测试 | 按"每十轮一次"约定本轮仅跑变化面与影响面，未跑全量 |

## 6. 同类横向检索

| 维度 | 检索键 | 命中与判定 |
| -------------------------- | ------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| 分页硬上限 | `fetchAllPages`、`maxRows`、`normalizeMaxRows`、`SERVER_MAX_PAGE_SIZE` | 全仓全量分页唯一入口为 `utils/paging.ts`，调用方均走 `fetchAllPages`；守卫 `pageSizeLimit.guard.test.ts` 7 项通过，无第二套 maxRows 归一实现 |
| 文件名 slug | `slugifyFilename`、`sanitize_filename`、`is_alphanumeric`、`\\p{L}` | 前端 slug 仅 `utils/slugFilename.ts` 一处、后端录制导出仅 `op_recording::sanitize_filename` 一处；JS 端已改为 `\p{Alphabetic}` 与 `\p{N}`，后端 `char::is_alphanumeric` 语义不变，两端对齐 |
| 邮箱校验 | `is_valid_email`、`ensure_contact_email`、`is_valid_recipient_email` | 严版单源仅 `common/contact.rs::is_valid_email`，消费方用户导入/资料与联系邮箱校验经同一函数；通知收件邮箱宽松版本刻意分离并仍由跨仓镜像守卫钉住，未改 |
| 查询值脱敏 | `redact_query_values`、`is_query_key_char`、`percent_decode_key_bytes` | `is_query_key_char` 仅自由文本脱敏一处使用；编码键判定统一走百分号字符；`sanitize_oper_url` 与遥测 URL 的敏感键解码判定保持独立且测试通过 |
| IP 代理与黑名单 | `trusted_proxies`、`is_trusted_proxy`、`ip_matches_entry`、`extract_client_ip`、`to_ipv4_mapped` | 代理白名单与登录黑名单两个入口均收敛到 `utils/ip.rs` 的 `canonical_ip` 归一；`ssrf.rs` 既有映射地址防护未受影响，`tenant_host`/`sso`/中间件调用点自动获得一致行为 |

## 7. 已知边界

- `normalizeMaxRows` 显式 `maxRows <= 0` 或小数向下取整到 0 时按有限正整数下限 1 归一（沿用 b510 正整数口径），非有限值仍按默认硬上限与 pageSize 取大；显式小上限按真实值截断。
- `slugFilename` 对齐的是 Rust `char::is_alphanumeric` 的 Alphabetic 与 Numeric 派生属性；普通组合附标（非 Other_Alphabetic 的 Mark）两端仍折叠为 `-`，未扩大为全部 Mark。
- `is_valid_email` 本轮只新增多 `@` 拒绝，未收紧 local/domain 的全部 RFC 字符白名单，保持既有合法数据兼容面。
- `redact_query_values` 的键字符集新增 `%` 后，所有以百分号编码键出现的查询参数都会遮蔽值；键名本身仍原样保留，畸形百分号转义按字面字符参与扫描。
- `ip.rs` 归一仅针对标准 IPv4 映射 IPv6 段 `::ffff:0:0/96`；真实 IPv6 地址（含 `2001:db8::/32` 等）保持 IPv6 精确/CIDR 与输出文本不变。
- 按约定本轮不跑全量测试套件，后端仅跑 5 组定向 lib 测试过滤；前端跑 4 个变化面与影响面测试文件。

## 8. 提交、悬挂提交与 graphify

- 前端提交：`c9489d4cf2f2de39cde8ecac24ad1b63ae5e1db2` `fix(frontend,b520): honor maxRows cap and align Unicode Alphabetic filename slug`（4 文件，+27/−3，树 `52aba68ff8ba9680a4cbdf9e6fb80390d8d7c84a`）。
- 后端提交：`8d2f383b4fa771eccdc019e910fcf9d7b1ef0869` `fix(backend,b520): reject multi-at email, redact encoded query keys, canonicalize mapped IPv4`（3 文件，+79/−16，树 `7b4b9b4235baf85303c7fe995d899941a0e72d37`）。
- 悬挂提交：前端提交时 `lint-staged` 留下 1 枚 pre-commit 备份 `f65924ec2ba27a29fb99ad35cdc9bbf78a09a7c6`（树 `52aba68ff8ba9680a4cbdf9e6fb80390d8d7c84a` 与最终提交 `c9489d4c` 逐字节相同）；已造归档 wrapper `33a99364b3097629d70cfb7e204709f3908a01b2`（父提交为旧 wrapper `e51789aab91a4296b36508d9909962828800fa2c` 与本备份）接入 `refs/archive/lint-staged-backups`，baseline `archived` 与 `dispositions` 登记后执行 `--update-baseline`。后端提交未触发 lint-staged 备份，后端无新增悬挂。
- 文档门禁：`python scripts\run-gates.py --only doc` **7 把全 PASS**（docgate 52.3s、dupdoc 1.1s、docdeltasynth 7.6s、docdelta 0.6s、metricsdoc 0.6s、docnumsynth 1.6s、docnum 0.2s，共 64.0s）；11 把手工文档守卫（md_table_guard、doc_heading_guard、doc_entry_glue_scan --gate、doc_dup_guard --gate、md_surface --consistency、doc_delta_guard、doc_baseline_check --gate、n_claim_check、doc_num_guard、n_ref_check --gate、eol_discipline）全部 **EXIT=0**；回填本段后复跑仍全绿。
- 根仓文档首次提交：`41dcf590a86a14ec423736c1b4be486097f215cf` `docs(b520): record pagination cap, filename alphabet, email, redaction and mapped IP batch`（本台账 + `CHANGELOG.md` + `docs/optimization/dangling-audit-baseline.json` + 前端子模块指针 `c9489d4c` + 后端子模块指针 `8d2f383b`，5 文件 +228/−67，树 `530c1421372300bb4ae0bccedb6423de068f2ba9`）；本段实测值回填后再做一次根仓文档提交。
- graphify：根仓首次提交后执行 `graphify update .`，增量重提取 **21/2710** 个扫描文件（AST 缓存 0/55，55 枚未缓存文件全部重提取），重建 **44824 nodes / 94249 edges / 1670 communities**（b519 为 44801 / 94193 / 1646）；435 个已保存标签，246 个社区按 hub 重命名；warning 为 2 个 `.sql` 缺 `tree_sitter_sql`、55 个无受支持扩展名文件跳过，以及 `stepby-vue/src/utils/slugFilename.test.ts` 1 个代码文件被当前提取器判为无符号；`graphify-out/graph.json` **49,889,267 bytes**，产物被 `.gitignore` 忽略，不入库。
- 只读悬挂审计：`python scripts\dangling_audit.py` 输出根仓 **11**、前端 **26**、后端 **4**，合计 **41 枚**；归档引用逐枚覆盖 **343 枚**；无新增不可达提交，审计绿灯。

## 9. 文件清单

- 修改：`stepby-vue/src/utils/paging.ts`
- 修改：`stepby-vue/src/utils/paging.test.ts`
- 修改：`stepby-vue/src/utils/slugFilename.ts`
- 修改：`stepby-vue/src/utils/slugFilename.test.ts`
- 修改：`stepby-axum/src/common/contact.rs`
- 修改：`stepby-axum/src/common/redact.rs`
- 修改：`stepby-axum/src/utils/ip.rs`
- 新增：`docs/optimization/quality-batch-520-2026-12-16.md`
- 修改：`CHANGELOG.md`
- 修改：`docs/optimization/dangling-audit-baseline.json`