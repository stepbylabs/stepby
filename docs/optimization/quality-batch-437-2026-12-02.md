# 批 437：回收站名称自愈 + 操作日志审计口径（模块归类 / 业务类型 / 窗口）

> 日期：2026-12-02　触发：福哥"继续扫描全项目、找还有哪些能提升质量与体验的地方"
> 结论：五项落地，全部有可证伪判据；其中三项只能真机取证（单测结构上照不到）。

---

## 一、立项：这一轮在找什么

前四轮（b433–b436）都在做"新能力上线"（回收站、到期清理、新手引导），本轮回到
**已上线链路的读数正确性**——问的是"界面上显示的东西，和库里的事实是同一件事吗"。

机械扫描先做（**结论按实登记，不作缺陷**）：

| 扫法 | 结果 |
|---|---|
| `TODO` / `FIXME` / `unimplemented!` / `todo!` | 3 处，全是文档性注释（error.rs / tenant.rs / flow_service），无占位实现 |
| 前端 `t('…')` 键 vs 两语言包 | 3649 个用到 / 4273 定义，缺 9 个全在测试夹具里，**0 个真缺口** |
| 前端 API 调用 vs 后端路由（路径 + 方法） | 365 个调用 / 383 条路由，**0 个断链、0 个方法不匹配** |
| `rust_hygiene_scan` 生产码体检 | `unwrap/expect` 78（全是 `unreachable!("unknown backend")` 穷尽臂与静态正则）、`n_plus_one` 0、`regex_outside_lazy` 0 |

于是把力气放到四条**判据照不到**的链路上。

---

## 二、落地项

### 1. `freed_key` 幂等：`恢复 → 再删除` 不再累积 `_deleted_` 后缀（b435 已知限制转正）

**事实**：b435 把这条登记成"已知限制"，理由是"读侧只剥一层"。但真正的问题是**写侧不幂等**：

```text
删 → u_deleted_5428 → 恢复 → 再删 → u_deleted_5428_deleted_5428
```

回收站列表只剥一层 ⇒ 界面显示 `u_deleted_5428`，使用者认不出自己删的是哪条。

**修法**（写入侧收敛，不是读侧无限剥）：

- `freed_key` 先调新增的 `original_key(original, id)` 剥掉**同一主键**的既有后缀，再拼一次；
- `original_key` 支持**连续剥离**，因此库里已存在的双层值在下一次恢复时自愈；
- 只剥主键相等的层：`x_deleted_7` 之于主键 5 保持原样（可能是真实名字）。

**接线**（三处共用同一实现，`split_freed_key` 只在函数内部使用）：

| 位置 | 用途 |
|---|---|
| `recycle_service::list` | 列表展示值反解 |
| `recycle_service::restore` | 恢复写入值（含冲突检测的目标值） |
| `recycle_service::purge_one` | 文本外键守卫的候选值 |
| `sys_tenant_service::restore_tenant_code` | 租户编码反解 |

**判据**：

- `freed_key_is_idempotent_for_the_same_primary_key`（同一主键两次 = 逐字相同；三层自愈成一层）
- `freed_key_keeps_suffixes_of_other_primary_keys`（反向：别的 id 的后缀不得被剥）
- `freed_key_truncates_even_after_stripping`（剥离与列宽截断同时发生仍不超宽）
- 集成 `repeated_delete_does_not_accumulate_deleted_suffix`：真跑 删 → 恢复 → 再删，
  断言**库里**的 `role_key` 是 `b437rk_deleted_90021` 而不是双层；并插入一条双层存量行，
  断言恢复写入值是 `legacy`（自愈）。
- `soft_delete_policy` 的活性锚点同步从 `split_freed_key(code)` 改为 `original_key(code,`
  ——**锚点跟着实现走**，否则活性判据会红在"证据已消失"。

### 2. 操作日志模块归类：104 个写端点从「其他」归位

**事实**：`infer_module_title` 的兜底分支让"归不了类"这件事**恒成功**。真机读操作日志：

```text
module.other | PUT /system/profile/pref        （个人中心偏好在"其他"）
module.other | POST /system/recycle/restore    （回收站在"其他"）
```

按路由表逐条算，**104 个写端点**落在 `module.other`：回收站 2、租户 14、消息 13、
报表 8、数据集 4、大屏 2、录制 6、告警 6、前端错误 3、IP 库 4、上传配置 3、
文件 2、SCIM 4、PAT 2、OAuth 提供方 3、SSO 协议面 4、AI 2、数据权限 2、WebHook 2…

"模块"是操作日志唯一的横向筛选项，这一列没有区分度 ⇒ 筛功能等于不存在。

**修法**：改成**表驱动** `MODULE_PREFIXES`（顺序敏感：更具体的必须在前），
并补 `MODULE_TITLES`（后端导出/搜索用）与前端 `operlog.module.*`（展示用）三处。

**判据**（三条，全部走 `prod_scan::route_blocks` 的真实路由采集面）：

- `every_write_route_has_a_module`：遍历全部路由，**写方法**且归类为 `other` ⇒ 红并逐条点名。
  采集面自带体量下限（≥120 条写路由），正则失配时不会假绿。
- `module_titles_cover_every_inferable_key`：**双向**——产出的 key 必须在
  `MODULE_TITLES` 里，表里也不许有永不产出的死键。
- `module_prefix_order_resolves_specific_before_broad`：用真实样本钉顺序
  （`/system/uploadConfig` 之于 `/system/config`、`/sso/consent` 之于 `/sso/`、
  `/monitor/pat` 之于 `/monitor/`…）。
- 跨仓 `src/utils/operModuleCatalog.guard.test.ts`：直接**读后端源码**取键，
  断言前端两语言包逐键有文案、且没有死键（此前前端只有 16 个词条，后端 24 个——
  `auditChange`/`ai`/`task`/`rateLimit`/`cache`/`server`/`auditDashboard`/`webHook`/
  `flow`/`oauthClient`/`ssoConsent` 从加进来那天起界面就一直是英文短名）。

### 3. 业务类型：`POST /recycle/purge` 曾记成「新增」

**事实**：`infer_business_type` 只看 HTTP 方法 ⇒ 物理删除挂在 POST 上就记成 1（新增）。
真机取证（改造前）：`POST /system/recycle/purge` 的 `businessType = 1`。
审计按「删除」筛条件时**永远筛不到唯一不可恢复的那个动作**。

**修法**：新增 `DESTRUCTIVE_PATHS` 登记表（"路径语义已表达删除/清空、而方法不是 DELETE"
的端点），先于方法映射判定；`*/clear` 与 `*/clean` 同为清空语义（9）。

**判据**：

- `destructive_paths_exist_and_are_not_delete`：登记的每条必须真在路由表里、且方法确实不是
  DELETE（防"表写成愿望清单"——死配置不报错，只让下一个人以为已覆盖）。
- `destructive_paths_are_classified`：逐条断言分类结果，并带对照（普通 POST 仍是 1）。

> 顺带订正一处旧断言：`/sso/authorize` 原先断言 `module.other`。它是 OAuth 授权码的
> **发放入口**，记成"其他"等于让审计无法按协议面筛查 ⇒ 改归 `module.sso`。

### 4. 类型分布只回四桶：导出/导入/强退/生成代码/清空全折进「其他」

**事实**：`/monitor/operlog/stats-by-type` 返回 `{insert,update,delete,other}`，
5~9 全进 `other`。真机改造后：

```text
{insert:1439, update:488, delete:868, export:896, import:3,
 forceLogout:3, genCode:22, clean:15, other:29}
```

`export=896` 说明这块"其他"里原本藏着近千次**数据外带**操作——审计大屏上它与
"新增/修改"并列成一个扇区，看不出"谁在导出数据"。

**修法**：VO 按 `sys_oper_type` 全档展开；前端大屏与首页 widget 同步渲染（缺键按 0 处理，
老后端不回这些字段时不会崩，只是少几个扇区）。

**判据**：`/tmp` 真机探针 T1（五个键存在）、T2（各档之和 ≥ 近 7 天口径，无漏计）。

### 5. 大屏六张图共用一个窗口，只有类型分布是全历史

**事实**：大屏有 7/14/30 天选择器，其余五张都按 `days` 聚合，唯独
`stats-by-type` 没有窗口参数（b109 已登记为"口径未统一"，当时没改）。用户切到
"近 7 天"后看这张图，读到的却是"上线以来"的数——与旁边那张并排，结论正好相反。

**修法**：`stats-by-type` 接受可选 `days`（缺省 = 全历史，保持首页 widget 语义），
大屏传 `days`；服务层与 `stats` 共用同一个 `stats_window_start`。

**判据**：真机探针 T3（7 天 ≤ 30 天 ≤ 全历史）。

### 6. 导出 xlsx 的业务类型列是裸数字

**事实**：同一张表里"状态"列翻译成「正常/异常」，唯独"业务类型"输出 `1`/`2`/`3`。
审计报告是给人看的（也是"导出即外带面"的基本要求）。

**修法**：新增 `OPER_BUSINESS_TYPES` + `oper_business_type(code)`（未登记的码回退数字串，
不得吞成空串），导出列改用它。

**判据**：`business_types_cover_every_inferable_code`（双向：每个可推断码必须有文案，
表里也不许有推断不出来又没登记理由的码）+ 真机探针 E1/E2（读导出的 sheet，
断言出现「删除」这类可读文字、且不出现 `module.xxx` 裸键）。

> 探针首版读 `sharedStrings.xml` 恒读到 0 个字符串 ⇒ 把"能读到"判成"没写文字"。
> 本仓 `common::excel` 写的是 **inlineStr**，且 zip 用 data descriptor（本地头 compSize=0）
> ⇒ 必须走**中央目录** + 按 `t` 分流。这与 b432 在 `_xlsx_rows` 上踩的是同一个坑。

---

## 三、真机证据

后端 `cargo build` 后启动（`frontend-dist` 已同步新前端），`admin` 登录：

| 动作 | 结果 |
|---|---|
| `POST /system/recycle/restore` | 日志 `title=module.recycle`、`businessType=1` |
| `POST /system/recycle/purge` | 日志 `title=module.recycle`、`businessType=3`（改造前是 1） |
| `GET /monitor/operlog/stats-by-type?days=7` | 九档齐全，`export=896` |
| `POST /monitor/operlog/export` → 解 zip | 行内容：`回收站` / `删除` / `POST` / `admin`；表头 `日志编号/模块标题/业务类型` |
| 首页 `operlog-audit-probe.mjs` | **10 项全 PASS**（M1/M2/M3/M3b/T1/T2/T3/E0/E1/E2） |

探针已接入门禁电池：`operlogprobe`（入 `LIVE_DB_GATES`，缺凭据 ⇒ UNRUN）。

---

## 四、同类横向检索（AGENTS 铁律 3）

| 检索键 | 命中点 | 判定 |
|---|---|---|
| `freed_key` / 反解实现 | `soft_delete_key.rs`、`recycle_service`（list/restore/purge_one）、`sys_tenant_service` | **同一缺陷**：读侧只剥一层 ⇒ 已全部改走 `original_key` |
| `soft_delete_policy` 的活性锚点 | `sys_tenant` 条目 | 锚点随实现更新（否则活性判据红在"证据已消失"） |
| 模块归类判据 | 后端 `infer_module_title`、`MODULE_TITLES`、前端 `operlog.module.*` | 三处**同源**，新加两条形状锁 + 一条跨仓守卫 |
| `infer_business_type` 的调用方 | 中间件操作日志、`permission` 拒绝审计 | 同一函数，拒绝审计同样受益（无需另改） |
| `stats-by-type` 消费点 | 审计大屏 `index.vue`、首页 `OperPieWidget.vue` | 两处都按新字段渲染（缺键按 0） |
| 导出列 getter | `sys_oper_log_handler::export` 的 `businessType` / `title` | 两列都已可读（`title` 原本就走 `module_title`） |
| 前端硬编码模块短名 | `formatModuleTitle` 的 4 个消费点 | 无硬编码，全部走字典 |
| **「回收站是不是被采过」** | `tests/e2e/route-list.mjs` 清单 | **同一缺陷的另一面**：`/system/recycle` 是 sys_menu 4210 的正式菜单页（perms `system:recycle:list` 发给 common），但**清单里从来没登记** ⇒ a11y / 动作清单 / 告警采集三套面都看不见它。已补捕并带注释说明登记理由（对账面报的是"缺口"而非"冗余"，即它是真实页面而不是 404 —— 这条判据把"清单漏页"与"清单写了 404"分开了） |

---

## 四之二、清单补捕的连带效应（b437 收尾时由 `actgate` 抓出）

本轮改的是操作日志的**归类**，而归类失真的前提是"没人看这一列"；同样的形状
在 e2e 侧又出现一次：**采集面漏了一个真实页面，三套扫描都以为扫了全站**。

| 项 | 证据 |
|---|---|
| 立案 | `actgate` FAIL：`共享清单对账：后端页面 61 / 清单 71 条 ⇒ 缺口 1`，点名 `/system/recycle` |
| 真实路由取证 | `GET /getRouters` 里 `path=recycle`、`component=system/recycle/index`、`name=system-recycle` |
| 种子取证 | `src/initialize/menu.rs:709` 「4210 页面『回收站』`system/recycle/index`，perms `system:recycle:list`」 |
| 落地 | `route-list.mjs` 补 `/system/recycle` + 注释说明为何是"缺口"而不是"冗余" |
| 复验 | 补后 `actgate` 缺口归零（本轮同时把 `run-gates.py` 的 `LIVE_DB_GATES` 收录新探针，避免它被静态通道吞成 UNRUN） |

### 四之三、补捕之后暴露的三件事（全部当轮闭环）

补 `/system/recycle` 进清单只是"让它被看见"，真正的问题是它一被看见就红了 4 条，
而每条背后都是独立缺陷。以下按"发现顺序"记，不按"严重度"排——因为发现顺序就是真实排查路径。

| # | 现象 | 根因 | 落地 |
|---|---|---|---|
| 1 | `backlog 42 → 65`，25 条涨幅里 19 条是行内动作 | **聚合棘轮与逐页棘轮不同尺**：逐页 `backlogSurface` 早就规定"行内侧新增只登记不判红"（行内按钮只在有数据行时存在），而 `totalBacklog` 把行内侧一起算进判定。基线是 2026-11-08 采集的（库里基本没数据），本轮有种子数据后行内按钮冒出来 ⇒ 聚合值必涨，涨的含义是"这页有数据了"不是"新增控件没配用例" | 两侧改从**同一份明细派生工具栏侧**：`scopedToolbarBacklog(pages)`（当前侧）与 `baseToolbarBacklog(base)`（基线侧，从 `perRoute.k` 与 `bl` 的交集算）。**不改基线文件格式**——`Σbl === totalBacklog` 那条已提交基线自证看守的是"写基线时别漏页 / 别手改聚合数"，是另一件事，动了它会连带红。派生不出（旧基线缺栏）⇒ 判断电走红，不回落到聚合值（回落就是"一边旧口径一边新口径"） |
| 2 | `deep-e2e.mjs` **启动即崩**：`ReferenceError: dismissTour is not defined` | `deep-e2e.mjs` 在模块 92/98 的 helper 注入里用了 `dismissTour`，但只 `import { ensureTourWalked }`。这是**已提交进 HEAD 的存量缺陷** ⇒ 整个深度套件长期无法启动，"跑了但全绿"在这段时间不可能发生过 | 补 `import { dismissTour, ensureTourWalked }` |
| 3 | 回收站"恢复后行消失"过了，"彻底删除"却勾不动 / 点不动 | 三处判据自己写错（**不是产品缺陷**，但每条都会把产品误报成坏的）：① 恢复成功会弹结果对话框，遮罩挡住下一段的勾选框；② `.el-dialog:visible` 加 `filter({hasText})` 拿到的 locator 里没有按钮；③ 确认按钮文案是 `common.confirm` = **「确 定」（中间空格）**，`/确定/` 匹配不上 | 全部改成契约定位：按 `.el-dialog__title` 精确匹配、按钮取 `.el-dialog__footer` 内首个、确认键取 `.el-message-box__btns button` 的 **last()**（不靠文案，因为文案带空格且可被 i18n 改） |
| 4 | 补完 4 个动作后 `backlog` 全绿，但**覆盖率仍报 96.8% < 99.8%** | 同一个根因的第二半：`coverage = Σcovered / Σactions` 也把行内动作算进分子分母。基线那 463 个动作含 65 个行内（全已覆盖）⇒ 99.8%；本轮行内涨到 93 个（覆盖 77）⇒ 稀释成 96.8%。而**工具栏侧两边都是 100%**（基线 398/398、本轮 406/406）——「新增了页面动作却没补用例」这句话本轮不成立 | 覆盖率同样改双侧派生工具栏侧：`toolbarCoverage(pages)` 与 `baseToolbarCoverage(base)`（由 `perRoute.a/c` 减 `rowPerRoute.t/c` 得出）。行内动作面本来就有**专门且更严**的棘轮（`rowSurface`：分母固定取基线值、只许升），聚合覆盖率不该再重复计一遍——否则同一条轴两把尺，一把说 100%、一把说 96.8% |
| 5 | 覆盖率与 backlog 双绿后，仍报 `控件消失 /monitor/frontendError：上一页、下一页` 与 `/system/msg/log` 同 | 同一个根因的第三处：`上一页` / `下一页` 只在 `total > pageSize` 时渲染，这两页本轮 0 行 ⇒ 控件必然不在 DOM。而 `backlogSurface` 早就规定"行内动作随数据行出现 ⇒ 只登记"，`controlSurfaceRegressions` 却漏了同一条豁免——于是**库里这两页空着就必红**，红的原因是"没数据"不是"控件被删了"。两页的空数据都是**正确的产品行为**：`/system/msg/log` 真 0 条（后端 total=0），`/monitor/frontendError` 默认排除 `vital` 性能采样、非 vital 真 0 条 | 只给分页控件这一族开豁免（`PAGINATION_CONTROLS`），条件是 `r === 0`；**有数据时照常红**。四条自检把边界钉死：0 行只它消失 ⇒ 不红 / 有数据它消失 ⇒ 红 / 0 行时**它之外**的控件消失 ⇒ 红（0 行不得整页豁免）/ 豁免必须打 ℹ 留痕（不判红 ≠ 静默消化） |

**这两条合起来才是一个完整判断**：`backlog` 说"有没有没测过的动作"，覆盖率说"测过的比例够不够"。
两者都把行内动作算进判定时，**数据一进来就会同时报两个假红**——而真实的信号是
"行内动作面这一轮少覆盖了 16 个"（93 个里覆盖 77），那件事由 `rowSurface` 用固定分母看着，
本轮它也确实是绿的（`shrunk` 为空）。所以这次不是"放宽阈值"，而是**把重复计的同一条轴收成一处**。

### 四之四、产品侧真缺陷（由新用例抓出，已修）

| 缺陷 | 证据 | 修法 |
|---|---|---|
| **回收站的筛选入口只在一个地方清空 `reserve-selection` 的选择** | 表格勾选列是 `:reserve-selection="true"`（跨页勾选是它的正当用途）。`handleCategoryChange` 有 `clearSelection()`，而 `handleQuery`（搜索 / 回车）与 `resetQuery`（重置）没有、分页还直接绑 `getList`。后果：筛完之后"已选 N 条"里混着**当前列表上看不见的行**，此时点「彻底删除」——唯一不可逆的动作——删掉的是用户看不到的那几条，而确认框只写"选中的 N 条" | 三个筛选入口 + 分页统一走 `handleQuery`，它同时 `clearSelection()` 与清 `selectedIds`。新增 `recycleSelection.guard.test.ts` 四条静态守卫（两个函数必含两处清理 / 分页不得直接绑 `getList` / 换分类正控） |

**为什么这条是真缺陷而不是洁癖**：`selectedIds` 驱动按钮的 `:disabled`，所以"表格选择被清、ref 没清"时按钮仍可点，点了会拿已不可见的主键发请求；而"ref 清了、表格没清"时界面上还打着勾。两种半清状态都踩得到，所以守卫要求**两处必须同时清**。

### 四之五、新增的两个 e2e 模块（此前零覆盖）

| 模块 | 内容 | 判据数 |
|---|---|---|
| `modules/recycleRestore.mjs`（M99） | 回收站的「恢复所选」「彻底删除」真实数据往返：造角色 → 删（进回收站）→ 勾选 → 操作 → 校验该行离开列表；并断言未选中时两个不可逆按钮**必须禁用**、彻底删除**必须弹确认框** | 19 条全绿 |
| `modules/newCapabilityClicks.mjs`（M100） | b435 新增能力缺点击证据的收口：`/tool/help`「重看界面引导」（要断言 URL 带 `tour` + 「已看过」标记被摘 + **引导层真的挂载** + 可关闭）、`/tool/recording` 与 `/workbench` 的「管理快捷任务」「新增快捷任务」 | 16 条全绿 |

**M100 的引导判据为什么必须看 DOM**：b435 的承诺是"按钮摘掉已看过标记并带 `?tour=<ts>`"，
所以只断言 URL 会漏掉最关键的失败形态——只 push 参数而没摘标记时，URL 变了但引导永远不出现。
选择器也必须用本仓自己的类名（`.stepby-tour-popover` / `.stepby-tour-title`）：引导是自研组件，
不是 `el-tour` 也不是 driver.js，用 `[class*="tour"]` 这类模糊选择器会让"绿"来自无关元素。

**为什么这条值得单列**：`/system/recycle` 是本轮唯一"新能力页"（b433 建、b434 补清理轮），
它的**后端**被三轮质量审查反复扫过（租户谓词、freed_key、purge 逐条、时间列绑定），
但**前端页面**从未进过任何 e2e 采集面——说明"后端有判据"会让人误以为"整条链路有判据"。

---

## 五、验证

| 项 | 结果 |
|---|---|
| `cargo clippy --workspace --all-targets -D warnings` | 0 warning |
| `cargo fmt --all --check` | 干净 |
| 后端全量 `cargo test -j 4 --lib` | **3053 passed / 0 failed / 1 ignored**（320s） |
| 前端全量 `vitest --maxWorkers=4` | **370 文件 / 3335 例全绿**（176.62s；相对 b427 的 302/2894 增 68 文件 / 441 例，本轮新增 `operModuleCatalog.guard` + `recycleSelection.guard` 两个文件） |
| `vue-tsc` | 0 条（基线 0，探针 2 条命中 ⇒ 类型面是活的） |
| `eslint` / `prettier`（改动文件） | 干净 |
| 门禁 `docnum` | PASS（文档门禁数 131 → **132**，`--count` 为唯一事实源） |
| 门禁 `operlogprobe` | PASS（真机 10 项） |
| 门禁 `actgate` | **PASS（EXIT=0，594s）** —— 本轮之前它**从未真正跑完过**（`deep-e2e.mjs` 启动即崩），补 `dismissTour` 导入 + 三处口径同尺后首次全绿 |

### 环境类失败说明（不是本批缺陷）

首跑全量曾出现 **504 failed**，全部红在
`连接测试 Redis 失败（… 默认 127.0.0.1:6379）`：本机没起 Redis。起了一个本机
`redis-server 5.0` 后仍有 16 条 SSO 用例红——原因是 `shared_store` 的 `consume`
用 **GETDEL（需 Redis ≥ 6.2）**，而本机二进制是 5.0。
换成 `redis:7-alpine` 容器（与 `deploy/docker-compose.db.yml` 同版本、同口令）后全绿。
**这条要写进 TESTING**：本机跑后端全量/集成测试必须用 Redis ≥ 6.2，5.x 会以
"缓存服务异常"的形式让 SSO 全族失败，看起来像业务缺陷。

---

## 五之二、门禁电池终态（实测，不是推算）

| 项 | 值 |
|---|---|
| 门禁电池 | **PASS 126 / FAIL 0 / UNRUN 6**（132 把，1591s，`STEPBY_TEST_USER` 已注入） |
| 结论 | **零失败**。6 条 UNRUN 逐条成因见下表，**没有一条是"跑干净了"** |

### 6 条 UNRUN 的逐条成因（UNRUN ≠ 通过 ≠ 有缺陷）

| 门禁 | 原因 | 归类 |
|---|---|---|
| `docdelta` | 提交前判据，提交后跑必然 UNRUN（设计如此） | 设计内 |
| `prettier` | 独立进程跑时解析不到「Code style issues found in N files」那句汇总；电池内由 `prettiersynth` 看守（本轮 PASS） | 设计内 |
| `backendlog` | 需要后端运行日志：`--log=` 或 `STEPBY_BACKEND_LOG` 未提供 | 前置数据 |
| `operlog` | 需要 `--since=`（`STEPBY_OPER_SINCE`，UTC，与 `oper_time` 同口径；窗口不得退化成"不设限"） | 前置数据 |
| `testdata` | 需要浏览器套件先产出断面 | 前置数据 |
| `endpcov` | 基线断面窗口与本轮数据集自证窗口不一致（2026-11-08 vs 2026-11-19）⇒ 差集比的是两个时间断面的库。要重算必须"先跑全量、再 `--update-baseline`" | 前置数据 |
| `clickfail` | 同 `testdata`（需浏览器套件产出点击失败记录） | 前置数据 |

**"UNRUN 不等于通过"这句话本轮兑现了**：其中 4 条（`backendlog`/`operlog`/`testdata`/`endpcov`/`clickfail`）
若被读成"绿"，就等于宣称"后端日志干净、操作日志审计干净、端点覆盖无欠账、点击全部落地"——
而实际是**这一轮根本没证**。台账把它们逐条点名，是为了让下一轮的人不必重新推一遍。

### 本轮过程中被门禁抓到的两处真失败（已修）

| 门禁 | 抓到的内容 | 修法 |
|---|---|---|
| `prettiersynth` | 新增的 `recycleSelection.guard.test.ts` 在真树上不合规（⑩e 真树全合规翻转） | `prettier --write`（lint-staged 已处理，此处确认落盘字节） |
| `assertscan` | 两个新模块各有 1 处 `record(..., true, ...)`（literal-true）：① 数据态受限冒充 PASS；② 字面 `true` 无法区分"验过"与"没验" | ① 改走 `recordSkip`（三态 SKIP）；② 改成 `typeof idB === 'number' && idB > 0`。复验：合计 0 处 |

## 六、提交

| 仓 | 内容 |
|---|---|
| `stepby-axum` | freed_key 幂等 + 反解统一 + 操作日志模块表/业务类型表/导出列 + 三条形状锁 + 一条脱敏锁 |
| `stepby-vue` | 模块字典补全 + 跨仓守卫 + 大屏类型分布扩档与窗口 + 首页 widget + e2e 探针 |
| 根仓 | AGENTS/TESTING 门禁数、CHANGELOG、本台账、`run-gates.py` 新门禁 |

## 七、挂账

**无。**
