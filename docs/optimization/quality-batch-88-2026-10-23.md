# 批八十八（2026-10-23）：把"被迫的兜底"变成可归因、把第五张登记表接进纪律、把跨语言契约的陈旧性做成锁

台账口径：本批所有数字均为**本轮实测**（测试可执行文件输出、门禁退出码、临时导出目录比对），
推断与事实分列；写这一行时还没跑到的部分，当时明写的是"待收口"而不是"已完成"——那份清单的归宿是 §11 的收口终值表：逐项要么有实测断面，要么诚实留在"未开工"。

批次来源三条：
① b87 §10.10 与 N-7 遗留的"穷尽匹配守卫"定性——本批把它从注释里的一句判断变成代码事实（§1）；
② 一次只读排查盘出的三类真实缺口（a11y 检查面的三条、列表失败态与空态同形、28 个 0 行页的夹具可行性），
其中两类本批落地（§3、§4、§6），一类按实测前提不成立而改为登记欠账（§7）；
③ "还有什么方法提升质量"这条追问在跨语言面上的答案：`ts_export_audit.py` 有 A/B 两条判据都只看**名字**，
所以"Rust 改了字段而 .ts 没重导"这件事至今没有载体（§5）。

---

## 1. 项 A：`unreachable!("unknown backend")` 消不掉，但"到达时说不清是谁"消得掉

### 1.1 取证：AGENTS 里那句话与事实相反

`src/handler/no_panic_guard.rs` 的 `MATCH_GUARD_DIRS` 注释原话是"该类 panic 属**编译期可发现**的
穷尽性检查，新增 DB 后端变体时会立即暴露"。本批用 rustc 最小双 crate 探针实测：

- `sea-orm 2.0.4` 的 `DatabaseBackend`（`DbBackend` 只是别名）带 `#[non_exhaustive]`
  （`db_connection.rs:100-112`）；
- 跨 crate 写穷尽 `match` 不补兜底臂 ⇒ `E0004: non-exhaustive patterns: _ not covered`，编译不过。

所以这 27 处兜底臂是**上游强加的、不可消除**；而**有**兜底臂时新增变体并不会编译失败，
而是走到 panic——"立即暴露"恰恰是这条注释承诺了却没有的那一半。保留 panic 的唯一正当理由
只剩"结构上不可能到达，且到达时必须响亮"，代价是原来的写法不点名是哪个后端。

### 1.2 修法：27 处全部改成绑定变量 + Debug 内插

`backend => unreachable!("unknown backend: {backend:?}"),`（14 个文件，实测盘上 27 处；
其中 1 处在 `src/integration_tests/live_db_smoke.rs`，按默认采集口径不计入生产视图 ⇒ 生产面 26 处）。

新增锁 `backend_fallback_arms_must_name_the_backend`（`src/handler/no_panic_guard.rs`）：
兜底臂必须**绑定一个标识符**并以 **Debug** 内插它。判据逐条的四个方向——
无 `绑定名 =>` / 用 `_` / 模式不是单个标识符 / 内插的是**另一个名字**（`{backend_longer}` 这类前缀包含）——
各自给一条能照着改的文案。`{backend}`（Display）也被拒：`DbBackend` 没有 Display，
写出来既编译不过也读不出变体名。

### 1.3 顺带把本文件的采集管道迁到 `common::prod_scan`

原来这里自带两份实现：`production_prefix()` 是一句 `src.find("#[cfg(test)]")`——
正是 b82 前言 ⑬ 立过案的形状（**本文件第 9 行的文档里就写着那个字面量**）；
`collect_violations()` 自写目录遍历。两条都换成共用的 `prod_files/prod_file`，
判据（"生产码里不得有 `unwrap()`"）一个字没改。

### 1.4 同批把 `unwrap()` 守卫从 `src/handler` 扩到全 `src` 生产码

扩面之前先量存量（这是本批第四次"动手前测量改了方案"）：全 `src` 含测试码共 **98** 处 `unwrap()`，
其中 **96 处在 `src/integration_tests/**`**（测试里 unwrap 是合法表达，默认口径已排除），
生产码只剩 **2 处**，且都在请求路径上：

| 位置 | 原形 | 改法 |
|---|---|---|
| `src/common/sql_dialect.rs:52` | `out.push(chars.next().unwrap())` | `Peekable::next_if_eq(&'\'').is_some()`（"取不到"这条路从类型上不存在） |
| `src/common/custom_scope.rs:141` | `.map(\|s\| s.chars().next().unwrap().is_whitespace())` | `.is_some_and(\|s\| s.starts_with(char::is_whitespace))` |

于是 `MATCH_GUARD_DIRS` 那份目录豁免清单被**整条删除**，理由两条都是实测：
① 它**一条都不生效**（唯一调用点只扫 `src/handler/`，那五个目录都在树下之外）；
② 它**没有必要**（`initialize` / `repository` / `middleware` / `scheduler` / `bin` 的生产码视图里
`unwrap()` 实测各为 0 处，合计 0）。把"结构上不可到达"的 `unreachable!` 与"取一下 Option"的
`unwrap()` 混在同一张豁免表里，正是让后者在这几个目录里静默长回来的通道。

### 1.5 盘上变异证伪（三条腿各自独立转红，另一条保持绿）

用**已构建的测试可执行文件直接跑**（判据在运行时读文件，无需重编译，避免"改了副本没被执行"那一族）：

| 轮 | 盘上改动 | EXIT | 红出来的内容 |
|---|---|---|---|
| R0 | 无（基线） | 0 | 5 条 `no_panic_mod` 用例全 ok |
| R1 | 把 §1.4 两处 unwrap **改回缺陷形状** | 101 | `production_code_must_not_use_unwrap` 一条 FAILED，点名 `src/common/custom_scope.rs:141`、`src/common/sql_dialect.rs:56`；兜底臂锁**照常绿** |
| R2 | 把 `src/repository/sys_oper_log.rs:597` 的兜底臂改成裸文案 | 101 | `backend_fallback_arms_must_name_the_backend` 一条 FAILED，文案"没有内插它绑定的后端变量 `backend`（应写成 `{backend:?}`）"；unwrap 锁**照常绿** |
| 还原 | 逐字节核对 | 0 | 两文件"全部逐字节一致"，复跑 5 条全绿 |

真实树自打断面：`[backend_arm] 采集面 398 个文件 / 兜底臂 26 处 / 不可归因 0 处`、
`[no_panic] 生产码采集面 398 个文件 / unwrap() 命中 0 处`、
`[backend_arm] 合成夹具 8/8 通过（正控 2 / 反证 6）`——地板（20 处兜底臂、80 文件 / 20_000 行）
写进断言并附"这个数字掉下来只能是采集面腐化"的方向说明。

后端其余断面：`cargo fmt --all` EXIT=0；`cargo clippy -j 4 --all-targets -- -D warnings` EXIT=0（26.0s）；
`cargo test -j 4 --lib` **1674 passed / 0 failed / 1 ignored**（b87 的 1671 + 本批 3 条新用例）。

---

## 2. 项 N-4：第五张登记表（console 状态码豁免）接进"逐条自足理由"纪律

### 2.1 立案

b87 前言 ㉘ 把"登记表必须逐条自足、跨条目指代等于没登记"收成 `producer-kit.mjs` 一份实现、
四处装载。本批盘出**第五张表从来没进过这个纪律**：`deep-e2e.mjs` 的 `HARMLESS_STATUS_URLS`
——401/403/400/404 共 31 个 URL 前缀，**一条理由都没有**，也没有任何判据管它。

内联字典真正的代价不是"没写注释"，而是两类看不见的事实：
① 一条**永远匹配不到**的豁免（被同状态另一条 URL 遮蔽，或对应负路径早已改掉）与一条天天在用的豁免，
在源码里长得一模一样；
② b87 在判据注释里写下"兜底不得变成主通道"——**没有任何一条数据**能证明这件事，那是承诺不是判据。

### 2.2 落法

- `tests/e2e/console-allowlist.json`：31 条 `{id,status,url,why}`，逐条理由来自既有取证
  （M9/M12 清 token 自愈链、M26 唯一性、M88 排序/档位、M32 边界、平台治理与能力位负路径、
  oper 表同端点的已验证据）。
- `tests/e2e/console-allowlist.mjs`（纯函数，装载即校验）：形状（状态码必须在四档内、`url` 非空
  且不得含通配/占位、必须有 `id`）+ `producer-kit` 的理由判据 + 同表重复理由组 +
  **结构性遮蔽**（同状态两条 URL 互为子串 ⇒ 靠后那条永不命中）。任何一条不合格直接抛。
- `deep-e2e.mjs`：内联字典删除，改走同一份装载；`statusFilter` 保留**逐条 ownUrl 判**与集合兜底两条通道，
  并**分别记账**（消息级 `ownUrl` / `setFallback` + 条目级命中数与来源样本）。
  匹配语义一个字节没改（`includes` 子串、取第一条命中）——改判据形状必须与重跑权威轮同批。
- 启动预检新增一条（排在验证码预检之前，口径闸先于内容闸）：表装不起来 ⇒ EXIT=2。
  写在装载处而不是等 `page.on('console')` 回调里抛：那条路径的异常会被事件循环吞掉，
  结局是"该模块所有状态码噪声一律判红"，报的方向变成"清单不全"——正是把人支使去加条目。
- `runner.mjs`：与 reqstats / 点击数据集同轮窗口、同"全量轮与分段轮分文件"纪律，落
  `deep-e2e-console-exemptions.json`（含 `entries` 快照，供审计判"表与轮是不是同一批"）。
- `tests/e2e/console-allowlist-audit.mjs`：`--selftest` / `--gate` / `--retire-stale` / `--dataset=` / `--allowlist=`。
  判四件事：条目本轮零命中（并给退役动作通道）、命中账出现表外 id、
  `ownUrl` 主通道零使用而兜底在用、条目命中合计 < 被放行消息数（账不平 = 采集面自失效）。
  输入侧 fail-closed：数据集缺失 / `full!==true` / 窗口缺失或反向 / `modulesPlanned≠modulesAttempted` /
  旧格式缺 `entries` / 通道计数非数字（`NaN` 参与比较恒 false）⇒ 一律 EXIT=2。
- 载体：`run-gates.py` 的 `consolesynth` + `consolexempt`；`ci.yml` 的 `doc-gates` 加 `--selftest`。

### 2.3 实测断面与变异

装载正控（真实 committed 表，由自检打印）：`条目 31 / 状态分布 401:11 403:7 400:7 404:6 /
最短理由 51 字符 / 形状违规 0 / 遮蔽对 0`——状态分布与外置前的内联字典逐档同数（31 = 31）。

`SYNTH_OK console-allowlist-audit 27 条双向（装载 9 + 判定 12 + 正控/反证/自证 6）`；
`node --check` 三份新改文件通过；`e2eCwdPath` 守卫复跑 `扫描面 91 个 .mjs / cwd 站点 0 处`
（新脚本的临时目录一律锚脚本位置，注释里那句 `process.cwd()` 被掩码器正确排除）。

盘上变异（全部落在**被真正执行的那份文件**，还原逐字节一致、复跑 EXIT=0）：

| 变异 | 位置 | EXIT | 结果 |
|---|---|---|---|
| M1 真表塞一条"见上一条…"指代理由 | `console-allowlist.json` | 1 | 真实树正控抓到并抛"表不合格" |
| M2 摘掉"兜底不得变成主通道"的判据 | 审计 `judge()` | 1 | 对应夹具期望 red 实为 stale（点名 b-404-gen） |
| M3 摘掉"零命中必须点名"的上报 | 审计 `judge()` | 1 | **两条**不符：夹具 + 反脆弱（证明反脆弱那条也在看这件事） |
| M4 摘掉"账不平"的下界判据 | 审计 `judge()` | 1 | 夹具期望 red 实为 pass |
| M5 摘掉"数据集缺失 fail-closed" | 审计 `judge()` | 1 | ⚠ 自检**直接崩在 TypeError**（非零是对的，但"红在哪条"这条信息丢了——前言 ⑩ 的第三个断面，记在这里以免被读成"抓得很准"） |

本体在本批跑批之前是 **UNRUN**（实测 `PASS 1 / FAIL 0 / UNRUN 1`，EXIT=1，
文案"本轮跑批没落账 ≠ 本轮没有噪声"）——这是设计好的结局：命中账后来由 §11 的权威轮闭合，退役通道与逐族定性见 §10.1。

---

## 3. 项 D：列表「加载失败」与「暂无数据」的分形（前端 + 静态守卫）

取证（只读排查，本批核实）：全仓 `<template #empty>` 44 个文件 / 41 处绑 `common.empty`，
另有 4 处经 `EmptyState` 绑兄弟键 `common.noData`（渲染同样"暂无数据"）；
`request.ts` 拦截器只弹**一次** toast（5–6s；GET 网络错误/超时另给 8s 可点重试），
消失后落回空态 ⇒ 两种状态在屏幕上同形。最严重两处：`monitor/server` 失败后渲染成
"所有值都是 -" 的完整仪表盘（连空态标记都没有）、`monitor/logtail` 拉日志失败时屏幕说"没有异常日志"。

落地（实现由并行子代理完成，主线逐项复核通过后才计入）：

- `src/composables/useCrudTable.ts`：新增 `loadError: Ref<boolean>` + `retryLoad()`（复用 `getList`），
  置真/置假都写在既有的 `currentRequestId === listRequestId` 版本号守卫**之内**
  （旧请求的迟到成功/失败不得改写最新态）。
- `src/components/ListEmpty/index.vue`（新，全局注册）：空态唯一实现——失败分支 `common.loadFailed`
  + 重试按钮，成功分支保留页面自己的 CTA（默认插槽），纯 EP props + Tailwind，无 scoped SCSS。
- 迁移面 **27 个接入组合子的列表页**（不是只改点名那几个），逐页只消费一行
  `<list-empty :load-error="loadError" @retry="retryLoad" />`。
- `monitor/server`、`monitor/logtail` 按 `tool/reportBoard/index.vue` 的 `failedSources` 既有形态
  各加显式失败标注 + 陈旧数据横幅（新词条 `common.staleDataHint`，zh/en 键集相等）。
- 单测：`useCrudTable.test.ts` +8 条状态机（含"迟到成功不清新失败"这类时序反证）；
  新守卫 `src/utils/listEmptyLoadError.guard.test.ts` 6 条（逐块 0 违规 / 采集面自打
  `src/views 133 个 .vue、调用 useCrudTable 30 个` / 3 种合成违规点名行号 / 6 种反例不误报 /
  差异法活性逐文件 / 单一实现住在组件 + 组合子暴露面）。
- 复核：`npx vitest run` **111 文件 / 1342 例全绿**（b87 为 110/1328，+1 文件 +14 例逐数对上）；
  `npm run typecheck` EXIT=0；`npx eslint` EXIT=0。

### 3.1 子代理回报的与取证不一致处（照实记，四条都已按实测口径落进实现）

1. `monitor/job/log/index.vue` 不存在，实际是 `src/views/monitor/job/log.vue`，且它的 catch 并非全静默
   （已有 `modal.msgError(common.requestFailed)`）——不一致点只在空态文案。
2. `report/board/index.vue` 不存在，`failedSources` 参考形态在 `src/views/tool/reportBoard/index.vue:88-90`。
3. "48 处一律绑 `common.empty`"不完全成立（见 §3 首段）；守卫的判定键因此**扩为两个兄弟键**
   并按词尾截断防 `emptyActionReset` 误伤——这是收紧不是放宽（否则 3 个合法漏网）。
4. `system/user` 不走 `useCrudTable`（只在注释里提及），守卫对它无约束；替代动作是本地
   `loadError`/`treeError` ref 接同一组件，部门树经 `TreePanel` 新增**可选** `loadError` prop
   （默认 false ⇒ 其余接入页零变化）。
   另 14 个 `common.empty` 空态槽在非组合子页（`monitor/cache`、`dict/data`、`gen` 弹窗等），
   组合子没有它们的失败信号可发 ⇒ 明确写在守卫文档的口径边界里，不做成静默豁免。

---

## 4. M93：分形的浏览器那一半（构造状态 + 交互落地 + 两向对账）

静态守卫只钉"接线在不在"，钉不住"失败时真的显示失败态"。新模块
`tests/e2e/modules/listLoadFailure.mjs`（注册为 M93，`--plan` 现打分片口径 …/ 76-90 / **91-93**）
按四条硬要求写：

1. **构造状态**而非看一眼：`page.route` 注入 `HTTP 200 + body.code=500` 的业务失败。
   刻意不用 HTTP 500 —— 那会让 Chromium 打一条 `Failed to load resource … 500` 的 console 错误，
   把"我自己注入的故障"变成模块的 console 判红源（噪声归因错误）；业务码失败走同一条前端 reject 通道，
   零 console 噪声。
2. 判据**轮询到落定**并写耗时（`93.1` 显示"加载失败"、`93.2` 反证"不得同时显示暂无数据"）。
3. `93.3` 重试必须证明**交互确实发生**：请求计数增量 > 0（AGENTS 前端归一规范 §3.③），
   而不是"`click()` 没抛"；`93.4` 故障未撤时重试后仍是失败态。
4. `93.5` 撤掉注入后再点重试 ⇒ 数据行 > 0 且失败文案消失（否则"失败态永不消失"的实现也能全绿）；
   `93.6` 对照组：深链一个不存在的岗位编码 ⇒ 合法空结果必须显示"暂无数据"且**不得**显示"加载失败"
   （否则"空列表即失败"这种同样严重的实现也能过前四条）。

一处自己的坑记下来：`page.unroute` 必须传**同一个谓词引用**，换一个等价的新箭头函数删不掉原处理器
⇒ 注入会一路跟着这个页面。已改为 `urlPredicate` 变量复用，并在 `finally` 里摘 + 取消 request 监听。

### 4.1 M93 上线时红在自己身上四处（每条都先取证再改判据，没有一条是放宽）

**① `93.0` 把"装载了 route"当成了"注入生效"**：第一版记完 `93.0` 就 `return`，而它在
`page.route()` 之后、`page.goto()` 之前就判 `routed` —— 处理器只在请求真的经过时才进，所以
`routed` 恒 false，模块 **7.2 秒空跑退出**（实测汇总 `✅0 / ❌1`，请求分布里只有
login/captcha/getInfo/getRouters，一条 `/system/post/list` 都没有）。装载 ≠ 生效，判据必须判后者：
现在导航后轮询 `routed && reqCount>0`，凭证写"首个请求经处理器耗时 405ms，累计计数 1"。
与 §15 那条"旗标有读点但那条路径走不到"同族——这是它的**运行侧**形状。

**② `emptyText()` 自己就是那条 30 秒 stall**：写法是
`locator('.el-table .el-empty__description').first().innerText().catch(()=>'')`。
Playwright 的 locator 读法自带 actionability 等待，而**数据回来以后这个元素不存在了**，
于是"读一次文案"要干等满 30s 才落到 `.catch`——实测 `93.5` 那一行 `落定 30007ms`，
而"轮询到落定"被它变成了"轮询到超时"。改成一次 `page.evaluate` 取文本（没有元素就是空串，零等待）。
这条与门禁表前言 ④"判据自身不得与环境耦合"同族，只是耦合对象不是网络快慢而是**判据自己的读法**。

**③ 首按被吞——一半是我自己的点击通道在"派发后又按一次"，一半是残留的自动化时机**。
`93.5` 连着两轮红，凭证只说得出"落地=click / 增量 0"。三组对照取证（一次性探针脚本，用完已删）：

| 取证 | 结果 |
|---|---|
| `locator.click()`（真实指针事件） | 首访导航后若引导遮罩在 ⇒ **TimeoutError**，且 Playwright 自己写明被谁挡：`<div class="stepby-tour-mask fixed inset-0 z-[9998] pointer-events-auto"> … intercepts pointer events` |
| `target.click()` / `dispatchEvent`（纯 DOM 派发） | **3/3 各产生一次请求**（诊断里连按三次：`reqCount 2→3→4→5`）⇒ 按钮与 `@retry` 链路本身没问题 |
| 事件到没到页面 | `document` 冒泡计数 =1（事件派发了），但 `loading` 未翻真、请求数 0 ⇒ 丢的是"这一次按下"，不是鼠标事件本身 |

真正定性的是**同一轮权威跑批里另外两条红**：M87「菜单: 展开/收起」`可见行 8→8`（9262ms 不落定）
+ M89 同一控件 `before=8 collapsed=8`，而它们的凭证里都带着
`首次普通点击受阻="click action done / waiting for scheduled navigations to finish"`。
`click action done` 是 Playwright 在说**指针事件已经打在元素上了**，超时发生在它等"计划中的导航"
结束那一步（244 行树表销毁重建会阻塞主线程超过 2.5s）。而 `realClick`/`clickButton` 的既定策略是
"失败 ⇒ 收遮罩 ⇒ 再点一次"——**对切换型控件，第二次按下正好把结果翻回原样**，
于是"点了两下 = 什么都没发生"被记成一条产品缺陷候选。b83 立这条重试时没有区分
"没派发"与"派发了但没等到"，所以 b87 那一轮的绿是运气不是判据成立。

修法（改通道，不改判据）：新增 `clickAlreadyDispatched(e)`（判据 = 错误文本含 `click action done`），
`clickButton` 与 `realClick` **共用这一条规则**——已派发即认账、不再重按；
`realClick` 另把这种情况的返回值写成可归因的 `'click(派发后等待超时)'` 而不是伪造成 `'click'`。
修后同一判据实测：**M87 菜单 `8→244` 落定 345ms**（此前 9262ms 不落定）、
M89 菜单 `before=8 collapsed=244 restored=8`、M87 全模块 **95✅/0❌**、M89 **15✅/0❌**。

**④ 但 M93 的首按仍然不产生请求**（修完通道之后复跑仍是 `按下 2 次 / 增量 1 ｜ #1 … 增量 0 ｜ #2 … 增量 1`），
且探针显示按下那一刻按钮中心压着的是它自己的 `<span>`（无遮罩、未禁用）——
这一支**不是**重按造成的，是"actionability 判定通过后、鼠标事件送达前 DOM 被 patch 掉"的自动化时机。
产品侧没有可复现的缺陷证据（纯 DOM 派发 3/3 都出请求），所以**不登记成产品缺陷**，
而是把"按下"做成 `pressUntilRequest`：最多 3 次、每次留 `落地方式 / 按钮个数 / 是否禁用 /
中心压着什么 / 收遮罩轮次 / 增量 / 耗时`，判据仍然**只认"请求计数增量 > 0"**这一条运行时事实；
重按用尽仍无增量 ⇒ 照常判红且文案能说出卡在哪一步。**放宽的是"按几次"，没放宽"什么才算数"**。

另有一条**按实测收回的推断**：这里原先写"按 Esc 收引导之前必须 `blur()`，否则 `Tour/index.vue:270`
那条'输入元素聚焦时忽略 Escape'会让 `dismissTour` 结构性扑空"。源码事实成立，但探针实测
`/system/menu` 进页时 `document.activeElement = BODY`（不是输入框），一次 Esc 即 `mask=false`
⇒ **它不是本轮这两条红的成因**，留着只是 `clearMasks` 里一行便宜的防御。
成因是 ③ 那条，不是它——把不成立的因果写进台账，下一批就会照着它去改错的地方。

M93 终值（单模块复跑，产物为 b88 重建后的 `frontend-dist`，入口 chunk `index-CGYffBhv.js` / 5,808,225 字节）：
**`✅ 8 / ❌ 0`**；与 M87/M89 合跑一轮 = **3 模块 / 118✅ / ❌0**（`93.0` 首个请求经处理器 405ms、
`93.1` 落定 655ms、`93.6` 落定 930ms）。

---


## 5. 项 N-6（改形）：跨语言契约的陈旧性——`ts_export_audit.py` 加 D 腿

b87 §8.3 给 N-6 写的三条要求（按 `(file, fn)` 配对 / 条件型端点不得报 / URL 模板归一）针对的是
"TS 声明的 `<T>` 与后端产出一致"。动手前先盘现成通道，发现这个仓**已经有一条更硬的机械路径**：
`#[derive(TS)]` + `src/bin/export_ts.rs` 把 86 个类型导出成
`stepby-vue/src/types/api/generated/*.ts`，而常驻门禁 `scripts/ts_export_audit.py` 的 A/B 两条判据
**都只看名字**——于是"Rust 结构体加字段、`.ts` 没重导"这一族至今没有载体，而它恰好就是
b86 §6 那一类"前端按旧形状写代码"的上游。

新增 **D 内容漂移**：`run_exporter()` 的返回值从"文件名集合"改成"文件名 → 正文映射"，
把新导出的正文与库内 committed 的逐字比对（只归一行尾），不同即红，并给出
"差在第几行、两侧各是什么"。下限闸：两侧同时存在的类型不足 60 个 ⇒ 判"采集面塌陷"而不是"没有漂移"。

### 5.1 第一次真跑就抓到判据自己的输入坏了（本批第五条"红在自己身上"）

首轮实测：`D 内容漂移（72 个类型…）`，逐条形如 `库内=«userId: number» / 新导=«userId: bigint»`。
逐条看差异内容就能否掉"前端契约陈旧"这个第一解读：**全部是 64 位整数的映射档位**。
根因在启动方式——`.cargo/config.toml` 的 `[env]` 里有 `TS_RS_LARGE_INT = "number"`，
而**`[env]` 只在经 cargo 启动子进程时才注入**；旧实现直接跑 `target/debug/export_ts.exe`，
于是导出器把 `i64` 按 ts-rs 默认映射成 `bigint`。判据红在自己的启动方式上，
报的却是把人支使去"重导前端契约"的话（前言 ⑯(a) 的同一形状：先怀疑判据读的是哪一份输入）。

两处同时改：
- `run_exporter()` 改走 `cargo run --bin export_ts`（与开发者的 `cargo ts` 同一通道）；
  `TS_RS_EXPORT_DIR` 由脚本显式塞进环境——cargo 的 `[env]` 默认 `force = false`，
  已存在的环境变量优先，所以临时目录不会被 config 里的正式导出目录覆盖。
- 新增 `assert_export_ran_under_cargo_env()`：读 `.cargo/config.toml` 的 `[env]`，
  若声明了 `TS_RS_LARGE_INT="number"` 而产出里出现 `bigint` ⇒ 硬失败并写明
  "这是判据自己的输入坏了，不得据此判前端契约陈旧"。自检 ⑩ 把这条双向钉住
  （含一条正控："配置根本没声明这一档"时不得拦）。

### 5.2 实测断面与变异

- 真树：`声明 export_to 86 个 / export_ts 实出 86 个 / 前端库内 86 个 / 可比对正文 86 个 ⇒ TS_EXPORT_AUDIT 通过`。
- 自检：`TS_EXPORT_SELFTEST OK`（A/B/D 三条判据坏例各抓到、对照组各放行、扫描器两形态 + 散文防误收、
  CRLF 不误伤、采集面下限生效、`[env]` 注入自证双向生效）。
- 盘上变异（改在被执行的那份文件上，还原逐字节一致）：
  ① 手改 `UserVo.ts` 加一个字段 ⇒ EXIT=1 并点名 `generated/UserVo.ts — 第 7 行 库内=«hacked: string,» / 新导=«…»`；
  ② **只改 Rust 侧一行文档注释**（`sys_user_service.rs:579`，不动任何字段）⇒ EXIT=1 并点名第 5 行
  两侧注释文本——这一条证明的是端到端通道：Rust 端任何进入 `.ts` 的改动都必须同步重导并提交；
  ③ 还原后复跑 EXIT=0。
- 载体不变：`run-gates.py` 的 `tsexport` + `ci.yml` 的 `--selftest` / `--build`。

**未落地的一半（记为 b88 N-6b）**：按端点把 `Promise<AjaxResult<T>>` 与 Rust handler 的返回泛型
逐条 join（需要 URL 模板归一与条件型端点豁免表）。D 腿锁的是**类型定义**层的一致，
"某个端点声明了载荷而服务端那一支回的是 `AjaxResult<()>`"仍需 N-6b；b87 §8.3 的三条要求照抄进本批 §11 的"未开工"行。

---

## 6. 测试数据清理：`sys_pat` 活跃夹具无人清

`RESIDUE_STEPS` 里的 `pat` 谓词是 `name LIKE 'e2e%' AND status='1'`，而 `sys_pat.status`
的语义是 '0' 有效 / '1' 已吊销（`stepby-axum/src/entity/sys_pat.rs` 头部注释）
⇒ 只有"被吊销过的 e2e 令牌"会被清；**中途崩掉的轮次留下的活跃 e2e PAT 谁都不清**
（`pat_expired` 只按 `expires_at` 清，夹具多带 `expireDays` 未到期的就长期堆着）。
改为按命名族全清（`name LIKE 'e2e%'`，不附加状态条件）。
`test-data-audit.mjs --selftest` 复跑 **98 条双向全绿**——它的盲区判据是**原样**把
`RESIDUE_STEPS` 的谓词写成 `CASE WHEN`（不重实现 LIKE 语义），所以新谓词自动进判定面。
注意 `test-data-audit.mjs` 的 `SYNTH_STEPS` 里那条同名 `pat` 是**自检夹具**，
形状与真表刻意不同（要靠"三条已吊销 + 一条活跃"验"族内分裂不得取样漏报"），不随本条改。

---

## 7. 项 F（0 行页夹具）与 a11y 对比度：本批不做的两条，各有一条实测理由

只读排查给出 28 个 `r=0` 页 / 32 个 `t=0` 页（并集 33），并逐页判了 A/B/C 三类。本批只吸收其中
可立刻机械化的一条（§6 的 PAT 清理谓词），另两条明确不落地：

- **项 F（夹具）**：`/system/oauth/client`、`/tool/pat` + `/user/profile/pat`、`/system/report/index`
  三页可做，但 `residue-cleanup` 缺 `sys_task` 谓词且**没有歧义命名可依**
  （`task_name` 是 i18n 固定文案 `msg.export.oper_log_task`，按 `task_type='operlog_export'` 整族删
  会连带删掉真实用户的导出任务）。先做夹具等于每轮往库里堆永久残留——这是 b78"清理前缀手抄失效形状"
  的正面版本。正确顺序是先定"夹具自己按 task_id 精确删"还是"新增窄谓词"，再动夹具（§11 N-F）。
  另有两条前提未跑通不得记 A：`/system/flow/todo` 的首节点审批人集合（`pairs=[admin]` 直接
  400 `error.flow.self_approve_chain`）、passkeys 面板受 `auth.webauthn` 能力位 off。
- **a11y 对比度（AA 4.5:1）**：实测 `--el-text-color-secondary`（#909399/#fff ≈ 3.1:1）承载可见文字
  **42 处**，其中 `text-xs` 12px **6 处**。把判据写成"每轮必红 42 条"的结局一定是被当噪声忽略
  （前言 ⑯(c)），而真正的修法是**改配色 token**——那是设计决策，需福哥裁定（§11 N-G）。
  本批把这条以"测量 + 待裁定"登记，而不是给不可能自动发生的形状编一条豁免。

键盘可达与 `aria-expanded` 两条（各有 5 处 / 4 处真违反点，且**结构性盲区**的判断来自
`a11y-full.mjs` 第 2 项只按 Tab 遍历）由并行子代理实现，见 §8 的收口段。

---

## 8. 项 E：键盘可达与展开态声明（子代理实现，主线独立复证）

实施由并行子代理完成（`graphify update .` 后 25849 节点），**主线没有采信它的回报**，
下面每一个数都是本轮在盘上重新跑出来的。

### 8.1 站点修法与采集面（守卫自打，文档不抄第二次）

- `src/utils/a11yClickTarget.guard.test.ts`：**7 用例**，自打
  `扫描面 133 个 .vue / 点击语义标签 692 处 / 其中容器型标签 29 处 / 违规 0 处`。
  规则：挂点击语义的标签必须是可聚焦控件，或 `role`（激活型：`button`/`link`）+ `tabindex="0"` +
  键盘激活三件齐备；`role="presentation"` 与 `tabindex="-1"` 必须仍红（合成用例钉住）。
- `src/utils/a11yAriaExpanded.guard.test.ts`：**8 用例**，自打
  `扫描面 133 个 .vue / 布尔取反型点击控件 4 处 / 已声明状态 4 处（其中条件型豁免命中 1 条）/ 违规 0 处`。
  规则：`@click="x = !x"` 型控件必须绑 `:aria-expanded` **且表达式引用被切换的那个量**——
  写死 `aria-expanded="false"` 与绑一个不相干的量都不算声明（都不随这次点击变化）。
- 共用实现落在 `src/utils/e2eSuiteScanKit.ts`（新增 `collectByExt / blankHtmlComments / vueTemplateRegion /
  lineNumberAt / isClickSemanticAttr / plantInVueTemplate / splitTagAttrs / forEachStartTag`，
  `collectMjs` 改为委托 `collectByExt`）⇒ **没有第二份掩码器**（§6 那条纪律的同一形状）。

一处与取证不一致、按事实改的：原计划只修 5 处"div/li 且 class 无 `cursor-pointer`"，
实测**同类站点 21 处**（另有 `el-tag`×2 / `el-card`×3 / `el-icon`×2 / `el-col`/`el-row` / `div`×7）。
`cursor-pointer` 只是对鼠标的暗示、不构成键盘可达性，**不得当豁免**，故 21 处一并修好、守卫不留豁免表。

`login.vue` 的眼睛图标是这一条的**唯一偏离**且判据没有放宽：它切换的是输入框 `type`（明文/掩码），
不展开任何区域，`aria-expanded` 会播报"已展开"而屏幕上没有受控区可读 ⇒ 正确属性是 `aria-pressed`。
落法是**条件型豁免**（第五张表用上 b86 项 2 那个形状）：条目只有在该标签确实绑了 `requiresAttr`
时才生效，且**本轮没被任何站点用到就必须报"应撤销"**。

### 8.2 主线独立复证的三组盘上变异（各自只红一条腿）

| 变异 | 目标守卫 | 另一条腿 | 还原 |
|---|---|---|---|
| `tool/build/IconsDialog.vue:17` 摘掉 `role="button"`（保留 `tabindex`） | `EXIT=1`：`<li> 缺 role=button/link（激活型角色）` | `a11yAriaExpanded EXIT=0` ⇒ **腿独立** | `diff -q` 一致，mtime 复原 09:51:21 |
| `monitor/job/JobStatsPanel.vue:18` 把 `:aria-expanded="!collapsed"` 写成静态 `aria-expanded="false"` | `EXIT=1`（2 用例红）：`缺 :aria-expanded="collapsed"（点击切换展开态却无任何状态声明）` | `a11yClickTarget EXIT=0` ⇒ **腿独立** | `diff -q` 一致，mtime 复原 09:50:39 |
| `login.vue:52` 摘掉 `:aria-pressed`（条件型豁免的前置） | `EXIT=1`，**两条同时红**：站点报"未声明状态" + `登记了但本轮没有站点用到 ⇒ 应撤销的豁免条目: ['login.vue#passwordVisible']` | — | `diff -q` 一致 |

**一次自曝（记下来防重复犯）**：第一版把上表前两行**同时**落盘再分别跑守卫，于是
`a11yAriaExpanded` 在"摘 role"那次也红了——我差点据此写下"两条腿互相顶不住"。
真实原因是 `declared/toggleSites` 那条采集面对账用例被第二枚变异命中（`4→3`）。
**一次只改一条**才是可归因的断面；这条与门禁表前言 ⑥"自检只期望抛错等于没测"是同一条纪律的另一面：
**多变量同时改 = 没有变量归属**。
另有一次更低的错误：变异脚本 `open(...,newline='')` 与前一版 `open()` 混用，
把 CRLF 文件整份重写成 LF（`diff -q` 因为已还原才没暴露），第二次尝试因此
`assert 变异未生效` —— 判据脚本改生产文件时必须按文件自己的行尾写。

### 8.3 复跑断面

`npx vitest run` 全量 **113 文件 / 1357 例 / EXIT=0**（b87 为 110/1328；本批 **+3 文件 / +29 例**，
逐条对得上：三把新守卫 `6 + 7 + 8 = 21` + §3 的 `useCrudTable.test.ts` `+8`）；
`run-gates.py --only vitest --only vuetsc --only eslint`
三把 **PASS**（29.8s / 19.1s / 18.7s）；子代理另报的 `vue-tsc --noEmit` 0 error 由 `vuetsc` 覆盖，未重复采信。

---

## 9. 项 G：行内动作面的采集尺换形（秒表 → 请求静默 + 稳定窗口 + 逐 tab）

立项原因是 b87 那条 ㉗ 的**第二个断面**：b87 把行内动作面的分母从"本轮扫到几个按钮"换成"基线承诺过几个"，
但**承诺本身还是被一把秒表读出来的**。b88 收口第一次重跑 `action-inventory` 就撞上：

| 断面 | 读数 | 结论 |
|---|---|---|
| `/system/user` 第 1 把（v2 尺） | 轮询满 8031ms，每拍 `{tables:0, tablesAll:0, rows:0}` | 落定 ⇒ `tableCount=0` |
| 同一页紧随其后的 `collectActions` | 列 12 / 行 2 / 表 1 张 | 与上一行不可能同时为真 |
| 服务端 `GET /system/user/list` | 恒回数据 | 坏的是采样，不是产品 |

"`预算走完仍未见表`就算这页本来没表"把**还没挂载**洗成了**没有**——正是这条判据当初要防的形状。
换尺过程里又抓到四个各自独立的洞，全部由盘上实测给出（不是推理）：

1. **在飞计数会被一个永不 `finished` 的请求永久钉住。** 第一版把接受条件改成 `inflight === 0` 后，
   `/system/user` 报 `在飞 1` 卡满 20 秒，而 76 拍读数里 74 拍都是 `行 2 表 1`
   （导航期被 abort 的请求，Playwright 不再补 finished 事件）。⇒ 判定改用**距最后一次 XHR/fetch 事件的毫秒数**
   （事件不会漏，计数会漏），`inflight` 降级为只进凭证。只数 `xhr\|fetch` 是因为本仓布局常驻 WebSocket——
   WS 只在关闭时才 finished ⇒ 计入就永远不静默。
2. **`settleVerdict` 原先扫全部样本取"第一对相等"。** 开局两拍都"什么都没有"被当成终态返回 `tables=0`，
   后面 74 拍到 `表 1 行 2` 也救不回来。落定的语义是"此刻不动了"，不是"历史上出现过一对一样" ⇒ 改成只比最后两拍。
3. **网络静默 ≠ DOM 到终态。** 实测 518ms 那一轮：两拍读数完全相同、24 个数据请求也都发过、静默也够久，
   第三拍却变成 `行 2 表 1`（Vue 渲染排在响应之后）⇒ "有表但 0 行"与"整页没表"两支再加
   **同一读数持续 ≥ STABLE_MS(1500ms)**；预算从此只为止损，走完仍未落定一律交回 UNRUN。
4. **采集尺的覆盖面不止表格。** `/monitor/cache` 落定时 `.el-tabs__item` 只有 1 项（EP 的 nav 在 +1.6s 才补齐 3 项），
   于是 `tabs.length>1` 不成立、另外两个 pane 的按钮从没被采到过、整页报 `动作 0` 并**照常落进基线**；
   tab 点击又被首启引导遮罩吞（`.catch(()=>false)` 把"没点到"洗成"没有动作"，而遮罩在 +1.6s 才挂载、
   跑批在 +0.6s 就收过一次）⇒ 同一把尺套到 tab 标签上（`waitTabLabels`），每次按下前重收遮罩、失败重试一次、
   仍未落地即点名 UNRUN。

### 9.1 两条口径闸各自抓回判据自己的一个假矛盾

* 第一版拿 `collectActions` 的 `columns/rowCount` 当"这页有表"的证据 ⇒ **误报 8 页**。那个通道**不看可见性**：
  `querySelectorAll` 全收，而未渲染子树的 `innerText` 按规范回退成 `textContent`，
  挂在隐藏 tab pane 里的表头照样算"有表头"（`/user/profile/*` 报 `列 8 / 行 0` 而可见表 0/1 张就是这一形）。
* 第二版只看"落定时可见表 0 张 → 随后 >0"⇒ 把 `/monitor/cache` 判成尺坏，而那次变化是**本判据自己点开 tab 造成的**，
  正是逐 tab 扫描的目的。
* 终版要求"落定时 DOM 里连一个 `.el-table` 元素都没有（`tablesAll=0`）而随后采到可见表 + 可见行"——
  这才是 b88 那条 `/system/user` 的原形，且两侧同尺（都过可见性过滤）。

### 9.2 反查判据读到了自己的清单（一条恒绿的空洞）

生效路径反查读的是本文件全文，而每条 needle 的字面量也写在同一份文件里 ⇒
**只活在清单上的 needle 会匹配到自己那一行、恒绿**。实测把 FATAL 文案改名之后，旧 needle 在正文里一处都没有，
反查却照常放行。修法是 `maskNeedleLines()`（剔行首 `needle:` 行与注释行；行中的 `{ t, needle }` 不剔）
+ 四条合成双向正控（只在清单里 ⇒ 掩码后必须找不到；正文也有 ⇒ 必须仍找得到；注释行参与掩码；行中不参与）。
这条与 ⑬"扫描器的刀口只能落在代码上"同源，是它的**第三个断面**（前两个：注释里的 `#[cfg(test)]`、台账正文抄进判据）。

### 9.3 终值（全部 `EXIT=0`，逐条回数过）

| 项 | 终值 |
|---|---|
| 换尺戳 | `sampling=settled-poll-v3`（经口径迁移通道落盘，旧基线不参与比对） |
| `--gate` 轮与写基线轮同数 | 56 页 / 406 动作 / 覆盖 100%（406/406）/ 点击证据 338（83.3%）；`--gate` 那一把（在电池里，299.8s）另打 `✅ 逐页明细与基线完全一致` |
| 换尺第一把为何是红的 | `_act_b88_v3.log`（14:43）EXIT=2：`[FATAL] 8/56 页"落定尺采到 0 张可见表、同一页随后采到表头/数据行"自相矛盾`，点名 `/monitor/cache` + 七页 `/user/profile/*`，且凭证里每页都是"落定 2619ms·net-quiet·采 11 拍·距最后一次数据请求 1248ms"——**尺已经对了，是那条新加的自相矛盾闸读错了证据**（§9.1 第一条）。这一轮的 FATAL 文案末尾写着"正确动作是修 `waitTableSettled` 的终态判据，不是把 `tableCount` 当可信数写进基线"，照着做完才有了 `_act_b88_v3b/_v3c` 两轮 |
| 落定通道 | 56/56 页走"请求静默"，**时间兜底 0 页**；数据事件 1125 次、下溢 0 次；最慢 `/monitor/server` 3409ms |
| 行内动作面 | Σt=59 / Σc=59 / `rowSurfaceCoverage=100%`（分母固定取基线） |
| 相对 v1 基线（b87 那份） | 净 **+6** 个动作（400 → 406），11 页有变：`/monitor/cache` 2→4、`/system/flow/todo` 1→2、`/user/profile/{index,msgPref,oauth,resetPwd,userAvatar,userInfo}` 2→3、`pat` 3→4、`/tool/build` 8→6、`/tool/swagger` 3→1 |
| 换尺没有动承诺面 | `rowPerRoute` 逐页对账 **0 处变化**（Σt=Σc=59 两侧同数）⇒ 这 +6 全部来自**非行内**的控件面；行内动作面那一栏的分母不是被新尺抬上去的（前言 ㉗："换尺"不得顺手变成"换判据"） |
| 自检 | 落定 13 + 接受 13 + tab 标签 6 + 生效路径反查 14 + 其余各族 = 由 `actsynth` 自打 |

---

### 9.4 换尺之后还剩一个口径洞：`r` 只代表默认视图，而 `t/c` 来自逐 tab

写终值时对账 `rowPerRoute`，`/monitor/cache` 是 `{t:1, c:1, r:0, e:'暂无数据'}` —— 这一条**看着自相矛盾**：
一个"本轮 0 行的页"怎么可能有一个已覆盖的行内动作？查记录本体才明白两个数取自不同视图：

- `c`/`t` 取自 `merged.rowActions`，而 tab 扫描会把 tab 内的按钮并进来（那个「删除」带着 `tab:'缓存列表'`，
  `covered=true`、`clicked=true`）；
- `r` 取自主页面的 `rowCount`，而 `rowCount` **刻意不跨 tab 合并**——那是 b78 的教训
  （取"最长"会让 `/user/profile/userAvatar` 显示 PAT 页的 8 列表头，页面身份就串了）。

⇒ 于是退步时的**分因文案**会指错方向：现行那句"本轮该页 0 行 ⇒ 需要给这一页配数据夹具"在这一页是**假话**
（那个 tab 本轮有 29 行），而照这句去动手就是把"缺覆盖"修成"造一批本来就存在的数据"
（前言 ⑨ 的"错误提示把人支使去把事实签反"在分因面上的断面）。

**落法**：采集侧为每个 tab 记自己的行数（`tabRows`），页面记录里加 `rowActionMaxRows` =
"那些行内动作**被扫到时所在视图**的行数最大值"，`rowPerRoute` 条目从 `{t,c,r,e}` 扩成 `{t,c,r,rt,e}`；
分因改三岔（`r=0 且 rt>0` ⇒ "缺的是覆盖或用例，不是数据；**不得据此配夹具**"；两者都 0 ⇒ 才说要夹具；
`r>0` ⇒ 控件被删或用例文案变了），判定与棘轮的分母**一字未动**——这是把一句话修对，不是把闸放宽。

自检加**一条族 4 个双向用例**（`actsynth` 打印"退步分因 4 条双向"），其中第 ④ 条是反证：
断面**缺 `rt` 字段**（旧快照）且 `r=0` 时必须照常说要夹具——"取不到"不得读成"有行"
（与 `NaN > 容差` 恒 false 同族）。盘上变异证伪：把 `anyRows` 从 `Math.max(r, rt)` 改回 `r` ⇒
当场红在"✘ [MISMATCH] ① 默认视图 0 行而所在 tab 有 3 行"并打 `❌ 退步分因自检失败 1/4`，
还原后 `diff -q` 逐字节一致、mtime 一并 `touch -d` 复原（前言 ㉖ 的两头还原）。

**改完之后的实测**（两轮：`_act_b88_v3d.log` 写基线、`_act_b88_v3e.log` 判门禁，均 `.exit`=0、
406 动作 / 覆盖 100% / Σt=Σc=59 / 逐页明细与基线完全一致）：`/monitor/cache` 现在是
`{t:1, c:1, r:0, rt:29, e:'暂无数据'}` ⇒ **它从来不是"缺数据"的那一页**；
按新口径"两个视图都 0 行且从未有过行内动作"的夹具候选是 **9 页**（见 §11 的 N-F 行），
b87 那句"28 页需要夹具"里绝大多数是旧尺读的 `r`，不该继续引用。

---

## 10. 收口三笔：豁免表的"没生效路径"与"记住的数字"

### 10.1 console 状态码豁免：31 条里 20 条整轮一次都没命中

b88 项 N-4 把这张表外置并接进"逐条自足理由"纪律之后，运行侧第一次有了命中账。本轮权威轮
（`_logs/_deep_b88_full3.log`，窗口 07:44:03.481 → 08:37:59.200Z）实测
**命中 11 个条目 / 16 条消息 / 主通道 16 / 整页兜底 0 / 其余 20 条零命中**。
零命中不是好消息，而是 ㉘ 说的"条目集合一变，指代就指向另一条理由"的静态版：
**一条永远匹配不到的豁免与天天在用的豁免在源码里逐字节同形**（㉜(b)）。

逐族定性（都指着本轮事实，不靠推断）：

| 族 | 条数 | 证据 | 处置 |
|---|---|---|---|
| 清 token 后的自愈请求 401 族 | 6 | b86 `clearSession` 把"清除会话"落到"没有认证链在飞"的时刻（先切白名单页卸载布局）⇒ 这批 401 的产生路径**已被消除**；本轮 M9/M12 的 `前置: 浏览器会话已清除` 判据全绿 | 退役 |
| 登录页能力探测 403 族 | 2 | 实测 `GET /captchaImage` 与 `GET /register?…` 当前均回 **200**（能力位在开态），登记的 403 形状在现配置下结构上到不了 | 退役 |
| API 夹具驱动的负路径 400/404 族 | 12 | 本轮失败请求 19 条、部分失败 0 条，console 侧被放行的只有 16 条且全部落在剩余 11 个条目内 ⇒ **没有任何一条未豁免消息**（模块 ❌0 互证） | 退役 |

退役走的是本工具自己的 `--retire-stale` 通道（只删本轮确实一次没命中的；理由不合格的走装载闸），
而**改表必须与重跑权威轮同批**——这条闸立刻在 `--gate` 上兑现：
`登记表 11 条 ≠ 本轮快照 31 条` ⇒ UNRUN，直到本轮 `_deep_b88_full3` 落出新数据集才转为可判。
最终 `consolexempt`：**表 11 / 命中 11 / 16 次 / 主通道 16 / 兜底 0 ⇒ PASS**。

### 10.2 "表 ≥ 25 条"这条下限与本工具自己的退役通道顶死

退役之后 `consolesynth` 立刻红在"真实树登记表只有 11 条，低于 25"——而那 11 条正是整轮唯一被真实命中的 id。
这是**把记住的数字当成事实**：合法退役必然让那个数字变谎话，于是判据与自己的动作通道互相锁死，
唯一出路就是"别再退役"（㉗ 的同一条纪律在登记表上的形态）。换成与事实的关系：

> **上一轮被真实命中过的每个 id，都必须在表里。**（表被截断必然丢掉一个真命中过的 id ⇒ 红；合法退役不会 ⇒ 不红）
> 没有数据集文件时不冒充这条判据，退到"四个状态档齐 + 逐条自足 + 无遮蔽"三条硬检查，并把"本支不参与判定"打出来。

### 10.3 后端日志：两条 sqlx 慢语句补条件型豁免（不是调阈值）

`backendlog` 首跑报出 2 条未登记 WARN，都是 sqlx 自带 1s 阈值的 `slow statement`：

| 语句 | 实测 | 时刻 |
|---|---|---|
| `INSERT INTO \"sys_frontend_error\" … VALUES (…), (…) RETURNING id` | `elapsed=1.4232667s / rows_affected=2 / slow_threshold=1s` | 04:09:47Z（主套件全量轮中段） |
| `INSERT INTO \"sys_shared_kv\" (kv_key, kv_value, expire_at) …` | `elapsed=1.4103174s / rows_affected=1 / slow_threshold=1s` | 05:08:41Z（deep 全量轮中段） |

取向与 b87 那条 `sqlx::pool::acquire` 一致：**不调高阈值**——调高等于把"写路径在排队"从观测面抹掉。
两条都按**条件型**登记（只在写锁排队那一次出现），生产者锚点分别钉在
`repository/sys_frontend_error.rs::insert_many` 与 `shared_store/local_store.rs` 的 `KvActive`，
"本轮没出现"只打 ℹ 不撤销。允许表 21 → **23 条**。
这一小节当时的读数是**单进程日志 `b88_r1.log` + 窗口 02:01 → 09:10Z** 的断面
（窗口内 6906 条 / INFO 6841 + WARN 62 + ERROR 3；扫描 65 / 已登记 65）；
§14 把输入换成拼接日志并按新的相交闸重读，**权威断面见 §11 的"后端日志判据"一行**。

---

## 11. 收口终值（§12 / §13 / §14 三条修好之后的权威轮）

> 本节最初写在那三条之前，引用的整跑是 636s 那一把（17:03:52 → 17:14:28）。§12 改了 `vitest` 的预算、
> §13 改了 harness 的隔离性并重建重启了 `:8080`、§14 给后端日志加了窗口相交闸并换了输入文件——
> 三条都改变判据的输入，所以本节的**后端日志 / 失败操作 / 常驻扫描 / 门禁电池**四行已按
> 修好之后的整跑重数。**权威轮 = `_logs_b88_final10`（70 把 `PASS 70 / FAIL 0 / UNRUN 0`，**866s**，
> 70 条 `--- <name> EXIT=0` 凭证逐条回数、非零 0，`.exit` 记 `BATTERY_EXIT=0`）**——它跑在
> prettier 归一之后的树上，而那棵树与最终提交给 `stepby-vue` 的树**逐字节同一**（见本节末"提交面闭环"一行），
> 所以本表每个数同时是"已提交字节上的数"。同一支判据链上的相邻几把：`final7`（70 把 593s，格式化之前）、
> `final8`（16 把读运行库与数据集的补读）、`final9`（70 把 663s，文档终值刷新之后、格式化之前）、
> **`final10`（70 把 866s，权威轮）——四把的结论量逐字相同**，凡有差的地方只差在窗口断面与耗时；
> 下表逐行按 final10 重数，与 final7/final8/final9 有差的地方都写明断面。
>
> **最后一把落在根仓域上是 `_logs_b88_final11`（+ 补读 `_logs_b88_final11b`）**：§15 改了 `scripts/dangling_audit.py`
> 与本节文字，这两样都是门禁的输入，所以 final10 之后又整跑了一轮。final11 打的是 **PASS 68 / FAIL 0 / UNRUN 2（674s）**——
> 那两把 UNRUN 是 `backendlog` 与 `operlog`，原因是**我这一次启动没带 `STEPBY_BACKEND_LOG` / `STEPBY_OPER_SINCE`**，
> 判据按设计报"没跑 ≠ 跑干净"而不是读上一轮的日志冒充（前言 ⑯(b) 那条纪律第一次在同一台机器上被自己的手复现）；
> 补读那一把把窗口给回 `02:01 → 15:25Z` 之后两把都 PASS，**结论量与 final10 逐字相同**（8194 / 70 / 70 / 23 与 921 / 166 / 0 / 0）。
> final11 相对 final10 的全部差异只有四处，每一处都指得到我改的东西：`dangaudit` 合计 15 → **16** 枚（§15.1 那枚新备份登记进基线）、
> `dangsynth` 自检 12 → **17** 条（§15.3 那五条）、`heading` 的"归属不明未判"220 → **224**（§15 新写的那批 `§` 引用没写明目标，
> 守卫按 R2 取舍不判红，见本节"其余常驻扫描"那一行）、`libtest` 正文 `finished in 227.63s → 191.54s`（同一句 `1679 passed`，墙钟不是结论）。

| 条目 | 终值（全部本轮实测；每个数都在写这一行的那一刻重新数过） |
|---|---|
| deep-e2e 权威轮 | `_logs/_deep_b88_full3.log`：**93 模块 / 1366✅ / ❌0 / 32 SKIP / 3230.2s / `.exit`=0**；判定行 1398 = 1366 + 32 + 0（轮内自洽），`deep-e2e-reqstats.json` 自证 `full=true / modulesPlanned=modulesAttempted=93 / totalVerdictRows=1398 / 窗口 07:44:03.481 → 08:37:59.200 UTC`（两源互证）；93 条"模块结束"行求和 = 1366 / ❌0；对同批前一轮 `_deep_b88_full2.log` 跑 `deep-verdict-diff` ⇒ 两轮各 1398 条、**逐条一致、翻转 0**；SKIP 棘轮由 `--update-skip-baseline-from=…full3.log` 复证，打印"收紧为 32（原 32）"、EXIT=0 |
| 主套件 | `_logs/_main_b88_full.log`（144 功能全量单轮、`.exit`=0、段首预检"新鲜且与服务一致"、入口 `index-CGYffBhv.js` / 5,808,225 字节）：按功能判定行 `✅ [功能N]` **1257** + `⏭ SKIP` **8** + ❌ **0** = **1265**，与汇总行 `总计: 1265 通过: 1265 失败: 0 其中 SKIP: 8` 同源互证 ⇒ 与 b87 **逐数相同**（本批未动 `main.mjs`）；浏览器会话 04:48:20.783 → 05:20:14.240Z |
| a11y 全站 | `_logs/_a11y_b88_r2.log`：**56 路由 / PASS=560 / FAIL=0 / `.exit`=0**（09:03:04Z 收尾）；逐路由求和 56 行 = 560 = 汇总行（求和前剔除 `总计：` 那条同形行）；段首预检"新鲜且与服务一致" |
| 动作清单 `actgate` | 写基线轮 `_act_b88_v3c.log` = **406 动作 / 覆盖 406（100.0%）/ 点击证据 338（83.3%）**、56/56 页落定（最慢 `/monitor/server` 3409ms）、通道=请求静默 56 / 时间兜底 0、数据事件 1125 次 / 下溢 0；门禁轮（`_logs_b88_final2` 那 70 把里的一把，299.8s；§13 / §14 修好**之前**的断面）**同数 406**，并打 `✅ 覆盖率棘轮通过 100.0% ≥ 100.0%`、`backlog 46 → 46`、`stateLocked 22 → 22`、`✅ 行内动作面通过（分母固定 59，本轮该面上只剩 59 个）`、`✅ 逐页明细与基线完全一致`、56/56 落定（最慢 3414ms、数据事件 1119）；基线 `sampling=settled-poll-v3` / Σt=Σc=59 / `rowSurfaceMinLostActions=3` / 条目 `{t,c,r,rt,e}`。**换尺与分因定稿之后又跑了两把**：`_act_b88_v3d.log`（写基线，`.exit`=0，56/56 落定、最慢 `/tool/swagger` 5313ms）与 `_act_b88_v3e.log`（`--gate`，`.exit`=0，**406 动作 / 覆盖 100% / 点击证据 338 / Σt=Σc=59 / backlog 46→46 / stateLocked 22→22 / 逐页明细与基线完全一致**，56/56 落定、最慢 `/monitor/server` 12151ms——同一把尺在慢 3.5 倍的机器上仍走请求静默通道，没有一页落到时间兜底）；**权威轮 `final10` 里的那一把（304.9s）与上面逐字同数**：`✅ 覆盖率棘轮通过：100.0% ≥ 基线 100.0%（容差 1pp）；backlog 46 → 46、stateLocked 22 → 22`、`✅ 行内动作面通过：100.0% ≥ 基线 100.0%（分母固定 59 个行内动作，本轮该面上只剩 59 个）`、`✅ 逐页明细与基线完全一致`、落定核对 **56/56**（最慢 `/system/msg/channel` 3699ms）、通道=请求静默 56 / 时间兜底 0、数据事件 1121 次 / 下溢 0；上一轮 `final9`（306.8s）除数据事件 1117 次与最慢页 `/tool/swagger` 3913ms 之外逐字同数——**变动的那两项都是逐轮采证量，不参与判定**；五个不同断面（v3c / v3e / final7 / final9 / final10）判定同数 ⇒ 这一栏不再是"由机器忙不忙决定"的那一条 |
| ⚠ 387 那一轮是什么 | `_act_b88_v3b.log` 是**修 tab 之前**的那一轮（387 动作），它同时把 v1 基线换成 v3（打"采样口径变更 ⇒ 按口径迁移重生成基线"）。19 个动作的差逐页指得到因：`/user/profile/*` 八页合计 **+13**（`oauth` 0→3、`pat` 1→4、`totp` 1→3、其余各 +1）、`/monitor/cache` 0→4、`/monitor/observability` 4→7、`/system/flow/todo` 0→2、`/monitor/logininfor` 11→12 —— 这十三处全是"tab 从没点开过"的形状，正是第 4 号洞；另有两页**反而变少**（合计 −4，见下一行）。profile +13、cache +4、observability +3、todo +2、logininfor +1、build −2、swagger −2 ⇒ 净 **+19**，与 387 → 406 逐条对得上 |
| 跨轮不守恒的那两页（本批新立的已知缺口） | `/tool/build` 8 → 6 与 `/tool/swagger` 3 → 1（v3b → v3c，且 v3c 与门禁轮同数 ⇒ 不是抖动）。前者可指到因：v3c 那一轮该页读到 `tab=2`，而 `collectActions` 的合并口径是"同名按钮只保留一份"（跨 tab 去重，`/user/profile/userAvatar` 的串页事故就是这么修的）⇒ 补上 tab 反而让总数收敛；后者指不到那样的因：swagger 是 **iframe 页**，而静默尺只数主文档的 `xhr\|fetch`，iframe 内资源的加载不在这一面上。两页都**不触发任何判红**（`coverage` 是"扫到的动作里覆盖了几个"，分母跟着一起缩）⇒ 记为 **N-H**："控件面（非行内）的动作总数下降目前无闸"，动它之前要先答"这一面该按什么尺守恒"，不得先把 `8` 或 `3` 签成基线数字 |
| 后端日志判据 | **权威输入 = §14 的拼接日志 `stepby-axum/logs/b88_r_union.log`**（旧进程 02:01→14:32Z + 新进程 14:32Z→），窗口由 `STEPBY_BACKEND_SINCE/UNTIL` 显式给。`final7`（70 把全量里那一把）窗口 02:01 → 15:11Z：**窗口内 8063 条 / INFO 7993 + WARN 67 + ERROR 3**；`final8`（16 把补读）、**`final9`（70 把，格式化前）** 与 **`final10`（权威轮）** 窗口 02:01 → 15:25Z：**窗口内 8194 条 / INFO 8124 + WARN 67 + ERROR 3**（全文件 8202 条、窗口外 8 条不参与判定）—— final9 与 final10 读到的是同一个断面（窗口与读数时刻都没动），四把的**结论量逐字一致**：扫描 70 / 已登记 70 / 未登记 0 / 非 tracing 行 0 / 允许表未命中 0 / 条件型豁免未触发但生产者仍在 1 / 整机停顿 0 / 允许表 **23** 条 / EXIT=0——动的只有窗口，正是前言 ㉑ 要的形态；⚠ 那两个数与早先单进程日志的断面（6906 @ 09:10Z / 6591 @ 08:40Z，扫描 65）**不可互比**：输入文件换了（union 覆盖了真跑过浏览器套件那一段，扫描面因此从 65 涨到 70），不得把 70 抄成"上一批的 65 变了" |
| 失败操作判据 | 同窗口口径由 `STEPBY_OPER_SINCE/UNTIL` 显式给：`final7` 02:01 → 15:11Z、`final8` / `final9` 与 **`final10`（权威轮）** 02:01 → 15:25Z 四把**同数** —— **操作 921 条 / 失败 166 条 / 已登记 166 / 未登记 0 / 允许表未命中 0 / 条件型未触发 0**，允许表 84 条（自检 41 条双向）/ EXIT=0；四把同数本身就说明 15:11 之后库里没有新的失败写操作（浏览器套件早已收工，之后的两轮整跑只有 actgate 的登录流量，`testdata` 的时序前置也因此照常放行） |
| console 豁免账 | 表 **11** 条 / 命中条目 11 / 条目命中合计 16 次 / **主通道 16 / 兜底 0** ⇒ PASS（"每条豁免本轮都被真实命中，且逐条主通道在用"）；数据集断面 07:44:03.481 → 08:37:59.205、`full=true`；自检 27 条双向。31 → 11 由 `--retire-stale` 退役 20 条零命中，逐族定性见 §10.1 |
| 写端点触达 `endpcov` | 写路由 197 条 / 触达 106 种 / 未触达 106 条**全部已签名**（`kind=todo` 欠账 0、登记可退役 0）；窗口对账：基线记的与本轮实际用的**逐字符相等**（`07:44:03.481 .. 08:37:59.200`）；`✅ 与基线逐条一致或更好（106 → 106，消掉 0、新增 0）`；自检 65 条双向 / EXIT=0 |
| 出站密度 `storm` | 端点键 230 类 / 总请求 7180 次 / `✅ 无出网密度退步（基线 230 键 → 本轮 230 键）`；基线仍是 b87 的 21:01–21:53 断面而本轮是 07:44–08:38 ⇒ **本轮是在上一批的尺之上通过，没有换尺**（该判据的窗口只做提示、不做新鲜度闸，与 `endpcov` 那条必须逐字符相等刻意不同） |
| 后端 Rust | `cargo test -j 4 --lib`：**1679 passed / 0 failed / 1 ignored**（`--list` 1680 = 1679 + 1 条 `#[ignore]` 活库 smoke，176.92s；这是**项 H 落地后在最终树上的整跑**，同一把在随后四轮电池里再跑同数——`final6` 172.5s、`final7` 137.7s、`final9` 172.6s、**权威轮 `final10` 282.1s**，四把的 `test result: ok. 1679 passed; 0 failed; 1 ignored` 逐字一致，`final10` 正文那句 `finished in 227.63s`）；`integration_tests::` **唯一名 336 条**（`--list` 前缀计数 337 = 336 条执行 + 那条 `#[ignore]`；按 `^test integration_tests::` 行数是 339，多出的 3 行是 libtest 的"running for over 60 seconds"提示 ⇒ 取数一律按唯一名字集合，前言 ㉘）；本批 Rust **+8** 条锁，逐条点名 = `production_code_must_not_use_unwrap` / `backend_fallback_arms_must_name_the_backend` / `backend_arm_judge_is_falsifiable`（`#[test]` 增量实测恰为 3）+ `integration_tests::it_hygiene::*` 五条（§13.4）；**新增 5 / 消失 0 由名字集合差集逐条点名**（本轮 ok 集合 ⇄ 红的那一把 `_logs_b88_final5.detail.log` 的 ok+FAILED 集合）；`-p governance` **21** / `-p migration` **12** 单独复跑 EXIT=0；fmt / clippy / docgate / `dialect` / `recover` 都在那 70 把里 |
| 前端 | `vitest`：**113 文件 / 1357 例 / EXIT=0**（本轮全量实测），构成逐条对得上 = 三把新守卫 `listEmptyLoadError.guard` + `a11yClickTarget.guard` + `a11yAriaExpanded.guard`（单跑三文件 **21 例**）+ `useCrudTable.test.ts` **60 → 68（+8）** ⇒ 21 + 8 = 29 = 1357 − 1328（b87 记 110 / 1328）；⚠ 这里差点写错：按 `it(` 静态行数对账是"59 → 68 = +9"，而该文件里有两处 `for…of` 包 `it(`，**静态行数不等于用例数** —— 把 HEAD 那份原样跑一遍才拿到 60（跑完即删）；`vue-tsc --noEmit` 与 `eslint .` 均 EXIT=0（eslint 零输出 = 0 error / 0 warning） |
| 种子漂移 | 夹具按前言 ㉚ 重建（`rm data/seed-check.db*` → 当前 exe + `SERVER_PORT=8094` 第二实例 → 初始化完成后停）⇒ `seaql_migrations` **124** 条 = 仓内迁移文件数、`sqlite_master` 68 张；`seed_diff` = **公共表 66 张 / 漂移 0 / 豁免 89 / PENDING 0 / EXIT=0**，与 b87 同数（本批改了 `initialize/{mod,schema,menu,tenant,oauth_sso}.rs`，这一把是必须复跑的） |
| 其余常驻扫描 | 下列每一把都取**权威轮 `final10`**（`final7` / `final8` / `final9` 是同一支树上的前三轮，四把结论量一致）：`tenant` **607** 文件 / 候选 8（R6=1、R8=7）/ 基线差集 0，结论未变 ⇒ 报告不重写（606 → **607** 的 +1 是 §13.4 新建的 `src/integration_tests/it_hygiene.rs` 进面，**不是**新增候选）；`assertscan` 面 **14** 文件 / 恒真断言 0（对账基线 0 → 当前 0，+0；13 → 14 的 +1 = 本批 M93 的新模块 `tests/e2e/modules/listLoadFailure.mjs` 含记录点，面由事实派生、不按名字枚举）；`placeholderbg` 面 400 生产文件 / 占位 0 / 未命中豁免 0；`cfgparitygate` 结构体 30 / 代码键 147 / 模板键 130 / 零漂移（已知路径 147、开放前缀 1）；`testdata` 发现面 67 表 / 111 候选列、全部判据 0（时序提示：库内最近一条 `oper_log` 写入 `08:37:43Z` —— `final8` 读到距读数 415 分钟、`final10` 读到 774 分钟 ⇒ 都远超 2 分钟阈值，前置闸放行）；`dangaudit` 合计 15 枚 / `✅ 无新增不可达提交`（**这是权威轮那一刻的断面**：`stepby-vue` 提交时 lint-staged 又留下 `fea66fb` ⇒ 收口终值 16 枚、回查与登记见 §15，不得把 15 抄成"本批最后一枚悬挂"）；`tsexport` 声明 86 / 实出 86 / 库内 86 / 可比对正文 86 且逐字相同；`mdtable` 66 个文件 0 违规；`heading` 25 份现行文档 / 已按归属核对 **33** 处（归属不明未判 **220** 处 @ final10、**224** 处 @ final11，窄口径）/ 无重号无悬空——**32 → 33 落在 §12–§14 那几次文档改动之间，而 `final7` / `final9` / `final10` / `final11` 四把的核对面同为 33、涨的全在"归属不明未判"那一栏（210 → 220 → **224**，最后这 +4 是 §15 新写的那批 `§` 引用没写明目标）**：本批终值刷新新写的那批 `§` 引用**没有被解析到目标**（守卫只在引用自己写明目标时判，见 ⑯ 的 R2 取舍）。这两个数必须同屏读：**"已核对 33 / 未判 220 / 悬空 0"不等于"引用都对"**，只抄第三个数就把它变回了"一条都没解析出来也照样绿"（本表 ⑥ 的同族）；`nclaim` 24 份台账 / 落地证据 25 条 / 未开工声明被证伪 0 处 |
| 门禁电池 | **权威轮 = `_logs_b88_final10`**（跑在 prettier 归一之后的树上，而那棵树与提交给 `stepby-vue` 的树**逐字节同一**——见下一行"提交面闭环"）：`run-gates.py` 整跑 **PASS 70 / FAIL 0 / UNRUN 0**，**866s**（`.exit` 落盘 mtime 05:33:11；电池正文不打印起始时刻，起点只能由 866s 反推到 ≈05:18:45，而 `libtest` 段里 cargo 自己那句 `Start at 05:24:40` 与之一致）；`grep -cE "^--- [a-z0-9]+ EXIT"` = **70**、非零凭证 **0**（标签与计数同源，前言 ⑧），`.exit` 由载荷自己写 `BATTERY_EXIT=0`（不是通知的退出码，前言 ⑪/⑫）；最慢五把逐条留档：`actgate` 304.9s / `libtest` 282.1s（正文 `test result: ok. 1679 passed; 0 failed; 1 ignored; finished in 227.63s`）/ `perfthrottle` 47.4s / `tsexport` 41.9s / `vitest` 39.9s。同一棵树族的前三轮 `final7`（70 把 593s，凭证 70 条非零 0，格式化之前）、`final8`（16 把读运行库与数据集的补读，凭证 16 条非零 0）、`final9`（70 把 663s，文档终值刷新之后、格式化之前）**结论量与 final10 逐字相同**——四把之间没有一条判据翻绿翻红，这是 §12 那条预算修好之后"绿红不再由机器忙不忙决定"的直接证据（同一族树上 593s / 663s / 866s 三把整跑同数；⚠ 866s 这一把里 `libtest` 由 172.6s 涨到 282.1s，`--lib` 正文那句仍是 1679 passed / 227.63s ⇒ 涨的是电池侧的等待不是用例）。唯一在四把之间变动的是**逐轮采证量**而非结论：`actgate` 的数据事件 final9 = 1117 次 / final10 = 1121 次、最慢页落定 3699ms，`backendlog` 与 `operlog` 的窗口内记录数随读数时刻动——这些都在凭证里，不参与判定。较 b87 的 68 把 **+2** = `consolesynth` / `consolexempt`（项 N-4 的外置表 + 命中账）。**根仓域的最后一把 = `final11` + 补读 `final11b`**（见本节前言）：`final11` 的凭证 **70 条齐**，逐条回数是 **68 条 `EXIT=0` + 2 条 `EXIT=2`**——⚠ 这 2 条非零**不得写成"非零 0"**（前言 ⑧"标签与计数同源"对 UNRUN 同样成立：非零就是非零，只是它的含义是"不作数"而不是"失败"），两把是启动没给日志路径与窗口（`.exit` 记 `BATTERY_EXIT=1`，因为 UNRUN 使整体非零——这正是它该有的样子：拿不到的输入不得伪装成通过）；`final11b` 把那两把按同一窗口补回 PASS，于是"根仓文档 + `dangling_audit.py` 改完之后"这棵树上的 70 把齐了，且除 §15 那一处与文档引用数之外与 final10 逐字相同。⚠ 本行先前写的是 636s（17:03:52 → 17:14:28）那一把，它跑在 §12 / §13 / §14 三条修好**之前**，已被 final7 → final11 取代；那三把红的形状正是本批 §12（vitest 预算）、§13（harness 串库）与 §14（窗口选错的假"未命中 15 条"）各自立案的过程记录，保留在对应章节里而不是被本节抹平 |
| 提交面闭环 | 这一行是本批"测的字节 = 提交的字节"这条纪律的落地取证。`stepby-vue` 的 pre-commit 钩子（lint-staged ⇒ `eslint --fix` + `prettier --write`）会改写 34 个已 staged 的文件，若直接提交，权威轮测的就是**格式化之前**的树。落法四步：① 先手跑 `eslint --fix`（0 error / 0 warning）与 `prettier --write`，再重新 stage；② 重跑 `npm run build:embedded` 并把 `dist/` 覆盖进 `stepby-axum/frontend-dist/`（debug 后端用 `ServeDir` 服务该目录，无需重启 `:8080`——**这条不是推断**：重构建前后 `:8080` 的监听进程都是 **PID 30360**，而 final10 里 `actgate` 段首预检打出的入口已经是新那枚 chunk）；③ 整跑 70 把 = **final10**；④ 提交后 `git rev-parse HEAD^{tree}` = **`c45e902b858e3db8d79167de9ab3313288831951`**，与提交前 `git write-tree` 抢先算出的那一枚**逐字符相同** ⇒ 钩子在提交时确实一字未改。格式化对产物的影响按字节定性：入口 chunk 换名 `index-CGYffBhv.js` → **`index-xvS8HyCv.js`**（`vite.config.ts:84/100` 把 `__BUILD_TIME__` 打进入口 ⇒ 每次重建必然换名，前言 ㉖），两枚逐字节对账 **172 字节 / 40 个区间**、产物 **5,808,225 → 5,808,225 字节（长度完全相同）**，40 处逐条归类：**32 处是 `__scopeId`（`data-v-xxxxxxxx`）哈希**（源码被重排 ⇒ 作用域 CSS id 重算）、**8 处是 `__BUILD_TIME__` 那串时间戳的数字位**（`02:21:04.732Z` → `21:17:55.201Z`）、**其余形状 0 处** ⇒ 差异全部由"重排 + 重新构建"导出，判据文本、断言与选择器一字节未变。浏览器面也不是"只在旧包上验过"：`final10` 里那一把 `actgate` 段首预检打的是 **`产物预检：…（入口 /static/js/index-xvS8HyCv.js / 5808225 字节）`**，也就是 **56 页真实浏览器交互跑在新包上**且判定与基线逐字一致 ⇒ "deep / main / a11y 那三轮跑在 `index-CGYffBhv.js`（格式化之前）"这件事由上面那 40 区间的字节定性 + 新包上的一整轮 actgate 两条腿共同兜住，不是靠推断。lint-staged 为此留下一枚新的 `git stash create` 备份 **`fea66fb`**（在 `stepby-vue` 的对象库里；`dangling_audit.py` 的 `REPOS` 含三仓，所以根仓门禁看得见它），按前言 ㉔/㉙ 进 `dangaudit` 的集合差定性，不做参考集合以外的任何操作（清理不可逆，处置留给福哥裁定）。 |
| 未开工（诚实登记） | **N-6b**（三条要求在 b87 §8.3，本文 §5 已原文引用）、**N-F**（**收口时按实测改形**：`/monitor/cache` 的 `r=0` 只是默认视图，`rt=29` ⇒ 行内动作所在的「缓存列表」本轮有 29 行，**这一页从来不缺数据**；真正的夹具面是"两个视图都 0 行且从未有过行内动作"的 **9 页**（`/system/oauth/client`、`/system/report/index`、`/system/report/sub`、`/system/webHook/index`、`/system/webHook/log`、`/monitor/task`、`/tool/pat`、`/system/flow/todo`、`/user/profile/pat`，全部 `tables=1` + 空态「暂无数据」），它们的前置阻塞仍是 §7 写的那条（清理谓词未定 ⇒ 先做夹具等于每轮往库里堆永久残留）、**N-G**（配色 token 裁定，需福哥）、**N-H**（本批新立：见"跨轮不守恒的那两页"一行——非行内的控件面动作总数下降目前无闸，动手前要先定"这一面按什么尺守恒"）、**N-I**（§13.8 按实登记的取舍：本轮用例自己的隔离库**不删**，只等满 2h 由下一轮回收；要做用例级 teardown，前置问题是"失败时留不留库"，那需要一条"仅失败保留"的通道）——各自的前置决策见 §5 / §7 / §9.4 / §13.8 |
| 悬挂提交 | b88 提交后的断面：**16 枚**（b86 的 13 + b87 的 2 + 本批 `stepby-vue` 提交时 lint-staged 留下的 `fea66fb`），`dangaudit` EXIT=0 且 16 条 `dispositions` 证据零空缺。`fea66fb` 的回查用的是最便宜的那把尺——它的 `HEAD^{tree}` 与提交后的树**逐字符相同**（`c45e902b858e…`），所以"有没有内容没落地"这个问题结构上不可能成立，不需要 b86 那四层文本尺（详见 §15.1）。登记这一步暴露了工具自己的第二处"没有生效路径"：`--update-baseline` 复用判定侧的红，于是**证据按提示写好了仍被同一句话拒绝**；修法与取证见 **§15**，`dangsynth` 因此 12 → **17 条双向**（本轮实测），两次盘上变异各红一条腿 |

> 口径提醒：本节所有"轮"的结论都来自日志正文与 `.exit`，不是来自通知的退出码（前言 ⑪）；
> 表里"同一件事两个数"的地方（后端日志 8063 / 8194，以及换成拼接日志之前的 6906 / 6591、动作清单 406 / 387）
> 都写明了差在哪个断面上——
> 抄住一个会动的数就是在写下一批的错，而把落差藏起来是在写下一批的猜（前言 ⑩/⑯(b)/㉑/㉗）。
> ⚠ 另一类"会动的数"不参与判定，别把它读成结论：final7 / final9 / final10 三把整跑的总耗时是
> 593s / 663s / 866s，`actgate` 的数据事件是 1105 / 1117 / 1121 次，`libtest` 那把的墙钟是 137.7s / 172.6s / 282.1s
> （正文那句 `finished in` 始终 227.63s、1679 passed 一字未变）——三把判定的 70 条凭证与非零计数逐字相同。

---

## 12. 收口整跑又红一次：红在门禁自己的**预算**上（`vitest` 的 5s 默认超时）

上面那张表写完之后又整跑了一轮，`_logs_b88_final3.stdout.log` 打的是
**PASS 69 / FAIL 1 / UNRUN 0（共 70，1059s）**，红的这一把是 `vitest`。四条取证：

| 量 | 实测 |
|---|---|
| 失败形态 | 5 条**全部**是 `Error: Test timed out in 5000ms.`，分布在 4 个文件（`e2eLocaleLabelSpacing` 2 条、`e2eCwdPath` 1 条、`e2eClickPolicy` 1 条、`permission` ① 1 条） |
| 隔离复跑 | 这四文件 **34 条全绿、7.81s**（`Test Files 4 passed`）⇒ 既不是产品缺陷，也不是用例坏 |
| 单条耗时（`--reporter=json`，取 vitest 自己给的 duration，不是我的表） | 最重一条 = **"刀口自证：每个被扫文件末尾插入一条合成违规"4281ms**；同族 1865 / 1821 / 1402 / 1323 / 999ms |
| 同轮整批耗时 | 636s → **1059s**（同一棵树、同一台机器、同一批门禁）⇒ 负载膨胀是实测存在的事，不是推测 |

**默认预算 5000ms 与隔离最重的 4281ms 只差 1.17 倍**——这条门禁的绿红由"机器那一刻忙不忙"决定，
与前言 ④ 同族，只是这一支长在**采集/判定之外第三个地方**：④ 的第一断面是"用例看一眼瞬时元素"，
第二断面是"判据自己的采样器"，这一断面是**测试框架给用例的时间**。

修法只动预算、不动判据：`stepby-vue/vitest.config.ts` 的 `test.testTimeout = 30_000`
（≈ 隔离最重的 7 倍），`retries` 保持默认 **0**（不把红洗成"重试之后绿"）；注释里写的是上面那四个实测数，
而不是"5s 太短"这种无法证伪的话。修完整跑 `npx vitest run` = **113 文件 / 1357 例全绿**。

一处自曝值得单独记：我最初的定性是"`actgate` 刚跑完，浏览器还在收尾"，
但 `permission` ① 那条**根本不走全树**（它连 1000ms 都没到）也一起超时了 ⇒
真相是整条 worker 被拖慢，而不是"只有慢用例有风险"。所以改的是**全局默认值**而不是给失败那几条开小灶：
**只给报出来的用例加超时，等于把同一风险留给下一条还没被测到的用例**（前言 ⑥"只修报错那一条"在预算面上的形状）。

---

## 13. 整跑第五把再红一次：这一支长在 harness 的**隔离性**上——"唯一路径"必须由磁盘作证，而不是由计数器作证

§12 那条是"框架给用例的时间"，这一条是"用例拿到的库到底是不是本轮新建的"。两者同属
"红在门禁自己的输入上"，但形状完全不同：**这一次红的不是预算，而是隔离**。

### 13.1 事故：五条互不相干的集成用例在同一轮里同时红

`_logs_b88_final5.detail.log`：`test result: FAILED. 1669 passed; 5 failed; 1 ignored; … finished in 243.05s`，
电池汇总 **PASS 69 / FAIL 1**（`libtest`，849s）。五条点名（逐条抄自 `failures:` 段，不是转述）：

| 用例 | 报错原文（节选） |
|---|---|
| `integration_tests::ai_config::test_ai_history_tenant_isolation` | `assertion left == right failed: 租户 A 只能看到本租户 1 条` / `left: 2` / `right: 1` |
| `integration_tests::capability_features::test_convergence_revokes_ungrantable_even_without_menu_whitelist` | `插入 sys_tenant_package 失败: … code: 1555, message: "UNIQUE constraint failed: sys_tenant_package.package_id"` |
| `integration_tests::sso::test_sso_batch4_optional_switches_are_absent_when_off` | `login 业务码应为 200（HTTP 401 Unauthorized），实际: {"code":401,"msg":"用户名或密码错误"}` |
| `integration_tests::sso::test_sso_d9_client_secret_rotation_dual_key_read_period` | 同上（`trace_id` 不同） |
| `integration_tests::sys_oper_log::it_opl_delete_clean_export` | 同上（`trace_id` 不同） |

三条线索合起来只剩一种解释：

1. 这五条**单独**复跑（`--test-threads=2`）全绿（15.85s），整跑复跑也全绿（1674 / 0，360.75s）⇒ 不是产品缺陷，也不是用例坏；
2. 三个失败面**互不相干**（登录口令 / 套餐主键 / 租户可见性），却都指向同一件事：**库里已经有了不属于本轮的数据**；
3. 401 那句"用户名或密码错误"意味着 `admin` 的口令**不是**种子写入的 `admin123`——本仓确有若干用例会改管理员口令（`pwd_expiry` 一族），
   它们改的是**自己那一轮的库**，除非那一轮的库是别人上一轮的库。

### 13.2 取证：唯一性只由"pid + 计数"承担，而删除通道一条都没有

`git show HEAD:src/integration_tests/mod.rs`（改造前）：

```rust
fn unique_temp_db_path() -> String {
    let pid = std::process::id();
    let seq = TEMP_DB_COUNTER.fetch_add(1, Ordering::Relaxed);
    let p = std::env::temp_dir().join(format!("stepby_it_{}_{}.db", pid, seq));
    p.to_string_lossy().to_string()
}
```

它的注释写着"保证隔离、**不残留旧 schema/数据**、并行测试不撞文件"。两句都不成立：

- `git show HEAD:src/integration_tests/mod.rs | grep -c remove_file` = **0** ⇒ 从来没有删除通道，"不残留"是空的；
- 函数只拼字符串、**从不碰磁盘**，所以它保证的只是"本进程内不撞"。而连接串是 `sqlite://…?mode=rwc`——
  **rwc = 存在即原样打开**；Windows 会**回收 pid**，`stepby_it_{pid}_{seq}.db` 撞名就是撞库。

于是"随机红、单跑绿、复跑绿"完全成立：只有当本轮某个 pid 恰好与上一轮相同、且序号也相同时才串库。
这正是前言 ㉒ 那条纪律的另一个断面——**"取不到"不得读成"没有"**在这里是**"没撞名"被读成了"不会撞名"**。

### 13.3 量级（全部实测，`os.tmpdir()` = `C:\Users\Jeff\AppData\Local\Temp`）

| 家族 / 量 | 回收前 | 回收后 |
|---|---|---|
| `stepby_it_` 文件数 | **66,515**（`65,751 .db` + `375 .db-wal` + `374 .db-shm` + `15 .lock`），其中 **65,216** 条年龄 > 2h | **1,314**（净删 **65,201**，与"65,216 够旧 − 15 条 `.lock`"逐条闭合）；剩下的 15 条"够旧"文件**逐条都是 `.lock`**（按设计保留） |
| `stepby_it_` 字节 | **66.84 GB** | **1.30 GB**（释放 ≈ 65.54 GB） |
| `stepby_repo_test_` 文件数 / 字节 | **10,499 / 11.15 GB**（其中 10,449 条 > 2h） | **85 / 0.05 GB**（净删 **10,414**；余下 35 条处在"刚过 2h"的边界窗内，是采样时刻与回收时刻之间新满阈值的，下一轮必收——不是漏删） |
| 两族合计 | **77,014 个 / 77.99 GB** | ≈ **1,400 个 / 1.35 GB**（释放 ≈ **76.6 GB**） |
| C 盘剩余 | ≈ **16.5 GB**（由"第一次回收后实测 82 GB − 释放 65.54 GB"反推，**算术值不是实测值**） | **92 GB**（实测 `df`，两族都回收之后） |

两次回收发生在不同的轮次上（第一次只认 `stepby_it_`，第二个家族是照 §13.4 的单一事实源改造后才进作用面的），
所以两行"回收后"不是同一次扫描的快照；每一行都由自己的 `readdirSync + stat` 全量遍历给出，
`it_hygiene::sweep_removes_stale_and_keeps_fresh` 现在也**自己打印**本轮的两族足迹与释放字节（只打印、不判定——
理由写在那条用例的注释里：这类数与机器上的历史轮次绑定，两次"绿"含义不同，只能当证据不能当闸）。

磁盘压力不是抽象风险，本轮就有两条同轮自证：`libtest` **178.5s → 360.75s**（同一棵树、同一台机器，§11 与 §13.1 各记一次）、
`action-inventory` 最慢一页的表格落定 **3.4s → 12.2s**（§9）。而"可用内存 ≥2GB，否则换页会放大 auth 闸门超时"
这条运行前置（RUN-RECIPE §3.36）说的正是同一个因果：**系统盘接近写满时，绿红由机器决定**。

### 13.4 修法：两条通道 + 五把卫生锁，且**两条通道都搬进单一事实源** `src/repository/test_support.rs`

第一版实现长在 `integration_tests/mod.rs` 里，量完第二个家族之后改到了 `test_support.rs`——
理由是 `repository::test_support::migrated_db()` **也是同一族**：它按 `stepby_repo_test_{pid}_{seq}_{nanos}.db`
拼名字、同样交给 `mode=rwc`、同样没有删除通道（实测遗留 **10,499 个 / 11.15 GB**），而它的模块文档写着
"每次调用路径唯一……**用完即随临时目录清理**"（第三处"注释与事实相反"：Windows 不会自己清 `%TEMP%` 里应用创建的文件）。
判据若住两处，两个家族必然漂；把认领 / 回收 / 判据收进一处，`integration_tests` 只留调用点。

1. **向磁盘认领**（`claim_harness_db_path(family, seq, dir)` → `claim_harness_db_path_loop`）：
   `OpenOptions::create_new(true)`——已存在即 `AlreadyExists`，
   调用方换下一个序号；`unique_temp_db_path()` 与 `migrated_db()` 都只剩"取序号 + 认领"这一层，
   10000 次全撞名则 **panic 而不是继续**（"临时目录状态异常"时不得带着可疑隔离性跑完 1600 余条）。
   认领动作**单独成函数**：同进程内计数器单调递增，永远拿不到一个已存在的序号 ⇒ "已存在必须跳过"这一支
   在本进程里**结构上打不中**（前言 ⑥ 的"必须有一条真能转红的用例"），只有让用例自己指定同一个序号两次、
   并把目录换成私有目录才测得到。
2. **回收通道**（`sweep_stale_harness_dbs`，经 `static IT_SWEEP: Once` 在集成 harness 的第一个用例里跑一次，
   排在取路径之前）：
   只删"前缀 ∈ `HARNESS_DB_FAMILIES`（= `stepby_it_` + `stepby_repo_test_`）**且** 后缀 ∈ {`.db`, `.db-wal`, `.db-shm`}
   **且** mtime 距今 > 2h"的文件；
   `read_dir` 失败只 WARN 不 panic（**回收是卫生，不是判据**——把它变成硬失败会让"临时目录不可枚举"伪装成产品缺陷）；
   删失败只计数（仍被别的进程占用 ⇒ 留着，下一轮再收）。
   阈值 2h 的依据是**数量级余量**：本轮实测整跑最长 360.75s，两小时 ≈ 20 倍，被回收的不可能仍在用。
   **后缀白名单是故意窄的**（要白名单不要黑名单的两个理由）：① `stepby_it_` 下面还住着
   `stepby_it_redis_db_{n}.lock`，那是 Redis DB 槽位的**跨进程独占仲裁文件本身**、按设计跨轮复用，
   回收它等于拆掉并行测试的仲裁通道，比丢几个库严重得多；② SQLite 将来新增边车名时白名单只会"漏删"（还能再收），
   黑名单会"误删"（正在用的文件被拆）。
3. 五把卫生锁（`it_hygiene.rs`，条数由用例自己打印）：
   `stale_predicate_is_bidirectional`（**10 条双向**：4 必须回收含 repo 族 / 6 必须不动，含"恰好等于阈值不得四舍五入成够旧"
   与"mtime 取不到 ⇒ 宁可留也不能删"，外加"家族集合必须恰好是这两个前缀"的自证）、
   `claim_skips_existing_file_and_leaves_its_bytes`（私有目录里把同一序号用两次，**两个家族各一轮**：
   第二次必须 `None`，且哨兵文件**一字节未动**）、`real_temp_dir_paths_are_claimed_fresh`（真实树正控：
   两次取路径必须不同、各自都是 **0 字节**新文件、名字自证本族与本 pid；复用旧库必然非 0 字节，因为旧库带完整 schema 与种子）、
   `migrated_db_actually_claims_its_path_from_disk`（**写了没接线=没写**的反查：只看 `migrated_db` 的**函数体内**
   有没有认领调用点——模块文档里本来就写着 `claim_harness_db_path`，按全文 `contains` 会匹配到自己那一行、恒绿；
   另配两条"不得放行"反证：旧的拼名字形状、只在注释里提一句的形状）、
   `sweep_removes_stale_and_keeps_fresh`（真实临时目录上的两侧：两个家族够旧的含边车都删、本族新的 / 族外的 / **槽位锁**都留）。

### 13.5 变异证伪：三条腿各改回缺陷形状，且**互不顶班**

变异一律改在**被执行的那份** `src/integration_tests/mod.rs` 上，还原后 `diff -q` 逐字节相同、
mtime 复原（`2026-10-23 20:13:10.949329500 +0800`）——㉖ 的两个陷阱都在这里踩过一次，配方同 RUN-RECIPE §3.99。
⚠ 而"mtime 复原"这一步本身在 Rust 上是错的（它让 cargo 复用了变异的旧二进制，见 §13.7）：
所以下面这三条结论只由 `_tmp_b88_mut_*.log` 的**当次**运行作证，搬迁到单一事实源之后又按新配方复验了一遍（§13.5b）。

| 腿 | 变异 = 把缺陷形状改回去 | 结果（`_tmp_b88_mut_{A,B,C}.log`） |
|---|---|---|
| A 认领 | `.create_new(true)` → `.create(true)`（按名字打开已存在文件 = b88 事故原形） | 只有 `claim_skips_existing_file_and_leaves_its_bytes` 红，文案 `已存在的序号被当成可复用的隔离库 ⇒ 这一轮读的是上一轮的库`（`it_hygiene.rs:120`）；另 3 条绿 |
| B 作用面 | 后缀白名单放宽成"本族前缀整族都收" | 两条同时红：谓词侧 `不该回收的被回收了：本族前缀但无关后缀（stepby_it_1_2.log）`；真实回收侧 `Redis 槽位锁文件被回收 ⇒ 跨进程独占仲裁通道没了`，点名 `stepby_it_redis_db_99.lock`；另 2 条绿 |
| C 时刻 | `None => false` → `None => true`（把"定不了位"读成"够旧了"） | 只有谓词用例红，点名 `mtime 取不到 ⇒ 宁可留也不能删`；三条真文件系统用例绿 |

A 与 C 各只红一条 ⇒ "认领"和"回收"是两条独立通道，谁也不能替谁作证；B 红两条 ⇒ 同一放宽同时伤到判据与真实动作，
这正是把 `.lock` 排除写成"白名单"而不是"黑名单"的理由（黑名单会随 SQLite 新增边车名而漏，白名单只会漏删不会误删）。

### 13.6 三条腿复验：搬到单一事实源之后**再做一遍**，且换用 §13.7 的还原配方

判据换了家（`mod.rs` → `test_support.rs`）就等于换了被执行的那份文件——旧家的变异不能替新家作证
（㉖："变异必须改在被真正执行的那份文件上"）。这一轮把 B 腿做得更窄（只往白名单里加 `.lock`，
不再整族放宽），于是每腿"红在哪条"更精确：

| 腿 | 变异（落在 `src/repository/test_support.rs` 上） | 结果（`_tmp_b88_tsmut_{A2,B2,C2}.log`） |
|---|---|---|
| A2 认领 | `.create_new(true)` → `.create(true)`（= 事故原形：按名字打开已存在文件） | 只有 `claim_skips_existing_file_and_leaves_its_bytes` 红，文案带家族前缀：`stepby_it_：已存在的序号被当成可复用的隔离库 ⇒ 这一轮读的是上一轮的库`（`it_hygiene.rs:144`）；另 4 条绿 |
| B2 作用面 | 后缀白名单加一项 `.lock` | 两条同时红：谓词侧 `不该回收的被回收了：Redis 槽位锁文件（同前缀，但它就是独占机制本身）（stepby_it_redis_db_7.lock）`；真实回收侧 `Redis 槽位锁不得被回收：…stepby_it_redis_db_99.lock`；另 3 条绿 |
| C2 时刻 | `None => false` → `None => true` | 只有谓词用例红，点名 `不该回收的被回收了：mtime 取不到 ⇒ 宁可留也不能删（stepby_it_1_2.db）`；另 4 条绿 |

每腿还原都打印 `RESTORED <腿>` 且 `diff -q` 与还原前逐字节相同，末尾 `FINAL_IDENTICAL`；
还原后一律 `touch` 到当下（本轮实测 mtime `2026-10-23 22:10:11`）⇒ cargo 必然重编，
不再出现 §13.7 那种"红在一条早已还原的用例上"。

三腿的独立性与旧家一致：A2 与 C2 各只红一条 ⇒ "认领"与"回收/时刻"互不顶班；B2 红两条 ⇒
同一次放宽同时伤到判据本体与真实删除动作，正是 §13.4 取白名单而非黑名单的第二条理由。
### 13.7 一次必须自曝的方法学事故：`cp -p` 还原 mtime ⇒ **cargo 复用了变异的旧二进制**，红在早已还原的用例上

第一次三腿变异（§13.5）跑完之后，我把变异脚本挂后台就去做别的了——回来时它在跑第三腿，
我没有等它结束就启动了第二把 cargo 作业（`fmt → clippy → 全量 libtest`）。结果整跑报两条红：

| 红的那条 | 现场 | 定性 |
|---|---|---|
| `it_hygiene::stale_predicate_is_bidirectional` | `不该回收的被回收了：mtime 取不到 ⇒ 宁可留也不能删` | **不是用例坏，也不是码坏**：磁盘上的 `mod.rs` 早已还原成 `None => false`，但还原用的是 `cp -p`——**连 mtime 一起还原**（20:13:10），而测试二进制是变异期间建的（21:37:17，更新）。cargo 按 mtime 判"源码比产物旧 ⇒ 无需重编"，于是这一把**跑的是变异体二进制**，红的正是当时生效的 `None => true` |
| `initialize::tests::…fresh_database_has_no_dead_keys…` | `建库失败: Exec(… code: 5898, message: "disk I/O error")`（= `SQLITE_IOERR`） | 该库前缀是 `stepby_repo_test_`（不在回收面内，`test_support::migrated_db()` 自建），且发生在"系统盘刚被删掉 65 GB"的那一把；后续复跑（含同一用例单独跑与整跑）**不再现** ⇒ 按环境性 I/O 记账，不登记成产品缺陷，也不给它编豁免（前言 ⑯(c)） |

取证链条值得留在台账里，因为它和 ㉖ 是同一条纪律的**反面**：

- ㉖ 说"还原变异要连 mtime 一起还原"——那是为**前端产物新鲜度闸**（`build-freshness.mjs` 比 `src/**` mtime 与产物 mtime）
  定的：只还原内容不还原时间，会让闸 `[FATAL] 产物陈旧` 而字节完全一致。
- 但同一招用在 **Rust** 上是反效果：cargo 的增量判断同样按 mtime，把 mtime 拉回过去 = 让 cargo 认为产物是新的，
  于是**变异的二进制活到了下一把**。本轮它没有制造假绿，而是制造了一次**假红 + 假归因**
  （我第一时间以为是"新写的判据不稳"，差点对着"mtime 取不到"那一支去改判据）。

因此 RUN-RECIPE §3.99 补一条按语言分支的配方：**Rust 侧变异还原 = 内容逐字节还原（`diff -q`）+ `touch` 到当下**，
让 cargo 必然重编；前端/产物侧仍按 ㉖ 连 mtime 一起还原。三腿在新家（`test_support.rs`）复验时用的就是这条新配方
（`_tmp_b88_tsmut_{A2,B2,C2}.log`，每腿还原后都打 `RESTORED` 与 `diff -q` 证据）。

### 13.8 一条按实登记的取舍（**b88 N-I**）

**本轮用例自己的库不删**，只等它满 2 小时后由下一轮回收。这不是疏忽：删掉失败现场等于把
"这一轮到底留下了什么"变成不可复盘（b86 §12 那套悬挂取证能成立，靠的正是"产物还在"）。
代价是单轮之间最多积压 ~330 个库（本轮实测 1,299 条 <2h 的遗留），量级远小于历史泄漏。
若将来要做用例级 teardown，前置问题是"失败时留不留库"——那需要一条"仅失败保留"的通道，属另立批次的影响面。

### 13.9 影响面同步（与本轮同批，逐处已改）

- `src/repository/test_support.rs` 模块文档：删掉"用完即随临时目录清理"这句与事实相反的话，
  改成"回收通道真的存在（`sweep_stale_harness_dbs`）、隔离性真的由磁盘作证（`claim_harness_db_path`）"，并把两族的实测遗留量级写进去。
- `integration_tests/mod.rs` 的模块头注释与 `TEMP_DB_COUNTER` 注释：把"同进程内唯一"改成"同进程内单调；
  跨进程唯一性由磁盘作证"，并写出 `mode=rwc` + pid 回收这条因果（注释与事实相反本批抓到三次：
  b85 §19.1 的 `CONFIG_ENC_KEY`、`unique_temp_db_path`、`migrated_db`）。
- `AGENTS.md` 前言新增 ㉟（隔离性由磁盘作证 / 回收作用面只能由"谁产生的"界定 / 取不到时刻不删 /
  Rust 侧变异还原配方与前端相反），测试门禁全景"后端 lib tests"行补这条事故与五把锁。
- `TESTING.md`：`cargo test --lib` 基线数与 `integration_tests::` 子集按本轮实测刷新，并新增一条
  "集成用例随机红 ⇒ 先读回收行与认领 panic，再怀疑产品"的排障配方。
- `RUN-RECIPE §3.99` 加一条**按语言分支**的变异还原配方（前端连 mtime 一起还原；Rust 内容相同 + `touch` 到当下），
  否则 ㉖ 那条纪律会把下一次 Rust 变异送进"红在早已还原的用例上"的坑里。
- `docs/optimization/current-baselines.json`：`backend` 项与 `source` 同步（`docnum` 门禁要求逐项一致，漏一处即红）。
- **产物一致性**：本轮改了 `stepby-axum/src/**`（`integration_tests/`、`repository/test_support.rs`，
  全部 `#[cfg(test)]` 门内，生产码一字未动），而 `build-freshness` 的后端新鲜度腿按 ㉕ 的采集面把这三个 crate 的
  源码 mtime 与 exe 对比 ⇒ 浏览器门禁段首预检必然 `[FATAL] 后端产物陈旧`。处置是**重建并重启**（不是豁免），
  并用 ㉕ 那把最便宜的尺定性："只改了测试"与"权威轮测的是旧码"是两件事，**字节差异区间说了算**（§13.10）。

### 13.10 重建之后的逐字节对账：`.text` 0 差异 ⇒ §11 那几轮浏览器结论对新 exe 同样成立

旧 exe 先落快照（`_tmp_b88_exe_before/stepby-axum.exe`，mtime `09:46:06`，**109,325,824** 字节），
重建后同一长度、mtime `22:32:52`。逐字节对账（一次性取证脚本 `_tmp_exe_diff.mjs`，解析 PE 段表后把每个差异区间
归到段名上；**不入库**，入库的载体是前言 ㉕ 的判据形状与 RUN-RECIPE §3.98 的逐字节法）：

| 量 | 实测 |
|---|---|
| 差异字节 | **38 / 109,325,824**（3.48e-07） |
| 连续区间 | **6** 个（原始 7 段，16 字节内并入） |
| PE 段表 | 5 段：`.text[1024..82626560)`、`.rdata[82626560..102977536)`、`.data[…)`、`.pdata[…)`、`.reloc[…)` |
| **`.text` 差异** | **0 字节** ⇒ 代码段一字节未变（脚本把这条写成硬结论，且"段表里没有 `.text`"直接 `[FATAL]` 不作数） |
| 差异落点 | 头部 `Rich` 异或块 3 字节（`0x100..0x103`）；`.rdata` 内嵌 `build_ts=…` 串 23 字节（`0x4ef3722`，旧值 `build_ts=1792715306`）；紧邻 RSDS 目录的三处各 3 字节（`0x5757ab4/5757ad0/5757aec`）；`RSDS` 的 GUID+age 16 字节（`0x5757c7c`） |

四类落点全是**构建元数据**（PE 时间戳、内嵌构建时刻串、PDB GUID+age 与几处指向时间戳的指针），与 ㉕ 在 b86 那轮
实测的形状（28 字节 / 7 区间）同类同族。所以："后端产物陈旧"这一次红的是"只改了测试"，不是"权威轮测的是旧码"；
§11 记的 deep/main/a11y/action-inventory 四路结论对新 exe 依然成立，而新 exe 已重启接管 :8080
（旧 PID 23248 → 新 PID 30360，`/captchaImage` 探针 HTTP 200，日志 `logs/b88_r_final.log` 先 `rm -f` 再由启动器重定向，
不拼接两轮）。




---

## 14. 项 I：重启 :8080 之后，允许表那句"本轮没出现"变成了**窗口选错**（口径闸，不是放宽）

§13 的修复要求重建并重启 :8080（㉕：改 `stepby-axum/src/**` 就必须重构建）。重启之后跑的那一把
70 把门禁（`_logs_b88_final6`）拿到 **PASS 69 / FAIL 1**，红的这把是 `backendlog`：

| 断面 | 实测 |
|---|---|
| 输入 | 新进程的日志 `logs/b88_r_final.log`，窗口 `14:32:00 → 14:41:00`（UTC），窗口内 **96 条**（INFO 92 / WARN 4） |
| 判定行 | `未登记 0 / 非 tracing 行 0 / 允许表未命中 **15** / 条件型豁免未触发但生产者仍在 4 / 整机停顿 0` |
| 结局 | `❌ 后端日志判据失败：… 未命中允许表 15 条` + **EXIT=1** |

那 15 条 witness 的是谁？逐条读文案就知道：`租户闸门拒绝登录`、`租户已删除（回收站）：唯一键让位`、
`id_token_hint 验签失败`、`拒绝：访问令牌不得管理令牌本身`、`IM 机器人渠道连通性测试：配置无效`——
**全部是 deep/main 负路径用例产生的 WARN**。而这一把里根本没有跑浏览器套件（只有 actgate/perfthrottle），
所以"没出现"是**窗口里没有那轮流量的必然结果**，不是"这条豁免该撤销"的证据。
照着提示做，就是把 15 条真在用的登记删掉 ⇒ 下一轮浏览器套件当场判成"未登记 15 条"。

这正是前言 ⑨（"错误提示把人支使去把事实签反"）的**第五个断面**，也是 ⑯(c) 的第二形态
（前置条件在这把里不成立的判定不是弱判定而是负资产），结局取 ⑳ 的第三种：**UNRUN**。

### 14.1 落法：加一道口径闸，而不是放宽未命中判据

`backend-log-audit.mjs` 新增纯函数 `windowsOverlap(win, dsWin)`：判定窗口与
`deep-e2e-reqstats.json` 自证的**最近一次全量轮窗口**没有交集 ⇒ 本轮不作数（EXIT=2），
文案点名"不相交"并写出需要的动作（把 `--since/--until` 给成覆盖那轮的范围，或先跑一轮浏览器套件）。
三个形状约束都反脆弱：

- **数据集取不到（`dsWin = null`）不得触发**——否则"缺数据集"被报成"窗口不对"，指错方向
  （同 ⑲"只有一路输入时不得触发这一支"）；
- **窗口串不可解析（NaN）不得触发**——`NaN <= x` 恒 false 那一族（⑧），"定不了位"不得读成"不相交"；
- **窗口终点缺失（到文件末尾）按覆盖到最新算**、**起点恰好等于那轮终点算相交**——边界抖动不能变成每轮必红。

`main()` 里的 FATAL 与 `gateState()` 里的判定**共用同一份纯函数与同一份文案函数**（`overlapGapDetail`），
两份实现必漂是老规矩；`--retire-stale` 那条动作通道在 `st.code === 2` 时**拒绝写文件**，
所以这一支同时保护了"撤销"这个不可逆动作。

### 14.2 复跑与盘上变异

| 动作 | 结果 |
|---|---|
| `--selftest` | **76 → 82 条双向**（新增 6 条：UNRUN 一条、"盖住那轮时同样未命中必须照常判红"一条正控、四条形状反证），条数由脚本自打 |
| 真树 (a)：新进程日志 + 不重叠窗口 | `[FATAL] … 不相交 …本轮不作数` + **EXIT=2**（原来是 EXIT=1 的假红） |
| 真树 (b)：两份日志按时间拼接 `b88_r_union.log`（旧进程 02:01→14:32Z + 新进程 14:32Z→），窗口 02:01→14:52Z | 窗口内 **8,043 条**（INFO 7,973 / WARN 67 / ERROR 3）/ 扫描 70 / 已登记 70 / **未登记 0 / 非 tracing 行 0 / 未命中 0 / 停顿 0** / EXIT=0 |
| 变异（把 `windowsOverlap` 改成恒 `return true` = 口径闸摘掉） | 自检**恰红那一条新用例**（SYNTH_FAIL，1 条）；真树 (a) **退回第六把那个假红**（"未命中允许表 15 条" + EXIT=1）⇒ 两向都对上事故形状；还原 `diff -q` 逐字节相同、`touch` 到当下（§13.7 的新配方），复跑 82 条全绿 |

拼接那份日志的用途必须说清楚（不是"拿两个断面互比"）：它是**同一批次里连续两个后端进程**的日志按时间先后并排，
作用是让允许表的 witness 面覆盖到"真的跑过浏览器套件的那一段"；接缝处没有产生裸行（`非 tracing 行 0`），
也没有把重启的 24 秒空档算成整机停顿（`停顿 0`——停顿判据要求"静默之后 2 秒内成簇超时"，重启后是启动流水，不是积压）。

### 14.3 纪律一句话

**"本轮没出现"这类判据，必须先证明本轮跑过能产生它的那一轮。**
否则它判的不是代码，是人给窗口的时刻——而窗口是人不稳定的一部分。
载体：`run-gates.py` 的 `backendlogsynth`（82 条）与 `backendlog`，`ci.yml` 的 `doc-gates`（第 574 行那条 `--selftest`）；
门禁全景表新增前言 ㊱ 一条。

---

## 15. 收口最后一环：`dangaudit` 的**登记通道**自己也没有生效路径（前言 ㉙ 的第二面）

### 15.1 立案：新备份出现后，第一句能执行的动作是"把提示读第二遍"

`stepby-vue` 提交完（`b0db1f9`）立刻跑 `dangaudit`：

```
合计 16 枚；基线=有
❌ 判红：
  · stepby-vue：新增 1 枚不可达提交 ⇒ 必须逐条回查内容有没有着落：
    · fea66fb 2026-10-24T05:34:20+08:00 WIP on main: 7c7408c …
```

这句红要的动作是**回查**（㉙ 立的正是"上一批的人工取证没有留下可复跑的标识集合，所以下一批只能重做"），所以先按 b86 §12 那套分层尺做回查——但这一枚根本不需要四层尺：

| 取数 | 实测 |
|---|---|
| `git rev-parse fea66fb^{tree}` | `c45e902b858e3db8d79167de9ab3313288831951` |
| `git rev-parse HEAD^{tree}`（同一仓，提交后） | `c45e902b858e3db8d79167de9ab3313288831951`（**逐字符相同**） |
| `git diff --name-only fea66fb HEAD \| wc -l` | **0** |
| `git diff --name-status fea66fb HEAD --diff-filter=AD` | 空（备份里没有任何 HEAD 中不存在的文件） |

**树哈希是内容寻址的**，两枚相同即"每个 blob 逐字节相同"，不需要再去空白、折叠、逐格文本那三把近似尺——那四层（133 文件 → 602 行 → 70 行 → 13 行）之所以要一层层收紧，是因为 b86 那批比的是**文本**（备份内容 vs 台账正文），而这一枚比的是**同一棵树**。所以结论一句话：`fea66fb` 未携带任何未提交内容，它是 lint-staged 在提交前拍的快照，而那次快照与最终提交完全一致——这条同时是 §11"提交面闭环"那行的第二条独立证据（钩子真的什么都没改）。

### 15.2 回查做完、证据写进基线，然后 `--update-baseline` 拒绝了这件事

按提示把逐枚证据写进 `docs/optimization/dangling-audit-baseline.json` 的 `dispositions`，再落基线：

```
❌ 拒绝落基线：本轮有新增悬挂，先做内容回查再登记（先比后写，同其余棘轮）
  · stepby-vue：新增 1 枚不可达提交 ⇒ 必须逐条回查内容有没有着落：
    · fea66fb 2026-10-24T05:34:20+08:00 …
```

**提示要人做的那件事（写证据），通道看不见**：`--update-baseline` 那条路走的是 `red, _, _ = audit(base)`，而 `audit()` 的红里就含着"新增 N 枚"这一句——于是无论证据有没有写、写得多自足，登记 100% 被同一句话拒绝。这一族的形状在 ⑩（`--retire-stale` 的 `comparable` 只在别的分支里赋值）、⑮（旗标有读点但当前组合走不到）、⑯(c)（给不可能发生的分支编理由）之后是第四次，**而这次长在 b87 自己为了"证据要有生效路径"而写的那把工具上**：上一批修的是"note 覆盖掉人工定性"，这一次修的是"定性写好了也登记不进去"。

### 15.3 修法：两条通道分开，但共用同一份新鲜集合与同一个证据谓词

判据的正确方向不唯一，取决于问的是哪件事：

- **门禁本体**（`dangaudit`）：基线外的**任何**新增都算红。证据存在不能替判定放行——否则"自己写了句话登记一下"就能把真缺失洗绿，那正是 b86 §12 反对的事。
- **登记通道**（`--update-baseline`）：只拒绝**没写合格证据**的那几枚；有证据的允许进基线，并且必须打一行 `ℹ 本轮登记新增枚：…`——登记不得静默。

落法是三处一起动，共用性写在代码里：

| 改动 | 内容 |
|---|---|
| `audit()` 的返回 | `(结构性红, 提示, 本轮断面, 基线外的新增枚)`——"新增"从红里**分出来**单独返回，两条通道各取所需 |
| `disposition_acceptable()` | 非空 / ≥12 字符 / 无跨条目指代，**同一个谓词**同时喂 `disposition_violations`（落盘前的形状闸）与 `unbacked_fresh`（登记闸）。分开写必然漂（§6 那条纪律对自己也成立） |
| `fresh_red_messages()` | 新增枚那句文案只有一个实现，判定侧照旧红、登记侧拿它做"已登记"的 ℹ 行 |

自检 **12 → 17 条双向**（条数由脚本自打），五条新的方向刻意相反：没证据必拒 / 有证据必放行 / 指代证据照常拒 / **本体必须仍然报新增红**（同一份带证据的断面，两条通道给出相反结论）/ 划分守恒（有证据 + 没证据 === 全部新增）。

### 15.4 变异：两条腿各红一条，以及自检自己崩了一次

| 变异（改在被真正执行的那份文件上，`scripts/dangling_audit.py`） | 结果 |
|---|---|
| `unbacked_fresh()` 永远返回空集（= 登记通道无条件放行） | 自检 **4 条**同时红（三条登记侧 + 守恒那条），**而"本体必须报新增红"那条保持绿** ⇒ 两条腿互不顶班 |
| `fresh_red_messages()` 永远返回空表（= 本体不再报新增） | 自检**只有本体那一条**红；真仓当场把 16 枚（含尚未登记的 `fea66fb`）报成 `✅ 无新增不可达提交` + EXIT=0 ⇒ 这就是被摘掉的那条假绿的形状 |

第二个变异还顺手抓到**自检自己的一处脆**：detail 参数原先写的是 `fresh_red_messages(two_fresh)[0][:80]`，变异让它返回空表之后，自检在**求值 detail 时**崩在 `IndexError`——EXIT=1 是对的，但"红在哪条用例"丢了（§10.2 那条自曝的第四个断面：`--retire-stale` 的死代码通道、⑯(c) 的不可能分支、console 判据的 TypeError，这次轮到审计工具）。改成先取一次 `_fresh_msg`，再 `(_fresh_msg or ["<本体一条红都没报 ⇒ 新增被静默洗掉>"])[0][:80]`。还原按 §3.99 的配方：内容 `diff` 只剩这一处加固 + `touch` 到当下（Python 侧没有 cargo 的 mtime 复用问题，但同一套动作不做第二次就会在 Rust/JS/Python 之间记混）。

### 15.5 收口断面与载体

`--update-baseline` 之后：基线 `stepby-vue` 16 枚 / `dispositions` 16 条 / 空证据 **0** 条 / `dangaudit` **EXIT=0**（`合计 16 枚；基线=有` + `✅ 无新增不可达提交`）；`dangsynth` 打 **SYNTH_OK … 17 条双向**。三仓 `fsck` 断面为 `{'': 0, 'stepby-axum': 0, 'stepby-vue': 16}`——根仓与 axum 这一批没有任何钩子改写（根仓 `.git/hooks` 全是 `.sample`，所以 ㊲ 那套"先格式化再重跑"的动作在根仓是空操作，这一点也要按实写下来，不得让"三仓都有钩子"的想象替三仓做决定）。

一句话形态：**"提示要人做的那件事，必须有一条通道能收下做完的样子。"** 否则那句提示的唯一结局，就是被下一个人在 `--update-baseline` 的第二次拒绝之后当成噪声。

### 15.6 提交后的核对（指针、工作树、已提交字节上的复跑）

根仓提交 = `c0ba6b7`（13 文件 / +1484 / −110）。三件事同一次核对：

| 核对 | 实测 |
|---|---|
| 三支指针可达 | `git merge-base --is-ancestor` 对根仓 `c0ba6b7`、`stepby-axum` `fa59439`、`stepby-vue` `b0db1f9` **三支都返回 0**；`git ls-files -s` 印出的两枚 gitlink 逐字符等于两个子仓的 `HEAD` |
| 工作树 | 根仓除本批 scratch（6 枚 `_logs_b88_final*.exit`、`_logs_b88_final8`，均非忽略项）之外干净；`stepby-vue` 只剩 `graphify-out/` 未跟踪——它按 AGENTS 那一节属常态，且**不进提交**（上一批把知识图谱产物混进代码提交过一次，这次刻意留在外面） |
| 已提交字节上的复跑 | 提交之后重跑读这些字节的 **13 把**（逐条回数 `--- <name> EXIT=0`：`mdtable` / `headingsynth` / `heading` / `docnumsynth` / `docnum` / `assertscan` / `flagsynth` / `flagdisc` / `nclaimsynth` / `nclaim` / `pcdisc` / `dangsynth` / `dangaudit`）⇒ **PASS 13 / FAIL 0 / UNRUN 0（14s）**；⚠ 这一把里 `pcdsynth` **没跑**——启动写的是 `--only pcdisc`，而它匹配不到 `pcdsynth`（子串匹配是"名字含"，不是"名字的前缀家族"），列出来是为了下一次别把 12 把读成 13 把的全家；`dangaudit` 仍是"合计 16 枚；基线=有 + ✅ 无新增不可达提交" |

值得写下来的一条对照：**根仓这一把不需要 ㊲ 那套动作**——`.git/hooks` 里全是 `.sample`（逐个列过），所以 `git commit` 不改写任何字节，`final11` / `final11b` 测的就是已提交字节；而同一个动作在 `stepby-vue` 里会改写 34 个文件。**"有没有钩子"不是环境细节，而是"权威轮测的是谁"这个问题的答案**，所以它必须每次逐仓核对而不是按批次假设。

### 15.7 收口清理与磁盘复测（㉟ 那条纪律在同一批内的最后一次量）

| 动作 | 做法与实测 |
|---|---|
| 本批 scratch 不再污染工作树 | 六枚会被 `git add -A` 收进仓的文件**改名而不删除**：`_logs_b88_final{6,7,9,10,11}.exit` → `….exit.log`、`_logs_b88_final8` → `_logs_b88_final8.detail.log`，全部落进 `.gitignore:21` 的 `*.log`——字节一份没丢（`.exit` 里那句 `BATTERY_EXIT=…` 仍是凭证），而 `git status --porcelain` 的未跟踪项从 6 → **0**。**为什么不直接删**：㉟ 的教训正是"产物没有回收通道就只是时间问题"，但"清理"不等于"销毁证据"——改名让两者同时成立 |
| 大产物 | `_tmp_b88_exe_before/`（重建前那枚 exe 的副本，105 MB，38 字节 / 6 区间的对账已做完并写进 §11）删除 |
| 子仓工作树 | `stepby-vue` 未跟踪只剩 `graphify-out/`（按 AGENTS 那一节属常态，不进提交）；`tests/e2e` 下未跟踪且非忽略 **0** 条 ⇒ operlog 那次"夹具落进仓"的修法在没有再复发 |
| harness 遗留复测 | `%TEMP%` 里 `stepby_it_*` **985** 条 + `stepby_repo_test_*` **185** 条，合计 **1.2 GB**；其中 mtime 距今 >2h 的只有 **16 + 35 = 51** 条 ⇒ 回收通道在跑（对照 §13 立案时的 77,014 个 / **77.99 GB**），剩下的 ~1,100 条是 §13.8 按实登记的 N-I 取舍：本轮自己的库要留到满 2h 才由下一轮回收 |
| 文档侧 | 本节引用那六枚 scratch 时用的是**改名前**的名字；改名后的实际文件名带 `.log` 后缀，下一批照名字去找之前先记住这一点 |

