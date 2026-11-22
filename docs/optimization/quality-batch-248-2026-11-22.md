# 质量优化台账 b248（2026-11-22）

## 1 起点与基线

- 起点：根仓 `084d0ea` / stepby-axum `93640cf` / stepby-vue `19cefb5`，三仓 tracked 干净、无 stash、gitlink 逐字符一致、悬挂审计无新增（18 枚已登记）。无未完成任务（任务清单 7 项为 b247 流程遗留、实质已完成，复用为本轮流程链）。
- 本轮性质：**第 21 个质量轮（变化面轮，全量断面仍 b247 第20轮）**——按「每十轮一次全量」规则，本轮不跑全量。三路深审（前端 UX/交互、后端业务链路/边界、测试与工具链）并行后台运行，全部回读成功。
- 基线门禁：`_b248_baseline.log` 18 把（同 b247 组）**PASS 18 / FAIL 0 / UNRUN 0**，EXIT=0。
- 立项：**2 项**（后端 P0 跨租越权 ×1、门禁 P2 假绿 ×1），均主审亲自回码坐实 + 端到端复现。前端路 0 立项。

## 2 深审结论汇总

- **前端路**：0 立项。七组新方向（表格交互、嵌套弹窗、表单联动、大数据量交互、复制/粘贴/拖拽、定时器与轮询、错误恢复）逐条回码，均有成熟守卫或有意设计。主审独立复核了「列偏好空数组是否可达」疑点——`useTableColumns.toggle` 保证至少一列可见（next.size>1），空数组在该调用图下不可达，排除。
- **后端路**：1 项 P0（数据集行级作用域 `!=` 越权），端到端复现坐实，详见 §3 E1。其余六组新方向（缓存一致性、查询层、流式处理、报表引擎、消息通知、审计链、配置热更新）均有单一事实源或守卫，无新缺陷。
- **门禁路**：1 项 P2（e2e 恒真断言扫描器漏判两参 record 签名），端到端复现坐实，详见 §3 T1。其余五组方向（变异活性、e2e 断言质量、测试隔离、工具链正确性、基线棘轮）未坐实新缺陷。

## 3 逐项落地与四维度横查

### E1（后端 P0）数据集行级作用域：`!=` 被 tokenizer 洗成 `=` ⇒ 跨租越权

**缺陷**：`common/dataset_scope.rs` 的 `tokenize` 在 `_ => i += 1` 分支吞掉 `!`/`<`/`>` 等运算符字符。`analyze` 收集 `tenant_id = :__scope_tid` 形态时只看 token 序列 `Word(TENANT_ID) Eq Colon Word(__scope_tid)`，而 `tenant_id != :__scope_tid` 被洗成**完全同形**，被收为合法 ScopeTerm（`negated=false`）⇒ `violations` 为空 ⇒ 保存侧/执行侧均放行。执行期该模板返回**除本租户外的所有租户行**（`!=` 语义），是教科书式跨租户越权。

**端到端坐实**：模块内临时探针逐一跑 `analyze + violations`（跑完还原）：
- `=` → terms=1、viol=[]（合规，对照）
- **`!=` → terms=1、viol=[]（假绿，坐实）**
- `<` / `>` → terms=0、viol=2（被正确拒绝）

`<`/`>` 因后跟的不是 `=` 而侥幸被拒，唯 `!=` 因 `!` 被吞后与 `=` 同形而漏网。

**修法**：给 `TokKind` 新增 `Op` 变体，tokenizer 的 `_` 分支对非空白字符显式产 `Op` token（空白仍跳过）。于是 `!=` → `Op(!) Eq`，`tenant_id` 后紧跟的是 `Op` 而非 `Eq` ⇒ term 收集失败 ⇒ `covered=false` + `scope_param_uses(1) != terms(0)` 双保险拒绝。合法 `=` 形态不受影响（其前是 `AND`/`(` 等非 Op）。

**验证**：
- 新增 `b248_comparison_operators_never_pass_as_scope` 单测：`!=`/`<`/`>`/`<=`/`>=` 全部拒绝 + `=` 正控仍合规。dataset_scope tests 15/15 全绿（14 条既有 + 1 条新增，无一误伤）。
- **变异实证**：把 tokenizer 的 Op 分支退化回 `_ => i += 1` 后，新测试立即 FAILED（panicked at dataset_scope.rs:742），还原后 15/15 绿。
- **集成层**：`integration_tests/report_dataset_scope.rs` 新增 11d 场景——租户归属数据集写 `tenant_id != :__scope_tid`，执行侧（preview）与保存侧（edit_dataset）都必须 400 fail-closed；Redis 就绪后该集成测试通过（1 passed）。

**四维度横查**：①同一判据（tokenize/analyze/violations）——tokenize 私有、只被 analyze 调用，无副本；其它自研扫描器（`dataset_sql.rs` 占位符提取、`token_binding.rs` Rust 源码分析）的吞字符用于非安全判据/标识符边界，非同族（已逐点回码）；②同一入口——三处生产调用（create/update/preview）全部走 `enforce` → analyze+violations 单一封装，一处修复全覆盖；执行侧 `:__scope_tid` 由 `bind_named_params` 参数绑定（值取 `m.tenant_id`、覆盖客户端同名传值），无 SQL 文本替换，无同族；③无 UI；④共享工具——Op 为 TokKind 新增变体，`is_word`/`is_any_word` 语义不变，既有 14 条测试与 `enforce` 调用方均不受影响。

### T1（门禁 P2）e2e 恒真断言扫描器漏判两参 record 签名

**缺陷**：`scripts/e2e_assertion_scan.py` 的 `_literal_true_arg` 硬编码「第三参（index 2）为判据位」。但真树存在两种记账签名：四参 `record(module, name, passed, detail)`（多数文件，index 2 正确）与两参 `record(name, ok/passed, detail)`（`fieldperm-smoke.mjs`、`mlevel-verify.mjs`，判据在 index 1）。后者调用 `record('M7-x', true)` 的恒真断言整族逃逸——`mlevel-verify.mjs` 真树 **8 处** `literal-true` 长期假绿（基线文件该文件的 total 一直是 0，是失明造成的假绿而非真的干净）。

**修法**：按 b194「判据位由函数定义事实派生，不按文件名单点补丁」的哲学：① 新增 `_judge_arg_indices(code_text)`，从 `function record(形参…)` 的形参名派生判据位——第二参名属 `{passed,ok,cond,result,success}` ⇒ index 1，否则维持 2；② `_literal_true_arg` 增可选 `judge_index` 参数（默认 2，兼容其它调用方），record 循环按函数名取派生 index，literal-true 与 ge-zero 判据位同源；③ 真树 8 处假断言改为真实判定表达式（`assertOk`→`resp.statusCode===200 && resp.json?.code===200`、`M7-b`→`!listStr.includes(secretKey)`、`M7-c/d/e/g/i`→对应状态码布尔、`M8`→`missing.length===0`、`M7-g`→`oldRejected && newAccepted`），零行为变化、判定可证伪。

**验证**：selftest 新增两参 record 夹具（字面 true 第 3 行报、ge-zero 第 4 行报、变量/detail 不报）；selftest 全绿、node --check 语法 OK、assertscan `--strict` 真树 0 处（基线 0→0）。

**四维度横查**：①同一判据副本——`_literal_true_arg` 全树唯一调用方（record 循环）已改；check 族独立且本就用 args[1]；②同一入口——所有 e2e 记账族调用点均在 `scan_text` 一处；③无 UI；④共享工具——`_call_args` 签名不变，`_literal_true_arg` 新增可选参数默认 2 兼容，基线文件无需更新（修复后回到其记录的 0）。

## 4 挂账与证伪

- 长期挂账维持：Pagination 双请求、password 策略、AK 签名不含 query、配置 clamp、并发写唯一约束、租户配置兜底、PROTECTED_ROUTES 全量派生、幂等 cancel-after-commit 窗口——本轮无新受害者，不动。
- 前端「列偏好空数组不可达」经主审独立回码排除（`toggle` 保底一列），不立项。
- 全量断面仍 b247（第20轮，SSO 环境限制已量化记录）；本轮变化面轮按约定不跑全量。

## 5 验证汇总（只测变化面，全量仍 b247 断面）

| 项 | 命令 | 结果 |
|---|---|---|
| 起点门禁 | `run-gates.py --only {18 把}` (`_b248_baseline.log`) | PASS 18 / FAIL 0 / UNRUN 0 |
| E1 单测 | `cargo test --lib common::dataset_scope::tests` | 15/15（含新回归 + 变异实证） |
| E1 集成 | `cargo test --lib integration_tests::report_dataset_scope::test_b223_tenant_dataset_row_scope` | 1 passed（11d 执行+保存双拒） |
| E1 clippy | `cargo clippy --workspace --all-targets -- -D warnings` | EXIT=0 零警告 |
| T1 selftest | `python scripts/e2e_assertion_scan.py --selftest` | SYNTH_OK（含两参夹具） |
| T1 strict | `python scripts/e2e_assertion_scan.py --strict --baseline …` | 0 处（基线 0→0） |
| 真树 8 处修复 | `node --check mlevel-verify.mjs` | SYNTAX_OK |
| 行尾 | `python scripts/eol_discipline.py` | 三仓全绿 |

## 6 悬挂提交处理

- 起点审计：18 枚已登记、无新增。
- **提交后复验发现新增 1 枚**：vue husky lint-staged 生成 WIP `f9c1d52`（subject `WIP on main: 19cefb5`，双父 = HEAD + index，git stash create 同形）。
- **内容回查（b86 §12 树哈希尺）**：`f9c1d52^{tree}` = 提交后 HEAD `938bfc3^{tree}` = `29785eed…`（逐字符相同），`git diff --name-only` 空输出 ⇒ 未携带未提交内容，T1 八处真断言已全部落地 HEAD。
- **归档处理**：以旧归档 tip `f14fa44` + WIP `f9c1d52` 为双父、tree = HEAD 生成包装 `6e55b16`，前移 `refs/archive/lint-staged-backups`（WIP 从归档可达）；基线 dispositions 写树哈希证据，`--update-baseline` 并入 archived 段（168→169 枚）。
- 终点悬挂门禁 PASS——169 枚归档 + 根仓 1 枚已登记 amend，无新增。

## 7 提交

- 提交序：stepby-axum `b2c5916`（E1 dataset_scope + 集成测试 11d），stepby-vue `938bfc3`（T1 mlevel 8 处真断言，husky hook 内 eslint/prettier 全绿），根仓 `fc01c7c`（T1 扫描器 + 台账 + CHANGELOG + gitlink），悬挂基线尾随提交。
- 提交后复验：assertscan strict 0 处、变化面门禁 11/11、文档守卫 22/22、悬挂 PASS、key 单测/集成/clippy 全绿。
