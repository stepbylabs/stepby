# 质量批次 b171 台账（2026-11-08）

主题：**挂账清偿（N-170-A 根修 + N-170-B 判据化）+ 「边操作边录制」UI 通道全链落地 + 录制链路四维体检**。
轮次性质：**增量轮（变化面测试）**——十轮节奏 b170 重新起算，b180 下一次全量。

## 1 挂账清偿

### 1.1 N-170-A：F106 ② framenavigated handler 泄漏（根修）

b170 实证：`page.on('framenavigated')` 注册后未卸，F106 之后每个功能的导航都刷
"⚠ [F106 ②] 导航发生"（累计 436 条噪声）。根修三件事（main.mjs F106 ②）：

1. **gotoT0 先于 handler 注册**——原代码注册在 `const gotoT0` 声明之前，注册到声明
   之间是一次 TDZ 窗口：窗口内一次导航就 ReferenceError 且被 uncaughtException 兜底
   吞掉（b64 修过一次"未定义"，但只是把声明挪近了，没消除窗口）；
2. **handler 具名且落在 try 外层声明**（`let logMainNav = null`）——`const` 写在
   try 块内时 finally 看不见它（块级作用域），首版修复写完 `node --check` 之前的
   自查就抓到这一点；
3. **finally 里 `page.off`**——用完即卸，诊断日志不再泄漏到后续功能。

同批对四套 e2e 的全部 `page.on/context.on/browser.on` 注册点做了**泄漏面清查**：
main 11065/12412/14465/14623/14902/…/15967 与 deep 529/646/751/962/7199/8254/8430/…/22876
全部有配对 off（或 attachConsoleCollector 类全生命周期注册，语义即在），唯一泄漏就是
F106 ② 这一处。**清查方法**：逐文件 grep 注册/卸载行对照，非全量轮只此一遍。

### 1.2 N-170-B：operlog 允许表 url 变体并存债（判据化收口）

b170 清了 2 条存量变体但留下两个缺口：变体清查未做全表扫描；duplicates 检查只查
why 不查 url 变体。本轮收口：

- **全表扫描**（87 条，锚变体对 + 前缀包含对双向）：**0 对**——b170 的清理对该形状
  已彻底，允许表当前干净；
- **判据化防复发**：`producer-kit.mjs` 新增 `anchorVariantGroups(entries, matchField)`
  ——签名 = 除 why/until/producer 外全部字段 + match 字段剥 `^…$` 锚归一。同签名两条
  并存 ⇒ 严条目命中的行宽条目全吞 ⇒ 严条目永远轮不到（死登记），装载即抛；
- **四表统一接线**（更优解：一份实现，而不是每表各写一遍——理由同 b87 的
  "同一句纪律写四遍、四个严格度，最松的那处等于关掉"）：oper-log-audit（url）、
  backend-log-audit（match）、console-allowlist（url，先剥 id 再判）、
  click-failure-audit（selectorRe，kind 剥离）；
- **用原始条目判**（映射后的对象带 RegExp 字段，序列化为 `{}` 会污染签名）；
- **自检 +5**：oper 49→51、backend 101→103、click 34→36（各 1 负控 + 1 正控
  "同主体不同 error/级别必须放行"防判据扩大化）；console 无 --selftest（注释言明
  防止 SYNTH_OK 串台），其判据由消费方装载真实表时行使。

## 2 「边操作边录制」：UI 采集通道全链

### 2.1 现状盘点（四维体检结论）

录制链路自 b147 起的能力面：**API 写入**（appendStep / `X-Record-Into` HTTP 边界采集）、
**脚本通道**（导出 curl/.http/JSON + 导入整条事务）、**回放**（预检 dryRun / 异步真跑 /
逐步骤结论）、**可观测**（运行记录 + 三态明细 + stepsUnreadable）。四维体检发现：

- **功能缺口（修）**：① UI 无「添加步骤」入口——appendStep 只有 API 面，界面上只能
  改/删/清，手补一步要绕外部脚本；② UI 无采集开关——后端 HTTP 边界采集自 b147 就在
  （F158 ⑧⑨ 从裸 fetch 实测过），但**只有 API 调用方用得上**，"保存任何用户录制的
  操作"在界面上没有通道；
- **可靠性（修）**：③ 回放轮询无 latest 守卫——关掉对话框照样打接口写状态，期间再开
  另一条录制/历史运行，**旧 run 的结论会写进新对话框**（b119 同族竞态）；④ 轮询单次
  失败整个逸出，把启动成功的回放说成"回放请求失败"；⑤ 历史运行查看时 footer 仍挂
  "开始回放"（语义是对 replayRecordingId 重跑，从运行记录进来的人并不想再跑一遍）；
- **UX/视觉（修）**：⑥ 列表"最近回放"只有结论标签，接口本就有的 lastRunTime 没接线；
  ⑦ 步骤体 120 字截断无全文 tooltip，看全文要点开编辑对话框。

### 2.2 实现（全部真实实现，无占位/mock）

**新增 `src/utils/opRecordingCapture.ts`**（全站 axios 拦截器的采集开关，会话级）：

- 请求侧：装备时对"会被服务端采集的写请求"（post/put/patch/delete + 排除前缀外）
  补 `X-Record-Into` 头；排除前缀与后端 `CAPTURE_EXCLUDED_PREFIXES` **逐字同源**，
  单测同源用例是漂移报警器；显式设置的头不被覆盖（外部脚本经同一实例指定别条的通道）；
- 响应侧：**四种 fail-loud 形状自动摘除**——录制被删（404「录制不存在」）、已归档（400）、
  请求体超上限（413）、越权/跨租户（403）。后端刻意不静默（"静默不录 = 用户以为录上了"），
  前端不摘开关只会让业务请求接连失败；业务自身的 404/400/403 **不误摘**（msg 形状收窄
  + 单测反控）；自动摘除后 `lastDisarm` 留落点（recordingId + reason + baseStepCount），
  详情抽屉据此刷新真实步数；
- 状态生存期：**sessionStorage 会话级**——整页刷新恢复（徽标跟着回来，静默续录与
  静默停录都被堵死），关标签页即停（安全侧默认），坏 JSON/非法 id 一律丢弃不当"在录"；
- 停录 delta 基准取自服务端详情（arm 时的 steps.length），不认前端本地计数。

**新增 `src/components/OpRecordingIndicator/index.vue`**（全局徽标，layout 挂载）：
红点脉动 + 录制名 + mm:ss 计时；**容器 pointer-events:none、只有停止按钮可点**——
徽标悬浮在业务之上但绝不拦任何一次点击（采集恰恰常发生在弹窗提交上）。

**录制页（views/tool/recording/index.vue）**：

- 详情抽屉「开始/停止采集」：正录本条⇒停止；在录别条⇒确认后切换（切换不连弹两条）；
  归档态禁用 + tooltip（后端会拒收，界面不让它点得响）；本页删除正录中的录制时就地停录
  （不等下一次业务请求吃 404 连累真实操作）；
- 详情抽屉「添加一步」：复用步骤编辑对话框（editingStepId=null 即追加模式），
  提交走 appendStep——API/界面不对称收口；
- 回放竞态三修：`replayGuard`（createLatestGuard）贯穿 submitReplay/pollRun/openRun，
  每轮先查 ticket，关掉即作废；轮询**连续 3 次**失败才收场（收场话术指向"运行记录"，
  不谎称失败）；`viewingHistoryRun` 让历史运行查看时 footer 只剩「关闭」；
- 视觉两处：lastRun 标签挂 lastRunTime tooltip；步骤体挂全文 tooltip。

**i18n**：zh-CN / en-US 各 +16 键（capture 族 + stepAdd + replayPollAbandoned）。

### 2.3 测试（全部真浏览器/真后端）

- **单测**：`opRecordingCapture.test.ts` **22 条双向**（方法过滤/排除前缀同源/显式头
  不覆盖/未装备零动作/四种自动摘除形状/业务失败不误摘/lastDisarm 落点/sessionStorage
  恢复与坏形状丢弃/停录后清空——播种与断言全走 webStorage 通道）；录制视图既有 6 文件
  75 例全绿；i18n 键全等校验通过；全量 **2698 例全绿**（见 §2.3 末条）；
- **e2e（main F158 定向 --feature=158）**：首跑 17/19，两处失败根修后 **19/19 全绿**：
  - ⑰ UI 采集开关全链 `a=true put1=200 steps=2 c=true del=200 put2=404 badgeGone=true`
    ——a) 抽屉开始采集→全局徽标出现；b) 偏好页真实写（**走全站 axios 携带开关头**）→
    服务端采集成步骤（stepCount 1→2，只认服务端 stepCount）；c) 整页刷新→徽标随
    sessionStorage 恢复→点停止→徽标消失；d) 再开采集→API 删该录制→下一次业务写吃
    404→**徽标自动消失**（响应侧守卫，不等用户手动停）；
  - ⑱ 「添加一步」UI 链 `post=200 count=3`——对话框→填路径→保存→步数 2→3；
  - 首跑两条失败的根因与修：⑰ 偏好保存形状照抄 F106 ③——开关点击**不**自动保存，
    要点「保存」才发 PUT（首跑只点了开关，PUT 没发）；⑱ ⑰ 失败后页面停在偏好页，
    reload 只会重载当前页 ⇒ 显式 goto 录制页；
  - ⑰-d 故意制造的那条 404 已由网络通道逐条对账（不计 console 噪声）。
- **门禁（变化面）**：vuetsc PASS（新代码 0 新增类型欠债）、actgate PASS（355.7s 全站
  复跑，对账行仍 `后端页面 60 / 清单 71 ⇒ 缺口 0（豁免 0）/ 冗余 11（豁免 11）`——
  **新按钮全在抽屉内**，关闭时不在 DOM，动作清单本来就只扫页面工具栏与行内面，
  新动作的点击证据由 F158 ⑰⑱ 提供）、prettier PASS（首跑抓到 3 个未格式化文件——
  新组件 + 两个漏跑格式的编辑文件，--write 清零后复绿）、prettiersynth PASS；
- **两条全站静态守卫把首版实现拦了下来（守卫价值再实证，修实现而不是登记豁免）**：
  - `webStorage.guard`（"面内裸存储访问必须 0 处"）抓到采集模块直写
    `window.sessionStorage` ⇒ 重构为走全站唯一通道 `utils/webStorage.ts`
    （隐私模式/配额满的降级通道内已有，模块自备的 try/catch 整段删除；测试播种同走通道）；
  - `visiblePolling.guard`（"未登记的 setInterval 必须 0 处"）抓到徽标计时裸写
    `setInterval` ⇒ 改走唯一周期通道 `useVisiblePolling`（useUptimeClock 同款先例：
    每秒推显示量、隐藏自停、回前台补一拍、墙钟差现算节流不损正确性），并按承诺面
    惯例登记进 WIRED（b156 同批形状）；
- **全量前端单测**：修复后 273 文件 / **2698 例全绿**（含两条守卫真实树判据复绿）；
- **产物链**：源码改动 ⇒ build:embedded + sync:embedded（入口 index-DKTrH6Uq.js →
  prettier 复格式后 index-CLEMCRMG.js → 通道重构后最终 **index-iO-OeaeH.js**），
  actgate 产物预检"新鲜且与服务一致"；**F158 在最终字节上复跑 18 判定 0 失败**
  （test-report.json 核对），⑰⑱ 结论与首绿逐字相同。

## 3 录制回放通道矩阵（本轮盘点结论，替代"还有什么更好的方式"之问）

| 通道 | 录入 | 回放 | 状态 |
|---|---|---|---|
| UI 采集 | 详情抽屉开开关，此后的写操作自动成步骤 | 同一条链 | **本轮新增** |
| API 写入 | `X-Record-Into` 头 / appendStep | `POST /replay`（dryRun 预检） | b147 起在 |
| 脚本导入 | 导出 JSON 回灌（整条事务） | 同上 | b147 起在 |
| 脚本导出 | — | curl（shebang+遇错即停）/ .http（@base/{{var}}）/ JSON | b147 起在 |

不引入的新方式（按实说明）：浏览器扩展/代理层抓包——采集已由服务端 HTTP 边界统一
完成（脱敏/剥凭据/排除前缀/步数上限全在一处），再加一层客户端抓包只多出一条要维护
信任边界的通道；后端"从操作日志转步骤"——UI 采集已覆盖"人在界面上操作"的主路径，
oper_log 反哺属于批处理语义，需要时另立批次评估。

## 4 按实登记

- **N-167-A 维持**：cargo 瞬态连续三轮未复现（本轮未跑 cargo——axum 零改动）；
- **N-169-A 维持**：类型欠债 502（跨批工程；本轮新代码经 vuetsc 证明 **0 新增**）；
- **N-170-A 结案**（§1.1 根修 + 全套件泄漏面清查）；
- **N-170-B 结案**（§1.2 判据化 + 全表扫描 0 存量）；
- **N-171-A（新，低优先）**：F158 ⑰⑱ 的新动作点击证据以 main 数据集为载体，
  actgate 的承诺面（perRoute.ev / evidencePoints）不覆盖抽屉内动作——若未来把
  抽屉动作纳入清单扫描面，需要先扩采集器（本轮不动尺，如实记账）。

## 5 文档面

- RUN-RECIPE §3.146（采集开关接线契约：前缀同源/自动摘除/sessionStorage/delta 基准）；
- 本台账；current-baselines.json source 追加；AGENTS main/actgate 行首段追加；
  TESTING b171 bullet。

## 7 悬挂提交审计

lint-staged 两条备份（3563057 / 9991fb3）逐条回查后归档：

- **3563057**（4c389c4 提交时的备份）：**staged 面树哈希尺成立**——`git diff 3563057
  4c389c4 -- src/` 空输出。整树 diff 不为空的原因如实记档：stash 是全工作区快照，
  含当时尚未提交的 tests/e2e 变化（后由 4bc4023 落库），所以这枚的尺必须取 staged 面
  ——与 a2dc51c7（整树同数）的差别写进 disposition；
- **9991fb3**（4bc4023 提交时的备份）：**整树树哈希尺成立**——diff 空输出；
- 归档链父辈 = 旧归档 ref + 各自备份（**累积覆盖**，rev-list 须含 archived 段全部枚
  ——首版包装链没接旧 ref 被覆盖判据当场判红，重置重建后复审覆盖 112 枚通过，
  被取代的空包装 4c3689d 按实登记为作废）；archived 110→112、dispositions 112→115；
- 复审：`✅ 无新增不可达提交`（其余 2 枚为基线在册成员）。
