# 质量批次 b502 — 缓存形状校验、写失败内存镜像与非法日期闸门

- 日期：2026-12-15
- 起点：根 `5af11c1` / 前端 `e566d6d` / 后端 `459c3ac`（三仓 clean）
- 性质：前端 localStorage 读取链 + 日期格式化工具链；后端零改动

## 1. 扫描取证

本轮从“用户可改的本地缓存”与“展示层时间格式化”向内查，再横向扫同类读取/渲染点：

| 扫描面 | 结果 | 判定 |
| --- | --- | --- |
| `useSearchPersistence.updateQueryField` | 以 `savedQuery.value`（为空时取 `{}`）为当前值直接改字段，再 `saveQuery` | 写失败时内存已多出字段 |
| `useSearchPersistence.loadQuery` | 只判 `saved` 是对象，不判 `data` 形状、`timestamp` 有效性和未来时间戳 | 脏缓存可穿透成查询条件或永不过期 |
| `useSearchPersistence.saveQuery` | 直接把调用方的 `queryParams` 引用挂进 `savedQuery` | 调用方后续改对象会污染内存镜像 |
| `getJSONArray` 三个消费点 | `useMenuFavorites`、`useRecentViews`、`tagsView` 均只校验“是数组” | 元素为 `null`/数字/缺 `path` 时模板或 `.filter` 崩溃 |
| `RightToolbar` 列显隐 | `saved[key] as boolean` 直接赋给 `visible` | 字符串 `"false"` 被当 truthy，取消勾选记忆失效 |
| `parseTime` / `formatDateValue` | 没有 `Invalid Date` 闸门 | 脏日期渲染 `NaN-NaN-NaN` |
| `formatDate` / `formatTime` | 空白串、非法串、`NaN` 会走到数字拼接/相对时间分支 | 单元格出现 `NaN-NaN-NaN` 或 `NaN` 文案 |
| 后端 | 本轮零改动，缓存与展示均为前端面 | 无后端面 |

## 2. 缺陷取证

1. **写失败仍推进内存镜像**：`updateQueryField` 把 `savedQuery.value` 的同一个对象拿来改字段，
   再调用 `saveQuery`。`cache.local.setJSON` 在配额满/隐私模式返回 `false` 且不抛，函数返回
   `false`，但 `savedQuery.value` 已经多出新字段。调用方若先读了镜像，界面会显示一条从未落盘的筛选。
2. **缓存包络形状不受检**：`loadQuery` 只判最外层对象。`{ data: 'admin', timestamp: ... }`
   会把字符串当查询条件铺进列表；`timestamp` 缺失/`0`/字符串会让过期计算变成 `NaN`；
   远期未来时间戳会让 `elapsed` 恒为负，缓存永不过期。
3. **保存引用污染镜像**：`saveQuery(data)` 把 `data` 原引用挂进 `savedQuery`。调用方通常继续
   编辑同一个 `queryParams` 对象，内存镜像会跟着变，刷新后却回到落盘时的旧值。
4. **数组元素级脏值**：`getJSONArray` 只保证“是数组”。`[null]`、`[42]`、缺 `path` 的对象会
   进入 `Navbar` 的 `v-for`、`recordVisit` 的 `.filter`、`tagsView` 的 `addVisitedView`，
   分别抛 `TypeError`，局部存储脏数据即可打崩布局/路由后置钩子。
5. **标签缓存重复项不能提前去重**：`tagsView` 的历史重复项需要按原顺序交给
   `addVisitedView` 折叠，后者用最后一条更新 `fullPath`；在读取层提前去重会留下最早的状态，
   直接破坏 b131 的既有判据。
6. **布尔字段只做了类型断言**：`RightToolbar` 的列显隐记忆里，`"false"`、`0`、`{}` 都会被
   `as boolean` 放过；`"false"` 是 truthy，用户取消过的列下次仍然显示。
7. **非法日期没有闸门**：`parseTime` 对 `0000-00-00`、任意脏串、失效 `Date` 仍走
   `getFullYear/getMonth/...`，输出 `NaN-NaN-NaN`；`formatDate` 同理；`formatTime` 的
   `diff` 为 `NaN` 时所有相对时间分支都不命中，最后落到 `dateTimeFormat` 渲染 `NaN`。

影响面：

- 写失败镜像脏推进会让“筛选已保存”变成假象，且刷新后条件回退。
- 元素级脏值不是显示瑕疵，而是可直接打断 Navbar、最近访问、标签页恢复三条真实链路。
- 非法日期会把排障引向错误方向：用户看到的是 `NaN`，不是“这条数据没有时间”。

## 3. 方案比较

| 方案 | 做法 | 结论 |
| --- | --- | --- |
| A. 只在 `updateQueryField` 里判返回值 | 写失败后回滚字段 | 不采用：回滚需要知道旧值，且仍要先污染一次内存 |
| B. 先复制再写（采用） | `const current = { ...savedQuery.value }`，写成功才由 `saveQuery` 推进 | **采用**：与 b126“先写后改内存”同骨架，失败路径零副作用 |
| C. 只在三个数组消费点各自过滤 | 每个调用方写一遍 `filter(Boolean)` | 不采用：`[42]`/缺 `path` 仍会漏；清洗规则会分叉 |
| D. 在读取层做元素级归一（采用） | 每个 composable/store 有独立 normalize，保留各自业务字段 | **采用**：脏值在进入内存前被拦掉，模板无需防御 |
| E. 读取层提前按 path 去重 | 三个数组统一去重 | 不采用：`tagsView` 的 b131 依赖重复项顺序；只在收藏/最近访问去重 |
| F. 布尔字段接受 truthy/falsy | 保持 `as boolean` | 不采用：`"false"` 是 truthy，正是记忆失效的形状 |
| G. 只给 `parseTime` 加判断 | 修一个出口 | 不采用：`formatDate`/`formatTime` 是独立出口，必须各自有闸门 |
| H. 非法日期返回 `null`/空串（采用） | 格式化函数返回可判空值，展示层走现有兜底 | **采用**：与 `formatClockTime` 的 `—` 哨兵语义一致，不伪造日期 |

## 4. 落地

### F1 搜索条件：先复制、写成功才推进（`composables/useSearchPersistence.ts`）

- `updateQueryField` 改为 `const current = { ...(savedQuery.value || {}) }`，写失败时
  `savedQuery.value` 保持原对象。
- `saveQuery` 先做顶层快照 `{ ...data }`，payload 与内存镜像都用快照；调用方后续修改
  原对象不再污染镜像。
- 新增红灯判据：写失败后镜像仍是 `{ page: 1 }`，存储里的 `data` 也仍是 `{ page: 1 }`。

### F2 搜索条件：包络与时间戳校验（`composables/useSearchPersistence.ts`）

- 新增 `isPlainRecord`：拒绝数组、字符串、数字等非对象包络。
- `loadQuery` 校验 `raw`、`raw.data` 都是 plain record；`timestamp` 必须是有限正数。
- 远期未来时间戳超过 5 分钟容忍窗口按脏数据清理，避免 `elapsed` 恒负导致永不过期。
- `expireHours` 为 `NaN`/`Infinity`/负数时回退 24 小时，不能静默变成“永不过期”。
- 新增判据：`data` 为字符串、`timestamp` 为 `'NaN'`/`0`、时间戳在 24 小时后，均返回
  `null` 并清掉对应键。

### F3 收藏 / 最近访问：元素级归一（`composables/useMenuFavorites.ts`、`useRecentViews.ts`）

- 收藏：只接受 plain record 且 `path` 非空；`title` 回退 `path`，非法 `addedAt` 归零；
  可选 `icon`/`i18nKey` 只在非空字符串时保留；按 `path` 去重后写回清洗结果。
- 最近访问：同样校验 `path`，`fullPath`/`title` 回退 `path`，非法 `visitedAt` 归零；
  过滤 `/redirect`、`/login`、`/lock` 与空 path；按 `path` 去重并钳到 10 条。
- 两个读取函数在 `list.length !== raw.length` 时调用现有保存函数写回；写回失败不影响
  本次可用列表，下次启动会再次清洗。

### F4 标签页：元素级归一且保留历史顺序（`store/modules/tagsView.ts`）

- 新增 `normalizeView`：`path` 必须是非空字符串；`meta` 非 plain record 时归为 `{}`；
  `name`/`fullPath`/`title`/`keepAliveName` 只保留字符串；`query` 非对象时删除。
- `loadVisitedViews` 逐项归一后**按原顺序**返回，不去重；重复项仍由 `addVisitedView`
  折叠，保证 b131“最后一条 fullPath 生效”的语义。
- 判据：`[null, 42, 'oops', {path:'/ok', meta:null}, {path:'/ok'}]` 恢复为单个 `/ok`，
  `meta` 为 `{}`、`title` 为 `no-name`，且不抛。

### F5 列显隐：只接受真实布尔（`components/RightToolbar/index.vue`）

- 对象列与数组列两个恢复分支都改为 `typeof value === 'boolean'` 才赋值。
- 判据：`{ name: 'false', age: 0 }` 不再改变默认 `visible: true`，避免 truthy 字符串
  把“取消勾选”翻回显示。

### F6 日期工具：Invalid Date 闸门（`utils/stepby.ts`、`utils/index.ts`）

- `parseTime` 在 `new Date(time)` 后检查 `date instanceof Date` 且 `getTime()` 非 `NaN`，
  非法返回 `null`；`formatDateValue` 内核再加一道防御，任何调用方漏检都不会产出 NaN 串。
- `formatDate` 对空白串、非法日期、`0000-00-00`、失效 `Date` 返回空串。
- `formatTime` 对 `null`/空白串/非有限毫秒/失效日期返回空串，不再落到 `dateTimeFormat`。
- 判据：`parseTime('not-a-date')`、`parseTime('0000-00-00')`、`parseTime(new Date('invalid'))`
  均为 `null`；`formatDate` 同类输入为 `''`；`formatTime('not-a-time')`/`NaN`/非法 ISO 为 `''`。

## 5. 验证

| 命令 | 结果 |
| --- | --- |
| 变化面测试（7 文件） | **7 files / 156 tests passed** |
| 持久化与日期影响面守卫（4 文件） | **4 files / 28 tests passed**（含 `persistResult.guard` 597 文件真实树 0 违规） |
| `npm run typecheck` | PASS |
| `npm run lint` | 0 errors / 0 warnings（`--max-warnings=0`） |
| `npm run build:prod` | PASS（`✓ built in 20.41s`，3676 modules） |
| `npm run check:budget` | PASS（首屏 JS 435.9/480KB、全部 JS 1905.4/1950KB、单 chunk 257.9/300KB、首屏 CSS 36.6/40KB、全部 CSS 114.3/120KB、单图 126.4/140KB） |
| 文档门禁 | **17 PASS / 0 FAIL / 0 UNRUN**（doc / heading / mdtable / nclaim / eol / prettier） |
| 后端 | 零改动（`459c3ac` 不变） |

红灯取证：`updateQueryField` 新判据在修复前实测 **17 tests / 1 failed / 16 passed**，
失败断言为 `expected { page: 1, size: 20 } to deeply equal { page: 1 }`；修复后同文件
21 tests 全绿。

## 6. 同类横向检索

| 维度 | 检索键 | 命中与判定 |
| --- | --- | --- |
| 数组缓存 | `getJSONArray` | 3 个消费点：收藏、最近访问、标签页；全部补元素级归一 |
| 搜索缓存 | `useSearchPersistence` | 只此一处读写包络；`clearAllSearchPersistence` 按前缀清理不受影响 |
| 布尔记忆 | `as boolean` | 仅 `RightToolbar` 一处存储赋值；其余为路由 meta 语义判断 |
| 日期出口 | `parseTime` / `formatDateValue` / `formatDate` / `formatTime` | 四个出口分别有闸门；`formatClockTime` 原有有限值检查保持 |
| 标签重复语义 | `loadVisitedViews` / `addVisitedView` | 读取层保留顺序，折叠仍在 store action，b131 判据不破 |
| 持久化写结局 | `persistResult.guard` | `saveQuery` 仍走 `commitIfPersisted`，真实树 0 违规；R2 接线锁仍命中 |
| 布局影响 | `Navbar` / `workbench` / `TagsView` | 渲染测试 + 守卫 28 tests 通过；脏值不再进入 `v-for` |

## 7. 已知边界

- 本轮没有真人浏览器/移动端手工验收；缓存脏值与日期边界由单测锁定。
- 收藏/最近访问的写回是 best effort：存储不可用时本次列表仍可用，下次启动再次清洗。
- `tagsView` 不在读取层去重，避免破坏 b131；重复项仍由 `addVisitedView` 折叠。
- 非法日期统一返回 `null`/空串，由各展示点的 `|| '-'`/`—` 兜底；本轮不把所有页面改成
  统一的“无效时间”文案。
- `useSearchPersistence` 的未来时间戳容忍窗口为 5 分钟，超过即视为脏数据；这是有意口径，
  不是漏判。

## 8. 悬挂提交与 graphify

- 提交前 `python scripts\dangling_audit.py`：**合计 40 枚；基线=有；无新增不可达提交**。
  前端提交 `d7a587b` 的 lint-staged 备份 `20722ec` 与提交树逐字符相同
  （`tree=0d6d3a5`，`git diff --name-only 20722ec d7a587b` 为空），已包装归档为
  `584f9bd`；归档引用 `refs/archive/lint-staged-backups` 覆盖 archived 段登记的
  **319 枚**提交（318 → 319）。提交后复审仍是 40 枚、无新增。
- `graphify update .`：**44342 nodes / 92922 edges / 1733 communities**；
  增量重提取 26/2686 个变化文件，产物在 `graphify-out/`（被 `.gitignore` 忽略，不入库）。
  warning 仍是 2 个 `.sql` 缺 `tree_sitter_sql`、55 个非符号文件跳过，新增 1 个
  `utils/index.test.ts` 未产出符号（测试文件不是代码图节点，属预期）。

## 9. 文件清单

- 修改：`stepby-vue/src/composables/useSearchPersistence.ts`
- 修改：`stepby-vue/src/composables/useSearchPersistence.test.ts`
- 修改：`stepby-vue/src/composables/useMenuFavorites.ts`
- 修改：`stepby-vue/src/composables/useMenuFavorites.test.ts`
- 修改：`stepby-vue/src/composables/useRecentViews.ts`
- 修改：`stepby-vue/src/composables/useRecentViews.test.ts`
- 修改：`stepby-vue/src/store/modules/tagsView.ts`
- 修改：`stepby-vue/src/store/modules/tagsView.test.ts`
- 修改：`stepby-vue/src/components/RightToolbar/index.vue`
- 修改：`stepby-vue/src/components/RightToolbar/index.test.ts`
- 修改：`stepby-vue/src/utils/stepby.ts`
- 修改：`stepby-vue/src/utils/stepby.time.test.ts`
- 修改：`stepby-vue/src/utils/index.ts`
- 修改：`stepby-vue/src/utils/index.test.ts`