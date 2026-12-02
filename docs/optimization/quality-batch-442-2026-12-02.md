# 优化批次 b442（2026-12-02）

> 本轮三个缺陷，前两个是**严重回归**：全站 67 个页面的表格没有表头（b391 起，无人发现），
> 以及 8 条 e2e 判据从写下那天起从未通过（选择器指向本仓不存在的元素）。
> 两者共同的根源是**判据的采集面与实际实现脱节**——b391 台账自述"本仓无浏览器 e2e 基建"，
> 于是"包装组件转发 props"这条链完全没有运行时观测。

## 一、主案 A：全站表格无表头（严重回归，b391 起）

### 1.1 发现经过

跑 e2e 模块 1 时，11 条「表格列」检查全部失败，失败信息是
`缺失列: 用户编号,用户名称,…（实际: ）` —— **实际列是空字符串**。

初判是"选择器失效"，但截图证明**用户真的看不到表头**：

```
角色管理页：数据行完整（超级管理员 / admin / 1 / 开关 / 日期），
           但上方没有任何列名；日期列还被压成三行
```

同一现象覆盖用户 / 角色 / 岗位 / 字典 / 参数 / 公告 / 备份 / 限流 / 文件 **9 个页面**。

### 1.2 根因（运行时实测确证）

在 `StepTable` 里挂一个临时探针，从真实浏览器读出：

```
StepTable props: {"showHeader": false, "keys": 49,
                  "hasShowHeaderKey": true, "hasTableLayoutKey": true}
```

**`showHeader` 是 `false`**，而 EP 的默认是 `true`。

链条：

1. b391 把 `ElTable` 编译期全量重定向到 `StepTable`（列宽持久化包装）；
2. `StepTable` 用 `defineProps<TableProps<T>>()` 声明 props 并 `v-bind="{...props}"` 全量转发；
3. **`TableProps<T>` 只是类型，不含运行时默认值**。Vue 对 `type: Boolean` 且未传的 prop
   取 `false`（Boolean 类型转换规则）；
4. 于是页面不写 `show-header` 时，包装层 `props.showHeader === false`，
   转发给 ElTable 后**覆盖**了 EP 自己的 `default: true`；
5. ElTable 认为"作者要求隐藏表头" ⇒ `header-wrapper` 整个不渲染（`table.mjs` 实测条件：
   `__props.showHeader && tableLayout === "fixed"`）。

**不是 element-plus 升级导致的**：比对 2.14.3 与 2.14.9 的 `table.vue_...mjs`，
渲染条件逐字相同（`__props.showHeader && unref(tableLayout) === "fixed"`）。

### 1.3 实测的修复路径（含三次失败尝试）

| 尝试 | 做法 | 结果 |
|---|---|---|
| 1 | 显式 `:show-header` + `table-layout` **写在 `v-bind` 之前** | ❌ 仍 0 个 th（`v-bind` 在后覆盖） |
| 2 | 同上但**写在 `v-bind` 之后** | ❌ 仍 0 个 th |
| 3 | 探针读运行时 props | ✅ 定位：`showHeader === false` |
| 4 | `withDefaults` 补 EP 的四个默认值 | ✅ **th 从 0 → 8** |

尝试 1/2 失败的原因值得记住：`v-bind="{...props}"` 展开后 `showHeader: false`
是**一个显式的 false**，与「没传」在 Vue 里等价性不同——显式 false 会赢过同层级的
静态绑定（顺序只决定同层同名时谁赢，而 `props` 里那个 false 是"有值"）。

### 1.4 落地

`src/components/StepTable/index.vue`：

```ts
const props = withDefaults(defineProps<TableProps<T>>(), {
  fit: true,
  showHeader: true,
  selectOnIndeterminate: true,
  allowDragLastColumn: true
})
```

**为什么是这四个**：EP `defaults.mjs` 里「`type: Boolean` 且 `default: true`」的全部四项
（正则实测）。前两项坏掉的表现是"无表头 / 列宽不自适应"，后两项是"全选半选不联动 /
末列不可拖"。b442 之前**四个全坏**。

真机验证（角色管理页截图）：表头回来了
【角色编号】【角色名称】【权限字符】【显示顺序】【状态】【创建时间】【操作】，
带排序箭头，日期列宽正常（不再换行）；`wrapperTh: 0 → 8`。

### 1.5 形状锁（3 条）

`src/components/StepTable/shape.test.ts` 新增 `b442 包装层必须补回 EP 的「默认 true」布尔 prop`：

1. 四个 key 都必须 `: true`；
2. `defineProps` 必须经 `withDefaults`；
3. **反向控制组**：从 EP 产物 `defaults.mjs` 现读「default:true 的布尔 prop」清单，
   逐个断言本组件也补了 —— EP 将来新增同类 prop 时本判据会红并点名。

变异验证：把 `withDefaults(...)` 还原成裸 `defineProps<TableProps<T>>()` ⇒ **3 条全红**，
失败信息点名"`fit` 未声明 default: true ⇒ showHeader 坏掉 = 全站表格无表头"。

## 二、主案 B：8 条 e2e 判据从未通过（`.el-link` 指向不存在的元素）

### 2.1 发现经过

修完表头后模块 1 还剩 2 条失败：「字典类型链接不可见」「公告标题链接不可见」。
DOM 实测：

```
rows: 10, rowsWithClass: 10, links: 0, linksInTable: 0, linksInRow: 0
```

**行正常、链接 0 个**。而页面源码是 `<el-button link type="primary">` ——
渲染成 `button.el-button.is-link`，**不含 `el-link` 类**。

### 2.2 影响面

`deep-e2e.mjs` 里 `.el-table__row .el-link` 共 **8 处**，覆盖
字典 / 公告 / 定时任务 / 用户 / 任务日志等页面。逐个核对：

```bash
grep -rn "el-button link" src/views/{system/dict,system/notice,monitor/job,system/user}/index.vue
```

**四个页面全部用 `<el-button link>`，没有一处用 `el-link`**。

⇒ 这 8 条判据从写下那天起**从未通过**，失败信息"链接不可见"看起来像页面坏了，
实际是判据找错了元素。更糟的是它们**掩盖了真实覆盖缺口**：字典数据抽屉、
公告详情抽屉这两条业务链路一次都没被点开验证过。

### 2.3 落地

`deep-e2e.mjs` 抽出唯一选择器常量 + 取用函数（8 处统一，不留副本）：

```js
const ROW_ACTION_LINK_SELECTOR =
  '.el-table__row .el-button.is-link, .el-table__row .el-link, .el-table__row a'
function rowLink(page, scope = '.el-table__row') { … }
```

取三种并集而不是只认 `.el-button.is-link`：本仓现行写法 / EP 文字链接组件 / 原生锚点。
注释里写明"本仓 8 处调用点逐个核过，没有一处用 el-link"——避免下一个人又改回去。

### 2.4 验证

模块 1 复跑：

```
✅ PASS [M1] 字典管理: 字典数据抽屉
✅ PASS [M1] 通知公告: 公告详情抽屉
✅ PASS [M1] 通知公告: 公告详情抽屉已收起（无残留遮挡） - 抽屉收起=true
检查: ✅ 88 / ❌ 0
```

**两条抽屉链路首次真正跑通**，且抽屉确实收起（不遗留遮罩挡住后续用例）。

## 三、附带：用户导出缺性别列

`sys_user_handler::export` 8 列里没有 `sex`，而用户详情页显示性别、编辑表单也收该字段
（"界面有、导出没有"族，与 b439/b440 同形）。

补列，三条约束决定写法：

1. **不静态映射**：`sys_user_sex` 可被管理员改（b439 刚补了英文），写死 `0=>男` 会分裂；
2. **不在 `getter` 里查**：`ExcelColumn::getter` 是函数指针捕获不到环境（实测 E0308），
   故导出前 per-row 翻译进 `r.user.sex`；
3. **尊重字段级权限**：`export_users` 通过 `omit_columns` 在 SQL 层就不取被隐藏列 ⇒
   隐藏 `sex` 时这里是 `None`，翻译后为空单元格，**加列不泄露**。

真机：表头 `[..., 邮箱, 性别, 状态, 创建时间]`，值为 `男`/`女`。

### 守卫的自我修正（重要）

初版守卫有三条断言（有 `key: "sex"` / 有 `dict_label_map` + `sys_user_sex` / 有
`dict_label_or_code`）。**跑变异时发现它抓不到静态映射**：

```js
// 变异：把字典翻译换成写死的标签
.map(|s| if s == "0" { "男".to_string() } else { "女".to_string() });
```

判据**仍然通过** —— 因为 `sex_map` 的定义处还留着那两个字面量。
收紧成 `body.contains("dict_label_or_code(&sex_map")`（翻译调用必须**引用 sex_map**），
同一个变异当场红。

**形状锁写完必须配一个"最像的坏实现"变异**，否则很容易写成存在性检查。

## 四、同类横向检索（铁律 3）

| 维度 | 检索键 | 命中 | 判定 |
|---|---|---|---|
| 同一判据 | `.el-table__row .el-link` | `deep-e2e.mjs` 8 处 | **全部收敛到 `rowLink`** |
| 同一入口 | EP `default:true` 布尔 prop | `fit`/`showHeader`/`selectOnIndeterminate`/`allowDragLastColumn` 4 个 | 全部补上（含反向控制组自动跟随 EP 升级） |
| 同一渲染分支 | 其他 EP 包装组件 | 只有 `StepTable` 一个（`vite/plugins/components.ts` 只接管 ElTable） | 无同类 |
| 共享工具 | `dict_label_map` / `dict_label_or_code` 调用方 | b440 建的通道，本轮新增 1 处 | 复用，未新造 |

**排除的有据项**：
- `sys_role` 导出缺 `data_scope` / `menu_check_strictly` / `is_system` —— 这三项是对话框内
  设置，角色页列表也不显示，导出与列表口径一致，**非缺陷**；
- 参数导出的 `isBuiltIn` 已正确映射 `configType`（Y/N → 是/否）。

## 五、验证

| 项 | 结果 |
|---|---|
| e2e 模块 1 | **✅ 88 / ❌ 0**（修复前 ✅ 75 / ❌ 11） |
| 前端全量 vitest | 见 §6 |
| `StepTable/shape.test.ts` | **9 passed**（6 原有 + 3 新增） |
| 新增后端判据 | 5 条（用户导出 2 + 参数治理列 3） |
| 变异验证 | StepTable 3 条全红；sex 列 2 处；守卫自我修正 1 轮 |
| `vue-tsc --noEmit` | 0 error |
| 真机 | 表头 th 0→8；用户导出含性别男/女；参数导出含三个治理列且敏感值仍掩码 |

## 六、全量测试抓出的判据缺陷：`cargo fmt` 把源码判据打断

后端全量首跑 **3073 passed / 1 failed**，红的正是本轮新增的
`config_export_carries_governance_columns`，而它**单跑是绿的**。

原因：那条反向控制组判据写的是

```rust
body.contains(r#"r.scope.clone().unwrap_or_else(|| "global".to_string())"#)
```

`cargo fmt` 把这条链拆成 4 行（`r.scope` / `.clone()` / `.unwrap_or_else(...)` / `.into()`），
字符串匹配当场失配 —— **而实现一个字都没改**。

单跑绿是因为我先 `cargo fmt` 前跑的；全量前又 fmt 了一次，于是红。

修法：判据只断言**语义事实**，不绑排版 —— 取 `key: "scope"` 之后的 400 字窗口，
断言 ① 含 `r.scope`（取原值）、② 不含 `tr!`（没翻译）。变异验证：把取值改成
`crate::tr!("common.yes")` ⇒ 当场红并点名"必须直接取 r.scope（原值）"。

**教训（与本仓既有纪律同族）**：源码形状锁的观测对象是**语义**不是**字节**。
凡判据里出现"整条表达式"级别的字面量，一律可能被格式化/重构打断；
要断言"用了哪个来源"就只看标识符，不要看整条链。

## 七、挂账

**无。**

过程中的 4 次假阳性（路由差集 35 条 / 7 条、配置键"缺失"、`fields` 全部未命中）全部有据
排除：前两条是我的归一化不认 `+` 拼接的参数；第三条把 `is_sensitive_key` 的**测试数据**
当成了真配置键；第四条我用 `fields[0]=` 数组语法而后端/前端实际传逗号串
（b424 功能实测正确：部分未命中 400、全部未命中 400）。

**这四次的共同根因与 b441 完全一致——下手判断前没读被调方/真实调用格式。**
