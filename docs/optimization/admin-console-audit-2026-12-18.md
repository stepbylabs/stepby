# Stepby 后台管理全链路核查优化方案（2026-12-18）

- 日期：2026-12-18
- 起点：根 `488e0889f1481f6c9905441ca3a3116b29bb0f6b` / 后端 `b3fb6a9040391b7ddc8bff2507576d209c5f2cf9` / 前端 `d4c0445126a44b5c879e598152c37615458df478`（三仓 clean，b590 终态）
- 性质：新一轮全量核查后形成的「核查优化方案」与 b591 落地台账；覆盖未完成项判定、69 张实体表→前端逐表记录、135 个前端视图→实体表逐界面记录、开源/专业后台对标、后台功能整体分析、优化级排序、本轮真实实现及验证收尾

## 1. 结论摘要与未完成项判定

- 盘面：后端实体模块 69 个（`stepby-axum/src/entity/*.rs`，排除 `mod.rs`/`prelude.rs`），前端视图 135 个 `.vue`（`stepby-vue/src/views/**`），本地库 `sys_menu` 页面型菜单正常；起点三仓 clean，无未提交改动、无悬挂提交增量。
- 未完成项：复核 b590 交付台账、`docs/optimization/quality-batch-589-2026-12-17.md`、`docs/optimization/ui-audit-2026-10-10.md` 与 `AGENTS.md` 工程基线；b590 的批量 ZIP 下载、TXT 预览、文档门禁、悬挂归档均已真实收口，无遗留挂账修复项。既有 `sys_tenant_migration_map`、`sys_shared_lock` 双轨、`sys_role.custom_sql` 不做 UI 等均属设计取舍，与代码一致。
- 新发现：文件管理主链存在两处「列表能力口子」——① 后端文件列表只按修改时间倒序，完全没有接入 `common::sort` 的 `orderByColumn/isAsc` 白名单约定，前端三列表头不可排序；② 模块注释与 `FileQueryParams` 反复声称支持“时间范围筛选”，但 `FileListQuery` 没有 beginTime/endTime 字段，前端也无日期选择器，用户只能按文件名/扩展名查找。
- 方案比较与选择：文件表在存储后端（local/S3）而非 SQL 表，前端本地排序无法处理筛选后的 total 与分页（且会绕过 `truncated` 语义），否决；新增 SQL 索引表成本高、易与真实存储漂移，否决；**在现有 `list` 链路接入后端白名单排序 + 复用 `parse_query_range` 做修改时间区间筛选**，并复用前端 `useCrudTable.supportsSort` / `useSortArrow` / `addDateRange` 统一契约，采用。
- 结论：**b591 已真实补齐文件列表「表头排序 + 修改时间筛选」**，同步覆盖接口类型、i18n、重置/分页/URL 同步与守卫测试；其余能力按第 6 节优先级处理，不把需要外部服务或产品拍板的事项伪装成本轮完成。

## 2. 取证口径

- 实体表：从 `src/entity/*.rs` 解析 `table_name` 与 `Model` 字段，统计各表层在 `common/handler/middleware/repository/router/scheduler/service/initialize/audit/storage` 中的直接引用文件数；DTO 经服务中转导致的 handler 直接引用少不等同于缺接口，已在逐表结论中注明。
- 前端界面：从 `stepby-vue/src/views/**/*.vue` 读取直接 API import、权限键、`el-table`/`el-dialog`/`el-form` 使用与按钮；纯子组件没有独立 API import 时标注其父页面/聚合方式。
- 接口对账：核对 `src/router/*.rs` 端点、`src/middleware/permission.rs` 权限表与前端 `src/api/**` url/method；`view_reachability_scan.py`、`perm_key_audit.py`、`openapi_route_audit.py` 先跑通再进入本次改动。
- 旧审计文档仅作线索，所有结论以 2026-12-18 当前代码与自动解析结果为准；`docs/optimization/admin-console-audit-2026-12-17.md` 为上一轮基线，本轮不重复交付该文件。

## 3. 实体表 → 后端 → 前端逐表核查记录（69 张表）

| 实体表 | 实体文件与字段 | 后端直接引用分布 | 前端入口与对应界面 | 核查结论 |
| --- | --- | --- | --- | --- |
| `flow_definition` | `src/entity/flow_definition.rs`（14 字段） | common4 / handler3 / initialize3 / middleware1 / router2 / service4 | 流程设计器 views/flow/designer/index.vue；流程办理 views/system/flow/index.vue | 结论：实体→仓储/服务→路由/中间件→前端入口逐层可达；字段校验、租户隔离与写并发沿用既有批次守卫，2026-12-18 复核未发现新缺口 |
| `flow_demo_doc` | `src/entity/flow_demo_doc.rs`（19 字段） | common2 / handler1 / initialize5 / repository2 / service1 | 流程审批演示单 views/system/flow/index.vue | 结论：演示审批单仅测试/演练链路消费，不影响生产流程定义；2026-12-18 复核通过 |
| `flow_graph_doc` | `src/entity/flow_graph_doc.rs`（17 字段） | common2 / handler1 / initialize3 / service2 | 流程设计器画布提交 views/flow/designer/index.vue | 结论：画布文档与流程定义同生命周期，设计器提交走校验/原子写；2026-12-18 复核通过 |
| `gen_table` | `src/entity/gen_table.rs`（21 字段） | common6 / handler5 / initialize3 / repository3 / service5 | 代码生成列表/编辑/导入/预览 views/tool/gen/* | 结论：实体→仓储/服务→路由/中间件→前端入口逐层可达；字段校验、租户隔离与写并发沿用既有批次守卫，2026-12-18 复核未发现新缺口 |
| `gen_table_column` | `src/entity/gen_table_column.rs`（22 字段） | common3 / initialize3 / repository1 / service1 | 代码生成列编辑 views/tool/gen/editTable.vue、preview.vue | 结论：实体→仓储/服务→路由/中间件→前端入口逐层可达；字段校验、租户隔离与写并发沿用既有批次守卫，2026-12-18 复核未发现新缺口 |
| `report_dashboard` | `src/entity/report_dashboard.rs`（13 字段） | common3 / initialize3 / service2 | 报表大屏列表/设计器/查看 views/report/designer、view | 结论：后端由 report_dataset_handler 的 dashboard_* 入口承载，实体直接引用少属分层中转；数据隔离与 SQL 安全由 report 批次覆盖，2026-12-18 复核通过 |
| `report_dataset` | `src/entity/report_dataset.rs`（14 字段） | common10 / handler4 / initialize3 / middleware1 / router2 / service6 | 数据集管理/预览 views/report/dataset/index.vue、ChartCard.vue | 结论：实体→仓储/服务→路由/中间件→前端入口逐层可达；字段校验、租户隔离与写并发沿用既有批次守卫，2026-12-18 复核未发现新缺口 |
| `sys_alert_rule` | `src/entity/sys_alert_rule.rs`（12 字段） | common2 / handler1 / initialize4 / repository2 / router1 / service2 | 告警规则管理 views/monitor/alert/index.vue、audit-dashboard | 结论：实体→仓储/服务→路由/中间件→前端入口逐层可达；字段校验、租户隔离与写并发沿用既有批次守卫，2026-12-18 复核未发现新缺口 |
| `sys_audit_change` | `src/entity/sys_audit_change.rs`（11 字段） | audit1 / common6 / handler1 / initialize4 / middleware1 / repository3 / scheduler1 / service38 | 审计变更视图 views/system/auditChange/index.vue | 结论：审计变更由全局中间件/审计服务自动写入，前端只读检索/导出；无越权直写入口，2026-12-18 复核通过 |
| `sys_backup_log` | `src/entity/sys_backup_log.rs`（10 字段） | common4 / handler1 / initialize1 / repository2 / service1 | 备份记录 views/system/backup/index.vue、任务中心 views/system/task/index.vue | 结论：实体→仓储/服务→路由/中间件→前端入口逐层可达；字段校验、租户隔离与写并发沿用既有批次守卫，2026-12-18 复核未发现新缺口 |
| `sys_config` | `src/entity/sys_config.rs`（14 字段） | common12 / handler8 / initialize7 / middleware2 / repository3 / router2 / scheduler1 / service10 | 参数设置 views/system/config/index.vue、登录/用户页读取配置键 | 结论：实体→仓储/服务→路由/中间件→前端入口逐层可达；字段校验、租户隔离与写并发沿用既有批次守卫，2026-12-18 复核未发现新缺口 |
| `sys_data_rule` | `src/entity/sys_data_rule.rs`（15 字段） | common2 / initialize2 / service2 | 数据规则管理 views/system/dataRule/index.vue（页内直接 request） | 结论：前端页内 request 直连 /system/dataRule/*，不走 api/system/* 模块；权限键与后端一致，2026-12-18 复核通过（列为仅直接引用计数偏低并非缺口） |
| `sys_dept` | `src/entity/sys_dept.rs`（16 字段） | common7 / handler9 / initialize5 / middleware1 / repository4 / router2 / service11 | 部门管理 views/system/dept/index.vue；用户/角色/SCIM 组树选择 | 结论：实体→仓储/服务→路由/中间件→前端入口逐层可达；字段校验、租户隔离与写并发沿用既有批次守卫，2026-12-18 复核未发现新缺口 |
| `sys_dict_data` | `src/entity/sys_dict_data.rs`（17 字段） | common7 / handler1 / initialize4 / repository2 / service3 | 字典数据 views/system/dict/data.vue、detail.vue；全局字典指令 | 结论：实体→仓储/服务→路由/中间件→前端入口逐层可达；字段校验、租户隔离与写并发沿用既有批次守卫，2026-12-18 复核未发现新缺口 |
| `sys_dict_type` | `src/entity/sys_dict_type.rs`（11 字段） | common5 / handler1 / initialize3 / repository2 / service3 | 字典类型 views/system/dict/index.vue、detail.vue | 结论：实体→仓储/服务→路由/中间件→前端入口逐层可达；字段校验、租户隔离与写并发沿用既有批次守卫，2026-12-18 复核未发现新缺口 |
| `sys_flow_log` | `src/entity/sys_flow_log.rs`（17 字段） | common2 / initialize3 / repository2 / service2 | 流程审批动作/转办/会签记录 views/system/flow/index.vue | 结论：实体→仓储/服务→路由/中间件→前端入口逐层可达；字段校验、租户隔离与写并发沿用既有批次守卫，2026-12-18 复核未发现新缺口 |
| `sys_flow_task` | `src/entity/sys_flow_task.rs`（25 字段） | common4 / handler1 / initialize4 / repository2 / service1 | 待办/已办/我的/全部流程 views/system/flow/index.vue；首页待办小组件 | 结论：实体→仓储/服务→路由/中间件→前端入口逐层可达；字段校验、租户隔离与写并发沿用既有批次守卫，2026-12-18 复核未发现新缺口 |
| `sys_frontend_error` | `src/entity/sys_frontend_error.rs`（15 字段） | common5 / handler4 / initialize3 / middleware1 / repository2 / router2 / scheduler1 / service4 | 前端错误列表/详情 views/monitor/frontendError/* | 结论：实体→仓储/服务→路由/中间件→前端入口逐层可达；字段校验、租户隔离与写并发沿用既有批次守卫，2026-12-18 复核未发现新缺口 |
| `sys_job` | `src/entity/sys_job.rs`（15 字段） | common11 / handler4 / initialize4 / middleware1 / repository5 / router2 / scheduler3 / service8 | 定时任务 views/monitor/job/index.vue、detail.vue、JobStatsPanel.vue | 结论：实体→仓储/服务→路由/中间件→前端入口逐层可达；字段校验、租户隔离与写并发沿用既有批次守卫，2026-12-18 复核未发现新缺口 |
| `sys_job_log` | `src/entity/sys_job_log.rs`（10 字段） | common5 / handler3 / initialize4 / middleware1 / repository3 / router1 / scheduler1 / service3 | 任务日志 views/monitor/job/log.vue、JobStatsPanel.vue | 结论：实体→仓储/服务→路由/中间件→前端入口逐层可达；字段校验、租户隔离与写并发沿用既有批次守卫，2026-12-18 复核未发现新缺口 |
| `sys_log_archive_anchor` | `src/entity/sys_log_archive_anchor.rs`（8 字段） | common2 / handler1 / initialize1 / service2 | 审计日志归档校验 views/monitor/operlog/index.vue | 结论：归档锚点由日志归档任务生成、审计页校验消费；只读链路，2026-12-18 复核通过 |
| `sys_logininfor` | `src/entity/sys_logininfor.rs`（11 字段） | common6 / handler5 / initialize4 / middleware1 / repository2 / router2 / scheduler1 / service11 | 登录日志/我的登录 views/monitor/logininfor/index.vue、MyLoginPanel.vue | 结论：实体→仓储/服务→路由/中间件→前端入口逐层可达；字段校验、租户隔离与写并发沿用既有批次守卫，2026-12-18 复核未发现新缺口 |
| `sys_menu` | `src/entity/sys_menu.rs`（23 字段） | common8 / handler7 / initialize7 / middleware2 / repository2 / router2 / service12 | 菜单管理 views/system/menu/index.vue；路由/权限树全局消费 | 结论：实体→仓储/服务→路由/中间件→前端入口逐层可达；字段校验、租户隔离与写并发沿用既有批次守卫，2026-12-18 复核未发现新缺口 |
| `sys_msg_channel` | `src/entity/sys_msg_channel.rs`（13 字段） | common4 / initialize4 / repository3 / service4 | 消息渠道 views/system/message/channel/index.vue；模板页渠道下拉 | 结论：实体不经 handler 直接引用而由 msg_service 中转；渠道密钥脱敏与写并发由既有批次覆盖，2026-12-18 复核通过 |
| `sys_msg_send_log` | `src/entity/sys_msg_send_log.rs`（15 字段） | common3 / handler1 / initialize4 / repository2 / scheduler1 / service5 | 消息发送日志 views/system/message/log/index.vue | 结论：实体→仓储/服务→路由/中间件→前端入口逐层可达；字段校验、租户隔离与写并发沿用既有批次守卫，2026-12-18 复核未发现新缺口 |
| `sys_msg_template` | `src/entity/sys_msg_template.rs`（15 字段） | common4 / handler1 / initialize5 / repository3 / service6 | 消息模板 views/system/message/template/index.vue；告警页模板下拉 | 结论：模板写并发/快照 CAS 已由 b577 覆盖；模板页与告警页双入口共用同一服务，2026-12-18 复核通过 |
| `sys_notice` | `src/entity/sys_notice.rs`（11 字段） | common8 / handler6 / initialize2 / middleware1 / repository5 / router2 / scheduler1 / service7 | 通知公告 views/system/notice/index.vue；消息中心/工作台 | 结论：实体→仓储/服务→路由/中间件→前端入口逐层可达；字段校验、租户隔离与写并发沿用既有批次守卫，2026-12-18 复核未发现新缺口 |
| `sys_notice_read` | `src/entity/sys_notice_read.rs`（5 字段） | common6 / handler2 / initialize2 / repository5 / service2 | 公告已读用户 views/system/notice/ReadUsers.vue；消息中心已读态 | 结论：实体→仓储/服务→路由/中间件→前端入口逐层可达；字段校验、租户隔离与写并发沿用既有批次守卫，2026-12-18 复核未发现新缺口 |
| `sys_oauth_client` | `src/entity/sys_oauth_client.rs`（24 字段） | common3 / initialize4 / repository2 / service2 | SSO 客户端 views/system/oauth/client/index.vue | 结论：实体→仓储/服务→路由/中间件→前端入口逐层可达；字段校验、租户隔离与写并发沿用既有批次守卫，2026-12-18 复核未发现新缺口 |
| `sys_oauth_consent` | `src/entity/sys_oauth_consent.rs`（10 字段） | common3 / initialize3 / repository2 / service4 | OAuth 授权同意 views/sso/consent.vue、profile/ssoGrants.vue | 结论：实体→仓储/服务→路由/中间件→前端入口逐层可达；字段校验、租户隔离与写并发沿用既有批次守卫，2026-12-18 复核未发现新缺口 |
| `sys_oauth_provider` | `src/entity/sys_oauth_provider.rs`（18 字段） | common3 / initialize3 / repository2 / service1 | 第三方登录渠道 views/system/oauth/provider/index.vue、login.vue | 结论：实体→仓储/服务→路由/中间件→前端入口逐层可达；字段校验、租户隔离与写并发沿用既有批次守卫，2026-12-18 复核未发现新缺口 |
| `sys_oauth_user` | `src/entity/sys_oauth_user.rs`（14 字段） | common3 / initialize3 / repository3 / service4 | 个人第三方绑定 views/system/user/profile/oauth.vue、login/oauthlogin | 结论：实体→仓储/服务→路由/中间件→前端入口逐层可达；字段校验、租户隔离与写并发沿用既有批次守卫，2026-12-18 复核未发现新缺口 |
| `sys_op_recording` | `src/entity/sys_op_recording.rs`（13 字段） | common2 / handler1 / initialize1 / repository2 / scheduler1 / service3 | 操作录制主数据 views/tool/recording/index.vue、任务中心跳转 | 结论：实体→仓储/服务→路由/中间件→前端入口逐层可达；字段校验、租户隔离与写并发沿用既有批次守卫，2026-12-18 复核未发现新缺口 |
| `sys_op_recording_run` | `src/entity/sys_op_recording_run.rs`（13 字段） | common2 / handler1 / initialize1 / repository2 / scheduler1 / service1 | 录制回放记录 views/tool/recording/index.vue | 结论：实体→仓储/服务→路由/中间件→前端入口逐层可达；字段校验、租户隔离与写并发沿用既有批次守卫，2026-12-18 复核未发现新缺口 |
| `sys_op_recording_step` | `src/entity/sys_op_recording_step.rs`（14 字段） | common2 / handler1 / initialize1 / repository1 / service2 | 录制步骤编辑 views/tool/recording/index.vue | 结论：实体→仓储/服务→路由/中间件→前端入口逐层可达；字段校验、租户隔离与写并发沿用既有批次守卫，2026-12-18 复核未发现新缺口 |
| `sys_oper_log` | `src/entity/sys_oper_log.rs`（23 字段） | common14 / handler7 / initialize5 / middleware3 / repository3 / router2 / scheduler1 / service7 | 操作日志/详情 views/monitor/operlog/*；审计大屏/首页小组件 | 结论：实体→仓储/服务→路由/中间件→前端入口逐层可达；字段校验、租户隔离与写并发沿用既有批次守卫，2026-12-18 复核未发现新缺口 |
| `sys_pat` | `src/entity/sys_pat.rs`（15 字段） | common4 / handler3 / initialize8 / middleware3 / repository3 / router2 / service5 | 个人/管理 PAT views/system/user/profile/patToken.vue、monitor/pat/index.vue | 结论：实体→仓储/服务→路由/中间件→前端入口逐层可达；字段校验、租户隔离与写并发沿用既有批次守卫，2026-12-18 复核未发现新缺口 |
| `sys_post` | `src/entity/sys_post.rs`（12 字段） | common6 / handler8 / initialize1 / middleware1 / repository2 / router2 / service6 | 岗位管理 views/system/post/index.vue；用户岗位选择 | 结论：实体→仓储/服务→路由/中间件→前端入口逐层可达；字段校验、租户隔离与写并发沿用既有批次守卫，2026-12-18 复核未发现新缺口 |
| `sys_rate_limit` | `src/entity/sys_rate_limit.rs`（10 字段） | common4 / handler3 / initialize2 / middleware2 / repository2 / router2 / service2 | 限流配置 views/system/rateLimit/index.vue | 结论：实体→仓储/服务→路由/中间件→前端入口逐层可达；字段校验、租户隔离与写并发沿用既有批次守卫，2026-12-18 复核未发现新缺口 |
| `sys_recording_command` | `src/entity/sys_recording_command.rs`（13 字段） | common2 / initialize1 / repository2 / service2 | 录制快捷指令 dialog views/tool/recording/index.vue | 结论：实体→仓储/服务→路由/中间件→前端入口逐层可达；字段校验、租户隔离与写并发沿用既有批次守卫，2026-12-18 复核未发现新缺口 |
| `sys_report` | `src/entity/sys_report.rs`（12 字段） | common9 / handler7 / initialize4 / middleware1 / repository4 / router3 / scheduler1 / service9 | 报表定义 views/system/report/index.vue、sub/index.vue | 结论：实体→仓储/服务→路由/中间件→前端入口逐层可达；字段校验、租户隔离与写并发沿用既有批次守卫，2026-12-18 复核未发现新缺口 |
| `sys_report_board` | `src/entity/sys_report_board.rs`（8 字段） | common5 / handler4 / initialize2 / repository2 / router2 / service5 | 自定义报表看板 views/tool/reportBoard/index.vue | 结论：实体→仓储/服务→路由/中间件→前端入口逐层可达；字段校验、租户隔离与写并发沿用既有批次守卫，2026-12-18 复核未发现新缺口 |
| `sys_report_sub` | `src/entity/sys_report_sub.rs`（17 字段） | common3 / handler1 / initialize2 / repository2 / service2 | 报表订阅 views/system/report/sub/index.vue、SubReportSection.vue | 结论：实体→仓储/服务→路由/中间件→前端入口逐层可达；字段校验、租户隔离与写并发沿用既有批次守卫，2026-12-18 复核未发现新缺口 |
| `sys_role` | `src/entity/sys_role.rs`（17 字段） | common14 / handler11 / initialize6 / middleware1 / repository10 / router3 / service17 | 角色管理/授权用户/数据权限/字段权限 views/system/role/* | 结论：实体→仓储/服务→路由/中间件→前端入口逐层可达；字段校验、租户隔离与写并发沿用既有批次守卫，2026-12-18 复核未发现新缺口 |
| `sys_role_data_rule` | `src/entity/sys_role_data_rule.rs`（2 字段） | common2 / initialize1 / service1 | 数据规则关联角色 views/system/dataRule/index.vue、角色数据权限弹窗 | 结论：与 sys_data_rule 同链路，前端角色数据权限统一维护；无独立删除接口导致孤儿行（服务层级联清理由数据规则删除覆盖） |
| `sys_role_dept` | `src/entity/sys_role_dept.rs`（2 字段） | common4 / repository4 / service4 | 角色数据范围部门 views/system/role/DataScopeDialog.vue | 结论：实体→仓储/服务→路由/中间件→前端入口逐层可达；字段校验、租户隔离与写并发沿用既有批次守卫，2026-12-18 复核未发现新缺口 |
| `sys_role_field_perm` | `src/entity/sys_role_field_perm.rs`（5 字段） | common4 / handler2 / initialize2 / middleware1 / repository3 / router2 / service5 | 角色字段权限 views/system/role/index.vue | 结论：实体→仓储/服务→路由/中间件→前端入口逐层可达；字段校验、租户隔离与写并发沿用既有批次守卫，2026-12-18 复核未发现新缺口 |
| `sys_role_menu` | `src/entity/sys_role_menu.rs`（2 字段） | common4 / initialize4 / repository5 / service6 | 角色菜单权限 views/system/role/index.vue | 结论：实体→仓储/服务→路由/中间件→前端入口逐层可达；字段校验、租户隔离与写并发沿用既有批次守卫，2026-12-18 复核未发现新缺口 |
| `sys_scim_group` | `src/entity/sys_scim_group.rs`（9 字段） | common4 / handler4 / initialize4 / router2 / service4 | SCIM 组映射 views/system/scimGroup/index.vue | 结论：实体→仓储/服务→路由/中间件→前端入口逐层可达；字段校验、租户隔离与写并发沿用既有批次守卫，2026-12-18 复核未发现新缺口 |
| `sys_scim_group_binding` | `src/entity/sys_scim_group_binding.rs`（4 字段） | common2 / initialize2 / service1 | SCIM 组角色/部门绑定（同上页面） | 结论：实体→仓储/服务→路由/中间件→前端入口逐层可达；字段校验、租户隔离与写并发沿用既有批次守卫，2026-12-18 复核未发现新缺口 |
| `sys_scim_group_member` | `src/entity/sys_scim_group_member.rs`（3 字段） | common3 / initialize2 / service3 | SCIM 组成员同步（同上页面） | 结论：实体→仓储/服务→路由/中间件→前端入口逐层可达；字段校验、租户隔离与写并发沿用既有批次守卫，2026-12-18 复核未发现新缺口 |
| `sys_shared_kv` | `src/entity/sys_shared_kv.rs`（3 字段） | common3 / handler2 / initialize1 / scheduler1 / service2 | 基础设施表：分布式缓存/任务/验证码等后端内部使用，无独立界面 | 结论：内部基础设施，不暴露 CRUD 页面符合最小攻击面；路由与权限表无入口，2026-12-18 复核通过 |
| `sys_shared_lock` | `src/entity/sys_shared_lock.rs`（3 字段） | common2 / initialize2 | 基础设施表：跨实例互斥锁/分布式锁后端内部使用，无独立界面 | 结论：内部基础设施，仅由服务端事务/写保护调用；无 UI 入口且有服务层封装，2026-12-18 复核通过 |
| `sys_task` | `src/entity/sys_task.rs`（13 字段） | common4 / handler3 / initialize4 / middleware1 / repository2 / router2 / scheduler1 / service6 | 异步任务中心 views/system/task/index.vue（备份/录制产物） | 结论：实体→仓储/服务→路由/中间件→前端入口逐层可达；字段校验、租户隔离与写并发沿用既有批次守卫，2026-12-18 复核未发现新缺口 |
| `sys_tenant` | `src/entity/sys_tenant.rs`（18 字段） | common13 / handler9 / initialize5 / middleware2 / repository5 / router4 / service17 | 租户管理/套餐视图 views/system/tenant/index.vue | 结论：实体→仓储/服务→路由/中间件→前端入口逐层可达；字段校验、租户隔离与写并发沿用既有批次守卫，2026-12-18 复核未发现新缺口 |
| `sys_tenant_domain` | `src/entity/sys_tenant_domain.rs`（15 字段） | common4 / handler4 / initialize3 / middleware2 / repository3 / router2 / service6 | 租户域名 views/system/tenant/TenantDomainPanel.vue、domain/index.vue | 结论：实体→仓储/服务→路由/中间件→前端入口逐层可达；字段校验、租户隔离与写并发沿用既有批次守卫，2026-12-18 复核未发现新缺口 |
| `sys_tenant_menu` | `src/entity/sys_tenant_menu.rs`（12 字段） | common4 / handler1 / initialize1 / repository2 / service6 | 租户导航菜单 views/system/tenant/nav/index.vue | 结论：实体→仓储/服务→路由/中间件→前端入口逐层可达；字段校验、租户隔离与写并发沿用既有批次守卫，2026-12-18 复核未发现新缺口 |
| `sys_tenant_migration_map` | `src/entity/sys_tenant_migration_map.rs`（5 字段） | common2 / initialize1 | 预留映射表：仅初始化/迁移内部使用，按既有设计不提供 UI | 结论：既有设计保留的后端迁移映射表，当前无业务写入入口；未被前端误暴露，2026-12-18 复核通过 |
| `sys_tenant_package` | `src/entity/sys_tenant_package.rs`（12 字段） | common5 / initialize4 / service4 | 租户套餐能力 views/system/tenant/index.vue、套餐导出/能力位 | 结论：实体→仓储/服务→路由/中间件→前端入口逐层可达；字段校验、租户隔离与写并发沿用既有批次守卫，2026-12-18 复核未发现新缺口 |
| `sys_token_revocation` | `src/entity/sys_token_revocation.rs`（3 字段） | common2 / handler1 / initialize2 / scheduler1 / service1 | 基础设施表：令牌吊销清单，登录/登出/在线会话链路内部消费 | 结论：令牌吊销表仅服务端安全链路写入，前端不直接访问；与 online/登出链路联动，2026-12-18 复核通过 |
| `sys_user` | `src/entity/sys_user.rs`（24 字段） | audit1 / common29 / handler15 / initialize5 / middleware3 / repository14 / router4 / service31 | 用户管理/详情/导入/资料/头像 views/system/user/*；全局登录态 | 结论：实体→仓储/服务→路由/中间件→前端入口逐层可达；字段校验、租户隔离与写并发沿用既有批次守卫，2026-12-18 复核未发现新缺口 |
| `sys_user_credential` | `src/entity/sys_user_credential.rs`（10 字段） | common3 / handler1 / initialize3 / repository2 / service5 | 通行密钥/TOTP 凭据 views/system/user/profile/passkeys.vue、totp.vue | 结论：实体→仓储/服务→路由/中间件→前端入口逐层可达；字段校验、租户隔离与写并发沿用既有批次守卫，2026-12-18 复核未发现新缺口 |
| `sys_user_dept` | `src/entity/sys_user_dept.rs`（5 字段） | common3 / handler1 / initialize3 / repository2 / service4 | 用户部门关联 views/system/user/index.vue、UserFormDialog.vue | 结论：实体→仓储/服务→路由/中间件→前端入口逐层可达；字段校验、租户隔离与写并发沿用既有批次守卫，2026-12-18 复核未发现新缺口 |
| `sys_user_post` | `src/entity/sys_user_post.rs`（2 字段） | common3 / repository3 / service4 | 用户岗位关联 views/system/user/index.vue、UserFormDialog.vue | 结论：实体→仓储/服务→路由/中间件→前端入口逐层可达；字段校验、租户隔离与写并发沿用既有批次守卫，2026-12-18 复核未发现新缺口 |
| `sys_user_pref` | `src/entity/sys_user_pref.rs`（10 字段） | common2 / handler3 / initialize2 / repository2 / router2 / service5 | 用户偏好（工作台/仪表盘布局）后端偏好接口与前端本地布局联动 | 结论：偏好写入走服务层覆盖与默认值合并，前端仪表盘布局读写同源；2026-12-18 复核通过 |
| `sys_user_role` | `src/entity/sys_user_role.rs`（3 字段） | common5 / handler1 / initialize3 / repository6 / service9 | 用户角色/授权角色 views/system/user/index.vue、UserFormDialog.vue、authRole.vue | 结论：实体→仓储/服务→路由/中间件→前端入口逐层可达；字段校验、租户隔离与写并发沿用既有批次守卫，2026-12-18 复核未发现新缺口 |
| `sys_web_hook` | `src/entity/sys_web_hook.rs`（16 字段） | common9 / handler15 / initialize7 / middleware1 / repository3 / router2 / scheduler1 / service6 | Webhook 配置/测试 views/system/webHook/index.vue、EventCatalogSection.vue | 结论：实体→仓储/服务→路由/中间件→前端入口逐层可达；字段校验、租户隔离与写并发沿用既有批次守卫，2026-12-18 复核未发现新缺口 |
| `sys_web_hook_log` | `src/entity/sys_web_hook_log.rs`（14 字段） | common3 / handler1 / initialize5 / repository2 / scheduler1 / service2 | Webhook 发送日志 views/system/webHook/log/index.vue | 结论：实体→仓储/服务→路由/中间件→前端入口逐层可达；字段校验、租户隔离与写并发沿用既有批次守卫，2026-12-18 复核未发现新缺口 |
| `sys_webhook_event` | `src/entity/sys_webhook_event.rs`（8 字段） | common2 / handler1 / initialize3 / repository2 / router1 / service1 | Webhook 事件目录 views/system/webHook/EventCatalogSection.vue | 结论：实体→仓储/服务→路由/中间件→前端入口逐层可达；字段校验、租户隔离与写并发沿用既有批次守卫，2026-12-18 复核未发现新缺口 |

### 3.1 逐表核查小结

- 69 张表中 65 张为业务/系统/监控/工具/报表/流程实体，4 张为基础设施与预留表（`sys_shared_kv`、`sys_shared_lock`、`sys_token_revocation`、`sys_tenant_migration_map`）；后者按设计不提供 CRUD UI，未发现前端误暴露入口。
- 全部有前端入口的实体均能沿「实体→repository/service→handler/router→权限键→前端页面」走通；未发现孤立路由、无权限入口或前端引用了不存在端点的断链。
- 文件管理对应文件系统存储而非 SQL 实体表；其列表、上传、删除、下载、预览与审计记录链路在 b590/b591 两轮均已复核，本轮新发现仅为文件列表排序与修改时间筛选缺失。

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
| 67 | `views/system/file/index.vue` | 文件管理：列表搜索/修改时间区间筛选/三列表头排序/分页/上传（含分片）/单删/批删/图片与 PDF 与 TXT 预览/批量 ZIP 下载/复制链接 | listFiles、uploadFile[POST]、deleteFile[DELETE]、downloadFileBlob、batchDownloadFiles[POST]、uploadFileChunked、shouldChunk；写权限 3 个 | 文件系统存储后端（非 SQL 实体表）与 sys_oper_log 审计链 | b591 增强：fileName/fileSize/lastModified 走 useCrudTable 排序 + common::sort 白名单，修改时间区间复用 parse_query_range 与 addDateRange；b590 批量 ZIP 与 TXT 预览保持，权限/守卫链路通过 |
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
- 文件管理页在本轮补齐列表操作闭环：关键字查询、类型筛选、修改时间区间、三列表头排序（含取消回退）、分页、上传/分片上传、单删/批删、图片/PDF/TXT 预览、单下载/批量 ZIP 下载、复制链接；排序变更经 `useCrudTable.handleSortChange` 自动回第 1 页并同步 URL 查询参数。

## 5. 国内外开源后台与专业后台管理功能对标

| 能力域 | 开源代表（RuoYi-Vue/RuoYi-Vue-Plus/JeecgBoot/gin-vue-admin/soybean-admin/Fantastic-admin/Snowy/vue-element-admin） | 专业后台常见做法 | 本项目现状 | 缺口判断 |
| --- | --- | --- | --- | --- |
| 账号与权限 | RBAC、菜单/按钮权限、数据范围、部门/岗位 | 字段级权限、数据规则、敏感操作二次确认、会话强退 | 已具备 RBAC、菜单/按钮、数据范围、字段权限、数据规则、在线会话强退、PAT/Passkey/TOTP | 领先项，无新增缺口 |
| 多租户与组织 | 多数仅单租户，RuoYi-Vue-Plus/Jeecg 有租户扩展 | 租户套餐能力位、独立域名、租户级导航、备份导出 | 已具备多租户、域名验证/主域名、套餐能力位、租户导航、租户包导出 | 领先项，无新增缺口 |
| 认证与集成 | OAuth2/SSO、SCIM 少见 | OIDC/OAuth 客户端与服务商、同意票据、SCIM、Webhook、OpenAPI | 已具备 SSO 客户端、OAuth 渠道、同意页、SCIM 组映射、PAT、Webhook 事件/重试、OpenAPI | 领先项，无新增缺口 |
| 审计合规 | 操作日志、登录日志 | 防篡改哈希链、归档锚点、合规报告、变更审计、导出 | 已具备操作/登录日志、哈希链校验、归档锚点、合规报告、变更审计、PDF/Excel 导出 | 领先项，无新增缺口 |
| 运维监控 | 服务器/缓存/定时任务/日志 | 慢 SQL、错误聚合、链路追踪、告警评估、健康探针、日志实时查看 | 已具备服务器、数据库池、缓存、定时任务、慢 SQL、错误聚合、告警规则、健康探针、日志尾读 | 链路追踪/分布式 tracing 仍无内置 UI；属独立可观测栈建设，不塞入单批 |
| 代码生成与低代码 | 代码生成、表单构建 | 在线表管理、代码预览/批量生成、报表/大屏设计器、流程设计器 | 已具备代码生成、表单构建器、流程设计器、报表数据集/大屏设计、自定义看板 | 领先项；报表大屏与流程设计器已覆盖常见 PaaS 能力 |
| 列表与检索 | 表头排序、日期区间、关键字/类型筛选、分页 | 服务端白名单排序、稳定分页、URL 条件持久化、筛选后总数与截断提示 | 通用列表页已走 `useCrudTable.supportsSort` + `common::sort` / `parse_query_range`；b591 前文件管理页缺排序与修改时间筛选，b591 已补齐；b590 已补批量 ZIP 下载与 TXT 预览，Stored 层保留 `truncated` 提示 | 本轮补齐；Office 在线预览需外部转换服务，保留为可选项 |
| 消息与通知 | 通知公告、站内信 | 多渠道模板、发送日志重试、消息偏好、Webhook | 已具备公告/站内消息中心/已读用户、消息渠道、模板、发送日志重试、Webhook、消息偏好 | 领先项，无新增缺口 |
| 导入导出 | Excel 导入导出、ZIP 导出 | 模板管理、异步大数据导出、失败行报告 | 已具备核心模块导出、用户导入、代码生成 ZIP、备份包导出；文件管理支持批量 ZIP | 通用异步大导出属后续专项，避免本批引入队列新依赖 |
| 高风险企业特性 | 少数有国密/加密传输 | 字段加密、国密、传输加密、IP 白名单、双因子 | 已具备加密存储字段、密码策略、登录限流、验证码、锁屏、Passkey/TOTP；未内置国密/全链路传输加密 | 需基础设施与密钥托管方案，列为后续独立立项，不在本批强行占位 |

### 5.1 对标结论与取舍

- 本项目后台管理能力已明显超过通用开源脚手架，强项集中在多租户、审计合规、SSO/PAT/SCIM/OAuth、消息中心、备份恢复、流程/报表/代码生成；不宜为了「功能数量」引入重复设计。
- 本轮选择的排序与修改时间筛选属于专业后台列表的「基础体验对齐」，复用既有排序/时间区间单一事实源；b590 已补的批量 ZIP 下载与 TXT 预览保持不变，避免重复造轮子。
- 不建议本轮做的项：字段级国密加密、全链路追踪、Office 在线预览、通用异步导入导出平台——均需新增基础设施或产品规则拍板，硬塞会产生占位或半成品，违背「真实实现」要求。

## 6. 后台管理整体优化级排序与执行结果

| 优先级 | 项目 | 判定与方案比较 | 本轮处置 |
| --- | --- | --- | --- |
| P0（最高） | 文件列表表头排序 | 方案 A 前端本地排序：内存页与筛选后 total 不一致、无法跨分页，且绕过存储 `truncated` 提示，否决；方案 B 后端 `orderByColumn/isAsc` + `common::sort` 白名单 + 前端 `useCrudTable.supportsSort` / `useSortArrow`：与全站列表一致、未知时间恒排最后、稳定文件名兜底，采用 | 已实现：`fileName/fileSize/lastModified` 三列排序、非法列回退 modifiedTime DESC、前端自动归页与 URL 同步、i18n、守卫测试 |
| P0 | 文件修改时间区间筛选 | 方案 A 前端过滤当前页：total 与分页错误，否决；方案 B 后端复用 `common::datetime::parse_query_range`（空白缺省、非法/倒置 400、本地日界转 UTC）并在排序/分页前过滤，前端 `addDateRange` + 日期区间组件 + `onReset` 清理，采用 | 已实现：`params[beginTime]/params[endTime]` 兼容、未知时间启用筛选时不命中、总数/分页基于过滤后集合、测试覆盖边界 |
| P1 | 文件管理其它能力（批量 ZIP 下载/TXT 预览） | b590 已真实实现并经上一轮验证，本轮只做回归与类型守卫，避免重复改造 | 保持并复核；b591 改动未破坏 |
| P1 | 通用列表排序/日期筛选平台化 | 平台已有 `common::sort`、`parse_query_range`、`useCrudTable.supportsSort` 与 `addDateRange` 单一入口，逐页照搬即可；为文件页单独发明新机制反而漂移 | 复用既有设施，不新增第二套抽象 |
| P2 | 文件目录树/多级目录、Office 在线预览、全链路追踪、国密、通用异步导入 | 涉及存储模型/外部转换服务/独立可观测栈/密钥体系/异步任务规范，需架构专项与产品拍板 | 不采纳于本批，保留为后续专项 |

## 7. b591 落地明细（真实实现）

### F1 文件列表表头排序

- 后端 `handler/file_handler.rs`：`FileListQuery` 增加 `order_by_column` / `is_asc`（camelCase 兼容 `orderByColumn` / `isAsc`）；新增 `FileSortField` 与 `resolve_file_sort`，经 `common::sort::camel_to_snake` 归一后只允许 `fileName` / `fileSize` / `lastModified`（及兼容别名 `modifiedTime/modified`），方向走 `common::sort::parse_direction`；未命中或缺失时列与方向整组回退默认 modifiedTime DESC。
- 排序实现：`sort_files` 对修改时间（None 恒排最后，不随升/降序翻转）、文件大小、文件名（大小写不敏感优先、原文兜底）排序；主键相同统一以文件名升序兜底，保证分页边界稳定；过滤→排序→分页顺序执行，`total` 为过滤后总数。
- 前端 `api/system/file.ts`：`FileQueryParams` 增加 `orderByColumn` / `isAsc` 及 `params` 嵌套时间参数类型；`views/system/file/index.vue` 打开 `useCrudTable.supportsSort: true`，接入 `handleSortChange`、`useSortArrow(queryParams, () => defaultSort)`、`:default-sort="sortArrow"` 与 `@sort-change`；`fileName` / `fileSize` / `lastModified` 三列 `sortable="custom"`，`fileSize` 列改绑原始数值 prop 并继续展示人类可读 `fileSizeStr`。

### F2 文件修改时间区间筛选

- 后端同一 `list` 入口先调用 `common::datetime::parse_query_range`：`beginTime` / `endTime` 与 `params[beginTime]` / `params[endTime]` 均可解析，纯日期按本地自然日边界换算 UTC，空白视为未提供，格式错误或 begin > end 返回 400；对 `obj.modified_secs` 做的秒级闭区间比较放在过滤阶段，未知修改时间仅在启用时间筛选时不命中，避免把 `None` 当 1970 或任意命中。
- 前端 `views/system/file/index.vue` 增加 `dateRange` 与 `el-date-picker` 日期区间（默认时间 00:00:00–23:59:59），`listApi` 通过 `addDateRange(params, dateRange)` 发送区间；`useCrudTable.onReset` 清空 `dateRange`；刷新/重置/分页沿用既有幂等链路。
- i18n：中英文 `tool.ts` 新增 `file.search.updateTime`（修改时间 / Modified Time），并把 `phFileName` 从“文件名前缀”修正为“文件名关键字 / File name keyword”，与后端 contains 语义一致。

### F3 横向排查与影响面

- 复用核对：`common::sort` 已被登录日志/操作日志/参数配置等列表使用，`parse_query_range` 已被配置/审计/备份等列表使用，`useCrudTable.supportsSort`/`useSortArrow`/`addDateRange` 与 `auditChange`/`operlog` 等同构；未新增第二套排序或时间解析实现。
- 兼容性：文件列表原有 `fileName` / `ext` / 分页参数与响应结构不变；`orderByColumn`/`isAsc`/`beginTime`/`endTime` 均为可选字段，旧客户端不传时行为与改造前 default modifiedTime DESC 一致；`params` 嵌套时间参数由 `resetQueryDefaults` 清理，不会污染下一次请求。
- 权限与路由：列表仍由 `system:file:list` 控制，不新增路由/权限键/审计面；批量下载、单下载、删除、PDF/TXT 预览链路未改动，回归测试通过。
- 测试：后端新增 `resolve_file_sort_hits_whitelist_and_falls_back`、`file_matches_time_range_handles_unknown_and_bounds`、`sort_files_orders_by_whitelist_fields_with_stable_tie_break` 三个单测；前端扩展 `api/system/file.test.ts`（类型契约）与 `views/system/file/index.guard.test.ts`（排序/日期/重置接线），共 20 个目标断言通过。

## 8. 验证与收尾

- 后端：`handler::file_handler::` 6 passed（含本轮新增 3 条白名单排序/时间边界/稳定排序单测）；`middleware::permission::` 59 passed；`handler::api_contract_guard::` 24 passed；`handler::fail_closed_guard::` 11 passed；`docs::` 1 passed；`cargo fmt -- --check`、`cargo clippy --all-targets -- -D warnings`、`cargo doc --no-deps` 均 EXIT=0。
- 前端：变更文件 ESLint 0 输出且 `npm run lint`（`--max-warnings=0`）通过；`npm run typecheck`、`npm run build:prod` EXIT=0；Prettier 检查通过；目标 Vitest 5 文件 45 passed（file API 10、页面守卫 10、PDF 预览生命周期 8、textPreview 5、blob 超时守卫 12），并补齐 PDF 预览测试的 `el-date-picker` stub 消除 Vue 警告。
- 文档与提交：更新本方案与 `CHANGELOG.md`，检查悬挂提交与三仓 gitlink 一致性后分别提交后端/前端/根仓（收尾结果见下节收尾记录）。

### 收尾记录

- 后端验证：`cargo test --lib handler::file_handler::` 6 passed；`middleware::permission::` 59 passed；`handler::api_contract_guard::` 24 passed；`handler::fail_closed_guard::` 11 passed；`docs::` 1 passed；`common::sort::` 5 passed；`common::datetime::` 46 passed，全部 0 failed；`cargo fmt -- --check`、`cargo clippy --all-targets -- -D warnings`、`cargo doc --no-deps` 均 EXIT=0；`scripts/perm_key_audit.py`、`scripts/openapi_route_audit.py` 均通过。
- 前端验证：变更文件 ESLint 0 输出且 `npm run lint`（`--max-warnings=0`）通过；`npm run typecheck`、`npm run build:prod` EXIT=0；变更文件 Prettier 检查通过；目标 Vitest 5 文件 45 passed（`api/system/file.test.ts` 10、`views/system/file/index.guard.test.ts` 10、`pdfPreviewLifecycle.test.ts` 8、`utils/textPreview.test.ts` 5、`api/blobTimeout.guard.test.ts` 12）。
- 提交：后端 `c0baf9135603ce80018963ca00db8f58267cdc38` `feat(backend,b591): add file list sorting and time range filter`；前端 `2f77706cf7fe5992729356892cd9be650010d85e` `feat(frontend,b591): add file list sorting and time range filter`；根仓首提交 `f34f43bbdbd3ba6e61a3af049abd252f8e7ab47d` `docs(quality,b591): record admin console audit and file list enhancements`（含 CHANGELOG、本方案、悬挂基线与两个子仓 gitlink）。
- 悬挂提交审计：前端提交时 lint-staged 生成备份 `e7920b8322faeca36ef26e85ed46c5e5d7aba4b3`（tree `4d045d7ad8bce4f5fa6f30cb5c0256f8d14473aa`，与前端 HEAD `2f77706cf7fe5992729356892cd9be650010d85e` 的 tree 相同，`git diff --name-only e7920b8 2f77706` 为空）；以旧归档 tip `bd99316657822341dffcc28edd7a6a7a4a7f756e` 与备份为父生成归档包装 `8992a02f699af2bce367e3e092307bc0109f1aa2` 并前移 `refs/archive/lint-staged-backups`，旧 tip 与备份均经 `merge-base --is-ancestor` 核对可达；在 `docs/optimization/dangling-audit-baseline.json` 写入逐枚证据并执行 `dangling_audit.py --update-baseline`（archived 段登记前端 378 枚），复跑 `dangling_audit.py` EXIT=0，三仓不可达提交共 43 枚全部在既有基线内。
- 收尾提交前状态：后端工作树 clean（HEAD `c0baf9135603ce80018963ca00db8f58267cdc38`）、前端工作树 clean（HEAD `2f77706cf7fe5992729356892cd9be650010d85e`），根仓 gitlink 已同步指向上述子仓 HEAD；根仓首个提交已落库，本收尾记录将随根仓收尾提交入库。
- 文档门禁：`python scripts/run-gates.py --only doc --log _b591_docgate.log`：**PASS 7 / FAIL 0 / UNRUN 0（276s）**；`docgate` 263.9s、`dupdoc` 1.5s、`docdeltasynth` 7.6s、`docdelta` 0.5s、`metricsdoc` 0.7s、`docnumsynth` 1.4s、`docnum` 0.2s；11 项手工守卫（`md_table_guard.py`、`doc_heading_guard.py`、`eol_discipline.py`、`doc_entry_glue_scan.py --gate`、`doc_dup_guard.py --gate`、`doc_num_guard.py`、`n_claim_check.py`、`md_surface.py --consistency`、`doc_baseline_check.py --gate`、`n_ref_check.py --gate`、`doc_delta_guard.py`）复跑均 EXIT=0，`dangling_audit.py` 复跑 EXIT=0。

## 9. 文件清单

- 新增：`docs/optimization/admin-console-audit-2026-12-18.md`
- 修改：`stepby-axum/src/handler/file_handler.rs`
- 修改：`stepby-vue/src/api/system/file.ts`
- 修改：`stepby-vue/src/api/system/file.test.ts`
- 修改：`stepby-vue/src/views/system/file/index.vue`
- 修改：`stepby-vue/src/views/system/file/index.guard.test.ts`
- 修改：`stepby-vue/src/views/system/file/pdfPreviewLifecycle.test.ts`
- 修改：`stepby-vue/src/i18n/locales/zh-CN/tool.ts`
- 修改：`stepby-vue/src/i18n/locales/en-US/tool.ts`
- 修改：`CHANGELOG.md`

## 10. b592–b601 十轮循环追加核查与落地

### 10.1 追加核查发现

| 编号线索 | 链路与真实缺口 | 影响面 | 处置 |
| --- | --- | --- | --- |
| 岗位时间筛选 | 后端查询 DTO 已声明 `begin_time` / `end_time`，但服务层和仓储层从未读取，前端曾存在未生效的筛选控件 | 岗位列表、岗位导出与所有复用 `PostQueryDto` 的调用方 | b592 补齐仓储闭区间、服务层 `parse_query_range`、前端日期区间与排序，列表/导出同口径并测 400 倒置区间 |
| 任务时间筛选 | 定时任务 `JobQueryDto` 缺时间字段，仓储无创建时间条件，前端也没有创建时间列 | 任务列表与任务导出 | b595 补齐 DTO 别名、仓储闭区间、列表/导出同口径；前端新增日期区间、创建时间列与排序 |
| 文件筛选输入 | 文件名包含匹配区分大小写且不 trim，扩展名输入 `.PDF` 或带空白会失配，空串处理分散 | 文件列表所有筛选请求 | b596 后端统一归一化，空白与孤立 `.` 视作未指定，大小写不敏感且去前导点 |
| OAuth 上游日志 | `error_description` 从未进入日志，原始 `error` 直接记录，第三方可控文本可注入换行或灌长日志 | OAuth 回调排障与日志安全 | b597 新增日志归一化函数，控制字符转空格、折叠空白、字符截断，仅记录已归一化字段 |
| 列表表头排序 | 参数设置、字典类型、OAuth 提供商、WebHook 后端白名单已支持动态排序，但前端未接入 `supportsSort`，部分页面还保留本地 `resetQuery` 覆盖 | 四类列表的分页排序、URL 状态与重置行为 | b593、b594、b599、b600 统一接入 `useCrudTable.supportsSort`、`handleSortChange`、`useSortArrow`，移除本地重置覆盖；字典 `dictType` 补 `prop` |
| 公告时间筛选 | 公告后端已支持时间区间，前端缺少日期区间控件与空态判断接入 | 公告列表查询、重置与空态展示 | b598 前端新增 `dateRange`、`addDateRange`、`hasQueryFilter` 纳入与 `onReset` 清空 |
| 查询 DTO 接线复发风险 | 多个页面曾出现“DTO 有字段但服务层没使用”的假控件形态，缺少统一机械判据 | 所有生产查询 DTO | b601 新增 `query_dto_filter_guard`，要求时间字段伴随规范区间解析、排序字段伴随白名单列解析，并用合成正反对照验证 |

### 10.2 方案比较与取舍

- 列表时间筛选统一采用“后端 `parse_query_range` + 仓储闭区间 + 列表/导出同入口”，不在前端做当前页本地过滤，避免 total、分页与导出结果三者不一致。
- 表头排序统一复用既有后端白名单与前端 `useCrudTable.supportsSort` / `useSortArrow`，不新建页面级排序状态或第二套参数名；所有改动均为可选参数，旧客户端不传时行为不变。
- 文件筛选归一化放在后端入口，保证接口直调与前端调用同口径；OAuth 描述日志采用有上限的归一化字符串，不改变 RFC 6749 白名单响应文案。
- 护栏识别 `parse_query_range` 与日志清理专用 `parse_cleanup_range` 两类真实解析函数；首跑实际检出两个清理 DTO，核实其真实接线后修正判据，避免误报导致门禁失效。
- 仍未纳入本批的项与第 5、6 节结论一致：分布式链路追踪、Office 在线预览、字段级国密、全链路传输加密、通用异步导入导出平台等均需基础设施或产品规则专项，不在本轮以占位或半成品实现。

### 10.3 验证与收尾

- 后端：目标测试 `post_page_and_export_apply_create_time_range` 1 passed、`job_page_and_export_apply_create_time_range` 1 passed、`handler::file_handler::` 7 passed、`oauth_upstream_log_sanitizer_folds_control_chars_and_truncates` 1 passed、`handler::query_dto_filter_guard::` 2 passed，共 12 passed、0 failed；`cargo fmt -- --check` EXIT=0；`cargo clippy --all-targets -- -D warnings` EXIT=0。
- 前端：7 个页面守卫文件 13 passed；`npm run lint`、`npm run typecheck`、`npm run build:prod` EXIT=0；变更文件 Prettier 检查通过。
- 详细十轮台账、横向排查、验证证据与最终提交/文档门禁/悬挂审计记录见 `docs/optimization/quality-loop-10-2026-12-18.md`。

## 11. b602 十轮逐页测试与限流方法范围治理

### 11.1 发现与根因

- 十轮逐页探针在 Round 10 的 `/user/profile/totp`、`/user/profile/userAvatar`、`/user/profile/userInfo` 触发真实 HTTP 429，失败请求为 `GET /system/user/profile/tokens?pageNum=1&pageSize=10`。
- 后端 `SENSITIVE_LIMIT_TIERS` 将 `/system/user/profile/tokens` 设为容量 5、补充速率 0.05/s 的独立敏感档，但 `sys_rate_limit` 无 HTTP method 维度，导致同路径 `GET` 列表与 `POST` 新建共用严格写桶；前端个人中心 `el-tabs` 默认挂载所有页签子组件，打开任一 profile 子路由都会触发 `patToken.vue` 的 `onMounted(getList)`，连续切换即耗尽写档配额。
- 横向排查同一形态，共 9 条敏感路由模板同时注册了 GET 读接口与写接口，均在同一严格桶内互相误伤。

### 11.2 方案与修复

- 后端新增 `SENSITIVE_TIER_METHOD_SCOPES` 与 `sensitive_tier_method_allowed(route, method)`：仅对登记的读写混用路径按写方法白名单命中独立敏感档；GET 等读方法回落全局默认档/共享桶；未登记路径保持全方法敏感档语义不变。
- 中间件在读取全局档位之外保留命中的 `tier_route` 构造独立桶键，保持租户、IP 与路由模板的既有分桶口径不变，不改表结构、不依赖运维重新播种。
- 9 条混合读写路由登记写方法：`/system/user/profile/tokens`(POST)、`/system/user/{id}`(DELETE)、`/system/role/{id}`(DELETE)、`/system/menu/{id}`(DELETE)、`/system/role/field-perm/{roleId}`(PUT)、`/system/rateLimit/{id}`(DELETE)、`/system/backup/{backupId}`(DELETE)、`/system/dataRule/{id}`(PUT/DELETE)、`/system/oauth/client/{id}/rotate-secret`(POST/DELETE)。
- 后端新增正反例测试 `sensitive_tier_method_scope_is_explicit_and_falsifiable` 与路由反向锁 `mixed_read_write_sensitive_routes_declare_method_scopes`（混合读写敏感路由必须登记且白名单不得包含 GET）。
- 前端个人中心 8 个 `el-tab-pane` 全部加 `lazy`，保留原有 `renderedTabNames()` 深链判据与能力位 `v-if`；新增 `profileTabLazy.guard.test.ts` 守卫，防止页签回退为全量挂载。
- 新增 E2E 回归脚本 `tests/e2e/rate-limit-method-scope-check.mjs`，验证同一路径 GET 不消耗严格写桶、POST 第 6 次起返回 429 且空 DTO 不落库。

### 11.3 验证结果

- 后端：`cargo test --lib initialize::rate_limit::tests::` 7 passed、`cargo test --lib middleware::rate_limit::` 12 passed；`cargo fmt -- --check` EXIT=0；fmt 后最终 `cargo build` EXIT=0（38.51s），重建后重启服务并确认 `/health` UP；`cargo clippy --all-targets -- -D warnings` EXIT=0（零 warning）；重启后限流范围回归 rc=0（GET 12/12 = 200，POST 422×5 后 429×2）。
- 前端：4 个目标 Vitest 文件 71 passed；`npm run lint`、`npm run typecheck`、`npm run build:embedded`、`npm run sync:embedded`、`npm run build:prod` EXIT=0；变更文件 Prettier 检查通过。
- 运行态验证：10 轮逐页探针覆盖 72 页，10/10 EXIT=0，0 信号；全站交互扫描 EXIT=0，有信号路由 0/72、未保存守卫误弹 0、残留浮层 0，基线刷新为 72 路由；测试数据审计软删残留/跨表孤儿/状态枚举/未来时间全为 0；数据库状态审计 CRIT 0 / WARN 1（已知历史 `sys_oper_log.json_result` 超宽存量）/ INFO 5。
- 文档与提交：`run-gates.py --only doc` PASS 7 / FAIL 0 / UNRUN 0，11 项手工守卫 EXIT=0；后端提交 `137e35aa034e43b329021d65ed342dd04d706463`、前端提交 `8f5e5b8eb5828ca8f8e4690ca181c1f24eaa9ab1` 均 clean；前端 lint-staged 备份 `1dadb174f` 已归档入 `b9b85af0`，悬挂审计 EXIT=0。
- 详细十轮台账、同类横向检索与收尾记录见 `docs/optimization/test-loop-10-2026-12-18.md`。

## 12. b603 批量下载资源闸与列表服务端排序补齐

### 12.1 发现与方案

- 后端 `handler/file_handler.rs::batch_download` 会将最多 100 个文件 / 64 MB 整读进内存并在 `spawn_blocking` 构建 ZIP，此前只有 per-user 频率锁，没有全局并发上限。同类 `resource_gate` 已收口 18 个重资源入口，直接用统一信号量加闸优于继续堆 per-user 限频（挡不住多管理员/多标签页并发），也优于改动批量下载功能契约。
- 逐页检查后端排序白名单与前端页面接线，发现 8 个列表页缺少表头排序：`system/backup`、`system/rateLimit`、`system/message/channel`、`system/message/template`、`system/dict/data`、`system/report`、`system/report/sub`、`tool/recording`。复用既有 `orderByColumn` / `isAsc` 白名单、`useCrudTable.supportsSort`、`useSortArrow` 与 `applySortChange`，不新增第二套排序协议；页面本地排序会与 total/分页错位，不采用。

### 12.2 落地与横向检索

- 后端新增 `HeavyEntry::FileBatchDownload`（label `file:batch-download`、permits=2），`ENTRY_COUNT`/`ALL`/槽位/接线反查表同步扩到 19 项 / 22 个接线文件 / 31 条接线点；`batch_download` 在请求校验后、存储读取与 `spawn_blocking` 前取闸；响应文档补 429；`AGENTS.md` 数字同步。
- 前端 7 个 `useCrudTable` 页面开启 `supportsSort`、绑定 `@sort-change` / `:default-sort`、列加 `sortable="custom"`；`dict/data.vue` 手写 `applySortChange` 并在 `resetQuery` 清空排序；`backup` 自定义重置同步清空排序；备份/限流查询类型补 `orderByColumn` / `isAsc`，状态与派生列补 `prop`。
- 横向检索四维：同一判据 `resource_gate::try_enter`（`build_zip_archive` 仅 `batch_download` 调用，其它 `spawn_blocking` 重活均已有闸，单文件预览下载不套用批量闸）；同一入口 `POST /system/file/batch-download` 唯一且由接线反查锁覆盖；同一渲染分支 31 个含排序表格的 `.vue` 全过 `sortWiring.guard.test.ts`；共享工具 `applySortChange` / `useSortArrow` 单点实现，8 页新守卫 `listSortCoverage.guard.test.ts` 逐列锁定。
- 测试脚本：`page-loop-probe.mjs` `SORT_REQUIRED_ROUTES` 扩到 14 条并在 `--selftest` 校验均属 72 路由清单；新增 `batch-download-check.mjs`；`RUN-RECIPE.md` 增 3.149 节。

### 12.3 验证结果

- 后端：`common::resource_gate::tests` 11 passed、`handler::file_handler::` 7 passed；`cargo fmt --all -- --check` EXIT=0；`cargo clippy --all-targets -- -D warnings` EXIT=0；`cargo build` EXIT=0（2m30s），停旧进程后重启 pid 34344，`/health` 返回 `code=200`、`status=UP`、`db=UP`、`redis=UP`。`integration_tests::file_common::test_file_batch_download_zip_chain` 因本机 `127.0.0.1:6379` 无 Redis 服务重试后失败，未伪造通过；运行态用真实登录调用批量下载验证 HTTP 200、`application/zip`、ZIP 魔数 `PK`（197 bytes）。
- 前端：`listSortCoverage.guard.test.ts` + `sortWiring.guard.test.ts` 共 6 passed；7 个页面关联测试 32 passed；`npm run typecheck`、`npm run lint`、变更文件 Prettier 检查、`npm run build:prod`、`npm run build:embedded` + `sync:embedded` + `check:embedded` 全部 EXIT=0（嵌入 1074 文件、0 `.map`、入口 chunk `static/js/index-CkfOshsS.js`）。
- 运行态：`page-loop-probe.mjs --selftest` 返回 `ok=true`（72 路由、10 组无重无漏、`sortRequired=14`）；8 条 b603 路由定向回归全部通过，每页 `sortReq=2`、`sig=0`、`backendWarnError=0`、`dbErrors=0`，真实请求携带 `orderByColumn` / `isAsc`；`batch-download-check.mjs` EXIT=0。
- 详细记录、文件清单与提交/门禁/悬挂审计收尾见 `docs/optimization/quality-loop-b603-2026-12-18.md`。

## 13. b604 子列表排序补齐与重置排序一致性修复

### 13.1 发现与方案

- 后端排序白名单与前端表头逐页对账后，发现 5 个子列表/弹窗仍只有后端排序能力、前端无入口：`tool/gen/index.vue`（`GenTableQueryDto::SORTABLE_COLUMNS` 的 `tableName`/`tableComment`）、`tool/gen/importTable.vue`（`DB_TABLE_SORTABLE_COLUMNS` 仅 `tableName`/`tableComment`）、`system/notice/ReadUsers.vue`（`READ_USER_SORTABLE_COLUMNS`）、`system/role/authUser.vue` 与 `selectUser.vue`（`AUTH_USER_SORTABLE_COLUMNS`，邮箱列不在白名单）。方案采用复用既有 `orderByColumn`/`isAsc`、`useSortArrow`、`applySortChange` 与 `clearSort()`，不新增协议、不做当前页本地排序（会与 total/分页错位）。
- 横向检查 `.sort(defaultSort...)` 调用点时发现同类真实缺陷共 6 页：Element Plus 暴露的 `table.sort()` 无条件 emit `sort-change`。`tool/gen/index.vue` 先写回默认排序再 `sort()`，会被 `applySortChange` 判为"同列同向再点击"取反为升序（表头仍显示降序）且在默认排序下双请求；`monitor/job/log.vue`、`monitor/logininfor/index.vue`、`monitor/operlog/index.vue`、`system/message/log/index.vue`、`system/webHook/log/index.vue` 先 `handleQuery()` 再 `sort()`，固定发两次请求。方案比较：去掉程序化箭头同步会留箭头失真；改 `applySortChange` 不取反会破坏用户再次点击表头切方向语义；采用显式写默认排序 + `suppressSortChange` 闸住程序化事件 + 末尾统一 `getList()` 一次，六页同构修复。

### 13.2 落地与横向检索

- `tool/gen/index.vue` 表名/表描述列加 `sortable="custom"` 并刷新 `resetQuery`；`tool/gen/importTable.vue` 接入排序事件/箭头并与重置/开窗清排序；`system/notice/ReadUsers.vue` 五个展示列接入并在 `open`/`resetQuery` 清排序；`system/role/authUser.vue`、`selectUser.vue` 五个白名单展示列接入并清排序，邮箱列保持不可排；六个手写重置页统一 `suppressSortChange` 单请求模式。
- 横向检索四维：同一判据——全量后端 `*_SORTABLE_COLUMNS` 与前端可排列对账，5 个缺口全部补齐，且显式锁定 `className`/`email`/导入弹窗 `createTime`/`updateTime` 不露出排序入口；同一入口——`/tool/gen/list`、`/tool/gen/db/list`、`/system/notice/readUsers/list`、`/system/role/authUser/allocatedList`、`/system/role/authUser/unallocatedList` 均经真实登录 E2E 请求验证且单次发送；同一渲染分支——`sortWiring.guard.test.ts` 采集面由 31 扩至 35 个 `.vue` 全过，新守卫 `subListSortCoverage.guard.test.ts` 按表头开标签精确锁 5 个子列表可排集合、4 个弹窗清排序与 6 个重置页单请求模式；共享工具调用方——`applySortChange`/`useSortArrow` 保持单点实现无第二套协议，六个重置页同一模式无遗漏。
- 测试脚本：新增 `tests/e2e/sublist-sort-check.mjs`（24 项断言）；`page-loop-probe.mjs` 的 `SORT_REQUIRED_ROUTES` 新增 `/tool/gen`（`sortRequired=15`）；`RUN-RECIPE.md` 增 3.150 节。

### 13.3 验证结果

- 前端守卫与关联测试：`subListSortCoverage.guard.test.ts` 4 passed、`listSortCoverage.guard.test.ts` 2 passed、`sortWiring.guard.test.ts` 4 passed；关联 9 文件 32 passed；`dialogCloseSemantics` / `listFailureClearsRows` / `reserveSelection` / `sortWiring` 4 文件 17 passed；`npm run typecheck`、`npm run lint`（全仓 `eslint . --max-warnings=0`）、变更文件 Prettier 检查全部 EXIT=0。
- 前端构建：`npm run build:prod`、`npm run build:embedded`、`npm run sync:embedded`、`npm run check:embedded` 全部 EXIT=0（嵌入 1074 文件、`.map=0`、入口 chunk `static/js/index-B3tmQCuV.js`）。
- 后端仅重建以嵌入新前端产物（无后端源码改动）：`cargo build -j 4` EXIT=0（1m03s），重启后 pid 7468，`/health` 返回 `code=200`、`status=UP`、`db=UP`、`redis=UP`；运行日志仅 3 条启动期预期 WARN，无运行期 WARN/ERROR。
- 运行态：`sublist-sort-check.mjs` 24/24 通过（`ok=true`、`failed=0`）；`page-loop-probe.mjs --selftest` 返回 `ok=true`（72 路由、10 组无重无漏、`sortRequired=15`）；8 条触达路由定向回归全部通过（`pages=8 signalPages=0 backendWarnError=0 dbErrors=0`，`/tool/gen sortReq=3`，其余 `sortReq=2`）。
- 详细记录、文件清单与提交/门禁/悬挂审计收尾见 `docs/optimization/quality-loop-b604-2026-12-18.md`。

## 14. b605 剩余已支持排序列前端接线补齐与我的登录重置排序

### 14.1 发现与方案

- 在 b604 之后重新逐页对账后端 `*_SORTABLE_COLUMNS` 与前端首张表的展示列，发现 7 个页面共 13 个后端已开放排序、前端展示列却未写 `sortable="custom"` 的漏网列：`monitor/alert`（`id`）、`monitor/logininfor`（`infoId`/`ipaddr`/`status`）、`monitor/logininfor/MyLoginPanel`（`ipaddr`）、`monitor/operlog`（`operId`/`title`/`businessType`/`operIp`/`status`）、`system/auditChange`（`action`）、`system/post`（`status`）、`system/user`（`loginDate`）。方案采用复用现有白名单参数、`applySortChange`、`useSortArrow` 与两态 `sort-orders`，不新增后端接口，不做本地排序。
- 横向检查手写重置页面时发现 `MyLoginPanel.vue` 的 `resetQuery()` 只写回 `queryParams.loginTime desc` 并 `handleQuery()`，没有同步 Element Plus 表格实例的排序态；Element Plus 的 `default-sort` 只在 `table-header` 挂载时读取一次（源码 `onMounted`），用户先点 `status` 排序再重置会留下 `status` 箭头/内部排序态，与数据实际按 `loginTime desc` 下发不一致；且原有 3 列未限制 `sort-orders`，可点出“无箭头但后端仍默认排序”的第三态。采用与 b604 六页同构的 `suppressSortChange` 闸 + 显式 `table.sort('loginTime','descending')` + 末尾单次 `handleQuery()`，并统一 `['descending', 'ascending']` 两态。

### 14.2 落地与横向检索

- 7 个页面/面板共 13 列补 `sortable="custom"` + `:sort-orders="['descending', 'ascending']"`；`MyLoginPanel.vue` 增加 `ref="myLoginTableRef"`、`useTemplateRef`、`suppressSortChange`，`resetQuery` 在屏蔽窗口内调用 `myLoginTableRef.value?.sort('loginTime', 'descending')` 并只 `handleQuery()` 一次，`handleSortChange` 首句 `if (suppressSortChange) return`。
- 横向检索四维：同一判据——全量后端 `SORTABLE_COLUMNS` 白名单与前端表头逐列核对，13 个漏网列全部补齐；白名单外展示列 `silentMinutes`、`loginLocation/browser/os/msg`、`id/rowPk`（auditChange 的 id 不在白名单）、`dept.deptName/loginIp` 显式锁为不可排；同一入口——`/monitor/alert/list`、`/monitor/logininfor/list`、`/monitor/operlog/list`、`/system/audit-change/list`、`/system/post/list`、`/system/user/list`、`/monitor/my-login/list` 均经真实登录 E2E 验证；同一渲染分支——`sortWiring.guard.test.ts` 与 `subListSortCoverage.guard.test.ts` 继续覆盖全部含排序表格的 `.vue`，新守卫 `sortColumnCompletion.guard.test.ts` 按首张表开标签精确锁定 7 页可排/不可排集合并锁定 MyLoginPanel 重置模式；共享工具调用方——`applySortChange` / `useSortArrow` 保持单点实现，`table.sort` 全部手写调用点均为“query 预写 + suppress 闸 + 末尾单次取数”模式（b604 6 页 + 本轮 MyLoginPanel）。
- E2E 辅助函数 `check(name, ok, detail)` 原写成 `{ name, ok: Boolean(ok), ...detail }`，当 `detail` 是带 `ok: true` 的检查结果时会覆盖失败条件；已横向改为 `{ name, ...detail, ok: Boolean(ok) }` 并同步修复 `sublist-sort-check.mjs`。`page-loop-probe.mjs` 的 `SORT_REQUIRED_ROUTES` 新增 5 条路由并扩至 20 条（`--selftest` 通过）。

### 14.3 验证结果

- 前端：`npm run typecheck`、`npm run lint`（全仓 `eslint . --max-warnings=0`）EXIT=0；目标 Vitest 10 文件 36 passed（含新守卫 2 passed、`subListSortCoverage` 4 passed、`listSortCoverage` 2 passed、`sortWiring` 4 passed、`MyLoginPanel` 5 passed、`operlog/archiveRace` 4 passed、`system/user` 目录 15 passed）；变更与新增文件 Prettier 检查通过。
- 构建与嵌入：`npm run build:prod`、`npm run build:embedded`、`npm run sync:embedded`、`npm run check:embedded` 全部 EXIT=0（嵌入 1074 文件、`.map=0`、入口 chunk `static/js/index-Xw1vSCTU.js`）。
- 后端：无源码改动，仅停旧 pid 7468 后 `cargo build -j 4` 重建嵌入产物 EXIT=0（1m13s），重启后 pid 32972，`/health` 返回 `code=200`、`status=UP`、`db=UP`、`redis=UP`；运行日志 4 条 WARN：3 条启动期预期 WARN（local 模式忽略 Redis 配置、GeoLite2 缺失、permission fail-closed 提示）+ 1 条 `sys_frontend_error` 批量写入慢 SQL（web-vitals 指标批次 1.75s），无运行期错误。
- 运行态：`sortable-completion-check.mjs` 16/16 通过、`failed=0`；`sublist-sort-check.mjs` 复跑 24/24 通过、`failed=0`；`page-loop-probe.mjs --selftest` 返回 `ok=true`（72 路由、10 组无重无漏、`sortRequired=20`）；6 条触达路由定向回归 `pages=6 signalPages=0 backendWarnError=0 dbErrors=0`（alert `sortReq=2`、logininfor `sortReq=3`、operlog/auditChange/post/user 各 `sortReq=2`）。
- 文档门禁、11 项手工守卫、悬挂审计与提交记录见 `docs/optimization/quality-loop-b605-2026-12-18.md` 第 5 节。

## 15. b606 写/测动作同步在途闸与配置加载失败闸

### 15.1 发现与方案

- 对比 `aiConfig` 与 `uploadConfig`：后者测试按钮已有 `:disabled="!loaded"` + `onTest` 的 `loaded` 早退，前者两者都无；两页 `onSave/onTest` 都只有 `saving/testing = true`，没有同步早退，同拍连点/程序化触发可并发提交。方案取“按钮禁用 + 处理器同步早退”双层防守（仅 `:loading` 是下一帧反馈；仅 `:disabled` 不是函数边界）。
- `monitor/ip-location` 在 `getIpLocationConfig()` 失败或 `status.configAvailable=false` 后仍可打开配置/立即更新，且 `loadConfig()` 在无 `data` 时此前返回 `true`：默认表单保存会覆盖真实更新源/自动更新开关。方案取 `configLoaded`（服务端配置确实读到）与 `configAvailable` 合成 `configReady`，模板与所有配置入口统一同闸；无 `data` 也置未读到并返回 `false`。
- 静态扫描全部 `<el-button :loading="GATE">` 处理器，发现 23 个 Vue 的写/批量/清理/提交动作缺同步早退。方案取“逐点补 `if (GATE.value) return` + 新守卫自动派生按钮 loading 闸”，不维护函数名清单；只读加载器/预览与上游/别名闸逐条豁免并校验豁免键仍被观测到。

### 15.2 落地与横向检索

- 配置闸：`aiConfig/index.vue` 测试按钮加 `:disabled="!loaded"`、`onSave/onTest` 加同步早退与 `loaded` 早退；`uploadConfig/index.vue` `onSave/onTest` 加同步早退；`ip-location/index.vue` 增 `configLoaded/configReady`，`loadConfig()` 无 data 返回 false，`handleUpdate/confirmUpdate/handleOpenConfig/submitConfig` 与两个按钮统一过闸。
- 动作闸：`UserPrefsDialog`、`flow/designer`、`report/dataset`、`system/flow`、`notice-center`、`role/selectUser`、`role/DataScopeDialog`、`tenant`、`backup`、`webHook/log`、`user/profile/{msgPref,totp,userAvatar}`、`monitor/{frontendError,job/log,operlog,observability}`、`tool/{http-debugger,recording,reportBoard}` 等 23 个 Vue 的写动作处理器补齐函数首部同步早退，并同步修正旧注释里“靠 :loading 挡住”的过时表述。
- 横向检索四维：同一判据——全仓 180+ Vue 按模板 `:loading` 绑定自动扫描，`GATE.value = true` 前必须有早于首个 `await` 的 `if (...GATE.value...) return`，真实树 0 违规；同一入口——`aiConfig`/`uploadConfig`/`ipLocation` 配置失败态与连点行为由单测 + 真实运行态路由拦截 E2E 双覆盖；同一渲染分支——守卫按数据流出口派生，不维护页面白名单，豁免表逐条写理由且断言仍被源码观测到（过期豁免即红）；共享工具调用方——未改共享请求/弹窗/排序工具，新守卫复用 `maskVueSource`/`templateRegion`/`scanFunctionRanges`，既有 `busyGateOrder`/`outboundSyncGate`/`submitGuard`/`confirmReentrancy` 复跑通过。
- 测试脚本：新增 `buttonActionGate.guard.test.ts` 与 `config-load-gate-check.mjs`（8 项断言）；补充 3 个页面测试共 9 个行为断言；`RUN-RECIPE.md` 增 3.152 节。

### 15.3 验证结果

- 前端：守卫合成与真实树 3 passed；目标 4 文件 31 passed；关联 36 文件 216 passed；`npm run typecheck`、`npm run lint`（全仓 `eslint . --max-warnings=0`）、变更与新增文件 Prettier 检查全部 EXIT=0。
- 构建与嵌入：`npm run build:prod`、`npm run build:embedded`、`npm run sync:embedded`、`npm run check:embedded` 全部 EXIT=0（嵌入 1074 文件、`.map=0`、入口 chunk `static/js/index-C40m6IDp.js`）。
- 后端：无后端源码改动，仅停旧 pid 32972 后 `cargo build -j 4` 重建嵌入产物 EXIT=0（1m40s），重启后 pid 10336，`/health` 返回 `code=200`、`status=UP`、`db=UP`、`redis=UP`；运行日志 183 行中仅 3 条启动期预期 WARN，无运行期 WARN/ERROR。`cargo clippy --lib` 早前 EXIT=0 无 warning。
- 运行态：`config-load-gate-check.mjs` 8/8 通过、`failed=0`；`page-loop-probe.mjs` 改动面 22 条路由 `pages=22 signalPages=0 backendWarnError=0 dbErrors=0`；未执行全量测试。
- 详细记录、文件清单与提交/门禁/悬挂审计收尾见 `docs/optimization/quality-loop-b606-2026-12-18.md`。

## 16. b607 全链路核查优化方案与确认框封装/直接 request 守卫补盲

### 16.1 发现、方案比较与全链路核查

- 逐 69 张实体表（`stepby-axum/src/entity/*.rs`）与逐 135 个前端视图（`stepby-vue/src/views/**/*.vue`）重新用当前源码解析并生成逐表逐界面操作级记录；开源/专业后台对标覆盖账号权限、多租户组织、认证集成、审计合规、运维监控、代码生成低代码、列表检索、操作安全反馈、消息通知、导入导出、高风险企业特性 11 个能力域。完整方案、69 表逐表记录、135 视图逐界面记录、对标结论与 P0/P1/P2 优先级见 `docs/optimization/admin-console-audit-2026-12-18-b607.md`。
- 本轮新发现缺陷族：`confirmAction(...)` 统一确认封装与直接 `request({ method: post/put/delete })` 出网不在原 `confirmActionGate.guard.test.ts` 采集面内，导致 7 处行动作「确认后请求在途可再次弹框并重复写」且行按钮无 loading：租户管理删除/恢复/导出、租户自建导航删除、租户域名面板验证/设主/删除（验证无确认框且无 loading）、AI 面板历史删除。
- 方案比较：仅加 `confirmAction` 延时锁会吞掉第二个独立动作且不覆盖裸 `request()` 与无确认框验证接口；仅补按钮 `loading` 在首次渲染前同步占位不成立；采用「扩展守卫采集面识别 `confirmAction` 与 `@/utils/request` 默认导入 + 受影响行动作统一接入 `useRowActionGuard` 同步 Set 占位/按行 loading + 行为测试」。

### 16.2 落地与横向检索

- `stepby-vue/src/utils/confirmActionGate.guard.test.ts`：`DIALOG` 增加 `confirmAction` 备选，新增 `REQUEST_IMPORT_RE` 识别 `@/utils/request` 默认导入并加入 `apiBindings`；新增 ⑬ 合成用例验证未占闸 `confirmAction + request DELETE` 报 1 处并点名 `request`，仅本地清理不误报、接入 `useRowActionGuard` 为 0。
- `stepby-vue/src/views/system/tenant/TenantDomainPanel.vue`：`handleVerify`（确认回调 `async () => true`）、`handleSetPrimary`、`handleDelete` 与 `handleStatusChange` 共享 `domainId` 行级闸 `useRowActionGuard`；验证/设主/删除三按钮补 `:loading="statusLoadingIds.includes(row.domainId)"`。
- `stepby-vue/src/views/system/tenant/index.vue`：删除/恢复/导出改为 `await guarded(row.tenantId, () => confirmAction(...), async () => {...})` 包住确认+请求全程；删除/恢复按钮补 `:loading="statusLoadingIds.includes(row.tenantId)"`；导出保留 `exportingIds` 且 finally 清理。
- `stepby-vue/src/views/system/tenant/nav/index.vue`：新增 `useRowActionGuard<number>()` 与 `deletingIds`/`guardDelete`，删除按钮补 `:loading="deletingIds.includes(row.l3Id)"`。
- `stepby-vue/src/views/ai/panel/index.vue`：新增 `useRowActionGuard<number>()` 与 `removingHistoryIds`，历史删除走 `guardHistoryRemove` 并补按钮 loading。
- 横向检索：全仓 `confirmAction(` 调用点与 Vue 内直接 `request` 写请求逐处核对，其余站点均已有 guard/同步占位或仅本地状态切换；真实树确认框/直接 request 守卫采集面由 67 处扩至 85 处（守卫单一实现 72、函数内同步占位 12、调用者反查 1），违规 0。后端与接口契约未改。

### 16.3 验证结果

- 新增/扩展测试：新增 `tenantRowActionGate.test.ts`（4 tests）与 `aiPanelRowActionGate.test.ts`（1 test），扩展 `confirmActionGate.guard.test.ts`（14 tests）与 `capabilityGuard.test.ts`（11 tests）；最终目标 12 个测试文件 76 passed、0 failed。`npm run typecheck`、`npm run lint`（`eslint . --max-warnings=0`）、8 个变更/新增文件 Prettier `--check` 全部 EXIT=0。
- 构建与嵌入：`npm run build:prod`、`npm run build:embedded`、`npm run sync:embedded`、`npm run check:embedded` 全部 EXIT=0（嵌入 1074 文件、`.map=0`、入口 chunk `static/js/index-CepVsyHj.js`）；后端无源码改动，仅停旧 pid 10336 后 `cargo build -j 4` 重建嵌入产物 EXIT=0（1m33s），重启后 pid 7536，`/health` 返回 `code=200`、`status=UP`、`db=UP`、`redis=UP`，日志仅 3 条启动期预期 WARN，无运行期 WARN/ERROR。
- 运行态：`page-loop-probe.mjs --routes=/system/tenant,/tenant-space/my-domain,/tenant-space/my-nav` EXIT=0，`pages=3 signalPages=0 backendWarnError=0 dbErrors=0`；本轮未执行全量测试。
- 详细记录、文件清单、文档门禁与悬挂审计收尾见 `docs/optimization/admin-console-audit-2026-12-18-b607.md`。

## 17. b608 全链路核查优化方案与直接下载/打包/生成动作同步闸补盲

### 17.1 发现、方案比较与全链路核查

- 逐 69 张实体表与逐 135 个前端视图重新以当前源码解析生成逐表逐界面操作级记录；开源/专业后台对标覆盖 11 个能力域（账号权限、多租户组织、认证集成、审计合规、运维监控、代码生成低代码、列表检索、操作安全反馈、消息通知、导入导出、高风险企业特性）。完整方案、69 表逐表记录、135 视图逐界面记录、对标结论与 P0/P1/P2 优先级见 `docs/optimization/admin-console-audit-2026-12-18-b608.md`。
- 本轮新发现缺陷族：既有 `exportReentry.guard.test.ts` 只登记 11 处 xlsx 导出 handler，5 个直接下载/打包/生成站点漏在同步重入闸采集面外——`tool/gen/index.vue` 单表/批量生成 ZIP 两个按钮无同步闸与 loading；`system/backup/index.vue` 行下载无早退；`system/file/index.vue` 行下载无占闸与 loading；`monitor/operlog/index.vue` 归档下载无行级闸与 loading；`components/ExcelImportDialog/index.vue` 模板下载无占闸与 loading。同拍双击会并发重复模板渲染、流式下载 GB 级备份或重复落盘。
- 方案比较：仅给 `download/downloadPlugin` 原语加全局锁会错误串行不同行独立下载且不防重复落盘，否决；仅靠全屏 loading/`:loading` 在首次渲染前同拍双击仍穿透，否决；采用既有范式——行级下载接入 `useRowActionGuard`（同步 Set 占位 + `runningIds` 驱动行 loading），单动作下载用 ref 同步早退闸 + 按钮 loading，并新增独立守卫与行为测试。

### 17.2 落地与横向检索

- `stepby-vue/src/views/tool/gen/index.vue`：新增 `genLoading` 同步早退闸，单表/批量生成 `.then/.catch/.finally(finish)` 收尾，工具栏与行内按钮共享 `:loading="genLoading"`。
- `stepby-vue/src/views/system/backup/index.vue`：行下载改用 `useRowActionGuard<number>`（`runningIds` 别名 `downloadingIds` 驱动既有行 loading），`handleDownload` 经 `guardDownload` 包住 `downloadBackup`。
- `stepby-vue/src/views/system/file/index.vue`：新增 `useRowActionGuard<string>`（`downloadingNames`）行级下载闸与行按钮 loading；批量 ZIP 的 `batchDownloading` 同步闸保持不变。
- `stepby-vue/src/views/monitor/operlog/index.vue`：新增 `useRowActionGuard<number>`（`archiveDownloadingIds`）行级归档下载闸与按钮 loading，`downloadArchiveFile` + `saveHttpBlob` 在 action 内执行，失败仅 DEV 留痕。
- `stepby-vue/src/components/ExcelImportDialog/index.vue`：新增 `templateDownloading` 同步早退闸，模板按钮绑定 loading，`.finally` 与同步异常路径复位，不影响上传/abort 生命周期。
- 横向检索：全仓扫描直接下载/打包/生成 handler 与模板按钮；其余 11 处 xlsx 导出已有 `exportReentry` 守卫，`useCrudTable` 导出有 `exportLoading`，文件批量 ZIP 有 `batchDownloading` 且服务端有 64MB/100 文件资源闸；本地生成/打印不重复出网。新增 `stepby-vue/src/utils/downloadActionGate.guard.test.ts` 固化 5 处承诺站点与逐站点摘闸变异必红；扩展 4 个页面行为/守卫测试。后端与接口契约未改。

### 17.3 验证结果

- 目标 10 个相关测试文件 84 passed、0 failed；`npm run typecheck`、`npm run lint`、10 个变更/新增文件 Prettier `--check` 全部 EXIT=0。
- `build:prod`、`build:embedded`、`sync:embedded`、`check:embedded` 全部 EXIT=0（嵌入 1074 文件、`.map=0`、入口 chunk `static/js/index-nRlMygsO.js`）；后端无源码改动，停旧 pid 7536 后 `cargo build -j 4` 重建嵌入 EXIT=0（1m22s），重启 pid 28044，`/health` 全 UP，日志仅 3 条启动期预期 WARN。
- 运行态 `page-loop-probe.mjs --routes=/system/file,/system/log/operlog,/monitor/backup,/tool/gen` EXIT=0，`pages=4 signalPages=0 backendWarnError=0 dbErrors=0`；本轮未执行全量测试。
- 详细记录、文件清单、文档门禁与悬挂审计收尾见 `docs/optimization/admin-console-audit-2026-12-18-b608.md`。

## 18. b609 全链路核查优化方案与异步详情/重试/只读导航竞态治理

### 18.1 发现、方案比较与全链路核查

- 逐 69 张实体表与逐 135 个前端视图重新以当前源码解析生成逐表逐界面操作级记录；开源/专业后台对标覆盖 11 个能力域（账号权限、多租户组织、认证集成、审计合规、运维监控、代码生成低代码、列表检索、操作安全反馈、消息通知、导入导出、高风险企业特性）。完整方案、69 表逐表记录、135 视图逐界面记录、对标结论与 P0/P1/P2 优先级见 `docs/optimization/admin-console-audit-2026-12-18-b609.md`。
- 未完成项复核：b608 的 5 处下载/打包/生成同步闸、守卫与行为测试、文档门禁、悬挂归档与三仓 clean 均已真实落地，生产源码 `TODO/FIXME/HACK/XXX` 扫描为 0，无遗留未完成任务。
- 本轮新发现缺陷族：异步详情/重试与只读导航存在同步闸/就绪态/生命周期盲区。`tool/gen/editTable.vue` 初始与重试加载期间 `loadFailed=false` 且 `v-else` 直接渲染可编辑空表单，重试按钮无 loading/同步闸，旧失败返回可把已成功加载的表单重新置入失败态；`system/task/index.vue` 的 `handleViewRecording` 按钮使用表达式型 `:loading="refLoadingId === row.taskId"` 漏在旧 `buttonActionGate` 裸标识符采集面外，同拍双击/连点不同行重复请求且离页/失活后迟到响应仍 `router.push`；`genInfoForm.getMenuTreeselect`、`user/profile/index.getUser`、`profile/msgPref.load`、`aiConfig.load`、`uploadConfig.load` 重试入口无 loading + 同步单飞；`system/tenant/index.vue` 的 `handleExport` 手写 `exportingIds` 数组与同步 `guarded` 不同源。
- 方案比较：仅模板加 loading 仍露空表单或同拍穿透，否决；仅 catch 阻断/仅单飞不处理离页，否决；采用拆 `detailLoading`/`detailLoaded` 未就绪整卡加载态 + `submitForm` 纵深拒绝 + 最新票据 + 卸载作废，任务页同步早退 + 最新票据 + `useAliveGuard`/`onDeactivated`，重试族统一补 `:loading` 与首行同步早退，并扩展守卫采集表达式型 loading；租户导出迁至独立 `useRowActionGuard`。

### 18.2 落地与横向检索

- `stepby-vue/src/views/tool/gen/editTable.vue`：`detailLoading`/`detailLoaded` 双态、加载卡、重试按钮 loading 与同步早退、`createLatestGuard`、`submitForm` 未就绪拒绝、卸载作废票据、Sortable 监听改为 `[detailLoaded, activeName]`。
- `stepby-vue/src/views/system/task/index.vue`：`handleViewRecording` 首行同步闸、最新票据、`useAliveGuard` 存活校验、`onDeactivated` 作废并清空 loading、finally 仅当前票据复位。
- `genInfoForm.vue`、`user/profile/index.vue`、`profile/msgPref.vue`、`aiConfig/index.vue`、`uploadConfig/index.vue`：重试按钮补 `:loading`，加载函数首行同步早退，失败提示保留至成功响应再清除；`msgPref` 初始 loading 改 false。
- `buttonActionGate.guard.test.ts`：扩展表达式型 `:loading` 采集与同步早退校验，新增缺闸判红、正确早退、派生 `runningIds` 与清理赋值不误报合成用例；`system/tenant/index.vue` 导出手写数组迁至 `useRowActionGuard<number>` + `guardedExport`。
- 横向检索：全仓模板非裸 `:loading` 表达式、异步读写处理器、`loadFailed` 页面与重试按钮逐处核对；除本轮站点外其余由 `useRowActionGuard.runningIds` 派生或已有 `loading/loaded` 闸、latest-ticket；`loadFailed` 无票据页面中六个站点已补齐，未发现第三处未就绪可编辑写路径。后端与接口契约未改。

### 18.3 验证结果

- 新增 `editTable.loadGate.test.ts`、`taskReplayRef.test.ts`，扩展 `msgPref.test.ts` 与 `buttonActionGate.guard.test.ts`；目标/影响面 12 个测试文件 75 passed、0 failed；`npm run typecheck`、`npm run lint`、12 个变更/新增文件 Prettier `--check` 全部 EXIT=0。
- `build:prod`、`build:embedded`、`sync:embedded`、`check:embedded` 全部 EXIT=0（嵌入 1074 文件、`.map=0`、入口 chunk `static/js/index-iqwEHGs5.js`）；后端无源码改动，停旧 pid 28044 后 `cargo build` 重建嵌入 EXIT=0（1m16s），重启 pid 19880，`/health` 全 UP，b609 日志仅 3 条启动期预期 WARN。
- 运行态 `page-loop-probe.mjs` 变化面 6 路由 EXIT=0（`pages=6 signalPages=0 backendWarnError=0 dbErrors=0`），隐藏编辑页 `/tool/gen-edit/index/8` 单独探针 EXIT=0（`btn=23 tables=1 rows=19 sig=0 backendWarnError=0 dbErrors=0`）；静态审计三项均 EXIT=0（151/151 可达、孤儿 0、断链 0；前端 175 键/301 引用点命中 535 有效键；OpenAPI 331/427/378、基线欠账 93 无扩大）；本轮未执行全量测试。
- 详细记录、文件清单、文档门禁与悬挂审计收尾见 `docs/optimization/admin-console-audit-2026-12-18-b609.md`。

## 19. b610 全链路核查优化方案与重试/刷新加载器单飞、中间层卸载票据治理

### 19.1 发现、方案比较与全链路核查

- 逐 69 张实体表与逐 135 个前端视图重新以当前源码解析生成逐表逐界面操作级记录；新增第 5 节「前端→数据库全部中间层代码与逻辑专项核查」，逐层覆盖前端请求拦截器、API 模块、上传下载/WebSocket/跨标签页、组合式取数原语、路由权限与 store，以及后端 router/middleware/handler/service/repository/entity 与 DB/shared_store。完整方案、69 表逐表记录、135 视图逐界面记录、中间层专项、11 能力域对标与 P0/P1/P2 优先级见 `docs/optimization/admin-console-audit-2026-12-18-b610.md`。
- 未完成项复核：b609 的详情就绪闸、重试单飞、表达式型 loading 守卫、文档门禁、悬挂归档与三仓 clean 均已真实落地，生产源码 `TODO/FIXME/HACK/XXX` 扫描为 0，无遗留未完成任务。
- 本轮新发现缺陷族：① 重试/刷新/局部加载器缺少同步单飞与最新票据：`tool/reportBoard` 的 `loadPage`/`refreshData`、`system/tenant` 的 `loadPackageOptions`/能力位重试、`tenant/nav` 的 `loadTenantOptions`/`loadAll`、`tenant/domain` 的 `loadTenantOptions`、`TenantDomainPanel` 刷新、`profile/totp`、`profile/patToken`、`user/view`、`system/config` 锁定清单、`system/dataRule` 角色候选、`dict/data` 类型候选、`system/user` 字段隐藏集、`system/recycle` 分类加载均缺同步闸或票据，旧失败可覆盖新成功、清空新选项或让表格/提交不可用。② 中间层：`composables/useEchartsWidget.ts` 卸载只置 `disposed` 未作废票据，迟到响应仍写状态；`composables/useWidgetLoad.ts` 无作用域销毁作废。
- 方案比较：只在 loader 首行加 loading 早退会挡住切套餐/切租户/打开另一详情对象/换看板，否决；只加 `:loading` 同步穿透且旧失败仍覆盖新成功，否决；采用每页独立 `createLatestGuard` 票据 + 所有落地/catch/finally 判票 + 用户按钮走同步单飞包装器（`refreshUser`/`retryCapabilities`/`reloadAll`/`retryLoad`/`reloadList`），切换目标/身份直接调内层 loader 作废旧请求；中间层在 `onBeforeUnmount`/`onScopeDispose` 作废票据。

### 19.2 落地与横向检索

- `stepby-vue/src/views/tool/reportBoard/index.vue`：`loadPageGuard` + `loading` 同步早退 + 票据判活，失败清理补齐 `sources/boards/active/config`；`refreshUser` 同步单飞包装 + `refreshing` loading；`resetSnapshots` 作废刷新票据并复位 `refreshing`；卸载作废两个 guard。
- `stepby-vue/src/views/system/tenant/index.vue`：`packageOptionsGuard` + 同步 loading + 重试按钮 loading；能力位新增 `retryCapabilities` 同步单飞包装并绑 `capabilityLoading`，切换套餐仍直调 `loadCapabilities`。
- `tenant/nav/index.vue`：`tenantOptionsGuard` + 同步 loading；`reloadAll` 同步单飞包装替换刷新/失败重试并绑 loading，`onTenantSwitch` 仍直调 `loadAll`。
- `tenant/domain/index.vue`：`tenantOptionsGuard` + 同步 loading + 重试按钮 loading；`TenantDomainPanel.vue`：`reloadList` 包装替换刷新/ListEmpty 重试，`watch(tenantId)` 仍直调 `loadList`。
- `profile/totp.vue`：`statusLoadGuard` + `statusLoading` + 判票 + 重试 loading；`profile/patToken.vue`：`loadScopes` 首行同步早退 + 重试 loading；`user/view.vue`：`retryLoad` 同步单飞包装 + 重试 loading，`open(userB)` 仍直调 `load`。
- `system/config/index.vue`：`lockedKeysGuard` + 状态机同步早退 + 判票；`system/dataRule/index.vue`：`rolesGuard` + 同步早退 + 判票；`system/dict/data.vue`：`typeOptionsGuard` + async try/finally + 判票 + 重试 loading；`system/user/index.vue`：`fieldHiddenGuard` + `fieldHiddenLoading` + 同步早退/判票 + 重试 loading；`system/recycle/index.vue`：`categoryGuard` + `categoryLoading` + 同步早退/判票 + 重试 loading。
- `src/composables/useEchartsWidget.ts`：`onBeforeUnmount` 追加 `guard.invalidate()`；`src/composables/useWidgetLoad.ts`：`getCurrentScope()` 保护下注册 `onScopeDispose(() => guard.invalidate())`。
- 新增 `src/views/system/retryLoaderGuard.b610.guard.test.ts`（16 tests）逐文件守卫 15 个改动文件；扩展 `useEchartsWidget.test.ts`/`useWidgetLoad.test.ts` 各 2 个迟到成功/失败行为用例；扩展 `buttonActionGate.guard.test.ts` 豁免表逐条写明直入理由。
- 横向检索：全仓失败重试按钮、手动刷新按钮、局部 loader 与中间层取数原语逐项核对；其余页面已有 latest-ticket 或仅展示态，未发现第三类未就绪写路径；后端与接口契约未改。

### 19.3 验证结果

- 目标/影响面 21 个测试文件 143 passed、0 failed；`npm run typecheck`、`npm run lint`、全部变更/新增文件 Prettier `--check` 全部 EXIT=0。
- `build:prod`、`build:embedded`、`sync:embedded`、`check:embedded` 全部 EXIT=0（嵌入 1074 文件、`.map=0`、入口 chunk `static/js/index-B1eUbGua.js`）；后端无源码改动，停旧 pid 19880 后 `cargo build` 重建嵌入 EXIT=0（1m33s），重启 pid 9708，`/health` 全 UP，b610 日志 110 行仅 3 条启动期预期 WARN。
- 运行态 `page-loop-probe.mjs` 变化面 11 路由 EXIT=0（`pages=11 signalPages=0 backendWarnError=0 dbErrors=0`）；静态审计三项均 EXIT=0（151/151 可达、孤儿 0、断链 0；前端 175 键/301 引用点命中 535 有效键；OpenAPI 331/427/378、基线欠账 93 无扩大）；本轮未执行全量测试。
- 详细记录、文件清单、文档门禁与悬挂审计收尾见 `docs/optimization/admin-console-audit-2026-12-18-b610.md`。

## 20. b611 全链路核查优化方案与授权树暂存、支路票据、重试加载器竞态治理

### 20.1 发现、方案比较与全链路核查

- 逐 69 张实体表与逐 135 个前端视图重新以当前源码解析生成逐表逐界面操作级记录；第 5 节继续覆盖「前端→数据库全部中间层代码与逻辑专项核查」，逐层核对请求层/API 模块/上传下载/WebSocket/跨标签页/组合式取数原语/路由权限与 store，以及后端 router/middleware/handler/service/repository/entity 与 DB/shared_store。完整方案、69 表逐表记录、135 视图逐界面记录、中间层专项、11 能力域对标与 P0/P1/P2 优先级见 `docs/optimization/admin-console-audit-2026-12-18-b611.md`。
- 未完成项复核：b610 的重试/刷新加载器单飞、中间层卸载票据、嵌入构建、探针、文档门禁、悬挂归档与三仓 clean 均已真实落地，生产源码 `TODO/FIXME/HACK/XXX` 扫描为 0，无遗留未完成任务。
- 本轮新发现缺陷族：① 角色/菜单授权树旧票覆盖：`system/role/index.vue` 的 `getMenuTreeselect`/`getRoleMenuTreeselect`/`getDeptTree` 与 `system/menu/index.vue` 的 `getTreeselect` 在响应回调直接写响应式 `menuOptions/deptOptions`，判票发生在调用方之后；连点修改 A→B 且 A 树响应后到时，B 弹窗被换成 A 的授权树，保存会把 A 的菜单/部门授权写给 B（高风险授权串写）。② 支路 loader 绕过主票据：`monitor/health` 的 `loadMetrics`/`loadDbPool` 在 `healthGuard` 判票前写状态；`monitor/ip-location` 的 `loadStatus`/`loadConfig` 无票据，首屏/刷新/重载/保存后重取可并发，旧失败覆盖新状态。③ 重试/切换加载器竞态：`report/designer` 列表/数据集/布局无票据，旧失败覆盖新成功、旧布局覆盖新画布或提前关 loading；`monitor/job/log` 深链初始化取任务失败/任务已删时从不结束 `loading`，骨架永久盖住失败态，重试连点无单飞；`monitor/logtail` 的 `loadFiles`、`profile/oauth`、`profile/ssoGrants`、`user/authRole` 重试缺同步单飞/票据，旧失败可清空新成功。④ 预存静态守卫欠账：`tool/reportBoard.refreshData` 外层 `try/finally` 缺 catch；`unhandledPromise.guard` 对 `system/file/index.vue` 的豁免在 b591 改多行后已失效（陈旧豁免导致守卫红）。
- 方案比较：授权树采用「响应只写 pending 暂存 + 调用方在 `detailGuard` 判票通过后一次性落地响应式树」，只补判票不改加载器仍会在判票前污染共享 ref，只加 loading 早退会挡切换角色/菜单，否决；支路 loader 采用「共享主票据/独立票据贯穿 load 全程，成功/catch/finally 逐处判活」，仅主链路判票无法拦住支路写状态，否决；重试 loader 采用「`createLatestGuard` 最新票据 + 全出口判活 + 用户重试入口同步单飞」，切换目标仍直入内层 loader 作废旧请求；`report/designer` 列表/数据集不能用同步早退（新建/删除后要重载），只用最新票据；`job/log` 修 loading 初值与失败/空负载收口并用 `loading` 同步单飞。

### 20.2 落地与横向检索

- `stepby-vue/src/views/system/role/index.vue`：新增 `pendingMenuOptions`/`pendingDeptOptions` 暂存；三棵树加载器成功只写 pending，catch 不清响应式树；`handleAdd`/`handleUpdate`/`handleDataScope` 在 `detailGuard.isCurrent(ticket)` 判票后落地 `menuOptions/deptOptions` 并置 `*TreeLoaded`；新增/修改/数据权限弹窗不再被旧票换树。
- `stepby-vue/src/views/system/menu/index.vue`：新增 `pendingMenuTree`；`getTreeselect` 不再直接清空/写入 `menuOptions`；`handleAdd`/`handleUpdate` 判票后落地；`handleUpdate` 失败分支判票后再弹错并跳过 `getMenu`。
- `stepby-vue/src/views/monitor/health/index.vue`：`loadMetrics(ticket)`/`loadDbPool(ticket)` 接收主票据，成功写状态与 catch 置不可用前均判活，`loadHealth` 传同一 `ticket`。
- `stepby-vue/src/views/monitor/ip-location/index.vue`：新增 `statusGuard`/`configGuard`；两加载器全出口（含 finally）判活；`handleRefresh` 统一取两路票据，被后起加载/保存重取接管时静默退出不抢报成功/错误。
- `stepby-vue/src/views/report/designer/index.vue`：新增 `dashboardsGuard`/`datasetsGuard`/`layoutGuard`；三加载器成功/catch/finally 判活，`loadLayout` 保留 `selectedId !== id` 与 `loadEditingColumns` 后二次判活；清空选择时作废 `layoutGuard` 并复位 `loadingLayout`。
- `stepby-vue/src/views/monitor/job/log.vue`：`loading` 初值 false；`initPage` 改 async + `initGuard` + 首行同步单飞；任务已删（data:null）与 catch 分支均清列表/总数、`loadError=true`、`loading=false` 结束骨架；成功移交 `getList` 由列表票据复位。
- `stepby-vue/src/views/monitor/logtail/index.vue`、`profile/oauth.vue`、`profile/ssoGrants.vue`、`user/authRole.vue`：统一 `loading` 初值 false + 首行同步单飞 + `createLatestGuard` 最新票据全出口判活；`authRole` 非法参数分支作废票据并落 loading=false，`nextTick` 回填判活。
- `stepby-vue/src/views/tool/reportBoard/index.vue`：`refreshData` 外层 `try/finally` 补 catch 收口意外拒绝；`src/utils/unhandledPromise.guard.test.ts` 移除 `system/file/index.vue` 陈旧豁免并注明重新定性条件。
- 新增 `src/views/b611LoaderRace.guard.test.ts`（8 tests）静态钉住 10 个生产视图与 3 个重试面板单飞；扩展 `healthPage.test.ts`、`ipLocationPage.test.ts`、`designerPage.test.ts`、`authRolePage.test.ts`；新增 `jobLogInit.b611.test.ts`（3 tests）、`logtailLoadFiles.b611.test.ts`（1 test）、`oauthSsoRetry.b611.test.ts`（2 tests）。
- 横向检索：复扫全仓异步处理器、重试/刷新 loader、watch/onMounted 加载器与未实现占位；核对 server/cache/observability/aiHistory/dept 等已有票据/闸保持；未发现第三类未修路径，后端与接口契约未改。

### 20.3 验证结果

- 目标/影响面 25 个测试文件 180 passed、0 failed；`npm run typecheck`、`npm run lint`、全部变更/新增文件 Prettier `--write` 全部 EXIT=0。
- `build:prod`、`build:embedded`、`sync:embedded`、`check:embedded` 全部 EXIT=0（嵌入 1074 文件、`.map=0`、入口 chunk `static/js/index-Dqk559sr.js`）；后端无源码改动，停旧 pid 9708 后 `cargo build` 重建嵌入 EXIT=0（34.07s），重启 pid 26688，`/health` 全 UP，b611 日志 152 行仅 3 条启动期预期 WARN，无运行期 WARN/ERROR。
- 运行态 `page-loop-probe.mjs` 变化面 11 路由（`/system/role,/system/menu,/monitor/health,/monitor/ip-location,/system/reportDashboard,/monitor/job-log/index/1,/monitor/logtail,/user/profile/oauth,/user/profile/ssoGrants,/system/user-auth/role/2,/tool/reportBoard`）EXIT=0（`pages=11 signalPages=0 backendWarnError=0 dbErrors=0`）；另做定向浏览器烟测验证角色修改弹窗授权树可见、菜单新增弹窗可用、大屏管理切设计态加载设计器、任务不存在深链结束骨架，`pageErrors=0` 且无业务 console 错误；本轮未执行全量测试。
- 静态审计三项均 EXIT=0（151/151 可达、孤儿 0、断链 0；前端 175 键/301 引用点命中 535 有效键；OpenAPI 331/427/378、基线欠账 93 无扩大）。
- 详细记录、文件清单、文档门禁与悬挂审计收尾见 `docs/optimization/admin-console-audit-2026-12-18-b611.md`。

## 21. b612 全链路核查优化方案与弹窗状态机、分支树/映射加载、锁屏双通道竞态治理

### 21.1 发现、方案比较与全链路核查

- 逐 69 张实体表与逐 135 个前端视图重新以当前源码解析生成逐表逐界面操作级记录；第 5 节继续覆盖「前端→数据库全部中间层代码与逻辑专项核查」，逐层核对请求层/API 模块/上传下载/WebSocket/跨标签页/组合式取数原语/路由权限与 store，以及后端 router/middleware/handler/service/repository/entity 与 DB/shared_store。完整方案、69 表逐表记录、135 视图逐界面记录、中间层专项、11 能力域对标与优先级排序见 `docs/optimization/admin-console-audit-2026-12-18-b612.md`。
- 未完成项复核：b611 的授权树 pending 暂存、健康/IP 库支路票据、报表设计器三票据、调度日志深链失败收口、重试加载器单飞、`reportBoard` 外层拒绝收口、嵌入构建、探针、文档门禁、悬挂归档与三仓 clean 均已真实落地；生产源码 `TODO/FIXME/HACK/XXX` 扫描为 0，无遗留未完成任务。
- 本轮新发现缺陷族：① 审计合规报告弹窗迟到响应重开：`monitor/operlog/index.vue` 的 `loadComplianceReport` 同时被工具栏打开与弹窗内刷新调用，成功回调无条件 `complianceVisible=true`；用户关闭弹窗后刷新响应迟到会把弹窗重新打开，且无同步单飞/票据，连点并发多轮。② 用户管理页部门树刷新/重试竞态与旧失败覆盖：`system/user/index.vue` 的 `getDeptTree` 由首屏、TreePanel 刷新、失败重试三入口触达，无同步闸/票据；旧失败迟到在新成功之后把 `treeError` 重新置 true 盖成加载失败，刷新按钮与树区无加载反馈。③ 告警规则页展示渠道映射加载与重试竞态：`monitor/alert/index.vue` 的 `loadDisplayChannels` 由列表 watch 与失败提示条重试触达，无 loading 单飞/票据，重叠并发且旧失败可在新成功清掉提示条后重新点亮。④ 锁屏退出/解锁双通道竞态：`lock.vue` 的 `goLogin` 无同步在途闸，连点并发两次 `logOut` 与会话广播；解锁请求在飞时点退出，迟到解锁响应仍 `router.replace(lockPath)` 把已退出会话跳回锁屏路径。⑤ 录制快捷命令管理弹窗未处理拒绝与并发覆盖：`components/RecordingCommandManager/index.vue` 的 `onOpen` 把 `await store.load(true)` 放在 try 外（失败逸出 `@open` 并跳过录制下拉），重复打开并发请求、旧响应覆盖新列表。
- 方案比较：合规报告采用「同步单飞 + 最新票据 + `complianceOpenPending` 登记打开意图 + 刷新入口只更新不改 `complianceVisible`」——只加 loading 早退仍会在关闭后重开，只删 `visible=true` 会让工具栏首次打开失效，均否决；部门树采用「`deptTreeLoading` 同步单飞 + `deptTreeGuard` 全出口判活 + `refreshDeptTree` 在途早退不重复失效缓存 + TreePanel 默认 false 的可选 `loading` prop」；渠道映射采用「`displayChannelsLoading` 同步单飞 + `displayChannelsGuard` 全出口判活 + 重试按钮 `:loading`」；锁屏采用「视图内 `loggingOut` 同步闸 + 解锁/退出双向互斥 + 输入/解锁/退出按钮禁用与 loading」而非改全局 `user.logOut`（避免影响过期/跨标签页/重启等路径的清理与广播语义）；录制命令弹窗采用「`recordingsLoading` 同步单飞 + `recordingsGuard` 票据 + `Promise.allSettled` 并行收口命令与录制两路，失败只清对应数据并 DEV 留痕」。
- 横向检索：复扫全仓 loader、异步处理器、刷新/重试按钮、弹窗开关状态与未实现占位；筛选 34 个候选 loader 逐项核对多数已有 loading 早退/行级 guard/单次调用保护；98 个异步处理器候选中抽检确认已有票据/守卫；`begin()` 晚于 `await` 的乱序为 0；详情重试竞态仅命中 `login.vue::handleOauthLogin` 且已有 `oauthLoading` 同步早退；未发现第三类未修路径，后端与接口契约未改。

### 21.2 落地与横向检索

- `stepby-vue/src/views/monitor/alert/index.vue`：新增 `displayChannelsLoading` 与 `displayChannelsGuard`；`loadDisplayChannels` 首行同步单飞、取票后清失败标记，成功/catch/finally 均先判活再落地，重试按钮绑定 `:loading`。
- `stepby-vue/src/views/system/user/index.vue`：新增 `deptTreeLoading`/`deptTreeGuard`；`getDeptTree` 首行同步单飞，`deptTreeSelect` 成功/catch/finally 全判活后写 `treeError`/部门选项/复位 loading，`refreshDeptTree` 在途早退；绑定 `:loading="deptTreeLoading"`。
- `stepby-vue/src/components/TreePanel/index.vue`：新增可选 `loading` prop（默认 false），刷新按钮 `:loading="loading"`、树区域 `.tree-wrap` 绑定 `v-loading="loading"`；仅用户管理页消费，其余接入零行为变化。
- `stepby-vue/src/views/monitor/operlog/index.vue`：新增 `complianceGuard`/`complianceOpenPending`；`loadComplianceReport` 同步单飞 + 全出口判活，成功只更新报告并在打开意图为真时打开弹窗；`handleComplianceReport` 登记打开意图并调用加载（在途不并发第二轮、成功后补开）；`refreshComplianceReport` 清意图只刷新绝不改 `complianceVisible`；弹窗刷新按钮改绑后者。
- `stepby-vue/src/views/lock.vue`：新增 `loggingOut`；`goLogin` 改 async + 首行 `if (loggingOut.value || loading.value) return`，置 `loggingOut=true`、`lockStore.unlockScreen()` 后 `await userStore.logOut()`（catch 兜底）、`await router.push("/login").catch(() => {})` 后复位；`handleUnlock` 互判 `loading/loggingOut`；退出按钮 `:loading="loggingOut" :disabled="loading"`，输入框/解锁按钮 `:disabled="loading || loggingOut"`。
- `stepby-vue/src/components/RecordingCommandManager/index.vue`：新增 `recordingsLoading`/`recordingsGuard`；`onOpen` 同步单飞 + 取票 + `Promise.allSettled([store.load(true), listRecording(...)])` 并行，判活后按各路结果落地（命令失败仅 DEV 留痕，录制失败清空），finally 判活复位 loading；绑定录制下拉 `:loading="recordingsLoading"`。
- 新增 `src/views/b612LoaderRace.guard.test.ts`（6 tests）静态钉住 5 个生产修复对象与 TreePanel loading 默认值；新增 `src/views/lockLogout.b612.test.ts`（2 tests）、`src/components/RecordingCommandManager/recordingCommandManager.b612.test.ts`（3 tests）、`src/views/system/user/deptTreeLoader.b612.test.ts`（2 tests）；扩展 `monitor/alert/alertOptions.test.ts`（b612 describe）与 `monitor/operlog/archiveRace.test.ts`（hoisted mock + 4 b612 cases）。
- 横向检索：复扫 34 个候选 loader 确认其余已有 loading 早退/票据/行级 guard；复扫异步处理器候选确认已有票据/守卫；未发现第三类未修路径，后端与接口契约未改。

### 21.3 验证结果

- 目标/影响面 6 个测试文件 31 passed、0 failed；`npm run typecheck`、`npm run lint` 全部 EXIT=0；全部变更/新增文件 Prettier `--write` 完成。
- `build:prod`、`build:embedded`、`sync:embedded`、`check:embedded` 全部 EXIT=0（嵌入 1074 文件、`.map=0`、入口 chunk `static/js/index-BIXfQtwR.js`）；后端无源码改动，停旧 pid 26688 后 `cargo build` 重建嵌入 EXIT=0（25.39s），重启 pid 18436，`/health` 全 UP（status/db/redis UP），b612 日志仅启动期预期 WARN。
- 运行态 `page-loop-probe.mjs` 变化面 4 路由（`/system/user,/system/log/operlog,/monitor/alert,/tool/recording`）EXIT=0（`pages=4 signalPages=0 backendWarnError=0 dbErrors=0`）；另探针 `/lock` 1 路由 EXIT=0（`pages=1 signalPages=0 backendWarnError=0 dbErrors=0`）；嵌入式入口 `index-BIXfQtwR.js` 服务一致，`/lock` 与 `/login` 带 HTML Accept 请求 200 且含 `#app`；本轮未执行全量测试。
- 静态审计三项均 EXIT=0（151/151 可达、孤儿 0、断链 0；前端 175 键/301 引用点命中 535 有效键；OpenAPI 331/427/378、基线欠账 93 无扩大）。
- 详细记录、文档门禁与悬挂审计收尾见 `docs/optimization/admin-console-audit-2026-12-18-b612.md` §9。


## 22. b613 全链路核查优化方案与任务进度断线对账、终态保护及批量精确回查治理

### 22.1 发现、方案比较与全链路核查

- 逐 69 张实体表与逐 135 个前端视图重新以当前源码解析生成逐表逐界面操作级记录；第 5 节继续覆盖「前端→数据库全部中间层代码与逻辑专项核查」，逐层核对请求层/API 模块/类型层/上传下载/WebSocket/跨标签页/共享组件/组合式取数原语/路由权限与 store，以及后端 router/middleware/handler/service/repository/entity 与 DB/shared_store。完整方案、69 表逐表记录、135 视图逐界面记录、中间层专项、11 能力域对标与优先级排序见 `docs/optimization/admin-console-audit-2026-12-18-b613.md`。
- 未完成项复核：b612 的合规报告弹窗状态机、部门树/渠道映射加载单飞+票据+loading、锁屏退出与解锁互斥、录制命令弹窗 allSettled 收口、嵌入构建、探针、文档门禁与悬挂归档均已真实落地；生产源码 `TODO/FIXME/HACK/XXX` 扫描为 0，无遗留未完成任务。
- 本轮新发现缺陷族：① `components/TaskProgress/index.vue::reconcileWithServer` 只合并 `running`/`pending` 两态快照；断线窗口内已落 `success`/`failed` 的任务终态帧不可重放，且不再出现在开放态响应中，本地条目永久停在“进行中”且 30s 自动收走永不触发。② 对账请求与 WS 帧乱序时，迟到快照可把本地终态改回 running；多轮重连并发对账无票据可回退新进度；卸载后在途响应仍写 ref。③ 后端 `GET /system/task/list` 仅支持 `taskType/status/operator/时间`，缺少按 ID 批量精确查询，前端无法在不猜分页、不触发 404 全局 toast 的前提下回查终态。④ 横向核查：`store/modules/notification.ts` 重连通过 `noticeEventSeq` 触发公告重取，`HeaderNotice`/`activatedEvents` 兜底；其余 `wsService.on` 与进度展示链路未发现同族“本地在途状态未回查终态”缺陷。
- 方案比较：① 只查最近一页全状态：分页上限固定，超过一页新任务仍会漏且混入未在本页发起的任务，否决；② 对缺席任务逐个详情 GET：最多 20 次请求且任务已清理时 404 会触发全局 warning toast，否决；③ 采用「后端 `TaskQueryDto` 新增 `taskIds` 逗号批量过滤（复用 `parse_id_list`，畸形/空项/超长 400，仓储 `TaskId.is_in` 与租户/状态/类型/时间谓词并列）+ 前端在 running/pending 两份快照均成功后按 `taskIds` 单次精确回查缺席的本地在途任务（终态 merge 收口、仍开放更新进度、查无移除）+ `mergeTask` 终态保护 + `reconcileTicket` 对账代次 + 卸载置位」，采纳。
- 横向检索：复跑 loaders/handlers/guard-order/detail-races/confirm-unguarded/unflagged-async/unguarded-buttons 扫描并抽检候选；确认授权树/详情/弹窗等既有票据、确认闸与同步单飞保持，未发现第三类未修路径；新增 `taskIds` 不改路由/权限键，运行态验证合法列表 200 与畸形 400。

### 22.2 落地与横向检索

- `stepby-axum/src/service/sys_task_service.rs`：`TaskQueryDto` 新增 `#[serde(default)] pub task_ids: Option<String>`；`get_task_page` 解析非空 `task_ids`（空串视为未提供），畸形/空项/超长通过 `parse_id_list` 映射为 `ServiceError::bad_request`（400），结果传入 `find_page_filtered`。
- `stepby-axum/src/repository/sys_task.rs`：`find_page_filtered` 新增 `task_ids: Option<&[i64]>` 并追加 `Column::TaskId.is_in(ids.iter().copied())`；在 `tests::retention` 新增 `task_ids_filter_is_tenant_scoped_and_exact` 验证只返回同租户被点名行、跨租户被点名也不可见、同租户未点名不混入。
- `stepby-vue/src/components/TaskProgress/index.vue`：新增 `isOpenStatus`（与后端 `OPEN_STATUSES` 同口径）、`removeTask`；`mergeTask` 终态行拒绝非终态快照覆盖；`reconcileWithServer` 增 `reconcileTicket` 代次与 `reconcileDisposed`，两份开放态快照齐备后对本地在途缺席任务调用一次 `listTask({ pageNum: 1, pageSize: missingIds.length, taskIds: missingIds.join(',') })`，返回行按终态/仍开放处理、查无则移除；每次 await 判票/判卸载；`onBeforeUnmount` 置位并递增票据。
- `stepby-vue/src/types/api/system/task.ts`：`TaskQueryParams` 增补 `taskIds?: string`；`src/components/TaskProgress/index.test.ts` 扩展 `listTask` mock 与 4 个 b613 行为用例（断线终态收口、查无移除、终态保护、旧对账票据不覆盖新进度），文件 14 tests 全绿。

### 22.3 验证结果

- 目标/影响面：TaskProgress 测试 14 passed、与 `b612LoaderRace.guard.test.ts` 合计 2 文件 21 passed；`npm run typecheck`、`npm run lint`（`eslint . --max-warnings=0`）EXIT=0；变更前端文件 Prettier `--write` 完成。后端 `cargo fmt --check` EXIT=0；`cargo test --lib repository::sys_task::tests` 13 passed / 0 failed。
- `build:prod`、`build:embedded`、`sync:embedded`、`check:embedded` 全部 EXIT=0（嵌入 1074 文件、`.map=0`、入口 `static/js/index-DzvBHaXU.js`）；停旧 pid 18436 后 `cargo build` 重建 EXIT=0（2m27s），重启 pid 4368，`/health` status/db/redis 全 UP，b613 日志 95 行仅 3 条启动期预期 WARN、0 ERROR；运行态管理员登录后 `taskIds=1,2` 返回 200、`taskIds=1,abc` 返回 400。
- 运行态 `page-loop-probe.mjs` 变化/影响面 3 路由（`/system/task,/dashboard,/lock`）EXIT=0，`pages=3 signalPages=0 backendWarnError=0 dbErrors=0`；静态审计三项 EXIT=0（151/151 可达、175 键/301 引用点命中 539 键、OpenAPI 331/427/378 欠账 93 无扩大）；本轮按规则只测变化/影响面，未执行全量测试。
- 详细记录、文档门禁与悬挂审计收尾见 `docs/optimization/admin-console-audit-2026-12-18-b613.md` §9。


## 23. b614 全链路核查优化方案与通知/公告已读状态写读时序、重连补刷及入口幂等治理

### 23.1 发现、方案比较与全链路核查

- 逐 69 张实体表与逐 135 个前端视图重新以当前源码解析生成逐表逐界面操作级记录；第 5 节继续覆盖「前端→数据库全部中间层代码与逻辑专项核查」，逐层核对请求层/API 模块/类型层/上传下载/WebSocket/跨标签页/共享组件/组合式取数原语/路由权限与 store，以及后端 router/middleware/handler/service/repository/entity 与 DB/shared_store。完整方案、69 表逐表记录、135 视图逐界面记录、中间层专项、11 能力域对标与优先级排序见 `docs/optimization/admin-console-audit-2026-12-18-b614.md`。
- 未完成项复核：b613 的 TaskProgress 断线终态回查、终态保护、对账票据/卸载清理、后端 `taskIds` 精确过滤、嵌入构建、探针、文档门禁与悬挂归档均已真实落地；生产源码 `TODO/FIXME/HACK/XXX` 扫描为 0，无遗留未完成任务。
- 本轮新发现缺陷族：① 打开铃铛弹层触发的在途列表刷新被 `markAllUnreadRead` 复用，旧响应会把清零的未读数倒回旧值；② `markRead`/`markBatchRead` 乐观已读与刷新乱序时，写开始前发出的旧刷新可覆盖乐观状态，写期间落地的旧快照在写成功后无补刷；③ 并发写先成功方的 trailing 补刷需求可能被后失败方结算吞掉；④ WS 重连的 `onOpen` 无 trailing，若断线前顶部公告刷新仍在途则重连补刷被复用吞掉（`HeaderNotice` 只读 store）；⑤ `HeaderNotice` 全部已读连点可并发重复发请求、重复成功提示；⑥ 公告管理 CRUD 的 `onAfterSubmit`/`onAfterDelete` 刷新未带 trailing，旧在途响应可能覆盖 CRUD 结果。
- 方案比较：① 只给 `markAllUnreadRead` 刷新加 trailing：单条/批量写、并发写与重连吞刷新仍残留，否决；② 用互斥锁完全串行刷新与已读写入、弹层期间禁点：阻塞交互且丢事件刷新，否决；③ 采用「`notice.ts` 新增 `mutationSeq` + `pendingReadMutations` + 共享 `refreshDeferred`/`refreshTrailingPending`：刷新在途发生写则旧快照作废，写仍在途延迟补刷、写已结算同 promise 立即重取，写成功且有刷新重叠则所有并发写结算后 trailing 补取；`markAllUnreadRead` 显式等待 trailing；`notification.onOpen` 仅重连 trailing、首连保持无冗余；`HeaderNotice.markAllRead` 同步 `markingAllRead` ref 闸 + aria/busy；公告 CRUD 刷新改 trailing=true」，采纳。
- 横向检索：逐点核对全部 `refreshTopNotices(` 生产调用（重连 trailing、首次/弹层/重试无 trailing、公告事件/CRUD/已读写 trailing、store 内部补刷显式 true）；`AnnouncementBanner` 的 `noticeEventSeq` 监听与卸载票据、`notice-center` 页面 `markAllLoading`/`batchReadLoading` 同步闸、`TaskProgress` b613 对账/终态保护均复核通过，未发现同族遗漏。

### 23.2 落地与横向检索

- `stepby-vue/src/store/modules/notice.ts`：新增 `mutationSeq` / `pendingReadMutations` / `refreshDeferred` / `refreshTrailingPending` 与 `_beginReadMutation` / `_endReadMutation`；`refreshTopNotices` 请求前记录 `seqAtStart`，响应时若写序号变化且写仍在途则丢弃并置 `refreshDeferred`，写已结算则本轮 promise 内立即重取；`markRead` / `markBatchRead` / `markAllUnreadRead` 在乐观更新前登记写序号与在途计数，写成功期间有刷新落地/在途时置持久 trailing 需求，最后一个并发写结算后统一 `refreshTopNotices(true)`；`markAllUnreadRead` 显式 `await refreshTopNotices(true)`；`clearAll` 重置新字段并保持会话代次判活；失败回滚仍按 `sessionEpoch`/`stateVersion` 防旧快照/旧回滚。
- `stepby-vue/src/store/modules/notification.ts`：`onOpen` 以 `isReconnect = hasConnectedOnce` 区分首次/重连，重连先 `_markNoticeDataChanged()` 再 `refreshTopNotices(true)`，首次仍无参刷新以保持首屏请求语义。
- `stepby-vue/src/layout/components/HeaderNotice/index.vue`：新增 `markingAllRead` ref 同步在途闸，`markAllRead` 入口检查并在 `finally` 复位，按钮补 `is-busy`、`aria-disabled`/`aria-busy`；`stepby-vue/src/views/system/notice/index.vue` 的 `onAfterSubmit`/`onAfterDelete` 改调 `refreshTopNotices(true)`。
- 测试：`src/store/modules/notice.test.ts` 新增 4 个 b614 行为用例（全部已读与在途刷新、刷新在途写覆盖、写期间旧快照后 trailing 收口、并发写先成功后失败 trailing 保留）；`src/store/modules/notification.test.ts` 新增重连 trailing 用例；`layout/components/HeaderNotice/index.test.ts` 新增全部已读连点单飞用例；`views/system/notice/index.guard.test.ts` 新增 CRUD trailing 静态守卫；4 个文件 84 tests 全绿。

### 23.3 验证结果

- 目标/影响面：通知/公告 4 个测试文件 84 passed / 0 failed；`npm run typecheck`、`npm run lint`（`eslint . --max-warnings=0`）EXIT=0；变更前端文件 Prettier `--write` 完成；`build:prod`/`build:embedded`/`sync:embedded`/`check:embedded` 全部 EXIT=0（1074 文件、`.map=0`、入口 `static/js/index-DRvVTEiT.js`）。后端无生产源码改动，重建 debug 二进制并重启 pid 33228，`/health` status/db/redis 全 UP，日志仅启动期 3 条预期 WARN / 0 ERROR。
- 运行态核查：管理员登录 200，`GET /system/notice/listTop` 返回 code=200 rows=7、`GET /system/notice/list?pageNum=1&pageSize=10` 返回 code=200 total=7；`page-loop-probe.mjs` 变化/影响面 3 路由（`/system/notice-center,/system/notice,/dashboard`）EXIT=0，`pages=3 signalPages=0 backendWarnError=0 dbErrors=0`；本轮按规则只测变化/影响面，未执行全量测试。
- 静态审计三项 EXIT=0（151/151 可达、175 键/301 引用点命中 539 键、OpenAPI 331/427/378 欠账 93 不扩大）；详细门禁、悬挂提交与三仓收尾见 `docs/optimization/admin-console-audit-2026-12-18-b614.md` §9。


## 24. b615 全链路核查优化方案与快捷命令共享状态写读时序、会话判活及预加载拒绝收口治理

### 24.1 发现、方案比较与全链路核查

- 逐 69 张实体表与逐 135 个前端视图重新以当前源码解析生成逐表逐界面操作级记录；第 5 节继续覆盖「前端→数据库全部中间层代码与逻辑专项核查」，逐层核对请求层/API 模块/类型层/上传下载/WebSocket/跨标签页/共享组件/组合式取数原语/路由权限与 store，以及后端 router/middleware/handler/service/repository/entity 与 DB/shared_store。完整方案、69 表逐表记录、135 视图逐界面记录、中间层专项、11 能力域对标与优先级排序见 `docs/optimization/admin-console-audit-2026-12-18-b615.md`。
- 未完成项复核：b614 的通知/公告已读写序号栅栏、在途写延迟与 trailing 补刷、WS 重连补刷、铃铛全部已读同步闸、公告 CRUD 后 trailing 刷新、嵌入构建、探针、文档门禁与悬挂归档均已真实落地；生产源码 `TODO/FIXME/HACK/XXX` 扫描为 0，无遗留未完成任务。
- 本轮新发现缺陷族：① `store/modules/recordingCommand.ts` 在途 `load()` 旧响应直接覆盖 `commands`，保存/删除成功后就地 `upsertLocal`/`removeLocal` 的结果可被旧快照回滚；② `RecordingCommandManager` 保存/删除成功响应未判会话代次，登出/换号后的迟到响应会写进新会话共享 store 并弹假成功；③ `RecordingCommandMenu` 的 `onMounted` 预加载 `void store.load()` 缺少 catch 收口，列表请求失败会成为未处理 Promise 拒绝。
- 方案比较：① 旧 load 覆盖本地写：方案 A 忽略（旧快照回写丢结果）否决；方案 B 弹窗加载期间禁写（阻塞正常操作且挡不住其他刷新）否决；方案 C 清空 inFlight 放行新请求（请求叠加、旧响应仍落地且调用方可能拿旧数据）否决；方案 D store `localVersion` 本地写序号 + 请求前快照 + 响应落地前判序号变化则丢弃并 `reloadQueued` 自动补拉，采纳。② 迟到写会话污染：方案 A 仅弹窗层判断（store 其他调用方仍可能漏）否决；方案 B store 写入口 `expectedEpoch` 判活 + 管理弹窗写前捕获 `sessionEpoch` 并在成功提示前再判，采纳。③ 预加载未收口：方案 A `store.load` 吞掉全部拒绝（改变调用方 `Promise.allSettled`/感知语义）否决；方案 B 挂载不预加载（扩大首次右键等待/竞态）否决；方案 C 调用点 `.catch(() => {})` 与同文件首次右键加载路径一致，采纳。
- 横向检索：逐点核对 `recordingCommand` store 全部调用点（`RecordingCommandMenu`、`RecordingCommandManager`、`views/workbench/index.vue`、`useCommandRun.ts`），核对全部 `store.load(` 拒绝收口路径与 `void ...load()` 检查（仅菜单挂载漏 catch 已修）；`useCommandRun` 跨组件运行互斥/每轮独立票据/卸载作废与 `RecordingCommandManager` b612 单飞/票据链路复核通过，未发现同族遗漏。

### 24.2 落地与横向检索

- `stepby-vue/src/store/modules/recordingCommand.ts`：状态新增 `localVersion`；`load()` 每轮请求前记录 `versionAtStart`，响应落地前先判 `sessionEpoch`，再判 `versionAtStart !== localVersion` 则置 `reloadQueued=true` 并 `continue` 丢弃旧快照、自动补拉写后服务端列表；`upsertLocal(command, expectedEpoch?)` / `removeLocal(commandId, expectedEpoch?)` 返回 boolean，代次不一致拒绝且不改列表，成功递增 `localVersion`；`clearLocal` 重置 `localVersion=0` 并推进 `sessionEpoch`。
- `stepby-vue/src/components/RecordingCommandManager/index.vue`：`onSubmit`/`onDelete` 写前捕获 `store.sessionEpoch`，API 返回后若代次变化直接返回（不写 store、不弹成功、不改新会话表单），成功路径传 `epochAtStart` 调 `upsertLocal`/`removeLocal`；b612 `recordingsLoading`/`recordingsGuard`/`Promise.allSettled` 保持。
- `stepby-vue/src/components/RecordingCommandMenu/index.vue`：`onMounted` 预加载改为 `void store.load().catch(() => {})`，统一拦截器负责唯一错误提示，不再逸出未处理拒绝。
- 测试：`src/store/modules/recordingCommand.test.ts` 新增 3 个 b615 行为用例（在途 load 早于保存/删除时丢弃旧快照并补拉、旧会话 upsert/remove 拒绝），`src/components/RecordingCommandMenu/recordingCommandMenu.b615.guard.test.ts` 新增 3 个静态守卫（菜单预加载 catch、管理弹窗写前代次、store localVersion/expectedEpoch）；连同既有 `recordingCommandManager.b612.test.ts`、`useCommandRun.test.ts`，4 个文件 34 tests 全绿。

### 24.3 验证结果

- 目标/影响面：录制快捷命令 4 个测试文件 34 passed / 0 failed；`npm run typecheck`、`npm run lint`（`eslint . --max-warnings=0`）EXIT=0；变更前端文件 Prettier `--write` 完成；`scripts/eol_discipline.py` 三仓行尾纪律 EXIT=0；`build:prod`/`build:embedded`/`sync:embedded`/`check:embedded` 全部 EXIT=0（1074 文件、`.map=0`、入口 `static/js/index-B6hAHU8u.js`）。后端无生产源码改动，重建 debug 二进制并重启 pid 25568，`/health` status/db/redis 全 UP，日志 94 行仅启动期 3 条预期 WARN / 0 ERROR。
- 运行态核查：管理员登录 200，`GET /tool/recording-command/list` 返回 code=200（rows=0/data=0，空命令列表合法）；`page-loop-probe.mjs` 变化/影响面 2 路由（`/tool/recording,/index`）EXIT=0，`pages=2 signalPages=0 backendWarnError=0 dbErrors=0`；本轮按规则只测变化/影响面，未执行全量测试。
- 静态审计三项 EXIT=0（151/151 可达、175 键/301 引用点命中 539 键、OpenAPI 331/427/378 欠账 93 不扩大）；详细门禁、悬挂提交与三仓收尾见 `docs/optimization/admin-console-audit-2026-12-18-b615.md` §9。


## 25. b616 全链路核查优化方案与路由启动就绪态、跨会话旧响应取消及登出主题 DOM 复位治理

### 25.1 发现、方案比较与全链路核查

- 逐 69 张实体表与逐 135 个前端视图重新以当前源码解析生成逐表逐界面操作级记录；第 5 节继续覆盖「前端→数据库全部中间层代码与逻辑专项核查」，逐层核对请求层/API 模块/类型层/上传下载/WebSocket/跨标签页/共享组件/组合式取数原语/路由权限与 store，以及后端 router/middleware/handler/service/repository/entity 与 DB/shared_store。完整方案、69 表逐表记录、135 视图逐界面记录、中间层专项、11 能力域对标与优先级排序见 `docs/optimization/admin-console-audit-2026-12-18-b616.md`。
- 未完成项复核：b615 的快捷命令 store 写读序号、管理弹窗写前会话代次判活、全局右键菜单预加载拒绝收口、嵌入构建、探针、文档门禁与悬挂归档均已真实落地；生产源码未发现可执行占位实现，无遗留未完成任务。
- 本轮新发现缺陷族：① `store/modules/settings.ts` 的 `resetLayoutSettings()` 只复位 store/存档不重涂 DOM，SPA 登出→登录不重挂载 App，上一账号自定义 `--el-color-primary*` 与手动暗色类残留，登录页/下一账号继承；② `src/permission.ts` 以 `roles.length === 0` 判冷加载，`getInfo` 返回已填满 roles 而 `getConfigKey`/`generateRoutes`/`router.addRoute` 仍在途，期间第二次导航绕过建权直接 `return true` 落入未注册路由（404），并发导航还会重复 bootstrap 并互相 `resetRoutes`；③ 登出/切号发生在 `getInfo` 或 `getRouters` 在途时，旧响应落地会写用户身份/角色/权限或菜单路由，尤其新增 `routesReady` 后旧 bootstrap 迟到置 ready 会导致下一账号跳过建权继承上一账号菜单（横向影响面）。
- 方案比较：① 主题残留：方案 A 只复位 store（DOM 残留）否决；方案 B 强制整页 reload（丢 SPA 收尾且非根因）否决；方案 C `resetLayoutSettings` 按默认 `followSystemDark` 与系统 `prefers-color-scheme` 同步 `toggleDark`，`nextTick` 调 `handleThemeStyle(this.theme)` 重涂色阶，采纳。② 路由就绪窗口：方案 A roles 判定加防抖（窗口随网络仍存在）否决；方案 B permission store 新增 `routesReady`（`resetRoutes` 清 false，`router.addRoute` 全部完成后 `markRoutesReady` 才置 true）+ 同 token 模块级单飞 Promise + 失败清除可重试，采纳；方案 C 每次导航强制 getInfo（重复请求且不解决半注册）否决。③ 旧响应污染：方案 A 仅守卫 catch 判 token（数据已落地）否决；方案 B 数据源判活——user store `getInfo` token 快照丢弃旧响应、permission store `routesEpoch` + `generateRoutes({ isCurrent })` 落地前双重校验并抛 `RouteBootstrapCanceledError` 不写 store/不注册路由、守卫取消路径零副作用 + token-keyed inflight 不阻塞新会话建权，采纳。
- 横向检索：逐点核对 `settings`/`permission`/`user` store 与路由守卫、`crossTab` 会话事件、`request` 401 队列、`apiCache.sessionEpoch`、`dict` epoch、`recordingCommand.localVersion/sessionEpoch`、`websocket` socket 身份及其他组合式 latest guard，统一遵循「请求前快照 + 落地前判活 + 旧响应零副作用」；4 个测试文件 106 tests 全绿，未发现同族遗漏。

### 25.2 落地与横向检索

- `stepby-vue/src/store/modules/permission.ts`：state 新增 `routesReady: false` 与 `markRoutesReady()`；`resetRoutes()` 清 `routesReady=false` 并递增模块级 `routesEpoch`；导出 `RouteBootstrapCanceledError` 与 `GenerateRoutesOptions.isCurrent`；`generateRoutes` 在 `resetRoutes()` 后记录 `epochAtStart`，`await getRouters()` 返回后若代次变化或 `isCurrent()` 为 false 抛取消错误且不注册任何路由；取消错误 catch 不刷错误日志。
- `stepby-vue/src/permission.ts`：守卫触发条件改为 `!usePermissionStore().routesReady`；抽出 `runRouteBootstrap(tokenAtStart)` 在 getInfo/getConfigKey/generateRoutes 落地前后判当前 token，失效返回 `{ ok:false, canceled:true }` 且不 logOut/不报错/不回滚新会话；成功路径 `router.addRoute` 全部完成才 `markRoutesReady()`；失败路径保持 5 路 status 映射并回滚 roles/permissions/routes；`ensureRouteBootstrap()` 以 token 为键单飞复用/切换清理，`activeBootstrapCount` 让 `isRelogin.show` 与 WS 到期闸在最后一套收尾复位。
- `stepby-vue/src/store/modules/user.ts`：`getInfo()` 请求前记录 `tokenAtStart = getToken()`，回包时若 `getToken() !== tokenAtStart` 直接返回结果但不写 store（roles/permissions/id/偏好零落地、不广播身份）。
- `stepby-vue/src/store/modules/settings.ts`：新增 `systemPrefersDark()` 安全读取系统暗色；`resetLayoutSettings()` 清布局存档与 sideTheme 标记后按默认 `followSystemDark` 同步 `toggleDark(wantDark)`，`nextTick` 调 `handleThemeStyle(this.theme)` 重涂全套 `--el-color-primary*` 色阶。
- 测试：`settings.test.ts` 新增 2 个主题 DOM 复位用例；`src/permission.test.ts` 新增 5 个并发等待/失败共享/失败重试/令牌清空取消/令牌切换独立建权用例；`store/modules/permission.test.ts` 新增 3 个就绪位与代次/isCurrent 取消用例；`store/modules/user.test.ts` 新增 1 个陈旧 getInfo 丢弃用例；4 文件 106 tests 全绿。

### 25.3 验证结果

- 目标/影响面：权限守卫/权限 store/设置 store/用户 store 4 个测试文件 106 passed / 0 failed；`npm run typecheck`、`npm run lint`（`eslint . --max-warnings=0`）EXIT=0；变更前端文件 Prettier `--write` 完成；`scripts/eol_discipline.py` 三仓行尾纪律 EXIT=0；`build:prod`/`build:embedded`/`sync:embedded`/`check:embedded` 全部 EXIT=0（1074 文件、`.map=0`、入口 `static/js/index-BRejQBm7.js`）。后端无生产源码改动，重建 debug 二进制并重启 pid 24752，`/health` status/db/redis 全 UP，日志 95 行仅启动期 3 条预期 WARN / 0 ERROR。
- 运行态核查：管理员登录 200，`GET /tool/recording-command/list` 返回 code=200（rows=0/data=0）；`page-loop-probe.mjs` 变化/影响面 3 路由（`/index,/system/user,/user/profile`）EXIT=0，`pages=3 signalPages=0 backendWarnError=0 dbErrors=0`；本轮按规则只测变化/影响面，未执行全量测试。
- 静态审计三项 EXIT=0（151/151 可达、175 键/301 引用点命中 539 键、OpenAPI 331/427/378 欠账 93 不扩大）；详细门禁、悬挂提交与三仓收尾见 `docs/optimization/admin-console-audit-2026-12-18-b616.md` §9。


## 26. b617 全链路核查优化方案与全局检索/防抖搜索换票及关闭取消治理

### 26.1 发现、方案比较与全链路核查

- 逐 69 张实体表与逐 135 个前端视图重新以当前源码解析生成逐表逐界面操作级记录；第 5 节继续覆盖「前端→数据库全部中间层代码与逻辑专项核查」，逐层核对请求层/API 模块/类型层/上传下载/WebSocket/跨标签页/共享组件/组合式取数原语/路由权限与 store，以及后端 router/middleware/handler/service/repository/entity 与 DB/shared_store。完整方案、69 表逐表记录、135 视图逐界面记录、中间层专项、11 能力域对标与优先级排序见 `docs/optimization/admin-console-audit-2026-12-18-b617.md`。
- 未完成项复核：b616 的路由启动单飞就绪态、跨会话旧身份/旧路由响应取消、登出主题 DOM 复位、嵌入构建、探针、文档门禁与悬挂归档均已真实落地；生产源码未发现可执行占位实现，无遗留未完成任务。
- 本轮新发现缺陷族：① `CommandPalette/index.vue` 的 `scheduleGlobalSearch()` 只清旧定时器并置 loading，未立即 `searchGuard.invalidate()` 也不清旧 `searchResults`；旧词请求在 300ms 防抖窗口内回包仍持最新票，会写旧结果并提前清 loading，`filteredCommands` 把新词本地命中与旧词全局结果拼接，Enter 可执行旧结果；关闭面板也未取消未触发防抖/不作废在飞请求。② `HeaderSearch/index.vue` 的 `close()` 只重置本地状态，不清 `dataSearchTimer`、不作废 `dataSearchGuard`；关闭后定时器仍发三个数据请求，在飞回包仍向已重置 `options` 追加旧用户/角色/字典条目；匿名定时器异步回调缺 catch 有未处理拒绝风险。③ `useRemoteOptions.ts` 的 `searchDebounced()` 更新关键字/重置防抖但未立即 `guard.invalidate()`，`guard.begin()` 要到 300ms 后 `search()` 才执行；旧关键字在飞响应在防抖窗口内仍是最新票，覆盖 `options`/`total`/`truncated` 并提前清 `loading`，影响告警规则、流程设计器、消息模板、报表订阅 4 个真实视图。
- 方案比较：① CommandPalette：方案 A 只清旧结果不加票据（旧响应仍可覆盖）否决；方案 B 仅关闭清理（输入变化窗口仍在）否决；方案 C 输入变化入口立即换票+清旧结果，显隐切换/卸载共用 `cancelPendingSearch()`，采纳。② HeaderSearch：方案 A 关闭仅清 timer（在飞仍可回填）否决；方案 B 只靠卸载清理（关闭重开同实例仍污染）否决；方案 C 统一 `cancelPendingDataSearch()` 在 querySearch/click/close/unmount 清定时器+票据，数据搜索收进 `runDataSearch()` 判票并捕获异常，采纳。③ useRemoteOptions：方案 A 文本相等判废（同词重输失效）否决；方案 B 输入变化立即 `guard.invalidate()`，保持 `search()` begin 与 `reset()` 语义，采纳；方案 C 每关键字独立 AbortController（改调用契约，收益不抵改造面）否决。
- 横向检索：全局 `createLatestGuard` 使用点逐一核对（`HeaderSearch`/`CommandPalette`/`useRemoteOptions`/`dict`/`notice`/`taskProgress`/`apiCache`/`recordingCommand`/`useCrudTable`/`useEchartsWidget` 等）；其余 `setTimeout` 防抖点中，定时任务页 cron 预览为同步本地计算，监控轮询走 `useVisiblePolling` 与 latest-ticket；3 个测试文件 67 tests 全绿，未发现同族遗漏。

### 26.2 落地与横向检索

- `stepby-vue/src/components/CommandPalette/index.vue`：新增 `cancelPendingSearch()` 清 `searchTimer` + `searchGuard.invalidate()` + 复位 `searchLoading`；`scheduleGlobalSearch()` 入口立即换票并清 `searchResults`/`searchFailed`/`searchLoading`；`watch(visible)` 打开/关闭与 `onBeforeUnmount` 复用取消逻辑，关闭后不发幽灵请求、重开不继承旧结果。
- `stepby-vue/src/components/HeaderSearch/index.vue`：新增 `cancelPendingDataSearch()` 并在 `querySearch`、`click` 打开/收起、`close`、`onBeforeUnmount` 调用；防抖回调改为 `runDataSearch(keyword)`，请求成功后判 `isCurrent(ticket)` 再追加，捕获数据搜索异常不破坏菜单检索结果。
- `stepby-vue/src/composables/useRemoteOptions.ts`：`searchDebounced()` 更新 `keyword`、重置 pending 防抖后立即 `guard.invalidate()`；4 个消费视图（告警规则/流程设计器/消息模板/报表订阅）验证经同一组合子受保护。
- 测试：`CommandPalette/index.test.ts` 新增 2 个 b617 行为用例；`HeaderSearch/index.test.ts` 新增 1 个 b617 关闭取消用例（el-input 桩补 focus/blur）；`useRemoteOptions.test.ts` 新增 1 个 b617 防抖窗口旧请求不覆盖用例；3 文件 67 tests 全绿。

### 26.3 验证结果

- 目标/影响面：CommandPalette/HeaderSearch/useRemoteOptions 3 个测试文件 67 passed / 0 failed；`npm run typecheck`、`npm run lint`（`eslint . --max-warnings=0`）EXIT=0；变更前端文件 Prettier `--write` 完成；`scripts/eol_discipline.py` 三仓行尾纪律 EXIT=0；`build:prod`/`build:embedded`/`sync:embedded`/`check:embedded` 全部 EXIT=0（1074 文件、`.map=0`、入口 `static/js/index-DPx8CdfZ.js`）。后端无生产源码改动，重建 debug 二进制并重启 pid 22060，`/health` status/db/redis 全 UP，日志 94 行仅启动期 3 条预期 WARN / 0 ERROR。
- 运行态核查：管理员登录 200（探针 `loginOk=true`）；`page-loop-probe.mjs` 变化/影响面 3 路由（`/index,/monitor/alert,/system/user`）EXIT=0，`pages=3 signalPages=0 backendWarnError=0 dbErrors=0`；本轮按规则只测变化/影响面，未执行全量测试。
- 静态审计三项 EXIT=0（151/151 可达、175 键/301 引用点命中 539 键、OpenAPI 331/427/378 欠账 93 不扩大）；详细门禁、悬挂提交与三仓收尾见 `docs/optimization/admin-console-audit-2026-12-18-b617.md` §9。


## 27. b618 全链路核查优化方案与会话边界 401 重登录收口及每会话钳制提示复位治理

### 27.1 发现、方案比较与全链路核查

- 逐 69 张实体表与逐 135 个前端视图重新以当前源码解析生成逐表逐界面操作级记录；第 5 节继续覆盖「前端→数据库全部中间层代码与逻辑专项核查」，逐层核对请求层/API 模块/类型层/上传下载/WebSocket/跨标签页/共享组件/组合式取数原语/路由权限与 store，以及后端 router/middleware/handler/service/repository/entity 与 DB/shared_store。完整方案、69 表逐表记录、135 视图逐界面记录、中间层专项、11 能力域对标与优先级排序见 `docs/optimization/admin-console-audit-2026-12-18-b618.md`。
- 未完成项复核：b617 的全局检索输入变化立即换票、关闭取消与远程下拉防抖窗口旧响应隔离、嵌入构建、探针、文档门禁与悬挂归档均已真实落地；生产源码未发现可执行占位实现，无遗留未完成任务。
- 本轮新发现缺陷族：① `request.ts` 的 401 重登录对话框/排队队列只在自身决策链 flush，`clearLocalSession()` 从不清旧对话框与队列，跨页签 `session-ended`/WS 强退或到期/超时登出/主动登出/锁屏退出时旧框仍覆盖页面、队列请求挂到 60s 兜底超时；② 旧对话框迟到确认会无条件 `goLogin()` 且 `.finally` 无条件清模块状态，可能对已切换的新会话二次登出/跳转或误清新流程；③ 分页钳制 `pageNumClampNotified`/`pageSizeClampNotified` 只在测试复位函数清零，SPA 切号后新账号收不到钳制提示；④ 直连通道 `notifySessionExpired()` 未看会话结束闸，会话收场过渡期迟到 401 会再弹一个对话框。
- 方案比较：① 会话结束收口：方案 A 各结束出口各补一套清理（易漏漂移）否决；方案 B 请求层提供 `resetSessionRequestState()` 挂到 `userStore.clearLocalSession()` 唯一清理出口，采纳；方案 C 整页刷新（破坏 SPA 约定）否决。② 旧流程隔离：方案 A 只依赖 `ElMessageBox.close()`（关闭动画/迟到落定仍可能发生）否决；方案 B 每次对话框建 `ReloginFlow` 身份，reset 置 `active=false` 并只按身份清模块状态，确认前判活、finally 只按自身 Promise 身份清理；用户确认触发的登出阶段保留 `goLogin` 且跳过全局 close，采纳。③ 直连通道：结束闸为 true 且无活动流程时 `notifySessionExpired()` 直接返回，新会话由 `permission.ts` bootstrap 收尾复位 `isRelogin.show=false` 与到期闸，采纳。
- 横向检索：`clearLocalSession` 是 `logOut` 与跨页签 `session-ended` 唯一本地清理出口，覆盖顶部登出/超时登出/WS 强退/WS 到期/锁屏退出/路由 401；`ElMessageBox.close()` 生产调用点（`useSessionTimeout` 超时登出/卸载、`request.ts` 非确认登出入口）互不误关；`pending401TimerCount` 在 flush/超时/reset/HMR dispose 全部归零；受影响 10 个测试文件 107 tests 全绿，未发现同族遗漏。

### 27.2 落地与横向检索

- `stepby-vue/src/utils/request.ts`：新增 `ReloginFlow`/`activeReloginFlow` 身份判活与 `resetSessionRequestState()`；reset 作废旧流程、清空 `reloginPromise`/`activeReloginFlow`、`flush401Queue(queueRejectionFor('confirm'))` 按会话过期结清排队项并清定时器、置结束闸 `isRelogin.show=true`、非确认登出阶段安全调用 `ElMessageBox.close()`、复位两条分页钳制每会话提示；`notifySessionExpired()` 在 `!reloginPromise && isRelogin.show` 时直接返回；`__testables.resetReloginState` 与 HMR dispose 同步清理流程身份。
- `stepby-vue/src/store/modules/user.ts`：`clearLocalSession()` 在 `unlockScreen()` 后调用 `resetSessionRequestState()`，远程登出与跨页签本地收尾复用同一清理清单；不新增远程 logout 请求，不改变既有用户/权限/字典/偏好/主题/录制/缓存/tagsView 清理项。
- 测试：`src/utils/request.relogin.test.ts` 新增 5 个 b618 行为用例；`src/store/modules/user.test.ts` mock `@/utils/request` 并在 `logOut`/`clearLocalSession` 两条出口断言 `resetSessionRequestState` 各调用 1 次；受影响 10 个测试文件 107 tests 全绿。

### 27.3 验证结果

- 目标/影响面：请求层/会话/权限/跨页签等 10 个测试文件 107 passed / 0 failed；`npm run typecheck`、`npm run lint`（`eslint . --max-warnings=0`）EXIT=0；变更前端文件 Prettier `--write` 完成；`scripts/eol_discipline.py` 三仓行尾纪律 EXIT=0；`build:prod`/`build:embedded`/`sync:embedded`/`check:embedded` 全部 EXIT=0（1074 文件、`.map=0`、入口 `static/js/index-CB1tbjuq.js`）。后端无生产源码改动，重建 debug 二进制并重启 8080，`/health` status/db/redis 全 UP，启动日志无 ERROR。
- 运行态核查：管理员登录 200（探针 `loginOk=true`）；`page-loop-probe.mjs` 变化/影响面 3 路由（`/index,/monitor/alert,/system/user`）EXIT=0，`pages=3 signalPages=0 backendWarnError=0 dbErrors=0`；本轮按规则只测变化/影响面，未执行全量测试。
- 静态审计三项 EXIT=0（151/151 可达、175 键/301 引用点命中 539 键、OpenAPI 331/427/378 欠账 93 不扩大）；详细门禁、悬挂提交与三仓收尾见 `docs/optimization/admin-console-audit-2026-12-18-b618.md` §9。


## 28. b619 全链路核查优化方案与 OAuth 登录落地统一/跨标签页空闲超时共享及 getInfo 状态复位治理

### 28.1 发现、方案比较与全链路核查

- 逐 69 张实体表与逐 135 个前端视图重新以当前源码解析生成逐表逐界面操作级记录；第 5 节继续覆盖「前端→数据库全部中间层代码与逻辑专项核查」，逐层核对请求层/API 模块/类型层/上传下载/WebSocket/跨标签页/共享组件/组合式取数原语/路由权限与 store，以及后端 router/middleware/handler/service/repository/entity 与 DB/shared_store。完整方案、69 表逐表记录、135 视图逐界面记录、中间层专项、11 能力域对标与优先级排序见 `docs/optimization/admin-console-audit-2026-12-18-b619.md`。
- 未完成项复核：b618 的会话结束收口 401 弹框/排队请求、旧流程身份隔离与每会话钳制提示复位均已真实落地；生产源码未发现可执行占位实现，无遗留未完成任务。
- 本轮新发现缺陷族：① `views/oauthlogin.vue` 绕过 `userStore.applyLoginToken` 直接 `setToken`/写 `store.token`，漏掉 SW 会话缓存清理、密码复杂度档位复位与通知初始化，且白名单已登录态收到另一账号 token 时不先清旧会话，旧身份/动态路由/菜单/偏好残留；② `useSessionTimeout` 只按本页 `lastActivity` 超时，后台标签页在用户持续操作另一标签页时仍会警告并最终登出全局会话，跨页签旧警告框也无撤销语义；③ `getInfo` 三类密码提示框跨会话残留/重复叠框、迟到确认无代次/token 校验可把新账号带去改密页，`clearLocalSession` 漏清 `mustChangePassword`，无角色分支只置 `ROLE_DEFAULT` 却保留旧 `permissions`；④ `layout/index.vue` 的 `decideAutoTour` await 偏好请求后无卸载判活，组件卸载后仍排 1s 定时器；⑤ 导览异步判活同属 b252 既有 `useAliveGuard` 纪律漏网点。
- 方案比较：① OAuth 落地：方案 A 在 `oauthlogin.vue` 逐项补齐后置动作（两处实现漂移），否决；方案 B 统一调用 `userStore.applyLoginToken()`，检测到不同旧 token 先 `clearLocalSession()` 按唯一清理清单清场再落地，采纳；方案 C 回调改 HttpOnly Cookie（会话协议与测试基建大改），本轮不取。② 跨标签页超时：方案 A 隐藏页暂停计时（延长安全窗口），否决；方案 B 复用跨标签页事件通道新增 `activity` 事件（活跃页 10s 节流广播/继续操作强制广播、独立 `sessionActivity.ts` 桥解耦、peer 时间戳钳到本机当前、旧警告框静默撤销不登出），采纳；方案 C 服务端共享会话心跳（无协议支持），否决。③ 密码提示与状态：方案 A 仅清标志，否决；方案 B 会话代次 + 活动提示序号统一收口打开/关闭/确认校验，无角色清权限 + 登出清强制改密标志，采纳。④ 导览判活：复用 `useAliveGuard` 单一判据，await 后判活并清旧定时器，采纳。
- 横向检索：登录落地入口密码登录 `store.login`/Passkey/OAuth 三处收口后统一经 `applyLoginToken`，全仓 `setToken(` 生产调用仅 `auth.ts`/`user.ts`；`clearLocalSession` 仍为远程登出与跨页签 session-ended 唯一本地清理出口并补齐 `closeSessionPasswordPrompt()`/`mustChangePassword=false`；跨标签页事件四类集中在 `crossTab.ts`/`crossTabHandlers.ts`，`activity` 只经 `sessionActivity.ts` 活动桥进当前计时器且卸载解绑；`ElMessageBox.close()` 生产调用点按各自挂起标志触发互不误关。受影响 17 个测试文件 176 tests 全绿，未发现同族遗漏。

### 28.2 落地与横向检索

- `stepby-vue/src/views/oauthlogin.vue`：token 分支改走 `userStore.applyLoginToken(token)`；不同旧 token 先 `userStore.clearLocalSession()` 再落地，按 `redirect` 与 `oauthWelcome` 跳转；移除直接 `setToken`/`useNotificationStore`/`useLockStore` 依赖。
- `stepby-vue/src/utils/crossTab.ts` + `utils/sessionActivity.ts`（新增）+ `utils/crossTabHandlers.ts` + `composables/useSessionTimeout.ts`：`activity` 事件解析/广播/活动桥/分发；活跃页 10s 节流广播、继续操作强制广播，peer 时间戳 `min(at, now)` 续期，旧警告框静默撤销（`peerResetWarning` 抑制登出 catch），挂载登记/卸载解绑；`crossTabWiring.guard` 安装唯一性保持。
- `stepby-vue/src/store/modules/user.ts`：`openSessionPasswordPrompt`/`closeSessionPasswordPrompt` 统一三类密码提示与代次/序号生命周期，`getInfo` 无角色分支补 `permissions=[]`，`clearLocalSession` 关闭提示框并补 `mustChangePassword=false`。
- `stepby-vue/src/layout/index.vue`：`decideAutoTour` 使用 `useAliveGuard` 在 await 后判活并清旧 `tourTimer`。
- 测试：新增 `oauthlogin.test.ts`（3）、`sessionActivity.test.ts`（2）；扩展 `useSessionTimeout.test.ts`（+6）、`crossTab.test.ts`（+2 组）、`crossTabHandlers.test.ts`（+1）、`user.test.ts`（+3 及登出断言）、`tourOnce.guard.test.ts`（+1）；受影响 17 文件 176 passed / 0 failed。

### 28.3 验证结果

- 目标/影响面：登录/会话/权限/跨页签/导览等 17 个测试文件 176 passed / 0 failed；`npm run typecheck`、`npm run lint`（`eslint . --max-warnings=0`）EXIT=0；变更前端文件 Prettier `--write` 完成；`scripts/eol_discipline.py` 三仓行尾纪律 EXIT=0；`build:prod`/`build:embedded`/`sync:embedded`/`check:embedded` 全部 EXIT=0（1074 文件、`.map=0`、入口 `static/js/index-CH-Fn8sN.js`）。后端无生产源码改动。
- 运行态核查：后端 8080 保持运行并读取同步后的嵌入产物；`page-loop-probe.mjs` 3 路由（`/index,/monitor/alert,/system/user`）EXIT=0，`pages=3 signalPages=0 backendWarnError=0 dbErrors=0 loginOk=true`；本轮按规则只测变化/影响面，未执行全量测试。
- 静态审计三项 EXIT=0（151/151 可达、175 键/301 引用点命中 539 键、OpenAPI 331/427/378 欠账 93 不扩大）；详细文档门禁、11 项手工守卫、悬挂提交归档与三仓收尾见 `docs/optimization/admin-console-audit-2026-12-18-b619.md` §9。


## 29. b620 全链路核查优化方案与账号作用域本地状态隔离/会话边界请求账本治理

### 29.1 发现、方案比较与全链路核查

- 逐 69 张实体表与逐 135 个前端视图重新以当前源码解析生成逐表逐界面操作级记录；第 5 节继续覆盖「前端→数据库全部中间层代码与逻辑专项核查」，逐层核对请求层/API 模块/类型层/上传下载/WebSocket/跨标签页/共享组件/组合式取数原语/路由权限与 store，以及后端 router/middleware/handler/service/repository/entity 与 DB/shared_store。完整方案、69 表逐表记录、135 视图逐界面记录、中间层专项、11 能力域对标与优先级排序见 `docs/optimization/admin-console-audit-2026-12-18-b620.md`。
- 未完成项复核：b619 的 OAuth 回调统一落地与换号清场、跨标签页空闲超时活动共享、getInfo 密码提示生命周期/无角色权限清理/状态复位与布局导览异步判活均已真实落地；生产源码未发现可执行占位实现，无遗留未完成任务。
- 本轮新发现缺陷族（同浏览器多账号本地状态隔离 + 会话边界请求账本）：① `layout/index.vue` 的导览本地镜像键 `stepby-layout-tour` 全浏览器一份且 Tour `storage-key` 静态，账号 A 看过引导后账号 B 服务端偏好为空时回落 A 的本地镜像（`return local`），B 永远看不到自动引导；② `AnnouncementBanner` 的关闭记录键 `announcement-banner-dismissed` 全局一份，A 关闭公告替 B 隐藏且 B 点关闭覆盖 A 记录，组件卸载也未作废在飞公告请求；③ `utils/request.ts` 的防重复提交账本 `sessionObj` 存于 `sessionStorage`，`resetSessionRequestState()` 未清理，同标签页账号 A 刚提交后账号 B 在 1s 窗口内提交同 URL 同载荷会在出网前被误拒为“重复提交”。
- 方案比较：① 导览镜像：方案 A 登出删键（覆盖不了直接新开页登录 B，且服务端偏好读失败丢本地兜底），否决；方案 B 统一 `accountScopedKey(base, userId)` 分区键（字符串/数字 id trim + encodeURIComponent，空 id 归 anonymous；历史无分区旧键不迁移不读取），布局动态绑定 `storage-key`，Help 重看同时清 scoped/legacy 键，采纳；方案 C 去掉本地镜像只信服务端（网络失败反复弹引导），否决。② 公告关闭记录：方案 A 登出清键（同直接切换账号漏网），否决；方案 B 用同 helper 分区键读写并补 `onBeforeUnmount(() => loadGuard.invalidate())`，采纳；方案 C 新增服务端按用户关闭接口（改表/接口契约，属新功能），不取。③ 请求账本：方案 A 仅登出流程清理（超时/401/跨页签/换号仍漏），否决；方案 B 统一在 `resetSessionRequestState()` 末尾清 `cache.session.remove('sessionObj')`，采纳；方案 C 账本键按 token/user 分区（需改拦截器并处理旧键），本轮取更小的集中会话边界清理。
- 横向检索（四维度）：同一判据——全仓 `cache.local` 生产读写点逐项核对，`clearLocalSession` 已清搜索条件/用户偏好/布局快照/仪表盘布局/录制状态，最近访问/菜单收藏本来按 `userId` 分键，右工具栏 storageKey 无页面传参，TreePanel `dept-sidebar-width` 仅界面宽度，i18n `language` 登录前共享偏好，`oauth_pending_handoff` 有意跨登录流程一次性凭据，`tags-view-visited` 随 `delAllViews` 清；唯一 helper `accountScopedStorage.ts` 导出两个基名常量禁止再写字面量；同一入口——布局引导读写/本地镜像、Help 重看清理、公告横幅读写/持久化守卫；同一渲染分支——Tour 模板动态 `:storage-key="tourStorageKey"`、公告横幅 `DISMISS_KEY` computed；共享工具全部调用方——`resetSessionRequestState()` 唯一的 `sessionObj` 清理点，`persistResult.guard.test.ts` 验证该字面量键唯一属主 `utils/request.ts`（2 字面量键/3 写点/0 重复来路），未发现其它副本。受影响 25 个测试文件 241 tests 全绿。

### 29.2 落地与横向检索

- `stepby-vue/src/utils/accountScopedStorage.ts`（新增）：`accountScopedKey` 唯一分区实现与 `TOUR_LOCAL_STORAGE_BASE`/`ANNOUNCEMENT_DISMISS_STORAGE_BASE` 常量。
- `stepby-vue/src/layout/index.vue` + `views/tool/help/index.vue`：顶层 `userStore`、`tourStorageKey` computed 动态绑定 `<Tour :storage-key>`、`resolveTourSeen`/`markTourSeenLocal` 读写 `.value`；Help `replayTour` 同时清当前账号分区键与历史无分区旧键。
- `stepby-vue/src/components/AnnouncementBanner/index.vue`：`DISMISS_KEY` computed 按账号分区、读取与 `commitIfPersisted` 写入用 `.value`；`onBeforeUnmount` 调 `loadGuard.invalidate()`。
- `stepby-vue/src/utils/request.ts`：`resetSessionRequestState()` 末尾 `cache.session.remove('sessionObj')`。
- 测试：新增 `accountScopedStorage.test.ts`（6）；扩展 `AnnouncementBanner/index.test.ts`（13）、`tourOnce.guard.test.ts`（6）、`request.relogin.test.ts`（13）；受影响 25 文件 241 passed / 0 failed。

### 29.3 验证结果

- 目标/影响面：账号分区/公告/引导守卫/请求重登/持久化守卫/请求系列/用户会话/布局守卫等 25 个测试文件 241 passed / 0 failed；`npm run typecheck`、`npm run lint`（`eslint . --max-warnings=0`）EXIT=0；变更前端文件 Prettier 检查/修复完成；`scripts/eol_discipline.py` 三仓行尾纪律 EXIT=0；`build:prod`/`build:embedded`/`sync:embedded`/`check:embedded` 全部 EXIT=0（1075 文件、`.map=0`、入口 `static/js/index-Z2FITtNA.js`）。后端无生产源码改动。
- 运行态核查：后端 8080 保持运行并读取同步后的嵌入产物；`page-loop-probe.mjs` 3 路由（`/index,/monitor/alert,/system/user`）EXIT=0，`pages=3 signalPages=0 backendWarnError=0 dbErrors=0`；本轮按规则只测变化/影响面，未执行全量测试。
- 静态审计三项 EXIT=0（151/151 可达、175 键/301 引用点命中 539 键、OpenAPI 331/427/378 欠账 93 不扩大）；详细文档门禁、11 项手工守卫、悬挂提交归档与三仓收尾见 `docs/optimization/admin-console-audit-2026-12-18-b620.md` §9。


## 30. b621 全链路核查优化方案与 OAuth 待绑定身份确认/会话边界观测清理治理

### 30.1 发现、方案比较与全链路核查

- 逐 69 张实体表与逐 135 个前端视图以当前源码解析重新生成逐表逐界面操作级记录；第 5 节继续覆盖「前端→数据库全部中间层代码与逻辑专项核查」，逐层核对登录/OAuth、请求/错误中心/遥测、会话与状态层、API/上传下载/实时跨页签/共享组件/路由权限及后端 router/middleware/handler/service/repository/entity 与 DB/shared_store。完整方案、69 表逐表记录、135 视图逐界面记录、中间层专项、11 能力域对标与优先级排序见 `docs/optimization/admin-console-audit-2026-12-18-b621.md`。
- 未完成项复核：b620 的导览本地镜像与公告关闭记录按账号分区、公告卸载判活、请求防重复账本 `sessionObj` 会话边界清理均已真实落地；生产源码未发现可执行占位实现，无遗留未完成任务。
- 本轮新发现缺陷族（待绑定 OAuth 身份消费边界 + 会话边界本地观测/遥测清理）：① `oauth_pending_handoff` 永久存裸 handoff，`takePendingHandoff()` 无时间窗；共享浏览器上 A 发起第三方授权后未完成登录，B 用密码或通行密钥登录成功时 `afterLoginSuccess()` 直接静默 `bindOauth()`，把 A 的第三方身份绑到 B 的账号（A 之后用第三方登录会进入 B 账号），且 `clearLocalSession()` 也未清该键；② `errorHub` 为模块级单例，`clearLocalSession()` 未清空，B 登录后仍在 ErrorMonitor 看到 A 的前端错误；③ `frontendErrorReporter` 模块级 buffer/2s 定时器/lastVitalValues/reportedAssets 未随会话复位，A 登出后 2 秒内 B 登录会把 A 缓冲的错误/性能条目以 B token 上报到 `sys_frontend_error`，资源去重表还会吞掉 B 会话同名资源失败。
- 方案比较：① 待绑定 handoff：方案 A 只加 TTL（挡不住时窗内 B 登录误绑，旧裸字符串也无从判龄），否决；方案 B 改 `{handoff, savedAt}` JSON + 10 分钟 TTL + 旧格式/损坏/时钟回拨拒绝 + 登录成功弹当前账号确认（确认才绑定、取消丢弃）+ `clearLocalSession` 清 handoff，采纳；方案 C 后端给 handoff 绑定发起者/IP/登录意图并下发预览信息（需改表改流程，且无登录态发起场景仍须确认归属，列后续可选加固），不取。② errorHub：方案 A 仅重建布局组件（模块级列表仍在），否决；方案 B `clearLocalSession()` 调 `errorHub.clear()` 清空，采用。③ 遥测缓冲：方案 A 仅 flush 时校验 token（已取出条目与去重表仍残留），否决；方案 B 导出 `resetFrontendErrorReporterSession()` 在 `clearLocalSession()` 清 buffer/定时器/lastVitalValues/reportedAssets，采用。
- 横向检索（四维度）：同一判据——`oauth_pending_handoff` 字面量仅属 `utils/oauth.ts`，`stashPendingHandoff` 仅 `oauthlogin.vue` 调用，`takePendingHandoff` 仅 `login.vue::afterLoginSuccess` 调用（密码与 Passkey 共用），`clearPendingHandoff` 仅 `clearLocalSession` 调用；模块级会话态核对 `errorHub`（唯一 clear 纳入登出）、`frontendErrorReporter`（唯一 reset 纳入登出，测试复位复用同一函数），`apiCache`/`swCache`/capture/notification/notice/searchPersistence/settings/layout/dashboard 已有边界清理；同一入口——密码登录与 Passkey 登录统一走 `afterLoginSuccess()`，确认弹窗期间保持 `loading` 防重入；同一渲染分支——`ElMessageBox.confirm` 复用全局弹窗与中英 i18n，无自定义确认框；共享工具全部调用方——`clearLocalSession()` 覆盖远程登出/`logOut`/超时/401 确认/跨页签 session-ended/换号，`user.test.ts` 以 3 组断言钉住调用次数。受影响 12 个测试文件 131 tests 全绿。

### 30.2 落地与横向检索

- `stepby-vue/src/utils/oauth.ts`：JSON 存档 `{handoff, savedAt}` + `PENDING_HANDOFF_TTL_MS=10*60*1000` + 旧格式/时钟回拨拒绝 + `clearPendingHandoff()`；保留 b511 一次性消费语义。
- `stepby-vue/src/views/login.vue`：`afterLoginSuccess()` 当前账号确认弹窗，确认/取消/绑定失败均继续导航，确认期间 `loading` 占位；`navigateAfterLogin()` 抽取保持原 redirect 校验与后端协议整页跳转。
- `stepby-vue/src/store/modules/user.ts`：`clearLocalSession()` 新增 `clearPendingHandoff()`、`errorHub.clear()`、`resetFrontendErrorReporterSession()`。
- `stepby-vue/src/utils/frontendErrorReporter.ts`：新增 `resetFrontendErrorReporterSession()` 清 buffer/定时器/生命指标去重/资源去重表。
- `stepby-vue/src/i18n/locales/zh-CN/auth.ts` + `en-US/auth.ts`：新增 `oauth.tip.pendingBindConfirmTitle`、`pendingBindConfirm`、`pendingBindDiscarded`。
- 测试：`oauth.test.ts`（10）、`login.captcha.test.ts`（6）、`user.test.ts`（27）、`frontendErrorReporter.test.ts`（18）；变化/影响面 12 文件 131 passed / 0 failed。

### 30.3 验证结果

- 目标/影响面：12 个测试文件 131 passed / 0 failed；`npm run typecheck`、`npm run lint`（`eslint . --max-warnings=0`）、Prettier、`scripts/eol_discipline.py` 全部 EXIT=0；`build:prod`/`build:embedded`/`sync:embedded`/`check:embedded` 全部 EXIT=0（1074 文件、`.map=0`、入口 `static/js/index-DZINCP5n.js`）。后端无生产源码改动。
- 运行态核查：后端 8080 保持运行（pid 5980，`/health` status=UP/db=UP/redis=UP）并读取同步后的嵌入产物；`page-loop-probe.mjs` 3 路由（`/index,/monitor/alert,/system/user`）EXIT=0，`pages=3 signalPages=0 backendWarnError=0 dbErrors=0`；本轮按规则只测变化/影响面，未执行全量测试。
- 静态审计三项 EXIT=0（151/151 可达、175 键/301 引用点命中 539 键、OpenAPI 331/427/378 欠账 93 不扩大）；文档门禁 7 PASS / 0 FAIL、11 项手工守卫全部 EXIT=0；lint-staged 备份 `6544b91...` 整树与提交后 `HEAD^{tree}` 相同且 diff 0 文件，已归档包装 `84ed809...`（archived 400 枚、既有 43 枚均在基线、0 新增）；详细文档见 `docs/optimization/admin-console-audit-2026-12-18-b621.md` §9。


## 31. b622 全链路核查优化方案与 Passkey 多因素/锁定契约、匿名页跨页签会话治理

### 31.1 发现、方案比较与全链路核查

- 逐 69 张实体表与逐 135 个前端视图以当前源码解析重新生成逐表逐界面操作级记录；第 5 节继续覆盖「前端→数据库全部中间层代码与逻辑专项核查」，逐层核对登录/Passkey/webauthn、Retry-After 锁定、请求错误透传、跨标签页广播与接收端、共享组件/路由权限，以及后端 router/middleware/handler/service/repository/entity 与 DB/shared_store。完整方案、69 表逐表记录、135 视图逐界面记录、中间层专项、11 能力域对标与优先级排序见 `docs/optimization/admin-console-audit-2026-12-18-b622.md`。
- 未完成项复核：b621 的 OAuth 待绑定 handoff 时窗/确认/登出清理、errorHub.clear 与前端错误遥测缓冲复位均已真实落地，生产源码未发现占位/TODO/mock；上一轮列出的外部基础设施与产品拍板项继续保留为后续专项。
- 本轮新发现缺陷族（多因素/敏感动作契约不齐 + 免登录页跨页签清理顺序）：① `views/login.vue::handlePasskeyLogin` 未消费后端 `verify_totp_for_webauthn_login` 的 1003 与 429 Retry-After，按钮也未禁用，启用 TOTP 的用户用 Passkey 登录无反应且锁定窗口可重复点击；② `utils/crossTabHandlers.ts` 的 `session-ended` 先按 `isAnonymousPath` 早退，/403、/500、/privacy 等白名单页即便内存仍有旧账号会话也不执行 `clearLocalSession()`；③ `views/system/user/profile/totp.vue::handleDisable` 未接入 `useRetryAfterLock`，与 verify 共用后端失败计数的关闭动作忽略 429 Retry-After 且无倒计时/禁用。
- 方案比较：① Passkey 入口：方案 A 仅加提示不改 TOTP/锁状态（无效果且仍可重复点），否决；方案 B catch 调 `startRetryLock(err)` + `code===1003` 置 `totpRequired` + 入口守卫与按钮 `:disabled="retryLocked"`，与密码分支共用既有锁定组件，采纳；方案 C 后端单造 Passkey 业务码（改协议且与密码分支分裂），不取。② 匿名页跨页签：方案 A 保持早退（内存身份残留），否决；方案 B 先判内存 token，有会话即 `clearLocalSession()`，匿名页仅跳过提示/导航，采纳；方案 C 匿名页强制跳登录（打断隐私页等合法阅读），不取。③ TOTP 关闭锁：方案 A 后端去掉关闭接口 Retry-After（削弱防爆破），否决；方案 B 关闭分支共用同一 `useRetryAfterLock` 并绑定按钮倒计时/禁用，采纳。
- 横向检索（四维度）：同一判据——全仓 `useRetryAfterLock(` 仅 `views/login.vue` 与 `views/system/user/profile/totp.vue` 两处调用，登录页密码/Passkey 与 TOTP 启用验证/关闭四个入口现全部接入；`code===1003` 只在登录页消费且 Passkey/密码共用 `totpRequired`；`session-ended` 接收端仅 `crossTabHandlers.ts`；同一入口——登录页两个入口、个人中心 TOTP 两个动作、跨页签接收端均逐一核对，无第三处消费方；同一渲染分支——Passkey 按钮与 TOTP 关闭按钮均复用既有 Element Plus 按钮 loading/disabled 与 `auth.retryIn`/`profile.totp.retryIn` 中英文文案；共享工具全部调用方——`clearLocalSession()` 全部会话出口与 `useRetryAfterLock` 两个调用方均覆盖，受影响 17 个测试文件 219 tests 全绿。

### 31.2 落地与横向检索

- `stepby-vue/src/views/login.vue`：`handlePasskeyLogin` 入口新增 `retryLocked` 守卫；catch 调用 `startRetryLock(err)`，`authErr?.code === 1003` 置 `totpRequired=true`；Passkey 按钮新增 `:disabled="retryLocked"`。
- `stepby-vue/src/utils/crossTabHandlers.ts`：`session-ended` 先检查内存 `store.token`，有会话无条件 `clearLocalSession()` 后再按匿名路径决定是否提示与 `goLogin`。
- `stepby-vue/src/views/system/user/profile/totp.vue`：`handleDisable` 增加 `retryLocked` 守卫、成功 `stopRetryLock()`、catch `startRetryLock(err)`；关闭确认按钮绑定 `:disabled="retryLocked"` 与 `profile.totp.retryIn` 倒计时。
- 测试：`login.captcha.test.ts`（8）、`crossTabHandlers.test.ts`（8）、`login.totp.test.ts`（5）、新增 `totp.retryLock.guard.test.ts`（3）；变化/影响面 17 文件 219 passed / 0 failed。

### 31.3 验证结果

- 目标/影响面：17 个测试文件 219 passed / 0 failed；`npm run typecheck`、`npm run lint`（`eslint . --max-warnings=0`）、Prettier、`scripts/eol_discipline.py` 全部 EXIT=0；`build:prod`/`build:embedded`/`sync:embedded`/`check:embedded` 全部 EXIT=0（1074 文件、`.map=0`、入口 `static/js/index-DuE4yukV.js`）。后端无生产源码改动。
- 运行态核查：后端 8080 保持运行（pid 5980，`/health` status=UP/db=UP/redis=UP）并读取同步后的嵌入产物；`page-loop-probe.mjs` 3 路由（`/index,/monitor/alert,/system/user`）EXIT=0，`pages=3 signalPages=0 backendWarnError=0 dbErrors=0`；按规则只测变化/影响面，未执行全量测试。
- 静态审计三项 EXIT=0（151/151 可达、175 键/301 引用点命中 539 键、OpenAPI 331/427/378 欠账 93 不扩大）；文档门禁 7 PASS / 0 FAIL、11 项手工守卫全部 EXIT=0；lint-staged 备份 `68276b6...` 整树与提交后 `HEAD^{tree}` 相同且 diff 0 文件，已归档包装 `f34f1bb...`；详细文档见 `docs/optimization/admin-console-audit-2026-12-18-b622.md` §9。

## 32. b623 全链路核查优化方案与锁屏解锁/退出时序、改密登出收口治理

### 32.1 发现、方案比较与全链路核查

- 逐 69 张实体表与逐 135 个前端视图以当前源码解析重新生成逐表逐界面操作级记录；第 5 节继续覆盖「前端→数据库全部中间层代码与逻辑专项核查」，逐层核对请求层 429 透传、`useRetryAfterLock` 三个消费点、锁屏/登出/改密会话收口、跨页签广播，以及后端 router/middleware/handler/service/repository/entity 与 DB/shared_store。完整方案、69 表逐表记录、135 视图逐界面记录、中间层专项、11 能力域对标与优先级排序见 `docs/optimization/admin-console-audit-2026-12-18-b623.md`。
- 未完成项复核：b622 的 Passkey 1003/429、匿名页跨页签 `session-ended` 先清内存会话、TOTP 关闭锁定三项均已真实落地，源码接线与测试在当前树中，无占位/TODO/mock；上一轮列出的外部基础设施与产品拍板项（链路追踪、国密、Office 预览、异步大导出、高级筛选另存、handoff IP 绑定）继续保留为后续专项。
- 本轮新发现缺陷族（同一会话不变式在三个入口落实不齐）：① `views/lock.vue::handleUnlock` 未消费 `/unlockscreen` 的 429 + Retry-After——该接口与登录共用 `login_fail:{user}`（5 次 / 5 分钟），锁定期内正确密码也会被拒，但按钮仍可无限提交；② `views/lock.vue::goLogin` 在 `await userStore.logOut()` 之前调用 `lockStore.unlockScreen()`，登出请求未完成时刷新页面会读到「未锁定」，锁屏被一次 F5 绕过；③ `views/system/user/profile/resetPwd.vue` 用 `setTimeout(1500)` + `onBeforeUnmount(clearTimeout)` 延迟登出，后端已递增 `pwd_ver` 使旧 token 失效，用户 1.5s 内切路由/关页签则登出永不发生，留下「后端已撤销、前端仍按登录态渲染」的半登出态。
- 方案比较：① 锁屏解锁：方案 A 仅 toast 提示（仍可重复请求），否决；方案 B 复用 `useRetryAfterLock`，入口早退 + 输入框/按钮禁用 + `common.retryAfterSeconds` 剩余秒数，采纳；方案 C 锁定期隐藏解锁框（用户不知道何时恢复），不取。② 锁屏退出：方案 A 保持先解屏（刷新可绕过），否决；方案 B 先 `await logOut`，成功/失败都在本地收场后再 `unlockScreen` + 回登录页，采纳；方案 C 登出失败不解屏（把用户困在锁屏页），不取。③ 改密登出：方案 A 保留定时器（卸载即取消），否决；方案 B 去掉定时器，`logOut().finally(goLogin)` 与改密同一 Promise 链，采纳；方案 C 只清本地 token 不走远程登出（跨页签广播/在线会话残留），不取。
- 横向检索（四维度）：同一判据——失败计数入口 5 个（密码登录、Passkey 登录、TOTP verify、TOTP disable、锁屏解锁）全部有锁定闸；`useRetryAfterLock(` 全仓 3 个调用方（`views/login.vue`、`views/system/user/profile/totp.vue`、`views/lock.vue`）；`unlockScreen()` 剩登录落地/本地清理与锁屏解锁成功/登出落定后四类调用，无提前解屏；同一入口——锁屏解锁/退出、个人改密逐一核对，无第三处遗漏；同一渲染分支——锁屏输入框/按钮与 TOTP 按钮均复用既有 disabled/倒计时模式与中英文 `retryAfterSeconds`；共享工具全部调用方——`clearLocalSession` 调用点未变，`userStore.logOut()` 仍是唯一远程+本地收场出口。

### 32.2 落地与横向检索

- `stepby-vue/src/views/lock.vue`：引入 `useRetryAfterLock`；`handleUnlock` 入口新增 `retryLocked` 早退，catch 调用 `startRetryLock(err)`，成功后 `stopRetryLock()`；输入框/按钮统一 `:disabled="loading || loggingOut || retryLocked"`，锁定窗口显示 `common.retryAfterSeconds` 剩余秒数并同步 `aria-label`；`goLogin` 改为先 `await userStore.logOut()` 再 `lockStore.unlockScreen()` + `router.push('/login')`。
- `stepby-vue/src/views/system/user/profile/resetPwd.vue`：删除 `onBeforeUnmount`/`logoutTimer`；成功分支在 ElLoading 下 `void userStore.logOut().catch(() => {}).finally(() => { loading.close(); goLogin(); submitLoading = false })`，失败分支仅复位 `submitLoading`。
- 测试：新增 `lockUnlock.b623.test.ts`（2 用例：429 起闸/禁双提交/42s 自动解锁、普通错误不起闸）、`resetPwd.logout.b623.test.ts`（3 用例：响应后卸载仍登出、远程失败仍回登录、改密失败不登出）；更新 `lockLogout.b612.test.ts`（登出未落定不得解屏 + 远程失败仍解屏回登录页）；E2E 手册改密说明同步更新。
- 横向复扫：`useRetryAfterLock` 3 个调用方；失败计数 5 入口全接入；`unlockScreen()` 无提前调用；`clearLocalSession` 调用点不变；普通限流/写闸继续依赖 `request.ts` 的统一 `Retry-After` 秒数提示与各页 submit/row guard。

### 32.3 验证结果

- 目标/影响面：21 个测试文件 **154 passed / 0 failed**；`npm run typecheck`、`npm run lint`（`eslint . --max-warnings=0`）、Prettier、`scripts/eol_discipline.py` 全部 EXIT=0；`build:prod`/`build:embedded`/`sync:embedded`/`check:embedded` 全部 EXIT=0（1074 文件、`.map=0`、入口 `static/js/index-YVQ-Ff2n.js`）。后端无生产源码改动。
- 运行态核查：后端 8080 保持运行（pid 5980，`/health` status=UP/db=UP/redis=UP）并读取同步后的嵌入产物；`page-loop-probe.mjs` 3 路由（`/index,/system/user,/lock`）EXIT=0，`pages=3 signalPages=0 backendWarnError=0 dbErrors=0`；按规则只测变化/影响面，未执行全量测试。
- 静态审计三项 EXIT=0（151/151 可达、175 键/301 引用点命中 539 键、OpenAPI 331/427/378 欠账 93 不扩大）；文档门禁 7 PASS / 0 FAIL / 0 UNRUN、11 项手工守卫全部 EXIT=0；前端提交 `fd41c1b9ee0fa074f334887d11b6a59edbcd6abd`（整树 `c4a75b4cb32f03f66de2d5e192ef24abee009e15`），后端保持 `85b48263e667c882b8f510a7e444b634232787eb`；详细文档见 `docs/optimization/admin-console-audit-2026-12-18-b623.md` §9。

## 33. b624 全链路核查优化方案与旧口令再认证锁定/审计一致性治理

### 33.1 未完成项复核与新缺陷

- b623 三项（解锁 429 闸、退出先撤销后解屏、改密同链登出）逐条读源码复验，回归用例仍绿；没有发现回退。
- 新立 P1：`PUT /system/user/profile/updatePwd` 是第五条验密路径，却既不写 `login_fail:{user}`、也不写 `sys_logininfor`、更不受 5 次锁定约束——持被窃会话者可慢速猜旧口令改密接管，管理员登录日志零可见。修复为 Argon2 前读闸、失败 INCR + 审计、成功 DEL，前端消费 429。
- 新立 P1：锁屏解锁成功后不清零同一枚 `login_fail` 键（登录成功会 DEL）。错 4 次再输对，计数仍 4，下一次手误即锁；b624 在 `unlock_screen` 成功分支 DEL，且不触碰 TOTP 计数。
- 方案取舍：不新造改密专用计数（第二状态源），不把解锁清零扩成 `clear_account_lockouts`（会误清 TOTP）；统一复用 `login_fail:{user}` 与 `fail_count_from_store` 的 fail-closed 判据。阈值/TTL 常量从 `auth_service` 迁入 `shared_store::lockout` 单一事实源。

### 33.2 落地与横向检索

- `stepby-axum/src/service/sys_user_service.rs`：`update_user_password(..., login_ip, user_agent)` 新增 `ensure_password_recheck_allowed`（>=5 → 429 + Retry-After + `log.auth.password_locked` 审计）；旧口令错误 `incr_with_ttl` + `log.auth.update_pwd_failed` 审计 + 400；成功 CAS 后 `store.del` 清零；新增 `write_login_log_best_effort`（`sys_logininfor`，浏览器/OS 复用 auth 解析，写失败只 WARN）。
- `stepby-axum/src/handler/sys_user_handler.rs`：`update_profile_pwd` 增加 `ConnectInfo<SocketAddr>`/`HeaderMap`，用 `extract_client_ip`（含 trusted_proxies）与 UA 取来源；OpenAPI 增补 429。
- `stepby-axum/src/service/auth_service.rs`：`unlock_screen` 成功分支 `store.del(&[fail_key])`；`parse_browser/parse_os` 提升 `pub(crate)` 供改密审计复用。
- `stepby-vue/src/views/system/user/profile/resetPwd.vue`：`useRetryAfterLock` 接线，429 时按钮 disabled + `common.retryAfterSeconds` 剩余秒数，普通 400 可改正重试；成功先 `retry.stop()` 再同链登出。
- 横向：登录/解锁/改密三处旧口令校验现在同键、同阈值、同 fail-closed、同成功清零；`useRetryAfterLock` 调用方 3 → 4；文档订正 b623 “5 次/10 分钟”为“5 次/5 分钟”（`LOGIN_FAIL_TTL=300`）。

### 33.3 验证结果

- 后端：`cargo check`、`cargo fmt --check`、`cargo clippy --all-targets -- -D warnings` 全通过；新增 3 条测试（闸门行为 0/4/5 次、429+Retry-After、畸形 fail-closed、清零恢复；改密五处接线形状锁；解锁成功 DEL 形状锁）全部通过。
- 前端：影响面 10 文件 **37 passed / 0 failed**；`typecheck`、`lint`（max-warnings=0）、Prettier 通过；`build:prod` 1075 文件、`.map=0`、入口 `index-BYW97Ax1.js`，`build:embedded/sync/check` 全 EXIT=0。
- 运行态：3 路由探针 `/index,/system/user,/lock` 为 `pages=3 signalPages=0 backendWarnError=0 dbErrors=0`，`/health` UP；静态审计 151/151、175/301/535、331/427/378 欠账 93 不扩大；按规则只测变化/影响面，未执行全量测试。详细文档见 `docs/optimization/admin-console-audit-2026-12-18-b624.md`。

## 34. b625 全链路核查优化方案与锁屏解锁链契约/可见性治理

### 34.1 未完成项复核与新缺陷

- b624 四项（个人改密接入账号锁定、解锁成功清零、常量单一事实源、改密 429 前端消费）逐条读源码复验，回归用例仍绿；没有发现回退。
- 新立 P1（契约）：`POST /unlockscreen` 错误口令返回 401，同时与 handler OpenAPI 的 `400 密码错误`、前端 `/lock` 分支“401 恒 = 会话失效”的契约、TOTP 关闭二次验密的 400 先例冲突；真机实测前端弹出“登录已过期，请重新登录”，与事实相反。修复为 `ServiceError::bad_request(error.auth.login_failed)`，401 只留给令牌/会话失效。
- 新立 P1（可见性）：锁屏 `.lock-container` 写死 `z-[9999]`，EP 弹层池从 2000 起取号；Playwright 实测 toast z=2014、`elementFromPoint` 命中覆盖层 canvas——错误密码提示、登录过期提示、重登录对话框在锁屏页全部不可见/不可点。修复为挂载时 `useZIndex().nextZIndex()` 取号并绑 `:style`（同 b321/b347/b352 范式）。
- P2：成功响应 `body.code=401` 通道缺 `/lock` 判定，会直接 `triggerReloginDialog()`（在覆盖层下形成不可见模态），补齐与 HTTP 401 分支同口径的 `/lock` 处理。P2：解锁成功丢弃 `verify_result.needs_upgrade`，与登录链不升级遗留 MD5 哈希的行为不一致，成功分支补调 `upgrade_password_if_needed`（best-effort，不改口令/不动 `pwd_ver`）。
- 预先存在的形状锁红：影响面回归暴露 `latestRequest.guard.test.ts` ③ 报 `store/modules/user.ts:35/61` 自建序号（`activePromptSeq`，`git log -S` 定位到 8726c52 b619）。核实为会话提示框世代号（作废迟到确认），非请求竞态计数器；按守卫既定方向在 `AD_HOC_ALLOW` 登记带理由豁免，不放宽判据、保留 stale 反失效断言。
- 方案取舍：不按后端 msg 文案在前端猜（跨语言易碎），不新增专用业务码（过度改契约），不全局调高 EP 初始 zIndex（破坏全站弹层顺序），不逐个 ElMessage 特判更高 zIndex（散点复发）；以返回码契约 + EP 取号池两处单一事实源收口。

### 34.2 落地与横向检索

- `stepby-axum/src/service/auth_service.rs`：`unlock_screen` 错误口令 401→400 并写明三处契约；校验前保留 `password_for_verify = password.clone()`，`with_write_guard` 闭包返回 `verify_result`，成功分支调用 `upgrade_password_if_needed(&user, &password, verify_result)`（失败只 WARN）；新增形状锁 `unlock_wrong_password_is_400_and_success_upgrades_legacy_hash`（压平空白断言 bad_request / 无 unauthorized / 口令副本 / 升级调用）。
- `stepby-vue/src/views/lock.vue`：移除 `z-[9999]`，`useZIndex` + `lockZ = ref(2000)`，`onMounted` 首行 `lockZ.value = nextZIndex()`，模板 `:style="{ zIndex: lockZ }"`；新增静态形状锁 `lockZIndex.b625.test.ts`（2 用例，含反脆弱合成违规）。
- `stepby-vue/src/utils/request.ts`：成功拦截器 `code === 401` 增补 `window.location.pathname === '/lock'` 分支（提示 `common.loginExpired` + `httpStatus=401` + 不弹框）；订正 `/login` 与 `/lock` 的 401 注释；新增 `request.lock401.b625.test.ts`（4 用例：body-401/HTTP 401 同口径不弹框，HTTP 400/body-400 回写后端 msg、无 httpStatus=401、errorHub warning 提示）。
- 契约与允许表同步：`stepby-vue/tests/e2e/deep-e2e.mjs` M41 改为断言 HTTP 400、错误提示选择器补 `.el-message--warning:visible`；`console-allowlist.json` `401-unlockscreen` → `400-unlockscreen`；`oper-log-allowlist.json` `/unlockscreen` 条目 `^HTTP 401$` → `^HTTP 400$`；`stepby-axum/docs/testing-guide.md` 两处 M41 描述同步为 400。
- 横向检索：全仓高 z-index 点仅剩 skip-link（聚焦才显示）、watermark（pointer-events:none）、Tour（引导遮罩刻意置顶），非同类不改；`ServiceError::unauthorized(` 仅剩未认证登录端点与 `From<JwtError>`，已认证端点的二次验密统一 400；`latestRequest.guard.test.ts` 恢复 11/11。

### 34.3 验证结果

- 后端：`cargo fmt --check` EXIT=0；`cargo clippy --lib -- -D warnings` 通过（2m11s）；`cargo build` 通过并重启后端（`/health` UP/db=UP/redis=UP）；新增形状锁与 `unlock_success_clears_login_fail_counter` 各自 1 passed（`cargo test --lib unlock` 中 10 条 lib 单测通过，唯一失败为需外部 Redis 的集成用例，属环境限制）。
- 运行态：API 探针错误口令 `HTTP 400 / code 400 / 用户名或密码错误`、正确口令 `HTTP 200`；Playwright 锁屏探针 lockZ=2014、toast z=2015、文本“用户名或密码错误（追踪号：…）”、`elementFromPoint` 命中 toast、`coveredByLock=false`；探针用户、登录日志、锁定计数已清理（users 0 / logs 恢复基线）。
- 前端：影响面 29 个测试文件 **221 passed / 0 failed**（含新增 6 条与 latestRequest 守卫 11 条）；`npm run typecheck`、改动文件 `eslint`、`prettier --check` 通过；`build:embedded` → `sync:embedded` → `check:embedded` 全 EXIT=0（1075 文件、`.map=0`、入口 `index-DiDDPMo8.js`）。
- 静态审计：`view_reachability_scan.py` 151/151 可达、孤儿 0、断链 0；`perm_key_audit.py` 175 键/301 引用点命中 539 键；`openapi_route_audit.py` 331/427/378 欠账 93 不扩大；盘点基线（本轮无实体/API/路由/菜单变更）69/387/135/443/264。文档门禁 7 PASS / 0 FAIL / 0 UNRUN、11 项手工守卫全部 EXIT=0；按规则只测变化/影响面，未执行全量测试。详细文档见 `docs/optimization/admin-console-audit-2026-12-18-b625.md`。

## 35. b626 全链路核查优化方案与 OAuth state/handoff 发起者绑定治理

### 35.1 未完成项复核与新缺陷

- 上一版遗留的 P2 清单中，“后端 OAuth handoff 发起者/IP 绑定”具备纯后端闭环条件，列为 b626 专题；b625 锁屏解锁返回码 400、提示走 EP 弹层池、两条 401 通道同口径、解锁成功升级遗留哈希与 b619 形状锁豁免逐条复核未回退。
- 新立 P1（登录 CSRF）：OAuth `state` 原为 URL 承载的一次性 Redis 值，只校验存在即消费，不绑定发起浏览器；攻击者可把自己发起的 state 诱导受害者回调消费，造成账号登录/授权错绑。
- 新立 P1（绑定劫持）：OAuth `handoff` 原为 `/oauth-login?handoff=...` URL 承载的一次性凭据，只校验存在即允许当前已登录账号绑定；攻击者可把自己拿到的 handoff 诱导已登录受害者打开，把自己的第三方身份绑到受害者账号。
- 方案取舍：仅 IP 绑定在 NAT/代理共享出口失效且误伤移动网络，否决；绑定登录账号在回调时未登录不可行，否决；采纳 **HttpOnly Cookie nonce（主持有证明）+ 发起 IP 校验（纵深/审计）**，发起时共享存储只存 nonce 的 SHA-256 摘要与发起 IP，回调/绑定时常量时间比较摘要并比对 IP，失败 WARN 且不消费一次性凭据，通过后原子读取并删除。
- 横向同类检索：`state`、`handoff` 同属 URL 承载跳转后消费的一次性 bearer，同批修复；SSO consent ticket 绑定 user_id 且消费需同用户登录态、OAuth 授权码/RT 走 client/PKCE/原子消费、TOTP pending secret 绑定已登录用户、WebAuthn challenge 依赖签名，均不同类不改。

### 35.2 落地与横向检索

- `stepby-axum/src/utils/cookie.rs`（新增）：`cookie_value` 兼容多行 Cookie 头/可选双引号/空值，`build_cookie` 固定 `Path=/; Max-Age=...; HttpOnly; SameSite=Lax` 且 https 追加 `Secure`，`build_clear_cookie` 同属性清除；3 个单测；`utils/mod.rs` 注册 `pub mod cookie;`。
- `stepby-axum/src/service/sys_oauth_service.rs`：`OauthBeginOutcome { vo, state_nonce }`、`OauthCallbackOutcome { result, bind_nonce }`；`OauthStateInfo`/`HandoffInfo` 新增 `initiator_ip`、`browser_nonce_hash`（旧格式缺字段反序列化失败 = 无效）；`begin_oauth(..., tenant_tid, store, client_ip)` 与 `issue_handoff(provider, identity, initiator_ip, store)` 生成 nonce 只存摘要；`oauth_callback(..., client_ip, state_cookie)` 与 `bind_oauth(..., client_ip, handoff_cookie)` 先 `read_redis_string` 非破坏读→`binding_matches` 常量时间比较摘要+IP→失败 WARN 不消费→通过后 `read_and_delete_redis_string` 原子消费并逐字比对；`random_token` 改均匀抽样；形状锁与 b569 测试更新，新增 `oauth_state_and_handoff_require_initiating_browser_and_ip` 与 `binding_matches_requires_cookie_digest_and_ip`。
- `stepby-axum/src/handler/sys_oauth_handler.rs`：新增 `OAUTH_STATE_COOKIE`/`OAUTH_HANDOFF_COOKIE`、`append_set_cookie`、`redirect_with_cookies`；`begin_oauth` 下发 state Cookie；`callback` 读 state Cookie 且全分支清 state Cookie，NeedBind 下发 handoff Cookie（缺 bind_nonce 记 ERROR 跳错误页）；`bind_oauth` 加 ConnectInfo/headers，读取 handoff Cookie、按可信代理取 IP，成功返回 AjaxResult 并清 handoff Cookie；新增单测 `redirect_with_cookies_attaches_clear_and_set_headers`。
- `stepby-axum/src/handler/sso_handler.rs`：删除私有 `cookie_value` 改为复用 `utils::cookie::cookie_value`；`src/integration_tests/sys_oauth.rs` 追加 Redis 集成用例 `test_oauth_state_and_handoff_require_browser_cookie_and_ip`。
- 部署边界记录（未改部署文件）：`nginx.conf` 无独立 `/oauth2/` 反代，provider 未配置 `redirect_uri` 时默认 `${scheme}://${host}/oauth2/callback`；嵌入式同源部署可用，分离部署需显式配置 `redirect_uri`（如带 `/prod-api` 前缀）或补反代 location。
- 文档：`docs/testing-guide.md` 补 OAuth state/handoff 浏览器绑定说明；新增 `docs/optimization/admin-console-audit-2026-12-18-b626.md`；`CHANGELOG.md` 增补 b626 条目。

### 35.3 验证结果

- 后端：`cargo fmt --check` EXIT=0；`cargo clippy --lib -- -D warnings` 通过；`cargo build` 通过；单测 `utils::cookie` 3/3、`handler::sys_oauth_handler` 2/2、`handler::sso_handler` 5/5、`service::sys_oauth_service` 23/23；新增迁移库 LocalStore 回归覆盖 state/handoff 缺失 Cookie、错误 Cookie、错 IP、旧格式拒绝且不消费、正主消费/绑定、重放拒绝；`cargo test --lib --no-run` 编译通过，Redis 集成用例因本机 6379 不可达仅完成编译校验（既有 OAuth 集成用例同样超时，属环境限制）。
- 运行态：新后端 `127.0.0.1:8080` `/health` UP；登录 admin 后创建临时 provider b626_probe：authorize 200 且下发 `stepby_oauth_state=<32位>; Path=/; Max-Age=600; HttpOnly; SameSite=Lax`；回调缺/错 Cookie 307 state_invalid+清 Cookie，正主首次通过 state 校验并消费、重放 307 state_invalid；handoff 缺/错 Cookie、错 IP、旧格式均 400 handoff_invalid 且 kv 未消费，正主 200 绑定成功+清 handoff Cookie，重放 400；探针数据清理后 provider=4、oauth kv 为空、sys_oauth_user 无 b626_probe、oper/audit/login 计数恢复基线。
- 静态审计：`view_reachability_scan.py` 151/151、孤儿 0、断链 0；`perm_key_audit.py` 175 键/301 引用点命中 539 键；`openapi_route_audit.py` 331/427/378 欠账 93 不扩大；盘点基线（本轮无实体/API/路由/菜单变更）69/387/135/443/264；文档门禁 7 PASS / 0 FAIL / 0 UNRUN、11 项手工守卫 EXIT=0；按规则只测变化/影响面，未执行全量测试。详细文档见 `docs/optimization/admin-console-audit-2026-12-18-b626.md`。

## 36. b627 全链路核查优化方案与部署反代/前端代理链路一致性治理

### 36.1 未完成项复核与新缺陷

- b626 的 OAuth Cookie 绑定（`utils/cookie.rs`、`state`/`handoff` HttpOnly nonce + 发起 IP 校验、失败不消费与原子消费）逐条复核未回退；b625 锁屏解锁契约/提示层级保持。
- b626 §7 遗留「部署边界」立为 b627 专题：`nginx.conf` 与 Helm ConfigMap 无独立 `/oauth2/` 反代，默认回调 `${scheme}://${host}/oauth2/callback` 会落入 SPA fallback；两份配置 `/prod-api/` 使用 `Host $host` 丢失非默认端口（compose WEB_PORT=8088 等）；Vite 原内联 `buildProxy` 缺 `/oauth2`、`/uploads`，且 API 前缀 `changeOrigin:true` 会把 Host 改为后端内部地址导致 authorize 的 `redirect_uri` 指向 `localhost:8080`。
- 方案取舍：A 逐 provider 手工配置带 `/prod-api` 前缀的 `redirect_uri`（易漏且 dev/preview 仍坏，否决）；C 改后端默认回调前缀（破坏对外契约，否决）；采纳 **B 反代层统一补齐**：nginx/Helm 新增 `/oauth2/` 反代并保留 `$http_host`/`X-Forwarded-Proto`，Vite 抽离 `vite/proxy.ts` 统一 dev/preview 代理，补具体优先的 OAuth 子规则与 `/uploads`，同步文档/配方/守卫测试。
- 横向排查：全仓 `Host $host` 仅余 `/ws`、`/uploads/`、`/swagger-ui`（不参与 OAuth 回源地址）；`sys_tenant_domain_service::normalize_domain` 已剥离 `:端口`，`$http_host` 不破坏域名匹配；`trusted_proxies`/`trusted_forwarded_proto` 信任边界沿用 b547/b626；PWA `navigateFallbackDenylist` 已含 `/oauth2/callback`。

### 36.2 落地与横向检索

- `stepby-vue/nginx.conf` 与 `deploy/helm/stepby/templates/configmap-nginx.yaml`：顶部注释路由清单补 OAuth；`/prod-api/` 的 `Host` 由 `$host` 改 `$http_host`；新增 `location /oauth2/`（`proxy_pass http://stepby_backend;`、`Host $http_host`、`X-Real-IP`、`X-Forwarded-For`、`X-Forwarded-Proto $scheme`、`proxy_read_timeout 60s`）；保留上传 10m limit、安全头、SW 禁缓存、`.map` deny 与 SPA fallback。
- `stepby-vue/vite/proxy.ts`（新增）：导出 `buildProxy(target)`，在通用 `/dev-api`、`/prod-api`、`/stage-api` 前加入具体 `/dev-api/oauth2`、`/prod-api/oauth2`、`/stage-api/oauth2`（`changeOrigin:false` + 对应 rewrite），新增 `/oauth2`（`changeOrigin:false`）与 `/uploads`，保留 `/ws`、springdoc、swagger-ui；`vite.config.ts` 改为 import 复用，移除内联 `buildProxy`。
- `stepby-vue/src/utils/deployProxy.guard.test.ts`（新增 4 用例）：断言 `/oauth2`、`/uploads`、三个 API 前缀 OAuth 子规则顺序/`changeOrigin`/rewrite、nginx `/oauth2/` 与 `/prod-api/` 配置、`vite.config.ts` 单一实现。
- 文档/配方：`deploy/helm/stepby/README.md`、`deploy/README.md` 路由清单补 `/oauth2`；`stepby-axum/docs/deployment.md` 示例 nginx 补 `/oauth2/` 与 `/prod-api/` `$http_host`；`stepby-vue/tests/e2e/RUN-RECIPE.md` §(4) 增加 `/oauth2/callback?code=x&state=missing` 期望 307 的实测命令；`stepby-axum/docs/testing-guide.md` 补 b627 代理验证口径；新增 `docs/optimization/admin-console-audit-2026-12-18-b627.md`；`CHANGELOG.md` 增补 b627 条目。

### 36.3 验证结果

- 前端：`prettier --write` 改动 TS 文件完成；`eslint vite/proxy.ts src/utils/deployProxy.guard.test.ts --max-warnings=0` EXIT=0（`vite.config.ts` 在 eslint ignore pattern 内）；`npm run typecheck` EXIT=0；`npx vitest run src/utils/deployProxy.guard.test.ts` 4/4 passed；`npm run build:prod` EXIT=0；`npm run build:embedded` EXIT=0；`npm run check:embedded` EXIT=0（入口 `static/js/index-DiDDPMo8.js`，`.map=0`，1075 文件）。
- 配置一致性：`helm_nginx_conf_render_check.py` 无法运行（本机 Docker daemon 不可用、无本地 helm，`helm template` 走 `docker run alpine/helm:3.14.4` 连接 npipe 失败）；离线校验 `_logs/b627_offline_nginx_check.py` 提取 ConfigMap `default.conf` 块反缩进与 `nginx.conf` 比对：86 条指令一致、括号配对 depth=0、`/oauth2/` 与 `/prod-api/` 断言通过 EXIT=0（未执行容器内 `nginx -t`，以结构校验替代并记录限制）。
- 运行态：后端 `127.0.0.1:8080/health` UP；Vite dev 5174 轮询就绪后实测 `/oauth2/callback?code=x&state=missing` → 307 到 `http://127.0.0.1:5174/oauth-login?error=...` + 清 state Cookie；`/dev-api/oauth2/callback?code=x&state=missing` → 307 且 Location 为 5174（证明 `changeOrigin:false` 保留 Host:Port、rewrite 剥离前缀）；`/uploads/__b627_missing__.txt` → 401 `application/json`（命中原后端而非 SPA HTML）；后端直连 HEAD `/oauth2/callback?...` → 307；探针后 Vite 已停止（`PORT5174_LISTEN=False`）。
- 静态审计：`view_reachability_scan.py` 151/151 可达、孤儿 0、断链 0；`perm_key_audit.py` 前端 175 键/301 引用点、后端 539 有效键通过；`openapi_route_audit.py` 331/427/378 欠账 93 不扩大；盘点基线（本轮无实体/API/路由/菜单变更）69/387/135/443/264。
- 文档门禁与悬挂审计：`run-gates.py --only doc` 7 PASS / 0 FAIL / 0 UNRUN（262s）；11 项手工守卫全部 EXIT=0；提交后 `dangling_audit.py` 发现 lint-staged 自动备份 a898323（tree 与 HEAD 96c3c0d 逐字符相同、diff 0 文件，无独有内容），已并入 `refs/archive/lint-staged-backups`（归档包装 0b9151c，archived 405 枚）并在基线 dispositions 登记证据，根仓 amend 残余 1923a34（仅差 3 份 docs 文档与基线更新，旧提交所有文件均落地 b5770f9、无独有文件）亦已登记 dispositions 并刷新基线（根 12 / axum 6 / vue 26），复跑只读审计合计 44 枚 EXIT=0。按规则只测变化/影响面，未执行全量测试。详细文档见 `docs/optimization/admin-console-audit-2026-12-18-b627.md`。

## 37. b628 全链路核查优化方案与高级筛选方案另存（个人列表筛选视图）

### 37.1 未完成项复核与方案取舍

- b627 的 nginx/Helm `/oauth2/` 反代与 `/prod-api/` `$http_host`、`vite/proxy.ts` 统一代理及 `/uploads`/OAuth 子规则、守卫测试逐条复核未回退；b626 OAuth state/handoff Cookie/IP 绑定与 b625 解锁契约/提示层级保持。
- b627 §7 剩余 P2 候选为链路追踪、国密/全链路加密、Office 在线预览、通用异步大导出、高级筛选方案另存；复核后选择**高级筛选方案另存**：可复用既有 `sys_user_pref.extra` 扩展 JSON 列与现有个人偏好接口/写闸，无需 schema 迁移或外部基础设施，可真实闭环；其余四项继续独立立项。
- 方案比较：A 仅扩展 localStorage / `useSearchPersistence`（单浏览器、不支持跨设备/多方案、清缓存丢失，否决）；B 新建筛选方案表/字段（需迁移、实体、仓储、权限与清理，成本高，否决）；C 复用 `sys_user_pref.extra.filterSchemes` + 当前用户写闸 + 前端 `useCrudTable` 自动注册上下文 + Navbar 菜单（采纳）。
- 方案边界：保存与 URL query 同步口径一致的标量筛选条件（排除分页/空值/页面默认值），不保存页面私有日期区间等非 URL 同步 ref；query 仅允许 string/number/bool 标量，自动剔除 `pageNum`/`pageSize`，拒绝嵌套/数组/`__proto__`/`prototype`/`constructor`。

### 37.2 落地与横向检索

- 后端：`src/service/sys_user_pref_service.rs` 新增 `SavedFilterScheme`、`FilterSchemeSaveDto`、`list_filter_schemes`、`save_filter_scheme`、`delete_filter_scheme` 与 `extra_object`/`extra_with_json_key`/`extra_filter_schemes`/`extra_with_filter_schemes`；写 `extra.filterSchemes` 保留 `tourSeenVersion` 与未知扩展键，空列表移除 `filterSchemes` 键，单个损坏方案读取跳过；写闸走 `write_guard::user_pref_key(user_id)`；名称 1–30 字符无控制字符、`pageKey` 以 `/` 开头无空白/`?`/`#`/`//` ≤200 字符、query 标量白名单/50 键/值 500 字符/序列化 32KB、总 30/单页 10、同页同名覆盖保留 id、按 id 更新页面匹配且禁同页重名、删除不存在 404、并发冲突 429、方案 id `fs_<uuid simple>`。
- 接口：`GET/POST /system/profile/filter-schemes`、`DELETE /system/profile/filter-schemes/{schemeId}`（仅需登录、无 RBAC，`middleware/permission.rs` 白名单登记并更新单测）；`handler/sys_user_pref_handler.rs` 增加 handler 与 utoipa 注解；`router/sys_user_pref_router.rs` 注册路由；`src/docs.rs` 注册 OpenAPI；`src/integration_tests/sys_user_pref.rs` 新增集成测试。
- 前端：`types/api/system/pref.ts` 与 `api/system/pref.ts` 增加筛选方案类型与 3 个 API；新增 `composables/useFilterSchemes.ts`（活动上下文注册/令牌清理、缓存与并发加载去重、保存/删除以服务端完整列表替换缓存、`clearFilterSchemeCache` 丢弃旧账号在途响应）；新增 `components/FilterSchemeMenu/index.vue`（Navbar 仅当前列表页注册上下文后显示，保存弹窗/30 字限制/同页同名覆盖提示/应用/重置/管理删除/键盘可达，i18n zh-CN+en-US `filterScheme`）；`useCrudTable.ts` 新增 `snapshotFilterQuery()`（按 `QUERY_DEFAULTS` 只取非默认标量，剔除分页/空值/对象）与 `applyFilterScheme()`（先 `onReset`+`resetFields`+`resetQueryDefaults` 再按当前 `queryParams` 自有键白名单注入并 `handleQuery`），`onMounted/onActivated` 注册、`onDeactivated/onScopeDispose` 摘除；`Navbar.vue` 挂载菜单；`store/modules/user.ts clearLocalSession()` 调 `clearFilterSchemeCache()` 防切号泄漏。
- 测试：后端新增 `filter_schemes_roundtrip_and_keep_tour_and_unknown_keys`、`normalize_filter_query_accepts_scalars_only`、`filter_scheme_crud_uses_real_db_and_local_store`；前端新增 `useFilterSchemes.test.ts`（4）、`filterSchemeWiring.test.ts`（4）、`FilterSchemeMenu/index.test.ts`（4）。
- 文档/配方：新增 `docs/optimization/admin-console-audit-2026-12-18-b628.md`；`CHANGELOG.md` 增补 b628；`stepby-axum/docs/testing-guide.md`、`stepby-vue/tests/e2e/RUN-RECIPE.md` 补充 b628 验证口径。

### 37.3 验证结果

- 后端：`cargo test --lib service::sys_user_pref_service` 13/13 通过（`_logs/b628_axum_service.log`）；`cargo clippy --lib -- -D warnings` EXIT=0；`cargo test --lib --no-run` EXIT=0；停旧进程后 `cargo build` 成功；`integration_tests::sys_user_pref` 3 条因本机 6379 无 Redis 在 `TestContext::new()` 超时失败（环境限制，失败在测试脚手架而非断言）。
- 前端：目标测试 8/8 + 菜单 4/4，关联测试 230/230；`npm run typecheck`、目标文件 `eslint --max-warnings=0`/prettier 通过；`build:prod`、`build:embedded`、`sync:embedded`、`check:embedded` 通过（入口 `static/js/index-DurLAvzK.js`、`.map=0`、1076 文件，产物可检索 `filterScheme`）。
- 运行态：新二进制以独立探针库在 `127.0.0.1:18080` 启动运行 `_logs/b628_probe.py` 23/23 PASS（登录/偏好基线/空列表/保存过滤 query/同名覆盖保留 id/按 id 改名/7 类非法输入 400/多页方案/列表/删除与重复删除 404/偏好与 `tourSeenVersion` 不变/未登录 401/清理/嵌入 `/` 与入口 JS 200）；探针后删除探针库并恢复 8080 服务 `/health` UP。
- 静态审计：`view_reachability_scan.py` 151/151 可达、孤儿 0、断链 0；`perm_key_audit.py` 前端 175 键/301 引用点、后端 539 有效键通过；`openapi_route_audit.py` 334/430/380 欠账 93 不扩大；`ts_export_audit.py` 通过；盘点（实体 69 / views 135 / 菜单 264 不变；API 导出函数当前解析 387、OpenAPI 声明 430/运行面 380 较 b627 各 +3）。
- 文档门禁与悬挂审计：提交前 `run-gates.py --only doc` 7 PASS / 0 FAIL / 0 UNRUN 与 11 项手工守卫全部 EXIT=0（以 `_logs/b628_*` 为准）；`dangling_audit.py` 提交前后核查并处理新增悬挂（如有）；三仓 clean、根仓子模块指针一致；按规则只测变化/影响面，未执行全量测试。详细文档见 `docs/optimization/admin-console-audit-2026-12-18-b628.md`。

## 38. b629 全链路核查优化方案与 Office 文档在线预览（docx/xlsx/pptx）

### 38.1 未完成项复核与方案取舍

- b628 的 `sys_user_pref.extra.filterSchemes` 筛选方案 CRUD、校验白名单、写闸、Navbar 菜单与 `useCrudTable` 上下文接线逐条复核未回退；b627 代理、b626 OAuth 发起者绑定、b625 解锁契约保持。
- b628 §7 剩余 P2 候选为链路追踪、国密/全链路加密、Office 在线预览、通用异步大导出、团队共享筛选视图；复核后选择**Office 在线预览**：仓库已有 `calamine`/`zip`/`quick-xml` 依赖，上传白名单已有 `doc/docx/xls/xlsx`，无需数据库迁移或外部转换服务即可真实闭环；其余项继续独立立项。
- 现状缺口：文件管理页预览仅支持图片/PDF/TXT，上传白名单虽允许 `doc/docx/xls/xlsx` 但 Office 文档只能下载无法在线查看。
- 方案比较：A 接入 LibreOffice/OnlyOffice 转换服务（需外部进程/容器、文件外发与临时目录治理，成本高，否决）；B 前端 JS 解析（体积大、资源上限不可控，否决）；C 后端 Rust 原生 OOXML 解析为结构化 JSON（docx/pptx 用 `quick-xml`，xlsx 用 `calamine`）+ 存储有界读取 + `spawn_blocking` + 重资源闸 + 前端预览弹窗（采纳）。
- 方案边界：只支持现代 OOXML `.docx/.xlsx/.pptx`；legacy `.doc/.xls` 明确返回 400 不支持并继续仅下载，不做假转换/占位；`pptx` 纳入通用上传白名单；预览接口沿用 `system:file:download` 权限并纳入 `HeavyEntry::FileOfficePreview`。

### 38.2 落地与横向检索

- 后端：新增 `src/common/office_preview.rs`（docx 段落/标题/列表/表格/实体、xlsx `worksheet_cells_reader` 多表与日期格式、pptx `presentation.xml`+rels 顺序与缺失发现；归档条目 ≤512 / 单条 16MB / 总 32MB / 文本 60,000 字符 / docx 300 块 100×30 / xlsx 8 表 200 行 50 列 8000 格 1000 字符 / pptx 60 页 30 段；截断 `truncated=true`；损坏 fail-closed 400、超限 413；6 个单测）；`StorageBackend::read_limited` 贯通 Local（`File::take(max+1)` 防 TOCTOU、413 映射）/S3（限长响应、缺失 None）/Traced/Hot/MockBackend，`s3.rs` 内容类型补 `pptx`；`handler/file_handler.rs` 新增 `FilePreviewQuery` 与 `GET /system/file/preview`（名称校验→扩展名白名单→取重资源闸→`read_limited` 16MB→`spawn_blocking` 解析→`AjaxResult`）；`file_router.rs` 注册、`permission.rs` 映射 `system:file:download` 并更新单测（59/59）、`docs.rs` 注册 OpenAPI；`resource_gate.rs` 新增 `FileOfficePreview`（ENTRY_COUNT=20、label `file:office-preview`、permits=2、index=19、接线反查 `spawn_blocking(move || {`）；`config.toml`/`config.toml.example`/`settings.rs default_common_allowed_exts()` 增加 `pptx`（既有 ZIP magic 已覆盖）；双语 locale 新增 5 个 preview 错误键；修复 `sys_oauth_handler.rs` 测试 `manual_contains` 预存 clippy 问题；`integration_tests/file_common.rs` 新增 `test_file_office_preview_chain`。
- 前端：`api/system/file.ts` 新增 `OfficePreviewResult` 系列类型与 `previewOfficeFile(fileName, signal?)`（GET `/system/file/preview`、`LONG_TASK_TIMEOUT`、支持 AbortSignal）；`views/system/file/index.vue` 预览列新增 `isOffice` 可点击/键盘入口与 Office 弹窗（docx 标题/段落/列表/表格，xlsx 多工作表 el-tabs + 首行表头 + 横向滚动 + 越界回退，pptx 幻灯片卡片，截断 alert 与空态），与 PDF/TXT 共用 `previewGuard` 最新票据、`previewController` 取消与 `onBeforeUnmount` 清理，打开任一预览先收起其它，失败/空 data 关闭并收尾 loading；`extOptions`/`extToMime`/`extTagType` 纳入 pptx；i18n zh-CN/en-US `tool.ts` 新增 previewOffice/truncated/failed/sheet/slide/noContent/ariaLabel；目标 5 文件 39/39、i18n 72/72、typecheck/eslint/prettier/build 四连通过（1077 文件、入口 `index-tJ5keAle.js`、`.map=0`）。
- 文档/配方：新增 `docs/optimization/admin-console-audit-2026-12-18-b629.md`；`CHANGELOG.md` 增补 b629；`stepby-axum/docs/testing-guide.md`、`stepby-vue/tests/e2e/RUN-RECIPE.md` 增补 Office 预览验证口径。

### 38.3 验证结果

- 后端：`cargo fmt --all`、`cargo clippy --lib --bins --tests -- -D warnings` 通过；目标单测 `common::office_preview` 6/6、`common::resource_gate` 11/11、`handler::file_handler` 7/7 复跑通过（另有 permission 59/59、docs 1/1、upload 78/78、storage 32/32、settings 45/45、health 14/14）；`cargo test --no-run` 全测试目标编译通过（`_logs/b629_cargo_test_norun.log`）；`cargo build` 重建成功。
- 运行态：新二进制以独立探针库在 `127.0.0.1:18080` 运行 `_logs/b629_probe.py` 25/25 PASS（登录、未登录 401、docx 结构含 heading/paragraph/list/table/实体、xlsx 多表与数值、pptx rels 幻灯片顺序、损坏 400、legacy doc 400 unsupported、缺失 404、路径穿越 400、513 条目 ZIP 413、`/metrics` 含 `file:office-preview`、嵌入入口 JS 200、上传文件清理）；探针后删除探针库并恢复 8080 新服务 `/health` status/db/redis 全 UP。
- 静态审计：`view_reachability_scan.py` 151/151、孤儿 0、断链 0；`perm_key_audit.py` 前端 175 键/301 引用点、后端 540 键通过；`openapi_route_audit.py` 文档出口 335 / 声明 431 / 运行面 381、基线欠账 93 不扩大；`ts_export_audit.py` 89/89/89/89 通过。
- 文档门禁与悬挂审计：`run-gates.py --only doc` PASS 7/7（537s，`_logs/b629_gates_doc.log`）；11 项手工守卫全部 EXIT=0（含 `doc_num_guard.py` 同步 AGENTS.md 为 20 入口/32 接线点，`_logs/b629_manual_guards.log`）；提交前 `dangling_audit.py` 合计 44 枚基线无新增，提交后按 lint-staged 备份归档流程更新归档引用与基线并复跑审计通过；三仓 clean、根仓子模块指针与两个子仓 HEAD 一致；ignored `_logs` 不提交；按规则本轮只测变化/影响面，未执行全量测试。详细方案与逐表/逐界面/中间层/对标记录见 `docs/optimization/admin-console-audit-2026-12-18-b629.md`。

## 39. b630 全链路核查优化方案与团队共享筛选视图（同租户筛选方案共享）

- **选题与方案**：复核剩余 P2（链路追踪、国密/全链路加密、通用异步大导出、团队共享筛选视图）后选择团队共享筛选视图：承接 b628 个人筛选方案，继续复用 `sys_user_pref.extra.filterSchemes` 与登录态接口，不新增表/迁移/权限键/外部服务即可真实闭环；A 新建共享表/ACL 迁移成本高，B 本地/URL 分享不能跨设备管理且易泄漏，C 复用偏好扩展 JSON + shared/ownerName + 同租户投影查询 + 前端共享区/分享开关/取消分享采纳。
- **后端真实实现**：`repository/sys_user_pref.rs` 新增 `find_tenant_pref_extras(tenant_id)`（`select_only` 投影 `(user_id, extra)` + tenant 过滤 + `LIKE '%"shared":true%'` 粗筛）；`service/sys_user_pref_service.rs` 新增 `MAX_SHARED_FILTER_SCHEMES=50`、`SavedFilterScheme.shared`（`#[serde(default)]` 兼容旧 JSON）/`owner_name`、`FilterSchemeSaveDto.shared: Option<bool>`、`SharedFilterSchemeQuery`、保存/共享共用 `validate_filter_scheme_page_key`（trim、1..=200、`/` 开头、无 `//`/空白/`?`/`#`，非法 400 双语）、`list_shared_filter_schemes(user_id, tenant_id, page_key)`（同租户、排除自己、解析过滤 `shared && page_key`、owner 空回退“团队成员/Team member”、updatedAt 倒序、截断 50）；`save_filter_scheme(user_id, tenant_id, owner_name, dto)` 接 `operator.username()` 快照（trim/空兜底/截 64），新建默认 false，按 id 更新与同名覆盖未传保留原状态（共享刷新 owner、取消清空），写库前 `model.tenant_id=tenant_id`。`handler/sys_user_pref_handler.rs` 新增共享查询 handler 与 utoipa path `/system/profile/filter-schemes/shared` 并保存传 owner；`router/sys_user_pref_router.rs` 注册 `GET /system/profile/filter-schemes/shared`；`middleware/permission.rs` 加登录白名单与单测；`docs.rs` 注册 handler 与 expected path。横向预存修复：`sys_user_pref` upsert 的 SQLite/PostgreSQL `ON CONFLICT(user_id) DO UPDATE` 与 MySQL `ON DUPLICATE KEY UPDATE` 同步 `tenant_id`，防租户迁移后共享方案留旧租户；新增 `shared_filter_schemes_are_tenant_scoped_and_unshareable`（共享/隔离/排除自己/非法 pageKey/同名覆盖保留/取消/旧 JSON）与 `pref_upsert_moves_tenant_id_with_operator` 两个单测；`integration_tests/sys_user_pref.rs` 第 9 节新增共享断言。
- **前端真实实现**：`types/api/system/pref.ts` 加 `shared`/`ownerName`；`api/system/pref.ts` 新增 `listSharedFilterSchemes(pageKey)`；`useFilterSchemes.ts` 增加 `sharedSchemes/sharedPageKey/sharedLoaded/sharedLoading` 与 `loadShared(pageKey, force)`（并发去重、切页清空 bump epoch、强制刷新、失败可重试）与 `invalidateShared`，`clearFilterSchemeCache()` 同步复位并丢弃在途旧响应防切号；`FilterSchemeMenu/index.vue` 角标统计个人+共享，下拉新增“团队共享”区（加载/空态、方案名+分享人、tooltip、`applyShared:<id>` 应用重查），展开与 pageKey 变化刷新共享区，保存弹窗新增“分享给团队成员”勾选（打开重置、`onSharedChange` 归一 boolean），管理弹窗新增“已共享”徽标与分享/取消分享按钮（`togglingId` 行级 loading 并与删除互斥），共享方案应用仍走 `useCrudTable.applyFilterScheme` 白名单；zh-CN/en-US `filterScheme` 新增 13 键；`useFilterSchemes.test.ts` 6 例、`FilterSchemeMenu/index.test.ts` 7 例、接线 4 例共 17/17，i18n 6 文件 79/79。
- **横向影响核查**：旧数据缺 `shared`/`ownerName` 默认 false/None；租户隔离仓储+服务双层校验并覆盖租户 7/8 与 upsert 迁移；owner 仅用户名不泄漏昵称/邮箱；同名覆盖未传 shared 保留原状态（运行态验证）；共享列表上限 50 与个人 30/单页 10 保持；跨页/切号 sharedEpoch 丢弃旧响应，菜单 loading 与删除互斥；保存/查询 pageKey 同口径校验；权限白名单/路由/OpenAPI 同步，OpenAPI 审计 336/432/382 基线欠账 93 不扩大；无新表/迁移/配置/资源闸/菜单/权限键，b629 Office 预览与 b628 个人方案无退化。
- **验证**：后端 fmt/clippy（`-D warnings`）通过，`cargo test --lib service::sys_user_pref_service` 15/15、`middleware::permission::tests::test_pref_routes_login_only`、`docs::tests::registered_paths_contain_operations` 通过，`cargo test --no-run` 全测试目标编译与 `cargo build` 重建通过；前端目标 3 文件 17/17、i18n 6 文件 79/79、typecheck/lint/prettier 通过，`build:prod`→`build:embedded`→`sync:embedded`→`check:embedded` 通过（入口 `static/js/index-BLJLV4gX.js`、1078 文件、`.map=0`）；独立探针库 18080 运行 `_logs/b630_probe.py` 18/18 PASS 后清理并恢复 8080 `/health` UP；静态审计 view 151/151、perm 175/301 与 540 键、OpenAPI 336/432/382 欠账 93、ts-export 通过；文档门禁 `run-gates.py --only doc` PASS 7/7、11 项手工守卫 EXIT=0；悬挂审计与 baseline 按流程更新；三仓提交 clean、子模块指针一致，ignored `_logs` 不提交；按规则本轮只测变化/影响面，未执行全量测试。详细记录见 `docs/optimization/admin-console-audit-2026-12-18-b630.md`（69 实体表逐表、135 views 逐界面、中间层与国内外对标、优先级、F1–F4 落地证据）。

## 40. b631 全链路核查优化方案与请求链路追踪（进程内请求时间线 + W3C traceparent + 运行监控页链路面板）

- **选题与方案**：复核剩余 P2（链路追踪、国密/全链路加密、通用异步大导出、团队共享筛选细粒度）后选择请求链路追踪：复用现有 `observability`、`request_id` 中间件与运行监控页，不新增表/迁移/权限键/外部服务即可真实闭环；A 外部 APM（OTel Collector + Jaeger/Tempo）需新增基础设施与部署编排，否决；B 仅响应计时无阶段 span 与嵌套关系，否决；C 进程内有界 `TraceBus`（最近 200 条、单链路最多 64 子 span）+ W3C `traceparent` 解析/生成/回写 + RAII 阶段 span + 最内层 handler span 中间件 + 运行监控页“链路追踪”tab 与 span 瀑布详情采纳。
- **后端真实实现**：新增 `src/observability/trace.rs`（`TraceSpanRecord`/`TraceRecord`/`TraceBus`/`TraceCollector`/`SpanGuard`/`ResolvedTrace`；`TraceBus::global()`；W3C `parse_traceparent` 严格校验长度/十六进制/全零/`ff`/`00` 严格 4 段/高版本附加段/≤256；合法入站沿用 trace-id、parentSpanId 与 sampled 位，非法/缺失生成 32 位 hex trace-id 默认采样；`write_trace_headers` 回写 `X-Trace-Id` 与 `traceparent`；`stage`/`handler_span`/`handler_stage_middleware`；6 个单测覆盖校验/复用/嵌套排序/未采样/有界总线/作用域外 noop）。`observability/mod.rs` 把 `traces: Arc<TraceBus>` 接入 `Observability`。`middleware/request_id.rs` 创建采集器并以 `CURRENT_TRACE.scope` 包裹下游，完成时写入总线并回写响应头，保留既有 `X-Request-Id`/`CURRENT_REQUEST_ID`/`CURRENT_REQUEST_PATH`/错误体 `trace_id` 契约，`path` 优先 `MatchedPath` 路由模板并归一前缀、fallback `normalize_path_for_telemetry` 防高基数；新增 2 个单测。中间件阶段埋点：`request_timeout`/`auth`/`rate_limit`/`pwd_gate`/`idempotency`/`permission`/`op_recording`/`response_cache`/`oper_log`/`export_gate` 各入口 RAII `stage(...)`（`export_gate` 保持 `precheck(` 词法早于 `next.run(req)` 并通过 2/2 测试）；`router/mod.rs` 最内层挂 `handler_stage_middleware`，CORS 允许 `traceparent` 并暴露 `x-trace-id`/`traceparent`。`router/monitor_observability_router.rs` 注册 `GET /monitor/trace/list`、`GET /monitor/trace/{traceId}`、`DELETE /monitor/trace/clear` 并保持 `platform_only_guard`；`handler/monitor_observability_handler.rs` 新增 `TraceQueryDto`、`trace_list`（过滤分页；空白忽略、method 大小写不敏感、path/requestId 子串忽略大小写、status 精确、minDurationMs 含下界）、`trace_detail`（兼容 requestId，404 `error.monitor.trace_not_found`）、`trace_clear`（返回 `cleared`）与过滤单测；`middleware/permission.rs` 映射 `monitor:slowSql:list`/`monitor:slowSql:remove` 并更新 `test_observability_perms` 与路由清单；`docs.rs` 注册 3 handler、`TraceRecord`/`TraceSpanRecord` schema、`monitor-observability` tag 与 expected paths；`locales/zh-CN.yml`/`en-US.yml` 在既有 `error.monitor` 下增加 `trace_not_found`。
- **前端真实实现**：`api/monitor/observability.ts` 新增 `TraceSpanRecord`/`TraceRecord`/`TraceQueryParams` 与 `listTraces`/`getTraceDetail`/`clearTraces`；`views/monitor/observability/index.vue` 新增“链路追踪”tab（method select GET/POST/PUT/PATCH/DELETE、path/requestId 输入、minDurationMs select 100/300/1000/3000，查询/重置，刷新/清空链路带 confirm、防重入与 `v-hasPermi=['monitor:slowSql:remove']`，列表列与分页/ListEmpty/错误条，操作查看链路打开详情弹窗展示元信息与 spans 表格/瀑布轨道并对 NaN/负值/越界保护，筛选 trim 与 method 大写，`traceListGuard`/`traceDetailGuard` 用 `createLatestGuard` 防旧响应，`loadAll` 纳入 `getTraceList`，清空成功先刷新再提示）；zh-CN/en-US `monitor.ts` 新增 `observability.tab.trace` 与 `observability.trace.*` 完整双语文案；`observabilityPage.test.ts` 新增 5 个链路用例并更新既有断言。
- **横向影响核查**：W3C 畸形头拒绝与再生、高版本兼容；flags=00 不落缓冲但回写同 trace-id；既有请求 ID/错误体 trace_id/操作日志落库契约不变；RAII 提前返回/错误路径仍落 span 且清理活动栈；单链路 64/总容量 200 有界防无限增长、作用域外 noop；路径模板化与不采集请求体/敏感头控制高基数与隐私；权限复用慢 SQL 键且仍仅平台观测面，未登录 401、详情未找到 404 双语；OpenAPI 339/435/385 基线欠账 93 不扩大，perm 175/302 与 540 键、view 151/151、ts-export 89/89 通过；前端 latest guard、清空确认防重入、瀑布 NaN/越界保护、i18n 对齐、嵌入构建通过；零迁移/零新表/零外部服务，b630 共享筛选与 b629 Office 预览无退化。
- **验证**：后端 fmt/clippy（`-D warnings`）通过，trace 6/6、request_id 14/14、export_gate 2/2、test_observability_perms 1/1、docs 1/1、trace_filter 1/1 通过，`cargo test --no-run` 与 `cargo build --bin stepby-axum` 通过；前端目标 14/14、i18n 72/72、typecheck/lint/prettier 通过，`build:prod`→`build:embedded`→`sync:embedded`→`check:embedded` 通过（入口 `static/js/index-Ces_l6hW.js`、1078 文件、`.map=0`）；独立探针库 18080 运行 `_logs/b631_probe.py` 20/20 PASS 后清理并恢复 8080 `/health` UP；静态审计 view 151/151、perm 175/302 与 540 键、OpenAPI 339/435/385 欠账 93、ts-export 89/89 通过；文档门禁 `run-gates.py --only doc` PASS 7/7、11 项手工守卫 EXIT=0；悬挂审计与 baseline 按流程更新；三仓提交 clean、子模块指针一致，ignored `_logs` 不提交；按规则本轮只测变化/影响面，未执行全量测试。详细记录见 `docs/optimization/admin-console-audit-2026-12-18-b631.md`（69 实体表逐表、135 views 逐界面、中间层与国内外对标、优先级、F1–F4 落地证据）。

## 41. b632 全链路核查优化方案与通用异步大导出平台（sys_task async_export + 后台 worker + 三模块入口 + 任务页下载）

- **选题与方案**：复核剩余 P2（外部 APM/OTLP 导出、国密/全链路加密、通用异步大导出、团队共享筛选细粒度）后选择通用异步大导出：现有 17 条导出端点均为请求内同步，高量审计导出会占连接/代理缓冲/导出许可；A 外部任务队列（Celery/MQ/Redis Stream）新增基础设施与部署编排超出边界，否决；B 扩同步导出超时/分页拉取仍占请求连接与许可，否决；C 复用 `sys_task` 任务行作为唯一事实源 + 新增 `async_export` 任务类型 + `tokio::spawn` worker 复用 `export:excel` 8 路资源闸排队 + `StorageBackend` 租户隔离目录存产物 + 任务中心轮询/下载 + 任务删除/保留期清产物，采纳；不新增表/迁移/权限键/菜单/外部服务，首批接入 operlog（xlsx 字段选择）、logininfor（xlsx）、audit_change（csv）。
- **后端真实实现**：新增 `src/service/export_columns.rs`（操作日志 11 列 / 登录日志共享列定义与 getter，2 单测）与 `src/service/async_export_service.rs`（模块/格式枚举、`AsyncExportSubmitDto`/`AsyncExportSubmitVo`/`ExportDownload`、`normalize_filters` 嵌套日期归一且不覆盖显式顶层、`normalize_fields` trim/去空/去重保序、`deserialize_filters` 400 `async_export_filter_invalid`、`submit` 按 `effective_perm_allows` 判模块导出键（PAT scope 不绕过，403）、字段上限 64/长度 100 与非 operlog fields 400、未知列 `validate_export_fields` 400、创建任务（task_name 模块中文名/total=100/operator_id）并 spawn `run_job`；`run_job` 用 `LOCALE.scope` 捕获提交语言、错误统一 `fail_task`；`execute_job` 进度 10→20 `resource_gate::enter_waiting(HeavyEntry::ExcelExport)` 排队→45→80→95→100，渲染后检查任务仍 pending/running 否则 409 不落孤儿文件，成功后 `complete_task` 带行数/截断提示；三模块复用共享列/`excel::export_xlsx_bytes`/`audit::handler::build_csv`、状态字典翻译、`EXPORT_MAX_ROWS=50000` 截断；`load_export_file` 仅成功任务、xlsx→csv、空名回退 `export_{id}`；`delete_job_files_with_storage` 幂等删双后缀仅 WARN、`cleanup_job_files`；`build_download_response` 带 Content-Type/Length/`Cache-Control: private, no-store`/`apply_download_headers`；6 单测）。`common/excel.rs` 新增 `resolve_selected_indices`/`validate_export_fields`/`export_xlsx_bytes` 共享构建；`common/resource_gate.rs` 新增 `enter_waiting`；`handler/sys_oper_log_handler.rs`/`sys_logininfor_handler.rs` 改用共享列；`audit/handler.rs::build_csv` 放宽 `pub(crate)`。`router/sys_task_router.rs` 新增 `POST /system/async-task/submit` 与 `GET /system/async-task/{taskId}/download`（不含 export 子串避开同步导出闸形状锁）；`middleware/permission.rs` 两路由映射 `system:task:list` 并更新清单测试；`handler/sys_task_handler.rs` 新增提交/下载（归属=创建者或非 PAT `*:*:*` 平台超管，否 403；非 async_export 404；非成功 400；产物缺失 404；成功后 `record_egress(EgressKind::AsyncExportDownload)` 含 taskId/taskName/filename/size/跨租户目标），`remove` 删除前抄 async_export 任务、删行后清产物；`common/egress_audit.rs` ALL 4→5、`middleware/oper_log.rs::MODULE_PREFIXES` 新增 `/system/async-task → module.task`（修复探针发现 title 落 `module.other`）；`initialize/rate_limit.rs` 下载敏感限流档（10, 0.1）；`docs.rs` 2 handler/3 schema/2 expected paths。`service/sys_task_service.rs::TASK_TYPES` 新增 `async_export`（通用孤儿回收覆盖、未加入 DOMAIN_SETTLED）；`entity/sys_task.rs` 注释；`repository/sys_task.rs::find_finished_by_type_before`；`scheduler/mod.rs::cleanup_expired_logs_inner` 删终态任务行前清过期 async_export 产物并登记第 15 失败臂（严格早于 `delete_finished_older_than`，形状测试更新 15 臂与标签/顺序断言，scheduler 47/47）；`locales/zh-CN.yml`/`en-US.yml` 新增 10 个 `error.task.async_export_*`、`msg.export` 三模块任务名/`truncated_suffix`、`excel.sheet.audit_change`。
- **前端真实实现**：新增 `src/api/system/asyncExport.ts`（类型与 `submitAsyncExport` POST `/system/async-task/submit`）及契约单测；`plugins/download.ts` 新增 `asyncExport(taskId, fallbackName)` 走 GET `/system/async-task/{taskId}/download` 与 `download-filename` 解码；`views/system/task/index.vue` 新增 `async_export` 类型筛选与任务类型文案、操作列宽 160→220、成功行“下载”按钮（`v-hasPermi=['system:task:list']`、按行 loading、`handleDownloadExport` 单飞闸调用 download 插件、失败复位、`onDeactivated` 复位），`taskReplayRef.test.ts` 增下载单飞用例；`views/monitor/operlog/index.vue` 工具栏新增“异步导出”（Timer、`:loading=exportLoading`、复用 `monitor:operlog:export` 与 `ExportDialog` 字段选择，`exportMode: 'sync'|'async'`，async 提交后关对话框并 toast `common.asyncExportSubmitted`，失败保留对话框）；`views/monitor/logininfor/index.vue` 与 `views/system/auditChange/index.vue` 工具栏新增异步导出按钮（`:loading=asyncExportLoading`、复用模块导出权限），按当前 query + `addDateRange` 去 pageNum/pageSize 单飞提交对应 module；中英文 `common.asyncExport`/`common.asyncExportSubmitted`、`task.form.taskTypeAsyncExport`/`task.btn.downloadExport` 对齐。
- **横向影响核查**：任务终态不可回退（沿用 `advance_progress_if_open`/`settle_if_open`），落产物前检查任务仍开放避免孤儿回收后写文件；通用孤儿回收覆盖 async_export；新提交/下载路由不含 export 子串避开同步 `export_gate` precheck，worker 经 `enter_waiting(ExcelExport)` 共享 8 路闸排队不 429；模块权限与任务路由权限双层校验、PAT 不绕过 scope、下载归属与租户 scope 隔离、非创建者 403/非 async 404/非成功 400/缺失文件 404，成功下载落出站审计且失败不落，`MODULE_PREFIXES` 补 `/system/async-task → module.task`；日期嵌套归一与字段校验提交时前置 400 不建垃圾任务，列/字典/CSV 口径与同步导出一致（共享 `export_columns`/`build_csv`）；任务删除与保留期清理幂等双后缀清理、先删产物再删任务行（第 15 失败臂），清理失败 WARN 留痕；下载响应文件名清洗/RFC 5987 与独立限流；前端三页单飞/失败复位/ExportDialog 失败保持/onDeactivated 复位与中英 i18n；预存问题同步修复：b631 `POST /monitor/trace/clear` 遗漏模块前缀，补登 `/monitor/trace → module.observability`（`middleware::oper_log::tests` 55/55 含 every_write_route_has_a_module 形状锁）；零迁移/零新表/零新权限键，b631 链路追踪/b630 共享筛选/b629 Office 预览无退化。
- **验证**：后端 fmt/clippy（`-D warnings`）通过，export_columns 2/2、async_export_service 6/6、permission 1/1、docs 1/1、egress_audit 9/9、rate_limit 1/1、sys_task_service 2/2、export_gate 2/2、excel 28/28、scheduler 47/47、oper_log 55/55 通过，`cargo test --no-run` 与 `cargo build --bin stepby-axum` 通过；前端 asyncExport 1/1、auditChange 3/3、download 29/29、taskReplayRef 3/3（36/36）、i18n 72/72、typecheck/lint/prettier 通过，`build:prod`→`build:embedded`→`sync:embedded`→`check:embedded` 通过（入口 `static/js/index-DcAueNZq.js`、1079 文件、`.map=0`）；独立探针库 18080 运行 `_logs/b632_probe.py` 30/30 PASS 后清理并恢复 8080 `/health` UP（覆盖三模块导出下载、权限/校验/归属/404/400/删除清理/出站审计 title `module.task`/嵌入入口）；静态审计 view 151/151、perm 176/306 与 540 键、OpenAPI 341/437/387 欠账 93 不扩大、ts-export 89/89 通过；文档门禁 `run-gates.py --only doc` PASS 7/7、11 项手工守卫 EXIT=0；悬挂审计与 baseline 按流程更新；三仓提交 clean、子模块指针一致，ignored `_logs` 不提交；按规则本轮只测变化/影响面，未执行全量测试。详细记录见 `docs/optimization/admin-console-audit-2026-12-18-b632.md`（69 实体表逐表、135 views 逐界面、中间层与国内外对标、优先级、F1–F4 落地证据）。

## 42. b633 全链路核查优化方案与团队共享筛选细粒度范围（shareScope tenant/department + 存活部门批量过滤 + 失效分享人隐藏）

- **选题与方案**：复核剩余 P2（外部 APM/OTLP 导出、国密/全链路加密、团队共享筛选细粒度、更多导出模块注册）后选择团队共享筛选细粒度范围；b630 同租户共享会把部门内部筛选条件暴露给无关部门，且软删/不存在分享人的历史共享仍会下发；A 新建共享表/逐用户 ACL 迁移与权限成本高，B 前端裁剪仍向服务端返回全租户方案可绕过，C 复用 `sys_user_pref.extra.filterSchemes` 增加 `shareScope`（`tenant`/`department`，旧数据/未知值回退 `tenant`）+ 仓储批量查询同租户存活用户部门 + 服务端按分享人存活与同正部门（`dept_id > 0` 且相等）过滤 + 前端范围选择/范围徽标/切换按钮，采纳；不新增表/迁移/权限键/菜单/路由/外部服务。
- **后端真实实现**：`repository/sys_user_pref.rs` 新增 `find_alive_user_dept_ids(tenant_id, user_ids)`，使用 `entity::sys_user` + `user_alive_condition()` 批量投影 `(user_id, dept_id)` 返回 `HashMap<i64, Option<i64>>`（键缺失=跨租户/不存在/已软删，键存在 None=存活无部门）；`service/sys_user_pref_service.rs` 新增 `FilterSchemeShareScope { Tenant, Department }`（Default Tenant、serde camelCase、ToSchema）与 `deserialize_filter_scheme_share_scope`（缺失/null/非字符串/未知值回退 Tenant），`SavedFilterScheme.share_scope`（serde default+自定义反序列化）与 `FilterSchemeSaveDto.share_scope: Option<FilterSchemeShareScope>`；新增 `same_positive_dept` 与 `resolve_filter_scheme_share_state(existing_shared, existing_scope, dto_shared, dto_scope, caller_dept)`（shared 省略沿用原值，未共享归一 tenant，已共享 scope 省略沿用原范围，原未共享/新建默认 tenant，department 要求当前账号 dept_id>0 否则 400 双语）；`save_filter_scheme` 保存前查调用者存活部门，按 id 更新/同页同名覆盖/新建三条分支统一走该解析器并写 `shared`/`share_scope`/`owner_name`（owner_name 仅 shared 设置）；`list_shared_filter_schemes` 同租户粗筛后汇总候选分享人+调用者一次批量查存活部门，跳过自己、跳过映射缺失（软删/不存在/跨租户）分享人、`department` 仅同正部门可见、`tenant` 保持同租户可见，owner 兜底/倒序/截断 50 保持；既有共享与租户迁移测试补真实存活 `sys_user` 夹具，新增 `department_shared_filter_schemes_are_scoped_and_deleted_owner_hidden` 覆盖 dept NULL/0 按部门共享 400、department 同部门可见/跨部门与无部门不可见、tenant 跨部门可见、按 id 扩/收范围（省略 shared 沿用）、取消分享归一 tenant、重新分享省略范围默认 tenant、软删分享人后部门与全租户共享均隐藏、未知 shareScope 回退 tenant，共 16 个单测。
- **前端真实实现**：`types/api/system/pref.ts` 新增 `FilterSchemeShareScope` 与 `SavedFilterScheme.shareScope`/`FilterSchemeSaveForm.shareScope`；`components/FilterSchemeMenu/index.vue` 保存弹窗勾选分享后显示“共享范围”下拉（全租户成员/仅本部门成员，默认/重置 tenant，提示语按 `shareHint`/`shareDeptHint` 切换），管理弹窗按范围显示“全租户共享/本部门共享”徽标并新增“改为仅本部门/改为全租户”按钮（按 id 传 `shared:true`+目标 `shareScope`， aria-label 区分），共享下拉每条方案显示范围标签（本部门/全租户），`anyActionBusy` 统一单飞并互斥分享/切换范围/删除，保存仅 shared 时带 `shareScope`；zh-CN/en-US `common.ts` 的 `filterScheme` 新增 `shareScopeLabel/shareScopeTenant/shareScopeDepartment/shareDeptHint/deptTag/tenantTag/toDeptScope/toTenantScope/toDeptScopeAria/toTenantScopeAria/scopeToDeptDone/scopeToTenantDone/sharedDeptBadge` 并调整 `sharedBadge`；`components/FilterSchemeMenu/index.test.ts` 补 ElSelect/ElOption stub 与 tenant 期望，新增部门保存、范围切换 2 用例，共 9 例。
- **横向影响核查**：旧数据/未知 shareScope 回退 tenant 不丢方案，取消分享归一 tenant、重新分享默认 tenant（不继承上次取消时传入的 department 入参）；部门可见性在查询时按 `sys_user.dept_id` 动态判断，分享人/查看者调部门或软删即时生效，跨部门/无部门/软删分享人不下发任何方案内容、不返回部门 ID；租户隔离、排除自己、上限 50、排序、写闸、未知扩展键保留与 DTO/query/pageKey 校验不变；无部门拒绝按部门共享 400 双语且覆盖 null 与 0；前端三个动作统一单飞互斥，保存/切换失败复位可重试；无新增路由/权限键/菜单/前端 API 导出/迁移/外部依赖，OpenAPI schema 随结构体自动更新，路由/权限/视图/ts-export 审计基线不扩大。
- **验证**：后端 `cargo fmt --check` 通过；`service::sys_user_pref_service::tests` 16/16、`middleware::permission::tests::test_pref_routes_login_only` 与 `docs::tests` 通过，`cargo clippy --all-targets -- -D warnings` 与 `cargo build --bin stepby-axum` 通过；前端 `FilterSchemeMenu/index.test.ts` 9/9、i18n 5 文件 72/72、typecheck/eslint/prettier 通过，`build:prod`→`build:embedded`→`sync:embedded`→`check:embedded` 通过；独立探针库 18080 运行 `_logs/b633_probe.py` 全 PASS（未登录 401、无部门 400、部门共享同部门可见/跨部门与无部门及自己不可见、全租户共享跨部门可见、按 id 扩收范围、取消归一、重新分享默认 tenant、软删分享人后部门/全租户均隐藏）后清理并恢复 8080 `/health` UP；静态审计 view 151/151、perm 176/306 与 540 键、OpenAPI 341/437/387 欠账 93 不扩大、ts-export 89/89 通过；文档门禁 `run-gates.py --only doc` PASS 7/7、11 项手工守卫 EXIT=0；悬挂审计与 baseline 按流程更新；三仓提交 clean、子模块指针一致，ignored `_logs` 不提交；按规则本轮只测变化/影响面，未执行全量测试。详细记录见 `docs/optimization/admin-console-audit-2026-12-18-b633.md`（69 实体表逐表、135 views 逐界面、中间层与国内外对标、优先级、F1–F4 落地证据）。

## 43. b634 全链路核查优化方案与第二批异步大导出模块注册（用户 / 调度日志 / WebHook 推送记录 / 审批单据）

- **选题与方案**：复核剩余 P2（外部 APM/OTLP 导出、国密/全链路加密、更多导出模块注册）后选择第二批异步大导出模块注册：b632 已打通 `sys_task` `async_export` 任务框架、`export_columns` 单一事实源、任务中心下载/清理/出站审计，但只接入 operlog/logininfor/audit_change，用户/调度日志/WebHook 推送记录/审批单据仍为请求内同步导出；A 任意表名动态 SQL 通用导出器攻击面大且易与业务权限/查询口径漂移，否决；B 仅保留同步导出不解决大导出阻塞，否决；C 在 `AsyncExportModule` 显式注册 `user`/`job_log`/`web_hook_log`/`flow_doc` 四模块，列定义抽到 `export_columns` 并让同步 handler 复用，worker 按提交者身份执行数据权限/字段级隐藏/租户范围，flow_doc 支持字段选择，其他模块带 fields 400，采纳；不新增表/迁移/权限键/菜单/路由/外部服务。
- **后端真实实现**：`service/export_columns.rs` 新增 `user_columns()`（9 列）/`job_log_columns()`（8 列）/`web_hook_log_columns()`（7 列）/`flow_doc_columns()`（10 列）与 `b634_column_keys_are_stable`（3/3）；`service/async_export_service.rs` 扩展四变体（serde rename `user`/`job_log`/`web_hook_log`/`flow_doc`，权限 `system:user:export`/`monitor:job:export`/`system:webHook:log:query`/`system:flow:list`，均 xlsx，仅 operlog/flow_doc `supports_fields`）、`PreparedFilters` 四分支、`PreparedJob.operator_user_id`（提交时填 `user_id`）、模块 task/sheet 名称、按模块列来源校验 fields、`render_user`（`hidden_fields(Some(operator_user_id), tenant_id, "sys_user")` 字段级隐藏 + `export_users` 数据权限/tenant_scope + `sys_user_sex`/`sys_normal_disable` 翻译 + 共享列 + 截断）、`render_job_log`（`export_job_logs` + `sys_job_group`/`sys_common_status` 翻译）、`render_web_hook_log`（`export_logs(query, tenant_id)` + `sys_common_status` 翻译）、`render_flow_doc`（提交者 `resolve_doc_scope` + `export_docs` + `flow_doc_columns` + `job.fields` + 返回 truncated），新增 `module_codes_formats_and_field_support_are_stable`/`deserialize_filters_supports_b634_modules`/`flow_doc_fields_are_validated_against_flow_columns` 并扩充 `module_permissions_are_module_specific`（9/9）；`handler/sys_user_handler.rs`/`sys_job_log_handler.rs`/`sys_web_hook_handler.rs`（仅 log_export）/`flow_handler.rs` 同步导出复用共享列（user 源码切片测试更新，`b442_export_columns` 2/2）；双语 `locales/zh-CN.yml`/`en-US.yml` 新增 4 个 `msg.export.async_task_*` 键。
- **横向预存修复**：完整运行 `middleware::permission::tests` 暴露 `non_get_routes_must_not_use_read_only_perms` 失败（b632 `POST /system/async-task/submit` 挂只读 `system:task:list` 未登记例外），在 `NON_GET_READ_PERM_ALLOW` 补登该端点并同步注释/例外计数断言（语义为有模块导出权限的只读导出提交，模块权限在 service 内 `effective_perm_allows` 校验，PAT scope 不绕过），权限单测 59/59 通过；字段校验原硬编码 `oper_log_columns()` 改为按模块映射（OperLog→oper_log_columns、FlowDoc→flow_doc_columns、其他带 fields 400），避免 flow_doc 选列误判。
- **前端真实实现**：`src/api/system/asyncExport.ts` 模块联合类型扩展为 7 个并更新注释，`asyncExport.test.ts` 新增 flow_doc 字段透传（2/2）；`views/system/user/index.vue`、`views/monitor/job/log.vue`、`views/system/webHook/log/index.vue`、`views/system/flow/index.vue` 工具栏新增 Timer 图标“异步导出”按钮与独立 loading 单飞闸（`asyncExportLoading`/`asyncExporting`），提交当前筛选去 pageNum/pageSize 并合并日期范围（flow_doc 为 `{status: allQuery.status}`），成功提示 `common.asyncExportSubmitted` 去任务中心查看下载、失败 `.catch(() => {})` 复位；权限分别复用 `system:user:export`/`monitor:job:export`/`system:webHook:log:query`/flow 管理视图 `v-if=isManager`（`system:flow:list`）；任务中心 `views/system/task/index.vue` 既有 `async_export` 类型筛选/任务名/下载直接消费四模块新任务，无需改页面。
- **横向影响核查**：worker 固化提交者身份，user/flow_doc 数据权限与字段级隐藏在后台同样生效（探针部门范围用户仅见本部门用户/审批单据）；同步/异步列定义单一事实源防漂移；模块权限与路由权限双层且 PAT 不绕过；字段/筛选校验提交阶段 400 不建垃圾任务；字典翻译、嵌套日期归一、截断口径与同步导出一致；四模块复用既有 `async_export` 任务类型/租户隔离产物目录/双后缀清理/成功下载出站审计/下载归属鉴权；四页面单飞 loading 与失败复位；中英 i18n、OpenAPI schema（枚举自动扩展）与权限/路由/视图/ts-export 审计基线不扩大；零迁移/零新表/零新权限键，b633 共享筛选与 b632 三模块等无退化。
- **验证**：后端 fmt/clippy（`-D warnings`）通过，async_export_service 9/9、export_columns 3/3、sys_user_handler 3/3 与 b442_export_columns 2/2、permission 59/59、docs 1/1 通过，`cargo test --no-run` 与 `cargo build --bin stepby-axum` 通过（首次 LNK1104 因 8080 旧进程占用目标 exe，停服重建后恢复 8080 新二进制 `/health` UP）；前端 asyncExport 2/2、相关 vitest 6 文件 50/50、typecheck 日志空、Prettier/ESLint EXIT=0、`build:prod`→`build:embedded`→`sync:embedded`→`check:embedded` 全通过（入口 `static/js/index-CvRgRIgE.js`、1078 文件、`.map=0`）；独立探针库 18080 运行 `_logs/b634_probe.py` 24/24 PASS（未登录 401、仅有任务权限用户四模块 403、fields/筛选校验 400、四模块导出下载 xlsx 与中文表头/字典/筛选、部门范围用户 user/flow_doc 仅见本部门、flow_doc 字段选择、嵌套日期归一、任务名本地化、任务列表 `taskType=async_export`、产物落 `async_exports`、非创建者 403）后清理探针库/产物并恢复 8080；静态审计 view 151/151、perm 176/309 与 540 键、OpenAPI 341/437/387 欠账 93 不扩大、ts-export 89/89 通过；文档门禁、悬挂审计与三仓 Git 收尾按流程执行；按规则只测变化/影响面，未执行全量测试。详细记录见 `docs/optimization/admin-console-audit-2026-12-18-b634.md`（69 实体表逐表、135 views 逐界面、中间层与国内外对标、优先级、F1–F4 落地证据）。

## 44. b635 全链路核查优化方案与共享筛选方案细粒度 ACL / 子部门继承 / 所有权转移 / 共享审计

- **选题与方案**：复核 b634 §7 剩余候选（外部 APM/OTLP 依赖外部可观测栈、国密/全链路加密需密钥体系与全链路改造、导出模板/定时订阅需新表迁移与调度界面、更多导出模块边际收益低）后选择**共享筛选方案细粒度 ACL（指定用户/角色）+ 部门子部门继承 + 所有权转移 + 共享审计**：延续 b628 个人方案 CRUD、b630 同租户共享、b633 tenant/department 两档共享与失效分享人过滤，补齐企业 RBAC 常见的定向成员/角色授权、组织树继承、可转移归属与治理留痕；完全兼容既有 `sys_user_pref.extra.filterSchemes` JSON 与 login-only 方案接口，无表/迁移/权限键/菜单/外部服务变更；未发起向用户提问（按 1 分钟未确认走推荐方案规则）。
- **后端真实实现**：`repository/sys_user_pref.rs` 新增 `find_enabled_user_profiles`（同租户存活+status=0 用户档案）、`find_alive_dept_ancestors`（同租户存活部门祖先链）、`find_alive_role_ids`/`find_alive_role_ids_for_user`（同租户存活启用角色/调用者有效角色，先查 `sys_user_role`）、`list_enabled_share_users`（排除本人、升序 limit，仅 userId/userName/nickName）、`list_enabled_share_roles`（role_sort/role_id limit）及 `upsert_conn<C: ConnectionTrait>` 事务连接复用；`service/sys_user_pref_service.rs` 扩展 `FilterSchemeShareScope::Custom`、SavedFilterScheme/DTO 新字段 `include_sub_depts/shared_user_ids/shared_role_ids`（default 兼容旧数据）、新 VO/DTO，重写 `list_shared_filter_schemes`（tenant 全部；department 同部门或 include_sub_depts 且查看者祖先链含分享者部门；custom 用户列表命中或与调用者有效角色交集非空；排除自己、隐藏软删分享人、倒序截断 50），新增 `list_filter_scheme_share_options`，新增 `finalize_filter_scheme_share_state`（剔除本人/排序去重/空目标 400/每类>50 400/用户角色同租户启用存活逐项校验）并重写 `save_filter_scheme`（写闸内统一解析、事务 `upsert_conn` + 共享态触发审计：新共享 INSERT 否则 UPDATE），`delete_filter_scheme` 事务写 DELETE 审计（仅原 shared=true），新增 `transfer_filter_scheme`（校验目标/方案、按 `user_pref_key` 字典序两把写闸防死锁、源目标读改写、同名 409/容量或每页上限 400/department 无部门目标 400/custom 剔净为空 400、owner_name 更新目标用户名、单事务 upsert 两行 + UPDATE 审计、保留目标其它 extra 键与其他方案）；`dept_within_owner_scope` 祖先链逐段严格解析非负整数、任一脏值整链 fail-closed；新增 `filter_scheme_audit_snapshot`/`record_filter_scheme_audit` 复用 `record_change` 写 `sys_audit_change`（`table_name='sys_user_pref'`、`row_pk=scheme.Id`、operator_id/operator_name 双非空、camelCase 快照含 tenantId/ownerUserId）；`handler` 新增 share-options/transfer 两接口，`router`/`permission` login-only 白名单（补错误方法反例测试）/`docs.rs` OpenAPI 注册/`audit_tables.rs` 说明同步。新增 4 个 b635 服务测试（`b635_dept_inheritance_helpers_and_custom_scope_deserialize`/`b635_custom_shared_filter_schemes_enforce_user_role_acl`/`b635_department_share_supports_subdepartment_inheritance`/`b635_transfer_filter_scheme_and_share_audit_flow`），`service::sys_user_pref_service::tests` 20/20 通过。
- **前端真实实现**：`types/api/system/pref.ts` 扩展 scope `'custom'`、SavedFilterScheme/FilterSchemeSaveForm 新字段与 ShareOptions/Transfer 类型；`api/system/pref.ts` 新增 `listFilterSchemeShareOptions()` GET 与 `transferFilterScheme(data)` POST；`composables/useFilterSchemes.ts` 新增 `shareOptions`/`shareOptionsLoaded`/`shareOptionsLoading`/`ensureShareOptions(force)`（会话缓存、并发去重、失败保持未加载可重试、登出/清缓存 epoch 丢弃迟到响应）与 `transferScheme`（替换源列表 + `invalidateShared()`），`clearFilterSchemeCache` 同步复位；`components/FilterSchemeMenu/index.vue` 保存/共享设置统一弹窗支持 custom 用户/角色多选（候选加载/空态/失败重试/至少一目标校验）、department “包含子部门成员”开关与提示（true→false 显式回写支持取消）、管理弹窗四类范围徽标/共享设置（按 id 保留 name/query/pageKey 更新共享态）/转移弹窗（候选用户必选、成功刷新源列表与共享区）、共享下拉四类范围标签、custom 隐去易误解二元范围切换、所有写动作独立单飞 loading 与失败可重试；双语 `i18n/locales/{zh-CN,en-US}/common.ts` 的 `filterScheme` 块同步新增键；`FilterSchemeMenu/index.test.ts` 补 custom/子部门/标签徽标/转移/共享设置测试，`useFilterSchemes.test.ts` 补候选缓存/失败/force/登出 epoch/转移缓存测试，受影响 5 文件 79/79 通过。
- **横向影响核查**：三处目标口径统一（候选过滤、保存 finalize、转移目标均同租户启用存活，非法/停用/软删/跨租户/不存在 400）；角色 ACL 实时读取有效角色，撤销映射/停用角色即时失效；部门继承 fail-closed 脏链/软删部门不命中、同部门恒命中；查看者自己不出现在共享区且软删分享人隐藏保持；转移双写闸字典序 + 两行偏好与审计单事务原子，保留目标未知 extra 键与其他方案；审计只记共享治理动作与任意转移，私有保存/删除无噪声且管理端 `/system/audit-change/list?tableName=sys_user_pref` 可检索；旧 JSON 缺省值向后兼容、未共享保存仍仅发 `shared:false`；无 schema/迁移/权限键/菜单/新前端路由，新增两 login-only 路由后 OpenAPI 343/439/389 基线欠账 93 不扩大；视图 151/151、权限 176/309 与 540 键、ts-export 89/89 不扩大；b628/b630/b633/b634 能力无退化。
- **验证**：后端 `cargo fmt --check` 通过、`cargo clippy --all-targets -- -D warnings` 通过、服务测试 20/20、权限 59/59、docs 1/1、audit_tables 5/5；`cargo test --no-run` 编译成功、停 8080 旧进程后 `cargo build --bin stepby-axum` 成功并重启 8080 `/health` UP + 入口 JS 200；前端受影响 vitest 5 文件 79/79、Prettier/ESLint/`vue-tsc --noEmit` 通过、`build:prod`→`build:embedded`→`sync:embedded`→`check:embedded` 通过（入口 `static/js/index-4fBE4Ybd.js`、1078 文件、`.map=0`）；独立探针库 18080 运行 `_logs/b635_probe.py` 41/41 PASS（未登录 401、7 账号登录、候选过滤/最小字段、租户共享、部门同部门/多级孙部门继承与开关 true→false→true、custom 用户/角色可见性、7 类非法目标 400、取消共享归一、私有/部门/自定义转移与 409/404/400 边界、目标 extra 未知键保留、删除共享 DELETE 审计/私有删除无审计、16 条流水动作/操作人/载荷/ownerUserId 前后快照、audit-change 列表过滤 total=16），探针后删除探针库并恢复 8080；静态审计 view 151/151、perm 176/309 与 540 键、OpenAPI 343/439/389 欠账 93 不扩大、ts-export 89/89；文档门禁、悬挂审计与三仓 Git 收尾按流程执行；按规则本轮只测变化/影响面，未执行全量测试。详细记录见 `docs/optimization/admin-console-audit-2026-12-18-b635.md`（69 实体表逐表、135 views 逐界面、中间层与国内外对标、优先级、F1–F3 落地证据）。

## 45. b636 全链路核查优化方案与通用异步导入（模板、校验、失败行报告）

- **选题与方案**：复核 b635 §7 剩余候选（其他模块异步导入需逐模块校验与权限迁移、导出模板/定时订阅需新表迁移与调度界面、外部 APM/OTLP 依赖外部可观测栈、国密/全链路加密需密钥体系与全链路改造、公开链接/跨租户共享需签名与租户策略评审）后选择**通用异步导入（模板、校验、失败行报告）**：与 b632/b634 异步大导出基础设施对称，复用同步用户导入领域单一事实源与 `sys_task`/存储/权限/限流/出站审计，无新表/迁移/权限键/菜单/外部服务；首个模块接入用户导入（`module=user`），不动同步导入主链路（保留 `/system/user/importTemplate`、`/system/user/importData`）；未发起向用户提问（按 1 分钟未确认走推荐方案规则）。
- **后端真实实现**：新增 `service/async_import_service.rs`（`async_import` 任务类型、`uploads/async_imports/input-{taskId}.xlsx`/`report-{taskId}.xlsx`、1800s 业务超时 + 1830s `spawn_tracked("asyncImport")` 外壳、`AsyncImportModule::User` 权限 `system:user:import`、`precheck` 不触库不落数据只做结构+批内登录名/邮箱重复、`submit` 权限→校验→预检拒绝空数据行 400→初始口令读失败 503 不建任务→建任务/落原件/起 worker→返回 taskId、`execute_job` 进度 10→20→70→85→95→100 复用 `enter_waiting(UserImport)` 4 路闸 + `import_users` 全量校验落库、终态检查防孤儿报告、失败行报告 7 列双语保留原字段+错误原因、全成功仅表头、`run_job` 失败/超时落 failed 且任何结局清 input 原件、`load_import_report` 非 success 400/缺失 404、`delete_job_files_with_storage`/`cleanup_job_files` 幂等清 input+report、6 个单测）与 `handler/async_import_handler.rs`（4 个 handler/utoipa、`read_import_multipart` 有界读 5 MiB 与 `updateSupport` 1/true/on、预检/提交读 multipart 前 `try_enter(UserImport)` 429 早拒、报告下载租户 scope + 类型/归属创建者或非 PAT `*:*:*` 超管校验 + 成功读取后 `record_egress(EgressKind::AsyncImportReport)` 出站审计）；`sys_user_service.rs` 抽 `build_user_import_template`/`parse_and_validate_import_rows`/`precheck_import_xlsx`/`ImportPrecheckVo` 并让 `import_users` 复用，同步 `sys_user_handler.rs` 改调共享模板与 `common/excel.rs::MAX_IMPORT_SIZE`（5 MiB 单源，删本地副本）；`sys_task_router.rs` 4 路由、`sys_task_service.rs` `TASK_TYPES` 加 `async_import`、`sys_task_handler.rs` 删除清理两类文件、`scheduler/mod.rs` 保留期 targets 覆盖两类且 Err 标签按族区分「异步导出产物: / 异步导入文件:」并补测试；`common/egress_audit.rs` `EgressKind::AsyncImportReport`（ALL 5→6）、`middleware/oper_log.rs` 模块归并 `("/system/async-import","module.task")`、`middleware/permission.rs` `PERM_ROUTE_TABLE` 4 条 `system:user:import` + 错误方法反例、`initialize/rate_limit.rs` `SENSITIVE_LIMIT_TIERS` 70→74（report/template/precheck/submit）、`async_export_service.rs` 两处 raw spawn 整改为 `spawn_tracked("asyncExport",1830s)` + `timeout(1800s)` 落 failed；`docs.rs` OpenAPI 4 handler + 4 schema；`locales/{zh-CN,en-US}.yml` 错误/文案/报告 sheet 键，顺带修复 en-US 缺 `excel.sheet.audit_change` 与 `common/i18n.rs` `VALIDATION_FIELD_LABELS` 缺 `file_names` 两处预存缺陷；`AGENTS.md` 档位数 70→74。
- **前端真实实现**：新增 `api/system/asyncImport.ts`（`precheckAsyncImport`/`submitAsyncImport` multipart FormData `file`+`updateSupport` '1'/'0'，`asyncImport.test.ts` 2 条契约）与 `components/AsyncImportDialog/index.vue`（el-upload drag 单 `.xlsx` 扩展名校验、更新已存在用户勾选、模板下载 `download('/system/async-import/${module}/template',...)`、结构预检统计与失败行表格、提交 loading 单飞成功关闭提示 taskId 并 emit、`useDialogDirtyGuard` 提交中禁关、`open()` 重置清文件、`defineExpose({open})`）；`plugins/download.ts` 新增 `asyncImportReport(taskId, fallbackName)` 并补契约（`download.test.ts` 总 30）；`views/system/user/index.vue` 工具栏导入旁新增「异步导入」按钮（UploadFilled、`system:user:import`）与弹窗挂载保留同步入口；`views/system/task/index.vue` 筛选项/类型标签加 `async_import`、成功行新增「下载失败行报告」按钮（同权限、行级 loading、fallback 文件名、onDeactivated 复位）；双语 `i18n/locales/{zh-CN,en-US}/{tool,common,system}.ts` 新增 `asyncImport`/`common.asyncImport`/任务类型与下载按钮键。
- **横向影响核查**：模板/解析/校验/落库/大小常量同步与异步单源；后台任务范式横查到 `async_export_service` 两处 raw spawn 一并整改，worker 与同步导入共用 4 路 `HeavyEntry::UserImport` 闸（入口早拒、后台排队）；出站审计族/敏感限流档/受保护路由/操作日志/OpenAPI 全部同步接线并由既有形状锁/单测强校验（漏接即红）；任务类型白名单、列表筛选、标签、删除、保留期清理双端一致；报告下载归属沿异步导出模型，成功下载落出站审计、失败下载不落；i18n 守卫顺带发现并修复 2 处预存缺键（en `audit_change`、`file_names`）；同步用户导入主链路保持并回归 28/28；无 schema/迁移/权限键/菜单/前端路由，静态审计基线数字见专题文档 §9。
- **验证**：后端 `cargo fmt --check` 与 `cargo clippy --all-targets -- -D warnings` 通过、`cargo build --bin stepby-axum` 成功；`async_import_service::tests` 6/6、`sys_task_service::tests` 2/2、集成 `egress_audit` 3/3、`resource_gate` 3/3、`sys_task` 5/5、`i18n_keys` 3/3；影响面 `egress_audit` 9/9、`docs` 1/1、`scheduler` 清理 1/1、`common::i18n` 26/26、`resource_gate` 11/11、`rate_limit` 7/7、`oper_log` 55/55、`permission` 59/59、`fail_closed_guard` 11/11、`background` 8/8、`router` 4/4、`sys_user_service` 28/28。前端受影响 vitest 6 文件 88/88（`asyncImport` 2、`asyncExport` 2、`download` 30、`i18n locale` 46、`i18n-keys` 5、`taskReplayRef` 3）、Prettier/ESLint `--max-warnings=0`/`vue-tsc --noEmit` 通过、`vite build --mode embedded` 成功、`sync-embedded` 镜像 1078 文件并嵌入后端二进制。独立探针库 18080 运行 `_logs/b636_probe.py` **37/37 PASS**（模板/预检/混合导入 1 成功 3 失败失败行报告原值与错误/下载权限归属与 404·400·403 边界/出站审计成功落失败不落/updateSupport 两分支与全成功仅表头报告/任务筛选与 DELETE 清理文件/嵌入前端产物），探针后清理探针库并恢复 8080 `/health` UP；静态审计 view 151/151、perm 176/311 与 540 键、OpenAPI 347/443/393 欠账 93 不扩大、ts-export 89/89；文档门禁、悬挂审计与三仓 Git 收尾按流程执行；按规则本轮只测变化/影响面，未执行全量测试。详细记录见 `docs/optimization/admin-console-audit-2026-12-18-b636.md`（69 实体表逐表、135 views 逐界面、中间层与国内外对标、优先级、F1–F3 落地证据）。

## 46. b637 全链路核查优化方案与第二批异步导入（岗位、字典类型、字典数据、通用失败行报告）

- **选题与方案**：复核 b636 §7 剩余候选后选择**第二批异步导入模块**：扩 `AsyncImportModule` 为 `user/post/dict_type/dict_data` 四模块，复用既有 `/system/async-import/{module}/template|precheck|submit` 与 `/report/{taskId}` 四路由、权限键、任务类型、敏感限流 4 档、`HeavyEntry::UserImport` 4 路资源闸、storage/清理/出站审计，无新表/迁移/权限种子/菜单/前端路由/外部依赖。方案比较：A 三个模块各写独立异步服务（重复任务/清理/报告/审计、否决）；B 扩通用框架 + 复用各模块同步模板/解析/落库 + 路由 any-of 权限 + service 精确校验 + 前端弹窗按编辑权限门控覆盖更新（采纳）；C 前端本地解析仅后端接收结果（校验边界客户端可绕过，否决）。覆盖更新额外要求岗位 `system:post:edit`、字典 `system:dict:edit`，用户模块保持 b636 默认语义。
- **后端真实实现**：新增 `service/import_parse.rs`（`ImportErrorItem`/`ImportResultVo`/`ImportPrecheckVo` 公共 DTO 与必填/长度/数字 0..999/状态/是否/表头解析/批内去重工具与 3 单测，`sys_user_service` 原位 `pub use` 兼容）；`sys_post_service` 岗位模板 5 列/预检/`import_posts`（整批 `acquire_rbac_bind`、同租户按 `post_code` 分组判重与 `tenant_allowed` 跨租拒绝、无覆盖重复失败不改原值、`update_time` 快照 CAS + 同事务 `audit_insert/audit_update`、Update 模型 Box 化）；`sys_dict_service` 字典类型模板 4 列与字典数据模板 10 列/预检/`import_dict_types`/`import_dict_data`（`acquire_dict_refs` 写闸；类型按操作者归属层判重，租户撞平台报 `error.dict.platform_type_exists`；数据要求目标类型在归属层存活，租户写平台类型报 `error.task.import_dict_platform_type_forbidden`，缺失/非同层报 `error.task.import_dict_type_not_found`；按 `(dict_type,dict_value)` 判重与多条歧义错误；CAS + 同事务审计 + 提交后 `invalidate_caches`；3 单测）；`repository/sys_dict_{type,data}.rs` 新增 `find_active_by_tenant_types`（400 一批 `is_in` + 租户 + 存活过滤）；`common/excel.rs` 新增 `export_table_xlsx_bytes`/`build_table_xlsx`（动态表头、spawn_blocking、constant_memory 5000、列宽自适应、sheet 名清理）；`async_import_service` 四模块分派、仅 User 解析默认口令（缺失防御错误）、通用失败行报告 `build_failure_report_table`（行号+原上传全部表头+错误原因，保留原值列序，全成功仅表头）；`handler/async_import_handler.rs` 传 `updateSupport` 与 OpenAPI 描述；`middleware/permission.rs` 新增 `async_import_route_alternatives` 对四条模板路由按 `route_permissions()` any-of（含四模块单测，权限中间件 59→60），service `ensure_module_permission(require_update)` 精确校验基础/编辑权限；`locales/{zh-CN,en-US}.yml` 新增通用导入错误、`error.dict.data_exists`、三类任务名与 sheet 名，并修 `import_invalid_number` 文案补 `%{min}` 避免调用侧 `min=0` 被静默丢弃（由既有 i18n 占位符守卫发现）。
- **前端真实实现**：`api/system/asyncImport.ts` 类型扩四模块、`asyncImport.test.ts` `it.each` 四模块 precheck/submit URL（6 条）；`components/AsyncImportDialog/index.vue` 增 `allowUpdate`（默认 true）与 `effectiveUpdateSupport`，无编辑权限禁用勾选并显示 `asyncImport.updateSupportDenied`，预检/提交传有效值；岗位/字典两页新增「异步导入」按钮（`system:post:add`/`system:dict:add`）与弹窗（`module=post|dict_type|dict_data`、对应 `template-file-name`、`:allow-update=canEditPost|canEditDict`，`checkPermi` 判 `system:post:edit`/`system:dict:edit`，不裸读 permissions）；双语 `tool.ts` 新增 `updateSupportDenied` 并泛化预检提示；用户页默认不传保持 b636 行为。
- **同类横向检索（四维度）**：① 同一判据：模块注册权限/taskName/templateFileName 集中 `AsyncImportModule` 枚举，任何模块新增必须补齐枚举分支（match 穷尽编译期报错）；解析校验/状态/是否/必填/表头工具集中 `import_parse.rs`，岗位/字典同步与异步共用；失败报告统一 `build_failure_report_table` 动态读取原表头，不再存在固定 7 列只适配用户的副本。② 同一入口：4 条路由中间件 any-of 与 service `ensure_module_permission(require_update)` 双层一致，precheck/submit 同判据；PAT `effective_perm_allows` 同口径；`find_active_by_tenant_types` 两仓储对称；权限键/路由/schema 无新增（静态审计：perm 前端 176/317 后端 540、OpenAPI 347/443/393 欠账 93 不扩大、ts-rs 89/89、view 151/151）。③ 同一渲染分支：三页共用 `AsyncImportDialog`/`asyncImport.ts`，编辑权限门控统一 `allowUpdate+checkPermi`；弹窗无权限状态与后端 403 同语义；用户页默认行为不变。④ 共享工具调用方：`common/excel.rs` 新函数独立通用、不影响既有导出构造点；`import_parse` DTO re-export 兼容旧路径；`middleware/permission.rs` any-of 只命中四条 async-import 模板（普通路由 None）；`sys_user_service::tests` 28/28 与四模块模板/预检/导入/报告探针全通过。连带修复：岗位/字典导入计划枚举 Box 化消除 `large_enum_variant`；i18n 文案 `import_invalid_number` 补 `%{min}`；探针按限流 Retry-After 退避并纠正字典数据预检不触库预期（生产语义正确，不改业务迁就探针）。
- **验证、门禁与文档**：`cargo fmt --check`、`cargo clippy --all-targets -- -D warnings` 通过；定向单测 `egress_audit` 3/3、`resource_gate` 3/3、`sys_task` 5/5、`i18n_keys` 3/3、`async_import_service::tests` 6/6、`sys_post_service::b637_tests` 2/2、`sys_dict_service::b637_tests` 3/3、`import_parse::tests` 3/3、`permission::tests` 60/60、`common::i18n::tests` 26/26、`rate_limit::tests` 7/7、`sys_user_service::tests` 28/28、`docs::tests` 1/1；前端 Prettier/ESLint/vue-tsc 通过、受影响 vitest 6 文件 92/92、嵌入构建 1081 文件 `.map=0`；探针库 18081 `_logs/b637_probe.py` 43/43 PASS（三类模板/跨模块权限/覆盖更新 edit 权限/岗位与字典混合导入/通用报告原头原值/全成功仅表头/报告 ACL/任务中心/DELETE 清理/嵌入产物）；专题文档 `docs/optimization/admin-console-audit-2026-12-18-b637.md`、本台账 §46、`CHANGELOG.md`、`stepby-axum/docs/testing-guide.md`、`stepby-vue/tests/e2e/RUN-RECIPE.md`（4.10）同步；文档门禁、手工守卫、graphify、悬挂审计与三仓 Git 收尾按流程执行。


## 47. b638 全链路核查优化方案与第三批异步导入（部门、角色、任务中心报告权限对齐）

- **选题与方案**：复核 b637 §7 剩余候选后选择**第三批异步导入模块**：部门 `dept` + 角色 `role`，扩 `AsyncImportModule` 为 `user/post/dict_type/dict_data/dept/role` 六模块，复用既有 `/system/async-import/{module}/template|precheck|submit` 与 `/report/{taskId}` 四路由、五模块基础权限 any-of、`async_import` 任务类型、敏感限流 4 档、`HeavyEntry::UserImport` 4 路资源闸、storage/清理/出站审计与通用失败报告，无新表/迁移/权限种子/菜单/前端路由/外部依赖。方案比较：A 部门/角色各写独立异步服务（任务/清理/报告重复，否决）；B 扩通用框架 + 复用部门/角色领域模板与校验落库 + 路由 any-of 与 service 精确权限 + 前端按编辑权限门控覆盖更新 + 修复任务中心报告按钮跨模块权限失配（采纳）；C 前端本地解析预检（校验边界可绕过，否决）。配置/参数导入因治理列/敏感值/动态缓存热语义单列独立立项，不纳入本轮。覆盖更新额外要求部门 `system:dept:edit`、角色 `system:role:edit`（post/dict/user 保持 b637 语义）。
- **后端真实实现（部门）**：`sys_dept_service.rs` 新增 `build_dept_import_template`（7 列：部门名称/上级部门路径/显示顺序/负责人/联系电话/邮箱/状态）、`precheck_dept_import_xlsx`（表头别名/必填/名称 2..30/路径无空段或非法分隔/层级 ≤30/负责人 ≤20/CN 手机号/邮箱/顺序 0..999/状态/批内完整路径重复）、`import_depts`（固定操作者自身租户层 `find_active_all(Some(operator_tid))`，以规范化「父路径/部门名称」完整路径作幂等键；同路径多条历史存活报 `import_duplicate_record_ambiguous`；父行后置通过待处理队列拓扑迭代解析并支持按物理行号报 `import_parent_not_found`；新增计算 ancestors 并事务内校验 ≤500 超长回滚；覆盖只改顺序/负责人/电话/邮箱/状态，显式列更新 + `update_time` 快照 CAS + 存活过滤 + `rows_affected==1`，不改名称/父级/ancestors；整批 `dept_tree_key(operator_tid)` 的 `with_write_guard` 与 add/edit/delete 四写口同键互斥；新增/更新与 `audit_insert/audit_update` 同事务）；`compute_dept_path_inner` 名称改 `trim_identity` 与导入规范化一致；`b638_tests` 2 条；树闸形状锁改名 `dept_tree_writers_share_one_guard_key` 钉 3 处 with_write_guard / 4 处 dept_tree_key。
- **后端真实实现（角色）**：`sys_role_service.rs` 新增 `build_role_import_template`（6 列：角色名称/角色权限字符/显示顺序/数据范围/状态/备注）、`precheck_role_import_xlsx`（必填/长度/顺序/状态/data_scope 1..5 缺省 "1" 非法报 `import_invalid_data_scope`/批内 role_key 重复）、`import_roles`（固定自身租户层按 role_key 分组判重，`HashMap<String, Vec<SysRoleModel>>` 多条歧义 `import_duplicate_record_ambiguous`；系统内置 `role_id == SUPER_ADMIN_ROLE_ID` 或 `is_system` 报 `import_protected_record`；新角色 `is_system=false` 零菜单/零部门绑定；覆盖只改名称/顺序/data_scope/状态/备注，保留 role_key/菜单绑定/menu_check_strictly/dept_check_strictly/custom_sql；离开自定义(2)或进入自定义(2)同事务清 `sys_role_dept` 旧绑定，仅原本 2 且仍 2 保留，防旧绑定被静默复活；显式列更新 + 快照 CAS + 存活过滤 + 同事务审计；整批 `acquire_rbac_bind` 写闸；`success>0` 提交后 `invalidate_all_perm_cache`）；`b638_tests` 3 条（含 data_scope 切换清旧绑定新用例）。
- **后端通用框架与 I18n**：`import_parse.rs` 新增 `ensure_chars_range`（字符范围校验，既有边界用例补断言）；`async_import_service.rs` 六模块枚举并集中 `parse/code/permission/update_permission/route_permissions/task_name/template_file_name`，新增 `precheck_module_bytes` 统一分派，`template_bytes`/`execute_job` 六模块分派，仅 User 解析默认口令；`handler/async_import_handler.rs` OpenAPI 描述补 dept/role；`middleware/permission.rs` any-of 自动消费六模块 `route_permissions()` 五键并扩单测列表与 `PERM_ROUTE_TABLE` 注释；`locales/{zh-CN,en-US}.yml` 新增 `import_field_length`/`import_invalid_path`/`import_parent_not_found`/`import_protected_record`/`import_invalid_data_scope`、`msg.import.async_task_dept/role`、`excel.sheet.dept_import/role_import`，并修复 zh-CN 新增键 2 空格误缩进同 `task:` 级导致 `tr!` 缺翻译回落 key 的缺陷。
- **前端真实实现**：`api/system/asyncImport.ts` 类型扩 `'dept' | 'role'`、`asyncImport.test.ts` `it.each` 六模块（8/8）；`views/system/dept/index.vue` 与 `views/system/role/index.vue` 新增「异步导入」按钮（`system:dept:add`/`system:role:add`）与 `AsyncImportDialog`（`module=dept|role`、`template-file-name=dept_import_template|role_import_template`、`:allow-update=canEditDept|canEditRole` 由 `checkPermi(['system:dept:edit'|'system:role:edit'])` 判定）与 `handleAsyncImport`；预存缺陷修复：`views/system/task/index.vue` 失败行报告按钮 `v-hasPermi` 由仅 `system:user:import` 扩为五模块基础权限 any-of，与后端 any-of/service 精确权限对齐，`taskReplayRef.test.ts` 新增报告下载单飞/fallback 名/失败复位用例（4/4）。
- **同类横向检索（四维度）**：① 同一判据：模块注册/权限/任务名/模板名集中 `AsyncImportModule` 枚举（穷尽 match）；部门路径规范化 `trim_identity` 与 `compute_dept_path_inner` 同源；角色 data_scope 校验复用 `common::data_scope::is_valid_data_scope`，多条歧义分支与部门口径一致。② 同一入口：中间件 any-of 五键（`system:user:import`/`system:post:add`/`system:dict:add`/`system:dept:add`/`system:role:add`）自动由 `route_permissions()` 派生，service `ensure_module_permission(require_update)` 精确校验基础/编辑权限，PAT `effective_perm_allows` 同口径；任务页下载按钮权限清单与 `route_permissions()` 五键一致；无新增权限键/路由/schema（静态审计：perm 前端 176 键/320 引用点、后端 540 键、撤销键 2；OpenAPI 347/443/393 欠账 93 不扩大；ts-rs 89/89；view 151/151）。③ 同一渲染分支：部门/角色/既有用户/岗位/字典页共用 `AsyncImportDialog` 与 `allowUpdate` 编辑权限门控；任务中心导入任务按钮共用同一 `handleDownloadImportReport` 单飞路径。④ 共享工具调用方：`import_parse::ensure_chars_range` 被部门/角色导入使用、通用失败报告仍服务六模块；`dept_tree_key` 写闸扩到 import 四写口形状锁；`acquire_rbac_bind` 复用；`common::excel`/清理/审计无新副本。连带修复：任务页报告按钮跨模块权限失配（选 b637 预存缺陷）；zh-CN i18n 缩进缺翻译；角色导入数据范围切换清理旧 `sys_role_dept` 绑定；`compute_dept_path_inner` trim 统一；角色多条歧义口径与部门一致。
- **验证、门禁与文档**：后端 `cargo fmt --check`、`cargo clippy --all-targets -- -D warnings`、`cargo build --bin stepby-axum` 通过；`cargo test --lib` 定向：`b63` 16/16（b632–b638 回归，含 dept 2 + role 3）、`dept_tree_writers_share_one_guard_key` 1/1、`service::async_import_service::tests` 6/6、`import_parse::tests` 3/3、`middleware::permission::tests` 60/60、`common::i18n::tests` 26/26、`integration_tests::{egress_audit 3,resource_gate 3,sys_task 5,i18n_keys 3}`、`initialize::rate_limit::tests` 7/7、`docs::tests` 1/1；前端 Prettier/ESLint `--max-warnings=0`/`vue-tsc --noEmit` 通过、受影响 vitest 2 文件 12/12（asyncImport 8 + taskReplayRef 4）、嵌入构建 1081 文件 `.map=0` 入口 `static/js/index-DvaNNdP0.js`；独立探针库 18081 `_logs/b638_probe.py` **40/40 PASS**（模板与权限、部门预检/混合导入/父行后置拓扑/失败报告原头原值/ACL/审计/跨租/覆盖更新保留路径与审计、角色预检/混合导入/系统保护/跨租隔离/覆盖更新保留 key 菜单 strict 与审计、任务中心两类任务名/DELETE 清理/嵌入产物；首轮 36/40 为探针断言假设错，修正探针后全过，不改业务迁就）；专题文档 `docs/optimization/admin-console-audit-2026-12-18-b638.md`（69 表逐表/135 视图逐界面/中间层/对标/优先级/F1–F3）、本台账 §47、`CHANGELOG.md`、`stepby-axum/docs/testing-guide.md`、`stepby-vue/tests/e2e/RUN-RECIPE.md`（4.11）同步；文档门禁 `run-gates.py --only doc` **7/7 PASS**（总 375s，docgate 365.2s）、11 项手工守卫全过（先由 `md_table_guard` 抓出 b638 文档 §3/§4 缺表头分隔行 2 处，修生成器后 365 行复跑通过）、`graphify update .` exit 0（49016 nodes / 102245 edges / 1739 communities）、`dangling_audit.py` 提交前 45 枚不可达提交与基线一致无新增；三仓提交（后端 `6eb34c3`、前端 `f509c94`、根仓 docs 提交 `71d2b47`）并核对 clean 与根仓 gitlink=子仓 HEAD；前端 lint-staged 备份 `e56d107` 树哈希=`f509c94` 整树（diff 0）已以两父包装提交 `d30ac98` 并入 `refs/archive/lint-staged-backups`，写 `dispositions` 证据并 `--update-baseline`（archived 417 枚），复跑 `dangling_audit.py` exit 0。按规则本轮只测变化/影响面，未执行全量测试。

## 48. b639 全链路核查优化方案与第四批异步导入（参数配置）+ 敏感值与信封密文键安全收口

- **选题与方案**：复核 b638 §7 剩余候选后选择**第四批异步导入第七模块 `config`**，并同步收口配置敏感值与信封密文键的安全边界；扩 `AsyncImportModule` 为 `user/post/dict_type/dict_data/dept/role/config` 七模块，复用既有 `/system/async-import/{module}/template|precheck|submit` 与 `/report/{taskId}` 四路由、六模块基础权限 any-of、`async_import` 任务类型、敏感限流 4 档、`HeavyEntry::UserImport` 4 路资源闸、storage/清理/出站审计与通用失败报告，无新表/迁移/权限种子/菜单/前端路由/外部依赖。方案比较：A 为配置单独写批量 SQL 导入（绕过 `add_config/edit_config` 的写闸/CAS/同事务审计/精确缓存失效/治理判定，否决）；B 扩通用框架 + 纯内存预检 + 运行期按操作者归属层预取并逐行复用 `add_config/edit_config` + 敏感值与信封密文键单源收口 + 任务页报告权限扩六键（采纳）；C 前端本地解析预检（校验边界客户端可绕过，否决）。
- **敏感值安全收口（P0，修复三处预存缺陷）**：`CONFIG_MASK_SENTINEL="***"` 单源；`SysConfigService::is_masked_key(key) = is_sensitive_key(key) || governance::is_sealed_config_key(key)`；`mask_sensitive_model` 与 `get_config_by_key` 共用该判据，列表/详情/导出/按键查询统一掩码（修复此前 list 掩码、`get_info` 返回明文/密文的分裂；修复 `ip_location.maxmind_account_id`/`license_key` 不含敏感子串导致密文原文外泄）；导出 handler 改为先 `export_configs` 再 `.map(mask_sensitive_model)`，列 getter 只取值，删除内联掩码副本。`add_config` 新增敏感键提交 `***` 拒绝 `masked_value_forbidden`；`edit_config` 敏感旧键提交 `***`→None 保留旧值、非敏感旧键改名到敏感键提交 `***` 拒绝、**敏感旧键改名到非敏感键遇 `Some("***")` 或 `None` 返回 400 `error.config.sensitive_rename_requires_value`**（修复旧密钥值落进不再掩码的新键并在列表/详情/导出明文展示的泄密路径，仅显式新值允许改名脱敏）。
- **信封密文键收口**：`governance::SEALED_CONFIG_KEYS` + `is_sealed_config_key` 登记四键（`sys.ai.api_key`、`sys.upload.s3.secret_key`、`ip_location.maxmind_account_id`、`ip_location.maxmind_license_key`）作为唯一事实源，启动迁移 `initialize/oauth_sso.rs` 共用；`add_config` 一律拒绝 `sealed_key_dedicated`；`edit_config` 禁止改名进出/改名到该键/把密文改为其它值（None/`***`/原密文视为不动），允许元数据（名称/备注/可见性等）修改；导入预检拒绝该键。
- **配置异步导入（P1）**：`sys_config_service.rs` 新增 `build_config_import_template`（8 列双语：参数名称/参数键名/参数键值/系统内置/作用域/租户可见/租户可改/备注，导出列 参数主键/创建时间回读忽略）、`precheck_config_import_xlsx`（纯内存不触库：表头/必填/name、key 1..100、value≤255 空串合法、备注≤500、Y/N/是/否/1/0 可空=更新保留/新增 None、作用域仅 `platform_only|platform_default|tenant_private`、静态 `ensure_value_writable` 拦退役键/非法值域、信封密文键拒绝、批内 config_key 重复）、`import_configs`（按 `operator_tid` `find_all_by_tenant` 预取；现有行无覆盖报重复、updateSupport=true 调 `edit_config` 备注空串清空、无自身行调 `add_config`；行级 4xx 进失败报告、5xx 整任务失败；逐行继承写闸/CAS/同事务审计/精确缓存失效/治理判定）；仓储新增 `find_all_by_tenant`。`async_import_service.rs` 七模块分派与权限/任务名/模板名集中枚举；`handler/async_import_handler.rs` OpenAPI 描述补 config；`middleware/permission.rs` any-of 自动扩六键（新增 `system:config:add`），`updateSupport=true` 需 `system:config:edit`。
- **前端真实实现（P1）**：`api/system/asyncImport.ts` 联合类型扩 `'config'`，`asyncImport.test.ts` `it.each` 七模块（9/9）；`views/system/config/index.vue` 新增「异步导入」按钮（`v-hasPermi=['system:config:add']`）与 `AsyncImportDialog`（`module="config"`、`template-file-name="config_import_template"`、`:allow-update="canEditValue"` 由 `checkPermi(['system:config:edit'])` 判定）及 `handleAsyncImport`（保留底部 `getList()` 刷新）；`views/system/task/index.vue` 失败行报告按钮 `v-hasPermi` 扩为六模块基础权限 any-of（补 `system:config:add`）；`taskReplayRef.test.ts` 4/4 保持；双端 zh-CN/en-US 对称补 b639 键（含 `error.config.sensitive_rename_requires_value`、`msg.import.async_task_config`、`excel.sheet.config_import` 等原 5 组键）。
- **同类横向检索（四维度）**：① 同一判据：敏感/密封键掩码 `is_masked_key` 与 `mask_sensitive_model` 单源覆盖 list/详情/导出/按键查询；`SEALED_CONFIG_KEYS` 单源被迁移、add/edit 守卫、导入预检、掩码共用；模块注册/权限/任务名/模板名集中 `AsyncImportModule`（穷尽 match）；配置导入预检静态复用 `ensure_value_writable` 与 add/edit 同判据。② 同一入口：4 条 `/system/async-import/*` 路由中间件 any-of 六键由 `route_permissions()` 派生，service `ensure_module_permission(require_update)` 精确校验；`import_configs` 逐行调用 `add_config/edit_config` 与单条 API 写入口共用同一实现；任务页报告按钮权限清单与 `route_permissions()` 六键一致；无新增权限键/路由/schema（静态审计 perm 前端 176 键/321 引用点、后端 542 键、撤销键 2；OpenAPI 347/443/393 欠账 93 不扩大；ts-rs 89/89；view 151/151）。③ 同一渲染分支：配置页与既有用户/岗位/字典/部门/角色页共用 `AsyncImportDialog` 与 `allowUpdate` 编辑权限门控；敏感值在列表/详情/导出/编辑表单统一展示 `***`。④ 共享工具调用方：`mask_sensitive_model` 所有调用方统一（handler list/get_info/export 与 `get_config_by_key`）；`find_all_by_tenant` 与写路径租户层同口径；`common::excel`/清理/审计/限流/报告无新副本。连带修复：详情与列表掩码口径分裂、敏感→非敏感改名泄密、maxmind 密文键未进掩码面、任务页报告按钮权限失配随模块扩员。
- **验证、门禁与文档**：后端 `cargo fmt --check`、`cargo clippy --all-targets -- -D warnings`、`cargo build --bin stepby-axum` 通过（首次 build 因运行中 8080 进程锁定 exe 报 LNK1104，停 8080 后重建成功；探针后恢复 8080）；`cargo test --lib` 定向：`b63` 过滤 21/21（含 `sys_config_service::b639_tests` 5）、`async_import_service::tests` 6/6、`permission::tests` 60/60、`common::i18n::tests` 26/26、`sys_config_service::tests` 13/13、`handler::sys_config_handler::b442_config_governance_columns` 4/4、`integration_tests::{egress_audit 3,resource_gate 3,sys_task 5,i18n_keys 3}`、`docs::tests` 1/1；前端 Prettier/ESLint `--max-warnings=0`/`vue-tsc --noEmit` 通过、受影响 vitest 2 文件 13/13（asyncImport 9 + taskReplayRef 4）、嵌入构建 1081 文件 `.map=0` 入口 `static/js/index-DbpnWeKI.js`；独立探针库 18081 `_logs/b639_probe.py` **40/40 PASS**（模板与权限 401/403、预检 11 有效 5/无效 6 错误行 `[6..11]`、editor 混合导入成功 4/失败 7 含运行期 `masked_value_forbidden`、失败报告 10 列原头原值与逐行中文原因、报告 ACL、DB 新行/治理/敏感保留、缓存失效、同事务 INSERT/UPDATE 审计 operator 9412、list/detail/export 敏感与 maxmind 密文全 `***`、密封键 API add/edit/rename 400 + metadata-only 200 密文不变、敏感 `***` 保留改备注、敏感改名 `***` 400「敏感参数改名」、无覆盖拒绝、任务中心「参数配置导入」、DELETE 清理后下载 404、嵌入首页与 bundle 标记；首轮 39/40 唯一失败为探针把后端任务名「参数配置导入」误当 bundle 字面量，改为断言前端可观测的 `/system/async-import/` 与 `config_import_template` 后通过，未改业务迁就探针）；专题文档 `docs/optimization/admin-console-audit-2026-12-18-b639.md`（69 表逐表/135 视图逐界面/中间层/对标/优先级/F1–F3）、本台账 §48、`CHANGELOG.md`、`stepby-axum/docs/testing-guide.md`、`stepby-vue/tests/e2e/RUN-RECIPE.md`（4.12）同步；文档门禁、手工守卫、`graphify update .`、悬挂审计与三仓 Git 收尾日志见 `_logs/b639_*.log`。按规则本轮只测变化/影响面，未执行全量测试。

## 49. b640 全链路核查优化方案与异步任务可控性（排队取消 + 失败/取消重试）

- **选题与方案**：复核 b639 §7 候选后选择**异步任务可控性**（排队任务取消 + 失败/取消任务重试）；方案比较：A 允许 running 强制标 cancelled（已落库/已写产物却显示假终态，否决）；B 仅 `pending → cancelled` CAS + worker 可取消等资源闸 + 失败/取消重试新建任务（幂等槽 + 分片锁 + 源侧车元数据保留, 采纳）；C 原地复活旧任务行（丢失终态历史，否决）。无新表/迁移/权限键/菜单/前端路由/外部依赖。
- **状态机与预存竞态修复（P0）**：`sys_task.status` 扩 `pending/running/success/failed/cancelled`，`OPEN_STATUSES` 只含开放态；`repository::sys_task::cancel_if_pending` 单条 `WHERE status='pending'` CAS + 回读（result_msg 钳制），`service::cancel_pending_task` 落 cancelled 并推 WS；worker 等闸后 `update_progress(10)` 再 CAS pending→running 认领，取消/认领同行互斥；迟到 update/complete/fail 均因终态只读冻结。修复预存竞态：`complete_task` 竞争失败返回现状行，import/export `execute_job` 改为校验 `done.status=='success'`，否则删除刚写报告/产物并返回 409（旧逻辑误当成功会删文件/误判）。
- **取消执行链路**：新增 `common/async_task_cancel` 进程内 watch 注册表（按 task_id 隔离、Drop 注销、单测）；`common/resource_gate::enter_waiting_cancellable` 在等待 `HeavyEntry` 许可时 select 取消信号（取消不占许可、不记 admitted/rejected）；`run_job` 注册取消通道，`wait_until_cancelled` 本地通知 + DB 状态 1s 回查跨实例收敛；仅 pending 可取消（running 409，cancelled 幂等），非 async_import/async_export 400，服务层校验创建者或非 PAT 平台超管（否则 403）。
- **重试与幂等（P1）**：仅 failed/cancelled 可重试；新建一条任务（`operator_id`=当前重试操作者、`tenant_id`=源任务租户、task_name 沿用源）保留终态历史；`async_task_control::retry` 按源任务分片锁 `lock:async_task:retry:{source}`（30s）+ 幂等槽 `async_task:retry:{source} → 子 taskId`（TTL 30 天，`set_ex` 必须在 spawn 前写入，失败则 `abort_unspawned_retry` fail→清理文件→删行并 503）；并发/重复点击返回同一子任务；陈旧/损坏槽清理；重试时按当前操作者重新校验模块权限、字段白名单与筛选 DTO（import 重新预检非空、按源租户重新解析默认口令，不落任何口令到侧车）。
- **源输入/元数据保留与清理**：新增 `meta-{id}.json` 侧车（import：version/module/updateSupport/locale；export：version/module/filters/fields/locale），成功任务删除 input+meta（export 删 meta，产物/报告保留），失败/取消保留供重试直到 DELETE 或保留期清理；`delete_job_files_with_storage` 与调度保留期清理统一把 meta 纳入 keys；新增 meta 往返/keys 单测。
- **权限/限流/OpenAPI/i18n**：两条 POST 路由 `/system/task/{taskId}/cancel|retry` 挂 `PERM_ROUTE_TABLE` 写权限 `system:task:remove`（只读观察者 403；服务层再验归属/超管与重试模块权限）；敏感限流档位新增 cancel 20/0.5、retry 10/0.1（74→76，根 AGENTS 同步）；`docs.rs` paths 加 2 handler 并注册 `AsyncTaskActionVo` schema（OpenAPI 349/445/395 欠账 93 不扩大）；zh-CN/en-US 对称补 `error.task.*` 10 键与 `msg.task.async_cancelled_by_user`。
- **前端真实实现（P1）**：`types/api/system/task.ts` 新增 `AsyncTaskActionVo`+cancelled 注释；`api/system/task.ts` 新增 `cancelTask`/`retryTask`（POST）与 `task.test.ts` 2 条契约；`views/system/task/index.vue` 状态筛选 cancelled、操作列按 async_import/async_export+status 显示取消（pending，确认框）/重试（failed/cancelled），`v-hasPermi=['system:task:remove']`，`taskActionId/taskActionKind` 单飞闸+行级 loading+`onDeactivated` 清闸，取消 toast/重试带新 taskId 并 `await getList()`；`components/TaskProgress/index.vue` 与 `index.test.ts` 同步 cancelled 文案/标签/进度/可关闭清理；双端 i18n 补 task 页与 taskProgress 文案；`taskReplayRef.test.ts` mock 扩 cancelTask/retryTask 并新增 2 条单飞/复位测试。
- **同类横向与影响面**：取消/认领/终态写入同一 CAS 条件；import/export worker 统一注册取消通道与可取消资源闸，complete 返回现状同判据；重试共用 `async_task_control::retry` 锁/幂等槽/分派与 `prepare_retry_job`；两侧车统一 meta key 与 delete/retention 清理；路由写权限 + 服务层归属/模块权限双层；任务页与 TaskProgress 两个渲染分支同步 cancelled；无 schema/迁移/新表/权限键/菜单/前端路由。
- **验证、门禁与文档**：后端 `cargo fmt --check`、`cargo clippy --all-targets -- -D warnings`、`cargo build --bin stepby-axum` 通过（构建前停 8080，探针后恢复 8080 `/health` 200）；`cargo test --lib` 定向：async 过滤 30、`service::sys_task_service::tests` 2、`middleware::permission::tests` 60、`initialize::rate_limit::tests` 7、`common::i18n::tests` 26、`integration_tests::sys_task` 6（含新增 b640 状态机/守卫集成）、`i18n_keys` 3、`resource_gate` 3、`egress_audit` 3、`docs::tests` 1；前端 Prettier/ESLint `--max-warnings=0`/`vue-tsc --noEmit` 通过、受影响 vitest（task.test 2 + taskReplayRef 6 + TaskProgress 15 + i18n 72）通过、嵌入构建 1081 文件 `.map=0`；独立探针库 18081 `_logs/b640_probe.py` **33/33 PASS**（pending 取消/重复幂等/列表筛选/只读 403/非本人 403/超管可/running 409/非异步 400；导出源侧车重试成功、幂等同子任务、缺 meta 409、缺模块权限 403；取消导入源保留 input+meta 并真实导入成功、子清理/报告可下、DELETE 清源与子；嵌入 bundle 含取消/重试文案与端点）；静态审计 perm 前端 176 键/323 引用点、后端 544 键、OpenAPI 349/445/395 欠账 93 不扩大、ts-rs 89/89；专题文档 `docs/optimization/admin-console-audit-2026-12-18-b640.md`、本台账 §49、`CHANGELOG.md`、`stepby-axum/docs/testing-guide.md`、`stepby-vue/tests/e2e/RUN-RECIPE.md`（4.13）、根 `AGENTS.md`（76 条）同步；文档门禁 7/7 PASS（docgate 修正公开文档私有 intra-doc 链接并清 `target/doc` 后重跑通过）、手工守卫 12 项 EXIT=0、`graphify update .` 49179 nodes/102687 edges/1802 communities、初始悬挂审计 46 枚历史归档无新增，提交后 stepby-vue lint-staged 备份 85c5769（与 ecad6d8 整树相同、diff 0）已归档包装 a8b16d0 并登记基线后复跑 `dangling_audit.py` exit 0，三仓 Git 收尾日志见 `_logs/b640_*.log`。按规则本轮只测变化/影响面，未执行全量测试。

## 50. b641 全链路核查优化方案与导入模板字段自定义及失败报告脱敏

- **选题与方案**：复核 b640 §7 候选后选择**导入模板字段自定义与脱敏策略**；方案比较：A 各模块 service 各自扩展模板列/校验/脱敏（7 份副本漂移，否决）；B 新增 `service/import_template.rs` 单一事实源 + `fields` 表单参数（兼容无 body/同步用户端点）+ `GET template-fields` 元数据 + 复用 `sys_user_pref.extra.importTemplatePrefs` 个人偏好 + 失败报告统一 `mask_report_cell`（采纳）；C 新建全局模板配置表/管理端模板管理（需迁移/权限/菜单且非个人选择，否决）。无新表/迁移/权限键/菜单/前端路由/新依赖；新增 3 条路由（OpenAPI 352/448/398 欠账 93 不扩大），敏感限流保持 76 条。
- **模板字段单一事实源（P1）**：`service/import_template.rs` 集中 7 模块 47 字段（key/中英表头/示例/列宽/required/sensitive）与 `template_fields`/`normalize_selected_fields`/`build_template`/`mask_kind_for_header`/`mask_report_cell`；users/posts/dict_type/dict_data/dept/role/config 7 个 service 模板函数全部薄包装委托，`sys_user_service::build_user_import_template_with_fields` 让同步用户模板与异步模板共用 builder；6 个单测覆盖默认列序/子集顺序/未知/缺必填/去重/脱敏别名。
- **`fields` 参数与兼容**：英文/中文逗号拆分→trim→去空→去重保序；空白/缺省回退全部字段默认顺序；未知字段与缺少必填列 400（`error.task.import_template_fields_unknown`/`_empty`/`_required` 双语）；新增 `common::extract::OptionalLenientForm<T>` 空体返回 Default、非空复用 LenientForm，异步模板与同步 `POST /system/user/importTemplate` 均支持无 body 200 默认模板与带 `fields` 200 子集。
- **模板字段元数据与个人偏好（P1）**：新增 `GET /system/async-import/{module}/template-fields`（any-of 权限 + `ensure_module_permission` 精确校验，返回 module/fields 的 key/labelZh/labelEn/required/sensitive）；新增 `GET/PUT /system/profile/import-template-prefs[/{module}]`（`is_login_only_path` 仅登录、无 RBAC 权限键，JSON `{fields:string[]}`，空数组清偏好）；偏好复用 `sys_user_pref.extra.importTemplatePrefs`，写路径 `write_guard::user_pref_key(user_id)` 闸内重读合并保留 `tourSeenVersion`/`filterSchemes`/未知键，空映射移除键；同一 `normalize_selected_fields` 校验；横向预存修复：`extra_with_filter_schemes` 与新 helper 序列化失败改 `?` 上抛（不再 `.ok()` 折成清空偏好），`handler::api_contract_guard::SNAPSHOT_WIRING` 补登记 `sys_dict_service.rs` 2 处既有 `snapshot_or_null` 消费（62 处/16 服务，断言同步）。
- **失败行报告脱敏（P0）**：`async_import_service::build_failure_report_table(module, xlsx_bytes, errors, locale_zh)` 逐单元格调 `mask_report_cell`：user/dept 手机号 `masking::mask_phone`、邮箱 `masking::mask_email`，config 参数键值固定 `***`；覆盖中英表头与解析器别名（user/dept 手机与邮箱、config 键值 `参数键值/键值/参数值/config value/config_value/configvalue/parameter value/parameter_value/value` 等），保留行号/原列序/错误原因，全成功仅表头；单测断言 `138****8002`。
- **路由/权限/OpenAPI/i18n**：`async_import_handler` 新增 `AsyncImportTemplateDto` 与 `template_fields`，`sys_user_pref_handler` 新增两 handler，`sys_task_router`/`sys_user_pref_router` 注册 3 条路由；`middleware/permission.rs` 的 `async_import_route_alternatives`/`PERM_ROUTE_TABLE` 加入 template-fields，`is_login_only_path` 加 profile prefs 两路由并补单测；`docs.rs` 注册 3 path/5 schema；zh-CN/en-US 新增 3 个 `error.task.import_template_fields_*`。
- **前端真实实现（P1）**：`api/system/asyncImport.ts` 新增模板字段/偏好类型与 `getImportTemplateFields`/`getImportTemplatePrefs`/`saveImportTemplatePref`；新增 `components/AsyncImportDialog/templateFields.ts` 纯函数（`templateFieldLabel`/`resolveTemplateSelection`/`moveTemplateField`）；`AsyncImportDialog/index.vue` 打开并行加载元数据+偏好（ticket 防旧响应、`Promise.allSettled` 失败降级）、折叠面板字段复选框（必填禁用）/移除/上移/下移/保存偏好/恢复默认、下载等待在途元数据 Promise 后发送 `{fields: selected.join(',')}`、元数据失败发 `{}` 默认模板、未保存字段改动纳入脏守卫；双端 `tool.ts` 增加 `asyncImport.templateFields.*`；测试 `asyncImport.test.ts` 12 + `templateFields.test.ts` 5 + `asyncImportDialog.test.ts` 4 = 21/21，i18n 5 文件 72/72。
- **同类横向与影响面**：模板列/元数据/校验/脱敏共用 `import_template` spec；7 个 service 模板函数无副本；同步用户模板与异步共用 builder；偏好读写共用 `user_pref_key` 与 extra 合并 helper；3 条路由登记 OpenAPI/权限/登录白名单单测；前端 7 业务页共用同一弹窗/纯函数/API；无 schema/迁移/新表/权限键/菜单/前端路由/限流档位；预存形状锁消费漏登与 extra 序列化失败静默清空一并修复。
- **验证、门禁与文档**：后端 `cargo fmt --check`、`cargo clippy --all-targets -- -D warnings`、`cargo build --bin stepby-axum` 通过（构建前停 8080，探针后恢复 8080 `/health` 200）；`cargo test --lib` 定向：`import_template` 11/11、`async_import_service::tests` 7/7、`sys_user_pref_service` 22/22、`middleware::permission::tests` 60/60、`api_contract_guard` 24/24、`docs::tests` 1/1、`common::i18n::tests` 26/26、`integration_tests::i18n_keys` 3/3、`initialize::rate_limit::tests` 7/7、`integration_tests::sys_user_extra` 10/10、`integration_tests::egress_audit` 3/3、`integration_tests::resource_gate` 3/3、`integration_tests::sys_task` 6/6；前端 Prettier/ESLint `--max-warnings=0`/`vue-tsc --noEmit` 通过、受影响 3 文件 21/21 与 i18n 72/72、嵌入构建 1081 文件 `.map=0` 入口 `static/js/index-9y3TqY9W.js`；独立探针库 18081 `_logs/b641_probe.py` **52/52 PASS**（7 模块元数据顺序/required/sensitive/双语标签、模板无 body/子集/中文逗号/去重/空白回退/缺必填与未知 400、同步端点同修、operator 跨模块 403/noperm 403、偏好规范化/保留 extra 其它键/空数组清除/错误不改旧值/无权限仅登录 200/未登录 401、配置失败报告键值 `***` 与用户报告手机/邮箱掩码且原值不在报告、DELETE 清任务、嵌入 bundle 端点与文案）；静态审计 perm 前端 176 键/323 引用点、后端 544 键、OpenAPI 352/448/398 欠账 93 不扩大、ts-rs 89/89、view 151/151；专题文档 `docs/optimization/admin-console-audit-2026-12-18-b641.md`、本台账 §50、`CHANGELOG.md`、`stepby-axum/docs/testing-guide.md`、`stepby-vue/tests/e2e/RUN-RECIPE.md`（4.14）同步；文档门禁、手工守卫、`graphify update .`、悬挂审计与三仓 Git 收尾日志见 `_logs/b641_*.log`。按规则本轮只测变化/影响面，未执行全量测试。

## 51. b642 全链路核查优化方案与导出模板及定时订阅

- **选题与方案**：复核 b641 §7 候选后选择**导出模板与定时订阅**；方案比较：A 新建 `sys_export_template`/`sys_export_subscription` 两表 + DDL + 权限种子 + 菜单 + 回收站/审计台账 + 独立管理页（回归面大、个人配置无需共享，否决）；B 复用 `sys_user_pref.extra`（`exportTemplates`/`exportSubscriptions`）+ 7 个仅登录自助路由 + 服务层按模块权限复核 + 调度器内置任务 `export_sub_due` 每分钟扫描 + 任务中心弹窗（采纳）；C 仅前端 localStorage（丢缓存、无调度，否决）。无新表/迁移/权限键/菜单/前端路由/新依赖；新增 7 个仅登录路由（5 路径模板），OpenAPI 359/455/403 欠账 93 不扩大，敏感限流保持 76 条。
- **存储/校验/写闸（P1）**：`service/export_preset_service.rs` 实现 `ExportTemplate/ExportSubscription` 模型与保存 DTO、上限（模板 20/订阅 10）、名称 trim 校验（30 字符）、6 段 cron 解析与 `cron_is_due`（按 `[scheduler].timezone` 墙钟比较，anchor=updatedAt）、extra 合并 helper（保留未知键/序列化失败上抛）；`sys_user_pref_service` 新增模板/订阅 CRUD/运行态回写 `record_export_subscription_run`（租户谓词）、`find_pref_model`/`list_export_subscription_pref_rows`；所有写走 `write_guard::user_pref_key(user_id)` 闸内重读合并，单条执行用 `export_sub_run_key(user_id, sub_id)`；同模块同名覆盖保留 id/createdAt；仅切换 enabled 或改名保留运行态，模块/筛选/字段/cron 变更清空运行态；`repository/sys_user_pref.rs::find_export_subscription_extras` 粗筛 `extra` 含 `exportSubscriptions` 的行。
- **权限复核三入口与 PAT 收口（P0/P1）**：`handler/sys_user_pref_handler.rs` 新增 7 handler（GET/POST `/system/profile/export-templates`、DELETE `/{templateId}`、GET/POST `/system/profile/export-subscriptions`、DELETE `/{subId}`、POST `/{subId}/run`），`router/sys_user_pref_router.rs` 注册、`docs.rs` 登记 7 path + 5 schema + expected paths、`is_login_only_path` 7 项白名单并补单测；保存模板/保存订阅调用 `validate_export_definition_for_operator`（模块权限 + 字段/筛选归一，共用异步导出提交同一判据，operlog/flow_doc 才支持字段选择），手动运行 `RunMode::Manual { pat_scopes }`、调度 `RunMode::Scheduled` 调 `submit_for_owner(pat_scopes=None)` 并校验账号存活/启用/同租户；横向安全修复：`/system/profile/export-` 加入 `is_pat_management_path` 禁止 PAT 访问（防缩权 PAT 绕过 scope 触发超作用域导出）并补 4 路径断言。
- **异步导出复用（P1）**：`service/async_export_service.rs` 抽出 `authorize_export_module`/`normalize_export_definition_internal`/`normalize_export_preset_definition`/`validate_export_definition_for_operator`/`submit_for_owner`，`submit` 委托；新增 2 个 preset 定义归一单测（全文件 12 passed）；模板/订阅保存/运行与提交共用同一字段白名单/筛选 DTO 反序列化/权限判定。
- **调度与集群互斥（P1）**：`scheduler/mod.rs::register_export_subscription_job` 仅 `builtin_crons_registered=true` 注册 cron `0 */1 * * * *` 内置任务（Weak<AppState>、整轮锁 `lock:scheduler:export_sub_due` 按 `cluster_mode.requires_round_lock(true)`、每轮最多 20 条、429/404 仅 info 跳过、其他 warn、失败脱敏截断 300 字符写 `lastStatus=failed/lastError`）；`initialize/mod.rs` 在 AppState 构造后调用；测试 harness 不注册（无墙钟后台写入）。
- **前端真实实现（P1）**：新增 `api/system/exportPreset.ts`（7 API + 类型，2 契约测试）；`components/ExportPresetDialog/exportPresetMeta.ts`（7 模块、operlog 11/flow_doc 10 字段目录、4 个 cron 预设、筛选 JSON 解析与时间格式，5 测试）；`ExportPresetDialog/index.vue`（双 tab：模板列表/字段勾选全选清空→null/JSON 筛选校验/保存/立即导出 emit；订阅列表/启停保留定义字段/立即运行回写运行态/编辑删除/表单 cron 预设与自定义/校验；`Promise.allSettled` 并行加载；4 组件测试）；`views/system/task/index.vue` 工具栏新增仅登录「导出模板/订阅」入口挂载弹窗并刷新任务列表；双端 `tool.ts` 补 `exportPreset.*` 文案（i18n 3 文件 56 passed）；前端 3 文件 11/11 vitest。
- **同类横向与影响面**：模板/订阅/手动/调度共用定义归一与模块权限；偏好写统一 `user_pref_key`、单条执行统一 `export_sub_run_key`、运行态回写统一租户谓词；7 路由在 OpenAPI/仅登录白名单/PAT 禁止前缀/单测四处登记；`normalize_export_preset_definition` 与异步导出共用校验；前端单弹窗/单纯函数；无 schema/迁移/新表/权限键/菜单/前端路由/限流档位；旧 b636–b641 导入/导出/任务链路无改动语义。
- **验证、门禁与文档**：后端 `cargo fmt --all -- --check`、`cargo clippy --all-targets -- -D warnings`、`cargo build --bin stepby-axum` 通过（构建前停 8080，探针后恢复 8080 `/health` 200）；定向测试 `export_preset_service` 7、`async_export_service::tests` 12、`sys_user_pref_service` 23、`middleware::permission::tests` 60、`api_contract_guard` 24、`docs::tests` 1、`common::i18n::tests` 26、`integration_tests::i18n_keys` 3、`initialize::rate_limit::tests` 7、`integration_tests::sys_user_extra` 10、`integration_tests::sys_task` 6、`scheduler::tests` 47；前端 Prettier/ESLint `--max-warnings=0`/`vue-tsc --noEmit` 通过、3 文件 11/11 与 i18n 56/56、嵌入构建 1081 文件 `.map=0` 入口 `static/js/index-DQdG4e50.js`；独立探针库 18081 `_logs/b642_probe.py` **43/43 PASS**（模板 CRUD/同名覆盖/字段与筛选归一/未知字段与模块不支持字段 400/上限 20/删除 404/无权限 403；订阅 CRUD/非法或空 cron 400/上限 10/启停保留运行态/改 cron 清空/手动 run 生成 async_export 任务并回写/失败脱敏无路径/跨用户隔离；extra 保留 tourSeenVersion/futureFeature；调度真实到期触发启用订阅、禁用不触发、启动日志含 `内置定时任务注册成功: export_sub_due`；清理探针产物与探针库）；静态审计 perm 前端 176 键/323 引用点、后端权限类字面量 545（含新增锁键 `lock:scheduler:export_sub_due`，非权限键）、OpenAPI 359/455/403 欠账 93 不扩大、ts-rs 89/89、view 151/151；专题文档 `docs/optimization/admin-console-audit-2026-12-18-b642.md`、本台账 §51、`CHANGELOG.md`、`stepby-axum/docs/testing-guide.md`、`stepby-vue/tests/e2e/RUN-RECIPE.md`（4.15）同步；文档门禁、手工守卫、`graphify update .`、悬挂审计与三仓 Git 收尾日志见 `_logs/b642_*.log`。按规则本轮只测变化/影响面，未执行全量测试。

## 52. b643 全链路核查优化方案与导出订阅结果通知

- **选题与方案**：复核 b642 §7 候选后选择**导出订阅结果通知（站内信/账号邮箱邮件/WebHook 事件）**；方案比较：A 新建 `sys_export_notification` 通知表 + 独立队列/页面 + 新路由（回归面大，否决）；B 复用 `sys_user_pref.extra.exportSubscriptions` 增加 `notifyChannels` 与通知运行态 + worker 终态即时通知 + 调度器每分钟补偿扫描 + `SysMsgService` 平台模板 `export_sub_notify`（站内信/账号邮箱）+ 租户级 WebHook 目录事件 + 弹窗通知渠道复选/结果列（采纳）；C 仅站内信（多通道不足，否决）；D 创建任务即通知（非结果，否决）。无新表/迁移/权限键/菜单/前端路由/OpenAPI 路由/新依赖；OpenAPI 359/455/403 欠账 93 不扩大，敏感限流保持 76 条，WebHook 事件目录 16→18（旧 16 顺序不变）。
- **个人通知渠道与幂等回写（P1）**：`service/export_preset_service.rs` 新增通知常量（`MAX_NOTIFY_PER_ROUND=50`、`EXPORT_NOTIFY_CHANNEL_SITE/EMAIL`、`EXPORT_SUB_NOTIFY_TEMPLATE_CODE=export_sub_notify`、`EXPORT_SUB_EVENT_COMPLETED/FAILED`、`EXPORT_SUB_NOTIFY_LOCK_TTL_SECS=120`）、订阅模型 `#[serde(default)]` 通知字段、`normalize_notify_channels`（trim/lower、只认 site/email、去重、固定顺序 site→email，非法 400 `error.export_preset.notify_channel_invalid`）、`ensure_operator_email_available`（归属账号同租户/启用/`is_valid_email`，无有效邮箱 400 `error.export_preset.email_unavailable`）、`summarize_notify_outcome`（skipped/sent/partial/queued/failed）、`sanitize_result_text`（折叠盘符路径、截断 300 字）、`send_subscription_notify_channel`（`SysMsgService::send` 渲染 subject/content 并按渠道覆写 channel_code，site `to_addr=user_id`、email 账号当前邮箱；`send_resolved` status 0 sent/2 queued/其余 failed）、`notify_one_subscription`、`notify_export_task_terminal`、`sweep_export_subscription_notifications`；`sys_user_pref_service.rs` 订阅保存通知渠道 `None` 保留 previous、定义变更清空任务态与通知态、仅通知渠道变更清空通知态保留任务态，新增 `record_export_subscription_notify` 在 `write_guard::user_pref_key` 闸内重读要求 `last_task_id == task_id` 且未通知过同任务才回写状态/脱敏错误/时间；`common/write_guard.rs` 新增 `export_sub_notify_key(user_id, sub_id, task_id)`；单测 `export_preset_service` 10、`sys_user_pref_service` 23。
- **双路径触发与补偿（P1）**：`async_export_service::run_job` 任务终态（success/failed/cancelled）后立即调 `notify_export_task_terminal`（钩子错误不覆盖任务终态）；调度 `export_sub_due` 的 `run_due_subscriptions` 末尾调 `sweep_export_subscription_notifications`（每轮最多 50 条），覆盖 worker 崩溃/回收器判失败；两路径共用 `notify_one_subscription` + 写闸 + 订阅 `lastNotifyTaskId` 幂等（探针验证同任务仅一条站内信日志、失败补偿仅一条）。
- **WebHook 事件与种子（P1）**：租户级 WebHook 每次订阅任务终态始终 `emit_event`（无匹配回调为空操作），payload 含 subscriptionId/subscriptionName/module/taskId/taskName/status/result/ownerUserId/tenantId，result 经 `sanitize_result_text`；`migration/src/migrations/m20261003_000002_webhook_event.rs` `WEBHOOK_SEED_EVENTS` 16→18 追加 `export.subscription.completed`/`export.subscription.failed`，`entity/sys_webhook_event.rs` 与 `initialize/{mod,ledger}.rs` 注释同步；`initialize/schema.rs::ensure_msg_template_seeds` 新增 `sys_msg_channel` 存在检查并幂等 `flow_insert` 默认 email 渠道（`channel_code='email'`/`channel_type='email'`/status `0`，主键 `channel_id`，dev 库已有 id=85）及平台模板 `export_sub_notify`（tenant 0，site 默认，主题「导出订阅：{{sub_name}} {{status_label}}」正文含 sub_name/task_id/task_name/status_label/result）；`initialize/tests.rs` LEGACY_KEYS/长度断言 16→18，`webhook_seed_events_match_legacy_set` 1。
- **横向同类预存缺陷修复（P0）**：运行权限过滤测试命中 `middleware::op_recording::tests::production_code_never_hand_rolls_superadmin_permission_checks` 失败——三处任务归属入口手写 `perms.iter().any(|p| p == "*:*:*")`（`async_task_control.rs::ensure_action_allowed`、`sys_task_handler.rs::download_async_export`、`async_import_handler.rs::download_report`）；在 `middleware/permission.rs` 新增单一事实源 `is_platform_superadmin(pat_scopes, permissions)`（仅非 PAT 且有效权限含 `*:*:*`），三处统一改用并新增单测 `platform_superadmin_bypass_rejects_pat_even_with_full_scope`（非 PAT 超管 true、普通权限 false、PAT 满 scope 仍 false），形状锁测试 1 通过、权限模块测试 61 通过。
- **前端真实实现（P1）**：`api/system/exportPreset.ts` 新增 `ExportNotifyChannel`、订阅通知字段与保存参数；`components/ExportPresetDialog/index.vue` 订阅表单新增通知渠道复选（site/email）、订阅表「结果通知」列（渠道 tags + `lastNotifyStatus` tag + `lastNotifyError` tooltip），启停/保存显式携带既有通知渠道（旧客户端省略后端保留原渠道）；双端 `tool.ts` 新增 `notifyColumn/notifyChannels/notifySite/notifyEmail/notifyNone/notifyHint/notifyStatus.{sent,partial,queued,failed,skipped}`（zh skipped「仅事件」）；ESLint/Prettier/vue-tsc 通过，定向 vitest 8 文件 83 测试通过（含 API 契约/组件/i18n），嵌入构建 1081 文件 `.map=0` 入口 `static/js/index-BHA-sPKT.js`。
- **同类横向与影响面**：渠道归一/outcome/结果脱敏单一事实源；worker 与调度补偿共用 `notify_one_subscription` 与 `export_sub_notify_key` 写闸；邮箱保存预约校验与发送前复核同判据；WebHook 事件在迁移/实体/初始化测试/文档四处同步 18；模板/渠道种子幂等不覆盖管理修改；前端单组件/单 API 类型/双语同步；无 schema/迁移/新表/权限键/菜单/前端路由/OpenAPI 路由；旧 b642 订阅（无新字段）默认空渠道可读可删，任务取消/重试/下载/清理与导入链路无改动语义。
- **验证、门禁与文档**：后端 `cargo fmt --all -- --check`、`cargo clippy --all-targets -- -D warnings` 通过（修正测试 `&vec![]` → `&[]` 的 useless_vec），定向测试 `export_preset_service` 10、`async_export_service::tests` 12、`sys_user_pref_service` 23、`middleware::permission::tests` 61、`production_code_never_hand_rolls_superadmin_permission_checks` 1、`api_contract_guard` 24、`docs::tests` 1、`common::i18n::tests` 26、`integration_tests::i18n_keys` 3、`initialize::rate_limit::tests` 7、`initialize::tests::single_source_sql_tests::webhook_seed_events_match_legacy_set` 1、`integration_tests::sys_user_extra` 10、`integration_tests::sys_task` 6、`scheduler::tests` 47；前端 Prettier/ESLint/`vue-tsc --noEmit` 通过、8 文件 83 测试、嵌入构建通过；独立探针库 18081 `_logs/b643_probe.py` **30/30 PASS**（启动注册与种子、历史订阅兼容、渠道归一/非法 400、无邮箱 400、省略保留/显式清空、success 任务站内信/邮件/WebHook completed、同任务 2.5s 仅一条日志幂等、注入失败任务 9943 调度补偿 failed 站内信/WebHook 且无盘符路径仅一条、无权限 404/403、extra 保留、清理产物与探针库恢复 8080 `/health` 200）；静态审计 perm 前端 176 键/323 引用点、后端权限类字面量 545、OpenAPI 359/455/403 欠账 93 不扩大、ts-rs 89/89、view 151/151；专题文档 `docs/optimization/admin-console-audit-2026-12-18-b643.md`、本台账 §52、`CHANGELOG.md`、`stepby-axum/docs/testing-guide.md`、`stepby-vue/tests/e2e/RUN-RECIPE.md`（4.16）同步；文档门禁、手工守卫、`graphify update .`、悬挂审计与三仓 Git 收尾日志见 `_logs/b643_*.log`。按规则本轮只测变化/影响面，未执行全量测试。
## 53. b644 全链路核查优化方案与共享/租户级导出模板与订阅可见性

- **选题与方案**：复核 b643 §7 候选后选择**共享/租户级导出模板与订阅可见性**；方案比较：A 新建 `sys_export_template_share` 共享表/租户模板表 + 迁移 + 新权限键/菜单/页面（回归面大，否决）；B 复用 `sys_user_pref.extra.exportTemplates/exportSubscriptions` 与筛选方案同一共享模型（`ShareState`/`resolve_share_state`/`finalize_share_state`/`ShareVisibilityContext`/`shared_target_visible`，零迁移零新表零新权限键，共享列表仅登录但导出按当前账号模块权限复核，采纳）；C 仅租户 bool（粒度不足，否决）；D 仅静态快照复制（撤销/失效不实时，否决）。新增三条仅登录 GET 路由，OpenAPI 文档出口 362 / 声明 458 / 运行面 406（欠账 93 不扩大），无新表/迁移/权限键/菜单/前端路由/新依赖，敏感限流保持 76 条。
- **共享模型与保存/删除（P1）**：`service/sys_user_pref_service.rs` 泛化 `ShareState` 与 `resolve_share_state`/`finalize_share_state`，`service/export_preset_service.rs` 导出模板/订阅新增 `shared`（默认 false）、`shareScope`（tenant/department/custom，未知回退 tenant）、`includeSubDepts`、`sharedUserIds`、`sharedRoleIds`、`ownerName` 快照与仅列表下发的 `ownerUserId`（DTO 共享字段全 `Option`：省略保留原态、显式取消共享清空范围/ACL/ownerName）；custom 自排除/去重/非正 ID 过滤/空目标 400、目标须同租户启用存活用户或角色，department 需调用者有部门且 `includeSubDepts` 仅 department 生效；保存/删除写闸内 `upsert_conn` 与 `record_export_preset_audit` 同 `txn`，共享变更不清订阅运行态/通知态；旧数据无共享字段默认私有/tenant/空 ACL 兼容。
- **共享可见性与只读隔离（P1）**：`ShareVisibilityContext` + `build_share_visibility_context`（一次批量查分享人存活部门、调用者祖先链与有效角色集合）+ `shared_target_visible`/`dept_within_owner_scope` 由筛选方案与导出共享共用：Tenant 同租户存活成员、Department 同部门或 `include_sub_depts` 按 `sys_dept.ancestors` 覆盖子部门（缺链 fail-closed）、Custom 指定用户或有效角色成员；软删/停用/跨租户分享人缺键不下发；共享列表排除本人、按 updatedAt 倒序、最多 50 条、`ownerUserId` 仅列表下发；个人列表仍只含本人对象，非所有者对共享订阅 run/覆盖/删除 404；共享模板立即导出/复制保存仍按当前操作者 RBAC 复核模块导出权限（不放大权限）。
- **路由/权限/OpenAPI（P1）**：`handler/sys_user_pref_handler.rs` 新增 `list_shared_export_templates`/`list_export_preset_share_options`/`list_shared_export_subscriptions`，`router/sys_user_pref_router.rs` 注册 `GET /system/profile/export-templates/shared`、`/system/profile/export-presets/share-options`、`/system/profile/export-subscriptions/shared`；`middleware/permission.rs` `is_login_only_path` 白名单三条且断言不在 `PERM_ROUTE_TABLE`，PAT 正向样例补三条（命中 `/system/profile/export-` 阻断前缀）；`docs.rs` 注册路径清单 + OpenAPI `paths`/`schemas`（`FilterSchemeShareOptionsVo/UserVo/RoleVo`）同步，`docs::tests` 1、权限测试 61、`api_contract_guard` 24。
- **同事务审计（P1）**：`record_export_preset_audit` 在业务事务连接写 `sys_audit_change`（table=`sys_user_pref`、row_pk=`et_*`/`es_*`、operator 当前用户、action INSERT/UPDATE/DELETE）；`export_template_audit_snapshot`/`export_subscription_audit_snapshot` 含 kind/tenantId/ownerUserId/ownerName/name/module/filters/fields/shareScope/includeSubDepts/sharedUserIds/sharedRoleIds/updatedAt（订阅另含 cron/enabled/notifyChannels）；`should_audit = 原对象已共享 或 新对象共享`，私有对象日常改动不留痕、非法保存 400 不留痕、失败随事务回滚；单测 `b644_shared_export_presets_visibility_audit_and_unshare`，`audit_ledger_matches_code` 1。
- **前端真实实现（P1）**：`api/system/exportPreset.ts` 新增 `ExportPresetShareFields` 与三条 API，模板/订阅及 SaveParams 继承；`components/ExportPresetDialog/index.vue` 个人两表加共享范围列、两表单加共享开关/tenant-department-custom 范围/department 子部门 checkbox/custom 用户角色多选（share-options 加载/失败重试/空态，watch 在 custom 自动加载）、团队共享模板/共享订阅只读分区（名称/分享人/模块/共享范围/更新时间 + 模板立即导出/复制为我的、订阅复制为我的）；`exportPresetMeta.ts` 新增 `nextCopyName`（按 Unicode 字符截断、避同名、空名回退「未命名」）；`buildSharePayload`（私有新建/未共享省略字段、取消共享显式 shared=false、custom 空目标 `modal.msgWarning`）、`existingSharePayload`（启停订阅保留共享 ACL）、复制订阅默认 `enabled=false/notifyChannels=[]` 私有；双端 `tool.ts` 补双语键；ESLint/Prettier/vue-tsc 通过，定向 vitest 8 文件 88 测试通过，嵌入构建 1081 文件 `.map=0` 入口 `static/js/index-sARr-AHg.js`。
- **同类横向与影响面**：共享解析/可见性/审计快照/复制命名均单一事实源；筛选方案与导出共享共用 `ShareState`/`resolve_share_state`/`finalize_share_state`/`ShareVisibilityContext`/`shared_target_visible`/`dept_within_owner_scope`；三条路由在 router/权限白名单/OpenAPI 路径清单与 schema/PAT 测试同步；前端引用 ExportPresetDialog/exportPreset 的其它文件仅 `views/system/task/index.vue` 未受影响；修正 `sys_user_pref_service.rs` 一处 `unnecessary_lazy_evaluations` 并移除审计辅助函数未使用形参。
- **验证、门禁与文档**：后端定向测试 `export_preset_service` 11、`sys_user_pref_service` 24、`middleware::permission::tests` 61、`docs::tests` 1、`api_contract_guard` 24、`common::i18n::tests` 26、`integration_tests::i18n_keys` 3、`audit_ledger_matches_code` 1、`middleware::op_recording::tests` 4、`integration_tests::sys_user_extra` 10、`async_export_service::tests` 12；前端 Prettier/ESLint/`vue-tsc --noEmit` 通过、8 文件 88 测试、嵌入构建通过（1081 文件、`.map=0`、入口 `static/js/index-sARr-AHg.js`）；独立探针库 18081 `_logs/b644_probe.py` **47/47 PASS**（OpenAPI 三路径、候选排除自己、无权限 403、默认私有/tenant/空 ACL、租户共享与私有隔离、本人排除、部门含子部门、custom 用户/角色 ACL、空目标 400 不改写、取消共享/再共享、软删分享人隐藏、共享订阅只读 404 与启停保留 custom ACL、模板 INSERT+UPDATE×4+DELETE 与订阅 INSERT+UPDATE+DELETE 审计动作及快照、探针清理并恢复 8080 `/health` 200）；静态审计 perm 前端 176 键/323 引用点、后端权限类字面量 545、OpenAPI 362/458/406 欠账 93 不扩大、ts-rs 89/89、view 151/151；专题文档 `docs/optimization/admin-console-audit-2026-12-18-b644.md`、本台账 §53、`CHANGELOG.md`、`stepby-axum/docs/testing-guide.md`、`stepby-vue/tests/e2e/RUN-RECIPE.md`（4.17）同步；文档门禁、手工守卫、`graphify update .`、悬挂审计与三仓 Git 收尾日志见 `_logs/b644_*.log`。按规则本轮只测变化/影响面，未执行全量测试。
## 54. b645 全链路核查优化方案与异步任务产物公开下载分享链接

- **选题与方案**：按 b644 §7 优先级排序选择公开链接/跨租户共享中的**异步任务产物公开下载分享链接**；方案比较：A HMAC 无状态签名 URL（撤销/次数/计数仍需服务端状态，另引入签名密钥轮换与旧密钥回退，否决）；B 服务端随机 256-bit 票据 + `sys_user_pref.extra.downloadShares` 哈希存储（零新表零迁移零配置零签名密钥，天然支持过期/撤销/次数/任务与分享人校验及审计，采纳）；C 新建 `sys_async_download_share` 表/实体/仓储/回收站/权限种子（回归面大，否决）；D 仅给登录下载加权限键/角色（无法匿名或跨组织，否决）。令牌 `sbdl.{ownerUserId}.{linkId}.{secret}`（`dl_`+16hex，32B `OsRng` secret base64url 无填充，整串 ≤96），服务端只存 SHA-256 并用常量时间比较；默认有效期 1440 分钟（5..=10080），`maxDownloads` 0 不限或 1..=1000；公开失败统一 404 通用文案；新增 3 条管理路由（4 操作）与 1 条公开路由，OpenAPI 文档出口 366 / 声明 462 / 运行面 409（欠账 93 不扩大），无新表/迁移/权限键/菜单/前端路由/新依赖，敏感限流 76→79 条。
- **令牌与存储（P1）**：新 `service/download_share_service.rs` 生成/解析/哈希/常量时间比较/状态派生/列表/创建/撤销/公开领取；`service/sys_user_pref_service.rs` 新增 `list/find/create/revoke/consume_download_share`，与筛选方案/导出模板/订阅共用 `user_pref_key` 写闸与 `extra_object`/`extra_with_json_key`（保留其它 extra 键），创建时清理 7 天保留窗外历史、单用户 ≤50、单任务有效 ≤20；创建/撤销在业务 `upsert_conn` 同事务写 `sys_audit_change`（table=`sys_user_pref`、row_pk=`dl_*`、INSERT/UPDATE，快照不含 token/tokenHash/明文，重复撤销幂等不留痕），下载消耗写闸内复核并原子递增 `downloadCount`（`maxDownloads=1` 并发仅一次成功）。
- **归属、状态与公开领取（P1）**：`ensure_share_allowed` 仅任务创建者本人或非 PAT 平台超管（复用 `middleware::permission::is_platform_superadmin` 单一事实源，不手写超管判定；先归属再暴露类型/状态差异）；`create_share` 按 `tenant_scope` 取任务、仅 `async_export`/`async_import` 且 `success` 可签发；`resolve_public_download` 依序校验令牌格式、链接存在、哈希、撤销/过期/次数、分享人存活启用（`find_active_by_user_id`）、任务存在且 taskTenantId/taskType/taskOperatorId/success 快照一致（防删除后 id 复用）、产物存在，加载文件后写闸内复核消耗；探针覆盖 403/404/400、统一 404 文案、过期、撤销、次数用尽、任务失效/恢复、分享人停用/恢复、任务删除失效、超管代签独立列表。
- **路由/权限/限流/遥测/OpenAPI（P1）**：`handler/download_share_handler.rs` 4 个 utoipa handler；`router/sys_user_pref_router.rs` 管理面 GET+POST `/system/profile/download-shares` 与 DELETE `/{shareId}`；`router/download_share_router.rs` 公开 `GET /public/async-download/{token}`（`PUBLIC_DOWNLOAD_ROUTE` 单源 + `route_layer(rate_limit_middleware)`）并入 `router/public.rs`；`middleware/permission.rs` 仅登录白名单 + `is_pat_management_path` 前缀阻断 + 测试；`initialize/rate_limit.rs` 三档 `/system/profile/download-shares`(20,0.2)、`/system/profile/download-shares/{shareId}`(20,0.2)、`/public/async-download/{token}`(30,0.5) 及 POST 方法范围；`middleware/oper_log.rs` 公开前缀→`module.task`；`middleware/request_id.rs` 公开路由令牌段遥测归一为 `{token}`（支持站点前缀）；`docs.rs` 4 路径与 `DownloadShareVo/CreateDownloadShareDto/CreateDownloadShareVo` schema；`locales/{zh-CN,en-US}.yml` 9 个错误键。
- **公开出口安全头与出站审计（P1）**：`common/egress_audit.rs` 新增 `EgressKind::AsyncTaskPublicDownload`（ALL 6→7、route/handler 单源、接线/falsifiability 单测）与 `record_public_egress`（`oper_name='public-share'`、tenant=任务租户、复用 `compose_record` 脱敏/截断与 `spawn_tracked`）；`public_download` 响应追加 `Referrer-Policy: no-referrer`、`X-Robots-Tag: noindex, nofollow`、`Cache-Control: private, no-store`；`oper_url=/public/async-download/{token}#share=<id>&task=<id>` 不回显令牌，`oper_param` 含 shareId/taskId/taskType/taskName/ownerUserId/downloadCount/maxDownloads/via；失败路径不写审计；探针核验审计/列表/偏好/服务日志/错误日志均无令牌明文，DB 只存 tokenHash，审计不含 tokenHash/secret。
- **前端真实实现（P1）**：`types/api/system/task.ts` 新增下载分享状态/VO/DTO 类型，`api/system/task.ts` 新增 `listDownloadShares`/`createDownloadShare`/`revokeDownloadShare` 与 3 契约测试；`components/TaskShareDialog/shareUrl.ts` 单源构建公开链接（embedded/同源 `/prod-api`/跨域/绝对/空串）与有效期/次数选项；`components/TaskShareDialog/index.vue` 弹窗提示、创建、一次性链接展示与复制（`@/utils/clipboard::copyText`）、本人链接表格（创建/过期/状态/已下载上限/最近下载/撤销）、无明文旧链接、请求序列号防竞态、关闭清空重置；`views/system/task/index.vue` 仅异步导出/导入成功行显示「分享链接」按钮（`v-hasPermi=['system:task:list']`）并挂载弹窗、`onDeactivated` 关闭；双端 `system.ts` 补全 `task.btn.share`/`task.share` 文案；Prettier/ESLint/`vue-tsc` 通过，定向 vitest 11 文件 105 测试通过，嵌入构建 1081 文件 `.map=0` 入口 `static/js/index-zV1X6dAx.js`。
- **同类横向与影响面**：归属判定复用 `is_platform_superadmin`；偏好写路径共用 `user_pref_key` 写闸与同事务审计；公开失败统一 `link_invalid()`；出口审计复用 `compose_record`；`PUBLIC_DOWNLOAD_ROUTE` 在 router/限流/遥测/OpenAPI 四处同步；前端单 API/单弹窗组件/单链接工具与双端文案同步；修复 clippy `manual_range_contains` 并调整签发归属校验先于任务类型/状态提示；既有任务下载/模板/订阅/通知/导入取消重试链路无退化。
- **验证、门禁与文档**：后端定向测试 `download_share` 6、`sys_user_pref_service` 24、`middleware::permission::tests` 61、`docs::tests` 1、`api_contract_guard` 24、`common::i18n::tests` 26、`integration_tests::i18n_keys` 3、`audit_ledger_matches_code` 1、`middleware::op_recording::tests` 4、`integration_tests::sys_user_extra` 10、`async_export_service::tests` 12、`async_import_service::tests` 7、`initialize::rate_limit` 7、`middleware::rate_limit` 12、`middleware::request_id::tests` 14、`middleware::oper_log::tests` 55、`common::egress_audit` 9、`integration_tests::sys_task` 6；前端 Prettier/ESLint/`vue-tsc --noEmit` 通过、11 文件 105 测试、嵌入构建通过（1081 文件、`.map=0`、入口 `static/js/index-zV1X6dAx.js`）；独立探针库 18081 `_logs/b645_probe.py` **41/41 PASS**（OpenAPI 4 操作、401/403/404/400、一次性令牌/哈希/保留 extra 键、列表不回显凭证、安全头与正文、统一 404、计数状态、不限次数、撤销/幂等、过期、任务失效/恢复、分享人停用/恢复、任务删除、超管代签、审计与失败不写、限流档位、令牌不落日志；探针清理并恢复 8080 `/health` 200）；静态审计 perm 前端 176 键/324 引用点、后端权限类字面量 545、OpenAPI 366/462/409 欠账 93 不扩大、ts-rs 89/89、view 151/151；专题文档 `docs/optimization/admin-console-audit-2026-12-18-b645.md`、本台账 §54、`CHANGELOG.md`、`stepby-axum/docs/testing-guide.md`、`stepby-vue/tests/e2e/RUN-RECIPE.md`（4.18）同步；文档门禁、手工守卫、`graphify update .`、悬挂审计与三仓 Git 收尾日志见 `_logs/b645_*.log`。按规则本轮只测变化/影响面，未执行全量测试。
