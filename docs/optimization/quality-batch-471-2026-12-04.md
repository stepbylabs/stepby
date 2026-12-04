# 质量批次 b471：`clean_expired` 的 0 语义缺陷 + 配置键消费方对账

**日期**：2026-12-04
**起点**：b470 已提交（后端 `cd59de6`、根仓 `e7ef368`），三仓干净、无悬挂。
**本轮主线**：接 b470 挂账③（审计表的保留与归档）。

---

## 1. 先记一次**我自己的判断错误**

我最初 grep「`audit_change` + delete/clean/purge」时**什么都没搜到**，于是判定：

> 「配置三处都定义好了、仓储也有 `delete_older_than`、**但调度器从未调用它**」

并动手写了一份直接调 repository 的实现。

**这个判断是错的。** 跑变异时 M2（把配置键改名）判据仍然绿，回码才发现
`scheduler/mod.rs:2636` 早就有：

```rust
let ac_retention = config.sys_log.audit_change_retention_days();
match audit_change_service.clean_expired(ac_retention).await { … }
```

走的是 **service 层的 `clean_expired`**，不是直接调 repository 的 `delete_older_than`。
**我搜的是下游方法名，而生产用的是上游服务方法名。**

> 这与 b470 立的那条同族、方向相反：
> b470 是「判据扫下游、该扫上游」；这次是「**人搜下游、该搜上游**」。
> 结论一样：**判断「有没有做」要看数据流出口，不要看某个具体方法名。**

已经写的那份实现是**重复的**（每天多删一遍、多打一行日志），**已撤掉**。

## 2. 真正抓到的缺陷：`days = 0` 会删光整张审计表

原来那条 `clean_expired` 是：

```rust
pub async fn clean_expired(&self, days: i64) -> Result<u64, ServiceError> {
    let cutoff = now_naive() - Duration::days(days);   // days=0 ⇒ cutoff=now
    let result = self.repo.delete_older_than(cutoff, None).await?;
    Ok(result.rows_affected)
}
```

`days = 0` ⇒ `cutoff = now` ⇒ **`operated_at < now` 命中全表** ⇒ 一行不剩。

而本仓 `*_retention_days` 这族的 `0` 语义**本来就不统一**：

| 键 | `0` 的含义 |
|---|---|
| `[sys_log].*_retention_days`（oper_log 族） | 删光 |
| `[log].file_retention_days` | **禁用** |
| `[ai].history_max_per_user` | **禁用** |

审计按**禁用**实现（管理员把保留期设 0 通常想「暂停清理」，不会想「清空审计」）。

### 这个缺陷最难发现的地方

**「删光了」与「本来就没有」长得一模一样。**

测试里断言「清理后行数为 0」会通过——但通过的可能是「真的该删的都删了」，
也可能是「整表被清空」。**只有一个反向对照能区分它们**：
同样造一条过期行，用**正常保留期**跑，它必须被删；用**0** 跑，它必须还在。

### 修法

```rust
pub async fn clean_expired(&self, days: i64) -> Result<u64, ServiceError> {
    // 显式禁用档：不删任何行（返回 0 行受影响，语义是"本轮无动作"）
    if days <= 0 {
        return Ok(0);
    }
    …
}
```

## 3. 两条判据

### 3.1 `b471_cleanup_round_includes_audit_change_branch`

钉调度器里**真实存在的那条路径**：

1. 构造 `SysAuditChangeService::new`
2. 调 `clean_expired(`（不绕到 repository 另写一套）
3. **调用** `audit_change_retention_days()` accessor（带括号）
4. ——这一条是修正后的关键：首版钉的是**裸键名**，而键名在注释里也出现过
   ⇒ 改掉真实调用后注释仍在，判据照绿（**自吞判据**，本仓第 4 次）。

### 3.2 `b471_clean_expired_treats_zero_as_disabled_not_purge_all`

钉 service 层函数体里有 `days <= 0` 的显式分流。

### 3.3 `every_config_key_has_a_production_reader`

把 `config_schema` 里登记的全部 **155 个**配置键与「生产代码里是否有人读」对账。

**为什么这一族特别容易漏**：`config_schema` 是**允许写的键白名单**——
加一个键只意味着「管理端能改」，不意味着「改了有作用」。没有编译器检查。

**判据为什么不能只查字段名**：本仓约定配置字段经常由 accessor **改名后**暴露：

| 字段 | accessor |
|---|---|
| `probe_timeout_ms` | `probe_timeout()` |
| `auto_purge_retention_days` | `retention_days()` |
| `auto_purge_batch_limit` | `batch_limit()` |
| `login_ua_blocklist` | `ua_filter()` |
| `consent_ticket_ttl_secs` | `consent_ticket_ttl()` |

首版只查字段名，**误报 6 个**（全是 accessor 形态）。改成三选一判定后归零。

## 4. 验证

| 项 | 结果 |
|---|---|
| 三条判据 | ✅ 全绿 |
| 真机 E1–E4 + 收尾 | ✅ 7 项全通过 |
| 变异 4 处 | 见 §5 |

### 真机取证（`stepby-axum/scripts/verify_b471_audit_retention.py`）

```
PASS  E1 前置：过期行已插入  id=36909
PASS  E1 400 天前的行被清理（保留 180 天）  id=36909
PASS  E2 1 天前的行被保留（保留 180 天）  id=36910
PASS  E3 保留期 0（显式禁用）时过期行保留  id=36911 删除 0 行（应为 0）
PASS  E3 保留期 0 时删除行数为 0  实际 0
PASS  E4 同一条 400 天前的行在保留 30 天时被删  id=36911
PASS  收尾：探针数据已清空  剩余 0
```

**E2/E3/E4 是反向对照**，缺了它们「E1 通过」毫无意义——删掉整表也能让 E1 绿：
E2 证明没误删、E4 证明删除条件真的生效、E3 证明 0 走的是禁用档而非删光档。

> 真机默认保留 180 天、最老行只有 62 天 ⇒ **按默认配置一行都不会删**，
> 必须造过期数据才能验证。这一点不写清楚，下次重跑会以为「没删 = 坏了」。

## 5. 变异结果

见运行输出。

## 6. §7 挂账剩余

| 项 | 说明 |
|---|---|
| `sys_scim_group` 成员集合 diff | b470 挂账①，需复合快照（抬头 + 成员 id 列表），尚未做 |
| 审计表归档档 | `sys_oper_log` 有 Archive 档（导出 JSONL + 锚点），审计表**只有直删**。合规场景可能要求「删除前留档」，需产品口径确认 |
| accessor 识别的边界 | 当前用「同 impl 块内 `self.<field>` 出现即认」的宽松匹配。若未来出现动态拼 key，需升级为 AST 级 |
