# 批 436：还原引导行为 + 「只提示一次」按用户算 + e2e 空转的关闭逻辑

> 日期：2026-12-02　触发：福哥两帧截图 + 三连纠偏
> 结论：**b435 对引导的改法是错的，整条推翻**；本轮恢复产品行为，把「看没看过」改为每用户服务端 + 版本号，
> 并修掉 e2e 侧 5 份空转的「关引导」副本。

---

## 一、立项：我错在哪（先承认，再取证）

福哥的原话（去粗取精）：

1. 「把引导搞到 6 秒以后有什么用」
2. 「你不自动弹，我要这个引导有什么用」
3. 「你关闭了怎么测试引导功能是不是好的」
4. 「引导应该只有第一次登录的时候才需要显示（或者有新功能的时候告诉用户新功能在哪里、位置变动指引、怎么操作某功能），难道要让用户每次登录都重复看一遍点一遍」

对应四条结论：

| # | 我的错误 | 正确方向 |
|---|---|---|
| 1 | 把「弹得太晚」当成修复 | 时机不是问题，**判断"该不该弹"**才是问题 |
| 2 | 为了 e2e 好过而取消自动弹 | 自动弹是产品行为，**测试要适应产品**，不是反过来 |
| 3 | e2e 里「点掉遮罩」了事 | 引导本身是**被测功能**：要走完、要断言 |
| 4 | 「看过」只记 `localStorage` | 必须**每用户**记录（换设备/清缓存不重复），且支持**版本升级再提示一次** |

这条链路上我改了两版都错，根因是同一个：**把"测试跑通"当成了"产品正确"**。产品行为不该为测试让步。

---

## 二、还原（逐文件，有 git 依据可查）

| 文件 | 动作 | 依据 |
|---|---|---|
| `src/layout/index.vue` | 用 `git show 9f80b78^:…` 取 **b435 之前**原文重建，只叠加本轮新增 | `git diff 9f80b78^ -- src/layout/index.vue` 可逐行核对 |
| `src/components/Tour/index.vue` | `git checkout` 回 b435 提交态（mask `pointer-events-auto`、`@click.self`、`aria-modal`、focus trap 全部保留） | 同上 |
| `src/views/tool/help/index.vue` | 同 | — |
| `composables/idleTourTrigger.ts` + `.test.ts` | **删除**（该口径作废；零使用的副本比在用的副本更危险） | — |
| `src/utils/tourAutoOpen.guard.test.ts` | 删除（它锁的是"不许自动弹"，方向反了） | — |

净结果：**首次登录 1s 自动弹**（未看过时），点遮罩/跳过/完成都算看过，行为与 b435 之前一致。

---

## 三、发现的真问题（8 条，均已修）

### D1 目标缺失会静默把引导「完成」掉（最严重）

旧 `updateTargetRect` 找不到元素就 `next()`；末步缺失时 `next()` 直接 `finish()` ⇒ **写「已完成」标记**。
用户一屏都没看到，引导被永久关掉，且没有任何报错。布局改版把 `.sidebar-container` 改个名字就是这种形态。

- 修：`resolveStepForward/Backward` 按「目标是否真的存在」解析；一个都定位不到 ⇒ `emit('unavailable')` + 收起 + **不写标记**，布局 `console.warn` 点名缺失 selector。
- 判据：`全部目标都缺失 → 关闭但**不写"已看过"**`（变异验证：改回 `finish()` 立刻红）。

### D2 按钮文案与实际行为不一致

中间某步缺失时按钮仍写「下一步」，点下去 `next()` 一路解析到末尾 ⇒ **直接结束引导**。
- 修：`hasNext`/`hasPrev` 按目标存在性计算，模板显隐跟着走。
- 判据：`中间步骤缺失：跳过它，且按钮仍是「下一步」`、`末步目标缺失：从倒数第二步起不再显示「下一步」`。

### D3 `querySelector('')` 抛 `SyntaxError`

步骤数组为空 / i18n 缺键时 `currentStep` 回落成空 selector ⇒ 定位抛错，整条引导打崩。
- 修：`findTarget()` 空值短路 + `try/catch`。
- 判据：`空 selector 不会把组件打崩`。

### D4 窗口 resize 反复 `scrollIntoView`

拖窗口时每个 resize 都"滚动到中间 + 等 300ms"，页面像卡住。
- 修：`updateTargetRect({ scroll: false })` 只重算矩形；定时器统一 `clearScrollTimer()`，回调里再判 `props.visible`（否则旧元素的矩形会覆盖新状态）。

### D5 「看过」只记浏览器本地

换浏览器/清缓存重复看；共用电脑时第二个人永远看不到。
- 修：落 `sys_user_pref.extra.tourSeenVersion`（复用既有偏好行的预留扩展列，**不新开表/列**，写库时保留未知键）；`localStorage` 降级为镜像兜底。

### D6 没有任何版本概念

改了引导内容/新增功能，老用户永远看不到（因为"已看过"是布尔）。
- 修：`TOUR_VERSION`（layout）；版本变了 **只再提示一次**。这就是"有新功能时告诉用户在哪里"的机制。

### D7 e2e 侧 5 份「关引导」副本全是空转

`waitFor({ timeout: 300~600 })` 而引导 **1000ms** 才挂载 ⇒ 必然超时 ⇒ 什么都没关，引导在测试中途弹上来吃点击
（`RUN-RECIPE §3.60.1` 记过它吞掉 8 条用例；`action-inventory` 里还留着"+0.6s 调用、+1.6s 才挂载"的注解）。
- 修：收敛为 `tests/e2e/tour.mjs::ensureTourWalked`（唯一实现，5 个脚本改为导入）：等挂载 → **走一遍并断言**（步数/每步标题不同/上一步/下一步/完成）→ 断言标记落库；"没弹"只在本地或**服务端**有记录时算通过。
- 顺带修：`core` 的「全等标题」检查（各步标题必须互不相同，否则是"翻页没翻内容"）。

### D8 帮助中心「重看界面引导」第二次点击无效

`?tour=1` 固定值 ⇒ 相同 `fullPath` 的 `push` 被路由当重复导航丢掉。
- 修：用时间戳 `String(Date.now())`；布局接受任意非空 `tour` 值。

---

### D9 仓储 upsert 的 SQL 里没有 `extra` 列（真机抓出）

第一版只把版本放进 `PrefVo`，`sys_user_pref` 仓储的 upsert 语句列清单里**根本没有 `extra`**。
真机取证：`PUT {"tourSeenVersion":"1"}` → **200**，返回体里也带着 `"tourSeenVersion":"1"`，
而 `GET` 复读是 **null**、库里 `extra` 也没变。症状是「看完引导、换台设备又弹一次」，接口看起来一切正常。
- 修：三套 SQL（SQLite/PG/MySQL）的列清单、`VALUES`、`ON CONFLICT/ON DUPLICATE` 的 SET 全部补上 `extra`。
- 判据：`test_user_pref_tour_version_persists`（**写 → 另一次读**，不能只断言 PUT 的返回体）。

### D10 空串被折叠成「未提供」（真机抓出）

`dto.tour_seen_version.filter(!is_empty).or(base)` ⇒ 传 `""` 时落到 `base`（旧值），
于是"清除版本"变成"保持原值"，界面上「重置引导」永远不生效。
- 修：三态显式化（同 b430 手机号 `PhoneUpdate`）——`None` 沿用 / `Some("")` 清除 / `Some(v)` 设置。
- 判据：集成测试第 5 步（写空串后回读必须是 `null`，不是空字符串）。

## 四、同类横向检索（四维）

| 维度 | 检索结果 |
|---|---|
| 同判据 | 「已看过」判定只有一处（`decideAutoTour`）；「完成/跳过写标记」集中在 `markTourDone`，未新增第二处 |
| 同入口 | 引导入口三处：自动弹（`decideAutoTour`）、`?tour`、帮助中心按钮 —— 全部走同一个 `tourVisible`，无旁路 |
| 同渲染分支 | `hasNext`/`hasPrev`/`finish` 三分支覆盖按钮面；`unavailable` 是新增的唯一"无法展示"分支 |
| 共享工具 | `dismissTour` 5 份副本 → 1 份（`tests/e2e/tour.mjs`），并新增守卫禁止再抄 |

---

## 五、判据（本轮新增/改动）

- `components/Tour/index.test.ts`：**19 条**（原 15 + 新增 4：全缺失不写标记、空 selector 不崩、中间缺失按钮语义、末步缺失按钮语义）。
- `utils/tourOnce.guard.test.ts`：**4 条**（取服务端、与 `TOUR_VERSION` 比对、`@shown` 即写本地、`unavailable` 不写）。
- `service::sys_user_pref_service::tests::extra_tour_version_roundtrip_and_keeps_unknown_keys`：往返 + 脏值 + **保留未知键** + 清除不留空壳。
- e2e：`tests/e2e/tour.mjs::ensureTourWalked`（5 个脚本共用）。

---

## 六、真机验证（Chromium，全新 context，1440×900，FAIL 合计 0）

| # | 断言 | 结果 |
|---|---|---|
| 1 | 首次登录**自动弹出** | PASS（`mode=walked`） |
| 2 | 走完全部步骤 | PASS（`steps=4`） |
| 3 | 「下一步」在气泡里**可点** | PASS |
| 4 | 完成写本地镜像标记 | PASS（`marker=1`） |
| 5 | 完成写**服务端**版本 | PASS（`server=1`，库里 `extra={"tourSeenVersion":"1"}`） |
| 6 | 再次进入**不再弹** | PASS（`mode=already-seen`） |
| 7 | `?tour=<ts>` 显式重看 | PASS（`mode=walked`） |
| 8 | 重看后地址**摘参** | PASS（`/index`，无 `tour=`） |

> 前端产物路径：`stepby-vue` → `vite build` → 同步 `stepby-axum/frontend-dist/` → `cargo build`（rust-embed 编译期嵌入）。

### 真机同时抓出两个「判据自己错」的缺陷

1. **`locator.isVisible({ timeout })` 不会等**：`isVisible` 是**立即返回**的，`timeout` 选项被忽略。
   引导气泡要等 `updateTargetRect` 的 300ms 滚动预算之后才从 `display:none` 变出来，
   于是判据稳定误报「第 1 步找不到「下一步」」——而 DOM 里按钮明明在。改用
   `waitFor({ state: 'visible' })`。
2. **读服务端少了 `Authorization` 头**：令牌在 cookie `Admin-Token` 里，但接口要 `Bearer` 头，
   只带 `credentials: 'include'` 会 401 ⇒ 判据把「已经落库」误判成「没落库」。
   补头后立刻读到 `server=1`。

两条都不是产品缺陷，而是判据把「我没看到」当成「不存在」——与本仓「判据不得与环境耦合」同族。

### 教训（写下来防复发）

**前端改动 → 后端嵌入** 这条链上，正确顺序是「前端构建 → 同步 `frontend-dist` → 后端编译**一次**」，
仓库已有 `scripts/build-all.ps1` 做这件事。本轮我先编后端、发现产物没嵌入、再编前端、又编后端，
白花一次链接时间。后续一轮内要动前后端时，**先跑 `scripts/build-all.ps1`**。

## 六之二、门禁

- `scripts/run-gates.py` 完整一轮：**PASS 125 / FAIL 1 / UNRUN 5（共 131，1041s）**
  - 唯一红：`recover`（`基线缺失 2`）——它按 `git ls-tree HEAD` 与工作树对账，
    本轮**故意删掉**的 `composables/idleTourTrigger.{ts,test.ts}` 还在 HEAD 里 ⇒ 只有提交后才清。
    这是该门禁该有的行为（防"工作树偷偷丢文件"），不是缺陷。
- **提交后复核** `recover` + `dangaudit` + `docgate` + `manualnum` + `linkaudit`：**PASS 8 / FAIL 0 / UNRUN 0**
  （`recover` 已转绿；`dangaudit` 抓到本轮 lint-staged 的 WIP `86074b8`，按树哈希尺归档成 `71d2f52` 并更新基线 ⇒ 27 枚 = 基线）
- 终态：**PASS 126 / FAIL 0 / UNRUN 5（131 把）**；`UNRUN 5` 是设计内（`docdelta` 等需浏览器套件先产记录）。
- 前端全量：`368 文件 / 3327 用例` 全绿；后端 `libtest` 全绿（含新增 `test_user_pref_tour_version_persists`）。

## 七、提交

| 仓 | 提交 | 内容 |
|---|---|---|
| `stepby-axum` | `658694f` | 仓储 upsert 补 `extra` 列 + 空串三态 + 落库回读判据 |
| `stepby-vue` | `0add62e` | 还原引导行为、状态按用户+版本、目标缺失不写标记、e2e 统一走查 |
| 根仓 | 本提交 | CHANGELOG / 台账（AGENTS 该条已删除：它是功能要求不是约束） |

## 八、挂账

**无。**

---

## 七、挂账

**无。**
