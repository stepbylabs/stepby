# 质量批次 b477：审批超时扫描候选饥饿 + 撤回缺单据闸 + 调度器记账原子性 + 设计器行键/预览竞态

**日期**：2026-12-05
**起点**：b476 已提交（三仓干净）。根仓 HEAD=f01ec3a / axum=8383742 / vue=0faf246。

---

## 1. 立项方式

沿 b473–b476 工作流：并行双端只读深度审计（本轮首次覆盖上轮明确未扫的三个超大设计器与
scheduler/oper_log/permission/sys_flow 未扫段）→ 逐条回码核实（审计结论一律当假设）→
按族修复 + 每项修后横向检索 → 变化面测试 → 门禁逐把 → 文档 → 每项独立 commit（不推送）。

---

## 2. 后端

### 2.1 P1：审批超时扫描候选集饥饿（`repository::sys_flow_task::find_timeout_candidates`）

**病根**：查询只筛 `status='pending' AND due_at<now`，按 `due_at ASC` 取 limit（默认 200）。
已提醒过、未到升级周期的行**仍是 pending 且已超期**，每轮都被查回来，在服务层只走
`skipped` 分支，却**占满 limit 名额**。一旦超期待办超过 200，新超时（due_at 更晚）的待办
永远排不进候选集 ⇒ 首次提醒**永不发出**，而计数只表现为 `skipped` 变多，运维看不出异常。

**修法**：候选集改为"本轮确实需要动作"的行——
`last_reminded_at IS NULL`（首次提醒）**OR** `last_reminded_at <= now - remind_escalate_days`
（已进入升级周期）。关闭升级（days=0）时只取未提醒行（不能把截止算成 `now`，否则所有已提醒行
重新挤进候选集，比原缺陷更糟）。服务层构造截止时刻并传入，与 `should_escalate` 同源。

**测试**：形状锁 `timeout_candidates_only_include_actionable_rows`（候选查询必须含两支 OR，
服务层必须由 `remind_escalate_days` 派生截止时刻）；集成测试 `test_flow_timeout_scan_idempotent`
判据随行为更新——第三轮不再是"1 次 skipped"，而是"该行不进候选集 + 时间线只有一条提醒流水"
（后者才是用户可感知的事实，且覆盖了去重本身）。

### 2.2 P1：撤回未进单据写闸（`sys_flow_service::withdraw`）

**病根**：`approve_or_reject` / `countersign_add` / `countersign_del` / `resubmit_demo` 都在
`flow_act_key(tenant, biz_type, biz_id, round)` 的 `with_write_guard` 内执行，唯独 `withdraw`
直接 `db.begin()`。审批人在闸内置 task=approved 并回写单据投影，申请人同时撤回在无闸事务里
`cancel_pending_by_biz` + 写 doc=withdrawn，两条事务对 doc 同一行各写各的，后提交者用自己旧
快照覆盖 ⇒ **task 已 cancelled 而单据终态 approved**（或反之），前端自相矛盾、W-9 巡检报漂移，
只能人工修数。

**修法**：拆为 `withdraw`（抢闸：先 `task_by_id` 校验申请人 → `flow_act_key` → `with_write_guard`）
+ `withdraw_locked`（闸内重做 `biz_type` 注册校验 + 原事务）。形状锁
`flow_act_entries_are_wrapped_by_document_write_guard` 的成员表补 `withdraw`。

**变异验证**：把 `with_write_guard(...)` 换成直接 `self.withdraw_locked(...)`，形状锁当场红并
精确点名 `async fn withdraw( 必须包在 with_write_guard 内`。恢复后绿。

### 2.3 P1：调度器记账原子性（`scheduler::remove_job` / `update_job`）

**病根**（两处同族，都是"记账先动、调度器动作后动"）：
- `remove_job` 先从 `running_jobs` 取走 guid 再 `scheduler.remove`；remove 失败时**记账已丢**，
  该 job 此后在任何入口看来都"未注册"，旧注册继续按原 cron 触发到进程重启——用户点了暂停/删除，
  任务却还在跑。
- `update_job` 在摘除旧 guid 失败时只 WARN 返回 Ok；旧 guid 已被新 guid 覆盖、无法再被摘除
  ⇒ 同一任务**双注册、双倍副作用**（推送/清理类跑两遍），而界面显示"更新成功"。

**修法**：
- `remove_job`：`scheduler.remove` **成功之后**才删记账；失败保留记账并返回 Err（调用方可重试，
  重试仍能找到同一 guid）；删记账时校验"仍是我刚摘的那个 guid"，防并发 add 后误删新记账。
- `update_job`：旧 guid 摘除失败时**回滚新注册**（摘掉 new_guid、记账恢复为 old_guid）并返回 Err。
- `resync_jobs_after_restore`（备份恢复后的整体重同步）补 `JOB_SCHED_GATE`——它是此前唯一
  不持闸的调度器写入口，与 `edit_job` 交错会在调度器里留下无人记账的孤儿注册。

形状锁 `every_job_write_holds_the_scheduler_gate_before_db_access` 成员表由四入口扩到五入口，
调度器调用清单补 `reload_jobs`。

### 2.4 P2：操作日志响应体读失败回传空体（`middleware::oper_log`）

**病根**：`resp_content_length` 用 `unwrap_or(0)`，把"没有 Content-Length（chunked / 流式）"
与"0 字节响应"混成一档，于是流式响应掉进"正常缓冲"分支；实际长度超过 `BODY_READ_LIMIT`（10MB）
时 `to_bytes` 失败、body 已被消费无法透传，代码把失败折成空字节却**原样回传 200** ⇒
客户端收到 "200 + 空响应体"（流式 CSV/文本导出必现）：数据静默丢失。

**修法**：`resp_content_length` 改为 `Option<usize>` 三态：
- `None`（无 Content-Length）⇒ **不缓冲直接透传**，json_result 记 `[streaming response, not buffered]`；
- `Some(len) > MAX_BODY_BYTES` ⇒ 原有直通分支（不改）；
- 其余 ⇒ 缓冲 + 脱敏（原有路径）。
顺带把 `is_write_method` 纳入 `PATCH`（贯穿口径按语义收齐；当前 PATCH 只在 SCIM 公开段且另经
`sys_audit_change` 审计，该维度无实际越权面，但新增 PATCH 写路由时本函数是唯一闸口）。

**测试**：新增形状锁 `missing_content_length_streams_past_instead_of_buffering`（该分支不得含
`to_bytes(`、必须原样透传、且必须排在响应体缓冲之前，附变异自检）；
`test_is_write_method_webhook` 补 PATCH 断言。`cargo test --lib middleware::oper_log` 55 passed。

---

## 3. 前端

### 3.1 P1：流程设计器节点行以可编辑字段作 key（`views/flow/designer/index.vue`）

**病根**：`:key="n.id"` 与 `@update:model-value="onNodeIdChange"` 同源。用户改节点 id 时每敲
一个字符 key 就变一次 ⇒ Vue 销毁并重建整张 el-card，输入框 DOM 被替换，**焦点丢失**（每敲一个
字都要重新点一次输入框）；把两个节点改成同一 id（或都清空）时出现重复 key，两卡按 key 复用
补丁，审批人/多签模式/阈值显示到**错误行**上。这与 b273 给边做的修复同族（那里用 `uiKey`），
此处漏改。

**修法**：新增 `interface NodeFormRow extends FlowGraphNode { uiKey: number }`；节点的每个创建点
统一经 `nodeRow()` 发号；节点与边共用单调发号器 `nextUiKey()`（原 `edgeUiKeySeq`/`nextEdgeUiKey`
收敛为别名）；`buildGraphJson` 保持显式挑业务字段，`uiKey` 不外泄。

**测试**：新增守卫 `nodeRowKey.guard.test.ts`（节点/边 v-for 都必须绑 `*.uiKey`、发号器存在、
合成双向 + 源消失 fail-closed）。变异验证：把节点 key 改回 `n.id`，守卫当场红。

### 3.2 P2：报表快照预览取数竞态（`views/system/report/index.vue`）

**病根**：`loadPreview` 是"点行 → 发请求 → 写 snapshot/previewError/loading"，无任何作废机制。
慢网下先点报表 A 再点 B，A 的响应后到会把 A 的快照写进 B 的预览框——用户拿 B 的报表名核对 A
的数据。与 `report/dataset` 的 b476 `previewGuard` 同族，本页漏改。

**修法**：新增 `previewGuard = createLatestGuard()`，三处落地（快照/失败态/loading）都判票。

**测试**：新增 `previewRace.test.ts` 两例（旧响应不得覆盖新快照；旧响应的 finally 不得关新请求
的 loading、不得写失败态）。变异验证：去掉 finally 判票，第二例当场红。

### 3.3 P2：表单构建器复制节点 renderKey 同毫秒重复（`views/tool/build/index.vue`）

**病根**：`createIdAndKey` 用 `+new Date()` 发 `renderKey`。复制一个含 ≥2 字段的行容器时，
`children.map(createIdAndKey)` 在**同一个同步循环**里跑完，所有子项取到同一毫秒值 ⇒ 兄弟节点
renderKey 重复 ⇒ 删除其中一个子字段可能删掉另一个、输入内容串到相邻行。时间戳在同一 tick 内
不可能单调，这是必然而非"偶发"。

**修法**：`renderKey` 改为与 `formId` 同源的 `idGlobal` 发号（严格单调唯一）；
`cloneComponent` 同步改用 `clone.renderKey = clone.formId`（连续两次添加也不再撞 key）。

**测试**：新增 `renderKeyUniqueness.test.ts`（函数体不得用 `+new Date()` 发 renderKey、
必须来自单调发号器、递归分支存在，合成双向）。变异验证：改回时间戳，守卫当场红。

### 3.4 P2：表单构建器画布复用模块级默认数组（"放弃修改"后旧内容复活）

**病根**：`drawingList = ref(drawingDefaultValue)` 直接包住模块数组。本页无 keep-alive，每次进入
都是真重挂载，但用户加的节点仍留在那个模块数组里；`initDrawingDefaultValue` 因数组非空不再
重置 ⇒ "编辑后离开 → 确认放弃"再进入时，刚放弃的字段原样回到画布，`dirtySnapshot` 也以它为新
基准（再次离开不再提示），用户可直接导出含"已放弃"字段的表单。

**修法**：`drawingList` 初值改为 `JSON.parse(JSON.stringify(drawingDefaultValue))` 深拷贝；
`activeData` / `activeId` 取自这份画布副本（不再指向模板对象）。模块数组从此只作模板。

### 3.5 P2：表单构建器删除嵌套子字段后选中跳到无关顶层组件

**病根**：`drawingItemDelete` 用**子项下标**去索顶层 `drawingList`，删除行容器内第 3 个字段后
属性面板切到另一个顶层组件——用户以为在改刚删位置附近的字段，实际在改别处的 label/placeholder。

**修法**：删除后优先选同容器内相邻项；容器空了则回落到顶层画布（若仍有）；只在顶层删除时才用
顶层下标。

### 3.6 P2：流程图"有条件"字段名留空时条件被静默丢弃（`views/flow/designer/index.vue`）

**病根**：`buildGraphJson` 只在 `hasCondition && condField` 时才带 condition。用户勾选"有条件"、
填了比较符与值却漏填字段名，保存成功且无任何红字，落库的边是**无条件边**，flow 引擎随后无条件
走该分支；界面显示"带条件"、扫描器 `validateGraph` 看不到（它只校验已存在的 condition）。

**修法**：`handleSave` 在 `buildGraphJson` 之后、校验之前，把 `hasCondition && !condField.trim()`
的边收集成可见错误 `flowDef.edgeConditionFieldRequired`（zh/en 成对），与既有 `validationErrors`
清单合并呈现并阻止保存。键放在 `flowDef.*` 顶层而非 `flowDef.validate.*`——后者是纯函数
`validateGraph` 的产出域，`flowGraph.test.ts` 有守卫禁止"纯函数从未产出的死消息"，而本判据读的是
编辑器表单态（`hasCondition`/`condField`），产地在页面。

---

## 4. 判定误报（不修，落账）

| 条目 | 判定 | 理由 |
|---|---|---|
| 审计称"拖拽入行容器被误判成面板克隆，选中态错位" | 误报 | `onEnd` 只挂在 `panelSortable`（左侧面板）上；画布与行容器内层 sortable 都没有 `onEnd`，"从画布拖入行容器"根本不触发该分支 |
| 审计称"timer 未清理 / await 后写 ref 无守卫在三个设计器区" | 误报 | 逐一核对：设计器走 `listGuard/detailGuard/diffGuard`，录制走 `detailGuard/replayGuard` 且 finally 判票，构建器无网络取数 |

---

## 5. 同类横向检索

| 维度 | 检索范围 | 结论 |
|---|---|---|
| 单据级复合决定写闸 | `flow_act_key` 全部成员（approve/countersign_add/countersign_del/resubmit/withdraw） | 本轮补齐 withdraw，五入口齐全（形状锁成员表同步） |
| 调度器记账与动作顺序 | `running_jobs` 全部写入点（add/remove/update/reload） | remove/update 改为"动作成功后才动记账"；add 本就是先 add 后记；reload 逐条 remove 后由 load 重建 |
| 调度器写入口持闸 | 全部会动 scheduler 的 service 入口 | 五入口（add/edit/delete/change_status/resync）齐全，形状锁已扩成员表 |
| 响应体缓冲决策 | `to_bytes` 两处（请求/响应） | 请求侧 b408 已 fail-closed 413；响应侧本轮补三态（无长度 ⇒ 不缓冲） |
| 前端 v-for key 用可编辑字段 | 设计器（节点/边）、构建器（画布项/子项/regList/options） | 节点（本轮）+ 边（b273）；构建器 renderKey（本轮）+ RightPanel 两列表（b189 stableRowKey） |
| 预览/详情取数竞态 | 页面级 detail/preview 取数 | report 预览（本轮）；dataset（b476）；tenant 能力位（b476）；alert 评估（b217） |

---

## 6. 变化面测试

| 面 | 命令 | 结果 |
|---|---|---|
| Rust 格式 | `cargo fmt --check` | 0 差异 |
| Rust lint | `cargo clippy --lib --all-targets` | 0 告警 |
| 操作日志 | `cargo test --lib middleware::oper_log` | 55 passed |
| 任务/调度器 | `cargo test --lib sys_job` / `cargo test --lib scheduler` | 29 / 58 passed |
| 流程服务 | `cargo test --lib sys_flow` | 22 passed |
| 流程集成 | `cargo test --lib integration_tests::flow` | 54 passed |
| 租户审批人 | `cargo test --lib flow_approver_tenant` | 8 passed |
| 写闸集成 | `cargo test --lib write_guards` | 10 passed |
| 操作日志集成 | `cargo test --lib integration_tests::sys_oper_log` | 11 passed |
| 备份/字典/回收站/任务/租户域名 | `cargo test --lib {backup,dict,recycle,task,tenant_domain}` | 35 / 40 / 37 / 50 / 19 passed |
| 前端类型 | `vue-tsc --noEmit` | 0 错误 |
| 前端格式 | `prettier --check`（变化文件） | 全部通过（build/index.vue 与 nodeRowKey 守卫已 --write） |
| 前端单测 | `vitest run`（flow/designer + tool/build + system/report + i18n） | 21 文件全 passed（flow design 4 / tool/build 8 / report 2 例） |
| 反应式双跳/变异 | 见 §2.2、§3.1、§3.2、§3.3 各自变异记录 | 4 处变异全部当场红并精确点名 |

按「每十轮一次全量」纪律，本轮不做全量；**下次全量 b480**。

---

## 7. 门禁

| 门禁 | 结果 |
|---|---|
| ts_export_audit | 声明 89 = 实出 89 = 库内 89，正文逐字相同 ✅ |
| link-audit（`scripts/verify/link-audit.mjs --gate`） | L0/L1/L2 均 0 硬缺陷（L3 30 / L4 36 信息级）✅ |
| tenant-audit `--full --gate` | PASS（基线 0 → 当前 0，扫 617 文件 / 候选 8 条）✅ |
| md_table_guard | 486 文件全部表格列数一致 ✅ |
| doc_num_guard | 手册数字与代码事实一致 ✅ |
| doc_heading_guard | 无重号、无悬空引用 ✅ |
| doc_delta_guard（commit 前） | 3 份未提交 .md / 新增 301 行，无静默删标题、无无出处抄本 ✅ |
| n_claim_check | 411 份台账 / 1 处未开工声明均未被证伪 ✅ |
| n_ref_check | 引用侧全部有载体（0 未在册）✅ |

---

## 8. 结论

- 后端 4 项（3 P1 + 1 P2）+ 前端 6 项（1 P1 + 5 P2）全部当轮闭环，无挂账、无 TODO/占位/mock。
- 三条 P1 属同一类"动作与记账/闸门顺序颠倒"：撤回缺单据闸、调度器先删记账再摘注册、
  超时扫描候选集被无需动作的行占满。修法统一为"先做不可逆/权威动作，再动派生记账"。
- 四组变异验证（撤回闸、节点 key、预览 finally、renderKey）全部当场红，证明判据可证伪。
