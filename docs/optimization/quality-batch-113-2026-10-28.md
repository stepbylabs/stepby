# 批一百一十三（b113）——前端交互纪律三族：组件尺寸单一事实源 / 轮询纪律 / 未保存内容保护

- **轮次档位**：**增量轮**（下一次全量 = b120）。本轮只跑受影响链路与静态/文档/数据面判据；
  未整跑 main / deep / a11y / 80 把电池中的非受影响项，理由与文件集合证据见 §4.2、§5。
- **范围**：`stepby-vue`（3 个新 utils/组合子 + 1 个静态守卫 + 5 个页面接线 + 7 个测试文件 +
  i18n 3 键 ×2 语言）；`stepby-axum` **零改动**（后端未重建、未重启，`:8080` 同一进程）。
- **主题**：本批三族缺陷形状不同，但都属"**用户动作与结果之间少了一层**"：
  ① 尺寸切换靠整页重载生效（用 O(n) 的重载代替响应式）；
  ② 轮询用三种写法各错一次（不看隐藏 / 恢复不补采 / tick 空转）；
  ③ 设计器的内存态画布在三条离开路径上**静默丢弃**未保存改动。

## 0. 本轮改了什么（一览）

| # | 面 | 原缺陷（诚实描述） | 落地 |
|---|---|---|---|
| T1 | 新增 `utils/elementSize.ts` | 尺寸值域（`large/default/small`）散落在 `app.ts` 的类型注释、`SizeSelect` 的模板字面量与 `App.vue` 的 cookie 读取三处，谁也不校验；视口兜底（移动端 `large`）只在 `App.vue` 里写了一次 | 单一事实源：`ELEMENT_SIZES` / `normalizeElementSize`（值域外 → `''`）/ `resolveElementSize(pref, isMobile)`（未设置时桌面 `default`、移动 `large`） |
| T2 | `store/modules/app.ts` | `size: Cookies.get('size') \|\| 'default'`——怪串原样进 state（会被喂给 `el-config-provider`）；`setSize` 不校验 | `size: normalizeElementSize(...)` 只存**用户偏好**（`''` = 未设置）；`setSize` 值域外直接忽略、不落 cookie |
| T3 | `App.vue` + `components/SizeSelect` | **一次样式选择换一次整页重载**：根因是 `App.vue` 读 `Cookies.get('size')`（非响应式），store 里的 `size` 一次都没被消费 | `App.vue` 改读 `appStore.size` 并经 `resolveElementSize` 计算（`useWindowSize` 跟随视口）；`SizeSelect` 去掉 `location.reload()`，同一份 `size` computed 高亮当前档 |
| T4 | 新增 `utils/fullPageReload.guard.test.ts` | "改状态却让整页刷新去拾取"这一族此前没有任何判据（`location.reload` 全仓 5 处，四处合理、一处是缺陷） | 静态守卫：代码里的 `location.reload()` 必须逐条在白名单并带自足理由、条目必须仍命中；另加两条接线反查（App 必须消费 `appStore.size`、SizeSelect 不得再重载） |
| T5 | 新增 `composables/useVisiblePolling.ts` | 轮询纪律此前散在四处、**四种写法**：server 页裸 `setInterval(2s)`（隐藏照跑：后台每分钟 30 次请求）；`useAutoRefresh` 隐藏暂停但恢复只重排、不补采；report/view 只在排期那一刻看 `document.hidden`（隐藏时改间隔 ⇒ **永远不再启动**）；task 页 tick 到了才跳过请求（后台空转、回来还要等满 5s） | 单一实现：隐藏即停、**可见立即补一次**、递归 `setTimeout` + 在途闸（慢请求不叠加）、间隔 0 = 关闭、卸载即停 |
| T6 | `useAutoRefresh` / `server` / `report/view` / `task` 五处接线 | 同上 | 全部改走 `useVisiblePolling`：`useAutoRefresh` 退化为薄封装（immediate 语义保留）；server 页删除手写 timer；report/view 删除手写递归定时器（顺带修掉"隐藏时改间隔永不启动"）；task 页改为按 `hasRunningTask` 派生 interval |
| T7 | 新增 `composables/visiblePolling.guard.test.ts` | 上述四种写法在代码里长得完全不同，抓写法等于永远漏下一种 | 判据换形：**周期取数的站点必须经由唯一实现**（四个站点接线反查）+ `setInterval` 全仓白名单（纯本地计时逐条带理由、必须仍命中）+ 唯一实现三条纪律（隐藏检查 / 可见补采 / 在途闸） |
| T8 | 新增 `composables/useUnsavedChangesGuard.ts` | 报表设计器是"改即生效"的内存态：加卡片、排序、改标题/字段/宽度都不落库，只有「保存」才写。改造前**切大屏、切模式、离开页面**三条路径全部静默丢弃改动 | 组合子统一两条通道：路由离开 → `confirmAction`（取消折叠成 false）；刷新/关标签 → `beforeunload`（脏了才 `preventDefault`）；卸载即摘监听 |
| T9 | `views/report/designer/index.vue` | 大屏下拉 `v-model="selectedId"` 会**在确认框还开着时就换掉选中项**；新建后会自动切到新大屏（同样丢改动）；`handleCreate/handleSave` 无脏判定 | 快照比对（`savedSnapshot` = 最近一次加载/落库的画布 JSON）：`isDirty` 由 `canEdit && 已选大屏 && 快照不等` 派生；下拉改**受控 + 确认**（取消时 `selectEpoch++` 重建下拉复位显示值）；加载失败与删除后同步落快照（失败不算脏，避免假警报）；`defineExpose({ hasUnsavedChanges })` 供外层问话 |
| T10 | `views/report/view/index.vue` | 设计态 `v-if` 卸载设计器，切回运行态没有任何提示 | 模式切换改受控 + 确认：`designerRef.hasUnsavedChanges()` 为真时先问；取消则 `modeEpoch++` 重建 radio-group 复位显示值；确认后照旧 `refreshAll()` |
| T11 | i18n | — | 新增 `rp.unsavedSwitchConfirm` / `rp.unsavedLeaveConfirm` / `rp.unsavedDiscardConfirm`（zh/en 同步，逐条说清"哪个动作、会丢什么"） |

## 1. 立项依据（先量后写，逐条指到证据）

### 1.1 尺寸切换：整页重载是被 `Cookies` 逼出来的

改造前 `components/SizeSelect/index.vue`：

```ts
const handleSetSize = (size: string) => {
  appStore.setSize(size)
  location.reload()          // ← 让新 cookie 生效的唯一手段
}
```

`store/modules/app.ts` 里 `size` 是个能写没人读的字段；`App.vue` 的

```ts
const size = Cookies.get('size') || (isMobile ? 'large' : 'default')
```

在一次渲染里读一次 cookie，**没有任何响应性**。于是"换一档尺寸"的代价是：整页重载、
认证链（getInfo → configKey → getRouters）重跑、全部 chunk 重新执行、弹窗/筛选/滚动位置全丢。
本批的 e2e 判据已改成"不重载也必须生效"（§3.2 的 `deep M30`）。

### 1.2 轮询：不是"少了 hidden 判断"，是四种写法各有各的坏法

| 站点 | 改造前 | 用户/服务端看到什么 |
|---|---|---|
| `views/monitor/server` | `setInterval(loadServer, POLL_INTERVAL)`，完全不看 `document.hidden` | 后台标签页每分钟 30 次请求；曲线只有 60 个点，**全部采在没人看的时候** |
| `useAutoRefresh` | 有隐藏暂停；`onResume` 里只 `setup()`（重新排期） | 切回来看到的是切走那一刻的数据，还要等满一个周期 |
| `views/report/view` | `scheduleRefresh()` 只在**排期那一刻**判 `document.hidden` | 隐藏期间照常轮询；而"隐藏时把间隔从 0 改到 10s"时 `if (!document.hidden) schedule()` 直接返回 ⇒ **永远不再启动**（没有任何 `visibilitychange` 监听能叫醒它） |
| `views/system/task` | timer 恒跑，tick 到了 `if (document.hidden) return` | 后台空转；回来还要等满 5s 才可能看到新进度 |

四种写法在同一份代码里并存，说明缺的不是一次修补，而是一条通道。统一口径里**刻意不做**
"恢复时必须离开 N 秒才刷新"：那只会让"刚切走 3 秒回来"的页面显示 3 秒前的数据，
省下的只是一次请求；要节流应当由调用方把 interval 调大。

### 1.3 未保存改动：三条离开路径，零提示

改造前 `views/report/designer/index.vue` 的写面是纯内存态（`charts.value`），只有
`handleSave` 落库。而离开路径有三条，全部直接销毁：

1. 大屏下拉 `v-model="selectedId"` —— `watch` 立刻 `loadLayout`，画布被新布局覆盖；
2. `views/report/view` 的模式单选框 —— 切回运行态时 `<Designer v-if="mode === 'design'">`
   直接卸载；
3. 点侧栏/刷新/关标签 —— 组件销毁。

`handleCreate` 还有第四条：创建成功后 `selectedId = res.data.dashboardId` 自动切到新大屏。
这四条路径上用户都**只会看到"画布变空了"**，没有任何一处告诉过他改动还在内存里。

## 2. 落地细节（几处值得单独说清的取舍）

### 2.1 受控下拉/单选框为什么必须配 `key` 重建

`el-select` / `el-radio-group` 的原生行为是：用户点击 → 组件内部更新显示值 → `emit update:modelValue`。
改成 `:model-value` + `@change` 后，若确认框被取消，父层**没有**改 `modelValue`，组件的
显示值却已经变成了用户点的那一项——屏幕在撒谎。Vue 不会因为"父层没变"而重渲染这个组件，
所以用 `selectEpoch++` / `modeEpoch++` 绑定到 `:key` **强制重建**：重建后显示值由
`modelValue` 重新派生，与真实状态一致。代价只是取消那一瞬间丢失下拉里的过滤词，
而"显示值与状态一致"是更高的优先级。

### 2.2 脏快照的锚点选择

`snapshotOf(id, charts)` = `JSON.stringify({ dashboardId, charts })`，比对点在四处：

| 时机 | 为什么在这里 |
|---|---|
| `loadLayout` 成功后 | 快照 = "屏上这份画布就是库里的" |
| `loadLayout` **失败**后 | 失败会清空画布；不落快照就会在切走时弹"未保存改动"——而屏上其实什么都没有（假警报比不提示更坏） |
| `handleSave` **发请求前**取、成功后赋值 | `await` 期间用户仍可继续改；成功后现取会把**没发出去**的改动记成"已保存" |
| 删除大屏 / `selectedId` 清空 | 没有选中项时 `isDirty` 恒假，快照一并清掉 |

`isDirty` 的 `canEdit` 项是权限口径：只读用户看到的画布不可编辑，任何差异都不该拦他离开。

### 2.3 `defineExpose` 用函数而不是 `ComputedRef`

外层（运行页）要在**卸载前**问一句"有没有未保存改动"。若暴露 `isDirty` 这个 ComputedRef，
模板 ref 上它会被自动解包成布尔值，但**类型仍是 ComputedRef**（`if (ref.isDirty)` 恒真，
类型检查也看不出问题）。暴露 `hasUnsavedChanges: () => boolean` 后调用点拿到的是当下布尔值，
类型与运行时一致。

## 3. 判据与测试

### 3.1 新增/改动的单测与守卫

| 文件 | 条数 | 钉住什么 |
|---|---|---|
| `utils/elementSize.test.ts` | 6 | 值域归一（大小写/空白/怪串/`''`）、桌面与移动兜底、显式偏好优先于视口 |
| `components/SizeSelect/sizeSelect.test.ts` | 4 | **不得整页重载**、store + cookie 同写、桌面默认/移动 large、非法档忽略 |
| `utils/fullPageReload.guard.test.ts` | 5 | 真实树 400+ 文件里未登记重载 0 处；白名单 5 条必须仍命中且理由自足；合成违规必抓；注释/字符串/模板不误报；App 接线反查 |
| `composables/useVisiblePolling.test.ts` | 6 | 按间隔 tick / 隐藏即停 / 可见立即补采 / 在途不叠加 / 0 = 关闭 / 卸载即停 / 回调抛错后继续 |
| `composables/visiblePolling.guard.test.ts` | 5 | 真实树未登记 `setInterval` 0 处（7 条纯本地计时白名单必须仍命中）；四个周期取数站点必须 `useVisiblePolling` 接线；唯一实现三条纪律 |
| `composables/useAutoRefresh.test.ts` | 12（11 → 12） | 旧语义一条不少（错误吞掉但留痕 / 间隔重排 / 0 档 / 卸载），改由**真实 `visibilitychange`** 驱动而非 mock 兄弟组合子；新增"挂载时已隐藏 ⇒ 恢复立即补采" |
| `composables/useUnsavedChangesGuard.test.ts` | 5 | 真 router：脏 ⇒ 导航被中止 / 确认 ⇒ 到达目标页 / 干净 ⇒ 不打扰 / `beforeunload` 两向 / 卸载后两条通道都摘除 |
| `designerPage.test.ts` | 7（4 → 7） | 脏标记跟住落库（加卡片 ⇒ 脏、保存成功 ⇒ 干净、**加载失败不算脏**）、切大屏取消/确认、新建取消/确认 |
| `viewPage.test.ts` | 9（5 → 9） | 设计器脏 ⇒ 模式切换先确认、取消留在设计态、确认后切走并重拉；干净不打扰；两条轮询用例（b113 前半） |

### 3.2 浏览器面判据

- `main.mjs --feature=6,22,97,125`：**37/37 通过、0 失败**，clickfail 0 条。其中
  F97「设计模式切换（designer 内嵌渲染：选择数据集下拉 + 添加图表按钮）」、F125「大屏渲染
  2 卡片按标题渲染」直接覆盖本批改动的两个页面。
- `deep-e2e.mjs --module 30`：**8 ✅ / 0 ❌**，含关键一条
  `尺寸切换: 切换到小尺寸 - .el-button--small 可见=true`——**去掉整页重载之后尺寸仍然真的生效**，
  这是 T2/T3 的核心判据（此前它靠重载兜住，重载一删就会红）。
- `a11y-full.mjs`：**56 路由 / 560 检查 / 0 FAIL**（`App.vue` 与导航栏 SizeSelect 出现在每条路由上，
  故做全站而非抽样）。

### 3.3 变异证伪（四条腿，各自只红自己）

| 变异 | 改动 | 结果 |
|---|---|---|
| A | `useVisiblePolling` 的可见恢复由 `void run()` 改成 `schedule()`（只重排不补采） | 守卫**恰红**"可见恢复必须立即补采一次"，其余 4 条保持绿 |
| B | 往 `views/report/view/index.vue` 塞一条裸 `setInterval(3s)` | 真实树清单 + 接线反查**两条同时红**，点名 `views/report/view/index.vue:179` |
| C | `designer` 的 `isDirty` 恒 `false` | 设计器 3 条（脏标记/切大屏/新建）红，其余 4 条绿 |
| D | 运行页模式切换跳过确认（`&& false`） | 恰红"设计器脏了必须先确认"1 条 |

四次变异均以 `cp` 还原并用 `diff -q` 校验逐字节一致。A 的第一版变异**没被抓住**（守卫用的是
全文匹配 `/run\(\)/`，而 `runNow` 与 `schedule` 的 `setTimeout` 里都有它）——这正是
AGENTS ㊴"锚点不得由别处的字面量供给"的形状；刀口收窄到 `onPauseResume` 段内并加一条
"不得退化成仅重排"的反向断言后，A 才红在该红的地方。

## 4. 验证（增量轮证据）

### 4.1 静态与单测

| 判据 | 结果 |
|---|---|
| `vue-tsc --noEmit` | **0 error**（`strictTemplates` 开启状态下） |
| `eslint --fix`（22 个改动文件，等同 pre-commit 钩子） | **0** |
| `prettier --write`（同上） | 已格式化 |
| `vitest run` 全量 | **169 文件 / 1731 例全绿**（b112 为 163/1691 ⇒ **+6 文件 / +40 例**：新文件 31 例 + 既有文件 +9 例——`app.test` +1、`viewPage` +4、`designerPage` +3、`useAutoRefresh` +1） |
| `e2e_assertion_scan --strict --baseline` | 0 处（基线 0 → 0，**+0**；`main.mjs`/`deep-e2e.mjs` 本批未改） |
| `click-failure-audit --gate` | 通过：deep 9 失败 / 1 未救回 / 已登记 1、main 0 / 0，两路断面 1.5h < 8h |
| `check-perf-budget` | JS gzip 1703.2/1800KB、CSS 79.6/85KB、单图 126.4/140KB，6/6 通过 |
| `md_table_guard` / `doc_heading_guard` | 0 处 / 无重号无悬空 |

### 4.2 产物与浏览器面

- `npm run build:embedded` + `sync:embedded`：20 个文件、跳过 0 个 `.map`，
  入口 chunk `index-C6-8ApK-.js` / **5,846,118 字节**。
- `build-freshness`：`✅ 产物新鲜且服务即产物`（同一枚 chunk 由 main / deep / a11y 三路
  段首预检各自读到 ⇒ 三路跑在同一份产物上）。
- main 子集 / deep M30 / a11y 的具体数字见 §3.2。

### 4.3 数据面（本轮如实标注"不作数"的两把）

| 判据 | 窗口 | 读数 | 结论 |
|---|---|---|---|
| `backend-log-audit --gate` | `08:00–08:15Z` | 252 条 / WARN 1（已登记）/ **未登记 0** / 非 tracing 0 / 停顿 0 | **UNRUN**：窗口与最近一次 deep 全量轮自证窗口（`04:42–05:33Z`）不相交 ⇒ 允许表里 witness 属其它模块的负路径结构上不可能出现（"未命中 14"是窗口选错）。窗口内的真实读数（未登记 0）照记 |
| `oper-log-audit --gate` | `08:00–08:15Z` | **11 条操作 / 0 条失败** / 未登记 0 | **UNRUN**（同上口径闸）。窗口内失败面本来就是 0 条 ⇒ 没有待登记的负路径 |

这两把的要求是"窗口内**每一条**已登记负路径都要被命中"，而增量轮只跑了 4 个 main 功能 +
M30 + a11y，其它模块的负路径本来就不会出现——属 AGENTS ⑯(c)"没跑"而不是"该撤销"。
登记面的完整性由 b110 全量轮保证；b113 只对**本批窗口内**的"未登记"作答（0 条）。

## 5. 已知缺口与本轮刻意不做的事

| 编号 | 事项 | 理由 |
|---|---|---|
| N-113-A | 设计器仍**没有**草稿自动保存 | 会改变数据面语义（库中出现"用户没点保存的内容"），属另立项；本轮先把"丢改动时用户看得见"补齐 |
| N-113-B | 大屏下拉的"未保存"判定按 JSON 字符串全等 | 属性面板改回原值（例如把标题改回原文）仍算脏。用结构 diff 才能分辨，但代价（深比较 + 字段白名单）与本轮收益不成比例 |
| N-113-C | `useSessionTimeout` 等 7 处 `setInterval` 保留 | 它们是纯本地秒表或**必须持续**的安全计时（空闲超时在后台照常计时才是正确语义），已逐条登记进守卫白名单并带理由；新增周期取数若绕过 `useVisiblePolling` 会当场红 |

## 6. 收口面（提交与悬挂审计）

### 6.1 树哈希（㊲：权威轮测的字节 == 提交的字节）

| 仓 | 提交 | 提交前 `git write-tree` | 提交后 `HEAD^{tree}` | 一致 |
|---|---|---|---|---|
| `stepby-vue` | `7f5487ff5a21f75c0e47e727003ce30e7c8fd52e` | `2290024550d4ca55ce946445ce9cc7226bcce422` | `2290024550d4ca55ce946445ce9cc7226bcce422` | ✅ |
| 根仓 | `693c8d3408c3935de66e5a8f295a586d3992e66d` | `cda9689a04e2f38a260aa98d153e6dbe1ed1f14e` | `cda9689a04e2f38a260aa98d153e6dbe1ed1f14e` | ✅ |

（根仓这一枚覆盖：`AGENTS.md` / `TESTING.md` / `current-baselines.json` / 本台账 / `dangling-audit-baseline.json`
/ `stepby-vue` 指针。提交前 `git write-tree` 与提交后 `HEAD^{tree}` 逐字符相同 ⇒ 根仓钩子同样一字未改。）

前端这一枚的含义要说清：**全量 vitest / vue-tsc / eslint / 构建 / 三路浏览器判据都跑在
`2290024550…` 这棵树上**，钩子（`eslint --fix` + `prettier --write`）在提交时一字未改——
本轮提交前已手跑同一组命令，所以"跑过的"与"提交的"是同一棵。

### 6.2 lint-staged 备份的定性、归档与登记（㉙）

- 备份：`0a8fde07bd56b76edc5c3a6dc700c2188440e099`（`WIP on main: fb7e3ec …`，`7f5487ff` 提交时生成）；
- **内容定性**：`^{tree}` 与提交后 `HEAD^{tree}` **逐字符相同**（`2290024550…`），
  `git diff --name-only 0a8fde0 HEAD` = **0 文件** ⇒ 结构上不可能携带未提交内容（比 b86 那套分层回查便宜得多）；
- **归档**：`git commit-tree HEAD^{tree} -p a989d75 -p 0a8fde0` ⇒ 新 tip `08384875b3e3…`，
  `refs/archive/lint-staged-backups` 前移；`archived` 46 → **47 枚**逐枚 `rev-list` 核对；
- **登记**：证据写进 `dispositions`（47 条，每条 ≥12 字符、无 `同上` 类指代）后 `--update-baseline`；
  工具先打 `ℹ 归档事实待登记：stepby-vue 1 枚（首枚 0a8fde07b）⇒ 本轮由 archived 段的自动并集写入`
  （N-107-F 的登记通道这次是**正着用**的：归档先发生、基线后登记，自动并集把它收进去）；
- **复跑**：三仓不可达提交 **0 枚**、`✅ 无新增不可达提交`；`--selftest` 保持 38 条双向（本轮未改工具本体）。

### 6.3 本批"没跑"的判据与理由（㉖/⑯(c) 的收口口径）

| 判据 | 状态 | 理由 |
|---|---|---|
| 80 把门禁电池 | 未整跑 | 增量轮（下一次全量 b120）；本轮未增删门禁，`--count` 仍 **80** |
| `backend-log-audit` / `oper-log-audit` | **UNRUN**（口径闸） | 增量轮只跑了 4 个 main 功能 + M30 + a11y，其余模块的负路径结构上不会出现；窗口内读数已如实记录（未登记 0 / 失败 0），登记面完整性由 b110 全量轮保证 |
| Rust `fmt` / `clippy` / `libtest` / `seed_diff` | 未跑 | `stepby-axum` 与 `governance`/`migration` **零改动**（`git status` 干净），后端 exe 未重建、`:8080` 同一进程 |
| `ts_export_audit` / `cfgparity` | 未跑 | 同上：无 Rust 面改动（这两个判据的输入是 Rust 源码与生成物） |
