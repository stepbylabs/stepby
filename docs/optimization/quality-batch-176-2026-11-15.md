# 质量批次 b176 台账（2026-11-15）

轮次：**增量轮**（全量轮排在 b180；本轮只跑变化面、影响面与静态/单测面）。
变化面两族：**Element Plus 宽写回收窄成单一实现（新增 `utils/epModel`）**、**前端类型债 237 → 0**（b175 收口时 237 条 / 89 文件）。
本批顺带修出 9 处「类型面早就指出、运行时确实存在」的真缺陷（清单见 §1.3）。

## 1 家族分析与根修

### 1.1 EP 宽写回：从「逐处断言」到「值域守卫单一实现」

**立案**：EP 的 `update:modelValue` 声明是宽联合（`el-radio-group` = `string | number | boolean | undefined`、`el-switch` = `string | number | boolean`、`el-checkbox-group` = `CheckboxGroupValueType`、`el-collapse` = `Arrayable<string|number>`），而本仓表单字段是**窄值域**（`'1' | '0'`、`'view' | 'design'`、`boolean`）。`v-model` 双向绑定时写回方向必然 TS2322——这不是注解缺失，是「控件的写回值域比业务字段宽」这条事实没有落点。

**三条可选修法与取舍**：

1. 把字段放宽成 `string` / `any` —— **放弃值域**：DOM 里任何字符串都能进模型，`status === '0'` 这类消费点与提交给后端的载荷同时失去约束；
2. 在模板里 `as` 断言 —— 把「运行时可能是非法值」藏起来，等同关闸；
3. **本批落法**：`:model-value` + `@update:model-value="守卫"`，越界值**丢弃**（受控模式下控件自己弹回原值），DEV 下留一条可归因告警。

落点 `src/utils/epModel.ts`：`writeIf` / `writeWithin` / `writeBoolean` / `writeRefField` / `writeReactiveField`。`ref` 表单与 `reactive` 表单两种都有，故各留一条入口——为了迁就工具把 `reactive` 改回 `ref` 是「为了工具动数据结构」。

**反向取证（本轮最重要的一条负结论）**：改造第一版把 `<el-tabs v-model>` 也换成 `:model-value` + 守卫写回，理由写的是「受控模式让控件自己弹回原值」。用真实 EP 组件实测**证伪**：

> 点第二个页签、父层丢弃写回 ⇒ 模型仍是 `'a'`，而页签 B 高亮、pane B 可见。

`el-tabs` 自持内部 `currentName`（点击先改自己再 emit），`modelValue` 没变化就没有 watcher 可跑 ⇒ **它不是完全受控组件**，与 `el-switch` / `el-radio-group` 相反（那两个实测会回弹，守卫写回成立）。因此：

- 四个页面的 `el-tabs` 保持 `v-model`，类型取 EP 自己的 `TabPaneName`；
- 新增静态守卫 `src/utils/epModelTabs.guard.test.ts`：真实树 `el-tabs` 不得出现 `:model-value` / `v-bind:model-value` / `:modelValue` / `v-bind:modelValue` 四种别名；面自证（≥100 个模板文件、≥8 个 `el-tabs` 站点）；合成违规逐类别名点名；注释与属性值里的字样不得误报；差异法（逐真实文件植入一条坏写法）必须被抓。
- `/monitor/online` 的第三个页签 `name="empty"` 是这条脱节的**活缺陷**证据：它不在旧守卫值域里，点它会让模型钉在 `'user'`，而该值还驱动子面板的轮询轴（隐藏面板继续轮询）。改成 `TabPaneName` 后模型与页签一致。

### 1.2 类型债 237 → 0（两段：237→120、120→0）

逐族根修，不做「整体 any 化」：

| 族 | 落法 |
|---|---|
| `v-model` 窄枚举字段（约 40 处） | 改 `:model-value` + `utils/epModel` 守卫写回；`radio-group` / `switch` / `checkbox-group` 三类回弹行为已实测 |
| `EditableCell` 泛型（15 条） | 去 `generic="TValue"`：泛型在五个 EP 控件上只能得到 `DistributeRef<TValue>`，与各控件写回类型逐一不兼容。改显式联合 `CellValue` + 每个控件一个窄化 `computed`（读侧折成该控件的合法空值、写侧落回 union） |
| `el-table` 的 `:row-key` lambda（4 处） | lambda 参数注解把 `ElTable` 的泛型钉在 VO 上，而 `dataList` 是表单 DTO ⇒ `data` 与 `selection-change` 同时不兼容。统一以表格行类型 `T` 为准（`SsoClientForm` / `OauthProviderForm` / `GenTable`） |
| `el-option` 的 `:value` 可缺省（6 处） | 缺 id 的行**不进下拉**：`<template v-for>` + `el-option v-if="id != null"`（把 `undefined` 折成 `''` 会让「选空串」变成一次真实的错误筛选） |
| `el-tree` 两处 API 误用 | `setCheckedNodes(业务树数据)` 的 d.ts 要求 EP 内部 `Node[]`；改用 `setCheckedKeys(顶层 id)`——两者在 EP 内部归约到同一条 `_setCheckedKeys`，父节点级联选中子树，可见结果一致（`role/index.vue` 与 `DataScopeDialog.vue` 同口径）。`getNode(node.id)` 前判空 id；`getCheckedKeys()` 的 `TreeKey[]` 按 `map(Number)` 归一 |
| `el-table` 行不是记录（2 处） | 报表预览的标量数组此前推导出 `value` 列却没有该字段（渲染空白）；改为 `{ value }` 包装，标量行因此可显示。对象快照里的表格只保留记录行 |
| 200 无载荷被写成 `undefined`（6 处） | `server` / `profile` / `flow` / `rateLimit` / `notice-center` / `report sub` 等：无载荷按「没读到」处理——不打开空表单/空详情、不把上一帧当最新采样 |
| `response.data ?? []` 读侧归一（5 处） | 字典选项、菜单树、部门树、生成器字典、用户详情树 |
| `watch` 回调参数按 prop 运行时声明收宽 | `modelValue: [String, Object, Array]` ⇒ 回调收 `unknown` 再归一（FileUpload / ImageUpload）；旧实现直接 `String(val).split(',')` 会把对象拼成 `[object Object]` |
| `el-table` 的 `$el` | EP 公开类型不含 `$el`（模板 ref 运行时是组件实例）：按 `{ $el?: unknown }` 收窄 + `instanceof HTMLElement`，不再 `as HTMLElement` |
| `el-collapse` | 写回是 `Arrayable<string\|number>` ⇒ `writeIf` 守卫（只收字符串数组） |
| 其余散点 | `TabPaneName`（6 页）、`unknown` 参数（`validateConfigValue` / `onModeChange` / `onConfigValueCommit`）、`flatMap` 过滤缺 id 的选中行、`Number()` 主键归一 |

**工具面读数**（`check-vuetsc.mjs`）：段四 **237 → 120**（-117），段五 **120 → 0**；两段都先证活性（活性探针 **2/2 命中**：vue 与 pinia 各一枚），再读条数。基线两次先比后写落盘（237 → 120 → **0**），`--selftest` 41 条双向不变。

### 1.3 期间修出的 9 处真缺陷（不是注释债）

1. **角色批量取消授权 / 授权用户**：`authUserCancelAll` / `authUserSelectAll` 的 `userIds` 传的是 `join(',')` 字符串，而 TS 类型写成 `number[]` —— 后端 `AuthUserSelectDto.user_ids: String`（服务端 `parse_id_list` 再解析）。类型与线上形状相反：按类型改调用点会发出 `userIds[]=1&userIds[]=2`（后端收不到），按现状改类型才是对的。两者都在 `types/api/system/role.ts` 改正并写明线上形状。
2. **用户授权角色**：`roleIds` 同类（后端 `AssignAuthRoleDto.role_ids: String`），`SysUserRoles.roleIds` 由 `number[]` 改为逗号字符串。
3. **`allocatedUserList` / `listRole`**：返回类型写成 `TableDataInfo<T[]>` 而 `TableDataInfo.rows` 已是 `T[]` ⇒ `rows` 变 `T[][]`；`fetchAllPages` 的泛型推断因此也错（scimGroup 的角色候选全量拉取首跑踩到）。
4. **`UserProfileResult`**：继承裸 `AjaxResult`，`data` 退化为 `unknown`；改为 `AjaxResult<SysUser>`，并在页面按「200 无载荷 = 没读到」处理。
5. **WebHook 提交 `subscribedEvents`**：`SysWebHook` 与出参 `string | null` 交叉，把「提交数组」这条后端明确支持的路径标成非法（后端 `SubscribedEventsInput` 接受 JSON 数组 / JSON 数组字符串 / 逗号串三种）。改 `Omit<WebHookVo, 'subscribedEvents'> & { subscribedEvents?: string | null | string[] }`。
6. **报表预览的标量数组**（见 §1.2 表格行族）：列推导与行字段不同源，标量数组整表空白。
7. **登录页 `rememberMe` 布尔直接写 cookie**：`Cookies.set` 只收字符串，运行时靠隐式 `toString`；改 `String(...)`（读侧仍按既有 `Boolean` 语义，旧 cookie 兼容）。
8. **字典 `listClass` 直喂 `el-tag :type`**：后端投递的是自由字符串，值域外的值会让 `el-tag` 收到未知类型；改 `tagType()` 显式白名单，未知值按默认色。
9. **`CacheKeys` 把裸字符串当表格行**：`el-table` 的行是「记录」，`:data` / `@row-click` / `:formatter` 三处契约同时失效；数据形状对齐为 `{ key }` 并补「列的 `prop` 必须命中数据字段」的可证伪断言（改名不同步时形状断言仍绿、这一条必红）。

## 2 判据与自证

**新增判据文件（2 枚 / 20 例）**：

- `src/utils/epModel.test.ts`（12 例）：守卫语义（接受/丢弃/DEV 告警）+ 三类 EP 控件的**真实行为**实测——`el-switch` / `el-radio-group` / `el-checkbox-group` 写回被丢弃后回弹，`el-tabs` **不回弹**（这条事实面由它钉住；EP 哪天改成完全受控，这条会红，那时才重议 `epModelTabs.guard`）。
- `src/utils/epModelTabs.guard.test.ts`（8 例）：见 §1.1。

**既有判据无放宽**：本批没有修改任何既有守卫的阈值、豁免表或基线断言；`file.test.ts` 的一条「批量删除走 `deleteFile`」源码正则随 ids 的 `String()` 归一同步改写（断言更强：现在同时钉住「类型归一是字符串」）。

## 3 读数（本批最终字节）

**前端（`stepby-vue`）**：

| 判据 | 读数 |
|---|---|
| `check-vuetsc.mjs` | **0 条 / 0 文件**，活性探针 **2/2 命中**，基线落盘 0（上一断面 120）；断面链 791 ⇒ b151 545 ⇒ b154 522 ⇒ b173 395 ⇒ b174 316 ⇒ b175 237 ⇒ **b176 0** |
| `eslint src --max-warnings=0` | EXIT=0 |
| `prettier --check "src/**/*.{ts,vue}"` | `All matched files use Prettier code style!` |
| `vitest run`（全量） | **275 文件 / 2724 例** 全过（`Test Files 275 passed` / `Tests 2724 passed`）；相对 b175 的 273/2704 = **+2 文件 / +20 例**，恰好是本批两枚新判据（12 + 8），无其他测试文件增删 |
| `npm run build:prod` | EXIT=0（无模板编译告警） |

**后端（`stepby-axum`）**：本批**零行为改动**（仅 `.gitignore` 收 `node_modules/`，避免根工作区工具缓存把子仓工作树标脏）⇒ `cargo test --lib` 未重跑，读数仍为 b175 断面 **2344 passed / 1 ignored**。不得把「没重跑」读成「重新验证过」。

**浏览器面：未跑**，理由与影响面见 N-176-A（本工作区无 e2e 载体）。

## 4 剩余挂账

- **N-176-A**：本工作区 `tests/` 下**没有任何被跟踪文件**（`git ls-files tests` = 0，`tests/e2e/` 仅 `_tmp/`），main / deep / a11y / actgate 四套浏览器判据的载体不在仓内 ⇒ 本批无法在真实浏览器上复验 45 个改动页。改动面里确有**可观察行为变化**的 6 处（200 无载荷不打开空表单/空详情、报表标量数组可渲染、字典 tag 未知类型按默认色、登录 cookie 字符串化、`/monitor/online` 第三页签高亮、WebHook 订阅数组提交），它们目前只有静态与单测覆盖，**没有浏览器判据**。下一次全量轮（b180）必须在有载体的环境上补跑受影响功能。
- **N-176-B**：类型债基线现在是 **0** ⇒ 任何新错误都会立刻判红（棘轮方向正确，但也意味着**没有容差**）；`--update-baseline` 的用途只剩「修好之后落新断面」，不再有下降空间。
- **N-176-C**：`utils/epModel` 的守卫写回依赖 EP 的「受控组件丢弃写回会回弹」这一实测事实（三个控件）。EP 大版本升级后必须复跑 `epModel.test.ts` 的真实行为腿；`el-tabs` 已由静态守卫禁止走守卫写回，不在风险面内。
- **N-175-A（不变）**：MySQL 生成列与部分唯一索引的三方言 DDL 只在 SQLite 实跑；MySQL / PostgreSQL 实库需要 `STEPBY_SMOKE_DATABASE_URL`，本批未跑。
- **N-174-B（不变）**：陈旧 running 只做惰性回收，没有后台巡检。
- **N-175-B（不变）**：图标守卫的采集面是静态标签；动态图标名不在面上。

## 5 悬挂提交审计

**提交前**（三仓只读，基线 `docs/optimization/dangling-audit-baseline.json`）：根仓 0 枚 / stepby-axum 0 枚 / stepby-vue 3 枚（`4c3689d` / `b4cf85f` / `84e032f`，均在上轮 `archived` 段在册）⇒ `✅ 无新增不可达提交`。

**三仓提交**：

- **stepby-vue `3c271b4`**：tree `23ce1ef94c65775630d4ab5c76cdde9a4685459c`，50 文件 +1201/−216（EP 写回收窄工具 + el-tabs 守卫 + 类型债段四 237→120）。
- **stepby-vue `2305b46`**：tree `f7d1204a5c8b57d41f5b8f2ab4cbd25efa84ebbd`，58 文件 +524/−258（类型债段五 120→0 + 9 处真缺陷）。
- **stepby-axum `74dc45d`**：tree `3f87de1e83dccf2f402561718ac0b1576719fb75`，1 文件 +2（`.gitignore`）。

**两次提交由 pre-commit（lint-staged）各留下一枚备份**，逐枚按**树哈希尺**定性：

| 备份 | 树哈希 | 与提交后 `HEAD^{tree}` | `git diff --name-only` |
|---|---|---|---|
| `4e70b24`（b176 段四） | `23ce1ef94c65775630d4ab5c76cdde9a4685459c` | 与 `3c271b4` **逐字符相同** | 0 文件 |
| `a2e7900`（b176 段五） | `f7d1204a5c8b57d41f5b8f2ab4cbd25efa84ebbd` | 与 `2305b46` **逐字符相同** | 0 文件 |

两枚结构上不可能携带任何未提交内容。归档：`git commit-tree` 依次并入 `refs/archive/lint-staged-backups`（新 tip `8e1c32f80613f10a536b5cf9666b6fbe5538dbf5`，覆盖 775 枚提交），证据由 `--update-baseline` 走登记通道落盘后复跑 ⇒ `✅ 无新增不可达提交`（余 3 枚均为基线内在册项）。**未执行任何不可逆清理**（`git gc --prune` 一律禁止）。
