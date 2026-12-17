# 质量批次 b562 — 域名验证并发响应失真、启停旧快照覆盖并发写与告警启停日志旧值

- 日期：2026-12-17
- 起点：根 `d5994242e127ff236faf0ad724a22b0333cae8c9` / 后端 `3a27eead3f5701876641211bc7acbc69cfbb84eb` / 前端 `51ae706812a4e12161273b0b56ef3d49c54e6550`（三仓 clean，b561 终态）
- 性质：P1 并发正确性（域名启停整行旧快照覆盖并发验证/设主结果）+ P2 响应一致性（验证 CAS 未命中返回本地失败结论）+ P2 可观测性（告警启停日志记录旧状态）

## 1. 扫描取证

本轮对租户域名写链路、并发 CAS/事务边界、软删重复写入口、状态日志与全服务 `tracing` 旧值使用做复核：

| 扫描面 | 结果 | 判定 |
| --- | --- | --- |
| `stepby-axum/src/service/sys_tenant_domain_service.rs::verify` | CAS `VerifyStatus != '1'` 未命中（并发已验证成功）时，响应仍返回本次计算的 `new_status`/`verified`/`verified_at`。失败请求会返回 `verified=false`、`verifyStatus=2`，与库内已持久化的 `'1'` 矛盾；成功请求也会返回本次的 `now` 而非库内真实 `verified_at`。 | 确认真实缺陷（P2 响应一致性/UX：用户看到验证失败但域名实际已可解析） |
| `sys_tenant_domain_service.rs::change_status` | 事务外 `find_by_id` 后 `model.clone().into()` 构造整行 ActiveModel，事务内全列回写。读后到事务提交前若有并发 `verify`/`set_primary` 写入，旧快照会把 `verify_status`、`verified_at`、`is_primary`、`remark` 等列静默覆盖回旧值。 | 确认真实缺陷（P1 并发正确性/丢更新） |
| `sys_tenant_domain_service.rs::remove` | `soft_delete_conn` 返回 `rows_affected` 被忽略；并发重复删除时第二次 `affected=0`，仍写一条 DELETE 审计并触发证书移除事件。 | 确认真实缺陷（P2 审计一致性/幂等边界） |
| `stepby-axum/src/service/sys_alert_service.rs::change_enabled` | 启停事务提交后日志打印 `existed.enabled`（切换前旧值）；把规则停用时日志写成 `enabled=1`，给排障相反线索。 | 确认真实缺陷（P2 可观测性） |
| 全服务日志旧值检索 | 检索 `tracing::(info\|warn\|error)` 窗口内 `existed.`/`before`/`old` 引用，仅告警 `change_enabled` 把旧状态当目标状态打印；`edit` 打印 id 不受影响。 | 横向确认仅该处需修 |
| 域名写链路其余入口 | `add_locked` 在租户分片写锁内读判写；`set_primary_locked` 事务内只用 `update_many` 指定列；`verify` 只用 `update_many` 指定列并带 CAS；`remove` 使用列更新软删；只有 `change_status` 走整行 ActiveModel 回写。 | 横向确认整行覆盖仅 `change_status` 一处 |
| 前端关联 | 域名列表/验证弹窗消费 `verifyStatus`/`verifiedAt` 与启停按钮返回；后端响应与持久化对齐后前端无需改动。 | 前端只读扫描，零改动 |

## 2. 缺陷取证

- 并发验证响应：请求 A DNS 已通过并提交 `verify_status='1'`、`verified_at=t1`；请求 B 稍后进入 `verify`（读到的仍是 `'0'`）且 DNS 查询未命中/失败，CAS 更新 `affected=0`。旧实现返回 B 的本地 `new_status='2'`、`verified=false`、`verified_at=None`，尽管日志已承认“已被并发验证通过”，库里和后续列表均显示已验证。
- 启停覆盖验证/主域名：请求 A 读域名行（`verify_status='0'`, `is_primary='1'`）准备改状态；请求 B 完成 DNS 验证把 `verify_status` 置 `'1'` 并写 `verified_at`；请求 A 随后用旧 `model` 转成的整行 ActiveModel 执行更新，把 `verify_status` 写回 `'0'` 且清回 `verified_at=NULL`，同时可能覆盖 `set_primary` 刚设置的主域名标记。
- 重复删除：两个并发 DELETE 请求都通过事务外 `find_by_id`；第一请求软删改名成功；第二请求 `soft_delete_conn` 因 `del_flag='0'` 条件命中 0 行，但仍写 DELETE 审计并触发 `cert.remove`，审计出现两条同目标删除且第二次实际无变化。
- 告警启停日志：规则原 `enabled='1'`，调用停用（目标 `'0'`），日志输出 `enabled=1`，与落库及审计 `after.enabled='0'` 相反。

## 3. 方案比较

| 方案 | 做法 | 结论 |
| --- | --- | --- |
| A. 仅改 `verify` 响应，保留整行更新 | 提交后重读返回实际状态，但 `change_status` 仍整行覆盖并发写 | 不采用：只修了表面响应，并发验证/设主仍会被启停操作静默打回 |
| B. 使用 CAS 乐观锁重试整行更新 | 在 `change_status` 加 `update_time` 条件，冲突返回 409 | 不采用：启停只改 status 三列，与验证/设主改不同列本可安全并发；无谓 409 降低可用性且需暴露重试 UI |
| C. 验证响应回读持久化 + 启停事务内重读并只写状态列 + 删除检查 affected + 告警日志目标值（采用） | `verify` 事务提交后重读域名行，以库内 `verify_status`/`verified_at` 生成响应；`change_status` 在事务内重读 before/after，使用 `..Default::default()` 的局部 ActiveModel 只更新 status/update_by/update_time；`remove` 在 `affected==0` 时回滚返回 404 不写审计；日志打印 `next_enabled` | **采用**：彻底消除丢更新与虚假响应，列级更新互不覆盖，行为与既有 404/审计口径一致 |
| D. 把 `change_status` 合并进独立 SQL 并去掉审计 before | 只执行 `UPDATE status` 不读行 | 不采用：审计必须记录真实 before/after（b459 契约），必须事务内重读 |

## 4. 落地

### F1 域名验证响应与持久化状态同步（`src/service/sys_tenant_domain_service.rs`）

- 新增纯函数 `verification_outcome(persisted_status, persisted_verified_at, fallback_status, fallback_verified_at)`：持久化状态存在时以库内 `verify_status` 为准推导 `verified = status == "1"` 与 `verified_at`；仅当行被并发删除（重读为空）时回退本次计算结果。
- `verify` 在事务提交后通过 `domain_repo.find_by_id(domain_id)` 重读实际行，再组装 `TenantDomainVerifyVo`；CAS 赢家和并发失败方都返回库内真实状态。
- 新增 `verification_outcome_prefers_persisted_state`：覆盖持久化成功 + 本次失败（返回 1/true/原时间）、持久化失败 + 本次成功（返回 2/false/None）、行不存在回退本次结果三组。

### F2 域名启停局部更新与删除幂等保护（`src/service/sys_tenant_domain_service.rs`）

- `change_status`：移除事务外 `model.clone().into()` 整行 ActiveModel；事务内用 `SysTenantDomain::find()` 重读未删 before，构造仅 Set `domain_id`/`status`/`update_by`/`update_time` 且其余 `..Default::default()` 的局部 ActiveModel 更新；事务内再重读 after 写审计，提交后按 `target_tid` 返回并失效 host 缓存。
- `remove`：事务内检查 `soft_delete_conn` 的 `affected`，为 0 时返回 404 并回滚（不写第二条 DELETE 审计、不触发后续证书移除）。
- 新增 `status_and_remove_guard_concurrent_writes` 形状锁：钉住 `change_status` 使用 `DomainActiveModel + ..Default::default()`、禁止 `model.clone().into()`、事务内 `SysTenantDomain::find()` 重读；钉住 `remove` 存在 `if affected == 0` 拦截。

### F3 告警启停日志记录目标状态（`src/service/sys_alert_service.rs`）

- 在移动 `dto.enabled` 前保存 `next_enabled = dto.enabled.clone()`，`tracing::info!` 输出 `next_enabled` 而非 `existed.enabled`。
- 新增 `change_enabled_logs_target_state_not_old_state`：钉住保存目标值、日志输出 `next_enabled`、且不再出现 `existed.enabled.as_deref()`。

## 5. 验证

| 命令 | 结果 |
| --- | --- |
| 后端 `cargo test --lib service::sys_tenant_domain_service::tests::` | 10 passed、0 failed（0.00s） |
| 后端 `cargo test --lib service::sys_alert_service::tests::` | 13 passed、0 failed（2.82s） |
| 后端 `cargo fmt -- --check` | FMT_EXIT=0 |
| 后端 `cargo clippy --all-targets -- -D warnings` | CLIPPY_EXIT=0，零 warning（`Finished dev profile ... in 39.01s`；首跑捕获 `&new_status` needless borrow 已修正） |
| 后端完整集成套件 | 按每十轮全量约定本轮未跑；本机 Redis 6379 未启动，完整 integration_tests 依赖该 fixture（沿用 b555～b561 边界） |
| 前端 | 只读扫描，零改动；前端仓库保持 clean |

## 6. 同类横向检索

| 维度 | 检索键 | 命中与判定 |
| --- | --- | --- |
| 整行 ActiveModel 覆盖写 | 检查 `sys_tenant_domain_service` 五个写方法 | `add_locked` 在写锁内；`verify`/`set_primary_locked` 用指定列 `update_many`；`remove` 用列更新软删；仅 `change_status` 事务外整行转换，已改局部列更新 + 事务内重读 |
| 写操作影响行数 | 检索 `rows_affected` / `affected` 判断与 `soft_delete_conn` 调用 | `sys_tenant_domain_service::remove` 原先忽略返回值，已补 `affected == 0` 404 与回滚；其余写入口不涉及删除幂等口径 |
| 事务外读行事务内使用 | 复核 `sys_tenant_domain_service` 全部 `transaction` 闭包 | `change_status` 已去掉外部 `model` 进入闭包；`verify` 响应已重读持久化行；其余闭包仅使用主键/操作人等只读值 |
| 日志记录旧值 | 全服务检索 `tracing::(info\|warn\|error)` 内 `existed.`/`before`/`old` | 仅 `sys_alert_service::change_enabled` 误打 `existed.enabled`；其余为有意引用旧会话/旧快照说明 |
| 并发状态 CAS | 复核 `verify`、`set_primary_locked`、`change_status` | 验证 CAS 与赢家事件保持 b342/b343 行为不变；设主仍按租户锁串行；启停改为列级更新后不再与验证/设主互相覆盖 |
| 前端 | 检索域名验证与告警启停页面对响应字段的消费 | 字段名与类型未变，仅返回值更符合持久化状态，无需前端改动 |

## 7. 已知边界

- `verify` 提交后重读域名行走 `find_by_id`（只查未删除行）；若在提交与重读之间被并发删除，响应回退到本次计算结果，属极端竞态下的降级，不影响库内已删除事实。
- `change_status` 改为事务内重读后，若读取与提交之间行被并发软删，返回 404 而不是旧实现可能写回已删行（旧实现的 update 不带 del_flag 条件，可能把软删行重新写入字段）。
- 完整集成套件按每十轮全量约定及本机 Redis 边界未跑；本轮只运行域名与告警模块测试、格式检查与 clippy。

## 8. 提交、悬挂提交与 graphify

- 起点基线三仓 clean：根 `d5994242e127ff236faf0ad724a22b0333cae8c9`、后端 `3a27eead3f5701876641211bc7acbc69cfbb84eb`、前端 `51ae706812a4e12161273b0b56ef3d49c54e6550`。
- 后端代码提交 `f37623f8e5b586dac29e60775e5256e67ce8b8b9` `fix(backend,b562): sync domain verify state and harden status writes`（2 文件 +174/−17）。
- 前端无改动，无 lint-staged 临时备份产生。
- 只读悬挂审计 `python scripts\dangling_audit.py` 维持 43 枚（根 11 / 后端 6 / 前端 26）、archived 373，EXIT=0；无新增不可达提交，无需更新 baseline。
- graphify 已执行 `graphify update . *> _b562_graphify.log`（EXIT=0）：增量重提取 14/2762 个扫描文件，重建 45967 nodes / 95722 edges / 1710 communities（b561 为 45945 / 95712 / 1697）；保留 399 saved labels，271 communities 按 hub 重命名；warning 为 55 个不支持扩展跳过、2 个 `.sql` 缺 `tree_sitter_sql`；`graphify-out` 已被 ignore，不纳入提交。
- 根仓首提交 `4b558b021401b458d23148dde2e6aa061970ecab` `docs(b562): record domain verify concurrency and alert log fixes`（本台账、`CHANGELOG.md` 与后端子模块指针；3 文件 +114/−1）。
- 首轮文档门禁（`python scripts\run-gates.py --only doc --log _b562_docgate1.log`）：**PASS 7 / FAIL 0 / UNRUN 0**（7 把合计 162s，EXIT=0；docdelta 采集到 2 份未提交 md、新增 112 行并通过）。
- 文档门禁复跑与 11 项手工守卫结果（待回填）。

### 收尾记录

- 收尾文档门禁（`python scripts\run-gates.py --only doc --log _b562_docgate2.log`）：**PASS 7 / FAIL 0 / UNRUN 0**（7 把合计 12s，EXIT=0；docdelta 在有未提交台账差异时真实执行并通过）。
- 收尾 11 项手工守卫逐项运行并打印 EXIT，全部 EXIT=0（`md_table_guard.py`、`doc_heading_guard.py`、`doc_entry_glue_scan.py --gate`、`doc_dup_guard.py --gate`、`md_surface.py --consistency`、`doc_delta_guard.py`、`doc_baseline_check.py --gate`、`n_claim_check.py`、`doc_num_guard.py`、`n_ref_check.py --gate`、`eol_discipline.py`）；台账定稿后终态以根仓最终文档提交为准。

## 9. 文件清单

- 修改：`stepby-axum/src/service/sys_tenant_domain_service.rs`
- 修改：`stepby-axum/src/service/sys_alert_service.rs`
- 新增：`docs/optimization/quality-batch-562-2026-12-17.md`
- 修改：`CHANGELOG.md`