# 质量优化台账 b246（2026-11-22）

## 1 起点与基线

- 起点：根仓 `3ff080f` / stepby-axum `93640cf` / stepby-vue `9374f0a`，三仓 tracked 干净、无 stash、gitlink 逐字符一致、悬挂审计无新增（18 枚已登记）。无未完成任务（上轮 b245 全部完成）。
- 本轮性质：第 19 个质量轮（变化面轮，全量断面仍 b237）+ 三路深审（前端 UX / 后端业务链路 / 门禁其它脚本）。
- 基线门禁：`_b246_baseline.log` 12 组（vitest/vuetsc/eslint/docnum/dialect/pgscan/pcdisc/dangaudit/rusthyg/cfgstruct/linkaudit/tenant + synth）**EXIT=0** 全绿。全量 libtest 按约定不跑（变化面轮）。
- 立项：**3 项**（门禁 P2 ×2 + 前端 UX P3 ×1），均回码坐实 + 端到端复现；后端路 0 立项。

## 2 深审结论汇总

- 前端路：1 项（固定宽度弹窗窄屏溢出）——但主审回码**修正了范围**：dialog 早已被 `index.scss` 全局 `@media(max-width:768px) .el-dialog{width:95%!important}` 覆盖，真正漏网的是 4 个固定 px 的 `el-drawer`（无全局盖帽）。不采纳"逐个改 25 个 width 属性"的方案，改用一处全局盖帽。
- 后端路：0 项。五大方向（多步骤链路/迁移幂等/API 契约/导入导出/业务规则边界）均已有守卫。曾疑 `cancel_pending_by_biz` 缺 tenant 过滤会跨租取消待办——主审独立核实三处 `engine_open_round` 调用（:1043/:1200/:2243）的 `biz_id` 全来自单据表自增主键、全局唯一，排除该疑点，不立项。
- 门禁路：2 项（sensitive_route_audit 与 py_console_discipline 的采集面盲区），均端到端复现。

## 3 逐项落地与四维度横查

### G1（门禁 P2）sensitive_route_audit 路由采集面硬编码清单漏非 router 文件

**缺陷**：`parse_routes` 只扫 `src/router/*.rs` + `src/audit/router.rs`。`middleware/ak_sign.rs:329` 的 `ak_protected_routes()` 注册 `.route("/open/v1/profile", get(..))` 整条不在面内（今天 GET 非写端点 ⇒ 无当前缺口，但结构上是"文件不在视野里"，与 b95 为 audit/router.rs 立项同理）。

**修法（更优：全树递归 + 掩码 + 测试截断）**：改为 `os.walk` 全 `src` 递归（排除 integration_tests/tests），在 `rust_mask_noise` 掩码视图上定位 `.route(`（字符串抹空、括号保结构）、路径从原文等长位置读取、方法表达式在掩码视图上判（注释不得洗绿）；`#[cfg(test)]` 处截断去测试夹具。保留对 `src/router/`、`src/audit/router.rs` 的存在性 fail-closed（结构变化必须人确认）。路由 438→439，ak_sign 路由进面、middleware guard 的 `/ok` 等测试夹具不进面。

**四维度横查**：①同一判据（硬编码路由目录）——全仓 `sensitive_route_audit` 是唯一路由注册采集判据，`egress_audit`/`linkaudit` 的路由面各自独立且非敏感写判据；②同一入口（路由注册）——全 src 递归已覆盖任意位置，无旁路；③同一渲染分支——无 UI；④共享工具调用方——`rust_mask_noise`（lib.rust_lex）的其它调用方只读等长掩码，签名不变；sensitive_route selftest 全绿 + 真树 439 路由 0 缺口。

**变异实证**：新夹具在 `src/middleware/zz_synth_route.rs` 放敏感 DELETE（+ 同文件 cfg(test) 内同类夹具）⇒ 旧实现看不见（假绿）、新实现抓到生产那条、测试夹具不进面；selftest 全绿。

### G2（门禁 P2）py_console_discipline 单层扫描漏 scripts/lib 子目录

**缺陷**：`py_files` 用 `os.listdir(d)` 只看一层，`scripts/lib/*.py` 整族不在面内。`rust_lex.py`/`js_comment.py` 的 selftest 打印中文却无编码守卫，GBK 控制台首条中文 print 即抛 `UnicodeEncodeError`；判据一直看不见。

**修法**：`os.walk` 递归 + 排除 `__pycache__/.git/.venv/venv/node_modules`，报告路径统一正斜杠。作用域 44→48 脚本；给四个 lib 文件补 `sys.stdout/stderr.reconfigure(encoding='utf-8', errors='replace')`（放在 `from __future__` 之后——中途曾误放其前触发 SyntaxError，已当场发现并修正；另因 Python 写入导致两文件转 CRLF 被 eolcheck 抓到，已归一 LF）。新增子目录递归夹具 `S1b`。

**四维度横查**：①同一判据（os.listdir 单层）——其余命中 `doc_delta_guard`/`doc_heading_guard`/`helm_values_audit`/`n_claim_check`/`n_ref_check` 等扫描的均是**扁平目录**（docs 台账层、helm templates 层经实测无子目录），无同族漏网；②同一入口（作用域扫描）——`scan()` 经 `py_files` 单一入口；③无 UI；④共享工具调用方——`is_non_ascii`/`has_guard`/`code_only` 签名不变，lib 文件被其它门禁 import 时新增的守卫只影响 selftest 输出编码，不改判据行为。

**变异实证**：临时树里 `scripts/lib/nested.py` 含中文 print——旧单层扫描 `[]`（假绿）、新递归扫描抓到；selftest 15 条双向、gate 48 脚本零违规。

### G3（前端 UX P3）固定 px 抽屉窄屏溢出

**缺陷**：`el-drawer` 的 size 由 Element Plus 写成内联 width，4 个固定 px 抽屉（flow/designer 480px、report/designer 360px、scimGroup 560px、TenantDomainDrawer 860px）在 ≤768px 屏整块溢出、关闭按钮不可达。dialog 早有全局盖帽，drawer 漏网。

**修法（更优：一处全局盖帽而非逐个改 25 个属性）**：在 `index.scss` 同 dialog 盖帽的 `@media(max-width:768px)` 内补 `.el-drawer.ltr/.rtl { width:95% !important }`，一处覆盖当前 4 个与未来全部抽屉；ltr/rtl 是左右抽屉（宽度轴），不动 ttb/btt（高度轴）。新增 `drawerViewportCap.guard.test.ts` 5 条夹具：盖帽存在（读规则体不读全文，注释不算）、必须在该媒体查询内、必须有 `!important`（压过内联）、媒体查询外不得有同款（桌面误伤反证）、解析器自身可证伪。

**四维度横查**：①同一渲染分支（固定宽度 drawer）——全树精确统计 4 处固定 px + 4 处已用 min() 合规写法，全局盖帽对所有形态一致生效，无遗漏；②同一入口（样式加载）——`main.ts:21` 加载 `index.scss`，盖帽必生效；③同一判据（宽度盖帽）——dialog 的 95% 盖帽在相邻规则，drawer 补齐后两族对称，无第三族；④共享工具——无。

## 4 挂账与证伪

- 长期挂账维持：Pagination 双请求、password 策略、AK 签名不含 query、配置 clamp、并发写唯一约束、租户配置兜底、PROTECTED_ROUTES 全量派生、幂等 cancel-after-commit 窗口——本轮无新受害者，不动。
- 前端深审 0 新增立项（除 G3 修正后）：`QuickEntryPanel` 权限快照、`Editor` 事件、全局监听等均已在前轮判定有意设计。
- 全量断面仍 b237；本轮变化面轮，按约定不跑全量 libtest。

## 5 验证汇总（只测变化面，全量仍 b237 断面）

| 项 | 命令 | 结果 |
|---|---|---|
| 起点门禁 | `run-gates.py --only {12 组}` (`_b246_baseline.log`) | EXIT=0 |
| sensitive_route selftest | `python scripts/sensitive_route_audit.py --selftest` | 全绿（含 b246 全树夹具）；真树 439 路由 0 缺口 |
| sensitive_route gate | `python scripts/sensitive_route_audit.py` | ✅ 敏感写端点全部有档位；ak_sign 路由进面 |
| py_console selftest | `python scripts/py_console_discipline.py --selftest` | 15 条双向全绿（含 S1b 子目录） |
| py_console gate | `python scripts/py_console_discipline.py` | 48 脚本零违规 |
| drawer 盖帽守卫 | `vitest run src/utils/drawerViewportCap.guard.test.ts` | 5/5 |
| 变化面门禁全集 | `run-gates.py --only {14 组}` (`_b246_final2.log`) | PASS 21 / FAIL 0 / UNRUN 0 |
| 文档守卫 | `run-gates.py --only {9 组}` (`_b246_docgates.log`) | PASS 14 / FAIL 0 / UNRUN 1（docdelta 需提交后 git diff） |
| 行尾 | `python scripts/eol_discipline.py` | 三仓全绿（修复中途 CRLF 后） |
| 悬挂审计 | `python scripts/dangling_audit.py` | 18 枚已登记、无新增 |

## 6 悬挂提交处理（用户要求"分析悬挂提交，有则合并处理"）

- **发现**：vue 仓 hook（husky lint-staged）在本轮 vue 提交时生成 2 枚不可达 WIP `732281b`/`34c00f7`（subject 均 `WIP on main: 9374f0a`，两父 = HEAD + index，git stash create 同形）。
- **内容回查（b86 §12 树哈希尺）**：`732281b^{tree}` = `34c00f7^{tree}` = `b44e439^{tree}` = `7037ff1f…`（逐字符相同），`git diff --name-only` 各 0 文件 ⇒ 两枚 WIP 未携带任何未提交内容，本轮改动已全部落地 HEAD。
- **归档处理**：以旧 archive tip `baaedb1` + 两枚 WIP 为双父、tree = HEAD 生成两枚归档包装 `d068e1b`/`446c951`，前移 `refs/archive/lint-staged-backups`（两枚 WIP 从归档可达）；在 `dangling-audit-baseline.json.dispositions` 写树哈希定性证据，`--update-baseline` 自动并入 archived 段（165→167 枚）。
- **终点**：悬挂门禁 PASS——167 枚归档 + 根仓 1 枚已登记 amend 悬挂，无新增。
- **提交环境**：vue 仓 husky hook 是 POSIX sh，PowerShell 下 git 找不到 sh（`/usr/bin/env: sh: No such file`）；改用 Git Bash 执行提交（hook 内 prettier/lint-staged 全绿），消息文件由 Bash heredoc 落在仓内路径（PowerShell Write 的文件 Git Bash 视角不可见）。

## 7 提交

- 提交序：stepby-vue 先行 `b44e439`（index.scss + 新守卫测试），根仓 `d705e04`（两门禁脚本 + 四个 lib 守卫 + CHANGELOG + 台账 + gitlink），悬挂基线尾随提交；axum 无改动。
- 三仓 tracked 干净、无残留进程。
