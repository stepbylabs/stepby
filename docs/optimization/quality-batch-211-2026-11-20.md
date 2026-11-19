# 质量批次 b211 台账（2026-11-20）— i18n 冻结第五族（命令式图表 option）根治

## 0 起点与三路深审裁决总览

- **起点**：b210 收口态（根仓 `6660881` / axum `9b60c02` / vue `968c7e7`），三仓 tracked 干净、
  悬挂 16 枚全在基线内无新增、gitlink 一致、无 stash。Redis PONG。
- **基线快照**：门禁电池 111 把 PASS 104 / FAIL 0 / UNRUN 7（环境缺位），无真红；
  vitest 294/2847 绿、vue-tsc 0、cargo check/clippy/`--all-features` 均 0。
- **三路深审**（并行，主审逐条回码 + 精确脚本提取 + 真实 vue-i18n 运行实验后才立项）：

| 方向 | agent 报候选 | 主审裁决 |
|---|---|---|
| 后端 | 0 P0/P1 | 0 立项——6 大方向防护到位 |
| 门禁 | 1 存疑（pg_placeholder，真实树 0 victim） | 0 立项——历史裁定面内，驳回 |
| 前端 | 1 P2（ECharts 命令式 option i18n 冻结） | **1 项 P2 立项**——主审缩窄 agent 的 8 文件清单为 7 组真实受害单元 |

- **立项总计**：1 项（前端图表 i18n 第五族），1 新守卫，7 组修复（含 1 共享组合子覆盖 3 widget）。

## 1 前端 P2：命令式 ECharts option 的 i18n 冻结（第五族，7 组）

### 1.1 缺陷与触发链
图表 render 函数内 `chart.setOption({ legend:{data:[t('x')]}, series:[{name:t('y')}] })`，
`t()` 在 setOption 那一刻求值成**普通字符串快照**写进 ECharts option（命令式、非 Vue 响应式）。
`AppMain` keep-alive `:key="route.path"`，切语言不改路由故不重挂载；重绘只由
`watch(isDark)` / `watchEffect(stats)` / 取数触发，**无一依赖 locale**。切语言后图例、
系列名、空数据占位永久停在旧语言（同屏模板 `{{ t() }}` 已刷新 ⇒ 中英混杂）。纯展示缺陷，不写错数据。

### 1.2 主审精确取证（推翻 agent 的粗清单）
agent 报"8 文件同类"，主审用括号配对脚本逐文件提取 `setOption(...)` 的 option 块及函数内
option 变量构造，确认**只有 7 组是真受害**：
- 真受害（setOption/option 内确有 t() 且重绘不依赖 locale）：`views/index.vue`(2 t)、
  `audit-dashboard/useAuditCharts.ts`(6 setOption)、`CacheOverview.vue`(2)、`server/index.vue`(2)、
  `JobStatsPanel.vue`(3)、`frontendError/index.vue`(1)、`useEchartsWidget.ts`(buildOption 由调用方闭包 t())。
- **误报驳回**：`reportBoard/index.vue`（buildOption 内无 t()，t() 在模板层 staleSnapshotText）、
  `RightPanel.vue`（`setOption` 实为 `@input="setOptionValue"` DOM 事件，非 ECharts）、
  `ChartCard.vue`（option 由 `buildChartOption` 构造，该函数无 t()）。三处回码确认非缺陷。

### 1.3 运行时对照实验（主审真实 vue-i18n）
```
before: {"legend":["成功","失败"],"series":[{"name":"成功"}]}
after (切 en-US): {"legend":["Success","Fail"],"series":[{"name":"Success"}]}
redraw callbacks fired: 1  ⇒ RUNTIME_OK
```
证明 `watch([isDark, locale], render)` 在 locale 切换时触发重绘，重绘中 t() 取到新语言。

### 1.4 更优解对比
- **方案 A（采纳）**：把 locale 纳入各文件**已有的重绘通道**——4 处 `watch([isDark, locale])`、
  JobStatsPanel `watchEffect` 内 `void locale?.value`、frontendError 新增 `watch(locale)`、
  共享组合子 `useEchartsWidget` `watch([isDark, locale])`（一次覆盖 3 widget）。复用现成骨架、零新机制。
- **方案 B（否）**：option 工厂全改 `computed(() => buildOption(t))` + watch computed ⇒ 面大易漏，
  且 6 处 setOption 在 .ts 纯函数里无 computed 上下文。
- **方案 C（否）**：切语言清 keep-alive 强制重挂载 ⇒ 丢页面状态，与 b210 同族被否方案。

### 1.5 级联修复与回归
- 8 文件修改 + 1 新守卫；所有受害文件 `const { t } = useI18n()` → 加 `locale`。
- **级联回归（b203 同类）**：`JobStatsPanelRace.test.ts` 的 useI18n 桩只给 `t`，生产 `void locale.value`
  抛 TypeError ⇒ 全量 vitest 3 failed。修法双管：生产改 `void locale?.value`（对缺 locale 的测试桩健壮）、
  测试桩补 `locale: ref('zh-CN')`（语义正确）；守卫正则同步接受 `locale?.value` 形状。
  修复后全量 vitest 295/2851 全绿。

### 1.6 同类横向检索（全局铁律第 3 条，强制四维度）
| 维度 | 检索键 | 命中点与逐点判定 |
|---|---|---|
| ① 同判据副本 | `setOption(...)` 内含 `t('` 的 option 构造（括号配对脚本全树扫描） | 命中 10 文件：7 真受害（已全修）+ reportBoard/RightPanel/ChartCard 3 误报（回码确认无 t()/非 ECharts/option 无 t()，非缺陷）。无遗漏同缺陷。 |
| ② 同入口 | render/buildOption 重绘函数 | `renderChart`(views/index)、6 render*(audit-dashboard)、`paint*`(CacheOverview)、`renderChart`(server)、`renderTrend`(JobStatsPanel)、`renderDailyChart`(frontendError)、`cfg.buildOption`(useEchartsWidget)——7 入口全部已接入 locale 重绘。 |
| ③ 同渲染分支 | 命令式 option 内字符串文案（legend.data / series.name / 空数据占位） | 7 组全部覆盖；共享组合子 1 改覆盖 3 widget（LoginTrend/OperPie/UserTrend，buildOption 各含 t() 10~14 处）。 |
| ④ 共享工具全部调用方 | `useEchartsWidget` / `withDark` | `useEchartsWidget` 唯一改点覆盖全部 3 widget 调用方；`withDark` 只管理主题配色不含文案，无需改。3 widget 的 buildOption 已逐一确认含 t()。 |

**连带修复清单**：7 组受害单元全部修；3 误报点经回码留证不改；无"同缺陷未修"条目。

## 2 验证（变化面，本轮增量；因改共享组合子故跑全量 vitest 级联）

| 判据 | 读数 |
|---|---|
| 门禁电池（起点落地核查） | PASS 104 / FAIL 0 / UNRUN 7（环境缺位）；无真红 |
| **全量 vitest（改共享 composable，按 b203 跑级联）** | **295 文件/2851 测试全绿**（基线 294/2847，+1 文件+4 守卫测试） |
| i18n 守卫全套（新 1 + 现有 4） | 32/32 |
| vue-tsc / eslint / prettier（变化面） | 全 EXIT=0（守卫改后重跑 prettier + 复验） |
| 运行时对照实验（vue-i18n 真实切语言） | RUNTIME_OK（切 en-US 触发 1 次重绘，文案跟随） |
| 变异实证（摘掉 views/index locale） | 新守卫②精确点名"首页登录统计折线图停在旧语言"，还原绿 |
| 变化面门禁（doc/eol/link/nclaim/ncite） | 11/11 PASS |
| 悬挂审计 | 归档后 red=[]，16 枚全在基线内 |

**浏览器断面**：仅图表文案响应式来源改动，无页面结构/交互变化，属 b204 断面不重跑。

## 3 判定不落地 / 挂账（逐条回码取证）

- **后端 0 P0/P1**：6 大方向逐一回码确认防护到位（与 b205~b210 一致）。
- **门禁 1 存疑驳回**：pg_placeholder 真实树 0 victim，历史（b207）已裁定行内 cfg 形态不改。
- **前端 1 存疑挂账**：`report/sub/index.vue::ensureReportOption` 缺竞态守卫（快速关开对话框两条订阅时
  过期 getReport 污染下拉候选），但 `form.value.reportId` 不被改写、无写侧事故，后果过轻不立案。
- **前端其余方向**：异步竞态（写侧已被 guard/busyGate 覆盖）、过期清空（已有身份快照）、权限裸 includes
  （无）、定时器（visiblePolling 守卫已封）、空载荷/Vue key（无新增），均确认无够格缺陷。

## 4 悬挂提交分析

起点 16 枚全在基线内。vue commit 留新 WIP `a7cac2e`——树哈希尺定性：WIP^{tree}=a120a3b 与
提交后 HEAD 579a3ef^{tree}=a120a3b 整树逐字节相同、git diff 空输出，无独有内容；归档包装
`3a5c908`（父 d8e7f03+a7cac2e，树=HEAD a120a3b）并入 `refs/archive/lint-staged-backups`；
dispositions 158→159、archived 137→138，悬挂回 16 枚、red=[]，无不可逆清理。

## 5 提交与门禁数（终态）

- **提交**：vue `579a3ef`（7 组图表 i18n 重绘 + 1 新守卫 + 测试桩补 locale，9 文件；
  lint-staged 跑 eslint+prettier，提交后守卫 7/7 复验绿）/ 根仓 `0decf83`（台账 + 悬挂基线 + gitlink）;
  axum 本轮无改动，gitlink 保持 `9b60c02`。
- **门禁数**：run-gates 111 把不变（本轮新增的是前端 vitest 守卫，非门禁脚本）。
- **三仓干净**：tracked 工作区无改动（历史 `_b*.stdout` 过程日志未跟踪、按惯例不提交）；
  gitlink 指向 axum `9b60c02` / vue `579a3ef`；无 stash。
- **悬挂**：WIP `a7cac2e` 已归档包装 `3a5c908`、基线四项同步，悬挂回 16 枚、red=[]。
