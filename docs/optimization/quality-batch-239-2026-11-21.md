# 质量优化台账 b239（2026-11-21）

## 1 起点与基线

- 起点：根仓 `b85f3c1` / stepby-axum `e684cc5` / stepby-vue `cd00753`，三仓 tracked 干净、无跨会话半成品、无 stash。
- 本轮性质：**第 12 个质量轮（变化面轮，全量断面仍 b237）+ 三路深审（后端可靠性 / 前端交互 / 门禁与测试）+ 主审独立扫描 + 深审项逐条回码复核**。
- 基线：`cargo test --lib common::datetime::tests` 26/26、`middleware::permission::tests` 49/49、前端 `useCrudTable.test.ts` 86/86（本轮新增后 89/89）；全量门禁断面仍为 b238 的 `PASS 102 / FAIL 0 / UNRUN 10`（环境缺位）。
- 悬挂提交：起点审计 17 枚历史归档（`refs/archive/lint-staged-backups` 覆盖 162 枚）+ 新增 1 枚（b238 提交时的 lint-staged WIP `d3c8f42`）。树哈希尺 `tree=9330f66` 与 HEAD `cd00753` 逐字符相同、`git diff --name-only HEAD d3c8f42` 空输出 ⇒ 无独有内容；归档包装 `179989d`（覆盖 162→163 枚），复验 **17 枚 red=[]**。
- 深审结论分布：后端 5 条候选 **4 条路径在仓库中不存在**（幻觉）、1 条已在 b73 轮 13 修复 ⇒ 0 条立项；前端 6 条 → 1 条成立 + 1 条升级为双端项；门禁 5 条 → 3 条成立（第 2 条并入第 1 条、第 5 条维持设计取舍）。**自发现 2 项**（B2、G2 的采集面扩展部分）。

## 2 复核方法（深审项一律回码坐实）

- 后端路报的 `transfer_crypto.rs`、`sys_user_import_export_service.rs`、`allocatable-roles` 端点在本仓**均不存在**；`sys_notice_read` 单条路径的 `ON CONFLICT` 已在 b73 轮 13 用显式冲突目标列修好（注释与测试都在）；`searchValue` 多值分词在前后端都没有实现（无 `split_whitespace`/`split(' ')`）。逐条回码后判定为深审幻觉，**不立项**。
- 前端路报的 `oauth/client` 新增身份问题回码后成立但**不构成缺陷**（该页自带 `isEdit` 标志与独立 `submitForm`，不使用组合子的推断）；`report/sub` 深监听重复提交经回码证伪（同一 handler 内的多次赋值在同一 tick，Vue 的 watcher 按 flush 批次只触发一次）；`operlog` 报表权限未复核到真实受害者，挂账。
- 门禁路的 5 条候选均给出可运行的反例，主审逐条跑通验证：3 条成立（其中"注释绕过"与"子仓采集面"属同一把尺的两个缺口，合并为 G2）。

## 3 逐项落地与四维度横查

> 每项落地即四维度横查（同一判据 / 同一入口 / 同一渲染分支 / 共享工具全部调用方），关键项有变异实证（旧形态精确转红、还原绿）。

### B1（后端 P2）本地墙钟三态被折叠成"格式非法" —— 结清 b229 挂账 D2

**缺陷**：`parse_local_date_to_utc_naive` / `local_naive_to_utc_naive` 都用 `and_local_timezone(Local).single()?`。chrono 的 `LocalResult` 有**三**态（`Single` / `Ambiguous` / `None`），`.single()` 把后两者一起变成 `None`：

- **回拨日**（同一墙钟出现两次，例如 01:30 出现两次）：用户选了一个**合法**的本地时刻，却收到 400 `error.common.time_format_invalid`；
- **前拨日**（墙钟被跳过，例如 02:00–03:00 不存在）：同样 400；
- `parse_query_end` 更隐蔽：它用 `parse_local_date_to_utc_naive(s).is_some()` 判断"是不是纯日期"——判据打在**归一化结果**上而不是输入形态上，一个合法的纯日期在上述时区里会被误判成"完整时刻"，再经同一支转换失败 ⇒ 整条查询 400（b235 "判据必须打在归一化后的值上"的镜像：这次是反过来，形态判据不该依赖转换成功）。
- 服务启动时间展示（`monitor_server_handler::format_epoch`）只认 `Single`，`Ambiguous` 时**渲染空串**——"启动时间"一栏一年里有一小时是空白，且没有任何提示。

**修法**：

1. 新增 `LocalBias { Earliest, Latest }` 与 `resolve_local_naive_with(naive, bias, resolver)`：`Single` 直取；`Ambiguous(earliest, latest)` 按方向取一侧（chrono 文档保证参数顺序为"较早, 较晚"）；`None`（前拨空档 / 时区数据缺失）**逐分钟向后探测**至 `LOCAL_GAP_PROBE_MINUTES = 180`，取第一个合法瞬间——与 `java.time.ZonedDateTime.of` 对 gap 的处理同向。
2. 方向由调用方给：查询**起点**用 `Earliest`（回拨日从第一次出现起算），**终点**用 `Latest`（`lte(较晚)` 才能把两次出现之间的行一并纳入，与 b229/b238"end 含用户指定最后一格"同一条语义）。
3. `parse_query_end` 的纯日期分流改为**语法**判据 `is_pure_date`（`NaiveDate::parse_from_str(…, "%Y-%m-%d").is_ok()`），与转换成功解耦。
4. `format_local_epoch` 落进 `common::datetime` 作单一事实源（`render_local_result` 纯函数内核），`Ambiguous` 取较早一次，`None` 才返回 `None`。

**四维度横查**：

- ① 同一判据（`LocalResult` 三态的两份副本）：全仓 `LocalResult` / `timestamp_opt` / `.single()` 命中点逐条判定——`datetime.rs` 两处（本项，已收敛到 `resolve_local_naive_with`）；`monitor_server_handler::format_epoch`（同缺陷，已改为委托 `format_local_epoch`）。`src/utils/crypto.rs` 等其余 `Option` 链与 `LocalResult` 无关。
- ② 同一入口：`parse_query_date` / `parse_query_end` / `parse_cleanup_end` 是 15 个 service 文件 28 处调用点的**唯一**日期过滤入口（b218/b229 立的），本次未新增分支；`parse_cleanup_end` 仍纯委托。
- ③ 同一渲染分支：前端两类日期选择器（`YYYY-MM-DD` 与 `YYYY-MM-DD HH:mm:ss`）都走这条解析（b218 契约），无第二套边界计算。
- ④ 共享工具调用方：`parse_local_date_to_utc_naive` 是 `pub` 但**无外部调用方**（grep 全仓仅 datetime.rs 内部），降低扩散风险；`cargo test --lib common::datetime::tests` **32/32**（26 旧 + 6 新）。
- 新增形状锁 `query_end_pure_date_predicate_is_syntactic_shape_lock`：生产 `parse_query_end` 出现 `parse_local_date_to_utc_naive(s).is_some()` 立即红。

**变异实证**：`local_result_ambiguous_picks_by_bias` 喂合成 `LocalResult::Ambiguous(earliest, latest)`，断言两方向给出不同瞬间；旧实现 `.single()?` 下两条断言都是 `None != Some` ⇒ 必红。`local_gap_probes_forward_to_first_valid_instant` 用"前两次 None、第三次 Single"的注入序列钉住逐分钟探测（旧实现第一次 None 就返回）；`local_gap_probe_is_bounded` 钉住探测次数恰为上限+1。

### B2（后端 P2）模糊搜索转义契约：service 层 3 处漏网 + 守卫采集面只覆盖 repository

**缺陷**：`common::like_escape` 的文档写明"所有 `.like(format!("%{}%", input))` 调用应使用 `like_escape(input)`"，形状锁 `repository_fuzzy_search_must_go_through_like_escape` 也确实存在——但它的**采集面只有 `src/repository/*.rs`**。service 层因此有 3 处 `Column::*.contains()`（`report_dataset_service.rs:339/347/748`，报表数据集名称/编码、看板名称的用户搜索参数）从未进面：`.contains()` 是 SeaORM 的 `LIKE '%v%'` **无转义**形态，搜索框输入 `%` 命中全表。

**修法**：三处改走 `.like(format!("%{}%", crate::common::like_escape(x)))`；守卫采集面扩到 `src/repository/` ∪ `src/service/`，体量地板 95 文件 / 30 000 行，并把**有意例外**登记进 `FUZZY_ALLOWLIST`（见下），登记项必须命中（"语料变了而登记还在"当场红）。

**四维度横查**：

- ① 同一判据：`fuzzy_violations` 的两条腿（`Column::*.contains(` / `.like(format!` 未转义）对 repository 与 service 一视同仁；`handler`/`common`/`initialize` 全量 grep 无第三处生产方式。
- ② 同一入口：`data_rule_service.rs:454` 的裸 `LIKE` 是**有意例外**——b74 B2 注释写明"规则值里的 `%` 是管理员有意写的通配符，转义等于砍掉 like 规则能力"，且 `like_escape` 的 100 字符兜底会砍掉 500 字符规则能力（写入侧另有 `RULE_VALUE_MAX`）。进白名单并带理由，**不改语义**。
- ③ 同一渲染分支：数据集/看板列表的搜索框是同一模式的两个副本（名称 + 编码），已同时修。
- ④ 共享工具调用方：改的是守卫自己的采集面（共享刀口）⇒ 跑 `repository::sys_webhook_event::tests` 4/4。

**变异实证**：把 `DatasetName` 一处退回 `.contains(name)` ⇒ 守卫转红并逐字点名 `src/service/report_dataset_service.rs: Column::*.contains: select = select.filter(ReportDatasetColumn::DatasetName.contains(name));`；还原后 4/4 绿。

### F1（前端 P1）「新增」走到更新接口 —— 录制页记录根本建不出来

**缺陷**：`useCrudTable.submitForm` 用 `form.value[idField] != null` 推断新增/修改。录制页 `defaultForm` 给 `recordingId: 0` 作占位，`0 != null` 成立 ⇒ 点「新增」提交时 `updateApi(payload)` 带 `recordingId: 0` ⇒ 后端 404，用户填完表单只会看到一条"不存在"。判据打在**载荷内容**上，而"这次是新增还是修改"是**入口**决定的事实。

**修法**：组合子新增 `formIntent: 'add' | 'edit' | null`，由 `handleAdd`（reset 之后）登记 `'add'`、`handleUpdate` 详情落地后登记 `'edit'`；`submitForm` 的判据变成"显式身份优先，未登记（自定义流程直接开弹窗）才回落按 id 推断"。`reset()` 把身份归零，避免上一次编辑的身份泄漏到下一次新增。

**四维度横查**：

- ① 同一判据：全仓 `[idField] != null` 只剩 `submitForm` 一处（契约锁在测试里），无第二副本。
- ② 同一入口：31 个使用 `defaultForm` 的页面逐个核对 id 字段——`recordingId: 0` 是唯一受影响的组合子消费页；`oauth/client` 虽也有 `ssoClientId: 0`，但该页自带 `isEdit` 与独立 `submitForm`（不用组合子推断），判定不同族。`dept/menu` 的 `parentId: 0` 是外键不是主键。
- ③ 同一渲染分支：新增/编辑共用同一弹窗与提交按钮，身份由入口决定后不依赖各页 `:loading` 绑定。
- ④ 共享工具调用方：改的是 30+ 页共用的组合子 ⇒ `src/composables` 全量 **49 文件 / 581 测试**通过；`useCrudTable.test.ts` 89/89（新增 3 例：占位 id 走新增、详情 id=0 走修改、未登记身份的存量推断）。

**变异实证**：新增用例 `handleAdd 后即使默认表单带 id 占位值也走新增分支` 在旧判据下 `addApi` 不被调用、`updateApi` 被调用一次 ⇒ 必红。

### F2（双端 P2）数据规则「编辑」是假入口 —— 拆出 PUT 端点

**缺陷**：前端「编辑」按钮按 `v-hasPermi="['system:dataRule:edit']"` 显示，但新增与编辑共用 `POST /system/dataRule`，后端 `PERM_ROUTE_TABLE` 对该端点只认 `system:dataRule:add` ⇒ **有 edit 无 add** 的角色看得见按钮、点了必 403（AGENTS 点名的"假入口"）。另外该族四条路由**整族漏登记**在 `PROTECTED_ROUTES` 测试清单里（注释块在、条目不在），权限映射被删也测不出来。

**修法**：后端新增 `PUT /system/dataRule/{id}`（handler 以**路径 id 为准**覆盖 body 的 `ruleId`，服务层仍做存在性与租户归属校验），路由表映射 `system:dataRule:edit`；前端 `submitRule` 按 `form.ruleId` 分流 PUT/POST；四条 dataRule 路由补进 `PROTECTED_ROUTES`。

**四维度横查**：

- ① 同一判据（"按钮 perm = 端点 perm"）：该族 4 条路由逐条对照前端 `v-hasPermi`——list/add/edit/remove 现在一一对应；`menu.rs` 的 perms 种子 4117-4120 已含 `edit`，契约测试 `all_required_perm_keys ⊆ sys_menu.perms` 不受影响（`middleware::permission::tests` 49/49）。
- ② 同一入口：`save` 的 upsert 语义保留（body 无 ruleId = 新建），新端点只是把"编辑"这条入口的**授权口径**显式化；`DataRuleDto.rule_id` 仍是唯一写入参数。
- ③ 同一渲染分支：页面只有一个提交函数，分流在函数内，不新增第二套表单。
- ④ 共享工具调用方：新增静态守卫 `dataRuleEndpoint.guard.test.ts`（真实树 + 合成双向 + 注释洗绿反例 + 站点消失响亮失败）。

**运行态核对**（无需凭据，非敏感）：临时 SQLite 库 + `SERVER_PORT=8099` 启动后端，未认证探测 `PUT /system/dataRule/1` → **401**（路由已注册、鉴权生效），对照 `PUT /no/such/route` → **404**（未知路由）。凭据登录链路因审批超时未执行，登记为 UNRUN（见 §5）。

### G1（门禁 P2）文档标题守卫看不见手册的大半标题

**缺陷**：`doc_delta_guard.HEADING_RE = ^\s*#{2,4}\s+(\d+(?:\.\d+)*)\s+(.*)$` 只认"数字 + 空格 + 文本"。实测 `## 1. 后端（stepby-axum）`（编号带点）、`## 全局铁律（…）`（无编号）、`### A. 架构与资源（…）`、`### 更多后端命令` **全部不匹配** ⇒ 删掉手册里最要紧的一节（全局铁律）也照样绿。"少一行"这一维等于没有守卫。

**修法**：编号改为可选并吸收尾随 `.`/`、`（`HEADING_RE = ^\s*#{2,4}\s+(?:(\d+(?:\.\d+)*)[.、]?\s+)?(\S.*?)\s*$`），标题文本仍是不含编号的那一段（台账点名口径不变）。

**四维度横查**：唯一副本（`r1_lost_headings` 是唯一定义）；`HEADING_RE` 全仓只被它引用。

**变异实证**：自检新增第 ③-bis 腿（无编号 + 带点标题各删一条必须点名）；退回旧正则 ⇒ `SYNTH_FAIL` 且只红这一条，还原 ⇒ `SYNTH_OK 30 条双向`。

### G2（门禁 P2）控制台码页守卫：注释/字符串里的"守卫"算合规 + 子仓脚本不在采集面

**缺陷**：`has_guard` 是裸正则扫全文：把守卫**注释掉**（`# sys.stdout.reconfigure(...)`）或写进一个字符串，正则照样命中 ⇒ 判据认为已合规，而第一条中文 `print` 仍会在 GBK 控制台抛 `UnicodeEncodeError`。采集面同时只有根仓 `scripts` / `deploy/scripts`，子仓 3 个**已入库**脚本（`stepby-axum/_start_server.py`、`stepby-axum/scripts/e2e_sso_oidc.py`、`stepby-vue/scripts/split_i18n.py`）含中文却从不进面，其中两个真的没有守卫。

**修法**：新增 `code_only()`（`tokenize` 后把 `COMMENT` / `STRING` 抹白，解析失败回落原文=fail-closed），`has_guard` 改走代码视图；**`is_non_ascii` 保持全文取宽**（源码注释里带规范原文，注释也算非 ASCII 是既有的有意取舍，方向与本项相反且互不替代）。采集面增加 `stepby-axum/scripts`、`stepby-vue/scripts` 两个目录与 `SCOPE_FILES` 显式根级文件（目录级扫子仓根会把**未入库**的一次性探针带进来，那样的"红"不该决定门禁颜色）；三个子仓脚本补 3 行守卫。

**四维度横查**：`has_guard` 唯一出口（`scan()` 内两处调用同一函数）⇒ 一处修全覆盖；`RECONFIGURE_RE` / `TEXTIOWRAP_RE` 的其它引用只在判据自身；`deploy/scripts` 与新增两目录同一套判据。

**变异实证**：新增 S9（守卫被注释 ⇒ 必须报）与 S10（守卫只在字符串里 ⇒ 必须报）两条夹具，自检 **13 条双向**；同时真实树暴露并修掉 3 个此前不可见的受害者。

### G3（门禁 P3）占位符扫描采集根缺 `governance/src`

**缺陷**：`pg_placeholder_scan.ROOTS = ["src", "migration/src"]`，而同工作区的 `dialect_audit.py` 采集面含 `stepby-axum/governance/src`。两把尺口径不一致时，新 crate 里的裸 SQL 落进哪一边全凭运气；本锁漏扫却报"零违规"是最难发现的假绿。

**修法**：`ROOTS` 补 `governance/src`（当前该 crate 无 `from_sql_and_values` 站点，补后仍 **0 处**）；自检 14 组双向不变。

## 4 证伪与挂账

- **后端深审 5 条全部证伪**：`transfer_crypto.rs` / `sys_user_import_export_service.rs` / `allocatable-roles` 端点在本仓不存在（`find`/`grep` 均为空）；`sys_notice_read` 单条 `mark_read` 已在 b73 轮 13 用 `on_conflict_do_nothing_on([NoticeId, UserId])` 修好（注释与 6b 链路测试俱在）；`searchValue` 多值分词前后端都没有实现。
- **前端深审**：`oauth/client` 的 `ssoClientId: 0` 不构成缺陷（该页自带 `isEdit` 与独立 submit）；`report/sub` 深监听重复提交证伪（同 tick 多次赋值，Vue watcher 按 flush 批次只触发一次）；`report/dataset` 预览竞态未找到真实双投路径，挂账。
- **门禁深审**：`duplicate-deps` 只登记在 CI 工作流、门禁清单无本地载体（当前无受害者，挂账）；`sensitive_route` 固定枚举（b238 已挂账，本轮无新 victim）；`fieldLimits` 7 字段窄口径（有意）。
- **维持挂账**：并发写唯一约束、幂等 cancel-after-commit 窗口、全局搜索下划线词被吞、`PROTECTED_ROUTES` 手工清单未由 router 注册表派生（本项只补齐 dataRule 一族；全量派生会一次性暴露大量历史缺口，另案）。

## 5 验证汇总（只测变化面，全量断面仍 b237）

- 后端：`cargo fmt --all` 干净；`cargo clippy --all-targets -- -D warnings` **0 warning**；`cargo doc --document-private-items -D warnings` **EXIT 0**（首轮红在自己新加的"公开文档链私有项"上，已按 b236 口径降级为行内代码）；`common::datetime::tests` **32/32**、`middleware::permission::tests` **49/49**、`repository::sys_webhook_event::tests` **4/4**、`data_rule` 单元级 6/6（集成级 5 例因本机 Redis 缺位失败，与 b237 同因，非本批引入）。
- 前端：`vue-tsc --noEmit` 0；`eslint`（4 个变更文件）0；`prettier --check` 全合规；`src/composables` 全域 **49 文件 / 581 测试**；`src/views/system/dataRule` **4 文件 / 11 测试**。
- 门禁子集（27 把）：首轮 `PASS 26 / FAIL 1`（`docgate` 红在"公开文档链私有项"——本批自己引入，见 §6 教训 7）；修复后复跑 14 把（`docgate`/`docnum`/`docdelta`/`docdup`/`heading`/`mdtable`/`nclaim`/`pcdisc` 及其 synth）**PASS 14 / FAIL 0 / UNRUN 0**。
- 运行态：`PUT /system/dataRule/1` → 401、`PUT /no/such/route` → 404（路由注册已生效）；凭据级 e2e **UNRUN**（登录需验证码 + 凭据审批超时）。
- 文档守卫：`doc_delta_guard --selftest` 30 条双向、`doc_delta_guard` 真实差异 R1 0 / R2 0、`py_console_discipline` 真实树 **43 个 .py 零违规**（扩展采集面后暴露并修掉 3 个受害者）、`py_console_discipline --selftest` 13 条、`pg_placeholder_scan --selftest` 14 组、`md_table_guard --selftest`、`placeholder`/`cfgparity`/`nclaim`/`eol`/`prodsynth`/`rusthyg`/`pgscan`/`dialect` 全 PASS。

## 6 教训

1. **深审的 file:line 必须回码坐实**：后端 5 条候选里 4 条的路径在仓库中根本不存在（`transfer_crypto.rs`、`sys_user_import_export_service.rs`）。"建议很具体"不等于"代码真的在那里"——本仓已多次栽在这上面，回码是唯一门槛。
2. **判据打在"结果"上会随环境漂**：`parse_query_end` 用"本地转换成功"当"纯日期"判据，在无 DST 的 +08:00 恒等价、永远测不出来；判据要打在**输入形态**（语法）上，转换失败是另一回事。
3. **三态折叠是独立缺陷族**：`Option`/`LocalResult`/`Result` 只要把"失败"与"没有"折成一个值，就必然在某个时区/某次抖动里变成错误行为。b239 的两处（datetime 解析、启动时间展示）是同一族的两份副本，横查时必须一起看。
4. **共享入口的"身份"不要从载荷推断**：新增/修改由**入口**决定；把判断建立在"载荷里有没有 id"上，任何占位值（`0`/`''`）都会翻转行为，而且这类缺陷只在"点新增"这一条路径上出现，列表/编辑都正常，极易漏测。
5. **采集面缺口要按"层"扫**：模糊搜索契约在 repository 有守卫、service 没有；控制台码页守卫在根仓有、子仓没有。同一句话的适用范围大于守卫的 glob 时，缺的那一侧就是"永远不会红"的盲区。
6. **守卫的判据要问"它会不会执行"**：注释掉的守卫、字符串里的守卫都不是守卫；用 `tokenize` 而不是正则，是这类"代码 vs 文本"问题的通用解（与 b236 的 `#[cfg(test)]` 假属性同族）。
7. **自己引入的红要当场认**：`docgate` 首轮红在我新写的公开 doc 注释链私有项上——b236 刚立过的口径，一批之内又踩，说明"新写 pub 文档时先想可见性"还没成为肌肉记忆。

## 7 终态

- 提交顺序：axum `f8bf1a1`（后端四项）→ vue `9a70c52`（前端两项 + 子仓守卫）→ 根仓 `21e4c8b`（台账 / CHANGELOG / TESTING / 三把脚本 / 悬挂基线）→ 本回填提交。
- 悬挂提交：本批 vue 提交时 lint-staged 生成的 WIP `2cc59e0`，树哈希尺 `tree=6c260fc = HEAD 9a70c52` 整树、diff 空输出；归档包装 `4f7c3a0`（覆盖 163→164 枚），复验 **17 枚 red=[]**。
- 三仓 tracked 干净、根仓 gitlink 与两子仓 HEAD 逐字符一致；无残留 cargo 进程、无临时库（冒烟用的 `_b239_smoke.db` 已删除）。
