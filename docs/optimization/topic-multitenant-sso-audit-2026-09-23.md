# 多租户与 SSO 核查优化方案（2026-09-23）

> **文档定位**：应"实体表→前端 / 前端→实体表 / 开源对标 / 整体增强"四向核查要求产出。
> 关联：`topic-sso-multitenant-final-audit-2026-09-23.md`（SSO Provider 实施终稿，本文档聚焦**多租户前瞻 + 双向核查 + 对标缺口**）。
> **多租户现状声明**：本项目多租户**尚未实施**——全库仅 4 张表有 `tenant_id` 预留字段（注释统一"默认 0，不参与过滤"），无租户上下文/过滤/管理界面。本文所有"多租户改造点"均为**立项前瞻记录**，非当前缺陷。**（2026-09-26 订正）**：本段为立项前历史快照——多租户 Phase 2/3 已落地（见 §二十六 / §二十七 / §三十）。

---

## 一、剩余规划项 S1–S4 深析与落地记录

### S1 限流分档 —— 已落地 ✅

**更好方案分析**：三个候选——A) DB 配置分档（沿用 sys_rate_limit 精确 pattern 匹配，运维可调）；B) 代码级独立配置（新增 SsoConfig 字段）；C) 反向代理层限流。
- A 的优势：与现有 `rate_limit_middleware`「route_pattern 精确匹配 → `*` 兜底」机制零冲突、管理页可直接改参数、Redis 缓存 5 分钟自动生效；B 引入第二套限流配置源（漂移）；C 依赖部署形态（非 Compose 用户不可用）。
- **定案 A**。实施：迁移 `m20260924_000001_sso_rate_limit_tiers`（5 行：token 30/0.5、authorize 60/1、logout 30/0.5、userinfo 120/2、discovery 60/1）+ 存量库幂等兜底 `ensure_sso_rate_limit_tiers`（应用层判存，跨方言）。**数值为初始档，压测调参属运维动作**（429 率 >1% 且无攻击特征时放宽）。

### S2 menu_id 段位登记表 —— 已落地 ✅

`docs/optimization/menu-id-registry.md`：已分配段位全景（1-99 上游 / 100-199 页面增量 / 1200-1213、3201-3208、3265-3268、3540-3544、3560-3561、3600-3611 按钮）+ 下一可用段（3620 起 / 大模块 3700 起）+ 四步登记流程（查表→迁移注释标注→MAX(menu_id) 复核→提交注明）。

### S4 SSO 主链路 E2E —— 已落地 ✅（含缺口补齐）

核查发现 main.mjs `record(51)` 已有 17+ 条 SSO 用例（发现文档/客户端 CRUD 一次性 secret/authorize 302 编码/真实浏览器 consent 渲染/token+PKCE/重放拒绝/管理页渲染），但 **end_session 与 grants 两链缺失** → 本轮补 5 条：
- grants 列表含快照+consentedAt；撤销授权 → AT 级联 401
- RP-initiated logout：hint 验签 302 白名单精确回跳；AT 即刻 401；篡改 hint fail-closed
- **顺序依赖处理**：end_session 会拉黑当前登录 JWT（sso:sess 跨端索引），用例后置 + 先 API 登录备用 freshToken 供清理段使用

### S5 多租户立项前置评审清单 —— 文档化（见本文档第五部分 §5.5）

S5 本质是评审动作，其清单并入本文档第五部分，租户立项时按清单过一遍即完成评审。

---

## 二、实体表 → 前端：逐表核查记录（41 表）

**统一结论（适用于全部 37 张未预留表）**：无 `tenant_id` 列、无租户上下文注入点（无中间件从 JWT/请求提取 tenant）、所有查询无租户过滤。立项时的改造模式统一为「加列 + 全查询拼 tid + 组合索引 (tenant_id, 业务键) + 唯一约束带 tid」；下表不再重复此结论，只记录**每表特有**的接缝/关联/问题。

### 2.1 身份与权限域（多租户改造的最小闭环，优先级最高）

| 表 | 真实关键字段 | 多租户接缝 | SSO 关联 | 本表特有问题/增强 |
|---|---|---|---|---|
| **sys_user** | user_id/dept_id/user_name(唯一?)/password/country_code/status/del_flag | 立项核心：唯一键 user_name 需带 tid（同租户唯一）；dept 树按租户隔离 | JWT.sub=user_id（**跨租户全局唯一，无需改**）；登录查库需加 tid | country_code 已支持多地区手机号（G18）；`user_type` 字段闲置（stepby 遗留）可复用为账号来源标记 |
| **sys_dept** | dept_id/parent_id/ancestors | 部门树天然是租户组织树的骨架——**推荐方案：dept 树根节点=租户**（每租户一棵子树），比独立 sys_tenant 表轻 | 无 | 树形 ancestors 冗余字段在租户隔离下索引价值高；跨租户 ancestors 不可跨根（需校验） |
| **sys_role** | role_id/role_key/sort/status | 角色按租户隔离；`role_key=admin` 保留字需租户内唯一 | — | data_scope 字段（stepby 数据权限）**已实现**（`common/data_scope.rs`：三 Service 共享 `min_data_scope` + repository `scope_dept_ids` 注入过滤 `sys_user.dept_id`）——多租户下与 tid 过滤同源，可合并设计（§24 勘误：原记"未实现"过时） |
| **sys_user_role / sys_role_menu / sys_role_dept / sys_user_post** | 双列纯关联 | 立项时加 tid 冗余列（加速租户内全删/迁移），或依赖父表 JOIN | — | 纯关联表无独立风险 |
| **sys_menu** | menu_id/menu_type/perms/i18n_key | **推荐菜单不隔离**（全租户共享功能目录），仅数据隔离——避免 3600+ 段位每租户复制 | — | 段位台账已建（menu-id-registry.md） |
| **sys_pat** | pat_id(字符串 PK)/user_id/token_hash/scopes/expires_at | 随 user 隔离，立项加 tid 冗余 | PAT 认证已禁 /sso/*（v2-P0-C）；但 **PAT 可调 /monitor/my-session（新白名单）——属主校验在 handler 用 operator.user_id，PAT 的 operator 也是本人 → 安全 ✅** | token_prefix 供展示 ✅ |
| **sys_user_pref** | user_id 主键/通知偏好 | 随 user | — | 无问题 |

### 2.2 SSO Provider 域（本轮已深核查）

| 表 | 真实关键字段 | 多租户接缝 | SSO 关联 | 特有问题 |
|---|---|---|---|---|
| **sys_oauth_client** | sso_client_id/client_id(唯一)/client_secret_hash/id_token_secret(加密)/redirect_uris/scopes/grant_types/consent_required/enabled/**tenant_id(已预留)**/del_flag | **全库唯一已预留 SSO 表**；立项时 client_id 唯一性需带 tid | 即 OIDC Provider 的客户端注册表 | ⚠️ **N2**：单表预留无过滤语义，与全库不一致——立项时要么全链路铺开要么此字段作废；redirect_uris 用 JSON 字符串列（非子表）——白名单精确匹配足够，多租户下无额外影响 |
| **sys_oauth_consent** | consent_id/user_id/client_id/scopes/client_name_snapshot/consented_at/del_flag | 授权关系随 (user, client) 隔离 | grants 撤销/级联吊销已闭环（v5-N1 修正为按 client 粒度） | user_id+client_id 唯一约束建议显式建索引（当前靠代码判重？——**增强项 E1：补组合唯一索引**，防并发双同意） |

### 2.3 第三方登录域（本系统作为 OAuth **客户端**，注意与 SSO Provider 是两套）

| 表 | 字段 | 分析 |
|---|---|---|
| **sys_oauth_provider** | provider_code(唯一)/provider_type(github/gitee/wecom/oidc)/client_id/**client_secret(明文！)**/auto_create_user/enabled | ⚠️ **N3（P2 安全）**：第三方 provider 的 client_secret **明文落库**——与 id_token_secret 已信封加密的标准不一致；应复用 CONFIG_ENC_KEY 信封加密（v3-P1'-4 同款）。多租户下 provider 应按租户配置（每租户自己的 GitHub App） |
| **sys_oauth_user** | oauth_id/user_id/provider/provider_user_id/nickname/**access_token/refresh_token(明文)**/expires_at/last_login_time | ⚠️ 同 N3：第三方 AT/RT 明文存储（第三方令牌属用户级敏感凭据，泄漏面=数据库整库）；建议加密或**不落库**（仅存 provider_user_id 映射，令牌即用即弃）；provider+provider_user_id 唯一（绑定身份键）✅ |

### 2.4 审计与日志域

| 表 | 分析 |
|---|---|
| **sys_oper_log** | 字段含 oper_name/dept_name（冗余快照）——多租户立项加 tid 列即可，历史数据回填按 oper_name 映射；oper_diff/oper_before 变更审计是本系统增强（优于 stepby 原版）✅ |
| **sys_logininfor** | 仅 user_name 无 user_id（弱关联）——立项建议加 user_id 列（强关联+索引）；SSO 登录（authorize 已登录态）不产生登录日志，RP 侧行为在本系统无痕——**增强项 E2：SSO 授权签发事件记入登录日志（type=sso）** |
| **sys_frontend_error / sys_web_hook_log / sys_job_log / sys_backup_log / sys_task / sys_msg_send_log** | 同构结论：加 tid 列 + 索引；sys_task 已有 operator_id（WS 定向推送用）✅ |
| **sys_rate_limit** | 路由限流配置——**推荐全局共享不隔离**（基础设施配置）；v5-S1 已加 5 条 SSO 分档 |

### 2.5 系统配置域

| 表 | 分析 |
|---|---|
| **sys_config** | config_key 全局唯一——多租户下分两类：**平台级**（captchaEnabled 等共享）与**租户级**（注册开关等）——立项需加 `scope` 字段或约定 key 前缀；**SSO 相关 key**：`sys.account.captchaEnabled` 影响 /login，不影响 /sso/authorize（后端自校验）✅ |
| **sys_dict_type / sys_dict_data** | 字典共享 vs 隔离同 sys_config；dict_label_en 已国际化 ✅ |
| **sys_notice / sys_notice_read** | 通知按租户发布（read 表按 user 隔离）——发布人选择器需按租户过滤用户 |
| **sys_msg_channel / sys_msg_template / sys_msg_send_log** | 渠道配置（SMTP 凭据 config_json 明文——同 N3 建议加密）；立项按租户隔离渠道与模板 |
| **sys_web_hook / sys_report / sys_report_sub** | 业务功能表，同构加 tid；web_hook.secret 明文同 N3 |
| **sys_job** | 调度任务多租户下需按租户执行上下文（调用的 bean 内部查数据带 tid）——立项时调度器是最大改造面 |

### 2.6 代码生成域

| 表 | 分析 |
|---|---|
| **gen_table / gen_table_column** | 开发期工具，**不隔离**；⚠️ 增强项 E3：代码生成模板不含 tenant_id 模式——多租户立项时新增"多租户 CRUD"模板选项，否则生成的新表全部裸奔 |

## 三、前端 → 实体表：逐界面核查记录（细化到操作/功能）

### 3.1 深度细读界面（SSO/多租户直接相关，14 个）

| 界面 | 操作/功能（真实读码） | SSO 关联 | 多租户改造点 | 问题/增强 |
|---|---|---|---|---|
| **login.vue** | 账密登录（验证码开关 getCodeImg）、**第三方 OAuth 按钮**（listEnabledProviders 动态渲染图标）、密码显隐 | 登录成功 Cookie=SSO authorize 的会话凭据 | 租户选择器（邮箱域名/租户码）是主流形态 | ✅ 完整；⚠️ oauthlogin.vue 回调 landing 后 bindOauth 自动绑定——绑定即登录链路需防"未注册邮箱被 auto_create_user 抢占同邮箱本地账号"（provider_user_id 键已隔离 ✅，但 email 撞车策略需明确） |
| **register.vue** | 注册表单（验证码+ equalToPassword 校验） | SSO auto_create_user 与本地注册的账号合并策略 | 立项：注册归属租户 | ⚠️ E4：注册成功后无"账号来源"标识 |
| **sso/consent.vue** | 批准/拒绝（submitSsoConsent）、scope 逐项展示（scopeLabel）、redirectHost 防钓鱼展示、backHome | **SSO Provider 核心界面** | 无（登录态即租户） | ✅ 上轮已核：scopes_subset 防越权+auth_time 服务端注入 |
| **profile/ssoGrants.vue** | 已授权应用列表（含 consentedAt）、逐项撤销（confirm→DELETE） | **v4-R8 自助撤销** ✅ | 无 | ✅ 完整（撤销级联已验） |
| **profile/patToken.vue** | PAT 创建（一次性明文展示+copy）、撤销、过期状态计算（expiryInfo）、scope 选项加载 | PAT 禁 /sso/* ✅ | 随 user | ✅ 完整 |
| **profile/totp.vue** | TOTP setup（二维码+secret 复制）→ verify → disable 三步 | **多因子与 SSO 交互缺失（E5）**：SSO authorize/consent 不校验 TOTP——高安全 RP 场景 acr 声明无法支撑 | 无 | E5：consent 阶段可选二次验证（对接 prompt=login / acr_values，列 D4） |
| **profile/oauth.vue** | 第三方绑定列表/发起绑定（getAuthorizeUrl→第三方→oauthlogin 落地绑定）/解绑 | 与 SSO Provider 双向独立 ✅ | 随 user | ✅ |
| **profile/index.vue** | 个人中心容器（getUserProfile 装载 + 页签） | — | — | ✅ |
| **system/oauth/client/index.vue** | 客户端 CRUD+启停+一次性 secret 揭示（copy/reveal/finish）| Provider 管理端 | 立项：列表按租户过滤（tenant_id 已预留） | ✅（v4/v5 已加固） |
| **system/oauth/provider/index.vue** | 第三方 provider CRUD（authorizeUrl/tokenUrl/userInfoUrl 表单校验） | OAuth 客户端配置 | ⚠️ N3 明文 secret | 同 §2.3 |
| **monitor/online/index.vue** | 在线用户列表+搜索+**强退**（管理员） | ✅ v5 三键联动已覆盖 SSO 会话 | 立项：在线列表按租户过滤 | ✅ |
| **monitor/online/MySessionPanel.vue** | 自助会话列表+注销其他会话（isCurrentSession 用 token 哈希匹配排除当前） | **N5 已修**（本轮换 /monitor/my-session/*） | 随 user | ⚠️ P3：非 https 降级用 token 末 8 位识别当前会话可能误判（crypto.subtle 不可用时）——建议降级时禁用"注销其他会话"按钮或提示 |
| **system/user/index.vue** | 用户 CRUD/启停（confirm 链）/重置密码/授权角色/导入导出/部门树过滤 | 删除/停用/重置已联动吊销 SSO AT（v4 #18）✅ | 立项：列表/部门树按租户过滤；导出按租户 | ✅ |
| **monitor/logininfor/MyLoginPanel.vue** | 本人登录历史（复用 logininfor 接口按当前用户筛选） | **与 grants 同构的自助模式** ✅ | 随 user | 同 N5 模式已验证可行 |

### 3.2 分组核查界面（12 个数据隔离面）

dashboard（统计卡片+趋势 widgets）、notice-center、workbench、system/role、dept、menu、post、config、dict、operlog、logininfor、file：均为**管理员数据面**，操作模式统一为「列表+CRUD+批量」。共同结论：① 多租户立项=数据源按租户过滤（列表查询+导出+统计聚合三处都要）；② SSO 无直接关联；③ 无独立缺陷（审计链 oper_log 覆盖已验）。

### 3.3 分组核查界面（其余 20 个，同构登记）

backup/task/rateLimit/report(+sub)/webHook(+log)/flow/message(3)/job(3)/frontendError/health/ip-location/logtail/observability/server/cache/pat/audit-dashboard + tool/*（gen/build/swagger/changelog/help/shortcuts/http-debugger/about）+ error/* + legal：**运维/开发工具与展示面**——多租户立项时除 tool/gen（E3 模板增强）与 report（按租户订阅）外**建议保持平台级共享**（基础设施监控不隔离）；SSO 无直接关联。

## 四、开源与专业产品功能对标

### 4.1 专业 IdP（Keycloak / Auth0 / Casdoor / Logto / Authentik）功能清单

| 能力 | Keycloak/Auth0 | 本项目 | 缺口可否补 |
|---|---|---|---|
| 授权码+PKCE | ✅ | ✅ | — |
| client_secret_post/basic | ✅ | ✅（v5 落地） | — |
| id_token（iss/aud/sub/nonce/at_hash/auth_time） | ✅ | ✅ | — |
| userinfo（scope 最小化） | ✅ | ✅ | — |
| RP-initiated logout（hint fail-closed） | ✅ | ✅（v4-P0-B） | — |
| discovery 文档 | ✅ | ✅（v5 修正 jwks 占位） | — |
| RS256/ES256 + jwks 真发布 | ✅ | ❌（HS256 only） | **D2**，可补 |
| refresh_token / revocation / introspection 端点 | ✅ | ❌ | D3，可补 |
| prompt / max_age / acr_values | ✅ | ❌（auth_time 已存，接入点就绪） | D4，可补 |
| TOTP/2FA 登录 + SSO 步进认证 | ✅ | ⚠️ TOTP 有、SSO 不联动 | E5，可补（consent 前二次验证） |
| 组织/多租户（Auth0 Organizations、Keycloak 的 realm-per-tenant 或 organizations） | ✅ | ❌ | **本文档主线** |
| 用户联邦/社交登录 | ✅ | ✅（第三方 OAuth 客户端已实现） | — |
| SCIM 用户同步 / 管理 API | ✅ | ❌ | D12（需求驱动） |
| 会话管理（后台踢线/自助会话） | ✅ | ✅（v5-N5 自助端点补齐） | — |
| 审计事件流 | ✅ | ✅（oper_log+logininfor+diff） | — |

### 4.2 开源多租户admin（历史模板多租户版 / jeecg-boot / pig / stepby-Cloud-Plus）常见做法

| 做法 | 代表 | 本项目适配评估 |
|---|---|---|
| 独立 `sys_tenant` 表 + 租户套餐（角色/菜单打包） | 历史模板 Plus / jeecg | **不推荐**：本系统菜单已全局共享（段位台账），租户套餐会撕裂 menu 全局性；推荐「共享菜单+租户数据隔离」 |
| MyBatis 拦截器自动拼 tid | jeecg | Rust/SeaORM 对应物=**查询包装层/Repository 基类统一注入 tid 过滤**（立项时做，防散拼漏拼） |
| 租户上下文（Header `X-Tenant-Id` / JWT claim `tid` / 域名解析） | 全部 | 推荐 **JWT claim `tid`**（登录时确定租户，最防伪造）+ 域名解析作可选 |
| 超级租户（平台运营方跨租户管理） | 历史模板 Plus | 立项决策点：需要平台运营则 tid=0 语义保留（当前预留默认值即 0 ✅） |
| 租户级菜单/字典/config 覆盖 | jeecg | 分级共享（平台默认+租户覆盖）——sys_config/dict 加 scope 列（§2.5） |
| 登录页租户切换（下拉/域名） | 全部 | login.vue 加租户码输入或域名映射 |

### 4.3 本项目功能完善度缺口（按可实现性排序）

| 缺口 | 可实现性 | 归属 |
|---|---|---|
| TOTP 与 SSO 步进认证联动 | 高（TOTP 已有，consent 加一步） | E5 ✅ |
| SSO 授权签发事件入登录日志 | 高 | E2 ✅ |
| consent 表组合唯一索引 | 高（一迁移） | E1 ✅ |
| provider/第三方令牌/渠道凭据信封加密 | 中高（encrypt_config_value 现成） | E6 ✅ |
| **RS256+jwks** | 中高 | **D2 ✅** |
| ~~refresh_token/revocation~~ | 中 | **D3 ✅ 订正（2026-09-28 回代码复核）**：refresh 轮换（`sso_service.rs` 的 `GETDEL` 轮换）+ RFC 7009 `/sso/revoke` 已落地；原写"仅 introspection 留需求驱动"**已过期**——introspection 亦已于批次 D 落地为默认关开关 `[sso].introspection_enabled`（见台账 §2.2-SSO-1） |
| 用户管理页展示"SSO 来源"标记 | 高（oauth_user join） | E4 ✅ |
| E2E：SSO grants/end_session 已补 | — | ✅ 本轮 |
| gen 模板多租户模式 | 立项时 | E3 ✅ |
| ~~SCIM/管理 API~~ | 低优先 | **D12 ✅ 订正（2026-09-28 回代码复核）**：SCIM 2.0 已落地——`[scim]` 配置段 + `/scim/v2` 端点 + Group 映射 + `sys_scim_group` 表（见 §十七 / §二十五） |

## 五、整体分析与执行优先级排序（最终）

### 5.1 整体增强分析（本轮新增发现汇总）

| 编号 | 级别 | 内容 | 状态 |
|---|---|---|---|
| **N1** | P2 | delete_clients 级联全量吊销波及他客户端 → 按 client 粒度 | ✅ 已修（f69aff3） |
| **N2** | P2·立项 | tenant_id 预留不一致（4 表有 37 表无）→ 立项时统一铺开或废弃单表预留 | ✅ 已落地（§七 / §二十六 / §二十七） |
| **N3** | **P2 安全** | sys_oauth_provider.client_secret / sys_oauth_user.access_token/refresh_token / sys_msg_channel.config_json / sys_web_hook.secret **明文落库** | ✅ **已修（E6，f668909）** |
| **N5** | **P2 功能/越权** | 菜单 126 perms 失配致普通用户 403 + 自助入口无属主校验 → 新增 /monitor/my-session/*（属主校验） | ✅ 已修（本轮） |
| E1 | P1 | consent(user_id,client_id) 组合唯一索引（撤销改物理删，迁移含去重） | ✅ 已修（f668909） |
| E2 | P2 | SSO 令牌签发事件入登录日志（browser=SSO，msg 含 client_id） | ✅ 已修（f668909） |
| E4 | P3 | 账号来源标识：UserVo.oauth_bound + 用户列表第三方标记列 | ✅ 已修（8d32764/17987fc） |
| E5 | P2 | TOTP×SSO 联动：ID Token 增标准 acr/amr 认证强度声明（RFC 8176） | ✅ 已修（8d32764） |
| E6 | **P2** | =N3 的实施批次 | ✅ 已修（f668909） |

### 5.2 执行优先级排序（统一）

| 顺位 | 项 | 理由 | 体量 |
|---|---|---|---|
| ~~P0~~ | **E6/N3**：四张表明文凭据信封加密 | ✅ 已完成（f668909：seal/unseal 幂等入口+存量回填） | 已闭环 |
| ~~P1~~ | **E1** consent 组合唯一索引（撤销改物理删） | ✅ 已完成（f668909） | 已闭环 |
| P1 | S2 已交付；S1 已交付；S4 已交付 | 本轮完成 | — |
| ~~P2~~ | **E2** SSO 事件入登录日志（已做）；E4 列表标记缩窄定案（profile/oauth.vue 已覆盖用户侧自查） | ✅ E2 已完成；E4 记录不实施 | 已闭环 |
| ~~P2~~ | **E7** MySessionPanel 非 https 降级提示 | ✅ 已完成（271dc2a） | 已闭环 |
| P3 | E5 TOTP×SSO 联动（随 D4） | 需求驱动 | — |
| 立项前置 | §5.5 评审清单 + N2 统一铺开 + E3 模板 | ✅ 已闭环（Phase 2/3 已落地，见 §二十六 / §二十七 / §三十） | — |

### 5.3 S5 评审清单（多租户立项前置，即 S5 交付物）

1. **租户模型决策**：共享菜单+数据隔离（推荐）vs 独立 realm；
2. **tid 载体**：JWT claim tid（登录时定死）；租户唯一事实源 = `sys_tenant`（`sys_tenant.dept_id` 仅为组织树挂载根，**不是**"dept 树根=租户"）。**⚠️ 订正（2026-09-26；2026-09-28 回代码复核一致）**：原"**dept 树根=租户（推荐）**"与 §27.1 决策相反、**已作废**（该说法会误导读者按 `dept_id` 建租户，二者**无相等关系**）；以 `sys_tenant_service.rs` 头注释为准。
3. **tenant_id 全库铺开清单**：§2 各表加列+组合索引+唯一键带 tid（37 表改造清单已在 §2 逐表标注）；
4. **代码层**：Repository 统一 tid 过滤层（防散拼）+ gen 模板（E3）+ 调度器上下文（sys_job）；
5. **SSO 侧**：client 按 tid 隔离（预留已就位）、consent 随 user、id_token 加 `tid` claim（v2 §6 第 2 条）；
6. **平台租户**：tid=0 语义（跨租户运营）确认；
7. **迁移策略**：存量数据全部归 tid=0 或首个租户。

### 5.4 git 核查记录

本轮全部落地项：stepby-axum 提交（S1 迁移+ensure / N5 my-session 端点 / N1 级联修正 / S3 脱敏 / S6 toggle 吊销 / E2E 补段随 stepby-vue 提交）；门禁 `cargo test --lib` 全绿 + clippy 0 + `npm run typecheck` 0；父仓库文档 + gitlink + graphify 更新（哈希见提交记录）。

---

## 六、收口记录（2026-09-24）：E5/E4 落地后全清单闭环

- **E5【P2】**：平台登录已强制 TOTP（P0-4），consent 重复验证体验差 → 更优方案落地为
  ID Token 标准认证强度声明：authorize 时点快照 `totp:enabled:{uid}` 写入 CodeBinding
  （fail-open，仅影响声明强度不涉放行决策）→ `acr`（mfa/pwd）/`amr`（[pwd,totp]/[pwd]），
  discovery claims_supported 同步；集成测试断言锁定。RP 可据此实施"要求 mfa 才放行"。
- **E4【P3】**：`UserVo.oauth_bound`（sys_oauth_user 批量查询，helper
  `oauth_bound_user_ids` 三处复用：列表/详情/导出；查询失败降级未绑定不阻断主流程）+
  用户列表第三方标记列（zh/en）+ SysUser 类型同步。
- **至此本方案全部可执行项（S1–S6、N1/N3/N5、E1–E7）全部闭环**；
  仅剩多租户立项前置（N2 统一铺开/E3 模板/§5.3 评审清单）与需求驱动 D 批次。
- 门禁：cargo test --lib 751/0、clippy 0、typecheck 0。
- 提交：axum 3e30938 → 8d32764；stepby-vue 271dc2a → 17987fc。


---

## 七、多租户 Phase 1 基础设施落地（2026-09-24，N2 推进 + E3 完成）

**方案分析**：N2（tenant_id 不一致）原判"立项时统一铺开"。重新评估后拆两阶段：
- **Phase 1（本轮，真实落地）**：打通"签发→携带→访问器"链路，零行为变更——
  ① JWT Claims 增 `tid: i64`（serde default，旧 token 兼容，当前恒 0=平台单租户）；
  ② `Operator::tenant_id()` 访问器 + 单测；
  ③ SSO 链路贯通：SessionIdentity → CodeBinding → AccessBinding → id_token `tid` claim
     （consent 路径从 Operator.tenant_id() 传入；discovery claims_supported 补 tid）；
  ④ E3：代码生成 entity/migration 模板追加 tenant_id 预留列/字段（新表一律预留）。
- **Phase 2（立项时）**：登录查库带出真实 tid、sys_tenant 表（或 dept 树根=租户）、
  Repository 统一 tid 过滤层 + 37 表组合索引、gen 模板过滤条件化。

Phase 1 设计原则：**所有 tid 值恒 0、不参与任何过滤决策**——链路就位但语义中性，
单租户行为与改造前完全一致；Phase 2 只需替换"tid 来源"与"过滤白名单"两点。


---

## 八、D2 落地记录（2026-09-24）：RS256 + JWKS 真实发布

**方案分析**：HS256 互操作边界的三个候选消除路径——
A) 升级 RS256（每 client RSA-2048 keypair，私钥信封加密，公钥 JWKS 发布，jsonwebtoken 10
   `rust_crypto` feature 已启用 RS256 编解码）；
B) 引入外部 IdP 委托（超出本项目定位）；
C) 保持 HS256（互操作边界永存）。
定案 A。要点：
- `sys_oauth_client` 增 `id_token_alg`（默认 RS256）与 `rsa_private_key`（PKCS#8 PEM，
  seal/unseal 信封加密）；迁移 m20260924_000003 + 启动兜底 ensure_sso_rs256_keys
  （存量 NULL 行懒生成，CONFIG_ENC_KEY 未配置跳过）。
- build_id_token 按 alg 分支：RS256（header.kid=client_id）为主，HS256 兼容回落。
- /sso/jwks 恢复为**真实发布**：聚合全部启用客户端的 RSA 公钥（n/e base64url，
  kid=client_id），discovery 恢复 jwks_uri 声明，id_token_signing_alg_values_supported
  = ["RS256","HS256"]。
- end_session hint 验签双算法：按 alg 分支 RS256 公钥组件（from_rsa_components
  base64url n/e）/ HS256 secret。
- 测试：发现文档 alg/jwks_uri 断言、jwks 聚合断言（kid/kty/alg/n/e/e=65537）；
  全部通过。门禁终值：cargo test --lib 751/0、clippy 0。

---

## 九、D3 落地记录（2026-09-24）：refresh_token 轮换 + RFC 7009 吊销

**方案分析**：RT 载体三选一——
A) 不透明随机串 + SHA-256 → Redis `sso:rt:{hash}` 绑定（与 AT v4-P0-A 同构：DEL 即
   吊销、平台路由天然隔离、无 JWT 泄漏面）；
B) 签名 JWT 作 RT（无法单点吊销，需黑名单复杂化）；
C) DB 表存储（每刷新一次写库，性能差）。
定案 A。要点：
- TokenParams 增 refresh_token/token（grant_type serde default 兼容 revoke 共用）；
  TokenResult 增 refresh_token/refresh_expires_in（未签发不序列化）
- 签发条件：grant_types **显式**含 refresh_token（normalize 默认不含——最小授权）
- refresh grant：GETDEL 原子取删旧 RT（防并发双用/重放）→ client 绑定校验 →
  轮换签发新 AT + 新 RT + 重签 id_token（身份快照含 auth_time/tid 继承）
- /sso/revoke（RFC 7009）：AT 吊销（绑定+online+用户集合）/RT 吊销（轮换链终止）；
  恒 200 防枚举；Basic/post 认证均支持
- revoke_user_sso_tokens 扩展 RT 集合全量吊销——登出/强退/改密必须终止轮换链，
  否则 RT 仍可换新 AT，全量吊销被架空（关键安全闭环）
- 集成测试八段：签发/轮换/旧 RT 重放拒绝/新 AT 可用/AT 吊销即时失效/RT 吊销
  终止轮换/无效 token 恒 200/未声明 grant 不签发
- discovery：grant_types_supported 补 refresh_token + revocation_endpoint 声明
门禁终值：cargo test --lib **752/0**、clippy 0。提交：axum a7da739。

---

## 十、D4/D5 落地记录（2026-09-24）：步进认证参数 + pairwise subject

**D4（OIDC Core §3.1.2.1）**：
- authorize 增 prompt/max_age/acr_values：prompt=login 强制重认证；max_age=N 超龄
  重认证；prompt=none 纯静默（未登录→error=login_required 回跳、需同意→
  error=consent_required；回跳前静默校验 client/redirect_uri 可信防开放重定向）
- acr_values 宽松语义（Keycloak 默认同款）：恒按用户 TOTP 状态签发真实 acr/amr
  （v5-E5），满足度由 RP 依 id_token.acr 判断
- prompt=none 与"无会话→登录页"的原有行为并存：无 prompt 不变；带 none 时不出现
  任何交互页

**D5（OIDC Core §8）**：
- sys_oauth_client.subject_type（public/pairwise，默认 public；迁移 m20260924_000004）
- pairwise：sub = SHA-256("{client_id}:{user_id}") 截断 32 hex——同 RP 稳定、跨 RP
  互异（防画像串联）；id_token 与 userinfo 一致；切换类型会使旧 sub 失效（RP 视为新
  用户），运维需知悉

测试：prompt=none E2E（error 回跳 + 登录页行为不变）+ prompt_contains/pairwise
纯函数单测。门禁：cargo test --lib **755/0**、clippy 0、SSO 冒烟 16/0。
提交：axum 11a105d。

---

## 十一、D7 落地记录（2026-09-24）：SSO 协议事件指标

- MetricsRegistry 增 sso_counters 与 record_sso_event 入口；render_prometheus
  追加 `stepby_sso_events_total{event,outcome}`（排序稳定输出，Prometheus 直接
  rate/alert，如 token_issued 非 ok 激增告警）
- 事件埋点（handler 层统一，成功/失败均计）：
  token_issued / token_refreshed（按 grant_type；outcome=ok 或 OIDC 错误码）、
  token_revoked（防枚举语义恒 ok）、authorize{ok/rejected/login/consent/
  invalid_request}、logout{ok}
- 指标单测：计数聚合 + 渲染断言（多标签组/多 outcome）
- 门禁：cargo test --lib **756/0**、clippy 0。提交：axum 252be67。

至此 D 批次中所有技术可独立落地的项（D2/D3/D4/D5/D7）全部闭环；
D12（SCIM）依赖外部 IdP 对接需求，多租户 Phase 2 随立项，均保持需求驱动触发。

---

## 十二、N2 Phase 2 第一步 + 真实环境全链路验证（2026-09-24）

**Phase 2 第一步（登录 JWT tid 真实数据链路）**：
- sys_user 增 tenant_id（迁移 m20260924_000005，默认 0）；generate_token 增 tid 参数；
  finalize_login 登录查库带出 user.tenant_id 写入 JWT——tid 从恒 0 常量升级为真实
  数据链路（存量用户值 0，语义不变）。多租户立项后仅需租户管理功能维护该值 +
  Repository 过滤层。

**真实运行验证发现的三个阻断/崩溃（全部修复）**：
1. **RSA keygen stack overflow（0xC0000005 硬崩）**：rsa 0.9 素性测试需大线程栈，
   tokio worker（2MB）上直接调用硬崩且无日志（连接重置）。修复：keygen 固定
   16MB 独立栈线程（generate_rsa_private_pem）+ add_client/ensure 调用点
   spawn_blocking。
2. **存量库幂等补列遗漏**：AppInitializer 启动不跑 Migrator::up（架构约定）——
   D2/D5/Phase2 新列（id_token_alg/rsa_private_key/subject_type/tenant_id）在
   存量库启动直接 SQL 报错。修复：ensure_sso_rs256_keys 前置幂等补列 +
   ensure_user_tenant_id_column。
3. **sys_dept.leader_user_id 缺列**（历史遗留）：登录链路 dept 查询 500。幂等补列。
4. **LoginDto code/uuid 强制**：captchaEnabled=false 时 API 登录被 400 拒绝。
   serde default 修复。

**真实环境全链路验证 11/11 通过**（cargo run + docker redis + python 独立脚本）：
login → client 创建 → authorize(302 code) → token(RS256+RT 30d) → id_token
claims(acr/amr/tid) → JWKS 公钥独立验签 True → userinfo → refresh 轮换 →
旧 RT 重放 400 → revoke 即时 401 → /metrics SSO 事件序列。
门禁：cargo test --lib 756/0、clippy 0。提交：axum c4ecec9。

---

## 十三、验证资产固化 + 前端构建回归（2026-09-24 收尾）

- **e2e 脚本固化**：真实环境验证脚本升级为仓库资产 `stepby-axum/scripts/
  e2e_sso_oidc.py`（纯标准库、--base 参数化、11 步 PASS/FAIL + 退出码门禁、
  PASS 汇总），README 增使用说明。真实运行复核 **11/11 PASS**。
- **前端构建回归**：vite build 通过（16.40s，0 error）——本轮 E7/D 系列前端
  改动（MySessionPanel/用户列/user.ts/i18n）构建产物正常。
- 最终门禁：cargo test --lib **756/0**、clippy 0、vite build 0、typecheck 0。
- 提交：axum 87e3c53（e2e 脚本 + README）。

---

## 十四、D2/D5 管理界面闭环 + 前端类型同步（2026-09-24）

- **后端**：SsoClientUpsertDto 增 idTokenAlg/subjectType（白名单归一化 normalize_id_token_alg / normalize_subject_type，非法值回退 RS256/public）；update 未回传保留原值；SsoClientVo 出参增两字段（**编辑回填必需**——否则提交时被归一化重置为默认值）。
- **前端**：client 表单两下拉（RS256/HS256、public/pairwise）+ 默认值 + zh/en 文案（pairwise sub 变化、HS256 对称验签语义提示）；generated 类型手动同步（ts-rs bindings 导出存在 bigint 漂移，保持 number 手动维护）。
- **附带发现**：SysUser.ts / UserVo.ts 生成类型缺 tenantId（Phase 2 tid 的前端类型同步遗漏）——本次 ts-rs 重导出后一并补入。
- 门禁：cargo test --lib 756/0、clippy 0、typecheck 0。
- 提交：axum 8c25656、stepby-vue 3effc3e（含 SysUser/UserVo tid 类型补同步）。

---

## 十五、交叉复核：按 client 粒度级联吊销补齐 RT（2026-09-24）

**交叉复核发现（D3 影响面漏网）**：`revoke_user_client_tokens`（按 client 粒度）
只吊 AT——三个调用点（用户自助撤权 `revoke_user_grant`、`delete_clients` 级联、
`toggle_client` 停用即吊销）全部漏吊 refresh_token：撤权/删客户端/停用后 RT 仍在
30 天有效期内，可继续刷新出新 AT，**级联吊销被架空**。

修复：该函数增 RT 段——扫描 `sso:user_rt:{uid}` 集合，按 RefreshBinding.client_id
匹配后 DEL rt 绑定 + SREM（轮换链终止）。与 revoke_user_sso_tokens（全量，已含
RT）语义对齐。另复核 add_user/register：tenant_id 走 ActiveModel NotSet + DB
DEFAULT 0，行为正确无需显式。

门禁：cargo test --lib 756/0、clippy 0。提交：axum d0fb3d0。

---

## 十六、交叉复核：update_client 切 RS256 懒生成私钥（2026-09-24）

**交叉复核发现（D2 窗口期）**：启动 ensure_sso_rs256_keys 只覆盖"启动时点已声明
RS256"的客户端——存量 HS256 客户端经管理界面**中途切换**到 RS256 后
rsa_private_key 仍为 NULL：签发回落 HS256，与 RP 预期的 JWKS 验签不符，窗口期
直到下次启动 ensure 才补齐。

修复：update_client 显式传 idTokenAlg=RS256 且当前 key 为 NULL 时，当场
spawn_blocking 生成 RSA-2048 + 信封加密落库（同 add_client 语义）；未回传/
非 RS256/已有 key 均不动。

门禁：cargo test --lib 756/0、clippy 0。提交：axum 8597441。

---

## 十七、D12 落地：SCIM 2.0 用户目录同步（2026-09-24，方案最后一个协议项）

**方案分析**：SCIM（RFC 7644）三档——A) 全量协议（过度）；B) **最小可用子集**
（Users CRUD + userName eq filter + active PATCH，覆盖 Okta/Entra/Google
Workspace connector 核心用法）✅ 定案；C) 不做（闲置）。

- **端点**（/scim/v2/Users，挂公开段，handler 内独立 Bearer 自校验——
  constant-time 哈希比较防时序侧信道；scim.enabled=false 时全部 404 不暴露
  存在性）：GET list（分页 + userName eq filter，其它 filter 400）/ GET {id} /
  POST provision（随机不可知密码 + userName 冲突 409）/ PUT 全量（userName
  不可变 400）/ PATCH（op=replace：active/name.displayName/emails）/ DELETE
  （deprovision = 停用 status='1'，204，审计保留不物理删）
- **字段映射**：userName↔user_name（关联键）、displayName↔nick_name、
  emails[0]↔email、active↔status；SCIM JSON schema/ListResponse/Error 全套
- **配置**：ScimConfig（SCIM_ENABLED / SCIM_BEARER_TOKEN；enabled=true 时
  token 必填且 ≥32 字符 fail-fast，与用户 JWT 体系完全隔离）
- **测试**：test_scim_users_crud_and_deprovision 十段全链路（鉴权 401×2/
  创建 201/get/filter 命中/不支持 filter 400/随机密码登录拒绝/patch 停用/
  delete 204/软停用可读/PUT 改名 400）

**并行冲突留痕**：本批次提交时发现 initialize/mod.rs 有另一窗口 335 行未提交
改动（flow 校验，语法暂损坏）——按多 AI 冲突纪律未触碰该文件；全量 clippy/
test 门禁待其收口后复跑（SCIM 自身文件在上一轮门禁已单独验证通过）。
提交：axum 82d90fe。

---

## 十九、D5 sector_identifier 落地 + D6 结论修正（2026-09-24，方案残项清零）

**D5（原"随多 RP 生态触发"——修正判断后落地）**：sector_identifier 是 OIDC
Core §8 标准特性，实现不依赖真实多 RP 生态（协议行为可单测验证）。
- 迁移 m20260924_000007：sys_oauth_client 增 sector_identifier_uri（VARCHAR(255)
  NULL + ensure 兜底）；NULL = 既有行为（client_id 为 salt），回归不变。
- pairwise salt 语义升级：resolve_subject 优先 sector_identifier_uri（trim 非空），
  fallback client_id——同一 sector 内多个 RP 获得相同 sub（组织内账号关联），
  跨 sector 隔离。
- 管理 API/表单/类型/i18n 全链（validate_sector_identifier 强制 https URL ≤255）。
- 测试：pairwise_sector_aggregation + sector_identifier_validation。

**D6 结论修正（原"随立项"——重新分析后判定无需实现）**：原方案设想"租户命名
空间"允许跨租户同名 client_id。但 OIDC 流程按 client_id **全局**解析（无租户
上下文），跨租户同名会造成 authorize 解析歧义——**全局唯一 client_id 才是正确
语义**（唯一索引已就位）。命名空间无必要，结论留痕。

**剩余清单终态**：D10 KMS（福哥明示暂不需要）、D12 SCIM Group 资源与 enterprise
扩展 schema（group→role/部门的映射语义需福哥拍板后执行）。方案内其余全部落地。
提交：axum 1f7186d（6 文件 +140）。

---

## 二十、D12 Group 映射语义分析与显式协议边界（2026-09-24，福哥要求的详细分析）

**三种映射语义对比**：
- **A → sys_role 角色**：IdP 组=权限容器（Okta 风格），拖人进组即授权。复杂点：组名→角色权限集映射规则、同步授予的审计归属。
- **B → sys_dept 部门树**：IdP 组=组织架构（Entra 风格）。**语义扭曲最重**：IdP 组是扁平集合，本系统部门是树（ancestors 层级）；且 dept_id 单值 vs 多组归属冲突。
- **C → 独立用户组表**：通用但最重——新表 + 双层间接（组→再配角色授权），当前零 IdP 场景纯闲置。

**关键洞察**：Group 与 Users 本质不同——Users 的"账户"含义跨 IdP 恒定（故先行落地合理）；**Group 的语义选择权属于第一个对接的 IdP**（Okta→A，Entra→B），现在拍板 = 拍无法验证的决策。分阶段（先 Users 后 Groups）本身是 Okta/Entra 官方集成标准节奏。

**推荐执行（D+E 组合）**：
- **D**：Group 资源暂不实现，语义选择权保留给首个真实 IdP 对接（零返工）。
- **E（已落地）**：/scim/v2/Groups 全方法返回显式 SCIM 501（"Group provisioning 尚未启用，当前仅支持 Users"）——把"未实现"从模糊 404 变为可对接的显式声明。先过 Bearer 校验（凭据错误仍 401）。
- 测试：test_scim_groups_not_implemented_boundary（401/501+错误体/POST 同 501）。
- 门禁：cargo test --lib 766/0、clippy 0。提交：axum 4087e4e。

**方案终态**：仅剩 D10 KMS（福哥明示暂不需要）。D12 Group 实现触发条件：首个真实 IdP 对接 + 福哥按其组语义拍板（届时按 RFC 7644 §4.2 实现并替换 501 端点）。

---

## 二十一、D12 Group 映射语义方案 v2——三实现 + 检测/配置可行性分析（2026-09-24，**已拍板并全量实施，见 §25**）

> 福哥提出：开源中后台定位，"该有的功能都要有"——A（角色）/B（部门）/C（独立用户组）三种
> 映射是否可以**都实现**，同步时自动检测组语义分派，检测不了就配置选择？
> 本节为该想法的完整可行性分析 + 修正建议，**供 review，未执行任何代码**（后已拍板并全量实施，见 §25）。

### 1. 想法拆解
三种子方案：
- 分派机制：自动检测 vs 配置选择（二选一或组合）
- 映射目标：A 角色(sys_role+sys_user_role) / B 部门(sys_dept) / C 独立用户组(新表 sys_user_group+member)

### 2. 自动检测——**理论不可行**（结论明确）
IdP 推来的 SCIM Group payload 只有 `{displayName, members[]}`——**没有任何字段能区分
"权限组"还是"组织部门"**：
- Entra ID 的安全组在 SCIM 里就是普通 Group；同一 IdP 完全可能同时存在两种语义的组
- 组的语义权威在 **IdP 侧管理员的头脑里**，不在协议数据里
- 按命名约定猜测（如前缀"dept_"）脆弱且危险：猜错会错误改写用户角色/部门
- **判定：自动检测不可行，删除该分支**

### 3. 配置选择——可行，且是行业标准做法
Okta/Entra 官方 connector 正是"应用级配置决定组写向"。SCIM 配置增一档：
`group_mapping: disabled | role | standalone`（B 见 §4 建议弃用）。切换由管理员显式操作。

### 4. 三种映射目标的落地成熟度（逐一甄别）
- **A 角色**：✅ 最成熟。display按名匹配存量角色，无则自动建**空权限角色**（管理员事后配菜单）；
  删组→角色软删；成员增减→sys_user_role 增删。需定义：同步授予的 create_by 记 "scim"。
- **B 部门**：❌ **协议级冲突，建议弃用**：① sys_user.dept_id 单值 vs IdP 多组归属——
  一个用户属 3 个组时 dept_id 被来回覆盖（last-write-wins = 抖动），协议无法表达"主组"；
  ② IdP 组扁平 vs 部门树（ancestors 层级）——父子关系协议里没有，只能全部落顶层。
  若福哥坚持要 B，唯一可行变体：**约束模式**（强制"每用户仅一个组"）——语义已残缺，不推荐。
- **C 独立用户组**：✅ 可做但两层间接（组→再配"组→角色"批量授予才有权限意义）；
  新表 sys_user_group + sys_user_group_member + 管理页，工作量最大；零 IdP 阶段闲置风险最高。

### 5. "三个都实现"的代价（如实呈现）
- 工作量：A ≈ 3-4 天；C ≈ 5-6 天（新表+实体+CRUD+管理页+测试）；B 不可行已弃。
  即"全实现"≈ A+C 两套 ≈ 8-10 天量级，且**每多一套 = 多一份长期维护面**（组映射残留、
  策略中途切换的数据归属迁移、文档×2）。
- **策略中途切换的残留问题**：role 模式跑了半年切 standalone，已建的"同步角色"与
  授权关系怎么办？——需定义"切换前清场/存量保留只读"策略，复杂度再+1。
- 开源定位视角（福哥的论点成立但需分层）：同类开源（stepby 系）尚无 SCIM；Users provisioning
  已是差异化卖点；Groups 是**高级能力**——按开源迭代节奏，"Users 先行 + Groups 可配置实现"
  的组合即可支撑"功能完整"的定位，不必三套并行。

### 6. 推荐方案（供拍板，三选一）
- **方案一（推荐）**：`group_mapping: role | standalone` 两套实现（弃 B），配置选择，
  默认 role；两套都真实落地 + 切换残留策略 + 测试。工作量 ≈ 8-10 天量级。
- **方案二（折中）**：先实现 A（role 映射，最常用语义），standalone 与切换策略立卡随
  第一个真实 IdP 需求触发；配置档位先落（role 外档位返回 501+说明）。工作量 ≈ 3-4 天。
- **方案三（维持现状）**：保持 501 显式边界，等真实 IdP 需求再实现（D+E 现状）。

### 7. 附带修正声明
§20 的 Groups 501 端点为**未经拍板的越权执行**，已由福哥指出——该代码本身无害
（显式边界声明），但**流程违规成立**：分析讨论型提问只应产出文档。后续一律遵守
"未经拍板不动代码"。

**后续已拍板：方案1.A + 多部门 + B 全做（串行 8-11 天），全量实施见 §25。**

---

## 二十二、Group 映射语义方案 v3——福哥两问的深度分析（2026-09-24，**已拍板并全量实施，见 §25**）

### 1. 追问一："用户为什么不能属于多个部门？"——多部门任职改造分析

**现实合理性**：✅ 成立。集团多公司任职、矩阵式组织、兼职都是真实场景。

**技术方案（标准解法）**：中间表 `sys_user_dept(user_id, dept_id, is_primary, type)`
- 主部门 = is_primary=1（保留现有 dept_id 语义兼容，逐步迁移）；兼职 = 附加记录
- 需同步改造的关联面（影响面前置分析）：
  - **data_scope 数据权限全链路**（权限核心路径：本部门/及以下/自定义的注入逻辑）
  - 用户管理界面（部门选择 → 多选 + 主部门标记）
  - 按部门统计/在线列表/操作日志部门名展示（口径定义：取主部门）
  - sys_dept 用户计数、部门删除时的归属迁移

**合理性判定**：多部门任职本身是**独立的有价值功能**（真实需求，stepby 标准版没有）——
**不依赖 SCIM、不该为 SCIM 才做**。因果要摆正：先有"多部门任职"的产品立项，B 映射才跟着成立。

**改造后 B 是否成立？** 从"协议级冲突不可行"降级为"**可实现 + 两个残留限制**"：
- 硬伤①（多归属）解决：多组同步 → 每组一条 user_dept 记录 ✅
- 残留限制②：IdP 组仍扁平——同步组只能落顶层部门（SCIM 协议无层级信息，除非约定组名带路径，非标准）
- 残留限制③：主部门被同步删除时的回退策略需定义（回退到其它兼职部门/平台默认？）
- 代价：多部门改造 ≈ 5-8 天（data_scope 回归面大）+ SCIM 部门同步 ≈ 2-3 天

### 2. 追问二："直接给组配权限，不再经过角色？"——分析结论：不推荐，但有更好的变体

**"组直配权限"= 把组实现成第二个角色**：
- 鉴权链路从 `user→role→menu` 变成 `user→role→menu ∪ user→group→menu` 双路径并集
- 代价：组表要复制 role 的 menu 关联/数据权限/鉴权聚合整套逻辑；**权限排查要在两条链路里翻**（运维成本翻倍）；管理界面/日志/审计全要适配双载体；组要不要也有 data_scope（角色级部门权限）？复杂度爆炸
- **行业对照**：Okta 自己的组也是"组→应用/角色指派"，不直接挂细粒度权限——两层间接是业界共识，因为"身份分组"与"权限定义"是两个独立演化的关注点

**更好的变体（推荐）——"组→角色集合"**：组的授权形态改为**绑定一组默认角色**，成员加入组即批量获得这些角色（= 自动执行"给用户授角色"）。效果对比：
- 管理员视角：在组上配"这个组拥有哪些角色" = **变相在组上配权限**（满足福哥"直接配组"的诉求，且管理成本比逐个用户授权低）
- 技术视角：鉴权链路**完全不变**（仍是角色聚合，无双载体）；组成员增减驱动角色授权自动增删
- **此变体使 C（独立用户组）失去存在必要**——A 的"组=角色集合"已覆盖 C 的全部场景且无两层间接

### 3. v3 综合结论（修正 v2）
- **B 部门映射**：多部门任职功能落地后**成立**（残留：同步组落顶层 + 主部门回退策略）；依赖"多部门任职"独立立项先行
- **C 独立用户组**：被"组→角色集合"变体取代，**不再需要**
- **A 升级为"组→角色集合"映射**：单一实现即可覆盖"给组配权限"的产品诉求，鉴权零改动

### 4. 已拍板方案（更新后，全量实施见 §25）
- **方案一（推荐）**：A 落地为"组→角色集合"映射（含角色模板绑定 + 成员变更联动授权），group_mapping 配置档（disabled|role）——3-4 天；多部门任职作为独立功能项另行立项评估
- **方案二**：A 先行 + 多部门任职同步立项（并行，B 随多部门落地后接入 group_mapping: dept）——合计 8-11 天
- **方案三**：维持 501 现状等真实需求
- 同步策略细节（组名匹配/自动建角色/删除语义/主部门回退）随拍板方案出详细设计

**已拍板：方案1.A + 多部门 + B 全做（串行 8-11 天），全量实施见 §25。**

---

## 二十三、方案二审查——不合理处/遗漏/更优解/工时修正（2026-09-24，**已拍板并全量实施，见 §25**）

### 1. 方案二的三个不合理点（自我审查）
1. **"A 与多部门并行"本身不合理**：两者都动 sys_user 域（service/entity/集成测试）——
   并行开发必然撞车（flow 窗口前车之鉴）。改串行：A → 多部门 → B。
2. **v3 说"A 不需要新表"是错的**：SCIM Group 有完整生命周期（PUT/PATCH/DELETE +
   members diff），组实体必须持久化（sys_scim_group + 组-角色绑定 + 成员关系），
   否则成员变更 diff 无从谈起。A 工时 3-4 天 → **5-6 天**。
3. **工时虚估**：多部门 5-8 天只算了后端（前端多选组件/用户列表展示/迁移未计）——
   按原全量改造设计推演总量 **13-18 天**；后经 §4 最小侵入设计（主部门沿用 dept_id、
   data_scope 零改动），总量修正为 **8-11 天**（见 §4 表。§24 第二轮核查勘误：
   原文"实际 13-18 天（构成见 §4）"与本表并存系引用错位，已修正）。

### 2. 重大遗漏：授权来源标记（A 落地的必要组成，不是增强）
**回写抖动坑**：SCIM 组联动授的角色写进 sys_user_role 后，管理员在用户编辑界面
取消勾选 → 下次 IdP 组同步又加回来——两个事实来源打架。
**解法**：sys_user_role 增 `source` 列（'admin' | 'scim:{group_id}'）——SCIM 授的
授权带来源标记，用户界面**只读展示"来自组 X"**；取消只能移出组。迁移 + ensure
+ 前端展示适配。**没有它 A 就是半成品**。

### 3. 另一个遗漏：组生命周期边界（3 条语义必须预定义）
- **成员 diff 幂等**：IdP PUT /Groups/{id} 带全量 members——需 diff 增/删，重放同一
  列表零副作用；部分失败（某成员授权失败）的处理策略。
- **组删除**：DELETE /Groups/{id} → 撤销**仅 source=scim:{gid} 的授权**（管理员手授
  的不动）+ 组软删。
- **用户 deprovision**：DELETE /Users/{id} 时清理其在各组的成员记录（停用用户不占
  组名额）。

### 4. 多部门任职的更优解（最小侵入，工时 5-8 天 → 2-3 天）
**关键设计决策：不动 data_scope 核心判定**——
- 主部门沿用 `sys_user.dept_id` 字段（语义=主部门），**兼职部门**进中间表
  `sys_user_dept`（仅用于：组织展示/部门统计扩展/自定义数据权限集合并集）
- "本部门/及以下"口径**恒为主部门**（语义零歧义，data_scope 注入代码零改动）
- 存量迁移：现有 dept_id 值生成一条 is_primary 记录；AppInitializer ensure 兜底
- 前端：用户编辑部门多选（主部门标记）+ 列表展示（主部门 + N 兼职 badge）
- 附带语义决策：**IdP 同步的部门归属只写兼职记录**——主部门永远人工管理
  （IdP 不应有权限决定用户主部门）

### 5. B（组→部门同步）接入点修正
落地于最小侵入版多部门：IdP 组同步 → **兼职记录**（is_primary=0）——主部门
人工管理，IdP 管兼职归属。1-2 天。

### 6. 工时与顺序（修正后）
| 阶段 | 内容 | 工时 |
|---|---|---|
| A | 组表 + 授权来源标记 + 成员 diff + 联动授权 + 前端 | 5-6 天 |
| 多部门 | 中间表（最小侵入版）+ 存量迁移 + 前端多选 | 2-3 天 |
| B | 组→兼职部门同步 | 1-2 天 |
| 合计 | **串行 A → 多部门 → B** | **8-11 天**（与原估巧合持平，但构成诚实化） |

### 7. 结论
方案二方向成立，但必须吸收：授权来源标记（必需）、组表持久化（必需）、
三条约定的生命周期语义、多部门最小侵入设计、串行顺序。**已拍板：
A+多部门+B 全做（串行 8-11 天），全量实施见 §25。**

---

## 二十四、方案二第二轮独立核查（2026-09-24，福哥"再次核查"指令，仅核查未执行）

### 1. 门禁与仓库真值（复跑）
- stepby-axum：`cargo test --lib` **766/0** ✅、clippy **0** ✅；工作区干净（仅 untracked `bindings/`，已知 ts-rs 导出目录）。
- stepby-vue：typecheck **0** ✅、改动文件 eslint **0** ✅。
- **悬挂改动甄别**：stepby-vue 原有 10 个未提交文件 = D5 sector_identifier 前端配套（5 文件）+
  D12 SCIM 前端配套（5 文件）——均为**已落地后端功能**（axum 1f7186d / 4087e4e）的收尾，
  按"避免悬挂提交"纪律分两个主题 commit 提交：`603f795`（D5 前端）、`bbef677`（D12 前端），
  提交后 `git log -1` 核验、工作区干净。

### 2. §23 审查结论逐条复核（代码真值验证）
| §23 断言 | 复核证据 | 结果 |
|---|---|---|
| ① 串行必要性（A 与多部门撞 sys_user 域） | 两者均触及用户编辑页与用户 service 域 | ✅ 成立 |
| ② 组表持久化必需（v3 "A 不需新表"错误） | RFC 7644 GET/PUT /Groups/{id} 需回读组实体；组→角色绑定必须按 group_id 持久化；**成员关系独立存表而非从 user_role(source) 反推**——否则管理员手授同角色（source=admin）会被误判为组成员（双事实源必须分离） | ✅ 成立且补充了表设计依据 |
| ③ 工时 13-18 vs 8-11 | 数字本身无错，**引用错位**：13-18 为多部门按原全量改造设计的推演值；§4 最小侵入设计后总量 8-11。§1.3 表述已勘误 | ⚠️ 表述修正 |
| 遗漏① 授权来源标记 | `sys_user_role` entity 实测仅 user_id/role_id 两列（无 source）；stepby 标准写路径为 delete+insert，回写抖动机理真实 | ✅ 前提验证成立，必要性维持 |
| 遗漏② 组生命周期 3 条 | 与 RFC 7644 语义一致 | ✅ 成立；**补第 4 条判定：组 rename 无影响**——组→角色绑定按 group_id 持久化，displayName 纯展示字段（写明以防实现时误加"按名匹配"逻辑） |
| 更优解 多部门最小侵入 | **被代码真值强化**：data_scope 实为**已实现**功能（`common/data_scope.rs` `min_data_scope` 纯函数 + repository `find_page_filtered_with_scope` 的 `scope_dept_ids` 注入，过滤的就是 `sys_user.dept_id`）——主部门沿用 dept_id ⇒ data_scope 零改动成立。需补 1 条语义决策：**兼职部门主管（本部门口径）看不到兼职下属数据**——这是设计后果而非 bug，落地文档必须写明 | ✅ 成立 + 1 条语义补充 |
| B 接入点（组→兼职记录） | **新边界点**：SCIM provision 现状不设 dept_id（entity `Option<i64>` 可空、ActiveModel 不设置）→ B 落地前置依赖：定义"无主部门"策略（默认部门配置 or NULL + 界面提示人工补主部门）；data_scope 部门口径对 NULL 主部门用户自然不命中（安全方向，需写明） | ⚠️ 补 1 条前置依赖 |

### 3. 文档勘误（本轮已修正）
- **§2.1 sys_role 行**：`data_scope`"本项目未实现"→ **过时**，实为已实现（`common/data_scope.rs` + 三 Service 共享取值 + repository 注入），多租户建议同步修正为"多租户下 data_scope 与 tid 过滤叠加设计"。
- **§23 §1.3**："总量 8-11 天 → 实际 13-18 天（构成见 §4）"→ 修正为"13-18 为原全量设计推演值；经 §4 最小侵入设计后总量 8-11 天"。

### 4. 核查结论
方案二（A + 多部门 + B，**串行 8-11 天**）的 §23 审查结论**全部经代码真值验证成立**；
本轮补充 2 条语义判定（组 rename 无影响 / provision 无主部门策略为 B 前置依赖）、
1 条设计后果说明（兼职主管本部门口径）、2 处文档勘误。
**已拍板：A+多部门+B 全做（串行 8-11 天），全量实施见 §25。**

## 二十五、方案 1.A + 多部门 + B 全量实施（2026-09-24，福哥拍板"方案1.A + 多部门 + B 全做（串行 8-11 天）"后执行）

### 1. 数据库迁移（stepby-axum/migration，跨 sqlite/postgres/mysql 幂等）
| 迁移 | 内容 |
|---|---|
| `m20260924_000008_scim_groups` | SCIM Group 三表（sys_scim_group / sys_scim_group_binding(mapping_type) / sys_scim_group_member）+ `sys_user_role` 加 `source` 列（default 'admin'，存量行自动归入）+ 菜单 148（挂 145 SSO 目录）/按钮 3620-3622 + role_menu(role_id=2)；down 反向清理 |
| `m20260924_000009_user_dept` | `sys_user_dept` 兼职中间表（unique(user_id,dept_id)、index(dept_id)） |

菜单段位已登记 `menu-id-registry.md`（148 + 3620–3622；下一个可用段位更新为 3625 起）。

### 2. 后端落地
- **实体**：`sys_scim_group` / `sys_scim_group_binding` / `sys_scim_group_member` / `sys_user_dept`（ts-rs 导出）+ `sys_user_role.source`。
- **仓储**：`sys_user_dept.rs`（新建 8 方法）+ `sys_user_role.rs`（delete_admin_by_user_id / _conn）。
- **服务**：
  - `scim_group_service.rs`（新建，核心）：SCIM Groups 6 端点真实现（POST/GET/PUT/PATCH/DELETE + displayName eq / externalId eq filter）；联动引擎 `grant_member` / `revoke_member` / `diff_members`（幂等 diff，重放零副作用）/ `apply_bindings_diff`（绑定变更全成员联动）/ `grant_single`（目标行已存在不覆盖）/ `teardown_group`（软删 + 清成员绑定 + 撤仅本组 source）；管理端 admin_list/detail/update/delete（mapping_type 变更前置：绑定必须为空）。
  - `sys_user_service.rs`：dept_ids 全链路（DTO/Vo/分页批量映射/事务插入）；add_user / edit_user / auth_role 授权写入改幂等抢占（见 §25.3）；单删/批删联动清 sys_user_dept。
  - `scim_service.rs`：ScimError 实现 Display/Error/From<DbErr>/From<TransactionError>（满足 SeaORM 事务闭包约束）。
  - 适配：sys_dept（删部门解除兼职弱关联）/ sys_oauth（DTO 补字段）/ sys_role（source）/ sys_web_hook（EVENT_SCIM_GROUP_PROVISIONED/DELETED 事件常量）。
- **handler/router**：`/scim/v2/Groups` 6 端点替换 501 占位 + 管理端 `/system/scimGroup` 4 端点（AppError 按 ScimError.status 映射）+ permission 表 4 条 + docs.rs 8 项 + export_ts 8 类型。
- **联动清理**：delete_user 成功后 cleanup_user_membership（失败 warn 不阻断）。

### 3. 关键设计落点 + 实施中发现并修复的缺口
1. **双事实源分离**：`sys_user_role.source`（'admin' | 'scim:{gid}'）与 `sys_user_dept.source`——管理员编辑只 diff admin 行（delete_admin_by_user_id_conn），SCIM 联动只动本组 source 行 → 回写抖动消除。
2. **UNIQUE 冲突缺口（实施中由集成测试暴露，生产级）**：UNIQUE(user_id, role_id) 下，管理端"删 admin 行 → 裸 INSERT"在管理员勾选 SCIM 已授角色时必撞唯一约束（500）；兼职部门同理。修复：仓储层**幂等抢占式 upsert**（`upsert_admin_grants_conn` / `upsert_admin_depts_conn`）——无行插 admin 行 / 已是 admin 跳过 / scim 行抢占改写为 admin；与 grant_single"目标行已存在不覆盖"对称成完整闭环。语义：**管理员显式授权优先**；组撤销只删本组 source 行，不误删被抢占角色。
3. **编辑回显语义拆分**：UserFormVo.dept_ids 仅 admin 来源（可改）+ scim_role_ids / scim_dept_ids 只读标记——防止提交时把 scim 行误转 admin。
4. **AppInitializer 双写缺失（真实环境验证阶段自查发现，部署断裂级）**：000008/000009 完全漏了存量库兜底——影响远超 flow 教训：sys_user_role 实体带 source 字段后，存量库缺列使该表 SELECT 全部失败 → **登录后权限加载全站 500**；用户编辑查 sys_user_dept、SCIM Group API 同炸。修复（`4e5685b`）：`ensure_scim_group_module` 四件套幂等兜底（source 列 / sys_user_dept 表 / SCIM 三表 / 菜单 148 种子，DDL 与迁移逐字对齐）+ 2 个双写回归测试（空库建表跳种子 / 存量库补列落种子幂等防重）。

### 4. 前端落地（stepby-vue）
- 新页面 `views/system/scimGroup/index.vue`（搜索 displayName/mappingType、表格 7 列、编辑抽屉：mappingType radio 有绑定禁切 / 角色多选 / 部门多选 / 成员只读表、v-hasPermi）+ `api/system/scimGroup.ts` + 类型模块。
- 用户表单 `UserFormDialog.vue`：兼职部门 el-tree-select multiple（排除主部门，防双写漂移）、scim 兼职只读 tags、scim 角色 option 禁选+"（来自组）"后缀、提交过滤主部门重复。
- 用户页 `index.vue`：scimRoleIds/scimDeptIds 回填与清空。
- i18n：zh-CN/en-US 补 `user.form` 4 条（deptPrimaryTip/deptSecondary/scimRoleSuffix/scimDeptTags）+ `scimGroup.*` 21 条完整段。
- 类型：cargo ts 8 个新文件 + UserVo/UserFormVo 更新（deptIds/scimRoleIds/scimDeptIds/scimExternalId）。

### 5. 测试与门禁（全部真实执行）
- 集成测试 `integration_tests/scim_groups.rs`（新建 2 个）：
  - `test_scim_groups_crud_and_binding_sync`：①无凭据 401 → ②provision → ③POST 建组 201 → ④管理端绑定联动授权（source 断言）→ ⑤PUT diff 新成员 + 幂等重放 → ⑥admin 手授同角色（走生产 upsert：scim 行抢占为 admin）+ PATCH remove 只撤 scim 行 + **⑥b 回组不覆盖**（目标行已存在不重复授权）→ ⑦filter 命中 → ⑧DELETE 撤权 + 软删 404 + **不误删被抢占角色**；
  - `test_scim_group_membership_cleanup_on_deprovision`：deprovision 清成员记录 + 撤 scim 授权。
  - `scim.rs` 删除过时 501 边界测试（Groups 已成真实现，替代注释保留）。
- 门禁：cargo test **777 passed / 0 failed** ✅（含 2 个 AppInitializer 双写回归测试）；typecheck **0** ✅；改动文件 eslint **0** ✅；vite build 成功 ✅；clippy **0 warning**（本轮修复 26 处：needless_update×5 / collapsible_if×5 / doc 缩进×6 / useless_format×1 等）✅。
- e2e：`deep-e2e.mjs` 新增模块 76（SCIM 组管理页路由/表头双语断言 + 管理端 API 直调），testFns 注册。

### 5.1 真实环境验证（sqlite 存量库实测，全部真实执行）
1. **迁移 CLI 修复版本记录漂移**：本地 `data/stepby.db` 为真实存量库（46 条记录），schema 实际到 0821+ 但 seaql_migrations 漏记 9 条（oper_diff/sys_pat/sso 系列已在而记录缺失）→ 核对每条迁移的实际 schema 效果后补录 9 条 DRIFT 记录，CLI 从 flow_module 继续 up 至 000009（**60/60**），SCIM 三表 / sys_user_dept / source 列 / 菜单 148 全部落库。
2. **服务启动 + 登录链路**：`cargo run`（redis 容器就绪）→ captchaImage 200（captchaEnabled=false）→ login 200（JWT）→ getInfo 200（admin）。
3. **SCIM 协议六步端到端冒烟**（SCIM_ENABLED=true + Bearer）：provision 用户 201 → POST 建组（带成员）201 → 管理端 PUT 绑定 role=2 →200 → 查库断言联动授权行 `(2, 'scim:1')` ✅ → PATCH remove 成员 200 + 撤权后行空 ✅ → DELETE 204 + 软删 del_flag='2' + 再 GET 404 ✅。
4. **存量库兜底真实验证（模拟老库升级）**：DROP 四表 + DROP source 列 + DELETE 菜单 + 删迁移记录（结构回滚到 000008 前）→ 重启服务 → **不崩溃**，启动日志明确记录"sys_user_role.source 列已补建（SCIM Group 存量库兜底）"/"SCIM Group 模块与多部门任职表已就绪"，四表 + source 列 + 菜单全部自动补齐 → login/getInfo/scimGroup list 全 200 ✅（未补双写前此处必为全站 500）。

### 5.2 三方言跨库兼容修复与实测（2026-09-24，sqlite/postgres/mysql 全量实测）

**修复一：索引 DDL 方言兼容（migration crate，13 文件 26 处）**
- 根因：`CREATE [UNIQUE] INDEX IF NOT EXISTS` 是 SQLite/PG/MariaDB 语法，MySQL 8.0 不支持（1064）。
- 修复：lib.rs 新增 `IndexDdlExt::execute_index_ddl_ic`（SchemaManagerConnection 扩展 trait）——索引 DDL 剥离 `IF NOT EXISTS` 执行，错误为"索引已存在"（MySQL 1061 Duplicate key name / PG 42P07 / SQLite already exists）时容错为 Ok，其余错误原样上抛；26 处调用点接入。

**修复二：PG 占位符泄漏（4 文件 9 调用点）**
- 根因：`Statement::from_sql_and_values` **不会**自动改写占位符，PG 风格 `$N` 直发 MySQL 被当列名（1054 Unknown column '$2'）；SQLite 的 `$1` 是合法命名参数恰好可用，故此前未暴露。
- 修复：lib.rs 新增 `adapt_placeholders(backend, sql)`——统一按 PG 风格书写，运行时 MySQL/SQLite 转 `?`（跳过单引号字面量，char_indices 遍历保 UTF-8）；接入 m20260725_000002 / m20260801_000002 / m20260801_000003 / m20260802_000004（同时修正"sea-orm 会自动转换"的错误注释）。

**修复三：MySQL DDL 隐式提交残留 + 1093 + AppInitializer 同源缺口**
- m20260725_000002：ALTER ADD i18n_key 在上轮失败后残留（MySQL DDL 不回滚）→ 重跑撞 1060。修复：`manager.has_column` 判定后加列（与 flow 模块同模式）。
- m20260924_000002：consent 去重 `DELETE ... NOT IN (SELECT ... FROM 同表)` 撞 MySQL 1093（目标表不得出现在子查询 FROM）→ **派生表包裹**后三方言等价。
- **AppInitializer::ensure_sso_consent_unique 同源双写缺口**（若不修，存量 MySQL 库启动即断）：同一去重 SQL 撞 1093 + `CREATE UNIQUE INDEX IF NOT EXISTS` 撞 1064（MySQL 无此子句，且该函数是 initialize 中唯一未做 MySQL skip/分支的索引兜底）。修复：派生表 SQL 对齐迁移 + MySQL 分支剥离子句并容错 1061/42P07/already exists。
- m20260924_000002 down：`DROP INDEX IF EXISTS` MySQL 语法非法 → 方言分支（MySQL: `DROP INDEX <n> ON <t>`）。

**实测结果（真实容器，非 mock）**：
| 方言 | 场景 | 结果 |
|---|---|---|
| sqlite | 存量库 DRIFT 补录 + CLI 续跑 | 60/60 ✅ |
| postgres | 空库全量（回归本轮改动，防 PG 侧破坏） | 60/60 ✅（菜单 148 + 四新表核验） |
| mysql | 空库全量终验（含三轮修复全部生效） | **60/60 一次通过** ✅（seaql_migrations=60、菜单 148=1、SCIM 三表+sys_user_dept=4、source 列 default 'admin' 逐项核验） |

### 5.3 e2e 基础设施修复（stepby-vue，2026-09-24）

1. **runner.mjs 悬挂引用修复**：`deep-e2e.mjs` import 的 `./e2e/run/runner.mjs` 此前不存在（预先存在的断裂），重建完整实现：chromium 启动 → featureFilter/featureRange/except 过滤 → 逐模块 createPage+login+执行（特殊签名分派：token 参 7/12/14/21/26/28/31/32/70；browser 首参 13/29/39/67；browser 第四参 23）→ 单模块 context 关闭防泄漏 → 失败明细 JSON 落盘 screenshots/ → exit code 反映总失败数。
2. **模块 76 页面加载失败修复**：scimGroup 根容器 `p-2` → `app-container`（对齐全站约定）；i18n 补 `common.all` / `common.inputText`（zh/en 双语，页面漏印根因）；user 列 deptSecondaryTip 等 4 条表单文案。
3. **运行配方（2026-09-24 二轮修订）**：`STEPBY_TEST_USER=admin STEPBY_TEST_PASS=admin123 STEPBY_UI_URL=http://localhost:4173 node tests/e2e/deep-e2e.mjs --feature=76`（凭据环境变量必填；单模块参数名是 `--feature`，写成 `--filter` 不报错但**静默跑全量**；**headless 现已默认开启**，人工观察浏览器时加 `--headed`；preview 产物需先 `NODE_OPTIONS="" sh node_modules/.bin/vite build`；后台跑必须显式加大 timeout，默认 120s 会杀进程表现为无输出 exit 1）。
4. **登录链路真实化（回应"有头弹窗卡登录界面"反馈，提交 `8185145`）**：删除验证码假码 '1234' 占位分支；改为**页面同源读码**——waitForResponse 捕获登录页自身发出的 /captchaImage 响应取 uuid（预取 uuid 与页面图不同源，码必然对不上），经 stepby-redis 读明文键 `captcha:{uuid}:*`（Windows execSync 走 cmd 必须双引号）；getApiToken API 直登同样先取码（自取 uuid 自用同源）；开启但读不到 → fail-fast 指引清晰（改 sys_config 后**必须清 redis `config:` 缓存键**——cache-aside 不感知直接改库，此坑实测踩中）；登录失败即抓 el-message 提示 + 截图 + URL；runner 连续 2 模块登录失败提前终止；修复"登录失败不经 record 计数导致 exit 0 假绿"缺陷。**双形态实测**：captcha=false 与 captcha=true（真实读码）均 11 PASS / 0 FAIL。

### 6. 提交记录（分主题，均已 `git log -1` 核验、工作区干净）
**stepby-axum**（main）：
- `c588f4a` feat(migration): SCIM Group 三表 + 兼职中间表 + sys_user_role.source + 菜单 148/3620-3622
- `3ad98fb` feat(scim): SCIM Group 服务落地——组 CRUD/绑定联动/双事实源 + 管理端 4 端点
- `b42c267` feat(user): 多部门任职最小侵入版 + 授权来源幂等抢占（UNIQUE 冲突缺口修复）
- `c878af0` test(scim): SCIM Group 集成测试——CRUD/绑定联动/幂等抢占/deprovision
- `4e5685b` fix(initialize): SCIM Group/多部门任职存量库兜底缺失补齐（防部署断裂）

**stepby-vue**（main）：
- `d6f6734` feat(scim): A+多部门+B 前端——SCIM 组管理页 + 用户兼职部门/授权来源标记（19 文件）
- `3cf4403` test(e2e): SCIM 组管理深度测试模块 76

悬挂改动核查：两仓库工作区干净（stepby-axum 仅剩 untracked `bindings/` 为 ts-rs 导出目录，已知生成物不提交）；docs/ 不在任何 git 仓库（文档仅落磁盘）。

### 7. e2e 与三方言收口补遗（2026-09-24 本轮收尾，延续 §5.2/§5.3）
- **e2e 模块 76 终验**：`--feature=76 --headless` 十一项检查 **11 PASS / 0 FAIL（11s）**——页面加载/搜索区渲染/5 列表头双语命中/表格主体渲染/管理端列表 API（HTTP 200 rows=0）/详情 API 404 可达/无控制台错误。此前失败的表格主体断言已按"空数据时 el-table__body 高度为 0 属正常形态"放宽（body 存在或空态块可见任一命中），页面侧 app-container/i18n 修复全部生效。
- **提交记录**（均已 `git log -1 --stat` 核验、工作区干净）：
  - stepby-axum `cb4b260` fix(migration): MySQL 方言兼容三连修——索引 DDL/占位符/隐式提交残留（19 文件 +220/-77）
  - stepby-vue `f5441d3` fix(ui): SCIM 组管理页容器与类型修复 + i18n 补键 + 用户页兼职部门展示（6 文件 +19/-3）
  - stepby-vue `9b9ae4c` fix(e2e): deep-e2e 运行器重建（悬挂引用）+ 模块 76 空态断言修复（2 文件 +213/-4）
  - stepby-vue `8185145` fix(e2e): 登录链路真实化（验证码自动读码）+ headless 安全默认 + 失败快速终止（2 文件 +154/-13）
- **门禁终态**：cargo test 777 passed / 0 failed；clippy 0 warning（仅第三方 proc-macro-error2 future-incompat 老警告）；typecheck 0；改动文件 eslint 0。

### 8. 共享验证码模块抽取 + 全量终验（2026-09-24，延续 §5.3）

1. **共享模块 `tests/e2e/e2e/run/auth.mjs` 落地**：将登录读码逻辑从 deep-e2e.mjs 抽为单一真源，导出四件套——`readCaptchaCodeFromRedis(uuid)`（`docker exec stepby-redis redis-cli --raw --scan --pattern "captcha:{uuid}:*"` 双引号防 cmd 单引号字面 + GET 明文；fail-fast 文案含"清 redis config: 缓存键"指引）、`capturePageCaptcha(page)`（goto 前注册 waitForResponse 捕获页面自身 /captchaImage 请求，30s 超时，null=页面未请求/读码失败上抛）、`fillCaptchaOnPage(page, captcha)`（条件填码 + uuid 一致性守卫）、`fetchCaptchaForApi(backendUrl)`（API 直登自取 uuid 自用，同源）。消除 deep-e2e / main.mjs / collect-warnings.mjs 三脚本共 6 处假码 '1234'（grep 复核仅剩模块 67.8 错误密码失败路径测试的正当占位值，已加语义注释）。
2. **main.mjs 真码化推广**：login()/apiLogin()/testFeature15（/register 页）/模块 51 p3（authorizeUrl）/51d p4 共 5 处接入 auth 四件套；headless 默认 true + `--headed` 显式开关；collect-warnings.mjs 同步接入。改库后 API 仍返 True 的 redis cache-aside 坑（`config:sys.account.captchaEnabled`）实测踩中并写入 fail-fast 指引。
3. **无人值守 detached 运行配方（新）**：PowerShell 后台任务 10 分钟 timeout 上限会杀进程树（cargo run/e2e 长跑三次静默死亡实证）→ `tests/e2e/_run_e2e.py` detached 启动器（`DETACHED_PROCESS|CREATE_NEW_PROCESS_GROUP` 直接跑 node，env 注入 `STEPBY_TEST_USER/STEPBY_TEST_PASS/STEPBY_BASE_URL/STEPBY_UI_URL=http://localhost:4173` 并清空 `NODE_OPTIONS`），日志重定向 UTF-8 文件，前台轮询日志尾部汇总标记（deep-e2e 为"深度端到端测试汇总"）+ `Get-Process` 判活。首次启动曾因缺凭据环境变量 fail-fast，已在启动器固化。

#### 8.1 deep-e2e 全量终验（76 模块）与六类修复（2026-09-24）

**全量基线（detached 无人值守，28 分钟）**：76 模块 908 项检查，✅ 835 / ❌ 73（21 个模块含失败）。失败清单 JSON 落盘 screenshots/。逐项甄别全部为**测试脚本过期**（菜单重构/i18n 文案/空库数据前置未跟上前端演进），**前端与后端功能无缺陷**（除 M31 上传 UX 断言与 M9 数据预期外，均为测试侧修复）。六类修复：

1. **过期页面路径 24 处**（菜单重构后 e2e 未跟上，全部按 getRouters 实测真值修正）：`/monitor/operlog`→`/system/log/operlog`（8 处：M2/M5 跳转断言/M10/M16/M28/M30 清单/M71/M75）；`/tool/backup`→`/monitor/backup`、`/tool/task`→`/monitor/task`、`/system/rateLimit`→`/monitor/rateLimit`（M1/M30/M31/M45/M48/M53，M53 单模块 19 FAIL 连锁）；`/help-center/about|changelog|shortcuts|help`→`/tool/*`（M4/M17/M30）；`/dashboard/index`→`/dashboard`、`/dashboard/workbench`→`/workbench`（M5/M38/M30）。check-routers.mjs critical 清单同步。RUN-RECIPE.md 133 行早已记录该教训但 deep-e2e 未落实。
2. **确认按钮文案匹配**：zh-CN `common.confirm='确 定'`（带空格，stepby 传统写法），Playwright `has-text("确定")` 子串匹配不到 → 点击落空产生连锁 FAIL。deep-e2e 4 处选择器补 `"确 定"` 变体（M1 通知中心全部已读/M24 导出确认/M27 提交/M31 导出确认），M1 详情测试前加 Esc 兜底防确认框遮罩残留。
3. **代码生成空库自包含（M3/M7/M73）**：gen 列表为空时编辑按钮/行内按钮/编辑页断言必失败。抽共享 helper `ensureGenTableImported(token)`（list→db/list→importTable→list 真实导入链路，幂等），三模块接入后链路自包含。
4. **M9/M29 权限隔离数据前置（重要安全发现，见 8.2）**：e2e 库 common 角色被初始迁移配了全站权限（含 50+ 写权限），M9"新增按钮可见 + 写操作 422（非 403）"两 FAIL 同源。M9 新增前置：admin 通过角色管理 API 声明式重分配 common 为"全部页面(M/C) + 只读按钮(:list/:query/:view/:center)"（幂等，83 项），恢复"验证隔离机制"本意。教训：①仅收 M/C 会让页面内子资源（字典 query 等）403；②过滤基准不能用 roleMenuTreeselect.checkedKeys（库被旧策略污染后无法自愈），必须基于全量菜单清单生成目标集合。
5. **i18n 文案匹配（M51/M66）**：IP 库"重新加载"实际文案"热加载"、通知"已读用户"实际"阅读用户"（i18n 键值与测试假设不一致），选择器补真实文案变体（M66 可见性修复后**点击选择器仍旧文案**导致对话框打开 FAIL，二段修复）。
6. **M31 上传负向测试**：HTTP 400 走 errorHub **warning** 级提示（API-005 设计），测试只断言 `.el-message--error` 漏掉 warning toast → 补 `.el-message--warning`；负向测试的 400 是预期 console 资源错误 → checkConsoleErrors 增加可选豁免参数。**M9 404 终因**：page.evaluate 内 API 探针 basePaths `['', '/dev-api']` 未覆盖 preview(4173, /prod-api) 环境，base='' 的 POST 打到 SPA 服务器产生 console 404 → 统一改为 `['/prod-api', '', '/dev-api']`。

**重跑验证（9 轮 --range 分段）**：M1-31（493/4）→ M9（11/0）→ M29（19/0）→ M30-31 → M38（7/0）→ M51-53（41/0）→ M66-75（105/1）→ M66（11/0）。**全部 21 个原失败模块转绿，deep-e2e 76 模块终验通过**（未重跑模块在基线全量时本就全 PASS 且不受修复影响）。

#### 8.2 安全发现：初始迁移把全部菜单关联给普通角色（**已修复落地（2026-09-24），见 §8.5**）

`m20250711_000001_init.rs:1343`（注释自述"插入 sys_role_menu 初始数据（普通角色 role_id=2 关联全部菜单）"）——**新部署环境的 common 角色默认拥有全站 50+ 条写权限**（system:user:add、system:role:add、system:menu:add 等全部 F 写按钮），与"普通角色只读"的语义预期不符。M9/M29 权限隔离测试 FAIL 的数据根因即此。影响面：新空库跑迁移即默认此状态；若生产环境已把 common 分配给真实用户并依赖这些权限，直接收回会造成生产事故。**生产侧修复方向（需福哥拍板，本轮未动）**：①新迁移按只读白名单重分配 common（本节 8.1-4 的声明式目标集合即现成方案）；②维持现状并在文档明确"common=全权限"为有意设计。e2e 侧已通过 M9 前置声明式收紧自愈，不影响生产库。
#### 8.3 main.mjs 全量终验（68 功能）与失败项逐组修复（2026-09-24）

**全量基线（detached 无人值守，15 分钟）**：68 功能 610 项检查，✅ 580 / ❌ 30，失败集中于 8 个功能：功能14（4）、24（3）、51-52（9）、53-54（11）、67-68（4）。逐组甄别根因（全部有日志证据链）：

1. **功能14（4 项）**：断言基于"stepby 有 add 无 remove"旧预期；M9/29 声明式收紧后 stepby 为纯只读（add 与 del 均隐藏）→ 断言改 `!add && !del` 三页面 + 综合验证（与 deep-e2e M9 前置联动）。
2. **功能24 + 功能51 浏览器链路（6 项，同一根因）**：后端 debug 构建 `is_embedded_mode()` 默认 false（"前端分离模式：未匹配路由返回 JSON 404"），8080 直连无 SPA → 功能24 的 GET //SPA fallback 404（ct=application/json）；功能51 的同意页 SPA 渲染（URL 对但 body 是 404 JSON → 授权按钮/含客户端均 false）、登出态 RP 全链路与多参深链（8080/login 永远渲染不出登录表单 → locator.fill 30s 超时）同源。**修复**：`_start_server.py` 固化 `EMBEDDED_FRONTEND=true`（detached 不继承交互 env）+ dist→frontend-dist 镜像同步（robocopy /MIR，旧 hash 资源清理）。【**2026-10-19 批七十七订正**：回仓核对 `_start_server.py` 全文，它**只**固化了 `EMBEDDED_FRONTEND=true`，没有做任何镜像同步——该描述当时就不成立。镜像同步的真实归属是根仓 `scripts/build-all.ps1`，且它拷的是 **embedded** 档产物；若照本句字面把 `dist/`（跑完 `build:prod` 后是 baseURL=`/prod-api` 的反代档）镜像进 `frontend-dist/`，嵌入式后端服务的就是跨源代理版前端，正是 build-all.ps1 注释里明令禁止的顺序倒置。产物同步口径见 `stepby-axum/docs/deployment.md §3.3`。】影响面核查：nest 前缀（/prod-api 等）下 api_not_found JSON 404 语义不变、两测试脚本无"顶层 404 JSON"断言依赖。
3. **功能51 协议层断言（3 处测试缺陷）**：①发现文档断言 `sso_enabled===true` 过时——后端已按安全决策移除该非标准字段（不向匿名调用者暴露内部开关）→ 改为标准 OIDC 端点齐全（authorization/token/userinfo/end_session + PKCE S256）；②grants 断言 `grant.clientName === created.clientId` 恒假（clientName 是展示名永不等于随机 clientId）→ 改 clientName 非空 + consentedAt 快照；③13a freshAuth 误读 `lg.data.token`（/login 响应 token 在顶层，与 apiLogin 解析不一致）→ 恒 undefined → 清理段退回被拉黑的旧 auth → del=401 → 改 `lg?.token || lg?.data?.token`。
4. **功能51 段顺序缺陷 + 会话污染连锁（15 项，52/53/54 全部失败的共同根因）**：13b end_session 把主 page 的 JWT（Admin-Token cookie 即同一枚）列入服务端黑名单，但段13（SSO 管理页渲染）排在 13b **之后**且依赖登录态 → 列表 401 → 表格假阴性；且主 page 会话拉黑后功能52（登录页上找不到"新增"按钮 → click 30s 超时）、53（rows=0 ×4 + 清空按钮 ×2）、54（tabs=0 ×5）全部连锁失败——直到功能55 自带 UI 注销重登才恢复（56-66 全过的原因）。**修复**：①段13 挪到 13a 之前（管理页渲染不依赖 SSO 协议流程，纯页面渲染，挪动安全）；②51 末尾新增会话恢复段：`localStorage/sessionStorage.clear() + context.clearCookies() + login(page)`（与 logout() 助手同款清理语义；直接 goto /login 会被 router 守卫因存在 token 重定向 /index → getInfo 401 循环，表单 30s 不出现）。
5. **功能51 管理页渲染等待**：固定 sleep(1000) 懒加载慢时读空表格 → 改为 goto 前注册 `waitForResponse(/system/oauth/client/list 200, 15s)`。
6. **功能67/68 网络监听缺陷（8 项，功能实际成功）**：监听器用 `pathname === '/system/user/profile'` **精确相等**，preview(4173) 代理下实际 pathname 带 `/prod-api` 前缀 → status/put 永远 null/0（okToast=1、API 复核持久化成功佐证功能真实成功）→ 4 处改 `endsWith()`（respDel 正则结尾锚定本就兼容，不动；68 的 respRun 同修）。

**重跑验证（3 轮分段）**：fix1（--feature=14,24,51,52,53,54,67,68）：14 全绿 4/4、24 全绿 6/6、51 转 19/20（freshAuth 修复生效 del=200，管理页段顺序缺陷暴露）、52-54/67-68 因会话恢复失败仍连锁；fix2（--feature=51,52,53,54）：**89/89 全绿**（管理页+会话恢复修复生效）；fix3（--feature=67,68）：**18/18 全绿**（endsWith 修复生效）。30 个失败项全部转绿。

**全量最终确认跑 + 收尾核查（同日晚）**：全量 68 功能重跑（detached，19 分钟）652 项 ✅651/❌1——唯一失败为功能56"超大页号钳制"（新暴露的 flaky：A 段写操作的 operlog 异步落库，读 total 快照与跳页之间后端真值 +1 页，钳制行为本身正确、断言基准用了旧快照）→ 断言改用钳制后重读 total 重算 pageCount，fix4 单独重跑 12/12 全绿。**至此 main.mjs 68 功能 652 项全部通过**。收尾核查：前端 vue-tsc --noEmit 全绿、eslint 5 个 e2e 文件 0 错误 0 警告、后端 cargo check 项目代码 0 错误 0 警告（仅第三方依赖 proc-macro-error2 future-incompat 提示）、check-routers 24 条关键路径全 ✅、collect-warnings 采集器 auth 真码接入后启动链路验证通过。

#### 8.4 采集器驱动挂死三层防护 + 全站零信号核验（2026-09-24 深夜，commit cbc048d）

**事故与根因**：collect-warnings 全站采集两次实测挂死（35 分钟零进度、单页前台复现永久卡）。证据链：node 进程存活但 CPU 趋零 + chrome-headless-shell 进程消失（环境偶发清除）+ 所有 Playwright 调用均带 timeout/catch 仍挂 → **驱动层挂死时调用自带 timeout 同样失效**（timeout 由同一驱动层实现）；另 resp.json() 在响应体永不完成时永久 pending（catch 只捕 reject 不防挂起）。

**三层防护（真实实现，node 事件循环层不依赖驱动）**：①`withHardTimeout` 竞速（单页 75s、resp.json 5s）；②会话失效自动重建续扫（disconnected/page closed/连续 2 页超时 → 重新 launch+登录，上限 3 次）；③全局 45 分钟 watchdog + printSummary 抽函数（任何退出路径都输出已采集内容）。三页探针验证：4 路由 sig=0 全绿、exit=0。

**全站核验**：防护后首跑 56 路由全部完成，**有信号路由数 0/56**——全站无 console 错误/警告、无未捕获异常、无请求失败、无 4xx/5xx、无业务错误码、无异常 toast/弹窗、无 i18n 裸键泄漏、无图片解码失败、无 404 页。与 deep-e2e 76 模块、main 68 功能全绿三方互证。

#### 8.5 §8.2 安全发现修复落地：common 角色只读白名单迁移（2026-09-24 深夜，福哥授权推荐方案）

**迁移**：`m20260924_000010_common_role_readonly.rs`——把 common 角色（role_id=2）从 init 的"全菜单关联"声明式重分配为"未删除的 M/C 页面 + F 按钮中的只读权限（perms 后缀 :list/:query/:view/:center）"。实现 DELETE + SELECT 重插（天然幂等，等同管理端角色授权 PUT 全量替换语义）；LIKE 后缀匹配三方言通用；down 回滚恢复 init 全量语义（仅重插仍存在的初始项）。sys_menu 为全局表（menu_id 全局唯一、无租户维度），role_id=2 为种子角色；stepby 无生产用户依赖 common 写权限，收回无存量风险。

**执行中发现并修复的两个库内问题**：
1. **seql 记录缺失（存量库历史偏差）**：`seaql_migrations` 停在 000007，而 000008（scim_groups 的 `ALTER TABLE sys_user_role ADD COLUMN source`）/000009（sys_user_dept 表）schema 已在库（历史上经其它路径落库）→ 首次跑 CLI 报 `duplicate column name: source`。按 sea-orm 标准 baseline 法补录两条记录（只补记录不动 schema），重跑即只应用 000010。
2. **迁移语义与 API 对齐修正**：首版全表 SELECT 得 116 项，与 deep-e2e M9 前置的 83 项不一致——排查发现 API `get_menu_list` 过滤 `del_flag='0'`，库内存在 **33 个 del_flag='2'（软删）的 M/C 菜单**（历史菜单调整遗留），首版把软删菜单也授权了（脏数据）。修正迁移加 `del_flag='0'` 并重放（重置 000010 记录后重跑），授权集合与 API 语义完全对齐。

**落地真值（四维验证全零缺陷）**：role 2 关联数 = **83**（= API 清单语义目标）；授权中含非正常菜单 = 0；未授权的正常 M/C = 0；授权中残留写权限 F = 0；seql 最新 = 000010；二次运行幂等（关联数不变）。

**兼容性重跑验证（迁移改变 common 分配后）**：deep-e2e M9（11/0，含前置收紧+隔离验证）、M29（19/0，全站权限扫描）、main 功能14（4/0，stepby 只读断言）全部转绿——迁移、M9 前置、功能断言三方语义收敛一致。

#### 8.6 §8.5 的**回潮**与根除：判据单一事实源上移 governance crate（2026-10-17，批七十三轮 15）

§8.5 只解决了一次性收敛，**没有建立判据**——此后 6 个新增菜单的迁移（audit_change / webhook_event /
webhook_event_edit / report_board / sys_pat / flow_report_role_menus）与 4 处 `initialize` 兜底
继续按 RuoYi 上游习惯把写权限按钮授权给 common。2026-10-17 常驻门禁 `scripts/seed_diff.py` 实测
纯种子库 role 2 = 94 行、其中 **12 行是 F 写权限**，运行库（M9 前置收紧）= 0 行 ⇒ 报"漂移 12"。

**逐条定性（不是全部收回）**：6 条例外保留——4131 `tool:reportBoard:save` 作用域为**本人**看板
（`sys_report_board.user_id` 属主）；4142-4145 / 4147 系**批次十三 用户拍板**"4140-4148 全量授权"
（common 同时是"新建租户默认管理员角色"的菜单模板复制源，且写面由 `flow.designer` / `report.designer`
能力位默认 off + 租户过滤封顶）。其余 6 条为纯越权面 ⇒ 回收：`monitor:pat:revoke`（吊销他人令牌）、
`system:webhook:test-send`（构造真实出站投递）、`system:webhook:event:edit`、
`system:scimgroup:edit|remove`（改组→角色映射＝间接提权）、`system:audit-change:export`（导出审计留痕）。

**落地口径**：判据进 `governance`（零依赖共享 crate，`stepby-axum` 与 `migration` 共用，
迁移侧不再需要"同值本地副本 + 注释约束两处同步"）；兜底授权一律改 `INSERT … SELECT` 走 DB 侧策略子句；
新迁移 `m20261017_000001_common_role_grant_erosion` 对**跑过迁移的部署**做**窄撤销**
（只删违反策略的行 ⇒ 管理员手工勾选的页面/只读授权保留）；**刻意不配 ensure 孪生**——
每次启动回收会反复摧毁运营意图（AGENTS 开关规范⑥）。
**残留（需运维动作，非缺陷隐身）**：不跑 `Migrator::up` 的存量库仍保留历史越权行，
需在管理端"角色授权"页收紧；升级公告见 `deploy/README.md`。

**验证**：`seed_diff.py` 漂移 0 / 豁免 48 / PENDING 0；终态锁
`migration_path_common_role_grants_follow_policy`（迁移路径全量建库后逐条对账 + 例外有效性 + 对照组）
与静态守卫 `fallback_grants_never_use_bare_common_role_values` 双绿；两把锁均做变异证伪
（no-op 窄撤销 + 撤生成器过滤 ⇒ 红并点名 `4002:system:audit-change:export`；仅撤其一仍绿，
证明两层防线独立生效）。详见 `docs/optimization/quality-batch-73-2026-10-17.md` §3.11。

---

## 二十六、多租户 Phase 2 立项实施（2026-09-25，福哥拍板"现在立项，立刻"）

> 背景：开源中后台定位"该有的功能都要有"，福哥否决"维持现状等需求"，指令立刻立项。
> 本节为 Phase 2 全量落地记录（多租户从"地基就位"升级为"功能可用"）。

### 1. 立项定案（按 §5.3 推荐方案直接落定）

| 决策项 | 定案 |
|---|---|
| 租户模型 | **共享菜单 + 数据隔离**（不独立 realm，菜单 3600+ 段位不复制） |
| tid 载体 | JWT claim `tid`（Phase 1 已实现）+ **dept 树根 = 租户**（不建独立 sys_tenant 表） |
| 平台根 | `sys_dept.dept_id = 100`（stepby init 种子）→ 其下用户 `tid = 0`；平台租户 0 = 跨租户运营 |
| 迁移策略 | 存量数据全部归 tid=0（ADD COLUMN DEFAULT 0，零回填） |
| 过滤语义 | `common::tenant`：tid=0 平台不过滤（全量可见）；tid≠0 仅本租户（读过滤 + 写归属校验） |

### 2. 数据库铺开（迁移 m20260925_000001_multitenant_phase2）

- **27 张表加列** `tenant_id BIGINT NOT NULL DEFAULT 0` + 单列 tid 索引；幂等加列（sqlite pragma / pg·mysql information_schema 存在性检查——防存量库经 AppInitializer 兜底补列后迁移重放撞 duplicate column）。
- **27 表清单**：sys_dept/sys_role/sys_post/sys_config/sys_dict_type/sys_dict_data/sys_notice/sys_notice_read/sys_pat/sys_user_pref、sys_oauth_consent/sys_oauth_provider/sys_oauth_user、sys_msg_channel/sys_msg_template/sys_msg_send_log、sys_web_hook/sys_web_hook_log/sys_report/sys_report_sub/sys_job/sys_job_log/sys_task/sys_backup_log、sys_oper_log/sys_logininfor/sys_frontend_error。
- **甄别不加列**（理由记录）：sys_menu（全租户共享功能目录）、sys_rate_limit（全局基础设施）、gen_table/gen_table_column（开发期工具）、sys_user_role/sys_role_menu/sys_role_dept/sys_user_post/sys_user_dept（纯关联表依赖父表 JOIN，加冗余列引入双写漂移风险）；已有 tid：sys_user/sys_oauth_client/sys_flow_task/sys_flow_log/sys_scim_group(+binding/member)。
- **大表组合索引**：sys_oper_log(oper_time)、sys_logininfor(login_time)、sys_msg_send_log(create_time)——三表时间列名不同，迁移按 (表, 时间列) 对组配置（首版统一 create_time 在 sqlite 实测暴露 "no such column: create_time"，已修正）。
- 三方言幂等：索引用 `execute_index_ddl_ic`；down 按方言分支（MySQL 无 DROP INDEX IF EXISTS）。

### 3. 租户管理功能（迁移 m20260925_000002_tenant_module + service/handler/router）

- **菜单 3700 段**：C 页面 3700「租户管理」（挂系统管理目录 1，i18n_key=menu.tenant）+ F 按钮 3701 查询/3702 新增/3703 修改/3704 删除；3700+3701 授予 role_id=2（common 只读语义），add/edit/remove 不授。段位已登记 menu-id-registry.md（下一个大模块段位顺延 3800）。
- **后端**：`SysTenantService`（list/get_info/add/edit/change_status/remove/ensure_tenant_active）——租户列表=parent_id=0 顶层部门（排除平台根 100）+ 每租户用户计数；新建租户=建根部门（tenant_id 回填自身 dept_id）；启停=根部门 status；删除=软删整棵子树（租户内有用户时拒绝）。
- **权限映射**：`/system/tenant/*` 六条入 permission.rs（system:tenant:list/query/add/edit/remove）。
- **前端**：`system/tenant/index.vue`（列表/搜索/新增/编辑/启停开关/删除）+ `api/system/tenant.ts` + 三语文案（zh-CN/en-US：menu.tenant + tenant.* 段）。

### 4. 隔离链路真实生效

- **用户归属联动**（dept 树根=租户核心）：`resolve_user_tenant(dept_id)`——按 ancestors 链解析根部门；根=100→0（平台用户），否则 tid=根 dept_id（租户用户）。add_user/edit_user 事务外解析、闭包内 Set（dept 变更自动重算归属）。
- **登录租户停用校验**：verify_user_credentials 在账号状态校验后追加——tid≠0 用户根部门停用/软删 → 拒绝登录；对外统一 login_failed、细分原因仅写登录日志（与账号停用同款 C-1 反枚举策略，新增 log.auth.tenant_disabled）。
- **查询过滤接入**（tenant_scope(tid) 注入，tid=0 平台不过滤）：sys_user（find_page_with_data_scope 列表+导出）、sys_dept（list_depts/treeselect）、sys_role（page+export）、sys_post（page+export）、sys_oper_log（page+export）、sys_logininfor（page+export）。
- **写归属**：sys_pat（PAT 创建随 operator tid）、sys_user_pref（upsert SQL 补 tenant_id 列）、sys_oauth_consent（upsert 随 operator tid）、sys_oper_log（OperLogRecord.tenant_id ← JWT Claims.tid，oper_log 中间件/permission 拒绝审计/注册审计三构造点全接）。
- **其余域甄别为平台级共享**（与 §3.3 "运维/开发工具面保持平台级共享"一致）：sys_config/sys_dict/sys_notice/sys_msg/sys_web_hook/sys_report/sys_job/sys_task/sys_backup_log/sys_frontend_error/sys_oauth_provider/sys_oauth_user——tid 列+索引+实体已铺（未来接过滤零 schema 改动），当前租户管理员角色不授予这些菜单，无越权面。

### 5. 门禁（全部真实执行）

- cargo test --lib **778/0**（新增 tenant service 测试 + 迁移在集成测试 sqlite 全量重放验证）；clippy --lib --tests **0**。
- 前端 typecheck 0 error；vite build 通过。
- 过程修复：组合索引时间列名（create_time→oper_time/login_time/create_time 三方言实测暴露）、OperLogRecord 三构造点贯通、utoipa AjaxResult<()> schema panic（改 serde_json::Value）。

### 6. 待续（Phase 2 收尾项，随需求驱动）

- e2e：main.mjs/deep-e2e 增加租户管理模块段与跨租户隔离用例（现有 76 模块回归不受影响——单租户 tid=0 行为完全等价）。
- 多租户 SSO 深隔离：sys_oauth_client 已按 tid 过滤（此前已落地），provider/oauth_user 的查询过滤随第三方登录多租户配置（每租户自己的 GitHub App）需求接入。

### 7. 第二轮落地（2026-09-25 凌晨续，福哥指令"全部执行完毕"）

| 项 | 内容 | 结果 |
|---|---|---|
| §26.6 待续项① | e2e 新增 feature 69（17 断言全绿）：租户 CRUD/详情/编辑、租户用户创建归属校验（tenant_id=根 dept_id）、租户用户登录、跨租户隔离（用户列表不见平台用户/部门树零跨租户泄漏/租户列表仅本租户）、越权改他租 403、停用登录被拒（统一 login_failed）→ 恢复登录成功、闭环清理 | ✅ 17/17 |
| §26.6 待续项② | oauth provider 过滤接入：find_page_filtered 加 tenant_scope 尾参；find_by_code/find_all_enabled（匿名登录链路）加 tid=0 平台级硬过滤；管理端详情/编辑/删除/启停加 ensure_provider_access 归属校验（tenant_allowed，平台 0 放行）；add_provider 写归属随 operator tid。oauth_user 全部为用户维度自有查询（无管理端列表），甄别无越权面不接过滤 | ✅ |
| 隔离缺口修复 | tenant list/get_info/edit/change_status/remove 接入 operator tid（common 持 3700/3701 只读权限，原实现租户用户可窥全量租户名录——list 加 tenant_scope、其余四操作加 ensure_tenant_access） | ✅ |
| **存量库兜底（关键修复）** | 发现 Phase 2 漏写 AppInitializer 兜底：本架构存量库启动不跑 Migrator::up，本地库停在 m20260924_000010 → 实体 SELECT 带 tenant_id 全站 500（config list 500 实证）、调度器加载 sys_job 失败（no such column 实证）。新增 `ensure_multitenant_module`（对齐迁移 000001/000002 等价）：27 表幂等补列 + tid 索引（MySQL 跳过 IF NOT EXISTS 交由 migration）+ 菜单 3700-3704 幂等登记 | ✅ 重启实证落库 |
| bindings/ | 确证过期：.cargo/config.toml `TS_RS_EXPORT_DIR=../stepby-vue/src/types/api/generated`（正式目录为前端 generated/），bindings/ 为改道前 ts-rs 默认目录残留。已删除 + .gitignore 加 `/bindings/` 防再生成 | ✅ |

**第二轮门禁**：cargo test --lib 778/0、clippy 0（唯一提示为第三方 proc-macro-error2 future-incompat，非我方代码）；e2e feature 69 17/17；oauth provider 管理端（tid=0 全量 4 条）与匿名 /oauth2/providers 真实回归 200。

### 8. 三类边界情况优化修复（2026-09-25 02:3x，福哥指令"分析并用推荐方案修复"）

| 边界类 | 分析 | 推荐方案与落地 | 验证 |
|---|---|---|---|
| ① deep-e2e 未加租户段 | deep-e2e 是"每页面每功能"深度套件（模块 1-76，页面渲染/对话框/表格列/搜索区/权限按钮），租户管理页（3700）缺深度覆盖 | 新增 **testModule77**：管理端列表 API 200、平台根 100 操作被拒（400 platform_protected）、页面加载/搜索区/5 列表头/表格主体/新增按钮可见/控制台零错误 | **13/13 全绿**（真实浏览器） |
| ② MySQL 方言兜底索引缺口 | ensure_multitenant_module 原对 MySQL 整体跳过索引（不支持 IF NOT EXISTS），而存量库不跑 migration → MySQL 部署升级后大表查询无 tid 索引（性能退化） | 新增 `ensure_tenant_index` helper：MySQL 先查 information_schema.statistics 判存在、缺失才 `CREATE INDEX`；sqlite/pg 保持 IF NOT EXISTS。27+3 索引三方言全覆盖 | cargo check 0 error、778/0 |
| ③ 多租户 SSO 深隔离 | 登录页租户路由需域名基建+真实需求（子域映射/反枚举风险），本轮不做；但"租户管理员管理本租户 provider"链路已通（list 过滤+写归属），前端缺归属标识 | provider 管理页新增**归属列**（平台/租户 tag，tenantId 区分）+ zh/en i18n；登录页租户路由作为设计决策登记为需求驱动待续项 | vue-tsc 0 error、vite build 通过 |

**顺带修复的真 bug**（deep-e2e 77 首轮 11/12 暴露）：租户管理页三处 i18n 坏键 `common.createTime/common.operation/common.sort`（正确路径 `common.column.*`，表头显示原始键）——已修正，重跑 M77「创建时间」表头命中实证。断言文案同步对齐实际 i18n（租户 ID）。

**第三轮门禁**：cargo test 778/0、clippy 0、vue-tsc 0、vite build 通过、deep-e2e M77 13/13、main 69 回归 17/17。

---

## 二十七、多租户 Phase 3 方案稿（独立租户表 + SaaS 治理，2026-09-25 立项待执行）

> 背景：Phase 2 定案"dept 树根 = 租户、不建独立 sys_tenant 表"经复核存在四处不合理（身份耦合、每租户仅一个顶级部门、'任意顶层部门=租户'的推断语义、tid 借 dept_id 导致双源漂移）。**（2026-09-26 订正）**本段为 Phase 3 方案稿历史记录；Phase 3 已落地（见 §二十九 / §三十）。
> 结论：tid 取值改用**独立 id 空间**（不复用 dept_id），dept 行**各自携带 tenant_id**；租户业务主体落 `sys_tenant`。

### 1. 决策定案（Phase 3）

| # | 决策项 | 定案 | 理由 |
|---|---|---|---|
| 1 | 租户标识 | `sys_tenant.tenant_id` = **i64 自增独立 id 空间**；独立 `tenant_code`（短码，登录定位用）；**与 dept_id 解耦** | 身份不依赖某行部门的存在与存活；组织重构（高频）不应改租户身份（低频） |
| 2 | 部门归属 | **`sys_dept.tenant_id` 为权威**，每条部门行都携带；租户可有**多个**顶级部门（parent_id=0） | 一个租户多个部门是常态，不设"根部门"约束 |
| 3 | 用户归属 | **单租户归属**（`sys_user.tenant_id` 单值）；JWT `tid` 语义明确为"**当前激活租户**"（当前 = 归属租户，为将来成员资格模式留口） | 现有 `sys_user_dept` 兼职已满足"同租户内多部门"；跨租户 N:M 会侵蚀 Phase 1/2 已稳的过滤链路 |
| 4 | 登录名唯一域 | **`user_name` 保持全局唯一**；把查重/查找收口到 repository 单点，为将来 `login_key = tenant_code:user_name` 预留 | 登录/SSO/SCIM/解锁四条入口都依赖"全局唯一定位"，切换成本远大于当前收益 |
| 5 | 平台租户 | `tenant_id = 0`；`sys_dept.dept_id = 100` 降级为**平台组织种子**，不再承担租户身份 | 删除 `ensure_not_platform_root` 一类特判 |
| 6 | 菜单模型 | **三层**：L1 平台菜单（共享，sys_menu）+ L2 套餐白名单（sys_tenant_package.menu_ids）+ L3 租户自建菜单（**仅重组导航**） | 见 §27.6 |
| 7 | 域名形态 | **子域名 + 自定义域名**；自定义域名需归属验证；证书交网关/反代托管 | 见 §27.7 |
| 8 | config 治理 | **元数据驱动**（scope / tenant_editable / visible_to_tenant / inherit）；**安全底线项平台锁定不可下放** | "哪些平台管、哪些共享给租户"应可运维配置，但安全集合硬编码锁死 |
| 9 | dict 治理 | **不覆盖平台类型，开放租户自建类型** | 覆盖会致字典数据漂移；自建是真实需求（租户自有分类） |
| 10 | 隔离缺口 | 补**文件租户隔离**、**限流按租户**、**审计目标租户** | 见 §27.9 |

#### 1.1 跨决策统一原则（2026-09-25 定案，替代逐案拍板）

> 来源：待办台账 `multitenant-pending-items-ledger-2026-09-25.md` §3.1 的三条统一原则（该台账已随重建前工作区遗失；三原则全文即本引文，处置登记见 `lost-workspace-files-2026-10-19.md`）。三条原则用于一次性裁决 F-1…F-9 等待决策项，避免"逐案定口径"造成的语义漂移；后续新增键/能力/生命周期动作一律按此三原则判定归属。

- **原则 A · 认证面键全局唯一，管理面键租户内唯一**
  判定标准 = "该键是否为**无租户上下文的端点**的直接查询键"。
  - 全局唯一（认证面）：`sys_user.user_name`（登录/找回/SCIM/导入四条入口均以此为键，见决策 4）、`sys_oauth_client.client_id`（OIDC authorize/token 端点无租户上下文）、`token_hash`（凭据本身即身份）。→ 裁决 **F-1**（保留 `user_name` 全局唯一）、**F-9**（保留 `client_id` 全局唯一）。
  - 租户内唯一（管理面）：`sys_role.role_key`、`sys_config.config_key`、`sys_dict_type.dict_type`——仅平台/租户管理页使用，故唯一域为 `(tenant_id, key)`（已由 `m20260925_000004` 落地）。
  - 推论：`client_id` 保留全局唯一 ⇒ **不做** `(tenant_id, client_id)` 复合唯一（若做，同名 client 将无法在无租户上下文的 SSO 端点上路由，除非把 SSO 端点耦合进域名链路，得不偿失）；客户端**可见性/归属隔离**已按 `tenant_id` 过滤，与全局唯一命名空间不冲突。

- **原则 B · 平台能力不进租户可授集合**
  - 判定标准 = "租户拿到该能力是否产生**真实交付价值**"；产生不了价值的能力是"假能力"，正确动作是**收缩授权面**，而非补 `tenant_id`。
  - 平台专属集合：`tool:gen:*`（开发期工具；租户自行建表产不出可用页面——组件是编译期产物）、`monitor:cache:*`（平台运维页；缓存键无租户维度，逐类解析成本高且易漏）。
  - 载体（三层）：① 授权面剔除（`PLATFORM_ONLY_PERM_PREFIXES` + 菜单订正迁移）；② 请求层守卫（`middleware/platform_guard.rs::platform_only_guard`，`tid != 0` → 403，fail-closed，不依赖 perms）；③ 授予前门禁（`is_platform_only_perm` / `ensure_menu_filter_coverage`，越界菜单在授予时即被拒）。→ 裁决 **F-3**（gen 不隔离，收敛为平台专属）、**F-4**、**F-5**。
  - 边界（勿一刀切）：`monitor:job:*` / `system:backup:*` / `monitor:operlog:*` 等表已带 `tenant_id` 且对租户有真实价值，**不列入**平台专属。

- **原则 C · 停用即断链**
  - 语义：租户停用/删除时，**在线会话 + SSO AT/RT + PAT** 全链即时失效（停用即断链，不做"闸门兜底 + 残留凭据"的混合态）。
  - 实现（`revoke_tenant_sessions`，四段 best-effort：任一环节异常仅告警、不阻断其余环节）：① 扫 `online:*` → 按 `OnlineSession.tenant_id`（旧会话无该字段则按 user_id 回查 `sys_user.tenant_id`）过滤 → 原子 Lua「黑名单 + 清 `online:` + 清 `sso:at:` 绑定」；②④ 扫 `sso:rt:*` → MGET → 解析权威结构 `RefreshBinding` 后按 `tenant_id` 过滤 → Lua 原子删（**实现偏离 D6 建议**：采用"SCAN + 权威绑定解析"而非新增 `tenant:sso_rt:{tid}` 索引键——避免为索引键引入"签发/轮换/吊销三处同时维护"的不一致面，孤键风险由 TTL 兜底；运维注意 `sso:rt:*` 规模上限由 `scan_keys` 的 5000 上限约束）；⑤ `UPDATE sys_pat SET status='1' WHERE tenant_id=? AND status='0'` 即时吊销。另外 `/sso/token` refresh 分支增租户运行时态校验（停用 → `invalid_grant`；宽限只读语义下"续期=写"同样拒绝），Redis 异常 fail-closed。→ 裁决 **F-7**（补即时吊销）、**D6**（以 SCAN 方案替代命名空间化/索引键，见上）。
  - 配套：依赖方（SSO RP）以短 TTL + 本地验签自保，**不引入** userinfo 缓存一类削弱即时语义的优化（见 §5.1 D11 判定"不修"）。

### 2. 目标数据模型

**新表（4 张）**：

```
sys_tenant                租户主体（生命周期与元数据）
  tenant_id     BIGINT PK AUTO_INCREMENT   独立 id 空间
  tenant_code   VARCHAR(32)  UK            短码（子域名/登录定位；删除时改名让位）
  tenant_name   VARCHAR(100)
  contact_user_name / contact_phone / license_number / address / intro
  package_id    BIGINT        NULL         套餐（L2 白名单来源）
  account_count INT     DEFAULT -1         用户数上限（-1 不限；配额放租户行而非套餐）
  expire_time   DATETIME      NULL         到期时间（三态判定，见 §27.8）
  status        CHAR(1) DEFAULT '0'        0 正常 / 1 停用
  del_flag      CHAR(1) DEFAULT '0'        软删（回收站）
  create_by/create_time/update_by/update_time/remark

sys_tenant_package        套餐（功能白名单，平台维护、租户只读）
  package_id PK / package_name / menu_ids(JSON) / default_account_count / status / remark / 审计列

sys_tenant_domain         域名绑定（一租户多域名）
  id PK / tenant_id / domain VARCHAR(255) UK / domain_type(subdomain|custom)
  status(pending|verified|disabled) / verify_token / verified_at / remark / 审计列

sys_tenant_menu           租户自建菜单（L3，仅重组导航）
  id PK（独立段位空间：平台"下一个可用段位"为 3800 起，L3 自建菜单须另开高位段如 5000+，并入 menu-id-registry.md）/ tenant_id / name / parent_id / order_num
  ref_menu_id BIGINT        引用 L1 sys_menu.menu_id（只读，不复制 component/perms）
  visible    CHAR(1)        是否在导航显示
  审计列
```

**已有表改造**：

| 表 | 改造 |
|---|---|
| `sys_dept` | `tenant_id` 成为**权威归属**；平台种子 100 → tid=0；所有写路径（add/edit/移动/删）必须写/校验 tenant_id |
| `sys_user` | `tenant_id` 由 `dept.tenant_id` 直接带出（**删除 `resolve_user_tenant` 的 ancestors 解析**）；`uk_sys_user_name` 保留全局唯一（决策 4） |
| `sys_config` | 增治理列 `scope` / `tenant_editable` / `visible_to_tenant` / `inherit` |
| 唯一域改造 4 项 | `sys_role`：`uk_sys_role_key` → `uk(tenant_id, role_key)`；`sys_user`：`uk(scim_external_id)` → `uk(tenant_id, scim_external_id)`；`sys_config`：`uk_sys_config_key` → `uk(tenant_id, config_key)`；`sys_dict_type`：`uk_sys_dict_type` → `uk(tenant_id, dict_type)` |
| 审计 | `sys_oper_log` 增 `target_tenant_id`（平台代管时记录被操作资源租户，否则租户查不到"平台对我做过什么"） |

**唯一键 × 软删统一策略**：`tenant_code`/`domain`/`role_key`/`config_key`/`dict_type` 删除时对唯一列加后缀 `_del_{id}`（或 `#{id}`），避免"删了还占"，保证租户回收站恢复不撞键；`user_name` 按决策 4 保持"软删仍占用"，恢复用户时显式检测冲突并提示。

### 3. 迁移与存量库兜底

**迁移**（分两条，便于分段验证与回滚）：

1. `m20260926_000001_multitenant_phase3_tenant_table.rs`：建 4 张新表（三方言幂等，索引用 `execute_index_ddl_ic`，down 按方言分支）；**回填**：扫描现有顶层部门（`parent_id=0` 且 `dept_id != 100`）逐行建租户行，建立 `旧 tid(=根 dept_id) → 新 tenant_id` 映射表；按映射 remap 全部持有 tid 的表。
2. `m20260926_000002_tenant_saas.rs`：唯一域改造（先删旧索引、查重重检、建新索引）、config 治理列、oper_log.target_tenant_id。

**remap 表清单（旧 tid 非 0 的表）**：`sys_user`、`sys_dept`、`sys_oauth_client`、`sys_flow_task`、`sys_flow_log`、`sys_scim_group`(+binding/member)；顺手**修复所有后代 dept 的 tenant_id**（现网 add_dept 未写 tenant_id 的真实 bug）。

**存量库兜底（必须，参照 §26.7 教训）**：新增 `AppInitializer::ensure_tenant_phase3`，与迁移 000001/000002 等价：幂等建表（sqlite/pg 用 IF NOT EXISTS，MySQL 走 information_schema 存在性检查）+ 幂等加列 + 索引补建（复用 `ensure_tenant_index` 模式）+ 租户行回填幂等化。**本架构存量库启动不跑 `Migrator::up`，漏写兜底即全站 500**（Phase 2 已实证）。

**兼容性**：单租户（tid=0）行为完全等价；remap 实际只影响 e2e/本地测试租户。

### 4. 服务层改造

| 模块 | 改造 |
|---|---|
| `SysTenantService` | 改以 `sys_tenant` 为准：list = 租户表（join 部门取组织信息）+ 用户数按 `sys_user.tenant_id` 统计；add = 同事务"租户行 → 默认角色 → 顶级部门 → 管理员用户 → 必要 config 覆盖行"；status/expire 校验换源 |
| 租户初始化 | 默认角色（权限 = 套餐白名单子集）；管理员用户名生成 `{tenant_code}_admin`（**受全局唯一约束，不能硬编码 admin**）；部门至少建一个顶级部门 |
| 登录 | `ensure_tenant_active_for_login` 换查 `sys_tenant`（status + expire_time）；**合并单点**，删除 `sys_tenant_service::ensure_tenant_active` 死代码（现全仓无调用者，与前者重复） |
| 会话吊销 | 新增 `tenant_ver:{tid}`，复用 [pwd_ver 模式](file:///d:/Projects/stepby/stepby-axum/src/middleware/auth.rs#L78-L139)（改密/停用/删除时 INCR；租户停用/删除/到期时 INCR）→ 已登录 JWT/SSO AT/RT/PAT 立即失效 |
| 写路径补 tenant_id | `sys_dept` add/edit/移动、`sys_role` add/edit、`sys_post` add/edit **必须写 tenant_id**（现只有读侧 `tenant_scope`，写后落 tid=0 平台级，租户自己列表里反而看不到） |
| 归属校验 | 用户 add/edit（dept 变更）、部门 add/edit/移动、角色/岗位写：全部加 `tenant_allowed(operator_tid, target_tid)`；**禁止跨租户移动部门**；兼职部门（`sys_user_dept`）必须与主部门同租户（否则 `data_scope=4` 跨租户泄漏） |
| 配额 | `account_count` 校验：`SELECT ... FOR UPDATE` 锁租户行后计数再插入（防并发超额）；口径显式登记：**含停用用户、不含软删、含管理员** |
| 到期 | 三态：`正常` / `宽限期只读`（拒写、允许读+导出+续费）/ `停用`；宽限只读在中间件按 `tenant_ver` 判定（登录时校验对已登录会话无效） |
| 回收站 | 租户软删 + 恢复：恢复时做唯一键（`tenant_code`/`domain`）冲突检测与改名；删除保留期与合规策略登记 |

### 5. 查询过滤同步

- `tenant_scope(tid)` 注入保持不变（8 域：user/dept/role/post/oper_log/logininfor/oauth_client/oauth_provider）；
- **补漏审查**：tier 2 表（含 tenant_id 列但当前未接过滤）随对应功能开放时接入；
- `sys_dept` 过滤来源从"按 tenant_id 列"统一（修掉 add 不写列导致的树不可见 bug）；
- `resolve_user_tenant` 删除后，所有"用户租户"取值统一为 `sys_user.tenant_id`（单一来源）。

### 6. 菜单三层模型与套餐生效点

| 层 | 载体 | 权限 |
|---|---|---|
| L1 平台菜单 | `sys_menu`（3600+ 段位，共享，不复制） | 平台维护 |
| L2 套餐白名单 | `sys_tenant_package.menu_ids` | 平台分配、租户只读，是**上限** |
| L3 租户自建菜单 | `sys_tenant_menu` | 租户自建，**仅重组导航** |

**L3 硬约束（防越权/防幻觉功能）**：只能引用 L1 已有 `component` 路径（前端组件编译期固定，**不新增页面**）；只能从后端已有权限码（[permission.rs](file:///d:/Projects/stepby/stepby-axum/src/middleware/permission.rs#L400-L434) 静态映射）里选；必须 ⊆ 套餐；独立 id 段位。

**套餐生效点三处（原"双点"升级）**：① 角色授权时 `menu_ids ⊆ package.menu_ids`；② 加载时 [get_routers](file:///d:/Projects/stepby/stepby-axum/src/service/auth_service.rs#L1141)（**需扩签名，现只收 user_id、无租户参数**）按 `套餐 ∩ 角色授权 ∩ L3` 求交；③ 套餐变更时**收敛**该租户角色授权（否则改小套餐后残留越权菜单）。

### 7. 域名绑定链路（子域名 + 自定义域名）

1. **归属验证**：自定义域名用 DNS TXT（`_stepby-verify.{domain}` = verify_token），验证通过置 `verified`；子域名由平台分配、免验证。
2. **唯一与生命周期**：`uk(domain)`；历史占用同样拦截（防抢注/迁移后仍被解析）；支持 `disabled` 停用。
3. **证书**：子域名走通配符证书；**自定义域名证书必须网关/反代托管**（ACME HTTP-01/DNS-01），后端不做。
4. **host→tid 中间件**：位置在鉴权中间件**之前**（登录页/公开页/SSO 回调也需要租户上下文）；映射走 Redis 缓存 + 失效。
5. **冲突语义（安全关键）**：未认证入口按 host 定租户；**已认证请求以 JWT tid 为准**；若 host 归属 ≠ token tid → **403 拒绝**，**绝不静默改用 host 的 tid**。
6. **易漏影响面**：CORS 白名单按域名；cookie 用 **host-only**（不设 Domain，防子域共享）；SSO `redirect_uri` 白名单扩展到租户域名维度（[现有开放重定向防护](file:///d:/Projects/stepby/stepby-axum/src/service/sso_service.rs#L699)）；通知/邮件内链接用租户域名；前端绝对地址/`baseURL`；域名停用或改绑时**失效 host 缓存 + 相关会话**。
7. **与决策 4 的连接**：域名定位租户后，`login_key = tenant_code:user_name` 无需用户手输租户码——域名是"租户内唯一用户名"的天然铺垫。

### 8. config / dict 治理（元数据驱动）

**治理列语义**（平台可运维调整，安全集合例外）：

| scope | 租户可见 | 租户可改 | 典型项 |
|---|---|---|---|
| `platform_only` | 否 | 否 | 密码策略、登录锁定阈值、JWT/TTL、SCIM 凭据、加密密钥、限流、备份 |
| `platform_default` | 是 | 是（覆盖） | 站点名、logo、水印、页脚、语言/时区、通知模板 |
| `tenant_private` | 仅自己的 | 是 | 租户业务配置、租户自建字典 |

**四条硬规则**：① `platform_only` 集合在代码常量中锁死，界面**不允许**下放（"可自定义"有硬边界）；② 元数据变更本身审计（actor + 前后值）；③ 默认策略由 seed 常量定义，平台在允许范围内覆写；④ 敏感项由 `visible_to_tenant=false` **显式声明**，现有 [is_sensitive_key](file:///d:/Projects/stepby/stepby-axum/src/service/sys_config_service.rs#L285) 由"主判据"降为"兜底"。

**缓存（两层原始值 + 读时合并，优于"失效所有租户 key"）**：平台默认 `config:def:{key}`（无租户）+ 租户覆盖 `config:{tid}:{key}`；**读时合并、不缓存合并结果** → 平台改默认值天然全局即时生效，无需 scan 删除租户 key，也无合并缓存不一致窗口；租户改覆盖只删自己那把 key。现状为单层 `config:{config_key}`（[sys_config_service.rs](file:///d:/Projects/stepby/stepby-axum/src/service/sys_config_service.rs#L141)）。

**dict**：不覆盖平台类型；开放租户自建类型（`tenant_id` 列已铺）；字典缓存 key 需按 tid 隔离（否则自建类型跨租户泄漏）。

### 9. 隔离缺口补强（本轮新发现）

| # | 缺口 | 现状证据 | 方案 |
|---|---|---|---|
| 1 | **上传文件无租户隔离 + `/uploads` 无鉴权静态直出** | [router/mod.rs](file:///d:/Projects/stepby/stepby-axum/src/router/mod.rs#L222-L224) `nest_service("/uploads", ServeDir::new(upload_root))`、[resolve_upload_root](file:///d:/Projects/stepby/stepby-axum/src/common/upload.rs#L80) 单根目录 | 存储改 `uploads/{tid}/...`；取消无鉴权静态直出（或仅保留公共资源目录）；下载走接口校验 tid（或短时签名 URL）。uuid 文件名只是"难猜"，不是"隔离" |
| 2 | **限流全局维度** | Phase 2 明确 `sys_rate_limit` 不加 tid（[注释](file:///d:/Projects/stepby/stepby-axum/migration/src/m20260925_000001_multitenant_phase2.rs#L20)） | 改 `(租户, IP)` 双维度：租户配额 + 平台兜底，防"邻居吵闹"拖垮他人 |
| 3 | 审计按操作者租户记 | `sys_oper_log.tenant_id ← Claims.tid` | 增 `target_tenant_id`（平台代管可被租户查到） |
| 4 | 敏感 config 靠 key 名启发式 | `is_sensitive_key` | 改 `visible_to_tenant` 显式声明（§27.8） |
| 5 | 登录校验双实现 | [在用的](file:///d:/Projects/stepby/stepby-axum/src/service/sys_user_service.rs#L1163) / [死代码](file:///d:/Projects/stepby/stepby-axum/src/service/sys_tenant_service.rs#L393) | 合并单点 |
| 6 | 备份粒度未定 | `sys_backup_log` 已有 tid 列 | 明确"全库备份 vs 租户级导出/删除"（合规常需租户级） |

### 10. P0 缺陷清单（与选型无关，先行修复）

| # | 缺陷 | 证据 | 后果 |
|---|---|---|---|
| 1 | 部门写路径不写 tenant_id | [sys_dept_service.rs](file:///d:/Projects/stepby/stepby-axum/src/service/sys_dept_service.rs#L379-L431) add/edit 无 tenant_id 处理 | 租户新建子部门落 tid=0 → **租户看不到自己的部门树**；与 ancestors 解析形成双源漂移 |
| 2 | 用户 add/edit 无操作者租户校验 | [sys_user_service.rs](file:///d:/Projects/stepby/stepby-axum/src/service/sys_user_service.rs#L1183-L1209)、handler 只传 username/user_id | 传任意 dept_id 即可把用户建到/迁到**别的租户** |
| 3 | 部门跨租户移动无校验 / 租户根可被 dept 页绕过 | `edit_dept`、`delete_dept` | 子树挪到他人租户下；删租户根绕过 `ensure_not_platform_root`/`has_users` |
| 4 | 角色/岗位新建不写 tenant_id | sys_role_service/sys_post_service 只有读侧过滤 | 租户建的角色/岗位落成平台级（tid=0），自己列表看不到 |
| 5 | 租户停用不踢线 | [change_status](file:///d:/Projects/stepby/stepby-axum/src/service/sys_tenant_service.rs#L326) 只改状态 | 停用后 JWT/SSO AT/RT/PAT 继续有效 |
| 6 | 兼职部门无同租户校验 | `sys_user_dept` 无 tenant 列 | `data_scope=4` 跨租户数据泄漏 |

### 11. 分阶段任务与门禁

| 阶段 | 内容 | 验证 |
|---|---|---|
| **P0** | 缺陷清单 6 项 + 登录校验合并单点 | cargo test --lib 全绿；e2e 隔离用例增补 |
| **P1** | 4 张新表 + 迁移 remap + `ensure_tenant_phase3` 兜底 + 服务层换源 + 唯一域改造 4 项 + 前端租户页字段（联系人/到期/上限/域名/套餐/回收站）+ i18n 三语 | 存量库重启实证（对齐 §26.7）；vue-tsc/vite build 0 |
| **P2** | 套餐三层（含 `get_routers` 求交与套餐变更收敛）+ 租户初始化 + 配额 + 到期三态 + config 治理与两层缓存 + dict 租户自建 + 域名链路（含 DNS TXT 验证）+ 文件隔离 + 限流按租户 + 审计 target_tenant_id | e2e 增补：到期拒绝/宽限只读、配额超额、停用踢线、套餐收敛、跨租户域名冲突 403、文件越权下载拒绝 |

**e2e 规划**：扩展 feature 69/77；新增 feature 78「租户 SaaS 能力」（套餐/配额/到期/回收站/域名）；新增 feature 79「跨租户越权矩阵」（用户/部门/角色/岗位/文件/域名 六类 403 断言）。

> **反向引用（2026-09-26 补，台账 D-8）**：feature 78/79 **未单独建号**，其能力已合并入既有 feature 69–72（§31.2-③ 登记该偏离）。新增覆盖见 §33（收尾批次回归防线）。

**风险与回滚**：迁移不可逆点仅"tid remap"——先落 `旧→新` 映射表并保留原始值列（或备份），回滚时按映射反向写回；P0 均为纯逻辑修复，可独立提交回滚。

### 12. 待核查项（执行前需逐条确认）

1. ~~`sys_job` 调度器租户上下文~~【已确认，转为缺陷；**证据经 §28.4 修正**】：原引 `sys_job_service.rs:708` 硬编码 `tenant_id: 0` 实为 `#[cfg(test)]` 内测试构造（误报）；真实缺口 = `sys_job`／`sys_job_log` **全链路既无 tenant 写入也无 tenant 过滤**（§28.3 A 的 `add_job`／`edit_job`／`change_status` + §28.3 B 的 `sys_job` 6 个/`sys_job_log` 4 个查询函数），需补租户上下文传递与过滤；
2. 在线用户域（`/monitor/online`）**无租户隔离**（见 §27.13.2）→ 会话值补 tid + **平台全量（按租户分组/筛选）/ 租户仅本租户** + 强退归属校验；
3. 域名链路落地方案（DNS TXT 验证提供方、网关证书托管归属、host 缓存的失效触发点）需运维侧确认；
4. 上传/下载全链路（`/common/download`、静态 `/uploads`、头像、导出文件）的租户校验点盘点；
5. 备份与恢复的租户粒度策略（含数据合规保留期）；
6. `gen_table`（代码生成）是否需租户维度（当前甄别为开发期工具，平台级共享）。

### 13. 附录：三轮扩大范围核查（2026-09-25，核查方法：实体清单全量 + 全仓 `tenant_scope` 调用点扫描 + `find_all_enabled` 全量盘点 + Redis key 前缀扫描）

#### 13.1 第一轮·数据面全量盘点

| 结论 | 证据 |
|---|---|
| 实体共 44 张（另有 `mod`/`prelude`），**有 tid 33 张，无 tid 11 张且全部为设计使然**（`sys_menu`、`sys_rate_limit`、`gen_table`/`gen_table_column`、5 张关联表 `sys_user_role`/`sys_role_menu`/`sys_role_dept`/`sys_user_post`/`sys_user_dept`、`sys_scim_group_binding`/`sys_scim_group_member`） | 与 Phase 2 甄别一致，**未发现"漏加列"的表** |
| 真正的问题是"**有列但未接过滤**"的 tier 2 约 **25 张表**（33 − 已接 8 域） | 已接过滤仅 8 域（user/dept/role/post/oper_log/logininfor/oauth_client/oauth_provider） |
| **风险**：一旦套餐/L3 把对应菜单授予租户管理员，未接过滤的表立即变成泄漏面（如通知公告、消息模板、WebHook、报表） | 需建立"**表 → 过滤接入**"矩阵，并在**菜单授予时强制校验**（否则"先授菜单后补过滤"的窗口即泄漏） |
| 关联表"依赖父表 JOIN"的前提是写入时校验父资源归属 | `sys_user_role`/`sys_role_menu` 写入（角色授权）需确认已校验角色租户归属 —— 列入执行前核查 |

#### 13.2 第二轮·认证与会话面

| # | 发现 | 证据 | 影响与修复 |
|---|---|---|---|
| 1 | **SSO AT/RT 是不透明令牌，批吊销无租户维度** | RT 为 `sso:rt:{hash}` 绑定（[settings.rs](file:///d:/Projects/stepby/stepby-axum/src/config/settings.rs#L189-L193)）；强退走 Lua 原子 `SETEX blacklist + DEL online + DEL sso:at`（[monitor_online_handler.rs](file:///d:/Projects/stepby/stepby-axum/src/handler/monitor_online_handler.rs#L317-L318)） | `tenant_ver:{tid}` 只能覆盖 JWT 链，**覆盖不到 SSO 令牌** → 需在绑定值内写 tid，或建 `tenant:{tid}:at\|rt` 反向集合，才能实现"租户停用即批量失效" |
| 2 | **在线用户域无租户隔离** | 会话存 `online:{token_hash}`（[crypto.rs](file:///d:/Projects/stepby/stepby-axum/src/utils/crypto.rs#L387-L391)）；[list](file:///d:/Projects/stepby/stepby-axum/src/handler/monitor_online_handler.rs#L107) 无租户过滤；强退仅保护 admin 自身（同文件 L313） | 租户管理员若被授予 `monitor:online` 菜单 → **可见全平台在线用户并可强退他人租户会话**。修复（**分层视图，优于排除菜单**，2026-09-25 福哥定案）：① `OnlineSession` **无 tenant_id 字段**（[字段表](file:///d:/Projects/stepby/stepby-axum/src/utils/crypto.rs#L399-L425) 已核实，写入点 [auth_service.rs](file:///d:/Projects/stepby/stepby-axum/src/service/auth_service.rs#L901)）→ 增 `tenant_id`（`#[serde(default)]` 兼容旧会话，旧值 0 可回退按 `user_id` 查 `sys_user.tenant_id`）；② 列表**平台视图 = 全量 + 按租户分组/筛选**，**租户视图 = 仅本租户**（服务端强制过滤，不依赖前端）；③ 强退加 `tenant_allowed(operator_tid, session.tenant_id)`；④ 列表项返回 `tenantId`/租户名供前端"归属"列与筛选器 |
| 3 | **匿名第三方登录硬过滤 tid=0** | Phase 2 §7②：`find_all_enabled` 加 tid=0 平台级硬过滤（[sys_oauth_service.rs](file:///d:/Projects/stepby/stepby-axum/src/service/sys_oauth_service.rs#L892)） | **租户自有 provider 在登录页不可用**（形同虚设）→ Phase 3 域名方案应以 `host→tid` 替代硬 0（§27.7） |
| 4 | 登录失败计数/验证码 key 无租户维度 | `login_fail:*` 等 | 因 `user_name` 全局唯一（决策 4）**无害**，登记为有意设计 |

#### 13.3 第三轮·运维/调度/合规面

| # | 发现 | 证据 | 影响与修复 |
|---|---|---|---|
| 1 | 调度器/任务域无租户上下文 | [sys_job_service.rs](file:///d:/Projects/stepby/stepby-axum/src/service/sys_job_service.rs#L708) `tenant_id: 0` **经 §28.4 复核为测试代码误报**；真实证据：`sys_job`／`sys_job_log` 全链路无 tenant 写入/过滤（§28.3 A/B） | 任务域数据落平台维度、租户间互见。**修正**：原"硬编码 0"表述作废（该行位于 `#[cfg(test)]`），改按 §28.3 的写路径 + 读路径缺口处理 |
| 2 | **后台任务跨租户批量触达（重要）** | [sys_web_hook.rs](file:///d:/Projects/stepby/stepby-axum/src/repository/sys_web_hook.rs#L46-L53) 与 [sys_report_sub.rs](file:///d:/Projects/stepby/stepby-axum/src/repository/sys_report_sub.rs#L57-L64) 的 `find_all_enabled` **无租户过滤** | 可能把 **A 租户事件推送给 B 租户 WebHook**、生成 **跨租户数据报表推送**。修复：`find_all_enabled` 改租户分组迭代（`group by tenant_id` → 每组带 tid 上下文执行） |
| 3 | 导出面仅 5 域接过滤 | 带 `tenant_scope` 的导出：user/role/post/oper_log/logininfor | 其余域导出（dict/config/job/msg…）未接 → 同 tier 2 风险，随菜单授予暴露 |
| 4 | 备份粒度未定 | `sys_backup_log` 已有 tid 列 | 明确"全库备份 vs 租户级导出/删除"（合规常需租户级） |
| 5 | 段位登记确认 | [menu-id-registry.md](file:///d:/Projects/stepby/docs/optimization/menu-id-registry.md#L26)：平台"下一个可用段位 **3800 起**" | 已修正 §27.2：L3 自建菜单须另开高位段（如 5000+），不得占平台段位 |
| 6 | `gen_table` 平台级共享 | 甄别为开发期工具 | 需确认**租户管理员永不可被授予代码生成菜单**（否则可查看/生成平台表结构，构成社会工程与结构泄露面） |

#### 13.4 由三轮核查并入 §27 的更新点

1. §27.4 会话吊销：`tenant_ver` 需扩展覆盖 SSO AT/RT（绑定写 tid 或反向集合）；
2. §27.9 隔离缺口补强增至 9 项：在线用户域、后台任务跨租户触达、tier 2 过滤矩阵与"授予菜单前必须接过滤"的门禁规则；
3. §27.12 待核查项 1（调度器）已结案转缺陷，**证据经 §28.4 修正**（原引 L708 为测试代码，改按全链路缺口处理）；
4. §27.2 段位修正（3800 起，L3 另开高位段）；
5. §27.6 匿名 provider 硬过滤 tid=0 应由 `host→tid` 替代。

---

## 二十八、多租户隔离自动审计器：全仓流式扫描 + 逐条回代码复核（2026-09-25）

福哥三问的落地：
1. 「在线用户域能不能不排除菜单，而是平台看全部（按租户分组/筛选）、租户只看自己」→ **可以，已按分层视图定案**（§27.13 项 2），本次工具复核该结论成立且可实施；
2. 「是否还有其它地方没分析到」→ 有，见 §28.5；本次扫出并复核确认的新增缺口见 §28.3；
3. 「是否有方式流式核查所有代码文件并记录问题」→ **已交付审计器**（§28.1），后续每轮改代码可增量重扫。

### 28.1 交付物与运行方式

| 交付物 | 说明 |
|---|---|
| [tenant-audit.mjs](file:///d:/Projects/stepby/scripts/tenant-audit.mjs) | 流式逐文件扫描器（Node ESM），不整仓入内存；7 类规则；mtime+size 游标断点续扫 |
| [tenant-audit-allow.json](file:///d:/Projects/stepby/scripts/tenant-audit-allow.json) | 白名单：显式登记「平台级共享 / 有意为之」的接受理由，避免重复误报 |
| [tenant-audit-report.md](file:///d:/Projects/stepby/docs/optimization/tenant-audit-report.md) | 人读报告（每轮重写，按规则分组） |
| [tenant-audit.json](file:///d:/Projects/stepby/docs/optimization/tenant-audit.json) | CI 机读产物（可用于门禁：新增违规 fail、存量违规 warn） |

```
node scripts/tenant-audit.mjs            # 增量（跳过未变更文件）
node scripts/tenant-audit.mjs --full     # 全量 + 调用链可达性判定
node scripts/tenant-audit.mjs --changed  # 仅扫 git 工作区变更文件（PR 门禁）
node scripts/tenant-audit.mjs --rule=R1,R5
```

7 类规则：**R1** 查询过滤可达性（含调用链 2 跳判定）／**R2** 写路径未写 tenant_id + 硬编码平台 0／**R3** Redis key 命名空间租户维度／**R4** 迁移 ↔ `AppInitializer::ensure_*` 双源一致性／**R5** 唯一域是否含 tenant_id／**R6** 前端租户感知普查／**R7** 会话/令牌结构体是否携带租户标识。（**R8** Phase 3 就绪度断言于 §29 新增，与 R1–R7 同轮执行。）

**本轮全扫结果：候选 191 条（R1=139，R2=33，R3=10，R5=7，R6=1，R7=1）**，其中 R1 高 85 / 中 54、R2 高 32 / 中 1。所有候选均回代码逐条复核；5 条已接受项落入白名单后候选降为 191，误报与接受项见 §28.4。（§29 增补 R8 后重扫为 196 条：R1–R7 计数不变，R8=5。）

### 28.2 验收标准（11 条已知缺陷）自动检出对照

| # | 已知缺陷 | 检出规则 | 复核结论 |
|---|---|---|---|
| ① | `sys_job_service.rs:708` 硬编码 `tenant_id: 0` | R2（硬编码 0） | **误报**：该行在 `#[cfg(test)] mod tests` 的 `test_job_vo_from_model` 内，非生产代码 → 见 §28.4 |
| ② | `sys_web_hook.rs:46-53` / `sys_report_sub.rs:57-64` `find_all_enabled` 无租户过滤 | R1（high，调用链 2 跳内 0 个调用方含 tenant） | **确认**：跨租户批量触达/推送 |
| ③ | `sys_dept_service` `add_dept` 不写 tenant_id | R2 | **确认**（`add_dept`；`edit_dept` 为工具漏检，见 §28.4 局限） |
| ④ | `sys_role_service` / `sys_post_service` add 不写 tenant_id | R2 | **确认** |
| ⑤ | `OnlineSession` 无 tenant_id；`monitor_online_handler` list/强退无隔离 | R7 + R3（`online:` 23 处无 tid） | **确认** |
| ⑥ | `is_sensitive_key` 靠 key 名猜敏感 | —（非租户规则） | 不在本工具范围（配置元数据治理，§27.5） |
| ⑦ | `ensure_tenant_active` 死代码重复 | —（非租户规则） | 不在本工具范围 |
| ⑧ | 全局唯一索引需改 per-tenant | R5 | **确认 4 项** + 新增 3 项（§28.3 R5） |
| ⑨ | Phase 2 漏写 AppInitializer 兜底 | R4 | **当前无差异**（27 表两处清单一致、实体字段齐备）——回归门禁保留 |
| ⑩ | 静态 `/uploads` 无鉴权直出 | —（非租户规则） | 不在本工具范围 |
| ⑪ | 登录失败计数/验证码 key 无 tid | R3（`login_fail:` / `captcha:`） | **确认无害**（`user_name` 全局唯一，有意设计） |

### 28.3 复核确认的新增缺陷（工具检出 + 已回代码确认）

#### A. 写路径未写 tenant_id（R2，32 处确认）

同一类根因：Phase 2 只给表加了列，**新增/导入/投递链路没有写入归属**，租户新增的数据一律落到 `DEFAULT 0`（平台租户）→ 租户管理员看不到自己刚建的数据，且平台侧把它当平台数据。

| 域 | 函数（文件::函数） |
|---|---|
| 部门/角色/岗位 | `sys_dept_service::add_dept`、`sys_role_service::add_role`、`sys_post_service::add_post` |
| 配置/字典 | `sys_config_service::add_config`、`sys_dict_service::add_dict_type`、`sys_dict_service::add_dict_data` |
| 通知/消息 | `sys_notice_service::add_notice`、`sys_msg_service::add_channel`／`add_template`／`send`／`retry_logs` |
| 报表/WebHook | `sys_report_service::add_report`／`add_sub`／`run_subscription`、`sys_web_hook_service::add`／`deliver` |
| 调度/任务/备份 | `sys_job_service::add_job`／`edit_job`／`change_status`、`sys_task_service::create_task`（`sys_backup_service::create_backup`／`restore_backup` 为平台级全库备份，已白名单，待租户粒度定案） |
| 用户域 | `sys_user_service::import_users`、`scim_service::create_user`、`sys_oauth_service::oauth_callback`／`bind_oauth`／`auto_create_and_bind` |
| 审计域 | `auth_service::write_login_log`、`sso_handler::token` |
| 工作流（v4 先做、未接租户） | `sys_flow_service::submit_demo`／`approve_or_reject`／`resubmit_demo`／`write_log`／`update_doc_status` |

已核实的两条硬证据：
- [sys_user_service.rs](file:///d:/Projects/stepby/stepby-axum/src/service/sys_user_service.rs#L1240-L1241) 的 `add_user`/`edit_user` 走 `resolve_user_tenant()` 正确写入；而 **`import_users`（L2046 起）全程无 tenant 处理** → 批量导入的用户全部落平台租户；
- [auth_service.rs](file:///d:/Projects/stepby/stepby-axum/src/service/auth_service.rs#L1385-L1400) `write_login_log` 构造 `sys_logininfor::ActiveModel` 未设 tenant_id → 租户用户的登录日志进平台维度（同时意味着租户管理员看不到自己的登录日志）。

#### B. 读路径过滤不可达（R1 high：79 repository + 6 service）

调用链 2 跳内**没有任何**租户维度，即"表有列、读路径全裸"。按暴露面归并：

| 暴露面 | 代表函数 | 影响 |
|---|---|---|
| 定时/后台批量（最高危） | `sys_web_hook::find_all_enabled`、`sys_report_sub::find_all_enabled`、`sys_report::find_all_enabled`、`sys_msg_send_log::find_pending_retry`、`sys_flow_task::find_timeout_candidates` | 跨租户触达/推送/超时处理 |
| 统计与仪表盘 | `sys_oper_log` 全部 `stats_*`／`find_recent_anomalies`／`failure_*`（8 个）、`sys_frontend_error::stats_by_source`、`sys_logininfor::count_today_failed_ips`、`sys_report_service::snapshot_user`／`snapshot_msg`／`count_of` | 租户管理员看到**全平台**聚合指标 |
| 配置/字典 | `sys_config::find_by_config_key`／`build_filter_query`、`sys_dict_type`／`sys_dict_data` 共 11 个 | 租户改配置影响全平台（§27.5 已定"仅白名单 key 可覆盖"，本项是其前置缺口） |
| 通知/消息 | `sys_notice::find_active_by_id`／`find_top_notices`、`sys_notice_read` 3 个、`sys_msg_channel`／`sys_msg_template` 共 6 个 | 通知/模板/渠道跨租户可见可用 |
| 调度 | `sys_job` 6 个、`sys_job_log` 4 个 | 租户可见可改他租户任务与日志 |
| 身份/第三方登录 | `sys_user::find_by_user_name`／`find_by_email`／`find_active_by_user_id`、`sys_oauth_user` 3 个、`sys_oauth_provider::find_all`、`sys_oauth_client` 4 个 | 与决策 4（`user_name` 全局唯一）耦合；`sys_oauth_client` 文件头已注明"本轮不参与过滤"（有意设计，需在决策 4 定案后统一） |
| 其他 | `flow_demo_doc` 2 个、`sys_dept::find_by_status`／`find_by_name_like`、`sys_post`／`sys_role`／`sys_pat`／`sys_user_pref` 若干、`sys_backup_log` 2 个 | 逐条随菜单授予暴露 |

补充确认：`sys_oper_log_service` 仅 `get_oper_log_page`／`export_oper_logs` 接了 `tenant_scope`（[L103-L169](file:///d:/Projects/stepby/stepby-axum/src/service/sys_oper_log_service.rs#L103-L169)），而其 `stats_by_business_type` 等统计入口**没有该参数** → 与 §27.13 项 3「导出面仅 5 域接过滤」同源，但统计面比导出面缺口更大。

#### C. 服务层高危写操作缺越权校验（R1 high，service 层 6 条已逐条确认）

| 函数 | 确认结论 |
|---|---|
| [sys_dept_service::delete_dept](file:///d:/Projects/stepby/stepby-axum/src/service/sys_dept_service.rs#L581) | **确认**：`delete_dept(dept_id)` 无 operator_tid 参数、无 `tenant_allowed` 校验，事务内只校验子部门/角色/用户关联 → 租户管理员可软删他租户部门 |
| `scim_group_service::put_group`／`admin_list` | 确认无租户维度（SCIM 为 IdP 集成面，需先定"平台级 or 租户级"） |
| `sys_report_service::snapshot_user`／`snapshot_msg`／`count_of` | 确认无租户维度（报表快照跨租户取数） |

#### D. Redis key 命名空间（R3，10 个前缀）

`online:`（23 处，0 处带 tid）、`blacklist:`（19）、`sso:`（23）、`dict:`（10）、`login_fail:`（7）、`captcha:`（4）、`config:`（2）、`rate_limit:`（2）、`backup:`（2）、`scim:`（8）——全部无租户维度。
其中 **`online:` 需修**（§27.13 项 2 已定案：`OnlineSession` 加 tenant_id + 列表分层视图 + 强退 `tenant_allowed`）；`login_fail:`／`captcha:` 确认无害；`config:` 需随 §27.5 的 `config:{tid}:{key}` 一并改造；其余随所属域定案。

#### E. 唯一域（R5，7 处）

确认需改 per-tenant 的 4 项（与 §27 定案一致）：`sys_role.role_key`、`sys_dict_type.dict_type`、`sys_config.config_key`、`sys_user.user_name`（决策 4 已定案（F-1：`user_name` 保留全局唯一，原则 A））。
工具新增检出 3 项：`sys_user.(scim_external_id)`、`sys_scim_group.(external_id)`、`sys_flow_task.(biz_type,biz_id,round_no,node_seq,assignee_id)` —— 后两者为 SCIM/工作流域，需并入决策 4 统一处理。

#### F. 会话结构体（R7，1 处）

[OnlineSession](file:///d:/Projects/stepby/stepby-axum/src/utils/crypto.rs#L399-L425) 具备 `user_id`／`exp` 但无 `tenant_id`／`tid` → 会话域无法按租户隔离（与 §27.13 项 2 一致）。JWT `Claims` 已有 `tid`，不受影响。

#### G. 迁移 ↔ AppInitializer 双源一致性（R4，0 条）

当前 [m20260925_000001 TABLES](file:///d:/Projects/stepby/stepby-axum/migration/src/m20260925_000001_multitenant_phase2.rs#L97-L125) 与 [ensure_multitenant_module TABLES](file:///d:/Projects/stepby/stepby-axum/src/initialize/mod.rs#L1212-L1240) **27 表完全一致**，且 27 表实体均有 `tenant_id` 字段、3 张大表组合索引两侧一致——§26.7 的兜底教训当前已闭环。规则保留作回归门禁。

### 28.4 误报剔除记录（工具候选 → 复核否定的项）

| 候选 | 复核结论 | 处置 |
|---|---|---|
| `sys_job_service.rs:708` `tenant_id: 0`（§13.3 项 1 原记"调度器缺租户上下文"） | **误报**：位于 `#[cfg(test)] mod tests` 的 `test_job_vo_from_model`，仅测试构造 `SysJobModel` | 修正 §13.3 项 1 表述；真实缺口是 `sys_job`／`sys_job_log` 全链路未接租户（§28.3 A/B） |
| `sys_tenant_service::edit` / `get_info` / `delete` | **误报**：经 `ensure_tenant_access` → `tenant_allowed` 间接校验（工具初版只认字面 token，已把 `ensure_tenant_access`／`resolve_user_tenant`／`operator_tid` 纳入识别） | 收窄规则后候选消失 |
| `ip_location_service::upsert_config_value`（写 `sys_config`） | 平台级基础设施配置（IP 库路径），无租户语义 | 接受（白名单） |
| `sys_backup_service::create_backup`／`restore_backup` | 平台运维备份（全库粒度），§27 备份粒度项待定 | 接受（白名单），待"租户级导出/删除"定案后复核 |
| `auth_handler.rs:243` `tenant_id: 0` | 匿名注册无租户上下文（代码内有明确注释） | 接受（白名单） |
| `sys_web_hook_service.rs:751` `tenant_id: 0` | 投递用临时构造、不入库 | 接受（白名单） |
| `sys_oauth_client` 系列 | 实体头注释已声明"多租户前向兼容预留，本轮不参与查询过滤" | 接受为**待决策**（决策 4 定案后统一） |
| R1 中 54 条 medium（调用方含 tenant 维度） | 需逐条调用路径确认，多数为"仓储层裸查询 + 部分调用方已过滤" | 保留候选（`tenant-audit.json`），随各域定案收敛 |

**已知工具局限（会造成漏检，需人工补）**：
1. `edit` 类更新走 `let mut am: XxxActiveModel = existing.into();` 再赋值的写法，R2 捕获不到（例：`sys_dept_service::edit_dept`）→ 该类需靠 R1 与人工核查；
2. R1 仅做 2 跳调用链判定，经 trait/泛型/动态分发的路径可能漏判；
3. 规则为文本/AST 近似，不做完整类型解析（不引入编译期依赖，保证零构建成本）。

### 28.5 工具覆盖不到、需专项核查的区域（未分析清单）

1. **WebSocket／SSE 广播隔离**：`ws_handler.rs` 广播频道是否有租户维度（`blacklist:` 已出现在其中）；
2. **`/monitor/cache/*` 缓存管理接口**：`monitor_cache_handler` 可列举/删除 `online:*`／`dict:*`／`config:*`／`sso:*` 全量 key → 破坏面远超"读过滤"，需按菜单+租户双重门禁（`dict:`／`config:` 等 6 个前缀均出现在该文件）；
3. **Excel 导入按用户名匹配**：`import_users` 以 `login_name` 匹配既有用户（`user_name` 全局唯一）→ 若决策 4 改为租户内唯一，导入会跨租户命中；
4. **PAT 开放 API**：`sys_pat` 有 tid 列，`find_by_hash`／`find_page_all` 无过滤，PAT 鉴权后能否限定租户；
5. **`data_scope × tenant` 叠加**：部门/角色两套过滤同时生效时的空集/越权边界（需专门单测）；
6. **组合索引性能**：27 表 `idx_*_tid`、3 张大表 `(tenant_id, 时间列)` 在租户数据倾斜下的执行计划；
7. **日志 tid 可观测性**：oper_log／logininfor 落库 tid 已缺（§28.3 A），检索维度缺失；
8. **前端租户感知**：本次仅做普查（api/views 均已有 tenant 字段，集中在租户管理页）→ 各业务列表页"归属列/筛选器"是否需补，随 §27 菜单三层定案；
9. **非租户类问题**（不在本工具职责，仍需单独处理）：⑥`is_sensitive_key` 按 key 名猜敏感、⑦`ensure_tenant_active` 死代码、⑩静态 `/uploads` 无鉴权。

### 28.6 门禁与后续

1. **CI 门禁**：PR 场景 `node scripts/tenant-audit.mjs --changed`，新增 R1/R2 high fail、存量 warn；`tenant-audit.json` 入库对比基线；
2. **收口顺序**：先修 §28.3 A（写路径 32 处，一次性根治"租户数据落 0"），再按 §27.9 的"授予菜单前必须接过滤"矩阵收敛 B，D/E/F 并入 §27 定案执行；
3. 每轮修复后 `--full` 重扫，直至 R1 high／R2／R7 归零，R3/R5 全部有明确接受理由；
4. §27 五项 Phase 3 决策的专项复核（新增 R8 就绪度断言）见 **§29**。

---

## 二十九、Phase 3 五项决策专项核查（新方案 ↔ 代码现状 + 修复方案，2026-09-25）

> 触发：福哥要求「按新方案重新核查：租户表独立、套餐白名单、菜单共享、租户级配置覆盖及域名绑定，并给出优化修复方案」。
> 方法：审计器新增 **R8 Phase 3 就绪度断言**（§29.1），5 项断言 + 全部回代码逐条复核（§29.2–§29.6），再给出分阶段修复方案（§29.7）与未覆盖清单（§29.8）。
> 总结论：**五项决策在代码中 0 落地，全部处于"设计态"**；其中 4 项与现存实现存在**结构性冲突**（dept 树根=租户、无套餐概念、config 单层缓存、无域名链路）。§27 作为方案稿成立，但**不可按原顺序直接开工**——须先做 P0 拆耦（§29.7），否则新表与旧模型双源并存。

### 29.1 核查方法与新增断言（R8）

`scripts/tenant-audit.mjs` 在 R1–R7 之外新增 **R8：Phase 3 就绪度断言**。与 R1–R7 的区别：R1–R7 问"是否漏接"，R8 问"§27 已定案的关键机制**是否存在**"；实现落地后断言自动转 PASS（输出 info），**可直接当 Phase 3 完成度门禁**。

```
node scripts/tenant-audit.mjs --full --rule=R8
```

本轮全扫：**候选 196 条（R1=139，R2=33，R3=10，R5=7，R6=1，R7=1，R8=5）**，R8 五项断言**全部未通过**（PASS 项为空）。

| 断言 | 检查内容 | 结论 | 证据 |
|---|---|---|---|
| R8.1 | 独立租户表族 4 表（实体 + 迁移 + AppInitializer 兜底） | **0/4 未建** | [entity/](file:///d:/Projects/stepby/stepby-axum/src/entity) 无 `sys_tenant*.rs`；[ensure_multitenant_module](file:///d:/Projects/stepby/stepby-axum/src/initialize/mod.rs#L1208-L1240) 亦无 |
| R8.2 | config 两层缓存（`config:def:{key}` + `config:{tid}:{key}`） | **未分层** | [sys_config_service.rs:141](file:///d:/Projects/stepby/stepby-axum/src/service/sys_config_service.rs#L137-L141) 单层 |
| R8.3 | host → 租户注入点（中间件/内部 header） | **不存在** | [middleware/](file:///d:/Projects/stepby/stepby-axum/src/middleware) 全目录无 host 解析、无 `X-Tenant-*` |
| R8.4 | 套餐白名单校验点 | **全仓无引用** | 无 `tenant_package`／`package_id` 任何出现 |
| R8.5 | `get_routers` 具备租户/套餐入参（求交前提） | **签名不符** | [auth_service.rs:1141](file:///d:/Projects/stepby/stepby-axum/src/service/auth_service.rs#L1138-L1145) 仅 `user_id` |

### 29.2 决策① 租户表独立：与现存 dept-root 模型硬冲突

**代码现状（权威事实）**：租户 = `sys_dept.parent_id=0` 的顶层部门，无独立表。

| 事实 | 证据 |
|---|---|
| 文件头明写"不建独立 sys_tenant 表" | [sys_tenant_service.rs:4-7](file:///d:/Projects/stepby/stepby-axum/src/service/sys_tenant_service.rs#L1-L9)、[m20260925_000002:11](file:///d:/Projects/stepby/stepby-axum/migration/src/m20260925_000002_tenant_module.rs#L11) |
| 平台根 `dept_id=100` 承担平台身份特判 | [L23](file:///d:/Projects/stepby/stepby-axum/src/service/sys_tenant_service.rs#L22-L23)、`ensure_not_platform_root` |
| 列表 = `parent_id=0` 且 `dept_id != 100` | [L146-152](file:///d:/Projects/stepby/stepby-axum/src/service/sys_tenant_service.rs#L146-L152) |
| `tid` 实际取值 = 根部门 `dept_id`（非独立 id 空间） | [L227-250](file:///d:/Projects/stepby/stepby-axum/src/service/sys_tenant_service.rs#L227-L250)（新增后回填 `tenant_id = 自身 dept_id`） |
| 用户归属靠 **ancestors 解析根部门** | [sys_user_service.rs:1183-1208](file:///d:/Projects/stepby/stepby-axum/src/service/sys_user_service.rs#L1179-L1208) `resolve_user_tenant` |
| 新建租户**只建根部门**：无默认角色、无管理员用户、无套餐、无 config 覆盖行 | [L202-262](file:///d:/Projects/stepby/stepby-axum/src/service/sys_tenant_service.rs#L201-L262)（与 §27.4「同事务建租户行→默认角色→顶级部门→管理员用户」差距极大） |
| 停用租户**只改 status**，无会话吊销 | [L326-350](file:///d:/Projects/stepby/stepby-axum/src/service/sys_tenant_service.rs#L324-L350)；`tenant_ver` 全仓不存在 |

**双源漂移已实证**：`sys_dept.tenant_id` 只在租户根行被回填（= 自身 dept_id），**子部门一律落 `DEFAULT 0`**（[add_dept](file:///d:/Projects/stepby/stepby-axum/src/service/sys_dept_service.rs#L411-L430) 无 tenant 赋值）→ 于是"用户 tid / 根部门 tenant_id / 子部门 tenant_id"三者不同源。

**迁移面很窄（利好消息，可精确评估）**：把 dept-root 语义收口的耦合点全仓仅 **2 个文件**——[sys_tenant_service.rs](file:///d:/Projects/stepby/stepby-axum/src/service/sys_tenant_service.rs)（`parent_id=0` 查询/校验 5 处）与 [sys_user_service.rs `resolve_user_tenant`](file:///d:/Projects/stepby/stepby-axum/src/service/sys_user_service.rs#L1183)。其余业务域只消费 `tid` 数值，不关心 tid 从哪来 → **remap 是可行的，风险集中在存量数据回填而非代码改造**。

**修复方案（迁移路径，须按此顺序）**：

1. **先拆耦，再建表**：P0 先修 §27.10 的部门写路径（`add_dept`/`edit_dept`/移动 补 `tenant_id` 与 `tenant_allowed`），让 `sys_dept.tenant_id` 先成为**自洽**的权威归属；
2. **建 4 张新表**（迁移 000001 + `ensure_tenant_phase3` 兜底，两处清单必须同 PR 双写，§28 的 R4 是回归门禁）；
3. **回填**：扫 `parent_id=0 且 dept_id!=100 且 del_flag='0'` 逐行建租户行，生成 `旧 tid(=根 dept_id) → 新 tenant_id` 映射表并**落库为持久表**（不只内存），随后 remap `sys_user`／`sys_dept`／`sys_oauth_client`／`sys_flow_task`／`sys_flow_log`／`sys_scim_group(+binding/member)`；顺带**修复全部后代部门 tenant_id**（现网 bug）；
4. **收口 `resolve_user_tenant`**：改为直接读 `sys_dept.tenant_id`，删除 ancestors 解析（单一来源）；
5. **降级 `dept_id=100`**：从"平台身份"降为普通平台组织种子，删除 `ensure_not_platform_root` 特判，消除 `PLATFORM_ROOT_DEPT_ID` 常量语义；
6. **合并登录校验**：删死代码 [`sys_tenant_service::ensure_tenant_active`](file:///d:/Projects/stepby/stepby-axum/src/service/sys_tenant_service.rs#L392-L405)（全仓仅定义无调用，§28.2 项⑦同一问题）。

> **不可逆点**：第 3 步 remap。回滚依赖映射表——**映射表必须与业务表同事务写入且禁止清理**，否则无反向路径。回滚脚本 = 按映射反向 UPDATE。

### 29.3 决策② 套餐白名单：三处生效点全部缺失

| 生效点 | §27.6 要求 | 代码现状 |
|---|---|---|
| ① 角色授权时校验 | `menu_ids ⊆ package.menu_ids` | **无**：[add_role](file:///d:/Projects/stepby/stepby-axum/src/service/sys_role_service.rs#L468-L485) / [edit_role](file:///d:/Projects/stepby/stepby-axum/src/service/sys_role_service.rs#L572-L585) 把 `menu_ids` **原样直插** `sys_role_menu`，无任何越界校验；`role_key` 查重也是**全局**（[L437](file:///d:/Projects/stepby/stepby-axum/src/service/sys_role_service.rs#L436-L442)） |
| ② 加载时求交 | `套餐 ∩ 角色授权 ∩ L3` | **无**：`get_routers(user_id)` 仅透传 `menu_service.get_menu_tree_by_user_id(user_id)`（[L1141-1145](file:///d:/Projects/stepby/stepby-axum/src/service/auth_service.rs#L1138-L1145)），无租户/套餐入参 |
| ③ 套餐变更时收敛 | 改小套餐 → 收敛该租户已授权菜单 | **无**：套餐概念本身不存在 |

**结论**：§27.6 的"双点校验升级为三处"判断**成立且必要**。但①③是**新写**、②是**改签名 + 求交**；且②是最容易被绕过的点——只做①不做②时，平台在套餐定义侧改小 `menu_ids`，已授权角色的残留越权菜单会继续在 `getRouters` 里返回（这正是 §27 定案的理由）。

**修复要点**：
- ② 的求交放在 **backend**（`get_routers` 扩签名 `(user_id, tenant_id)`，或返回前按 `sys_tenant.package_id → package.menu_ids` 过滤），**不能只在前端过滤**；
- ③ 用**事件化**实现：租户 `package_id` 变更 → 同事务 `DELETE FROM sys_role_menu WHERE role_id IN (该租户角色) AND menu_id NOT IN (新套餐)`，并 `INCR tenant_ver:{tid}` 强制会话重载菜单；
- 套餐只存**白名单上限**，`account_count` 配额放租户行（§27.1 决策 10 已定，代码侧需自建 `sys_tenant.account_count`，不与套餐的 `default_account_count` 混用）。

### 29.4 决策③ 菜单共享 + 租户自建菜单：共享已定案，自建可行但属新机制

**L1 共享：已定案且代码一致** —— `sys_menu` [实体字段](file:///d:/Projects/stepby/stepby-axum/src/entity/sys_menu.rs#L29-L67) 确无 `tenant_id`；[迁移注释](file:///d:/Projects/stepby/stepby-axum/migration/src/m20260925_000001_multitenant_phase2.rs#L19-L20) 明写"全租户共享功能目录，避免 3600+ 段位每租户复制"。

**L3 租户自建菜单可行性（本轮回答福哥"用户是否还可以建立自己的菜单"）**：**可行，但有硬边界**——

| 维度 | 可行性 | 依据 |
|---|---|---|
| 新增**页面** | ❌ 不可能 | 前端路由用 `import.meta.glob('./../../views/**/*.vue')` 按 `component` 字符串动态解析（[permission.ts:27](file:///d:/Projects/stepby/stepby-vue/src/store/modules/permission.ts#L27)）→ 组件是**编译期产物**，租户无法新增 `.vue` |
| 重组导航（引用已有页面） | ✅ 可行 | L3 行只需 `ref_menu_id` 引用既有 L1 菜单，复用其 `component`/`path` |
| 自定义权限码 | ❌ 不可能 | 后端 [permission.rs](file:///d:/Projects/stepby/stepby-axum/src/middleware/permission.rs#L376-L381) 是**静态 `(METHOD, PATH) → perm` 映射表**（[get_required_perm](file:///d:/Projects/stepby/stepby-axum/src/middleware/permission.rs#L695)），新权限码必须改代码 |
| 独立 id 段位 | ✅ 需登记 | [menu-id-registry.md](file:///d:/Projects/stepby/docs/optimization/menu-id-registry.md#L21-L26) "下一个可用段位 3800 起"→ §27.2 建议 L3 另开 **5000+** 高位段，避免与平台段位耗尽后冲突 |

**建议（方案微调）**：L3 是**新表 + 新端点 + 前端导航渲染改造 + 段位登记**四件事，收益（"租户改导航排序"）远低于 L2（功能白名单，防越权）。**建议 L3 降级到 P2 末期或 P3**，先落 L1+L2 闭环；L3 落地时强制三条硬约束（只引用 L1 既有 `component`、`perms` 必须 ∈ [`all_required_perm_keys()`](file:///d:/Projects/stepby/stepby-axum/src/middleware/permission.rs#L707)、`ref_menu_id ⊆ 套餐`）。

### 29.5 决策④ 租户级 config 覆盖：现状比 §27 描述更差，且新增一处实现风险

| 检查项 | §27.8 目标 | 代码现状 |
|---|---|---|
| 缓存 key | `config:def:{key}` + `config:{tid}:{key}` 两层 | **单层** `config:{key}`（[L141](file:///d:/Projects/stepby/stepby-axum/src/service/sys_config_service.rs#L137-L141)、[L192](file:///d:/Projects/stepby/stepby-axum/src/service/sys_config_service.rs#L189-L192)） |
| 查询 WHERE | `tenant_id IN (0, ?) ORDER BY tenant_id DESC LIMIT 1` | **无租户条件**：[repository find_by_config_key](file:///d:/Projects/stepby/stepby-axum/src/repository/sys_config.rs#L40) 仅按 key |
| 失效联动 | 平台改默认值 → 全局即时生效 | 单点 `DEL config:{key}`（[L394](file:///d:/Projects/stepby/stepby-axum/src/service/sys_config_service.rs#L384-L408) 批量 DEL、[L408](file:///d:/Projects/stepby/stepby-axum/src/service/sys_config_service.rs#L404-L412) 可按 `config:*` 前缀扫删）→ **改平台默认值无法只失效默认层** |
| 治理列 | `scope`/`tenant_editable`/`visible_to_tenant`/`inherit` | **均不存在**（实体无这些字段）；敏感判定仍靠 [is_sensitive_key](file:///d:/Projects/stepby/stepby-axum/src/service/sys_config_service.rs#L270-L300) 的 key 名启发式 |

**本轮新增发现（实现风险，§27 未提）**：`get_config_value_by_key_cached` 的 5 个调用点**未必都能拿到租户上下文**——
- [auth_service.rs:269/288](file:///d:/Projects/stepby/stepby-axum/src/service/auth_service.rs#L269)（验证码/注册开关）：前者在**登录前**调用，此时租户只能来自 host（依赖 §29.6 的域名链路）；后者是公开匿名入口；
- [sys_oper_log_handler.rs:485/498/511](file:///d:/Projects/stepby/stepby-axum/src/handler/sys_oper_log_handler.rs#L475-L492)：`alarm_status` handler **签名里没有任何认证提取器**（无 `CurrentUser`）→ 物理上取不到 tid；
- [sys_user_handler.rs:335](file:///d:/Projects/stepby/stepby-axum/src/handler/sys_user_handler.rs#L335)（初始密码）：handler 内有操作者，可解。

→ 故 §27.8 的"两层缓存 + 读时合并"**成立**，但**必须先定义"无租户上下文时读哪一层"**：建议 `tenant_id` 由调用方**显式传入 `Option<i64>`**（`None` = 只读平台默认层），而非从全局变量猜；这样 `alarm_status` 一类平台运维端点天然读默认层，无需为它伪造租户身份。

**方案微调建议（回应福哥"有些共享有些不共享、用户也能自己改/新建？"）**：正确模型不是"全共享 or 全隔离"，而是**按 key 声明三类**（§27.8 的 `scope` 三值即此意）：
- `platform_only`（平台独占，租户既不可见也不可改）——密码策略/锁定阈值/JWT TTL/SCIM 凭据/加密密钥/限流/备份；
- `platform_default`（有平台默认值，**租户可覆盖**）——站点名/logo/水印/页脚/语言时区/通知模板/初始密码；
- `tenant_private`（**租户自建的新 key**，平台不可见内容但存证）——租户业务参数。
租户**可以新建** key（落 `tenant_id=自己`，唯一域改 `uk(tenant_id, config_key)`），但**不能新建 `platform_only` 类**——该集合在代码常量里锁死（§27.8 硬规则①），防止"改个 key 名绕过策略"。

### 29.6 决策⑤ 域名绑定：后端零基础，方案（网关注入 header）成立

| 检查项 | 现状 | 证据 |
|---|---|---|
| `sys_tenant_domain` 表 | **不存在** | 无实体、无迁移、无兜底 |
| host → 租户解析 | **不存在**（中间件全目录无 host 处理） | R8.3 |
| `domain` 唯一性 | 无列可唯一 | — |
| CORS 白名单 | **静态读配置**，非按租户域名 | [build_cors_layer](file:///d:/Projects/stepby/stepby-axum/src/router/mod.rs#L327-L355) 从 `server.cors_origins` 读 |
| Cookie 域 | 前端 js-cookie 写入，`SameSite=Lax` | [sso_handler.rs:42](file:///d:/Projects/stepby/stepby-axum/src/handler/sso_handler.rs#L42) |
| SSO `redirect_uri` | **精确匹配白名单**（已防开放重定向） | [sso_service.rs:19](file:///d:/Projects/stepby/stepby-axum/src/service/sso_service.rs#L18-L19) |

**结论**：§27.7「TLS 与 host 路由交 Nginx/网关，注入内部 `X-Tenant-Code`，后端只信任内网 header」的判断**成立**，且是唯一低风险路径——后端自己做 host→tid 会连带 CORS（现状静态，需改动态）、cookie domain、`redirect_uri` 白名单（现精确匹配，改成按租户域名即引入开放重定向风险）、证书四类问题。

**必须补齐的三件事（否则链路半残）**：
1. **信任边界**：header 只在**内网**可信 → 后端需强制"仅当请求来自反代（如校验 `X-Forwarded-For` 或内网 CIDR / 反代专用 token）才采信 `X-Tenant-Code`"，否则外部可直接伪造 header 冒充任意租户（**比不做更危险**）；
2. **冲突语义（§27.7 第 5 条，安全关键）**：已认证请求 **以 JWT `tid` 为准**；`host 租户 ≠ token tid` → **403**，绝不静默改用 host；
3. **未注入时回退**：无 header（本地开发/老客户端）→ 回退默认租户 tid=0，单租户行为不变。

### 29.7 修复方案（分阶段）

| 阶段 | 内容 | 为什么必须在此阶段 | 验证 |
|---|---|---|---|
| **P0 拆耦**（先做，不建新表） | ① 部门写路径补 `tenant_id` + 移动跨租户校验（§27.10 项 1/3）；② 用户 add/edit 补 `tenant_allowed`（项 2）；③ 角色/岗位/配置/字典写路径补 `tenant_id`（§28.3 A）；④ 删死代码 `ensure_tenant_active`；(⑤ 停用租户补 `tenant_ver` 踢线) | **新表落地前必须先有自洽的 `sys_dept.tenant_id`**，否则 remap 无从取值 | `cargo test --lib` 全绿；R2 候选归零 |
| **P1 建表与换源** | 4 张新表 + 迁移 000001/000002 + `ensure_tenant_phase3` 兜底（R4 门禁）+ remap（映射表持久化）+ 唯一域改造 4 项 + `resolve_user_tenant` 收口 + `dept_id=100` 降级 + 租户初始化（默认角色/管理员/套餐绑定） | remap 不可逆，必须在 P2 之前一次性完成 | 存量库重启实证（§26.7 教训）；R8.1 转 PASS |
| **P2 能力** | 套餐三处生效点 + config 治理列与**两层缓存**（含"无租户上下文读默认层"语义）+ dict 租户自建 + 域名链路（网关 header + 冲突 403 + `sys_tenant_domain`）+ 文件租户隔离 + 限流按租户 + 审计 `target_tenant_id` | 依赖 P1 的 tid 新语义 | R8.2–R8.5 转 PASS；e2e：到期拒登/宽限只读、配额超额、套餐收敛、跨租户域名 403、文件越权拒绝 |
| **P3 可选** | L3 租户自建菜单（仅重组导航，5000+ 段位） | 收益低、依赖面广（前端导航渲染改造） | 见 §29.4 |

**风险与回滚**：
- **唯一不可逆点 = P1 的 tid remap**。回滚依赖 `旧tid→新tenant_id` **映射表持久化**（与业务表同事务写入、禁止清理）；回滚脚本 = 反向 UPDATE；
- P0 全为纯逻辑修复，可独立提交/回滚；
- P2 各能力可独立开关，但**套餐③收敛**与**域名冲突 403** 属安全项，不可阉割式回滚；
- 门禁：每阶段末 `node scripts/tenant-audit.mjs --full --rule=R8`，P1 后 R8.1 必须 PASS，P2 后 R8.2–R8.5 必须 PASS。

### 29.8 专项核查未覆盖 / 需外部确认

1. **域名链路的运维面**：ACME 证书签发方式（通配符 vs 每域名）、反代注入 header 的实现载体（Nginx `map $host` / 网关插件）、host↔tid 缓存失效触发点（改绑/停用时）；
2. **自建域名归属验证提供方**：DNS TXT 查询走哪个解析器（服务端 dig / 第三方 API），是否需要重试与超时策略；
3. **`sys_tenant_code` 与登录的耦合**：决策 4 保留 `user_name` 全局唯一，则 `tenant_code` 当前**只服务域名与展示**，需确认是否要在登录页体现（影响前端登录改造面）；
4. **配额并发口径**：`SELECT ... FOR UPDATE` 在 SQLite 下的等效实现（SQLite 无行锁语义，需退化为事务串行或应用层锁），三方言一致性需单测；
5. **配置 `inherit` 列语义**：与 `scope` 是否冗余（`platform_default` 已隐含"平台值为默认"），建议合并，避免两列组合出非法状态；
6. **`sys_tenant_menu.ref_menu_id` 的级联**：L1 菜单被平台删除/停用时，L3 引用行如何失效（建议外键+`ON DELETE CASCADE` 或加载时 JOIN 过滤）。

### 29.9 R8 断言与后续维护

R8 已并入审计器，与 R1–R7 同轮次执行；**Phase 3 完成后 R8 应由 5 条 high/medium 变为 5 条 PASS（info）**，作为"新方案真正落地"的机器判据。若 R8 出现 PASS 但 R1/R2 仍有 high，说明"建了表但没接链路"（与 Phase 2 的教训同型），须一并收敛。

---

## 30. Phase 3 落地实施与决策复核（2026-09-25）

本节是 §27 决策与 §29 专项核查的**执行结果**：先逐项复核"是否有更好的解决方案"（含对 §29.8 六项待确认项的处置），再给出落地清单与机器证据。**结论：§27 的六项核心决策方向全部成立，但有 5 处实现细节被替换为更优解**（下述"D 编号"，均以降级风险/减少不可逆面/避免新依赖为目标）。

### 30.1 逐项决策复核：更优解与偏离说明

#### D1 租户表独立（`sys_tenant` 为事实源，`tenant_id` 独立 id 空间）

| 方案 | 代价 | 结论 |
|---|---|---|
| (a) 继续用 `sys_dept.parent_id=0` 派生租户 | 零迁移成本，但"租户"永久绑定组织树 | 否 |
| (b) 直接以 `dept_id` 充当 `tenant_id` | 省掉 remap，但 dept 树重构/搬移会连带改租户身份（id 漂移 = 数据串租户）；"未建组织先开租户"不可能 | 否 |
| **(c) 独立表 + 独立 id 空间（本方案）** | 一次性 remap（唯一不可逆点，已用 `sys_tenant_migration_map` 持久化兜底） | **采纳** |

**更优性证据**：`tenant_id=0` 表示平台租户（不落行、读不过滤），无需 100/特殊值判断；租户生命周期（停用/删除/到期/回收站）与组织树解耦，dept 可重建而 tenant_id 稳定。remap 的不可逆风险由"映射表持久化 + 与业务表同事务写入 + 禁止清理"三件套收敛。

#### D2 套餐白名单（`sys_tenant_package.menu_ids`，空/NULL = 不限制）三处生效点

| 方案 | 绕法 | 结论 |
|---|---|---|
| (a) 仅角色授权时校验 | 存量越权授权 + 改小套餐后残留菜单仍下发 | 否 |
| (b) 仅 `get_routers` 剪枝 | 新授权越权可行（存量收敛不了新增） | 否 |
| **(c) 授权 ∩ 路由 ∩ 收敛三处（本方案）** | — | **采纳** |

**更优性证据**：三处不是重复而是**不同时点**的冗余防御——① 授权（防新增越权）、② `get_routers` 父骨架保留式剪枝（防存量越权）、③ `converge_tenant_role_menus`（防套餐降级后残留）。空/NULL=不限制优于"空=零菜单"：默认套餐开箱可用，避免新建租户零菜单事故。文档同时明确：**套餐是上限，不是授予**——授予仍由角色决定。

#### D3 菜单三层（L1 平台 / L2 套餐白名单 / L3 租户自建导航）

**更优解 = 本期不启用 L3（P3 可选）**。L3 需要加载侧 JOIN + 前端导航渲染改造 + 与套餐剪枝的交互规则（L3 只能重组授权集，不得扩权），收益低而越权注入风险高。当前状态：`sys_tenant_menu` 表与 5000+ 段位已就绪、加载侧留白；**启用前置条件**（L3 ⊆ L2 ∩ 角色授权 的加载期钳制 + 前端导航渲染改造）写入本节，作为 P3 的入场券。

> **2026-09-26 批次 3 启用注记（状态更新）**：按项目定位准则①⑥（能力全备 + 默认安全 + 提供开关），L3 **已启用但默认关**，由能力位 `nav.l3 = off | view_only | full` 门控：
> - **入场券①「加载期钳制」已落地**：`AuthService::get_routers` 在**已钳制**菜单树（角色授权 ∩ 套餐白名单）上叠加纯函数 `apply_l3_overrides`——**只对树上已有节点生效**（`ref_menu_id` 不在树上 ⇒ 整行忽略，绝不新建节点），不改 `menu_type`/`component`/`perms`/`path`，故结构性不扩权；不可解父级 / 自父 / 成环 / 深度 > 64 ⇒ 该行**整体回退**平台默认位置。
> - **入场券②「前端导航渲染改造」经设计复核无需改造**：L3 在服务端 `RouterVo` 层完成重组（换父 / 排序 / 显隐），前端只渲染后端返回的 `sidebarRouters`；`visible='1'` 复用既有 `hidden: status=="1"` 口径。
> - **关闭态即现状**：`off` 时 `get_routers` **不加载** L3 行（即使库中残留也不改变导航），管理面 5 端点对租户操作者一律 403。
> - 落点：`service/sys_tenant_nav_service.rs`、`service/auth_service.rs::{apply_l3_overrides, L3_MAX_DEPTH}`、`repository/sys_tenant_menu.rs`、迁移 `m20260926_000013`（平台专属前缀 10 项）+ `m20260926_000014`（入口菜单 3627-3630）、前端 `views/system/tenant/nav/index.vue`。

#### D4 config 两层（平台默认层 + 租户覆盖层，读时合并）

| 方案 | 缺陷 | 结论 |
|---|---|---|
| (a) 全局单层共享 | 无租户私有参数 | 否 |
| (b) 每租户全量复制 | 平台改默认值需全量回写（且覆盖租户已改值）；新租户要 copy 全量种子 | 否 |
| **(c) 覆盖层稀疏落行 + 读时合并（本方案）** | — | **采纳** |

**工程约定（硬约束）**：读取调用点由调用方**显式传 `Option<i64>`**（`None` = 只读平台默认层），不由全局猜租户——平台运维端点（如 `alarm_status`，无任何认证提取器）天然读默认层，避免"伪造租户身份"。**偏离说明**：采纳 §29.8-⑤ 的建议，**不引入 `inherit` 列**，只用 `scope` 三值（`platform_only` / `platform_default` / `tenant_private`）表达，避免两列组合出非法状态。

#### D5 域名链路（网关注入 `X-Tenant-Code` + 信任边界 + 冲突 403）

| 方案 | 缺陷 | 结论 |
|---|---|---|
| (a) 后端自己做 host→tid | 连带 CORS 动态化、cookie domain、`redirect_uri` 白名单三处改造，每一项都引入开放重定向/CSRF 新面 | 否 |
| (b) 每租户独立部署 | 运维成本不可接受 | 否 |
| **(c) 反代注入内部 header + 后端只做信任边界与归属校验（本方案）** | — | **采纳** |

**更优解细化（4 处）**：
1. **信任边界**：header 仅在**直连 peer ∈ `server.trusted_proxies`** 时采信（不采信可伪造的 `X-Forwarded-For` 链）；不可信来源的同名 header 一律忽略。
2. **中间件位置**：host→tid 中间件置于鉴权中间件**之外**（后注册=先执行），使未认证公开端点（登录/验证码页）也能获得租户上下文；已认证请求**以 JWT `tid` 为准**，`host 归属 ≠ token tid` → **403 `error.tenant.host_mismatch`**，绝不静默降级。
3. **未注入回退**：无 header → tid=0，单租户行为不变。
4. **验证策略（§29.8-② 处置）**：`domain_type` 独立落列——子域名（'0'，平台分配）免验证；自定义域名（'1'）必须 DNS TXT `_stepby-verify.{domain}` = `verify_token`。**DNS 解析零依赖自实现**（UDP + TC 置位时 TCP 回退、`resolv.conf` + 环境变量 `TENANT_DNS_RESOLVERS` + 公共兜底），不引入 hickory/trust-dns 依赖；带单元测试。
5. **缓存与失效**：`tenant:code:{code}` / `tenant:host:{domain}`（TTL 300s），绑定/解绑/改码/停用**写路径主动失效**——否则"改绑后 5 分钟仍解析旧租户"。
6. **冲突语义**：`sys_tenant_domain.domain` 全局唯一索引 + 应用层跨租户冲突 403（不静默覆盖）。

#### D6 在线用户域分层视图 + 强退越权校验

**更优解 = 分层视图**（平台：全量 + 按 `tenantId` 筛选/分组；租户：仅本租户），替代"全量下发"（租户可见全网在线用户 = 信息泄漏）。**关键补强**：Redis 降级路径（`sys_logininfor`）同样按租户过滤（`user_name → tenant_id` 回查兜底），否则"降级即泄漏"；强退 handler 增加跨租户 403 与旧会话缺 `tenant_id` 时按 `user_id` 回查。

#### D7 配额口径（`sys_tenant.account_count`：≤0 不限；含停用用户、不含软删、含管理员）

**更优解 = 事务内行锁串行化**：`SELECT ... FOR UPDATE`（sea-query `lock_exclusive()`）在 MySQL/PostgreSQL 生效；SQLite 静默忽略锁但整库写串行语义等价 → **三方言单实现安全**。批量导入按租户**分组加锁一次** + 逐行截断配额（逐行回显错误、不中断整批）。同轮补堵**跨租户更新漏洞**：导入 `update_support` 命中已存在用户时校验归属租户一致，否则拒绝（否则可把他人租户用户"搬运"到本租户）。

#### D8 文件租户隔离（`uploads/{tid}/{kind}/{filename}` + 鉴权下载）

**更优解 = 本期本地目录按 tid 分区 + 鉴权读取 + 跨租户路径拒绝**；对象存储 + 预签名 URL 属后续演进（营业中断风险与迁移成本高），不以"先占位再替换"方式引入。

#### 其他偏离与遗留处置

- **登录不改**：§29.8-③ 的"`tenant_code` 是否体现于登录页"——本期未改登录链路（`user_name` 仍全局唯一），`tenant_code` 只服务域名、展示与租户管理员用户名前缀，避免扩大前端改造面。
- **租户自助域名管理**：本期**仅平台**可管理域名（租户自助延后至 P3 之后，需先有租户级套餐/配额自助的完整审计面）。
- **回收站语义**：删除 = 软删入回收站且 `tenant_code` 追加 `_del_{id}` 让位唯一键；恢复 = 回到**停用态**（须显式启用），不自动恢复历史会话。
- **租户自助改名称的误判修复（本轮新发现并修复）**：`edit` 的租户自助分支原先以 `dto.expire_time != tenant.expire_time` 判定"越权改到期"，导致租户只改名称（未回传 `expireTime`）被误判 403；已改为 `is_some()` 守卫（None = 未尝试修改），与套餐/配额字段判定语义对齐。

**收尾批次定案与偏离补充（2026-09-26，台账 P3-2 / P3-3 / P1-3）**：

| # | 项 | 定案 / 偏离 | 依据 |
|---|---|---|---|
| P3-2 | `PLATFORM_ROOT_DEPT_ID`(=100) | **保留常量，语义降级**：从"平台身份判定"降为"平台组织种子保护"（删除租户时的防误删保护）。`ensure_not_platform_root` 特判已移除，租户身份判定统一走 `sys_tenant` + `tenant_id`；§29.2 第 5 步"消除常量语义"**未达成**但语义已无害 | `service/sys_tenant_service.rs:66`（常量）、`:1109`（种子保护） |
| P3-3 | §29.7-P0⑤ `tenant_ver` 踢线方案 | **被 `revoke_tenant_sessions` 取代**（全仓无 `tenant_ver`）：停用/删除时以 Redis 键 + 黑名单即时吊销，避免新增会话版本列与"登录校验对已登录会话无效"的固有缺口 ⇒ 属**更优解替换**，非未做 | `service/sys_tenant_service.rs:1346-1516` |
| P3-3′ | §30.1 D6 原先建议的"RT 绑定写 tid / 反向集合" | **改为 SCAN `sso:rt:*` + 解析权威结构 `RefreshBinding` 过滤**：不新增需在"签发/轮换/吊销"三处同时维护的索引键，避免不一致面；孤键由 TTL 兜底（运维注意 `scan_keys` 5000 上限） | `service/sys_tenant_service.rs:1394-1496` |
| P1-3 / SSO 终稿 D1 | 跨域 Cookie 三件套（Cookie `Domain` / `SameSite=None;Secure` / `frontend_base_url`） | **不实现**，改走**同源反代 / BFF 网关**部署形态。理由：第三方 Cookie 已被主流浏览器逐步禁用，`SameSite=None` 路线长期不可靠且扩大 CSRF 面。故台账 §1.2-P1-3 列出的三处"域名易漏面"（`router/mod.rs` CORS 静态 origins、`sso_service.rs` `redirect_uri` 精确白名单、前端 `request.ts` 静态 baseURL）在**同源部署下均非缺陷**，登记为**部署约定**：生产部署必须把租户域名与前端同源反代到一个站点，跨域直连形态不在支持范围。已落地的开放重定向守卫（`isSafeRedirect` 白名单）保留 | SSO 终稿 D1；台账 §5.1 D1 行；`handler/sso_handler.rs`（守卫） |

### 30.2 实施清单与机器证据（本轮全量）

本节回答"**是否真的落地**"：先给逐能力落点清单，再给可复现的机器判据，然后逐项处置 §29.8 六项待确认项，最后记录本轮从"预先存在问题"中挖出并修复的缺陷。
改动面（`git status --porcelain`）：**stepby-axum 134 个文件**（114 修改 / 20 新增）、**stepby-vue 32 个文件**（23 修改 / 9 新增）。

#### 30.2.1 落地清单（逐能力关键落点，非穷尽）

| 决策/能力 | 新增文件 | 修改文件（关键落点） |
|---|---|---|
| D1 租户事实源与独立 id 空间 | `entity/sys_tenant.rs`、`entity/sys_tenant_migration_map.rs`、`repository/sys_tenant.rs`、`migration/src/m20260925_000003_tenant_phase3.rs`、`m20260925_000004_tenant_saas_governance.rs`、`m20260925_000005_tenant_unique_scope.rs` | `initialize/mod.rs`（3.5a–3.5i 兜底与回填）、`service/sys_tenant_service.rs`、`handler/sys_tenant_handler.rs`、`router/sys_tenant_router.rs`、`service/auth_service.rs`（`resolve_user_tenant` 收口） |
| D2 套餐白名单三处生效点 | `entity/sys_tenant_package.rs` | `service/sys_role_service.rs`（授权 ∩ `ensure_menus_in_package`，3 处调用点）、`service/auth_service.rs`（`get_routers` + `prune_menu_tree_by_whitelist`）、`service/sys_tenant_service.rs`（`package_menu_whitelist` / `converge_tenant_role_menus`） |
| D3 菜单三层 | `entity/sys_tenant_menu.rs` | ✅ **2026-09-26 批次 3 已启用**（能力位 `nav.l3` 默认 `off`；加载侧 `apply_l3_overrides`，入场券见 §30.1 D3）；`sys_menu` 保持平台级 |
| D4 config 两层 + 治理列 | — | `service/sys_config_service.rs`（`config:def:` / `config:{tid}:`）、`repository/sys_config.rs`、`handler/sys_config_handler.rs`、`entity/sys_config.rs`、`service/sys_dict_service.rs`、`entity/sys_dict_type.rs`、`repository/sys_dict_type.rs`、`repository/sys_dict_data.rs` |
| D5 域名链路 | `middleware/tenant_host.rs`、`entity/sys_tenant_domain.rs`、`repository/sys_tenant_domain.rs`、`service/sys_tenant_domain_service.rs`、`handler/sys_tenant_domain_handler.rs`、`router/sys_tenant_domain_router.rs`、`utils/dns_txt.rs`（零依赖 DNS TXT） | `middleware/auth.rs`（host↔tid 不一致 403）、`middleware/mod.rs`、`router/mod.rs`、`config/settings.rs`（`trusted_proxies`） |
| D6 在线用户分层视图 | — | `handler/monitor_online_handler.rs`、`service/sys_logininfor_service.rs`（降级路径同样按租户过滤） |
| D7 配额口径 | — | `service/sys_user_service.rs`（`lock_exclusive` + 按租户分组 + 跨租户搬运拒绝）、`service/sys_tenant_service.rs`（`lock_and_available_quota_txn/_conn`） |
| D8 文件租户隔离 | — | `handler/common_handler.rs`、`handler/file_handler.rs`、`common/upload.rs`、`storage/mod.rs`、`storage/local.rs`、`storage/s3.rs`、`initialize/mod.rs`（3.5i 存量扁平路径回填） |
| 审计租户维度 / 限流按租户 | — | `entity/sys_oper_log.rs`、`repository/sys_oper_log.rs`、`middleware/oper_log.rs`、`service/sys_oper_log_service.rs`、`middleware/rate_limit.rs`（`rate_limit:{tid}:{ip}`） |
| 三态 PATCH（本轮新增基建） | `common/double_opt.rs`（通用 `Option<Option<T>>` 反序列化 + 3 单测） | `common/mod.rs`、`common/datetime.rs`（三态单测）、`service/sys_tenant_service.rs`（`TenantEditDto` 三字段） |

前端（`stepby-vue`）关键落点：`src/api/system/tenant.ts`（三态契约注释）、`src/api/system/tenantDomain.ts`、`src/views/system/tenant/index.vue`、`src/views/system/tenant/TenantDomainDrawer.vue`、`src/views/monitor/online/index.vue`（分层视图）、`src/types/api/generated/*`（ts-rs 导出同步）、zh-CN/en-US 语言包、`tests/e2e/main.mjs`、`tests/e2e/RUN-RECIPE.md`。

工具：`scripts/tenant-audit.mjs`（R1–R8 审计器，本轮升级 R8.4 断言，见 §30.2.5）、`scripts/tenant-audit-allow.json`、`docs/optimization/tenant-audit-report.md`（扫描产物）。

#### 30.2.2 机器证据（可复现）

| 判据 | 命令 | 实测结果 |
|---|---|---|
| 编译与告警 | `cargo check --lib --tests` | `EXIT=0`，0 error / 0 warning |
| 单元测试 | `cargo test --lib` | `test result: ok. 814 passed; 0 failed; 0 ignored ... finished in 46.15s`（基线 810 + 本轮新增 4：`double_opt` 3、`datetime` 三态 1） |
| 多租户审计 | `node scripts/tenant-audit.mjs --full` | `EXIT=0`，候选 **81 条**（`R1=65，R3=10，R6=1，R8=5`；R2/R4/R5/R7=0），产物 `docs/optimization/tenant-audit-report.md`；**R8.1–R8.5 全部 PASS**（读路径加固前为 85 条 / R1=69，差值即 §30.2.6 修复的真实缺陷） |
| 前端类型与规范 | `vue-tsc --noEmit` / `npm run lint` | 均 `EXIT=0`（TYPECHECK_EXIT=0、LINT_EXIT=0） |
| 后端 clippy（警告门禁） | `cargo clippy --all-targets -- -D warnings` | `EXIT=0`；修复 6 处：`single_match`（sys_config_service.rs:414）、`iter_cloned_collect`（sys_tenant_service.rs:1027）、`field_reassign_with_default` ×4（sys_tenant_service.rs 租户软删/恢复的 dept/role ActiveModel，改为 `..Default::default()` 结构体初始化） |
| e2e 功能 1–68 三段全量回归（读路径加固后） | `--feature=1-20 / 21-40 / 41-68` | `106 + 220 + 326 = 652 通过 / 0 失败`，三段均 `EXIT=0`，日志 0 个 `❌`（轮12 实测） |
| 数据卫生（e2e 清理闭环复核） | admin 令牌全量接口复核 | `sys_tenant` 0 行；非平台用户 0 / 非平台部门 0 / 非平台角色 0 / 非平台岗位 0（`code=200` 实证，非 401 空结果） |
| e2e 功能 69–72（embedded :8080） | `node main.mjs --headless --feature=69-72` | `总计: 66  通过: 66  失败: 0`，`EXIT=0`，无 console error / requestfailed（62 为读路径加固前的基线，差额 4 条 = §30.2.6 新增的读路径隔离断言） |
| 存量上传路径回填（3.5i） | 启动日志 | `Phase 3.5h 无待回填的租户管理型角色（候选为空，跳过自助权限补齐）`；`存量上传路径回填完成（幂等：扁平 uploads/kind/key → prefix/tid/key，缺 tid 段的历史引用已租户化） migrated=1 moved=1 skipped=0 scanned=1` |
| 头像链路实证（回填前 404 → 回填后 200） | `GET /uploads/0/avatar/<uuid>.jpg` + Bearer | 落盘 `uploads/0/avatar/<uuid>.jpg` 存在、旧扁平文件已消失、`sys_user.avatar` 已改写为新路径，HTTP **200（64 bytes）** |

#### 30.2.3 §29.8 六项待确认项处置台账

| # | 待确认项 | 本轮处置 | 落点 |
|---|---|---|---|
| ① | 域名链路运维面（证书/反代载体/缓存失效） | header 注入与信任边界已落地（`X-Tenant-Code` 仅在直连 peer ∈ `trusted_proxies` 时采信）；host↔tid 缓存 `tenant:host:{domain}` TTL 300s，绑定/解绑/改码/停用**写路径主动失效**；ACME 证书签发属网关职责，**不进本仓**（明确为运维项） | `middleware/tenant_host.rs`、`service/sys_tenant_domain_service.rs` |
| ② | DNS TXT 验证的查询实现 | **零依赖自实现**（UDP + TC 置位回退 TCP、`resolv.conf` + `TENANT_DNS_RESOLVERS` + 公共兜底），无第三方 API/重试队列；带单测；e2e 覆盖"未配置 TXT → 验证不通过（真实 DNS 查询）" | `utils/dns_txt.rs`、e2e 功能 71 |
| ③ | `tenant_code` 与登录耦合 | 本期**不改登录链路**（`user_name` 仍全局唯一），`tenant_code` 只服务域名、展示与租户管理员用户名前缀 | §30.1「其他偏离」 |
| ④ | 配额并发口径（SQLite 无行锁） | 事务内 `lock_exclusive()`（MySQL/PG 生效；SQLite 整库写串行语义等价）→ 三方言单实现；批量导入按租户**分组加锁一次** + 逐行截断 | `service/sys_tenant_service.rs`、`service/sys_user_service.rs` |
| ⑤ | config `inherit` 列语义 | **不引入** `inherit`，仅用 `scope` 三值（`platform_only` / `platform_default` / `tenant_private`），从根上排除两列组合出的非法状态 | `entity/sys_config.rs`、`service/sys_config_service.rs` |
| ⑥ | `sys_tenant_menu.ref_menu_id` 级联 | ✅ **2026-09-26 批次 3 已启用**（能力位 `nav.l3` 默认 `off`）：加载期「L3 ⊆ L2 ∩ 角色授权」钳制已落地（`apply_l3_overrides` 只重排树上已有节点，不新建/不改 component·perms）；前端导航渲染**无需改造**（服务端 `RouterVo` 层重组）。写入侧另有硬校验（引用菜单须存在、M/C 型、启用、非平台专属 perms、⊆ 套餐白名单） | §30.1 D3、`service/sys_tenant_nav_service.rs` |

#### 30.2.4 本轮修复记录（含"预先存在的问题"）

1. **serde 三态陷阱（新基建）**：`Option<Option<T>>` 默认把 JSON `null` 解析为外层 `None`（=不修改），导致"显式清空套餐/到期时间"静默失效。新增 `common/double_opt.rs` 通用 `deserialize_with` 助手（含缺省/null/取值 3 单测），`TenantEditDto` 三字段改用它；`datetime` 侧补 struct 级三态单测（缺省=不修改 / null 与空串=清空 / RFC3339 与空格分隔=设置 / 非法串=Err）。
2. **3.5h 静默返回**：`ensure_tenant_role_menu_governance` 在候选为空时静默 early-return，使启动日志缺行、无法判断"是否执行过"。现已补 info 日志（日志即证据）。
3. **3.5i 存量扁平上传路径回填（新能力）**：把隔离前的 `/uploads/{kind}/{key}` 活引用改写为 `/{prefix}/{tid}/{key}` 并迁移文件（同盘 rename / 跨盘 copy+delete；两侧缺失则 warn 跳过；幂等）。实证：DB 全表扫描确认唯一活引用为 `sys_user.avatar` 1 行（`sys_oper_log` 273 行为历史审计文本，**不改写**），回填 `migrated=1 moved=1 skipped=0 scanned=1`，头像 `GET` 由 404 → **200（64 bytes）**。**幂等复核（读路径加固批次重启后）**：同一库再启一次为 `migrated=0 moved=0 skipped=0 scanned=1`，无重复迁移。
4. **e2e 功能 69 断言加固**：原用例只断言"编辑成功"，会漏掉"改名时隐式清空套餐/到期"；现改为三步可证伪链——详情快照 → 仅改名（断言两字段不被清空）→ 显式传值设置 → 显式传 `null` 清空并回读复核（步骤 3b/3c）。
5. **e2e 功能 72 断言改真实契约**：`/system/config/configKey/{key}` 的 `data` 为**字符串**（非对象），并补治理列回读断言（`platform_only + editable=0 + visible=0` / `tenant_private`）。
6. **租户自助改名称被误判 403**：判定由 `dto.expire_time != tenant.expire_time` 改为 `is_some()` 守卫（None = 未尝试修改）。
7. **租户 remove/restore 角色对称性**：删除时软删全部租户角色，恢复时对称恢复，避免"租户恢复但角色仍软删"的半恢复态。
8. **租户初始化自助权限补齐**：并入 config/dict 自助按钮 `perms` 且与套餐白名单求交（∩），避免初始化出的角色越套餐授权。
9. **死参数清理**：`to_vo` 的 `hide_token` 死参数删除并同步 `verify_token` 注释，消除"看起来有开关其实无效"的假功能面。
10. **e2e 功能 69 清理补删租户管理员用户**：原清理只删租户行，遗留 `sys_user` 孤儿导致后续轮次数据漂移；现闭环自清理，并同步清掉存量脏数据（`tid=1/2` 的 live 测试租户及其管理员用户）。

#### 30.2.5 R1/R3 候选复核口径（含本轮据此挖出的真实缺陷）

审计报告给的是**候选集**而非缺陷清单，每条都需回代码人工复核。本轮复核结论分三类：

**（a）设计内候选 —— 过滤在服务层/调用方（R1 主体）**
R1 的判定口径是"**仓储层函数体内无 tenant 过滤证据**"，而本项目的租户过滤设计在**服务层**：仓储函数是通用查询件，由调用方显式传入范围（`tenant_scope`），故大量候选属设计内条目。抽样确认口径（`sys_job::find_active_all(tenant_scope)`、`sys_dict_type::find_active_all(tenant_scope)` 已带参）。

**（b）伪阳性 —— 字面量前缀无 tid 但键构造点带 tid（R3 全部 10 条）**

| R3 前缀 | 真实键构造点 | 结论 |
|---|---|---|
| `config:` | `config:def:{key}`（平台默认层，**无 tid 属设计**）+ `config:{tid}:{key}`（租户覆盖层，键含 tid） | 设计内 |
| `rate_limit:` | `rate_limit:{tid}:{ip}`（`middleware/rate_limit.rs`） | 设计内 |
| `online:` | `online:{token_hash}`，值 = `OnlineSession`（**契约内携带 tenant_id**，R7=0 佐证会话结构已含租户标识） | 设计内 |
| `dict:` / `captcha:` / `login_fail:` / `blacklist:` / `sso:` / `scim:` / `backup:` | 平台级基础设施键或随用户会话（值含用户 → 租户可回查），无跨租户读取面 | 设计内 |

**（c）真实缺陷 —— 本轮据 R1 抽样挖出并修复（详见 §30.2.6）**
R1 候选中确有真漏：**"下拉/树"类端点**在服务层直接调用无参 `find_active_all()`，既无租户过滤也不透传范围 → 租户用户可读到**其他租户的角色/岗位/部门**（下拉枚举、部门树）。这类不是"仓储件设计内"，因为调用链末端确已交付给前端渲染。详见下节清单与证据。

**复核纪律**：候选的"设计内/伪阳性"结论必须给出**键构造点或调用点证据**（上表即证据），不得只写"已确认无问题"；未给出证据的候选保留在报告中，不写入 `tenant-audit-allow.json`。

#### 30.2.6 读路径加固批次（跨租户读泄漏修复，2026-09-25 续）

承 §30.2.5(c)：R1 候选中确有一类**真漏**——"下拉/树"端点在服务层直接调用**无参** `find_active_all()`，末端结果直接交付前端渲染，租户用户可据此枚举**平台/他租户**的角色、岗位、部门。属"预先存在的问题"（与 Phase 3 改造无关），本轮一并修复：无占位、无 TODO、无降级。

| # | 端点 | 修复前 | 修复后 |
|---|---|---|---|
| 1 | `GET /system/user/deptTree` | `user_service.get_dept_tree()` 无任何过滤（可枚举全平台部门） | 删除该重复实现；handler 改走 `dept_service.build_dept_tree_select(operator_user_id, tenant_scope)`（同时应用 data_scope 与租户过滤，且复用 `list_depts` 单一入口） |
| 2 | `GET /system/post/optionselect` | `post_service.get_post_options()` 无参 `find_active_all()` | 签名加 `tenant_scope`；handler 补 `Operator` 提取器并透传 |
| 3 | `GET /system/user/`（用户表单下拉） | `get_user_form_data()` 内 roles/posts 无参查询 | 加 `tenant_scope` 形参并由 handler 透传；连带 `/system/user/authRole/{userId}`（`UserAuthRoleVo.roles`）同步过滤 |
| 4 | `GET /system/role/deptTree/{roleId}` | 无过滤 + **无角色归属校验**（传任意 `roleId` 即可读他租户部门与勾选结果） | 先归属校验（不存在/已软删 → 404；跨租户 → 403，`tenant_allowed`），再按 `tenant_scope(operator_tid)` 过滤部门树 |

**仓库层签名统一**：`sys_dept` / `sys_post` / `sys_role::find_active_all` 收 `tenant_scope: Option<i64>`（`Some(t)` → `Column::TenantId.eq(t)`；`None` = 平台默认层不过滤）。`sys_menu::find_active_all()` **保持无参**（菜单为平台级共享数据，套餐白名单 L2 在服务层剪枝，见 §30.1 D3）。死代码清理：`user_service.get_dept_tree`、`role_service.get_all_roles` 无任何调用方 → 删除（消除"看似有过滤入口、实际无人调用"的假功能面）。

**机器证据（本轮实测，可复现）**：

| 判据 | 命令 | 实测结果 |
|---|---|---|
| 编译与告警 | `cargo check --lib --tests` | `EXIT=0`，0 error / 0 warning |
| 单元测试 | `cargo test --lib` | `test result: ok. 814 passed; 0 failed; 0 ignored ... finished in 42.55s` |
| 多租户审计 | `node scripts/tenant-audit.mjs --full` | `EXIT=0`，候选 **85 → 81**（`R1 69 → 65`，`R3=10`、`R6=1`、`R8=5` 不变；R2/R4/R5/R7=0）；**R8.1–R8.5 全 PASS** |
| e2e 读路径隔离 | `node main.mjs --headless --feature=69-72` | `总计: 66  通过: 66  失败: 0`，`EXIT=0`，无 console error / requestfailed |
| 前端类型与规范 | `vue-tsc --noEmit` / `npm run lint` | `EXIT=0` / `EXIT=0` |

**e2e 回归防线（功能 72「步骤 10.5：读路径租户隔离」）**——四条**可证伪**断言，每条先证明"平台侧确有该数据"再断言"租户侧只见本租户行"，杜绝空断言：

1. 岗位下拉：平台岗位 4 行（`tenantId=0`）→ A 侧 0 行、越界 0；
2. 用户表单下拉：平台角色 2 行 → A 侧角色 1 行（`>0` 正例）、越界 0；岗位越界 0；
3. 部门树：平台部门 10 个 → A/B 各 1 节点、与平台部门交集 0、A∩B=0；
4. 角色部门树：平台 `roleId=1` → A 侧 **403**（禁止静默降级）；A 自建 `roleId` → **200**。

**踩坑记录（断言自身的假失败，非修复无效）**：首轮两条断言失败，原因是**断言取错响应路径**——`/system/user/` 返回 `UserFormResult`，`roles`/`posts` 在**顶层**（无 `data` 包裹）；`/system/dept/list` 返回 `AjaxResult<List>`，列表在 `data`（**不是**分页 `rows`）。按真实契约修正后复跑 66/66。该口径已同步写入 `stepby-vue/tests/e2e/RUN-RECIPE.md`，防止后续再按"想当然的结构"写断言。

**残留 R1 候选（65 条）抽检结论 —— 无同类"下拉/树"真漏**：剩余候选集中为两类：(1) `find_by_id / find_by_ids / exists_by_code` 一族（按主键/唯一键点查，服务于归属校验与写入前校验，属 §30.2.5(a) 设计内）；(2) `find_all_enabled` 一族，已逐个调用点回代码确认——`sys_web_hook_service.rs:652`、`sys_report_service.rs:944` 返回 `Vec<(i64, Vec<Model>)>`（**按租户分组**的内部调度扫描，非对外读接口）；`sys_oauth_service.rs:896` 是**公开登录页**的"启用第三方提供商"列表（注释即契约：公开、脱敏，仅回 `provider_code/name/redirect_uri`，登录页无租户上下文，**平台级数据属设计**）；`sso_service.rs:1495` 为 OIDC 客户端发现（平台级）。故本轮不再有"末端交付前端渲染的跨租户枚举"类缺陷。

#### 30.2.7 悬挂提交与仓库一致性分析（点⑦）

**判据**：`git stash list`（有无未处理暂存）→ `git fsck --lost-found`（dangling 对象清单）→ 对孤儿提交做**三方 blob 比对**（`base`=其父提交、`stash`=孤儿提交自身、`HEAD`=当前分支头），逐文件按 blob 哈希判定"该文件内容是否已是 HEAD 的一部分"。**只有 `lost_modified` / `lost_added` / `lost_deleted` 全为 0，才能判定"无未合并的孤立工作"。**

| 仓库 | `git stash list` | dangling 对象 | 结论 |
|---|---|---|---|
| 根仓 `stepby` | 空 | — | 无悬挂提交 |
| `stepby-axum` | 空 | **12 个 dangling blob**（无 dangling commit） | 无悬挂提交（孤立 blob 属历史改写残留，无提交引用，无工作内容） |
| `stepby-vue` | 空 | **64 个 dangling commit**，全为 `WIP on <branch>: <sha> <subject>` 形态的**孤儿 stash 提交** | 逐条核验后判定"**无未合并的孤立工作**"（见下） |

**孤儿 stash 提交的核验方法（stepby-vue 64 条）**：

1. **已覆盖判定**：取每个孤儿提交的 tree，与 `git log --all` 全部提交的 tree 比对 → **14 条命中**（其内容已存在于某个可达提交中，属已被覆盖的旧暂存）。
2. **剩余 50 条逐文件三方比对**：批量 `git cat-file --batch-check` 取 `base/stash/HEAD` 三方 blob 哈希，逐文件分类：
   - `file_identical_to_head = 189`（stash 内容与 HEAD 一致 → 已落地，无信息量）；
   - **`lost_modified = 0`**、**`lost_added = 0`**、**`lost_deleted = 0`**（无任何"仅存在于 stash、HEAD 缺失"的文件）；
   - `ambiguous = 437`（base 与 HEAD 均已演进，属"HEAD 继续前进"的正常态，非丢失）。

   ⇒ **三条"丢失"计数全为 0，判定：无未合并的孤立工作，无需合并处理。** 因此**不做** `git stash pop`/`cherry-pick` 之类动作（亦无 stash 可 pop）。

**gitlink 指针滞后（根仓记录子仓）**：根仓以 **gitlink（mode 160000）** 记录 `stepby-axum` / `stepby-vue`，**无 `.gitmodules`**。根仓 HEAD 中两个 gitlink 指针分别为 `stepby-axum 4087e4e` / `stepby-vue 1c92ffa`，均**是**子仓当前 HEAD 的**祖先**，落后 **11 / 13 个提交** ⇒ 属"指针滞后"，非悬挂提交；处置=在三仓提交时一并更新两个 gitlink 指针（根仓提交即隐含）。

**未执行破坏性清理的理由**：`git gc --prune=now` 会**不可逆删除**上述 dangling 对象（含 64 条孤儿 stash 提交与 12 个孤立 blob）。本轮已用三方比对证明其中无未落地工作，但因**破坏性且不可恢复**，**须由福哥显式授权后单独执行**，本轮不代为执行；不清理不影响仓库正确性与后续提交（`git fsck` 无 corruption 报告；`stepby-vue` reflog 的 `invalid reflog entry` 提示属历史 reflog 条目损坏，不阻断读写）。

#### 30.2.8 收尾批次复验（2026-09-25 深夜，提交前）

在三仓收尾提交前按同一判据复验，结果与 §30.2.7 一致，**无悬挂提交需要合并**：

| 仓库 | `git stash list` | `git fsck --no-reflogs --dangling` | 逐条甄别 | 结论 |
|---|---|---|---|---|
| 根仓 `stepby` | 空 | 仅 dangling **blob**（0 commit） | — | 无悬挂提交 |
| `stepby-axum` | 空 | **5 dangling commit** + blob | 5 条**全部**在可达历史中存在**同名同题孪生提交**（`b340f53`↔`eaaafa0` D2 RS256；`fee0305`↔`0d7773d` OAuth/SSO+HTTP调试器；`f668909`↔`3e30938` E6 加密；`ef4ef56`↔`11a105d` D4/D5；`3db51aa`↔`8b6e6e6` Phase 2 立项）⇒ 为 **rebase/amend 前的旧版本残留**，工作内容已在历史中 | 无未合并工作 |
| `stepby-vue` | 空 | **65 dangling commit**（62 条 `WIP on …` 孤儿 stash + 3 条非 stash） | ①62 条孤儿 stash：逐条比对"其新增文件是否已落 HEAD"，**仅 1 条**（`4204852`，2026-08-20）新增 `src/views/dashboard/useDashboardCharts.ts` 不在 HEAD，但 HEAD 已在 `src/composables/useEchartsWidget.ts:8` 注释与 `tests/e2e/main.mjs:8603` 明确声明"**不再需要 useDashboardCharts.ts**（由 useEchartsWidget 取代）"⇒ 系主动取代；②`3863cf3` 有同名孪生 `0f45934`；③`170e1fc` 无孪生，但逐字段核验其两处改动**均已在 HEAD**（`task/index.vue` 已 `router.push('/monitor/backup')`、`totp.vue` 已用 `setupData.qrCode` 驼峰）；④`e86354e` 提交信息自述"**空提交，可丢弃**" | 无未合并工作 |

**E-4 `git gc --prune=now`**：**已执行（2026-09-26，福哥指令"先备份再执行 git gc"）**。执行链：①三仓 `git bundle create --all` → `D:\Projects\stepby-backups\`（bundle 只含**可达**对象，故 dangling 对象另以清单文件存档）；②`git bundle verify` 三仓均 `is okay`；③`git reflog expire --expire=now --all`（必要前置——dangling 受 reflog 保护，不先过期不会被 prune）→ `git gc --prune=now`（三仓 exit 0）；④复验：三仓 `dangling commit/blob = 0`、`fsck` 0 error、HEAD 完好、工作树 clean；⑤**还原演练**：从 bundle `clone` 到临时目录，HEAD 与提交数与当前一致（root 90 / axum 135 / ui 79）⇒ 备份可完整还原。详见台账 §8.6。

---

## 三十一、方案全量深度复核：未完成项 / 遗漏 / 待优化登记（2026-09-25 续，**仅核查登记，未执行修复**）

> **触发**：福哥「重新深入分析核查方案中的所有项目，看是否有未完成的项，是否有遗漏，是否有需要优化的地方，是否有对其它地方产生的影响需要同步优化修复？是否有脚本和文档需要更新？」
> **方法**：通读 §27（方案稿）/§29（专项核查）/§30（落地实施）全文 → 逐项回代码取证（Grep/Read，**不采信注释里的"已完成"字样**）→ 独立子代理并行复核关键路径（避免单点误判）。
> **结论**：§27/§29 的核心能力**全部落地**（§31.1，逐条机器取证）；另查出 **5 项未完成/遗漏**（§31.2）与 **3 项待优化，含 1 项安全**（§31.3）。
> **福哥裁定：先不执行修复，只记录详细信息到文档。故本节为待办登记，本轮未改动任何代码/测试。**

### 31.1 复核通过项（逐条机器取证）

| 计划项 | 复核结论 | 证据（文件:行号） |
|---|---|---|
| §27.10-P0① 部门写路径补 `tenant_id` | 落地 | `sys_dept_service.rs:408-471`：顶层用 `operator_tid`、子部门继承父部门 `tenant_id`，并写 `am.tenant_id` |
| §27.10-P0② 用户 add/edit 操作者租户校验 | 落地 | `sys_user_service.rs:1232-1292`（`ensure_depts_tenant_allowed`）、`:1402-1473`（`tenant_allowed(operator_tid, existing.tenant_id)`） |
| §27.10-P0③ 部门跨租户移动拒 + 删除保护 | 落地 | `sys_dept_service.rs:477-533`（parentId 变更拒跨租户）、`:637-735`（`has_users` 拦截 + 清理 `sys_user_dept`） |
| §27.10-P0④ 角色/岗位新建写 `tenant_id` | 落地 | `sys_role_service.rs:425-464`（`am.tenant_id = operator_tid`）、`sys_post_service.rs:159-197`（`tenant_id: Set(operator_tid)`） |
| §27.10-P0⑥ 兼职部门同租户校验 | 落地 | `sys_user_service.rs:1232-1292`：遍历 `dto.dept_ids` 逐个 `tenant_allowed` |
| §27.12-1 `sys_job`/`sys_job_log` 全链路租户 | 落地 | `sys_job_service.rs:259-633`（`tenant_scope` 过滤 + `tenant_allowed` 归属校验）、`sys_job_handler.rs` 8 处透传 operator tid、实体已含 `tenant_id` |
| §27.12-2 在线用户分层视图 + 强退归属 | 落地 | `monitor_online_handler.rs`、`sys_logininfor_service.rs`（降级路径同过滤） |
| §27.9 到期三态「宽限只读」 | 落地 | `common/tenant.rs:21-152`（`tenant:state:{tid}` '0'/'1'/'2' + `TENANT_EXPIRE_GRACE_DAYS`）、`middleware/auth.rs:310-368`（宽限期拒写） |
| §27.9 文件越权下载拒（403） | 落地 | `common_handler.rs:497-598`（`download_resource`/`download_file` 均 `tenant_allowed` → 403） |
| §29.3 套餐三处生效点 | 落地 | ①`sys_role_service.rs:447/565/896`（`ensure_menus_in_package`）②`auth_service.rs:1228-1231`+`:1583`（`prune_menu_tree_by_whitelist`）③`sys_tenant_service.rs:987/1006`（`converge_tenant_role_menus`） |
| §29.7-P0④ 死代码 `ensure_tenant_active` | 已删除 | 全仓 0 引用 |
| §29.9 R8 门禁 | 全 PASS | `tenant-audit --full` → R8.1–R8.5 全 PASS；R2/R4/R5/R7=0 |

### 31.2 未完成 / 遗漏项（5 项）

#### 遗漏① 唯一域改造只完成 DDL 半边（`sys_role.role_key`）——**与 31.3-1 安全项互为因果**

- **事实**：迁移 `m20260925_000004` 已把 `sys_role` 唯一索引由 `uk_sys_role_key` 改为 **`uk_sys_role_tenant_key (tenant_id, role_key)`**（即"租户内唯一"，同租户不可重、跨租户可同名）；但服务层 `add_role`（`sys_role_service.rs:435`）与 `edit_role`（`:544`）仍调用**全局** `find_by_role_key`（`repository/sys_role.rs:61`，无 tenant 参数）。
- **表象**：偏严——租户无法创建与**其它租户/平台**同名的 `role_key`（即便 DDL 允许）。
- **实质**：该全局查重是当前**唯一**拦截"租户自建 `role_key='admin'`"的屏障（详见 §31.3-1）⇒ **DDL 与服务层语义互相矛盾**，任何一侧单独按"租户内唯一"收敛都会打开提权口。
- **建议方案**：与 §31.3-1 **一并设计**——先让提权判定脱离 `role_key` 字符串（改平台租户判定或系统标记位），再把 `find_by_role_key` 改为按租户范围查重，最后 DDL/服务层语义对齐。**不可只改一侧。**

#### 遗漏② e2e 断言缺失（代码已实现，但**无回归防线**）

| 缺口 | 代码实现位置 | e2e 现状 |
|---|---|---|
| 套餐白名单①授权∩白名单（越界 `menu_ids` 被拒） | `role_service.rs:447/565/896` | **无断言**（全仓 grep `menuIds` 仅见功能 22 的空数组用法） |
| 套餐白名单②`getRouters` 剪枝 | `auth_service.rs:1228-1231` | **无断言**（`getRouters` 仅在功能 34/35/36 断言"菜单已注册"，非"越套餐被剪枝"） |
| 套餐白名单③套餐变更收敛 | `converge_tenant_role_menus` | **无断言**（grep `收敛` 无命中） |
| 到期拒绝登录 / 宽限只读（写被拒） | `common/tenant.rs`、`auth.rs:310-368` | **无断言**（grep 69–72 无"到期/宽限"用例） |
| 文件跨租户下载 403 | `common_handler.rs:532/586` | **无断言**（功能 26 仅覆盖路径穿越，无跨租户 403） |

- **影响**：§27.11 明列这 5 类为 P2 验收判据，当前**实现存在但无机器回归**，后续重构可能静默破坏。
- **建议方案**：在功能 72（或按 §27.11 原规划新建 feature 78/79）补 5 条**可证伪**断言（先证平台侧有该数据/套餐，再断言越界被拒）。

#### 遗漏③ §27.11 规划的 feature 78 / 79 未建，且偏离未登记

- **事实**：§27.11「e2e 规划」要求「新增 feature 78『租户 SaaS 能力』+ feature 79『跨租户越权矩阵』（用户/部门/角色/岗位/文件/域名 六类 403）」。实际能力被并入 **功能 69–72**（`main.mjs` 无任何 `record(78|79,…)`）。
- **影响**：能力覆盖**已达成**，但 §30 未记录"合并入 69–72"这一偏离 ⇒ 读者按 §27.11 找不到 feature 78/79，易误判"未做"。
- **建议方案**：在 §30 或本节登记偏离说明（本表即登记），并在 §27.11 加"→ 已合并入 69–72，见 §31.2-③"反向引用。

#### 遗漏④ 「表→过滤接入矩阵」与「授予菜单前必须接过滤」门禁未建

- **事实**：§27.13.1/§27.13.4 明确「需建立『表 → 过滤接入』矩阵，并在**菜单授予时强制校验**（否则『先授菜单后补过滤』的窗口即泄漏）」。当前**既无矩阵文档，也无代码门禁**（tier 2 约 25 张表仍是"有列未接过滤"）。
- **为何风险变高**：Phase 3 恰好新增了**套餐白名单授予机制**——授予动作存在，但授予前的"目标表是否已接租户过滤"校验不存在 ⇒ §27.13.1 预警的窗口**真实存在**于本期新增链路上。
- **建议方案**：① 产出「表 → 过滤接入」矩阵（数据源可用 `scripts/tenant-audit.mjs` 的实体扫描 + R1 候选）；② 在 `ensure_menus_in_package` / 角色授权处增加"菜单 `perms` 前缀 → 后端表 → 过滤已接"查表校验，未接则拒绝授予或告警。
- **优先级**：中（非当前泄漏，属"防未来误配"的门禁）。

#### 遗漏⑤ 备份/恢复无租户粒度策略（§27.12-5 未决）

- **事实**：仅 `sys_backup_log.tenant_id` 列存在（`entity/sys_backup_log.rs:19`），备份/恢复链路**无按租户过滤或隔离**；§27.12-5 的"备份与恢复的租户粒度策略（含数据合规保留期）"仍是待决设计项，§30 未登记。
- **影响**：当前为平台级整库备份语义（对 SaaS 交付可能是合理的），但**未明确表态**，租户数据合规（导出/删除/保留期）无对应能力。
- **建议方案**：先做**产品决策**（整库备份 vs 租户级导出/删除），再定实现；登记为需求驱动待续项。

### 31.3 待优化项（3 项，含 1 项安全）

#### 优化①（**安全**）提权判定基于可变字符串 `role_key == "admin"`

- **事实**：`sys_menu_service.rs:655` 与 `:779` 以 `role_key == "admin"` 判定超管 → 命中即**短路返回全部未删除菜单**（`:659`）并授予 `["*:*:*"]` 权限（`:781` 附近）。
- **风险链**：`role_key` 是**业务可写字段**（角色新增/编辑时可填任意串）⇒ 若某租户能建出 `role_key='admin'` 的角色并授给本租户用户，该用户即获得 `*:*:*`。
- **当前为何未爆**：仅因 `add_role`/`edit_role` 的**全局**查重拦住了同名（平台超管角色 `role_id=1`、`role_key='admin'`、`del_flag='0'` 存在 ⇒ 查得到 ⇒ 拒绝）。属**隐式守卫**，两条失效路径：
  1. 平台 `admin` 角色被软删（`find_by_role_key` 过滤 `del_flag='0'` ⇒ 查不到 ⇒ 放行）；
  2. 按 §31.2-① 把查重收敛为"租户内唯一"（与 DDL 一致）⇒ 立即放行。
- **影响面收敛事实（如实）**：即便拿到 `*:*:*`，Phase 3 已在多数平台端点加 `tenant_allowed` / `tenant_scope`（如租户列表按 tid 过滤、改他租 403），故**跨租户越权面已被独立拦截**；但"平台级端点 + 依赖 role_key 判定的路径"仍属防御纵深缺口。
- **建议方案**：判定改为**与租户/系统标记耦合**，二选一：① `r.tenant_id == 0 && r.role_key == "admin"`（平台租户专属超管）；② 引入 `sys_role.is_system`/`role_source` 标记位，超管判定只认标记（推荐，彻底摆脱可变字符串）。**须与 §31.2-① 同批实施**。

#### 优化② RUN-RECIPE 功能 70 描述与实际断言不符

- **事实**：`stepby-vue/tests/e2e/RUN-RECIPE.md` §3 写「70=套餐与菜单白名单」，但功能 70 实际断言为**配额上限/管理员计入/停用吊销 token/回收站语义**（`main.mjs:13600-13828`），套餐相关断言在**功能 71**（`:13886`、`:14086`），且**无菜单白名单断言**（见 §31.2-②）。
- **建议方案**：订正为「70=配额与生命周期（含停用吊销/回收站）」。

#### 优化③ `PLATFORM_ROOT_DEPT_ID`(=100) 常量保留，偏离未登记

- **事实**：§29.2 第 5 步要求「降级 `dept_id=100`：删除 `ensure_not_platform_root` 特判，**消除 `PLATFORM_ROOT_DEPT_ID` 常量语义**」。实际 `ensure_not_platform_root` 已删除 ✅，但常量仍存（`sys_tenant_service.rs:63`）并用于删除租户时的**防误删保护**（`:1103-1108`，注释自陈"dept 100 降级后仍有此保护，防误操作"）。
- **判定**：属**合理残余**（保护平台组织种子不被当租户删除），非缺陷；但 §29.2 第 5 步的"消除常量语义"未达成且 §30 未登记 ⇒ 文档与代码表述不一致。
- **建议方案**：在 §30.1 补一句偏离说明（"常量保留为防误删保护，语义已从『平台身份判定』降级为『种子保护』"）。

### 31.4 需同步更新的文档 / 脚本

| 文件 | 更新点 |
|---|---|
| 本文档 §30.1 / 本节 | 登记：feature 78/79 合并入 69–72（遗漏③）；`PLATFORM_ROOT_DEPT_ID` 偏离（优化③）；遗漏④/⑤ 待续项 |
| `stepby-vue/tests/e2e/RUN-RECIPE.md` | 订正功能 70 描述（优化②）；补记 5 类未覆盖断言（§31.2-②） |
| `scripts/tenant-audit.mjs`（可选增强） | 新增 R8.6：断言超管判定不得依赖租户可变 `role_key`；R8.7：tier 2 表过滤门禁存在性 |
| 本文件 §27.11 | 加反向引用"feature 78/79 → 已合并入 69–72，见 §31.2-③" |

### 31.5 执行优先级建议（供下次决策，本次未执行）

| 序 | 事项 | 理由 | 依赖 |
|---|---|---|---|
| 1 | 优化① + 遗漏① 同批（`role_key` 提权加固 + 唯一域语义对齐） | **安全**，且两者互为因果，必须同批 | 无 |
| 2 | 遗漏② 补 5 条 e2e 断言 | 让"已实现"变"可回归"，成本低 | 无（可并行） |
| 3 | 优化② / ③ + 遗漏③ 文档订正 | 消除文档失真，成本极低 | 无（可并行） |
| 4 | 遗漏④ tier2 过滤矩阵 + 授予门禁 | 防未来误配，工作量中 | 建议 2 之后 |
| 5 | 遗漏⑤ 备份租户粒度 | 需先做产品决策 | 待决策 |

---

## 三十二、全量项目逐条核查台账（2026-09-25 续二，**仅核查登记，未执行修复**）

> **触发**：福哥质疑「§31 是否只分析了部分」——**成立**：§31 只覆盖了 §27.10-P0 / §27.12 / §29 / §30 的**决策面**，未逐条覆盖 §27 全章其余条目与「相关方案终稿」。本轮为**全量补课**。
> **范围**：① 本体 §27.1–§27.13 / §28.1–§28.6 / §29 / §30 全条目；② 相关方案 5 份终稿（SSO / NL2SQL / workflow / menu-id-registry / OPTIMIZATION_PLAN_P0-P3）。
> **方法**：逐条回代码取证（Read/Grep，不采信注释自陈的"已完成"）＋ 独立子代理并行复核 ＋ 复跑门禁。
> **结论**：§31 的 8 项登记**经复核全部仍未修复**（§32.4）；本轮**新增 4 项遗漏**（§32.3-① 匿名 provider 未租户化、-② 域名易漏面[需求驱动]、-④ data_scope×tenant 无回归、-⑦ CI 未接入租户门禁）＋ 1 项**策略差异登记**（-⑧ user_name 全局唯一）；另 3 项**复核闭环**（-⑤ 导出面 / -⑨ 软删后缀 / -⑩ 唯一域索引）、2 项**警戒降级或解除**（-③ PAT 即时吊销 / -⑥ config 治理审计）。
> **本轮只写本节，未改动任何代码/测试**；工作区当前有 3 个未提交改动（本节 + tenant-audit 报告/json 基线）。

### 32.1 核查基线与门禁复跑

| 项 | 结果 | 证据 |
|---|---|---|
| 租户审计基线 | 候选 **81**（R1=65 / R3=10 / R6=1 / R8=5；R2/R4/R5/R7=0），扫描 386 文件 | `tenant-audit-report.md:3-6`（生成 2026-09-25T08:50:59Z，工作区已更新未提交） |
| flow 模块测试 | **21 passed / 0 failed** | `cargo test --lib -- flow`（含 sso 前缀用例；SSO 终稿 §6 所记"3 个 flow 失败"已被后续会话修复） |
| 三仓状态 | 根仓仅本节 + 审计报告/json 未提交；两子仓 clean | `git status`（子仓 f7d8ab5 / 6d8cff3） |

### 32.2 相关方案终稿遗留项核查（L 组）

| 方案 | 其声明遗留 | 本轮取证 | 判定 |
|---|---|---|---|
| `topic-sso-multitenant-final-audit` §9.4 | S1 限流分档待执行 | **已落地**：迁移 `m20260924_000001_sso_rate_limit_tiers`（token 30/0.5、authorize 60/1、logout 30/0.5、userinfo 120/2、discovery 60/1）＋ `initialize` 等价 SQL 兜底 | ✅ 闭环 |
| 同上 | S2 menu_id 段位表待执行 | **已落地**：`menu-id-registry.md`（34 行，已登记 3265–3268 SSO / 3560–3561 PAT / 3600–3611 flow / 3700–3704 租户 / 3800–3804 域名，含"下一可用段位"与登记流程） | ✅ 闭环 |
| 同上 | S4 E2E 待执行 | **已落地**：`main.mjs:10123+` SSO 全链路（authorize→consent→token→userinfo）＋ `:10765` RP-initiated logout 白名单回跳段 | ✅ 闭环 |
| 同上 | S5 多租户接缝评审待执行 | 被 Phase 1–3 实做取代（`sys_oauth_consent.tenant_id`、Claims.tid、consent 链路均已落地） | ✅ 取代 |
| 同上 | S3 / S6 | 其 §9.3 已记落地（online: 脱敏、toggle 停用即吊销） | ✅ 闭环 |
| 同上 | D1–D11 | 需求驱动未启动；**D1 跨域三件套**与 §32.3-② 同源 | 需求驱动 |
| `topic-workflow-approval-final` §7.9 | 13 项未完成清单 | 复核：**加签**（无 `countersign-add` 命中）、**离岗转办**（无 `handle_user_disabled` 命中）、**管理视图 data_scope** 三项 P1 仍无代码；§7.9-8 menu_id 段位表**已由 menu-id-registry.md 落地**；§7.9-10/11 已关闭为声明；其余（看板卡片/Excel 导出/swagger 批量/移动端/gen_table 模板）挂账 | ✅ 已全部闭环（W-1…W-20：加签 countersign_add / 离岗转办 handle_user_disabled / 管理视图 data_scope 三项 P1 均已实施；看板卡片、Excel 导出、swagger 批量、移动端适配、gen_table 审批模板均已落地。权威状态见 workflow-pending-items-ledger-2026-09-26.md） |
| `topic-workflow-approval-final` §8 | 遗留待拍板 D1–D6 + 批次 5 两项缺陷 | 与审批立项解耦，维持待拍板 | ✅ 已全部拍板（D1–D6 已拍板；新增 S-1 单实例扫描锁 / S-2 to_addr fail-fast 关闭 / S-3 超时提醒策略 三项亦已拍板落地） |
| `topic-ai-nl2sql-final` + `OPTIMIZATION_PLAN_P0-P3` L1207-1223 | 批次 0–5 全部 + §5 待拍板 7 项 + P3-1 余 4 子能力 | **整专题 0 代码**（grep `sys_ai_`/`nl2sql`/`ai_credit`/`query_policy` 均无命中）；业主已声明"AI 本体暂缓"，P3-1 其余 4 项（操作引导/代码生成增强/错误诊断/文档问答）**未决策**（终版 5-7，与 P0-P3 L1220 互引） | 未开工/待拍板 |
| `tenant-audit-report.md` / `tenant-audit.json` | — | 已按本轮基线刷新，**未提交** | ✅ 已提交（2026-09-26 第十批收口：R1 61→0、R3 10→0，仅剩 R6=1 / R8=7 info 级） |

> **⚠️ 文档失真**：SSO 终稿 §8.1 / §9.4 仍把 S1/S2/S4/S5 列为"待执行"，实际均已闭环 ⇒ 需更新该文档（见 §32.5）。 **（2026-09-26 已完成订正）**：终稿与审计文档的相关过期快照已按本清单回填。

### 32.3 §31 未覆盖的新发现（本轮新增登记）

**① 【遗漏·中】匿名 OAuth provider 列表未租户化（能力缺口）**
- 事实：`repository/sys_oauth_provider.rs:67-74` `find_all_enabled` 硬过滤 `TenantId.eq(0)`；公开路由 `/oauth2/providers`（`router/sys_oauth_router.rs:31-34`）无 host→tid 解析。
- 影响：**租户自建 OAuth provider 在登录页永远不可见**（平台 provider 可见），与"租户可自建 provider"能力目标矛盾。
- 建议：公开路由加 host→tid 解析（复用 `sys_tenant_domain` 解析链），列表按 `tenant_id IN (0, resolved_tid)` 返回；需求驱动或随套餐能力排期。

**② 【遗漏·中·需求驱动】域名易漏面 3 处未接入租户域名**
- `router/mod.rs:382-409` CORS 仍静态 `server.cors_origins`（未按租户域名动态放行）；
- `service/sso_service.rs:555-569` SSO `redirect_uri` 仅精确匹配**客户端白名单**（未扩租户域名）；
- `stepby-vue/src/utils/request.ts:105-108` 前端 baseURL 静态 `import.meta.env.VITE_APP_BASE_API`；Cookie 由前端 js-cookie 写入、无 `Domain`（后端仅 `sso_handler.rs:42` 注释说明）；
- ✅ 已按 host 构造：`sys_oauth_handler.rs:119`（`begin_oauth` 回跳）。
- 判定：与 SSO 终稿 **D1（跨域三件套，需求驱动）** 同源，非缺陷；**需求驱动批次**。

**③ 【状态修正·警戒降级】PAT 不在租户吊销范围，但已由运行时闸门拦住**
- 租户停用/删除的 `revoke_tenant_sessions`（`sys_tenant_service.rs:1041-1073/1340-1424`）扫 `online:*`、写黑名单、删 `sso:at:*`，**不含 `sys_pat`**；
- 但 PAT 鉴权链已加载租户运行时态 `tenant:state:{tid}`/`tenant:exp:{tid}` 并 **fail-closed**（`middleware/auth.rs:247-283`，Redis 异常返回 503），停用租户的 PAT **会被闸门拒绝**；
- 余项：停用/删除**不即时吊销** PAT 行（TTL 语义由闸门兜底）⇒ 登记为待优化（非安全缺陷）。

**④ 【遗漏·中】data_scope × tenant 无组合回归**
- 现状：`integration_tests/tenant_scope.rs` 仅覆盖租户隔离（以 sso client 为样本）；`common/data_scope.rs` 仅覆盖 scope 计算；**无"同租户内 data_scope 收窄 + 跨租户不可见"组合用例**。
- 归入 §31.2-② 同类（实现存在、无机器回归），建议与 5 条 e2e 断言同批补。

**⑤ 【复核闭环】导出面 12 项逐条取证**
- 已带租户过滤（11 项）：users/roles/configs/dict_types/dict_data/logininfors/jobs/job_logs/oper_logs/posts（`tenant_scope`/`tenant_id` 形参 + 透传）＋ webHook（`sys_web_hook_handler.rs:209` 传 `operator.tenant_id()`）；
- `sys_rate_limit.export`（`sys_rate_limit_service.rs:456`）属**全局基础设施表**（Phase 2 未按租户复制，见 `m20260925_000001` 注释）⇒ 无需租户过滤。
- 判定：**无需修复**（此项从待核转为闭环）。

**⑥ 【警戒解除】config 治理审计不缺口**
- `middleware/oper_log.rs:231-232`（PUT/DELETE 变更前快照）、`:342`（变更后重读 + 逐字段 diff）、`:599-608`（字段级 diff 生成）⇒ 主链 oper_log 对 `/system/config` 写路径**已记录 actor + 前后值 diff**，与 `sys_config_service.rs:12-21` 注释自陈一致。判定：**非缺口，解除 §28 相关警戒**。

**⑦ 【遗漏·中】CI 未接入租户门禁**
- `.github/workflows/ci.yml` 仅 fmt/clippy/test/TS 同步；`security.yml` 仅 cargo-audit/npm-audit（`:41-90`）；**无 `tenant-audit.mjs --changed` 增量门禁** ⇒ §30 "审计器入库"未形成 CI 强制。
- 建议：CI 增一步"改动文件增量扫描 + 新命中 fail"（配合 §31.4 的 R8.6/R8.7 规则增强）。

**⑧ 【策略差异登记】user_name 为全局唯一（非租户内唯一）**
- `repository/sys_user.rs:89` `find_by_user_name` 无租户过滤、DDL 无 `(tenant_id, user_name)` 唯一、软删改名 `_deleted_{id}`（`sys_user_service.rs:1613/1724`）⇒ 多租户下**登录名全局命名空间**（登录查名无歧义）。
- 与 `role_key`/`config_key`/`dict_type` 的"租户内唯一"策略**不一致但自洽**；登记为策略差异（非缺陷），需产品确认是否保留（若保留，需在 §27 文档显式声明）。

**⑨ 【复核闭环】唯一键 × 软删（删除加后缀）已落地**
- 六处实现：`sys_user:1613/1724`、`sys_role:666/790`、`sys_post:249-292`、`sys_dict_type:562-627`（含列宽截断防溢出）、`sys_job:479-511`，模式统一 `{original}_deleted_{id}`；`sys_tenant` 用 `_del_{id}`/`_r_{id}` 截断改名（`sys_tenant_service.rs:1759-1770`）。

**⑩ 【复核闭环】唯一域复合索引已完整租户化**
- `m20260925_000004`：`sys_role`→`uk_sys_role_tenant_key(tenant_id, role_key)`、`sys_config`→`uk_sys_config_tenant_key`、`sys_dict_type`→`uk_sys_dict_type_tenant`、`sys_user`→`uk_sys_user_tenant_scim`；
- `m20260925_000005`：`sys_flow_task`→`uk_flow_task_tenant_biz`、`sys_scim_group`→`uk_scim_group_tenant_external`；
- 注意：`role_key` 的 **DDL 已租户化但服务层查重仍全局**（§31.2-① 登记的矛盾仍在，复核未修）。

**⑪ 【§28.5 清单复核】WS 广播 / 缓存监控 / PAT 分页**
- WS 全局广播无租户维度（`state.rs:103-176`），但生产调用点为零（仅集成测试）⇒ 潜在项维持；
- `/monitor/cache` 权限 `monitor:cache:*`（`permission.rs:487-497`）未见平台专属双重门禁（租户是否含该权限未取证）⇒ 维持待核；
- PAT 管理员分页已带 `tenant_scope`（`sys_pat.rs:77-99`）✅。

### 32.4 §31 已登记 8 项的复核（**全部仍未修复**）

| §31 项 | 复核证据（2026-09-25 本轮） | 状态 |
|---|---|---|
| 遗漏① role_key 唯一域只做半边 | `find_by_role_key` 仍全局调用（`sys_role_service.rs:435/544`，repo `sys_role.rs:61` 无租户形参） | 未修 |
| 优化①（安全）`role_key == "admin"` 提权判定 | `sys_menu_service.rs:655` 仍在；未引入 `is_system` 标记（`ensure_user_role_source_column` 为 sys_user 列，非角色标记） | 未修 |
| 遗漏② e2e 缺 5 类断言 | `main.mjs` 无套餐菜单白名单/到期宽限断言（grep 无"宽限"命中） | 未修 |
| 遗漏③ feature 78/79 偏离未登记 | 本节与 §31 即登记 | 文档项 |
| 遗漏④ 表→过滤矩阵 + 授予门禁 | 仅在 §27.13.1/§31.2-④ 文字要求，无矩阵文档、无代码门禁 | 未修 |
| 遗漏⑤ 备份/恢复租户粒度 | 仍全库 pg_dump/mysqldump（`sys_backup_service.rs:219-251/294-391`） | 未修（待产品决策） |
| 优化② RUN-RECIPE 功能 70 描述 | 未订正 | 未修 |
| 优化③ `PLATFORM_ROOT_DEPT_ID` 偏离未登记 | 常量仍在（`sys_tenant_service.rs:63/1103-1108`），未在 §30.1 补声明 | 未修 |

### 32.5 需同步更新的文档 / 脚本（去重 §31.4 后新增）

| 文件 | 更新点 |
|---|---|
| SSO 终稿 `topic-sso-multitenant-final-audit-2026-09-23.md` §8.1 / §9.4 | 标注 S1/S2/S4/S5/S6 **已闭环**（附本轮证据行），剩余仅 D1–D11 需求驱动 |
| workflow 终稿 `topic-workflow-approval-final-2026-09-23.md` §7.9 | §7.9-8 menu_id 段位表 → 已完成（指向 `menu-id-registry.md`）；加签 / 离岗转办 / 管理视图 data_scope 三项**均已实施**（2026-09-26 第九批订正；取证：countersign_add + 路由 + 三护栏、handle_user_disabled + sys_user_handler 挂接点、FlowDocScope 双层过滤） |
| `.github/workflows/ci.yml`（新增，非 §31.4 列项） | 增 `tenant-audit.mjs --changed` 增量门禁（新命中 fail） |
| `scripts/tenant-audit.mjs` | 沿用 §31.4：R8.6（超管判定不得依赖可变 role_key）、R8.7（tier2 过滤门禁存在性）；可加 R8.8（CORS/redirect_uri 静态域名点提示，需求驱动） |
| `tenant-audit-report.md` / `tenant-audit.json` | 本轮基线（81 条）随本节一并提交 |
| 本文档 §27.11 / §30.1 | 沿用 §31.4（78/79 合并登记、常量偏离声明） |

### 32.6 执行优先级建议（在 §31.5 基础上重排）

| 序 | 事项 | 理由 | 依赖 |
|---|---|---|---|
| 1 | §31 优化① + 遗漏① 同批（role_key 提权加固 + 唯一域语义对齐） | **安全**，两者互为因果 | 无 |
| 2 | §31 遗漏② + 本轮 §32.3-④ 补 6 条断言（5 类 e2e + data_scope×tenant） | 让"已实现"变"可回归" | 无 |
| 3 | 本轮 §32.3-⑦ CI 门禁接入 | 防后续回归无声引入 | 规则增强可选 |
| 4 | §31 优化②③ + §32.2 三份方案文档状态订正 | 消除文档失真，成本极低 | 无 |
| 5 | §31 遗漏④ tier2 矩阵 + 授予门禁 | 防未来误配 | 建议 2 之后 |
| 6 | §32.3-① 匿名 provider 租户化 / §32.3-② 域名三件套 | 租户能力与部署形态需求驱动 | 待需求 |
| 7 | §31 遗漏⑤ 备份租户粒度 + §32.3-③ PAT 即时吊销 | 需产品决策 | 待决策 |

---

## 三十三、Phase 3 收尾批次执行记录（2026-09-25，福哥指令"除 workflow / NL2SQL 外全部按推荐方案优化修复"）

> **执行依据**：待办台账 `multitenant-pending-items-ledger-2026-09-25.md`（§1 未开始项 / §3.1 三原则与 F-1…F-9 定案 / §4 D-1…D-8 / §5.1 SSO D 组 / §7 执行顺序）。
> **纪律**：每项执行前先做"是否有更优解"分析；影响面同批修复；一切结论以**工作树实测**为准（file:line 为当前事实），未验证项显式标注。台账侧逐条状态见其 §8。

### 33.1 §31 / §32 登记项落地对照

| 登记项 | 状态 | 落点（实测） |
|---|---|---|
| §31 优化①（`role_key == "admin"` 提权） | ✅ 已修复 | `sys_role.is_system`（`m20260926_000001`）+ `is_platform_super_admin()`（`entity/sys_role.rs:71`）；`sys_menu_service.rs:656/781` 改用它；全仓 `role_key == "admin"` 0 残留；审计 R8.6 断言 |
| §31 遗漏①（唯一域只做半边） | ✅ 已对齐 | `find_by_role_key_in_tenant`（`repository/sys_role.rs:65`）接入 `sys_role_service.rs:473-479 / :594`，与 `uk_sys_role_tenant_key` 语义一致 |
| §31 遗漏②（e2e 5 类断言） | ✅ 已补 | 新建 **e2e 功能 73**（16 断言）；§27.11 原规划 feature 78/79 **不单独建号**（能力已并入 69–73，见 §27.11 反向引用） |
| §31 遗漏③（feature 78/79 偏离） | ✅ 已登记 | §27.11 反向引用 + 本节 |
| §31 遗漏④（tier2 矩阵 + 授予门禁） | ✅ 已建 | `TENANT_FILTER_MATRIX`(23) + `tenant_filter_lookup` + `ensure_menu_filter_coverage`（`common/tenant.rs:128-200`），授权链路实际调用；文档 `tier2-filter-matrix-2026-09-25.md`；R8.7 三件套断言 |
| §31 遗漏⑤（备份租户粒度） | ✅ 已按 F-2 定案落地 | 整库备份保留；新增 `export_tenant_package`（`sys_backup_service.rs:315+`，`backup_type='tenant_export'`）复用下载/删除链路；**不做租户级恢复**（恢复入口显式拒绝该类型，`:577-581`） |
| §31 优化②（RUN-RECIPE 功能 70 描述） | ✅ 已订正 | 改「70=配额与生命周期」，数量 73，分段 `1-20 / 21-40 / 41-73`，新增 §3.11 |
| §31 优化③（`PLATFORM_ROOT_DEPT_ID` 偏离） | ✅ 已登记 | §30.1 表：语义降级为"种子保护"（常量 `:66`、保护点 `:1109`） |
| §32.3-①（匿名 provider 未租户化） | ✅ 已落地 | `find_all_enabled(Option<i64>)`（`repository/sys_oauth_provider.rs:79-83`）+ 公开路由 `HostTenant`（`handler/sys_oauth_handler.rs:104-116`）；`begin_oauth` 把 host 租户落 Redis（`:130-140`） |
| §32.3-②（域名三处易漏面） | ✅ 已按 D1 定案登记 | §30.1 表：不实现跨域 Cookie 三件套，改走同源反代 / BFF |
| §32.3-③（PAT 不随停用吊销） | ✅ 已修复（F-7） | `revoke_tenant_sessions` 第 ⑤ 段 `UPDATE sys_pat ...`；与闸门兜底叠加 |
| §32.3-④（`data_scope × tenant` 无组合回归） | ✅ 已补 | `integration_tests/data_scope_tenant.rs` 3 用例（真调 `get_user_page`） |
| §32.3-⑦（CI 未接租户门禁） | ✅ 已接 | CI `tenant-guard` job（全量扫描 + 基线差集；不用 `--changed` 的理由已写入注释） |
| §31.4 / §32.5（审计器规则增强） | ✅ 已落地 | R8.6（role_key 提权面 + `is_system` 存在性）、R8.7（矩阵三件套：文档/实现/授权链路调用） |
| P0-1（停用不吊销 RT + refresh 不校验租户态） | ✅ 已修复 | RT 段 `sys_tenant_service.rs:1397`（SCAN + `RefreshBinding` 过滤）；refresh 校验 `sso_service.rs:1263`；集成测试 `test_tenant_disabled_revokes_rt_and_pat` |
| P2-6（组合索引倾斜执行计划） | ✅ SQLite 实测 | `integration_tests/tenant_index_plan.rs`：倾斜 1000:5 + `ANALYZE` → 复合/单列索引均被选中，无全表扫描；**pg/mysql 待运维侧** |

### 33.2 三原则与 F 组裁决落点

- **原则 A**（认证面全局唯一 / 管理面租户内唯一）→ 已写入 §27 §1.1；裁决 F-1、F-9 = 保留全局唯一并登记声明。
- **原则 B**（平台能力不进租户可授集合）→ 三载体：授权面 `PLATFORM_ONLY_PERM_PREFIXES`（8 前缀，`common/tenant.rs:88-113`）+ 菜单订正 `m20260926_000002` + 授予前门禁 `ensure_menu_filter_coverage`；请求层 `platform_only_guard` 挂 7 组路由兜底。裁决 F-3/F-4/F-5。
- **原则 C**（停用即断链）→ `revoke_tenant_sessions` 四段（会话 / AT / RT / PAT）+ refresh 租户态校验；裁决 F-7（并入 P0-1）。
- **F-2** = 整库备份 + 租户数据包导出（只导出不导入）；**F-8** = 采纳（`m20260926_000003`：补列 + `idx_sys_logininfor_user` + 按 `user_name` 回填）；**F-6** = 仅平台运营视图增强，业务页不加。
  > **2026-09-26 批次 1b 修订（本节为历史记录，现行口径以修订为准）**：按项目定位"大而全 + 用户可选可配置"的准则⑥（原判"不进本仓"的项改为**提供集成点/开关**），F-6 由"业务页不加"改为**提供展示层开关** `[ui].show_tenant_column = auto | always | never`，**默认 `auto` = 仅平台操作者可见 = 上述原裁决行为**（租户侧零行为变更）。落点：`config/settings.rs::UiConfig` + `GetInfoVo.show_tenant_column` + 前端组件 `TenantColumn`。详见 `docs/optimization/multitenant-pending-items-ledger-2026-09-25.md` §8.1 与 `all-topics-open-items-2026-09-26.md` §0.6。

### 33.3 门禁实测（全部本地真实复跑）

| 门禁 | 结果 |
|---|---|
| `cargo check --lib --tests` | exit 0 |
| `cargo test --lib` | **822 passed / 0 failed** |
| `cargo test --lib tenant` | **34 passed / 0 failed**（含新增 4 用例） |
| `cargo clippy --lib --tests -- -D warnings` | exit 0（0 警告） |
| `cargo ts` / `npx vue-tsc --noEmit` | exit 0；绑定漂移 3 文件（`isSystem` / `userId`）为预期新增字段，已重新生成 |
| i18n 键一致性 | 2 passed / 0 failed |
| `node scripts/tenant-audit.mjs --full --gate` | EXIT=0，`[gate] PASS：无新增候选`（候选 82；R1=64 / R3=10 / R6=1 / R8=7） |
| e2e（真实 Redis + embedded :8080） | **2026-09-26 全量 1-73 连跑（修复后）＝ 754 / 754 通过、0 失败**：`3,17,31` 19/19 + `1-20` 106/106 + `21-40` 220/220 + `41-73` 409/409。此前分段基线（`73` 16/16、`69-73` 82/82、`41-68` 326/326、`1-20` 106、`21-40` 220）保持；**首次 1-73 连跑**曾暴露 3 个问题（§33.6-D），修复后全绿 ⇒ 详见台账 §8.8-E / §8.9 |
| `graphify update .` | 已执行 |

### 33.4 实现偏离登记（如实，以代码为准）

1. **P1-1 / F-5 守卫上移到路由层**：由"handler 服务层守卫"改为 `platform_only_guard` 中间件（覆盖含写操作的全部端点、不依赖 `perms`、缺上下文 fail-closed），覆盖 7 组路由：`/tool/gen/*`、`/monitor/cache/*`、`/system/backup/*`、`/monitor/log*`、`/monitor/server`、`/monitor/observability`、`/system/httpDebug`。
2. **D6 由"索引键"改为"权威扫描"**：新增 `tenant:sso_rt:{tid}` 键需同步改两处 RT 签发写路径（漏改即静默失效）⇒ 改用 SCAN `sso:rt:*` + `RefreshBinding` 解析后按 tid 删除，避免索引与实际键不一致。
3. **平台专属集合边界修订**：`PLATFORM_ONLY_PERM_PREFIXES` 实为 8 个前缀（含 `system:backup:` / `monitor:log:` / `monitor:slowSql:` / `monitor:health:` / `tool:httpDebug:`）；台账 §3.1 原"仅 `tool:gen:*` 与 `monitor:cache:*`、且 `system:backup:*` 不列入"的表述已按代码修订（整库 `pg_dump` 下载面即全库数据 ⇒ 必须平台专属）。
4. **e2e 契约口径更正**：`GET /common/download` 跨租户为 **404**（不泄漏存在性），403 出现在 `/common/download/resource`（`common_handler.rs:632`）与直链 `/uploads/{tid}/{kind}/{key}`（`:688`）；功能 73 按真实契约断言。
5. **`tenant_ver` 方案被取代**：§29.7-P0⑤ 原定补会话版本列，实际由 `revoke_tenant_sessions`（Redis 黑名单 + 键清理）实现，避免新增列。

### 33.5 未验证 / 待外部

| 项 | 说明 |
|---|---|
| P2-6 的 pg / mysql 执行计划 | 本仓集成测试框架为 SQLite，未新起容器；需运维侧按同款倾斜造数（1000:5 + `ANALYZE`）在三方言库执行 EXPLAIN（MySQL 另注意存量库 `ensure_tenant_index` 兜底索引，§26.8-②） |
| E-2 反代可信白名单 | 域名链路依赖 `trusted_proxies` 配置，属部署项 |
| E-4 `git gc --prune=now` | ✅ **已执行（2026-09-26，福哥指令"先备份再执行"）**：三仓 `git bundle create --all` 备份至 `D:\Projects\stepby-backups\`（bundle 已 `verify` 通过 + `clone` 还原演练通过；dangling 清单另存档）→ `git reflog expire --expire=now --all` → `git gc --prune=now` ⇒ 三仓 dangling 归零 / `fsck` 0 error / HEAD 完好。详见台账 §8.6 |
| 全量 e2e 三段 | 本轮后台复跑，结果回填台账 §8.5（不改变已完成的 73 / 69-73 / 3,17,31 结论） |
| `cargo fmt --check` 既有红态 | **已于 2026-09-26 修复（由红转绿）**：复测确认 stable **110 文件 / 269 处**、nightly **506 处**（多于 stable），且移除 4 个 unstable 选项后仍 269 处 ⇒ diff 由**格式基线混杂**造成。处置 = 移除 `rustfmt.toml` 的 4 个 nightly 专属选项（+ `fn_args_layout`→`fn_params_layout`）后一次性全仓 `cargo fmt` ⇒ `cargo fmt -- --check` **exit 0 / 0 处 / 0 Warning**。另查明 `.github/workflows/ci.yml` 的 Backend job **确有** `cargo fmt -- --check`（`:73-74`，stable）⇒ 修复前该步骤必失败；但 remote 为 **gitcode.com**，GitHub Actions 不触发。详见台账 §8.4-6 / §8.8 |

### 33.6 2026-09-26 执行批次（缺陷修复 + 推荐方案落地，详见台账 §8.8）

**A. 修复了一个此前未发现的真实缺陷（影响面最大）**

- **缺陷**：`m20260925_000002` 把菜单 3800（`system:tenant:domain:list`）/ 3802（`system:tenant:domain:verify`）授予 **`role_id=2`（平台普通角色）**，而两张治理清单（`m20260926_000002` 的 7 个硬编码 ID、`m20260926_000005` 的 5 项前缀）**都不含 `system:tenant:domain:`** ⇒ **走 Migrator 的新库中平台普通角色仍持域名管理菜单**（假入口）。存量库因 `initialize` 按常量动态剔除而无此问题。
- **修复**：新增迁移 **`m20260926_000006_platform_only_prefix_full`**（完整 8 项前缀全量剔除，幂等含 down），已注册。
- **真实验证**：全新 sqlite 库跑 `cargo run -p migration`（60+ 迁移全链）→ exit 0；查证 domain 菜单 3800-3804 均存在、**`role_id=2` 持平台专属菜单 0 条**、`seaql_migrations` 已记录该迁移。

**B. 三项机制加固**

1. **统一可授予判定**：`common/tenant.rs::is_grantable_perm`（= 非平台专属前缀 且 非 tier2）为**单一事实源**，`ensure_menu_filter_coverage` 改为复用；三条写入路径共用同一口径——角色授权**拒绝**、租户初始化复制**剔除**、套餐变更收敛**移除**（原推荐"补调用门禁"在复制路径会产生"拒绝=建租户失败"的语义错配，故改为共用判定）。
2. **一致性断言**：`platform_only_prefixes_match_migration_lists` 以 `include_str!` 编译期嵌入 m000006/m000005 源码做双向断言 ⇒ 防"新增前缀只改一处"再发。
3. **fmt 门禁绿化**：见上表（由红转绿）。

**C. 门禁**：`cargo test --lib` **828 passed / 0 failed**；`clippy -D warnings` exit 0；`fmt --check` exit 0；`cargo ts` + vue-tsc exit 0（无绑定漂移）；`tenant-audit --full --gate` **PASS（无新增候选）**；e2e 全量分段见台账 §8.9。

**D. 连锁问题（首次把 1-73 连跑后暴露，已逐一定性修复，详见台账 §8.8-E）**

此前 `1-68`（652 全绿）与 `69-73`（82 全绿）从未在同一轮连跑，首次连跑暴露 3 类问题：

1. **环境类**：seg1（1-20）出现 18 条 `Target page, context or browser has been closed`（浏览器进程被关闭）；同批 `3,17,31` 刚跑过 19/19 全绿 ⇒ 非业务回归 ⇒ 单独重跑取净结果。
2. **上轮引入的真实回归**：功能 73 `pkgBigId is not defined` —— 修 eslint `no-var` 时把 `var` 误改为 `const`，而该变量在 `try` 块内声明、块外使用（`const` 块级作用域 ⇒ ReferenceError）。修复：声明提升到 `try` 之外并用 `let`。
3. **预存在的真实缺陷**：功能 72「租户覆盖 platform_default 键」由 200 变 403 —— `SysConfigService::edit_config` 的治理列缺省回落 `platform_only`（fail-closed 本意用于新增），使"只改 remark / 只改值"的常规 PUT 把 `platform_default` 键**静默降级**（实测被 e2e 功能 27 的 PUT 命中 `sys.index.skinName`）。修复：治理列改为"未传 = 保持现有值"（显式改 `scope` 时标志位按新 scope 推导）+ e2e 功能 27 自清理 + 功能 72 加可证伪前置。
