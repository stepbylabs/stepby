# 优化批次 b445（2026-12-02）

> 本轮两组缺陷，都是**前几轮修了文案却没修颜色**的同一族延续。
> 核心教训：**b444 立了「色档要走字典」的案，却只对了一个文件** ——
> 判据的 `REL` 写死成单个路径，于是纠正了一个现象而没纠正一类写法。

## 一、主案 A：`status` 色档在 6 处仍是手写二元分支

### 1.1 缺陷本体

b440 让 15+ 页的 status **文案**跟字典走（`selectDictLabel`），b444 修 `webHook/log` 时
补了「**色档**也走字典」（`elTagType`）。但两条判据的采集面都只覆盖一页：

- b440 的全站扫描锁正则 `/status\s*===\s*'[01]'\s*\?\s*t\(/` —— 末尾的 `t\(` 让它
  **只匹配文案**，`:type="... ? 'success' : 'danger'"` 形状完全不匹配；
- b444 的 tag 判据把 `REL = 'views/system/webHook/log/index.vue'` 写成常量，
  其余页面永远不进采集面。

于是同一 `status` 字段在站内仍是**两套判据**：文案跟随字典改名/加档，颜色写死二元。

实测 6 处（全部**同时存在**，不是历史孤例）：

| 文件 | 原写法 | 字典 |
| --- | --- | --- |
| `monitor/logininfor/MyLoginPanel.vue` | `status === '0' ? 'success' : 'danger'` | `sys_common_status` |
| `report/dataset/index.vue` | `=== '0' ? 'success' : 'info'` | `sys_normal_disable` |
| `system/dataRule/index.vue` | `=== '0' ? 'success' : 'info'` | `sys_normal_disable` |
| `system/dict/detail.vue` | `=== '0' ? 'success' : 'danger'` | `sys_normal_disable` |
| `system/user/view.vue` | `=== '0' ? 'success' : 'danger'` | `sys_normal_disable` |
| `system/tenant/nav/index.vue` | **`=== '1' ? 'danger' : 'success'`**（反着写） | `sys_normal_disable` |

### 1.2 为什么这是真缺陷（不是"配色口味"）

关键事实：**`listClass` 是管理员可配置项**，不是写死的。

- 后端 `governance::BUILTIN_DICT_ROWS` 里 `sys_normal_disable` 的 `list_class` 是
  **`primary` / `danger`**（`governance/src/lib.rs:1154,1165`）；
- 六个页面手写的是 **`success` / `danger`** 或 **`success` / `info`**；
- `views/system/dict/data.vue:216` 明确提供 `listClass` 下拉（default/primary/success/
  info/warning/danger），管理员本来就能改。

于是：管理员把「正常」在字典里标成 `success`（或加第三档「冻结」标 `warning`）后，
走 `<dict-tag>` 的页面（`dept`、`dict/data`、`operlog`、`logininfor`、`job/log`）
**会跟着变**，而这 6 页不变 —— **同一状态在不同页面两种颜色**。

更硬的一条：二元分支的 `else` 兜底会把**未知值**渲染成某一档的颜色
（`tenant/nav` 尤其明显：`=== '1' ? danger : success` 把任何非 `'1'` 都说成"正常绿"）。

### 1.3 落法：收敛为单一实现

`src/utils/stepby.ts` 新增与 `selectDictLabel` **成对**的函数：

```ts
export type ElTagType = 'primary' | 'success' | 'info' | 'warning' | 'danger'
export const EL_TAG_TYPES: readonly ElTagType[] = [...]

export function selectDictTagType(datas, value): ElTagType | undefined
```

三处刻意设计：

1. **与 `selectDictLabel` 同签名、同匹配逻辑**（`item.value == '' + value`），
   保证"文案与色档查同一行"——两函数各自漂移会出现"文案说正常、颜色是停用的红"。
2. **未命中返回 `undefined`**，交给 EP 用缺省样式。返回兜底色（如 `'danger'`）会让
   "字典没加载出来"（`useDict` 失败读数是 `[]`）与"这档字典里就是红的"逐像素同形。
3. **档位表与 `components/DictTag` 共用一份**：`DictTag/index.vue` 改为
   `import { EL_TAG_TYPES, type ElTagType } from '@/utils/stepby'`，删掉自己那份重复定义。
   两处各写一份时，"组件新增一个档位、页面没跟"就会让同一字典在同一屏出现两种颜色。

### 1.4 六处改法

统一替换为 `:type="selectDictTagType(<字典>, value)"`，并补 `useDict`（本就都有）。

`webHook/log` 的页面内 `statusTagType` 保留为函数，但函数体**收敛成一行转调**
（模板有两处调用点，且需保持 `status === undefined || ''` 的语义）。

## 二、主案 C：字典重复 `dict_value` 时取首个匹配，被"空 listClass"那行遮蔽

> **本条是真机验证挖出来的，单测与形状锁都抓不到。**
> 它印证了 b444 教训 5 与 b443 的那条纪律：真机不只是"验证通过"，它是发现新缺陷的手段。

### 2.1 怎么发现的

写好 A 组修复后跑真机探针：

1. 对照组 `system/dept`（一直走 `<dict-tag>`）：改 `listClass=primary→warning` 后，
   页面标签 `el-tag--primary → el-tag--warning`，**PASS**。
2. 实验组 `system/dataRule`（本轮改的页）：同样改动后颜色**没变**。

第 2 步的失败起初被怀疑是探针问题（前两版探针确实各有一个 bug，见 §6），
修完探针后仍然 FAIL，才转到产品代码。逐层剥离后定位到 `selectDictTagType`。

### 2.2 缺陷本体

`sys_dict_data` 允许同 `(dict_type, dict_value)` 多行。存量库里**确实存在**：

```
dict_code=1  value='0'  list_class=''          ← b444 记录的"旧编号行"
dict_code=6  value='0'  list_class='primary'   ← 注册表行
dict_code=7  value='1'  list_class='danger'
```

（`?tenantId=0&dictCode=…` 实测；`dict_code=1` 的 `update_time` 从未变过，
不是本轮误改。）

`selectDictTagType` 的初版按"首个匹配"返回：

```ts
for (const key of keys) {
  const item = datas[key]
  if (item && item.value == '' + value) {
    return EL_TAG_TYPES.find((t) => t === item.elTagType)   // ← 命中 code=1 就返回了
  }
}
```

于是 `value='0'` 命中 `list_class=''` 的 `dict_code=1` ⇒ 返回 `undefined`
⇒ 全站所有 `status=0` 的标签都退化成 EP 缺省灰，**而管理员在字典页明明配的是 `primary`**。

**这条缺陷的波及面比 A 组更大**：A 组是"6 个页面不跟随字典"，
C 组是"改用字典之后，在这类重复数据上依然取不到颜色" —— 修 A 引入的新路径踩上了既有脏数据。

### 2.3 落法

命中后**优先取有合法档位的那一行**：

```ts
const hit = EL_TAG_TYPES.find((t) => t === item.elTagType)
if (hit) return hit        // 空档位的重复行不遮蔽后面配了颜色的同值行
```

三条边界都写了判据：

| 场景 | 期望 | 理由 |
| --- | --- | --- |
| 首行空档位、次行 `primary` | `primary` | 不被空值遮蔽（本缺陷） |
| 首行 `success`、次行 `danger` | `success` | **首行已配色就取首行**，不得跳到后面（否则是另一个不确定行为） |
| 全部行都没配合法档位 | `undefined` | 不凭空造颜色 |

### 2.4 为什么 `DictTag` 不受影响

`DictTag` 用 `v-for` 渲染**所有**匹配项，其中带 `elTagType` 的那行会画出彩色标签，
空档位那行走 `<span>` 分支 —— 两者并列出现（视觉上是"彩色标签 + 一个同名 span"）。
而 `selectDictTagType` 是"单选一个色档"，必须自己决定取哪行。
**同一份字典、两种渲染形态，"重复值"的语义不同** —— 这是它没在 `DictTag` 暴露的原因。

### 2.5 真机闭环

修复后同一探针（`system/dataRule`，本轮改的页）：

```
tagsBefore  [eq→primary, 正常→primary]
setListClass dictCode=6 primary→warning
tagsAfter   [eq→primary, 正常→warning]   ← 只有状态列变色，操作符列不动
PASS
```

**注意 `eq` 那个 tag 保持 `primary`** —— 它是操作符列（另一套语义），
证明变色来自 status 列的字典驱动而不是"整页重渲染"。

---

## 三、主案 B：`RecentOperLogWidget` 把 status 折成数字，未知值冒充「失败」

### 3.1 缺陷本体

`views/dashboard/widgets/RecentOperLogWidget.vue:84`（改前）：

```ts
status: typeof r.status === 'string' ? (r.status === '0' ? 0 : 1) : r.status,
```

后端 `dashboard_service.rs:78` 的 `RecentOperLog.status` 是 `String`，取值来自
`sys_oper_log.status` 的**原样透传**（`:215` `m.status.unwrap_or_else(|| "0")`），
不是受约束的 0/1 枚举。

两个后果：

1. **未知值被冒充成「失败」**：非 `'0'` 一律折成 `1`。这与 b444 在导出侧批过的
   "二元分支把未知值都说成失败"**逐字同形**，只是发生在加载阶段而非渲染阶段。
2. **数字比较绕开全站扫描锁**：b440 的锁正则要求字符串字面量 `=== '0'`，
   而这里是 `status === 0`（无引号）⇒ 该文件**从来没被扫到过**。

### 3.2 为什么它没被 b440 抓到

b440 台账的同类检索表写的是「`status === '0/'1' ? t(` 全站 23 处」——
**采集面是带引号的字符串比较**。数字形态不在面内，所以它既不进 offenders，
也不进白名单，属于**静默不可见**。

### 3.3 落法

- `status` 改为 `String(r.status)` 原样保留（未知值可诊断，不冒充）；
- 模板改 `selectDictLabel(sys_common_status, row.status)` +
  `selectDictTagType(sys_common_status, row.status)`，与 `monitor/operlog` 列表同尺；
- 补 `useDict('sys_common_status')`；
- `interface RecentOperLog.status` 从 `number | string` 收窄为 `string`。

## 四、同类横向检索（铁律 3，四维度）

| 维度 | 检索键 | 命中点 | 判定 |
| --- | --- | --- | --- |
| 同一判据 | `function statusTagType\|levelTagType\|runTagType` | 9 处 | **5 处不同**：`components/TaskProgress`、`system/task`、`tool/recording`（`statusTagType`+`runTagType`）、`monitor/frontendError`×2 的值域是**枚举**（`pending/running/draft/success/partial`），不来自字典表，字典表达不了 ⇒ 保留（其中 `system/task` 全文件**无 `useDict`**，已回码确认非字典域） |
| 同一判据 | 全站 `:type="...status === '0'/'1'/0 ?"` | 7 处 | **6 处同缺陷 ⇒ 已修**；1 处（`webHook/log`）色档已对但实现是页面私有副本 ⇒ **已收敛** |
| 同一入口 | 加载阶段折叠 status（`r.status === '0' ? 0 : 1`） | 1 处 | **同缺陷 ⇒ 已修**（`RecentOperLogWidget`）；`tenant/index.vue:841` 与 `TenantDomainPanel.vue:411` 的 `next` 是**提交值**（动作语义，由 `tenantStatusConfirm.guard.test.ts` L4 钉住）⇒ 不同 |
| 同一入口 | 后端 `pub status: String` 的 VO | 11 处 | 全部为透传，无服务端折叠 ⇒ 不需要改 |
| 同一渲染分支 | `components/DictTag` 的 `tagTypeOf` | 1 处 | **同判据重复实现** ⇒ 已收敛为共用 `EL_TAG_TYPES` |
| 共享工具 | `selectDictTagType` 全部调用方 | 8 处（7 模板 + 1 转调） | 全部已接字典，已由判据逐个核 `useDict` |

**判"不同"的两处依据**（写进反向控制组，防"顺手统一"）：

- `system/role/index.vue` 的 status 列是 `el-switch`（**可操作开关**），不是只读渲染，
  色档由 switch 表达 ⇒ 不得改成 `el-tag` + 字典色档（会把开关降级成标签）。
- 动作语义页（`job/role/user/webHook/report/tenant/rateLimit`）的
  `status === '0' ? t(...)` 是**确认框文案**（"将设为启用/停用"），描述动作本身，
  字典改名不应影响 ⇒ 与 b440 共用同一份 `ACTION_TEXT_FILES`。

## 五、判据（21 条，9 处变异验证）

| 位置 | 条数 | 内容 |
| --- | --- | --- |
| `src/views/statusDictTagType.guard.test.ts` | 7 | 全站色档扫描锁（覆盖字符串/数字/反写三形态）+ 已修页必须接字典 + 采集面自检（>60 文件且含点名页）+ 白名单反向控制组（每项必须真有 `StatusChange`/`el-switch`）+ el-switch 不得被统一 + `DictTag` 必须复用 `EL_TAG_TYPES` + 档位表内容 |
| `src/utils/selectDictTagType.test.ts` | 9 | 命中 / 与 `selectDictLabel` 查同一行 / 数字 value / 未命中 undefined / 空字典 undefined / `undefined`+`null` / 字典行脏值（空串、自由串、带尾空格）/ 档位表恰为五档 / 对象形态 |

**采集面自检**（本轮新增的一条纪律）：全站扫描类判据必须断言
「扫到的文件数 > 阈值」且「包含点名的已知文件」。否则目录/基准写错时
扫到 0 个文件 ⇒ `offenders` 恒为 `[]` ⇒ 判据恒绿（b443 在 EP d.ts 解析上踩过同形）。

### 变异验证（8 处，全部当场红，逐处精确还原）

| # | 变异 | 红的判据 |
| --- | --- | --- |
| 1 | `dataRule` 退回 `=== '0' ? 'success' : 'info'` | 全站扫描 + 接字典（**2 条**） |
| 2 | `RecentOperLogWidget` 退回**数字比较** `=== 0 ?` | 全站扫描 + 接字典（**2 条**） |
| 3 | `tenant/nav` 退回**反写** `=== '1' ? 'danger' : 'success'` | 全站扫描 + 接字典（**2 条**） |
| 4 | 把 `dict/detail` 误加进白名单 | 白名单反向控制组 |
| 5 | `DictTag` 自己再写一份档位表 | 单源化判据 |
| 6 | `selectDictTagType` 未命中兜底 `'danger'` | 单测 2 条（未命中 + 空字典） |
| 7 | `RecentOperLogWidget` status 折回二元数字 | 「未知值不得冒充失败」 |
| 8 | `RecentOperLogWidget` 色档退回手写 | 全站扫描 + 接字典（**2 条**） |
| 9 | `selectDictTagType` 回退成"首个匹配即返回" | 「重复 value 不得被空档位遮蔽」 |

变异 7 的失败输出直接给出了证据：`expected [ +0, 1, 1 ] to deeply equal [ '0', '1', '2' ]`
—— 未知值 `'2'` 被折成 `1`（失败），主案成立。

变异 9 的失败输出：`空档位行遮蔽了后面配了颜色的同值行: expected undefined to be 'primary'`
—— 主案 C 成立。

## 六、测试环境踩的坑（值得记）

`widgetsLoadFailure.test.ts` 加 `useDict` 后**连挂 3 例**，根因不是产品缺陷：

`useDict` 经 `@/api/system/dict/data` → `@/utils/request` 发请求，而该测试的 request mock
全是 `mockResolvedValueOnce`（**按调用顺序出队**）。字典请求把本该给 `/dashboard/stats`
的那一份吃掉了，于是 `requireField` 抛 `TypeError: Cannot read properties of undefined`，
界面显示"取数失败"。

修法两条，都是"让判据测真实链路"：

1. `vi.mock('@/api/system/dict/data')` 单独分流字典请求，不占用顺序队列；
2. 用**真实 Pinia** + `beforeEach` 里 `setActivePinia(createPinia())`，不打桩 `useDict`
   —— 打桩会让"字典没被用上"这类缺陷绕开被测链路（b439/b444 的教训）。

⚠ 顺带发现：`mockResolvedValueOnce` 的**顺序耦合**本身就是脆弱点 ——
**任何新增出站请求都会静默改变既有用例的语义**。这类测试里的 mock 应按 URL/模块分流，
而不是靠"第几次调用"。

## 七、验证

| 项 | 结果 |
| --- | --- |
| `selectDictTagType.test.ts` | **12 passed** |
| `statusDictTagType.guard.test.ts` | **7 passed** |
| `widgetsLoadFailure.test.ts` | **8 passed**（+1） |
| 前端全量 | **373 文件 / 3406 例全绿**（+2 文件 / +20 例） |
| `vue-tsc --noEmit` | 0 error |
| 变异验证 | 9 处全红，逐处还原 |
| 文档五门禁 | 全绿 |

### 真机（`tests/e2e/color-probe-b445.mjs`，可反复跑）

探针**自建数据 → 验证 → 自动清理**（否则 `sys_data_rule` 在本机是空表、
`rowTags=0`，探针会拿到空数组误报 FAIL —— 第一版就踩了这个）。

```
apiLogin        ok
dictBefore      dictCode=6 正常 listClass=primary
createProbeRule ruleId=323
tagsBefore      [eq→el-tag--primary, 正常→el-tag--primary]
setListClass    dictCode=6: primary → warning
clearDictCache  ok (epoch=1)
tagsAfter       [eq→el-tag--primary, 正常→el-tag--warning]
restored        dictCode=6 → primary
deleteProbeRule ruleId=323 ok
PASS
```

三条证据链：

1. **状态列变了**（`primary → warning`）⇒ 色档确实来自字典 `elTagType`；
2. **操作符列没变**（`eq` 仍是 `primary`）⇒ 不是"整页重渲染"造成的假象，
   而是恰好那一列的字典驱动生效；
3. 目标页 `system/dataRule` 是**本轮改的 6 页之一**（不是早已走 `DictTag` 的对照页），
   所以这是对改动本身的直接验证。

## 八、挂账

**无。**

## 九、本轮教训

1. **判据的采集面比判据本身更容易出错**。b444 的 tag 判据逻辑完全正确，唯一的问题是
   `REL` 写死成单文件。立"全站扫描"类判据时，**采集面自检（数量阈值 + 点名已知项）
   必须与判据同时写**，否则目录/基准一错就恒绿。
2. **"同一个案立了，但只修了看见的那一处"是最高频的复发形态**。b440→b444→b445 三轮
   都在修 `status` 的同一个概念（文案 / 导出 / 颜色），每轮都以为修完了。
   **立案时必须同时写下"扫描面"（哪些目录、哪类文件、哪个层）**，下一轮才能判断"扫到哪了"。
3. **`t\(` 这种"末尾带调用"的正则，会把同一判据的另一半（颜色/图标）排除在采集面外**。
   扫"二元分支"时，判据应锚在 `=== '0'` 本身，而不是锚在分支体的具体形态上。
4. **可配置项不能写死等价物**：`listClass` 是管理员可配置的字典属性，任何手写的
   `'success' : 'danger'` 都是它的**过期快照**。判断"某处硬编码是否缺陷"的关键问法是
   "**这个值有没有配置入口**"——有配置入口就是缺陷，没有才是口味。
5. **`mockResolvedValueOnce` 的顺序耦合是测试层的定时炸弹**：新增一个出站请求就会静默
   改变既有用例语义，且失败信息指向业务代码（"取数失败"），完全误导排查方向。
6. **"取首个匹配"在允许重复键的数据上是未定义行为**：`sys_dict_data` 允许同
   `(dict_type, value)` 多行，任何 `find`-then-return 都会得到一个**取决于插入顺序**的
   结果。凡"从可能重复的集合里取一个"的地方，都要问"**我要的是哪个**"，
   并把选优规则写出来（本轮：优先取配了颜色的那行），而不是默认取第一个。
7. **同一份数据的不同渲染形态，"重复"的语义不同**：`DictTag` 把重复行全部渲染出来
   （视觉上并列），`selectDictTagType` 必须单选一个 —— 所以前者天然不受重复值影响、
   后者必须自己定规则。**"另一处没出问题"不能推出"这里也没问题"**，
   要先确认两处的消费方式是否同构。
8. **真机探针本身也要被判据化**：本轮探针三版才跑通（`cleanDict` 不存在却被
   `if (mod && mod.cleanDict)` 静默吞掉、`networkidle` 永不静默、目标页 0 行）。
   凡是"探针失败"的结论，必须先证明**探针能在这份代码上通过**（本轮加了
   `if (!cleared.ok) throw` 与 `if (baseTags.length === 0) throw`），
   否则"产品缺陷"与"探针缺陷"无法区分 —— 这与 b443「桩复现不了就等于没有判据」同源。
