# 质量批次 b192 台账（2026-11-18）

> 增量轮（全量断面仍属 b180）。**节奏说明**：b180 台账确立"一个全量 + 之后九个增量
> = 每十轮一全量"（b170 全量后 b171–b179 九批增量⇒b180 全量）；按此 b190 即应全量，
> 但 b190/b191 均做成增量轮，全量已拖延两批。本轮用户明确要求"只测变化面、全量每
> 十轮一次"，故继续增量；全量应在下一批次优先补跑。起点三仓干净、无半成品、
> 无 TaskList 遗留任务。本轮三路只读深审（Rust 后端 / 前端 / 门禁 e2e）+ 主审独立深挖，
> 每条回码逐行取证。

## 0 取证方法

- 三路 Explore agent 并行只读深审，各带"已覆盖面"排除清单与强制纪律：
  **所引文件:行号必须先 Read/grep 亲眼确认符号存在再报**（b189 整段幻觉教训）。
- agent 给线索不给结论；"agent 说有"不足以立项，回码可见、可证伪、能复现才立项。
- 门禁自检基线（run-gates selftest 68/68 + dangling selftest 45）改动前先跑作对照。
- 本轮为增量轮，只测变化面；全量断面仍属 b180。

## 1 落地项（每项含级联影响点）

### 1.1【P1·门禁】4 把门禁的 selftest 无自动载体（写了没接线＝没写）

**根因（门禁 agent 发现，主审回码 + 运行复现取证）**：`carrier_gaps_from`（run-gates.py:529）
的规则④按**脚本路径**判"是否被清单提及"（`_covers`/`_registered_paths`，:523/:509），
而 `_registered_paths` 把**本体**条目也算进去。于是 `link-audit.mjs`（:1172 有
`--selftest` 派发、30+ 条双向 case）在 GATES 里只有本体 `linkaudit --gate`（:1403）、
无 synth 条目时，规则④照样判"已登记"——**这批专防路由解析器假阴/虚高的自检从未被
任何自动载体执行**。同为脚本自带 `--selftest` 却无 synth 的还有 `md_table_guard.py`
（:11）、`e2e_assertion_scan.py`（:714）、`ts_export_audit.py`（:409）：它们的 selftest
只在 CI 有步骤，而根仓 `git remote -v` 为空⇒CI 从未执行。运行复现：`carrier_gaps`
在真实树返回 `[]`（假绿），与 b150/b152 立项的"写在 CI 里而 CI 不跑 = 没有生效路径"同形。
与 `tenantsynth`（:1416，b152 补载体先例）完全同类，只是漏网。

**修法（两层，缺一不算修完）**：
1. **补载体**：新增 `mdtablesynth` / `assertscansynth` / `tsexportsynth` / `linkauditsynth`
   四条 synth 条目（各指向对应脚本 `--selftest`，均纯函数可常驻，主审逐条实跑 EXIT=0）。
2. **根治判据**：新增 `synth_carrier_paths`（只收 `GATES` 里 `_is_selftest_cmd` 为真的条目
   + `SELFTEST_ONLY`/`EXTERNAL` 两张登记表——本体不算自检载体）与
   `synth_carrier_gaps_from`（规则④-B：每个 `--selftest` 派发点必须有 synth 载体）；
   `carrier_gaps` 合并 ④-A（被提及）+ ④-B（自检真被跑）。纯函数，真判据与合成自检共用。
3. **合成反证 4 条**（selftest 68→72）：本体无 synth 必报 / 补 synth 后不报 /
   登记进 SELFTEST_ONLY 不报 / 真树正控（link-audit 与 mdtablesynth 不在缺口里）。

**级联 + 变异实证**：改动后真树 `carrier_gaps=[]`、GATES 107→111、selftest 72/72；
**真树变异**——从 GATES 移除 `linkauditsynth`，判据精确报
`scripts/verify/link-audit.mjs:1172 有本体条目却无 synth 载体`，证明非恒绿。
补载体前用 synth-only 口径离线模拟确认 4 个缺口、补后 0 缺口，无新的误伤项。

## 2 增量验证（只测变化面，全量按节奏不跑）

| 项 | 结果 |
|---|---|
| 门禁自检基线（run-gates selftest 68 + dangling selftest 45） | 改动前全绿 |
| run-gates.py --selftest | 72/72（68+4 条 ④-B 合成反证） |
| carrier_gaps 真树 | 改后 0（GATES 107→111）；变异移除 linkauditsynth 精确报 1 缺口 |
| 4 条新增 synth 单独跑 | 全 EXIT=0（link-audit 38 类 / mdtable / assertscan / tsexport） |
| --only synth 电池 | PASS 54 / FAIL 0 / UNRUN 1（rdsynth 既有环境 UNRUN，非本轮引入） |
| doc 门禁 5 把（n_claim/heading/baseline/md_table/n_ref） | 全 EXIT 0（baseline 初红因门禁数 107→111 未同步，已同步 AGENTS/TESTING 后转绿） |
| 配置面对账 config_parity --gate | EXIT 0（零漂移） |
| 租户审计 --full --gate | PASS |
| 悬挂审计 | EXIT 0（red=[]，本轮无 vue 改动故无新 WIP） |
| py_compile run-gates.py | EXIT 0 |

## 3 判定不落地的发现（逐条取证，写明理由）

三路 agent 的线索逐条回码取证，下列均举证不成立或已驳回，不落地：

- **后端（Explore-1）报 0 条**，且给出 6 项驳回清单。主审抽查两处关键驳回，均属实：
  `sys_oauth_service.rs:1278` 的 `let _ = ...insert...await?`（:1287 的 `?` 就在同一表达式内，
  错误确实上抛，`let _` 只丢成功返回值）；`sys_report_service.rs:1694` 的 `.ok()` 位于
  `r#"` 原始字符串夹具（`snapshot_fold_detector_is_falsifiable`），非生产码。后端方向可信。
- **前端（Explore-2）报 3 条 P2，全部回码驳回**：
  ① monitor/aiHistory "导出 xlsx 命名竞态"——`exportHistory`（:154-191）已有 `exportLoading`
  防连点、`blobRequest` 统一通道、本地日期命名（:178，已修 UTC 偏差）、失败可见，无竞态代码
  路径，agent 未给具体触发链；
  ② flow designer 图列表 `:key="i"`（:269）——b189 已明确评估"边编辑字段时索引不变不丢焦、
  删除走同排按钮焦点本在被删按钮上"，务实 index 接受不改，本轮无新证据；
  ③ tool/gen 代码预览 "tab 切换残留"——preview.vue 用的是**文件下拉**非 tab，
  `openPreview`（:199-216）开头清空 `activeFile`/`dataMap`，`highlightedCode`（:184）为
  computed 随文件切换自动重算，无残留路径。
- **门禁（Explore-3）另报的 0 条方向**：Rust workspace 采集面（b190/b191 已闭合）、
  e2e 落定判定（page-state.mjs fail-closed + 双向自检）、采集面下限、Err 静默跳过、
  SKIP 棘轮分类，均 0 条；`recordSkip apiOk=null 计 PASS`、n_claim `\b`、
  db_state_audit 等待久候选维持不动。

**主审独立深挖（0 条新缺陷）**：门禁命令覆盖（selftest 68 + dangling 45 基线全绿）、
migtest 与 libtest --workspace 冗余性（migration 无 integration_tests、14 测试全 lib，
冗余无害）、配置面双向对账（`config_parity_scan.py --gate` 零漂移）、下载链
（`request.download`/`saveBlob` 失败结局与空载荷语义完整）、initialize 白名单三态
（`TenantMenuScope` + 形状锁，b146 已治理）——均无新面。

## 4 剩余挂账

- N-187-B（n_claim `\b`）、N-186-A（数据集试跑租户谓词）、
  db_state_audit/doc_heading_guard/view_reachability_scan 低收益候选维持。
- 全量断面仍属 b180；按 b180 确立的"九增量后全量"节奏，全量已拖延两批
  （b190/b191 均为增量），**下个批次应优先补跑全量轮**。

## 5 终态回填

**改动面**：仅根仓 `scripts/run-gates.py`（+80：4 条 synth 载体 + synth_carrier_paths /
synth_carrier_gaps_from 根治判据 + 4 条合成反证）+ 本台账；**axum / vue 零改动**，故无
Rust/vue 编译测试、无 lint-staged WIP。

**级联修复**：门禁数 107→111（`run-gates.py --count` 实测 111）触发 doc_baseline 漂移 ⇒
同步 `AGENTS.md`（门禁电池总条数 **111 把**）与 `TESTING.md`（门禁电池现 111 把），
复跑 doc_baseline EXIT=0。这是"每项执行后同时修复有影响的地方"的直接落地。

**提交**：根仓本轮提交（run-gates.py + AGENTS.md + TESTING.md + 台账）；axum/vue 零改动。

**悬挂审计**：终态 red=[]（本轮无 vue 改动，未产生新的 lint-staged WIP）。

**验证终态**：run-gates selftest 72/72、carrier_gaps 真树 0（变异移除 linkauditsynth
精确报 1 缺口）、--only synth 电池 PASS 54/FAIL 0/UNRUN 1（rdsynth 既有环境 UNRUN）、
doc 门禁 5 把全 0、config_parity 0、租户审计 PASS、悬挂 red=[]、py_compile 0。
全量断面仍属 b180，本增量轮未跑全量（用户明确本轮只测变化面）。
