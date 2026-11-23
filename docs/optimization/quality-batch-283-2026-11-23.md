# 质量批次 b283（2026-11-23）

- **轮次**：第 56 轮·变化面轮（b282 后一轮；按"每十轮一次全量"规则只测变化面 + 受影响面，全量断面仍为 b280）。
- **起点**：根仓 `ef6e152` / axum `88e2a00` / vue `06b6165`，三仓干净；悬挂 22 枚全在基线；门禁 120 把。
- **来源**：四路新方向深审（① 数据访问层正确性/性能；② 多步写事务边界；③ 前端实时通道与跨页状态；④ 导入导出与文件链路）+ 主审独立横查（i18n 缺键、分页排序、后端路由与前端调用对账、TODO/占位扫描）。
- **深审幻觉率**：Explore-3（前端实时通道）**6 条全部证伪**——`api/flow/transfer.ts`、`clearCacheAll`、`http.ts` 均不存在，`pageSize: 9999` 全仓无此字面量，`errorLog:31` 实为模板块，导出表头本就 (zh,en) 双语。Explore-4 5 条中 2 条成立、2 条证伪、1 条浏览器侧非缺陷。Explore-1 6 条全部成立（1 条定性修正）。Explore-2 6 条中 4 条成立、1 条待办、1 条证伪。**file:line 必须回码，本轮再次实证**。

## 1. 落地项

| 编号 | 缺陷 | 修复 | 危级 |
|---|---|---|---|
| B1 | `common/dataset_sql.rs` 的白名单只拦 DML/DDL，**不拦文件/OS 函数**：`SELECT pg_read_file('/etc/passwd')` 保存与试跑双通过；默认部署（`deploy/docker-compose.db.yml` 的 `POSTGRES_USER=stepby`）是超级用户 ⇒ 租户报表作者可读数据库进程可读的宿主机文件（`/proc/self/environ` 里的 DB/JWT 凭据）。AI 问数面（`ai::sql_guard`）早已按函数形状拒绝同类函数，两个入口两套口径。 | 新增 `common/sql_funcs.rs` 作**单一事实源**（危险函数 40 项 + `into/outfile/dumpfile` 子句）；`ai::sql_guard` 删除本地清单改引共享常量；`dataset_sql::validate_select_template` 增加"函数调用形状 + 危险子句"两条判定。保存/试跑/大屏校验三处共用同一校验器，一次修复全覆盖。 | P1（安全） |
| B2 | 批量导入的**更新分支**只有"跨租户"一条校验，缺单条 `edit_user` 已有的垂直越权（`check_vertical_auth_by_user_id`）与平台超管保护（admin_disable/admin_role/admin_post）⇒ 持 `system:user:import` 的租户操作者可用一份 xlsx 停用/搬走比自己更高的用户（含超管），绕开单条入口的 403。 | `import_users` 增加 `operator_user_id` 入参；**始终**预取目标用户角色集（超管保护对平台操作者也生效，与 `edit_user` 一致），租户操作者另取"自身最小 role_sort"（两次批量查询，避免逐行 N+1）；判定抽成纯函数 `import_update_denied`（Allow/SuperAdmin/HigherRole）；角色层级比较仅租户操作者进行（平台操作者是层级顶端，与 `ensure_*` 的 tid=0 放行同口径）。 | P1（安全） |
| B3 | 批量导入按**固定列下标**解析（`COL_LOGIN=0`…），Excel 列顺序一变即数据错位；同类型列互换（姓名/部门）能静默写错。 | `parse_import_rows` 改按**表头名**映射（中英双语 + 常见别名），必需列缺失返回 400 并点名缺哪几列；列顺序任意、未知列忽略。返回类型改 `Result`，唯一调用点上抛 `bad_request`。 | P2（正确性） |
| B4 | 8 处分页只按**非唯一列**排序，翻页会重复/漏行：角色（role_sort，新建默认 0）、字典数据（dict_sort）、登录日志（login_time 秒级）、操作日志（oper_time 秒级）、流程待办（同一事务批量创建、create_time 相同）、任务中心、任务日志、备份日志。 | 每处补主键 tiebreaker（动态排序分支同样追加）；动态排序不唯一（如 status）时同样由主键兜底。 | P2（正确性） |
| B5 | 角色"已授权/未授权用户"列表先把**全部成员 id** 取回再 `IN (...)`：成员数 > SQLite 绑定参数上限（32766）时整页 500，PG/MySQL 生成巨量 IN。 | 过滤下推为子查询 `user_id IN (SELECT user_id FROM sys_user_role WHERE role_id = ?)`（未授权为 `NOT IN`）；删除服务层预取与空集早退。 | P2（可用性） |
| B6 | 用户导出上限 50_000 行，后处理的三个批量查询把 ids 直接进 `IN (...)` > 32766 ⇒ SQLite 大导出整页 500。 | 新增 `batch_ids::IN_CHUNK = 900`（兼容 SQLite < 3.32 的 999 上限）并三处分片合并（角色关联 / OAuth 绑定 / 兼职部门）。 | P2（可用性） |
| B7 | SCIM 组成员写入把唯一冲突当普通错误 catch 后继续：PostgreSQL 会把**整个事务**置为 aborted，后续语句全部失败 ⇒ 并发成员写让整批同步 500（其它库静默回滚）。 | 两处 insert 改 `ON CONFLICT DO NOTHING`（显式冲突目标列：`(user_id, role_id)` / `(user_id, dept_id)`），"已存在"变成幂等成功。 | P2（健壮性） |
| B8 | 分片上传进度/断点续传在 async handler 里直接调同步 `received_from_disk`（`read_dir` + 逐条目 `symlink_metadata`，上限 10_000 片）⇒ 慢盘下单次数十毫秒占用 Tokio worker，多用户并发上传表现为整机延迟抖动。 | 新增 `received_from_disk_async`（`spawn_blocking`，语义逐条相同、JoinError fail-closed），三个调用点（merge + 两个 handler）改走异步入口；新增形状锁——生产视图里定义模块之外出现同步调用即红。 | P3（可靠性） |
| B9 | `sys_flow_service` 模块文档声称单据投影"与 task/log **同一事务内**同步"，代码实际是四条独立语句（`?` 逐个上抛）——注释声明了代码并不保证的不变式。 | 订正文档为真实现状（条件更新 → 流水 → 投影，非同一事务；失败由 W-9 巡检**告警**、不回写），并登记收进单事务的改造为下一轮首项；在完成前禁止任何文档声称"原子"。 | P2（文档诚实性） |

## 2. 同类横向检索（四维度铁律，逐项）

- **B1 族**（危险 SQL 函数）：
  - ① 同一判据：全仓"用户可写 SQL 文本"的入口只有两处——AI 问数（`ai::sql_guard`）与报表数据集（`common::dataset_sql`）；前者原有清单，后者本次接入，清单已收敛到 `common::sql_funcs` 一处。其余 `query_all_raw` 站点（SCIM/审计/备份/租户/用户）SQL 全为代码内固定文本，无用户输入拼接。
  - ② 同一入口：数据集模板在保存（421/487）、试跑（609）、大屏/订阅校验（1080/1119）四处都过同一校验器，无旁路。
  - ③ 共享工具：`DANGEROUS_FUNCS` 被 AI 面（token 判定）与数据集面（文本形状判定）共用；`DANGEROUS_CLAUSES` 仅数据集面需要（AI 面已有 `into` 关键字禁令）。
  - ④ 测试：`dataset_sql` 29 例（新增 3 例：文件函数 11 形态 / 写出子句 3 形态 / 反例 4 形态）、`sql_funcs` 4 例（全清单大小写与边界）、`ai::sql_guard` 18 例；变异实证"删掉 pg_read_file 一项即红"。
- **B2 族**（导入垂直越权）：
  - ① 同一判据：`edit_user` 的"超管目标 + 角色层级"两条判据本次在导入面复用同一 `role_sort` 语义（`import_update_denied` 与 `check_vertical_auth_by_role_ids` 同判据、不同数据来源）；超管保护**不区分操作者**（与 `edit_user` 一致），层级比较仅租户操作者进行。
  - ② 同一入口：`import_users` 只有 handler 一个生产调用点；测试调用点同步补参。
  - ③ 共享工具：`user_role_repo.find_role_ids_by_user_ids` 与 `role_repo.find_by_ids` 均为既有单源；未新造查询。
  - ④ 测试：纯函数 8 组判定 + 形状锁（生产视图里 `match import_update_denied(` 必须恰好一处、两条拒绝文案必须在场）+ 既有 `sys_user_extra` 6 例（含平台重传/租户导入）全绿。
- **B3 族**（导入列映射）：
  - ① 同一判据：`parse_import_rows` 是唯一解析点（`cell_str` 全部改为按表头下标取值）；`COL_*` 常量已删除，无第二套位置映射。
  - ② 同一入口：导入模板表头（`sys_user_handler::import_template`）与本解析器的别名表一致（登录名称/用户姓名/部门名称/手机号码/邮箱/性别/状态 + 英文）。
  - ③ 共享工具：`import_col_of` 仅本模块使用；未与其他导入（如配置导入）混用。
  - ④ 测试：既有 2 例（表头跳过/空行、性别状态映射）+ 新增 2 例（乱序表头按名映射、缺必需列报错并点名）。
- **B4 族**（分页稳定排序）：
  - ① 同一判据：`order_by` 站点全仓 160+，本次只改**OFFSET 分页**的默认排序；已带主键的（用户/部门树/通知/审计变更等）与 keyset 路径（已固定 PK DESC）不动。
  - ② 同一入口：列表与导出共用同一仓储方法，排序口径天然一致。
  - ③ 共享工具：无新工具；tiebreaker 列一律取实体主键，不新增白名单项。
  - ④ 测试：编译 + 各模块既有集成测试（`sys_role`/`sys_logininfor`/`sys_oper_log`/`sys_task`/`sys_backup`）全绿；排序附加列不改变原有主排序语义。
- **B5/B6 族**（未分批 IN）：
  - ① 同一判据：`is_in(user_ids)` 的三处消费（角色授权双列表 + 导出后处理）全部消除；其余 `is_in` 的集合来源于请求内显式 id 列表（批量删除，受请求体上限约束）或部门子树（受树规模约束），不属同类。
  - ② 同一入口：`find_page_in_ids`/`find_page_not_in_ids` 的唯一调用方同时改造；服务层不再预取成员 ids。
  - ③ 共享工具：`IN_CHUNK` 单源；子查询构造函数只在本仓储内使用。
  - ④ 测试：`sys_role` 6 例（含 authUser 链路与跨租角色拒绝）全绿；导出集成测试 6 例全绿。
- **B7 族**（唯一冲突写事务）：
  - ① 同一判据：全仓 `is_unique_violation` 的其余消费点（`scim_group_service:1265/1497`）在**事务外**，不产生 aborted txn，保留原样；事务内两处已改 ON CONFLICT。
  - ② 同一入口：成员 grant 的 role/dept 两类映射同时改，无第三类。
  - ③ 共享工具：冲突目标列与 `sys_user_role` 仓储的既有 `on_conflict_do_nothing_on([UserId, RoleId])` 同口径。
  - ④ 测试：`scim_groups` 6 例全绿。
- **B8 族**（阻塞 fs 进 async）：
  - ① 同一判据：`received_from_disk` 的调用点全仓 3 处，全部改异步；`sweep_stale_chunk_dirs` 的调用方本就在 `spawn_blocking`（调度器），不动。
  - ② 同一入口：merge / 单片上传 / 断点查询三条链路同源。
  - ③ 共享工具：异步入口与同步实现共用同一三态语义（不存在=空集、读不出=None）。
  - ④ 测试：`common::upload_chunk` 28 例（含形状锁）；变异实证"改回同步调用"点名到 `src/handler/upload_chunk_handler.rs`。

## 3. 排除项（回码证伪，避免后续重复扫描）

| 来源 | 候选 | 证伪依据 |
|---|---|---|
| Explore-3（全部 6 条） | 转办 body 驼峰 / 清空缓存丢错误 / 6 页 pageSize=9999 / 导出中文表头 / http.ts 模块环 / errorLog:31 权限码 | `src/api/flow/transfer.ts` 不存在（动作走 `flow.ts` 的 `FlowActionDto`，双端均 camelCase）；`clearCacheAll` 前后端均不存在（端点已按 FLUSHDB 风险移除）；`pageSize: 9999` 全仓仅 CSS/z-index；导出表头是 `(zh, en)` 双语元组；`src/utils/http.ts` 不存在；`errorLog:31` 是模板容器不是权限按钮 |
| Explore-4 #2 | 软删用户名与导入撞唯一键 | `find_active_by_user_names` 只查 `del_flag='0'`，且删除时 `soft_delete_key::freed_key` 已重命名登录名 |
| Explore-4 #4 | 操作日志导出不按租户过滤 | `sys_oper_log_handler::export` 显式传 `tenant_scope(operator.tenant_id())`，仓储 `find_page_filtered` 消费该参数 |
| Explore-4 #5 | Windows 盘符路径导致下载名异常 | `sanitize_filename` 已拒绝 CR/LF/引号/反斜杠；`C:/...` 的路径部分由浏览器按 basename 处理，非后端缺陷 |
| Explore-2 #1/#4/#5 | SCIM 组删除无租户 / 转办 CK 缺失 / 审计"24h 未覆盖" | `admin_delete` 走 `find_active_scoped(id, operator_tid)`；转办/委派 `to_user_id` 的租户校验已在 b239 落地；审计条目口径见 `sys_oper_log_service` 既有注释，非缺陷 |
| Explore-1 | `sys_flow_task:123` 分页无排序 | 该行是 `find_first_pending_by_biz` 的 `.one()`，不是分页；真实待办分页在 `find_todo_page`（已纳入 B4） |

## 4. 验证断面（变化面轮）

| 项 | 命令 | 结果 |
|---|---|---|
| 数据集 SQL 守卫 | `cargo test --lib common::dataset_sql::tests` | 29/29 |
| 危险函数单源 | `cargo test --lib common::sql_funcs::tests` | 4/4 |
| AI 守卫回归 | `cargo test --lib ai::sql_guard` | 18/18 |
| 导入判定与映射 | `cargo test --lib service::sys_user_service::tests` | 21/21（含形状锁） |
| 导入链路集成 | `cargo test --lib integration_tests::sys_user_extra` | 6/6 |
| 上传/分片 | `cargo test --lib common::upload_chunk` | 28/28（含形状锁） |
| 角色授权列表 | `cargo test --lib integration_tests::sys_role` | 6/6 |
| SCIM 组 | `cargo test --lib integration_tests::scim_groups` | 6/6 |
| 租户绑定防护 | `cargo test --lib integration_tests::tenant_binding_guard` | 11/11 |
| 编译 | `cargo check --all-targets` / `cargo build` | 0 error / 0 warning |
| 运行态冒烟 | 临时 SQLite 库 + 真实后端（`/tmp/b283_run_smoke.py`） | 见 §4.1 |

### 4.1 运行态冒烟（端到端）

编排：`/tmp/b283_run_smoke.sh`（起后端 → 关验证码并清共享缓存 → 重启 → 跑 `/tmp/b283_run_smoke.py` → 清理）。临时 SQLite 库 `data/_b283_smoke.db`，端口 8099，服务与库在结束时删除。

**结果：PASS=38 / FAIL=0。**覆盖：

- 探针：`/health`、`/ready`（`status=UP`）、`/metrics`；
- 认证：`POST /login`（平台超管）拿 token、`POST /logout`；
- 业务域：`/getInfo`、`/getRouters`、用户列表+详情、角色列表、角色已授权/未授权用户双列表、部门/菜单/岗位/字典类型/字典数据/参数/公告/租户、在线用户/操作日志/登录日志/定时任务/任务中心、流程定义/我的待办、报表数据集/看板列表；
- 文件：`POST /common/upload` 真实落盘 → `GET` 回读字节一致；
- 导出：用户导出、操作日志导出、导入模板下载——三条均返回 xlsx 二进制（content-type + 长度断言）；
- 数据集安全（B1 端到端）：`SELECT pg_read_file('/etc/passwd')` 建模板 → **HTTP 400 + "禁止的函数调用"**；合法模板 `SELECT user_id, user_name FROM sys_user` → 建（200）→ 试跑（200）→ 删（200）。

## 5. 未落地观察项（诚实登记）

- **W1（P1）流程审批 `act` / `settle_node` 的多步写不在单事务**：条件更新 task → 取消同轮 pending → 写流水 → 同步单据投影，四步各自 `?` 上抛；中途 DB 失败会留下"task 已批、单据投影仍 pending"的漂移（W-9 巡检只告警不回写）。**下一轮首项**：给 `update_status_if_pending` / `cancel_pending_by_biz` / `write_log` / `sync_projection` 增加 `_conn` 变体，把 `act` 与 `settle_node` 的 DB 写收进同一事务，通知在提交后发送；并补"投影写失败必须整体回滚"的集成用例。
- **W2（P3）流程 `reassign` 的 N+1 + N 个事务**（`sys_flow_service.rs:1900`）：待办迁移逐条 `find_by_id` + 逐条 `update().exec()`，且每条各自提交。量大时是"部分成功"。
- **W3（P3）操作回放 `op_recording` 的三条删除无事务**（`:616`）：单条失败留半清理。
- **W4（P3）租户备份导出先写文件后写日志**（`sys_backup_service.rs:1330`）：日志失败时文件已落盘，报错但产物存在。
- **W5（P3）`ip_location` 的 4 条 upsert 无事务**（`:605`）：中途失败留下部分缓存。
- **W6（P3）`tenant_ids_by_ids` 未过滤软删 + 调用方"跳过不存在 id"语义**：给 `sys_user` 分配已删除的部门/角色/岗位时，绑定行照写、读侧不显示（静默失效）。**不能只加 `del_flag` 过滤**——那会把"跨租户 + 已删"从 403 变成跳过（更宽）。正确修法是"缺失即 400"，但 `data_scope_tenant.rs:458` 现有用例明确 bless 了跳过语义，需产品级裁决后统一改 7 个调用点。

## 6. 终态

- 提交链：axum `18b8bed` → 根仓 `d605121`（主提交）→ 本批台账哈希回填提交。
- 前端本批**无改动**（所有落地项都在后端），vue 工作树干净、HEAD 仍为 `06b6165`。
- 悬挂：22 枚全在基线、**零新增**（本批未提交 vue 变更 ⇒ 无 lint-staged WIP），`dangaudit` 通过。
- 三仓工作树干净；根仓 gitlink 与 axum HEAD 逐字符一致；门禁电池仍 **120 把**（本批未新增/删除门禁）。
- 验证：clippy `-D warnings` 0、`cargo fmt --check` 0、`cargo check --all-targets` 0；变化面门禁 **29 PASS / 0 FAIL / 0 UNRUN**；运行态冒烟 **38/38**（提交前两次均绿）；临时库与服务进程已清理。
