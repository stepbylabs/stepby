# 质量批次 b560 — 数据权限规则部门子树求值失效、编辑状态回退与操作符/值类型组合校验收敛

- 日期：2026-12-17
- 起点：根 `21cfaaa0fb4e499c01d8bc1f4098fccc1afc9545` / 后端 `a94998bdeddce9dacb857dda7198bbc423a145f7` / 前端 `205a0261c520bd30a26638cae9f01e0c5e1f3884`（三仓 clean，b559 终态）
- 性质：P1 数据权限正确性与可见范围回退 + P1/P2 软删对象可被静默编辑 + 前端表单校验与后端权威判据漂移

## 1. 扫描取证

本轮对全部服务层编辑/写入口、数据权限规则求值与校验链路、前端数据规则表单及校验单一事实源做完整复核：

| 扫描面 | 结果 | 判定 |
| --- | --- | --- |
| `stepby-axum/src/service/data_rule_service.rs::build_conditions` | `current_dept_children` 先在 `value_expr` 中算出 `ctx.dept_children` 的 Vec 表达式，但随后 `op = in` 分支忽略 `value_expr`，只拆分 `r.rule_value` 字面量；其他操作符则把 Vec 交给标量 `eq/ne/gt/lt/ge/le` 比较。实体注释明确该值类型是“当前用户部门及全部后代部门 ID（in 语义）”。 | 确认真实缺陷（P1 安全/数据权限：动态子树完全失效，`in` 退化为常量列表，非 `in` 生成非法 SQL） |
| `data_rule_service.rs::validate_dto` 与前端 `utils/dataRuleRules.ts` | 写入侧放行 `current_dept_children` 搭配任意操作符；`op=in` 强制要求 `rule_value` 且放行 `current_user/current_dept/current_tenant` + `in`（求值期按常量列表处理）；前端 `ruleValueRequired` 仍按“fixed 或 in”显示输入框，校验只拦 `like` + 非 fixed。 | 确认真实缺陷（P1/P2 契约漂移：配置语义与实际查询不一致，前端引导用户填无效规则值） |
| `data_rule_service.rs::save` 编辑分支 | `am.status` 直接用 `dto.status.clone().unwrap_or_else(... "0")` 写入：未传 `status` 时把停用规则（`1`）重置为启用（`0`），直接放宽该角色数据可见范围。 | 确认真实缺陷（P1 正确性/安全，与 b556 `report_dataset_service`、b559 编辑路径同族） |
| `data_rule_service.rs::save` / `remove` 软删对象 | 两处均只按主键 `find_by_id`，未过滤 `del_flag = "0"`。编辑已软删规则会把字段改写并返回成功但列表不可见；重复删除会再次返回成功并重复写审计；`remove` 的落库时间与审计快照时间各取一次 `now_naive()`。 | 确认真实缺陷（P2 正确性/审计一致性：已删对象仍接受写请求且时间快照可能不一致） |
| 全后端状态字段编辑路径 | 检索 `dto.status` 与 `unwrap_or_else` 写入点：`report_dataset_service` 已在 b556 保留旧值；`sys_dict_service`、`sys_msg_service`、`sys_notice_service`、`sys_post_service`、`sys_job_service`、`sys_web_hook_service`、`sys_role_service` 均已保留旧值；其余命中均为新增默认值。 | 横向确认仅 `data_rule_service` 漏修，已一并修复 |
| 前端数据规则页面与测试 | `ruleValueRequired`、`valueType` validator、`dataRule/index.vue` 输入框可见性与提交载荷、双语校验文案、`dataRuleRules.guard.test.ts` 均需跟随新组合契约更新。 | 确认需要同步修改并补守卫 |

## 2. 缺陷取证

- `current_dept_children` 求值：管理员配置 `field_name=dept_id`、`op=in`、`value_type=current_dept_children` 时，旧实现进入 `in` 分支后只读 `rule_value`（为空则整条规则被跳过；有值则按字面量 ID 列表匹配）；若配置 `op=eq`，`field_expr.eq(Expr::value(vec))` 会生成对元组/数组值的标量比较，SQLite 执行报错。真迁移库回归用例用 `dept_children=[10,11]` 对 4 个用户求值，修复后仅命中部门 10/11 内的 3 个用户。
- 编辑状态回退：存量规则 `status="1"`（停用），调用方只提交改名/规则值请求且不传 `status`，旧实现把状态写回 `"0"`，该规则立即在 `rules_for_roles` 的 `status="0"` 过滤中生效——一次文本修改静默放宽数据权限。
- 软删对象：规则软删后 `del_flag="1"` 且角色绑定已清空；旧编辑接口仍命中该行并更新字段、重新绑定角色（但读侧仍过滤 `del_flag="0"`，调用方得到成功却看不到规则），重复删除同样成功并追加重复删除审计。
- 前端漂移：选择 `current_dept_children` + `in` 时旧 UI 仍强制显示规则值输入框并把旧值发往后端；选择 `current_user` + `in` 时也能提交成功但实际按手填常量列表过滤；`current_dept_children` + `eq` 在 UI 无任何字段级报错。

## 3. 方案比较

| 方案 | 做法 | 结论 |
| --- | --- | --- |
| A. 只修求值分支，不收紧写入组合 | `current_dept_children` 改走动态 IN，其余组合沿用旧逻辑 | 不采用：`current_user/current_dept/current_tenant` + `in` 仍会形成“配置动态、实际常量”的静默漂移，且 `current_dept_children` + `eq` 仍可落库 |
| B. 只加写入校验，不改求值 | 拒绝非法组合，但存量脏规则与已保存的 `current_dept_children + in` 仍按旧错误逻辑执行 | 不采用：无法修复已有规则，且存量非法 SQL 风险仍在 |
| C. 求值 + 写入组合 + 前端同源 + 编辑/软删保护一起收敛（采用） | `current_dept_children` 无条件按部门子树 IN 求值；写入侧限定组合并仅对 `fixed` 要求规则值；编辑保留未传 `status`；编辑/删除拒绝已软删规则；前端 `ruleValueRequired` 仅认 `fixed`、校验器同步两条组合约束 | **采用**：后端权威判据与前端表单单一事实源一致，存量 `current_dept_children` 规则自动按正确语义求值，显式传入字段与新增默认语义不变 |
| D. 把 `current_dept_children` 从白名单移除 | 彻底禁用动态子树 | 不采用：实体与调用链均以该能力为设计组成，移除会无故砍掉既有能力并破坏数据范围配置 |

## 4. 落地

### F1 后端主项：数据权限规则求值与组合校验（`src/service/data_rule_service.rs`）

- `build_conditions` 在标量求值前截获 `value_type == "current_dept_children"`：`ctx.dept_children` 非空时直接 `field_expr.is_in(ctx.dept_children.clone())`，空集仍按既有约定跳过；不再进入 `rule_value` 字面量 `in` 分支，也不再把 Vec 交给标量比较。
- `validate_dto` 新增组合判据：
  - `current_dept_children` 只允许 `op == "in"`，否则返回 `error.dataRule.dept_children_requires_in`；
  - `op == "in"` 只允许 `fixed` 或 `current_dept_children`，否则返回 `error.dataRule.in_requires_fixed_or_dept_children`；
  - `op == "in"` 的规则值必填仅对非 `current_dept_children` 生效，`current_dept_children` 不再被要求手填无意义列表。
- 新增双语错误文案 `locales/zh-CN.yml` / `locales/en-US.yml`。
- 新增/更新回归测试：
  - `validate_in_op_requires_value_list`：标量动态类型 + `in` 即使带值也拒绝；`in + fixed` 空值拒绝、有值放行；`in + current_dept_children` 无值放行。
  - `validate_current_dept_children_requires_in_operator`：`eq/ne/gt/lt/ge/le/like` 全部 400，`in` 放行。
  - `current_dept_children_condition_filters_by_subtree`：`migrated_db()` 真迁移库插入规则、角色绑定与 4 个用户（部门 10/11/20/10），执行 `build_conditions` 产出的 SeaORM 条件后仅返回部门 10/11 的 3 个用户。

### F2 后端编辑与软删保护（`src/service/data_rule_service.rs`）

- `save` 编辑分支查询后过滤 `del_flag == Some("0")`，已软删规则返回 `404 error.dataRule.not_found`。
- 编辑前解析 `next_status = dto.status.clone().unwrap_or_else(|| existing.status.clone())`，未传保留原状态，显式 `"0"`/`"1"` 仍更新；审计 after 继续取库内更新结果。
- `remove` 同样过滤 `del_flag == Some("0")`；软删落库与 DELETE 审计快照共用同一个 `removed_at` 时间点。
- 新增 `edit_preserves_status_when_omitted_and_rejects_deleted_rule`：真迁移库验证未传 `status` 保留 `"1"`、改名生效；软删后编辑与再次删除均 404。

### F3 前端配套：表单单一事实源与页面交互

- `utils/dataRuleRules.ts`：
  - `ruleValueRequired(valueType)` 仅对 `fixed` 返回 true，函数签名去掉已无意义的 `op` 参数；
  - `valueType` validator 在 `like` 规则之后增加 `current_dept_children` 非 `in` 与 `in` 非 `fixed/current_dept_children` 两条组合校验，错误键与后端一一对应；
  - 文件头契约注释同步更新。
- `views/system/dataRule/index.vue`：输入框可见性与提交载荷改用 `ruleValueRequired(form.valueType)`；操作符 `el-select` 变更时联动复校 `valueType`，纠正组合后不留旧红字。
- `i18n/locales/zh-CN/system.ts` / `en-US/system.ts`：新增 `deptChildrenRequiresIn`、`inRequiresFixedOrDeptChildren`，更新 `valueRequired` 为仅 fixed 必填。
- `utils/dataRuleRules.guard.test.ts`：更新 L3/L4/L6 断言并新增 L7，逐字钉住后端两条组合判据源码形态与前端校验输出；全部 8 项通过。

## 5. 验证

| 命令 | 结果 |
| --- | --- |
| 后端定向模块 `cargo test --lib service::data_rule_service::tests::` | 10 passed、0 failed（3.14s） |
| 后端影响面 `cargo test --lib data_rule_dept_subtree_reads_propagate_failures` | 1 passed、0 failed |
| 后端 `cargo fmt -- --check` | FMT_EXIT=0 |
| 后端 `cargo clippy --all-targets -- -D warnings` | CLIPPY_EXIT=0，零 warning（`Finished dev profile ... in 41.37s`） |
| 后端完整集成套件 | 按每十轮全量约定本轮未跑；本机 Redis 6379 未启动，完整 integration_tests 依赖该 fixture（沿用 b555～b559 边界） |
| 前端变化面 `npx vitest run src/views/system/dataRule src/utils/dataRuleRules.guard.test.ts` | 5 文件 19 passed、0 failed（dataRuleRules.guard 8、endpoint 2、payload 3、race 2、page 4） |
| 前端 `npm run typecheck` | TYPECHECK_EXIT=0 |
| 前端 `eslint` / `prettier --write` 改动 5 文件 | ESLINT_EXIT=0，格式检查通过 |

## 6. 同类横向检索

| 维度 | 检索键 | 命中与判定 |
| --- | --- | --- |
| 状态字段编辑保留 | 检索 `dto.status` 写入与 `unwrap_or_else` 组合（排除测试） | 仅 `data_rule_service` 编辑分支把 `None` 回落 `"0"`；`report_dataset_service` 已在 b556 保留旧值，dict/msg/notice/post/job/webhook/role 均已保留；其余为新增默认启用，不需改 |
| 软删对象编辑/删除 | 核对 data_rule 的删除标记语义（`del_flag="1"` 软删、列表过滤 `"0"`） | `save` 与 `remove` 均补 `del_flag=="0"` 过滤；`sys_role_service` 等已有同类删除态检查，不扩大改动面 |
| `current_dept_children` 全仓引用 | 检索后端、前端与文档 | 仅 `data_rule_service` 求值/校验、`entity/sys_data_rule.rs` 语义注释、`sys_user_service` 构造 `DataRuleContext.dept_children`、前端值类型常量/表单；`sys_user_service` 构造上下文不需改，求值修复后自动生效 |
| 其他值类型求值 | 复核 `fixed/current_user/current_dept/current_tenant` 与 `like/in/比较符` | 行为保持：`fixed` 数值/字符串类型感知绑定不变，`current_dept` 无部门仍跳过，`like` 仍仅 fixed 且空值跳过，租户域隔离不变 |
| 前端测试与文案 | 运行 dataRule 目录全部测试并核对双语键 | 5 文件 19 passed；新增键在 zh-CN/en-US 同步，无缺键 |

## 7. 已知边界

- 存量脏数据：历史上以 `current_dept_children` + 非 `in` 保存的规则，升级后求值阶段统一按动态部门子树 IN 执行（避免旧的非法 SQL/字面量漂移），不再因操作符不同而报错；新写入会拒绝该组合。
- 历史上以 `current_user/current_dept/current_tenant` + `in` 保存的规则，求值阶段保持“按 `rule_value` 逗号列表匹配”的旧执行路径，避免升级即改变既有数据可见范围；新写入会拒绝该组合并提示改用 `fixed + in` 或单值比较符。
- `current_dept_children` 的 `ctx.dept_children` 为空时仍按既有约定跳过该规则（与 `sys_user_service` 读取部门子树失败的显式报错链路配合），本轮未改变该策略。
- 完整集成套件按每十轮全量约定及本机 Redis 边界未跑；本轮只运行数据规则模块、受影响用户服务测试与前端 dataRule 变化面。

## 8. 提交、悬挂提交与 graphify

- 起点基线三仓 clean：根 `21cfaaa0fb4e499c01d8bc1f4098fccc1afc9545`、后端 `a94998bdeddce9dacb857dda7198bbc423a145f7`、前端 `205a0261c520bd30a26638cae9f01e0c5e1f3884`。
- 后端代码提交 `34f1998e3dd0609307893ef2cca2912e3e7d91b8` `fix(backend,b560): fix data rule subtree evaluation and edit semantics`（3 文件 +265/−65）。
- 前端代码提交 `51ae706812a4e12161273b0b56ef3d49c54e6550` `fix(frontend,b560): align data rule form validation with backend`（5 文件 +100/−27）。
- 前端提交触发 pre-commit lint-staged 自动备份 `6124608e1d81d89c8e8ae99256b01d6861d96b59`（`WIP on main: 205a0261`）：`git rev-parse 6124608^{tree}` 与 HEAD `51ae706^{tree}` 逐字符相同（`34b84b357009ea4318e49cd5096967b959defbce`），`git diff --name-only 6124608 51ae706` 为空 ⇒ 无独有内容缺失；以旧归档 tip `4739b4e0d6c2d7af11a3656baf38a5df8e84bd64` 与备份枚为父生成归档包装 `f3a5fc3b33eb4aeae4b7de2ff7d6e4e71068f233`（tree=HEAD^{tree}）并前移 `refs/archive/lint-staged-backups`，两枚 `merge-base --is-ancestor` 核对均 EXIT=0。证据写入 `docs/optimization/dangling-audit-baseline.json` 的 dispositions，`--update-baseline` 后 archived 由 372 增至 373，只读审计 `python scripts\dangling_audit.py` 维持 43 枚（根 11 / 后端 6 / 前端 26）且 EXIT=0。
- graphify 已执行 `graphify update . *> _b560_graphify.log`（EXIT=0）：增量重提取 20/2760 个扫描文件，重建 45920 nodes / 95691 edges / 1706 communities（b559 为 45900 / 95683 / 1680）；保留 400 saved labels，257 communities 按 hub 重命名；warning 为 55 个不支持扩展跳过、2 个 `.sql` 缺 `tree_sitter_sql`、2 个 i18n TS 文件未产出符号；`graphify-out` 已被 ignore，不纳入提交。
- 根仓首提交 `37667fa44afa19735cb9d9b064469efadf396466` `docs(b560): record data rule subtree evaluation and edit fixes`（本台账、`CHANGELOG.md`、悬挂基线归档登记与后端子模块指针；5 文件 +143/−4）。
- 首轮文档门禁（`python scripts\run-gates.py --only doc --log _b560_docgate1.log`）：**PASS 7 / FAIL 0 / UNRUN 0**（7 把合计 153s，EXIT=0；docdelta 采集到 2 份未提交 md、新增 137 行并通过）。

### 收尾记录

- 收尾文档门禁（`python scripts\run-gates.py --only doc --log _b560_docgate2.log`）：**PASS 7 / FAIL 0 / UNRUN 0**（7 把合计 11s，EXIT=0；docdelta 在有未提交台账差异时真实执行并通过）。
- 收尾 11 项手工守卫逐项运行并打印 EXIT，全部 EXIT=0（`md_table_guard.py`、`doc_heading_guard.py`、`doc_entry_glue_scan.py --gate`、`doc_dup_guard.py --gate`、`md_surface.py --consistency`、`doc_delta_guard.py`、`doc_baseline_check.py --gate`、`n_claim_check.py`、`doc_num_guard.py`、`n_ref_check.py --gate`、`eol_discipline.py`）；首跑 `md_table_guard` 捕获本台账表格单元格内的 `||` 字面竖线，改写该单元格后复跑全部通过；台账定稿后终态以根仓最终文档提交为准。

## 9. 文件清单

- 修改：`stepby-axum/src/service/data_rule_service.rs`
- 修改：`stepby-axum/locales/zh-CN.yml`
- 修改：`stepby-axum/locales/en-US.yml`
- 修改：`stepby-vue/src/utils/dataRuleRules.ts`
- 修改：`stepby-vue/src/utils/dataRuleRules.guard.test.ts`
- 修改：`stepby-vue/src/views/system/dataRule/index.vue`
- 修改：`stepby-vue/src/i18n/locales/zh-CN/system.ts`
- 修改：`stepby-vue/src/i18n/locales/en-US/system.ts`
- 新增：`docs/optimization/quality-batch-560-2026-12-17.md`
- 修改：`CHANGELOG.md`
- 修改：`docs/optimization/dangling-audit-baseline.json`（登记 lint-staged 备份归档）