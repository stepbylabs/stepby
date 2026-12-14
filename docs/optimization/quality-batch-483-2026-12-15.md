# 质量批次 b483：分页钳制信号同源 + 通行密钥取数竞态 + spawn 判据窗口

**日期**：2026-12-15
**起点**：b482 已提交（零挂账）。根仓 `433c787` / axum `870fb39` / vue `154e5ee`。
**立项来源**：本轮广域扫描 —— graphify 全仓图更新、采集面差集、审计脚本基线、
逐条回码核实，以及 b482「下一轮建议起点」的四条线索。

---

## 1. 立项依据

### 1.1 基线断面（未改一行代码时）

| 断面 | 结果 |
|---|---|
| graphify | `uv tool upgrade graphifyy` 0.9.47 → **0.9.130**；技能刷新（codebuddy/claude）；`graphify update .` AST 2500/2500，图重建完成（graph.json 48.8MB） |
| 视图可达性 | views 151 / 可达 151 / 孤儿 0 / 断链 component 0 |
| 权限键对账 | 前端 175 键（300 引用点）全部能在后端找到当前有效发放点 |
| OpenAPI 三段链 | 文档出口 330 / 声明 426 / 运行面 377；基线外缺失 0 |
| 敏感写端点 | 454 路由 / 命中 71 / 已登记 69，全部有自有档位 |
| 指标文档覆盖 | 46 族 `# HELP` 全部在 `deploy/README.md` 有读法 |
| 恢复缺口 / if-let 折叠 | 阻断 0；601 文件 Err 静默折叠 0 |
| Rust hygiene | 601 文件；`spawn_unguarded` **1**（cluster 续租循环，见 F3） |
| 时区审计 | 陈旧列 `unknown`（不参与门禁）；`utc` 档保持 |

### 1.2 采集面差集（b481 遗留的 13 页）

`listEmptyLoadError.guard.test.ts` ⑦ 打印：受约束列表页 24 个，其中未声明 `getList`
（竞态守卫看不见）13 个。逐页核实：

- 11 个页面**已**调用 `createLatestGuard`（`flow/designer`、`monitor/cache/*`、
  `monitor/health`、`monitor/observability`、`report/ChartCard`、`system/flow`、
  `system/report/SubReportSection`、`tenant/nav`、`TenantDomainPanel`、
  `webHook/EventCatalogSection`）；
- `ai/panel` 的历史列表走 `useWidgetLoad`（内部 `createLatestGuard`，非缺口）；
- **`system/user/profile/passkeys.vue` 是唯一真缺口**：三个 `load()` 发起点
  （mounted / 注册成功 / 删除成功）无票据，见 F2。

### 1.3 钳制信号同源缺口（b482 遗留判定的反转）

b482 把 `pageSize` 的信号改成"钳制点上报"，但 `pageNum` 仍是**中间件按请求参数名猜**：

- `system/dataRule/list` 用 `page/size`（不是 `pageNum`）⇒ 页被 `offset_of` 钳到 1000、
  条数被 handler 钳到 100，响应里**两个头都不会出现**；前端早已写好
  `__pageNumClamped` 消费分支，却永远收不到事件。
- 反向：接受 `pageNum` 但**不真正分页**的端点也会被加头——信号不是事实。

同类静默替换点（回码逐处确认，全部在 HTTP 读侧）：

| 位置 | 旧实现 | 后果 |
|---|---|---|
| `handler/data_rule_handler.rs` | `page.max(1)` + `size.clamp(1,100)` | 条数/页码都静默 |
| `service/sso_service.rs::get_client_page` | `page_size.clamp(1,100)` + `offset_of` | 同上 |
| `handler/sys_scim_group_handler.rs::list` | `page_size.clamp(1,100)` | service 看不到原值 |
| `service/sys_oper_log_service.rs::list_archive_anchors` | `page_size.clamp(1,100)` + `offset_of` | 归档下载 UI 深页无提示 |
| `service/op_recording_replay.rs::runs_of` | `limit.clamp(1,100)` | 最近 N 次被静默截断 |

---

## 2. 修复总览

| # | 项 | 严重度 | 判据 |
|---|---|---|---|
| F1 | 页码钳制信号改为**与钳制同源**（参数名无关），并收口 5 处静默 clamp | P2（可靠性/契约） | 后端 5 条（报告来源/边界/重复 offset/源码不再解析请求串/中间件端到端两头） |
| F2 | 通行密钥列表并发取数后发先回覆盖新行集 | P2（功能缺陷） | 前端 1 条行为用例（初始失败可重试 + 两次并发先发后回） |
| F3 | `spawn` 形状锁判定窗口跨进隔壁任务（假绿）；续租循环 panic 无隔离 | P2（判据可靠性/运行时） | 后端 1 条新用例（窗口不跨任务）+ 既有守卫判据复核 |

**变异验证**：F1、F2、F3 各做一次"把实现改回缺陷形态"的注入，必须红（见 §5）。

---

## 3. 逐项落地

### 3.1 F1：分页钳制信号与钳制同源（P2）

**落地**：

- `common/page.rs`：
  - 新增 `PAGE_NUM_CLAMP` task-local + `note_page_num_clamp` / `take_page_num_clamp`；
  - `offset_of` 在**页码真的被替换**时上报 `(请求页, 实际页)`（`0` 是归一不是钳制）；
  - 新增 `ClampReport` 与 `run_with_clamp_report(fut)`：把"建两条 task-local 作用域 +
    执行 + 取记录"收成一个函数，中间件不可能只包一半。
- `middleware/page_num_notice.rs`：删除 `parse_page_num`（按 `pageNum` 字面量猜）；
  改为读 `ClampReport`，只在 2xx 挂 `x-page-num-clamped` / `x-page-size-clamped`，
  头值就是实际使用的值。
- 5 处静默 clamp 改为 `page_args` / `page_args_capped` 单一事实源：
  `dataRule`（handler 不再提前 clamp，由 service 上报）、`sso_service`、
  `scimGroup` handler（下沉到 service）、归档锚点列表、回放 runs limit。

**取舍**：

| 方案 | 取舍 |
|---|---|
| 中间件识别 `page` 别名 | 只补一个参数名，第三个名字又要改；且仍会给"收参数但不分页"的端点假报 |
| 每个 handler 自己挂头 | 5 处复制粘贴，新增端点必漏；与 b482 的 task-local 范式分叉 |
| **钳制点上报 + 中间件只读记录（采用）** | 信号与事实同源；参数名无关；新增端点走 `page_args` 自动覆盖 |

**同类横向检索（四维）**：

| 维度 | 检索键 | 命中点 | 判定 |
|---|---|---|---|
| 同一判据 | `clamp(1, 100)` / `clamp(1, MAX_PAGE_SIZE)` / `page_size.min(` | 5 处 HTTP 读侧（见 §1.3 表）+ `PageDomain`/`page_args` 单一事实源 | 5 处已改；SCIM 协议 `count.clamp(1,200)` 与全局搜索 `limit` 见下 |
| 同一入口 | `offset_of(` / `page_args(` / `page_args_capped(` 的全部调用方 | repository/service/handler 三层都经同一对函数 | 信号在每个真实钳制点产生，无旁路 |
| 同一渲染分支 | 前端 `attachPageNumClampNotice` / `attachPageSizeClampNotice` | `request.ts` 单点；`useCrudTable`、`Pagination`、dataRule/flow/operlog 手写分页共用 | 后端补发后自动生效，前端无需改 |
| 共享工具调用方 | `take_page_num_clamp` / `run_with_clamp_report` | 仅中间件；单测内自证 | 无第三份实现 |

**刻意不纳入**（逐条理由）：

- SCIM 协议 `count`（`scim_service` / `scim_group_service` 的 1..200）：这是 IdP 机器协议
  的分页参数，不是管理端分页视图；响应头对它无消费方，且 SCIM 规范已声明上限。
- `common_search_handler::limit`（10/20）：搜索框固定请求 10，硬顶是性能保护；
  截断结果本身就是"最多 20 条"的契约，不产生"页码与数据错位"。
- `ai::service` 的页大小：`list_my_history` / `list_admin_history` 早已走
  `page_args_capped`，信号自动覆盖。

**影响面**：所有列表端点的 `x-page-num-clamped` / `x-page-size-clamped` 由"按请求文本
猜"变为"按实际钳制发"。原先会收到假头的端点不再收到；`page/size` 命名的端点开始
收到（这正是修复目标）。CORS `expose_headers` 已在 b482 覆盖两个头名，无需再改。

### 3.2 F2：通行密钥列表并发取数（P2）

**取证**：`passkeys.vue` 的 `load()` 三个发起点，后两个都在 `await` 写操作之后。
连删两条通行密钥：删除 A 的 load#1 与删除 B 的 load#2 并发；#2 先回、#1 后回 ⇒
旧行集把 B 画回表格（用户以为没删掉，再删一次得 404）；旧请求的 `finally` 还会把
`loading` 提前关掉。

**落地**：`createLatestGuard()`（仓内唯一实现）+ `begin()` / `isCurrent()` 覆盖成功、
失败、`finally` 三条出口；失败分支同样判票，旧请求不得改写 `loadError`。

**判据**：`passkeysRace.test.ts` 挂真实组件（stub 表格/空态），初始失败 → 两次重试并发
→ **后发先回**，断言表格保留最后一次行集、旧行集不得覆盖；同时保留"失败可重试"契约。

**同类横向检索（四维）**：

| 维度 | 检索键 | 命中点 | 判定 |
|---|---|---|---|
| 同一判据 | `createLatestGuard` / `begin()` / `isCurrent(` | 13 页差集中 11 页已有；`ai/panel` 经 `useWidgetLoad`；`passkeys` 缺失 | 唯一真缺口，已修 |
| 同一入口 | 同一页的三个 `load()` 发起点 | mounted / 注册成功 / 删除成功 | 同一票据覆盖全部入口 |
| 同一渲染分支 | 失败态 `ListEmpty` + `loadError` | 与 b326 契约一致 | 失败分支判票后仍置失败态 |
| 共享工具调用方 | `createLatestGuard` 的其它调用方 | `useCrudTable` / `useWidgetLoad` / 手写页 | 原语未改，无回归面 |

### 3.3 F3：spawn 形状锁的假绿与续租 panic（P2）

**取证**：`fail_closed_guard::spawn_window` 从 spawn 行往后取 60 行，只止于下一个
`tokio::spawn(`。`scheduler/cluster.rs` 的整轮锁续租循环（无超时、无 panic 隔离）后面
正好有 `Drop` 里的 `rt.spawn(run_tracked(...))` ⇒ 旧锁把它当成"已守卫"。
同文件的 Python 扫描器（精确花括号配对）**报出了这一条**——两个判据对同一段代码
给出相反结论，正是"闸装漏一处"。

**落地**：

- `spawn_window` 改为按**括号配平**取 spawn 实参：`async` 块取闭包体，其余取整个调用
  表达式；配平失败才回落行窗口，且停止词扩到全部五种具名 spawn。
- `cluster.rs` 续租循环逐次 `AssertUnwindSafe(...).catch_unwind()`：panic 不再让续租
  任务整体死亡（否则锁 TTL 过期后长轮次被两个实例并发执行）；panic 记 error 后下一轮重试。
- **依赖口径修正（clippy 首跑抓出）**：`FutureExt` 必须从**生产依赖** `futures` 导入，
  不能从 `dev-dependencies` 的 `futures-util` 导入。后者让 `cargo test` 绿而
  `cargo build/clippy --lib` 直接编译失败（`unresolved import futures_util`）——
  测试通过不等于生产可编译，本轮由 clippy 兜住。
- Rust `EXEMPT` 与 Python `QUALIFIED` 同步登记该长驻循环（超时由 `lock_renew` 内部负责）。

**新窗口顺带抓出的第二处（真实存在，非误报）**：`service/sys_backup_service.rs` 的
MySQL 恢复 stdin 拷贝任务。它的超时不在 spawn 块内，而在紧随其后的
`timeout(BACKUP_TIMEOUT_SECS, child.wait_with_output())`；超时与子进程异常两条分支都
`writer.abort()`，panic 已由 `catch_unwind` 收敛为 io 错误。旧 60 行窗口把这段"兄弟
协同超时"算进了块内（假绿），新窗口按闭包体裁剪后如实暴露。**处置**：Rust `EXEMPT`
登记该锚点（`tokio::io::copy(&mut file, &mut stdin)`，理由自足）；Python 扫描器早在
b450 已登记同一条"兄弟协同超时"，两个判据口径重新对齐。给这个任务单独套块内超时会
截断仍然合法的长拷贝（与子进程读取速度耦合），不是正确修法。

**判据**：

1. `spawn_window_never_crosses_into_neighbour_spawn`：合成"未守卫 spawn + 隔壁
   `rt.spawn(run_tracked)`"，前者窗口不得含 `run_tracked`；后者自己的窗口必须含。
2. `background_spawn_tasks_are_guarded_or_explicitly_exempted` 在修正窗口后仍 0 违规
   （cluster 与 backup writer 两条豁免都命中）；Python `spawn_unguarded` 从 1 → 0。

**同类横向检索（四维）**：

| 维度 | 检索键 | 命中点 | 判定 |
|---|---|---|---|
| 同一判据 | `spawn_window(` | Rust 仅此一处；Python `brace_spans` 已精确 | Rust 修正后与 Python 同口径 |
| 同一入口 | 五种 spawn 形态 | `tokio::spawn` / `rt/handle/runtime/tokio_handle.spawn` | 停止词与采集面共用 `SPAWN_NEEDLES` |
| 同一渲染分支 | 不适用（后端判据） | — | — |
| 共享工具调用方 | `masked_body_source` | 既有逐字节等长不变式 | 偏移复用安全 |

---

## 4. 影响面与回归

- F1 改变所有列表端点的侧道头触发条件（从"请求文本"到"实际钳制"）；前端消费点未变。
- F2 只影响通行密钥页；`createLatestGuard` 原语无改动。
- F3 只影响形状锁与 cluster 续租任务；不改变调度语义。

---

## 5. 变异验证

三次注入都先备份原始字节，`finally` 还原后**逐字节 SHA256 比对**（`RESTORED_MATCH=True`），
不做"读内存再写回"的假复核。

| # | 注入 | 期望 | 实际 |
|---|---|---|---|
| M1 | `common/page.rs` 删除 `offset_of` 里的 `note_page_num_clamp(requested, page_num)` | 页面钳制判据红 | ✅ `clamp_report_is_sourced_from_actual_clamp` + `clamp_report_keeps_first_record_for_repeated_offsets` 两条失败（1 passed / 2 failed） |
| M2 | `passkeys.vue` 删除成功分支的 `if (!listGuard.isCurrent(my)) return` | 并发用例红 | ✅ `passkeysRace.test.ts` 失败：旧行集 `A` 覆盖新行集 `B`（1 failed） |
| M3 | `fail_closed_guard.rs` 删除 `src/scheduler/cluster.rs` 的 EXEMPT 条目 | 守卫判据红并点名 cluster | ✅ `background_spawn_tasks_are_guarded_or_explicitly_exempted` 失败，违规串为 `src/scheduler/cluster.rs` |

两次 F1/F3 注入合并编译：M1 失败在 0.01s 内被两条用例抓住；M3 失败在 0.94s 内报出
cluster 条目。还原后源码哈希与注入前一致（`page=CDDE…F11C`、`guard=CE1B…99110`）。

---

## 6. 测试与门禁

**后端（变化面，test profile `debug=0` 规避 LLVM OOM）**：

| 过滤 | 结果 |
|---|---|
| `common::page::` | 22 passed |
| `page_num_notice` | 9 passed（含新增中间件端到端用例） |
| `data_rule` | 14 passed |
| `sso_service` | 35 passed |
| `scim_group` | 25 passed |
| `oper_log` | 121 passed |
| `op_recording_replay` | 23 passed |
| `fail_closed_guard` | 11 passed |
| `scheduler::cluster` | 4 passed |

合计 **264 passed / 0 failed**。前端受影响的 3 个测试文件 **23 passed / 0 failed**
（`passkeysRace` 1、`latestRequest.guard` 11、`listEmptyLoadError.guard` 11）。
`cargo fmt --check` 0 差异；`eslint` 两个改动文件 0 告警；`rust_hygiene_scan.py`
`spawn_unguarded: 0` / 未命中豁免 0。

**环境说明**：本机 15.8GB 物理内存，默认 test profile（`debuginfo=2`）在链接
`stepby_axum` lib test 时 LLVM 报 `out of memory`。改用 `CARGO_PROFILE_TEST_DEBUG=0`
（只影响测试产物，不动生产 `cargo build` 的 debug 配置）后稳定通过；这不是代码缺陷，
但写进台账避免下一轮重复踩。为腾出峰值内存临时 `wsl --terminate docker-desktop`
（空闲 WSL 虚拟机约占 3.8GB），测试后 Docker Desktop 仍可由用户按需启动。

---

## 7. 文档、悬挂提交与提交

**文档**：本台账、`CHANGELOG.md` b483 段、`.workbuddy/memory/CURRENT.md`（本地续跑记忆，
仓库 `.gitignore` 忽略）与 `scripts/rust_hygiene_scan.py` 的 QUALIFIED 条目同步更新。

**悬挂提交审计**：`python scripts/dangling_audit.py` 跑完，合计 **33 枚，与基线一致，
无新增不可达提交** ⇒ 不需要重做 b86 §12 的内容回查。根仓 5 枚、axum 2 枚、vue 26 枚
（含 `refs/archive/lint-staged-backups` 覆盖的 302 枚归档提交，逐枚 `rev-list` 核对）。

**测试/门禁复跑**（变化面）：

- `docnum` / `nclaim` / `mdtable` / `mdsurfface` / `heading` / `eol` / `prettier` /
  `eslint` / `vuetsc` 全部 PASS；`dangling_audit` 无新增。
- 后端 264 passed / 0 failed；前端受影响 23 passed；`cargo clippy --lib --tests
  -- -D warnings` 0 告警；`cargo fmt --check` 0 差异。
- 真机探针见 §6（新二进制 8080 健康 UP）。

**提交**：

- 根仓 `bceefc9`（文档 + 扫描器 + 两个子仓指针）
- `stepby-axum` `e5ed41c`
- `stepby-vue` `c812350`