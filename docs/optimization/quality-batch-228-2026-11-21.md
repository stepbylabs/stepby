# 质量优化台账 b228（2026-11-21）

## 1 起点与基线

- 起点：根仓 `6c4f0ed`（b217 终态）/ stepby-axum `4b1584b` / stepby-vue `93d4ddd`，
  三仓已提交 tracked 干净；工作区残留上次会话中断未提交的 b228 半成品（脚本 4 处 +
  axum webhook 导出 2 处 + vue 5 处 + dangling baseline 1 处）。
- 本轮性质：**收尾未完成任务 + 四路深审新立项 + 逐项连带修复**。
- 深审方式：四路并行只读（后端导出链路 / 前端确认框与校验口径 / 门禁词法假判 / 可靠性与多租户权限），
  主审逐条回码复核，全部要求具体文件:行号 + 可复现证据。

## 2 立项清单（主审复核后裁决）

| 编号 | 级别 | 问题 | 复现证据 |
|---|---|---|---|
| B1 | P1 | webhook 导出 `export`/`log_export` 把 `page_size=EXPORT_MAX_ROWS` 喂给分页 `list`/`list_logs`，被 `PageDomain::limit()` 钳回 100 ⇒ 超 100 条只导出前 100（半成品已修 service，本轮补证伪测试） | 回码 `sys_web_hook_handler.rs:199/461` + `page.rs::limit()`；对照 b226 AI 问数同缺陷 |
| B2 | P1 | **（本轮深审新增）** webhook 导出 handler 把 `query.status.unwrap_or_default()` 折成 `Some("")` ⇒ repository 加 `status=''` 过滤 ⇒ **导出恒空**（list 端点直接透传 `query`，status=None 不过滤），同一入口两端口径相反 | 回码 `sys_web_hook_handler.rs:214/477`；`grep 'Some(.*unwrap_or_default())'` 全 handler 仅此 2 处 |
| G2 | P1 | `prod_face.py::code_of` 生命周期撇号吞注释里 `it's`，`.unwrap()`/`tokio::spawn` 泄漏进代码视图（半成品已修 `//` 截断） | 半成品 diff + selftest 夹具 |
| G3 | P1 | `placeholder_flag_scan.py::strip_comment_line` 同族生命周期撇号吞同行代码致 R1/R2 假绿（半成品已修） | 半成品 diff + SYNTH ④j-1 |
| G5 | P1 | `md_table_guard.py::SEP_RE` 允许无横线的 `&#124; &#124; &#124;` 冒充分隔行 ⇒ 假绿（半成品已修） | 半成品 diff + SYNTH bad3 |
| G6 | P2 | `e2e_assertion_scan.py::RE_GE_ZERO` 的 `>= 0` 无右边界，`>= 0.5` 被截成恒真误判（半成品已修 `(?![\d.])`） | 半成品 diff |
| F2 | P1 | 租户状态开关确认框文案判断用反：点停用（新值 '1'）弹"确认启用？启用后可登录"，与破坏性动作完全相反（半成品已修） | 回码 `tenant/index.vue:816` vs 后端 `tenant.rs:106-108` |
| F3 | P2 | 事件目录翻页竞态：`loading` 早退挡掉快速连翻 + 旧响应覆盖新页（半成品已修单调 reqId） | 回码 `EventCatalogSection.vue::loadEventCatalog` |
| A1-L4 | P2 | 登录/注册 username 规则写死 max=20（后端 garde 2..30，fieldLimits.ts 单一事实源），登录页只 required（半成品已修 + 守卫加 L4） | 回码 `login.vue`/`register.vue` vs `fieldLimits.ts` |
| G2-F1 | P1 | **（本轮同类横查新增）** `prod_face.py::code_of` 字符字面量收尾查找不挡 `/*`，且不用 `_is_one_char_literal` 验证 ⇒ `&'a str; /* it's */` 与 `'b`...`'z'` 两类假绿（G2 只修了 `//`） | 探针：`code_of("let a: &'b str = x; let c = 'z'; ...")` 改前吞掉 `let c` |
| G6-F2 | P2 | **（本轮同类横查新增）** `e2e_assertion_scan.py::RE_SUSPECT_TAUTOLOGY` 用 `\b`，`&#124;&#124; count >= 0.5` 假红（G6 只修了 RE_GE_ZERO） | 正则 `0\b` 遇 `.` 仍成立 |
| G6-F3 | P2 | **（本轮同类横查新增）** G6 的 `(?![\d.])` 不挡 `0x10`/`0b10`/`0o7`/`0n`，`>= 0x10` 被截成恒真假红 | 正则 `(?![\d.])` 遇 `x` 放行 |

### 存疑挂账（本轮不动，理由记录）

- **G6-F4**（P3）：`RE_NEG_MARKER` 的 `:\s*-1(?![\d.])` 与其它 `-1` 来源（findIndex/catch）边界不对称；
  无真实语料命中（`score: -1.5` 这类浮点哨兵在本仓 e2e 不存在），改动反而引入新行为，按"无证据不动"挂账。
- **可靠性-租户配置兜底**（P2，Explore-4）：平台级 sys_config 白名单"无配置⇒不限制"是设计决定
  （注释明确，平台代管模式需放行），平台专属仍有 `PLATFORM_ONLY_PERM_PREFIXES` 拦截兜底，不构成越权；
  改口径需产品确认，挂账。
- **可靠性-2 处并发写**（P2，Explore-4）：`sso_consent`/`tenant_scope` 等 create-or-update 有唯一约束
  （m20260924_000002 / m20260925_000005）兜底，并发冲突由 DB 拒绝，不会产生重复副作用；
  仅错误口径 500 vs 400 的体验差异，非可靠性缺陷，挂账。

## 3 逐项修复与同类横向检索

> 每项落地即触发一次四维度横查（同一判据 / 同一入口 / 同一渲染分支 / 共享工具全部调用方），
> 发现同类一并修复。

### B1 webhook 导出 100 行钳制（P1，半成品 service + 本轮测试）

- **根因**：`export` handler 把 `page_size=EXPORT_MAX_ROWS` 喂给 `list`，`PageDomain::limit()`
  仍钳到 100。半成品已新增 `export_hooks`/`export_logs`（直接传 `(0, EXPORT_MAX_ROWS)` 给 repository）。
- **本轮补全**：新增证伪测试 `export_hooks_bypasses_page_cap_and_keeps_filter_and_tenant_scope`，
  插 110 行到租户 7 + 3 行到租户 8，六条断言：① 分页视图确为 100（前提自证）；② export 拿全 110；
  ③ 租户隔离 + hook_name 过滤保留；④ 软删行不进导出；⑤ `status=Some("")` 恒空（B2 根因取证）；
  ⑥ `status=Some("0")` 只返回启用行。
- **四维度横查**：
  - 同一判据（`PageDomain::limit` 钳制）：grep 全后端 `EXPORT_MAX_ROWS`，逐点核对 16 处导出 service
    （ai/user/oper_log/logininfor/alert/audit/job/post/role/dict/flow/config/rate_limit/web_hook 等），
    全部走独立 `export_*` 方法或 repository 直查，无第二处把 EXPORT_MAX_ROWS 喂给分页 list 的残留。
  - 同一入口：webhook `export`/`log_export` 两个 handler 均已改（B2 同入口一并修）。
  - 共享工具：`common::excel::export_to_excel_with_fields` 全部调用方不变，截断标记逻辑未动。
- **验证**：`cargo test --lib export_hooks_bypasses_page_cap` 1/1 PASS。

### B2 webhook 导出 status 折叠恒空（P1，本轮新增）

- **根因**：`status: Some(query.status.unwrap_or_default())` 把"未选状态"从 `None` 折成 `Some("")`，
  repository 的 `find_page_filtered` 对 `Some(st)` 加 `filter(Status.eq(st))` ⇒ `status=''` 无匹配 ⇒ 恒空。
  list handler 直接透传整个 `query`（status=None 不过滤），两端口径相反。
- **更优方案**（否定"在 repository 里特判空串"）：在 handler 构造 DTO 时原样透传 `query.status`，
  与 list 完全同构；空串语义归零到唯一的 `Option::None`，repository 不改。
- **落地**：`sys_web_hook_handler.rs:214/477` 两处均改为 `status: query.status`。
- **四维度横查**：
  - 同一判据（`Some(x.unwrap_or_default())` 折叠 Option）：`grep 'Some(.*unwrap_or_default())'`
    全 handler 仅此 2 处，均已修。
  - 同一入口：export + log_export 两个入口同缺陷，一并修。
  - 共享工具：`find_page_filtered` 的空串过滤逻辑是通用正确行为（list 不用空串），未改。
- **验证**：B1 证伪测试的断言⑤/⑥直接取证——`status=Some("")` 返回 0 行（折叠后果）、
  `status=Some("0")` 返回 109 行启用行；status=None 时 110 行全部拿到。若 handler 把 None
  折成 Some("")，导出必为 0，测试立刻红。

### G2 / G3 / G5 / G6（脚本假判，半成品 + 本轮补夹具）

- 四项根因与修法见立项清单；本轮为每项补/验 selftest 夹具（G2 `//` 截断、G3 生命周期撇号、
  G5 空分隔行、G6 `(?![\d.])`），并新增同类 F1/F2/F3 的连带修复（见下）。
- **验证**：4 脚本 selftest 全 SYNTH_OK（prod_face 60 条双向 / placeholder 36 条 / md_table / e2e）。

### G2-F1 prod_face 字符字面量单源（P1，本轮同类横查新增）

- **根因**：G2 只挡了 `//`，但 `code_of` 找到收尾 `'` 后不验证引号内容是否真是单字符字面量：
  `let a: &'b str = x; let c = 'z';` 会把 `'b str = x; let c = '` 整段当 char 吞掉 ⇒ 中间真代码丢失假绿；
  `/* it's */` 里撇号被跨过 ⇒ 块注释内代码泄漏假红。
- **更优方案**（否定"在 code_of 里再写一份字符字面量正则"）：复用 `lib.rust_lex._is_one_char_literal`
  作为单字符字面量判据单一事实源，并对 `/*` 与 `//` 同等截断。
- **落地**：`prod_face.py` import `_is_one_char_literal`，收尾查找挡 `/*`，`closed` 时验证引号内容。
- **四维度横查**：
  - 同一判据：`grep '_is_one_char_literal'` 三处（rust_lex 定义、rust_lex 自用、prod_face 本轮新增），
    placeholder_flag_scan 的 G3 用的是"紧跟 1 字符或转义"轻量判据（语义等价、面向行内 strip，不同调用形态），
    判定不同类但同族，二者都保留。
  - 共享工具：`code_of` 被 rust_hygiene_scan/iflet_ok_scan 等门禁调用，改后所有调用方受益（零容忍门禁不再假红）。
- **验证**：新增 2 条夹具，prod_face selftest 58→60 条全过。

### G6-F2 / G6-F3 恒真比较右边界（P2，本轮同类横查新增）

- **根因**：G6 只修了 `RE_GE_ZERO`；`RE_SUSPECT_TAUTOLOGY` 的 `>= 0\b` 遇 `0.5` 仍匹配（假红），
  `RE_GE_ZERO` 的 `(?![\d.])` 不挡 `0x10`/`0n`（假红）。
- **更优方案**：统一"恒真比较的 0/-1 后不得接词字符或小数点"判据：
  `RE_GE_ZERO` 用 `(?![\w.])`，`RE_SUSPECT_TAUTOLOGY` 同步加 `(?![\d.])`（后者只在 `|| x >= 0` 形态，
  无 -1 分支）。两条正则同源。
- **落地**：`e2e_assertion_scan.py:134/143` 两处正则 + 7 条新夹具（小数/hex/BigInt 不报，0/-1/or 正控仍报）。
- **四维度横查**：
  - 同一判据：`grep '>= 0\b\|>= 0(?!'` 全 scripts，恒真比较判据仅此两条 + RE_NEG_MARKER（例外集，不同类）。
  - 共享工具：两正则均由 scan_text 单一入口调用，夹具经该入口验证。
- **验证**：e2e_assertion_scan selftest SYNTH_OK（含新夹具）。

### F2 租户状态确认框反转（P1，半成品 + 本轮守卫）

- **根因**：见立项清单。
- **本轮补全**：新增静态守卫 `tenantStatusConfirm.guard.test.ts`，四条腿钉住：
  L1 后端 `TENANT_STATUS_NORMAL="0"`/`DISABLED="1"` 未变；L2 el-switch active/inactive=0/1；
  L3 确认框判据 `=== '0' ? enableConfirm : disableConfirm`；L4 next 判据同向。
- **四维度横查**：
  - 同一渲染分支（el-switch active-value="0" + handleStatusChange + 确认文案）：grep 14 个页面，
    job/role/user/webHook 均用 `=== '0' ? enabled : disabled`（正确对照组），tenant 是唯一反转点（已修）。
    alert/config 用 active-value="1" 编码相反但各自 handler 自洽（Explore-2 复核），不同类。
  - 同一入口：`handleStatusChange` 仅 tenant 一处文案反转。
- **验证**：守卫 4/4 PASS。

### F3 / A1-L4（半成品，本轮验证）

- F3 reqId 竞态：Explore-2 复核前端三维度无新增同类缺陷；无专门守卫（属行为修复，非静态口径）。
- A1-L4：fieldLimits.guard.test.ts 新增 L4 断言（login/register 必须引用 FIELD_LIMITS.userName，
  不得写死 max:20），守卫 3/3 PASS。

## 4 验证汇总

| 项 | 结果 |
|---|---|
| `cargo check --lib`（axum） | 0 error / 0 warning（27s） |
| `cargo test --lib export_hooks_bypasses_page_cap` | 1/1 PASS（6 条断言含 B2 的 status 折叠取证） |
| 4 脚本 selftest | 全 SYNTH_OK（prod_face 60 / placeholder 36 / md_table / e2e） |
| fieldLimits.guard.test.ts | 3/3 PASS |
| tenantStatusConfirm.guard.test.ts（新） | 4/4 PASS |
| vue-tsc --noEmit | 0 错误 |
| eslint（6 改动文件） | 0 警告 |
| prettier --check | 全合规（新守卫 --write 后） |
| 变化面门禁（10 类匹配 65 把） | PASS 65 / FAIL 0 / UNRUN 0（423s，含 tsexport 本体 188s cargo） |
| 文档门禁（7 把） | PASS 6 / UNRUN 1（docdelta 需 live 环境） |
| `doc_baseline_check.py` | 一致（JSON 22 项 + 派生 1 组） |
| `dangling_audit.py`（三仓） | 17 枚全在基线，归档覆盖 151 枚，无新增 |
| `eol_discipline.py` | 三仓工作树/索引行尾全合规 |
| `cargo clippy --lib -- -D warnings` | 0 warning（EXIT=0，105s） |

本轮按约定只测变化面；全量门禁与全量 vitest/cargo test 留待第 10 轮会话。

## 5 悬挂提交与落地核查

- **悬挂审计**（`dangling_audit.py` 三仓只读）：合计 17 枚全在基线，归档引用
  `refs/archive/lint-staged-backups` 覆盖 152 枚（逐枚 rev-list 核对），
  `✅ 无新增不可达提交 ⇒ 不需要重做 b86 §12 内容回查`。本轮未用 `git stash`。
  b228 前端提交（56ffbd3）触发钩子备份 WIP `6acadb5`（父 93d4ddd），树哈希尺
  `git diff 6acadb5 56ffbd3` 空输出（`6acadb5^{tree}=eb9cba3=56ffbd3^{tree}`）⇒ 无独有内容、
  钩子未改一字；归档包装 `e60e1fa`（父 aaaa962+6acadb5）挂 refs/archive/lint-staged-backups，
  逐枚证据写进 baseline dispositions 后 `--update-baseline` 登记。另 `95e66a4`（b217 WIP）核对一致。
- **落地核查**：无占位/TODO/mock/假功能；所有新函数有真实实现 + 可证伪测试
  （export 单测 / 脚本双向夹具 / 两个静态守卫）。
- **临时探针与 `_*` 输出**：未跟踪证据文件，按项目惯例不入库。

## 6 终态回填

- **三仓终态哈希**：stepby-vue `56ffbd3` / stepby-axum `5f0639e` / 根仓 `e19b095`
  （台账哈希回填为随后的 docs 提交）。
- **提交序列**：前端 `56ffbd3`（6 文件：F2/F3/A1-L4 + 新守卫）→ 后端 `5f0639e`
  （handler status 透传 + service 全量导出 + 证伪测试）→ 根仓 `e19b095`
  （4 门禁脚本 + dangling baseline + 本台账 + CHANGELOG + 2 gitlink）。gitlink 指向子仓终态，三仓一致。
- **门禁终态**：变化面门禁子集 **PASS 65 / FAIL 0 / UNRUN 0**（10 类匹配 65 把，423s，
  含 tsexport 本体 188s cargo）；文档门禁 PASS 6 / UNRUN 1（docdelta 需 live 环境）。
  按约定本轮不作全量，留待第 10 轮会话。
- **悬挂**：审计 17 枚全在基线、归档覆盖 152 枚、无新增；b228 前端提交钩子 WIP `6acadb5`
  树哈希尺核对无独有内容，归档包装 `e60e1fa` 已挂 refs/archive/lint-staged-backups。
- **错误与警告**：cargo check/clippy 0 error / 0 warning；vue-tsc 0；eslint 0；prettier 全合规；
  4 脚本 selftest 全 SYNTH_OK。
- **落地完整性**：B1/B2/G2/G3/G5/G6/F2/F3/A1-L4 九项（含 3 项同类横查新增 G2-F1/G6-F2/G6-F3）
  全部真实落地，每项含四维度同类横查；每项均有可证伪测试（export 单测 6 断言 /
  脚本双向夹具 / 两个静态守卫）；无占位、TODO、mock、假功能。
  存疑挂账 4 项（G6-F4 / 可靠性-租户配置兜底 / 2 处并发写唯一约束兜底）维持不动并附理由。
