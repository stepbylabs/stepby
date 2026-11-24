# 质量优化台账 b295（2026-11-24，第66轮变化面轮）

## 1 起点与基线

- 起点：根仓 `004c512` / stepby-axum `360bcce` / stepby-vue `42ba63e`（b294 终态），三仓 tracked 干净、gitlink 一致、悬挂 23 枚无新增、无残留进程。
- 本轮性质：三路限时深审（15 tool turns）+ 主审逐条回码坐实 + **1 项落地**（CI 门禁假绿，预先存在）。
- 全量断面 b284（第 57 轮），本轮第 66 个质量轮、变化面轮，只测变化面；距下次全量（第 67 轮）1 轮。
- 起点关键门禁 25/25 全绿（含本轮新纳入固定子集的 `docgate`）；起点全仓 `clippy -D warnings` EXIT=0；前端 `check-vuetsc` / `eslint .` 均 EXIT=0（告警面无新增债）——按 b294 经验㉳，clippy/docgate 已进起点固定子集。

## 2 深审结果（三路 + 主审）

| 路 | 结论 | 说明 |
|---|---|---|
| 前端 | 0 立项 | 逐条回读源码证伪：selection 跨页同步、Form 动态项校验、dialog 回填时机、query 深链同步、无限滚动、剪贴板降级、打印标题恢复——均有真实守卫或不存在受害路径 |
| 后端 | 0 立项 | 逐条回读证伪：Content-Disposition RFC5987、end_time 日期归一、三层权限单源、报表用 i64 无 f64 金额累加、Option 更新语义、导出端点租户谓词一致 |
| 门禁/部署 | 1 候选 | CI 中 iflet/hygqualified 本体从不执行；主审回码坐实并扩大为 3 把（见 §3） |
| 主审独立 | 沿用起点告警面扫描 | clippy/docgate/vuetsc/eslint 起点全绿，无 b294 ㉨ 类潜伏错误 |

## 3 立项项 C1（P2）三把零容忍静态门禁本体在 CI 全程缺席

### 立案证据（逐条回码，非采信 agent 摘要）

- **现象**：`.github/workflows/ci.yml` 的 `doc-gates` job 对 `iflet_ok_scan.py` / `rust_hygiene_scan.py` 只跑 `--selftest`（合成夹具），三把本体 `iflet`（Err 静默折叠站点必须为 0）、`rusthyg`（open 形状全树零命中）、`hygqualified`（已定性豁免表仍活着）只登记在 `run-gates.py` 本地电池（GATES :1783-1786）。CI 全绿时真实 crate 一个文件都没扫。
- **根因**：ci.yml:483-484 注释（b89，2026-10-25）称"本体要读 crate 源码 ⇒ 只接本地电池，与 dangaudit 同一类'CI 里没有输入'（前言㉙）"。git blame 坐实：该注释 `3c37a942`（10-25），而本 job 的 `Checkout stepby-axum` 是 `6d7d1124`（b261，2026-11-22）才加入，且 preflight 有 `test -d stepby-axum/src` fail-fast。**"CI 里没有输入"的理由已过期**。
- **反证（排设计意图）**：同 job 的 `config_parity_scan.py --gate`、`pg_placeholder_scan.py` 本体同样只读已 checkout 的 axum 源码，都已接 CI；三把脚本默认 ROOT = `_HERE.parent/stepby-axum`（相对自身定位，非 cwd），CI 中 crate 在场、零运行库/浏览器依赖。本地实测三把本体 EXIT=0（面 558 文件 / Err 折叠 0 / open 121 / qualified 50）。故不是"读源码就不能在 CI 跑"的整体设计，而是 stale 理由导致的漏接线。
- **受害者**：评审只看 CI 绿灯合并 PR ⇒ 含 Err 静默折叠、或使豁免表失效的 Rust 变更被放行，门禁假绿。当前根仓无远端、CI job 尚未在任何平台执行（ci.yml:405-407 明示），但 b261 已为远端推送对齐 org 路径并修 checkout 守卫，接线正确性属"推送即生效"的真实需求。

### 方案择优（深入分析"是否有更好方案"）

| 方案 | 做法 | 裁决 |
|---|---|---|
| A 只补 CI 两步本体（agent 建议） | 补 iflet + hygqualified，更新注释 | 不采纳：漏了 `rusthyg` 这把同族本体；且无防复发锁，注释再次 stale 无人拦 |
| B 给 run-gates `--selftest` 加通用"静态本体必须在 CI"判据 | 解析 CI 工作流，要求 GATES 中所有静态本体出现在 CI | 不采纳：`dangaudit`（读 reflog，CI clone 无历史）、`clickfail`/`consolexempt`（读全量轮账）、LIVE_DB_GATES（需运行库）都是**有意只在本地**的静态本体，通用规则会大面积误报，需再维护一份"排除白名单"，反而制造新的漂移面 |
| **C 补三把本体 + ci_checkout_guard L5 显式清单判据** | CI 补 iflet/rusthyg/hygqualified 三把本体；L5 钉住"这三把的非 selftest 调用必须在 run 块"，配双向自检 | **采纳**：职责匹配（ci_checkout_guard 本就是 CI 接线守卫，L1-L4 管 checkout、L5 管本体接线）；显式三把清单可解释、可双向变异；不改门禁数；把"清单→CI"这段此前无任何守卫覆盖的接线纳入不变式 |

### 落地

- `.github/workflows/ci.yml`：修正 stale 注释（写明 b261 checkout 后理由失效、三把本体接线）；在 selftest 之后补三把本体 step（自检先于本体的既有纪律）。
- `scripts/ci_checkout_guard.py`：加 L5 `scan_gate_bodies`——从 ci.yml 的 `run:` 行（含 `run: |` 块）收集命令，按"脚本路径命中 + 不含 `--selftest` + 本体专属参数齐全"判定三把接线；main 本体接入 L5；selftest 加 4 组合成夹具（三把齐全须绿 / 只 selftest 须抓 3 把 / 缺 hygqualified 须抓 / `--gate-qualified` 被换成 `--selftest` 须抓）。
- **变异实证**：临时删 ci.yml 三把本体 step → 守卫精确点名三把、EXIT=1；还原 → EXIT=0。证明 L5 有牙且判据精确。

### 四维度同类横查（用户铁律：每项落地即横查）

| 维度 | 检索键 | 命中点与判定 |
|---|---|---|
| ① 同一判据 | `只接在.*本地电池` / `CI 里没有输入` / `同一类.*本地` | ci.yml:484（b295 自己的"已失效"说明，非新缺陷）；ci.yml:711 seed_diff 本体需第二实例建库是真"CI 里跑不了"，保留——**无同类漏网** |
| ② 同一入口 | selftest step 有、本体调用无的孤儿门禁 | 脚本扫描 ci.yml 所有 `run:` 命令：修后 0 孤儿（三把已配本体）；修前正是这 3 把——**全量已连带** |
| ③ 同一渲染分支 | GATES→CI 这段"写了没接线" | `carrier_gaps` / `synth_carrier_gaps` 只校验"脚本↔GATES 清单"接线，从不查"GATES 清单→CI 工作流"——此前整类缺口无守卫；L5 补上——**连带修复** |
| ④ 共享工具调用方 | `ci_checkout_guard.py` 的调用方 | run-gates :1830-1831 两把（cicheckoutsynth/cicheckout）；L5 在 selftest 与本体都跑，两把门禁均复验绿——**无遗漏调用点** |

连带修复清单：本项仅 1 处 CI 注释 + 3 处 CI step + 1 个守卫脚本的 L5 扩展，横查未发现需连带的第二实现点。

## 4 验证（变化面，全量断面 b284）

| 项 | 命令 | 结果 |
|---|---|---|
| 起点关键门禁 | `run-gates.py --only`（25 把，含 docgate） | 25/25 PASS |
| 起点编译告警面 | `cargo clippy -j4 --workspace --all-targets -- -D warnings` | EXIT=0 |
| 起点前端告警面 | `check-vuetsc` / `eslint .` | 0 / 0 |
| CI YAML 语法 | `yaml.safe_load` 解析 8 个 job | PASS |
| 守卫自检 / 本体 | `ci_checkout_guard.py --selftest` / 本体 | SELFTEST_OK / PASS |
| 三把本体可跑 | `iflet_ok_scan.py` / `rust_hygiene_scan.py` / `--gate-qualified` | 3/3 EXIT=0 |
| 变异实证 | 删三把 CI 本体 step | 守卫点名三把 EXIT=1，还原 EXIT=0 |
| 变化面门禁电池 | `run-gates.py --only`（21 把） | 21/21 PASS |
| 行尾纪律 | `eol_discipline.py` | 三仓全合规 |
| 悬挂 | `dangling_audit.py` | 23 枚无新增 |

## 5 改动面与经验

- **改动面**：根仓 `.github/workflows/ci.yml` + `scripts/ci_checkout_guard.py` + 本台账 + CHANGELOG + 工作日志；无子仓代码改动（axum/vue gitlink 不变）；无新增门禁/脚本（门禁数 122 不变）。
- **经验**：
  - ㉴ "写了没接线"要分三段查：脚本↔GATES 清单有 carrier_gaps 守、GATES 清单↔CI 工作流此前无人守、CI 注释理由↔现实（checkout 是否已加）也无人守。本轮 stale 注释在 b261 加 checkout 后过期两个月无人发现，就是第三段缺口——补 CI 本体时**必须同步补一段显式接线判据**，否则下次理由再变又静默失效。
  - ㉵ agent 报的候选只能当线索不能当结论：门禁路报 2 把（iflet/hygqualified），主审回码发现同族第 3 把 `rusthyg` 也缺席，且 agent 建议的"通用静态本体必须在 CI"会误伤 5+ 把有意本地门禁——**方案择优要先枚举被否决方案的具体反例**，不能只论证采纳方案的好处。
