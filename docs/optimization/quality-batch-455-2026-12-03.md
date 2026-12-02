# 质量批次 b455（2026-12-03）：审计链自愈不得洗白篡改

> 本轮修的是 **b454 引入的结构性漏洞**：自愈把「任何断链」都当待修，
> 于是真实篡改只要等一次重启就被"修好"。真机取证 + 双向判据。

---

## 1. 立案：自愈把检测能力变成了掩盖能力

### 1.1 缺陷本体

b454 的启动自愈逻辑：

```rust
match verify_chain().await {
    Ok(vo) if vo.valid => { /* 链完好 */ }
    Ok(vo) => rebuild_chain_from(vo.broken_at_oper_id).await,   // ← 无条件重算
    Err(e) => ...
}
```

`rebuild_chain_from` 会**按当前 payload 重算 HMAC 并回写 `chain_hash`**。
它无法区分两种断链：

| 断链原因 | 应该怎么做 |
|---|---|
| b450 的 `oper_url` 归一化（已授权改写） | 重算修复 |
| **真实篡改**（有人改了审计行） | **绝不能修**——那等于覆盖证据 |

代码没有任何判定，一律重算。

### 1.2 真机取证（这是本轮最关键的一步）

```sql
-- 模拟攻击：改一条链上行的 oper_url，hash 保持原值
UPDATE sys_oper_log SET oper_url='/STEALTH-TAMPER' WHERE oper_id=153771;
```

| 阶段 | verify 结果 |
|---|---|
| 篡改后 | `valid=false, brokenAt=153771, verified=6200` ← **正确发现** |
| 重启（b454 版本） | 日志 `rebuilt=1` → **`valid=true, verified=6201`** ← **篡改被洗白** |
| 数据实际值 | `oper_url = '/STEALTH-TAMPER'`（伪造内容仍在） |

**结论**：b454 之后，`valid=true` 不再能证明"未被篡改"——攻击者改完数据等一次重启即可。
这比原始缺陷（b450 破坏链）更严重：它把**检测**能力变成了**掩盖**能力。

### 1.3 为什么这是结构性问题而不是参数问题

链的数学性质决定了 `rebuild_chain_from` 的能力与攻击者的能力**完全相同**：
两者都需要"用密钥重算 HMAC"。区别只在**授权**——而代码里没有任何授权判定。
这属于 AGENTS「闸与并发」同族的教训：**有写能力的地方必须有闸，且闸要覆盖整个窗口**。

---

## 2. 修法：可归因前置判定（写之前就要过闸）

### 2.1 判定口径

只承认一类断点：**`oper_url` 被 `redact::sanitize_oper_url` 截断过的行**。

```rust
fn is_break_attributable_to_known_normalization(m: &Model) -> bool {
    let Some(url) = m.oper_url.as_deref() else { return false };
    url.chars().count() == OPER_URL_MAX_CHARS && url.ends_with('…')
}
```

特征与写入侧/迁移侧**共用同一常量**（`OPER_URL_MAX_CHARS = 255`）与同一标记（`…`）。
这是目前唯一会改动 `ChainPayload` 字段的已授权操作。

### 2.2 顺序不可交换

```rust
// 必须先判可归因，再决定要不要动数据
let Some(row) = self.oper_log_repo.find_by_id(from).await? else { return Ok(0) };
if !Self::is_break_attributable_to_known_normalization(&row) {
    tracing::error!("审计链断点无法归因于已知归一化 ⇒ 疑似篡改，拒绝重算");
    return Ok(0);          // ← 保持 valid=false
}
let mut cursor = from.saturating_sub(1);   // 之后才开始写
```

**一旦先写入再判定，"我改的"与"攻击者留下的"就无法区分了。** 这条顺序用判据钉死。

### 2.3 真机验证（双向）

| 场景 | 修复前（b454） | 修复后（b455） |
|---|---|---|
| 篡改 → 重启 | `rebuilt=1` → `valid=true`（洗白） | `rebuilt=0` + ERROR「疑似篡改」→ **`valid=false`** |
| 截断特征断链 → 重启 | `rebuilt=1` → `valid=true` | `rebuilt=1` → **`valid=true`**（自愈没被废掉） |
| 篡改数据本身 | 仍在（但已"合法化"） | **仍在且仍被标记为破坏** |

日志取证（修复后）：
```
WARN  审计链存在断点 broken_at=Some(153771) verified=6200 checked=6201
ERROR 审计链断点**无法归因于已知归一化** ⇒ 疑似篡改，拒绝重算 ... oper_url_len=17
WARN  审计链已从断点重算回填 rebuilt=0
ERROR 审计链重算后仍不通过——存在重算之外的改动，需人工核查
```

### 2.4 已知边界（有意为之，已在台账挂后续项）

若攻击者恰好把 `oper_url` 改成「长度 255 且以 `…` 结尾」的形态，本判定会放行。
这是**精度换可用性**的自觉取舍：

- 不做这层鉴别：攻击完全无门槛（任意改动都洗白）；
- 做了之后：攻击者必须构造特定形态，且 `rebuilt` 计数与 `brokenAt` 都会入 WARN/ERROR 日志，运营可回溯。

彻底做法是给每次已授权改写登记一条**签名锚点**（需新增表 + 迁移），不在本轮风险预算内。

---

## 3. 判据（新增 2 例 + 端到端脚本）

| 用例 | 钉住什么 |
|---|---|
| `break_attribution_rejects_everything_except_truncation_marker` | **双向 6 个断言**：截断特征放行；普通 URL / None / 恰好 255 无标记 / 带标记但长度不符 / 超长带标记 **全部拒绝** |
| `rebuild_checks_attribution_before_any_write` | 源码语句顺序：可归因判定必须早于第一次 `set_chain_hash` |
| `stepby-axum/scripts/verify_b455_no_whitewash.py` | 真机双向：篡改不被洗白 + 截断特征仍能自愈 + 还原后恢复 |

### 3.1 为什么反向断言是重点

只测"截断特征放行"时，**判定恒返回 `true` 也能让判据变绿**——那正是 b454 的缺陷形态。
所以反向 5 个断言（含 `None`、长度对但无标记、有标记但长度不对）才是这条判据的价值所在。

### 3.2 变异验证（2 处，全部当场红）

| 变异 | 手段 | 结果 |
|---|---|---|
| A：判定恒放行 | `is_break_attributable...` 直接 `return true` | 双向判据红（还原 b454 形态） |
| B：删掉判定调用 | 移除 `if !is_break_attributable...` 整段 | 顺序锁判据红 |

---

## 4. 顺带修复：`tenant` 门禁的 R9 候选（我 b454 引入）

门禁基线报：

```
low  sys_oper_log_service.rs:1811  find_prev_chain_hash => rebuild_chain_from  无 tenant 证据
low  sys_oper_log_service.rs:1811  find_chained_batch   => rebuild_chain_from  无 tenant 证据
```

**这是正当的平台级全量操作，不是缺口**：

- `chain_hash = HMAC(key, prev, ...)` 而 prev 是**上一行的 hash** ⇒ 链是一条**贯穿全表的单链**；
- `verify_chain` 的文档原文：「链哈希跨租户串联，任何子集校验都会因缺失前驱而误报断裂，故固定全量执行」；
- 按租户过滤 ⇒ 每个租户只拿到自己的行、prev 断在租户边界 ⇒ **每个租户的链都报 broken** ⇒ 防篡改对所有人失效。

安全性由**调用链**保证：唯一生产调用方是 `initialize::run` 的启动自愈（无外部输入、无租户上下文），
且只回写同一行的 HMAC 重算值、不读不写任何租户数据；可归因判定进一步收窄可重算面。

已按格式登记 `scripts/tenant-audit-allow.json` 的 `callSites`（含完整理由），R9 归零。

---

## 5. 文件改动

| 文件 | 改动 |
|---|---|
| `src/service/sys_oper_log_service.rs` | 新增 `is_break_attributable_to_known_normalization`；`rebuild_chain_from` 加前置判定（写在任何 UPDATE 之前）；+2 判据 |
| `stepby-axum/scripts/verify_b455_no_whitewash.py` | **新增**（真机双向验证，5 项判据，自带数据还原） |
| `scripts/tenant-audit-allow.json` | 登记 2 条 R9 callSites + 完整理由 |

**纯后端一轮，前端零改动。**

---

## 6. 终态

- 后端 libtest：见 §7（新增 2 例）。
- `cargo fmt --check`：PASS；`cargo clippy -D warnings`：零警告。
- 关键门禁 7 组全 PASS（含修复前的 `tenant`）。
- 真机双向验证：**5 项全绿**（篡改不被洗白 / 数据未被改写 / 截断特征仍自愈 / 还原后恢复）。
- 变异 2 处全红。

## 7. 挂账

**1 条**（有意留待后续，不是遗漏）：

- **签名锚点制**：给每次"已授权改写审计字段"登记一条带签名的锚点记录，
  使可归因判定不再依赖「`oper_url` 长度 + `…` 标记」这种**形态特征**
  （形态可伪造）。需要新增表 + 迁移 + 写入点改造，超出变化面轮风险预算。
  当前形态判定的取舍与残留风险已在 §2.4 写明。
