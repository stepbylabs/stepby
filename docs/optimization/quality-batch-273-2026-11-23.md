# 质量批次 b273 台账（2026-11-23，第 46 轮·变化面轮）— verify-chain 分批流式 + 批删 N+1 三连 + 告警去重键回收 + 时间混源 + 边列表稳定 key

> **起点**：b272 终态（根仓 `6e6b241` / stepby-axum `7aac77b` / stepby-vue `c3f0e4a`），
> 三仓 tracked 干净、悬挂 21 枚全在基线。
>
> **本轮性质**：第 46 个质量轮（变化面轮，距 b267 第 40 轮全量 6 轮）——只测变化面。
>
> **选题**：三路并行深扫轮换到**新缺陷族**（K 无界查询 / L N+1 / M panic 面 / N 拼接 SQL /
> O Redis 键 / P 调度上下文 / Q 时间混用 / R 浮空 Promise / S 页码重置 / T 资源清理 /
> U index key），命中 6 项真缺陷；M/N/O/R/S/T 五族全绿或全豁免（豁免逐条带恒真前提/
> 治理兜底理由），存量形状锁体系（no_panic_guard/prod_scan/三态时区锁）判定有效。

## 0 裁决总览

| 来源 | 项 | 裁决 |
|---|---|---|
| K 无界查询 | `find_chained_ascending` verify-chain 全链**全列**无界读（含 detail 大字段，几十万行 ≈ 数百 MB 内存放大） | **真缺陷（低频高危）**：改 keyset 分批流式校验（1000 行/批），`checked` 口径经一次聚合计数保持 VO 契约不变 |
| L N+1 | `delete_users` / `delete_roles` / scim `admin_batch_delete` 三处事务内逐 id 点查（上限 100 ⇒ 最多 100-200 次往返） | **真缺陷**：一次 IN 批查建 map + 关联清理合并为 is_in 批删（user：11N+1 → 2N+9；role：8N+2 → 2N+7） |
| P 调度 | `login_anomaly` 去重键在 `add_notice` 失败后不回收 ⇒ 该 IP 撞库告警在 TTL 窗口内永久丢失（与自述"宁可重复不漏报"相悖） | **真缺陷（中危漏报）**：提取可测内核 `alert_login_anomaly_for_ip`，Err 臂 best-effort 回收去重键 + 形状锁钉死 |
| Q 时间混用 | 合规报告 `oper_time`（UTC 裸串进 JSON，前端按本地解析 → +08 显示早 8 小时）+ `period_from/to`（Local 墙钟）与查询窗口（UTC 日界）混源且差一天 | **真缺陷（低中危）**：oper_time 经 `format_utc_naive_local` 换算成真本地墙钟；period 元数据与 `today_utc` 公式同源 |
| U index key | flow 设计器 `formEdges` `:key="i"` 且支持中间删除（splice）⇒ 焦点/条件输入框 DOM 态错位（同页 formNodes 已用 `:key="n.id"`） | **真缺陷（中危）**：`EdgeFormRow` 加 `uiKey` 发号器，三处创建点统一；`buildGraphJson` 显式挑字段 ⇒ uiKey 不外泄落库面 |
| M panic 面 | 生产区 137 命中逐条审查 | 全豁免（HMAC infallible/静态正则/OS 熵源/编译期常量等恒真前提），`logger.rs` 锁中毒注记为可选加固 |
| N 拼接 SQL | 全部拼接点核查 | 无真缺陷（白名单列名/参数化绑定/编译期常量表），ai/sql_guard 通路有 900 行单测背书 |
| O Redis 键 | 全量键构造点核查 | 无真缺陷（租户维度靠 uid 全局唯一 + tid 数据归属层双口径覆盖；无 TTL 写入仅 `pwd_ver` 有意设计） |
| R 浮空 Promise | 34+5 条候选逐条核实 | 无真缺陷（"安全 callee 返回布尔"约定全链成立） |
| S 页码重置 | useCrudTable + 9 个手写列表页 | 无真缺陷（全部显式 `pageNum = 1`） |
| T 资源清理 | 全部定时器/监听/图表/WS 站点 | 无真缺陷（成对清理 + 三道静态守卫把关） |

## 1 verify-chain 分批流式校验（后端，K-1）

### 1.1 缺陷回码

`GET /monitor/operlog/verify-chain` → `verify_chain()` → `find_chained_ascending`：
`chain_hash IS NOT NULL` 全表、全列（含 oper_param/json_result/oper_before/oper_diff 大字段）、
无 limit。保留期清理一次可涉及几十万行 ⇒ 一次管理端请求数百 MB 级内存放大。

### 1.2 落法（比侦查建议更正确的一步）

侦查建议"投影裁剪为 (oper_id, chain_hash)"——**经核实不成立**：`ChainPayload::from_model`
覆盖整行 21 个字段（链哈希的载荷面就是全行），裁列必假绿。实际落法：

- repo：`find_chained_ascending` → `find_chained_batch(after_oper_id, limit)`
  （keyset 游标 `oper_id > after` + `LIMIT`）+ `count_chained()`（聚合计数）。
- service：`verify_chain` 改 1000 行/批循环，批间只携带 `prev` 哈希与 `prev_oper_id`
  两个标量；`checked` 由 `count_chained` 给出（与"全量一次载入"完全同口径，VO 契约
  精确不变）；锚点续接 / 种子判定 / broken 判定逐行不变。
- 横向注释残留 4 处（resource_gate ×2、sys_oper_log ×1、迁移文档 ×1）同步更新为
  `find_chained_batch` 形态指引（迁移文档保留历史引用 + 补注新形态）。

### 1.3 测试

`sys_oper_log_service::tests` **21/21 绿**（含 `chain_verify_detects_tampered_hash`——
分批路径篡改检测语义保持）；`integration_tests::resource_gate` **3/3 绿**（链校验闸 placement
不变）。

## 2 批量删除 N+1 三连（后端，L-1/L-2/L-3）

### 2.1 落法（三处同形状，语义逐项保持）

| 点 | 旧（每 id） | 新 |
|---|---|---|
| `sys_user_service::delete_users` | find_by_id 点查 + 8 条按用户 DELETE | 一次 IN 批查建 `HashMap`（`found.remove(id)` 保住"owned Model → into()”原形状）+ 8 条 `is_in` 批删 |
| `sys_role_service::delete_roles` | 点查 + 逐角色 COUNT + 4 条关联 DELETE | 一次 IN 批查 + **一次 `GROUP BY role_id` 计数**（repo 新增 `count_by_role_ids_conn`，缺失 ⇒ 0 与逐角色 COUNT 同语义）+ 4 条批删（role_menu/role_dept 走实体 delete_many，field_perm/user_role 用 repo 批量形态，后者新增 `delete_by_role_ids_conn`） |
| `scim_group_service::admin_batch_delete` | 逐 id `find_by_id` 点查 | 一次 IN 批查建 map，判定口径逐项不变（`del_flag != '2'` 且 `tenant_allowed`） |

错误语义逐项保持：404 点名缺失 id、软删判 `not_found`、`assigned_to_user` 提前失败
（事务整体回滚，部分成功不可能）。审计留痕与软删 update 逐行内容不同（freed_key 依赖
id），保持循环；同一事务内顺序无关（全部按 id 删除）。

### 2.2 测试

`integration_tests::sys_user` **17/17**、`integration_tests::sys_role` **6/6**、
`integration_tests::scim` **10/10**、`sys_user_service::tests` 17/17、
`scim_group` 单测 16/16——批量删除/越权/TOCTOU/审计留痕全链路绿。

## 3 login_anomaly 告警去重键回收（后端，P-1）

### 3.1 缺陷回码

`add_notice` Err 臂只打日志：去重键 `login_anomaly:{ip}` 已被 SETNX 占住 30 分钟 ⇒
后续 5 分钟扫描的 5 个窗口全部 `!acquired → continue`；TTL 过期后失败登录已滑出
5 分钟统计窗口 ⇒ **这次撞库告警永久丢失**——恰是 P3 注释（"存储故障时仍创建告警，
宁可重复也不漏报"）只覆盖了 store 故障侧、没覆盖"落库失败但键已占住"侧。

### 3.2 落法

逐 IP 逻辑提取为模块级可测内核 `alert_login_anomaly_for_ip(store, notice_service, ip,
count, ttl)`（闭包循环改为调用）；`Err` 臂 best-effort `store.del`（下轮 5 分钟扫描即
重发，与 fail-open 同一取向；删除失败只留痕，TTL 兜底不会永久卡死）。

### 3.3 测试

形状锁 `login_anomaly_notice_err_arm_reclaims_dedup_key`（按 b187 先例，闭包行为无 DB
夹具可直测时钉生产码）：Err 臂必须 `store.del(from_ref(&dedup_key))`、SETNX/fail-open/
去重跳过三分支必须在、闭包必须走内核（内联回退即红）、del 失败留痕必须有。
`scheduler::` 全部 **44/44 绿**。

## 4 合规报告时间混源（后端，Q-1）

### 4.1 缺陷回码

`get_compliance_report`：`anomalies[].oper_time` 把库内 UTC 值 `format("%Y-%m-%d %H:%M:%S")`
裸转进 JSON——前端按 datetime.rs"空格分隔串=本地时间"契约解析 ⇒ +08 部署显示比实际
早 8 小时，与同页 daily 趋势（UTC 日界）对不上；`period_from/to` 用 Local 墙钟造日期，
与实际查询窗口（`stats_window_start` 的 today_utc 公式）差一个时区偏移且 `period_from`
还比窗口多覆盖一天（now-days vs today-(days-1)）。

### 4.2 落法

- `oper_time` 经新增助手 `datetime::format_utc_naive_local`（`Local.from_utc_datetime`，
  UTC→本地无 DST 三态、恒有值）换算成**真本地墙钟**展示串；**同形状的
  `ChainPayload::from_model`/`from_parts` 里的 format 是链哈希载荷规范化输入，注释钉死
  绝不能跟着换算（会破全链历史哈希）**。
- `period_from/to` 与窗口同源：`today_utc()` 公式（today-(days-1) 与 today）。
- `generated_at` 属"报告生成时刻"显示串，保持本地墙钟（显示型契约 + 形状锁 EXEMPT 面）。

### 4.3 测试

前端消费方（operlog 列表 PDF 导出 / audit-dashboard `useComplianceReport`）对
`operTime` 为 raw 渲染（escapeHtml 无解析）⇒ 显示口径修正无类型/解析面影响；
`datetime` 单测 **37/37 绿**；`vue-tsc` 干净。

## 5 flow 设计器边列表稳定 key（前端，U-1）

### 5.1 落法

`EdgeFormRow` 加 `uiKey: number`（模块级发号器，生命周期内单调递增，重建画布不复用）；
三处创建点（详情加载 map / `edgeSkeletonRow`（覆盖 defaultSkeleton 与确认重建）/
`confirmAddEdge` push）统一；模板 `:key="e.uiKey"`。`buildGraphJson` 显式挑字段 +
`currentSnapshot` 只序列化 buildGraphJson ⇒ **uiKey 不进落库面、不影响脏检查**。

### 5.2 测试

`src/views/flow` 套件绿（flow 契约/图校验/权限全过）。

## 6 同类横向检索（四维度，逐项判定）

> 粒度按铁律：每项落地即触发一次四维度检索，下表为各维度全量检索的合并判定。

### ① 同一判据的其它副本

| 判据 | 检索键 | 判定 |
|---|---|---|
| 批删 N+1（事务内循环点查） | `for … in ids { … find_by_id`（service 全量） | 三处已修；其余命中抽检全为误报（`rebuild_menu_tree` 内存树、`data_rule` 循环 INSERT 非 SELECT、report_dataset 不在循环内）——侦查报告 L 模式已逐条裁决 |
| SETNX 占键不回收 | scheduler 内全部 `set_nx_ex` 调用点（2 处） | P-1 已修；`retention catchup claim` 键语义不同（多副本抢跑，失败不写标记由"下次启动补跑"承接，b187 形状锁在册）——非缺陷 |
| UTC 裸 `%Y-%m-%d %H:%M:%S` 进数据字段 | 本服务全部 format 点 | 仅合规报告一处；`ChainPayload` 两处为哈希载荷规范化输入（**禁动**，注释已钉死） |
| v-for index key + 动态增删 | 全 views `:key="i/index/idx/$index"` | 仅本条；help 页为静态 `i in N` 区间豁免（agent U 全扫） |

### ② 同一入口（同一业务键在各层的口径）

- **verify-chain**：handler/闸（`operlog:chain-verify`）/service/repo 四层语义未变，
  资源闸 3/3 绿；`checked` 口径经 `count_chained` 精确保持。
- **合规报告**：operlog 页 PDF 与 audit-dashboard `useComplianceReport` 两个消费入口
  同为 raw 渲染，修正后两个入口的本地时间口径同时归真。
- **批量删除**：user/role/scim 三处的错误文案、越权判据、审计留痕、缓存失效
  （role 批删仍走 `invalidate_all_perm_cache`）逐项保持。

### ③ 同一渲染分支

- 弹层/列表类 v-for key 无同族命中（TagsView/IframeToggle/CommandPalette/节点卡片
  全部稳定 key 在册）。

### ④ 共享工具的全部调用方

- `datetime::format_utc_naive_local`（新增）：调用方唯一（合规报告）；`datetime` 37 例绿。
- `SysUserRoleRepository::count_by_role_ids_conn` / `delete_by_role_ids_conn`（新增）：
  调用方唯一（delete_roles）；`_conn` 家族形状一致。
- `find_chained_batch` / `count_chained`（新增）：调用方唯一（verify_chain）；
  旧名 `find_chained_ascending` 代码零残留（4 处注释同步更新）。
- 移除的闭包捕获（user_role/user_post/user_dept repo ×user、role_menu/role_dept ×role）：
  各自 repo 在单条删除路径（`delete_user`/`delete_role`）的全部调用不受影响
  （本轮对应集成套件全绿）。

## 7 兼容性与存量影响

- **API 形状**：零变更（`ChainVerifyVo`/`ComplianceReportVo` 字段与类型不变，
  `oper_time`/`period_*` 的**值域**变为真本地墙钟串/窗口同源日期——修正性变化）。
- **行为变化（均为修正）**：
  1. verify-chain 内存 O(全量整行) → O(单批整行)，CPU 仍全链（资源闸并发度不变）；
  2. 三处批量删除事务内往返次数下降（100 用户 ≈ 1100 → 210 条语句），结果集不变；
  3. 告警落库失败从"永久丢失"变"5 分钟后重发"（可能重复告警，宁重复不漏报）；
  4. 合规报告异常时间与周期元数据改为真实口径（PDF 上显示的日期可能比此前早 8 小时
     或差一天——那是修正，不是回归）。
- **存量数据**：无需清理；链哈希与审计行不受影响。

## 8 验证汇总（只测变化面，全量仍 b267 断面）

| 项 | 命令 | 结果 |
|---|---|---|
| 链校验单元 | `cargo test --lib sys_oper_log_service` | **21 passed** |
| datetime 单元 | `cargo test --lib datetime` | **37 passed** |
| scheduler 全部（含新形状锁） | `cargo test --lib scheduler::` | **44 passed** |
| 用户/角色/SCIM 单元 | `cargo test --lib sys_user_service / scim_group` | **17 + 16 passed** |
| 集成：user / role / scim / 资源闸 | `cargo test --lib integration_tests::…` | **17 + 6 + 10 + 3 passed** |
| 后端静态 | `cargo check --lib --tests` / `cargo fmt --check` / `cargo clippy -j4 --workspace --all-targets -- -D warnings` | 零错误零警告 |
| 前端类型 | `vue-tsc --noEmit`（绝对路径形态） | PASS |
| 前端变化面 | `vitest run src/views/flow src/views/monitor/operlog` | **6 文件 / 51 passed** |
| 门禁/悬挂 | 变化面子集 + `dangling_audit.py` | 见 §9 |

## 9 门禁与提交

- **变化面门禁**：fmt / clippy / tenant / docnum / heading / mdtable / eolcheck /
  dangaudit / prettier / vue-tsc 全绿（本轮改动不触共享扫描刀口）。
- **悬挂**：vue lint-staged 备份按 b91 归档机制并入 `refs/archive/lint-staged-backups`
  + 基线登记（复审零新增）；根仓无孤儿（本轮无 reset 操作）。
- **终态**：stepby-axum `dd01117` · stepby-vue `454ef30` · 根仓 `d2d3a80`（本文件 +
  CHANGELOG + gitlink）→ `fc83304`（悬挂基线登记）→ `211e1ce`（tenant 白名单随
  find_chained 改名更新）。
- **stepby-axum**：`repository/sys_oper_log.rs`、`service/sys_oper_log_service.rs`、
  `common/datetime.rs`、`common/resource_gate.rs`（注释）、
  `migration/…/m20261008_000001_log_archive_anchor.rs`（注释）、
  `service/sys_user_service.rs`、`service/sys_role_service.rs`、
  `repository/sys_user_role.rs`、`service/scim_group_service.rs`、`scheduler/mod.rs`。
- **stepby-vue**：`views/flow/designer/index.vue`。
