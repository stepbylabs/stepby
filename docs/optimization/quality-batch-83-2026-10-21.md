# 批八十三（2026-10-21）：Retry-After 契约通道、PG 占位符证伪、点击落地取证通道，以及"三轮全量跑在旧 exe 上"

> 本批的起因是一句反问：**"这些'设计上欠着'的判据，有没有更好的解法？"**
> 顺着它把 b82 遗留项全部重盘了一遍，结果是四类收获——
> ① 三条真实缺陷被补上（429 缺 `Retry-After`、PG 部署下裸 SQL 占位符全部语法失败、`my-session` 归属）；
> ② 一条**证据通道**替代了四条写法立法（点击到底落没落地）；
> ③ 这条通道上线当晚就点名 11 处"点了没落地而判据照样绿"，其中一族的根因在文案表里；
> ④ 最贵的一条：收口期发现 `:8080` 上跑的 exe 比本批后端源码**旧 7 小时**，
>    而 b82 刚为前端产物立过同一条判据——后端那一腿此前只比对路径、不比对时间。

## 1. 契约族 A：`AppError` 原本没有 header 注入点，于是"文档说发 Retry-After"从来没发过

**现场（不是推断）**：`src/ai/gate.rs` 的注释与 AGENTS.md A.2 都写着"闸满立即 429 + `Retry-After`"，
而 `AppError` 的 `IntoResponse` 末端是 `(http_status, Json(body)).into_response()`——
**类型里没有任何 header 字段**。全仓唯一发这个头的地方是限流中间件自己拼 `Response`。
文档与实现分裂的代价由客户端付：它只能靠猜来退避。

**修法（三层各就各位）**：

| 层 | 改动 | 为什么在这一层 |
|---|---|---|
| `common/error.rs` | `ServiceError.retry_after: Option<u64>` + `AppError.retry_after` + `with_retry_after()` + `From<ServiceError>` 委托 | 锁定窗口由**服务层**判定（失败计数与键 TTL 都在那里），Handler 层拿不到"还剩多少秒" |
| `IntoResponse` | 仅在 `Some` 时写 `Retry-After`；值取整且**下限 1 秒** | 缺省不发 ⇒ 存量响应逐字节不变（默认值=现状）；`0` 会被客户端读成"立即可重试"，与"仍在窗口内"自相矛盾 |
| `shared_store/mod.rs` | 新增 `ttl(key)` trait 方法（local/redis 两档实现） | 退避秒数必须由**存储层的真实剩余 TTL** 得出，不是在业务码里写一个常量 |

**N-24 就此结案**：`handler/totp_handler.rs:221`（verify）与 `:389`（enable）在
`totp:verify_fail >= MAX_TOTP_VERIFY_FAIL` 时原先给 `bad_request`（400）+ 文案"请 10 分钟后再试"，
现在给 **429 + `Retry-After`**，与 `service/auth_service.rs:712` 登录链同款一并收口（两处同一计数键、同一窗口）。
`oper-log-allowlist.json` 里 b82 登记的那条"锁定态 400"随之退役——它登记的是**当时的行为**，不是"这个码是对的"。

**前端两把锁**（新链路必须两证）：
- `src/composables/useRetryAfterLock.ts` + `.test.ts`：把 429 的 `Retry-After` 读成倒计时并**禁用提交**到窗口结束；
  缺头时 fail-safe 不进入锁定态（不得因为"服务端没告诉我要等多久"就猜一个数）。
- `src/utils/request.retryAfter.test.ts`：axios 响应拦截器必须把 header 透传给调用方
  （此前 `error` 对象上只有状态码，客户端层拿不到退避提示）。

**双向锁的形状**（`cargo test` 内）：`retry_after_header_absent_by_default_and_present_when_set`
既判"给了就有"，也判"**没给不得有**"——只测前者等于允许实现变成"所有 429 都发一个猜出来的数"，
而 `middleware/rate_limit.rs` 那条 429 的窗口口径与此不同，混发会让客户端读到假退避；
`service_error_delegation_carries_retry_after` 钉委托不吞字段（`?` 是本类型的主用法，
漏一次就是"服务层算出的剩余秒数在跨层时静默归零"）。

## 2. 契约族 B：`? → $n` 由 sea-orm 转译"是一句错了很久的注释，而它是 41 处裸 SQL 的写法来源

> 证伪起点是 `shared_store/local_store.rs:80` 的一句注释。

**证伪过程**（本机 `postgres:17-alpine`，与 `deploy/docker-compose.db.yml` 交付的镜像同版本）：

```text
PREPARE p1 AS SELECT 1 WHERE 1 = ?;   ⇒ ERROR: syntax error at or near ";"
PREPARE p2 AS SELECT 1 WHERE 1 = $1;  ⇒ PREPARE（成功）
```

**库侧原因读的是源码，不是推测**：`Statement::from_sql_and_values` 只把 SQL **原样存下**；
`?` → `$n` 的 `inject_parameters` 仅出现在 `impl fmt::Display for Statement`（调试打印用）；
执行路径是 `sqlx::query_with(AssertSqlSafe(stmt.sql), SqlxValues(values))`——`?` 从未被改写。

**后果分级**：不是"报错难看"，而是 **PG 部署下整块功能不可用**——共享态 `cache.mode=local` 的全部读写、
登录密码版本双写、令牌吊销回填、AI 会话历史，都会在第一根 `?` 上语法失败。
而三库矩阵 CI 之所以没抓到，是因为这些语句走的是 `from_sql_and_values` 裸 SQL，不在 sea-orm
查询构造器的覆盖面上。

**落法**：
- 新增 `src/common/sql_dialect.rs` 作方言单一事实源：`to_pg_placeholders()` 把**单引号字面量之外**的
  `?` 依序换成 `$1..$n`，SQLite/MySQL 原样透传；生产码统一经 `stmt` / `stmt_vec` 构造语句。
- 新增 `scripts/pg_placeholder_scan.py`（常驻扫描器）：每个 `from_sql_and_values(` 调用必须满足
  `S1` 走 `common::sql_dialect::stmt{,_vec}` / `S2` SQL 实参里有 `ph(` / `S3` 处在
  `DatabaseBackend::Postgres` 分支视野内 三者之一，否则违规。
  两条判据前提（PG 不吃 `?`、sea-orm 不转译）**都写成实测**，且截断点只认代码行
  （注释里的 `#[cfg(test)]` 不得当刀——b82 §16 同条纪律）。
- 已知不适用的形态**故意不猜**：dollar-quoted `$$…$$` 体内含 `?`、PG 的 `?` / `?|` / `?&` 操作符。
  `?|` / `?&` 可判定 ⇒ 扫全仓生产码钉为 0 处；裸 `?` 作操作符与作占位符在文本上不可区分 ⇒
  **不做半可靠扫描**（实测那条启发式会把 22 处普通占位符报成违规），只把"它会被改坏"钉成断言。
- `ph(` 助手有 **8 处副本** ⇒ 登记为 N-27（收敛到 `sql_dialect` 是另立批次的影响面）。

**时区那一半**：`scripts/tz_column_audit.py` + `tz-column-baseline.json` 把"裸 SQL 里写
`CURRENT_TIMESTAMP` 的列"逐列登记并 `--gate`；`common/datetime.rs` 补 UTC 语义注释与序列化口径，
`sys_config_service.rs` / `upload_config_service.rs` / `initialize/menu.rs` /
`repository/sys_role_field_perm.rs` 的写路径改按方言与 UTC 走。

## 3. 证据通道族 C：不再立法禁"写法"，改成每轮证明"这次点击到底落没落地"

b81/b82 对"假绿点击"的处理是**静态立法**（禁 `force: true`）。本批把它换成一条运行时通道，
理由写在 AGENTS《测试门禁全景》⑭：写法立法永远只能禁止"我知道的那几种错写法"，
而 `request 数=0`、`可见行 8→8`、`.catch(()=>{})` 吞掉超时——这些形态的共同点是
**没有一条判据看见过"交互确实发生"**。看得见的那条腿才是根。

落法（`tests/e2e/capture-kit.mjs`）：

- 补丁打在 `_Frame.prototype` 与 `_ElementHandle.prototype` 的点击族六个方法上
  （`CLICK_METHOD_NAMES`；Locator 的点击委托给 Frame，`handle.click()` 实测不经 Frame，
  少一面就少一整条采集面）。**不得**同时给 Locator 打补丁——实测 `check()` 会嵌套三层点击，
  重复计数会让"失败/成功配对"失真。
- `probeClickChannel(browser)` 每轮跑批自己建一个 context，对三条面各点一次并断言增量恰为 1；
  采集状态里带 `instrumented / handleInstrumented / methodsPatched / expectedPatched / overflow / cap /
  recorded / okKeys`，`click-failure-audit` 据此把"0 条失败"与"一条都没采"**区分开**（UNRUN ≠ PASS）。
- 数据集 `deep-e2e-clickfails.json` / `main-clickfails.json` 各带 `full`、`windowStart/End`、
  `modulesPlanned/Attempted`，行内含 `tag / action / method / selector(归一) / recovered / landedByFallback`。
- `recovered` 的口径是"这次失败之后同键有没有真的成功"——把"点了没反应"与"点了、失败了、
  重试成功"分开，前者才是要点名的那一族。

配套的两把静态刀（本批从"各写一份"收敛成一份）：

| 文件 | 判据 | 立案原因 |
|---|---|---|
| `src/utils/e2eSuiteScanKit.ts` | 掩码器与套件遍历的**单一事实源**（`muteNonCode` / `lineHits` / `collectMjs`） | 两条守卫各抄一份掩码器必漂；`muteNonCode` 的引号/正则/嵌套模板状态机上一批刚踩过 |
| `src/utils/e2eBrowserBoundary.guard.test.ts` | `page.evaluate` / `waitForFunction` / `addInitScript` / `$eval` 的回调体**不得引用 import 绑定** | 回调是被序列化后在浏览器上下文执行的，任何 import 引用必然 `ReferenceError`；本批自己就踩了一次（`markClickLanded` 写在 `evaluate` 里面，用例是绿的、证据链是断的） |

`e2eClickPolicy.guard.test.ts` 的扫描面同时从"硬编码 5 个入口文件"改成 `collectMjs(tests/e2e)` 递归——
旧面看不见 `tests/e2e/modules/*.mjs`，而用例正在往那儿迁（b82 §10 已为断言扫描器记过同一条）。

## 4. 通道当晚点名的第一族：本仓 zh-CN 文案里，双字按钮是**字面带空格**的

11 处"点了没落地"里有 6 处同一个原因：

```text
src/i18n/locales/zh-CN/common.ts:7   confirm: '确 定'
src/i18n/locales/zh-CN/common.ts:8   cancel:  '取 消'
```

Playwright 的 `:has-text()` / `getByRole({name})` 只做"首尾去空白 + 连续空白折成一个空格"，
**不会吃掉中间那个空格** ⇒ `button:has-text("取消")`、`/取消/` 这类写法永远匹配不到。

顺带把一条流传错的归因订正掉：`tests/e2e/main.mjs:1254` 的注释写"EP 的 `autoInsertSpace` 把中文双字
按钮渲染成「取 消」"。读 EP 编译产物（`button/src/button.vue_vue_type_script_setup_true_lang.mjs`）
可知它判的是 `/^\p{Unified_Ideograph}{2}$/u`（**恰好两个汉字、不含空格**），命中后加的是
`el-button__text--expand` 这个 **CSS class**（letter-spacing），**不改文本节点**。
也就是说：渲染成带空格的是**文案本身**，EP 那个特性只影响视觉间距。
归因错在这儿会引出真事故——有人会把 `t('common.cancel')` 之外的 `<el-button>取消</el-button>`
也当成"取 消"来写选择器。

更要紧的是另一半事实：同一个语义在**不同命名空间里字面不同**
（`tool.ts:312 exportDialog.cancel = '取消'` 不带空格，实测 main.mjs F5 靠它一直是绿的）。
所以规则不能写成"只准用带空格的"，而是**两种形式都要给**——逗号并列只会各自匹配到自己那一种真实文案，
不会误伤别的控件。

**已修站点**（全部按"点击落地 + 结果"两条判据重写，不再 `.catch(()=>{})`）：

| 位置 | 修前状态 | 修后 |
|---|---|---|
| deep-e2e `closeDialog()` | 点完就 `return`，从不验证关闭；被遮挡时失败被吞 | 探可见对话框数 → 点 → DOM 兜底打在**同一节点** → Escape → 轮询到 `.el-dialog:visible=0` 才返回 true |
| deep-e2e 新增 `cancelMessageBox()` | 四处各写一份"点取消" | 返回 `{landed, closed}`，调用方把两件事各记一条判据 |
| M3 代码生成器删除表 | "取消后列表不变"因**根本没取消**而通过 | 落地/关闭/列表不变三条，最后一条 AND 上 `closed` |
| M18 岗位删除、参数删除 | 确认框口径写成 `.el-message-box, .el-dialog:visible`——上一步没关掉的**编辑对话框**同样满足它 | 口径收紧为 `.el-message-box`，并补落地/关闭两条 |
| M19 用户管理导出 | 逗号选择器按 DOM 序点的其实是「确 定」，却写成"取消或确定" | 明写确定键 + 落地 + MessageBox 关闭 |
| M24 导出二次确认 | 凭证写"已取消"，实际一次都没点 | 落地与关闭各成一条，总判据 AND |
| M37 移动抽屉复原 | Escape + 盲点背景，从不验证 | 见 §5 |
| main.mjs F7 B4 安全提示 | 只写无空格 ⇒ 提醒**从没被点掉**，遮罩盖着后续每一步 | 补孪生 |
| main.mjs F5 / F18 | 只写无空格 | 补孪生 |
| main.mjs F106 ④/④b（TOTP 取消） | `getByRole({name:/取消/})` 匹配不到 `t('common.cancel')`='取 消' ⇒ 这一步是空操作，而 `④b` 只看"禁用按钮还在"就记 ✅ | 正则改 `/取\s*消/`，并拆成"确实点到"+"取消后回到已启用态"两条 |
| `closeDrawer()` | 同 `closeDialog` 的旧形状 | 同一形状补验证（"同一件事必须同一形状落地"） |

**静态那一腿**：`src/utils/e2eLocaleLabelSpacing.guard.test.ts`。标签清单**不在测试里手抄**，
由 `spacedLabelsOf(zh-CN)` 从文案表现算（当前 6 个）；判据取"同一行必须同时出现带空格与不带空格两种形式"。
四把自证：① 清单为空 ⇒ 判据的输入是空的，先用下限断言（含 `确 定` / `取 消` 必须在册）；
② 每个被扫文件末尾插入合成违规必须被抓到（掩码器在文件尾失明就当场红）；
③ `:has-text(` 总量下限 200，防采集面静默变空；④ 真树必须 0 处。
**这条守卫上线时立刻抓回一处人工 grep 漏掉的**：`closeDrawer` 里 `has-text("关闭")`——
它同一行有 `has-text("取 消")`，按"同行有没有空格"筛就漏了，按**标签逐个配对**才看得见。

**变异证伪**：把 main.mjs 两处真实站点退回旧写法（`/取消/` 与无空格 footer），
守卫当场点名 `main.mjs:2992` 与 `main.mjs:23435`；还原后 `diff -q` 逐字节一致、复跑 6 例全绿。

掩码器为这条判据加了 `keepStrings/keepRegex` 开关（`muteComments`）：
"必须读字面量内容"的判据如果先用抹掉字符串的掩码，等于把判据自己的输入抹没。
状态机仍只有一份，字符串/正则照旧被跟踪边界，只是不置空——默认值 = 老行为，另一把刀不受影响。

## 5. 通道点名的第二族：三处"两种相反状态都能满足"的空判据

| # | 判据 | 空在哪里 | 修后的形状 |
|---|---|---|---|
| 1 | M32 `并发操作: 快速点击不重复打开`（`dialogCount <= 1`） | 实测第 2、3 次点击**全部超时**（被遮罩挡住），于是"遮罩生效"与"按钮失灵"两种相反状态都记 ✅；`<= 1` 连"一个都没打开"也算通过 | 三侧：①第一次点击确实落地并打开**恰好 1 个**；②开着对话框时用 `elementFromPoint` **正面测**遮挡（凭证写命中元素是谁）；③对照组——关掉后同一按钮重新可命中。遮挡不用"点一下看它抛不抛"来判，否则设计内的拦截会被记成一条点击失败，逼允许表为一族本来就是判据的形状签字 |
| 2 | M37 抽屉复原（`Escape` + 盲点 `.drawer-bg`，从不验证） | 两条真相：这个移动端抽屉是**自绘 `.drawer-bg`**，不认 Escape；而 `.drawer-bg` 是整屏 absolute，Playwright 点它**中心**，窄视口下中心正落在抽屉面板里（call log：`<div class="el-sub-menu__title">… subtree intercepts pointer events`）⇒ 那一下永远点不到背景 | 先 Escape 后实测；仍开着就点**面板右侧的空白条**（用户真会点的地方），再退 DOM 兜底，每步之后重新量侧栏位置；结论写成一条判据"复原到位"。修后实测凭证：`点背景空白处收起；最终收起=true` |
| 3 | main.mjs F106 `④b totp：取消后回到已启用态` | 见 §4 末行——那一步从来没执行，状态当然"没变" | `/取\s*消/` + "确实点到"与"回到已启用态"两条 |

## 6. 通道自己的两条缺陷（被它抓出来的东西，得先保证它是干净的）

1. **`markClickLanded()` 只标最近一条**。`clickButton()` 一次调用会留下"真点失败 + 收遮罩后再点失败"
   两条行，然后才走 DOM 兜底；旧实现只给最近那条打 `landedByFallback` ⇒ 第一条**永远显示未救回**，
   M85 每轮白报 3 条。修法是按 `${tag}|${needle}` 分组，把"上一次兜底成功"之后的同标签同 needle
   全部成组救回——那之前的失败属于**另一次调用**，那次兜底若失败就没有标记得救。
   `capture-kit-selftest` 补 13 条双向（同调用成组 / 下一次调用不连坐 / needle 不匹配不洗白 /
   跨标签不互救 / 空白 needle 一律拒），并为此把 `instrumentClickProto` 导出当测试接缝
   （自检不需要浏览器：造一个六个点击方法都会拒绝的假原型即可复现真实形状）。
   **变异证伪**：把成组改回"只标第一条" ⇒ 两条用例同时红，还原后 `diff -q` 一致。
2. **凭证长度砍在归因段上**。`message` 截到 220 字符，而 Playwright 的 call log 是
   `waiting for locator → locator resolved to … → attempting click action → element is not stable /
   <div class="el-overlay"> intercepts pointer events`——**结论全在后半段**，220 只够写到 `attem`。
   本批靠它归因 M37 时正好撞在这条上，故改为 600，并把取舍写进注释（取证优先于数据集体积）。

`click-failure-allowlist.json` 目前一条：M81 `closeDialog` 的 `element was detached from the DOM`
——对话框在点击那一刻自行关闭，同一函数紧接着轮询到 `.el-dialog:visible=0` 才返回 true，
所以关闭动作的**结果**由判据自己证明。条目的 `messageRe` 是窄匹配：换成 `intercepts pointer events`
（遮罩挡住、对话框还在）就**不匹配**，判据照样点名。

## 7. 旗标纪律族：把"静默无效的通道"变成可扫的形状

同一批里连着三次踩到同一个形状：文档承诺了旗标而代码没人读、`CONFIG.x` 写了没人读、
一个文件里有两条 `--selftest` 派发而其中一条永远走不到。它们都不是"跑出来错"，而是
**判据照常绿、人的注意力照常被骗过去**——与《测试门禁全景》"写了没接线=没写"同源，
只是此前没有任何载体去查它。

新增 `scripts/e2e_flag_discipline.py`（`--selftest` 双向，已接 `run-gates.py` 的 `flagsynth`/`flagdisc`
与 `ci.yml`），三条规则：

- **R1** 只有"**调用本脚本的那一行**"里出现的 `--旗标` 才需要读点。
  限定到那一行是实测逼出来的：按"整块顶部注释"判会误报一片（`runner.mjs` 在解释入口的 `--feature=`、
  `auth.mjs` 里出现 `redis-cli --scan --pattern`）。
- **R2** `CONFIG.<名> =` 的写点必须在**全树**有读点——入口脚本常把 `config.x` 传给
  `e2e/run/runner.mjs` 消费，只在本文件内找会把正常接线报成死字段。
- **R3** 同一文件 `--selftest` 派发点不得多于 1 处（两处且其一在函数体内 ⇒ 那条永远走不到）。

**本批定性、下一批不必重新论证的一类**：「旗标有读点，但那条读点在当前旗标组合下走不到」
（b82 §11 的 `--accept-new-key` 死代码、`--retire-stale` 缺 `comparable`、本批的 `--migrate-baseline` 单用）。
这不是文本形状，是**控制流可达性**——静态判它要么误报一片、要么写成一堆特例。
落法是每个判据脚本自己加**组合闸**：读旗标之前先把"哪些组合下它才有效"写成纯函数，
`main()` 里不合规一律 `[FATAL]`+EXIT=2，并把该函数放进自己的 `--selftest`（含"有效组合必须放行"的正控）。
反向的"代码读了但用法没写"也不判——那是文档完备性，按它立闸会让 80 个帮助模块一起红，然后把闸关掉。

同族修掉的静默无效通道：

| 位置 | 修前 | 修后 |
|---|---|---|
| deep-e2e 旗标解析 | `--domain=` 只在循环里有一条永远走不到的分支；`--range=67:75` 被 `parseInt` 折成 `NaN` ⇒ **零个模块入场**却照常报绿；`--feature=1,21,70` 只静默跑模块 1 | import 之前先做 `unknownFlagError`（未知旗标 `[FATAL]`+EXIT=2）；`--range` 严格 `^(\d+)(?:-(\d+))?$` 并拒起止倒置；`--feature/--except` 统一走 `parseModuleSet`，空集必须拒 |
| main.mjs 旗标解析 | 传坏的 `--feature` 折成 `null` ⇒ **整轮全跑**，而点击数据集会被标成 `full:true`；`--shard` 非法只 WARN | `parseCliArgs()` 作为 `main()` 第一行（在 `--merge` 分支与 `ensureB4Clean()` 之前）：空集/非法一律 EXIT=2，`--merge` 登记为已知 no-op |
| endpoint-coverage | `--migrate-baseline` 可与 `--gate` 同用，两个通道互相覆盖 | `migrateChannelCheck()` 组合闸 + 自检 ㉖（6 条双向，含两条正控） |
| 四个 Python 判据 | GBK 控制台下打印中文直接 `UnicodeEncodeError`，**判据输出被崩溃替掉** | `scripts/py_console_discipline.py`（11 条双向）把"打印中文的脚本必须自配 stdio"钉成扫描判据；两条接受式（`reconfigure(encoding=` / `io.TextIOWrapper(`），采集面为零 ⇒ FATAL。同批把守卫补进 `iflet_ok_scan.py` / `rust_hygiene_scan.py` / `b71_scan.py` / `_deps.py::require_yaml` |

**同一个坑在第三个工具上复发过一次**（b79 §7.11、b79 seed_diff、本批第四处）——说明它该是
"新写判据脚本的默认动作"，而不是一条靠记忆的规则，所以它现在是一把常驻扫描。

## 8. 覆盖族 D：`importData` 真闭环、三处渲染态软判据、基线缺栏

1. **`POST /system/user/importData` 从 `needs-fixture` 变成真闭环**。造夹具的方式是把"手写 xlsx"
   做成常驻工具 `tests/e2e/xlsx-fixture.mjs`（xlsx = ZIP + XML，STORE 法 + `zlib.crc32`，
   单元格用 `t="inlineStr"` 免掉 sharedStrings；自带自检逐条验 EOCD/中央目录/局部头/CRC，
   并断"空串必须不产出 `<c>`"），而不是继续登记"需要外部依赖"。
   批量接口的形状锁在此被实测到：HTTP 200 + `code:200`，逐行失败**只写在 `data.errorList`**
   （b79 ④ 那一族），所以八条判据全部读响应体：模板字节可解 / 建行并读回 / 重复名整批形态（`rowNum=2`
   + 文案含「不能重复」）/ 被拒那行**没落库** / `updateSupport=1` 覆盖并读回「导入乙」/
   一次调用回显两类校验错误 / 两行都没落库 / 收尾删除并读回消失。
   `endpoint-coverage-reasons.json` 里那条 `needs-fixture` 随之删除。
   另记一条环境耦合：`importData` 有自己的敏感档（容量 5 / 0.1 s⁻¹），探针一次性打 8 发时第 6 发起吃 429
   ⇒ **限流桶也是环境**，模块必须给自己的调用数做预算（写进 M90 纪律 ⑤）。
2. **三处"看一眼"式软判据改成轮询到落定 + 把落定耗时写进凭证**（b79 ④ 同一条纪律，
   这次是它在本批的三次现身）：M40 打印（`sleep(1500)` + 单看一次 ⇒ 20×200ms 轮询
   `openCalled`/`hasErrorMsg`，实测 5ms 落定）、M41 锁屏（改成 `.lock-time` 必须匹配 `\d{1,2}:\d{2}`、
   `.lock-date` 非空、`.lock-avatar` 的 src 与 alt 都非空且 alt 不是未解析的 `layout.` 键）、
   M1 数据权限按钮（`:has-text("数据权限")` 结构上匹配不到只有 `aria-label` 的图标按钮 ⇒
   改为 DOM 侧 `aria-label/title` 集合判定 + `markClickLanded`，并**在 Node 侧调用**）。
3. **`action-inventory` 的基线缺栏**：新增两列（`totalBacklog` / `totalStateLocked`）进了判据，
   但 HEAD 的基线里没有 ⇒ `--gate` 报"缺栏"却被当成内容差异。修法是把它做成**形状迁移**：
   棘轮比较排在内容检查之前，基线缺列一律 `[FATAL]`+EXIT=2（"不可比"），只有当**每一条**抱怨都是
   "基线缺" 时才允许 `--update-baseline` 落一次形状迁移写；自检棘轮用例 5→12 条。

## 9. 取证族 E：台账自己就能证伪自己——`scripts/n_claim_check.py`

b82 §7.4 与 §15 有两行写着"b81 遗留 N-1/N-9/N-11/… 未开工"，而**同一份 b82 台账的 §10** 已经把
N-14/N-20 记成"收口（见 §7.24/§7.22）"。人工通读会漏，机械对账不会：

```text
N-1  b80 已落地      N-9  b81 迁移 m20261021_000001_notice_read_user_index.rs:32
N-14 b79 已落地      N-16 b81 scripts/tz_column_audit.py + NOW_EXPR
N-17 复核后**结论反过来**：锁本就存在（test-data-audit.mjs:314 findUnpairedNoticeCleanup）
N-20 b79 已落地      N-21 b81 polling-declarations.json + request-storm DECLARATIONS
N-11 本批补完（stdio 守卫扫描）
```

于是立一条常驻判据：同一台账文件里，一个编号若既出现在"收口/已落地"类句子中、又出现在
"未开工/遗留"类句子里 ⇒ 报。三条实现教训（都写进脚本注释）：
① 表格行必须**按格取编号**——整行取数会把"未开工"挂到第一格那一串编号上，本批写订正表时
一次误报五条（N-9/N-14/N-16/N-20/N-21）；状态与它所描述的编号必须在**同一格**里。
② 引用与反引号里的内容不参与判定（否则"这条纪律叫 N-9"会变成主张）。
③ 采集面下限（台账份数、命中数）必须 fail-closed，且必须有一条**真实文件正控**——
"扫不到"不得读成"没有矛盾"。
接 `run-gates.py` 的 `nclaimsynth`/`nclaim` 与 `ci.yml`；真树 18 份台账 / 19 处落地 / 1 处主张 ⇒ EXIT=0。

## 10. 真实缺陷 G：三轮全量跑在**旧 exe** 上，而"服务即产物"这条判据只比对了路径

b82 §10 刚为前端产物立过闸（`:8080` 内嵌的是 `frontend-dist/`，实测那批 UI 判据加载的是改动**之前**的包）。
本批收口期做同一件事的第二腿时，撞到一个**更严重**的形态：

```text
:8080 监听进程 = PID 19140 = D:\Projects\stepby\stepby-axum\target\debug\stepby-axum.exe
exe mtime                       = 10-21 10:56
比 exe 新的后端生产文件         = 18 个
其中 src/common/error.rs        = 10-21 17:49   ← 契约族 A 的 Retry-After 通道
     src/handler/totp_handler.rs= 10-21 17:55   ← N-24 的 429
     src/shared_store/mod.rs    = 10-21 17:55   ← ttl()
     src/service/auth_service.rs= 10-21 18:09   ← 登录链同款
```

⇒ 本批已经跑完的**两轮全量 1320/1320** 与第三轮（发现后中止）测的是**不含本批后端改动**的二进制。
`start-backend.mjs` 那条"核对 :8080 监听进程的镜像路径属于本仓"是**通过的**——它比的是**路径**，
同一路径上的旧 exe 一样放行。而 `/health` 刻意不打印构建身份（未鉴权端点不宜暴露部署信息，C.9），
所以也没法从响应体读出来。

**修法=把缺的那条腿补成判据**，不是"这次重建一次"：`tests/e2e/build-freshness.mjs` 新增第三腿
`staleBackendSources()`——exe 必须存在、扫描面有下限、任何生产源码文件 mtime 晚于 exe ⇒
`[FATAL] 后端产物陈旧：…首推 <文件>（比 exe 新 N 分钟）` + EXIT=2，并排在**其它两条之前**
（口径闸先于内容闸：先让人知道"测的是谁"，再谈"测出什么"）。四个入口（deep-e2e / main / a11y /
action-inventory）本来就调这条预检，所以一次补齐、四处同时生效。

口径细节两条：
- `src/integration_tests/` 挂在 `#[cfg(test)] mod`（`src/lib.rs:77`），**不进 exe** ⇒ 不计入陈旧，
  与前端排除 `*.test.ts` 完全同口径；否则"改了个集成测试"也要重构建 + 重启，判据就成噪声。
  这一条由自检 ⑭ 钉住（把 `integration_tests/late.rs` 设成比 exe 新 ⇒ 必须**不**报）。
- 自检 ⑬ 是**接线自证**：总闸必须真的走到后端这一腿（写了没接线=没写）。
  现网正控同样有：实现完当场跑真树 ⇒ `[FATAL] 后端产物陈旧 … 18 个后端文件比它新`，EXIT=2。

`--selftest` 由 8 组扩到 **14 组双向**（新增 ⑨ 干净 exe 正控 / ⑩ 陈旧源文件点名 / ⑪ exe 缺失 /
⑫ 采集面下限 / ⑬ 总闸接线 / ⑭ cfg(test) 目录不计入）。

**收口动作**：`cargo build -j 4`（3m54s，EXIT=0）→ 用 `start-backend.mjs` 重启（BACKEND_UP pid=7708）
→ 预检复跑 `✅ 产物新鲜且服务即产物`（EXIT=0）→ **全部重跑权威轮**（§16）。
本批的教训按"判据落地形态"记一句：**判据必须比对的是"改动会不会体现在被测对象上"，
而不是"被测对象的名字对不对"**——路径匹配属于后者，mtime/字节对账才属于前者。

## 11. 顺带修掉的四条小口子

| 位置 | 问题 | 处理 |
|---|---|---|
| deep-e2e M1 数据权限入口 | 选择器写成 `:has-text("数据权限")`，而该按钮**只有 `aria-label`**，结构上永远匹配不到 ⇒ 这一族的"交互确实发生"是假的 | 改按 `aria-label` / `title` / 文本四类并列，并用 DOM 侧判定 + Node 侧 `markClickLanded`（原先把 `markClickLanded` 写在 `page.evaluate` **回调里**，浏览器上下文没有这个绑定 ⇒ 每次 `ReferenceError`，用例绿而证据链断；这条正是 §3 那把边界守卫的立案实证） |
| deep-e2e `--domain=` | 循环里一条永远走不到的分支 | 删除；旗标由 `unknownFlagError` 统一拒绝 |
| 四处一次性脚本 | `_run_e2e.py` / `update_docs.py` / `_b73_hint_patch.py` / `b71_annotate_routes.py` 是历史批次的**一次性改码脚本**，留在树里会被当成常驻判据 | `git rm`（已提交，可回滚） |
| stepby-vue 根下一个游离文件 | `tests.._tmp_py.txt`（一次重定向打错产生的 traceback 文本） | 删除 |

## 12. 收口期通道点名的第三族：两处"点了但从未选中"，与一条"永远等不到的确认框"

收口第一条判据跑起来（`click-failure-audit --gate` 的两路输入）就把主套件全量轮的点击断面摊开：
`main` 那一轮 `full=true / 断面 2026-10-21 17:42:57 ~ 18:13:49 / 失败 5 条 / 未被救回 4 条 / 形状 5 类`。
四条未救回逐条回到调用点，只落在两处代码上（存档 `tests/e2e/_tmp/b83-cwd-split/main-clickfails.pre-fix.json`）。

**(a) F52 用户管理 UI 新增：部门与角色从来没有被选中过。** 旧代码是

```js
await itemByLabel('归属部门').locator('input').first().click({ timeout: 3000 }).catch(() => {})
await page.locator('.el-select-dropdown:visible .el-tree-node__content').first().click({ timeout: 3000 }).catch(() => {})
```

Playwright 的调用日志写着 `locator resolved to <input readonly … class="el-select__input">`
然后 `2 × waiting for element to be visible, enabled and stable` —— **解析到了，但那个 input 是零宽的**，
EP 2.x 的展开热区在 `.el-select__wrapper`。这条规则**本文件 1340 行就写着**
（"EP 2.x 的展开热区在 `.el-select__wrapper`；点根节点在部分版本不触发 popper"），
其余 6 处站点都按它写了，F52 是漏改的第 6 处（也是唯一用 `itemByLabel(...).locator('input')` 的那处）。
两个 `.catch(() => {})` 把失败吞掉之后：部门下拉从未展开 ⇒ 树节点选择器也从未解析 ⇒
**这两步什么都没发生**；而 `UI 新增提交成功` 照样 ✅，因为部门与角色本来就非必填——
"提交成功"对这两步的约束恰好是**零**。b81 N-8 立的正是这一族，本批把它从"写法"升级为"事实"：

```js
const pickFirstFromSelect = async (label, optionSelector) => { … 点 wrapper → 等 `.el-select-dropdown:visible`
  → 取首项文本 → 点它 → 回读该 form-item 的 textContent，判"首项文本必须出现在里面" }
```

四条新判据（`展开并选中首节点` / `选中值回显到表单` × 部门与角色），实测
`展开=true, 点击落地=true, 选项="Stepby科技"`、`选项="超级管理员"`、两条回显均 ✅。
**为什么必须有"回显"这一条**：`click()` 返回成功只证明事件派发了，不证明 `v-model` 变了。
EP 里"点了但不落 model"至少有三条真实路径——多选点回（再点一次是取消）、`is-disabled` 选项
（本仓角色选项按 `status==1 || scimRoleIds` 禁用，首项**可能**就是禁用项，所以选择器写成
`.el-select-dropdown__item:not(.is-disabled)`）、tree-select 的懒加载子层。
这三种情况下"提交成功"仍然全绿，只有回显能区分。

**(b) F3 备份下载：一条从未成立的前置条件。** 旧注释写着"下载属敏感操作，首启会弹「安全提示」
MessageBox——确认后请求才放行"，代码因此对 `.el-overlay-message-box .el-button--primary`
盲等 **8000ms**。两句事实把它证伪：`views/system/backup/index.vue:334-344 handleDownload` 直接调
`downloadBackup`，链路里没有确认步骤；而本仓的 `.el-overlay-message-box` 只由
`store/modules/user.ts:201 / 213 / 225`（强改密 / 初始口令 / 口令过期）在登录与 getInfo 时弹出。
⇒ 这 8 秒**每轮必然超时**，并每轮在点击失败台账里留下一条归不了因的 unrecovered——
如果按"允许表逐条带理由"的纪律走下去，下一步就是给它编一个理由登记掉。
改成按探测结果分支，两支都是**测量值**而不是字面量：2s 内出现才点它并判"落地 + 框计数归零"，
没出现就记 `下载链路无确认框（提示框仅来自登录期口令态） - 点击后 2s 内 .el-overlay-message-box 可见数=0`。

教训一句，比这两处本身更一般：**判据的前置条件如果在这套代码里根本不成立，它就不是"弱判据"，
而是每轮产出噪声的负资产**——它会逼着后来人给一个不可能发生的分支编登记理由。
所以"允许表加一条"之前必须先问"这个形状可能成立吗"；答案是不能时，正确动作是**改判据形状**。

## 13. 证据通道第三条自曝：匹配读全文，显示才截断

`click-failure-audit --gate` 第一次对 deep 那一路跑，打印出一对自相矛盾的行：

```text
❌ 未登记: deep|M81|click|.el-dialog:visible button:has-text("取 消"), … ×1
ℹ 登记了但本轮没出现: deep|M81|click|^\.el-dialog:visible button:has-text\("取 消"\), .*\.el-dialog__head
```

同一形状既"未登记"又"没出现"。回数据集看那一行的原文：`selector` 长度**恰好 120**（归一化上限），
`message` 长度**恰好 600**（`CLICK_MESSAGE_CAP`），而 `- element is not stable` 出现在**第 330 个字符**——
Playwright 的调用日志是先印 `waiting for locator('<那条 120 字符的选择器>')`、再印失败原因。
`aggregateShapes` 当时给人看的 `sample` 只截 160 字符，而 `entryMatches` 拿 `messageRe` 去比的**正是这 160 字符**。
⇒ 任何带 `messageRe` 的条目**结构上不可能**匹配成功；上一条登记里那句"messageRe 是窄匹配：
换成 `intercepts pointer events` 就不匹配"因此是**装饰性的**——它匹配不上的原因不是"窄"，是"读错了段"。

修法按 b83 反复用的那刀：**显示与匹配必须分叉**。`sample` 保持 160 给人读，
新增 `msgFull` 保留整段（采集侧本来就有 600 上限），`messageRe` 只比 `msgFull`。
自检加 ⑳/⑳b 一对双向（原因在 160 之后必须命中；原因确实不在正文里时条目必须不生效，
否则这条修法退化成"messageRe 一律放行"）⇒ `SYNTH_OK click-failure-audit 24 条双向`，
deep 那一路随即 `已登记 1 类 / 未登记 0 类 ⇒ 通过`。
顺带把两个"只能这样写"的口径写进 `entryMatches` 的 docblock：选择器超 120 字符会被截断，
所以条目**只能写前缀锚**；`messageRe` 读全文。

判据自身的纪律再加一条：**登记条目匹配不上，先怀疑判据读的是哪一段文本，再怀疑形状变了**。
本轮如果按字面提示去"更新条目正则"，就会把一条本来正确的窄匹配改宽——那才是真的把判据改掉。

## 14. 两类"分居两棵树"：落盘按 cwd 漂移，扫描面按名字枚举

AGENTS《测试门禁全景》② 立的是"判据脚本的**默认输入**必须从脚本位置反推本仓根"。
本批踩到的是它的两个没被覆盖的侧面。

**(a) 输出侧也按 cwd 落盘。** 实测证据是两处同时存在的双胞胎：

| 文件 | `stepby-vue/screenshots/` | `stepby-vue/tests/e2e/screenshots/` |
|---|---|---|
| `main-clickfails.json` | 有（02:13，full 轮） | **没有** |
| `_metrics_5xx_baseline.json` | 10-22 02:12 | 10-20 09:10 |

`click-failure-audit` / `endpoint-coverage` / `request-storm` 一律按**脚本位置**读后者
（`path.join(HERE, 'screenshots', …)`），而 `main.mjs` 的 `screenshotDir` 是
`path.resolve('screenshots')`——RUN-RECIPE §3 教的是 `cd tests/e2e && node main.mjs`，
本批多条命令又从仓根跑，于是**两种启动目录都合法**、各自的断面分居两棵树：
消费侧读不到主套件那一支（好在这一支 fail-closed，报 `[main] 数据集缺失` UNRUN），
而 F135 的 5xx 跨轮快照那一支**读到了旧断面的数字却毫无提示**。同族五处一并锚定脚本位置：
`capture-kit.createCaptureHub` 的 `shotDir` 默认值（那里 38-47 行注释写的正是 b73 轮 10 同一件事，
却只修了日志目录没修截图目录）、`deep-e2e` M83 的 `_tmp` 夹具目录、
`perf-throttle-check` 的 `perf-budget.json`、`validate-phone-redirect` 与 `diag-pages` 的仓根。

补一条常驻静态守卫 `src/utils/e2eCwdPath.guard.test.ts`（vitest 4 例）：扫描面 `tests/` 下 **85 个 `.mjs`**
（自证含 `e2e/e2e/run/runner.mjs` 与 `validate-phone-redirect.mjs`，`_tmp` / `screenshots` / `node_modules`
不进面，下限 40），真实树 `process.cwd()` **0 处**且逐文件做掩码长度不变式；
刀口活性用差异法——**每个**被扫文件末尾追加一条合成违规，命中数必须 +1（85/85 通过）；
反证一条：只在注释/字符串里出现 `process.cwd()` 必须 0 命中，且反证文本必须真含该关键字
（否则这条只是空跑，§测试门禁 ⑥）。边界也写清：`src/utils/*.guard.test.ts` 不扩，
因为 vitest 只有一种启动目录，且拿错根时 `collectMjs` 抛 `ENOENT` 而非返回空集——不存在"静默读旧树"这一支。
变异证伪实测：往 `diag-pages.mjs` 末尾追加 `process.cwd()` ⇒ `MUT_EXIT=1` 并点名该行，
还原后 `diff -q` 逐字节一致、复跑绿。

**(b) 断言扫描器仍然按名字枚举。** b82 的教训写的是"扫描器的目标面必须跟着用例的迁移面走"，
当时的修法是**再补一个目录**（`modules/`）。本批实测这一支仍然不完整：
`e2e/run/runner.mjs`、`fieldperm-smoke.mjs`、`mlevel-verify.mjs`、`page-state.mjs`、
`deep-verdict-diff.mjs` 五个文件里共 28 个记录点不在视野内（把它们显式 `--targets` 进去复扫是
0 处违规，所以这次没有漏掉缺陷，但"面不完整"这件事本身仍然是红的——补一个目录等于把下一次迁移
留给下一个人踩）。改成**由事实派生**：递归 `stepby-vue/tests/e2e`，凡出现记录族调用点
（`record|recordSoft|recordSkip` 后跟 `(`）的 `.mjs` 一律进面，此后用例迁到任何目录、改名、拆模块
都不需要再动本扫描器。三条反脆弱一律 fail-closed：e2e 目录缺失 / 采集面 `<6` 个文件 /
**已知记录点所在文件消失**（`main.mjs`、`deep-e2e.mjs`、`modules/actionBreadth.mjs`、
`modules/writeEndpointBreadth.mjs`），三条各自期望抛错并检查拒绝理由指向根因，
另配一条正控：合成树里那个"没在任何清单里出现过的目录"（`nested/newHome.mjs`）**必须**进面。
真树扫描面 7 → **11 个文件 / 合计 0 处**。变异证伪：往 `SKIP_DIRS` 加 `"nested"` ⇒
`--selftest EXIT=1`（先被下限那条拦住，红得比"双向对不上"更早，同样指向根因），还原后 `SYNTH_OK`。

**(c) 顺带把这条棘轮的载体补上。** `run-gates.py` 的 `assertscan` 原先**不带任何判定旗标**，
而本脚本的 plain 模式即使扫到恒真断言也 `return 0`（只打印）；`--baseline` 在全仓**没有任何载体**，
可 AGENTS 门禁表一直写着"断言棘轮 0，只许降"。这正是 §测试门禁 ⑨ 立的"只打提示、没有动作通道=没判"。
现在 run-gates 与 `ci.yml` 都跑 `--strict --baseline scripts/e2e-assertion-baseline.json`，
基线快照按新面重生成（11 文件 / 0 处，旧快照里还挂着没有记录点的 `collect-warnings.mjs`）。
配套一条：`--json` 时"扫描面"横幅改走 stderr——快照是靠 `--json > 文件` 重定向出来的，
stdout 多一行正文就等于把下次刷新写成坏 JSON。

**(d) 第三条同类：同一文档里的章节编号会重复，于是 `§编号` 这类引用无法确定指向。**
本批为配方文档写了新判据 `scripts/doc_heading_guard.py`（同一文件内 `^#{1,4} <编号>` 必须唯一，
围栏代码块里的伪标题不参与；6 组双向自检含"重号点名带两处行号"与"围栏外仍报"的对照组），
上线第一跑就抓回 **6 处**：`RUN-RECIPE.md` 的 `3.6`（第 282 行"轮7"与第 1997 行"SCIM 环境要求"）、
`3.7`（**三处**：第 299 行"轮8"、第 2011 行"分片与视觉回归"、第 2036 行"测试数据治理"）、
`3.8`（第 307 行与第 2100 行）、`3.50`（第 1815 行与第 1852 行"追记"）、`3.68`
（第 2987 行"理由登记表"与第 3048 行"已声明轮询清单"），以及 `deploy/README.md` 的 `3.4`
（第 139 行 SSO 与第 161 行"升级 / 停止"）。其中一处**已经指错**：
`main.mjs:18408` 那句"分片跑法见 RUN-RECIPE §3.7"指的是第 2011 行那个 3.7——两个同号标题里
挑错一个，读者会照着"轮8 的选择器教训"去做分片，而分片口径根本没在那一节里。
修法按工具自己打印的那句执行：**取当前最大号 +1 重编号并同步改引用**（79-84 六个新号，
`main.mjs` 引用改 `§3.80`；deploy/README 的第二处改回它本该有的 `3.5`），
不给旧号加字母后缀——`§3.6` 与 `§3.6b` 看起来仍像同一节，等于没修。
范围口径写进文件头：历史台账（`docs/optimization/quality-batch-*.md`）**不参与**——台账里的
`§N-x` / `§3.x` 是批次内部坐标，收口即冻结，改它的编号等于改写历史引用链。
第二条 R2（"引用了不存在的编号"）本批**刻意不做**并在 §15 登记为 N-31：一条 `§3.4` 可能指本文档、
也可能指 `AGENTS.md` / `deploy/README.md` / 某份台账的同名小节，判它必须先解析引用归属，
误报一片的结果是逼人删引用而不是补编号。

## 15. 本批新增 N 项

| 编号 | 内容 | 为什么不顺手做掉 |
|---|---|---|
| N-28 | deep-e2e M19 / M24 的 MessageBox 分支在本环境**从未执行**（导出直接产出下载，无二次确认框）。改动只保证"若出现则判三条"（落地 / 关闭 / 不再出现），没有证明该分支可达 | 需要一个真会弹确认框的夹具（导出配置项或 `[server].http_status_convention` 之外的环境），造夹具成本高于这一条判据的价值；先登记，禁止把它记成"已验证" |
| N-29 | 主套件 F3 新增的"登录期安全提示框：确认点击落地且框已关闭"这一支同样未在本环境执行（admin 口令非初始/过期态） | 需要把测试账号置成初始口令或过期口令态，会连锁影响登录链其余功能；与 N-28 同族，一并做 |
| N-30 | `tests/e2e/screenshots/_metrics_5xx_baseline.json` 已删除（它属于"按 cwd 漂移"之前的另一棵树，且对的是**已被替换过的后端进程**的累计计数器，跨进程比 delta 无意义）。下一轮 F135 走"首轮建立基线"分支 | 这是断面重建，不是判据改动；记录一次以免下一轮看到"首轮建立基线"以为是漏跑 |
| N-31 | `doc_heading_guard.py` 的 R2："引用了本文档里不存在的编号"——判据本身有价值（引用错编号与引用空编号同为"把人往不存在的地方支使"），但**必须先解析引用归属** | 一条 `§3.4` 可能指本文档、也可能指 `AGENTS.md` / `deploy/README.md` / 某份台账的同名小节；不做归属解析就判，误报一片的结局是逼人删引用而不是补编号（同"判据做窄不做宽"） |
| N-32 | `tenant-audit.mjs` 每跑一次就把 `docs/optimization/tenant-audit.{json,md}` 的 `generatedAt` 重写一遍 ⇒ **跑完门禁工作树必然变脏**（本批实测：`git status` 2 项、`--stat` 各 1 行、`scannedFiles` 等实质字段完全相同）。收口时只能二选一：提交一个零信息量的时间戳，或 `git checkout --` 还原 | 这不是判据错，而是**判据的输出形态**问题：留痕字段（何时扫的）与事实字段（扫出什么）写在同一份受版本控制的文件里，于是"跑过一次"这件事本身成了 diff。真正的修法要先定"这份报告是判据输入还是留痕"——是输入就该把时间戳移出（或对 `--gate` 只读不写），是留痕就该落 gitignore 路径。动它会让 `tenant-audit` 的基线对账口径一起变，属另立批次的影响面 |

## 16. 复验与基线（收口实测）

权威轮全部在**重建后的 exe + 重建后的 `frontend-dist`** 上跑，每段启动预检都打印
`✅ 产物新鲜且服务即产物`（§10 那条腿补齐之后才有的凭证）。

| 判据 | 本轮实测 | 断面（UTC） | 凭证 |
|---|---|---|---|
| deep-e2e 全量单轮 | 90 模块 / **✅1331 / ❌0 / SKIP 32** / 2894.3s / EXIT=0 | 16:12:35–17:00:55 | `_deep_b83_auth.log`（`.exit`=0） |
| 主套件全量单轮 | **1263 / ❌0 / 8 SKIP** / EXIT=0 | 18:27:40–18:57:53 | `_main_b83_full2.log`（`.exit`=0） |
| a11y 全站 | 56 路由 / **PASS=560 / FAIL=0** / EXIT=0 | 19:02:59 收尾 | `_a11y_b83.log`（逐路由求和 = 汇总行，先剔汇总再求和） |
| 后端 lib | **1600 passed / 1 ignored**（`running 1601`）；`integration_tests::` 子集 **311** | — | `_tmp_ct_b83.log` |
| governance / migration | **16** / **12**（独立 crate，`-p` 单跑） | — | `_tmp_cargo_pkg.log` |
| `cargo doc` | 0 警告，EXIT=0 | — | `_tmp_cargo_doc.log` |
| `cargo clippy -j 4 --all-targets -- -D warnings` | EXIT=0（先红一次：`error.rs:412` `collapsible_if` ⇒ 改 let-chain） | — | `_tmp_clippy2.log` |
| vitest 全量 | **107 文件 / 1299 例** / EXIT=0 | — | `_tmp_vitest_b83.log` |
| 后端日志审计 | 14355 条记录 / WARN 280 + ERROR 8；异常族扫描 **132 / 已登记 132 / 未登记 0** / 非 tracing 行 0 | 16:12–19:45 | `_tmp_bla_final.txt`（允许表 20 条） |
| 失败操作审计 | 窗口内操作 **1319** / 失败 **214** / 已登记 214 / 未登记 0 | 同上 | `_tmp_ola_final.txt`（允许表 87 条） |
| 点击落地审计 `--gate` | deep 9 条失败 / 1 条未被救回 / 3 类形状，**已登记 1 类、未登记 0 类**；main **0 / 0 / 0**；通道自证 `channelProbe.ok=true`（三通道各 +1） | 两轮各自断面 | `click-failure-audit --gate` EXIT=0 |

### 16.1 条数闭环：两个"1263"数值相同、成因不同

**先说取数口径**（错了这一步，下面三条结论全部不可信）：逐功能计数只取**实时判定行**
`✅ PASS / ⏭ SKIP / ❌ FAIL [功能N]`，**不得**取结尾汇总块里的 `  ✅ [功能N]`——两者同形，
一份日志里每条判据出现两次（`grep -c '\[功能117\]'` = 19 而判定记录只有 9 条：9 实时 + 9 汇总 + 1 耗时行）。
这与 §测试门禁 ⑧"汇总行与逐条目行同形，聚合前必须剔除"是同一条纪律，本批在配方里又踩到一次（见 §16.3）。

主套件三个断面的逐功能差（全部可对账，无残差）：

| 功能 | b82 六段求和 | b83 六段（不作数） | b83 单轮权威 | 归因 |
|---|---|---|---|---|
| F0 注册表自检 | 6 | 6 | **1** | 每段起一个进程、每段各跑一次 ⇒ 分段求和天然把它算 6 遍。单轮就是 1 条，**不是判据被删** |
| F3 备份恢复 | 6 | 6 | **7** | §12 新增"确认框分支/无确认框分支"二选一的落点凭证 |
| F52 用户全 UI 链 | 13 | 13 | **17** | §12 `pickFirstFromSelect` 的四处回显判据（部门/岗位/角色 + 一次集合对账） |
| F102 OAuth Provider | 10 | **4** | 10 | 六段轮 SEG5 的 ③b 真失败后**该功能余下 6 步被中止**（异常逸出，非判据改动） |
| F117 深链闸门 | 9 | **0** | 9 | 六段轮的分段边界我手抄成 `97-116,118-120`，把在册的 117 整族剔出跑批面 |
| 汇总（工具自打） | 189+222+340+223+139+150=**1263** | 六段合计 **1248** | **1263** | — |

⇒ **结论必须写成"巧合"而不是"零漂移"**：b83 单轮的 1263 与 b82 的 1263 相等，
是因为 −5（F0 的分段伪计）与 +5（F3/F52 新增判据）**正好抵消**。若只比总数就会得出
"本批一条判据也没加"，而实际加了 5 条、少算 5 条是取数口径造成的假象。
`_main_b83_all.log` 那轮 SEG5 `EXIT=1` 保留不删——它是 §16.2 那次真失败的凭证。

### 16.2 SEG5 那次 `❌` 是真缺陷，修法与 b79 同族

`F102 ③b 列表搜索命中新建行` 在 17:28:02 报红，同一轮 18:57:52 的单轮复跑变绿，
凭证从"无"变成 `轮询到落定 264ms`。根因与 b79 M87 toolbar 一模一样：
**新建后固定 `sleep(250)` + 采样一次**，落在"列表还没回来"的窗口里就误判 `rows=0`。
现在改成轮询到落定并把**落定耗时写进凭证**（`main.mjs:22353-22359`）——
不是放宽条件，是把"看一眼"换成"等到它一定成立或超时"。这一条同时说明：
`失败: 0` 的必要条件是"这条判据真的跑到了"，SEG5 的 4 条 vs 10 条就是被中止的那 6 条
（异常逸出会把所在功能后续步骤一并带走，而**汇总行只报失败数、不报中止数**）。

### 16.3 深测两轮 verdict 差集：13 条全部可归因，环境耦合为 0

```
A: _deep_b83_full2.log  逐条 1352（PASS 1320 / SKIP 32 / FAIL 0）
B: _deep_b83_auth.log   逐条 1363（PASS 1331 / SKIP 32 / FAIL 0）
⚠ 两轮逐条总数不等（1352 vs 1363）：判据集合发生过增删，差集口径仅适用于同产物同判据集
❌ 只在单轮出现 13 条
```

差集 13 条 = **仅 A 1 条**（`M32|并发操作: 快速点击不重复打开`——被本批拆成四条前置/落地/遮罩/对照组）
+ **仅 B 12 条**（M3×2 删除-取消落地与确认框关闭、M18×4 岗位/参数删除、M32×4 拆分后的四条、
M37×1 抽屉复原）。逐条都能指到本批 `deep-e2e.mjs` 的一次改名或新增，
**没有一条是"同一判据两轮结论不同"** ⇒ 本批不存在 §测试门禁 ④ 那类"结论由环境决定"的判据。
差集工具据此仍报 EXIT=1（总数不等即不作同产物对账的结论），这一条红是**判据在说自己不适用**，
不是缺陷——写在这里是为了下一批不必再猜。

`1363 − 1352 = 11`，等于"新增 12 − 拆走 1"；`1331 + 32 = 1363` 轮内自洽成立。

### 16.4 收口期又抓到的两条（同族：标签与事实不同源）

**(a) 基线文件里的批次号是硬编码的谎话。** `runner.mjs:163` 把 note 写成
`deep-e2e 全量实测（b82 由日志收紧：<日志名>）`，而这段文本是**工具**在收紧时写出去的——
代码不可能知道自己属于哪一批。于是本批用 `--update-skip-baseline-from=_deep_b83_auth.log`
收紧出来的基线署着"b82"，且**每收紧一次都要有人想起来改这行**，想不起来就一直说谎。
改成由实参派生：`deep-e2e 全量实测：由日志 <名> 收紧（基线 <原> → <新>）`，
基线缺失时打 `缺失` 而不是 `null`。收紧结果 `total` 未变（32→32，本来就在天花板上），
但 note 由工具重写、不再由人抄。`skip-ratchet-selftest` 18 条双向仍 EXIT=0。

**(b) `RUN-RECIPE §3.57.3` 自己犯了它记录的错。** 该节为"手抄分段边界会静默少跑 F117"立案，
论据写的是"b82 权威轮日志里 `[功能117]` 有 **19 条**"。19 是 `grep -c` 的**原始命中数**，
含 9 条汇总块与 1 条耗时行——判定记录实际 9 条。已按口径订正并写明正确取法
（`grep -cE '✅ PASS \[功能117\]'`）。立案的结论（边界必须由注册表派生）不受影响。

### 16.5 `recovery_gap` 的两条闸与它们的时序

`--strict-docs`（口径：引用悬挂必须逐条定性）EXIT=0、阻断 0 项；
`--gate --strict-docs` 在**提交前**报 `基线缺失 2`——指 `git rm` 掉的
`stepby-vue/tests/e2e/_run_e2e.py` / `update_docs.py` 已不在工作树、但仍不在 HEAD 基线里。
这是 §11 收口动作的**预期时序**（删除要先成为一次提交，基线才承认它们是"已删"），
提交后归零，不需要也不应该为此放宽判据。
### 16.6 全量门禁：54 PASS / 1 FAIL / 0 UNRUN，且逐条回数过

`python scripts/run-gates.py`（55 把，带 `STEPBY_BACKEND_LOG` / `STEPBY_BACKEND_SINCE|UNTIL` /
`STEPBY_OPER_SINCE|UNTIL` 六个环境变量 ⇒ 上一批那两个 `UNRUN` 这次是 **0**）：

```text
PASS 54 / FAIL 1 / UNRUN 0  （共 55，175s）
  ✘ FAIL  recover
```

**按前言 ⑧ 逐条回数**：日志里 `--- <name> EXIT=0 (` 共 **54** 行、非零 **1** 行，与汇总同源。
唯一的红是 `recover`（`--gate --strict-docs`），报的是 §11 那两条 `git rm`
（`_run_e2e.py` / `update_docs.py`）**尚未进入 HEAD 基线**——这正是 ⑧ 之外新立的一条收口顺序：
"未提交的删除会被判红，是这条闸的本意"（写进 `run-gates.py:136-139` 的注释），
提交后复跑即归零，**不得**为了让汇总好看而先把删除留到下一批。
**三仓提交后复跑同一条命令 ⇒ `PASS 55 / FAIL 0 / UNRUN 0`（176s，`_tmp_gates_b83_final.txt`）**，
`recover` 那一行随之转绿且**没有改过它任何判据**——这条红/绿的差别只由"删除是否已成提交"决定，
正是 §17 那句"核对必须排在提交之后"的同一件事。

分段跑法（前台阻塞，两段各自不超过工具 10 分钟上限）：
先 `--only fmt --only clippy --only libtest --only migtest --only vitest --only vuetsc --only eslint`
（EXIT=0，逐条 `EXIT=` 全零；`libtest` 105.9s 真跑并打印 `running 1601 tests` / `1600 passed; 1 ignored`，
`vitest` 打印 `107 passed` / `1299 passed`），再跑全量。
**一条取证纪律的自曝**：`clippy EXIT=0 (1.5s)` 且日志里 `Checking` 行为 **0**——本批最后一次
Rust 改动（`error.rs` 的 let-chain）之后 cargo 缓存是新鲜的，所以这是"缓存复用后的合法绿"，
不是"没跑"。但"看 `Checking` 行判 clippy 真跑"这条经验在缓存命中时会**误判成假**，
正确的判据是"`libtest` 同批真跑（105.9s ⇒ 编译已完成）+ clippy 无 `warning:`/`error[` 行"；
把这一条写在这里，是因为下一批照抄"没有 Checking = 没跑"就会重做一遍无用的全量清理。

## 17. 悬挂提交核对（本批按"三路取证"再做一遍）

工具与命令：`git fsck --no-reflogs --unreachable --dangling`（根仓 / `stepby-axum` / `stepby-vue`）、
`git stash list`、逐条 `git diff HEAD <对象>`。

| 仓 | 不可达对象 | 结论 |
|---|---|---|
| 根仓 `D:\Projects\stepby` | **0** | 无悬挂 |
| `stepby-axum` | **0** | 无悬挂 |
| `stepby-vue` | 收口前 **179**（79 blob / 82 tree / **18 commit**）→ 本批三次提交之后复测 **216**（99 blob / 97 tree / **20 commit**） | 20 条 commit 全是 **lint-staged 备份对**（10 对 `WIP on main:` + `index on main:`），不是工作提交；**增量 2 条正是本批提交自己造的备份** |

四条判据合起来才允许写"无需合并"：

1. **父提交全部在册**：20 条的父分别是 `1a88fbe / 3802c90 / 71807e7 / 32e31f2 / 3592eaf / 02003cd /
   466a253 / 809ea13 / `1df22b7`（本批新增那一对）`，逐条 `git merge-base --is-ancestor <c>^1 HEAD`
   实测 **20 / 20 父提交可达**，而备份点本身按 `fsck` 的定义不可达 ⇒ 备份的是"那次提交**当时**
   的工作树快照"，不是任何一条未合并的分支。
2. **文件级零丢失（这条必须在提交之后重做一遍）**：对每条备份做
   `comm -23 <(git ls-tree -r --name-only <c>) <(git ls-tree -r --name-only HEAD)`。
   收口**前**测得 18 条全为空；提交 `5481dc5` **后**再测，`stepby-vue` 的不可达对象变成
   **20 条 commit / 99 blob / 97 tree**（新增的那一对正是这次提交自己的 lint-staged 备份，
   父为 `1df22b7`），而旧 18 条里有 2 条路径落进差集——`tests/e2e/_run_e2e.py` 与
   `tests/e2e/update_docs.py`，**正是 §11 那次 `git rm`**。⇒ "零丢失"这句话只能对
   **当前 HEAD** 说，且差集必须逐条归因：一个自己刚做的删除会让同一把尺子给出相反读法
   （"备份里有、HEAD 里没有"既可能是丢活，也可能是删对了）。
   这一条比"看 diff 大小"强得多：`git diff --shortstat HEAD <c>` 显示 1000–8000 行，
   全是"备份是旧写法"的方向，单看这个数字既不能证明丢、也不能证明没丢。
3. **最新两对经逐行定性**：10-21 17:23 的 `WIP/index on main: 32e31f2` 相对 HEAD 只有 6 文件 /
   +25 −45，`git diff -w` 后仍剩 19 行插删，逐行看**全部是 prettier 换行与 Markdown 分隔行**
   （`|---|---|` ← 对齐式分隔行、模板串折行、JSON 数组换行、`No newline at end of file`）
   ⇒ 备份里存的是"格式化之前"，HEAD 里是同一段内容的"格式化之后"。
   本批提交产生的那一对（`e071853`）同形：相对 HEAD 20 文件 / +122 −270，
   差集集中在 `xlsx-fixture.mjs` / `perf-throttle-check.mjs` 等**刚被 prettier 重排**的文件，
   且**没有任何文件只存在于备份里**。
4. **`git stash list` 为空** ⇒ 这些不是人留下的待办暂存，没有"等着被 pop"的工作。

⇒ **不合并、不 cherry-pick**；对象留在 `.git` 里由 git 自己的 gc 策略处置。
本批新增的三条口径写在这里以免下一批重新推一遍：
**① 判"悬挂提交"的路径集合差必须做**，只看 diff 行数会把"旧写法"误读成"丢了活"；
**② 核对必须排在提交之后**——提交自己会再造一对备份，而本批的 `git rm` 会让上一轮的
"差集为空"结论在下一轮变成"差集为二"，两句都是真的，只是断面不同；
**③ `git fsck` 的分类计数（blob / tree / commit）要先出来**——216 个对象里只有 20 个 commit，
其余是这 20 个 commit 自带的树与叶，不构成独立问题。
