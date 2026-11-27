# b358 质量批次台账（2026-11-27）

> 批次 prompt 同前；b357 为十轮全量电池轮，**本轮按变化面测试**（只跑改动与受影响面）。
> 本轮为「全仓扫描 → 择优落地」轮：先用两路只读扫描（前端流程 / 后端多租户与事务）取候选，
> 再逐条回码核实后落地；扫描未命中或经核实不成立的候选一并记档。

## 一、立项与取证

| 编号 | 缺陷 | 取证（回码） | 影响 |
| --- | --- | --- | --- |
| B358-1 | 录制导出的 curl 脚本存在 shell 注入 | `op_recording.rs:746-800`（旧）双引号内拼路径/查询串、手写单引号包 Content-Type、注释行直排备注 | 运维执行导出脚本即任意命令执行（导入快照为外部文件） |
| B358-2 | 公告富文本 `target="_blank"` 无 `rel` | `utils/index.ts:143`（旧）`ALLOWED_ATTR` 放行 `target` 但无配套 rel；`blankNoopener.guard` 文档自述不判 v-html | reverse tabnabbing（新开页可导航原页） |
| B358-3 | 手动「执行一次」假成功 | `scheduler/mod.rs:1430`（旧）`run_once` 恒 `Ok(())`；闸由后台任务再取 | 并发禁止的任务在跑时再点，接口 200 + 前端「执行成功」而零派发 |
| B358-4 | 部门树裁剪两份就地改写副本 | `user/index.vue:819`（旧）与 `UserFormDialog.vue:280`（旧）各自改入参 ⇒ 调用方深拷贝整树 | 3000+ 部门时每次取树/切主部门整树深拷贝（b339 已量过） |
| B358-5 | 选择器对话框筛选/页码跨次残留 | `role/selectUser.vue:133`（旧）、`tool/gen/importTable.vue:132`（旧）只清选中集 | 换角色后列表被上个搜索词过滤、停在第 N 页先闪空态 |

## 二、逐项落地

### B358-1 录制导出脚本：三处注入面收口

导出件是**给运维直接 `sh this.sh` 执行的**，因此每一步的用户数据都不得成为 shell 片段。旧实现三面：

1. `curl … "$BASE{path}?{query}"`：双引号内 `$()` 与反引号会被展开，而 `validate_step_path`
   只拦空/超长/`..`/反斜杠/协议相对 URL，**不拦 `$`、反引号、`"`**；查询串更是脱敏后的原样入库值。
2. `-H 'Content-Type: {ct}'`：值里一个 `'` 就击穿手写引号。
3. `# 录制：{name}` / `# ---- 第 N 步：{note} ----`：`\n` 让注释提前结束，余下文本成为真语句。

修法（`op_recording.rs`）：

- 路径与查询串改为 `"$BASE"` + `shell_single_quote(suffix)` 拼接（`op_recording.rs:791`）——
  BASE 仍展开变量，路径部分是纯字面量。
- 头值整体走 `shell_single_quote`（`op_recording.rs:795-800`）。
- 新增 `strip_control`（`op_recording.rs:927`）：注释行与单行头值折控制字符；`.http` 分支同步。
- base 默认值改 `BASE=${STEPBY_BASE:-'<literal>'}`：环境变量仍可覆盖，base 本身不参与展开。

判据：`curl_export_never_emits_executable_injection_from_step_data`（注入向：路径 `$(...)`、
查询串反引号、`Content-Type` 带 `'`、备注/录制名带换行，逐面断言）+ 
`curl_export_keeps_plain_steps_verbatim`（正常向：路径逐字保留、引号形态正确、尾部斜杠归一）。
此前 `build_script` **零测试**，两个方向都是新增。

### B358-2 富文本链接：在唯一净化入口补齐 rel

`utils/index.ts:152` 注册模块级 `afterSanitizeAttributes` 钩子：`<a target="_blank">` 缺
`noopener` / `noreferrer` 时追加（保留原有 token，重复渲染不叠加）。钩子注册在模块作用域而非
`sanitizeHtml` 函数体内——后者会随调用次数重复注册同一条钩子。

判据：`utils/index.test.ts` 新增 5 例（补齐、保留 nofollow、无 target 不加、`_BLANK` 大小写、
二次净化不叠加）。`sanitizeHtml` 的两处调用方（公告详情抽屉 / 通知中心）自动继承。

### B358-3 手动执行：受理结果如实回报

`RunOnceOutcome::{Started, Busy}`（`scheduler/mod.rs:101`）。`run_once`（`scheduler/mod.rs:1452`）
在 spawn **之前**用与 `execute_with_logging` 同一个原子闸占位，占不到直接回 `Busy`；占到的
guard 移交给后台任务持有到执行结束（不能在上游 drop，否则闸一松又会派发第二条并发执行）。
`execute_with_logging` 增加 `preacquired` 形参（`scheduler/mod.rs:1728`）：`Some` 直接接管、
`None` 走原原子 check-and-set，定时触发路径传 `None`，行为逐字节等价。

服务层（`sys_job_service.rs:945`）把 `Busy` 映射为 `409` + 新双语言键 `error.job.busy`
（`locales/zh-CN.yml` / `locales/en-US.yml`）；前端 `handleRun` 走 `await`，失败时拦截器提示、
不再弹「执行成功」。

判据：`run_once_reports_busy_when_same_job_is_executing`——同一用例里先占闸断言 `Busy`、
释放后断言 `Started`（双向，避免"恒返回 Busy"也能过）。

### B358-4 部门树裁剪：单一纯函数实现

新增 `utils/deptTree.ts:22` `filterDeptTree(nodes, drop)`，契约三条：纯函数（不改入参）、
结构共享（只复制被剪路径）、零变化零分配（无节点被丢弃时返回原数组引用）。

- `user/index.vue:830`：`filterDeptTree(list, n => n.disabled === true)`，删除
  `JSON.parse(JSON.stringify(tree))`（`user/index.vue:832` 处注释说明原因）。
- `UserFormDialog.vue:283`：`filterDeptTree(props.enabledDeptOptions ?? [], n => n.id === form.value.deptId)`，
  删除本地 `pruneDeptTree` 副本。

判据：`utils/deptTree.test.ts` 5 例（递归丢弃、原引用返回、结构共享、按 id 排除且不改入参、空树）。

### B358-5 选择器对话框：筛选与页码随开窗归零

- `role/selectUser.vue:134`：`show()` 先重置 `pageNum/userName/phonenumber` 再写 `roleId`。
- `tool/gen/importTable.vue:133`：`show()` 先重置 `pageNum/tableName/tableComment`。
- 参照实现是 `notice/ReadUsers.vue:103-108`（本来就是清的）。

## 三、同类横向检索（铁律 3，逐维）

| 维度 | 检索键 | 命中点 | 判定 |
| --- | --- | --- | --- |
| 同一判据 | `shell_single_quote` / 脚本生成 | 全仓仅 `op_recording::build_script` 一处生成可执行脚本；`.http`/json 为数据格式 | 已覆盖；`.http` 同步折控制字符 |
| 同一判据 | `target="_blank"` 无 rel | 模板字面由 `blankNoopener.guard` 覆盖（4 站点+）；v-html 面本轮补齐 | 两把尺互补，无第三形态 |
| 同一判据 | 树裁剪就地改写 | `filterDisabledDept` + `pruneDeptTree` 两副本 → 收敛单源 | 已消除；新调用方无副本 |
| 同一入口 | `run_once` 受理语义 | `scheduler::run_once` 唯一实现；调用方仅 `sys_job_service::run_job_once` 与单测 | 已覆盖；集成测试仍 200 |
| 同一渲染分支 | 选择器对话框 `show()` | `selectUser` / `importTable` 命中；`ReadUsers` 本来正确；其余 `show()`（`createTable`）是表单初始化无筛选 | 已修两处，无第三处 |
| 共享工具调用方 | `sanitizeHtml` | `DetailView.vue`、`notice-center/index.vue` 两处调用 | 钩子在工具内，调用方自动继承 |
| 共享工具调用方 | `filterDeptTree` | `user/index.vue`、`UserFormDialog.vue` 两处 | 均为纯调用，无深拷贝残留 |

补充：前端 `JSON.parse(JSON.stringify(...))` 全仓复扫——余量集中在测试与 `user/index.vue` 之外
的既有单点（`useColumnPreferences` 等已按 b339/b355 处理），本轮无新增同类。

## 四、验证

| 面 | 命令 | 结果 |
| --- | --- | --- |
| axum 编译 | `cargo check --lib --tests` | 绿 |
| axum 格式 | `cargo fmt --check` | 绿 |
| axum 静态 | `cargo clippy --lib --tests -- -D warnings` | 绿（0 warning） |
| axum 调度面 | `cargo test --lib scheduler::tests` | 43 passed / 0 failed（含新用例） |
| axum 录制面 | `cargo test --lib recording` | 60 passed / 0 failed（含 recording_command 集成 7 例） |
| axum 任务集成 | `cargo test --lib integration_tests::sys_job` | 3 passed / 0 failed（Redis 就绪后） |
| vue 单测 | `vitest run utils/deptTree utils/index` | 28 passed |
| vue 受测面 | `vitest run importTable + 5 个守卫/绑定用例` | 33 passed / 6 files |
| vue 类型 | `vue-tsc --noEmit` | 绿 |
| vue 风格 | `eslint`（8 个改动文件）+ `prettier --check` | 绿 |

环境说明：集成用例需 Redis。本轮按既有口径在 WSL 起 `redis-server --requirepass stepby123`
（`PONG` 后复跑），首跑 3 例因连接超时失败、环境就位后全绿——按"环境缺位非代码"，如实记录。

## 五、悬挂与终态

- 悬挂审计：提交后 `python scripts/dangling_audit.py` 判红 1 枚（vue 的 lint-staged 备份
  `fec6e25`）→ 核 `fec6e25^{tree} = HEAD 8d37ca1^{tree} = 27d5f32`、`git diff --name-only` 为 0 文件
  ⇒ 以旧归档 tip `abac2cd` 与本枚为父生成归档包装 `62e1e8b` 并入 `refs/archive/lint-staged-backups`
  （逐枚 `merge-base --is-ancestor` 核对），dispositions 登记完整 40 位 sha，`--update-baseline` 回填后复审 **绿**（归档覆盖 234 枚）。
- 工作区起始态干净（无悬挂提交需合并）。
- 终态哈希：axum `57e7283`、vue `8d37ca1`、根仓台账 `e4ff75f`、悬挂基线 `007e0b0`。
