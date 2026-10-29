# 质量批次 b129 — 「先读-判断-写」的并发守护（2026-10-29）

- 轮次档位：**增量轮**（全量轮每十轮一次，下一次 b130）
- 施工面：`stepby-axum`（新建 1 个公共件 + 改 4 个服务 + 1 个事务重试原语、i18n 两条）
- 前端：零改动（本批只改后端写路径的原子性与新增判据）

## 1. 立项：四条「读-判断-写」并发敏感路径

### 1.1 判定口径（先定义什么才算缺陷）

「先读-判断-写」（check-then-act）本身不是缺陷。**只有同时满足以下三条才算**：

1. 两次调用之间没有事务、没有锁、也没有数据库约束兜底；
2. 并发下会产生**用户无法自行修复**或**对外可见的重复副作用**；
3. 修复方向是「让判断与写成为同一个原子决定」，而不是放宽判断。

按此口径，本批排除了两类常见候选（负结论，见 §1.3），只保留四条。

### 1.2 四条路径（代码事实 + 最坏结局）

| # | 位置 | 现状 | 并发下的最坏结局 |
|---|---|---|---|
| A | `sys_pat_service.rs:217` | `count_active_by_user` → 比较 `max_per_user` → `insert`，三步之间无事务/锁 | 两个请求都读到 N-1 ⇒ 各自插入 ⇒ 有效令牌数突破上限，凭据治理上限被绕过 |
| B | `sys_dept_service.rs:559` | `is_descendant(dept_id, parent_id)` 在**事务外**（事务在 :593 才开始），事务内不复核 | 两个管理员并发把 A 挂到 B、B 挂到 A，各自都判「无环」⇒ 父子互指成环：树从根不可达（两个部门在界面消失）、双方都因「有子部门」无法删除、`ancestors` 链污染被后续移动继承 |
| C | `sys_msg_service.rs:1478` | `find_by_ids` 读快照 → `dispatch`（**真实外部投递**）→ 全行回写，且 `retry_logs` 入口不校验 status | 两次重试同一条失败记录 ⇒ 真实的短信/邮件投递两次，两次写回同一个 `retry_count`（丢一次计数）、成功/失败结局互相覆盖，`max_retry` 上限失真。`retry_pending`（调度器路径，:1547）同样调用它 |
| D | `sys_tenant_nav_service.rs:487` | `next_l3_id()` 是 `MAX(l3_id)+1`，与 :502 的 `insert` 之间无锁；`l3_id` 是 `BIGINT PRIMARY KEY`（`auto_increment = false`） | 两个并发新增算出同一个 id ⇒ 后到的合法新增撞主键返回 500（跨租户共享序列，一个租户的并发会打坏另一个租户的操作） |

**B 的严重度最高**：它产生的是数据损坏（树成环），且用户无法通过界面修复（两个部门都已从树上消失）；其余三条的结局分别是治理上限失效、重复对外投递、可重试的 500。

### 1.3 排除的候选（负结论也是交付物）

本批勘察先命中了四个「看起来更严重」的族，逐一取证后**否定**，不做成批次：

1. **批量删除的「不存在的 id 报成功」不是缺陷**：真机 `DELETE /monitor/alert/999999901,999999902` ⇒ `200 删除成功`，`DELETE /monitor/operlog/999999801,999999802` ⇒ 同上。按幂等 DELETE 语义，这些 id 对应的行「现在确实都不存在」，目标状态已达成，用户刷新后看到的结果与成功一致。**唯一成立的真缺陷是「用原始列表长度判断缺失」**：`DELETE /system/msg/channel/733,733`（同一个真实 id 重复两次）⇒ `404 消息渠道不存在` 且**零删除**——合法的幂等请求被拒绝。已登记为 **N-129-A**（面约 8 个端点，收益低于本批四条，见 §7）。
2. **唯一约束冲突的用户文案大部分已具体**：真机 `POST /system/dict/type` 重复 ⇒「字典类型已存在」、`/system/post` ⇒「岗位编码已存在」、`/system/role` ⇒「角色权限字符不能重复」、`/monitor/job` ⇒「任务名称已存在」。`locales/zh-CN.yml` 实测有 22 条「已存在」族文案。落到通用 `error.common.duplicate` 的只剩未做业务判重的边缘路径 ⇒ 不立项。
3. **`data_scope` 消费面完整**：`docs/optimization/data-scope-matrix-2026-10-07.md` 已列 5 条接入 + 5 类明确不接入判定，代码侧 `min_data_scope` 调用点与矩阵一致（user/role/dept/flow）。
4. **分页每页上限已生效**：`PageDomain::limit()` 对 `page_size` 做 `min(MAX_PAGE_SIZE=100)`，且 `page_args` 的 offset 按**封顶后**的值计算（单测 :557 钉住）。

### 1.4 已有正确范式（修复方向的事实依据）

同一仓里已经有两条正确做法，本批把缺的三条补齐并收成单一原语：

- **配额计数 + 行锁**：`sys_tenant_service::lock_and_available_quota_conn` 用 `lock_exclusive()` 锁租户行后再计数（账号配额、OAuth/SCIM 同口径）——但 `lock_exclusive` 在 SQLite 方言下不生效，**测试环境无法证伪**，故本批不复制它。
- **条件写 + 受影响行数**：`sys_flow_service` 用 `update_status_if_pending`，重复/并发动作 `affected=0` ⇒ 天然幂等。

## 2. 实施

### 2.1 公共件：`common::write_guard`（跨方言互斥闸，唯一实现）

新文件 `stepby-axum/src/common/write_guard.rs`：

```rust
pub async fn with_write_guard<T, Fut, B>(
    store: &dyn SharedStore, key: &str, ttl_secs: u64,
    on_busy: B, fut: Fut,
) -> Result<T, ServiceError>
```

三条设计取舍（都写进了模块文档）：

1. **不用 `SELECT … FOR UPDATE`**：`lock_exclusive()` 只在 MySQL/PG 生效，SQLite 方言不生成 `FOR UPDATE`，
   而本仓默认部署档与集成测试都跑 SQLite ⇒ 只靠行锁的修复**无法证伪**（AGENTS 前言 ⑬）。
   `SharedStore::set_nx_ex` 在 local 档是同库表 + 唯一键、redis 档是 SETNX，两档都原子，且能用
   「预先占键」在串行测试里造出「另一个请求正在进行」的断面。
2. **fail-closed**：`set_nx_ex` 出错 ⇒ 503（`error.common.concurrent_guard_unavailable`），
   不把「抢不到」与「后端坏了」都当成「可以继续」。
3. **TTL 是租约不是窗口**：持锁进程崩溃时锁自然过期，不会永久锁死该用户/租户的该操作；
   正常路径靠显式释放（业务闭包返回 `Err` 时也释放，否则一次普通校验失败会把人锁到 TTL 到期）。

锁键由两个单点派生：`pat_create_key(user_id)`（按属主分片）、`dept_tree_key(tenant_id)`（按**目标租户**分片——
平台代管与租户自管对同一棵树必须落同一条锁，否则两条路径互不互斥）。

i18n 两条新键（zh/en 对等）：`error.common.concurrent_conflict`（429 文案）与
`error.common.concurrent_guard_unavailable`（503 文案）。

### 2.2 A：PAT 签发配额（`sys_pat_service.rs`）

`SysPatService` 注入 `store: Arc<dyn SharedStore>`（`state.rs` 构造点同步），`create` 拆成
「闸外入口 + `create_locked` 闸内实现」：

```rust
let key = write_guard::pat_create_key(user_id);
with_write_guard(self.store.as_ref(), &key, PAT_CREATE_LOCK_TTL_SECS,
    || ServiceError::new(429, tr!("error.common.concurrent_conflict")),
    self.create_locked(...)).await
```

闸按 `user_id` 分片 ⇒ 不同用户互不阻塞；平台与租户路径对同一用户落同一条键。
`create_locked` 的文档写明「**只能**经 `create` 调用——直接调用会绕过配额互斥」。

### 2.3 B：部门移动防环（`sys_dept_service.rs`）

`edit_dept` 拆成「闸外入口 + `edit_dept_locked` 闸内实现」。闸外只做一次**读**用于确定锁键
（`tenant_id` 不可变，跨租户移动在锁内被拒绝），真正的存在性/防环/事务全部在锁内重做。

- **载荷校验留在公开入口**（`i18n::validate(&dto)?` 在抢锁之前）：契约锁
  `api_contract_guard::garde_rules_must_be_executed_at_every_extraction_site` 只认「本函数或转发目标」里的校验，
  本批第一次把它搬进 `edit_dept_locked` 时**被该锁当场判红**（实测），这正是不该绕过它的原因；
  顺带的好处是无效载荷不占用任何人的互斥窗口。
- TTL 30s（`DEPT_TREE_LOCK_TTL_SECS`）：与 PAT 不同，这里按租户分片，同一租户的部门写操作本来就该串行。

### 2.4 C：消息重试原子认领（`sys_msg_send_log.rs` + `sys_msg_service.rs`）

仓储新增 `claim_retry(log_id, expected) -> bool`：以 `retry_count` 为**版本号**做条件更新
（`retry_count = expected` 或 `expected=0` 时接受 `NULL/0`），`rows_affected == 1` 才算抢到。

为什么不用「发送中」新状态：状态机只有 0/1/2 三档，新增一档会同时改列表筛选、统计口径与前端枚举；
`retry_count` 本来就是「已重试次数」，拿它做 CAS 不需要迁移、失败时仍单调递增。

**刻意不按 `status` 过滤**：单条 `retry_logs` 允许对任意记录显式重发是既有契约
（deep-e2e 的发送记录生命周期用例第 4 步就是「对 status='0' 的记录重发，仍成功」）。
并发去重靠版本号即可。

服务侧把重试体抽成 `retry_loaded_logs(logs)`，**认领版本号取行加载时的 `retry_count`**：

- `retry_logs(ids)`：`find_by_ids` 的快照交给重试体；
- `retry_pending(batch)`：**直接把 `find_pending_retry` 的行交给重试体**，不再 `retry_logs(ids)` 二次加载。
  这一条是本批最容易被漏掉的一半：调度器每轮调 `retry_pending`，若重读一次快照，
  两个实例会各自拿到「已被对方推进过的」新版本、双双通过 CAS，重复投递照旧发生。

### 2.5 D：租户导航 `l3_id` 冲突重试（`sys_tenant_nav_service.rs`）

`l3_id` 是非自增主键（段位 5000 起），`next_l3_id()` = `MAX+1`，与 `insert` 之间无锁 ⇒ 并发新增撞主键。
重试逻辑抽成可测的 `with_l3_id_retry(|| async { 算 id; insert })`：

- **只认主键冲突**（`is_l3_id_pk_conflict`）：sqlite `UNIQUE constraint failed: sys_tenant_menu.l3_id` /
  mysql `Duplicate entry … for key 'sys_tenant_menu.PRIMARY'` / pg `duplicate key value … "sys_tenant_menu_pkey"`；
- 业务唯一键 `uk_sys_tenant_menu (tenant_id, ref_menu_id)` 的冲突**不重试**（重算段位救不回来，
  重复挂载应由循环外的业务判重返回 400）；
- 最多 `L3_ID_RETRY_LIMIT = 3` 次（含首次）：一次重算即可拉开并发窗口，连撞三次说明不是并发。

同批修正 `repository/sys_tenant_menu.rs` 那句与事实相反的文档注释（原写「并发写入由调用方的唯一键冲突
兜底（重试一次）」，而调用方此前**没有重试**）。

### 2.6 影响面（一并修复的地方）

- `state.rs`：`SysPatService::new(db, menu_service, store)`、`SysDeptService::new(db, store)` 两个构造点；
- `locales/zh-CN.yml` / `en-US.yml`：两条 `error.common.*` 键（键集对等由既有 i18n 锁覆盖）；
- 契约锁 `api_contract_guard` 实测抓到 B 的校验位置回退（已按根修，见 §2.3）。


## 3. 判据与盘上变异

### 3.1 判据四层（行为 + 接线 + 纯逻辑 + 对照组）

并发窗口本身在串行测试里不可复现，所以每条腿都用**可构造的断面**代替真实并发：

| 层 | 判据 | 位置 |
|---|---|---|
| 公共件行为 | 抢闸执行并释放 / 业务闭包失败也必须释放 / 闸被占用时闭包**一次都不执行** / 存储不可用 **503 且闭包不执行** / 键按用户与租户分片 | `common/write_guard.rs` 5 条 |
| 公共件变异口 | 用**已关闭的连接池**注入真实的 store 故障（不是桩） | 同上 |
| 端到端行为 | 预占 `lock:pat:create:{uid}` ⇒ `POST /system/user/profile/tokens` **429 + 不落库**；释放后同一请求 200 且落库 1 条 | `integration_tests/write_guards.rs` |
| 端到端行为 | 预占 `lock:dept:tree:{tid}` ⇒ `PUT /system/dept` **429 + dept_name 一字未改**；释放后同一请求生效 | 同上 |
| 认领语义 | 同一 `retry_count` 快照的第二次认领必须被拒、版本号只推进一格、新快照仍可认领、`NULL` 版本可被首次认领 | 同上 |
| 重试逻辑 | 三方言主键冲突识别 / 业务唯一键冲突**不得**重试 / 冲突后重试成功 / 撞满 3 次放弃 / 非主键错误不重试 | `sys_tenant_nav_service.rs` 6 条 |
| 接线反查 | `create` / `edit_dept` 是唯一进入闸的入口（闸内实现只允许「定义 + 一处调用」）；`retry_loaded_logs` 定义 1 + 调用 2；`retry_pending` **不得**二次加载 | 三个服务的 `#[cfg(test)]` |
| 接线反查 | `add` 必须经 `with_l3_id_retry`，且 `next_l3_id()` 留在重试闭包内、`insert` 只有一处 | `sys_tenant_nav_service.rs` |

形状锁的刀口**收窄到被检函数的函数体**并先切掉测试模块（`production_src()`）：本文件自己的测试源码里也写着这些 needle，
按全文匹配会被判据自己喂饱（AGENTS ㊴）。每条都带「切片长度下限」，边界标记一旦失效就响亮失败而不是返回空体判绿。

### 3.2 盘上变异（七条腿，每条只红自己那组）

| 变异 | 内容 | 实测结果 |
|---|---|---|
| A | `create` 直调 `create_locked`（绕过配额闸） | ❌ 恰 2 条：PAT 集成用例 + PAT 接线锁；其余 10 条全绿 |
| B | `edit_dept` 直调 `edit_dept_locked`（绕过防环闸） | ❌ 恰 2 条：部门集成用例 + 部门接线锁；其余 10 条全绿 |
| C | `claim_retry` 改成恒 `Ok(true)` | ❌ 恰 1 条：同一快照第二次认领；其余 11 条全绿 |
| D | `add` 改回一次性插入（不重算段位） | ❌ 恰 1 条：`add_wires_the_retry_helper`；其余 11 条全绿 |
| E | `retry_pending` 改回 `retry_logs(ids)` 二次加载 | ❌ 恰 1 条：`retry_paths_claim_from_the_loaded_snapshot`；其余 11 条全绿 |
| F | `set_nx_ex(...).map_err(...)?` 改成 `.unwrap_or(true)`（fail-open） | ❌ 恰 1 条：存储不可用 fail-closed；其余 5 条全绿 |
| G | 只在成功时释放闸（业务报错不释放） | ❌ 恰 1 条：业务失败后必须释放；其余 5 条全绿 |

还原后逐文件 `diff -q` 与变异前**逐字节相同**，并按 Rust 侧配方 `touch` 到当下（AGENTS ㉟：`cp -p` 会把 mtime 拉回过去，
cargo 会复用变异体的旧二进制）。

### 3.3 判据抓到的本批自身缺陷（记下来防止下一个人重犯）

1. **契约锁当场判红**：第一次把 `i18n::validate(&dto)` 从 `edit_dept` 搬进 `edit_dept_locked`，
   `api_contract_guard::garde_rules_must_be_executed_at_every_extraction_site` 报
   「`sys_dept_handler.rs:218` 提取点 `Json<DeptEditDto>` 带活 garde 规则却无任何校验执行点」。
   修法是**把校验留在公开入口**（抢锁之前），不是给锁加豁免。
2. **clippy 拦下 `assert_eq!(…, true)`**（`bool_assert_comparison`）与两处 `&[key.clone()]`
   （`cloned_ref_to_slice_refs`）：按根改成 `assert!` / `std::slice::from_ref(&key)`。
3. 首版形状锁用 `self.dispatch(` 当 needle，而生产码是 `match self\n    .dispatch(` 换行写法 ⇒ 判据 panic 在
   「必须存在真实投递」。改成 `.dispatch(` 并保留「认领必须排在投递之前」的顺序断言。

## 4. 验证读数（本轮实测，增量轮）

| 项 | 读数 | 凭证 |
|---|---|---|
| 后端全量单测 | **1854 passed / 0 failed / 1 ignored**（166.93s，`cargo test -j 4 --lib` EXIT=0；相对 b128 的 1837 **+17**） | `/tmp/b129_libtest2.log` |
| 格式化 / clippy / 文档 | `cargo fmt --all -- --check` EXIT=0；`clippy --all-targets -D warnings` EXIT=0；`docgate` PASS（77.5s） | `/tmp/b129_fmtcheck.log`、`/tmp/b129_clippy4.log`、`/tmp/b129_gates_static.log` |
| 静态/文档面 | **13 项 PASS / 0 FAIL / 0 UNRUN**（fmt、docgate、mdtable、headingsynth、heading、docnumsynth、docnum、recover、assertscan、flagdisc、nclaimsynth、nclaim、pcdisc） | `/tmp/b129_gates_static.log` |
| 真机冒烟（新 exe） | `PAT_CREATE 200` → `PAT_DELETE 200`；`PUT /system/dept` 同名 200「修改成功」；`deptName` 1 字 400「长度不能少于 2」（公开入口校验在位） | `/tmp/b129_smoke.mjs` 输出 |
| main 受影响面 | 5 功能（F16 dept 页 / F48 PAT 链 / F58 四表单空提交 / F79 AK-SK 全链 / F112 PAT 页）= **47 断言 / 47 通过 / 0 失败**，EXIT=0 | `/tmp/b129_main_subset.log` |
| deep 定点 | **M88 = 63 ✅ / 0 ❌**（26.1s），含部门 PUT 改名读回、部门排序、消息 `retry` 单条与 `retryPending` 批次；租户导航写接口按既有设计记 ℹ 跳过（由 `integration_tests/tenant_nav_mount.rs` 覆盖） | `/tmp/b129_deep_m88.log` |
| 后端重建与重启 | `cargo build` 成功后重启 `:8080`（`BACKEND_UP pid=31864 after=2s`，日志 `logs/b129_r1.log`）；`start-backend.mjs` 的镜像身份核对通过 | 启动器输出 |
| 后端日志判据 | **诚实 UNRUN（EXIT=2）**：判定窗口 `2026-10-29T13:00:00Z → 13:20:00Z` 与最近一次 deep 全量轮自证窗口（`2026-10-28T18:58:06Z → 19:48:24Z`）**不相交** ⇒ 本轮不作数（增量轮没有浏览器全量断面）；窗口内 185 条记录 / WARN 9 / ERROR 1 / **未登记 0** / 非 tracing 行 0 / 停顿 0 | `/tmp/b129_backendlog.log` |
| 失败操作判据 | **诚实 UNRUN（EXIT=2）**：同一口径闸（同一对窗口）；窗口内 81 条操作 / 失败 15 / 已登记 14 / **未登记 1** / `允许表未命中 69` 按口径闸跳过。那 1 条已逐条定位：`2026-10-29 13:00:44.853 PUT /system/dept → HTTP 400`，是**本批自证的冒烟探针**（部门名 1 字 ⇒ 400「长度不能少于 2」，用于证明公开入口校验在抢锁之前生效），**不登记进允许表**——允许表只收浏览器套件的负路径 witness，把手工探针写进去等于给一次性动作配永久豁免 | `/tmp/b129_operlog.log` |

档位说明：本轮是**增量轮**，未整跑 82 把电池、main/deep/a11y 全量（下一次 b130）。
两条日志判据按 `dataset-window.mjs` 的口径闸判 **EXIT=2（诚实 UNRUN）**而不是通过：增量轮只跑 deep M88 与 main 受影响 5 功能，
判定窗口里没有"全量轮"自证，允许表里 browser witness 那些条目结构上不可能出现 ⇒ "未命中 69"是**窗口选错**、不是豁免该撤销。
不跑的那部分为何不受影响：前端 `stepby-vue` 零改动 ⇒ vitest（200 文件 / 1949 例）、a11y（560/0）、
main/deep 全量断面与产物均不变；`stepby-axum` 有改动 ⇒ 后端族（libtest / fmt / clippy / docgate）已按影响面整跑。

## 5. 文档与基线

- `AGENTS.md`「后端 lib tests」行：1837 → **1854**，并把本批 +17 逐条点名、记录契约锁与 clippy 两次自曝；
- `docs/optimization/current-baselines.json`：`backend.libPassed` 1837 → **1854**、`generatedAt` 刷新、`source` 追加 b129 段；
  `docnum` 双向对账 PASS（改一处不改另一处会当场判红）；
- `TESTING.md`：覆盖率表无条数型基线（不随 libtest 条数漂移），本批不改；
- 本台账 §1–§7。

## 6. 悬挂审计与提交面

### 6.1 提交前悬挂审计（只读，`--branches --tags`）

`python scripts/dangling_audit.py` 三仓实测 **0 枚新增**：根仓 0、`stepby-axum` 0、`stepby-vue` 1（`b4cf85f`
= 已登记的 `archive:` 归档提交，非悬挂），归档引用覆盖 `archived` 段登记的 **64 枚**（逐枚 `rev-list` 核对）。

### 6.2 三仓提交

| 仓 | 提交 | 树哈希（`TB` → `HEAD^{tree}`） |
|---|---|---|
| `stepby-axum` | `6990849` | `4ebf5677a6115284fc7ebbf533642f1f7c69ecee` → `4ebf5677a6115284fc7ebbf533642f1f7c69ecee`（逐字符相同 ⇒ 无钩子改写） |
| `stepby`（根） | `fcacb6f` | `84fd8fef25c27323090b725d24e5fab54903f7d4` → `84fd8fef25c27323090b725d24e5fab54903f7d4`（逐字符相同） |
| `stepby-vue` | **无提交** | 本批前端零改动（`git status` 干净） |

### 6.3 提交后悬挂审计

复跑 `python scripts/dangling_audit.py`：三仓 **0 枚新增**（根仓 0 / `stepby-axum` 0 / `stepby-vue` 1 枚已登记的
`archive:` 归档提交 `b4cf85f`；归档引用仍覆盖 64 枚）。两个有改动的仓都没有钩子，因此没有新的 `git stash create` 备份。


## 7. 待处置（登记，不在本批动）

| 编号 | 事项 | 为什么不随本批做 |
|---|---|---|
| **N-129-A** | **批量删除用「原始列表长度」判断缺失 ⇒ 重复 id 被 404 且零删除**：真机 `DELETE /system/msg/channel/733,733` ⇒ `404 消息渠道不存在` 而该行确实存在（合法的幂等请求被拒绝）。面约 8 个批量删除端点 | 与并发无关（本批主题是原子性），且需要逐端点确认「缺失」口径（先判存在 vs 判受影响行数）；单独立项更安全 |
| **N-129-B** | **消息重试批次内某条记录的渠道已被删除 ⇒ 整批 404**（`retry_logs` 在循环里 `?` 上抛，已处理的记录已真实投递、不回滚，`processed` 也不返回） | 属批次语义设计（部分成功如何回报）；本批只保证「不重复投递」，改批次语义会牵动返回结构与前端提示 |
| **N-129-C** | **`write_guard` 的 TTL 是固定 30s 租约，不续租**：若业务闭包耗时超过 TTL（例如数据库长时间排队），闸会在执行中途过期，另一个请求可以进入 | 两条接线点的闭包都是「单次计数 + 单条插入」或「单条更新 + 子部门 ancestors 更新」，实测毫秒级；续租需要额外的续租任务与失败处理，收益在可观测的慢写出现之前为负。**触发条件**：日后若出现 `write_guard` 相关写操作的 P99 > 5s，必须先做续租再谈调大 TTL（调大只是把窗口推远，不是消除） |
| **N-129-D** | 平台操作者（`tenant_id = 0`）批量移动**跨租户**部门时的锁粒度：锁按**目标部门的租户**分片（正确），但同一平台操作者连续操作两个租户时不会串行（也不需要） | 无需处置，登记以免下一个人误以为「平台操作者应该有一把全局锁」——那会把所有租户的部门写互相阻塞 |
