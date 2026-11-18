# 质量批次 b195 台账（2026-11-18）— 增量深审修复轮

> **起点**：b194 完整收口，三仓干净、无 stash、无新增悬挂（red=[]）、Redis 在线（PONG）。
> 本轮开始时工作区已有 b195 半成品（三仓未提交改动），先核验完整性与方向，再补新增深审
> 发现，全部落证伪测试与增量验证。用户强指令"只测变化面、每十轮一次全量" ⇒ 增量深审修复轮，
> 全量断面仍属 b180（本轮按要求不跑全量浏览器 e2e / 全量 vitest）。
>
> **方案分析纪律**：每项先回码取证（符号存在 + 触发链 + 用户可见后果），再问"有没有更优解"，
> 所有落地项必带可证伪测试 + 变异实证；驳回项逐条给出回码依据，不凑数。

## 0 取证方法

- 核验起点半成品：逐段读 diff，确认每个改动方向正确、级联完整、判据收口到单一事实源。
- 三路 Explore agent 并行只读深审（后端 / 前端 / 门禁 e2e），带 b194 排除清单 +
  "所引文件:行号必须亲眼确认"纪律；主审对每条回报再回码复核。
- 门禁自检基线改动前先跑（run-gates selftest 74、page-state selftest 217、
  e2e_assertion_scan/iflet/rust_hygiene/prod_face 四把 selftest 全绿）。

## 1 落地项（每项含级联 + 可证伪）

### 1.1【P1·后端·起点半成品】data_rule save 主体 upsert 与角色绑定非原子

**根因**：`service/data_rule_service.rs::save` 主体 upsert 走 `self.db` 自动提交，角色绑定
`set_role_bindings` 另起事务，二者不在同一事务。绑定写失败时主体已落库 ⇒ 无绑定孤儿规则
（永不生效、重试又建一条重复规则），且 save 返回 Err 后用户看不到已产生的半成品。

**修法（起点半成品，本轮核验 + 证伪）**：`save` 顶部前置归属校验（事务外、不占写锁）之后
`self.db.begin()`，`am.insert/update` 与 `Self::set_role_bindings(&txn, ...)` 共用 `&txn`，
末尾 `txn.commit()`。`set_role_bindings` 收泛型 `C: ConnectionTrait`，既能吃事务连接也能吃
普通连接，职责单一无重复逻辑（与 `remove()` 的软删+清绑定单事务同口径）。

**级联**：`ConnectionTrait` 导入补齐；`set_role_bindings` 唯一调用点已随签名更新（grep 确认）。
**证伪**：`integration_tests/data_rule.rs` 新增
`test_data_rule_save_rolls_back_body_when_binding_write_fails`：SQLite `BEFORE INSERT` 触发器
注入绑定写 ABORT → save 返回 500 且主体行数=0。对照用例先证"无注入能成功"，排除校验失败
的假阳性。变异（把绑定写改回 `self.db` 且不 commit 事务）后该用例变红——旧形态下主体写与绑定
写分属两连接，SQLite 池在事务持连接时二次取连失败（503），从另一角度证明单事务是必需的。

### 1.2【P1·前端·起点半成品】三处手写列表/详情竞态（后发先回）

同族 b191/b194，本轮把 `createLatestGuard` 原语接到三处此前漏网的站点：

1. **operlog 归档锚点列表**（`monitor/operlog/index.vue`）：`loadArchiveList` 加 `archiveGuard`，
   弹窗内快速翻页时旧响应不得覆盖 `archiveRows/archiveTotal`，也不得把用户已关的弹窗重新
   打开、不得用旧请求的 loading 关掉新请求的。证伪：`archiveRace.test.ts` 3 例（旧页后到/
   旧响应不得重开弹窗/正控）。
2. **dataRule 列表**（`system/dataRule/index.vue`）：`load` 加 `loadGuard`，票在第一个 await
   之前取、每个落地处（写行、写错误、递归翻页、finally）逐一判票；同时把
   `pageAfterEmptyResult` 补上第 4 参 `size`（b132 口径，深链大页码一次性收敛到末页，避免
   逐页 -1 连发上千请求）。证伪：`dataRuleRace.test.ts`。
3. **dept 详情身份**（`system/dept/index.vue`）：`handleAdd/handleUpdate` 在第一个 await **之前**
   取 `detailGuard` 票，树到达顺序不再决定"看的是哪条详情"；树暂存 `pendingTree`，仅在新票
   判票块内落地 `deptOptions`，先点 A（树慢）后点 B（树快）时旧树不覆盖 B 弹窗的下拉。
   **不改 `loadDeptOptions(): Promise<boolean>` 公共形状**（b133/b134 两把静态锁按该形状取
   判据，塞进 WIRED_TARGETS 会逼页面把树写进 `.then` 块导致两把锁转红）。
   证伪：`deptRace.test.ts` 3 例（旧树后到只开 B/树失败不开表单/正控）。

**级联**：`latestRequest.guard.test.ts` 补 dept 不入 WIRED_TARGETS 的理由注释（形状不匹配，
行为测试已覆盖，避免后人误纳）。

### 1.3【P1·门禁·起点半成品】四把门禁采集面/判据加固

1. **prod_face::workspace_prod_rust_files**（`scripts/prod_face.py`）：`prod_rust_files(root)` 只扫
   `root/src`，而 stepby-axum 是 workspace，两个成员 crate 源码在 `governance/src`、`migration/src`
   ——从未进 iflet_ok / rust_hygiene 两把零容忍门禁。新增 `workspace_crate_roots` 从 Cargo.toml
   用 `tomllib` 派生全部成员（显式 + glob，尊重 exclude，手抄会随新成员腐化），逐成员 fail-closed
   （src 缺失/面空 ⇒ FATAL，不因整体面够大掩盖成员消失）；根 crate rel 保持 `src/...` 使既有
   定性豁免不失效，成员 rel 带目录前缀防撞名。两把下游 `scan_crate` 改吃新面。
2. **e2e_assertion_scan 逐 kind 棘轮 + strict 面**（`scripts/e2e_assertion_scan.py`）：旧基线对账只比
   `total`，"修一处 literal-true + 新增一处 pw-pseudo-in-dom"能让 total 不变假绿；且后者能产出
   却不在 strict bad 元组。新增 `baseline_problems` 逐 kind 对账（老快照无 by_kind 时退化为只比
   total）、`STRICT_BAD_KINDS` 纳入 pw-pseudo-in-dom、`strict_bad_count` 单一事实源。
3. **run-gates env_absence 窄路 disqualifier**（`scripts/run-gates.py`）：旧实现只对 blocks 路查内容
   黑名单，tail 窄路（helm/nginx 无分块）只看标记 ⇒ 一条同时带 docker marker 与 assertion 的
   真失败行被洗成"环境缺位⇒本轮不作数"。抽 `_has_disqualifier` 单一判定，窄路前置全局黑名单。

**证伪**：prod_face selftest 45 条双向（含真实 workspace 正控：governance/migration 必须进面 +
成员消失 FATAL）；iflet/rust_hygiene selftest 各含端到端回归锁（成员 victim 必被抓，退回单源
精确红）；e2e_assertion_scan selftest 含"total 不变但 kind 恶化必须红"；run-gates selftest 含
"单行同时带 marker+assertion ⇒ None"。

### 1.4【P1·门禁·本轮新发现】env_absence 第三路 fail-open（tail 失败行被丢弃）

**根因（gate agent 报 + 主审回码 + 运行复现）**：契约②写"内容黑名单全局优先"，但 1.3(3) 只补了
窄路。第三条漏路：输出同时有①第一个块之前（tail 区）一条带 disqualifier 的 ✘/失败：行、
②一个**可归因 UNRUN** 的 docker/redis 块时，旧实现 blocks 路判 UNRUN，而 tail 在首个块边界被
`tail = []` 清空，那条真失败行被整个丢弃 ⇒ 真断言失败被洗成"本轮不作数"。

**方案分析**：可选 (a) 在块边界不清空 tail 而另存 preamble；(b) 前移到两路之前扫全文失败标记行。
选 **(b)**——与窄路 `bad` 同口径（只查带 `_FAILURE_LINE_RE` 标记的行，不查 preamble 普通文案，
避免把测试名里的 "assertion" 误当真失败），`_has_disqualifier` 仍是唯一事实源，不新增状态。

**修法**：`env_absence` 在 blocks 黑名单检查后、两路归因前，扫全文失败标记行
`all_failure_lines`，命中 disqualifier 直接 None。
**证伪**：新增 `_ENV_TAIL_DISQ_WITH_UNRUN_BLOCK` 夹具 + 2 条 selftest（真失败必 None / 正控
同形状无 disqualifier 仍归因 docker）。变异（把新检查改成 `if False`）精确只红这 1 条。

### 1.5【P1·前端·本轮新发现】JobStatsPanel 切换统计天数竞态

**根因（frontend agent 报 + 主审回码确认）**：`monitor/job/JobStatsPanel.vue` 的 `load()` 被
`el-select @change="load"`（切 7/14/30 天）和手动刷新共用，但只用 `loading` ref、没有 latest
guard。先发的旧请求响应晚于新请求到达时，旧响应仍写 `stats.value`（下拉写着 14 天、统计卡
却是 7 天的数据），并改写 `loadError` 与 finally 里的 `loading`。

**修法**：`createLatestGuard`，票在第一个 await 之前取，try/catch/finally 三个落地处逐一判票；
空载荷分支（b133 规则②）与 catch 保留旧统计（b109 分岔）的既有语义不变。
**证伪**：新增 `JobStatsPanelRace.test.ts` 3 例（旧 7 天响应后到仍显示 14 天 / 旧失败响应后到
不重新点亮 loadError / 正控成功与失败保留旧统计）。变异（去掉 `begin`/`isCurrent`）精确红 2 条，
正控仍绿。

## 2 验证（变化面，本轮增量）

| 判据 | 读数 |
| --- | --- |
| cargo check --workspace --all-targets | EXIT=0 |
| cargo clippy --workspace --all-targets -D warnings | EXIT=0 |
| cargo test --lib data_rule（定向） | 11/11（含新增事务回滚用例） |
| cargo test --workspace --lib | 2375 passed / 0 failed / 1 ignored |
| data_rule 事务修复变异实证 | 退回旧形态后回滚用例精确红 |
| 前端竞态定向 vitest | 21/21（18 起点半成品 + 3 本轮新增） |
| JobStatsPanel 变异实证 | 去守卫精确红 2 条，正控绿 |
| vue-tsc / eslint / prettier（改动面） | 全 EXIT=0 |
| run-gates --selftest | 76/76（74 + 本轮 2 条第三路断言） |
| run-gates 第三路变异实证 | 新检查改 False 精确红 1 条 |
| page-state-selftest | 217/217（含 searchRenders 9 条） |
| e2e_assertion_scan --selftest / --strict --baseline | EXIT=0 / 0→0 |
| iflet_ok / rust_hygiene --selftest + 真实树 | 全 EXIT=0（面 556 文件） |
| prod_face --selftest | 45 条双向 EXIT=0 |
| config_parity_scan --gate / eol_discipline | EXIT=0 |
| md_table_guard / tenant-audit --full --gate | EXIT=0（租户审计 567 文件/候选 8、无新增） |
| py_compile（5 个改动脚本） | EXIT=0 |
| 悬挂审计 | 无新增不可达提交；vue 5 枚均为已定性归档件 |

**浏览器面 e2e 跳过**：本轮改动为前端组件（挂载单测覆盖）+ Python 门禁脚本，嵌入式产物未变，
按"只测变化面"指令不跑 1 小时+ 全量浏览器 e2e。全量断面仍属 b180（下批十轮节点补跑）。

## 3 判定不落地 / 挂账（逐条回码取证）

- 【后端 agent】未报新的可立项缺陷——已覆盖面（SharedStore 双档/resource_gate/WebHook
  build?/governance 治理顺序/menu_ids 三态/一次性迁移 Err 中止/时间口径）均有既有防护，
  主审抽查 3 个 service 的"先查后写"事务边界，仅 data_rule 一处缺口（已在 1.1 落地）。
- 【前端 agent 其余候选】health 页切换、TenantDomain DNS 失败两条回码：前者失败态可见且
  有重试、后者 fail 自然点错误态，非"可证伪的用户可见错误数据"，驳回不凑数。
- 【门禁 agent 其余候选】STRICT_BAD_KINDS 已与 scan_text 产出 kind 全量比对无遗漏；
  synth carrier ④-B 覆盖全部 --selftest 派发点；基线结构对账除 e2e_assertion_scan 外
  其余门禁本就没有 by_kind 结构可比（不强加），驳回。

## 4 悬挂提交分析（用户明确要求）

三仓 `git fsck --dangling --no-reflogs` 审计：**根仓 0 / axum 0 / vue 5**，无新增不可达提交。
vue 5 枚全部在 `dangling-audit-baseline.json` 的 dispositions 有逐枚定性（树哈希尺/归档包装
试错作废件），审计脚本判 `✅ 无新增不可达提交`。**结论：无需要合并处理的悬挂提交**——
它们都是历史 lint-staged WIP 的归档包装件，内容已由 dispositions 证明无独有信息，按既定
"只定性、不做不可逆 gc"口径保留。

## 5 提交与门禁数（终态）

- **提交**：axum `89df28e`（事务原子提交）/ vue `8d4c4b0`（竞态守卫与 fail-closed，12 文件
  813 插入）/ 根仓 `（本条提交后回填）`（5 门禁脚本 + b195 台账 + 双 gitlink + 悬挂基线）。
- **lint-staged WIP**：vue commit 留备份 `72ccbc3`；树哈希尺定性——WIP^{tree}=6720ce6 与
  提交后 HEAD^{tree}=7c5ee6a 仅差 `deep-e2e.mjs` 一处 prettier 对 import 的折行（8 插 1 删、
  纯格式无语义），无独有内容。归档包装 `5978c9`（父 e8244b6+72ccbc3、树=HEAD 7c5ee6a）并入
  `refs/archive/lint-staged-backups`；dispositions 143→144、archived 133→134、tip→5978c9，
  悬挂审计 red=[] 无新增，无不可逆清理。
- **门禁数**：run-gates 111 把不变（本轮未新增门禁，只在既有脚本内加判据与 selftest 断言）。
- **三仓干净**：提交后 axum/vue 工作区无改动；根仓 gitlink 指向 axum `89df28e` / vue `8d4c4b0`。
