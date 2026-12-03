# b463：`sys_data_rule` 审计空白（数据权限规则零留痕）

> 日期：2026-12-03 | 三仓：`stepby-axum` | 本轮只测变化面
> **本轮起改为「一表一提交」**（用户 2026-12-03 22:17 明示）

## 1. 立案

`sys_data_rule` 定义「**某个角色能看哪些行**」：`table_name` + `field_name` + `op` +
`rule_value` 由 `build_conditions` 求值成附加到业务查询上的谓词
（例：`sys_user.create_by = 当前用户`）。

改它一行 = **直接改数据可见范围**：

| 改动 | 后果 |
|---|---|
| `rule_value`：`current_user` → `current_tenant` | 该角色从"只看自己创建的"变成"看整个租户的"（**越权可见**） |
| `op`：`eq` → `like` 配 `%` | 谓词退化到近乎恒真 |
| `status` 置非 `'0'` | `rules_for_roles` 过滤掉它 ⇒ 数据面**放宽** |
| `remove` | 软删 + 清角色绑定 ⇒ 同样放宽 |

而这张表**零 `audit_`**：数据越权事件的复盘第一问是
「这个角色的可见范围是什么时候被放开的、谁改的」。

## 2. 修法：3 处，追加进已有事务

| 位置 | 审计 |
|---|---|
| `save` 新建分支 | `audit_insert` |
| `save` 更新分支 | `audit_update` |
| `remove` | `audit_delete`（快照用**软删后**的行，保留规则语义） |

`save` / `remove` **都已有事务**（b188 / 批次十五立的），审计追加在 `commit()` 之前。
两处 `before` 快照都在 `existing.into()` **之前**克隆（b460/b462 各踩过一次，这是第三次）。

## 3. 关键设计判断：`rule_value` **不得**脱敏

按 b462 立的规则：**脱敏的对象是「能当凭证用的材料」，不是「敏感的业务参数」**。

若把 `rule_value` / `op` / `table_name` / `field_name` 加进脱敏清单，审计会变成
"记录了有人改过数据权限规则，但说不出改成了什么"——**比不留痕更误导**。
规则语义本身就是审计要记录的内容。

已立反向断言 `data_rule_semantic_fields_must_stay_visible_in_audit`。

## 4. 判据进化：存在性检查看不见「多分支方法」

这是本轮最有价值的过程记录。

### 首版判据（有缺陷）

`every_data_rule_write_audits_inside_its_transaction` 首版只看
**「方法体内是否出现 `audit_*`」**。变异验证结果：

```
FAIL M1 save 更新分支删掉 audit_update → 绿（判据没牙）
FAIL M2 save 新建分支删掉 audit_insert → 绿（判据没牙）
```

原因：`save` 一个方法里含**两处**审计（新建分支 + 更新分支）。
删掉任意一处，另一处还在 ⇒ 判据仍绿。

> **「存在性」判据对「多分支方法」结构性失明。**
> 一个方法里有 N 个出口时，"有审计"不等于"每个出口都有审计"。

### 修法：多分支精确计数

```rust
const MULTI_BRANCH: &[(&str, &[&str])] = &[
    ("save", &["audit_insert(", "audit_update("]),  // 两个分支各一次
    ("remove", &["audit_delete("]),
];
```

对每个方法，**每一个**登记的审计调用都必须出现，缺一即红。重跑：

```
OK   M1 save 更新分支删掉 audit_update → 红
     捕获: 多分支写方法的每个分支都必须留痕：/ save: 缺少 audit_update(
OK   M2 save 新建分支删掉 audit_insert → 红
     捕获: ... save: 缺少 audit_insert(
OK   M3 把 rule_value 塞进脱敏清单 → 红
```

### 顺带两次「变异被误报」

| 尝试 | 结果 | 教训 |
|---|---|---|
| 变异后留未使用变量 | `judge_fired` 判「编译失败，不算」 | 变异必须保持可编译（b460 立过） |
| `marker` 写成"必须同事务留痕"，实际文案是"都必须留痕" | 三处全报绿 | **`judge_fired` 的特征串必须与实际文案逐字一致** —— 这是 b460 那条纪律的延伸：只断言"失败消息出现过"还不够，串本身写错就退化成"只判退出码" |

## 5. 验证

| 项 | 结果 |
|---|---|
| `data_rule` 相关测试 | 12 passed / 0 failed |
| 两条新判据 | 均 PASS |
| 变异 | 3 处红（`judge_fired` 为真） |
| 后端全量 | 见提交信息 |

## 6. 落地清单

| 文件 | 改动 |
|---|---|
| `src/service/data_rule_service.rs` | `save`（两分支）/ `remove` 补审计；+2 判据 |
| `stepby-axum/scripts/verify_b463_mutations.py` | 3 处变异（含反向正控） |

## 7. 后续（一表一提交的剩余清单）

按风险排序，剩余待补的表：

| 表 | 服务 | 改一行的后果 |
|---|---|---|
| `sys_oauth_provider` | `sys_oauth_service` | 改 authorize/token URL ⇒ 把 IdP 指向自己（**凭证劫持**） |
| `sys_msg_channel` | `sys_msg_service` | 改 webhook/密钥 ⇒ 把通知发到自己那儿 |
| `sys_msg_template` | `sys_msg_service` | 改模板 ⇒ 钓鱼内容 |
| `sys_report` / `sys_report_sub` | `sys_report_service` | 改数据集/SQL ⇒ 越权取数 |
| `sys_scim_group` | `scim_group_service` | 改组成员 ⇒ 身份供给越权 |
| `sys_op_recording` | `op_recording` | 改录制脚本 ⇒ 篡改自动化动作 |
| `sys_tenant_package` | （无写方法，只需确认） | — |
