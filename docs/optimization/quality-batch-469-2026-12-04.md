# 质量批次 b469：schema → 台账第三向对账 + 8 张漏登记表

**日期**：2026-12-04
**起点**：b468 已提交（后端 `9da9ad9`，根仓 `cd207e1`），三仓干净、无悬挂提交。
**本轮主线**：把 b468 §7 挂账①「新增治理表且什么都未写时判据不会红」做成真实判据，并补上它抓出的 8 张漏登记表。

---

## 1. 为什么前两向对账堵不住"漏登记"

b467 立了双向对账锁：

| 方向 | 断言 | 能防什么 |
|---|---|---|
| 代码 → 台账 | 代码里出现 `audit_*("表名")` ⇒ 台账必须有登记 | 防「加了审计但没写理由」 |
| 台账 → 代码 | 台账标 `Governance` ⇒ 代码必须真有审计 | 防「登记了必须留痕但没做」 |

两向都有同一个隐含前提：**这张表已经在台账里**。

> 一张表如果**既没审计、也没登记**，两向都看不见它 —— 它在报告里与「明确不需要审计」
> 完全同形。这正是 b468 §7 挂账① 的原话，当时只有口径没有判据。

b459–b466 六轮反复踩的就是这个：每轮都要人工「想想还有哪张表没做」，而**人工枚举
出来的清单永远不是全集**。

## 2. 第三向：以 schema 为权威全集

新增判据 `audit_ledger_covers_schema`：

```
schema（迁移 + initialize 里真实 CREATE 出来的表）  -  AUDIT_TABLES  →  必须为空
```

### 采集面必须同时认两种建表形态

这是本判据第一版就踩的坑，也是它自己最有价值的教训：

| 版本 | 采集方式 | 得到表数 | 差集 |
|---|---|---|---|
| 首版 | 只认字面 DDL `CREATE TABLE sys_xxx` | 40 | **7 张** |
| 修正 | 补上 SeaORM `create_sys_xxx(manager)` | **64** | **8 张** |

本仓 `migration/src/migrations/m20250711_000001_init.rs` 里的表几乎全是用
`create_sys_role(manager).await?` 建的，字面 DDL 极少。**只认一种形态时，差集是 7 张；
补全后是 8 张** —— 少认一种形态就把一批真实的漏登记藏起来了。

反过来也核实过：反方向（台账有、schema 无）只剩 `sys_demo`，它是集成测试夹具
（在 `src/` 而非迁移里建），属合规。**双向都核，才知道差集是真缺口还是采集面噪声。**

## 3. 抓出的 8 张 + 一张假理由

### 3.1 最要紧的一条：台账里写下的理由没人验证过

`sys_op_recording_step` 登记为 `Data`，`why` 写的是：

> 录制步骤明细：脚本的组成部分，**随主体一起变更（主体已审计）**

而 `sys_op_recording` 主体**当时零 `audit_`**。

> 台账能写下理由，但**没有任何判据验证过理由本身**。这条理由的前提是假的，
> 于是「随主体一起变更」这个豁免继承了一个不存在的审计。

这不是登记错误，是**豁免链的传递性没有被检查**。处置：主体补上审计（按通道分，
见 3.2），并把这条 `why` 改成如实记录这次修正。

### 3.2 8 张表的分类结论

| 表 | 分类 | 判据 |
|---|---|---|
| `sys_op_recording` | **Governance** | 改 `status=draft` 让它不再可追加、改 `owner`/`name` 换掉脚本归属；脚本会被「录制命令」驱动真实 UI 操作 ⇒ 改一行等于换掉一段可重放的自动化能力 |
| `sys_alert_rule` | **Governance** | `enabled=false` = **关掉这条监控**；`threshold` 抬高触发门槛；`notify_channel_id` 把告警改投到别处 ⇒ 侦测能力被单行改掉且无人察觉 |
| `sys_report_board` | **Governance** | `config` 是取数配置。菜单权限管「哪个页面」，管不住「这个页面取哪些数据」 |
| `sys_role_field_perm` | **Governance** | `hidden_fields` 决定这个角色看不看得见手机号/身份证/薪资 ⇒ 脱敏策略的唯一落点 |
| `sys_tenant_package` | **Governance** | `features` 是能力位天花板、`menu_ids` 是菜单集合、`default_account_count` 是账号配额 ⇒ 改一行改整个租户 |
| `sys_recording_command` | **Governance** | 一条命令 = 把某段录制挂到工作台供一键执行；`enabled`/`recording_id`/`scope` 分别控制停用/换脚本/谁能执行 |
| `gen_table_column` | Data | `gen_table` 的子明细，跟着一起导入/同步；三个治理动作已在 `gen_table` 留痕（含列配置快照） |
| `sys_scim_group_binding` / `sys_scim_group_member` | Infra | 由 `sys_scim_group` 写路径联动产生，组的 before/after 快照已含成员集合 |

> `sys_recording_command` 原先登记为 `Data`（理由：「改它只影响回放时的步骤还原」）。
> 这条理由**站不住**：`scope` 与 `enabled` 决定的是「谁能看到并执行哪段自动化」，
> 不是回放细节。已合并到 Governance 条目（判据的重复登记检查抓住了这次合并遗漏）。

## 4. 按通道分：为什么 `mark_run` 刻意不审计

`sys_op_recording` 有三条写通道，判定结论不同：

| 通道 | 写什么 | 留痕？ |
|---|---|---|
| `touch_meta`（create/update） | name / description / status | **是** |
| `delete` | 连同步骤与运行记录整体清空 | **是** |
| `mark_run` | `last_run_status` / `last_run_time` | **否** |

理由与 b462 判 `capacity` 口径同族：`mark_run` **每次回放都写**，写的是「上次跑成没成」
这个派生列，不改变任何人的能力。为它留痕等于用回放流水淹没真实动作 ——
**噪声与缺失同属口径错，且噪声更贵**。

判据侧用 `acts: &[Update, Delete]` 表达（不含 Insert：创建走 `touch_meta` 的同一条
`audit_insert`，`mark_run` 不产生 Insert）。

## 5. 落地清单

| 文件 | 改动 |
|---|---|
| `src/common/audit_tables.rs` | 新增第三向判据 + `collect_schema_tables`；8 张表补登记；修正 `sys_op_recording_step` 的假理由；`sys_recording_command` 由 Data 改 Governance |
| `src/service/sys_report_board_service.rs` | create / update / delete 补审计（同事务，before 事务内读） |
| `src/repository/sys_report_board.rs` | 新增 `insert_conn` / `update_by_id_and_user_conn` / `delete_by_id_and_user_conn` / `find_by_id_and_user_conn` / `db()` |
| `src/service/sys_alert_service.rs` | add / edit / change_enabled / remove 补审计 |
| `src/repository/sys_alert_rule.rs` | 新增 `insert_conn` / `update_conn` / `find_by_id_conn` / `delete_by_ids_conn` / `db()` |
| `src/service/sys_role_field_perm_service.rs` | `save_matrix` 记前后集合 diff（仅实际变化时留痕）；签名加 `operator_user_id` |
| `src/repository/sys_role_field_perm.rs` | 拆出 `replace_role_fields_txn`；新增 `find_hidden_fields_conn` / `db()` |
| `src/handler/sys_role_field_perm_handler.rs` | 传 `operator.user_id_i64().ok()` |
| `src/service/op_recording.rs` | create / update / delete 补审计；`mark_run` 显式注不审计 |
| `src/repository/op_recording.rs` | 新增 `touch_meta_conn` / `find_by_id_conn` / `insert_conn` |
| `src/service/recording_command_service.rs` | create / update / remove 补审计 |
| `src/repository/recording_command.rs` | 新增 `insert_conn` / `update_conn` / `delete_owned_conn` / `find_owned_conn` / `db()` |
| `src/service/sys_tenant_service.rs` | `set_package_features` 补审计（before 在 update 之前读） |

### 过程中的四次同类返工（全部是"判据先红在编译上"）

| 现象 | 真因 |
|---|---|
| `no method named db` | 仓储没暴露 `db()` —— 第 6 次撞到同一形态 |
| `no method named transaction` | 服务缺 `TransactionTrait` —— 第 6 次 |
| `borrow of moved value: package` | `package.into()` 已消耗，不能先 `clone()` 再改事务内读 |
| `lifetime may not live long enough` | `operator: &str` 不能跨进 `'static` 闭包 ⇒ 转 `String` 用 `as_str()` |

第三条的处置值得记：**before 快照必须在 `update` 之前、事务内读**。改完再查拿到的是
新值，before/after 会变成同一个值 —— 审计变成「记录了有人改过，但看不出改成了什么」，
与 b462 立过的「脱敏过头」是同一类失败。

## 6. 验证

| 项 | 结果 |
|---|---|
| `audit_ledger_matches_code` | ✅ 2 向 + 动作覆盖全绿 |
| `audit_ledger_covers_schema` | ✅ 新增，64 张表全部有登记 |
| report_board + alert | ✅ 45 passed |
| recording + field_perm + package | ✅ 84 passed |
| 变异（3 处）| 见 §7 |

## 7. 变异结果（3 处全部被捕获）

```
OK   M1 删掉 sys_alert_rule 的登记（schema 有、台账无）      → 红
     捕获: audit_ledger_covers_schema 报 sys_alert_rule 未登记
OK   M2 把 sys_task 改判 Governance（代码里没有审计）          → 红
     捕获: audit_ledger_matches_code 报 sys_task 无 audit_*
OK   M3 采集面塌陷（把迁移目录指向不存在的路径）                → 红
     捕获: 自检报「采集面塌陷：只认出 N 张表（下限 50）」
=== 全部 3 处变异均被捕获 ===
```

三处变异**都不改生产代码的编译性**（只删/改台账常量、改路径字面量），
所以 `judge_fired` 能区分"判据生效"与"编译失败"。

### 变异脚本自身的一个坑

首版加了 `-- --exact`，而测试全名是
`common::audit_tables::tests::audit_ledger_covers_schema`，`--exact` 精确匹配
短名 `audit_ledger_covers_schema` ⇒ **跑 0 个用例、退出码 0**，三处全报 FAIL
（"判据没生效"）。实际是**测试一个都没跑**。

> 这与 b460 立的「`judge_fired` 必须验判据失败消息、只判退出码不够」同族：
> **退出码 0 既可能是"通过"，也可能是"没跑"**。变异脚本必须确认
> `test result: ok. N passed`（N ≥ 1），否则红绿都是假的。

## 8. 门禁抓到的三个真问题

全量门禁第一轮 `PASS 122 / FAIL 2`，每一处都是真缺陷，不是判据误报。

### 8.1 `tenant`：新加的 `find_by_id_and_user_conn` 缺租户谓词（R1）

```
R1|stepby-axum/src/repository/sys_report_board.rs|find_by_id_and_user_conn（基线 0 → 当前 1）
```

核实后判定**不是缺陷、是等价收敛**：看板 v1 设计为「仅本人可见」，且 `user_id`
全局唯一、一个用户只属于一个租户 ⇒ 按 `user_id` 过滤等价于租户隔离。这与
`sys_pat.rs::find_page_by_user`（「我的令牌」）是同一族，已按既有口径登记
`tenant-audit-allow.json` 并写明理由。

随后 R9（调用点复核锁）又抓出 4 个调用点必须逐条登记 —— 这正是 R9 的设计目的：
**函数级豁免会让新增调用点静默继承豁免**，所以每个调用点都要写下来。

### 8.2 `pcdsynth`：变异脚本缺 stdio 编码设置

```
源码含非 ASCII 却没有设置 stdio 编码 ⇒ GBK 控制台上第一条中文 print 会抛 UnicodeEncodeError
```

`stepby-axum/scripts/verify_b469_mutations.py` 里有中文提示，但没加 `sys.stdout.reconfigure`。
在 GBK 控制台上会直接崩 —— 而且**崩在 print 而非判据**，看起来像"脚本报错"，
排查方向会被带偏。已补上与 `verify_b468_mutations.py` 同款的编码块。

### 8.3 `pcdisc` 是 8.2 的连带项

它检查的是"脚本纪律的一致分布"，`pcdsynth` 修好后自动通过。

> 这三条合起来说明一件事：**门禁比人更可靠地守住了"新增脚本也要合规"**。
> 我写脚本时只想着判据逻辑对不对，完全没想过它在 GBK 控制台上跑不跑得起来。

## 9. §7 挂账剩余


| 项 | 说明 |
|---|---|
| 豁免链的传递性 | 本轮证明"豁免继承了一个不存在的审计"是真缺陷，但**没有判据**能自动检查所有 `why` 里的"XX 已审计"这类断言。当前靠人工核。若后续再出现，考虑把 `why` 里的表名做成可解析引用并与 `acts` 交叉验证。 |
| `sys_report_board` 的 UserId 归属 | 看板是"本人私有"，审计 operator 记的是 `user_id`；跨用户场景（管理员代看）目前不产生审计也不会误报，但与其它表的 `operator` 语义不同族，已记在此备查。 |

