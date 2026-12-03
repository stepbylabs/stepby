# b468：剩余 3 张治理表补齐（**全部由台账锁驱动，没有新写形状锁**）

> 日期：2026-12-03 | 三仓：`stepby-axum` | 一表一提交（第 5 轮，3 张表一并）

## 1. 这一轮的工作方式变了

b463–b466 每张表都要**手写一条形状锁**（`include_str!` + 方法名清单）。
本轮补 3 张表，**一条新形状锁都没写** —— 全部由 b467 立的
`audit_ledger_matches_code`（方向 2：台账 `Governance` → 代码必须有审计）自动驱动：

```
以下表在台账里标了 Governance（必须留痕），但**代码里没有 audit_* 调用**：
  - sys_report
  - sys_report_sub
  - sys_scim_group
```

这条输出就是本轮的 TODO 列表。补完即绿，**不需要为每张表单独记"要审哪些方法"**。

> 这是 b467 那一步的直接收益：**判据从"逐表手工排查"变成"台账驱动"**。

## 2. 台账补登记（7 条）

先补齐 b467 §7 记下的盲区——这些表**根本没进台账**，所以对账锁看不见它们。

| 表 | 分类 | 理由（摘要） |
|---|---|---|
| `sys_report` | **Governance** | 报表可跨表聚合 ⇒ 改 config 等于**绕过行级数据权限取数** |
| `sys_report_sub` | **Governance** | 改 `receive_email` = 把报表**定期发给任意外部邮箱**（常设外流通道） |
| `sys_scim_group` | **Governance** | 改组成员 = 通过身份供给把用户放进某个权限集合（间接授予） |
| `sys_task` | Data | 任务进度中心，改它只影响进度条数字 |
| `sys_backup_log` | Data | 备份执行记录，是运维结果的事实记录 |
| `sys_flow_task` | Data | 流程待办，审批人处理时改状态，属业务数据 |
| `sys_recording_command` | Data | 录制命令元数据，只影响回放时的步骤还原 |

## 3. 三张表的实现

### `sys_report`（4 处）

| 方法 | 审计 | 事务 |
|---|---|---|
| `add_report` | `audit_insert` | 新增 |
| `edit_report` | `audit_update` | 新增 |
| `delete_report` | `audit_delete`（逐行） | 复用已有事务（E1-f 立） |
| `change_report_status` | `audit_update` | 新增（原 `update_status` 无事务） |

仓储补 `update_status_conn`（**第七次**撞到"内部写死 `self.base.db()`"）。

`change_report_status` 有一处特意处理：

```rust
if existing.status == dto.status {
    // 状态未变 ⇒ 什么都没做，不留痕（避免描述"无动作"的记录）
    return Ok(());
}
```

这是 b459 立过的"CAS 落败不留痕"的同一条理由。

### `sys_report_sub`（3 处）

| 方法 | 审计 | 事务 |
|---|---|---|
| `add_sub` | `audit_insert` | 新增 |
| `edit_sub` | `audit_update` | 新增 |
| `delete_sub` | `audit_delete`（逐行） | 新增（原 `soft_delete_by_ids` 无事务） |

仓储补 `soft_delete_by_ids_conn`，**保留 `soft_delete_time::deleted_at_expr()`**
（b456 立的"软删必须同时写删除时刻"，补 conn 版本时不能顺手丢掉）。

### `sys_scim_group`（4 处）

| 方法 | 审计 | 事务 |
|---|---|---|
| `create_group` | `audit_insert` | 复用已有事务 |
| `put_group` | `audit_update` | 复用已有事务 |
| `patch_group` | `audit_update` | 复用已有事务 |
| `delete_group`（经 `teardown`） | `audit_delete` | 复用已有事务 |

**域差异**：本服务错误类型是 `ScimError`（非 `ServiceError`），
而 `audit_*` 返回 `Result<(), DbErr>` ⇒ 审计的 `DbErr` 走**既有** `db_err_500` 映射，
与业务写同一条出口，不新增分支（与 b461 的 webauthn / `PasskeyError` 同一手法）。

`delete_group` 的 before 快照在 `teardown` **之前**取（teardown 之后行已软删）。

## 3.5 判据自身又进化了一轮：`acts` 动作覆盖维度

第一版台账锁只断言"这张表**至少**被审计过一次"。变异验证直接暴露了它的局限：

```
FAIL M1 sys_report 删掉 audit_insert      → 绿（判据没牙）
FAIL M2 sys_report_sub 删掉 audit_insert  → 绿
FAIL M3 sys_scim_group 删掉 audit_insert  → 绿
```

原因：这三张表各有 3–4 处审计，删掉 INSERT 那一处，**UPDATE / DELETE 仍在**
⇒ "出现过"依然成立。

> 这是 b463 在 `sys_data_rule` 上撞到的**同一个结构性缺陷**
> （"存在性检查看不见多分支"），只不过那次发生在逐文件形状锁里，
> 这次发生在台账锁里 —— 说明这是个**通用陷阱**，不是某把锁的疏漏。

修法：台账登记加 `acts` 字段（该表必须覆盖哪些动作），判据按 **(表名, 动作) 二维对账**：

```rust
pub struct AuditTable {
    pub table: &'static str,
    pub class: AuditClass,
    pub why: &'static str,
    pub acts: &'static [AuditAct],   // ← 新增
}
```

数据来源：`audit_insert(` → Insert、`audit_update(` → Update、`audit_delete(` → Delete；
`record_change(` 的动作是**第 4 个参数**（`ACTION_INSERT` 等常量），在窗口里独立识别。

### 这一加，立刻抓出三处历史遗留缺口

| 缺口 | 说明 |
|---|---|
| `sys_user` / `sys_role` / `sys_config` / `sys_web_hook` 的 INSERT/UPDATE | 首版不认识 `record_change` 的动作 → 误报；补上动作识别后归零 |
| **`sys_config` 的 INSERT**（真缺口） | `edit_config` 早有 UPDATE 审计，**`add_config` 完全没有审计** |

最后这条是**真缺陷**，而且是本轮之前所有逐文件形状锁都没覆盖到的：
`add_config` 属于 b459 之前就存在的旧代码，从没被纳入任何形状锁。

这就是 `acts` 维度的价值：**它覆盖所有历史遗留表，不只是本轮新补的。**

### 修完 `add_config` 后

```
test result: ok. 1 passed; 0 failed
```

## 4. 判据（**零新增专项形状锁**，全靠台账锁）

`audit_ledger_matches_code` 的方向 2 直接覆盖这三张表。补完即绿：

```
test result: ok. 1 passed; 0 failed
```

### 变异（3 处，全部由台账锁抓出）

| 变异 | 结果 |
|---|---|
| M1 `sys_report` 删掉 `audit_insert` | **台账锁红** |
| M2 `sys_report_sub` 删掉 `audit_insert` | **台账锁红** |
| M3 `sys_scim_group` 删掉 `audit_insert` | **台账锁红** |

**本脚本没有写任何逐文件形状锁**——这正是本轮要证明的事。

### 变异（重做后，3 处全部由台账锁抓出）

```
OK   M1 sys_report 删掉 audit_insert      → 红
     捕获: - sys_report 缺少 INSERT 动作的审计
OK   M2 sys_report_sub 删掉 audit_insert  → 红
     捕获: - sys_report_sub 缺少 INSERT 动作的审计
OK   M3 sys_scim_group 删掉 audit_insert  → 红
     捕获: - sys_scim_group 缺少 INSERT 动作的审计
=== 全部 3 处变异均被**台账锁**抓到，且逐字节还原 ===
（本脚本没有写任何逐文件形状锁，全靠 b467 的对账锁 + b468 的 acts 维度）
```

### 变异过程中的两次"判据被误报"

| 尝试 | 现象 | 教训 |
|---|---|---|
| 删审计后留未使用变量 | `judge_fired` 判"编译失败，不算" | 变异必须保持可编译（b460 立过，b463 又踩，**这是第三次**） |
| `MARKER` 仍写旧文案"代码里没有 audit_* 调用" | 三处全报绿 | **失误在挪过**：`acts` 维度上线后，失败文案变成"动作覆盖不完整"。`judge_fired` 的特征串必须与**当前**文案逐字对齐 —— 判据改了，脚本里的串必须跟着改 |

## 5. 验证

| 项 | 结果 |
|---|---|
| report 相关测试 | **123 passed / 0 failed**（含 `test_report_chain` / `test_report_sub_chain` / `test_report_sub_recipients_are_tenant_scoped`） |
| scim 相关测试 | **37 passed / 0 failed** |
| `audit_ledger_matches_code` | PASS |
| 变异 | 3 处红（全部由台账锁抓出） |
| 后端全量 | 3146 passed / 0 failed / 1 ignored |
| `cargo fmt` / `clippy --all-targets` | 零警告（修了一条 `collapsible_if`） |

## 6. 七轮（b459–b468）的收敛情况

| 轮次 | 表 | 方式 |
|---|---|---|
| b459 | `sys_tenant_domain` / `sys_pat` | 逐表 + 形状锁 |
| b460 | `sys_oauth_client` | 逐表 + 形状锁 |
| b461 | `sys_user_credential` | 逐表 + 形状锁（含反向断言） |
| b462 | `sys_rate_limit` | 逐表 + 形状锁 + `TransactionTrait` 锁 |
| b463 | `sys_data_rule` | 逐表 + **MULTI_BRANCH** 精确计数 |
| b464 | `sys_oauth_provider` | 逐表 + MULTI_BRANCH |
| b465 | `sys_msg_channel` | 逐表 + MULTI_BRANCH |
| b466 | `sys_msg_template` | 逐表 + MULTI_BRANCH |
| **b467** | **（结构）审计台账 + 双向对账锁** | — |
| **b468** | `sys_report` / `sys_report_sub` / `sys_scim_group` | **台账驱动，零新增形状锁** |

**10 张表全部补齐，且从第 9 张起不再需要单独写判据。**

## 7. 仍然挂账（§7）

1. **"新增治理表且什么都没写"仍抓不到**（b467 §7 已如实记录）：
   台账锁对账的是"代码里有审计"与"台账登记"两个集合，全新表不在任一集合里。
   补它需要一份「治理面候选集」锚点，且当前 48 张未审计表里混着大量日志表，
   口径定松会大面积误报。**这是明确写下来的取舍。**
2. **`sys_op_recording` 主体表**：台账里只登记了 `_run` / `_step`（Data），
   主体表本身（`sys_op_recording`）尚未登记。它决定"回放会执行哪些动作"，
   按口径可能是 Governance —— 需要单独判定（录制脚本能触发真实 UI 操作）。
