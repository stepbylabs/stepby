# 批七十二 —— 质量提升批：五条工程硬基线（C.10 / A.2 / #4 / #5 / #6）真实落地 + 限流跨档饿死、指令恢复态、uptime 首抓等五个真缺陷根除

> 日期：2026-10-17　范围：`stepby-axum`（43 文件 +2961/−254，含新增 `initialize/rate_limit.rs` 281 行、`handler/health_probes.rs` 697 行、`common/background.rs` 187 行、`ai/gate.rs` 132 行）/ `stepby-vue`（15 文件 +881/−35，其中 5 个新测试文件 703 行、`RUN-RECIPE.md` +62 行）/ 根仓 `AGENTS.md` `TESTING.md` `SECURITY.md` `deploy/README.md` 与 `scripts/rust_hygiene_scan.py`
> 主题：把 b71 台账里"写进规范但没有实现"的五条 AGENTS 工程硬基线逐条补齐到**可证伪**程度，并对新增能力做影响面收口（每改一处即复跑受影响的门禁）。
> **本批最大价值**：新能力自身跑出真实缺陷并被自己的测试抓到——
> ① 敏感操作独立限流上线后，e2e F71 立刻 429×2，根因是**桶键只按 (租户, IP) 分桶**：打满 `/profile/updatePwd` 会掐断该客户端**全站**接口（b71 之前只有 6 条规则、跨档撞桶的机会不存在，故从未暴露）；
> ② 权限指令 `hasPermi`/`hasRole` 的"恢复显示"分支把基线采集写在 `display='none'` **之后** ⇒ 权限由无到有后按钮永久隐藏；
> ③ `/metrics` 的 `stepby_uptime_seconds` 在**首次抓取才起算** ⇒ 首抓恒 0（e2e F135 实测红）。
> 三者均已修复 + 回归锁 + **变异证伪**；其中②的回归锁首轮是**虚锁**（被 harness 缺省值洗白），自查抓回见 §五 轮 6。

---

## 一、执行口径（对应用户要求）

1. **深入分析所有剩余项是否有更优方案**：本批剩余项 = b71 §3.16 延后清单 + AGENTS 硬基线未落地条目。逐项先问"更优方案是什么"，并把结论写进实现（例：AI 背压选**拒绝而非排队**、存储指标选**构造点装饰器而非改实现/改调用点**、限流分桶选**按是否自有档位分桶**而非全局加路由后缀）（§三）；
2. **每项执行后一并修复有影响的地方**：敏感档 19 条规则上线 ⇒ 同步修 e2e F8（数据量耦合）+ `seed_diff.py`（假漂移）+ 分桶语义（真缺陷）+ 集成测试档位隔离锁；`[health]` 新段 ⇒ 同步在 `integration_tests/mod.rs` 登记钳制（AGENTS 开关规范⑧）；
3. **保证每个业务流程和链路都能跑通**：main.mjs 1211 + deep-e2e 86 模块 + a11y 560 + 九项门禁全绿实证（§四/§五）；
4. **真实实现，零占位/TODO/假功能/mock**：`health_probes.rs` 五个探针全部真实打依赖（SMTP handshake / `GET {base}/models` 零 token / 对象存储写删往返 / webhook 计数 / DNS TXT 解析），`probe_inner` 对未实现名返回 `Err` 而**非 `unreachable!`**；后端 +32 例、前端 +66 例全为真实行为断言（§六）；
5. **并行 + 长任务前台阻塞监控**：axum 侧（限流/指标/探活）与 vue 侧（守卫/指令/遥测）取证与实现并行；deep-e2e 分段前台直跑，单段超 10 分钟被系统转后台时**前台等待完成通知再读日志**（§五 轮 9）；
6. **完成后核查落地 + 更新测试脚本与所有文档**：§六落地核查 + §七文档矩阵；
7. **预先存在的问题一并修复**：`/etc/resolv.conf` 在 `async fn` 里每次查询同步读、上传兜底目录 `.ok()` 折叠失败、`last_used_at` 写失败只打 debug、PAT/WS/锁释放的 13 处裸 `tokio::spawn`、三处无 `catch` 的 Promise 链，均为存量（§3.9/§3.10）；
8. **悬挂提交分析**：§九；
9. **修错误与警告后 git**：§十。

## 二、取证方法（沿用 b71 常驻扫描器，本批比差值）

`python scripts/rust_hygiene_scan.py stepby-axum <输出>` —— 本批终值与定性：

| 类别 | b71 终值 | b72 终值 | 定性 |
|---|---|---|---|
| `unwrap_expect` | 40 | **40**（零新增） | 全数为已在案不变量（穷尽匹配 / 库契约 / LazyLock 一次性构建） |
| `regex_new` / `regex_outside_lazy` | 3 / 0 | **3 / 0** | 全部 `LazyLock` 内一次性构建 |
| `std_fs` | 29 | **25** | −4：`dns_txt` 提为 `LazyLock`、`health_probes` 落盘探测走 `spawn_blocking` |
| `fs_outside_blocking` | 2 | **2** | 均为启动期/非请求路径（已在 QUALIFIED 表逐条登记理由） |
| `silent_ok` | 9 | **9**（含 1 处新增留痕改写） | `upload.rs` 兜底目录 `.ok()` → `if let Err` WARN（不改契约）；余为噪声类 |
| `silent_iflet` | 1 | **1** | b71 判定的良性项（自有结构序列化写缓存） |
| `tokio_spawn` | 18 | **5** | 13 处裸 spawn 收口到 `spawn_tracked`；余 5 = 守卫实现内层派生 + 长驻循环 |
| `spawn_unguarded` | （无此类） | **0** | 本批新增第七类：裸 spawn 必须 panic 隔离 **且** 超时，或在 `EXEMPT` 表带理由豁免 |
| `n_plus_one` | 0 | **0** | 保持生产码清零 |
| open / qualified | — | **85 / 21** | 每条 qualified 都带"为什么不是缺陷"的证据文本 |

扫描器本批升级：新增 `spawn_unguarded` 判定窗口（`spawn_window` 逻辑与 `fail_closed_guard.rs` 形状锁**同源互印**：窗口止于下一个 `tokio::spawn(`，防"隔壁已加守卫"洗白本条）。**脚本出差值、形状锁做提交门禁**，两者互为印证。

## 三、执行明细

### 3.1 C.10 敏感操作独立限流（AGENTS #10，本批第一硬基线）

- **实测起点**：`sys_rate_limit` 仅 **6 条**种子（全局 `*` 100 突发/10·s⁻¹ + 5 条 SSO 分档）。改密、重置他人密码、TOTP 绑定/校验/解绑、WebAuthn 注册、PAT AK 轮换/吊销、OAuth client secret 轮换、第三方解绑、会话吊销、备份恢复/自导出、租户恢复、用户匿名化、批量导入**全部只靠全局限流兜底**——全局限流的语义是"别把服务打爆"，不是"别把某个凭据爆破成功"，二者差 1~2 个数量级。
- **落地**：`src/initialize/rate_limit.rs`（新）——`SENSITIVE_LIMIT_TIERS: &[(&str, i32, f64, &str)]` **19 条**档位矩阵（代码侧单一事实源）+ `ensure_sensitive_rate_limit_tiers()` 幂等播种（**只补缺失 `route_pattern`，不覆盖管理员调过的值**）；`initialize/mod.rs` 4.2a 接线；`initialize/tests.rs` 的 schema 等价性总锁同步登记（首轮即红，证明该总锁真的在管事）。
- **不新增配置键**（AGENTS C.7）：沿用"DB 权威 + 10s 进程内 / 300s 共享存储缓存 + fail-closed 503"既有限流面，避免"两边都能改但行为不一致"。
- **档位取值口径**：桶容量按"一次正常人工操作的实际请求数"上取整（改密/绑定 TOTP 一次流程 ≤ 3~5 次），补充速率保证 20 分钟窗口内累计额度远大于任何 UI 流程——**打得断爆破、打不断业务**；e2e 全量 40 分钟对同一端点最多 5 次调用，实测不触发（§五）。
- **三条形状锁**（`rate_limit.rs` 内 `#[cfg(test)]`）：① `every_sensitive_pattern_is_a_registered_route_template`——递归读 `src/router/*.rs` 的注册表，逐条对账档位里的 `route_pattern` **必须是已注册路由模板**；写成真实路径（如 `/system/pat/123/rotate-ak`）会静默失配并回落 `*`，规则形同虚设；② `sensitive_tiers_are_strictly_tighter_than_global_default`——每条容量必须 < 全局默认（防"加了个更松的规则还以为加了保护"）；③ `sensitive_patterns_use_axum_curly_placeholders`——禁 `:id` 形态（axum 0.8 用 `{id}`）。
- **路由鉴权全覆盖矩阵**：回代码复验后判定**已由既有守卫覆盖**——`middleware/permission.rs::test_scanned_protected_routes_are_registered`（O-5，直接扫描 `router/mod.rs` protected 子树 → 各 router 函数体 → 全部 `.route(...)`，断言"⊄ PERM_ROUTE_TABLE ∪ 仅登录白名单 ⇒ 红"，且带 `scanned.len() > 250` 的解析器失效自检）与 `integration_tests/menu_perm_contract.rs`（PERM_ROUTE_TABLE 每键 ⊆ `sys_menu.perms`）已构成同源两角；本批不复制第三份清单，而是把同一纪律**用到限流档位上**（①号形状锁）。台账如实登记，不假装新建。

### 3.2 真缺陷①：限流跨档位饿死（分桶语义，3.1 的直接后果）

**现象**：敏感档上线后 e2e F71 稳定 429×2。
**根因**：`rate_limit_bucket_key(tenant, ip)` 对**所有规则共用一个桶**——`/profile/updatePwd`（容量 5）打满后，同一客户端的 `/system/user/list`（走 `*`，容量 100）也一并被拒。b71 之前只有 6 条规则且各档容量差足够大，跨档撞桶在实践里不存在，所以缺陷一直隐身。
**修复**：`RateLimitTier { config, own_tier }`（`sys_rate_limit_service.rs`，`resolve_tier_for_route()` 判定"是否命中一条**启用的精确档位**"）+ `rate_limit_route_bucket_key(tenant, ip, route)`（`middleware/rate_limit.rs`）⇒ **自有档位走路由级桶，回落 `*` 的走共享桶**。`RateLimitConfigCached` 新增 `#[serde(default)] own_tier`，升级期旧缓存值缺字段自动为 `false`（= 现状），不破契约。
**回归锁**：单测 `test_own_tier_buckets_are_isolated_per_route`（纯键形状）+ 集成 `test_own_tier_exhaustion_does_not_starve_other_routes`（端到端：打满 updatePwd 到第 6 次 429 后，20×`/system/user/list` 与 `POST /system/pat/999999/rotate-ak` 必须**不得** 429）。

### 3.3 A.2 重资源入口：AI 推理并发闸（B5）

`src/ai/gate.rs`（新）+ `[ai].max_concurrency`（缺省 **4**，clamp `[1,256]`）+ `admit_inference()`（`ai/handler.rs`）。
**取舍：拒绝而非排队**——与 b71 WebHook 出站闸（事实不可重放 ⇒ 排队）刻意相反：推理是"可重来的人类请求"，让用户等 60s 不如立即 **429 + `Retry-After` + i18n `error.ai.busy`**（zh/en 同步）。`/ai/chat` 与 `/ai/replay` **共用同一入口函数**，两条入口背压口径不得分叉。
上限**刻意不读** `sys.ai.*` 热配置：否则"管理端改了上限、闸门仍是首次建闸值"→ 行为分裂（C.7 配置归类明确）；`config_service.rs` 注释写明该字段不透传热更值。
许可必然归还：LLM 客户端自带 `reqwest .timeout`（`ai/provider.rs`），无"持许可卡死"路径。

### 3.4 #4 组件级 metrics 内建（B2）

`observability/metrics.rs`（+154）：新增 `stepby_outbound_requests_total{component,outcome}` 与 `stepby_outbound_duration_seconds{component}` 直方图；`record_outbound(component, outcome, secs)`；**`OutboundGuard` RAII**（`start()/succeeded()`）用于多 `?` 提前返回的出站函数——手写计数在 5 条失败出口里必漏 4 条（`ai/provider.rs` 正是这种形状）。outcome 五档：`ok|error|timeout|rejected|panic`。

接入面（**每种外部依赖都在唯一一处记录**，杜绝口径漂移）：

| component 标签 | 位置 | 备注 |
|---|---|---|
| `mail` | `mailer_service.rs` | `match` 区分 **timeout 与协议错误**两种结局（原实现二者合一，SMTP 卡死与认证失败在指标上不可分辨） |
| `sms` / `im_robot` | `sys_msg_service.rs` | generic / 阿里云 / 腾讯云三型同标签族；IM 群机器人此前完全无指标 |
| `oauth_token` / `oauth_userinfo` | `sys_oauth_service.rs` | 分组件记账——二者故障面不同（IdP 令牌端点挂 vs userinfo 端点挂） |
| `webhook` | `sys_web_hook_service.rs:1284` | **`finish_log` 失败走 `?` 提前返回、不计入本指标**：那是"审计写入故障"，混记会让 webhook 健康度被 DB 抖动冒充（口径失真比缺指标更糟） |
| `storage:<kind>:<op>` | `storage/mod.rs::TracedBackend` | **构造点装饰器**：改实现则 local/s3 两份方法体各写一遍必然漂移；改调用点则上传/预览/删除/连通性 8+ 处漏一处即静默盲区。标签带 op——只按后端分桶会把"list 慢、save 快"的真实故障形态平均掉 |
| `ai` | `ai/provider.rs`（RAII）+ `ai/handler.rs`（`rejected`） | 闸满拒绝也计数，背压是否生效可直接看图 |
| `probe:<name>` | `health_probes.rs` | 探活本身也是出站调用，不得成为指标盲区 |
| `bg:<label>` | `common/background.rs` | 后台任务结局（`completed\|timeout\|panic`） |

### 3.5 #6 异步任务统一范式（B4）

`src/common/background.rs`（新）：`spawn_tracked(label, budget, metrics, fut)` = **超时（`tokio::time::timeout`）+ panic 隔离（`AssertUnwindSafe(...).catch_unwind()`）+ 失败留痕 + `bg:<label>` 计数**；`LIGHT_DB_BUDGET` 常量收口原三处各自手写的同一个 5s（`oper_log::OPER_LOG_TIMEOUT`、`permission::PERMISSION_AUDIT_LOG_TIMEOUT`、本层）。
**13 处裸 `tokio::spawn` 全部改造**：`ai/handler` 4（AI 历史落库/失败留痕）、`auth`、`ak_sign`、`sso_handler`、`ws_handler`（连接计数 DECR——漏减会让"在线连接数"长期偏高）、`scheduler` Drop 兜底锁释放、`main.rs` 启动探活等。
**有意不做**（写进模块文档防被"顺手统一"）：① 长驻循环（WS 读写环、调度器主循环、投递 worker）不套——对它们"超时"= 砍断合法长任务，语义倒置；② 本层**不重试**——重试策略属业务语义（幂等/退避/上限各不同），本层只保证"要么完成，要么留下可观测的失败"。
**形状锁**：`fail_closed_guard.rs::background_spawn_tasks_are_guarded_or_explicitly_exempted`（+124 行）——递归扫生产码全部 `tokio::spawn(`，要求窗口内**同时**存在 panic 隔离与超时，或命中 `EXEMPT` 表（4 条，逐条写理由：守卫实现自身 / WebHook 出站 per-hook timeout / 调度器 job 包装 / 锁续期循环）。窗口**止于下一个 spawn**，防隔壁任务洗白本条（形状锁最怕假阴性通过）。

### 3.6 #5 外部依赖健康检查接入 `/health`（B3）

`src/handler/health_probes.rs`（新，697 行）+ `[health]` 配置段（`HealthConfig { external_probes: "off|basic", probe_timeout_ms, probe_cache_ttl_secs }`）。

设计期写死的三条陷阱（模块文档在案，实现逐条对照）：
1. **公开端点默认改行为** ⇒ 默认档 `off` = 现状，响应体新增字段用 `#[serde(skip_serializing_if = "Option::is_none")]`，off 档下 `external`/`externalStatus` **完全不出现**（集成锁 `it_com_health_external_probes_off_contract` 钉死"与改造前等价"）；
2. **探针打爆依赖** ⇒ 每档 `probe_timeout_ms`（clamp 200..=10000ms）+ 结果缓存（`probe_cache_ttl_secs`，clamp 5..=3600s）+ **轮次互斥**（同轮并发请求只跑一次真实探测）+ basic 档只做**零副作用**探测；
3. **可选依赖误杀实例** ⇒ `ProbeStatus{Up,Degraded,Down,Skipped}`，`SKIPPED` 在聚合中**中性**（未配置 AI/存储 ≠ 实例不健康），聚合仅 `DOWN > DEGRADED > UP`。

五个 basic 探针的真实语义：`mail` = lettre `transport.test_connection()`（**只做 SMTP handshake，绝不发信**）；`ai` = `GET {base}/models`（**零 token 消耗**，未启用返回 `Ok(None)` ⇒ SKIPPED）；`storage` = `writable_probe()` 写-删往返（**留无残留**断言 + 因含同步 IO 而被 `spawn_blocking` 包裹，形状锁 `blocking_only_fs_helper_is_called_from_blocking_pool` 锁住）；`webhook` = `count_enabled()` 与近窗口 `count_by_status_since(failed)`（不投递真实回调，防探针变成攻击流量）；`ip_geo` = DNS TXT 解析。
**脱敏**：`sanitize_detail()` 对任何 detail 做 URL userinfo 剥离 + `password=/passwd=/token=/secret=/bearer` → `<redacted>` + 折叠空白 + 200 字符截断（C.9 日志脱敏同源口径）——集成锁断言 detail 中**不含凭据形态字符串**。
**启动侧**：`main.rs` 以 `spawn_tracked("health_startup_probe", 30s, …)` 探一次（非 Off 才探），满足 B.5"启动检查 + 运行时探活"，不得只连一次就假定永久可用。
**AGENTS 开关规范⑧**：`integration_tests/mod.rs` 登记 `settings.health = HealthConfig::default()` 钳制（部署态漂移不得污染测试结果）；用例需翻档时在 `configure` 闭包内显式声明（禁进程级 `set_var`，会污染并行测试）。
`config.toml.example` 新增 `[health]` 段（+34 行）：兼容口径 / 开启须知 / 脱敏 / 缓存分档 / 非法值 fail-safe 回落全部注明；含单测 `test_shipped_config_template_pins_external_probes_off` 钉死**模板缺省 = off**。

### 3.7 真缺陷③：`/metrics` uptime 首抓恒 0

`health.rs`：`START_TIME: OnceLock<Instant>` 此前在**首次渲染指标**时才初始化 ⇒ LB 第一次抓取永远看到 `uptime=0`（e2e F135 实测红）。改 `mark_process_start()` 由 `router::build_app()` 首行调用——路由装配 = 进程启动路径（`main` 与集成 `TestContext` 都经过它），起算点与"进程就绪"同义。重启后实测首抓 `uptime 23`（§五 轮 8）。单测 `process_start_marker_is_idempotent` + `uptime_grows_monotonically_from_marked_start`。

### 3.8 真缺陷②：权限指令"恢复显示"永久隐藏（vue）

`hasPermi.ts` / `hasRole.ts` 的 `updated` 钩子在权限**由无到有**时执行 `el.style.display = 基线`，而基线采集写在了 `display='none'` **之后** ⇒ 采到的基线就是 `none`，元素恢复即永久隐藏（授权页签来回切换、角色变更后必然触发）。
修复：抽 `function hide(el)` —— **先 `getOriginalDisplay(el)` 采集基线，再写 `none`**；两文件同族同改。
回归锁：`hasPermi.test.ts`（19 例）/ `hasRole.test.ts`（21 例），含 `it.each` 驱动矩阵（`flex|grid|inline-block|block` 四种原值都要按原值恢复）、非法入参两侧一致隐藏、钩子集只有 `mounted/updated` 且二者同源，以及**形状锁** `hide() 先采集基线，且裸写 display:none 仅 1 处`。
**变异证伪**：临时把 `hide()` 改回"先写 none 再采集" ⇒ 形状锁与行为锁**同时变红**（首轮该锁是虚锁，见 §五 轮 6 的自查记录）。

### 3.9 真缺陷④⑤ 与存量形态缺陷

- **`useTreeNode.addNode` 生产静默丢数据**：b70 的"P2 修复"只做了半截——`if (import.meta.env.DEV) console.warn(...)` 在生产**什么都不发生**，用户填完的字段被丢弃且无提示。改为 `ElMessage.error(t('build.addNodeTargetMissing'))` 且**不关对话框**（可直接重试）。
  **顺带抓出 i18n 命名空间错误**：首版写成 `tool.build.*`，而 `zh-CN/index.ts` 是把 `tool.ts` 顶层键**展开**进聚合的 ⇒ 正确键是 `build.*`；写错会命中缺失兜底、把裸键刷进 toast。**教训：mock 的 `t()` 抓不住错命名空间，静态守卫（i18n guard）才是兜底**——本批该守卫当场变红，随即补 zh/en 两条键并修 `useTreeNode.test.ts` 期望。
- **三处未捕获 Promise 链**（F3）：`operlog/downloadArchive`、`report/view` 的 `watch(mode)` 链（内层 `getDashboard` 一并挂链尾覆盖）、`ErrorMonitor/goDetail` 的动态 `import('@/router')`（chunk 404 时用户点了没反应）。统一收口：失败提示仍由全局响应拦截器给出，本处保证"结局有主"，DEV 留 `console.error`；`ErrorMonitor` 额外整页兜底跳转（同源路由，无外跳面）。回归锁 `unhandledPromise.guard.test.ts` 静态扫描全仓 `.then(` 无 `catch` 形态（带 `CRUDDTO_LIST_API_ALLOW` 白名单逐条对账）。
- **`dns_txt::lookup_txt`**：`async fn` 内**每次**同步 `read_to_string("/etc/resolv.conf")`（形态错误 + 重复）⇒ 提为 `LazyLock` 一次求值（环境变量与 resolv.conf 在进程生命周期内不热改）；`std_fs` −1、首次 DNS 查询承担该 IO。
- **`upload.rs` 兜底目录 `.ok()`**：把"目录建不出来"折叠成"看起来已就绪"，真正失败推迟到写文件且报错与根因无关 ⇒ 改 `if let Err` WARN（**不改返回值契约**）。
- **`sys_pat_service` `last_used_at` 写失败 debug→warn**：该字段是 PAT 生命周期与"长期未用仍有效"凭据收敛的输入，静默失败会让字段**悄悄说谎**。

### 3.10 前端导航守卫全分支测试（F1，本批最大测试增量）

`src/permission.test.ts`（新，231 行 / 17 例）：类型化桩（`RouteLike`/`RouteRecord`/`GuardResult`/`GuardFn`/`ErrLike`，消 13 处 `no-explicit-any`），守卫只捕获一次。覆盖白名单直放、无 token、有 token 无角色、动态路由加载失败、`next(false)`、以及 **redirect 转义契约**：
```ts
expect(String(res).split('&').length, 'redirect 内的 & 必须被转义，不能出现裸 &').toBe(1)
expect(new URLSearchParams(String(res).slice('/login?'.length)).get('redirect'))
  .toBe('/system/user?deptId=3&pageSize=50')
```
（首轮此断言写成"split 长度 2"是**我自己过严**——编码后裸 `&` 应为 0 个，改回 1 并加 decode 往返证明可还原。）

## 四、门禁结果（全量真实执行，最终产物）

| 门禁 | 结果 |
|---|---|
| `cargo fmt --check`（axum，`-j 4`） | PASS（0 diff） |
| `cargo clippy --all-targets -- -D warnings` | PASS（EXIT=0） |
| `cargo test --lib` | **1426 passed / 0 failed**（b71 基线 1394 → **+32**；`-- --list` 交叉核对同为 1426；integration_tests **274**，b71 为 270） |
| `RUSTDOCFLAGS="-D warnings" cargo doc --no-deps --document-private-items` | PASS（0 警告） |
| `vue-tsc --noEmit` | 0 错误 |
| `eslint .` | 0 error / 0 warning |
| `vitest run` | **92 文件 / 1162 用例全绿**（b71 87/1096 → +5 文件 / **+66** 例） |
| vitest 覆盖率（全 `src` 默认口径） | 语句 **69.30** / 分支 **62.86** / 函数 **55.80** / 行 **70.33**（b71：68.66 / 62.09 / 55.40 / 69.69，四项全部上移） |
| `vite build`（embedded + production 双模式） | EXIT=0；模式正确性按**入口 chunk** 判定 |
| `scripts/seed_diff.py` | **PASS：漂移 0 / 豁免 48**（首跑 FAIL 19 处为工具假漂移，定性见 §五 轮 5） |
| e2e 主套件（main.mjs，分 5 段前台） | **142 features / 1211 断言 / ❌0 / SKIP 5**，5 段全 EXIT=0 |
| a11y 全站（a11y-full.mjs） | **560 / 560**，EXIT=0 |
| ux-compat（三视口） | **11 / 11 PASS**（需 `STEPBY_UI_URL=http://localhost:8080`，缺省指 :5173 会 CONNECTION_REFUSED 假失败） |
| perf-budget / duplicate-deps | **6/6 PASS** / **0 重复** |
| deep-e2e（全量分 6 段） | **86 模块 / ✅1053 / ❌0 / SKIP 48**（分段 302+172+134+158+149+138 = 1053，与全量单轮同数；约 40.5 min；全段 EXIT=0） |
| 后端窗口日志 | **0 ERROR / 47 WARN**，WARN 逐条归入设计内负路径（限流拒绝、探活降级、best-effort 留痕） |
| `graphify update .` | 已执行（24636 nodes） |

## 五、循环轮记录（真实执行与失败归因）

| 轮次 | 范围 | 结果 | 判定与动作 |
|---|---|---|---|
| 轮 1 | 后端四门禁（限流档位 + 分桶改造后） | schema 等价性总锁**红** | 真信号：新增 `ensure_sensitive_rate_limit_tiers` 未登记进 `run_all_initialize_fallbacks` 与 `harness_covers`——总锁确实在防"兜底与迁移漂移"。补登记后绿 |
| 轮 2 | `cargo clippy --all-targets` | `needless_question_mark` ×2、`explicit_auto_deref` ×1、`doc_lazy_continuation` ×2 | 逐项真修（去 `Ok(…?)`、直接传 `name`、storage 文档列表补空行），不做 `#[allow]` 绕过 |
| 轮 3 | `cargo doc -D warnings` | 2 红：私有项 intra-doc 链接 `[probe_inner]`、```ignore 伪代码块 | 改反引号代码 Span / 围栏换 ```text；`metrics.rs` 同类一处 |
| 轮 4 | e2e 主套件首跑 | **F71 429×2** | 不是"e2e 太脆要放宽"，而是 §3.2 真缺陷：跨档共桶 ⇒ 修分桶 + 加隔离锁 |
| 轮 5 | `seed_diff.py` | **FAIL：sys_rate_limit 漂移 19**（`key=(7..25,) seed='种子有' -> live='运行库无'`） | 回代码定性：两侧**按业务键内容完全一致**，只是代理 PK 序不同 ⇒ 工具缺 `BUSINESS_KEY`/`SURROGATE_PK` 登记（b71 定式）。登记后 **PASS 漂移 0**——假漂移不得靠"改断言"消化，要修测量工具 |
| 轮 6 | 新回归锁自证（**本批最有价值的自查**） | 跨档隔离集成锁在**变异后仍绿** ⇒ 是**虚锁** | 临时插 `tracing::warn!` 取证：harness 把 `*` 钳到 1e6/1e6（`integration_tests/mod.rs:407`），"其它接口不被饿死"在缺省下恒真。用例内显式把 `*` 钉回 100/10 + `invalidate_all_cache` 后，变异**立刻复现 429** ⇒ 锁决定性成立，随后撤诊断码与变异。**同轮替换一处危险步骤**：`/system/user/resetPwd` 会改到 admin 密码并破坏并行用例，改用 `POST /system/pat/999999/rotate-ak`（同为敏感档、零副作用） |
| 轮 7 | e2e F8 | 红（限流配置页首页看不到 `*` 行） | 环境耦合假失败的真因是**本批把 6 行涨到 25 行**：改为先按 `routePattern=*` 过滤再断言"行数=1 + 全局默认 tag"，断言只依赖契约、与数据量解耦；末尾重置过滤条件 |
| 轮 8 | 后端改动后重启 :8080（停计划任务 → `cargo build -j 4` → 起任务 → 探活 + ≥25s 预热），main.mjs 全量 5 段复跑 | 1211 / ❌0，全段 EXIT=0 | 同时验证 §3.7：重启后首抓 `uptime 23`（修复前恒 0） |
| 轮 9 | deep-e2e 分 6 段 | 302/172/134/158/149/138，❌0，全段 EXIT=0 | 其中一段超 10 分钟被系统转后台 ⇒ **前台等待完成通知后读日志**（不反复 tail、不截断 stdout） |
| 轮 10 | a11y + ux-compat + perf-budget + duplicate-deps + vitest/tsc/eslint + 覆盖率 | 560/560、11/11、6/6、0 重复、92 文件/1162 例、四项覆盖率上移 | 最终产物与最终代码状态一致复验 |

告警对账：窗口 47 WARN 全部逐条归类（限流拒绝 = §3.1 设计意图；探活降级 = off 档不触发、basic 档本地无 SMTP 属真实 DOWN；best-effort 留痕 = §3.5/§3.9 有意升为 WARN）；**0 ERROR**。

## 六、落地核查清单（逐项实证）

- [x] C.10：19 条敏感档位入库（`initialize` 4.2a 接线 + schema 总锁登记 + 3 条形状锁 + 2 条集成锁）；
- [x] 分桶语义修复：`own_tier` ⇒ 路由级桶 / 共享桶；`#[serde(default)]` 保升级期契约；端到端饿死锁绿且**变异可复现 429**；
- [x] A.2：`[ai].max_concurrency` 缺省 4、闸满 **429 + Retry-After + error.ai.busy（zh/en）**，`/ai/chat` 与 `/ai/replay` 共用入口；
- [x] #4：`stepby_outbound_requests_total/_duration_seconds` 上线，8 个组件族全部接入（含 RAII `OutboundGuard`）；`storage` 用构造点装饰器，`webhook` 明确排除审计写故障；
- [x] #5：`[health].external_probes = off|basic`（**默认 off = 现状**，off 档响应体与改造前逐字段等价并有契约锁）；5 个探针真实打依赖、零副作用、带超时/缓存/轮次互斥/脱敏；启动探活走 `spawn_tracked`；`integration_tests/mod.rs` 完成 AGENTS ⑧ 钳制登记；
- [x] #6：13 处裸 `tokio::spawn` → `spawn_tracked`；形状锁 `background_spawn_tasks_are_guarded_or_explicitly_exempted` 绿，扫描器 `spawn_unguarded` **0**、`tokio_spawn` **18→5**；
- [x] 真缺陷：跨档饿死 / 指令恢复态永久隐藏 / uptime 首抓恒 0 / addNode 静默丢数据（含错命名空间） / 三处未捕获 Promise——5 类全部修复 + 回归锁 + 变异或反证核验；
- [x] 存量形态缺陷：`dns_txt` 同步 IO、`upload` `.ok()` 折叠、`last_used_at` debug→warn 全修；
- [x] 前端基线：17 例导航守卫全分支 + 40 例双指令 + 7 例 useTreeNode + 2 例 Promise 静态守卫；
- [x] 文档：AGENTS 门禁表 / TESTING / RUN-RECIPE / SECURITY / deploy README 能力矩阵（§七）。

## 七、文档更新矩阵

| 文档 | 更新 |
|---|---|
| 本台账 | 新建 `docs/optimization/quality-batch-72-2026-10-17.md` |
| `AGENTS.md` | 门禁表基线：后端 lib **1394→1426**、integration **270→274**；vitest **87/1096→92/1162** 与覆盖率四值；deep-e2e 复跑口径；种子漂移行补"档位表按业务键对账"；**§11 性能基线行订正**（原判"example 为占位"过期——`benches/hot_paths.rs` 已是真实基准：masking / ak_sign / sort / webhook_legacy_events，发布前须 `cargo bench --bench hot_paths`） |
| `TESTING.md` | 后端 1426 / 集成 274 与本批 +32 例逐项；前端 92 文件 / 1162 例与分目录覆盖率 |
| `stepby-vue/tests/e2e/RUN-RECIPE.md` | 新增 §3.58（b72）：F8 数据量耦合的过滤式断言配方、F71 跨档饿死取证、`[health]` 翻档需在 `configure` 内声明、deep-e2e 分段被转后台时的正确接管姿势、b72 门禁终值 |
| `SECURITY.md` | 敏感操作独立限流由"应做"改"已做"（19 档 + 分桶语义 + 打爆破/不打业务取值口径）；`/health` 外部探活档位与"默认 off / 零副作用 / 脱敏"三条边界 |
| `deploy/README.md` | 能力矩阵新增 `[health].external_probes`（`off\|basic`，默认 off，开启前置：探针预算与缓存 TTL）与 `[ai].max_concurrency`（默认 4，启动只读）；配置模板注释同步 `config.toml.example` |
| `scripts/rust_hygiene_scan.py` | 新增 `spawn_unguarded` 类（含 `EXEMPT` 定式与窗口截断规则）；QUALIFIED 登记 `health_probes.rs::writable_probe`（+ 指向机器锁） |
| `stepby-axum/scripts/seed_diff.py` | `BUSINESS_KEY["sys_rate_limit"] = ("route_pattern",)` + `SURROGATE_PK` 登记，注释写明 b72 实证（代理 PK 演进合法） |

## 八、方法论沉淀

1. **新能力自己跑出的失败最值钱**：F71 的 429 不是"e2e 需要放宽"，而是分桶语义缺陷的唯一暴露路径——b71 之前规则只有 6 条、跨档撞桶不存在，任何单测都设计不出来。**新增能力要顺带创造让旧缺陷现形的条件**，并在失败时先怀疑实现、后怀疑断言。
2. **虚锁的判据是"变异后必须红"**：跨档隔离锁首轮变异仍绿——因为 harness 把全局档钳到 1e6/1e6，"不被饿死"恒真。**测试环境的缺省值会把自己的断言洗白**；凡是"某接口不受影响"类断言，必须显式钉住对照组的配额再断言。
3. **形状锁的扫描窗口要止于下一个同类点**：`spawn_window` 若不截断，"隔壁任务已加守卫"会把本条裸 spawn 洗白——**假阴性通过**比不过更危险。
4. **指标口径要按"故障面"分桶，不按"代码归属"分桶**：`oauth_token` 与 `oauth_userinfo` 拆开（IdP 两个端点挂法不同）、`storage:<kind>:<op>` 带 op（否则"list 慢 save 快"被平均掉）、`webhook` 排除审计写失败（否则 DB 抖动冒充出站故障）。**口径失真比缺指标更糟**。
5. **多失败出口的函数用 RAII 记账**：5 条 `?` 出口手写计数必漏 4 条；`OutboundGuard` 把"结局"绑到作用域退出。
6. **装饰器优于改实现/改调用点**：两份实现各写一遍必漂移、8+ 调用点必漏；**构造点装饰 = 唯一一处 + 调用方零改动**（`TracedBackend`）。
7. **公开端点加能力必须"默认 off + 字段缺省"**：`/health` 是 LB/监控抓的，改响应形状即改变外部行为；`skip_serializing_if` + off 档契约锁，把"与改造前等价"钉成可证伪事实。
8. **探针三条铁律**：不改默认行为 / 不打爆依赖（超时 + 缓存 + 轮次互斥 + 零副作用）/ 不误杀实例（可选依赖 SKIPPED 在聚合中中性）。缺一条就会把"健康检查"变成故障源。
9. **背压取拒绝还是排队，取决于"能否重来"**：推理（人类请求，可重来）⇒ 立即 429；WebHook 出站事实（不可重放）⇒ 排队。**同一个 Semaphore 语义在两个场景相反，必须写进注释**否则下一批会"统一"掉。
10. **配置归类决定"上限从哪读"**：并发闸刻意读启动配置而非 `sys.ai.*` 热键——热改后闸门仍是首次建闸值，会出现"管理端显示 8、实际 4"的行为分裂（C.7）。
11. **幂等播种要"只补缺失、不覆盖已有"**：管理员调过的配额必须优先，否则每次重启把运维调优抹掉；同时**播种值即档位单一事实源**，DB 只提供运行态覆写。
12. **规则表必须与路由注册表对账**：`route_pattern` 写成真实路径（非 `{id}` 模板）会**静默失配回落 `*`**，形同虚设——"档位 ⊆ 注册模板"必须是机器锁，不能靠人读。
13. **mock 抓不住命名空间错误**：`t()` 被 mock 时 `tool.build.x` 与 `build.x` 都返回同一个桩串；**i18n 静态守卫**（扫源码键引用 ⊆ 语言包）才是这类缺陷的唯一兜底。聚合方式（`...spread`）决定键的真实前缀。
14. **样式"恢复"类逻辑要先采集基线**：`display` 的还原值必须在写 `none` **之前**读取——同族两个指令一起改，并各加形状锁（`hide()` 内先 `getOriginalDisplay`）；"发现一处就只修一处"必然留下第二条（b71 §八.14 同律）。
15. **基线数字要做量级对账**：本批 `-- --list` 交叉核对 1426 / 274，与实跑同数才入库（b71 §八.11 教训沿用）；vitest 增量按 `it`/`it.each` 展开数核对（+66）。

## 九、悬挂提交分析（三仓逐项定性）

| 仓 | dangling | 定性 | 处置 |
|---|---|---|---|
| `stepby-axum` | 0 | — | 无需处理 |
| 根仓 | `04cbc86` / `e15d753` | b71 §九已逐项验证为 **amend 前残骸**（HEAD 为其超集，零未合并内容） | 维持残骸判定，不 merge、不 `gc --prune`（不可逆且无体积收益，随自动 pack 自然回收） |
| `stepby-vue` | `4048c53` / `bdf4179` / `28c83c0` / `7796775` / `fb045f1` | b71 §九已逐项验证：前三为 amend 前残骸（28c83c0 是"临时覆盖率产物差点入库"的指纹），后二为**仅改 message 的同树 amend**（`git diff --stat` 两侧同树 = 空输出） | 同上 |

**本批新增提交后复扫口径**（`git fsck --no-reflogs --unreachable`）：三仓未新增悬挂体；根仓本批提交**一次成文、无 amend**，故不产生新残骸。
**纪律沿用**：提交前 `git status` 审 include 内容、`git diff --cached --stat` 复核；本会话外工作（logo 文件、`stepby-vue/graphify-out/`）逐路径排除不入库。

## 十、Git 收尾

- `stepby-axum`：**`37ca4a0`**（43 文件 +2961/−254，其中 4 个新文件 1297 行）——敏感限流 19 档 + 分桶饿死修复 + 出站指标族 + 后台任务范式 + `/health` 外部探活 + AI 并发闸 + uptime/形态缺陷。
- `stepby-vue`：**`f0f9d38`**（15 文件 +881/−35，含 5 个新测试文件 703 行与 `RUN-RECIPE.md` +62 行）——双指令恢复态真缺陷与全分支测试、导航守卫 17 例、未捕获 Promise 收口、useTreeNode 丢数据（含 i18n 命名空间订正）、e2e F8 断言加固。
- 根仓：本提交（台账 + `AGENTS.md`（门禁表 + 硬基线 #2/#4/#5/#6/#10 五条落地口径）+ `TESTING.md` + `SECURITY.md` + `deploy/README.md` 能力矩阵 + `scripts/rust_hygiene_scan.py`（新增 `spawn_unguarded` 类）+ graphify 同步 + 两个 gitlink）。
- **不入库的本会话外工作**：`stepby-logo.miora`、`stepby-logo_assets/*.png`、`stepby-vue/src/assets/logo/{logo.svg,logo-monochrome.svg}`、`stepby-vue/graphify-out/` —— 逐路径排除（与 b71 同口径；提交前 `git diff --cached --stat` 审 include 内容，axum 43 项 / vue 15 项均与台账一致）。
- 推送：**待用户明确指示**（本批未自行 push；根仓无远端，仅本地历史）。
- 提交后悬挂复扫：三仓与 §九 表完全一致（axum 0 / 根仓 2 / vue 5），**本批零新增残骸**（两子仓与根仓均为一次成文、无 amend）。
- **发布前安全审查口径**：Qoder Security 的 `l2_enabled` / `l3_enabled` 本机仍为 `false`（`status=ok` = 组件就绪但档位关闭），故本批**未做**人工 L2/L3 审查；已做的安全面为代码侧守卫与门禁（fail-closed 形状锁、脱敏单测、`/health` off 档契约锁、敏感档位形状锁）+ 双仓 CI 的 Security Scan（推送后核对，见 §十之后回填）。

