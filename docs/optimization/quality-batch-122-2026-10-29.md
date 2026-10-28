# 质量批次 b122（2026-10-29，增量轮）：跨标签页状态一致性 + 全局网络状态可感知

> 档位：**增量轮**（上一次全量 b120，下一次全量 b130；b121 与 b122 均为增量轮）。
> 本批改动面：`stepby-vue` 的跨标签页通道与消费侧、i18n 外部应用出口、user store 清场点、
> 网络状态组合子与横幅、`main.ts` 启动接线、F146 与三处守卫/单测；根仓文档与基线。
> `stepby-axum` **零改动**（只接收重建的前端产物）。本批**未增删门禁**（仍 82 把），
> 未跑全量 battery（增量轮口径；受影响与静态/文档面判据逐把实跑，见 §4）。

## 1. 立项（先量后写）

先盘"还有哪些链路没有判据/没有实现"，再逐条与已有能力对账，**只做确有空缺的**：

| 候选 | 勘察结论 | 本批动作 |
|---|---|---|
| 跨标签页会话/身份一致性 | **真缺口**：令牌存 Cookie（`utils/auth.ts` 用 js-cookie），Cookie 变化**不产生 `storage` 事件**；A 页登出/换号后 B 页界面仍按旧身份渲染，直到各自撞 401 | 本批实现 |
| 跨标签页语言一致性 | **真缺口**：语言存 localStorage，但只在本页生效；同一浏览器两页语言分叉 | 本批实现 |
| 全局网络状态提示 | **真缺口**：断网时页面只会在请求失败后弹零散错误；无"当前已断网"的全局信号，登录页也看不到 | 本批实现 |
| chunk 加载失败兜底 | 已有（`utils/routerError.ts` + `router.onError`，带 60s 去重窗口与双通道标记） | 不动 |
| 安全响应头 / 压缩 / 缓存头 / 导航进度 / 动态标题 | 已有（后端中间件与 `permission.ts`） | 不动 |
| 主题/尺寸跨标签同步 | 勘察后**刻意不做**：纯展示偏好，不会造成"两个标签页对数据归属判断分叉"；`useDark` 另有 `vueuse-color-scheme` 键，只同步其中一半会造出半套状态 | 登记为负结论（§6） |

缺口形状决定了实现口径：**广播必须是显式的**（Cookie 的变化天然没有事件），
**接收侧必须严格解析**（localStorage 是用户可改的外部输入），**语言的外部应用不得再落盘**
（否则两页互相回声）。

## 2. 实施

### 2.1 唯一通道 `utils/crossTab.ts`

- 键 `stepby:cross-tab`，三类事件：`session-ended{reason}` / `identity-changed{userId}` /
  `language-changed{locale}`；`at` 只用于诊断。
- `parseCrossTabEvent` 严格校验（JSON 对象 / 已知 type / `at` 有限且 > 0 / 各字段值域），
  畸形值返回 `null` 不抛——存储可能被其他页面、旧版本代码或用户手工写入。
- 写走 `webStorage.setItem`，返回是否真正落盘；广播是**尽力而为**的旁路：写不进去不回滚
  本页已完成的动作（登出本身已生效），但返回值留给单测与将来的降级提示。
- `installCrossTabSync` 只接受 `localStorage` 的广播：`event.storageArea` 是事件来源判别，
  句柄经 `webStorage.storage('local')` 取（裸访问被 b89 守卫禁止；同源 iframe 里写
  sessionStorage 也会触发同键事件，必须忽略）。取不到句柄时无法证明来源 ⇒ 忽略（fail-closed）。

### 2.2 消费侧 `utils/crossTabHandlers.ts`（含首轮实测缺陷）

- `session-ended`：免登录页直接返回；否则**纯本地收场**（`clearLocalSession()`）+
  提示 + `goLogin({redirect, reason:'cross-tab-logout'})`，**不重发远程 logout**
  （令牌已被对方删除，那条请求只会换来 401）。
- **首轮缺陷（实测）**：判"本页是否有会话"原先用 `getToken()`，而广播方在写事件前
  已经把**共享 Cookie** 删了 ⇒ 接收页刚好读到"没有会话"，把真正要处理的那条事件静默吞掉
  （F146 ② 首跑 `aLogin=false / toast=false` 而 Cookie 已被清）。修法：读**本页内存 token**
  （`useUserStore().token`），并补一条单测把"Cookie 已清、内存仍在 ⇒ 必须照常收场"钉住。
- `identity-changed`：没有令牌时不动作；同 id 不动作；不同 id ⇒ **整页重载**。理由：
  Cookie 已被替换成新账号，本页内存里仍是旧账号的 roles/permissions/用户信息，
  SPA 内重登会残留旧权限树；整页重载按新凭据重建 store、动态路由与全部 chunk。
- `language-changed`：调 `applyExternalLanguage`（只应用、不持久化，见 2.3）。

### 2.3 i18n 外部应用与防回声

- `applyExternalLanguage(locale)` 走**独立的** `externalGuard`（b119 `createLatestGuard`）：
  本地用户点击在 `setLanguage` 里 `invalidate()` 它，因此"本地点击永远赢"；
  外部事件连发时最后一条生效。
- 不落盘、不广播：对方已经落过盘；再写一次会让两页互相回声。
- `setLanguage` 成功后统一广播 `language-changed`；`LangSelect` 改为从 `useI18n().locale`
  推导当前项，删掉本地 `currentLang` 写入（外部同步后下拉必须跟着变）。

### 2.4 网络状态 `composables/useNetworkStatus.ts` + `components/NetworkStatusBanner`

- 单例状态：`installNetworkStatus()`（幂等，初值取 `navigator.onLine`，冷启动即断网时
  **没有** `offline` 事件，必须读初值）；`useNetworkStatus()` 供组件消费。
- 断网 ⇒ 显示"网络连接已断开"；恢复 ⇒ 先显示"网络连接已恢复" **4s 后自动收起**
  （不长期占住顶部）；恢复计时器在再次断网时清除。
- 文案只陈述**浏览器自报**的连通性（`navigator.onLine`），不承诺后端可达——
  后者由请求层的 5xx/超时兜底，两件事不能混成一句话。
- 横幅 `role="status"` / `aria-live="polite"` / `pointer-events-none`（不拦点击），
  挂在 `App.vue`（登录页也可见）。

### 2.5 判据与接线守卫

- **F146**（`tests/e2e/main.mjs`，注册表 1..146 连续）：
  ① 独立浏览器上下文 `setOffline(true)` ⇒ `navigator.onLine=false` + 横幅可见 +
  role/aria/pointer-events 三属性；`setOffline(false)` ⇒ "已恢复"出现后自动收起（①b）。
  ② 独立上下文两页：tabB UI 登出 ⇒ tabA 到 `/login`、**`window.__b122Alive === true`**
  （SPA 未整页重载）、Toast 可见、`Admin-Token` 已清。
  ③ 独立上下文两页：tabA 切 English ⇒ tabC 的 `<html lang>` 跟随、下拉禁用项同步
  （英文态下 `English` 禁用 / `Simplified Chinese` 可用）、tabC 未重载。
  隔离上下文是刻意的：不污染主套件的 console 捕获与登录态。
- **单测**：`crossTab.test.ts` 10（解析/广播/身份只在变化时写/监听与卸载）、
  `crossTabHandlers.test.ts` 6（含 Cookie 已清的内存态回归）、`useNetworkStatus.test.ts` 5、
  `networkStatusBanner.test.ts` 3、`crossTabWiring.guard.test.ts` 4（唯一调用点 / 不得双装 /
  `App.vue` 必须渲染横幅 / `logOut` 必须广播）；`user.test.ts` +3、`lazyLocale.test.ts` +3。
- 接线守卫的刀口按"承诺面"而不是字面量：`findCrossTabWiringGaps(sources)` 是纯函数，
  真实树 0 缺口，三个合成坏形状逐条点名；`.vue` 只取 `<script>` 且剔注释。

## 3. 盘上变异（每条只红自己那条腿，还原 `diff -q` 逐字节一致）

| 变异 | 刀口 | 预期/实测 | 凭证 |
|---|---|---|---|
| D | `crossTabHandlers.ts` 的 `if (!store.token)` 改回 `if (!getToken())`（复现首轮缺陷） | 单测 **2 红 / 4 绿**：恰"Cookie 已删、内存仍在"与"本来就没有会话"两条 | `/tmp/b122_mutD.log` |
| B-unit | `user.ts` 删 `announceSessionEnded(reason)` | 单测 **1 红 / 21 绿**：恰"logOut 广播会话结束并透传 reason" | `/tmp/b122_mutB.log` |
| C-unit | `i18n/index.ts` 删 `announceLanguageChanged(locale)` | 单测 **1 红 / 13 绿**：恰"本地切换成功时广播 language-changed" | `/tmp/b122_mutC.log` |
| A | `App.vue` 删 `<NetworkStatusBanner />` 并重建产物 | F146 **4 绿 / 2 红**：恰 ① 与 ①b；②③ 保持绿 | `/tmp/b122_mutA_run.log` |
| B | `user.ts` 删广播并重建产物 | F146 **5 绿 / 1 红**：恰 ②（`aLogin=false / toast=false`）；①③ 绿 | `/tmp/b122_mutB_run.log` |
| C | `i18n/index.ts` 删广播并重建产物 | F146 **5 绿 / 1 红**：恰 ③（`cEn=false`）；①② 绿 | `/tmp/b122_mutC_run.log` |

三次浏览器变异各自 `npm run build:embedded` + `sync:embedded` 后运行；每次还原用 `cp -p`
保留 mtime，`diff -q` 逐字节一致后进入下一次。最终恢复源码再重建，权威读数取在最终字节上。

## 4. 读数（全部本轮实测，取自最终字节）

- **vitest**：**188 文件 / 1866 例，EXIT=0**（35.67s，`/tmp/b122_vitest_postfmt.log`；
  相对 b121 的 183/1832 净 **+5 文件 / +34 例** = 新增 10+6+5+3+4 = 28 +
  `user.test.ts` +3 + `lazyLocale.test.ts` +3）。
- **vue-tsc** EXIT=0（`/tmp/b122_vuetsc_postfmt.log`）；**eslint**（src / scripts /
  tests/e2e/main.mjs / deep-e2e.mjs）EXIT=0（`/tmp/b122_eslint_postfmt.log`）。
- **F146 在最终字节上 6/6**（`/tmp/b122_main_146_postfmt.log`，入口
  `index-l5GXQl9A.js` / 162,793 字节，段首预检"新鲜且与服务一致"）。
- **受影响功能 F12/16/59 = 23/23**（`/tmp/b122_main_lang_postfmt.log`，同一枚入口；
  语言切换链路在 LangSelect 改模板后仍全绿）。
- **deep M10 = 4✅ / M30 = 8✅**（`/tmp/b122_deep_m10_postfmt.log`、`/tmp/b122_deep_m30_postfmt.log`，
  同一枚入口；M10 覆盖 i18n 完整性、M30 覆盖语言/主题/尺寸）。
- **a11y 全站 56 路由 / PASS=560 / FAIL=0**（`/tmp/b122_a11y_postfmt.log`，同一枚入口；
  `App.vue` 全局挂载新组件 ⇒ 全站复跑而不是按"可访问名没变"推断）。
- **perf-budget 9/9**：首屏 JS **500.6 / 560KB(gzip)**、首屏 CSS 52.3 / 60、
  全部 JS 之和 1858 / 1950、单 chunk 258.4 / 300、全部 CSS 109.6 / 120、
  单图 126.4 / 140、字体 0 / 100、第三方脚本 0 / 0、图标首屏哨兵 0 / 0
  （`/tmp/b122_perf_postfmt.log`；b121 首屏 499.2 → 500.6，新增两组件约 +1.4KB gzip）。
- **deps:check** 无重复（68 个依赖声明；`/tmp/b122_deps.log`）。
- `build-freshness` 在 F146/a11y/deep 三处段首预检自证（同一枚入口）。
- **未跑面及理由**：main/deep 全量、82 把电池整跑、backendlog/operlog/actgate/clickfail/
  endpcov/storm（增量轮口径）；`stepby-axum` 零改动 ⇒ 后端族判据结构性不受影响。

## 5. 同批修掉的既有缺陷（不是本批引入）

1. **b120 台账把 router chunk 的体积归因错了**：原文写"`router-*.js` 117.3KB(gzip)，
   成因 = `__vite__mapDeps` 依赖名表约 118KB(gzip)"。本批在最终产物上实测：
   router chunk **120.7KB(gzip) / 399.7KB(raw)**，其中 `__vite__mapDeps` 定义
   **15.4KB(raw) / 5.6KB(gzip)**（删掉该定义段后 chunk gzip 只降 5.6KB）；
   chunk 内实测含 `app-wrapper` / `sidebar`×50 / `navbar`×31 / `tags-view`×13 等布局标记
   ⇒ 主体是 `router/index.ts` **静态 import 的 Layout 树**（路由表的动态 import 只贡献
   依赖名表）。结论因此反过来："减少 chunk 数"并不能回收这 118KB；要压得把 Layout 改成
   懒加载或在守卫里延迟挂载，属另立批次。b120 台账两处已按实测订正。
2. **b122 自己的重构撞出的两处守卫红灯，按根修**：
   - `pwaApiCachePolicy.guard.test.ts` 原断言"`logOut` 函数体必须含 `purgeSessionSwCaches(`"，
     而清场点已抽进 `clearLocalSession()`。改为**链条判据**：`logOut` 必须经
     `clearLocalSession(`，且 `clearLocalSession` 必须含 `purgeSessionSwCaches(`——
     比原来更强（两环缺一即红），不是放宽。
   - `webStorage.guard.test.ts` 报 `crossTab.ts` 裸访问 `window.localStorage`。**没有加豁免**：
     改用通道已有的 `storage('local')` 取句柄做事件来源判别，守卫的"唯一允许文件 = 通道本身"
     不变，豁免表仍 2 条。

## 6. 已知边界与负结论

- **主题/尺寸偏好不做跨标签同步**（负结论，见 §1）：它们不改变"我是谁/我能写谁的数据"，
  且 `useDark` 的 `vueuse-color-scheme` 是第二份真相，只同步一半更坏。
- **广播是尽力而为**：存储被禁（隐私模式/站点数据被禁）时 `setItem` 返回 false，
  其他标签页不会收到事件；本页动作不回滚。
- **身份变化用整页重载**：SPA 内重登会残留旧权限树与旧动态路由；重载是唯一可靠的复位。
  代价是当前未保存表单会丢——这与"拿 B 的令牌提交 A 的数据"相比是可接受的取舍。
- **网络横幅只报浏览器连通性**，不探测后端；后端不可达由请求错误与 `/health` 承担。
- **未做跨浏览器真实断网验证**：`context.setOffline` 是 Chromium 协议级断网，
  覆盖 `navigator.onLine` 与 `offline/online` 事件；真实网卡拔线/系统代理切换的时序
  由同一组事件驱动，但本批没有第二套设备取证。
- **两条语言页签同时切换**的最终态是"最后写入者赢"（`storage` 事件按写入序到达）；
  本批不定义更复杂的合并语义。

## 7. 提交面

- 两仓提交：`stepby-vue`（源码 + 单测 + F146 + RUN-RECIPE）、根仓（AGENTS / TESTING / 台账 / 基线 +
  `stepby-vue` gitlink）。`stepby-axum` **零提交**：源码未改，`frontend-dist` 是 `.gitignore` 产物，
  只在本地重建并由 `:8080` 服务（`build-freshness` 每段预检自证"服务即产物"）。
- 提交前跑钩子动作（`eslint --fix` + `prettier --write`）→ 重建嵌入产物 → 在最终字节上复跑
  vitest / F146 / 静态面 → `TB=$(git write-tree)` 与提交后 `HEAD^{tree}` 逐字符相同。
- 悬挂提交：提交后跑 `scripts/dangling_audit.py`，新增 lint-staged 备份逐枚定性并归档，
  证据写进基线 `dispositions`；清理不可逆，处置留人工裁定。
- 悬挂提交：`1c38f31`（lint-staged 备份）`^{tree}` 与 `HEAD^{tree}` 逐字符相同、与 HEAD 差异 0 文件
  ⇒ 未携带任何未提交内容；`git commit-tree` 并入 `refs/archive/lint-staged-backups`（tip `1097f21`），
  `archived` 57 → 58，证据写进基线 `dispositions` 后 `--update-baseline` 落盘，复跑三仓 0 新增
  （`/tmp/b122_dang_final.log`）。清理不可逆，处置留人工裁定。
