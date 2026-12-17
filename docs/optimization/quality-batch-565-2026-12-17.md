# 质量批次 b565 — 数据权限规则编辑/删除并发竞态（删后复活、重复 DELETE 审计）与前端删除连点

- 日期：2026-12-17
- 起点：根 `5c7c98c27a5eda34e10d246112a620540f1ea87a` / 后端 `edca603fd4b115cb481a9f3b9f73b95afd7cf2e5` / 前端 `9ca10d5486c5573dc01e9172dd3295533e435b3e`（三仓 clean，b564 终态）
- 性质：P1 数据权限并发正确性（删后编辑复活规则/重新绑定角色；双删重复 DELETE 审计）+ P2 UX（删除按钮连点双确认双请求）

## 1. 扫描取证

| 扫描面 | 结果 | 判定 |
| --- | --- | --- |
| `service/data_rule_service.rs::save` 编辑分支 | 在事务内读到 `existing` 后，直接把 `existing.into()` 改成 ActiveModel 并无条件 `am.update(&txn)`。若另一请求已删除该规则（`del_flag='1'` 且清空角色绑定），编辑 UPDATE 仍按主键命中已删行（SET 不含 `del_flag`），随后 `set_role_bindings` 重新写入角色绑定并写一条 UPDATE 审计 ⇒ **已删的数据权限规则被复活且重新生效**；并发两编辑则后写者静默覆盖先行变更，审计 before/after 交错失真。 | 确认真实缺陷（P1 数据面授权正确性/审计） |
| `service/data_rule_service.rs::remove` | `existing` 在事务外读取，事务内无条件 `am.update(&txn)` 软删。并发双删两个请求都通过存在检查、都影响一行、各写一条 DELETE 审计并重复清绑定；并发编辑刚提交后删除还可能拿陈旧 `existing` 作为删除快照，审计内容与库中真实被删状态不一致。 | 确认真实缺陷（P1 并发审计/删除幂等） |
| `views/system/dataRule/index.vue::removeRule` | 直接 `await confirmAction` 后发 DELETE，无同步互斥闸也无在途 loading。连点删除会弹两个确认框、依次确认后发出两次 DELETE，第二次对已删规则 404；与 b152 flow 设计器同类，数据规则页此前漏了 `useRowActionGuard`。 | 确认真实缺陷（P2 UX/重复请求） |
| 其它 service 写口 | `flow_definition_service` 已有 update_time CAS + 条件写（b350/b564）；`report_dataset_service` 有整文件禁止无条件写的守卫；`sys_web_hook_service`、`sys_menu_service`、`sys_role_service` 的写口均在事务/仓库层带既有约束。剩余 `user_erasure_service` 是不可逆匿名化单写、`scim_service` 有统一审计出口且由外部管理面低频调用，不在本批数据权限主线扩大改动。 | 已核查，本轮不改 |

## 2. 方案比较

| 方案 | 做法 | 结论 |
| --- | --- | --- |
| 仅在 `remove` 加 `del_flag='0'` 条件 | 单修删除重复审计，不修编辑 | 不采用：编辑与删除互竞时仍会把已删规则写回字段/重新绑定角色，风险更高 |
| 引入独立写闸（按规则 id 分片） | 读-改-写整窗互斥 | 可备选但需给 Service 注入 SharedStore 并改造构造点；同库行级 CAS 更贴合单行状态机且可跨实例生效 |
| 编辑/删除统一改为事务内读 + `update_time` 快照 CAS + `del_flag='0'` + 影响行数校验（采用） | `save` 编辑与 `remove` 都用条件 UPDATE 认领当前行，`rows_affected != 1` 时区分「已删 404」与「并发改 409」，失败不写审计/不动绑定；前端删除改走 `useRowActionGuard` 同步互斥并绑定按钮 loading | **采用**：不新增外部依赖，单行 CAS 对 SQLite/PG/MySQL 行为一致，同时收口删除重复审计与编辑复活两类竞态 |

## 3. 落地

### F1 后端数据规则编辑 CAS（`src/service/data_rule_service.rs::save`）

- 编辑分支保留事务内读取 `existing`（含 `del_flag='0'` 过滤），记录 `snapshot_update_time = existing.update_time` 与 `before_rule` 快照。
- 将 `am.update(&txn)` 改为 `sys_data_rule::Entity::update_many().set(am)`，WHERE 限定 `rule_id = id`、`del_flag='0'`，并按 `update_time` 快照比对（有值 `eq`，存量 NULL 用 `is_null()`，避免 `= NULL` 恒假）。
- `rows_affected != 1` 时回读存活行：行已不存在/已删返回 404 `error.dataRule.not_found`；行仍存活（并发编辑）返回 409 `error.dataRule.conflict`。事务整体回滚，不写 UPDATE 审计、不改角色绑定。
- 成功后续用 `find_by_id + del_flag='0'` 回读真值行写 `audit_update`，不用 DTO 拼装。

### F2 后端数据规则删除 CAS（`src/service/data_rule_service.rs::remove`）

- 把存在性/归属读取移入事务内并带 `del_flag='0'`，获取真实的 `update_time` 快照。
- 软删改为 `update_many().set(am)`，WHERE 限定 `rule_id`、`del_flag='0'` 并匹配 `update_time` 快照；`rows_affected != 1` 时区分已删 404 与并发改 409，直接返回使事务回滚（不清绑定、不写 DELETE 审计）。
- 成功后回读软删后的库内行作为 `audit_delete` 快照（`del_flag='1'` + 删除时刻），再删 `sys_role_data_rule` 绑定并提交。

### F3 双语错误文案

- `locales/zh-CN.yml` 与 `locales/en-US.yml` 的 `error.dataRule` 新增 `conflict`：中文「规则已被其他操作修改或删除，请刷新后重试」，英文「The rule was modified or deleted by another operation; please refresh and retry」。

### F4 前端删除同步互斥（`views/system/dataRule/index.vue`）

- 引入 `useRowActionGuard<number>`：`removeRule(id)` 通过 `guardRemoveRule(id, confirm, action)` 执行，同步 `busy` 在确认框 `await` 之前占位，连点第二次直接返回不弹第二个确认框；动作失败由 `onError` 记 DEV 日志，取消不触发请求。
- 删除按钮绑定 `:loading="deletingIds.includes(scope.row.ruleId)"`，提供在途反馈并阻止重复点击。

### F5 守卫与回归测试

- 后端形状锁 `edit_and_remove_guard_affected_rows_and_concurrent_writes`：钉住 save/remove 的 `update_time` 快照 CAS（含 NULL 形态）、`DelFlag.eq("0")`、`rows_affected != 1`、409 conflict / 404 not_found，并禁止回退到 `am.update(&txn)`。
- 后端真迁移库回归 `remove_writes_single_delete_audit_under_repeat_delete`：新建规则→首次删除成功→重复删除必须 404→`sys_audit_change` 中该规则 DELETE 审计恰好 1 条。
- 前端 `dataRulePage.test.ts` 新增「连点删除：确认框与 DELETE 都只发生一次」：pending 确认框期间连续调用两次 `removeRule(9)`，断言 `confirmAction` 只调用 1 次、DELETE 请求 1 次、成功提示 1 次。

## 4. 验证

| 命令 | 结果 |
| --- | --- |
| 后端 `cargo test --lib service::data_rule_service::tests::` | 12 passed、0 failed（3.28s；含新增 2 项） |
| 后端 `cargo fmt -- --check` | FMT_EXIT=0 |
| 后端 `cargo clippy --all-targets -- -D warnings` | CLIPPY_EXIT=0，44.56s 零 warning |
| 后端完整集成套件 | 按每十轮全量约定本轮未跑；本机 Redis 6379 未启动，沿用前几批边界 |
| 前端 `npx vitest run src/views/system/dataRule src/utils/dataRuleRules.guard.test.ts` | 5 Test Files / 20 Tests passed（prettier 后复跑同样 20 passed） |
| 前端 `npx prettier --write`（改动 2 文件） | EXIT=0 |
| 前端 `npx eslint`（改动 2 文件，`--max-warnings=0`） | ESLINT_EXIT=0 |
| 前端 `npx vue-tsc --noEmit` | TSC_EXIT=0 |

## 5. 同类横向检索

| 维度 | 检索键 | 命中与判定 |
| --- | --- | --- |
| service 单行无条件写 | `.update(&txn)` / `.update(&self.db)` / `.update(&self)` 全量扫描 | 生产代码仅 `data_rule_service`、`scim_service`(统一审计出口)、`user_erasure_service`(不可逆擦除单写)；前两者已确认有 CAS 或既有边界，本批修复数据规则；其余测试夹具命中不计 |
| service update_many / delete_many 无 rows_affected | 统计各 service 写次数与 `rows_affected` 次数 | `flow_definition_service`、`recycle_service`、`sys_msg_service`、`sys_tenant_service` 等已有校验；`data_rule_service` 已补；`sys_role_service`/`sys_menu_service` 走 repo 或既有守卫，未见同型审计重复问题 |
| 数据规则绑定表清理 | `sys_role_data_rule` 全部 delete_many | save 全量覆盖与 remove 清理两处；均与主体写同事务，主体 CAS 失败即回滚不会误清/重绑 |
| 前端数据规则页写动作 | `submitRule` / `removeRule` | `submitRule` 已有 `saving` 同步闸（b237），`removeRule` 本轮补 `useRowActionGuard`；页面其余列表读取已有 `createLatestGuard` |
| 同类行内删除页 | `useRowActionGuard` 在 system 各页覆盖情况 | flow/backup/config/dept/dict/file 等已用同尺；dataRule 本轮补齐，表单校验判据仍由 `dataRuleRules.ts` 与跨仓守卫锁定 |

## 6. 已知边界

- 规则编辑/删除的 409 文案使用新增 `error.dataRule.conflict`；前端拦截器按统一错误契约展示后端文案，用户刷新列表后可重新操作。
- 本批不改数据规则的表/列白名单与求值逻辑（b560 已锁定）；完整集成套件按每十轮全量约定及本机 Redis 边界未跑。

## 7. 提交、悬挂提交与 graphify

- 起点基线三仓 clean：根 `5c7c98c27a5eda34e10d246112a620540f1ea87a`、后端 `edca603fd4b115cb481a9f3b9f73b95afd7cf2e5`、前端 `9ca10d5486c5573dc01e9172dd3295533e435b3e`。
- 后端提交 `38abb0478fa12a3a156228916e732b310394e8b7` `fix(backend,b565): guard data rule edits and deletes against concurrent writes`（3 文件 +178/−13）。
- 前端提交 `b2a66e38f14c5fca76fb430621c4aa02333b5c71` `fix(frontend,b565): serialize data rule delete confirmation and request`（2 文件 +65/−11；pre-commit lint-staged 产生备份 `cfaf8975f23b9b7cecb91cfcb98a3ffabdc4e2ca`）。
- 悬挂处置：`dangling_audit.py` 首次报新增 1 枚不可达 `cfaf8975f`；核对备份 tree `1d50f825f526c45ecf016f29b2e34954a604e739` 与前端 HEAD tree 逐字符相同，`git diff --stat cfaf897 b2a66e3` 为空（0 文件），内容全部落入 `b2a66e3`。以旧归档 tip `fc915466dfd2740d349f02ab8aa7425eb5509012` 与备份为父生成归档包装 `56badd86a5bda98b129e0e39611efcb5a4d492ab`（tree=HEAD^{tree}），`refs/archive/lint-staged-backups` 前移，`merge-base --is-ancestor` 核对旧 tip 与备份均可达；`dispositions` 写入完整证据并 `dangling_audit.py --update-baseline` 通过，`archived` 374 → **375** 枚；复判不可达维持 43 枚，EXIT=0。
- graphify 已执行 `graphify update . *> _b565_graphify.log`（EXIT=0）：增量重提取 18/2765 个扫描文件，重建 46032 nodes / 95817 edges / 1701 communities（b564 为 46011 / 95783 / 1752）；保留 395 saved labels、230 communities 按 hub 重命名；warning 为 55 个不支持扩展跳过、2 个 `.sql` 缺 `tree_sitter_sql`；`graphify-out` 已被 ignore。
- 根仓文档、子模块指针与悬挂基线提交：`a22377a7e11b61c8bee3fe1bfa3b4c2e0b161394` `docs(b565): record data rule concurrency fixes and archive lint-staged backup`（本台账、`CHANGELOG.md`、悬挂基线、`stepby-axum`、`stepby-vue`；5 文件 +121/−4）。

### 收尾记录

- 根仓首提交 `a22377a7e11b61c8bee3fe1bfa3b4c2e0b161394` 已落库；收尾复跑在追加本段形成的未提交 .md 差异上执行，使 `docdelta` 有真实判据对象。
- 文档门禁 `python scripts\run-gates.py --only doc --log _b565_docgate2.log`：PASS 7 / FAIL 0 / UNRUN 0（`docgate` 189.0s、`dupdoc` 1.1s、`docdeltasynth` 7.0s、`docdelta` 0.6s、`metricsdoc` 0.9s、`docnumsynth` 1.7s、`docnum` 0.2s，共 201s）。
- 11 项手工守卫全部 EXIT=0：`md_table_guard.py`、`doc_heading_guard.py`、`doc_entry_glue_scan.py --gate`、`doc_dup_guard.py --gate`、`md_surface.py --consistency`、`doc_delta_guard.py`、`doc_baseline_check.py --gate`、`n_claim_check.py`、`doc_num_guard.py`、`n_ref_check.py --gate`、`eol_discipline.py`。
- 终态核验：三仓 `git status --short` 均空；根仓 `ls-tree HEAD` 的 `stepby-axum` / `stepby-vue` 分别指向 `38abb0478fa12a3a156228916e732b310394e8b7` / `b2a66e38f14c5fca76fb430621c4aa02333b5c71`，与子仓 HEAD 一致；`python scripts\dangling_audit.py` 维持 EXIT=0（不可达 43 枚、archived 375 枚、无新增不可达提交）。

## 8. 文件清单

- 修改：`stepby-axum/locales/zh-CN.yml`
- 修改：`stepby-axum/locales/en-US.yml`
- 修改：`stepby-axum/src/service/data_rule_service.rs`
- 修改：`stepby-vue/src/views/system/dataRule/index.vue`
- 修改：`stepby-vue/src/views/system/dataRule/dataRulePage.test.ts`
- 修改：`docs/optimization/dangling-audit-baseline.json`
- 新增：`docs/optimization/quality-batch-565-2026-12-17.md`
- 修改：`CHANGELOG.md`