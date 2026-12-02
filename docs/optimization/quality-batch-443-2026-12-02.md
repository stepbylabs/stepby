# 优化批次 b443（2026-12-02）

> 本轮 3 个缺陷，全部落在 **b391 的 StepTable 透明包装**上——即 b442 刚修过的那一层。
> 主案 B 是本轮最有价值的发现：**包装组件的"透明性"有三个面（props / 事件 / 实例方法），
> b442 只修了 props 面，方法面从写下那天起就不完整**。
> 主案 A 是"转发写法不一致导致失败语义分裂"；主案 C 是 b391 从未考虑过的设计缺口。

## 一、主案 A：`sort` / `scrollTo` 在内部实例未挂载时抛 TypeError

### 1.1 缺陷本体

`defineExpose` 里 12 个方法有两种写法：

```js
// 其余 10 个 —— 可选调用，null 时 no-op
clearSelection: () => inner()?.clearSelection(),
// 这 2 个 —— 先取方法引用再调用
sort: (...a) => (inner()?.sort as (...p: unknown[]) => void)(...a),
scrollTo: (...a) => (inner()?.scrollTo as (...p: unknown[]) => void)(...a),
```

`inner()` 为 `null` 时，`?.` 产出 `undefined`，随后 `undefined(...args)`：

```
TypeError: (intermediate value) is not a function
```

**同一份 defineExpose 里两种失败语义**，页面侧无从区分：10 个静默 no-op、2 个抛错。

### 1.2 为什么不是理论风险

页面表格普遍 `v-if/v-else` 挂在骨架屏上：

```vue
<!-- views/monitor/job/log.vue:95 -->
<SkeletonTable v-if="loading" :columns="9" :rows="8" />
<el-table v-else ref="jobLogTableRef" …>
```

加载期间 `StepTable` 已渲染但内部 EP 表格还没挂载 ⇒ `inner()` 为 `null`。
用户此时点「重置」触发 `resetQuery()` 里的 `tableRef.value?.sort(...)`——
**外层 `?.` 只挡住"页面 ref 为 null"，挡不住"包装层内部 ref 为 null"**。
`sort` 有 **6 处真实调用点**（`monitor/job/log:310`、`monitor/logininfor/index:415`、
`monitor/operlog/index:685`、`system/message/log:317`、`system/webHook/log:377`、
`tool/gen/index:315`）。

### 1.3 修法

统一收敛到 `forward(method, args)` helper：取方法 → 判 `typeof === 'function'` → `apply`。
12 → 15 个方法全部走同一入口，失败语义归一为 no-op。

## 二、主案 B：实例方法转发面不完整（EP 公开 17 个，只转了 12 个）

### 2.1 缺陷本体

从 EP 产物 `table.vue.d.ts` 的 `expose:` 块解析出公开方法，剔除模板内部绑定后是 17 个；
`StepTable` 只转发 12 个，**缺 `getSelectionRows` / `getHalfSelectionRows` / `updateKeyChildren`**。

页面按 EP 文档写 `tableRef.value?.getSelectionRows()` 会拿到 `undefined`——
**类型上完全合法**（页面 `ref<TableInstance>` 是断言出来的），运行时抛 `TypeError` 或静默失效。

本仓暂未调用这三个方法，但包装是"隐身"的：**任何页面新写一行就会踩**。

### 2.2 b391 台账自述与实现的出入

b391 台账第 62 行写「显式方法对象（**12 个方法**）惰性解引用内部 EP 实例」——
当时就只转了 12 个，而台账把它记成了完成态。**台账写下的数字也要回码核对**。

### 2.3 判据（从产物派生，EP 升级自动扩员）

`shape.test.ts` ⑥：解析 EP `expose:` 块内的顶层方法（`^ {4}name\??: [(<]`），
剔除 5 个模板内部绑定后逐个断言已转发；解析结果为空则判"采集面失效"而非"全部已转发"。

**采集面踩了两个坑（都当场修正）**：
1. **块边界**：整份 d.ts 里同样有 4 空格缩进的 `default?`/`empty?`/`append?`，
   它们是 `slots` 的成员不是实例方法。按缩进全局匹配会跨出 `expose:` 块，
   把插槽名当成"漏转发的方法"——**在正确实现上误报**。改为先切
   `expose: (` … `\n  }>) => void;` 再在块内匹配，并加反向控制组
   `expect(methods).not.toContain('empty')`。
2. **判据自吞**：⑥b 的正则把文件里**注释中的反例原文**当命中（b439 踩过同一坑）。
   改为先剥注释块再扫。

## 三、主案 C：同页多表格共用一份列宽存档（b391 从未考虑）

### 3.1 缺陷本体
存档键原先只有 `route.path` ⇒ **同页所有表格共用一份列宽表**。
本仓真实存在 **12 个多表格页面**：

| 页面 | 表格数 | 重名列 |
| --- | --- | --- |
| `system/flow` | 4 | `title`×4、`days`×3、`applicantName`×2、`currentRound`×2 |
| `tool/recording` | 5 | `seq`×3、`method`×3 |
| `monitor/operlog` | 3 | `title`×2、`operName`×2、`operIp`×2 |

纯逻辑探针复现（用真实列集合，逐表打印应用结果）：

```
待办     应用到的宽度 = title:300
我发起    应用到的宽度 = title:300      ← 污染
已办     应用到的宽度 = (none)
全部     应用到的宽度 = title:300      ← 污染
```

用户在「待办」拖宽 `title`，另两张表的 `title` 一起变宽。

### 3.2 方案比较（五个候选，逐个否掉）

| 方案 | 否决理由 |
| --- | --- |
| EP 的 `tableId` | **渲染顺序相关**（全局自增），v-if 切换/并发加载/keep-alive 复活都让同一张表拿到不同号，跨会话不可比 |
| 页面手写 `:table-key` | 67 页逐个改，新页面必忘——这正是 b391 选全局接管的理由，退回去等于推翻 b391 |
| 渲染序号（同页第 n 个表格） | v-if 让号位漂移（加载中第 1 张未挂载时第 2 张就是 0） |
| 首列锚点 | **实测仍冲突**：`system/flow` 的四张表首列全是 `title` |
| **列集合签名（选定）** | 由该表自己的列派生，与渲染顺序/挂载时机/其它表格全无关 |

### 3.3 选定方案自身的代价（必须配对策，否则是"用新缺陷换旧缺陷"）

签名随列集合变化 ⇒ 列增减会让键漂移 ⇒ 用户已拖的宽度读不回来。
**本仓 11 个页面含 `v-if` 列**（权限列/租户列/条件列），
不处理等于把"多表污染"换成"换权限就丢宽度"——**更糟**。

对策 = `migrateWidths` 纯函数 + `migrateIfNeeded` 接线：
- 只在**本页候选键**内迁移（`siblingKeys` 限定 `path` 与 `path#…`，绝不跨页）；
- 目标键已有值则**不动**（避免"谁赢取决于搬的顺序"）；
- 搬完删旧键（防孤儿键无声堆积）。
- 触发点两处：`watch(storageKey)`（列晚注册）+ `onMounted`（同步列）。
  只挂一处会漏另一半——挂载时列已齐就不会再有签名变化事件。

### 3.4 兼容性（不迁移用户既有数据）

单列表/空列签名返回空串 ⇒ 键与 b391 **一字节不差**。
20 个单表页 + 12 个多表页里的单列表格完全不受影响，既有存档无缝可用。

### 3.5 修法带来的判据调整（不是放宽，是拆清）

`index.test.ts` 的「恢复是幂等重放」用例原先"先 seed 一列、拖宽、再补第二列"，
加签名后补第二列会**连带触发键迁移**，把"重放读最新存档"与"迁移"混在一条断言里。
改为列集合从一开始固定两列，另补两条专门的迁移用例（迁移生效 / 不覆盖已有值）。

### 3.6 修法引入的**严重回归**：同步死循环（本轮最重的一条）

**这是我自己引入的缺陷，且它比本案要修的问题严重得多。**

修复后的第一版实现里，`applySavedWidths()` 无条件写 `c.width = w` / `c.realWidth = w`，
而它自己就挂在 `watch(() => store.states.columns.value, …, { deep: true })` 上——
**恢复函数改写自己的触发源**。于是：

```
写 c.width → deep watch 触发 → applySavedWidths → 写 c.width → …（无限）
doLayout() → EP 重新布局、回写 realWidth → 又触发 → …
```

**真机表现**：`system/flow/todo` 页面主线程被同步死循环占满，
2 分半内**一条 `th` 都渲染不出来**，CDP `Profiler.stop` 直接超时、
`page.evaluate` 全部超时、页面永不恢复。

**为什么单测没抓住**（三次变异全部假绿，必须记下来）：
把实现改回「无条件写 + 去掉 guard」（= 完全还原缺陷），
`index.test.ts` 照样 13 passed。原因是测试桩的列对象经
`tableRef.value.store.states.columns.value` 这条**穿过组件 expose getter** 的路径访问，
deep watch 的依赖收集与 EP 内部写法**不同构**，写 `col.width` 不产生真机那样的同步重入。
**桩复现不了 = 这条断言没有观测力**——我一度把断言改成「`doLayout` 调用次数 ≤3」想抓它，
变异验证三次全绿后才承认这一点，并如实回退成 `>= 1` 加上「本判据不守死循环」的说明。
该缺陷的判据只能落在真机。

**修法两条，缺一不可**：
1. **只在值真的变化时才写**（`c.width !== w || c.realWidth !== w`）——
   值没变就不产生任何响应式触发；
2. **`doLayout` 只在真的写过值时调**（`changed` 而非 `touched`），
   且用 `layoutGuard` 挡住 doLayout 引起的再入。

**"写值幂等，重放无害"这句话当时只对最终状态成立，对事件流完全不成立。**
这是本轮最深的一条教训：注释里的"幂等"必须区分**状态幂等**与**事件幂等**。

### 3.7 真机闭环（修复后）

> 探针脚本 `stepby-vue/tests/e2e/probe-b443-colwidth-isolation.mjs` 属 `.gitignore`
> 的 `probe-*.mjs` 惯例（一次性诊断工具，不入库）。复用方式：
> `STEPBY_TEST_USER=admin STEPBY_TEST_PASS=admin123 node probe-b443-colwidth-isolation.mjs`。
> 它做四件事：登录 → 进 `/system/flow/todo` 让 store 初始化 → 在页面内写一条
> **裸 path** 存档（`{title:333}`，模拟 b391 时代留下的旧键）→ 回首页再进目标页，
> 读 localStorage 的键形态与「单据标题」列**真实渲染宽度**。

```
[probe] 迁移后本页键：["/system/flow/todo#1mhhnk"]
[probe] 「单据标题」列渲染宽度 = 333px
  ✅ ① 裸 path 存档迁移成 path#sig: PASS
  ✅ ② 旧裸 path 键已删除（不留孤儿）: PASS
  ✅ ③ 列恢复成存档宽度 333: PASS
  ✅ ④ 表头存在（b442 未复发）: PASS（25 th）
```

死循环修复前后对照（同一诊断脚本）：

| | 修复前 | 修复后 |
| --- | --- | --- |
| `Profiler.stop` | 超时（主线程占满） | 正常返回 |
| 6 秒后 th 数 | `timeout`（拉不到） | `25` |
| `page.evaluate` 清理 | 超时 | `cleanup done` |

## 四、同类横向检索（铁律 3，四维度）

| 维度 | 检索键 | 命中点 | 判定 |
| --- | --- | --- | --- |
| ① 同一判据 | `?.方法 as 类型)(` 先取引用再调用 | 全仓 10 处 `?.x as T` | 均为**属性断言/取值**，非"取方法引用再调用"，不同缺陷 |
| ② 同一入口 | `route.path` 作持久化键 | `Breadcrumb`/`RecordingCommandMenu`/`useCrudTable` 各 1–2 处 | 均为路由匹配/组件 key，**不落持久化存档**，不同 |
| ③ 同一渲染分支 | 其它 `defineExpose` 包装组件 | `CodeEditor`/`EditableCell`/`ExcelImportDialog`/`IconSelect`/`TreePanel`/`UserPrefsDialog` 6 个 | 均为**自身业务方法**，非 EP 透明包装，不存在"暴露面应等于 EP 全集" |
| ④ 共享工具全部调用方 | `tableColumnPersist` / `StepTable` | 仅 `StepTable` 一处消费 | 改的是唯一消费方，前端全量 371 文件已跑 |

**列显隐（`tableColumns`）为何不是同类**：它用**页面手写常量**
（`'monitor:operlog'`、`'monitor:task'`），且只挂在主表上，
多表页的子表（`operlog` 的合规/归档小表）根本不接列显隐面板——不存在共用问题。

**Boolean prop 默认值（b442 那族）全仓复查**：`type: Boolean` 且无 `default` 的只有
`Sidebar/Logo.vue` 的 `collapse`，它是 `required: true`，语义正确；
`withDefaults` 的 10 处逐个核对，**无缺口**。b442 的教训没有第二处同类。

## 五、判据与变异验证

新增 24 条（前端 3356 → 3380 例）：

| 判据 | 数量 | 观测对象 |
| --- | --- | --- |
| `shape.test.ts` ⑥ 公开方法全集 | 1 | EP 产物 `expose:` 块（含采集面自检 + 反向控制组） |
| `shape.test.ts` ⑥b 先取引用再调用 | 1 | 剥注释后的生产代码 |
| `shape.test.ts` ⑥c `forward()` null 安全 | 1 | 源码语义（`typeof === 'function'` + `apply`） |
| `shape.test.ts` ④c 存档键须经 `pageStorageKey` | 1 | `tableColumnWidths[...]` 下标表达式 |
| `shape.test.ts` ④d 签名漂移须配迁移 | 1 | 迁移函数 + 两处调用点计数 |
| `tableColumnPersist.test.ts` 子键/页键/同页候选/迁移 | 16 | 纯函数（含 4 张真实表签名互异） |
| `index.test.ts` 迁移生效 / 不覆盖 | 2 | 组件行为 |

**变异 8 处，全部当场红并精确还原**（未用 `git checkout` 整体覆盖）：

| # | 变异 | 红的判据 |
| --- | --- | --- |
| 1 | `forward()` 去掉 `typeof` 守卫 | ⑥c |
| 2 | 删掉 `getSelectionRows` 转发 | ⑥ 点名 `getSelectionRows` |
| 3 | `sort` 还原成旧写法 | ⑥b |
| 4 | `tableSubKey` 不排序 | 列顺序无关性 |
| 5 | 单列也返回签名 | 兼容性（键形态） |
| 6 | 签名退化成定值 | 4 张表签名互异 |
| 7 | 去掉 `migrateIfNeeded` 调用 | 迁移生效用例 |
| 8 | 迁移不删旧键 / 无条件覆盖 | 两条迁移用例 |

⚠ 变异 3 第一次**没有红**：正则 `[^)\n]*\)` 在断言体 `(...p: unknown[])` 的第一个 `)`
处停住，对不上后面的调用括号。改成只锚到 `as`（只需回答"是不是先取引用"）才红。

## 六、终态

- 前端全量 **371 文件 / 3382 例全绿**
  - **首跑 3380/2**：一条是新增探针用了 `process.cwd()`（仓内守卫 `e2eCwdPath.guard.test.ts`
    明令 `tests/` 下禁用，改 `fileURLToPath(import.meta.url)` 后绿）；
    另一条 `HeaderSearch` 的 b191 竞态用例是**既有已知的并行偶发**
    （该用例注释自述"连续三轮在全量并行下偶发"，单跑 34/34 绿，复跑全量亦绿）。
- `vue-tsc` **0 error**；`eslint` / `prettier` 全绿
- 文档五门禁全绿（`doc_num_guard` 21 文件 / 29 点仍一致、`doc_dup_guard`、`md_table_guard`、
  `doc_heading_guard`、`doc_delta_guard`）
- e2e 模块 1 **✅ 88 / ❌ 0**（失败请求 0、后端 ERROR/WARN 0、点击落地失败 0）
- 真机 4 项判据全通过（见 §3.7）
- 后端本轮零改动（沿用 b442 的 3074/0/1）

## 七、本轮教训

0. **最重的一条：我修出了比原缺陷严重得多的回归，而且单测抓不住它。**
   `applySavedWidths` 改写自己的触发源（`watch(columns, {deep:true})` 上写 `col.width`）
   ⇒ 同步死循环 ⇒ 页面主线程占满、永不渲染。单测里三次变异全绿，因为测试桩的
   依赖收集路径（穿过组件 expose getter）与真机 EP 内部写法不同构。
   **"桩复现不了"就等于"没有判据"**——把它写成上界只会给出虚假的安全感。
   凡涉及"同一组件既读又写同一响应式源"，判据必须在真机上观测**页面是否还活着**
   （能否在给定时限内渲染），而不是观测调用次数。
   **"幂等"必须区分状态幂等与事件幂等**：值最终不变 ≠ 不会无限触发。
1. **"透明包装"有三个面，改了一个面不等于改完**：b442 修 props 面时，
   方法面从 b391 起就不完整（12/17），而**同一份 defineExpose 里还有两种失败语义**。
   包装组件的判据必须覆盖 props / 事件 / 方法 / 插槽**四面**，缺一面就是盲区。
2. **台账里写下的数字也要回码核对**：b391 自述"12 个方法"，把当时的遗漏记成了完成态。
3. **"先取方法引用再调用"与"可选调用"是两种语义**：`obj?.m(...)` 是可选调用（null 时 no-op），
   `(obj?.m as F)(...)` 是取引用再调用（null 时抛 TypeError）。`as` 断言把这个差别藏起来了。
4. **修复方案的代价必须与修复本身一起落地**：列集合签名会带来键漂移，
   不配迁移就是"用新缺陷换旧缺陷"；配了迁移才叫闭环。
   **但对策本身也要被真机验证**——本轮的对策（迁移）第一版就引入了死循环。
5. **正则描述不了括号配平**：判据如果必须配平（断言体自带括号），说明正则不是合适的观测工具——
   改锚到一个不依赖配平的判据（"后面跟着 `as`"）反而更稳。
6. **真机探针的登录/接口必须先读现成实现**：本轮自造登录段连踩三坑
   （验证码元素无 catch 的 30s 等待、按钮文案漏全角空格「登 录」、token 既不在
   localStorage 也不只靠 cookie 而是"cookie 存 + Authorization 头用"）。
   每一项院里都有现成实现（`e2e/run/auth.mjs`）或现成注释（`request.ts:377`）。
