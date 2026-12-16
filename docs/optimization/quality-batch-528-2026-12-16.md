# 质量批次 b528 — 手机号归一 fail-closed、Cron 预览 Quartz 周字段口径对齐

- 日期：2026-12-16
- 起点：根 `deb5572d` / 前端 `5e61ae7b` / 后端 `ecb33948`（三仓 clean）
- 性质：手机号归一先剥离再校验导致字母/非法字符被静默吞掉并落库（P1 校验绕过）；Cron 预览未按 Quartz `?` 表达式平移周字段，预览触发日与后端调度器相差一天（P1 可靠性/体验）

## 1. 扫描取证

本轮扫描后端 `common`、前端 `utils` 与既有测试，复核 b527 基线后的共享校验器、下载/脱敏/上传与会话工具：

| 扫描面 | 结果 | 判定 |
| ------------------------------------------------------------------------------------------------ | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| 后端 `common/contact.rs::normalize_phone_update` 与 `is_valid_phone` | 先 `filter` 只保留 ASCII 数字与 `+` 再判合法；`abc13800138000`、`13800138000x`、`138/0013/8000` 均可被清洗成合法 CN 号码并通过；非法输入被静默吞掉后落库 | 确认真实缺陷（P1，输入校验）：应与前端同口径先校验允许字符集再清洗 |
| 前端 `utils/phone.ts::normalizePhoneNumber` 与 `isValidPhoneByRegion` | `trimmed.replace(/\D/g, '')` 先剥掉所有非数字，同样把 `abc13800138000` 归一成合法号码；表单校验 `isValidPhoneByRegion` 依赖归一结果，因此放行字母混入 | 确认真实缺陷（P1，输入校验）：前后端同一处口径同时失守 |
| 前端 `utils/cronPreview.ts` 周字段 | 后端 `cron_compat::normalize_quartz_cron` 对含 `?` 的 Quartz 表达式把 1..=7 平移为 croner 0..=6；预览未平移，`? * 1` 预览成周一而调度器实际周日执行，`? * 3` 预览成周三而实际周二；且 `?` 在任意字段都被当作通配 | 确认真实缺陷（P1，体验/可靠性）：编辑任务时看到的下次触发时间与真实调度相差一天，且非法表达式被预览放行 |
| 同上，日/周同时显式指定 | 后端 croner 配置 `dom_and_dow(true)` 取 AND，预览同样取 AND；原文件头注释称“可能与实际有偏差/Quartz 为 OR”已过时 | 文档口径修正，保证注释与双边真实语义一致 |
| 后端 `common/page.rs`、`upload_chunk.rs`、`write_guard.rs`、`text_limit.rs`、`batch_ids.rs`、`sort.rs`、`query_norm.rs`、`http_status.rs`、`yn_status.rs`、`clear_fields.rs`、`double_opt.rs`、`pwd_policy.rs`、`json_text.rs`、`fold_scan.rs`、`encrypted_value.rs` | 逐项复核边界、fail-closed、排序键与参数收敛 | 未发现新的确定缺陷；不改动既有契约 |
| 后端 `common/atomic_write.rs`、`disk_space.rs`、`cron_compat.rs`、`redact.rs`、`http_download.rs`、`cleanup_range.rs`、`image.rs`、`order_num.rs`、`url_check.rs`、`soft_delete_key.rs`、`risk_control.rs`、`upload_scan.rs`、`outbound_error_body.rs`、`breaker.rs`、`held_lock.rs`、`dashboard_outcome.rs`、`store_outcome.rs` | 复核原子写重试、SSRF/重定向边界、脱敏、响应体截断、断路器与软删除 key 幂等 | 未发现新的确定缺陷；`upload_scan` 的跳转策略与部署级配置属于已记录边界，不扩大改动面 |
| 前端 `utils/retryAfter.ts`、`mime.ts`、`passwordRule.ts`、`saveHttpBlob.ts`、`apiField.ts`、`safeI18n.ts`、`queryUrl.ts`、`slugFilename.ts`、`paging.ts`、`csv.ts` | 与后端校验、脱敏、下载、重定向、分页口径交叉复核 | `phone.ts` 与 `cronPreview.ts` 之外未发现新的确定缺陷；前端其余工具保持零改动 |

## 2. 缺陷取证

- 手机号归一先清洗后校验：`normalize_phone_update` 对非空输入只判 `trim().is_empty()`，随后 `filter(|c| c.is_ascii_digit() || *c == '+')` 丢弃一切其他字符，再交给 `is_valid_phone`。因此字母、斜杠、井号、阿拉伯数字字母等垃圾字符被吞掉；例如 `abc13800138000` 清洗后是 `13800138000`，通过 CN 校验后按合法号码入库。前端 `normalizePhoneNumber` 的 `replace(/\D/g, '')` 同形，甚至在校验前就返回了被“修好”的号码，导致 `isValidPhoneByRegion` 也判真。结果：用户写错的内容没有任何提示，落库号码与输入不符。
- Cron 预览与后端调度器口径漂移：后端 `cron_compat::normalize_quartz_cron` 检测日/周字段含 `?` 时调用 `convert_quartz_dow_numbers`，把周字段 1..=7 平移为 croner 0..=6，并用 croner `dom_and_dow(true)` 解析；前端 `cronPreview.ts` 只看 `?` 为通配，不做平移。对 UI 生成器常见的 Quartz 表达式 `0 0 0 ? * 1`（周日），预览按 croner 的 1=周一算出周一 00:00，而真实调度在周日 00:00 执行；`? * 3` 同样相差一天。此外预览把 `?` 当任意字段通配，后端 croner 会拒绝的 `0 ? 3 * * *` 被预览成合法，形成“编辑页显示正常但保存 400”。

## 3. 方案比较

| 方案 | 做法 | 结论 |
| -------------------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| A. 只在前端阻止字母输入 | 仅修 `normalizePhoneNumber` | 不采用：用户资料导入、开放 API、租户管理员创建等后端入口可绕过前端，且已有脏输入可直投 JSON 落库；必须前后端同时 fail-closed |
| B. 清洗前检查允许字符集并返回 400/空串（采用） | 后端新增 `phone_chars_are_allowed`，仅允许 ASCII 数字、`+`、空白、`-`、`(`、`)`、`.`；`normalize_phone_update` 与 `is_valid_phone` 共用。前端只允许同一字符集，否则返回空串 | **采用**：真实拨号分隔符继续容忍，字母/斜杠/井号/全角数字等非法内容明确判无效；不改变合法输入的归一结果 |
| C. 继续先清洗，但禁止清洗前后长度变化 | 比较清洗前后字符数 | 不采用：分隔符本来就会改变长度，规则复杂且难解释；白名单可读且与前端一致 |
| D. 放宽为“只要含至少一位数字即可” | 保留现有宽容策略 | 不采用：正是该策略让 `abc13800138000` 被静默改写成另一号码，属于数据完整性缺陷 |
| E. Cron 预览只补文档说明“Quartz 会偏一天” | 保持实现，扩大已知限制说明 | 不采用：任务编辑页的核心反馈就是下次触发时间，明确显示错误日期不可接受；且前端 Crontab 生成器产出的正是 1=周日的 Quartz 表达式 |
| F. 前端移植后端 Quartz 周字段平移并限制 `?` 位置（采用） | 新增 `convertQuartzDowNumbers` 同算法；含 `?` 时周字段上限 6，不含 `?` 保持 croner 0..=7 与 7→0；`?` 仅允许整字段出现在日/周 | **采用**：与后端共享同一口径且不引入网络调用；非法表达式预览直接提示无法解析，与保存接口一致 |
| G. 预览改为调用后端解析接口 | 新增后端预览 API 供前端请求 | 不采用：为了纯展示引入网络往返、防抖竞态与离线失败态，成本远高于移植纯函数，且现有本地预览明确要求即时响应 |
| H. 反过来修改后端调度语义以匹配预览 | 让后端按 croner 3=周三解析 | 不采用：会破坏既有 Quartz 任务（1=周日）的真实触发日与已保存任务，属于高风险回归 |

## 4. 落地

### F1 后端手机号允许字符集 fail-closed（`common/contact.rs`）

- 新增 `phone_chars_are_allowed`：仅允许 ASCII 数字、`+`、Unicode 空白、`-`、`(`、`)`、`.`；非允许字符一律拒绝。
- `normalize_phone_update` 在清洗前调用，命中非法字符直接返回 `ServiceError::bad_request`（i18n `error.user.phone_invalid`）；`is_valid_phone` 同源前置拦截，保证 `validate_phone_by_region` 等直接调用方同样 fail-closed。
- 单测在既有 `phone_update_keeps_shape_validation` 扩充：`abc13800138000`、`13800138000x`、`138/0013/8000`、`13800138000#1`、阿拉伯数字字母均 400 且底层判据为 false；`+86 (138) 0013-8000` 仍归一为 `13800138000`/`CN`。

### F2 前端手机号归一 fail-closed（`utils/phone.ts`）

- `normalizePhoneNumber` 先校验 `trim()` 后仅含 ASCII 数字与拨号分隔符（空白、`-`、`(`、`)`、`.`、`+`），非法字符直接返回空串；合法输入仍按原规则去分隔符并保留开头 `+`，`138+0013+8000` 等既有兼容行为保持不变。
- `isValidPhoneByRegion` 继续以归一结果调用 libphonenumber；归一为空时返回 false，页面表单与提交前归一自然同步受益。
- 单测新增含字母/斜杠/井号/全角数字样例，断言归一为空且按区校验为 false。

### F3 前端 Cron 预览对齐后端 Quartz 周字段口径（`utils/cronPreview.ts`）

- 新增 `convertQuartzDowNumbers`，与后端 `cron_compat::convert_quartz_dow_numbers` 同算法：数字 1..=7 平移为 0..=6，`#` 后的序数与 `/` 后的步长不平移。
- `nextFireTimes` 解析前校验：`?` 只能是日/周字段的整字段，其他位置或 `1,?` 组合返回 null；日/周字段任一为 `?` 时进入 Quartz 口径，周字段先平移再按上限 6 解析；不含 `?` 保持 croner 0..=7 与 7→0。
- 更新文件头说明：日/周同时指定取 AND 与后端一致，删去“可能偏移一天”的过时已知限制，保留不支持 L/W/#/英文星期的边界。
- 单测覆盖 Quartz `? * 1`（周日）、`? * 2`（周一）、`? * 3`（周二，修正原周三断言）、`? * 7`（周六）、`? * 2-6`（周一至周五）、不含 `?` 的 croner `* * 3`/`* * 7` 不平移，以及 `?` 出现在非法位置时返回 null。

### F4 判据与验证口径

- 后端变化面 **1 组 11 tests passed**（`common::contact::tests`）；直接调用面 **3 组 56 tests passed**（`handler::contact_format_guard` 5、`service::sys_user_service` 29、`service::sys_tenant_service` 22）；后端合计 **67 tests passed**。
- 前端变化面与影响面 **4 组 67 tests passed**（`utils/phone.test.ts` 14、`utils/cronPreview.test.ts` 11、`utils/phonePattern.guard.test.ts` 4、`composables/useCron.test.ts` 38）。
- `cargo fmt -- --check`、`cargo check --lib`、`cargo clippy --lib -- -D warnings` 全部 PASS 且零 warning；本轮只测试变化面与影响面，全量测试按每十轮一次约定未跑。

## 5. 验证

| 命令 | 结果 |
| ------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------- |
| 后端 `cargo fmt -- --check` | PASS |
| 后端 `cargo check --lib` | PASS |
| 后端 `cargo clippy --lib -- -D warnings` | PASS；0 warning / 0 error |
| 后端 `cargo test --lib common::contact::tests` | **11 tests passed** |
| 后端 `handler::contact_format_guard` | **5 tests passed** |
| 后端 `service::sys_user_service` | **29 tests passed** |
| 后端 `service::sys_tenant_service` | **22 tests passed** |
| 前端 `npx vitest run src/utils/phone.test.ts src/utils/cronPreview.test.ts` | **2 files / 25 tests passed** |
| 前端 `npx vitest run src/utils/phonePattern.guard.test.ts` | **4 tests passed** |
| 前端 `npx vitest run src/composables/useCron.test.ts` | **38 tests passed** |
| 后端测试日志 `_b528_*.log` | 均为 PASS，未见 warning 或 error |
| 文档门禁 | 写文档后执行 `python scripts\run-gates.py --only doc` 与 11 把手工文档守卫，结果见 §8 |
| 全量测试 | 按“每十轮一次”约定本轮仅跑变化面与影响面，未跑全量 |

## 6. 同类横向检索

| 维度 | 检索键 | 命中与判定 |
| -------------------- | -------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| 手机号归一后端 | `normalize_phone_update`、`is_valid_phone`、`validate_phone_by_region` | 唯一清洗入口为 `common/contact.rs`；用户资料新增/修改、导入、租户管理员手机号四处均调用该入口（`contact_format_guard` 5 测试锁定）。`validate_phone_by_region` 与 `is_valid_phone` 共用允许字符集，直接调用方同样 fail-closed；`sys_user_service` 29、`sys_tenant_service` 22 测试通过。 |
| 手机号归一前端 | `normalizePhoneNumber`、`isValidPhoneByRegion` | 仅 `utils/phone.ts` 一份实现；`UserFormDialog.vue` 与 `profile/userInfo.vue` 的校验与提交归一都走该函数；`phonePattern.guard` 4 测试与 `phone.test` 14 测试通过，无第二份手写 `\D` 清洗。 |
| Cron 预览前端 | `nextFireTimes`、`cronPreview`、`useCron` | 仅 `views/monitor/job/index.vue` 消费 `nextFireTimes`；Crontab 生成器与 `useCron` 38 测试保持原契约。修正后的预览与后端 `cron_compat` 归一和 croner `dom_and_dow(true)` 一致。 |
| 共享模块复核 | `page`、`upload_chunk`、`write_guard`、`text_limit`、`batch_ids`、`sort`、`query_norm`、`http_status`、`yn_status`、`clear_fields`、`double_opt`、`pwd_policy`、`json_text`、`fold_scan`、`encrypted_value` | 逐项复核未发现新的确定缺陷，未扩大改动面。 |
| 工具与链路复核 | `atomic_write`、`disk_space`、`cron_compat`、`redact`、`http_download`、`cleanup_range`、`image`、`order_num`、`url_check`、`soft_delete_key`、`risk_control`、`upload_scan`、`outbound_error_body`、`breaker`、`held_lock`、`dashboard_outcome`、`store_outcome` | 既有边界与测试覆盖完整，未发现新的确定缺陷。 |
| 前端其他工具复核 | `retryAfter`、`mime`、`passwordRule`、`saveHttpBlob`、`apiField`、`safeI18n`、`queryUrl`、`slugFilename`、`paging`、`csv` | 与后端口径及既有测试一致，除本轮两处外无需改动。 |

## 7. 已知边界

- 手机号允许字符集只接受 ASCII 数字、`+`、空白、`-`、`(`、`)`、`.`；含全角数字、字母、斜杠、井号等字符的输入现在明确判无效（此前会被静默剥掉）。历史已落库数据不追溯清洗。
- 前端 `normalizePhoneNumber` 仍保留“数字中间出现 `+` 会被剥离”的既有宽容行为以兼容已有测试与粘贴格式；后端直投保留的 `+` 若位置非法会被 `is_valid_phone` 拒绝。页面提交前会先归一，不会触发该差异。
- Cron 预览仍只支持数值字段与 `*`、`,`、`-`、`/`、`?`，不支持 `L`、`W`、`#` 与英文星期/月份名；这些表达式预览返回 null 并提示无法解析，保存以服务端校验为准。
- 含 `?` 的表达式按 Quartz 平移周字段；日与周都显式指定的表达式按后端 croner `dom_and_dow(true)` 取 AND，不是 Quartz 的 OR 语义。
- 按约定本轮不跑全量测试；前端 Windows 整仓 `npm run typecheck` 已知易 OOM 未执行，改以定向 vitest、lint-staged（eslint + prettier）与变化面测试验证。

## 8. 提交、悬挂提交与 graphify

- 后端代码提交：`412906dd76f5ffa0e9afc86dbf7ff4d5697505bd` `fix(backend,b528): reject letters in phone normalization before stripping`（1 文件，+40/−0）；后端树 `35504e8ce083ea686d72613bbfe3f022e483992a`。
- 前端代码提交：`8277b7c4b75a1b786fde58e62f0113999e076502` `fix(frontend,b528): align cron preview with Quartz dow and fail-closed phone normalization`（4 文件，+85/−15）；前端树 `f87ae2b963ca4935e0d6c666acc3626f20ee00b7`；提交钩子 lint-staged 执行 eslint --fix 与 prettier --write，备份提交见悬挂审计。
- 根仓文档首次提交：`2d95ad022c828d7ebc80008dc43988ef82f8abb1` `fix(b528): harden phone validation and align cron preview with Quartz dow`（本台账 + `CHANGELOG.md` + 后端与前端两个子模块指针，4 文件 +135/−2，树 `931c8d907f0dd3b296c9fb5823ef9d7e0f2e0c60`）；本条实测值及悬挂基线回填后再做一次根仓文档提交。
- 文档门禁：写文档后执行 `python scripts\\run-gates.py --only doc` 首跑 **7 把全 PASS**（docgate 129.0s、dupdoc 1.2s、docdeltasynth 6.8s、docdelta 0.5s、metricsdoc 0.9s、docnumsynth 1.4s、docnum 0.2s，共 140s）；11 把手工文档守卫（md_table_guard、doc_heading_guard、doc_entry_glue_scan --gate、doc_dup_guard --gate、md_surface --consistency、doc_delta_guard、doc_baseline_check --gate、n_claim_check、doc_num_guard、n_ref_check --gate、eol_discipline）全部 **EXIT=0**；回填本段与基线后复跑仍 **7/7 PASS** 且 11 把守卫全部 **EXIT=0**。
- graphify：根仓首次提交后执行 `graphify update .`，增量重提取 **18/2719** 个扫描文件（AST 缓存 0/51），重建 **45045 nodes / 94430 edges / 1690 communities**（b527 为 45025 / 94399 / 1676）；425 个已保存标签，1690 个社区按 hub 重命名 251 个；warning 为 55 个无受支持扩展名文件跳过、2 个 `.sql` 缺 `tree_sitter_sql`、1 个代码文件无符号（`stepby-vue/src/utils/phone.test.ts`）；`graphify-out/graph.json` **50,049,766 bytes**，产物被 `.gitignore` 忽略，不入库。
- 只读悬挂审计：首次审计因前端提交 8277b7c 触发 lint-staged 新增 1 枚备份提交 `06cb7d46406f75e4b8004f4bba728f68d34676f3` 判红；核对其 `^{tree}` 与 HEAD 8277b7c 的 `f87ae2b963ca4935e0d6c666acc3626f20ee00b7` 逐字符相同、`git diff --name-only` 为空，确认无独有内容缺失后以旧归档 tip 3db477f 与本枚为父生成归档包装 `07b3369ef3122854da550ed7a0720b676e9c3750`，前移 `refs/archive/lint-staged-backups` 并逐枚 `merge-base --is-ancestor` 核对可达；补 dispositions 后 `--update-baseline` 更新基线。复核输出根仓 **11**、前端 **26**、后端 **4**，合计 **41 枚**，归档引用覆盖 archived 段登记的 **346 枚**，baseline 无新增不可达提交，审计绿灯。

## 9. 文件清单

- 修改：`stepby-axum/src/common/contact.rs`
- 修改：`stepby-vue/src/utils/phone.ts`
- 修改：`stepby-vue/src/utils/phone.test.ts`
- 修改：`stepby-vue/src/utils/cronPreview.ts`
- 修改：`stepby-vue/src/utils/cronPreview.test.ts`
- 新增：`docs/optimization/quality-batch-528-2026-12-16.md`
- 修改：`CHANGELOG.md`
- 修改：`docs/optimization/dangling-audit-baseline.json`