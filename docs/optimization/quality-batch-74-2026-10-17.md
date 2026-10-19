# 批七十四 —— 反向锁批：把"只验正向"的门禁补成双向，收口归属、时钟、契约、脱敏四族真缺陷

> 日期：2026-10-17 起　范围：`stepby-axum`（守卫/归属注册表、时间口径、错误契约、脱敏、出站指标、限流档位）/ `stepby-vue`（URL 路径段编码、深链闸门第六七处、OAuth 回调解码、页签回落、样式死选择器）/ 测试面（确定态判据加固、SKIP 棘轮、工具自曝、每动作请求计数采集）/ 根仓 `scripts/`（敏感写端点反向审计）

---

## 一、立项分析（"所有项是否有更优方案"的逐条回答）

本批的判据来自一个反复出现的模式：**门禁只钉住一个方向**。b72/b73 建了敏感限流三锁、common 授权两把锁、
`PERM_ROUTE_TABLE ⊆ sys_menu.perms` 契约锁——它们都能证明"登记的都是对的"，却都不能证明
"该登记的东西都登记了"。于是三族缺陷从锁的背面漏出去，本批逐条补反向锁并收口：

| # | 缺陷 | 正向锁为什么看不见 | 反向判据（本批新增） |
|---|---|---|---|
| 1 | `monitor:alert:*` 在请求层被 `platform_only_guard` 整组封为平台专属（`src/router/monitor_alert_router.rs:52`），但该前缀**不在** `PLATFORM_ONLY_PERM_PREFIXES`（`src/common/tenant.rs:120-133`）⇒ `is_grantable_perm` 判"可授"，且菜单 4110 已发给 `common`（新租户默认管理员的模板源）⇒ 租户操作者看见"告警规则"菜单、点进去一律 403 | 现有锁只验"注册表里的前缀都存在于菜单/路由"，不验"路由组挂了守卫 ⇒ 前缀必须进注册表" | **归属单一事实源 + 双向形状锁**：凡挂 `platform_only_guard` 的路由组，其 `PERM_ROUTE_TABLE` 前缀 ⊆ `PLATFORM_ONLY_PERM_PREFIXES`；反向：注册表内前缀必须确有平台专属守卫或治理列依据 |
| 2 | 时间写入口径混用：`data_rule_service.rs:181` 用 `chrono::Local::now().naive_local()` 写 `create_time`，而系统口径是 `common::datetime::now_naive()`（UTC）⇒ dev 库实测 `sys_data_rule` **6 行时间戳在"未来"**（`db_state_audit` WARN 1）；同类 `initialize::{menu,schema,flow,tenant}.rs` 的种子 `now_expr` 亦用 Local ⇒ 种子行与运行行必然差一个时区（b73 的 seed_diff 已把 `sys_user.login_date` 的这层差异记成"informational"） | 没有锁要求"落库时间列只能由一个函数产生" | 写入口径收敛到 `now_naive()` + **静态形状锁**（DB 写入路径禁 `chrono::Local::now()`，白名单逐条带理由）+ 存量行窄修复 + `db_state_audit` 未来行归零 |
| 3 | 敏感写端点缺限流档（C.10 要求"新增敏感写端点必须登记一条"，但 `DELETE /system/user/{id}`、PAT 签发、`logininfor/unlock`、批量强退、`webHook/{id}/test`、`*/clean` 等十余条从未登记） | `SENSITIVE_LIMIT_TIERS` 三条锁全是正向（已登记的都对），没有一条能问"该登记的都登记了吗" | 新增 `scripts/sensitive_route_audit.py`：按 `SENSITIVE_WRITE_SUFFIXES` 语义枚举 router 注册表，输出**反向差集**（敏感写路由 ⊖ 已登记档位），差集非空即红 |
| 4 | 绝对路径泄露只修了一半：b73 修了 `/health` 的 `detail`，而 `upload_chunk_handler.rs:183/187` 把 `io::Error`（Display 含 `D:\...\uploads\chunks\…`）直插 `AppError::internal` ⇒ **进 API 响应体**。**⚠ 立案前提订正（轮 27）**：`io::Error` 的 Display 只有 OS 消息本身，**不含路径**（独立探针实测 + 全仓 101 处 format 型错误文案与路径关键词同行者 0）；真实残余是两处日志面 + 一个结构性缺口：折叠只活在 `sanitize_detail` 里，错误体出口没有这道保护 | 脱敏口径此前按"字段名"列举（password/token/PII），未覆盖"错误体里的底层错误 Display" | 源头改 `file_name()` + 边界锁"响应体错误文案不得含文件系统绝对路径"（与 `sanitize_detail` 同源正则）。**轮 27 落地见 §3.11**：折叠抽成 `common::redact` 单一事实源 + `AppError::into_response` 出口折叠 |
| 5 | 错误响应契约违规：`data_rule_handler.rs:47-51/63` 手搓 `{"code":200,"msg":"ok"}` 绕开 `AjaxResult` 与 i18n；`sso_handler.rs:622` 裸 `INTERNAL_SERVER_ERROR.into_response()`（无 body）、`:626` 裸 404 | 没有锁约束 handler 的返回类型形态 | 统一走 `AjaxResult`/`AppError` + 静态守卫（handler 不得返回裸 `Json<serde_json::Value>` 且不得含字面 `"code":200`）。**轮 27 落地见 §3.11**：锁另抓出一处未立案同类（`upload_chunk_handler::chunk_abort`），sso `client_logo` 六处裸状态 HTTP 码逐处不变 |
| 6 | 存储档位显示与真实档分裂（C.7 点名的"显示 8、实际 4"同型）：`upload_config_service.rs:191` 回显 `startup_backend_mode`，而写路径与 `/health` 探针用 `effective_backend_mode()`（`:292`） | 无锁要求"回显字段与生效字段同源" | 回显改 `effective_backend_mode()` + 单测锁 `persist_backend_mode("s3")` 后 `masked().backend_mode == "s3"`。**轮 27 落地见 §3.11**，含变异证伪（退回出厂快照该支当场红） |
| 7 | 出站组件零指标（B.4）：`acme_service`、`event_outbox_service`、`upload_scan`、`ip_location_service`、`sso_handler` 的 token/userinfo 外呼、`ai/config_service` 测试连接六处 `reqwest::Client` 构造点全无 `record_outbound`/`OutboundGuard` | b72 的指标靠人自觉加，没有"构造点 ⇒ 必被 guard 覆盖"的锁 | 补 `OutboundGuard`（RAII，5 条失败出口不漏）+ 形状锁"每个 `reqwest::Client` 构造点所在函数必须含 guard" |
| 8 | 假跳板与零调用者死面（用户明令禁止"假功能"）：`sys_web_hook_service.rs:656` `http_client_override` 注释称"单元测试注入跳板"但**全仓从不读**（仅 `:673/:1500` 赋 `None`）；六处零调用者 `pub` 函数；`sys_user_pref_service.rs:208 can_receive`/`:223 filter_receivable` 与在用的 `:276 allows_delivery` 同判据两份实现；三处 `_type_assert` 自称"router 挂载类型自检"实际与 router 无耦合 | 无 `dead_code` 棘轮 | 按"验证后删除"纪律逐条核锚点删除或接线（投递/偏好判定唯一入口锁），`#[allow(dead_code)]` 计数登记棘轮只许降 |
| 9 | 前端 URL 路径段裸拼：9 处把**自由字符串**直接拼进请求路径（`api/monitor/cache.ts:39/47/55/63`、`logininfor.ts:24`、`config.ts:28`、`dict/data.ts:24`、`gen.ts:122/137`）⇒ 键名含 `#` 时后半段被当片段丢弃，`clearCacheKey` 会静默删除**另一个**键（破坏性操作打错目标） | 无编码守卫；b71/b73 只治理了"数字参数"与"Content-Type"两族 | 字符串路径段统一 `encodeURIComponent`（数字 ID 型不改，避免制造噪声）+ 后端解码往返单测 + e2e 双侧判据（含 `#`/空格键名与对照组） |
| 10 | 深链闸门第六七处 + 守卫别名盲区：`views/monitor/job/log.vue:346`、`views/tool/gen/editTable.vue:259` 仍是裸 `Number(route.params.x)`；`utils/routeParamNumber.guard.test.ts:44` 只匹配**同行** `Number(` 紧跟 `route.` ⇒ 先赋给局部变量即洗白 | 形状锁的判据口径太窄（同 b73 §3.19 扫描器那类"工具自身缺陷"） | 两处接线 `toPositiveInt` + 守卫改判"route.params/query 取值域内的数值化必须经闸门（含别名）"，并以这两文件做合成违规控制组必须转红 |
| 11 | OAuth 回调二次解码：`views/oauthlogin.vue:51` 对 vue-router 已解码的 `query.handoff` 再 `decodeURIComponent`（双解码改值），畸形 `%E4%BF` 抛 `URIError` ⇒ `land()`  reject、页面永停 spinner 无反馈 | 无"URL 入参只许解码一次"的判据 | 去二次解码 + `try/catch` 落确定态（可见提示 + 回登录入口）+ e2e 深链断言 |
| 12 | 能力位关闭时深链页签空白：`views/system/user/profile/index.vue:148-153` 只对 `passkeys` 回落，`ssoGrants`/`pat` 同受 `v-if` 剪除 ⇒ `/system/user/profile/pat` 命中不存在的 pane = 空面板 | 剪枝与页签回落两处各写各的（判据散落必然漂移） | 按"当前可见页签集合"判定回落 `userinfo`（集合单一来源）+ 关闭态集成/e2e 断言 |
| 13 | 样式死选择器：Element Plus 2.14 **从不输出 `.el-submenu`**（实测 `node_modules/element-plus` 仅有 `.el-sub-menu__title`）⇒ 6 条选择器恒不命中（菜单收起态箭头隐藏从未生效）：`layout/components/TopNav/index.vue:211/229`、`TopBar/index.vue:66/90/97`、`assets/styles/element-ui.scss:98`；另 `views/tool/build/index.vue:412` 为无作用域全局 `.container` 且无豁免注释 | 无"EP 类名必须真实存在于所用版本"的核查 | 按 `node_modules` 实测类名改写 + 样式规范三档复核 + 豁免注释补齐 |
| 14 | `useMobileFilter` 漏接线 4 页（37 页有 `showSearch`，33 页接线）：`monitor/logininfor/MyLoginPanel.vue`、`system/dict/index.vue`、`system/post/index.vue`、`system/report/sub/index.vue` | 无"声明即接线"对账 | 4 页接线 + 数量对账锁（`showSearch` 页数 === 接线条数，或差集必须逐条带理由） |
| 15 | LIKE 过滤参数与查询串无上限（`SECURITY.md` 在办 0-1/4-5）：`UserQueryDto` 无长度/字符集约束，`DefaultBodyLimit` 只管 body | 属"登记了但没做"的在办项 | 入参上限（fail-closed 400 + i18n）+ 查询串长度上限 + 超长/正常两侧断言 |
| 16 | 通知群发把整行 `sys_user`（含 `password` argon2 摘要）读进内存：`sys_notice_service.rs:495-505` 无投影 `find()` 后只取 `(user_id, email)` | 无"取数必须投影"的形状锁 | 改列投影 + 形状锁"禁未投影的用户表全量加载"。**轮 27 落地见 §3.11**：立案只写 1 处，新锁一跑抓到 **10 处**（notice / `sys_pat` / global_search / dashboard / scim 列表 / scim 成员 ×4 / 审批人解析），已全部收口 ⇒ 本条不留"推迟项" |
| 17 | 测试面深度债：断言棘轮虽归零，`assertPageLoaded` 的五个条件里 `contentRoot`（含 SPA 外壳 `.app-container` 与 `.el-empty`）与 `text`（`body.innerText`，布局外壳恒有文字）近乎恒真 ⇒ 空壳页与正常页不可区分；`deep-e2e` 168 处 `recordSkip` 无棘轮（M32 的 `catch ⇒ recordSkip('探针/导航自身异常')` 会把 harness 永久坏洗成绿色）；`main.mjs` 2 处 `recordSkip` 缺省 `passed` 实参恒 true；`unhandledPromise.guard` 只扫同行 `.then(` | 扫描器判的是"字面 true"，判不出"条件本身恒真" | 判据作用域限 `.app-main` 子树 + 要求页面专属容器（变异证伪：把某 view 模板换成注释必须转红）；SKIP 按模块登记基线只许降，`catch` 路径单计 `HARNESS_ERR` 超基线即红；两处缺省实参补齐；守卫改按语句边界扫多行链 |
| 18 | 每动作请求数上界通道缺失（b73 §5.3-4 移交）：现有 11 路捕获无一监"同一页面动作发出几次同类请求" | — | 本批**只采集不判红**：`capture-kit` 按 `(tag, 归一化端点, 方法)` 计数并落盘分布，阈值由实测数据定后再升级为硬判据（避免用新噪声通道污染 ❌0 基线） |
| 19 | **租户审计器基线失效**（本轮新发现，最严重的一条）：`node scripts/tenant-audit.mjs --full --gate` 实测 **FAIL 新增 30 项**，而 b72/b73 台账写的是"PASS（基线键 0 → 0）"。根因四条并列：① 基线 `tenant-audit.json` 停在 2026-09-28，其后各批按**增量**口径跑（扫描文件 0 ⇒ R1/R2/R9 天然 0 候选）；② R4 的两处输入路径腐化（迁移挪到 `migration/src/migrations/`、`ensure_multitenant_module` 拆到 `initialize/tenant.rs`）⇒ 双源一致性**数周从未真跑**，只产一条固定 high 被基线当噪声；③ R3 把权限键字面量当 Redis 前缀（`report:dataset:list` ⇒ `report:` 无 tid=18）；④ R9 的模块引用判定不带命名空间（`use crate::entity::sys_oauth_user` 让整文件都成了 repository 方法的"调用方"，9 条里 8 条误配） | "PASS"这句话本身没错，错在**它测的是"扫描器这轮看见了什么"，不是"代码处于什么状态"**——增量模式让门禁绿灯与检测力脱钩 | 见 §3.8：`--gate` 必须与 `--full` 同用 + 基线必须带 `full: true` + 增量跑不得覆盖权威产物 + 基线快照在落盘前读 + R4 输入缺失改**硬失败** + R3/R9 判据收紧并 `--selftest` 双向锁死 + 19 条 R1 逐条定性（1 真缺陷修代码 / 15 按类登记 / 3 类 E 注入式过滤） |
| 20 | KDF 参数从未显式声明：`src/utils/password.rs:181` 用 `Argon2::default()`，`sys_oper_log.cost_time` 实测 `/unlockscreen` 成功与失败一律 **3482–4282ms**（`code=400` 参数短路仅 2ms），跑批高负载下浏览器探针观测到单请求 **15.0s** 才回落（b73 §3.27 取证） | 没有锁要求"安全强度参数必须是本仓显式常量"，也没有把凭据校验成本纳入可观测面 ⇒ crate 升级改默认值即**静默改变强度与延迟**；而"每次口令校验 = 数秒 CPU"是自伤面（限流只限速率，不限单次成本），也是 e2e 里一切"固定 sleep 撞认证窗口"假失败的根源 | 参数显式化（`Algorithm::Argon2id` + `Version::V0x13` + `m/t/p` 常量，且单测对账"显式常量 === `Argon2::default()` 语义"以保证默认值 = 现状逐字等价）+ 校验耗时入指标（`benches/hot_paths.rs` 增一组 `password_verify` 作延迟基线）+ `deploy/README` 记《强度 × 延迟 × 容量》取舍表与硬件标定方法 |

## 二、执行口径（对应用户要求逐条）

1. 深入分析：三路只读审计（后端基线/前端与测试面/文档未结项）+ 自有取证，逐条回源码复核后才立案（本表每条都带 `文件:行号`，其中 9 项已实测复现）。
2. 每项执行后一并修复有影响的地方：见各小节"同族复核"。
3. 保证链路跑通：批内每完成一组改动跑对应静态门禁，收尾跑两套件全量 + a11y + ux-compat。
4. 真实实现，零占位/TODO/假功能/mock：本批反而**删除**一处假跳板（§一.8）。
5. 并行 + 长任务前台阻塞：e2e 分段后台起、前台等通知并读整份日志；审计与实现并行。
6. 完成后核查落地 + 更新脚本与文档。
7. 预先存在的问题一并修复：§一.17/§一.13 均为存量。
8. 悬挂提交分析、9. 修错误与警告后 git：见 §八/§九。

## 三、执行明细

### 3.0 取证方法（本批立案门槛）

三路只读审计（后端硬基线 / 前端与测试面 / 文档未结项）共提出 47 条候选，**逐条回源码复核后才进本表**：
每条都必须在源码里定位到 `文件:行号` 并确认判据成立；复核不通过的（如"审计说 `/monitor/log` 组把
`monitor:logininfor:` 也封了"——脚本按字符串前缀匹配把 `/monitor/logininfor/*` 误归进 `/monitor/log`
组）当场剔除，不写进台账。这条纪律与 b73 §3.19"扫描器自身判据必须自检"同源：**审计工具的错误
若不经复核直接落地，会把工具 bug 变成产品缺陷记录**。

### 3.1 B3 平台专属归属单一事实源（假入口根除）

**取证链（全部实测，非推断）**：

1. `src/router/monitor_alert_router.rs:52` 给整组 `/monitor/alert/*` 挂 `route_layer(platform_only_guard)`
   ⇒ 租户操作者（`tid != 0`）访问一律 403 `error.tenant.platform_only`（守卫语义见
   `src/middleware/platform_guard.rs:8-14`，fail-closed：Claims 缺失同样 403）；
2. `PLATFORM_ONLY_PERM_PREFIXES`（`src/common/tenant.rs:120-133`）**12 条里没有 `monitor:alert:`**
   ⇒ `is_grantable_perm` 判该族 perms"可授予"（判定顺序见 `src/common/features.rs:311-322`：
   解锁清单 → 平台专属 → tier2）；
3. `migration/src/migrations/m20261003_000003_alert_rule.rs:131` 明文
   `ALERT_MENU_ROLE_GRANTS: &[(i64, i64)] = &[(2, 4110)]` ⇒ 告警页面菜单发给 `common`，
   而 `common` 是"新建租户默认管理员角色"的**菜单模板复制源**（`initialize/tenant.rs` Phase 3.5h）；
4. `getRouters` 出口剪枝函数 `prune_capability_gated_menus`（`src/service/auth_service.rs:2102`）
   与授权门禁**同源**用 `is_grantable_perm_with_features` ⇒ 注册表一加，展示层与授权层同时收敛（无需第二处改动）。

⇒ 结论：租户操作者**看得见**"告警规则"菜单（种子已发、注册表未标平台专属 ⇒ 不被剪除），
点进去 `GET /monitor/alert/list` **必然 403**。这正是 AGENTS 落地准则 2 点名的
"菜单可见但请求 403"假入口，且它同时绕开了三层开关收敛（授权层放行、请求层拒绝）。

**更优方案（为什么不新造工具、也不写窄撤销迁移）**：

深挖两条既有收敛路径后，本项的**最小正确改动是一行注册表**——原判"补窄撤销迁移 + 收回种子授权"
的设想被实测推翻，写下以免后续批次重复劳动：

1. `src/service/sys_tenant_service.rs:208-245` `tenant_role_menu_ids()`：新建租户管理员角色的
   菜单 = `common` 菜单 **∩ 可授予判定**（注释原文："剔除不可授予菜单（平台专属前缀 ∪ tier2 未接过滤表）
   —— 租户侧不出现假入口"）。⇒ 注册表一登记，**新租户不再继承 4110**，种子侧的
   `ALERT_MENU_ROLE_GRANTS = [(2, 4110)]` 反而是**合法的**（`common` 是平台侧普通角色，`tid=0` 可访问告警面，
   它同时充当模板源，靠复制期过滤而非"模板里不放"来收敛）。
2. `src/initialize/tenant.rs:845-878` `ensure_tenant_role_menu_governance()`：启动期按
   `PLATFORM_ONLY_PERM_PREFIXES`（perms 粒度、能力位感知）从**非平台租户角色**收回平台专属菜单，
   幂等。⇒ **存量租户角色**已有的 4110 行在下一次启动自动收回，无需一次性迁移。
3. `src/service/auth_service.rs:2102` `prune_capability_gated_menus()`：`getRouters` 出口与授权门禁同源。
   ⇒ 展示层同时收敛。
4. `src/common/features.rs:311-322` `is_grantable_perm_with_features()`：⇒ 授权层（角色管理勾选菜单）
   从今往后拒绝该族 perms。

四层共用**同一个**注册表常量 ⇒ 不存在"改了守卫忘了剪菜单"的第二处判据。

锁的载体也复用既有 CI，不新建第三处工具：

- `cargo test --workspace`（`.github/workflows/ci.yml:94`）：Rust 侧反向锁可直接引用
  `PLATFORM_ONLY_PERM_PREFIXES` **常量本身**，按 `router_registry()` 文本找出挂了
  `platform_only_guard` 的 router 与其路由模板，再经 `PERM_ROUTE_TABLE` 反查 perms 前缀；
  形态与既有 `every_sensitive_pattern_is_a_registered_route_template`
  （`src/initialize/rate_limit.rs:239`）同构，属"照抄已验证范式"。
- `node scripts/tenant-audit.mjs --full --gate`（`ci.yml:330`，基线差集门禁）：它已在解析
  `TENANT_FILTER_MATRIX`（`:798-858`）并生成 `tenant-filter-matrix.generated.md`，把
  "每个 perms 前缀必须归类（矩阵 / 平台专属 / 带理由豁免）"作为**新规则**加入，
  天然获得 CI 承载与理由表（`scripts/tenant-audit-allow.json`）。
- 分诊期写过的 `scripts/sensitive_route_audit.py`：**原计划"不入库"，轮 24 改为暂时入库并**
  **显式登记冲突**（推翻原计划的理由）**。原判据"其判据最终落 Rust 锁，两份必然漂移"是对的，
  但当时 Rust 反向锁**还不存在** ⇒ 该脚本是 40 条缺口唯一的承载者；此时删除等于
  "把已抓到的真缺陷证据销毁"，比"暂时两份"更糟（同 AGENTS「写了没接线＝没写」的反向应用：
  抓到了却没载体＝没抓到）。
  **B4 收口要求（明确到可验收）**：`SENSITIVE_LIMIT_TIERS` 的反向锁落进 Rust 单测后，
  必须把本脚本改为**只读 `SENSITIVE_LIMIT_TIERS` 源码做展示/分桶报表**（判据零重复），
  或直接删除——**不得**以"先留着以后再说"结束本批。判据归属写在这里，由 §九 Git 收尾核对。

**逐条定性（前缀归类结论，含反向缺陷）**：

| perms 前缀 | 现状 | 实测依据 | 定性 |
|---|---|---|---|
| `monitor:alert:` | 既不在矩阵也不在平台专属，但请求层已封 | 见上方取证链 1-4 | **平台专属**（指标面为 cpu/mem/disk/全局登录失败，非租户维度；下放需先做租户级指标采集，另立项） |
| `system:dataRule:` | 未登记矩阵 | `sys_data_rule` 带 `tenant_id`，`data_rule_service.rs:134-141/209/260` 均按 `operator_tid` 收窄 | **矩阵 Covered**（补登记，判据不变、只补事实源） |
| `system:audit-change:` | 未登记矩阵 | `sys_audit_change.tenant_id`（`src/entity/sys_audit_change.rs:35-36`）+ `sys_audit_change_service.rs:320/373` 收 `tenant_scope` 形参 | **矩阵 Covered** |
| `system:oauth:client:` | 未登记矩阵；实体注释写"tenant_id 前向兼容预留，本轮不参与查询过滤"（`src/entity/sys_oauth_client.rs:10`） | **该注释已过期**：`sso_service.rs:2050-2060` 实际传 `tenant_scope(operator_tid)`（v5-N2 Phase 2） | **矩阵 Covered + 订正过期注释**（文档低估了实现，同样属缺陷：会让人以为必须保持平台全量） |
| `system:webhook:event:` | 未登记 | `sys_webhook_event` 无 `tenant_id` 列（开放事件目录，平台级共享字典） | **带理由豁免**（无租户维度可过滤；写面另受 `COMMON_ROLE_WRITE_EXCEPTIONS` 约束） |

**顺带发现（原设想被实测推翻，且推出了更根本的一处缺陷）**

原判"'common_role_grant_where() 不看平台专属归属'⇒ 把平台专属判定塞进同一策略函数"**不成立**，
已回源码逐条否掉：

- `common_role_may_grant` 的注释写明"平台专属 perms 的剔除由 `ensure_tenant_role_menu_governance`
  （能力位感知）负责，本谓词只管读/写维度——两者正交，**不得**在此混入前缀判断"；
- 该治理 ① 的 DELETE 条件实测为
  `… AND (role_id = 2 OR role_id IN (SELECT role_id FROM sys_role WHERE tenant_id <> 0))`
  ——**本就包含 role 2**（`initialize/tenant.rs:896-946`）。
  ⇒ 在策略函数里再加前缀判断属重复判据（AGENTS 单一事实源违例）。

但顺着"4110 到底会不会被收回"查下去，抓到了**真正的结构性缺陷**，比原设想严重一层：

| # | 事实（实测） | 后果 | 修法 |
|---|---|---|---|
| ① | `initialize/mod.rs` 的调用序是 **治理(3.5h, :334) 在前、发放类兜底在后**（`ensure_alert_rule_tables` :638、`ensure_archive_menus`、`ensure_role_field_perm_tables` :651、`ensure_report_board_tables` :657） | 治理 ① 删掉 `(2, 4110)` 后，告警兜底**每次启动又把它发回去** ⇒ 注册表登记形同虚设。**收回类治理跑在发放之前 = 必然被洗回** | 治理下移到**全部** `ensure_*` 菜单兜底之后（`4.5z`），并加顺序不变式锁（同时钉 `mod.rs` 与测试 harness） |
| ② | 兜发的裸授权写成 `format!("sys_role_menu (role_id, menu_id) VALUES ({role_id}, {granted_menu_id})")`——源码里**没有字面 `(2`** | b73 的 `fallback_grants_never_use_bare_common_role_values` 按字面串匹配，**天生看不见**被 `format!` 模板化的裸形态；且它只扫 4 个 initialize 文件，不扫兜底真正消费的 migration 种子函数 ⇒ 双重盲区 | 锁扩三层：initialize **全部**文件严格 0；对兜底可达的种子体**真调用后判产出文本**（唯一能抓模板化的口径）；migration 历史一次性迁移取**棘轮 47**（只许降）。告警种子改走 `governance::common_role_grant_select_body` |
| ③ | harness（`tests.rs:897/966`）自称"按 mod.rs 原始顺序"，实际自成一套调用序列，仍是旧序 | 既有覆盖锁只判**集合**不判**顺序** ⇒ "测试验的序"与"生产跑的序"可静默相反，行为测试全绿也证不了生产正确 | harness 同步改序；顺序锁把 `include_str!("tests.rs")` 纳入同一判据 |

**新增 8 把锁（本轮实测全绿）**：

| 锁 | 判据方向 | 控制组（防空转） |
|---|---|---|
| `guarded_platform_routes_have_registered_perm_prefixes` | **反向**：挂 `platform_only_guard` 的路由 ⇒ perms 必被注册表判为平台专属 | 守卫面 ≥20 路由 / ≥20 perms，且必须覆盖到 `monitor:alert:`（否则解析器退化即红） |
| `platform_only_prefixes_are_all_live` | 反向：注册表每条前缀 ⇒ 在 `PERM_ROUTE_TABLE` 确有其键（防死条款/错别字） | — |
| `reverse_lock_is_falsifiable` | 变异：去掉 `monitor:alert:` 的合成注册表必须判"非专属"，同时真实注册表必须判"专属" | 双侧都断言，单向即红 |
| `matrix_matches_ledger_doc` | 矩阵 ↔ 文档 §2 **双向**对账（前缀集合 + 档位逐条一致） | 文档解析 ≥25 行、代码 ≥25 条，缺一即"对账没跑" |
| `matrix_lookup_prefers_longest_prefix` | 每条前缀查表命中自身（防更长前缀抢占使 tier2 失效） | 落空即 panic 并点名 |
| `platform_only_registry_and_matrix_agree` | 注册表 ∩ 矩阵 的交集必须逐条在册（实测 3 条） | 新增交集项未定性即红 |
| `governance_runs_after_all_menu_granting_fallbacks` | **顺序不变式**：收回必须晚于一切发 `sys_role_menu` 的兜底 | 识别到的发放函数 ≥5 才继续；mod.rs 与 harness **双侧**同判 |
| `common_role_never_holds_platform_only_menus_on_either_path` | **终态行为**：新装（纯迁移）与存量升级（基线+全部兜底）两路径下 role 2 均不含平台专属菜单，且 4110 必不在 | 对照组 C **只跑告警兜底不跑治理 ⇒ 4110 必在**；另钉 148/3622 仍在（"不在"必须来自判据而非授权整体丢失） |

**落地清单（B3）**：`PLATFORM_ONLY_PERM_PREFIXES` 12 → **13**（+`monitor:alert:`）；
新迁移 `m20261017_000002_platform_only_alert`（13 项完整清单，登记 `mod.rs`/`lib.rs`，
`LATEST_SRC` 推进、`m20261008_000001` 降级为历史项并补其 12 项断言）；
`TENANT_FILTER_MATRIX` 27 → **30**（+`system:dataRule:` / `system:audit-change:` / `system:oauth:client:`）
并同步台账文档 §2 三行；`entity/sys_oauth_client.rs` 过期注释订正；
`scan_protected_routes` 拆出 `scan_protected_routes_detailed`（**同一解析器**多返回"是否挂守卫"，
不造第二处判据；其花括号配平天然覆盖 `.route(` 折行形态，单行正则会漏 observability/http_debug）。
**未改 `common_role_grant_where()` 判据**（见上方否决理由）。

后端 lib 单测 **1437 → 1445**（+8）；`cargo clippy --all-targets -D warnings` 干净；`cargo fmt` 已跑。
governance **16** 例不变（本项未触其判据）。

### 3.3 F1 URL 路径段编码（机械分诊后再动手，不做大扫除）

**取证**：全仓 `url: '…' + 变量` 拼接形态 **94 处**（`src/api/**` + `plugins` + `utils`），
按**被拼接量的类型**分诊，而不是按数量一刀切：

| 类型 | 处数 | 是否本批处理 | 理由 |
|---|---|---|---|
| 数字 ID（`number` 形参，JS 数字序列化只产 `0-9.`） | 85 | 否 | 结构上不可能引入 `/ # ? %` ⇒ 改成 `encodeURIComponent` 是**零收益的噪声**，还会让 94 处 diff 掩盖真正的 9 处缺陷 |
| **自由字符串**（`string` 形参：缓存键名、用户名、configKey、dictType、tableName） | **9** | **是** | 这些值可含 `#`（片段符）、`/`（路径分隔）、`%`（转义符）、空格 |

9 处站点：`api/monitor/cache.ts:39/47/55/63`（`cacheName`×3 + `cacheKey`）、
`api/monitor/logininfor.ts:24`（`unlock/{userName}`）、`api/system/config.ts:28`（`configKey/{key}`）、
`api/system/dict/data.ts:24`（`type/{dictType}`）、`api/tool/gen.ts:122/137`（`genCode`、`synchDb`）。

**用户可见后果**（判据是行为，不是"风格不好"）：键名含 `#` 时浏览器把 `#` 之后当**片段**丢弃，
请求实际打到**截断后的路径**上 ⇒
① `clearCacheKey('sys_config#x')` 静默操作成另一个目标（**破坏性指令打错对象**）；
② `getCacheValue(name, key)` 中 key 含 `/` 时被解析成多一层路径段，后端 404 而调用方看到的是"数据为空"；
③ `dict/data.vue` 的 `dictType`、`config.ts` 的 `configKey`、`gen.ts` 的 `tableName` 均为**用户可自定义**
   字符串（字典类型/参数键/表名），含 `/` 或 `?` 时同样改变请求结构。
   **准确边界**（不夸大）：空格浏览器会自行按 `%20` 处理，真正**不会**被自动编码的是
   `#`（片段起点）、`?`（查询起点）、`/`（路径分隔）与 `%`（转义引导符）——本项的判据只钉这四类字符，
   以免把"看着危险其实安全"的形态写成缺陷（对照组同理由此确定）。

**更优方案（为什么不在前端加个 helper 就完事）**：编码只解决"能不能表达"，不解决
"有没有真的往返成功"。故三层同做：
1. 前端 9 处统一 `encodeURIComponent`（`plugins/download.ts` 已有同类口径，不新造第三份）；
2. **后端解码往返契约测试**：`{cacheName}`/`{cacheKey}`/`{userName}`/`{configKey}`/`{dictType}`/`{tableName}`
   六类路径参数，用含 `%23`（#）、`%2F`（/）、空格 的样本请求，断言 axum `Path<...>` 提取到的是
   **原值**（matchit 百分号解码）且业务结果按原值命中——否则"前端编码 + 后端不解码"仍是缺陷；
3. e2e 双侧判据：①畸形键名不再截断（出网路径含 `%23`）②**对照组**：普通键名照常命中
   （只测①会允许"这个入口永远不发请求"的假修复——AGENTS《前端外部输入归一规范》判据 3）。

**形状锁**（防复发）：新增 vitest 静态守卫，扫 `src/api/**/*.ts` 中"URL 字符串 + 变量"拼接且
该变量形参声明为 `string` 的站点 ⇒ 必须同处出现 `encodeURIComponent(`，否则红；
控制组用合成样本证明扫描器真能抓（同 b73 §3.17 的 `routeParamNumber.guard.test.ts` 纪律）。

### 3.4 T 组：判据清零之后，把"恒真的条件"也钉掉

断言棘轮已归零（b73 §5.3-3 订正），但**扫描器判的是"字面 true"，判不出"条件本身恒真"**。
本组把三处"看起来在检验、实际不会红"的形态处理掉：

1. **`assertPageLoaded` 的两个恒真条件**（main.mjs:283-296 / deep-e2e.mjs 同名助手）：
   `contentRoot` 的选择器集合里含 `.app-container`（SPA 外壳，路由切换瞬间即存在——
   该文件自己在 :261 的注释就写着"等于没等页面渲染"）与 `.el-empty`（空态也算"内容根"），
   `text` 取 `document.body.innerText`（导航壳恒有文字）。
   ⇒ 真实闸门只剩"未崩 / 未 404 / 无错误 Toast"，**空壳页与正常页不可区分**。
   处置：作用域收进 `.app-main` 子树 + 要求"该页专属容器"（由调用方传入，缺省即红，
   不允许再传空串）+ `text` 同域取样；**变异证伪**＝把某个 view 的模板换成注释，
   该页所有 `assertPageLoaded` 必须转红（否则新判据仍是虚锁）。
2. **SKIP 无棘轮**：deep-e2e 有 168 处 `recordSkip`（`passed: null`，runner.mjs:200-218 只打印
   TOP5，不进退出码）+ 65 处 `recordSoft`。最集中的 M32（16 处，占该模块 64%）里有
   `catch ⇒ recordSkip('探针/导航自身异常')` 一族（deep-e2e.mjs:8370/8398-8472/8513/8577）
   ⇒ **harness 自己坏了会被记成"跳过"从而永不红**，与 §3.7"工具失效必须当场自曝"直接矛盾。
   处置：①按模块登记 SKIP 基线（`tests/e2e/e2e-skip-baseline.json`，只许降）；
   ②`catch` 路径产生的 SKIP 改记 `HARNESS_ERR`（独立计数 + 超基线即红），与"本轮确实无数据可判"
   的合法 SKIP 分开——**两种 SKIP 语义不同，混在一起就会把工程缺陷洗成环境噪声**。
3. **main.mjs 的 SKIP 计入"通过"**：`recordSkip(..., apiOk = null)` ⇒ `passed = apiOk !== false = true`，
   而 runner/汇总把 SKIP 也算进"通过: 543"（实测 49-96 段"总计 543 通过 542 其中 SKIP 1"）。
   两套件对"跳过"的语义不一致（deep-e2e 用 `null` 第三态，main 用 `true` + `skipped` 标记）
   ⇒ 属"同一概念两处判据"的漂移。处置：main.mjs 统一改为第三态（`passed: null`），
   汇总拆成"通过 / SKIP / 失败"三桶，**基线数字随之重算**（方法论 §七.9：凡文档里的数量都必须可对账）。

### 3.5 主套件跑批现场的同类抖动（轮 20 修，属 b73 遗留面的补口）

`--feature=49-96` 首轮实测唯一 ❌：`[功能62] locator.fill: Timeout 30000ms` 等
`input[placeholder="请输入用户名称"]`。定性过程与结论：

- **不是产品缺陷**：`--feature=62` 单跑 **9/9 全绿**，但被 Top5 标"⏱ 17.6s 可疑慢"；
  `/system/user` 是重页面（部门树 + 用户列表 + getRouters），分段高负载下重建可超过 `fill`
  的 30s 默认窗口（与 b73 §3.18 的 F58 `/system/menu` `load` 超时同因：embedded 模式下
  后端与 Chromium 争同一 CPU）。
- **但是真实的测试面缺陷两处**：① F62 用的是**裸 `page.goto`**，不享受 §3.18 给
  `gotoDynamicRoute`/`safeGoto` 加的"仅对超时重试"；② 失败时只报"fill 超时"，
  **不报当前路径**，无法区分"页面没渲染"与"被重定向到登录页"（登录页占位文案与此不同，
  一旦是重定向，这条 ❌ 会被误读成产品缺陷）。
- **处置**（站点严格限制在 `testFeature62` 内部）：加"仅对超时重试一次"环 +
  `searchBox.waitFor({visible, 20s})` 显式落定 + 新增一条**按判据变量**记录的
  `用户页搜索框可达（导航对账）`（写成功/失败都记，失败 detail 带 `location.pathname`）。
  刻意不写成 `record(..., true, ...)`——那是断言棘轮扫描器点名的形态，会让基线从 0 变 1
  （实测改后 `e2e_assertion_scan` 仍 0）。
- **改动面与复跑口径**：只改 `testFeature62` 函数体 ⇒ 不受影响的段（1-48 已跑 407/0、
  97-143）无需重跑，仅需复跑 49-96。这条"最小爆炸半径 ⇒ 最小复跑面"的取舍写进方法论。

### 3.1b 归属归类的**完整**待办清单（机械对账产出，非抽样）

用注册表的真实匹配语义（`perms.starts_with(登记前缀)`，两侧都算）对
`PERM_ROUTE_TABLE`（203 条 perms）∪ 运行库 `sys_menu.perms`（228 条）做归类对账：

> **55 条 perms / 22 个族**既不在 `TENANT_FILTER_MATRIX`（分诊时 27 条）也不在
> `PLATFORM_ONLY_PERM_PREFIXES`（分诊时 12 条）。按 AGENTS 铁律 4"复用单一事实源"，
> `is_grantable_perm` 对未登记前缀**默认判可授** ⇒ 这 22 个族全部处于"没归过类就上线"的状态。
> （**轮 24 状态更新**：B3 落地后矩阵 27 → **30**、注册表 12 → **13**，本表已收口的 4 族
> 见 §3.1 落地清单；其余族仍待逐条定性，不得因总数变化而视为已处理。）

| 族 | 条数 | 面 | 待判定依据（表 / 服务层） | 定性 |
|---|---|---|---|---|
| `monitor:alert:` | 5 | R+M | 无 `tenant_id` 列（`entity/sys_alert_rule.rs`），整组请求层 `platform_only_guard` | **平台专属**（已定，§3.1） |
| `system:dataRule:` | 4 | R+M | `sys_data_rule.tenant_id` + `data_rule_service.rs:134-141/209/260` 按 `operator_tid` 收窄 | 矩阵 Covered |
| `system:audit-change:` | 3 | R+M | `sys_audit_change.tenant_id`（`:35-36`）+ `sys_audit_change_service.rs:320/373` 收 `tenant_scope` | 矩阵 Covered |
| `system:oauth:client:` | 5 | R+M | 实体注释过期，`sso_service.rs:2050-2060` 实传 `tenant_scope` | 矩阵 Covered + 订正注释 |
| `system:oauth:provider:` | 5 | R+M | `sys_oauth_provider.tenant_id` 存在 ⇒ **必须核实读路径是否过滤**，否则属 Tier2（不得授予） | 待实测定性 |
| `system:file:` | 6 | R+M | F74 已断言"文件跨租户 403"（`/uploads/{tid}/…`），需确认集合读路径同样收窄 | 待实测定性 |
| `system:menu:` | 5 | R+M | `sys_menu` 无 `tenant_id`（平台级菜单字典，租户只读用于角色勾选） | 带理由豁免（无租户维度） |
| `monitor:aiHistory:` / `ai:chat` | 2 | R+M | 问数历史：平台跨租户 / 租户本租户（b60 设计） | 待实测定性 |
| `monitor:audit:` | 2 | R+M | `sys_log_archive_anchor` 无 `tenant_id` ⇒ 归档链校验属平台运维面 | 待实测定性（疑平台专属） |
| `monitor:iplocation:` | 2 | R+M | IP 库为平台级数据资产（`ip_geo` 探针亦平台面） | 待实测定性（疑平台专属） |
| `system:uploadConfig:` | 1 | R+M | 存储档位/端点是**平台部署配置**，`health_probes` 与 `resolve_storage` 均平台级 | 待实测定性（疑平台专属） |
| `system:webhook:event:` / `system:webhook:test-send` | 3 | R+M | **大小写口径漂移**：矩阵登记的是 `system:webHook:`（驼峰 H），而事件目录与 test-send 的 perms 是全小写 `system:webhook:` ⇒ `starts_with` **静默不匹配**，这两条从未被矩阵覆盖过 | 修口径（两侧统一到实际 perms 写法）后再定性 |
| `tool:reportBoard:` | 2 | R+M | `sys_report_board.tenant_id` + `user_id` 属主（b73 已登记为"作用域限本人"例外） | 矩阵 Covered（按主体键收窄） |
| `tool:about/build/changelog/help/shortcuts/swagger:`、`workbench:view` | 10 | M | 纯页面入口 perms，无数据面（`tool:build:` 的 clear/copy/export 是本地产物操作，不落库） | 带理由豁免（无数据面） |

**这一表的"更优"之处**：它不是"发现 alert 一条就修一条"，而是把**默认判可授**这个结构性漏洞
量化成 22 个族，并把锁做成"新登记必须归类，否则红"。否则同样的假入口会每批再长一条
（b73 的 common 授权侵蚀就是同一形状的病：判据散落 + 默认宽松）。

**锁的归类判据必须四个来源，缺一即假红**（这是把"锁"写对的前提，实施前先确认）：

1. `TENANT_FILTER_MATRIX`（`tenant_filter_lookup` 前缀匹配）；
2. `PLATFORM_ONLY_PERM_PREFIXES`；
3. **能力位解锁清单** `common::features::unlocked_capability_perms()`——`ai:chat` 一类
   "由能力位解锁给租户的普通业务权限"（`governance/src/lib.rs:151-152` 明确写"`ai:chat` 是
   普通业务权限（非平台专属下放项）"），只查 1/2 会把它们误报成未归类；
4. 显式 EXEMPT 表（无数据面的页面入口 perms、平台级共享字典等），**每条必须带理由**，
   且"键必须至少命中一条实际 perms"（零命中即口径错误 ⇒ 红），防止豁免表退化成垃圾桶。

同时 `is_grantable_perm` 的判定顺序（解锁 → 平台专属 → tier2）与本锁同源：
锁用同一个函数族复算，不另写一份判据。

**大小写漂移是本批新发现的真缺陷**：矩阵键 `system:webHook:` 与实际 perms
`system:webhook:event:list` / `system:webhook:test-send` 不同源 ⇒ `tenant_filter_lookup()`
返回 `None` ⇒ 这两条 perms 对租户角色**一直**判"可授"，与矩阵文档声称的"WebHook 已 Covered"不符
（文档与代码两处都错）。修法：注册表键改为实际 perms 口径，并加**双向锁**——
"矩阵/平台专属里的每个键，必须至少命中一条实际 perms"（零命中的键即口径错误，
`system:tenant:domain:` 这类深层键在族聚合口径下也需一并复核）。

### 3.6 B4 硬基线残余（逐条已回源码确认）

| 子项 | 证据 | 处置 | 同族复核（改一处必查一族） |
|---|---|---|---|
| 绝对路径进**响应体** | `upload_chunk_handler.rs:183/187` `AppError::internal(&format!("分片暂存目录创建失败: {e}"))`，`{e}` 是 `io::Error`（Display 含 `D:\…\uploads\chunks\…`） | 源头只报 `file_name()`；错误文案与 `sanitize_detail()` 同源正则，边界口径同时钉"不误伤 URL/端口/单段 API 片段" | b73 §3.15 只修了 `/health` 的 detail；本条是 C.9 的**另一半**（同一泄露面从探针走到业务响应）。另核 `ip_location_service.rs:364/369/388/397`、`health_probes.rs:424` 的 `tracing::warn!` 全路径 |
| 错误契约违规 | `data_rule_handler.rs:47-51/63` 手搓 `{"code":200,"msg":"ok"}`（绕开 `AjaxResult` + i18n ⇒ 前端拿到未本地化的 `ok`）；`sso_handler.rs:622` 裸 `INTERNAL_SERVER_ERROR.into_response()`（无 body）、`:626` 裸 404 | 统一 `AjaxResult`/`AppError`；C.8 静态守卫：handler 返回类型禁裸 `Json<serde_json::Value>`（协议面 OIDC/SCIM 的规范 JSON 例外须显式登记理由） | 全仓 `json!({ "code":` 形态扫描（防同族再长） |
| 档位显示分裂 | `upload_config_service.rs:191` 回显 `self.startup_backend_mode`，而生效档走 `:292 effective_backend_mode()`；`health_probes.rs:380` **已经**用 effective 档 ⇒ 两处口径互相矛盾（正是 AGENTS C.7 的"显示 8、实际 4"） | 回显改走 effective；单测锁"热切 s3 后 masked().backend_mode == s3" + 源码形状锁（该字段不得再取 `startup_backend_mode`） | 模块头 `:8-13` 与 VO 注释 `:75-76` 仍写"重启生效" ⇒ 一并订正（代码对、文档错也算缺陷） |
| 出站零指标 | 7 个 `reqwest::Client` 构造点全无 `OutboundGuard`/`record_outbound`：`acme_service.rs`、`event_outbox_service.rs`、`common/upload_scan.rs`、`ip_location_service.rs`(2)、`ai/config_service.rs`(2)、`sso_handler.rs:615` | 按 b72 口径补 RAII 守卫（多 `?` 出口必用 guard 而非手写计数）；标签按故障面分桶（`acme`/`outbox`/`scan`/`ip_geo`/`oauth_token`/`oauth_userinfo`/`ai_config_test`） | 形状锁：每个 `reqwest::Client` 构造点所在函数必须含 guard（EXEMPT 需理由），与 `fail_closed_guard` 的 spawn 扫描同构 |
| 假跳板 | `sys_web_hook_service.rs:656` `http_client_override` 注释称"单元测试注入跳板"，全仓仅 `:673/:1500` 赋 `None`、**从不读** | 删除（用户明令禁止假功能；已用锚点证明死：3 处引用全为声明/赋 None） | 同族：`_type_assert` 三处（`sys_tenant_domain_handler.rs:199`、`sys_tenant_handler.rs:332`、`sys_tenant_nav_handler.rs:161` + `sys_tenant_nav_service.rs:734`）自称"供 router 挂载的类型自检"，实际无任何调用者 ⇒ 编译器早已在 router 挂载时校验签名，属**注释撒谎的占位** |
| 陈旧 `allow(dead_code)` | `shared_store/{local,redis}_store.rs:70/77/107/117` 注释写"未接线期预防告警，接线后可移除"，而 `initialize/mod.rs:438/451` **早已接线**；`monitor_server_handler.rs:89` 的 `SysInfo` 同样（`:187` 有构造点） | 摘掉 suppression（恢复编译器未来发现死码的能力） | `#[allow(dead_code)]` 全仓 16 处 ⇒ 建棘轮基线（只许降），与断言棘轮同口径 |
| 零调用者函数 | `sys_task_service.rs:162/233`、`sys_role_service.rs:1094`、`sys_oper_log_service.rs:558`、`repository/sys_report_board.rs:120`、`embedded_assets.rs:303`、`sys_user_pref_service.rs:208/223`（8 个符号逐个 grep：非定义引用 **0 处**） | 逐条判"删除"或"接线"：`clean_all_oper_logs` 与在用的 `clean_oper_logs`（端点 `DELETE /monitor/operlog/clean` 走后者）语义重叠 ⇒ 删；`can_receive`/`filter_receivable` 与 `allows_delivery` 同判据两份实现 ⇒ 收敛到唯一入口并让 notice 之外的高频通道复用 | 存疑则保留（不确定用途的不动，登记待裁定） |
| 无投影全量加载 | `sys_notice_service.rs:495-505` 为拿 `(user_id, email)` 把整行 `sys_user`（含 argon2 `password` 摘要）读进内存 | `.select_only().column(UserId).column(Email)` | 形状锁"禁未投影的用户表全量加载"；其余 `.all(db)` 全表面（`dashboard_service.rs:263-275`、`sys_report_service.rs:933-943` 整月用户聚合）本批**只登记不改造**（需 SQL 聚合重写 + criterion 基线，另批处理） |

| 敏感写端点**反向差集**（C.10 的反面） | `SENSITIVE_LIMIT_TIERS` 三条锁全是正向（已登记的都是对的），没有一条能问"该登记的都登记了吗"。新工具 `scripts/sensitive_route_audit.py` 实测差集 **40 条**：`governance-write 22`（role/menu/rateLimit/tenant-domain 的 POST/PUT/DELETE）+ `outbound-probe 7`（`webHook/{id}/test`、`aiConfig/test`、`uploadConfig/test|switchBackend`、`msg/channel/test/{id}`、`gen/synchDb/{id}`）+ `destructive-bulk 7`（`*/clean`、批量删除）+ `session-kill 2`（`logininfor/unlock/{id}`、`online/batchLogout`）+ `secret-issue-rotate-revoke 1`（`profile/tokens/{id}` DELETE）+ `restore-and-backup 1`（`backup/tenant-export/{id}`） | 逐条登记档位（`route_pattern` 必须是 axum 路由模板 `{id}` 形态 ⇒ 三条形状锁当场可验），并给 `--selftest` 的合成违规必须转红 + 干净仓转绿；**接线**：进 ci.yml `doc-gates`（与其余扫描器同址），差集非空即红 | 与 §3.8"判据错误不得洗成白名单"同口径：40 条**不登记成豁免**，其中确不需独立限流的（如纯只读探测）必须在工具的分类表里改判据并写明理由，而不是塞豁免清单 |

### 3.7 F2/F3/F4 前端输入与状态

- **F2 深链闸门第六七处**：`monitor/job/log.vue:346-349`（`const rawJobId = route.params?.jobId`
  后 `Number(rawJobId)`，`!isNaN && !==0` 拦不住 `'1'.repeat(100)` 折出的 `1.11e+99`）与
  `tool/gen/editTable.vue:259-262`（`Number(tableId)`）。形状锁
  `routeParamNumber.guard.test.ts:44` 现只匹配**同行** `Number(route.…)` ⇒ 别名赋值即洗白。
  升级为**取值域污点**判定：先收集"由 `route.params|query` 赋来的标识符"，再查这些标识符是否被
  `Number(` / `parseInt(` / 一元 `+` 消费；控制组三段（直接式 / 别名式 / 解构式）必须全部转红，
  注释行与无关变量不得误报。第七处同族已核实**无缺陷**：`tool/gen/index.vue:276` 的
  `route.query.t` 只作缓存令牌字符串比较，`pageNum` 走 `toPositiveInt`（查过要记，不然下批复研一遍）。
- **F3 OAuth 回调双解码**：`views/oauthlogin.vue:51` 对 vue-router **已解码**的 `query.handoff`
  再 `decodeURIComponent` ⇒ ①值被二次改写（`%25` 场景）②畸形 `%E4%BF` 抛 `URIError`，
  `land()` reject ⇒ 页面永停 spinner、用户无任何反馈。修法：去二次解码（信任 router 的解码），
  保留 URIError-safe 兜底（`plugins/download.ts:19-27` 的 `resolveFilename` 已是本仓正确范式）。
- **F4 页签回落集合化**：`views/system/user/profile/index.vue:148-153` 只对 `passkeys` 回落，
  而 `ssoGrants`(:76-83) 与 `pat`(:89) 同样受 `show*` `v-if` 剪除 ⇒ 深链
  `/system/user/profile/pat`（PAT 关闭时）命中不存在的 pane = **空白面板**。
  修法：回落判据改为"目标名 ∈ 当前可见页签集合"，集合由模板的 `v-if` 条件**同源**派生
  （不在模板旁再写一份白名单，否则必然漂移——AGENTS 开关规范⑤"前端只消费不推断"）。

<!-- 其余项实施后回填 -->





### 3.2 B1 时间写入口径单一事实源

**取证（实测，非推断）**：

- 系统口径 = `src/common/datetime.rs:33-34` `now_naive() = Utc::now().naive_local()`，全仓 **202 处**调用；
  `db_state_audit.py:82-89` 也明确以"UTC 挂钟"为基准（b73 因误用本机挂钟多报 766 行假 WARN 后订正）。
- 离群写入点 `src/service/data_rule_service.rs:181` `chrono::Local::now().naive_local()` ⇒
  dev 库实测 `sys_data_rule` **6 行** `create_time` 晚于 UTC now（+8h），`db_state_audit` 报 WARN 1；
  对照 `sys_post` 同列 max 为 UTC（14:53Z）⇒ **同一库内两种口径并存**，不是时钟漂移而是写入口径分裂。
- 同族：`initialize/{menu.rs:24,85,285,346,399, schema.rs:563, flow.rs:57, tenant.rs:107,254, oauth_sso.rs:635}`
  的种子 `now_expr` 也用 `chrono::Local::now()` ⇒ **种子行**天然带本机挂钟，与**运行行**（UTC）差一个时区。
  这解释了 b73 seed_diff 输出里 `sys_user.login_date: seed='2026-10-17 20:47:08' → live='…14:56:32'`
  这类被记成 "informational" 的差异——它不是运行态演进，是**口径不一致**。
- 展示/调度侧的 Local 是合法的（`monitor_server_handler.rs:411` 格式化、`sys_job_service.rs:871+` cron 本地日界、
  `file_handler.rs:139` 的 `Last-Modified` 头、备份文件名 `sys_backup_service.rs:311`、
  `auth_service.rs:1197` 的在线会话 `login_time` 显示串且 `monitor_online_handler.rs:221` 用
  `and_local_timezone(Local)` 成对还原）⇒ **必须逐处定性，不得一刀切替换**
  （`Local::now()` 全仓 66 处，盲改会把"按本地日界统计"变成"按 UTC 日界"，属语义倒置）。

**更优方案（判据落在数据层而非调用方自觉，b73 方法论 §七.2）**：

1. 写入路径统一 `now_naive()`；`initialize` 种子 `now_expr` 的 SQLite 分支改 `'{}'`（UTC 串），
   非 SQLite 分支保持 `NOW()` 并由**方言口径**说明（MySQL/PG 的 `NOW()` 是会话时区挂钟，
   与 SQLite 分支的 UTC 串不同源 ⇒ 一并改为 UTC 字面量，否则换库即换口径）。
2. **静态形状锁**（Rust，`cargo test --workspace` 承载）：扫描写库路径源码，凡出现
   `Local::now()` 且同一函数体内含 `Set(Some(` / `create_time` / `update_time` 形态 ⇒ 红；
   合法展示/调度用法进 EXEMPT 表逐条带理由。**判据窗口必须像 b72 的 spawn 扫描器那样
   止于下一个函数**，否则隔壁合法用法会洗白违规项。
3. **负偏移盲区如实登记**：`db_state_audit` 的"未来时间"检查只在"Local 比 UTC 快"的时区
   （本仓 dev 机 UTC+8）暴露问题；部署在 UTC-5 时同一缺陷写成"过去 5 小时"，该检查看不见
   ⇒ 静态锁是唯一充分判据，运行时检查只是补充（写进本台账，避免下批误以为"没 WARN = 没问题"）。
4. 存量 6 行：均为 `e2e-*` 命名的测试残留（`cleanupE2eResidue` 当前覆盖 12 张表**不含**
   `sys_data_rule`，单条用例的 `DELETE /system/dataRule/{id}` 失败即成孤儿）⇒ 按 b73 §3.12 同口径
   补清理步并加该表残留计数判据；**不重写历史行的时间**（无法证明每行真实来源时区，
   批量 ±8h 属臆测性数据修复）。

**深挖出的两个"更大"根因（比逐点补丁更优）**：

- `now_expr()` 在 `migration/src/migrations/*.rs` 里有 **36 份副本**（`grep -rln "fn now_expr" | wc -l = 36`），
  每份都是"SQLite 用 `Local::now()` 预计算串 / MySQL+PG 用 `NOW()`"的同一段逻辑。
  ⇒ 收敛成 migration crate 的**一个**函数，且**三方言统一写 UTC 字面量**（字面量在所有方言都合法，
  不需要分支）：`NOW()` 在 MySQL/PG 取的是**会话时区**挂钟，与运行期 `now_naive()`（UTC）不同源，
  换库即换口径；SQLite 分支的 `Local::now()` 同样是会话挂钟。一份判据 + 一个口径，两处漂移同时消失。
- `src/initialize/{menu,schema,flow,tenant}.rs` 里另有 5 份同构 helper（`flow_now` 等），
  与 migration 侧的 36 份是**同一逻辑的第二批副本** ⇒ 一并归口。
- 第四处时钟来源：`m20250716_000001_gen_and_notice_read.rs:260/269/278` 的
  `read_time DATETIME DEFAULT CURRENT_TIMESTAMP`（SQLite 的 `CURRENT_TIMESTAMP` 是 UTC，
  MySQL/PG 是会话时区）⇒ 属"默认值兜底"，写路径若显式赋值则不触发；本批核实 `mark_read` 系
  是否恒显式赋值，并在文档登记该方言差异（不静默留坑）。

**落地（轮 25）**：

1. **归口**：`migration/src/lib.rs::seed_now_expr()` 成为唯一定义（三方言统一 `'UTC 字面量'`，
   带引号的日期时间串在 SQLite/MySQL/PG 均合法 ⇒ 不再需要方言分支）；
   `src/common/datetime.rs` 以 `pub use migration::seed_now_expr` **再导出**
   （两侧共用同一个函数对象，而非各写一份"看起来一样"的实现）。
   收敛规模：**40 份** migration 副本（36 个 `fn now_expr` + 4 处 `up()` 内联 `match backend`）
   + **8 处** initialize 内联 + `flow_now` 一份 ⇒ 全部改委托。
2. **真缺陷修复**：`data_rule_service.rs:181` `Local::now().naive_local()` → `now_naive()`；
   `initialize/oauth_sso.rs:635`（写 `sys_rate_limit` 的 create_time/update_time）同改。
3. **两把锁**：
   - `seed_paths_never_use_local_clock`：`migration/src` + `src/initialize` 硬 0 本机挂钟；
     唯一来源必须含 `Utc::now()` 且不含 `Local::now()`/`NOW()`；**先剥注释行**
     （本批在源码里留了大量"原为 `chrono::Local::now()`"的说明，不剥则锁把自己的文档报成违规）；
     控制组含"合成违规必须被抓"+"注释不得被抓"双向。扫描面 `≥60 文件`否则报"没跑"。
   - `local_clock_never_feeds_persisted_time_columns`：**函数窗口止于下一个函数**（同 b72 spawn
     扫描器），判据只认真实落库形态（`*_time/*_date: Set(` 或 INSERT/UPDATE 文本含时间列），
     不用"出现 login_time 字样"这种宽判据——后者会把在线会话显示串（与
     `monitor_online_handler.rs:221` 的 `and_local_timezone(Local)` 成对还原）误报成缺陷。
     首轮实测这把锁**抓到了自己**（控制组字面量同函数含两种形态）⇒ 判据范围改为
     截掉 `#[cfg(test)]` 之后的内容，与既有"跳过 `tests.rs`"同规则。
     收窄后全仓命中 **2 处**，均为备份文件名用法（同函数 DB 时间列已用 `now_naive()`）
     ⇒ 进 EXEMPT 逐条带理由，不塞豁免了事。
4. **负偏移盲区已如实登记**：`db_state_audit` 的"未来时间"只在 UTC+ 时区暴露问题，
   UTC-5 部署下同一缺陷写成"过去 5 小时"该检查看不见 ⇒ **静态锁才是充分判据**，
   写进锁的 doc 注释以免下批误读。
5. **存量行**：按方案**不重写历史时间**（无法证明每行真实来源时区，批量 ±8h 属臆测性修复）；
   `cleanupE2eResidue` 补 `sys_data_rule` 清理步（回库实测 158 行 = 1 行在册业务数据 +
   157 行 e2e 残留，族 `e2e-rolereflect-*` 91 / `e2e-132-dr-*` 66；判据
   `lower(rule_name) LIKE 'e2e-%'`，中文在册行零命中）。

**端到端实证（这是本项最硬的一条证据）**：同一张纯种子库、同一列，改造前后对比

| | 种子 `sys_user.login_date` | 运行库 | 差的性质 |
|---|---|---|---|
| 改前 | `2026-10-18 02:38:59` | `2026-10-17 18:37:19` | 种子实例实际起于 18:38 UTC 却写 02:38 ⇒ **+8h 挂钟分裂** |
| 改后 | `2026-10-17 19:13:55` | `2026-10-17 18:37:19` | 两侧同为 UTC ⇒ 36 分钟是**真实写入时刻不同**（运行态演进） |

`seed_diff` 两度 PASS（漂移 0 / 豁免 48 / PENDING 0）⇒ 归口未引入种子漂移。

**顺带抓到的工具假阴性（预先存在的问题，同批修）**：`db_state_audit.py::parse_time`
用 `strptime` + `%f`，而 `%f` **只接受 1–6 位**小数秒；sea-orm/PG 落库文本是 **9 位**
（`2026-10-17 19:18:12.346944500`）⇒ 抛 `unconverted data remains: 500` → 返回 None →
**该行被所有时间判据静默跳过**（未来时间、超期未清、running 卡死全看不到）。
实测库里 6 行未来时间戳只报了 1 行（唯一那行恰好是 6 位）。这不是报错而是**少报**，
比缺检查更危险——报告照常输出、退出码照常 0。修法：`_normalize_fraction()` 把小数位截到 6 位
再解析（脏数据仍照旧拒 ⇒ fail-safe 不退化成"什么都当时间"）；并为本工具补 `--selftest`
（8 条双向判据：9 位/6 位/整秒/RFC3339 必须解析，非法串/空串必须拒，+1h 必须判未来、
-1h 必须不判 ⇒ `SYNTH_OK`）。修后 WARN 由 1 行变 **5 行**（真实值）。

lib 单测 **1445 → 1447**（+2 把锁）；`clippy --all-targets -D warnings` 干净；`cargo fmt` 已跑。

### 3.8 B5 租户审计器基线失效（轮 21）

**取证（机械，非推测）**：

```
node scripts/tenant-audit.mjs --full --gate   →  FAIL：新增 30 项（R1=19 / R3=1 / R4=1 / R9=9）
git log -1 --format=%cd docs/optimization/tenant-audit.json  → 基线停留在 2026-09-28（8 条，全 info）
node scripts/tenant-audit.mjs --gate          → 只扫到"变更文件"，候选 9 条、R1/R2/R9 直接为 0
```

⇒ 台账里"PASS（基线键 0 → 0）"这句**字面为真、结论为假**：`0 → 0` 里的两个 0 分别是
"基线里非 info 候选数"与"本轮看见的非 info 候选数"，而增量模式本轮**一个文件都没扫**
（`annotateCallers` / `ruleAllowlistedCallSites` 还额外要求 `FULL || skippedFiles === 0`）。

**四处判据修复（`scripts/tenant-audit.mjs`）**：

| # | 缺陷 | 修法 | 反证（不修会怎样） |
|---|---|---|---|
| 1 | `--gate` 可与增量同用 ⇒ 必然假绿 | `GATE && !FULL` 硬失败退出 1，并把机理打进错误输出 | 每批都能"PASS"，积压永远看不见 |
| 2 | 基线无"我是全量"的证据 | 产物新增 `full: true`；`--gate` 拒绝 `full !== true` 的基线 | 局部产物一旦被提交成基线，之后所有比对都对局部做 |
| 3 | 增量跑覆盖权威产物 | 增量只写 `tenant-audit.incremental.{md,json}`（已 gitignore），并打 WARN | 同上，且事故是**静默**的 |
| 4 | 基线在 `writeReports` **之后**读，HEAD 无基线时回读自己刚写的文件 | `readBaseline()` 提到落盘之前 | 自己对自己差集，永远 0 新增 |

**R4 输入腐化改"响亮失败"**：迁移路径改为 `resolveMigration()`（先按约定位置、再在 `migration/`
子树兜底搜索），`ensure_multitenant_module` 改为在 `src/initialize/*.rs` 里**按锚点搜索**所在文件；
两处输入缺失或 `const TABLES` 锚点失配一律 `process.exit(2)` 并打印"校验**没有跑**"。
理由：这类"读不到输入"此前降级成一条固定 high 候选，被基线当噪声消化，**双源一致性数周从未真跑**；
把它登记进白名单等于永久闭眼。修好后首次真跑：迁移 ↔ 兜底 27 张表对账 **零差异**（R4 1 → 0）。

**R8.1 假断言订正**：实体齐备即打"AppInitializer 有兜底"，而 `noInit` 只参与文案、从不参与判定；
且兜底面已从 `initialize/mod.rs` 拆分走，`readText(INITIALIZER)` 读的是错文件。现按
`src/initialize/*.rs` 全域检查，缺兜底单独转 high。

**R3 判据收紧（正证据取代行内关键词）**：`perms: "report:dataset:list"`、权限路由表
`("GET", "/report/dataset/list", …)`、`TENANT_FILTER_MATRIX` 里的 `"report:",` 三类都不是 Redis 键，
但原规则"含 `\"xxx:\"` 字面量的行"一律计入聚合，产出 `report: 无 tid=18` 的 medium。
全仓 `grep 'format!("report:'` 命中 **0** ⇒ 该前缀无键构造点。**不把 `report` 塞进 `redisKeys` 白名单**
（那是把判据错误永久洗成噪声，将来真的 `report:` 键也不再报），改 `NON_KEY_REGION_RE`（常量区名）
+ `NON_KEY_LINE_RE`（行内语境）双条件排除，并由 `--selftest` 双向锁：3 类权限噪声不报、
2 类真实构造必报（`format!("report:{}", id)` 无 tid 必须报）。

**R9 命名空间限定**：`referencedModules` 原记裸模块名，于是
`use crate::entity::sys_oauth_user::{Column, Entity}`（仅供 `delete_many` 用实体列）让**整文件**每个函数
都成了 `repository/sys_oauth_user.rs::find_by_user_id` 的"调用方"。现记 `repository:x` / `entity:x` 限定名，
被调方命名空间由其所在目录推导，并补 `use crate::repository::{a, b}` 分组形态（旧正则对分组**漏记**
⇒ 真调用方反而看不见）。改后 `sys_user_service.rs` 的 9 条只剩 `sys_role.rs::find_by_user_id => viewer_is_super` 1 条。

**19 条 R1 积压逐条定性**（两路只读审计代理取证 + 自有回源码复核，判据全部带 `file:line`）：

- **真缺陷 1 条（轮 26 已修，并顺出同族第二处）**：`sys_oper_log.rs::find_chain_rows_in_range`
  —— 不是读泄漏，而是**跨租户写副作用**：段切分算法必须全局读（`:287-291`），但随后
  "锚点段 → 被删行集合"的映射只看 `id_set`（`:479-491`），而删除带租户
  （`delete_by_ids_conn:317-324`）⇒ 租户可凭猜到的他租户 `oper_id` 把该行的 hash 写进
  `sys_log_archive_anchor`，扭曲平台侧 verify-chain。
  **修法（落地）**：租户子句从"三处各写一遍"抽成 `tenant_scope_condition` / `apply_tenant_scope`
  单一事实源，`delete_by_ids_conn` 与新增 `filter_ids_in_scope` 共用同一谓词；service 先把
  **请求集**收敛成**授权集**再求 min/max、再切段（授权集为空 ⇒ 既不删也不登记任何锚点，
  提前返回）。回归锁 `it_opl_delete_anchor_follows_tenant_scope` 四支判据：①纯越权 0 锚点、
  ②混合请求只为本租行登记一段、③**平台删他租照常生效**（对照组，防"闸门恒不删"糊过去）、
  ④代管行（`target_tenant_id=本租`）可删。两次变异证伪：跳过收敛 ⇒ ①红（实测旧行为写出
  `anchor(first=103,last=103)` 而删除 0 行）；把 `filter_ids_in_scope` 改成恒返回空集 ⇒ ②红。
- **同族第二处（轮 26 施工中发现，同样真缺陷、方向更隐蔽）**：**租户维度的按时间范围清理**
  （`DELETE /monitor/operlog/clean`，`clean_oper_logs_by_range(…, Some(tid))`）只登记**一条**
  `[first_chain .. last_chain]` 锚点，而该区间内的**他租链行并不被删、原地幸存**。
  `oper_log_chain_seed.rs` §1 判定明写"锚点段内不含幸存链行"——此前把它当**天然成立**的前提，
  实际只有平台档（窗口 = 链的前缀）成立。前提被踩破的后果不是"少一条锚点"而是**用错种子**：
  `resolve_prev_seed` 对区间内幸存行 R 要求 `anchor.first > P`，单锚点覆盖整段 ⇒ 条件恒不成立
  ⇒ R 只能用"上一幸存行 hash"续接，而 R 的真实前驱恰是被删掉的边界行 ⇒ **误报 broken**；
  更要紧的是 verify **遇错即短路返回**（`chain_verify_detects_tampered_hash` 依赖的行为），
  断点之后的真篡改从此永久不可见 ⇒ 防篡改能力被整体废掉（不是降级）。
  **修法（落地）**：段切分判据抽成纯函数 `segment_chain_runs(all_chain, deleted)`（`oper_log_chain_seed.rs`，
  两条物理删除路径**共用**，`delete_oper_logs` 的原地循环已改为调用它 ⇒ 判据单点）；
  `register_anchor_and_delete` 用两次 COUNT（窗口链行数 vs 区间链行数）判定是否需要断段——
  **相等 ⇒ 单段（与改造前逐字段等价，平台保留期清理零额外内存）**，不等才加载待删链行做断段。
  `deleted_count` 口径明确为"本次清理操作的窗口全行数"（多段各记同一值，跨段求和无意义，
  与 `archive_object_key` 指向同一整窗口 JSONL 同理）。回归锁
  `tenant_range_cleanup_anchors_each_deleted_chain_run`（真实成链 5 行交替换租 A/B/A/B/A ⇒
  3 段 `(1,1)(3,3)(5,5)` + 幸存行 verify 必须 valid）+ 纯函数锁 5 条（连续合并 / 幸存断段 /
  中间单段 / 空集双向 / **与 `resolve_prev_seed` 的闭环含单锚点反证**）；
  函数改前该锁实测红在 `broken_at_oper_id = Some(2)`，与推导逐字吻合。
- **按主体键 6 条**、**平台级/后台 9 条**：逐条登记 `queries` 并同步登记 `callSites`（否则新登记的函数
  会把 R9 打红——R9 正是 R1 函数级豁免的补偿锁）。
- **类 E『过滤经调用方注入的 Condition』3 条**：`delete_window_stats` / `fetch_archive_batch`
  的 `cond` 由 `range_condition / cutoff_condition(…, tenant_scope)` 构造，`tenant_scope` 源自
  `sys_oper_log_handler.rs:136 tenant_scope(operator.tenant_id())`（自有复核 `:584/:601/:629` 三入口均带）；
  `scim_group_service.rs::build_resources_batch` 的 `gids` 来自同文件 `list_groups`，其 `where_clause`
  含 `tenant_id = ?`。既有 `类 E` 分组（`sys_config.rs::build_filter_query`）就是这个形状，按同族登记，
  **不改 R1 判据去"猜"注入式过滤**（那会把判据从"看得见"改成"看不见"）。

**历史归类订正**：`sys_role.rs::find_by_user_id => get_role_ids_by_user_id / get_post_ids_by_user_id`
两条此前记作类 A"已复核安全调用点"，实为**类 F 名称碰撞**——两函数调的是 `self.user_role_repo` /
`self.user_post_repo`（`sys_user_service.rs:3106 / :3113`，两张表均非租户表）。抑制保留（R9 的模块引用
判定是文件级，同文件别处确有 `crate::repository::sys_role`，同名仍会配上），但账目必须写清。

**清账结果**：`--full` 候选 **38 → 9 → 8**（轮 26 修完 B5 真缺陷后 R1 **清零**、R9 **清零**，
仅剩 R6=1 / R8=7 两条 info 级）；
R3 1 → 0、R4 1 → 0（且首次真正跑起来）、R9 9 → 17 → 0（先逐条复核 17 个调用点再登记，
命名空间限定又消掉 8 条误配）。`--selftest` 10 条双向判据 `SYNTH_OK`。
轮 26 新增的三处全局链视图（`find_chain_rows_in_range` 断段复用 + `count_chain_rows_in_range`
+ `find_chained_rows_in_window`）**先被门禁抓出**（R1 2 条 + R9 1 条，FAIL 退出 1）再逐条定性登记，
不是"改判据让它不报"：前两者与三个链兄弟同类（哈希链跨租户全局串联），第三者属类 E（过滤条件
由调用方注入），调用点复核锁 R9 覆盖 `register_anchor_and_delete`。

**遗留（不得静默，已登记 notes 末条）**：① ~~`find_chain_rows_in_range` 修代码 + 回归锁~~
**轮 26 已落地**（并连带修掉同族的租户档时间范围清理断段缺陷）；
② `sys_report_board` 有菜单面（4130/4131）却未进 `TENANT_FILTER_MATRIX`，现只靠文档兜底；
③ `entity/{sys_oauth_client,flow_demo_doc,sys_flow_task,sys_flow_log,sys_scim_group}.rs` 的
"预留列不参与过滤"注释与仓储实现（已带 `tenant_scope`）不符，`entity/sys_oauth_user.rs`
有 `tenant_id` 列却全文零引用，属"有列无口径"。

### 3.9 「静默跳过＝假绿」家族总清（轮 22，B5 的横向延伸）

B5 查明的机理不是租户审计器独有的，而是**所有"输入缺失就当通过"的门禁**共有的。
沿同一判据把根仓其余工具与发布预检全扫一遍，抓到 4 处同族缺陷（其中第一处最严重：
一个**发布门禁**的四节检查从未执行过任何一条）：

| 位置 | 静默形状 | 后果 | 修法 |
|---|---|---|---|
| `deploy/scripts/preflight-check.sh` §2/§3/§4/§5 | 四节都写 `if have redis-cli && …`，但 **`have()` 从未定义** ⇒ `bash` 报 `have: command not found`、`if` 恒假 | 证书有效期 / Redis 可达 + requirepass / PG `statement_timeout` / MySQL ≥8 / 端口占用**五条发布检查在任何机器上一行没跑过**，脚本却汇总 `FAIL=0` 正常退出；`--strict` 照样返回 0 | 定义 `have() { command -v "$1" >/dev/null 2>&1; }`（注释写明"缺失判据不得靠 command-not-found 的静默假"）；顺手修汇总行的 `OK=$FAIL?` 笔误（把 FAIL 数打在 OK 位上） |
| `scripts/e2e_assertion_scan.py` 目标解析 | `if not isfile(p): continue` | 目标缺失时输出"合计 0 处 ✅"，与真正全绿**不可区分**；CI 里若 `stepby-vue` 没 checkout，棘轮直接空转 | 缺失目标收集后 `return 2` 并打"校验没有跑，不是通过" |
| `scripts/e2e_assertion_scan.py --baseline` | `except: print("⚠️ 基线读取失败，跳过对账")` 后落到 `return 0` | 基线文件被改名/损坏 ⇒ 棘轮**永久静默失效**（只留一行 WARN） | 读取失败 `return 2` |
| `scripts/view_reachability_selftest.py` 缺库分支 | `print("SYNTH_SKIP"); return 0` | 虚锁检查自己成了虚锁：没库时"自检通过" | `return 2` 并说明"自检没有跑" |
| `scripts/md_table_guard.py` 零目标 | `扫描文件：0 个 ✅` | 跑错 cwd 即空转 | `return 2` |

**口径固化（写进 AGENTS 门禁表与 TESTING 扫描器表之后的引用块）**：
门禁工具"看不见目标"必须是**响亮失败**（退出码 2 + "校验没有跑"字样），
返回 0 的跳过、返回 0 的 SKIP、只打 WARN 的降级，三者同罪。
判据本身可错，但**错必须可见**。

**接线（此前五把扫描器全无 CI 载体＝本地纪律，按"写了没接线＝没写"口径等于没做）**：

- `ci.yml` 新增 `doc-gates` job：`md_table_guard --selftest` → `md_table_guard` →
  `e2e_assertion_scan --selftest` → `e2e_assertion_scan --strict` → `capture-kit-selftest.mjs`
  （自检一律排在本体前面：本体绿而自检红＝判据坏了）。
- `ci.yml` 的 `tenant-guard` job 在 `--full --gate` 之后新增 `--selftest` 一步。
- 需要运行库的两把（`view_reachability_scan --strict` + `db_state_audit`）挂到
  `deploy/scripts/preflight-check.sh` **§7**（CRIT>0 或缺库 ⇒ `--strict` 非零）；
  CI 无运行库，硬塞进 CI 只会得到一条永久 SKIP，反而更糟。

**本批已跑实测**：`md_table_guard` 89 文件 0 处（首跑 17 处已渲染错位的存量表格全部修完）、
`e2e_assertion_scan --strict` 0 处 + `--selftest` SYNTH_OK、`view_reachability_selftest`
144 视图 0 孤儿 0 断链 + SYNTH_OK、`capture-kit-selftest` SYNTH_OK、
`tenant-audit --selftest` SYNTH_OK（10 条双向判据）、`preflight-check.sh` 本地跑到 §7 两项 OK。

### 3.10 「门禁自己崩了」亚种：编码崩溃 + 自检路径绕过崩溃点（轮 23，跑批现场抓出）

§3.9 收的是"输入缺失当通过"。本批收尾复跑 `md_table_guard` 时撞到**另一条失效路径**：
门禁不是静默返回 0，而是**在给出结论的那一行抛异常**——退出码非 0 看着像"红"，
但屏幕上只有 traceback，判据（哪张表、哪一行、几处不一致）整体丢失。

| 位置 | 崩溃字符 | 现场 | 为什么自检抓不到 |
|---|---|---|---|
| `scripts/md_table_guard.py` 成功分支 | `✅`（U+2705） | Windows 控制台缺省 **GBK**，`print("  ✅ 全部表格列数一致…")` 抛 `UnicodeEncodeError` ⇒ **唯一一条"全绿"出口永远打不出来**；带问题的分支用 `✗` 同样会崩 | `--selftest` 的三条 print 全是纯中文＋ASCII（GBK 可编码），自检照旧 `SYNTH_OK` |
| `scripts/sensitive_route_audit.py` 真实仓报告 | `✗`（U+2717） | 40 条缺口报告渲染到 position 512 崩 ⇒ **本批 B4 反向审计的主判据在本地不可读** | 同理：`--selftest` 只打印 `合成违规被抓: True` 之类 ASCII 行，转绿 |
| `scripts/e2e_assertion_scan.py` stderr | — | 该文件只包了 `stdout`，而 §3.9 新加的**两条硬失败提示走 stderr** ⇒ 最需要被读到的那两行仍是 mojibake，重则整条抛异常 | 硬失败分支本身就是"没有目标"，CI 里目标存在，永不触发 |

**修法**（三处同口径，不做逐字符替换）：脚本入口统一
`for s in (sys.stdout, sys.stderr): s.reconfigure(encoding="utf-8", errors="replace")`，
注释写明"崩溃不等于失败，等于**没有结论**"。改后实测：`md_table_guard` 89 文件 EXIT=0 正常打 ✅、
零目标分支 EXIT=2 中文可读、`--selftest` 仍 SYNTH_OK；`sensitive_route_audit` 完整打出
58 条敏感面 / 19 档已登记 / **缺口 40 条**分桶明细（EXIT=1 属真实缺口，非工具故障）。

**泛化判据（进 §七）**：自检样本必须**与主路径共用输出编码器**。
只测判据逻辑、不测"结果怎么打出来"的自检，会稳定地在"主路径崩、自检绿"的状态下长期存在——
这与 §3.9 的"自检自身是虚锁"是同一条纪律的两个方向：
**自检不仅要覆盖判据的双向，还要覆盖到报告的实际出口形态。**

### 3.11 B4 上半落地：一处立案前提被自己的取证推翻（轮 27，§一.4/5/6/16）

**先记账一件不光彩的事**：§一.4 写"`upload_chunk_handler.rs:183/187` 把 `io::Error`
（Display 含 `D:\...\uploads\chunks\…`）直插响应体"——**这条前提是错的**。机械取证：

```
rustc 独立探针（本机 Windows）：
  std::fs::write(D:\...\nope-such-dir\part-1.bin) → DISPLAY=[系统找不到指定的路径。 (os error 3)]  contains_path=false
  create_dir_all / 权限失败 同形态
全仓 sweep：101 处 `internal(&format!…)` / `bad_request(&format!…)` 中，
  与 path|dir|file|display|lossy 同行者 = 0 处
```

`io::Error` 的 Display 是 OS 消息本身，**不含路径**；b73 那次的泄露来自 storage 后端
自己 `format!` 了路径（源头已在 b73 改成只报目录名）。所以本条的真实残余只有两处日志面
（`health_probes.rs:408 path = %path.display()`、`upload.rs:141 path = %fallback.display()`）
和一个**结构性缺口**：绝对路径折叠只活在 `/health` 探针的 `sanitize_detail` 里，
错误体出口没有这道保护——而错误体任何接口都免鉴权可见，是同一个面。

**落地（四件，全部带锁）**：

1. `src/common/redact.rs` 新建 = C.9 折叠判据的单一事实源：`fold_abs_paths` /
   `contains_abs_path` / `file_name_of`；`sanitize_detail` 第④步改调它（不再两份正则），
   两处日志面改用它，`AppError::into_response` 增加**出口折叠**（折叠真的发生过时打一条
   WARN——否则运维只看到被改过的文案，不知道"原文里有路径"本身就是缺陷信号）。
2. **判据本身被控制组纠偏一次**：初版沿用"任意 ≥3 段 POSIX 路径"，我自己的出口锁控制组
   当场抓到它把 `路由 /system/user/list 未登记权限映射` 折成 `路由 <path> 未登记`——
   权限映射类错误文案整族失去排障价值（过度脱敏同属缺陷，C.9 明写要钉住"不误伤排障必需信息"）。
   改为 **POSIX 分支只认已知文件系统根**（FHS + macOS + 容器惯例 `app/data/workspace/…`），
   并机械核对与 `PERM_ROUTE_TABLE` 全部路由首段**零交集**；已知残留（非 FHS 自定义挂载根）
   如实写进测试与注释，不假装没有。
3. §一.5 错误契约：`data_rule_handler::{save, remove}` 手搓 `{"code":200,"msg":"ok"}` 改
   `AjaxResult`（新增 `DataRuleSavedVo{rule_id}` 保住 `data.ruleId` 契约，F101 实测仍取到）；
   **新锁多抓出一处未立案的同类**——`upload_chunk_handler::chunk_abort` 同样手搓且返回
   `Result<Json<serde_json::Value>>`，一并改为 `AjaxResult<()>`；`sso_handler::client_logo`
   六处裸 `StatusCode::*.into_response()` 统一走该函数内已有的 OIDC 错误形状
   （HTTP 状态逐处不变 ⇒ `<img>` 回落首字母头像的判据不受影响），新增 i18n 键
   `error.sso.logo_unavailable` / `logo_proxy_failed` 双语齐备（i18n 双向锁覆盖）。
4. §一.6 档位显示分裂：`masked()` 的 `backend_mode` 由出厂快照改为
   `effective_backend_mode()`；锁 `test_switch_backend_chain` 新 4b 支写库改档后断言回显跟随，
   **变异证伪**：把该行退回 `startup_backend_mode` ⇒ 该支立刻红
   （`backendMode:"local"` vs 期望 `"s3"`），证明此前那句"回显应为生效档位"的注释是**空头支票**。
5. §一.16 取数投影：立案只写通知群发一条，新锁一跑抓到 **10 处**
   （notice / `sys_pat.find_usernames` / global_search / dashboard 趋势 / scim_service 列表 /
   scim_group_service ×4 / sys_flow_service 审批人解析）。全部改列投影；
   `scim_service` 为此引入 `ScimUserFields`（渲染 SCIM 资源真需要的六列）+ `From<&Model>`，
   避免"投影版与整行版两套装配逻辑"；`scim_group_service` 的成员存在性判定下推 SQL 时
   **补了 `DelFlag IS NULL` 分支**——`del_flag` 可空，SQL 的 `<> '2'` 会把 NULL 行漏掉，
   而原内存判定把 NULL 视为存活，不补就是行为漂移。

**新增 7 把锁**（`handler::api_contract_guard.rs`）：真实码 3 把（handler 无手搓契约体 /
`sys_user` 取行必投影 / 折叠判据只允许"一处实现 + 一处刻意独立的出口探针"）+
行为 1 把（错误体真的折叠路径，含 URL/端口/路由模板不误伤的对照组）+
控制组 3 把（合成违规必须转红）。**控制组又抓回我扫描器自身的一个 bug**：
初版遇到 `.count(` 就 `break`，会把同文件后面的未投影取行整体吞掉——
判据"返回 0"于是可能是"看不见"而不是"没有"，与 §3.9/§3.10 同族（工具自身缺陷伪装成绿灯）。

**门禁与链路复跑**：lib **1454 → 1466**、`-p governance` 16、clippy `-D warnings` 干净、
`cargo fmt`、`RUSTDOCFLAGS=-D warnings cargo doc` 干净（又一次抓回我写的 `Self::` intra-doc
链接——同类错误第二次，见轮 26 凭证）；e2e 受影响链路实测：
`--feature=98,101` **21/21**、`--feature=4,7,21,33,42,75,92,95,97` **86/86**（EXIT=0，
报告 JSON `failed:0`），后端日志窗口零 ERROR/WARN，e2e 残留自清理正常。

### 3.12 B4 下半落地：出站指标族补全 + 「假跳板死面」根除（轮 28）

**出站指标（AGENTS B.4）**：`record_outbound` / `OutboundGuard` 口径在 b72 已建立，但**只覆盖了一半的出网点**——
扫描器 `outbound_metrics_guard.rs` 以"外部依赖构造点"为锚（`ClientBuilder`/`Client::new`/`reqwest` 请求行等
七类形态）在全仓实测出 **19 处**，逐条登记 `Disposition`（本函数记 / 同文件记 / 由调用方记，双向对账：
未登记的出网点 ⇒ 红，登记了却没记结局 ⇒ 同样红）。本批补上 8 处此前无人管的出站面：
`acme`（含熔断跳过仍计 `rejected`，否则"被自己挡掉的调用"在指标上等于没发生）、`outbox`、`upload_scan`、
`sso_logo`、`ai_config_test`、`ip_geo:p3terx` / `ip_geo:maxmind`（两条实现分桶，不合并成 `ip_geo`）、
`http_debug`（一次 execute 一条出站事件）。分桶口径沿 b72 三条铁律：按**故障面**而非代码归属。

**「假跳板死面」是同一批的另一半**——写了但永不执行的代码，与"规则永不执行的 garde"是同一缺陷族：

| 死面 | 形状 | 处置 |
|---|---|---|
| `http_client_override` 注入钩子 | 字段存在、两处 `= None`，无任何测试注入点 ⇒ 假"可测性" | 删（`dead_face_guard::fake_http_client_injection_hook_must_not_return`） |
| 4 个 `_type_assert` 自检函数 | 只写类型断言、无断言体，看起来"有自检" | 删（`lying_type_assert_stubs_must_not_return`） |
| `SysUserPrefService::can_receive` / `filter_receivable` | 与 `dnd_active` 两套 DND 判据并存，调用点用后者 | 删重复实现，判据收敛到 `dnd_active` 单一入口（`notification_preference_judgment_has_one_entry` + `delivery_paths_consume_the_single_entry`） |
| `assign_role_menus` / `clean_all_oper_logs` / `insert_raw`×2 / `list_embedded_files` | 软删/清理/裸插入等"历史旁路"，现网路径不走 | 删（`removed_raw_inserts_stay_removed`），并清掉 5 处失效 `#[allow(dead_code)]` |
| `UserErasureService.sso_service` | 只为"将来可能"持有的依赖 | 删字段与入参，`state.rs` 构造点同步 |
| `sys_task_service::{update_progress, fail_task}` | **看似死面，实为漏接线** | **接线而非删除**：`sys_oper_log_handler::export` 两条失败路径原本 `return Err` 不走 `fail_task` ⇒ 任务永久卡 `running`（真缺陷，见下） |

**接线过程中抓到的真缺陷**：导出链路的终态登记只覆盖成功路径——`export_oper_logs` 失败或
`export_to_excel_with_fields` 失败时，任务行停在 `running`，工作台上那条任务永远不会结束。
修法是三个出口同一口径：取数失败 / 生成失败 ⇒ `fail_task`（错误文案过 `fold_abs_paths` 后再入库，C.9），
取数成功 ⇒ `update_progress(50/100)`，工作簿生成成功 ⇒ `complete_task`。
**"删掉死代码"与"把死代码接上"是两种相反处置，判据是它承载的业务语义是否还存在**——
`fail_task` 的语义存在且缺调用，删它就是删功能。

**形状锁**：`dead_code_suppressions_are_all_removed` 断言全仓 `#[allow(dead_code)]` **为 0**
（判据用 `contains` 而非 `starts_with`：`}#[allow(dead_code)]` 粘连形态曾绕过初版），
控制组 `scanner_catches_a_synthetic_suppression` 含粘连/行内两种合成违规，
`comment_mention_is_not_a_suppression` 钉住行号（注释里提到该写法不得被当成违规，且行号必须仍是第 4 行）。

### 3.13 B2 落地：请求行上限、garde 死规则、i18n 键解析——同一条"静默失效"链的三个断面（轮 28）

**立案前提先被自己证伪一次**（沿 §七.6 纪律）。SECURITY.md 原句"`UserQueryDto` 未 derive `garde::Validate`
⇒ `phonenumber`/`user_name` **无长度约束**"是两件事的拼接：前半句为真，后半句为假——
`like_escape`（`common/mod.rs:86-98`，W9）早就把所有进入 LIKE 的值截到 100 字符。
为安全起见去给 `UserQueryDto` 补 derive，得到的是一条**不会执行**的规则（见下），所以真正要修的是执行面。

**① 请求行长度上限（原句为真的那一半）**：`DefaultBodyLimit` 只管请求体，实测 59KB 查询串照常 HTTP 200
进业务层。新增 `[server].max_uri_bytes`（默认 **16384**，`0` = 显式回退不设限）+
`middleware::uri_limit::uri_length_guard`，超限 **414 + 统一错误体**，日志**只记长度**（查询串常含
token/验证码，C.9）。层级取舍写在代码注释里：挂在 `locale_middleware` **之内**（错误文案吃到协商后的
locale）、挂在 `request_id_middleware` **之外**（被拒的异常流量不生成 trace_id，属刻意选择）。
判据三条：超长必拒、**8KB 合法对照必须照常 200**、`max_uri_bytes=0` 档同一请求必须回到 200
（`integration_tests/path_param_decode.rs::it_overlong_query_string_is_rejected`）；
默认档余量由单测 `default_limit_has_headroom_over_real_queries` 钉住（最长真实查询串 ×10 ≤ 上限）；
模板/默认值同源由 `test_max_uri_bytes_template_matches_default` 双向钉（模板缺键 ⇒ 红、模板值漂移 ⇒ 红、
**缺键必须落默认档而非 0=不设限** ⇒ 红）。

**② garde 死规则**：`#[derive(Validate)]` + `#[garde(..)]` 写在裸 `Json<>`/`Query<>` 提取的 DTO 上
**不会有任何报错**——derive 照常生成、单测照常绿、接口照常 200，规则只是永不执行。
本批实抓 **5 条**（`AssignAuthRoleDto` 查询面、`BindOauthDto.handoff`、`ReportStatusDto.status`、
`SubStatusDto.status`、`FlowGraphSubmitDto.{flow_code,title}`），后果都不是"提示不美观"而是
**任意长度凭据被拼进 SharedStore 键 / 任意长度状态直接落库**。
`ValidatedQuery<T>` 此前**根本不存在**（只有 JSON 侧有），补齐后连同 `ValidatedJson` 一起接线；
`api_contract_guard::garde_rules_must_be_executed_at_every_extraction_site` 三档放行：
Validated 提取器 / 同函数 `i18n::validate(&binding)` / 转发目标"形参类型即本 DTO **且**实参含本 binding
**且**其函数体校验该形参"。控制组 8 条里最关键的两条是反向的：
⑤ 转发目标校验了**别的**形参 ⇒ 仍须报（否则两跳是免费通行证）；⑥ 形参类型对得上但实参没传本 binding ⇒ 仍须报。
扫描器自身的缺陷也被控制组抓回过一次：初版按"整条签名按顶层逗号拆"找形参，而参数表的 `(` 让所有逗号都落在
depth≥1，一次都拆不开 ⇒ 21 处误报，正是控制组 ④（合法的 service 层校验形态）暴露的。

**③ i18n 键查无文案（本批最有价值的发现）**：`tr!("error.dataRule.*")` **八条全部查不到**——
新键被追加到 `locales/*.yml` 文件末尾，而末尾那一段的顶层节是 `alert:`，真实路径是 `alert.dataRule.*`。
rust_i18n 查不到时**把键名原样返回**，于是：接口照常 400、HTTP 码照常对、
`assert_eq!(err.message, crate::tr!("同一条键"))` 形状的既有单测**两边同时是键名 ⇒ 恒真**，
用户看到的却是 `error.dataRule.name_invalid`。
这条链解释了为什么"消息文案"这一族单测长期是虚锁：**判据与被判据者同源**。
处置：八条键移入 `error:` 节（两份 yml 同步）＋ 删掉 en 侧单边键 `error.websocket.connected`
（代码用的是两段键 `websocket.connected`，en 里那条嵌在 `error:` 下的是孤儿）；
新增两把锁 `every_i18n_key_literal_resolves_in_all_locales` + `locale_files_have_identical_key_sets`
（`fallback = "zh-CN"` 下 en 缺键 ⇒ 英文用户静默收中文，只有**集合相等**能看见）。
扫描口径是**两路并集**，缺一各有盲区：A 路 `tr!("…")` 第一实参（任意段数，本仓有 7 条两段键）、
B 路三段以上点号字面量（覆盖 7 条经 `macro_rules!` 以 `$key` 转发的 `error.ak.*`）。
两段串必须走 A：`"notice.published"` 是 **WebHook 事件名**而不是键，只看形状就会误判——
这是本批唯一一次"新锁先红在自己身上、且红得对"之外的情形（判据必须改，不是把噪声登记成豁免）。

**④ B6 同族收尾**：`Argon2::default()` 的参数由**依赖**决定而 PHC 串自带参数 ⇒
将来默认档被调低时新哈希变弱、旧哈希照常验过、零信号，属**静默降级**。
改为五个显式常量 + 唯一建参点，并加四把锁：常量必须等于当前依赖默认值（钉"不改变现状"，
不是钉"永远 19456"）、新哈希前缀必须带出这三个数、参数本身合法（把 `expect` 变成确定性红灯）、
默认参数产出的哈希在改造后仍验得过（存量不被锁死）；`totp_handler` 的第二处
`Argon2::default()` 改走统一入口（同一实现点，同时补上指标）。
可观测半边新增 `stepby_credential_verify_total{algorithm,outcome}` +
`..._duration_seconds{algorithm}`，`outcome` 刻意区分 `mismatch` 与 `malformed_hash`
（把"存储被截断"混进"密码错误"，暴力尝试告警就看不见它）；延迟基线进 `benches/hot_paths.rs`
第五组 `password_verify`（含 `wrong_password` 一条：错误口令必须与正确口令同耗时，
这是恒定时间比较的**数值证据**而非注释声明）。

## 四、循环轮次
| 轮 | 施工区 | 结论 | 凭证 |
|---|---|---|---|
| 21 | 根仓 `scripts/tenant-audit.mjs` + `scripts/tenant-audit-allow.json`（B5） | 审计器"假 PASS"机理查清并四处堵死；R4 输入腐化改硬失败；R3/R9 判据收紧；19 条 R1 积压逐条定性（1 真缺陷留修代码） | `--full` 候选 38 → 9；`--gate` 无 `--full` 退出 1；`--selftest` SYNTH_OK（10 条双向判据）；`md_table_guard.py` 17 → 0 |
| 22 | 根仓 `scripts/{e2e_assertion_scan,md_table_guard,view_reachability_selftest}.py` + `deploy/scripts/preflight-check.sh` + `.github/workflows/ci.yml`（B5 横向 / T 组"工具自曝"） | 「静默跳过＝假绿」家族总清：preflight 的 `have()` 未定义致**五条发布检查从未执行**；三把扫描器的缺目标/缺基线/缺库分支一律改响亮失败（exit 2）；五把扫描器首次获得 CI/预检载体（新增 `doc-gates` job + preflight §7 + tenant-guard 自检步） | `bash -n` 通过且 §7 两项 OK；`md_table_guard` 89 文件 0 处、四把 selftest 全 SYNTH_OK、`--strict` 0 处；缺失目标实测退出码 2（原本 0/1） |
| 23 | 根仓 `scripts/{md_table_guard,sensitive_route_audit,e2e_assertion_scan}.py`（§3.10）+ b73 §5.2/§5.1 的 a11y 与 ux-compat 两行回填 | 「门禁自己崩了」亚种根除：GBK 控制台下两把扫描器的**结论输出行**抛 `UnicodeEncodeError`（`✅` U+2705 / `✗` U+2717），且两把的 `--selftest` 只打 ASCII 行⇒自检绿、主路径崩；`e2e_assertion_scan` 漏包 stderr，使 §3.9 新加的两条硬失败提示不可读。统一在入口 `reconfigure(utf-8, errors=replace)`。**判据本身一处未改** | 三把扫描器复跑零 `UnicodeEncodeError`：`md_table_guard` EXIT=0 正常打 ✅、零目标 EXIT=2 中文可读、`--selftest` 仍 SYNTH_OK；`sensitive_route_audit` 完整输出 58 敏感面 / 19 档 / **缺口 40** 分桶（EXIT=1 属真实缺口）；a11y **560 PASS / 0 FAIL**（56 路由 × 10）、ux-compat **11/11 PASS** |
| 24 | `stepby-axum`：`common/tenant.rs` + `middleware/permission.rs` + `initialize/{mod,tests}.rs` + `entity/sys_oauth_client.rs` + `migration`（新迁移 `m20261017_000002` + `m20261003_000003` 种子体）+ 根仓 `tier2-filter-matrix-2026-09-25.md`（B3） | 告警规则假入口根除：注册表 12→13（+`monitor:alert:`）、矩阵 27→30（+dataRule / audit-change / oauth-client）、过期实体注释订正。**原设想"把平台专属判定塞进 `common_role_grant_where()`"被实测否决**（治理 ① 的 DELETE 本已含 role 2，加了即重复判据）；顺查抓到更根本的**顺序缺陷**：收回类治理跑在发放类兜底之前 ⇒ 告警兜底每次启动把 `(2, 4110)` 洗回 role 2，注册表形同虚设 ⇒ 治理下移至全部 `ensure_*` 之后并加顺序不变式锁（mod.rs 与 harness 双侧）。另查出 b73 裸授权锁的**双重盲区**（只扫 4 文件 + 看不见 `format!` 模板化形态），改三层判据并把告警种子接入 governance 策略体。新增 8 把锁（反向 3 + 矩阵对账 3 + 顺序 1 + 终态行为 1） | lib **1437 → 1445**（+8）、governance 16 不变、`clippy --all-targets -D warnings` 干净、`cargo fmt` 已跑；终态锁对照组 C 实测"只跑告警兜底则 4110 必在 role 2"（证明锁非空转）；`md_table_guard` 两份文档 0 处 |
| 25 | `stepby-axum`：`migration/src/lib.rs` + 40 份 `now_expr` 副本 + `common/datetime.rs` + `initialize/{menu,schema,tenant,flow,oauth_sso}.rs` + `service/data_rule_service.rs` + `src/initialize/tests.rs` + 根仓 `scripts/db_state_audit.py` + `stepby-vue/tests/e2e/main.mjs`（B1） | 落库时间口径归口成单一事实源：`seed_now_expr()` 三方言统一 UTC 字面量、`common::datetime` 再导出（同一函数对象，不是"两份一样的实现"）；修 `data_rule_service.rs:181` 与 `oauth_sso.rs:635` 两处真离群写入；新增 2 把锁（种子路径硬 0 挂钟 / 落库形态函数窗口判据 + EXEMPT 逐条理由）。**顺带抓到 `db_state_audit` 的静默少报**：`%f` 只吃 1–6 位而 sea-orm 落库是 9 位小数秒 ⇒ 解析失败返回 None ⇒ 未来时间/超期/卡死三类判据一律看不见这些行（实测 6 行未来只报 1 行）；修 `_normalize_fraction` 并为本工具补 `--selftest`（8 条双向） | 纯种子库端到端对照：改前种子 `login_date=2026-10-18 02:38:59` vs 运行 `18:37:19`（+8h 分裂）⇒ 改后 `19:13:55` vs `18:37:19`（同为 UTC，差值是真实写入时刻）；`seed_diff` 两度 PASS 漂移 0 / 豁免 48 / PENDING 0；`db_state_audit --selftest` SYNTH_OK，WARN 由 1 行修正为真实 **5 行**；`cleanupE2eResidue` 补 `sys_data_rule`（实测 158 行 = 1 在册 + 157 e2e 残留，中文在册行零命中）；lib **1445 → 1447**、clippy 干净、fmt 已跑 |
| 26 | `stepby-axum`：`repository/sys_oper_log.rs` + `service/sys_oper_log_service.rs` + `service/oper_log_chain_seed.rs` + `integration_tests/sys_oper_log.rs` + 根仓 `scripts/tenant-audit-allow.json` / `tenant-audit.{json,report.md}` / `scripts/db_state_audit.py` + `AGENTS.md` / `TESTING.md`（B5 收尾） | 修掉 §3.8 待修真缺陷并**顺出同族第二处**：①批量删除先把请求集收敛为授权集再切锚点段，租户子句抽成 `tenant_scope_condition/apply_tenant_scope` 单一事实源（"为哪些行登记锚点"与"删哪些行"不可能漂移）；②**租户档按时间范围清理原先只登记一条整区间锚点，而区间内他租链行幸存** ⇒ `resolve_prev_seed` 的"段内无幸存行"前提被踩破 ⇒ 误报 broken 且 verify 短路后真篡改永久不可见。段切分判据抽成纯函数 `segment_chain_runs`（两条删除路径共用），连续性先用两次 COUNT 判定、只在需要时加载行（平台保留期清理热路径零额外内存、单段行为与改造前逐字段等价）；模块文档把该前提从"天然成立"改为"由登记侧保证" | lib **1447 → 1454**（+1 越权 4 支锁 +1 断段行为锁 +5 纯函数锁，含与 `resolve_prev_seed` 的闭环单锚点反证）；**变异证伪两次**：跳过授权收敛 ⇒ ①红（旧行为实测写出 `anchor(103,103)` 而删除 0 行）；`filter_ids_in_scope` 恒空 ⇒ ②红（证明"恒不删"过不了对照组）；断段修复前行为锁红在 `broken_at_oper_id=Some(2)`，与推导吻合；`tenant-audit --full --gate` 先 FAIL 抓出新三处链视图（R1 2 / R9 1）再逐条定性 ⇒ 候选 **9 → 8**、R1/R9 清零、`--selftest` SYNTH_OK；`clippy --all-targets -D warnings` 干净、`cargo fmt` 已跑、`RUSTDOCFLAGS=-D warnings cargo doc` 干净（顺带抓回一处我写错的 `Self::` intra-doc 链接）；**存量核查**：dev 运行库 270 条锚点逐条比对"区间内含幸存链行"⇒ **0 受损**（历史误登记未落到实数据，无需修数据迁移）；把该判据做成常驻检查：`db_state_audit.check_chain_anchors` + 纯函数 `damaged_anchor_segments` + `--selftest` 由 8 条扩到 **14 条**（含"整段已删不报 / 区间外不报 / 端点自身幸存必须报 / 多条只报受损 / 无序输入仍成立"），实跑 EXIT=0、CRIT 0 |
| 27 | `stepby-axum`：新建 `common/redact.rs` + `common/{mod,error,upload}.rs` + `handler/{health_probes,sso_handler,upload_chunk_handler,data_rule_handler,api_contract_guard(新),mod}` + `service/{upload_config_service,sys_notice_service,scim_service,scim_group_service,global_search_service,dashboard_service,sys_flow_service,sys_pat 仓储}` + `locales/{zh-CN,en-US}.yml` + `integration_tests/{upload_chunk,common_handler}` + 测试注释（B4 上半：§一.4/5/6/16） | 见 §3.11。**§一.4 的立案前提被自己的取证推翻**（`io::Error` Display 不含路径，机械探针 + 101 处 format 错误文案全量 sweep 零命中）⇒ 改为"真残余两处日志面 + 结构性缺口：错误体出口没有折叠"；判据抽成 `common::redact` 单一事实源并加**出口折叠**；POSIX 判据从"任意 ≥3 段"改成"已知文件系统根"（自己的控制组抓到旧判据把 `/system/user/list` 折成 `<path>`，路由类错误文案整族失去排障价值；与 `PERM_ROUTE_TABLE` 路由首段机械核对零交集）；错误契约收口（dataRule 两处 + 锁多抓出的 chunk_abort 一处 + sso client_logo 六处裸状态，HTTP 状态逐处不变）；档位回显改与生效同源；投影判据从立案 1 处扩到实测 **10 处**（含 `ScimUserFields` 与 `DelFlag IS NULL` 语义保真两处判断） | lib **1454 → 1466**（+7 把 `api_contract_guard`：真实码 3 + 出口行为 1（含不误伤对照组）+ 合成违规控制组 3；+4 条 redact 双向判据）；**两处变异证伪**：`masked()` 退回出厂快照 ⇒ `test_switch_backend_chain` 4b 支当场红（`local` vs `s3`）；扫描器初版遇 `.count(` 即 break ⇒ 控制组 ④ 抓到"返回 0 可能是看不见而不是没有"；`clippy --all-targets -D warnings` / `cargo fmt` / `cargo doc -D warnings` 全绿（rustdoc 又抓回一处 `Self::` 误链）；e2e 受影响链路实测 `--feature=98,101` **21/21**、`--feature=4,7,21,33,42,75,92,95,97` **86/86**（EXIT=0、报告 `failed:0`、后端窗口零 ERROR/WARN） |
| 28 | `stepby-axum`（B2 全套 + B4 下半 + B6）+ `stepby-vue`（F1-F6 / T1-T5 / e2e 套件） | B2：`ValidatedQuery` 从无到有并接线，**garde 死规则实抓 5 条**（任意长凭据进存储键 / 任意长状态落库），请求行上限 `[server].max_uri_bytes=16384` + 414 统一体，`rule_value` 500 字上限；**i18n 键解析总锁实抓 8 条错节键 + 1 条双语单边**（`error.dataRule.*` 全部落在 `alert:` 节下，rust_i18n 把键名原样返给用户，而 `assert_eq!(msg, tr!(同键))` 形状的旧单测对此恒真）；B4 下半：出站指标 19 点双向登记（补 8 处无人管出站面）+ 假跳板死面根除（含"接线而非删除"抓到的导出任务永久 `running` 真缺陷）；B6：Argon2 参数显式化（四把锁）+ `stepby_credential_verify_*` 指标族 + `password_verify` 基准（**实测 17.7ms，错误口令同耗时；旧 MD5 1.28µs；而 e2e/dev 后端是 debug 构建 ⇒ 现网 cost_time 3.5s 的缺口被解释**）；T1：确定态判据重写并合并两份重复探针（作用域收到 `.app-main`，改造前空壳/崩页兜底全都记 ✅）；T2/T3：SKIP 分桶，"工具自曝"桶硬判 0 + 棘轮基线 48；T5：每动作请求数分布落盘（只采集）；F5/F6：EP 死选择器清零 + 移动端筛选接线锁（36 页合规 / 0 违规 / 0 空转） | `cargo test --lib` **1502 ✅ / ❌0**（含 integration_tests **281**；轮 30 复跑核正为 **1507**，差 5 条是本行记账时漏计的 B6 凭据族用例，见轮 30）、`-p governance` 16、clippy `--all-targets -D warnings` 0、`cargo fmt --check` 0、`cargo doc -D warnings` 0、`cargo bench --bench hot_paths` 编译并实测、vitest **95 文件 / 1212 例 ✅**、`vue-tsc --noEmit` 0、`eslint .` 0、`tenant-audit --full --gate` PASS（候选 8 全处置）、page-state / capture-kit 两条自检 SYNTH_OK、e2e `--feature=144` **13 判据全 ✅ + EXIT=0**、真机 curl 414 本地化文案含实际上限；待处置见 §九；状态 ✅ 已完成（详见 §3.12/§3.13/§3.14） |
| 29 | 跑批现场（轮 28 的 F144 首轮） | **两条新抓回**：① F144 ③ 段数判据自己写错（把 `split('/')` 开头的空段算进长度，期望 4 段实为 3 段）⇒ 合规实现被恒红，判据改正并写明踩过；② F144 ⑥ 首轮 `提示文案="oauth.oauthBindFailed"` ⇒ **本批刚立的"键查不到就原样返回键名"缺陷，在我自己当天新写的代码上重现**（命名空间应为 `login` 而非 `oauth`），同时暴露产品侧真缺陷：已登录用户绑定失败被 `router.replace('/login')` 静默甩出会话且零解释，改为留在本页给可见原因 + 下一步入口 | F144 复跑 EXIT=0，⑥ 提示文案为逐字中文；`git fsck --dangling` 三仓均无悬挂提交；状态 ✅ |
| 30 | `stepby-axum`：`integration_tests/mod.rs` + `utils/password.rs`；根仓：`.github/workflows/ci.yml` + `AGENTS.md`（测试门禁全景五行）+ `TESTING.md` + 本台账 | 收尾轮，四件事：① **全量复跑首见 2 红**（`path_param_decode` 建连 panic / `sso` 返回 500"缓存服务异常"），隔离单跑恒绿 ⇒ 定性为 Docker Desktop 端口代理在全量 4 线程负载下 PING 超 `cmd_timeout` 的环境抖动，按同函数里既有 FLUSHDB 重试的口径给**建连**也加 3 次重试（真不可达时三次照样 panic，不是把红洗成绿）；② clippy `-D warnings` 的 `assertions_on_constants` 逼出 B6 下限断言的**层级错误**：写成了运行期单测断言，只有跑到那条用例才响，而"常量被调低"是**静默降级**（PHC 前缀跟着常量一起变，看起来仍像"参数在生效"）⇒ 改为 `const _: () = assert!(…)` **编译期钳**，与 AGENTS B.6 结构性不变式同口径；③ **`page-state-selftest.mjs` 此前无载体**（`grep` 三处：ci.yml / preflight / package.json 全零命中）＝按"写了没接线＝没写"，补进根仓 `doc-gates` job；顺手发现该 job 注释里的两笔计数都是错的（"5 把扫描器"实已 6 把、"本 job 跑四把"实际只有三步）⇒ 一并订正；④ 门禁数字全量复跑核正并回写 AGENTS/TESTING（见凭证）| 复跑实测：`cargo test --lib` **1507 passed / 0 failed**（133.18s，单份 lib 测试二进制；其中 `integration_tests::` **281** 条，与逐条 grep 计数互证）、`-p governance` 16、`clippy --all-targets --all-features -D warnings` EXIT=0、`cargo fmt` 已跑；vitest **95 文件 / 1212 例** EXIT=0，`--coverage` All files **语句 69.44 / 分支 63.17 / 函数 55.97 / 行 70.45**（b72 69.30/62.86/55.80/70.33 → 四列齐升）；`main.mjs` 注册表机械复核 **144** 项、`{ id: N, fn: testFeatureN }` 编号 1..144 无空洞；`page-state-selftest` SYNTH_OK（11 条双向）；`md_table_guard` 修掉本台账两处**表内空行**（空行把一张表切成两段，后段首行被当表头 ⇒ "缺分隔行"）后 89 文件 0 处；`e2e_assertion_scan --strict` 0 处；**证伪本批 §五 的立项**：`src/i18n/i18n-keys.test.ts` 这把前端孪生锁**本就存在**，变异探针塞入 `t('oauth.oauthBindFailed')` 后该锁当场红（zh/en 各 2 处缺失，探针文件已删、复跑转绿）⇒ 轮 29 缺陷漏过的真因是"改完文案没即时复跑 vitest"，不是缺锁；状态 ✅ 已完成 |

### 3.14 T1-T5 测试面 + F5/F6（轮 28）

**T1 确定态判据（本轮最重要的一条测试面改造）**：b73 轮 18 的四条判据方向对、**测量对象错**——
`contentRoot` 在整份 `document` 上求可见性（布局外壳恒真），`text` 取 `document.body.innerText`
（导航菜单恒有字）。于是"深链落空 / 路由未匹配 / 内容区空白"照样记 ✅，而这正是上千条
断言共用的地基。改造：**把测量作用域收进路由出口 `.app-main`**（无布局页退到 `body`），
判据 = 未落 ErrorBoundary ∧ 未落 404 容器 ∧ 作用域内无错误 Toast ∧（作用域内业务元素 ≥1 **或**
可见文本 ≥40 字）。两条并列是有意的：iframe 型页面（swagger）、图表页的 `innerText` 可以是 0。
main.mjs 与 deep-e2e.mjs **两份重复实现合并为一个 `page-state.mjs`**（同判据同文件），
并新增 `page-state-selftest.mjs`：11 条合成数据双向判据（5 绿 / 6 红）＋
"探针与判据字段名不得漂移"的自检——这条锁坏掉的方式不是抛错而是悄悄放宽，只能这样证伪。

**T2/T3 SKIP 分桶**：`catch ⇒ recordSkip('探针/导航自身异常')` 的形状等于给 harness 发
"永久免死金牌"——工具坏了，套件永远 `❌0`。现在按 reason 分两桶：
**工具自曝桶（探针/导航/断言工具/evaluate/harness 关键字）必须为 0，否则退出码 1 并逐条打明细**；
业务跳过桶进**棘轮基线**（`deep-e2e-skip-baseline.json`，起点 48 = b72 全量实测），只许降、
收紧走 `--update-skip-baseline`，且**分段跑拒绝写基线**（子集写进去等于放松）。

**T5 每动作请求数**：`capture-kit` 新增 `(动作标签, 方法 归一化端点) → 次数`（数字/UUID → N，
与日志聚合同口径），runner 每轮把分布落盘 `deep-e2e-reqstats.json` 并打 Top8。
本批**只采集不判红**（阈值必须由实测分布定，凭空设阈值是再造一条噪声通道）。

**F5 死选择器 / F6 移动端筛选接线**：EP 2.14 从不输出 `.el-submenu`（`node_modules` 实测
`el-sub-menu__title` 56 处 / `el-submenu` 0 处），6 条恒不命中的选择器全部按真实 DOM 重写；
`views/tool/build/index.vue` 的无作用域全局样式收进 `.build-container`。
F6 的立案写的是"数量对账锁（showSearch 页数 === 接线条数）"，实现换了判据：
**"有 `v-if`/`v-show="showSearch"` 控制点 ∧ 有内联表单 ⇒ 必须 `useMobileFilter(showSearch`"**——
控制点就是 composable 唯一能作用的对象，弹窗/子面板没有控制点自然落在适用面之外，
因此**不需要豁免表也不会误报**（实测 36 页合规 / 0 违规 / 0 空转接线）。
登记口径变更：立案句里的"对账方式"是实现细节，实现找到更强判据时**必须回来订正立案句**，
否则下一轮会照着弱判据重建。

## 五、落地核查

- **链路逐条实跑**：F144（URL 路径段编码 / 深链闸门 / OAuth 确定态 / 页签回落集合）13 判据全绿；B2 请求行上限经真机 `curl` 复核（40KB 查询串 ⇒ HTTP 414 + `{"code":414,"msg":"…16384 字节…"}`，本地化生效且回显实际档位）；轮 30 复跑终值：后端 lib **1507 passed / 0 failed**（其中 `integration_tests::` 281）+ `-p governance` 16、前端 **95 文件 / 1212 例**、clippy `--all-targets --all-features -D warnings` 与 `cargo fmt` / `cargo doc -D warnings` 均 EXIT=0。
- **未在本轮复跑（遗留到下一轮，不得当作已验）**：e2e 主套件全量分段（144 项，本轮只复跑 F144 + 静态门禁）、deep-e2e 全量（1053 条 / 48 SKIP 是 **b72 判据**下的存量数，本轮把确定态判据收紧后未复跑，两个数在复跑前不得引用）、a11y 560、ux-compat 11、seed_diff、`sensitive_route_audit` 的 **40 条档位缺口**。T1 把"确定态"判据收紧后，这四项必须整批复跑再回填基线。
- **前端 i18n 键（本条在轮 30 被自己证伪，保留原文痕迹以免下批照抄错判据）**：原记"前端缺同款锁，列为下一轮第一优先"——**不成立**。`src/i18n/i18n-keys.test.ts` 早已存在且做两件事（扫全部 `.vue/.ts` 的 `t('a.b')` 字面量键断言 zh/en 均已定义 + zh/en 叶子键集合相等）。轮 30 变异取证：临时写入 `src/views/__i18n_probe.ts` 引用 `t('oauth.oauthBindFailed')` ⇒ 该锁当场红（`缺失 zh-CN(2)` / `缺失 en-US(2)`），删探针后转绿。所以轮 29 那处缺陷漏过的原因不是"缺锁"，而是**批次内改完文案没即时复跑 vitest**（攒到收尾才跑，中间被 e2e 现场先看见）。真正的待办因此是流程纪律：**动过 `t()` 键或 locales 目录就立刻跑 vitest**，不是再建第三把锁。
- **环境侧已吸收的抖动（不得当成已通过）**：`build_isolated_state` 的 Redis **建连**重试（与既有 FLUSHDB 重试同口径）。这是把 Docker Desktop 端口代理的瞬时超时与"真不可达"分开，红绿语义不变；若某轮三次仍红，那是 Redis 真坏，应查环境而非放宽判据。

## 六、文档矩阵

- `SECURITY.md`：LIKE/请求行条目按实测订正（原句把"缺 derive"与"无长度约束"混为一谈，`like_escape` 的 100 字兜底早已存在）＋ 新增"garde 死规则 / i18n 键查无文案"条目；`docs/optimization/topic-ai-nl2sql-final-2026-09-23.md` §9.3 的 0-1 / 0-7 标注"批七十四已落地"。
- `AGENTS.md`：D.11 基准组数四 → 五（并新增"必须把实测耗时写进注释"）；测试门禁全景按轮 30 复跑值刷新五行——main.mjs **144 项**（+F144 说明）、deep-e2e 加"1053/48 是 b72 判据存量，本批未复跑"+SKIP 分桶/棘轮/reqstats 退出码口径、后端 lib **1507**（integration **281**）+governance 16 与四族新锁、vitest **95·1212** + 覆盖率 69.44/63.17/55.97/70.45 与两套新守卫、常驻扫描器五把 → **六把**（⑥页状态判据自检）并把 CI 载体写成 ①④⑤⑥。
- `.github/workflows/ci.yml`：`doc-gates` job 增加 `node page-state-selftest.mjs` 一步（此前该自检**无任何载体**）；顺手订正该 job 头注释的两笔错数（扫描器 5 把 → 6 把、"本 job 只跑不依赖运行库的四把"与实际步数不符 → 改为明列四把并注 `--selftest` 先于本体）。
- `TESTING.md`：前端 95 文件 / 1212 例、覆盖率四列 69.44/63.17/55.97/70.45、两套新守卫与 b74 后端锁数一并回填。
- `config/config.toml.example`：`[server].max_uri_bytes` 含注释、默认档与 0=回退口径，并由 `test_max_uri_bytes_template_matches_default` 双向钉住。
- 本台账：§3.12 / §3.13 / §3.14 + 轮 28 / 29 行。

## 七、方法论沉淀


<!-- 实施期回填 -->

## 六、文档矩阵

<!-- 实施期回填 -->

## 七、方法论沉淀

1. **门禁的"输出出口"属于判据的一部分**。一条打不出来的红等于没有红：崩溃既不是 PASS
   也不是 FAIL，而是**没有结论**。所有扫描器入口统一 `reconfigure(utf-8, errors=replace)`，
   且不得假设运行者控制台是 UTF-8（Windows GBK 为默认，本批实证两处）。
2. **自检必须与主路径共用输出形态**。只验判据逻辑、不验"结果怎么打出来"的自检，
   会长期停在"主路径崩 / 自检绿"的状态。与此前"虚锁自检"（注入合成违规证明门禁不是虚锁）
   是同一条纪律的两个方向：双向覆盖**判据**，同时还要覆盖**报告出口**。
3. **同一母题要横向扫完，不能抓到一处就收工**。§3.9 的"静默跳过＝假绿"与 §3.10 的
   "崩溃＝没有结论"都是"门禁给出的信号与真实状态不符"，第二处正是复跑第一处修法时撞到的；
   修一处后应立即按同一判据全量复扫（本轮把五把扫描器 + preflight 全跑了一遍才见底）。
4. **注释里写的"前提"必须由代码路径保证，否则它就是缺陷的藏身处**。轮 26 的断段缺陷之所以
   存在数批不被发现，是因为 `oper_log_chain_seed.rs` §1 判定把"锚点段内不含幸存链行"写成了
   括注式事实（"连续区间删除，幸存行不可能落在段内"）——它对平台档（窗口=链前缀）成立，
   对租户档（窗口被 `tenant_scope` 裁剪）不成立。**读起来像"证明"的注释，实际是"未登记的假设"**；
   凡判据依赖前提，就要①在注释写明由哪个函数/哪把锁保证，②把保证做成判据（本次抽成
   `segment_chain_runs` 两条路径共用），③给前提的反例形态留一条会红的锁（单锚点反证）。
   同源教训：`"锚点段与 DELETE 同源"` 此前只存在于注释（"注释声称有矩阵↔台账对账锁、实际不存在"
   是同一条纪律的另一例，见轮 24）。
5. **"删除被正确挡住"不等于"没有副作用"**。B5 的第一处缺陷恰是这种：DELETE 带租户谓词、
   0 行受影响，看上去安全；但编排里**先算边界、再切段、后登记**的那几步用的是请求集，
   于是"删不动"变成了"照样留痕"。审查删除/回收类接口时，判据应是"**这次调用写了什么**"，
   不是"**这次调用删了几行**"。
6. **立案句里的"事实"必须是测过的，不是推出来的**。§一.4 写"`io::Error` 的 Display 含路径"
   是从 b73 那一次真实泄露（storage 后端自己 `format!` 了路径）**归纳**出来的，跳过了一次
   直接实验；一个 20 行的独立探针就推翻了它。凡立项句里出现"某库/某类型的输出含 X"这类
   **关于第三方行为**的断言，立案前先跑探针，或先在全仓做关键词 sweep 做量级对账
   （本次：101 处 format 型错误文案、与路径关键词同行 0 处）。订正要写进原句而不是另开小节，
   否则下一轮会照着错句施工。
7. **控制组要覆盖"工具自身的逻辑"，不只是覆盖判据的两向**。轮 27 两处真缺陷都由控制组抓回，
   而正向用例都过：① 投影扫描器遇 `.count(` 即 `break`，使"返回 0"可能是"看不见"而不是
   "没有"；② 折叠判据按"任意 ≥3 段 POSIX 路径"会把 `/system/user/list` 一起折掉，
   即"过度脱敏"。合成违规必须转红、合法输入必须照常通过——**后者才是"工具没坏"的证据**，
   只写前者等于给工具发了张空转许可证（与 §3.9"静默跳过＝假绿"同族）。

## 八、悬挂提交分析

三仓 `git fsck --dangling` 实测**均无悬挂提交**（根仓 / `stepby-axum` / `stepby-vue` 输出为空），
因此本批不需要合并处理。轮 30 收尾时重新取证，并把"空输出"钉成可证伪结论：

- **非零探针（同一条命令必须能报出东西）**：在临时仓库（`_scratch/fsck_probe/`，探针后即删）
  `git commit-tree` 造一条无引用提交 ⇒ `git fsck --dangling` 如实打出
  `dangling commit c0cfa0f3503d53e2eede59a01c4ad6654d3a596b`（并附 `notice: No default references`）。
  命令与判据都工作，三仓的空输出才是"确实没有"的证据，而不是"检查失效"。
- **HEAD 可读性探针**：取证时根 `e5ab384` / axum `c9464b3` / vue `f7145a3`；根仓收尾提交落为
  `32ec58d`（本台账无法在提交前写下自己的哈希，故两处都记，下批按 `git log -1` 复核即可）。
- **反向对照**：b73 轮 20 同一条命令曾在 axum 抓到过悬挂对象，说明本仓历史上确实出现过该形态，
  "本批为 0"不是先验假设。

## 九、Git 收尾

顺序：`stepby-axum` → `stepby-vue` → 根仓 gitlink + 文档。**均不 push**（根仓无 remote，
两个子仓 push 需另行明示）。

- `stepby-axum` `c9464b3`：B2/B4/B6 + i18n 族 + uri_limit + 凭据指标/基准 + Redis 建连重试（65 文件）。
- `stepby-vue` `f7145a3`：F1-F6 + T1-T5 + F144 + OAuth 绑定失败留页（30 文件）。
- 根仓 `32ec58d`：本台账（§3.12-§3.14 + 轮 27-30 + §五/§六/§八/§九）+ `AGENTS.md` 门禁五行 + `TESTING.md`
  前后端数字 + `SECURITY.md` 两条订正 + `ci.yml`（page-state 自检接线）+ `graphify-out` + 两个 gitlink。
- **两处不属于本批、因此刻意未提交的工作树改动**（发现时即核实为旁支，不做覆盖或删除）：
  `stepby-vue/src/assets/logo/logo.svg`（被改写）与未跟踪的 `stepby-logo.miora` /
  `stepby-logo_assets/*.png` / `src/assets/logo/logo-monochrome.svg`（图标生成产物）。
  本批没人改过 logo，交由作者自行处置。根仓另有 b73 遗留的 `_b73_*.py` / `_probe_post.xlsx`
  未跟踪脚本，同样未纳入本批提交。

