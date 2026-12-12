# tier2「表 → 过滤接入」矩阵（多租户 Phase 3）

> 依据蓝本 `docs/optimization/topic-multitenant-sso-audit-2026-09-23.md` §27.13.1（矩阵）与
> §27.13.4（授予前门禁）；台账 `multitenant-pending-items-ledger-2026-09-25.md` P2-4（该台账已随重建前工作区遗失，处置见 `lost-workspace-files-2026-10-19.md`）。
>
> 生成日期：2026-09-25
> 代码常量：`stepby-axum/src/common/tenant.rs` → `TENANT_FILTER_MATRIX` / `tenant_filter_lookup()` /
> `ensure_menu_filter_coverage()`（单测 `test_tenant_filter_lookup` / `test_ensure_menu_filter_coverage` 保双向一致）
> 审计规则：`scripts/tenant-audit.mjs` R8.7（矩阵文档 + 矩阵实现 + 授权链路调用三件套断言）；
> **R9（2026-09-26 新增）**：白名单函数的**调用点复核锁** —— 见 §10。
> CI 门禁：`.github/workflows/ci.yml` → `tenant-guard` job（`node scripts/tenant-audit.mjs --full --gate`）
> 复现：`node scripts/tenant-audit.mjs --full --rule=R8`

## 1. 档位定义

| 档位 | 含义 | 门禁行为 |
| --- | --- | --- |
| `Covered` | 承载表的集合读路径（列表/分页）已接租户过滤，或读路径仅按主体键（user_id/client_id/任务 id）精确收窄、语义等价 | 允许授予租户角色 |
| `Tier2` | 表带 `tenant_id` 列但集合读路径**未接**过滤 | `ensure_menu_filter_coverage()` 拒绝授予租户角色（403），菜单不进套餐可授集合 |

门禁入口（三处授权链路，`stepby-axum/src/service/sys_role_service.rs`）：
`add_role` / `edit_role` / `assign_role_menus` 在 `ensure_menus_in_package`（套餐白名单）之后调用
`ensure_menus_filter_coverage(menu_ids, effective_tid)`；`effective_tid == 0`（平台角色）早退。
存量库另有启动期兜底：`initialize::ensure_tenant_role_menu_governance`（按
`PLATFORM_ONLY_PERM_PREFIXES` 动态剔除 role 2 与租户角色菜单）。

## 2. 矩阵（perms 前缀 → 承载表 → 档位 → 过滤接入点）

| perms 前缀 | 承载表 | 档位 | 过滤接入点（代表函数） |
| --- | --- | --- | --- |
| `system:user:` | sys_user | Covered | `find_page_filtered` / `find_page_with_data_scope`（repository/sys_user.rs） |
| `system:dept:` | sys_dept | Covered | `find_active_all(tenant_scope)`（repository/sys_dept.rs）+ 服务层 owner 校验 |
| `system:role:` | sys_role | Covered | `find_page_filtered` / `find_page_with_data_scope`（repository/sys_role.rs） |
| `system:post:` | sys_post | Covered | `find_page_filtered`（repository/sys_post.rs） |
| `system:config:` | sys_config | Covered | `find_effective_page`（租户可见行 + 平台 `visible_to_tenant='1'` 行） |
| `system:dict:` | sys_dict_type / sys_dict_data | Covered | `find_page_filtered`（repository/sys_dict_*.rs） |
| `system:notice:` | sys_notice | Covered | `find_page_filtered`（repository/sys_notice.rs） |
| `system:msg:` | sys_msg_template / sys_msg_channel / sys_msg_send_log | Covered | `find_page_filtered`（repository/sys_msg_*.rs） |
| `system:report:` | sys_report / sys_report_sub | Covered | `find_page_filtered` / `find_all_enabled`（repository/sys_report*.rs） |
| `system:webHook:` | sys_web_hook / sys_web_hook_log | Covered | `find_page_filtered` / `find_all_enabled` / `find_all_filtered` |
| `system:task:` | sys_task | Covered | `find_page_filtered`（repository/sys_task.rs） |
| `system:flow:` | sys_flow_task / sys_flow_log | Covered | 显式租户过滤：`find_first_pending_by_biz(tenant_scope)`（task，`repository/sys_flow_task.rs:97-111`）、`find_timeline(tenant_scope)`（flow_log，`repository/sys_flow_log.rs:31-42`）、`find_all_page(tenant_scope, doc_scope)`（doc，租户 + data_scope 双层，`repository/flow_demo_doc.rs:62-98`）；**按主体键精确收窄**：`find_todo_page`/`count_pending`（assignee 全局唯一）、`find_by_biz_round`（biz_type+biz_id 单据主键全局唯一）；**后台任务**：`find_timeout_candidates`（无操作者上下文，按设计跨租户全量扫描） |
| `flow:definition:` | flow_definition | Covered | **批次十二补登记**（G-02）：服务层 `flow_definition_service.rs`——`get_page`/`get_by_id` 显式 `tenant_scope` 过滤、`add` 落 `operator_tid` 归属、按主键操作前 `ensure_access(tenant_allowed)`；写面另有 `flow.designer` 能力位守卫（批次十二） |
| `report:` | report_dataset / report_dashboard | Covered | **批次十二补登记**（G-01，注意与旧 `system:report:` 前缀互不相干）：服务层 `report_dataset_service.rs`——`get_dataset_page`/`get_dashboard_page` 显式 `tenant_scope` 过滤、按主键操作前 `ensure_access(tenant_allowed)`；写面另有 `report.designer` 能力位守卫（批次十二） |
| `system:scimgroup:` | sys_scim_group | Covered | 服务层 `scim_group_service.rs`（按 tid 过滤） |
| `system:pat:` / `monitor:pat:` | sys_pat | Covered | `find_page_by_user` / `find_page_all`（repository/sys_pat.rs） |
| `monitor:job:` | sys_job / sys_job_log | Covered | `find_active_page` / `find_page_filtered` / `find_page_desc` |
| `monitor:operlog:` | sys_oper_log | Covered | `find_page_filtered` + `stats_by_type(tenant_scope)` |
| `monitor:logininfor:` | sys_logininfor | Covered | `find_page_filtered` / `daily_stats` / `count_today_failed_ips` |
| `monitor:frontendError:` | sys_frontend_error | Covered | `find_page_filtered`（repository/sys_frontend_error.rs） |
| `monitor:dashboard:` | sys_user / sys_role / sys_oper_log / sys_logininfor / redis `online:*` | Covered | `common_handler::{dashboard_stats,user_stats}`（本批接入 `tenant_scope`）+ `count_online_sessions` |
| `monitor:online:` | redis `online:*`（OnlineSession） | Covered | `monitor_online_handler::list` 分层视图（租户仅本租户 + 旧 JSON 按 user_id 兜底） |
| `system:tenant:` | sys_tenant / sys_tenant_package | Covered | `sys_tenant_service`（服务层平台守卫；租户仅只读自身） |
| `system:tenant:domain:` | sys_tenant_domain | Covered | `SysTenantDomainService::resolve_scope` + `effective_list_filter`（2026-09-26 批次 1c：能力位 `tenant.domain_self_service` 开启后租户仅本租户；关闭态租户一律 403；写路径按 `DomainScope::allows` 行级校验） |
| `system:tenantMenu:` | sys_tenant_menu | Covered | `SysTenantNavService::resolve_scope`（`NavScope`）+ `effective_list_filter` / `effective_write_tenant` + `load_scoped_row`（2026-09-26 批次 3：能力位 `nav.l3` 关闭态租户一律 403；`view_only` 仅可读；`full` 可写，写路径按租户归属行级校验）。仓储侧 `list_effective(tenant_id)` 强制带 `tenant_id` 过滤 |
| `system:backup:` | sys_backup_log | **Tier2** | `find_page_filtered` 无租户过滤 ⇒ 见 §3 |
| `system:dataRule:` | sys_data_rule | Covered | 批七十四 B3 补登记（判据不变、只补事实源）：`data_rule_service.rs:134-141/209/260` 均按 `operator_tid` 收窄 |
| `system:audit-change:` | sys_audit_change | Covered | 批七十四 B3 补登记：`sys_audit_change.tenant_id`（`entity/sys_audit_change.rs:35-36`）+ `sys_audit_change_service.rs:320/373` 收 `tenant_scope` 形参 |
| `system:oauth:client:` | sys_oauth_client | Covered | 批七十四 B3 补登记：`sso_service.rs:2059` 传 `tenant_scope(operator_tid)`，单条读写经 `tenant_allowed`（`:2075/2231/2352/2409/2452/2486`）。实体注释原写"前向兼容预留、不参与查询过滤"已同步订正 |

> **本表与代码 `common::tenant::TENANT_FILTER_MATRIX` 由单测双向对账**
> （`tenant.rs::matrix_matches_ledger_doc`：前缀集合 ⊆ 双向 + 档位逐条一致）。
> 批七十四 B3 之前该锁**并不存在**，而矩阵注释一直声称"单测保证双向一致"——
> 属"注释声明了一条没有载体的锁"，与 AGENTS「写了没接线＝没写」同罪，本轮补齐。
> 承载表/接入点两列是文档性说明，不参与对账（格式为散文，强判必漂）。

## 3. tier2 残留（唯一）：`system:backup:*`

- 证据：`repository/sys_backup_log.rs::find_page_filtered` 无 `tenant_scope` 参数（探针扫描见 §6）；
  备份内容为**整库** pg_dump/mysqldump，下载面即全库数据、恢复面会覆盖现库。
- 处置（双拦截，批次 2 起升级为**前缀全封闭 + perms 粒度子集解锁**）：
  1. **授权拦截**：`system:backup:` 仍整体列入 `PLATFORM_ONLY_PERM_PREFIXES`（平台专属），
     `ensure_menu_filter_coverage` 与 `ensure_menus_in_package` 对**未解锁** perms 一律拒绝授给租户角色；
  2. **菜单退出/回填**：迁移 `m20260926_000005_platform_only_prefix_governance` + 启动期
     `initialize::ensure_tenant_role_menu_governance` 按 **perms 粒度**治理——
     剔除条件 = 命中前缀 **且** 不在 `common::features::unlocked_capability_perms()` 内；
     回填条件 = 在解锁清单内且授予 role 2（二者共用 `common::features::CAPABILITY_UNLOCKED_PERMS` 单一事实源）；
  3. **请求拦截**：`/system/backup/*` 整组挂 `middleware::platform_guard::platform_only_guard`，
     守卫新增**能力位感知白名单** `TENANT_VISIBLE_ROUTES`（见 §5）。

### 3.1 批次 2：只读子集的能力位解锁 + 服务层行级收窄

**档位不变**（`system:backup:` 整体仍为 `Tier2`：`sys_backup_log` 的集合读路径不是"无条件跨租户全量可见"，
而是被服务层强制收窄）。默认（能力位全 `off`）行为与改造前逐条等价：租户一律 403。

| 能力位（默认 `off`） | 解锁 perms（逐条枚举，禁止前缀通配） | 第二道防线（请求层） | 第三道防线（服务层行级收窄） |
| --- | --- | --- | --- |
| `backup.visibility`（`view_only`） | `system:backup:list` / `:query` | `GET /system/backup/list`、`GET /system/backup/{backupId}` | `find_page_filtered(tenant_scope, tenant_export_only=true)` → 仅 `backup_type='tenant_export' AND tenant_id=自己`；`get_backup_by_id` 走 `ensure_backup_visible` |
| `backup.visibility`（`full`） | 追加 `system:backup:download` | 追加 `GET /system/backup/download/{backupId}` | 同上；`read_backup_file` 走 `ensure_backup_visible` |
| `backup.tenant_self_export` | `system:backup:export` | `POST /system/backup/self-export` | 端点**无租户参数**，直接用 `operator.tenant_id()`，不存在传他租户 id 的越权面 |

**为什么必须 perms 粒度**：`system:backup:` 是**部分解锁**前缀（只读 3 条 + 导出 1 条可下放）。
若按前缀粒度"整前缀免剔 + 整前缀回填"，会把 `system:backup:add`（创建备份）/
`:edit`（恢复，**覆盖现库**）/ `:remove`（删除）的菜单一并授予 role 2，重造
"菜单可见但请求一律 403"的假入口。单测 `common::features::tests::test_unlocked_perms_are_perm_granular`
锁死该约束。

**为什么把下载从 `query` 拆出**：`GET /system/backup/download/{backupId}` 原映射 `system:backup:query`
⇒ 授予"查询"等价于授予**整库数据下载**（备份文件是整库 dump）。批次 2 拆出独立
`system:backup:download`（迁移 `m20260926_000012` 菜单 3625），使只读子集可安全下放。

**仍未下放（恒平台专属）**：`system:backup:add`（创建整库备份）、`system:backup:edit`（恢复覆盖现库）、
`system:backup:remove`、`POST /system/backup/tenant-export/{tenantId}`（平台代导出，
能力位不放行该路径 ⇒ `tenant_visible_feature` 返回 `None`）。
- 若未来启用**租户级**整库备份（§27.12-5 待决）：须先确认备份粒度确实为租户级，
  再为 `sys_backup_log` 的集合读路径接入 `tenant_scope` 并把档位改为 `Covered`。

## 4. 按主体键收窄 / 后台任务语义（不触发菜单门禁）

> 本表登记"非按集合面过滤但语义等价安全"的读路径：含**无菜单面表**（仅按主体键查询）与 **flow 主体键收窄路径**。
> 注意：`sys_flow_task` / `sys_flow_log` 的集合读路径**档位**仍以 §2 的 `system:flow:` 行为准（`Covered`）；本表仅补充其**主体键收窄 / 后台任务**语义。

| 表 | 读路径（代表） | 收窄键 |
| --- | --- | --- |
| sys_oauth_consent | `find_by_user_client` / `find_by_user` / `user_ids_by_client` | user_id / client_id（client_id 全局唯一） |
| sys_oauth_user | `find_by_provider_identity` / `find_by_user_id` | provider 身份键 / user_id |
| sys_user_pref | `find_by_user_id` / `find_by_user_ids` | user_id |
| sys_flow_task | `find_todo_page` / `count_pending` | assignee_id（user_id 全局唯一 ⇒ 精确收窄到本人，不串租户） |
| sys_flow_task | `find_by_biz_round` | biz_type + biz_id（单据主键全局唯一 ⇒ 精确收窄到本单据） |
| sys_flow_task | `find_timeout_candidates` | **后台任务**：无操作者上下文，按设计**跨租户全量**扫描（非"收窄"，属后台语义） |
| sys_flow_log | `find_timeline`（按流程任务） | 任务 id（**另已带 `tenant_scope` 显式租户过滤**，见 §2） |
| sys_flow_log | `find_done_page`（已办视图，W-8，2026-09-26 第二批） | operator_id（user_id 全局唯一 ⇒ 精确收窄到本人，不串租户） |
| sys_tenant_menu | ✅ 已接入（2026-09-26 批次 3） | `SysTenantNavService`（`resolve_scope` / `effective_list_filter` / `effective_write_tenant` / `load_scoped_row`）+ `SysTenantMenuRepository::list_effective(tenant_id)`；加载期 `auth_service::apply_l3_overrides` 仅在能力位 `nav.l3` 非 `off` 时读取本租户生效行 |
| sys_scim_group | 服务层按 tid 过滤（见 §2） | tenant_id |

> **flow 登记口径补充（I-2，2026-09-26）**：`sys_flow_task` 的 `find_todo_page` / `count_pending` / `find_by_biz_round` 属**按主体键精确收窄**（assignee / 单据主键全局唯一，语义等价于租户隔离）；
> `find_timeout_candidates` 属**后台任务**（应跨租户）；管理视图 `flow_demo_doc::find_all_page` 为「**租户 `tenant_scope` + 操作者 `data_scope`（`FlowDocScope`）双层过滤**」。
> 上列主体键收窄路径**未加**显式 `tenant_scope`，但其收窄键全局唯一、当前不可利用；如需纵深防御，可将 `find_by_biz_round` 提升为显式租户过滤（登记于台账 `workflow-pending-items-ledger-2026-09-26.md` W-2 / §5-I-2）。

## 5. 配套请求层守卫（本批新增，`middleware::platform_guard::platform_only_guard`）

| 路由组 | 对应 perms | 挂载点 |
| --- | --- | --- |
| `/monitor/cache/*` | `monitor:cache:*` | `router/monitor_cache_router.rs`（P1-1） |
| `/tool/gen/*` | `tool:gen:*` | `router/tool_gen_router.rs`（P1-1） |
| `/system/backup/*` | `system:backup:*` | `router/sys_backup_router.rs`（本批） |
| `/monitor/log/*` | `monitor:log:*` | `router/monitor_log_router.rs`（本批） |
| `/monitor/slow-sql/*`、`/monitor/error-log/*`、`/monitor/redis/stats` | `monitor:slowSql:*` / `monitor:cache:*` | `router/monitor_observability_router.rs`（本批） |
| `/monitor/server` | `monitor:health:*` | `router/monitor_server_router.rs`（本批） |
| `/tool/http-debug/*` | `tool:httpDebug:*` | `router/sys_http_debug_router.rs`（本批） |

守卫语义：`tid == 0` 放行；`tid != 0` 或操作者上下文缺失 → 403 `error.tenant.platform_only`
（fail-closed，不依赖 perms，作为权限层的第二道防线）。

## 6. 覆盖统计（2026-09-25 探针扫描）

探针口径：扫描 `entity/*.rs` 中带 `pub tenant_id` 的实体（36 张），逐一核对
`repository/<table>.rs` 集合读函数与服务层的租户过滤 token。

| 分组 | 数量 | 明细 |
| --- | --- | --- |
| 集合读已接过滤（Covered） | 29 | §2 表所列（含 `sys_dept` 的 `find_active_all(tenant_scope)`、`sys_scim_group` 服务层过滤） |
| 按主体键收窄 | 4 | §4 表所列（sys_oauth_consent / sys_oauth_user / sys_user_pref / sys_flow_log）；**`sys_tenant_menu` 已于 2026-09-26 批次 3 从"暂无读路径"迁入"集合读已接过滤"**（服务层 `tenant_id` 过滤） |
| tier2（未接过滤） | 1 | sys_backup_log（§3，已双拦截） |
| 合计 | 35 + 1 | 36 张表中 35 张不构成租户授予风险 |

> ⚠ **b480 订正：本表统计只覆盖 36 张，而仓里实际有 48 张带 `tenant_id` 的表。**
> 差额的 12 张（`flow_demo_doc` / `flow_graph_doc` / `sys_notice_read` /
> `sys_oauth_provider` / `sys_op_recording` / `sys_op_recording_run` /
> `sys_op_recording_step` / `sys_recording_command` / `sys_report_board` /
> `sys_user_credential` / `sys_user_pref` 之外的那批）**没有在本文件登记**。
>
> **本文件不再是事实源。** 事实源已迁进代码：
> - 有菜单面的表 → `common/tenant.rs` 的 `TENANT_FILTER_MATRIX`
> - 无菜单面（仅按主体键查询）的表 → `common/tenant.rs` 的 `TENANT_ID_OFF_MATRIX`
>
> 判据 `every_tenant_id_table_is_either_matrixed_or_registered` 强制"每张带
> `tenant_id` 的表必须走这两条路之一"，且 `read_path` 必须点名具体函数/列
> （"仅按主体键查询"这种话**不许通过**）。
>
> 这条订正的理由：**文档登记改动代码时不会红**——b478/b479 已两次实证
> "承诺写在文档里，没有生效路径"。本文件从"事实源"降级为"背景说明"。

## 7. 变更流程（新增"菜单可触达"的租户表时）

1. **先判定承载面**：表是否可被菜单 perms 集合读触达（列表/分页/导出/统计）。
2. **已接过滤** → 在 `TENANT_FILTER_MATRIX` 登记 `Covered` 并更新本文件 §2。
3. **未接过滤** → 登记 `Tier2`；此时门禁自动拒绝租户角色授予该 perms；随后尽快补过滤再改档。
4. **平台专属**（跨租户聚合 / 整库 / 宿主级）→ 加入 `PLATFORM_ONLY_PERM_PREFIXES`，
   同步：① 新迁移按 perms 前缀剔除存量授权——**必须按"完整前缀清单"新增**（参照
   `m20260926_000006`）。迁移 crate 无法引用 `src` 常量，若只列本批新增项，就会漏掉其它
   前缀对应菜单 ⇒ 2026-09-26 实测的 `system:tenant:domain:` 假入口（role2 仍持菜单 3800/3802）
   正是此因；② 请求层挂 `platform_only_guard`；③ 更新本文件 §5；④ 补单测
   `platform_only_prefixes_match_migration_lists`（`common/tenant.rs`，`include_str!` 双向断言）。
5. **测试与文档**：`cargo test --lib common::tenant`（矩阵/门禁单测）+
   `node scripts/tenant-audit.mjs --full --rule=R8`（R8.7）+ 台账状态回填。

---

## 8. 统一可授予判定与三条写入路径（2026-09-26 加固）

原实现只有"角色授权"一条路径调用门禁。本轮把判定抽为**单一事实源**并铺到三条写入路径：

| 写入路径 | 调用点 | 命中"不可授予"时的语义 |
|---|---|---|
| 角色授权（用户主动授予） | `SysRoleService` → `ensure_menu_filter_coverage` | **拒绝**（返回首个违禁 perms） |
| 租户初始化复制平台角色菜单 | `SysTenantService::add`（`:745-769`） | **剔除**（不复制该菜单；此处若"拒绝"会导致建租户失败，语义错配） |
| 套餐变更收敛 | `SysTenantService::converge_tenant_role_menus`（`:1039-1066`） | **移除**（删除"超出白名单 **或** 不可授予"的授权，不把收敛只做成白名单裁剪） |

三者共用 `common::tenant::is_grantable_perm`（= 非 `PLATFORM_ONLY_PERM_PREFIXES` 且
`tenant_filter_lookup` 非 `Tier2`）；`ensure_menu_filter_coverage` 改为复用它，并由单测
`test_is_grantable_perm` 断言"不可授予 ⇔ 门禁拒绝"，防两处口径漂移。

---

## 9. 平台专属集合的三次扩围（2026-09-26 复核）

`PLATFORM_ONLY_PERM_PREFIXES` 由 6 项 → 9 项 → **10 项**，三次扩围均源于"表无 `tenant_id` + 授权面可授给租户"或"面向租户但须经能力位门控"：

| 前缀 | 缺口 | 为何不可给租户 |
|---|---|---|
| `system:backup:` | 已在前批列入；但**存量库治理 SQL 漏 `perms LIKE` 列名**导致从未生效（role2 实测仍持 13 个平台专属菜单） | 整库 dump/恢复；下载面即全库数据 |
| `system:rateLimit:` | **2026-09-26 新发现**：`sys_rate_limit` 实体**无 `tenant_id` 列**（`entity/sys_rate_limit.rs:27-55`）、路由组**未挂守卫**（`sys_rate_limit_router.rs`），而 perms 可授予租户 ⇒ 租户可**改/删 `/login` 与 `*`（全局默认）限流规则 ⇒ 关闭全平台爆破防护**，并可从导出面枚举全平台路由 | API 限流是**宿主级安全配置**，限流中间件在**租户解析之前**执行（`middleware/rate_limit.rs` 按 IP/路由维度）⇒ 本质无租户维度。**不能**用"表加 `tenant_id`"解决（中间件拿不到租户上下文） |
| `system:tenantMenu:` | **2026-09-26 批次 3 新增**：L3 自建导航管理**面向租户**（管理的是本租户导航结构，服务层按 tid 收窄），但若未列入本清单，能力位**关闭**时已授予的菜单不会被启动治理 ① 收回 ⇒ 残留"菜单可见但请求一律 403"的假入口 | 与 `system:tenant:domain:` **同类**：功能面向租户，但**必须经能力位 `nav.l3` 才可下放**。列入本清单 = 默认整面不下放；由 `CAPABILITY_UNLOCKED_PERMS` 在能力位开启时按**档位阈值**逐条解锁（`view_only` ⇒ `list`；`full` ⇒ `add/edit/remove`），关闭态自动收回 |

处置：① `PLATFORM_ONLY_PERM_PREFIXES` 增收该前缀；② 路由组挂 `platform_only_guard`；③ 新增迁移按**完整清单**剔除（`m000006` 8 项 → `m000007` 9 项 → `m20260926_000013` **10 项**）；④ 单测改为断言"常量 ⊆ **最新**全量迁移"，强制新增前缀必须同步新迁移。

> **本清单的准确语义**：不是"这些功能只有平台能用"，而是"**这些 perms 默认不得授予租户角色**"——同时覆盖两类：①真正的平台专属能力（`tool:gen:` / `monitor:cache:` …）；②**面向租户但须经能力位门控才可下放**的能力（`system:tenant:domain:` / `system:tenantMenu:`）。两者共用同一套治理机制（授权拒绝 / 复制剔除 / 启动治理剔除+回填）⇒ 关闭态无假入口、开启态可下放。

**约束（今后）**：新增平台专属前缀 = 改常量 + 开新迁移（含完整清单）+ 挂守卫（若为新路由组）+ 补/改单测；四者缺一即被 `cargo test --lib` 拦下。

---

## 10. R9「白名单函数调用点复核锁」（2026-09-26 新增，R1 函数级豁免的补偿规则）

**问题**：`tenant-audit.mjs::ruleQueryFilter` 对 R1 白名单按 **`file::fn` 函数级** 豁免
（`if (allowQ.has(key)) continue`）⇒ 被登记的 60 个仓储方法**永久不再产生 R1 候选**。
即使将来有人给它们新增一个忘记 `tenant_allowed` 的调用方，R1 也不会报 ⇒
**「R1=0」存在假绿风险**。

**规则（R9）**：对白名单函数枚举其**调用点**（`fnIndex` 的 `calls` + `hasTenant`），
调用方函数体内无 tenant 证据 ⇒ 产出 `low` 候选：

- 候选键（`rule|file|symbol`）含调用方 `file::fn` ⇒ **新增一个调用点必然产生新键**，
  被 `--full --gate` 的**基线差集**拦下（这才是本规则的全部价值）；
- **精度过滤**：调用方文件必须引用被调方法的模块（`crate::repository::<stem>`），
  否则同名函数跨模块误配（首版无过滤 357 条噪声 → 加过滤后 43 条真实调用点）；
- **接受登记**：确认安全后在 `scripts/tenant-audit-allow.json` 的 `callSites` 登记
  `"<calleeFile>::<calleeFn> => <callerFile>::<callerFn>"`（当前 43 条：类 A 主体键 31 /
  类 B OIDC 协议端点 6 / 类 C 后台任务 2 / 类 D 平台专属 2 / 类 E 同文件构造器 2，理由见 `notes-R9`）。

**局部复核**：`node scripts/tenant-audit.mjs --full --rule=R9`。

**回归纪律**：今后给"白名单仓储方法"新增调用点（尤其是写/删路径）时，门禁会 FAIL ——
此时应**先复核该调用方是否做了 `tenant_allowed` / `tenant_scope`**，确认安全后再登记 `callSites`
并写明理由；若发现真缺口，则修代码（补归属校验），**不得**直接加入 `callSites` 了事。