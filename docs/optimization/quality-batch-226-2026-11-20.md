# 质量批次 b226 台账（2026-11-20）— 导出链路：行数上限被二次钳制 + 截断标记无人消费

> **起点**：b225 收口态（根仓 `3065d0c` / axum `2edc191` / vue `d544200`），三仓 tracked 干净、
> 悬挂 17 枚全在基线、gitlink 一致、无 stash。
>
> **本轮选题**：换域扫描（导出/下载），沿"后端已经说了、前端有没有听"找链路断点。先查出
> **AI 问数历史导出恒为 100 行**（分页上限被二次钳制，且截断标记因此永不置位），再顺着
> 截断标记的消费面查出**直连下载通道从未读过它**（两条通道里 AI 历史页与通用下载插件都漏）。
> 两处都不是"少一句提示"：前者是**静默的数据缺失**，后者让同一份被截断的数据在不同入口
> 一个提示、一个静默。

## 0 裁决总览

| 来源 | 项 | 裁决 |
|---|---|---|
| 导出上限扫描 | `export_admin_history` 复用 `list_admin_history`，后者内部 `size.clamp(1, 100)` 二次钳制 ⇒ 导出**恒 100 行**；`export_to_excel` 的截断探测是"行数 ≥ 50000"，100 永远不够 ⇒ `X-Export-Truncated` **永不置位** | **真缺陷（静默数据缺失）**：SQL 单点共用，钳制下沉到各入口（页面 100 / 导出 `EXPORT_MAX_ROWS`） |
| 截断标记消费面 | 三条下载通道只有两条消费 `X-Export-Truncated`：`utils/request.download()` ✅ / `api/system/auditChange.ts` ✅ / **直连 `blobRequest` 的调用点 ❌**（AI 历史页、通用下载插件） | **真缺陷（承诺未接线）**：两处补消费 + 新增静态守卫钉住"直连通道必须读" |
| 同类先例 | `sys_alert_service.export_rules` 注释里记着同一族旧缺陷（"export 复用 list 分页逻辑，仅导出前 10 行"）——AI 历史是**最后一处未修的副本** | 本轮消灭最后一份；四维度检索见 §3 |

## 1 AI 问数历史导出恒为 100 行

### 1.1 回码

```text
export_admin_history(caller_tid, tenant_filter, max_rows)
  → size = max_rows.clamp(1, EXPORT_MAX_ROWS)      // 50000
  → list_admin_history(..., page=1, size)          // ← 复用"分页视图"
      → size = size.clamp(1, 100)                  // ← 二次钳制：50000 变 100
      → SELECT ... LIMIT 100 OFFSET 0
```

`export_to_excel_with_fields(..., false)` 的 `auto_truncated` 判据是
`rows.len() >= EXPORT_MAX_ROWS`（50000）。100 < 50000 ⇒ **不置位** `X-Export-Truncated`。
于是整条链路上没有任何一处能告诉用户"你只拿到了 100 行"：表格页显示 `total = N`，
导出文件恒 100 行，提示写"导出已开始"。

### 1.2 裁决与落地

- 抽出 `query_admin_history(caller_tid, tenant_filter, offset, size)` 作为**唯一 SQL 生成点**
  （租户谓词、排序、计数、行映射都留在原处），分页与导出各自在**入口**钳制：
  - `list_admin_history`：`size.clamp(1, 100)` + `offset = (page-1)*size`；
  - `export_admin_history`：`size.clamp(1, EXPORT_MAX_ROWS)` + `offset = 0`。
- 为什么"共用查询 + 入口钳制"而不是"给 `list_admin_history` 加一个 `max_size` 参数"：
  后者把两个语义塞进一个签名，下一个调用方还得再想一次该传什么；现在分页上限只出现在
  分页函数里，导出上限只出现在导出函数里，**读签名就能判断语义**。
- 判据落在**真实行数**上，且分两层：service 单测（150 行 ⇒ 页面 100 / 导出 150）与
  **HTTP 字节测试**（`integration_tests::ai_history_http`：真实路由 + 150 行夹具 ⇒ 响应 xlsx
  必须是 1 行表头 + 150 行数据，且未达上限时**不得**置截断标记）。只断言"导出不报错"或
  "行数 > 0"都抓不到这条缺陷（这正是它活了这么久的原因）；只判 service 返回值则漏掉
  "DTO 上限 → service → xlsx → 响应头"这条链的后半段。

## 2 截断标记的消费面（三条通道，两条已接、两条漏）

| 通道 | 是否消费 `X-Export-Truncated` | 现状 |
|---|---|---|
| `utils/request.download()`（POST 表单导出） | ✅ | 响应拦截器把标记挂到 Blob 的 `_truncated`，download 弹警告 |
| `api/system/auditChange.ts`（CSV 归档） | ✅ | 自取 Blob 后自己判 |
| `views/monitor/aiHistory`（直连 `blobRequest`） | ❌ | 只弹"导出已开始" |
| `plugins/download.runDownload`（通用下载通道） | ❌ | 静默保存 |

- 两处补齐后，AI 历史页在截断时**只给**"仅导出部分"警告（不同时说"导出已开始"——
  两句话互相矛盾）；未截断时保持原提示（对照组用例钉住，防"恒警告"式假修复）。
- 通用通道的判定放在 `saveAs` 之后：保存失败已由 `saveAs` 上报，不再叠一条无关提示。
- 新增 `src/utils/exportTruncation.guard.test.ts`：采集 `src/**` 里所有 `blobRequest(` 调用方
  （定义处除外），要求每个调用方都比较 `x-export-truncated`；**注释里提到头名不算**
  （判据跑在 `muteNonCode` 之后），并带体量下限 2 与活性断言（两个已知调用方仍在采集面内）。

## 3 同类横向检索（四维度，逐点判定）

### ① 同一判据的其它副本

- **"导出复用列表函数"**：全仓 `pub async fn export*` 逐个体检，只有 `ai/service.rs` 复用；
  其余 14 个列表导出（user / role / post / dict×2 / job×2 / logininfor / operlog / config /
  rateLimit / alert / flow / webhook）都直接调 `find_page_filtered(…, EXPORT_MAX_ROWS, …)`
  或仓库内部已 `.limit(EXPORT_MAX_ROWS)`（`sys_rate_limit` / `sys_config` 的
  `find_all_filtered` 内部即带 limit，非无界）。
- **"租户生效视图导出"**（`sys_config.export_configs`）：`find_effective_all` 在内存合并后
  无 SQL limit——但仓库文档明确"sys_config 为小表（运维元数据）"，且分页入口
  （`find_effective_page`）自带 `skip/take`。**判定：设计取舍，不改**（强行截断反而会让
  真实配置丢失）。
- **"行数上限常量"**：`EXPORT_MAX_ROWS` / `MAX_PAGE_SIZE` 的定义与全部使用点无第二份常量。

### ② 同一入口 / 同一业务键的分层口径

- `ai_chat_history` 的读入口：`list_my_history`（本人）/ `list_admin_history`（管理）/
  `export_admin_history`（导出）。三者租户谓词同源（`caller_tid == 0` 分支），本轮只把
  **上限**分层，未动谓词；导出后仍用同一 `history_item(r, true)` 映射（含 `tenantId`）。
- 跨租约束不变：租户管理员即便传 `tenantFilter=他租`，导出仍只回本租（用例断言 140 行全为本租）。

### ③ 同一渲染分支

- "导出成功"提示的两种形态：`utils/request.download`（警告+可选成功）与两处直连通道
  （只成功）。本轮统一为"截断 ⇒ 警告、否则成功"；`useExport` 的 `successKey` 路径
  仍只在 `download()` 返回 true 时提示，未被改动。

### ④ 共享工具的全部调用方

- `utils/blobRequest`：调用方 2 个（AI 历史页、`plugins/download`），**全部**补齐；
  新增守卫把"新增调用方必须消费"机械化。
- `plugins/download`：`name` / `resource` / `zip` 三个入口共用 `runDownload`，一处修复覆盖三处；
  这三条端点当前均不置截断头（文件/资源/代码包），修复属"结构上先接好线"。
- `export_to_excel*`：16 个调用点均为 `export_to_excel`（auto 截断）或带 `fields` 的显式形态，
  无第三份实现。

## 4 变异实证（判据活性）

| # | 变异 | 期望 | 实测 |
|---|---|---|---|
| A | `export_admin_history` 退回调用 `list_admin_history` | 导出 100 ≠ 150 | 红两处：service 单测 `left: 100 / right: 150`；HTTP 字节测试 `left: 101 / right: 151`（表头+数据） |
| B | AI 历史页去掉 `x-export-truncated` 分支 | 警告不出现 | 红：`expected "vi.fn()" to be called with ['common.exportTruncated']` |
| C | `plugins/download` 去掉截断判定 | 警告不出现 | 红：截断用例失败（其余 27 条仍绿） |
| D | 页面删掉头名比较（守卫用） | 守卫点名该文件 | 红：`callSitesMissingTruncation` 返回 `['src/views/monitor/aiHistory/index.vue']` |

四条各自精确转红，还原后全绿；对照组（未截断 ⇒ 不警告）在 B/C 的同一文件内。

## 5 测试

- 后端：`cargo test --lib ai::service::tests` **6 passed**（新增
  `export_admin_history_ignores_page_size_cap`：150 行夹具，页面 100 / 导出 150 /
  租户 7 只能导出本租 140 行 / 首行为最新一条）；`integration_tests::ai_history_http`
  **5 passed**（新增 `test_ai_history_export_http_ignores_page_cap`：真实 GET 导出端点，
  xlsx 解析后 151 行 = 表头 + 150 数据，且无截断头）。
- 前端：`vitest run src/plugins/download.test.ts src/views/monitor/aiHistory
  src/utils/exportTruncation.guard.test.ts` **37 passed**（download 28 / aiHistory 5 / guard 4）。
- 全量（在最终字节上整跑）：`cargo test -j 4 --workspace --lib` **2425 passed / 0 failed / 1 ignored**；
  `vitest run` **302 文件 / 2894 例**（b225 为 301 / 2886，本批 +1 文件 +8 例）。

## 6 兼容性与存量影响

- 导出行为**只增不减**：AI 历史导出从"恒 100 行"变为"最多 `EXPORT_MAX_ROWS` 行"，
  达到上限时前端明确提示"仅导出部分"。存量调用方（前端 axios / 外部脚本）契约不变
  （仍返回 xlsx，文件名与列不变）。
- 无数据库迁移、无配置项新增、无 API 形状变更。
- 分页视图行为不变（仍上限 100），排序与租户过滤不变。

## 7 门禁与提交

### 7.1 本轮验证面（增量轮）

改动面 = 1 处后端服务（`ai/service.rs`，仅内部查询拆分 + 1 条单测）+ 3 处前端文件
（AI 历史页、通用下载插件、新增守卫）+ 2 份用例。**未触共享工具/扫描刀口**，按十轮规则
本轮为增量轮：

- 后端全量 lib（在最终字节上整跑）：`cargo test -j 4 --workspace --lib` **2425 passed / 0 failed /
  1 ignored**（governance 24 / migration 15 独立二进制另计）。
- 前端全量：`vitest run` **302 文件 / 2894 例**，全绿。
- `cargo fmt --all -- --check` / `cargo clippy -j 4 --workspace --all-targets -- -D warnings` /
  `RUSTDOCFLAGS=-D warnings cargo doc --no-deps --document-private-items` 全 PASS
  （docgate 首轮红在私有 intra-doc 链接，改纯文本后复跑绿——与 b223 同一把尺）。
- `vue-tsc --noEmit` / `eslint`（改动文件）/ `prettier --check` 全 PASS。
- 文档门禁子集（doc/heading/mdtable/ncite/linkaudit/docdelta/dupdoc/docnum/eol）：
  **PASS 17 / FAIL 0 / UNRUN 0**（10s）。
- `doc_baseline_check.py`：基线三处（AGENTS 两行 / TESTING 两行 / JSON）与工具读数一致。

### 7.2 基线刷新

`libtest` **2425/1**、`vitest` **302 文件 2894 例**写入 `AGENTS.md` / `TESTING.md` /
`current-baselines.json`（同一事实三处），`doc_baseline_check` PASS。

### 7.3 悬挂提交与行尾

- 本批前端提交触发 husky/lint-staged 备份 `2e1a565`（`WIP on main: d544200`）。
  **内容回查（树哈希尺）**：`git diff --stat 2e1a565 HEAD` **空输出** ⇒ 备份整树 = 已提交的
  `43b418a` 整树，钩子未改任何字节；按 b86 §12 / b91 通道 `commit-tree` 生成 `4865742` 挂
  `refs/archive/lint-staged-backups`，逐枚证据写进 baseline `dispositions` 后
  `--update-baseline` 登记。复跑：**无新增不可达提交**（合计 17 枚全在基线、归档引用覆盖
  150 枚逐枚核对）。
- `eol_discipline.py`：三仓工作树/索引行尾与 `.gitattributes` 声明一致。

### 7.4 提交

- 终态：**stepby-axum `87176f4`**（`34498fe` 服务修复 + `87176f4` HTTP 字节测试）·
  **stepby-vue `43b418a`** · **根仓 `5910651`**（本台账 + CHANGELOG + 基线 + 子模块 gitlink）。
  三仓 tracked 干净、gitlink 逐字符一致、无 stash。
- **stepby-axum**：`src/ai/service.rs`（查询拆分 + 导出上限 + 1 条单测）。
- **stepby-vue**：`src/views/monitor/aiHistory/index.vue`、`src/plugins/download.ts`、
  `src/utils/exportTruncation.guard.test.ts`（新）+ 两份既有用例。
- **根仓**：本台账 + `CHANGELOG.md` + `AGENTS.md` / `TESTING.md` / `current-baselines.json` +
  子模块 gitlink。
