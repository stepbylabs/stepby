# 质量批次 b213 台账（2026-11-20）— 列偏好 label 第六族根治 + 三把门禁潜伏盲区收口

## 0 起点与三路深审裁决总览

- **起点**：b212 收口态（根仓 `cc96fca` / axum `9b60c02` / vue `663818e`），三仓 tracked 干净、
  门禁 111 把、悬挂 16 枚无新增。无预设遗留任务（`TaskList` 空）。
- **本轮新增铁律**：福哥明示「**每一项**修复完成后都要立即做横向检查 + 同类排查，
  发现同类问题一并修复」。已固化进 `.workbuddy/memory/MEMORY.md`——粒度从"每批台账一节"
  收紧为"每项落地即触发四维度检索 + 连带判定"。本台账每项 §x.4 均为该项落地后的横查记录。
- **三路深审**（并行，主审逐条回码 + 可运行探针取证 + 变异实证后才立项）：

| 方向 | agent 报候选 | 主审裁决 |
|---|---|---|
| 后端 | 0 P0/P1（8 方向防护到位）+ 1 存疑 | 0 立项（存疑见 §5） |
| 前端 | 1 P1（role 列偏好 label 冻结·对象形态第六族） | 1 项 P1 立项 |
| 门禁 | 4 P1（pg/assertscan/placeholder/js_comment）+ 2 存疑 | 3 项立项（js_comment 存疑见 §5） |

- **立项总计**：4 项（前端 F1 + 门禁 G1/G2/G3）。

## 1 前端 P1：role 列显隐面板列名 i18n 冻结（对象形态第六族，b208 守卫双重盲区）

### 1.1 缺陷与触发链
`system/role/index.vue` 的 `columns = ref<Record<string, TableShowColumns>>({
roleName: { label: t('role.column.roleName'), visible: true }, …})` 在 setup 期把 `t()`
求值为字符串快照；`setLanguage` 只改 `i18n.global.locale.value`，`AppMain` 的 keep-alive
`:key="route.path"` 不含 locale ⇒ Role 组件不重挂载 ⇒ 切语言后表头翻译了，RightToolbar
列显隐下拉里的列名永久停旧语言。确定性复现，非时序竞态。

### 1.2 根因与同类实证
同款对象形态 `ref({label:t()})` 共 **5 页**：user/logininfor/operlog/task 已接
`useTableColumns({labels})` + `bind*Labels(columns)` 补偿（label 随 locale 重建），
**role 漏接**。b208 守卫 `i18nOptionLabel.guard` 两处盲区让它逃过：
① `decl` 正则只在 `[` 处收尾，不认对象容器 `{`；
② `ref<Type>(…)` 的 `<[^>]*>` 在嵌套泛型 `Record<string, TableShowColumns>` 的首个 `>`
处断裂。
主审用临时扫描脚本（扩展判据）扫全树得 5 页精确清单，再逐页 grep `bind*Labels` 确认 4 修 1 漏。

### 1.3 更优解对比
- **方案 A（采纳）**：role 接 `useTableColumns({labels: ROLE_COLUMN_LABELS})` + `bindRoleLabels(columns)`，
  并用 `visibleKeys` watch + `columnsVisibleSig` watch 替换 `columnPrefs.applyTo/watchColumns`
  （与 logininfor/operlog 完全同构，单一持久化源，保留 `columnPrefs` 做 saved/save glue）。
- 方案 B（否）：role 局部 `watch(locale, …)` 改 label——复制机制，守卫难通用化，重蹈"修一处不是修一类"。
- 方案 C（否）：扩展 `useColumnPreferences` 加 labels 工厂——改共享 composable，调用面更广、收益不更高。

### 1.4 同类横向检索（每项落地即触发，四维度）
| 维度 | 检索键 | 命中点与逐点判定 |
|---|---|---|
| ①同判据副本 | 对象形态 `ref<Record<string,…>>({…label:t()})` | 全树扫描 5 页（user/logininfor/operlog/task/role）；前 4 已补偿，role 本项修复。守卫正则两盲区同步扩展。 |
| ②同入口 | `useTableColumns({labels})` 调用方 | 5 页统一；role 由"只有 useColumnPreferences"改为与余 4 页同构。 |
| ③同渲染分支 | RightToolbar 列显隐面板 label 来源 | 5 页同构；role 唯一漏补偿。 |
| ④共享工具调用方 | `useColumnPreferences` / `useTableColumns` 全部调用方 | role 改后仍用 columnPrefs.saved/save；两 composable 单测 10/10 绿；vue-tsc 0。 |

**连带修复清单**：role 生产接线 + 守卫扩展（对象形态 + 嵌套泛型 + 补偿识别）+ 守卫合成夹具扩容。
无"同缺陷未修"条目。

### 1.5 可证伪与验证
- 守卫 `i18nOptionLabel.guard.test.ts` 扩容到 7 例（原 5 + 对象形态坏形状 + 补偿好形状/负控）。
  变异实证（临时脚本，已清理）：role 原文摘掉 `bindRoleLabels(columns)` ⇒ 守卫从 0 命中
  精确变为 `columns ×5`，还原绿。
- vue-tsc 0；role 相关单测 13/13；i18n 守卫全套 16/16；prettier/eslint 0。

## 2 门禁 P1：pg_placeholder S1/S2/S3 邻近文本洗绿（可运行假绿）

- **缺陷**：`pg_placeholder_scan.py::classify` 的 S1 判 `head`（调用前 400 字）、S3 判 `wide`
  （前 1500 字裸文本）含 `sql_dialect::stmt` / `DatabaseBackend::Postgres`。一句
  `// 参见 common::sql_dialect::stmt` 注释、或 `/* DatabaseBackend::Postgres */` 块注释，
  即可把裸 `?` SQL 洗绿。probe2/3 实测：同一裸 `?` 调用仅因邻近注释不同，一处报红一处静默绿。
- **更优解（采纳）**：新增 `mask_code_noise(text)`——把字符串字面量、`//`、`/* */`（含跨行）、
  `r#"…"#` 替换为等长空格（保偏移），所有方言声明判据在掩码视图上做：
  S1 只认调用实参内 `sql_dialect::stmt`（删 head 邻近）；S2 保留有限邻近窗但改在掩码视图搜
  `ph(`（s2_ph_closure 的 SQL 由上游 format!+ph 拼出，删窗会误伤合法形态）；S3 在掩码 wide 上
  搜方言 match arm（真树唯一 S3 在 `ai/service.rs:87` 的 `DbBackend::MySql` 分支，同 match 内有
  真 `DbBackend::Postgres` arm，掩码后仍合规）。
- **同类横向检索（四维度）**：①同判据副本——`pg_placeholder_scan.py` 内 `string_spans`（只定位
  `?`，不参与方言声明判定，不同用途）；②同入口——S1/S2/S3 三形态统一走 `mask_code_noise`；
  ③同渲染分支——n/a（脚本）；④共享工具调用方——掩码函数仅本脚本内 3 处判据消费，全覆盖。
  `config_parity_scan.py::mask_comments_and_strings` 是同类正确范本（b207 F3，已处理 `/* */`），非缺陷。
- **证伪**：selftest 从 7 组扩到 11 组（新增 4 条注释/无关调用洗绿反例，均 expect=1）；
  修复前 probe2 洗绿形态判 S1/S3、修复后全部变 `None`（违规）；probe3 门禁从只报
  `pure_naked.rs` 变为同时报 `near_helper_comment.rs`。真树违规仍 0（不误伤）。

## 3 门禁 P1：e2e_assertion code_only 半用（注释造假绿/假红）

- **缺陷**：`e2e_assertion_scan.py::scan_text` 的 `code_only`（剥注释视图）此前**只**喂给
  `neg_names`，其余 record/check 判据仍打原始 `text` ⇒ 注释藏 `true` 造假绿
  （`record(1,'t', true /* keep */, 'd')` 漏报）、注释里的 `|| true`/`record(…true…)`/`>= 0`
  造假红。probe5/6/7 五组实测。
- **更优解（采纳）**：判据一律走 `code_text`/`code_lines`（剥注释保行，行号与原文对齐），
  报告 snippet 仍取原文。保留"纯注释行跳过"作双保险——真树 `deep-e2e.mjs` 有 5 处
  文档注释行因未闭合跨行模板串在 code 视图残留（以 `//`/`*` 开头），跳过避免假红。
  `code_lines` 按原始 `lines` 数补齐防末尾越界。
- **同类横向检索（四维度）**：①同判据副本——`e2e_flag_discipline.py:190-195` 把 R3 dispatch
  全程在 `code_view` 上跑，是正确反例（与修复后口径一致），非缺陷；②同入口——record/check/
  catch/pw-pseudo/readout 五族判据统一切 code 视图；③同渲染分支——n/a；④共享工具——
  `strip_js_comments_keep_lines`（lib/js_comment.py）两调用方（assertscan/flagdisc）口径现已一致。
- **证伪**：修复后 probe6 `record_lit_true_comment_hide` 从 `[]` 变命中（假绿消除）、
  `comment_ge_fp`/probe7 `trailing_comment_or_true`/`inline_comment_first` 从命中变 `[]`（假红消除）。
  selftest 全过、真树 assertscan 2/2 PASS（无新增假红）。

## 4 门禁 P1：placeholder_flag 代码面不认块注释（假红）

- **缺陷**：`placeholder_flag_scan.py::strip_comment_line` 只认 `//`，等价 `/* is_x: true, */`
  整类逃过代码面剥离，被 R1/R2 当生产注册点 ⇒ 假红。与 b212 刚加的注释面
  `extract_comment_text`（已认 `/* */`）口径不一致。probe1 实测跨行/单行块注释各造假红一处。
- **更优解（采纳）**：`strip_comment_line(line, in_block=False)` 增跨行块注释状态机，
  返回 `(code, in_block_next)`，`scan_text` 逐行接续；与 `extract_comment_text` 共用 Rust 词法口径
  （`//`/`/* */` 一视同仁，字符串内不算注释）。
- **同类横向检索（四维度）**：①同判据副本——`config_parity_scan.py::mask_comments_and_strings`
  （b207 F3，已处理 `/* */`）、`dialect_audit.py:140-153`（同时处理 `//` 与 `/* */`）均为正确范本，
  非缺陷；②同入口——代码面/注释面两口径现已统一；③n/a；④共享工具——本函数唯一生产调用点
  `scan_text:225` 已改带状态调用。
- **证伪**：selftest 从 25 条扩到 28 条（新增 ⑥b 跨行块注释 / ⑥c 单行块注释不触发、
  ⑥d 块注释闭合后真实代码仍被抓的活性正控）；修复前 probe1 假红 2 处、修复后 `hits: []`。

## 5 判定不落地 / 挂账（逐条回码取证）

- **后端 1 存疑**：操作日志批量删除（`sys_oper_log_service.rs:484-547`）锚点段在事务外算、
  跨调用删除无互斥闸，理论上两次范围重叠并发可踩破"段内无幸存行"前提。无确定性复现脚本、
  危害需特定时序，不列 P0/P1。建议未来若立项：按 `tenant_scope` 粒度加 `with_write_guard`
  （与 b129/b204 同构，可证伪）。本轮不动。
- **门禁 1 存疑（js_comment 正则引号卡死）**：`lib/js_comment.py` 不认 JS 正则字面量 `/…/`，
  同行 `/a"b/; // findIndex()` 里 `"` 卡死引号态，行尾注释剥不掉 ⇒ 恒真断言假绿（probe4/8）。
  本轮做了**低风险修法取证**（行尾未闭合单/双引号清空、反引号保留跨行）：能过全部现有夹具，
  但只能修跨行污染、**修不了同行形态**（端到端 probe4 修复前后均 `{}` 假绿）；完整词法器是
  b207 F1 已因真树假红回退过的高风险路线。判定：真树 0 受害（排除 node_modules 后 0 处带引号
  正则字面量 + 行尾 findIndex 注释组合）+ 低风险修法无效 + 词法器回退史 ⇒ **挂账存疑**，
  不构成 G2 漏修（G2 修的是判据视图选择，本项是视图生成器的独立历史隐患）。
- 门禁其余存疑（pg_placeholder prod_view cfg(test) 截断、assertscan `(true)`/`!!true` 判据边界）
  沿用 b207/b213 裁定，无新反例，不动。

## 6 验证（变化面 + 共享工具级联）

| 判据 | 读数 |
|---|---|
| i18n 守卫全套（含扩容） | 16/16 PASS |
| role 相关单测 + 两 composable 单测 | 13/13 PASS |
| pg_placeholder selftest | 11 组双向 PASS，真树违规 0 |
| assertscan selftest + 真树门禁 | SYNTH_OK + 2/2 PASS |
| placeholder_flag selftest | 28 条双向 PASS，真树违规 0 |
| 变异实证（守卫补偿 / 三门禁探针） | 各精确变红、还原绿 |
| vue-tsc / eslint / prettier | 全 EXIT=0 |
| **全量 vitest（改静态守卫刀口，按铁律第 4 维跑级联）** | **297 文件/2860 测试全绿**（基线 297/2858，新增 2 例） |
| 门禁电池（111 把） | PASS 104 / FAIL 0 / UNRUN 7（环境缺位，与 b212 基线同一批，无真红） |

**浏览器断面**：前端仅组件接线 + 静态守卫，无页面结构变化，属 b204 断面不重跑。

## 7 提交与门禁数（终态）

- **提交**：vue `85143e6`（role 接线 + 守卫扩容，2 文件，lint-staged 后守卫 7/7 复验）/
  根仓 `9f7703c`（3 门禁脚本 + 台账 + 悬挂基线 + gitlink）；axum 本轮无改动，gitlink 保持 `9b60c02`。
- **门禁数**：run-gates 111 把不变（本轮修的是既有门禁脚本内部判据，未新增门禁）。
- **悬挂提交**：vue lint-staged WIP `f15b1ff` 经树哈希尺定性（tree=8711e598 = HEAD 85143e6^{tree}，
  diff 空、无独有内容），归档包装 `f7c5869`（父 c656386+f15b1ff）并入
  `refs/archive/lint-staged-backups`；dispositions 160→161、archived 139→140，悬挂回 16 枚、
  审计 `✅ 无新增不可达提交`。
- **三仓 tracked 干净**：根仓 `9f7703c` / axum `9b60c02` / vue `85143e6`；gitlink 一致；无 stash。
  历史 `_b*.stdout` 过程日志未跟踪、按惯例不提交。
