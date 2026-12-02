# 质量批次 b450（2026-12-03）：统计口径分裂 + 写入列宽契约 + 迁移链断裂

> 触发：福哥「扫描全部代码，分析还有什么方法提升质量/可靠性/体验」。
> b449 是「全站 UX 系统性排查」（真机巡检 61 页，界面稳定性 0 问题）。
> b450 换了个证伪方向：**不靠界面看，靠"同一份事实的两处副本是否一致"**。

## 0. 本轮方法论：三条可证伪的检索刀口

界面巡检（b449）证明不了"数据面一致"。本轮改用三类**结构性**刀口：

| 刀口 | 问法 | 为什么它可证伪 |
|---|---|---|
| A. 同一屏两个数 | 同一页面上两个数字，是否来自同一份筛选/窗口？ | 拿真实 API 打两次，两数不等即证伪 |
| B. 写入侧 ↔ 列宽 | 落库的字符串有没有长度上限？上限与 DDL 声明是否相等？ | `PRAGMA table_info` 的声明宽度是权威，超一行即证伪 |
| C. 双入口幂等 | 同一件事有"启动兜底"与"迁移"两个入口时，两边都写守卫了吗？ | 在真实库上跑一次迁移，报 duplicate 即证伪 |

三类都**不依赖主观判断**，且都能在真实库/真实请求上取到硬证据。

## 1. 缺陷 1：前端错误页「来源分布」与列表口径分裂（刀口 A）

### 立案（真机取证）

```
GET /monitor/frontendError/stats?days=7
→ {"bySource":[{"source":"vital","count":6920}], "daily":[7 天全 0]}

GET /monitor/frontendError/list?excludeSource=vital
→ {"total":0}
```

**同一张卡片上**：上面「来源分布」显示 `vital` 占 6920，下面列表 0 条。

### 根因（两处，都在同一个函数签名上）

`FrontendErrorQueryDto` 早有 `exclude_source` 字段，前端页面也默认传 `vital`
（`queryParams.excludeSource = 'vital'`），但**统计端点的 DTO 里没有这个字段**：

* `repo.stats_by_source(begin, end, tenant_scope)` —— 不接收排除集合
* `repo.stats_daily_errors(begin, end, tenant_scope)` —— 不接收排除集合

于是列表排除了采样、统计没排除。**参数在一个端点上有、在另一个端点上没有**，
是"同一份事实两处副本"最典型的漏点。

### 顺带挖出的第二个缺陷（同一函数体内）

`stats_daily_errors` 的 SQL 写死 `AND level='error'`。而 `vital` 采样全部以
`level='info'` 落库（真机：6920 行**全部** `level='info'`）⇒ **趋势线恒为 0**。
卡片标题是「每日异常趋势」，看图的人会得出"7 天没有任何前端异常"的结论。

采样本该由 `exclude_source` 排除，不该靠一条顺手把 `info` 级真实告警也丢掉的
`level` 谓词来"顺带"实现。两者语义完全不同：前者是"这类数据不属于本视图"，
后者是"这个严重度不算异常"。

### 修法

1. `stats_by_source` / `stats_daily_errors` 都加 `exclude_source: Option<&[String]>`；
2. 每日 SQL 的构造抽成纯函数 `build_daily_sql(...)`（可单测、无 IO），
   删除 `level='error'`，改为 `source NOT IN (...)`；
3. `get_stats` 里 `normalize_exclude_sources` **只归一化一次**，两个子查询共用
   （各归一一次会出现"分布排了、趋势没排"）；
4. 前端 `getFrontendErrorStats` 补 `excludeSource` 字段并原样转发；
5. 前端「包含性能采样」开关走 `handleQuery`，而它只刷列表 ⇒ 新增 `handleQueryAll`
   统一刷列表+统计，模板 5 处筛选触发点全部改绑。

### 真机验证（12 项，全绿）

```
stats 排vital: bySource合计=0    daily合计=0    sources=[]
stats 含vital: bySource合计=6920 daily合计=6920 sources=['vital']
list  排vital total=0 / 含vital total=6920
OK  bySource 合计 == list.total（排 vital）      0 vs 0
OK  daily    合计 == list.total（排 vital）      0 vs 0
OK  bySource 合计 == list.total（含 vital）   6920 vs 6920
OK  daily 含 vital 时不得恒 0                daily=6920
```

## 2. 缺陷 2：审计 `oper_url` 写入无长度上限（刀口 B）

### 立案（`db_state_audit.py` CRIT）

```
CRIT sys_oper_log.oper_url: 2 行长度超声明列宽 255
```

取样：

| 值 | 长度 |
|---|---|
| `/system/post/1,2,3,…`（批量删除） | **2700** |
| `/system/user/1,1,1,…` | **1212** |

### 为什么这是缺陷而不是"数据怪癖"

`oper_url` 列是 `varchar(255)`。SQLite 只把 varchar 当类型亲和性，超长照样写入
⇒ **本仓默认部署完全看不见**。换 MySQL 抛 1406、PG 抛 22001，而失败点在
"业务已执行完、只差记一笔审计"之后 ⇒ **操作成功但审计链静默丢条目**。

对照同文件其余两个审计字段：`oper_param` 与 `json_result` 都经 `safe_truncate`
（`MAX_LOG_FIELD_LEN`），**唯独 `oper_url` 只做了脱敏、没做截断**——
同文件既有一致做法又有一处例外，必是漏点。

### 修法（单一构造点，一次覆盖全部调用方）

`sanitize_oper_url` 是全仓唯一的 oper_url 构造出口（已有形状锁
`oper_url_from_path_and_query_is_sanitized` 盯着 `oper_log.rs` 与 `permission.rs`
两个副本）。在它内部收尾截断：

* 新增 `OPER_URL_MAX_CHARS = 255`（与迁移 `string_len(255)` 同源，由测试直读迁移源码钉住）；
* 新增 `truncate_with_marker`：截到 `MAX-1` 再补 `…`——**截断必须可见**，
  否则"原文就这么长"与"被截了"逐字节同形；
* 不改下游语义：截断只发生在尾部，`starts_with("/system/post")` 一类前缀判定完好。

### 存量归一（新迁移 `m20261203_000001_oper_url_truncate`）

代码修了只保证"新写入合规"，库里的 2 行脏数据仍在 ⇒ CRIT 会一直红，
而"永远红的判据"等于没有判据。迁移按与写入侧**同一条规则**归一：
`substr(oper_url, 1, 254) || '…' WHERE length(oper_url) > 255`（幂等）。

### 真机验证

```
路径原长 = 619 字符（列宽 255）
batch delete status: 200
最新操作日志 len=255 tail='4,…'
OK  oper_url 长度 <= 255
OK  夹具确实触发了截断（原长 619）
OK  oper_url 带截断标记 …
OK  库内无超宽 oper_url（0 行）
db_state_audit: CRIT 0 / WARN 1 / INFO 5
```

## 3. 缺陷 3：迁移链卡死（刀口 C）

### 立案（执行迁移时暴露）

```
[migration] 迁移失败：卡在 m20261126_000002_oper_log_user_agent
错误: duplicate column name: user_agent
```

### 根因：两个入口只有一边写了守卫

`sys_oper_log.user_agent` 这件事有**两个入口**：

| 入口 | 服务对象 | 幂等守卫 |
|---|---|---|
| `initialize::schema::ensure_oper_log_user_agent_column` | 存量库（启动不跑 Migrator） | **有**（先查列） |
| `m20261126_000002_oper_log_user_agent` | 全新建库 | **无**（裸 `ADD COLUMN`） |

存量库启动时兜底先加了列，之后任何一次 `cargo run -p migration` 都会撞
duplicate ⇒ **迁移链从这条起永久卡死**，其后的 7 条（含本轮要用的
`oper_url_truncate`）永远跑不到。

这不是"某台机器状态脏"：只要"兜底 + 迁移"两条路都存在且顺序不受控，
**结构性必然复现**。同仓 `m20260928_000002_frontend_error_device_type` 早就
用的是 `manager.has_column(...)` 先判，本迁移是唯一漏掉的一处。

### 修法 + 结果

补 `manager.has_column("sys_oper_log", "user_agent")` 守卫。修复后：

```
[migration][skip] m20261126_000002: sys_oper_log.user_agent 已存在，跳过
迁移完成（实进 7 条）：待执行 0
```

## 4. 判据工程：两条自我修正

本轮写判据时**两次被自己的判据骗**，都记下来。

### 4.1 变异 C 没被抓 ⇒ 判据只测了"包含"没测"顺序"

给 `build_daily_sql` 加了 6 条 SQL 形状锁。变异 C 把租户谓词**挪到**来源谓词
前面（占位符编号与绑定值错位，SQLite 上会把租户 id 绑到 source）——

**3 条锁全绿**。因为判据只查 `sql.contains("? = tenant_id")` 与 `values.len()`，
两者都与子句顺序无关。

修法：加 `src_at < tid_at` 的**下标比较**，并补一条反向控制组
（自己造出"租户在前"的形态，证明这条顺序断言不是恒真）。

→ 教训：**"元素都在" ≠ "顺序对"**。凡是有占位符/编号的拼接，
必须钉位置而不能只钉存在。

### 4.2 变异被"前缀包含"骗 ⇒ 用词边界而不是 `includes`

前端接线锁里判 `text.includes('excludeSource')`，变异成 `excludeSourceX`
仍然为真 ⇒ 锁恒真。改成 `/\bexcludeSource\b/`。

→ 与本仓 b447「判据自身是误报源」同款，第二次踩，已写进 MEMORY。

## 5. 同类横向检索（四维，强制）

| 维度 | 检索键 | 命中 | 判定 |
|---|---|---|---|
| 同一判据 | `level='error'` / `Level.eq("error")` | 全仓 3 处，全在注释与测试里 | 生产代码**仅此一处**，已修 |
| 同一入口 | `exclude_source` 的消费方 | `list`（有）/ `stats`（缺） | **同缺陷已修**；`stats` 的两条子查询都补上 |
| 同一渲染分支 | 「列表 + 统计同屏」的页面 | `frontendError` / `observability` / `workbench` | `observability` 的 `refreshAll` 本就同时刷 5 条链，**不同缺陷**；`workbench` 同理 |
| 共享工具全部调用方 | `sanitize_oper_url` | `oper_log.rs` / `permission.rs` | 截断在函数内 ⇒ **两个调用方同时受益**，无需各改 |
| 共享工具全部调用方 | `stats_by_source` / `stats_daily_errors` | 各 1 个 service 调用点 + 集成测试 3 处 | 全部同步传参，编译期强制（签名变更） |
| 同类幂等缺口 | 迁移里的裸 `ADD COLUMN` | 全仓扫 `has_column` vs `ADD COLUMN` | 仅 `m20261126_000002` 一处缺守卫，已修 |
| 同类列宽违约 | `PRAGMA table_info` 全表扫 | 71 表 | 仅 `oper_url`（已修）/ `json_result`（b349 已知存量，审计留痕不改写） |

## 6. 判据与变异（全部当场红）

| # | 判据 | 变异 | 结果 |
|---|---|---|---|
| 1 | `daily_sql_has_no_hardcoded_level_predicate` | 把 `AND level='error'` 加回 | **红**（1 失败） |
| 2 | `daily_sql_includes_exclude_source_predicate` 等 3 条 | 删掉整段排除谓词 | **红**（3 失败） |
| 3 | `daily_sql_tenant_placeholder_follows_exclude_placeholders` | 子句顺序对调 | **首版绿 → 补下标判据后红** |
| 4 | `oper_url_is_length_capped_to_column_width` 等 | 去掉 `truncate_with_marker` | **红**（2 失败） |
| 5 | `statsWindow.test.ts` 三条新变异 | 丢 excludeSource / 退回裸 handleQuery / 空壳 | **红** |

新增用例：后端 **15 条**（`b450_stats_sql` 7 + `redact::tests::oper_url` 6 +
`initialize::schema::b450_oper_url_fallback` 2）、迁移 crate 4 条、前端 3 条。

### 6.1 判据自吞：第 4 次

给兜底写"不得内联 UPDATE"的反向对照时直接写了连续 SQL 字面量，而那条断言用
`include_str!("schema.rs")` 读的是**整篇文件**（含测试体自身）⇒ 判据恒红。
改 `format!("{} sys_oper_log SET oper_url", "UPDATE")` 拼接后源码里不存在那段连续
文本，判据只对生产函数体生效。

这是本仓第 4 次「判据自吞」（b446 迁移测试、b448 迁移 `{good}` 被当图标名、
b202 `include_str!` 扫自己）。**共同点：判据读的是"包含自己"的那份文本**。
以后凡是 `include_str!` + `contains`，第一件事是想清楚"这段文字会不会被自己读到"。

## 7. 附带修复：一条永真的门禁噪声

`scripts/recovery_gap.py` 报「代码级悬挂 1 处」：
`tests/e2e/color-probe-b445.mjs` 里 `import('/src/store/modules/dict.ts')`。

核后确认是**扫描器误报**：dev server 下 `/src/...` 能解析，文件真实存在。
但这条误报每轮都红 ⇒ 真正的悬挂会淹没在噪声里。

修法：改用与全站一致的 `@/store/modules/dict` 别名（Vite 认，扫描器不再当绝对路径）。
`recovery_gap` 转绿：代码级悬挂 **0**。

## 8. 终态

- 后端 lib 测试：**3108 passed / 0 failed / 1 ignored**（314.23s，`cargo test -j 4 --lib`）；
  `cargo fmt --all -- --check` 与 `cargo clippy -D warnings` 双绿（零警告）。
- 前端 **380 文件 / 3455 例全绿**（+3 例），`vue-tsc` 0 error，prettier 通过。
- 迁移链贯通：`cargo run -p migration` → `[skip] m20261126_000002` + **实进 7 条、待执行 0**。
- 真机 e2e **12 项全绿**（脚本已固化：`stepby-axum/scripts/verify_b450_stats_and_oper_url.py`）。
- `db_state_audit`：**CRIT 0**（原 1）；`recovery_gap --gate` 通过（代码级悬挂 0）；
  `eol_discipline` 三仓全绿；`doc_baseline_check --gate` 一致。
- `tenant-audit` R1 归零（`find_by_pks_conn` 经回码复核后按类 2 登记）。

## 8.1 两条既有形状锁本轮的真价值

这两条锁**都不是我为本轮新写的**，而是既有的结构约束；它们各自抓到了我一个真实的
编排遗漏。如实记录，说明"锁比人的记性好"：

| 锁 | 抓到的遗漏 | 后果（若不修） |
|---|---|---|
| `data_migrations_must_declare_a_startup_fallback` | 新数据迁移 `oper_url_truncate` 未登记启动兜底 | 存量库不跑 `Migrator::up` ⇒ 老部署**永远不执行**这条归一化，脏行永久留着 |
| `fallback_harness_covers_all_ensure_calls_in_run` | 新兜底未进 schema 等价性 harness | `run()` 新增了一个兜底，等价性总锁**看不见**它 ⇒ 将来"迁移与兜底漂移"再也测不出 |

第二条尤其值得记：我先前以为"补了兜底就完事"，是这条锁逼我把兜底**也纳入被检验的
编排序列**（`run_all_initialize_fallbacks`，保持 `run()` 原始顺序）。"加了代码"与
"加了代码且它进入检验面"是两件事。

## 9. 挂账

无。
