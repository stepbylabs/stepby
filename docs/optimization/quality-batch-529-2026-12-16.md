# 质量批次 b529 — URL 反斜杠显式 authority 绕过、报表收件邮箱空白/控制字符放行

- 日期：2026-12-16
- 起点：根 `87f8ccf5` / 前端 `8277b7c4` / 后端 `412906dd`（三仓 clean）
- 性质：HTTP(S) URL 校验拒绝列表漏掉反斜杠，WHATWG 解析器静默归一导致畸形地址通过配置期校验（P1 输入校验/URL 边界）；报表订阅收件邮箱只拒半角空格，Tab/CR/LF 等空白与控制字符可入库并进入 SMTP 收件链路（P1 输入校验/邮件头安全）

## 1. 扫描取证

本轮复扫后端 `common`、报表服务与前端 `utils`，重点复核共享 URL/文本/持久化校验器、下载脱敏工具与跨仓镜像契约：

| 扫描面 | 结果 | 判定 |
| ---------------------------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| 后端 `common/url_check.rs::has_explicit_authority` 与 `parse_http_url` | 只拒绝 authority 起始的 `/`、`?`、`#`，未拒绝反斜杠；WHATWG 特殊协议把 `\` 当 `/`，`http://\evil.com`、`http://\@evil.com`、`https://\evil.com/path` 均被接受并解析为 host `evil.com`，`http://evil.com\@attacker.com` 被解析为 host `evil.com` 加路径 `//@attacker.com` | 确认真实缺陷（P1，输入校验）：b524 要求显式 `//authority` 且不得靠 WHATWG 静默归一，反斜杠绕过该约束，WebHook/SSO/Settings/WebAuthn origin 共用入口全部受影响 |
| 后端 `service/sys_report_service.rs::is_valid_recipient_email` | 只判 `!email.contains(' ')`，`a\tb@example.com`、`a@example.com\r\nBcc: evil@example.com` 均判合法；文档口径写的是“无空白”，实现漏掉全部其他空白与控制字符 | 确认真实缺陷（P1，输入校验/邮件头安全）：订阅保存成功但地址可能无法投递，或把 CR/LF 带进 SMTP 收件头链路 |
| 前端 `utils/emailRecipients.ts::isRecipientValid` | 镜像实现同样只查 `!email.includes(' ')`；跨仓用例表也没有 Tab/CRLF 反例 | 确认真实缺陷（P1，镜像契约）：前后端同时放过空白/控制字符，需要与后端同批修改并同步共享用例表 |
| 后端 `common/redact.rs`、`disk_space.rs`、`cleanup_range.rs`、`raw_cell.rs` | 复核路径折叠、查询值脱敏、遥测地址截断、磁盘余量放大/挂载点匹配、清理区间成对校验、裸 SQL 单元格局限与计数 | 未发现新的确定缺陷；既有边界与文档一致，不改动 |
| 后端 `common/soft_delete_key.rs`、`http_download.rs`、`idempotency_slot.rs`、`ws_queue.rs`、`yn_status.rs`、`double_opt.rs`、`clear_fields.rs`、`order_num.rs`、`json_text.rs`、`fold_scan.rs`、`service/op_recording.rs` | 复核软删键幂等、下载文件名净化、幂等槽位、WS 队列、yn 状态闸、三态反序列化、显式清空、排序号边界、JSON 文本通道与折叠扫描 | 未发现新的确定缺陷；`op_recording` 文件名截断形态与前端一致，保持既有口径 |
| 前端 `utils/paging.ts`、`queryUrl.ts`、`slugFilename.ts`、`csv.ts`、`clearFields.ts`、`webhookSubscription.ts`、`recyclePolicy.ts`、`passwordRule.ts`、`oauth.ts`、`redirect.ts`、`telemetrySanitize.ts`、`blobError.ts`、`saveHttpBlob.ts`、`sessionToken.ts`、`webStorage.ts` | 与后端分页/导出/清空/脱敏/下载/重定向/存储降级口径交叉复核 | `emailRecipients.ts` 之外未发现新的确定缺陷；保持零改动 |

## 2. 缺陷取证

- URL 反斜杠绕过显式 authority：`has_explicit_authority` 在剥离 `scheme://` 后只检查剩余串不以 `/`、`?`、`#` 开头，未检查 `\`。Rust `url` crate 遵循 WHATWG 特殊协议规则，解析前会把 `\` 当作路径分隔符：`http://\evil.com` 的 authority 为空但路径以 `/` 开头时被静默归一为 `http://evil.com/`，从而被 `parse_http_url` 接受；`http://evil.com\@attacker.com` 则在 `evil.com` 处截断 authority，把 `@attacker.com` 塞进路径。配置保存的是带反斜杠的原文，解析器与配置展示、跨客户端解析可能产生不同目标，且违反 b524 已锁定的“必须显式 `//authority`、拒绝 WHATWG 静默归一”契约。
- 报表收件邮箱放行空白与控制字符：`is_valid_recipient_email` 只检查 `@` 位置与非半角空格，`a\tb@example.com` 和带 `\r\nBcc: evil@example.com` 的地址均通过校验；`split_emails` 仅做 `trim`，段内 Tab/CR/LF 原样保留。前端 `isRecipientValid` 用 `!email.includes(' ')` 镜像同一漏洞，因此表单校验也放行，只有到真实 SMTP 投递才会失败或把控制字符带入收件头，形成“保存成功、投递失败”的链路断点。

## 3. 方案比较

| 方案 | 做法 | 结论 |
| ---------------------------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| A. URL 只在 `//` 后立即出现反斜杠时拒绝 | 只拦 authority 开头 | 不采用：`http://evil.com\@attacker.com` 的反斜杠在 authority 中间/尾部，仍会把 authority 边界挪走，覆盖不完整 |
| B. URL 整串拒绝任何裸反斜杠（采用） | `parse_http_url` 在既有空白/控制字符预检旁增加 `raw.contains('\\')`；需要字面反斜杠时使用 `%5C` | **采用**：HTTP(S) 合法分隔符只有 `/`，整串拒绝覆盖 authority、userinfo 与 path 各位置，复用单一解析入口，所有调用方同步 fail-closed |
| C. URL 解析前把反斜杠替换成正斜杠后再校验 | 归一后交给 `Url::parse` | 不采用：等于继续接受畸形原文并把配置原文与解析结果分裂，既未消灭困惑也违反显式语法约束 |
| D. 解析后比较归一字符串与原文决定是否拒绝 | 依赖序列化差异 | 不采用：大小写、默认端口、尾斜杠等合法差异也会触发，规则脆弱且难以解释 |
| E. 收件邮箱只由后端拦截，前端保留半角空格检查 | 仅修服务端 `is_valid_recipient_email` | 不采用：镜像契约要求两侧同判据；前端继续放行会让用户填完再吃 400，且共享用例表会单边漂移 |
| F. 收件邮箱改为严格 RFC 邮箱正则 | 要求点号域名与单 `@` | 不采用：会误拒 `ops@mail`、`root@localhost`、`a@123` 等自托管 SMTP 合法形态，直接破坏 b144 已登记的宽松语义与跨仓镜像 |
| G. 两侧统一拒绝任意空白与控制字符（采用） | 后端 `char::is_whitespace()` 或 `char::is_control()` 任一命中；前端 `\s` 预检加 charCode 判定 C0/C1 控制字符；共享用例表新增 Tab 与 CRLF 注入样例 | **采用**：保留自托管/多 `@` 既有放行形态，同时堵住空白/控制字符；前后端与跨仓守卫同批更新，表单与保存 API 一致 fail-closed |

## 4. 落地

### F1 后端 HTTP(S) URL 反斜杠 fail-closed（`common/url_check.rs`）

- `parse_http_url` 在 trim 后、解析前增加 `raw.contains('\\')` 预检，与空白/控制字符检查同层；任何位置出现裸反斜杠直接返回 `None`。
- 文档注释说明 WHATWG 特殊协议把 `\` 视为 `/` 的两条绕过形态，以及字面反斜杠应使用 `%5C`。
- `rejects_malformed_or_non_http_urls` 增补 `http://\evil.com`、`http://\@evil.com/hook`、`https://\evil.com/path`、`http://evil.com\@attacker.com`；`normalized_origin` 拒绝表增补 `https://\evil.com`。

### F2 后端报表收件邮箱空白/控制字符 fail-closed（`service/sys_report_service.rs`）

- `is_valid_recipient_email` 入口先判 `email.chars().any(|c| c.is_whitespace() || c.is_control())`，命中直接返回 false；保留 `@` 位置、单标签域、多 `@` 与 Unicode 地址等宽松语义。
- 与前端共享的 `test_is_valid_email_matches_frontend_mirror` 非法表新增 `a\tb@example.com` 与 `a@example.com\r\nBcc: evil@example.com`，合法表保持不变。

### F3 前端收件邮箱镜像判据同步（`utils/emailRecipients.ts`）

- 新增 `hasInvalidRecipientChar`：先以 `/\s/` 拦任意空白，再逐 UTF-16 码元拦 C0（`<= 0x1f`）与 DEL/C1（`0x7f` 到 `0x9f`）；不使用含控制字符字面量的正则，避免触发 ESLint `no-control-regex`。
- `isRecipientValid` 改为调用该函数，`@` 位置与自托管宽松规则不变。
- `emailRecipients.test.ts` 的 `INVALID` 同步新增 Tab 与 CRLF 两例，与 Rust 侧共享表集合相等，`emailMirror.guard.test.ts` 行为镜像与表对账全部通过。

### F4 判据与验证口径

- 后端变化面与影响面 **4 组 46 tests passed**（`common::url_check::tests` 5、`service::sys_report_service::tests` 34、`handler::url_format_guard` 5、`common::webhook::tests` 2）。
- 前端变化面与镜像守卫 **2 组 30 tests passed**（`utils/emailRecipients.test.ts` 24、`utils/emailMirror.guard.test.ts` 6）；提交钩子格式化后复跑仍 30 passed。
- `cargo fmt -- --check`、`cargo check --lib`、`cargo clippy --lib -- -D warnings` 全部 PASS 且零 warning；本轮只测试变化面与影响面，全量测试按每十轮一次约定未跑。

## 5. 验证

| 命令 | 结果 |
| ------------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------- |
| 后端 `cargo fmt -- --check` | PASS |
| 后端 `cargo check --lib` | PASS |
| 后端 `cargo clippy --lib -- -D warnings` | PASS；0 warning / 0 error |
| 后端 `cargo test --lib common::url_check::tests` | **5 tests passed** |
| 后端 `service::sys_report_service::tests` | **34 tests passed** |
| 后端 `handler::url_format_guard` | **5 tests passed** |
| 后端 `common::webhook::tests` | **2 tests passed** |
| 前端 `npx vitest run src/utils/emailRecipients.test.ts src/utils/emailMirror.guard.test.ts` | **2 files / 30 tests passed**；提交后复跑仍 30 passed |
| 提交钩子 lint-staged | 首次提交因 ESLint `no-control-regex` 拦截，改为 charCode 判定后 eslint --fix 与 prettier --write 通过并提交成功 |
| 后端测试日志 `_b529_*.log` | 均为 PASS，未见 warning 或 error |
| 文档门禁 | 写文档后执行 `python scripts\\run-gates.py --only doc` 与 11 把手工文档守卫，结果见 §8 |
| 全量测试 | 按“每十轮一次”约定本轮仅跑变化面与影响面，未跑全量 |

## 6. 同类横向检索

| 维度 | 检索键 | 命中与判定 |
| -------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| URL 反斜杠后端 | `parse_http_url`、`is_http_url`、`is_https_url`、`normalized_origin`、`url_format_guard` | 所有 HTTP(S) 配置/SSO/WebHook/WebAuthn origin 入口均经 `common/url_check.rs` 单一事实源；整串预检同时覆盖各调用方。`handler::url_format_guard` 5 tests 与 `common::webhook::tests` 2 tests 通过，确认入口接线未旁路。 |
| URL 反斜杠同类 Java/JS 解析差异 | Rust `/` 与 WHATWG 反斜杠规则 | `url_check` 既有其他 WHATWG 静默归一防线（`http:///path`、`http:example.com`、空白/控制符）保持原测试通过；本次补上同族最后一条裸反斜杠通道。 |
| 收件邮箱后端 | `is_valid_recipient_email`、`contains(' ')`、`is_valid_email` | 后端仅报表服务存在宽松收件人判据；`common/contact.rs::is_valid_email` 严版已在 b525 拒绝空白与控制字符。其余 `' '` 命中为 i18n key、租户候选列等无关逻辑。 |
| 收件邮箱前端 | `isRecipientValid`、`includes(' ')`、`emailMirror.guard.test.ts` | 前端仅 `utils/emailRecipients.ts` 一份实现；两个订阅入口共用 `recipientRule`，共享用例表与 Rust 侧集合相等，跨仓镜像 6 tests 全过。 |
| 其他工具复核 | `redact`、`disk_space`、`cleanup_range`、`raw_cell`、`paging`、`telemetrySanitize`、`webStorage`、`redirect` 等 | 未发现新的确定缺陷，未扩大改动面。 |

## 7. 已知边界

- HTTP(S) URL 现在拒绝任何裸反斜杠（包括 path 内）；需要字面反斜杠的合法请求应发送 `%5C`。此前被接受的畸形配置需在下次保存时改为规范 URL。
- 报表收件邮箱保持宽松语义：仍接受 `ops@mail`、`root@localhost`、`a@123`、`a@b@c` 与 Unicode 地址；只新增拒绝空白与控制字符，不引入 TLD 或点号要求。
- 邮箱逗号拆分仍按 `split_emails` 逐段 `trim` 后判空；首尾空白会被去掉（既有限宽容），段内空白/控制字符现判非法。
- 按约定本轮不跑全量测试；前端 Windows 整仓 `npm run typecheck` 已知易 OOM 未执行，改以定向 vitest、lint-staged（eslint + prettier）与变化面测试验证。

## 8. 提交、悬挂提交与 graphify

- 后端代码提交：待根仓首次提交后回填。
- 前端代码提交：待根仓首次提交后回填。
- 根仓文档首次提交：待回填。
- 文档门禁：待回填。
- graphify：待回填。
- 只读悬挂审计：待回填。

## 9. 文件清单

- 修改：`stepby-axum/src/common/url_check.rs`
- 修改：`stepby-axum/src/service/sys_report_service.rs`
- 修改：`stepby-vue/src/utils/emailRecipients.ts`
- 修改：`stepby-vue/src/utils/emailRecipients.test.ts`
- 新增：`docs/optimization/quality-batch-529-2026-12-16.md`
- 修改：`CHANGELOG.md`
- 修改：`docs/optimization/dangling-audit-baseline.json`