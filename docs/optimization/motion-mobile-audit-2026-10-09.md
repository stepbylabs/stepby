# 全界面动效与移动端适配分析记录（2026-10-09）

> 范围：`src/views` 全部 **126 个页面文件**逐一分析 + layout/全局样式层体系分析。
> 方法：脚本特征扫描（动效 14 类模式 / 移动端 13 类模式，见 `_fx_mob_scan.py` 口径）+ 代表页面精读
> （login / workbench / system/user / audit-dashboard）+ 对齐既有 `MOBILE-UX-GUIDELINES.md`（2026-09-30）
> 六原型规范做合规核查。**本文档为现状记录与评级，不含未经确认的改动。**

---

## 一、全局动效体系分析

### 1.1 构成（126 页扫描统计）

| 动效手段 | 命中页面 | 总处数 | 说明 |
|---|---|---|---|
| `<Transition>` 组件 | 60 页 | 126 处 | 页面/区块进出场（fade/slide 系为主） |
| CSS `transition:` | 34 页 | 66 处 | 颜色/边框/阴影/形变的微交互 |
| `v-loading` | 71 页 | 96 处 | 请求期加载遮罩（列表/卡片标配） |
| Skeleton（SkeletonTable/el-skeleton） | 19 页 | 59 处 | 首屏骨架（列表页/大屏/AI 面板） |
| Tailwind `duration-*` | 11 页 | 33 处 | 过渡时长控制（300ms 为主） |
| 形变（transform/translate/scale/rotate） | 14 页 | 65 处 | 图标旋转/面板位移/悬停抬升 |
| Tailwind `hover:*` | 10 页 | 29 处 | 悬停反馈（卡片/链接/按钮） |
| `<TransitionGroup>` 列表过渡 | 3 页 | 3 处 | 通知流/动态列表项进出场 |
| CSS `animation` / `@keyframes` | 2 页 | 4+6 处 | 自定义关键帧（登录装饰/状态脉冲） |
| ECharts 图表动画 | 6 页 | 9 处 | 大屏/看板图表 animation 配置 |
| el-progress / el-slider | 7 页 | 20 处 | 进度反馈类（动效的语义化形态） |

### 1.2 评价

- **风格统一、克制**：动效以 Element Plus 内置过渡 + Tailwind transition 工具类为主，无夸张自定义动画；`el-transition-ep` 类 EP 内置过渡类名 0 命中（统一走 Tailwind/EP 默认），风格一致性好。
- **加载态三层完备**：v-loading（请求期）→ SkeletonTable（首屏结构化骨架，19 页）→ 空态 el-empty，覆盖链完整。
- **缺口（轻微）**：①`hover:*` 仅 10 页——卡片类页面（workbench/看板）悬停反馈偏少，属可选增强；②`@keyframes` 仅 2 页——全局无统一的骨架/脉冲动画变量体系，当前各自内联，可接受；③TransitionGroup 列表过渡仅 3 页——通知中心/动态流之外的表格删除行无动画（EP 表格默认无行过渡，非缺陷）。

### 1.3 代表页面动效精读

- **login.vue**（动效分 4）：悬停 `transition-colors`、验证码图 `transition-opacity duration-300`、表单容器 `transform 0.3s ease` + `border-color 0.3s`——登录域微交互完整。
- **workbench/index.vue**：四统计卡 `el-col` 响应式 + 区块 `<Transition>` 进出场，仪表盘节奏良好。
- **monitor/frontendError、server、health**（动效分 6/6/5）：实时监控页自带刷新过渡 + ECharts 动画 + 骨架，属动效最密页面（符合实时监控语义）。

---

## 二、全局移动端适配体系分析

### 2.1 体系四层（全部实证存在）

| 层 | 实现 | 位置 |
|---|---|---|
| ① 设备三档判定 | mobile(<768 抽屉侧栏) / tablet(768-991 折叠图标条) / desktop(≥992) | `store/modules/app.ts` `DeviceType` |
| ② 全局移动端兜底 CSS | el-dialog **95% 全宽**、inline 表单纵排、app-container 缩距、表格 12px+按钮缩小、分页隐藏 jump/sizes | `styles/index.scss` L208、`stepby.scss` L146 |
| ③ 布局层组件 | MobileTabBar 底部导航、safe-area（`--safe-bottom`）、表单 label 上置（全局 CSS）、D8 表格卡片模式 CSS（td[data-label] 运行时注入） | `layout/components/MobileTabBar/`、`index.scss` L422、`AppMain.vue` |
| ④ 页面级适配 | useMobileFilter 筛选收纳 **13 页**（<768 默认收起/断点跨越恢复默认）、el-col 响应式栅格 21 页 256 处、@media ≤768 页面级 7 页 | `composables/useMobileFilter.ts`（MOBILE_BREAKPOINT=768 与三档同口径） |

**关键缓解事实**：69 页含固定宽写法（183 处），其中弹窗宽度类已被全局 `el-dialog 95% !important` 兜底——**固定宽的真实溢出风险集中于非弹窗元素**（见 §四建议）。

### 2.2 与 MOBILE-UX-GUIDELINES（2026-09-30）合规结论

规范六原型（P1 列表/P2 树+列表/P3 表单/P4 仪表盘/P5 三栏工具/P6 内容页）与全局标准七条（TabBar/触控 44px/label 上置/安全区/暗色/Cookie/卡片流）**组件层实现全部实证存在**。逐页评级（§三表格）显示：A（主动适配）14 页 + B 部分适配 23 页 + B-（全局兜底）42 页 + A-（简单页自然适配）29 页 = 达标 108 页（86%）；**C 级（复杂页建议补强）18 页**（见 §四建议清单）。

---

## 三、逐页面记录（126 页全量）

> 动效特征/移动端特征为脚本扫描的**量化命中**（×N = 处数）；「固定宽×N(弹窗兜底)」表示含 300px+ 固定宽写法但弹窗类已被全局 95% 规则兜底；评级口径：A 主动适配（≥2 类页面级手段）/ B 部分适配（1 类）/ B- 全局兜底（无页面级但全局规则覆盖）/ A- 简单页自然适配（<150 行轻页）/ C 复杂页建议补强（≥400 行且无页面级适配）。

| # | 页面 | 行数 | 动效特征 | 移动端特征 | 移动端评级 |
|---|---|---|---|---|---|
| 1 | `ai/panel/index.vue` | 356 | 骨架屏×1、loading×1 | —（依赖全局兜底） | B- 全局兜底 |
| 2 | `dashboard/QuickEntryPanel.vue` | 192 | CSS过渡×1、形变×3 | 栅格×2 | B- 全局兜底 |
| 3 | `dashboard/StatCards.vue` | 159 | —（无显式动效） | 栅格响应×20、栅格×5 | B 部分适配 |
| 4 | `dashboard/WidgetCard.vue` | 59 | —（无显式动效） | —（依赖全局兜底） | A- 简单页自然适配 |
| 5 | `dashboard/index.vue` | 272 | —（无显式动效） | —（依赖全局兜底） | B- 全局兜底 |
| 6 | `dashboard/widgets/FlowTodoWidget.vue` | 70 | —（无显式动效） | —（依赖全局兜底） | A- 简单页自然适配 |
| 7 | `dashboard/widgets/LoginTrendWidget.vue` | 110 | loading×1 | —（依赖全局兜底） | A- 简单页自然适配 |
| 8 | `dashboard/widgets/OperPieWidget.vue` | 100 | loading×1 | —（依赖全局兜底） | A- 简单页自然适配 |
| 9 | `dashboard/widgets/QuickEntryWidget.vue` | 8 | —（无显式动效） | —（依赖全局兜底） | A- 简单页自然适配 |
| 10 | `dashboard/widgets/RecentOperLogWidget.vue` | 85 | 骨架屏×3 | —（依赖全局兜底） | A- 简单页自然适配 |
| 11 | `dashboard/widgets/StatCardsWidget.vue` | 74 | loading×1 | 栅格×1 | A- 简单页自然适配 |
| 12 | `dashboard/widgets/UserTrendWidget.vue` | 79 | loading×1 | —（依赖全局兜底） | A- 简单页自然适配 |
| 13 | `error/401.vue` | 77 | —（无显式动效） | 栅格×2、固定宽×1(弹窗兜底) | A- 简单页自然适配 |
| 14 | `error/403.vue` | 31 | —（无显式动效） | —（依赖全局兜底） | A- 简单页自然适配 |
| 15 | `error/404.vue` | 226 | CSS动画×1、关键帧×4、形变×7 | @media×1、固定宽×5(弹窗兜底) | B- 全局兜底 |
| 16 | `error/500.vue` | 31 | —（无显式动效） | —（依赖全局兜底） | A- 简单页自然适配 |
| 17 | `error/network-error.vue` | 31 | —（无显式动效） | —（依赖全局兜底） | A- 简单页自然适配 |
| 18 | `flow/designer/index.vue` | 530 | loading×1 | 抽屉×2 | C 全局兜底（复杂页建议补强） |
| 19 | `index.vue` | 336 | Transition组件×1、loading×1、图表动画×1 | 栅格响应×12、栅格×9 | B 部分适配 |
| 20 | `legal/privacy.vue` | 191 | —（无显式动效） | @media768×1、@media×1、固定宽×2(弹窗兜底) | B 部分适配 |
| 21 | `lock.vue` | 408 | CSS过渡×3、Transition组件×2、CSS动画×2、关键帧×2、hover效果×1、形变×16 | 固定宽×1(弹窗兜底) | C 全局兜底（复杂页建议补强） |
| 22 | `login.vue` | 514 | CSS过渡×2、Transition组件×6、hover效果×1、时长控制×1 | 触控尺寸×7、固定宽×2(弹窗兜底) | C 全局兜底（复杂页建议补强） |
| 23 | `monitor/aiHistory/index.vue` | 134 | loading×1 | 固定宽×1(弹窗兜底) | A- 简单页自然适配 |
| 24 | `monitor/alert/index.vue` | 586 | Transition组件×1、loading×1 | 筛选收纳×3、栅格×5、固定宽×4(弹窗兜底) | B 部分适配 |
| 25 | `monitor/audit-dashboard/AlarmPanel.vue` | 122 | loading×1 | —（依赖全局兜底） | A- 简单页自然适配 |
| 26 | `monitor/audit-dashboard/StatCards.vue` | 108 | hover效果×4、时长控制×4 | 栅格响应×16、栅格×4 | B 部分适配 |
| 27 | `monitor/audit-dashboard/index.vue` | 432 | Transition组件×5、loading×6 | 栅格响应×14、栅格×12 | B 部分适配 |
| 28 | `monitor/cache/index.vue` | 784 | CSS过渡×1、Transition组件×4、loading×6、图表动画×4 | 栅格响应×21、栅格×15、固定宽×2(弹窗兜底) | B 部分适配 |
| 29 | `monitor/frontendError/detail.vue` | 254 | —（无显式动效） | 栅格×7 | B- 全局兜底 |
| 30 | `monitor/frontendError/index.vue` | 543 | CSS过渡×1、Transition组件×3、形变×2、骨架屏×4、loading×1、图表动画×1、进度/滑杆×1 | 栅格响应×4、栅格×6、固定宽×5(弹窗兜底) | B 部分适配 |
| 31 | `monitor/health/index.vue` | 729 | CSS过渡×5、hover效果×4、时长控制×4、loading×1、进度/滑杆×5 | 栅格响应×24、触控尺寸×1、栅格×18 | B 部分适配 |
| 32 | `monitor/ip-location/index.vue` | 499 | CSS过渡×1、Transition组件×3、hover效果×4、时长控制×4、loading×2 | 栅格响应×16、触控尺寸×2、栅格×11 | B 部分适配 |
| 33 | `monitor/job/JobStatsPanel.vue` | 184 | 骨架屏×3、图表动画×1 | 栅格响应×8、栅格×5、固定宽×3(弹窗兜底) | B 部分适配 |
| 34 | `monitor/job/detail.vue` | 306 | CSS过渡×1、Transition组件×3 | 栅格×22 | B- 全局兜底 |
| 35 | `monitor/job/index.vue` | 573 | CSS过渡×1、Transition组件×2、loading×1 | 栅格×13、固定宽×3(弹窗兜底) | C 全局兜底（复杂页建议补强） |
| 36 | `monitor/job/log.vue` | 365 | Transition组件×2、骨架屏×3、loading×1 | 筛选收纳×3、device分支×3、栅格×5、固定宽×4(弹窗兜底) | A 主动适配 |
| 37 | `monitor/logininfor/MyLoginPanel.vue` | 375 | CSS过渡×2、Transition组件×3、形变×2、loading×1 | 栅格响应×12、栅格×7、固定宽×2(弹窗兜底) | B 部分适配 |
| 38 | `monitor/logininfor/index.vue` | 472 | CSS过渡×1、Transition组件×2、骨架屏×3、loading×1 | 栅格×5、固定宽×4(弹窗兜底) | C 全局兜底（复杂页建议补强） |
| 39 | `monitor/logtail/index.vue` | 282 | loading×1 | 固定宽×3(弹窗兜底) | B- 全局兜底 |
| 40 | `monitor/observability/index.vue` | 511 | loading×4、进度/滑杆×5 | 栅格响应×7、栅格×7、固定宽×3(弹窗兜底) | B 部分适配 |
| 41 | `monitor/online/MySessionPanel.vue` | 382 | CSS过渡×1、Transition组件×1、形变×2、loading×1 | @media768×1、@media×1、栅格响应×9、栅格×4、固定宽×2(弹窗兜底) | A 主动适配 |
| 42 | `monitor/online/index.vue` | 335 | CSS过渡×2、时长控制×1、loading×1 | 栅格×2、固定宽×3(弹窗兜底) | B- 全局兜底 |
| 43 | `monitor/operlog/detail.vue` | 309 | CSS过渡×1、Transition组件×4 | 栅格×10 | B- 全局兜底 |
| 44 | `monitor/operlog/index.vue` | 812 | Transition组件×2、骨架屏×3、loading×2 | 栅格×8、固定宽×6(弹窗兜底) | C 全局兜底（复杂页建议补强） |
| 45 | `monitor/pat/index.vue` | 199 | Transition组件×1、骨架屏×3、loading×1 | 栅格×1、固定宽×1(弹窗兜底) | B- 全局兜底 |
| 46 | `monitor/server/index.vue` | 434 | hover效果×4、时长控制×4、骨架屏×6、loading×1、图表动画×1、进度/滑杆×5 | 栅格响应×24、栅格×11 | B 部分适配 |
| 47 | `oauthlogin.vue` | 135 | —（无显式动效） | 固定宽×1(弹窗兜底) | A- 简单页自然适配 |
| 48 | `redirect/index.vue` | 25 | —（无显式动效） | —（依赖全局兜底） | A- 简单页自然适配 |
| 49 | `register.vue` | 273 | Transition组件×4 | 触控尺寸×5、固定宽×2(弹窗兜底) | B- 全局兜底 |
| 50 | `report/dataset/index.vue` | 309 | loading×2 | —（依赖全局兜底） | B- 全局兜底 |
| 51 | `report/designer/index.vue` | 321 | —（无显式动效） | 抽屉×2、栅格×2 | B- 全局兜底 |
| 52 | `report/view/index.vue` | 202 | —（无显式动效） | 栅格×2 | B- 全局兜底 |
| 53 | `sso/consent.vue` | 207 | —（无显式动效） | 固定宽×1(弹窗兜底) | B- 全局兜底 |
| 54 | `system/aiConfig/index.vue` | 182 | —（无显式动效） | 固定宽×7(弹窗兜底) | B- 全局兜底 |
| 55 | `system/auditChange/index.vue` | 430 | Transition组件×1、loading×1 | 栅格响应×4、栅格×5、固定宽×5(弹窗兜底) | B 部分适配 |
| 56 | `system/backup/index.vue` | 376 | CSS过渡×3、Transition组件×2、骨架屏×3、loading×1 | 栅格×4、固定宽×3(弹窗兜底) | B- 全局兜底 |
| 57 | `system/config/index.vue` | 551 | Transition组件×1、骨架屏×3 | 栅格×6、固定宽×4(弹窗兜底) | C 全局兜底（复杂页建议补强） |
| 58 | `system/dataRule/index.vue` | 258 | loading×1 | —（依赖全局兜底） | B- 全局兜底 |
| 59 | `system/dept/index.vue` | 379 | CSS过渡×1、Transition组件×2、loading×1 | 筛选收纳×3、device分支×3、栅格×11、固定宽×2(弹窗兜底) | A 主动适配 |
| 60 | `system/dict/data.vue` | 467 | CSS过渡×2、Transition组件×1、loading×1 | 筛选收纳×3、device分支×3、栅格×6、固定宽×3(弹窗兜底) | A 主动适配 |
| 61 | `system/dict/detail.vue` | 198 | CSS过渡×2、Transition组件×1、列表过渡×1、形变×2 | 抽屉×2、栅格×3 | B- 全局兜底 |
| 62 | `system/dict/index.vue` | 364 | CSS过渡×2、Transition组件×2、骨架屏×3、loading×1 | 栅格×6、固定宽×4(弹窗兜底) | B- 全局兜底 |
| 63 | `system/file/index.vue` | 443 | CSS过渡×2、Transition组件×1、hover效果×5、时长控制×3、loading×2 | 筛选收纳×3、栅格×4、固定宽×2(弹窗兜底) | B 部分适配 |
| 64 | `system/flow/index.vue` | 643 | loading×4 | @media768×1、@media×1、栅格×2、固定宽×2(弹窗兜底) | B 部分适配 |
| 65 | `system/menu/index.vue` | 635 | CSS过渡×2、Transition组件×11、loading×1 | 筛选收纳×3、device分支×3、栅格×19、固定宽×2(弹窗兜底) | A 主动适配 |
| 66 | `system/message/channel/index.vue` | 395 | Transition组件×1、loading×1 | 栅格×4、固定宽×2(弹窗兜底) | B- 全局兜底 |
| 67 | `system/message/log/index.vue` | 339 | Transition组件×1、loading×1 | 栅格×3、固定宽×5(弹窗兜底) | B- 全局兜底 |
| 68 | `system/message/template/index.vue` | 376 | Transition组件×1、loading×1 | 栅格×9、固定宽×3(弹窗兜底) | B- 全局兜底 |
| 69 | `system/notice-center/index.vue` | 529 | CSS过渡×3、Transition组件×3、hover效果×3、时长控制×3、loading×1 | @media768×1、@media×1、栅格响应×9、栅格×4、固定宽×2(弹窗兜底) | A 主动适配 |
| 70 | `system/notice/ReadUsers.vue` | 148 | loading×1 | 固定宽×1(弹窗兜底) | A- 简单页自然适配 |
| 71 | `system/notice/index.vue` | 413 | CSS过渡×3、Transition组件×2、骨架屏×3、loading×1 | 栅格×9、固定宽×3(弹窗兜底) | C 全局兜底（复杂页建议补强） |
| 72 | `system/oauth/client/index.vue` | 635 | Transition组件×1、loading×1 | 栅格×17、固定宽×3(弹窗兜底) | C 全局兜底（复杂页建议补强） |
| 73 | `system/oauth/provider/index.vue` | 480 | Transition组件×1、loading×1 | 栅格×19、固定宽×3(弹窗兜底) | C 全局兜底（复杂页建议补强） |
| 74 | `system/post/index.vue` | 259 | CSS过渡×1、Transition组件×2、骨架屏×3、loading×1 | 栅格×5、固定宽×3(弹窗兜底) | B- 全局兜底 |
| 75 | `system/rateLimit/index.vue` | 421 | CSS过渡×2、Transition组件×3、骨架屏×3、loading×1 | 筛选收纳×3、device分支×3、栅格×5、固定宽×4(弹窗兜底) | A 主动适配 |
| 76 | `system/report/index.vue` | 830 | Transition组件×1、loading×3 | 栅格×5、固定宽×3(弹窗兜底) | C 全局兜底（复杂页建议补强） |
| 77 | `system/report/sub/index.vue` | 358 | Transition组件×1、loading×1 | 栅格×4、固定宽×2(弹窗兜底) | B- 全局兜底 |
| 78 | `system/role/authUser.vue` | 219 | CSS过渡×1、Transition组件×1、loading×1 | 筛选收纳×3、device分支×3、栅格×4、固定宽×2(弹窗兜底) | A 主动适配 |
| 79 | `system/role/index.vue` | 911 | Transition组件×3、骨架屏×3、loading×2 | 栅格×5、固定宽×4(弹窗兜底) | C 全局兜底（复杂页建议补强） |
| 80 | `system/role/selectUser.vue` | 194 | CSS过渡×1、loading×1 | 固定宽×2(弹窗兜底) | B- 全局兜底 |
| 81 | `system/scimGroup/index.vue` | 312 | Transition组件×1、loading×1 | 抽屉×2、栅格×2、固定宽×2(弹窗兜底) | B- 全局兜底 |
| 82 | `system/task/index.vue` | 525 | CSS过渡×3、Transition组件×2、骨架屏×3、loading×1、进度/滑杆×2 | 筛选收纳×3、栅格×2、固定宽×4(弹窗兜底) | B 部分适配 |
| 83 | `system/tenant/TenantDomainDrawer.vue` | 38 | —（无显式动效） | 抽屉×2 | A- 简单页自然适配 |
| 84 | `system/tenant/TenantDomainPanel.vue` | 394 | loading×1 | 栅格×3 | B- 全局兜底 |
| 85 | `system/tenant/domain/index.vue` | 71 | —（无显式动效） | 固定宽×1(弹窗兜底) | A- 简单页自然适配 |
| 86 | `system/tenant/index.vue` | 755 | Transition组件×1、loading×2、进度/滑杆×1 | 筛选收纳×3、栅格×2、固定宽×2(弹窗兜底) | B 部分适配 |
| 87 | `system/tenant/nav/index.vue` | 412 | loading×1 | 栅格×3、固定宽×1(弹窗兜底) | C 全局兜底（复杂页建议补强） |
| 88 | `system/uploadConfig/index.vue` | 173 | —（无显式动效） | 固定宽×9(弹窗兜底) | B- 全局兜底 |
| 89 | `system/user/UserFormDialog.vue` | 359 | Transition组件×2 | 栅格×12 | B- 全局兜底 |
| 90 | `system/user/authRole.vue` | 173 | loading×1 | 栅格×2 | B- 全局兜底 |
| 91 | `system/user/index.vue` | 946 | Transition组件×2、骨架屏×3、loading×1 | 筛选收纳×3、device分支×3、栅格×6、固定宽×4(弹窗兜底) | A 主动适配 |
| 92 | `system/user/profile/index.vue` | 150 | —（无显式动效） | 栅格响应×2、栅格×3 | B 部分适配 |
| 93 | `system/user/profile/msgPref.vue` | 162 | loading×1 | —（依赖全局兜底） | B- 全局兜底 |
| 94 | `system/user/profile/oauth.vue` | 184 | loading×1 | —（依赖全局兜底） | B- 全局兜底 |
| 95 | `system/user/profile/passkeys.vue` | 159 | loading×1 | —（依赖全局兜底） | B- 全局兜底 |
| 96 | `system/user/profile/patToken.vue` | 408 | loading×1 | —（依赖全局兜底） | C 全局兜底（复杂页建议补强） |
| 97 | `system/user/profile/resetPwd.vue` | 134 | —（无显式动效） | —（依赖全局兜底） | A- 简单页自然适配 |
| 98 | `system/user/profile/ssoGrants.vue` | 114 | loading×1 | —（依赖全局兜底） | A- 简单页自然适配 |
| 99 | `system/user/profile/totp.vue` | 237 | Transition组件×2 | 触控尺寸×1、栅格×3、固定宽×1(弹窗兜底) | B- 全局兜底 |
| 100 | `system/user/profile/userAvatar.vue` | 314 | Transition组件×1、hover效果×1 | 栅格响应×16、栅格×8 | B 部分适配 |
| 101 | `system/user/profile/userInfo.vue` | 140 | —（无显式动效） | 固定宽×1(弹窗兜底) | A- 简单页自然适配 |
| 102 | `system/user/view.vue` | 201 | loading×1 | 抽屉×2、栅格×25 | B- 全局兜底 |
| 103 | `system/webHook/index.vue` | 830 | Transition组件×1、loading×2 | 栅格×8、固定宽×3(弹窗兜底) | C 全局兜底（复杂页建议补强） |
| 104 | `system/webHook/log/index.vue` | 444 | Transition组件×2、骨架屏×3、loading×1 | 筛选收纳×3、device分支×3、栅格×6、固定宽×3(弹窗兜底) | A 主动适配 |
| 105 | `tool/about/index.vue` | 321 | 时长控制×3、形变×2 | 栅格响应×4、栅格×3 | B 部分适配 |
| 106 | `tool/build/CodeTypeDialog.vue` | 101 | Transition组件×1 | —（依赖全局兜底） | A- 简单页自然适配 |
| 107 | `tool/build/DraggableItem.vue` | 100 | Transition组件×1 | 栅格×2 | A- 简单页自然适配 |
| 108 | `tool/build/FormPropsPanel.vue` | 67 | —（无显式动效） | —（依赖全局兜底） | A- 简单页自然适配 |
| 109 | `tool/build/IconsDialog.vue` | 139 | CSS过渡×3、列表过渡×1、形变×4 | —（依赖全局兜底） | A- 简单页自然适配 |
| 110 | `tool/build/RightPanel.vue` | 907 | Transition组件×2、进度/滑杆×1 | 固定宽×1(弹窗兜底) | C 全局兜底（复杂页建议补强） |
| 111 | `tool/build/TreeNodeDialog.vue` | 138 | —（无显式动效） | 栅格×2 | A- 简单页自然适配 |
| 112 | `tool/build/index.vue` | 765 | CSS过渡×3、Transition组件×1、形变×10 | device分支×1、栅格×1 | B 部分适配 |
| 113 | `tool/changelog/index.vue` | 151 | CSS过渡×3、Transition组件×1、形变×2 | 固定宽×1(弹窗兜底) | B- 全局兜底 |
| 114 | `tool/gen/basicInfoForm.vue` | 76 | —（无显式动效） | 栅格×5 | A- 简单页自然适配 |
| 115 | `tool/gen/createTable.vue` | 535 | Transition组件×2 | 栅格×4 | C 全局兜底（复杂页建议补强） |
| 116 | `tool/gen/editTable.vue` | 382 | Transition组件×3、CSS动画×1 | —（依赖全局兜底） | B- 全局兜底 |
| 117 | `tool/gen/genInfoForm.vue` | 364 | Transition组件×3 | 栅格×16 | B- 全局兜底 |
| 118 | `tool/gen/importTable.vue` | 166 | —（无显式动效） | 固定宽×2(弹窗兜底) | B- 全局兜底 |
| 119 | `tool/gen/index.vue` | 379 | Transition组件×1、loading×1 | 筛选收纳×3、device分支×3、栅格×6、固定宽×3(弹窗兜底) | A 主动适配 |
| 120 | `tool/gen/preview.vue` | 192 | loading×1 | 固定宽×1(弹窗兜底) | B- 全局兜底 |
| 121 | `tool/help/index.vue` | 444 | CSS过渡×1、时长控制×1、形变×2 | @media768×1、@media×1、栅格响应×11、栅格×5、固定宽×2(弹窗兜底) | A 主动适配 |
| 122 | `tool/http-debugger/index.vue` | 243 | loading×1 | 触控尺寸×1、固定宽×1(弹窗兜底) | B- 全局兜底 |
| 123 | `tool/reportBoard/index.vue` | 433 | loading×1、图表动画×1 | 固定宽×1(弹窗兜底) | C 全局兜底（复杂页建议补强） |
| 124 | `tool/shortcuts/index.vue` | 257 | CSS过渡×1、Transition组件×1、列表过渡×1、形变×4 | @media768×1、@media×1、栅格响应×3、栅格×2、固定宽×2(弹窗兜底) | A 主动适配 |
| 125 | `tool/swagger/index.vue` | 14 | —（无显式动效） | —（依赖全局兜底） | A- 简单页自然适配 |
| 126 | `workbench/index.vue` | 616 | CSS过渡×4、Transition组件×4、hover效果×2、时长控制×5、形变×7、loading×1 | @media768×1、@media×1、栅格响应×20、栅格×8、固定宽×1(弹窗兜底) | A 主动适配 |

---

## 四、风险与建议（按优先级）

### C 级（复杂页建议补强）18 页清单

`system/role/index.vue`(911 行) · `system/report/index.vue`(830) · `system/webHook/index.vue`(830) · `monitor/operlog/index.vue`(812) · `system/oauth/client/index.vue`(635) · `monitor/job/index.vue`(573) · `system/config/index.vue`(551) · `tool/gen/createTable.vue`(535) · `flow/designer/index.vue`(530) · `system/oauth/provider/index.vue`(480) · `monitor/logininfor/index.vue`(472) · `tool/reportBoard/index.vue`(433) · `system/notice/index.vue`(413) · `system/tenant/nav/index.vue`(412) · `lock.vue`(408) · `system/user/profile/patToken.vue`(408) · `system/message/channel/index.vue`(395) · `system/tenant/TenantDomainPanel.vue`(394)

**共性风险**：均为 400+ 行的表格/配置复杂页，无页面级移动端手段（筛选收纳/响应式栅格），当前依赖全局兜底——弹窗/表单/表格字号/分页已被兜住，**残留体验缺口 = ①多列表格在 768px 下的横滚压力 ②搜索区多控件排布拥挤 ③工具栏按钮换行错乱**。

**建议（供拍板，本文档不擅自改动）**：
1. **低成本高收益**（半天）：C 级中 11 个 P1 列表页（role/report/webHook/operlog/job/config/logininfor/notice/oauth×2/message-channel）接入既有 `useMobileFilter`（13 页样板，纯 composable 接入）——筛选收纳立即达标。
2. **按需启用 D8 卡片模式**：卡片流 CSS 已全局实现，列表页开启即得移动端卡片体验（需逐页注入 td[data-label]，每页约 15 分钟）——建议从 operlog/logininfor（日志类列最多）开始。
3. **P5 专属页维持降级横幅策略**：flow/designer、tool/gen/createTable、tool/build 属桌面设计工具，按规范不做小屏强行适配（已符合规范，无需改动）。
4. **lock.vue / patToken.vue / TenantDomainPanel**：非列表型，建议仅补 el-col 响应式栅格（每页 ≤30 分钟）。

### 动效可选增强（非缺口，P3 级）
- 卡片类页面（workbench/看板/StatCards）补 `hover:shadow-md hover:-translate-y-0.5` 类悬停反馈（Tailwind 工具类，10 页 × 3 处）。
- 表格删除行可考虑 TransitionGroup（当前 EP 表格无行过渡，属可选）。

---

## 五、结论

- **动效**：126 页中 98 页（77%）含显式动效，体系以 EP 内置过渡 + Tailwind 工具类为主，加载态三层完备，风格统一克制——**无需体系性改动**，仅存卡片悬停反馈等 P3 级可选增强。
- **移动端**：四层适配体系（设备三档/全局兜底/布局组件/页面级）全部实证存在，与 MOBILE-UX-GUIDELINES 六原型规范对齐；108/126 页（86%）达标，**18 个 C 级复杂页为主要欠账**，推荐「useMobileFilter 接入 + D8 卡片模式启用」两条已样板化路径分批清偿（预估 2-3 天），不动体系。


---

## 六、扩展维度分析（2026-10-09 补充：性能感知/可访问性/交互反馈/状态保持/全局细节）

> 应"是否还有其它优化用户体验的方式方法/更好的解决方案/遗漏"之问，对 UX 全景做五维度扩展扫描
> （脚本模式匹配 src 全域 + 关键实现逐点核实）。结论：**绝大多数 UX 手段已实现**，真实遗漏仅 4 项轻缺口 + 1 项产品决策。

### 6.1 性能感知（7 项已实现 / 0 缺口）

| 手段 | 实现状态 |
|---|---|
| 路由懒加载 | ✅ router/index.ts 全量 `import()` 动态导入（20 处，代码分割完备） |
| 顶部路由进度条 | ✅ permission.ts（NProgress，路由切换反馈） |
| 搜索防抖 | ✅ 5 文件 19 处（useDebounceFn 等） |
| 接口缓存 | ✅ utils/apiCache.ts（TTL expireAt，6 文件 37 处消费） |
| 图片懒加载 | ✅ 11 文件 17 处（loading="lazy"/IntersectionObserver） |
| 资源预加载 | ✅ vite.config/modulepreload 4 处 |
| 虚拟滚动 | ⚠️ 仅 1 处——大表格均已分页（10-50/页），虚拟化需求弱，**评估项非缺陷** |

### 6.2 可访问性（5 项已实现 / 1 轻缺口）

| 手段 | 实现状态 |
|---|---|
| 动效减弱偏好 | ✅ **三处实现**（transition.scss `@media (prefers-reduced-motion: reduce)` 全局过渡降级 + Navbar JS matchMedia 分支 + 登录页光斑静止注释）——**§一 动效分析补记：动效体系含可访问性闭环，此前遗漏未记** |
| aria 标签 | ✅ 91 文件 255 处（表单控件/图标按钮/表格） |
| 焦点管理 | ✅ 19 文件 49 处（tabindex/对话框焦点） |
| 语义 role | ✅ 27 文件 51 处 |
| 图片 alt | ⚠️ 仅 11 文件 15 处——功能图 alt 有覆盖，**装饰性图 alt 补全为轻缺口**（可空 alt 语义亦可，实际影响低） |

### 6.3 交互反馈（4 项已实现 / 1 产品决策项）

| 手段 | 实现状态 |
|---|---|
| 危险操作确认 | ✅ 35 文件 82 处（ElMessageBox/modal.confirm） |
| 按钮 loading 防重复提交 | ✅ 66 文件 113 处（:loading 绑定） |
| 命令面板 | ✅ `components/CommandPalette/index.vue`（Ctrl+K 全局跳转，help/shortcuts 页有入口说明） |
| 删除撤销（undo） | ❌ 未实现——当前以确认框模式替代；undo 需软删+时间窗恢复的产品级设计（**产品决策项，非缺陷**；SSO 授权已有业务级"撤销"语义） |

### 6.4 状态保持（4 项已实现）

用户偏好持久化 ✅（24 文件 150 处：表格列显隐/自动刷新间隔/锁屏设置等）· keep-alive 页面缓存 ✅ · document.title 路由动态标题 ✅ · 布局滚动处理 ✅（keep-alive 场景下滚动天然保持）。

### 6.5 全局细节（4 项已实现）

主题体系 ✅（settings store 148 处，暗色/跟随系统）· i18n 全域接入 ✅（123/126 页面文件）· 系统水印 ✅（5 文件）· 全屏能力 ✅（13 文件 76 处）。

### 6.6 扩展分析结论

- **"更好的解决方案"评估**：现有实现已覆盖主流 UX 工程实践（性能感知/可访问性/反馈/状态保持/全局细节 24 项手段中 20 项落地），**无更优替代方案需要引入**；虚拟滚动与删除 undo 属"按需评估"而非"缺失"。
- **真实遗漏清单**（按影响排序）：①删除 undo（产品决策）②装饰性图片 alt 补全（a11y 轻缺口）③列表页滚动位置显式恢复（keep-alive 已部分覆盖）④高频事件节流（防抖已覆盖主场景，影响极低）。
- **动效章节修正声明**：§一 应补记 prefers-reduced-motion 三处实现——动效体系含可访问性闭环，"hover 覆盖偏少"的 P3 建议维持不变。


---

## 七、layout 层逐文件分析 + 统一动效与 UX 优化实施（2026-10-09 收尾十一）

> 应"导航、布局、iframe 等统一的动效和用户体验优化"指令，对 `src/layout` 全部 23 文件逐文件分析。

### 7.1 逐文件动效/移动端现状（扫描+精读）

| 文件 | 动效 | 移动端 | 结论 |
|---|---|---|---|
| index.vue（骨架） | 8 处 transition（侧栏折叠/遮罩） | device 三档分支 + MobileTabBar 挂载 | ✅ 良好 |
| AppMain.vue | fade-transform 路由过渡（out-in）+ keep-alive(max 20) + ErrorBoundary + el-backtop | @media ≤991 safe-area padding + iOS dvh/svh 双写 + overscroll-behavior | ⚠️ 发现 1 bug（已修，见 7.2） |
| Navbar.vue | 23 处 transition | device!=='mobile' 分支（移动端隐藏部分项） | ✅ 良好 |
| Sidebar/index + SidebarItem + Link + Logo | 2 处（折叠动画在 index.vue 骨架层） | 折叠图标条（tablet 档） | ✅ 良好 |
| TagsView/index + ContextMenu + ScrollPane + useTagsViewDrag | 10 处（标签切换/拖拽） | —（桌面特性） | ✅ 良好 |
| MobileTabBar | 1 处 + safe-bottom 环境变量 + z 层级 1003 | device==='mobile' 挂载 | ✅ 良好 |
| Settings/index.vue | 8 处（抽屉） | responsiveDevice 三档分支 | ✅ 良好 |
| TopNav / TopBar | 7 处 | — | ✅ 良好 |
| **InnerLink/index.vue**（iframe 容器） | ❌ 加载完成瞬间突现（无过渡） | ❌ 高度魔数 94.5px 不含移动端 TabBar/safe-area | 🔧 本批修 1 项 + 1 观察项 |
| IframeToggle/index.vue | v-show 切换（无过渡，iframe 重载代价大——合理） | — | ✅ 合理 |

### 7.2 本批实施（2 项低风险修复，均通过 vue-tsc 0 + eslint 0 + 三视口 11/11 PASS）

1. **AppMain 移动端 copyright padding 覆盖 bug 修复**：`.app-main:has(.copyright) padding-bottom:36px` 无媒体限定，specificity 后序覆盖了移动端 `max(60px, safe-area+40px)` 兜底 → TabBar 遮挡 copyright/内容底部；修复 = @media 块内显式补 `:has(.copyright)` 版本（`max(76px, safe-area+56px)`，为 copyright 本体让位）。
2. **InnerLink iframe 加载淡入**：loading 遮罩消失与 iframe 内容呈现同帧触发，视觉突现——iframe 加载完成置 loaded 态，`opacity 0→1 300ms ease` 过渡淡入。

### 7.3 观察项（记录不动，改动风险 > 收益）

1. **InnerLink 高度魔数 94.5px**：与 AppMain header 体系（50 navbar + 34 tags = 84）不一致，且移动端 TabBar 高度未计入——iframe 页底部可能溢出/留白 ~10px。正解 = 改 CSS flex 自适应（去 JS clientHeight 计算），但 iframe 页为低频内链菜单且 height 链路涉及 copyright 让位逻辑，**留观察项待有实际反馈再动**。
2. **iframe 标签切换 v-show 无过渡**：iframe 重载代价大，fade 会放大空白期——维持现状合理。
3. **resize 监听未节流**：仅 set 一个字符串，代价可忽略。

### 7.4 验证链

`vite build` → `cp dist → stepby-axum/frontend-dist` → `cargo build`（embedded include 重编，曾遇 exe 被运行进程占用 os error 5——先停后端再编）→ 计划任务拉起 → **ux-compat-verify.mjs 三视口 1366/820/768：11/11 PASS**（tabbar=false / labelPolluted=false / overflow=+0 零污染）。


---

## 八、设计专家评审（§§一~七 的设计视角深化，2026-10-09 收尾十二）

> 以 UI/UX 设计专家视角（WCAG 2.2 / 设计 token / 微交互参数规范）对全站做体系级审计。
> 口径：脚本审计 src 全域（views/components/layout）+ EP 默认 token 对比度实算 + tool/gen 专项精读。

### 8.1 设计 token 审计——结论：token 化程度极高

| 审计项 | 结果 | 判定 |
|---|---|---|
| 硬编码色值（样式声明 #hex） | 仅 **3 文件 11 处**（#0d1117 系为 gen-preview-code 的 GitHub Dark 代码主题语义色；#222/#666/#777 集中于工具页） | ✅ 优秀——色彩几乎全走 EP 语义变量 + Tailwind token |
| Tailwind 任意值间距 `-[Npx]` | 263 处，**96% 为 8px 基线（或 4px 半步）倍数**（w-[200px]×46 / w-[240px]×34 / w-[160px]×14 等，多为表格列宽/面板宽的语义尺寸） | ✅ 符合 8px 模数 |
| 过渡时长分布 | 0.2s×63 + 0.3s×24 + 0.25s×7 = **94 处在 0.2-0.3s 规范带**；0.15s×14（微交互快档，可接受）；0.6s/2s/0.4s 各 1 处偏长（定位改进项） | ✅ 95% 符合 |
| 微交互属性 | 22 文件存在 width/height/margin 等布局属性过渡（应改 transform/opacity 走 GPU）——**P3 性能优化项** | ⚠️ 可选优化 |

### 8.2 WCAG 2.2 对比度核查——发现 1 项系统性问题（EP token 决定）

| 场景 | 对比度 | AA 判定 |
|---|---|---|
| 正文 `--el-text-color-primary` #303133 / 白 | **13.02:1** | ✓（4.5:1 要求） |
| 常规 #606266 / 白 | **6.11:1** | ✓ |
| **次级 #909399 / 白**（`text-secondary` 系 token，全站 55 文件 164 处） | **3.08:1** | ⚠️ **仅达 AA 大字/UI 组件（3:1），不达正文 4.5:1** |
| **次级 #909399 / 卡片头 #f5f7fa** | **2.87:1** | ✗ **低于 3:1 UI 标准** |
| 占位 #a8abb2 / 白 | 2.30:1 | ✗（占位符语义豁免有争议，建议同步调） |
| 暗色次级 #a3a6ad / #141414 | **7.56:1** | ✓（暗色体系反而达标） |

**推荐方案 A（token 级一处修复，全站生效）**：覆盖 `--el-text-color-secondary: #6f7279`——
- 白底 **4.82:1** ✓、卡片头 **4.49:1** ✓（双背景达 AA 正文）
- 与 regular #606266 的层级差 1.29 仍可辨识（视觉层级保留）
- 影响面：164 处显式使用 + EP 内部次要文本（表头/日期/分页等）全局变深一档——**体系级视觉变化，需用户过目后实施**
- 备选：#74777e（白底 4.48，卡头 4.18——视觉变化更小但卡头差 0.32 未达标）
- 方案 B（保守）：仅"正文级次级文本"场景逐处改用 regular——工作量大不建议；方案 C（维持现状）：辅助信息非正文从严解读可豁免——记录待定

### 8.3 tool/gen 代码生成模板专项（用户点名）

**现状（工程质量高）**：preview.vue 具 Prism 12 语言高亮 + v-copyText 复制 + filterable 文件选择 + aria-label + el-empty 空态；index.vue 标准 CRUD；createTable 列编辑表格（max-height 420）。

**更好的设计（按收益排序，均未实施待拍板）**：
1. **预览文件切换升级**：10+ 生成文件（entity/mapper/service/controller/vue/sql…）当前 select 下拉平铺——建议左侧**按目录分组的文件树/分组 Tab**（entity|mapper|service|controller|前端|sql 五组），选中态记忆；移动端退化为横向滚动 Tab 条。
2. **代码行号**：Prism line-numbers 插件（`prismjs/plugins/line-numbers`）——生成代码的审阅/沟通按行引用必需。
3. **createTable 列编辑增强**：①列名重复/类型非法的**行内即时校验**（当前提交期校验）②列**拖拽排序**（sortablejs，TagsView 已有同源依赖）③列数多时的表格虚拟化（>30 列场景）。
4. **index.vue 批量生成**：多选批量下载的进度反馈（当前单次请求）——批量 >5 表时建议进度条/分批提示。
5. **移动端**：pre 代码块天然横滚 ✓、dialog 全局 95% 兜底 ✓——合规；文件树在移动端折叠为 select（与现状一致）。

### 8.4 统一优化方案清单（本轮全部分析汇总，按优先级）

| 优先级 | 项 | 层 | 状态 |
|---|---|---|---|
| P1 | `--el-text-color-secondary` → #6f7279（AA 达标，全站生效） | token | **待拍板**（视觉全站变化） |
| P1 | C 级 18 页 useMobileFilter 接入（§四建议 1） | 页面 | 待排期 |
| P2 | tool/gen 预览文件树 + 行号 | 页面 | 待拍板 |
| P2 | layout 观察 3 项（InnerLink 高度魔数/iframe 过渡/resize 节流） | layout | 观察中 |
| P3 | 22 文件布局属性过渡改 transform/opacity | 全局 | 可选 |
| P3 | 卡片类页 hover 反馈（§四建议 4） | 页面 | 可选 |
| P3 | 装饰图 alt 补全（§六 6.2） | 全局 | 可选 |


---

## 九、UI 全栈专家团流程实施 + Redis 默认 local 档切换（2026-10-09 收尾十三）

### 9.1 专家团 SOP 执行记录（主理人编排，三成员产出）

| Phase | 成员 | 产出结论 |
|---|---|---|
| 1 视觉 | frontend-design-architect | **方案 A 定稿**：亮色 token `#6f7279`（白底 4.82/卡头 4.49 双达 AA，层级差 1.29 可辨）；暗色显式钉住 `#a3a6ad`（7.56:1 已达标，阻断继承泄漏）；规范补一条"避免 secondary/regular 同行并排" |
| 2 体验 | ux-ui-designer | 18 页分批：**第一批 8 页**接入（patToken/notice/operlog/logininfor/job/config/role/message-channel——真实高频列表页）；**暂缓 6 页**（report/webHook/oauth×2/tenant-nav/reportBoard——列表形态特殊待设计）；**不接入 4 页**（flow-designer 只读提示、lock 维持、TenantDomainPanel 折叠分区、createTable 分步堆叠）；验收标准四条（断点内收起 CLS≈0 / 跨越恢复 / 桌面逐字节一致 / aria-expanded）；gen 预览三端渐进方案 |
| 3 工程 | frontend-engineer | 实施 3 项（见 9.2），vue-tsc/eslint 全绿，patToken 按预案核实跳过（无 showSearch ref，硬造=假状态） |

**主理人独立复验**：vue-tsc 0 + eslint 0 + 关键 diff 抽查（token 位置/暗色作用域对齐 html.dark、一页接入模式、行号自实现注释）+ build 验证链 + 三视口 11/11 PASS + e2e 全量回归。

### 9.2 工程实施明细（9 文件）

1. **token 修复**（`src/assets/styles/element-ui.scss`）：`:root, html.light { --el-text-color-secondary: #6f7279 }` + `html.dark { --el-text-color-secondary: #a3a6ad }`——位置经查证在 EP 默认变量之后（dark/css-vars.css → element-ui.scss 引入顺序）；暗色作用域对齐项目 useDark 挂载 `html.dark`。
2. **7 页 useMobileFilter 接入**（体验第一批去掉 patToken）：role/notice/operlog/logininfor/job/config/message-channel——每页 2 处机械改动（import + `useMobileFilter(showSearch)`，showSearch 来自 useCrudTable 解构后锚定插入），模板/逻辑零改动。
3. **gen 预览增强**（preview.vue）：①**代码行号自实现**（flex 两列，行号列与代码列同行高逐行对齐，横向滚动由代码列自担行号保持可见——prismjs line-numbers 在按需引入链下不可用，零新依赖）②**文件下拉五组分组**（el-option-group：后端 Java/前端 Vue/SQL/XML/其他，按路径后缀+目录关键词分桶）。

### 9.3 Redis 默认 local 档切换（同批：配置级一行修复）

**动机实证**：本批验证链中 Docker Desktop 未运行 → 后端 Redis 连接超时退出（Result 1）——单机开发启动被硬依赖卡死。

**发现**：项目已内置共享态三档机制（`[cache].mode = auto/local/redis`，settings.rs CACHE_MODES + resolve_mode + 启动守卫 + LocalStore/RedisStore 双实现 + S1 双写权威层）——**local 档零外部依赖**（token/验证码/黑名单/锁/幂等全部 sys_shared_kv 等三表承载）。

**实施**：`config/config.toml` 既有 `[cache]` 段 `mode = "auto"` → **`mode = "local"`**（注释含生产切回指引）。曾犯 duplicate key（插入新段与既有段撞）——TOML 解析错直接暴露，改走既有段。**CACHE_MODE 环境变量可覆盖（容器场景无需改文件）**。

**验证**：启动日志「共享态档位：local（业务同库承载，无 Redis 依赖）」+ 登录链路（captcha 200 → login 签发 → getInfo admin）+ 三视口 11/11 + e2e 全量回归（结果见下）。**单机开发从此无需 Docker**；生产多实例改 `mode = "redis"` + REDIS_URL 无缝切回。

### 9.4 遗留与批次后续

- 第二批 6 页接入（report/webHook/oauth×2/tenant-nav/reportBoard）待体验设计后实施。
- gen 预览完整文件树（桌面三栏）为 P2 后续批次；本批已交付行号+分组两个即时收益项。
- 22 文件布局属性过渡改 transform/opacity（P3）与装饰图 alt 补全（P3）维持候选项。


### 9.5 e2e 回归收敛轨迹与根因链（c6→c12，七轮全量实证）

| 轮 | 结果 | 事件与修复 |
|---|---|---|
| c6 | 1924/3 | local 档首轮：功能5 ×2 + 功能66 tag=markup |
| c7 | 1924/2 | 功能66 修复（nth(1)→文件名文本定位——option-group 重排实证）；功能5 防御（dismissAllOverlays）无效 |
| c8r | 1920/3 | skipTour 2500ms + dismissAllOverlays tour 分支仍无效；功能53 rows=0 新面孔 |
| c9r | 1924/3 | click 成功（elementFromPoint 诊断未触发）但三弹窗全挂——**前端无 JS 错误、API 全正常** |
| c10r | 1890/10 | **环境劣化爆发**（c8r/c9r/c10r 连跑未重启后端——04:02 时段基础页 rows=0、断言 -34，纪律违反实证） |
| c11 | 1928/1 | 重启后端：60/53/61 全恢复；15s 窗口救活合规/归档；仅 verify 弹窗仍挂 |
| **c12** | **1930/0** | **韧性重试生效（未渲染→清浮层→重点击），全绿收口** |

**功能5 根因链（三层复合，探针五轮实证）**：①链数据 12149 行持续增长（链感知保留 7 天窗稳态前只增不减）→ verify-chain API 2.3-8s 波动跨过原 6s 窗口；②e2e 多段累积状态（tour 延迟弹出逃过 1s 窗口的 skipTour——local 档列表加载更快使时序漂移）偶发吞点击（探针单流程 37ms+2052ms 全通=产品代码无 bug）；③「每轮全量前重启后端」纪律违反放大为环境劣化（c10r）。

**修复集**：①功能66 文件名文本定位（分组免疫）②三弹窗等待 15s ③功能5 韧性重试（未渲染→dismissAllOverlays→重点击）④skipTour 2500ms ⑤dismissAllOverlays 扩展 tour 分支 ⑥elementFromPoint 拦截者诊断（点击失败可视化）。

**教训入档**：①CWD 漂移连环坑（heredoc python 写错仓/vite dev 找错 node_modules/e2e 启动 MODULE_NOT_FOUND）——**所有跨仓命令显式 cd 前缀**，grep -c 零匹配返回 1 勿当失败；②连续全量必重启后端（三连跑即劣化）；③TOML 段插入前先 grep 既有段名（[cache] duplicate key）；④e2e 失败诊断优先级：test-report.json evidence（slow/console/shot）> fail-*.png 截图 > 探针复现（elementFromPoint 枚举拦截者）> 逐层假设。

**e2e 终基线：1930 ✅ / 0 ❌**（c12，local 档 + token 修复 + 7 页接入 + gen 增强 + 韧性修复集全生效）。
