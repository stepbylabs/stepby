# 批一百四十八（2026-11-01）｜录制链路补完「导出 → 导入 → 再执行」闭环，任务链路收口枚举与边界

## 0. 一句话

b147 把「录一次、反复跑」做通了，但**保存下来的东西只走出得去、走不回来**：导出的 JSON 缺了两个字段
（`headers` / `extractJson`），导回来变量链就断；而 `source=import` 这个枚举**没有任何生产者**。
本批把这条闭环补完（导出是完整快照、导入是一条事务、步骤可就地改），顺手把任务链路上三处「能入库但
解释不了 / 能删掉但还在跑」的口子收掉。

## 1. 起点：先看 b147 挂账，再看代码自己说什么

b147 §5.2 挂了四笔账（全量测试、deep 模块、步骤行内编辑、回放闸面板）。前两笔按用户口径排 b150，
后两笔是本批的正题。但**真的去读代码时，最先撞上的不是挂账项**：

| # | 现象 | 为什么它不是"小问题" |
| --- | --- | --- |
| A | `build_script(Json)` 只写 `seq/method/path/queryString/contentType/body/expectStatus/note` | 导出件**看起来**是完整快照，但变量链的锚（`extractJson`）与可回放头（`headers`）都丢了。导出再导入，第二步的 `{{var}}` 没有抽取来源 ⇒ 回放必失败，而文件本身没有任何"我缺东西"的标记 |
| B | `source` 枚举有 `import`，前端也把它翻成「脚本导入」 | 全仓没有任何路径能产出它 ⇒ **死枚举**：界面能显示一种永远不会出现的值（AGENTS 前言 ⑮ 的"有名字没生效路径"） |
| C | 步骤只有 append / delete / clear，没有 update | 改"这一步期望 200 还是 201"必须删了重加，而重加会拿到**新的 seq**（放到末尾），顺序被改掉 |
| D | 任务类型是开放字符串；实体注释写 `export/import/backup/other`，真实取值是 `operlog_export` / `replay` | 注释漂了整整两代没人发现（没有判据拿注释与代码对账）。照注释写新类型 = 造出第四种写法，而前端筛选是有限集 ⇒ 这类任务**筛不出来也说不清是什么** |
| E | 任务页筛选有 `backup`（零生产者，选它永远是空结果），缺 `replay`（真实存在却筛不到）；类型列直接显示 `operlog_export` | 用户看到的是内部标识；能筛的查不到，能查到的筛不出 |
| F | `update_progress` 用 `min(100)` 夹 progress，但 `current` 原样入库 | 界面出现"120 / 100"而进度条满格：两个数互相矛盾，看的人分不清是跑多了还是总量填错了；负数直接让进度条反向 |
| G | 批量删除任务不区分状态 | 删掉正在跑的任务 ⇒ 后台执行者下一次回调拿 404（一次真实工作变成一条"任务不存在"告警），而界面上它已经"处理完" |
| H | `PERM_ROUTE_TABLE` 有录制 10 条，但 `PROTECTED_ROUTES` 清单里一条没有 | 那把"受保护路由必须有权映射"的锁**看不见**这 10 条 ⇒ b147 的权限接线当时没有任何判据兜底（只是恰好写对了） |

## 2. 三个设计判断（都有更省事的做法，为什么没选）

### 2.1 导入只吃 JSON，不解析 `.http` / `.sh`

导出的三种格式里，只有 JSON 能**无损**承载 `extractJson` / `headers` / `expectStatus`。`.http` 与 `.sh`
是"给人跑"的形态：变量被展开成 `{{base}}`、抽取规则根本没有语法位。为它们写解析器等于让导入端
**猜**——猜错的表现是"导入成功但回放第 2 步失败"，比直接不支持更坏。故：JSON 是唯一导入格式，
另外两种仍可作为"带走执行"的出口（这正是它们存在的理由）。

### 2.2 导入是**一条事务**，不是 N 次 append

逐条 `append_step` 的失败现场是：库里留下前 6 步 + 抬头 `step_count=6`，界面上是一条**看起来能用**
的录制。回放它会跑到第 7 步才发现"这脚本本来就导坏了"。所以抬头与全部步骤在同一事务里落
（`insert_with_steps`），失败时点名第几步，库里零残留。`seq` 按**数组顺序**重编 1..n——外部快照的
`seq` 只说明它当时的顺序，照抄会在重复/缺号时撞唯一索引或让回放顺序不可解释。

### 2.3 就地改步**不重排 seq、不动 headers**

- `seq` 不动：改"期望什么状态码"不是"把这一步挪到别处"。重排会让用户刚看完的顺序在保存后变样，
  也让"第 3 步引用第 2 步抽出的变量"失去锚点。
- `headers_json` 不动：它是**采集产物**（当时真实发出的可回放头子集），不是界面上可编辑的字段。
  让编辑通道顺手覆盖它，等于把"这次请求当时的头"改成"编辑者猜的头"。
- `content_type` **继承原值**：界面改不了它（`StepWriteDto` 里没有这个字段），若在就地改时按"有 body
  就是 JSON"重算，一次编辑会把表单体的 `x-www-form-urlencoded` 静默改写成 JSON。

## 3. 本批落地的改动

### 3.1 录制链路

| 改动 | 落点 | 说明 |
| --- | --- | --- |
| 导出 JSON 补全 | `service/op_recording.rs::build_script` | 新增 `headers` / `extractJson`（以 JSON 对象导出，人可读）；没有时输出 `null` 而不是 `{}`，让导入端能区分"没有"与"空" |
| 导入接口 | `POST /tool/recording/import` | 入参 = 导出件；校验 1..=200 步、方法白名单、站内相对路径、状态码区间、抽取规则形态、头白名单；失败点名第几步；抬头 `source=import` / `status=ready` |
| 成建制写入 | `repository/op_recording.rs::insert_with_steps` | 抬头 + 步骤 + `step_count` 同事务；`seq` 1..n |
| 步骤就地改 | `PUT /tool/recording/{id}/steps/{stepId}` + `repository::update_step_fields` | `seq`/`headers` 不动；抬头 `update_time` 跟着走；跨租户一律 404 |
| 单一归一化入口 | `service/op_recording.rs::normalize_step` / `StepInput` | 追加 / 就地改 / 导入三条路径共用一份校验与脱敏（此前只有 append 有，导入会各写一遍） |
| 权限兜底 | `middleware/permission.rs` | 新增 2 条映射；**并把录制全部 14 条补进 `PROTECTED_ROUTES`**（缺陷 H） |

### 3.2 任务链路

| 改动 | 落点 | 说明 |
| --- | --- | --- |
| 类型白名单 | `service/sys_task_service.rs::TASK_TYPES` | `operlog_export` / `replay` / `other`；写入侧强校验，错误信息列出全部合法值；实体注释改成"以常量为准"并写明为什么不再重复枚举 |
| 进度边界 | `update_progress` | `current` 夹到 `[0, total]`，越界留 WARN（有痕迹地收敛，不是静默改数）；`progress` 用 `round + clamp(0,100)` |
| 未结束任务不可删 | `delete_tasks` | 选中集合里有 `pending`/`running` ⇒ 400 并点名任务号与状态 |
| 类型可读 | 前端 `views/system/task/index.vue` | 新增 `taskTypeLabel()`（未知值原样显示，不假装认识）；筛选项 `backup` → `replay`（前者零生产者），双语文案补齐 |

### 3.3 前端录制页

- 工具栏「导入脚本」：粘贴或选择 `.json` → 本地 `JSON.parse` 先给出"不是合法 JSON / 没有任何步骤"的
  即时反馈（不发请求），再把内容交给服务端做**语义**校验；服务端的"第 N 步不合法"留在对话框的
  alert 里（toast 会消失，这条信息不该消失）。
- 步骤行内「编辑」：方法下拉（与后端白名单一致）+ 路径 / 查询串 / 请求体 / 期望码 / 抽取变量 / 备注；
  接 `useDialogDirtyGuard`（三条关闭通道汇一处），失败 `catch` 不逸出到全局 ErrorBoundary。

## 4. 收口期修掉的缺陷（含判据自己的缺陷）

| # | 现象 | 根因 | 修法 | 判据 |
| --- | --- | --- | --- | --- |
| 1 | 导出→导入后变量链断 | 导出漏 `extractJson` / `headers`（见 §1 A） | 补字段并以对象形态导出 | `json_script_round_trips_through_serde`（扩两条） |
| 2 | `source=import` 永远不出现 | 无导入入口（见 §1 B） | 新增 import 接口 + 页面入口 | e2e **F159 ②** |
| 3 | 改期望码要删了重加、seq 被改 | 无 update 通道 | `PUT .../steps/{stepId}` | e2e **F159 ⑦** |
| 4 | 导入半途失败留下半条录制 | 逐条 append | 一条事务 | e2e **F159 ⑤⑥** + repo 单测 |
| 5 | 任务类型可任意入库、注释与代码不符 | 开放字符串 + 注释漂移 | `TASK_TYPES` 白名单 + 注释收敛 | `test_task_type_must_be_in_whitelist`（含「白名单每条都能建」的正控） |
| 6 | 「120 / 100」与反向进度条 | 只夹 progress 不夹 current | 双向夹取 + WARN | `test_task_progress_is_clamped_to_total` |
| 7 | 能删掉正在跑的任务 | 删除不看状态 | 未结束即拒 | `test_open_task_cannot_be_deleted`（含「落终态后可删」的对照组） |
| 8 | 录制 10 条路由不在权限锁覆盖内 | `PROTECTED_ROUTES` 漏登记 | 补 14 条（含本批 2 条新路） | `test_all_protected_routes_covered` |
| 9 | 期望码 999 能入库 | `normalize_step` 之前没有区间校验 | 100..=599 | `normalize_step_bounds_expected_status` |
| 10 | 中英文案导致 vue-i18n 编译失败 | 译文里写了字面量 `{"deptId":"data.deptId"}`，被当成占位符 | 改成"键 → 点路径"的散文描述 | `i18n.test.ts`（zh/en 各一条） |
| 11 | **判据自己**：F159 ⑨ 首跑 `row=false`，而 API 侧全绿 | 用例直接 `page.reload()`，浏览器停在上一页，表格根本不存在（F158 里是先 `openPage` 再断言） | 先 `openPage('/tool/recording')` 再定位行 | F159 复跑 10/10 |

缺陷 11 值得单记：它不是产品缺陷，而是**我写的判据在测一个不存在的页面**。若当时把 ⑨ 删掉而不是
查为什么，这条"UI 上真能看到导入的录制"的证据就永久缺失了。

## 5. 凭证（本批在最终字节上的读数）

| 面 | 读数 | 证据 |
| --- | --- | --- |
| 后端 libtest（全树） | **2078 passed / 0 failed / 1 ignored**（210.54s，无 `--skip`） | `/tmp/b148_libtest2.log` |
| 本批新增用例 | **+12** = `service::op_recording` 6（方法/路径、状态码区间、头白名单、content_type 继承、脱敏与截断、导入 DTO 双形态）+ `repository::op_recording` 3（成建制写入、改步保 seq 与 headers、跨租户不可改）+ `integration_tests::sys_task` 3（类型白名单、进度夹取、未结束不可删） | `cargo test --lib -- --list` |
| 前端单测 | **241 文件 / 2253 例** EXIT=0（60s） | `/tmp/b148_vitest.log` |
| `vue-tsc` / `eslint` | 0 error / EXIT=0 | `/tmp/b148_tsc`（本轮）、`/tmp/b148_eslint.log` |
| clippy / build | `--all-targets -D warnings` EXIT=0；`cargo build` EXIT=0 | `/tmp/b148_clippy.log`、`/tmp/b148_build2.log` |
| e2e F159（新增） | **9 条判据 / 9 通过 / 0 失败**（单跑 10 = 9 + 注册表自检） | `/tmp/b148_e2e159c.log` |
| e2e 最终字节 F158+F159 | **24 条 / 24 通过 / 0 失败**（F158 14 + F159 9 + 注册表 1） | `/tmp/b148_e2e_final.log` |
| e2e 受影响回归 F6 / F84 / F158 | **28 条 / 28 通过 / 0 失败** | `/tmp/b148_e2e_reg.log` |
| 前端产物 | 入口 `static/js/index-Cm4CfmaD.js`（162,183 字节），1028 文件、`.map` 0 | `/tmp/b148_sync3.log`、`/tmp/b148_fresh2.log`（`build-freshness` EXIT=0） |
| 产物新鲜度（收口期一次真拦截） | 提交时 lint-staged 的 prettier 重写了 4 个前端源码文件 ⇒ 产物 mtime 落后 21 分钟，`build-freshness` **EXIT=2** 拦下本次 e2e；按 RUN-RECIPE 重建后 EXIT=0、F158+F159 复跑 **24/24** | `/tmp/b148_fresh.log`（拦）→ `/tmp/b148_fresh2.log`（过）、`/tmp/b148_e2e_final3.log` |

**F159 ④ 是本批的存在性证明**：把导出的 JSON 导入成**另一条**录制后真跑一遍，2/2 步通过，且作为
"草稿箱"的那条录制跑完仍是 **0 步**——说明导入的不是一份"看起来对"的壳，而是连同变量链一起能执行的
事实（追加 + 按抽取值删除互相抵消）。

## 6. 边界与未做项

### 6.1 与并行窗口的边界

同一工作树里仍有另一个会话的未提交改动（`session_owner` 及其站点、`[rate_limit].mode` 的 `auto` 档、
`upload_config`、helm 三件）。本批提交**只暂存自己的文件**；`src/middleware/permission.rs` 的 diff 已逐
hunk 核对（3 个 hunk 全部是本批的录制路由）。基线数字按**全树实测**记录，并注明其中有多少不是本批的：
libtest 2078 里本批 +12，其余为并行窗口（b147 全树 2060 → 2079 项）；vitest 241/2253 里**本批 0**（+1 文
件 / +9 例来自并行窗口）。

### 6.2 本批没做（明确挂账）

- **全量浏览器三套件与 85 把电池整跑**：按用户口径排 **b150**；本批只跑 F158/F159 与受影响三功能。
- **回放并发闸的面板 / 告警阈值**：指标 `stepby_resource_gate_*{entry="tool:recording-replay"}` 已自动
  存在，但阈值属观测面收口，排 b150。
- **`.http` / `.sh` 导入**：按 §2.1 的判断刻意不做（不是能力不足，是不想让导入去猜）。
- **录制分组 / 标签 / 跨环境 baseUrl 覆盖**：导入件里的 `baseUrl` 当前只作展示（回放目标永远由服务端
  配置决定），若将来要支持"导入到另一套环境"，正确做法是导入时忽略该字段而不是沿用——这一条已写进
  `import_recording` 的注释，避免下一个人误以为它是可用的。

### 6.3 悬挂审计（本批留痕）

提交 `stepby-vue` `6c64534` 时 lint-staged 留下 stash 备份 `4dc4568`：树级定性为「对工作区仅 3 个文件 prettier 换行、无内容增删」，并入 `refs/archive/lint-staged-backups`（tip `7ae7a5e`），`archived` 85 → **86 枚**、`dispositions` 86 → **87 条**，复跑三仓 **0 枚新增**。与 b147 同一形态，处置流程已稳定为四步：树级定性 → 归档引用前移 → 写逐枚证据 → `--update-baseline` 走登记通道。
