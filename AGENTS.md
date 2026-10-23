## 项目定位（最高优先级，所有优化/修复都必须遵守）

本项目是**开源的中后台管理系统**（Rust 后端 `stepby-axum` + Vue 前端 `stepby-vue`），定位 **「大而全」**：
能力要齐备，让使用者**自己选择或配置**。**不得**为了"安全""省事"或"收益低"把功能整块砍掉——开源用户会 fork，砍掉等于没做。

落地准则：

1. **能力全备、默认安全**：高危能力默认关，用配置显式开；默认值 = 现状（"关闭态即安全态"）。
2. **三层开关收敛**：平台 `config`（能开什么）→ 租户套餐能力位 / `sys_tenant_package.features`（这个租户能开什么）→ 角色授权（这个人能用什么）。只在菜单层放开会产生"菜单可见但请求 403"的**假入口**。
3. **开关取"模式"而非裸 bool**：如 `off | view_only | full`、`auto | always | never`、`single | leader | all`。
4. **放开必有守卫**：服务层守卫 + 行级 `tenant_scope` + 复用 `is_grantable_perm` / `TENANT_FILTER_MATRIX` 单一事实源；并配"关闭态安全"的**可证伪单测**。
5. **能力矩阵文档化**：维护《能力 × 默认值 × 风险 × 开启前置》矩阵（`deploy/README.md` + 优化台账）。
6. 原判"不进本仓"的项改为"**提供集成点/开关**"（如 ACME 输出证书需求清单 + webhook 钩子；NL2SQL 做成可插拔 provider，默认关）。

## 全局铁律（2026-10-08 福哥明示，最高优先级）

**任何新功能、新模块、新接口，设计与实现时必须同时考虑以下两条，缺一不得动工**：

1. **多租户**：`tenant_scope` 过滤语义（租户操作者仅见本租户 + 平台代管目标）、租户隔离边界（数据归属谁的租户）、平台专属判定（`PLATFORM_ONLY_PERM_PREFIXES` / `tenant_id = 0` 门控）是否需要、如何收敛。**"先读后派生写"的编排里，读侧与写侧必须共用同一租户谓词**（b74 B5 实测两例：删除请求集未先收敛成授权集 ⇒ 租户删 0 行却给他租行写下防篡改锚点；租户档时间范围清理只登记一条整区间锚点 ⇒ 区间内他租幸存链行让 verify 用错种子、误报 broken 后短路使真篡改永久不可见）。**派生记录（锚点/摘要/统计）的成立前提要么由代码路径保证、要么由锁钉住，不得只在注释里声明"天然成立"**。
2. **权限**：perm 键发放（`sys_menu.perms` 种子 + initialize 幂等兜底）、`PERM_ROUTE_TABLE` 契约（每键 ⊆ 菜单 perms）、`PROTECTED_ROUTES` 测试清单、前端 `checkPermi` 判定（禁裸 `permissions.includes()`，不识别超管 `*:*:*`）、租户/平台可见性差异（菜单剪除 vs perms 发放解耦）、**角色默认授权判据必须单一事实源**（b73）：`governance::COMMON_ROLE_*` 是唯一判据，任何新增菜单的**写权限按钮**都不得习惯性发放给 `common`（`role_id=2`）——需发放的必须进 `COMMON_ROLE_WRITE_EXCEPTIONS` 并带理由（作用域限本人 / 受能力位默认 off 封顶），兜底一律走 `common_role_grant_select_body`（DB 侧套策略子句，禁止裸 `VALUES (2, id)`）；回收类语句只允许挂在一次性迁移（窄撤销），**禁止挂启动兜底**（会反复摧毁管理员授权）。
   - **例外与顺序不变式（b74 轮 24）**：`ensure_tenant_role_menu_governance` 的 ① 收回是**能力位感知的治理**（只剔"平台专属且未被套餐解锁"的面），与上面禁止的"裸回收兜底"不同类，它是既有机制。**但其调用位置受不变式约束：收回必须晚于任何发放 `sys_role_menu` 的 `ensure_*` 兜底**——否则先删后补，平台专属菜单每次启动被洗回 `role_id=2`（它是新建租户管理员的菜单模板源），注册表与治理同时形同虚设（b74 实证：登记 `monitor:alert:` 后按原序跑完 initialize，4110 仍在 role 2）。**新增任何发菜单的兜底，一律排在治理调用之前**；由 `initialize::tests::governance_runs_after_all_menu_granting_fallbacks` 同时钉 `mod.rs` 与测试 harness 双侧（只判集合不判顺序 ⇒ 测试序与生产序可静默相反）。
   - **字符串形状锁看不见 `format!` 模板**：裸授权写成 `VALUES ({role_id}, {id})` 时源码里没有字面 `(2`，任何按字面匹配的锁都抓不到（b74 实测此为裸授权锁的盲区）。判据须**真调用种子体函数、检查它吐出的语句文本**；测试 harness 自称"按 `run()` 原始顺序"时，顺序必须由锁校验而非注释声明。

立项评审第一问："**多租户和权限呢？**"——答不出即回到设计阶段。（反例参照：批次十九归档下载端点的平台专属收口。）

## 工程硬基线（发布就绪 · 对标 Rust 企业级标杆，写新代码/新接口时必须遵守）

> 只列会**改变未来编码行为**的强制规则；通用工程实践不在 AGENTS.md 展开，详见 `deploy/README.md §7` 与 `docs/`。

### A. 架构与资源（对标 Stalwart / Meilisearch / Vector）

1. **共享态全抽象（SharedStore 双档，已落地）**：token、session、验证码、密码版本、租户运行时键、分布式锁、幂等等**共享态存储不得硬编码 Redis**——统一走 `src/shared_store/mod.rs` 的 `SharedStore` trait（语义建模：`auth_gate_check` / `revoke_session` / `revoke_all_for_user` 等），`[cache].mode = auto|local|redis` 切换。`local` 档 = 业务同库纯 SQL 承载（零配置单文件启动）；`redis` 档 = Redis 承载 + S1 安全态低频写双写 DB 权威层 + 启动回填（档位切换无缝）。**新加任何共享态用途必须先归入 trait 方法集，禁止直接 `redis.clone()` 裸调用**（唯二例外：`rate_limit` 的 Lua 浮点令牌桶经 `state.redis_conn: Option` 独立通道、`db::init_redis` 构造层）。安全分级（丢失→复活=必须持久化 DB；丢失→失效=可短期态）见 `docs/optimization/ZERO-DEPENDENCY-DEPLOYMENT-PLAN-2026-10-01.md`。
2. **资源硬上限 + 背压**：新增**耗时/重资源入口**（批量、导出、推理、大文件上传、报表计算）默认带并发上限（`Semaphore`）+ 队列满返回 429/503，禁止无界并发导致 OOM；沿用 `fail-closed`（限流/信号量不可用时拒绝而非放行）。**取拒绝还是排队，取决于"能否重来"**：人类可重来的请求（AI 推理 `/ai/chat`+`/ai/replay` 共用 `ai/gate.rs::inference_gate`，`[ai].max_concurrency` 默认 4、闸满立即 **429 + Retry-After + `error.ai.busy`**）⇒ **拒绝**；不可重放的出站事实（WebHook 投递，16 permits）⇒ **排队**；同一个 Semaphore 语义在两处相反，**改动前读两处注释，不得"统一"**。上限类配置刻意取启动只读（不读 `sys.*` 热键）——热改后闸门仍是首次建闸值，会出现"管理端显示 8、实际 4"的行为分裂（C.7）。
3. **配置版本化**：`config.toml` 顶层保留 `config_version`；新增/改名配置段须在 `config.toml.example` 注明**兼容口径与迁移方式**（沿用既有 fail-safe 回落 + fail-closed 拒绝 + 启动 WARN 告警的三态）。禁止无迁移的键名静默替换。

### B. 组件契约（对标 Pingora / Vector / TiKV）

4. **组件级 metrics 内建**：新增中间件、外部依赖组件（缓存/存储/邮件/AI provider/对象存储）必须自带 Prometheus 指标（请求量/耗时/错误率），接入 `observability::metrics`；不得只依赖全局 metrics。对标 Pingora 每个过滤器自带指标。**b72 已落地统一口径**：出站族 `stepby_outbound_requests_total{component,outcome}` + `_duration_seconds{component}`（`record_outbound`，outcome ∈ `ok|error|timeout|rejected|panic`）；**多 `?` 出口的函数用 RAII `OutboundGuard::start("组件名")`**（手写计数在 5 条失败出口里必漏 4 条）；后台任务结局记 `bg:<label>`、探活记 `probe:<name>`。**标签按"故障面"分桶而非按代码归属**：`oauth_token`/`oauth_userinfo` 拆开、`storage:<kind>:<op>` 带 op（否则"list 慢 save 快"被平均掉）、`webhook` 排除审计写失败（否则 DB 抖动冒充出站故障）——**口径失真比缺指标更糟**。同一接口的多实现（local/s3 后端）用**构造点装饰器**（`TracedBackend`）而非改实现或改调用点。
5. **外部依赖健康检查**：新增外部依赖必须实现健康检查并接入 `/health` 聚合（启动检查 + 运行时探活）；不得只在启动时连一次就假定永久可用。对标 Vector 每组件独立 health check。**b72 已落地**：`[health].external_probes = off|basic`（**默认 off = 现状**，off 档响应体与改造前逐字段等价并有契约锁），探活实现集中在 `src/handler/health_probes.rs`（`BASIC_PROBES` + `probe_inner` 分派；新增依赖 = 新增一个探针分支，未实现名返回 `Err` 而非 `unreachable!`）。**探针三条铁律**：① 不改公开端点默认行为（新字段 `skip_serializing_if`）② 不打爆依赖（超时 clamp 200..=10000ms + 结果缓存 + **轮次互斥**同轮只真探一次 + 零副作用：SMTP 只 handshake、AI 只 `GET /models`、webhook 只数库不投递）③ 不误杀实例（可选依赖未配置 ⇒ `SKIPPED`，聚合仅 `DOWN > DEGRADED > UP`，SKIPPED 中性）；detail 必须过 `sanitize_detail()`（C.9 同源脱敏）。**翻档须在 `integration_tests/mod.rs` 的 `configure` 内声明并已在钳制表登记**（开关规范⑧）。
6. **异步任务统一范式**：新增异步任务（定时任务、消息重试、后台批处理）必须带**超时 + 重试上限 + 失败审计**，禁止 fire-and-forget 无追踪（出站领域事件/ACME webhook 是设计取舍的例外，须显式注释说明）。对标 TiKV 所有异步任务统一超时重试范式。**b72 已落地**：一次性后台任务统一走 `src/common/background.rs::spawn_tracked(label, budget, metrics, fut)` = 超时 + `AssertUnwindSafe(...).catch_unwind()` + 失败留痕 + `bg:<label>` 指标；轻量 DB 写用 `LIGHT_DB_BUDGET`（与 `oper_log`/`permission` 同源一个常量）。**本层刻意不重试**（重试策略属业务语义：幂等/退避/上限各不同）；**长驻循环（WS 读写环、调度器主循环、投递 worker）不套外层超时**——对它们"超时"= 砍断合法长任务，属语义倒置，由 `fail_closed_guard::background_spawn_tasks_are_guarded_or_explicitly_exempted` 的 EXEMPT 表逐条带理由登记。**新增裸 `tokio::spawn` 会被该形状锁与扫描器 `spawn_unguarded` 双双拦下**（窗口止于下一个 spawn，防隔壁任务洗白）。**b73 追加"周期任务必须能自愈错过窗口"**：固定在每日某时刻的 cron 类任务，其"漏跑补偿"不能作为运维约定，必须做成代码路径——执行成功写 SharedStore 时间标记，启动时按标记（缺失/不可解析/超阈值）判定补跑，**读标记失败一律按"需要补跑"处理**（幂等删除无害，漏跑才会无限积压：dev 库实测超期 30529 行）；多副本共库经 `set_nx_ex` 抢占键收敛到单实例；阈值之间的结构不变式（补跑阈值 < 周期、标记 TTL > 阈值）用 `const _: () = assert!(…)` **编译期**钳住而非只写测试；该开关属"部署态开关"，必须在 `integration_tests/mod.rs` 的 `build_isolated_app` 基线钳制登记（规范⑧）。参考 `scheduler/mod.rs::catch_up_retention_if_stale`。

### C. 接口与安全（对标 Vaultwarden / 企业级合规）

7. **配置归类明确**：新增配置项必须明确归类——运行时热加载（`sys_config` 表，管理端可改即生效）vs 启动时只读（`config.toml`，改后需重启）；不得新增"两边都能改但行为不一致"的配置。
8. **错误响应契约统一**：新增接口错误必须遵循统一契约（`body.code` + `body.msg` + HTTP 状态码映射，受 `[server].http_status_convention` 控制）；不得自定义错误格式或裸返回字符串。
9. **日志脱敏强制**：新增 `tracing` 日志输出时，敏感字段（密码/密钥/token/PII/身份证/手机号/**文件系统绝对路径**）必须脱敏或不打印；`oper_log` 已有 10 字段脱敏口径，新增审计字段须复用同一脱敏函数，不得各写各的。**判据是"未认证者能从这条字符串推断出什么"，不是"这算不算敏感字段"**（b73 实证：`/health` 挂在 `router/public.rs` 是**免鉴权**端点，其外部探活 `detail` 曾原样带出 `D:\...\uploads\file`，把部署目录结构交给未认证访问者——此前脱敏口径只覆盖密码/token/PII，没人想到路径）。落法取双层：源头只报 `file_name()` + `sanitize_detail()` 折叠绝对路径，且边界口径必须**同时**钉住"不误伤排障必需信息"（URL 与端口、单段 API 片段）。**机器遥测通道不写操作日志**（b69）：telemetry/report 类高频机器通道（如 `/monitor/frontendError/report` 前端错误批量上报，已有 `sys_frontend_error` 专属存储与审计面）写入 oper_log 会把操作审计刷成遥测流水（实证 97/100 淹没真实失败信号）；排除用精确路径枚举，不用前缀通配（防误伤业务写接口）。
10. **敏感操作独立限流**：密码修改、密钥轮换、用户删除/匿名化、备份恢复等敏感操作，必须有**独立于全局限流的速率限制**和审计，防止暴力攻击；对标 Vaultwarden 敏感操作独立防护。**b72 已落地**：档位单一事实源 = `src/initialize/rate_limit.rs::SENSITIVE_LIMIT_TIERS`（19 条，`ensure_sensitive_rate_limit_tiers` 幂等播种、只补缺失 `route_pattern` 不覆盖管理员调过的值）；**新增敏感写端点必须在此登记一条**，且 `route_pattern` 必须是 axum 路由模板（`{id}` 形态）——写成真实路径会静默失配回落 `*`，三条形状锁（⊆ router 注册表 / 严格紧于全局默认 / 占位符形态）会当场红。**分桶口径**：命中自有档位的走路由级桶（`rate_limit_route_bucket_key`），回落全局的走 (租户,IP) 共享桶——混用会导致敏感档打满即饿死全站（b72 F71 实证）。

### D. 性能与构建（对标所有标杆）

11. **性能基线**：新增 hot path（高 QPS 接口、核心算法）须附 `criterion` bench，登记到 `benches/hot_paths.rs`（**已是真实基准**，当前五组：`masking` / `ak_sign` / `sort` / `webhook_legacy_events` / `password_verify`（b74 B6：Argon2id 校验 17.7ms、旧 MD5 1.28µs、错误口令同耗时＝恒定时间比较的数值证据），覆盖面与**实测基线数字**见该文件顶部注释；**新增基准必须同时把实测耗时写进注释**——没有基线数字的 bench 只能看不能判，下次变慢 3 倍无人知晓。运行必须精确选中目标：`cargo bench --bench hot_paths`（裸 `cargo bench` 会把参数透传给 lib 单测而报 `Unrecognized option`，b70 实证）；快速一轮用 `-- --measurement-time 1`；报告在 `target/criterion/report/index.html`。发布前跑 `deploy/scripts/preflight-check.sh --strict` 并按 `deploy/README.md §7` 核对清单。
12. **unsafe 最小化**：新增 `unsafe` 必须隔离在独立模块（如 FFI/底层 IO）+ 注释安全契约 + 单测，业务层禁止 unsafe；保持 rustls / 无原生 OpenSSL 依赖的构建姿态。

## graphify

This project has a knowledge graph at graphify-out/ with god nodes, community structure, and cross-file relationships.

When the user types `/graphify`, use the installed graphify skill or instructions before doing anything else.

## 开关类能力设计规范（强制，2026-10-05 固化）

新增/修改任何"开关"（config.toml 段、sys_config 运行时键、能力位 `[features]`、套餐 features）时，必须逐条对照本规范。铁律来源：能力位注册表（`governance/src/lib.rs`）既有约定 + 假入口专项治理（方案 §5.15-§5.17）实践沉淀。

1. **默认值 = 现状 = 关闭态即安全态**：新开关缺省值必须等价于"功能不存在"，存量部署零行为变化。bool 默认值逐个想清楚（不能依赖 derive Default 的盲值，如 `[tenant].management` 手工实现 Default=true 并注释理由）。
2. **多档取「模式」而非裸 bool**：为将来扩档留路（`off/view_only/full`、`auto/always/never`）。档位必须**安全单调**（下标越大越开放），非法取值一律回落默认档并打 WARN（fail-safe，拒绝静默失效）。
   - **「有序档位」与「无序值域」是两个字段，不得复用**（b86 收 b85 N-2）：`governance::Item.modes` 承载的是开放度序（`converge` 取 `min(rank)`、`default_mode` 必须等于首项），而主题名、方言名这类取值之间**没有开放度序**却仍然有合法集合——它们登记在 `Item.value_domain`，由 `service::sys_config_service::ensure_value_writable` 在 add / edit / `set_platform_value` 三条写路径统一校验（值域外 ⇒ 400，文案逐条列全合法值）。判据方向与 `is_known_mode` **刻意相反**：值域只约束注册表登记过的键，未登记键（租户自建 `tenant_private` 业务配置）一律放行——把 fail-closed 用在这里等于砍掉"租户自定义参数"这项既有能力。
   - **`Coverage::Free` 参数项的合法取值必须同时被两侧消费**：服务端 `value_domain` + 前端唯一事实源（如 `stepby-vue/src/utils/sideTheme.ts` 的 `SIDE_THEME_OPTIONS`）。跨语言常量必然漂移，所以**对账由 e2e 在真浏览器里执行**（改平台值 → 侧栏 class 必须变），不是靠扫描器比对两份文本。
3. **API 侧守卫是安全边界**：关闭态必须显式拒绝（403 = 功能被管理性关闭 / 404 = 能力不存在 / 401 = 凭据无效），拒绝语义按"对外暴露多少信息"选择；i18n 明确提示（含恢复指引）。禁止只做前端隐藏而不做服务端守卫。
4. **菜单树联动（getRouters 单一出口）**：API 关闭 ⇒ 对应菜单/路由分支同步剪除（`prune_*_menus` 系纯函数，get_routers 接线），消除"菜单可见但请求 403/404"假入口。判定按**节点自身 perms**，不按子树整剪（子树可能挂着他能力下放项的 F 按钮）；空目录一并清理（区分"目录"与"叶子"，叶子必须保留）。
5. **前端入口单点判定范式**：后端算好布尔随 `getInfo`（`showXxx`）/`captchaImage`（`xxxEEnabled`）下发，前端**只消费不推断**、缺字段 fail-safe 为 false（宁可不显示）。禁止前端自行推断开关状态（判定口径散落两处必然漂移）。
6. **能力位三层收敛**：平台 `[features]` 是天花板（Ceiling），租户套餐只能收窄，角色授权做最后一层；平台专属下放项 perms 在 `PLATFORM_ONLY_PERM_PREFIXES` 登记 + governance `unlocked` 清单逐条解锁（禁止前缀通配）。能力位关闭时的**存量授权回收**只在套餐变更触发——展示层由 getRouters 剪除兜底，数据层启动期收敛须先做影响面分析再立项（涉及删除 sys_role_menu 行）。
7. **perms 发放与展示解耦**：getRouters 剪除只影响导航可见性，`get_permissions_by_user_id` 的 perms 集合独立计算——剪菜单不得影响按钮权限发放（反之 perms 集合含失效项可容忍，入口已不可达）。
8. **新增开关检查清单（七项全查）**：①服务端守卫+拒绝语义 ②菜单树剪除 ③getInfo/登录面布场下发 ④前端 v-if 消费（页签用 v-if 非 v-show，防 EP 渲染触发请求）⑤缓存失效面（perm cache / config cache）⑥配置模板与注释同步（config.toml 模板 + settings.rs 文档）⑦测试：纯函数单测 + 关闭态集成/e2e 断言。⑧**测试基线钳制登记**：新增"部署态开关段"（config.toml 中运维可改、改变测试语义的段，如 `[tenant]`/`[sso]`/`[pat]`/`[ui]`）必须在 `integration_tests/mod.rs` 的 `build_isolated_state_with` 登记钳制为 Default 基线（部署态漂移不得污染测试结果，实证见方案 §5.20）；用例需翻档时在钳制之后的 `configure` 闭包内显式声明，禁止依赖进程级 `set_var`（污染并行测试）。

## 前端样式规范（样式优先级，强制）

写前端样式时按以下**优先级顺序**选择实现方式，前一档能满足就不得用后一档：

1. **组件自带属性/样式**：优先用 Element Plus 组件 props（`type` / `size` / `effect` / `closable` 等）与其自带样式变量，能配置出效果就不写样式。
2. **TailwindCSS 工具类**：布局、间距、颜色、边框、状态类一律用 Tailwind（含任意值语法，如 `text-[var(--el-color-primary)]`、`pb-[var(--safe-bottom)]`、动态状态用 `:class` 切换工具类）。
3. **自定义 SCSS（豁免）**：仅当 ① 需覆盖第三方组件**深层 DOM 结构**（无法在 EP 内部节点挂类，如 `.el-table__cell`、`.el-form-item__label`）② keyframes/复杂动画 ③ 样式变量与主题系统联动（`.dark` 级联）时才允许；且必须：限定明确作用域（移动端样式限定 `.app-wrapper.mobile` 或对应档位）、注释说明为何豁免、禁止散落无作用域的全局样式。

移动端 UX 规范（页面原型分类/标准布局/审查打分表）：见 `docs/optimization/MOBILE-UX-GUIDELINES.md`。

## 前端外部输入归一规范（强制，2026-10-17 批七十三固化）

URL 参数/查询串是**用户可任意伪造的输入**，与表单同权处理。三条判据（缺一即"看似修好实则把畸形往后送"）：

1. **禁裸 `Number(route.params.x)` / `Number(route.query.x)`**：IEEE754 对超长数字串**不抛错**而是折成
   `1.11e+99`，畸形深链因此被"洗白"成一个看起来合法的出网请求（真机取证
   `GET /system/user/authRole/1.111111111111111e+99` → 后端 `400 Invalid URL`）。
   统一改走 `utils/validate.ts::toPositiveInt`（`^\d{1,15}$` + `Number.isSafeInteger` 双闸，
   非法返回 0 ⇒ 调用方以 0 判"不发请求"）。形状锁：`src/utils/routeParamNumber.guard.test.ts`
   全 src 扫裸 `Number(route.` 必须为 0 处（含"扫描器自身必须能抓到合成违规"的控制组）。
2. **URL 注入查询对象必须"往返无损"才接受**：`useCrudTable.restoreQueryFromUrl` 里数值型键的判据是
   `String(Number(v)) === v.trim()`——挡掉 `007 / 1e99 / 100 位串`，但 `0`、负数、`1.5` 仍按字面注入；
   页面自身 `syncUrlQuery` 写出的值必然往返无损，故正常深链与刷新恢复不受影响。
   **"顺手把非法值也当合法"和"为安全把合法值也挡掉"都是缺陷**。
3. **闸门类修复的 e2e 判据必须三侧**：①畸形入参 ⇒ 请求**不得出网** + 页面落确定态；
   ②**对照组**（合法但不存在的 ID）⇒ 必须**照常出网**且路径尾为该 ID；
   ③**交互确实发生**（b79）⇒ "请求数=0"必须 AND "这次点击真的落地"（返回点击策略而非布尔，
   遮罩/禁用/定位漂移都能让 `click().catch(()=>{})` 假装成功）——否则同一判据同时被"闸门生效"
   与"按钮失灵"两种相反状态满足，后者是**绿**的，比红更难发现。
   只写①，实现可以是"这个入口永远不发请求"——与 §测试门禁全景 里"回归锁必须变异证伪 + 对照组真受约束"同源。
   ④**批量接口看响应体**（b79）：本项目把批量语义刻意做成"整体 200 + 逐项结果"
   （`POST /monitor/online/batchLogout` ⇒ `{code:200,data:{successCount,failed:[{tokenHash,code,msg}]}}`，
   `stepby-axum/src/handler/monitor_online_handler.rs:599-606`），撤不掉的会话只出现在 `data.failed` 里
   ⇒ HTTP≥400 / `body.code` / Toast 三层可以同时全绿。判据 `capture-kit::detectPartialFailure`：
   **只读写请求的 2xx JSON 体**（保住"成功请求读体会拖慢全量"的原约束，超 20000 字符不解析），
   且判据做窄不做宽——读接口带 `failed`、空数组、无 `data`、非 JSON、`code≠200` 一律**必须不报**
   （误报会把真信号淹成噪声，同 b69 `oper_log` 被遥测刷成流水）；两套件按"模块 / 端点 / 形态 / 所属动作"
   枚举 + 逐条对账，不单独判红。该接口改前在两套件里**零断言**，现由 `deep-e2e` 87.23 补 8 条契约判据
   （含"撤销前 200 / 撤销后 401"前后配对、"幸存会话不得连坐"、码值逐条对账）。
   ⑤同一轮盘出的候选缺口"HTTP 200 但 `body.code` 是失败码"经查**不是缺口**：`legacy` 档把
   `400/401/403/404/409/422/429/500/503` 全映射成同名真实状态码（`src/common/http_status.rs:118-131`），
   且全仓 `src/` 无任何非标准失败码 ⇒ 不为不可能发生的场景加通道（那还要白付一次全量读体的成本）。
   **盘捕获面的正确问法是"这一族失败谁看得见"，不是"还缺哪些通道"**——前者能给出否定结论，后者只会膨胀。
   **捕获面也要按"这一族失败谁看得见"逐层盘**（b79）：批量接口的失败只写在响应体里
   （`POST /monitor/online/batchLogout` ⇒ `{code:200,data:{successCount,failed:[{code,msg}]}}`，
   `monitor_online_handler.rs:599-606`），HTTP≥400 / `body.code` / Toast 三层可以同时全绿 ⇒
   新增 `capture-kit::detectPartialFailure`（**只读写请求的 2xx JSON 体**，保住"成功请求读体拖慢全量"
   的原约束；判据做窄不做宽：读接口带 `failed`、空数组、无 `data`、非 JSON、`code≠200`、超长体
   一律不报），两套件按"模块 / 端点 / 形态 / 所属动作"枚举 + 逐条对账，不单独判红。
   同轮盘出的另一候选缺口"HTTP 200 但 `body.code` 是失败码"经查**不是缺口**——`legacy` 档把
   `400/401/403/404/409/422/429/500/503` 全映射成同名真实状态码（`http_status.rs:118-131`）且全仓
   无非标准失败码 ⇒ 不为不可能发生的场景加通道（那还要白付一次全量读体的成本）。
   参考 `main.mjs` F117、`deep-e2e.mjs` M32 的 32.3/32.4/32.4b、M87 的 `realClick()` + `gotoPage()`
   （取证 `RUN-RECIPE §3.60.1`：首访 Tour 遮罩 `pointer-events-auto` 吞掉过 8 条用例的点击）。
4. **表单校验必须走 `utils/formValidate::validateForm`**（b79 P1）：EP 零参 `validate()` 失败时返回
   **被拒绝的 Promise**，`await ref.value?.validate()` 裸写在点击处理器里会让拒绝逸出 ⇒
   ErrorBoundary 接管并把整张表单卸载（用户看到"点了确定，表单没了，什么都没保存"）。
   形状锁 `src/utils/formValidate.guard.test.ts` 全 src 扫"空实参 `.validate()` 且同语句无 `.catch(`"，
   含合成违规 + 已接线站点反查 + "拒绝确实逸出"的活体对照（真机证据：流程待办提交空单，
   console `[ErrorBoundary] … #runtime-6` = `COMPONENT_EVENT_HANDLER`）。

## 测试门禁全景（2026-10-12 固化，改动后必跑口径详见 stepby-vue/tests/e2e/RUN-RECIPE.md）

> **先证明"测的是谁"，再证明"测出什么"**（条数不写在这里——每条都来自某一批的实测踩坑，新增直接追加编号）：
> ① 任何浏览器级验证前必须核对 :8080 监听进程的**镜像路径属于本仓当前构建**——恢复期在
> `C:\stepby-restore` 里编的 debug 服务占着 8080 时，整套 e2e 测的是另一棵树的代码却毫无提示；
> `stepby-axum/start-backend.mjs` 已把该判据内置（异产物 `[FATAL]` + 退出码 1，`--allow-remote` 才放行）。
> **同一件事在产物新鲜度上是第二条腿，且必须同一形状落地**（b82 实证）：`:8080` 内嵌服务的是
> `stepby-axum/frontend-dist/`，实测该目录停在 06:37 的构建，而两个视图属 07:27 的提交 ⇒ 上一批"改动后
> 复跑"的 UI 判据加载的是改动**之前**的包，而**没有任何判据**能发现（后端有镜像路径判据，前端这一侧是空的）。
> 现由 `stepby-vue/tests/e2e/build-freshness.mjs` 两道 fail-closed 闸补上：①`src/**`（排除单测与
> `src/types/api/generated/**`，两者不进包）有文件比产物 `index.html` 新 ⇒ `[FATAL] 产物陈旧` + EXIT=2；
> ②被测 URL 的入口 chunk 字节数必须等于磁盘产物（比哈希不下 5.8 MB，"服务的是另一棵树"这一支同样要拦）。
> 预检接在 `deep-e2e` / `main` / `a11y-full` / `action-inventory` 的启动路径上，自检 8 组双向进
> `run-gates.py`（`freshsynth`）与 `ci.yml` 的 `doc-gates`。**判据落地的完整形态是"每次跑批自己证明一遍"，
> 不是"收口时人工核对一次"**。
> ② 判据/门禁脚本的**默认输入必须从脚本位置反推本仓根**，不得写死任何副本树；且**判据源缺失必须
> 响亮失败**（返回哨兵条目或非零退出），不得返回空集合让 gate 打 OK——"没跑"与"跑了且干净"必须可区分
> （本批清出 5 处指向过期树的默认路径，其中 `helm_nginx_conf_render_check.py` 的"两边逐行等价"判据
> 两处都取旧树时**恒成立**）。
> ③ **UI 判据的"定位器"与"复原期望值"两处最容易自欺**（2026-10-20 批七十九固化，配方见
> `stepby-vue/tests/e2e/RUN-RECIPE.md §3.60.4-3.60.6`）：判据要读的那个属性**正是被点击改变的那个**时，
> 不得拿它当选择器（EP 树表折叠态只隐藏不卸载子行 ⇒ `[aria-label="展开当前行"]:visible` 的第二跳指向
> 另一个按钮，实测 `可见行 9→32`；收起方向该选择器一个不剩 ⇒ 点击直接失败）——改按 `tbody` 内 DOM 序位
> 锁同一节点；"再点一次回到基线"的期望值必须是**点击前采集的实测值**（`exp2 === exp0`），不是硬编码终态
> （收起方向复原后 `aria-expanded` 本就是 `true`，硬编码 `'false'` 必然假红）。成对文案禁链式 `replace`
> （`'展开当前行'.replace('展开','收起').replace('收起','展开')` 第二步把刚换好的词又换回去）。
> 同批还把"收引导遮罩"从"进页面时一次"改成"**每次按下前**重做 + 普通点击失败即重收再试"——
> 遮罩在数据加载后才挂，而 peek 300ms 的旧写法构成时序竞态（同码两轮跑出 `落地=click` 全绿 与
> `落地=force` 且状态纹丝不动）；`force` 按坐标点会把"打在遮挡物上没反应"记成一次成功点击，属假绿。
> ④ **判据自身不得与环境耦合**（2026-10-20 批七十九固化，配方见 RUN-RECIPE §3.60.7）：瞬时元素
> （骨架屏/Toast/遮罩）写成"导航后看一眼"的软断言，其结论由网络快慢决定，而这类 SKIP 会喂给
> "只许降"的棘轮 ⇒ 门禁绿红可被环境决定。检测法是 `node tests/e2e/deep-verdict-diff.mjs <两轮全量日志>`
> （同产物两轮的逐条 verdict 差集；本批 1210 条里唯一翻转的就是骨架屏）。修法一律是**构造该状态**
> （`page.route` 按住响应造出加载态，并反向断"放行后必消失"），不是放宽基线；构造不出来就注入故障，
> 仍不得留"看一眼"式软断言。
> 这一族的**第三个断面长在测试框架给用例的时间上**（2026-10-23 批八十八固化，台账 b88 §12）：整跑门禁时
> `vitest` 有 5 条报 `Error: Test timed out in 5000ms.`，而这四个文件隔离复跑 **34 条全绿**（7.81s）——
> 用 `--reporter=json` 取 **vitest 自己给的 duration**（不是我的表），最重一条
> "刀口自证：每个被扫文件末尾插入一条合成违规" = **4281ms**，与默认 5000ms **只差 1.17 倍**，
> 而同轮整批耗时 636s → **1059s**（同一棵树、同一台机器）⇒ 负载膨胀是实测事实。没有任何断言依赖耗时，
> 但结论依赖机器忙不忙，这仍然是"门禁绿红可被环境决定"。修的是 `stepby-vue/vitest.config.ts` 的
> `testTimeout = 30_000`（≈ 隔离最重的 7 倍），**`retries` 保持默认 0**（不把红洗成"重试之后绿"），
> 且必须改**全局默认值**而不是给报出来的那几条开小灶：本轮连一条 1000ms 都不到的 `permission` ① 也一起超时，
> 说明是整条 worker 被拖慢 ⇒ **只给失败的用例加超时，等于把同一风险留给下一条还没被测到的用例**
> （与 ⑥"只修报错那一条"同族在预算面上的形状；注释里写那四个实测数，不写"5s 太短"这种无从证伪的话）。
> ⑤ **棘轮的"只许降"必须由写入守住**（同批固化，见 RUN-RECIPE §3.61）：三个收紧入口
> （`--update-skip-baseline` / `action-inventory --update-baseline` / `collect-warnings --update-baseline`）
> 原本都**无条件落盘**——比较只写在 `--gate` 那一路。要点是**退出码不撤回已经写出去的文件**：
> 退步轮判红只活在这次终端，下一轮读的是被抬高后的新天花板。收紧入口一律"先比后写"，且比较式与
> `--gate` **共用同一份纯函数**（`skipRatchet` / `ratchetRegressions` / `makeChecks`），非数值一律
> fail-closed（`NaN > 容差` 恒 false，"取不到数"不得读成"没有退步"）。
> ⑥ **自检只期望抛错，等于没测**（2026-10-20 批七十九固化，见 RUN-RECIPE §3.64/§3.65）：`endpoint-coverage` 的"路由条数低于下限必须抛错"这条反脆弱用例上线后一直绿，
> 而实现写的是 `re.entries(text)`——`RegExp` 根本没有 `.entries`，于是**每个文件都抛**、一条路由也没解析出来过，判据却"全绿"（真跑一次才对账出来）。
> 反脆弱用例必须配一条**期望成功**的正控（数出条数、验跨行写法、验过滤方向），否则"永远失败"的实现比"永远成功"更容易蒙过自检。
> 同一形状在数据审计里是另一副面孔："盲区不得报 X"的否定面必须先证明 X 那行**真的在夹具库里**（本批实测：期望值加了、`INSERT` 忘了落盘 ⇒ 该用例空跑恒绿），
> 所以 `test-data-audit.mjs` 内置 `SYNTH_PRESENCE` 十三条实弹核对，每条"不得报"都有一个"条件确实成立"的前置。
> ⑦ **覆盖面判据必须并服务端权威留痕，并集不是替换**（同批）：只用 `deep-e2e` 客户端数据集判"写端点未触达"，
> 会把 `PUT /system/user` 这类**主套件天天打、deep-e2e 不打**的端点报成盲区（实测单源基线 197 条里 161 条"未触达"，相当比例是这一类误报）
> ⇒ 第二路取 `sys_oper_log` 的 `DISTINCT (request_method, oper_url)` 按**窗口**过滤并入；窗口必填（无窗口 = "谁打过都算覆盖"），
> 基线里必须记 `sources`，源集合不一致时 `--gate` **拒绝比对**（拿两源结果对一源基线会白赚一个更低的数字——那是换判据，不是变好）；
> 机器遥测通道按 b69 纪律不写 oper_log（`/monitor/frontendError/report` 等），所以客户端那一路永远得留着——两路是**并集**而非替换。
> ⑧ **汇总器自己也必须 fail-closed**（同批）：`run-gates.py` 打印用 `{0:PASS,1:FAIL,2:UNRUN}.get(rc, f"FAIL({rc})")`，
> 计数却写 `rc == EXIT_FAIL` ⇒ **clippy 退出 101 时标签写着 FAIL(101)、汇总把它算进 PASS**（实测打 `PASS 31 / FAIL 2`，
> 被点名的只有 fmt 与 mdtable，而 clippy 当时是真的编译失败）。同 `NaN > 容差` 恒 false、`Number(null) === 0` 一族：
> **"取不到分类"被读成"没有失败"**。修法是三态归一（`0 ⇒ pass`、`2 ⇒ unrun`、**其余一律 fail**）且**标签与计数同源**
> （`gate_state` / `gate_label` / `overall_exit` 三个纯函数），配 `--selftest` 11 条双向（含 101/127/负信号与两条正控），
> 已接 `ci.yml` 的 `doc-gates`；变异证伪实测：把兜底改回原口径 ⇒ 六条同时红、EXIT=1。
> 收口期凡是引用过"汇总 PASS/FAIL 计数"的结论都要逐条回数 `--- <name> EXIT=<rc> ---` 复核一次
> （b79 实测本轮只有 1 条被洗：`EXIT=0` 30 / `EXIT=1` 2 / `EXIT=101` 1）。
> ⑨ **闸的顺序也是判据**（同批）：`endpoint-coverage` 的**口径闸**（源集合 / 窗口 / 基线形状）必须排在
> **"内容缺失闸"**（未登记理由 / 未覆盖清单）之前。写反时报出来的不是"你旗标用错了"，而是 25 条"没登记理由"——
> 而那 25 条正是服务端已证明打过、只因旗标不同而不在单源集合里的端点；**照着提示改就会把事实签成与判据一致**，
> 之后恒绿。凡是"缺失类"报错，都要在文案里带上当前口径（用了哪个源、哪个窗口、基线记的什么）。
> ⑩ **基线必须与产生它的那一轮同批重生成——"同口径"不等于"同断面"**（2026-10-21 批八十二固化）：
> `endpoint-coverage` 的 `--gate` 钉住了源集合与窗口形状，却没钉住"基线窗口 == 本轮数据集窗口"，
> 于是基线停在 `04:59–05:45`、数据集是 `18:44–19:36` 时，差集算的是**两个时间断面的库**。
> 实测后果不是假绿而是**记大欠账**：18 条 `kind=todo` 里 17 条在那 8 小时内已被 M88/main 真打过
> （回库 `sys_oper_log` 逐条坐实），台账据此写下"18 条待补"，下一批就会去已覆盖的端点上重复造判据，
> 真正的 5 条缺口混在里面看不出来。与 b74 轮 25 的"静默少报"方向相反、成因相同：
> **判据读的是自己的旧断面，而不是事实**。修法一律是加闸而不是刷新数字：
> `assertFreshBaseline` 在 `--gate` 且窗口由数据集自证时要求逐字符相等，否则 `[FATAL]` EXIT=2；
> 显式 `--since/--until` 的历史对账不受该闸约束（断面不同正是目的）。
> 同批把"ℹ 提示类输出"也接了出口：`--retire-stale` 真正把"本轮已打过"的登记删掉并留痕，
> 因为**只打提示、没有动作通道的信号，等于没判**（b79 ⑨ 的纪律对提示同样成立）。
> 推论：**扫描器的目标面必须跟着用例的迁移面走**——`e2e_assertion_scan.py` 原先硬编码 5 个入口文件，
> 而 b81 起用例往 `tests/e2e/modules/*.mjs` 迁，迁走的 32+29 个记录点整体不受恒真断言扫描；
> 扩面当天就抓回 b81 自己引入的字面 `true` 断言（棘轮基线 0 已被破掉）。
> ⑪ **不可分段的长套件必须"脱离进程树"启动，通知的退出码不是结论**（2026-10-21 批八十二固化，
> 并**订正**本表 deep-e2e 行里 b72 那句"单段超 10 分钟被系统转后台时，前台等待完成通知后读整份日志"）：
> 实测两轮全量都被外力打断。第二轮 node 进程整个消失在 M24 的登录行之后，四条取证方向一致——
> 日志里没有 JS 栈、没有 `FATAL ERROR:`（stdout/stderr 同一文件），Windows 应用日志里没有
> node.exe/chrome.exe 的 WER 事件，进程表里两者一个都不在，而外层 shell 记的是
> `DEEP_FULL2_EXIT=127`（既不是 0 也不是崩溃码 ⇒ 外部 `TerminateProcess`）。
> 期间后台通知**两次提前**报 `completed (exit code 0)`——那个 0 是命令末尾 `echo` 的退出码。
> ⇒ 结论：**40–60 分钟尺度上的后台任务本身会被回收**，不能假设"通知=进程还活着"。
> 落法是 `stepby-vue/tests/e2e/run-detached.mjs`：`detached`+`unref`+stdio→日志文件，启动器立刻返回
> （外层是个短命令，不受回收影响），等待用 `--wait=<pidfile>` 只探进程在不在。
> 工具自带三条判据：`--log` 目标**必须不存在**（追加写会把上一轮正文留在原地，"读整份日志"读到两轮拼接）；
> 必须有 `--` 分隔符（少了它 `slice(sep+1)` 会把启动器自己的 argv 再启动一遍——实测真的递归起来了）；
> PID 文件缺失/非数字 ⇒ EXIT=2，超时 ⇒ 1，**"进程没了"⇒ 0 也只是"可以去读日志"，不是"通过了"**。
> ⑫ **证据通道自己也是判据对象；变异必须改在"被真正执行的那份文件"上**（2026-10-21 批八十二固化）：
> 上面那个启动器上线后，六段主套件仍留下一枚归不了因的 `EXIT=1`——根因是 `supervise()` 把
> `fs.openSync` 的**文件句柄**当子进程 stdio，MSYS `sh` 写这种句柄**不报错也写不进去**，`echo` 作为
> 内建命令直接把写失败变成自己的退出码；node 孙进程是原生 Win32 程序所以照常落盘，症状因此是分裂的：
> 1263 条断言一条不少、六条 `SEG … EXIT=` 凭证一条没有、`.exit` 记成 1。改走 pipe 后由
> `run-detached.mjs --selftest`（12 条双向，`rdsynth` / `ci.yml` 双载体）钉住"包装层自己打的行也必须进日志"
> 与"退出码忠实"。同族三条：① **载荷里不要 `| tail`**——`cargo doc … | tail -4; echo EXIT=$?`
> 取到的是 `tail` 的码，实测 cargo doc 真失败（101）而凭证行写着 `EXIT=0`；② **不启浏览器的入口
> 一律免凭据**（`--update-skip-baseline-from=` 被 `test-config.mjs` 的 import 期 fail-fast 挡死过，
> 免凭据的判据是"是否需要浏览器"，不按旗标名枚举）；③ **旗标的前提变量必须在旗标自己那条路径上算出来**
> （`--retire-stale` 要求 `comparable`，而该标志原先只在 `--gate`/`--update-baseline` 分支里赋值 ⇒
> 退役通道 100% 被拒，报的还是一句把人往错方向支使的话；与 ⑩ 的登记通道死代码同族，第三次）。
> **方法论自曝**：本批头三次变异是 `cp x.mjs _mut.mjs` 改副本——**全绿**，差点据此写下"自检抓不住"。
> 真因是 `start()` 固定 `spawn(process.execPath, [HERE/'run-detached.mjs', …])`，副本委托回原件、
> 变异的那份代码从未执行。凡自带"spawn 自己"入口的脚本，变异必须落在被真正执行的那份文件上，
> 并断言改动确实写进去了（`MUT_APPLIED` 式），还原后用 `diff -q` 确认逐字节一致。
> ⑬ **扫描器的"刀口"只能落在代码上，不得被注释文本决定；且必须有"输入没坏"的实测断言**（同批）：
> `common/prod_scan.rs` 的 `strip_test_code` 原先是 `text.find("#[cfg(test)]")` 一刀切——在**整份原文**上
> 找字面量，然后才剔注释。于是为了过 rustdoc 门禁而写进模块文档的一句 `` `#[cfg(test)]` 用例 ``
> 把该文件第 29 行之后 170 余行生产码**从采集面删干净**，两把出站指标锁报的是
> "登记表条目已腐化（登记 2 处 / 实测 0 处）"，把人往"删条目"方向支使，实际坏的是它自己的输入。
> 全仓实测有 **11 个文件**在注释里写着这个字面量（`src/common/mod.rs:25` 也在其中）。
> 修法是 `cut_at_test_attr()`：逐行推进（`split_inclusive('\n')` 保证 CRLF 下偏移逐字节精确），
> 跳过 `//` / `/*` / `*` 开头的行，只在真属性处切。自检除合成双向外，必须有一条**真实文件断言**
> （`real_files_keep_their_production_body`：`outbound_client.rs` 的生产视图要数得到 `pub fn build_with(`
> 与恰好 2 处 `Client::builder(`）——"锁的输入非空且形状对"与"锁的结论对"是两件事。
> 同批把既有限制也钉成断言：刀口取"第一个属性"，故同文件靠后的属性会挡掉其后的生产声明
> （`src/common/mod.rs` 第 26 行之后 9 条 `pub mod` 不在默认口径视野内）；改这一口径会同时动十余把锁的输入，
> 属另立批次影响面，登记为台账 b82 §15 N-23，由 `first_attribute_wins_limitation_is_pinned` 保证"改它必先红"。
> ⑭ **"这次点击到底落没落地"必须是运行时事实通道，不是写法约束**（2026-10-21 批八十三固化）：
> 两套件约 200 处 `click(...).catch(() => {})`，每一次吞掉的正是这一条；而后续断言常读"请求条数=0"
> 或"状态未变"，于是**"按钮失灵"与"闸门生效"两种相反状态同时判绿**（AGENTS 前端归一规范 §3.③
> 立的正是这一族）。此前只有禁 `force: true` 的静态守卫——那是"写法"，换个写法就绕过去，
> 而"点了没反应"照样能写成合规代码。落法是 `capture-kit.mjs` 的取证通道：补丁打在
> `_Frame.prototype`（实测 Locator 点击族全部经它落地；**只此一处**——`_Locator.prototype` 同打会
> 每条记两遍，`check()` 内层再调 `click()` 又翻一倍）+ `_ElementHandle.prototype`（实测
> `handle.click` **不**经 Frame，必须单独一面）；每轮跑批由 `probeClickChannel` 自证三条面各记 1 条，
> 并让"补丁条数 === 方法数 × 2"与结论同判——**"一条都没采"与"零失败"在数据集里逐字节同形**，
> 没有这道闸就是假绿。判据 `click-failure-audit.mjs` 只对"**未被后续同键成功救回**"那一桶零容忍
> （`realClick` 的既定流程就是"普通点击失败 → 收遮罩 → 再点一次"，第一次失败是设计内），
> DOM 兜底真 dispatch 成功用 `markClickLanded` 标救回。上线第一次真跑就抓回 deep-e2e M1 两处缺陷：
> ① `clickButton` 被排在"已经用 DOM 点过之后"⇒ 对话框早开着，真点击必然被模态遮罩挡住空等 6s；
> ② **`markClickLanded` 被写进 `page.evaluate` 回调里**——那是浏览器上下文，Node 侧函数不存在，
> `target.click()` 之后立刻抛 `ReferenceError`，又被同链 `.catch(() => {})` 吞掉 ⇒ 用例结论对、
> 证据链坏。**收口轮主套件断面又抓回一处更隐蔽的同一族**：`main.mjs` F52 用户管理 UI 新增点
> `itemByLabel('归属部门').locator('input')`，Playwright 日志是 `locator resolved to
> <input readonly class="el-select__input">` + `2 × waiting for element to be visible`——
> EP 2.x 的展开热区是 `.el-select__wrapper`（同文件 1340 行就写着这条，另外 6 处站点都照写了，
> F52 是漏改的第 6 处），两处 `.catch(()=>{})` 吞掉后**部门与角色从来没有被选中**，
> 而 `UI 新增提交成功` 照样 ✅（这两项非必填 ⇒ "提交成功"对它们的约束恰好是零）。
> 由此定第二条：**表单类点击判据必须判到"值落到 model 上"（回显对账），不能只判"点击返回成功"**——
> `click()` 成功只证明事件派发了；EP 里"点了但不落 model"至少有三条真实路径（多选点回、
> `is-disabled` 选项——本仓角色选项首项**可能**就是禁用项，故选择器要写 `:not(.is-disabled)`、
> tree-select 懒加载子层），这三种情况下后续"提交成功"仍然全绿，只有回显能区分。由此新增一把静态守卫 `src/utils/e2eBrowserBoundary.guard.test.ts`：**浏览器回调里
> 不得引用本文件的 import 绑定**（由构造方式保证它们在浏览器里不存在 ⇒ 零误报空间），
> 三种"同名不是引用"的形状（`.join()` 方法、`{ path: x }` 对象键、`window?.log`）必须不报，
> 而简写 `{ path }` 必须报——放宽到把简写也放过等于把规则关掉。掩码器与 force 守卫**共用**
> `src/utils/e2eSuiteScanKit.ts`（两份实现必漂，同 `dataset-window.mjs` 那条纪律）。
> ⑮ **承诺过的旗标、写过的字段、台账里那句"未开工"，都必须有自己的生效路径**（同批）：
> 四类"照常绿"的静默无效通道在同一批里被同一把扫描器抓出——`deep-e2e --domain=` 从未实现
> （值写进 `CONFIG.domainFilter` 而全树无人读）、`main.mjs CONFIG.mergeOnly` 是死字段、
> 两份审计脚本"用法注释写了 `--gate` 但代码从不读"、`backend-log-audit` 里第二条永远走不到的
> `--selftest` 派发。载体是 `scripts/e2e_flag_discipline.py`（R1 调用本文件那行承诺的旗标必须有读点 /
> R2 `CONFIG.x` 写点必须全树有读处 / R3 每脚本至多一条 `--selftest` 派发），**判据口径本身也要防误报**：
> R1 只看"同一行同时含 `node` 与本文件 basename"（否则帮助模块里引用入口旗标的说明行会被算成它自己
> 承诺了 6 条），R1/R2 的读点集合一律全树反查。而**"旗标有读点、但那条读点在当前组合下走不到"
> 这一型不静态判**（控制流可达性，判它要么误报一片要么写成一堆特例）——落法是各判据脚本自己的
> **组合闸 + 自检正控**：`endpoint-coverage.mjs::migrateChannelCheck`（`--migrate-baseline` 只有配
> `--update-baseline` 才改变行为，单用或配 `--gate` 一律 EXIT=2）+ 其自检 ㉖ 六条双向是这一型的参考实现。
> 同一族的另一面是**入口必须先于任何副作用校参数**：`main.mjs` 原先把解析排在 `ensureB4Clean()` 之后，
> 拼错一个旗标时库已经被改过了。台账侧由 `scripts/n_claim_check.py` 收口：一句"某项未开工"是可证伪
> 断言，证伪材料就在更早（或同一份）台账的 `## … N-x：` 落地章节 / `| N-x | 收口 |` 行里——
> 上线即抓回 b82 的两处（八条里六条早已落地，其中 N-14/N-20 的"收口"字样就在 b79 §10 同一张表里）。
> 配套还有一条纯机械的：`scripts/py_console_discipline.py`（N-11 收口）——Windows 默认 GBK，
> 忘切 UTF-8 的判据脚本会在**第一条中文 print 上抛**，"门禁发现问题"退化成"门禁自己崩了"；
> 这把锁自己第一轮就因刀口太窄（只认 `sys.stdout.reconfigure(`，而仓里常见写法是
> `for stream in (stdout, stderr): stream.reconfigure(...)`）把七把已合规的脚本判成违规，
> 故两种写法都认，并保留"一份含非 ASCII 的脚本都扫不到 ⇒ FATAL"这条反脆弱。
> ⑯ **判据读的必须是"全文与事实"，不是"显示段与名字"；产出侧与采集面同样受这条约束**（同批收口固化，
> 三条都在第一次真跑判据时暴露，而不是在写判据时想到）：
> (a) **匹配读全文、显示才截断**。`click-failure-audit` 的允许表条目带 `messageRe`（窄匹配，防止一条通配
> 吃掉所有形状），而它比的是 `aggregateShapes` 里 `sample.slice(0,160)`——Playwright 的调用日志先印
> `waiting for locator('<120 字符归一选择器>')` 再印原因，实测 `- element is not stable` 落在**第 330 字符**
> ⇒ 任何带 `messageRe` 的条目**结构上永远匹配不上**，判据红在自己的截断上，打印出"未登记 1 类"与
> "登记了但本轮没出现"这对自相矛盾的行。修法是分叉：`msgFull` 保留整段（采集侧本有 600 字符上限）供匹配，
> `sample` 只截给人看；自检 ⑳/⑳b 一对双向钉住"原因在 160 之后必须命中"与"原因确实不在正文里必须不命中"
> （后者防修法退化成"messageRe 一律放行"）。**纪律**：登记条目匹配不上，先怀疑判据读的是哪一段文本，
> 再怀疑形状变了——照字面提示去"放宽正则"就是把判据改掉。
> (b) **落盘与采集面都要锚事实**。AGENTS ② 那条"判据的默认输入必须从脚本位置反推本仓根"只管了**输入**；
> 实测输出侧一样会漂移：`main.mjs` 的 `screenshotDir` 是 `path.resolve('screenshots')`，而 RUN-RECIPE §3
> 教的启动目录是 `tests/e2e`、本批多条命令又从仓根跑 ⇒ **两种启动目录都合法**，主套件的
> `main-clickfails.json` 落 `stepby-vue/screenshots/`、消费方按脚本位置读 `tests/e2e/screenshots/`（这一支
> fail-closed 报了 UNRUN），而 F135 的 `_metrics_5xx_baseline.json` **两棵树各存一份**（10-20 与 10-22），
> 跨轮 delta 于是对着"另一个启动目录那一轮 + 已被替换的后端进程"的累计计数器算，且毫无提示。
> 同族六处一律改锚脚本位置（`main.mjs` / `capture-kit` 的 `shotDir` 默认值 / `deep-e2e` M83 的 `_tmp` /
> `perf-throttle-check` 的 `perf-budget.json` / `validate-phone-redirect` / `diag-pages`），
> 并由新守卫 `src/utils/e2eCwdPath.guard.test.ts` 常驻：扫 `tests/` 下的 `.mjs`（**面大小由守卫自打**，
> `e2e/e2e/run/runner.mjs`，`_tmp`/`screenshots`/`node_modules` 不进面，下限 40），真实树 `process.cwd()`
> 必须 0 处 + 逐文件掩码长度不变式 + **差异法活性**（每个被扫文件末尾插一条合成违规，命中数必须 +1，
> 85/85）+ 反证（注释与字符串里的关键字不算，且反证文本必须真含该关键字）。
> 边界写清：`src/utils/*.guard.test.ts` 不扩——vitest 只有一种启动目录，且拿错根时 `collectMjs` 抛
> `ENOENT` 而非返回空集，不存在"静默读旧树"这一支。变异证伪：往 `diag-pages.mjs` 追加一处
> `process.cwd()` ⇒ `EXIT=1` 点名该行，还原后 `diff -q` 逐字节一致。
> 同一件事在**扫描器的目标面**上是第二条腿：`e2e_assertion_scan.py` 在 b82 补过"用例往 `modules/` 迁"之后
> 仍是**按名字枚举**（5 个入口 + 一个目录），本批实测还有 5 个含 28 个记录点的文件在外面
> （`e2e/run/runner.mjs`、`fieldperm-smoke`、`mlevel-verify`、`page-state`、`deep-verdict-diff`）——
> 补一个目录等于把下一次迁移留给下一个人踩。现改为**由事实派生**：递归 `tests/e2e`，凡出现记录族调用点
> （`record|recordSoft|recordSkip` 后跟 `(`）的 `.mjs` 一律进面；三条反脆弱一律 fail-closed（e2e 目录缺失 /
> 面 `<6` 个文件 / **已知记录点所在文件消失**），另配正控"没在任何清单里出现过的目录必须进面"。
> 真树扫描面 7 → **11 个文件 / 合计 0 处**；变异证伪：往 `SKIP_DIRS` 加 `"nested"` ⇒ `--selftest EXIT=1`。
> 顺带补上这条棘轮缺失的**动作通道**：`run-gates.py` 的 `assertscan` 原先不带任何判定旗标，而该脚本
> plain 模式扫到恒真断言也 `return 0`（只打印），`--baseline` 全仓无载体，可 AGENTS 一直写"棘轮只许降"
> （正是 ⑨"只打提示、没有动作通道=没判"）；现 run-gates 与 `ci.yml` 都跑 `--strict --baseline …`，
> 快照按新面重生成，并让 `--json` 的"扫描面"横幅走 stderr——快照靠 `--json > 文件` 重定向，
> stdout 多一行正文就等于把下次刷新写成坏 JSON。
> (c) **前置条件在这套代码里根本不成立的判据，不是"弱判据"而是每轮产出噪声的负资产**。
> `main.mjs` F3 的注释写着"下载属敏感操作，首启会弹「安全提示」MessageBox，确认后请求才放行"，
> 于是对 `.el-overlay-message-box .el-button--primary` 盲等 8000ms；两句事实证伪：
> `views/system/backup/index.vue:334-344 handleDownload` 直接调 `downloadBackup`（链路里根本没有确认步骤），
> 而本仓 `.el-overlay-message-box` 只由 `store/modules/user.ts:201/213/225`（强改密 / 初始口令 / 口令过期）
> 在登录与 getInfo 时弹出 ⇒ 这 8 秒每轮必然超时，并每轮在点击失败台账留一条归不了因的 unrecovered。
> **按"允许表逐条带理由"的纪律走下去，下一步就是给一个不可能发生的分支编理由登记掉**；
> 所以"登记加一条"之前必须先问"这个形状可能成立吗"，答案是不能时正确动作是**改判据形状**
> （改成分支探测，两支都判测量值），而不是加豁免。
> ⑰ **生成物的陈旧性只能判语义，不能判字节**（2026-10-22 批八十五固化，台账 b85 §17）：
> `config_parity_scan.py --emit-schema` 每行一项，而 `cargo fmt` 把能放进 100 列的数组折成一行
> ⇒ committed 生成物与重算文本**永远不等**，`cfgparity` 每次提交后必红，而提示语（"重生成后一并提交"）
> 照着做完下一轮又红。通用形式是**判据把工具链的排版决定当成了事实**——一律改为读语义
> （把两个常量的字符串项解析回来比集合与多重性），且"解析不到常量 / 解析量低于下限"必须 FATAL：
> 第一版就把 `&[&str]` 当字面量写进正则，而 `[...]` 在正则里是字符类 ⇒ 真实文件也解析成空字典，
> 没有那条 FATAL 这支锁会**静默恒绿**。变异证伪必须两头做：删一行必须红、再跑一遍 `cargo fmt` 必须绿。
> ⑱ **近零量上的相对容差是噪声放大器**（同批，台账 b85 §15）：`request-storm` 报出 13 项退步，
> 逐条形如 `基线 0.01 → 本轮 0.02：密度增幅 0.00 > 基线 0.01 × 0.25`——按本轮 1624 次导航折算，
> 这句话的真实含义是"某个页面多访问了一次"，而 `/tool/help`、swagger 静态资源这一族键的次数只由
> 页面访问次数决定，与请求风暴无关。密度类棘轮的退步必须**同时**满足相对超容差与绝对够得着一次真回归
> （`MIN_STORM_REQUESTS = 25 次/轮`），参数写进基线并由形状闸与代码常量逐条核（换判据必须与重生成基线同批，
> 旧基线缺这一项一律拒绝比对）；低于下限的相对翻倍**留痕不静默**（`stormScan()` 一次扫描产
> `regression` / `below-floor` 两类，比较式与 ℹ 同源，两份实现必漂）。
> **判定读的是未截断的量，凭证行就必须打未截断的量**——与 ⑯(a) 同源：打"0.00 > 0.0025"这种自相矛盾的话，
> 人照着提示去"放宽阈值"就是把判据改掉。副作用提醒：改判据后原夹具可能不再构成退步，
> 必须重算它相对阈值的位置（本批 ⑯ 那组签字通道的夹具就得把"多访问一次"放大成"多访问 46 次"）。
> ⑲ **多路输入的判据必须对账"这几路是不是同一批"**（同批，台账 b85 §16）：`click-failure-audit` 读
> deep 与 main 两份数据集，本批实测打印 deep 断面 `10-22 04:51~05:39`、main 断面还停在
> `10-21 18:27~18:57`（分段轮只写 `main-clickfails.incremental.json`，主文件留给全量单轮），
> 相差 **11.2 小时**而判据照打"main 0 条 ⇒ 通过"。这是 ⑩"基线读自己的旧断面"、⑯(b)"跨轮断面算 delta"
> 的同族第三面：**把上一批的零失败当本批的证据**，而且结论里看不见"这一侧本轮到底跑没跑"。
> 修法同样是加闸不是补数字：两路断面跨度超阈值（`BATCH_SPAN_HOURS = 8`，依据是 b83/b84 实测收口跨度
> 3.5h / 4h）⇒ `[FATAL]` + UNRUN，文案点名判为陈旧的那一路并写出它需要的动作；
> 只有一路输入时不得触发这一支（否则"缺一路"被报成"断面不对"，指错方向）。
> ⑳ **环境性停顿不得登记成"设计内"，第三种结局是 UNRUN**（同批，台账 b85 §14）：
> `logs/b85_r1.log` 实测 `05:11:30 → 05:12:07` 整整 37.7 秒**全静默**——连每 1.6 秒一对、
> 完全不碰数据库的 `WebSocket 连接建立/关闭` 都停了；恢复瞬间 **4 毫秒内**冒出 7 条
> 超时 / fail-closed / 503，三条 503 的 latency 分别是 36245 / 35176 / 33488 ms。
> 决定性的一条：闸门自己写的是 `tokio::time::timeout(3s, …)`（`src/middleware/auth.rs:96`），
> 定时器若在推进，三条会在各自起点 +3s 的**不同时刻**被拒；挤在同一毫秒冒出来 ⇒ **停顿期间定时器不推进**
> ⇒ 异步运行时整体没被调度 ⇒ 是主机把进程冻住了，不是任何一侧的回归（同一窗口测试侧也报
> `net::ERR_NETWORK_CHANGED` 与 30000ms 导航超时，两条用例单独复跑全绿）。
> 三条出路里只有 UNRUN 诚实：登记进允许表 = 给"用户真实收到 503"配一个永久豁免（正是 ⑯(c)
> 立案的"给不可能发生的分支编理由"）；判 EXIT=1 = 把人支使去补登记。判据形状取日志自己作证的两条硬事实
> （某条自带 `latency` 横跨整段停顿 / 恢复瞬间 2 秒内成簇 ≥2 条超时族），gap 用**全部级别**量
> （冻结时什么都不写），并配六条"不得算成停顿"的反脆弱：无停顿的同样三条 ERROR 必须照常判未登记、
> gap 之后 2 秒以外才出现必须照常判、孤零零一条必须照常判、19 秒静默不触发、空闲但无 WARN/ERROR 不得报、
> 窗口外的静默不得算进本轮。
>
> ㉑ **窗口不只管结论，也必须管统计量**（同批，台账 b85 §18）：`backend-log-audit` 把窗口只喂给了
> `classify`（WARN/ERROR 扫描）与 `detectStalls`，而打印与判定用的三个量——记录数、级别直方图、
> **非 tracing 裸行数**——直接取整份文件。后果分两档：轻的是同一个窗口两次收口跑出
> `2852` 与 `3137` 条（差的 285 条全晚于窗口终点，因为**后端还在往同一个文件里写**），文档抄住的
> 数字一直在动；重的是 `unparsed` 参与判定，于是**下一轮**启动时崩在 stderr 的一条裸 panic
> 会把**上一批**的收口判红——与 ⑳ 那条"窗口外的静默不得算进本轮"是同一条纪律的反面：
> 静默不能算进来，裸行同样不能。落法是**一个过滤器三处共用**：`withinWindowTs(ts, {sinceMs, untilMs})`
> + `filterWindow(list, win)`（records 与裸行都带 `.ts`；两份实现必漂，同 `dataset-window.mjs` 那条纪律）。
> 两个细节各自有理由且**故意相反**：`detectStalls` 额外要求时间戳可解析，因为 gap 是减法算出来的，
> `NaN >= 20000` 恒 false ⇒ 一条定不了位的记录会**静默漏判停顿**；裸行反过来要求"定不了位 ⇒ 算窗口内"，
> 因为它的特征就是没有时间戳，宁可多判一条红也不能让真 panic 被筛掉。裸行的时刻取"它前面最近一条
> tracing 记录"（日志按时间顺序写，这个近似足以归对窗口）。输出同屏打"窗口内 N（级别…）"与
> "全文件 M 条，窗口外 K 条不参与判定"，并把"日志为空"与"日志非空但窗口内什么都没有"分成两条文案
> （前者查产物，后者是时间串抄反了方向）。**独立复核**：修完的窗口内计数 2840 与判据之外的
> `awk` 逐行时间戳统计恰好相等——判据自证自与"基线读自己的旧断面"同族，必须有一个外部数对得上。
>
> ㉒ **进程环境是并行用例之间的共享可变量，装载必须原子**（同批，台账 b85 §19.1）：
> `dotenvy::dotenv()` 逐行写环境变量，而 `Settings::from_file()` 在同一条语句里读环境并做 fail-closed
> 校验。harness 原先把 dotenv 排在 from_file **之后** ⇒ 本进程第一个用例看不到 `.env`（恒绿），之后的用例
> 读到的是"全"或**半**：本机 `.env` 里 `SSO_ENABLED`(第 36 行) 先进、`SSO_ISSUER`(第 38 行) 后进，
> 并发中恰好读到"`enabled=true` 而 `issuer` 仍是空默认值"的中间态，装载当场抛
> "SSO_ENABLED=true 时必须显式配置 SSO_ISSUER"。症状是三条 login 用例在并发轮里**随机**红、
> `--test-threads=1` 恒绿，且"同一份代码两次全量，一次全绿一次红"——绿红由并行度决定（本表 ④ 禁止的形态，
> 比红更难发现）。落法是 `static TEST_ENV: Once` + `call_once`（后到线程阻塞等装载完成 ⇒ 读侧不再有中间态），
> `env::set_var` 一并收进同一块。同一轮由新锁 `integration_tests/env_discipline`（真实树 + 合成双向 +
> 顺序反例；模式串用 `concat!` 拼装，免得判据抓到自己源码）抓出另外三处同族站点：`scim.rs` /
> `scim_groups.rs` 的 `set_var("SCIM_ENABLED"/"SCIM_BEARER_TOKEN")` 是**纯冗余**（harness 早统一给了），
> `totp.rs` 写的 `CONFIG_ENC_KEY` **与 harness 是两个不同值**、注释还声称"全部测试写入同一常量，无实际竞争"
> （**事实与注释相反**：谁后写谁生效，A 密钥加密的 TOTP secret 可能被拿 B 密钥的实例去解）。两条纪律：
> ① 用例翻档只走 harness 的 `configure`/钳制通道，禁止进程级 `set_var`（《开关规范》⑧ 的执行面）；
> ② 并发用例的日志**只能按 `---- <test> stdout ----` 块归因**——夹在 `test … ok` 之间的裸 WARN 行不属于
> 最近那条用例，按时间邻近归因这轮就差点把人支使去查"租户闸门为什么拒绝 tenant 9001"（那是别人的用例）。
>
> ㉓ **测试夹具的形状必须等于生产码真实产出的形状，否则单测绿着修真缺陷**（2026-10-23 批八十六固化，台账 b86）：
> `src/permission.test.ts` 的 ④ 组一直在造 `{ response: { status: 401 } }`，而 `src/utils/request.ts` 的 401 分支
> 一律 `Promise.reject(new Error(译文))`（重写译文的代价就是丢掉 `response`；400/403/404/429/503 反倒原样透传）
> ⇒ 守卫里 `if (httpStatus === 401) { logOut(); return { path: '/' } }` **从来没有生效路径**，真机实测（诊断脚本场景 A）：
> 令牌失效后冷加载 `/index` 落到 **/500 服务器错误页**、死 `Admin-Token` 原样残留、WS 用死令牌反复重连，
> 而该单测 17 条全绿。修法是**两头同时锁**：产出侧新建 `src/utils/request.sessionExpired.test.ts`（真实 service +
> 桩适配器，且必须同时断言 `response === undefined`——不然"补 `httpStatus` 标记"这件事本身没被约束，哪天拦截器
> 改回原样 reject 就成了冗余）；消费侧把**真实形状**（只有 `httpStatus`、没有 `response`）追加进 ④ 的用例行。
> 与 ⑬"锁的输入非空且形状对"是同一件事的另一面：**造夹具时按被测方的注释造，不按它的产出码造**。
> 同批第二条（豁免表的击穿面）：`deep-e2e` 的"console 401 是否无害"写成对**该模块整页生命周期累积**的
> URL 集合做 `every()`——一个集合服务整模块的所有 401 消息，于是击穿面是**双向**的：集合里多出任何
> 一个未登记的 URL，该模块**所有** 401 一起判红（b86 实测：M9 清 token 后那次冷加载里新增的
> `configKey` 401 让 M9 判红 3 条，而同一行代码在 b84 全量是 0 条——同一条判据的结论由毫秒时机决定）；
> 反过来，只要该模块有一个 URL 在清单里，同模块新出现的**另一种** 401 形态就被一起洗绿。
> （⚠ 原先这里写的是"击穿此后所有模块"——**不成立**：`runner.mjs:293` 每模块新建页面，
> 集合不跨模块累积，b86 首轮也只有 M9 红。判据结论的作用域同样要按实测写，不能靠推断放大。）
> 批八十七把判据改成**逐条消息**用 `msg.location().url` 判（网络类 console 消息的 location.url
> 就是失败请求本身），红在文案里点名是哪个 URL 破坏了豁免；M8/M9/M12/M26/M32/M41/M87 七个模块
> 定点复跑逐条同数（20/12/11/8/22/13/95，❌ 全 0），只加证据不改结论。
> 而消除该形态**动作本身**的那条腿仍然保留：清除会话必须落在"没有认证链在飞"的时刻
> （先切免登录白名单页卸载布局，再清 storage/cookie；单一实现 `e2e/run/auth.mjs::clearSession`，M9/M12 共用）——
> 逐条判据让"归因诚实"，`clearSession` 让"这条竞态不再由时机决定"，两者治的不是同一件事。
> 顺带一条自曝：本批做悬挂提交分析时用 `if ! grep …` 包在 `while read` 子 shell 里，bash 报
> `!: command not found` ⇒ 计数器永不递增 ⇒ 十三行"内容不在历史中=0"全是 vacuous；重做时把正控（一条必然不可达的
> 假 blob）**塞进同一次扫描**，"探针必须数到它"和结论同行打印才敢报 0（⑥ 的同族）。
>
> ㉔ **审计"内容有没有着落"时，参考集合不得包含被审对象自己**（2026-10-23 批八十六固化，台账 b86 §12）：
> 判 13 枚 lint-staged `git stash create` 备份有没有落下内容，口径必须一层层收紧——整树字节对账 133 文件"无着落"、
> 新增整行对账 602 行、去空白子串 70 行、再容错 `` ` ``/引号/逗号/分号/连笔折叠 **13 行**；前三层都是**错的尺**
> （prettier 折行与 markdown 规整让"已落地"读成"没落地"），最后一层的 13 行才需要逐条人工回查，且每条都能指到
> 现文件的行号（`let`→`const` 是 prefer-const 的自动修复、单引号转义串改成双引号、`msg` 那支多了 `code/msg` 两字段）。
> 判据自己的正控第一次就跑出问题：夹具 A（内容从未提交）本该红却报 0——`git stash` 会把备份挂到 `refs/stash`，
> 而判据用了 `git log --all` ⇒ **被测对象被算进参考集合**，"从未提交"看起来"已着落"。改成
> `--branches --tags` 后 A 报 1、B（同一内容随后提交但被重排）报 0。同族教训：`git fsck --lost-found` 会写
> `.git/lost-found/`（本批实测 17 + 9 个派生文件），只读核对一律用不带 `--lost-found` 的 `git fsck`。
> 结论"无内容缺失"不自动等于"该清理"——`git gc --prune` 不可逆，处置留给福哥裁定（b86 N-5）。
>
> ㉕ **新鲜度的采集面 = 链进同一个二进制的全部 crate 源码；两枚 exe 的字节差异区间是把"陈旧"定性的最便宜手段**
> （同批固化，台账 b86 §11）：`build-freshness.mjs::staleBackendSources` 此前只扫 `stepby-axum/src/**`，
> 而 `governance` / `migration` 被主 crate 依赖、**编进同一个 exe**——`governance::CONFIGS` 的登记、
> `RETIRED_CONFIG_KEYS`、`side_theme_normalize_sql()` 这些产出种子 SQL 的纯函数一改就改变 `:8080` 的真实行为。
> 本批补面后在真树第一轮就 FATAL：`governance\src\lib.rs` 比 exe 新 **219.5 分钟**。取向与 b84 那条一致——
> 这两个 crate 的测试是文件内 `mod tests`（不是独立 `#[cfg(test)] mod` 声明），所以改它们的测试也要求重构建，
> **宁可多要求一次重构建，绝不把真生产文件静默剔出采集面**。多出来的这一问用一条便宜判别法回答：
> 重建前后两枚 exe 逐字节对账，本轮实测 **28 字节 / 109,324,288（2.56e-07），7 个区间**，全部落在
> PE TimeDateStamp、内嵌 `build_ts=…` 串、RSDS/PDB 的 GUID+age 与几处指向时间戳的指针上，**`.text` 一字节未变**
> ⇒ "陈旧判据红"这一次是"只改了测试"，不是"权威轮测的是旧码"（与 F45 在旧 exe 上已通过互为两条独立证据）。
>
> ㉖ **新判据的采集面只能由"把缺陷形状改回去"的真变异证伪，不能由推理保证；还原变异要连 mtime 一起还原**
> （2026-10-23 批八十七固化，台账 b87）：b86 §6 立的案是"裸 `AjaxResult` 让调用点读错 `msg`/`data` 毫无信号"，
> 原方案是"132 处裸返回棘轮"。**先量后写**把方案改了形：122 处裸返回逐条按动词归类全是 mutator
> （`del 32 / update 22 / add 14 / change 9 …`，成功响应结构上没有载荷），而读取类动词
> （`get|list|query|select|check|is|have|count|fetch|load`）的 123 处声明**本来就 0 处裸**——
> 于是判据换成"reader 必须声明 `<T>`（0 违规 + 采集面自证）+ `getConfigKey` 的结果不得读 `.msg`"。
> 第二条腿的**第一版只收 `.ts`**，而所有真实消费点都在 `.vue` 里 ⇒ 把 `views/system/user/index.vue:965`
> 的 `response.data` 改回 `response.msg`（正是 b86 那个缺陷形状）后**照常绿**。这条不是想出来的、
> 是盘上变异抓出来的：**"输入非空且形状对"这一面对新写的判据永远要先假设有洞**（⑬ 的另一面）。
> 由此定两条做法：① 每条腿单独做"改回缺陷形状必须红"的盘上变异，且**验独立**——改返回类型只红 reader 腿、
> 改读字段只红 msg 腿，两条腿互相顶不了（本轮实测两侧各自 2~3 条红、另一侧 0 红）；
> ② 合成夹具的"必须被抓"用例数也要有正控总量（`bareCaught >= 3 / msgCaught >= 2`），
> 否则期望值全写 0 的用例行同样打印 SYNTH_OK。
> 同批的 mtime 陷阱：`cp x.orig x` 式还原只还原内容不还原时间，产物新鲜度闸随即
> `[FATAL] 产物陈旧…首推 src\views\system\user\index.vue（比产物新 152.9 分钟）`，而字节完全一致。
> 正确动作是还原前 `stat -c %y` 记下、还原后 `touch -d` 复原，或按配方重建产物——
> `vite.config.ts:84/100` 把 `__BUILD_TIME__` 打进入口 chunk ⇒ **每次重建入口 chunk 必然换名**，
> 换名本身不是"生产码变了"的证据（本轮实测 23 个产物文件：15 个逐字节相同、5 个含时间戳/预缓存清单、
> 入口 chunk 换名）。反过来，段首预检打的"新鲜且服务一致"是一条**可事后引用的证据**：
> 它证明那一刻全部 `src/**` 的 mtime 早于产物，从而坐实"某轮跑批测的是哪一份码"（b86 §16 就这么用了一次）。
> 配方 RUN-RECIPE §3.99。
>
> ㉗ **棘轮的分母要么来自"承诺"（基线），要么来自本轮事实——两个都要，混用等于把两者中最松的那个当尺**
> （同批固化，台账 b87）：`action-inventory` 的 `coverage` = 本轮扫到的动作里覆盖了几个，而**行内动作
> 只在有数据行时才存在于 DOM**。b86 实测 `/system/msg/channel` 动作 12→7，当时归因写的是"那轮该页 0 行、
> 空态「暂无数据」⇒ 差异由数据态决定"——**这个归因是错的，b87 已订正**：同一份产物、同一份运行库连跑两把
> 分别读成 0 行/7 动作与 3 行/12 动作，而服务端 `GET /system/msg/channel/list` 恒回 `total:3`
> ⇒ 那一轮的"0 行"是**采样器在读加载中的表**（`domcontentloaded` + 固定 `sleep(1400)`），
> 归因用的 `rowCount` 本身就是坏尺产出的数（前言 ⑯(a) "判据读的必须是全文与事实"在归因面上的同一课）。
> 修法不是换归因文案而是换尺：读数改**轮询到落定**（`waitTableSettled`，落定耗时与原因逐页写进凭证），
> 未落定 ⇒ `[FATAL]` + **EXIT=2（UNRUN）** 且排在任何内容比对之前，换尺的口径戳 `sampling` 进基线由形状闸核。
> `coverage` 仍 100% 这一半问题独立成立——分子分母一起缩，"数据没了"与"质量变好"在同一个数上同形。
> b86 只做到"打印时给归因"，
> b87 把它做成判定：新增 `rowPerRoute`（基线记 `t/c/r/e`）+ `rowSurfaceCoverage`，
> **分母固定取基线的 `t`**、分子取本轮覆盖并按基线 `t` 封顶（本轮多出来的动作不得抬高历史分母的覆盖率）。
> 一句话形态：**`perRoute.a` 问"这页现在有几个按钮"（随数据漂移），`rowPerRoute.t` 问"这页曾被证明存在几个
> 行内动作"（是承诺）**——同一份扫描数据里这两个问题必须分栏存，合并成一栏就退回"最松的那个当尺"。
> 刻意**不**做成"0 行即 UNRUN"：落定尺重测 56 页里 **28 页本轮 0 行**（`/user/profile/*`、`/monitor/cache` 等；
> 此前那个"17 页"是旧尺读的，同上不引用），
> 那样第一轮就变成每轮必红，结局是被人去改阈值（前言 ⑯(c) 的"给不可能的形状编理由"的另一种死法）。
> 棘轮只许升 ⇒ "给空页补数据或用例"是唯一能让这一栏变好的动作，方向本身就写在数上。
> 退步文案必须分成因：该页本轮 0 行 ⇒"需要配数据夹具或用例"；仍有数据行 ⇒"控件被删或用例文案变了"。
> 配方 RUN-RECIPE §3.100。
>
> ㉘ **同一句纪律被写几遍，就有几个严格度——共用一份实现时取最严的那个，而不是取交集**
> （同批固化，台账 b87 §6）：AGENTS 里"登记表必须逐条自足、`同上` 类跨条目指代等于没登记"这一句
> 在**四份表**上各写了一遍实现，口径互不相同：`endpoint-coverage` 判 `includes('同上')` 但不判长度；
> 两张日志允许表只判 `length >= 10`、**完全不判指代**；`click-failure-audit` 判 `length >= 12` 但
> 指代只在"整条 why 恰好等于『同上』"时算——于是"同上一条同一判据，只是端点不同"这种**最真实**的写法
> 在结构上永远打不中任何一把锁。抽进 `producer-kit.mjs` 时长度下限取 **12（四处最严值）**而不是 10，
> 因为"共用一份"如果取交集，就是借统一之名把三把锁同时放松（实测存量最短 25 字符 ⇒ 取 12 不洗红任何一条）。
> 换上去第一轮就在真表里抓到 1 条真指代，且它**已经指向错了条目**（相邻那条是 flow 端点的 404 反证）：
> "条目集合一变，指代就指向另一条理由"不是假设，是本批实测。正确动作是**改文本**不是加豁免（⑯(c)）。
> 同一批的另一面：`重复文案组数 0 / 最短 why 25 字符` 原先只是 AGENTS 里的一次**人工测量**，没有锁
> ⇒ 现在由 `duplicateWhyGroups` 在四处装载时判（条目"键"不重复、理由却是复制来的，正是这一族要挡的形状）。
> 两条自曝：① 第一次做这张"四份表体检"时按 `entries`/`reasons` 取数，而 endpoint 的表是
> `METHOD /path` 扁平字典 ⇒ 那一行打印成"条目=0 短理由=0"，**一条都没核对却长得像全部干净**（⑥ 同族：
> 审计的"不得报 X"必须先证明 X 那行真在采集面里）；② 坏形状夹具的理由原先统一写 8 个字符，
> 在新下限下会被 `.why` 抢先抛出，于是"方法表外"那条用例其实从没检验过 `.method`——
> 已改为断言**抛出的文案点名哪个字段**（⑩ 的"崩掉同样非零，但『红在哪条』丢了"在自检里的第三个断面）。
> 变异证伪打在真表上并 `touch -d` 还原 mtime（见 ㉖ 与 RUN-RECIPE §3.99）。
>
> ㉙ **一次人工取证的产物必须含"可复跑的标识集合"，否则下一批只能重做一遍——而重做会撞在自己的空参考集上**
> （同批固化，台账 b87 §7）：b86 §12 回答了"13 枚 lint-staged 不可达备份有没有落下内容"，
> 但台账里**一个 SHA 都没记**。本批再问"有没有新的悬挂"时，第一反应是
> `grep -oE "[0-9a-f]{40}"` 从台账抽参照集 ⇒ 抽出 **0 条**，`comm` 拿着空参考集把 13 枚**全报成"新增"**，
> 那句"无新增"看起来像结论、实际是空集算术（前言 ⑥ 的"否定面必须先证明 X 那行真在采集面里"，
> 这次撞在审计自己的输入上）。可用的替代证据只有间接的一条：13 枚作者时间全在 b86 收口之前、
> 其间没跑过任何 `git commit` ⇒ 本批没产生新悬挂；这条推理成立但**不可复跑**。
> 落法是把它做成锁：`scripts/dangling_audit.py` + `docs/optimization/dangling-audit-baseline.json`
> 记"已回查过、确认无内容缺失"的集合，此后"有没有新的"是集合差而不是数数；
> 可达性一律 `--branches --tags`（b86 的 `--all` 假绿成因，自检里用临时仓 + `refs/stash` 永久反证），
> 全程只读（`--lost-found` 会写盘）；判红只在一件事上（出现基线外的新枚 ⇒ 必须重做分层回查），
> 基线里的枚消失只打 ℹ 并写明"清理不可逆、须人工裁定"（b86 N-5）。
> 载体：`run-gates.py` 的 `dangsynth`/`dangaudit`（电池 65 → 67 → 68 把：b87 项 7 加 `dangsynth`/`dangaudit`，收口期再加 `seedsynth`；**b88 → 70 把** = `consolesynth`/`consolexempt`；**登记的通道也要能被登记**——b88 收口时 `--update-baseline` 复用了判定侧那句"有新增 ⇒ 先去回查再来"，于是证据写了也照样被拒，动作通道 100% 打不中；现两条通道共用同一份新鲜集合与同一个证据谓词而方向刻意相反，详见本表"悬挂提交审计"一行与台账 b88 §15）；
> **`ci.yml` 故意不接本体**——新克隆的 `.git/objects` 根本不含这些不可达对象，
> 集合差在 CI 里无意义，这条边界必须写在文档里而不是藏在注释里。
>
> ㉚ **夹具的"存在"不等于"它是当前码建的"——比对型判据必须把夹具新鲜度也判一遍，
> 因为陈旧夹具报的是"看起来可修的假缺陷"**（同批固化，台账 b87 §10.7）：b87 收口按纪律复跑
> `seed_diff.py`，拿到 **漂移 4 / 豁免 85**（b86 记的是 0 / 89），四条分别指向
> "种子侧少了 `sys.index.skinName`""`sys.index.sideTheme` 的默认值与 remark 旧了"
> "`sys_user` 缺 `pwd_update_time` 列"——**每一条都能指到一份'该改的文件'**。
> 对账两个库的迁移账本才定性：夹具 `seaql_migrations` 121 条、仓内迁移文件 124 条，
> 且它的 mtime 是当天（后来被某个实例以"存量库"身份打开过：`src/initialize/mod.rs:45`
> 对非空库跳过 `Migrator::up`，**只写 WAL 不推 schema**）⇒ 是陈旧夹具，不是生产码。
> 同一枚 exe 用 `rm + touch` 重建夹具后复跑 = 漂移 0 / 豁免 89 / PENDING 0，与 b86 同数。
> 这一族与 b79 那条"0 字节空库恒得零漂移 PASS"同方向但**更危险**：空库的结论是"没问题"，人会怀疑；
> 陈旧夹具的结论是"种子侧要改"，人会动手——照着提示做就是把上一批刚收口的生产码逐条撤销（前言 ⑨
> "错误提示把人支使去把事实签反"的第三个断面，前两个是 `--retire-stale` 的死代码通道与 ⑯(c) 的不可能分支）。
> 落法是**加闸不是记得重建**：`seed_migration_verdict()` 要求仓内每条迁移都出现在夹具账本里，
> 缺就 `[FATAL]` + **EXIT=2（UNRUN，不是 FAIL——没有生产码缺陷可修）**，并配
> "迁移目录读不到 / 数出 `< MIN_ON_DISK_MIGRATIONS` 一律拒绝判据"（扫不全 ≠ 没缺口，前言 ⑥）。
> 三条形状约束各自有理由且**故意不对称**：① **只判种子侧、不判运行库**——运行库走
> "存量库跳过 up + `initialize` 兜底交付"是本仓的实际交付机制（项目定位一节），
> 它的账本停在旧版是常态，拿同一把尺量它等于每轮误报（⑯(c)）；② 迁移目录**从脚本位置反推**，
> 不接受 cwd 侥幸（⑯(b)）；③ 文案必须写到动作粒度——"`rm` 再建，`touch` 已存在的文件只会刷新 mtime"，
> 只说"重建"会被读成"touch 一下"，下一轮原地复现同一事故（⑩"只打提示没有动作通道 = 没判"）。
> 自检 4 ⇒ **11 条双向**（无账本表 / 缺最后一条必点名 / 全覆盖必须放行 / 目录读不到 / 采集面低于下限 /
> 真实仓采集面 ≥100 的正控），变异证伪**两侧都用真夹具**：陈旧夹具 `EXIT=2` 且逐条点名缺的三条迁移名，
> 重建后 `EXIT=0`。载体 `run-gates.py` 的 `seedsynth` + `ci.yml`（本体仍不自动跑：要第二实例、
> 要占端口、要等初始化写完，塞进每批门禁会把自己变成超时源）；电池 67 → **68 把**。
> 附带一条：`seed_diff.py` 用法注释原先教的正是"必须先 `touch data/seed-check.db`"——
> 那句在文件不存在时对、在文件陈旧时**恰好是错的**，判据文档与提示语必须一起改（⑯(a) 的产出侧）。
>
> ㉛ **判据调用生成器必须走它声明的启动通道——`[env]` 这类注入不参与编译，直接跑产物会让判据读到"自己是怎么启动的"而不是"码变了没"**（2026-10-23 批八十八固化，台账 b88 §5）：
> `ts_export_audit.py` 的 A/B 两条判据都只看**名字**，于是"Rust 加了字段而 `.ts` 没重导"这一族没有载体
> （b86 §6"前端按旧形状写代码"的上游正是它）。补上 D 腿（同名正文逐字比对，只归行尾 + 采集面下限 60）
> 第一次真跑就报 **72 个类型漂移**，逐条看差异就能否掉第一解读：全是 `number` ↔ `bigint`。
> 真因是旧实现直接执行 `target/debug/export_ts.exe`，而 `.cargo/config.toml` 的
> `[env] TS_RS_LARGE_INT = "number"` **只在经 cargo 启动子进程时注入**。判据红在自己的启动方式上，
> 报的话却把人支使去"重导前端契约"。与 ⑰ 同族但方向不同：⑰ 是"把工具链的排版决定当事实"，
> 这里是"把自己缺失的启动环境当事实"；共同修法都是**先让判据证明输入形状对**（⑬）。
> 落法两条同时做：① 改走 `cargo run --bin export_ts`（与开发者的 `cargo ts` 同通道；
> `TS_RS_EXPORT_DIR` 由脚本显式塞环境，cargo 的 `[env]` 默认 `force = false` ⇒ 已有变量优先，
> 临时目录不会被正式导出目录覆盖）；② 新增 `[env]` 声明与产出形态的对账——声明 `number` 而产出含
> `bigint` ⇒ 硬失败并写明"这是判据自己的输入坏了，不得据此判前端契约陈旧"，自检配双向
> （"配置根本没声明这一档"时不得拦）。变异证伪两侧都验：手改 `UserVo.ts` 一个字段 ⇒ 点名第 7 行两侧文本；
> **只改 Rust 一行文档注释**（不动任何字段）⇒ 点名第 5 行，证明端到端通道真的通。
>
> ㉜ **"结构上到不了的 panic"可以保留，但它必须点名；"每一条豁免"可以存在，但它必须留痕**（同批固化，台账 b88 §1–§2；共同形状是*不可消除的东西至少必须可归因*）：
> (a) `sea-orm 2.0.4` 的 `DatabaseBackend` 带 `#[non_exhaustive]`，跨 crate 穷尽 match 不补兜底臂直接
> `E0004`（本批 rustc 最小双 crate 探针实测）⇒ 那 27 处 `unreachable!("unknown backend")` **消不掉**；
> 而原注释写"该类 panic 属编译期可发现的穷尽性检查、新增后端变体会立即暴露"**与事实相反**——
> **有**兜底臂时新增变体不会编译失败，只会走到 panic。修法不是删豁免也不是放宽：兜底臂必须绑定标识符并
> 以 Debug 内插它（`{backend:?}`），四个不可归因形状各给一条能照着改的文案；顺带取证发现那份目录豁免清单
> **一条都不生效**（唯一调用点只扫 `src/handler/`）且**没有必要**（五个目录生产码 `unwrap()` 实测 0 处），
> 于是把守卫从 handler 扩到全 `src` 生产码并删除清单——扩面前先量：98 处里 **96 在集成测试树**、
> 生产码只剩 2 处（`sql_dialect` 的 `chars.next().unwrap()` 与 `custom_scope` 的 `chars().next().unwrap()`，
> 都在请求路径上，本批用 `next_if_eq` / `is_some_and` 从类型上吃掉）。三条腿独立变异证伪：
> 改回 unwrap 只红 unwrap 锁、改回裸兜底只红兜底臂锁，另一侧保持绿。
> (b) console 状态码豁免是**第五张没进"逐条自足理由"纪律的表**（内联字典 31 个 URL 前缀、0 条理由），
> 而它比另四张表多一个隐身面：一条**永远匹配不到**的豁免（被同状态另一条 URL 遮蔽）与天天在用的豁免
> 在源码里逐字节同形。外置 + 装载即校验（形状 / `producer-kit` 理由 / 重复组 / 结构性遮蔽）之后，
> 再加一条真正的新判据：b87 注释写下"兜底不得变成主通道"却**没有任何数据能证明它**——那是承诺不是判据（⑮），
> 所以运行侧把"逐条 ownUrl 主通道"与"整页集合兜底"**分开计数**并连条目命中数落盘，
> `--gate` 判四件事（零命中条目并给退役通道 / 命中账出现表外 id / 主通道零使用而兜底在用 /
> 条目命中合计 < 被放行消息数 = 采集面自失效），输入侧（缺数据集、非全量轮、窗口反向、模块没跑全、
> 旧格式缺快照、通道计数非数字）一律 **UNRUN**。另一条自曝：摘掉"数据集缺失 fail-closed"后自检
> **直接崩在 TypeError**，EXIT=1 是对的但"红在哪条"丢了（⑩ 的第三个断面）——记下来以免被读成"抓得很准"。
>
> ㉝ **"失败就再试一次"的点击通道必须区分"没派发"与"派发了但没等到"——对切换型控件，第二次按下把结果翻回原样，于是判据把通道的缺陷报在产品身上**（2026-10-23 批八十八固化，台账 b88 §4.1；这条是 ⑭"点击落地必须是运行时事实通道"的**第二断面**）：b88 权威轮 r1 三条红全指向同一个动作——M87「菜单: 展开/收起」`可见行 8→8`（`落定 9262ms / settled=false`）、M89 同一控件 `before=8 collapsed=8`、M93 的 `93.5 增量 0`，而 M87 的凭证里那句 `首次普通点击受阻="click action done / waiting for scheduled navigations to finish"` **早就把真相写在脸上了**：`click action done` 是 Playwright 在说指针事件**已经打在元素上**，超时发生在它等"计划中的导航"结束那一步（244 行树表销毁重建阻塞主线程 >2.5s）。`realClick`/`clickButton` 的既定策略是"普通点击失败 ⇒ 收遮罩 ⇒ 再点一次"，于是**一次用户动作被做成两次按下**，对展开/收起、开关、选中这类**切换型**控件等于把结果翻回原样 ⇒ 屏幕上的确"什么都没发生"，判据据此判产品红。b83 立这条重试时没区分两件事，所以 **b87 那一轮的绿是运气、不是判据成立**（同 ④"同码两轮结论不同"，只是翻转方由网络换成了自己的重试）。落法是**改通道不改判据**：`clickAlreadyDispatched(e)`（错误文本含 `click action done` ⇒ 已派发）由 `clickButton` 与 `realClick` **共用一份规则**（两处实现必漂，同 §6 那条纪律），已派发即认账不再重按，`realClick` 还把这种情况返回成可归因的 `'click(派发后等待超时)'` 而不是伪造成 `'click'`；修后同一判据实测 **M87 菜单 `8→244` 落定 345ms**（此前 9262ms 不落定）、M87 全模块 95✅/0❌、M89 15✅/0❌、全量轮 **93 模块 / 1366✅ / ❌0 / 32 SKIP / EXIT=0**，且对 b87 权威轮跑 `deep-verdict-diff` 是**翻转 0 条 + 仅新轮 8 条（全是 M93）**。同一批还纠出判据自身两个"看着像产品缺陷"的读法：① **`locator.innerText()` 自带 actionability 等待**——读 `.el-empty__description` 时若数据已回来该元素**不存在**，于是每次读干等满 **30s**（实测凭证 `落定 30007ms`）才落到 `.catch(()=>'')`，"轮询到落定"被它偷偷变成"轮询到超时"，一律改成一次 `page.evaluate` 取文本；② **装载 ≠ 生效**——M93 的 `93.0` 原先记在 `page.route()` 之后、`page.goto()` 之前，而处理器只在请求真的经过时才进 ⇒ `routed` 恒 false、模块 **7.2 秒空跑退出**，改为导航后轮询 `routed && reqCount>0` 并把"首个请求经处理器耗时"写进凭证。另有一条**按实测收回的推断**：`Tour/index.vue:270` 确实写着"输入元素聚焦时忽略 Escape"，但探针实测 `/system/menu` 进页时 `activeElement=BODY`、一次 Esc 即 `mask=false` ⇒ **它不是本轮这三条红的成因**，源码事实不能替代断面取证（⑯(a) 同族：把不成立的因果写进台账，下一批就会照着它去改错的地方）。
>
> ㉞ **「落定」只能由事实判，不能由秒表判；而「事实」要挑不会漏的那一路**（2026-10-23 批八十八固化，台账 b88 §9–§10；这条是 ④「判据不得与环境耦合」与 ㉗「棘轮的分母」在**采集尺**上的第三个断面）：b87 给 `action-inventory` 立的行内动作面分母（`rowPerRoute.t`）本身就是秒表读的——v2 尺那条「预算走完仍未见表，就算这页本来没表」在 b88 收口第一轮就被**同一次扫描**证伪：`/system/user` 轮询满 8031ms 每拍都是 `{tables:0, tablesAll:0}`，而**紧随其后**的 `collectActions` 在同一页数到 `列 12 / 行 2 / 表 1 张` ⇒ 冷加载 5.8 MB 入口包 + 串行认证链 + 列表请求，机器负载高时确实能超过预算；「等了 8 秒」只证明「我等了 8 秒」，不证明页面到了终态。换尺过程中又抓到四个各自独立的洞，全部由盘上实测给出而非推理：① **在飞计数会被一个永不 `finished` 的请求永久钉住**——第一版改判「请求静默」后，`/system/user` 报 `在飞 1` 卡满 20 秒，而 76 拍读数里 74 拍都是 `行 2 表 1`（导航期被 abort 的请求 Playwright 不再补事件）⇒ 判定改用**距最后一次 XHR/fetch 事件的毫秒数**（事件不会漏，计数会漏），`inflight` 降级为只进凭证；只数 `xhr|fetch` 是因为本仓布局常驻 WebSocket，WS 只在关闭时才 finished ⇒ 计入就永远不静默。② **`settleVerdict` 原先扫全部样本取「第一对相等」**：开局两拍都「什么都没有」被当成终态返回 `tables=0`，后面 74 拍到 `表 1 行 2` 也救不回来——落定的语义是「此刻不动了」，不是「历史上出现过一对一样」，改成**只比最后两拍**。③ **网络静默 ≠ DOM 到终态**：实测 518ms 那一轮两拍读数完全相同、24 个数据请求也都发过、静默也够久，第三拍却变成 `行 2 表 1`（Vue 渲染排在响应之后）⇒「有表但 0 行」与「整页没表」这两支必须再加**同一读数持续 ≥ STABLE_MS** 才配落定；预算从此只为止损，走完仍不落定一律交回 UNRUN，不再拿「预算到了」冒充终态。④ **采集尺的覆盖面不止表格**：`/monitor/cache` 落定时 `.el-tabs__item` 只有 1 项（EP 的 nav 在 +1.6s 才补齐 3 项），于是 `tabs.length>1` 不成立、另外两个 pane 的按钮从没被采到过、整页报 `动作 0` 并**照常落进基线**（分母就此缩掉）；tab 点击又被首启引导遮罩吞（`.catch(()=>false)` 把「没点到」洗成「没有动作」，而遮罩在 +1.6s 才挂载、跑批在 +0.6s 就收过一次）⇒ 同一批把同一把尺套到 tab 标签上（`waitTabLabels`），每次按下前重收遮罩、失败重试一次、仍未落地即点名 UNRUN（新增「有 tab 点了两次仍未落地 ⇒ EXIT=2」一支）。⑤ **两条口径闸各自抓回判据自己的假矛盾**：第一版拿 `collectActions` 的 `columns/rowCount` 当「这页有表」的证据，误报 8 页——那个通道**不看可见性**，而未渲染子树的 `innerText` 按规范回退成 `textContent`，挂在隐藏 tab pane 里的表头照样算「有表头」；第二版只看「落定时可见表 0 张 → 随后 >0」，于是把**本判据自己点开 tab 造成的变化**判成尺坏。最终判据要求「落定时 DOM 里连一个 `.el-table` 元素都没有（`tablesAll=0`）而随后采到可见表 + 可见行」，这才是 b88 那条 `/system/user` 的原形。⑥ **反查判据读的是整份文件，而 needle 也写在同一份文件里**——一条只活在清单上的 needle 会匹配到自己那一行、恒绿；实测把 FATAL 文案改名之后，旧 needle 在正文里一处都没有却照常放行。修法是 `maskNeedleLines`（剔行首 `needle:` 行与注释行，行中的 `{ t, needle }` 不剔）+ 四条合成双向正控；同一批把「条数下限」这类**记住的数字**也换成与事实的关系：`console-allowlist-audit` 原先写死「表 ≥25 条」，与本工具自己的 `--retire-stale` 通道顶死——退役 20 条零命中豁免（b86 `clearSession`、b87 项 9 占位 API 清零、b88 项 C 会话过期通道三次修好之后留下的残渣；整轮 0 条未豁免消息、0 失败作证）之后自检立刻红在「只有 11 条」，而那 11 条正是整轮唯一被真实命中的 id ⇒ 改成「上一轮命中过的每个 id 都必须在册」，表被截断必然丢掉一个真命中过的 id（红），合法退役不会（不红）。终值：换尺戳 `settled-poll-v3`（经口径迁移通道落盘），`--gate` 那一把与写基线那一把**同数** **56 页 / 406 动作 / 覆盖 100% / Σt=Σc=59 / 行内动作面 100% / 56 页全走请求静默通道 / 逐页明细与基线完全一致**；相对 v1 基线净 **+6** 个动作正是逐 tab 采集补回来的，而 **`rowPerRoute` 逐页对账 0 处变化** ⇒ 这 +6 全来自非行内的控件面，新尺**没有**抬高承诺面的分母（"换尺"没有顺手变成"换判据"）。同一批改口的还有取数口径：按 `it(` 静态行数对账 `useCrudTable.test.ts` 得"+9"，而把 HEAD 那份原样跑一遍 runner 是 **60 → 68 = +8**——该文件里有 `for…of` 包 `it(`，**静态行数不等于用例数**，用例数只能由 runner 给（⑬"锁的输入必须实测"在计数面上的断面）。⑦ **换尺之后还剩一个口径洞：同一张表里两个数字取自不同视图**——`rowPerRoute` 的 `r`（`rowCount`）只代表默认视图（它刻意不跨 tab 合并，否则页面身份会串，b78 实测踩过），而 `t/c` 来自逐 tab，于是 `{t:1, c:1, r:0}` 看着自相矛盾；更糟的是**退步分因**用 `r` 判"这页没数据 ⇒ 需要配夹具"，而实测 `/monitor/cache` 的 `rt`（行内动作被扫到时所在视图的行数）= 29 ⇒ 那句话在该页是假话，照着做就是把"缺覆盖"修成"造一批本来就存在的数据"（⑨ 的"错误提示把人支使去把事实签反"在**分因**面上的断面）。落法是加 `rt` 并把分因改三岔，**判定与棘轮分母一字未动**——那是修一句话，不是放宽闸；配套自检含"断面缺 `rt` 且 `r=0` 必须照常说要夹具"的反证（取不到不得读成有行，同 `NaN > 容差` 恒 false 一族）。详见台账 b88 §9.4。已知缺口按实登记为 **b88 N-H**：非行内的控件面动作**总数**下降目前无闸（`/tool/build` 8→6 可由跨 tab 同名去重解释，`/tool/swagger` 3→1 不能——静默尺只数主文档的 `xhr|fetch`，iframe 内的加载不在这一面上），动它之前要先答"这一面按什么尺守恒"，不得先把较小的那个数签成基线；自检 13 条落定 + 13 条接受 + 6 条 tab 标签 + 14 条生效路径反查，条数一律由脚本自打、文档不抄。
>
> ㉟ **「隔离」必须由磁盘作证，不能由名字作证；夹具的产物必须有回收通道，而回收的作用面只能由「谁产生的」界定**（2026-10-23 批八十八固化，台账 b88 §13；与 ㉒「进程环境是并行用例之间的共享可变量」是同一族——**凡是"每次都会重新生成"的假设，都要问一句"上一轮的产物还在不在"**）：门禁整跑第五把 5 条集成用例同时红，形态互不相干却指向同一件事——库里已有不属于本轮的数据：`login 业务码应为 200 …"用户名或密码错误"`×3（`admin` 口令不是种子的 `admin123`）、`UNIQUE constraint failed: sys_tenant_package.package_id`、`租户 A 只能看到本租户 1 条 left: 2`；`-j 2` 单跑与整跑复跑**都全绿**。根因不是产品也不是用例，而是 harness：`unique_temp_db_path` 只**拼**一个 `stepby_it_{pid}_{seq}.db` 名字、从不碰磁盘，而连接串是 `sqlite://…?mode=rwc`（**存在即原样打开**），Windows 又会**回收 pid** ⇒ 撞名就是撞上一轮的库。同一句注释还声称"不残留旧 schema/数据"，而 `git show HEAD:…| grep -c remove_file` = **0**（第二次抓到"注释与事实相反"，第一次是 b85 §19.1 的 `CONFIG_ENC_KEY`）。遗留量级由实测给出：**两个家族合计 77,014 个 / 77.99 GB**——`stepby_it_` **66,515 个 / 66.84 GB**（`65,751 .db` + `375 .db-wal` + `374 .db-shm` + `15 .lock`，其中 65,216 条年龄 >2h）+ `stepby_repo_test_` **10,499 个 / 11.15 GB**。第二个家族不是等它出事才看到的，是照着这条纪律回头复查 `repository::test_support::migrated_db()` 时量出来的：它同样按名字拼路径（`stepby_repo_test_{pid}_{seq}_{nanos}.db`）、同样交给 `mode=rwc`、同样没有删除通道，而模块文档写着"每次调用路径唯一……**用完即随临时目录清理**"（本批第三处"注释与事实相反"——Windows 不会自己清 `%TEMP%` 里应用创建的文件）。磁盘压力不是抽象风险：同轮的两条性能自证是 `libtest` **178.5s → 360.75s** 与 `action-inventory` 最慢页落定 **3.4s → 12.2s**——"系统盘接近写满 ⇒ 绿红由机器决定"与运行前置"可用内存 ≥2GB"是同一条因果。落法两条，且**两条都只住一处**（`src/repository/test_support.rs`；判据住两个文件 = 两个家族必然漂，同一批还顺手把 `integration_tests` 里的实现搬过去、只留调用点）：**① 向磁盘认领**（`create_new(true)`，`AlreadyExists` 即换下一个序号，10000 次全撞则 **panic 而不是继续**——带着可疑隔离性跑完 1600 条比少跑几条危险得多）；认领必须**单独成函数**，因为同进程内计数器单调递增，"序号已存在"这一支在本进程里**结构上打不中**，只能让用例自己指定同一序号两次才证伪得了（⑥ 的"必须有一条真能转红的用例"）。**② 回收通道**（`Once` 一次，排在取路径之前）：只删"本族前缀 **且** 后缀 ∈ `.db/.db-wal/.db-shm` **且** mtime 距今 >2h"，`read_dir` 失败只 WARN 不 panic（**回收是卫生不是判据**，硬失败会让"目录不可枚举"伪装成产品缺陷），删不掉（仍被占用）只计数。三条设计约束各自都有反直觉的地方：**后缀白名单故意窄**——同前缀下还住着 `stepby_it_redis_db_{n}.lock`，那是 Redis 槽位跨进程**独占仲裁本身**、按设计跨轮复用，回收它等于拆掉并行测试的仲裁通道（写成白名单而不是黑名单，是因为 SQLite 将来新增边车名只会"漏删"不会"误删"）；**时刻取不到一律不回收**（`None ⇒ false`，与 `NaN > 容差` 恒 false 同族）；**本轮自己的库不删**（按实登记 **b88 N-I**：删掉失败现场等于把"这轮留下了什么"变成不可复盘，代价是单轮间最多积压 ~330 个库）。五把卫生锁（`integration_tests/it_hygiene.rs`，条数由用例自打，其中一把就是**接线反查** `migrated_db_actually_claims_its_path_from_disk`（只看 `migrated_db` 的**函数体内**有没有认领调用点——模块文档里本来就写着 `claim_harness_db_path`，按全文 `contains` 会匹配到自己那一行而恒绿；另配两条"不得放行"反证：旧的拼名字形状、只在注释里提一句的形状））+ 三条腿各改回缺陷形状的盘上变异：`create_new`→`create` 只红"认领"那条并打印「这一轮读的是上一轮的库」；放宽后缀白名单同时红谓词侧与真实回收侧（后者点名 `stepby_it_redis_db_99.lock`）；`None ⇒ true` 只红"mtime 取不到"那条——A/C 各只红一条 ⇒ 认领与回收是两条独立通道，互不顶班。第一次回收实测 **净删 65,201 个文件 / 释放 ≈65.54 GB**（66,515→1,314、66.84→1.30 GB），剩下的 15 条"够旧"文件逐条都是 `.lock`（按设计保留）。**同批自曝一条方法学事故（台账 §13.7）**：变异还原用 `cp -p` 把 mtime 一起拉回过去 ⇒ **cargo 按 mtime 判"源码比产物旧"而复用了变异体的旧二进制**，于是整跑红在一条早已还原的用例上（假红 + 假归因——我第一时间以为是新判据不稳，差点对着"mtime 取不到"那一支去改判据）。㉖ 那条"还原要连 mtime 一起还原"是为**前端产物新鲜度闸**定的，在 Rust 上方向正好相反：**Rust 侧变异还原 = 内容 `diff -q` 相同 + `touch` 到当下**（配方 RUN-RECIPE §3.99）；三腿搬到单一事实源之后按新配方复验一遍，结果与旧家一致（`_tmp_b88_tsmut_{A2,B2,C2}.log`）。教训的形状可以一句话复述：**"我生成了一个唯一的名字"不等于"我拥有了一个独占的资源"**，凡 fixture 只写不删，泄漏与串库都只是时间问题。
>
> ㊱ **「本轮没出现」这类判据，必须先证明本轮跑过能产生它的那一轮**（2026-10-23 批八十八固化，台账 b88 §14；这是前言 ⑨"口径闸先于内容闸 / 错误提示把人支使去把事实签反"的**第五个断面**，与 ⑯(c)"前置条件不成立的判定是负资产"、⑳"第三种结局是 UNRUN"同族）：b88 收口按 ㉕ 重建并重启 `:8080`（项 H 改了 `stepby-axum/src/**`，后端新鲜度腿要求重构建），重启后那把 70 门禁拿到 **PASS 69 / FAIL 1**，红的正是 `backendlog`：输入是**新进程**的日志 + 窗口 `14:32→14:41Z`（窗口内仅 96 条启动/actgate 流量），判据打 `未登记 0 / 非 tracing 行 0 / 允许表未命中 15 / 停顿 0` + EXIT=1。那 15 条 witness 的逐条读文案全是 deep/main 负路径（`租户闸门拒绝登录`、`id_token_hint 验签失败`、`拒绝：访问令牌不得管理令牌本身`、`IM 机器人渠道连通性测试：配置无效`…），而这一把**根本没有浏览器轮次**——"没出现"是窗口里没有那轮流量的必然结果，不是"该撤销"的证据；照着提示做就是把 15 条真在用的登记删掉，下一轮浏览器套件当场判成"未登记 15 条"（**撤销还不可逆**）。修法是与⑳同方向的加闸而不是放宽：`backend-log-audit.mjs` 新增纯函数 `windowsOverlap(win, dsWin)`，判定窗口与 `deep-e2e-reqstats.json` 自证的最近一次全量轮窗口**不相交 ⇒ EXIT=2 本轮不作数**，文案点名"不相交"并写出需要的动作（把窗口给成覆盖那轮的范围，或先跑一轮浏览器套件）；`main()` 的 FATAL 与 `gateState()` 共用同一份纯函数与同一份文案函数（`overlapGapDetail`，两份实现必漂），且 `--retire-stale` 在 `code === 2` 时**拒绝写文件**，所以这道闸同时保护了那个不可逆动作。四个形状约束各自反脆弱，方向都是"不得把取不到读成结论"：**数据集取不到（`dsWin=null`）不触发**（否则"缺数据集"被报成"窗口不对"，同 ⑲"只有一路输入时不得触发这一支"）、**窗口串不可解析（NaN）不触发**（⑧ 同族）、**窗口终点缺失按覆盖到最新**、**起点恰等于那轮终点算相交**（边界抖动不能变成每轮必红）。自检 **76 → 82 条双向**（新增 6 条含"窗口盖住那轮时同样的未命中必须照常判红"的正控——这道闸只许把 UNRUN 加进来，不许把真信号洗绿）；盘上变异取"把 `windowsOverlap` 改成恒 `return true`"这一个点 ⇒ 自检**恰红那条新用例**、真树 (a) **退回那个假红**（未命中 15 + EXIT=1），两向都对上事故形状，还原 `diff -q` 逐字节相同 + `touch` 到当下。权威读数改用**两份日志按时间拼接**的 `b88_r_union.log`（旧进程 02:01→14:32Z + 新进程 14:32Z→；用途是让允许表的 witness 面覆盖到真跑过浏览器套件的那一段，不是拿两个断面互比），窗口 `02:01→14:52Z` 实测 **8,043 条 / 扫描 70 / 已登记 70 / 未登记 0 / 非 tracing 行 0 / 未命中 0 / 停顿 0**（接缝没产生裸行，重启的 24 秒空档也没被算成停顿——停顿判据要求"静默之后 2 秒内成簇超时"，重启后是启动流水不是积压）。
>
> ㊲ **"权威轮测的字节"与"最终提交的字节"必须用一枚树哈希对上——pre-commit 钩子改写的不是工作树，是结论**（2026-10-24 批八十八收口固化，台账 b88 §11"提交面闭环"行；与 ㉕/㉖ 同族但对象不同：那两条管"产物 vs 源码"，这条管"被测的树 vs 提交的树"）：`stepby-vue` 的 pre-commit 钩子是 lint-staged（`eslint --fix` + `prettier --write`），它会**改写已 staged 的文件再提交**——实测一次改写 34 个文件。于是"我先跑完整轮门禁、然后 git commit"这个顺序产出的台账句子是"权威轮通过了这棵树"，而仓库里落的是**另一棵树**，且两棵树的区别是格式之外的东西无人能保证（prettier 也改字符串拼接的换行、也重排 import）。这条纪律第一次落地时，`vue-tsc` / `eslint` / `vitest` 全在格式化**之前**的树上跑的，而门禁正文里那句"113 文件 / 1357 例"读起来就像已提交字节的结论。落法三步，顺序不可换：① **先手跑钩子要做的事**（`eslint --fix` + `prettier --write`）→ 重新 `git add`；② **重建受影响产物并重跑整轮门禁**（本批 `npm run build:embedded` 后把 `dist/` 覆盖进 `stepby-axum/frontend-dist/`——debug 后端用 `ServeDir` 服务该目录，所以不需要重启 `:8080`，这一点由同一个进程作证而非推断：重构建前后 `:8080` 都是 **PID 30360**，而 final10 里 `actgate` 段首预检打出来的入口已经是新 chunk；但仍需重新确认新鲜度腿）；③ **用树哈希作证**：提交前 `git write-tree` 抢先算一枚，提交后取 `git rev-parse HEAD^{tree}`，**两枚逐字符相同**才算"钩子在提交时一字未改"——这一步是判据，不是仪式：它唯一的失败形态（提交后树变了）恰是本批要消除的那个盲区。产物换名不得被读成"生产码变了"：本批入口 chunk 由 `index-CGYffBhv.js` 变成 `index-xvS8HyCv.js`，两枚各 5,808,225 字节，逐字节对账 **172 字节 / 40 个区间**，逐条归类为 **32 处 `__scopeId`（`data-v-xxxxxxxx`）哈希 + 8 处 `__BUILD_TIME__` 数字位 + 其余形状 0 处**（㉕ 那把"两枚产物字节区间对账"的尺在 JS 上同样管用，且这里比 exe 那一侧更便宜，不用反汇编）⇒ 差异全部是"重排 + 重新构建"的下游。**浏览器面必须有新包上的一轮**：本批 `final10` 里那一把 `actgate` 段首预检打的是"入口 `/static/js/index-xvS8HyCv.js` / 5808225 字节"，也就是 56 页真实交互跑在新包上且判定与基线逐字一致——这一条腿缺了，"deep/main/a11y 跑在格式化之前那枚包上"就只能靠"差异是格式"的推断兜住，而推断不是判据（⑬）。副作用按实登记：钩子会留下一枚 `git stash create` 备份（本批 `fea66fb`，在 `stepby-vue` 的对象库里；`dangling_audit.py` 的 `REPOS` 含三仓所以根仓门禁看得见），它进 ㉙ 那把集合差逐枚定性，**清理不可逆、处置留人工裁定**。
>
| 门禁 | 基线 | 说明 |
|---|---|---|
| e2e 主套件（main.mjs） | 144 features（**b88 全量单轮 `_logs/_main_b88_full.log`（`.exit`=0，段首预检"新鲜且与服务一致"、入口 `index-CGYffBhv.js` / 5,808,225 字节，浏览器会话 04:48:20.783–05:20:14.240 UTC）：`✅ [功能N]` 1257 + `⏭ SKIP` 8 + ❌0 = **1265**，与汇总行 `总计: 1265 通过: 1265 失败: 0 其中 SKIP: 8` 同源互证 ⇒ 本批对 main 零判据漂移（`main.mjs` 一字未动，四项改动全落在 deep / 判据 / 守卫侧）；此前 b87 全量单轮 `_logs/_main_b87_after.log`（`.exit`=0，段首预检"产物新鲜且服务即产物"，浏览器会话 21:54:17–22:26:04 UTC 由点击通道断面自证）：逐条判定行 1257 + 8 + 0 = **1265 断言 / ❌0 / 8 SKIP**，与汇总行 `总计: 1265 通过: 1265 失败: 0 其中 SKIP: 8` 同源互证 ⇒ 与 b86 权威轮**逐数相同、144 个功能逐条同数**——本批项 8（`testAiConfig` 载荷类型改窄）与项 9（8 个只读页 25 处占位 API 清零 + 组合子契约改 fail-loud）对主套件**零判据漂移**，与 deep 侧两对 `deep-verdict-diff`（各 0 翻转，台账 b87 §9.5/§10.1）互为三条独立证据；此前 b86 全量单轮 `_main_b86_full.log`（`.exit`=0、段首产物预检"产物新鲜且服务即产物"、浏览器会话 17:02:18–17:34:44 UTC）：逐条判定行 1257 + 8 + 0 = 1265 断言 / ❌0 / 8 SKIP**（与汇总行 `总计: 1265 失败: 0 其中 SKIP: 8` 同源互证；1257 是 `✅ PASS` 行数、8 是 `⏭ SKIP` 行数）；与 b84 等价单轮 1263 的差 **+2 已逐功能归因**——F45 14→15（新增「平台旋钮 `sys.index.sideTheme` 真实生效」）、F72 18→19（新增「覆盖载体清理收尾」），其余 142 个功能逐条同数；F0 注册表自检单轮 1 行、六段求和 6 行（−5 的既有口径，见本表前言与 b83/b84 那两条）；⚠ 取数一律**按功能求和再对账**，只看总数会把"新增 2 条判据"读成"零漂移"；**b84 六段全量复跑 `_main_b84_all.log`（分片边界由 `main.mjs --plan` 从注册表派生：1-24 / 25-48 / 49-72 / 73-96 / 97-120 / 121-144；六段段首产物预检全部"新鲜且服务即产物"；六条 `=== SEG <范围> EXIT=0 ===` 凭证逐段落盘、`.exit`=0）：190+222+344+223+139+150 = 1268 断言 / ❌0 / 8 SKIP**；⚠ **这 +5 相对 b83 的 1263 不是"新增判据"**——与 `_main_b83_full2.log` 做**逐功能**差集，翻转的只有 `功能 0`（1 → 6），即 F0 注册表自检被六段各跑一次多算 5 条（与本表前言那条 −5 教训同源，取数必须按功能而非按总数）；除 F0 外 144 个功能逐条同数 ⇒ **本批 main 零新增**，项 A 的契约与 UI 判据全部落在 deep-e2e M91（14 条）；分段求和与全量单轮不可直接互比，b84 全量单轮等价值为 1263。**b83 全量单轮 `_main_b83_full2.log`（窗口 18:27:40–18:57:53 UTC，`.exit`=0，段首预检"产物新鲜且服务即产物"，见本表前言 ①）：全量单轮 1..144 求和 = 1263 断言 / ❌0 / 8 SKIP**；⚠ **与 b82 的 1263 数值相同、成因不同**——F0 注册表自检每段各跑一次（六段求和把它算 6 遍、单轮只 1 遍 ⇒ −5），本批 F3 +1、F52 +4 ⇒ 净 +5 正好抵消；取数口径与逐功能对账见台账 b83 §16.1，只看总数会把"新增 5 条判据"读成"零漂移"；**b82 六段全量复跑（跑在重建后的 `frontend-dist` 上，六段段首产物预检全部"新鲜且服务即产物"）：189+222+340+223+139+150 = 1263 断言 / ❌0 / 8 SKIP，且六条 `=== SEG <范围> EXIT=0 ===` 凭证首次逐段落盘**（此前 `_main_b82_all.log` 因脱离启动器把文件句柄当 stdio，MSYS sh 的 echo 全部丢失、`.exit` 还被写成 1 —— 见台账 b82 §12）；**b81 六段全量实测：189+222+340+223+139+150 = 1263 断言 / ❌0 / 8 SKIP / 六段 EXIT=0**；与 deep 同窗口后端日志 3441 条 / WARN 74 + ERROR 2 全部登记（2 条 ERROR 为 M88 指向未启动 S3 的设计内负路径），未登记 0（见 b81 台账 §9）；b80 只复跑受影响功能：F7=8/8、F21+F113 合跑 40/40（均 0 失败），F7 新增 3 条公告状态筛选判据（真实下拉可交互 + 请求确带 `status=1` + 返回集合只含关闭夹具），故 1260 + 3 = **1263 已由 b81 实测坐实**；**b79 在 D 盘新鲜服务上三次六段全量复跑逐段同数：186+222+340+223+139+150 = 1260 断言 / ❌0 / 8 SKIP / 六段 EXIT=0**；b78 为 186+222+**337**+223+139+150 = 1257。**该 +3 已归因，先前写在这里的"来自数据面"是错的、现已按实测订正**：功能级逐段对账（b78 与 b79 同为 `49-72`）得 336 → 339，唯一差异功能是**功能 53（26 → 29）**，多出的三条是 `列表请求带 excludeSource=vital` / `返回行无性能采样` / `默认不含性能采样（开关关）`；这三条由前端提交 `1a88fbe`（"fix(frontend+e2e): 前端错误页默认排除性能采样"，2026-10-20 00:13:58）加入，而 `_main_b78_49-72.log` 产出于 2026-10-19 20:04（早于该提交 4 小时），`grep -c "excludeSource"` 在这份日志里为 **0** ⇒ 差异在**测试代码**，不在数据面；b78 的 1257 与 b79 的 1260 都是各自那个时点的诚实数字，无需互相"解释"。b79 三轮稳定 340 是"同一测试代码 ⇒ 同一数字"，而非"数据态位移一档"的反证（原推断把恒等式当成了证据）。教训：**轮间条数差必须先落到"哪个功能、哪几条、哪次提交"再定性**，"一行未改"这种断言要按功能级 diff 复核——`main.mjs` 该段确实未改，但**同仓前端提交改了同一功能段的判据**，只看单个文件的历史会漏掉跨文件来源（见 b79 台账 §10 N-7 收口）。b77 首次在同一新鲜服务上六段复跑：1257 / 0 / 9，SKIP 全为能力位关/无凭据/无数据行三类；b79 三轮窗口 **ERROR 0**、异常 WARN 22 条 / 6 型逐条为设计内负路径（权限拒绝、令牌不得管理令牌本身、文件预览/下载越权被拒、危险扩展名拒上传、畸形 JSON body、`id_token_hint` 验签失败、租户闸门拒绝登录），`未分类 console error` 六段全 0；批七十四轮 27 新增 F144；注册表自检钉死"编号 1..N 连续 + 无重复 + 用例数===最大编号"，b74 实测 144 项、空洞 0。此前 117 是**空洞**——历史注释里的"F117"是测试债改造标签、从未注册，真实注册数 142 与文档写的 143 长期不符，且全量跑批看不出该洞，只有分段 `--feature=97-143` 的过滤卫生会撞上） | 全业务链路 + 负路径 + F135 运行时 metrics 捕获（5xx 轮内增量/任务失败/DB 池）+ F90 配置快照恢复写后读闭环（b57）+ F136-140 页面覆盖补强（运行监控/变更留痕/我的导航/域名管理/报表看板，含 tab.refreshPage 崩页与 useCrudTable 重置失效两个真实缺陷回归锁）+ **F141 文件页 UI 全链**（b70：工具栏/上传入口/表格渲染/UI 上传落库——上传前后首行对比断言，后端 UUID 文件名故禁原名过滤/UI 删除+API 复核）+ **F142 redirect 防护**（b70：`/redirect/workbench/index` 安全跳转 + `//evil.example.com` 开放重定向不外跳；**b71 实证 F141 抓到真缺陷**：axios 实例顶层默认 `Content-Type: application/json` 使 FormData 被 `transformRequest` JSON 化、文件字节整体丢失 → `POST /system/file/upload` 400 Invalid boundary，修复见 b71 台账 §3.7）+ **b72 F71 抓到限流跨档饿死真缺陷**（敏感操作独立限流 19 档上线后同一客户端打满 `/profile/updatePwd` 桶容量即令 `/system/user/list` 等全站接口 429——根因是桶键只按 (租户,IP) 分档共用；修复为"自有档位走路由级桶、回落 `*` 走共享桶"，见 b72 台账 §3.2）+ **b72 F135 抓到 `stepby_uptime_seconds` 首抓恒 0**（`START_TIME` 在首次渲染指标时才初始化，改由 `build_app()` 打点，见 §3.7）+ **b72 F8 断言去数据量耦合**（`sys_rate_limit` 由 6 行涨到 25 行后"首页可见 `*` 行"必然假失败，改为按 `routePattern=*` 过滤后断"行数=1 + 全局默认 tag"）+ F106① passkeys **成功链**断言强化（b65，原弱断言接受 ≥400 掩盖 origin 失配真因）+ F118② 缺 `SCIM_BEARER_TOKEN` 时 SKIP 而非硬失败（b65，消除环境耦合假失败）+ F25 上传**完整性与数据卫生**（b66：合法头像改用真实可解码 1×1 图、新增"落库图片必须为完整图"断言 IEND/FFD9、用例结束恢复原头像指针；根治 64 字节 magic-only 桩图污染头像指针导致的 `Resource load failed: IMG /user/profile` 每页加载必报）+ 全量结束清理本次运行上传残留（b66）+ **b69 终局捕获闭环**（capture-hub 三通道无论成败终局汇聚：pageerror 计入退出码、可疑 Toast 语义聚合、hub 镜像 console error 按 EXT_NOISE_RE+SW 阻断分「环境噪声/未分类」且未分类数进报告 JSON 轮间对账；F36 sleep→waitBodyText 化消除高负载假失败）+ **b73 F117 深链数字参数闸门**（三入口 × 三判据：畸形 100 位 ID ⇒ 请求**不得出网** + 页面落确定态，对照组"合法不存在的 999999"⇒ **必须照常出网**并给出后端诚实结局；根因是裸 `Number(route.params.x)` 把 IEEE754 折出的 `1.11e+99` 拼进 URL 发成注定 400 的请求，取证 `deep-e2e-net-1792217728192.json`。形状锁 `src/utils/routeParamNumber.guard.test.ts` 全仓禁裸 `Number(route.`，五处接线含 `useCrudTable.restoreQueryFromUrl` 的"往返无损才注入"规则）+ **b74 轮 27 F144 路径段编码 / 深链闸门第六七处 / 回调与页签确定态**（13 支判据：①②③ 自由字符串路径段用 `getKeys` 响应键名原值 ↔ `getValue` 请求路径段 ↔ 响应回显键名**两端闭合对账**（不靠"URL 里有没有 %XX"——那取决于环境恰好有特殊字符键）；④⑤ OAuth 回调**双解码**缺陷（`code` 含 `+`/`%2B` 时不得二次解）；⑥⑦ 第六七处深链闸门（`authRole/{id}` / `authUser/{userId}/{roleId}`）；⑧-⑬ 登录回调落确定态 + 已登录绑定失败不得回跳 `/login`（原 `router.replace` 把已登录用户踢出会话）+ 页签回落集合化。**F144 自查抓到本批自己的缺陷**：新增文案键误写 `t('oauth.oauthBindFailed')` 而所在文件命名空间是 `login` ⇒ 页面显示字面键名，正是本批登记的"i18n 键不可解析"缺陷类。**前端孪生锁本就存在**（`src/i18n/i18n-keys.test.ts`，扫全部 `.vue/.ts` 的 `t('a.b')` 字面量键 + zh/en 叶子集合对等），b74 变异证伪实测：临时塞入 `t('oauth.oauthBindFailed')` 后该锁立刻转红（zh/en 各 2 处缺失）⇒ 缺陷之所以漏到我眼皮底下，是**批次内改完文案没即时复跑 vitest**（攒到收尾才跑），不是缺锁 |
| deep-e2e（deep-e2e.mjs） | **93 模块 / 1366✅ / ❌0 / 32 SKIP / EXIT=0 / 3230.2s（b88 改动后权威轮 `_logs/_deep_b88_full3.log`，`.exit`=0，数据集自证窗口 2026-10-23 07:44:03.481 → 08:37:59.200 UTC；判定行 1398 = 1366 + 32 + 0 轮内自洽，且 93 条"模块结束"行求和 = 1366 / ❌0，与 `deep-e2e-reqstats.json` 的 `totalVerdictRows=1398 / modulesPlanned=modulesAttempted=93 / full=true` 两源互证（逐类型再数一遍：`✅` 判定行 1367 里含末尾那句与逐条目行同形的 `✅ 全部模块通过`，剔除后才是 1366——前言 ⑧ 的同一课）；SKIP 32 == 棘轮基线 32，`--update-skip-baseline-from=…_deep_b88_full3.log` 由**本轮**日志复证并打印"收紧为 32（原 32）"；对同批前一轮 `_deep_b88_full2.log` 跑 `deep-verdict-diff` ⇒ 两轮各 1398 条**逐条一致、翻转 0**（M93 上线时红在自己身上四处已逐条取证并修好，见台账 b88 §4.1，之后才有这一对 0 翻转）；`--plan` 现打分片口径 1-15 / 16-30 / 31-45 / 46-60 / 61-75 / 76-90 / 91-93（M93 = 列表「加载失败」与「暂无数据」的分形）；此前 b87 权威轮 92 模块 / 1358✅ / ❌0 / 32 SKIP / 3122.2s 对改动前轮与 b86 收口轮各跑一对 diff 均 0 翻转（台账 b87 §9.5、§10.1）；此前 b86 全量单轮 `_logs/_deep_b86_full2.log`，数据集自证窗口 2026-10-22 16:07:44.674 → 16:59:17.851 UTC，`.exit`=0；`--plan` 现打分片口径 1-15 / 16-30 / 31-45 / 46-60 / 61-75 / 76-90 / 91-92（M91=口令闸门默认态契约、M92=登录期安全提示框真夹具，9 条），92/92 入场、`deep-e2e-reqstats.json` 的 `totalVerdictRows=1390 / modulesPlanned=modulesAttempted=92 / full=true` 逐字段互证；判定行 1390 = 1358 + 32 + 0 轮内自洽，且逐模块求和 = 1358/0（`grep -o "结束：✅ N / ❌ M"` 求和）；对同批首轮 `_deep_b86_full.log` 跑 `deep-verdict-diff`：翻转**恰 1 条**（M9「无控制台错误」❌→✅）+ 仅新轮 4 条（M9/M12 各一条「前置: 浏览器会话已清除」、M32 两条会话过期冷加载）⇒ 1353 + 1 + 4 = 1358 逐条对得上，无环境耦合漂移；SKIP 32 = 棘轮基线同数，`--update-skip-baseline-from=tests/e2e/_logs/_deep_b86_full2.log` 复证持平（32 == 32）；⚠ 首轮那枚 ❌ 的根因**不是产品**而是 harness 竞态：M9/M12 用 `goto('/logout')`（该前端路由不存在，`curl -i :8080/logout` 回 `text/html` ⇒ 从未登出，只是把应用冷加载一遍）后立刻清 cookie，而守卫的认证链是串行的（getInfo → configKey → getRouters → 布局挂载后的 listTop）⇒ 排在清除之后的请求以 `auth=(none)` 出网 401；诊断实测 getInfo/configKey 带令牌、getRouters（清除后 5ms）/listTop（273ms）不带 ⇒ 同一段代码 b84 全量 0 条 console error、b86 全量 3 条，**结论由毫秒时机决定**（前言 ④）。修法是共用 `e2e/run/auth.mjs::clearSession`（先切白名单页 `/privacy` 卸载布局，再清），并把"清除真的生效"做成前置判据；配方 §3.95**；此前 b84 全量单轮 `_deep_b84_full2.log`，数据集自证窗口 2026-10-21 23:15:29.705 → 2026-10-22 00:03:28.203 UTC，`.exit`=0；`--plan` 分片口径 1-15 / 16-30 / 31-45 / 46-60 / 61-75 / 76-90 / 91-91（M91 = 项 A 口令有效期/强改密闸门的默认态契约与可发现性，14 条），91/91 入场、判定行 1377 = 1345 + 32 + 0（轮内自洽），且 `deep-e2e-reqstats.json` 的 `totalVerdictRows=1377 / modulesPlanned=modulesAttempted=91 / full=true` 与日志逐字段互证（两个来源同数才算数，单源自说自话不算）；对 b83 `_deep_b83_auth.log` 跑 `deep-verdict-diff` 差集**恰为 14 条、全部"仅 B"（M91 全部判据），翻转 0、消失 0** ⇒ 1363 + 14 = 1377 逐条对得上，本批无判据漂移；SKIP 32 = 基线同数，`--update-skip-baseline-from=tests/e2e/_logs/_deep_b84_full2.log` 复证持平并把基线 `note` 指向本轮（该旗标只允许全量单轮）**；此前 b83 全量单轮 `_deep_b83_auth.log` 为 **90 模块 / 1331✅ / ❌0 / 32 SKIP / EXIT=0 / 2894.3s**（窗口 16:12:35–17:00:55 UTC、判定行 1363 = 1331 + 32 + 0 轮内自洽；SKIP 棘轮由 `--update-skip-baseline-from=` 复证 **32 == 基线 32**（持平可写，`skipTightenFromLog` 四条前置全过），基线 `note` 自本批起由工具派生、不再硬编码批次号）；**那批同轮两份全量的 `deep-verdict-diff` 差集 13 条 = 仅旧轮 1 条（M32 那条被拆成四条）+ 仅新轮 12 条（M3×2 / M18×4 / M32×4 / M37×1），逐条都能指到本批一次改名或新增 ⇒ 零"同判据两轮结论不同"，即无环境耦合**，台账 b83 §16.3；点击落地通道首轮对账：deep 9 条失败 / 1 条未救回 / 3 类形状，未救回那一类已登记（M81 对话框关闭动画，`--gate` EXIT=0），main 0 条，见 §16 表）**；上一批 b82 为 `_deep_b82_full4.log`（90 模块 / 1311✅ / 32 SKIP / 2910.4s，`--plan` 现打分片口径 1-15 / 16-30 / 31-45 / 46-60 / 61-75 / 76-90，判定行 1343 = 1311 + 32 + 0；退出码由修好的 `run-detached.mjs` 落 `.exit` 记档，不再是"从正文反推"）**；b81 r3 是 89 模块 / 1282✅ / ❌0 / 32 SKIP 的**分段**全量（`1282 + M90 的 29 条 = 1311`，逐条对得上）；**b81 计数闭环：r2 全量 1263 + 3 条修复后复验 + 新增 M89 15 条 + M73 遮挡锁 1 条 = 1282；逐条判定行 1282 + 32 + 0 = 1314，`deep-verdict-diff` 对 r2/r3 逐条差集恰为 3 翻转 + 16 新键，无其它漂移**；SKIP 32 低于棘轮基线 34，但 r3 是**分段**跑批，未执行 `--update-skip-baseline`（该旗标只允许全量单轮），基线数字留待下次全量单轮再收紧；b80 只跑受影响模块：M25=18✅ + M28=17✅ + M87=95✅ / ❌0 / SKIP 1（M25 CookieConsent 已同意），全量 88 模块未重跑；M87 因新增「未读服务端筛选」7 条 + 卡片分母 1 条 + 2 条夹具收尾，由 b79 的 85✅ 增至 95✅；M25 公告横幅由 1 条 `rows >= 0` 恒真判据改为 5 条构造式判据（建夹具→请求形状→显示最新→删后不显示）；M28 的列表请求排除形状由 `noticeType=F` 改为 `pageSize=1&`（原负向断言随横幅 bug 修复而失效）。**88 模块 / 1231✅ / ❌0 / 34 SKIP / EXIT=0 / 2748.1s（b79 round F 权威轮，工具自曝 0，含 M88 写端点补漏 46 条与新 M33）**；上一轮 r1（87 模块，M88 尚未注册）为 1185✅/34 SKIP/2697.3s，`1185 + 46 = 1231` 逐条对得上；b78 曾记 **86 模块 / 1085✅ / 37 SKIP**（两轮 2737.6s / 2492.1s），二轮在二次增补后跑出 1088✅/3❌，3 个失败全是 IMG 豁免正则锚定 bug（见 b78 台账 §6.6.5），修正则后 M15/31/64 复跑 36✅/0❌（等效 1091✅/0❌）。**b79 另证一条判据自身缺陷**：round E 的 ❌2 全在 M87 菜单页 toolbar（`可见行 8→8` 与 `=244`），根因是"固定 sleep + 采样一次"撞上 244 行整表重建，修法是把采样改成**轮询到落定**并把落定耗时写进凭证（实测 313-328ms），**不是**放宽结论条件——`deep-verdict-diff.mjs` 对 E/F 两份全量日志逐条差集，1265 条里翻转恰好只有那两条 ⇒ 定性有独立证据。失败请求逐条为负路径、后端 WARN 均设计内。SKIP 34 = 棘轮基线同数（48→41→37→35→34，只许降） | 补充深测。**b71 证伪并订正历史基线**：AGENTS/TESTING 自 2026-10-14 记的"84 模块 / 2106✅"不可复现——全量单轮 1053 与分 6 段求和 1054 互证，且全文件 `record(` 调用点仅 1167 处（单次运行不可能产出 2106 条）。**基线数字必须两处同写、每批复跑**，并与断言记录点总量做量级对账（**超出即错**——它是必要条件不是充分值： 实测 `record(` 行里有 99 处在循环体内，一处可产多条，所以"满足上界"不证明没问题，但"违反上界"一定有问题）。 **b79 两次踩到口径**：① 用"按行 `grep -c` 且只数 `record(`"算出 1243，误判 round F 的 1265 条违例并写下 "这条对账不成立"——用回文档口径（**三个记录函数 `record(` / `recordSkip(` / `recordSoft(` 的出现次数之和**， `grep -o` 数出现次数）复算得 **1496**，判据成立、结论撤回（台账 §7.29：引用判据时必须把它自己的定义原文/命令 抄过来执行，不按同名直觉重算）；② 现行值一律现打：模块总数由 `node tests/e2e/deep-e2e.mjs --plan` 现打，不抄历史。 另两条 **sound** 的对账与它并用：**轮内自洽** `PASS + FAIL + SKIP === 逐条判定行数` （b79 round F：1231 + 34 + 0 = 1265）且逐模块求和等于汇总行； **轮间对账**同产物两轮跑 `deep-verdict-diff.mjs` 取逐条 verdict 差集。分片口径**由注册表派生**：`node tests/e2e/deep-e2e.mjs --plan`（b79 起禁手抄边界——M87 落地后手抄的 `76-86` 会**静默少跑最后一个模块**而每段照样报绿，且该命令顺带校验「编号 1..max 连续」；b79 还把 `--plan` 改成**零凭据可用**：`test-config.mjs` 的 fail-fast 发生在 import 期，故改条件式动态导入，真跑路径无凭据仍 EXIT=1）；`--feature=N` 单模块；判据是 `❌ 0` 与 EXIT=0，`失败请求(HTTP>=400)` 需与负路径断言逐条对账。**b72 口径补充（b82 证伪并订正，见本表前言 ⑪）**：原写"单段超 10 分钟被系统转后台时，前台等待完成通知后读整份日志"——实测通知会**提前**报 `completed (exit code 0)`（那是外层 `echo` 的码），且后台进程树本身会被外部回收；不可分段的全量单轮因此必须用 `run-detached.mjs` 脱离进程树启动，等待只探 PID 在不在，结论从日志正文取。**b74 新增退出码判据**：SKIP 分「工具坏 / 环境缺」两桶，`TOOL_BROKEN_RE`（`探针自身异常`、`导航自身异常`、`断言工具异常`、`evaluate 失败`、`工具异常`、`harness` 六个关键词）命中**必须为 0**，非零即 EXIT=1——工具自曝不得洗成 SKIP；SKIP 总数走棘轮基线（只许降，`--update-skip-baseline` 仅在全量单轮可用，分段跑批使用该旗标退出码 2）；每功能落 `deep-e2e-reqstats.json`（按动作聚合的出网请求分布 + 每行 `navs` 分母 + 整份 `full/windowStart/windowEnd`）——**b79 起这一轴已由 `request-storm.mjs` 按"每导航均值"判定**，"采了不判"的形态不再成立（口径与五条判据形状见 `RUN-RECIPE.md §3.67`） |
| a11y 全站（a11y-full.mjs） | **560 检查 / 0 FAIL**（**b88 复跑同数：56 路由 / PASS=560 / FAIL=0 / EXIT=0**（`tests/e2e/_logs/_a11y_b88_r2.log`，09:03:04Z 收尾，段首预检"新鲜且与服务一致"，逐路由求和 56 行 = 560 = 汇总行，且求和前剔除 `总计：` 同形行；本批前端改动是列表失败态与 21+4 处 a11y 站点，未新增路由、未改可访问名 ⇒ 清单零漂移）；**此前 b87 复跑同数：56 路由 / PASS=560 / FAIL=0 / EXIT=0**（`tests/e2e/_logs/_a11y_b87_after.log`，2026-10-22 22:32:06 UTC 收尾；段首预检"产物新鲜且服务即产物"，逐路由求和 56 行 = 560 = 汇总行 `总计：PASS=560 FAIL=0 RECORDS=560`，求和前剔除 `总计：` 那条同形行）；本批前端改动是删桩与类型声明，未新增路由、未改可访问名 ⇒ 清单零漂移；**此前 b86 复跑同数：56 路由 / PASS=560 / FAIL=0 / EXIT=0**（`stepby-vue/tests/e2e/_a11y_r22.log`，2026-10-22 17:44:30 UTC 收尾；段首产物预检"新鲜且服务即产物"（本批重建过 embedded 产物两次：sideTheme 真旋钮 + 401 标记修复），逐路由求和 56 行 = 560 = 汇总行，求和前剔除 `总计：` 那条同形行）；本批前端改动集中在守卫、拦截器与设置/主题组件，未新增路由、未改可访问名 ⇒ 清单零漂移；**此前 b84 复跑同数：56 路由 / PASS=560 / FAIL=0 / EXIT=0**（`_logs/` 本轮日志，2026-10-22 00:42:48 UTC 收尾；段首产物预检"新鲜且服务即产物"，逐路由求和 56 行 = 560 = 汇总行，求和前剔除 `总计：` 那条同形行）；**此前 b83 复跑同数：56 路由 / PASS=560 / FAIL=0 / EXIT=0**（`_a11y_b83.log`，19:02:59 收尾；同样做"逐路由求和 == 汇总行"对账，且求和前必须剔除 `总计：` 那一行——它与逐条目行同形，算进去就翻倍，见本表前言 ⑧），本批前端改动集中在 e2e 判据与 `utils/request` 拦截器，未新增路由、未改可访问名 ⇒ 清单零漂移；**b82 在重建后的 `frontend-dist` 上复跑：56 路由 / PASS=560 / FAIL=0 / EXIT=0**，并做"逐路由求和 == 汇总行"双向对账（逐条 56 行求和 = 560 = `总计：PASS=560`）；**这一条才是 b81 那批视图改动的真证据**——`_a11y_b81.log` 产出于 05:17，而 `frontend-dist` 是 06:37 构建、含 `3592eaf`（07:27）的视图提交，即 b81 记的 560 跑在改动**之前**的包上（台账 b82 §10 的产物新鲜度闸正是为此立的，b82 起四个浏览器入口段段预检）；b78 在 D 盘新鲜服务 + Playwright 1.62.1/Chrome 151 上复跑：**56 路由 / PASS=560 / FAIL=0 / EXIT=0 / 4m43s**，与 b71 同数 ⇒ 清单零漂移；**b81 在布局固定头部、用户页树刷新与任务/代码生成 aria 改动后复跑同数**（56 路由 / PASS=560 / FAIL=0 / EXIT=0 / 4m20s）；**b79 再复跑同数**（56 路由 / 560 / 0 / EXIT=0 / 4m18s，并做一次"逐路由求和 == 汇总行"双向对账：56 行求和 = 560 = `总计：PASS=560`——第一次手算得 1120 是因为把 `总计` 行也算进去了，**同一份日志里汇总行与逐条目行同形，聚合前必须剔除**）。路由清单 b78 收口到 `tests/e2e/route-list.mjs`（`collect-warnings.mjs` 与 `a11y-full.mjs` 共用，禁止再各自内联——两处手抄 56 条时，加页面必有一侧静默漏扫） | views 改动后必复核。**b71 教训：新增 `aria-label` 会撞全页 `getByRole(name)` 定位器**——给 TreePanel 树刷新补 `aria-label="刷新"` 后 F63 的全页 `/^刷新$/` 抢先命中树按钮（点错接口 → `reqs=0` 真回归）；双侧修：可访问名去歧义（`刷新树列表`）+ 用例限定 `.top-right-btn` 作用域。补 alt 同理（b71 修 `/workbench/index` el-avatar 缺 `alt`、`sso/consent` logo；EP `el-avatar` 必须用 `alt` **prop** 才会落到内层 `<img>`） |
| 后端 lib tests | **1679 passed / 1 ignored**（b88 项 H 落地后在最终树上整跑：`cargo test -j 4 --lib` EXIT=0（176.92s，`run-gates.py` 的 `libtest`，`--list` 1680 = 1679 + 1 条 `#[ignore]` 活库方言 smoke）；`integration_tests::` 子集**唯一名 336 条**（`--list` 前缀计数 337 = 336 条执行 + 那条 `#[ignore]` 的活库 smoke）——⚠ 本轮按 `^test integration_tests::` **行数**数出的是 339，多出的 3 行是 libtest 的"has been running for over 60 seconds"提示（上一轮多算 5），取数一律按唯一名字集合并与 `--lib -- --list` 前缀计数互证（前言 ㉘）；本批 `stepby-axum/src/**` **+8 条锁**，逐条点名 = §1 的 3 条 `production_code_must_not_use_unwrap`（unwrap 守卫从 `src/handler` 扩到全 `src` 生产码，见台账 b88 §1.4）/ `backend_fallback_arms_must_name_the_backend` / `backend_arm_judge_is_falsifiable`，**+ 项 H 的 5 条 `integration_tests::it_hygiene::*`**（谓词 10 条双向 / 两个家族各一轮的私有目录认领 / 真实临时目录 0 字节正控 / `migrated_db` 函数体内确有认领调用点的接线反查，含两条"不得放行"反证 / 真实目录上回收器两侧含 Redis 槽位锁不得删；台账 b88 §13、前言 ㉟）——**新增 5 / 消失 0 由名字集合差集逐条点名**（拿本轮 `_tmp_b88_libtest_final.log` 的 `integration_tests::… ok` 集合与红的那把 `_logs_b88_final5.detail.log` 的 ok+FAILED 集合对账，差集恰为 it_hygiene 五条、消失集为空）；红的那一把（1669 passed / 5 failed）的定性是 harness 串库而非产品缺陷，取证与三条腿变异见台账 b88 §13.1–§13.6；`-p governance` **21** / `-p migration` **12** 单独复跑 EXIT=0（这两把不在电池里，按"写了没接线=没写"必须有本地载体）；exe 已重建并重启 `:8080`，`build-freshness` 的三 crate 采集面每段预检自证（前言 ㉕）；`seed_diff` 收口复跑 **漂移 0 / 豁免 89 / PENDING 0**——但这个"同数"是**重建陈旧夹具之后**才成立的，b87 为此新加一道夹具新鲜度闸（前言 ㉚、台账 b87 §10.7）；此前 b86 收口实测 `cargo test -j 4 --lib` EXIT=0，145.6s；`--list` 1672 = 1671 + 1 条 `#[ignore]` 活库方言 smoke；其中 `integration_tests::` 子集 **332** 条——⚠ **按行数的老口径本轮会多算 1**：运行日志里 `it_overlong_request_headers_are_rejected_with_431` 除了 `… ok` 还有一行 `has been running for over 60 seconds`（libtest 的慢测试提示），b83 起记的"按 `^test integration_tests::` 行数数出"在这种轮次就比 `--list` 多 1；**取数一律按唯一名字集合并与 `--lib -- --list` 前缀计数互证**（本轮两侧同数 332）；b85 为 331、b84 为 318、b83 为 311、b82 为 310、b81 为 308；相对 b85 的 +1 = `integration_tests::sys_config_dict::test_config_retired_keys_and_value_domain`（退役键写入必拒 + 值域外必拒 + 合法值照常通过 + 强改密闸门不受影响，负路径一律 `send_raw`，因 `send_json` 在 harness 里断言 code 200）；**`-p governance` 16 → 21**（本批 +5：值域单一事实源 / 退役键不得在册 / 退役+归一 SQL 形状 / **跨语言镜像锁 `side_theme_domain_matches_frontend_mirror`** / 该锁的活性正控 `side_theme_mirror_parser_is_falsifiable`）；`-p migration` **12** 同数；变异证伪实测：把前端 `SIDE_THEME_OPTIONS` 删一档 ⇒ governance 锁 FAILED 并点名两侧集合，还原后 `diff -q` 逐字节一致、21 条全绿；`cargo fmt --all` 与 `clippy -j 4 --all-targets -- -D warnings` 全部 EXIT=0（27.4s），`seed_diff` **漂移 0 / 豁免 89 / PENDING 0**；此前 b85 收口实测（项 L/M 关闭后两轮连跑同数，150.08s / 136.37s），`cargo test -j 4 --lib` EXIT=0；`--list` 1666 = 1665 + 1 条 `#[ignore]` 活库方言 smoke；其中 `integration_tests::` 子集 **331** 条（`--lib -- --list` 按模块名前缀数出；b84 为 318、b83 为 311、b82 为 310、b81 为 308、b80 为 307、b79 为 305、b77 为 300）；**b85 最后一批 +3 = 新锁 `integration_tests/env_discipline`**（真实树：环境改动站点全部落在 `TEST_ENV.call_once` 块内且 `from_file` 排在块之后 + 采集面体量下限；合成双向：块外一处必须点名且行号指对、没有块时不许放行任何改动、"把 dotenv 挪回 from_file 之前"的顺序反例），变异证伪实测：把 `dotenvy::dotenv()` 挪出块 ⇒ 点名 `mod.rs:316 在装载块之外改动进程环境` 并 FAILED，还原后 `diff -q` 逐字节一致、3 条全绿。⚠ 这批之前 `libtest` 曾**并发假失败**：harness 把 `dotenvy::dotenv()` 排在 `Settings::from_file()` 之后，而 dotenv 是**逐行**写环境变量的——本机 `.env` 里 `SSO_ENABLED`(36 行) 先进、`SSO_ISSUER`(38 行) 后进，并发中读到的中间态让 fail-closed 校验直接抛"必须显式配置 SSO_ISSUER"，症状是 3 条 login 用例随机红、`--test-threads=1` 恒绿（见本表前言 ㉒、台账 b85 §19.1）；同一轮还删掉 `scim.rs`/`scim_groups.rs` 的冗余 `set_var` 与 `totp.rs` 那个**与 harness 不同值**的 `CONFIG_ENC_KEY`（注释写着"全部测试写入同一常量，无实际竞争"，事实相反）。b85 收口第一轮曾记 **1662 passed / --list 1663 / 子集 328**（`+44 / 消失 0` 的逐条点名见台账 b85 第 10 节）；本轮 +3 全部来自新锁，无删除用例。⚠ 本轮 `cargo doc` 曾红（`shared_store/gc.rs` 一条指向 `#[cfg(test)]` 用例名的 intra-doc 链接解析不到）⇒ **AGENTS 那行"cargo doc 0 警告"此前没有本地载体**（b70 写成根仓 CI 步骤，而根仓无 remote ⇒ 从未执行），现已补 `run-gates.py` 的 `docgate`（见台账 b85 §19.2）；**b85 +44 / 消失 0**——逐条对账本轮 `… ok` 名字集合与 `_tmp_b84_libtest.log`（那份日志解析出 1618 个名字，与 b84 台账的 1628 不同源，⇒ 总数只认本轮实测，这份差集只用来证"消失 0"）：`config::config_paths` 11（拼错子键的运行时识别：真实模板正控 0 未知道路、深层嵌套逐叶上报、整段未知只报一段、发货模板必须干净）+ `shared_store::gc` 6（编译期区间钳、谓词与读侧同向、0 档关闭、真实文件生产体不丢）+ `initialize::tests::pwd_expire_policy_backfill_tests` 6 + `integration_tests::ai_history_http` 4（删除本人/他人行闭环、**camelCase 重放契约**、越权与未白名单必拒、AI 关闭态删除照常）+ `service::sys_config_service` 3 + `utils::crypto` 2（旧密钥唯一读取口、注入后被隐式路径真消费）+ `service::sso_service` 2（acr/amr 由真实认证强度派生）+ `integration_tests::shared_store_gc` 2 + `integration_tests::oauth_unbind_http` 2（解绑往返闭环、provider 缺失必 400 且不删任何东西）+ `handler::api_contract_guard` 2（**DTO 字段线上名必须显式声明** + 十支合成违规）+ `config::settings` 2 + `integration_tests::sso` 1 + `integration_tests::i18n_keys` 1（`include_str!` 不得被 `tr!` 提取器误认）；上一批 b84 的 +28，材料是"`git diff -U0` 的 `+fn` 行 ∪ 三份新文件的 `#[test]`"再与本轮 `--list` 名字集合取交集逐条点名 = 项 A 判定链 18 条（`common::pwd_policy::tests` 8：过期必须同时具备策略与事实 / 边界"恰好满 N 天"含差一秒反证 / 档位开放度单调 / 非法档回落 off 且只有已知值不告警 / 天数越界回落 0 / 总闸是天花板 / **口令写站点锁** / 写站点锁的活性正控；`middleware::pwd_gate` 3；`integration_tests::pwd_expiry` 7：off 档 `getInfo` 与流量逐字段等价、天数只发事实不拦人、`deny_write` 拦写后自助改密即解闸、`deny_all` 拦读但保留全部出口等）+ 已跟踪文件 10 条（`backfilled_remark_converges_but_admin_text_survives` / `legacy_key_is_renamed_in_place_and_value_survives` / `rename_is_per_tenant_not_only_platform_layer` / `rename_survives_pre_existing_target_row` / `column_backfill_runs_once_and_is_idempotent` / `empty_db_skips_quietly` / `chinese_secret_words_are_masked` / `policy_keys_are_not_masked` / `secret_keys_are_masked` / `unknown_config_keys_capture_typos_but_not_subkeys`）；本轮 `cargo fmt --check` 与 `clippy -j 4 --all-targets -- -D warnings` 全部 EXIT=0；⚠ 这句话原先还写着 `RUSTDOCFLAGS="-D warnings" cargo doc --no-deps --document-private-items` 也 EXIT=0（rustdoc 0 警告）——**那句当时并没有实测支撑**：这条门禁在本地从来没有载体（b70 只把它写成根仓 CI 步骤，而根仓 `git remote -v` 为空 ⇒ 那个 job 从未在任何平台执行），b85 提交后复跑真跑一次就抓回一条断链（`shared_store/gc.rs` 指向 `#[cfg(test)]` 用例名的 intra-doc 链接），现已补 `run-gates.py` 的 **`docgate`** 载体并复跑 EXIT=0（见本表"后端文档门禁"行与台账 b85 §19.2）；`-p governance` 16 / `-p migration` 12 同数，`seed_diff` 由 2 条 remark 漂移收敛到**漂移 0 / 豁免 89 / PENDING 0**（台账 b84 第 7 节）；此前 b83 收口实测，`cargo test -j 4 --lib`，EXIT=0；`running 1601` = 1600 + 1 条 `#[ignore]` 活库方言 smoke；其中 `integration_tests::` 子集 **311** 条（按运行日志 `^test integration_tests::` 行数数出，与 `--lib -- --list` 同集合；b82 为 310、b81 为 308、b80 为 307、b79 为 305、b77 为 300）；b83 **+14 / 消失 0**（逐条对账两份运行日志的 `test … ok` 名字集合：b82 `_b82_cargo3.log` 1586 名 vs 本轮 `_tmp_ct_b83.log` 1600 名，差集恰为 14 条新增、0 条消失）= 契约族 A 7 条（`common::error` 2：`retry_after_header_absent_by_default_and_present_when_set` / `service_error_delegation_carries_retry_after`；`shared_store::local_store` 1：`ttl_distinguishes_present_absent_and_eternal`；`ai::gate` 2：`retry_after_absent_until_first_observation` / `sub_millisecond_holds_never_erase_the_observation`；`integration_tests::totp` 1：`test_totp_verify_lockout_is_429_with_retry_after`；`common::datetime` 1：`notice_read_inserts_always_set_read_time`）+ 方言/时区族 B 7 条（**新模块 `src/common/sql_dialect.rs`** 的 6 条自检：`?`→`$N` 位置改写、字符串字面量内的 `?` 不得动、非 PG 后端原样透传、`IN` 位置序、`stmt_vec` 与 `stmt` 形状对账、"无歧义算子形态 + 裸算子是**钉住的局限**"，另 `common::datetime` 的 `naked_sql_time_source_banned_across_production_code`）；上一批 b82 +6 = `my_session_list_is_owner_exact` 1 条（跨用户会话泄漏回归锁）+ `it_ipl_update_gate_rejects_before_side_effects` 1 条（参数错误 400 契约）+ `prod_scan::selftests` 4 条（注释里的 `#[cfg(test)]` 不得当截断点 / CRLF 偏移逐字节 / 真实文件生产体不丢 / 首属性既有限制钉死）；b81 发布收口曾记 1580/1581；其中 b81 +9 = `cron_compat` 6 条（Quartz `?` / `0/N` 归一与幂等）+ scheduler 1 条 + `sys_job_service` 1 条 + 公告已读索引/仓储 1 条；b81 发布收口 +10 = `common::outbound_client` 10 条（内嵌根集合下限 1 + 空集反证 1 + 回落客户端 1 + 主路径 Ok 1 + 非法配置返回 Err 而非 panic 1 + 组件形状 1 + 错误串自足 1 + 形状锁合成违规 1 + 合规反例 1 + 全仓总锁 1；根因是 `debian:*-slim` 无系统信任库时启动期 panic，见 v0.3.0 发布台账）；b80 为 1561（`--list` 1562）+7 = 公告查询白名单/同源谓词 5 条单测 + `test_notice_visibility_consistency` 1 条 + `test_tenant_nav_remount_after_unmount` 1 条；b79 早前记的 1550/1551 已被本批 §7.21 的 dataScope 守卫用例与 b79 后续改动超过，一律以本轮实测为准；b78 为 1544（`--list` 1545）、b76 为 1538、b74 轮 30 为 1507、轮 26 为 1454、轮 25 为 1447、轮 24 为 1445、b73 为 1437、b72 为 1426、b71 为 1394）+ `-p governance` **16**（独立零依赖 crate）、`-p migration` **12**（独立 crate，`--list` 交叉核对） | 含 initialize schema 等价性总锁（迁移↔兜底全量对账；**b72 实测抓回：新增 `ensure_*` 兜底未登记即红**）+ integration_tests **308**（b81 终值，按 `--lib -- --list` 的 `integration_tests::` 前缀数出；b80 为 307、b79 为 305、b77 为 300、b76 为 293、b74 轮 30 为 281、轮 26 为 277、b73 为 276、b72 为 274；隔离临时库 + teardown，含 retention_cleanup 保留期边界 2 用例、b71 webhook 重试真实投递结果锁 / scim 未知成员按入参序拒绝锁 / scim PUT+PATCH externalId 冲突与超长锁、**b72 敏感档位真实解析锁 + 跨档位饿死隔离锁 + `/health` off 档契约锁 / basic 档形状与脱敏锁**、**b73 公告 markRead 幂等 2 例（重复标已读必须 200 + readUsers 恰 1 行）**、**b79 角色 `dataScope` 档位白名单三档锁（`"1"`/`"5"` 放行、`"9"` 与空串必须 400，且被拒的新增不得落库——按 `roleKey` 回查 0 行）**）+ menu del_flag 归一回归锁（b64）+ webauthn 契约 4（b65）+ handler 防 panic 守卫 2（b66）+ shared_store LocalStore 全 trait 面 15 例（b68）+ **b71 `fail_closed_guard` 7 例**（守卫读取 fail-closed / 审计归属预读必须留痕的形状总锁，与 b66 同族；**b72 +1 例 `background_spawn_tasks_are_guarded_or_explicitly_exempted`**：裸 `tokio::spawn` 必须 panic 隔离**且**超时，或在 EXEMPT 表带理由豁免，扫描窗口止于下一个 spawn）+ b71 质量族回归锁（page offset 矩阵与 i64::MAX 钳制、手机号区域正则表逐项映射 + crate 优先 fail-closed、global_search 3、sys_frontend_error 3）+ **b72 敏感限流三形状锁**（档位 ⊆ router 注册模板 / 严格紧于全局默认 / `{id}` 占位符形态）+ health_probes 11 例 + AI 并发闸与 uptime 起算锁 + **b73 common 授权两把锁**（`migration_path_common_role_grants_follow_policy`：全新库跑完全部迁移后逐条对账，非只读 F 授权必须在例外表内 + 例外必须真实存在且确已发放 + 6 条已知越权不在 / 4 条合规仍在；`fallback_grants_never_use_bare_common_role_values`：兜底源码不得出现裸 `VALUES (2,` 形态；**b74 轮 24 扩为三层**——initialize 全部文件严格 0、对兜底可达的种子体**真调用后判产出语句**（`format!` 模板化的 `(2` 字面量在源码里不存在，字符串锁天生看不见）、migration 历史一次性迁移取棘轮 47 只许降）+ **b74 轮 24 平台专属归属 8 把锁**（`guarded_platform_routes_have_registered_perm_prefixes` 反向钉"挂 `platform_only_guard` ⇒ perms 必被注册表判专属"，含守卫面 ≥20 路由/≥20 perms 的防空转控制组；`platform_only_prefixes_are_all_live` 注册表每条必真有其键；`reverse_lock_is_falsifiable` 变异证伪；`matrix_matches_ledger_doc` 矩阵↔台账文档双向逐条对账（此前注释声称有、实际**不存在**）；`matrix_lookup_prefers_longest_prefix`；`platform_only_registry_and_matrix_agree` 交集必须逐条在册；`governance_runs_after_all_menu_granting_fallbacks` 收回/发放**顺序不变式**（mod.rs 与 harness 双侧）；`common_role_never_holds_platform_only_menus_on_either_path` 新装与存量升级两路径终态 + 对照组"只发放不收回则 4110 必在"）+ **b74 轮 26 锚点↔删除影响面一致性 7 把锁**（`it_opl_delete_anchor_follows_tenant_scope` 四支：纯越权 0 锚点 / 混合请求只为本租行成段 / **平台删他租照常生效**对照组 / 代管行可删；`tenant_range_cleanup_anchors_each_deleted_chain_run` 真实成链 A/B/A/B/A ⇒ 3 段 + 幸存行 verify valid；`oper_log_chain_seed` 纯函数 5 条含"与 `resolve_prev_seed` 闭环 + 单锚点反证"。**判据抽成单一事实源 `segment_chain_runs`，两条物理删除路径共用**；连续性先用两次 COUNT 判定，只在区间内确有幸存链行时加载行 ⇒ 平台保留期清理热路径零额外内存）+ **b74 轮 28-30 入参/文案/凭据四族锁**（① `api_contract_guard` **garde 死规则执行锁**：三档放行（`Validated*` 提取器 / 同函数内 `i18n::validate(&binding)` / 转发到"形参类型为同 DTO 且确实校验该形参"的方法），非零探针 `live_garde_dtos > 40` + 8 支合成违规（含"形参选错""实参写错"两支反例）——此前 5 处 DTO `derive(Validate)` 却用裸提取器接收，规则**编译通过但永不执行**；② i18n 三锁：`every_i18n_key_literal_resolves_in_all_locales`（键字面量必须在 zh/en 双语都能解析——`t!` 缺键时**返回键名本身**，所以任何"与同一 `tr!` 比较"的单测恒绿；探针 `keys > 400`）、`locale_files_have_identical_key_sets`（两份 yml 键集必须相等，`fallback = "zh-CN"` 会把单边键静默漏成中文）、`i18n_key_guards_catch_synthetic_violations`（放错顶层节 / 单边键 / 形状判据 / 扫描器四组合成违规）——实证抓到 `dataRule` 整块 8 键被追加在顶层 `alert:` 之下，所有数据规则报错文案长期显示原始键名；另删 en 侧孤儿 `error.websocket.connected`；③ `middleware/uri_limit` 3 例 + `path_param_decode` 414 契约锁（`msg` 非空、不得含 `error.`、必须回显真实上限 `16384`、不得回显 40k 用户输入）+ `data_rule_service` 长度边界锁（500 过 / 501 拒 / 多字节按 `chars()` 计 / 单测读两份 yml 证明**文案数字与 const 一致且运行时消息逐字等于 yml 文本**）；④ **B6 凭据族**：`utils/password` 显式参数五例（含"默认参数旧哈希在显式参数下仍可验证"）+ `credential_verify_metrics_cover_all_outcome_paths`（5 条结局分支 + 断言指标族真的出现在 `render_prometheus()`）+ Argon2 下限改 **`const _: () = assert!(…)` 编译期钳**（轮 30：常量被调低时构建即失败，不必等有人跑到那条单测——弱档一旦合入则之后每个新口令哈希都低强度且降级是**静默**的，PHC 前缀会跟着常量一起变；该订正由 clippy `-D warnings` 的 `assertions_on_constants` 逼出）；⑤ **测试基线 Redis 建连重试**（与既有 FLUSHDB 重试同口径：Docker Desktop 端口代理在全量 4 线程负载下 PING 偶发超 `cmd_timeout`，轮 30 实测 `path_param_decode` 与 `sso` 两条挂此、隔离单跑恒绿；三次仍失败照样 panic，不是把红洗成绿）；**b77 `ddl_dialect_discipline` 四判据锁**（A=按错误文案判幂等 / B=`INDEX IF NOT EXISTS`（MySQL 8.0 实测 1064 家族）/ C=索引 DDL 必须由 `migration::ensure_index_ddl` 发起 / D=兜底段每条索引 DDL 字面量必须能被 `parse_index_ddl` 解析——判据 D 上线即抓到 `CREATE {kind}INDEX` 插值使存在性探测**静默失效**）+ **b77 `live_db_smoke`**（`STEPBY_SMOKE_DATABASE_URL` 指向真库跑 up→down→up + 兜底段 11 函数 4 轮 + 19 个索引回查数据字典；SQLite/MySQL/PG 三库实测全绿，CI `migration-matrix` 已加"回滚后重放"第三趟与该步骤——方言差异此前从未被任何测试执行过） |
| 后端日志判据（backend-log-audit，b81） | 未登记 WARN/ERROR = 0、非 tracing 行 = 0、未命中允许表 = 0（**b88 收口权威轮：输入换成 §14 的拼接日志 `logs/b88_r_union.log`（旧 :8080 进程 02:01→14:32Z + 重启后 14:32Z→），窗口 `STEPBY_BACKEND_SINCE/UNTIL` 显式给 02:01 → 15:11Z 与 02:01 → 15:25Z 两把**（终点晚于最后一轮浏览器/门禁收尾、早于读数时刻，满足"窗口终点必须早于读数时刻"那条）分别读到 窗口内 **8063** 条（INFO 7993 + WARN 67 + ERROR 3）与 **8194** 条（INFO 8124 + WARN 67 + ERROR 3，全文件 8202 条、窗口外 8 条不参与判定），而两把的结论量逐字相同：扫描 70 / 已登记 70 / 未登记 0 / 非 tracing 行 0 / 允许表未命中 0 / 条件型豁免未触发但生产者仍在 1 / 整机停顿 0 / 允许表 23 条 / EXIT=0（`STEPBY_BACKEND_LOG=D:/Projects/stepby/stepby-axum/logs/b88_r_union.log`）。⚠ §14 之前的那一对断面（单进程 `b88_r1.log`、窗口 02:01→09:10Z = 6906 条 / 扫描 65，电池内那把 08:40Z = 6591 条）**不得与权威轮互比**——输入文件换了（union 才覆盖到真跑过浏览器套件那一段，扫描面因此 65 → 70），把 70 抄成"上一批的 65 变了"就是拿窗口断面当产品事实；窗口换了而结论没换，正是前言 ㉑ 要的形态）；**此前 b87 收口窗口 21:01:00 → 23:00:00 UTC（覆盖 deep 全量 + main 全量 + a11y + action-inventory 两轮，终点晚于最后一轮收尾 22:32Z、早于读数时刻 23:34Z）实测 窗口内 2675 条记录 / INFO 2629 + WARN 45 + ERROR 1（全文件 4801 条、窗口外 2126 条不参与判定）；扫描 46 / 已登记 46 / 未登记 0 / 非 tracing 行 0 / 允许表未命中 0 / 条件型豁免未触发但生产者仍在 5 / 整机停顿 0 / 允许表 21 条 / EXIT=0**（`STEPBY_BACKEND_LOG=D:/Projects/stepby/stepby-axum/logs/b86_r3.log`；⚠ "全文件 4801 / 窗口内 2675"这个落差是同一份日志跨批复用的正常形态，**不得抄成本轮记录数**，也不得与 b86 的 4256 互比——两个不同窗口断面；自检 68 → 76（b87 项 2 把 `producer-kit` 抽成共用纯函数后补的两侧对账）→ **b88 项 I 再 +6 ⇒ 82 条双向**（新增一道口径闸：判定窗口与 `deep-e2e-reqstats.json` 自证的全量轮窗口**不相交 ⇒ EXIT=2 本轮不作数**；6 条 = 1 条 UNRUN + 1 条正控「窗口盖住那轮时同样的未命中必须照常判红」+ 4 条形状反证：缺数据集不触发 / NaN 不触发 / 终点缺失算覆盖到最新 / 起点恰等于那轮终点算相交）；此前 b86 收口窗口 14:22:00 → 18:45:00 UTC（覆盖后端启动 + deep 全量 + main 全量 + a11y + 两次 action-inventory）实测 窗口内 4256 条记录 / INFO 4194 + WARN 60 + ERROR 2（全文件 4271 条、窗口外 15 条不参与判定）；扫描 62 条 / 已登记 62 / 未登记 0 / 非 tracing 行 0 / 允许表未命中 0 / 条件型豁免未触发但生产者仍在 2 / 整机停顿 0 / 允许表 21 条 / EXIT=0**（`STEPBY_BACKEND_LOG` 给绝对路径 `stepby-axum/logs/b86_r1.log`）；⚠ **这个 4256 不是"上一批的 3977 变了"而是读数时刻变了**：批次内第一次读数取于 18:30Z 前后，而窗口终点是 18:45Z、旧 :8080 进程一直活到 18:58Z ⇒ 窗口内那段日志当时还没写进来。WARN/ERROR 与扫描/登记三量两次同为 60 / 2 / 62（动的只有 INFO 吞吐），结论没变。纪律：**窗口终点必须早于读数时刻**（否则统计量仍在动，是前言 ㉑ 的第二个断面），收口复跑一律以门禁正文为准。；本批新增一条登记 = `sqlx::pool::acquire` 慢获取 WARN（实测恰 1 条、`acquired_after_secs=2.3153` vs sqlx 自带阈 2.0，池由 `src/db/pool.rs` 按 `[database]` 构造，**不调高阈值**——调高等于把"池在排队"从观测面抹掉；窄口径锚在 `sqlx::pool::acquire` + "time to acquire exceeded slow threshold" 这一段，真耗尽走的是 `acquire timeout` 错误路径、形态不同不会被吃掉）；**同批改了"未命中"的语义**（前言 ⑯(c) 的延伸）：`producer: {file, contains}` 锚点让**条件型豁免**（错过 03:00 补跑 = 只在标记缺失/超 20h 那一次启动出现；审计留痕导出慢 = 只在真的慢过 1s 时出现）不再被"本轮没出现 ⇒ 撤销"当成废条目——撤销的后果是条件再次成立时判红、把人支使去补回同一句理由；验证不过（文件读不到 / 锚点找不到 / 没挂锚点）一律照旧按未命中红，`producer` 形状坏了（空串锚点 = `includes('')` 恒真）在 `loadAllowlist` 直接抛，自检 **46 → 68 条双向**（含两条真实树正控：两个锚点必须在真源码里找得到），变异证伪实测：把锚点改成不存在的串 ⇒ `未命中 1 / held 1 / EXIT=1` 而另一条不受影响，还原后 `diff -q` 逐字节一致，配方 `RUN-RECIPE §3.97`；此前 b85 收口窗口 06:17:00 → 08:35:00 UTC 实测 窗口内 2840 条记录 / INFO 2747 + WARN 92 + ERROR 1；扫描 93 条 / 已登记 93 / 未登记 0 / 非 tracing 行 0 / 允许表未命中 0 / 整机停顿 0 / EXIT=0**（`STEPBY_BACKEND_LOG` 显式指向 `stepby-axum/logs/b85_r2.log`；窗口由人给但要覆盖整批，见 `RUN-RECIPE §3.89`。**"窗口内 2840"这个数本轮才成立**：此前判据的记录数、级别直方图、非 tracing 行数三个统计量在**整份文件**上统计，收口后后端继续写日志 ⇒ 同一窗口两次跑出 2852 / 3137，而窗口外的一条裸 panic 会把上一轮判红（见本表前言 ㉑、台账 b85 §18）。此前 b84 收口窗口 = 数据集自证 2026-10-21 23:15:29 → 2026-10-22 00:03:28 UTC，实测 947 条记录 / INFO 899 + WARN 47 + ERROR 1；异常族扫描 5 型 / 已登记 5 / 未登记 0 / 非 tracing 行 0 / EXIT=0。此前 b83 收口窗口 16:12–19:45 UTC 实测 **14355 条记录 / WARN 280 + ERROR 8；异常族扫描 132 条 / 已登记 132 / 未登记 0 / 非 tracing 行 0 / EXIT=0**；允许表 20 条逐条带理由。b81 终值为另一断面：**3441 条记录 / WARN 74 + ERROR 2 全部登记**，2 条 ERROR 为 M88 指向未启动 S3 的设计内负路径，见 b81 台账 §9） | `tests/e2e/backend-log-audit.mjs`：把后端日志从"人工 grep"升级为逐条登记判据——ERROR/WARN 默认零容忍，设计内信号必须进 `backend-log-allowlist.json`（`level + 正则 + why`），panic/stderr 裸行同样红，空日志/缺文件 EXIT=2。自检条数由脚本自打（b83 +5 条窗口时区口径：裸串按 UTC 解、`Z` 与 `+08:00` 等价、垃圾串必 NaN；**b85 +11 条"整机停顿"判据 ⇒ 38 条**，见本表前言 ⑳：37.7 秒全静默 + 恢复瞬间 4ms 内 7 条超时/fail-closed、三条 503 的 latency 恰好等于"各自起点到恢复点" ⇒ 期间 `tokio::time::timeout(3s)` 一次都没触发 ⇒ 运行时整体没被调度，属环境停顿，唯一诚实的结论是 `[FATAL] 本轮不作数` + **EXIT=2**（登记成"设计内"= 给真实 503 配永久豁免；判 EXIT=1 = 把人支使去补登记），另配六条"不得算成停顿"的反脆弱，防这支判据反过来吞真失败；**b85 再 +8 条统计量窗口对账 ⇒ 46 条双向**，见本表前言 ㉑：`withinWindowTs`/`filterWindow` 一个过滤器同时管 records 与裸行，窗口内零记录与"日志为空"分文案，定不了位的裸行按窗口内计，变异证伪=摘掉过滤器时自检 4 条同时红且真日志上"窗口内记录"当场变成全文件数）；已接 `run-gates.py` 的 `backendlogsynth`/`backendlog`，日志路径由 `STEPBY_BACKEND_LOG` 显式给（未给 ⇒ UNRUN，不读别的轮次冒充）。b83 两条收口：`--gate` **必须显式给**（此前用法注释承诺了它而代码从不读 ⇒ 加了旗标与没加一样），窗口优先级 `--since=` > `STEPBY_BACKEND_SINCE` > `deep-e2e-reqstats.json` 自证字段（全量轮才能自证）。**b88 项 I 补第三道闸（前言 ㊱、台账 §14）**：显式窗口与那轮 deep 全量窗口不相交时判 UNRUN 而不是判红——重启 `:8080` 之后跑非浏览器门禁，实测会在只有 96 条启动流量的窗口里打「允许表未命中 15 条 ⇒ 必须撤销」，而那 15 条 witness 的全是 deep/main 负路径；照着提示做就是把真在用的登记删掉（撤销不可逆）。权威读数因此改用**同一批次里连续两个后端进程**按时间拼接的 `logs/b88_r_union.log`（旧 02:01→14:32Z + 新 14:32Z→）；§14 落地那把的断面是窗口 02:01→14:52Z = 8,043 条 / 扫描 70 / 已登记 70 / 未登记 0 / 非 tracing 行 0 / 未命中 0 / 停顿 0，**收口权威轮的两把（8063 @ 15:11Z、8194 @ 15:25Z）三量同为 70 / 70 / 23**——见本行行首。 |
| 失败操作判据（oper-log-audit，b81） | 窗口内**失败写操作未登记 = 0**（**b88 收口权威轮：`STEPBY_OPER_SINCE/UNTIL` 显式给 02:01 → 15:11 UTC 与 02:01 → 15:25 UTC 两把，与后端日志同一窗口口径，实测两把逐字同数 921 条操作 / 166 条失败 / 已登记 166 / 未登记 0 / 允许表未命中 0 / 条件型未触发但生产者仍在 0 / EXIT=0**——同数本身就是"15:11 之后库里没有新的失败写操作"的证据；允许表 84 条逐条带理由、本轮零未命中 ⇒ 无退役动作；自检 **41** 条双向（33 → 39 → 41 由 b87 项 2 与"合成夹具必须落在 `os.tmpdir()`、清理后不得留残留"两条钉入）；⚠ 本批同时把该脚本的合成夹具从仓内 `tests/e2e/_tmp_oper_*` 挪到 `os.tmpdir()` 并挂 `process.on('exit')` 清理：原因是**自检一旦中途抛错，函数尾那句清理就跑不到**，b87 实测工作树里留下 4 个未跟踪的合成 SQLite 库 ⇒ 下一次 `git add -A` 就把夹具提进仓（判据自己成了噪声源）。新增两条自检钉住"必须落在系统临时目录"与"清理后不得留残留"；此前 b86 收口窗口 2026-10-22 14:22:00 → 18:45:00 UTC（`STEPBY_OPER_SINCE/UNTIL` 显式给，覆盖 deep + main 全量 + a11y + 三次 action-inventory）实测 770 条操作 / 132 条失败 / 已登记 132 / 未登记 0 / 允许表未命中 0 / EXIT=0**，允许表 84 条逐条带理由、本轮**零未命中 ⇒ 无退役动作**；此前 b84 收口窗口 2026-10-21 23:15:29 → 2026-10-22 00:45:00 UTC（`--since`/`--until` 显式给，覆盖 deep + main 六段 + a11y 三个浏览器套件）实测 552 条操作 / 94 条失败 / 已登记 94 / 未登记 0 / EXIT=0**；允许表 87 条逐条带理由。此前 b83 收口窗口 16:12–19:45 UTC 实测 **1319 条操作 / 214 条失败 / 已登记 214 / 未登记 0 / EXIT=0**；允许表 87 条逐条带理由。b81 断面终值 **770 条操作 / 140 条失败 / 已登记 140**，允许表当时 75 条） | `tests/e2e/oper-log-audit.mjs`：读 `sys_oper_log.status='1'`，窗口内每条失败必须对上一条带 `why` 的**期望失败**负路径；`method + url + error` 三级匹配、能带 `msg` 必须带（否则同端点任何 400 都会被吞）。窗口由 `STEPBY_OPER_SINCE`（UTC，与 `oper_time` 同口径）显式给；未给/库缺失/窗口反向/零操作 ⇒ EXIT=2。可选 `until` 是**日落豁免**（只覆盖已修复缺陷的历史行，之后同类信号未登记即红），不是永久白名单。自检条数由脚本自打（b83 起移除函数体内那条永远走不到的重复 `--selftest` 派发，并由 `e2e_flag_discipline.py` R3 钉住"每脚本至多一条派发"）；已接 `run-gates.py` 的 `operlogsynth`/`operlog`（读运行库 ⇒ `LIVE_DB_GATES`，须在浏览器套件停止后复跑）。b81 实证它抓到 F143 压测请求体缺 `secret` 的 20 条 422（HTTP/断言全绿时只有审计面可见，见台账 §11.5）。b83 起 `--gate` 同样必须显式给。 |
| 点击落地判据（click-failure-audit，b83） | **未被后续同键成功救回的点击形状，未登记 = 0**；采集通道自证必须 OK（**b88 权威轮实测：deep 9 条失败 / 1 条未救回 / 3 类形状、已登记 1 类、未登记 0 类、全部被救回 2 类，main 0 / 0 / 0**，两路断面 deep 07:44:03.481–08:37:59.203、main 04:48:20.783–05:20:14.240 ⇒ 并集跨度 **3.8h** < `BATCH_SPAN_HOURS = 8` 闸（这一支由 b85 前言 ⑲ 立：上一批的"main 0 条"不得当本批的证据），四条输入闸全绿，`--gate` EXIT=0；`--selftest` **29 条双向**；此前 b86 权威轮实测：deep 9 条失败 / 1 条未救回 / 3 类形状、已登记 1 类、未登记 0 类，main 0 / 0 / 0**，两路断面 deep 16:07:44–16:59:17、main 17:02:18–17:34:44 ⇒ 相差 0.46h（< `BATCH_SPAN_HOURS = 8` 闸），四条输入闸全绿（`channelProbe.ok` / `instrumented` / `handleInstrumented` / `methodsPatched === expectedPatched` / `overflow`），`--gate` EXIT=0；b83 首轮实测：deep **9 条失败 / 1 条未救回 / 3 类形状，已登记 1 类、未登记 0 类**，main **0 / 0 / 0**，`--gate` EXIT=0） | `tests/e2e/click-failure-audit.mjs` + `click-failure-allowlist.json`（`source/tag/method` 精确 + `selectorRe` 锚定 + `messageRe` 窄匹配 + 逐条自足 `why`）。这一条补的是"点击返回 ≠ 点击落地"的**运行时**通道：AGENTS 前端归一规范第 3 条要求 `请求数=0` 必须 AND `这次点击真的落地`，此前只有采集（`capture-kit` 打补丁到 `_Frame.prototype`/`_ElementHandle.prototype`，12 个方法，`probeClickChannel` 三通道各 +1 自证）而没有判定载体 ⇒ 采集了不判=没判（同⑩）。四条输入 fail-closed：`channelProbe.ok`、`instrumented`/`handleInstrumented`、`methodsPatched === expectedPatched`、`overflow`（容量打满=证据被截断，不得判通过）；另判 `full`/窗口/`PASS+SKIP==逐条判定行`自洽。允许表只收**未被救回**那一桶（同键后续点击成功 = 已证伪，只打 ℹ），`--retire-stale` 删除本轮没再出现的条目。b83 收口补 ⑳/⑳b：允许表 `messageRe` 比对的是 `msgFull` **整段**而非给人看的 160 字符样本——否则"截断处正好切掉关键子句"会让一条真实形状永久对不上。**b85 补两路断面对账（本表前言 ⑲）**：deep 与 main 的断面相差超 `BATCH_SPAN_HOURS = 8` ⇒ `[FATAL]` + UNRUN 并点名陈旧那一路需要的动作（实测抓到 main 断面停在上一批 18:27~18:57 而判据照打"0 条 ⇒ 通过"，因为分段轮只写 `*.incremental.json`）；单路输入不得触发这一支。`--selftest` **27 条双向**（24→27，新增 ㉑/㉑b/㉑c）；已接 `run-gates.py` 的 `clicksynth`/`clickfail` 与 `ci.yml` 的 `doc-gates`（自检不依赖日志，本体读两套件各自 `screenshots/*-clickfails.json`，落盘路径已按脚本位置锚定，见台账 b83 §14a）。 |
| 动作清单与行内动作面（action-inventory，b87 扩） | `--gate`：路由数不得减、`coverage` 不得降（容差 1pp）、`totalBacklog`/`totalStateLocked` 只许降（各容差 2）、**`rowSurfaceCoverage` 不得降（分母固定取基线 `rowPerRoute` 的 Σt，退步必须同时超相对容差与绝对下限 `rowSurfaceMinLostActions=3`）**；另有五条 UNRUN 通道：读数未落定 / 兜底通道占多数 / tab 按两次仍未落地 / 落定与随后采集自相矛盾 / 跨口径基线；`--selftest` 条数一律由 `actsynth` 自打（b88 断面：落定 13 + 接受 13 + tab 标签落定 6 + 生效路径反查 14 + 掩码正控 4 + 其余各族）；现行基线 `sampling=settled-poll-v3` / **56 页 406 动作** / 覆盖 100% / 点击证据 338（83.3%）/ `Σt=59` / `Σc=59` / `backlog 46` / `stateLocked 22`（b88 终值：`--gate` 那一把与写基线那一把**同数**，且 `✅ 逐页明细与基线完全一致`、56/56 页走请求静默通道、时间兜底 0）；相对 v1 基线净 **+6**（11 页有变）正是逐 tab 采集补回来的，而 **`rowPerRoute` 逐页对账 0 处变化** ⇒ 新尺**没有**抬高承诺面的分母（"换尺"不得顺手变成"换判据"，前言 ㉗）；**已知缺口 b88 N-H**：非行内的控件面动作**总数**下降无闸（`/tool/build` 8→6 可由跨 tab 同名去重解释，`/tool/swagger` 3→1 不能——静默尺只数主文档的 `xhr\|fetch`，iframe 内的加载不在这一面上），而 `coverage` 是"扫到的动作里覆盖了几个"、分子分母一起缩 ⇒ 这一栏看不见"控件被删了"；**分因必须分视图**（b88 §9.4）：`r` 只代表默认视图（`rowCount` 刻意不跨 tab 合并，否则页面身份会串——b78 踩过），而 `t/c` 来自逐 tab，于是 `{t:1,c:1,r:0}` 这种条目看着自相矛盾，而旧文案"本轮 0 行 ⇒ 需要配数据夹具"在实测的 `/monitor/cache`（`rt=29`：那个 tab 本轮有 29 行）上是**假话**，照着做就是把"缺覆盖"修成"造一批本来就存在的数据"。现加 `rt`（行内动作被扫到时所在视图的最大行数，基线条目 `{t,c,r,rt,e}`），分因三岔：`r=0 且 rt>0` ⇒ "缺的是覆盖或用例，不是数据；不得据此配夹具"、两者都 0 ⇒ 才说要夹具、`r>0` ⇒ 控件被删或用例文案变了；**判定与分母一字未动**（那是修一句话，不是放宽闸）。自检多一族 4 条双向（含"断面缺 `rt` 且 `r=0` 必须照常说要夹具"的反证：取不到不得读成有行），盘上变异 `anyRows` 退回 `r` ⇒ 当场红在 ① 那一条 | b87 项 5 补的是 `coverage` 看不见的那一半：**行内动作只在有数据行时才存在于 DOM**，一页本轮 0 行 ⇒ 分子分母一起缩、`coverage` 仍 100%（b86 实测 `/system/msg/channel` 动作 12→7——⚠ **b86 当时把差异归因成"那轮该页 0 行、差异由数据态决定"是错的**：同码同库连跑两把分别读成 0 行/7 动作与 3 行/12 动作，而服务端 `list` 恒回 `total:3` ⇒ 坏的是**采样时机**（`domcontentloaded` + 固定 `sleep(1400)` 读到加载中的表），用来归因的那个 `rowCount` 本身就是坏尺的产出。订正见前言 ㉗ 与台账 b87 §5.3）。判据取"分母来自承诺（基线）、分子来自事实（本轮），并按基线 t 封顶"，于是"数据没了"必然判退步、"给这页补数据"必然把数升回来（棘轮只许升）。两条腿同 `request-storm` 的 `MIN_STORM_REQUESTS` 一族（前言 ⑱：近零分母上的相对容差是噪声放大器；本轮实测分母仅 59 ⇒ 1pp ≈ 0.6 个动作）；低于下限的缩水**留痕不静默**，判红与判绿两条路都打印。口径闸 `baselineShapeGaps` 同时核 `rowPerRoute` / `rowSurfaceCoverage` / **参数与本常量一致**，缺或不一致 ⇒ EXIT=2（UNRUN）而不是判红（前言 ⑨）。`--update-baseline` 先比后写，旧格式基线走口径迁移通道落盘（b87 实测第一轮就是这么落的）。自检的真实树正控读已提交基线：`Σt>0`、`rowSurfaceMinLostActions` 等于本常量、**记的覆盖率等于按明细重算**——这条上线第一次就 EXIT=1 抓到"基线是加参数之前那轮写的"（前言 ⑥ 的"反脆弱必须配正控"在真实文件上的版本）。**判据自己也曾是环境耦合的那一条腿**（本批收口时被抓；前言 ④ 的第二个断面——第一断面在用例侧的骨架屏，这一断面在判据自己的采样器上）：读数原先是固定 `sleep` 后采一次 ⇒ 同一份码、同一份库连跑两把给出 56 与 59 两个分母，而这个数喂给"只许升"的棘轮。修法不是放宽基线而是换尺：`waitTableSettled` 每 250ms 采一次，**接受条件取"距最后一次 XHR/fetch 事件 ≥ QUIET_MS 且同一读数已维持 ≥ STABLE_MS"**（b88 v3：在飞计数只进凭证不参判——导航期被 abort 的请求永不 `finished`，实测把 `/system/user` 用 `在飞 1` 钉满 20 秒；WebSocket 不计入静默——本仓布局常驻 WS，计入就永不静默；Vue 渲染排在响应之后，所以"网络静默"单独不足以判终态，实测 518ms 那一轮静默够久、读数两拍相同，第三拍仍从 `行 0 表 0` 变 `行 2 表 1`），未落定 ⇒ `[FATAL] n/56 页表格读数未落定 ⇒ 本轮行内动作面不作数` + **EXIT=2（UNRUN）** 且排在任何内容比对之前（前言 ⑨）；换尺的副作用（v1 那一次在同一页多扫出 5 个动作 ⇒ `backlog 46 → 50`；b88 的 v3 又把它带回 46）由口径戳 `INVENTORY_SAMPLING` 走"迁移通道"，而不是被内容比对判成退步（前言 ⑩"换判据必须与重生成基线同批"）。载体：`run-gates.py` 的 `actsynth`/`actgate` + `ci.yml` 的 `doc-gates`（b87 补）。台账 b87 §5、§5.3，配方 RUN-RECIPE §3.100 |
| console 豁免账判据（`tests/e2e/console-allowlist-audit.mjs`，b88 新增，`--selftest` **27 条双向**：装载 9 + 判定 12 + 正控/反证/自证 6） | `--gate` 判四件事，b88 权威轮断面：**表 11 条 / 命中条目 11 / 条目命中合计 16 次 / 主通道 16 / 整页兜底 0** ⇒ PASS；输入侧六类一律 **UNRUN**（缺数据集、非全量轮、窗口反向、模块没跑全、旧格式缺快照、通道计数非数字） | 立项原因是 console 状态码豁免是**第五张没进"逐条自足理由"纪律的表**（原先是内联字典：31 个 URL 前缀、0 条理由），而它比另四张多一个隐身面——一条**永远匹配不到**的豁免（被同状态另一条 URL 结构性遮蔽）与天天在用的豁免在源码里逐字节同形。落法三层：① 外置成 `console-allowlist.json` + 装载即校验（形状 / `producer-kit` 逐条自足理由 / 重复文案组 / 遮蔽对账）；② 运行侧把"逐条 ownUrl 主通道"与"整页集合兜底"**分开计数**并连条目命中数落盘——b87 那句"兜底不得变成主通道"当时是**承诺不是判据**（前言 ⑮）；③ `--retire-stale` 给出零命中条目的动作通道，b88 据此退役 20 条（b86 `clearSession`、b87 项 9 占位 API 清零、b88 项 C 会话过期通道三次修好之后留下的残渣；整轮 0 条未豁免消息、0 失败作证），31 → 11 且**逐族定性写在台账 §10.1**。另一条自曝：摘掉"数据集缺失 fail-closed"后自检**直接崩在 TypeError**，EXIT=1 是对的但"红在哪条"丢了（前言 ⑩ 的第三个断面）。条数下限也从此不再是记住的数字：原先写死"表 ≥25 条"，与本工具自己的退役通道顶死（退役 20 条后红在"只有 11 条"），现改为"**上一轮命中过的每个 id 都必须在册**"——表被截断必然丢掉一个真命中过的 id，合法退役不会 |
| API 载荷类型守卫（`src/api/ajaxResultType.guard.test.ts`，b87，**7 条双向**） | 读取类声明裸 `Promise<AjaxResult>` / `Promise<TableDataInfo>` = **0 处**；`getConfigKey` 结果被读 `.msg` 的站点 = **0 处**（b87 实测由守卫自打：`采集面 53 个 .ts / 读取类声明 123 条（带泛型 114）/ 裸返回 0 处 / msg 站点 0 处 / msg 腿文件面 500 个`——**条数一律由守卫自己打印，文档不抄**） | 立的案是 b86 §6：`getConfigKey` 返回裸 `AjaxResult`（`data?: unknown`）时，调用点把 `msg`（恒为"操作成功"文案）当初始密码用，类型层毫无信号。**原方案的"132 处裸返回棘轮"被动手前的测量证伪**：那 122 处全是 `del/update/add/change/clean/revoke…` 这类写操作，成功响应结构上没有载荷；三个像取值的裸站点（`testChannel`/`dataScope`/`verifyTotp`）读实现后确认只消费成败。所以判据钉的是**真正被违反过的那条约定**（reader 必须写载荷类型，今天 0 违规），不是"从 132 往下爬"（前言 ⑯(c)：前置条件不成立的判据是负资产）。"写操作裸返回必须不报"签进了合成反例——否则下一个 `delXxx` 会红在无关处，照着提示补 `<unknown>` 等于把事实签成与判据一致。**盘上变异抓到的是判据自己的洞**：msg 腿第一版只收 `.ts`，而所有消费点都在 `.vue` ⇒ 把 `response.data` 改回 `response.msg` 后照常绿；修法是 `collectSources(dir, ['.ts','.vue'])` + "视图必须在这条腿的面里"的断言。两次变异各自独立转红、另一条腿保持绿（腿的独立性也在判据里），失败文案点名到行（`src/views/system/user/index.vue:965 response.msg`），还原后 `diff -q` 逐字节一致。mtime 陷阱见前言 ㉖ 与 RUN-RECIPE §3.99 |
| 悬挂提交审计（dangling-audit，b87） | 基线之外的**新增不可达提交 = 0**（b88 收口实测合计 **16 枚**、全部在基线内，`✅ 无新增不可达提交`；基线 `docs/optimization/dangling-audit-baseline.json` 记 b86 的 13 枚 + b87 三段提交新增的 2 枚 + **b88 提交 `stepby-vue` 时留下的 1 枚（`fea66fb`）**，16 枚逐枚带 `dispositions` 证据、空证据 0 条）；`--selftest` **17 条双向**（12 → 17 = b88 收口给"登记通道"补的五条，见说明列；条数由脚本自打） | b86 §12 那次"13 枚 lint-staged 备份有没有落下内容"是一次人工分层取证（133 文件 → 602 行 → 70 行 → 13 行四把尺，前三把都是错的尺），**且台账里一个 SHA 都没记** ⇒ 本批想答"有没有新的"时 `comm` 拿空参考集把 13 枚全报成"新增"（前言 ⑥ 的"否定面必须先证明 X 在采集面里"撞在审计自己输入上）。现做成集合差：可达性一律 `--branches --tags`（b86 实测用 `--all` 会把 `refs/stash` 算进参考集合 ⇒ "从未提交"看起来"已着落"），全程只读（`--lost-found` 会往 `.git/lost-found/` 写派生文件）。判红只在一件事上：出现基线外的新枚 ⇒ 必须重做分层回查；基线里的枚消失只打 ℹ 并写明"清理不可逆、须人工裁定"（b86 N-5）。自检在临时仓里造 A/B 夹具并**永久复现那条 `--all` 假绿**（挂 `refs/stash` 后 `--all` 含 A 而 `--branches --tags` 不含），另配"两口径无差异 ⇒ 夹具没造出来"的失效检测。**收口期补的一处结构缺陷**：`--update-baseline` 原先把 `note` 写成一句常量，每次落基线都**覆盖**掉人工写进去的逐枚定性 ⇒ "证据"没有生效路径（写了没接线=没写）；现证据放进 `dispositions`（sha ⇒ 一句自足证据）并原样携带，`missing_dispositions`（登记了却没证据）与 `disposition_violations`（短证据 / `同上` 类指代）两路都**拒绝落盘**——口径与 §6 那把共用尺一致。**b88 收口抓到同一把工具的第二处"提示没有动作通道"**（前言 ⑩/⑮ 的那一族这次长在审计工具自己身上）：`--update-baseline` 直接复用判定侧的红，而那句红的内容正是"有新增枚 ⇒ 先去回查再来登记"——于是**即使证据已经按提示写进 `dispositions`，登记仍然被同一句话拒绝**，通道 100% 打不中（实测：`fea66fb` 的回查结论是"树哈希与 `stepby-vue` HEAD 逐字符相同 ⇒ 未携带任何未提交内容"，写进基线后跑 `--update-baseline` 还是 `EXIT=1`）。修法是把两条通道的判据分开而**共用同一份新鲜集合与同一个证据谓词**：`audit()` 改为返回 `(结构性红, 提示, 断面, 基线外的新增枚)`，`disposition_acceptable()`（非空 / ≥12 字符 / 无跨条目指代）同时喂 `disposition_violations`（落盘前的形状闸）与 `unbacked_fresh` / `backed_fresh`（登记通道），门禁本体 = 结构红 + `fresh_red_messages(新增)`（**照旧见新增即红**，登记证据不能替判定放行），登记通道 = 结构红 + `unbacked_fresh`（只拒绝没证据的那几枚，有证据的打 `ℹ 本轮登记新增枚：…` 再落盘，登记不得静默）。五条双向进自检（没证据必拒 / 有证据必放行 / 指代证据照常拒 / 本体与通道**方向刻意相反** / 两通道划分守恒 = 有证据 + 没证据 === 全部新增）。**盘上变异各红一条腿**：`unbacked_fresh` 改成永远空集 ⇒ 登记侧四条同时红而本体那条保持绿；`fresh_red_messages` 改成永远空集 ⇒ 只有本体那条红且真仓当场把 16 枚（含未登记的 `fea66fb`）报成 `✅ 无新增` EXIT=0（这就是被摘掉的那条假绿形状）。第二次变异还顺手抓到**自检自己的一处脆**：detail 参数写的是 `fresh_red_messages(...)[0][:80]`，变异让它返回空表 ⇒ 自检崩在 `IndexError` 而不是点名用例——EXIT=1 是对的但"红在哪条"丢了（§10.2 那条自曝的第四个断面），改成 `(_fresh_msg or ["<本体一条红都没报 ⇒ 新增被静默洗掉>"])[0][:80]`。真仓第一次用它就是在自己头上：三段提交后 lint-staged 新增 2 枚备份 ⇒ 判红 ⇒ 定性（`919a990` 的树哈希与 `HEAD^{tree}` 逐字节相同；`b0e23ea` 与 `HEAD` 差 21 个文件，20 个去空白后相等，剩 `RUN-RECIPE.md` 是 prettier 规整表格分隔行，**按逐格文本序列对账 142 行完全相等** ⇒ `git diff -w` 与"去空白相等"都不够，尺的粒度必须是语义单元）。载体：`run-gates.py` 的 `dangsynth`/`dangaudit`（电池 65 → 67 → 68 把：b87 项 7 加 `dangsynth`/`dangaudit`，收口期再加 `seedsynth`；**b88 → 70 把** = `consolesynth`/`consolexempt`）；**`ci.yml` 故意不接本体**——新克隆的 `.git/objects` 不含本机不可达对象，集合差在 CI 里无意义，这条边界写在文档而不是藏在注释里（前言 ㉙） |
| 后端文档门禁（cargo doc） | 0 警告 | b70 新增 CI 步骤：`RUSTDOCFLAGS="-D warnings" cargo doc --no-deps --document-private-items`；防 rustdoc intra-doc 链接纪律回归（serde 别名如 `[beginTime]`、正则片段、`<Reader>` 泛型、公有链私有项均须反引号代码 Span 或全路径链接；b70 实测 107→0）。**b85 补本地载体**：这条此前**只有 CI 步骤、而根仓没有 remote ⇒ 那个 job 从未执行**，`run-gates.py` 里也没有，于是"0 警告"是没有生效路径的承诺——b85 提交后复跑真抓回一条（`shared_store/gc.rs` 用 `[`测试函数名`]` 指向 `#[cfg(test)]` 里的用例，rustdoc 解析不到私有项）。现由 `run-gates.py` 的 **`docgate`** 常驻执行（`RUSTDOCFLAGS` 走新增的 `GATE_ENV` 通道单独传，并写进日志留痕；实测不带 flags 的 `cargo doc` 之后 `docgate` 仍真跑 24.6s ⇒ flags 参与 fingerprint，不会被缓存洗成恒绿；变异证伪：断链改回 ⇒ `FAIL(101)` 并点名 unresolved link） |
| 前端单测（vitest） | **113 文件 / 1357 例**（b88 实测 `npx vitest run` 全量 EXIT=0，21.8s；b88 **+3 文件 / +29 例** = 三把新守卫 `listEmptyLoadError.guard`（项 D：加载失败态与空态的分形）+ `a11yClickTarget.guard` + `a11yAriaExpanded.guard`（项 E），三文件单跑实测 **21 例**，加 `useCrudTable.test.ts` **60 → 68（+8）** ⇒ 21 + 8 = 29；⚠ 这里差点写错：按 `it(` 静态行数对账得 +9，而该文件有两处 `for…of` 包 `it(` ⇒ **静态行数不等于用例数**，用例数只能由 runner 给（前言 ⑬"锁的输入必须实测"在计数面上的断面，台账 b88 §11）；此前 b87 **+2 文件 / +13 例** =  `src/api/ajaxResultType.guard.test.ts` 7（项 4：读取类必须声明载荷泛型、`getConfigKey` 不得读 `msg`，含采集面自证与两条腿各自独立的盘上变异）+ `src/composables/useCrudTable.stubApi.guard.test.ts` 6（项 9：只读页注入给组合子的桩槽位必须 0 处——逐属性括号深度扫描 + 逐文件差异法活性 + 组合子本体"1 定义 + 4 调用"与两处可选契约反查）；b86 实测 108/1315，15.0s；b86 **+1 文件 / +16 例** = `src/utils/request.sessionExpired.test.ts` 8（401 两条通道的**产出形状** + `/login`、`/lock` 两个不得带标记的对照组 + 静态锁"裸写会话过期 Error 必须 0 处"，含合成违规与反证）+ `src/permission.test.ts` ④ 组 +1（**拦截器真实产出的形状**：只有 `httpStatus`、没有 `response`）+ `src/store/modules/settings.test.ts` +7（sideTheme 值域校验 / 用户选择优先 / 平台值不覆盖用户 / 样式应用与复原）；⚠ 该锁上线前 ④ 组那条 401 夹具是"生产码从不产出"的形状，于是守卫里 `logOut` 分支**绿着死**——见前言 ㉓；此前 b83 为 107 文件 / 1299 例（b83 **+5 文件 / +39 例** = `src/composables/useRetryAfterLock.test.ts` 13（429 退避倒计时：秒数来源、无头回落、上限钳制、卸载不再计时、对照组）+ `src/utils/request.retryAfter.test.ts` 7（真实 service + 桩适配器：429 带/不带 `Retry-After`、400 带同名头**不得**挂字段、头值非数字回落）+ `src/utils/e2eBrowserBoundary.guard.test.ts` 6（前言 ③ 的边界守卫：`markClickLanded` 不得写在 `page.evaluate` 回调里等四类形状）+ `src/utils/e2eLocaleLabelSpacing.guard.test.ts` 6（zh-CN 字面带空格标签必须成对给双语形）+ `src/utils/e2eCwdPath.guard.test.ts` 4（`tests/` 下禁 `process.cwd()` 反推仓根）+ 既有 `e2eClickPolicy.guard.test.ts` 3→6；b82 为 102/1260（+1 文件 / +3 例 = `e2eClickPolicy.guard.test.ts`（N-8 的静态守卫：全 `tests/e2e` 含 `modules/` 的 `force: true` 必须 0 处、合成违规必须被抓、注释/`force: false`/`fs.rmSync` 不得误报）；b81 为 101/1257（+1 文件 / +2 例 = `src/i18n/tooltipAria.test.ts`（可访问名必须可解析、禁止把键名当 aria-label））；b80 为 100/1255、b79 为 100/1253、b77 为 99/1244、b74 轮 30 为 95/1212、b73 为 93/1203、b72 为 92/1162）；全 src 默认口径 **见 `TESTING.md` 覆盖率表**（b72 实测 语句 69.30 / 分支 62.86 / 函数 55.80 / 行 70.33；b73/b74 增量以闸门类纯函数与形状锁为主，本批 `--coverage` 值随下行刷新） | 覆盖率工程：b65（websocket/Tour/CommandPalette/TaskProgress 47 例）+ b67（layout/* 与 HeaderSearch 60 例，补齐此前 0–3% 的最大洼地，超注册 65% 目标）+ b71 上传链契约锁（`utils/request.upload.test.ts`：真实 service + 桩适配器断言"FormData/Blob 载荷不得带 Content-Type、FormData 不得被 transformRequest JSON 化"，含变异证伪与全仓"禁手写 multipart 头"静态守卫——实例顶层默认 Content-Type 自 initial commit 起污染所有上传，只有经 `service` 的 UI 上传链才会暴露）+ **b72 导航守卫与权限指令全分支锁**（`src/permission.test.ts` 17 例覆盖白名单/无 token/无角色/动态路由失败/`next(false)`/redirect 转义契约六支；`hasPermi.test.ts` 19 + `hasRole.test.ts` 21 例抓到**真缺陷：恢复显示分支把基线采集写在 `display='none'` 之后 ⇒ 权限由无到有后按钮永久隐藏**，含四原值 `it.each` 驱动矩阵与 `hide()` 形状锁（先采集后隐藏、裸写 none 仅 1 处），变异证伪；`unhandledPromise.guard.test.ts` 全仓 `.then(` 无 `catch` 静态守卫；`useTreeNode.test.ts` 锁"丢数据必须当场可见"）+ **b74 `src/api/urlPathSegment.guard.test.ts`**（URL **路径段**拼接自由字符串必须 `encodeURIComponent`：`#` 会截断片段、`/` 会多一层段、`%` 会二次转义 ⇒ "清理/查询指令静默作用到另一个目标"；判据只覆盖形参类型可为 `string` 的站点（数字 ID 结构上不可能含这些字符，改编码纯属噪声——本仓 85 处路径拼参全是这一类），豁免条目必须带理由，当前仅 1 条 `reportBoard.sourceKey`）+ **b74 `src/composables/useMobileFilter.binding.test.ts`**（移动端筛选接线锁：同文件内出现 `v-if/v-show="showSearch"` 控件 **且** `:inline="true"` 表单 ⇒ 必须调用 `useMobileFilter(showSearch`；含孤儿接线反查、体量探针 `candidates >= 30`、3 支合成违规 + 3 支合规不报的反例；实测 36 处合规 / 0 违规 / 0 孤儿。此前立案写的是"页面数量相等"，那种判据换个写法就红或换个写法就漏，改成**按控件点逐个对账**）；**用例预算不得是环境耦合**（b88 §12：默认 `testTimeout` 5s 与实测最重一条 4281ms 只差 1.17 倍，整跑门禁时 5 条超时红、隔离复跑全绿 ⇒ 现 `vitest.config.ts` 取 30s，`retries` 保持 0；耗时一律取 `--reporter=json` 里 vitest 自己给的 duration，不按表外推断） |
| 补漏门禁 | perf-budget 6/6 / duplicate-deps / ux-compat 11/11 | 前端体积预算/依赖重复/三视口 UX |
| **常驻扫描器二十三把（b74 起有 CI 载体；⑦⑧⑨⑩ 为 b79 新增、⑪ 为 b81 新增、⑫⑬ 为 b82 新增、⑭⑮⑯⑰⑱⑲⑳ 为 b83 新增、㉑㉒ 为 b84 新增、㉓ 为 b88 新增）** | 断言棘轮 **0**（= 基线，只许降；b73 轮 18-19 把两大家族 155 处清零后重生快照，轨迹 158→157→155→0）+ 扫描器自检 `--selftest` **SYNTH_OK** / 视图可达性 **144 视图 0 孤儿 0 断链 0 哨兵失配** + 自检 `--selftest`(=`run-gates.py` 的 `viewsynth`) **SYNTH_OK**（b79 订正断链分母口径：`menu_components()` 原来不带 `del_flag` 条件，把**软删菜单**也算成下发面——`getRouters` 在建树时跳过 `del_flag='2'`（`sys_menu_service.rs:324`/`:349`），而软删夹具会被 `residue-cleanup.mjs` 物理清掉 ⇒ 这条红会随跑批顺序自己消失再出现；修法是 SQL 补 `del_flag='0'`（口径与下发一致），并给自检追加反例 ②b（软删断链行**不得**出现在报告里）；变异证伪实测：删掉该过滤 ⇒ `SYNTH_FAIL`，还原 ⇒ `SYNTH_OK`） / `db_state_audit` **CRIT 0** + `--selftest` **SYNTH_OK**（b74 轮 25 补、轮 26 扩至 14 条） / capture-kit 自检 **SYNTH_OK**（b79 追加 hub 采集侧 5 条：桩 page 直接 fire `framenavigated`/`request`，钉住"只算 main frame 的 http(s)、数字归一、`beginAction` 换桶、快照条数与降序"——分母坏了不报错、只让密度整体漂移） / Markdown 表格守卫 **0 处**（b74 新增，含 `--selftest` SYNTH_OK；b79 实测扫描面 56 个文件——**文件数由脚本自己打印，文档不抄数**，抄一次就漂移一次） / 页状态判据自检 **SYNTH_OK**（b74 轮 30：11 条合成用例双向，5 绿 6 红） / deep-e2e **判据确定性对账**自检 **SYNTH_OK**（b79 新增 ⑦：5 类合成用例双向 + 3 条解析反证） / **测试数据态审计**自检 **SYNTH_OK**（b79 新增 ⑧；该行原停在这一轮的 **97 条**，b87 收口复跑由脚本自打 **98 条**双向，其中 12 条是"时序前置"那道闸的双向；运行库审计面实测 67 表 / 候选列由 `PRAGMA table_info` 自动发现） / **出站请求密度棘轮**自检 **SYNTH_OK**（b79 新增 ⑨：13 组双向 + 五组变异证伪；b82 +⑮ 执行完整性闸 ⇒ **15 组**、b85 +⑱⑲⑳（绝对下限双向 / 凭证行未截断 / 纯 API 同下限）⇒ **20 组**） / **写端点触达对账**自检 **SYNTH_OK**（b79 补强 53 条；b87 项 6 把"逐条自足 + 禁指代"收进共用判据后 **65 条双向**，构成由脚本自打：既有 18（含服务端触达源 4 / 窗口自证 3 / 源族标签 1）+ 基线可比性 9 + 基线新鲜度 4 + 集合式棘轮 3 + 未触达登记表对账 13 + 退役登记 4 + 执行完整性闸 5 + 窗口精度闸 3 + 旗标生效路径 6） / **文档现行基线** `docnum` **12 项一致** + `--selftest` **SYNTH_OK**（b81 新增 ⑪：AGENTS 现行行 ↔ `docs/optimization/current-baselines.json`，逐项 +1 变异、缺行响亮失败） / **配置面双向对账** `cfgparitygate` **零漂移**（结构体 30 / 代码键 147 / 模板键 130 / 模板段 29 / 值不可判定 64）+ `--selftest` **46 条双向**（b84 新增 ㉒；b85 项 J 把生成物比对从逐字节改成键集，自检 34→46） / **占位能力位扫描** `placeholderbg` **占位 0 处、未命中豁免 0 条**（采集面 400 个生产文件，b86 复跑由脚本自打）+ `--selftest` **19 条双向**（b84 新增 ㉑ 时 10 条，b85 把刀口从"函数内局部常量"扩到全生产 `.rs` 后补到 19 条；条数一律由脚本自打） / **前端产物新鲜度**自检 **SYNTH_OK**（b82 新增 ⑫：b86 起 **19 组双向**） / **脱离启动器采集面**自检 **SYNTH_OK**（b82 新增 ⑬：12 条双向。这条锁的不是业务判据而是**证据通道**：`run-detached.mjs` 原先把 `fs.openSync` 的文件句柄直接当子进程 stdio，MSYS sh 写这种句柄**静默丢内容且把纯 shell 载荷的退出码改成 1** ⇒ 六段主套件的 `SEG … EXIT=` 凭证一条没落盘、`.exit` 记成 1，而 1263 断言 / ❌0 明明全在。改走 pipe + `close` 事件取码后，自检钉住"包装层自己打的行也必须进日志"与"退出码忠实（7 原样、命令不存在 127、`.exit` 非数字 ⇒ 3）"。变异证伪：换回 fd 直传 ⇒ ①①b②③④ 五条同时红，红出来的形态与事故一致。**方法论**：起初我改副本 `_rd_mut.mjs` 跑变异⇒全绿，实为 `start()` 固定 `spawn(HERE/run-detached.mjs)` 委托回原件、变异根本没被执行——**自带"spawn 自己"入口的脚本，变异必须改在被真正执行的那份文件上） | ①`scripts/e2e_assertion_scan.py` + `e2e-assertion-baseline.json`：统计 `n>=0` 恒真、`catch(() => record(true))`、字面 true 三类"等于没检验"的断言，棘轮基线**只允许下降**（新增即红）；**b83 两处收口**：采集面不再按名字枚举（b82 补 `modules/` 只是把下一次迁移留给下一个人踩——实测仍有 5 个含 28 个记录点的文件在外面），改为递归 `tests/e2e` 并**凡出现记录族调用点即进面**，三条反脆弱 fail-closed（目录缺失、面 `<6`、已知记录点文件消失），真树面 7 → 11 → 13 → **14 文件**（b86：M92 新模块 `tests/e2e/modules/securityMessageBox.mjs` 与 `a11y-full.mjs` 等记录点文件进面；b88 权威轮 **14** = M93 的新模块 `tests/e2e/modules/listLoadFailure.mjs` 含记录点即进面，条数由 `assertscan` 自己打印）；`run-gates.py` 的 `assertscan` 原先不带判定旗标（plain 模式扫到违规也返回 0）且 `--baseline` 全仓无载体，现 `--strict --baseline …` 双旗标接 run-gates 与 `ci.yml`，`--json` 的"扫描面"横幅改走 stderr（快照靠重定向，stdout 多一行就是坏 JSON）；②`scripts/view_reachability_scan.py` + `_selftest.py`：孤儿 `.vue` 与 `sys_menu.component` 断链，自检向临时副本注入一个孤儿视图 + 一个假 component 断言两条都转红（**证明门禁不是虚锁**，同 §七 第 6 条纪律）；③`scripts/db_state_audit.py`：运行库数据卫生（软删残留、状态机卡死、超期未清、**防篡改锚点段完整性**），判据回库逐条定性后才动数据；**b74 轮 25 实证其长期静默少报**——`parse_time` 用 `strptime` + `%f` 只接受 1–6 位小数秒，而 sea-orm/PG 落库文本是 **9 位** ⇒ 解析抛 `unconverted data remains` 返回 None ⇒ 该行被**所有**时间判据跳过（未来时间 WARN / 超期未清 / running 卡死全看不见），实测 6 行未来只报 1 行；报告照常输出、退出码照常 0，属"少报"而非"报错"，比缺检查更危险 ⇒ 修 `_normalize_fraction` 截位后 WARN 修正为真实 5 行，并补 `--selftest`，**b74 轮 26 扩到 14 条双向判据**（时间归一 8：9 位/6 位/整秒/RFC3339 必须解析、非法串/空串必须拒、+1h 判未来、-1h 不判未来；锚点段 6：区间内含幸存链行必须报、整段已删与链行在区间外不得报、区间端点自身幸存必须报、多条锚点只报受损条目不整批连坐、无序输入仍成立）——追加第二组的理由：**代码修好后存量受损锚点不会自动消失**，verify-chain 仍会在区间内首个幸存行报 broken，而那条 broken 与篡改无关，没有这条判据就会被当成真警报处理；④`stepby-vue/tests/e2e/capture-kit-selftest.mjs`：断言工具自身的形状判据（`evalError` 必须自曝、失败请求聚合不得抽样）；⑤`scripts/md_table_guard.py` + `--selftest`：表头列数 === 每行列数，且单元格内含字面 `\|` 一律红——台账里大量写有 `a\|b` 形式的正则/Rust 闭包/枚举串，此前**静默撑破列**、渲染错位而 diff 只有 1 字符；⑥`stepby-vue/tests/e2e/page-state-selftest.mjs`：页状态判据（b74 轮 28 收紧：作用域限 `.app-main`、剔除壳层节点、`MIN_SCOPE_TEXT=40`）**自身的**合成双向用例——5 条必须绿（iframe 内容 / 业务合法空态 / 纯文本页 / 无 layout 壳 / 对话框）+ 6 条必须红（仅壳层文本 / ErrorBoundary / 404 容器 / 残留 Toast / 空壳 / 内容根在壳外），另钉 `judgePageLoaded` 的 reason 文案与探针回传字段名：探针换字段而判据没跟上时自检先红，堵住"判据静默退化成恒真"这类比缺检查更坏的形态；⑦`stepby-vue/tests/e2e/deep-verdict-diff.mjs`：**同产物两轮全量日志的逐条 verdict 差集**，用来抓"判据与环境/竞态耦合"——b79 实测两轮 1210 条里唯一翻转的是 25.11 骨架屏软断言（`goto` 后 500ms 看一眼，抓到与否取决于网络快慢），而 SKIP 总数走"只许降"的棘轮基线 ⇒ 门禁绿/红可被环境决定，属本表铁律"门禁不得与环境耦合"的形态。修法不是放宽基线而是**构造该状态**（`page.route` 按住列表响应 ⇒ 在途必见骨架屏、放行后必消失，反向锁原先没有）。该工具的三条解析前提均由实测得出并被自检钉住：detail 可整体缺失（1210 条里仅 783 条带凭证，按"必须有 ` - `"解析会静默丢 427 条却仍报"两轮一致"）、竖线只属于凭证（`[^\|]*` 会漏掉 5 条含竖线的真实 PASS）、内部键用 NUL 分隔；变异证伪实测三种变异（换回 `[^\|]*` / 跳过无凭证行 / 从判据里摘掉 dups）本条全部转红。**接线**：`run-gates.py` 的 `verdictsynth` 跑 `--selftest`（不依赖日志），真正的两轮对账在收口期手工喂两份全量日志；⑧`stepby-vue/tests/e2e/test-data-audit.mjs`：**测试自己造出来的数据态**审计——清理盲区判据把 `residue-cleanup.mjs` 导出的 `RESIDUE_STEPS` 里每条谓词**原样**写成 `CASE WHEN (<谓词>) THEN 1 ELSE 0 END` 与候选列一起 SELECT（**不重implement LIKE 语义、不手抄第二份家族串**——手抄的清理前缀正是 b78 实测过的失效形状：清理写 `'e2e75-%'`、用例产出 `'e2e75b-doc-…'`，两边各自看着对，残留每轮 +1 却无人报），命中测试命名族却无任何谓词覆盖的族 ⇒ 红；另判四类终态（软删残留 / 跨表孤儿 / 状态枚举越界 / 未来时间）。三条形状约束：① 候选面（表 × 名字类列）**自动发现**且带体量下限，发现逻辑腐化必须 `fatal` 而非扫 0 列报绿；② “现在”只能由 SQL 侧给（`datetime('now','+1 hour')`；b81 实测落库时间戳全为 UTC——`max(sys_oper_log.oper_time)=2026-10-20 18:14` 而同刻本机挂钟为 `2026-10-21 02:19`（UTC+8），带 `localtime` 会把阈值前移 8 小时、最近 8 小时的未来行全漏报，同 b74 轮 25 的"少报"形状）；③ 软删判据**必须带命名信号**：运行库实测 `sys_menu` 有 6 行 `del_flag='2'` 是 `m20261007_000011` **故意**软删的假入口（3800-3804 / 4115，`initialize/tenant.rs:165` 还写了防复活的孪生语句），把它报成测试残留就是“每轮必红的判据”，结局是被当噪声忽略；④ **时序前置由工具自己证**（b79 收口第三轮，N-14）：距最近一条 `sys_oper_log` 写入不足 2 分钟 ⇒ 报告照常打、随后 `[FATAL] …不作数` 并 EXIT=2，所以 `testdata` 的**红=数据真有洞**、**UNRUN=证不了"没人在写库"**，两者含义不同；实现里的坑是 `Number(null) === 0`（把"空库"误判成"刚写过"）与它掩盖的"时间不可解析"分支，两道都由自检正控抓红；⑨`stepby-vue/tests/e2e/request-storm.mjs`：**出站请求每导航均值**棘轮——`runner.mjs` 自 b74 就每轮落 `deep-e2e-reqstats.json`，但 `count` 维度**从来没有判据消费**（"采了不判=没采"），而 b74 明确立过案"不能按每动作请求数判"：总次数同时由"本轮访问了几页"与"机器快慢（轮询类与墙钟成正比）"驱动，任何绝对阈值都是**与环境耦合**的判据 ⇒ 分母改由采集侧自己给（`capture-kit.mjs` 新增 `navCount`，只数 main frame 的 http(s) `framenavigated`，子 iframe 与 `about:blank` 不计），判据改判 `次数 / max(1, 导航数)`（纯 API 动作 0 次导航按"一次工作单元"计，不得算出 `Infinity`，也不得把缺分母当 0——那会把密度放大成 total 全线误报）。**两条闸与 ⑦ 的窗口闸共用同一份纯函数模块** `dataset-window.mjs`：**判据脚本之间只能共享纯函数，不能 import 入口脚本**——入口按 `argv` 立即执行，实测 `request-storm --selftest` 因此打印了**对方**的 `SYNTH_OK … 条双向` 并 `process.exit(0)`，自己的组一条没跑却"绿"（同 `collect-warnings` 因 import 期要凭据而不进清单，是同族约束）。基线必须记 `metric` 口径名与 `tolerance`/`newDensityFloor`/`minStormRequests` 参数，比对时逐条与代码常量核：**换判据必须与重生成基线同批**，否则是拿更松的尺去量旧数字（与 ⑦ 的 `sources` 同一条纪律）。`--gate` 与 `--update-baseline` 共用 `stormRegressions` 且先比后写。**b85 项 H 给退步加第二条腿**（本表前言 ⑱）：`grew > b × tol` **且** `grew × 分母 ≥ MIN_STORM_REQUESTS`（25 次/轮）——近零密度上的相对容差是整数访问次数的放大器，实测 13 项"退步"里最那条按 1624 次导航折算只是"某页多访问了一次"；比较抽成 `stormScan()` 一次扫描产 `regression`/`below-floor` 两类，`--gate` 打一行 `ℹ 另有 N 项相对翻倍但整轮增量 < 25 次`（留痕不静默，两类共用同一次扫描 ⇒ 不可能漂），凭证行改打未截断密度与"整轮多几次"。自检 14 组双向，变异证伪五组各自转红（摘 `noNavs` 闸 ⇒ ⑤ 红；去掉分母 `max(1,…)` ⇒ ① 红 `Infinity`；去掉 `metric` 闸 ⇒ ⑫ 红；比较式退回总次数 ⇒ ⑥⑧ 同时红；把登记通道 `filterAccepted` 写死成"永远空集" ⇒ ⑬ 三条同时红——**新增端点若不能登记，纯密度棘轮会把自己锁死**，唯一出路就变成放宽阈值，那是换判据）。采集侧另有 `capture-kit-selftest` 5 条（分母坏了不报错、只让全体密度一起漂移）；`--accept-new-key=` 吸收后的键记进基线 `acceptedNewKeys`，留痕而不是静默消化。 ⑩`stepby-vue/tests/e2e/endpoint-coverage.mjs`：**未触达写端点的理由登记表** `endpoint-coverage-reasons.json`——覆盖率判据此前只回答"还有哪些没被打"，不回答"这条为什么允许没被打"，后者只写在台账分类表里 ⇒ **新添一条未触达，只要总数还在降，`--gate` 照样绿**（"理由写在文档里不是判据"，同"写了没接线=没写"）。现在 `--gate` 与 `--update-baseline` 两路都拦：未登记、`why` 只有空白、**或写成"同上"这类跨条目指代** ⇒ 红（登记表必须逐条自足——条目集合一变，"同上"就指向另一条理由；上线时实测 136 条里 **93 条共用同一句模板、1 条只写"同上"**，已全部换成逐条实测证据：重复文案组数 0、最短 `why` 25 字符）；`kind` 不在 `by-design / needs-fixture / other-suite / todo` 四值内 ⇒ 红；已登记但这轮被打过 ⇒ **只打 ℹ**（好消息报成红灯的判据，下一轮就没人登记，登记率归零）；`kind=todo` 单独计数并每轮打印（实测 `未触达登记：136/136 条已签名（kind=todo 欠账 18 条；登记可退役 0 条）`，分类实占 `other-suite 94 / by-design 12 / todo 18 / needs-fixture 12`）。登记表缺失或 JSON 坏 ⇒ `loadReasons()` 抛错（EXIT=2 那一路，"没登记"与"表坏了"必须可区分）。自检 ㉑ 组 10 条双向；变异证伪两次——真数据侧删一条登记 ⇒ `--gate` EXIT=1 并点名该条；代码侧把 `missing.push(k)` 改成只丢"未登记那一支"的上报 ⇒ `SYNTH_FAIL: ㉑ 未登记的新洞必须点名`。**变异的刀法要挑"只动上报、不动结构"**：第一次写 `if (false) missing.push(k)` 把 `!e` 短路摘掉，`else if` 直接吃到 `undefined`，结果是 `TypeError` 而不是精确的 ㉑ 红线——崩掉同样非零（fail-closed 没破），但"红在哪条用例"这条信息丢了，拿它当证据等于没做。另两条同批补的闸：`assertComparableBaseline`（缺 `sources`/`window` 的旧一源基线喂给新两源判据时**静默通过**，实测 `GATE_OLD_EXIT=2` 于上线前是绿的；迁移走 `--migrate-baseline`）与 `coverageRegressions`（**集合式**而非数值式——只看总数下降会放过"补了一条又新漏一条"）。配方 `RUN-RECIPE.md §3.64/§3.68`。 **接线（b74，此前各把全无载体＝纯本地纪律）**：根仓 `ci.yml` 的 `doc-gates` job 跑 ①④⑤⑥⑦⑧⑨⑩⑪⑫⑬ 的 `--selftest`（b79 补齐 ⑦⑧⑨⑩ 与 SKIP 棘轮比较式、写端点触达两把；该 job 的 Node 由 22 升 24，因 `node:sqlite` 在 22 仍带实验开关），②③⑧ 的**本体**需已初始化的 SQLite 运行库 ⇒ 挂 `deploy/scripts/preflight-check.sh §7`（CRIT>0 或缺库即非零）与 `run-gates.py`（`testdata` 已归入 `LIVE_DB_GATES` ⇒ 必须排在浏览器套件停止之后；⑦ 的本体 `endpcov` 与 ⑨ 的本体 `storm` 也在清单里常驻，窗口由数据集自证字段给出、不再由人抄，缺数据集或旧格式一律 EXIT=2 ⇒ 汇总打 UNRUN、整体非零）。**生效状态必须说清**：本根仓 `git remote -v` 为空 ⇒ `ci.yml` 从未在任何平台执行过（在跑的是两个子仓的 CI），所以今天真正会执行的只有 preflight §7 与每批收尾的本地门禁；不得以"CI 会管"代替跑，推送根仓需用户明确指示。都在改动 e2e 判据 / views / 运行库数据面 / 台账表格后跑；⑪`scripts/doc_baseline_check.py`（b81 / §10 N-5）：把 `AGENTS.md` 门禁表**现行行**的数字抽出来与 `docs/optimization/current-baselines.json` 逐项比对——历史数字留在正文里不参与（它们带批次号），只认行首现行单元格；`--selftest` 对 11 个捕获组逐个 +1 变异并删行验证"零捕获 ≠ PASS"，`run-gates.py` 的 `docnumsynth`/`docnum` 接线。修法不是"再人工刷新一次数字"，而是让下一次漂移**在门禁里响亮失败**；⑫`stepby-vue/tests/e2e/build-freshness.mjs`（b82）：**前端产物新鲜度 + 服务即产物**两道 fail-closed 闸，补的是本表① 那条判据缺的另一条腿——后端有"镜像路径属于本仓当前构建"，前端从来没有把"src 改了"与"产物重建了"连起来的判据。b82 实测缺口是实的：`:8080` 内嵌的 `stepby-axum/frontend-dist/` 停在 06:37 构建，而 `job/user` 两视图属 07:27 的 `3592eaf` ⇒ 上一批"改动后复跑"的 UI 判据加载的是改动**之前**的包。判据形状：① `src/**` 有文件 mtime 晚于产物 `index.html` ⇒ `[FATAL] 产物陈旧…首推 <文件>（比产物新 N 分钟）` EXIT=2（排除 `*.test.ts` 与 `src/types/api/generated/**`——两者不进包，把它们计入会让每次跑 vitest 都被迫重构建，判据就成噪声）；② 从产物 `index.html` 解析入口 chunk，向被测 URL 取同一资源的 `content-length` 与磁盘字节对账 ⇒ 不一致即"服务的是另一份产物"（比 sha 不下 5.8 MB）；③ 采集面下限：应用源码扫到 `<100` 个文件 ⇒ 拒绝判据，"扫不到文件"不得读成"没有改动"。预检接在 `deep-e2e.mjs` / `main.mjs` / `a11y-full.mjs` / `action-inventory.mjs` 四个入口的启动路径上（`--plan` / `--selftest` 不启浏览器的路径不受影响），自检 8 组双向接 `run-gates.py` 的 `freshsynth` 与 `ci.yml` 的 `doc-gates`。变异证伪：把 `job/index.vue` mtime 推到产物之后 ⇒ EXIT=2 且点名该文件；还原 ⇒ EXIT=0。**第一次变异（+1h）没红**——因为新产物在 11:49，+1h 仍早于它：变异必须算准它相对判据阈值的位置，否则测的是自己的算术而不是闸；**b83 补第三腿**：同一件事在后端一侧此前只有"镜像路径"判据（比的是**路径**，同一路径上的旧 exe 照样放行），现 `staleBackendSources()` 判 exe mtime 与**链进同一个二进制的全部 crate 源码**（`stepby-axum/src/**` + `governance/src/**` + `migration/src/**`，排除面由 `#[cfg(test)] mod …;` 声明派生，与前端排除 `*.test.ts` 同口径；**b86 补后两个 crate**——本批收 N-1 时 `governance/src/lib.rs` 比 exe 新 219.5 分钟而闸只扫 `src/`，一声不响放行，见台账 b86 §11 与新前言 ㉕），陈旧 ⇒ `[FATAL] 后端产物陈旧…首推 <文件>` EXIT=2 且**排在另两条之前**（口径闸先于内容闸）；自检 8 组 → **14 组双向**，本批实测抓回"三轮全量跑在旧 exe 上"（§10 真实缺陷 G）；**b84 又把后端的排除面从"按目录名跳过 `src/integration_tests/`"改为由 `#[cfg(test)] mod NAME;` 声明派生**——收口期 `cargo fmt --all` 只改了 `src/initialize/tests.rs` 的空白（一行生产码都没变），闸却报 `[FATAL] 后端产物陈旧、先重构建再重启`：名字规则永远落后于事实一种写法（本仓有两种形状：目录形 `integration_tests` 与文件形 `initialize/tests.rs`）。派生只认属性行**逐字符等于** `#[cfg(test)]`，`#[cfg(all(test, feature = "x"))]`、`#[cfg(not(test))]` 与**无属性**的 `mod tests;` 一律不排除——方向必须是"宁可多要求一次重构建"，绝不能把真生产文件静默剔出采集面（那是假绿方向）；⑯ 那条对照组就是专门挡"按文件名排除"这条捷径的（b84 之前的实现恰好能蒙过它）；另加 `excluded >= 2` 的"派生确实跑起来了"反证——**这条上线第一轮就抓到我自己的算术缺陷**：`excluded` 原先按 `all.length - files.length` 计算，而 `Cargo.toml` 等根文件是**加进面**的，于是被读成"被排除的测试文件"；自检 8 → 14 → 16 → **19 组双向**（b86 +3：governance crate 陈旧必须点名 / migration crate 同理 / sibling crate 目录缺失 ⇒ 拒绝判据；变异证伪实测：把默认 `crateSrcDirs` 改回 `['src']` ⇒ 三条同时红且红的就是新增用例本身）；⑭`stepby-vue/tests/e2e/click-failure-audit.mjs`（b83 新增，见前言 ⑭）：把"点击到底落没落地"从写法约束变成每轮运行时事实通道，**只对"未被后续同键成功救回"那一桶零容忍**，输入四条 fail-closed（`channelProbe.ok`、`instrumented`/`handleInstrumented`、`methodsPatched === expectedPatched`、`overflow`）+ `full`/窗口/自洽对账；`--gate` / `--retire-stale` / `--selftest`（**24 组双向**，b83 收口补 ⑳/⑳b：允许表 `messageRe` 比的是 `msgFull` 整段而非给人看的 160 字符样本）；⑮`scripts/e2e_flag_discipline.py`（b83 / §7）：承诺过的旗标必须有读点、`CONFIG.x` 写点必须有读处、每脚本至多一条 `--selftest` 派发——上线抓回四处"照常绿"的静默无效通道；⑯`scripts/n_claim_check.py`（b83 / §9）：台账里"某项未开工"是可证伪断言，证伪材料就在更早或同批的落地章节里（按格取编号、引用与反引号不参与、采集面 fail-closed 并配真实文件正控）；⑰`scripts/py_console_discipline.py`（b83 / N-11 收口）：Windows 默认 GBK，忘切 UTF-8 的判据脚本会在第一条中文 print 上抛，"门禁发现问题"退化成"门禁自己崩了"；⑱`src/utils/e2eLocaleLabelSpacing.guard.test.ts`（b83 / §4）：本仓 zh-CN 双字按钮是**字面带空格**的（`'确 定'`/`'取 消'`/`'关 闭'`…），Playwright 只折叠空白不会替你去空格，故 `:has-text("取消")` 一类选择器结构上永远匹配不到——判据要求每个字面标签必须成对给双语形，空格集合**由 `zh-CN` 文案自己派生**而非手抄，且带"输入自证（≥4 个标签且必含 确 定/取 消）"+"真实树 0 违规且命中数 `> 200`"+"逐文件插入合成违规必抓 + 掩码长度不变式"；⑲`src/utils/e2eCwdPath.guard.test.ts`（b83 / §14）：`tests/` 下脚本不得用 `process.cwd()` 反推仓根或落盘（同一套件因启动目录不同把断面写进两棵树），面自证 b83 为 85 个、b87 复跑 **89 个** `.mjs`、真实树 0 处、差异法活性要求**每个**被扫文件末尾插一条合成违规都被抓到；⑳`scripts/doc_heading_guard.py`（b83 / §14d）：同一文档内 `§编号` 必须唯一，围栏代码块里的伪标题不参与——上线抓回 6 处重号（RUN-RECIPE 的 3.6/3.7×2/3.8/3.50/3.68 与 deploy/README 的 3.4），其中 `main.mjs:18408` 那句引用**已经指错**同号的另一节；修法是取最大号 +1 重编号并同步改引用，不是给旧号加字母后缀；**b84 补 R2（引用归属）**：只在引用自己写明目标时判——写明目标文档且编号存在 ⇒ 放行，编号不存在 ⇒ 点名，目标解析不到 / 同名多份 / 裸 `§x.y` ⇒ **不判（归属不明不得判红）**，"本文档/如本文档"线索 ⇒ 按本文档判。两条实测前提是"点开头镜像目录（`.release-build/` 这类发布拷贝）不得进索引"与"根目录文档必须能按裸文件名解析"——前者不排的话 155 条引用只有 7 条真被核对，报告看上去只是"没问题"；输出必须三个数同源：`已核对 N / 归属不明未判 M / 悬空 0`，只有"悬空 0"分不清"都合法"与"一条都没解析出来"；**b84 收口又把自检条数改为脚本自打**：它原先打印"18 组双向"，而**它自己枚举出来的只有 6 + 11 = 17 条**，加用例时那个常量不动 ⇒ 引用它的文档从那一刻起就是错的且错得安静；现由 `expect(leg, failed, msg)` 同时喂计数与红绿，实测打印 **17 组双向**；㉑`scripts/placeholder_flag_scan.py`（b84 项 B）：把"公有能力靠一个常量兑现"这一族变成形状扫描——`is_*`/`has_*`/`show_*`/`can_*`/`must_*` 被赋**字面量布尔**即红，采集面是 `stepby-axum/src` 全部生产 `.rs`（刀口取 `#[cfg(test)]` 属性行，注释里的字面量不参与，与 `common::prod_scan::cut_at_test_attr` 同口径），豁免 `scripts/placeholder-flags.allow.json` 逐条带 `why` 且**未命中必须报撤销**（打在筛选前的原始集合上，否则每条豁免恒"未命中"、常红）；立项原因是本批项 A 抓到的 `is_password_expired` 写死 `false` 不是孤例，`docs/auth-spec.md` 与前端弹框分支都曾"三方就绪、唯事实不存在"；㉒`scripts/config_parity_scan.py` + `scripts/config-parity.allow.json`（b84 项 C）：`config.toml.example` ↔ `settings.rs` 的三条腿对账——**C1 可发现性**（两条腿：键级 `段.键` 是否出现在生效行**或注释说明**，段级整段缺席单独点名，否则"一个 `[scim]` 都没写"被报成一堆零散键）、**C2 死键**（模板有代码无）、**C3 值一致**（模板写的值 ≠ `#[serde(default = "fn")]` 的取值即红）；"已文档化"只认三种形状（注释行键位 `=`、反引号标识符、大写蛇形环境变量名），**不做全文子串匹配**（否则 `mode` 被 `response_mode` 的正文洗掉＝把判据关掉）；环境变量算一等配置通道（`SCIM_BEARER_TOKEN` 这类密钥只写注释、不进生效行，是刻意的）；默认值取不出时**单独记"不可判定"（本轮 64 条），既不判红也不冒充通过**，取值须穿过 `"x".to_string()` / `Some(7)` 包装并能算 `30 * 24 * 3600` 这类 TTL 算式——算式用 **ast 白名单解释器**（只吃数字与四则运算，含名字/下标/调用一律 `None`），判据读仓库文本不得有执行通道；豁免必须"命中才有效、未命中报撤销"。**它第一次真跑就点名的 `unknown_keys` 坏的是判据自己的两个形状假设**：`"serde(flatten)" in attr_text` 对 `serde(default, flatten)` 恒不成立（字面匹配看不见参数表），`startswith("BTreeMap<")` 认不出 `std::collections::BTreeMap<…>` 全路径；两支各配合成用例 + 一条**真受约束的对照组**（`#[serde(skip_serializing)]` 含 `skip` 字样但不是 `skip` 条目，该键必须照常进面），三次变异分别让 ㉒b / ㉒a / ㉒c 转红；附带一条实测观察：这三支变异**都不让真实树 `--gate` 转红**（`unknown_keys` 同时具备两种被豁免的特征），真实树只证"结论对"，各支腿是否独立有效只能由合成夹具证明。运行侧配套：`Settings` 新增 `#[serde(default, flatten)] unknown_keys` 收集**顶层**未消费条目，`initialize::init_unknown_config_keys` 在启动序打一条只含键名的 WARN（值可能是误填口令），fail-safe 且不改变任何行为；b84 那条"**已知限制**：只覆盖顶层，已知段里拼错的**子键**仍被 serde 静默忽略"**由 b85 项 B 收口**（台账 b85 §2，收 b84 N-40）：`expand()` 解析出的路径全集生成 `stepby-axum/src/config/config_schema.rs`（`KNOWN_CONFIG_PATHS` + 由类型事实派生的 `OPEN_CONFIG_PREFIXES`——`[features]` 这类 map 新类型整支跳过，否则每个能力位都被报成拼错的键，把真信号淹成噪声），启动时 `config::config_paths` 把"已知段里没被任何字段消费的点分路径"打成一条 WARN；生成物**不是第二事实源**（同一套结构体解析器产出），陈旧性由两道独立载体钉住：`--check-schema`（run-gates `cfgparitygate` + `ci.yml`）与 Rust 侧"真实模板每个生效键必须落在本表里"的正控。**b85 项 J 又把陈旧性判据从逐字节改成键集**（本表前言 ⑰）：`cargo fmt` 会把短数组折成一行 ⇒ committed 与重算文本永远不等，`cfgparity` 每次提交后必红；改读两个常量的字符串项集合（缺项/多项/重复项三条出口 + "解析不到常量、解析量 <60 一律 FATAL"两条反脆弱），变异证伪两头做（删 `"webauthn.rp_id",` ⇒ EXIT=1 点名该键；再跑 `cargo fmt` ⇒ 照常绿）；㉓ `tests/e2e/console-allowlist-audit.mjs`（b88 新增）：console 状态码豁免从**内联字典**外置成表 + 装载即校验（形状 / 逐条自足理由 / 重复文案组 / 结构性遮蔽对账），并把"逐条 ownUrl 主通道"与"整页集合兜底"**分开计数**——b87 那句"兜底不得变成主通道"当时是承诺不是判据（前言 ⑮）；断面、条数与退役定性只写在"console 豁免账判据"那一行，此处不重复抄数 |
| **租户隔离门禁（tenant-audit）** | `--full --gate` 必须成对；基线必须带 `full: true`；`--selftest` **SYNTH_OK**（**b88 收口权威轮** `[gate] PASS：无新增候选（基线键 0 → 当前 0，本轮全量扫 **607** 文件 / 候选 8 条）`，采集面 606 → **607** = §13.4 新建的 `src/integration_tests/it_hygiene.rs` 进面，**结论未变 ⇒ 报告按 b84 N-32 保持原样不重写**；此前 b86 收口实测 `[gate] PASS：无新增候选（基线键 0 → 当前 0，本轮全量扫 606 文件 / 候选 8 条）`，采集面 605 → **606** = 本批新的一次性窄迁移 `m20261022_000002_retire_dead_config_keys.rs` 进面，**结论未变 ⇒ 报告按 b84 N-32 保持原样不重写**（本轮跑批只改了 generatedAt/scannedFiles 两行，那份 diff 随批提交）；b74 轮 21 实测候选 38 → 9，R3/R4/R9 归零；**轮 26 修完 B5 真缺陷后 9 → 8，R1 与 R9 一并归零**，仅剩 R6/R8 两条 info）| `node scripts/tenant-audit.mjs --full --gate` 与 HEAD 已提交基线做差集，新增非 info 候选即红。**b74 实证的两类假绿**：① 增量模式一个文件都不扫（R1/R2/R9 挂在文件扫描循环里，`annotateCallers`/`ruleAllowlistedCallSites` 还要求 `FULL \|\| skippedFiles === 0`）⇒ 打印"基线键 0 → 0 PASS"，与代码状态无关，各批据此记账却积压 30 条候选；② 原顺序 `writeReports` 后才读基线，HEAD 无基线时回读自己刚写的文件 ⇒ 自己对自己差集。**修法是让失败响亮**：`--gate` 缺 `--full` 退出 1、基线无 `full: true` 拒绝比对、增量跑只写 `tenant-audit.incremental.*`（gitignore）、R4 输入路径腐化改 `exit(2)` 并打"校验**没有跑**"（迁移已挪 `migration/src/migrations/`、`ensure_multitenant_module` 已拆到 `initialize/tenant.rs`，此前 R4 只产一条固定 high 被基线当噪声，双源一致性数周从未真跑）。R3 按"常量区名 + 行内语境"排除权限键字面量（`perms: "a:b:c"` / 路由表 / `TENANT_FILTER_MATRIX`），R9 的模块引用改**命名空间限定**（`entity:sys_oauth_user` ≠ `repository:sys_oauth_user`）。新增豁免一律登记 `queries` + 同步 `callSites`（R9 是 R1 函数级豁免的补偿锁），**不把判据错误洗成白名单条目**。**b84 收口 N-32 报告落盘形态**：`--full` 原先每次重写 `tenant-audit.json` / `tenant-audit-report.md`（把 `generatedAt` 这类易变字段写进去），于是"结论没变"也产生 diff，`--gate` 的差集证据与人工 review 一起被噪声淹没——现改为**结论未变即不写文件**（实测同一轮两次 `--full` 两份产物 md5 逐字节相同，并打印"结论未变，报告保持原样"），基线 JSON 去掉 `root`（本机绝对路径，换机器就漂、且泄漏目录结构），JSON 与 MD 两份结论若不一致 ⇒ 打 WARN（同一判据不得有两个事实源）。`--selftest` **21 条双向**（含"报告落盘形态 5 条 + 易变字段 2 条"）。b84 本轮 `--full --gate` PASS：598 文件 / 候选 8 条（R6=1、R8=7）/ 基线差集 0 |
| 种子漂移审计（`stepby-axum/scripts/seed_diff.py`，**在 axum 仓内、非根仓 `scripts/`**） | PASS = 零漂移，且**两道夹具闸都必须过**（b88 收口实测 `漂移 0 / 豁免 89 / PENDING 0 / 公共表 66 张 / EXIT=0`——前提是夹具 `rm` 后由**当前 exe** + `SERVER_PORT=8094` 第二实例重建，`seaql_migrations` 数出 **124** 条 = 仓内迁移文件数、`sqlite_master` 68 张；本批改了 `initialize/{mod,schema,menu,tenant,oauth_sso}.rs` 与多处 `repository/*`，这一把属于"必须复跑"而不是"沿用上一批"。b87 之前拿的是复用的**陈旧夹具**（121 条、`sys_user` 缺 `pwd_update_time`、还留着已退役的 `sys.index.skinName`），于是报出 **4 处假漂移 / 豁免 85**，而四条**逐条都像"该改种子侧"**，见前言 ㉚ 与台账 b87 §10.7）；`--selftest` 4 ⇒ **11 条双向**（新增 7 条：无账本表 / 缺最后一条必须点名 / 全覆盖必须放行 / 迁移目录读不到 / 采集面低于 `MIN_ON_DISK_MIGRATIONS = 100` / `mod.rs` 不参与计数 / 真实仓采集面正控），载体 `run-gates.py` 的 `seedsynth` + `ci.yml`（**本体故意不自动跑**：要第二实例、要占端口、要等初始化把种子写完）。**第二道闸只判种子侧、不判运行库**：运行库走"存量库跳过 `Migrator::up` + `initialize` 兜底交付"是本仓的实际交付机制，账本停在旧版是常态，拿同一把尺量它等于每轮误报。**b84 收口实测：公共表 66 张 / 漂移 0 / 豁免 89 / PENDING 0 / EXIT=0**（此前该脚本报出 2 条 `remark` 漂移⇒启动兜底与迁移种子两写入者共用 `INSERT OR IGNORE`、同 `config_id` 时后者永远写不进去，修法是受限收敛 UPDATE 只改"仍等于兜底原文"的行；台账 b84 第 7 节）。**b79 终程：公共表 66 张 / 漂移 0 / 豁免 85 / PENDING 0**，`sys_menu` 种子 250 行；b73 为漂移 0 / 豁免 48 / PENDING 0，豁免数随敏感档位与菜单增长而变，判据只看"漂移 0"）。**b79 新增"先证明种子库建起来了"这道前置闸**（§7.28）：`seed_db_verdict()` 要求表数 ≥40 且 `sys_menu/sys_user/sys_config` 存在且非空，否则 `[FATAL] …本次对账不作数` + **EXIT=2**——因为 R3 的方向语义（"运行库有、种子无 = 运行数据不计失败"）会让 0 字节空种子库**恒得零漂移 PASS**（b79 实测踩过：后端正占着 `target/debug/*.exe` ⇒ `cargo run` rc=101 ⇒ 空库 ⇒ 旧版打 EXIT=0）；配 `--selftest` 4 条双向（空库/缺哨兵/**哨兵零行**必须拒，合格库必须放行）。另：FATAL 分支首次实跑就撞 `UnicodeEncodeError`（GBK 控制台），已按 §7.11 同一条修法 `reconfigure(utf-8)`——**同一个坑在第三个工具上复发，说明它该是新写判据脚本的默认动作而非记忆** | b60 固化常驻工具：双实例构建纯种子库（`DATABASE_URL=sqlite://…?mode=rwc` + 第二端口起服务，起来即写完种子）后逐表逐行 diff；比对口径 K1 双源物化 / K2 菜单装饰性留档 / K3 代理 PK 演进 / K4 运行态列·表 / K5 有意运行态覆写（captchaEnabled 种子 true=安全默认 vs 运行库 false=e2e 便利态，2026-10-13 定案）。**b72 教训（假漂移）**：向 `sys_rate_limit` 播种新档位后首跑 FAIL 19 处——两侧内容完全一致、只是代理 PK 序不同；正确处置是登记 `BUSINESS_KEY` + `SURROGATE_PK`，**不得靠放宽断言消化假信号**。**b73 教训（真漂移，方向相反）**：`sys_role_menu` 报"种子有 / 运行库无"12 处 ⇒ 真因是**种子侧被逐批侵蚀**（后续菜单迁移与兜底习惯性把写权限按钮发给 `common`），处置=把判据收进 `governance::COMMON_ROLE_*` 单一事实源 + 窄撤销迁移 + 两把锁，让种子真的等于目标态；**不要给 seed_diff 加"PENDING 豁免表"**（那会把真信号永久登记成噪声）。JS 侧镜像（`deep-e2e` M9 的平台专属前缀 / 写权限例外）必然与本仓常量漂移，**本门禁即为唯一的跨语言对账器** |
| 保留期清理（cleanup_expired_logs） | 七类接线全通 + **启动漏跑补偿**（b73） | 每日 03:00 cron 与 registry 手动触发完全同源（`run_cleanup_expired_logs` 统一清理体，b59）；保留期：frontend_error 7 / audit_change 180 / msg_send_log 90（send_time NULL 永不清）/ oper_log·logininfor 90。**"错过 03:00 即整日无补偿"是结构性缺口**（发布/重启几乎总在凌晨之外，dev 库实测 30529 行超期堆积）⇒ b73 起清理成功写 SharedStore 标记 `retention:last_success_at`，启动时标记缺失/不可解析/距今 ≥20h 即补跑一轮（多副本经 `set_nx_ex` 抢占键收敛到单实例，整体 `spawn_tracked` 600s 超时 + 结局留痕；开关 `[sys_log].retention_catchup_on_start` 默认 true，⑧钳制已登记）。**读标记失败按"需要补跑"处理**——删除幂等无害，漏跑才会无限积压 |

运行前置：可用内存 ≥2GB（<2GB 换页会放大 auth 闸门超时造成环境性假失败，见 RUN-RECIPE §3.36）；
全量期间零并行编译/测试。两套件零失败 + 窗口零 ERROR 方可 git。


Rules:
- For codebase questions, first run `graphify query "<question>"` when graphify-out/graph.json exists. Use `graphify path "<A>" "<B>"` for relationships and `graphify explain "<concept>"` for focused concepts. These return a scoped subgraph, usually much smaller than GRAPH_REPORT.md or raw grep output.
- Dirty graphify-out/ files are expected after hooks or incremental updates; dirty graph files are not a reason to skip graphify. Only skip graphify if the task is about stale or incorrect graph output, or the user explicitly says not to use it.
- If graphify-out/wiki/index.md exists, use it for broad navigation instead of raw source browsing.
- Read graphify-out/GRAPH_REPORT.md only for broad architecture review or when query/path/explain do not surface enough context.
- After modifying code, run `graphify update .` to keep the graph current (AST-only, no API cost).
