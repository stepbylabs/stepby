# 质量批次 b190 台账（2026-11-17）

> 增量轮（全量断面仍属 b180，按十轮节奏本轮不跑全量）。起点三仓干净、悬挂审计正常。
> 本轮三路只读深审（Rust 后端 / 前端 / 门禁 e2e）均报 **0 条可立项的新真缺陷**；
> 由主审以 Rust 专家视角独立命中并落地 **1 条 P1 门禁采集面缺陷**（含 2 个预存 clippy 错误）+ 1 处格式债。

## 0 取证方法

- 三路 Explore agent 并行只读深审，各带"已覆盖面"排除清单与强制纪律：
  **所引文件:行号必须先 `sed` 亲眼看、`grep` 确认符号存在再报**（b189 曾遇整段幻觉）。
- 每条线索主审独立回码取证，区分真缺陷 / 设计取舍 / 已被更好机制取代 / 低收益候选。
- agent 给线索不给结论；"agent 说有"不足以立项，"回码可见、可证伪、能复现"才立项。
- 门禁自检电池（51 条）在改动前后各跑一遍作对照，确认零回归。

## 1 落地项（每项含级联影响点）

### 1.1【P1·Rust/CI 门禁】fmt/clippy 命令漏 `--workspace`，成员 crate 从未被门禁覆盖

**根因（主审独立发现，三路 agent 均未覆盖此面）**：根 `stepby-axum/Cargo.toml` 同时是
`[package]`（第 1 行 `name = "stepby-axum"`）与 `[workspace]`（第 239 行，
`members = ["governance", "migration"]`）。在 workspace 根执行 `cargo fmt` / `cargo clippy`
时，默认只作用于根 package —— 不带 `--all` / `--workspace` 时两个成员 crate 逃出采集面。

**证据（可证伪）**：
- `cargo metadata` 显示 workspace 成员 3 个：`stepby-axum` / `governance` / `migration`。
- `cargo clippy -p governance -p migration --all-targets -- -D warnings` ⇒ EXIT 101，
  报 2 个真实错误（均在 `#[cfg(test)]` 内，`--all-targets` 才暴露）：
  - `governance/src/lib.rs:1030` `needless_option_as_deref`：`designer_capability_for` 返回
    `Option<&'static str>`，`.as_deref()` 冗余（derefed type is same as origin）。
  - `governance/src/lib.rs:1855` `manual_range_patterns`：`3 | 4 | 5 =>` 可写 `3..=5`。
- 而 CI（`.github/workflows/ci.yml`）与本地门禁（`scripts/run-gates.py`）此前命令均为
  `cargo fmt -- --check` / `cargo clippy --all-targets -- -D warnings`（无 workspace 标志）：
  即 `governance` 的 2 个错误长期存在于仓库却从未被任何门禁发现 —— 与 b188
  "clippy 只跑 `--lib` 漏掉预存错误"同族，但层级更高（CI 生产门禁 vs 本地）。

**落地（级联三处，缺一即不算修完）**：
1. 修 2 个预存 clippy 错误：删冗余 `.as_deref()`（返回类型已是 `Option<&'static str>`，
   与 `Some(*key)` 比对语义不变）；`3 | 4 | 5` → `3..=5`（值域完全相同）。
2. CI 命令补覆盖标志：`cargo fmt --all -- --check`、`cargo clippy --workspace --all-targets -- -D warnings`。
3. 本地门禁 `scripts/run-gates.py` 同款补 `--all` / `--workspace`，两处命令形状与 CI 对齐。
4. **防退化锁**：在 `run-gates.py` 的 `run_selftest()` 增 `workspace_scope_flags()` 纯函数判据，
   把 GATES 清单与 CI yaml 两处命令形状一起钉住，含正反 5 条合成用例
   （正控当前配置无缺口；反例 GATES fmt 缺 `--all` / clippy 缺 `--workspace`、
   CI fmt 缺 `--all` / clippy 缺 `--workspace` 必须报缺口）。selftest 61→66 条。
   路径用 `os.path.join(..., "ci" + ".yml")` 拼接，避免整串形如"目录/文件"被悬挂引用判据误采。

**验证**：`cargo fmt --all -- --check` EXIT 0；`cargo clippy --workspace --all-targets -- -D warnings`
EXIT 0（三 crate 全过）；`governance` lib 测试 24/24；run-gates selftest 66/66；
recovery_gap 未定性悬挂 0；门禁自检电池改动前后各 51/51。

### 1.2【格式债·b188 遗留】`data_rule.rs` 孤儿断言未格式化

b188 加的跨租孤儿断言在加断言之后未再跑 `cargo fmt`，遗留一处 rustfmt 漂移
（`assert_eq!(orphan_n, 0, ...)` 超长需折行）。本轮 `cargo fmt --all` 一并修正，
零语义变化。这正是 1.1 落地后"门禁覆盖变严"暴露的存量债 —— 按用户要求"预先存在的问题
也一并修复"处理。

## 2 增量验证（只测变化面，全量按十轮节奏不跑）

| 项 | 结果 |
|---|---|
| cargo fmt --all -- --check | EXIT 0（三 crate 全净） |
| cargo clippy --workspace --all-targets -- -D warnings | EXIT 0（governance/migration/stepby-axum 全过） |
| cargo test -p governance --lib | 24/24 |
| run-gates.py --selftest | 66/66（+5 条 workspace 采集面正反） |
| recovery_gap.py | 未定性悬挂 0 |
| 门禁自检电池 | 改动前 51/51，改动后 51/51 |
| gatesynth 单跑 | 1/1 PASS |
| doc 门禁（n_claim/heading/baseline/md_table） | 见 §5 终态回填 |
| 悬挂审计 | 见 §5 终态回填 |

## 3 判定不落地的发现（逐条取证，写明理由）

三路只读深审均报 0 条可立项新真缺陷，逐方向结论：

- **Rust 后端（Explore-1）**：6 个方向全部有既有守护，无真缺陷 —— 形状锁/静态门禁无空转
  （batch_ids 遮蔽锁、outbound 记账锁、datetime/page 单一事实源、n_claim 采集面下限）；
  错误模型走 `From<ServiceError>` 统一转换；async 无持锁跨 `.await`；多表写有
  `with_write_guard`/事务/唯一索引兜底；外部 HTTP 有 breaker + timeout；i18n key 双向存在锁
  （`all_tr_keys_exist_in_both_locale_files`）与插值占位符锁
  （`i18n_placeholders_match_tr_call_args`）均真实存在且含合成反证。
- **前端（Explore-2）**：数据一致性/响应式/分页/Blob/异步竞态/权限 6 方向，
  既有守卫（detailGuard、useCrudTable 收敛、成对 revoke、some+通配权限）已覆盖，
  未发现 b189 之外的新形态。
- **门禁 e2e（Explore-3）**：错误退出码/跨脚本基线/selftest 反证/e2e 证据链/采集面自证/
  文档门禁 6 方向，均未发现比既有下限与双向判据更强的新假绿路径；
  上一轮（b189）的 console-allowlist/click-failure "fail-open"线索已确认是幻觉，本轮不复现。

**主审独立排除的候选**：
- `i18n_keys.rs` 的 `collect_rs_files` 遇 `read_dir` 失败静默 `return` —— 采集面是超集
  （扫整个 crate_root 含 src），有 `!used.is_empty()` 下限 + 双向存在锁 + 提取器自证，
  "读失败漏采"触发条件极窄且属 b188 tenant-audit 同族已登记，低收益，不立项。
- `N-189-A`（scheduler 陈旧文案）、`N-187-B`（n_claim `\b`）、`N-186-A`（数据集试跑租户谓词）
  维持候选，本轮不动。

## 4 剩余挂账

- N-189-A / N-187-B / N-186-A 三项低收益候选维持，待更高优先级批次或与相关改动同事顺手处理。
- 全量测试断面仍属 b180，按十轮节奏下次全量轮执行。

## 5 终态回填

**提交**：axum `ec3eb05` / 根仓本轮提交（ci.yml + run-gates.py + 台账 + gitlink 指针）；
vue 本轮零改动。三仓各自干净。

**悬挂审计**：提交前 red=[]，无新增不可达提交（基线 5 枚均为既有归档）。
本轮 vue 无代码改动 ⇒ 未产生 lint-staged WIP，无需新增归档包装。

**门禁终态**：doc 门禁 4 把（n_claim / heading / baseline / md_table）全 EXIT=0；
gate/clippy/fmt/recovery_gap/gatesynth 改动面全绿；门禁自检电池改动前后各 51/51。
全量断面仍属 b180，本增量轮未跑全量（按十轮节奏）。

**提交后哈希回填**：根仓 `e68ccf9`（哈希回填于紧随其后的 docs 提交）。
