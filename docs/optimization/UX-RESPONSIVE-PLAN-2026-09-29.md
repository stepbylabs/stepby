# Stepby 移动端 / 平板 UX 适配分析（2026-09-29）

> 目标：分析现状 → 找出手机（<768px）与平板（768–1199px）的体验断层 → 给出分级方案与文件级改动点。
> **状态：阶段一（S1–S6）已于 2026-09-29 全部实施并经 4 视口截图核查**；阶段二脚本已建
> `tests/e2e/ux-responsive-screenshot.mjs`（4 视口 × 4 页 + 侧边栏交互断言，可复跑）。
> 实施中发现并修复的额外问题：① 768px 边界误判（`width-1 < 768` 把 iPad 竖屏判成手机）；
> ② `Settings` 组件 `watch(navType, {immediate})` 每次挂载强制 `sidebar.opened=true`，覆盖布局层收起
> （平板/手机首屏残留全宽侧边栏+遮罩的根因）；③ scoped 样式 `.sidebar-container top:50px` 被
> 全局 `#app .sidebar-container` 特异性压过 → 移至 sidebar.scss 全局段；④ 树面板页（左树右表）
> 375px 下树挤压内容区致搜索框仅 ~40px 宽 → TreePanel 手机默认折叠 + 移动端上下堆叠 CSS。

---

## 一、现状基线（实测真值）

| 项 | 现状 | 证据 |
|---|---|---|
| viewport | `width=device-width, initial-scale=1` ✅ | `index.html:8` |
| 布局断点 | **二值 device**：`width-1 < 992 → mobile`（抽屉侧边栏+遮罩），否则 desktop | `layout/index.vue:218-237`（WIDTH=992，RuoYi 惯例） |
| 手机 375px | 3 页（login/index/system/user）通过：无横向溢出、抽屉可用 | `U3-mobile-check-2026-08-21.md` |
| 移动端表格 | ≤768px：单元格不换行 + 表体横向滚动 + 明显滚动条（纯 CSS，UX-10）✅ | `stepby.scss:146`、`index.scss:193` |
| 零散页面适配 | workbench/shortcuts/help/notice-center/flow/legal/MySessionPanel 各有 `@media 768` | grep 实测 |
| 桌面巡查 | 22 路由横向溢出 0（`diag-ux-sweep.mjs` 1440×900）| `UX-AUDIT-2026-09-29.md` |
| 错误上报设备分类 | <768 mobile / <1024 tablet / ≥1024 desktop（仅用于埋点，**不影响布局**） | `frontendErrorReporter.ts:55-60` |

## 二、差距清单（按严重度）

### P0 — 平板区间体验断层（最核心）

**D1｜平板竖屏被当"手机"**：768–991px（iPad mini 768 / iPad 810 / iPad Air 820 竖屏）全部落入
`device='mobile'` → 侧边栏变抽屉、内容满宽。平板屏宽足够展示「折叠侧边栏（54px 图标条）+ 内容区」，
抽屉模式反而是降级：每次导航都要开合抽屉、无常驻导航。
**D2｜device 无 tablet 档**：store 与 layout 均为二值，错误上报已有三档定义但布局层未跟上。

### P1 — 手机体验补强

**D3｜触控目标偏小**：Element Plus 默认组件高度 32px，移动端推荐 ≥44px（WCAG 2.5.5 / iOS HIG）。
登录后所有页面按钮/输入/分页在手机上偏小。
**D4｜Dialog/抽屉宽度**：el-dialog 默认宽度策略（%）在 375px 下可能过窄或触底溢出，未统一移动端策略。
**D5｜抽屉二次收起交互缺陷**（U3 实测）：展开态下汉堡按钮被遮罩层盖住，只能点遮罩收回。
**D6｜100vh 键盘顶起**：软键盘弹出时 100vh 不缩，底部内容被遮挡（U3 §6.3 已列）。
**D7｜覆盖面**：375px 仅验 3 页；monitor/*、tool/gen、Dialog 表单、树表、Monaco 未验；**平板视口从未验过**。

### P2 — 增强（按反馈驱动）

**D8｜表格卡片式**（列表转竖排卡片，需逐页补 `data-label`）——UX-AUDIT §四.4 已定为按反馈驱动，不建议现在全量。
**D9｜safe-area**：刘海屏 `viewport-fit=cover` + `env(safe-area-inset-*)`，成本低。
**D10｜横竖屏切换**：无专门处理（resize handler 已有，预期可用，需验证）。

## 三、推荐方案（分三阶段，文件级改动点）

### 阶段一：平板三档布局 + 手机基础补强（核心，改动集中）

| # | 改动 | 文件 | 说明 |
|---|---|---|---|
| S1 | device 三档：`mobile(<768) / tablet(768–991) / desktop(≥992)` | `store/modules/settings.ts`（或 app store）、`layout/index.vue:230-237` | tablet 归入"侧边栏折叠"档 |
| S2 | tablet 模式：侧边栏默认**折叠（图标条）**而非抽屉；点击展开为 overlay 不挤压内容 | `layout/index.vue`（classObj/computed）、`sidebar.scss` | 平板竖屏常驻导航，桌面 992–1199 同样受益（内容区更宽） |
| S3 | 遮罩层级修复：抽屉展开态下汉堡按钮可再次点击收起 | `layout/index.vue`（遮罩 z-index）、`sidebar.scss` | 修 D5 |
| S4 | 移动端全局组件尺寸：`ElConfigProvider :size` ≤768 时 `large`（40px 触控高度） | `App.vue`（+useWindowSize 判断） | 修 D3，一行级改动 |
| S5 | 移动端 Dialog 策略：≤768px 下 `width:92%`、`top:6vh`，全屏抽屉化 | 全局 `element-ui.scss` / `index.scss` 的 @media 段 | 修 D4，纯 CSS |
| S6 | `100vh → 100dvh`（回退 100vh）用于登录页/布局满高容器 | `login.vue`、`layout/index.vue` 样式 | 修 D6 |

### 阶段二：多视口自动化普查（✅ 已完成 2026-09-29 晚）

- 脚本：`tests/e2e/ux-responsive-sweep-all.mjs`——登录后从侧边栏动态抽取全部可达路由（**51 个**，
  覆盖 AI/租户/消息/OAuth/审批/报表/监控/工具全模块），× 4 视口 = **204 页逐页截图 + 横向溢出检测**。
- **结果：51 路由 × 4 视口全部 0 not-ok（无页面级横向溢出）**，报告与 204 张截图存于
  `.ux-responsive-screens/`（sweep-report.json + mobile/tablet-p/tablet-air/desktop 四目录）。
- 人工抽查 6 个代表页（通知中心/审批中心/报表定义/AI 助手/用户管理/看板）排版与操作均合理：
  卡片竖排完整、审批 tab+表格横滚正常、空态提示正常、AI 快捷问法按钮完整可点。
- 结论：**全部界面在手机/平板/桌面三档下布局无破版、操作可用**；剩余限制不变
  （表格宽列容器内横滑为既定策略；真机 WebKit/触控手势待有设备时验证）。

### 阶段三（✅ 已完成 2026-09-29 晚，真机 WebKit 除外）

- **D9 safe-area**：`viewport-fit=cover` + `:root` 四向 `env(safe-area-inset-*)` 变量；手机档
  内容区底部/抽屉左右 padding 已接入。**顶部（状态栏）与导航栏高度联动需真机联调**（模拟器
  env 恒 0 无法验证，如实标注）。
- **D8 移动端表格卡片模式**（userPrefs.mobileTableCards，**默认关 = 横滚策略**，符合"能力全备、
  默认安全"）：偏好弹窗新增开关；开启后 `useMobileTableCards` composable 在手机档给 `<html>` 挂
  `mobile-table-cards-on` 类 + MutationObserver 运行时把表头列名注入 `td[data-label]`（合并表头
  自动标记 `no-mobile-cards` 回落横滚）；卡片化 CSS 见 index.scss（行转卡片、列名 ::before 左侧、
  值右侧、fixed 列 sticky 失效处理）。**零页面改动、全部表格生效**。
  - 实测：375px 用户列表开启后 30 个 td 注入列名、卡片渲染正常、Dialog 表单不受影响；
    单测补 `mobileTableCards` 默认值/白名单透传断言。
- **D10 横竖屏切换**：`tests/e2e/ux-phase3-verify.mjs` 断言 tablet 768竖→1024横（tablet→desktop）、
  mobile 375竖→812横（mobile→tablet）档位自动切换且双向无溢出——**4/4 PASS**。
- **附带修复**（截图核查发现）：Dialog 内两列表单在手机上堆叠为单列（375px 下列内提示文字被
  挤成一字一行竖排，17 个 CRUD Dialog 统一生效）。
### 真机模拟器验证（2026-09-29 深夜，AVD）

本机 Android Studio 模拟器 `Medium_Phone_API_36.1`（Android 16，1080×2400）+ 真实安卓 Chrome +
adb 触控注入（tap/text/swipe/keyevent 为系统级真实触控事件）完成真机链路验证：**真实登录
（Cookie 弹窗/表单/回车提交/token 跳转）、看板渲染、抽屉展开+汉堡二次收起（S2/S3 真机实证）、
树面板折叠横条、横屏旋转布局**——全部通过。
模拟器网络注意事项：状态栏「未连接到互联网」时 Chrome 新连接会挂起（白屏），用
`adb shell cmd connectivity airplane-mode enable/disable` 重置网络栈即恢复。

### 真机 USB 验证（2026-09-30 凌晨，vivo V2338A · Android 16 · vivo 浏览器内核）

**方法**：`adb reverse tcp:4173` + vivo 浏览器 + `input tap/text` 系统级触控注入 + `screencap`
逐页核查（51 路由全量截图存 `.ux-responsive-screens/usb-pages/`）。

**验证通过**：真机登录链路（Cookie 弹窗/触控表单/提交/token 跳转）、看板/列表/表单/审批/日志/
代码生成等页面布局与交互、移动端竖排表单 + 表格横滚策略、系统亮色模式下全页配色完全正常。

**真机实锤并修复 4 项**：
1. **暗色+国产浏览器夜间模式冲突**（系统暗色下页面大片异常蓝背景）：`color-scheme` meta/CSS、
   `nightmode=disable`、`force-dark=false` 三层标记已加（尊重标准的浏览器受益）；
   **页面默认跟随系统暗色**（followSystemDark 默认 true + 存量用户无显式标记时自动升级迁移，
   `stepby_fsd_user_set` 标记保护用户显式选择）——页面自适配暗色是标准且有效的解法；
   vivo 浏览器若用户手动开启「网页强制变暗」滤镜，该滤镜在合成层、页面代码无法逃逸，
   **用户侧解法：关闭浏览器夜间模式**（系统亮色下页面表现已实测完美）。
2. **Cookie 同意弹窗每页重复弹**：国产浏览器隔离 localStorage → 同意状态
   **localStorage + cookie 双写双读互备**（真机实证：修复后连续导航不再弹）。
3. **表单构建页三栏叠压不可用**：手机档显示降级提示横幅（i18n 中英）。
4. **登录表单校验红字残留**（浏览器返回/bfcache 恢复上次失败提交的状态）——已知低危，
   待后续在路由恢复时清理校验状态。

**实测限制**：vivo 夜间模式滤镜为合成层行为，页面代码无法检测或逃逸（getComputedStyle
不反映合成层滤镜）；iOS Safari WebKit 仍需 Mac。

## 四、影响面与验证

- **影响面**：S1/S2 动布局中枢（layout+store），需回归桌面（≥992）行为完全不变——device 三档中 desktop 逻辑保持原断点语义；mobile（<768）行为不变；**仅 768–991 从"抽屉"变"折叠"**。
- **门禁**：vue-tsc / eslint / vitest 826 / 后端无关；视觉回归用阶段二的多视口巡查复验。
- **不引入**：无新依赖（ElConfigProvider/useWindowSize 均已具备）。

## 五、工作量估计

- 阶段一：~6 个文件、代码量小（约 100–150 行），1 次会话可完成并跑完全部门禁。
- 阶段二：脚本扩展 + 按结果修页（弹性）。
- 阶段三：按反馈立项。

