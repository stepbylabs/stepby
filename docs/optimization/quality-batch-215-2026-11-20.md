# 质量批次 b215 台账（2026-11-20）— 门禁词法第五份副本收口 + raw 跨行双态 + 图表暗黑主题族

## 0 起点与三路深审裁决总览

- **起点**：b214 收口态（根仓 `a411e37` / axum `9b60c02` / vue `85143e6`），三仓 tracked 干净、
  门禁 111 把（基线 PASS 104 / FAIL 0 / UNRUN 7，无真红）、悬挂 16 枚全在基线、TaskList 空。
- **本轮铁律执行**：福哥 2026-11-20 再强调"每一项修复完成后立即横查 + 同类排查，发现同类一并修"。
  本台账每项 §x.4 均为该项落地后立即触发的四维度检索记录；横查过程中**又发现 agent 未报的
  2 个同类点**（G3 代码面 raw 续行假红、G4 两脚本共享 code_of 的口径漂移），均一并修复。
- **三路深审**（并行，主审逐条回码 + 13 个可运行探针复现后裁决）：

| 方向 | agent 报候选 | 主审裁决 |
|---|---|---|
| 后端 | 0 P0/P1 + 1 存疑（fail_closed_guard 采集面漏 scim_group_service） | 1 项加固（B1） |
| 前端 | 0 P0/P1 + 1 族 P2（ECharts 暗黑主题适配遗漏 2 文件） | 1 族立项（F1，2 文件） |
| 门禁 | 4 P1（均可运行复现的假绿/假红） | 4 项全立项（G1-G4） |

- **立项总计**：门禁 4 项（G1-G4）+ 横查连带 1 处（G3 代码面，合并入 G3）+ 前端 1 族 2 文件（F1）+ 后端 1 加固（B1）。

## 1 G1：config_parity 手写 Rust 词法第五份副本（嵌套注释假绿）

### 1.1 可运行复现
- `mask_comments_and_strings`（`:120`）块注释遇首个 `*/` 即停，不认 Rust 嵌套 `/* /* */ */`。
  合成 `Settings{ scim: ScimConfig }` + `ScimConfig` 内含 `/* 外层 /* 内层 */ 这里有个 } */` 时，
  内层闭合后的 `}` 残留到代码视图，被 `split_structs`（`:212`）当结构体闭合 ⇒ 后续字段整段漏。
  probe_cfgparity_gate 实测：当前判据 `code keys: [] / violations: [] ⇒ PASS(假绿)`，
  rust_lex 单源 `code keys: ['scim.base_dn','scim.enabled'] / violations: ['scim'] ⇒ FAIL`。
- 真树 settings.rs 已有 1 处嵌套块注释（峰值深度 2），只是恰好内层 `*/` 后无 `}`，属潜伏待爆。

### 1.2 更优解对比
- **方案 A（采纳）**：删除本地手写掩码，`mask_comments_and_strings` 委托 `lib.rust_lex`：
  `mask_strings=True` → `rust_mask_noise`，`False` → `"\n".join(rust_code_lines)`。
  这是 b214 为 prod_face/pg_placeholder/placeholder/dialect 四把门禁选定的单一源，本文件是漏收口
  的第 5 份。
- 方案 B（否）：本地加嵌套 depth——第 6 份实现，继续漂移，重蹈本次根因。
- 方案 C（否）：正则近似——嵌套/raw/字符字面量处理不了。

### 1.3 落地 + 语义等价验证（b214 D6 教训）
- 落地前先做门禁级对拍：monkeypatch 委托后真树 `gate()` RC=0 零漂移（结构体 30 / 代码键 147 /
  模板键 130），合成反例转 FAIL。逐行 diff 显示 3166 行差异，但以门禁结论为准（b214 实证
  "只看逐行 diff 会误判共享词法替换"）。
- 落地后 `--selftest` 44 合成 + 5 真实正控全过，`--gate` 真树零漂移。
- selftest 新增 ①d：嵌套块注释内的 `}` 不得截断 struct 体（`f3_nested_fields == {enabled, base_dn}`）。

### 1.4 同类横向检索（落地即触发）
| 维度 | 检索键 | 命中点与逐点判定 |
|---|---|---|
| ①同判据副本 | 手写 Rust 块注释掩码（遇首 `*/` 即停） | grep 全仓脚本：config_parity（本项修，委托 rust_lex）；prod_face.code_of / placeholder.strip_comment_line（单行词法、raw 跨行另案 G3/G4，非块注释嵌套同类）；pg_placeholder/dialect 已在 b214 收口。 |
| ②同入口 | mask_comments_and_strings 调用方 | 2 处：`split_structs:212`（mask=True）/ `struct_fields:376`（mask=False），均随委托自动覆盖；两调用点的 selftest 全过。 |
| ③同渲染分支 | n/a（脚本） | — |
| ④共享工具调用方 | lib.rust_lex 新增第 5 个调用方 | rust_lex selftest 7 夹具 + 嵌套深度活性全过；新增调用方不改原语行为。 |

**连带修复清单**：config_parity 1 函数 + import + selftest ①d。无其它同缺陷未修。

## 2 G2：e2e_assertion 跨行模板假红（b214 单行引号状态漏收口）

### 2.1 可运行复现
- b214 新增的 `_pos_in_string(line, pos)` 逐行重起 quote="" 状态。JS/TS 模板反引号可跨行
  （`lib/js_comment.py` 已按 b212 正确跨行保留内容），多行模板第二行上的 `record(...,true)` /
  `check(...,true)` 文档示例，行首状态必为"不在串内" ⇒ 被当 literal-true 假红。
  probe_e2e_multiline 实测：`_pos_in_string(单行, 行内偏移)=False`、scan_text 报 literal-true；
  probe_e2e_fix 对拍：全文+绝对偏移 `=True`（正确）。

### 2.2 更优解对比
- **方案 A（采纳）**：两处调用（record `:531` / check `:568`）改为
  `_pos_in_string(code_text, line_base + hit.start())`——`code_text` 即已剥注释的全文，`line_base`
  两处都已算好，零新增状态、无 API 变更。函数 docstring 同步改为"全文 + 绝对偏移"契约。
- 方案 B（否）：逐行传"上一行末 quote 状态"——多一层状态传递，且与 js_comment 全文口径不一致。
- 方案 C（否）：正则近似跳过反引号——跨行插值会误判。

### 2.3 落地 + 验证
- selftest 新增独立 5 行夹具：跨行模板第 2/3 行的 record/check 文档不得报，第 5 行真判据必须报
  （`multi_lt == [5]`）。`--selftest` SYNTH_OK（literal-true 4 / check 3 / 跨行模板 0 假红）。
- 真树 `--strict --baseline e2e-assertion-baseline.json`：EXIT=0、0 处、对账基线 0→当前 0（+0）。

### 2.4 同类横向检索
| 维度 | 检索键 | 命中点与逐点判定 |
|---|---|---|
| ①同判据副本 | `_pos_in_string` 字符串内判定 | 唯一函数（本项修为全文口径）；无第二份。 |
| ②同入口 | call 点 | 2 处（record / check 族），均改全文+绝对偏移。 |
| ③同渲染分支 | n/a（脚本） | — |
| ④共享工具调用方 | lib.js_comment 跨行口径 | js_comment b212 已正确跨行；本调用点此前未跟上，现对齐，无需改 js_comment。 |

**连带修复清单**：e2e_assertion_scan.py 1 函数签名/docstring + 2 调用点 + selftest 夹具。

## 3 G3：placeholder_flag raw 串跨行状态丢失（注释面假绿 + 代码面假红双修）

### 3.1 可运行复现
- **注释面（agent 报，假绿）**：`comment_text_per_line:145` 只对块注释 depth 做跨行传递，
  raw 串 `r#"…"#` 只单行处理：跨行 raw 首行未闭合即 break，不记状态；闭合行的孤立 `"` 被当
  普通字符串起始吞掉整行 ⇒ 行尾真自曝注释 `// 当前无实现，写死为 false` 进不了 comments ⇒
  R3 假绿。probe_flag_raw2 活体对照：同行闭合命中 R3、跨行闭合消失。
- **代码面（横查新发现，agent 未报，假红）**：`strip_comment_line:95` 同根——raw 续行里的
  `let is_feature = false;` 被当真代码 ⇒ R1 假红。合成实测命中 `(3, 'R1', ...)`。

### 3.2 更优解对比
- **方案 A（采纳）**：两侧各加可选 `state` 参数（单元素 list 携带 raw hash 数，-1=不在 raw 内），
  由 scan_text 逐行推进。注释面闭合行先找 `"#*`，闭合前不采集、闭合后 `//` 照常采集；
  代码面闭合前整行不进代码面、输出 `r<str>` 哨兵。不传 state 时退化为旧单行行为，selftest/外部兼容。
- 方案 B（否）：委托 rust_lex——它只提供 code/mask 视图，不提供"逐行注释文本"，无法直接复用。
- 方案 C（否）：正则近似——raw 跨行/嵌套 hash 处理不了。

### 3.3 落地 + 验证
- 注释面 ④g（跨行 raw 闭合行注释必须命中 R3）/ ④h（无注释正控）；
  代码面 ④i（raw 续行能力位不得报 R1）/ ④j（闭合后真能力位仍报 R1 正控）。
- `--selftest` 35 条双向全过，`--gate` 采集面 435 文件、0 处违规、未命中豁免 0。
- 变异实证（注入 HEAD 原始函数）：注释面旧实现 comments 全空、R3 hits=[]（假绿复现）；
  代码面旧实现 raw 续行命中 R1（假红复现）。新实现两侧均正确。

### 3.4 同类横向检索
| 维度 | 检索键 | 命中点与逐点判定 |
|---|---|---|
| ①同判据副本 | raw 串词法（跨行状态） | 注释面 comment_text_per_line（修）+ 代码面 strip_comment_line（横查发现，一并修）；js_comment 是 JS 词法无 `#` hash 形态，非同类。 |
| ②同入口 | scan_text 逐行调用 | 2 处（注释面缓存 + 代码面循环），均传同一跨行状态推进。 |
| ③同渲染分支 | n/a（脚本） | — |
| ④共享工具调用方 | strip_comment_line 全部调用方 | 唯一调用方 scan_text:264（已接线）；selftest 兼容路径（不传 state）不变。 |

**连带修复清单**：comment_text_per_line + strip_comment_line 两函数 + scan_text 接线 + 4 条 selftest 夹具。

## 4 G4：prod_face.code_of 跨行 raw 续行假红（双脚本共享刀口漂移）

### 4.1 可运行复现
- `code_of`（prod_face:399）是单行词法，raw 串 `r#"…"#` 跨行时续行落在生产面内：
  `rust_hygiene_scan` 的 SPAWN_RX/PATTERNS 把 raw 续行里的文档示例
  `tokio::spawn(async { risky() })` 当真无守卫 spawn（probe_codeof_hygiene 实测 spawn_unguarded 假红）；
  `iflet_ok_scan` 同根，raw 续行的 `if let Ok(x) = f().await { }` 被当真语句头（合成 L3 假红）。

### 4.2 更优解对比（b214 D6 教训先行）
- **方案 A（采纳）**：给 code_of 加可选 `state` 参数（同 G3），两个脚本在每个 scan_text 开头
  一次按行推进产出唯一 `codes` 列表，循环内所有 `code_of(raw)`/`code_of(x)` 改用 `codes[idx]`/`codes[j]`。
  `masked_spans` 同样接线。不传 state 时兼容。落地前逐行 diff：不传 state 的真树 523 文件
  **0 差异**（兼容路径语义等价）；若直接换成 rust_code_lines 则 10 行差异会引入假红（b214 D6 同型），故否掉。
- 方案 B（否）：两脚本直接消费 `rust_code_lines`——逐行 diff 显示 code_of 识别的字符串内注释
  （`// 注释里写了...` 在字符串里）在 rust_code_lines 里被保留为文本 ⇒ 假红，与 b214 D6 同型。
- 方案 C（否）：各脚本内联 raw 状态——第 N 份实现，继续漂移。

### 4.3 落地 + 验证
- code_of 加 state + raw 分支跨行更新；rust_hygiene_scan 3 处循环 + masked_spans 接线 codes；
  iflet_ok_scan 主判据接线 codes。两脚本无 state 传参的辅助函数（iflet 的 _block_is_loud 等）
  保持兼容（签名可选），其假绿方向无 victim，挂账。
- selftest 各 +2 条：raw 续行 spawn / if-let 文档不得报，正控真 spawn / 真 if-let 仍须报。
  HYG_SYNTH_OK 29 条、IFLET_SYNTH_OK 21 条、PRODFACE_SYNTH_OK 49+7 全过。
- 真树：rust_hygiene EXIT=0、iflet 0 站点（与基线一致，零影响）。
- 变异实证（注入 HEAD 旧 code_of 到两脚本命名空间）：raw 续行 spawn 报 spawn_unguarded、
  if-let 报 L3 站点（假红复现）；新实现均 0。

### 4.4 同类横向检索
| 维度 | 检索键 | 命中点与逐点判定 |
|---|---|---|
| ①同判据副本 | code_of 逐行词法 | 唯一函数（本项修）；其调用方全在两脚本，已统一 codes 视图。 |
| ②同入口 | 两脚本 scan_text + masked_spans | rust_hygiene 4 循环、iflet 主判据 1 循环，全部接线 codes；辅助函数兼容不传 state（无 victim 挂账）。 |
| ③同渲染分支 | n/a（脚本） | — |
| ④共享工具调用方 | code_of 全部调用方 | grep 全仓 8+ 处：rust_hygiene 4 处接线、iflet 主判据接线、iflet 辅助函数 3 处兼容路径、prod_face 内部 selftest 兼容——无一处因签名变化回归。 |

**连带修复清单**：prod_face.code_of + rust_hygiene_scan（scan_text + masked_spans）+ iflet_ok_scan（scan_text）+ 4 条 selftest。

## 5 F1：前端命令式 ECharts 暗黑主题适配（i18n 冻结的同渲染分支主题维度）

### 5.1 可运行复现 + 根因
- JobStatsPanel.vue:174 绕过 useChart 直接 `echarts.init`，option 用固定色文字（ECharts 默认深灰），
  watchEffect 仅读 locale（b211 修的）不读 isDark ⇒ 暗黑背景下文字不可读、切主题不重绘、
  且无 ResizeObserver。ChartCard.vue:69 解构 useChart 却漏 withDark、展示字段 watch 无 isDark。
- 对照已适配：server/index、CacheOverview、首页、reportBoard、useEchartsWidget 都用 withDark + isDark 重绘。
  i18nChartOption.guard 只校验 locale，对主题维度全盲——本族长期无守卫。

### 5.2 更优解对比
- **方案 A（采纳）**：在 useChart.ts 抽出顶层纯函数 `withDarkOption(option)`（withDark 本就不使用 chart
  参数，只依赖 getDarkOption(isDarkMode())），withDark 委托它；两组件 import 它注入暗色。
  主题变化重绘走 settingsStore.isDark（与 server/index 同单一源），JobStatsPanel watchEffect 加
  `void settingsStore?.isDark`，ChartCard 展示字段 watch 数组加 `settingsStore?.isDark`。
  这样不依赖 useChart 实例（不破坏 JobStatsPanelRace 的 echarts mock），纯函数测试桩无需 mock。
- 方案 B（否）：两组件各自硬编码暗色常量——与 useChart 的 getDarkOption 漂移，重蹈本族根因。
- 方案 C（否）：改用 useChart().withDark——需改写测试桩的实例获取方式（b211 级联陷阱），且 JobStatsPanel
  绕 open useChart 是本就存在的形态，强改面大。

### 5.3 落地 + 验证
- useChart.ts 新增导出 withDarkOption（withDark 委托）；JobStatsPanel/ChartCard 各接 withDarkOption + isDark 重绘。
- 测试桩（无 pinia）补 `vi.mock('@/store/modules/settings', () => ({ default: () => ({ isDark: false }) }))`，
  沿用全仓 15+ 文件的既有约定；chartCardFailure 的 useChart mock 用 `orig` 透传保留 withDarkOption 真实实现。
- 定向 vitest 56/56 全绿；useChart 共享工具级联 9 文件 81/81 全绿（含 7 个 mock useChart 的测试）。
- 新增守卫 `chartDarkMode.guard.test.ts`：**承诺面从真树派生**（所有含 echarts.init/getChart + setOption
  的生产文件，9 个站点），每个必须有 withDark/withDarkOption；5 条测试（采集面/真树/合成双向/
  逐站点差异/承诺面稳定性）全绿。变异实证：摘掉 ChartCard 的 withDarkOption → ②精确红并点名，已还原。

### 5.4 同类横向检索
| 维度 | 检索键 | 命中点与逐点判定 |
|---|---|---|
| ①同判据副本 | 命令式 setOption + 主题适配 | 全树 10 文件含 setOption：9 个 ECharts 站点（守卫承诺面全扫，均已适配）；RightPanel 的 setOptionValue 是 DOM input 事件（非 ECharts，判定非同类，守卫正确排除）。 |
| ②同入口 | withDark 注入通道 | useChart().withDark 的所有调用方（server/CacheOverview/首页/reportBoard/useEchartsWidget）本就适配；JobStatsPanel（裸 init）+ ChartCard（漏解构）本轮补齐。 |
| ③同渲染分支 | 主题/语言重绘 watch | server/index `watch([isDark, locale])`、useEchartsWidget 同形为参照；JobStatsPanel watchEffect、ChartCard 展示 watch 本轮补齐 isDark。 |
| ④共享工具调用方 | withDarkOption 新增（withDark 委托） | 7 个 mock useChart 的测试 + useChart.test +  Dashboard/audit/cache/report 各失败语义测试共 9 文件 81 例全跑，0 回归。 |

**连带修复清单**：useChart.ts（+withDarkOption、withDark 委托）、JobStatsPanel.vue、ChartCard.vue、
2 个测试桩补 settingsStore mock、chartFailure 的 useChart mock 透传、新增 chartDarkMode.guard.test.ts。

## 6 B1：fail_closed_guard SCIM 采集面漏 group 侧（后端加固）

- **性质**：当前运行行为正确（scim_group_service 已用 `map_err(...)?` 上抛 DB 错误 + 精确 tenant 谓词），
  属静态守卫盲区加固，非线上缺陷。用户要求"预先存在问题一并修复"，故立项。
- **修法**：`scim_external_id_uniqueness_must_not_swallow_db_error` 采集面从单文件扩为
  user + group 双文件，各断言无 `if let Ok(Some(other))` fail-open 裸放行 + 含 `TenantId.eq(` 正向锁。
- **横查判定**：两侧 tenant 谓词形状不同（user `Column::TenantId.eq(tenant_id)` / group
  `GroupCol::TenantId.eq(self.tenant_id)`），且各自已有按行严锁（scim_service:862 / scim_group:1616），
  这里只钉共同存在性避免形状分歧假红（首版写死 `self.tenant_id` 致 user 侧假红，已改为 `TenantId.eq(`）。
- **验证**：cargo test --lib 该守卫（结果见 §7）。

## 7 验证汇总

| 项 | 命令/证据 | 结果 |
|---|---|---|
| G1 | config_parity `--selftest` / `--gate` | 44+5 / 零漂移；变异 ①d 红 |
| G2 | e2e_assertion `--selftest` / `--strict --baseline` | SYNTH_OK / EXIT=0 0处 +0；变异全文判红 |
| G3 | placeholder `--selftest` / `--gate` | 35 条 / 0 处；双变异（假绿+假红）复现 |
| G4 | rust_hygiene / iflet / prod_face `--selftest` + 真树 | 29 / 21 / 49+7 / EXIT=0 0站点；双变异复现 |
| F1 | 定向 vitest / useChart 级联 / 守卫 | 56/56 / 81/81 / 5/5；守卫变异点名 |
| B1 | cargo test --lib scim_external_id_uniqueness... | 见下方终态回填 |
| 门禁电池 | `run-gates.py --quiet` | 见下方终态回填 |

## 8 终态回填

| 项 | 值 |
|---|---|
| 根仓修复提交 | `82e2d65`（6 脚本 + gitlink + 台账） |
| axum 子仓提交 | `b63e7bb`（fail_closed_guard SCIM 采集面扩 group） |
| vue 子仓提交 | `cb6eb15`（6 文件含新守卫 chartDarkMode.guard.test.ts） |
| 门禁电池 | PASS 105 / FAIL 0 / UNRUN 6（共 111，854s，无真红；基线 PASS104/FAIL0/UNRUN7，本轮多 1 把跑起来） |
| clippy / vue-tsc / eslint / prettier | 0 error / 0 warning（含新增守卫文件格式化后复验） |
| 文档守卫 | doc_heading / md_table / n_claim / doc_dup 4 项全过 |
| 悬挂审计 | 提交前 red=0；提交后见下方归档记录 |
| gitlink 一致性 | axum `b63e7bb` / vue `cb6eb15`，与子仓 HEAD 一致 |

### 8.1 悬挂提交核查
- 提交前 `dangling_audit.py --json`：red=0，悬挂集合全在既有基线（16 枚），无新增。
- 提交后审计发现 1 枚新增悬挂 `e84db90`（vue 子仓 lint-staged 在 cb6eb15 时产生的 WIP stash）。
  树哈希尺定性：`e84db90^{tree}=477d767` 与正式提交 `cb6eb15^{tree}=477d767` 整树逐字节相同、
  `git diff` 空输出，**无独有内容**——WIP 内容已完整着落在正式提交中。
- 归档：包装提交 `8f937c6`（父 = 上一归档 tip `f7c5869` + WIP `e84db90`，树 = HEAD `477d767`）
  并入 `refs/archive/lint-staged-backups`；baseline dispositions 161→162、archived 140→141。
  归档后重跑审计 `red=[]`，悬挂回 16 枚基线，无不可逆清理。
- 三仓 tracked 干净，gitlink 一致（axum b63e7bb / vue cb6eb15），无未合并的实质悬挂提交。
