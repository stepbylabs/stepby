# 质量批次 b456（2026-12-03）：软删「删除时刻」从未被写入

> 本轮修的是一条**贯穿写入侧 → 读侧 → 清理侧**的口径分裂：
> 全仓 25 处软删写入**一条都没写 `update_time`**，而回收站与到期自动清理
> 都拿 `COALESCE(update_time, create_time)` 当"删除时刻"。
> 真机后果：53 条软删行全部被判"已过期"，`auto_purge_mode = on` 一开就全清（不可逆）。

---

## 1. 立案

### 1.1 缺陷本体

| 面 | 读的是 | 代码位置 |
|---|---|---|
| 回收站列表 | `DELETED_AT_EXPR` = `COALESCE(update_time, create_time)` | `recycle_service::list` |
| 到期自动清理 | 同一常量 | `recycle_service::auto_purge` / `purge_one` |
| **写入侧（25 处）** | **只写 `del_flag`** | `repository/{sys_dept,sys_dict_data,sys_dict_data,sys_dict_type,sys_job,sys_menu,sys_post,sys_report,sys_report_sub,sys_role,sys_user,sys_web_hook}.rs` |

也就是说：`COALESCE` 的第一个分支**永远是 NULL**（没人写），表达式恒取 `create_time`。

### 1.2 真机取证（三层证据）

**证据 A：列表显示的时刻与真实删除时刻差两个月**

```text
GET /system/recycle/list?table=sys_dict_data
→ [{"id":723,"deletedAt":"2026-12-02T09:35:01Z"},
   {"id":722,"deletedAt":"2026-09-30T21:58:03Z"}, …]     ← 摊在两个月里
直查 sys_dict_data: update_time 47/49 行为 NULL，另 2 行是**编辑**时刻（09:15 / 11:01）
```

**证据 B：审计表说这 49 条是同一秒删的**

```text
sys_audit_change (action='DELETE'):
  2026-12-02 17:30:23.783331500  sys_dict_data row_pk=723
  2026-12-02 17:30:23.782951200  sys_dict_data row_pk=722
  …（连续 49 条，同一秒内）
```

三个面给出三个答案。只有审计是对的，因为它**另有一次独立写入**
（`audit_delete` 与软删同 `txn`，但写的是另一张表）。

**证据 C：新建 → 删除 → 直查库，`update_time` 一个字节都没动**

```text
POST   /system/post {postCode:"b456probe"} → 200
直查: post_id=1108, create_time=22:39:20.83, update_time=22:39:20.83
DELETE /system/post/1108 → 200
直查: post_id=1108, del_flag='2', post_code='b456probe_deleted_1108',
      create_time=22:39:20.83, update_time=22:39:20.83   ← 仍是创建时刻
```

**证据 D：误删面量化（本轮最危险的一条）**

```python
# 若开启 auto_purge(30 天)，当前库会怎样
sys_menu         软删=  6  判为过期=  6
sys_dict_data    软删= 49  判为过期= 46
report_dashboard 软删=  1  判为过期=  1
合计会被物理删除: 53 / 53            ← 100%
```

即：**上一秒刚删的行，在下一轮清理里就会被物理删除**，回收站承诺的保留期完全失效。

### 1.3 为什么是缺陷不是口味

三个必须同源的判断面（列表 / 清理 / 审计）给出三个不同答案，其中两个面向用户做出了
**不可逆**的承诺（"留 30 天"与"显示何时删除"）。而三条链路里只有审计那条是真实事实。

更关键的是：**回退 `create_time` 不是"不完全准"，而是"结构上掩盖真信号"**。
`update_time IS NULL` 本该是"这条软删行没有删除时刻"的警报，被 `create_time` 一顶
就永远看不见了——而它恰恰是"写入侧从没写过"的唯一症状。

### 1.4 为什么 b434 当初会写这个回退

b434 的注释写得很清楚：

> `COALESCE(update_time, create_time)`：软删一定写 `update_time`；经迁移/手工改库留下的
> 历史软删行可能只有 `create_time`。

**前提（"软删一定写 update_time"）从未成立**，而 b434 没有验证它——它验证的是
"两列都为空会不会误删"（写了 `auto_purge_skips_rows_without_any_time`）。
这是一个典型的**只测了防御性分支、没测主路径**：主路径恒走 `create_time` 分支，
而那条分支的正确性从未被问过。

---

## 2. 修法

### 2.1 写侧：新增 `common::soft_delete_time` 单一写入物

```rust
pub fn deleted_at_expr() -> SimpleExpr {
    Expr::value(Some(crate::common::datetime::now_naive()))
}
```

**为什么单独建模块而不是各处 `now_naive()`**：
- 25 处调用点各写 `Set(Some(now_naive()))` 会有 25 个"记得写吗"的机会；
- 收成一个函数后，`every_soft_delete_write_stamps_update_time` 只需判"这条链有没有
  调用它"，而不用判"调的是不是 `now_naive`"（后者是 25 份判据）；
- 模块文档记录了**为什么必须写**（否则下一位维护者会认为这是可选的）。

25 处仓储软删链统一补：

```rust
.col_expr(
    Column::UpdateTime,
    crate::common::soft_delete_time::deleted_at_expr(),
)
```

另外 6 处 `ActiveModel` 路径（角色×2 / 部门 / 菜单 / 数据规则 / 用户×2）补
`am.update_time = Set(Some(crate::common::datetime::now_naive()))`。

### 2.2 读侧：`DELETED_AT_EXPR` 收窄为 `update_time`

```rust
// 改前
pub const DELETED_AT_EXPR: &str = "COALESCE(update_time, create_time)";
// 改后
pub const DELETED_AT_EXPR: &str = "update_time";
```

收窄后的语义：

| 行状态 | 表达式值 | 列表显示 | 自动清理 |
|---|---|---|---|
| 新删除（写侧已修） | 真实删除时刻 | 正常时间 | 按保留期判定 |
| 存量（已回填） | 真实删除时刻（来自审计） | 正常时间 | 按保留期判定 |
| 存量（无审计留痕） | NULL | **"未知（历史数据无删除时刻）"** | **永不删除** |

第三行是有意的取舍：宁可留僵尸行（可手动彻底删除），不可误删。这与 b434 的
"两列都空 ⇒ 永不删"同向，只是把"缺时刻"的判定从"两列皆空"收紧到"`update_time` 为空"。

### 2.3 列表排序：原实现两处实参相同

```rust
// 改前
binder.push(&format!(" ORDER BY {0} DESC, {1} DESC", meta.pk, meta.pk));
//                                      ^^^^^^^^    ^^^^^^^^  同一列
```

第一排序键与并列兜底键是**同一列**，第二项完全无效 ⇒ 实际是"按主键排"。
主键与删除先后无关，使用者按"最近删的"找东西时看到的是插入顺序。

改后：

```rust
" ORDER BY (CASE WHEN update_time IS NULL THEN 1 ELSE 0 END) ASC, update_time DESC, {pk} DESC"
```

`CASE WHEN … IS NULL` 是为了**不押注方言**：PG/SQLite 的 `ORDER BY col DESC` 把 NULL
排在前，MySQL 排在后。需要的不变量只有两条（有时刻的按时间倒序在前、无时刻的在后且稳定）。

### 2.4 存量：迁移 + 启动兜底从审计表回填

`m20261203_000002_soft_delete_time_backfill`（23 张表，与 `RECYCLE_TABLES ∪ PURGE_ONLY`
逐条同集合）：

```sql
UPDATE {table} SET update_time = (
    SELECT MAX(a.operated_at) FROM sys_audit_change a
    WHERE a.table_name = '{table}' AND a.action = 'DELETE'
      AND a.row_pk = CAST({table}.{pk} AS VARCHAR(64)))
WHERE {table}.update_time IS NULL AND {table}.del_flag <> '0'
  AND EXISTS (…同一条件…)
```

四条不显然的口径：

- **取 `MAX(operated_at)` 而不是首次**：`删除 → 恢复 → 再删除` 时，取首次会让保留期
  提前耗尽（第二次删除的保留期从第一次算起）；
- **必须有 `EXISTS`**：没有它时子查询命中 0 行会返回 NULL，`UPDATE ... SET x = NULL`
  等于把所有无时刻行"写一遍 NULL"——影响行数虚高，日志会误报"回填了 N 行"；
- **必须带 `del_flag <> '0'`**：在用行的 `update_time` 是它的**编辑时刻**，改写会破坏
  编辑语义；
- **相关子查询而非 `UPDATE ... FROM`**：SQLite 3.33+ 才支持 `FROM`，MySQL 用 `JOIN`
  ——三方言唯一的共同写法就是相关子查询。

真机效果（启动日志）：

```text
INFO stepby_axum::initialize::schema: 启动兜底：已从审计表回填软删行的删除时刻（recovered deleted_at） fixed=47
```

`sys_dict_data` 47 条缺口全补齐（缺口 0）；`sys_menu` 6 条是种子行、从无 DELETE 动作
⇒ 保持 NULL，按设计不参与自动清理。

### 2.5 前端：`deletedAt = null` 必须说"未知"而不是画破折号

破折号在别的页面上含义是"这个字段没有"，而这里它是一个**真事实**：该行的删除时刻从未
被记录。改后显示「未知（历史数据无删除时刻）」并带 tooltip 解释它不参与自动清理——
使用者据此判断"要不要手动彻底删除"。

---

## 3. 判据

### 3.1 写侧形状锁（机械扫全仓）

`every_soft_delete_write_stamps_update_time`：

- 采集面：`src/repository` + `src/service` 全部 `.rs` 的生产段（按 `#[cfg(test)]\nmod tests` 截断，
  **不用** `src.find("#[cfg(test)]")`——item 级 `#[cfg(test)]` 会把其后生产码全切掉，b368 教训）；
- 判据：扫 `update_many()` 到 `.exec(` 的语句块，块内有非 `'0'` 的 `DelFlag` 写入却无
  `UpdateTime` ⇒ 判红；
- **采集面自检**：≥50 文件 / ≥20 条软删链，否则报"采集面塌陷"（不是"没有软删点"）。

这条锁在本轮**抓到了我自己漏改的一处**：`sys_menu_service` 里删菜单时级联软删
`sys_tenant_menu`（`PURGE_ONLY` 表）——它同样需要删除时刻，否则那批行永远清不掉。

### 3.2 读侧双向判据

`deleted_at_never_falls_back_to_create_time`：

- 正向：`DELETED_AT_EXPR == "update_time"` 且不含 `create_time`；
- **反向控制组**（这条才是价值所在）：在真机 SQL 上插两条软删行——
  94601（`create_time=2020`、`update_time=NULL`）与 94602（`update_time=2020`），
  cutoff = 30 天前：
  - 94602 必须被清掉（保留期不能形同虚设）；
  - 94601 **必须留着**——若它被清掉，说明读侧又回退了 `create_time`。

只做正向断言时，"判定恒回退"也能让判据变绿（`create_time` 值恰好都早于 cutoff）。

### 3.3 排序判据

`list_orders_by_deleted_at_desc_with_null_last`：三条行，**主键最小的最新删**——
按主键排会是 `[94703, 94702, 94701]`，正确排序是 `[94701, 94702, 94703]`。
两个序列完全不同，判据无法被"碰巧"满足。

### 3.4 双侧对账

`backfill_face_covers_every_recycle_table`：`BACKFILL_TABLES`（migration crate）
与 `RECYCLE_TABLES ∪ PURGE_ONLY`（app crate）**双向同集合**。

两侧刻意各存一份（migration 不能依赖 app crate，会成环），代价是"两边会漂"——
新增一张可回收表却忘了加进回填面，那张表的存量行永远没有删除时刻，而**没有任何报错**。

### 3.5 变异验证（5 处全部被判据抓到）

`stepby-axum/scripts/verify_b456_mutations.py`：

| 变异 | 期望变红的判据 | 结果 |
|---|---|---|
| M1 读侧改回 `COALESCE(update_time, create_time)` | `deleted_at_never_falls_back_to_create_time` | ✅ 红 |
| M2 `sys_post` 软删链去掉 `UpdateTime` | `every_soft_delete_write_stamps_update_time` | ✅ 红 |
| M3 列表改回按主键排 | `list_orders_by_deleted_at_desc_with_null_last` | ✅ 红 |
| M4 回填面删掉 `sys_post` | `backfill_face_covers_every_recycle_table` | ✅ 红 |
| M5 `restore` 把 `update_time` 当字符串绑 | `time_columns_are_bound_as_datetime_not_text` | ✅ 红 |

`stepby-axum/scripts/verify_b456_mutations.py` 执行。还原用**精确反向替换 + `os.utime`**（严禁 `git checkout --`，也避免 `mv` 带回旧 mtime
让 cargo 复用变异产物造成假红）。

**变异脚本自身的一个坑（本轮实测）**：首版用 `Path.read_text()` / `write_text()` 改文件，
而它们默认 `newline=None` —— 读时把 `
` 规范成 `
`、写时按平台默认换行落盘，
于是在 Windows 上**把 LF 源码写成了 CRLF**。后果不是"style 不符"：`eolcheck` 报 R1
（工作树是 CRLF，而 blob 仍是 LF ⇒ `git status` 一字不显，只有 `eolcheck` 看得见），
且跨行 `contains` 断言与 rust-embed 嵌入的模板会随平台给出不同结论。
改成**按字节读写**（`read_bytes` / `write_bytes`）后完全绕开规范化，并在还原后加一条
`assert p.read_bytes() == raw` 自证——变异脚本"改坏文件"与"判据没牙"同样危险。

### 3.6 真机端到端（16 项）

`stepby-axum/scripts/verify_b456_soft_delete_time.py`：

| 组 | 判据 |
|---|---|
| A（7 项） | 新建→删除→直查库：`update_time` 非空、**晚于** `create_time`、≈本次删除动作 |
| B（4 项） | 回收站 `deletedAt` == 库里的 `update_time`，且**不等于** `create_time` |
| C（1 项） | 有删除时刻的行按时间倒序 |
| D（1 项） | 刚删的行不被判过期（retention=30 天） |
| E（1 项） | 有审计留痕的存量软删行均已回填 |

另跑了多表探针（部门 / 岗位 / 角色三条不同 handler→service→repository 路径）：

```text
OK   department: del_flag='2' create=23:39:28.573 update=23:39:30.828
OK   post:       del_flag='2' create=23:39:30.906 update=23:39:33.146
OK   role:       del_flag='2' create=23:39:33.186 update=23:39:35.437
```

---

## 3.7 顺带发现：`restore` 把 `update_time` 绑成字符串（只在 PG 上炸）

修写侧时回码看 `restore` 的时间写入，发现它和软删侧**不同源不同精度**：

```rust
// 改前
let now = now_naive().format("%Y-%m-%d %H:%M:%S").to_string();
let now_ph = upd.bind_str(&now);   // ← 把时间当字符串绑
```

两个问题：

1. **精度被砍到秒**：软删侧写微秒（`2026-12-03 00:13:19.011285100`），恢复侧写秒
   （`2026-12-03 00:13:21`）。两者混进同一列后，`ORDER BY update_time DESC` 在同一秒内
   失去区分度（只能靠主键兜底）。
2. **绑成字符串**：`Binder::bind_datetime` 的文档写着

   > 必须绑 `NaiveDateTime` 而不是格式化字符串：SQLite/MySQL 能比字符串，但 Postgres 的
   > `timestamp` 与 `text` 之间没有隐式转换，格式化后会直接类型错误——而本仓的清理器
   > 只在 PG 部署上会 500（"只在某种后端炸"的经典形状）。

   也就是说：**SQLite 上恒绿、PG 上一恢复就 500**。这是本仓反复出现的同一形态，
   b434 刚为 `< cutoff` 那一处修过同款（`Binder::bind_datetime` 就是那时引入的），
   而 `restore` 这条路径漏了。

修法与判据：

- 改成 `let now = now_naive();` + `bind_datetime(now)`；
- 新增形状锁 `time_columns_are_bound_as_datetime_not_text`：本文件生产段不得出现
  `bind_str(&now)` / `bind_str(now)` / `bind_str(... %Y-%m-%d %H:%M:%S ...)`；
  自带"`bind_datetime` 调用点 ≥2（候选查询 + 恢复）"的采集面自检与反向夹具。

**为什么这条值得单独写**：它不是本轮立案的缺陷，而是在修 A 的路上撞见 B。
按本仓"有缺陷必立项"的铁律，撞见就必须修——尤其它的形态（只在非默认后端炸）
意味着它不会被任何本机测试发现，只能靠判据。

## 4. 顺带修正的文档不同步

`AGENTS.md` 第 16 条与 `deploy/README.md` 的 `[recycle]` 段都写着
`COALESCE(update_time, create_time)`——**落地后未同步**，属本仓"文档说一套代码做一套"
的同一族。两处已改为 `update_time` 并附 b456 的理由。

`CHANGELOG.md` 的 b434 历史条目**有意不改**：那是历史记录，改了等于篡改。
b456 条目里明确写出"修正 b434 的口径"。

---

## 5. 本轮的一个判据假绿（如实记录）

`verify_b456_soft_delete_time.py` 首版 B4 判据要求
`|shown - create_time| > 1s`，但接口返回的 `deletedAt` 精度是**秒**（`%Y-%m-%dT%H:%M:%SZ`），
而探针只隔 1.2 秒删除 ⇒ 截断到秒后差不足 1 秒，**产品是对的、判据误报**。
改为间隔 3 秒 + 容差 1.5 秒。

这类"判据自身精度不足"与"产品缺陷"同形（都是红），必须回码区分而不是改产品去迎合判据。

---

## 6. 落地清单

| 项 | 文件 |
|---|---|
| 新模块 | `src/common/soft_delete_time.rs`（含 4 测试） |
| 仓储软删链（25 处） | `repository/{sys_dept,sys_dict_data×5,sys_dict_type×3,sys_job×3,sys_menu,sys_post×3,sys_report×2,sys_report_sub×3,sys_role,sys_user,sys_web_hook×2}.rs` |
| ActiveModel 软删（7 处） | `service/{sys_role×2,sys_dept,sys_menu,data_rule,sys_user×2}.rs` |
| 级联软删补漏（1 处） | `service/sys_menu_service.rs`（`sys_tenant_menu`） |
| 读侧口径 | `service/recycle_service.rs`：`DELETED_AT_EXPR` + 列表排序 |
| 测试（5 条新增） | `recycle_service::tests::{deleted_at_never_falls_back_to_create_time, list_orders_by_deleted_at_desc_with_null_last, every_soft_delete_write_stamps_update_time, backfill_face_covers_every_recycle_table, time_columns_are_bound_as_datetime_not_text}` |
| 迁移 | `migration/src/migrations/m20261203_000002_soft_delete_time_backfill.rs` |
| 启动兜底 | `initialize/schema.rs::ensure_soft_delete_time_backfilled` + `initialize/mod.rs` 串接 + `initialize/tests.rs` 双清单登记 |
| 前端 | `views/system/recycle/index.vue`（未知态）+ 两条 i18n 词条 |
| 脚本 | `stepby-axum/scripts/verify_b456_soft_delete_time.py`（真机 16 项）/ `stepby-axum/scripts/verify_b456_mutations.py`（变异 4 处） |
| 文档 | `AGENTS.md` 第 16 条 + `deploy/README.md` + 本台账 + `CHANGELOG.md` |

## 7. 挂账

无。

**一条已明确不做的**：软删时刻的**签名锚点制**（把"谁在什么时候删的"做成不可伪造的
锚点记录，而不是依赖 `update_time` 这一列可被 DBA 直接改）。它与 b455 §7 的签名锚点
是同一件工程，需要新表 + 迁移 + 全部写入点改造，属独立批次，不在变化面轮预算内。
当前已有审计表（`sys_audit_change` 的 DELETE 留痕）作为第二份独立记录，
任何只改 `update_time` 的篡改都会与审计时刻**对不上**——这是现阶段的可检测性来源。
