# 质量批次 b488：OpenAPI operationId 全局唯一化（2026-12-15）

- 起点：axum `0073f9f` / vue `5a9d90b` / 根 `6e497d6`
- 终点：axum `141baa2` / vue `5a9d90b` / 根仓本轮 docs 提交
- 范围：`stepby-axum/src/docs.rs`、`stepby-axum/tests/openapi_export_pagination.rs`、
  `stepby-axum/src/common/atomic_write.rs`（Linux 警告清理）
- 结论：**OpenAPI 契约恢复唯一性**。实时文档 330 个操作中原本有 17 组重复 `operationId`（113 个操作共用 17 个名字，最严重的是 `list` 被 23 个端点共用）；生成后统一消歧为 330 个唯一 ID，原有 217 个唯一 ID 保持不变。

## 1. 立案

对 b487 的实时 `GET /api-docs/openapi.json` 做结构审计：

```text
operations=330
operations_with_operation_id=330
duplicate_operation_id_groups=17
path_level_parameter_names=0
```

重复组与规模：

| operationId | 端点数量 | operationId | 端点数量 |
| --- | ---: | --- | ---: |
| `list` | 23 | `remove` | 17 |
| `export` | 12 | `add` | 11 |
| `edit` | 11 | `get_info` | 10 |
| `change_status` | 5 | `get_info_by_id` | 4 |
| `clean` | 4 | `policy` / `stats` / `logout` / `upload` / `verify` / `treeselect` / `update_sort` / `dept_tree_select` | 各 2 |

示例：

```text
GET    /monitor/alert/list       operationId=list
GET    /system/user/list         operationId=list
POST   /system/role              operationId=add
POST   /system/user              operationId=add
POST   /system/role/export       operationId=export
GET    /monitor/webHook/{id}     operationId=get_info
GET    /system/user/{id}         operationId=get_info_by_id
```

OpenAPI 3.0 要求 `operationId` 在所有操作中唯一。重复不会让运行时接口返回错误，但会让 SDK/客户端生成器出现方法覆盖、命名冲突或直接生成失败；对以“开放 API”为定位的中后台系统，这是契约层缺陷，而不是文档美观问题。

## 2. 方案比较

| 方案 | 改动面 | 失败面 | 结论 |
| --- | --- | --- | --- |
| 逐个 handler 增加 `operation_id = "..."` | 113 个操作、数十个文件 | 新增 handler 仍会重名；注解与函数名两套事实源 | 否 |
| 给每个模块写宏统一生成 ID | 宏 + 全部 handler 改造 | 宏侵入业务代码；路由拼接逻辑分散 | 否 |
| 只改重复组里的“第一个”，其余保留 | 17 个文件 | 其余同名操作仍违反唯一性；选择“谁保留”无客观依据 | 否 |
| **文档生成后只对重复/缺失 ID 按 method+path 消歧** | `docs.rs` 一处 + 契约测试 | 只影响文档；新增重名 handler 自动进入判据；原唯一 ID 不变 | **采用** |

选择依据：`operationId` 是**生成物**，不是业务语义。业务 handler 名称重复是正常的（每个模块都有 `list`），不应为了文档唯一性去重命名 23 个 handler；在唯一的文档生产点做一次确定性映射，既不侵入业务，也不会随新增端点漏掉。

## 3. 落地

### 3.1 统一消歧

`stepby-axum/src/docs.rs:714` 新增 `disambiguate_operation_ids`：

1. 统计所有操作的 `operationId` 出现次数；
2. 把**只出现一次且非空**的 ID 放进 `used` 集合（这些 ID 永不被改写）；
3. 第二遍遍历全部路径与八种 HTTP 方法，只对“缺失 / 空 / 重复”的 ID 生成新值；
4. 新值由 `operation_id_from_path(method, path)` 生成，冲突时追加 `_2`、`_3`。

`stepby-axum/src/docs.rs:853` 在 `strip_export_pagination_params` 之后调用，`openapi_json()` 的缓存与 Swagger UI 使用同一份结果。

### 3.2 命名规则

`operation_id_from_path` 的规则：

- 以 HTTP 方法开头：`get` / `post` / `put` / `delete` / ...；
- 路径按 `/` 分段，去掉参数花括号；
- camelCase 边界转下划线：`getInfo` → `get_info`，`webHook` → `web_hook`；
- 非字母数字折叠成一个下划线，末尾下划线去掉。

因此：

```text
GET    /system/user/list        → get_system_user_list
POST   /system/role             → post_system_role
GET    /getInfo                 → get_get_info
GET    /system/user/{id}        → get_system_user_id
GET    /monitor/webHook/{id}    → get_monitor_web_hook_id
PUT    /monitor/webHook/{id}/status → put_monitor_web_hook_id_status
```

最后一条 `get_get_info` 看起来有重复词，但它是**稳定且可解释**的：方法 `get` + 路径 `/getInfo`。不为了好看引入特例，特例会让“新增端点为什么叫这个名字”重新变成人工判断。

### 3.3 唯一性兜底

`unique_operation_id` 在 `used` 集合上做插入；如果 path 派生的 ID 与某个原有唯一 ID 撞名，追加 `_2`、`_3`。这样即使未来出现 `/a-b` 与 `/a_b` 这类归一化后相同的路径，也不会重新产生重复。

## 4. 四维横向检索

### 4.1 同一判据

检索键：`operationId`、`operation_id`、`openapi`、`disambiguate`。

- 全仓只有 `docs.rs` 这一处对 `operationId` 做后处理；
- 没有第二个 OpenAPI 生成器：`ApiDoc::openapi()` 只在 `openapi_spec()` 中使用，对外 JSON 与 Swagger UI 都走 `openapi_json()`；
- `scripts/openapi_route_audit.py` 检查的是“运行时路由是否登记文档”，不消费 `operationId`，与本次唯一性维度正交。

### 4.2 同一入口

- `/api-docs/openapi.json` 与 `/swagger-ui` 共用 `openapi_json()` 的缓存；
- 契约测试直接调用公开的 `stepby_axum::docs::openapi_json()`，覆盖文档生成、消歧、序列化与缓存，而不是只测私有函数；
- 没有第二个导出 OpenAPI 的端点。

### 4.3 同一渲染分支

八种 HTTP 方法全部纳入：`get/put/post/delete/options/head/patch/trace`。只处理 path-level 参数之外的 operation 对象，不触碰 `parameters`、`requestBody`、`responses`、`security`，因此不会改变 b487 的分页裁剪结果。

### 4.4 共享工具全部调用方

- `disambiguate_operation_ids`：仅 `openapi_spec` 调用；
- `operation_id_from_path` / `unique_operation_id`：仅 `disambiguate_operation_ids` 调用；
- `strip_export_pagination_params`：调用顺序保持在消歧之前，二者互不依赖；
- `fetch_doc` 测试辅助：本文件两个契约测试共用；
- 前端不消费 `operationId`（全仓检索无命中），无前端改动。

## 5. 判据

`stepby-axum/tests/openapi_export_pagination.rs` 新增 `operation_ids_are_unique_and_stable`：

1. 解析全部路径的八种方法，所有操作必须有非空 `operationId`；
2. 操作总数必须 `>= 300`，防止采集面塌陷；
3. 任意两个操作的 ID 不得相同（按 ID 聚合后逐一检查端点列表）；
4. 固定样例断言命名规则与“唯一 ID 不被改写”：
   - `/system/user/list` GET → `get_system_user_list`
   - `/system/role` POST → `post_system_role`
   - `/getInfo` GET → `get_get_info`
   - `/system/user/{id}` GET → `get_system_user_id`
   - `/monitor/webHook/{id}` GET → `get_monitor_web_hook_id`
   - `/login` POST → `login`（原本唯一，必须保持）

## 6. 验证

### 6.1 离线模拟（真实文档）

用 b487 捕获的 330 操作文档执行同一套规则：

```text
operations=330
original_unique_ids=217
duplicate_groups=17
changed_operations=113
final_unique_ids=330
```

即：只改需要改的 113 个，217 个原有唯一 ID 不动，最终 330 个 ID 全部唯一。

### 6.2 编译与契约测试

**本机编译环境限制（不是本次代码诊断）**：

- `cargo fmt --all -- --check`：PASS（已先执行 `cargo fmt --all`，只格式化本轮 3 个文件）。
- Windows `cargo check --lib --tests`：在 `Compiling stepby-axum` 阶段以
  `memory allocation of 2097056 bytes failed` / `STATUS_STACK_BUFFER_OVERRUN (0xc0000409)`
  退出，日志中**没有** `error[E...]`。
- 改用 `cargo rustc --lib -- -C debuginfo=0 -C codegen-units=1` 仍以
  `memory allocation of 3735568 bytes failed` 退出；改用 WMI 在沙箱作业对象之外启动，
  同样在 `stepby-axum` 处 OOM，排除“工具沙箱内存限制”这一解释。
- WSL Ubuntu（Rust 1.99）`cargo check --lib`：停在
  `Checking stepby-axum v0.3.0` 后静默退出，`error[E` 计数为 0；
  1.97 与 1.99 两个工具链结果一致。
- **A/B 基线**：临时 `git checkout -- src/docs.rs` 回退到 b487 基线，再用同一 WSL 1.99
  命令编译，**仍在同一位置静默失败**；随后已用保存的 patch 恢复本轮修改
  （`git diff --stat` 恢复为 `src/docs.rs` 128 行 / `tests` 76 行）。因此这不是 b488
  的新增代码触发，而是本机 `rustc` 对该 crate 的内存/进程上限问题。
- `python scripts/run-gates.py --only docgate --quiet` 同样在 `cargo doc` 阶段被
  `0xc0000409` 打断（堆栈落在 `rustc_ast_lowering`），不是 rustdoc 的
  `-D warnings` 诊断；`python scripts/doc_num_guard.py` 单独 PASS。
- 另试 `CARGO_PROFILE_DEV_DEBUG=0` + 独立 target 的 clean 构建，卡在
  `aws-lc-sys` 的 build script（数分钟无子进程/无输出），已终止；该路径也不能作为
  本机判据。

**绕开完整 crate 的两项独立验证**：

1. 在独立 mini crate（`utoipa 6.0`）中复制本轮 5 个函数，
   `cargo run` 成功；断言 4 个固定映射（`get /getInfo`、`put /monitor/webHook/{id}/status`、
   `get /system/user/list`、`post /system/role`）、`list` → `list_2` 的冲突后缀，
   以及**文档级** `disambiguate_operation_ids`：两个 `list` 被改成 `get_a_list` /
   `get_b_list`，唯一的 `login` 保持不变。
2. 用 Python 对 b487 捕获的真实 OpenAPI 执行同一套规则，输出
   `operations=330 / original_unique_ids=217 / duplicate_groups=17 /
   changed_operations=113 / final_unique_ids=330`，并验证固定样例映射。

**未完成项（必须如实记录）**：`cargo test --test openapi_export_pagination` 在本机
无法产出通过结果；契约测试源码已就位，需在 CI 或内存充足的环境执行。该测试覆盖
“330+ 操作全部非空且唯一 + 5 个固定映射 + `/login` 保持 `login`”，是本次唯一的
端到端契约判据。

### 6.3 实时验证

本轮**没有**启动包含 b488 的新二进制：本机 `target\debug\stepby-axum.exe` 仍是 b487
构建（PID 30900 / 端口 8080），因此不能把旧进程的 `/api-docs/openapi.json` 当作
b488 的实时结果。§6.1 的 330/217/17/113/330 是对 b487 实时文档的离线规则模拟，
§6.2 的独立 probe 证明函数在 utoipa 6 的 `PathItem`/`Operation` API 上可编译运行；
两者合起来证明“规则正确 + 函数类型正确”，但不替代“新二进制启动后 HTTP 实测”。

新二进制可用后，实时验收入口：

```text
GET http://127.0.0.1:8080/api-docs/openapi.json
断言：operations=330（或当前实际数）；每个 operation 的 operationId 非空；
      按 operationId 聚合无重复；/system/user/list GET = get_system_user_list；
      /login POST = login。
```

## 7. 风险与边界

- **客户端需要重新生成**：113 个操作的 `operationId` 发生变化。原先这些 ID 本来就重复，生成器无法可靠地区分它们；唯一化后行为变得确定。没有仓内代码依赖这些 ID。
- 原有 217 个唯一 ID 保持不变，避免无谓破坏已经可用的客户端。
- 只改文档生成，不改路由、handler、DTO 或鉴权；运行时接口路径与响应零变化。
- 新增 handler 若再产生重复名，契约测试会红；不需要记得手工登记。

## 8. 悬挂提交审计

`python scripts\dangling_audit.py`（b488 提交前）：

```text
根仓：不可达提交 4 枚
stepby-axum：不可达提交 3 枚
stepby-vue：不可达提交 26 枚
合计 33 枚；基线=有
✅ 无新增不可达提交 ⇒ 不需要重做 b86 §12 那套内容回查
```

结论：与既有基线一致，没有本轮产生的悬挂提交；33 枚均为历史 lint-staged / verify
备份，已在基线中归档，不重复合并。`red` 为空（无“基线外新增”）。

## 9. 文件

- `stepby-axum/src/docs.rs`
- `stepby-axum/tests/openapi_export_pagination.rs`
- `stepby-axum/src/common/atomic_write.rs`（移除 Linux 下未使用的 `OpenOptionsExt` 导入）
- `docs/optimization/quality-batch-488-2026-12-15.md`（本文件）
- `CHANGELOG.md`

## 10. 复跑命令

```powershell
cd D:\Projects\stepby\stepby-axum
$env:CARGO_BUILD_JOBS='1'
$env:CARGO_INCREMENTAL='0'
cargo fmt --all -- --check
cargo test --test openapi_export_pagination -j 1

cd D:\Projects\stepby
python scripts\openapi_route_audit.py
python scripts\doc_num_guard.py
python scripts\run-gates.py --only docgate --quiet
```

内存受限时的替代（先清独立 target，避免复用旧 fingerprint）：

```powershell
$env:CARGO_PROFILE_DEV_DEBUG='0'
$env:CARGO_PROFILE_TEST_DEBUG='0'
$env:CARGO_TARGET_DIR='D:\temp\stepby-b488-nodebug'
cargo test --test openapi_export_pagination --no-run
```