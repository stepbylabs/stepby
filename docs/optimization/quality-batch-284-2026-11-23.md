# 质量优化台账 b284（2026-11-23）

## 1 起点与基线

- 起点：根仓 `cfa8b1d` / stepby-axum `18b8bed` / stepby-vue `06b6165`，三仓 tracked 干净、无 stash；悬挂 22 枚历史归档（`red=[]`）、门禁 120 把。
- 本轮性质：**第 57 个质量轮（变化面轮，全量断面仍 b283）+ 结清 b283 挂账 W1-W6 + 三路深审（后端链路 / 前端体验 / 主审独立扫描）+ 主审回码复核**。
- 本批分两段执行：W1-W5 在上一段提交（`c2c6636` / `f61e0e8` / `6ad8e7d` / `962b3e3` / `6eb7799`，工作树里留下 W6 半成品），本段收口 W6、修正其判据方向、补两项同类漏网，并新落地 3 项（迁移三态 / S3 时间 / 配置表单上限）。

## 2 复核方法（深审项一律回码坐实）

三路深审共 21 条候选（后端 6 / 前端 6 / 主审自发现 + 挂账清单复用），**回码后 11 条成立、10 条证伪或降级**。本仓深审幻觉仍是主要噪声源：

- 前端报的 `common.itemCount`（英文 `1 keys` 复数缺陷）在 `src/` 与 `src/i18n/locales/` 下**均不存在**（`grep -rn itemCount` 零命中）⇒ 幻觉，不立项。
- 前端报的"批量删除失败后清空选择集"证伪：`ids.value = []` 在 `.then()` 成功分支内。
- 后端报的"幂等键不含 method+path"证伪：幂等键是客户端生成的业务标识，服务端拼路径会让同一业务提交在重试时变成两次。
- 门禁路报的 `lib_face` / `doc_num_check.py` 在仓库中不存在。

**W6 半成品的判据方向错误是本轮最重要的发现**：见 §3-B0。

## 3 逐项落地与四维度横查

> 每项落地即四维度横查（同一判据 / 同一入口 / 同一渲染分支 / 共享工具全部调用方），关键项有变异实证。

### W1（P1）流程审批 `act` / `settle_node` 多步写收单事务 —— `c2c6636`

条件更新 task → 取消同轮 pending → 写流水 → 推进下一节点 → 同步单据投影原为四条独立提交。中途失败留下"task 已 approved、单据仍 pending 且无 pending 待办"的**不可自愈漂移**：W-9 巡检只告警不回写，重试撞条件更新 0 行返回 400，申请人也撤回不了（单据永久卡死）。

修法：仓储补 `_conn` 变体（单一实现 + 旧签名委托）——`find_by_biz_round` / `update_status_if_pending` / `cancel_pending_by_node` / `delegate_if_pending` / `cancel_row_if_pending` / `discard_row_if_approved`；`approve/reject`、`withdraw`、`countersign_del`、`delegate` 全部 `begin/commit`；`settle_node` 收 `&DatabaseTransaction`，聚合读走**事务连接**（SQLite 池 `max=1`，事务内读 `self.db` 会自锁，且旧快照判不出节点完成）；下一节点待办写外层事务（删除内层第二个 `db.transaction`）；`ChainProvider` / `ProjectionSync` 签名改 `&DatabaseTransaction`（HRTB 借用，不 clone）；`write_log` 统一收 `&impl ConnectionTrait`。

回归锁：`test_flow_approve_rolls_back_when_settle_fails`（预置下一节点唯一键冲突 ⇒ 断言 task/doc/流水三者全回滚），变异实证把状态更新移回事务外即精确转红。

### W2（P3）离岗转办 N+1 + N 事务 —— `f61e0e8`

逐条待办各查 3~4 次同一批数据（N 条 = 3N+ 查询），每条自开事务、第一条失败即中断 ⇒ 已转的已提交、后面的不转，残留待办归属已停用用户（无法登录、他人又不是 assignee）⇒ 单据永久卡死且无强制转办入口。

修法：`reassign_candidates` 一次查询预取（离岗用户 + 部门 + 候选可用性）+ `pick_reassign_target` 纯函数（禁自审 / 同租校验仍逐任务判定，跨租主管跳过并 warn，admin 回退豁免同租）；整批一个事务（改派 + 流水同生共死）；**冲突收敛**——目标已是同节点审批人时 `UPDATE` 必撞 `uk_flow_task_tenant_biz`，改为取消本行（减签语义）+ 写 `countersign_del` 流水 + `settle_node` 重聚合，不再让一条冲突行中断整批。

回归锁：`it_auto_reassign_conflict_cancels_row_instead_of_aborting_batch`（同节点两行 + 另一张可转单据），变异实证关掉冲突分支即复现 400 "数据重复"。

### W3（P3）录制删除三条 DELETE 收单事务 —— `6ad8e7d`

`purge_children`（步骤 + 运行记录）与 `delete_by_ids`（抬头）各自 autocommit ⇒ 中途失败留下"抬头还在、子行已删"的空心录制（列表显示 N 步、详情 0 步、导出与回放 400）。

修法：仓储补 `purge_children_conn` / `delete_by_ids_conn`（旧签名委托，单一实现）；`delete` 改 `begin/commit`。形状锁 `delete_recording_is_one_transaction` 锁住 `begin/commit` + 两个 `_conn` 各一次，并禁止非事务版残留。

### W4（P3）租户数据包先登记 running 再落盘 —— `962b3e3`

原实现先把整租户包体（含 `sys_user` 全列、口令摘要在内）写到磁盘再插备份日志：登记失败时接口 500 但文件已存在——没有审计行可查"这次导出发生过"，也永远不会被 `cleanup_excess_backups` 轮转（它只删有日志行的文件），成为**永久孤儿**。

修法：先插 `status=running` 登记行（`file_size=0`）→ 写盘 → 推进 `success/file_size`；写盘失败清理半份产物 + 登记行置 `failed`（回写失败则留 `running`，由 `reconcile_interrupted_backups` 收敛）。形状锁 `tenant_export_registers_before_writing_file` 四项。

### W5（P3）ip_location 四键配置收单事务 —— `6eb7799`

四次独立 upsert 且未校验**加密后**长度（`sys_config.config_value` 是 `VARCHAR(255)`，200 字符密钥加密后 330+）：PG/MySQL 在第 3 条抛 `22001`/`1406` 时前两项已提交 ⇒ "账号新、密钥旧"的半保存，界面两项都显示已配置、实际更新持续 401，重试继续失败在同一处。

修法：`save_config` 单事务；仓储补 `find_by_tenant_key_conn` / `find_platform_by_key_conn`（判存在与写入同连接）；`upsert_config_value` 只留连接版；新增 `ensure_envelope_fits` 按加密后长度对 `MAX_CONFIG_VALUE_LEN=255` 判定；handler 保存前预检两个凭据 → 400 **点名**字段与列宽。

### B0（P0）W6 半成品的判据方向错了：拿「资源 id」比「租户 id」—— 本轮最重要的修复

**缺陷**：W6 的落地方向是"分配的部门/岗位/角色必须存在且未软删"。半成品实现里：

```rust
let tids = self.role_repo.tenant_ids_by_ids(ids).await?;   // 只回 tenant_id 列表
let missing = Self::unresolved_related_count(ids, &tids);  // 却拿 role_id 去比
```

`tenant_ids_by_ids` 的返回值是 **tenant_id 集合**（`SELECT tenant_id`，丢配对）。于是
`unresolved_ids([role_id=2], [tenant_id=0])` ⇒ `2 ∉ {0}` ⇒ **判为缺失**。后果是**任何正常分配都 400**：
新增用户带角色、改数据权限带部门、保存数据规则带角色——全部被拒（P0 功能阻断）。

**为什么三条负例测试全绿**：它们请求的 id 恰好 ≠ tenant_id，期望的正是 400；
`unresolved_ids` 的错误实现也返回 400 ⇒ 负例完美通过。**没有正例的负例集，测不出方向反了**。

**修法**：

1. 三个仓储方法由 `tenant_ids_by_ids -> Vec<i64>` 改为
   `active_id_tenant_pairs -> Vec<(i64, i64)>`（`select_only` id + tenant_id，`del_flag='0'`）：
   **一次查询同时供存在性判据与租户归属判据**，不可能再拿错集合。
2. 5 处调用点（user 的 role/dept/post、role 的 data-scope dept、data_rule 的 role）统一改成
   `let resolved: Vec<i64> = pairs.iter().map(|(id, _)| *id).collect();` +
   `let tids: Vec<i64> = pairs.iter().map(|(_, tid)| *tid).collect();`。
3. 补**正例回归锁** `test_user_assignment_with_valid_ids_succeeds`：从真实种子取同租的
   部门/角色/岗位再建号，断言 200——这条在错误实现下必红（全部 400），是唯一能抓住方向反了的用例。
4. 形状锁 `existence_checks_compare_resource_ids_not_tenant_ids`（`common/batch_ids.rs`）：
   ① 生产码不得再出现 `.tenant_ids_by_ids(` 调用；② 每处 `unresolved_ids(` 的调用文件必须同时有
   `active_id_tenant_pairs` 与 `resolved` 变量；③ 判存在性的文件集合 ⊆ 做配对查询的文件集合。

**变异实证**：把判据退回"用 tids 比"⇒ 正例 400；退回 `tenant_ids_by_ids` ⇒ 形状锁点名。

### W6（P3）从属 id 必须全部解析到未删除行 —— 本段收口

- 仓储三层（dept/post/role）的批量查询加 `del_flag='0'`（已删行的 `tenant_id` 仍然合法，
  不过滤会把"分配一个已删除资源"放过去：绑定行照写、读侧过滤后不显示 ⇒ 管理员以为已分配、实际静默失效）。
- 5 个分配入口全部加"缺失 ⇒ 400 点名数量"：用户建改（role/post/dept）、角色数据权限（dept）、
  数据规则（role）。i18n 中英各 3 条（`dept/post/role_missing_or_deleted`）。
- `resolve_user_tenant` 的主部门解析改走 `find_by_ids`（过滤软删）；**编辑时主部门没换就不重解析**——
  历史库可能挂在已删部门上，重解析会让"改昵称/停用"这类无关编辑一起失败，而它并没有产生新的坏绑定。
- 回归锁 `test_user_and_role_assignments_reject_missing_or_deleted_ids`（软删部门/岗位/角色 + 从不存在的 id 四种负例）
  + 上面那条正例。

### W6-b（P2）同类漏网一：角色菜单授权不校验菜单存在 —— 本段补

**缺陷**：`create_role` / `update_role` 的 `menu_ids` 只过两道判据——`ensure_menus_in_package`（套餐白名单）
与 `ensure_menus_filter_coverage`（不可授予 perms）。两者都是"对**查到的那部分**判合规"：
`find_perms_by_ids` 带 `del_flag='0'`，缺失/已软删的 id 根本没有行 ⇒ 两道判据都不点名它，
而写入侧 `sys_role_menu` 照插 ⇒ 读侧菜单树不显示 ⇒ 管理员以为已授权、实际没有。

**修法**：新增 `ensure_menus_exist`（`unresolved_ids` 比对 `find_perms_by_ids` 回读的 id 集合，
缺失 ⇒ 400 点名数量），在 create / update 的 `menu_ids` 分支**排在最前**（顺序契约与用户侧一致：
先存在 400，再套餐 403，最后可授予 403）。i18n 补 `menu_missing_or_deleted`。

### W6-c（P2）同类漏网二：字段权限可写给已删除角色 —— 本段补

**缺陷**：`ensure_role_tenant_allowed` 用 `Entity::find_by_id`（不过滤 `del_flag`）⇒ 给已删除角色保存
隐藏字段矩阵照样成功。配置写进 `sys_role_field_perm`，而角色在管理端已不可见（读侧按 `del_flag` 过滤），
成为"看不见也删不掉"的残留；角色行若被复活/主键复用，隐藏字段会意外生效。

**修法**：改用 `role_repo.find_by_ids`（与 W6 同一软删判据，单一事实源），404 语义不变
（字段权限是角色维度的单资源，不是批量分配，用 404 比 400 更自然）。

### M1（P0）半初始化库被永久判成"存量库"，残缺 schema 照常启动 —— 本段新增

**缺陷**：`run_migrator_if_fresh_db` 的判据是"`seaql_migrations` 表是否存在"。而 `Migrator::up`
的**第一条动作就是建这张表**——一旦它在早期迁移上失败（磁盘满 / 权限 / 方言差异），库就停在
"迁移表在、业务表不在"的形状；下一次启动判成存量库 ⇒ **永久跳过**，服务带残缺 schema 起来，
日志只剩 `info 检测到存量库，跳过 Migrator::up`，真实原因（那次失败的启动）被埋掉。
`docker compose up` 首次失败后重启即复现。

**修法**（三态判据，每态可证伪）：

| 迁移表 | 核心表（`sys_user`） | 处置 |
|---|---|---|
| 有 | 有 | 存量库，跳过（升级路径不变） |
| 有 | 无 | **半初始化**：补跑 `Migrator::up`（sea-orm 对已应用版本幂等） |
| 无 | 有 | **拒绝启动**：迁移记录被删而业务表还在，自动补跑会重放 `ALTER` 类迁移 |
| 无 | 无 | 全新库：全量建表 |

另加**跑完校验** `run_up_and_verify`：`up` 返回 `Ok` 只证明"它认为没有待应用项"，不证明"库里版本齐全"。
所以回读 `seaql_migrations` 的 `version` 集合，断言覆盖 `Migrator::migrations()` 的全部版本名，缺一个就点名拒绝启动。
`up` 失败的错误文案补一句"修好根因后可直接重启（不会因迁移表已建而永久跳过）"。

回归锁 `initialize::tests::migrator_state_tests` 三条：全新库跑完 + 二次调用跳过、半初始化库补跑、
有业务表无迁移记录时拒绝且不写迁移表。**变异实证**：`has_core` 写死 `true`（退回旧判据）⇒
半初始化用例红在"补跑后核心表必须存在"，全新库用例红在"拒绝启动"。

### S1（P2）S3 列表的修改时间恒为 0 —— 本段新增

**缺陷**：`S3Backend::list` 把 `modified_secs` 写死 0，注释是"如需请扩展解析 LastModified"。
`ListObjectsV2` 本来就返回 `LastModified` ⇒ S3 档下文件管理页**全部显示 `1970-01-01`**、
按时间倒序毫无意义（用户以为文件是 1970 年上传的）。

**修法**：`StorageObject.modified_secs` 改 `Option<i64>`（`None` = 后端不提供，**不得折成 0**）；
S3 解析 `LastModified`（RFC3339 + 无时区兼容兜底，解析不到才是 `None`）；local 的
"时间读不出来"也由 `unwrap_or(0)` 改 `None`；handler 展示 `None` 为 `-`，排序按 `Option` 降序
（`None` 排最后，不靠字符串 `-` 参与字典序）。

回归锁 `contents_last_modified_parses_or_stays_none` 四种形态（规范 RFC3339 / 无时区 / 缺失 / 空串）。

### F1（P2）参数配置表单不封顶，超长提交必 400 且不点名字段 —— 本段新增（前端）

**缺陷**：后端 `garde(length(max = 100))` 管 `config_name` / `config_key`，前端表单两个 `el-input`
**没有 maxlength**（同页 `configValue` / `remark` 早就有 500 封顶）。输入 101 字符提交 ⇒ 通用参数错误，
用户不知道是哪个字段、也不知道上限是多少。

**修法**：两个输入框补 `maxlength="100"` + `show-word-limit`，与同页其它字段同口径。

## 4 证伪与挂账

- **证伪**：前端 `common.itemCount`（key 不存在）；"批量删除失败后清空选择集"（清空在成功分支）；
  "幂等键不含 method+path"（与客户端幂等语义相反）；门禁 `lib_face` / `doc_num_check.py`（路径不存在）。
- **降级/不立项**：`reportsub` 深监听（同 tick 多次赋值，watcher 按批次只触发一次）；
  MonitorServer 无 `latestRequest`（`useVisiblePolling` 在途不叠加 + 采样语义）。
- **维持挂账**：
  - `like_escape` 的 12+ 处 `.like()` 无 ESCAPE 子句（b240 已登记，需专项一轮 + 全量验证）。
  - 分片上传无取消能力（前端 #1）：`FileUpload` / `upload.ts` 需要 AbortController 贯穿上传与合并，
    并保证"取消后已上传分片清理"——是产品能力缺口而非缺陷，需单独立项。
  - 缓存页"全量渲染 + 静默截断"（前端 #2）：5000 条键参与渲染与分页、超过 5000 无提示；
    需要后端返回 `truncated` 契约，跨端改动。
  - 归档下载"孤儿文件"（后端 #6）：下载后 `finalize` 失败留 512MB 文件，建议与 W4 同族补补偿删除，
    下一轮候选。
  - **表单长度上限的同类抽查**（F1 的四维度横查）：`UserFormDialog`（30/11/50/30/20/500）、
    `notice`（标题 50）、`dept`（4 处）、`post`（2 处）、`webHook`（4 处）均已有 maxlength；
    `scimGroup` 表单 0 处、`task` / `job` 各 1 处，需下一轮逐个核对后端 `garde` 上限后补齐。

## 5 验证汇总（只测变化面，但共享工具改动触发了全量）

- 后端：`cargo fmt --all` 干净；`cargo check --all-targets` **0 error / 0 warning**；
  `cargo clippy --all-targets --all-features -- -D warnings` **0 warning**；
  `RUSTDOCFLAGS="-D warnings" cargo doc --no-deps --document-private-items` **EXIT 0**
  （首轮红在 `sys_role.rs` 的 `[`Self::tenant_ids_by_ids`]` 失效链接——方法改名后文档没跟，已改）。
- **全量 lib 测试：`2545 passed / 0 failed / 1 ignored`（EXIT 0，227s）**——本轮改了
  `common/batch_ids.rs`（共享工具），按 AGENTS 必须跑全量级联，实测全绿。
  首轮暴露 2 条既有测试的契约冲突，均按"守契约优先"处置：
  - `it_data_scope_rejects_cross_tenant_dept_ids` 的 ② 段断言"不存在的部门应跳过"——
    那是 b283 W6 之前的旧口径，改为断言 400 + 点名（并写清收紧理由）。
  - `test_missing_role_rejects_whole_batch_with_no_rows_written` 断言"必须点名缺失的那个 id"——
    实现从"只回数量"改为**数量 + id 列表**（`format_ids_for_error`，上限 10 个 + `…`）。
  - 第二轮又暴露 `i18n_placeholders_match_tr_call_args`：`resolve_user_tenant` 的第 4 处调用
    没传新加的 `ids` 占位符 ⇒ 补上。**这条守卫正是"改文案必须横查所有调用点"的机械化兜底**。
- 变化面单测：`common::batch_ids` **9/9**（含新形状锁、`unresolved_ids` 四条语义、
  `format_ids_for_error` 截断）、`initialize::tests::migrator_state_tests` **3/3**、
  `storage::s3` **16/16**（含 `LastModified` 四形态）、`common::i18n::tests` **20/20**、
  `integration_tests::data_scope_tenant` / `tenant_binding_guard` 各 1/1。
- 前端：`vue-tsc --noEmit` 0；改动文件 `eslint` 0 / `prettier` 0；`config/lockedKeysState.test.ts` **5/5**。
- 门禁子集（24 把）：`docgate` / `docnum` / `docnumsynth` / `dupdoc` / `docdelta` / `docdeltasynth` /
  `metricsdoc` / `mdtable` / `mdtablesynth` / `heading` / `headingsynth` / `manualnum` / `manualnumsynth` /
  `nclaim` / `nclaimsynth` / `ncite` / `ncitesynth` / `placeholder` / `placeholderbg` / `pcdisc` /
  `eolcheck` / `eolsynth` / `prodsynth` / `rusthyg` **PASS 24 / FAIL 0 / UNRUN 0**。

## 6 教训

1. **没有正例的负例集，测不出判据方向反了**。W6 三条负例在"拿资源 id 比租户 id"的实现下全绿，
   而真实功能**全量 400**。凡"拒绝类"判据，必须配一条"合法输入必须通过"的正例——它才是方向的锚。
2. **一次查询若丢配对，就别让它同时供两条判据**。`tenant_ids_by_ids` 只回租户集合，被误当成
   "已解析 id 集合"用了整整一轮。改成 `active_id_tenant_pairs` 后**结构上不可能再拿错**——
   与 b240 的"单一构造点"同一思路：让错的写法无处可写，比加注释提醒更可靠。
3. **"表存在"不等于"库可用"**。迁移判据必须钉在**业务不变式**（核心表 + 版本全覆盖）上，
   而不是副产品（迁移记录表）是否存在。副产品先于主产品创建时，"失败"会被下一次启动读成"成功"。
4. **`Ok` 不等于"做完了"**。`Migrator::up` 返回 `Ok` 只说明"没有它认为待应用的项"；库是否真的
   版本齐全，只能回读记录自己断言（与 b240 的"`--count` 是事实、注释里的数字是记忆"同族）。
5. **`Option` 与 0 是两件事**。S3 时间写死 0 让界面显示 1970，用户读到的是假事实；
   "后端不提供"必须是 `None` 并由展示层说"不知道"（`-`），不能找一个像数据的值顶替。
6. **同一判据的副本要按"资源维度"扫**：W6 只扫了"用户分配"（角色/岗位/部门），漏了
   "角色授权菜单"与"字段权限绑定角色"两个维度——它们用的是不同的仓储方法，但判据是同一句话。

## 7 终态

- 提交顺序：axum（W1-W5 上一段：`c2c6636` / `f61e0e8` / `6ad8e7d` / `962b3e3` / `6eb7799`；
  本段 W6+B0+W6-b/c+M1+S1：`9d7c03e`）→ vue（F1）`758c4d6` → 根仓 `47ded0`（台账 + CHANGELOG + gitlink）
  → 回填提交。
- 终态哈希：axum **`9d7c03e`** / vue **`758c4d6`** / 根仓 **`47ded0`**。
- 悬挂提交：起点 22 枚历史归档；本批 vue 提交时 lint-staged 生成 WIP `134d6cf`（tree=554817 = HEAD
  `758c4d6` 整树、`git diff --name-only` 空输出）⇒ 归档包装 `1b8b547`（覆盖 184→185 枚），
  dispositions 登记完整 40 位 sha 与树哈希证据，复验 **22 枚 red=[]**。
- 三仓 tracked 干净、gitlink 逐字符一致；无残留 cargo 进程。
