# 质量批次 b473：治理面审计闭环 + 重资源入口闸补齐 + 前端假入口与静默失败

**日期**：2026-12-05
**起点**：b472 已提交（三仓干净、无悬挂提交）。基线 `run-gates.py` PASS 122 / FAIL 0 / UNRUN 10（UNRUN 全为需运行中服务/浏览器/sh 的环境项）。

---

## 1. 本轮立项方式

用户要求「扫描分析项目全部代码 → 深入分析每项是否有更好的方案 → 执行所有优化修复」。做法：

1. 先取全量门禁基线（132 把，三态），确认起点干净；
2. 派两份**只读深度审计**（后端 / 前端各一），要求每条结论必须带 `file:line` 证据；
3. 逐条**回码核实**——审计报告的结论一律当假设，不当事实；
4. 按「真缺陷 / 判据缺口 / 体验缺陷」分档，逐条修复 + 横向检索同类；
5. 变化面测试（本轮不做全量，按「每十轮一次全量」纪律）。

审计共报 21 条（后端 12 / 前端 9）。回码核实后**全部为真**，无一条误报。下面按族记录。

---

## 2. 后端：治理面审计零留痕（真缺陷，最值钱的一族）

### 2.1 病根是一个错误的台账理由

`common/audit_tables.rs` 里 `sys_user_role` 登记为 `Infra`，理由写的是「随套餐/角色派生，**无需逐行留痕**」。回码发现这句话与实现相反：四个授权入口（`assign_user_roles` / `cancel_auth_user` / `cancel_all_auth_users` / `select_all_auth_users`）**全部只写 `sys_user_role` 表、不写任何审计**。

「谁能访问什么」是权限系统的核心事实。它的变更只留在一个可被后续覆盖的关联表里——**关联表只存终态，答不出"昨天谁给谁加了管理员"**。这不是"不需要"，是没有。

同类还有 `sys_tenant_menu`（L3 导航）：登记理由「随套餐/角色派生」同样与实现相反——它是租户手工调整的行，`add` / `edit` / `remove` 三个写口零审计。

### 2.2 修法：先修台账理由，再补审计

先改台账（`sys_user_role` / `sys_tenant_menu` 由 `Infra` 改 `Governance`，理由写明「原先声明与实现相反，本批次更正」），再补代码。顺序不能反——**台账是事实源**，先补代码再改理由，等于让判据在错误前提下变绿。

补的审计全部走「与业务写同事务」：

| 入口 | 文件 | 留痕内容 |
|---|---|---|
| `assign_user_roles` | `service/sys_user_service.rs` | `sys_user_role` UPDATE，before/after 各含 `_roleIds` 升序去重集合 |
| `cancel_auth_user` / `cancel_all_auth_users` / `select_all_auth_users` | `service/sys_role_service.rs` | 同上，逐用户一条 |
| `add` / `edit` / `remove` | `service/sys_tenant_nav_service.rs` | `sys_tenant_menu` I/U/D |

`sys_user_role` 的集合快照走新增的 `audit_snapshot::snapshot_with_list`：

```rust
pub fn snapshot_with_list<T: Serialize + ?Sized>(
    value: &T, key: &str, ids: &[i64], site: &str,
) -> serde_json::Value
```

**升序 + 去重是硬要求**：同样两组成员必须产出逐字节相同的快照，否则 diff 里永远显示"改过"。`snapshot_with_members` 改为委托它，两个通道同一份构造。

### 2.3 三张治理表既不审计也不登记

`flow_definition`（流程定义）、`report_dataset`（报表数据集）、`report_dashboard`（报表看板）——**既无审计、台账也没有登记**，而且被 `is_schema_table` 的 `sys_` / `gen_` 前缀白名单**结构性排除**：台账对账判据扫 schema 时根本看不见它们。

```rust
// 改前：只认前缀
fn is_schema_table(name: &str) -> bool {
    name.starts_with("sys_") || name.starts_with("gen_") || ...
}
```

这是「假豁免」的最坏形态：不是漏登记某张表，是**判据的采集面本身把一整类表排除了**，于是漏登记和不漏登记结果一样——全绿。

修法两步：

1. `is_schema_table` 去掉前缀白名单，改为 `name.len() > 4 && !matches!(name, "seaql_migrations" | "table" | "tables")`（后两者是 `up_create_tables(manager)` 采集到的假阳性）；
2. 按新采集面重跑 `audit_ledger_covers_schema`，把暴露出的缺口逐个补登记：`flow_definition`(Governance, I/U/D) / `flow_demo_doc`(Data) / `flow_graph_doc`(Data) / `report_dataset`(Governance) / `report_dashboard`(Governance) / `ai_chat_history`(Data)。

`ai_chat_history` 是真实表（AI 模块裸 SQL + 迁移 `create_ai_chat_history`），此前完全不在视野内。

### 2.4 「单条修了、批量漏了」型第二例

`sys_data_rule` 删除的审计 operator 传的是 `None / None`——留痕有一行，但**答不出是谁删的**。判据 `audit_calls_must_carry_an_attributable_operator` 抓到了它。

修法：`remove` 签名加 `operator_user_id: Option<i64>, operator_name: Option<&str>`，handler 传 `operator.user_id_i64().ok() / Some(operator.username())`。

### 2.5 SCIM 四条写口零审计

SCIM 是 IdP 自动 provisioning 的入口。人工路径（`sys_user` 的管理端）早就有审计，**IdP 路径没有**——意味着"通过 SCIM 改出来的用户"在审计页上不存在。

补 `write_user_with_audit`（事务内 update + `record_change`，operator 名 `"scim"`），`create_user` / `put_user` / `patch_user` / `delete_user` 全部改走它。

### 2.6 状态类写口零审计

`update_user_status`（启停用）/ `reset_user_pwd`（重置密码）/ `update_role_status`（角色启停用）/ `update_data_scope`（数据范围）——这四条都是治理动作，此前零审计。

共性坑：`before_snapshot` 必须在 `into()`（构造 ActiveModel）**之前**克隆，否则拿到的是终态。写与审计同事务。

### 2.7 不可逆操作零审计

- 回收站 `purge`（**物理删除，不可恢复**）：改造前一行审计都不写。补：只为 `PurgeOutcome::Deleted` 的行在删除前读标签并 `record_change(ACTION_DELETE)`；`auto_purge_table` 同口径（operator 名 `"auto-purge"`）。
- `restore`（恢复软删行）：恢复成功后同事务写 UPDATE（`restored: false→true`）。
- GDPR `user_erasure_service` 匿名化：补 before/after 快照 + `record_change("sys_user", ACTION_UPDATE)`。

> `purge` 的"只为真删掉的行留痕"是硬约束：`PurgeOutcome` 里有 `Blocked` / `Skipped`，给没删掉的行留 DELETE 会让审计页出现"删了但还在"的鬼影。

---

## 3. 后端：重资源入口闸补齐

`POST /system/backup/restore`（整库恢复）是**比备份更重**的入口（拉起 restore 子进程整库覆写），此前只有一把 10 分钟互斥锁——锁满返回 **400**，客户端无从退避；且没有任何全局并发上限。

补 `HeavyEntry::BackupRestore`（permits 1）：

- `ENTRY_COUNT` 17→18，`ALL` 插入成员，`label = "backup:restore"`，`index()` 顺延；
- handler `restore` 首行 `try_enter`（早于互斥锁）⇒ 闸满走统一的 429 + `Retry-After: 30` + metrics；
- registry 新增接线记录（`sys_backup_handler.rs` / `restore_backup(`）。

**为什么保留互斥锁**：闸管"并发度"，锁管"同一时刻只有一个恢复在跑"这一更强约束（恢复期间不许有人读半截库）。两者语义不同，都留。

### 3.1 死代码清掉

`repository/sys_tenant_menu.rs::soft_delete(l3_id, operator)` 是死代码（无调用方），且**缺租户谓词与子节点校验**——留着就是"下次有人看见它以为能用"的坑。删除，新增 `update_conn` / `insert_conn` / `soft_delete_if_childless_conn`（带租户谓词 + 子节点校验）。

---

## 4. 前端：假入口与静默失败

| # | 位置 | 缺陷 | 修法 |
|---|---|---|---|
| 1 | `views/system/user/index.vue` | 导出漏 `dateRange` ⇒ 导出的是全量而非筛选结果 | `{ ...addDateRange({ ...queryParams.value }, dateRange.value) }`（`addDateRange` 会改写入参，必须深拷） |
| 2 | `views/monitor/operlog/index.vue` | 合规报告按钮 `v-hasPermi` 与端点权限不符（**假入口**：有权限的人看不到，没权限的人能看到） | 改 `monitor:audit:list`；归档列表改 `monitor:operlogArchive:verify` |
| 3 | 同上 | 归档弹窗不消费 `__pageNumClamped` | 按钳制信号纠正页码 |
| 4 | `views/system/report/index.vue` | 预览失败静默成**空白弹窗**（`res.data` 缺失被当成功） | `previewError` + `el-empty` + 重试按钮 |
| 5 | `views/monitor/job/index.vue` | Cron 预览按**浏览器本地时区**算，且无标注（调度器在服务端时区跑） | `schedulerWallClockNow(tzName)` 取墙钟 + 标题标注时区 |
| 6 | `views/system/recycle/index.vue` | 分类加载失败被说成"无分类"（假空态） | `categoryLoadError` + 错误提示 + 重试 |
| 7 | `views/system/dataRule/index.vue` / `views/flow/designer/index.vue` | 手写分页不消费钳制信号 | 纠正页码 |
| 8 | `views/system/user/profile/patToken.vue` | 有效期上限写死 3650，后端静默裁剪（用户填 5000 得到的是 365） | 新增 `GET /system/user/profile/tokens/policy` 下发策略，前端按后端上限渲染 |

### 4.1 PAT 策略端点

后端新增 `PatPolicyVo { max_expire_days, default_expire_days }` + handler + router + permission 白名单 + utoipa 声明。前端 `getPatPolicy()` 在打开创建弹窗时拉取。

**为什么单开一个端点**：策略是启动快照（`config.pat`），前端没有别的渠道拿到它。把上限写死在前端 = 前后端两套常量，改一处必漂移。

---

## 5. 判据缺口（本轮自己的判据被自己抓到）

### 5.1 `SNAPSHOT_WIRING` 少 5 个消费者

`api_contract_guard::audit_snapshot_serialization_must_be_traced` ④ 是**双向对账**：登记集合必须恰好等于"生产码真的调用了通道"的文件集合。本轮新增 5 个快照消费者（治理面 / SCIM / 租户导航 / GDPR / 报表），判据立刻变红——这正是它该做的事。

补登记后：**66 处 / 18 个服务文件**（编译期 `assert!(SNAPSHOT_WIRING.len() == 18)` 钉住）。

### 5.2 `add_wires_the_retry_helper` 的刀口要跟着写出口走

该判据原来钉「`add` 函数体里 `nav_repo.insert(` 只出现一次」。本轮把插入改由 `write_with_audit` 承担（写入 + 审计同事务），判据变红——不是代码错了，是**判据钉的是旧写出口**。

修法：刀口改钉「`L3Write::Insert(` 只出现一次」+「必须经 `write_with_audit`」+「不得绕过出口直插」。另加一条 `write_with_audit_is_the_single_row_write_port` 钉住出口本身（insert/update 各一处、两个分支都带审计）。

> 与 b470 立的纪律同源：**判据的刀口必须钉在"承诺的形状"上，而不是"当时那行代码"**。写出口换了、承诺没换，判据就该跟着换刀口。

---

## 6. 验证

| 项 | 结果 |
|---|---|
| `resource_gate`（14 项） | ✅ 全绿 |
| `sys_tenant_nav`（10 项） | ✅ 全绿（含新增出口判据） |
| `b473_policy_snapshot_matches_clamp_ceiling` | ✅ 通过 |
| 审计台账判据（5 条） | ✅ 全绿 |
| `audit_snapshot_*`（6 项） | ✅ 全绿 |
| `sys_user_service` + `sys_role*`（55 项） | ✅ 全绿 |
| `flow_definition` + `report_dataset` + `recycle` + `scim`（109 项） | ✅ 全绿 |
| 新增集成测试 `b473_scim_user_writes_leave_audit_change` | ✅ 通过（回库断言 ≥4 条、operator 全为 `scim`、1 INSERT + ≥3 UPDATE） |
| 新增集成测试 `test_assign_user_roles_allows_same_tenant_role` 的审计断言 | ✅ 通过（`sys_user_role` 审计含 `_roleIds` 且含 `ROLE_OWN`） |
| `cargo clippy --all-targets -- -D warnings` | ✅ 0 warning |
| `cargo fmt --all -- --check` | ✅ 无 diff |
| `doc_num_guard.py` | ✅ 手册数字与代码一致 |
| 前端：vitest 变化面 186 文件 / 1628 例 | ✅ 全绿 |
| 前端：`vue-tsc` | ✅ 0 条 |
| 前端：`eslint` | ✅ 0 错 |

> 单元判据只能证明"调了函数"，证不了**落库的那一列真有值**。所以两条新增集成测试都走真实 API 再回库读 `sys_audit_change`——两层都要（b461 立的）。

---

## 7. 同类横向检索（四维）

| 维 | 检索键 | 命中 | 判定 |
|---|---|---|---|
| 同一判据 | `audit_calls_must_carry_an_attributable_operator` | `sys_data_rule` 1 处红 | 已修（operator 传真实操作人） |
| 同一判据 | `audit_ledger_matches_code` 的 `ACTION_UPDATE` 覆盖 | `report_dashboard` / `sys_tenant_menu` 缺 UPDATE | 两处深缩进的 `record_change(... ACTION_UPDATE ...)` 让 `ACTION_*` 字面量落到 240 字符扫描窗口外 ⇒ 改走 `audit_update` 便捷封装（动作由 marker 名表达） |
| 同一入口 | `sys_user_role` 全部写路径 | 4 条授权入口 + `delete_user` 级联 | **4 条授权入口全覆盖**；`delete_user` 的用户删除审计已覆盖该级联 |
| 同一入口 | `HeavyEntry` 全部重资源端点 | 18 个入口 / 30 条接线点 | 反查表 `heavy_entries_are_wired_into_handlers_before_their_work` 全绿 |
| 同一渲染分支 | `__pageNumClamped` 消费点 | `useCrudTable`（已消费）+ 3 处手写分页 | 3 处手写全补齐 |
| 同一渲染分支 | 假空态（加载失败说成"没有"） | `recycle` 分类 / `report` 预览 | 两处补错误态；横向检索 `el-empty` 的其他使用点均无"失败→空态"折叠 |
| 共享工具调用方 | `audit_snapshot::snapshot_or_null` | 18 文件 / 66 处 | `SNAPSHOT_WIRING` 全部登记，双向对账全绿 |
| 共享工具调用方 | `addDateRange` | 全部导出点 | 仅 `system/user` 漏传（已修）；其余调用方均传了 `dateRange` |
| 共享工具调用方 | `HeavyEntry::try_enter` | 18 入口 | 缺 `BackupRestore`（已补），registry 反查全绿 |

---

## 8. 剩余项（已证明非缺陷或已被更强保证覆盖）

| 项 | 结论 |
|---|---|
| `sys_scim_group_binding` 未进快照 | 非缺陷：绑定变更与组成员变更同事务、同操作人，时间点可回溯（b472 已记录） |
| 审计表归档档 | 需产品口径（合规场景是否要求"删除前留档"），b471 已挂账 |
| `recycle_service::read_row_label` 对无标签列的表返回主键 | 设计如此：标签列不存在时用主键兜底，比"空字符串"更能定位 |

---

## 9. 本轮不做（明确取舍）

- **不做全量测试**：按「每十轮一次全量」纪律，本轮为变化面。b473 为 b460 之后第 13 轮，下次全量在 b480。
- **不引入新的配置段**：`BackupRestore` 的 permits 写死在代码里，与其余 17 个入口同口径（要调档走完整《开关规范》流程，另立批次）。

---

## 10. 首轮全量门禁的 4 个 FAIL（全部当场修完并复跑转绿）

首次全量门禁结果 **PASS 119 / FAIL 4 / UNRUN 9**。4 个 FAIL 逐条回码，**全部是本轮改动引入的真实连带影响**，不是噪音：

| 门禁 | 报错 | 真因 | 修法 |
|---|---|---|---|
| `libtest` | `batch_write_entries_dedupe_before_use` 红 | `cancel_all_auth_users` 的消费点从 `delete_by_role_and_users(` 换成 `_conn` 版本（留痕要同事务）⇒ 判据登记表指向的函数体里找不到旧 marker | 登记表把 marker 换成 `delete_by_role_and_users_conn(`，并写清"事务内共用连接"的理由 |
| `tsexport` | `A 漏导：PatPolicyVo.ts 声明了 export_to 但 export_ts 写不出来` | 只手写了 `PatPolicyVo.ts`，没在 `export_ts.rs` 根清单登记 ⇒ `cargo ts` 不会刷新它 | ① 给结构体补 `#[ts(export, export_to = "PatPolicyVo.ts")]`（让类型进声明集）；② 在 `export_ts.rs` 根清单登记；③ 复核 ts-rs 生成的产物与手写版逐字节相同 |
| `linkaudit` | `计数漂移 routes 455→456 / apis 369→370` | 新增 `GET /system/user/profile/tokens/policy` ⇒ 路由与 API 各 +1，是**合理新增** | `node scripts/verify/link-audit.mjs --baseline` 刷新，原因记在本节 |
| `tenant` | `R9 新增 1 项：find_by_id => insert_conn 函数体内无 tenant 证据` | `insert_conn` 里那行是 `SysTenantMenu::find_by_id(l3_id)`——SeaORM `EntityTrait::find_by_id` 的**主键回查**（MySQL 无 RETURNING），不是本仓储的 `find_by_id`。R9 的模块判定是**文件级**，同文件必有 `SysTenantMenu::` ⇒ 同名方法被配上 | 在 `tenant-audit-allow.json` 的 `callSites` 里登记该类 F（名称碰撞），理由写明"主键回查、无跨租户面" |

> 这四项里，`libtest` 与 `tenant` 是**判据按设计正确地拒绝了形状变化**（一个钉消费点、一个钉白名单调用点）；`tsexport` 是**我漏了登记**；`linkaudit` 是**合理新增需要显式确认**。四类恰好覆盖了「判据正确拒绝 / 人漏步骤」两半——这也是为什么不许"看到红就放宽判据"。

修完后复跑：`tsexport` PASS / `linkaudit` PASS / `tenant` PASS / `libtest` **3160 passed / 0 failed / 1 ignored**（330.89s）。
