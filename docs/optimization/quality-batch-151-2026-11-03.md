# 批次一百五十一（2026-11-03）·「看得见但点不动」的另一半：「写着生效其实从不生效」

> **档位：增量轮**（按 AGENTS 轮次节奏，全量排在 b160）。本批只跑"产生变化 / 优化增强 / 新功能 /
> 受影响面"的判据：main 受影响 28 功能、deep 定点 12 模块、a11y **全站**（成因见 §6.3）、
> 门禁电池按影响面实跑 19 把；后端 `stepby-axum/src/**` 本批**零改动**（`git status --porcelain | wc -l` = 0），
> 所以 `libtest` / `clippy` / `fmt` / `docgate` / `governance` / `migration` / 数据面扫描族
> **结构性不受影响**——这一句是派生理由，不是"上次是绿的"。读数见 §8。
>
> 本批的主线是一句话：**"配置项存在、界面能改、后端照做，不等于前端真做了这件事"**。
> 全站 61 个菜单页的「是否缓存」旋钮拧了两年，`<keep-alive :include>` 一次都没命中过；
> `el-config-provider` 上那句 `:dialog="{ closeOnClickModal: false }"` 被 EP 静默丢弃；
> 而**类型门禁之所以从没报过这些**，是因为它自 Initial commit 起就是瞎的（§4）。

---

## §1 keep-alive 的名单与组件名不同源 ⇒ 全站页面缓存是假旋钮

**症状与立项**（用户可见的那一面）：菜单页把「是否缓存」设为"缓存"后，页内填的筛选条件、
滚到的页码在离开再回来时全丢了——和"根本没缓存"逐像素同形；反过来设成"不缓存"的页面，
行为也和"缓存"页一模一样。也就是说 `sys_menu.is_cache` 这一列**在真实链路上没有任何消费方**。

**根因（一条比较，两半都错）**：`<keep-alive :include>` 比的是**组件自己的 `name`**，
而 `tags-view` 的 `cachedViews` 历史上装的是**路由名**：

| 位置 | 改造前写的值 | 真实形状 |
|---|---|---|
| `cachedViews` 条目 | `system-user`（路由名，由后端 `getRouters` 按 path 派生） | `AppMain.vue` 的 include 要的是组件名 |
| 组件 `name` | `User`（`views/system/user/index.vue` 的 `<script setup name="User">`） | 与路由名结构上永不相等 |

两边都有"名字"，但**不是同一个命名空间**，所以 include 恒不命中。这一条不是推断：
运行库 61 个 `menu_type='C'` 且 `is_cache='0'`（缓存）的菜单页里，
实测 `src/views` 80 个视图声明了组件名、**61 个菜单页中 48 个有名、13 个一个名字都没有**
（尺：按 `sys_menu.component + '.vue'` 打开文件匹配 `<script setup … name="…">`；
无名清单 = `tool/build`、`tool/swagger`、`tool/recording`、`system/notice-center`、`system/scimGroup`、
`system/tenant`、`system/tenant/nav`、`system/tenant/domain`、`dashboard`、`flow/designer`、
`report/dataset`、`report/view`）。**即使把口径改成组件名，这 13 页仍然匹配不上**——
所以修法必须同时回答"没写名字的人怎么办"。

**修法（四条，缺一不可）**：

1. **缓存身份单一实现** `viewKeepAliveName(view)`（`store/modules/tagsView.ts`）：
   从 `route.matched` 末端往下找**第一个既不是 `Layout` 也不是 `ParentView`** 的组件对象的 `name`，
   取不到就返回空（这一页不缓存），绝不用路由名"凑一个"——凑出来的键两侧仍然不同源，只是把坑藏深一层。
2. **`cachedViews` 改存这个身份**，`delView` 先解析身份再删（原先按路由名删，删的是不存在的条目）。
3. **`plugins/tab.ts` 的 `refreshPage` 不再把组件名塞进 `obj.name`**：
   `name` 在别处是**路由名**，两种语义共用一个字段正是本条缺陷的源头；
   现在走 `keepAliveName` 独立字段，`View.keepAliveName` 成为唯一缓存身份。
4. **给无名组件补身份** `withKeepAliveName(modPromise, routeName)`（`store/modules/permission.ts`，
   只挂在 `filterAsyncRouter` 的**字符串 component 支**）：模块解析完成时，
   仅当 `typeof comp.name !== 'string'` 才就地写 `name = route.name`。
   已有名字的组件**一个字都不动**（`User` / `Dict` 是既有约定，模板里可能按该名递归自引用），
   `__name`（vite 按文件名注入、本仓全是 `index`）保持原样。
   这一条把"有没有缓存身份"从"当初建页的人记没记得写 name"变成**结构性保证**——
   新增页面自动有身份，而不是给每个新页面留一条只有踩过才知道的坑。
   同名风险已量过：`src/views` 80 个声明组件名**零重名**，include 不会串页；
   `stillUsed` 逻辑继续处理"同名两页共用一条 include"的既有情形。

**顺带修掉的第二半**（同一处代码里的另一个真错）：`filterAsyncRouter` 的 else 支原先把
**已经是组件对象**的条目也送进 `loadView(对象)` ⇒ 查不到 ⇒ 落进 404 兜底并误报"组件不存在"。
现按 `typeof route.component === 'string'` 分叉，对象支原样保留。
`AppRouteRecord.component` 的类型是 `string | RouteComponent`，三条字面量比较
（`Layout` / `ParentView` / `IframeToggle`）**不能**把 `string` 收窄掉（字面量不是它的子类型），
直接传进 `loadView` 就是 §4 恢复类型面之后报出的 TS2345。

**浏览器级证据**（不是读内部字段，而是读用户可见的性质）：
本批的一次性无名页探针（不入库，判据形状已在 N-151-E 里用文字留下）对两枚**无名页**做
"页内第一个可写输入框填 `b151-ka` →
SPA 去 `/system/user` → SPA 回来 → 回读该值"：

```
RESULT /system/tenant    {"compName":"system-tenant","cachedHasCompName":true,"值仍在":true,"往返前值":"","往返后值":"b151-ka"}
RESULT /tool/recording   {"compName":"tool-recording","cachedHasCompName":true,"值仍在":true,"往返前值":"","往返后值":"b151-ka"}
```

`cachedViews` 里同时留着 `["system-tenant","User"]` / `["tool-recording","User"]`——
两页往返之间都活着，而 `compName` 恰是补出来的路由名。**改造前这两页必然重建**（include 无匹配）。

---

## §2 `useDict` 缓存作废后，已挂载的页面永久空白

**症状**：字典类型页点「刷新缓存」（或后端字典增删改自动作废缓存）之后，
**已经开着**的用户页 / 字典页里的「状态」下拉、标签列仍是旧数据，且不会自愈——
因为 `useDict` 的读数只在组件 `setup` 时取一次快照，作废动作发生在另一个页面。

**修法**：`src/utils/dict.ts` 在**有作用域**时注册一条监听
（`getCurrentScope()` 是这一区分——生产里 `useDict` 全部在 `setup` 内调用，监听随组件卸载释放；
没有作用域还挂，就是给每个裸调用点留一条永生监听）：监听读数变为 `null`（被作废）即重新发起加载。
`store/modules/dict.ts` 侧配套：`setDict` 成功即 `clearFailed(key)`（**恢复后旧提示必须自己消失**）、
作废时同样撤销归因、登出/换号清空归因表（会话边界）。

**判据**：`src/utils/dictInvalidate.test.ts` **5 例**（runner 实测）——含"③ 重取失败：只补这一轮，
不得轮询，并落可归因的失败记录"；浏览器面由 §6 的 F160 ⑫⑬ 判。
**盘上变异**：摘掉 `if (getCurrentScope()) { watch(...) }` 整块 ⇒ F160 **恰红 ⑫⑬⑭ 三条**
（`作废前=2 → 作废后=0`、`作废后新增出网=0`），而前提腿 ⑨⑩⑪ 与 ①–⑧ 保持绿 ⇒ 三条腿互不顶班，
判据测的确实是自愈本身，不是"页面还在"。

---

## §3 收 b150 N-150-A：「因为失败而空」与「本来就没有项」必须是两种界面

b150 挂账原话是"下拉框因失败而空与合法为空在界面上仍同形，做成可见失败态需要给每个字典消费点加出口——
那是另一个采集面"。本批的处理方式**不是**去 30 个页面各挂一条提示（那是 30 份实现，必漂，
也正是 ㉘ 立的那条纪律反对的），而是**收成两个出口**：

1. **`DictTag` 的单元格回落**（`src/components/DictTag/index.vue`）：
   改造前 `unmatchArray` 对"`options` 非数组或空数组"提前返回 `[]`，于是字典**没加载出来**
   （`useDict` 的失败读数正是 `[]`）与"该类型合法零条目"都渲染成空白单元格，
   和"这行本来没值"逐像素同形。现在空选项时值仍然是事实，必须走未匹配回落（由 `showValue` 决定说不说出口）。
   判据 `src/components/DictTag/dictTagEmptyOptions.test.ts` **6 例**。
2. **App 级唯一出口** `src/components/DictFailureNotice/index.vue`：
   挂在 `el-config-provider` 内、`router-view` 的**同级**（不在 `.app-main` 里），
   只消费 `dictStore.failed`（按 key 去重、带 HTTP 状态码），给一条告警 + 重试入口；
   取不到状态码记 `status=0`（"无法证明是哪一类失败"），不得冒充某一类（b140 ⑥ 同族）。
   因为是 App 级，30 个消费页**零改动**就都有了出口。

**为什么这条不是"多一句提示"**：失败时用户看到的是"这个筛选框没有选项"，
最合理的动作是"这里本来就没错"，于是他去改别的、或者放弃操作——
把失败伪装成空，等于把一次可归因的故障变成一次不可归因的困惑（AGENTS ㊷①的同一句话，这次在字典面上）。

**语言切换的第二断面**：`useDict` 的选项标签按当前语言解析，改造前 `dict.test.ts` 里那条用例
断言的是"派生发生在写入时"的形状，于是语言切换后**读数不重解析**这件事没被任何判据看见。
本批把组合子改成惰性派生（`resolveDictOptions(raw, getLanguage())` 在 `computed` 内），
并新增 `src/utils/dictLocaleSwitch.test.ts` **2 例**（切换后必须重新派生 + 不误伤缓存）。

---

## §4 类型面：`global.d.ts` 是一份**脚本**，于是 `declare module 'vue'` 成了环境遮蔽

**立案事实（实测，不是推断）**。`src/types/global.d.ts` 无顶层 `import`/`export` ⇒ 是**脚本**；
而里面写着

```ts
declare module 'vue' { interface ComponentInternalInstance { proxy: any } }
```

在脚本作用域里这不是 module augmentation，而是**环境模块声明**：它不合并，而是**整块顶替**真实的 `vue` 模块。
后果链：`import { ref } from 'vue'` 得到 `any` ⇒ `Ref<T>` 得到 `any` ⇒ pinia 选项式 store 的 state
在 store 之外也得到 `any`。也就是说门禁电池里那把 `vuetsc`（HEAD 命令是裸 `vue-tsc --noEmit`），
**自 Initial commit 起对整个 Vue 类型面结构性失明**——它一直"绿"，因为它看不见任何东西。

移除遮蔽后同一条命令实测报 **1885** 条错误；补齐四项"运行时注册了、类型层却不知道"的增强
（`GlobalDirectives` / `ComponentCustomProperties` / `GlobalComponents` / `ComponentCustomProps`，
新文件 `src/types/vue-globals.d.ts` + 守卫 `src/types/vueGlobals.guard.test.ts` **17 例**）
后降到 **791**；本批继续按根清理到 **545**（114 个文件，
按码 `TS2322=308 / TS2345=156 / TS2339=20 / TS2367=16 / TS18047=12 / TS18048=10`）。

**因此新工具判两件事，缺一不可**（`scripts/check-vuetsc.mjs`，`--selftest` **22 条双向**）：

1. **活性**：跑批前往 `src/`（已 gitignore）写一枚**已知必错**的探针，跑完必须读到它报的两条 `TS2322`。
   读不到 ⇒ 类型面又失明了 ⇒ **EXIT=2（UNRUN）**，不是"零错误所以通过"。
   这一条是防"把遮蔽改回来当改进"的关键：**失明时错误计数会暴跌**，
   任何"只许降"的棘轮都会**奖励重新致盲**（㉗/⑯(c) 的反面形态），所以尺必须先证明量得到东西。
2. **棘轮**：逐文件条数与总数都只许降；新文件带新错误 ⇒ 红（基线里没有 = 承诺为 0）。
   `--update-baseline` **先比后写**（⑤：退出码撤不回已经写出去的文件）。

载体：电池新增 `vuetscsynth`（自检）与把 `vuetsc` 的本体命令从裸 `vue-tsc --noEmit`
换成这把尺——**同名换载体，不是新增一把**（电池条数由 98 → **100**，净 +2 = `gatesynth` + `vuetscsynth`，
差集由 `GATES` 清单与 HEAD 清单**逐名对账**给，不是 `--count` 相减）。

---

## §5 恢复视力之后，第一批"界面在撒谎"的假功能自己浮出来

这一节是 §4 的交付物，而不是附带好处。每一条都是**类型报错指着的真实缺陷**：

| 站点 | 报错的形状 | 真实后果 |
|---|---|---|
| `src/App.vue` | `el-config-provider` 的 `dialog` 上下文没有 `closeOnClickModal` 这个键（EP `dialog.d.ts:168-173` 只有 `alignCenter/draggable/overflow/transition`） | 那句"禁用点击遮罩关闭、防止误点丢表单"**运行时被静默丢弃**——用户一直可以一键丢掉正在填的表单。真正的防护是每个含表单的对话框绑 `:before-close`（×/遮罩/Esc 三通道都汇入它），由既有守卫 `dialogCloseSemantics.guard.test.ts` 逐块判 |
| `src/utils/pdf.ts` | `image: { type: 'jpeg' }` 在字面量对象里被放宽成 `string`，而 html2pdf 的 `.d.ts` 把 `type` 收成枚举 | 这一行上方那句 `@ts-expect-error` 名义上压的是"库类型不全"，实际压住的是**我们自己没写 `as const`**——顺带把链路上任何真类型错误一起盖掉。改成 `type: 'jpeg' as const` + 删掉整行豁免 |
| `src/store/modules/permission.ts` | `loadView(route.component)` 的 TS2345 | §1 那条"对象支落进 404 兜底"的假功能 |
| `src/views/register.vue` | `auto-complete` 不是 DOM/EP 属性 | 浏览器按 `autocomplete` 认，写成 `auto-complete` 时**自动填充抑制从不生效** |
| `src/composables/useCrudTable.ts` | `queryParams.pageNum` 上的 TS2339（`Q extends object` 没承诺这两个键） | 不是"改个泛型"就完事：约束改成 `CrudPageQuery` 之后，把 id 列指错类型的配置在类型上就拿不到 id ⇒ **不发请求** + DEV 点名是哪个键（`makeIdPicker`），而不是让 `getApi(true)` 那串垃圾出网 |
| `src/views/tool/build/*` | `vuedraggable` 的环境声明同样遮蔽了它的 props | 设计器里 `activeValue` 一族读写在类型上是 `any`；本批补 `activeValue.ts` 单一实现 + **10 例**（含"取不到值不得静默当成第一项"） |

**一条方法论**：`@ts-expect-error` 与被放宽的字面量都是**债务的记账方式**，不是债务本身；
只在类型面重新可见之后，才知道哪些"豁免注释"描述的是一件从未成立的事。

---

## §6 判据面：F160 十四条，与三处"判据红在自己的假设上"

`--feature=160`（字典作废自愈 + keep-alive 身份）十四条判据分成三层，顺序承重：

| 腿 | 判什么 | 为什么必须有 |
|---|---|---|
| ⑨ 前提其一 | 作废**前**选项数确有 ≥2 且本轮 SPA 未重载 | 没有它，"作废后没选项"也可以是"这页本来没选项" |
| ⑩ 前提其二 | **实例复用**（`window.__b151SpaAlive` + DOM expando + 属性标记三件同时成立） | 没有它，"选项还在"可以只是新挂载的页面重新拉了一次 |
| ⑪ 作废 | 真打一次 `refreshCache` 且返回 200 | 事件必须是真的，不是本地猜的 |
| ⑫ 自愈 | 复用实例上选项在作废后仍 ≥2 | 本批的主判据 |
| ⑬ 真实重取 | 作废后确有 ≥1 次新的字典出网 | ⑫ 的负向对照：证明不是"缓存没清所以看起来好" |
| ⑭ 合法空字典 | 空选项时**必须不报失败**（与 §3 的分形对上） | 防止把"合法为空"修成"每轮一条告警" |

**三处踩坑，全是判据自己的形状假设**：

1. **`mode="out-in"` 让"当前页"与"文档里的那个容器"不是同一件事**。
   `location.pathname` 在导航那一刻就改，而新页面节点排在上一页**离场之后**插入 ⇒
   那一拍文档里唯一的 `.app-container` 是正在离场的字典页容器。
   第一版因此读出 `实例复用=false` 而 `作废后=2`，我先误判成"文档里有两个容器"，
   改成 `hosts===1` 之后变 `容器1/标记0`——**落定的正确语义是"剩下的那一个就是带标记那一个"**
   （`hosts===1 && marked===1`），且 ⑫⑭ 必须**先 settle 再读数**，
   否则读到的选项数是**字典页自己的「状态」筛选**答的。
2. **EP 的下拉 popper 被 teleport 到 `body`**：作用域只能限定**点哪一个 `.el-select__wrapper`**，
   计数仍须取全局可见项。把计数也写成容器后代 ⇒ 恒为 0 ⇒ 判据红在自己的假设上（⑯(c)）。
3. **`statusOptionCount` 的预算与止损**：轮询到 `n >= atLeast` 才返回，预算走完仍要返回实测值
   （拿 `-1` 与"取到 0"混用会把"读不到"读成"没有选项"），并留一条 `i > 200` 的止损，
   防止外部把预算改坏时变成死循环。

**证据轮的诚实记录**：`--feature=160` 在最终字节 **15 通过 / 0 失败**（14 条判据 + F0 注册表自检）；
变异 A 轮 **恰红 ⑫⑬⑭**，其余全绿。

---

## §7 本批自曝（十条，都是"照常绿"或"红错对象"的形状）

1. **`vitest` 的钩子预算从来没写过**：门禁整跑到 vitest 时 `passwordRule.test.ts` 的
   `beforeEach`（`resetModules` + 动态 import）报 `Hook timed out in 10000ms`，
   同轮整跑耗时 **92.69s**，而**隔离复跑该文件 3.63s / 1 passed**——
   与 b88 那次 `testTimeout` 一模一样的形状：**结论由机器忙不忙决定**。
   差别在于那次改的是 `testTimeout`，而**钩子另有 `hookTimeout`，默认 10s，本仓从没写过**。
   修法取全局值 30s（与 `testTimeout` 同值），**不给失败的这一条开小灶**——
   "只给报出来的用例加超时，等于把同一风险留给下一条还没被测到的钩子"（AGENTS ④ 原话）。
   `retries` 保持 0（不把红洗成"重试之后绿"）。改后全量 **254 文件 / 2415 例 EXIT=0**（67.87s）。
2. **测试没收拾自己造的状态**：F40「搜索保存」真实按了「搜索」，于是
   `search-persist:user-list` 里留下一条 `userName=test_persist` 的已保存查询，
   而持久化的语义就是"下次进这页自动带上它"（**产品这样做是对的**）。
   坏的是全量轮里 F40 与 F52 分属两个分段进程（1-24 / 25-48 / 49-72…），localStorage 不跨进程，
   残留从未被下一个功能看见；而按影响面跑子集时两段共用同一浏览器上下文 ⇒
   F52 一进 `/system/user` 就被这条筛选滤成 0 行，「打印弹窗有真实数据行」红在**上一功能的残留**上。
   处置不是放宽 F52，而是给 F40 加一条 **3c 收尾判据**（清空后**回读证明它真的没了**）：
   复跑同一子集 **266/266、❌0**，F52 那条读数 `弹窗行数=2 脚本数=0 标题="用户管理"`。
   第一轮那把（`tests/e2e/_logs/b151_leg_main.log`，265 项 / ❌1）因此**作废但不删除**——
   它是这条残留存在的证据。
3. **`check-vuetsc` 第一次真跑抓到的是本批自己新写的测试码**：`permission.test.ts` 那条
   `withKeepAliveName` 用例把 `Promise<unknown>` 的结果直接 `.default` 取用（TS2571 + TS2339），
   棘轮当场从"基线 1 → 本轮 2"报红。**按根修**（夹具类型带 `name?: string`、结果先收窄），
   不加豁免、不抬基线。这是"新写的用例/注释也要自己先跑一遍"这一族的又一次复发。
4. **`git` 的 CRLF 警告不是门禁**：`src/store/modules/permission.test.ts` 的工作树漂成 CRLF
   而 `git status` 一字不显（blob 仍是 LF），只有 `eolcheck` 看得见（R1 FINDING）。
   按声明归一字节后 `eolsynth` / `eolcheck` 双绿。这条是 b140(i) 的第二次实测复发。
5. **电池本体此前不被自己的扫描器扫**：`run-gates.py` 旧写法按 basename 跳过自己，
   于是 `--selftest` **没有派发面**——b150 写进那条自检的 ④ 两条断言因此**从没被执行过**（结构上是虚锁），
   而"删掉某条自检条目"这件事在旧口径下同样隐身。本批取消该豁免并新增常驻条目 `gatesynth`
   （现 **61 条双向**），同时给 `EXTERNAL_SELFTEST` 的**三种形状各配一条用例**
   （登记的 `--selftest` 派发 / 有派发但载体文案没了 / 两支同时成立的合规正控）——
   旧夹具只造了第三种，前两支结构上打不中。**参考集合不得包含被审对象自己**（㉔）这条
   在"扫自己"这件事上再一次成立。
6. **子集选择必须覆盖"前序功能会改变全局状态"的恢复路径**（本表 54(e) 的同一条），
   本批把它扩展到**持久化状态**：不只是语言/主题/尺寸，还有搜索条件。
7. **同批内第二次把行尾写漂，而且这次是「照理最安全」的那类文件**：`current-baselines.json` 用
   `json.dumps` 落盘时用了默认 `newline` —— Windows 上每个换行都写成 CRLF，
   于是这份「被 `docnum` 双向锁的基线」工作树漂成 CRLF，而**它的 blob 仍是 LF ⇒ `git status` 一字不显**。
   第 4 条刚写完「按声明归一」，第 7 条就是同一只手在**同批**里再造一次，说明那句纪律的
   执行面不是「记得归一」而是「**批量改文件的代码路径必须显式 `newline=''` 或二进制写**」。
   发现它的仍是 `eolcheck`（`FINDING [R1] … 声明 eol=lf，工作树却是 CRLF`），
   而 `docnum` 那把照样绿——`json.loads` 不在乎行尾。**判据之间管的维度不同，
   「另一把也绿」不能推出「这件事没问题」**（㉘ 同一件事在输入侧的形态）。
8. **写「引用应当指向常驻载体」这句话的时候，自己写进了一枚不存在的函数名**：
   把 RUN-RECIPE 里那条「跑法 `node _scratch/b145_listener_probe.mjs`」（探针已随批次清理 ⇒ 照着做必然失败）
   改成指向 `build-freshness.mjs` 的监听者归因腿时，我把函数名写成 `parseNetSplitPids`，
   真名是 `parseNetstatPids`。**没有任何门禁红**——`recover` 判的是**路径**存在性，不是标识符。
   事后由 `grep -n "parseNet" tests/e2e/build-freshness.mjs` 一眼看出，但「一眼看出」不是判据。
   于是先量后写这把尺的可行性（md 面 **160** 份、源码面 **4707** 个文件）：
   取「反引号内 `name(`」的窄形态，文档里共 **980** 个不同名字、打不中 **17** 枚；
   逐条看那 17 枚，`SetThreadExecutionState`（Win32）/ `avg_over_time`（PromQL）/ `as_png` /
   `executablePath`（Playwright 选项）都是**外部 API 名**，结构上不可能在本仓源码里出现，
   要判它们就必须维护一张「哪些名字属于外部世界」的表——这张表每次文档提到新 DSL 都要加一条，
   与 73(a) 那张「登记一条豁免本身会坏」的表同族（写浅一层就永久打不中）。
   放宽到「反引号内裸 `name`」（不带括号）则命中 **4668** 个名字、打不中 **551** 枚，
   其中 `__dirlock` / `__scopeId` / `__vite__mapDeps` / `_b87_battery3` 这类是**产物内部字段**与
   **一次性日志名**，同样不可能在源码里 ⇒ 误报一片，结局是被放宽（⑯(c)）。
   因此**不立这把判据**，把该事实按实登记为 N-151-F（附这组实测数字），并把防它的动作写成纪律：
   **引用一个名字之前先 grep 它**。

9. **常驻文档引用"会被清理的目录"时，句子会活得比它指向的东西长**：本批三路浏览器腿最初落在
   一次性取证件所在的目录，而按 N-151-E 收口要清空它 ⇒ `AGENTS.md` / 台账里那句凭证在下一批
   打开就是 `No such file`（㉙ 讲的正是"证据里没有可复跑的标识，下一批只能重做一遍"，
   这次坏的不是 SHA 而是**文件在哪个目录**）。先量再定性，两把尺都跑在 HEAD 字节上：
   ① 一次性取证目录的引用面（扫 **149** 份 `.md`）：命中 **41** 处、去重 **26** 个名字，
   其中 **7** 个名字当前磁盘上已经不存在；② 浏览器凭证目录的引用面（扫 **55** 份：AGENTS、TESTING、
   RUN-RECIPE 与历批台账）：**322** 处 / **192** 个名字，当前不存在的只有 **3** 枚
   （两枚是 b94 那轮的历史日志，一枚是台账里当作形态示例的占位名）。
   **两个面的差别不在"是否入库"（两者都被 `.gitignore` 忽略），而在是否进清理清单**——
   浏览器凭证目录不在清单里，所以 192 枚里 189 枚至今可复盘；一次性取证目录在清单里，所以
   "98% 仍可打开"这件事在它身上结构性不成立。**因此真正的坏形状只有一型**：文档教一条**跑法**
   （`跑法 node <一次性目录>/x.mjs`），而载体在会被清空、且新克隆上必然不存在的目录里——
   照着做就是执行一条不存在的命令（与第 8 条"名字写了但不存在"同一族，只是这次坏的是**载体**）。
   处置分三类，方向刻意不同：**本批的三路日志**（判据的输入，必须留）⇒ 移进浏览器凭证目录并同步
   替换 7 处引用；**历史的三处跑法**（RUN-RECIPE 的 b134 变异脚本、b145 监听探针与预检产物目录）⇒
   **不重建那些文件**（给已结的事造尸体是另一种不诚实），而把句子改成一次性形态的描述，
   或指向**已升成的常驻载体**——b145 那枚监听探针改为指向 `build-freshness.mjs` 的
   `parseNetstatPids` / `describeListener` / `listenerAttributionLine` 与它的 `--selftest`（29 组双向），
   这样"怎么复跑"第一次有了生效路径；**本批自己写进源码的 6 处裸路径**（`src/i18n/index.ts`、
   `src/store/modules/tagsView.ts` 及其测试、`src/views/tool/build/types.ts` 两枚注释、
   `tests/e2e/main.mjs` 两处）也改成"一次性探针 + 本台账 §x"的指向——这一组的两侧计数都是 **0**
   （`git show HEAD:<file>` 0 处、工作树 0 处），因为那些路径是本批**加进去又在本批改掉**的，
   净效果是"常驻文件里从来没出现过一次性路径"；而 RUN-RECIPE 那 4 处是 HEAD 里就有的历史引用
   （`git diff -U0` 的删除侧含该目录名的行数恰为 **4**），改的是句子不是文件。
   RUN-RECIPE 里留下来的四处提及**全是形态描述或"本轮自己 cp 一份进去"的配方**，
   没有一处教人去打开上一批的取证件——这条边界就是本条要立的判据方向。
   **为什么不新立判据**：路径存在性判据（悬挂引用审计）**这次确实红了**——三枚历史引用是它抓出来的，
   不是靠肉眼；它抓不到的那一维是"这个路径属于会被清理的目录还是会被保留的目录"，
   而那判的是**忽略规则 + 清理清单**，属另一批的采集面。动作因此是纪律：
   **改完文档必须在同一批把悬挂引用审计复跑一遍**（㊳ 那条"新形状会污染相邻判据"的镜像：
   新写的文档同样会被相邻判据抓住）。

10. **提交之后回读 AGENTS 那两行，才发现载体名写错了、手抄的条数也漂了**：收口提交（根仓
   `a2d897b`）之后我按"这句话有没有生效路径"回读门禁表，抓到两处**只有肉眼才会看见**的错——
   ① 总条数那行把自检写成了 `` `gatesynth` = stepby-vue/scripts/check-vuetsc.mjs --selftest``，
   而清单里那一条的真名是 **`vuetscsynth`**；`gatesynth` 是**另一条**（`python scripts/run-gates.py --selftest`，
   汇总器自身的退出码三态分类——它此前被写进 `SELFTEST_ONLY` 自我豁免，于是"删掉一条自检条目"
   这件事在清单里结构上隐身）。两句都成立、结论是反的：**条目名与命令的对应关系写错，而这条
   判据（N-151-F）本来就不存在**，所以没有任何门禁会替我红。② 环境归因那行手抄的 `--selftest`
   **47 条双向**在本批已漂（实测脚本自打 **61**）——正是前言 72(a) 那条"记下来的数漂的时候不报错"
   的第四次复发。两处处置都不加判据、改文本：①按清单逐条改回真实对应关系并补写 `gatesynth`；
   ②把该行的条数从手抄改成"由脚本自打"（那一行本来就以"不抄进基线对账"自我豁免，
   那就连数都不留——**引用一个数之前先问这个数由谁给**）。
   取证一律 `git show` + `run-gates.py --selftest` 现跑，不用印象。

---

## §8 增量轮权威读数（最终字节）

产物：`npm run build:embedded` + `node scripts/sync-embedded.mjs` ⇒
入口 `static/js/index-CjuuonB6.js` / **163,263 字节**，镜像 1032 个文件进 `stepby-axum/frontend-dist`，
目标内 `.map` = **0**。main / deep / a11y 三路的段首预检**各自读到同一枚入口 chunk**
（㉕/㊲ 的取证形态：四路同产物才算跑在同一份码上）。

| 面 | 读数 | 凭证 |
|---|---|---|
| main 受影响 28 功能（+F0） | **266 项判定 / 266 通过 / ❌0 / 1 SKIP**（EXIT=0） | `tests/e2e/_logs/b151_leg_main2.log`（01:35:52→01:42:02Z） |
| deep 定点 12 模块（1,2,3,10,15,17,22,30,36,72,87,95） | **347✅ / ❌0 / 2 SKIP**（EXIT=0，670.5s；逐模块 86+55+29+4+14+10+16+8+9+10+95+11=347 与汇总同源） | `tests/e2e/_logs/b151_leg_deep.log` |
| a11y **全站** | **56 路由 / PASS=560 / FAIL=0 / RECORDS=560**（EXIT=0） | `tests/e2e/_logs/b151_leg_a11y.log` |
| 失败请求（deep） | **1** 条 = `M87 POST /tool/http-debug/execute` ⇒ 400「禁止访问保留域名后缀 localhost」（设计内负路径，与 b145/b149 同形） | `tests/e2e/screenshots/deep-e2e-net-1793669442735.json` |
| 后端日志（deep 窗口） | ERROR/WARN 种类 **0**（窗口内 0 条 / 窗口前已排除 13 条） | 同上 |
| 体积预算 | **10/10**：首屏 **438.4/480KB**(gzip)、CSS 35.2/40、全部 JS 1906.4/1950、单 chunk 258.4/300、两枚哨兵各 0 | `node scripts/check-perf-budget.mjs` |
| 前端单测 | **254 文件 / 2415 例 EXIT=0**（67.87s；相对 b150 的 248/2338 = **+6 文件 / +77 例**） | `/tmp/b151_vitest_postfmt2.log` |
| 类型面 | **545 / 基线 791**（−246），114 个文件，活性探针 2/2 命中；基线已落新断面 | `node scripts/check-vuetsc.mjs` |
| 门禁电池（影响面） | **PASS 17 / FAIL 0 / UNRUN 0**（19 把名、`vuetsc` 与 `perfbudget` 与 `plan` 各含自检+本体两条目，故命中 17；`eolcheck` 首跑 FAIL 1 处 CRLF，归一字节后复跑双绿） | `/tmp/b151_gates1.log` + `/tmp/b151_eol2.log` |
| eslint / `--fix`+`--write` 先手 | EXIT=0（钩子口径先手跑过，见 §9） | `/tmp/b151_hook_*.log` |

**为什么 a11y 走全站而不是受影响路由**：本批把 `DictFailureNotice` 挂在 **App 级**，
而 `App.vue` / `layout/index.vue` / `TagsView` 在**每条路由**上都渲染 ⇒ 判据输入面覆盖全部 56 条；
逐条 `--route=` 起 20 次进程反而更贵。

**为什么 actgate 不跑**（派生理由，不是"没变"）：`action-inventory` 逐页 `page.goto` ⇒
每页都是**新文档**，keep-alive 缓存在导航之间不存活，因此本批的缓存身份改造对它结构性无影响；
而新增的 `DictFailureNotice` 经实测挂在 `.app-main` **之外**（`App.vue` 里 `router-view` 的同级），
不在采集作用域内 ⇒ 动作面零漂移。这一句的两个前提各自可证伪：作用域取 b89 ㊴ 的 `.app-main` 根，
挂载点取 §6 的 `App.vue` 模板行。下一次全量轮（b160）仍会实跑它，届时这条理由退化为对账。

**后端族不跑的理由**：`stepby-axum` 工作树 0 改动 ⇒ `libtest` / `clippy` / `fmt` / `docgate` /
`governance` / `migration` / `tzaudit` / `pgscan` / `tenant` / `prodsynth` 族结构性不受影响；
`:8080` 的 exe 与 b150 权威轮同一枚（PID 31096），四路浏览器套件的预检都读到同一份嵌入产物。

### §8.1 收口期第二次重建：换名不等于换码，而"换码没有"必须由字节作证

上面那三路腿跑在 `index-CjuuonB6.js` 上。之后我又改了 **7 处源码里的文本**
（§7 第 9 条那 6 处一次性目录引用 + `main.mjs` 里两处指向），它们落在 `src/**` 与 `tests/**` ⇒
`build-freshness` 的前端腿按 mtime 判产物陈旧、EXIT=2 拦下（**这道闸本批真实生效第二次**），
于是 `npm run build:embedded` + 镜像重跑一遍，入口换名 `index-CjuuonB6.js` → **`index-DEWkFGje.js`**。

"换名是构建的下游、码没变"这件事 AGENTS ㊲/㉕ 要求用**字节**回答而不是用"我改的是注释"回答。
两棵 dist（换名前留档 vs 换名后）的对账尺与读数：

| 尺 | 读数 | 含义 |
|---|---|---|
| JS 文件 `(stem, size)` **多重集** | 两棵**完全相等**，454 类 | 没有 chunk 变大/变小、没有新增或消失的 chunk |
| **内容归一后**的集合（把引用到的 `xxx-HASH.js/.css` 折成 `@H@`，把内嵌构建时刻折成 `@T@`） | 两棵**完全相等**，454 ↔ 454，old-only **0** / new-only **0** | 每个新 chunk 都能找到一个**代码字节等价**的旧 chunk——这是"码没变"的闭合证明，不是推断 |
| 逐字节相同 / 剥哈希后相同 / 剥时刻后仍不同 | **299** / **152** / **1** | 唯一那枚剩余差异在 `about` chunk 内，长度一字未变（9532 ↔ 9532），差异是内嵌的构建时刻串 `…T01:09:28.695Z` → `…T02:10:34.090Z`（24 字符等长），不是代码 |
| 入口 chunk | **同长度 163,263**，差异 115 字节 / **16 个区间**，逐区间归类全部是被引用的 chunk 名 | `__vite__mapDeps` 的映射表就在入口里 ⇒ 换名必然改入口字节，但改的只有名字 |

⇒ 结论按实测写：**上一轮的 main / deep / a11y 读数对最终字节成立**，因为两棵产物之间
除"构建器起的名字 + 一个时刻串"之外零差异；而 ㊲ 那条"浏览器面必须有新包上的一轮"仍然**照办**，
补跑取最便宜的两条腿（一条是本批新判据的本体，一条是覆盖 56 条路由的整站渲染）：

| 面 | 最终字节上的读数 | 凭证 |
|---|---|---|
| main `--feature=160` | **15 项判定 / 15 通过 / ❌0**（EXIT=0，段首预检入口 `static/js/index-DEWkFGje.js` / 163263 字节 — 新鲜且与服务一致；F160 十四条 + F0 注册表自检一条） | `tests/e2e/_logs/b151_final_main160.log` |
| a11y **全站** | **56 路由 / PASS=560 / FAIL=0 / RECORDS=560**（EXIT=0，同一枚入口 chunk 由它自己的段首预检读到） | `tests/e2e/_logs/b151_final_a11y.log` |

deep 与 actgate 不在新包上复跑的理由与 §8 那两条同源，且这次**多了一条字节证据**：
两棵产物代码字节等价 ⇒ 670 秒的 12 模块与 300 秒的 56 页动作面对同一份码只能给出同一结论；
把它们列进 b160 全量轮仍会实跑，届时这条理由退化为对账。
**两条凭证日志的通道自证**：两条腿由一份**一次性**串行驱动脚本（写在会被清理的取证目录，不入库）
经脱离启动器起跑，`.exit` = **0**（不是末尾 `echo` 的码，AGENTS ⑫），两条腿各自的 `EXIT=0`
由驱动脚本自己落进正文凭证行——**本句刻意不写那条跑法**，理由就是 §7 第 9 条。

---

## §9 收口：提交面与悬挂

- **先手跑钩子要做的事**（㊲）：`eslint --fix` + `prettier --write` 对全部 96 个改动文件，
  实际改写 **4 个**（`src/plugins/tab.ts`、`src/store/modules/permission.ts`、
  `src/store/modules/tagsView.ts`、`src/utils/dictInvalidate.test.ts`）⇒
  重新 `git add` 后在**最终字节**上重跑 vitest / `check-vuetsc` / 受影响浏览器腿，
  而不是拿格式化前的结论当提交面的结论。
- **钩子口径第二次追到判据文本自身**：§7 第 9 条那 7 处文本改造之后，`prettier --check`
  对 `tests/e2e/main.mjs` **照常红**（那条 F40 收尾的 `return` 表达式超了 printWidth）。
  这一步不能省，因为 F160 十四条判据的**正文**就写在这个文件里——格式化前后跑出来的
  `15 项判定` 必须是同一份文本给的结论。`--write` 之后实测 **5 行**变化，
  内容是把一条 `return X === 0` 折行并包上一对括号 ⇒ **只增删空白与一对括号**（`diff -w`
  仍显示这一处，正因为多了括号字符，所以"用 `diff -w` 证明只差空白"在这里**不成立**，
  得读实际差异；这是 ⑰"陈旧性只能判语义不能判字节"在还原侧的镜像：**便宜的尺要先验证它判的是不是这一维**）。
  随后在**格式化后的判据文本**上复跑 `--feature=160` 取权威读数（见下表），
  而不是沿用格式化前那一把。
- **产物新鲜度闸本批真实生效两次**：第一次 §4（`permission.test.ts` 新写测试码），
  第二次 §8.1（7 处源码文本）。两次的正确动作都是**重构建 + 重新对账**，都不是放宽阈值。
- **行尾纪律第二次写漂**（§7 第 7 条）：`docs/optimization/current-baselines.json` 由
  `json.dumps` + 默认 newline 写出 **28 处 CRLF**，`git status` 一字不显（blob 仍 LF），
  红的是新常驻的 `eolcheck`。修法是二进制写把行尾折回 LF，并把纪律收进 §7 第 7 条：
  **批量改文件必须 `newline=''` 或二进制写**。
- **一次性凭证的归属**（§7 第 9 条）：三路浏览器腿日志从"会被清理的取证目录"移进
  浏览器凭证目录并同步 7 处引用；历史三处"跑法"改成一次性形态描述或指向已升成的常驻载体；
  本批写进源码的 6 处裸路径在同批改成"一次性探针 + 台账 §x"（HEAD 与工作树两侧均 0 处）。
- **清理**：本批的一次性探针与变异备份（`stepby-vue/_scratch/b151_*` 31 枚、根 `_scratch/b151_*` 18 枚，
  含留档的旧产物树 `b151_pre_final_dist`）在收口时删除——**只删本批自己产生的**，
  b150 及更早仍被历史台账引用的取证件不动（N-151-E 的边界）。
  删除动作落在文档门禁批次**之后**，因为"删掉取证件"会改变悬挂引用审计的输入：
  删完复跑 `recoversynth` + `recover` + `mdsurfface` + `eolcheck` + `docnum` 全部照常绿，
  并且台账里**不再有任何一枚具体的探针文件名**被引用（只剩 `_scratch/b151_*` 这种 glob 形态，
  它描述的是"这一批的取证区"而不是某个可打开的文件）。
- **提交面（㊲ 三步，顺序不可换）**：
  ① **先手跑钩子要做的事**（第二遍，落在 102 个改动文件上）：`eslint --fix` 0 error，
  另有 **2** 条"文件被 eslint 自身忽略"的**调用级**警告（点名的是 `eslint.config.mjs` 与
  `vitest.config.ts` 这两枚配置本体）——门禁正文 `eslint .` 是 **0 警告**，所以这不是被放宽的产品警告，
  而是"逐文件点名"这种调用方式自己的产物；`prettier --write` 实测**只改写 1 个**
  （`tests/typecheck-baseline.json`），它不在 `src/**` ⇒ 产物新鲜度腿不受影响、无需第三次重建；
  改写在**判据输入**上，因此 `vuetscsynth` + `vuetsc` + `eolsynth` + `eolcheck` 全部复跑，
  并直接跑一次 `node scripts/check-vuetsc.mjs` 取权威句子 = **545 条 / 114 个文件 / 探针 2/2 同数**。
  ② 重新 `git add`（102 文件，未跟踪残留 0）。
  ③ **树哈希作证**：`git write-tree` = `107a375499ef3cbfedd9bc7abc3b563c61de497e`，
  提交后 `HEAD^{tree}` **逐字符相同** ⇒ 钩子在提交时一字未改，"权威轮通过的树"就是仓库里那棵树。
- **收口门禁读数**：文档族一批 **PASS 24 / FAIL 0 / UNRUN 0**（20s），
  收口批（含 vitest / vuetsc / eslint / 体积预算 / 新鲜度 / `--plan` / 悬挂两把）**PASS 17 / FAIL 0 / UNRUN 0**（170s），
  之后因改写基线 JSON 又补 `vuetsc` 两把与 `eol` 两把，均 PASS。
- **悬挂审计（实测闭环，不是预期）**：`dangaudit` 在 `stepby-vue` 提交**之后**首跑 **FAIL**——
  基线外新增 1 枚不可达提交 `1b97116`。这正是该门禁设计要红的那一刻，动作不是放宽而是逐枚定性：
  ① 尺取 ㊲ 推论里最便宜也最强的一把——`1b97116^{tree}` = `107a3754…`，与提交后 `HEAD^{tree}`
  **逐字符相同**，也与提交前抢先 `git write-tree` 的那枚同一，且 `git diff --name-only 1b97116 HEAD`
  为 **0 文件** ⇒ 结构上不可能携带任何未提交内容（本批先手跑过钩子，钩子无事可改，所以这枚备份必然等于 HEAD 的树）；
  ② 归档：`OLDTIP=683c0fec…` → `git commit-tree 'HEAD^{tree}' -p OLDTIP -p 1b97116…` ⇒
  `NEWTIP=4820af16…`，`update-ref refs/archive/lint-staged-backups` 前移，`rev-list` 覆盖 643 枚逐枚核对；
  ③ 登记：证据按**完整 40 位 SHA** 为键写进 `dispositions`（自足、无跨条目指代），
  `--update-baseline` 先打「ℹ 归档事实待登记：stepby-vue 1 枚 ⇒ 本轮由 archived 段的自动并集写入」再落盘，
  `archived.stepby-vue.commits` **88 → 89**、`dispositions` **89 → 90**；
  ④ 复跑 `dangsynth` + `dangaudit` ⇒ **PASS 2 / FAIL 0 / UNRUN 0**（14s）。
  **全程未执行任何不可逆清理**（`git gc --prune` 一律禁止，b86 N-5）。

| 收口权威读数 | 值 | 凭证 |
|---|---|---|
| main `--feature=160`（格式化后的判据文本 + 最终字节产物） | **15 项判定 / 15 通过 / ❌0 / 0 SKIP**，EXIT=0；段首预检入口 `static/js/index-DEWkFGje.js` / 163263 字节 — 新鲜且与服务一致；点击落地采集通道三面各 +1（探针 OK） | `tests/e2e/_logs/b151_final_main160b.log` |
| a11y 全站（最终字节产物） | 56 路由 / PASS=560 / FAIL=0 / RECORDS=560，EXIT=0 | `tests/e2e/_logs/b151_final_a11y.log` |

---

## §10 本批挂账

| 编号 | 事项 | 为什么不在这批做 |
|---|---|---|
| **N-151-A** | `DictFailureNotice` 无组件级单测（行为由 `dictInvalidate` 5 例 + F160 十四条在浏览器面覆盖） | 组件级用例的增量面是"文案键可解析""重试按钮可访问名"，前者已由 `i18n-keys` 锁钉住，后者由 a11y 全站钉住；再补一份 mock 三层的挂载用例只会与 F160 ⑫ 重复。**按实登记**，若将来该组件出现第二条分支（如按状态码分文案）必须先补单测 |
| **N-151-B** | 类型债 **545** 条仍在（`TS2322=308` 为主），分布在 114 个文件 | 这是"失明 22 年"的存量债，本批只做了**可见化 + 只许降的棘轮**。清零需要按文件族逐片改（API 泛型、EP props 推断、模板事件签名三类各是独立影响面），一把全清等于同时改动 114 个文件的类型注解——与 §5 表格里的"按根修"不冲突，但属另立批次的影响面（与 N-150-C 同取向） |
| **N-151-C** | `is_cache` 只有"缓存 / 不缓存"两档，`max=20` 的页签淘汰策略没有配置面 | 本批把既有旋钮**接通**（从假功能变成真功能），扩档需要后端菜单列 + 前端淘汰策略两侧同时改，且"淘汰顺序按什么"是产品语义决定，不由工程顺手定 |
| **N-151-D** | 常量路由不经 `loadView`，所以 `withKeepAliveName` 补不到它们 | 实测尺：`src/router/index.ts` 里 `component: () => import('@/views/….vue')` 共 **20** 枚，其中 **12 枚已自己声明 `name`**、**8 枚没有**（`login` / `register` / `oauthlogin` / `lock` / `legal/privacy` / `redirect` / `error/401` / `error/404`）——而这 8 枚**恰好都在 Layout 之外**，永远不进 `cachedViews`，所以"没有 name"对它们是正确的（给不可缓存页补身份就是 §1 反对的"凑一个键"）。风险只在**将来新增一枚 Layout 内的常量路由而忘了写 name** ⇒ 那一页静默不缓存，目前没有锁判它。不在这批做的理由：判据必须先按事实区分"Layout 内/外"（源码嵌套层次，需按 `component: Layout` 的花括号区间取子树），而把 20 枚一律要求有 name 是 ⑯(c) 的"给不可能发生的形状编理由"——两把尺都得新写，且这 12 枚今天零缺陷，属另一批的采集面扩张。**本行即为该事实的登记**（下一批要么写那把区间尺，要么把常量路由收进同一条 `withKeepAliveName` 通道，两者都比现在诚实） |
| **N-151-F** | 文档里「反引号包住的标识符是否真实存在」没有判据 | 先量后写的结论，不是"没想到"：窄形态（`` `name( ``）在 md 面 160 份里命中 **980** 个名字、打不中 **17**，其中 `SetThreadExecutionState` / `avg_over_time` / `executablePath` 等是**外部 API 与 DSL 名**，结构上不可能出现在本仓源码里 ⇒ 判它必须先有一张「哪些名字属于外部世界」的表，而 73(a) 已证明**登记表自身的字面量会坏**（写浅一层就永久打不中）；放宽到不带括号则 **4668** / 打不中 **551**，多出的是 `__scopeId`、`__vite__mapDeps` 这类产物内部字段与一次性日志名 ⇒ 误报一片，结局是被放宽（⑯(c)）。**将来若要做，可行的窄口径不是"所有标识符"而是"本仓命名空间"**：只取那些同时以 `export function X` / `pub fn X` / `export const X` 形态**在册**的名字集合做参考集，判「文档写了某个 `xxxYyy(` 且它在本仓导出面与源码声明面都不存在」——那把尺的作用域天然排除外部 API。本批的替代动作是纪律：**引用一个名字之前先 grep 它**（§7 第 8 条那枚 `parseNetSplitPids` 已按实测函数名改回） |
| **N-151-E** | 一次性取证的探针脚本仍在 `_scratch/b151_*`（13 枚） | 收口时清理是本仓既定动作；其中 `b151_nameless_probe.mjs` 的**判据形状**（用户可见性质而非内部字段）值得在 b160 全量轮前升成常驻判据，届时再决定留哪份 |
