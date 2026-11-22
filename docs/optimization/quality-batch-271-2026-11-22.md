# 质量批次 b271 台账（2026-11-22，第 44 轮·变化面轮）— 同码图定义的解析优先级 + 配置搜索的生效视图 + 分档清理的原子性

> **起点**：b270 终态（根仓 `913065a` / stepby-axum `842758b` / stepby-vue `4bbef25`），
> 三仓 tracked 干净、无 stash、gitlink 逐字符一致、悬挂 20 枚无新增。
>
> **本轮性质**：第 44 个质量轮（变化面轮，距 b267 第 40 轮全量 4 轮）——只测变化面，
> 全量断面仍 b267。
>
> **选题**：沿"同一业务键在不同入口有几套口径"继续扫。三项都是**确定性功能缺陷**：
> ① 同 `flow_code` 的平台图与租户图并存时，`submit_graph` 用无排序的 `.one()` 取"已发布版"；
> ② 全局搜索的配置域只查本租户行，与配置列表的生效视图（本租户 + 平台下放）不一致；
> ③ 前端异常保留期的两档清理各自提交，第二条失败时第一条已落库却返回 Err。

## 0 裁决总览

| 来源 | 项 | 裁决 |
|---|---|---|
| 流程定义解析 | `submit_graph` 用 `tenant_id IN (0, tid)` + `.one()`（LIMIT 1，无 ORDER BY）取已发布版本 | **真缺陷（行为不确定）**：改为本租户优先、平台回落 |
| 全局搜索 | `search_config` 租户只查 `tenant_id = tid`，漏平台 `visible_to_tenant='1'`；同 key 可能两份 | **真缺陷（列表有、搜不到）**：对齐 `find_effective_all` 的两查询 + 同 key 覆盖 |
| 前端异常清理 | `clean_split_vital` 两条 DELETE 各自提交，第二条失败返回 Err 但第一条已落库 | **真缺陷（部分成功不可感知）**：同事务 + 触发器回滚测试 |

## 1 同 `flow_code` 的图定义：租户图覆盖平台图（后端 P1）

### 1.1 缺陷回码

`submit_graph`（`sys_flow_service.rs`）原先：

```rust
FlowDefinition::find()
  .filter(FlowCode.eq(code))
  .filter(IsLatest.eq("1")).filter(Status.eq("1")).filter(DelFlag.eq("0"))
  .filter(TenantId.is_in(vec![0, applicant_tid]))
  .one(&db)
```

`.one()` 生成 `LIMIT 1`，**没有 ORDER BY**。而 `flow_definition_service::add` 的 code 查重
只在 `tenant_id = operator_tid` 内（注释"同租户下唯一"），所以平台种子图 `demo_v2` 与租户
自建同 code 图**可以并存**。两行都满足条件时取哪条由数据库扫描顺序决定：

- 租户被静默绑到平台图 ⇒ 节点名/审批策略与租户配置不符；
- 平台租户误用租户图 ⇒ 平台种子流程行为被租户配置污染；
- 同一份代码在不同索引统计/不同数据库上结果可能不同（不可复现的"偶发"）。

### 1.2 落地

- 新增 `find_published_definition(flow_code, tenant_tid)`（`sys_flow_service.rs`）：先查
  `tenant_id = tenant_tid`，未命中且 `tenant_tid != 0` 再查 `tenant_id = 0`。
  **本租户图覆盖平台图**与 `sys_config` 生效视图同一语义；平台租户只查一次。
- `submit_graph` 改为调用该 helper；错误语义不变（都没有 ⇒ 404 `graph_not_published`）。
- 为什么不用 `order_by_desc(TenantId)`：租户 id 是自增值，"更大的 tid 优先"只是碰巧
  等价于"非平台优先"，语义靠数值大小表达；显式两查询把优先级写成了代码结构。

### 1.3 测试（`integration_tests/flow_def_precedence.rs`，2 例）

1. 同 code 平台图（节点名"平台审批"）+ 租户图（"租户审批"）并存 ⇒ 租户提交绑**租户图**；
   平台租户提交仍绑平台图（或只在审批人解析处失败，证明没串台）。
2. 只有平台图 ⇒ 租户提交回落**平台图**（防"永远优先租户"把平台图变成不可用）。

**变异实证**：把 `submit_graph` 换回 `IN (0, tid).one()` ⇒ 用例 1 红（实际绑到"平台审批"）；
还原后 2/2 绿。

## 2 全局搜索的配置域必须等于配置列表的生效视图（后端 P2）

### 2.1 缺陷回码

| 入口 | 租户可见面 |
|---|---|
| `GET /system/config/list` | `find_effective_page`：本租户行 + 平台 `visible_to_tenant='1'` 行，同 key 租户行覆盖平台行 |
| `GET /common/global-search` 的 config 域 | `search_config`：只 `tenant_id = tid` |

于是平台下放的配置（如 `sys.user.initPassword`）在列表里看得见、在搜索框里搜不到；
同 key 若平台行也 `visible_to_tenant='1'`，搜索还可能同时给出两份（平台行 + 租户行）。

### 2.2 落地

- `search_config` 对 `Some(tid)` 改为两次查询（本租户行 / 平台可见行），合并时按
  `config_key` 以租户行覆盖平台行，再排序截断到 `PER_DOMAIN_CAP`——与
  `find_effective_all` 的第 1/2/3 步同判据。
- `None`（平台操作者）保持"全量视图"，行为不变。
- 不做"给 SQL 加一个 OR 条件"的单查询：平台行与本租户行可能同 key，单查询无法表达
  "同 key 租户优先"，而且 `limit` 会在合并前把租户行挤掉。

### 2.3 测试（`integration_tests/common_search.rs` 追加 1 例）

- 本租户行命中；平台 `visible_to_tenant='1'` 行命中（改造前必漏）；
  平台 `visible_to_tenant='0'` 行**不**命中（不能借搜索绕过可见性）；
  同 key 只出现一份且保留租户行 id。
- 反向对照：平台操作者（`None`）能看到平台私有行，证明上一条的"不命中"来自可见性判据。

**变异实证**：把租户分支换回旧的"只查本租户" ⇒ 用例红（缺 `visible_key`）；还原后绿。

## 3 前端异常分档清理：两条 DELETE 同事务（后端 P2）

### 3.1 缺陷回码

`clean_split_vital(vital_days, other_days, tenant_scope)` 依次执行：

1. `DELETE … source IN ('vital')`（独立提交）
2. `DELETE … source NOT IN ('vital')`（独立提交）

第二条失败（锁表/超时/连接中断）时第一条已落库，函数却返回 `Err`。后果：
调度器只看到一次失败；下轮重跑只补删"其余"；`(vitals, others)` 计数与真实清理量不一致；
且这半次清理无法区分"本来没有 vital"与"vital 已在失败轮被删"。

### 3.2 落地

- `SysFrontendErrorRepository` 增加 `delete_older_than_sources_conn`（既有方法委托给它，
  谓词单源）与只读 `db()` 句柄。
- `clean_split_vital` 在 `db.transaction` 内执行两条删除，任一失败整体回滚；
  与 `sys_web_hook_service::clean_logs` 的"两删同事务"口径对齐。

### 3.3 测试（`integration_tests/sys_frontend_error.rs` 追加 1 例）

- SQLite 触发器 `BEFORE DELETE … WHEN OLD.source='vue'` 在**第二条 DELETE** 上真实制造失败；
  断言函数返回 500 且 **vital 行仍在**（改造前 vital 行已被删 ⇒ 必红）。
- 移除触发器后重跑 ⇒ `(vitals, others) == (1, 1)`、表清零——证明失败来自事务，
  不是"清理根本跑不动"。

**变异实证**：恢复改造前的两条独立 DELETE ⇒ 断言 `remaining == 2` 实测得到 `1`（红）；
还原事务实现后 3/3 绿。

## 4 同类横向检索（四维度，逐点判定）

### ① 同一判据的其它副本

| 命中点 | 判定 |
|---|---|
| `submit_graph` 的已发布版本查询 | 同缺陷，已改为 `find_published_definition` |
| `flow_definition_service::publish` 的 `is_latest` 归零查询 | 带 `tenant_id = m.tenant_id`，是"本租户内换版"语义 ⇒ 不同 |
| `flow_definition_service::add` 的 code 查重 | 带 `tenant_id = operator_tid`，与"租户可覆盖平台"不冲突（平台行不算租户重复）⇒ 不同 |
| `search_config` | 同缺陷，已对齐生效视图 |
| 其它搜索域（user/dept/role/job/notice/task/template） | 各自实体无 `visible_to_tenant` 这类"平台下放"语义，租户过滤口径一致 ⇒ 不同 |
| `clean_split_vital` / `clean` / `clean_by_range` | `clean` 与 `clean_by_range` 是单条 DELETE，本身原子；只有分档是两条 ⇒ 已修 |

### ② 同一入口（同一业务键在各层的口径）

- 图定义：提交侧（`submit_graph`）与设计器列表/详情（`flow_definition_service`，按
  `tenant_id = operator_tid` 或 `in (0, tid)` 展示）现在对"同 code 多候选"的取值优先级一致：
  **租户优先**。平台种子图仍可被租户引用（回落路径有测试）。
- 配置：列表/按键读取/搜索三处现在都是"本租户 + 平台可见，同 key 租户覆盖"。
- 前端异常：调度器 `cleanup_expired_logs` 的两条分支（未配置 `vital_retention` 走单条
  `clean`；配置了走 `clean_split_vital`）失败语义统一为"整轮不生效"。

### ③ 同一渲染分支

无 UI 渲染分支改动（搜索/流程定义/清理均为后端数据面）。前端零改动。

### ④ 共享工具的全部调用方

- `find_published_definition`：新增唯一解析点，`submit_graph` 是唯一调用方。
- `delete_older_than_sources`：改为委托 `_conn` 变体；除 `clean_split_vital` 外的调用方
  行为与签名不变（本轮 grep 确认调用方仅本文件两处旧调用，已全部迁移）。
- `SysFrontendErrorRepository::db()`：新增只读句柄，仅 `clean_split_vital` 使用。
- `search_config`：仅 config 域调用。

## 5 兼容性与存量影响

- **无 API 形状变更、无迁移、无配置项新增。**
- 行为变化（均为修正）：
  1. 同 code 平台图 + 租户图并存时，租户提交**确定**绑租户图（此前不确定）；
  2. 租户的配置搜索会多出平台下放行（与列表一致），同 key 只显示租户那份；
  3. 分档清理在第二条 DELETE 失败时**整体回滚**（此前会留下半次清理），
     调度器下一轮可安全重跑。
- 存量数据：无脏数据需要清理；同 code 的两份图定义**都保留**（优先级只在读取时生效）。

## 6 验证汇总（只测变化面，全量仍 b267 断面）

| 项 | 命令 | 结果 |
|---|---|---|
| 图定义优先级 | `cargo test -j2 --lib integration_tests::flow_def_precedence` | **2 passed** |
| 流程全链路 | `cargo test -j2 --lib integration_tests::flow` | **49 passed** |
| 全局搜索 | `cargo test -j2 --lib integration_tests::common_search` | **3 passed** |
| 前端异常 | `cargo test -j2 --lib integration_tests::sys_frontend_error` | **3 passed** |
| 保留期清理 | `cargo test -j2 --lib integration_tests::retention_cleanup` | **7 passed** |
| 格式/静态 | `cargo fmt --all -- --check` / `cargo clippy -j4 --workspace --all-targets -- -D warnings` | PASS |
| 变化面门禁 | `run-gates.py --only …`（见 `_b271_changed_gates`） | 见 §7 |
| 悬挂审计 | `python scripts/dangling_audit.py` | 无新增 |

## 7 门禁与提交

### 7.1 变化面门禁

后端/文档判据：`fmt` / `clippy` / `docgate` / `iflet` / `rusthyg` / `cfgstruct` / `pcdisc` /
`dangaudit` / `pgscan` / `tenant` / `linkaudit` / `docnum` / `heading` / `mdtable` /
`eolcheck` / `docdelta` / `dupdoc` / `ncite` / `placeholderbg`。

### 7.2 提交

- **终态**：stepby-axum `dabe315` · 根仓 `6a3066e` · stepby-vue `4bbef25`（无改动）。
- **stepby-axum**：`service/sys_flow_service.rs`、`service/global_search_service.rs`、
  `service/sys_frontend_error_service.rs`、`repository/sys_frontend_error.rs`、
  `integration_tests/{flow_def_precedence.rs(新),common_search.rs,sys_frontend_error.rs,mod.rs}`。
- **根仓**：本台账 + `CHANGELOG.md` + gitlink。
- **stepby-vue**：无改动。
