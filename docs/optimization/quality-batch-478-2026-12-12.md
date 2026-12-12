# 质量批次 b478：SSO/auth 安全边界 + 权限面假入口 + 前端一次提交三处不闭环 + 判据自纠

**日期**：2026-12-12
**起点**：b477 已提交（三仓干净）。根仓 HEAD=97fc0d6 / axum=32692be / vue=2baf95c。

---

## 1. 立项方式

本轮不预设主题，改为**按覆盖面缺口定向深审**：先统计 b470–b477 八轮台账对各文件的
提及次数，挑出「超大且近八轮从未被审计」的模块作为本轮面：

| 模块 | 行数 | 近八轮覆盖 |
|---|---|---|
| `service/sso_service.rs` | 4800 | 0 |
| `service/auth_service.rs` | 3712 | 0 |
| `middleware/permission.rs` | 2822 | 0 |
| `config/settings.rs` | 5734 | 0 |
| `views/tool/recording/index.vue` | 1472 | 0 |
| `views/tool/build/RightPanel.vue` | 1230 | 0 |
| `composables/useCrudTable.ts`（作为共享工具） | 933 | 仅 b474 类型层 |

并行双端只读审计 → **逐条回码核实**（审计结论一律当假设，`file:line` 取证后才立项）→
按族修复 + 每项修后横向检索 → 变化面测试 + 变异验证 → 门禁 → 文档 → 每项独立 commit。

**本轮有 3 条审计结论在回码后判定为误报**（§6），这是立项流程的一部分而非失败：
审计的"疑似"与代码事实之间必须过一次 `file:line`。

---

## 2. 后端

### 2.1 P1：超时档位对同源部署前缀失效（`middleware/request_timeout.rs`）

**病根**：`request_timeout_guard` 挂在 `with_state` 之后的**最外层**，而
`Router::nest("/prod-api", …)` 的 `StripPrefix` 在**内层**才剥前缀。线上前端
`baseURL=/prod-api` ⇒ 本层读到的是带前缀的原始路径，而 `LONG_RUNNING_ROUTES`
按路由模板（无前缀）登记：

```
path_matches_template("/system/backup/restore/{backupId}", "/prod-api/system/backup/restore/7")
  → 首段 "system" ≠ "prod-api" → false → 落回 120s 默认档
```

后果链（模块文档早已写明、但只对无前缀路径成立）：300s 的 `psql -f` 在 120s 被
future 丢弃 ⇒ 库处于**部分恢复态**（无事务可回滚）；紧随其后的
`store.lock_release` **永不执行** ⇒ 恢复锁泄漏到 600s TTL，期间所有恢复请求 400，
而运维看到的是"另一个恢复正在进行"——一个并不在进行的恢复。

**同类横向检索**：`normalize_api_prefix` 的消费者原有 6 处
（permission / rate_limit / oper_log / op_recording / pwd_gate / observability），
`request_timeout` 与 `response_cache` 是仅有的两处漏网——**两处同轮一并修**：

- `request_timeout_guard`：路径先归一化再查档；
- `response_cache_middleware`：白名单是"去前缀精确段比较"，不归一则线上永不命中
  （缓存层等于关闭，且没有任何日志说它关了）。归一是幂等的，已剥前缀的路径原样返回。

**判据**：原 `long_running_routes_get_the_long_tier` 只用无前缀路径断言 ⇒ 对"归一化
漏做"这件事**恒绿**（假绿）。新增两条：
- `prefixed_paths_reach_the_same_tier`：对 `API_PATH_PREFIXES` 的**每个**前缀 ×
  **每个**登记项跑一遍，且直接调生产的归一函数（不在测试里自己剥前缀，否则两份逻辑
  仍可分叉）；
- `prefix_normalization_does_not_leak_the_long_tier`：`/prod-apixyz/system/backup`
  不得被误剥成 `/system/backup`（否则是给一个不存在的路径发 360s 挂起窗口）。

### 2.2 P1：PAT 可绑定 passkey / 改第二因素 / 绑第三方身份（`middleware/permission.rs`）

**病根**：`is_pat_management_path` 只封 `/sso/`、`tokens`、`pat`。而
`/system/user/webauthn/*`、`/system/user/totp/*`、`/oauth2/bind|unbind` 在
`is_login_only_path` 里是"仅需登录"（不需要 RBAC 键），**PAT 的作用域只约束 RBAC 键、
不约束"仅登录"路由** ⇒ 一枚被缩权到 `["system:user:list"]` 的 PAT 照样能调它们。

完整攻击链：

```
缩权 PAT → POST /system/user/webauthn/register/finish（绑攻击者自己的 passkey）
        → POST /login/webauthn/finish（公开端点，passkey 单因素）
        → 拿到该用户**全权 JWT**
```

即"作用域令牌自我扩权到完整会话"，正是该函数存在的理由。`/oauth2/bind` 同形（绑第三方
身份后可用该身份登录）；TOTP 自助面同理（PAT 不得改第二因素）。

**修法**：三族路径全部纳入 PAT 禁止面。**判据两条腿都要有**：
- 正向 `pat_cannot_manage_authenticators_or_second_factors`：14 个路径逐条断言
  （不是"有一个命中就行"——每条对应一条独立的扩权链）；
- 反向 `pat_can_still_call_ordinary_business_endpoints`：6 个普通业务端点必须**不**
  被这条判据命中。反向比正向更重要：判据一旦过宽（如 `starts_with("/system/user/")`
  全包），PAT 的核心用途（机器调用业务 API）直接失效，而现场表现是"令牌有效却全 403"。

### 2.3 P1：passkey 登录完全绕过 TOTP（`webauthn_handler` + `auth_service`）

**病根**：`finalize_webauthn_login` 直接签发令牌，**从不查** `totp:enabled:{uid}`。
密码登录链路第 5.5 步有 `verify_totp_if_enabled`，passkey 链路没有 ⇒ 用户启用 TOTP 后
以为"账号有两把锁"，实际只要 passkey 就能单因素登录。与 §2.2 组合后危害放大：
缩权 PAT 绑 passkey → passkey 登录绕过 TOTP → 全权 JWT。

**修法**：`verify_totp_if_enabled` 是私有方法且需要 `LoginContext`（含 IP/UA 供失败
审计）。新增 `auth_service::verify_totp_for_webauthn_login` 作为**唯一包装**，内部仍走
同一个 `verify_totp_if_enabled`（判定、限流、锁定、日志全同源，不另写第二份）。
`WebauthnLoginFinishDto` 增可选 `totp_code`；handler 在**签发令牌之前**校验。

**语义**：未启用 TOTP ⇒ 直接 Ok（passkey 单因素足够）；已启用 ⇒ 必须给出有效码，
缺失/错误按既有 1003/429 契约（与密码登录逐字段一致）。

**前端**：`assertionToDto` 增可选 `totpCode` 透传（空串归一成 `null`
——自动生成的 DTO 把 `Option<String>` 映成 `string | null`）；登录页把表单里已填的
TOTP 码传进去；未填 ⇒ 服务端回 1003 ⇒ 页面进入 TOTP 步骤（与密码登录同一交互）。

### 2.4 P1：`system:uploadConfig:` / `system:webhook:*` 未入平台专属清单

两处**同一族**：perms 不在 `PLATFORM_ONLY_PERM_PREFIXES` ⇒ `is_grantable_perm` 判
"可授予"、`prune_unassignable_menus` 不剪 ⇒ 租户可见但请求恒 403（本仓明令禁止的假入口）。

**a) `system:uploadConfig:`**（菜单 4103）——三个端点（含 `switchBackend`）在 handler 内
都有 `ensure_platform` 门控，语义早就是平台专属；同一批的 4102 `system:aiConfig:` 早在册，
4103 是漏登记。

**b) `system:webhook:` 全小写族**——这里有个**必须看清的区别**：`system:webHook:`（驼峰）
与 `system:webhook:`（全小写）是**两张不同的表、两个不同的租户归属**：

- `system:webHook:` → `sys_web_hook` / `sys_web_hook_log`，两表都有 `tenant_id`
  ⇒ 已在 `TENANT_FILTER_MATRIX` 按 Covered 覆盖，**租户可自管自己的回调**（不动）；
- `system:webhook:` → `sys_webhook_event`，**无 `tenant_id`、无 operator 入参**
  （`change_event_enabled(id, enabled)` 全平台共用一张事件目录）⇒ 租户改一次就下架
  **所有租户**的事件订阅与测试发送。

前缀匹配**区分大小写** ⇒ 查表 None ⇒ 既非平台专属也非 Tier2 ⇒ 可授予。租户管理员
经 `system:role:edit` 自授 `system:webhook:event:edit` 后可停掉全平台事件目录。三个键
（`event:list` 暴露平台级事件清单含 payload 样例 / `event:edit` 改启用态 / `test-send`
以平台身份向 hook 投递真实请求）一并收口。

**迁移**：新增 `m20261205_000001_platform_only_upload_config.rs`（完整 18 项清单，
`LATEST_SRC` 推进）；启动兜底复用既有 `ensure_tenant_role_menu_governance`
（以同一常量做「能力位感知的回收」，天然幂等）——**刻意不另写清理语句**，否则会造出
两份严格度不同的回收逻辑。

### 2.5 P1：`change_event_enabled` 无审计留痕 + 台账分类错

**病根**：签名 `(id, enabled)` **完全不接收操作人**，而该表全平台共用——改一行的效果是
"所有租户都不能再订阅/测试该事件"。这是 b470 记录过的同型形态（`sys_web_hook` /
`sys_role` / `gen_table` 的删除审计全因此为空）：**handler 明明拿到了 `Operator`，
是服务层签名把它丢掉的**。

**台账分类也错**：`sys_webhook_event` 原登记为 `Infra` + `why: "WebHook 事件流水：出站
投递的中间态"` + 无动作。两处都不成立——它不是"流水"（流水是 `sys_web_hook_log`），
且按 AGENTS 的判定问法「这张表的某一行被改掉之后，谁的能力变了？」，答案是"全部租户"
⇒ Governance + `UPDATE`。

**修法**：签名扩为 `(id, enabled, operator_user_id, operator_name)`；在同一事务内
`before` 读取（**必须在 `update` 之前**，否则 before/after 同值，审计说不出改成了什么）
→ 更新 → `audit_update`。台账改 `Governance` + `acts: &[AuditAct::Update]`。

**踩到的坑（值得记）**：首版在事务闭包里调用的 `repo.find_by_id` / `repo.update_enabled`
用的是 `&self.db`（**另开连接**）⇒ 既读不到事务内状态，又在事务持有期额外占一条池连接，
实测把连接池打满、该链路直接 **503 `Connection pool timed out`**（集成测试抓到）。
修法：新增 `find_by_id_conn` / `update_enabled_conn` 走调用方传入的 `txn`。

### 2.6 P2：SSO 登出拉黑 TTL 硬编码 24h（`sso_service.rs`）

`blacklist_user_sessions` 用 `now + 86_400` 定拉黑 TTL，理由写的是"索引与 JWT 同 TTL，
24h 足以覆盖任何在途会话"。**这个前提只在 `expire_hours <= 24` 时成立**——配置允许
1..=8760。配成 72 后：用户登出 → 拉黑 24h → 25h 后黑名单键过期 → **原 JWT 仍有 47h
有效期 ⇒ 会话复活**。同一仓 `auth_service::logout` 用的是 `claims.exp` 精确 TTL，
两处口径相反，且常量方向是"短于真实寿命" ⇒ fail-open。

修法：`SsoService` 增 `session_ttl_secs`，由 `state` 从
`config.jwt.effective_expire_secs()` 注入（与 online 键 TTL **同一派生函数**，不手算）。
用 builder 而非改构造签名：漏注入时退化为 24h（默认配置下等价），不产生新的安全倒退。

### 2.7 P2：`edit_client` 停用不吊销存量 AT（`sso_service.rs`）

`enabled` 是 `SsoClientUpsertDto` 的可编辑列（`normalize_flag` 允许传 "0"），但
`edit_client` 只落库不吊销；而 `toggle_client`（另一个把 enabled 改 0 的入口）有
`revoke_user_client_tokens` 级联。**同一语义两个写入口、两种严格度**：管理员用"编辑"
停用 → 名下用户 AT 继续有效；之后再启用 → 那批本该永久作废的令牌原样复活。

修法：`edit_client` 增 `store` 参数，事务提交后（吊销是共享态副作用，不得回滚业务写入）
按 `saved.enabled != "1"` 级联吊销，与 `toggle_client` 同口径、同一记账函数。

### 2.8 P2：SSO 协议面读路径无租户谓词（`authorize` / `userinfo`）

`sys_oauth_client` 是**租户私有资源**（集合读按 `tenant_scope` 收窄、单条读写走
`tenant_allowed`；平台创建的为 0、对租户不可见）。但协议面（authorize/consent/userinfo）
此前完全不校验 client 的租户，**与写侧 404 隔离口径相反**：租户 A 建的 `client_id=x`，
租户 B 的用户访问 `/sso/authorize?client_id=x` 能拿到授权码，A 的 RP 收到 B 租户用户
身份（`CodeBinding.tid=B`），B 用户还能读到 A 的应用名/logo。

修法：authorize 用 `tenant_allowed(identity.tid, client.tenant_id)`；
userinfo 用 `tenant_allowed(binding.tid, client.tenant_id)`（只在校验 authorize 时不
够——client 的 `tenant_id` 之后可被改）。对外口径与"客户端不存在"**同一错误**，
不泄露"这个 client 存在但属于别人"。

### 2.9 P2：`userinfo` 不复检租户运行时 + `revoke` 不校验令牌归属

两处**同族**："同一道闸门两处只装了一处"。

- `userinfo`：`token_refresh` 会 fail-closed 拒绝停用租户续期，但 `userinfo` 只查
  `client.enabled` ⇒ 租户停用后存量 AT 在 TTL 内仍取得到身份。补与 `token_refresh`
  **逐字段一致**的复检（读失败 fail-closed、宽限期放行——userinfo 是只读端点）。
- `revoke_token`：`introspect` 明确比对 `binding.client_id`，`revoke` 不比对 ⇒
  已认证的 client A 能把 client B 的令牌传进 `/sso/revoke` 删掉它。按 RFC 7009：
  **不执行吊销但返回 200**（规范要求不泄漏令牌存在性/归属）。

### 2.10 P2：同意票据存储故障被折成 400（`sso_service.rs`）

`store.consume` 失败原映射为 `consent_ticket_invalid`（400 参数错误语义、客户端不该
重试），真实原因是共享态不可用（应 503 可重试）。同文件 `resolve_session` 对同类存储
失败就是 503 fail-closed。修法：改 503 + `error.common.cache_failed`。

### 2.11 P2：`lookup_user_profile` 把读库失败折成空资料（`sso_service.rs`）

`_ => (String::new(), String::new())` 把 `Err` 与 `None` 折叠成同一结果 ⇒ DB 抖动时签发
的 id_token 里 `email:""` + `email_verified:false`，RP 侧用户邮箱被清空，日志一行都没有，
与"该用户没填邮箱"**逐字节相同**，事后无法归因。

修法：三态分开——读失败上抛 503（授权流程可重试）；用户不存在拒绝签发（401，否则 RP
拿到一个不存在的身份）；只有"查到了但没邮箱"才产出空串。

### 2.12 P2：登录锁定「检查→校验→计数」三段非原子（`auth_service.rs`）

`check_fail_count`（读计数）→ Argon2 校验 → 失败时 `incr_with_ttl`，三段之间无互斥。
20 个并发错误口令请求全部在计数为 0/4 时通过 check（此时还没人自增），全部进入 Argon2，
计数随后才各自 +1 ⇒ **300s 窗口内的实际尝试次数不受 5 次上限约束**。IP 限流按 IP 分桶，
跨 IP（代理池）完全无效 ⇒ 用户维度的锁定是唯一账号级防线，必须真正原子。

**为什么不是"先自增再校验"**：后者会让**成功登录**也消耗配额（正常用户一天登 5 次就被
锁），语义错误。正确的不变式是"同一账号的「读→判定→校验→计数」串行执行"，正是
`write_guard` 的形状。闸内**重读**计数（不得用闸外快照——那正是缺陷形态）；锁键按
**归一化用户名**分片（与失败计数键同一派生函数 `login_fail_key`，否则变体各自持锁、
爆破重新获得双倍并发度）。

### 2.13 P2：锁屏解锁无失败计数 / 无限流 / 无审计（`auth_service.rs`）

`unlock_screen` 只做一次 Argon2，失败直接 401——没有失败计数、没有独立限流、不写
`sys_logininfor`。攻击者接触未锁屏终端（或窃得 token）后可**无限次**猜密码，而这条链连
"有人正在爆破"都留不下痕迹（`initialize/rate_limit.rs` 的敏感档只登记了管理员解锁端点）。

锁屏的语义本就是"离开后重新证明是你"——它是登录的第二形态，因此复用**同一套**计数键
与锁定窗口：① 两处共享配额（不能靠换端点拿双倍尝试次数）；② 管理员"解锁用户"一处操作
同时解除两边；③ 锁定文案与登录逐字相同（不泄露"这条链也计数"）。

### 2.14 P2：用户枚举时序差（`auth_service.rs`）

不存在分支只走 1~2 次 SELECT 就返回，存在用户额外付一次 Argon2id（实测基线 17.7ms）
⇒ 响应时间差一个数量级，一次计时就能筛出"用户存在"。文案已统一、状态码已统一，
**时序没统一** ⇒ 反枚举只做了一半。

修法：跑一次**真实的** Argon2 校验（对运行时惰性生成的 dummy 摘要），使两条路径 CPU
开销一致。**不用 `sleep`**：睡眠时间与真实校验耗时不等，负载一变就又分出高下；做同样的
计算则天然同步。dummy 摘要在**运行时惰性生成**（不是硬编码 PHC 串）——硬编码会把 argon2
参数钉死在源码里，配置一变就与实际校验耗时脱钩，而判据看不见这件事。

### 2.15 P2：备份加密非法值静默按明文处理（`settings.rs` + `sys_backup_service.rs`）

读取侧原判据 `if encryption != "aes256gcm" { 不动文件 }` 是 **fail-open**：写成
`AES256GCM`（大小写）、` aes256gcm`（尾随空格）、`aes-256-gcm`（连字符）或任何拼写
错误时全部落进"off"分支 ⇒ **整库 dump 明文落盘、零日志零告警**，而该字段自述
"开启态必须真加密（fail-closed）"。

修法两层：① 新增 `BackupEncryption` 枚举（`parse` 容错大小写与首尾空白，拼写错误返回
`None`）；② 启动期 `validate_secrets` 的 `None` 分支 `bail!` 拒绝启动（配置错误应在
部署时暴露，而不是等到第一次恢复发现文件是明文）；③ 读取期 `None` 按**失败**处理
（返回 Err 让备份失败），不再静默跳过。

### 2.16 P2：HEAD 请求在 `deny_by_default` 下全部 403（`permission.rs`）

axum 的 `get()` 同时服务 `GET` 与 `HEAD`，但 `PERM_ROUTE_TABLE` 与
`is_login_only_path` 只登记 `GET` ⇒ `HEAD /getInfo` 落进"未登记 + 不在白名单"分支被
**403**，且每条刷一条 `<unmapped>` 审计。存活探测 / CDN 预检 / 部分 HTTP 客户端会用
HEAD，表现为"GET 正常、HEAD 全 403"。

修法：`normalize_method_for_perm` 把 HEAD 归一成 GET，**两张表共用同一份判据**（在两张
表里各加一遍 HEAD 条目的维护成本是两倍，且新增路由只会写 GET，缺陷必然复发）。

### 2.17 收敛：`is_unique_violation` 四份副本 → `common/db_error.rs`

「这条 DbErr 是不是唯一约束冲突」原有 **4 份副本、口径各不相同**：

| 位置 | 判据 |
|---|---|
| `repository/op_recording.rs` | `unique` \|\| `duplicate` |
| `service/scim_group_service.rs` | `unique` \|\| `duplicate`（大小写双写） |
| `shared_store/local_store.rs` | `unique` \|\| `duplicate` \|\| `1062` |
| `integration_tests/write_guards.rs`（判据侧） | 只判 `unique` |

三方言文本并不一致（SQLite `UNIQUE constraint failed` / MySQL `Duplicate entry … 1062` /
PG `duplicate key … unique constraint`）。**只判 `unique` 的那几份在 MySQL 上漏判**
（MySQL 文本只有 `Duplicate entry`，`unique` 只出现在 key 名里且不一定有）。收敛后新增
`is_foreign_key_violation`（两者 HTTP 语义不同：唯一冲突=400"已存在"、外键冲突=409
"仍被引用"），并配 3 条判据（三方言样本 / 反方向不误判 / 两类分得开）。

> **注**：`From<DbErr> for ServiceError` 早已用 SeaORM 的 `sql_err()`
> 做结构化判定（`SqlErr::UniqueConstraintViolation` → 400），那是**另一条路径**且是对的。
> 本收敛只覆盖"在 `From` 之外单独判字符串"的那几处（重试/409 映射）。

---

## 3. 前端

### 3.1 P1：表格重挂载后选择集残留，批量删除作用于看不见的行（`useCrudTable.ts`）

**病根**：`loading=true` 会让页面的 `<SkeletonTable v-if="loading">` 把
`<el-table v-else>` 整个卸载，而 EP 卸载时**不发** `selection-change`（`clearSelection`
只在 `setData` 时跑，组件销毁不跑）⇒ `ids` 仍留着上一页的勾选，屏上已无任何勾选。

用户看到"没选中任何行"、批量删除按钮却可用（`multiple=false` 未被重置），点下去删的是
**看不见的那几行**——`ids` 进 DELETE 的唯一来源就是这里。

**为什么放在 `getList` 的 `loading=true` 之后、请求之前**：选择集描述的是"当前屏上的行"，
一旦开始取新数据，那个前提就不成立了。放在响应落地处（`dataList.value = …`）会漏掉
**请求失败**分支——失败时表格同样是空态，勾选同样不该留着。

**收敛**：新增 `clearSelection()`（`ids`/`single`/`multiple` 三者同源必须一起改）；
删除成功后那三行手写代码也改为调它（两份必然漂移）。

### 3.2 P1：角色"取消"绕过脏表单确认（`views/system/role/index.vue`）

本页自写的 `cancel()` 遮蔽了组合子同名实现（那份走 `confirmLeave`），且未解构组合子的
`cancel` ⇒ 点"取消"直接 `open=false + reset()`，改了角色名/菜单授权后一路无提示丢弃。
反讽的是 × / ESC / 遮罩走 `:before-close="beforeDialogClose"` 是**有确认**的——
同一件事两个入口两种严格度，用户学到的是"取消是安全的"。

修法：解构时别名 `cancel: cancelConfirmed`，本页 `cancel()` 委托给它。别名是刻意的
（模板绑的是本页的 `cancel`，名字不同才不会被遮蔽——遮蔽正是本轮修的缺陷本身）。

### 3.3 P1：`handleAdd` 在 `await` 之后写 `open/title` 不判票（同文件）

原实现只 `invalidate` 不 `begin` ⇒ `await getMenuTreeselect()` 之后**无条件**写
`open/title`。失败序：点"新增"（树在飞）→ 立刻点行内"编辑"（begin 新票，getRole 先回，
form=A、title=编辑）→ 新增的 await 后到，把 title 改回"新增"而 form 仍是 A ⇒ 用户以为
在新增，点确定走 `updateRole` **改掉 A 的名字与授权**。

修法：作废之后**自己取一张新票**，`await` 之后再判票。

### 3.4 P2：回放关闭后 `replayLoading` 永不释放（`views/tool/recording/index.vue`）

`submitReplay` 的 finally 是 `if (replayGuard.isCurrent(ticket)) replayLoading = false`，
而 `resetReplay`（`@closed` 触发）**只作废票据、不复位 loading** ⇒ 那次判票必然失败 ⇒
`replayLoading` 永远停在 true。再打开任意录制，回放按钮恒 `:loading` 且禁用，只能整页
刷新恢复。语义上 loading 属于本界面，关框就该复位。

### 3.5 P2：表单构建器 `formConf` 直包模块单例（`views/tool/build/index.vue`）

`ref(formConfData)` 直接包住 `@/utils/generator/config` 的模块级对象。本页无 keep-alive、
每次进入都是真重挂载，但用户在"表单属性"页签改的 gutter/size/labelWidth/span 全写进了那个
模块对象 ⇒ 离开（确认放弃）后再进入，画布回到默认图而 formConf 仍是上次的值——"放弃修改"
只放弃了一半，且没有任何入口能改回默认（除非刷新整页）。与 b477 给 `drawingList` 做的
深拷贝**同型漏改**。修法：同样深拷贝。

### 3.6 P2：用户"修改"缺载荷守卫，空载荷退化成新增（`views/system/user/index.vue`）

`...(response.data || {})` 把"详情读不到（data 为 null）"折叠成空对象 ⇒
`editUser.userId` 是 undefined；弹窗照开，点确定时 `submitForm` 走 `form.userId == undefined`
分支 ⇒ 调 `addUser`，**凭空多出一个同名用户**（用户以为在改，实际在加）。
组合子对同一形状早有硬守卫（提示"详情加载失败"且不开框），本页是手写取数、漏了这一处。

### 3.7 P2：角色备注无长度约束，前端放过、后端 400（同文件）

后端 `RoleAddDto.remark` / `RoleEditDto.remark` 都是 `length(chars, max = 500)`，前端不设限
⇒ 粘 600 字校验全过、提交 400，提示只说"参数错误"。同仓 `UserFormDialog.vue` 的 remark
有 `maxlength="500"`——两处口径必须一致（前端不该放过后端必拒的输入）。

### 3.8 P2：`scimGroup` 外层 try 缺 catch（`views/system/scimGroup/index.vue`）

b476 给本页加同步闸时把 `try` 写在闸外层却漏了 `catch` ⇒ `await confirmAction(...)` 一旦
拒绝就逸出 async 点击处理器，被全局 errorHandler / ErrorBoundary 接管（整页可能被卸载），
拦截器已弹出的 toast 随页面一起消失。这是 b141 立案的形态，由既有守卫
`asyncApiRejection.guard.test.ts` 抓到（**基线跑门禁时就红了**，属预先存在的问题）。

---

## 4. dangling 审计：16 枚 lint-staged 备份恢复可达性

基线跑门禁时 `dangaudit` 判红：`stepby-vue` 新增 16 枚不可达提交（全部是
`WIP on main: …`，即 `lint-staged` 每次提交前 `git stash create` 的备份）。

**处置**（与 b242/b458 同一方法论）：逐枚打印 `git rev-parse <sha>^{tree}` 与
`git diff --name-only <sha> HEAD` 作为证据，然后以 `HEAD^{tree}` 为树、`旧归档 tip` +
全部 16 枚为父生成归档提交，前移 `refs/archive/lint-staged-backups` ⇒ 16/16 成为归档祖先
（逐枚 `merge-base --is-ancestor` 复核）。为缺证据的一枚（377c59e）写 dispositions 条目
（36 文件的逐文件 `git log` 着落证据），再 `--update-baseline`。

> 注意：**归档不要求 `diff` 为空**。这些备份是"提交前暂存区快照"，与 HEAD 有差异是常态
> （提交内容 = 备份内容 + 后续修补）。归档要解决的是**可达性**（不可达对象无法被回查），
> 不是"内容是否已落地"——后者由逐文件 `git log` 证据回答。

---

## 5. 同类横向检索

| 维度 | 检索键 | 命中点与判定 |
|---|---|---|
| **同一判据** | `normalize_api_prefix(` 全部调用方 | 8 处：permission/rate_limit/oper_log/op_recording/pwd_gate/observability 已有；`request_timeout` + `response_cache` **本轮补**（两处同缺陷） |
| 同一判据 | `contains("unique")` / `contains("duplicate")` | 4 份副本 → 收敛 `common::db_error`（§2.17）；`From<DbErr>` 走 `sql_err()` 是另一条正确路径，不动 |
| 同一判据 | `is_unique_violation` 全部定义 | 3 处定义（op_recording / scim_group / local_store）全部改为委托 |
| **同一入口** | `edit_client` / `toggle_client`（同一语义两写入口） | 停用级联吊销：toggle 有、edit **本轮补** |
| 同一入口 | `enabled` 列的全部写入点 | 上述两个入口 + `rotate-secret`（不动 enabled）；已齐 |
| 同一入口 | `SsoClientUpsertDto` 可编辑列 | `enabled`（本轮）、`redirect_uris`/`subject_type`（b460 已审计）；无第三处 |
| 同一入口 | PAT 禁止面路径族 | 扩展前 4 族 → 扩展后 7 族（webauthn/totp/oauth2-bind 本轮） |
| **同一渲染分支** | `<SkeletonTable v-if="loading">` + `v-loading` 的页面 | 19 个 `SkeletonTable v-if` 页面，其中 15 个用 `useCrudTable` ⇒ 由 §3.1 一次性覆盖；其余 4 个手写取数（online 页用 `v-loading` 不重建、且有自有清理） |
| 同一渲染分支 | 自写 `function cancel()` 的页面 | 3 处：`dict/data.vue` / `role/index.vue` / `UserFormDialog.vue`。**逐点核实**：dict/data 与 UserFormDialog 的 cancel 本就不需要脏检查（前者是搜索框重置、后者由父组件 `:before-close` 统一管），只有 role 页漏了确认 ⇒ 只改这一处并写明为何其余不同 |
| **共享工具全部调用方** | `useCrudTable` 全部 58 个接入页 | `clearSelection` 新增导出；`getList` 行为变化（取数即清）对全部调用页生效 ⇒ 跑全量 vitest 验证（§6） |
| 共享工具全部调用方 | `assertionToDto` 全部调用方 | 2 处：`login.vue`（本轮透传 totp）、测试；已齐 |
| 共享工具全部调用方 | `is_pat_management_path` 全部调用方 | 1 处（permission 中间件内）；扩展后反向判据保护普通业务端点 |

---

## 6. 判定为误报（不修，落账）

| 条目 | 判定 | 理由 |
|---|---|---|
| `add_client` 并发撞唯一索引返回 500 | **误报** | `From<DbErr> for ServiceError` 已走 SeaORM 的 `sql_err()`（`SqlErr::UniqueConstraintViolation`）映射成 400 `error.common.duplicate`，不是 500。审计只看 `exists_by_client_id` 与 `insert_conn` 之间无锁，未查错误映射链 |
| `revoke_token` 不校验令牌归属导致"任意删除" | **P2 已修但降级** | 前置条件是"知道对方令牌明文"。仍按 RFC 7009 补齐（§2.9），但不是审计所称的任意攻击 |
| `RightPanel` 直接改 `props.activeData` 是 Vue 反模式 | **误报** | 该文件明文声明就地修改为既有设计（`BuildNodeData` 索引签名），撤销由 `useUnsaveChangesGuard` 在页面级承担。真问题只在 `formConf` 单例上（§3.5 已修） |
| `submitStepEdit` / `submitReplay` 函数内无 `if (flag) return` | **误报** | `el-button` 的 `loading` 同时置 `disabled`，同帧双击被控件层挡住，构造不出双投 |

**误报也是产出**：这四条若不回码核实就被当成缺陷"修掉"，其中两条会把正确设计拆掉
（审计建议的"补 catch"对 `confirmAction` 是错的——它已自吞错误）。

---

## 7. 变化面测试

| 面 | 命令 | 结果 |
|---|---|---|
| Rust 格式 | `cargo fmt --all -- --check` | 0 差异 |
| Rust lint | `cargo clippy --lib --all-targets -D warnings` | 0 告警 |
| 后端全量单测 | `cargo test -j 4 --workspace --lib` | **3182 passed / 0 failed / 1 ignored** |
| 权限中间件 | `cargo test --lib middleware::permission::tests` | 59 passed（含新增 3 条） |
| 超时档位 | `cargo test --lib middleware::request_timeout` | 12 passed（含新增 2 条） |
| SSO 全族 | `cargo test --lib sso` | 85 passed |
| WebAuthn | `cargo test --lib webauthn` | 22 passed |
| 认证服务 | `cargo test --lib service::auth_service::tests` | 44 passed（含新增 2 条） |
| WebHook | `cargo test --lib sys_web_hook` | 41 passed |
| 审计台账 | `cargo test --lib audit_ledger` | 3 passed |
| 租户判据 | `cargo test --lib common::tenant` | 26 passed |
| 初始化/迁移兜底 | `cargo test --lib initialize` | 93 passed |
| 备份契约 | `cargo test --lib b395_backup_encryption_wiring_is_complete` | 1 passed（判据已随枚举更新） |
| DB 错误分类 | `cargo test --lib common::db_error` | 3 passed |
| 前端类型 | `vue-tsc --noEmit` | 0 错误 |
| 前端格式 | `prettier --check`（变化文件） | 全部通过 |
| 前端 lint | `eslint`（变化文件） | 0 问题 |
| 前端单测 | `vitest run`（全量） | **3488 passed / 386 files**（103s；基线 3480/385，+1 文件 +8 例为本轮新增） |
| **变异验证（前端）** | `scripts/_b478_mutate_frontend.py` | **6/6 变异全部当场红并命中各自判据文案**；还原后复核复绿 |

按「每十轮一次全量」纪律：上一轮全量 b480，**本轮为变化面**；但后端 libtest 因改动面
跨 auth/sso/permission/settings/backup/repository 六个子系统，**实际按全量跑**（426s）。

---

## 8. 门禁

| 门禁 | 结果 |
|---|---|
| dangling 审计 | 归档 18 枚（首批 16 + 提交产生 2）+ dispositions → ✅ 无新增不可达 |
| 文档类 7 把（docgate/dupdoc/docdeltasynth/docdelta/metricsdoc/docnumsynth/docnum） | PASS 7 / FAIL 0 |
| `md_table_guard` | 487 文件表格列数一致 ✅ |
| `doc_heading_guard` | 无重号、无悬空引用 ✅ |
| `doc_num_guard` | 21 文件 / 30 点 / ENTRY_COUNT=18 / 限流档位 69 条，与代码一致 ✅ |
| `recovery_gap` | 阻断 0 项；文档级悬挂 45（已定性 45 / 未定性 0）✅ |
| `n_claim_check` | 412 份台账 / 未开工声明 1 处均未被证伪 ✅ |
| `link-audit --gate` | L1/L2 均 0 硬缺陷（tables 69 / routes 456 / apis 374 / pages 135）✅ |
| `ts_export_audit` | 声明 89 = 实出 89 = 库内 89，正文逐字相同 ✅ |
| `openapi_route_audit` | 文档声明与运行路由表一致（基线未扩大）✅ |
| `tenant-audit --full --gate` | PASS（基线 0 → 0，扫 619 文件 / 候选 8 条）✅ |
| `perm_key_audit` | 前端 175 键全部能查到当前有效发放点 ✅ |
| `sensitive_route_audit --strict` | 454 路由 / 敏感面 71 / 已登记档位 69，全部自有档位 ✅ |
| `view_reachability` | 151 视图全部可达 / 孤儿 0 / 断链 0 ✅ |
| `e2e_assertion_scan` / `e2e_skip_anchor_audit` | 0 处 / 26 条锚点全部活性 ✅ |
| `placeholder_flag_scan` | 601 文件 / 占位能力位 0 处 ✅ |
| `iflet_ok_scan` / `rust_hygiene_scan` | Err 静默折叠 0 站点 / 面 601 文件 ✅ |
| `eol_discipline` | 三仓行尾全部等于 `.gitattributes` 声明 ✅ |
| `vue-tsc` | PASS（38.8s）✅ |

### 8.1 门禁自身暴露的三处问题（本轮当场修复）

跑全量门禁（132 把）时出现 3 个 FAIL，全部是**判据自身/脚本自身**的问题，
不是本轮业务改动的缺陷：

| 门禁 | 症状 | 根因 | 修法 |
|---|---|---|---|
| `pcdsynth` / `pcdisc` | 报 `scripts/_b478_mutate_frontend.py: 只切了 stdout，stderr 仍是 GBK` | 新写的变异脚本只加了 `sys.stdout.reconfigure` | 补 `sys.stderr.reconfigure(encoding="utf-8", errors="replace")` |
| `consolesynth` | EXIT=1，堆栈指向 `safe-delete-shim` 的 `SAFE_DELETE_BULK_CONFIRM_REQUIRED` | 自检的 `finally { fs.rmSync(...) }` 被环境的删除拦截垫片抛异常 ⇒ 整条自检 EXIT=1，而**判据本身一条没红**；同时清理不执行、`_tmpXXXXXX/` 留在仓库（正是本轮基线跑门禁留下未跟踪目录的根因） | 抽出 `cleanupTmpDir(dir)`：清理失败只告警不抛，把"环境拦截"与"判据红"分开 |

> **这条很值得记**：`consolesynth` 的失败看起来像"豁免表有缺陷"，排查方向会被带偏。
> 判据脚本里**夹具清理**与**判据判定**必须分开——前者失败说明环境限制，后者失败
> 才说明数据有缺陷。混淆两者会让门禁的可信度被环境噪声稀释。
> 同理 `pcdsynth` 的文案本身就说清了危害：只切一条流时，另一条流的告警在父进程侧
> 变成**空串**——比完全没有告警更危险（看起来"没有那句话"，实际是读不出来）。

其余 `EXIT=2`（9 项）均为 **UNRUN**：`docdelta`（提交前判据，提交后无未提交差异即按设计 UNRUN）
/ `actsynth`/`actgate`/`perfthrottle`/`backendlog`/`operlog`/`operlogprobe`/`endpcov`/`clickfail`
（需起服务或指定时间窗的后台套件，属环境属性）。

**最终全量复跑（`_b478_gates_v2.log`，提交后，1371s）**：

| | PASS | FAIL | UNRUN |
|---|---|---|---|
| 基线（改动前） | 120 | **3**（vitest / dangaudit / consolesynth） | 9 |
| 最终（全部修复后） | **123** | **0** | 9 |

UNRUN 清单与基线**逐项一致**（同一批后台套件），基线的 3 个 FAIL **全部转为 PASS**
⇒ PASS 净增 3，正是那 3 项。

整体退出码 **`EXIT=1`** —— 这是脚本设计行为（`EXIT_FAIL if (fails or unrun) else EXIT_PASS`），
即"有 UNRUN 就不冒充干净"。**不能把 EXIT=1 读成"有缺陷"**：本轮的 FAIL 计数是 0。

> **一条流程教训（本轮踩到）**：我先后生成过 3 份门禁日志，前两份都不可用作结论——
> ① `_b478_gates_baseline.log` 是改动前快照；② `_b478_gates_final.log` 是"修复中途"的
> 快照（3 个 FAIL 还没修）；③ `_b478_gates_verify.log` 因 `| tail -50` 管道在缓冲期被
> 轮询命令的 SIGTERM 连带打断，**日志在 101 把处截断且没有汇总行**，而 shell 报的
> `exit 0` 是管道末端的假象。**判"门禁全绿"的唯一依据是日志里的汇总行**
> （`PASS N / FAIL M / UNRUN K`），不是命令退出码、也不是日志末尾那几行。

---

## 9. 真机验证（本轮新增环节）

`cargo test` **不产生主二进制**（记忆里的既有纪律），故先 `cargo build --bin stepby-axum`
（50.6s），再启动本地后端（`sqlite://./data/stepby.db` + `cache.mode=local`，Redis 由
`docker start stepby-redis` 提供——它是集成测试的硬前置）。

| 验证项 | 结果 | 说明 |
|---|---|---|
| `/health` | 200，db UP / redis UP | 服务就绪 |
| `HEAD /getInfo` | **200**（改前 403） | §2.16 HEAD 归一 |
| `GET /getInfo` | 200 | 对照 |
| `GET /prod-api/getInfo` / `/dev-api/getInfo` | 200 / 200 | §2.1 前缀归一 |
| `GET /prod-api/system/backup/list` | 200 | 长任务档路由 + 前缀 |
| `GET /prod-api/system/uploadConfig` | 200 | §2.4a 平台专属 |
| `GET /system/webhook/event/list` | 200 | §2.4b 事件目录 |
| `GET /sso/jwks` / `/.well-known/openid-configuration` | 200 / 200 | §2.8 协议面（公开端点不受租户谓词影响） |
| 12 条核心列表链路（user/role/menu/dept/dict/config/online/notice/tenant/backup/ipLocation/oauth-client） | 全部 200 | 无回归 |
| **锁屏解锁连续错误 6 次** | 第 1–4 次 **401**、第 5–6 次 **429** | §2.13 修复生效（改前恒 401、可无限猜） |
| 共享配额取证 | `sys_shared_kv` 的 `login_fail:admin` = **5**，且**登录接口读到它并返回 429** | 证明解锁与登录共用同一把锁/配额（正是 §2.13 的设计目标）；清理后登录恢复 200 |

> **一处刻意的设计确认**：解锁失败写的是 `login_fail:` 族（不是新键），所以它会**消耗
> 登录的 5 次配额**——这正是"两处共享配额、不能靠换端点拿双倍尝试次数"的目标。
> 真机上先解锁失败 5 次再登录会被 429 挡住，是本轮**预期行为**而非缺陷。

---

## 10. 结论

- 后端 17 项（5 P1 + 12 P2，含 1 项判据自纠与 1 项四副本收敛）+ 前端 8 项（3 P1 + 5 P2）
  全部当轮闭环，**无挂账、无 TODO/占位/mock**。
- 三条 P1 属同一族**「闸门装错层 / 装漏一处」**：超时档位少了前缀归一、PAT 禁止面少三类
  路径、passkey 登录少了第二因素。共同形态是"同一件事在两个入口/两层有两套严格度"。
- 两处审计结论在回码后判为误报（§6），两处判定需要**降级而非照修**——这是本轮
  `file:line` 取证纪律的实际价值。
- 六条前端变异全部当场红，证明新判据可证伪（不是"写了条看起来对的 assert"）。
