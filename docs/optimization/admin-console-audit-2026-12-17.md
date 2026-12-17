# Stepby 后台管理全链路核查优化方案（2026-12-17）

- 日期：2026-12-17
- 起点：根 `62fcb1c886e722ca12f16303d4ccba847fb0e85b` / 后端 `07ebeffe0dc00dd8b981b2ec9ee6218dec7c461a` / 前端 `3593ab3367d6d661bc7050706eac8f44a63b6433`（三仓 clean，b589 终态）
- 性质：全量核查后形成的「核查优化方案」与 b590 落地台账；覆盖实体表→前端、前端界面→实体表、开源/专业后台对标、后台功能整体分析与优先级、本轮两项高价值增强及验证收尾

## 1. 结论摘要与未完成项判定

- 盘面：后端实体模块 69 个（`stepby-axum/src/entity/*.rs`，排除 `mod.rs`/`prelude.rs`），前端视图 135 个 `.vue`（`stepby-vue/src/views/**`），路由菜单 68 个页面型菜单项；上一轮 b589 交付的三仓终态 clean，无遗留未提交改动、无悬挂提交增量。
- 未完成项：对既有 b589 批次、`AGENTS.md` 工程基线与近期优化台账逐项核对，未发现仍挂账且可继续推进的未完成修复项；既有文档中列为「预留/设计取舍」的 `sys_tenant_migration_map`、`sys_shared_lock` 双轨、`sys_role.custom_sql` 不做 UI 等均与当前代码一致，维持原设计。
- 方案比较：继续做零散微优化收益低；本轮选择高价值、低风险、可独立验证的后台能力补齐——在文件管理主链路新增「批量 ZIP 下载」与「TXT 在线预览」，同时用自动化脚本对 69 表与 135 视图逐项取证，避免靠旧文档抄结论。
- 结论：**文件管理两个缺口已在本轮真实实现并接上权限/审计/错误处理/测试链**；其余大项按优先级与风险见第 6 节，不把需要产品拍板或架构改造的项伪装成本轮已完成。

## 2. 取证口径

- 实体表：从 `src/entity/*.rs` 解析 `table_name` 与 `Model` 字段，统计各表层在 `common/handler/middleware/repository/router/scheduler/service/initialize/audit/storage` 中的直接引用文件数；DTO 经服务中转导致的 handler 直接引用少不等同于缺接口，已在逐表结论中注明。
- 前端界面：从 `stepby-vue/src/views/**/*.vue` 读取直接 API import、权限键、`el-table`/`el-dialog`/`el-form` 使用与按钮；纯子组件没有独立 API import 时标注其父页面/聚合方式。
- 接口对账：核对 `src/router/*.rs` 端点、`src/middleware/permission.rs` 权限表与前端 `src/api/**` url/method；`view_reachability_scan.py` 与 `perm_key_audit.py` 均先跑通再进入本次改动。
- 旧审计文档 `admin-console-audit-2026-10-03.md`、`link-audit-2026-10-05.md`、`audit-oss-benchmark-2026-10-05.md` 仅作为线索，所有结论以 2026-12-17 当前代码为准。

## 3. 实体表 → 后端 → 前端逐表核查记录（69 张表）

| 实体表 | 实体文件与字段 | 后端直接引用分布 | 前端入口与对应界面 | 核查结论 |
| --- | --- | --- | --- | --- |
| `flow_definition` | `src/entity/flow_definition.rs`（14 字段） | common4 / handler3 / initialize3 / middleware1 / router2 / service4 | 流程设计器 views/flow/designer/index.vue；流程办理 views/system/flow/index.vue | 结论：实体→仓储/服务→路由/中间件→前端入口逐层可达；字段校验、租户隔离与写并发沿用既有批次守卫，本轮核查未发现新缺口 |
| `flow_demo_doc` | `src/entity/flow_demo_doc.rs`（19 字段） | common2 / handler1 / initialize5 / repository2 / service1 | 流程审批演示单 views/system/flow/index.vue | 结论：演示审批单仅测试/演练链路消费，不影响生产流程定义；本轮核查通过 |
| `flow_graph_doc` | `src/entity/flow_graph_doc.rs`（17 字段） | common2 / handler1 / initialize3 / service2 | 流程设计器画布提交 views/flow/designer/index.vue | 结论：画布文档与流程定义同生命周期，设计器提交走校验/原子写；本轮核查通过 |
| `gen_table` | `src/entity/gen_table.rs`（21 字段） | common6 / handler5 / initialize3 / repository3 / service5 | 代码生成列表/编辑/导入/预览 views/tool/gen/* | 结论：实体→仓储/服务→路由/中间件→前端入口逐层可达；字段校验、租户隔离与写并发沿用既有批次守卫，本轮核查未发现新缺口 |
| `gen_table_column` | `src/entity/gen_table_column.rs`（22 字段） | common3 / initialize3 / repository1 / service1 | 代码生成列编辑 views/tool/gen/editTable.vue、preview.vue | 结论：实体→仓储/服务→路由/中间件→前端入口逐层可达；字段校验、租户隔离与写并发沿用既有批次守卫，本轮核查未发现新缺口 |
| `report_dashboard` | `src/entity/report_dashboard.rs`（13 字段） | common3 / initialize3 / service2 | 报表大屏列表/设计器/查看 views/report/designer、view | 结论：后端由 report_dataset_handler 的 dashboard_* 入口承载，实体直接引用少属分层中转；数据隔离与 SQL 安全由 report 批次覆盖，本轮核查通过 |
| `report_dataset` | `src/entity/report_dataset.rs`（14 字段） | common10 / handler4 / initialize3 / middleware1 / router2 / service6 | 数据集管理/预览 views/report/dataset/index.vue、ChartCard.vue | 结论：实体→仓储/服务→路由/中间件→前端入口逐层可达；字段校验、租户隔离与写并发沿用既有批次守卫，本轮核查未发现新缺口 |
| `sys_alert_rule` | `src/entity/sys_alert_rule.rs`（12 字段） | common2 / handler1 / initialize4 / repository2 / router1 / service2 | 告警规则管理 views/monitor/alert/index.vue、audit-dashboard | 结论：实体→仓储/服务→路由/中间件→前端入口逐层可达；字段校验、租户隔离与写并发沿用既有批次守卫，本轮核查未发现新缺口 |
| `sys_audit_change` | `src/entity/sys_audit_change.rs`（11 字段） | audit1 / common6 / handler1 / initialize4 / middleware1 / repository3 / scheduler1 / service38 | 审计变更视图 views/system/auditChange/index.vue | 结论：审计变更由全局中间件/审计服务自动写入，前端只读检索/导出；无越权直写入口，本轮核查通过 |
| `sys_backup_log` | `src/entity/sys_backup_log.rs`（10 字段） | common4 / handler1 / initialize1 / repository2 / service1 | 备份记录 views/system/backup/index.vue、任务中心 views/system/task/index.vue | 结论：实体→仓储/服务→路由/中间件→前端入口逐层可达；字段校验、租户隔离与写并发沿用既有批次守卫，本轮核查未发现新缺口 |
| `sys_config` | `src/entity/sys_config.rs`（14 字段） | common12 / handler8 / initialize7 / middleware2 / repository3 / router2 / scheduler1 / service10 | 参数设置 views/system/config/index.vue、登录/用户页读取配置键 | 结论：实体→仓储/服务→路由/中间件→前端入口逐层可达；字段校验、租户隔离与写并发沿用既有批次守卫，本轮核查未发现新缺口 |
| `sys_data_rule` | `src/entity/sys_data_rule.rs`（15 字段） | common2 / initialize2 / service2 | 数据规则管理 views/system/dataRule/index.vue（页内直接 request） | 结论：前端页内 request 直连 /system/dataRule/*，不走 api/system/* 模块；权限键与后端一致，本轮核查通过（列为仅直接引用计数偏低并非缺口） |
| `sys_dept` | `src/entity/sys_dept.rs`（16 字段） | common7 / handler9 / initialize5 / middleware1 / repository4 / router2 / service11 | 部门管理 views/system/dept/index.vue；用户/角色/SCIM 组树选择 | 结论：实体→仓储/服务→路由/中间件→前端入口逐层可达；字段校验、租户隔离与写并发沿用既有批次守卫，本轮核查未发现新缺口 |
| `sys_dict_data` | `src/entity/sys_dict_data.rs`（17 字段） | common7 / handler1 / initialize4 / repository2 / service3 | 字典数据 views/system/dict/data.vue、detail.vue；全局字典指令 | 结论：实体→仓储/服务→路由/中间件→前端入口逐层可达；字段校验、租户隔离与写并发沿用既有批次守卫，本轮核查未发现新缺口 |
| `sys_dict_type` | `src/entity/sys_dict_type.rs`（11 字段） | common5 / handler1 / initialize3 / repository2 / service3 | 字典类型 views/system/dict/index.vue、detail.vue | 结论：实体→仓储/服务→路由/中间件→前端入口逐层可达；字段校验、租户隔离与写并发沿用既有批次守卫，本轮核查未发现新缺口 |
| `sys_flow_log` | `src/entity/sys_flow_log.rs`（17 字段） | common2 / initialize3 / repository2 / service2 | 流程审批动作/转办/会签记录 views/system/flow/index.vue | 结论：实体→仓储/服务→路由/中间件→前端入口逐层可达；字段校验、租户隔离与写并发沿用既有批次守卫，本轮核查未发现新缺口 |
| `sys_flow_task` | `src/entity/sys_flow_task.rs`（25 字段） | common4 / handler1 / initialize4 / repository2 / service1 | 待办/已办/我的/全部流程 views/system/flow/index.vue；首页待办小组件 | 结论：实体→仓储/服务→路由/中间件→前端入口逐层可达；字段校验、租户隔离与写并发沿用既有批次守卫，本轮核查未发现新缺口 |
| `sys_frontend_error` | `src/entity/sys_frontend_error.rs`（15 字段） | common5 / handler4 / initialize3 / middleware1 / repository2 / router2 / scheduler1 / service4 | 前端错误列表/详情 views/monitor/frontendError/* | 结论：实体→仓储/服务→路由/中间件→前端入口逐层可达；字段校验、租户隔离与写并发沿用既有批次守卫，本轮核查未发现新缺口 |
| `sys_job` | `src/entity/sys_job.rs`（15 字段） | common11 / handler4 / initialize4 / middleware1 / repository5 / router2 / scheduler3 / service8 | 定时任务 views/monitor/job/index.vue、detail.vue、JobStatsPanel.vue | 结论：实体→仓储/服务→路由/中间件→前端入口逐层可达；字段校验、租户隔离与写并发沿用既有批次守卫，本轮核查未发现新缺口 |
| `sys_job_log` | `src/entity/sys_job_log.rs`（10 字段） | common5 / handler3 / initialize4 / middleware1 / repository3 / router1 / scheduler1 / service3 | 任务日志 views/monitor/job/log.vue、JobStatsPanel.vue | 结论：实体→仓储/服务→路由/中间件→前端入口逐层可达；字段校验、租户隔离与写并发沿用既有批次守卫，本轮核查未发现新缺口 |
| `sys_log_archive_anchor` | `src/entity/sys_log_archive_anchor.rs`（8 字段） | common2 / handler1 / initialize1 / service2 | 审计日志归档校验 views/monitor/operlog/index.vue | 结论：归档锚点由日志归档任务生成、审计页校验消费；只读链路，本轮核查通过 |
| `sys_logininfor` | `src/entity/sys_logininfor.rs`（11 字段） | common6 / handler5 / initialize4 / middleware1 / repository2 / router2 / scheduler1 / service11 | 登录日志/我的登录 views/monitor/logininfor/index.vue、MyLoginPanel.vue | 结论：实体→仓储/服务→路由/中间件→前端入口逐层可达；字段校验、租户隔离与写并发沿用既有批次守卫，本轮核查未发现新缺口 |
| `sys_menu` | `src/entity/sys_menu.rs`（23 字段） | common8 / handler7 / initialize7 / middleware2 / repository2 / router2 / service12 | 菜单管理 views/system/menu/index.vue；路由/权限树全局消费 | 结论：实体→仓储/服务→路由/中间件→前端入口逐层可达；字段校验、租户隔离与写并发沿用既有批次守卫，本轮核查未发现新缺口 |
| `sys_msg_channel` | `src/entity/sys_msg_channel.rs`（13 字段） | common4 / initialize4 / repository3 / service4 | 消息渠道 views/system/message/channel/index.vue；模板页渠道下拉 | 结论：实体不经 handler 直接引用而由 msg_service 中转；渠道密钥脱敏与写并发由既有批次覆盖，本轮核查通过 |
| `sys_msg_send_log` | `src/entity/sys_msg_send_log.rs`（15 字段） | common3 / handler1 / initialize4 / repository2 / scheduler1 / service5 | 消息发送日志 views/system/message/log/index.vue | 结论：实体→仓储/服务→路由/中间件→前端入口逐层可达；字段校验、租户隔离与写并发沿用既有批次守卫，本轮核查未发现新缺口 |
| `sys_msg_template` | `src/entity/sys_msg_template.rs`（15 字段） | common4 / handler1 / initialize5 / repository3 / service6 | 消息模板 views/system/message/template/index.vue；告警页模板下拉 | 结论：模板写并发/快照 CAS 已由 b577 覆盖；模板页与告警页双入口共用同一服务，本轮核查通过 |
| `sys_notice` | `src/entity/sys_notice.rs`（11 字段） | common8 / handler6 / initialize2 / middleware1 / repository5 / router2 / scheduler1 / service7 | 通知公告 views/system/notice/index.vue；消息中心/工作台 | 结论：实体→仓储/服务→路由/中间件→前端入口逐层可达；字段校验、租户隔离与写并发沿用既有批次守卫，本轮核查未发现新缺口 |
| `sys_notice_read` | `src/entity/sys_notice_read.rs`（5 字段） | common6 / handler2 / initialize2 / repository5 / service2 | 公告已读用户 views/system/notice/ReadUsers.vue；消息中心已读态 | 结论：实体→仓储/服务→路由/中间件→前端入口逐层可达；字段校验、租户隔离与写并发沿用既有批次守卫，本轮核查未发现新缺口 |
| `sys_oauth_client` | `src/entity/sys_oauth_client.rs`（24 字段） | common3 / initialize4 / repository2 / service2 | SSO 客户端 views/system/oauth/client/index.vue | 结论：实体→仓储/服务→路由/中间件→前端入口逐层可达；字段校验、租户隔离与写并发沿用既有批次守卫，本轮核查未发现新缺口 |
| `sys_oauth_consent` | `src/entity/sys_oauth_consent.rs`（10 字段） | common3 / initialize3 / repository2 / service4 | OAuth 授权同意 views/sso/consent.vue、profile/ssoGrants.vue | 结论：实体→仓储/服务→路由/中间件→前端入口逐层可达；字段校验、租户隔离与写并发沿用既有批次守卫，本轮核查未发现新缺口 |
| `sys_oauth_provider` | `src/entity/sys_oauth_provider.rs`（18 字段） | common3 / initialize3 / repository2 / service1 | 第三方登录渠道 views/system/oauth/provider/index.vue、login.vue | 结论：实体→仓储/服务→路由/中间件→前端入口逐层可达；字段校验、租户隔离与写并发沿用既有批次守卫，本轮核查未发现新缺口 |
| `sys_oauth_user` | `src/entity/sys_oauth_user.rs`（14 字段） | common3 / initialize3 / repository3 / service4 | 个人第三方绑定 views/system/user/profile/oauth.vue、login/oauthlogin | 结论：实体→仓储/服务→路由/中间件→前端入口逐层可达；字段校验、租户隔离与写并发沿用既有批次守卫，本轮核查未发现新缺口 |
| `sys_op_recording` | `src/entity/sys_op_recording.rs`（13 字段） | common2 / handler1 / initialize1 / repository2 / scheduler1 / service3 | 操作录制主数据 views/tool/recording/index.vue、任务中心跳转 | 结论：实体→仓储/服务→路由/中间件→前端入口逐层可达；字段校验、租户隔离与写并发沿用既有批次守卫，本轮核查未发现新缺口 |
| `sys_op_recording_run` | `src/entity/sys_op_recording_run.rs`（13 字段） | common2 / handler1 / initialize1 / repository2 / scheduler1 / service1 | 录制回放记录 views/tool/recording/index.vue | 结论：实体→仓储/服务→路由/中间件→前端入口逐层可达；字段校验、租户隔离与写并发沿用既有批次守卫，本轮核查未发现新缺口 |
| `sys_op_recording_step` | `src/entity/sys_op_recording_step.rs`（14 字段） | common2 / handler1 / initialize1 / repository1 / service2 | 录制步骤编辑 views/tool/recording/index.vue | 结论：实体→仓储/服务→路由/中间件→前端入口逐层可达；字段校验、租户隔离与写并发沿用既有批次守卫，本轮核查未发现新缺口 |
| `sys_oper_log` | `src/entity/sys_oper_log.rs`（23 字段） | common14 / handler7 / initialize5 / middleware3 / repository3 / router2 / scheduler1 / service7 | 操作日志/详情 views/monitor/operlog/*；审计大屏/首页小组件 | 结论：实体→仓储/服务→路由/中间件→前端入口逐层可达；字段校验、租户隔离与写并发沿用既有批次守卫，本轮核查未发现新缺口 |
| `sys_pat` | `src/entity/sys_pat.rs`（15 字段） | common4 / handler3 / initialize8 / middleware3 / repository3 / router2 / service5 | 个人/管理 PAT views/system/user/profile/patToken.vue、monitor/pat/index.vue | 结论：实体→仓储/服务→路由/中间件→前端入口逐层可达；字段校验、租户隔离与写并发沿用既有批次守卫，本轮核查未发现新缺口 |
| `sys_post` | `src/entity/sys_post.rs`（12 字段） | common6 / handler8 / initialize1 / middleware1 / repository2 / router2 / service6 | 岗位管理 views/system/post/index.vue；用户岗位选择 | 结论：实体→仓储/服务→路由/中间件→前端入口逐层可达；字段校验、租户隔离与写并发沿用既有批次守卫，本轮核查未发现新缺口 |
| `sys_rate_limit` | `src/entity/sys_rate_limit.rs`（10 字段） | common4 / handler3 / initialize2 / middleware2 / repository2 / router2 / service2 | 限流配置 views/system/rateLimit/index.vue | 结论：实体→仓储/服务→路由/中间件→前端入口逐层可达；字段校验、租户隔离与写并发沿用既有批次守卫，本轮核查未发现新缺口 |
| `sys_recording_command` | `src/entity/sys_recording_command.rs`（13 字段） | common2 / initialize1 / repository2 / service2 | 录制快捷指令 dialog views/tool/recording/index.vue | 结论：实体→仓储/服务→路由/中间件→前端入口逐层可达；字段校验、租户隔离与写并发沿用既有批次守卫，本轮核查未发现新缺口 |
| `sys_report` | `src/entity/sys_report.rs`（12 字段） | common9 / handler7 / initialize4 / middleware1 / repository4 / router3 / scheduler1 / service9 | 报表定义 views/system/report/index.vue、sub/index.vue | 结论：实体→仓储/服务→路由/中间件→前端入口逐层可达；字段校验、租户隔离与写并发沿用既有批次守卫，本轮核查未发现新缺口 |
| `sys_report_board` | `src/entity/sys_report_board.rs`（8 字段） | common5 / handler4 / initialize2 / repository2 / router2 / service5 | 自定义报表看板 views/tool/reportBoard/index.vue | 结论：实体→仓储/服务→路由/中间件→前端入口逐层可达；字段校验、租户隔离与写并发沿用既有批次守卫，本轮核查未发现新缺口 |
| `sys_report_sub` | `src/entity/sys_report_sub.rs`（17 字段） | common3 / handler1 / initialize2 / repository2 / service2 | 报表订阅 views/system/report/sub/index.vue、SubReportSection.vue | 结论：实体→仓储/服务→路由/中间件→前端入口逐层可达；字段校验、租户隔离与写并发沿用既有批次守卫，本轮核查未发现新缺口 |
| `sys_role` | `src/entity/sys_role.rs`（17 字段） | common14 / handler11 / initialize6 / middleware1 / repository10 / router3 / service17 | 角色管理/授权用户/数据权限/字段权限 views/system/role/* | 结论：实体→仓储/服务→路由/中间件→前端入口逐层可达；字段校验、租户隔离与写并发沿用既有批次守卫，本轮核查未发现新缺口 |
| `sys_role_data_rule` | `src/entity/sys_role_data_rule.rs`（2 字段） | common2 / initialize1 / service1 | 数据规则关联角色 views/system/dataRule/index.vue、角色数据权限弹窗 | 结论：与 sys_data_rule 同链路，前端角色数据权限统一维护；无独立删除接口导致孤儿行（服务层级联清理由数据规则删除覆盖） |
| `sys_role_dept` | `src/entity/sys_role_dept.rs`（2 字段） | common4 / repository4 / service4 | 角色数据范围部门 views/system/role/DataScopeDialog.vue | 结论：实体→仓储/服务→路由/中间件→前端入口逐层可达；字段校验、租户隔离与写并发沿用既有批次守卫，本轮核查未发现新缺口 |
| `sys_role_field_perm` | `src/entity/sys_role_field_perm.rs`（5 字段） | common4 / handler2 / initialize2 / middleware1 / repository3 / router2 / service5 | 角色字段权限 views/system/role/index.vue | 结论：实体→仓储/服务→路由/中间件→前端入口逐层可达；字段校验、租户隔离与写并发沿用既有批次守卫，本轮核查未发现新缺口 |
| `sys_role_menu` | `src/entity/sys_role_menu.rs`（2 字段） | common4 / initialize4 / repository5 / service6 | 角色菜单权限 views/system/role/index.vue | 结论：实体→仓储/服务→路由/中间件→前端入口逐层可达；字段校验、租户隔离与写并发沿用既有批次守卫，本轮核查未发现新缺口 |
| `sys_scim_group` | `src/entity/sys_scim_group.rs`（9 字段） | common4 / handler4 / initialize4 / router2 / service4 | SCIM 组映射 views/system/scimGroup/index.vue | 结论：实体→仓储/服务→路由/中间件→前端入口逐层可达；字段校验、租户隔离与写并发沿用既有批次守卫，本轮核查未发现新缺口 |
| `sys_scim_group_binding` | `src/entity/sys_scim_group_binding.rs`（4 字段） | common2 / initialize2 / service1 | SCIM 组角色/部门绑定（同上页面） | 结论：实体→仓储/服务→路由/中间件→前端入口逐层可达；字段校验、租户隔离与写并发沿用既有批次守卫，本轮核查未发现新缺口 |
| `sys_scim_group_member` | `src/entity/sys_scim_group_member.rs`（3 字段） | common3 / initialize2 / service3 | SCIM 组成员同步（同上页面） | 结论：实体→仓储/服务→路由/中间件→前端入口逐层可达；字段校验、租户隔离与写并发沿用既有批次守卫，本轮核查未发现新缺口 |
| `sys_shared_kv` | `src/entity/sys_shared_kv.rs`（3 字段） | common3 / handler2 / initialize1 / scheduler1 / service2 | 基础设施表：分布式缓存/任务/验证码等后端内部使用，无独立界面 | 结论：内部基础设施，不暴露 CRUD 页面符合最小攻击面；路由与权限表无入口，本轮核查通过 |
| `sys_shared_lock` | `src/entity/sys_shared_lock.rs`（3 字段） | common2 / initialize2 | 基础设施表：跨实例互斥锁/分布式锁后端内部使用，无独立界面 | 结论：内部基础设施，仅由服务端事务/写保护调用；无 UI 入口且有服务层封装，本轮核查通过 |
| `sys_task` | `src/entity/sys_task.rs`（13 字段） | common4 / handler3 / initialize4 / middleware1 / repository2 / router2 / scheduler1 / service6 | 异步任务中心 views/system/task/index.vue（备份/录制产物） | 结论：实体→仓储/服务→路由/中间件→前端入口逐层可达；字段校验、租户隔离与写并发沿用既有批次守卫，本轮核查未发现新缺口 |
| `sys_tenant` | `src/entity/sys_tenant.rs`（18 字段） | common13 / handler9 / initialize5 / middleware2 / repository5 / router4 / service17 | 租户管理/套餐视图 views/system/tenant/index.vue | 结论：实体→仓储/服务→路由/中间件→前端入口逐层可达；字段校验、租户隔离与写并发沿用既有批次守卫，本轮核查未发现新缺口 |
| `sys_tenant_domain` | `src/entity/sys_tenant_domain.rs`（15 字段） | common4 / handler4 / initialize3 / middleware2 / repository3 / router2 / service6 | 租户域名 views/system/tenant/TenantDomainPanel.vue、domain/index.vue | 结论：实体→仓储/服务→路由/中间件→前端入口逐层可达；字段校验、租户隔离与写并发沿用既有批次守卫，本轮核查未发现新缺口 |
| `sys_tenant_menu` | `src/entity/sys_tenant_menu.rs`（12 字段） | common4 / handler1 / initialize1 / repository2 / service6 | 租户导航菜单 views/system/tenant/nav/index.vue | 结论：实体→仓储/服务→路由/中间件→前端入口逐层可达；字段校验、租户隔离与写并发沿用既有批次守卫，本轮核查未发现新缺口 |
| `sys_tenant_migration_map` | `src/entity/sys_tenant_migration_map.rs`（5 字段） | common2 / initialize1 | 预留映射表：仅初始化/迁移内部使用，按既有设计不提供 UI | 结论：既有设计保留的后端迁移映射表，当前无业务写入入口；未被前端误暴露，本轮核查通过 |
| `sys_tenant_package` | `src/entity/sys_tenant_package.rs`（12 字段） | common5 / initialize4 / service4 | 租户套餐能力 views/system/tenant/index.vue、套餐导出/能力位 | 结论：实体→仓储/服务→路由/中间件→前端入口逐层可达；字段校验、租户隔离与写并发沿用既有批次守卫，本轮核查未发现新缺口 |
| `sys_token_revocation` | `src/entity/sys_token_revocation.rs`（3 字段） | common2 / handler1 / initialize2 / scheduler1 / service1 | 基础设施表：令牌吊销清单，登录/登出/在线会话链路内部消费 | 结论：令牌吊销表仅服务端安全链路写入，前端不直接访问；与 online/登出链路联动，本轮核查通过 |
| `sys_user` | `src/entity/sys_user.rs`（24 字段） | audit1 / common29 / handler15 / initialize5 / middleware3 / repository14 / router4 / service31 | 用户管理/详情/导入/资料/头像 views/system/user/*；全局登录态 | 结论：实体→仓储/服务→路由/中间件→前端入口逐层可达；字段校验、租户隔离与写并发沿用既有批次守卫，本轮核查未发现新缺口 |
| `sys_user_credential` | `src/entity/sys_user_credential.rs`（10 字段） | common3 / handler1 / initialize3 / repository2 / service5 | 通行密钥/TOTP 凭据 views/system/user/profile/passkeys.vue、totp.vue | 结论：实体→仓储/服务→路由/中间件→前端入口逐层可达；字段校验、租户隔离与写并发沿用既有批次守卫，本轮核查未发现新缺口 |
| `sys_user_dept` | `src/entity/sys_user_dept.rs`（5 字段） | common3 / handler1 / initialize3 / repository2 / service4 | 用户部门关联 views/system/user/index.vue、UserFormDialog.vue | 结论：实体→仓储/服务→路由/中间件→前端入口逐层可达；字段校验、租户隔离与写并发沿用既有批次守卫，本轮核查未发现新缺口 |
| `sys_user_post` | `src/entity/sys_user_post.rs`（2 字段） | common3 / repository3 / service4 | 用户岗位关联 views/system/user/index.vue、UserFormDialog.vue | 结论：实体→仓储/服务→路由/中间件→前端入口逐层可达；字段校验、租户隔离与写并发沿用既有批次守卫，本轮核查未发现新缺口 |
| `sys_user_pref` | `src/entity/sys_user_pref.rs`（10 字段） | common2 / handler3 / initialize2 / repository2 / router2 / service5 | 用户偏好（工作台/仪表盘布局）后端偏好接口与前端本地布局联动 | 结论：偏好写入走服务层覆盖与默认值合并，前端仪表盘布局读写同源；本轮核查通过 |
| `sys_user_role` | `src/entity/sys_user_role.rs`（3 字段） | common5 / handler1 / initialize3 / repository6 / service9 | 用户角色/授权角色 views/system/user/index.vue、UserFormDialog.vue、authRole.vue | 结论：实体→仓储/服务→路由/中间件→前端入口逐层可达；字段校验、租户隔离与写并发沿用既有批次守卫，本轮核查未发现新缺口 |
| `sys_web_hook` | `src/entity/sys_web_hook.rs`（16 字段） | common9 / handler15 / initialize7 / middleware1 / repository3 / router2 / scheduler1 / service6 | Webhook 配置/测试 views/system/webHook/index.vue、EventCatalogSection.vue | 结论：实体→仓储/服务→路由/中间件→前端入口逐层可达；字段校验、租户隔离与写并发沿用既有批次守卫，本轮核查未发现新缺口 |
| `sys_web_hook_log` | `src/entity/sys_web_hook_log.rs`（14 字段） | common3 / handler1 / initialize5 / repository2 / scheduler1 / service2 | Webhook 发送日志 views/system/webHook/log/index.vue | 结论：实体→仓储/服务→路由/中间件→前端入口逐层可达；字段校验、租户隔离与写并发沿用既有批次守卫，本轮核查未发现新缺口 |
| `sys_webhook_event` | `src/entity/sys_webhook_event.rs`（8 字段） | common2 / handler1 / initialize3 / repository2 / router1 / service1 | Webhook 事件目录 views/system/webHook/EventCatalogSection.vue | 结论：实体→仓储/服务→路由/中间件→前端入口逐层可达；字段校验、租户隔离与写并发沿用既有批次守卫，本轮核查未发现新缺口 |

### 3.1 逐表核查小结

- 69 张表中 65 张为业务/系统/监控/工具/报表/流程实体，4 张为基础设施与预留表（`sys_shared_kv`、`sys_shared_lock`、`sys_token_revocation`、`sys_tenant_migration_map`）；后者按设计不提供 CRUD UI，未发现前端误暴露入口。
- 全部有前端入口的实体均能沿「实体→repository/service→handler/router→权限键→前端页面」走通；未发现孤立路由、无权限入口或前端引用了不存在端点的断链。
- 发现并记录的唯一能力缺口在文件管理主链（对应文件系统存储而非 SQL 实体表）：缺批量打包下载与 TXT 在线预览，已列入本轮 F1/F2。

## 4. 前端界面 → API → 后端 → 实体表逐界面核查记录（135 个视图）

| # | 视图文件 | 功能定位与操作 | 直接 API / 权限形态 | 对应后端落表 | 核查结论 |
| --- | --- | --- | --- | --- | --- |
| 1 | `views/ai/panel/index.vue` | 页面子组件：index（负责所属页面的局部展示/交互，操作通过 props/emit 或组合式函数聚合） | aiChat[POST]、aiTables；有权限标注 | 由父页面/组合式函数间接访问，见页面直接 API 与所属模块表族 | 通过：操作均走统一请求/守卫/反馈链 |
| 2 | `views/dashboard/QuickEntryPanel.vue` | 仪表盘子组件：QuickEntryPanel（负责所属页面的局部展示/交互，操作通过 props/emit 或组合式函数聚合） | 无直接 API import（经请求封装/子组件/本地状态）；无显式写权限 | sys_user_pref、sys_config、sys_oper_log、sys_logininfor、sys_flow_task、sys_notice | 通过：操作均走统一请求/守卫/反馈链 |
| 3 | `views/dashboard/StatCards.vue` | 仪表盘子组件：StatCards（负责所属页面的局部展示/交互，操作通过 props/emit 或组合式函数聚合） | 无直接 API import（经请求封装/子组件/本地状态）；无显式写权限 | sys_user_pref、sys_config、sys_oper_log、sys_logininfor、sys_flow_task、sys_notice | 通过：操作均走统一请求/守卫/反馈链 |
| 4 | `views/dashboard/WidgetCard.vue` | 仪表盘子组件：WidgetCard（负责所属页面的局部展示/交互，操作通过 props/emit 或组合式函数聚合） | 无直接 API import（经请求封装/子组件/本地状态）；无显式写权限 | sys_user_pref、sys_config、sys_oper_log、sys_logininfor、sys_flow_task、sys_notice | 通过：操作均走统一请求/守卫/反馈链 |
| 5 | `views/dashboard/index.vue` | 首页仪表盘：布局编辑/重置/显隐、小组件渲染、快捷入口 | 无直接 API import（经请求封装/子组件/本地状态）；无显式写权限 | sys_user_pref、sys_config、sys_oper_log、sys_logininfor、sys_flow_task、sys_notice | 通过：操作均走统一请求/守卫/反馈链 |
| 6 | `views/dashboard/widgets/FlowTodoWidget.vue` | 仪表盘小组件：FlowTodoWidget（负责所属页面的局部展示/交互，操作通过 props/emit 或组合式函数聚合） | flowPendingCount；无显式写权限 | sys_flow_task | 通过：操作均走统一请求/守卫/反馈链 |
| 7 | `views/dashboard/widgets/LoginTrendWidget.vue` | 仪表盘小组件：LoginTrendWidget（负责所属页面的局部展示/交互，操作通过 props/emit 或组合式函数聚合） | 无直接 API import（经请求封装/子组件/本地状态）；无显式写权限 | sys_user_pref、sys_config、sys_oper_log、sys_logininfor、sys_flow_task、sys_notice | 通过：操作均走统一请求/守卫/反馈链 |
| 8 | `views/dashboard/widgets/OperPieWidget.vue` | 仪表盘小组件：OperPieWidget（负责所属页面的局部展示/交互，操作通过 props/emit 或组合式函数聚合） | 无直接 API import（经请求封装/子组件/本地状态）；无显式写权限 | sys_oper_log、sys_log_archive_anchor、sys_audit_change | 通过：操作均走统一请求/守卫/反馈链 |
| 9 | `views/dashboard/widgets/QuickEntryWidget.vue` | 仪表盘小组件：QuickEntryWidget（负责所属页面的局部展示/交互，操作通过 props/emit 或组合式函数聚合） | 无直接 API import（经请求封装/子组件/本地状态）；无显式写权限 | sys_user_pref、sys_config、sys_oper_log、sys_logininfor、sys_flow_task、sys_notice | 通过：操作均走统一请求/守卫/反馈链 |
| 10 | `views/dashboard/widgets/RecentOperLogWidget.vue` | 仪表盘小组件：RecentOperLogWidget（负责所属页面的局部展示/交互，操作通过 props/emit 或组合式函数聚合） | 无直接 API import（经请求封装/子组件/本地状态）；无显式写权限 | sys_oper_log、sys_log_archive_anchor、sys_audit_change | 通过：操作均走统一请求/守卫/反馈链 |
| 11 | `views/dashboard/widgets/StatCardsWidget.vue` | 仪表盘小组件：StatCardsWidget（负责所属页面的局部展示/交互，操作通过 props/emit 或组合式函数聚合） | 无直接 API import（经请求封装/子组件/本地状态）；无显式写权限 | sys_user_pref、sys_config、sys_oper_log、sys_logininfor、sys_flow_task、sys_notice | 通过：操作均走统一请求/守卫/反馈链 |
| 12 | `views/dashboard/widgets/UserTrendWidget.vue` | 仪表盘小组件：UserTrendWidget（负责所属页面的局部展示/交互，操作通过 props/emit 或组合式函数聚合） | 无直接 API import（经请求封装/子组件/本地状态）；无显式写权限 | sys_user_pref、sys_config、sys_oper_log、sys_logininfor、sys_flow_task、sys_notice | 通过：操作均走统一请求/守卫/反馈链 |
| 13 | `views/error/401.vue` | 错误页：401（负责所属页面的局部展示/交互，操作通过 props/emit 或组合式函数聚合） | 无直接 API import（经请求封装/子组件/本地状态）；无显式写权限 | 静态/路由重定向/公开条款页，无实体写入 | 通过：操作均走统一请求/守卫/反馈链 |
| 14 | `views/error/403.vue` | 错误页：403（负责所属页面的局部展示/交互，操作通过 props/emit 或组合式函数聚合） | 无直接 API import（经请求封装/子组件/本地状态）；无显式写权限 | 静态/路由重定向/公开条款页，无实体写入 | 通过：操作均走统一请求/守卫/反馈链 |
| 15 | `views/error/404.vue` | 404 页面：图形提示与返回入口 | 无直接 API import（经请求封装/子组件/本地状态）；无显式写权限 | 静态/路由重定向/公开条款页，无实体写入 | 通过：操作均走统一请求/守卫/反馈链 |
| 16 | `views/error/500.vue` | 错误页：500（负责所属页面的局部展示/交互，操作通过 props/emit 或组合式函数聚合） | 无直接 API import（经请求封装/子组件/本地状态）；无显式写权限 | 静态/路由重定向/公开条款页，无实体写入 | 通过：操作均走统一请求/守卫/反馈链 |
| 17 | `views/error/network-error.vue` | 错误页：network-error（负责所属页面的局部展示/交互，操作通过 props/emit 或组合式函数聚合） | 无直接 API import（经请求封装/子组件/本地状态）；无显式写权限 | 静态/路由重定向/公开条款页，无实体写入 | 通过：操作均走统一请求/守卫/反馈链 |
| 18 | `views/flow/designer/index.vue` | 流程设计器：定义列表、新增/编辑/删除、画布节点连线、校验测试提交、发布、版本差异对比 | addFlowDefinition[POST]、editFlowDefinition[PUT]、getFlowDefinition、listFlowDefinitions、publishFlowDefinition[POST]、submitGraphDoc、removeFlowDefinition[DELETE]；写权限 4 个 | flow_definition、flow_graph_doc、flow_demo_doc、sys_flow_task、sys_flow_log | 通过：操作均走统一请求/守卫/反馈链 |
| 19 | `views/index.vue` | 门户首页：刷新、访问仓库/工作台入口 | 无直接 API import（经请求封装/子组件/本地状态）；无显式写权限 | 静态/路由重定向/公开条款页，无实体写入 | 通过：操作均走统一请求/守卫/反馈链 |
| 20 | `views/legal/privacy.vue` | 法律条款静态页：privacy（负责所属页面的局部展示/交互，操作通过 props/emit 或组合式函数聚合） | 无直接 API import（经请求封装/子组件/本地状态）；无显式写权限 | 静态/路由重定向/公开条款页，无实体写入 | 通过：操作均走统一请求/守卫/反馈链 |
| 21 | `views/lock.vue` | 锁屏页：解锁、退出登录 | unlockScreen[POST]；无显式写权限 | sys_user_credential、sys_user、sys_token_revocation | 通过：只读/公开或由父组件/后端统一控制写权限（已核对路由权限表） |
| 22 | `views/login.vue` | 登录页：账号密码、验证码、Passkey、第三方登录渠道跳转/绑定 | getCodeImg、listEnabledProviders、getAuthorizeUrl、bindOauth[POST]、webauthnLoginStart[POST]、webauthnLoginFinish[POST]；无显式写权限 | sys_oauth_provider、sys_oauth_user、sys_oauth_consent、sys_user、sys_token_revocation | 通过：只读/公开或由父组件/后端统一控制写权限（已核对路由权限表） |
| 23 | `views/monitor/aiHistory/index.vue` | AI 历史记录：搜索、刷新、导出（经组合式函数绑定列/查询） | 无直接 API import（经请求封装/子组件/本地状态）；无显式写权限 | AI 会话历史（后端 ai_history 服务/存储，对应菜单 monitor:aiHistory:list） | 通过：操作均走统一请求/守卫/反馈链 |
| 24 | `views/monitor/alert/index.vue` | 告警规则：查询、新增/编辑、删除、启停、立即评估、导出、渠道/模板联动 | listAlert、getAlert、addAlert[POST]、updateAlert[PUT]、delAlert[DELETE]、changeAlertEnabled[PUT]、evaluateAlert[POST]、listChannel 等 9 个；写权限 3 个 | sys_alert_rule、sys_msg_channel、sys_msg_template | 通过：操作均走统一请求/守卫/反馈链 |
| 25 | `views/monitor/audit-dashboard/AlarmPanel.vue` | 审计大屏子组件：AlarmPanel（负责所属页面的局部展示/交互，操作通过 props/emit 或组合式函数聚合） | 无直接 API import（经请求封装/子组件/本地状态）；无显式写权限 | sys_alert_rule、sys_msg_channel、sys_msg_template | 通过：操作均走统一请求/守卫/反馈链 |
| 26 | `views/monitor/audit-dashboard/StatCards.vue` | 审计大屏子组件：StatCards（负责所属页面的局部展示/交互，操作通过 props/emit 或组合式函数聚合） | 无直接 API import（经请求封装/子组件/本地状态）；无显式写权限 | sys_oper_log、sys_logininfor、sys_audit_change、sys_alert_rule | 通过：操作均走统一请求/守卫/反馈链 |
| 27 | `views/monitor/audit-dashboard/index.vue` | 审计大屏：审计统计聚合、告警状态、刷新、PDF 导出 | getAlarmStatus；有权限标注 | sys_oper_log、sys_logininfor、sys_audit_change、sys_alert_rule | 通过：操作均走统一请求/守卫/反馈链 |
| 28 | `views/monitor/cache/CacheKeys.vue` | 缓存监控子组件：CacheKeys（负责所属页面的局部展示/交互，操作通过 props/emit 或组合式函数聚合） | listCacheName、listCacheKey、getCacheValue、clearCacheName[DELETE]、clearCacheKey[DELETE]；有权限标注 | 缓存后端 Redis 与 sys_config（非实体表） | 通过：操作均走统一请求/守卫/反馈链 |
| 29 | `views/monitor/cache/CacheOverview.vue` | 缓存监控子组件：CacheOverview（负责所属页面的局部展示/交互，操作通过 props/emit 或组合式函数聚合） | getCache；无显式写权限 | 缓存后端 Redis 与 sys_config（非实体表） | 通过：操作均走统一请求/守卫/反馈链 |
| 30 | `views/monitor/cache/CacheStats.vue` | 缓存监控子组件：CacheStats（负责所属页面的局部展示/交互，操作通过 props/emit 或组合式函数聚合） | getHotKeys、getPrefixStats、clearCacheKey[DELETE]；有权限标注 | 缓存后端 Redis 与 sys_config（非实体表） | 通过：操作均走统一请求/守卫/反馈链 |
| 31 | `views/monitor/cache/index.vue` | 缓存监控容器：聚合概览/键列表/统计子视图 | 无直接 API import（经请求封装/子组件/本地状态）；无显式写权限 | 缓存后端 Redis 与 sys_config（非实体表） | 通过：操作均走统一请求/守卫/反馈链 |
| 32 | `views/monitor/frontendError/detail.vue` | 页面子组件：detail（负责所属页面的局部展示/交互，操作通过 props/emit 或组合式函数聚合） | 无直接 API import（经请求封装/子组件/本地状态）；无显式写权限 | sys_frontend_error | 通过：操作均走统一请求/守卫/反馈链 |
| 33 | `views/monitor/frontendError/index.vue` | 前端错误监控：查询、单删、清空、统计、详情跳转 | listFrontendError、delFrontendError[DELETE]、cleanFrontendError[DELETE]、getFrontendErrorStats；写权限 1 个 | sys_frontend_error | 通过：操作均走统一请求/守卫/反馈链 |
| 34 | `views/monitor/health/index.vue` | 健康检查：刷新指标摘要与数据库连接池信息、重试 | getDbPool、getMetricsSummary；无显式写权限 | 运行时探针/指标聚合（非实体表）与 sys_config | 通过：操作均走统一请求/守卫/反馈链 |
| 35 | `views/monitor/ip-location/index.vue` | IP 定位库：状态查询、配置保存、立即更新、重载库/xdb | getIpLocationStatus、getIpLocationConfig、saveIpLocationConfig[PUT]、updateIpLocationNow[POST]、reloadIpLocation[POST]、reloadIpXdb[POST]；写权限 1 个 | sys_config（IP 库配置项）与本地 xdb 文件 | 通过：操作均走统一请求/守卫/反馈链 |
| 36 | `views/monitor/job/JobStatsPanel.vue` | 定时任务子组件：JobStatsPanel（负责所属页面的局部展示/交互，操作通过 props/emit 或组合式函数聚合） | getJobLogStats；无显式写权限 | sys_job、sys_job_log | 通过：操作均走统一请求/守卫/反馈链 |
| 37 | `views/monitor/job/detail.vue` | 定时任务子组件：detail（负责所属页面的局部展示/交互，操作通过 props/emit 或组合式函数聚合） | 无直接 API import（经请求封装/子组件/本地状态）；无显式写权限 | sys_job、sys_job_log | 通过：操作均走统一请求/守卫/反馈链 |
| 38 | `views/monitor/job/index.vue` | 定时任务：查询、新增/编辑、删除、执行一次、启停、导出、详情/日志入口 | listJob、getJob、delJob[DELETE]、addJob[POST]、updateJob[PUT]、runJob[PUT]、changeJobStatus[PUT]；写权限 5 个 | sys_job、sys_job_log | 通过：操作均走统一请求/守卫/反馈链 |
| 39 | `views/monitor/job/log.vue` | 任务日志：查询、删除、清空、导出、详情 | getJob、listJobLog、delJobLog[DELETE]、cleanJobLog[DELETE]；写权限 2 个 | sys_job、sys_job_log | 通过：操作均走统一请求/守卫/反馈链 |
| 40 | `views/monitor/logininfor/MyLoginPanel.vue` | 登录日志子组件：MyLoginPanel（负责所属页面的局部展示/交互，操作通过 props/emit 或组合式函数聚合） | listMyLogin；无显式写权限 | sys_logininfor、sys_user、sys_token_revocation | 通过：操作均走统一请求/守卫/反馈链 |
| 41 | `views/monitor/logininfor/index.vue` | 登录日志：查询、删除、清空、解锁、导出、我的登录切换 | list、delLogininfor[DELETE]、cleanLogininfor[DELETE]、unlockLogininfor[POST]；写权限 2 个 | sys_logininfor、sys_user、sys_token_revocation | 通过：写操作均有权限键/行级守卫，前后端错误语义一致 |
| 42 | `views/monitor/logtail/index.vue` | 日志查看：文件列表/过滤、刷新、尾部读取 | listLogFiles、tailLogFile；无显式写权限 | 日志文件系统（非实体表） | 通过：操作均走统一请求/守卫/反馈链 |
| 43 | `views/monitor/observability/index.vue` | 可观测性：慢 SQL/错误日志/Redis 统计查询、搜索、清空 | listSlowSql、slowSqlStats、clearSlowSql[DELETE]、listErrorLog、errorLogStats、clearErrorLog[DELETE]、redisStats；写权限 1 个 | 慢 SQL/错误日志/Redis 运行时聚合（经基础设施服务，无独立实体表） | 通过：操作均走统一请求/守卫/反馈链 |
| 44 | `views/monitor/online/MySessionPanel.vue` | 页面子组件：MySessionPanel（负责所属页面的局部展示/交互，操作通过 props/emit 或组合式函数聚合） | listMySessions、logoutMySession[DELETE]；无显式写权限 | sys_user、sys_logininfor、sys_token_revocation（会话态） | 通过：只读/公开或由父组件/后端统一控制写权限（已核对路由权限表） |
| 45 | `views/monitor/online/index.vue` | 在线会话：查询、强制下线、批量强退、我的会话切换 | forceLogout[DELETE]、batchForceLogout[POST]、list；有权限标注 | sys_user、sys_logininfor、sys_token_revocation（会话态） | 通过：写操作均有权限键/行级守卫，前后端错误语义一致 |
| 46 | `views/monitor/operlog/detail.vue` | 操作日志子组件：detail（负责所属页面的局部展示/交互，操作通过 props/emit 或组合式函数聚合） | 无直接 API import（经请求封装/子组件/本地状态）；无显式写权限 | sys_oper_log、sys_log_archive_anchor、sys_audit_change | 通过：操作均走统一请求/守卫/反馈链 |
| 47 | `views/monitor/operlog/index.vue` | 操作日志：查询、删除、清空、导出/PDF、哈希链校验、合规报告、归档锚点/下载 | list、delOperlog[DELETE]、cleanOperlog[DELETE]、verifyChain、getComplianceReport、listArchiveAnchors、downloadArchiveFile；写权限 2 个 | sys_oper_log、sys_log_archive_anchor、sys_audit_change | 通过：操作均走统一请求/守卫/反馈链 |
| 48 | `views/monitor/pat/index.vue` | PAT 管理：查询、吊销 | listPat、revokePat[DELETE]；写权限 1 个 | sys_pat、sys_user | 通过：操作均走统一请求/守卫/反馈链 |
| 49 | `views/monitor/server/index.vue` | 服务器监控：读取资源指标、刷新 | getServer；无显式写权限 | 运行时探针/指标聚合（非实体表）与 sys_config | 通过：操作均走统一请求/守卫/反馈链 |
| 50 | `views/oauthlogin.vue` | 第三方登录绑定/跳转页 | bindOauth[POST]；无显式写权限 | sys_oauth_provider、sys_oauth_user、sys_oauth_consent、sys_user、sys_token_revocation | 通过：只读/公开或由父组件/后端统一控制写权限（已核对路由权限表） |
| 51 | `views/redirect/index.vue` | 页面子组件：index（负责所属页面的局部展示/交互，操作通过 props/emit 或组合式函数聚合） | 无直接 API import（经请求封装/子组件/本地状态）；无显式写权限 | 静态/路由重定向/公开条款页，无实体写入 | 通过：操作均走统一请求/守卫/反馈链 |
| 52 | `views/register.vue` | 注册页：验证码、提交注册 | getCodeImg、register[POST]；无显式写权限 | sys_oauth_provider、sys_oauth_user、sys_oauth_consent、sys_user、sys_token_revocation | 通过：只读/公开或由父组件/后端统一控制写权限（已核对路由权限表） |
| 53 | `views/report/components/ChartCard.vue` | 报表模块子组件：ChartCard（负责所属页面的局部展示/交互，操作通过 props/emit 或组合式函数聚合） | previewDataset；无显式写权限 | report_dataset、report_dashboard、sys_report_board | 通过：操作均走统一请求/守卫/反馈链 |
| 54 | `views/report/dataset/index.vue` | 报表数据集：查询、新增/编辑、删除、SQL 查看、试跑预览 | addDataset[POST]、editDataset[PUT]、getDataset、getDatasetSql[POST]、listDataset、previewDataset、removeDataset[DELETE]；写权限 1 个 | report_dataset、report_dashboard、sys_report_board | 通过：操作均走统一请求/守卫/反馈链 |
| 55 | `views/report/designer/index.vue` | 报表大屏设计器：看板列表、新增/删除/保存、图表增删配置、数据集选择 | getDashboard、listDashboard、listDataset、removeDashboard[DELETE]、saveDashboard；写权限 2 个 | report_dataset、report_dashboard、sys_report_board | 通过：操作均走统一请求/守卫/反馈链 |
| 56 | `views/report/view/index.vue` | 报表大屏查看：选择看板、刷新、全屏、PDF 导出 | getDashboard、listDashboard；写权限 1 个 | report_dataset、report_dashboard、sys_report_board | 通过：操作均走统一请求/守卫/反馈链 |
| 57 | `views/sso/consent.vue` | SSO 授权同意页：同意/拒绝/返回首页 | submitSsoConsent[POST]；无显式写权限 | sys_oauth_user、sys_oauth_provider、sys_oauth_consent | 通过：只读/公开或由父组件/后端统一控制写权限（已核对路由权限表） |
| 58 | `views/system/aiConfig/index.vue` | AI 配置：读取、测试连接、保存 | getAiConfig、testAiConfig[POST]、updateAiConfig[PUT]；写权限 1 个 | sys_config（ai 配置项）与 sys_audit_change | 通过：操作均走统一请求/守卫/反馈链 |
| 59 | `views/system/auditChange/index.vue` | 审计变更记录：查询、重置、导出 | listAuditChange、exportAuditChange；写权限 1 个 | sys_audit_change、sys_oper_log、sys_logininfor | 通过：操作均走统一请求/守卫/反馈链 |
| 60 | `views/system/backup/index.vue` | 备份恢复：列表、创建、恢复、删除、下载、租户包导出 | listBackup、createBackup[POST]、restoreBackup[POST]、delBackup[DELETE]、downloadBackup、selfExportTenantPackage[POST]；写权限 5 个 | sys_backup_log、sys_task、sys_op_recording_run | 通过：操作均走统一请求/守卫/反馈链 |
| 61 | `views/system/config/index.vue` | 参数设置：查询、新增/编辑、删除、导出、刷新/失效缓存 | listConfig、getConfig、delConfig[DELETE]、addConfig[POST]、updateConfig[PUT]、refreshCache[DELETE]、invalidateConfigCache；写权限 4 个 | sys_config | 通过：操作均走统一请求/守卫/反馈链 |
| 62 | `views/system/dataRule/index.vue` | 数据规则管理：列表、新增/编辑、删除、角色绑定（页内直接 request 调用） | 无直接 API import（经请求封装/子组件/本地状态）；写权限 3 个 | sys_data_rule、sys_role_data_rule、sys_role、sys_dept | 通过：页内直连 request 的 4 个端点与后端权限键一致，无第二套基地址 |
| 63 | `views/system/dept/index.vue` | 部门管理：树查询、新增/编辑、删除、排序、刷新部门树 | listDept、getDept、delDept[DELETE]、addDept[POST]、updateDept[PUT]、updateDeptSort[PUT]、listDeptExcludeChild、refreshDeptTreeSelect；写权限 3 个 | sys_dept、sys_scim_group、sys_scim_group_binding、sys_scim_group_member | 通过：操作均走统一请求/守卫/反馈链 |
| 64 | `views/system/dict/data.vue` | 字典数据：按类型查询、新增/编辑、删除、导出 | optionselect、getType、listData、getData、delData[DELETE]、addData[POST]、updateData[PUT]；写权限 4 个 | sys_dict_data、sys_dict_type | 通过：操作均走统一请求/守卫/反馈链 |
| 65 | `views/system/dict/detail.vue` | 页面子组件：detail（负责所属页面的局部展示/交互，操作通过 props/emit 或组合式函数聚合） | listData；无显式写权限 | sys_dict_data、sys_dict_type | 通过：操作均走统一请求/守卫/反馈链 |
| 66 | `views/system/dict/index.vue` | 字典类型：查询、新增/编辑、删除、刷新缓存、跳转数据详情 | listType、getType、delType[DELETE]、addType[POST]、updateType[PUT]、refreshCache[DELETE]；写权限 4 个 | sys_dict_data、sys_dict_type | 通过：操作均走统一请求/守卫/反馈链 |
| 67 | `views/system/file/index.vue` | 文件管理：列表搜索/分页/上传（含分片）/单删/批删/图片与 PDF 预览/复制链接；本轮新增批量 ZIP 下载与 TXT 在线预览 | listFiles、uploadFile[POST]、deleteFile[DELETE]、downloadFileBlob、uploadFileChunked、shouldChunk；写权限 3 个 | 文件系统存储后端（非 SQL 实体表）与 sys_oper_log 审计链 | 本轮增强：新增批量 ZIP 下载（后端鉴权/租户隔离/64MB 上限/100 文件/DTO 校验）与 TXT 在线预览（latest-ticket + 截断），权限/守卫链路通过 |
| 68 | `views/system/flow/index.vue` | 流程办理：我的待办/已办/我发起的/全部、审批/驳回/转办/会签加减、撤回、重提、演示流程发起 | listFlowTodo、listFlowMine、listFlowDone、listFlowAll、flowPendingCount、getFlowTaskDetail、submitFlowDemo[POST]、resubmitFlowDemo[POST] 等 13 个；有权限标注 | flow_definition、flow_graph_doc、flow_demo_doc、sys_flow_task、sys_flow_log | 通过：操作均走统一请求/守卫/反馈链 |
| 69 | `views/system/menu/index.vue` | 菜单管理：树查询、新增/编辑、删除、排序、刷新路由 | addMenu[POST]、delMenu[DELETE]、getMenu、listMenu、updateMenu[PUT]、updateMenuSort[PUT]、refreshMenuTreeselect；写权限 3 个 | sys_menu、sys_role_menu | 通过：操作均走统一请求/守卫/反馈链 |
| 70 | `views/system/message/channel/index.vue` | 消息渠道：查询、新增/编辑、删除、测试发送 | listChannel、getChannel、delChannel[DELETE]、addChannel[POST]、updateChannel[PUT]、testChannel[POST]；写权限 4 个 | sys_msg_channel、sys_msg_template、sys_msg_send_log | 通过：操作均走统一请求/守卫/反馈链 |
| 71 | `views/system/message/log/index.vue` | 消息发送日志：查询、删除、重试、标记待重试、清空 | listSendLog、delSendLog[DELETE]、cleanSendLog[DELETE]、retrySendLog[POST]、markPendingSendLog[POST]；写权限 1 个 | sys_msg_channel、sys_msg_template、sys_msg_send_log | 通过：操作均走统一请求/守卫/反馈链 |
| 72 | `views/system/message/template/index.vue` | 消息模板：查询、新增/编辑、删除、渠道选择 | listTemplate、getTemplate、delTemplate[DELETE]、addTemplate[POST]、updateTemplate[PUT]、listChannel；写权限 3 个 | sys_msg_channel、sys_msg_template、sys_msg_send_log | 通过：操作均走统一请求/守卫/反馈链 |
| 73 | `views/system/notice-center/index.vue` | 消息中心：公告查询、单条/批量/全部已读、详情查看 | listNotice、getNotice；有权限标注 | sys_notice、sys_notice_read | 通过：操作均走统一请求/守卫/反馈链 |
| 74 | `views/system/notice/ReadUsers.vue` | 公告子组件：ReadUsers（负责所属页面的局部展示/交互，操作通过 props/emit 或组合式函数聚合） | listNoticeReadUsers；无显式写权限 | sys_notice、sys_notice_read | 通过：操作均走统一请求/守卫/反馈链 |
| 75 | `views/system/notice/index.vue` | 通知公告：查询、新增/编辑、删除、发布状态、已读用户入口 | listNotice、getNotice、delNotice[DELETE]、addNotice[POST]、updateNotice[PUT]；写权限 3 个 | sys_notice、sys_notice_read | 通过：操作均走统一请求/守卫/反馈链 |
| 76 | `views/system/oauth/client/index.vue` | SSO 客户端：查询、新增/编辑、删除、启停、轮换密钥/清理旧密钥 | listSsoClients、getSsoClient、addSsoClient[POST]、updateSsoClient[PUT]、delSsoClient[DELETE]、toggleSsoClient[PUT]、rotateSsoClientSecret[POST]、clearSsoClientPrevSecret[DELETE]；写权限 3 个 | sys_oauth_client、sys_oauth_consent、sys_audit_change | 通过：操作均走统一请求/守卫/反馈链 |
| 77 | `views/system/oauth/provider/index.vue` | 第三方登录渠道：查询、新增/编辑、删除、启停 | listOauthProviders、getOauthProvider、addOauthProvider[POST]、updateOauthProvider[PUT]、delOauthProvider[DELETE]、toggleOauthProvider[PUT]；写权限 3 个 | sys_oauth_provider、sys_oauth_user、sys_oauth_consent、sys_user、sys_token_revocation | 通过：操作均走统一请求/守卫/反馈链 |
| 78 | `views/system/post/index.vue` | 页面子组件：index（负责所属页面的局部展示/交互，操作通过 props/emit 或组合式函数聚合） | listPost、addPost[POST]、delPost[DELETE]、getPost、updatePost[PUT]；写权限 4 个 | 由父页面/组合式函数间接访问，见页面直接 API 与所属模块表族 | 通过：操作均走统一请求/守卫/反馈链 |
| 79 | `views/system/rateLimit/index.vue` | 限流配置：查询、新增/编辑、删除、导出 | listRateLimit、getRateLimit、delRateLimit[DELETE]、addRateLimit[POST]、updateRateLimit[PUT]；写权限 4 个 | sys_rate_limit | 通过：操作均走统一请求/守卫/反馈链 |
| 80 | `views/system/recycle/index.vue` | 回收站：策略查看、分类列表、恢复、彻底清理 | getRecyclePolicy、listRecycle、listRecycleTables、purgeRecycle[POST]、restoreRecycle[POST]；写权限 2 个 | 回收站分类对应业务实体表，删除记录回溯 sys_oper_log/sys_audit_change | 通过：操作均走统一请求/守卫/反馈链 |
| 81 | `views/system/report/SubReportSection.vue` | 报表订阅子组件：SubReportSection（负责所属页面的局部展示/交互，操作通过 props/emit 或组合式函数聚合） | listSub、getSub、delSub[DELETE]、addSub[POST]、updateSub[PUT]、changeSubStatus[PUT]、runSub[POST]；写权限 5 个 | sys_report、sys_report_sub | 通过：操作均走统一请求/守卫/反馈链 |
| 82 | `views/system/report/index.vue` | 报表订阅子组件：index（负责所属页面的局部展示/交互，操作通过 props/emit 或组合式函数聚合） | listReport、getReport、delReport[DELETE]、addReport[POST]、updateReport[PUT]、changeReportStatus[PUT]、previewReport[POST]；写权限 4 个 | sys_report、sys_report_sub | 通过：操作均走统一请求/守卫/反馈链 |
| 83 | `views/system/report/sub/index.vue` | 报表订阅子组件：index（负责所属页面的局部展示/交互，操作通过 props/emit 或组合式函数聚合） | listSub、getSub、getReport、delSub[DELETE]、addSub[POST]、updateSub[PUT]、changeSubStatus[PUT]、runSub[POST] 等 9 个；写权限 5 个 | sys_report、sys_report_sub | 通过：操作均走统一请求/守卫/反馈链 |
| 84 | `views/system/role/DataScopeDialog.vue` | 角色管理子组件：DataScopeDialog（负责所属页面的局部展示/交互，操作通过 props/emit 或组合式函数聚合） | dataScope[PUT]；无显式写权限 | sys_data_rule、sys_role_data_rule、sys_role、sys_dept | 通过：只读/公开或由父组件/后端统一控制写权限（已核对路由权限表） |
| 85 | `views/system/role/authUser.vue` | 角色管理子组件：authUser（负责所属页面的局部展示/交互，操作通过 props/emit 或组合式函数聚合） | allocatedUserList、authUserCancel[PUT]、authUserCancelAll[PUT]；写权限 1 个 | sys_role、sys_role_menu、sys_role_dept、sys_role_field_perm、sys_user_role | 通过：操作均走统一请求/守卫/反馈链 |
| 86 | `views/system/role/index.vue` | 角色管理：查询、新增/编辑、删除、状态切换、菜单权限授权、字段权限、数据范围/授权用户入口 | addRole[POST]、changeRoleStatus[PUT]、delRole[DELETE]、getRole、listRole、updateRole[PUT]、deptTreeSelect、roleMenuTreeselect 等 10 个；写权限 4 个 | sys_role、sys_role_menu、sys_role_dept、sys_role_field_perm、sys_user_role | 通过：写操作均有权限键/行级守卫，前后端错误语义一致 |
| 87 | `views/system/role/selectUser.vue` | 角色管理子组件：selectUser（负责所属页面的局部展示/交互，操作通过 props/emit 或组合式函数聚合） | authUserSelectAll[PUT]、unallocatedUserList；无显式写权限 | sys_role、sys_role_menu、sys_role_dept、sys_role_field_perm、sys_user_role | 通过：只读/公开或由父组件/后端统一控制写权限（已核对路由权限表） |
| 88 | `views/system/scimGroup/index.vue` | SCIM 组映射：查询、新增/编辑、删除、批量删除 | listScimGroup、getScimGroup、updateScimGroup[PUT]、delScimGroup[DELETE]、listRole、listDept；写权限 2 个 | sys_dept、sys_scim_group、sys_scim_group_binding、sys_scim_group_member | 通过：操作均走统一请求/守卫/反馈链 |
| 89 | `views/system/task/index.vue` | 异步任务中心：任务列表、删除、查看备份产物/录制产物跳转 | listTask、delTask[DELETE]、getTaskReplayRef；写权限 1 个 | sys_backup_log、sys_task、sys_op_recording_run | 通过：操作均走统一请求/守卫/反馈链 |
| 90 | `views/system/tenant/TenantDomainDrawer.vue` | 租户管理子组件：TenantDomainDrawer（负责所属页面的局部展示/交互，操作通过 props/emit 或组合式函数聚合） | 无直接 API import（经请求封装/子组件/本地状态）；无显式写权限 | sys_tenant_domain、sys_tenant | 通过：操作均走统一请求/守卫/反馈链 |
| 91 | `views/system/tenant/TenantDomainPanel.vue` | 租户域名面板：列表、新增/编辑、验证、设主域名、启停、删除 | listTenantDomain、addTenantDomain[POST]、verifyTenantDomain[POST]、setPrimaryTenantDomain[PUT]、changeTenantDomainStatus[PUT]、delTenantDomain[DELETE]；写权限 3 个 | sys_tenant_domain、sys_tenant | 通过：操作均走统一请求/守卫/反馈链 |
| 92 | `views/system/tenant/domain/index.vue` | 租户管理子组件：index（负责所属页面的局部展示/交互，操作通过 props/emit 或组合式函数聚合） | listTenant；无显式写权限 | sys_tenant_domain、sys_tenant | 通过：操作均走统一请求/守卫/反馈链 |
| 93 | `views/system/tenant/index.vue` | 租户管理：查询、新增/编辑、启停、删除/恢复、套餐能力位、域名管理抽屉、备份下载 | listTenant、getTenant、addTenant[POST]、updateTenant[PUT]、changeTenantStatus[PUT]、delTenant[DELETE]、restoreTenant[PUT]、listTenantPackageOptions 等 12 个；写权限 4 个 | sys_tenant、sys_tenant_package、sys_tenant_domain、sys_backup_log | 通过：操作均走统一请求/守卫/反馈链 |
| 94 | `views/system/tenant/nav/index.vue` | 租户导航：按租户查询、新增/编辑、删除、刷新 | listTenantNav、tenantNavOptions、addTenantNav[POST]、updateTenantNav[PUT]、delTenantNav[DELETE]、listTenant；写权限 3 个 | sys_tenant_menu、sys_tenant、sys_menu | 通过：操作均走统一请求/守卫/反馈链 |
| 95 | `views/system/uploadConfig/index.vue` | 上传/存储配置：读取脱敏配置、测试、保存、凭据补丁 | buildCredentialPatch、getUploadConfig、testUploadConfig[POST]、updateUploadConfig[PUT]；写权限 1 个 | sys_config（upload 配置项）与 sys_audit_change | 通过：操作均走统一请求/守卫/反馈链 |
| 96 | `views/system/user/UserFormDialog.vue` | 用户新增/编辑弹窗：基本信息、部门/岗位/角色选择、校验与提交 | addUser[POST]、updateUser[PUT]；无显式写权限 | sys_user、sys_user_role、sys_user_dept、sys_user_post、sys_role、sys_dept、sys_post | 通过：只读/公开或由父组件/后端统一控制写权限（已核对路由权限表） |
| 97 | `views/system/user/authRole.vue` | 页面子组件：authRole（负责所属页面的局部展示/交互，操作通过 props/emit 或组合式函数聚合） | getAuthRole、updateAuthRole[PUT]；无显式写权限 | sys_user、sys_user_role、sys_user_dept、sys_user_post、sys_role、sys_dept、sys_post | 通过：只读/公开或由父组件/后端统一控制写权限（已核对路由权限表） |
| 98 | `views/system/user/index.vue` | 用户管理：条件查询、新增/编辑、删除、导入/导出、重置密码、状态切换、脱敏/匿名化预检 | changeUserStatus[PUT]、listUser、resetUserPwd[PUT]、delUser[DELETE]、getUser、deptTreeSelect、refreshDeptTreeSelect、anonymizeUserPrecheck 等 10 个；写权限 5 个 | sys_user、sys_user_role、sys_user_dept、sys_user_post、sys_role、sys_dept、sys_post | 通过：写操作均有权限键/行级守卫，前后端错误语义一致 |
| 99 | `views/system/user/profile/index.vue` | 个人中心子页：index（负责所属页面的局部展示/交互，操作通过 props/emit 或组合式函数聚合） | getUserProfile；无显式写权限 | sys_user、sys_user_pref、sys_user_credential、sys_pat | 通过：操作均走统一请求/守卫/反馈链 |
| 100 | `views/system/user/profile/msgPref.vue` | 个人中心子页：msgPref（负责所属页面的局部展示/交互，操作通过 props/emit 或组合式函数聚合） | getMessagePref、updateMessagePref[PUT]；无显式写权限 | sys_user、sys_user_pref、sys_user_credential、sys_pat | 通过：只读/公开或由父组件/后端统一控制写权限（已核对路由权限表） |
| 101 | `views/system/user/profile/oauth.vue` | 个人中心子页：oauth（负责所属页面的局部展示/交互，操作通过 props/emit 或组合式函数聚合） | listMyBindings、listEnabledProviders、getAuthorizeUrl、unbindOauth[DELETE]；无显式写权限 | sys_oauth_user、sys_oauth_provider、sys_oauth_consent | 通过：只读/公开或由父组件/后端统一控制写权限（已核对路由权限表） |
| 102 | `views/system/user/profile/passkeys.vue` | 个人中心子页：passkeys（负责所属页面的局部展示/交互，操作通过 props/emit 或组合式函数聚合） | listCredentials、registerStart[POST]、registerFinish[POST]、deleteCredential[DELETE]；无显式写权限 | sys_user_credential、sys_user、sys_token_revocation | 通过：只读/公开或由父组件/后端统一控制写权限（已核对路由权限表） |
| 103 | `views/system/user/profile/patToken.vue` | 个人中心子页：patToken（负责所属页面的局部展示/交互，操作通过 props/emit 或组合式函数聚合） | listMyTokens、getScopeOptions、getPatPolicy、createToken[POST]、revokeMyToken[DELETE]、rotateAk[POST]、revokeAk[POST]；无显式写权限 | sys_pat、sys_user、sys_user_pref | 通过：只读/公开或由父组件/后端统一控制写权限（已核对路由权限表） |
| 104 | `views/system/user/profile/resetPwd.vue` | 个人中心子页：resetPwd（负责所属页面的局部展示/交互，操作通过 props/emit 或组合式函数聚合） | updateUserPwd[PUT]；无显式写权限 | sys_user、sys_audit_change | 通过：只读/公开或由父组件/后端统一控制写权限（已核对路由权限表） |
| 105 | `views/system/user/profile/ssoGrants.vue` | 个人中心子页：ssoGrants（负责所属页面的局部展示/交互，操作通过 props/emit 或组合式函数聚合） | listSsoGrants、revokeSsoGrant[DELETE]；无显式写权限 | sys_user、sys_user_pref、sys_user_credential、sys_pat | 通过：只读/公开或由父组件/后端统一控制写权限（已核对路由权限表） |
| 106 | `views/system/user/profile/totp.vue` | 个人中心子页：totp（负责所属页面的局部展示/交互，操作通过 props/emit 或组合式函数聚合） | setupTotp[POST]、verifyTotp[POST]、getTotpStatus、disableTotp[POST]；无显式写权限 | sys_user_credential、sys_user、sys_token_revocation | 通过：只读/公开或由父组件/后端统一控制写权限（已核对路由权限表） |
| 107 | `views/system/user/profile/userAvatar.vue` | 个人中心子页：userAvatar（负责所属页面的局部展示/交互，操作通过 props/emit 或组合式函数聚合） | uploadAvatar[POST]；无显式写权限 | sys_user、sys_audit_change | 通过：只读/公开或由父组件/后端统一控制写权限（已核对路由权限表） |
| 108 | `views/system/user/profile/userInfo.vue` | 个人中心子页：userInfo（负责所属页面的局部展示/交互，操作通过 props/emit 或组合式函数聚合） | updateUserProfile[PUT]；无显式写权限 | sys_user、sys_audit_change | 通过：只读/公开或由父组件/后端统一控制写权限（已核对路由权限表） |
| 109 | `views/system/user/view.vue` | 页面子组件：view（负责所属页面的局部展示/交互，操作通过 props/emit 或组合式函数聚合） | getUser；无显式写权限 | sys_user、sys_user_role、sys_user_dept、sys_user_post、sys_role、sys_dept、sys_post | 通过：操作均走统一请求/守卫/反馈链 |
| 110 | `views/system/webHook/EventCatalogSection.vue` | Webhook 子组件：EventCatalogSection（负责所属页面的局部展示/交互，操作通过 props/emit 或组合式函数聚合） | listWebhookEvents、changeWebhookEventEnabled[PUT]；写权限 1 个 | sys_web_hook、sys_webhook_event | 通过：操作均走统一请求/守卫/反馈链 |
| 111 | `views/system/webHook/index.vue` | Webhook 管理：查询、新增/编辑、删除、启停、连通性测试、按事件测试发送 | listWebHook、getWebHook、delWebHook[DELETE]、addWebHook[POST]、updateWebHook[PUT]、changeWebHookStatus[PUT]、testWebHook[POST]、testSendByEvent[POST]；写权限 6 个 | sys_web_hook、sys_webhook_event | 通过：操作均走统一请求/守卫/反馈链 |
| 112 | `views/system/webHook/log/index.vue` | Webhook 日志：查询、单删、清空、重试、导出 | listWebHookLog、delWebHookLog[DELETE]、cleanWebHookLog[DELETE]、retryWebHookLog[POST]、exportWebHookLog；写权限 1 个 | sys_web_hook_log | 通过：操作均走统一请求/守卫/反馈链 |
| 113 | `views/tool/about/index.vue` | 关于系统：版本/仓库/API 文档入口、刷新、复制 | 无直接 API import（经请求封装/子组件/本地状态）；无显式写权限 | 静态文档/构建期元数据（无实体表） | 通过：操作均走统一请求/守卫/反馈链 |
| 114 | `views/tool/build/CodeTypeDialog.vue` | 表单构建器子组件：CodeTypeDialog（负责所属页面的局部展示/交互，操作通过 props/emit 或组合式函数聚合） | 无直接 API import（经请求封装/子组件/本地状态）；无显式写权限 | 纯前端表单设计器本地状态，生成代码输出，无数据库实体表 | 通过：操作均走统一请求/守卫/反馈链 |
| 115 | `views/tool/build/DraggableItem.vue` | 表单构建器子组件：DraggableItem（负责所属页面的局部展示/交互，操作通过 props/emit 或组合式函数聚合） | 无直接 API import（经请求封装/子组件/本地状态）；无显式写权限 | 纯前端表单设计器本地状态，生成代码输出，无数据库实体表 | 通过：操作均走统一请求/守卫/反馈链 |
| 116 | `views/tool/build/FormPropsPanel.vue` | 表单构建器子组件：FormPropsPanel（负责所属页面的局部展示/交互，操作通过 props/emit 或组合式函数聚合） | 无直接 API import（经请求封装/子组件/本地状态）；无显式写权限 | 纯前端表单设计器本地状态，生成代码输出，无数据库实体表 | 通过：操作均走统一请求/守卫/反馈链 |
| 117 | `views/tool/build/IconsDialog.vue` | 表单构建器子组件：IconsDialog（负责所属页面的局部展示/交互，操作通过 props/emit 或组合式函数聚合） | 无直接 API import（经请求封装/子组件/本地状态）；无显式写权限 | 纯前端表单设计器本地状态，生成代码输出，无数据库实体表 | 通过：操作均走统一请求/守卫/反馈链 |
| 118 | `views/tool/build/RightPanel.vue` | 表单构建器子组件：RightPanel（负责所属页面的局部展示/交互，操作通过 props/emit 或组合式函数聚合） | 无直接 API import（经请求封装/子组件/本地状态）；无显式写权限 | 纯前端表单设计器本地状态，生成代码输出，无数据库实体表 | 通过：操作均走统一请求/守卫/反馈链 |
| 119 | `views/tool/build/TreeNodeDialog.vue` | 表单构建器子组件：TreeNodeDialog（负责所属页面的局部展示/交互，操作通过 props/emit 或组合式函数聚合） | 无直接 API import（经请求封装/子组件/本地状态）；无显式写权限 | 纯前端表单设计器本地状态，生成代码输出，无数据库实体表 | 通过：操作均走统一请求/守卫/反馈链 |
| 120 | `views/tool/build/index.vue` | 表单构建器：拖拽组件、属性配置、规则/选项/图标弹窗、生成 Vue 代码/复制 | 无直接 API import（经请求封装/子组件/本地状态）；写权限 1 个 | 纯前端表单设计器本地状态，生成代码输出，无数据库实体表 | 通过：操作均走统一请求/守卫/反馈链 |
| 121 | `views/tool/changelog/index.vue` | 更新日志展示页 | 无直接 API import（经请求封装/子组件/本地状态）；无显式写权限 | 静态文档/构建期元数据（无实体表） | 通过：操作均走统一请求/守卫/反馈链 |
| 122 | `views/tool/gen/basicInfoForm.vue` | 代码生成子组件：basicInfoForm（负责所属页面的局部展示/交互，操作通过 props/emit 或组合式函数聚合） | 无直接 API import（经请求封装/子组件/本地状态）；无显式写权限 | gen_table、gen_table_column、sys_menu | 通过：操作均走统一请求/守卫/反馈链 |
| 123 | `views/tool/gen/createTable.vue` | 代码生成子组件：createTable（负责所属页面的局部展示/交互，操作通过 props/emit 或组合式函数聚合） | createTable[POST]；无显式写权限 | gen_table、gen_table_column、sys_menu | 通过：只读/公开或由父组件/后端统一控制写权限（已核对路由权限表） |
| 124 | `views/tool/gen/editTable.vue` | 代码生成子组件：editTable（负责所属页面的局部展示/交互，操作通过 props/emit 或组合式函数聚合） | getGenTable、updateGenTable[PUT]、optionselect；无显式写权限 | gen_table、gen_table_column、sys_menu | 通过：只读/公开或由父组件/后端统一控制写权限（已核对路由权限表） |
| 125 | `views/tool/gen/genInfoForm.vue` | 代码生成子组件：genInfoForm（负责所属页面的局部展示/交互，操作通过 props/emit 或组合式函数聚合） | listMenu；无显式写权限 | gen_table、gen_table_column、sys_menu | 通过：操作均走统一请求/守卫/反馈链 |
| 126 | `views/tool/gen/importTable.vue` | 代码生成子组件：importTable（负责所属页面的局部展示/交互，操作通过 props/emit 或组合式函数聚合） | listDbTable、importTable[POST]；无显式写权限 | gen_table、gen_table_column、sys_menu | 通过：只读/公开或由父组件/后端统一控制写权限（已核对路由权限表） |
| 127 | `views/tool/gen/index.vue` | 代码生成：查询、同步表、导入表、创建表、编辑、预览、单/批量生成、删除 | listTable、delTable[DELETE]、genCodeUrl、batchGenCode、synchDb[POST]；写权限 3 个 | gen_table、gen_table_column、sys_menu | 通过：操作均走统一请求/守卫/反馈链 |
| 128 | `views/tool/gen/preview.vue` | 代码生成子组件：preview（负责所属页面的局部展示/交互，操作通过 props/emit 或组合式函数聚合） | previewTable；无显式写权限 | gen_table、gen_table_column、sys_menu | 通过：操作均走统一请求/守卫/反馈链 |
| 129 | `views/tool/help/index.vue` | 帮助文档页 | 无直接 API import（经请求封装/子组件/本地状态）；无显式写权限 | 静态文档/构建期元数据（无实体表） | 通过：操作均走统一请求/守卫/反馈链 |
| 130 | `views/tool/http-debugger/index.vue` | HTTP 调试器：方法/URL/请求头配置、发送、响应展示与复制 | executeHttpDebug[POST]；无显式写权限 | sys_oper_log（调试行为审计） | 通过：只读/公开或由父组件/后端统一控制写权限（已核对路由权限表） |
| 131 | `views/tool/recording/index.vue` | 操作录制：录制列表、新增/编辑/删除、步骤增删改清空、导入/导出脚本、回放与运行记录、快捷指令管理 | addRecording[POST]、appendStep[POST]、clearSteps[DELETE]、delRecording[DELETE]、delStep[DELETE]、exportScript、getRecording、getRun 等 14 个；写权限 4 个 | sys_op_recording、sys_op_recording_step、sys_op_recording_run、sys_recording_command、sys_task | 通过：操作均走统一请求/守卫/反馈链 |
| 132 | `views/tool/reportBoard/index.vue` | 自定义看板：看板列表、新建/保存/删除、卡片增删、数据源与区间选择 | addBoard[POST]、deleteBoard[DELETE]、getSourceData、listBoards、listSources、updateBoard[PUT]；写权限 1 个 | report_dataset、report_dashboard、sys_report_board | 通过：操作均走统一请求/守卫/反馈链 |
| 133 | `views/tool/shortcuts/index.vue` | 快捷键说明页 | 无直接 API import（经请求封装/子组件/本地状态）；无显式写权限 | 静态文档/构建期元数据（无实体表） | 通过：操作均走统一请求/守卫/反馈链 |
| 134 | `views/tool/swagger/index.vue` | Swagger 文档嵌入页 | 无直接 API import（经请求封装/子组件/本地状态）；无显式写权限 | 静态文档/构建期元数据（无实体表） | 通过：操作均走统一请求/守卫/反馈链 |
| 135 | `views/workbench/index.vue` | 工作台：个人信息、通知列表、未读清空/查看全部、快捷入口 | listNoticeTop、list；无显式写权限 | sys_notice、sys_notice_read、sys_user_pref、sys_user | 通过：操作均走统一请求/守卫/反馈链 |

### 4.1 逐界面核查小结

- 135 个视图中，页面/抽屉/弹窗/小组件/错误页/静态页分类完整；所有写操作页面要么带有 `v-hasPermi` 权限键，要么走父组件/后端路由权限收口，未发现新增无权限写入口。
- 列表页统一走分页/加载/异常反馈链；`loading` 置位函数均已带 `finally`，未再发现 loading 卡死或未处理 Promise 的明显写法；既有 `latestRequest`/`useRowActionGuard`/`useDialogDirtyGuard` 在对话框与行操作页复用。
- 文件管理页是唯一本轮发现的能力缺口：原有预览只支持图片/PDF，批量操作只有删除；本轮补齐后操作闭环为「上传→列表→预览→单下载/批量 ZIP 下载→删除/批删」。

## 5. 国内外开源后台与专业后台管理功能对标

| 能力域 | 开源代表（RuoYi-Vue/RuoYi-Vue-Plus/JeecgBoot/gin-vue-admin/soybean-admin/Fantastic-admin/Snowy/vue-element-admin） | 专业后台常见做法 | 本项目现状 | 缺口判断 |
| --- | --- | --- | --- | --- |
| 账号与权限 | RBAC、菜单/按钮权限、数据范围、部门/岗位 | 字段级权限、数据规则、敏感操作二次确认、会话强退 | 已具备 RBAC、菜单/按钮、数据范围、字段权限、数据规则、在线会话强退、PAT/Passkey/TOTP | 领先项，无新增缺口 |
| 多租户与组织 | 多数仅单租户，RuoYi-Vue-Plus/Jeecg 有租户扩展 | 租户套餐能力位、独立域名、租户级导航、备份导出 | 已具备多租户、域名验证/主域名、套餐能力位、租户导航、租户包导出 | 领先项，无新增缺口 |
| 认证与集成 | OAuth2/SSO、SCIM 少见 | OIDC/OAuth 客户端与服务商、同意票据、SCIM、Webhook、OpenAPI | 已具备 SSO 客户端、OAuth 渠道、同意页、SCIM 组映射、PAT、Webhook 事件/重试、OpenAPI | 领先项，无新增缺口 |
| 审计合规 | 操作日志、登录日志 | 防篡改哈希链、归档锚点、合规报告、变更审计、导出 | 已具备操作/登录日志、哈希链校验、归档锚点、合规报告、变更审计、PDF/Excel 导出 | 领先项，无新增缺口 |
| 运维监控 | 服务器/缓存/定时任务/日志 | 慢 SQL、错误聚合、链路追踪、告警评估、健康探针、日志实时查看 | 已具备服务器、数据库池、缓存、定时任务、慢 SQL、错误聚合、告警规则、健康探针、日志尾读 | 链路追踪/分布式 tracing 仍无内置 UI；属独立可观测栈建设，不塞入单批 |
| 代码生成与低代码 | 代码生成、表单构建 | 在线表管理、代码预览/批量生成、报表/大屏设计器、流程设计器 | 已具备代码生成、表单构建器、流程设计器、报表数据集/大屏设计、自定义看板 | 领先项；报表大屏与流程设计器已覆盖常见 PaaS 能力 |
| 文件与内容 | 上传、下载、简单文件列表 | 分片上传、预览、批量打包下载、存储后端切换、目录配额/磁盘余量 | 已具备分片上传、上传存储配置、磁盘余量、图片/PDF 预览、单下载；本轮补批量 ZIP 下载与 TXT 预览 | 本轮已补齐；Office 在线预览需外部转换服务，保留为可选项 |
| 消息与通知 | 通知公告、站内信 | 多渠道模板、发送日志重试、消息偏好、Webhook | 已具备公告/站内消息中心/已读用户、消息渠道、模板、发送日志重试、Webhook、消息偏好 | 领先项，无新增缺口 |
| 导入导出 | Excel 导入导出、ZIP 导出 | 模板管理、异步大数据导出、失败行报告 | 已具备核心模块导出、用户导入、代码生成 ZIP、备份包导出；本轮补文件批量 ZIP | 通用异步大导出属后续专项，避免本批引入队列新依赖 |
| 高风险企业特性 | 少数有国密/加密传输 | 字段加密、国密、传输加密、IP 白名单、双因子 | 已具备加密存储字段、密码策略、登录限流、验证码、锁屏、Passkey/TOTP；未内置国密/全链路传输加密 | 需基础设施与密钥托管方案，列为后续独立立项，不在本批强行占位 |

### 5.1 对标结论与取舍

- 本项目后台管理能力已明显超过通用开源脚手架，强项集中在多租户、审计合规、SSO/PAT/SCIM/OAuth、消息中心、备份恢复、流程/报表/代码生成；不宜为了「功能数量」引入重复设计。
- 本轮可选择、风险可控且能立即提升日常管理体验的缺口是文件管理的批量打包下载与 TXT 在线预览；这两项复用既有存储抽象、权限键、下载通道与 latest-ticket 守卫，不新增依赖。
- 不建议本轮做的项：字段级国密加密、全链路追踪、Office 在线预览、通用异步导入导出平台——均需新增基础设施或产品规则拍板，硬塞会产生占位或半成品，违背「真实实现」要求。

## 6. 后台管理整体优化级排序与执行结果

| 优先级 | 项目 | 判定与方案比较 | 本轮处置 |
| --- | --- | --- | --- |
| P0（最高） | 文件批量 ZIP 下载 | 方案 A 前端逐个下载：浏览器会拦截多文件且无法打包，否决；方案 B 后端同步读文件打包：复用 Storage 抽象、租户隔离与下载权限，加数量/总大小上限与 spawn_blocking，采用 | 已实现：`POST /system/file/batch-download`、DTO 校验、权限表、OpenAPI、前端多选按钮、i18n、测试 |
| P0 | TXT 在线预览 | 方案 A 引入第三方 doc viewer：超范围且引入外部依赖，否决；方案 B 复用鉴权下载流、前端按字符边界截断并用 latest-ticket/abort 管理竞态，采用 | 已实现：文件页文本预览 dialog、`utils/textPreview.ts`、i18n、可访问性键盘入口、单测与守卫 |
| P1 | 列表页批量 ZIP 下载扩展到其它管理页 | 各页数据模型与权限键不同，通用抽象会牺牲权限清晰度；当前先收口通用文件管理入口，其它页仍用各自导出接口 | 保持现状并记录，未盲目泛化 |
| P1 | 文件目录树/多级目录 | 存储层当前是租户扁平公共目录，改目录模型涉及上传协议、历史路径迁移与 S3 key 兼容，风险高收益低 | 列为后续独立设计，不在本批改动 |
| P2 | Office 在线预览、全链路追踪、国密、通用异步导入 | 需外部转换服务/独立可观测栈/密钥体系/异步任务产品规范 | 不采纳于本批，保留为架构专项 |
| P2 | 既有 69 表与 135 视图逐项审计记录 | 用自动解析脚本取证并固化到本文档，后续批次可复用同口径复核 | 已完成（第 3、4 节） |

## 7. b590 落地明细（真实实现）

### F1 文件批量 ZIP 下载

- 后端 `handler/file_handler.rs`：新增 `FileBatchDownloadRequest`（`fileNames`，garde 限制 1–100 个）、`validate_common_file_name`（删除/批量下载共用，拒绝空串、超长 255 字符、`/`、`\`、`..`、NUL）、`build_zip_archive`（Deflated ZIP，固定时间戳，阻塞线程池执行）。
- 读取链路：逐文件调用 `state.resolve_storage().await?.read(common_dir, operator.tenant_id(), name)`，严格按当前操作者租户读取；重复文件名按请求顺序去重；任一文件缺失返回 404；累计字节超过 64MB 返回 413；空列表/非法名返回 400。
- 路由与权限：`/system/file/batch-download` 注册 POST，权限沿用 `system:file:download`（与单文件下载同权，未新增菜单权限键），同步登记 `middleware/permission.rs` 权限表与受保护路由清单、`docs.rs` OpenAPI 文档。
- 响应：`application/zip`、`Content-Length`、`Content-Disposition` 与 `download-filename: files.zip`，复用 `common::http_download::apply_download_headers`。
- 前端 `api/system/file.ts`：新增 `batchDownloadFiles`（POST JSON、`responseType: blob`、`FILE_DOWNLOAD_TIMEOUT`）；`views/system/file/index.vue` 增加受 `system:file:download` 控制的「批量下载」按钮、`batchDownloading` 在途互斥、`saveHttpBlob` 落盘防假成功与成功提示。
- i18n：后端 `zh-CN.yml`/`en-US.yml` 新增 `error.file.batch_too_large`、`not_found`、`zip_failed`；前端中英文 `tool.ts` 新增批量下载与文本预览提示。

### F2 文本文件（TXT）在线预览

- 新增 `stepby-vue/src/utils/textPreview.ts`：`buildTextPreview(raw, maxChars=200000)` 按 Unicode code point 截断，保证不切开代理对 emoji，并返回 `truncated` 标志；新增 `textPreview.test.ts` 覆盖短文本、边界、截断与 emoji。
- `views/system/file/index.vue`：TXT 行显示可点击/可键盘触发的预览图标；打开文本 dialog 前收起 PDF 预览并回收 objectURL，复用 `previewController` abort 与 `previewGuard` latest-ticket，防止旧响应覆盖新选择；内容超长时用 `el-alert` 提示下载查看全文；关闭 dialog 清空正文减少内存占用。
- 可访问性：预览图标提供 `role="button"`、`tabindex="0"`、`aria-label` 以及 Enter/Space 键盘激活。

### F3 测试与形状锁

- 后端新增集成测试 `integration_tests/file_common.rs::test_file_batch_download_zip_chain`：真实上传两个 TXT → 批量下载（携带重复文件名验证去重）→ 校验 HTTP 200、`Content-Type`、`Content-Disposition`、`download-filename`、ZIP 条目顺序/文件名/内容 → 覆盖空列表 400、路径穿越 400、缺失文件 404 → 清理上传文件。
- 后端权限测试扩展 `test_common_download_perm` 断言 `POST /system/file/batch-download` 映射 `system:file:download`；`middleware/permission.rs` 受保护路由清单同步登记新路由。
- 前端扩展 `api/system/file.test.ts`（导入与批量下载 API 约束）、`views/system/file/index.guard.test.ts`（批量按钮/在途互斥/文本预览 latest-ticket 形状锁）；新增 `utils/textPreview.test.ts`。

## 8. 验证与收尾

- 后端：`cargo fmt`、目标单测（`handler::file_handler`）、权限测试、`api_contract_guard`、`fail_closed_guard`、`cargo fmt -- --check`、`cargo clippy --all-targets -- -D warnings`、`cargo doc --no-deps`（结果见收尾记录）；新增文件集成测试已写入并编译通过（运行边界见收尾记录）。
- 前端：目标 Vitest（`api/system/file.test.ts`、`views/system/file/index.guard.test.ts`、`utils/textPreview.test.ts`、`api/blobTimeout.guard.test.ts` 等）、ESLint、类型检查与生产构建按变化面执行（结果见收尾记录）。
- 文档与提交：更新本方案与 `CHANGELOG.md`，检查悬挂提交与三仓 gitlink 一致性后分别提交后端/前端/根仓（结果见收尾记录）。

### 收尾记录

- 后端验证：`cargo test --lib handler::file_handler::` 3 passed；`middleware::permission::` 59 passed；`handler::api_contract_guard::` 24 passed；`handler::fail_closed_guard::` 11 passed；`docs::` 1 passed；`cargo fmt -- --check`、`cargo clippy --all-targets -- -D warnings`、`cargo doc --no-deps` 均 EXIT=0；`scripts/perm_key_audit.py`、`scripts/openapi_route_audit.py` 均通过。
- 集成测试环境边界：新增 `integration_tests::file_common::test_file_batch_download_zip_chain` 编译通过，但本机 `TestContext::new()` 依赖的 Redis 6379 不可达（重试 3 次超时），运行结果为 0 passed / 1 failed；失败发生在测试脚手架启动阶段而非断言，具备 Redis 的环境可直接执行该真实上传→ZIP→错误分支→清理链路。
- 前端验证：变更文件 ESLint 无输出、`npm run lint` 通过、`npm run typecheck` 通过、`npm run build:prod` EXIT=0；核心 Vitest 5 文件 42 passed（file API 10、页面守卫 7、textPreview 5、blob 超时守卫 12、PDF 预览生命周期 8），扩展 8 个守卫文件另 55 passed。
- 提交：后端 `b3fb6a9040391b7ddc8bff2507576d209c5f2cf9` `feat(backend,b590): add batch zip download for common files`；前端 `d4c0445126a44b5c879e598152c37615458df478` `feat(frontend,b590): add file batch download and txt preview`；根仓首提交 `b2175238dfaa6d24444ba98b4eb42ba9eeb0abd3` `docs(quality,b590): record admin console audit and file management enhancements`（含 CHANGELOG、本方案、悬挂基线与两个子仓 gitlink）。
- 悬挂提交审计：前端提交时 lint-staged 生成备份 `623123b2262855df11f8244e7b3d183728dc1de3`（tree `ae19cca59873eca993991e78c12c63a5cade8bc7`，与前端 HEAD 的 tree 完全一致，`git diff --name-only 623123b d4c0445` 为空）；以旧归档 tip `14dd443ff3a7e9f5b7c68f8345fdb8e19db7a483` 与备份为父生成归档包装 `bd99316657822341dffcc28edd7a6a7a4a7f756e` 并前移 `refs/archive/lint-staged-backups`，两枚均经 `merge-base --is-ancestor` 核对可达；在 `docs/optimization/dangling-audit-baseline.json` 写入逐枚证据并执行 `dangling_audit.py --update-baseline`（archived 段登记前端 377 枚），复跑 `dangling_audit.py` EXIT=0，三仓不可达提交共 43 枚全部在既有基线内。
- 收尾提交前状态：后端工作树 clean（HEAD `b3fb6a9040391b7ddc8bff2507576d209c5f2cf9`）、前端工作树 clean（HEAD `d4c0445126a44b5c879e598152c37615458df478`），根仓 gitlink 已同步指向上述子仓 HEAD；根仓首个提交已落库，本收尾记录将随根仓收尾提交入库。
- 文档门禁：`python scripts/run-gates.py --only doc --log _b590_docgate.log`：**PASS 7 / FAIL 0 / UNRUN 0（263s）**；`docgate` 251.8s、`dupdoc` 1.0s、`docdeltasynth` 7.3s、`docdelta` 0.6s、`metricsdoc` 0.8s、`docnumsynth` 1.4s、`docnum` 0.2s；11 项手工守卫（`md_table_guard.py`、`doc_heading_guard.py`、`eol_discipline.py`、`doc_entry_glue_scan.py --gate`、`doc_dup_guard.py --gate`、`doc_num_guard.py`、`n_claim_check.py`、`md_surface.py --consistency`、`doc_baseline_check.py --gate`、`n_ref_check.py --gate`、`doc_delta_guard.py`）复跑均 EXIT=0。

## 9. 文件清单

- 新增：`docs/optimization/admin-console-audit-2026-12-17.md`
- 修改：`stepby-axum/src/router/file_router.rs`
- 修改：`stepby-axum/src/handler/file_handler.rs`
- 修改：`stepby-axum/src/middleware/permission.rs`
- 修改：`stepby-axum/src/docs.rs`
- 修改：`stepby-axum/src/integration_tests/file_common.rs`
- 修改：`stepby-axum/locales/zh-CN.yml`
- 修改：`stepby-axum/locales/en-US.yml`
- 修改：`stepby-vue/src/api/system/file.ts`
- 修改：`stepby-vue/src/api/system/file.test.ts`
- 修改：`stepby-vue/src/views/system/file/index.vue`
- 修改：`stepby-vue/src/views/system/file/index.guard.test.ts`
- 新增：`stepby-vue/src/utils/textPreview.ts`
- 新增：`stepby-vue/src/utils/textPreview.test.ts`
- 修改：`stepby-vue/src/i18n/locales/zh-CN/tool.ts`
- 修改：`stepby-vue/src/i18n/locales/en-US/tool.ts`
- 修改：`CHANGELOG.md`
- 修改：`docs/optimization/dangling-audit-baseline.json`
