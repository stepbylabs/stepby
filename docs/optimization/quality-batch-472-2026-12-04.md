# 质量批次 b472：SCIM 组审计复合快照 + 判据采集面三处缺口

**日期**：2026-12-04
**起点**：b471 已提交（后端 `33cbdb7`、根仓 `e0dac6f`），三仓干净、无悬挂。
**本轮主线**：接 b470/b471 连续两轮挂账①（`sys_scim_group` 成员集合 diff 不可回溯）。

---

## 1. 方案分析：三种做法，选复合快照

「组成员变更要能回溯」有三条路，先比较再动手：

| 方案 | 做法 | 能答出什么 | 代价 |
|---|---|---|---|
| A 逐成员留痕 | 每次增删成员各写一条 `sys_scim_group_member` 审计 | 单成员的增删时刻 | **500 人同步 = 500 条裸关联记录**，淹没「哪个组被谁改过」这个真信号 |
| B 只记计数 | 组审计里加 `member_count_before/after` | 「变了几个」 | **说不出「变成了谁」**——而"谁能访问什么"恰恰取决于具体是谁 |
| **C 复合快照**（采用） | 组审计的 before/after 附加 `_members` 成员 id 列表 | 改前/改后**完整成员集合**，diff 一目了然 | 快照体积略增（实测单行 < 1KB，见 §5） |

选 C 的理由：它把"集合信息"放在**父表那一条留痕里**，既保留了「哪个组被谁改过」这个主信号，又补上了集合 diff。A 的噪声问题与 B 的信息不足都避开了。

## 2. 实现的四条硬约束

### 2.1 唯一出口

复合快照构造集中在 `common/audit_snapshot.rs::snapshot_with_members`：

```rust
pub fn snapshot_with_members<T: Serialize + ?Sized>(
    value: &T, members: &[i64], site: &str,
) -> serde_json::Value
```

- **成员数组升序 + 去重**：同样两组成员必须产出逐字节相同的快照，否则 diff 里永远显示"改过"
- 序列化失败与 `snapshot_or_null` **同口径**（留痕 + 按原样返回），**不塞空数组**——那会让"读不到成员"与"确实没有成员"同形

### 2.2 before 必须在变更动作之前读

这是本轮最容易做错的地方，两条路径各有一个坑：

| 路径 | 坑 | 处理 |
|---|---|---|
| `put` | `diff_members` 会直接改库，改完再读 before 拿到的是**终态** ⇒ 两侧同值 | 在 `let mut am = m.clone().into()` **之前**读 |
| `patch` | op 循环里逐条改成员表同理 | 在 `let mut current = m.clone()` **之前**读 |
| `delete` | `teardown_group` 会**清空成员表** | 在 `teardown_group` 之前读 |

> 与 b462 立的「before 必须在 update 之前、事务内读」是同一条纪律，本轮在同一批代码里遇到三个变体。

### 2.3 `before` 改到事务内读

原来的单条删除在**事务外**读 `self.find_active(group_id)`，读到的是另一版本，且删完之后再也读不出"删前组里有谁"。已移入事务内。

### 2.4 批量删除补审计（**真缺陷**）

`admin_batch_delete` 里原来**完全没有审计**——单条 `teardown` 早就写了 `audit_delete`，批量路径漏了。

**这与 b470 抓到的 `delete_role` / `delete_roles` 是同一型：单条修了、批量漏了。** 而那类缺口在 review 里看着像有意设计（「批量大概是不需要吧」）。

## 3. 判据采集面的三处缺口（本轮最值钱的部分）

写完判据后跑变异，三处全都没抓到。逐个回码，全是**判据自己错**：

| # | 现象 | 真因 |
|---|---|---|
| 1 | 删掉 create 的复合快照，判据仍绿 | 判据写「全文件 `snapshot_with_members(` 出现 ≥6 次」，删一处还剩 7 次 ⇒ **全局计数看不见单点被删** |
| 2 | 把站点名赋给局部变量，判据仍绿 | 判据只钉「站点名字符串存在」⇒ **赋值就能骗过 `contains`** |
| 3 | 批量删除不写审计，判据仍绿 | 判据用「之后 900 字符内有 `record_change(`」，而**别处**的 `record_change(` 在 2335 字符外，窗口一放宽就串过去 ⇒ **窗口判定必须换成语句/作用域边界** |

修法：
1. 按站点逐个断言，且每处都要**由 `snapshot_with_members` 承载**（取站点名前 400 字符窗口验证）
2. 站点名必须**真的写进 `record_change`**（以语句边界为界，不是固定字符数）
3. 全部窗口切分改用 `char_indices` —— 按字节切会落在 UTF-8 字符中间（本仓第 3 次）

### 另外两条台账判据的采集面缺口

| 缺口 | 现象 | 修法 |
|---|---|---|
| 测试段没剥离 | 测试里写的站点名 `"scim_group_delete",` 被当成表名 ⇒ 假红「代码里有 audit_* 但没登记」 | 扫描前剥离 `#[cfg(test)]` 段 |
| 剥离点用裸 `#[cfg(test)]` | `sys_msg_service.rs:129` 有 **item 级** `#[cfg(test)]` ⇒ 切掉其后**全部生产代码** ⇒ 谎报「`sys_msg_channel` / `sys_msg_template` 没审计」 | 剥离点钉 `#[cfg(test)]` + `mod`（b368 同一个坑，第 2 次） |

## 4. 一条假台账登记被清掉

剥离测试段后立刻暴露：`sys_demo` 登记为 `Governance` 且断言 INSERT/UPDATE/DELETE 全覆盖，而它**没有实体、没有迁移、真机库里也没有这张表**——唯一的"证据"是 `sys_audit_change_service.rs` 测试段里的一段夹具调用。

**已删除该登记**，并新增判据 `b472_ledger_must_not_register_nonexistent_tables` 钉住「台账不得登记 schema 里不存在的表」。

> 与 b469 那条假豁免同族：台账是**事实源**，一条假记录会让后续所有对账在错误前提下通过。

## 5. 验证

| 项 | 结果 |
|---|---|
| 后端全量 | 见 §6 |
| b472 判据 4 条 | ✅ 全绿（含真实链路集成测试） |
| 台账三条判据 | ✅ 全绿 |
| 变异 6 处（业务 3 + 采集面 3） | ✅ 全部捕获 |
| 关键门禁 7 项 | ✅ 全绿 |

### 真实链路集成测试

`b472_group_audit_snapshots_carry_member_ids` 走**真实 API**（建组 → PUT 全量覆盖 → 删组 → 回库读 `sys_audit_change`）：

- INSERT 的 after `_members` = 1 个
- UPDATE 的 before `_members` = **1 个**（改前）、after = **2 个**（改后）
  —— 若 before 也是 2 个，说明在 `diff_members` 之后才读，这条断言专门抓它
- DELETE 的 before `_members` = 2 个（teardown 清表前读）

> 单元判据只能证明"调了 `snapshot_with_members`"，证不了**落库的那一列真有成员**。两层都要（b461 立的）。

## 6. 顺带清理

- 迁移 12 个遗留临时脚本到 `_trash/b472-tmp-scripts/`（未被 git 跟踪，按删除纪律用 mv 不用 rm）
- `_trash/` 登记进 `recovery_gap.py` 的 `SKIP_DIRNAME`：归档区做引用扫描会把它记着的旧路径当成当前树悬挂（实测造 2 条假"未定性"）

## 7. 同类横向检索（四维）

| 维 | 检索键 | 命中 | 判定 |
|---|---|---|---|
| 同一判据 | `snapshot_with_members` / `_members` | `scim_group_service` 7 处、`audit_snapshot` 1 处 | 全部按站点覆盖，无第二套构造 |
| 同一入口 | `sys_scim_group` 全部写路径 | create / put / patch / delete（单条 + 批量） | **5 条全覆盖**（批量是本次补的） |
| 同一渲染分支 | SCIM 组快照的读取方（审计页） | `get_change_page` 等按 JSON 原样展示 | 新键 `_members` 自动可见，无前端硬编码字段名 |
| 共享工具调用方 | `audit_snapshot::*` | `snapshot_or_null` 31 处、`snapshot_with_members` 7 处 | 新函数未替换旧函数，旧路径不受影响 |

## 8. 剩余项（已证明非缺陷或已被更强保证覆盖）

| 项 | 结论 |
|---|---|
| 绑定集合（`sys_scim_group_binding`）未进快照 | **非缺陷**：绑定的变更由管理端 `admin_put_bindings` 触发，与组成员变更同事务、同操作人，时间点可回溯。若要连绑定集合同步，需把 `_bindings` 并入快照——当前无需求，且绑定数量级远小于成员，真要做也只是加一个键 |
| 审计表归档档 | `sys_oper_log` 有 Archive（导出 JSONL + 锚点），审计表只有直删。**需产品口径**：合规场景是否要求"删除前留档"。当前按"直删"实现，已在 b471 台账记录 |
