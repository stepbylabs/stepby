# 可开启/关闭功能总目录（2026-10-05）

> 按**开关功能**视角的全量盘点（与按文件视角的 `mode-matrix-2026-10-05.md` 互补）。每个开关核查：三模式默认状态 + 联动七项（①服务端守卫 ②菜单剪除 ③布场下发 ④前端消费 ⑤缓存失效 ⑥模板注释一致 ⑦测试覆盖）。数据源：governance 注册表（9 能力位 + 15 参数项）、settings.rs 25 配置段、sys_config 运行时键。

## 一、总览统计

| 类别 | 数量 | 联动完整度 |
|---|---|---|
| 进程级配置开关（config.toml） | 26 项（批八十五 +2：`[cache].gc_interval_secs` 真实 GC 循环、`[security].config_enc_key_previous` 轮换旧密钥注入通道；（批次十九 +1 `[sys_log].retention_mode`；批七十二 +1 `[health].external_probes`；批七十三 +1 `[sys_log].retention_catchup_on_start`；**批八十四 +1 `[scim].enabled`**） | 守卫/模板一致性极好；⑦测试覆盖为主要缺口（已补 2 项关键两态）；**批八十四起一致性由 `scripts/config_parity_scan.py --gate` 每轮对账（结构体 ↔ 模板双向三条腿），不再靠人工核对** |
| 能力位（[features]，三层收敛） | 9 项 | 八项**完整**（七项闭环）；`report.designer` **亦已接线**（守卫 `ensure_designer_write` 定义在 `report_dataset_service.rs:213`，被报表数据集 5 处 + 流程定义 4 处写路径调用，关闭态集成用例见 `integration_tests/flow_definition.rs`）。原记"M1 登记态（端点消费 M2 接入）"是批八十五核对出的**陈旧登记**——端点消费早已在生产码里，只是登记没跟上。**批八十九把两行都升到"读写同尺"**：写点实测报表 **6**（含 `get_dataset_sql:307`——原"5 处"漏计的就是它，它执行任意 SQL，按写面档才是同尺）+ 流程 4，读点实测报表 **5**（`report_dataset_service.rs:266/286/463/593/614`）+ 流程 **2**（`flow_definition_service.rs:171/199`），读写共用一把尺（判定在 `governance::designer_tier_allows_endpoint` / `designer_tier_hides_menu`，`common/features.rs:111/122/131` 三个入口只是消费，两视图单调性由 `test_designer_tiers_are_monotonic_across_both_views` 锁）；菜单剪除 `designer_menu_hidden` 与端点同源，`off` ⇒ **整面拒绝且整面剪**（原"读面恒放行"让能力位在读面形同虚设，见本批台账 §8） |
| sys_config 运行时键（Locked/Free） | 15 项 | 发现 1 项假功能死键（已修复）+ 1 项治理漂移（已修复）；原"2 项死键（登记）"已由批八十五 §12 N-1 升级为带接线点清单的收口方案（`sideTheme` 做真旋钮、`skinName` 与 `login.background` 走窄迁移退役） |

## 二、进程级配置开关（24 项）

| 开关（默认值） | 单机/服务器/多租户 | 生效点与语义 | 七项联动 | 评估 |
|---|---|---|---|---|
| `[tenant].management`（true） | 模式定义本身 | permission.rs:106 全前缀 403 + getRouters 剪除 + getInfo 布场 | 七项全闭环（基准样例） | 完整 |
| `[pat].enabled`（true） | 三模式正交 | auth.rs:177 关闭 ⇒ ybt_ 令牌一律 **401**；③show_pat ④profile 页签 | ⑦原缺关闭态测试 → **已补**（switch_states） | 已修复 |
| `[sso].enabled`（false） | 正交 | sso_handler:116/141 关闭 ⇒ **404**；enabled=true 时 issuer 强校验拒启动；③show_sso_grants ④profile 页签 | ⑦关闭态 404 未锁（登记）；次级：oauth client 管理端点无 enabled 守卫（预备态可预配置，与租户管理面同逻辑，合理保留） | 基本完整 |
| sso.introspection_enabled（false） | 正交 | sso_handler:517 关闭 ⇒ 404 | ⑦sso.rs:2133 锁定 ✓ | 完整 |
| sso.audit_authorize_get（false） | 正交 | authorize 审计写入分支 | ⑦无两态测试（纯审计，低风险） | 登记 |
| sso.proxy_logo_uri（false） | 正交 | sso_handler:600 关闭 ⇒ 404 | ⑦锁定 ✓ | 完整 |
| sso.userinfo_cache_ttl_secs（0） | 正交 | 0=不缓存，硬上限 300 | ⑦settings.rs:3445 ✓ | 完整 |
| sso.consent_ticket（off） | 正交 | required 档签发/校验 + Redis fail-closed | ③consent 页回传 ⑦两态 ✓ | 完整 |
| `[ai].enabled`（false） | 正交 | ai/handler.rs:32/72 关闭 ⇒ **403**；②菜单剪除（ai:chat 专判） | ⑦原缺 403 集成测试 → **已补**（switch_states） | 已修复 |
| `[flow].enabled`+cron+scan_lock（true/""/false 双开关 AND） | 正交 | scheduler:581 enabled=false 或 cron 空 ⇒ 任务不注册 | ⑦关闭态未锁（登记，低风险） | 基本完整 |
| `[acme].mode`（off） | 正交 | domain_service:308 off ⇒ 零出站；非法 url 启动 WARN | ⑦单测锁定 ✓ | 完整 |
| `[events].outbound`（off） | 正交 | event_outbox:67 off ⇒ 无目标返回；熔断记账 | ⑦单测锁定 ✓ | 完整 |
| `[resilience].outbound_breaker`（off） | 正交 | initialize:4746 注入全局；进程内状态重启清零 | ⑦单测锁定 ✓ | 完整 |
| `[risk_control].login_ua_filter`（off） | 正交 | auth_service:534 命中 ⇒ **403**+失败日志；三登录链路共用 | ⑦内核单测完备，链路集成未锁（登记轻） | 基本完整 |
| `[risk_control].login_geo_alert`（off） | 正交 | 仅告警不拦截 | 同上 | 基本完整 |
| `[upload_scan].mode`（off）+fail_closed（true） | 正交 | 三处上传闸门；Unavailable ⇒ 503/放行 | ⑦单测锁定 ✓ | 完整 |
| `[rate_limit].mode`（local） | 正交 | redis 档失败 fail-closed **503**；多副本未切 redis（`replicas>1` + local）⇒ 启动 **WARN**（b64 自检，M-8） | ⑦两态集成 ✓ + 四象限守卫单测 ✓（b64） | 完整（b64 补多实例自检） |
| `[cache].mode`（auto） | 正交（单机零依赖=auto+无redis⇒local） | initialize:382 启动裁决；显式 local+配 redis ⇒ WARN 忽略；显式 redis 无效 ⇒ 拒启动 | ⑦原零测试 → **已补**（resolve_mode 矩阵单测）；⑥**代码缺省 `auto` 而模板取 `local`，是全仓唯一登记在 `scripts/config-parity.allow.json` 里的值差异**（方向 `value-diff`，理由：`auto` 在 url 无效时已回落 `local`，模板写 `local` 只为让零配置起步一眼可读；改这行必须连带改豁免表，否则 `cfgparitygate` 报"未命中的豁免"） | 已修复 |
| `[scheduler].cluster_mode`（auto） | 正交 | 非法回落 auto+WARN；replicas>1+auto WARN；防重入锁不随开关关闭；**治理全部 5 个内置任务**（flow/mmdb/msg_retry/report_sub/chunk_cleanup） | ⑦三档运行时无集成（登记，多实例难测）；Drop 兜底两用例 ✓（批三十） | 完整（批三十补完三任务） |
| `[upload].backend`（local） | 正交 | initialize:549 按档构建存储后端 | s3 档由 `storage/s3.rs` 两条真实 HTTP 往返覆盖（`:969` 签名校验 + `:1100` live 探针，后者按 TCP 可达性自动跳过）；原记"零测试（需 MinIO，登记）"是 b85 核对出的陈旧登记 | 基本完整 |
| `[server].docs_enabled`（false） | 正交 | router:234 false ⇒ Swagger 路由不注册（404） | ⑦两态未锁（登记轻） | 基本完整 |
| `[server].http_status_convention`（legacy） | 正交 | initialize:4731 启动注入（首响应前） | ⑦五单测 ✓ | 完整 |
| 顶层 `permission_deny_by_default`（true） | 三模式恒 true | permission.rs:127 未登记 ⇒ 403+审计 | ⑦**全项目最完备样例**（模板位置锁+值锁+回归） | 完整 |
| `[log].sql_logging`（false） | 正交 | db/pool.rs:67 sqlx_logging（原引用 `:52` 已漂，b85 核对） | ⑦无测试（登记轻） | 基本完整 |
| `[cache].gc_interval_secs`（600） | 正交（**启动只读**） | `shared_store::gc::resolve_gc_interval` ⇒ `main.rs` 仅 local 档 `spawn_shared_store_gc`（首轮立即执行） | `shared_store/gc.rs` 6 条（含 `const _: () = assert!` 编译期区间钳与"GC 谓词与读侧同向"文本锁）+ `integration_tests/shared_store_gc.rs` | 闭环（b85 收口"配了周期但无人消费"） |
| `[security].config_enc_key_previous`（空） | 正交（启动只读） | `initialize/mod.rs` 第 1.05 步 `set_runtime_previous_key` ⇒ `utils/crypto.rs` 隐式解密路径 | `runtime_injected_previous_key_is_consumed_by_the_implicit_path` + `previous_key_has_exactly_one_read_port`（唯一读取口文本锁） | 闭环（b85 收口"配置文件那一口永不生效"的假通道） |
| `[log].json_stdout`（false） | 正交 | logger.rs:31 仅 stdout；文件恒纯文本 | ⑥**原缺模板键+缺省漂移（true vs false）**→ **已修复**（模板补键+from_env_only 统一 false）；⑦登记轻 | 已修复 |
| `[sys_log].retention_mode`（delete）+ `retention_days`（90） | 正交（运维容量配置） | scheduler:245 cleanup_expired_logs 每日 03:00：delete 档删除前登记链锚点（批次十九链感知保留，防篡改 HMAC 链与物理清理互斥修复）；archive 档导出 JSONL 到出厂存储档（uploads/0/audit-archive/，512MB 单卷 fail-closed）+ 锚点关联对象；keep 档清理空转；非法取值回落 delete + WARN | ①锚点编排事务内先锚点后删除 ②无菜单面（手动 clean 复用既有 monitor:operlog:remove）③无布场（运维配置）⑤无缓存面 ⑥config.toml.example 已注兼容口径 ⑦黄金路径集成 it_opl_chain_anchor_retention（部分清理锚点续接/keep 空转）+ archive 档导出下载读回用例 | 完整（批次十九） |
| `[monitor].metrics_token`（空=匿名） | 正交 | health.rs:152 非空 ⇒ Bearer 401 | ⑦仅匿名态被测（登记轻） | 基本完整 |
| `[health].external_probes`（off） | 三模式一致（运维档位） | `handler/health_probes.rs::BASIC_PROBES` 分派；off ⇒ `/health` 响应体与改造前**逐字段等价**（`skip_serializing_if`），basic ⇒ 追加外部依赖 detail；超时 clamp 200..=10000ms + 轮次互斥 + 零副作用（SMTP 只 handshake / AI 只 `GET /models` / webhook 只数库不投递）；可选依赖未配置 ⇒ `SKIPPED` 中性，聚合仅 `DOWN > DEGRADED > UP` | ①无鉴权语义变化 ②无菜单面 ③无布场 ⑤无缓存面 ⑥config.toml.example 已注兼容口径 ⑦off 档契约锁 + basic 档形状与脱敏锁（integration_tests） | 完整（批七十二）；⚠️ detail 必须过 `sanitize_detail()`——`/health` 挂在 `router/public.rs` 是**免鉴权**端点 |
| `[sys_log].retention_catchup_on_start`（true） | 三模式一致（运维容量配置） | scheduler `catch_up_retention_if_stale`：标记 `retention:last_success_at` 缺失/不可解析/距今 ≥20h ⇒ 启动后补跑一轮保留期清理（错过 03:00 窗口的唯一补偿路径）；多副本共库经 `set_nx_ex` 抢占键收敛到单实例；整体走 `spawn_tracked`（600s 超时 + 结局留痕 + `bg:` 指标）；删除口径仍完全由 `retention_mode` 与各 `*_retention_days` 决定（`keep` 档下补跑空转跳过）⇒ 默认 true 不构成新增删除风险 | ①无 API 面（启动期自愈） ②无菜单 ③无布场 ⑤标记本身即 SharedStore 键（双档通用） ⑥config.toml.example 已注释归类（**启动只读**，改后需重启） ⑦纯函数矩阵单测（缺失/不可解析/20h 边界）+ 集成 `it_ret_cleanup_writes_last_success_marker` + ⑧基线钳制已在 `integration_tests/mod.rs` 登记为 false（防每个 TestContext 启动都跑一轮清理）；阈值不变式用**编译期 assert** 钳住（<24h、TTL>阈值） | 完整（批七十三） |
| `[webauthn]`（rp_id/origin 空=推导） | 正交 | 双守卫：能力位 off ⇒ 404；RP 未就绪 ⇒ 503 | ③双布场（登录页+个人中心）⑦全链路 ✓ | 完整 |
| `[scim].enabled`（false） | 正交（IdP 服务器对服务器供给） | 路由**常注册**（挂在 `router/public.rs`，免用户鉴权面），关闭态由 `handler/scim_handler.rs::check_access` 在**校验凭据之前**短路 ⇒ `404 + 空 JSON 体`（不暴露"这里有个供给面"，也不给"带对凭据就换一个响应"的探测 oracle）；开启时 `validate_secrets` **fail-closed**：`SCIM_BEARER_TOKEN` 缺失或 <32 字符 ⇒ 拒绝启动（而不是"开了但任何人都能调"）；凭据比对走 `token_hash` + `constant_time_eq`；凭据与租户归属只走 `SCIM_BEARER_TOKEN` / `SCIM_TENANT_ID` 环境变量，**模板里刻意不写生效行**（写进配置文件等于把凭据放进版本库） | ①无菜单面（S2S 通道）②无用户入口 ③无布场 ⑤凭据变更需重启（启动只读） ⑥`config.toml.example` 已补 `[scim]` 段与环境变量说明 ⑦`scripts/config_parity_scan.py` 的段级腿（C1 整段缺席即红，本轮实测模板原先一个 `[scim]` 都没有）+ `integration_tests::scim_*` 既有面；⑧b84 登记：`build_isolated_state_with` 先把整个 `[scim]` 钳回 `ScimConfig::default()`（关，防部署态 `SCIM_ENABLED` 污染测试结果），随后由既有测试基线统一开启（`scim.enabled = true` + 固定测试 Bearer，v5-D12 口径，`scim` / `scim_groups` 用例依赖它） | 完整（批八十四补模板段与对账） |

## 三、能力位（9 项，8 完整 + 1 M1 登记态）

| 能力位（默认 off） | 三模式 | 七项联动要点 | 评估 |
|---|---|---|---|
| `ai.copilot` | off/off/按需 | ①ai/handler:32-44 三层守卫 ②prune 专判 ai:chat ⑤unlocked=&[] ⑦收敛+单测 | 完整 |
| `auth.webauthn` | off/off/按需 | ①ensure_enabled 404 + RP 503 ③双布场同判据 ④登录页+个人中心 ⑦交叉锁 | 完整 |
| `backup.tenant_self_export` | off/off/按需 | ①handler:157 403 ②is_grantable 剪除 ⑤unlocked=export | 完整 |
| `backup.visibility`（off/view_only/full） | 分档 | ①platform_guard 分档放行+行级收窄 ⑤分档 unlocked ⑦部分解锁回归锁 | 完整 |
| `flow.designer`（off/view/full，批次十二；**批八十九读写同尺**） | 分档 | ①写面守卫 `ensure_designer_write`（add/edit/publish/remove 四写点；平台 tid=0 跳过；租户需 full，view 只读/off 拒）＋ **②读面守卫 `ensure_designer_read`（批八十九新增）**：`get_page` / `get_by_id` 两个读点与四个写点**同源于同一档尺**（读走 `designer_read_allowed`、写走 `designer_write_allowed`，两者都委托 `governance::designer_tier_allows_endpoint(mode, is_write)`，`features.rs:111/122`），`off` ⇒ **整面拒绝**，原先"只挡写、读恒放行"让能力位在读面形同虚设，且把 `getRouters` 的整面剪退化成"仅显示层隐藏"（《开关规范》③ 明确禁止）；⑤菜单剪除 `designer_menu_hidden` 与端点**同一把尺**（`off` 整面剪、`view` 只剪写按钮、面外 perms 一律不剪）⑦集成 test_flow_designer_tenant_gating（off 整面拒 + 平台放行 + publish/remove 全写面覆盖）＋ `features` 4 锁（既有 `test_designer_write_allowed_matrix` + 新增 `test_designer_read_allowed_matrix` / `test_designer_menu_hidden_matches_endpoint_tier` / `test_designer_prefix_table_is_live`）＋ `governance` 3 锁（读写面分形 / 最长前缀归属 / 两视图档位单调） | 完整 |
| `nav.l3`（off/view_only/full） | 分档 | ①resolve_scope 403 ②剪除+重组仅开启时 ⑤写面五重校验 | 完整 |
| `privacy.user_erasure`（off/precheck/full） | 分档 | ①任一不满足 404 ③show_user_erasure=tid==0&&is_on ④user 页按钮 ⑦专用集成 | 完整 |
| `role.field_perm` | off/off/按需 | ①开关链 403+裁剪恒空 ③show_field_perm 同源 ④role 页按钮 ⑦基线断言 | 完整 |
| `tenant.domain_self_service` | off/off/按需 | ①scope_from_features 403+跨租户 403 ②剪除菜单 3900 ⑦专用集成 | 完整 |
| `report.designer`（off/view/full，批次七注册；**批八十九读写同尺**） | 分档 | ①写面守卫 `ensure_designer_write`（dataset add/edit/remove + `get_dataset_sql` + dashboard save/remove 六写点；平台 tid=0 跳过；租户需 full，view 只读/off 拒）＋ **②读面守卫 `ensure_designer_read`（批八十九新增）**：数据集列表/详情、`preview_dataset`、大屏列表/详情共 5 个读点与 6 个写点**同源于同一档尺**（`designer_read_allowed` / `designer_write_allowed` 都委托 `governance::designer_tier_allows_endpoint`，`features.rs:111/122`），`off` ⇒ **整面拒绝**——原先"只挡写、读恒放行"让能力位在读面形同虚设，且把 `getRouters` 的整面剪退化成"仅显示层隐藏"（《开关规范》③ 明确禁止）；⑤菜单剪除与端点同尺（`designer_menu_hidden`，前缀表 `report:dataset:` / `report:dashboard:`）⑦集成 test_report_designer_tenant_gating（off 整面拒 + 平台放行 + 大屏写面覆盖，`flow_definition.rs:358` 起）＋ `features` 4 锁 + `governance` 3 锁（与 `flow.designer` 同行同批，两能力位共用一套） | 完整 |

**getRouters 覆盖小结**：有菜单 perms 的能力位（ai/backup*/nav.l3/domain）由 `prune_capability_gated_menus` 剪除；无自有菜单的（webauthn/user_erasure/field_perm）由 getInfo showXxx 覆盖——②+③ 组合无遗漏。

## 四、sys_config 运行时键（15+1 项）

| 键（默认值，覆盖策略） | 三模式 | 联动要点 | 评估 |
|---|---|---|---|
| `sys.account.captchaEnabled`（'true'，Locked） | 一致 | ①登录/注册 ③/captchaImage 下发 ④login/register v-if（后端空图不静默关闭防绕过）⑦多处集成 | 完整 |
| `sys.account.registerUser`（'false'，Locked） | 一致 | ①注册 403 ③register_enabled ④注册链接 v-if | 完整 |
| `sys.fieldPerm.enabled`（'false'，Locked） | 一致 | ①矩阵 403+裁剪恒空 ③show_field_perm 同源 ⑦基线 | 完整 |
| `sys.user.forceFirstLoginChangePwd`（'false'，Locked） | 一致 | ①getInfo mustChangePassword ④路由拦截 ⑦无专项——**原未登记 governance CONFIGS（治理漂移）→ 已补登记**；**批八十四补 ⑤服务端闸门**（此前只有前端弹框=可绕过的建议，违反开关规范③）：`sys.user.pwdChangeGate` 非 off 时，处于该状态的账号访问业务接口一律 403+i18n+审计 | 已修复（b84 补闸门） |
| `sys.user.pwdExpireDays`（'0'，Locked，**b84 新增**） | 一致 | ①`isPasswordExpired` 真实计算（原为写死的 `false`）②`/getInfo` 单点下发 ③闸门联动 ⑦`integration_tests/pwd_expiry.rs` 7 条 + `deep-e2e` M91。**命名踩坑登记**：原名 `passwordExpireDays` 命中 `sys_config` 脱敏启发式（键名含 password 即掩 `***`），平台管理员在参数面看不到自己设的值 ⇒ 改名 `pwdExpireDays`，并带**就地改名迁移**（`INSERT OR IGNORE` + 共用 config_id 会静默跳过新键） | 完整 |
| `sys.user.pwdChangeGate`（'off'，Locked，**b84 新增**） | 一致 | 档位按开放度单调 `deny_all < deny_write < off`；①服务端拒绝 ③`is_login_only_path` 白名单**复用不抄第二份** ⑦三条中间件纯函数判据 + 集成闭环（被拦→改密→重登→放行）。读档失败/非法值一律回落 off（不明确的姿态不得拦人）；口令姿态查库失败 fail-closed | 完整 |
| `sys.user.initPassword`（'123456'，Locked） | 一致 | ①导入与单建**两条路径都**置 `must_change_pwd='1'` 并记 `pwd_update_time`（b84 前该行的"单建路径不标记"已过时；b84 实测反向缺口在导入侧：注释声称同口径却没标记 ⇒ 强改对导入账号静默失效，已补） | 完整（b84 对齐） |
| `sys.login.blackIPList`（''，Locked） | 一致 | **原为零消费死键（登记+seed 但功能未实现）→ 已补真实消费**：登录链路最前段精确 IP 匹配，命中 403+失败日志（fail-open：键缺失/读取失败放行——密码/限流/锁定仍生效） | **已修复** |
| `sys.login.background`（**b86 退役**） | 一致 | 死键（demo seed 遗产，前后端零消费者）。**批八十六收口**：不再只是"退出注册表、数据留着"，而是窄迁移 `m20261022_000002` + 存量库兜底 `ensure_dead_config_keys_retired` 把行删掉，并由 `ensure_value_writable` 拒绝任何新建/改名到该键（写与删成对，兜底才不可能反复摧毁管理员意图） | **已收口（b86）** |
| `sys.index.skinName`（**b86 退役**） | 一致 | 同 `sys.login.background`。原 e2e 功能 72「租户覆盖 platform_default 键」以它为载体，b86 起载体改为下面这个真旋钮 | **已收口（b86）** |
| `sys.index.sideTheme`（Free，**b86 转真旋钮**） | 一致 | §5.23 只做了"移出注册表"那一半 ⇒ 参数页三行可见可编辑而零消费者（假入口）。b86 补齐另一半：重新登记为 `Coverage::Free` 首项 + `value_domain` 三值（theme-auto、theme-dark、theme-light），前端登录后按**租户层生效值**应用为侧边栏主题缺省（`utils/sideTheme.ts` 为前端唯一事实源，用户显式选过则尊重用户），缺省归一到改造前实际生效的 theme-auto。⑦判据：governance 4 把锁 + 集成 `test_config_retired_keys_and_value_domain` + `initialize` 存量/新库两路径 3 条 + e2e F45 真浏览器生效链 | **已收口（b86）** |
| `ip_location.*` 4 项（Locked） | 一致 | ①双开关判定+凭据 AES 加密 ④IP 库管理页 | 完整 |
| `sys.audit.alarm.*` 3 项（Locked） | 一致 | ①alarm-status 判定 ⑤审计大屏消费 | 完整 |

## 五、缺口处置

### 本批已修复（§5.23）
1. **sys.login.blackIPList 假功能死键 → 补真实消费**（登录链路最前段精确 IP 匹配，命中 403+失败日志；fail-open 与 RuoYi 语义一致；i18n 双语双键——对外模糊/日志可诊断）
2. **sys.user.forceFirstLoginChangePwd 补登记 governance CONFIGS**（治理漂移修复：Locked 平台锁定——租户不得自行开启强改）
3. **[log].json_stdout 模板补键 + from_env_only 缺省统一 false**（消除 ⑥ 模板缺失与缺省漂移双缺口）
4. **补 [pat].enabled 关闭态集成测试**（ybt_ 401 + JWT 不受影响 + 开启态对照三段）
5. **补 [ai].enabled 关闭态集成测试**（/ai/chat 403 + 业务码断言）
6. **补 [cache].resolve_mode 三档裁决矩阵单测**（原零覆盖）

### 二批追加修复（§5.24，登记待办消化）
7. **死键清理**：`sys.index.sideTheme/skinName`、`sys.login.background` 移出 governance CONFIGS（RuoYi 遗产，前后端零消费；历史 seed 行保留不删数据；governance 测试同步——skinName 按"未登记 fail-closed"断言）。**批八十六订正并收口**：这一条当时只做了"注册表那一半"，行留在库里 ⇒ 参数页可见可编辑而零生效，正是《开关规范》§5.15-5.17 的假入口；b86 把三个键拆开处理（sideTheme 转真旋钮、另两键窄迁移删除 + 存量库等价兜底 + 写入闸门），详见 `quality-batch-86-2026-10-22.md`
8. **initPassword 弱默认补救**：`add_user` 单建路径标记 `must_change_pwd='1'`（与导入路径同口径——管理员表单设置的初始密码应首登修改；开关关闭时仅软提示，开启则强改；租户管理员 '0' 为有意设计——随机密码一次性分发）
9. **补 [risk_control].login_ua_filter=block 登录链路集成**（工具 UA 403，真实登录链路锁定）
10. **补 [server].docs_enabled 两态**（内容判定：关闭态 openapi.json 无 OpenAPI 特征——SPA fallback 会让未知路径 200 index.html，404 断言不成立；对照组断言真文档）
11. **补 [monitor].metrics_token 配置态两态**（无凭据 401 / 正确 Bearer 200）

### 登记待办（余量，低风险/需外部条件）
1. ~~flow.enabled 关闭态"任务不注册"断言~~ **已补（§5.25）**：flow_scan_should_register 纯函数提取 + 双开关 AND 矩阵单测（集成断言受 tokio-cron-scheduler 内部状态限制不可行，纯函数锁定即足够）
2. scheduler cluster_mode 三档——**§5.31 端到端闭环**：档位判定纯函数单测已有（cluster.rs parse/auto 现状/显式覆盖三组）+ **redis 档 ClusterLock 端到端补齐**（integration_tests/cluster_lock.rs 五用例：两实例互斥+锁传递（leader 档核心）/TTL 过期防死锁/needed=false 短路（single/all 档）/**Drop 兜底释放**/**Drop 与显式 release 幂等并存**——后两者批三十补）；剩余仅"docker compose 双实例部署期验证"（部署形态人工验证项，非测试缺口）。**批三十补完**：`cluster_mode` 治理对象由 2 个任务（flow/mmdb）扩展至全部 5 个内置任务（+msg_retry/report_sub/chunk_cleanup，此前硬编码 `needed=true` 游离于开关之外）
3. upload.backend s3 档——**§5.26/§5.28/§5.29 三段演进闭环**：①工厂层单测（storage/mod.rs:141-167）；②**运行时 roundtrip 集成**（s3.rs `s3_backend_roundtrip_live`，五段链路真实跑通）；③**探活自动运行（§5.29）**：弃 `#[ignore]` 改 TCP 探活——本地 RustFS/MinIO 在跑则**常规 cargo test 自动覆盖**，未运行则显式 SKIP + WARN（拒绝静默）。配套：RustFS 常驻启动器 `scripts/start-rustfs.mjs`（幂等，node net 探活；机器重启后一键恢复）。二进制不入库（.gitignore /test-tools/）。
4. **多→单切换状态残留清理**——**§5.25 语义分析降级为无需清理**（停用键延续=正确语义；host 已短路；会话 TTL 自然过期），详见 mode-matrix 终审记录
5. 服务器模式列增强/AI 白名单/domain blocked/perms 过滤——**§5.25 终审：有意不做/无需修复**（mode-matrix 逐项理由）
6. **§5.26 e2e 回归子集**（前端改动面验证）：check-routers 90 路由全绿 + 功能 21（23/23）/48（9/9）/69/70/71 全 PASS——本会话前端改动（online 搜索框/oauth 归属列/user store 消费）真实链路无回归

### 三模式矩阵测试补全（§5.47-§5.49，2026-10-06）
7. **正交性实证（§5.48）**：`integration_tests/switch_modes.rs` 六用例——在**单机模式**（management=false）下重跑代表开关关闭态断言（PAT ybt_ 401/AI 主开关 403/注册 403/docs 无 OpenAPI/metrics token 两态/**能力位平台面 backup 200+租户语义对照 403**），实证本目录核心声明"租户域联动收敛、其余开关与模式正交"
8. **AI-01/02 交叉矩阵（§5.47）**：`ai_config.rs::test_ai_config_across_deployment_modes` 四场景——单机 aiConfig 200（平台专属不受 management 影响）/服务器平台 /ai/chat 非 403/多租户租户面 ai.copilot 有效档 OFF（fail-closed）/sys.ai.enabled=false 平台也 403
9. **AI-02 重放补全（§5.49）**：设计决策 2"SQL 可重放"前后端真实实现——POST /ai/replay（本人行校验+**历史 SQL 重新过 sql_guard**+受控执行+失败留痕行拒重放）+ 前端历史区重放按钮 + 三断言集成测试
10. **AI 历史管理视图（§5.49）**：C 菜单 4116（monitor/aiHistory/index）+ 平台跨租户 tenantFilter 筛选（服务端强制租户管理员本租户）
11. **单→多切换定性（无需专项测试）**：数据层无模式痕迹——sys_user.tenant_id 建号即定（management=false 下建号同样 tenant_id=0=平台），切换仅改变 API/菜单收敛面，存量数据零迁移；数据面行为已被建号测试覆盖（建号逻辑与 management 无关）

## 六、结论

- **能力位体系 8 项全部完整**——三层收敛 + 假入口消除（②③组合无遗漏）+ 测试锁定，是全项目开关治理的标杆
- **进程级开关守卫与模板一致性极好**（20 项中仅 json_stdout 一处漂移，已修）；主要缺口在 ⑦ 测试覆盖（本批补齐最关键 2 项 + cache 裁决，其余登记）
- **sys_config 层发现 1 项假功能死键（blackIPList）已补真实实现**——消除"管理员配置不生效"的安全承诺失信
- 三模式与开关的关系：**租户域开关随 management 联动收敛（§5.20/§5.21），其余开关与模式正交（单一职责）**——联动面清晰无过度耦合

## 批三十八新增：`[redis].cmd_timeout_secs`（默认 3）

| 键 | 默认 | 语义 | 治理 | 测试 | 文档 |
|---|---|---|---|---|---|
| `[redis].cmd_timeout_secs`（3） | 3 = R8-CONC-013 原常量（零行为变更） | Redis 命令级超时秒数——**fail-closed 语义不变**，仅放宽护栏窗口 | 启动期一次性注入全局 AtomicU64（6 模块 `cmd_timeout` 统一消费；无运行期写点）。**注入在档位 match 之前**——auth 闸门超时包装器在 local 档同样生效（批三十八实证：local 档超时源自 SQLite 负载尖峰，非 Redis）；`config.toml.example` 注明 Docker Desktop 端口代理/WSL2 停顿环境下可调 5 | 常量→配置化为纯等价改写，由 1345 lib tests 全量回归覆盖 | settings.rs 字段注释 + config.toml.example 注明调参场景 |

- **背景**：本机 Docker Desktop 端口代理在 e2e 负载尖峰下偶发 >3s 停顿（每轮全量窗口 2-16 条
  「Redis 黑名单/pwd_ver 查询超时 fail-closed 503」，00:54/01:33/05:28/05:53 四个窗口实证），
  非应用缺陷。本机部署档调 5；默认档维持 3（正常命令 10ms 量级）。

## 批八十四新增：配置面双向对账（`scripts/config_parity_scan.py`）与"顶层未知键"启动 WARN

开关规范⑥（"配置模板与注释同步"）此前只有散文约定，靠人工核对，于是两类缺口可以长期共存：
**代码有旋钮、模板没写**（能力不可发现）与**模板写了、结构体没有**（死键/段名拼错⇒整段静默按默认值运行）。
本批把它变成每轮机器对账，口径与三条腿写在 AGENTS 门禁表 ㉒，此处只记**运维可见的结论**：

| 事实 | 值（b84 实测） |
|---|---|
| 对账范围 | `stepby-axum/src/config/settings.rs`（30 个结构体 / 147 个代码侧键）↔ `config/config.toml.example`（130 个键 / 29 个段） |
| 值不可判定 | 64 条（取不出默认值表达式时**不判红也不冒充通过**，单独计数） |
| 登记的唯一值差异 | `cache.mode`：代码缺省 `auto`、模板取 `local`（有意起步值，见上表该行） |
| 载体 | `run-gates.py` 的 `cfgparity` / `cfgparitygate`；`ci.yml` 的 `doc-gates` |
| 本轮结论 | `✅ 配置面双向对账零漂移`（EXIT=0） |

运行侧新增（属"启动只读"，改后需重启）：`Settings` 顶层多一个 `unknown_keys` 收集器
（serde `flatten`），启动序第 2.0 步 `init_unknown_config_keys` 对**没有被任何已知字段消费的顶层条目**
打一条 WARN，只列键名不打值（值可能是误填进去的口令）。

- **它是诊断信息，不是配置项**：未知键一律忽略，行为与改造前逐字节等价（fail-safe）；
- **事实源是 serde 自己的字段集**，没有第二份"已知段名"清单可漂移；
- **已知边界**：只覆盖顶层条目，已知段里拼错的**子键**仍被 serde 静默忽略
  （要覆盖子键需给 30 个结构体各加 flatten 兜底，属另立批次的改造面；这一支由单测
  `unknown_config_keys_capture_typos_but_not_subkeys` 的 ③ 正面钉住"没覆盖"，改口径必先红）。

模板侧本轮补齐的存量缺口（都是"代码有旋钮、运维看不到"）：`[database].max_lifetime_secs` /
`acquire_timeout_secs`、`[jwt].audience`、`[log].file_path`、`[ip_location].xdb_path` /
`xdb_enabled` / `auto_update_cron`、`[sso].refresh_token_ttl_secs`、`[mail].from_name`、
新段 `[scim]`，以及头部的环境变量清单（密钥类一律只走环境变量、不进生效行）。
