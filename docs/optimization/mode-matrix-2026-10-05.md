# 三模式逐文件核实矩阵（2026-10-05）

> 三路并行逐文件分析（后端核心链路 / 租户域与能力位 / 前端消费面），每文件真实通读并记录三模式行为差异。本文件是"模式 × 文件"的**单一事实源记录**，后续模式相关改动必须回读本文件核对影响面。

## 一、三模式定义（配置组合，与代码分界键对齐）

| 模式 | 配置组合 | 语义 |
|---|---|---|
| **单机模式** | `[tenant].management = false` | 自用部署，无租户概念——租户语义面全收敛（§5.20/§5.21） |
| **服务器模式** | `management = true` + `[features]` 全 off + `[sso].enabled = false` | 对外服务预备态：租户管理面可达（可预建租户/套餐），能力解锁面为空 |
| **多租户模式** | `management = true` + `[features]` 按需开（+ sso 可选） | 完整 SaaS 运营：三层收敛（平台天花板 ∩ 套餐 ∩ 角色）全量生效 |

## 二、后端逐文件矩阵

### `src/config/settings.rs`（25 配置段逐段核查）
- **三模式差异段**：`tenant`（模式开关本体）、`features`（服务器模式 = 全 off 预备态）、`sso`（默认 false，服务器模式 off）、`ui`（语义上属租户展示开关，**配置层不感知 management**——收敛在消费点 get_info）
- **单机模式残留**：`ai.allowed_tables` 默认白名单含 `sys_tenant`（L2330）——单机下无实害（无租户行），切回多租户后 AI 可读租户元数据（登记）
- **评估**：问题（轻微）——单机部署写 `[ui] show_tenant_column="always"` 会被消费点静默覆盖，违反"拒绝静默失效"准则 → **已修复：启动 WARN（§5.22）**

### `src/middleware/permission.rs`
- 单机：`/system/tenant` 全前缀 403（L106-120，含 domain/menu 自助端点，§5.21），置于 perms 匹配与超管短路之前
- 服务器：门通过 → 管理面对超管可达（预备态有意设计：可预建租户/套餐）
- 多租户：现状全量
- 评估：合理。前缀匹配方向安全（新路由自动卷入，fail-closed）

### `src/middleware/auth.rs`
- 单机：全员 tid=0 ⇒ 租户闸门零开销跳过（L92-93）；host 一致性校验恒放行
- 服务器：等价单机快路径；创建租户用户后闸门**立即全量生效（无需重启）**
- 多租户：全量三态闸门
- 评估：**问题（状态残留）**——多→单切换后：①残留 `tenant:state:{tid}='2'` 键继续拦存量 tid≠0 用户；②残留域名行使 host 链路继续 403 旧 tid token；③旧租户在线会话 TTL 窗口展示残留 → **登记待拍板（涉及删数据）**

### `src/middleware/tenant_host.rs`
- 单机：**原盲区**——host 解析不感知 management，可信来源的 X-Tenant-Code/Host 仍回源历史域名行
- 评估：**已修复（§5.22）**——`management=false` 时直接 `HostTenant(None)` 短路（消除语义残留 + 无谓 DB/缓存查询）

### `src/service/auth_service.rs`
- 单机：login 租户闸门 tid=0 跳过；getInfo 两布场强制 false（§5.20）；getRouters 全前缀剪除（§5.21）
- 服务器：布场按默认档下发（showTenantColumn=true 恒"平台"列值——**增强登记**：可按"存在非 0 租户行"收敛，行为变化待拍板）；其余入口布场全 false，**无假入口**
- 多租户：全量（闸门三态/套餐裁剪/L3 重组/能力位剪除）
- 评估：单点判定范式三模式一致，无"入口可见但请求 403/404"面

### `src/common/tenant.rs`
- 纯函数层，不感知 management（**正确分层**：模式收敛在三个消费点）；单机下过滤矩阵/授予门禁事实休眠
- 评估：合理

### `src/common/features.rs`
- 单机：平台层 off ⇒ 租户有效集恒 off（Ceiling 收敛锁死，单测 L697-704）；`unlocked` 恒空 ⇒ is_grantable 与旧版逐条等价
- 服务器：三层退化为两层（平台全关 + 角色），解锁面为空
- 多租户：完整三层
- 评估：自洽；单机 + features 非 off 的组合由启动 WARN 提示（§5.22 已修复）

### `src/service/sys_tenant_service.rs`
- 单机：service 层有 tid 身份守卫兜底（双层防御）；内部可达路径全部 tid=0 早退；启动收敛空转合理
- 服务器：`tenant_features_conn` 恒全 off（fail-closed）；`set_package_features` 对非 off 档 400
- 多租户：全量
- 评估：合理

### `src/service/sys_tenant_domain_service.rs` / `sys_tenant_nav_service.rs`
- 单机：API 403（中间件）；service 层 scope 体系独立（纵深防御非重复）；tid=0 恒 Platform
- 服务器：能力位 off ⇒ 租户操作者恒 403；平台操作者可管理（预备态保留合理）
- 多租户：全量（域名自助/导航三档）
- 评估：合理。**L3 nav 页防御链最完整**（blocked 提示模式），domain 页对齐见前端登记

### `src/service/sys_menu_service.rs`
- 三模式无差别发放 perms（与路由树剪除**刻意解耦**）——单机下 perms 成为惰性字符串（中间件 403 在 perms 匹配前）
- 评估：合理；**增强登记**：单机模式可按 management 过滤 `system:tenant*` 前缀 perms（信息面最小化，非漏洞）

### `src/service/sys_role_service.rs`
- 单机/服务器：`effective_tid == 0` 早退（L309，在 features 查询之前——零额外开销）
- 多租户：完整双检门禁
- 评估：合理

### `src/initialize/mod.rs`
- 三模式共用启动序列（"配置即模式"架构：单→多只需改 config 重启，种子继续落库是刻意设计）
- 单机：`rebuild_all_runtime_keys` 空转（空表零循环）、`converge_tenant_grants_on_startup` 双早退
- 评估：**已增强（§5.22）**——init_feature_flags 尾部加单机模式一致性自检 WARN（ui 段冲突配置 / 租户域能力位空转）

### `src/scheduler/mod.rs`
- 9 个内置任务**零租户语义**（租户生命周期走登录闸门同步判定而非轮询——正确架构）；三模式行为一致
- 批次十九新增 `[sys_log].retention_mode`（delete|archive|keep，默认 delete）+ `retention_days`（90）：cleanup_expired_logs（每日 03:00）链感知保留——delete 档删除前登记锚点（防篡改链互斥修复）；archive 档导出 JSONL 到出厂存储档 + 锚点关联；keep 档清理空转；非法取值回落 delete + WARN（fail-safe）。**三模式行为一致**（运维容量配置，正交于部署模式）；oper_log 锚点无租户维度（链跨租户全局串联），logininfor 清理不受影响
- 评估：合理

### `governance/src/lib.rs`
- `&'static` 纯数据被 migration 共享——**物理上不应感知模式**（单一事实源）；单机收敛责任由消费端三层承担
- 评估：合理，无需改
- 批次七新增 `report.designer`（off/view/full，Ceiling）：**批次十二收口为完整态**——report_dataset_service 写面接入守卫 `ensure_designer_write`（平台 tid=0 跳过能力位、租户需 full，view 只读/off 403 fail-closed），当时读面（列表/详情/预览）恒放行；集成 test_report_designer_tenant_gating 锁真实 DB 链路。**批八十九补齐读面**：`ensure_designer_read`（`report_dataset_service.rs:238`）挂在数据集列表/详情、`preview_dataset`、大屏列表/详情共 5 个读点，与 6 个写点（dataset add/edit/remove + `get_dataset_sql:307` + dashboard save/remove）**同源于同一档尺**（读走 `designer_read_allowed`、写走 `designer_write_allowed`，两者都委托 `governance::designer_tier_allows_endpoint(mode, is_write)`，`features.rs:111/122`）⇒ `off` 档租户**整面拒绝**（`error.report.designer_off` 双语已备）；写点由 5 增至 6 的原因是 `get_dataset_sql`（执行任意 SQL 预览）按写面档处理
- 批次十二新增 `flow.designer`（off/view/full，Ceiling，与 report.designer 同构）：flow_definition_service 四个写方法（add/edit/publish/remove）接入同款写面守卫；三档判定纯函数 `designer_write_allowed` 收敛于 `common/features.rs` 单一事实源（两 service 共用）；三表 tenant_id + 服务层 tenant_scope 过滤齐备（TENANT_FILTER_MATRIX 已补登记 `flow:definition:`/`report:` 两前缀）。**批八十九**同批改读面：`ensure_designer_read` 挂 `get_page` / `get_by_id`（`flow_definition_service.rs:171`/`:199`），并把"菜单剪除与端点同尺"做成 `designer_menu_hidden` + `features` 4 锁（既有 `test_designer_write_allowed_matrix` + `test_designer_read_allowed_matrix` / `test_designer_menu_hidden_matches_endpoint_tier` / `test_designer_prefix_table_is_live`）+ `governance` 3 锁（读写面分形 / 最长前缀归属 / 两视图档位单调）——原判据只锁写面档位，`off` 时菜单整面剪而读端点仍放行，属"能力位在读面形同虚设"（《开关规范》③）
- 批次八 G-07 云短信无新增部署态开关段：投递依赖渠道级 `sys_msg_channel.status` 启停（渠道停用即不投递，重试链保留），凭据承载于渠道 config_json（EncryptedString）——无全局开关诉求，单机/服务器/多租户三模式行为一致

## 三、前端逐文件矩阵

### `src/store/modules/user.ts`
- 全部布场 fail-safe 落库（`=== true` 严格判定）；登出全量清零无残留
- 评估：合理

### `src/permission.ts` + `src/router/index.ts`
- **单机手敲 URL 访问被剪路径 → 落 404 兜底页**（catch-all 在 constantRoutes 且打分最低；无静态残留路由）——非白屏非 403 页
- 评估：合理。轻微提示：被剪路径表现 404 而后端 API 是 403，心智略偏差（可接受）

### `src/components/TenantColumn/TenantFilter`
- 单一判定源（布场），组件无硬编码
- 评估：合理

### `src/views/monitor/online/index.vue`
- 租户列已收敛（§5.20）；**发现残留**：租户 ID 搜索框 `v-if="isPlatform"` 未纳入 showTenantFilter → **已修复（§5.22）**

### `src/views/system/oauth/provider/index.vue`
- **发现残留**：「归属」列无条件渲染 tenantId tag → **已修复（§5.22）**：v-if 接入 showTenantColumn（与 TenantColumn 同口径）

### `src/views/system/tenant/*`（三个页面）
- 单机：动态路由剪除 ⇒ **组件代码零执行**，无 onMounted 请求面，手敲 URL 404——防御完备
- 多租户：tenant 管理页双门控（v-hasPermi + isPlatform）；nav 页 blocked 提示链完整；**domain 页登记增强**——能力位 off 时租户操作者进自助面板会 403 报错（nav 页有 blocked 模式可对齐）

### `src/views/login.vue`
- 登录页布场全部来自 /captchaImage（与 management 正交）；无租户语义 UI
- 评估：合理

### `src/api/system/tenantDomain.ts`
- **发现过时注释**："租户自助延后至 P3"与 domain/index.vue 自助面板矛盾 → **已修正（§5.22）**：三档准入契约（平台全量 / 租户自助=能力位非 off / off=403）

### `src/api/system/tenant.ts`
- exportTenantPackage 走 `/system/backup` 前缀——单机 403 规则仅覆盖 `/system/tenant*`，该端点**未被收敛**（前端因页面不可达无暴露；且其能力位 `backup.tenant_self_export` 默认 off）——登记：如需单机全收敛可扩展判定前缀
- 评估：低风险登记

## 四、处置清单

### 本批已修复（§5.22）
1. tenant_host_middleware 单机短路（HostTenant(None)）
2. online 页租户 ID 搜索框纳入 showTenantFilter 布场
3. oauth provider「归属」列接入 showTenantColumn
4. 启动一致性自检 WARN ×2（ui 段冲突配置 / 租户域能力位空转）
5. tenantDomain.ts 过时契约注释修正

### 本批已修复（§5.22）
1. tenant_host_middleware 单机短路（HostTenant(None)）
2. online 页租户 ID 搜索框纳入 showTenantFilter 布场
3. oauth provider「归属」列接入 showTenantColumn
4. 启动一致性自检 WARN ×2（ui 段冲突配置 / 租户域能力位空转）
5. tenantDomain.ts 过时契约注释修正

### 登记项终审（§5.25，语义分析后定性）
1. **多→单切换状态残留——降级为"语义正确，无需清理"**：重新分析确认——
   ①显式停用键 `tenant:state:{tid}='2'` 继续拦截 = **停用语义延续**（管理员显式
   动作不应因切模式复活）；②host 链路已短路（§5.22）；③旧租户会话 TTL 自然过期
   = 展示层可接受。唯一动作：management=false 启动时如存在 tid≠0 活跃会话打
   INFO 提示（运维可见性）——留待有真实部署反馈再做。
2. **服务器模式 showTenantColumn 按租户行收敛——有意不做**：需 getInfo 热路径加
   DB 探测或引入缓存失效复杂度；auto 语义在无租户行时显示恒"平台"列无害
   （信息量 ≈ 0 但不误导），复杂度 > 收益。
3. **AI allowed_tables 含 sys_tenant——有意不做**：多租户模式下 AI 助手回答
   租户元数据问题是合理功能；单机模式无租户行无实害。
4. **perms 单机过滤——有意不做**：违背 AGENTS.md《开关类能力设计规范》第 7 条
   （perms 发放与展示解耦，失效项可容忍）——保持解耦范式。
5. **domain 页 blocked 提示——无需修复（C 组前提错误更正）**：能力位 off 时
   租户角色的 3900 菜单已被 is_grantable 剪除（页面不可达），不存在"进页面
   403"路径；手敲 URL 落 404 兜底。
6. **flow 注册判定——已补测试**（§5.25：flow_scan_should_register 纯函数提取
   + 双开关 AND 矩阵单测；集成断言"不注册"受 tokio-cron-scheduler 内部状态
   限制不可行，纯函数锁定即足够）。

## 五、结论

- 三模式架构自洽："配置即模式"+ 三层消费端收敛（中间件 403 / getRouters 剪除 / getInfo 布场）+ service 层 tid 身份守卫兜底（纵深防御）
- 服务器模式（预备态）无实质问题：能力解锁面为空已逐点验证，管理面暴露是有意设计
- 单机模式残留面已全部收敛（本批补齐 host 解析链 / online 搜索框 / oauth 归属列三处）
- 多→单切换的状态残留是唯一结构性缺口（登记待拍板，涉及删数据）
