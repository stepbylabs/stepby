# 质量批次 b432：深翻页钳制可见化 + 三处判据/工具缺口

> 变化面轮（全量测试仍每十轮一次）。本轮 **4 项**：1 项用户可见缺陷、1 项假功能、
> 2 项测试工具的判据缺口（其中一项会让越权级缺陷变成假绿）。

---

## 一、深翻页钳制静默：页码与数据错位，且用户无从得知

### 真机取证（改造前）

后端 `common::page::offset_of` 把 `page_num` 钳到 `MAX_PAGE_NUM`（1000），目的是给
`OFFSET deep × limit` 的扫描代价设上界。钳制本身是刻意的（返回**边界页**而非空集），
但**没有任何信号回到调用方**：

```text
/monitor/logininfor/list?pageNum=1000&pageSize=10   -> first3=[21253, 21252, 21251]
/monitor/logininfor/list?pageNum=2000&pageSize=10   -> first3=[21253, 21252, 21251]
/monitor/logininfor/list?pageNum=999999&pageSize=10 -> first3=[21253, 21252, 21251]
```

三行 `first3` **逐字相同**，响应里既没有回显实际页码、也没有任何头。而前端
`el-pagination` 按 `total`（30913）算出 **3093 页**，用户可以点"最后一页"或直接跳页：

> 界面写着"第 3093 页"、表格里是第 1000 页的数据 —— 而且没有任何提示。

做数据核对/审计的人会据此得出"这段时间没有记录了"的错误结论。这不是"少翻了几页"
的体验问题，而是**读到的数据与它声称的位置不符**。

### 修法（与既有 `X-Export-Truncated` 同范式）

| 层 | 改动 | 理由 |
|---|---|---|
| 后端 | 新增 `middleware/page_num_notice.rs`：请求 `pageNum > MAX_PAGE_NUM` 且响应 2xx 时回 `x-page-num-clamped: <实际页码>` | 不扩主契约（改响应体要动所有列表 DTO 与消费方），偶发事件走侧道 |
| 前端（拦截器） | `utils/request.ts::attachPageNumClampNotice`：读头 → 挂 `__pageNumClamped` 到响应对象 → **每会话提示一次** → 广播给订阅者 | 连续翻页会连着触发，逐次弹窗等于刷屏；挂字段让数据层能自纠 |
| 前端（数据层） | `useCrudTable::getList` 读到 `__pageNumClamped` 就把 `pageNum` 纠回实际页，**不重发** | 本次响应的 `rows` 本来就是边界页的数据，纠正后三者自洽；再发只会拿到同一份内容 |
| 前端（组件层） | `components/Pagination/index.vue` 订阅 `onPageNumClamped`，越界时 `currentPage = max` | 全仓还有一批**手写分页**的页面（operlog / dataRule / flow designer）自己管 `page` ref，拦截器碰不到；全局注册的分页器是两路交汇点，一处覆盖 50 个页面 |
| 文案 | `common.pageNumClamped`（中英双语，含 `{max}`） | 文案必须说出**上限是多少**与**下一步怎么办**（缩小筛选或导出） |

### 复验（真机，9 条双向断言）

```text
PASS 超限 2000      status=200 x-page-num-clamped='1000' 期望有
PASS 超限 999999    status=200 x-page-num-clamped='1000' 期望有
PASS 边界 1001      status=200 x-page-num-clamped='1000' 期望有
PASS 边界 1000      status=200 x-page-num-clamped=None   期望无
PASS 第 1 页        status=200 x-page-num-clamped=None   期望无
PASS 缺 pageNum     status=200 x-page-num-clamped=None   期望无
PASS 空值 pageNum=  status=200 x-page-num-clamped=None   期望无
PASS pageNum=0      status=200 x-page-num-clamped=None   期望无
PASS 数据一致性：pageNum=1000 与 2000 的行序逐字相同=True
```

**为什么边界两侧都要断言**：只断言"超限时有头"的话，一个恒真的实现（无论多少页都加头）
同样能过；而把判据写成 `>=` 会把合法请求也标成被钳。

**为什么空值单独一条**：`?pageNum=` 经 b431 的归一后该键消失，本层不得把"没提交"
读成"被钳"——两个判据共用一条链路，必须证明互不污染。

---

## 二、`PageCursor` 是假功能，且它带的是**修之前的**页大小口径

### 立案

`common/page.rs` 里定义了完整的 `PageCursor { last_id, page_size }`（含 `enabled()` /
`limit()` / `Default` + 3 条单测），**零生产使用**：

- 三处 keyset 列表（oper_log / logininfor / user）各自在自己的查询 DTO 里声明
  `last_id: Option<i64>`，limit 走 `PageDomain::limit()`；
- `docs.rs` 的 `schemas(...)` 从未注册它 ⇒ 连 OpenAPI 里都不存在。

更要紧的是它的 `limit()`：

```rust
pub fn limit(&self) -> u64 { self.page_size.min(MAX_PAGE_SIZE) }   // 下限 0
```

b431 刚把同文件的 `PageDomain::limit()` 从 `min` 改成 `clamp(1, MAX_PAGE_SIZE)`，真机
证据是 `pageSize=0` ⇒ `{"total":2,"rows":[]}`（前端渲染"共 2 条 / 本页无数据"）。
**同一个文件里两份页大小判据，只修了有使用者的那一份**——"修一处不是修一类"的又一次
实例，只是这次"没修的那份"因为零使用而永远不会被真机回归。

### 处置：删除而不是"修好留着"

留着就得同时维护两条口径，且无人使用的那条永远得不到真机回归。真正被复用的是
`apply_keyset_filter`（3 个调用方），它只接收 `Option<i64>`，不需要 DTO 包装。

删除范围：结构体 + `Default` + impl + 2 条只测它的单测；原位置留一段说明
（为什么删、删掉的两个后果），避免下一轮又有人"补回来"。

### 新增锁：页大小钳制全仓唯一形态

`page_limit_clamp_always_has_lower_bound`：扫全仓生产码，任何"页大小上限"都必须是
`clamp(1, …)`，禁止 `.min(MAX_PAGE_SIZE)` / `page_size.min(`；同时钉 `clamp(1,` ≥ 3 处
（`PageDomain::limit` / `page_args_capped` / 带业务上限的调用方）。

配控制组 `page_limit_guard_catches_synthetic_violations_and_spares_legit_math`：
3 条真实历史形态必须被抓，5 条"与页大小无关的 min"不得误伤。

---

## 三、探针 429 假红：工具自己把断言吃掉

### 立案

`queryvalues` 子命令在一次批跑里连发 30+ 个列表请求，撞上全局令牌桶
（`sys_rate_limit` 的 `*` 档：capacity=100、refill=10/s）后**四条断言直接判红**：

```text
[FAIL] 导出表单体：空 status 不得导成空表 | status=429 数据行=-1
```

看着像业务坏了，实际是**探针自己打太快**——同一份断言单独跑全绿。这类假红最坏的地方
不是噪音，而是它训练人"看到 429 就忽略"，等到真的限流缺陷出现时已经没人看了。

### 修法

`Ctx.http` 拆成 `http`（带退避）+ `_http_once`（单次）：

- 只对 **429** 重试（其它状态原样返回，不掩盖 4xx/5xx）；
- 等多久读 `Retry-After`（后端按缺额算出来的秒数），缺省 1s，**上限 3s**
  （真有 30s 档位的端点，越等越说明它不适合做黑盒断言，如实返回让调用方判断）；
- 每次重试打一行 INFO —— 静默重试等于把"探针速率过高"藏起来。

复验：`queryvalues` 从 4 FAIL → **0 FAIL**。

---

## 四、探针的 xlsx 解析器对 `inlineStr` 失效（假红 + 未来的假绿风险）

### 立案

`exportfilters` 有一条长期红的断言：

```text
[FAIL] operlog fields=operTime ⇒ 表头恰 1 列 | header=['']
```

手工解包同一个 xlsx 后看到，后端写的是 **完全正确** 的：

```xml
<row r="1"><c r="A1" s="1" t="inlineStr"><is><t>操作时间</t></is></c></row>
```

而 `_xlsx_rows` 的实现是"先找 `<v>`，找不到就 `append('')`"，于是 `t="inlineStr"`
的单元格永远读成空串——它下面那个 `t="inlineStr"` 分支是**走不到的死代码**。

### 为什么这条不只是"表头红了"

目前数据行走 `sharedStrings`，所以"应为 0 行"的断言尚未被污染。但只要 `common::excel`
哪天把数据也改成 `inlineStr`（写大表时省一层索引是常见优化），**读不到内容 = 0 行**
就会让"过滤没进 SQL ⇒ 导出了全表"这类**越权级**缺陷变成假绿。判据的采集面不该依赖
"当前实现恰好用哪种字符串存储"。

### 修法

先按 `t` 属性分流，再取值：`t="s"` ⇒ sharedStrings 查表、`t="inlineStr"` ⇒ 取 `<is>`
内文本、其余 ⇒ 取 `<v>`。同时补 `xml_unescape`（`&amp;` / `&#10;` 之类的实体还原）——
不还原时"含 `&` 的标签"与期望值永远不相等，"单元格内换行"会被当成单行。

复验：`exportfilters` 从 1 FAIL → **0 FAIL**，表头读出 `['操作时间']`。

---

## 五、同类横向检索（四维）

| 维度 | 检索键 | 命中 | 判定 |
|---|---|---|---|
| 同一判据 | `page_size.min(` / `.min(MAX_PAGE_SIZE)` | 生产码 **0 处**（仅剩本轮锁的文档与控制组夹具） | 已收敛；由 `page_limit_clamp_always_has_lower_bound` 钉死 |
| 同一判据 | `clamp(1,` 全部形态 | `page.rs`×2（PageDomain / page_args_capped）、`sys_oper_log_handler`（EXPORT_MAX_ROWS）、`sys_oper_log_service`（100）、`ai/service`（EXPORT_MAX_ROWS）、`ai/gate`（256） | 都是"下限 1 + 业务上限"，同源 |
| 同一入口 | 「钳到上限但无信号」的其它面 | `EXPORT_MAX_ROWS` ⇒ **已有** `X-Export-Truncated`（前端 `download()` 公共点消费）；`MAX_PAGE_NUM` ⇒ **本轮补上** | 两条侧道头现在对称：都设在**唯一构造点**、都在前端**公共消费点**读 |
| 同一入口 | `offset_of` 的全部调用方 | `PageDomain::offset` / `page_args` / `page_args_capped` | 三处都经同一函数 ⇒ 页码钳制对本轮新增的 header 天然一致（header 也按同一常量判） |
| 同一渲染分支 | 前端读响应头的位置 | `request.ts` 的 blob 分支（`x-export-truncated` / `download-filename`）与 JSON 分支（本轮 `x-page-num-clamped`） | 同一个文件、同一个拦截器；新增第三个侧道头时应继续加在这里 |
| 共享工具 | `_xlsx_rows` 的调用方 | `export()`（2 条导出族断言）与 `queryvalues`（1 条） | 修复后三处全跑，`exportfilters` + `queryvalues` 均 0 FAIL |
| 共享工具 | `Ctx.http` 的调用方 | 全部 18 个子命令 | 退避逻辑在**唯一入口**，新增子命令默认继承 |

---

## 六、验证

| 项 | 结果 |
|---|---|
| `cargo check --all-targets` | 0 error |
| `cargo clippy --all-targets -D warnings` | 0 warning |
| `cargo fmt --check` | 通过 |
| 全量 `cargo test --lib` | **3011 passed / 0 failed / 1 ignored**（340.68s） |
| 全量 `vitest run` | **365 文件 / 3310 用例全绿** |
| `vue-tsc --noEmit` | 通过 |
| 新增后端测试 | 5（中间件：解析/边界/头形状/接线锁）+ 2（页大小钳制锁与控制组）= 7；删除 2（只测 PageCursor 的） |
| 新增前端测试 | 3（`useCrudTable` 钳制纠正 ×3）+ 5（跨仓一致性守卫 L1–L5）= 8 |
| 真机探针 | 新增 `paging` 子命令（9 条断言，全 PASS）；`queryvalues` / `exportfilters` 由假红转真绿 |
| 业务流程链路 | `flows` / `job` / `alert` / `notice` / `auditops` / `report` / `backup` / `upload` / `gen` / `routers` / `ws` / `lockout` 全部 0 FAIL |
| 门禁电池 | 见 `_scratch/b432_gates.log` |

---

## 七、已知边界（不是缺陷，附为何不是）

1. **钳制本身保留**（不改成 400）。`MAX_PAGE_NUM` 的语义是**扫描代价上界**而非数据边界，
   返回边界页比返回空集更符合"用户还在浏览"的意图；改成 400 会让"深链 bookmark 失效"
   变成硬错误。本轮做的是**让它可见**，不是改变它的语义。

2. **只对 2xx 设置响应头**。4xx/5xx 根本没走到分页查询，挂一条"页码被钳"只会误导。
   真机上 `GET /system/user/999999901`（404）确认无该头。

3. **前端不自动重发**。纠正页码后 `rows` / `total` / `pageNum` 三者自洽，重发只会拿到
   同一份内容（`offset_of` 的判据是严格大于，第 1000 页本身不触发）。多一次请求是纯浪费，
   且会让"请求次数"类断言（`useCrudTable` 的 b303 双请求守卫）变脆。

4. **`ai/gate` 的 `limit.clamp(1, 256)` 不动**。那是 AI 列表的业务上限，前端 pageSize
   固定在选项内（≤100），真实用户到不了 256；且该端点不属分页响应族，没有 `total`
   可供前端判断"我没拿全"。真要做需要单独的信号位，超出本轮范围，已记在此处。

5. **`PageCursor` 删除后 `keyset` 能力不减**。`apply_keyset_filter`（3 个调用方）与
   三处 repository 的 `order_by_desc(PK)` 是真实实现；被删掉的只是"没人构造的 DTO 壳"。
