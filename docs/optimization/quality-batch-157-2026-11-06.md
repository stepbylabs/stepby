# 批次一百五十七（b157）· 增量轮 · 2026-11-06

> 主题：**「读不出来」被折叠成「空 / 默认 / 假空流程」**。AGENTS 69(a)／70／71 那一族在 b157 的
> 收口面：后端把 `unwrap_or_default()` / `.ok().flatten()` / `if let Ok(..)` / `let _ =` 的读点
> 收成**三态结局类型 + 单一通道**；前端把「加载失败 ⇒ 空态」「脏配置 ⇒ 订阅全部」「读不出的图 ⇒
> 空画布可直接保存」三类折叠收成**显式失败态 + 可重试 + 写侧首行守卫**。
> 轮次档位：**增量轮**（按 `AGENTS §测试门禁全景` 的轮次节奏，全量轮排在 b160）。

## 0 本轮的立项问法

上一批（b156）照亮的是「读失败不得折成空值 / 默认值 / 0 / 未配置 / 没残留」在文件系统侧、
共享态写侧、WS 背压侧、看板聚合侧、令牌归属侧的五个残余断面。本批问的是同一句话的**最后两层**：

1. **后端还剩下哪些读点把「故障」与「没配 / 没有」写成同一个值？** 答案集中在四类公共件：
   策略类配置键、JSON 文本序列化、审计快照、共享态缓存读。它们的共同形状不是"没判断"，
   而是"判断了，但判断的结果没有一条**所有消费点都必须走**的通道"——于是每处各写一遍折叠，
   每处严格度都不同（㉘）。
2. **前端还有哪些字段的空值本身带语义？** 这一层比后端更贵：`subscribed_events` 的空数组
   等于「订阅全部」、`graph_json` 的空等于「空流程」、`oper_diff` 的空数组等于「服务端确认无变化」。
   读失败一旦折进这些值，用户按下保存就把「读不出来」签成了「事实」，且不可逆。

## 1 后端项1：策略类配置键的读三态（`common/config_policy`）

### 1.1 立案

`sys.pwd.*`、审计告警三阈值、`sys.account.captchaEnabled` / `registerUser`、
`sys.account.blackList`、`sys.role.fieldPermEnabled` 这些键的读点此前一律
`get_config_value(...).await.unwrap_or(默认)` 或 `.ok().flatten().unwrap_or(默认)`：

- **没配**（`NULL`）与**读失败**（DB/共享态故障）在调用点得到同一个默认值；
- 策略类键的默认值是**安全方向**的（如强改密闸门默认 `off`），方向恰好正确，但"为什么走到默认"
  没有任何观测面——运维看到的只有"策略又变回默认了"；
- 更贵的一支是**反方向默认**：`registerUser` 默认 `true`、`captchaEnabled` 默认 `true`。
  读失败折成默认 `true` 会让"注册/验证码"在故障期间被**打开**，而日志里只有一条无原因的默认值。

### 1.2 落法

- `src/common/config_policy.rs`（新，1241 行）：
  - `ReadOutcome<T> { Set(T), Absent, Unavailable(Arc<str>) }`——**三态**；
  - `FallbackKind { NeverRead, CacheStale, FixedDefault }`——读不出来时这个值是哪来的；
  - `PolicySlot<T>`：每个策略键一个进程级槽位，**成功读**才刷新快照，
    `Unavailable` 沿用本作用域最后一次已生效值（`stale_snapshot`），从未读成功过则记 `never_read`；
  - 指标 `stepby_config_policy_read_total{outcome}` / `stepby_config_policy_fallback_total{kind}`，
    由 `ReadOutcome::ALL × FallbackKind::ALL` **派生**渲染；`handler/health.rs` 挂进 `/metrics`；
  - 首告 WARN 按 `(键, 结局, held)` 去重：同一键的 `Unavailable` 只告一次，`held` 变化再告一次
    （"还在沿用旧值"本身是状态变化）。
- 消费点统一改走槽位：`common/pwd_policy.rs` 三槽（`GATE_SLOT` / `FORCE_SLOT` / `DAYS_SLOT`）、
  `handler/sys_oper_log_handler.rs` 三个告警阈值、`service/auth_service.rs` 四槽
  （`CAPTCHA_SLOT` / `REGISTER_SLOT` / `BLACK_IP_SLOT` / `FIELD_PERM_SLOT`）。
- `parse_bool_flag(raw, explicit_true)` 保留两个**相反**默认方向：布尔键的默认值由调用方声明，
  不靠 derive Default 的盲值（《开关类能力设计规范》①）。

### 1.3 判据与变异

- `common::config_policy::tests` **+12**：三态分流、`Set` 永不回落、`Absent` 取固定默认、
  `Unavailable` 分 `stale_snapshot` / `never_read`、首告去重、指标派生覆盖每一支、
  槽位不跨作用域串值、非法布尔回落并 WARN。
- `middleware::pwd_gate` 的读失败**不再一律 fail-closed 到默认**：有历史快照时沿用（并计数），
  从未读到过则 fail-closed；`getInfo` 与闸门读同一槽位同一快照（此前两处各读一次，
  故障时可能一个放行一个拦）。
- 盘上变异：把 `Unavailable` 分支改成 `Set(默认)` ⇒ 只红"读失败不得冒充没配"；
  把 `stale_snapshot` 改成 `never_read` ⇒ 只红"沿用旧值必须可归因"。

## 2 后端项2：JSON 文本序列化失败的单一出口（`common/json_text`）

### 2.1 立案

改造前实测 **29 处 / 18 个文件**把序列化失败折成空串或跳过写入，四种折叠形态
（`unwrap_or_default()` / `unwrap_or_else(|_| "{}")` / `.ok()` / `if let Ok(..)`），
四种静默跳过（`if let Ok(` / `while let Ok(` / `&& let Ok(` / `|| let Ok(`）。
后果分档：审计快照变成 `"{}"`（变更内容永久丢失且无 WARN）、WS 帧被吞（前端收到"没有这一帧"）、
导出/响应体字段凭空消失。

### 2.2 落法

- `src/common/json_text.rs`（新，715 行）：
  - `to_json_text` / `to_pretty_json_text` → `Result<String, ServiceError>`；
  - `to_json_text_opt` / `to_pretty_json_text_opt` → `Option<String>`，调用方必须显式决定"没有"；
  - `to_masked_text`：**签名不含原文**，脱敏失败时结构上写不出原始 JSON（fail-open 不可能发生）。
- 形状锁 `FOLD_FORMS_REPLACED` 4 项 / `SILENT_SKIP_FORMS` 4 项，生产码 0 处；
  例外只允许"确实没有可序列化载荷"的站点，并逐条带理由。

### 2.3 判据

`common::json_text::tests` **+5**：成功/失败两态、错误串不泄漏原文、`_opt` 的 `None`
只在"无载荷"出现、脱敏通道不返回原文、形状锁可证伪（合成违规必须被抓）。

## 3 后端项3：审计快照不得折成 `Value::Null`（`common/audit_snapshot`）

### 3.1 立案

改造前 **31 处 / 13 个服务文件**在写 `sys_audit_change` 时
`serde_json::to_value(entity).unwrap_or(Value::Null)`：序列化失败与"这个实体没有快照"
在库里逐字节同形。审计面的价值恰在"改前/改后是什么"，而这一折让**变更内容永久丢失**
且没有任何 WARN；事后只能看到"有这次操作、字段变化为空"。

### 3.2 落法

- `src/common/audit_snapshot.rs`（新，235 行）：`snapshot_or_null(entity, site)` 是唯一出口，
  失败时落 `Value::Null` **但必须**：① 打 WARN 并点名 `site`；② 原因串过 `redact::fold_abs_paths`
  （绝对路径不得进日志，C.9）；③ 计数。
- `handler/api_contract_guard.rs` 的 `SNAPSHOT_WIRING` **逐文件计数** 13 个文件
  （gen_table 1 / sys_audit_change 4 / sys_config 2 / sys_dept 2 / sys_dict 2 / sys_job 1 /
  sys_menu 2 / sys_notice 1 / sys_post 1 / sys_role 4 / sys_tenant 3 / sys_user 4 / sys_web_hook 4），
  `const _: () = assert!(SNAPSHOT_WIRING.len() == 13)`；承诺面与真实调用点**双向对账**——
  只判"0 处折叠"会在有人整段删除时保持绿（67(c)）。

### 3.3 判据

`common::audit_snapshot::tests` **+3** + `api_contract_guard` **+2**：
逐文件计数、五支合成折叠夹具（含"注释里提一句不算"）、`face_reconciliation_problems`
点名正确通道、以及两条活性正控（`platform_domain_fold_detector_is_falsifiable` /
`the_definition_probe_is_falsifiable`）。

## 4 后端项4：共享态缓存读三态与租户域（`store_outcome` / `response_cache` / `sys_menu_service`）

### 4.1 立案

缓存读原先 `.ok()` / `.unwrap_or(` 折成 `Miss`：**共享态故障**与**缓存未命中**在调用点同形。
对权限缓存这一支，后果是"权限读不出来 ⇒ 当成没有权限缓存 ⇒ 回源查库"，方向侥幸正确；
对限流与字典缓存则是静默降级。更贵的是 `response_cache` 的键：`tenant_scope_of(&req)` 原先
把"没有 Claims"折成 `Some(0)`（平台域），于是**未认证请求**会与平台域共用同一个缓存键。

### 4.2 落法

- `common/store_outcome.rs`：`Site::ALL` 扩到 **12** 档（新增 `PermCacheRead` / `ConfigCacheRead` /
  `DictCacheRead` / `RateLimitCacheRead`），`const _: () = assert!(Site::ALL.len() == 12)` 编译期钉死；
  五条读点统一 `read_key`；三张计数表长度由 `Site::ALL.len()` 派生（`const { OnceLock::new() }`）。
- `middleware/response_cache.rs`：`tenant_scope_of(&req) -> Option<i64>`——无 Claims 返 `None`
  （**跳过缓存**），`Some(0)` 是平台域事实；早退排在 `let key =` 之前（不会先算键再判）。
- `service/sys_menu_service.rs`：`decode_perm_cache` 唯一解码出口，三态
  `Hit / Null(载荷为 null 的标记) / Unreadable`；`from_str::<PermCacheValue>` 全文件恰 1 处、
  `Self::decode_perm_cache(` 恰 2 处、`if let Ok(` 0 处（形状锁）。

### 4.3 判据

`common::store_outcome::tests` **+1**：`cache_reads_must_not_fold_unavailable_into_miss`
（`CACHE_FOLD_RECEIVER = "store.get("`、`CACHE_FOLD_FORMS=[".ok()",".unwrap_or("]`、
四处 Site、面自证 `receivers >= 8`）。
`middleware::response_cache::tests` **+3**：平台域与未知域分开、缺 Claims 在算键之前早退、
键形状对账。
`service::sys_menu_service::tests` **+2**：三态分流、单出口形状锁（含 `if let Ok(` 0 处）。

## 5 后端项5：消息重试快照「读不出来」（`service/sys_msg_service`）

### 5.1 立案

模板/渠道的云端配置快照在重试路径上被读出后直接拼成请求体：
`serde_json::from_str(...).unwrap_or_default()` 让"快照坏了"折成"参数为空"，
随后**仍去投递**；而人工批量重试与调度器重试对"这一行坏了"的正确结局**方向相反**：

- 人工批量重试：整批必须**一条都不认领、一条都不投递**（`AbortBatch`），并点名缺失行；
- 调度器重试：坏行落**终态**（`status='1'` + 原因），兄弟行照常认领（`FailRow`）——
  否则一条脏行会把重试队列永久卡死（每轮都失败、积压无限增长）。

### 5.2 落法

- `SmsCloudCtx { template_code, params }` + `sms_params_pair`：一次序列化 + 一次解析，
  **三态不折**；
- `RetryPreconditionPolicy::{AbortBatch, FailRow}`：由入口显式传入，不是运行期猜；
- `terminate_unrecoverable_row`：坏行落终态的唯一实现（`status='1'` / `retry_count` / `last_error`）。

### 5.3 判据与租户登记

- 单测 **+4**：快照三态、坏快照在**任何认领之前**判定、两个策略各自的结局、终态列写入形状。
- 集成 **+2**（`integration_tests::sys_msg`）：`test_msg_retry_batch_aborts_before_any_claim_on_unreadable_snapshot`
  （整批 404 + `retryCount` 仍 0 + 零投递）、`test_msg_retry_pending_fails_unreadable_snapshot_without_blocking_batch`
  （坏行 `status='1'`、兄弟行 `status='2'`，投递指向 `127.0.0.1:1` 保证不出网）。
- **租户门禁登记**：`tenant` 报 `R2|sys_msg_service.rs|terminate_unrecoverable_row`
  （函数体内不出现 tenant 字样）。逐条定性：只按主键改**已加载行**的 status/retry_count/last_error；
  两个调用点的行集已由入口收窄；单一实现；独立单测 + 集成用例。
  登记后 `--full --gate` 复跑 **PASS（565 文件 / 候选 8 / 差集 0）**——
  73(a)：新登记必须同批复跑并证明它真的命中，否则就是放宽。

## 6 后端项6：凭据注入冲突与登录策略槽位（`utils/crypto` / `auth_service` / `pwd_gate`）

### 6.1 立案

- 运行时主密钥 `OnceLock::set` 的返回值此前被丢弃：第二次注入（测试/重启/配置漂移）
  失败时，代码以为"注入成功"，实际生效的是**旧密钥**；两种失败（重复同值 vs 冲突异值）
  无法区分。更贵的是 `set_runtime_previous_key("")` 把"没提供旧密钥"写成了 `Some("")`。
- 登录侧四类策略（验证码/注册/黑名单/字段权限）各读一次，`getInfo` 与闸门读不同快照。

### 6.2 落法

- `KeyInjection { Adopted, Redundant, Conflicting, NotProvided }` + `classify_key_injection` 纯函数；
  `inject_runtime_key` 唯一通道；`OnceLock::set` 失败后**按生效值重判**（不是简单报错）；
  `key_conflict_detail` 只报字符长度（不泄漏密钥）。
- `set_runtime_previous_key("")` → `NotProvided`（空串是"没提供"，不是"提供了一把空密钥"）。
- 登录四槽位接入 `PolicySlot`；`enforce_ip_blacklist` 读失败不再 `Ok(())`。

### 6.3 判据

`utils::crypto::tests` **+3**、`service::auth_service::tests` **+2**：
四态分流、`OnceLock` 首写之外必须走 `inject_runtime_key`（形状锁）、空旧密钥不算提供、
黑名单读失败上抛、两个相反默认方向各自保留。

## 7 后端项7：WS 帧 / 操作日志脱敏 / panic 归因 / 迁移错误

### 7.1 WS 帧

`handler/ws_handler.rs` 六站点（welcome / broadcast / session_expired / user / pong / ping）
统一 `frame_text(site) -> Option<String>`：序列化失败**不发这一帧** + 留痕，
而不是发一个空帧让前端把"这一帧没有内容"当成业务事实。单测 **+3**。

### 7.2 操作日志脱敏

`middleware/oper_log.rs`：`audit_value_json(site, &Value)` 单一出口；
`REDACTED_PARAM` / `REDACTED_BODY` / `REDACTED_NESTED` 三哨兵；
`to_masked_text` 签名不含原文 ⇒ 脱敏失败结构上写不出明文。单测 **+1**。

### 7.3 panic 归因

`handler/no_panic_guard.rs` 三档：有绑定必须 Debug 内插；无绑定但点名形态必须消息非空；
`_` 与裸调用不可归因。`UNIT_CONST_PATTERNS=["None","true","false"]`。
这条把 b88 §1 的"结构上到不了的 panic 必须点名"扩到**消息可归因**。

### 7.4 迁移错误

`migration/src/lib.rs` / `main.rs`：savepoint 的 `ROLLBACK` / `RELEASE` 失败写
`[migration][warn]` 到 stderr 但**原错误照常上抛**；`newest_applied` 空列表给
`<已应用列表为空>`、读失败给 `<读取已应用列表失败: {e}>`；`let _ = DELETE` 改 `?`。
`cargo test -p migration` 仍 **15**。

### 7.5 静默折叠扫描器

`common/fold_scan.rs` 新增三条腿：`sync_shape_hits_before_receiver`（方向）、
`trailing_fold_after_receiver`（相邻）、`once_lock_write_outcome_is_never_discarded`
（`let _ = <槽位>.set(..)` 零豁免），另加 migration crate 面
（`FOLD_NEEDLES` 8 / `SILENT_FOLD_NEEDLES` 4 / `ASYNC_DISCARD_FORMS`）。单测 **+4**。

## 8 前端项1：流程图设计器「原图读不出来」（`GraphFacts`）

### 8.1 立案

`getFlowDefinition` 拿到 `graphJson` 后 `JSON.parse` 失败，此前走 catch 把画布清空
并**照常可保存**：用户点保存，原流程被一个空图覆盖，不可逆。更坏的是屏幕看起来像
"这个流程没有节点"，而不是"原图读不出来"。

### 8.2 落法

- `views/flow/definition/flowGraph.ts`：`GraphFacts { graph, dirty }`；
  `parseGraphJson` 三态——`null`/空串 ⇒ 空图（`dirty:false`，合法空流程）；
  非法 JSON / 非对象 / `nodes`/`edges` 非数组 ⇒ `dirty:true`。
- `views/flow/designer/index.vue`：
  - `graphDirty` ⇒ 画布清空 + `[data-test="flow-graph-unreadable"]` 单独一档可见原因；
  - 保存按钮 `:disabled="graphDirty && !graphOverwriteConfirmed"`；
  - `handleSave` **首行**守卫（按钮是 UI 约定，函数是安全边界）；
  - 勾选确认 ⇒ `onGraphOverwrite` **真的铺标准骨架**（`defaultSkeleton()` 与新建共用一份实现）
    并显示 `[data-test="flow-graph-rebuilt"]` 说明内容从哪来；
  - `openEdit` 置脏、`openDiff` 脏侧点名 flowId（`[data-test="flow-diff-unreadable"]`）。

### 8.3 判据

- `views/flow/designer/graphDirtySave.test.ts`（新，351 行，**8 例**）：非法图可读原因 /
  保存禁用 / 确认后骨架铺入且说明可见 / 合法空图不误报 / diff 脏侧点名 / 打开编辑置脏。
- **一次性浏览器探针**（本轮新增，脚本 `D:/tmp/b157_flowgraph_probe.cjs`，日志
  `D:/tmp/b157_probeA.log`、`D:/tmp/b157_probeB.log`）：
  - **Phase A（库被改成非法 JSON）**：`unreadableVisible=true` / `saveDisabledBefore=true` /
    点 `.el-checkbox__inner` 后 `rebuiltVisible=true` / `saveDisabledAfter=false` /
    骨架节点 `start,a1,end` 已在画布；**`writeAttempts=[]`**（只发 `GET list` 与 `GET /1`，
    绝不点保存）。
  - **Phase B（还原后对照组）**：`unreadableVisible=false` / `saveDisabledBefore=false` /
    画布带出原图 `start,a1,a2,end` / `writeAttempts=[]`。
  - 探针自己的"我没动手脚"腿：库 `graph_json` 的 md5 备份 `999ebb757951eb9d7b1be591781876ef`，
    还原后逐字符相等；两条 Phase 都没有任何非 GET 请求。
  - 两条 Phase 的 console 各出现 2 条 `chrome-extension://…/rbicon.woff2` 的 CSP 报错，
    是 headless 环境注入了本机扩展的字体，**不是产品错误**（两 Phase 同形、项目 CSP 未变）。

## 9 前端项2：审计差异 / 看板配置 / 用户字段权限三态

### 9.1 审计差异（`views/monitor/operlog/diff.ts` + `detail.vue`）

`OperDiffOutcome = 'authoritative' | 'absent' | 'unreadable'` + `parseOperDiff`；
渲染分流 `DiffViewKind = 'diffs' | 'confirmed-empty' | 'heuristic-empty' | 'unreadable'`
由 `resolveDiffView()` **唯一**决定。此前 `[]` 同时表示"服务端确认无变化"与"diff 坏了"，
而且 `if (form.operDiff) return []` 把启发式回退也一起拦掉。
`diff.test.ts` 有改动，新增逐支断言。

### 9.2 看板配置（`views/tool/reportBoard/index.vue`）

`configUnreadable = computed(() => config === null || parseConfig(config) === null)`：
库里那一列不是本服务写得出的配置 ⇒ 失败态只给重试/删除出口；保存按钮 `:disabled`；
`saveBoard` 首行守卫；`{cards:[]}` 才是真空看板。`reportBoardSnapshot.test.ts` +5 例
（旧图保留 + 徽标时刻 / 从未成功失败占位 / 换看板清快照 / 换范围清快照 / 后发先回）。

### 9.3 用户字段权限（`views/system/user/index.vue`）

`fieldHidden` / `fieldHiddenReady` / `fieldHiddenFailed` 三态：
只在**读成功**时写入 `fieldHidden`（且 `data` 必须是数组，200 + 非数组也算没读到）；
未就绪不画表；失败给可见原因 + `retryFieldHidden()`。
`loadBeforeWrite.guard.test.ts` 的接线反查覆盖这三页。

## 10 前端项3：WebHook 订阅事件与服务端同尺（`utils/webhookSubscription`）

### 10.1 立案

`subscribed_events` 的空数组在页面上等于「订阅全部」（后端归一为 `NULL`）。
读失败折成 `[]` 后，一次"只想改回调 URL"的保存会把"后端 fail-closed 一条都不派发"
静默扩成"所有目录事件都往这个地址推"——**折叠的不是显示，是投递范围**。

### 10.2 落法

`SubscribedEventsFacts { values, dirty }`：`null` / 空串 / 全空白 ⇒ `{[], false}`（订阅全部）；
合法字符串数组 ⇒ 去空白保序；非数组 / 非字符串元素 / `[""]` / `["  "]` ⇒ `dirty:true`。
`dirtyFacts()` 每次返回**新数组**（常量会把同一数组引用交给下拉框模型，一次就地 `push`/`sort`
就永久污染下一条记录）。保存时 `dirty` 必须走显式确认或禁止提交，不得把脏值写回。

### 10.3 判据

`webhookSubscription.test.ts`（新，134 行）+ `webhookSubscription.guard.test.ts`（新，365 行）：
三态解析、去空白保序、非字符串元素、`[""]` 判脏、`dirtyFacts` 引用独立、接线反查。

## 11 前端项4：远程下拉与占闸时序

- `views/system/message/template/index.vue`：渠道下拉改真实 `channel_code`（`remote` + `filterable` +
  命中上限可见提示 + 失败可见 + 重试）；新增 `smsTemplateCode` 字段；
  `useRemoteOptions` 四义务（在途闸 / 后发先回 / 失败可见 / 截断可见）。
- `useRowActionGuard` 接线扩到 **39 个视图**（同步占闸必须排在第一个 `await` 之前——
  `await confirm()` 之后才置位等于没占，两次点击都能通过校验）。
- `utils/confirmActionGate.guard.test.ts` 采集面扩到点号两侧允许空白，自打 **67 处**（下限 20）；
  `loadBeforeWrite.guard.test.ts` 覆盖授权树 / 通知偏好 / 个人资料三页的读后才可写。

## 12 本轮的自曝

1. **探针首版点不动复选框**：`locator.check()` 撞 EP 的 `input.el-checkbox__original`
   （尺寸为 0、不可见）⇒ 30s 超时。产品侧无缺陷，定位器按 HTML 直觉写错了；
   改点真实热区 `.el-checkbox__inner` 后一次通过。与 F52 的 el-select 热区是同一族
   （⑭/⑯(c)：定位器要按组件实现写，不按 DOM 直觉写）。
2. **探针 console 里的 chrome-extension CSP 字体报错是环境噪声**：两条 Phase 各 2 条、
   均为本机扩展注入，不是产品错误；没有把它登记成豁免（一次性探针不建常驻白名单）。
3. **actgate 首跑 `FAIL(4294967295)` / 218.8s 静默中断**：`action-inventory.mjs` 全文件
   38 处 `process.exit` 全为 0/1/2、日志无「❌ 扫描失败」⇒ 外部终止；重跑 **306.6s 全绿**
   且逐页明细与基线完全一致。按 ㉟/㊱ 记环境性中断，不判产品回归、不改基线。
4. **前端 vitest 第一把断面作废**：`b157_vitest_full.log` 19:13:45 结束，而最后一处
   `src/` 改动在 19:14:16 ⇒ 不是最终字节。权威改取 19:29:26 起跑的 `b157_gates_fe1.log`
   （272/2676），并确认 19:31:10 之后无 `src/` 改动。**"跑过了"不等于"跑在最终字节上"**（㊲）。
5. **TESTING 的条数又漂了一次**：文档写 `门禁电池现 105 把`，工具 `--count` 已是 107
   （b157 净 +4 是**两对**：metrics 与 prettier；文档只算了一对）。
   `docnum` 当场判红并点名字段——处置是改数并让锁继续管，不是放宽（72(a)）。

## 13 权威读数

### 13.1 后端（最终字节，`D:/tmp/b157_gates.log` 的 18:13 电池段）

- `cargo test -j 4 --lib`：**2334 passed / 0 failed / 1 ignored**（223.69s，同串含编译 285.4s）；
  相对 b156 的 2289 **+45 / 消失 0**，由 `python scripts/libtest_diff.py` 按用例名集合给：
  `config_policy` 12 + `json_text` 5 + `fold_scan` 4 + `sys_msg_service` 4 + `audit_snapshot` 3 +
  `response_cache` 3 + `crypto` 3 + `api_contract_guard` 2 + `integration_tests::sys_msg` 2 +
  `auth_service` 2 + `sys_menu_service` 2 + `store_outcome` 1 + `sys_oper_log_handler` 1 +
  `sys_web_hook_service` 1 = **45**。
- `fmt` / `clippy -j 4 --all-targets -- -D warnings` / `docgate` / `migtest`（15）逐条 EXIT=0。
- 该电池在后端最终字节上跑（此后 `src/`、`migration/` 无改动），前端 19:14 的最后一处
  由 19:29 的 `b157_gates_fe1.log` 覆盖。

### 13.2 前端（最终字节）

- `vitest`：**272 文件 / 2676 例**（`D:/tmp/b157_gates_fe1.log`，`Test Files 272 passed (272)` /
  `Tests 2676 passed (2676)`，50.0s）。相对 b156 的 269/2629 = **+3 文件 / +47 例**：
  三枚新文件单跑 **38 例**（`webhookSubscription.test.ts` + `webhookSubscription.guard.test.ts` +
  `graphDirtySave.test.ts`，`D:/tmp/b157_vitest_new3.log`），余 **+9 例**加在五枚改动的既有测试文件内。
- `vuetsc`：**522 条 / 112 个文件**，活性探针 2/2 命中，按码
  `TS2322=307 TS2345=156 TS2339=14 TS18047=12 TS18048=10 TS2353=6`；与 b156 断面持平。
- `eslint` / `prettier` / `prettiersynth` / `perf-budget` 10/10：EXIT=0
  （首屏 438.6/480KB gzip、CSS 35.2/40、两枚哨兵各 0）。

### 13.3 浏览器面（全部同读入口 `index-IrkQPMJ8.js` / 163,287 字节）

- `main`：受影响功能 **110 + 133 = 12/12 通过 / 0 失败 / 0 SKIP**（`D:/tmp/b157_main_flow_final2.log`）。
- `deep`：定点 **M73 = 12 + M85 = 15 = 27✅ / ❌0 / 0 SKIP** / `✅ 全部模块通过` / 89.4s
  （`D:/tmp/b157_deep_flow_final.log`）。
- `a11y`：`/tool/gen` 与 `/system/flow/todo` 各 **10/10**（`D:/tmp/b157_a11y_toolgen.log`、
  `D:/tmp/b157_a11y_systemflowtodo.log`）。
- `actgate`：**58 页 / 413 动作 / 覆盖 413（100.0%）/ 点击证据 351（85.0%）/ backlog 40→40 /
  stateLocked 22→22 / 行内 59/59 / 58:58 页落定 / 最慢 `/tool/swagger` 4054ms /
  通道=请求静默 58、时间兜底 0 / 数据事件 1082、下溢 0 / `✅ 逐页明细与基线完全一致`**（306.6s，
  `D:/tmp/b157_actgate_r2.log`）。
- 一次 browser 探针（§8.3）Phase A 与 B 全绿。

### 13.4 电池断面

`D:/tmp/b157_gates_outer.log`（18:13 起跑，107 把，1009s）：
**PASS 103 / FAIL 2 / UNRUN 2**。

- FAIL `tenant`：本批新函数 `terminate_unrecoverable_row` 是 R2 候选；按 §5.3 逐条定性后登记，
  复跑 `--full --gate` **PASS（565 文件 / 候选 8 / R6=1、R8=7 / 差集 0）**。
- FAIL `docnum`：`gates.countTesting（TESTING）: 文档=105 / 工具(--count)=107`；按 §12.5 修 TESTING。
- UNRUN `backendlog` / `operlog`：电池不带窗口是设计（路径与窗口是"这一批的事实"）；
  本轮为增量轮，判定窗口与最近一次 deep **全量**轮自证窗口不相交 ⇒ 即便补窗口也照旧 UNRUN(㊱)，
  如实记 UNRUN，不写成"等价 107/0/0"。

## 14 按实登记

- **N-157-A**：流程图设计器 `graph-unreadable` 目前只有一次性浏览器探针，没有常驻判据
  （`/system/flowDefinition` 不在 `route-list.mjs`，main 也未新增功能号）。要常驻，需先把该路由
  补进共享清单并新增一条功能面；本轮按"一次性取证 + 单测 8 例"记，不假装有常驻浏览器腿。
- **N-157-B**：`to_masked_text` 的签名不含原文 ⇒ 脱敏失败只能给哨兵，日志里无法复现原文。
  这是刻意的安全方向（fail-open 结构上写不出），不是缺功能。
- **N-157-C**：`migration` crate 无 tracing 依赖，savepoint 失败只能写 stderr 的
  `[migration][warn]`；门禁按该前缀文本对账。
- **N-157-D**：`confirmActionGate.guard` 的采集面只认同步占位形态；新增页面若用别的写法
  需重新评估采集面（守卫当前自打 67 处，下限 20）。
- **N-157-E**：`config_policy` 的首告按 `(键, 结局, held)` 去重——`held` 变化会再告一次，
  这是"沿用旧值"本身是状态变化的刻意选择，不是重复告警。

## 15 悬挂提交审计

- 收口前只读审计（`D:/tmp/b157_dang_pre.log`）：根仓 **0**、`stepby-axum` **0**、
  `stepby-vue` **1** 枚（`b4cf85f`，`archive: 7d27dcb b119 lint-staged backup`，已在归档引用内）；
  归档引用 `refs/archive/lint-staged-backups` 覆盖 `archived` 段登记的 **94** 枚（逐枚 `rev-list` 核对）
  ⇒ **无新增不可达提交**。
- 三仓提交时若 lint-staged 产生新备份，按 b87 的树哈希优先/分层回查兜底逐枚定性，
  用 `git commit-tree` 并入归档引用并更新基线 `archived` / `dispositions`（先比后写），
  提交后复跑 **0 枚新增**。绝不 `git gc --prune`（不可逆，b86 N-5）。
- **收口实测**：前端提交 `4e53ff0` 时 lint-staged 留下备份 `70bd35a`（两父形状：第一父＝提交前 HEAD
  `0db001c`）；树级定性——`^{tree}` = `e06bb150…`，与提交后 `HEAD^{tree}` **逐字符相同**，
  `git diff --name-only 70bd35a HEAD` 为 **0 文件** ⇒ 结构上不可能携带任何未提交内容
  （比 b86 §12 那四把尺便宜，因为比的是树不是行）。`git commit-tree HEAD^{tree} -p 89abe26 -p 70bd35a`
  生成新归档 tip `4456ef6`，`refs/archive/lint-staged-backups` 前移，`archived` **94 → 95 枚**、
  `dispositions` **95 → 96 条**（`--update-baseline` 先打「ℹ 归档事实待登记：stepby-vue 1 枚 ⇒
  本轮由 archived 段的自动并集写入」再落盘），复跑三仓 **0 枚新增**、`✅ 无新增不可达提交`。
  后端提交 `d44a67b` 与根仓提交都没有钩子（`.git/hooks` 无 sample 以外的文件）⇒ 不产生备份。

## 16 文档面权威轮

- 文档/静态族 **34 把整跑 = PASS 34 / FAIL 0 / UNRUN 0（94s）**（`D:/tmp/b157_doc_family1.log`，
  外层汇总 `D:/tmp/b157_doc_family1_outer.log`，带 `--log=` 指名日志，前台阻塞跑完）。
  逐把 `EXIT=0` 的标记 34 枚，与汇总三数一一对上（⑧）。
- 关键读数：
  - `mdtable`：`✅ 全部表格列数一致，无单元格内字面竖线`（`AGENTS.md` 新条目 82 与六行门禁行、
    台账表格都在判据之后写入）。
  - `docdelta` / `docdeltasynth`：EXIT=0 —— 本轮相对 HEAD 有 `.md` 差异，判据有对象可判
    （提交之后那一把才会返回 2/UNRUN，这是设计，见 80(b)）。
  - `docnum`：`✅ 文档现行基线一致（JSON 22 项 + 派生 1 组（覆盖 2 个文档行））`
    —— 三处同源（`AGENTS.md` / `TESTING.md` / `current-baselines.json`）。
  - `prettier`：采集面自证 `844` 个文件 / 不合规 **42** 个（rc=1 与集合数互证），
    `✅ 42 个不合规文件，未超过基线 46（成员无新增）`；`prettiersynth` 26 条双向 SYNTH_OK。
    该轮之后前端提交让 4 枚新测试文件转为 git 跟踪，下一轮同一自证读 **848** ——
    两轮不合规都是 **42**，增量 4 个文件贡献 0 个不合规（基线成员仍无新增）。
  - `tsexport`：45.1s EXIT=0 —— 后端本轮改动的结构体没有破坏前端类型契约导出。
  - `recover` / `ncite` / `assertscan` / `flagdisc` / `pcdisc` / `eolcheck` / `dangaudit` /
    `linkaudit` / `viewreach` / `plan`：全部 EXIT=0。
  - 两个新增对的在册形态（㉓）：本族覆盖 `metricsdoc`（本体）与 `prettiersynth` / `prettier`；
    `metricsynth`（自检）由门禁电池覆盖 —— 两对四条**都成对在册**，没有把本体替换成自检。
- ⚠ 这一节本身又是一次 `.md` 写入，故它**不作数**：按"改文档与跑门禁不得并发"，
  最终权威文档面读数取本节落盘之后重跑的那一轮（同 34 把，逐把记录见下表）。

### 16.1 权威轮（§16 与 §15 收口补记都落盘之后，`D:/tmp/b157_doc_family7.log`）

- 逐把 `EXIT=0`，**34 枚 `--- <name> EXIT=0` 标记**与汇总行 `PASS 34 / FAIL 0 / UNRUN 0` 一一对上（⑧）：
  mdtable / headingsynth / heading / entrygluesynth / entryglue / dupsynth / dupdoc /
  mdsurfsynth / mdsurfface / docdeltasynth / docdelta / metricsdoc / prettiersynth / prettier /
  docnumsynth / docnum / recoversynth / recover / assertscan / flagdisc / ncitesynth / ncite /
  pcdsynth / pcdisc / eolsynth / eolcheck / dangsynth / dangaudit / plansynth / plan /
  viewreach / viewsynth / tsexport / linkaudit（= **34 把**）。
- 关键读数（与 §16 前一断面同源）：`mdtable` 全部表格列数一致且无单元格内字面竖线；
  `docnum` JSON 22 项 + 派生 1 组；`prettier` 采集面 **848** 文件（4 枚新测试文件已随前端提交
  转为 git 跟踪）、不合规 **42** ≤ 基线 46 且成员无新增；`docdelta` / `docdeltasynth` EXIT=0
  （`<section>` 落盘后的字节上仍有差异可判）；`tsexport` PASS。
- 覆盖范围：§16 正文与 §15 的收口实测补记（前端提交后归档 `70bd35a`、archived 94 → 95）
  都在这一轮的字节里；`dangaudit` 本轮同时复证"归档 95 枚被引用逐枚覆盖、三仓新增 0"。
- ⚠ 这一轮才是文档面在**最终字节**上的权威读数：若上两条与
  `D:/tmp/b157_doc_family7.log` 的汇总行或正文不符，**以日志为准并回改本节**（72(a)：
  写下来的数必须由本轮测量给，不由上一轮断面推）。
