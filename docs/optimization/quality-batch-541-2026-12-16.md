# 质量批次 b541 — 数据权限档位白名单、畸形 XFF 链与前端时间/树工具边界修复

- 日期：2026-12-16
- 起点：根 `3260b4efbb9b82ecc6c962492232a6d725f68a3d` / 后端 `4c373fcf81891d5740450aaed496adced4f04146` / 前端 `080cd81aeac52b29a15f3e7e178ef98e0327f9a0`（三仓 clean）
- 性质：数据权限聚合直接信任可解析脏值，历史非法档位可覆盖合法角色的权限范围；XFF 提取对坏 token 静默跳过后会采信可伪造的最左地址（登录 IP、限流、操作日志与审计共用）；前端 10 位带前导零时间戳被 `parseInt` 截成伪毫秒；树构建使用普通对象映射且不校验非数组 `children`，原型键与脏数据可导致崩溃。P1 安全/正确性、P2 可靠性/UX

## 1. 扫描取证

本轮扫描后端 `common/`、`utils/` 与前端 `utils/`、`composables/`，逐模块复核小工具与边界函数，重点检查权限档位白名单、代理头信任链、时间戳解析与通用树工具：

| 扫描面 | 结果 | 判定 |
| --- | --- | --- |
| `common/data_scope.rs::min_data_scope` | 仅按 `parse::<i32>()` 可解析结果取最小，未复用同文件 `is_valid_data_scope` 白名单 | 确认真实缺陷（P1 正确性）：库中历史脏值 `0`、负数、`02`、`+1` 可压过合法档位，权限落入兜底分支 |
| `utils/ip.rs::extract_client_ip` | XFF 从右向左遍历时对解析失败 token 直接跳过，继续向左采信最左地址 | 确认真实缺陷（P1 安全/一致性）：畸形链（如 `spoof, garbage`）绕过可信代理边界，污染登录 IP、限流键与审计记录 |
| `utils/stepby.ts::parseDateInput` | 纯数字字符串先 `parseInt` 再递归，前导零被抹掉后长度判断失效 | 确认真实缺陷（P2 正确性）：10 位秒级串被当成 9 位毫秒，跨 1970/2009 等时间语义错误 |
| `utils/stepby.ts::handleTree` | 用普通对象 `{}` 做 `String(id)` 映射，且仅以 falsy 判断初始化 `children` | 确认真实缺陷（P2 可靠性）：`__proto__`/`toString`/`constructor` 命中原型链，truthy 非数组 `children` 在 `push` 时抛 TypeError |
| 其余已复核模块（后端 `dataset_scope`、`dataset_sql`、`query_norm`、`sort`、`soft_delete_key`、`soft_delete_policy`、`text_limit`、`log_file`、`http_status`、`redact`、`audit_snapshot`、`order_num`、`yn_status`、`perm_format`、`clear_fields`、`webhook`、`batch_ids`、`risk_control`；前端 `validate`、`formValidate`、`pwd_policy`、`passwordRule`、`emailRecipients`、`paging`、`progress`、`recyclePolicy`、`sessionExpiry`、`ipCredentialState`、`userPrefs`、`deptTree`、`queryUrl`、`phone`、`backupExport`、`pdf`、`webhookSubscription`、`websocket`、`apiCache`、`blobRequest`、`useAutoRefresh`、`latestRequest`、`useUnsavedChangesGuard`、`useRowActionGuard`、`useTableColumns`、`useWidgetLoad`、`useSortArrow`、`useCron`、`confirm`、`dict` 等） | 未发现与上述同等强度且可复现的真实缺陷；`useRowActionGuard` 对 `confirmAction` 解析 false 的组合属潜在 API 隐患，现有调用点均以拒绝取消或手工转 throw，未触发线上故障；`formatTime` 未来时间显示“刚刚”已有测试钉住语义 | 不扩大修改面 |

## 2. 缺陷取证

- 数据权限白名单缺口：`min_data_scope` 对每个角色的 `data_scope` 只做 `i32::parse`，`"0"` 解析成功并成为最小值 `Some(0)`，而同文件 `DATA_SCOPE_VALUES = [1,2,3,4,5]` 已明确非法；`sys_dept_service`、`sys_role_service`、`sys_user_service`、`sys_flow_service` 共 5 处消费方按 `match` 档位判定，收到 0 或负数直接落入最窄兜底分支，用户原本合法的“全部数据”或“本部门及以下”角色权限被莫名收窄；`"02"` 还会让 `== Some("2")` 特殊判定失配。
- 畸形 XFF 链被部分采信：直连 peer 为可信 `10.0.0.1` 时，XFF `203.0.113.5, not-an-ip` 或 `203.0.113.5, garbage, 10.0.0.1` 会跳过非法项并继续向左，返回可伪造的 `203.0.113.5`；该返回值广泛用于 `auth_handler`、`rate_limit`、`oper_log`、`permission`、`sso_handler`、`webauthn_handler`、`sys_backup_handler`、`sys_oauth_handler`、`audit`、`ai` 等 14 个生产调用点（全仓 22 处含定义与测试）。
- 前导零时间戳丢失：`parseDateInput('0123456789')` 旧逻辑 `parseInt` 得 9 位 `123456789`，递归按毫秒返回 1970-01-02，而按字面 10 位秒级应为 `123456789 * 1000 ms`；`"0001000000"` 这类毫秒结果恰好 10 位的输入若递归套用长度启发式还会被二次乘 1000。
- 树构建崩溃面：`handleTree` 用普通对象保存 id 映射，`id: '__proto__'` 赋值不创建自有属性，`parentId: 'toString'` 会取到 `Object.prototype.toString`（truthy）并在 `children.push` 抛 TypeError；节点 `children: 'broken'` 为 truthy 字符串时不会初始化数组，挂接子节点同样抛错。该函数生产用于部门、菜单与代码生成菜单树。

## 3. 方案比较

| 方案 | 做法 | 结论 |
| --- | --- | --- |
| A. `min_data_scope` 仅过滤 `0` 与负数（不采用） | 添加 `s > 0` 判断 | 不采用：`6`、`9`、`02`、`+1` 仍会进入聚合，且与同文件白名单继续漂移 |
| B. 聚合前复用 `is_valid_data_scope` 白名单（采用） | 聚合前过滤 `is_valid_data_scope` 再 `parse::<i32>()` 取最小；补可解析非法值与全脏值测试 | **采用**：与写入校验同源，只接受 `1..=5` 规范单字符档位；非法值全部忽略后返回 `None`，合法档位行为不变 |
| C. 将非法值改为归一到最窄档或最宽档（不采用） | 解析失败/越界时映射为固定档位 | 不采用：会改变旧数据语义，且最宽档可能意外提权；忽略非法值并让调用方按 `None` 兜底更安全 |
| D. XFF 对坏 token 保留跳过但只信任最右非可信（不采用） | 保持现状仅调整遍历方向 | 不采用：仍然会把攻击者可控的左侧地址当作真实客户端 |
| E. 整条 XFF 严格解析，任一 token 非法即回退 X-Real-IP/peer（采用） | `split(',')` 逐项 trim 并 `parse::<IpAddr>()` 收集为 `Option<Vec<_>>`；全部合法才按原语义右向左跳可信代理，全部可信取最左 | **采用**：畸形链整体不采信，保留合法链既有行为与 IPv4-mapped IPv6 归一；非法时继续既有 X-Real-IP→peer 回退 |
| F. 仅修复 `parseDateInput` 字符串分支递归条件（不采用） | 继续递归但避免 10 位结果再次进入秒级判断 | 不采用：递归路径难读且毫秒结果恰为 10 位时仍有二次乘 1000 风险 |
| G. 数字串分支直接解析并单次换算（采用） | 保留 trim 后原始串长度判定：`length === 10` 时 `Number(raw) * 1000`，其余按毫秒；直接 `new Date(ms)` 并校验有效 | **采用**：同时修复前导零长度判定与二次换算，保留 `parseTime(0) === null` 既有契约与非法串返回 `null` |
| H. `handleTree` 普通对象改用 `Object.create(null)`（不采用） | 无原型字典映射 | 不采用：仍把任意字符串当属性键，无法规避 `children` 非数组与 `__proto__` 赋值细节；`Map` 语义更清晰 |
| I. `handleTree` 改用 `Map` 并按 `Array.isArray` 初始化 children（采用） | `Map<string, Record<string, unknown>>` 登记 id；非对象脏项跳过；非数组 `children` 归零，已有数组保留追加 | **采用**：原型键与脏项不再崩溃，兼容预置 children、自定义字段与循环引用防护测试 |

## 4. 落地

### F1 数据权限聚合复用白名单（`common/data_scope.rs`）

- `min_data_scope` 在 `filter_map` 后增加 `is_valid_data_scope` 过滤，确保 `0`、负数、越界值、前导零与带符号/空白字符串不参与最小值计算；doc 注释同步写明忽略白名单外非法值。
- 新增 `test_min_data_scope_ignores_parseable_but_non_whitelisted_values`：覆盖 `0`、`-1`、`6`、`9`、`02`、`+1`、`" 1"`、`"1 "` 与合法 `"1"` 组合均返回 `Some(1)`，全脏值组合返回 `None`。

### F2 XFF 畸形链整体拒绝（`utils/ip.rs`）

- 先按逗号拆分并逐项 trim、严格解析为 `IpAddr` 并 `canonical_ip` 收集 `Option<Vec<_>>`；任一项为空或非法即视为整条链不可信，跳过 XFF 分支进入既有 X-Real-IP→peer 回退。
- 全合法链保持原逻辑：从右向左跳过可信代理返回首个不可信 IP，全部为可信代理时返回最左 IP。
- 新增 `test_malformed_xff_chain_is_rejected_as_a_whole`：覆盖非法 token、垃圾混入可信代理链、尾随空 token 与空串，断言均回退到 peer `10.0.0.1`。

### F3 纯数字时间串按字面长度换算（`utils/stepby.ts`）

- `parseDateInput` 纯数字串分支不再 `parseInt` 后递归：`Number(raw)` 校验有限后按 `raw.length === 10` 判定秒级并乘 1000，否则按毫秒；直接 `new Date(ms)` 并返回 `NaN` 时 `null`。
- `stepby.time.test.ts` 新增 5 条含前导零用例：`0123456789`、`0000000001`、`0001000000`（毫秒结果恰 10 位防二次换算）、`0010000000` 与带首尾空白串；既有纯数字、13 位毫秒、`0` 返回 `null` 测试保持通过。

### F4 树构建原型键与非数组 children 防护（`utils/stepby.ts`）

- `childrenListMap` 改为 `Map<string, Record<string, unknown>>`，通过 `set`/`get` 访问；遍历前后跳过 `null`/非对象脏项。
- `children` 初始化条件由 falsy 改为 `!Array.isArray(...)`，已有合法数组保留并追加，非数组 truthy 脏值归一为空数组。
- `stepby.dictTree.test.ts` 新增 4 条回归：`id: '__proto__'` 正常挂子节点、`parentId` 为 `toString`/`constructor` 按无父节点成为根、`children: 'broken'` 归一后可挂接、跳过 `null`/数字脏项。

## 5. 验证

| 命令 | 结果 |
| --- | --- |
| 后端模块单测 `common::data_scope::tests` | 7 passed，0 failed（含 1 条新增脏值白名单用例） |
| 后端模块单测 `utils::ip::tests` | 6 passed，0 failed（含 1 条新增畸形 XFF 整链拒绝用例） |
| 后端 `cargo fmt -- --check` | PASS（EXIT=0） |
| 后端 `cargo clippy --all-targets -- -D warnings` | EXIT=0，零 warning |
| 前端变化面测试 `stepby.time.test.ts`、`stepby.dictTree.test.ts` | 2 文件 80 tests passed（time 46、dictTree 34） |
| 前端 `npm run typecheck` | EXIT=0 |
| 前端 `npm run lint`（eslint `.` `--max-warnings=0`） | EXIT=0 |
| 前端改动文件 `prettier --check` | EXIT=0，All matched files use Prettier code style |
| 全量测试 | 按「每十轮一次」约定本轮只跑变化面与影响面，未跑全量 |
| 文档门禁、手工守卫、graphify 与只读悬挂审计 | 结果见 §8 |

## 6. 同类横向检索

| 维度 | 检索键 | 命中与判定 |
| --- | --- | --- |
| 数据权限档位聚合 | `min_data_scope(` 全后端检索 | 生产消费共 5 处：`sys_dept_service`、`sys_role_service`（2 处）、`sys_user_service`、`sys_flow_service`；全部经唯一聚合函数 `min_data_scope`，修复单点覆盖所有权限链路；`is_valid_data_scope` 写入校验同源，未发现第二份档位合并实现 |
| 客户端 IP 提取与 XFF | `extract_client_ip(`、`x-forwarded-for` 全后端检索 | 提取实现唯一在 `utils/ip.rs`，生产调用 14 处覆盖 auth、限流、操作日志、权限中间件、SSO、WebAuthn、OAuth、备份、审计与 AI；所有调用点均经该函数，统一修复；日志文件工具与其它解析不涉及 XFF 信任链 |
| 时间戳字符串解析 | `parseDateInput(`、`parseInt(` 前端检索 | `parseDateInput` 是 `parseTime`/`formatDate`/`formatTime`、表格日期列、流程截止时间、租户与 PAT 工具的统一入口；修复后全部消费者受益；其余 `parseInt` 命中用于分页/数值输入，不承担时间戳长度语义 |
| 树构建函数 | `handleTree(` 前端检索 | 生产用于部门树（2 处）、菜单树（2 处）与代码生成菜单树（1 处），均调用同一 `utils/stepby.ts::handleTree`；未发现第二份通用树构建实现 |
| 原型键与脏数据防护 | `childrenListMap`、`Object.create(null)` 复核 | 其它树/字典映射已使用 `Map` 或安全键访问；本轮仅 `handleTree` 存在普通对象映射与 truthy `children` 缺陷，已收敛 |

## 7. 已知边界

- `min_data_scope` 只过滤白名单外脏值，不改写数据库历史行；非法档位被忽略后若所有角色都无有效档位返回 `None`，调用方按既有兜底收窄到本人/本部门，后续可通过数据修复脚本清洗旧值。
- XFF 整链严格解析后，如果上游代理写入非 IP 文本（如 `unknown`）将不再被采信，而是回退 X-Real-IP 或直连 peer；这是安全语义下的预期收紧，合法代理链不受影响。
- `parseDateInput` 对 10 位纯数字字符串继续按秒级解释，因此 10 位毫秒值（1970-01-12 附近）仍会被当作秒级；与既有“10 位按秒、其余按毫秒”的文档契约一致，不引入额外启发式。
- `handleTree` 仅防御输入结构；节点自身引用环、互引用仍按既有测试返回空树，不额外做环检测与断链重挂。
- 前一轮全量测试未运行，本轮继续遵循每十轮一次全量约定，仅验证变化面与影响面。

## 8. 提交、悬挂提交与 graphify

- 三仓代码/文档首次提交已完成：
  - 后端 `0f17cf13d04139aa24b1df865ea8c97b0a3b1772` `fix(backend,b541): filter invalid data scopes and reject malformed XFF chains`（2 文件 +52/−14，树 `28a365922742383ee5988c087cb08429293ab689`）。
  - 前端 `5febb4739f06b3147a2a3a8cc04ad730cf6c5935` `fix(frontend,b541): preserve leading-zero timestamps and harden tree building`（3 文件 +67/−6，树 `46f049ab771131f52d7f6e9f3b132bf9bf7dc94c`）。
  - 根仓 `38eaea551d407cfc749349d72ead017a0a4e58b6` `fix(b541): harden data scope whitelist, XFF chain parsing and frontend tool boundaries`（5 文件 +139/−4，树 `e1d677a27933d5b99de9a072e23cc2a7805f5369`），含本台账、`CHANGELOG.md`、悬挂审计基线与两个子模块指针。
- 首次文档门禁 `python scripts\run-gates.py --only doc --log _b541_docgate1.log`：**6 PASS / 0 FAIL / 1 UNRUN（共 7，198s）**；docgate 183.0s PASS（`cargo doc` 在 `RUSTDOCFLAGS=-D warnings` 下零告警）、dupdoc 1.4s PASS、docdeltasynth 10.3s PASS、metricsdoc 0.7s PASS、docnumsynth 1.8s PASS、docnum 0.3s PASS；docdelta 0.3s UNRUN 因首次提交后本轮无未提交 `.md` 差异（其采集面要求提交前差异，已在收尾门禁复跑覆盖）。
- graphify 已执行 `graphify update . *> _b541_graphify.log`（EXIT=0）：增量重提取 17/2732 个扫描文件（AST cache 0/50），重建 45364 nodes / 94666 edges / 1711 communities（b540 为 45362 / 94658 / 1704）；保留 415 saved labels，250 communities 按 hub 重命名；warning 55 个不支持扩展跳过、2 个 `.sql` 缺 `tree_sitter_sql`、1 个测试文件无发出符号（`stepby-vue/src/utils/stepby.dictTree.test.ts`）；`graphify-out/graph.json` 50,363,867 bytes 已被 ignore，不纳入提交。
- 前端 pre-commit 产生的新 lint-staged 备份 `cd8f8d0310ffda425b6fce356b19d4b603179da3`（树 `46f049ab771131f52d7f6e9f3b132bf9bf7dc94c`）与前端 HEAD 整树一致，`git diff --name-only cd8f8d03 5febb473` 输出为空；已生成归档包装 `629b00894fd096ff824203829422bc3288115a30` 前移 `refs/archive/lint-staged-backups`，并写入 dispositions 后运行 `python scripts\dangling_audit.py --update-baseline`，`archived` 段由 355 枚升至 **356 枚**；只读审计 `python scripts\dangling_audit.py` 核查根仓 11 枚、后端 4 枚、前端 26 枚合计 41 枚，EXIT=0 无新增。
- 收尾文档门禁 `python scripts\run-gates.py --only doc --log _b541_docgate2.log`：**7 PASS / 0 FAIL / 0 UNRUN（共 7，18s）**；docgate 5.0s PASS、dupdoc 0.9s PASS、docdeltasynth 9.5s PASS、docdelta 0.5s PASS（覆盖本轮未提交 `.md` 差异）、metricsdoc 0.6s PASS、docnumsynth 1.5s PASS、docnum 0.2s PASS。
- 基线更新后只读悬挂审计已复核为根仓 11 枚、后端 4 枚、前端 26 枚合计 41 枚，`archived` 356 枚逐枚 rev-list 覆盖，EXIT=0 无新增；表格字面竖线修正后复跑收尾文档门禁 7 PASS / 0 FAIL / 0 UNRUN（`_b541_docgate4.log`），11 项手工守卫全部 EXIT=0。

## 9. 文件清单

- 修改：`stepby-axum/src/common/data_scope.rs`
- 修改：`stepby-axum/src/utils/ip.rs`
- 修改：`stepby-vue/src/utils/stepby.ts`
- 修改：`stepby-vue/src/utils/stepby.time.test.ts`
- 修改：`stepby-vue/src/utils/stepby.dictTree.test.ts`
- 修改：`docs/optimization/dangling-audit-baseline.json`
- 新增：`docs/optimization/quality-batch-541-2026-12-16.md`
- 修改：`CHANGELOG.md`