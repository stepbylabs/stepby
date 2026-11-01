# 全链路逐表审计 1a：数据库实体表 → 后端 → 前端界面

> 生成：2026-10-03 ／ 方式：**真实取证**——`node:sqlite` 读 `stepby-axum/data/stepby.db`（PRAGMA table_info/index_list）+ 逐文件回读 `src/entity|repository|service|handler|router` 与 `stepby-vue/src/api|views` 源码。
> 基线：**现行计数不在本文抄**——只由工具给：`node scripts/verify/link-audit.mjs --gate` 的 PASS 行打印四个计数，`--selftest` 的 OK 行打印判据条数，落盘基线在 `scripts/link-audit-baseline.json`（由 `--baseline` 生成，不是手抄）。
> 为什么改成"不抄"（2026-11-02 批一百四十九）：这一行原先抄着 `tables=65 / routes=426 / apis=344 / pages=133`，而**基线早已是 427**（b140 那批重生成过），自检条数原先抄 58 而工具现打 **68**——两处抄本各漂若干个批次，且没有任何一把锁看得见（`docnum` 只管 AGENTS/TESTING 的行）。同一句纪律本仓已写过多次（"条数一律由脚本自打，文档不抄数"），这次把它落到这份文档上：**抄本要么由锁管，要么删掉**，留着一份没人对的抄比"没有抄本"更坏。
> 原记录 54/319/282/114 是 2026-10-03 的快照，其后本仓继续长了表、路由、接口与页面，计数随之上移；
> 具体口径（含为什么 routes 是"方法级端点去重"而不是 `.route()` 出现次数）与双向对账（L0 审计面破洞 / L1 前端打不通的后端路径 / L2 实体层外无人使用的表 / L3 页面不走 api 层 / L4 端点无前端调用方）写在脚本头注释里，
> 基线文件 `scripts/link-audit-baseline.json`，门禁 `--gate`（L0/L1/L2 非空即失败，不许基线化消化；四个计数与基线不等 ⇒ 红，确认合理后 `--baseline` 重生成并在台账写明增量归因），自检 `--selftest`（含假阳性与假阴性双向控制）。
> （矩阵见 `TENANT-LINK-AUDIT-2026-09-29.md`，本轮在其上逐表深挖。）
> 沿用历史定性（不重复报告）：gen_table/gen_table_column 路由为 /tool/gen/*（取证噪声）；seaql_migrations 为迁移内部表；关联表经主表接口间接操作；22 张"有租户列但前端无租户感知"的表为设计如此。

---

## 一、专项取证汇总（本轮重点 A–E）

### A. 表头排序
- 后端动态排序统一层：`stepby-axum/src/common/sort.rs:1-128`（白名单制 `resolve_column`/`apply_order`），已接入 **24 个 repository**：gen_table、sys_backup_log、sys_config、sys_dict_data、sys_dict_type、sys_frontend_error、sys_job、sys_job_log、sys_logininfor、sys_msg_channel、sys_msg_send_log、sys_msg_template、sys_notice、sys_oauth_provider、sys_oper_log、sys_post、sys_rate_limit、sys_report、sys_report_sub、sys_role、sys_task、sys_user、sys_web_hook、sys_web_hook_log。
- **未接入**（repository 无 `sort::` 引用，grep 取证）：sys_dept、sys_menu、sys_pat、sys_scim_group、sys_tenant、sys_tenant_domain、sys_tenant_menu、sys_user_pref、sys_user_credential、sys_oauth_client、sys_oauth_user、sys_oauth_consent、flow_demo_doc、sys_flow_log、sys_flow_task。
- 前端真实透传 `orderByColumn/isAsc` 仅 4 处：`views/monitor/logininfor/index.vue:229,298`、`views/monitor/operlog/index.vue:327,342`、`views/monitor/logininfor/MyLoginPanel.vue`、`views/tool/gen/index.vue`。无全局自动透传（`utils/` 无 orderByColumn 处理，grep 取证）。
- 前端含 `sortable` 的页面同上 4+2 处；**其余 100+ 列表页表格均未开启表头排序**。

### B. 批量操作
- 有批量（`@selection-change` 多选 + 批量删除）：28 个页面（monitor/frontendError、monitor/job、monitor/job/log、monitor/logininfor、monitor/operlog、system/backup、system/config、system/dict(/data)、system/file、system/message/{channel,log,template}、system/notice(-center)、system/oauth/{client,provider}、system/post、system/rateLimit、system/report(/sub)、system/role(/authUser/selectUser)、system/task、system/user(/authRole)、system/webHook(/log)、tool/gen）。
- **无批量**：system/scimGroup/index.vue:273（仅单条删除）、system/user/profile/patToken.vue:268（仅单条吊销）、system/tenant/index.vue:689（单条，删除属高危操作可接受）、system/dept、system/menu（树形，可接受）。

### C. 导出能力
- 有 Excel 导出（download/export 调用取证）：system/user、system/role、system/post、system/config、system/dict(/data)、system/rateLimit、system/flow、monitor/operlog、monitor/logininfor、monitor/job、monitor/job/log、system/webHook（api/system/webHook.ts 含 /export）。
- **数据量大但无导出**：system/message/log（sys_msg_send_log）、system/webHook/log（sys_web_hook_log）、monitor/frontendError（sys_frontend_error）、system/notice（sys_notice）、system/backup（sys_backup_log）、system/task（sys_task）、system/report(/sub)、system/scimGroup。

### D. 外键级联（删除主表 → 关联表）
| 主表 | 级联行为 | 证据 |
|---|---|---|
| sys_dept | 事务内校验子部门/角色关联/用户关联→阻断；自动清理 sys_user_dept（兼职）；软删 | service/sys_dept_service.rs:637-720 |
| sys_role | 事务内校验用户关联→阻断；物理删 sys_role_menu、sys_user_role；role_key 让位；批量版原子事务 | service/sys_role_service.rs:741-900 |
| sys_menu | 事务内校验子菜单/角色分配；物理删 sys_role_menu | service/sys_menu_service.rs:540-589 |
| sys_notice | 事务级联物理删 sys_notice_read | service/sys_notice_service.rs:503-544 |
| sys_post | 事务内校验已分配→阻断；post_code 让位 | service/sys_post_service.rs:298-355 |
| sys_user | 软删+改名；清理 sys_user_role/user_post/user_dept/notice_read；**未清理 sys_user_credential / sys_user_pref / sys_pat / sys_oauth_user** | service/sys_user_service.rs:1741-1810 |
| sys_tenant | 删除需 0 用户；软删租户+组织树+角色；吊销会话；**未处理 sys_tenant_domain / sys_tenant_menu** | service/sys_tenant_service.rs:1683-1760 |
| sys_oauth_client | 级联删 sys_oauth_consent | service/sso_service.rs:2299-2332 |
| sys_oauth_provider | **未清理 sys_oauth_user 绑定**（孤儿绑定） | service/sys_oauth_service.rs:558-575 |
| sys_web_hook | 删 hook 日志（`let _` 吞错、无事务）后软删 hook | service/sys_web_hook_service.rs:626-641 |
| sys_report | 逐条软删 sub（循环、无事务） | service/sys_report_service.rs:568-595 |
| sys_scim_group | 级联删 member/binding/user_role/user_dept | service/scim_group_service.rs:783-820,947,1042-1149 |
| sys_msg_channel | 不清 sys_msg_send_log（日志保留 channel_code 字符串，审计友好，可接受） | service/sys_msg_service.rs:584-623 |
| sys_job | 软删+改名；sys_job_log 保留（审计设计，且有独立清理接口） | service/sys_job_service.rs:548-577 |

### E. 索引合理性（PRAGMA index_list × repository 查询条件）
- 良好：sys_logininfor（8 个索引覆盖 user/ip/status/login_time/tenant）、sys_oper_log（oper_time/status/business_type/oper_name/oper_ip/tenant）、sys_job_log（job_name/create_time/status/tenant）、sys_msg_send_log（channel_code/status/create_time/tenant+time）、sys_user_credential（user_id）、sys_notice_read（notice_id,user_id）等。
- **缺口**：
  1. flow_demo_doc：查询恒带 `tenant_id` 过滤（repository/flow_demo_doc.rs:72,137），仅 `idx_flow_doc_applicant(applicant_id,status)`，**缺 tenant_id 索引**，列表/批量查全会扫表；
  2. sys_web_hook_log：repository 按 `Status`、`EventType` 过滤（repository/sys_web_hook_log.rs 列引用取证），仅 idx(create_time)、idx(hook_id)，**缺 status/event_type**（日志表会持续增长）；
  3. sys_notice：按 notice_type/status/create_time 过滤（repository/sys_notice.rs 列引用），仅 idx(tenant_id)；
  4. sys_task：按 task_type 过滤（repository/sys_task.rs），仅 idx(status/operator/create_time/tenant)；
  5. sys_frontend_error：按 name/device_type 过滤，仅 idx(level,source)/idx(create_time)/idx(tenant)。

---

## 二、逐表明细（54 张，按功能域分组）

图例：链路完整性 ✅=全链路闭环；◐=经主表/聚合接口间接覆盖；○=内部表无界面（合理）。
后端路由数/前端API数 引自 link-audit 基线矩阵（2026-10-03 复跑）。

### 域 1：用户 / 组织 / 权限（16 张）

| 表 | 列数 | tenant | 路由 | API | 前端页面 | 操作清单 | 完整性 | 问题 |
|---|---|---|---|---|---|---|---|---|
| sys_user | 23 | ✅ | 42 | 38 | system/user(/index,authRole,profile)、system/dept、dashboard widgets | 增删改查/批量删/导出/导入?/启停/重置密码/授权角色/分配部门/匿名化(平台)/PAT 管理 | ✅ | ①删除未级联清理 credential/pref/pat/oauth_user（见问题 1,2）②列表页无表头排序（增强 1）③status/email/login_date 无索引（低） |
| sys_user_credential | 10 | ✅ | 42(随 user) | 38(随 user) | 同 sys_user | 经 user 接口间接读写（改密/重置） | ◐ | 用户软删后凭据行残留（含 passwd 哈希），数据卫生（问题 1） |
| sys_user_dept | 5 | — | 42(随 user) | 38(随 user) | 同 sys_user | 用户多部门兼职，经 user/dept 接口维护 | ◐ | 无 |
| sys_user_post | 2 | — | 42(随 user) | 38(随 user) | 同 sys_user | 经 user 接口维护 | ◐ | 无 |
| sys_user_pref | 10 | ✅ | 42(随 user)+pref | 38 | 同 sys_user | 个人偏好读写（sys_user_pref_handler） | ◐ | 无动态排序接入（低） |
| sys_user_role | 3 | — | 42(随 user/role) | 38 | system/user、system/role | 经 user/role 授权接口维护 | ◐ | 无 |
| sys_dept | 16 | ✅ | 10 | 9 | system/dept/index.vue、system/scimGroup | 增删改查/树形；删除有子部门/用户/角色关联阻断 | ✅ | ①repository 未接动态排序（树形列表影响小，低）②前端无批量（树形可接受） |
| sys_post | 12 | ✅ | 7 | 5 | system/post/index.vue | 增删改查/批量删/导出 | ✅ | 无表头排序（增强 1，数据量小） |
| sys_role | 17 | ✅ | 17 | 16 | system/role(/index,authUser) | 增删改查/批量删/导出/菜单授权/数据权限/状态 | ✅ | 无表头排序（增强 1） |
| sys_role_dept | 2 | — | 17(随 role) | 16 | system/role | 数据权限维护 | ◐ | 无 |
| sys_role_menu | 2 | — | 17(随 role) | 16 | system/role、system/tenant | 角色授权；删角色/菜单时级联清理 | ◐ | 无 |
| sys_menu | 22 | — | 13 | 13 | system/menu/index.vue、system/role | 增删改查/树形；删菜单级联清 role_menu | ✅ | 无动态排序（树形可接受） |
| sys_scim_group | 9 | ✅ | 6 | 4 | system/scimGroup/index.vue | 管理员列表/删除/同步（SCIM 协议侧另见 scim_router） | ✅ | ①无批量删除（B 项，低）②无动态排序（低） |
| sys_scim_group_binding | 4 | — | 6(随 scim) | 4 | 同上 | 删组级联清理 | ◐ | 无 |
| sys_scim_group_member | 3 | — | 6(随 scim) | 4 | 同上 | 删组级联清理 | ◐ | 无 |

### 域 2：租户（5 张）

| 表 | 列数 | tenant | 路由 | API | 前端页面 | 操作清单 | 完整性 | 问题 |
|---|---|---|---|---|---|---|---|---|
| sys_tenant | 18 | ✅ | 22 | 22 | system/tenant(/index,nav)、domain panel | 增改/启停/删除(回收站)/恢复/套餐设置/同步运行时键 | ✅ | ①删除未软删 sys_tenant_domain/sys_tenant_menu（问题 3）②无动态排序（低）③无批量（高危操作可接受） |
| sys_tenant_domain | 15 | ✅ | 22(随 tenant) | 22 | system/tenant/domain | 域名增删改查/校验 | ◐ | 租户删除时域名行残留（问题 3） |
| sys_tenant_menu | 12 | ✅ | 22(随 tenant) | 22 | system/tenant | 套餐菜单授权；套餐变更收敛角色菜单 | ◐ | 租户删除时残留（低，随租户失效） |
| sys_tenant_package | 12 | — | 22(随 tenant) | 22 | system/tenant | 套餐选项/特性 | ◐ | 无 |
| sys_tenant_migration_map | 5 | — | 22(随 tenant) | 22 | system/tenant | 迁移映射，内部用 | ◐ | 无 |

### 域 3：监控 / 日志 / 任务（8 张）

| 表 | 列数 | tenant | 路由 | API | 前端页面 | 操作清单 | 完整性 | 问题 |
|---|---|---|---|---|---|---|---|---|
| sys_oper_log | 21 | ✅ | 8 | 5 | monitor/operlog/index.vue、dashboard widgets | 查询/详情/批量删/导出/清空 | ✅ | 无（排序+导出+批量全齐，标杆页） |
| sys_logininfor | 11 | ✅ | 6 | 4 | monitor/logininfor(/index,MyLoginPanel) | 查询/批量删/解锁/导出/排序（标杆页） | ✅ | 无 |
| sys_job | 15 | ✅ | 12 | 10 | monitor/job(/index,detail) | 增删改查/批量删/启停/执行一次/导出 | ✅ | 无表头排序（增强 1） |
| sys_job_log | 9 | ✅ | 12 | 10 | monitor/job/log.vue | 查询/批量删/清空/导出 | ✅ | 无表头排序（增强 1，日志大表） |
| sys_frontend_error | 15 | ✅ | 5 | 5 | monitor/frontendError(/index,detail) | 查询/详情/批量删 | ✅ | ①无导出（增强 2）②无表头排序 ③name/device_type 无索引（低） |
| sys_backup_log | 10 | ✅ | 7 | 8 | system/backup/index.vue、system/tenant | 备份/恢复/删除/导出/下载 | ✅ | 无导出为 Excel（有下载备份文件，属等价能力，不登记） |
| sys_task | 13 | ✅ | 5 | 6 | system/task/index.vue | 查询/删除/重试? | ✅ | ①无导出（增强 2）②task_type 无索引（低）③无动态排序（已接 sort::? 否——repository/sys_task.rs 在 24 清单内 ✅；前端未透传） |
| sys_pat | 13 | ✅ | 4 | 2 | system/user/profile/patToken.vue、monitor/pat | 创建/吊销/列表 | ✅ | **verify_token 不校验属主用户存活（问题 1）**；无批量吊销（低） |

### 域 4：消息 / 通知 / WebHook（7 张）

| 表 | 列数 | tenant | 路由 | API | 前端页面 | 操作清单 | 完整性 | 问题 |
|---|---|---|---|---|---|---|---|---|
| sys_msg_channel | 13 | ✅ | 16 | 15 | system/message/channel/index.vue | 增删改查/测试/启停/批量删 | ✅ | 删除不级联清发送日志（设计可接受，日志存 channel_code） |
| sys_msg_template | 14 | ✅ | 16 | 15 | system/message/template/index.vue | 增删改查/批量删/预览? | ✅ | 无 |
| sys_msg_send_log | 14 | ✅ | 16 | 15 | system/message/log/index.vue | 查询/重发/批量删/详情 | ✅ | ①无导出（增强 2，大表）②无表头排序（后端已支持，前端未透传，增强 1） |
| sys_notice | 11 | ✅ | 10 | 10 | system/notice/index.vue、ReadUsers | 增删改查/批量删/已读明细/顶部公告 | ✅ | ①无导出（增强 2）②notice_type/status 无索引（低）③无表头排序 |
| sys_notice_read | 5 | ✅ | 10(随 notice) | 10 | system/notice/ReadUsers.vue | 经 notice 接口间接操作；删通知级联清理 | ◐ | 无 |
| sys_web_hook | 15 | ✅ | 17 | 17 | system/webHook/index.vue | 增删改查/测试/启停/批量删/导出 | ✅ | 删除时日志清理吞错无事务（问题 4） |
| sys_web_hook_log | 13 | ✅ | 17(随 hook) | 17 | system/webHook/log/index.vue | 查询/详情/批量删/重试 | ◐ | ①无导出（增强 2）②status/event_type 无索引（问题 6）③无表头排序 |

### 域 5：字典 / 配置 / 限流（4 张）

| 表 | 列数 | tenant | 路由 | API | 前端页面 | 操作清单 | 完整性 | 问题 |
|---|---|---|---|---|---|---|---|---|
| sys_config | 14 | ✅ | 10 | 9 | system/config/index.vue | 增删改查/批量删/导出 | ✅ | 无 |
| sys_dict_type | 11 | ✅ | 15 | 13 | system/dict(/index,data,detail) | 增删改查/批量删/导出/刷新缓存 | ✅ | 无 |
| sys_dict_data | 17 | ✅ | 15 | 13 | system/dict/data.vue | 增删改查/批量删/导出 | ✅ | 无表头排序（数据量中等，增强 1 低优） |
| sys_rate_limit | 10 | — | 5 | 5 | system/rateLimit/index.vue | 增删改查/批量删/导出/启停 | ✅ | 无 |

### 域 6：OAuth / SSO（4 张）

| 表 | 列数 | tenant | 路由 | API | 前端页面 | 操作清单 | 完整性 | 问题 |
|---|---|---|---|---|---|---|---|---|
| sys_oauth_client | 24 | ✅ | 15(随 sso) | 17 | system/oauth/client/index.vue | 增删改查/批量删/启停/secret 重置（删客户端级联清 consent） | ✅ | 无 |
| sys_oauth_provider | 18 | ✅ | 15 | 17 | system/oauth/provider/index.vue | 增删改查/批量删/启停 | ✅ | 删除未清理 sys_oauth_user 绑定（问题 5） |
| sys_oauth_user | 14 | ✅ | 15(随 sso) | 17 | login、oauth 相关 | 绑定/解绑（登录流程内） | ◐ | provider 删除后孤儿绑定（问题 5）；用户删除后残留（问题 1） |
| sys_oauth_consent | 10 | ✅ | 15(随 sso) | 17 | 授权页（SSO 流程） | 授权/撤销（流程内）；删 client 级联清理 | ◐ | 无 |

### 域 7：报表（2 张）

| 表 | 列数 | tenant | 路由 | API | 前端页面 | 操作清单 | 完整性 | 问题 |
|---|---|---|---|---|---|---|---|---|
| sys_report | 12 | ✅ | 12 | 15 | system/report(/index,sub) | 增删改查/启停/批量删/执行? | ✅ | ①删除 sub 循环软删无事务（问题 7）②无导出（增强 2） |
| sys_report_sub | 17 | ✅ | 12(随 report) | 15 | system/report/sub/index.vue | 增删改查/批量删/启停 | ◐ | 同上；无表头排序（后端已接 sort，前端未透传） |

### 域 8：流程（3 张）

| 表 | 列数 | tenant | 路由 | API | 前端页面 | 操作清单 | 完整性 | 问题 |
|---|---|---|---|---|---|---|---|---|
| flow_demo_doc | 19 | ✅ | 12 | 11 | system/flow/index.vue、FlowTodoWidget | 提交/审批/撤回/详情/列表 | ✅ | ①缺 tenant_id 索引（问题 6）②无动态排序接入（增强 1 低优） |
| sys_flow_task | 21 | ✅ | 12(随 flow) | 11 | system/flow、FlowTodoWidget | 审批待办/已办（assignee/status 索引齐全） | ◐ | 无 |
| sys_flow_log | 17 | ✅ | 12(随 flow) | 11 | system/flow | 流转记录（biz/operator 索引齐全） | ◐ | 无 |

### 域 9：工具 / 内部表（5 张）

| 表 | 列数 | tenant | 路由 | API | 前端页面 | 操作清单 | 完整性 | 问题 |
|---|---|---|---|---|---|---|---|---|
| gen_table | 21 | — | /tool/gen/*（历史定性） | 有 | tool/gen(/index,editTable,importTable) | 代码生成全流程（含排序透传，标杆） | ✅ | 无 |
| gen_table_column | 22 | — | 同上 | 同上 | 同上 | 同上 | ◐ | 无 |
| seaql_migrations | 2 | — | 0 | 0 | — | 迁移内部表 | ○ | 无 |
| sys_shared_kv | 3 | — | 0 | 0 | — | 分布式 KV（内部，带 expire_at 索引） | ○ | 无 |
| sys_shared_lock | 3 | — | 0 | 0 | — | 分布式锁（内部） | ○ | 无 |

---

## 三、问题清单汇总

### 严重（S）

**S1. 删除用户后其 PAT 仍可用：verify_token 不校验属主用户存活，delete_user 也不吊销 PAT**
- 证据：`stepby-axum/src/service/sys_pat_service.rs:294-314`（verify_token 仅校验 hash→status→过期，不查 user del_flag）；`stepby-axum/src/service/sys_user_service.rs:1793-1802`（delete_user 事务内清理清单为 user_role/user_post/user_dept/notice_read，无 sys_pat）；`stepby-axum/src/middleware/auth.rs:170-215`（PAT 合成 Claims 直接以 v.user_id 为身份）。
- 影响：被删用户的有效 PAT（可设永不过期，见 sys_pat_service 过期解析"Some(0)→永不过期"）在删除后仍能通过鉴权；受权限中间件保护的路由因角色被清而拒绝，但仅要求登录态的接口仍可访问，且身份归属一个"不存在"的用户（审计日志 oper_name 失真）。
- 建议：verify_token 联查用户 del_flag/status；delete_user 事务内将属主 PAT 置 status='1'（或复用 user_erasure_service.rs:362 的 update_many 思路）。

### 建议（P1）

**P1-1. 用户软删遗留 sys_user_credential（含 passwd 哈希）/sys_user_pref/sys_oauth_user**
- 证据：`service/sys_user_service.rs:1793-1802` 清理清单无上述三表；credential 实体 `src/entity/sys_user_credential.rs`。
- 建议：删除用户时同步清理或匿名化（credential 表与 sys_user 同生命周期）。

**P1-2. 租户删除（回收站）未级联软删 sys_tenant_domain / sys_tenant_menu**
- 证据：`service/sys_tenant_service.rs:1683-1760`（remove 仅处理 tenant/dept/role/会话/运行时键）。
- 影响：域名行残留，域名→租户解析链路可能命中已删租户（tenant_host 中间件链路）；恢复语义也不对称。
- 建议：remove 内同事务软删两表，restore 对称恢复。

**P1-3. OAuth Provider 删除遗留 sys_oauth_user 孤儿绑定**
- 证据：`service/sys_oauth_service.rs:558-575`（delete_providers 仅 provider_repo.delete_by_ids；对比 client 删除在 `service/sso_service.rs:2299-2332` 级联清 consent）。
- 影响：用户侧"已绑定第三方身份"标记（sys_user_service.rs:793-805 按 sys_oauth_user 判断）在 provider 删除后失真；重新创建同 provider_code 后旧绑定可能复活。
- 建议：delete_providers 事务内按 provider_code 清理 sys_oauth_user。

**P1-4. WebHook 删除：日志清理逐条执行、`let _` 吞错、无事务**
- 证据：`service/sys_web_hook_service.rs:638-641`（`for id in &ids { let _ = self.log_repo.delete_by_hook_id(*id).await; }` 后才 soft_delete_by_ids）。
- 影响：部分日志删除失败被静默忽略，hook 已删而日志残留或半删状态不可知。
- 建议：并入事务，失败上抛。

**P1-5. 报表删除：sub 逐条循环软删、无事务**
- 证据：`service/sys_report_service.rs:587-595`（`for rid in &report_ids { self.sub_repo.soft_delete_by_report_id(...) }`）。
- 影响：中途失败导致主报表未删而部分 sub 已删（或反之），状态不一致；与同项目 role/notice 的原子事务模式（R8-API-008）不一致。
- 建议：参照 `service/sys_role_service.rs:829` delete_roles 的单事务批量模式。

**P1-6. 索引缺口：flow_demo_doc 缺 tenant_id；sys_web_hook_log 缺 status/event_type**
- 证据：PRAGMA index_list（flow_demo_doc 仅 idx_flow_doc_applicant(applicant_id,status)）；`repository/flow_demo_doc.rs:72,137`（恒定 tenant_id 过滤）；`repository/sys_web_hook_log.rs`（Status/EventType 过滤列）+ PRAGMA（仅 create_time/hook_id 索引）。
- 建议：迁移中补 `idx_flow_demo_doc_tenant(tenant_id)`、`idx_web_hook_log_status(status)`（event_type 可观察区分度后决定）。

### 增强（P2）

**P2-1. 大数据量列表页前端表头排序未开启**（后端 24 表已支持，前端仅 4 页透传）
- 需开启 sortable + 透传 orderByColumn/isAsc 的优先页面：`views/monitor/job/log.vue`、`views/system/message/log/index.vue`、`views/system/webHook/log/index.vue`、`views/monitor/frontendError/index.vue`、`views/system/user/index.vue`、`views/system/role/index.vue`、`views/system/dict/data.vue`、`views/system/task/index.vue`、`views/system/report/sub/index.vue`。
- 模式参照：`views/monitor/logininfor/index.vue:229-298`（queryParams.orderByColumn + sort-change 回调）。
- 另：未接后端统一层的 15 张表（见专项 A 清单）建议按 `common/sort.rs` 注释的三步接入模式补齐（优先 sys_dept/sys_menu/sys_tenant_domain）。

**P2-2. 大数据量页面缺 Excel 导出**：system/message/log（sys_msg_send_log）、system/webHook/log、monitor/frontendError、system/notice、system/task、system/report(/sub)、system/scimGroup。后端可参照 EXPORT_MAX_ROWS 模式（`service/sys_post_service.rs:356` export_posts 注释）。

**P2-3. 批量能力补齐**：system/scimGroup 增加批量删除（当前仅单条，`views/system/scimGroup/index.vue:273`）；patToken 可增加批量吊销（`views/system/user/profile/patToken.vue:268`，低优先）。

**P2-4.（低）次级索引**：sys_notice(notice_type/status)、sys_task(task_type)、sys_frontend_error(name/device_type)、sys_user(status)——均为中小表，先观察慢查询再补。

**P2-5.（低）sys_msg_channel 删除保留发送日志**——审计友好，建议在前端 channel 详情页保留 code 快照提示即可，不改后端。

---

## 四、结论

- 54 张表全部完成逐表取证；全链路闭环 ✅ 44 张、间接覆盖 ◐ 6 张、内部表 ○ 4 张（gen_table×2 归入 /tool/gen 历史定性后实为闭环）。
- 无"有路由无前端"或"有前端无路由"的孤岛（与基线一致）。
- 本轮新增定性：严重 1 条（S1 PAT）、建议 6 条、增强 5 条；级联删除整体质量高（8/14 主表有完整事务级联或阻断校验），短板集中在 user/tenant/provider 删除的跨表清理。

---

## 五、2026-10-04 补录：6 张新域表逐表记录（10-03 审计后新增/漏覆盖）

> 取证方式同正文（entity/migration/repository/service/handler/router/api/views 回源码真值）。
> 6 张表均为 2026-10-03 前后落地的开放/安全/增强域，10-03 审计快照未覆盖，现补齐。

### 5.1 sys_alert_rule（告警规则）——✅ 闭环

- **表结构**：id 主键；metric/comparator/threshold/silent_minutes/notify_channel_id/notify_template_id/enabled/last_fired_at；无 tenant_id（平台运维面）。m20261003_000003 三方言建表，**除主键外无二级索引**（→ 已修，见 §5.7）。
- **Repository**：find_by_id / find_enabled（评估轮询）/ find_page_filtered（动态排序✅）/ **claim_fire**（条件 UPDATE 抢占触发权，多实例不重复发送）/ insert / update / delete_by_ids；**未接入租户过滤**（无租户列，路由层 platform_only_guard 整组 403）。
- **Service**：VALID_METRICS 7 指标白名单 / VALID_COMPARATORS；评估引擎 evaluate_all 逐规则容错；消息中心真实联动（notify → resolve_recipient → SysMsgService::send）；调度挂载 alertEvalTask 每分钟（scheduler/mod.rs）。
- **前端**：monitor/alert/index.vue 全功能页（增删改/批量/导出/启停/手动评估 + sortable 4 列 + defaultSort）；i18n 齐备。
- **问题**：①~~无二级索引~~（已修 idx_alert_rule_enabled）②导出曾复用 list 分页（外部直调不传 pageSize 只导 10 行——已修 EXPORT_MAX_ROWS 口径）③评估失败 reason 粒度粗（登记）。

### 5.2 sys_audit_change（变更留痕）——✅ 闭环

- **表结构**：id 主键；tenant_id/table_name/row_pk/action/changed_fields/before_data/after_data/operator_id/operator_name/operated_at；索引 row(table,pk)/time/tenant 三索引齐备。
- **Repository**：insert_conn（**事务内写入**，审计失败令业务回滚）/ find_page_filtered（动态排序✅）/ find_all_filtered（EXPORT_MAX_ROWS）。
- **Service**：record_change 敏感列脱敏（password/pwd/secret/token 打码）+ 字段级 diff；写入方实测 10 处：user 增改删 / role 增改删 / config 改 / web_hook 增改删。
- **前端**：system/auditChange/index.vue 只读页（行展开 before/after 双栏 diff + 排序透传 + CSV 导出 BOM/转义齐备）；无删除（审计不可变，设计正确）。
- **问题**：①**审计覆盖面缺口**——dept/post/dict/menu/job/notice/tenant 及 report_board 自身未接入 record_change（登记：覆盖面按域渐进接入）②getAuditChange 详情 API 前端零消费（行展开替代，冗余 API 登记保留——防御价值）。

### 5.3 sys_report_board（大屏报表配置）——✅ 闭环

- **表结构**：id 主键；tenant_id/user_id/name/config(JSON 文本)/enabled；UNIQUE(user_id,name) + idx_user。
- **Repository**：全方法按 user_id 属主收敛（v1 本人看板语义）；固定排序 update_time DESC（v1 设计，无分页需求）。
- **Service**：config 强类型校验 + **sourceKey 白名单**（杜绝任意 URL/SQL 注入，测试覆盖注入样例）+ 同名预检（DB UNIQUE 兜底）；6 个数据源复用既有聚合（租户收敛）；Redis 故障降级 0。
- **前端**：tool/reportBoard/index.vue 看板编辑器（新建/删除/卡片编辑/保存/7d/30d 切换）；i18n 齐备。
- **问题**：①增删改未接 record_change 审计（与 §5.2 覆盖缺口同因，登记）②tenant_id 列创建后不使用（属主模型下冗余；未来租户共享看板需重设计，登记）。

### 5.4 sys_role_field_perm（角色字段权限）——✅ 闭环

- **表结构**：id 主键；role_id/table_key/field_key；UNIQUE(role_id,table_key,field_key) + idx_role；三层开关注释。
- **Repository**：find_by_role_and_table（矩阵回显）/ hidden_fields_by_roles（**多角色并集去重**）/ replace_role_fields（**事务内 DELETE+INSERT 全量覆盖**，三方言冲突忽略）。
- **Service**：三层开关判定链（平台开关 fail-safe → 套餐能力位 fail-closed → 角色并集，超管豁免）；矩阵读写顺序契约 403 先于 404；ensure_role_tenant_allowed 防跨租户 role_id 枚举（404 语义）；白名单 FIELD_PERM_TABLES 首期仅 sys_user 的 phonenumber/email。
- **前端**：角色行"字段权限"按钮 → 矩阵对话框；用户列表经 field-hidden 动态隐藏列；i18n 齐备。
- **问题**：①**角色删除无级联清理**（孤儿行，违背 sys_role_menu 清理纪律——**已修**：delete_role/delete_roles 事务内 delete_by_role_ids_conn）②白名单扩展需改代码（首期设计如此）③get_field_hidden 对白名单外 400 vs 服务层空集合口径不一（无实害，登记）。

### 5.5 sys_token_revocation（token 吊销）——○ 内部表（设计如此）

- **表结构**：**token_hash VARCHAR(128) 主键**（非自增）/ expire_at BIGINT / source；idx_expire_at。
- **消费方**：无独立 repository/handler/router/前端——shared_store 双档直写（local 直 SQL；redis SETEX + DB 双写 + 启动回填），S1 安全态权威层。
- **问题**：①**无过期行清理任务**——表无限累积（**已修**：tokenRevocationCleanup 每日 04:30 内置任务，DELETE WHERE expire_at <= now）②source 列无统计消费（轻微，登记）。

### 5.6 sys_webhook_event（webhook 事件目录）——✅ 闭环（只读目录）

- **表结构**：id 主键；event_key（UNIQUE）/name/description/payload_example/enabled；16 种子事件幂等 INSERT。
- **Repository**：仅 find_page_filtered（动态排序✅）+ find_by_event_key——**只读确认**（无 insert/update/delete）。
- **Service**：list_events / test_send（样例构造真实投递 + HMAC + log source='test'）/ validate_subscribed_events（订阅合法性闸门，存量豁免集方案 C）/ emit_event 派发（租户口径 P0 修复；生产方实测 auth/user/role/notice/tenant 五域）。
- **前端**：目录只读对话框（分页）+ 订阅下拉全量驱动 + 按目录测试；i18n 齐备。
- **问题**：①**enabled 无切换入口**（字段沦为死配置——**已修**：m20261004_000002 菜单 3564 `system:webhook:event:edit` + PUT /system/webhook/event/{id}/enabled + 目录对话框 switch；语义边界 = 停用拒绝新订阅与测试发送，存量 hook 派发不中断）②目录对话框未透传排序（后端白名单闲置，登记）③订阅下拉 pageSize=500 全量本地过滤（16 事件无实害，登记）。

### 5.7 补录问题修复回执（2026-10-04 本轮全部落地）

| # | 问题 | 修复落点 | 验证 |
|---|---|---|---|
| R-1 | sys_token_revocation 过期行无限累积 | `shared_store::cleanup_expired_token_revocations` + scheduler 内置任务 `tokenRevocationCleanup`（cron `0 30 4 * * *`，错峰日志清理） | cargo check / cargo test |
| R-2 | sys_role_field_perm 角色删除孤儿行 | `SysRoleFieldPermRepository::delete_by_role_ids_conn`（事务变体）+ delete_role/delete_roles 两处事务内级联 | cargo test（含既有角色删除测试回归） |
| R-3 | sys_alert_rule 无 enabled 索引 | 迁移 `m20261004_000001_alert_rule_index` + initialize ensure_perf_indexes 兜底 | 启动日志 + cargo test |
| R-4 | sys_alert_rule 导出分页截断 | repo `find_all_filtered` + service `export_rules`（EXPORT_MAX_ROWS）+ handler export 改调 | cargo check |
| R-5 | sys_webhook_event.enabled 死配置 | 迁移 `m20261004_000002_webhook_event_edit`（菜单 3564）+ PUT /enabled 端点 + PERM_ROUTE_TABLE + 订阅/测试发送 enabled 闸门 + 前端目录 switch | e2e feature 82 回归 |

---

## 六、批七十六：L4「后端端点无前端调用方」逐条定性（37 → 34）

L4 是信息级判据（不进 `--gate` 硬失败），但每条必须有**可查证的定性**——"没有调用方"这类
表面结论会长期掩盖两种完全不同的事实：**产品链路断头**（能力存在、入口缺失）与
**扫描器看不见真实调用方**（工具面局限）。本轮 37 条分四类处置，其中 3 条转为前端在用
（基线 apis 341 → 344 正是这三只新 api 函数）。

### 6.1 本轮闭环（3 条，已从 `router/mod.rs` 清单 ③ 出清单）

| # | 端点 | 取证到的缺陷形态 | 落点 | 回归锁 |
|---|---|---|---|---|
| L4-1 | `POST /system/flow/task/{taskId}/countersign-del` | 流程设计器的动作白名单把 `countersign_del` 开放给节点（`FULL_ACTIONS` 三值之一），审批页却只有「加签」按钮——管理员能授权、审批人无法行使 | `api/flow.ts countersignDelFlowTask` + 审批页会签族节点行「减签」按钮 + 双语词条 + 补全时间线 `flow.action.countersign_add/countersign_del/delegate`（此前动态拼键渲染成裸键文本） | `src/views/system/flow/countersign.link.test.ts`（10 判据，2 处变异证伪）；e2e 功能 75 C5–C13（含"单审行无入口"对照组与"减签等效门槛减一"推进断言） |
| L4-2 | `POST /report/dataset/{datasetId}/sql` | `DatasetVo` 恒不含 SQL 明文（权限分层设计），编辑对话框却读 `d?.sqlTemplate` → 永远为空：改个名称/备注也被迫重敲整段 SQL，否则被必填校验拦死 | `api/report.ts getDatasetSql` + `openEdit` 明文回填（取不到时显式提示，不静默留空） | `src/views/report/dataset/sqlBackfill.test.ts`（4 判据，含把坏形态钉成永久负例） |
| L4-3 | `POST /system/msg/log/markPending/{logIds}` | 除无入口外还有两个真实缺陷：①旧实现无条件把选中行置为待重试 `'2'`，混选中的**已成功行**会被调度器重新投递（对已送达收件人重复发短信/邮件）；②不重置 `retry_count`，而失败终态行必然 `retry_count >= max`，`find_pending_retry` 只取 `retry_count < max` 的行——只改 status 等于把死信换成死循环 | 仓储层加 `status='1'` 过滤 + `retry_count` 归零；发送记录页多选工具条「标记待重试」（与单条重试同权限键 `system:msg:log:retry`） | `src/views/system/message/log/markPending.link.test.ts`（6 判据，UI 文案承诺与后端过滤条件同源钉住）；`cargo test`：新增 `test_msg_mark_pending_requeues_failed_log`（死网关真实耗尽 → 交回 → 批次真的消费）+ 改写 `test_msg_send_log_lifecycle` 步骤 5/6 为可证伪对照 |

### 6.2 协议与静态面（26 条，调用方不是本 SPA，不算产品缺陷）

`GET /.well-known/openid-configuration`、`/sso/{authorize,jwks,logout,token,introspect,revoke,userinfo,client-logo/*}`、
`/oauth2/callback`、`POST /sso/*` 与 `/scim/v2/{users,groups}/*` 全部是**给外部 IdP/SP 与目录同步客户端**
调用的标准协议端点；`/swagger-ui*`、`/api-docs/openapi.json` 是文档与契约生成面；`/uploads/*` 由
`ServeDir` 静态承载。这些路径出现在前端源码里反而是错的。

### 6.3 维持"编排预留"定性（清单 ③ 剩余 3 条，注册处注释已同步复核理由）

| 端点 | 维持理由（取证） |
|---|---|
| `POST /system/msg/send` | UI 走模板发送面（选模板 → 选渠道 → 填参），直接发送留给脚本 / PAT 编排 |
| `POST /system/msg/log/retryPending/{batch}` | 调度器每轮已自动执行**同一** `service.retry_pending`（`scheduler/mod.rs` 的 `MESSAGE_RETRY_BATCH`），HTTP 形态只是人工提前触发；UI 没有"批次"概念可选，做成按钮与自动链路重复 |
| `POST /system/uploadConfig/switchBackend` | 存储后端切换是运维编排动作；配置写入面（读写 OSS 配置 + 连通性测试）已在 uploadConfig 页覆盖 |

### 6.4 扫描器看不见真实调用方（工具面局限，登记；L4 数字含这几条假阳性，不得据此判"无人使用"）

| 端点 | 真实调用方（取证行号） | 为什么看不见 |
|---|---|---|
| `GET /common/download/resource` | `stepby-vue/src/plugins/download.ts:68` | 形态为 `const url = baseURL + '/common/download/resource?...'` 后把**变量**传入 axios 配置对象；`url:` 值不是字面量，`exprToPath` 只在 api 面重拼串 |
| `POST /common/upload` | `components/Editor/index.vue:46`、`components/FileUpload/index.vue:5`、`components/ImageUpload/index.vue:6` | 请求由 `el-upload` 内部发起，URL 是组件 prop 拼接（`VITE_APP_BASE_API + '/common/upload'`），仓库里没有 `request()/axios()` 调用点 |
| `POST /system/flow/export` | `views/system/flow/index.vue:462`（`download('/system/flow/export', {...}, filename)`） | `CALL_STYLE_RE` 只认 `axios.<verb>(` / `fetch(` / `new WebSocket(`；`download(` 族仅作为"该文件确实出网"的证据参与判定，不抽取其首参 URL |

口径处置：这三条**保留在 L4 输出**（改判据去迎合具体页面会让扫描器越来越不可信），但在此登记
"已取证有调用方"，与 6.1 的"确实无入口"区分开；后续若要把它们从噪声里摘出，正确做法是给
`extractRequests` 增加 `download(...)` 与 `el-upload :action` 两种形态的**通用**识别（并同步
`--selftest` 双向判据），而不是加白名单。
