# b447 质量批次（2026-12-02）— 字典选行与值域语义

> 前六轮的固定模板一句话：**扫描全项目，找「同一事实多套判据」，逐项落地并配可证伪判据。**
> 本轮先做垂直方向（六个新面）全部证伪，再由横向检索抓到三处真实缺陷。

## 一、立项思路：换面，而不是重复扫

前六轮已扫过的面：

| 轮次 | 扫的面 | 层 |
| --- | --- | --- |
| b439/b440 | 界面**文案**是否走字典 | 渲染 |
| b444 | **导出**侧文案是否走字典 | 导出 |
| b445 | 界面**色档**是否走字典 | 渲染 |
| b446 | **写入侧**值域闸 + **定位键**（`dict_code` vs `(dict_type,value)`） | 写入 |

b446 的教训 1 是「扫描面必须写进台账」。顺着它问：**还有哪些面从未被扫过？**
本轮逐一验证了六个候选面，**全部证伪**（详见第二节）——这与"没找到"不同，
每一面都有明确的反证，写在这里是为了下一轮不再重复劳动。

## 二、垂直方向：六面全部证伪（附反证）

| # | 候选面 | 反证 | 结论 |
| --- | --- | --- | --- |
| 1 | 前端可排序列 ⊄ 后端排序白名单（点了没反应） | 72 个 `sortable` prop 与 29 份白名单并集机械对照，**0 处不符** | 证伪 |
| 2 | 前端查询字段 ⊄ 后端 DTO 字段（筛选静默失效） | 3 个疑似点全部回码：`tenantFilter`（`ai/handler.rs:261`）、`keyword`（`recycle_handler.rs:36`）后端都有；`fields` 是导出专用参数 | 证伪 |
| 3 | DTO 声明了筛选字段但 service 没用 | 机械扫描 0 处 | 证伪 |
| 4 | 五个 `changeStatus` 入口值域闸不一致 | `role`/`user`/`job`/`tenant`/`tenant_domain` 逐入口核，启停与编辑**同闸** | 证伪 |
| 5 | 统计量多处各自计算（窗口/口径漂移） | `stats_window_start` 是唯一窗口源（`sys_oper_log_service.rs:1188`），三个产物共用 | 证伪 |
| 6 | `dict-tag` 的 options/value 配对错（渲染别的字段） | 26 处配对逐个核，全部语义正确；`configType` 用 `sys_yes_no` 是对的（值域 `Y`/`N`） | 证伪 |

> 这一节的**方法论收获**：候选面必须能被**机械对照**才有价值。
> 第 1 面第一版扫描器把 `event_key` 判成"后端不认"，原因是白名单里 `(` 与字符串
> 分行书写、我的正则只匹配单行 —— **扫描器自己的采集面出错**，不是产品缺陷。
> 修正后 0 处不符。这与 b443 在 EP d.ts 上踩的坑同形。

## 三、真实缺陷（三处，全部由横向检索或深挖抓到）

### 3.1 `system/flow` 手写字典选行，绕开 b446 的 `pickDictRow`

**取证**：`views/system/flow/index.vue:500`

```js
const leaveTypeLabel = (value) =>
  sys_flow_leave_type.value.find((o: DictOption) => o.value === value)?.label ?? value
```

**为什么是缺陷**：同一页、同一份 `useDict` 返回值，`status` 列走 `<dict-tag>`
（组件内部用 `pickDictRow` 按"信息更全"选行，b446 已收敛），`leaveType` 却手写
`.find` 取**首个匹配**。`sys_dict_data` 允许同 `(dict_type, dict_value)` 多行
（真机 `sys_normal_disable/0` 就有两行），一旦 `sys_flow_leave_type` 出现重复值，
同一张表里两列按不同规则选行 ⇒ **拼出字典里不存在的组合**（b446 主案 C 逐字同形）。

`sys_flow_leave_type` 当前**没有**重复值 —— 但那是"碰巧没坏"，
b446 立 `pickDictRow` 时 `sys_normal_disable` 的重复行也躺了很久才被发现。

**落法**：`selectDictLabel(sys_flow_leave_type.value, value)`，与全站同尺；
顺手删掉因此不再使用的 `DictOption` 类型导入。

### 3.2 `message/template` 与 `message/log` 用类型枚举渲染 `channelCode`

**取证**（两页同形，`template/index.vue:99`、`log/index.vue:127`）：

```html
<dict-tag :options="channelTypeOptions" :value="scope.row.channelCode" />
```

**缺陷本体**：`sys_msg_channel` 有两个语义不同的字段：

| 字段 | 语义 | 值域 |
| --- | --- | --- |
| `channel_type` | 渠道**类型** | 受后端 `CHANNEL_TYPES` 白名单约束（`sys_msg_service.rs:59`，五项） |
| `channel_code` | 渠道**标识** | **用户可自定义**（`ChannelAddDto` 只限长度 1..64） |

真机 `sys_msg_channel` 里 `dbg_sms`（`channel_type='sms'`）就是活证据：
自定义编码**合法且已发生**。而这两页的数据源 `SysMsgTemplateModel` /
`SysMsgSendLogModel` **只有 `channel_code`、没有 `channel_type`**
（`entity/sys_msg_template.rs` / `sys_msg_send_log.rs`），拿不到类型就无法二选一。

后果：`channelCode='email'` 撞上枚举 ⇒ 显示「邮件」（**看起来对，其实是巧合**）；
`channelCode='dbg_sms'` ⇒ `DictTag` 的 `showValue` 回落成裸码。

**顺带收掉三份副本**：`channelTypeOptions` 曾在 `channel`/`log`/`template`
各写一份，后两份只抄了前三项（漏 `wecom_robot`/`dingtalk_robot`）。

**落法**：两页改为直接显示标识本身（`el-tag` + 原值），删掉两处多余副本；
`channel/index.vue` 保留唯一一份并把五项补齐（它列的是 `channelType`，是真枚举）。

### 3.3 OAuth 的两个开关用 `sys_yes_no`（`Y`/`N`）渲染 `0`/`1` 字段

**这是本轮最重的一处，且是 b446 修复时擦肩而过的。**

**取证**：

- `entity/sys_oauth_client.rs:77` 注释：`'1'=需要 '0'=直接签发`
- `entity/sys_oauth_provider.rs:5` 注释：`'1'=首次登录自动创建 '0'=仅允许绑定`
- `sys_oauth_service.rs:563` 用 `ensure_yn_status`，只放行 `"0"|"1"`
- 真机 `sys_oauth_provider` 4 行 `auto_create_user` **全是 `'1'`**

前端却把所有相关位置都写成 `'Y'`/`'N'`：

| 位置 | 原实现 | 后果 |
| --- | --- | --- |
| 列渲染 | `<dict-tag :options="sys_yes_no" :value="row.autoCreateUser">` | 字典无 `'1'` 档 ⇒ 显示裸 `1` |
| 表单 radio | `v-for="dict in sys_yes_no"` | 提交 `Y`/`N`，被后端 `ensure_yn_status` 拒绝 |
| 写回守卫 | `isYesNo = (v) => v === 'Y' \|\| v === 'N'` | **回填 `'1'` 被判值域外，静默丢弃** |

第三条最隐蔽：`utils/epModel.ts:72-80` 的 `writeRefField` 对值域外的值**只打 DEV
console.warn 然后 return**，所以编辑弹窗里这两个开关**永远是空的**——管理员看不到
当前值，一提交还可能把有效配置覆盖掉。

**自身反证**：表单默认值写的是 `autoCreateUser: '0'` / `consentRequired: '1'`
—— **0/1**。默认值按 0/1、会话提交按 Y/N、守卫按 Y/N、后端按 0/1：
同一字段**两套判据**，正是本站反复出现的那类缺陷。

**落法（三案比较）**：

| 方案 | 值域 | 语义 | 取舍 |
| --- | --- | --- | --- |
| ① 继续用 `sys_yes_no`（Y/N） | ✗ 不符 | — | 缺陷本体，排除 |
| ② 用 `sys_normal_disable`（0 正常 / 1 停用） | ✓ | ✗ 「自动创建账号 = 停用」讲不通 | 备选 |
| ③ 本页构造 `yesNo01`（0 否 / 1 是），文案取既有 `common.yes`/`common.no` | ✓ | ✓ | **采用** |

③ 不新增 i18n 键（中英都已存在）、不改后端注册表；并注明「本页专用」——
等第三处需要时再提升为内置字典（届时按 `(dict_type, value)` 判缺失补种子，
不用 `dict_code`，这是 b446 的教训）。`enabled` 仍用 `sys_normal_disable`
（它是真的「启用/停用」，语义正确）。

## 四、同类横向检索（铁律 3，四维度）

### 维度 ①：同一判据（同一个函数的其它副本）

| 检索键 | 命中 | 判定 |
| --- | --- | --- |
| `pickDictRow` | `utils/stepby.ts` 内 2 处调用（`selectDictLabel`/`selectDictTagType`） | 已收敛，正确 |
| 手写 `.find(...)?.label` | `system/flow/index.vue` **1 处** | **同缺陷，已连带修复** |
| 手写 `.find(...)?.elTagType` | 0 处 | — |
| `channelTypeOptions` 定义 | 3 处（channel/log/template） | **同缺陷（副本漂移），已收敛为 1 处** |

### 维度 ②：同一入口（同一业务键在各层的口径）

| 检索键 | 命中 | 判定 |
| --- | --- | --- |
| `channel_code` 渲染点 | template/log 两页 | **同缺陷，均已修** |
| `channel_code` 校验 | `validate_channel_exists`（后端按 code 查渠道） | 正确：它是标识不是枚举 |
| `config_type` 渲染点 | `system/config` 三处（option/列/radio） | 不同：值域确实是 `Y`/`N`，保留 |

### 维度 ③：同一渲染分支（同 UI 模式在别处的副本）

| 检索键 | 命中 | 判定 |
| --- | --- | --- |
| `<dict-tag>` 的 options/value 配对 | 26 处 | 全部语义正确（见第二节 #6） |
| `writeRefField` 值域守卫 | 20 处 | **仅 OAuth 两页守卫与后端值域不符**，其余逐一核实正确（`menu` 的 `isYesNo` 实为 0/1、`rateLimit`/`aiConfig`/`gen` 是真 bool、`config` 是真 Y/N、`notice.notifyEmail` 是纯前端字段） |

### 维度 ④：共享工具的全部调用方

| 检出改动 | 调用方 | 验证 |
| --- | --- | --- |
| `selectDictLabel`（b446 新增 `pickDictRow`） | 22 处 | 全部跑相关测试（50 例） |
| `sys_yes_no` 字典 | 改前 4 页 → 改后 1 页（`config`） | 逐一核实剩余使用者值域正确 |

## 五、判据（11 条，10 处变异验证）

新增三个判据文件：

| 文件 | 例数 | 守什么 |
| --- | --- | --- |
| `views/dictRowSelection.guard.test.ts` | 3 | 全站不得手写 `.find(...)?.label`/`.elTagType`；唯一实现必须是 `pickDictRow`；反向控制组（非字典的 `.find` 不得误判） |
| `views/msgChannelCodeSemantics.guard.test.ts` | 3 | `channelCode` 不得交给 `channelTypeOptions`；反向控制组（`channel` 页**应当**用）；`channelTypeOptions` 只允许一份且五项齐全 |
| `views/oauthYnSemantics.guard.test.ts` | 4 | 0/1 字段不得用 `sys_yes_no`；反向控制组（`config_type` 必须继续用 `sys_yes_no`）；两页写回守卫必须是 0/1；`yesNo01` 值域与文案来源 |

### 变异验证（6 处，全部当场红）

| # | 变异 | 命中的判据 |
| --- | --- | --- |
| 1 | `flow` 页改回手写选行 | `dictRowSelection`（精确点名 `views/system/flow/index.vue`） |
| 2 | `selectDictLabel` 绕过 `pickDictRow` | `dictRowSelection` 第 2 条 |
| 3 | 采集面收窄到 `utils/` | 采集面自检报「扫到的源文件太少」（87 < 400） |
| 4 | `template` 页改回枚举渲染 `channelCode` | `msgChannelCodeSemantics` 第 1 条 |
| 5 | `log` 页恢复第三份 `channelTypeOptions` | `msgChannelCodeSemantics` 第 3 条 |
| 6 | `channel` 页删掉 `dingtalk_robot` | `msgChannelCodeSemantics` 第 3 条（点名缺项） |
| 7 | `client` 页改回 Y/N | `oauthYnSemantics` 第 1、3 条 |
| 8 | `provider` 页改回 Y/N | `oauthYnSemantics` 第 1、3 条 |
| 9 | `yesNo01` 值域改成 `'Y'` | `oauthYnSemantics` 第 4 条 |

### 判据本身的两次返工（如实记录）

**返工 1：正则描述不了括号配平。**
`dictRowSelection` 第一版写成：

```js
/\.find\((?:(?!\)\s*(?:\?\.|\.))\S)*\)\s*\??\.\s*(?:label|elTagType)\b/
```

想用负向前瞻精确描述括号内部。**实测三种目标形态全部 MISS** ——
`(?!` 在 `)` 位置本身就成立（后面是 `?.` 而非 `)`），前瞻把每次尝试都否掉了，
判据恒绿，变异 #1 抓不住。改用不依赖配平的锚点
`/\.find\([^;\n]*\)\s*\??\.\s*(?:label|elTagType)\b/`（同一语句内走到 `)?.label`），
代价是跨行链式调用会漏（本仓无此写法），收益是**它真的会红**。
这与 b443 在 EP d.ts 上「正则描述不了缩进块」是同一类教训。

**返工 2：探针按硬编码 td 索引取列，读错列导致假 FAIL。**
`oauth-yn-probe-b447.mjs` 第一版用 `tds[7]` 取单元格，实际那是 `displayOrder` 列
（值恰为 `1`），于是**修复已生效却报 `FAIL`**，我一度以为 `dict-tag` 没渲染，
先后排查了 Vite 缓存、StepTable 插槽转发、`prop` 与 `#default` 共存、
SFC 编译产物 —— 全部排除（清 `node_modules/.vite` 重启后现象不变，
而编译产物里 `default: _withCtx((scope) => [...dict_tag, span])` 完全正确）。
最终发现是**探针自己读错列**：`td[8]` 才是目标列，文案已是「是」。
改为一律**按表头文字定位**，索引只作展示不作判据。

> 教训：`el-table` 里 `td` 的 DOM 索引与模板中 `el-table-column` 的书写顺序
> **不是一一对应**（`v-if` 列会整体前移）。任何"取第 N 列"的探针都必须按表头定位。

## 六、真机闭环

### 6.0 先修一个测试层隐患：`pending` 按位置取请求

全量首跑出现 **1 例红**：`components/HeaderSearch/index.test.ts` 的
`querySearch：删空后重输相同词`，失败断言是**结果面**的
`expect(freshHits.length).toBe(1)` 实际为 `+0`。

注意它**不是** b435 已登记的那个偶发：b435 登记的是 `pending.length`（调度代理
指标），而这次红的是"旧票据结果 0 条、新票据结果恰好 1 条"里的**后者**。单文件
连跑 8 轮 0 复现，全量并行下出现 ⇒ 必须查机理，不能按偶发放过。

**根因**：用例用 `pending[0]` / `pending[1]` 按**调用次序**取在途请求。假定时器与
微任务交错时，`listUser` 的实际调用次序可能与"第几次 querySearch"不对应，于是
`pending[1]` 拿到的不是"第二次搜索发出的那个请求"，`resolve` 之后自然没有 `fresh`。

**修法**（与 b446 的教训同源：**别拿分配次序当语义键**）：`pending` 改成
`Map<query, 请求[]>` 按关键字分组 —— `listUser` 的入参 `userName` 就是 query，
正是"哪一次搜索"的语义键。取旧票据用 `pendOf('ab')[0]`、取新票据用**最后一条**，
无论调度怎么交错都指向正确的请求。

**验证**：加固后仍能把产品缺陷抓红 —— 变异（把票据判废
`!dataSearchGuard.isCurrent(ticket)` 换回 b191 之前的文本相等
`search.value.trim() !== query.trim()`）后，该用例精确变红、报"重复追加"。
加固只消除了**取请求的方式**对调度的依赖，没有削弱判据本身。

### 6.1 真机探针

探针 `tests/e2e/oauth-yn-probe-b447.mjs`，三条腿：

```json
[providerList] {"count":4,"sample":["1","1","1"]}
[autoCreateUserCell] {"idx":8,"header":"首次登录自动创建账号","text":"是","tags":1}
[editDialog] {"radio":{"options":["1","0"],"checked":["1"],"labels":["是","否"]}}
[legs] {"contractIs01":true,"listShowsDictLabel":true,"backfillLandsOn01":true}

==== VERDICT ====
PASS：接口只吐 0/1 / 列表显示字典文案 / 编辑回填落在 0-1 档
```

| 腿 | 修前 | 修后 |
| --- | --- | --- |
| 列表渲染 | 裸 `1`（`td7html` 只有 `COMMENT() + TEXT("1")`，无 `.el-tag`） | 「是」+ `.el-tag` ×1 |
| 编辑回填 | `'1'` 被 `writeRefField` 丢弃 ⇒ 无选中项 | `checked=["1"]`、`labels=["是","否"]` |
| 接口契约 | — | `autoCreateUser` 全 ∈ {0,1} |

## 七、验证

| 项 | 结果 |
| --- | --- |
| 三个新判据文件 | **10 passed** |
| 受影响模块（oauth / message / flow + 判据） | **7 文件 / 50 例全绿** |
| `vue-tsc --noEmit` | 0 error |
| `eslint`（改动文件） | 0 告警 |
| `prettier --check` | 全绿 |
| 变异验证 | 9 处全红，逐处精确还原 |
| 真机探针 | 3 条腿 PASS |
| 后端 | 零改动 |

## 八、同类检索之外的"没修"项（写明理由）

| 项 | 为什么不修 |
| --- | --- |
| `sys_yes_no` 只保留 `config` 一页在用 | 它的 `config_type` 值域确实是 `Y`/`N`（`entity/sys_config.rs:4`），是**正确用法**，不是残留 |
| `menu` 页的 `isYesNo` 名字误导（实为 0/1） | 命名问题不是缺陷；值域正确、行为正确。改名会牵动 4 个调用点且无行为收益，留待下次触碰该文件时顺手改 |
| `channel/index.vue` 的 `channelTypeOptions` 仍是手写副本 | 它是**唯一**一份且五项齐全、与后端 `CHANNEL_TYPES` 有判据钉住。提升为后端字典需要新增内置类型 + 迁移，收益与风险不匹配本轮 |

## 九、本轮教训

1. **「扫描器报的问题」先怀疑扫描器**：第 1 面第一版把 `event_key` 判成"后端不认"，
   实为正则跨不了行。任何机械对照都要先做一次**已知正例的通过性自检**。
2. **垂直方向全证伪也是有价值的产出**：六个面各有反证并写进台账，
   下一轮不必重复劳动。这比"扫了一圈没找到"强得多。
3. **探针读错列 = 没有探针**：`el-table` 的 td 索引与模板顺序不对应（`v-if` 会前移）。
   所有取列的探针必须**按表头文字定位**。本轮为此多花了约 15 次诊断往返。
4. **「碰巧没坏」不是「结构上不能坏」**：`flow` 的字典、`channel_code` 的模板数据
   当前都没触发，但规则是错的。三处修复都是把"碰巧"换成"结构保证"。
5. **修复要连着默认值一起看**：OAuth 那两个字段的表单默认值写的是 `'0'`/`'1'`，
   而渲染与守卫写的是 `Y`/`N` —— **默认值往往是字段真实值域的最可靠线索**，
   出现矛盾时以"默认值 + 后端校验 + 实体注释"三方一致的那一侧为准。
6. **`writeRefField` 的静默丢弃是隐蔽失效源**：它只打 DEV console.warn，
   生产环境完全无声。凡值域守卫与真实值域不符，表现都是"控件空白"而非"报错"。
