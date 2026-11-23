# 质量批次 b217 台账（2026-11-20）— 门禁假绿根治 + e2e 判据交叉验证 + 前端竞态接线

> **⚠️ 一号两账辨析（b278 补记）**：批次号 `b217` 在仓内有**两份**台账，起点与立项完全不同：
> - **本份（11-20，起点 `504d302`）**：主题为 stripTests 声明形、PATCH 假绿、iflet 假绿、前端竞态接线；
> - 另一份 `quality-batch-217-2026-11-21.md`（起点 `cb35bbf`）：主题为 G1 词法 / G2 TOML / G3 CJK / F1 水印 / F2 脱敏 / A1 字段长度 / B1 钉钉。源码注释里的 `b217 F1/F2/A1/B1` 均指**后者**，按本份检索会找不到。
>
> 成因是历史 compaction 期的编号混乱（本应顺延为 b227）；因 32 处源码注释与多条 git subject 已引用 `b217`，重命名会破坏既有引用，故保留文件名、在此显式辨析。读者按 Finding 编号定位时务必先看两台的立项清单。

> **起点**：b216 完整收口（根仓 `504d302`，axum / vue gitlink 一致），三仓 tracked 干净、
> 无 stash、悬挂 red=[]。十轮全量断面在 b204 跑过（全绿），b205–b216 为增量轮。
> 本轮 b217 增量轮（按用户约定只测变化面）。
>
> **⚠️ 会话状态说明**：本会话起点在多次 compaction 期间由 b204 推进到 b216；四路深审基于
> b216 当前代码库独立取证，本轮 6 项立项在 b205–b216 台账中均无覆盖（stripTests 声明形 /
> F132 / PATCH 桶口径 / iflet 字符串 / windowOpen 站点级 / alert handleEvaluate 均为新发现）。
>
> **起点门禁快照**：gatesynth / eolcheck / dbsynth / senitsynth / tenantsynth / dbstate / sensit /
> tenant 全 PASS（快速把），无真红。
>
> **方案分析纪律**：四路深审并行只读（后端 / 前端 / 门禁 / e2e 判据），主审逐条回码取证
> 不采信描述；每条候选先做变异实证确认"当前可构造假绿 / 真实缺口"，再选更优方案落地；
> 落地项必带可证伪测试 + 双向变异实证 + 同类横向检索四维度收口。

## 0 四路深审裁决总览

| 来源 | 结论 | 主审裁决 |
|---|---|---|
| 门禁 agent | 2 S1（tenant-audit stripTests 声明形截断、db_state 空库 fail-open）+ P2（PATCH 口径、iflet 字符串、run-gates 143） | stripTests / PATCH / iflet 立项；db_state 实测证伪（空库 EXIT=1 非零、缺表 EXIT=2 已 fail-closed），run-gates 143 需外部包装触发⇒挂账 |
| e2e 判据 agent | P1 F132 双假绿 + P2 recordSkip 统计口径 | F132 立项（实验坐实）；recordSkip 动摇全量通过数读数⇒挂账 |
| 前端 agent | 无 P0/P1，P2 alert handleEvaluate 竞态+并发闸 | 立项（同族漏网，守卫当场抓出 await 时序错误） |
| 后端 agent | P1 候选：报表数据集 SQL 跨租读 | 真缺陷（AI 路径强制谓词 vs 数据集无谓词，判据分歧），但需 SQL 执行链重构 + 全量验证⇒P1 挂账，不交付半成品 |

**主审独立取证（不采信 agent 描述）**：
- 三个假绿用最小实验当场坐实：stripTests 声明形截断（`out.includes('another_prod')=false`）、
  F132 双假绿（`tagOk===null?true` 与 `Array.isArray([])` 均 true）。
- **证伪 agent 推测**：db_state "空库 fail-open" 实测 EXIT=1（未捕获 `OperationalError`，非零），
  "缺 sys_rate_limit 表 fail-open" 实测 EXIT=2（缺表时其它检查先 FATAL）——两条推测均不成立，
  只保留"异常未归类为 FATAL"这一可靠性小缺口（本轮不单独立项）。
- 后端 P1 回码确认数据集 `tenant_id = operator_tid`（租户私有）、`ensure_access` 只校验数据集
  行归属、SQL 用参数绑定（tenant 值不在 SQL 字面里）⇒ 真跨租读，但修法须动 SQL 词法 +
  三方言 + 参数协同，非增量轮可安全落地。

## 1 门禁 S1：tenant-audit stripTests 声明形截断假绿

### 1.1 根因
`scripts/tenant-audit.mjs::stripTests` 旧实现 `lines.slice(0, 第一个逐字符等于 #[cfg(test)] 的行)`。
对**块形** `#[cfg(test)] mod X { … }` 正确（整块是测试码），但**声明形**
`#[cfg(test)] mod X;` 之后的所有生产码被整段砍出 R1/R2/R5/R8/R9 采集面——与 `prod_face.prod_spans`
在 b89 修过的是同一族缺陷，JS 侧未收敛。

### 1.2 修法与更优方案取舍
- 弃"花括号配平砍整块"：实测 `api_contract_guard.rs` 的测试模块因字面量花括号在 139 行就
  提前归零（模块实际到文件末闭合），提前闭合会把**测试模块内的函数**漏进采集面 ⇒ 误报。
- 采用**最小精确修复**：声明形只砍"属性行 + 声明行"两行，块形仍砍到 EOF（安全方向：
  测试样本本就不该进采集面）。方向纪律：认不出形状不截断（多算比漏算安全）。

### 1.3 验证
- selftest 61 条双向判据全绿，含 4 条新增反控（声明形后生产函数仍在、块形仍砍、真实
  api_contract_guard.rs 测试模块函数不漏进面）。
- 真实门禁 PASS、候选 8 条与基线一致（R6=1、R8=7；修复只扩大采集面，未新增真候选）。
  过程中第一版"花括号配平砍整块"曾误报新增 1 条 R1（`api_contract_guard.rs::fn_item_ranges`），
  回码确认它是**测试模块内的函数**、属误报，据此改为"块形仍砍到 EOF"消除误报。
- **双向变异**：禁用声明形分支回退旧实现 ⇒ selftest 精确变红（`声明形只砍属性+声明两行…`），
  还原全绿。

## 2 e2e P1：F132 生效角色双假绿

### 2.1 根因（实验坐实）
`main.mjs:32285/32289` 的 ③ 判据 `tagOk === null ? true : tagOk` 与 `32322-32326` 的 ④ 判据
`Array.isArray(apiRow.roleIds)`：前端角色下拉加载失败时 `roleIdSelected` 恒 null，③ 无条件记
true、④ 对空 `roleIds` 记 true——"角色根本绑不上"这个真产品缺陷被两条判据同时洗绿。
根因是"测试验证的是测试自己造的状态（Node 侧直连 API 成功）而非真实用户行为（浏览器侧下拉
可选可绑）"。

### 2.2 修法：两条独立通道交叉验证
- 引入 `apiRoleCount`（Node 侧 API 真实返回的角色数）作为"能否合法跳过"的唯一佐证；
- 引入 `optOk`（浏览器侧下拉是否真出现选项）+ `roleIdSelected` 作为"用户是否真绑上"；
- ③ 只有 `apiRoleCount === 0`（API 确认无角色）时才允许跳过记 true；有角色却没选中 ⇒ 判红；
- ④ `roleIdSelected=null` 时只有 API 确认无角色才允许空绑定，否则判红。

### 2.3 验证
- 5 组合成样本（正控选中/API无角色合法跳过、反控下拉失败但 API 有角色/API 异常未拿到）+ ④
  3 组全部符合期望；`node --check main.mjs` 语法 OK。
- **同类横向检索**：全 e2e 搜 `=== null ? true` / `Array.isArray(...Ids)`，唯一另一处
  `main.mjs:27583` 带 `.includes(targetRoleId)` 佐证、非假绿，无需改。

## 3 门禁 P2：PATCH 敏感写路由口径漂移

`sensitive_route_audit.py` 的 `WRITE_METHODS` 含 PATCH，但 7 个 `SENSITIVE_BUCKETS` 硬写
`("POST","PUT","DELETE")` ⇒ PATCH 敏感写路由过第一关却被每桶拒绝、永远进不了 gaps（假绿）。
修法：把方法集合抽为单一常量 `WRITE_METHODS`，7 桶全部引用它（消除两处口径漂移）。
selftest 加 PATCH 合成正控（`.route("/zz/synth/unlock/patch/{id}", patch(h))` 必须进 gaps）。
**双向变异**：桶方法改回硬写 ⇒ PATCH 断言变红、还原全绿。真实读数仍 0 gap（SCIM 的 2 条
PATCH 不命中敏感桶，不误报）。

## 4 门禁 P2：iflet_ok LOUD 判据被字符串字面量骗过

`iflet_ok_scan.py::_block_is_loud` 旧实现 `LOUD.search(code_of(line))`，而 `code_of` **保留字符串
内容**（b193 故意如此）⇒ else 块里 `let m = "log:: failed";` 被当成"有可观测出口"放过静默 Err。
修法：复用公共单一事实源 `lib.rust_lex.rust_mask_noise`（config_parity / pg_placeholder 已用）
把整个 else 块的字符串/字符/raw/注释全置空格后再搜 LOUD。
selftest 加双向（字符串 `log::` 不算出口必报、真 `tracing::warn!()` 仍合法不报），23 条全绿、
真实门禁 PASS。**双向变异**：回退 code_of ⇒ 字符串反控变红、还原全绿。

## 5 主审自发现：windowOpenNoopener 文件级 opener 检测（b204 引入的弱点）

b204 建的 `windowOpenNoopener.guard.test.ts` 用 `hasExplicitOpenerClear(整份 code)` 判条件豁免：
登记文件 `printTable.ts` 若新增第二个 `window.open`，第一个站点的 `opener=null` 会误豁免第二个
（文件级假绿）。修法改为**站点级责任区**：每站点取 `[本站点, 下一个 window.open)` 区间，只用它
自己后面的 `opener=null`；`hasExplicitOpenerClear` 放宽为任意标识符 `.opener = null`（接收者
变量名无关）。测试加双站点反控（A 有 opener=null、B 没有 ⇒ B 必报）+ 正控（两站点都断开 ⇒
都豁免）+ 刀口活性改为全文件适用。7/7 全绿、**双向变异**（退回文件级）反控变红、还原全绿。

## 6 前端 P2：alert handleEvaluate 竞态 + 重资源连点

`views/monitor/alert/index.vue::handleEvaluate` 是"行级异步取数 → 写 evaluateResult → 开结果
弹窗"的 disclosure，同时逃出两把守卫：无 `createLatestGuard` 时间线（与 job/handleView b197 同族
漏网）、无行级并发闸（`evaluateAlert` 是服务端 `alert:evaluate` 资源闸 permit 2 覆盖的重端点）。
修法：
- 独立 `evaluateDetailGuard`（与列表/启停闸分离）+ 独立 `useRowActionGuard`（按 row.id 挡同键）；
- `invalidate()` + `begin()` **在任何 await 之前**（守卫当场抓出初版把取票放进 `await guarded()`
  内 ⇒ 票序与点击序相反的错误，已修正）；
- `.then` 落地前 `isCurrent(ticket)` 判票；按钮绑 `:loading` 反馈。
- 把 `handleEvaluate` 补进 `latestRequest.guard.test.ts` 的 WIRED_TARGETS 承诺面（同类横向：
  否则修一处仍漏同类）。守卫 33 函数承诺面全绿、**双向变异**（删 isCurrent）精确变红。

## 7 后端 P1：报表数据集 SQL 跨租读（P1 挂账，如实登记）

### 7.1 缺陷（回码取证，真缺陷）
- AI NL2SQL 路径 `ai/sql_guard.rs::guard()` 对 `caller_tid != 0` 逐表强制 `tenant_id = tid` 谓词；
- 数据集设计器路径 `common/dataset_sql.rs::validate_select_template` 只校验只读/单语句/无 UNION
  子查询/无注释，**不强制任何 tenant 谓词**；
- 执行侧 `report_dataset_service.rs:509-534` 参数绑定后直接 `query_all_raw`（无 RLS、无行级
  过滤），`ensure_access(m.tenant_id, operator_tid)` 只保证"租户只能预览自己的数据集"行归属，
  不约束数据集内 SQL 的读面；
- 数据集 `tenant_id = operator_tid`（租户私有）⇒ 租户管理员开 designer=full 后写
  `SELECT * FROM sys_user` 可读全平台用户 PII（姓名/手机号），突破多租户隔离。

### 7.2 为何本轮挂账而非交付半成品
- 触发需三层开关显式下放（平台 config `report.designer=full` → 租户套餐 features → 角色
  `report:dataset:edit`），默认 off，非开箱可用；
- 正确修法须把 `tenant_filter_matches` 从"字面数字谓词"扩展到"参数绑定后的占位符谓词"，
  并与三套方言、多表别名、平台数据集（tid=0 全平台报表合法）、看板运行链路协同——是完整
  子系统设计，需配套全量 e2e 与存量数据集迁移策略；
- 本轮是增量轮（十轮全量在 b204 跑过），在无法全量验证的前提下改 SQL 执行链有破坏合法
  报表的实质风险。按"保证每个业务流程跑通"纪律，如实登记 P1 挂账，列出完整落地方案，
  供下个十轮全量节点连同数据集迁移一并执行。
- **落地方案（供下轮）**：`sql_guard` 暴露 `enforce_tenant_predicate(sql, refs, tid)` 供 AI 与
  数据集共用（单一事实源）；preview 执行前对 `operator_tid != 0` 强制每表谓词，服务端注入
  `tid = m.tenant_id` 且客户端 params 不可覆盖；保存模板时同判据 fail-closed；配三方言正
  控/反控单测 + 全量数据集链路 e2e。

## 8 判定不落地 / 挂账（逐条回码取证）

- **db_state 空库/缺表 fail-open**：实测空库 EXIT=1（未捕获 `OperationalError`）、缺
  `sys_rate_limit` EXIT=2（其它检查先 FATAL），agent 的 fail-open 推测被证伪；仅余"异常未
  归类为 FATAL（EXIT 2）"这一可靠性小缺口，本轮不单独立项。
- **run-gates 143**：外部 `timeout` 杀进程才产生 143，本仓无人给子进程设 `timeout=`，属观察
  项；不因无法在当前仓库构造而放宽三态语义。
- **recordSkip SKIP 计入 passed**：main 通过数含 SKIP 与 deep 三态口径不一致，但 SKIP 不算
  FAIL 是三态设计本意（退出码未洗绿），改口径会动摇 b204 全量 1498 PASS 的读数⇒挂账。
- **后端 P2（preview 回写 columns_meta、SCIM externalId 索引）**：既有架构/影响有界⇒挂账。

## 9 同类横向检索汇总（全局铁律四维度）

| 维度 | 检索键 | 命中与判定 |
|---|---|---|
| ① 同一判据 | `stripTests` / `#[cfg(test)]` 截断点 | 全仓 JS 侧唯一入口已修；Python 侧 prod_face.prod_spans 是正确同源口径（块/声明分形） |
| ① 同一判据 | `LOUD.search(code_of(...))` | iflet_ok 唯一判定点已修；抹字符串复用 lib.rust_lex 单一事实源 |
| ② 同一入口 | `Array.isArray(roleIds)` 判绿 | 唯一另一处 main.mjs:27583 带 `.includes(targetRoleId)` 佐证⇒非假绿 |
| ② 同一入口 | 写方法集合 | sensitive_route 7 桶硬写已统一为单一 WRITE_METHODS 常量 |
| ③ 同一渲染分支 | `window.open(_blank)` opener 断开 | 唯一守卫已改站点级；printTable 是唯一豁免登记站点 |
| ④ 共享工具调用方 | `createLatestGuard` 承诺面 | alert handleEvaluate 已补进 WIRED_TARGETS；33 函数承诺面全绿 |

## 10 验证与终态

| 项 | 结果 |
|---|---|
| 双向变异实证 | 6 项全部变红-还原绿（S1 声明形 / F132 / PATCH / iflet 字符串 / windowOpen 站点级 / alert 判票） |
| 门禁变化面 | tenantsynth / tenant / senitsynth / sensit / ifletsynth / iflet / gatesynth / eolcheck 全 PASS |
| assertscan | PASS（146s，扫 main.mjs 无问题） |
| 前端 vitest | windowOpenNoopener + latestRequest.guard 17/17 绿 |
| vue-tsc | 类型债持平 0（探针 2 条命中=类型面活） |
| EOL/编码 | 所有改动文件 CRLF=0、无 BOM |

**提交**：三仓按文件 add、UTF-8 无 BOM、避免悬挂提交。

```
stepby-vue：01a2cd3  fix(b217): close tenant-audit stripTests and e2e role-binding false-green gaps
stepby-axum：无代码改动（沿用 b216 起点 4548a73）
根仓：       298fefd  fix(gates,b217): close stripTests/PATCH/iflet false-green gaps + ledger
```

**悬挂归档**：vue lint-staged WIP `5d4a407` 与最终提交 `01a2cd3` 逐字节一致（diff 为空、
本次 prettier 未改格式），已带证据登记、复检 red=[]。
