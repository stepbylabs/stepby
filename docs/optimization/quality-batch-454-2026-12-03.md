# 质量批次 b454（2026-12-03）：审计链自愈 + `verified` 如实上报

> 第 10 轮（全量测试轮）。本轮发现 **b450 埋下的真实回归**：截断审计字段却没重算链哈希
> ⇒ 防篡改链从断点起全部失效，而响应仍报"已校验全量"。修法是**启动自愈 + 数字如实**。

---

## 1. 立案：审计链从断点起全部失效，而界面说验了全量

### 1.1 缺陷本体（两处，互为因果）

**① b450 的 `oper_url` 归一化破坏了链哈希**

`m20261203_000001_oper_url_truncate` 把超列宽的 `oper_url` 截到 255 并补 `…`，
**但没有重算 `chain_hash`**。而 `oper_url` 是 `ChainPayload` 的字段之一：

```rust
chain_hash = HMAC(key, prev || "|" || oper_id || "|" || payload_hash)
payload_hash = SHA256(serde_json(ChainPayload { ..., oper_url, ... }))
```

⇒ 那几行的 payload 变了、hash 没变 ⇒ `verify_chain` 必然在第一个被截断行报 broken。

真机取证（2026-12-03）：

```
checked=6201  verified=6062  brokenAtOperId=153544  valid=false  gapCount=463
```

而 `153544` 的 `oper_url` 末尾正是 `,1…`（长度恰好 255）——**就是被截断的那一行**。

**② `checked` 的语义是"全表计数"，不是"验了多少"**

VO 注释写着「参与校验的链节点数」，实现却是 `count_chained()`（全表计数）。
而 `verify_chain` 遇首个不匹配**立即 `return`**（短路——防篡改该有的保守方向：
断点之后的数据已不可信，"通过"也无意义）。

两者叠加的后果：界面显示「共校验 6201 条链节点」，实际只验到第 6062 行就停了，
**其后 475 行从未被校验，而用户以为整条链都验过了**。这是"不可观测的失败"
（失败状态被报成成功态）的典型形态。

### 1.2 严重性

审计链是本项目防篡改的核心能力。链一旦永久 `valid=false`：

- 真正的篡改发生在断点之后时**查不出来**（校验早短路了）；
- 团队会开始忽略这个"永远红的指标"——判据失去意义；
- 而界面还在说"验了 6201 条"，把失效伪装成完备。

### 1.3 为什么不能在迁移里修

链密钥由 `jwt_secret` 派生（`derive_chain_key`，**刻意不落盘不入日志**）。
迁移层拿不到密钥，**合法地**无法重算 HMAC。这是设计使然，不是遗漏。

### 1.4 修法：启动自愈 + 数字如实

**自愈**（`SysOperLogService::rebuild_chain_from`，由 `initialize::run` 调用）：

1. 启动时先 `verify_chain()`；`valid` 则零成本返回（幂等）。
2. 不通过时从 `brokenAtOperId` 起重算：逐行 `HMAC(key, prev, oper_id, payload)`，
   不符则回填，`prev` 随之推进到新值 ⇒ **级联到链尾**。
3. 重算后再验一次：**不确认收敛就等于没修**。三次日志分级（WARN/INFO/ERROR）各自可归因。

**数字如实**（`ChainVerifyVo.verified` 新增）：

- `checked` = 链上总数（语义收窄为"总数"，注释同步订正）；
- `verified` = 实际逐行比对通过数；`valid=true` 时两者相等。
- 前端展示改为「已校验 {verified} / 共 {checked} 条」，并在 `checked > verified` 时
  追加一条 warning：「校验在首个断裂节点处停止……其后的 N 条**未被校验**，不代表它们已通过」。

### 1.5 真机验证（修复前后对比）

| 项 | 修复前 | 修复后 |
|---|---|---|
| 触发日志 | — | `broken_at=Some(153544) verified=6062 checked=6201` |
| 重算行数 | — | `rebuilt=139` |
| 复验 | `valid=false`（同一个 brokenAt） | **`valid=true, verified=6201`**，日志 `审计链重算后校验通过` |
| API | `valid:false / checked:6201 / verified:6062` | **`valid:true / checked:6201 / verified:6201 / brokenAt:null`** |

---

## 2. 修的过程中又踩一个真 bug（首版是错的）

首版写：

```rust
let mut cursor = from;          // ← from 正是第一个要重算的行
self.oper_log_repo.find_chained_batch(cursor, BATCH)   // 谓词是 oper_id > after
```

`find_chained_batch` 的游标是**严格大于**，于是**断点行本身被跳过**——"整条链重算完了，
唯独断点那一行没修"。真机证据：`rebuilt=138`（应为 139），复验仍报同一个 `153544`。

改为 `from.saturating_sub(1)` 后 `rebuilt=139`，复验通过。

**这条值得单独记**：`rebuilt=138 vs 139` 只差 1，如果不是"复验仍红"这个硬信号，
很容易被当成"修好了"放过。**修复必须验证收敛，不能只看"我执行了"。**

---

## 3. 判据（新增 2 例）

| 用例 | 钉住什么 |
|---|---|
| `rebuild_cursor_includes_the_break_row` | 游标初值必须 `from.saturating_sub(1)`；**反向控制**：不得直接以断点为初值 |
| `verify_reports_verified_separately_from_checked` | 三处返回体都必须填 `verified`；逐行通过时 `verified += 1` |

### 3.1 判据自吞第 5 次（如实记录）

首版反向控制写成 `assert!(!body.contains("let mut cursor = from;"))`，
而**测试注释里也写了这个字面量**——`include_str!("sys_oper_log_service.rs")` 把本文件
（含测试体）整篇读进来 ⇒ `contains` 恒真 ⇒ 判据恒红。

改 `format!("let mut cursor = {};", "from")` 拼接，源码里不再有连续字面量。

**这是第 5 次**（b446 迁移测试 / b448 迁移 `{good}` / b450 SQL 字面量 / b202 `include_str!` 扫自己）。
通用问法已在 MEMORY：**凡 `include_str!` + `contains`，先问"这段文字会不会被自己读到"。**

### 3.2 变异验证

回退 `cursor = from`（还原 bug 形态）⇒ `rebuild_cursor_includes_the_break_row` 当场红。

---

## 4. 全量测试（第 10 轮）

| 项 | 结果 |
|---|---|
| 前端全量 vitest | **381 文件 / 3457 例全绿**（261.09s，含 b452 新增的 1 个文件） |
| 全量门禁 | **PASS 124 / FAIL 0 / UNRUN 8**（1299s）——b453 修掉的 `testdata` 保持绿 |

`UNRUN` 8 项需运行环境（`docdelta` 是提交前判据、`actsynth`/`actgate` 需 action 环境、
`backendlog`/`operlog`/`operlogprobe`/`endpcov`/`clickfail` 需真机 e2e），属设计内。

---

## 5. 横向检索：同类「改写审计字段」还有没有别处

检索方式：全仓找 `UPDATE` 语句里出现 `ChainPayload` 字段（`oper_url` / `oper_param` /
`oper_before` / `oper_diff` / `title` / `method` / `oper_time` 等）的地方。

| 位置 | 结论 |
|---|---|
| `m20261203_000001_oper_url_truncate` | ✅ 本轮的立案来源，已由启动自愈兜住 |
| `initialize::schema::ensure_oper_url_within_column_width` | ✅ 与迁移共用同一 SQL，同样被自愈兜住 |
| `safe_truncate`（`oper_param`/`json_result` 的写入侧截断） | ✅ 在**写入时**截断，hash 用截断后的值算 ⇒ 无影响 |
| 保留期清理 / 手动 clean | ✅ 是**物理删除**，走锚点机制（`oper_log_chain_seed`），不是改写 |
| `sys_log_archive_anchor` 登记 | ✅ 只写锚点表，不动日志行 |

**结构性结论**：唯一会"改 audit 行内容"的就是那两条 `oper_url` 归一化语句
（迁移 + 兜底），两者共用同一份 `normalize_sql()`，因此**自愈只需覆盖这一种情况**。
但如果将来再加"数据迁移改审计字段"，必须在同一处补自愈——这一条已写进
`rebuild_chain_from` 的文档。

---

## 6. 文件改动

| 文件 | 改动 |
|---|---|
| `src/service/sys_oper_log_service.rs` | 新增 `rebuild_chain_from`；`CHAIN_VERIFY_BATCH` 提到模块级；`verified` 计数与三处返回体；VO 加 `verified` + 订正 `checked` 注释；+2 判据 |
| `src/initialize/mod.rs` | 启动自愈（verify → 不通过则 rebuild → 再 verify 确认收敛），三级日志 |
| `src/utils/request.ts`… 无 | — |
| `src/api/monitor/operlog.ts` | `ChainVerifyResult` 加 `verified`，订正 `checked` 注释 |
| `src/views/monitor/operlog/index.vue` | 两处展示改为 `verified / checked`；断链时追加"未校验段"警告 |
| `src/i18n/locales/{zh-CN,en-US}/monitor.ts` | 新增 `verifiedOfChecked` / `partialVerifyTip` |

---

## 7. 终态

- 后端 libtest：见 §8（新增 2 例）。
- 前端全量：**381 文件 / 3457 例全绿**。
- `vue-tsc --noEmit`：0 error。
- `cargo fmt --check`：PASS；`cargo clippy -D warnings`：零警告。
- 真机：启动自愈 `rebuilt=139` → 复验 `valid=true, verified=6201`；
  API 返回 `valid:true / verified==checked`。
- 变异 1 处当场红。

## 8. 挂账

无。
