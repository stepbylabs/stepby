# 质量批次 b219 台账（2026-11-20）— 共享词法单源化根治门禁假绿/假红 + 图表暗黑主题半接线收口

> **起点**：b218 完整收口（根仓 `5412845`，axum `7da814b` / vue `3f74bcc` gitlink 一致），
> 三仓 tracked 干净、无 stash、`git fsck --unreachable` 无悬挂提交。十轮全量断面在 b204 跑过（全绿），
> b205–b218 为增量轮；本轮 b219 增量轮（按用户约定只测变化面）。
>
> **方案分析纪律**：每项先确认根因真实（回码 + 可运行合成反例坐实），再判定修法是否为更优方案；
> 落地项带可证伪 selftest + 双向变异 + 真树对拍；每项落地即触发四维度同类横向检索并连带修复。

## 0 裁决总览

| 来源 | 项 | 裁决 |
|---|---|---|
| 门禁深审 | `code_of` 不剥块注释 → iflet 假绿（`/* http:// */` 吞 `{`）+ 假红（块内代码） | 真缺陷（可运行复现），单源化修法最优，已落地 |
| 门禁深审 | iflet 辅助函数漏传 raw/块 state → raw 续行 `} else {` 洗绿 | 真缺陷，codes 列表贯通单源，已落地 |
| 门禁深审 | `rust_hygiene` spawn body 用保留字符串的视图搜隔离关键字 → 字符串洗钱 | 真缺陷，改 `rust_mask_noise` 单源，已落地 |
| 前端深审 | frontendError / reportBoard 接了 `withDark` 但无 `isDark` 重绘通道 | 真缺陷（b215 漏网半接线），统一 watch 通道 + 守卫扩容，已落地 |
| 后端深审 | 报表数据集 SQL 跨租读（b217 P1 挂账） | 维持挂账：b183/186/206 三次裁决对平台侧仍成立；增量轮不动 SQL 执行链。已附"按 owner 分流 + 服务端注入 scope"两全方案供全量节点 |

## 1 门禁根因：共享词法 `code_of` 与单源 `rust_lex` 语义分裂（b214 单源化的遗漏断面）

### 1.1 根因（可运行合成反例坐实，全部亲验）

- `prod_face.code_of` 是 b193 起的**单行手写词法副本**：只剥行注释 `//`、保留字符串，
  raw 跨行靠 `state[0]` 逐行传。**没有块注释分支**，与 b214 建立的单一源 `lib.rust_lex`
  （块注释含嵌套 + 行注释 + raw + 字符字面量）语义分裂。
- 三处可运行反例（`python -c` 直接调 `iflet_ok_scan.scan_text`）：
  - **假绿**：`if let Ok(x) = f().await /* see http://docs */ {`
    —— 块注释里的 `//` 被当行注释起点，语句体的 `{` 在代码视图里消失，
    `_header_and_body_open` 认不出形状返回 `(None,None)` ⇒ 静默 Err 逃过零容忍门禁。
    修前 `GREEN=[]`，修后正确报第 2 行。
  - **假红**：`/* if let Ok(x) = f().await { … } */` 整段块注释代码
    —— 不剥块注释 ⇒ 被当生产判据。修前报第 2 行，修后 `[]`。
  - **假绿**：raw 续行里的文档示例 `} else {`（`_first_close` 辅助函数不传 raw state）
    —— 被当真 else 块 ⇒ 空 else 静默 Err 被洗绿。修前 `[]`，修后正确报第 2 行。

### 1.2 修法（更优方案判定）

- **单源化而非再写第四份词法**：`code_of` 的 `state` 从 `[raw_hashes]` 扩为
  `[raw_hashes, block_depth]`，加入块注释（含嵌套 `/* /* */ */`）跨行处理；块内字符不进
  代码面，深度由 state 跨行携带。**保留字符串字面量内容**的 b193 语义（分布类判据依赖它），
  仅块注释置空——不是直接换成 `rust_code_lines`（b214 D6 实证：整体替换会因字符/字符串
  语义差异引入真树假红）。
- **codes 列表一次推进、所有循环共用**（b215 G4 已确立原则，本次贯彻到底）：新增
  `prod_face.code_view(lines)` 作为全文唯一代码视图产出点——raw + 块注释态一次推进。
  `_shape_after_attr` / `close_of_block`（prod_face）与 `_header_and_body_open` /
  `_first_close` / `_block_is_loud`（iflet）以及 `masked_spans` / `brace_spans`（rust_hygiene）
  全部改为消费这一份 codes，不再各自从目标行重新起算（后者拿不到进入目标行时已累积的
  块注释深度，正是假红/假绿的口径漂移根因）。`codes=None` 时保留旧行为，兼容老调用与自检夹具。

### 1.3 逐项落地与验证

| 项 | 文件 | 验证 |
|---|---|---|
| `code_of` 扩块注释 state | `prod_face.py` | selftest 新增 5 夹具（块内 `//`/块内整段/跨行贯通/嵌套归零/不传 state 兼容），PRODFACE_SYNTH_OK 54 条 |
| `code_view` 单源产出点 | `prod_face.py` | 新增函数，prod_spans 内部改用 |
| iflet 三辅助函数贯通 codes | `iflet_ok_scan.py` | selftest 新增 3 反例（假绿/假红/raw else），IFLET_SYNTH_OK 26 条；真树 `Err 静默折叠 = 0`（与基线一致，无漂移） |
| spawn body 字符串掩码 | `rust_hygiene_scan.py` | `body` 改用 `rust_mask_noise`，`brace_spans`/`masked_spans`/N+1 计数改用 codes；selftest 新增 2 夹具，HYG_SYNTH_OK 31 条 |
| 真树对拍 | — | rusthyg `open 305 / qualified 50`，与修前基线 `diff` 逐字节一致（exit 0） |
| 变化面门禁 | — | `prodsynth/hygsynth/ifletsynth/hygqualified/rusthyg/iflet` 6/6 PASS |

## 2 前端 P2：命令式图表暗黑主题"接了配置没接重绘"半接线（b215 漏网）

- **根因**：`withDark(chart, option)` 的暗色配置在 `setOption` 那一刻求值成字符串快照写进
  option，ECharts 非响应式。两页接了 `withDark` 但重绘通道只挂 `locale` 或干脆没有：
  - `monitor/frontendError/index.vue`：`watch(locale, …)` 只有语言，无 `settingsStore.isDark`；
  - `tool/reportBoard/index.vue`：`buildOption` 的 `textColor=readCssVar('--el-text-color-primary')`
    主题敏感，但整页无任何 `watch`，切主题后标题/坐标轴配色卡旧值。
- **修法（更优方案判定）**：纳入与 server/index、views/index、CacheOverview 同口径的
  `[isDark, locale]` 单一重绘通道。两页 `renderCharts/renderDailyChart` 只读内存数据
  （stats / dataMap），切主题复用即可、不重新取数。frontendError 用
  `watch([() => settingsStore.isDark, locale], …)`，reportBoard 用 `watch(() => settingsStore.isDark, …)`
  （option 内无 `t()` 快照，仅需主题维度）。
- **守卫扩容（同类一并修）**：`chartDarkMode.guard.test.ts` 原判据只验 `withDark` **存在**
  ⇒ 半接线恒绿放行。新增：页面级（`.vue`）站点必须另有 `isDark` 重绘依赖（`REDRAW_RE`），
  composable（`.ts`）的重绘由宿主负责不误报（useAuditCharts.ts 宿主 index.vue 已有 isDark watch）。
  新增合成双向（半接线必红/composable 不误报）、④b 逐站点差异（摘 isDark 必红）。
- **测试桩连带修复**：`reportBoardSnapshot.test.ts` 无 pinia，`useSettingsStore()` 抛
  `getActivePinia()` ⇒ 13 测试红。按全仓既有约定补 `vi.mock('@/store/modules/settings', default)`。
  横查全树：唯一渲染这两页的测试就是它，其余守卫类只读源码不渲染，无同类遗漏。
- **验证**：守卫 6/6（真树 9 站点 0 违规）、reportBoardSnapshot 13/13、守卫族 44/44、
  vue-tsc 0 / eslint 0。

## 3 后端 P1 挂账复核：报表数据集 SQL 跨租读（维持挂账，附两全方案）

- **复核结论**：b183 §6.1 / b186 §3 / b206 §3 三次裁决"数据集归属由 owner 决定、跨租户统计
  是合法用例"**对平台数据集（owner `tenant_id=0`）仍成立**；但 b217 §7 把它收窄为
  "租户数据集（owner `tenant_id≠0`）真 P1"也正确——`ensure_access(m.tenant_id, operator_tid)`
  只决定"谁能预览这个数据集行"，不决定"SQL 读到哪些行"，把行归属外推为读面隔离是语义断层。
- **本轮不落地理由**：正确修法须动 SQL 执行链 + 三方言 + 存量迁移 + 全量 e2e，与"增量轮只测
  变化面"约定冲突，且 b217 已明确挂账。维持挂账，不交付半成品。
- **两全方案（供全量节点）**：① 写入侧按 owner 分流——平台数据集保持现状允许无谓词跨租户 SQL；
  租户数据集复用 `sql_guard` 词法对每条 `FROM/JOIN` 强制 `<alias>.tenant_id = :__scope_tid`，
  保存前 fail-closed。② 执行侧服务端注入 `:__scope_tid = m.tenant_id`，该参数名不进 `dto.params`
  允许集（客户端构造不出）。③ 四组判据：平台无谓词成功 / 租户带 scope 仅本租行 / 租户无谓词
  400 / 伪字面量谓词拒绝。

## 4 同类横向检索汇总（全局铁律四维度）

| 维度 | 检索键 | 命中与判定 |
|---|---|---|
| ① 同一判据 | `code_of(` 全部调用点（grep 全 scripts/） | iflet 3 处 + prod_face 2 处 + rusthyg 2 处 = 7 处生产调用，全部贯通 `code_view`/双格 state；b193 的 6 处 selftest 断言保持（字符串/字符/doc 语义未退化） |
| ① 同一判据 | 手写词法副本 `split('//')`/遇首 `*/` 即停 | 本次 `code_of` 是最后一份未接单源的 `//` 副本，已补块注释态并在 selftest 钉死；其余脚本此前已走 lib.rust_lex |
| ② 同一入口 | `brace_spans` 数花括号（原始行 vs codes） | rusthyg 3 处（brace_spans 定义 + masked_spans + N+1）全改 codes，避免字符串 `{` 破坏配对 |
| ② 同一入口 | spawn body 隔离关键字搜索 | 唯一处已改 rust_mask_noise；b217 iflet LOUD 已同源，两把口径统一 |
| ③ 同一渲染分支 | 命令式 setOption 页面 isDark 重绘 | 9 站点盘点：7 处已有 isDark 依赖（watch/watchEffect/settingsStore），2 处（frontendError/reportBoard）半接线已修；守卫从"验 withDark 存在"扩为"验 isDark 通道"，一次性锁死全族 |
| ④ 共享工具调用方 | `code_view` / `code_of` / `useChart.withDark` | 新增 code_view 单一产出点，7 处调用全改；withDark 单源纯函数未改，两页复用宿主 settingsStore（与 useEchartsWidget 同构） |
| ④ 共享工具调用方 | 渲染两页的测试桩 pinia | 全树 grep 唯一命中 reportBoardSnapshot.test.ts，已补 mock；其余守卫只读源码 |

## 5 验证与终态

| 项 | 结果 |
|---|---|
| 门禁变化面 | prodsynth / hygsynth / ifletsynth / hygqualified / rusthyg / iflet 6/6 PASS |
| 门禁真树对拍 | iflet 0 站点（=基线）；rusthyg open 305 / qualified 50，diff 逐字节一致 |
| 门禁 selftest | PRODFACE 54 / IFLET 26 / HYG 31 条双向全过 + rust_lex 7 夹具 |
| 前端守卫 | chartDarkMode 6/6（真树 9 站点 0 违规）、i18nChartOption 等守卫族 44/44 |
| 前端页面测试 | reportBoardSnapshot 13/13（补 settingsStore mock 后） |
| vue-tsc / eslint | 0 类型债 / 0 warning |
| py_compile | prod_face / iflet_ok_scan / rust_hygiene_scan / lib.rust_lex 全 OK |

**终态提交**（三仓按文件 add、UTF-8 无 BOM、无悬挂提交）：

```
stepby-vue：354a1a9  fix(b219): 命令式图表暗黑主题重绘通道 + 守卫锁死半接线
根仓（修复）：ed42f73  fix(gates,b219): code_of 块注释单源化 + codes 贯通根治门禁假绿假红
根仓（台账）：179a9d6  docs(b219): 台账 —— 共享词法单源化 + 图表暗黑主题半接线
stepby-axum：无改动（报表 SQL 跨租维持 b217 挂账）
```

**悬挂核查**：`git fsck --no-reflogs --unreachable` 无悬挂提交；vue lint-staged 后守卫 19/19 复核仍绿、无新增 WIP。
