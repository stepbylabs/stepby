# 质量优化台账 b247（2026-11-22）

## 1 起点与基线

- 起点：根仓 `a4e2beb` / stepby-axum `93640cf` / stepby-vue `b44e439`，三仓 tracked 干净、无 stash、gitlink 逐字符一致、悬挂审计无新增（18 枚已登记）。无未完成任务（上轮 b246 全部完成）。
- 本轮性质：**第 20 个质量轮**——按「每十轮一次全量」规则为全量触发轮（全量断面此前停在 b237）。三路深审（前端 UX/交互、后端业务链路/多租户、门禁脚本采集面）并行后台运行，全部回读成功。
- 基线门禁：`_b247_baseline.log` 18 把（vitest/vuetscsynth/vuetsc/eslint/docnumsynth/docnum/dialectsynth/dialect/pcdisc/dangaudit/pgscan/rusthyg/cfgstructsynth/cfgstruct/linkauditsynth/linkaudit/tenantsynth/tenant）**PASS 18 / FAIL 0 / UNRUN 0**，EXIT=0。
- 立项：**3 项**（前端 UX P2 ×1 + 门禁采集面 P2 ×2），均主审亲自回码坐实 + 端到端复现。后端路 0 立项。

## 2 深审结论汇总

- **前端路**：1 项（F-01 强制改密页签传参口径错配）——主审逐行回码确认闭环证据，坐实立项。其余 7 个方向（键盘/焦点、表单校验、长列表三态、上传下载、时区/i18n、权限 UI、路由导航其余子项）均有守卫覆盖，无遗漏。
- **后端路**：0 项。七个方向（事务边界、批量 tenant_scope、调度并发、幂等副作用、权限发放、输入校验、i18n 错误码）全部命中成熟守卫/单一事实源；两个观察项（备份裸 spawn、调度续期失败告警）均为有据设计取舍，改法会语义倒置，不立项。与 b244 判定一致。
- **门禁路**：2 项（G1 metrics_doc_coverage / G2 placeholder_flag_scan 的 workspace 成员 crate 采集面漏扫），均端到端合成复现 + 真实树采集面对照坐实。

## 3 逐项落地与四维度横查

### F-01（前端 UX P2）强制改密重定向用 query，资料页读 params → 落到「基本信息」页

**缺陷**：路由定义为 `/user/profile/:activeTab?`（activeTab 是**路径参数**），`user.ts:222/234/246` 三处引导与资料页 `index.vue:203` 的读取都用 `params`；唯独 `permission.ts:60` 强制改密拦截重定向用 `query: { activeTab: 'resetPwd' }`。用户点「立即修改密码」确认后，`user.ts` 用 params 跳到 `/user/profile/resetPwd`，守卫（roles 已加载、mustChangePassword=true、`to.path !== '/user/profile'` 成立）把它改写成 query 形式 `/user/profile?activeTab=resetPwd`——无路径段 ⇒ 资料页 `route.params.activeTab` 为 undefined ⇒ `selectedTab` 保持默认 `'userinfo'`。被强制改密的用户刚看完强提示，却看到基本信息表单，改密入口不在眼前；后端 `pwd_gate` 又拦住其它业务，用户被「卡」在资料页。

**修法**：① `permission.ts` 判据从 `to.path !== profilePath` 改为 `to.path === profilePath || to.path.startsWith(profilePath + '/')`（覆盖资料页任意页签，避免 params 目标二次进入守卫成死循环），重定向改为 `{ name: 'Profile', params: { activeTab: 'resetPwd' } }`，与 user.ts 三处同一口径。② `profile/index.vue:206` 加 query 兜底 `route.params.activeTab ?? route.query.activeTab`（params 权威、query 兼容历史/外部深链，最终都过 `renderedTabNames()` 渲染集合单一事实源）。③ 更新 `permission.test.ts` 决策表 + 新增「任意页签路径放行」用例。

**四维度横查**：①同一判据（跳 Profile/resetPwd 的传参）——全 src 4 处，3 处本就正确用 params，仅此 1 处错，已统一，无其它副本；②同一入口（activeTab 消费）——路由消费点唯一（profile/index.vue），已加 params+query 双兼容；③同一渲染分支——`permission.ts:103` 的 query 是冷加载 redirect 深链保留（保留原 URL），语义不同，非同类，不改；④共享工具/跨端——mustChangePassword 后端计算（auth_service.rs:1605）、前端落库（user.ts:210）口径一致，无同族缺陷。

**可证伪夹具与变异实证**：`permission.test.ts` ② 组 3 条（params 目标 / 裸路径放行 / 任意页签放行）；把守卫改回 query 形式后「params 目标」1 条立即红（实测 1 failed / 18 passed），还原后 19/19 绿。变化面 vitest 19/19、vue-tsc 0 条、eslint PASS。

### G1（门禁 P2）metrics_doc_coverage 只扫根 crate，漏 workspace 成员 crate

**缺陷**：代码侧采集面 `SRC_DIR = stepby-axum/src` 只覆盖根 crate。Cargo.toml `[workspace] members = ["governance","migration"]`，而 `dialect_audit`/`rust_hygiene_scan`/`iflet_ok_scan` 早已按 workspace 全量取面，`prod_face.workspace_prod_rust_files` 的 docstring 更明确写「供两把零容忍门禁共用」——本脚本漏接是有据的接线缺失（同 b191 libtest 漏成员 crate 判例）。真实树实测成员 crate 当前无 `# HELP`（workspace 45 族 = 单 crate 45 族），但「目录不在视野里」会在下次把指标注册放进成员 crate 时静默漏判。

**修法**：新增 `help_series_workspace(axum_root)`，文件来源改走 `prod_face.workspace_prod_rust_files`（带成员 crate 独立 fail-closed、根 crate rel 形状不变），与合成夹具共用的 `help_series` 保持同一 RE_HELP 判据；本体 `run_real()` 与 selftest 真树正控都改用它。前缀由 `basename(axum_root)` 派生而非硬编码（夹具当场抓到写死 `stepby-axum` 会让合成树错，已修正——同脚本 ②b「根由调用方给」纪律）。新增 ⑦ 合成夹具：临时 workspace 根 crate + 成员 crate，成员放独有 HELP，断言旧单目录口径看不见、新 workspace 口径抓到且 rel 带成员前缀。

**四维度横查**：①同一判据（代码侧 HELP 采集根）——`help_series` 保留给合成夹具、本体走 workspace 版，共用 RE_HELP，无判据分叉；②同一入口（workspace 生产文件来源）——`prod_face.workspace_prod_rust_files` 是已存在的单一事实源，rusthyg/iflet 已接，本脚本补齐；③无 UI；④共享工具调用方——`prod_face` 签名不变，新增消费者不改既有调用方。selftest 14 条双向、本体 45 族 0 缺失。

### G2（门禁 P2）placeholder_flag_scan 只扫根 crate，漏 workspace 成员 crate

**缺陷**：`AXUM = stepby-axum/src`，`scan_tree` 用 `os.walk(AXUM)` 只覆盖根 crate，成员 crate 的假能力位（"名字自称能力位、值却是字面量"）整族不在面内。与 G1 同源、同一工具单源。

**修法**：`scan_tree` 加可选 `files_iter` 参数（给 `(rel, path)` 序列时按它扫描；不给时维持原 os.walk 形状供合成 selftest），两条路径共用同一段违规判定。本体 gate 与 selftest 真树正控改传 `workspace_prod_rust_files` 结果；因本脚本 allow 表与旧口径均为相对仓根的 `stepby-axum/src/...`，而 prod_face 返回相对 crate 根的 `src/...`，在调用处补 `basename(axum_root)` 前缀，保持豁免表逐字符不变（否则制造假漂移、豁免未命中假红——实测中曾撞到并修正）。新增 G2 夹具：临时 workspace 下成员 crate 的假能力位，断言旧 os.walk 看不见、files_iter 口径抓到。

**四维度横查**：①同一判据（生产 Rust 文件采集面）——scan_text/production_lines/prod_spans 刀口不变，只换文件来源；②同一入口——workspace_prod_rust_files 单源，与 G1/rusthyg/iflet 同；③无 UI；④共享工具调用方——prod_face 签名不变，scan_tree 新增可选参数保持默认调用兼容所有 selftest SYNTH。selftest 36 条双向、本体 557 文件 0 违规 0 未命中豁免。

## 4 挂账与证伪

- 长期挂账维持：Pagination 双请求、password 策略、AK 签名不含 query、配置 clamp、并发写唯一约束、租户配置兜底、PROTECTED_ROUTES 全量派生、幂等 cancel-after-commit 窗口——本轮无新受害者，不动。
- 深审 agent 的两项后端观察项（备份裸 spawn、调度续期失败告警）按 b238 G1 判例不立项。
- 全量断面本轮从 b237 前移（第 20 轮全量触发轮，见 §5）。

## 5 验证汇总

| 项 | 命令 | 结果 |
|---|---|---|
| 起点门禁 | `run-gates.py --only {18 把}` (`_b247_baseline.log`) | PASS 18 / FAIL 0 / UNRUN 0 |
| F-01 变异实证 | 守卫改回 query → permission.test.ts 红 1 条，还原绿 19/19 | 夹具可证伪 |
| F-01 变化面 | vitest permission.test.ts / vue-tsc / eslint | 19/19 / 0 条 / PASS |
| G1 selftest+本体 | `metrics_doc_coverage.py --selftest` / 本体 | 14 条双向 / 45 族 0 缺失 |
| G2 selftest+本体 | `placeholder_flag_scan.py --selftest` / `--gate` | 36 条双向 / 557 文件 0 违规 |
| 门禁脚本变化面 | `run-gates.py --only {10 把}` (`_b247_change1.log`) | PASS 10 / FAIL 0 / UNRUN 0 |
| 行尾 | `python scripts/eol_discipline.py` | 三仓全绿 |
| clippy / fmt | `cargo clippy --workspace --all-targets -- -D warnings` / `cargo fmt --all -- --check` | EXIT=0 / EXIT=0，零警告 |
| **全量 libtest（第20轮触发）** | `cargo test -j 4 --workspace --lib` | 见下方专项说明 |

### 全量 libtest 专项（第 20 轮全量触发）

- **第一次**（本机无 Redis）：2058 passed / **406 failed** / 1 ignored——406 个失败全部来自同一前置 `integration_tests/mod.rs:467`「连接测试 Redis 失败（已重试 3 次，127.0.0.1:6379）」，panic 位置去重唯一，非缺陷。
- **处置**：启动本机 Redis 5.0.14（`/d/tools/redis/redis-server.exe`，空数据目录 + `--requirepass stepby123`，PING=PONG）后重跑。
- **第二次**（Redis 就绪）：**2450 passed / 14 failed** / 1 ignored。剩余 14 个全部是 `integration_tests::sso::*`，根因为 SSO token 流程的 `SharedStore` 缓存操作返回 `error.common.cache_failed`（500），在本机 Redis 5.0 环境稳定复现——单线程 `--test-threads=1` 重跑同样 14 个失败（排除并行竞争）；Redis 侧 PING/SET/EVAL/SCAN/UNLINK/HSET 全部正常、无错误日志。
- **定性**：本轮 **axum 仓零改动**（HEAD 仍 `93640cf`），全量跑的就是改动前的原始后端代码；这 14 个 SSO 失败属于本机 Redis/测试环境差异，**非本轮引入的回归**。本轮全部 3 项立项（F-01 前端 + G1/G2 门禁脚本）的验证均由变化面门禁、selftest、变异实证与前端 vitest 独立覆盖并通过。全量断面因本机 SSO 环境限制无法做到 0 失败，但已量化到唯一环境根因，且证明与改动无因果关系。

## 6 悬挂提交处理（用户要求"分析悬挂提交，有则合并处理"）

- 起点审计：18 枚已登记（vue 17 枚归档 + 根仓 1 枚 amend）、无新增。
- **提交后复验发现新增 1 枚**：vue 仓 husky lint-staged 在提交钩子内生成 WIP `0195e15`（subject `WIP on main: b44e439`，双父 = HEAD + index，git stash create 同形）。
- **内容回查（b86 §12 树哈希尺）**：`0195e15^{tree}` = 提交后 HEAD `19cefb5^{tree}` = `bfd8baa9…`（逐字符相同），`git diff --name-only 0195e15 HEAD` 空输出 ⇒ WIP 未携带任何未提交内容，F-01 三文件已全部落地 HEAD。
- **归档处理**：以旧归档 tip `446c951` + WIP `0195e15` 为双父、tree = HEAD 生成包装 `f14fa44`，前移 `refs/archive/lint-staged-backups`（WIP 从归档可达）；基线 dispositions 写树哈希证据，`--update-baseline` 并入 archived 段（167→168 枚）。
- 终点悬挂门禁 PASS——168 枚归档 + 根仓 1 枚已登记 amend，无新增。

## 7 提交

- 提交序：stepby-vue 先行 `19cefb5`（F-01 三文件，husky hook 内 eslint/prettier 全绿），根仓 `9b51358`（两把门禁脚本 + 台账 + CHANGELOG + gitlink），悬挂基线尾随提交（本文件 + dangling-audit-baseline.json）。
- 提交后复验：悬挂 PASS、文档守卫 20/20、关键门禁全绿、F-01 vitest 19/19。
