# 质量批次 b543 — AK 时间戳溢出防护、验证码空结果 fail-closed 与 macOS 快捷键变体修复

- 日期：2026-12-16
- 起点：根 `6e9a1ea22b94fef820cb01349c61caf9682bb095` / 后端 `26b657174dc3bd066523d81cfeae9a47dfb5a9c4` / 前端 `09ebcfd7cc84b816b87b32f2c67358ff5e5bcd8f`（三仓 clean，b542 终态）
- 性质：AK 开放接口时间戳窗口用未认证请求头做有符号减法，极端值可在 debug 构建触发 panic；验证码极端兜底可能返回空明文/空图片，空明文写入存储后可被空输入匹配；macOS 全局快捷键仅搜索绑定了 Cmd 变体，其余动作仍只监听 Ctrl。P1 安全/可靠性、P2 UX

## 1. 扫描取证

本轮继续扫描后端 `middleware/`、`service/auth_service.rs`、`utils/captcha.rs` 与前端 `composables/useGlobalHotkeys.ts`、`utils/hotkeys.ts`，并复核最近较少改动的鉴权/验证码/快捷键链路：

| 扫描面 | 结果 | 判定 |
| --- | --- | --- |
| `middleware/ak_sign.rs::verify_and_inject` | 从 `X-CA-Timestamp` 解析 `i64` 后直接执行 `(now - ts).abs() > TIMESTAMP_WINDOW_SECS`；`ts` 可为 `i64::MIN` 等极端值 | 确认真实缺陷（P1 可靠性/安全）：debug 构建未认证请求即可触发算术溢出 panic，release 回绕后窗口判断也不可靠 |
| `service/auth_service.rs::generate_captcha` + `verify_captcha` + `register` | `generate_captcha` 极端兜底 `fallback.unwrap_or_default()` 可能给出空 `code`/空 `img_base64`，服务层未校验即写入 `captcha:{uuid}:{ip}` 并下发；登录/注册用 `stored.to_lowercase() != code.to_lowercase()`，空存储码与空输入相等 | 确认真实缺陷（P1 安全）：字体/编码器异常时可形成空验证码写入 + 空输入匹配的绕过面，且空图片无法让用户完成验证 |
| `composables/useGlobalHotkeys.ts` | 注释声明 macOS 下 Cmd 等效 Ctrl 并为 `ctrl_*` 绑定 `meta_*` 变体，但只有 `search` 调用 `bindWithMeta`；`fullscreen`/`lockScreen`/`toggleDark`/`settings`/`toggleSidebar` 均只调 `bind` | 确认真实缺陷（P2 UX）：macOS 上仅 Cmd+K 可用，Cmd+Shift+F/L/D/S/, 全部失效 |
| 其余已复核模块（后端 `common/perm_cache.rs`、`common/config_policy.rs`、`common/session_owner.rs`、`common/ws_queue.rs`、`common/token_binding.rs`、`common/net_addr.rs`、`common/order_num.rs`、`common/tenant.rs`、`common/i18n.rs`、`common/ip.rs`、`utils/phone*`、`utils/password*`、`utils/masking.rs`、`service/mailer_service.rs`、`service/global_search_service.rs`、`service/sys_oauth_service.rs`、`middleware/rate_limit.rs`；前端 `utils/apiCache.ts`、`utils/cronPreview.ts`、`utils/dataRuleRules.ts`、`utils/telemetrySanitize.ts`、`utils/webauthn.ts`、`utils/oauth.ts`、`utils/passwordRule.ts`、`composables/useDialogDirtyGuard.ts`、`composables/useVisiblePolling.ts`、`composables/useAutoRefresh.ts`、`composables/useSessionTimeout.ts` 等） | 未发现与上述同等强度且可复现的真实缺陷；`apiCache` 单键失效提升全局 epoch 属既有防竞态权衡，通知/计时器的可见性切换均有测试约束，未扩大修改面 | 不扩大修改面 |

## 2. 缺陷取证

- AK 时间戳溢出：`X-CA-Timestamp` 是开放接口验签前的未认证输入，`ts_raw.parse::<i64>()` 接受 `-9223372036854775808`。`now` 约为 `1_735_000_000`，`now - i64::MIN` 超出 `i64::MAX`；debug 测试/开发构建中 Rust 整数溢出直接 panic（请求处理链被异常终止），release 下回绕为负数且 `.abs()` 不能保证拒绝极端值。时间窗校验必须先于验签但不依赖可溢出的有符号差值。
- 验证码空结果：`utils/captcha.rs` 已知 `captcha 1.0` 字体缺字会静默跳过字符，b521 改为最多 3 轮重试并在最后返回 `fallback.unwrap_or_default()`。所有渲染都失败时 `code` 与 `img_base64` 均为空串；`AuthService::generate_captcha` 未检查结果即把 `""` 以小写写入 `captcha:{uuid}:{ip}` 并返回空图片。`LoginDto`/`RegisterDto` 的 `code` 允许空串（`#[serde(default)]`、`#[garde(skip)]`），登录与注册的 `stored.to_lowercase() != code.to_lowercase()` 于是让空输入命中空存储值，验证码这道防线彻底失效；对正常用户则只看到空白验证码图。
- macOS 快捷键：`useGlobalHotkeys.ts` 第 107 行注释声明 `bindWithMeta` 按同一口径绑定 Cmd，模块头也写“macOS 下 Cmd 等效 Ctrl（Cmd+K / Cmd+Shift+D 等）”。实际 `bindWithMeta` 仅对 `search` 调用，其余 `ctrl_*` 动作调用普通 `bind`，而 `useMagicKeys` 不会把 `meta_shift_f` 映射为 `ctrl_shift_f`。macOS 用户按注释承诺的 Cmd 组合键无响应，且 `matchesHotkey` 只服务搜索的默认阻止，其他动作绑定缺口不会报错或回退。

## 3. 方案比较

| 方案 | 做法 | 结论 |
| --- | --- | --- |
| A. AK 时间戳改 `(now - ts).checked_sub(ts)` + `unwrap_or(false)` | 用 checked_sub 判断是否有溢出 | 只挡住上溢一侧，仍需单独写差值绝对值比较；可读性差 |
| B. AK 时间戳改 `now.abs_diff(ts) <= TIMESTAMP_WINDOW_SECS`（采用） | 使用 `i64::abs_diff` 返回 `u64`，极值天然安全；抽成 `timestamp_in_window` 纯函数单测 | **采用**：无溢出、语义直接、边界 ±300s 精确，仅改一处判据 |
| C. AK 时间戳先用 `i128` 计算差值 | `((now as i128 - ts as i128).abs() > 300)` | 正确但引入大整数转换噪音；与 B 等价，B 更贴近标准库语义 |
| D. 验证码仅在生成侧禁止空码（不采用） | 让 `generate_captcha` 循环直到成功或 panic | 不采用：字体/编码器环境彻底异常时可能无限循环或 panic，且无法兜住已有空值存储与比对逻辑 |
| E. 生成与比对双端 fail-closed（采用） | `is_usable_captcha` 检查 `code`/图片均非空；服务层生成后、写存储前拒绝不可用结果并返回 `captcha_gen_failed`；新增 `captcha_matches` 要求空存储码/空输入永不匹配、其余 ASCII 大小写不敏感 | **采用**：生成侧不再写入空码、下发空图；比对侧即使遇到历史空值或异常存储也拒绝，登录与注册两处统一收口；保留 b521 “非空短码兜底”可用路径 |
| F. 验证码输入追加 `min(1)` 校验并拒绝空字符串（不采用） | 在 DTO 再加 garde 规则 | 不采用：验证码关闭时该字段允许省略（既有契约）；且在开关判断前无法区分关闭态，强行校验会破坏“关闭时前端可回传空值”的兼容语义 |
| G. macOS 快捷键仅在默认值上逐个写 meta 动作（不采用） | 为每个默认动作额外写一段 `if (isMac)` 判断 | 不采用：重复代码多、自定义快捷键仍需同样逻辑；无法覆盖用户自定义的 `ctrl_*` 组合 |
| H. 所有 `ctrl_*` 动作统一走 `bindWithMeta`（采用） | 将 `fullscreen`/`lockScreen`/`toggleDark`/`settings`/`toggleSidebar` 改为 `bindWithMeta`；`help` 与 `cycleTheme` 非 ctrl 前缀保持 `bind`；同步注释 | **采用**：macOS 上所有 ctrl_* 默认/自定义动作自动获得同名 `meta_*` 变体，非 macOS 行为不变（`withMeta` 仅 `isMac` 注册） |

## 4. 落地

### F1 后端 AK 时间戳窗口防溢出（`middleware/ak_sign.rs`）

- 新增纯函数 `timestamp_in_window(ts: i64, now: i64) -> bool`，以 `now.abs_diff(ts) <= TIMESTAMP_WINDOW_SECS as u64` 判定，替换 `(now - ts).abs() > TIMESTAMP_WINDOW_SECS`。
- 新增 `test_timestamp_window_handles_i64_extremes_without_overflow`：覆盖同秒、±300s 边界、±301s 拒绝、`i64::MIN`/`i64::MAX` 与 `(i64::MIN, i64::MAX)` 不 panic 且拒绝。

### F2 后端验证码不可用结果 fail-closed 与空比对拒绝（`utils/captcha.rs`、`service/auth_service.rs`）

- `utils/captcha.rs` 新增 `is_usable_captcha(code, img_base64)`，仅当明文与图片均非空返回 true；补充 4 组空值/正常组合单测。
- `AuthService::generate_captcha` 在 `spawn_blocking` 返回后、写 `SharedStore` 前调用 `ensure_usable_captcha`，空结果记录长度日志并返回 500 `error.auth.captcha_gen_failed`，不再把空验证码写入 Redis/下发空图片。
- 新增 `captcha_matches(stored, input)`：空 `stored`、空 `input` 恒为 false，其余使用 `eq_ignore_ascii_case`；`verify_captcha`（登录）与 `register`（注册）两处替换原 `to_lowercase()` 比较。
- 新增 `test_captcha_matches_rejects_empty_and_accepts_case_insensitive` 与 `test_ensure_usable_captcha_rejects_empty_code_or_image`，覆盖空串、大小写、错码、空存储/空输入组合及 500 映射。

### F3 前端 macOS Cmd 快捷键全动作覆盖（`composables/useGlobalHotkeys.ts`）

- 将 `fullscreen`、`lockScreen`、`toggleDark`、`settings`、`toggleSidebar` 从 `bind` 改为 `bindWithMeta`；`search` 已是 `bindWithMeta`，`help`（`shift_slash`）与 `cycleTheme`（`alt_t`）无 ctrl 前缀保持 `bind`。同步动作注释为“macOS 为 Cmd+...”。
- `useGlobalHotkeys.test.ts` 新增 macOS 测试：临时将 `navigator.userAgent` 设为 Mac UA，记录 `useMagicKeys` Proxy 访问的键名，断言 `meta_k`/`meta_shift_f`/`meta_shift_l`/`meta_shift_d`/`meta_shift_s`/`meta_shift_comma` 均已绑定且 handler 总数为 14（8 默认动作 + 6 个 ctrl_* 动作的 Cmd 变体），结束后恢复原 UA。

## 5. 验证

| 命令 | 结果 |
| --- | --- |
| 后端模块单测 `utils::captcha::tests` | 3 passed，0 failed（含新增 1 条） |
| 后端模块单测 `service::auth_service::tests::test_captcha_matches` | 1 passed，0 failed（新增） |
| 后端模块单测 `service::auth_service::tests::test_ensure_usable_captcha` | 1 passed，0 failed（新增） |
| 后端模块单测 `middleware::ak_sign::tests` | 8 passed，0 failed（含新增 1 条） |
| 后端 `cargo fmt -- --check` | PASS（EXIT=0） |
| 后端 `cargo clippy --all-targets -- -D warnings` | PASS（EXIT=0） |
| 前端变化面测试 `src/composables/useGlobalHotkeys.test.ts` | 1 文件 25 tests passed（含新增 1 条） |
| 前端 `npm run typecheck` | EXIT=0 |
| 前端 `npm run lint`（eslint `.` `--max-warnings=0`） | EXIT=0 |
| 前端改动文件 `prettier --check` | EXIT=0 |
| 依赖本机 Redis 的集成测试 | 当前环境 Redis `127.0.0.1:6379` 不可达，未纳入变化面门禁；本轮定向单测与静态检查已覆盖改动 |
| 全量测试 | 按「每十轮一次」约定本轮只跑变化面与影响面，未跑全量 |
| 文档门禁、手工守卫、graphify 与只读悬挂审计 | 结果见 §8 |

## 6. 同类横向检索

| 维度 | 检索键 | 命中与判定 |
| --- | --- | --- |
| 后端未认证输入的整数绝对值/时间差 | 全后端 `\.abs\(\)` 检索 | 除本次 `ak_sign.rs` 外仅 `common/excel.rs`（f64 显示判断）、`service/sys_alert_service.rs`（f64 显示判断）与一条集成测试浮点断言，均非不可信整数输入；`middleware/tenant_host.rs` 的降级计时仅用本地 `Instant`/系统时钟原子值，不接收请求头整数，无同类溢出面 |
| 验证码生成、存储与比对 | `generate_captcha`、`stored\.to_lowercase`、`store\.consume\(&captcha_key\)` 全后端检索 | 生成入口仅 `handler/auth_handler.rs:135` 经 `AuthService::generate_captcha`；比对消费仅 `verify_captcha`（登录）与 `register` 两处，均已改用 `captcha_matches`，覆盖全部验证码链路，无第三处比较遗漏；`is_usable_captcha` 守卫在写存储前唯一出口生效 |
| 全局快捷键平台变体 | 前端 `useMagicKeys`、`bindWithMeta`、`bind\('` 检索 | `useGlobalHotkeys.ts` 是唯一快捷键绑定实现；默认 8 个动作中 6 个 ctrl_* 动作（含原 search）全部走 `bindWithMeta`，自定义配置由 `applyBindings` 统一根据 `ctrl_` 前缀自动生成 `meta_` 变体；`hotkeys.ts` 仅解析/冲突校验，不含平台绑定逻辑，无需改动；测试锁定 macOS 访问 `meta_k` 等 6 个键且 handler 总数 14 |

## 7. 已知边界

- AK 时间戳窗口仍为 ±300 秒，超窗（包括 `i64::MIN`/`i64::MAX` 等极端值）统一返回既有 `error.ak.timestamp_out_of_window`，不改变外部签名协议与 nonce TTL。
- 验证码生成极端失败时现在返回 500 `error.auth.captcha_gen_failed`（客户端展示“验证码生成失败”），而不是下发空白验证码；b521 允许的“非空但少于 5 位”兜底仍可用，因为用户能从图片识别并与存储值一致。空存储值/空输入一律拒绝，历史异常写入值也不会被空请求命中。
- 验证码比对保持“一次消费即失效”语义：空验证码提交也会消费当前 key（与错码同等防暴力破解），用户需重新获取验证码。
- macOS 快捷键只对以 `ctrl_` 开头的配置生成 `meta_` 变体；`?`（Shift+/）与 Alt+T 组合按原设计不走 Cmd 映射。非搜索动作仍不调用 `preventDefault`，浏览器默认行为保留（与既有契约一致）。

## 8. 提交、悬挂提交与 graphify

- 代码提交已完成：
  - 后端 `2317e51cc585d900f644387c98a7171af5f143a9` `fix(backend,b543): guard AK timestamp window and empty captcha results`（3 文件 +91/−5，树 `7b1868b14ba9213ede370731d3da2838651f663f`）。
  - 前端 `0cd9b6e7f1970276630418976d1b0c5147b6297c` `fix(frontend,b543): bind Cmd variants for all ctrl hotkeys`（2 文件 +52/−10，树 `ee405ec9f48f3ae68f7965ff54da85f00d43e9e1`）。
- 前端 pre-commit lint-staged 备份 `1315bf08cd068e0d857ecf65fd1c35277afe4147`（两父为提交前 HEAD `09ebcfd7cc84b816b87b32f2c67358ff5e5bcd8f` 与 index `0835b6150a29090386831634f88399e66e96c7ff`，树 `ee405ec9f48f3ae68f7965ff54da85f00d43e9e1`）与前端 HEAD `0cd9b6e7` 整树一致，`git diff --name-only 1315bf08 0cd9b6e7` 输出为空；已生成归档包装 `00c52f528eb5b348a9c2135c18e266bad1effc6d` 前移 `refs/archive/lint-staged-backups`（旧 tip `3d4dd3cccf110e469b62cfcd74da3b73cf409721`），并写入 dispositions 后运行 `python scripts\dangling_audit.py --update-baseline`，`archived` 段由 357 枚升至 **358 枚**；只读审计 `python scripts\dangling_audit.py` 核查根仓 11 枚、后端 5 枚、前端 26 枚合计 42 枚，EXIT=0 无新增。
- graphify 已执行 `graphify update . *> _b543_graphify.log`（EXIT=0）：增量重提取 20/2735 个扫描文件（AST cache 0/54），重建 45436 nodes / 94806 edges / 1665 communities（b542 为 45412 / 94778 / 1664）；保留 413 saved labels，272 communities 按 hub 重命名；warning 为 55 个不支持扩展跳过、2 个 `.sql` 缺 `tree_sitter_sql`；`graphify-out` 已被 ignore，不纳入提交。
- 首次文档门禁 `python scripts\run-gates.py --only doc --log _b543_docgate1.log`：**7 PASS / 0 FAIL / 0 UNRUN（共 7，100s）**；docgate 87.2s、dupdoc 0.9s、docdeltasynth 9.3s、docdelta 0.6s（采集本轮未提交 2 份 `.md`，新增 124 行）、metricsdoc 0.7s、docnumsynth 1.5s、docnum 0.2s 全部通过。
- 11 项手工守卫（md_table_guard、doc_heading_guard、doc_entry_glue_scan --gate、doc_dup_guard --gate、md_surface --consistency、doc_delta_guard、doc_baseline_check --gate、n_claim_check、doc_num_guard、n_ref_check --gate、eol_discipline）全部 EXIT=0。
- 根仓首次提交 `3b5a46e465cd89be1cb18762f0013f3babebfbf1` `fix(b543): guard AK timestamp, captcha fallback and macOS hotkeys`（5 文件 +132/−4，树 `02edac8028a55c09d37bfa440a88d5384e16ecd6`），含本台账、`CHANGELOG.md`、悬挂审计基线与两个子模块指针。
- 收尾文档门禁 `python scripts\run-gates.py --only doc --log _b543_docgate2.log`：**7 PASS / 0 FAIL / 0 UNRUN（共 7）**，docdelta 覆盖本节收尾 `.md` 差异；11 项手工守卫在收尾差异上复跑全部 EXIT=0。收尾文档提交后核对三仓 clean，且根仓 `git ls-tree HEAD stepby-axum stepby-vue` 的 gitlink 与子仓 HEAD 一致。

## 9. 文件清单

- 修改：`stepby-axum/src/middleware/ak_sign.rs`
- 修改：`stepby-axum/src/service/auth_service.rs`
- 修改：`stepby-axum/src/utils/captcha.rs`
- 修改：`stepby-vue/src/composables/useGlobalHotkeys.ts`
- 修改：`stepby-vue/src/composables/useGlobalHotkeys.test.ts`
- 新增：`docs/optimization/quality-batch-543-2026-12-16.md`
- 修改：`CHANGELOG.md`
- 修改：`docs/optimization/dangling-audit-baseline.json`（新增 lint-staged 备份 disposition，`archived` 357 → 358）