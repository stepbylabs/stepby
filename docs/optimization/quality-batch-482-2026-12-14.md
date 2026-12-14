# 质量批次 b482：参数校验字段显示名 + `pageSize` 钳制信号（b432 同族另一半）

**日期**：2026-12-14
**起点**：b481 已提交（零挂账）。根仓 `224d36f` / axum `ff8342e` / vue `814961a`。
**立项来源**：本轮广域扫描 —— 132 把门禁基线 + 接口边界真机探针 + 前端 api × 后端
OpenAPI 对账 + 逐条回码核实。

---

## 1. 立项依据

### 1.1 基线断面（本轮起点，未改一行代码时）

| 断面 | 结果 |
|---|---|
| 门禁全量（`scripts/run-gates.py`） | **PASS 123 / FAIL 0 / UNRUN 9**（132 把，2064s）。UNRUN 均为状态依赖：`docdelta`（需文档变更）、`backendlog` / `operlog` / `operlogprobe`（需运行中的后端日志）、`endpcov` / `clickfail`（浏览器/库静默）、`actsynth`/`actgate`/`rdsynth`（同族环境依赖） |
| 后端 libtest | 3189 passed（基线跑进 libtest PASS 419.9s） |
| 前端 vitest | 388 文件 / 3502 用例全通过 |
| 前端 api → 后端 OpenAPI | 366 条入口（去重 350）对 330 个文档端点；161 条"查不到"逐条核实为字符串拼接截断/query 串/未文档化模块，**无真实缺失** |
| GET 路由存在性 | 33 条 404 全部是 `'/system/config/' + id` 这类拼接前缀的假阳性 |
| 安全面 | security headers 齐备；`v-html` 均经 escape/sanitize；`target="_blank"` 均有 `noopener`；`window.open` 带 `noopener,noreferrer` |

### 1.2 接口边界探针（15 项，真机）

12 项 OK；3 项已定性：

| 探针 | 结果 | 定性 |
|---|---|---|
| `pageNum=-1` / `pageSize=-5` / `abc` | 400「请求参数解析失败」 | **按设计**（非法输入 400 合法），但文案不点名字段 ⇒ F1 的旁证 |
| 3MB body | 400（不是 413） | **非缺陷**：`DEFAULT_BODY_LIMIT_BYTES = 10MiB`，3MB 正常接收后由 garde 拒绝；响应恰是 `notice_title: 长度不能超过 50` ⇒ F1 立案 |
| `GET /system/user/export` | 405 | **探针用错方法**：导出注册为 POST |

### 1.3 证伪清单（不修的理由，逐条回码）

| 候选 | 核实结果 |
|---|---|
| 43 个 dialog 无 `resetFields` | 均为 `destroy-on-close` 或非表单 ⇒ 不成立 |
| 7 个删除函数无确认闸 | 实际都走 `confirmAction` ⇒ 不成立 |
| 5 个页面无竞态守卫 | `http-debugger` 有 `:loading` 互斥、`ai/panel` 有 `aiBusy` 跨写者互斥，其余为一次性取数 ⇒ 不成立 |
| 14 个页面缺空态 | 实际用 `<list-empty>` 小写组件（扫描漏配） ⇒ 不成立 |
| garde 规则 vs `ZhCn` 实现 | 使用面 = length/range/email/custom/ascii/dive，`ZhCn` 全覆盖 ⇒ 无缺口 |
| `pageNum=-1` 改宽容钳制 | 非法输入 400 是正确语义 ⇒ 不改 |
| 用 `tr!` 做字段标签 | `tr!` 只接受字面量 key，字段名是运行时值 ⇒ 不可行（见 §2.1 取舍） |

---

## 2. 修复总览

| # | 项 | 严重度 | 判据 |
|---|---|---|---|
| F1 | 参数校验错误把数据库列名（snake_case）透给用户 | P2（UX/i18n） | 后端 3 条（派生面覆盖锁 + 表一致性 + 真机形态回归）+ 前端无需改（后端已发人读文案） |
| F2 | `pageSize` 被静默钳制、无任何信号（b432 同族另一半） | P2（可靠性/契约） | 后端 2 条（`page_args` 边界与作用域 + `PageDomain::limit()` 主通道）+ 头名形状锁；前端 1 个守卫文件 + 2 条行为用例 |
| F2b | **CORS `expose_headers` 漏了两个钳制头**（F2 四维检索派生） | P2（跨域部署才暴露） | 后端 1 条（清单形状锁 + 防自吞锚点）+ 前端守卫 L3c |

**变异验证**：F1 的派生锁、F2 的边界判据各做一次"把实现改回缺陷形态"的注入，
必须红（见 §5）。

---

## 3. 逐项落地

### 3.1 F1：校验错误字段名人性化（P2）

**取证**：`src/common/error.rs` 的 `impl From<garde::Report>` 直接 `format!("{path}: {err}")`；
真机 `POST /system/notice` 带超长标题返回：

```json
{"code":400,"msg":"notice_title: 长度不能超过 50"}
```

`notice_title` 是数据库列名，界面写的是"公告标题"。中文用户看到英文蛇形标识、
英文用户看到同一串标识 + 英文规则，都无法判断该改哪个输入框。

**方案取舍**：

| 方案 | 取舍 |
|---|---|
| `tr!` + YAML 键 | **不可行**：`tr!` 只接受字符串字面量 key，字段名是运行时 `Path` |
| 从 doc 注释抽标签 | **不可行**：注释不保证存在、含范围说明、无英文 |
| 静态双语表 + camelCase 回退（**采用**） | 与 `OPER_BUSINESS_TYPES` / `MODULE_TITLES` 同范式；可判据化 |

**落地**：

- `common/i18n.rs`：`VALIDATION_FIELD_LABELS`（182 条，覆盖 174 个字段）+
  `validation_field_label`（按 locale 选 zh/en）+ `camel_case`（未登记字段回退）。
- `common/error.rs`：路径取**叶子字段名**（`columns[0].column_name` → `column_name`），
  查表拼 `标签 + 分隔符（zh「：」/ en ": "）+ 规则消息`；空路径（结构体级 `custom`）
  原样输出，不拼空标签。

**判据**：

1. `common::i18n::tests::every_garde_field_has_a_display_label`：扫生产码里带
   **实际规则**（非 `skip`）的 `#[garde(...)]` 后紧跟的 `pub <field>:`，与标签表
   双向对账（字段 ⊆ 表）；采集面地板 200 文件 / 40k 行 / ≥120 字段。
   **抽取器按括号配对**，不按 regex ——b482 第一版用 `#\[garde\(([^)]*)\)\]` 被
   `length(chars, min = 1, max = 50)` 的嵌套括号骗过，只抽到 `skip` 字段（0 个真实
   字段）；括号配对后 174 个。
2. `validation_field_labels_are_unique_and_translated`：键唯一、双语非空、规模地板。
3. `common::error::tests::validation_error_uses_localized_field_labels`：合成
   `notice_title` 超长 DTO 走 `i18n::validate` → `ServiceError`，断言 zh 以
   「公告标题：」开头且**不含** `notice_title`，en 以 `Notice Title: ` 开头；
   嵌套路径 `columns.column_name` 断言「字段名：」。

**同类横向检索（四维）**：

| 维度 | 检索键 | 命中点 | 判定 |
|---|---|---|---|
| 同一判据 | `format!("{path}: {err}")` / `report.iter()` | 仅 `error.rs::From<garde::Report>` 一处 | 唯一实现，已修 |
| 同一入口 | 所有 `i18n::validate(` 调用 → `?` → `From<Report>` | 全仓 DTO 校验走同一转换 | 单点修复即全覆盖 |
| 同一渲染分支 | 前端 `resolveApiErrorMessage` / 表单 toast | 直接展示后端 `msg`，无二次字段名映射 | 无需前端改（后端已发人读文案） |
| 共享工具调用方 | `pick` / `validation_field_label` | `pick` 语义未变；新函数仅 `error.rs` 调用 | 无影响面 |

**影响面**：所有 4xx 校验错误的 `msg` 文案（字段前缀由列名变为显示名）。
`handler/user_facing_error_i18n_guard.rs` 禁"4xx 构造器裸中文字面量"——本改动走
静态表 + `pick`，不触发；`error.rs` 既有单测（`from_garde_report_joins_messages`）
的期望串已按新契约更新。

### 3.2 F2：`pageSize` 钳制信号（P2）

**取证（真机）**：

```text
GET /monitor/operlog/list?pageNum=1&pageSize=1000
  -> rows.length = 100, total = 6451, 响应头里没有任何钳制提示
GET ...?pageSize=5000  -> 同样 100
GET ...?pageSize=0     -> rows.length = 1（b431 已定的下限语义，但同样静默）
```

`common/page.rs`：`MAX_PAGE_SIZE = 100`；`PageDomain::limit()` 与
`page_args_capped()` 两条通道都会把 `pageSize` 换成实际上限。分页器仍写"每页
1000 条"，用户按这个数字估算覆盖面（核对"这批 300 条都在不在"）时只看到前 100 条。

**方案取舍**：

| 方案 | 取舍 |
|---|---|
| 中间件按请求值猜（`pageSize > 100`） | **否决**：`page_args_capped(..., 200)` 的观测端点请求 500 时实际用 200，中间件按 100 判会写错值 |
| 中间件读响应 `rows.length` 启发式 | **否决**：启发式；末页行数天然少于上限，会误报 |
| **钳制点 task-local 上报 + 中间件写头（采用）** | 信号与事实同源：只有真的发生 `clamp` 才记录，记录的就是实际值 |

**落地**：

- `common/page.rs`：
  - `PAGE_SIZE_CLAMP`（task-local `Cell<Option<(u64,u64)>>`，请求值/实际值）；
  - `note_page_size_clamp`（`try_with`：作用域外静默忽略；同请求只留首条）；
  - `take_page_size_clamp`（读并清空）；
  - `PageDomain::limit()` 与 `page_args_capped()` 在 `requested != actual` 时上报
    （自有上限端点上报**它自己的上限**）。
- `middleware/page_num_notice.rs`：用 `PAGE_SIZE_CLAMP.scope(...)` 包住整个内层栈
  （不然 handler 里的上报出了作用域读不到）；2xx 且有记录 ⇒
  `x-page-size-clamped: <实际值>`；新增 `PAGE_SIZE_CLAMPED_HEADER` 常量。
- 前端：
  - `utils/request.ts`：`attachPageSizeClampNotice`（成功分支读头、挂
    `__pageSizeClamped`、广播订阅者、每会话一次 `ElMessage.warning`）+
    `onPageSizeClamped` + 测试复位；
  - `composables/useCrudTable.ts`：读到 `__pageSizeClamped` ⇒ 纠正
    `queryParams.pageSize`，**不重发**（本次 rows 就是按实际条数取的）；
  - `components/Pagination/index.vue`：订阅并纠正控件、卸载退订（覆盖手写分页页面）；
  - i18n：`common.pageSizeClamped`（zh/en，`{max}`）。

**判据**：

1. `middleware::page_num_notice::tests::page_size_clamp_is_recorded_inside_scope_only`：
   边界 `MAX_PAGE_SIZE` **不记录**、`+1` 记录为 `(101, 100)`、作用域外静默。
2. `page_size_header_name_shape`：头名字面量锁（前端按字面量读）。
3. 前端 `utils/pageSizeClamped.guard.test.ts`：L1 接线 / L2 写回 / L2b 组件订阅与退订 /
   L3 跨仓头名逐字同源 / L3b 中间件必须有 `scope`（否则信号永不触发）/ L4 文案 /
   L5 反脆弱。
4. `useCrudTable.test.ts` 新增 2 条：带 `__pageSizeClamped` 纠正到 100 且不重发；
   不带时保持请求值。

**同类横向检索（四维）**：

| 维度 | 检索键 | 命中点 | 判定 |
|---|---|---|---|
| 同一判据 | `clamp(1,` / `MAX_PAGE_SIZE` | `PageDomain::limit`、`page_args_capped` 两处（已同时上报）；其余命中是 `size`/`limit`/`days`/`capacity` 等**不同参数**的独立上限 | 两处 pageSize 通道已收敛；其余不同判据 |
| 同一入口 | `page_size` 直接进 repository（不经两条通道） | 逐点抽查：导出走 `EXPORT_MAX_ROWS`；观测类走 `page_args_capped` | 无第三处 pageSize 通道 |
| 同一渲染分支 | 分页器的 `limit` 显示 | `useCrudTable` + `Pagination` 两条路径已同时纠正（与 b432 页码同构） | 已覆盖 |
| 共享工具调用方 | `note_page_size_clamp` / `take_page_size_clamp` | 上报 2 处、消费 1 处（中间件） | 新增工具无外部调用方 |

### 3.3 F2b：CORS `expose_headers` 漏了两个钳制头（P2，横向检索派生）

**取证**：`router/mod.rs` 的 CORS `expose_headers` 清单只有 4 个头
（`x-request-id` / `x-export-truncated` / `download-filename` / `retry-after`）。
`x-page-num-clamped`（b432）与 `x-page-size-clamped`（b482）都不在其中。

**失败序**：同源部署（本地 dev / 生产 SPA 同域）浏览器不设限，前端能读；
**跨域部署**（前端独立域名，CORS 生效）时浏览器只暴露 safelisted 头 ⇒
`request.ts` 读到 `undefined` ⇒ 两条钳制提示同时静默消失，而后端一切正常。
这正是"同一件事在两处有两套严格度"（AGENTS 第 5 条）：响应侧写了头、清单侧没登记。

**落地**：`expose_headers` 补齐两个头；后端加形状锁
`router::tests::cors_exposes_pagination_clamp_headers`（带"命中位置必须早于
`#[cfg(test)]`"的防自吞锚点——否则删掉真实清单后 `find` 会命中测试代码里的同名字面量，
判据恒绿）；前端 `pageSizeClamped.guard.test.ts` L3c 做跨仓同源。

**四维检索**：同一判据（`expose_headers` 是唯一清单）⇒ 已补；同一入口（所有自定义
侧道头都要经它）⇒ 逐个核对：`x-request-id`/`x-export-truncated`/`download-filename`/
`retry-after` 已在，两个钳制头补齐；同一渲染分支（前端 `headers?.[...]` 读取点）⇒
仅 `request.ts` 两处；共享工具 ⇒ 无。

**范围边界（写明，不是挂账）**：

- `sys_oper_log_handler.rs` 导出路径的 `page_size.clamp(1, EXPORT_MAX_ROWS)` 是**blob
  下载通道**，响应头不被 `request.ts` 的 JSON 拦截器消费；它的截断信号由既有
  `x-export-truncated` 负责（b432 已落地），与 `pageSize` 分页视野不同。
- `common_search_handler.rs` 的 `limit`、`data_rule_handler.rs` 的 `size` 是**不同
  参数名**（不是 `pageSize`），各自有独立上限语义，不挂本头。

---

## 4. 悬挂提交处置

`python scripts/dangling_audit.py`：32 枚不可达提交，**全部在基线内，无新增**
（根仓 4 / axum 2 / vue 26）。

逐枚核对内容：

| 仓 | SHA | 判定 |
|---|---|---|
| 根仓 | `57c01b3` / `4682cf9` / `6bfdca8` | `git cherry main` 为 `-`（patch 已在 main） |
| 根仓 | `3faf36d` → `d4063f7`（index on main）/ `ee41967`（untracked，空树） | `git diff <sha>^1 <sha>` **空输出**（空快照），`ee41967` 树为空 |
| axum | `b31b86a` → `e862921`、`1b5ebc9` → `90d4654`（index on main） | 同上：diff 为空 |
| vue | 26 枚 | 全部是 lint-staged WIP/archive 快照，已被 `refs/archive/lint-staged-backups` 覆盖（301 枚可达） |
| vue | `78544f4`（本轮提交 `154e5ee` 时 **pre-commit 钩子新产生**的 WIP 快照） | tree 与 `154e5ee` **逐字符相同**、`git diff --name-only` 0 文件 ⇒ 零内容损失；已归档为 `bccc220`（旧 tip `0cb9ddd` + 本枚），ref 覆盖升至 302 枚，`dispositions` 补证据 |
| axum | `9f56004`（补主通道判据后 `git commit --amend` 取代掉的旧提交） | `git diff 9f56004 870fb39` 只有 clippy 修正（9+/4-，测试构造语法）⇒ 新提交是超集，零独有内容；已带证据登记 |

**结论**：6 枚根仓/axum 悬挂提交是 **stash 的 index/untracked 占位空快照**，无任何
可合并内容（不是"没合的工作"）；vue 快照已由归档 ref 保留。**本轮无需合并、
无需改写历史**。提交后复核：`dangling_audit.py` 报 **33 枚、基线内有新增 0**，
归档覆盖 302 枚（301 + 本轮 `78544f4`）。

---

## 5. 验证断面（本轮只测变化面）

### 5.1 后端（受影响模块 + 新增判据）

| 命令 | 结果 |
|---|---|
| `cargo test --lib common::error` | **21 passed**（含新增 `validation_error_uses_localized_field_labels`） |
| `cargo test --lib common::i18n` | **24 passed**（含新增覆盖率锁与表一致性锁） |
| `cargo test --lib middleware::page_num_notice` | **8 passed**（含新增 4 条：头名 / 边界与作用域 / `PageDomain::limit()` 主通道） |
| `cargo test --lib router::tests::cors_exposes_pagination_clamp_headers` | **1 passed** |
| `cargo test --lib common::page` | **20 passed**（分页单一事实源未受破坏） |
| `cargo clippy -j 4 --workspace --all-targets -- -D warnings` | **0 警告**（首轮 4 条：2×collapsible_if + 1×question_mark + 1×rustfmt，已修） |
| `cargo fmt --all -- --check` | 0 差异 |
| `python scripts/run-gates.py --only docgate` | **PASS**（首轮红：`[`MAX_PAGE_SIZE`]` 跨模块 intra-doc link 未解析，已改全路径） |

### 5.2 前端

| 命令 | 结果 |
|---|---|
| `vitest run src/utils/pageSizeClamped.guard.test.ts src/utils/pageNumClamped.guard.test.ts` | **14 passed**（新守卫 8 + b432 守卫 6） |
| `vitest run useCrudTable.test.ts` | **101 passed**（含新增 2 条 pageSize 纠正用例） |
| 门禁 `vitest`（全量） | **PASS / 533s** |
| 门禁 `eslint` / `prettier` | **PASS**（新守卫文件首轮 prettier 不合规，已 `--write`） |
| `node scripts/check-vuetsc.mjs` | 类型债 **0 条**（基线 0；探针 2 条已知错误全部命中） |

### 5.3 真机（重建二进制 + 重启 8080 后）

```text
POST /system/notice  noticeTitle=60×"A"
  -> 400 {"code":400,"msg":"公告标题：长度不能超过 50","trace_id":"…"}

GET /monitor/operlog/list?pageNum=1&pageSize=1000
  -> 200 rows=100 total=6454  x-page-size-clamped: 100
GET ...?pageSize=100   -> 200 rows=100  无钳制头（边界不触发）
GET ...?pageSize=0     -> 200 rows=1    x-page-size-clamped: 1
GET ...?pageNum=2000&pageSize=1000
  -> 200 x-page-num-clamped: 1000 + x-page-size-clamped: 100（两闸同时）
```

跨域侧（带 `Origin: http://localhost:5173` 的真实响应）：

```text
access-control-expose-headers:
  x-request-id,x-export-truncated,download-filename,retry-after,
  x-page-num-clamped,x-page-size-clamped
```

### 5.4 其它门禁

`gatesynth` / `fmt` / `prettier` / `eslint` / `docgate` / `docdelta` / `docnum` /
`nclaim` / `vitest` / `mdtable` / `mdsurfface` / `heading` 全部 PASS。
`assertscan` / `dangaudit` / `vuetsc` 见收尾记录。未跑全量 libtest（b481 刚跑过全量 3189；
本轮改动面已按模块逐个覆盖）。

### 5.5 变异验证（"把实现改回缺陷形态"必须判红）

| # | 变异 | 命令 | 实测 |
|---|---|---|---|
| M1 | `error.rs::From<garde::Report>` 改回 `format!("{path}: {err}")` | `cargo test --lib -- common::error::tests::validation_error_uses_localized_field_labels --exact` | **红**：`running 1 test` / `test result: FAILED. 0 passed; 1 failed`，失败文案是判据自己的断言「中文界面必须显示人读标签，实际: notice_title: 长度不能超过 5」 |
| M2-a | `PageDomain::limit()` 删掉 `note_page_size_clamp(...)` 调用 | `cargo test --lib -- middleware::page_num_notice::tests::page_size_clamp_is_recorded_inside_scope_only --exact` | **绿（盲区实证）**：`1 passed` —— 既有判据只走 `page_args`/`page_args_capped`，而**列表端点的主通道是 `PageDomain::limit()`** ⇒ 删掉主通道上报，全套判据仍绿 |
| M2-b | 同一变异（`limit()` 不上报）+ 本轮新增的主通道判据 | `cargo test --lib -- middleware::page_num_notice::tests::page_size_clamp_is_reported_by_page_domain_limit --exact` | **红**：`running 1 test` / `FAILED`，`left: None, right: Some((101, 100))`，失败文案「PageDomain::limit() 必须上报被替换的事实（否则列表端点全部静默）」 |
| M3 | `request.ts` 成功分支删掉 `attachPageSizeClampNotice(...)` 调用 | `npx vitest run src/utils/pageSizeClamped.guard.test.ts` | **红**：`Tests 1 failed / 108 passed`，失败文案「提示调用必须写在成功分支里（4xx/5xx 走不到分页查询）」 |

M2-a 是本轮**变异验证抓出来的真缺口**：原判据覆盖的是"自有上限通道"，而实际列表端点绝大多数
走 `PageDomain::limit()`。已补 `page_size_clamp_is_reported_by_page_domain_limit`
（边界不记录 / 超限记录实际值），并用 M2-b 证明它确实抓得到这个变异。

三条都验证了"判据是活的"：用例真的被执行（`running 1 test`，不是 0 命中）、失败信息
是判据自己的文案（不是编译错）、还原后工作树干净（`git checkout --` 后 `git status` 空）。

---

## 6. 收尾七问

1. **判据形式**：F1 用"生产码派生字段 ⊆ 标签表"（不是人工清单）；F2 用"边界值
   双向"（100 不记录 / 101 记录）+ "作用域外静默"，都不是恒真表达式。
2. **采集面**：F1 有 200 文件 / 40k 行 / ≥120 字段地板；F2 有"必须有 scope"接线锁。
   两次采集面塌陷都被抓到（F1 首版 regex 只抽到 0 个真实字段 ⇒ 判据红；补括号配对
   后 174 个；F1 首跑还抓出 9 个脚本漏抽的短信字段）。
3. **判据恒绿**：F1 的"字段 ⊆ 表"在补表前实测差集 9（非空）；F2 的边界断言在
   `MAX_PAGE_SIZE` 与 `+1` 上必有一真一假。
4. **判据是否把缺陷钉成正确形态**：没有——F1 守"消息含人读标签且不含列名"（行为），
   不守某句实现；F2 守"头名/值/边界/作用域"（契约），不守中间件内部写法。
5. **同类点全扫了吗**：四维检索表见 §3.1 / §3.2 / §3.3；pageSize 两条钳制通道同时上报，
   并由检索派生 F2b（CORS expose 漏两个钳制头）。
6. **挂账清零了吗**：本批次无挂账（范围边界已写明理由，不是待办）。
7. **会让既有判据判红吗**：`from_garde_report_joins_messages` 的期望串按新契约更新
   （旧断言钉的正是缺陷形态的 `path: err`）；其余门禁复跑见 §5。

---

## 7. 零挂账声明

本轮无 `§挂账`。两个范围边界（导出 blob 通道、不同参数名的 `size`/`limit`）是
**已证明不属于本判据覆盖面**的决定，不是待办。