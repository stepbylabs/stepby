# 批一百零六（b106）质量收口 —— 行内状态开关的并发与结局：10 处乐观更新必须可回滚、详情加载不得双发也不得崩页

> 档位：**增量轮**（按 2026-10-27 福哥定的节奏，全量 main/deep/a11y + 80 把电池排在 b110）。
> 完成日期：**2026-10-28**（浏览器面 UTC 01:23–01:31，见 `_logs/b106_main_subset2.log` / `_logs/b106_a11y.log`）。
> 本批是**纯前端**批次：`stepby-axum` 零改动（`git status` 为空），Rust 未重跑 lib tests。

## 0. 结论表

| 项 | 落点 | 结果 |
|---|---|---|
| 行内状态开关（启停）行级互斥 + 在途态 + 三出口回滚 | 10 个页面接 `useRowActionGuard` | 连点只剩一次确认、一次请求；取消/被挡/失败都回滚到服务端真实态 |
| 报表订阅两页补确认框 | `report/sub/index.vue`、`SubReportSection.vue` | 此前**点一下就改状态**（无确认），现与其余 8 页同口径 |
| `useCrudTable.handleUpdate` 双发与崩页 | 同步闸 `updateBusy` + 缺 `data` 守卫 | 在途重复点击只发一次 GET；`data` 缺失不再把 `form.value` 置 `undefined` 开弹窗 |
| 判据 | `useRowActionGuard.test.ts` 派生采集面 + 合成双向 | 真实树 133 个 `.vue` → 12 个已知开关页；4 支合成违规必抓、2 支不误报 |
| 单测 | vitest 全量 | **140 文件 / 1558 例**全绿（+3 例，0 新文件） |
| 浏览器面（最终产物） | main 受影响 9 功能 + a11y 全站 | main **102/102、❌0**；a11y **56 路由 / 560 检查 / 0 FAIL** |

## 1. 立项取证（为什么是这一族、为什么本轮没有后端改动）

### 1.1 后端排查：能修的"静默失败 / 租户作用域"已在本轮之前收口

逐项复查后**没有新增缺陷**，因此后端零改动（按"不为了凑数改代码"的纪律）：

- 用户、角色、租户、域名、报表、订阅、限流、WebHook 的 `changeStatus` 类端点全部经服务层
  守卫 + 行级 `tenant_scope`（`src/common/tenant.rs` 的归属校验）；
- `monitor:alert:` 属**平台专属**前缀（`src/common/tenant.rs:144`），告警规则不走租户谓词而是
  平台专属门控——这是既定口径，不是漏网；
- 租户能力位 `tenant_features(...)` 在登录/剪枝路径**每次实查**
  （`src/service/auth_service.rs:1585`、`:1650`），不存在"缓存陈旧导致越权"的窗口。

### 1.2 前端：状态开关是"乐观更新 + 异步确认"的最危险组合

`el-switch` 的行为是**先改 `v-model`、再触发 `@change`**。于是"动作没落地"有三条出口
（被并发挡掉 / 用户取消 / 接口失败），每一条都必须把开关翻回去；没有行级闸时：

- **连点两次 = 两个确认框 + 两次 PUT**，两个响应的到达顺序决定界面终态，可能**与服务端终态相反**
  （旧 `monitor/job` 页就是 `.then(confirm).then(api).catch(revert)` 的形状：第二次点击会先
  `revert` 再执行，回滚值本身也是"与当前相反"推出来的）；
- 十个页面各自为政：有的只用全局 `switchLoadingId`（同一时刻只能锁一行，且看不出是哪一行在飞）、
  有的连在途态都没有；
- **报表订阅两页最严重**：行内启停开关**没有确认框**，点一下直接发 PUT——用户手滑即变更投递状态。

### 1.3 `useCrudTable.handleUpdate`：双击双发 + 缺数据崩页

- 旧实现每点一次就 `reset()` 一次表单并再发一次详情 GET，只在响应回来时用版本号丢弃旧响应
  （无副作用但白打请求，行内"修改"与工具栏"修改"两个入口都可达）；
- `data` 缺失（记录被并发删除 / 后端返回 `data: null`）时旧实现把 `form.value` 置成
  `undefined` 并**照样打开弹窗**，模板一读 `form.xxx` 整页崩（ErrorBoundary 接管）。
  b105 台账 N-105-B 曾把双击登记为"优先级低"，本批连同崩页一起收口。

## 2. 落法

### 2.1 统一接线形状（十页同一份组合子）

每页都是同一段形状（`monitor/job/index.vue:419` 起、`tenant/index.vue:697` 起为例）：

```ts
const { runningIds: statusLoadingIds, guarded } = useRowActionGuard<number>()

async function handleStatusChange(row: Job): Promise<void> {
  const oldVal = row.status === '0' ? '1' : '0' // 乐观更新后，"原值"就是当前值的反面
  const executed = await guarded(
    row.jobId!,                                  // 行级 key：同一行互斥、不同行互不影响
    () => modal.confirm(t('job.tip.confirmChange', { text, name: row.jobName })),
    async () => {
      try {
        await changeJobStatus(row.jobId!, row.status!)
        modal.msgSuccess(text + t('common.success'))
      } catch (e) {
        row.status = oldVal                       // 接口失败：先回滚，再把错误交回组合子
        throw e
      }
    }
  )
  if (!executed) row.status = oldVal              // 被挡掉 / 取消：回滚
}
```

- 模板侧**状态开关本身**绑在途 `:loading`（不是页面任意处出现 `:loading` 就算），
  例如 `job/index.vue:115` 的 `:loading="statusLoadingIds.includes(scope.row.jobId!)"`；
- `tenant/index.vue` 的 `confirmAction` 返回布尔（不 reject），接线时适配成 guard 的
  confirmed（`if (!ok) throw new Error('cancelled')`），语义仍是"取消 ⇒ 回滚"；
- `webHook` 的行 key 是 `String(row.id)`（`useRowActionGuard<string>()`），`rateLimit` 的
  开关绑定 `row.enabled`（布尔），其余为数值 id；
- `report/sub/index.vue:377` 与 `SubReportSection.vue:318` **补上了确认框**，与其余 8 页同口径；
  i18n 键 `report.sub.tip.confirmStatusChange` 同批加入 `zh-CN` / `en-US`（键集对等由现有
  i18n 守卫钉住）。

十页清单（均在本批 `git diff` 内）：

| 页面 | 行 key | 变化 |
|---|---|---|
| `src/views/monitor/job/index.vue` | `jobId` | 行级闸 + 在途 loading + 三出口回滚 |
| `src/views/system/role/index.vue` | `roleId` | 同上（原仅全局 loading） |
| `src/views/system/user/index.vue` | `userId` | 同上 |
| `src/views/system/tenant/index.vue` | `tenantId` | 同上（`confirmAction` 布尔 → guarded） |
| `src/views/system/tenant/TenantDomainPanel.vue` | `domainId` | 同上 |
| `src/views/system/webHook/index.vue` | `String(row.id)` | 同上 |
| `src/views/system/report/index.vue` | `reportId` | 同上 |
| `src/views/system/rateLimit/index.vue` | `row.id` | 同上（布尔开关） |
| `src/views/system/report/sub/index.vue` | `subId` | 同上 **+ 新增确认框** |
| `src/views/system/report/SubReportSection.vue` | `subId` | 同上 **+ 新增确认框** |

### 2.2 `handleUpdate` 的两道护栏（`src/composables/useCrudTable.ts:527`）

- **在途互斥**：`let updateBusy`（普通变量即够——闸是同步的），进入即置位，
  `finally` 复位；重复点击直接忽略。删掉随之失效的 `updateRequestId`（详情改单飞后
  不再有"旧响应覆盖新数据"的可能，保留就是死代码）。
- **缺数据不得开弹窗**：`data` 缺失 / 非对象时 `modal.msgError(t('common.loadDetailFailed'))`
  且不打开弹窗、不动 `form`（`reset()` 后的初始值保持不变，模板照常可渲染）。

### 2.3 判据：从"写法"上升为"可证伪的形状锁"（`useRowActionGuard.test.ts`）

```text
STATUS_HANDLER      = @change 指向 handleStatusChange|handleEnabledChange|handleSubStatusChange|handleEventEnabledChange
STATUS_SWITCH_TAG   = 逐个 <el-switch …> 整标签
契约（每条独立点名）：① import useRowActionGuard ② 开关标签自身绑 :loading ③ if (!executed) 回滚
                     ④ catch 内先回滚（oldVal）再 throw
```

- **采集面由事实派生**：递归 `src/views/**/*.vue`（真实 133 个，下限 `> 100` 防空转），
  凡"有 `el-switch` 且 `@change` 命中处理器族"的页面进面；
- **承诺面**：`KNOWN_STATUS_SWITCH_PAGES` 12 条（10 个本批页面 + b105 已迁移的
  `monitor/alert` + 豁免的 `webHook/EventCatalogSection`）——页面被删或处理器改名会**从面里消失**，
  由承诺面断言当场点名"需重新登记"，不会静默缩小采集面；
- **豁免活性**：`EventCatalogSection.vue` 用 `:model-value` 而非 `v-model`（成功后才写
  `row.enabled`，没有乐观状态可回滚，且已有按行 loading 与 catch 回滚）——豁免条目必须
  **仍命中采集面**，否则报"应撤销该豁免"；
- **合成双向**：4 支必须抓（无组合子 / 开关没绑 loading / 缺 `if (!executed)` /
  catch 只 throw 不回滚）+ 2 支不得误报（`form.enabled` 的表单开关 / 无 `el-switch` 的页面）。

**第一版判据被盘上变异证伪**：最初的 loading 检查是文件级 `text.includes(':loading="')`，
把 tenant 页的开关 `:loading` 摘掉后**照常绿**（页面别处还有 `:loading`）⇒ 改为
`STATUS_SWITCH_TAG` 整标签作用域后再变异才转红。这条写进台账是为了记住：
**"文件里出现过"与"这一处绑了"是两件事**（前言 ⑯(a) 的同族）。

### 2.4 i18n

`report.sub.tip.confirmStatusChange` 同批加入 `zh-CN/system.ts` 与 `en-US/system.ts`
（`'是否确认{text}订阅「{name}」？'` / `'Are you sure you want to {text} the subscription "{name}"?'`），
i18n 键集对等守卫照常通过。

## 3. 测试与变异证伪

### 3.1 用例增量（条数由 runner 自打）

`npx vitest run`：**140 文件 / 1558 例**全绿，22.87s（`_logs/b106_vitest_final.log`）。
相对 b105 的 1555 **+0 文件 / +3 例**：

- `useCrudTable.test.ts` **+1 净增**：新增"详情缺 `data` 时不打开弹窗、不把 `form` 置空"
  （断言 `open=false`、`form` 保持初始值、`modal.msgError('common.loadDetailFailed')`、
  闸可复位）；把旧的"并发详情请求丢弃旧响应"换成"在途重复点击只发一次请求"（条数不变，
  语义从"旧响应被丢弃"改成"第二次根本不出网"）；
- `useRowActionGuard.test.ts` **+2**：派生采集面反查（真实树 + 承诺面 + 豁免活性）、
  合成双向（4 抓 + 2 不误报）。

### 3.2 盘上变异（三条，各自只红自己那条腿，还原逐字节一致）

| 变异 | 改动 | 转红证据 | 还原 |
|---|---|---|---|
| A | `tenant/index.vue` 摘掉开关 `:loading` | `AssertionError: src/views/system/tenant/index.vue: 状态开关本身必须绑在途 loading`（`MUTA_EXIT=1`） | `md5 ef2d1e39…` 一致 |
| B | `job/index.vue` 摘掉 `if (!executed) row.status = oldVal` | `AssertionError: src/views/monitor/job/index.vue: 被挡掉/取消时必须回滚（if (!executed)）`（`MUTB_EXIT=1`） | `md5 127695f3…` 一致 |
| C | `useCrudTable.ts` 摘掉 `if (updateBusy) return` | `详情在途时重复点击只发一次请求`：`expected "vi.fn()" to be called 1 times, but got 2 times`（`MUTC_EXIT=1`） | `md5 61d74ebf…` 一致 |

三条变异独立成对：A/B 只红形状锁、C 只红行为用例；还原后两文件合跑
`RESTORE_GREEN_EXIT=0`，`git diff --stat` 回到 15 文件 / 466+/125−，
`build-freshness.mjs` 复跑 `EXIT=0`（`cp -p` 连 mtime 一起还原 ⇒ 产物新鲜度腿未被变异污染）。

## 4. 影响面与"为什么没跑全量"

- **改动面只有 `stepby-vue`**：10 个视图 + `useCrudTable.ts` + 两个测试文件 + 两份 locale；
  `stepby-axum` 工作树为空（`git status --porcelain` 无输出）⇒ Rust `fmt/clippy/doc/libtest`
  不因本批字节变化而失效（不影响面由"文件集合为空"证明，而不是"上次是绿的"）。
- **受影响浏览器面**（按改动页选取，标题由日志自打）：
  23 用户/角色/菜单 CRUD、52 用户管理全 UI、56 行内开关双路径、61 角色菜单权限树、
  65 定时任务行操作链、103 WebHook UI、104 用户详情与角色分配、107 报表管理 UI
  （含 `/system/report/sub`）、131 rateLimit UI CRUD —— **102 检查 / 0 失败**。
- **a11y 全站**：56 路由全量（本批未新增路由、未改可访问名）⇒ **560 / 0 FAIL**。
- **刻意不跑的**：deep-e2e（本批未改 deep 模块与后端）、80 把电池（增量轮；b110 整跑）、
  `backendlog` / `operlog`（部分轮窗口与最近一次全量轮自证窗口不相交 ⇒ 按前言 ㊱ 诚实 UNRUN，
  不冒充）；全量口径一律留待 b110。

## 5. 收口数字与门禁（最终产物 `index-CgBwJ9zm.js`）

| 门禁 | 结果 |
|---|---|
| vitest（全量，最终字节） | **140 文件 / 1558 例** 全绿（`Test Files 140 passed` / `Tests 1558 passed` 由 runner 给，22.87s，`_logs/b106_vitest_final.log`） |
| `vue-tsc --noEmit` / `eslint src --max-warnings 0`（最终字节） | EXIT=0（`/tmp/b106_tsc.log` / `/tmp/b106_eslint.log`） |
| `npm run build:embedded` + `sync:embedded` + `check:embedded` | EXIT=0；入口 `index-CgBwJ9zm.js`（5,833,357 字节），20 文件、`.map=0` |
| `build-freshness.mjs` | `✅ 产物新鲜且服务即产物`（入口 `index-CgBwJ9zm.js`） |
| main 受影响 9 功能 | **102 检查 / 0 失败**，EXIT=0（`_logs/b106_main_subset2.log`，01:23:50–01:26:35；段首预检"新鲜且与服务一致"；clickfail 数据集 full=false / planned=attempted=9 / zero=[] / envAbort=0 / probe ok / totals 全 0） |
| a11y 全站 | **560 检查 / 0 FAIL**（56 路由；`_logs/b106_a11y.log`，01:26:49–01:31:08Z；逐条 560 行求和 == 汇总行） |
| 文档/基线锁（`docnum` / `mdtable` / `docheading` / `n_claim_check`） | 见 §7 补记 |

钩子前准备按 ㊲ 执行：① 手跑 `eslint --fix` + `prettier --write`（只改写了
`useRowActionGuard.test.ts` 的格式）→ ② 在最终字节上重跑 vitest / vue-tsc / eslint 并重建产物
（`index-BqWKfeDL.css` / `index-CgBwJ9zm.js`）→ ③ 浏览器两轮都跑在新包上（段首预检同数）。

### 5.1 a11y 明细

- 段首产物预检：`入口 /static/js/index-CgBwJ9zm.js / 5833357 字节 — 新鲜且与服务一致`
  ——与同批 main 子集读到的是**同一枚 chunk**；
- 逐条 `PASS [路由] …` 共 **560** 行；汇总行 `总计：PASS=560 FAIL=0 RECORDS=560`；
- 与 b105 的 560/0 逐数相同 ⇒ 本批未新增路由、未改可访问名，清单零漂移。

## 6. 遗留与风险（按实登记）

- **N-106-A**：形状锁的采集面按"`el-switch` + `@change` 命中处理器族"派生。
  **新增**页面若用了一个不在名单里的处理器名，会**不进入采集面**（承诺面只保护已知 12 页）。
  根治要从 `changeXxxStatus` 的 API 调用点反推页面（成本高）；当前缓解是承诺面 + 惯用命名，
  登记为观察项。**注意这不会让"已登记页"静默退出**：改名会让它在面里消失并被承诺面点名。
- **N-106-B**：回滚值是"与乐观更新后的当前值相反"推出来的，前提是状态字段是二值
  （`'0'/'1'` 或布尔）。若未来出现三态开关，必须改成"以响应体/服务端回读为准"，
  否则回滚会落到错误的档位。
- **N-106-C**：`handleUpdate` 的闸是**全局单飞**而不是按行——同一时刻只有一个详情弹窗，
  全局单飞即足够；若未来详情支持多窗口并排，需要改成按行 key。
- **N-106-D**：`webHook/EventCatalogSection.vue` 的豁免依赖它现在的 `:model-value` 形状；
  若它改用 `v-model` 乐观更新，必须撤销豁免并接组合子（豁免理由里已写明这一条）。
- **N-106-E**：deep/main 全量口径仍为 b100（93 模块 / 1366✅ / 32 SKIP）与 b105 的 main 子集；
  b110 重生成前，任何引用都要带批次口径。

## 7. 提交面闭环（树哈希 + 悬挂处置）

### 7.1 三仓提交与树哈希（AGENTS ㊲）

提交顺序 `stepby-axum → stepby-vue → 根仓`；本批 `stepby-axum` **零改动**（`git status --porcelain`
无输出）故无提交，只提交后两仓。每仓**先 `git add` 再 `git write-tree` 抢先取树**，
提交后取 `git rev-parse HEAD^{tree}` 逐字符比对（"钩子在提交时一字未改"本身就是判据）：

| 仓 | 提交 | `write-tree` == `HEAD^{tree}` | 树哈希 | 备注 |
|---|---|---|---|---|
| stepby-axum | （无提交） | — | — | 本批纯前端，工作树为空 |
| stepby-vue | `1834714` | yes | `93141633caa0d5660217ed7cea34986a95b5dfcf` | 钩子跑了 eslint --fix + prettier --write，**字节未变**（内容已在提交前手跑过）；提交时留下 1 枚 lint-staged 备份（见 §7.2） |
| 根仓 | `27e1814` | yes | `cfb5478c21cdd2b61df400d450cfd3993b33bd09` | 无钩子；含 1 枚 gitlink（指向 `stepby-vue` 的 `1834714`） |

钩子前的准备按 ㊲ 三步执行：① 手跑 `eslint --fix` + `prettier --write`（只改写
`useRowActionGuard.test.ts` 的格式）→ ② `npm run build:embedded` + `sync:embedded`
（入口 `index-BqWKfeDL.css` / `index-CgBwJ9zm.js`，20 文件 / `.map=0`，`check:embedded` 通过）
并在最终字节上重跑 vitest / vue-tsc / eslint / main 子集 / a11y 全站（见 §5）→ ③ 以树哈希作证。

### 7.2 悬挂提交处置（AGENTS ㉙/㊲）

`git fsck --dangling --no-reflogs`（只用可读口径，不写 `--lost-found`）实测新增 **1 枚**
（`stepby-vue`），内容定性后归档进 `refs/archive/lint-staged-backups`（39 → **40 枚**）：

- `f71999f9e5ea2bcac120cbc41481fb2c20cef185`（09:35:46，提交 `1834714` 同一秒，lint-staged 生成）：
  `^{tree}` 与提交后 `HEAD^{tree}` **逐字符相同**（`93141633…`）且
  `git diff --name-only f71999f HEAD` 为 **0 文件** ⇒ 结构上不可能携带未提交内容
  （b89 那条"比树不比行"的便宜尺）。

归档实现：`git commit-tree HEAD^{tree} -p a56d679 -p f71999f` ⇒ 新 tip `7443b23`，
`git update-ref` 前移；基线 `dispositions` 39 → 40 且**每枚都带自足证据**（无"同上"指代），
`--update-baseline` 走登记通道（`ℹ 归档引用…覆盖 40 枚提交（逐枚 rev-list 核对）`）后
复跑审计 `EXIT=0`：三仓不可达提交 **0 枚**。**未做任何不可逆清理**
（`git gc --prune` 一律留待人工裁定，b86 N-5）。

### 7.3 收口后的状态

- 三仓工作树干净（根仓只剩本补记提交本身）；
- `docnum` / `mdtable` / `docheading` / `n_claim_check` / `py_console_discipline` /
  `dangling_audit` 在最终字节上全部 EXIT=0（`/tmp/b106_docnum.log` 等与 §7.2 的审计输出）；
- 本轮**未推送**任何远程（根仓无 remote；子仓推送需显式指示）。
