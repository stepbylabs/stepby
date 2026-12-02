# 优化批次 b441（2026-12-02）

> 立项对的是「**同一句话，两个地方各写一遍，谁都没在守**」——以及**我自己在判断缺陷时
> 连续三次把"看起来没做"当成"确实没做"**。本轮的主案被自己证伪，留下的是一条结构性
> 收敛与一条能抓人的新守卫；证伪过程本身比结论更有用，全部记在 §3。

## 一、主案（证伪，但留下真产出）

### 1.1 最初立案

导出截断标记 `X-Export-Truncated` 声称"行数触顶时置位，前端据此提示只导了一部分"。
扫描发现：

| 位置 | 现象 |
|---|---|
| `sys_oper_log_handler.rs:439` | `truncated` 实参硬编码 `false` |
| `common/excel.rs:173`（旧版 `export_to_excel`） | 内部固定传 `false`，13 个调用点走它 |
| `ai/handler.rs:420` | 硬编码 `false` |

当时的结论是：超过 `EXPORT_MAX_ROWS`（5 万）时用户拿到被砍断的文件而界面说"成功"。

### 1.2 证伪

读透 `export_to_excel_with_fields` 内部（`common/excel.rs:236-239`）才发现：

```rust
let auto_truncated = rows.len() as u64 >= EXPORT_MAX_ROWS;
let final_truncated = truncated || auto_truncated;   // ← 构造点自己会兜
```

**调用方传 `false` 不影响正确性**——构造点按行数自己推导了一遍。
`common/excel.rs` 里那两条既有测试（`export_to_excel_auto_truncated_at_threshold`、
`export_to_excel_with_fields_and_truncation`）正是为此存在的，且一直是绿的。

反向验证（决定性）：**回到原始 HEAD**，把 `final_truncated` 改成只用调用方入参，
`export_to_excel_auto_truncated_at_threshold` **当场变红**。
⇒ HEAD 上"静默丢数据"不成立，既有测试守着这个启发式。

**所以 b441 主案 = 假缺陷**。按铁律 5 记为"证伪不成立"，附上面的实测证据。

### 1.3 留下的真问题：判据有两份，删任一份都不报错

假缺陷底下压着一个真问题：**"要不要提示截断"这条判据同时存在于两处**——
调用点的 `truncated` 实参与构造点的 `auto_truncated` 启发式，二者取或。
两处各自成立、互不设防：

- 删掉构造点启发式 ⇒ 只有 `export_to_excel` 那条链没提示（有测试能抓，见 1.2）；
- 把调用点全写回 `false` ⇒ **完全没有测试能抓**（这正是我一开始误判的成因）。

第二种形态在 HEAD 上是"靠远端兜底活着"，没人知道那个兜底是唯一的依靠。

**落地（4 文件）**：

| 文件 | 改动 |
|---|---|
| `common/excel.rs` | 新增 `export_is_truncated(row_count)` 唯一判据；`export_to_excel` 改为自己推导而非传 `false` |
| `ai/handler.rs:420` | `false` → `export_is_truncated(items.len())` |
| `handler/sys_oper_log_handler.rs:439` | `false` → `export_is_truncated(rows.len())` |
| `audit/handler.rs:183` | 私有副本删除，转调共享判据（注释早就写着"与 xlsx 同一口径"，此前 xlsx 侧根本没有判据） |

现在判据只有一个来源。构造点的 `auto_truncated` 仍然保留（纵深防御），
但**不再是唯一依靠**。

### 1.4 新守卫

`common::excel::tests::truncation_arg_guard_catches_literal_false_only`：
在既有那把「16 个导出调用点」采集锁里，对 `export_to_excel_with_fields` 的**最后一个实参**
断言不是字面 `false`。只拦字面量（从行数推导 / 布尔变量放行），因为后者的值编译期不可知。

**这条守卫当场抓到了 `ai/handler.rs:420`** —— 我此前只扫 `src/handler/` 漏了 `src/ai/`。
这正是"采集面必须覆盖全仓"的又一次实证。

变异验证：把 `sys_oper_log_handler` 的 `truncated` 改回 `false` ⇒ 守卫红
（`export_filename_is_the_same_localized_text_as_sheet_name` 报出
`src/ai/handler.rs: 导出截断标记不得硬编码 false`，后修正该处后转绿）。

## 二、同类横向检索（铁律 3）

| 维度 | 检索键 | 命中 | 判定 |
|---|---|---|---|
| 同一判据 | `EXPORT_MAX_ROWS` 全部使用点 | 16 处（9 个 service + handler 侧） | 4 处判据已收敛；其余是取数上限本身，不涉及提示 |
| 同一入口 | `export_to_excel` / `export_to_excel_with_fields` 全部调用 | 15 + 1（`src/ai`） | **原扫描漏 `src/ai/handler.rs`，已补并修** |
| 同一渲染分支 | 前端 `X-Export-Truncated` 消费点 | `plugins/download.ts`、`api/system/auditChange.ts` | b226 已实现，链路完整，无需改 |
| 共享工具 | `export_is_truncated` 调用方 | 4 处（原 1 处私有 + 3 处新增） | 收敛完成，CSV 侧转调 |

**同时排除的邻域（有据）**：

- **页码钳制提示**（`x-page-num-clamped`）：后端 b432 已发头，前端 `useCrudTable.ts:497`
  已消费并纠正页码 —— 前后端完整闭环，非缺陷。
- **HTTP 429（资源闸）**：`request.ts:678-688` 在 HTTP 层已解析 `Retry-After` 挂到
  error 上供 `useRetryAfterLock` 消费，文案走后端 `error.common.resource_busy`
  （含"约 N 秒后"）—— 契约完整，非缺陷。
- **审计快照覆盖面**：`audit_snapshot::snapshot_or_null` 有 24 站点下限锁 + 归因
  非占位串锁，范围是既定设计，非缺陷。
- **分页/深翻页**：`common/page.rs` 已有 `offset_of` / `page_args` 单一事实源 +
  三把形状锁（动态排序 tie-breaker、静态排序 tie-breaker、禁手算 offset）—— 完整。
- **日期范围解析**：`datetime.rs` 已处理纯日期终点、DST 日历推进、ISO-T 三形态
  （b218/b238/b239 连续修过）—— 完整。

## 三、本轮真正的教训：**三次假阳性，同一个根因**

这不是"运气不好"，是判断方法的系统性偏差。三次都栽在同一处：

| # | 我以为的缺陷 | 实际 | 根因 |
|---|---|---|---|
| 1 | 113 个中文词条在英文包缺失 | 真实对象 4302 对 4302 完全对齐，我的**文本扫描器看不见多行字符串** | 判据（扫描器）的采集面不等于事实面 |
| 2 | 前端不处理 429 | `request.ts:678` 已解析 `Retry-After`，只在 `src/api/upload.ts` 里搜就下了结论 | 采集面只覆盖了一个文件 |
| 3 | 导出截断静默丢数据 | 构造点 `auto_truncated` 自己兜底，调用方传 `false` 也不影响正确性 | **只读调用点、没读被调方内部就下结论** |

第 1 条尤其典型：那条"zh/en 键对齐"守卫本来就在仓里（`i18n/locales/i18n.test.ts:117`），
**它一直是绿的、而且是对的**；我凭空造出 113 个"缺失"却没有先问"为什么这个守卫没红"。
这正是本仓反复记过的形态——**判据报红/报绿之前先问"它扫得到吗"**，
这次要补一句反向的：**我报红之前也要问"既有守卫为什么没红"**。

第 3 条的教训更硬：`truncated` 这个形参名暗示"调用方必须传对"，
但它的契约其实是"**可选提示，构造点会自己算**"。**参数名不是契约，函数体才是。**

## 四、验证

| 项 | 结果 |
|---|---|
| 后端全量 `cargo test -j 4 --lib` | **3069 passed / 0 failed / 1 ignored**（315.12s） |
| `common::excel::tests` | **24 passed / 0 failed** |
| 新增判据 | 2 条（边界同尺 + 硬编码 false 守卫） |
| 变异验证 | 3 处：在调用点回退 `false`（守卫红，抓出 `src/ai` 漏网）；在 HEAD 删构造点兜底（既有测试红，证伪主案）；恢复后全绿 |
| `cargo clippy --all-targets -D warnings` | 零 error / 零 warning |
| `cargo fmt --check` | 干净 |

**全量测试的必要性**：本轮改的是 `common/excel.rs`——16 条导出端点的公共构造点，
属"改共享工具必须跑全量"的情形。

## 五、挂账

**无。** 主案已明确结局：**证伪不成立**（附 1.2 实测证据）；其底下的真问题（判据双份）
已落地收敛并配可证伪守卫。

