# 质量批次 b527 — 流程图端点与默认边校验、自定义数据权限解析、Excel 工作表名净化

- 日期：2026-12-16
- 起点：根 `b6496207` / 前端 `5e61ae7b` / 后端 `f9297a51`（三仓 clean）
- 性质：流程图 `end` 出边与多默认边导致审批节点永不执行或分支歧义（P1）；自定义数据权限残缺 `AND` 被静默接受、合法字符串值被关键字黑名单误拒（P1/P2）；Excel sheet 名首尾单引号与控制字符未净化导致导出 500（P2）

## 1. 扫描取证

本轮扫描后端 `common`、`utils`、`service` 与前端 `utils`，并复核 b526 基线后的共享校验器与既有测试：

| 扫描面 | 结果 | 判定 |
| ------------------------------------------------------------------------------------------------ | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `common/flow_graph.rs::validate` 端点约束 | 只校验端点存在、自环、重复边与环，未禁止 `end` 出边与指向 `start` 的边；`end → approve` 能通过校验且 BFS 会把后续节点算作“可达”，但 `route_graph` 在 `end` 处立即返回，后续审批节点永不执行 | 确认真实缺陷（P1，可靠性）：保存期放行一条永不执行的审批分支，且可达性检查被绕过 |
| 同上，默认边唯一性 | 同一节点允许多条无条件出边；`route_graph` 按声明序只取第一条作为默认边，其余分支永远不可达但 BFS/环检测仍视为合法 | 确认真实缺陷（P1，可靠性）：图可保存但存在静默死分支，审批路径与设计意图不一致 |
| 同上，`EdgeCondition::validate` | 只校验操作符白名单，不校验值与操作符匹配；字符串值配 `>`、`>=`、`<`、`<=` 保存成功，直到单据提交求值才报错 | 确认真实缺陷（P2，提前失败）：应在保存期拒绝 `evaluate` 必然失败的组合 |
| `common/custom_scope.rs::split_and_fragments` | 切分后 `filter` 丢弃空片段，`status = '0' AND  AND dept_id = 1`（两个 AND 之间有多余空白）被切成有效两条件静默接受；解析契约要求残缺 `AND` fail-closed | 确认真实缺陷（P1，权限安全）：错误配置未报错，数据范围语义与管理员输入不一致 |
| 同上，`parse_single` 关键字黑名单 | 对整条片段 `to_uppercase().contains(bad)`，字符串字面量内的 `OR`、`SELECT`、`DROP`、括号、逗号、分号也被判注入；`'Rock OR Roll'`、`'SELECT'`、`'Acme (Beijing), Ltd.'` 等合法值被拒 | 确认真实缺陷（P2，可用性）：值已参数化绑定，黑名单应只检查引号外语法文本 |
| `common/excel.rs::sanitize_sheet_name` | 只替换 `[]:*?/\`、合并下划线并截断 31 字符；未处理 XLSX 禁止的首尾单引号与 XML 控制字符，`set_name` 返回错误后导出 500 | 确认真实缺陷（P2，导出可用性）：用户可配置标题/别名含引号或换行时导出失败 |
| `common/page.rs`、`upload_chunk.rs`、`write_guard.rs`、`token_binding.rs`、`encrypted_value.rs`、`config_policy.rs`、`features.rs`、`tenant.rs`、`http_status.rs` | 逐项复核边界、快照作用域、能力位白名单与失败分支 | 未发现新的确定缺陷；不改动既有契约 |
| `service/user_erasure_service.rs`、`user_private_data.rs`、`event_outbox_service.rs`、`acme_service.rs` | 复核注销清理、私有数据遗漏守卫、出网断路器与响应体截断 | 未发现新的确定缺陷；异常分支均有失败语义与测试覆盖 |
| 前端 `utils/redirect.ts`、`webauthn.ts`、`cronPreview.ts`、`telemetrySanitize.ts`、`menuQuery.ts`、`reportBoard.ts`、`backupExport.ts`、`emailRecipients.ts`、`phone.ts`、`queryUrl.ts`、`validate.ts`、`formValidate.ts`、`passwordRule.ts`、`tableColumnPersist.ts`、`webStorage.ts` | 与后端校验、脱敏、下载、重定向口径交叉复核 | 本轮无前端契约变化，保持零改动 |

## 2. 缺陷取证

- 流程图端点与默认边：`validate` 的边循环只判端点存在、自环、重复边与条件白名单；`end` 出边被接受。BFS 从 `start` 出发沿全部边遍历，`end → approve` 后的节点因此被算作“可达”，但 `route_graph` 到达 `end` 时直接 `return Ok(route)`，后续节点永不进入审批序列。多条无条件出边同理：唯一性未校验，默认边取声明序第一条，其余分支静默不可达。
- 条件操作符与值类型错配：`EdgeCondition::validate` 只检查 op 在六种比较符内；`evaluate` 对字符串值只允许 `=` 与 `!=`，其余返回错误。保存期放行导致管理员保存流程图成功，普通用户提交单据时才收到 400，且错误定位到运行时而非定义页。
- 自定义数据权限残缺 `AND`：`split_and_fragments` 扫描到分隔符后记录片段，末尾 `filter(|p| !p.trim().is_empty())` 丢弃空片段；`parse_custom_sql` 已先 `trim` 外层，但内层连续 `AND` 或多空白可产生空片段并被过滤，最终返回两条合法条件。按文法 `condition [AND condition ...]` 属于残缺表达式，应在解析期拒绝。
- 关键字黑名单误伤字面量：`parse_single` 先对整条片段大写化再查 `;`、`--`、`(`、`)`、`,`、`"`、反引号、`UNION`、`SELECT`、`DROP`、`DELETE`、`UPDATE`、`INSERT`、` OR `。解析后的值通过参数化绑定进入查询，字面量内这些字符不具备 SQL 语法作用；误拒会让昵称/公司名等正常过滤值无法配置。
- Excel sheet 名：`sanitize_sheet_name` 未剥离首尾单引号，也未替换控制字符；`rust_xlsxwriter::Worksheet::set_name` 对首尾单引号或 XML 非法控制字符返回错误，导出链路映射为 500。截断到 31 字符后也可能在末尾重新形成单引号。

## 3. 方案比较

| 方案 | 做法 | 结论 |
| -------------------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| A. 仅在前端流程图设计器限制端点与默认边 | 仅 UI 禁止连线和多条默认边 | 不采用：后端保存接口可直投 JSON 绕过，且旧图/导入图仍能入库；必须在 `FlowGraph::validate` 统一 fail-closed |
| B. 保存期校验端点/默认边唯一性并拒绝必然失败的字符串有序比较（采用） | 边循环拒绝指向 `start` 与从 `end` 出发；环检测后拒绝同节点多条无条件出边；`EdgeCondition::validate` 对字符串值只允许等值比较 | **采用**：把运行时才暴露的错误提前到保存期，同时保持“环”报错优先于默认边歧义，兼容既有测试期望 |
| C. 自动删除 `end` 出边或忽略多余默认边 | 保存时静默裁剪 | 不采用：静默改写管理员定义会掩盖配置错误，且无法让调用方知道分支被丢弃 |
| D. 自定义条件切分保留空片段并按文法拒绝（采用） | `split_and_fragments` 末尾始终追加余留片段（含空串），移除空片段过滤；`parse_single` 对空串返回解析错误 | **采用**：`parse_custom_sql` 既有 fail-closed 路径自然生效，残缺/连续 `AND` 返回 400 而不是静默接受 |
| E. 关键字扫描只检查引号外文本（采用） | 新增 `forbidden_token_outside_literal`，屏蔽单引号字面量（含双写转义）后再查注入关键字；字面量值仍走正则白名单与参数化绑定 | **采用**：保留防御性关键字拦截，同时允许 `'SELECT'`、`'Rock OR Roll'`、括号逗号等合法值；注入载荷在引号外仍被拒 |
| F. 直接删除 `parse_single` 关键字黑名单 | 完全依赖严格正则与参数化 | 不采用：正则已足够安全，但保留引号外黑名单可继续提供明显注入载荷的早拒与明确错误信息 |
| G. 工作表名统一净化而非调用方传静态名（采用） | `sanitize_sheet_name` 剥首尾单引号、控制字符替换下划线、截断后再剥尾随单引号并兜底 `Sheet1` | **采用**：两个导出入口（模板与通用导出）共用同一出口，调用方即使是用户自定义标题也不会触发 `set_name` 500 |
| H. 仅修单个调用方或忽略 `set_name` 错误 | 在调用点单独检查，或 `let _ = set_name` | 不采用：前者遗漏 `build_xlsx_inner` 等入口，后者会把错误吞掉生成默认 sheet 名导致静默偏差 |
| I. 前端同步改动 | 调整前端密码或工具逻辑 | 不采用：本轮复核未发现确定缺陷且跨仓契约无变化；`passwordRule` 旧字符集分支与后端 `pwd_chrtype=argon2` 的既有语义不属于本轮可确认缺陷 |

## 4. 落地

### F1 流程图端点、默认边与条件类型保存期校验（`common/flow_graph.rs`）

- 边校验阶段提前固定 `start_id`/`end_id`：拒绝 `e.to == start_id`（边不得指向 start）与 `e.from == end_id`（end 节点不得有出边），避免 `end → approve` 通过可达性却被 `route_graph` 丢弃。
- 环检测通过后新增默认边唯一性检查：同一 `from` 出现第二条 `condition.is_none()` 的出边即报“多条无条件默认出边（路由歧义）”；放在环检测之后保持既有环形图仍优先报“环”。
- `EdgeCondition::validate` 对字符串值拒绝 `>`、`>=`、`<`、`<=`，保存期提示“字符串条件值仅支持 = / != 比较符”，与 `evaluate` 的 fail-closed 行为对齐。
- 单测新增 `test_edge_out_of_end_rejected`、`test_edge_into_start_rejected`、`test_multiple_unconditional_outgoing_edges_rejected`、`test_string_condition_with_ordered_op_rejected_at_save`；既有 `test_cycle_rejected` 仍按“环”报错。

### F2 自定义数据权限残缺 AND 与字面量误拒（`common/custom_scope.rs`）

- `split_and_fragments` 去除空片段过滤，分隔符后的余留片段即使是空串也追加，交由 `parse_single` 的“空条件”错误 fail-closed；扫描改为按 ASCII 字节边界识别空白，避免把多字节字符续字节误判为空白。
- 新增 `forbidden_token_outside_literal`：扫描单引号字面量并屏蔽其内容（正确处理 `''` 双写转义），仅对引号外文本做注入关键字/字符检查；`parse_single` 改调用该函数。
- 单测新增 `accepts_keywords_and_punctuation_inside_string_literals`（`'Rock OR Roll'`、`'SELECT'`、`'DROPBOX'`、`'Acme (Beijing), Ltd.'`、`'O''Brien; --'` 放行并断言还原值）与 `rejects_leading_trailing_or_dangling_and`（首尾残缺与连续 `AND` 全拒绝）；既有注入用例保持拒绝。

### F3 Excel 工作表名首尾单引号与控制字符净化（`common/excel.rs`）

- `sanitize_sheet_name` 先 `trim_matches('\'')` 剥首尾单引号，替换 `[]:*?/\` 与 `char::is_control()` 为 `_`，合并连续下划线，截断 31 字符后再剥一次尾随单引号；空串/纯空白/纯下划线兜底 `Sheet1`。
- 既有 `sanitize_sheet_name_replaces_illegal_chars_and_truncates` 扩充断言：`'季度报表'` → `季度报表`、单个 `'` → `Sheet1`、`a\nb\tc` → `a_b_c`、31 字符截断落在引号上被剥离；并通过 `build_xlsx_inner("'a:b'\n[c]", ...)` 验证 `rust_xlsxwriter` 接受且可回读。

### F4 判据与验证口径

- 后端变化面 **3 组定向过滤 91 tests passed**：`common::flow_graph::tests` 32、`common::custom_scope::tests` 35、`common::excel::tests` 24。
- 直接调用面 **4 组 43 tests passed**：`service::flow_definition_service` 1、`service::sys_flow_service` 20、`repository::sys_user` 6、`service::report_dataset_service` 16。
- 守卫与不变量 **4 组 40 tests passed**：`handler::api_contract_guard` 24、`handler::url_format_guard` 5、`handler::no_panic_guard` 7、`common::fuzz_invariants` 4。
- `cargo fmt -- --check`、`cargo clippy --lib -- -D warnings` 均 PASS 且零 warning；本轮前端零改动；全量测试按每十轮一次约定未跑。

## 5. 验证

| 命令 | 结果 |
| ------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------- |
| 后端 `cargo fmt -- --check` | PASS |
| 后端 `cargo clippy --lib -- -D warnings` | PASS；0 warning / 0 error |
| 后端 `cargo test --lib common::flow_graph::tests` | **32 tests passed** |
| 后端 `cargo test --lib common::custom_scope::tests` | **35 tests passed** |
| 后端 `cargo test --lib common::excel::tests` | **24 tests passed** |
| 后端 `service::flow_definition_service` | **1 test passed** |
| 后端 `service::sys_flow_service` | **20 tests passed** |
| 后端 `repository::sys_user` | **6 tests passed** |
| 后端 `service::report_dataset_service` | **16 tests passed** |
| 后端 `handler::api_contract_guard` | **24 tests passed** |
| 后端 `handler::url_format_guard` | **5 tests passed** |
| 后端 `handler::no_panic_guard` | **7 tests passed** |
| 后端 `common::fuzz_invariants` | **4 tests passed** |
| 后端测试日志 `_b527_*.log` | 均为 PASS，未见 warning 或 error |
| 文档门禁 | 写文档后执行 `python scripts\\run-gates.py --only doc` 与 11 把手工文档守卫，结果见 §8 |
| 全量测试 | 按“每十轮一次”约定本轮仅跑变化面与影响面，未跑全量 |

## 6. 同类横向检索

| 维度 | 检索键 | 命中与判定 |
| -------------------- | -------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| 流程图校验 | `FlowGraph::parse_and_validate`、`route_graph`、`flow_definition_service`、`sys_flow_service` | 流程图唯一后端校验器为 `FlowGraph::validate`；保存定义（`flow_definition_service`）与提交路由（`sys_flow_service`）均走同一入口，本轮校验覆盖全部链路。`route_graph` 本身未改，已由校验层保证不会遇到 `end` 出边或多默认边。 |
| 自定义权限解析 | `parse_custom_sql`、`split_and_fragments`、`derive_user_custom_conditions`、`validate_condition_types` | `parse_custom_sql` 仅 `sys_user` 仓库与派生层调用；空片段处理与引号感知黑名单在公共解析器收口，派生层 fail-closed 与类型预检保持不变；`repository::sys_user` 6 测试通过。 |
| Excel 工作表名 | `sanitize_sheet_name`、`set_name`、`build_xlsx_inner`、`build_import_template_bytes` | 两个 `set_name` 调用点（导入模板、通用导出）均已接同一 `sanitize_sheet_name`；无第二处裸传 sheet 名。`report_dataset_service` 16 测试通过，`excel` 模块 24 测试通过。 |
| 共享模块复核 | `page`、`upload_chunk`、`write_guard`、`token_binding`、`encrypted_value`、`config_policy`、`features`、`tenant`、`http_status` | 逐项复核未发现新的确定缺陷，未扩大改动面。 |
| 服务层复核 | `user_erasure_service`、`user_private_data`、`event_outbox_service`、`acme_service` | 注销清理字段与令牌吊销、私有数据遗漏守卫、出网断路器与响应体截断均已有闭环；未发现新的确定缺陷。 |
| 前端候选复核 | `src/utils` 下重定向、WebAuthn、Cron 预览、遥测脱敏、查询参数、表单校验等 | 与既有跨仓契约一致；本轮无确定缺陷，前端零改动。 |

## 7. 已知边界

- 流程图仍只支持单入口 `start` 与单出口 `end`，且每个节点只允许一条无条件默认出边；多分支必须用条件边加唯一默认边表达。若未来支持并行分支，需要重新设计 `route_graph` 执行语义与可达性检查。
- 字符串条件值仅支持 `=` 与 `!=`；要按字典序比较需新增明确操作符白名单与求值语义，本轮不扩展。
- 自定义 `custom_sql` 的黑名单只检查引号外文本；字面量内允许任意字符（除未转义单引号），值仍通过参数化绑定进入数据库，不拼 SQL 文本。列白名单与整数/文本类型兼容性预检保持原样。
- Excel sheet 名遇到首尾单引号时采用剥离而非替换；若调用方依赖原样保留引号，需要改为替换策略并同步测试。控制字符（含换行、制表符）统一替换为下划线并合并连续下划线，截断后长度仍不超过 31 字符。
- 按约定本轮不跑全量测试套件；前端无改动，未重复执行前端构建与性能预算。

## 8. 提交、悬挂提交与 graphify

- 后端代码提交：`ecb339481e8daba7ba10f5cfd7d7ac33cea35d7a` `fix(backend,b527): harden flow graph validation, custom scope parsing and sheet names`（3 文件，+210/−31）；后端树 `4b5dc2ec0a0cad45fcef802235c61a04ce5fa94d`。
- 前端提交：本轮前端零改动，沿用起点 `5e61ae7b96e49d553dbb5334b44f65586cc8dca5`，未触发 lint-staged 备份，无新增悬挂。
- 文档门禁：写文档后执行 `python scripts\\run-gates.py --only doc` 首跑 **7 把全 PASS**（docgate 50.2s、dupdoc 0.9s、docdeltasynth 5.8s、docdelta 0.4s、metricsdoc 0.5s、docnumsynth 1.2s、docnum 0.2s，共 59s）；11 把手工文档守卫（md_table_guard、doc_heading_guard、doc_entry_glue_scan --gate、doc_dup_guard --gate、md_surface --consistency、doc_delta_guard、doc_baseline_check --gate、n_claim_check、doc_num_guard、n_ref_check --gate、eol_discipline）全部 **EXIT=0**；回填本段后复跑仍 **7/7 PASS** 且 11 把守卫全部 **EXIT=0**。
- 根仓文档首次提交：`7281f9a0ec8d8e3242b64a45cc4264645f3f5525` `fix(b527): harden flow graph, custom scope and excel sheet names with batch ledger`（本台账 + `CHANGELOG.md` + 后端子模块指针 `ecb33948`，3 文件 +143/−1，树 `35e69b26882f31653358ddf0b46d71c5100b41f5`）；本段实测值回填后再做一次根仓文档提交。
- graphify：根仓首次提交后执行 `graphify update .`，增量重提取 **16/2718** 个扫描文件（AST 缓存 0/49），重建 **45025 nodes / 94399 edges / 1676 communities**（b526 为 45000 / 94346 / 1689）；427 个已保存标签，1676 个社区按 hub 重命名 252 个；warning 为 55 个无受支持扩展名文件跳过、2 个 `.sql` 缺 `tree_sitter_sql`；`graphify-out/graph.json` **50,101,827 bytes**，产物被 `.gitignore` 忽略，不入库。
- 只读悬挂审计：`python scripts\\dangling_audit.py` 在提交后复核，输出根仓 **11**、前端 **26**、后端 **4**，合计 **41 枚**；归档引用 `refs/archive/lint-staged-backups` 逐枚覆盖 archived 段登记的 **345 枚**；baseline 已存在且无新增不可达提交，无需 `--update-baseline`，审计绿灯；回填提交后终态复核仍为 41 枚、baseline 未改。

## 9. 文件清单

- 修改：`stepby-axum/src/common/custom_scope.rs`
- 修改：`stepby-axum/src/common/excel.rs`
- 修改：`stepby-axum/src/common/flow_graph.rs`
- 新增：`docs/optimization/quality-batch-527-2026-12-16.md`
- 修改：`CHANGELOG.md`