# 质量批次 b457（2026-12-03）：来源筛选的两套口径 + 重复索引

> 本轮三处缺陷：
> ① 前端两个控件（来源下拉 / 包含采样开关）互不知情 ⇒ 选 vital 永远空白；
> ② 统计接口不认 `source` ⇒ 选了来源后列表与分布图各说一套（b450 只修了一半）；
> ③ 4 组同表同列的重复索引（`if_not_exists()` 只查名字不查列）。

---

## 1. 立案

### 1.1 缺陷 ①：两个控件打架，界面显示「暂无数据」

真机取证（2026-12-03）：

```text
GET /monitor/frontendError/list?source=vital&excludeSource=vital   → total=0
直查库：sys_frontend_error 共 6920 行，**全部** source='vital'
```

页面默认 `excludeSource='vital'`（排除性能采样，因为 99.93% 是 Web Vitals），
而来源下拉框里**也有** `vital`。用户选中 `vital` 后请求变成两个参数同时存在，
两个谓词相与 ⇒ 恒空集 ⇒ 界面"暂无数据"，而数据明明有 6920 条。

**这不是"筛选生效了"**，而是两个控件打架且没人告诉用户。用户会得出的结论是
"这个来源没有数据"——而它恰恰是唯一有数据的来源。

### 1.2 缺陷 ②：统计不认 `source`（b450 只修了一半）

b450 修了"统计不认 `excludeSource`"（真机取证 `bySource=[{vital:6920}]` vs
`list total=0`），并留下一条接线锁 `statsWindow.test.ts`。但那条锁只查
`excludeSource` 是否被转发，**`source` 完全没进统计**：

```text
GET /monitor/frontendError/list?source=vue      → 只返回 vue 的异常
GET /monitor/frontendError/stats?days=7         → bySource 仍是全量分布
```

同一屏上「列表 3 条 vue 异常 / 分布图 5 个来源」互相打脸——与 b450 修的是
**同一族的另一半**。这正说明 b450 的检索键选窄了：它按"`excludeSource` 这个词"
检索，而不是按"来源维的全部参数"检索。

### 1.3 缺陷 ③：4 组重复索引

真机枚举 `sqlite_master`，按 `(表, 列清单)` 分组：

```text
sys_oper_log(oper_time)       idx_sys_oper_log_ot     + idx_sys_oper_log_oper_time
sys_logininfor(login_time)    idx_sys_logininfor_lt   + idx_sys_logininfor_login_time
flow_demo_doc(tenant_id)      idx_flow_doc_tenant     + idx_flow_demo_doc_tid
sys_audit_change(tenant_id)   idx_audit_change_tenant + idx_sys_audit_change_tid
```

**根因**：`Index::create().if_not_exists()` 检查的是**索引名**，不是**列**。
`m20260806_000001_add_log_time_indexes` 为"按时间倒序分页"补索引时写了
`if_not_exists().name("idx_sys_oper_log_oper_time")`——而 `m20250711_000001_init`
早就建过 `idx_sys_oper_log_ot ON sys_oper_log(oper_time)`。名字不同 ⇒
`if_not_exists` 无从感知 ⇒ 同一列上叠了第二棵 B 树。租户索引族（`_tid`）同理。

**为什么是缺陷不是"多一个索引而已"**：每棵索引都要在每次写入时维护 B 树。
`sys_oper_log` / `sys_logininfor` 是写最频繁的两张表（操作日志每请求一条、
登录日志每次登录/失败一条）——多一棵时间索引就是每次写多一次随机 IO + 页分裂。
更隐蔽的是**优化器可能选错**：两个等价索引并存时，不同统计信息下选择的执行计划
可能不同，于是"同一句 SQL 在两台机器上快慢差一倍"。

---

## 2. 修法

### 2.1 来源维收敛为单一裁决点 `SourceScope`

```rust
pub struct SourceScope {
    pub include: Option<String>,      // 命中这个来源
    pub exclude: Option<Vec<String>>, // 排除这些（include 有值时恒为 None）
}

impl SourceScope {
    pub fn resolve(source: Option<&str>, exclude_source: Option<&str>) -> Self { … }
}
```

**定案：包含优先。** 显式选了某个来源就是在问"给我看这个来源"；排除列表是
"默认别烦我"的批量习惯。显式选择胜过默认习惯。

- `source` 有值 ⇒ 只按它过滤、**忽略** `exclude_source`（并记一次 debug，
  让"我明明开了排除却还有 vital"这种疑问有据可查）；
- `source` 为空 ⇒ 按 `exclude_source` 排除（原有行为不变）。

**为什么收成一个类型而不是两个 `Option` 参数**：`resolve` 是唯一构造入口，
列表（`get_page`）与统计（`get_stats`）都调它 ⇒ 两个面**结构上**不可能再各写
一套。判据 `list_and_stats_share_one_source_scope` 从源码钉住"恰好两处调用"。

### 2.2 统计跟随 `source`

`FrontendErrorStatsQuery` 加 `source` 字段；`get_stats` 签名加第三参；
仓储 `stats_by_source` / `stats_daily_errors` / `build_daily_sql` 全部加
`include_source` 并按"包含优先"二选一。

**趋势线也必须跟随**：`bySource` 与 `daily` 是同一张卡片上的两条曲线，
只改一条就出现"分布只有 vital、趋势仍是全量"——那正是 b450 修过的
"两条曲线口径不同"的镜像。

### 2.3 前端三处联动

1. **选中 `vital` 时清掉 `excludeSource`**（`handleSourceChange`）——
   后端已兜底，但界面状态会自相矛盾：下拉里选着 `vital`、"包含采样"开关却显示为关。
2. **`includeVital` 的 getter 把"选了 vital"也算作包含**——否则用户在看着 vital
   数据时看到开关是"关"的，读不出原因。
3. **拨开关时清掉 `source`**——用户拨的是"包含采样"，语义上等于"别再按来源收窄"。

### 2.4 重复索引清理

迁移 `m20261204_000001_drop_duplicate_indexes` + 启动兜底
`ensure_no_duplicate_indexes`，删**后建**的那一个（保留 init 里的短名）。

口径必须能一句话说清：现存部署可能已有依赖短名的执行计划/监控，而长名是后来
加的、只在这几个迁移里出现过。**不按"名字更好看"选择**——删除不可逆。

**这里犯过一个错，被既有判据当场抓出**：首版写了两件事都不对——

1. **按错误文案判幂等**（`msg.contains("no such index")` 等）。这是
   `integration_tests::ddl_dialect_discipline` 的 **R-11** 判据在防的形态：
   PG 事务里首错即 aborted，吞掉一条失败会把同一事务剩下的语句一起废掉。
2. **另造了一份 `drop_index_if_exists`**，而本 crate **早就有**
   `drop_index_idempotent` + `drop_index_plan`（b155 项 3 收口的三方言唯一实现，
   连 `DropIndexPlan::Direct / ProbeThen` 的两支不对称性都有专门判据）。

判据当场报 `schema.rs:1687: 仍按错误文案判幂等（no such index）→ 请用 migration::ensure_index_ddl`。
处置：删掉自造的 47 行实现，改走既有的 `drop_index_idempotent`。

**教训（已写进 AGENTS）**：动手写"方言分派 + 幂等"这类**通用能力**前，
先在本仓 grep 一遍——本仓这类能力往往已有唯一实现 + 专属判据，
重复造的代价不只是几十行，而是**第二套方言分支**（它在 SQLite 上恒绿，
只在 MySQL/PG 上炸）。

### 2.5 租户谓词收敛（顺带）

发现 `repository/sys_oper_log.rs` 里同一租户谓词
（`Condition::any().add(TenantId.eq(t)).add(TargetTenantId.eq(t))`）
**内联了 10 处**，而文件里早就有 `tenant_scope_condition` / `apply_tenant_scope`
构造器（只被 2 处用）。

语义是「本条日志的**归属**或**目标**是本租户」——这个"或"是刻意的（跨租户操作的
日志两侧都该看见），但**没有任何东西保证**新增查询会记得写两列：漏掉
`TargetTenantId` 的那一份会让"我操作了 A 租户的数据"这类日志在 A 租户的审计页
看不见——而它照样返回数据，只是少了一批，看起来完全正常。

全部收敛 + 形状锁 `tenant_predicate_has_a_single_construction_point`。

---

## 3. 判据

### 3.1 新增 5 条

| 判据 | 位置 | 断言 |
|---|---|---|
| `source_include_wins_over_exclude` | service 单测 | 纯函数 6 断言（冲突/反向/非法/大小写） |
| `list_and_stats_share_one_source_scope` | service 单测 | 源码里 `SourceScope::resolve` **恰好 2 处**；两个端点都不得直调 `normalize_exclude_sources` |
| `it_source_include_wins_over_exclude_on_real_queries` | 集成测试 | 真查询：冲突返回 4 条 / 只排除返 2 条 / 统计跟随 / 趋势跟随 / 反向多来源 |
| `tenant_predicate_has_a_single_construction_point` | repository 单测 | 机械扫全文件，除构造器外不得有内联两列谓词 |
| `no_duplicate_plain_indexes_after_migration` | initialize 测试 | 真实 schema 上按 `(表,列)` 分组，不得有重复普通索引 |

### 3.2 变异验证（7 处，含 1 组组合变异）

`stepby-axum/scripts/verify_b457_mutations.py`

| 变异 | 期望红 | 说明 |
|---|---|---|
| M1 两个谓词相与（**组合变异**：service 透传 + repository 两条 if） | 集成测试 | 缺陷本体需要两处同时成立 |
| M2 统计不认 source | 集成测试 | b450 的那半个修 |
| M3 趋势线不认 source | 集成测试 | 只剩分布跟随 |
| M4 统计不按来源收窄 | 集成测试 | 与列表各写一套 |
| M5 冲突裁决恒返回空 include | 纯函数 | 对照组 |
| M6 插回内联租户谓词（**插入式变异**） | 形状锁 | 测"新增的内联" |

**最终结果：6 处变异全红，且工作树逐字节复原**（脚本自证，EXIT=0）。

**三处判据工程教训（本轮实测）**：

1. **判据必须选对测量对象**：首版把 M1/M2 配给纯函数测试
   （`source_include_wins_over_exclude`），结果 3 处变异全绿——那不是判据没牙，
   而是**变异改的是仓储/SQL 层，纯函数对它完全无感**。改成集成测试后立刻红。
2. **单点变异测不到结构性缺陷**：缺陷本体是"两个谓词相与"，它需要
   ① 服务层不裁决 + ② 仓储两条谓词都拼进 SQL。只改一处**不改变任何行为**
   （服务层已把 exclude 清成 None），于是"绿"是**变异没还原出缺陷**而不是判据无效。
   为此脚本加了 `PAIRS`（组合变异）类型。
3. **变异脚本会留下残留**：首版 `mutate_and_run` 每次 `write_bytes` 前重新读
   `raw`，同一文件被改两次时，`finally` 按"最后一次 raw"还原会把第一次的变异
   留下来。实测后果：`get_stats` 里的 `SourceScope::resolve(source, …)` 变成手写
   结构 ⇒ `source` 参数"未使用" ⇒ 编译出 `unused_variables` 警告，而**所有功能
   断言照常通过**。修法：进入时对每个文件拍一次快照；并在 `main()` 末尾加
   "跑完后所有被改文件必须与跑前逐字节相同"的自证（不一致返回 2）。
4. **插入式变异不能用 `replace`**：M6 原本是"在 `stats_summary` 函数体内插入一段
   内联谓词"，而 `old` 片段在文件里多处命中 ⇒ `replace` 替换了所有出现处、
   `finally` 回滚不彻底 ⇒ 自证当场报"跑完后与跑前不一致"。改成**追加**到生产段
   末尾（纯增，还原 = 写回快照，边界绝对清晰）。这条正是自证机制抓到并驱动修正的——
   `cargo build` 干净、6 条判据全绿，只有"逐字节比对"看得见残留。

### 3.3 真机端到端（8 项）

`stepby-axum/scripts/verify_b457_source_scope.py`：

```text
A1 冲突参数不再返回空集        source=vital&excludeSource=vital ⇒ total=6920（改造前 0）
A2 冲突 total 与「只看 vital」一致    both=6920 vs only_vital=6920
B1 只给 excludeSource 时仍排除采样    excludeSource=vital ⇒ 0
C1 统计带 source 时只有一个来源       bySource=[{vital:6920}]
C2 统计计数与列表同口径              stats=6920 vs list=6920
D1 统计侧冲突也按包含优先
E1 不带 source 时统计仍是全量分布（C 不是恒真）
E2 排除 vital 后分布里不得出现 vital
```

**E1/E2 需要多来源数据才有意义**：首次运行时库里只有 `vital` 一种来源，
C1 在该数据上无法证伪（脚本显式打印这个局限）。通过真实上报接口
（`POST /monitor/frontendError/report`）造了 vue / api / resource 三条后重跑，
E2 才真正生效（`bySource=['vue','resource','api']`，不含 vital）。

### 3.4 索引清理的真机验证

```text
清理前：4 组重复（8 个索引）
启动后：idx_sys_oper_log_oper_time / idx_sys_logininfor_login_time
        idx_flow_demo_doc_tid / idx_sys_audit_change_tid  → 全部已删除
保留：  idx_sys_oper_log_ot / idx_sys_logininfor_lt
        idx_flow_doc_tenant / idx_audit_change_tenant     → 全部存在
复扫：  全库 130 个普通索引，0 组重复
```

---

## 4. 落地清单

| 项 | 文件 |
|---|---|
| 来源裁决类型 | `src/service/sys_frontend_error_service.rs`：`SourceScope` + `normalize_source` |
| 列表 / 统计接裁决 | 同上：`get_page` / `get_stats` |
| 仓储谓词 | `src/repository/sys_frontend_error.rs`：`find_page_filtered` / `stats_by_source` / `stats_daily_errors` / `build_daily_sql` |
| handler | `src/handler/sys_frontend_error_handler.rs`：`FrontendErrorStatsQuery.source` |
| 前端联动 | `src/views/monitor/frontendError/index.vue`：`handleSourceChange` / `includeVital` getter / 统计转发 `source` |
| 前端类型 | `src/api/monitor/frontendError.ts` + `src/types/api/monitor/frontendError.ts` |
| 前端判据 | `src/views/monitor/frontendError/statsWindow.test.ts`（+3 条变异） |
| 租户谓词收敛 | `src/repository/sys_oper_log.rs`：10 处内联 → 构造器 |
| 索引清理迁移 | `migration/src/migrations/m20261204_000001_drop_duplicate_indexes.rs` |
| 启动兜底 | `initialize/schema.rs::ensure_no_duplicate_indexes` + `initialize/mod.rs` + `initialize/tests.rs` 双清单 |
| 防复发判据 | `initialize/tests.rs::b457_duplicate_index_tests` |
| 脚本 | `stepby-axum/scripts/verify_b457_source_scope.py` / `verify_b457_mutations.py` |

## 5. 挂账

无。

**一条已明确不做的**：给 `sys_frontend_error` 的 `source` 加枚举约束（DB 层 CHECK）。
现状是服务端 `ALLOWED_SOURCES` 白名单 + 上报侧归一化，DB 层不约束——因为这张表
是"异常 + 性能埋点"统一表，来源族会随前端埋点演进（新增 `web-vitals-v2` 之类），
DB 约束会让每次新增来源都要迁移。当前的两层（上报归一化 + 查询白名单）已足够。
