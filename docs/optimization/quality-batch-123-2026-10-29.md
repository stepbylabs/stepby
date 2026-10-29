# 质量批次 b123（2026-10-29，增量轮）：布局树移出首屏（懒加载）+ 构建警告修复

> 档位：**增量轮**（上一次全量 b120，下一次全量 b130；b121/b122/b123 均为增量轮）。
> 本批改动面：`stepby-vue` 的 `router/index.ts`（Layout 静态导入 → 异步 loader）、
> `store/modules/permission.ts`（Layout 来自 router 的单一出口）、
> `layout/components/ErrorMonitor/index.vue`（无效动态导入 → 静态导入 + `push().catch()`）、
> 新增 `utils/routerStaticImport.guard.test.ts`、`scripts/check-perf-budget.mjs`（第二个内容哨兵）、
> `perf-budget.json`（预算收紧）、`tests/e2e/main.mjs`（F147 + F12 恢复步骤修复）；
> 根仓台账、AGENTS、TESTING、RUN-RECIPE、基线。
> `stepby-axum` **零改动**（只接收重建的前端产物）。本批**未增删门禁**（仍 82 把），
> 未跑全量 battery（增量轮口径；受影响与静态/文档面判据逐把实跑，见 §4）。

## 1. 立项（先量后写）

b120 恢复路由级分包、b121 收敛图标与 i18n 之后，首屏仍有 **500.6KB(gzip) JS + 52.3KB CSS**。
先盘"首屏里还剩什么、哪些是登录页根本不需要的"，再决定动哪一块：

| 候选 | 勘察结论 | 本批动作 |
|---|---|---|
| 布局树（sidebar/navbar/tags-view/设置抽屉） | **真缺口**：`router/index.ts` 顶层 `import Layout from '@/layout/index.vue'`，而 `router` 被 `main.ts` 静态导入 ⇒ 整棵布局树进入**初始依赖图**。b120 实测 router chunk 120.7KB(gzip)/399.7KB(raw)，其中 `__vite__mapDeps` 仅 5.6KB(gzip)——**大头是 Layout 树** | 本批实现（异步 loader） |
| 登录页不需要布局树 | 事实：`/login`、`/privacy`、`/401` 等免登录页不渲染 `.app-wrapper`；未登录用户不应为布局付流量 | F147 判据 |
| `ErrorMonitor` 的 `import('@/router')` | **无效写法**：router 由 `main.ts`/`permission.ts`/`plugins/tab.ts` 静态导入，动态导入**不可能**把它拆成独立 chunk。构建器自 b120 起每轮输出 `[INEFFECTIVE_DYNAMIC_IMPORT]`（`/tmp/b120_build*.log` 实测），该写法只把"兜底"长在一个永不触发的分支上 | 本批修复 + 形状锁 |
| 首屏 CSS 52.3KB | 其中 **9.7KB(gzip)** 是布局专属样式（`layout-CBwcP3Sm.css` 63,256B raw / 9,958B gzip）；随 Layout 懒加载后不再对登录页下发 | 本批实现 |
| 图标目录 / i18n 语言包 | 已在 b121 收敛（首屏哨兵命中 0；en-US 动态加载） | 不动 |
| `singleJsChunk*` / `*Total*` | 构建卫生栏，b120 起分栏；本批 **1867.5/1950KB**（分包后总量略增属预期，见 §4） | 不动 |

## 2. 实施

### 2.1 Layout 改为异步 loader（单一出口）

```ts
// src/router/index.ts（import 之后、constantRoutes 之前）
export const Layout = () => import('@/layout/index.vue')
```

- `constantRoutes` / `dynamicRoutes` 里所有 `component: Layout` 保持不变；
  `store/modules/permission.ts` 仍从 `@/router` 取 `Layout`（单一出口），
  不再直接 `import('@/layout/index.vue')`。
- 为什么不是"把每个已登录路由都改成异步"：`router.onError` 的 chunk 失败兜底
  （`isChunkLoadError → 整页刷新`）已经覆盖该路径；Layout 是唯一"登录后才需要"的
  **整棵树**，拆它收益最大、改动面最小。
- 登录后由 vue-router 在进入首个已登录路由时解析 loader；`F147 ③` 以
  `performance.getEntriesByType('resource')` 实证"登录后该 chunk 真的被请求 + 侧栏可见"，
  `F147 ④` 实证"已登录深链刷新可恢复（无白屏、无错误页）"。

### 2.2 `ErrorMonitor` 的无效动态导入（构建警告的根）

```ts
import router from '@/router'
...
router.push('/monitor/frontendError').catch(() => {
  ElMessage.error(t('common.requestFailed'))
  window.location.assign('/monitor/frontendError')
})
```

- 原写法 `import('@/router').then(({ default: router }) => router.push(…))` 的注释声称
  "router chunk 动态加载失败时兜底"——但 router **始终在初始依赖图里**，动态导入不可能失败
  于"chunk 加载"，而真正会失败的 `router.push`（守卫中止/目标组件解析失败）反而没人接。
- 修法把兜底挂在**真的会拒绝**的那一步（`push().catch()`），并在 catch 里
  `ElMessage` + `location.assign` 兜底（与站内其它"失败必须可见"的口径一致）。
- 形状锁 `src/utils/routerStaticImport.guard.test.ts`：生产码（`.ts` + `.vue` 的 `<script>` 区间，
  排除 `*.test.ts`）出现 `import('@/router')` ⇒ 违规；注释/字符串里的示例不误报
  （匹配原文、用 `muteNonCode` 等长掩码确认 `import` 关键字在代码区），并配"差异法活性"。

### 2.3 预算新增第二个内容哨兵（体积判据看不见"为什么变大"）

`check-perf-budget.mjs` 原有 `iconCatalogInInitial`（哨兵 `IceCream`，b121）。本批加：

```js
export const LAYOUT_SHELL_SENTINEL = 'app-wrapper'
// R102-PERF-014 布局树进首屏（哨兵命中数）必须为 0
```

- **两种失败必须分开**（b121 教训）：哨兵命中首屏 ⇒ 真实回归（判红）；
  全部产物里都找不到 ⇒ **判据输入坏了**（`[FATAL]` + EXIT=2），不得读成"干净"。
- `perf-budget.json` 预算按实测收紧：`initialJsGzipKb` 560 → **480**、
  `initialCssGzipKb` 60 → **40**（换尺与重设基线同批，收紧方向由实测 424.3/34.9 支撑）。

## 3. 盘上变异（每条只红自己那条腿，还原后逐字节相同）

| 变异 | 改法 | 实测结果 |
|---|---|---|
| A 缺陷形状还原 | `router/index.ts` 改回 `import Layout from '@/layout/index.vue'` + 重建 | perf **EXIT=1**：`PERF-011 首屏 JS 500.5/480`、`PERF-012 首屏 CSS 52.3/40`、`PERF-014 布局树进首屏 = 1`；F147 **② 红**（`hits=["router-DeWskFh7.js"]`、`loaded=true`），①③④ 照常绿（`/tmp/b123_mut_a_f147.log`）。还原后 `diff -q` 相同 + 重建，预算 10/10 绿 |
| B 哨兵输入坏 | `LAYOUT_SHELL_SENTINEL` 改成不存在的串 | `node scripts/check-perf-budget.mjs` ⇒ **EXIT=2** + `[FATAL] 布局树哨兵「…」在全部产物里都找不到：无法证明分包口径（判据输入坏了…）`（`/tmp/b123_mut_b.log`）；还原 `diff -q` 相同 |
| C 动态导入复发 | 在 `src/utils/navigation.ts` 末尾追加 `void import('@/router')` | 守卫 **4 条中恰 1 条红**：`expected [ 'utils/navigation.ts:19' ] to deeply equal []`；还原 `diff -q` 相同后 4/4 绿 |

变异 A 同时给出两条独立证据：**体积判据**（三项超限）与**浏览器判据**（登录页真的请求了布局
chunk）各自只在自己那条链上转红——只加预算是"数字变了"，只加浏览器判据是"某页多了一个请求"，
两者合起来才证明"布局树确实被拉回首屏"。

## 4. 最终字节上的权威读数

先跑提交前钩子要做的动作（`eslint --fix` + `prettier --write` 改写本批 8 个文件），
再重建嵌入产物 `index-DqTdWOHM.js` / `layout-BvqUIken.js` 并覆盖 `stepby-axum/frontend-dist`，
下列判据**全部读同一枚入口**（段首预检自证"新鲜且与服务一致"）：

- **perf-budget 10/10**：首屏 JS **424.3 / 480KB(gzip)**、首屏 CSS **34.9 / 40**、
  全部 JS 1867.5/1950、单 chunk 258.4/300、全部 CSS 111.5/120、图标哨兵 0、布局哨兵 0；
  `--selftest` **23/23**（`/tmp/b123_final_perf2.log`、`/tmp/b123_perf_selftest.log`）。
  相对 b122：首屏 **500.6 → 424.3（−76.3KB gzip，−15.2%）**、CSS **52.3 → 34.9（−17.4KB）**；
  布局 chunk `layout-BvqUIken.js` 156,391B raw / **46.0KB(gzip)**，布局 CSS 63,256B raw / **9.7KB(gzip)**；
  `router-*.js` chunk 不再存在（router 自身并回入口，入口 161,359B raw / 63.1KB gzip）。
- **vitest 189 文件 / 1870 例 EXIT=0**（相对 b122 +1 文件 / +4 例 = 新增守卫 4 条；
  `Test Files 189 passed` / `Tests 1870 passed` 由 runner 给，`/tmp/b123_vitest_final.log`）。
- **`vue-tsc` EXIT=0（0 error）** / **`eslint .` EXIT=0**（`/tmp/b123_tsc_final.log`、`/tmp/b123_eslint_final.log`）。
- **main 受影响 6 功能 = 56/56、❌0**（F5 13 + F12 6 + F33 16 + F36 11 + F146 5 + F147 4 = 55，
  另有 F0 注册表自检 1 条；入口 `index-DqTdWOHM.js` / 161,359 字节，段首预检"新鲜且与服务一致"；
  F147 四条：① 布局 chunk 唯一定位 `layout-BvqUIken.js` ② 登录页 `loaded=false`
  ③ 登录后 `loaded=true` + 侧栏可见 ④ 深链刷新无白屏；`/tmp/b123_main_final.log`）。
- **deep 定点 M5 = 27✅ / M87 = 95✅，合计 122✅ / ❌0**（`/tmp/b123_deep_m5_final.log`、
  `/tmp/b123_deep_m87_final.log`；两段段首预检同读一枚入口）。
- **a11y 全站 56 路由 / PASS=560 / FAIL=0 / `A11Y_EXIT=0`**（`/tmp/b123_a11y_final.log`，
  段首预检同读一枚入口；本批改了每条已登录路由的挂载方式，故全站复跑而非按"可访问名没变"推断）。

## 5. 同批修复（预先存在的问题，实测暴露）

1. **F12「切回中文」恢复步骤命中了别的下拉菜单**（本批子集跑暴露，与 b123 改动无关）：
   原选择器 `.el-dropdown-menu__item:not(.is-disabled)` 取全局第一个——当本用例前面跑过
   F5（导出/链校验/合规报告等对话框）后，DOM 里仍驻留着标签页右键菜单，实测第一个命中是
   隐藏的 `"1 Operation Log"`（0×0），`waitFor(visible)` 对它必然超时 ⇒ 恢复步骤静默失败，
   把整条后续链路留在英文（同轮 F33/F36 的文案判据连带红 8 条）。
   取证实录（临时诊断后已还原）：`[diag12b] items=[{"text":"1 Operation Log","w":0,"h":0,…},
   {"text":"Simplified Chinese","w":147.9,"h":32,…}, …]`。
   修法：**可见 + 语言文案**双重限定
   （`.el-dropdown-menu__item:not(.is-disabled):visible` + `hasText: /^(Simplified Chinese|简体中文)$/`）。
   两向证据：修前 `--feature=5,12` 1 红、修后 20/20；修前完整子集 48/56、修后 56/56。
2. **新守卫自身的类型错误**：`vue-tsc` 报 `TS2322/TS18048`（`expect(sample).toBeTruthy()`
   不会为 TS 收窄），改为 `if (!sample) throw new Error(…)`；`vue-tsc` 0 error。
3. **F147 的判据条数口径**：单跑时"总计 5"含 F0 注册表自检 1 条，F147 本体是 **4 条**；
   台账与 AGENTS 一律写"F147 4 条（+F0 共 5）"，不得把 F0 算进功能本体。

## 6. 边界与负结论

- **不做"全站路由级预取"**：Layout 是唯一"登录后才知道需不需要"的整棵树；再往下拆
  sidebar/navbar 的收益不足 5KB 且会引入更多 chunk 往返。
- **不做 SW 预缓存布局 chunk**：登录页不需要它，预缓存等于把首屏成本从网络搬到下载队列。
- **`mount` 时的布局 CSS**：随 `layout-*.css` 懒加载，首帧无布局样式——登录页不受影响；
  已登录页面在 chunk 解析完成前由路由守卫的挂载序保证（F147 ④ 实证无白屏/无错误页）。
- **`INEFFECTIVE_DYNAMIC_IMPORT` 的历史**：该警告自 b120 起每轮构建都出现（`/tmp/b120_build*.log`
  四条实测），但没有任何判据读构建日志，所以静默了三个批次；本批以**形状锁**（禁动态导入）
  而非"扫描构建输出"收口——前者是代码事实，后者依赖构建器文案。
- **已知缺口**：`router-*.js` 消失后，"router 模块在哪个 chunk"没有独立判据；当前由
  F147 ①②（布局 chunk 唯一 + 登录页不请求）间接覆盖。若将来有人把 `main.ts` 的 router
  导入改成动态，需另立判据（本轮未发生，登记为观察项而非欠账）。

## 7. 提交与悬挂

- `stepby-vue`：`911a47d`（生产码 + 守卫 + e2e + 预算 + 配置）。提交前
  `git write-tree` = `82e6bb25fbe92a5fac83290630b2b37d365629ea`，提交后 `HEAD^{tree}` **逐字符相同**
  ⇒ 钩子在提交时一字未改。
- 根仓：`7dcf8c2`（本台账 + AGENTS/TESTING/current-baselines + `stepby-vue` gitlink）；
  提交前后树哈希同为 `5390b4d92d2ba94ee1c2ac3cbf4046ca4eeee88b`。`stepby-axum` 零改动不提交
  （`frontend-dist` 被 gitignore）。
- 悬挂提交：本轮 lint-staged 新备份 `d061f13880a84a0e6485973c0979d4b310fe24fb`（`d061f13`），
  其 `^{tree}` = `82e6bb25…`（与提交后 `HEAD^{tree}` 逐字符相同）、`git diff --name-only d061f13 HEAD`
  = **0 文件** ⇒ 结构上未携带任何未提交内容；以 `git commit-tree HEAD^{tree} -p 1097f21 -p d061f13`
  并入 `refs/archive/lint-staged-backups`（新 tip `84acc4343f9115a9e43ffdc593e2c5ca786b794f`），
  `archived` **58 → 59 枚**逐枚 `rev-list` 核对；证据写进 `dispositions`（60 条）后
  `--update-baseline` 走登记通道落盘，复跑三仓审计 **0 枚新增**、`✅ 无新增不可达提交`
  （`/tmp/b123_dang2.log`）。仍剩的 1 枚 `b4cf85f` 是已登记的归档提交；清理不可逆、处置留人工裁定。
