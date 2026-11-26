# 质量轮台账 b326（2026-11-26）

本轮主题：**NULL 存活口径统一 + 回滚原子性/审计链精度 + 表单设计器 UX + 守卫判据活性**。四路深审（后端数据访问、前端组件渲染、门禁判据、运维日志备份）产出 8 个候选，主审逐条回码坐实后按铁律 4「当轮闭环」全部立项、无挂账。

## 一、落地项

### A 组（后端数据访问，两项同根因 P1）

- **A-1 SCIM `list_users` 漏 NULL 存活用户**：`scim_service.rs:313` 裸 SQL `del_flag <> '2'` 在三值逻辑下不匹配 NULL 行，而同文件 `get_user:429` 用 `!= Some("2")` 判 NULL 存活 ⇒ list/get 矛盾；IdP 全量同步据此判用户已删除触发不可逆 deprovisioning。
- **A-2 sys_user Repository 全层 `eq("0")` 漂移**：`sys_user.rs` 8 处存活判据用 `DelFlag.eq("0")`，NULL 存活用户登录报"用户名或密码错误"、列表不显示，而 dashboard `user_alive_condition()` 计入 ⇒ 总数与列表差 1、三方口径分裂。根因：b318 已定 `ne('2') OR is_null` 为权威口径但只收口 dashboard/scim_group/audit_change，明确留下 sys_user 读点。（agent 落地中，收口回填）

### B 组（运维日志备份，两项 P1）

- **B-1 `rollback.sh` PG 恢复非原子**：`:345` pg_restore 缺 `--single-transaction`/`--set=ON_ERROR_STOP=1`（应用层 `pg_restore_args` 有 + 契约锁），失败留半恢复混合态、backend 已停、tag 已改、脚本不做自动退回 ⇒ 生产停机 + DB 不可控。补两开关 + 形状锁 + 帮助/README 示例同步。
- **B-2 审计链时间精度分裂**：写端 `now_naive()` 微秒参与 payload_hash，DB `oper_time` 列 MySQL DATETIME 秒精度截断，校验端读回重算 ⇒ MySQL 下 verify_chain 首节点即误报 broken、合规举证失效。改为写端 insert 后查回 model 用 `from_model` 构造 payload（与校验端同源）。**修复**：①`rollback.sh:345` 补 `--single-transaction --set=ON_ERROR_STOP=1`，帮助文本/README 示例同步，形状锁挂 `probe_path_audit.py`（口令仍走 PGPASSWORD 不进 argv，backup.sh:159 的 --list 只读不改）；②审计链写端 insert 后 `find_by_id` 查回 model → `ChainPayload::from_model` 构造 payload，与 verify 端同一构造器同一数据源；可证伪测试用 SQLite AFTER INSERT 触发器模拟 MySQL DATETIME fsp=0 截断（`record_oper_log_at` 走真实 insert→查回→attach→verify，旧实现必红），形状锁钉写端不得用内存 now 串。

### C 组（前端设计器，两项 P2 + 根因归一）

- **C-1 默认值框把 undefined 显示成字面文本**：`RightPanel.vue:1010-1021` `setDefaultValue(undefined)` 返回 `"undefined"`，而 `config.js` 六类组件种子为 undefined ⇒ 用户拖入新组件后默认值框显示 `undefined`，续写即固化 `undefinedX` 进生成配置。`setDefaultValue` 对 null/undefined 返回 `''`、`onDefaultValueInput` 空串折回 undefined；boolean 显示不受影响（active/inactive value 种子是布尔）。**根因归一**：`drawingDefault.js` 初始节点 `defaultValue:''` 与 config.js 种子 undefined 两个事实源不一致，统一到 config 口径。8 个可证伪单测全绿。
- **C-2 IconsDialog 搜索词跨开关残留**：`:52 key=ref('')` 无开窗归零出口（destroy-on-close 只清 DOM 不清 ref），第二次打开沿用上次过滤词 ⇒ 图标全集被遮蔽。改为开窗复位 key+iconList，与 CodeTypeDialog/TreeNodeDialog 的 @open 模式对齐；可证伪单测（设 Search→关闭→重开→断言复位）。

### D 组（守卫判据活性，三项 + 5 页业务连带）

- **D-1（P1）`listFailureClearsRows.guard.test.ts` CASES 硬编码 4 页漏活体**：判据承诺"手写取数+ListEmpty+无陈旧横幅"页失败时清 rows，但采集面写死 4 页；磁盘派生后暴露 **5 页**真实违规（4 profile 页 + `TenantDomainPanel`），守卫此前全绿。改造：磁盘派生页集合 + EXCLUDE 常量（4 条带活性指纹防后门）+ `ROWS_BY_REL` 变量名登记（未登记 fail-closed）+ 按 `const total = ref` 判有/无 total 两型（无分页页只要求清 rows，避免假红）+ 逐文件原地变异活性（18 派生页全覆盖）。
- **D-1 连带业务修复（我负责）**：`patToken.vue` catch 补 `tokenList=[]`+`total=0`；`passkeys.vue` 补 `credentials=[]`；`oauth.vue` 补 `bindingList=[]`+`allProviders=[]`；`ssoGrants.vue` 补 `grants=[]`；`TenantDomainPanel.vue` 补 `rows=[]`。修复后 D1 真实树由红转绿。
- **D-2（P2）confirm 重入闸缺"置位"腿**：`confirmReentrancy.guard.test.ts` 三腿不检查 `confirmInFlight = true` 是否存在，删掉后置位早退成死代码、连点双写仍绿。加第四腿 `claimBeforeAwait`（置位在早退与 await 之间）、finallyRelease 截到块闭括号（防后续函数误满足）、新增反例③/④/⑥ 夹具。
- **D-3（P2）fakeRequiredField 只认 prop 存在 + 整文件 :rules 存在性**：新增规则对象键解析，required prop 必须有对应规则键且 `required: true`，提取失败 fail-closed；三类违规夹具（无 prop/有 prop 无规则/规则存在但 required:false）各断言 +1。横查 `dataRuleRules.guard.test.ts` 判不连带（该页无裸 required、规则来自单一事实源），`emailMirror` 无相关命中。

## 一·补、铁律 3「一处修复连带全部同类点」执行链

本轮是铁律 3 的教科书级实例——A 组一处修复触发了两轮超文件域连带，全部当轮闭环（铁律 4 无挂账）：

| 轮次 | 触发 | 检索键 | 命中并连带 | 判定不同族（不改） |
|---|---|---|---|---|
| A 组主修 | sys_user Repository `eq("0")` 漏 NULL | `DelFlag.eq("0")` / `DelFlag.ne("2")` / `del_flag <> '2'` | sys_user 8 处 + SCIM list 裸 SQL + dashboard 用户/角色 → `common/alive.rs` 单一事实源 | — |
| 连带 1（Explore 报告外，主审全仓扫） | 同判据在其它 service | 同上 | 11 处：`scim_group_service` 3（组 list 裸 SQL/管理端分页/成员校验）、`sys_report_board_service` 1、`global_search_service` 7（用户/部门/租户/角色/菜单/任务/模板各域）；NULL-safe 探针表证伪 + 三文件形状锁 | `scim_group_service:467` 内联 `any(ne,is_null)` 已 NULL-safe；`sys_audit_change:254` 正确样板；5 个非可空实体（`del_flag: String`）的 `.ne("2")` 列不可空、三值逻辑无 NULL 可漏 |
| 连带 2（连带 1 横查暴露） | 同判据在 service 层 UserColumn | `UserColumn::DelFlag.eq("0")` 作用于可空 sys_user | 6 处：`sys_dept_service:789`（删部门数用户）、`sys_notice_service:622`（收件人）、`sys_tenant_service:1236/1938/2897/3086`（租户配额/停用前计数）→ 全部改 `user_alive_condition()` | 非可空实体同形点列不可空、不同族；可空实体的"仅已标记在册"语义点需逐处判定 |

**连带 3（主审对末轮 agent 横查报告的再收口）：13 处 `sys_role` 可空列 `eq("0")`**——b318 台账明确"存量 NULL 存活**用户/角色**"，dashboard 已建 `role_alive_condition()` 先例，Repository/flow/tenant 的存活读点与它分裂（与 A 组修 sys_user 逐字同理由）。`sys_role.rs` 8 处 + `sys_flow_service:815`（审批人解析查角色）+ `sys_tenant_service:282/3277`（授权判定/投影）+ `sys_tenant_service:1986`（**租户停用软删角色的 UPDATE filter**——NULL 存活角色不被软删会残留在册列表，正是该注释警告的后果）→ 全部改 `role_alive_condition()`。新增 `sys_role` 测试模块：形状锁（生产码 eq("0") 计 0 + 构造器 ≥8 + 反例）+ NULL 存活角色夹具（find_active_all/find_by_ids 命中 + 软删差异法活性）。逐点判定不动：`sys_flow_service:3426`（flow_definition 域，b318 存量未确认 + 域内形状锁钉字面量）、`:3835`（测试反例夹具）、tenant 系其它列（TenantColumn/PkgColumn/MenuColumn/TenantDomain/TenantMenu，b318 存量事实未覆盖，写入侧 `DEFAULT '0'` + 无显式 NULL 写入的结构保证——INSERT 不指定该列时自动填 '0'）。

**形状锁折行教训**：连带 1 的 `scim_group` 形状锁断言单行字面 `del_flag_alive_condition(GroupCol::DelFlag)`，cargo fmt 把生产码折成多行后全量轮抓红（b280 needle 陈旧同族）——改为 `split_whitespace` 空白不敏感匹配。判据锁断言不得绑定格式化后的换行形态。

**连带 2 的 6 处已全部当轮落地**：`sys_dept_service:790`（删部门数用户）、`sys_notice_service:623`（收件人）、`sys_tenant_service:1237/1940/2900/3090`（租户配额/停用前计数）全部改 `user_alive_condition()`；三文件各有形状锁 + 反例夹具，集成测试 `null_del_flag_service_reads.rs` 覆盖"NULL 存活用户阻止删部门"与"租户计数含 NULL 用户"。

**可空性判据是关键**：仓内 21 个实体 `del_flag: Option<String>`、5 个 `del_flag: String`（非可空）。只有前者需要 `is_null()` 兜底；后者 `.ne("2")` 对非 NULL 列恒正确。盲目把所有 `.ne("2")` 改成 NULL-safe 属于过度改动，横查的"逐点判定不同族"避免了它。

## 一·终、观察项定性（非挂账）

- **`sys_scim_group.del_flag` entity/迁移声明不一致**：entity 声明 `Option<String>`，迁移 `m20260924_000008:109` 实际建为 `NOT NULL DEFAULT '0'`——entity 比 DB 宽松的惰性声明，运行态不可能出现 NULL 组，无用户可见后果 ⇒ **不构成缺陷**。本轮按防御性口径已把组 list/count/管理端/成员校验统一 NULL-safe，并用真实库可空探针表证明语义差（裸 `del_flag <> '2'` 计 1 行、`USER_ALIVE_SQL` 计 2 行），防的是未来迁移放宽后的漏读。不修改历史迁移（改已发布迁移会破坏已有部署的幂等性），不新增迁移（无实际数据要修）。
- **可空实体中"仅已标记在册"语义的 `eq("0")`**：如 `sys_notice_service` 等部分点语义是"仅已打标记的在册行"而非"存活"，且非本轮裸 ne/裸 SQL 边界——逐一判定为不同语义、不改；若后续某点证实应为存活口径（如本轮 6 处 service 层漏网），当轮已按铁律连带。

**铁律 4 挂账清零声明**：本轮四路深审 8 项 + 铁律 3 连带链 3 轮（11 处 + 6 处 + 13 处）全部当轮闭环；仅存的"不修"项均按铁律 4 两种合法结局落账——①非可空实体 `.ne("2")`（列不可空，证明非缺陷）、②tenant/menu/pkg 等域 `eq("0")`（写入侧 `DEFAULT '0'` + 无显式 NULL 写入的结构保证，b318 存量事实未覆盖）、③`sys_scim_group` entity/迁移声明漂移（防御性修复已做 + 真实库无 NULL 行，证明无后果）。

## 二、验证断面

- **后端全量 lib**：`cargo test --lib` **2670 passed / 0 failed / 1 ignored**（262s，较 b325 终点净增 ~58 例；改共享判据 `common::alive` 后三次全量级联：首跑抓出 dashboard 形状锁折行失配 1 例、二跑抓出 flow 形状锁旧形状失配 1 例，均当轮修复后终跑全绿）。clippy 0 警告、fmt 0。
- **前端全量 vitest**：`node vitest.mjs run --maxWorkers=4` **348 文件 / 3176 例全绿**（3 把守卫扫描刀口 + 5 页业务码 + 2 设计器组件，按铁律④共享工具全量级联）；vue-tsc --noEmit 0、eslint 0、prettier 0（12 个改动文件）。
- **前端门禁**：`vitest`/`eslint`/`docnum`/`assertscan` 6/6 PASS（assertscan 在 D1 判据收紧 + 5 页修复后转绿）。
- **三守卫定向**：`listFailureClearsRows`/`confirmReentrancy`/`fakeRequiredField` 18/18 绿（D1 真实树由红转绿，D2/D3 变异夹具全过）。
- **B-1 形状锁门禁**：`probe`/`secretargv` 4/4 PASS；`bash -n scripts/rollback.sh` OK。
- **门禁全集**：变化面 `docnum`/`eolcheck`/`cfgparity`/`assertscan`/`probe`/`fencesynth` **10/10 PASS**；电池仍 **124 把**；docdelta R1/R2 双零。
- **辅助核查（开场，全排除）**：clippy 0、生产码无真 TODO（Rust 3 处/前端 0 处均注释）、守卫族基线 398 例全绿、两语言叶子键对齐。
- **悬挂**：vue lint-staged 1 枚 WIP `f1f0979`（tree 与 HEAD 整树相同 `434811fd`、diff 零输出）双父归档 `937c466` + 完整 sha 证据登记，复审零新增。

## 三、终态

- **提交链**（注：本批编号 b326 落在并行会话 b336–b339 **之后**提交——多会话共享工作区，编号与提交顺序交错属既有现象，改动文件域与本批台账逐项对应，无交叠覆盖）：axum `9d11cf1` → vue `888ee65` → 根仓 `1606235`（gitlink 同步）→ 本终态回填提交。
- **与本批改动交互的并行批次**：b337 L3 导航写闸 / b338 RBAC 关联闸 / b339 分页确定性均触碰 `sys_tenant_service.rs` 等同文件——本批全量测试在**合并态工作树**（含 b339 全部提交 + 本批改动）上跑绿 ⇒ 零冲突实证；本批 `git add` 前工作树洁净（`git status` 仅含本批授权域文件）⇒ 无并行未提交遗留被裹挟。
