# 表 × 过滤接入矩阵（脚本生成）

> **本文件由 `node scripts/tenant-audit.mjs --matrix` 生成，请勿手改**（改代码后重跑即可对齐）。
> 真值来源：`common/tenant.rs::TENANT_FILTER_MATRIX`（档位）+ `src/entity/*.rs`（是否带 `tenant_id` 列）。
> 用途：替代"蓝本 §二（41 表）/ §三（46 界面）逐条人肉重读"——该复核此前被登记为**未核查**项。

- 生成时间：2026-10-18T18:59:37.896Z
- 矩阵条目：30（展开承载表 43）
- 含 tenant_id 列的实体：44

## 1. 矩阵登记（perms → 承载表 → 档位）

| perms 前缀 | 承载表 | 档位 | 实体含 tenant_id 列 | 实体文件 |
| --- | --- | --- | --- | --- |
| `system:user:` | sys_user | Covered | 是 | stepby-axum/src/entity/sys_user.rs |
| `system:dept:` | sys_dept | Covered | 是 | stepby-axum/src/entity/sys_dept.rs |
| `system:role:` | sys_role | Covered | 是 | stepby-axum/src/entity/sys_role.rs |
| `system:post:` | sys_post | Covered | 是 | stepby-axum/src/entity/sys_post.rs |
| `system:config:` | sys_config | Covered | 是 | stepby-axum/src/entity/sys_config.rs |
| `system:dict:` | sys_dict_type | Covered | 是 | stepby-axum/src/entity/sys_dict_type.rs |
| `system:dict:` | sys_dict_data | Covered | 是 | stepby-axum/src/entity/sys_dict_data.rs |
| `system:notice:` | sys_notice | Covered | 是 | stepby-axum/src/entity/sys_notice.rs |
| `system:msg:` | sys_msg_template | Covered | 是 | stepby-axum/src/entity/sys_msg_template.rs |
| `system:msg:` | sys_msg_channel | Covered | 是 | stepby-axum/src/entity/sys_msg_channel.rs |
| `system:msg:` | sys_msg_send_log | Covered | 是 | stepby-axum/src/entity/sys_msg_send_log.rs |
| `system:report:` | sys_report | Covered | 是 | stepby-axum/src/entity/sys_report.rs |
| `system:report:` | sys_report_sub | Covered | 是 | stepby-axum/src/entity/sys_report_sub.rs |
| `system:webHook:` | sys_web_hook | Covered | 是 | stepby-axum/src/entity/sys_web_hook.rs |
| `system:webHook:` | sys_web_hook_log | Covered | 是 | stepby-axum/src/entity/sys_web_hook_log.rs |
| `system:task:` | sys_task | Covered | 是 | stepby-axum/src/entity/sys_task.rs |
| `system:flow:` | sys_flow_task | Covered | 是 | stepby-axum/src/entity/sys_flow_task.rs |
| `system:flow:` | sys_flow_log | Covered | 是 | stepby-axum/src/entity/sys_flow_log.rs |
| `flow:definition:` | flow_definition | Covered | 是 | stepby-axum/src/entity/flow_definition.rs |
| `report:` | report_dataset | Covered | 是 | stepby-axum/src/entity/report_dataset.rs |
| `report:` | report_dashboard | Covered | 是 | stepby-axum/src/entity/report_dashboard.rs |
| `system:scimgroup:` | sys_scim_group | Covered | 是 | stepby-axum/src/entity/sys_scim_group.rs |
| `system:pat:` | sys_pat | Covered | 是 | stepby-axum/src/entity/sys_pat.rs |
| `monitor:pat:` | sys_pat | Covered | 是 | stepby-axum/src/entity/sys_pat.rs |
| `monitor:job:` | sys_job | Covered | 是 | stepby-axum/src/entity/sys_job.rs |
| `monitor:job:` | sys_job_log | Covered | 是 | stepby-axum/src/entity/sys_job_log.rs |
| `monitor:operlog:` | sys_oper_log | Covered | 是 | stepby-axum/src/entity/sys_oper_log.rs |
| `monitor:logininfor:` | sys_logininfor | Covered | 是 | stepby-axum/src/entity/sys_logininfor.rs |
| `monitor:frontendError:` | sys_frontend_error | Covered | 是 | stepby-axum/src/entity/sys_frontend_error.rs |
| `monitor:dashboard:` | sys_user | Covered | 是 | stepby-axum/src/entity/sys_user.rs |
| `monitor:dashboard:` | sys_role | Covered | 是 | stepby-axum/src/entity/sys_role.rs |
| `monitor:dashboard:` | sys_oper_log | Covered | 是 | stepby-axum/src/entity/sys_oper_log.rs |
| `monitor:dashboard:` | sys_logininfor | Covered | 是 | stepby-axum/src/entity/sys_logininfor.rs |
| `monitor:dashboard:` | redis online:* | Covered | （无实体） | — |
| `monitor:online:` | redis online:* (OnlineSession) | Covered | （无实体） | — |
| `system:tenant:domain:` | sys_tenant_domain | Covered | 是 | stepby-axum/src/entity/sys_tenant_domain.rs |
| `system:tenant:` | sys_tenant | Covered | 是 | stepby-axum/src/entity/sys_tenant.rs |
| `system:tenant:` | sys_tenant_package | Covered | 否 | stepby-axum/src/entity/sys_tenant_package.rs |
| `system:tenantMenu:` | sys_tenant_menu | Covered | 是 | stepby-axum/src/entity/sys_tenant_menu.rs |
| `system:backup:` | sys_backup_log | Tier2 | 是 | stepby-axum/src/entity/sys_backup_log.rs |
| `system:dataRule:` | sys_data_rule | Covered | 是 | stepby-axum/src/entity/sys_data_rule.rs |
| `system:audit-change:` | sys_audit_change | Covered | 是 | stepby-axum/src/entity/sys_audit_change.rs |
| `system:oauth:client:` | sys_oauth_client | Covered | 是 | stepby-axum/src/entity/sys_oauth_client.rs |

## 2. 有 tenant_id 列但未登记在矩阵内

> 语义：**未登记 ≠ 未接过滤**。这些表按设计无菜单面（仅按主体键精确收窄，
> 例如 `sys_oauth_consent` / `sys_user_pref`），或由服务层 `tenant_scope` 统一收窄。
> 校验口径：**若某表新增了菜单面**（可由角色授权触达）却未补 `TENANT_FILTER_MATRIX` 条目，
> 授权链路的 `ensure_menu_filter_coverage` 会在授予前拦下（堵住"先授菜单后补过滤"的窗口）。

| 表 | 实体文件 |
| --- | --- |
| flow_demo_doc | stepby-axum/src/entity/flow_demo_doc.rs |
| flow_graph_doc | stepby-axum/src/entity/flow_graph_doc.rs |
| sys_notice_read | stepby-axum/src/entity/sys_notice_read.rs |
| sys_oauth_consent | stepby-axum/src/entity/sys_oauth_consent.rs |
| sys_oauth_provider | stepby-axum/src/entity/sys_oauth_provider.rs |
| sys_oauth_user | stepby-axum/src/entity/sys_oauth_user.rs |
| sys_report_board | stepby-axum/src/entity/sys_report_board.rs |
| sys_user_credential | stepby-axum/src/entity/sys_user_credential.rs |
| sys_user_pref | stepby-axum/src/entity/sys_user_pref.rs |
