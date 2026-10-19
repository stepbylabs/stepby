# 审计 1b：前端页面 → 数据库实体表 全链路逐页审计

- 日期：2026-10-03
- 范围：`stepby-vue/src/views/**`（130 个 .vue 文件，含子组件），前端→API→handler→service→entity 全链路
- 方法：全量批量要素提取（API import / v-hasPermi / @click / confirm / loading / sortable / date-picker）+ 代表页细读 + 前后端三向对账（前端 URL 全集 ↔ 后端 router 全集 ↔ PERM_ROUTE_TABLE/菜单种子）
- 前端根：`D:\Projects\stepby\stepby-vue`；后端根：`D:\Projects\stepby\stepby-axum`
- 说明：以下 `views/...` 均相对 `stepby-vue/src/views/`；`handler/...` 均相对 `stepby-axum/src/handler/`；表名均相对 `stepby-axum/src/entity/`

## 0. 全局对账结论（先读）

### 0.1 API 对账：无断链

前端 `src/api/**` 提取出的全部 250+ URL 与后端 `src/router/*.rs` 全量路由对账，**未发现孤儿请求**。早期疑似断链均系提取正则漏掉多行 `.route(...)` 注册，已逐一复核排除：

- `PUT /system/dept/updateSort`、`PUT /system/menu/updateSort`：`router/sys_dept_router.rs:38`、`router/sys_menu_router.rs:24`
- `GET /monitor/operlog/alarm-status`、`/compliance-report`：`router/sys_oper_log_router.rs:23-28`
- `/system/oauth/provider/*` 全套：`router/sys_oauth_router.rs:49+`
- `/system/ipLocation/reloadXdb`：`router/ip_location_router.rs`、`handler/ip_location_handler.rs:293`

孤儿按钮：0。所有模板 `@click` 函数均有实现（抽查 + 全量函数名比对）。

### 0.2 权限对账：无孤儿 perms；10 个前端标识后端路由表不消费

- 前端 `v-hasPermi` 标识 135 个（全量提取自 views）。
- 菜单种子（`migration/src/migrations/*` + `initialize/mod.rs` menus 数组）perm 201 个；PERM_ROUTE_TABLE（`middleware/permission.rs`，权限单一数据源）171 个。
- **前端有、种子无：0**（此前初查的 38 个"孤儿"系三段式正则漏匹配四段 perms 如 `system:msg:channel:add`，修正后归零）。
- 前端有、PERM_ROUTE_TABLE 不消费的 10 个（语义不对齐，非断链）：
  1. `monitor:operlog:query`（views/monitor/operlog/index.vue）— 后端无路由要求此 perm（list 用 `monitor:operlog:list`），菜单可授但无实效。建议统一。
  2. `system:file:copy`、`system:file:download`（views/system/file/index.vue）— 按钮显示受控，但 `/common/download` 不在权限表仅登录即可（`middleware/permission.rs` 注释"不在此表"）。低风险提权不一致。
  3. `system:notice:center:markRead/markBatchRead/markAllRead/query`（views/system/notice-center/index.vue）— markRead 类路由设计为"仅需登录"（`middleware/permission.rs` 明确注释），前端用 perm 控显合理，但 `notice:center:query` 无实效路由。
  4. `tool:build:clear/copy/export`（views/tool/build/index.vue）— 纯前端功能无后端调用，仅 UI 控显，合理。

### 0.3 排序透传（关注点 A）：后端 20 个 service 已接线，前端仅 3 处透传 —— 缺口 17+

后端：`common/sort.rs` 统一层（白名单 + camel_to_snake + apply_order，含完整单测）已落地；实际消费 `order_by_column` 的 service/ handler 共 20 个文件：

```
sys_user / sys_role / sys_post / sys_config / sys_dict / sys_job / sys_logininfor /
sys_oper_log / sys_msg / sys_notice / sys_oauth / sys_report / sys_rate_limit /
sys_task / sys_web_hook / sys_backup / sys_frontend_error / gen_table
（handler: sys_oper_log_handler.rs、sys_web_hook_handler.rs）
```

前端透传 `orderByColumn/isAsc`（`sort-change + handleSortChange`）仅 4 个文件 3 个列表：

- views/monitor/operlog/index.vue:132,336
- views/monitor/logininfor/index.vue + MyLoginPanel.vue
- views/tool/gen/index.vue:99,240,344（样板实现：defaultSort 初始化 + reset 清除）

**缺口清单（后端已支持排序、前端无 sortable，全部登记增强点）**：user、role、post、config、dict/type、dict/data、job、notice、msg/channel、msg/template、msg/log、report、report/sub、rateLimit、task、webHook、webHook/log、backup、frontendError、oauth/client、oauth/provider、scimGroup、tenant、tenantDomain、tenantNav、pat、online、post。
数据量大且收益最高 TOP5：`monitor/operlog`（已做）之外的 **logininfor(已做)、operlog(已做) → 用户、操作日志类之外的重点是 sys_user（组织规模增长后）、sys_job_log（日志膨胀最快）、sys_msg_send_log、sys_web_hook_log、sys_frontend_error**。

### 0.4 时间范围筛选（关注点 B）

已有：user、role、post、config、dict/type、dict/data、job、jobLog、logininfor、operlog、frontendError、backup、task、gen、webHook(部分)。
缺失且业务上明显需要：`msg/log`（发送日志无时间筛选）、`webHook/log`（投递日志无时间筛选）、`pat`（PAT 列表）、`online`（会话，弱需求）、`file`（上传时间）、`notice`（发布时间）、`rateLimit`、`scimGroup`、`report/sub`（执行记录）、`flow` 四 tab（截止时间/办结时间筛选缺失，todo 有 dueAt 列但不可筛选）。

### 0.5 批量能力（关注点 C）

- `useCrudTable.handleDelete` 统一支持多选批量删除（`composables/useCrudTable.ts:311-320`，`targetIds`），18 个页面复用。
- 批量删除覆盖良好；**批量导出**仅 user（BatchActions 内）、role、post、config、dict、job、jobLog、logininfor、operlog、frontendError、webHook、webHook/log、rateLimit、dict/data、gen（batchGenCode）。
- 横向不一致：`system/webHook/index.vue:94` 导出按钮 perms 用 `system:webHook:query`（与后端 `("POST","/monitor/webHook/export","system:webHook:query")` 一致但语义应独立 export perm）；`system/tenant/index.vue:187` 租户包导出用 `system:backup:export`（跨模块借用，语义易混）。
- 批量启停：仅 oauth client/provider（toggle）、job（changeStatus）、webHook（status）、report(+sub)（changeStatus）；`system/dept`、`system/menu` 树页无多选（合理）。

### 0.6 详情页（关注点 D）

已有详情/查看：user（view.vue 抽屉 + 行点击）、dict/type（detail.vue + handleViewData）、notice（handleViewData + ReadUsers）、job（detail.vue + handleView）、operlog（detail.vue）、frontendError（detail.vue）、webHook/log（handleView）、flow（详情+时间线对话框）。
**只有编辑无详情**（登记建议）：role、config、post、tenant（有 edit/capabilities/domain 三入口，字段已全，弱需求）、rateLimit、msg/channel、msg/template、oauth/client（rotate secret 面板替代部分详情）、oauth/provider、scimGroup（openEdit）、tenantNav。

### 0.7 i18n（关注点 E）：抽查通过

模板标签文本内硬编码中文 0 处（登录/工作台/AI 面板/帮助/更新日志/隐私政策 6 个可疑页精确复查，命中的全部是 HTML 注释）。审计结论：views 层 i18n 健康。

### 0.8 a11y（关注点 F）：el-select aria-label 专项

views 下 `<el-select>` 共 **95 处**，紧邻带 `aria-label` 的 **0 处**（历史登记属实，规模 ~95，未在本轮展开修复）。已有 aria-label 的 32 个文件集中在 el-switch / el-button（如 views/system/user/index.vue:198 状态开关）。

### 0.9 基线质量

- 18 个页面接入 `useCrudTable`（统一 confirm/loading/catch/finally/导出防重，见 `composables/useCrudTable.ts:185-203,311-324`）。
- 未接入的列表页（task、rateLimit、msg/log、file、dept、menu、scimGroup、job/log、notice-center、backup、flow 等）逐一抽查：**删除均有确认、loading 均有 finally 收口、catch 均吞错防泄漏**（例：views/system/task/index.vue:243-287、views/system/rateLimit/index.vue:363-370、views/monitor/job/log.vue:244-261）。
- 列表空态：主流页面用 `EmptyState` 组件（带"清空筛选/新建"动作）；少数内部面板（ReadUsers、dict/detail、AlarmPanel、domain/index）为简单空文案，可接受。

---

## 1. 登录与会话（4 页）

| 页面 | 路由 | 功能 | 操作链 | 问题/增强 |
|---|---|---|---|---|
| views/login.vue | /login | 登录（账密+验证码+OAuth+WebAuthn） | 登录→`login`→POST /login→auth_handler::login→sys_user(校验)/sys_user_credential+sys_logininfor 写入；验证码→GET /captchaImage→auth_handler::captcha（sys_shared_kv 缓存）；OAuth→`listEnabledProviders` GET /oauth2/providers + `getAuthorizeUrl` GET /oauth2/authorize（sys_oauth_provider）；免密→`webauthnLoginStart/Finish` POST /login/webauthn/{start,finish}（sys_user_credential） | 增强：登录失败次数展示（已有 unlock 机制 sys_logininfor 联动）；遗漏：无 |
| views/register.vue | /register | 注册 | `register` POST /register→auth_handler（sys_user+credential+租户初始化）；`getCodeImg` 验证码 | 无 |
| views/lock.vue | /lock | 锁屏 | `unlockScreen` POST /unlockscreen→auth_handler::unlock_screen（校验密码，sys_logininfor） | 无 |
| views/oauthlogin.vue | /oauthlogin | OAuth 回跳绑定/登录中转 | `bindOauth` POST /oauth2/bind（sys_oauth_user） | 无 |

## 2. dashboard / workbench / index（11 文件）

| 页面 | 路由 | 功能 | 操作链 | 问题/增强 |
|---|---|---|---|---|
| views/dashboard/index.vue | /dashboard | 可编辑组件看板 | 聚合 GET /dashboard/stats、/dashboard/user-stats（common_handler，只读聚合 sys_user/sys_logininfor/sys_oper_log）；布局 `toggleVisible/cycleSpan`（useDashboardLayout，sys_user_pref 持久化）；重置有 ElMessageBox.confirm | 无 |
| widgets/*（8 个子组件） | — | 趋势/饼图/快捷入口/待办等 | FlowTodoWidget→GET /system/flow/pending-count；RecentOperLog→GET /monitor/operlog/list（sys_oper_log）；其余读 dashboard/stats | 子组件均为只读，无 |
| QuickEntryPanel/StatCards/WidgetCard | — | 子组件 | — | 无 |
| views/workbench/index.vue | /workbench | 个人工作台 | `listNoticeTop` GET /system/notice/listTop（sys_notice）；`listOnline` GET /monitor/my-session/list（本人会话）；`goTo/goToNotice` 路由跳转（notice.noticeId→notice-center） | 增强：我的待办数量徽标已读后不实时刷新（依赖路由重进）；遗漏：无 |
| views/index.vue | / | 重定向壳 | goTarget | 无 |

## 3. system/user（15 文件）→ sys_user 系

| 页面 | perms | 操作清单（控件→API→handler→表） | 问题/增强 | 遗漏 |
|---|---|---|---|---|
| system/user/index.vue (812L) | user:add/edit/remove/export/import/resetPwd | 部门树 TreePanel→`deptTreeSelect` GET /system/user/deptTree（sys_dept）；查询(用户名/手机/状态/时间/租户)→`listUser` GET /system/user/list（sys_user）；新增/编辑→UserFormDialog（addUser/updateUser POST/PUT /system/user，联写 sys_user_role/sys_user_dept/sys_user_post）；状态开关→`changeUserStatus` PUT /system/user/changeStatus；删除(单/批)→`delUser` DELETE /system/user/{id}（sys_user 逻辑删+关联清理）；导出→POST /system/user/export；导入→ExcelImportDialog POST /system/user/importData + importTemplate；重置密码→`resetUserPwd` PUT /system/user/resetPwd（sys_user_credential）；分配角色→跳 authRole；匿名化(GDPR)→`anonymizeUserPrecheck`/`anonymizeUser`（GET/POST /system/user/{userId}/anonymize*，脱敏 sys_user+清理 sys_oauth_user 等）；行点击→view.vue 详情抽屉；批量删除+导出浮动条 BatchActions | 增强点①：列表无 sortable（后端 sys_user_service 已支持 order_by_column）；增强点②：手机号列 v-desensitize 脱敏（好），但搜索仍可全量枚举手机号（信息泄露面，建议后端限频）；确认：admin 行保护（userId!==1）、EmptyState、SkeletonTable、aria-label | 无 |
| system/user/UserFormDialog.vue | — | addUser/updateUser；部门/岗位/角色多选联动；密码规则 usePasswordRule | 表单校验完整（必填/长度/密码策略）；无排序问题 | 无 |
| system/user/view.vue | — | `getUser` GET /system/user/{id} 详情抽屉（sys_user+role+post+dept 聚合） | 无 | 无 |
| system/user/authRole.vue | — | `getAuthRole` GET /system/user/authRole/{userId}、`updateAuthRole` PUT /system/user/authRole（sys_user_role） | 无 | 无 |
| profile/index.vue | — | `getUserProfile` GET /system/user/profile | 无 | 无 |
| profile/userInfo.vue | — | `updateUserProfile` PUT /system/user/profile | 无 | 无 |
| profile/resetPwd.vue | — | `updateUserPwd` PUT /system/user/profile/updatePwd（sys_user_credential） | 无 | 无 |
| profile/userAvatar.vue | — | `uploadAvatar` POST /system/user/profile/avatar（文件系统+sys_user.avatar） | 已有 aria-label×5 | 无 |
| profile/msgPref.vue | — | `getMessagePref/updateMessagePref` GET/PUT /system/profile/pref（sys_user_pref，sys_user_pref_handler） | 无 | 无 |
| profile/totp.vue | — | setup/verify/status/disable→POST/GET /system/user/totp/*（totp_handler，sys_user_pref 存密钥） | 无 | 无 |
| profile/passkeys.vue | — | registerStart/Finish、listCredentials、deleteCredential→/system/user/webauthn/*（webauthn_handler，sys_user_credential） | 删除有 confirm | 无 |
| profile/patToken.vue | — | listMyTokens/createToken/revokeMyToken→/system/user/profile/tokens*（sys_pat，sys_pat_handler）；getScopeOptions | 撤销有 confirm（patToken.vue:269-274） | 无 |
| profile/oauth.vue | — | listMyBindings/unbindOauth→GET /oauth2/my-bindings、DELETE /oauth2/unbind（sys_oauth_user）；handleBind→getAuthorizeUrl | 解绑有 confirm | 无 |
| profile/ssoGrants.vue | — | listSsoGrants/revokeSsoGrant→GET /system/user/profile/sso-grants、DELETE .../{clientId}（sys_oauth_consent，sso_handler） | 撤销有 confirm（ssoGrants.vue:72-79） | 无 |

## 4. system/role · post · dept · menu（6 页）

| 页面 | perms | 操作清单 | 问题/增强 | 遗漏 |
|---|---|---|---|---|
| system/role/index.vue | role:add/edit/remove/export | CRUD→listRole/addRole/updateRole/delRole→/system/role*（sys_role+sys_role_menu+sys_role_dept）；状态开关 changeRoleStatus→PUT /system/role/changeStatus；数据权限 handleDataScope→PUT /system/role/dataScope（sys_role_dept）；分配用户 handleAuthUser→authUser.vue；menuTree→GET /system/menu/roleMenuTreeselect；导出；批量删除 | 增强点：无 sortable（sys_role_service 已支持）；无详情查看（D）；内置角色 roleId=1 保护到位 | 无 |
| system/role/authUser.vue | role:edit | allocatedUserList→GET /system/role/authUser/allocatedList；cancel/cancelAll→DELETE POST（sys_user_role） | 有 confirm×2 | 无 |
| system/role/selectUser.vue | — | unallocatedUserList、authUserSelectAll→/system/role/authUser/*（sys_user_role） | 无 | 无 |
| system/post/index.vue | post:add/edit/remove/export | useCrudTable CRUD→/system/post*（sys_post）；批量删除；导出 | 增强：无 sortable（sys_post_service 已支持）；无详情 | 无 |
| system/dept/index.vue | dept:add/edit/remove | 树表 CRUD→listDept/addDept/updateDept/delDept→/system/dept*（sys_dept）；拖拽排序 updateDeptSort→PUT /system/dept/updateSort；删除有 confirm（dept/index.vue:352-354）；排除节点 listDeptExcludeChild | 增强：树页无拖拽回退/重置按钮提示；无详情 | 无 |
| system/menu/index.vue | menu:add/edit/remove | 树表 CRUD→/system/menu*（sys_menu）；updateMenuSort→PUT /system/menu/updateSort；treeselect 缓存（MENU_TREE_CACHE_KEY） | 增强：无详情（菜单字段多，建议加查看抽屉）；同上拖拽 | 无 |

## 5. system/tenant · oauth · scim（10 文件）→ sys_tenant 系 / sys_oauth_* / sys_scim_*

| 页面 | perms | 操作清单 | 问题/增强 | 遗漏 |
|---|---|---|---|---|
| system/tenant/index.vue | tenant:add/edit/remove + backup:export + tenant:domain:list | 列表（在册/回收站 delFlag 单选）→listTenant（sys_tenant+package 聚合）；新增/编辑 openAdd/openEdit→POST/PUT /system/tenant；状态开关→changeStatus；能力位 openCapabilities→package/features GET/PUT（sys_tenant_package）；域名 openDomain→TenantDomainDrawer（sys_tenant_domain）；包导出 handleExport→downloadBackup POST /system/backup/tenant-export/{tenantId}（sys_backup_log）；删除（回收站）→DELETE /system/tenant/{tenantId}；恢复 handleRestore→PUT /system/tenant/restore/{tenantId} | 增强①：导出按钮跨模块借用 `system:backup:export`（建议独立 tenant:export）；增强②：无 sortable（租户数增长后）；回收站视图/恢复链完整 | 无 |
| system/tenant/TenantDomainPanel.vue | tenant:domain:add/edit/remove/verify | listTenantDomain→GET /system/tenant/domain/list；add/verify/setPrimary/changeStatus/del→/system/tenant/domain*（sys_tenant_domain）；verify 有 DNS 校验结果展示 | confirm×3 到位 | 无 |
| system/tenant/TenantDomainDrawer.vue | — | TenantDomainPanel 抽屉壳 | 无 | 无 |
| system/tenant/domain/index.vue | — | 租户选择→listTenant GET /system/tenant/list + TenantDomainPanel 平台代管模式 | 增强：域名列表页缺时间/状态筛选 | 无 |
| system/tenant/nav/index.vue | tenantMenu:add/edit/remove | listTenantNav→GET /system/tenant/menu/list；add/edit→POST/PUT /system/tenant/menu（sys_tenant_menu）；del→DELETE /system/tenant/menu/{id}；options→GET /system/tenant/menu/options | 增强：无 sortable | 无 |
| system/oauth/client/index.vue | oauth:client:add/edit/remove/toggle | listSsoClients→GET /system/oauth/client/list（sys_oauth_client）；CRUD；toggle→PUT /{id}/status；rotateSecret→PUT /{id}/rotate-secret；clearPrevSecret；copy 凭证 | 增强：无 sortable；无详情（凭证面板部分替代）；rotate 有 confirm×2 | 无 |
| system/oauth/provider/index.vue | oauth:provider:add/edit/remove/toggle | listOauthProviders→GET /system/oauth/provider/list（sys_oauth_provider）；CRUD+toggle /{id}/status | 增强：无 sortable；删除 confirm 缺（与 client 不一致，C 项横向差异） | 无 |
| system/scimGroup/index.vue | scimgroup:edit/remove | listScimGroup→GET /system/scimGroup/list（sys_scim_group+member/binding 聚合）；openEdit→updateScimGroup PUT /system/scimGroup/{id}（绑定 sys_role/sys_dept）；del | 增强：只读列表来自 SCIM 同步，可编辑项少；无 sortable；无详情 | 无 |

## 6. system/dict · config · notice · message · webHook · task · report · flow · file · backup · rateLimit（20 文件）

| 页面 | perms | 操作清单 | 问题/增强 | 遗漏 |
|---|---|---|---|---|
| system/dict/index.vue | dict:add/edit/remove/export | useCrudTable CRUD→listType/addType/updateType/delType→/system/dict/type*（sys_dict_type）；refreshCache→DELETE /system/dict/type/refreshCache；handleDataList→data.vue；handleViewData→detail.vue | 增强：无 sortable（sys_dict_service 已支持）；导出有 | 无 |
| system/dict/data.vue | dict:* | listData→GET /system/dict/data/list（sys_dict_data）；按类型 GET /system/dict/data/type/{dictType}；CRUD；批量删除（confirm:415） | 增强：无 sortable | 无 |
| system/dict/detail.vue | — | listData 只读明细 | 无 | 无 |
| system/config/index.vue | config:add/edit/remove/export | useCrudTable CRUD→/system/config*（sys_config）；getConfigKey（登录即可）供前端公共参数；refreshCache→DELETE /system/config/refreshCache；导出 | 增强：无 sortable（sys_config_service 已支持）；无详情 | 无 |
| system/notice/index.vue | notice:add/edit/remove/list | useCrudTable CRUD→/system/notice*（sys_notice）；handleReadUsers→ReadUsers.vue→listNoticeReadUsers GET /system/notice/readUsers/list（sys_notice_read）；handleViewData 详情 | 增强：无 sortable、无时间筛选（sys_notice_service 已支持排序） | 无 |
| system/notice/ReadUsers.vue | — | 已读用户列表（sys_notice_read）只读 | 无 | 无 |
| system/notice-center/index.vue | notice:center:* | listNotice→GET /system/notice/list；markRead/markBatchRead/markAllUnreadRead→POST /system/notice/markRead*（sys_notice_read 自助写）；getNotice 详情 | mark* 后端仅需登录（permission.rs 设计注释），perm 控显；增强：无时间筛选 | 无 |
| system/message/channel/index.vue | msg:channel:* | useCrudTable CRUD→/system/msg/channel*（sys_msg_channel）；testChannel→POST /system/msg/channel/test/{channelId} | 增强：无 sortable；测试按钮有 perms system:msg:channel:test | 无 |
| system/message/template/index.vue | msg:template:* | useCrudTable CRUD→/system/msg/template*（sys_msg_template）；insertVar 变量插入 | 增强：无 sortable；无"测试发送"入口（channel 有 template 无，横向不一致） | 无 |
| system/message/log/index.vue | msg:log:remove/clean/retry | listSendLog→GET /system/msg/log/list（sys_msg_send_log）；delSendLog→DELETE /system/msg/log/{logIds}；cleanSendLog；retrySendLog→POST /system/msg/log/retry/{logIds}；markPending→/markPending/{logIds}（后端另有 retryPending/{batch} 前端未用，遗漏点） | 增强①：无 sortable；增强②：无时间筛选（发送日志查询高频）；增强③：未消费批量重试 retryPending 接口 | retryPending/{batch}、markPending 未暴露 UI |
| system/webHook/index.vue | webHook:add/edit/remove/status/test/query/log:list | useCrudTable CRUD→/monitor/webHook*（sys_web_hook）；changeWebHookStatus→PUT /{id}/status；testWebHook→POST /{id}/test；export→POST /monitor/webHook/export（perm=query）；handleLog→跳 log 页 | 增强①：无 sortable；增强②：导出 perm 语义（0.5 节） | 无 |
| system/webHook/log/index.vue | webHook:log:* | listWebHookLog→GET /monitor/webHook/log/list（sys_web_hook_log）；del/clean/retry→/log/{ids}/retry、exportWebHookLog；handleView 详情 | 增强：无 sortable、无时间筛选（投递日志膨胀快，A/B 双命中） | 无 |
| system/task/index.vue | task:remove (+backup:list) | listTask→GET /system/task/list（sys_task）；delTask→DELETE /system/task/{taskId}（confirm:277）；handleViewBackups→router.push('/monitor/backup') | 建议①：handleViewBackups 不带 taskId 过滤（task/index.vue:292-294），跳到全量备份列表语义丢失；增强②：running 任务进度无自动刷新（对比 useAutoRefresh 已有基建）；增强③：无 sortable | 无 |
| system/report/index.vue | report:* + sub:* | useCrudTable：listReport→GET /system/report/list（sys_report）；CRUD；changeReportStatus→PUT /{reportId}/status；previewReport→GET /{reportId}/preview；子管理 handleSubEdit/handleSubDelete/handleSubRun→/system/report/sub*（sys_report_sub） | 增强：无 sortable | 无 |
| system/report/sub/index.vue | report:sub:* | useCrudTable CRUD→/system/report/sub*；changeSubStatus、runSub→GET(sub)/POST(sub/{subId}/run) | 增强：无 sortable、无执行历史查看入口（run 结果仅 toast） | 无 |
| system/flow/index.vue | flow:list（perm 种子 3600/3611） | tab=todo→listFlowTodo GET /system/flow/todo（sys_flow_task+sys_flow_demo_doc 联查）；动作 openAct(approve/reject/transfer/countersign)→POST /system/flow/task/{taskId}/action（sys_flow_log）；countersign→/countersign-add；mine→listFlowMine、withdraw→/demo/{docId}/withdraw、resubmit→/demo/{docId}/resubmit（flow_demo_doc）；done→listFlowDone；all(isManager)→listFlowAll+export POST /system/flow/export；openDetail→GET /system/flow/task/{taskId}（详情+timeline） | 建议①：transfer/countersign 目标人用 el-input-number 手输 userId（flow/index.vue:228），应换用户选择器；建议②：all tab 行无操作（不可看详情）；增强③：四 tab 均无 sortable、无时间/状态筛选 | 无 |
| system/file/index.vue | file:list/upload/remove/copy/download | listFiles→GET /system/file/list（文件系统+DB 索引）；uploadFile→POST /system/file/upload（common_handler 同源）；deleteFile→DELETE /system/file/delete；handleCopyUrl（clipboard）；handleDownload | 建议：copy/download 按钮受 perm 控显但后端 /common/download 仅登录（0.2 节）；增强：无时间筛选、无 sortable | 无 |
| system/backup/index.vue | backup:add/edit/remove/download/export | listBackup→GET /system/backup/list（sys_backup_log）；createBackup→POST /system/backup；restore→PUT /system/backup/restore/{backupId}（高危有 confirm）；download→GET /system/backup/download/{backupId}；del→DELETE /system/backup/{backupId}；selfExport→POST /system/backup/self-export | 恢复/删除确认到位；增强：无 sortable | 无 |
| system/rateLimit/index.vue | rateLimit:add/edit/remove/export | CRUD→/system/rateLimit*（sys_rate_limit）；启停 changeStatus confirm（rateLimit/index.vue:384） | 增强：无 sortable、无时间筛选 | 无 |

## 7. monitor（24 文件）

| 页面 | perms | 操作清单 | 问题/增强 | 遗漏 |
|---|---|---|---|---|
| monitor/operlog/index.vue | operlog:query/remove/export/list | useCrudTable：list→GET /monitor/operlog/list（sys_oper_log）；批量删/clean（confirm）；导出；**sortable+handleSortChange 已透传 orderByColumn/isAsc**（132,336-341）；handleDetail→detail.vue | 样板页；遗漏：无 | 无 |
| monitor/operlog/detail.vue | — | 只读详情+copyText | 无 | 无 |
| monitor/logininfor/index.vue | logininfor:remove/unlock/export | useCrudTable：list（sys_logininfor）；批量删/clean；unlock→POST /monitor/logininfor/unlock/{userName}（sys_logininfor 状态+锁）；导出；sortable 已透传 | 样板页 | 无 |
| monitor/logininfor/MyLoginPanel.vue | — | 本人登录史 list（/monitor/logininfor/list 本人限定），sortable 已透传 | 无 | 无 |
| monitor/audit-dashboard/{index,StatCards,AlarmPanel}.vue | monitor:audit:list | loadStats→GET /monitor/operlog/stats（days 参数，sys_oper_log 聚合）；loadAlarm→GET /monitor/operlog/alarm-status；合规报告 useComplianceReport→GET /monitor/operlog/compliance-report（PDF 导出）；图表 useAuditCharts+主题缓存 | 质量好（chartError、主题复用、loading）；增强：days 仅 14/30 档位不可自定义 | 无 |
| monitor/frontendError/index.vue | frontendError:list/remove | useCrudTable：list（sys_frontend_error）；批量删/clean；stats 卡片→GET /monitor/frontendError/stats；handleDetail→detail.vue；时间范围有（dateRange:252） | 增强：无 sortable（sys_frontend_error_service 已支持） | 无 |
| monitor/frontendError/detail.vue | — | 只读详情+copyText | 无 | 无 |
| monitor/online/index.vue | online:forceLogout | useCrudTable：list→GET /monitor/online/list（token 会话注册表）；forceLogout→DELETE /monitor/online/{tokenHash}（confirm:251-253） | 增强：无 sortable；批量强退缺（种子有 monitor:online:batchLogout，UI 未暴露 → 遗漏点） | batchLogout 未暴露 |
| monitor/online/MySessionPanel.vue | — | 本人会话 listMySessions→GET /monitor/my-session/list；logoutMySession→DELETE /monitor/my-session/{tokenHash}（confirm） | 无 | 无 |
| monitor/job/index.vue | job:* | useCrudTable CRUD→/monitor/job*（sys_job）；runJob→PUT /monitor/job/run；changeJobStatus→PUT /monitor/job/changeStatus；handleView→detail.vue；handleJobLog→log.vue；导出 | 增强：无 sortable（sys_job_service 已支持） | 无 |
| monitor/job/detail.vue | — | 只读详情 | 无 | 无 |
| monitor/job/log.vue | job:remove/export | listJobLog→GET /monitor/jobLog/list（sys_job_log）；批量删/clean（confirm:244-261）；导出；时间范围有 | 增强：无 sortable（日志膨胀最快的表，A 首推） | 无 |
| monitor/cache/index.vue | monitor:cache:list/clearKey/clearName | getCache/getNames/hotKeys/prefixStats/getKeys/getValue→/monitor/cache*（运行时 KV，sys_shared_kv 部分）；clearCacheName/clearCacheKey→DELETE（confirm×3） | 只读+清理；无 | 无 |
| monitor/server/index.vue | — | getServer→GET /monitor/server（运行时信息 typeServerInfo） | 无 | 无 |
| monitor/health/index.vue | — | request GET /health + /monitor/server 聚合 | 无 | 无 |
| monitor/logtail/index.vue | monitor:log:list（菜单 seed） | listLogFiles→GET /monitor/log/files；tailLogFile→GET /monitor/log/tail（日志文件流式读） | 增强：无自动滚动开关记忆 | 无 |
| monitor/observability/index.vue | monitor:slowSql:list | listSlowSql/slowSqlStats/clearSlowSql→/monitor/slow-sql*（运行时慢查询注册）；listErrorLog/stats/clear→/monitor/error-log*（sys_frontend_error? 运行时错误注册）；redisStats→GET /monitor/redis/stats | 增强：慢 SQL 无 sortable；clear 无确认（C:2 有 confirm，已覆盖） | 无 |
| monitor/pat/index.vue | monitor:pat:revoke | listPat→GET /monitor/pat/list（sys_pat 全量管理视图）；revokePat→DELETE /monitor/pat/{patId}（confirm） | 增强：无 sortable、无时间筛选、无过期状态筛选 | 无 |
| monitor/ip-location/index.vue | monitor:iplocation:edit | getStatus→GET /system/ipLocation/status；getConfig/save→GET/POST /system/ipLocation/config（sys_config 存储，ip_location_handler 引 sys_config）；updateIpLocationNow→POST /system/ipLocation/update；reload→POST /system/ipLocation/reload | 遗漏：后端 `POST /system/ipLocation/reloadXdb`（ip_location_handler.rs:293）无前端入口 | reloadXdb 无 UI |

## 8. tool（16 文件）+ 其他静态页（9）

| 页面 | perms | 功能/操作链 | 问题/增强 |
|---|---|---|---|
| tool/gen/index.vue | tool:gen:code/edit/import/preview/remove | useCrudTable：listTable→GET /tool/gen/list（gen_table+gen_table_column）；importTable→POST /tool/gen/importTable（db/list→GET /tool/gen/db/list）；delTable→DELETE /tool/gen/{tableId}；genCode→GET /tool/gen/genCode/{tableName}；batchGenCode；synchDb→GET /tool/gen/synchDb/{tableName}；preview→GET /tool/gen/preview/{tableId}；**sortable 样板**（99,240-241,344-346） | 无 |
| tool/gen/editTable.vue + basicInfoForm/genInfoForm | — | getGenTable/updateGenTable→GET/PUT /tool/gen（gen_table_column 同步）；listMenu 挂菜单 | 无 |
| tool/gen/createTable.vue | — | createTable→POST /tool/gen/createTable（列定义 Dto 数组） | 无 |
| tool/gen/preview.vue | — | previewTable 只读+复制 | 无 |
| tool/build/index.vue + 5 子组件 | tool:build:clear/copy/export | 纯前端表单构建器（无后端调用；0.2 节 perm 说明） | 无 |
| tool/http-debugger/index.vue | — | executeHttpDebug→POST /tool/http-debug/execute（sys_http_debug_handler，服务端代理请求） | 增强：仅登录即可调用代理 SSRF 面依赖后端白名单（sys_http_debug_handler），建议前端显示目标域限制说明 |
| tool/swagger/index.vue | — | iframe /swagger-ui（router/mod.rs: docs 路由） | 无 |
| tool/about/help/shortcuts/changelog | — | 静态/复制/锚点 | 无 |
| error/401,403,404,500,network-error | — | 静态错误页 | 无 |
| legal/privacy.vue | — | 静态隐私政策 | 无 |
| sso/consent.vue | — | submitSsoConsent→POST /sso/consent（sys_oauth_consent，sso_handler::consent） | 无 |
| redirect/index.vue | — | 路由刷新壳 | 无 |
| views/ai/panel/index.vue | ai:chat | aiChat→POST /ai/chat、aiTables→GET /ai/tables（ai_router，NL2SQL） | 增强：流式中断按钮可见性依赖连接状态 |

## 9. 路由与权限基建

- 静态路由 `src/router/index.ts`；动态菜单 `getRouters` GET /getRouters（auth_handler::get_routers，sys_menu+sys_tenant_menu 裁剪）。
- `v-hasPermi` 指令 vs 种子：0.2 节，无孤儿。
- API 错误处理基线：`utils/request` 拦截器统一 + 页面级 catch；抽查 0 泄漏（finally 收口全覆盖）。

---

## 10. 问题汇总清单

统计口径：P1=严重（功能断裂/安全语义不一致），P2=建议（体验/一致性/增强）。共 41 条（P1×2，P2×39）。

| # | 级别 | 模块 | 问题 | 证据 |
|---|---|---|---|---|
| 1 | P1 | monitor/ip-location | reloadXdb 后端能力无前端入口，XDB 更新依赖手工 API | handler/ip_location_handler.rs:293；views/monitor/ip-location/index.vue |
| 2 | P1 | monitor/online | 种子含 monitor:online:batchLogout 但 UI 无批量强退入口，能力空挂 | migration/src/migrations/*（seed）；views/monitor/online/index.vue |
| 3 | P2 | 全局-A | 后端 20 service 已接入动态排序，前端仅 operlog/logininfor(2)/gen 透传；job/log、msg/log、webHook/log、frontendError、user、job、notice、config、dict、rateLimit、task、report、backup、oauth、tenant 等缺 sortable | common/sort.rs；service/*（20 文件）；views/monitor/job/log.vue 等 |
| 4 | P2 | monitor/job | jobLog 无表头排序（日志表膨胀最快，排序收益最大） | views/monitor/job/log.vue:107-113（表格区） |
| 5 | P2 | system/message | msg/log 无时间范围筛选；webHook/log 同 | views/system/message/log/index.vue（搜索区） |
| 6 | P2 | system/webHook | webHook/log 无时间范围筛选 | views/system/webHook/log/index.vue |
| 7 | P2 | system/flow | transfer/countersign 用数字输入手填 userId，应为用户选择器 | views/system/flow/index.vue:227-229 |
| 8 | P2 | system/flow | all tab 无行级详情入口（todo/mine 有） | views/system/flow/index.vue:161-176 |
| 9 | P2 | system/flow | 四 tab 无时间/状态筛选 | views/system/flow/index.vue:13-185 |
| 10 | P2 | system/task | handleViewBackups 跳转不带任务上下文，语义丢失 | views/system/task/index.vue:292-294 |
| 11 | P2 | system/task | running 任务进度无自动刷新（useAutoRefresh 基建已存在未接入） | views/system/task/index.vue:243-255 |
| 12 | P2 | system/message | template 页无"测试发送"，channel 有（横向不一致） | views/system/message/template/index.vue |
| 13 | P2 | system/message | retryPending/{batch}、markPending/{logIds} 后端就绪 UI 未暴露 | router/sys_msg_router.rs（URL 表）；views/system/message/log/index.vue |
| 14 | P2 | system/tenant | 租户包导出借用 system:backup:export，建议独立 perm | views/system/tenant/index.vue:187 |
| 15 | P2 | system/webHook | 导出按钮 perm=webHook:query，建议独立 export perm（后端同 query，前后端一致但语义混） | views/system/webHook/index.vue:94；middleware/permission.rs（export 行） |
| 16 | P2 | system/oauth | provider 删除确认与 client 不一致（client confirm×2，provider 无显式 confirm） | views/system/oauth/provider/index.vue vs client/index.vue |
| 17 | P2 | 全局-D | role/config/post/rateLimit/msg channel/msg template/oauth client/provider/tenantNav 无详情查看（仅编辑） | 各 index.vue（0.6 节清单） |
| 18 | P2 | 全局-D | menu 树页无详情查看（字段最多：i18n_key/query/route_name 等） | views/system/menu/index.vue |
| 19 | P2 | monitor/operlog | monitor:operlog:query 菜单可授但无实效路由（perm 语义对齐） | middleware/permission.rs（PERM_TABLE 无）；views/monitor/operlog/index.vue |
| 20 | P2 | system/file | file:copy/download 按钮控显，后端 /common/download 仅登录（横权不对齐） | middleware/permission.rs（不在表注释）；views/system/file/index.vue |
| 21 | P2 | 全局-F | el-select aria-label 覆盖 0/95（专项遗留，本轮仅核实规模） | views 全量 grep（0.8 节） |
| 22 | P2 | monitor/audit | 审计看板 days 档位固定，不可自定义区间 | views/monitor/audit-dashboard/index.vue:201,346 |
| 23 | P2 | system/dict | dict/type、dict/data 无 sortable（后端已支持） | views/system/dict/index.vue、data.vue |
| 24 | P2 | system/user | user 列表无 sortable（后端已支持） | views/system/user/index.vue:123-131 |
| 25 | P2 | system/role | role 列表无 sortable（后端已支持） | views/system/role/index.vue:92-98 |
| 26 | P2 | monitor/frontendError | 无 sortable（后端已支持） | views/monitor/frontendError/index.vue |
| 27 | P2 | monitor/pat | 无 sortable、无过期筛选 | views/monitor/pat/index.vue |
| 28 | P2 | monitor/observability | slow-sql/error-log 无 sortable | views/monitor/observability/index.vue |
| 29 | P2 | system/tenant | tenant 列表无 sortable（回收站视图排序需求弱但增长后有用） | views/system/tenant/index.vue:68 |
| 30 | P2 | system/notice | 无 sortable、无时间筛选（sys_notice_service 已支持排序） | views/system/notice/index.vue |
| 31 | P2 | system/backup | 无 sortable | views/system/backup/index.vue |
| 32 | P2 | system/rateLimit | 无 sortable、无时间筛选 | views/system/rateLimit/index.vue |
| 33 | P2 | system/file | 无时间筛选（上传时间） | views/system/file/index.vue |
| 34 | P2 | system/report | report、report/sub 无 sortable；sub 执行结果仅 toast 无历史 | views/system/report/index.vue、sub/index.vue |
| 35 | P2 | tool/http-debugger | 代理执行仅登录门槛，建议 UI 提示目标域白名单约束 | views/tool/http-debugger/index.vue；handler/sys_http_debug_handler.rs |
| 36 | P2 | dashboard | workbench 待办徽标依赖路由重进，无轻量轮询/WS 推送 | views/workbench/index.vue:293-294 |
| 37 | P2 | system/notice-center | 无时间筛选 | views/system/notice-center/index.vue |
| 38 | P2 | system/tenant/domain | 代管页无状态/时间筛选 | views/system/tenant/domain/index.vue |
| 39 | P2 | monitor/logtail | 自动滚动/过滤条件无记忆（localStorage 未用） | views/monitor/logtail/index.vue |
| 40 | P2 | ai/panel | 流式响应中断按钮状态依赖连接状态，断线重连提示弱 | views/ai/panel/index.vue |
| 41 | P2 | system/scimGroup | 无 sortable、无成员数筛选 | views/system/scimGroup/index.vue |

### 积极结论（防误伤）

1. **孤儿按钮 0、断链 API 0**：全量 @click 函数、250+ 前端 URL 与后端路由三向对账全部闭合（0.1 节）。
2. **权限孤儿 0**：135 个前端标识全部可在种子中授出（0.2 节）。
3. **删除确认/加载态/错误收口**：全量抽查合格（0.9 节）。
4. **i18n 抽查 0 硬编码**（0.7 节）；admin 保护、EmptyState、SkeletonTable、脱敏、租户列/筛选组件复用度高。
5. 排序安全模型（白名单三层防线）实现质量高，`common/sort.rs` 单测完备。
