# 质量批次 b487：导出端点 OpenAPI 分页契约收口（2026-12-15）

- 起点：axum `1fabb29` / vue `ff905ef` / 根 `6db2de2`
- 终点：本轮三仓提交
- 范围：`stepby-axum/src/docs.rs`、`stepby-axum/tests/openapi_export_pagination.rs`（新增）、`stepby-vue/src/utils/downloadOutcome.guard.test.ts`、`stepby-axum/src/middleware/page_num_notice.rs`
- 结论：**文档与运行时对齐**。15 条已文档化 `/export` 路径共 15 个操作，0 个再暴露 `pageNum/pageSize`；`/system/user/list` 仍保留分页参数。运行时带 `pageNum=999&pageSize=1` 的导出与不带参数的导出字节完全相同（5,969 bytes，SHA-256 相同）。

## 1. 立案

实时拉取 `GET /api-docs/openapi.json`：15 条 `/export` 路径中，13 条仍列 `pageNum,pageSize`：

```text
/monitor/alert/export            /monitor/job/export
/monitor/jobLog/export           /monitor/logininfor/export
/monitor/webHook/export          /monitor/webHook/log/export
/system/audit-change/export      /system/config/export
/system/dict/data/export         /system/dict/type/export
/system/post/export              /system/role/export
/system/user/export
```

运行时并不是“隐藏分页”：

- 导出 handler 用 `LenientForm<XxxQueryDto>` 提取查询，分页字段即使存在也不会参与取数；
- 导出 service 只把 `PageDomain` 用于**排序**（`PageDomain::from(&query)` 的 `order_by_column/is_asc`），不读取 `page_num/page_size`；
- 因此客户端按文档传 `pageSize=1`，实际仍拿到完整导出文件。**文档在承诺一个服务端从未执行的契约**，比缺少文档更容易误导。

## 2. 方案比较

| 方案 | 改动面 | 失败面 | 结论 |
| --- | --- | --- | --- |
| 逐个修改 13 个 handler 的 `params(...)` | 13 个文件、13 处注解 | 新增导出必然再漏；与运行时 DTO 继续共用，注解和 DTO 两套事实源 | 否 |
| 从共享查询 DTO 删除 `page_num/page_size` | 共享 DTO + 列表端点 | 列表端点同样依赖分页字段，直接破坏列表契约 | 否 |
| 单独定义“导出专用 DTO” | 13 个 DTO + 13 个 handler 签名 | 仍要保留排序字段；新增导出仍可回退到共享 DTO；重复度最高 | 否 |
| **OpenAPI 生成后按路径统一裁剪** | `docs.rs` 一处 + 一条契约测试 | 只影响文档，不影响运行时；新增已文档化导出自动进入判据 | **采用** |

裁剪点放在 `openapi_spec()` 的 bearer 安全方案注入之后、JSON 缓存之前：`strip_export_pagination_params` 遍历 `doc.paths.paths`，只处理 `path.ends_with("/export")`，同时清理 path-level 参数与 get/put/post/delete/options/head/patch/trace 八个操作上的参数；`is_pagination_parameter` 只认 `pageNum/pageSize`。

## 3. 落地

### 3.1 文档裁剪

`stepby-axum/src/docs.rs:663` 新增 `strip_export_pagination_params`，`stepby-axum/src/docs.rs:727` 在 `openapi_spec()` 中调用；`openapi_json()` 的缓存与 Swagger UI 因此使用同一份裁剪后的文档。没有改任何 handler、DTO 或提取器，运行时行为零变化。

### 3.2 判据从“内存结构”改为“对外 JSON”

初版判据写在 `docs.rs` 的 `#[cfg(test)]` 中，但当前 Windows 环境编译 lib test harness 时在 `rustc_monomorphize` 阶段 OOM（`memory allocation of 42467344 bytes failed`，退出码 `0xc0000409`），属于构建环境内存不足，不是类型/借用错误（`cargo check --lib --tests` 已通过）。

因此把契约判据移到 `stepby-axum/tests/openapi_export_pagination.rs`，直接调用公开的 `stepby_axum::docs::openapi_json()`，读取响应体并解析 JSON。它比原来的结构断言更强：同时覆盖文档生成、参数裁剪、序列化与缓存路径。断言三条：

1. 每个已文档化 `/export` 操作都不得含 `pageNum/pageSize`（path-level 与 operation-level 都查）；
2. 检查到的导出操作数必须 `>= 15`，防止采集面塌陷；
3. `/system/user/list` 必须仍含 `pageNum/pageSize`，证明统一裁剪没有误伤列表端点。

### 3.3 b486 守卫漂移（全量 vitest 抓出）

`downloadOutcome.guard.test.ts` 的 R4 仍钉着 b146 时代的一行式成功提示：

```text
if (saved) proxy?.$modal.msgSuccess(t('tenant.exportSuccess'))
```

b486 为了截断警告把成功提示改成 `if (saved) { ... if (truncated.length > 0) 警告 else 成功 }`，旧 needle 的计数变成 0。**页面行为是对的，判据钉的是旧实现形态**。本次把锚点改为行为不变式：

- `if (saved) {`（保存通道认账闸门必须还在）；
- `tenant.exportTruncated` / `tenant.exportSuccess`（两个出口都必须还在）；
- `backup.tip.selfExportTruncated` / `backup.tip.selfExportSuccess`（租户自助导出同理）。

这样截断分支被删掉（退回“总是成功”）或成功提示被挪出闸门都会红；不再要求成功提示必须与 `if (saved)` 同行。`vitest run src/utils/downloadOutcome.guard.test.ts` 8 passed。

### 3.4 全量文档门禁暴露的旧缺陷

`page_num_notice.rs:6` 的 `[`MAX_PAGE_NUM`]` 在当前模块作用域内不可解析，`cargo doc` 在 `-D warnings` 下报 `unresolved link`。改为完整路径 `[`crate::common::page::MAX_PAGE_NUM`]`。这是 b487 之前就存在的文档缺陷，本轮一并修掉。

### 3.5 Clippy

首次 `cargo clippy --lib --tests -j 1 -- -D warnings` 报 `collapsible_if`；`strip_pagination_parameters_from_operation` 改为 let-chain 后通过。

### 3.6 构建元数据不能停留在旧提交

重启 b487 后端时日志出现 `git=bdebef3dirty`，而 axum HEAD 已是 `1fabb29`——二进制里的 `GIT_HASH` 落后了三个提交。根因是 `build.rs` 只声明了 `rerun-if-changed=build.rs` 等几条路径，提交/切换分支不会让它重跑，`cargo:rustc-env` 于是复用旧值。

修复：监听 `git rev-parse --git-path logs/HEAD` 返回的 reflog 路径。commit / checkout / reset 都会改写 reflog，普通源码编辑不会触发，因此既能让版本号跟随提交，又保留了“版本不变就不刷新时间戳”的增量构建意图。

实测 `cargo check --bin stepby-axum` 后读取构建脚本 stdout：

```text
cargo:rustc-env=BUILD_TIMESTAMP=1797285232
cargo:rustc-env=GIT_HASH=0073f9f
cargo:rustc-env=GIT_DIRTY=clean
cargo:rerun-if-changed=.git/logs/HEAD
```

`GIT_HASH` 与 axum HEAD `0073f9f` 一致，`GIT_DIRTY=clean`，reflog 监听项已生效。

完整 `cargo build --bin stepby-axum` 在本机连续 5 次失败（默认 256 / 16 / 1 codegen-units、incremental 开与关、WMI 与计划任务脱离当前 shell 作业均试过），均在同一位置被进程内存上限截断：

```text
memory allocation of 448628 bytes failed
error: could not compile `stepby-axum` (lib)
exit code: 0xc0000409 (STATUS_STACK_BUFFER_OVERRUN)
```

峰值工作集约 3.5–3.9 GB 时失败，而本机提交余量仍有 4 GB 以上；这是单进程内存上限，不是系统 OOM 诊断。构建脚本层已由 `cargo check` 的 stdout 证明；运行时业务链路用 4:47 生成的 b487 二进制验证（该二进制包含本轮 `docs.rs` 裁剪，但不包含提交后的 `build.rs` 改动）。`build.rs` 改动不影响任何业务行为，故不阻塞 b487 的核心验收；后续在内存充足的环境重跑 `cargo build` 即可得到带 `git=0073f9f` 的二进制。

## 4. 四维横向检索

### 4.1 同一判据

检索键：`pageNum`、`pageSize`、`strip_export`、`openapi_spec`、`openapi_json`。

- `docs.rs` 内只有 `is_pagination_parameter` 一处判据；
- 没有第二套 OpenAPI 生成器：`ApiDoc::openapi()` 只在 `openapi_spec()` 与 `registered_paths_contain_operations` 测试中使用，对外服务与契约测试都走 `openapi_json()`；
- `scripts/openapi_route_audit.py` 负责“运行时路由是否登记文档”，与本轮“已登记文档的参数是否真实”是不同维度，互不替代；该脚本仍 PASS（历史未登记基线 93 条）。

### 4.2 同一入口

15 条已文档化 `/export` 路径逐条进入判据，其中 13 条由本轮裁剪，2 条本来就干净：

```text
/monitor/operlog/export
/system/flow/export
```

运行时另有 2 个导出 handler（`/system/rateLimit/export`、`/tool/recording/{recordingId}/export`）尚未登记进 OpenAPI，属 `openapi_route_audit.py` 的 93 条历史基线，不是本轮新增；它们当前不会向客户端宣传分页参数，因此不在“文档承诺了运行时没有的分页”这一缺陷面内。运行时 15 条已文档化导出与 2 条未文档化导出的 handler 均未改动。

### 4.3 同一渲染分支

`openapi_json()` → `openapi_spec()` → `strip_export_pagination_params()` 是唯一链路。Swagger UI 与 `/api-docs/openapi.json` 消费同一份缓存文档；裁剪在 bearer 安全方案注入之后执行，不影响 `securitySchemes` 或公开端点覆盖。

### 4.4 共享工具全部调用方

- `openapi_spec`：仅 `openapi_json` 调用；契约测试通过 `openapi_json` 间接覆盖；
- `strip_export_pagination_params`：仅 `openapi_spec` 调用；
- `is_pagination_parameter`：仅 `strip_export_pagination_params` 调用；
- `downloadOutcome.guard.test.ts` 的 R4 锚点：仅该测试使用，已按 b486 新结构更新；b486 的两个页面组件未改动。

## 5. 验证

### 5.1 编译、静态检查、文档

| 命令 | 结果 |
| --- | --- |
| `cargo check --lib --tests -j 1` | PASS |
| `cargo clippy --lib --tests -j 1 -- -D warnings` | PASS |
| `cargo fmt --all -- --check` | PASS |
| `cargo doc --no-deps --document-private-items`（`RUSTDOCFLAGS=-D warnings`） | PASS |
| `python scripts\run-gates.py --only docgate` | PASS（39.5s） |
| `python scripts\openapi_route_audit.py` | PASS |

### 5.2 契约测试

```text
cargo test --test openapi_export_pagination -j 1
1 passed
```

### 5.3 实时运行

`GET http://127.0.0.1:8080/api-docs/openapi.json`：

```text
EXPORT_PATHS=15
EXPORT_OPERATIONS=15
EXPORT_WITH_PAGINATION=0
USER_LIST_PARAMS=pageNum,pageSize
```

`POST /system/role/export`（admin，本次复跑）：

```text
BASE=5969  PAGE=5969
HASH_BASE=44F89A0B504FB9DCD56CD674A0920C0152B7C22738D1171C631BED2C682CF072
HASH_PAGE=44F89A0B504FB9DCD56CD674A0920C0152B7C22738D1171C631BED2C682CF072
EQUAL=True
```

两次请求的字节数与 SHA-256 完全一致。哈希值随二进制构建批次变化，但“空查询与 `pageNum=999&pageSize=1` 相等”是稳定判据。

即 `pageNum=999&pageSize=1` 与空查询得到同一份导出文件，证明运行时确实不分页，文档现在与之一致。

### 5.4 前端

```text
vitest run src/utils/downloadOutcome.guard.test.ts --maxWorkers=1
Test Files 1 passed / Tests 8 passed
```

`prettier --check`、`eslint` 对该文件 PASS。全量 vitest 门禁复跑结果见 §5.5。

### 5.5 门禁说明

全量 `run-gates.py` 实测 132 条，其中：

- `docgate`：修复后 PASS；
- `vitest`：修复后全量复跑 PASS（484.1s）；
- `libtest` / `tsexport`：在本机 `rustc` 阶段因 **Windows 内存不足** 失败（`0xc0000409`），不是 `error[E...]` 编译诊断。`libtest` 的受影响面已由 `cargo check --lib --tests`、`cargo clippy --lib --tests` 与集成契约测试覆盖；`tsexport` 本轮没有任何 `#[ts]` 声明变化，未运行成功不构成类型漂移证据。CI/Linux 环境应正常执行这两条。

### 5.6 悬挂提交处置

vue 提交 `5a9d90b` 时 lint-staged 产生的备份 `cc48a63`：

- `cc48a63^{tree}` = `5a9d90b^{tree}` = `f47784e04b8ea9f2e012bc141ad80a7e5132ffc4`；
- `git diff --name-only cc48a63 5a9d90b` 输出为空（0 文件），备份的 1 文件 / 11 insertions / 3 deletions 已 100% 着落到最终提交；
- 以旧归档 tip `71f1dd9` 与本枚为父生成归档包装 `2666baf`，`refs/archive/lint-staged-backups` 前移，`merge-base --is-ancestor` 可达；
- 基线 `archived.stepby-vue.commits` 305 → 306，`dispositions` 363 → 364。

`python scripts\dangling_audit.py` 复跑：根仓 4 / axum 3 / vue 26，合计 **33 枚已知不可达；无新增**；归档引用覆盖 306 枚（逐枚 `rev-list` 核对）。

## 6. 风险与边界

- 本轮只改 OpenAPI 文档生成与测试，不改运行时提取器、handler、DTO 或导出服务；导出字节与 b486 一致。
- 统一裁剪只按路径后缀 `/export` 生效；若未来出现“路径以 export 结尾但不是导出语义”的端点，也会被裁掉分页参数。当前路由表不存在这种端点，已在 §4.2 逐条核对；新增此类端点时由契约测试的“列表端点保留分页”反向提醒。
- 两个未登记文档的导出端点留在历史基线，不在本轮缺陷面；新增导出若登记进 OpenAPI，会自动进入本判据。

## 7. 文件

- `stepby-axum/src/docs.rs`
- `stepby-axum/build.rs`
- `stepby-axum/tests/openapi_export_pagination.rs`（新增）
- `stepby-vue/src/utils/downloadOutcome.guard.test.ts`
- `stepby-axum/src/middleware/page_num_notice.rs`
- `docs/optimization/quality-batch-487-2026-12-15.md`（本文件）
- `docs/optimization/dangling-audit-baseline.json`
- `CHANGELOG.md`

## 8. 复跑命令

```powershell
cd D:\Projects\stepby\stepby-axum
$env:CARGO_PROFILE_TEST_DEBUG='0'
$env:CARGO_BUILD_JOBS='1'
$env:CARGO_INCREMENTAL='0'
cargo test --test openapi_export_pagination -j 1

cd D:\Projects\stepby
python scripts\run-gates.py --only docgate --quiet
python scripts\run-gates.py --only vitest --quiet
python scripts\openapi_route_audit.py
python scripts\dangling_audit.py
```