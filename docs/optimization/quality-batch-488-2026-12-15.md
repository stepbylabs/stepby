# 质量批次 b488：OpenAPI operationId 全局唯一化（2026-12-15）

- 起点：axum `0073f9f` / vue `5a9d90b` / 根 `6e497d6`
- 终点：axum `12c8493`（`141baa2` 的补充提交，把消歧逻辑抽成可测试 crate）/ vue `5a9d90b` / 根仓本轮 docs 提交
- 范围：`stepby-axum/openapi-ids/`（新 crate）、`stepby-axum/src/docs.rs`、
  `stepby-axum/tests/openapi_export_pagination.rs`、`stepby-axum/Cargo.toml`、
  `stepby-axum/src/common/atomic_write.rs`（Linux 警告清理）
- 结论：**OpenAPI 契约恢复唯一性**。实时文档 330 个操作中原本有 17 组重复 `operationId`（113 个操作共用 17 个名字，最严重的是 `list` 被 23 个端点共用）；生成后统一消歧为 330 个唯一 ID，原有 217 个唯一 ID 保持不变。消歧逻辑抽为可独立测试的 `openapi-ids` crate，4 个判据（含真实 330 条清单）本机实测通过。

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

`stepby-axum/openapi-ids/src/lib.rs` 新增 `disambiguate_operation_ids`：

1. 统计所有操作的 `operationId` 出现次数；
2. 把**只出现一次且非空**的 ID 放进 `used` 集合（这些 ID 永不被改写）；
3. 第二遍遍历全部路径与八种 HTTP 方法，只对“缺失 / 空 / 重复”的 ID 生成新值；
4. 新值由 `operation_id_from_path(method, path)` 生成，冲突时追加 `_2`、`_3`。

`stepby-axum/src/docs.rs:732` 在 `strip_export_pagination_params` 之后调用，`openapi_json()` 的缓存与 Swagger UI 使用同一份结果。

### 3.1.1 为什么抽成独立 crate

第一版把 5 个函数直接写在 `docs.rs`（提交 `141baa2`）。随后发现一个工程问题：**这段逻辑没有任何能真实执行的判据**——主 crate 体量过大，本机 `cargo test` 无法完成构建，测试写了也跑不了，等于“写完没跑过”。

于是把纯逻辑抽到 `stepby-axum/openapi-ids`：

- 只依赖 `utoipa` 的数据模型（与主 crate 同版本同 feature），不碰 axum / 数据库；
- 自带 4 个测试，其中 `real_inventory_becomes_globally_unique_without_touching_unique_ids` 直接吃 b487 真实文档的 330 条 `(method, path, operationId)` 清单（`fixtures/operation_ids_b487.json`），断言 330 个结果全唯一、217 个原唯一 ID 零改写、改写面恰为 113、固定样例映射正确；
- 主 crate 只保留一行调用，规则只有一份实现。

这不是“为了测试而拆”：`operationId` 消歧本来就是独立于业务与 axum 的纯变换，拆开后新端点、新模块都不会各自长出一套命名规则。代价是 workspace 多一个成员（与既有 `governance` / `migration` 同一形态）。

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

- 全仓只有 `openapi-ids` 这一处对 `operationId` 做后处理，`docs.rs` 只保留调用；
- 没有第二个 OpenAPI 生成器：`ApiDoc::openapi()` 只在 `openapi_spec()` 中使用，对外 JSON 与 Swagger UI 都走 `openapi_json()`；
- `scripts/openapi_route_audit.py` 检查的是“运行时路由是否登记文档”，不消费 `operationId`，与本次唯一性维度正交。

### 4.2 同一入口

- `/api-docs/openapi.json` 与 `/swagger-ui` 共用 `openapi_json()` 的缓存；
- 契约测试直接调用公开的 `stepby_axum::docs::openapi_json()`，覆盖文档生成、消歧、序列化与缓存，而不是只测私有函数；
- 没有第二个导出 OpenAPI 的端点。

### 4.3 同一渲染分支

八种 HTTP 方法全部纳入：`get/put/post/delete/options/head/patch/trace`。只处理 path-level 参数之外的 operation 对象，不触碰 `parameters`、`requestBody`、`responses`、`security`，因此不会改变 b487 的分页裁剪结果。

### 4.4 共享工具全部调用方

- `disambiguate_operation_ids`：仅 `docs.rs::openapi_spec` 调用（唯一文档生产点）；
- `operation_id_from_path` / `unique_operation_id`：仅 `disambiguate_operation_ids` 调用；
- `strip_export_pagination_params`：调用顺序保持在消歧之前，二者互不依赖；
- `fetch_doc` 测试辅助：本文件两个契约测试共用；
- 前端不消费 `operationId`（全仓检索无命中），无前端改动。

## 5. 判据

分两层：**能独立执行的算法判据**（`openapi-ids` crate）+ **端到端契约判据**（主 crate 集成测试，CI 执行）。

### 5.1 `openapi-ids` 单元判据（本机可执行）

`cargo test -p openapi-ids` 共 4 个测试：

| 测试 | 断言 |
| --- | --- |
| `derives_readable_ids_from_method_and_path` | 5 个固定映射 + 连续非法字符折叠 |
| `duplicate_candidates_get_numeric_suffixes` | 撞名追加 `_2` / `_3` |
| `document_level_disambiguation_keeps_unique_ids_and_fills_missing` | 两个 `list` 分别变 `get_a_list` / `get_b_list`；`login` 不动；缺失 ID 被补齐 |
| `real_inventory_becomes_globally_unique_without_touching_unique_ids` | 真实 330 条清单：全唯一、217 个原唯一 ID 零改写、改写面=113、5 个固定样例正确、`/login` 保持 `login` |

最后一条是核心：它不测“函数返回值长什么样”，而是把 b487 真机的 `(method, path, operationId)` 全量清单喂进生产函数，对**真实重名分布**做端到端断言。

该 crate 是 workspace 成员，CI 的 `cargo test --workspace` 会自动执行这 4 个测试，不需要在 `run-gates.py` 另立条目（那会让本地清单与 CI 覆盖面出现第二套事实源）。

### 5.2 主 crate 集成判据（CI）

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

它与 §5.1 的区别是**走真实文档生产链**（`openapi_spec()` → 分页裁剪 → 消歧 → 序列化 → HTTP），能抓到“规则对但没接线”的缺陷。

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

**已执行且通过**：

| 检查 | 结果 |
| --- | --- |
| `cargo test -p openapi-ids` | **4 passed / 0 failed**（0.01s），含 330 条真实 operationId 清单判据 |
| `cargo fmt --all -- --check` | PASS |
| `python scripts/doc_num_guard.py` | PASS（21 接线文件 / 30 接线点 / 18 入口 / 69 限流档位） |
| `python scripts/run-gates.py --only manualnum --quiet` | 2 项 PASS |
| `node scripts/verify/link-audit.mjs --gate` | PASS（tables 69 / routes 456 / apis 374 / pages 135） |
| `python scripts/openapi_route_audit.py` | 退出码 0 |

**未能在本机完成**：主 crate 的 `cargo check --lib` 与 `cargo test --test openapi_export_pagination`。

失败形态固定：rustc 在 `--emit=metadata` 的 **privacy pass** 深度递归处栈溢出，进程以
`STATUS_STACK_BUFFER_OVERRUN (0xc0000409)` 退出，堆栈顶部为
`rustc_privacy::DefIdsToImplsCollector::visit_def_id`；日志中**没有** `error[E...]`，
即不是本轮代码的语法/类型诊断。

已排除的解释与已尝试的手段：

- **与本轮代码无关**：把 `src/docs.rs` 回退到 b487 基线（不含本轮任何改动）后，
  WSL Rust 1.97 / 1.99 仍在同一位置静默失败，`error[E` 计数为 0；Windows 侧失败形态相同。
- **并非堆内存不足**：`free` 显示 commit 余量约 4GB，而失败发生在递归过程中，且
  `memory allocation of N bytes failed` 与栈溢出交替出现；`RUST_MIN_STACK` 取
  16MB / 32MB / 64MB / 128MB / 256MB 均无法稳定通过（rustc 编译线程自带固定栈，
  该变量只在部分路径生效）。
- **不是工具沙箱**：用 WMI 在沙箱作业对象之外重新启动同一条命令，仍在 `stepby-axum`
  处失败。
- **`-Zstack-size` 不存在**：本机 stable 工具链 `rustc -Z help` 无该选项，
  `cargo rustc --lib -- -Zstack-size=...` 直接报 `unknown unstable option: stack-size`。
- **docgate 同因**：`cargo doc` 也在 `rustc_ast_lowering` 处被同一栈上限打断，
  不是 rustdoc 的 `-D warnings` 诊断。

> 补充事实：本轮曾在 `RUST_MIN_STACK=64MB` 下成功完成过一次 `cargo check --lib`
> （19.74s，无警告），说明类型检查本身可以通过；把消歧逻辑抽成独立 crate 后复跑，
> 同一命令再次落入上述递归溢出。该现象属于本机 rustc 对超大 crate 的稳定性问题，
> 与消歧逻辑是否正确无关——后者已由 §5.1 的 4 个测试对真实数据直接验证。

**因此，本节结论分两层**：

- 消歧算法与真实数据行为：**已执行、已通过**（`openapi-ids` 的 4 个测试）。
- 主 crate 的整体类型检查与 HTTP 端到端契约：**本机无法产出通过结果**，需在 CI 或
  内存/栈充足的环境执行 `cargo check --lib` 与 `cargo test --test openapi_export_pagination`。

**b489 复核（2026-12-15 同日）**：前端全量 vitest 结束、内存释放后，同一台机器按本节
给出的命令（`RUST_MIN_STACK=64MB`、`CARGO_BUILD_JOBS=1`、`CARGO_INCREMENTAL=0`）
复跑成功：

| 检查 | 结果 |
| --- | --- |
| `cargo check --lib` | **PASS**（1m26s，无 `error[E...]`） |
| `cargo test --test openapi_export_pagination` | **PASS**（b489 时点为 3 passed，含 b488 的 operationId 契约） |
| `cargo clippy --lib --tests -j 1 -- -D warnings` | **PASS**（6m10s） |

结论修正：b488 的失败是**本机内存压力下 rustc 的栈溢出**，不是代码缺陷；此前记录的
“本机无法产出通过结果”只成立于当时的内存状态，不应被读成“代码无法编译”。
  这两条命令已写入 §10，是可复跑的判据；在它们跑绿之前，不能宣称“b488 已整体验收”。

### 6.3 实时验证

本轮**没有**启动包含 b488 的新二进制：本机 `target\debug\stepby-axum.exe` 仍是 b487
构建（PID 30900 / 端口 8080），因此不能把旧进程的 `/api-docs/openapi.json` 当作
b488 的实时结果。§6.1 的 330/217/17/113/330 是对 b487 实时文档的规则模拟，
§5.1 的 `real_inventory...` 判据则在同一个真实清单上执行了生产函数；
两者合起来证明“规则正确 + 函数在真实数据上行为正确”，但不替代“新二进制启动后 HTTP 实测”。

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

- `stepby-axum/openapi-ids/`（新 crate：`Cargo.toml`、`src/lib.rs`、`fixtures/operation_ids_b487.json`）
- `stepby-axum/src/docs.rs`（只保留调用点）
- `stepby-axum/tests/openapi_export_pagination.rs`
- `stepby-axum/Cargo.toml` / `Cargo.lock`（workspace 成员与依赖）
- `stepby-axum/src/common/atomic_write.rs`（移除 Linux 下未使用的 `OpenOptionsExt` 导入）
- `docs/optimization/quality-batch-488-2026-12-15.md`（本文件）
- `CHANGELOG.md`

## 10. 复跑命令

```powershell
cd D:\Projects\stepby\stepby-axum

# 1) 可独立执行的算法判据（本机可跑，秒级）
cargo test -p openapi-ids

# 2) 主 crate 类型检查与端到端契约（需内存/栈充足环境，CI 必跑）
$env:CARGO_BUILD_JOBS='1'
$env:CARGO_INCREMENTAL='0'
cargo check --lib
cargo test --test openapi_export_pagination -j 1

# 3) 格式
cargo fmt --all -- --check

cd D:\Projects\stepby
python scripts\openapi_route_audit.py
python scripts\doc_num_guard.py
node scripts\verify\link-audit.mjs --gate
python scripts\run-gates.py --only docgate --quiet
```

内存受限时的替代（先清独立 target，避免复用旧 fingerprint）：

```powershell
$env:CARGO_PROFILE_DEV_DEBUG='0'
$env:CARGO_PROFILE_TEST_DEBUG='0'
$env:CARGO_TARGET_DIR='D:\temp\stepby-b488-nodebug'
cargo test --test openapi_export_pagination --no-run
```