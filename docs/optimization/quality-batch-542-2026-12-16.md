# 质量批次 b542 — HTML 净化 CSS 白名单、树构建防膨胀与行内确认返回语义修复

- 日期：2026-12-16
- 起点：根 `0ca5c7da0fc50a1539ed29f386b6e37184e4043b` / 后端 `0f17cf13d04139aa24b1df865ea8c97b0a3b1772` / 前端 `5febb4739f06b3147a2a3a8cc04ad730cf6c5935`（三仓 clean）
- 性质：公告富文本入库净化只放行 `style` 属性却未启用 CSS 过滤，危险定位/外链资源/界面覆盖样式可原样落库；通用树工具仅靠深度上限，重复 ID 或自引用节点可在每层整批复制造成克隆爆炸；行内动作闸只把拒绝当取消，确认回调 resolve `false` 时仍会执行真实投递类动作。P1 安全、P2 可靠性/正确性

## 1. 扫描取证

本轮继续扫描后端 `common/`、`utils/` 与前端 `utils/`、`composables/`，复核净化、树构建与确认闸等边界实现：

| 扫描面 | 结果 | 判定 |
| --- | --- | --- |
| `utils/sanitize.rs::sanitize_html` | 模块文档与注释声称 `style` 仅安全 CSS、ammonia 默认过滤危险属性，但本地 `ammonia 4.2.5` 源码显示 `Builder` 默认 `style_properties: None`，只有显式 `filter_style_properties` 才会过滤；`build_sanitizer` 仅 `add_generic_attributes(["class", "style"])` | 确认真实缺陷（P1 安全）：`position:fixed`、`background-image:url(...)`、`display:none`、`@import` 等可绕过入库净化 |
| `utils/tree.rs::build_tree/build_children` | 只有 `MAX_TREE_DEPTH=30` 深度截断，`build_children` 仅按 `parent_id == node_id` 收集且按克隆整批递归，不校验自引用/祖先/重复 ID | 确认真实缺陷（P2 可靠性）：重复 ID 且父指向该 ID 的节点每层整批复制，k 个重复 ID 最多 k^30 次克隆，深度上限来不及止损 |
| `composables/useRowActionGuard.ts::guarded` | 仅捕获 `confirmed()` reject 作为取消；`confirmed: () => Promise<unknown>` 若 resolve `false` 仍继续执行 `action()` | 确认真实缺陷（P2 正确性/安全闸）：布尔型确认回调取消后仍会执行推送/启停等真实动作 |
| 其余已复核模块（后端 `captcha`、`dns_txt`、`retry`、`masking`、`password`、`common/http_download`、`outbound_error_body`、`outbound_client`、`flow_graph`、`custom_scope`、`encrypted_value`、`json_text`、`upload`、`image`、`url_check`、`ssrf`、`contact`、`net_addr`、`fold_scan`；前端 `reportBoard`、`telemetrySanitize`、`apiCache`、`recyclePolicy`、`webhookSubscription`、`clearFields`、`epModel`、`layoutSnapshot`、`oauth`、`webauthn`、`csv`、`slugFilename`、`saveBlob`、`dict`、`stepby`、`formValidate`、`passwordRule`、`dataRuleRules`、`fieldPerm`、`useVisiblePolling`、`useVisibilityPause`、`useUnsavedGuard`、`useUnsavedChangesGuard`、`useCrudTable`、`useTreeTableSort` 等） | 未发现与上述同等强度且可复现的真实缺陷；`phone` 归一化吞中间 `+`、`passwordRule` 的旧 `pwd_chrtype=argon2` 回退与 `useVisibilityPause` 初始隐藏挂载语义均有既有测试/注释契约约束，未扩大修改面 | 不扩大修改面 |

## 2. 缺陷取证

- `sanitize.rs` 样式过滤缺失：`ammonia` 4.2.5 `Builder` 的 `style_properties` 默认 `None`，`src/lib.rs` 仅在 `Some(...)` 时调用 `style::filter_style_attribute`；现有 `build_sanitizer` 只放行 `style` 属性后直接 `url_relative(PassThrough)`，没有调用 `filter_style_properties`。因此 `sanitize_html("<p style=\"position:fixed; background-image:url(https://evil/x)\">x</p>")` 会完整保留 `style="position:fixed;background-image:url(https://evil/x)"`，与模块文档、`SANITIZER` 注释及测试注释的“危险 CSS 已过滤”承诺相反。生产消费为 `sys_notice_service.rs:438` 与 `:662` 的公告正文入库净化；前端 `sanitizeHtml` 虽以 DOMPurify 剥掉全部 `style`，但后端入库契约与 API 消费方仍需真实过滤，不能依赖单端遮蔽。
- 树构建克隆爆炸：`build_tree` 以 `parent_id == root_parent_id` 收集根，`build_children` 对每个节点过滤 `n.parent_id() == node_id`。当输入含重复 ID 且 `parent_id` 指向该 ID（或节点自引用被挂到根下）时，每层把所有重复节点再次克隆进每个子节点，深度 30 下节点数按 k^30 增长；现有测试未覆盖重复 ID/自引用，仅深度上限不足以阻止内存与 CPU 爆涨。当前生产调用为 `sys_menu_service` 3 处菜单树，数据库主键唯一时常态不触发，但通用工具面对脏数据/导入数据缺少契约级防护。
- 行内确认返回语义：`useRowActionGuard` 类型声明 `confirmed: () => Promise<unknown>`，文档写“取消确认 = 不执行动作（`confirmed` 拒绝时直接释放）”，实现也只 `catch` reject。若调用方传入返回 `Promise<boolean>` 的确认器（取消时 resolve `false`），`guarded` 会把 `false` 当确认通过并执行 `action()`；该组合子服务于“立即推送”、用户/租户/告警启停等真实投递或写库动作，确认语义漏判会造成未经确认的写入。现有调用点使用 reject 型 `modal.confirm`/`ElMessageBox.confirm`，缺陷属契约边界真实缺口，修复保持其余 resolve 值确认为通过。

## 3. 方案比较

| 方案 | 做法 | 结论 |
| --- | --- | --- |
| A. 移除 `style` 属性白名单（不采用） | `add_generic_attributes(["class"])`，完全禁止内联样式 | 不采用：与既有“保留安全排版样式”的模块契约冲突，现有 `test_inline_style_preserved` 与公告富文本展示预期会退化 |
| B. 启用 ammonia 显式 CSS 属性白名单（采用） | 调用 `filter_style_properties` 仅允许 `color`、`background-color`、`font-size/weight/style`、`text-align/decoration`、`line-height`、`margin-*`、`border-*` 等 29 个无外链/无定位覆盖能力的展示属性；同步修正模块与测试注释 | **采用**：符合 ammonia 4 官方过滤机制；未列入属性、`@rules`、非法声明被移除，安全样式保留且输出规范化；不引入额外依赖 |
| C. 手写正则剥除危险 CSS（不采用） | 在净化后用正则匹配 `position`/`url(` 等 | 不采用：CSS 语法可被注释、转义、大小写与嵌套构造绕过，正则方案与项目“白名单净化替代正则”方向相反 |
| D. 仅靠前端 DOMPurify 剥 `style`（不采用） | 后端保持原样，依赖前端渲染前过滤 | 不采用：入库内容与 API 响应仍携带危险样式，其它消费者/导出/邮件模板无同层保障，后端契约承诺继续失真 |
| E. 树构建仅保留深度上限（不采用） | 维持现状，依赖数据库主键唯一 | 不采用：通用工具面对重复/脏数据可被指数放大，深度上限无法限制每层扇出 |
| F. 树构建根 ID 去重 + 祖先/同级 ID 去重（采用） | 根列表按首次出现去重；递归携带 `ancestors` 路径，跳过 ID 已在祖先或同级重复的候选；保留既有正常树序、`children` 赋值语义与深度上限 | **采用**：同时阻断自引用、环与重复 ID 扇出，正常父子关系与字段顺序不变；仅需 `TreeNode::Id: Eq`，不新增 trait 约束 |
| G. 行内确认闸兼容 `resolve(false)`（采用） | `await confirmed()` 结果严格等于 `false` 时返回 `false` 并释放同步锁，其余 resolve 值保持既有通过语义 | **采用**：同时兼容 reject 型 `modal.confirm` 与布尔型确认器，不改变现有调用点行为 |
| H. 将确认结果真值化（`if (!result)` 不采用） | 所有 falsy 值（`undefined`、`0`、`''`）都视为取消 | 不采用：`ElMessageBox.confirm` 等 resolve `'confirm'` 或 `undefined` 的既有调用会被误判为取消；只否定明确的 `false` 语义最稳妥 |

## 4. 落地

### F1 后端 `style` 属性按 CSS 白名单真实过滤（`utils/sanitize.rs`）

- 新增 `SAFE_STYLE_PROPERTIES` 29 项展示类 CSS 属性白名单；`build_sanitizer` 在 `add_generic_attributes(["class", "style"])` 后调用 `builder.filter_style_properties(HashSet::from(SAFE_STYLE_PROPERTIES))`，并同步模块头、`SANITIZER` 注释与测试注释，移除“ammonia 默认过滤危险 CSS”的错误承诺。
- 扩展 `test_inline_style_preserved`：`color:red; font-weight:bold` 两条安全声明均保留。
- 新增 `test_dangerous_inline_style_removed`：覆盖 `position:fixed`、`inset`、`z-index`、`background-image:url(https://evil...)`、`background:url(javascript:...)`、`display:none`，断言危险声明与外链 URL 全部移除、`url(` 不残留、安全 `color:red` 保留。
- 新增 `test_style_at_rule_and_unlisted_declarations_removed`：覆盖 `@import`、未列入白名单的 `width`、`min-height` 被移除，合法 `color:blue` 保留。

### F2 后端树构建阻断自引用/重复 ID 克隆膨胀（`utils/tree.rs`）

- `build_tree` 收集根节点时按 ID 首次出现去重（重复根 ID 记录 warn 并跳过），初始化每根独立 `ancestors` 路径。
- `build_children` 新增 `ancestors: &mut Vec<T::Id>`：递归前检查当前节点 ID 是否已在祖先路径（自引用/环直接 warn 返回），候选子节点同时排除祖先 ID 与同父重复 ID，处理完成后弹出祖先保持路径栈正确；保留 `MAX_TREE_DEPTH` 兜底与原有 `*node.children_mut() = Some(children)` 赋值语义。
- 新增 3 条单测：`build_tree_keeps_normal_parent_child_relation` 固定正常两级父子结构；`build_tree_rejects_self_reference_and_duplicate_ids_without_blowup` 构造根 `1` 下两个 `id=1, parent_id=1` 重复节点与正常子节点 `2`，断言重复节点被跳过、树保持小规模且正常子节点保留；`build_tree_dedupes_duplicate_root_ids` 断言重复根 ID 只保留首个及其子节点。

### F3 前端行内动作确认闸识别 `resolve(false)`（`composables/useRowActionGuard.ts`）

- `guarded` 捕获 `confirmed()` 返回值：reject 与严格 `=== false` 均返回 `false` 并释放 `busy`/`runningIds`；`true`/`undefined`/对象等其余 resolve 值保持“确认通过”的既有语义；同步 doc 注释说明两种取消形态。
- `useRowActionGuard.test.ts` 新增 `确认回调 resolve(false)：同样视为取消，不执行动作且释放同步锁`：断言动作不执行、返回 `false`、`runningIds` 为空，随后 `resolve(true)` 可正常执行一次。

## 5. 验证

| 命令 | 结果 |
| --- | --- |
| 后端模块单测 `utils::sanitize::tests` | 17 passed，0 failed（含新增 2 条、扩展 1 条） |
| 后端模块单测 `utils::tree::tests` | 3 passed，0 failed（全部新增） |
| 后端 `cargo fmt -- --check` | PASS（EXIT=0） |
| 后端 `cargo clippy --all-targets -- -D warnings` | 见 §8 |
| 前端变化面测试 `src/composables/useRowActionGuard.test.ts` | 1 文件 13 tests passed（含新增 1 条） |
| 前端 `npm run typecheck` | EXIT=0 |
| 前端 `npm run lint`（eslint `.` `--max-warnings=0`） | EXIT=0 |
| 前端改动文件 `prettier --check` | EXIT=0（写入后复测通过） |
| 全量测试 | 按「每十轮一次」约定本轮只跑变化面与影响面，未跑全量 |
| 文档门禁、手工守卫、graphify 与只读悬挂审计 | 结果见 §8 |

## 6. 同类横向检索

| 维度 | 检索键 | 命中与判定 |
| --- | --- | --- |
| HTML 富文本净化 | `sanitize_html(`、`sanitize_html` 全后端检索；前端 `sanitizeHtml(` 与 `DOMPurify` 复核 | 后端生产调用仅 `sys_notice_service.rs` 2 处（新增/修改公告正文），均经 `utils/sanitize.rs` 唯一 `sanitize_html`，统一修复；`html_escape` 仅做纯文本 → HTML 转义不涉及 CSS；前端 `utils/index.ts::sanitizeHtml` 以 DOMPurify `FORBID_ATTR: ['style']` 剥掉全部内联样式，无同类遗漏；`sys_notice_service` 邮件模板内联样式为可信静态模板，不经过 `sanitize_html`，不受影响 |
| 通用树构建 | `build_tree(` 全后端检索；前端 `handleTree(` 复核 | 后端仅 `sys_menu_service.rs` 3 处菜单树，均走 `utils/tree.rs::build_tree`；修复在唯一实现点覆盖全部调用链。前端 `utils/stepby.ts::handleTree` 上一批 b541 已改用 `Map` 并做非对象脏项与 children 归一，本轮复核未发现同类重复 ID 扇出（其算法按父映射单次挂载，不做递归全表克隆） |
| 确认/守卫返回语义 | `useRowActionGuard`、`await confirmed`、`confirmLeave`、`modal.confirm`、`ElMessageBox.confirm` 前端检索 | `useRowActionGuard` 是唯一接收显式 `confirmed: () => Promise<unknown>` 的返回布尔动作闸，修复覆盖全部行内推送/状态开关调用点；`useUnsavedGuard::confirmLeave` 与 `useCrudTable` 删除链使用 `ElMessageBox.confirm`/`modal.confirm`（取消 reject），且自行 `try/catch` 转布尔，无 resolve false 路径；`useUnsavedChangesGuard` 使用 `confirmAction` 返回 Promise<boolean> 且消费方直接作为路由守卫结果，语义正确 |

## 7. 已知边界

- CSS 白名单只保留无外链、无定位覆盖能力的展示属性；公告正文中此前使用 `padding` 简写、`max-width`、`font-family` 等未列入属性的内联声明会被移除（前端 DOMPurify 本就剥除全部内联样式，实际页面渲染不受影响），如需扩充应继续按“不加载 URL、不覆盖定位”审慎评估。
- ammonia 的 `filter_style_properties` 负责语法解析与属性名白名单，不做 CSS 属性值语法校验；例如 `color:expression(...)` 这类语法有效但属性值无效的 token 序列可能保留在 `style` 中，现代浏览器会丢弃该声明，且前端展示层同样剥除 `style`。本轮不引入 CSS 值语法器以避免新增依赖。
- 树构建对重复根/重复同级/祖先 ID 的脏数据选择“首次出现保留、后续跳过并 warn”，不自动修复数据库原始父子关系；`sys_menu_service` 的正常主键唯一数据不受影响，修复重点是防御性上限。
- `useRowActionGuard` 仅将严格 `false` 视为取消；若未来接入返回其它 falsy 值（`undefined`/`0`/空串）表达取消的确认器，需要在适配层显式转 `false` 或 reject，不能依赖组合子猜测。
- 前一轮全量测试未运行，本轮继续遵循每十轮一次全量约定，仅验证变化面与影响面。

## 8. 提交、悬挂提交与 graphify

- 代码提交已完成：
  - 后端 `26b657174dc3bd066523d81cfeae9a47dfb5a9c4` `fix(backend,b542): filter rich-text CSS and guard tree construction`（2 文件 +215/−19，树 `17bbc69b7670cc265f95d1817d8e6151776e0e14`）；amend 前旧提交 `cee113deecb0d31a436e498ce080188c95096f1f` 已写入 dispositions，与最终提交仅差 `sanitize.rs` 1 行文档注释链接写法（1 insertion / 1 deletion），新提交为完整超集、无独有内容。
  - 前端 `09ebcfd7cc84b816b87b32f2c67358ff5e5bcd8f` `fix(frontend,b542): treat resolved false confirmation as cancel`（2 文件 +17/−2，树 `a8bf65580168578e430043393683020c48ca38b1`）。
  - 根仓首次提交 `0623ef91822ee7149075cbf363f7a58e5c16279f` `fix(b542): filter rich-text CSS, guard tree building and confirmation gate`（5 文件 +123/−4，树 `72a05dd629350bf20446873e746d456b5bf2c4b8`），含本台账、`CHANGELOG.md`、悬挂审计基线与两个子模块指针；后端 rustdoc 链接修正后由收尾文档提交同步最终子模块指针。
- 首次文档门禁 `python scripts\run-gates.py --only doc --log _b542_docgate1.log`：**5 PASS / 1 FAIL / 1 UNRUN（共 7，88s）**；docgate FAIL(101) 74.8s 因模块文档 `[\`SAFE_STYLE_PROPERTIES\`]` 指向私有常量触发 `rustdoc::private_intra_doc_links`（`-D warnings` 视为错误），已改为纯反引号文本并 amend 后端提交（新哈希见上）；dupdoc PASS 1.4s、docdeltasynth PASS 8.9s、metricsdoc PASS 0.7s、docnumsynth PASS 1.6s、docnum PASS 0.3s；docdelta 0.3s UNRUN 因首次提交后本轮无未提交 `.md` 差异，已在收尾门禁复跑覆盖。
- graphify 已执行 `graphify update . *> _b542_graphify.log`（EXIT=0）：增量重提取 18/2734 个扫描文件（AST cache 0/51），重建 45412 nodes / 94778 edges / 1664 communities（b541 为 45364 / 94666 / 1711）；保留 415 saved labels，256 communities 按 hub 重命名；warning 55 个不支持扩展跳过、2 个 `.sql` 缺 `tree_sitter_sql`；`graphify-out` 已被 ignore，不纳入提交。
- 前端 pre-commit 产生的新 lint-staged 备份 `7de1ad48317024cbf6de42d301483a6f26af849b`（两父为提交前 HEAD `5febb4739f06b3147a2a3a8cc04ad730cf6c5935` 与 index `bc825b10c6d2a20e2d23b6fb851aedde62358ce3`，树 `a8bf65580168578e430043393683020c48ca38b1`）与前端 HEAD `09ebcfd7` 整树一致，`git diff --name-only 7de1ad48 09ebcfd7` 输出为空；已生成归档包装 `3d4dd3cccf110e469b62cfcd74da3b73cf409721` 前移 `refs/archive/lint-staged-backups`（旧 tip `629b00894fd096ff824203829422bc3288115a30`），并写入 dispositions 后运行 `python scripts\dangling_audit.py --update-baseline`，`archived` 段由 356 枚升至 **357 枚**；只读审计 `python scripts\dangling_audit.py` 核查根仓 11 枚、后端 5 枚（含 amend 前旧提交 `cee113d` 的 dispositions）、前端 26 枚合计 42 枚，EXIT=0 无新增。
- 收尾文档门禁 `python scripts\run-gates.py --only doc --log _b542_docgate2.log`：**7 PASS / 0 FAIL / 0 UNRUN（共 7）**；docdelta 覆盖本轮未提交 `.md` 差异（本台账 §8、CHANGELOG）。11 项手工守卫（md_table_guard、doc_heading_guard、doc_entry_glue_scan --gate、doc_dup_guard --gate、md_surface --consistency、doc_delta_guard、doc_baseline_check --gate、n_claim_check、doc_num_guard、n_ref_check --gate、eol_discipline）全部 EXIT=0。

## 9. 文件清单

- 修改：`stepby-axum/src/utils/sanitize.rs`
- 修改：`stepby-axum/src/utils/tree.rs`
- 修改：`stepby-vue/src/composables/useRowActionGuard.ts`
- 修改：`stepby-vue/src/composables/useRowActionGuard.test.ts`
- 修改：`docs/optimization/dangling-audit-baseline.json`
- 新增：`docs/optimization/quality-batch-542-2026-12-16.md`
- 修改：`CHANGELOG.md`