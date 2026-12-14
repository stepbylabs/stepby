# 质量批次 b484：每页条数钳制的归属信号 + 导出死分页清理 + 陈旧守卫修复

**日期**：2026-12-15
**起点**：b483 已提交（零挂账）。根仓 `9efb886` / axum `e5ed41c` / vue `c812350`。
**立项来源**：b484 广域扫描；b483「下一轮建议起点」逐项回码；前后端分页信号链路复核。

---

## 1. 立项依据

### 1.1 基线断面（未改一行代码时）

| 断面 | 结果 |
|---|---|
| 视图可达性 | views 151 / 可达 151 / 孤儿 0 / 断链 component 0 |
| 权限键对账 | 前端 175 键（300 引用点）/ 后端 499 键；已撤销菜单键 2，全部无当前引用 |
| OpenAPI 三段链 | 文档出口 330 / 声明 426 / 运行面 377；基线外缺失 0 |
| 敏感写端点 | 454 路由 / 命中 71 / 已登记 69，全部有自有档位 |
| 指标文档覆盖 | 46 族 `# HELP` 全部有读法 |
| 恢复缺口 / if-let 折叠 | 阻断 0；601 文件 Err 静默折叠 0 |
| 时区审计 | 3 列 `utc` 档；陈旧列 `unknown` 不参与门禁 |
| 分页余量 | `page_size.clamp` / `limit.clamp` 仅剩 `page.rs` 自身与 3 个有业务语义的调用点 |

### 1.2 为什么不新增更大的功能批次

扫描后逐项核实，`CURRENT.md` 列出的五条下一轮线索均未形成**可证伪的新缺陷**：

- 12 个未声明 `getList` 的列表页：确认使用 `createLatestGuard` 或 `useWidgetLoad`，
  不是"漏了竞态守卫"；
- `listPageSurface.ts` 待办：现状是登记表，不是行为缺口；
- 5 个 `reserve-selection` 手写取数页：选择保留与分页信号无关；
- `runs_of` UI 上限文案：后端已有钳制头，前端展示属体验优化而非缺陷；
- 其余为已登记的设计取舍。

因此本轮转入**已有链路的可靠性缺口**：分页钳制信号的作用域、导出 DTO 的死参数、
以及 b483 重构后变成红灯的静态守卫。

---

## 2. 修复总览

| # | 项 | 严重度 | 判据 |
|---|---|---|---|
| F1 | `x-page-size-clamped` 是全局广播，订阅方按"值不相等"改写**无关页面**的分页器 | P2（功能缺陷） | 前端 4 条行为用例 + 静态守卫 |
| F1b | `pageSize=0` 被归一为 1 时误报"钳制"，前端会把控件拉到每页 1 条 | P2（契约正确性） | 后端 2 条（报告层 + 端到端不出头） |
| F2 | 操作日志导出 DTO 保留 `pageNum/pageSize` 并做**从未被 service 读取**的 clamp | P3（死代码/契约误导） | 源码形状 + OpenAPI 契约一致性 |
| F3 | b483 重构后 `pageSizeClamped.guard` 的 L3b 仍断言旧调用形态，**测试本身是红灯** | P2（判据可靠性） | 守卫改为钉"统一作用域 + 生产代码仍有 scope" |
| F4 | 新归属头漏了跨仓字面量守卫与 CORS 断言；且 `requested` 缺失时仍按"只收缩"回退 | P2（跨域/混合版本可靠性） | 前端 1 条行为用例 + L3c/L3d 静态守卫 |

**设计取舍**：归属头 `x-page-size-requested` 与钳制头**成对下发**，而不是让前端从请求参数
猜"这次请求的 pageSize 是多少"。猜的实现会在 `page/size`、`limit` 等不同参数名的端点
再次失效——b483 的 F1 已经证明"信号必须与钳制同源"。

---

## 3. 落地细节

### F1：每页条数钳制信号的作用域

**立案形态**：`Pagination` 是全局注册组件，50 个页面共用；keep-alive 下多个实例同时挂载。
旧实现：

```text
if (Number(pageSize.value) !== actual) pageSize.value = actual
```

一个页面请求 `pageSize=1000` 被后端钳到 100，广播到达时：

- 另一个页面当前是 10 ⇒ 被改成 100；
- 另一个页面当前是 200、自己的业务上限也是 200 ⇒ 被压到 100；
- 反向：`actual=200` 的信号会把 10 抬到 200。

**同一判据的第二个副本**：`useCrudTable` 的 `clampedSize !== pageSize`。

**修复**：

- 后端 `middleware/page_num_notice.rs` 在条数钳制时同时写
  `x-page-size-clamped: <actual>` 与 `x-page-size-requested: <requested>`；
  `router/mod.rs` 的 CORS `expose_headers` 增加该头。
- 前端 `request.ts` 解析请求值，仅当 `requested > clamped` 时挂到响应对象
  `__pageSizeRequested`，并把它作为第二个参数广播。
- `Pagination`：`requested === undefined` 直接返回；`pageSize !== requested` 返回；
  只有 `current > actual` 才收缩。
- `useCrudTable`：只向下纠正；响应带 `__pageSizeRequested` 时，当前 `pageSize` 必须等于它。
- `Pagination` 的 pageNum 信号**未加归属头**：页码上限 `MAX_PAGE_NUM=1000` 是全局常量，
  任何大于 1000 的显示都必然越界；把所有这样的控件拉回 1000 不会造成"别人的上限压我"
  的问题。每页条数不同，各端点有 100/200/50000 等不同上限，才需要归属。

### F1b：`pageSize=0` 不是钳制

**立案形态**：b431 把 `pageSize=0` 归一为 1（避免 `LIMIT 0` 的 `total>0 / rows=[]`），
但 `note_page_size_clamp(0, 1)` 仍会记录 `(0,1)`，中间件发出 `x-page-size-clamped: 1`。
前端订阅者会把控件拉到 1，用户看到"每页 1 条"——非法值归一被伪装成业务上限。

**修复**：`note_page_size_clamp` 与 `note_page_num_clamp` 共用判据
`requested <= actual ⇒ 不记录`；只有越过上限才是"钳制"。
中间件侧再加一道 `requested > actual` 才写头，双保险。

### F2：操作日志导出 DTO 的死分页

**立案形态**：

```text
handler/sys_oper_log_handler.rs:
    page_size: dto.page_size.clamp(1, EXPORT_MAX_ROWS)

service/sys_oper_log_service.rs:
    find_page_filtered(0, EXPORT_MAX_ROWS)   // 不读 page_size
```

clamp 是死计算，注释却让人以为导出受请求页大小限制；OpenAPI 也把
`pageNum/pageSize` 声明成导出参数，契约与真实行为不一致。

**修复**：

- `OperLogExportDto` 删除 `page_num` / `page_size` 字段及两个 default helper；
  serde 对旧前端多发的字段默认忽略，行为不变。
- handler 固定传 `page_num: 1, page_size: EXPORT_MAX_ROWS`，并注明导出不走分页、
  截断由 `X-Export-Truncated` 表达。
- 前端 `monitor/operlog` 的导出参数删除 `pageNum/pageSize`，不再发送会被忽略的字段。

**为什么不是"给导出加分页"**：导出语义是"符合条件的全量（上限 5 万）"。
给导出加分页会让"导出当前页"与"导出全部"混淆，且与 `X-Export-Truncated` 的既有契约冲突。
本项是清理死参数，不是改导出语义。

### F3：b483 重构后的陈旧守卫

**立案形态**：`pageSizeClamped.guard.test.ts` 的 L3b 断言
`PAGE_SIZE_CLAMP.scope(` 出现在 `page_num_notice.rs`，而 b483 已把作用域收进
`common/page.rs::run_with_clamp_report`。该守卫在 b483 终态会红——b483 未跑到该文件。

**修复**：

- 中间件侧只扫描**生产段**（`#[cfg(test)]` 之前），并钉到真实调用表达式
  `page::run_with_clamp_report(next.run(req))`；
- `common/page.rs` 的生产段必须同时有 `PAGE_SIZE_CLAMP.scope(` 与 `take_page_size_clamp`。

这样既抓"中间件没走统一作用域"，也抓"作用域/取记录被从 page.rs 删掉"。
**判据守行为不变式（信号必须被包在作用域内），不守某个函数名。**

**变异实证暴露的第三层盲区**：M3 第一次注入（把生产调用改成不存在的
`page::run_without_clamp_report`）仍然**绿**——因为同一文件里的测试代码和文档注释
都含 `run_with_clamp_report` 字面量，`toContain` 被它们满足。把断言改成
"生产段 + 完整调用表达式"后才变红。这与 b481「判据扫不到被审对象所在段」同族：
**按整文件匹配，等于允许测试/注释替生产接线作证。**

### F4：归属头的跨仓契约与缺失语义

**立案形态**：

- 新头只有后端单测钉字面量，前端守卫只钉旧的 `x-page-size-clamped`；
  任一侧改名 ⇒ 前端 `requested` 永远 `undefined`，归属判断静默失效。
- CORS `expose_headers` 少这个头 ⇒ 跨域部署下浏览器不把该头交给 JS，
  同样退回"无身份信号"。
- `requested === undefined` 时旧实现仍按"只收缩"改写控件；无身份信号仍可能压掉
  另一个页面的 200 条分页器。"不修正"比"改错"便宜。

**修复**：

- 前端 L3c 增加 `x-page-size-requested` 的 CORS 清单断言；
- 新增 L3d：`request.ts` 与 `page_num_notice.rs` 的归属头字面量必须逐字相同；
- `Pagination` 在 `requested === undefined` 时直接返回，并补一条行为用例。

---

## 4. 同类横向检索（四维）

| 修复 | 维度 | 检索键 | 命中点与判定 |
|---|---|---|---|
| F1/F1b | 同一判据 | `pageSize.value !== actual`、`clampedSize !== pageSize`、`requested <= actual` | `Pagination`、`useCrudTable` 两处消费副本已改为"归属匹配 + 只收缩"；后端两处上报统一走 `note_page_size_clamp`。无第三份副本 |
| F1/F1b | 同一入口 | `onPageSizeClamped`、`__pageSizeClamped`、`PAGE_SIZE_CLAMP` | 消费点 3 个（request 拦截器、Pagination、useCrudTable）全部覆盖；生产上报点 2 个（`PageDomain::limit`、`page_args_capped`）共用同一函数 |
| F1/F1b | 同一渲染分支 | `x-page-size-clamped`、`x-page-size-requested` | 响应头构造点唯一（`page_num_notice` 中间件）；CORS 清单已加；跨域守卫 L3c/L3d 已补 |
| F1/F1b | 共享工具全部调用方 | `Pagination` 全局注册、`useCrudTable` 全量页面 | `Pagination` 不是每页改；`useCrudTable` 全量测试 103 条通过；未发现绕开 `useCrudTable` 又自行消费 `__pageSizeClamped` 的页面 |
| F2 | 同一判据 | `EXPORT_MAX_ROWS` + `page_size` | 其他导出端点多数使用显式 `export_*` 方法并直接 `find_page_filtered(0, EXPORT_MAX_ROWS)`，不存在同形状死 clamp；`OperLogExportDto` 是唯一"DTO 有分页字段但 service 不读"的已登记项 |
| F2 | 同一入口 | `/monitor/operlog/export` 前后端 | handler、DTO、前端下载参数三处已对齐；旧前端多发字段被 serde 忽略 |
| F2 | 同一渲染分支 | 导出表单体 / OpenAPI | OpenAPI 由 DTO 自动派生，删除字段即消失；前端不再发送 |
| F2 | 共享工具全部调用方 | `download()` 的导出页 | 仅清理 operlog 的已证实死参数；其他页面导出仍使用 `queryParams`，但对应服务端若显式全量取数，属同一模式，未在本轮扩大改动面（避免把行为清理混入 16 个未经证实的端点） |
| F3 | 同一判据 | `PAGE_SIZE_CLAMP.scope(` | 生产代码命中 1 处（`common/page.rs`）；守卫的旧断言已改写，未发现第二个断言旧形态的测试 |
| F3 | 同一入口 | `run_with_clamp_report` | 中间件唯一调用点；其它测试直接调 `page::` 函数，不依赖中间件 |
| F3 | 同一渲染分支 | 静态守卫文件 | `pageNumClamped.guard` 未涉及该生产代码，无需改 |
| F3 | 共享工具全部调用方 | `stepby-vue` 受影响测试 | 4 个文件 127 条通过；`vue-tsc` 退出 0 |
| F4 | 同一判据 | `x-page-size-requested` | 后端定义 1 处、前端读取 1 处、CORS 1 处、守卫 2 处；已逐字对齐 |
| F4 | 同一入口 | `onPageSizeClamped` 第二参数 | request 拦截器广播、Pagination 订阅；无第三个订阅者 |
| F4 | 同一渲染分支 | 缺失请求值时的行为 | `Pagination` 不再回退改写；`useCrudTable` 保留"响应自带身份"的本地纠正（响应对象本身属于该请求，不是全局广播） |
| F4 | 共享工具全部调用方 | `attachPageSizeClampNotice` | 仅 `request.ts` 成功分支调用；新增 `__testables` 入口不重复声明 |

---

## 5. 验证

### 5.1 变化面测试

| 面 | 命令 | 结果 |
|---|---|---|
| 后端分页中间件 | `cargo test --lib page_num_notice::` | **9 passed** |
| 后端公共分页 | `cargo test --lib common::page::` | **22 passed** |
| 前端分页/组合式/守卫 | `npx vitest run src/components/Pagination/index.test.ts src/composables/useCrudTable.test.ts src/utils/pageSizeClamped.guard.test.ts src/utils/pageNumClamped.guard.test.ts` | **127 passed** |
| 后端 clippy | `cargo clippy --lib --tests -- -D warnings` | 退出 0 |
| 前端类型 | `npx vue-tsc --noEmit` | 退出 0 |
| 前端 lint/format | ESLint 变更文件；Prettier `--check` | 均退出 0 |

### 5.2 变异验证

| 变异 | 期望 | 结果 |
|---|---|---|
| 把 `Pagination` 的 `requested` 归属判断删掉、退回"只收缩" | b484 新增"缺请求值"用例红 | **M1 红**，命中"缺请求值头时不得改写控件" |
| 把 `note_page_size_clamp` 的 `requested <= actual` 改为 `==` | `pageSize=0` 报告层用例红 | **M2 红**（退出 101），命中"pageSize=0→1 是下限归一" |
| 中间件把 `run_with_clamp_report` 换成不存在的函数 | L3b 守卫红 | **M3 红**；首次仍绿（测试/注释满足字面量），改"生产段 + 完整表达式"后变红 |
| 还原 | 逐字节等于注入前 | 三次均 SHA256 一致 |

### 5.3 真机探针（新二进制）

重建 `stepby-axum.exe` 后重启 8080（日志 `%TEMP%\stepby-b484-backend.out/.err`）：

| 请求 | 结果 |
|---|---|
| `/monitor/operlog/list?pageNum=2000&pageSize=1000` | 200；`x-page-num-clamped=1000`、`x-page-size-clamped=100`、`x-page-size-requested=1000` |
| `/monitor/operlog/list?pageNum=1&pageSize=0` | 200；**两个条数头都不出现**（非法值归一不伪装成钳制） |
| `/system/dataRule/list?page=2000&size=500` | 200；三头齐全：`1000` / `100` / `500`（`page/size` 参数名端点同样可观测） |
| `/monitor/operlog/list?pageNum=1000&pageSize=100` | 200；边界值**无头** |
| `POST /monitor/operlog/export`，表单带 `pageNum=1000&pageSize=1` | 200；xlsx 313,270 bytes；无 `X-Export-Truncated`。按 1 行导出不可能有这个体积 ⇒ 分页字段确实被忽略，导出按全量取数 |

### 5.4 门禁断面

| 门禁 | 结果 |
|---|---|
| `docnum` / `nclaim` / `mdtable` / `mdsurfface` / `heading` / `eol`（含 synth） | **11 PASS / 0 FAIL** |
| `vuetsc` / `eslint` / `prettier`（含 synth） | **5 PASS / 0 FAIL** |
| `openapisynth` / `openapiaudit` | **2 PASS / 0 FAIL** |
| `fmt` | **1 PASS / 0 FAIL** |
| `clippy -j 4 --workspace --all-targets -- -D warnings` | **1 PASS / 0 FAIL**（126s） |

**图谱**：graphify 0.9.130（已是最新），补装 `tree-sitter-sql` 后重建；
43,845 nodes / 91,730 edges / 1,635 communities，`graphify-out/graph.json` 48,471,779 bytes，
首轮 SQL 解析告警已消失。

### 5.5 本轮未跑全量测试

按用户约束，本轮只跑变化面；全量测试留到第 10 轮（b490 或等价节点）。
本轮已确认 `vue-tsc`、ESLint、Prettier、`cargo fmt`、clippy 无新增失败；
未跑 `cargo test --lib` 全量（3193 条）。

---

## 6. 悬挂提交处置

`dangling_audit.py` 首跑红：stepby-vue 新增 1 枚不可达提交 `86816c3`
（`WIP on main: 154e5ee`，2026-12-15 02:18）。

**内容回查**：

- `git diff --stat 154e5ee 86816c3` 只有 2 个文件（`passkeys.vue`、`passkeysRace.test.ts`，
  147 insertions / 1 deletion）；
- 这两个文件的 blob 与 b483 提交后的 HEAD 逐字符相同；
- `git diff --name-only 86816c3 HEAD` 输出为空（0 文件）⇒ 零独有内容，**无需合并代码**。

**处置**：按既有归档形态，以旧归档 tip `bccc220` 与本枚为父生成归档包装 `306bd75`
（tree 不变），`refs/archive/lint-staged-backups` 前移到 `306bd75`；
`--update-baseline` 把该枚并入 `archived` 段（302 → 303），并把逐文件证据写进
`dispositions`。

**提交时又产生一枚**：前端提交触发 lint-staged，留下 `6254327`（`WIP on main: c812350`）。
它的 tree `b436d88` 与 b484 提交 `5371a7c` 的 tree **逐字符相同**，
`git diff --name-only 6254327 5371a7c` 为空 ⇒ 零独有内容。以 `306bd75` 与本枚为父
生成归档包装 `0b7d7fd`，归档引用前移，`archived` 增至 304 枚。

**复跑**：33 枚已知悬挂、无新增；归档 304 枚逐一 `rev-list` 核对可达。

---

## 7. 下一轮建议起点

1. 检查其余导出端点是否也把列表分页参数原样暴露给 OpenAPI（F2 的同族，但需逐端点
   确认服务端是否全量取数，不能批量删除）；
2. 检查手写分页页面对 `x-page-size-clamped` 的消费情况——`Pagination` 已覆盖，
   但仍有页面自己渲染分页控件；
3. 复核 `page_args_capped` 的自有上限与 `note_page_size_clamp` 的"首条记录"语义，
   防止同一请求两条分页通道各报一个值（当前调用点未发现）。