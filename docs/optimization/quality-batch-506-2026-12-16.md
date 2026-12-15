# 质量批次 b506 — 页面级 query 标量收敛、重定向类型守卫与接线反查

- 日期：2026-12-16
- 起点：根 `ad5cf0f` / 前端 `23e1757` / 后端 `459c3ac`（三仓 clean）
- 性质：前端剩余页面级 URL query 读取、重定向类型谓词与守卫接线；后端零改动

## 1. 扫描取证

b505 收口了 `buildUrlQuery` / `readUrlQueryInto` 与 SSO 同意页、操作日志、个人中心三处页面级读取。
本轮按同一输入面复查**剩余页面级 `route.query` 直读点**与相关类型断言：

| 扫描面                              | 结果                                                              | 判定                                                                                         |
| ----------------------------------- | ----------------------------------------------------------------- | -------------------------------------------------------------------------------------------- |
| `views/oauthlogin.vue` redirect    | 两处 `route.query.redirect as string`，另有 `typeof === 'string'` | 重复键是数组，`as string` 是类型谎言；error/handoff/token/username 也是手写判断              |
| `layout/index.vue` tour             | 四处 `if (route.query.tour)`                                      | 数组恒 truthy，`?tour=a&tour=b` 会被当成“重看引导”并触发清参                               |
| `views/error/401.vue` noGoBack      | `if (route.query.noGoBack)`                                       | 同属标记型 query，空串/数组的语义未与标量口径统一                                           |
| `views/tool/gen/index.vue` t        | `Array.isArray(raw) ? raw[0] : raw`                               | 与 `readUrlQueryScalar` 同义的手写副本；重复键取第一项，和“数组即非法”的口径不一致           |
| `views/tool/recording/index.vue` id | `Number(Array.isArray(raw) ? raw[0] : raw)`                       | 裸 `Number()` 把长数字串折成指数；`routeParamNumber.guard.test.ts` 判红                      |
| `views/login.vue` redirect          | `(newRoute.query && newRoute.query.redirect) as string \| undefined` | 同一断言形状，数组可进入 `redirect` ref                                                      |
| `views/tool/gen/editTable.vue`      | `query: { t: Date.now(), pageNum: route.query.pageNum }`          | 回列表原样透传 `pageNum`，重复键把数组写回地址栏                                             |

`transParams` 的数组展开问题本轮不改：b505 已明确不扩展数组查询序列化，当前页面查询对象没有
数组消费方，后端 Axum `serde_urlencoded` 也不支持 `Vec` 查询绑定，改变序列化形状会波及现有绑定。

## 2. 缺陷取证

1. **tour 数组 truthy**：`/dashboard?tour=a&tour=b` 在 vue-router 里是 `string[]`，
   `if (route.query.tour)` 为真，`watch`、`clearTourQuery`、`onMounted` 四处都按“带了”处理；
   用户只是改坏链接，却会被强制拉起新手引导。
2. **401 noGoBack 标记口径不一**：`?noGoBack=1&noGoBack=2` 是数组 truthy，`back()` 走
   `push('/')`；空串与 `null` 也从未按“没带”统一说明。
3. **oauthlogin / login 的 redirect 断言**：`route.query.redirect as string` 把
   `string[]` 伪装成 `string`。`isSafeRedirect` 运行时虽有 `typeof` 防护，但类型声明说谎，
   调用方无法靠类型检查发现形状错误，也容易在下一轮复制出无防护版本。
4. **recordingId 裸 Number**：`views/tool/recording/index.vue` 用
   `Number(Array.isArray(raw) ? raw[0] : raw)` 读深链参数，越过 b73 起的路由数字闸门；
   本轮影响面首跑即被 `routeParamNumber.guard.test.ts` 判红。
5. **gen `t` 手写副本**：`Array.isArray(raw) ? raw[0] : raw` 是 b505 已否定的“数组取第一项”
   口径；重复 `t` 会按第一项触发 `onActivated` 刷新。
6. **editTable pageNum 透传**：`?pageNum=1&pageNum=2` 从编辑页返回列表时，数组被原样塞回
   路由 query，形成 `?pageNum=1&pageNum=2` 的循环传播。

## 3. 方案比较

| 方案                                                                 | 做法                                   | 结论                                                                                   |
| -------------------------------------------------------------------- | -------------------------------------- | -------------------------------------------------------------------------------------- |
| A. 每个页面各写 `typeof === 'string'`                                | 逐页补判断                             | 不采用：严格度再次分叉，b505 已收口过一轮                                              |
| B. 复用 `readUrlQueryScalar` 收单值，新增 `hasUrlQueryValue` 收标记   | 标记 = 单个非空标量                    | **采用**：标量与标记共用同一把尺                                                       |
| C. 标记型 query 继续用 truthiness                                    | 保持 `if (route.query.tour)`           | 不采用：数组恒 truthy 的真实缺陷仍在                                                   |
| D. `isSafeRedirect` 改为类型谓词 `path is string`                     | 去 cast，靠类型谓词收窄                | **采用**：零运行时变化，消除 `as string` 谎言                                          |
| E. recordingId 走 `readUrlQueryScalar` + `toPositiveInt`              | 复用既有数字闸门                       | **采用**：与 `routeParamNumber.guard` 同源，守卫转绿                                   |
| F. 为 `transParams` 扩展数组查询序列化                                | 支持多值筛选                           | 不采用：无数组消费方，后端绑定形状不支持，超出本轮范围                                |
| G. 只修守卫判红点，不处理 tour / 401 / editTable / login              | 最小改动                               | 不采用：同类 truthy 与断言问题分散在四处，留到下一轮仍会复发                          |

## 4. 落地

### F1 `utils/queryUrl.ts`：新增 `hasUrlQueryValue`

- 实现为 `readUrlQueryScalar(value) !== undefined`：单个字符串、有限数字、布尔算“带了”；
  空串、数组、对象、`null`、`undefined`、`NaN` 算“没带”。
- 注释写明不能写 `if (route.query.tour)` 的原因：重复键数组恒 truthy。

### F2 `utils/redirect.ts`：`isSafeRedirect` 改类型谓词

- 签名由 `boolean` 改为 `path is string`；`resolveLoginTarget` 去掉 `redirect as string`。
- 运行时判定逻辑不变，零行为变更。

### F3 页面级读取统一

- `views/oauthlogin.vue`：新增 `redirectTarget()`，内部用 `readUrlQueryScalar` 收单值后交给
  `isSafeRedirect`；`error`、`handoff`、`token`、`username` 全部改用 `readUrlQueryScalar`；
  两处登录成功后的回跳都走 `redirectTarget()`，删除两处 `route.query.redirect as string`。
- `layout/index.vue`：`decideAutoTour`、`watch(() => route.query.tour)`、`clearTourQuery`、
  `onMounted` 四处改用 `hasUrlQueryValue(route.query.tour)`。
- `views/error/401.vue`：`back()` 改用 `hasUrlQueryValue(route.query.noGoBack)`。
- `views/tool/gen/index.vue`：`t` 改 `readUrlQueryScalar(route.query.t)`，删除手写
  `Array.isArray` 分支。
- `views/tool/recording/index.vue`：`recordingId` 改
  `toPositiveInt(readUrlQueryScalar(route.query.recordingId))`，不再裸 `Number()`。
- `views/login.vue`：`route` watcher 改
  `redirect.value = readUrlQueryScalar(newRoute.query.redirect)`，去掉 `as string | undefined`。
- `views/tool/gen/editTable.vue`：回列表的 `pageNum` 改
  `readUrlQueryScalar(route.query.pageNum)` 后再透传。

### F4 判据与反查

- `utils/queryUrl.test.ts` 新增 `hasUrlQueryValue` 值域用例（`'1'`、`'0'`、`0`、`false`
  为真；空串、数组、对象、`undefined`、`null` 为假）。
- 新增接线反查：oauthlogin 不得出现 `route.query.redirect as string`；401/tour/gen/recording
  必须出现对应 helper；editTable 的 `pageNum` 必须经 `readUrlQueryScalar`；login 不得保留
  `as string | undefined`。

## 5. 验证

| 命令                                    | 结果                                                                                                                                                                         |
| --------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| 核心判据                                | **2 files / 61 tests passed**（`queryUrl.test.ts` 53、`redirect.test.ts` 8）                                                                                                 |
| 影响面（变化链路）                      | **7 files / 202 tests passed**（queryUrl 53、redirect 8、queryUrlAuthority 22、useCrudTable 103、routeParamNumber 8、tourOnce 4、consent.ticket 4）                           |
| 扩大影响面（读取改动页面的守卫）        | **21 files / 159 tests passed**（login/oauthlogin/401/layout/gen/editTable/recording 相关守卫与组件测试）                                                                     |
| 定向 `vue-tsc`（4 个纯 TS 文件）        | PASS（`queryUrl.ts`、`queryUrl.test.ts`、`redirect.ts`、`validate.ts`，临时 tsconfig 仅纳入这 4 个文件）                                                                      |
| `npx prettier --check`（10 个改动文件） | PASS                                                                                                                                                                         |
| `npx eslint --max-warnings=0`（10 文件）| 0 errors / 0 warnings                                                                                                                                                        |
| `npm run build:prod`                    | PASS；**3676 modules transformed**，25.94s                                                                                                                                   |
| `npm run check:budget`                  | PASS：首屏 JS 437.4/480KB、首屏 CSS 36.6/40KB、全部 JS 1907.2/1950KB、单 chunk 257.9/300KB、全部 CSS 114.3/120KB、单图 126.4/140KB、字体 0/100KB、第三方脚本 0/0           |
| 文档门禁                                | **见 §6**，写文档后复跑结果记录在提交说明                                                                                                                                     |
| `npm run typecheck`                     | 整仓 `vue-tsc` 在当前 Windows 会话约 1.1GB 处 OOM（b505 已用改动前基线复现）；本轮改为对纯 TS 改动文件做定向 `vue-tsc`，PASS；`.vue` 改动由 ESLint、Vite 构建与守卫测试覆盖，详见 §7 已知边界                             |
| 后端                                    | 零改动（`459c3ac` 不变）                                                                                                                                                     |

新增判据覆盖：`hasUrlQueryValue` 的标量/数组/对象/空串/`null` 值域，以及 oauthlogin、401、
layout tour、gen、recording、editTable、login 七处页面接线反查。

## 6. 同类横向检索

| 维度         | 检索键                                              | 命中与判定                                                                                             |
| ------------ | --------------------------------------------------- | ------------------------------------------------------------------------------------------------------ |
| 页面级直读   | `route.query.`                                      | 剩余命中全部经 `readUrlQueryScalar` / `hasUrlQueryValue` / `toPositiveInt`；`editTable` 本轮补齐         |
| 路由对象别名 | `to.query` / `from.query` / `.query[`               | `permission.ts` 仅整对象透传（保留 `redirect`）；`consent.vue` 走 `readUrlQueryScalar`；其余无直读      |
| 类型断言     | `.query as Record` / `as string`                    | `useCrudTable` 与 `user/index.vue` 的整对象断言均交给 `readUrlQueryInto`（b504/b505 收口）；login 本轮去掉 |
| 数字参数     | `Number(route` / 路由数字守卫                        | `routeParamNumber.guard.test.ts` 8 tests 全绿；recording 改走 `toPositiveInt`                           |
| 标记型 query | `if (route.query.` / `route.query.tour`             | tour、noGoBack 改用 `hasUrlQueryValue`；其余条件判断均经标量函数                                        |
| 写回地址栏   | `query: {` / `buildUrlQuery`                        | `editTable` 透传的 `pageNum` 改标量；其余写回走 `buildUrlQuery` / `readUrlQueryScalar`                  |
| 重复键数组   | `Array.isArray(route` / `Array.isArray(raw)`         | 页面层已无手写 `Array.isArray` 分支，全部收敛到 `readUrlQueryScalar`                                    |

## 7. 已知边界

- 本轮按约定只跑变化面与影响面，不执行全量测试；全量周期按“每十轮一次”执行。
- `transParams` 对数组的展开行为保持不变：当前无数组查询消费方，后端绑定也不支持 `Vec`。
- `operlog` 的 `watch(() => [route.query.businessType, route.query.status])` 仍保留原始
  数组取值作为依赖源：回调内 `applyRouteQuery` 会再过 `readUrlQueryScalar`，重复键只触发
  一次空转，不产生错误筛选；改成标量依赖不会减少重算，因此不动。
- `notice-center` 的 `toPositiveInt(route.query.id)` 未再包 `readUrlQueryScalar`：
  `toPositiveInt` 自身对数组返回 0，已是安全数字闸门，与 `gen/index.vue` 的 `pageNum` 同尺。
- `login.vue` 的 `redirect` ref 下游仍只有 `resolveLoginTarget` 一个消费点，运行时安全由
  `isSafeRedirect` 的 `typeof` 保证；本轮把上游读取改成标量后类型与运行时一致。
- 未做真人浏览器手工验收；本轮改动均为纯读取/类型/接线层，由单测、静态反查与构建锁定。
- 整仓 `vue-tsc` 在当前 Windows 会话 OOM 属 b505 已复现的环境限制，非本轮类型改动。

## 8. 提交、悬挂提交与 graphify

- 前端提交：`fe204d1 fix(frontend,b506): converge remaining page-level query reads and redirect guard`。
  本次 `lint-staged`（eslint --fix + prettier --write）正常完成，未产生自动备份提交。
- 根仓提交：本台账 + `CHANGELOG.md` + `docs/optimization/dangling-audit-baseline.json`。
- 后端零改动，`459c3ac` 保持不变，工作树 clean。
- 悬挂提交：提交时 `lint-staged` 仍留下 1 枚 pre-commit 备份 `1a08322`（树 `479e3dc` 与最终提交
  `fe204d1` 逐字节相同）；已用归档 wrapper `a79716c`（树同 HEAD，父提交为旧 wrapper `1c0e4b1`
  与 `1a08322`）接回 `refs/archive/lint-staged-backups`，并在 baseline `dispositions` 登记证据。
  最终 `python scripts\dangling_audit.py`：根仓 11、前端 26、后端 4，合计 **41 枚**；
  归档引用逐枚覆盖 **329 枚**；无新增不可达提交，审计绿灯。
- graphify：提交后 `graphify update .` 增量重提取 **24/2691** 个扫描文件，重建结果
  **44451 nodes / 93232 edges / 1664 communities**（b505 为 44414 / 93107 / 1652）；
  462 个已保存标签、1664 个社区，250 个按 hub 重命名；warning 仍是 2 个 `.sql` 缺
  `tree_sitter_sql`；`graphify-out/graph.json` 49,311,092 bytes，产物被 `.gitignore` 忽略，不入库。

## 9. 文件清单

- 修改：`stepby-vue/src/utils/queryUrl.ts`
- 修改：`stepby-vue/src/utils/queryUrl.test.ts`
- 修改：`stepby-vue/src/utils/redirect.ts`
- 修改：`stepby-vue/src/layout/index.vue`
- 修改：`stepby-vue/src/views/error/401.vue`
- 修改：`stepby-vue/src/views/oauthlogin.vue`
- 修改：`stepby-vue/src/views/login.vue`
- 修改：`stepby-vue/src/views/tool/gen/index.vue`
- 修改：`stepby-vue/src/views/tool/gen/editTable.vue`
- 修改：`stepby-vue/src/views/tool/recording/index.vue`
- 新增：`docs/optimization/quality-batch-506-2026-12-16.md`
- 修改：`CHANGELOG.md`