# 质量优化批次 b414（2026-11-30）

> 基线：`stepby-axum` 上一轮 `3fb374b` 之后的本轮起点（工作树 clean）、`stepby-vue bdd1c79`、根仓 `e1cc3cf`；上轮 `挂账：无`。
> 本轮定性：**变化面轮**（只跑受影响判据 + 真机链路；全量电池留待 b420 十轮全量）。

## 一、本轮结论

| 项 | 结论 |
|---|---|
| 立案 | **2 条**（同一根因的两面）：未知比较器静默永不触发 / 告警清单四处副本且无判据 |
| 落法 | 指标与比较器改**枚举 + 穷尽匹配**（编译期保证实现完整）+ 评估期显式失败 + 失败数进摘要 + 跨端契约锁 |
| 真机 before/after | 同一条坏规则：改前 `200 {fired:false,"未命中条件（eq 99999）"}`（无声）→ 改后 `400 比较器不合法（仅允许 gt/lt/ge/le）` |
| 开轮全电池（扫描器） | **PASS 118 / FAIL 2 / UNRUN 7**（127 把，1658s）；2 条 FAIL 是编辑期 CRLF，最终字节复跑 `eol/fmt/clippy` **PASS 4 / FAIL 0** |
| 全量 libtest（**最终字节上**复跑） | **2913 passed / 0 failed / 1 ignored**（358.16s；较上轮 2910：+4 新判据 −1 被替代） |
| 挂账 | 无 |

## 二、立案 b414-1：未知比较器 = 静默永不触发（同一条坏行，两条路径两个严格度）

### 取证（真机，非推断）

| 步骤 | 命令/动作 | 改前结果 |
|---|---|---|
| ① 建规则（合法） | `POST /monitor/alert` `{metric: online_users, comparator: le, threshold: 99999}` | 200，id=383 |
| ② 手动评估 | `POST /monitor/alert/383/evaluate` | `200 {metricValue:5, fired:true, "命中阈值但未配置有效通知渠道"}` |
| ③ 把比较器改成非法值（模拟直接改库/导入/旧版本数据） | `UPDATE sys_alert_rule SET comparator='eq' WHERE id=383` | — |
| ④ 再评估（**缺陷现场**） | 同上 | `200 {fired:false, "指标 online_users 当前值 5，未命中条件（eq 99999）"}` |
| ⑤ 对照：把**指标**改成非法值 | `UPDATE ... SET metric='bogus_metric'` | `400 指标标识不合法` |

同一条坏行的两半给出两个严格度：指标走 `_ => Err`（400 + 调度器每分钟一行 error，可见），
比较器走 `_ => false`（**200 + "未命中"**，与"阈值没到"完全同形）。而 `evaluate_all` 的分支是
`Ok(EvaluateOutcome::Skipped)` ⇒ 该规则**永久静默**：不触发、不报错、不进任何失败计数，
界面上是一条"已启用"的规则从此不响。

### 根因

1. `compare(comparator: &str, ...)` 的 `_ => false` 是"防御式处理"，实际把**配置错误**折叠成**业务未命中**。
2. 校验只在 `add`/`edit`：任何绕过 API 的写入（直接改库、数据导入/恢复、旧版本遗留行、迁移脚本）
   都不经过它，评估期又不再校验。
3. `evaluate_all` 只返回 `(评估数, 触发数)`——失败条数没有出口，摘要里"评估 3 条触发 0 条"
   与"评估 3 条失败 3 条"完全同形。

### 落法

- `AlertComparator` 枚举（`sys_alert_service.rs:152`）：`ALL` / `as_str` / `parse` / `names` / `holds`，
  `holds` 对枚举**穷尽匹配**，类型层面无法表达"未知比较器"。
- `evaluate_rule_detailed`（`:719` / `:728`）在采集**之前** `parse`，失败即 `400` 并带归因
  （`rule_id` + 原始值 + 允许清单），不再可能落到"不命中"。
- `compare()` 自由函数删除（它就是那份 `_ => false`）。
- `evaluate_all`（`:645`）返回 `AlertEvalStats { evaluated, fired, failed }`（`:1190`）：
  逐条明细降 `debug`，每轮**一行**聚合 `WARN`，点名条数上界 `ALERT_EVAL_FAILURE_SAMPLES = 5`（`:82`）。
- `AlertEvalOutcome::Evaluated` 增加 `failed`，`message()` 在有失败时**必须**与全成功不同形。

### 判据（可证伪 + 变异实证）

| 判据 | 位置 | 变异 |
|---|---|---|
| `unknown_comparator_and_metric_are_rejected_not_silently_false`：4 合法值必须解析回自身、8 个非法值（含 `eq`/`EQ`/前后空格）必须 `None` | `:1417` | 把 `parse` 改成 `match { _ => Some(Gt) }` ⇒ 非法值解析成功、判据红 |
| `evaluated_summary_reports_failures_distinctly`：`failed=0` 与 `failed=3` 的摘要**不得同形**，且失败轮次 `did_work()==true` | `:1458` | 摘要去掉 failed 分支 ⇒ `assert_ne!` 红 |
| `evaluate_all_aggregates_failures_and_keeps_detail_at_debug`：`failed += 1` 恰 1 处、评估体内**不得**出现 `tracing::error!`、聚合行必须引用上界常量 | `:1563` | 删掉 `failed += 1` ⇒ `1 != 0` **当场红**（实测） |

### 真机（改后，同一坏行）

| 场景 | 期望 | 实测 |
|---|---|---|
| 非法比较器 + 手动评估 | 400 且点名允许清单 | `400 比较器不合法（仅允许 gt/lt/ge/le）` |
| 同一规则改回 `le` | 仍正常触发（回归） | `200 {fired:true}` |
| 开启后等调度 tick | 摘要点名失败数 | `内置任务 alertEvalTask: 评估告警规则 1 条，触发 0 条，失败 1 条（失败规则本轮不会触发，详见 WARN）` |
| 同上，聚合 WARN | 一轮**一行**、含规则 id/原值/原因 | `total=1 fired=0 failed=1 samples=#383 online_users/eq 比较器不合法（仅允许 gt/lt/ge/le）` |
| 再插入第二条坏规则（`comparator='xx'`） | 仍**只一行**，两条都在 samples 里 | 同一时刻 WARN 行数 = **1**，`total=2 fired=0 failed=2 samples=#383 …; #384 …` |

> 改前同一场景是"每规则每分钟一行 error 且永不触发"的静默；改后是"每轮一行、点名、可归因"。

## 三、立案 b414-2：同一份清单四处副本，且没有任何判据

### 取证

| 副本 | 位置 |
|---|---|
| ① 校验白名单 | `VALID_METRICS` / `VALID_COMPARATORS`（改造前 `sys_alert_service.rs:81`/`:92`） |
| ② 实现分派 | `metric_value` 的 `match &str`（改造前 `:834`） |
| ③ 第二个实现分派 | `collect_system_metric` 的 `match &str`（cpu/mem/disk 子集） |
| ④ 前端下拉 | `stepby-vue/src/views/monitor/alert/index.vue:397`/`:408`，注释写着"与后端 … 白名单对齐" |
| ⑤ 文案里的允许清单 | `locales/*.yml` 的 `comparator_invalid: …（仅允许 gt/lt/ge/le）` |

四种漂移全部无声：①多②少 ⇒ 规则建成功、评估每分钟 error、永不触发；②多①少 ⇒ 前端选不到（能力静默消失）；
④多①少 ⇒ 用户选得到、保存 400；⑤与枚举不同步 ⇒ 错误文案给出的"允许清单"是错的（引导用户去改一个合法值）。
现有注释"与后端白名单对齐"是**一个没有任何判据支撑的承诺**（b411 教训：判据钉错形状 = 缺陷的合格证；
这里是"注释声称对齐 = 没有判据"）。

### 落法

- 枚举即唯一事实源：`ALL`/`as_str`/`parse`/`names`（`：99` / `:152`），`metric_value` 与
  `collect_system_metric` 改为按枚举穷尽匹配（`:985` / `:1124`）——新增变体不实现即编译失败。
- 错误文案参数化：`comparator_invalid` 改为 `仅允许 %{allowed}`，`allowed` 由 `AlertComparator::names()`
  派生（`locales/zh-CN.yml` / `en-US.yml`），文案不再自带一份清单。
- 跨端契约锁 `frontend_options_match_backend_allowlist`（`:1509`）：读
  `../stepby-vue/src/views/monitor/alert/index.vue`，断言两个下拉的 `value` 序列与
  `AlertMetric::ALL` / `AlertComparator::ALL` **顺序一致**；并断言 zh-CN / en-US 两档语言包里
  每个指标、每个比较器都有标签（否则下拉显示原始键）。
  **独立仓构建**（只 fork `stepby-axum`，无 `stepby-vue` 目录）时**跳过并打印原因**——
  不把"没检查"伪装成"检查通过"。

### 变异实证

| 变异 | 结果 |
|---|---|
| 前端 `metricOptions` 末尾加一条 `gpu_usage` | 契约锁红：`前端指标下拉必须与 AlertMetric::ALL 集合相等（顺序也一致）` |
| 删掉 `failed += 1` | 形状锁红：`失败计数必须恰好一处自增` |

还原用 `cp` 备份 + `touch`（不用 `git checkout --`，避免连带撤掉未提交修复；且 `mv` 会把 mtime
带回变异前让 cargo 复用变异产物）。

## 四、同类横向检索（AGENTS 铁律 3，四维逐条判定）

| 维度 | 检索键 | 命中点 | 判定 |
|---|---|---|---|
| ① 同一判据 | 全仓 `_ => false` | `ai/service.rs:747`（列值解码缺省）、`common/clear_fields.rs:109`（字段清理谓词）、`common/features.rs:101`（能力位默认关）、`middleware/export_gate.rs:142` | **不同**：四处的"未知 ⇒ false"是**安全缺省**（关能力 / 不清字段 / 门槛不放行），不存在"配置写错 ⇒ 永不触发且无信号"的形态 |
| ① 同一判据 | 其它 `const VALID_/ALLOWED_` 白名单 | `flow_graph.rs:208`、`ssrf.rs:40`、`monitor_cache_handler.rs:30`、`sys_frontend_error_service.rs:40/51/53`、`sys_http_debug_service.rs:51` | **不同**：这些都是**过滤/校验**型（未知值被丢弃或 400），无"白名单驱动行为"的第二份实现；`ALLOWED_METHODS` 7 项全部能被 `reqwest::Method` 解析，分派不经过 `match` ⇒ 无分叉面 |
| ② 同一入口 | `AlertEvalOutcome` 的构造/匹配点 | 仅 `sys_alert_service.rs`（`:1285` 构造、`:1204` 匹配）+ `scheduler/mod.rs` 的 `did_work()/message()` | 已一并适配（`failed` 进入构造与摘要；调度器无需改动，`did_work` 语义不变） |
| ② 同一入口 | `metric_value` / `evaluate_all` / `evaluate_one` | 手动评估 `evaluate_one` 与定时 `evaluate_all` 共用 `evaluate_rule_detailed` | 收敛点唯一 ⇒ 两条入口同时获得显式失败（真机两条都验证过） |
| ③ 同一渲染分支 | 前端两个下拉 + 两档 i18n 标签 | `alert/index.vue:397/408`、`locales/{zh-CN,en-US}/monitor.ts` | 已由契约锁覆盖（含顺序与标签存在性） |
| ④ 共享工具调用方 | `AlertEvalStats` / `AlertEvalOutcome` / `AlertMetric` / `AlertComparator` | 本模块 + scheduler 分支 + 11 条单测 | 全部通过（`cargo test --lib sys_alert_service` 11/11；全量 2913/0/1） |

## 五、验证矩阵

| 项 | 命令 | 结果 |
|---|---|---|
| 受影响单测 | `cargo test --lib sys_alert_service` | **11 passed / 0 failed** |
| 全量 libtest（改共享类型 + 文案） | `cargo test -j 4 --workspace --lib`（门禁 `libtest`） | **2913 passed / 0 failed / 1 ignored**（359.40s）；提交前在**最终字节**上再跑一次：**2913/0/1**（358.16s） |
| 受影响门禁 | `run-gates.py --only eol --only fmt --only clippy` | **PASS 4 / FAIL 0**（clippy 首轮红两处：`assert_eq!(…, true)` 的 `bool_assert_comparison`、`fn_body(&src, …)` 的 `needless_borrow`——`include_str!` 已是 `&str`；改后复跑绿） |
| 文档面门禁 | `--only doc --only md --only link --only prettier --only eslint` | PASS（同批 19/1/1，唯一 FAIL 即上述 clippy，UNRUN `docdelta` 为提交前判据、设计内） |
| 行尾 | `python scripts/eol_discipline.py` | `[OK] 三仓工作树/索引行尾全部等于 .gitattributes 声明`（编辑工具把 5 个文件整篇写成 CRLF，已按声明归一） |
| 探针残留 | `sys_alert_rule` 中 `b414probe%` | **0 条**（规则 383/384 经产品 `DELETE /monitor/alert/{id}` 物理删除，非 SQL 直删） |

## 六、非缺陷登记（逐条取证，不留挂账）

| 现象 | 取证 | 判定 |
|---|---|---|
| `/metrics` 无 token 可访问 | `GET /metrics` → 200；`config_schema.rs:89` 有 `monitor.metrics_token`，`health.rs:300` 仅在配置非空时校验 `Authorization`，文档写明"生产建议配置 token 或反代限源" | **设计内**（可选鉴权 + 部署侧收口），非缺陷 |
| 打 200 条不存在路径后 `/metrics` 行数 +24（非 +200） | 指标里 `grep -c nonexistent` = **0** | **非缺陷**：未匹配路径归一到固定标签，基数不随路径值增长 |
| 长跑 RSS 从 78MB 阶跃到 116MB 后空闲 60s 不回落 | **两个独立进程窗口**：<br>① 30 轮窗口：`74.6 → 77.8 → 79.1 →(阶跃) 117.0 → 121.7 → 83.8MB`——到第 30 轮**自己回落到 83.8MB**（峰值 121.7MB，极差 45.9MB，非单调）；<br>② 50 轮窗口（同进程续跑）：`116.5MB → 107.4MB（−7.8%）`，104~107MB 平台震荡；<br>两窗口全程 `available_permits` == 声明容量、`/metrics` 基数不增长、**零非 200** | **非泄漏**：Windows 堆是阶跃式（arena 不够时一次性向 OS 要一大块，也可能整体归还），线性斜率会把"阶跃 + 回落"误判成"持续泄漏"——判据已改为"后半窗均值相对前半窗 < 10%"（`_scratch/b414_soak2.py`） |
| 开轮全电池有 2 条 FAIL（`eolsynth`/`eolcheck`） | 电池 1658s 跑到行尾门禁时，本轮正在用编辑工具写文件（整篇 CRLF）；最终字节上 `run-gates.py --only eol --only fmt --only clippy` → **PASS 4 / FAIL 0** | **非缺陷**：编辑期中间态，最终字节已归一（`eol_discipline.py` `[OK]`） |
| 探针首版报「每轮 1 个非 200」 | 逐端点复测：`POST /monitor/operlog/verify-chain` → **405** | 探针方法错（该路由是 GET），非产品缺陷；探针已改 GET 后 0 非 200 |
| 首版长跑判据判 FAIL（增长 32% / 斜率 2029KB/轮） | 基线取在"刚登录、还没预热"的时刻，且用线性斜率判阶跃 | 判据口径错（预热被当成泄漏、阶跃被当成线性），已改为"预热 5 轮丢弃 + 后半窗漂移" |

## 七、收尾

- **挂账：无**。两条立案均已落地并有可证伪判据 + 变异实证 + 真机 before/after。
- 本轮未动共享工具（`common/*`），但改了服务层类型与 i18n 文案 ⇒ 已跑全量 libtest。
- 下一轮（b415）建议方向：实时通道的"公告已读状态"跨端一致性、以及告警通知链路的失败重试面
  （`sys_msg_send_log` 的 `retry_count/max_retry_count` 与告警 `claim_fire` 的静默期交互）。
