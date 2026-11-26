# 质量批次 b341（2026-11-26）— 门禁白名单活性 + 深审修复

> 轮次定位：**变化面轮**（用户要求每十轮一次全量测试；上一次全量轮为 b337，b338/b339/b340 均为变化面）。
> 本轮不做全量 vitest / cargo test，只跑变化面 + 连带影响的守卫子集；全量留给下一轮（b342）。

## 〇、本轮扫描面与方法

| 维度 | 方法 | 采集面 |
|---|---|---|
| 门禁元质量（本轮主攻） | 回读 `scripts/tenant-audit.mjs` 全文 + 逐组白名单 | 8 个 allow 载体的键格式与实际消费点 |
| 后端可靠性 | 三个方向深审（事务/错误吞噬/级联/并发/分页） | `stepby-axum/src/{service,repository,handler,middleware}` |
| 前端 UX 与可靠性 | 深审（竞态/状态泄漏/错误处理/校验/时间显示/可访问性） | `stepby-vue/src/{views,components,composables,api,utils}` |
| 既有残留面 | 承接上一轮台账的"按实登记残留面"与挂账 | b152 N-152-C、b339 §挂账等 |

起点断言基线（2026-11-26 06:04，改动前）：`run-gates.py` 变化面 **24 把全 PASS**（cilock/docdelta/docnum/heading/mdtable/eolcheck/pcdisc/rusthyg/cfgstruct/placeholder/nclaim/linkaudit/recover/hygqualified 及各自 synth）；
租户两把（tenantsynth/tenant）**PASS**。`tenant-audit.mjs --full` 起点候选 8 条（R6=1 信息级 + R8=7 全 PASS 断言），与基线一致。

## 一、落地项

### G1（P2）租户审计白名单无"活性"判据——腐化键 = 悬空豁免

- **缺陷形状**：`scripts/tenant-audit-allow.json` 的键是"代码符号引用"（`file::fn`、`callee => caller`、`表名.字段名`）。R1/R2/R9/R5 的消费方式都是 `if (allowSet.has(key)) continue` —— **键指向的符号消失了，这条登记不会报任何东西**，但它保留了一次"将来同名符号重建即静默豁免"的能力。b339 把 `sys_job`/`sys_post` 的单数版 `find_active_by_id_conn` 换成批查版、又把 `sys_user_pref_service` 的 `filter_receivable` 零调用者收口删除时，白名单侧留了 4 条悬空键；本批回码取证：
  - `queries`：`sys_job.rs::find_active_by_id_conn`、`sys_post.rs::find_active_by_id_conn`（函数已随批删批量化删除）
  - `writes`：`ip_location_service.rs::upsert_config_value`（函数已不存在）
  - `callSites`：`find_by_user_ids => sys_user_pref_service::filter_receivable`（caller 已被 dead_face_guard 收口删除）
- **修法（结构上不可再犯）**：新增 R10 规则，把"白名单键必须指向现存符号"做成判据，覆盖四组同族键：
  - `queries` / `writes`：`file::fn`（`writes` 额外允许 R2b 的文件级伪键 `file::hardcoded0`，但仍检查文件存在）
  - `callSites`：`callee => caller` 两侧都判 —— **这是本轮横向检索抓到的漏网点**，只判 queries/writes 时这条键仍在白名单里假绿
  - `uniques`：`表名.字段名` 判实体表/字段存在性（`(sql)` 形态只判表）
  - 判据看**代码视图**而非全文：注释掉 `// fn ghost_conn(` 不得喂饱判据（b138/b280「注释也在采集面里」同族）
  - 只在 `--full` 跑：增量扫描只看变化文件，无法证明"整个仓库里都没有"（把"没扫到"读成"没有"正是本仓反复自曝的假绿形状）
- **连带修复（同一缺陷的第二个面）**：R10 的候选进了 JSON 却没进 MD 报告正文——`writeReports` 的渲染循环硬编码 `['R1'..'R9']`，与 `RULE_TITLE` 各写一遍。本轮实测"候选总计 9 条"而正文只列 8 条可读。改为渲染循环由 `Object.keys(RULE_TITLE)` 单一事实源驱动，并在 `writeReports` 里对"产出了候选却没有标题"的规则**当场抛错**（静默丢面必须响），另加形状锁防回退成硬编码数组。
- **证伪（双向）**：`--selftest` 87 条判据全绿，其中 R10 相关 20 条：真键正控 / 函数改名 / 文件消失 / 注释假函数 / 伪键双形态 / 采集面自证 / callSites callee 腐化 / callSites caller 腐化 / 格式错 / uniques 表消失 / uniques 字段改名 / 渲染面单源。删掉 4 条腐化键后 `--full` 候选回落到 8 条（R10=0），`--full --gate` PASS。
- **同类横向检索**（四维度）：
  - ① 同一判据：其它 4 个含白名单的门禁是否也有活性判据 —— `config_parity_scan.py` 有 `unused`、`placeholder_flag_scan.py` 有 `unused_allow`、`link-audit.mjs` 有 declared/stale 双向、`recovery_gap.py` 有"登记未命中/死前缀" ⇒ 仅 tenant-audit 缺，本轮补齐，无其它副本待修。
  - ② 同一入口：`--full` 与 `--gate` 共用同一 `run()`；R10 挂在 `FULL` 分支内，`--gate` 由同一路径产出候选 ⇒ 判据在 CI 生效。
  - ③ 同一渲染分支：报告渲染（`writeReports`）与终端汇总（`console.log`）两处都按 `byRule` 动态渲染，无硬编码副本。
  - ④ 共享工具调用方：`allowLivenessViolations` 的签名与语义未变（新增 `staleFnRef` 抽层），`callSiteLivenessViolations` / `uniqueLivenessViolations` 为新增，无既有调用方受影响。

### G2（P3）门禁自描述数字漂移（两处）

- **缺陷**：`scripts/run-gates.py` 关于 `tenantsynth` 的立项说明写死"37 条双向判据"，而脚本实际已增至 75 条（本批后 87 条）；`tenant-audit.mjs --selftest` 的汇总行同样写死 R10 段条数（本轮 8→20 就被迫手改一次）。这两处都是"注释/文案描述当前值"，每次扩判据都会漂，而它们**不被任何门禁采集**（`doc_num_guard` 只扫 .md）。
- **修法**：`run-gates.py` 注释改为不写死条数（"全部双向判据…"），汇总行同样去掉写死数字并注明"以首行总数为准"。判据条数的唯一事实源是 `--selftest` 首行输出（现已 87）。
- **同类检索**：全仓 grep `条双向判据` / `37 条` / `75 条` —— 仅 `AGENTS.md:1004` 另有一处，但那是 b85 轮的历史叙述（"当时是 37 条"），属于**历史真值**不改。

### B1（P1）OAuth 提供商改 `provider_code` 不级联——既有绑定失联、登录分裂账号

- **缺陷**：`sys_oauth_service.rs::edit_provider` 允许改 `provider_code`（只做唯一性校验），不做级联。而回调登录按 `find_by_provider_identity(provider_code, sub)` 查绑定（`sys_oauth_user.provider` 存的就是 code 字符串）。改码后：老用户下次第三方登录查不到绑定 ⇒ 走 `auto_create_and_bind` 自动建**另一个本地账号**（用户名冲突时加后缀），权限/数据留在旧号而旧号仍能登录——账号分裂且用户无从理解。与 b336「按编码引用实体的改名必须级联」同一条铁律（渠道 `channel_code` 那次）。
- **修法**：`edit_provider` 改为单事务：`sys_oauth_user.provider` 按旧码级联更新 + 主体更新同事务提交；`TransactionError<ServiceError>` 手写两档映射（业务错误原样带出、连接失败才 500）。级联**不按租户收窄**——provider 可为平台级（`tenant_id=0`）被多租户共用，绑定行分布在各租户。
- **证伪**：形状锁 `edit_provider_cascades_code_rename_inside_transaction` 三条断言（级联块在 / 事务在 / 级联早于主体更新）；变异实证：删掉级联块第一条红，移出事务第二条红。
- **同类检索**：按"值引用编码"枚举其它可改编码的实体 —— `sys_msg_template.channel_code`（b336 已级联）、`sys_msg_channel.channel_code`（改名入口同样有级联，见 B4 复核）、`sys_oauth_provider.provider_code`（本项）、`sys_dict_type.dict_type`（字典值引用走 `dict_type` 字符串，前端按 type 取数——见下条判定）。

### B2（P1）批量删除用户遇不存在/已删 id：先强制下线，再返回 500

- **缺陷（两段，必须同修）**：
  1. `sys_user_service.rs::validate_delete_targets` 用 `tenant_ids_by_user_ids`（**不过滤软删**）且 `if let Some(tid)` 对缺失静默放行 ⇒ 不存在的 id 通过预校验；handler 随后逐个 `revoke_credentials`（**强制下线**），最后事务内 `delete_users` 才判 `del_flag='2'`/缺失。
  2. `delete_users` 把业务错误塞进 `DbErr::Custom` 再 `?`，`From<DbErr> for ServiceError` 的兜底分支折成 **500「系统内部错误」**（与单条 `delete_user` 的 404 不一致）。
  实测失败序：管理员勾选一条已被他人删除的用户 → 预校验通过 → 该 id 被撤权 → 整批回滚 + 500。人已被踢，管理员看到的是"服务坏了"。
- **修法**：
  1. 预校验改用**存活版** `find_tenant_ids_by_user_ids`（过滤 `del_flag='2'`），并把"查无此人"从静默跳过改成 `not_found`——提前到撤权之前（b104「被拒绝的删除不得顺带把目标踢下线」的同一面），同时消除"跨租户已删用户返回 403 泄露存在性"。
  2. `delete_users` 事务泛型改 `ServiceError`，两处 `DbErr::Custom` 改 `ServiceError::not_found`，收尾 `map_err` 两档（Transaction→原样、Connection→500 + 日志）。
- **证伪**：`cargo check` 绿；形状锁 + 真实冒烟（删不存在 id 应 404 且目标不被撤权）见 §三。

### B3（P1）SCIM 单条删组是唯一不抢 RBAC 闸的写入口

- **缺陷**：`scim_group_service.rs::teardown` 会撤 `sys_user_role` / `sys_user_dept` 中 `source='scim:{gid}'` 的行（RBAC 关联域），但**不抢闸**。同文件的 `create_group` / `put_group` / `patch_group` / `admin_update` / `admin_batch_delete` / `cleanup_users_membership` 全部抢 `lock_rbac_bind`，只有单条删除的两个入口（SCIM `DELETE /Groups/{id}` 与管理端 `admin_delete`，都走 `teardown`）漏网。b340 修的是"批量入口漏闸"，本轮是它的镜像：**批量有、单条没有**。
- **后果**：删组事务提交后，并发中的授权写入仍可能落一条"属于已删组"的 `scim:` 授权；该行引用有效的 role_id/user_id，读侧一致性检查不会丢弃 ⇒ 已删组的权限仍在生效。
- **修法**：闸跟着**公共写入口** `teardown` 走（两个调用方一次覆盖），`admin_batch_delete` 走的是 `teardown_group(txn, id)` 自由函数、不经过 `teardown` ⇒ 无嵌套自锁。形状锁登记 21 → **22** 条。
- **证伪**：`cargo test --lib every_binding_writer_holds_the_gate_before_db_access` 绿（22 条登记，逐入口"闸早于写锚点"）。

### B5（P2）删除平台菜单不清 `sys_tenant_menu`——租户导航配置悬空

- **缺陷**：`sys_tenant_menu.ref_menu_id` 引用 `sys_menu.menu_id`（L3 租户自建导航只能引用平台菜单）。`delete_menu` 清了 `sys_role_menu` 却没有清 L3 行；而 `apply_l3_overrides` 对 `!present.contains(ref_menu_id)` 是**静默跳过** ⇒ 不白屏，但租户的排序/分组/显隐配置成了悬空死数据；将来手工导入复用同一 `menu_id` 时旧配置会意外复活。
- **修法**：`delete_menu` 事务内追加一条平台级联（`del_flag='2'`、按 `ref_menu_id` 精确命中、不限租户——平台菜单无 `tenant_id`，任何租户对它的引用都失去意义），保留"软删行可被 `find_revivable_ref` 复用"的既有语义。
- **证伪**：形状锁 `delete_menu_cascades_tenant_nav_refs_in_same_transaction`（级联块 / 精确命中 / 同事务三条断言）。

### F1（P1）时间渲染：b339 只扫表格列，6 处"表格外插值"漏网

- **缺陷**：b339 的守卫采集面是 `<el-table-column prop="时间字段">`，于是另一类渲染面完全没进视野：
  - `system/flow/index.vue`：`{{ row.dueAt || '-' }}`（列体里的 span，不是 prop 列）
  - `monitor/job/detail.vue`：`{{ jobForm.updateTime || '-' }}`（详情栏）
  - `workbench/index.vue`：`{{ notice.createTime?.substring(5, 10) }}`（**只截断不转时区**：UTC 00:00–08:00 的记录显示成前一天）
  - `monitor/logininfor/MyLoginPanel.vue`：`{{ currentSession?.loginTime || '-' }}`
  - `system/report/SubReportSection.vue`：`{{ subForm.lastRunTime || '-' }}`
  - `system/webHook/log/index.vue`：`{{ currentLog?.createTime || '-' }}`
  后三处是**扩采集面后守卫自己抓出来的**（先修前两处+workbench，跑守卫才 surfaced），正是"修一处不是修一类"的实证。
- **修法**：六处统一走 `parseTime(...)`（`workbench` 用 `'{m}-{d}'` 保持原显示形态）；守卫新增第二段——扫 `<template>` 区全部 `{{ }}` 插值，`auditInterpolation` 只认"整体就是这个时间字段"的形状（含 `|| '-'` 兜底、`?.substring/slice/replace/split` 截断），比较路径（`new Date(x.dueAt).getTime()`）与函数入参放行；script 区的模板串不在采集面。
- **证伪**：守卫 4 例（真树 0 违规 + 双向自证 6 条：三种裸渲染判红、parseTime/比较/非时间字段放行、script 模板串不采）；扩面后首跑即红 3 条，修完转绿。

### F2（P2）AI「测试连接」测的是库里旧配置

- **缺陷**：`POST /system/aiConfig/test` 无 body，`test_connectivity()` 读已存配置。管理员改了 base_url/model 点"测试"，拿到的是旧值结果 —— "测通了、保存后推理全挂"与"测失败了、但改的其实是对的"两种误导都无解。
- **同类先例**：`upload_config_service::test_connectivity_draft` 早已解决同一问题（同一判据：测试按钮必须测屏上这份配置）。本轮照抄该范式而不是另造一套。
- **修法**：后端 `test_connectivity_draft(&AiConfigUpdateDto)`：SSRF 只判草稿里填的 base_url（与 `update` 同一条件）；`base_url`/`model` 空串沿用已存、`api_key` 空 = 保留原凭据（掩码回显提交时就是空串）；探活逻辑抽 `probe(base_url, api_key, model)` 供两条入口共用。handler 改 `ValidatedJson<AiConfigUpdateDto>`；前端 `testAiConfig(form)` 与保存共用 `buildPayload()`（两处各拼一遍字段迟早漂成"保存的是 A、测的是 B"）。
- **证伪**：`draft_or_stored` 三档单测（草稿非空覆盖 / 空白沿用 / 双空仍空）；页面用例断言 `testAiConfig` 收到完整表单载荷（改造前是无参）。

### F3（P2）租户域面板双空态：表格 `#empty` 槽 + 表格下方 `el-empty` 同时渲染

- **缺陷**：`TenantDomainPanel.vue` 的 `el-table` 已有 `#empty` 槽（`ListEmpty` 三态：加载失败/重试/暂无数据），第 96 行又有一个 `v-if="!loading && rows.length === 0"` 的 `el-empty` ⇒ 无数据时屏幕上是两个"暂无数据"。
- **修法**：删掉表格下方那一个（表格始终渲染，空态由 `#empty` 槽承接，失败态与重试也随之只出现一次）。

### F6（P3）参数配置行内编辑：一次失败两个 toast

- **缺陷**：`system/config/index.vue::onConfigValueCommit` 的 catch 里 `modal.msgError('保存失败')`，而请求层（网络/5xx/业务码）已由 errorHub 统一弹错 ⇒ 同一次失败两个提示。与 b324 判据冲突（页面 catch 只留 DEV console）。
- **修法**：catch 只回滚 + DEV 日志。回滚本身是可见反馈（单元格退回旧值），用户不会误以为已生效。

### N1（已证伪，不改）消息渠道删除的"引用校验 → 删除"窗口

- **候选**：`delete_channel` 先逐渠道 `count_by_channel_code` 判引用，再 `delete_by_ids`，两步之间无互斥 ⇒ 并发下可插入一个引用该渠道的模板，渠道删除后模板指向不存在的 code。
- **证伪理由（两条事实）**：① `delete_by_ids` 是**单条** `DELETE ... WHERE id IN (...)`，本身原子，不存在"删一半"；② 真发生该窗口时后果是**明确可观测的降级**而非静默错误——发送侧 `resolve_send_targets` / `split_retry_targets`（b152）把"渠道行缺失"分流为孤儿并留日志，管理员在模板页也会立刻看到"渠道不存在"的报错。按 AGENTS 的缺陷判据（"用户会看到错误结果"）不成立；为一个需要两个管理员在同一秒操作、且后果可定位可修复的窗口新增一把全局锁，会把低频管理操作变成 429 面（b338 的闸是为"授权 200 但从未生效"这种不可观测后果立的，不同档）。
- **保留面**：台账登记，若将来出现"模板引用计数缺失导致批量发送静默丢通知"的实证，再按 b338 范式立闸。

## 二、同类横向检索汇总（铁律 3，四维度）

| 触发项 | 检索键 | 四维度命中与判定 |
|---|---|---|
| G1 白名单活性 | `allowSet(` 的消费点 / 8 个 allow 载体 | ①判据：config_parity(`unused`)、placeholder(`unused_allow`)、link-audit(`stale`)、recovery_gap(`登记未命中`) 均已有活性判据 ⇒ 仅 tenant-audit 缺，已补；②入口：`--full`/`--gate` 同 `run()`；③渲染：`writeReports` 与终端汇总均动态；④共享工具：`staleFnRef` 抽层后调用方签名不变 |
| B1 OAuth 改码 | 值引用型编码（`*_code`）的可改入口 | `sys_msg_template.channel_code`（b336 已级联）、`sys_msg_channel.channel_code`（改名同事务级联，复核见 `edit_channel`）、`sys_dict_type.dict_type`（**值引用但字典数据以 `dict_type` 字符串为准，改名会切断全部字典值** ⇒ 现状：`edit_dict_type` 校验唯一但不级联，判定为**已登记可接受**：字典改名属管理端低频操作，后果是字典项"消失"（可立即看到、改回即恢复），与 OAuth"账号分裂"不同档；若将来出现批量字典值迁移需求再立级联） |
| B2 批量删用户 | `DbErr::Custom` + `?`（业务错误折 500） | 全仓 `DbErr::Custom(` 出现点：`sys_dept_service`(match 成 400)、`sys_menu_service`(match 成 400)、`sys_user_service`(本轮改 ServiceError 通道) ⇒ 无其它"塞 Custom 但不接 match"的入口 |
| B3 SCIM 删组闸 | `lock_rbac_bind()` / `acquire_rbac_bind` 全部写入口 | scim_group：6 处直接调用 + `teardown`（本轮补）= 7；`teardown_group` 是事务内自由函数（批量路径已在外层持闸）⇒ 无嵌套 |
| B5 删菜单 | `ref_menu_id` 的引用方 | 仅 `sys_tenant_menu`（L3 导航）；`sys_role_menu` 已在事务内清；`sys_menu.children` 自引用由"有子菜单拒绝删除"拦住 |
| F1 时间渲染 | `.时间字段` 在模板中的全部出现形态 | 表格列（b339 已覆盖）/ 模板插值（本轮补 6 处 + 守卫）/ 比较表达式（`new Date(x.dueAt)` 不采集）/ script 内计算（不属渲染面） |
| F2 AI 测试连接 | "测试连接"型按钮的载荷口径 | `uploadConfig` 已有 draft 通道（照抄）；`sys_http_debug` 是逐次请求（无已存配置概念）⇒ 无第三处 |
| F6 双 toast | 页面 catch 与请求层重复报错 | `useCrudTable::handleDelete` 已是 DEV-only；`config` 行内编辑本轮收敛；其余命中点（upload/task/notice）均为"拦截器不覆盖的裸 axios 链"（有注释说明） |

## 三、验证断面（变化面轮）

**前端**（`stepby-vue`）
- `timeColumnFormat.guard.test.ts` **4/4**（真树 0 违规 + 双向自证；扩采集面后首跑即红 3 条，修完转绿）
- `aiConfigPage.test.ts` **4/4**（新增"测试连接载荷 = 完整表单"用例）
- 受影响页面测试（job/logininfor/config/flow/tenant/workbench）**51/51**
- 全扫型守卫子集（a11y×2 / listFailureWiring / latestRequest / asyncApiRejection / fieldLimits / dictFailureWiring）**51/51**（a11y 采集面 207 个 .vue、异步拒绝 185 个 .vue）
- `i18n` 目录 **70/70**；`vue-tsc --noEmit` **0**；`eslint` 变化 11 文件 **0**；`prettier --check` **0**

**后端**（`stepby-axum`）
- `cargo check --workspace --all-targets` **0**；`cargo fmt --all -- --check` **0**；`cargo clippy -j 4 --workspace --all-targets -- -D warnings` **0**
- 形状锁：`every_binding_writer_holds_the_gate_before_db_access`（RBAC 登记 **22** 条）ok；`edit_provider_cascades_code_rename_inside_transaction` ok；`delete_menu_cascades_tenant_nav_refs_in_same_transaction` ok；`draft_overrides_only_when_non_empty` ok
- 注：`rbac_binding_integrity` 的 4 个 Redis 依赖集成用例本机无 Redis 不可跑（环境限制，非回归；同形状见 b340 台账）

**门禁**：起点 **24 PASS / 0 FAIL**（静态子集）+ 租户两把 PASS；收尾见 §五。

**真实冒烟**（`_scratch/b341_smoke{,2,3}.sh`，启动真实后端 + 真实库，**14 项断言全 PASS**）
1. `/health` 200
2. 批量删不存在用户 **404**（改前 500）
3. 单条删不存在用户 404
4. 删超管 400
5. `POST /system/aiConfig/test` 无 body **400**（新契约）
6. 带草稿 body（内网 baseUrl）⇒ **"base_url 不被允许: 禁止访问内网/保留地址"**——证明草稿参与校验（改前根本不看 body）
7. OAuth provider 创建 200
8. 改 `providerCode` 200
9. **库内取证**：`sys_oauth_user.provider` 已由 `b341probe` 级联为 `b341probe2`
10. 删除菜单 200
11. **库内取证**：`sys_tenant_menu.del_flag='2'` 且 `sys_menu.del_flag='2'`
12. SCIM 删组 200（新闸不误伤正常链路、不自锁）
13. **库内取证**：`sys_scim_group.del_flag='2'`
14. 夹具行全部清理（`CLEANED`）

## 四、教训

1. **"白名单"是判据的一部分，活性也是判据**：免登记表最危险的形态不是"太宽"，而是"指向已不存在的符号"——它今天不产生任何输出，却在同名符号重建时静默接管。同类判据（queries/writes/callSites/uniques）必须一起判，只判第一组会漏掉真实的 1 条（本轮实证）。
2. **修一处必须扩采集面，而不是修完就走**：时间渲染这轮修了 3 处（Explore 报告 + 自查），扩守卫后立刻又抓出 3 处——"我找到的"永远不等于"存在的"。
3. **同类范式先找既有实现**：F2 的正解不是"设计一个草稿测试协议"，而是照抄 `upload_config_service::test_connectivity_draft`（同一判据已在另一模块落地）。先检索再设计，能省一整套自造约定。
4. **错误通道决定用户看到什么**：`DbErr::Custom` 塞业务错误再 `?`，会被兜底分支折成 500——用户看到"系统故障"、运维看到噪声日志，而真相是"你选了一行已被删除的数据"。业务错误必须走 `ServiceError` 通道（b336 已立范式，本轮补上批量删用户这个漏网点）。
5. **闸要跟着"公共写入口"走**：SCIM 的两个删组入口都调 `teardown`，闸加在 `teardown` 一处就覆盖两个入口；加在调用方则每次新增入口都要记得补（b340 的三个批量入口就是漏在这里）。

## 五、终态

- 提交顺序：axum（B1/B2/B3/B5 + F2 后端，`17a59e5`）→ vue（F1/F2/F3/F6，`19b17a2`）→ 根仓（G1/G2 + 台账 + CHANGELOG + 两个 gitlink，主提交 `96d6dd7`；其后的终态回填提交不再追记）。
- 门禁收尾：文档/租户组 **15 PASS / 0 FAIL**（docdelta/docnum/heading/mdtable/eolcheck/nclaim/placeholder/tenantsynth/tenant）；静态组 **11 PASS / 0 FAIL**（rusthyg/cfgstruct/recover/linkaudit/cilock/hygqualified/pcdisc），合计 **26 把**。
- 悬挂：起点 23 枚全在基线（`dangling_audit` 报"无新增"）；vue 本次 lint-staged 产生 1 枚备份 `8af3bd0`，按既有范式并入 `refs/archive/lint-staged-backups` 并登记 disposition。
