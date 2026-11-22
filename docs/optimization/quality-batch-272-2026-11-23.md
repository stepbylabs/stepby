# 质量批次 b272 台账（2026-11-23，第 45 轮·变化面轮）— 审批候选租户校验 + 管理面对齐生效视图 + 会话代次族收尾 + 导出闸族扫尾

> **起点**：b271 终态（根仓 `21a4af2` / stepby-axum `dabe315` / stepby-vue `4bbef25`），
> 三仓 tracked 干净、悬挂 20 枚无新增。
>
> **本轮性质**：第 45 个质量轮（变化面轮，距 b267 第 40 轮全量 5 轮）——只测变化面，
> 全量断面仍 b267。
>
> **选题**：三路并行深扫（后端口径族 / 后端租户与 fail-open 族 / 前端同族盲区），
> 命中 8 项确定缺陷 + 横向检索连带 3 项；E/F（越权与 fail-open）两模式零新命中，
> 历史修复（b269/b270/b149/b153/b185）全部在位且有形状锁。

## 0 裁决总览

| 来源 | 项 | 裁决 |
|---|---|---|
| 离岗自动转办（W-4） | `resolve_reassign_target` / `resolve_escalation_target` 候选解析不带租户校验，写侧 `transfer_pending_atomic` 无谓词兜底 | **真缺陷（跨租改派+单据静默卡死）**：b270 的 `grant_ends_match` 收口漏掉的同族路径 |
| OAuth Provider | `find_page_filtered` 租户只查本租户，平台行登录页真实生效但管理端查无此行；详情/列表共用 `ensure_provider_access` ⇒ 列表可见即写 403 | **真缺陷（口径分裂+假入口）**：列表/详情对齐生效视图（本租+平台只读），写侧三口保持收口 |
| ip_location | `read/upsert_config_value` 按 key 裸查（复合唯一键下两行可并存），绕过 `find_effective_by_key` 单一事实源 | **真缺陷（潜伏，治理锁遮蔽）**：读/写显式锁平台层（`find_platform_by_key`），insert 显式 `tenant_id=0` |
| WebHook 投递日志 | `deliver_body` 出站后 `finish_log` 失败上抛 ⇒ 行永久卡 `status='0'`（重试队列只认 `'1'`，管理端永远"投递中"） | **真缺陷（卡死不可恢复）**：回填失败重试一次 + `webhookStaleConverge` 每日任务把超时在途行收敛为失败终态 |
| ExcelImportDialog | `handleSubmit` 无重入闸（b259 守卫盲区：无 validate 形状）⇒ 连点并发两次导入 | **真缺陷（重复导入）**：入口读闸（写闸已在 `handleHttpRequest` 同步首行） |
| notice store | `clearAll` 不 bump 代次 ⇒ 登出瞬间在途 `listNoticeTop` 响应把旧账号数据写回新会话，且污染后"空列表才重取"判据失效 | **真缺陷（跨会话污染）**：`sessionEpoch` 判活票（b253/b257 同族缺失副本） |
| dict removeDict | 显式失效只删缓存条目，不清在途、不 bump epoch ⇒ 编辑前旧数据回写且 watch 无重取信号 | **真缺陷（旧数据永久驻留）**：无条件 bump epoch + 丢弃分支补发一轮 |
| 前端 ARIA | HeaderNotice 无 `aria-expanded/controls`；IconSelect 无 listbox 语义与方向键；Navbar 主题切换无 `aria-pressed` | **真缺陷（b201/b202 同族）**：三处补齐 |
| 连带（横向检索） | job/log、system/user、aiHistory 三处 `handleExport`/`exportHistory` 直调下载无闸（b261 统一收口外的散页） | **同族漏网**：一并加同步重入闸 |

## 1 审批候选解析的租户校验（后端 P1）

### 1.1 缺陷回码

`handle_user_disabled`（离岗自动转办）→ `resolve_reassign_target`（部门主管 → admin 回退）→
`transfer_pending_atomic`。候选链只判"可用/不等于本人/不等于提交人"，**不判租户**；
b270 的 `grant_ends_match` 收口落在手工转办（:transfer）/委派/加签与提交解析末口
（`resolve_node_assignee_pairs`），这条**系统触发**的同族编排漏收。后果与 b270 注释逐字同形：
脏部门数据（平台代管可把 A 租部门 `leader_user_id` 指到 B 租用户）⇒ A 租待办改派给 B 租用户
⇒ 对方按操作者租户过滤看不到 ⇒ 审批链**静默卡死**。

升级提醒（W-7）`resolve_escalation_target` 同形：申请人部门主管跨租（脏数据可造）⇒
任务标题跨租泄漏给提醒目标。

### 1.2 落地

- `resolve_reassign_target` / `resolve_escalation_target` 增加 `task_tenant_id` 参数；
  非 admin 候选必须 `grant_ends_match(task_tenant_id, u.tenant_id)`（与手工转办同源判据），
  跨租候选跳过并 WARN，落到 admin 回退。
- **admin（`SUPER_ADMIN_USER_ID`）豁免同租校验**：W-4 方案 §7.6 明文设计的回退终点
  （平台接手保底防待办悬空）；同租主管可用时永远优先于 admin。
- `is_active_user` 升级为 `active_user_model`（返回 Model 供同租校验），两处调用方全部迁移。
- 两处调用方（`handle_user_disabled`、`scan_timeouts` 升级分支）传 `task.tenant_id`。

### 1.3 测试（`integration_tests/flow_approver_tenant.rs` 追加 2 例）

1. `it_dirty_dept_leader_is_not_an_auto_reassign_target`：跨租脏主管 ⇒ 转办目标必为 admin
   （不是跨租主管）；对照组：同一把刀换同租主管 ⇒ 转给主管本人（证明判据是租户不是
   "永远转 admin"）。
2. `it_dirty_dept_leader_is_not_an_escalation_target`：升级轮 `notify` 含 admin、
   不含跨租主管（标题不跨租泄漏）。

**变异实证**：还原候选无租户校验 ⇒ 用例 1 红（改派目标=跨租主管 9442）；还原后 7/7 绿
（含 b152 原有 5 例——同租主管回退路径未被 admin 豁免误伤）。

## 2 OAuth Provider 管理面对齐生效视图（后端 P2）

### 2.1 缺陷回码

| 入口 | 租户可见面 |
|---|---|
| `find_all_enabled`（登录页）/ `find_by_code`（授权 URL） | `tenant_id IN (0, tid)`——平台行**真实生效** |
| `find_page_filtered`（管理列表）/ `get_provider_by_id`（详情） | 只查本租户 / `tenant_allowed`（租户 403） |

平台下发的 provider 在租户登录页出现并有功能效果，租户管理端却查无此行（b271
`search_config` 同族：生效面在管理入口缺席）。且若仅把列表加平台行而不分离读写判据，
租户点详情即 403 = "菜单可见但请求 403"的**假入口**。

### 2.2 落地

- `find_page_filtered`：`tenant_scope = Some(tid)` 改为 `tenant_id IN (0, tid)`
  （`provider_code` 全局唯一 ⇒ 无"同 key 覆盖"问题，直接并集即可）。
- 判据拆分：`ensure_provider_readable`（本租行 + 平台行，与登录页同口径）用于**详情**；
  `ensure_provider_writable`（原 `ensure_provider_access`，`tenant_allowed`）用于
  编辑/启停/删除三处——平台行对租户**只读**。
- `ProviderVo` 增加 `platformManaged`（`tenant_id == 0`），供前端标注"平台下发"并禁用写按钮。

### 2.3 测试（`integration_tests/sys_oauth.rs` 追加 1 例，service 层直测）

1. 租户（tid=9030）列表含平台种子行且全部 `platformManaged=true`；
2. 租户可读平台行详情（改造前 `ensure_provider_access` 403）；
3. 他租自建行不出现在租户列表（可见面 = 本租 + 平台，不是"放宽成一切"）；
4. 租户编辑/启停/删除平台行 → 403 三连（写收口）；
5. 对照：租户自建行 `platformManaged=false` 且可编辑；平台操作者（None）全量视角不变。

## 3 ip_location 配置读取单源化（后端 P2，潜伏）

### 3.1 缺陷回码

`read_config_value` / `upsert_config_value`（mmdb 自动更新链路）按 `config_key` 裸查，
无租户条件、无排序。`uk_sys_config_tenant_key (tenant_id, config_key)` 是**复合**唯一键，
租户同键行出现时（`Coverage::Locked` 锁降档 / 租户包备份导入旁路）`LIMIT 1` 取层不确定，
且 upsert 会把更新打到错误层——违背 `sys_config.rs:68` 声明的"config 值的唯一生效读取
入口是 `find_effective_by_key`"。当前 4 个 key 全部 platform_only（治理锁遮蔽），属潜伏。

### 3.2 落地

- 读/写改走 `SysConfigRepository::find_platform_by_key`（平台层等值谓词 = 该键族的
  单一事实源对应面）。
- insert 显式 `tenant_id: Set(0)`（与读取谓词同层；不再依赖 `Default` 的 0 值）。

### 3.3 测试

`integration_tests::ip_location` 5/5 绿（更新闸门/凭据保存链路回归，行为不变）。

## 4 WebHook 卡死投递行收敛（后端 P2）

### 4.1 缺陷回码

`deliver_body`：`log_repo.insert`（status='0' 进行中）→ 出站 HTTP（不可回滚）→
`finish_log(...).await?` 失败**直接上抛**。b191 只堵了 `build()` 失败路径（照常走统一
finish_log），`finish_log` 自身失败仍留卡死行：重试队列只认 `status='1'`
（`find_failed_by_ids`），该行永远"投递中"且不可重试，管理端显示停在"进行中"。

### 4.2 落地

- **回填重试**：`finish_log` 失败先 WARN + 立即重试一次（DB 抖动多为瞬时），仍失败才上抛
  （`response`/`error_msg` 原值保留给 `DeliveryResult`，重试用 clone）。
- **每日收敛任务** `webhookStaleConverge`（cron `0 40 4 * * *`，比照 tokenRevocationCleanup
  范式挂 `register_builtin_scheduled_jobs`）：把 `status='0'` **且** `status_code IS NULL`
  **且** `create_time` 超 1 小时的行收敛为失败终态 + 明确 error_msg
  （"出站请求可能已发出且结果未知，请人工核对后决定是否重发"——不冒充确认失败）。
  收敛后行进入失败终态，管理端可见、**可重试**（进入 `find_failed_by_ids` 范围）。
  阈值 1 小时 >> 出站超时上限 30s（`MAX_TIMEOUT_SECS`）+ 回填毫秒级 ⇒ 不可能误伤真在途；
  `status_code IS NULL` 谓词把正常成功行（status='0' 且已回填 200）排除在外。

### 4.3 测试（`integration_tests/webhook_unify.rs` 追加 1 例）

四行对照直插 DB：卡死行（'0'/NULL/2h 前）收敛为 '1' + error_msg 含"回填丢失"；
成功行（'0'/200/2h 前）、在途行（'0'/NULL/刚创建）、失败行（'1'/500）三者**均不动**
（`converged == 1` 精确断言）。

## 5 前端提交/导出闸族（H-1/H-2 + 横向连带）

### 5.1 ExcelImportDialog `handleSubmit`（P1）

`isUploading` 的写闸在 `handleHttpRequest` 同步首行，但提交入口**不读闸**——EP 的
`:loading` 只改样式不拦点击（b261 useExport 注释同一威胁模型），上传在途连点"确定"
会重复 `submit()` ⇒ 并发两次 `/system/user/importData` ⇒ **重复导入**。b259 修 12 处时
该组件因无 validate 形状不在守卫面上（两把守卫尺的盲区：`submitGuard` 只扫
callback-validate 形状、`busyGateOrder` 只判"占闸晚于 await"——本例无 validate、
写闸在另一函数）。

**落法**：入口 `if (isUploading.value) return`（EP 的 `submit()` 同步派发
http-request ⇒ 第一次点击返回前写闸已置位，第二次点击必被拦下）。

### 5.2 recording `handleExport`（P2）

下拉导出零闸：无在途 ref、无 confirm。连点同一项并发多个 `exportScript` 下载。
**落法**：`exportInFlight: Set<string>` 按 `${recordingId}:${format}` 分键
（允许不同行/不同格式并行，同一份脚本重复点击被拦），占闸先于 await、finally 释放。

### 5.3 连带（横向检索发现，同一渲染分支的散页副本）

b261 的统一收口（useExport/useCrudTable）没有覆盖**散页直调 `download()`** 的入口：

| 命中点 | 原状 | 落法 |
|---|---|---|
| `views/monitor/job/log.vue` `handleExport` | 无闸 | `exportInFlight` ref + finally |
| `views/system/user/index.vue` `handleExport` | 无闸 | 同上 |
| `views/monitor/aiHistory/index.vue` `exportHistory` | 有占闸无读闸（连点双双通过并发） | 入口补 `if (exportLoading.value) return` |

## 6 前端会话代次族收尾（J-1/J-2）

### 6.1 notice store 僵尸 pending 跨会话写回（P1）

`clearAll`（登出）只清已落地字段，动不了在途闭包：登出瞬间恰有 `listNoticeTop` 在途时，
旧账号响应 resolve 后**无条件**写回 `topNotices/unreadCount/readIds`；且污染后
HeaderNotice 挂载判据 `topNotices.length === 0 && !loading` 不再成立 ⇒ 新账号铃铛
**永远停在上一个账号的公告**（无任何重取触发点）。

**落法**（b253 dict.epoch / b257 apiCache.sessionEpoch 同族缺失副本）：

- state 增加 `sessionEpoch`；闭包开头取 `epochAtStart`，**每次写回前**对表
  （`alive()`），过期则整体丢弃（不写任何字段、不续跑补刷循环）。
- 失败分支同样判代次：旧账号的 `loadFailed` 归因不得进新会话。
- `clearAll` 递增代次。
- finally 只在 `alive()` 时清 `refreshPromise/refreshQueued`——旧闭包不得清掉
  新会话已在途的 promise（否则新会话并发去重被静默拆掉）。

**测试**（`notice.test.ts` 追加 2 例）：迟到响应整体作废（新账号数据不被覆盖）；
失败归因随代次作废（新会话 `loadFailed` 保持 false）。18/18 绿。

### 6.2 dict `removeDict` 显式失效不清在途（P2）

`removeDict` 只删缓存条目：该类型恰有在途 `getDicts` 时，回写判据（epoch 未变）成立 ⇒
resolve 后把**编辑前**旧数据 `setDict` 写回；条目回来了 ⇒ `useDict` 的 watch 判据
（条目变回 null 才重取）不再成立 ⇒ 已挂载页面的下拉**永久停在旧值**。

**落法**：

- `removeDict` **无条件 bump epoch**（覆盖"无条目 + 在途"窗口——返回 false 也要失效）；
  条目已删 ⇒ watch 触发重取 ⇒ 落新数据。其它类型的在途响应被顺带作废，由各自
  watch 重拉（多一两次请求换正确性；编辑字典是低频管理动作）。
- `utils/dict.ts` `ensureDictLoaded` 的丢弃分支（then/catch 两路）**补发一轮**
  `ensureDictLoaded(dictType)`：失效发生在途期间时条目仍是 null，而 watch 只在值
  **变化**时补发（null→null 无信号）——不补发则"挂载后缓存未落地 + 中途一次失效"
  的组件空到下次交互。补发走新代次 pendingKey 判据，幂等（已在途就不重发）、收敛。

**测试**（`dict.test.ts` 追加 2 例 + 迟到响应用例适配补发语义）：无条目在途 + removeDict
（false 仍 bump）⇒ 迟到旧数据不得写回、失效后重取不被旧 pending 挡路；已落地条目 +
连续两次失效 ⇒ 第二次失效作废第一次的在途、补发拿最新数据。60/60 绿。

## 7 前端 ARIA 三连（I-1/I-2/I-3）

| 组件 | 缺陷 | 落法 |
|---|---|---|
| `HeaderNotice` 触发器 | 无 `aria-expanded/aria-controls`（弹层开/关不同步给读屏） | 内容根挂 `id="notice-popover-panel"` + `role="region"`；触发器 `:aria-expanded="noticeVisible"` + `aria-controls` |
| `IconSelect` | 输入过滤联想形状无 combobox/listbox 语义、无方向键导航（低于 b202 HeaderSearch 口径） | 容器 `role="listbox"` + `aria-label`（zh/en 新键 `listboxLabel`）；项 `role="option"` + `aria-selected`；键盘光标（绝对索引）+ 方向键/Home/End（虚拟滚动：按行滚动 + 窗口内 querySelector 聚焦）+ roving tabindex（光标项可 tab）；过滤后光标重置（选中项优先） |
| `Navbar` 主题切换 | 无 `aria-pressed`（login.vue:45 已确立状态切换口径） | `:aria-pressed="settingsStore.isDark"` |

**测试**（`IconSelect/index.virtual.test.ts` 追加 5 例）：listbox 语义 + aria-selected
跟随选中；roving tabindex 初始光标=选中项；ArrowRight/Left/Down 步进 + 聚焦 + Enter
选择；过滤后光标重置（选中项优先/空结果不报错）。12/12 绿。

## 8 同类横向检索（四维度，逐项判定）

> 粒度按铁律（2026-11-20 收紧）：**每项落地即触发一次四维度检索**，下表为各维度
> 全量检索的合并判定。

### ① 同一判据的其它副本

| 判据 | 命中点 | 判定 |
|---|---|---|
| `grant_ends_match`（审批候选/写侧） | `resolve_node_assignee_pairs`(:926)、transfer(:1856)、delegate(:1976)、countersign(:2186) 均为 b270 已修；本轮补 `resolve_reassign_target`/`resolve_escalation_target` | 已全；`tenant.rs` 形状锁（`at_least 1`）新增调用不破 |
| 平台下放可见性（列表 vs 生效） | sys_config 四入口（b271 已修）、字典域（`tenant_scope_of` 单源，一致）；**OAuth Provider 本轮修**；其余搜索域无下放语义 | 已全 |
| 裸 `config_key` 查询（无租户条件） | 全仓 grep：仅 sys_config repo 方法族（带谓词）+ 本轮已单源化的 ip_location | 无残留 |
| 会话代次判活票 | dict(b253)、apiCache(b257)、**notice 本轮修** | 三处共享态全部有代次 |
| 显式失效三入口（清在途 + bump） | apiCache 三入口（b257）、dict `cleanDict`（b253）、**dict `removeDict` 本轮修** | 已全 |
| 导出/提交同步闸 | b259 12 处提交闸 + b261 useExport/useCrudTable + **本轮** ExcelImportDialog、recording、job/log、user、aiHistory | 五处新命中全修 |

### ② 同一入口（同一业务键在各层的口径）

- **审批人候选**：提交解析（b270）、手工转办/委派/加签（b270）、离岗自动转办/升级提醒
  （本轮）——四条"候选 → 写/通知"链现在共用同一租户判据；admin 回退在系统路径是设计内
  豁免、在手动路径被 `grant_ends_match` 拒绝（响亮 400），两侧口径有注释互证。
- **OAuth Provider**：登录页/授权 URL/管理列表/详情四入口现在同一可见面
  （本租 + 平台）；写侧（编辑/启停/删除）统一 `ensure_provider_writable`。
- **ip_location 配置**：读与写同走 `find_platform_by_key` 平台层谓词。
- **WebHook 日志终态**：deliver/retry 两条写入链 + 收敛任务共用 `status/status_code`
  同一终态语义（'0'+'0'/'0'+NULL+超时/'1'）。

### ③ 同一渲染分支

- **ARIA 弹层触发器**：Navbar 收藏/头像/语言/尺寸（el-dropdown 内建）、RightToolbar
  （已有 `aria-expanded`）、TagsView ContextMenu（b89/b232 已修）——除本轮三处外无同族；
  `a11yAriaExpanded.guard.test.ts` / `a11yClickTarget.guard.test.ts` 全绿。
- **导出按钮**：全仓 `download(` 调用面逐一核对——operlog（exportLoading）、flow
  （护栏②）、aiHistory/job-log/user（本轮补）、tool/build（本地代码生成流程，非 HTTP
  出站）——其余全部有闸。

### ④ 共享工具的全部调用方

- `active_user_model`（替代 `is_active_user`）：grep 确认旧名零残留，两处调用方全迁移。
- `ensure_provider_readable` / `ensure_provider_writable`：原 `ensure_provider_access`
  的 4 处调用点全部分流（详情→readable，写 3 处→writable），旧名零残留。
- `notice store.refreshTopNotices` / `clearAll`：调用方（HeaderNotice、notice-center、
  notice CRUD、user.ts）签名与语义不变，`sessionEpoch` 为纯内部状态。
- `dict removeDict`：调用方 dict/data.vue 3 处行为不变（返回值语义不变）。
  `ensureDictLoaded` 补发为内部行为，`retryFailedDicts`/`useDict` 调用方不受影响。
- `finish_log` / `converge_stale_in_flight`：前者调用方唯一（deliver_body），
  后者 service→scheduler 唯一链。
- `find_platform_by_key`：新增 2 个调用点（ip_location），既有调用方不受影响。
- **测试 harness**：`TestContext` 的 `builtin_crons_registered` 负向锁（"测试 harness
  不得注册内置 cron"）不受新任务影响（生产注册路径未变）。

## 9 兼容性与存量影响

- **API 形状**：`ProviderVo` 新增 `platformManaged` 字段（纯增量，向前兼容）；
  其余无 API 形状变更、无迁移、无配置项新增。
- **行为变化（均为修正）**：
  1. 跨租脏主管不再接收离岗改派/升级提醒（落到 admin 回退）；
  2. 租户管理列表多出平台 provider 行（只读、带来源标注）；
  3. webhook 卡死行最迟 T+1 日收敛为失败终态（此前永久"投递中"）；
  4. 租户/平台可见性：字典显式失效后其它类型的在途字典请求作废重拉
     （多 1-2 次请求换正确性）。
- **存量数据**：无需清理。卡死行由首轮 `webhookStaleConverge` 自动收敛；
  OAuth 平台行保持原状（可见性只在读取时生效）。

## 10 验证汇总（只测变化面，全量仍 b267 断面）

| 项 | 命令 | 结果 |
|---|---|---|
| 审批租户边界 | `cargo test -j2 --lib integration_tests::flow_approver_tenant` | **7 passed**（含 2 新例 + 变异实证还原后复绿） |
| 流程全链路 | `cargo test -j2 --lib integration_tests::flow` | **51 passed** |
| OAuth | `cargo test -j2 --lib integration_tests::sys_oauth` | **5 passed** |
| WebHook（含收敛） | `cargo test -j2 --lib integration_tests::webhook` | **3 passed** |
| ip_location | `cargo test -j2 --lib integration_tests::ip_location` | **5 passed** |
| SSO 时序（加固后复验） | `cargo test -j2 --lib integration_tests::sso::test_sso_v4_legacy_at_rewrite` | **1 passed** |
| 前端全量（覆盖全部本轮改动） | `node node_modules/vitest/vitest.mjs run --reporter=dot` | **321 文件 / 3003 passed / 0 failed**（手动 ×4 + 门禁 pwsh 通道 ×1） |
| 前端变化面（12 文件） | `npx vitest run`（dict/notice/IconSelect/apiCache/守卫尺/ExcelImportDialog） | **122 passed** |
| 格式/静态 | `cargo fmt --all -- --check` / `cargo clippy -j4 --workspace --all-targets -- -D warnings` | PASS |
| 前端类型 | `npx vue-tsc --noEmit` | PASS |
| 前端 lint | `npx eslint`（11 个本轮修改文件） | PASS（0 问题） |
| 门禁 | `python scripts/run-gates.py`（见 §11.3） | 见下 |
| 悬挂审计 | `python scripts/dangling_audit.py` | 无新增 |

## 11 门禁与提交

### 11.1 变化面门禁

后端/文档判据：`fmt` / `clippy` / `docgate` / `iflet` / `rusthyg` / `cfgstruct` / `pcdisc` /
`dangaudit` / `pgscan` / `tenant` / `linkaudit` / `docnum` / `heading` / `mdtable` /
`eolcheck` / `docdelta` / `dupdoc` / `ncite` / `placeholderbg`。

### 11.2 预先存在问题的连带修复（"预先存在的也要一并修"）

1. **SSO 时序边界测试 flaky**（`integration_tests/sso.rs` `test_sso_v4_legacy_at_rewrite`）：
   门禁 libtest 首跑唯一红——`blacklist TTL ≥ 86_400` 断言在"取 TTL 前墙钟恰跨秒"时
   86399 vs 86400 差 1 秒假红（与本轮改动无关的存量 flaky）。断言收进 `≥ 86_399`
   并注释原因（TTL 是 SET 时刻起的整秒计数，读取侧观测点天然允许 ±1s 观测误差；
   语义"覆盖 JWT 最长剩余寿命"由同一写入路径的单源保证）。单独复跑绿 + 复跑 libtest 门禁绿。
2. **tenant 门禁白名单补登记**：ip_location `insert` 显式 `tenant_id: Set(0)` 触发 R2
   （硬编码 0 嫌疑）。按处置指引登记 `ip_location_service.rs::hardcoded0` 并写明理由：
   mmdb 自动更新链路无操作者租户上下文，4 个配置键在治理层全部
   `Coverage::Locked/platform_only`（租户经 `ensure_tenant_can_write` 无法写同键行），
   生效层恒为平台默认层；`Set(0)` 是与读取谓词（`find_platform_by_key`）同层的显式语义。
   复跑 tenant 门禁绿。
3. **prettier 门禁**：本轮 4 个新改前端文件未过格式化，`prettier --write` 后复跑绿
   （其余 11 个修改文件 `--check` 全过）。
4. **vitest 门禁稳定性**：`run-gates.py` 的 vitest 判据补 `--maxWorkers=4`
   （默认并发 = CPU 数时 321 文件的 jsdom 环境构建资源竞争剧烈，实测收敛到 4 个
   worker 后 2m30s 稳定跑完全量 3003 例；形状锁所在台账 b261 记录的命令行同步）。

### 11.3 vitest 门禁执行通道诊断（本批新发现的环境问题，处置留痕）

变化面验证期间发现：**同一命令**（`{node} node_modules/vitest/vitest.mjs run
--reporter=dot --maxWorkers=4`）在不同执行通道下表现分裂——

| 通道 | 结果 | 复现次数 |
|---|---|---|
| bash 通道 · 手动直启 node | PASS（321 文件 / 3003 例） | 4 |
| bash 通道 · python 复刻脚本（逐行复刻门禁循环）→ vitest | PASS | 3 |
| bash 通道 · `python scripts/run-gates.py` → vitest | **FAIL**（318 文件 worker 报 "failed to find the runner"/"reading 'config'"，jsdom 环境构建正常、测试模块导入 49ms 即败） | 7（含去管道、`--pool=threads` 变体） |
| PowerShell 通道 · `python scripts/run-gates.py` → vitest | **PASS**（321 文件 / 3003 例） | 1 |

排查结论：子进程 env（207 变量逐字节 diff 相同）、cwd、node 路径、argv、spawn 参数
（`capture_output=True`）全部相同 ⇒ 失败与项目代码无关，定位于 **bash 执行通道 ×
run-gates.py 进程树派生方式**的组合（疑与本会话 bash 工具的进程包装/沙箱对
python→node→worker 三层树的句柄传递有关；同通道手动直启 node 或经普通 python
脚本中转均不受影响）。**门禁本体以 PowerShell 通道全绿作准**；后续会话若在 bash
通道复现同形状（worker 绑定丢失、非断言失败），换 PowerShell 通道跑批即可，不得
据此改动业务代码或放宽判据。

### 11.4 提交

- **终态**：stepby-axum `7aac77b` · stepby-vue `c3f0e4a` · 根仓 `06fd6b4`（台账+CHANGELOG+
  run-gates maxWorkers+tenant 白名单+悬挂基线+gitlink）→ `b469548`（落地核查连带修复：
  EOL 归一 + 孤儿重影处置）。
- **全量门禁电池（终验，pwsh 通道 10 分钟窗口 + bash 通道选择性补跑）**：
  - 前 28 把（含 libtest 219.8s、vitest 140.2s、docgate 55.4s、vuetsc、eslint、prettier、
    mdtable/heading/entryglue/dupdoc/mdsurfface/metricsdoc 全族）**EXIT=0**；
  - docdelta 按"提交前时态"补判（reset --soft 窗口）：本批 3 份 .md / 新增 404 行，
    **R1 缺失标题 0 处、R2 无出处抄本 0 处**；
  - 选择性补跑 38 把：tenant / docnum / dialect / pgscan / nclaim / pcdisc / rusthyg /
    iflet / cfgstruct / linkaudit / helmmatrix / nginx / cicheckout 等全绿；
    actgate/perfthrottle/backendlog/operlog/endpcov/clickfail 六把 UNRUN=环境缺位（设计内，
    需在线服务窗口）。
  - **补跑揪出两把红并当场修复**：
    1. `eolcheck`：run-gates.py / tenant-audit-allow.json 声明 eol=lf 但工作树被编辑工具
       写成 CRLF（blob 仍 LF ⇒ git status 不显）——按声明归一 2376 处字节；
    2. `dangaudit`：落地核查自身的 `reset --soft` 重做提交把原 `6bfdca8` 变孤儿重影——
       tree 与 `06fd6b4` 逐字符相同（diff 零输出 ⇒ 零独有内容），逐枚证据登记
       `dispositions` + `--update-baseline`，复审**无新增不可达**（合计 21 枚全在基线）。
    两把复跑绿（`PASS 2 / FAIL 0`）。
- **悬挂处置**：
  1. vue 提交时 lint-staged 钩子留 1 枚 WIP 备份 `ec45ca3`——树与正式提交 `c3f0e4a`
     逐字符相同（diff 零输出 ⇒ 无独有内容），按 b91 机制并入归档包装 `88da2d9`
     → `refs/archive/lint-staged-backups`，逐枚证据入基线后复审零新增；
  2. 根仓孤儿重影 `6bfdca8`（docdelta 判材窗口的 reset --soft 副产物，见上）同法登记。
- **stepby-axum**（`7aac77b`）：`service/sys_flow_service.rs`、`service/sys_oauth_service.rs`、
  `repository/sys_oauth_provider.rs`、`service/ip_location_service.rs`、
  `service/sys_web_hook_service.rs`、`repository/sys_web_hook_log.rs`、
  `scheduler/mod.rs`、`integration_tests/{flow_approver_tenant.rs,sys_oauth.rs,webhook_unify.rs,sso.rs}`。
- **stepby-vue**（`c3f0e4a`）：`components/ExcelImportDialog/index.vue`、`components/IconSelect/index.vue`、
  `layout/components/HeaderNotice/index.vue`、`layout/components/Navbar.vue`、
  `store/modules/{notice.ts,dict.ts}`、`utils/dict.ts`、
  `views/tool/recording/index.vue`、`views/monitor/job/log.vue`、
  `views/system/user/index.vue`、`views/monitor/aiHistory/index.vue`、
  `i18n/locales/{zh-CN,en-US}/common.ts`、
  `store/modules/notice.test.ts`、`utils/dict.test.ts`、`components/IconSelect/index.virtual.test.ts`。
