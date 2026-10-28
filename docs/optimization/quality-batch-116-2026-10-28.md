# 批一百一十六质量台账（2026-10-28）——公告实时推送的浏览器级判据、横幅跟随与"事件 vs 复用"语义

**档位：增量轮**（未整跑 80 把电池、未跑 a11y 全站；受影响判据与静态面逐把实跑，理由见 §5）。

## 1. 立项与取证

b100 给公告加了服务端实时推送（`add/edit/delete` 向同租户广播 `notice` 帧），后端有集成测试
（`integration_tests::ws`）、前端有 store 单测，但**整条链路在真浏览器里没有任何判据**：

```
$ grep -n "framereceived\|page.on('websocket'" tests/e2e/*.mjs tests/e2e/**/*.mjs
（0 处）
```

补判据的过程连出三处真实缺陷（不是"顺手改"，都是判据先红/先无覆盖才暴露的）：

| # | 缺陷 | 取证 |
|---|---|---|
| 1 | `AnnouncementBanner` 只在挂载时取一次"最新 1 条公告"，之后对 WS 推送、删除、关闭全无反应 | 组件源码 `onMounted → loadAnnouncement()` 是唯一取数点；删除最新公告后横幅继续显示一条**已不存在**的公告，"查看详情"跳到查不到它的列表 |
| 2 | 空结果路径 `if (rows.length === 0) return` **不收回**已显示的横幅、不清文案 | 旧实现直接 return；`visible/message/noticeId` 保持上一次成功时的值 |
| 3 | 回落到"用户已关闭过的公告"时也留着上一条的文案 | dismiss 分支同样直接 return，屏幕停在旧 notice 的文本上 |
| 4 | `refreshTopNotices` 的 promise 复用会**吞掉在途期间到达的新事件**：在途请求读的是事件之前的数据集，第二次变更要等下次交互才可见 | 铃铛角标在"连续两条公告"场景少 1；本轮新增 `refreshTopNotices(trailing)` 与单测复现 |

缺陷 1–3 属 b90 §2"陈旧数据当现状"家族在全局横幅上的断面；缺陷 4 是 b100 实时推送让"并发刷新"
从罕见路径变成常规路径之后才可达的（此前只有用户手动刷新，两条事件撞在途几乎不会发生）。

## 2. 实施

### 2.1 `src/store/modules/notification.ts`（WS 侧）

- 新增 `noticeEventSeq` 与 `_markNoticeDataChanged()`：**只在"服务端可能改过公告数据"时递增**——
  WS `notice` 帧（published/updated/closed/deleted）与**重连**。
- `hasConnectedOnce` 区分首次连接与重连：首次连接不记（首屏取数由消费方挂载时自己做，
  记一记就是给全站每次导航多打一次请求）；`disconnect()` 是会话边界，复位该标记。
- `onNotice` 改用 `refreshTopNotices(true)`（trailing，见 2.2）；`onOpen` 保持默认（去重）。

### 2.2 `src/store/modules/notice.ts`（铃铛数据源）

- `refreshTopNotices(trailing = false)`：在途时默认仍复用（并发去重不变），`trailing=true`
  只给"事件调用方"用——在当前轮结束后**补取一轮**（`refreshQueued` 循环），把"事件到达"落到状态上。
- `clearAll()` 一并复位 `refreshQueued`。

### 2.3 `src/components/AnnouncementBanner/index.vue`（横幅）

- 监听 `notificationStore.noticeEventSeq` 重取最新公告（**不**监听通用刷新：铃铛弹层打开/标记已读
  也会刷新顶部公告，一并跟随会让全站每次导航多打一次 `pageSize=1` 请求）。
- `hideBanner()` 统一清空 `visible/message/noticeId`：空结果与 dismiss 回落都走它。
- `loadSeq` 后发先回守卫：公告连发（发布后紧接着改/删）时旧响应不得覆盖新响应。
- 失败保留上一次成功的内容（失败即清空会把"曾经有公告"变成"没有公告"），仅 DEV 留痕。

## 3. 单测（最终字节，vitest 全量）

`node node_modules/vitest/vitest.mjs run --reporter=dot` ⇒ **174 文件 / 1775 例，EXIT=0**（30.65s）。

本批新增/修改：

- `src/components/AnnouncementBanner/index.test.ts` **新建 7 例**：请求形状（noticeType=2 /
  status=0 / pageSize=1 / createTime desc）/ 紧急标题走 warning / 变更信号后重取并更新 /
  空结果收回并清空 / 回落已关闭公告收回 / 后发先回 / 卸载后不再取数。
- `src/store/modules/notification.test.ts` **+3 例**（事件序）：每个 notice 帧都递增（四类 action
  同权）/ 首次连接不递增、重连补一记 / 显式 disconnect 后下次连接不再算重连；
  并在既有 open/notice 用例里钉住**调用参数**——`onOpen` 不得带 trailing、`onNotice` 必须带。
- `src/store/modules/notice.test.ts` **+1 例**：`trailing` 在途补取（默认并发去重那条保持原样）。

**盘上变异（每条各自只红自己那条，其余全绿；还原后 `diff -q` 逐字节一致）**：

| 变异 | 改回缺陷形状 | 结果 |
|---|---|---|
| A | `if (!notice) { hideBanner(); return }` → `if (!notice) return` | 恰"空结果收回"1 条红（6 passed） |
| B | 删掉 `if (seq !== loadSeq) return` | 恰"后发先回"1 条红（6 passed） |
| D | `while (this.refreshQueued)` → `while (false)` | 恰"trailing 补取"1 条红（15 passed） |
| E | `refreshTopNotices(true)` → `refreshTopNotices()` | 恰"notice 回调"1 条红（25 passed） |

## 4. e2e（浏览器级判据）

### 4.1 新增判据（`tests/e2e/deep-e2e.mjs` M25「25.8a 公告实时推送」）

先挂 `page.on('websocket')` 再重建页面（页面级监听只捕获 attach 之后建立的连接），随后：

1. 重建后**恰好一条** WS 连接（b100"CONNECTING 防重入"的浏览器侧锁）；
2. 建公告（API，status=0）⇒ 收到 `type=notice / action=published` 帧（标题 + noticeId>0）；
3. 铃铛角标**无刷新 +1**（WS → listTop → store）；
4. 横幅**无刷新**切到新公告（另取"最新 1 条公告"口径，与 listTop 不同源）；
5. 删公告 ⇒ 收到 `action=deleted` 帧；6. 角标回落到基线；7. 横幅不再显示该公告。

"无刷新"是**运行时事实**：链路首部注入 `window.__b116NoReload`，断言时回读——不是靠"我们没调
reload"这种写法推断。读取一律走一次 `page.evaluate`（`locator.innerText()` 自带 actionability
等待，元素不存在时会干等 30s，b88 §9 的同一条教训）。

### 4.2 结果与变异

- 最终字节（入口 `index-DULuzWtZ.js` / 5,848,211 字节，段首预检"新鲜且服务一致"）：
  **M25 ✅25 / ❌0**（本批 +7：18 → 25），69.2s（`/tmp/b116_deep_m25_final4.log`，
  这是**提交前格式化之后的权威轮**；格式化前同数见 `final2`/`final3`）。
- **盘上变异 C**：摘掉横幅的 `watch(noticeEventSeq)` → 重建产物 → 复跑 M25：
  **✅24 / ❌1**，红的正是"横幅无刷新切到新公告"（其余 6 条照常绿）——
  这条判据确实能区分"实时跟随"与"只在挂载时取一次"。
  还原（`diff -q` 逐字节一致）后重建并复跑 ⇒ ✅25 / ❌0。

### 4.3 影响面

| 套件 | 范围 | 结果 |
|---|---|---|
| deep | M22 组件功能深度（通知中心） | ✅16 / ❌0（与 b110 同数） |
| deep | M87 逐页动作盲区（公告页/铃铛） | ✅95 / ❌0（与 b110 同数） |
| main | 功能 7 / 21 / 35 / 113（公告+通知中心全链） | **54 / 54，失败 0** |

## 5. 本批未跑与理由（增量轮口径）

- **80 把电池未整跑**：本批未增删门禁（仍 80 把），`stepby-axum` 零改动 ⇒ 后端族判据
  （libtest/clippy/fmt/docgate/cfgparity/prodsynth 等）结构性不受影响；前端侧受影响与静态面
  已逐把实跑（vitest / vuetsc / eslint / assertscan / flagdisc / mdtable / heading / docnum /
  build-freshness，见 §6）。
- **a11y 未跑**：`src/views/**`、`src/router/**`、可访问名零改动（改的是全局横幅的取数时机与两个
  store 的刷新语义，模板结构与 aria 未动）。
- **actgate 未跑**：横幅在 `.fixed-header`（`.app-main` 之外），动作面与基线无关；本批未增删控件。
- **storm / clickfail 未跑**：请求形状未增（横幅仍是挂载时一次 `pageSize=1`；补刷只发生在
  "事件在途撞车"时），M25 无点击动作、无新点击形状。
- **testdata**：M25 的夹具在正常路径与 `finally` 兜底里各删一次（只在首次删除未成功时补删，
  避免重复删除造一条真实失败操作污染 oper_log 审计面）。

## 6. 收口静态面（逐条实跑）

- `vitest` **174 文件 / 1775 例 EXIT=0**（`/tmp/b116_vitest_gate.log`，30.65s，最终格式化字节）；
  `vuetsc --noEmit` EXIT=0（`/tmp/b116_vuetsc3.log`）；`eslint .` EXIT=0（`/tmp/b116_eslint.log`）。
- `build-freshness`：入口 `index-DULuzWtZ.js` / 5,848,211 字节，"产物新鲜且服务即产物"（`/tmp/b116_fresh2.log`）。
- `run-gates.py --only mdtable --only heading --only docnum --only assertscan --only flagdisc`
  ⇒ **PASS 7 / FAIL 0 / UNRUN 0**（`/tmp/b116_gates_static.log`）。
- `run-gates.py --only recover --only nclaim --only pcdisc` ⇒ **PASS 4 / FAIL 0 / UNRUN 0**
  （`/tmp/b116_gates_static2.log`）。
- 基线刷新：`docs/optimization/current-baselines.json` 的 `frontend` 改为 174/1775（本轮实测），
  `source` 写明增量轮口径与"下一次全量轮 deep 预期 1394"。

## 7. 提交面（树哈希与悬挂）

- 提交前悬挂审计（只读，`scripts/dangling_audit.py`）：三仓不可达提交 **0 / 0 / 0**，
  `refs/archive/lint-staged-backups` 覆盖 archived 段登记的 **50** 枚，无新增备份。
- 树哈希与提交号：见 §8（提交后补记）。

## 8. 提交面（提交后补记）

| 仓 | 提交 | 树 | write-tree == HEAD^{tree} |
|---|---|---|---|
| stepby-vue | `8ec25b5` fix(frontend): 公告实时推送驱动横幅跟随，事件刷新不再被复用吞掉（b116） | `ef9d29f2a6b74e3832f981e2b04fb9f76e1cbb8f` | ✅（提交前 `git write-tree` 同一值，lint-staged 一字未改） |
| stepby-axum | 本批零改动 | — | — |
| 根仓 | `c91a63c` docs(quality): 批一百一十六收口——公告实时推送浏览器判据、横幅跟随与事件刷新补轮（b116） | `543c77413462d5cc70de2b7c63ce72f4880ebaad` | ✅（同上） |

**悬挂处置**（㉙/㊲ 流程）：stepby-vue 提交 `8ec25b5` 时 lint-staged 新增备份
`846907a4f5dc33f026765cabd55177a154adecc4`，其 `^{tree}` 与提交后 `HEAD^{tree}` **逐字符相同**
（`ef9d29f2…`）且 `git diff --name-only 846907a HEAD` 为 **0 文件** ⇒ 结构上未携带任何未提交内容；
用 `git commit-tree HEAD^{tree} -p <旧归档 tip ef9f964> -p 846907a` 生成新归档 tip `b7da57f`，
`refs/archive/lint-staged-backups` 前移（`rev-list` 共 492 枚），基线 `archived` 50 → **51**、
`dispositions` 50 → **51**（逐枚自足证据，无"同上"）。复跑审计：三仓不可达提交 **0 / 0 / 0**、
归档覆盖 51 枚、`✅ 无新增不可达提交`。清理（`git gc --prune`）不可逆，处置留人工裁定（b86 N-5）。

**提交后回读**：`git -C stepby-vue rev-parse HEAD^{tree}` = `ef9d29f2a6b74e3832f981e2b04fb9f76e1cbb8f`、
`git rev-parse HEAD^{tree}`（根仓）= `543c77413462d5cc70de2b7c63ce72f4880ebaad`，与上表逐字符相同。
