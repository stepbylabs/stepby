# 质量优化台账 b242（2026-11-22）

## 1 起点与基线

- 起点：根仓 `0856cc7` / stepby-axum `f278a3c` / stepby-vue `9374f0a`，三仓 tracked 干净、无 stash。`git fsck --unreachable` 无 commit，但悬挂审计发现 stepby-vue 新增 1 枚不可达 WIP `192ac22`（详见 §7 悬挂处理）。
- 本轮性质：第 15 个质量轮（变化面轮，全量断面仍 b237）+ 主审亲自全码扫描与三路深审。三路深审后台 agent 因网络不可达（502 ENETUNREACH）全部失败，未产出任何报告；主审不伪造其内容，改为亲自逐路深审（后端可靠性/前端 UX/门禁假绿）。
- 基线：起点曾尝试全量 `run-gates.py`，`libtest` 阶段因本机网络不可达导致个别测试挂起（9 分钟后主动终止，非代码缺陷）；改用变化面门禁探测，`_b242_probe1.log` 19 把（docgate/vitest/vuetsc/eslint/prettier/dialect/pgscan/pcdisc/eolcheck/rusthyg/cfgstruct/linkaudit/tenant + 各自 selftest）**PASS 19 / FAIL 0 / UNRUN 0**。
- 立项：1 项（门禁 P2，防御性加固，端到端合成复现坐实）。深审其余候选均无真实受害者，不立项。

## 2 复核方法（深审项一律回码坐实）

- 主审亲自扫描方向逐条回码判定：
  - 后端 `unwrap_or_default` / `unwrap_or` 折叠（auth_service/dashboard_service 等）：逐点确认为有注释说明的有意降级（部门名查询失败不阻断登录、count 聚合失败取 0 且 dashboard 已有形状锁），非缺陷。
  - 后端字符串动态切片（`&s[a..b]`）：全部命中为扫描工具内部（ASCII 定长格式/test 辅助函数用 `char_indices`/文档 `find` 边界），b241 已坐实 OAuth `percent_decode` 是唯一运行时用户数据动态切片并已修，无同族漏网。
  - 前端空 `catch`：全部命中均有 DEV warn、错误态设置或同步闸降级（`useRowActionGuard`/`useRemoteOptions`/`useUnsavedGuard` 等），无吞错缺陷。
  - 前端比率/百分比：`observability/index.vue:553` 有 `total<=0` 除零保护、后端 `eval_fail_rate` 有零总专项测试，正确。
  - 后端租户谓词 / `TENANT_FILTER_MATRIX`：dashboard 全部 count 入口带 `tenant_scope: Option<i64>`，成熟，无新受害者。
  - 前端分页：`useCrudTable` 已用 b132/b173 末页收敛修好，长期挂账"Pagination 双请求"本轮无新 victim。
- 立项项 G1 用 `python -` 现场构造合成输入跑端到端 `audit_file()` 复现（非单元级推断），并做 NEAR/FAR/NO 三向对照。

## 3 逐项落地与四维度横查

### G1（门禁 P2）dialect_audit 跨函数同名适配口洗绿裸 `$1`

**缺陷**：`scripts/dialect_audit.py` 对 `let sql = format!("…$n…")` 形态的方言豁免（m20260802 实测合法写法）取 `ahead = stripped[pos:pos+1500]` 固定向后窗找 `adapt_placeholders(backend, &sql)`。跨函数的同名变量会落进窗内——`fn a` 里 `let sql = format!("…$1…")` 直接 `execute_unprepared`（未适配、应报），`fn b` 里同名 `sql` 过了 `adapt_placeholders`（合法但属另一函数）。端到端 `audit_file()` 三向对照坐实：NEAR（adapt 在 1500 窗内）`findings=0`（假绿，期望 1）、FAR（塞 >1500 填充）`findings=1`、NO adapt `findings=1`。与 b241 修的 pgscan S3 固定 1500 字符窗洗绿**同族**（该处已改函数界窗，本处此前漏网）。

**修法**：
1. 新增 `function_scope_end(code, at_pos, fallback_chars)`：在 `rust_mask_noise` 等长掩码视图上从 `at_pos` 向前找最近 `fn `、取其后第一个 `{`、`_match_brace` 配平得函数体结束；找不到边界（宏体/自由语句）才退回 `at_pos + fallback_chars`（保留覆盖面）。豁免窗从 `stripped[pos:pos+1500]` 改为 `stripped[pos:scope_end]`。
2. 同窗口内的 `let … = format!` 改 `re.search`（取第一个）为 `finditer[-1]`（取离 `$n` 最近的一个）。修复中发现的新问题：跨函数时 300 字符窗口里可能有上一函数的同名 `let`，取第一个会把本函数 `$n` 关联到错误函数体（实测假红 crossfn `findings=2`）；取最近后 restore 正确。
3. 新增 selftest 夹具 `placeholder_crossfn.rs`（期望 1）+ `EXPECT` 条目；先跑确认旧判据下 `[BAD] findings=0`（夹具有效），再修复确认 22 类样本全绿。

**四维度横查**：
- ①同一判据：全仓门禁脚本固定窗口切片扫描（`pos+N` / `:N` / `[-N:]` 形态）逐点判定——其余均为日志/报告文本截断（`[:120]` 等，非判定）、`config_structure_audit:222` 的 `text[:4000]` 是文件类型启发式（非洗绿判定）、`dialect_audit:485` 的 `pos±220` 是"是否像 SQL 上下文"窗（判定 token 邻域是否有 SQL 标记，与"适配口归属"语义不同，不改）；无同族漏网。b241 已修的 pgscan S3 是本判据的另一实例，本项补齐 dialect 侧。
- ②同一入口：`adapt_placeholders` 方言豁免只有 `dialect_audit.audit_file` 一处实现，无第二入口。
- ③同一渲染分支：无 UI 分支（门禁脚本）。
- ④共享工具全部调用方：`rust_mask_noise` 的调用方（`in_cfg_test` 与本项 `function_scope_end`）均只读等长掩码、不改原文，互不影响；`_match_brace` 的其它调用方（`backend_match_ranges`/`_arm_end`/`in_cfg_test`/`_chain_ranges`）签名与行为不变；dialect selftest 22 类 + dialect 本体 659 文件全跑。

**变异实证**：修复前 `audit_file(placeholder_crossfn)` `findings=0`（期望 1）坐实假绿；修复后 `findings=1` 且报告点名函数 A 的 `$1`；`placeholder_via_var`（同函数合法）仍 `findings=0`、`placeholder_partial`（同函数部分适配）仍 `findings=1`；真实树 `m20260802_000004` 单文件新判据下合规豁免 14 处、0 finding（5 个 `$n` 同函数合法豁免完整保留），dialect 本体 659 文件 0 finding。

## 4 挂账与证伪

- 三路深审 agent 网络失败（502 ENETUNREACH），无报告产出，主审亲自逐路深审覆盖；所有深审候选（后端折叠/切片/租户、前端空 catch/比率/分页、门禁固定窗其它命中）均回码判定为有意设计或已修复，本轮仅 G1 立项。
- 长期挂账维持：Pagination 双请求、password 策略、AK 签名不含 query、配置 clamp、并发写唯一约束、租户配置兜底、`PROTECTED_ROUTES` 全量派生（需另案，一次性暴露大量历史缺口）、幂等 cancel-after-commit 窗口——本轮无新受害者，不动。
- 全量门禁 `libtest` 挂起系本机网络不可达导致个别测试等待，非代码缺陷；本轮为变化面轮（b241 是第 14 轮、全量断面 b237），按约定不跑全量。

## 5 验证汇总（只测变化面，全量仍 b237 断面）

| 项 | 命令 | 结果 |
|---|---|---|
| 起点门禁探测 | `run-gates.py --only {19 把}` (`_b242_probe1.log`) | PASS 19 / FAIL 0 / UNRUN 0 |
| dialect selftest | `python scripts/dialect_audit.py --selftest` | 22 类样本 + 豁免通道全绿；新增 crossfn 夹具旧判据红/新判据绿 |
| dialect 本体 | `python scripts/dialect_audit.py --gate` | 659 文件 0 finding；合规 289 / 测试豁免 55 |
| 变化面门禁（9 把） | `run-gates.py --only {dialect,docgate,docdelta,docnum,manualnum}` | PASS 8 / FAIL 0 / UNRUN 1（docdelta 需提交后 git diff，本轮无 delta） |
| 悬挂审计 | `python scripts/dangling_audit.py` / `run-gates.py --only dangaudit` | 起点新增 1 枚 vue WIP + 提交后新增 1 枚根仓 amend 悬挂，均已按树哈希尺定性登记（§7）；终点门禁 PASS、无新增 |

## 6 提交

- 提交序：根仓单仓提交（本轮仅改 `scripts/dialect_audit.py` + CHANGELOG + 台账 + 悬挂审计基线，无子仓代码改动），无需 gitlink 更新。
  - 主提交 `a05b343`（dialect 修复 + CHANGELOG + 台账 + 悬挂基线首轮登记）。
  - 尾随提交（悬挂基线二次落盘：amend 旧提交 `4682cf9` 登记 + 台账 §7 收口说明）。
- 悬挂：终点审计无新增悬挂提交；tracked 干净、无残留进程。

## 7 悬挂提交处理（用户要求"分析悬挂提交，有则合并处理"）

- **发现**：起点悬挂审计判红——stepby-vue 新增 1 枚不可达提交 `192ac220`（`WIP on main: 9a70c52 fix(frontend,b239)`，2026-11-22T00:06:37，两父 = 9a70c52 HEAD + index，`git stash create` 同形，即 lint-staged 提交钩子备份）。
- **内容回查（b86 §12 树哈希尺）**：`git rev-parse 192ac22^{tree}` = `HEAD^{tree}` = `460e54b9…`（逐字符相同），`git diff --name-only 192ac22 HEAD` 空输出 ⇒ 未携带任何未提交内容。其改动（dataRule `submitRule` 三元 URL 拆两条字面量分支 + `dataRuleEndpoint.guard.test.ts` 载体无关化）正是 **b241 已落地内容**，当前 HEAD `9374f0a` 逐字符一致，无内容缺失，无需合并任何代码。
- **归档处理**：以旧归档 tip `4f7c3a0` + 该 WIP 为双父、`tree = HEAD^{tree}` 生成归档包装 `baaedb1`，前移 `refs/archive/lint-staged-backups`（192ac22 从归档可达）；在 `dangling-audit-baseline.json.dispositions` 写树哈希定性证据，`--update-baseline` 自动并入 archived 段（164→165 枚）。
- **根仓 amend 悬挂**：收口提交时首次提交信息尾部误入 `@` 字面量，`git commit --amend -F -` 修正后旧提交 `4682cf9` 变为不可达。树哈希尺核对：`4682cf9^{tree}` = `a05b343^{tree}` = `89924745…`（逐字符相同）、`git diff --name-only` 0 文件 ⇒ amend 只改提交信息、内容全落地；在 dispositions 写证据、`--update-baseline` 登记进 `repos[""]`（根仓无 archive ref 机制，按"已知悬挂"而非"归档"处置）。
- **终点**：悬挂门禁 PASS——stepby-vue 17 枚历史归档 + 根仓 1 枚已登记 amend 悬挂，无新增，不需重做内容回查。
