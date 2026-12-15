# 质量批次 b521 — Quartz 周字段与年份步长、归属地映射 IP、验证码兜底同源与遥测编码查询键

- 日期：2026-12-16
- 起点：根 `ffa36c8a` / 前端 `c9489d4c` / 后端 `8d2f383b`（三仓 clean）
- 性质：Quartz 数字周字段整体错后一天、年份步长无法展开、归属地查询未归一 IPv4 映射 IPv6 与未指定地址；验证码兜底给 code 补图片里不存在的字符；前端遥测自由文本脱敏遗漏百分号编码查询键

## 1. 扫描取证

本轮继续扫描前端共享 utils/composables 与后端 common/utils 公共模块，重点核对“前端 Crontab 选出的星期与后端实际触发日是否一致”“Quartz 年份步长能否被 croner 解析”“归属地查询与 b520 的映射 IP 归一是否同口径”“验证码兜底是否与图片同源”“前端遥测脱敏与后端自由文本脱敏是否同口径”：

| 扫描面 | 结果 | 判定 |
| ------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `stepby-vue/src/components/Crontab/index.vue`、`CronField.vue`、`result.vue` | 数字周选项按 Quartz 口径 1=周日、2=周一…7=周六；生成表达式日/周互斥时带 `?`，预览用 `getDay()+1` 按同一口径推算 | 前端生成和预览都是 Quartz 语义 |
| `stepby-axum/src/common/cron_compat.rs::normalize_quartz_cron` | 只把日/周 `?` 换成 `*` 并展开步长，周字段数字原样交给 croner | croner 数字是 0/7=周日、1=周一…6=周六，Quartz 的 2（周一）落到周二，所有数字周字段整体错一天 |
| `stepby-axum/src/common/cron_compat.rs::field_max` | 周/年字段上限都写死为 7；年步长 `2026/2` 不满足 `max >= n` 而原样保留 | croner 拒绝单值步长，前端年份“从 2026 年起每 2 年”生成 `2026/2` 后无法保存/启用 |
| `stepby-axum/src/utils/ip_location.rs::locate`、`is_private_ip` | 直接解析 `IpAddr` 后只按 IPv4/IPv6 分支判内网；未处理 `::ffff:0:0/96` 映射与 `0.0.0.0`/`::` | 双栈映射内网地址被判公网并走 IPv6 查询，无法返回“内网IP”；与 b520 在 `utils/ip.rs` 的 canonical_ip 口径分叉 |
| `stepby-axum/src/utils/captcha.rs::generate_captcha` | 重试 20 次仍不足 5 位时向 `code` 随机补字符，但图片未追加对应字符 | 图片里没有补齐字符，用户按图输入必然验证失败；属于假兜底 |
| `stepby-vue/src/utils/telemetrySanitize.ts::QUERY_PAIR_RE` | 查询键字符集 `[A-Za-z0-9_.\-[\]]+` 不含 `%`；`?access%5Ftoken=SECRET` 在 `=` 前停止匹配 | 错误/遥测自由文本里的百分号编码凭据值原样泄漏；与 b520 后端 `common/redact.rs` 已修复口径不一致 |
| 前端 `utils/emailRecipients.ts` 与后端 `sys_report_service::is_valid_recipient_email`（候选复核） | 通知收件邮箱宽松判据仍允许 `a@b@c`，跨仓镜像守卫明确钉住；b520 改的是 `common/contact.rs::is_valid_email` 严版 | 宽松与严版双语义为既定契约，非缺陷，不改 |
| 后端 `pwd_policy`/`config_policy`/`soft_delete_key`/`soft_delete_policy`/`perm_format`/`data_scope`（候选复核） | 扫描策略归一、软删键、权限格式与数据范围模块，边界注释与测试完整 | 未发现确定缺陷，不改 |

## 2. 缺陷取证

- 前端任务页通过 Crontab 组件生成 Quartz 表达式：选择“每周一”（数字 2）时表达式为 `0 0 0 ? * 2`，右侧预览按 `getDay()+1` 算周一；后端 `normalize_quartz_cron` 只去掉 `?`，最终 `0 0 0 * * 2` 交给 croner，而 croner 默认 2=周二，真实触发日比用户选择和预览晚一天。范围、列表、步长、`#` 序数、`L` 末尾写法都需要同步换算，且 `#` 后的序数和 `/` 后的步长不是星期数字，不能一起减一。
- 年份步长：前端 Crontab 年字段允许“开始年份/间隔”，输出 `2026/2`；`field_max(6)` 返回 7，`2026 > 7` 不展开，croner 解析单值步长时报错；同时周字段步长上限在 Quartz 转成 0..=6 后若仍取 7 会把周日 7 重新混入区间。
- 归属地：双栈监听下 IPv4 客户端可能以 `::ffff:10.0.0.1` 形态进入 `IpLocator::locate`；旧 `is_private_ip` 的 V6 分支只判回环/链路本地/ULA，返回 false，随后 xdb 的 IPv4 查询与 mmdb 映射查询都拿不到 IPv4 结果；`0.0.0.0`/`::` 未指定地址也未被当作保留地址。
- 验证码：captcha 1.0 字体缺字时 `add_char` 静默跳过。旧实现重试后若仍不足 5 位，随机补进 `code` 但不重绘图片，验证码明文与图片不一致；这违反“code 与图片严格同源”，属于假功能兜底。
- 遥测脱敏：前端 `redactTelemetryText` 对所有查询对的值替换为 `***`，但键扫描字符集不含 `%`，编码键 `access%5Ftoken`、`refresh%5Ftoken` 因 `%` 处不匹配 `=` 而整对跳过；b520 后端自由文本脱敏已把 `%` 纳入键字符集，前端同链路遗漏。

## 3. 方案比较

| 方案 | 做法 | 结论 |
| ----------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| A. 仅对带 `?` 的 Quartz 表达式平移周字段数字，带上下文换算 | 字段带 `?` 时把周字段数字 1..=7 减一为 0..=6；跳过 `/` 步长与 `#` 序数；不带 `?` 的表达式保持 croner 语义 | **采用**：前端所有星期选择都有 `?`，映射后触发日与预览一致；默认 `0 0 4 * * 2`（文档语义周二）等纯 croner 表达式不变 |
| B. 全局启用 croner 的 `alternative_weekdays(true)` | 所有表达式按 Quartz 周数字解析 | 不采用：会把默认配置 `0 0 4 * * 2` 从周二改成周一，破坏已有非 Quartz 调度与注释契约 |
| C. 前端改成 0=周日、1=周一…6=周六 | 只改前端输出 | 不采用：现有已保存 Quartz 任务、种子任务与接口调用方仍是 Quartz 数字；后端必须兼容存量数据 |
| D. 直接给 croner 传递原字符串并逐项特判 | 手工枚举星期字符串 | 不采用：范围/列表/步长/`#`/`L` 组合多，逐项特判易漏；统一在归一阶段按 token 处理更小且可测 |
| E. 年字段上限取 croner 的 5000，周字段按归一后上限取 6，`N==max` 收敛为单值 | 对齐 croner 年份上限与 0..=6 周区间 | **采用**：`2026/2` 展开为 `2026-5000/2` 可解析并正确命中 2026-01-01；`7/2` 转成 `6/2` 后收敛为 `6` 不引入周日 |
| F. 年字段上限取 9999 或跳过展开直接拒绝 | 更宽或直接拒绝步长 | 不采用：croner 年份上限为 5000，9999 仍会被拒；直接拒绝损失合法年份步长能力 |
| G. `ip_location` 复用 `utils::ip::canonical_ip`，解析后统一判定与查询 | 把 `canonical_ip` 提升为 `pub(crate)`，定位入口先解析归一再判内网，查询用规范化文本；补充未指定地址 | **采用**：与 b520 代理/黑名单口径同源，映射内网地址返回“内网IP”，映射公网地址不被误判且以 IPv4 查 xdb/mmdb |
| H. 在 `ip_location` 内复制一份映射判断 | 不暴露 `canonical_ip` | 不采用：两套归一逻辑未来会再次分叉 |
| I. 把 `is_private_ip` 扩到全部 IANA 保留段（文档/组播等） | 扩大内网判定范围 | 不采用：本轮只补映射地址与未指定地址，避免改变公网文档段的既有归属地展示；SSRF 已有独立完整阻断表 |
| J. 验证码整轮重新生成最多 3 轮，极端兜底返回实际渲染字符 | 仅当整轮仍不足 5 位时换新 captcha；绝不给 code 补图片外字符 | **采用**：正常路径仍稳定 5 位，异常路径 code 与图片同源，不再制造必然失败的假验证码 |
| K. 验证码不足 5 位时直接 panic 或返回空 | 强制暴露字体问题 | 不采用：登录接口会 500 或返回空验证码，影响可用性；同源短码与重试更稳妥 |
| L. 前端遥测键字符集加入 `%` | 与后端 `redact` 同样把编码键扫描到 `=` | **采用**：所有查询对值统一替换为 `***`，编码键与畸形百分号转义按字面参与扫描，幂等性保持 |
| M. 遥测只对敏感键名做解码判断再遮蔽 | 白名单过滤 | 不采用：前端遥测契约是遮蔽文本中所有查询值，白名单会引入另一套敏感键表并漏掉业务参数 |

## 4. 落地

### F1 后端 `common/cron_compat.rs` Quartz 周字段数字换算

- 新增 `convert_quartz_dow_numbers`：仅对带 `?` 的 Quartz 日/周表达式生效，把周字段数字 1..=7 减一为 croner 的 0..=6；`/` 后的步长与 `#` 后的序数保持原值，英文星期名原样保留。
- `normalize_quartz_cron` 先做数字换算再展开步长；Quartz 周字段步长上限按归一后的 6 计算，`N==max` 收敛为单值；不含 `?` 的表达式（如 `0 0 4 * * 2`）保持 croner 数字语义不变。
- 测试更新 `0 0 0 ? * 1` 期望为 `0 0 0 * * 0`；新增 11 组归一断言（列表/区间/`#`/`L`/步长/名字）与下一次触发日断言（2026-06-14 周日之后 `2` 命中 2026-06-15 周一）。

### F2 后端 `common/cron_compat.rs` 年字段步长上限

- `field_max` 年字段上限由 7 改为 croner 的 5000；`2026/2` 展开为 `2026-5000/2` 并可解析，下一次触发命中 2026-01-01。
- 仍保留非法步长（`0/abc`、`*/0`）由 croner 拒绝的测试。

### F3 后端 `utils/ip.rs` 与 `utils/ip_location.rs` 映射/未指定地址归一

- `utils::ip::canonical_ip` 提升为 `pub(crate)`；`IpLocator::locate` 先 trim 解析并归一，非法输入返回空；内网判定复用 `is_private_addr`，查询用规范化文本走 xdb/mmdb。
- `is_private_addr` 补充 `0.0.0.0` 与 `::` 未指定地址为保留地址；IPv4 映射 IPv6 经 `canonical_ip` 后按 IPv4 规则判定。
- 测试新增映射内网（10/127/192.168/100.64）返回 true、映射公网 `::ffff:8.8.8.8` 返回 false、`0.0.0.0`/`::` 返回 true，以及 `locate` 对内网映射返回“内网IP”、公网映射返回空。

### F4 后端 `utils/captcha.rs` 兜底同源

- `generate_captcha` 抽出 `CHARSET`/`TARGET_LEN`/`MAX_ROUNDS`/`MAX_RETRIES_PER_ROUND`；每轮循环补充字符至 5 位；整轮不足 5 位或图片编码失败则重新生成，最多 3 轮。
- 极端兜底保存最后一轮实际渲染的 `code` 与 `img_base64`，不再向 `code` 填充图片里没有的随机字符；成功路径仍返回 5 位 code 与 uuid。

### F5 前端 `utils/telemetrySanitize.ts` 编码查询键遮蔽

- `QUERY_PAIR_RE` 键字符集加入 `%`，注释说明覆盖 `access%5Ftoken` 等编码键；值与键仍按查询对遮蔽为 `***`。
- `telemetrySanitize.test.ts` 新增两组百分号编码键用例（`access%5Ftoken=SECRET&pageNum=1`、`refresh%5Ftoken=TOK&x=1`）。

### F6 判据与验证口径

- 前端核心 `telemetrySanitize.test.ts` **13 tests passed**；影响面 3 文件 **35 tests passed**（telemetrySanitize 13、frontendErrorReporter 16、emailMirror.guard 6）；Crontab 语义 `useCron.test.ts` **38 tests passed**。
- 后端定向 7 组过滤 **37 tests passed**（cron_compat 11、utils::ip_location 7、utils::captcha 2、utils::ip 5、test_calc_next_valid_time 3、next_valid_time 5、test_validate_cron 4）。
- 整仓全量测试按“每十轮一次”约定本轮未跑；宽过滤 `ip_location` 命中的 7 个 Redis 集成用例因本机无 Redis 连接超时失败，不计入变化面结论，已改用单元过滤全部通过。

## 5. 验证

| 命令 | 结果 |
| --------------------------------------------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| 前端定向 `npx vitest run src/utils/telemetrySanitize.test.ts` | **1 file / 13 tests passed** |
| 前端影响面 `npx vitest run`（3 文件：telemetrySanitize、frontendErrorReporter、emailMirror.guard） | **3 files / 35 tests passed** |
| 前端日程语义 `npx vitest run src/composables/useCron.test.ts` | **1 file / 38 tests passed** |
| 前端 `npx prettier --check` 与 `npx eslint --max-warnings=0`（2 个改动文件） | PASS；0 errors / 0 warnings |
| `npx vite build` | PASS；**3676 modules transformed**，25.00s |
| `node scripts/check-perf-budget.mjs` | PASS：首屏 JS 438.7/480KB、首屏 CSS 36.6/40KB、全部 JS 1909.7/1950KB、单 chunk 258.1/300KB、全部 CSS 114.3/120KB、单图 126.4/140KB、字体 0/100KB、第三方脚本 0/0、图标目录与布局树首屏命中 0 |
| 后端 `cargo fmt -- --check` | PASS |
| 后端 `cargo test --lib cron_compat` | **11 tests passed**（周字段换算、触发日、年份步长、非法步长） |
| 后端 `cargo test --lib utils::ip_location::tests` | **7 tests passed**（含映射内网/公网、未指定地址、locate 同源） |
| 后端 `cargo test --lib utils::captcha::tests` | **2 tests passed**（长度与字符集） |
| 后端 `cargo test --lib utils::ip::tests` | **5 tests passed**（b520 映射代理/黑名单回归） |
| 后端 `cargo test --lib test_calc_next_valid_time` | **3 tests passed** |
| 后端 `cargo test --lib next_valid_time` | **5 tests passed** |
| 后端 `cargo test --lib test_validate_cron` | **4 tests passed** |
| 后端定向测试日志 | 未见 warning 或 error（除宽过滤 Redis 环境超时日志） |
| 文档门禁 | 写文档后执行 `python scripts\run-gates.py --only doc` 与 11 把手工文档守卫，结果见 §8 |
| 全量测试 | 按“每十轮一次”约定本轮仅跑变化面与影响面，未跑全量 |

## 6. 同类横向检索

| 维度 | 检索键 | 命中与判定 |
| ---------------------- | ------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Cron 归一与消费 | `normalize_quartz_cron`、`parse_cron`、`validate_cron`、`next_valid_time_with` | 归一入口仅 `common/cron_compat.rs` 一处；调度装载、校验与 API 侧下次时间都走 `parse_cron`/`normalize_quartz_cron`，相关 `cron_compat`、`test_validate_cron`、`test_calc_next_valid_time`、`next_valid_time` 共 23 tests 通过 |
| 归属地内网判定 | `is_private_ip`、`canonical_ip`、`IpLocator::locate` | 归属地判定仅 `utils/ip_location.rs` 一处；代理白名单与黑名单已在 b520 使用 `utils::ip::canonical_ip`，本轮提升为 `pub(crate)` 复用；`ssrf.rs` 既有映射地址阻断独立且测试保持通过；所有 `state.ip_locator.locate` 调用点自动获得一致行为 |
| 百分号编码键脱敏 | `redact_query_values`、`QUERY_PAIR_RE`、`sanitize_oper_url`、`sanitize_telemetry_page_url` | 后端自由文本脱敏 b520 已纳入 `%`；前端自由文本脱敏本轮补齐；`sanitizePageUrl` 用 `URLSearchParams` 解码键后判定，URL 路径不受影响；全仓无第二处前端自由文本查询值脱敏 |
| 验证码生成 | `generate_captcha`、`CaptchaResult`、`captcha::tests` | 验证码生成仅 `utils/captcha.rs` 一处，登录/注册接口都经 `auth_service` 调用该函数；兜底已与图片同源，测试通过 |
| 跨仓邮箱镜像 | `is_valid_recipient_email`、`emailMirror.guard` | 前端镜像仍是宽松通知收件判据，跨仓守卫 6 tests 通过；b520 严版邮箱修复未受影响 |

## 7. 已知边界

- Quartz 周字段数字换算只在表达式含 `?` 时启用；不带 `?` 的表达式按 croner 数字语义保留（默认 `0 0 4 * * 2` 仍为周二），英文星期名不做换算；`#` 后序数与 `/` 后步长原样保留；Quartz 周字段的 0 与 8 以上非法值原样交给 croner 拒绝。
- 年字段上限取 croner 的 5000；早于该上限的年份步长会展开到 5000，超出部分由 croner 自然截断；`N==max` 的步长收敛为单值，语义等价。
- 归属地本轮只新增 IPv4 映射 IPv6 归一与 `0.0.0.0`/`::` 保留判定，未把文档段/组播等全部 IANA 特殊段纳入“内网IP”展示；映射归一仅针对标准 `::ffff:0:0/96`，真实 IPv6 地址保持 IPv6 查询。
- 验证码正常路径保持 5 位；只有字体/编码器异常导致 3 轮重试仍不足时才返回实际渲染的短码，code 与图片始终同源，不伪造补齐字符。
- 遥测脱敏把 `%` 纳入查询键字符后，形如 `?a%zz=1` 的畸形百分号键也会整对遮蔽值；键名本身保持原样，文本幂等性不变。
- 按约定本轮不跑全量测试套件，后端跑 7 组定向 lib 测试过滤；前端跑 4 个变化面与影响面测试文件。

## 8. 提交、悬挂提交与 graphify

- 前端提交：`b6bc294b01e956475c4f82c40160c18b043a30e5` `fix(frontend,b521): redact percent-encoded query keys in telemetry text`（2 文件，+11/−2，树 `51b9dbef745b9f60c90a420fe304ab60b9618c09`）。
- 后端提交：`e4fde660d75b1b0fa2d30b73f2540d32f3897ef3` `fix(backend,b521): align Quartz weekday/year cron, canonicalize location IPs, keep captcha code image-sourced`（4 文件，+196/−65，树 `76b4a3b908e9381f83ab732939fe936b8ca4afe7`）。
- 悬挂提交：前端提交时 `lint-staged` 留下 1 枚 pre-commit 备份 `da4970b72aa9617dbb181027b29d23795dea8cd0`（树 `51b9dbef745b9f60c90a420fe304ab60b9618c09` 与最终提交 `b6bc294b` 逐字节相同）；已造归档 wrapper `f98afef4095a12443d1a019fefc736f51452ce9f`（父提交为旧 wrapper `33a99364b3097629d70cfb7e204709f3908a01b2` 与本备份）接入 `refs/archive/lint-staged-backups`，baseline `archived` 与 `dispositions` 登记后执行 `--update-baseline`。后端提交未触发 lint-staged 备份，后端无新增悬挂。
- 文档门禁：写文档后执行 `python scripts\run-gates.py --only doc` **7 把全 PASS**（docgate 7.1s、dupdoc 0.8s、docdeltasynth 7.5s、docdelta 0.5s、metricsdoc 0.6s、docnumsynth 1.6s、docnum 0.2s，共 18.3s）；11 把手工文档守卫（md_table_guard、doc_heading_guard、doc_entry_glue_scan --gate、doc_dup_guard --gate、md_surface --consistency、doc_delta_guard、doc_baseline_check --gate、n_claim_check、doc_num_guard、n_ref_check --gate、eol_discipline）全部 **EXIT=0**；回填本段后复跑仍全绿。
- 根仓文档首次提交：`8288677cc9c8e47f13244c5518ddfb22ad7e5a10` `docs(b521): record cron weekday/year, location IP, captcha fallback and telemetry redaction batch`（本台账 + `CHANGELOG.md` + `docs/optimization/dangling-audit-baseline.json` + 前端子模块指针 `b6bc294b` + 后端子模块指针 `e4fde660`，5 文件 +170/−4，树 `36ae43e9dca1009d8c226f3ef8c286eb43520a59`）；本段实测值回填后再做一次根仓文档提交。
- graphify：根仓首次提交后执行 `graphify update .`，增量重提取 **20/2711** 个扫描文件（AST 缓存 0/56，56 枚未缓存文件全部重提取），重建 **44851 nodes / 94220 edges / 1615 communities**（b520 为 44824 / 94249 / 1670）；433 个已保存标签，258 个社区按 hub 重命名；warning 为 55 个无受支持扩展名文件跳过、2 个 `.sql` 缺 `tree_sitter_sql`，以及 `stepby-vue/src/utils/telemetrySanitize.test.ts` 1 个代码文件被当前提取器判为无符号；`graphify-out/graph.json` **49,816,365 bytes**，产物被 `.gitignore` 忽略，不入库。
- 只读悬挂审计：`python scripts\dangling_audit.py` 输出根仓 **11**、前端 **26**、后端 **4**，合计 **41 枚**；归档引用逐枚覆盖 **344 枚**；baseline 已登记 b521 备份（archived 344、dispositions 410）；无新增不可达提交，审计绿灯。

## 9. 文件清单

- 修改：`stepby-vue/src/utils/telemetrySanitize.ts`
- 修改：`stepby-vue/src/utils/telemetrySanitize.test.ts`
- 修改：`stepby-axum/src/common/cron_compat.rs`
- 修改：`stepby-axum/src/utils/captcha.rs`
- 修改：`stepby-axum/src/utils/ip.rs`
- 修改：`stepby-axum/src/utils/ip_location.rs`
- 新增：`docs/optimization/quality-batch-521-2026-12-16.md`
- 修改：`CHANGELOG.md`
- 修改：`docs/optimization/dangling-audit-baseline.json`