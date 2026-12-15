# 质量批次 b505 — URL 查询标量收敛、重复键与页面级读取

- 日期：2026-12-15
- 起点：根 `45b9a80` / 前端 `dff3c8c` / 后端 `459c3ac`（三仓 clean）
- 性质：前端 URL query 的标量类型、重复键、保存搜索回落与页面级读取；后端零改动

## 1. 扫描取证

b504 收口了 URL 查询的自有键、原型键和签名碰撞。本轮继续沿同一输入面查“值的形状”，
发现写侧、读侧和页面级读取仍有不同的宽松点：

| 扫描面                        | 结果                                                  | 判定                                                                                         |
| ----------------------------- | ----------------------------------------------------- | -------------------------------------------------------------------------------------------- |
| `buildUrlQuery` 写查询对象    | 只判 `string/number/boolean`，未拒绝 `NaN`/`Infinity` | 地址栏可出现 `?deptId=NaN`；不可分享的值被当成筛选条件                                       |
| `buildUrlQuery` 保留 existing | 非查询键直接 `String(v)`                              | 数组变 `a,b`、对象变 `[object Object]`，读侧再次挡掉前先污染 URL                             |
| `readUrlQueryInto` 布尔字段   | 只特判 number / pageNum，布尔字段落到底部原样赋值     | `boolean` 字段被写成字符串 `'false'`，声明类型与运行时值分叉                                 |
| `readUrlQueryInto` 字符串字段 | 任意非对象值直接赋值                                  | `?userName=a&userName=b` 的 `string[]` 被塞进 `userName`；`transParams` 会发成 `userName[0]` |
| `hasOwnUrlQuery`              | 只判“键存在且非空”                                    | `?pageNum=abc`、`?tags=a&tags=b` 明明不可注入，却压过保存搜索，用户看到默认筛选              |
| `views/sso/consent`           | `(route.query[k] as string) \|\| ''`                  | 重复 `scope` 得到数组，`scope.split(...)` 在渲染期抛 `TypeError`                             |
| `views/monitor/operlog`       | `String(q.businessType)`                              | 重复键被折成 `'0,1'`，请求一个不存在的业务类型                                               |
| `views/system/user/profile`   | `String(activeTab)`                                   | 数组被折成 `'a,b'` 后回落；虽不崩，但把“非法输入”和“不存在的页签”混成一种                    |

影响面：用户打开分享链接、手工改地址栏、重复参数、刷新恢复或从审计大屏带筛选跳转时，
筛选值可能被注成错误类型、保存搜索提前失效，SSO 同意页甚至会被重复参数直接打断。

## 2. 缺陷取证

1. **布尔值往返不对称**：`buildUrlQuery({onlyMine:false})` 写出 `'false'`；
   `readUrlQueryInto({onlyMine:true}, {onlyMine:'false'})` 旧实现把字符串原样写入，
   得到 `onlyMine === 'false'`（truthy）。b504 的测试甚至把这个形状签成了期望值。
2. **重复键进入标量字段**：Vue Router 对 `?userName=a&userName=b` 给 `string[]`；
   旧读侧只挡对象容器，字符串字段会接住数组，后续 `transParams` 按对象展开成
   `userName[0]=a&userName[1]=b`，后端按单值 `userName` 绑定，筛选自然不生效。
3. **判定与注入不同源**：`hasOwnUrlQuery` 只看键存在，`readUrlQueryInto` 还会做数值/
   分页/对象校验。`?pageNum=abc` 被判定为“带了”，用户页因此跳过保存搜索，复位后
   只剩默认值；这是 b504 注释里“谓词说有、注入却没发生”的遗留形状。
4. **写侧非有限数**：`buildUrlQuery({deptId: NaN})` 旧实现写出 `deptId=NaN`；下一次读侧
   虽然会拒绝，但地址栏已经被污染，分享出去仍是坏链接。
5. **SSO 重复参数崩溃**：`/sso-consent?clientId=a&scope=openid&scope=profile` 的
   `q('scope')` 返回数组，`form.scope` 被赋成数组，`computed` 中
   `(form.value.scope || '').split(/\s+/)` 对数组调用 `.split`，页面渲染失败。

## 3. 方案比较

| 方案                                                                       | 做法                                       | 结论                                                                     |
| -------------------------------------------------------------------------- | ------------------------------------------ | ------------------------------------------------------------------------ |
| A. 只在 `readUrlQueryInto` 补布尔分支                                      | 修一个字段类型                             | 不采用：数组、写侧非有限数、判定谓词仍然错                               |
| B. 读侧抽 `coerceUrlQueryValue`，读值与 `hasOwnUrlQuery` 共用（采用）      | 一个纯函数负责标量/类型/分页收敛           | **采用**：判定与注入同源，避免“说有却没注入”                             |
| C. 写侧继续 `String(v)`，交给读侧过滤                                      | 只修读                                     | 不采用：地址栏和分享链接已经脏，读侧只能事后补救                         |
| D. 写侧抽 `isShareableUrlQueryValue`，existing 与 src 都只保留标量（采用） | 有限数字 + 字符串 + 布尔                   | **采用**：写出去的就是读得回来的                                         |
| E. 页面级读取各自 `typeof === 'string'`                                    | 每个页面写一遍                             | 不采用：SSO、operlog、profile 会再次出现多个严格度                       |
| F. 导出 `readUrlQueryScalar` 给页面级读取点共用（采用）                    | 只取单个标量，数组/对象/空串返回 undefined | **采用**：三处页面读取同一把尺，重复键不再折成 `a,b`                     |
| G. 把数组当成多值筛选并扩展 `transParams`                                  | 支持重复参数                               | 不采用：当前页面查询对象没有数组消费方，改变序列化形状会波及现有后端绑定 |

## 4. 落地

### F1 `utils/queryUrl.ts`：写侧只保留可分享标量

- 新增 `isShareableUrlQueryValue`：字符串非空、数字有限、布尔才进入 URL。
- `buildUrlQuery` 的 `existing` 与 `src` 两个循环共用该判据；数组、对象、`NaN`、
  `Infinity` 不再被 `String(v)` 折成 `a,b` / `[object Object]` / `NaN`。

### F2 `utils/queryUrl.ts`：读值与判定共用 `coerceUrlQueryValue`

- 新增哨兵 `INVALID_QUERY_VALUE` 与收敛函数：
  - 拒绝 `string[]`、对象、`null`、空串；
  - `pageNum`/`pageSize` 继续走 `toPositiveInt`；
  - 布尔字段只接受 `true`/`false` 与 URL 里的 `'true'`/`'false'`，回填布尔；
  - number 字段保留往返无损校验；
  - string 字段接受标量并显式 `String()`，不再原样塞数组；
  - 缺省值 `undefined`/`null` 只接受原始标量。
- `readUrlQueryInto` 只在该函数返回非哨兵时赋值并计数。
- `hasOwnUrlQuery` 改为“至少有一个值可注入”，不再把畸形键当成“带了”。

### F3 页面级单值读取共用 `readUrlQueryScalar`

- 新增导出 `readUrlQueryScalar(value)`：单个字符串/有限数字/布尔转字符串，空串、
  数组、对象、`null`、`NaN` 返回 `undefined`。
- `views/sso/consent.vue` 的 `q()` 改走该函数；重复 `scope` 不再进入 `.split`。
- `views/monitor/operlog/index.vue` 的 `applyRouteQuery` 改走该函数；重复
  `businessType`/`status` 不再被折成 `'0,1'`。
- `views/system/user/profile/index.vue` 的 query 兜底改走该函数；数组页签按“未提供”
  回落，不再依赖 `String(array)` 的偶然安全。

## 5. 验证

| 命令                   | 结果                                                                                                                                                                                                                                   |
| ---------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| URL + SSO 同意页判据   | **2 files / 55 tests passed**（queryUrl 51、consent.ticket 4）                                                                                                                                                                         |
| URL 影响面             | **3 files / 133 tests passed**（queryUrlAuthority 22、useCrudTable 103、routeParamNumber 8）                                                                                                                                           |
| `npm run lint`         | 0 errors / 0 warnings（`--max-warnings=0`）                                                                                                                                                                                            |
| `npm run build:prod`   | PASS；3676 modules transformed，产物已生成                                                                                                                                                                                             |
| `npm run check:budget` | PASS：首屏 JS 437.3/480KB、全部 JS 1907/1950KB、单 chunk 257.9/300KB、首屏 CSS 36.6/40KB、全部 CSS 114.3/120KB、单图 126.4/140KB                                                                                                       |
| `npm run typecheck`    | **环境阻断**：`vue-tsc` 在约 1.1GB 处 OOM（`NewSpace::EnsureCurrentCapacity` / `Zone`）；将本轮改动 stash 后的基线同样 OOM，确认非本轮代码引入。用仅含 `queryUrl.ts` / `queryUrl.test.ts` / `validate.ts` 的临时配置定向检查，**PASS** |
| 后端                   | 零改动（`459c3ac` 不变）                                                                                                                                                                                                               |

新增判据覆盖：非有限数、existing 数组/对象、布尔往返、重复键数组、数值/字符串字段的
数组与对象拒绝、畸形页码不触发保存搜索、`readUrlQueryScalar` 的数组/对象/空串/NaN，
以及 SSO 同意页、operlog、profile 三处接线反查。

## 6. 同类横向检索

| 维度         | 检索键                         | 命中与判定                                                                             |
| ------------ | ------------------------------ | -------------------------------------------------------------------------------------- |
| URL 写侧     | `buildUrlQuery`                | 唯一实现；existing/src 两侧统一标量白名单                                              |
| URL 读侧     | `readUrlQueryInto`             | 唯一实现；数值、布尔、字符串、对象容器、分页共用收敛函数                               |
| URL 判定     | `hasOwnUrlQuery`               | 与读侧共用 `coerceUrlQueryValue`，不再只看键存在                                       |
| 页面级 query | `route.query[k]` / `String(q.` | SSO、operlog、profile 三处改 `readUrlQueryScalar`；其余 `toPositiveInt`/类型守卫已安全 |
| 重复键       | `string[]` / `Array.isArray`   | 新增 `readUrlQueryScalar` 与读侧 `Array.isArray(raw)` 两道闸                           |
| 保存搜索     | `hasOwnUrlQuery`               | 谓词收紧后，畸形深链才会回落保存搜索                                                   |

## 7. 已知边界

- 本轮按约定只跑变化面与影响面，不执行全量测试；全量周期按“每十轮一次”执行。
- 缺省值为 `undefined` 的可选数值字段没有类型信息，`readUrlQueryInto` 仍只能接受原始
  标量；当前列表页的数值筛选都有默认值或走 `toPositiveInt`，未引入按字段名的猜测。
- 布尔字段只接受规范字面量 `true`/`false`；`1`/`0`/`yes` 不猜，避免把业务字典值
  误读成布尔。
- 数组查询字段仍未接入 URL 序列化；当前页面查询对象没有数组消费方，强行扩展会改变
  分页/多选页面的地址栏形状。
- 未做真人浏览器手工验收；SSO 重复参数、URL 类型收敛由纯函数与静态接线反查锁定。
- 全量 `vue-tsc` 在当前 Windows 会话因内存上限 OOM；已用改动前基线复现，属于环境限制，
  不是本轮类型改动。lint、Vite 构建和变化面测试均通过。

## 8. 提交、悬挂提交与 graphify

- 前端提交：`23e1757 fix(frontend,b505): harden URL query scalar round-trip and page reads`。
- 提交时 lint-staged 在当前 Windows 会话因提交限额两次失败（`eslint --fix` spawn 后 OOM），
  产生 `049807a`、`16d4293`、`5af1b99`、`e5f1826`、`d952256` 五枚自动备份；已用归档
  wrapper `1c0e4b1` 全部接回 `refs/archive/lint-staged-backups`，基线由 323 增至 328。
- 最终 `python scripts\dangling_audit.py`：根仓 11、前端 26、后端 4，合计 **41 枚**；
  基线=有；归档引用逐枚覆盖 **328 枚**；**无新增不可达提交**，审计绿灯。
- `graphify update .`：**44414 nodes / 93107 edges / 1652 communities**；增量重提取
  **18/2689** 个变化文件，产物在 `graphify-out/`（被 `.gitignore` 忽略，不入库）。
  warning 仍是 2 个 `.sql` 缺 `tree_sitter_sql`；464 个已保存标签、1652 个社区，
  228 个按 hub 重命名，属于 graphify 的既有标签刷新行为。

## 9. 文件清单

- 修改：`stepby-vue/src/utils/queryUrl.ts`
- 修改：`stepby-vue/src/utils/queryUrl.test.ts`
- 修改：`stepby-vue/src/views/sso/consent.vue`
- 修改：`stepby-vue/src/views/sso/consent.ticket.test.ts`
- 修改：`stepby-vue/src/views/monitor/operlog/index.vue`
- 修改：`stepby-vue/src/views/system/user/profile/index.vue`
