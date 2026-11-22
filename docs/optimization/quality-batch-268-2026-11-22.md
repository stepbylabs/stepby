# 质量优化台账 b268（2026-11-22，第41轮·变化面轮）

## 1 起点与基线

- 起点：根仓 `e875d85` / stepby-axum `772dde6` / stepby-vue `4bbef25`（b267 第40轮全量触发轮终态），三仓 tracked 干净、无 stash、gitlink 逐字符一致、悬挂 20 枚（vue 18 + 根仓 2）无新增。无未完成任务。
- 本轮性质：第 41 个质量轮（变化面轮，距 b267 全量 1 轮）——按约定只测变化面，全量断面仍 b267。主审亲自全码深审（前几轮 agent 因网络失败，本轮不启动）。
- 基线门禁：`_b268_baseline.log` 18 把 **PASS 18 / FAIL 0 / UNRUN 0**；clippy `-D warnings` 全绿。
- 立项：1 项（后端 P2，真实缺陷，端到端坐实：PG `::` 类型转换被误当命名参数）。

## 2 复核方法（候选回码坐实）

主审逐一深审并回码判定：
- 报表数据集作用域全链路（近期改动、多租户铁律）：`dataset_scope::enforce`（平台数据集 tid=0 跳过，设计如此）、保存/试跑双侧 fail-closed、服务端按归属租户注入并覆盖客户端同名传值、`probe_columns_via_temp_view` 传 `mask_params_as_null` 后模板（b217 已修）、`bind_named_params` 逐字节搬运保 UTF-8（b223 已修）——均正确。
- 前端 `report/params.ts` 单一事实源（b224）：schema→参数行、输入串→标量归型、保留参数过滤，合法 number 有限性检查、boolean 严格三值、非法值传原文交后端判——正确。
- WebSocket/401 队列/错误边界/深拷贝/分页/数字输入（前几轮已逐条覆盖）——本轮不重复。
- **坐实**：`validate_select_template`（`common/dataset_sql.rs:92`）的 `:name` 提取缺 `::` 豁免，与同文件 `mask_params_as_null`（:213）及 `report_dataset_service::bind_named_params`（:1311）口径不一致。用真实函数加测试跑红坐实：`left: ["numeric", "__scope_tid", "x"]`（期望 `["__scope_tid", "x"]`）。

## 3 逐项落地与四维度横查

### B1（后端 P2）PG 类型转换 `::` 被误提取为命名参数

**缺陷**：`dataset_sql::validate_select_template` 扫描 `:name` 时无 `::` 豁免。对 `SELECT amount::numeric FROM t WHERE x = :x`，第二个冒号后跟 `numeric`（标识符字符）被当成命名参数 ⇒ 提取出 `numeric`。影响链：
- 保存期 `ensure_params_declared` → `undeclared_params` 要求为 `numeric` 声明 `params_schema`，否则 400「参数未声明: numeric」；
- 试跑期 `runtime_params_of` 要求客户端传 `numeric`，否则 400「缺少参数」；大屏校验同源。
- 后果：PG 用户写 `a::int` / `amount::numeric` / `created_at::date` 等标准类型转换，数据集建不了、建了也跑不起来——而 `mask_params_as_null` 与 `bind_named_params` 明明都已正确处理 `::`（前者保留不抹成 NULL，后者保留不绑定），三处判据不一致。

**修法**：在参数扫描里加 `prev_is_colon = i > 0 && bytes[i-1] == b':'`，`if !prev_is_colon && end > start` 才当参数——与 `mask_params_as_null` 的口径逐字一致。一处修复覆盖保存/试跑/大屏全部下游。

**四维度横查**：
- ①同一判据（`:name` 提取/豁免）：全仓 `b':'` 扫描命中逐点判定——`dataset_sql.rs:92`（本项，已修）、`:213` mask_params_as_null（已有 prev_is_colon 豁免）、`report_dataset_service.rs:1311` bind_named_params（已有 `bytes[i-1]==':'` 豁免）、`dataset_scope.rs:240` 词法器（把每个 `:` 单独产 Colon token，`::numeric` 产 Colon+Colon+Word(NUMERIC)、不含 Eq，不会被误判成 `tenant_id = :__scope_tid` 谓词；判据落点 `:__scope_tid` 全名匹配不受 `::` 影响，语义不同）、`permission.rs:2367`（perm 路径词法，与 SQL 无关）——无同族漏网。三处 SQL 参数判据现已同源。
- ②同一入口：`validate_select_template` 是唯一提取点，调用方 `undeclared_params`（保存）、`runtime_params_of`（试跑/大屏）、TS 导出与测试——一处修复全覆盖。
- ③同一渲染分支：无 UI 渲染分支（后端纯函数）。
- ④共享工具调用方：`dataset_sql` 的其它函数（`mask_params_as_null`/`split_top_level_commas`/`infer` 类）不调用 `validate_select_template`，无级联；`dataset_sql` 全部 26 个测试 + clippy 全跑。

**变异实证**：修复前 `test_pg_cast_double_colon_is_not_a_param` 红（`left=["numeric","__scope_tid","x"]`）；修复后绿，且同测试新增两组双向断言——多个 `::` 类型转换 + 紧跟真参数（豁免不得吞掉合法 `:param`）、字面量里的 `'a::int'` 不参与（防御过度修复），全部通过。

## 4 挂账与证伪

- 长期挂账维持：Pagination 双请求、password 策略、AK 签名不含 query、配置 clamp、并发写唯一约束、租户配置兜底、`PROTECTED_ROUTES` 全量派生（需另案）、幂等 cancel-after-commit 窗口——本轮无新受害者，不动。
- 深审其它方向（报表作用域、params 归型、WS/401/错误边界等）均回码证伪，无立项。

## 5 验证汇总（只测变化面，全量仍 b267 断面）

| 项 | 命令 | 结果 |
|---|---|---|
| 变化面门禁基线 | `run-gates.py --only {18 把}` (`_b268_baseline.log`) | PASS 18 / FAIL 0 / UNRUN 0 |
| dataset_sql 单测 | `cargo test --lib common::dataset_sql::tests` | 26/26（含 1 新增三场景测试） |
| clippy | `cargo clippy --workspace --all-targets -- -D warnings` | 全绿 |
| 变化面门禁 | `run-gates.py --only {16 把}` (`_b268_verify1.log`) | PASS 16 / FAIL 0 / UNRUN 0 |
| 悬挂审计 | `python scripts/dangling_audit.py` | 20 枚已登记、无新增 |

## 6 提交

- 提交序：stepby-axum 先行（`common/dataset_sql.rs`），根仓随后（本台账 + CHANGELOG + gitlink）。vue 无改动。
- 悬挂：终点审计无新增；三仓 tracked 干净、无残留进程。
