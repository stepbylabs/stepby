# 质量批次 b476：租户域名设主 TOCTOU + 恢复日志不可逆失败降级 + 导出有界化 + 前端取数竞态族

**日期**：2026-12-05
**起点**：b475 已提交（三仓干净）。根仓 HEAD=829fe12 / axum=af80bb1 / vue=f58b2c0。
基线：前端单测 382 文件 / 3472 passed；后端 b415 全量 libtest 3164 passed。

---

## 1. 本轮立项方式

沿 b473/b474/b475 工作流：

1. 并行双端只读深度审计 → 审计结论一律当假设；
2. 逐条回码核实（读真实实现 + 上下文），确认真缺陷才动手；
3. 按「真缺陷 / 判据缺口 / 体验缺陷」分档修复，每项修后立即横向检索同类（双端）；
4. 变化面测试（本轮不做全量，按「每十轮一次全量」纪律；**下次全量 b480**）；
5. 门禁逐把复核 + 文档更新 + 每项独立 commit（**不推送**，需用户确认）。

本轮后端 6 项（1 P1 + 4 P2 + 1 P3），前端 8 项（1 P1 + 5 P2 + 2 P3）。

---

## 2. 后端

### 2.1 P1：设主域名无锁 TOCTOU（`sys_tenant_domain_service::set_primary`）

**病根**：`add` 在 b451 已用 `write_guard` 守护，但 `set_primary` 与它同族却没锁。
`set_primary` 的语义是「读同租户 domain_id 全集 → 全部降级 → 目标置主」，是一个完整
读-判断-写窗口。数据库侧没有任何约束能表达"每租户至多一个主域名"（唯一索引只管
`domain` 全局唯一）。两个并发 `set_primary`（同租户、不同域名）各自读到旧集、各自提交
⇒ 同租户出现 2 个 `is_primary='1'`。此后任一 `set_primary` 的降级语句会把两者一起降级
⇒ **该租户默认入口整体消失**（host→tid 映射跳到其它租户或完全无入口）。

**修法**：与 `add` 共用同一把 `tenant_domain_key(tenant_id)` 分片锁。

- 公开入口 `set_primary`：先 `resolve_scope(operator_tid).await?`（能力位关闭直接 403，
  **在任何资源回查之前**，不泄漏 `domain_id` 是否存在，与 `verify` 同口径）→ `find_by_id`
  probe 取 `tenant_id`（只为算锁键，不参与主域名归属判定）→ `scope.allows(probe.tenant_id)`
  越权即 `cross_tenant_denied()` → `with_write_guard(..)` 包住 `set_primary_locked`。
- `set_primary_locked`：原 `set_primary` 全部实现（闸内重做 `resolve_scope` + `find_by_id` +
  状态校验 + txn + 降级/置主两条 `update_many` + `audit_update` + 回查返回 Vo）。
- 形状锁 `every_write_method_audits_inside_its_transaction` 的 `WRITE_METHODS`
  把 `"set_primary"` 换成 `"set_primary_locked"`（真正的 audit+txn 在 `_locked` 内），并补注释。

**回归**：`test_domain_self_service_denied_for_tenant_by_default` 曾 FAILED（404 vs 403）——
回码发现初版入口先 `find_by_id` 再判 scope，而测试要求关闭态在**回查资源之前** 403。
修复为入口先 `resolve_scope` 后 `cargo test --lib tenant_domain` **19 passed**。

### 2.2 P2：恢复完成后写恢复日志失败报 500（`sys_backup_service::restore`）

**病根**：`run_restore_process` 已完成（整库已被覆写）后，`self.backup_repo.insert(am).await?`
的 `?` 把日志插入失败变成 HTTP 500。界面报"恢复失败"，运维据此**再点一次恢复**——而恢复
不可逆，重复恢复会把库回滚到更早的时间点。这是"成功的不可逆操作被报告为失败"的经典诱导。

**修法**：降级为 `tracing::error!`，明确写"本次恢复结局以子进程结果为准（勿因本条日志失败
而重复恢复）"。

### 2.3 P2：租户数据包导出无界 + 含日志表（`export_tenant_package`）

**病根**：`SELECT * FROM {table} WHERE tenant_id = ?` 后整表行进内存再 `to_vec_pretty`。
`TENANT_CARRYING_TABLES` 含 `sys_oper_log` / `sys_logininfor` / `sys_web_hook_log` /
`sys_job_log` / `sys_msg_send_log` / `sys_frontend_error`——单租户操作日志可达数百万行，
导出请求直接把进程内存打爆（OOM 杀服务），且日志留痕对离线迁移没有价值。

**修法**：

- `const EXPORT_MAX_ROWS: u64 = crate::common::page::EXPORT_MAX_ROWS;`（50000，与全仓导出同源）；
- `const EXPORT_EXCLUDED_LOG_TABLES`：六张日志表 → `skippedTables` 标注「日志留痕表，不随数据包导出」；
- 其余表 SQL 加 `LIMIT EXPORT_MAX_ROWS + 1`（多取一行探边界），`truncated` 时才 WARN 并记入
  包体新增字段 `"truncatedTables"`（离线包中这些表数据不完整，需另行核对）。

### 2.4 P2：回收站恢复读改名列吞错（`recycle_service::restore`）

**病根**：`if let Ok(Some(v)) = raw_cell::optional_str(row, col)` 把"读不出来"折成"这列没改名"。
后果双份：① 跳过唯一键反解 ⇒ 恢复出来的记录名仍是 `xxx_deleted_7`；② 跳过 `value_in_use`
判重 ⇒ 原值可能已被他人占用，用户再次新建同名会撞唯一键 500，而回收站里查不到占用者。

**修法**：与上下文（主键 / 展示列 / 上级键）同口径**上抛**
`ServiceError::internal("读取改名列失败").with_source(e)`。

### 2.5 P3：字典缓存序列化失败写空标记（`sys_dict_service`）

**病根**：`serde_json::to_string(&rows)` 失败被折成写 `DICT_NULL_MARKER`（空值哨兵）。
在 `DICT_NULL_TTL`（60 秒）内 `get_dict_data_by_type` 命中哨兵 ⇒ **前端下拉框整族变空**，
而库里数据完好。序列化失败是"本次读失败"，不是"确实没有数据"。

**修法**：三态构造——`rows.is_empty()` 才写 `DICT_NULL_MARKER`；序列化失败 → WARN +
**不写缓存**（`None`）；成功才写 `DICT_CACHE_TTL`。缓存写本身失败仍只 WARN（缓存是加速层）。

### 2.6 P3：任务批删不去重 + 缺失放行（`sys_task_service::delete_tasks`）

**病根**：与 `delete_jobs` / `delete_users` / `delete_posts` / `delete_dict_types` 口径不一致——
入参不去重（`[1,1]` 会让 `tasks.len() != ids.len()` 恒成立或误判），且缺失 id 静默跳过
（"删了能删的，剩下的无声消失"）。

**修法**：`dedupe_preserving_order` 去重保序 + 全部 id 必须存在（缺一即整体 400，列出 missing）。
`sys_task` 无 `del_flag`（物理删除），故不涉及 alive 谓词。

---

## 3. 前端

### 3.1 P1：租户能力位取数竞态（`views/system/tenant/index.vue`）

**病根**：`openCapabilities` 换套餐后 `loadCapabilities` 取数，但无作废机制。先点 A 套餐再点
B，A 的慢响应晚到会把 A 的能力位写进 B 的表单与勾选；随后 `saveCapabilities` 以 B 的
`packageId` 提交 A 的值 ⇒ **把一个套餐的能力开关写进另一个套餐**（同套餐全部租户的菜单
授权被错误收敛），而标题显示的是 B。

**修法**：独立 `capabilityGuard = createLatestGuard()`（与列表/详情分离，换套餐=换了问题）：
`openCapabilities` 换身份前 `invalidate()`；`loadCapabilities` 首行 `begin()` 取票，
数据/失败态/loading 三处落地都判票。

### 3.2 P2：数据集预览竞态（`views/report/dataset/index.vue`）

同族缺陷：先点 A 再点 B，A 的响应晚到会落进 B 的预览框（用户拿 B 的数据集标题核对 A 的
SQL 结果）。修法同上（`previewGuard` 三处判票）。

### 3.3 P2：SCIM 分组删除/保存同步读闸 + 清选择集（`views/system/scimGroup/index.vue`）

- `saveEdit`：`:loading="saving"` 要等下一次渲染，同帧双击会各进一次（第二个在首个 await
  之前就已通过）→ 显式 `if (saving.value) return` 先读后置位。
- `handleDelete` / `handleBatchDelete`：共用 `deleting` 同步闸，且在 `confirmAction` **之前**
  占位（否则同帧双击弹两个确认框，各确认一次就是两次 DELETE）；批量成功后清 `selectedIds`。

### 3.4 P2：报表设计器保存同步读闸（`views/report/designer/index.vue`）

`:loading="saving"` 同理：同帧双击各发一次 `saveDashboard`，第二次覆盖第一次，且两次都成功
时快照与真实落库值可能错位。修法：`if (saving.value) return` 前置。

### 3.5 P2：在线会话单行强退不清选择集（`views/monitor/online/index.vue`）

`reserve-selection` 按 row-key 保留已下线会话的勾选 → 强退单行后批量强退按钮仍可点、再点
必失败。b342 只补了批量分支；本轮补单行分支 `clearSelection()` + `selectedTokenIds = []`。

### 3.6 P2：字典类型下拉静默失败（`views/system/dict/data.vue`）

`getTypeList` 的 `catch(() => {})` 让下拉恒空，用户无法区分"权限/数据为空"与"查询故障"。
修法：`typeOptionsFailed` 失败态 + 模板「加载失败·重试」按钮（复用 `common.loadFailed` /
`common.retry`），重试前清失败态。

### 3.7 P3：健康页载荷缺省（`views/monitor/health/index.vue`）

`healthRes.data ?? (healthRes as unknown as HealthStatus)` 在载荷缺失时把**整个响应信封**
当成 `HealthStatus`（`status`/`db`/`redis` 全 undefined，页面显示"未知"但 `loadError` 不置位，
用户以为服务就是这样）。修法：`!healthRes.data` ⇒ `loadError = true` + throw。

### 3.8 P3：告警页渠道名映射静默失败（`views/monitor/alert/index.vue`）

`loadDisplayChannels` 的 `catch` 只在 DEV `console.error`。生产环境里，有 `notifyChannelId` 的
行会静默退化成裸 `#id`，用户无法区分"渠道已删除"与"查询故障"。

**修法**：新增 `displayChannelsFailed` 失败态 + 列表上方 `el-alert`（`data-test="display-channels-failed"`）
带重试；i18n `alert.channelNameLoadFailed`（zh/en）。

**测试**：`alertOptions.test.ts` 新增用例「展示用渠道名映射读失败必须可见并可重试」——
注入 `dataList`（有行且带 `notifyChannelId`）触发映射加载，首调失败断言 banner 存在，
重试成功后断言 banner 消失。变异验证：把 `displayChannelsFailed.value = true` 改回 `false`，
用例按预期红（失败点在 banner 存在断言）。

---

## 4. 判定误报 / 不修（落账）

| 条目 | 判定 | 理由 |
|---|---|---|
| 审计称「租户导出未按 EXPORT_MAX_ROWS 截断」 | 真缺陷 | 本轮已修（2.3） |
| 审计称「recycle 改名列静默」 | 真缺陷 | 本轮已修（2.4） |
| `sys_backup_service` 其它 `?` 调用点 | 非缺陷 | 均在覆写前，失败即中止且无不可逆副作用 |

说明：本轮审计给出的候选条目经回码核实**全部成立**，未出现需要落账的误报；上表保留核实轨迹。

---

## 5. 同类横向检索四维表

| 维度 | 检索范围 | 结论 |
|---|---|---|
| write_guard 锁覆盖 | `sys_tenant_domain_service` 全部写方法（add / verify / set_primary / change_status / remove） | add（b451）+ set_primary（本轮）；verify/change_status/remove 均为单行 CAS/单行更新，无「读集→判集→写集」窗口 |
| 不可逆操作后的失败上报 | 恢复/迁移/覆写类路径 | 仅 `restore` 的日志插入（本轮）；`run_restore_process` 本身上抛是正确的（未覆写就失败=真失败） |
| 导出无界 | 全仓 `SELECT * FROM` + 导出口 | sys_* 通用导出已锁 `EXPORT_MAX_ROWS`；租户包（本轮）；其余均为分页列表 |
| 前端「换身份取数」竞态 | 页面级 detail/preview/capability 取数 | tenant 能力位 / dataset 预览（本轮）；job/handleView、notice-center（b217 已修）；alert/evaluate（b217 已修） |
| 前端同步读闸（同帧双击） | 手写 `saving` 页 | scimGroup / designer（本轮）；role/job/user 等已用 `useRowActionGuard` |
| 前端删除后选择集 | 手写 `selectedIds` 页 | online 单行（本轮）；job / job-log（b475）；scimGroup 批量（本轮） |

---

## 6. 变化面测试

| 面 | 命令 | 结果 |
|---|---|---|
| Rust 格式 | `cargo fmt --check` | 0 差异 |
| Rust lint | `cargo clippy --lib --all-targets` | 0 告警（EXIT=0） |
| 备份族 | `cargo test --lib backup` | 35 passed |
| 字典族 | `cargo test --lib dict` | 40 passed |
| 回收站族 | `cargo test --lib recycle` | 37 passed |
| 任务族 | `cargo test --lib task` | 50 passed |
| 租户域名族 | `cargo test --lib tenant_domain` | 19 passed |
| 前端类型 | `vue-tsc --noEmit` | 0 错误 |
| 前端格式 | `prettier --check`（11 个变化文件） | 全部通过（dict/data.vue 已 `--write`） |
| 前端单测（变化面） | `vitest run`（tenant/dataset/scimGroup/designer/online/dict/health） | 9 文件 / 61 passed |
| 前端单测（alert） | `vitest run src/views/monitor/alert` | 6 passed（含新增 1 例 + 变异验证） |

按「每十轮一次全量」纪律，本轮不做全量；**下次全量 b480**。

---

## 7. 门禁

| 门禁 | 结果 |
|---|---|
| ts_export_audit | 声明 89 = 实出 89 = 库内 89，正文逐字相同 ✅ |
| link-audit（`scripts/verify/link-audit.mjs`） | L0/L1/L2 均 0 条硬缺陷（L3 信息级 30 / L4 36）✅ |
| tenant-audit `--full --gate` | PASS（基线 0 → 当前 0，扫 617 文件 / 候选 8 条）✅ |
| md_table_guard | 485 文件全部表格列数一致 ✅ |
| doc_num_guard | 手册数字与代码事实一致 ✅ |
| doc_heading_guard | 无重号、无悬空引用 ✅ |
| doc_delta_guard（commit 前） | 2 份新增 .md / 274 行，无静默删标题、无无出处抄本 ✅ |
| n_claim_check | 410 份台账 / 1 处未开工声明均未被证伪 ✅ |
| n_ref_check | 引用侧 189 处全部有载体（0 未在册）✅ |

---

## 8. 结论

- 后端 6 项 + 前端 8 项全部当轮闭环，无挂账、无 TODO/占位/mock。
- 本轮 3 项属「不可逆操作被报成失败」族（恢复日志 / 导出 OOM / 缓存空标记），均已降级为
  可观测的失败而不是诱导重复操作。
- 前端 4 项属「换身份 / 同帧双击」竞态族，统一用 `createLatestGuard` 与同步读闸两种原语收口。
