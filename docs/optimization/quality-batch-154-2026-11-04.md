# 批次一百五十四（b154）· 增量轮 · 2026-11-04

> **档位：增量轮。** 本批的主线是 b151 把 keep-alive 的组件身份接通之后**新长出来的那一面**：
> 缓存页离开时组件不卸载，于是"只在 unmount 清理"的资源、"只在 mount 注册"的订阅、
> "只看 `document.hidden`"的轮询，全部第一次获得了真实的失效路径。
> 同时收掉后端一条同族线（裸 SQL 单元格把"读不出来"折成默认值）。
> 只跑「产生变化的判据 + 影响面 + 收口必跑的静态与数据面」；全量轮排在 b160。
> 不跑的部分在 §6.2 逐条写出**为什么不受本批影响**，而不是"上次是绿的"。

## 0 本轮的立项问法

b151 那次修复本身是对的（`cachedViews` 从路由名换成组件身份），但它把一个**此前不存在的状态**
引入了生产：`deactivated`。此前的代码里所有清理都写在 `onBeforeUnmount` / `onUnmounted` 上，
而"页面被离开"与"组件被销毁"在 keep-alive 失效的那两年里恰好是同一件事——所以那些写法从没暴露过。
接通之后，这两件事分岔，凡是**只挂在其中一条通道上**的状态都有缺陷，方向还相反：

| 面 | 只挂 unmount 的后果 | 只挂"回来时重新取"的后果 |
|---|---|---|
| 周期取数（轮询） | 人已不在这一页，仍在按间隔打后端 | 可见/激活后的第一拍要等到下一个整周期 |
| 推送订阅（WS 帧） | 帧到达时立刻重取一份没有观众的数据 | 红点漏补一次＝"有待办却看不见"，不能当轮询省掉 |
| 未保存离开保护 | 关页签后不再拦（正确） | 缓存页失活后不拦刷新（**错误**：草稿在内存里活着） |
| Blob 预览 URL | 连续预览累积 Blob，标签页不关就一直占内存 | —— |

四条都要判，但**不能统一成一种**（前言 62(b) 的同一条纪律：同一件事在两个入口方向相反）。
后端那一族是同一句话的 SQL 侧断面：`try_get::<T>(..).ok()` / `unwrap_or_default()` 把
"这一格解不出来"折成 `None` / `0` / `""`，而这三者在界面与日志上和"这一格本来就是空"**逐字节同形**。

## 1 后端：裸 SQL 单元格的三态解码收进单一通道

### 1.1 立案：三方言各写一遍，其中 SQLite 那一遍整片空白

`src/ai/service.rs` 的 NL2SQL 执行与 AI 历史视图此前为 MySQL / PG / SQLite **各写一遍**
sqlx 裸通路，取值一律 `try_get::<serde_json::Value>(..).unwrap_or(Value::Null)`。
盘上实测：**SQLite 的 TEXT 与 INTEGER 列根本解不出 `serde_json::Value`**
（sqlx 分别报 `expected value` 与 `mismatched types`），于是"AI 问数"的结果表格整片空白，
而界面与日志都说不出为什么——`unwrap_or(Null)` 正是把故障写成"这格是 null"的那一手。
AI 历史的两处视图（本人 / 管理）同理各写一遍 `try_get::<i64>("", "id").unwrap_or(0)`：
b97 立的那条案（列名取 camelCase ⇒ 恒 0）用的尺是**列名**，而这一族真正的洞是 `unwrap_or`——
列名取对了，照样把故障洗成合法值。

落法：三方言统一走 sea-orm 的 `query_all_raw` 一条通路，每一格经
[raw_cell.rs](../stepby-axum/src/common/raw_cell.rs) 的 `cell_json` 解码；
历史行抽成 `history_item(row, with_owner)` **一处实现两处消费**；
schema 探测的列名/列型改 `required_str` 上抛——折成空串会得到 `- orders(,)` 这种**看着合法**的
残缺 schema，模型据此生成的 SQL 只会莫名其妙失败，而运维看不出"schema 探测坏了"。

### 1.2 三态，以及"这个缺省值会不会成为不可逆动作的输入"

`raw_cell` 的读数只有三种结局：**命中值**、**确实是 NULL**、**解不出来**。
前两者可以共用一个值，第三者永远不能折进前两者。API 因此分两族（[raw_cell.rs:1](../stepby-axum/src/common/raw_cell.rs)）：

- `required_str` / `required_i64`：解不出来 ⇒ `Err` 上抛。用在**启动期一次性迁移**与
  派生写（锚点 / 授权 / 计数）的读侧——"读不出来"在这里如果继续往下走，写出去的就是不可逆的错账。
- `cell_i64` / `cell_text` / `cell_json`：解不出来 ⇒ 返回默认值**但留痕并计数**。用在纯展示聚合
  （日志成功/失败计数、前端错误计数、审计用户名）。这一族允许降级的理由必须能说出口：
  它产出的数字只影响屏幕上的一行，不影响任何一次写入。

分界不是风格，是**这一格的缺省值会不会成为不可逆动作的输入**。
`initialize/tenant.rs` 与 `initialize/{mod,menu,oauth_sso,schema}.rs` 的每一处 `try_get` 因此全部改上抛
（AGENTS 铁律「多租户」的第一条：一次性迁移里读失败必须中止整轮，幂等判据会永久阻止重试）。

### 1.3 观测面：结局计数与每列首告都进 `/metrics`

`cell_*` 一族的降级不是免费的：`CellOutcome::{Hit, Null, Unreadable}` 三档各一个计数槽
（`stepby_raw_cell_outcomes_total{outcome}`），外加"每列只首告一次"的 WARN 与
`stepby_raw_cell_warned_columns` 仪表。三条形状约束各自有理由：

- **三档各有独立的数**（前言 71(b)）：把 `Unreadable` 与 `Null` 并成一档，就等于把"解码器坏了"
  藏进"数据本来就是空"，而这两种情况需要的动作完全相反。
- **`static` 而非 `const`**（前言 71(c)）：`const [AtomicU64; N]` 每次取值重新实例化，
  `fetch_add` 落在临时副本上 ⇒ 指标恒 0 而看起来"有观测"。
- **`CellOutcome::ALL` 的每个变体必须有生产消费点**（前言 71(d)）：`render_prometheus()` 由 `ALL` 派生，
  `metrics_endpoint_mounts_the_raw_cell_family` 反过来在 `handler/health.rs` 的函数体里找
  `raw_cell::render_prometheus()` 的调用点——"有计数、`/metrics` 里看不见"与"渲染了不判"是同一族的两个断面。

### 1.4 接线锁：`raw_sql_decoding_must_not_fold_errors`

[api_contract_guard.rs:2120](../stepby-axum/src/handler/api_contract_guard.rs#L2120) 新增一把四腿锁，
采集面由"引用 `sea_orm::QueryResult` 的生产文件"派生（不是手抄清单），四条方向各自独立：

1. 裸 `try_get(...).ok()` / `unwrap_or*()` 折错误 ⇒ **点名到行**；
2. 已迁移站点必须**确实**经 `raw_cell::`（防止整段删除后照常绿）；
3. 消费者视图与登记表**双向对账**：`TRY_GET_FOLD_DEBTS` 当前是**空表**
   （[api_contract_guard.rs:2117](../stepby-axum/src/handler/api_contract_guard.rs#L2117)），
   确需保留的降级必须带自足理由逐条登记，登记数与实际测量数不符即红；
4. 解析器活体正控：夹具用**真会误伤的形状**（`pub fn f(row: &QueryResult) -> i64 { 尾表达式 }`）
   喂进去，断"函数体末表达式没有分号"这一支确实被读到——这一支此前只写在注释里。

### 1.5 `fold_scan` 的输入与语句边界

折叠扫描器 `common/fold_scan.rs` 这两处改动都是"判据自己坏"的形状：

- 输入改读 `prod_scan::masked_body_source()`（掩码后文本），否则**字符串字面量里的**
  `try_get` 形状会被当成缺陷点名（前言 ㉓：刀口只能落在代码上）；
- 语句边界从"只按 `;` 切"扩成 `[';', '{', '}']`：`pub fn f(..) -> i64 { 尾表达式 }` 的体末**没有分号**，
  只按 `;` 切时这条"语句"会一路吞到函数外的五十行，把中间合法的 `?`/`match` 全算成折叠。

## 2 前端：keep-alive 之后的四条失活通道

### 2.1 轮询补第四轴

`useVisiblePolling` 原本三轴（`active` / `!document.hidden` / 间隔有效），b154 加第四轴 `inTree`，
并把裁决收成**一个函数**（[useVisiblePolling.ts:74](../src/composables/useVisiblePolling.ts#L74)）：

```ts
function shouldPoll(): boolean {
  return active && inTree && !document.hidden && intervalMs() > 0
}
```

排期、可见恢复、失活恢复三条路径都问它。"隐藏检查写在两处、失活检查只写在一处"正是本批要消除的形状
（前言 ㉘）。两条语义各挡一种退化：**首次激活不补采**（否则每次进入页面都多发一次请求，
`request-storm` 的密度键会漂），**失活后重新激活必须补一拍**（否则回到页面要等一个整周期）。
`onDeactivated` 里除置位外还撤掉已排的那一发——定时器在失活期间到点会照样打一次请求。

### 2.2 未保存离开保护：本批的**负结论**

`useUnsavedChangesGuard` 的注释写着"监听随组件卸载移除（否则离开设计器后每次刷新都还会弹）"。
把摘监听"顺手"做到 `onDeactivated` 上看起来更严谨，实际是新缺陷：设计器菜单在运行库里
`is_cache='0'`＝**缓存**（取证：`sys_menu` 菜单 4140 `flow/designer/index` 与 `/system/report/*` 设计器同为 0），
缓存的语义就是"草稿还在内存里"，此时刷新**确实**会丢东西 ⇒ 这一枪该打。
因此本项**不改产品行为**，交付的是两条 KeepAlive 用例把语义签住
（[useUnsavedChangesGuard.test.ts](../src/composables/useUnsavedChangesGuard.test.ts)：
切走后仍拦刷新、来回两次进出 leave guard 不得重复注册、回缓存页脏状态仍在、真卸载后两条通道都不再拦），
宿主必须是真 `<KeepAlive>` + 真 router（㉓：手工调 `instance.deactivated` 造不出缓存/复用路径）。
注释按事实改写，`beforeunload` 与卸载通道一字未动。

### 2.3 推送订阅的失活记账：`useActivatedEvents`

流程页两处 `wsService.on(...)` 在缓存页上离开后仍活着，帧到达即触发重取——"只有消耗、没有观众"。
但推送不能像轮询那样省掉：红点漏补一次就是"有待办却看不见"。包装层语义因此是
**失活记账、回来各补一轮**（[useActivatedEvents.ts:68](../src/composables/useActivatedEvents.ts#L68)）：

- `guard(key, run)` 返回给总线的函数在失活时只把 `key` 记进 `pending`，激活时**先取快照再逐键补**
  （补的那一轮里可能又走到 guard，直接迭代 `pending` 会让同一键在一次激活里被消费两次）；
- `fire` 必须写成 `void (async () => run())()`：`Promise.resolve(run())` 里 `run()` 在 Promise **之外**
  被调用，**同步抛错不会变成拒绝**，会直接把异常交回 WS 派发循环——那正是文件头承诺要防的一族；
- 同一实例内重复键 ⇒ 构造时响亮失败（两个处理器共用一键时，补采只会回放最后一个）。

配套的常驻守卫 [activatedEvents.guard.test.ts](../src/composables/activatedEvents.guard.test.ts) 按
**站点归属**而不是按名字判：面由事实派生（生产码里每一枚 `wsService.on(`），合规 ⇔ 交给总线的那只函数
来自 `useActivatedEvents()` 解构出来的守卫生成器，**别名也算**（本仓真实写法是 `guard: guardPush`）。
本轮自打读数：**扫 428 个文件｜站点 10 处｜经守卫生成器 2 处｜豁免 8 处**；
八条豁免逐条带自足理由且**必须仍命中**（未命中 ⇒ 撤销），布局本体 / 常驻浮层 / 无生命周期的 store
三类结构上不会 deactivated 的宿主是全部豁免的依据。

### 2.4 文件页 PDF 预览的 `objectURL` 回收

`URL.createObjectURL(res)` 造的 URL 在**换预览**时没有 `revokeObjectURL`——只有组件卸载才回收，
而缓存页不卸载 ⇒ 连续预览 N 个文件就同时持有 N 份 Blob。改法是把回收挂在"造新 URL 之前"
（[file/index.vue:397](../src/views/system/file/index.vue#L397)），并在**卸载**时也回收一次；
页面级用例把两个通道各自钉住（连续预览峰值必须是 1 份而不是 N 份、关掉预览必须归零）。

### 2.5 F161：缓存页失活轮询的浏览器判据

主套件新增功能 161（注册表 160 → **161**），判的是"离开这一页之后真的不再打请求，
回到这一页立刻补一拍"，且**必须是运行时事实**：

- 计数基线一律取在**动作之前**（两条假红的成因都是"基线取在被测事件之后"，见 §5.5）；
- "没有整页刷新"由链首注入的 `window.__b154SpaAlive` 回读作证，不靠"我们没调 reload"推断；
- 页面复用由 `spaMarkedInstanceReused` 读数证明测的是**同一个组件实例**（不是新挂载的第二个）；
- 等待一律走 `waitGrowthFrom(base, atLeast, budgetMs, startedAt)` 轮询到事实，不固定 sleep。

## 3 判据自身的收口：`page-state.mjs` 收成一份实现

### 3.1 错误页探针有两份内联拷贝，且都把"读不出来"折成"不是 404"

`deep-e2e.mjs::safeGoto` 里是一份**内联复刻**（文案正则多一条裸 `404` 支、多一层
`.wscn-http404-container` 兜底可见性），主套件那份在 `page-state.mjs`。两份都把
`innerText().catch(() => '')` 拿到的空串走成 `return true` ⇒ 调用方记 ✅。
`safeGoto` 是几乎每个模块的**第一道可达性判据**，它假绿一次，后面整条链的结论失去地基。
现在两边共用 `probeErrorPage(page)`（[page-state.mjs:444](../tests/e2e/page-state.mjs#L444)），
结局是**三态**：`error` / `clean` / **`unknown`**；调用方拿到 `unknown` 必须抛，
且文案点名是哪一路读数坏了——"证不了"不得读成"没有 404"。

### 3.2 a11y 的 1200ms 换成挂载落定尺

`a11y-full.mjs` 每条路由固定 `waitForTimeout(1200)`：58 条路由每轮空等约 70 秒，
而"等了 1.2 秒"既不证明页面到终态（动态表格可能还没渲染 ⇒ axe **漏判该页控件**），
也不保证不多等。改 `waitRenderSettled(page)`（[page-state.mjs:230](../tests/e2e/page-state.mjs#L230)），
登录后的那一等同样换成它。**这不是提速问题而是判据问题**（前言 ㉞）：秒表不能当终态证据。

### 3.3 SPA 切页与实例复用读数

`spaNavigateTo`（同文档导航 + 落定由事实判）与"组件实例是否复用"的探针读数收进同一模块，
`page-state-selftest.mjs` 从 b153 的断面涨到本轮实测 **190 条双向**
（新增组：挂载落定尺 43 条、SPA 切页 8 条、实例复用读数 9 条、错误页分类 10 条、错误页探针 13 条、
两消费点函数体接线 + 两套件内联复刻的反查与正控），条数一律由脚本自打、文档不抄。

## 4 类型面与 i18n 的零头

- **`parseTime` 从 `main.ts` 搬进 `utils/templateGlobals.ts`**（19 行）：`vue/no-undef-properties`
  只认**注册过**的模板全局，而注册表达式写在 `main.ts` 里、组件级单测拿不到它，于是凡是断言
  `{{ parseTime(...) }}` 渲染结果的用例都必须在测试里**重写一份时区口径**（㉘ 的第二形态：
  不是判据写两遍，是**被测实现**写两遍）。抽出单一实现后 `main.ts` 与 `src/test/setup.ts`
  装的是**同一份**（`config.global.mocks.parseTime = templateParseTime`）。
- **`src/types/api/monitor/operlog.ts`**：`businessType` 由 `number` 纠正为 `string`
  （后端 DTO 线上名是枚举字符串），并把详情视图的可选性按后端产出写明；
  `job/detail.vue` 与 `operlog/detail.vue` 的状态判定因此不再靠 `as any` 绕过，
  各配一条页面级用例（`jobDetailStatus.test.ts` / `detailStatus.test.ts`）钉住"状态列显示的是这次的值"。
- **`DataScopeDialog.vue`**：`form.dataScope == 2` → `=== '2'`。`dataScope` 全程是字符串
  （字典值），`== 2` 靠隐式转换恰好成立；写成严格比较后这一支的成立条件第一次是可读的。
- **`HeaderNotice/DetailView.vue`**：`status === '0' || status === 0` 收成 `=== '0'`（同上，双形态兼容
  掩盖的是类型声明错，不是后端真会给两种）。
- **i18n 死键清理**：`monitor.ts`（zh/en）各删 3 条无引用键（`defaultPolicy` / `startTime` / `endTime`），
  由 `i18n-keys` 的集合对等锁覆盖，不需要额外判据。

## 5 本批自曝：坏的都是判据与工具自己

### 5.1 生成器与格式化器打架（㉗ 那条纪律的 JS 断面）

`scripts/check-vuetsc.mjs` 每轮用 `JSON.stringify(payload, null, 2)` 写 `tests/typecheck-baseline.json`，
而提交时 lint-staged 对 staged `.json` 跑 `prettier --write`——prettier 会把放得进 `printWidth` 的数组
**折成一行**。于是"提交后的字节"与"下一次再生成的字节"**永远不等**：`prettier --check` 每轮红在
生成物自己身上，而红出来的那一行既不是产品缺陷也不是判据缺陷，把人支使去"再格式化一次"＝按下一次再生成。
方向取**生成器走同一条格式化通道**（`serializeBaseline` 内部调 `prettier.format`，选项由
`resolveConfig` 取本仓配置），不给文件加豁免、也不复制 prettier 的规则（㉘）；
配套的"要不要重写"由一枚纯函数决定，三条腿缺一不可（`shouldRewriteBaseline`）：
基线读不到/坏了 ⇒ 写、**字节不是格式化器认可的形态 ⇒ 写**、承诺面语义变了 ⇒ 写。
"字节"这一条不能省——本次事故的形状正是**字节坏了而语义没变**，只比语义会让那份坏字节被永久供着。

### 5.2 坏基线没有修复通道，而 `prettier.check` 会抛而不是返回 false

两处都由盘上实测给出、不是想到的：

- 手工把基线改坏（本轮是我自己那份"展开数组"的脚本漏了逗号）之后，`--update-baseline` 打在
  `[FATAL] 基线坏了 … ⇒ 修基线文件` + EXIT=2，而**这句话没有可执行的动作**——工具自己拒绝重写
  自己无法读的断面（前言 ⑮"动作通道必须打得中"、⑩"只打提示=没判"）。现给坏基线一条专用通道：
  带 `--update-baseline` 时按本轮实测**重建承诺面**，并写明"上一份基线读不动 ⇒ 不是债变了"，
  以免下一批把这个重建读成"类型债突然少了"。不带旗标时照常 EXIT=2。
- `prettier.check` 对**语法坏的 JSON 是抛错**（`BABEL_PARSER_SYNTAX_ERROR`）：`--selftest` 直接崩穿，
  EXIT 非零是对的，但"红在哪条"丢了（前言 ⑩ 那条自曝在本仓的第三个断面）。
  现由 `baselineBytesCompliant()` 把"读不动"折算成 `false`——方向一律向"重写"倾斜，
  因为"证不了合规"与"合规"是两件事（与 `NaN > 容差` 恒 false 同族）。

### 5.3 第一次变异落在**不执行的路径**上（㉖）

验证"生成器改回旧形状必须红"时，我把 `writeBaseline` 的写出改成 `JSON.stringify`，`--selftest` 照常
SYNTH_OK——因为 `writeBaseline` 在"承诺面与字节都未变"那一步就短路返回，**根本不会走到写出**。
这条变异证伪的是我自己造出来的分支，不是判据。正确的两把尺分开做：
① 把**已提交的基线字节**改成合法但不合规的形态（多行数组）⇒ 恰 ⑳e 一条红，且 ⑯（语义读回）照常绿
⇒ 证明"字节腿"与"语义腿"判的确实是两件事；同状态下跑 `--update-baseline`，它在
`总数 522 / 上一断面 522` 这种"债没变"的情况下**仍然重写**——坏字节被修掉而不是被供着；
② 把 `serializeBaseline` 改回不过 prettier ⇒ 恰红"落盘文本必须合规"与其派生的那条 ⑳g 正控，
而**已提交文件**那条（⑳e）保持绿（自检不重写文件）。两支各自只红自己该红的，互不顶班。
还原一律 `cp -p`（内容 + mtime 一起）后 `diff -q` 逐字节核对。

### 5.4 两处零消费者的模块面

- `check-vuetsc.mjs` 底部那份 `export { … }` 清单：全仓对它只有 `run-gates.py` 的**两条 CLI 载体**
  （`vuetsc` / `vuetscsynth`），没有一个 importer——按 verify-then-delete 撤掉，并在原地写明证据，
  判据一律由本文件的 `--selftest` 直接调用作证。
- `activatedEvents.guard.test.ts` 里的 `GUARD_USE_RE`：eslint 报"声明了但从未使用"。
  它本来的判法（"文件里提过 `useActivatedEvents(` 就算接线"）已被更强的"顺声明行解析处理器来源"
  取代——留着它不只是死代码，而是**一条更松的判据**摆在同一个文件里等着被人复用（㉘）。删除，
  并在用例 ⑥（"声明存在但指向普通函数 ⇒ 必须报"）里保住这一维的正控。

### 5.5 F161 的两条假红：基线取在被测事件**之后**

首跑 ②（"离开后请求数不再增长"）与 ⑦（"回来后补一拍"）都红。两条同一个成因：
计数基线取在"我已经做了那件事"之后，于是"应有增长"的判据在结构上永远打不中。
修法是**基线取在动作开始之前**并连同 `startedAt` 一起交给 `waitGrowthFrom`，不是放宽阈值。

### 5.6 文档面红在**形状**上而不是数字上：`docnum` 的现行行锚被我写坏

刷新 AGENTS「后端 lib tests」那一行时，我把行首写成 `**2197 passed / 0 failed / 1 ignored**`，
而 `doc_baseline_check.py` 抽的是 `^\| 后端 lib tests \| \*\*(\d+) passed / (\d+) ignored`。
于是 `--gate` 报的不是"数字漂"而是**「现行行未匹配」**——同一格里多一个 `0 failed` 就让这把锁
对该行**整体失明**（与 ㉓"刀口只能落在代码上"、⑰"陈旧性只能判语义"同族：这一族坏在**抽取锚的字面形状**上）。
后果比漂更隐蔽：如果我只看"红了"这句话照着提示去"把数字对齐"，就永远对不齐。
处置是**改文档写法回到契约形状**（`**2197 passed / 1 ignored**`，把"失败 0 条"移进正文叙述），
**不动正则、不加豁免**（㉘：把判据放宽当修复等于同时放松三把锁）；
TESTING.md 同一条事实的锚是另一种形状（`基线 **N 通过 / M 失败 / K ignored**`），
两侧各按各的契约写，而不是把两份文档并成一个形状——并轨会顺带改掉另一侧的抽取口径，属换判据。
同批暴露的第二处是"TESTING 未刷新"：`docnum` 当场报 3 项（2182 / 257 / 2449 对不上 JSON 的 2197 / 264 / 2516），
这正是它存在的理由（同一事实两处、只有一处进锁就会漂，72(a)）。

### 5.7 新写的判据自己含一枚恒真支，抓住它的不是我是 `assertscan`

F68 那条「执行耗时」判据（本批把 `sys_job_log` 真实落列的 `duration_ms` 接进详情弹窗）第一版写成：

```js
Number.isInteger(durValue) && durValue >= 0
```

后半句对**任何**非负整数恒真——而这一行改造前的缺陷形状是"结构上永不渲染"，前半句与"未渲染"分支
已经把"有没有出现"判住了，`>= 0` 没有再拦住任何一种坏法，只把"屏上是一个数"这件事重复说了一遍。
**常驻门禁 `assertscan`（㉑ 那条"恒真断言棘轮"）把它判成违规并报红**，电池第一轮因此 **FAIL 1**：
它的采集面就是 `record()` 的**第三个实参**，命中的正是我这一句（`>= 0` / `>= -1` 两种写法同判，
`neg_names` 那类 -1 哨兵变量另有豁免）。

按根改写成**两端闭合对账**，而不是给扫描器加豁免、也不是把这一条删掉：

```js
const apiRow = wideRows.find((r) => Number(r.jobLogId) === dlgId)
const apiDur = apiRow ? (apiRow.durationMs ?? null) : null
record(68, '日志详情「执行耗时」与后端 duration_ms 两端闭合（…）',
  Number.isInteger(dlgId) && !!apiRow && (apiDur === null ? durRendered === null : durRendered === String(apiDur)), …)
```

三条腿各挡一种退化：**按编号命中同一行**（防"屏上随便一个数"）、**逐位相等**（防 +1 / 拼接 / 单位错）、
**NULL ⇔ 整行不渲染**（防"后端没值时屏上补 0"）。复跑 `assertscan` ⇒ 真实树 **0 处 / 基线 +0**（`/tmp/b154_assertscan_after.log`）。

**盘上变异证伪的是"新旧两把尺谁承重"**：把 `detail.vue` 的展示值改成 `(logForm.durationMs ?? 0) + 1` 重构建后，
新判据 **恰红这一条**、其余 13 条照常绿（`_logs/b154_main_f68_mutA.log`：`日志编号=259, API耗时=0, 屏上=1`）；
而**旧写法在同一枚变异下会判绿**——`0 + 1` 仍是"整数且 ≥ 0"。这就是 ㉖ 那句话的又一形态：
**变异必须造出判据声称要挡的那个形状**，否则"红 0 条"读起来像"抓得住"，实际那条腿从未受力。
还原按 Rust/前端各自口径做（`md5sum` 与备份逐字节相同 + 重构建产物，㉖）。

同一段还暴露第二条更朴素的洞：**F68 本批从未被执行过**。新判据写完只跑了 vitest / eslint / prettier，
"写了"被当成了"验了"（⑮"写了没接线=没写"的孪生形态：**写了没跑=写了个unknown**）。
补跑第一把 `RC=1` 是 `test-config.mjs` 的 import 期凭据 fail-fast——**无凭据空跑不作数**，
带 `STEPBY_TEST_USER/PASS` 重跑才是权威轮（`b154_main_f68b.log` = 14/14，最终字节合跑 = 36/36，见 §6.1）。
教训的形状一句话：**判据落地的完成态不是"文件写好了"，而是"在将被提交的字节上真跑出过结论"**。

顺手把这把尺的适用边界量了一遍（同一支 `scan_text` 喂两种形状）：**内联**在判定实参里的 `v >= 0` 被抓（`kind=ge-zero`），
**先赋给变量再传进去**（`const ok = … v >= 0; record(68, 'x', ok, …)`）**零发现**——判据只看得见第三实参本身。
按实登记为 **N-154-E**（见 §7），不在本批动它：扩到"赋值处"要跨行数据流，而 b79 那条历史教训
（detail 参数里的显示三元被误报成恒真断言 ⇒ 逼人改用例消警）说明误伤面必须先量。

### 5.8 表格语法：抄一条既有登记键时丢了两个反斜杠，抓住它的是常驻的 `mdtable`

§6.3.1 那两把电池（`PASS 98 / FAIL 1 / UNRUN 2` 与 `PASS 99 / FAIL 0 / UNRUN 2`）跑完之后，我把它们的读数写进
`AGENTS.md`、`TESTING.md`、`current-baselines.json` 与本台账，然后按 §6.3.1 末段那句承诺复跑文档族——
**第一次复跑 `EXIT=1`，红的正是 `mdtable`**：

> `AGENTS.md:1024: 该行 5 列 ≠ 表头 3 列；疑似单元格内含字面竖线：'`` deep|M81|…取 消 ``'`

那一串是 b154 段（点击落地判据行）里对**历批那条已登记键**的引用，我抄的时候把两个 `\|` 写成了 `|`。
同一份文件的同一行里这个形状一共出现 **8 次，其中 7 次带转义**——肉眼按"我抄的就是原文"过一遍看不出差别，
因为差别只有两个字符，而它落在**表格语法**上而不是文本语义上；只有常驻的表格守卫看得见，
因为它判的是列数（`3 + 2 = 5`），不是"像不像原文"。

处置是**补转义而不是放宽守卫**（㉘：拿放宽当修复就是把三把锁一起放松）。修后 `mdtable` 复跑
`✅ 全部表格列数一致，无单元格内字面竖线`，扫描面 163 份（§6.4）。

这条为什么值得单独记一节：**它只在"文档写入之后再复跑"这一条通道上才会出现**。若我只信 §6.3.1 那把
`PASS 99 / FAIL 0 / UNRUN 2` 就提交，这条列数漂移会带着进仓——那两把跑的是**改文档之前**的字节，
而 `.md` 恰恰是那一族判据的被判对象。b150 那条"改文档与跑门禁不得并发"因此不是仪式：
文档族的权威读数**必须产在文档写完之后**，否则承诺（§6.3.1 末段那句）没有生效路径（⑮）。
同族前例：b150 收口时 `mdtable` 抓回本批新写的两处未转义竖线（`AGENTS.md:989` 与本台账 §14.1 的 clickfail 行）、
74(d) 记的"解释规则的文本自己触犯规则"。**一句话形状**：引用一条既有登记键，产出的是一条**新文本**而不是原物，
它受与原文同一把尺量。


## 6 权威读数

### 6.1 本批实际跑过的每一把（最终字节）

| 判据 | 读数 | 凭证 |
|---|---|---|
| `cargo test -j 4 --lib` | **2197 passed / 0 failed / 1 ignored**，EXIT=0；相对 b153 的 2182 **新增 15 / 消失 0，逐名闭合** = `common::raw_cell::tests` 10 + `ai::service::tests` 3 + `handler::api_contract_guard::api_contract_mod` 2 | `%TEMP%/b154_libtest_final.log`，对账由 `python scripts/libtest_diff.py` 给 |
| `fmt` / `clippy -D warnings` / `-p governance` 24 / `-p migration` 12 / `docgate` | 逐条 EXIT=0 | 同一串链式取码，退出码单独落盘（⑫） |
| `vitest` 全量 | **264 文件 / 2516 例**，EXIT=0（相对 b152 的 257/2449 = +7 文件 / +67 例） | `/tmp/b154_vitest_final.log` |
| `check-vuetsc`（本体） | **522 条 / 112 个文件**，活性探针 **2/2** 命中，EXIT=0；基线本轮重建后持平 | `/tmp/b154_vuetsc_gate_final.log` |
| `check-vuetsc --selftest` | **SYNTH_OK 41 条双向** | `/tmp/b154_vuetsc_synth_final.log` |
| `eslint .` | 0 error / 0 warning，EXIT=0 | `/tmp/b154_eslint_final.log` |
| `prettier --check`（34 只改动文件） | EXIT=0（先 `--write` 两只本批新写的测试文件） | `/tmp/b154_pcheck_changed2.log` |
| `page-state-selftest` | **SYNTH_OK 190 条**（构成由脚本自打） | `/tmp/b154_pagestate_final.log` |
| `activatedEvents.guard` | 面自证 **428 文件 / 站点 10 / 经守卫 2 / 豁免 8**，11 条用例全绿 | `/tmp/b154_vitest_final.log` 的 `[activatedEvents]` 行 |
| main 子集（F0 + F68 + F160 + F161） | **36 项判定 / 36 通过 / ❌0 / 0 SKIP**，EXIT=0；轮内自洽：逐功能 `✅ PASS [功能N]` 行数 F0 1 + F68 13 + F160 14 + F161 8 = **36**，与汇总行 `总计: 36 通过: 36 失败: 0` 同源（⑧）；段首预检读入口 `index--lB299JH.js` / 163287 字节 — 新鲜且与服务一致 | `tests/e2e/_logs/b154_main_68_160_161_final.log`（F68 单独一把另见 `_logs/b154_main_f68b.log` = 14/14；变异轮 `_logs/b154_main_f68_mutA.log` = 13✅/❌1，见 §5.7） |
| deep 定点（M36 页签管理） | **✅10 / ❌0**，`✅ 全部模块通过`，同一枚 chunk | `tests/e2e/_logs/b154_deep36_final2.log` |
| a11y **全站** | **58 路由 / PASS=580 / FAIL=0 / RECORDS=580**，EXIT=0；逐条 `PASS [` 行 580 = 汇总行（求和前剔除同形的 `总计：` 行，⑧），同一枚 chunk | `tests/e2e/_logs/b154_a11y_final2.log` |
| actgate（动作清单 `--gate`） | **58 页 / 413 动作 / 覆盖 413（100.0%）/ 点击证据 351（85.0%）/ backlog 40→40 / stateLocked 22→22 / 行内动作面 59/59 / 58:58 页落定**（最慢 `/monitor/server` 3777ms，通道=请求静默 58、时间兜底 0，数据事件 1090 次、下溢 0）+ `✅ 逐页明细与基线完全一致`，EXIT=0 | 门禁电池那一把（`%TEMP%/b154_gates_final2.log` 的 `actgate` 段，308.7s）；段首预检同为 `index--lB299JH.js` / 163287 字节 |
| 后端产物新鲜度 | exe mtime `2026-11-04T01:59:08Z` 晚于全部改动 `.rs` 的最新 mtime（`api_contract_guard.rs` `01:45:17Z`）⇒ 浏览器四路跑在含本批改动的二进制上 | 逐文件 `getmtime` 对账（㉕） |

**四路同读一枚 chunk**（main / deep / a11y / actgate 的段首预检都是 `index--lB299JH.js` / 163287 字节）
是"测的是同一份码"的取证形态，而不是推断（㉕/㊲）。

入口 chunk 在这一段里**换过一次名**：`index-D66akBru.js` → `index--lB299JH.js`，两枚**同为 163287 字节**，
而换名的原因是 §5.7 那次盘上变异（`monitor/job/detail.vue` 的展示值 +1）还原后必须重构建——
`vite.config.ts` 把 `__BUILD_TIME__` 打进入口 chunk ⇒ **每次重建入口 chunk 必然换名，换名本身不是"生产码变了"的证据**（㉖）。
定性用两把独立的尺：① `md5sum src/views/monitor/job/detail.vue` = `1424eb0d24bef156541c34b61b1b6b6a`，
与变异前的备份逐字节相同（源码字节未变）；② 两枚入口 chunk 字节数相同。
**权威读数一律取换名之后的那一把**（上表四行），换名之前那一路只作过程记录，不进任何数字。

### 6.2 没跑的部分为什么不受本批影响

- **deep 全量 98 模块 / main 全量 159 功能 / SKIP 棘轮 / `consolexempt` / `clickfail` / `storm` / `endpcov`**：
  本轮只跑 M36 与 F160/F161，其余模块的判据输入面是"页面控件 + 请求链路"，
  本批在产品侧只改了 4 个视图的清理/状态通道与 2 个类型声明，未新增路由、未改任何可访问名 ⇒
  动作面由 actgate 全站 58 页实测复证"逐页明细与基线完全一致"（比按名字推断更强）。
  这三个现行断面仍属 b150 那一轮（㉑），本批**不刷新**它们。
- **`backendlog` / `operlog`**：增量轮无全量浏览器断面，窗口与最近一次 deep 全量轮自证窗口不相交
  ⇒ 按 ㊱ 诚实 UNRUN，不写成"等价通过"；本轮**带显式窗口补跑过**，逐把计数在 §6.3.1。
- **后端数据面 12 把**（`tenant --full --gate` / `testdata` / `dbstate` / `tzaudit` / `pgscan` 等）：
  本批改的是**解码通道**，不动 schema、不动种子、不动时间语义；`raw_cell` 的 14 处迁移站点
  全部是"同一个查询的读法"，不改任何一条谓词。仍由 §6.3 那一把电池统一取数并逐把记录。
- **`seed_diff`**：种子与迁移文件零改动（`git diff --name-only` 里没有 `src/initialize/` 之外的
  播种文件，`initialize/` 内 5 个文件改的全是 `try_get` 读法）。

### 6.3 门禁电池整跑

见 §6.3.1（写于整跑之后，权威读数与逐把凭证在那里）。

### 6.3.1 整跑之后：两轮电池与逐把读数

**第一轮 = `PASS 98 / FAIL 1 / UNRUN 2`（803s，`%TEMP%/b154_gates_final.log`）**。
唯一的 FAIL 是 `assertscan`，红的是本批新写的那句恒真支（§5.7）——**这一把门禁替我守住了"结论的字节"**：
如果我"照提示把阈值放宽"或"给它加一条豁免"，就是把事实签反（⑯(c)、㉘）。
处置是改判据写法 ⇒ 重构建入口 chunk（换名，见 §6.1）⇒ 四路浏览器在最终字节上复跑 ⇒ 电池整跑第二轮。

**第二轮 = `PASS 99 / FAIL 0 / UNRUN 2`（936s，正文 `%TEMP%/b154_gates_final2.log`、汇总 `b154_gates_outer2.log`，`BATTERY_RC=1`）**。
那个 1 **不是 FAIL**，是 UNRUN 的既定折算（㊸：三态归一，0⇒pass / 2⇒unrun / 其余⇒fail，标签与计数同源），
两把 UNRUN 逐条是 `backendlog`（`EXIT=2 未提供日志`）与 `operlog`（`EXIT=2 必须给 --since=`）——
电池不带窗口是**设计**：日志路径与窗口"是这一批的事实"，写死就是拿上一批的断面冒充本批（⑩）。

两把按人给的窗口补跑（本批唯一后端进程 = PID 3816，启动接缝 `2026-11-04T02:00:43.929Z`，全天不重启；
窗口 `02:00:44Z → 11:11:30Z`，起点盖住本轮全部流量、终点早于读数时刻 11:15Z，㉑）：

| 判据 | 补跑读数 | 结局 |
|---|---|---|
| `backendlog --gate` | 窗口内 **2279** 条（INFO 2247 / WARN 32；全文件 2412、窗口外 133 不参与判定）/ 扫描 **32** / 已登记 **32** / **未登记 0** / **非 tracing 行 0** / 允许表未命中 10（按口径闸跳过清单，不作撤销依据）/ 条件型未触发但生产者仍在 6 / **整机停顿 0** | **EXIT=2（㊱）**：判定窗口与最近一次 deep **全量**轮自证窗口（b150：`11-02 12:23→13:11Z`）**不相交**，窗口内只有分段轮流量（`deep-e2e-reqstats.incremental.json` 自证 **1 个模块** / `10:51:14→10:51:42Z`）⇒ 本轮不作数（`%TEMP%/b154_backendlog_win.log`） |
| `operlog --gate` | 窗口内 **192** 条操作 / 失败 **21** / 已登记 **21** / **未登记 0** / 允许表未命中 77（跳过）/ 条件型未触发但生产者仍在 1 | **EXIT=2** 同一道口径闸，同文案分支（`partialRunDetail`，b134 那条）（`%TEMP%/b154_operlog_win.log`） |

**所以本批这一对如实记 99 / 0 / 2，不写成"等价 101 / 0 / 0"**（b152/b153 同一处口径）。
两把的**结论量**（未登记 0 / 非 tracing 0 / 停顿 0）在没有全量浏览器断面的窗口里本就结构上不可能出现负路径 witness，
UNRUN 说的是"证不了撤销"，不是"没跑"——两张清单确实跑了、扫描与登记数确实打了出来。

逐把读数（101 把，EXIT 码由 `--- <name> EXIT=<code> (<sec>s) ---` 凭证行给，正文取标记之前，⑫）：

| 组 | 判据 | 本轮读数 |
|---|---|---|
| 汇总器与静态面 | `gatesynth` / `fmt` / `clippy -D warnings` / `docgate` / `migtest` | 61 条双向 / EXIT=0 / 27.1s 零告警 / 90.8s 零警告 / 12 条 |
| 后端测试 | `libtest` | **2197 passed / 0 failed / 1 ignored**（209.96s；电池内 270.5s 含编译），与 §6.1 那一把**同数** |
| 前端 | `vitest` / `vuetsc` / `vuetscsynth` / `eslint` | **264 文件 / 2516 例** / **522 条 / 112 文件**且探针 **2/2** 命中 / SYNTH_OK 41 条双向 / EXIT=0（0 error 0 warning） |
| 文档族 | `mdtable` / `heading(synth)` / `entryglue(synth)` / `dupdoc(synth)` / `mdsurfface(synth)` / `docnum(synth)` / `recover(synth)` / `ncite(synth)` / `assertscan` / `flagdisc(synth)` / `pcdisc(synth)` / `eolcheck(synth)` / `linkaudit` | 0 处 / 17 组双向 + 无重号无悬空 / 10 条 + 粘连 0 处 / 9 条 + 首行长行两腿干净 / 19 条 + **三把消费者取到同一份面（163 份 `.md`）** / **✅ 22 项 + 派生 1 组** + 24 项逐项 +Δ 变异 / 30 组 + **阻断 0、文档级悬挂 36 已定性 36 未定性 0** / 12 条 + 引用侧全部有载体 / **合计 0 处，基线 0 → 当前 +0**（§5.7 修后）/ 9 组 + 每条承诺旗标有读点 / 11 条 + 非 ASCII 脚本都设了编码 / 22 条 + **三仓行尾全部等于声明** / `{"tables":68,"routes":441,"apis":357,"pages":134}` L1/L2 均 0 |
| 悬挂审计 | `dangsynth` / `dangaudit` | 43 条双向 / **✅ 无新增不可达提交**（三仓不可达 commit：根 0 / axum 0 / vue 1，那 1 枚是已登记的归档 tip；归档引用覆盖基线在册 **91** 枚逐枚 `rev-list` 核对） |
| 浏览器面 | `actsynth` / `actgate` / `pagestatesynth` / `plansynth` / `plan` / `viewreach` / `skiprsynth` / `verdictsynth` | 落定+接受+tab+生效路径诸族由脚本自打 / **58 页 413 动作 覆盖 100.0% 点击证据 351（85.0%）backlog 40→40 stateLocked 22→22 行内 59/59，`✅ 逐页明细与基线完全一致`**（308.7s）/ **合计 190 条** / 11 条 / **功能总数 161**（分片口径尾段 `145-161`）/ views 146 可达 146 孤儿 0 断链 0 哨兵失配 0 / 6+9+3 条 / 5 类 + 3 反证 |
| 体积与弱网 | `perfbudget(synth)` / `perfthrottle(synth)` | 23 组双向 / **10 项全 ✅**：首屏 JS **438.5/480KB(gzip)** + CSS **35.2/40**、单 chunk 258.4/300、全部 CSS 112/120、单图 126.4/140、字体 0/100、第三方脚本 0/0、**两枚哨兵各 0**（图标目录 `IconsDialog-eLyei5vI.js` / 布局树 `layout-DshVvyxG.js` 首屏命中 0）/ 25 组双向 + 全部场景达标 |
| 数据面 | `tenant(synth)` / `testdata(synth)` / `dbstate(synth)` / `tzaudit(synth)` / `pgscan(synth)` / `iflet(synth)` / `rusthyg` / `hygqualified` / `placeholder(synth)` / `placeholderbg` / `sensit(synth)` / `dialect(synth)` / `cfgparity` + `cfgparitygate` / `seedsynth` / `tsexport` / `helmvalues(synth)` / `helmmatrix` / `nginx` / `endpcov(synth)` / `storm(synth)` / `clickfail(synth)` / `consolexempt(synth)` | **559 文件 / 候选 8（R6=1、R8=7）/ 差集 0** + 37 条双向 / 全部判据为 0（98 条双向，时序提示"最近 oper_log 写入 20 分钟前"故未拒）/ **CRIT 0 / WARN 0 / INFO 4**（表 69）/ 逐列实测 47 列（utc 15 / **local 0** / unknown 32，unknown 一律不猜）/ 裸 SQL 站点 0 处（7 组双向）/ `if let Ok` 静默折叠站点 **0**（17 条双向）/ 卫生面 **416 个文件（下限 250）/ open 132 / qualified 50**（bare 那把与 `--gate-qualified` 那把**同一行读数**；自检 25 条双向在 `hygsynth`）/ 采集面 **428** 个生产文件、**占位能力位 0 处、未命中豁免 0 条**（19 条双向）/ 七档合计 62 条敏感写端点全部自有档位（真实仓当前缺口 0）/ 647 个 `.rs`、按方言分支 287 条、**无 FINDING** / 自检（含"豁免表 JSON 坏了"这类**必拒**用例）+ **✅ 配置面双向对账零漂移**（结构体 30 / 代码键 147 / 模板键 130 / 段 29 / 不可判定 64）/ 11 条双向（本体不常驻：要第二实例）/ 声明=实出=库内=可比对 **86** 个 / `HELM_VALUES_AUDIT OK` / **10 条形态全部符合预期**（6.4s，依赖齐 ⇒ 未被归因）/ `nginx -t` 通过 / 写路由 202 条、触达 113 种、**未触达 105 = 基线 105（消 0 增 0）、已签名 105/105、kind=todo 欠账 0** + 77 条双向 / **无出网密度退步**（基线 230 键 → 本轮 721 键 / 总 107078 次；另有 1 项相对翻倍但整轮增量 5 次 < 绝对下限 25 ⇒ 留痕不判）+ 20 组双向 / **形状 5 类 / 失败 8 / 未被救回 1（已登记）/ 未登记 0 / 全部被救回 4**（读 b150 全量断面，本批自己的数据集是 `*.incremental.json`：main 0/0/0）+ 34 条双向 / **表 11 条 / 命中条目 11 / 条目命中合计 12 次 / 主通道 12 / 兜底 0**（断面仍是 b150 全量轮）+ 30 条双向 |
| 新鲜度与通道 | `freshsynth` / `rdsynth` / `envabortsynth` / `libdiffsynth` / `exediffsynth` / `featurediffsynth` / `dbsynth` / `recoversynth` / `preflightsynth` / `mdsurfsynth` / `hygsynth` / `ifletsynth` / `cfgstruct(synth)` / `dialectsynth` / `nclaim(synth)` / `ncitesynth` / `eolsynth` / `testdatasynth` / `endpcovsynth` / `stormsynth` / `clicksynth` / `consolesynth` / `senitsynth` / `prodsynth` / `pgsynth` / `tzsynth` / `skiprsynth` / `viewsynth` / `plansynth` / `helmvaluessynth` / `dangsynth` | **29 组双向** / 15 条 / 13 条 / 8 条 / 19 条 / 29 条 / OK / 30 组 / **48 条双向** / 19 条 / 25 条 / 17 条 / 6 类损坏全抓 + 无 FINDING / 18 类样本 / 14 条 + 每条"未开工"都没被证伪 / 12 条 / 22 条 / 98 条 / 77 条 / 20 组 / 34 条 / 30 条 / 真实仓当前缺口 0 / **`PRODFACE_SYNTH_OK 采集面 28 条双向`**（真实树正控 4 条；两枚「必须 FATAL」的正控——缺根、夹具面低于下限——都打在自检正文里而非被吞掉）/ 7 组 / 合成 5 + 未来派生 3 / 6+9+3 / SYNTH_OK / 11 条（功能总数 161 与注册表同源）/ 四类注入全按预期 + 值域独立 5 条 + 干净基线值域核对 2/2 / 43 条 |

⚠ **这一把之后还有一次文档写入**（把上面这些数记进本台账、`AGENTS.md`、`TESTING.md` 与
`current-baselines.json`），故按 b150 那条"改文档与跑门禁不得并发"：在**提交字节**上复跑文档族
（`docnum` / `docnumsynth` / `mdtable` / `heading` / `entryglue` / `dupdoc` / `mdsurfface` / `recover` /
`ncite` / `assertscan` / `flagdisc` / `pcdisc` / `eolcheck` / `eolsynth` / `dangsynth` / `dangaudit` /
`linkaudit` / `viewsynth` / `viewreach` / `plan`）并以那一轮作为**文档面的权威读数**；
后端与浏览器那几把不受 `.md` 叙述文本影响——判据本体与后端字节在这一段里一字未改（§6.1 的 md5 对账）。

### 6.4 文档面权威读数（提交字节上的复跑）

`D:/tmp/b154_docface2.log`（外层 `D:/tmp/b154_docface2_outer.log`）——**PASS 25 / FAIL 0 / UNRUN 0，27s，`DOCFACE2_RC=0`**。
这一把读的是**将要提交的字节**：三仓的本批文件此刻都已 `git add`，且 §5.8 那一处竖线转义已修入 `AGENTS.md`。
⚠ **25 ≠ 点名的 20**：`--only` 只做**子串包含**，所以点 `heading` 会把 `headingsynth` 一起带出——
多出的 5 条是 `headingsynth` / `entrygluesynth` / `recoversynth` / `ncitesynth` / `plansynth`；
而 `dupsynth` / `mdsurfsynth` **不含**所点的 `dupdoc` / `mdsurfface` 子串，因此本轮未跑（不是漏跑，
是子串语义的必然结果；汇总行的 `--only 命中数` 逐值打的就是这件事）。条数由汇总行 `共 25` 与逐把
`--- <name> EXIT=<code> (<sec>s) ---` 标记计数互证（⑧ 标签与计数同源），耗时不参与结论对账。

| 条目 | 本轮结论行（由工具自打） |
|---|---|
| `mdtable` | ✅ 全部表格列数一致，无单元格内字面竖线（扫描面 163 份） |
| `headingsynth` | SYNTH_OK 章节编号守卫 **17 组**双向（R1 6 条 + R2 11 条） |
| `heading` | ✅ 无重号、无悬空引用 |
| `entrygluesynth` | SYNTH_OK 判定 **10 条**双向（失败 0） |
| `entryglue` | ENTRY_GLUE OK：粘连 **0 处**（未独占一行的条目标题） |
| `dupdoc` | ✅ 文档整篇重复判据通过：首行与长行两腿都没有第二份 |
| `mdsurfface` | ✅ 三把消费者取到同一份面（**163** 份 .md），且差异比对这一条真能转红 |
| `docnumsynth` | SYNTH_OK 文档现行基线锁 **24 项**（两份文档），逐项 +Δ 变异均被抓到 |
| `docnum` | ✅ 文档现行基线一致（JSON **22 项** + 派生 **1 组**（覆盖 2 个文档行）） |
| `recoversynth` | SYNTH_OK **30 组**双向 |
| `recover` | RECOVERY_GAP 通过（阻断 0 项）｜基线缺失 0 / 代码级悬挂 0 / 文档级悬挂 **35**（已定性 35 / 未定性 0）｜观察：定性表里 1 条本轮没出现 ⇒ 可退役 **0** / 本机产物必须在册 1 / 证不了 0 |
| `assertscan` | 合计 **0 处**（对账基线 0 → 当前 0：**+0**） |
| `flagdisc` | ⇒ 每条承诺的旗标都有读点、每个 CONFIG 写点都有读处、每脚本至多一条 `--selftest` 派发 |
| `ncitesynth` | SYNTH_OK 登记号引用对账 **12 条**双向（失败 0） |
| `ncite` | 引用面 **23** 个不同编号 / **91** 处；定义面 **178** 条在册 |
| `pcdisc` | ⇒ 每个会打印非 ASCII 的判据脚本都设置了 stdio 编码（或纯 ASCII 不需要） |
| `eolsynth` | SYNTH_OK **22 条**双向 |
| `eolcheck` | [OK] 三仓工作树/索引行尾全部等于 `.gitattributes` 声明（root 226 / axum 728 / vue 1126 跟踪文件） |
| `dangsynth` | SYNTH_OK 悬挂提交审计自检 **43 条**双向 |
| `dangaudit` | ✅ 无新增不可达提交 ⇒ 不需要重做 b86 §12 那套内容回查 |
| `plansynth` | SYNTH_OK 主套件分片派生 **11 条**双向（合成 10 + 真实正控 1） |
| `plan` | 分段求和必须等于 **161**（注册表现打，与 `current-baselines.json` 的 `main.features` 同源） |
| `viewreach` | ✅ 无孤儿视图、无断链 component、哨兵特判仍在 |
| `viewsynth` | SYNTH_OK |
| `linkaudit` | LINK-AUDIT GATE PASS：`tables=68 / routes=441 / apis=357 / pages=134`，L1/L2 均为 0 |

两处必须说清的**顺序**（这一节自身也受同一把尺量）：

1. **写这一节 = 又改了一次文档**。因此上面这轮的字节还不是最终提交字节；按 §5.8 那条纪律，
   写完本节之后在**最终字节**上再复跑一把，要求**结论量逐字相同**（EXIT、SYNTH 条数、各处数、
   各面对账数），只有耗时与行数这类易变量允许不动——相同 ⇒ 上面这张表读的就是提交的字节，
   不同 ⇒ 表里的数作废、以最后一把为准并回写。这一把的对账结果记在 §6.5。
2. **`docnum` 的 22 项含本批新写的那 6 条动作面正则**（b153 项 4 的延续），而 `plan` 打出的 161 与 JSON 的
   `main.features` 是两处同源：前者由注册表现打、后者由 `docnum` 对账——**任一处漂都会红**，
   这就是 §5.6 那条"形状契约"想要的形态。

### 6.5 最终字节上的文档族复跑（对 §6.4 的自证）

§6.4 那张表写下之后我又改了一次文档——所以那句"要求结论量逐字相同"必须当场兑现，否则 §6.4 记的数
读的还是改前的字节（㊲ 的同一件事，只是这次的字节是 `.md`）。

**第三轮**：`D:/tmp/b154_docface3.log` ⇒ **PASS 25 / FAIL 0 / UNRUN 0，25s，`DOCFACE3_RC=0`**。
与第二轮逐把对账由一条纯集合/序列比对给（不是肉眼）：条目名集合相等（25 = 25）、每把的 `EXIT` 相等、
每把**剥掉 ANSI 转义与控制行之后的正文行序列**相等 ⇒ **差异 0 处**。因此 §6.4 表中每一个数
（含 `assertscan` 的 0 处 / +0、`docnum` 的 22 项 + 派生 1 组、`recover` 的文档级悬挂 35 与可退役 0、
`eolcheck` 的三仓跟踪文件数、`dangaudit` 的无新增、`plan` 的 161）读的都是最终提交的字节。
耗时（27s → 25s）刻意不进比对——它是机器负载观测量，不是判据结论（㉑ 的同一口径）。

这条链的形状：**文档写入 → 复跑 → 把复跑结果写进文档 → 再复跑 → 要求"再复跑那把"与"上一次"零差异**。
最后一步不是仪式：只有零差异才说明"写结果"这个动作没有改变任何被判对象；一旦有差异，
表里那些数就作废，得以最新一把回写（本批没有发生）。

本批实际把这条链走完了两次：第三轮 ↔ 第二轮 **0 处差异**（上面已对账），第四轮 ↔ 第三轮同样
**0 处差异**（`D:/tmp/b154_docface4.log`）。为避免把"复跑了几把"记成一个会漂的数（72(a)），
这里只写关系：**从 §6.4 落盘起，每一把文档族都与它的前一把零差异**。
两次零差异同时证掉了这条链的**前提**——"往这三份文档里加一段散文"这个动作对文档族结论是无效的
（它判的是表格列数、条目标题独占一行、章节编号唯一、路径引用有着落、现行值与 JSON 同源，
没有一条会被多一段叙述改变）。因此 §8 里那把最终留痕**可以**把它自己的读数写进文档而不使该读数失效：
写进去的内容属于"对结论无效的散文"这一族，而这一族已由上面两次机器对账定性。
这是本批对"改文档与跑门禁不得并发"这条纪律做的**收口方式**——不是无限追加下一把，
而是把"加一段话会不会改变结论"变成一条被测过的事实。

## 7 按实登记的遗留项

| 编号 | 内容 | 为什么不顺手做掉 |
|---|---|---|
| N-154-A | `vuetsc` 的现行条数（本轮 522 / 112 文件）抄在 AGENTS 门禁表里，但**不在 `docnum` 的 PATTERNS**，漂的时候不报错（72(a)） | 加一条 PATTERNS 要同时动锁、JSON、两份文档，且这一栏的正确尺是"由工具派生"而不是"人工断面"——属判据扩张，另行立项 |
| N-154-B | `raw_cell` 的 `cell_*` 降级族仍允许在**展示聚合**上返回默认值；哪些列的默认值其实会喂给写路径，目前靠人读 | 判据只能钉"required 不许折"，反向"这一格不许降级"需要跨函数数据流，写成一堆特例必然误伤（⑯(c)） |
| N-154-C | 缓存页的 WS 订阅面本轮只有 2 处经守卫、8 处豁免；豁免的合法性来自"结构上不会 deactivated"，但**"这一页会不会被缓存"静态扫不出来** | 真判据要把 `sys_menu.is_cache` 下发给前端并让守卫读它，属跨栈改动（影响 `getRouters` 载荷），另立项 |
| N-154-D | a11y 全站本轮实测 580 条（58 路由 × 10）；`route-list.mjs` 与 `a11y-full.mjs` 的路由集合仍靠共用清单，**新增路由不会让任何判据红**（漏加进清单 = 静默不扫） | 与 `viewsynth` 的视图可达性判据并轨才是正解（菜单下发面 vs 扫描清单的差集），本批只把共用清单的既有用法收严 |
| N-154-E | `assertscan` 的 `ge-zero` 只判**判定实参本身**（第三参）：内联写法本批实测被抓（`kind=ge-zero`、note 给出变量名），把同一个式子**先赋给变量再传进去**实测**零发现** | 扩到"赋值处"是跨行数据流；而 b79 立过案的那条历史教训是"把 detail 参数里的显示三元报成恒真断言 ⇒ 逼人改用例消警"——判据与代码脱钩比少一条腿更坏。先量误伤面再动尺，本批不动 |

## 8 提交面闭环（结论的字节 = 提交的字节）

**顺序**：字节冻结 → 整跑电池（§6.3.1）→ 文档族 25 把（§6.4）→ 写 §6.5 → 文档族再跑并逐把对账（§8.1）
→ 先手跑钩子要做的事 + `build-freshness`（§8.2）→ 提交三仓 → 回填提交与悬挂处置 → 文档族在最终字节上再跑。
后段是 b150 那条"改文档与跑门禁不得并发"的兑现：本节写进去的都是**前面那几把**的读数，而写它们这件事
本身改了 `.md`，所以文档面的权威读数只能是"全部文档写入落定之后"那一把，不是电池那一把，也不是 §6.4 那一把。

### 8.1 第五轮与第四轮的机器对账（§6.5 那条链的延续）

**第五轮**：`D:/tmp/b154_docface5.log` ⇒ **PASS 25 / FAIL 0 / UNRUN 0（共 25，27s）**，外层 `DOCFACE5_RC=0`
（汇总 `D:/tmp/b154_docface5_outer.log`）。与第四轮（`D:/tmp/b154_docface4.log`）的对账由一条逐行比对给，
不是肉眼：两把**都是 577 行**、`EXIT` 标记都是 0、剥掉 ANSI 转义后**逐行原样比对差异 17 处**——
把这 17 处逐条打出来，形态全部是 `--- <name> EXIT=0 (N.Ns) ---` 这一族的**耗时字段**
（`heading` 0.1s→0.2s、`entryglue` 0.3s→0.7s、`recover` 1.7s→1.9s、`assertscan` 2.8s→3.0s、
`dangaudit` 6.3s→5.7s 等 17 把）；把耗时字段归一之后**差异 0 处**。

这正是 §6.5 立的那条口径：**耗时是机器负载观测量，不是判据结论**（㉑ 的同一取向），
所以"结论量逐字相同"这条要求由"剔除耗时后 0 处差异"来兑现，而不是由"整份日志逐字节相同"来兑现——
后者会把这条链变成每轮必红。至此从 §6.4 落盘起，**每一把文档族都与它的前一把零差异**。

**本节自己也在链上**：把上面的 8.1 / 8.2 写进文档之后再跑一把
（`D:/tmp/b154_docface6.log`，**PASS 25 / FAIL 0 / UNRUN 0，31s，`DOCFACE6_RC=0`**），
与第五轮逐行比对：原样差异 **18 处**、全部是 `--- <name> EXIT=0 (N.Ns) ---` 的耗时字段，
剔除耗时后**差异 0 处**（577 行 vs 577 行、`EXIT` 标记同为 0）。
⇒ "写下这段留痕"这个动作对文档族结论无效，不再是一句推断，而是本批连续两次实测的形状。

### 8.2 先手跑钩子要做的事 + 产物新鲜度

`stepby-vue` 的 `pre-commit` 是 husky + lint-staged（`package.json` 里 `*.{ts,tsx,vue,js,mjs,cjs}` 走
`eslint --fix` + `prettier --write`，`*.{css,scss,json,md}` 走 `prettier --write`），根仓与 `stepby-axum`
**没有钩子** ⇒ 那两仓的树只可能因我自己而变。

- 对**暂存的 34 枚文件**（33 枚代码 + `tests/typecheck-baseline.json`）按钩子的同一口径先手跑一遍：
  `eslint --fix` ⇒ **RC=0**（无诊断），`prettier --write` ⇒ **RC=0 且 34/34 全部 `(unchanged)`**
  （`D:/tmp/b154_hook_eslint.log`、`D:/tmp/b154_hook_prettier.log`；非 `(unchanged)` 的行数为 0）。
  ⇒ **钩子无事可改**，这是 b152 那条"先手跑一遍就把内容回查从一次哈希比对降到零次"的第三次复现
  （b149 第一次，b153 第二次）。
- 跑完之后三仓工作树与索引逐文件相等（`git status --porcelain` 在两个子仓为空，根仓只剩两枚子模块指针），
  所以"先手跑钩子"没有制造新的未暂存改动。
- `node tests/e2e/build-freshness.mjs` ⇒ **FRESH_RC=0**，正文
  `✅ 产物新鲜且服务即产物：D:\Projects\stepby\stepby-axum\frontend-dist（入口 /static/js/index--lB299JH.js / 163287 字节）`
  ⇒ 与 §6.1 那四段浏览器套件读的是**同一枚 chunk**（㉕ 的取证形态，不是推断）。

### 8.3 三仓提交与树哈希核对（结论的字节 = 提交的字节）

| 仓 | 提交 | 提交前 `TB=$(git write-tree)` | 提交后 `HEAD^{tree}` | 同一性 |
|---|---|---|---|---|
| stepby-axum | `d44c6c3` | `6bfa2b3cfcb790a469a24c866c608fb3a0c823e8` | 同左 | ✅ 逐字符相同 |
| stepby-vue | `ed89442` | `e20572fc44b75ed5b76fe95e785d574f3215061f` | 同左 | ✅ 逐字符相同 ⇒ 钩子一字未改 |
| 根仓（本批第一笔） | `d55cc9e` | `874367d7e4a3d6d5d1c4b73ad1bed5614b92f319` | 同左 | ✅ 逐字符相同 |

- `TB` 这一回**既算又打**（b153 §6.3 那条自曝的兑现：只算不打等于把这条判据降级成口头承诺，
  那次迫使 vue 那一行换成"从 lint-staged 备份的第二父反查提交前树"这把更绕的尺）。
  本批三仓都直接在 `git add` **之后**、`git commit` **之前**取 `TB`，因此三行都是常规对账。
- vue 的钩子真实跑了一遍并打出 `Done backing up original state (67ad532)` + `Done staging changes from tasks`
  ——这两句只证明"动作发生了"，不证明"树没变"；证明后者的是同一枚备份的 `^{tree}` 与 `HEAD^{tree}`
  逐字符相同、且 `git diff --name-only 67ad532 HEAD` 为 **0 文件**（㉖：动作通道的自述不是判据）。
- 提交后三仓 `git status --porcelain` 只剩根仓的 `docs/optimization/dangling-audit-baseline.json` 与
  本台账（§8.4 与 §8.5 的落盘），没有任何意外的未跟踪项。

### 8.4 悬挂提交（按用户授权"合并处理"）

钩子留下一枚备份 `67ad532af50301299c562ed766c3a86fa08486de`（`WIP on main: daa6121 …`，
两父形状：第一父＝提交前 HEAD `daa6121`，第二父＝其 index 提交 `9cd64a3`）。
定性用最便宜也最强的一把尺（见 §8.3 那一行）：树相同 + 差异 0 文件 ⇒ **结构上不可能携带未提交内容**，
因此不需要重做 b86 §12 那套分层内容回查。

处置：`git commit-tree HEAD^{tree} -p 66849b8 -p 67ad532 -m "archive: 67ad532 b154 lint-staged backup"`
⇒ 新 tip **`dd794e5`**，`refs/archive/lint-staged-backups` 前移；证据逐枚写进 `dispositions` 后走
`--update-baseline`，工具先打「ℹ 归档事实待登记：stepby-vue 1 枚（首枚 67ad532af）⇒ 本轮由 archived 段的
自动并集写入」再落盘（`D:/tmp/b154_dang_update.log`，`UPDATE_RC=0`）。复跑审计
（`D:/tmp/b154_dang_final.log`，`DANG_FINAL_RC=0`）：三仓不可达提交合计 **1 枚**（`b4cf85f`，
是已登记的 `archive: 7d27dcb b119 …` 归档提交形状，非新增）+「ℹ 归档引用覆盖 archived 段登记的
**92** 枚提交（逐枚 rev-list 核对）」+ **`✅ 无新增不可达提交`**，`archived` **91 → 92**、
`dispositions` **92 → 93**。**没有执行任何不可逆清理**（`git gc --prune` 一律禁止，b86 N-5）。

### 8.5 文档面权威读数

§6.4 那把跑在 §8 写下之前，§8.1 记的第六/七把跑在 §8.3–§8.5 写下之前——所以文档面的**权威读数**
只能是本节全部文字落定之后那一把。它与 §8.1 那两把用同一 25 把清单、同一 `--only` 指名、同样带
`--log=`，判据集合与结论量三处都在 §6.4 的表里；本节的这段文字不重复抄一遍数，
它的有效性由"**与它的前一把剔除耗时后 0 处差异**"这条关系作证（§6.5 立、§8.1 已连走两次的那条链）。

**一处必须说清的例外，而且它不是散文造成的**：§8.3–§8.5 写下之后那一把（第八轮，
`D:/tmp/b154_docface8.log`，**PASS 25 / FAIL 0 / UNRUN 0，28s，`DOCFACE8_RC=0`**）
与它的前一把（第七轮）剔除耗时后差 **1 处**——`dangaudit` 正文里那句
`ℹ … 归档引用 … 覆盖 archived 段登记的 91 枚提交` 变成了 **92 枚**。
这一处的成因是 §8.4 那次**归档动作本身**（`git commit-tree` + `--update-baseline` 改了
`dangling-audit-baseline.json` 的 `archived` 段），不是"往台账里加了一段话"：判据的输入变了，
输出跟着变，这正是这条判据应有的行为（若它不变反倒是坏消息）。其余 24 把在剔除耗时后逐字相同，
`EXIT` 同为 0、行数同为 577。把这两件事**分开记**而不是含糊写成"逐字相同"，因为"零差异"这句话的
作用域必须写清它凭什么成立——否则下一次真有人改了判据输入，也会拿这一句当"本该零差异"的依据去把红洗掉。
第八轮的读数（含上面那 1 处的成因）写进第二笔根仓提交的正文，那才是"结论 = 字节"在文档面上的最终留痕。
