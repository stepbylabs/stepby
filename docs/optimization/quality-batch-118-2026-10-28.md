# 批一百一十八质量台账（2026-10-28）——列表失败态的接线缺口、文件页大文件能力对齐、分片 complete 的确定性失败不再重试

> 档位：**增量轮**（b118）。全量轮排在 b120（b110 为上一次全量）。
> 本轮改的是三条链路：`useCrudTable` 页面的失败态接线、文件管理页的上传分流、分片上传编排器的 complete 重试判定。
> 影响面判据按"改了哪条链路就跑哪条链路"执行，明细见 §4；未跑的判据逐条说明为什么不受影响（§5）。

## 1. 立项与取证

### 1.1 三页把"加载失败"渲染成"暂无数据"

`useCrudTable` 自 b88 起就提供 `loadError` / `retryLoad`，但接线靠每个页面自己记得。
取证方法（不按"哪个页面看起来可疑"挑，按事实枚举）：取 HEAD 版 `src/views/**` 里
**同时**满足 `} = useCrudTable` 与含 `<el-table` 的 `.vue`（30 个），逐个 `git show HEAD:<rel>`
判 `loadError` 是否出现 ⇒ **3 页为 0 次**：

| 页面 | HEAD 里 `loadError` 出现次数 | 失败时的屏幕 |
|---|---|---|
| `src/views/system/file/index.vue` | 0 | 表格空态渲染 `common.empty`＝「暂无数据」 |
| `src/views/monitor/job/index.vue` | 0 | 同上 |
| `src/views/report/dataset/index.vue` | 0 | 同上 |

机制在 `src/composables/useCrudTable.ts:412-419`：`getList` 的 `catch` 置 `loadError=true` 并清空
`dataList`/`total`，空态由页面的 `#empty` 插槽决定。三页既不消费 `loadError`、也没给 `#empty`，
于是"请求失败"与"真的没有数据"在屏幕上逐像素同形（b90 ① 家族的同一个断面换页复发）。

**两条负结论（本轮查证后撤销的候选，记下来免得下一批重查）**：

- `src/views/system/tenant/index.vue` 的 `handleQuery` 不重置 `pageNum`——该页**没有分页组件**
  （全文件 `pagination` 0 处，只有搜索/重置按钮），没有页可翻，不是缺陷。
- `sys_frontend_error` 表 18.69 万行疑似"错误洪水"——运行库实测 `vital=186694 / resource=242 / other=2`
  （合计 186938），而该页默认带 `excludeSource=vital` 查询（`main.mjs` F53 的既有判据逐轮钉着），
  即已被默认过滤的**性能采样**占 99.87%，不是噪声堆积。

### 1.2 文件管理页：>10MB 永久不可上传，而分片链早已具备

HEAD 的 `src/views/system/file/index.vue`：

- `beforeUpload` 里 `if (file.size > 10 * 1024 * 1024)` 直接拒绝；
- `handleUpload` 只有一条单请求路径（`uploadFile(formData)`）。

而分片链（`src/api/upload.ts`：8MB 阈值、5MB 片、断点续传、429 重试、b117 的进度回调）
只有 `src/components/FileUpload/index.vue` 在用；后端 `common_chunk_max_total_size` 默认 1GB。
**能力存在、入口封死**——文件管理页的用户永远传不了大文件，而"为什么不行"在页面上只是一句
"文件大小不能超过 10MB"。另一个副作用：分片端点走**裸 axios**（不经 `service` 拦截器），
失败不会有全局 toast，调用方必须自己给结局，否则失败无声。

### 1.3 complete 的"重试"对确定性 4xx 也生效（本轮实测）

HEAD 的 `uploadFileChunked` 里 complete 循环是 `if (attempt === 2) throw e` ⇒ 任何错误都重试。
本轮 F141 首跑把一段非 zip 内容喂给 `.zip`，服务端按 magic bytes 拒绝，客户端对
`/common/upload/chunk/complete` 打了 **3 次 400**（`/tmp/b118_f141_r1.log` 的"网络错误"三条同 URL），
失败反馈被推迟 1.6s（800ms × 2）。注释只承诺"429 并发闸门 busy 自动重试"，实现比承诺宽：
确定性 4xx（会话缺失 / magic 不符 / 大小超限）再试一百次也是同一个 400。

## 2. 实施

### 2.1 三页接失败态（单一实现，不复制模板）

三页都改为：解构出 `loadError, retryLoad`，并在 `</el-table>` 前加同一个插槽

```vue
<template #empty>
  <list-empty :load-error="loadError" @retry="retryLoad" />
</template>
```

`ListEmpty` 是 b88 起的全仓单一实现（`src/components/ListEmpty/index.vue`，`main.ts` 全局注册）：
`loadError=true` ⇒ 「数据加载失败，请刷新重试」+ 重试按钮；否则维持原来的空态（含页面自有 CTA）。

### 2.2 文件管理页：体积交给后端裁决，前端按阈值分流

- `beforeUpload` 删除 10MB 一刀切，只保留扩展名白名单与 MIME 精确匹配；体积上限由后端
  `common_chunk_max_total_size` 在 init 阶段快速失败（前端不再重复一份会漂移的常量）。
- `handleUpload` 按 `shouldChunk(file.size)`（>8MB）分流：小文件仍走类型化 `uploadFile`；
  大文件走 `uploadFileChunked`，`onProgress` 接到 `modal.updateLoading`。
- 遮罩用**并发计数** `chunkedInFlight`：多选多个大文件时只在第一个开始时开遮罩、最后一个结束时关，
  与 `modal` 的 LIFO 栈语义对齐（每文件各开一个会在并发时把别人的遮罩提前关掉）。
- 结局由页面给：成功 ⇒ 成功 toast + `getList()`；分片失败 ⇒ `modal.msgError(uploadFailed)`
  （裸 axios 不会代劳），DEV 另留 `console.error`。

### 2.3 complete 只对可重试失败重试

`src/api/upload.ts` 新增纯函数 `isRetryableCompleteError(e)`：**429 / 503 / 无状态码（网络层）**
才可重试，其余 4xx 立即抛。循环改为 `if (attempt === 2 || !isRetryableCompleteError(e)) throw e`。

## 3. 判据与盘上变异

### 3.1 新守卫：`src/composables/listFailureWiring.guard.test.ts`（5 例）

采集面**由事实派生**（不按文件名枚举）：`src/views/**` 里 `} = useCrudTable` 且含 `<el-table`
的 `.vue` 即进面（本轮实测 30 页；体量下限取 25，防"扫不到文件"被读成"没有违规"）。
逐页判三件事：① 解构块里有 `loadError`；② 失败态有可访问出口（`<list-empty :load-error="loadError">`
或页面自己的 `v-if="loadError"` 分支）；③ 走 ListEmpty 时 `@retry` 接到 `retryLoad`/`getList`。
合成双向 4 个坏形状逐条点名 + 2 个合规页 0 违规；正控是本轮修复的三页必须仍在面里；
反证是不调用组合子的表格页不进面（手写取数页由 `src/utils/listEmptyLoadError.guard.test.ts` 负责）。
面派生只认"解构赋值"这一形态：光看文本里有没有 `useCrudTable` 会把只 import 纯函数
（`pageAfterEmptyResult` 等）的手写页拉进面——本轮实测 11 条误报后收窄的。

### 3.2 F141 扩到 12 条（`tests/e2e/main.mjs`）

新增四组（其余沿用）：

- **⑤ 列表失败态**：`page.route('**/system/file/list**', abort)` 后点「刷新」⇒ 必须出现
  「数据加载失败」+「重试」，且页面内**不得**出现「暂无数据」。
- **⑥ 重试恢复（对照组）**：`unroute` 后点「重试」⇒ 刚上传的行必须回来。判据形状按
  AGENTS §3.③：只判"失败态出现"会被"这个入口永远不发请求"满足，必须再判"恢复后真的回来了"。
- **⑦ 分片链真链路**：9MB 伪 zip（`PK\x03\x04` 前缀，服务端 magic bytes 校验）经
  `setInputFiles` 走 UI；判 `init≥1 / part≥2 / complete≥1`、complete 响应体 `code=200` 且带
  `fileName`、进度遮罩出现**并收起**、列表首行 `ext=zip / fileSize=9437184`。
  单片人为放慢 300ms 是为构造可观测窗口（本机 2 片几十毫秒就完成），不是判据阈值。
- **⑫ 分片文件自清理**：API 删除并复核列表已无该行。

### 3.3 盘上变异（每条只红自己那条腿；还原后 `diff -q` 逐字节一致 + 还原 mtime）

| 变异 | 结果 | 还原 |
|---|---|---|
| A：删掉 `monitor/job` 的 `<template #empty>` | 守卫恰 1 例红（`真实树`），点名 `views/monitor/job/index.vue: 既没有 <list-empty> 失败态…`，其余 4 例绿 | `diff -q` 一致，mtime 复原 |
| B：`file` 页 `:load-error="loadError"` → `:load-error="false"` | 守卫恰 1 例红，点名 `没有绑定 :load-error（失败态不会显示）` | 同上 |
| C：`const chunked = shouldChunk(file.size)` → `false` 并重建嵌入产物 | F141 ⑦ 红（`hit` 全 0、`complete=false`），其余 11 条**全绿**；同一轮 9MB 文件经单请求确实落库（`top=...zip / 9437184`）仍被判红 ⇒ 判据区分的是"哪条链"，不是"有没有传上去" | 还原后重建，F141 12/12 绿 |

### 3.4 判据自身的一处自曝（第一条被否掉的写法）

F141 ⑦ 第一版用 body 文本等「上传成功」⇒ 命中的是 ④ 遗留的 toast（2s 就返回），列表查询跑在
complete 之前，判据恒假；而末尾的上传残留清理又报"删除了 1 个 9MB 文件"，说明链其实走通了。
改用 `waitForResponse(/chunk/complete)` 作权威信号 + 轮询列表落定。**结论**：分片链的判据不得
用全局 toast 当成功信号（它与单请求路径共用同一句文案），只能取端点响应。

## 5. 档位说明（为什么是增量轮）

- 本轮只有前端三页模板 + 一个 API 编排器 + 一个 e2e 套件 + 一个新守卫变化，`stepby-axum` 零改动
  （`frontend-dist` 是 gitignored 产物镜像）。后端族判据（libtest / clippy / fmt / docgate /
  cfgparity / prodsynth / 租户隔离）结构性不受影响。
- 浏览器判据按受影响页面选取：F141（文件页）、F53/F57/F65/F68（定时任务页）、F128（报表数据集页）。
- a11y 只跑三条受影响路由（`/system/file`、`/monitor/job`、`/system/reportDataset`），每条 10 项。
- 全量轮排在 b120。

## 6. 已知边界

- 守卫只认 `} = useCrudTable` 解构形态；`const crud = useCrudTable(...)` 这种"对象接收"写法会被漏掉。
  当前仓 30 个组合子页面 100% 是解构形态（面派生即按此判），若将来出现对象接收写法，守卫需要扩面。
- 文件页不再有前端体积上限：>1GB 的文件会在 init 阶段被后端拒绝（一次请求的代价），
  用户看到的是后端文案；这是"能力交给唯一事实源"的取舍，不是缺判据。
- F141 ⑦ 的 300ms/片节流属**构造可观测窗口**，与判据阈值无关；真实上传不节流。
- `el-upload` 的 `multiple` 并发分片用共享遮罩计数（§2.2），若将来要按文件展示进度需改
  `modal` 的栈消费方式——本批不做，避免为假想需求加抽象。

## 4. 验证（增量轮，最终字节）

最终字节 = 先手跑钩子动作（`eslint --fix` + `prettier --write`，实际改写 4 个文件：
`src/views/report/dataset/index.vue`、`tests/e2e/main.mjs`、`src/composables/listFailureWiring.guard.test.ts`、
`tests/e2e/RUN-RECIPE.md`）+ 重建嵌入产物（入口 `index-BPT76Jl7.js` / 5,850,987 字节，20 文件 / 0 `.map`）
之后的那份树。以下读数都取在这份字节上。

| 判据 | 读数 | 凭证 |
|---|---|---|
| `vitest run` | **179 文件 / 1803 例，EXIT=0**（32.54s；相对 b117 的 178/1796 **+1 文件 / +7 例**） | `/tmp/b118_vitest_final.log` |
| `vue-tsc --noEmit` | **EXIT=0** | `/tmp/b118_vuetsc_final.log` |
| `eslint .` | **EXIT=0** | `/tmp/b118_eslint_final.log` |
| main F141（文件页 UI 全链） | **12/12，EXIT=0**（⑦ `hit={init:1,part:2,complete:1,other:2} / complete=true / mask=true-true / ext=zip / 9437184`） | `/tmp/b118_main_141_final.log`（15:40:16–15:40:57，段首预检"入口 `index-BPT76Jl7.js` / 5,850,987 字节 — 新鲜且与服务一致"） |
| main 影响面 F53/57/65/68/128 | **74/74，EXIT=0**（定时任务页 + 报表数据集页） | `/tmp/b118_main_subset_final.log`（15:43:15） |
| a11y 三条受影响路由 | **30/30**（`/system/file` 10、`/monitor/job` 10、`/system/reportDataset` 10，各 EXIT=0） | `/tmp/b118_a11y_final_*.log`（15:43:38–15:44:09Z） |
| `perf-budget` | **6/6**（JS gzip 1705.1/1800KB；CSS 79.8/85KB；第三方跨域脚本 0） | `/tmp/b118_perf.log` |
| `deps:check` | 无重复依赖（68 条声明，四段互不重叠） | `/tmp/b118_deps.log` |
| `freshsynth` | PASS（23 组双向） | `/tmp/b118_freshsynth.log` |
| 静态/文档面 11 把 | **PASS 11 / FAIL 0 / UNRUN 0**（8s） | `/tmp/b118_gates_static1.log` |
| `backendlog --gate` | **UNRUN（EXIT=2）**：窗口 07:00–07:45Z 与最近全量轮自证窗口 04:42–05:33Z 不相交 ⇒ 本轮不作数（窗口内 233 条 / WARN 3 全登记 / 未登记 0 / 非 tracing 0 / 停顿 0；未命中 14 条被口径闸跳过，**不得据此撤销登记**） | `/tmp/b118_backendlog.log` |
| `operlog --gate` | **UNRUN（EXIT=2）**：同一口径闸（窗口内 14 条操作 / 失败 0） | `/tmp/b118_operlog.log` |

未跑且已说明为什么不受影响：deep-e2e（改动全在前端三页 + `api/upload.ts` + 一个守卫 + `main.mjs`，
后端与 WS 零改动，deep 注册表未动）、后端 lib/clippy/fmt/docgate（`stepby-axum` 零改动）、
`actgate`/`clickfail`/`endpcov`/`storm`（都要求同批全量浏览器断面，本轮两路数据集均为 partial）。

## 7. 收口（提交与悬挂）

- 提交按 AGENTS ㊲ 三步：① 先手跑钩子动作并重跑受影响判据（§4 的全部读数都在格式化之后的字节上）；
  ② 重建嵌入产物并让浏览器判据在新包上跑过一轮（F141/main/a11y 的段首预检读到同一枚
  `index-BPT76Jl7.js`）；③ 提交前 `git write-tree` 与提交后 `HEAD^{tree}` 逐字符比对。
- `stepby-axum` 本批零改动（`frontend-dist` 为 gitignored 产物镜像）⇒ 只提交 `stepby-vue` 与根仓。
- 悬挂提交：提交后跑只读审计（`--branches --tags`，不 `--lost-found`、不 `git gc --prune`），
  新增的 lint-staged 备份按"树哈希 == 提交后 `HEAD^{tree}` ⇒ 未携带未提交内容"定性后归档进
  `refs/archive/lint-staged-backups`，证据写进基线 `dispositions`。提交 SHA、树哈希与审计读数见本文件补记。

## 8. 收口补记（提交、树哈希与悬挂）

- `stepby-vue`：**`6d9c854`**（subject 原文 `fix(frontend): 列出失败态接线与大文件分片入口，complete 只重试可重试失败（b118）`——
  首字"列出"是"列表"的笔误，按"不 amend 已提交"的纪律保留原样，记在此处）；提交前 `git write-tree` =
  `7390127693dfae25f459fb0d411a3e664af89cfc`，提交后 `HEAD^{tree}` **逐字符相同** ⇒ lint-staged
  （`prettier --write` / `eslint --fix`）在提交时一字未改（8 文件 / +530 −28）。
- 根仓：**`7911ec3`**（tree `127798c0879327372afbba7c1e46698167c430f4`，提交前后一致；5 文件 / +201 −13）。
- `stepby-axum`：本批零改动，无提交。
- 悬挂：提交后新增 1 枚 lint-staged 备份 `9a058baf91aa110a2b8d33fd3663fbb61b58fac1`（`WIP on main: 332aedd`，
  23:47:31 +08:00）；其 `^{tree}` = `7390127…` = 提交后 `HEAD^{tree}`，且 `git diff --name-only 9a058ba HEAD`
  为 **0 文件** ⇒ 结构上未携带任何未提交内容；用 `git commit-tree` 并入 `refs/archive/lint-staged-backups`
  （tip `68eb6ffe` → `a5830b99`），基线 `archived` 53 → **54 枚**、`dispositions` **54 条**（逐条自足证据）；
  复跑只读审计（`--branches --tags`，不 `--lost-found`）：三仓 **0 枚**、`✅ 无新增不可达提交`。
  未做任何不可逆清理（不 `git gc --prune`，处置留人工裁定）。
- 末轮文档门禁（文档改动之后复跑）：`mdtable` / `headingsynth` / `heading` / `docnumsynth` / `docnum` /
  `recover` / `nclaimsynth` / `nclaim` **PASS 8 / FAIL 0**（`/tmp/b118_gates_static2.log`）。
- 补记提交 **`fad2a7b`**：tree `d845febd49b54b911a1af581bbdcb2086e89d64c`（提交前后一致）。
  ⚠ 其**提交信息正文**把 `tree=` 写成了未展开的命令文本（`tree=$(git rev-parse $(git write-tree))`）——
  与 b117 `c3facc8` 的 `tree=<TBD>` 是同族的**第二例**（都是"先在消息里写占位、再在同一命令里算"），
  按"不 amend 已提交"的纪律保留原样；**正确树哈希就是本行这个**，下一枚更正提交的树哈希见文末。
- 更正提交（b118 最后一枚）：其 `tree=` 写在**提交信息正文**里（`tree=<其真实树哈希>`），提交后用 `git rev-parse HEAD^{tree}` 与之逐字符核对；台账正文不写自身提交的树哈希（自指不可能成立）。
