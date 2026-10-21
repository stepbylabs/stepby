# 批八十二（2026-10-21）：N-8 收敛、五个写端点欠账收口、两处后端契约/归属缺陷修复

> 本批起点是 b81 台账里唯一标着「明确未完成」的 **N-8**（`force: true` 点击未收敛），
> 终点是把 `endpoint-coverage` 的 `kind=todo` 从 18 条打到 0，并且在做的过程中抓出
> **三个真实缺陷**（其中两个是产品侧：跨用户会话泄漏、错误响应契约漂移；一个是测试侧：
> b81 收尾时自己引入的字面 `true` 断言）。
>
> 阅读顺序：§1 是 N-8 的收法与代价；§2–§3 是本批两个后端缺陷（含变异证伪的实测输出）；
> §4 是 M90；§5 是本批最有价值的一条**元发现**——"18 条欠账"里有 17 条根本不是欠账，
> 而是判据读自己的旧断面；§6–§7 是顺带修的扫描器/判据面缺口；§8 是悬挂提交核对；
> §9–§13 是**五个真实缺陷**里后三条（全量轮被写成"全量轮"、`:8080` 服务上一轮产物、
> 脱离启动器丢掉自己的采集面）加上收口时用真数据跑出来的两处接线缺陷；§14 是复验数字。

## 1. N-8：`force: true` 从 78 处降到 0，并配一把永久静态守卫

b81 §8 把 N-8 原样留给下一批，理由是"一次摘 74 处再跑六段全量，失败点会与真实回归混在一起"。
本批按那个理由执行：**先摘，再按动作分批改选择器，最后用六段全量做等式复核**。

实测轨迹（`stepby-vue/tests/e2e`）：

| 项 | b81 登记 | b82 实测 |
|---|---|---|
| `main.mjs` 含 `force: true` 的行 | 78 | **0** |
| `deep-e2e.mjs` 含 `force: true` 的行 | 6 | **0** |
| `tests/e2e/modules/*.mjs` | —（当时未纳管） | **0** |
| 静态守卫 | 无 | `src/utils/e2eClickPolicy.guard.test.ts`（3 例：全量必须 0 处、合成违规必须被抓、注释/`force: false`/`fs.rmSync` 不得误报） |

摘掉 `force` 不是删一个参数那么简单——`force` 跳过的正是 actionability 检查，
而这些点击里有一批**本来就点在遮挡物上**（拿的是假绿）。必须按控件类型换成能真点的定位：

- `getByRole('radio', { name: '设计' })` 命中的是 Element Plus 藏在
  `label.el-radio-button` 里的**隐藏 input**，去掉 `force` 后 Playwright 直接报
  `<span class="el-radio-button__inner">设计</span> intercepts pointer events`。
  ⇒ 改点 `label.el-radio-button:has(input[value="design"])`。
- 隐藏的 `input[type=radio][value=maxmind|p3terx]` 同理 ⇒ 点可见的 `label.el-radio`。
- `el-select` 的 `.el-input__inner` 是只读输入框 ⇒ 点 `.el-select__wrapper`。
- `deep-e2e.mjs` 的 `clickButton/realClick` 改成**三档且有回执**：普通点击 →
  收引导遮罩后重试普通点击 → DOM `evaluate` 兜底，返回值区分 `'click' | 'evaluate' | false`。
  "点了"必须是实测拿到的落点，不是 `click().catch(() => {})` 的静默成功。

代价与判据：六段全量逐段 EXIT=0，`✅ 1282 / ❌ 0 / 32 SKIP`（M9 一处 console 401 见 §7.2），
且 b81/b82 两轮逐条 verdict 差集只落在可解释的条目上（§9.3）。

## 2. 真实缺陷 A：`GET /monitor/my-session/list` 把他人会话展示给低权账号

**现象（读代码 + 变异证伪双向实测）**：自助入口把 `query.user_name` 改写成操作人用户名后，
复用管理员列表 `list()` 的 `contains` **模糊**匹配（`src/handler/monitor_online_handler.rs`）。
于是用户名是他人**前缀**的账号，在「我的登录设备」里能看到他人的会话行——含实时 `tokenId`
（= 会话 JWT 的 sha256）、内网 IP、浏览器、登录时刻。写侧 `DELETE my-session/{hash}` 有
`session.user_id == sub` 属主校验拦着，所以是**信息泄漏**而不是冒用。

**为什么这类缺陷必然散落**：展示层按名字过滤、写层按 id 过滤，同一个"是不是我的"判了两个字段。
AGENTS 铁律 1 说的是读侧与写侧必须共用同一谓词，这里是同一谓词的**两条展示路径**
（主路径 + SCAN 失败降级到 `sys_logininfor` 的路径）各判一套——只修主路径等于给降级分支留同一个洞。

**修法**：抽出 `SessionOwner { user_id, user_name }`，`list_sessions(state, tid, query, owner)`
成为两条路径共用的实现体：主路径按 `session.user_id` 精确匹配（`user_id <= 0` 一律不放行，
fail-closed——宁可本人看不到自己，也不能让前缀同名互相可见），降级路径按用户名**精确**等值。
`my_session_list` 不再把用户名塞进模糊过滤，`query.user_name = None`。

**回归锁**：`src/integration_tests/monitor.rs::test_my_session_list_is_owner_exact`。
三侧齐全：① 泄漏方向（`it_adm` 不得看到 `it_admx`）；② **正控**——先在管理员视图证明两条夹具
会话**同时在线**，否则"看不到"是靠空列表蒙绿（b79 ⑥ 那条教训的直接应用）；
③ 对照组 + 写侧（长名账号同样只看得到自己；借自助入口踢他人会话仍 403；本人注销自己 200 后该令牌 401）。

**变异证伪（真实跑出来的）**：把 handler 还原成旧写法（`query.user_name = Some(本人)` + `owner=None`）
后重跑，新用例当场红在泄漏断言，红字就是缺陷本体：

```text
thread 'integration_tests::monitor::test_my_session_list_is_owner_exact' panicked at src\integration_tests\monitor.rs:295:5:
自助列表混入他人会话（前缀同名泄漏）: ["it_admx"]
test result: FAILED. 0 passed; 1 failed; ... MUT_TEST_EXIT=101
```

还原修复后：`3 passed`（含既有的 `test_online_users_list_and_force_logout`，证明管理员视图
按名字模糊搜索这个**产品行为没被我改坏**——它是给人用的搜索框，不是归属判定）。

## 3. 真实缺陷 B：`POST /system/ipLocation/update` 的参数错误以 500 呈现

**取证**：b82 契约取证脚本对活体后端实测（旧二进制）：

```text
ipLocation bad source: 500 {"code":500,"msg":"系统内部错误，请联系管理员","trace_id":"..."}
```

而**兄弟端点** `PUT /system/ipLocation/config` 对同一个 `updateSource` 值给的是
400 + `error.ip_location.source_invalid`（`locales/zh-CN.yml` 里键就在）。
根因：handler 直接把 query 透传给 service，service 用 `anyhow` 抛出 `FromStr` 的 Err ⇒
`AppError` 按内部错误映射。utoipa 契约自己写着 `(status = 400, description = "参数错误或缺少凭据")`，
实现给 500 —— 契约文档与代码长期不一致。

违反 AGENTS C.8（错误响应契约统一：参数错误必须是 400 + `body.msg`），且把原因吞进服务端日志：
运维看到 500 会去翻日志，而不是改自己写错的 URL。第二条分支同病：`maxmind` 未配凭据
（`anyhow::bail!("MaxMind update source requires Account ID and License Key...")`）也是 500，
而它是"配置没填"这一类调用方可自行修复的前置条件。

**修法**（`src/handler/ip_location_handler.rs::update_now`）：把入参闸门提到**抢锁与任何文件 IO 之前**，
并用既有两个 i18n 键给 400——不新增键（`source_invalid` / `maxmind_credentials_required` 都在），
归一化口径与 `save_config` 一致（小写比较），避免"配置认得、更新不认"的分裂行为。

**回归锁**：`src/integration_tests/ip_location.rs::it_ipl_update_gate_rejects_before_side_effects`
（三侧：非法源 400 且文案已解析、不回显入参；对照组 `?source=MAXMIND` 也 400 但**原因必须不同**——
两条 400 的 msg 相等就说明闸门退化成一律拒绝；被拒两次之后 `GET /status` 的
`mmdbLoaded/mmdbSize/currentSource` 逐字段不变，且没有出现"更新任务正在进行中"，
证明拒绝发生在抢锁与换文件之前）。

**为什么下载链路不进判据**：真更新要外网下载 mmdb + 换文件 + 10 分钟锁，
属"门禁与环境耦合"（b79 ④ 铁律），e2e 侧只判闸门（M90 第三节）。

## 4. M90：五个写端点欠账闭环（`tests/e2e/modules/writeEndpointBreadth.mjs`）

模块总数 89 → **90**（`--plan` 现打，分片口径自动变成 `… / --range=76-90`——
这正是 b79 把分片边界收进注册表派生的收益：加一个模块不用改两份文档）。

覆盖的五个端点与各自的闭环形状：

| 端点 | 闭环形状 | 关键反证 |
|---|---|---|
| `POST /system/flow/demo/{docId}/resubmit` | 非超管申请人（`stepby`）提交 → 撤回 → 重提交，读回 `currentRound +1` | pending 态重提交 400 且**轮次未推进**；他人单据 403；不存在 404；收尾回到 `withdrawn` 终态 |
| `POST /system/backup/self-export` | common 角色 403（能力位关 + 授权兜底） | 平台管理员同路由拿 **404**「租户不存在」（对照组：证明上一条不是一律 403）；两次被拒后 `sys_backup` 列表 total 不变（重资源零副作用） |
| `POST /system/ipLocation/update` | 非法 `source` ⇒ 400（§3 修复的行为锁） | 文案不回显入参；`GET /status` 库事实逐字段不变；第二次同类非法仍不是"正在进行中"（没抢锁） |
| `PUT /system/tenant/menu` | 自包含夹具租户 → `options` 取未挂载候选 → 挂载 → 改 `visible/orderNum` → 读回实测写入值 | 未知 `l3Id` ⇒ 404（不得 UPDATE 0 行也算 200）；重复挂载 400；非法 `refMenuId` 400 |
| `DELETE /system/tenant/menu/{l3Id}` | 卸载 → list 读回消失 → `options` 里该候选重新 `selected:false`（闭环可重放） | 重复卸载 404 |

**b81 §10 N-19① 就此收口**：那条立案说"需要未挂载候选菜单的枚举面才能写成自包含闭环，
判据不得耦合库内历史"。本批的解法是**自己造一个租户**——新建租户的导航面天然全空，
`GET /system/tenant/menu/options?tenantId=N` 里 `selected:false` 就是合法候选，
于是挂载/改/卸载四步都不依赖运行库恰好留着什么（实测该枚举面给出 57 条候选）。

M90 单模块实测：`--feature=90` ⇒ **✅ 29 / ❌ 0 / EXIT=0**。
首跑是 24✅/5❌，五条红全部是**本批自己的错**，值得记下来：
1. `call()` 信封漏了 `rows` 字段 ⇒ `/system/user/list` 的集合读成空，把"我的工具没读"
   记成了"租户初始化管理员不存在"（TableDataInfo 的集合在 `rows`，不是 `data`）。
2. 详情路由 `GET /system/flow/demo/{docId}` **不存在**（只有 submit/resubmit/withdraw +
   `/mine` + `/list`），读回拿到 `undefined`。
3. `POST .../withdraw` 返回的是 `SysFlowTaskModel`（任务），不是单据——`data.status` 是那条
   任务自己的状态。按响应体判"单据进入终态"必然红。
   ⇒ 读侧口径改成发起人视图 `/system/flow/mine` 按 `docId` 找 doc，**判据看读回的事实**，
   响应体只用来判 HTTP/code。这三条都属于"先证明测的是谁"那一类，不是产品缺陷。

## 5. 元发现：18 条 `kind=todo` 里有 17 条不是欠账，是判据读自己的旧断面

`endpoint-coverage` 的 `kind=todo` 清单在 b81 记的是 18 条。本批按同一份数据集重跑
（`--operlog`，窗口由数据集自证 `2026-10-20 18:44:36 .. 19:36:34`），结果只剩 **5** 条：

```text
[endpcov] 触达源 oper_log+reqstats / 写路由 197 条 / 触达到的写端点类型 93 种 / 未触达 119 条
[endpcov] 未触达登记：119/119 条已签名（kind=todo 欠账 5 条；登记可退役 17 条）
```

**17 条"登记可退役"** = 这一轮真打过、却还挂在登记表里当欠账的条目。核对 `sys_oper_log`
（同窗口）逐条坐实：`PUT /monitor/job/changeStatus`、`PUT /system/menu/updateSort`、
`DELETE /monitor/online/{h}`、`DELETE /monitor/my-session/{h}`、`POST /system/msg/log/{markPending,retry,retryPending}`、
`POST /tool/gen/createTable`、`POST /tool/gen/synchDb/{t}`、`PUT /tool/gen`、`POST /system/uploadConfig/test`、
`POST /monitor/alert/export`、`POST /monitor/jobLog/export` 等都在 b81 那一轮被 M88/M89 真打过。

根因不在判据逻辑，在**断面**：`endpoint-coverage-baseline.json` 记的是
`window: 2026-10-20 04:59:30 .. 05:45:20`（b80 期），而它旁边的数据集是
`18:44:36 .. 19:36:34`（b81 r2 全量轮）——基线比数据集**旧了 8 小时**。
`assertComparableBaseline` 只钉"是不是同一口径"（源集合、有没有窗口字段），
没钉"是不是同一断面"，所以 `--gate` 拿着旧断面算出来的未触达集合去打新轮次的覆盖面，
一路绿灯地把已经覆盖的端点记成欠账。

方向与 b74 轮 25 的"静默少报"相反（这里是**记大欠账**），成因同源：
**判据读的是自己的旧断面，而不是事实**。危害也一样——台账据此写下"18 条待补"，
下一批照单去补，就会在已覆盖的端点上重复造判据，而真正的 5 条缺口混在里面看不出来。

**修法**（不是"再人工刷新一次数字"）：新增 `assertFreshBaseline`，`--gate` 且窗口由数据集自证时
要求基线窗口 **逐字符等于** 本轮数据集窗口，否则 `[FATAL] … EXIT=2`，并把 b81 的实测后果写进
错误文案（"拿旧断面当欠账清单会把已覆盖的端点记成 todo"）。补救路径只有一条：
先跑全量，再同批 `--update-baseline`。
显式 `--since/--until` 是历史对账的合法用法，那种情况下断面不同正是目的，本闸不介入
（这条边界也有自检正控钉住）。

**这两个数字（5 条欠账 / 17 条可退役）是"用 b81 那份旧数据集重跑"得到的诊断值，不是收口值**：
它们同时受 §11 的窗口精度缺陷影响（同一轮里 M90 打过的 3 个端点仍被算成未触达）。
收口以修好之后重跑的全量单轮为准——**`kind=todo` 0 条、退役 28 条**，见 §14.2。

自检从 40 条增至 **44 条双向**（新增 ㉒ 组 4 条：同窗口必须放行 / 差一秒必须拒 /
基线缺窗口必须拒 / 没给当前断面不得介入）。变异证伪：㉒ 第 2 条在旧实现（只判"有没有窗口"）下
必红；控制组断言"宽松实现不得抓不同断面"，防止用例写反。

## 6. 顺带修的两处判据面缺口

**6.1 `e2e_assertion_scan.py` 的扫描面不含 `modules/`**——恒真断言扫描器硬编码 5 个入口文件，
而 b81 起用例开始往 `tests/e2e/modules/*.mjs` 迁（M89 15 条、M90 29 条）。迁出去的模块
**整体不受扫描**，与 §5 同族（"只列入口 = 迁走的都不判"）。
改成入口 + `modules/*.mjs` 目录发现，目录缺失 ⇒ `[FATAL]` 退出（"没扫"与"扫了且干净"必须可区分），
文件数由脚本自己打印：`扫描面：7 个文件（入口 5 + modules 下 2 个模块）`。

上线当场抓回一处 b81 自己引入的字面真断言（deep-e2e 通知中心收尾）：

```text
[literal-true] stepby-vue/tests/e2e/deep-e2e.mjs:2702
  record(M, '通知中心: 全部已读后按快照复原本账号未读态', true, restored.detail)
合计 1 处：literal-true=1        ← 基线是 0，棘轮已被 b81 自己破掉
```

那条判据的"真"来自助手自报 `status==='ok'`，而助手只是把 `DELETE ... changes` 累加。
`DELETE` 的 `changes` 不能证明"快照里那些 id 现在确实没有已读行了"（ids 有重复、
类型不匹配使 WHERE 没命中预期行、或并发写回都可能）。
修法：`restoreUnreadNoticeIds` 增加**独立回查** `remaining`（对同一 id 集合再 SELECT 一次），
调用方判 `remaining === 0 && deleted <= snapshot.length`。修完扫描回到 `合计 0 处`。

同一条规则在 M90 首跑时也拦下了我自己写的一句：`baseCount >= 0 && afterCount === baseCount`——
两边都读到 `-1`（列表读失败）时该式成立，属"取不到数 = 通过"。改成 `null` 哨兵 + `!== null` 判定。
**这是"判据面扩到迁移目录"的直接收益，不是文档里的一句承诺。**

**6.2 `action-inventory` 的"无点击证据"未区分结构性点不动**（§7.3）。

## 7. 其余实测记录

**7.1 `deep-e2e` M9 的 console 401 白名单补两条自愈请求**（b82 六段复跑实测）：清 token 后
前端会重取 `getRouters` / `getInfo`，这两条 401 是**路由/用户信息的自愈动作**，不是缺陷信号。
M9 的"预期 401"清单原先只有业务面，跑出 `❌ 1`（唯一一条红），补齐后 M9 复跑 `✅ 11 / ❌ 0`。
登记在此的理由：这类白名单每加一次都要能说出"为什么这条 401 是设计内的"，
否则它会慢慢变成"任何 401 都不算错"的洗白通道——所以清单是**枚举**，不是正则前缀。

**7.2 `residue-cleanup` 的 `flow_demo_doc` 谓词从 `'e2e75%'` 放宽到 `'e2e%'`**：
同一失效形状第三次出现（b78 是 `'e2e75-%'` 对不上 `'e2e75b-doc-…'`；b79 是清理与产出两侧手抄；
本批是 M90 的 `'e2e90-flow-*'` 不在 `'e2e75%'` 覆盖面上）。按批次号写死前缀的谓词每加一批就得跟一次，
漏一次就是"每轮 +1 且无人报"。改后与 `flow_graph_doc` 同口径（该表用 `'e2e%'`，b74 起没再出过问题）。
M90 首跑实证新谓词生效：跑批收尾把 `doc_id=222/223` 两条物理清掉，回库 `title LIKE 'e2e90%'` 为 0 行。

**7.3 `action-inventory` 的 `clicked` 队列拆分**（详见 `RUN-RECIPE §3.73`）：
68 条无点击证据 = **结构性点不动**（首页态被禁用的分页按钮，DOM 事实
`disabled && closest('.el-pagination')`）+ **真队列**。

这一列的数字**在 §10 查明产物陈旧之后重测过一次**，两次都记在这里，因为它们不一样：

| 测法 | 动作 / 有点击证据 | 点不动 | 真队列 |
|---|---|---|---|
| 05:12 那轮（跑在 06:37 的**旧产物**上） | 406 / 338（83.3%） | 27 | 41 |
| 收口轮（`:8080` 服务 b81 前端提交后的**新产物**） | 406 / 338（83.3%，剔除点不动后 88.0%） | **22** | **46** |

`totalClicked` 一字未动（338），移动的是**分类**——批八十一那几个视图改动改了分页控件在首页态的
`disabled` 形状，于是 5 条从"点不动"落回"真队列"。两个含义要分开：①**分母没变**，所以覆盖率棘轮
`--gate` 两次都过（基线 406/406/338 与逐页明细完全一致），基线随后按新产物轮 `--update-baseline`
重签（同数，但 `note`/`generatedAt` 的出处必须是真的那一轮）；②**队列条数会随产物漂移**，
所以这一列**不作为硬棘轮**（跨行 locator 还会漏报），只作复核清单。
真队列里最值得注意的三类：`/system/dept 保存显示顺序`、`/system/menu 保存排序`
（写侧 API 已由 M90/M88 覆盖，UI 点击仍欠）；`/dashboard 下载为图片`、
`/system/file 上传文件`、`/tool/build 导出vue文件`（导出/上传族）；
`/user/profile/* 关 闭`（对话框关闭大量靠 Escape，±3 行启发式看不见）。
以前那个 68 把点不动的按钮也算成欠账，等于让队列永远结不清。

队列的三种**成因类**（分错类就会去补错的活），以及本批实际核过的一条：

- **① 启发式看不见，其实点过**。已核实例：`/dashboard 自定义布局`——
  `modules/actionBreadth.mjs` 里文案在 `const edit = page.locator('.dashboard-toolbar button:has-text("自定义布局")')`
  这一行，而真实交互在 5 行之后的 `entered = (await click(edit)) && …`，超出 ±3 窗口。
  同类风险面是"所有把 locator 与点击拆开的写法"，所以这一列只能当**复核清单**，不能当红判据
  （升级成棘轮就等于逼所有人把代码挤进三行——判据反过来污染实现）。
  其余 **45** 条（按新产物轮的队列数 46 减掉这条已核的）**本批未逐条定性**，不冒充"已测"。
- **② 外链/出站点**：`访问仓库`、`访问主页`、`源码仓库`、`API 文档`、`复制链接`。
  真点会开新标签页或需要剪贴板权限，正确的判据形状是"href/target/剪贴板写入"而不是"点得动"；
  本批明确不做（做了也是弱断言）。
- **③ 真 UI 缺口**：剩下的都在这类里，典型是 `保存显示顺序` / `保存排序`
  （**API 侧已由 M88/M90 覆盖，UI 那颗按钮仍欠**——这正是"触达 ≠ 交互"的两个维度）、
  `下载为图片`、`PDF`、`链完整性校验`、`导出合规报告`、`导出租户数据包`、
  `清空错误日志`（清理类只能做成"确认框取消 ⇒ 请求数 0"的形状，b79 ② 同判）、
  `添加规则`、`查看详情`、`打 印`×3、`关 闭`×9、`上传文件`（F141 走过 UI 上传链，
  但工具栏那颗按钮本身没被点名）。
  队列逐条在 `reports/action-inventory.md` 的"提及但无点击证据"一节里，**自证、不需要人复述**。

**7.4 b81 遗留 N 项在本批的归宿**：

| 项 | 状态 |
|---|---|
| N-8（`force: true` 未收敛） | **结案**（§1：主套件 78 行 + 深测 6 行全部为 0，另配 `e2eClickPolicy.guard.test.ts` 静态守卫防回归） |
| N-19①（租户导航三件套需要未挂载候选枚举面） | **结案**（§4：自建夹具租户 + `options` 的 `selected:false`，判据不读库内历史） |
| N-22（`kind=todo` 18 条欠账） | **结案**（§4 真补 5 条 + §5 定性 17 条不是欠账 + §13.1 把退役通道接通：按同一轮数据重跑，`--operlog` 实测 **`kind=todo` 0 条**、退役登记 28 条，见 §14.2） |
| N-10（分母逐页明细） | 基线已带 `perRoute` 明细（b79 立案要求的形状），本批新列 `backlog/stateLocked` 两栏 |
| N-2 / N-12（"跑过一次就把库变成全已读"的副作用、软断言抖动） | 部分收口：§6.1 把"已读复原"从自报 `true` 改成独立回查 `remaining === 0`，复原是否真的发生从此自证 |
| N-1 / N-9 / N-11 / N-14 / N-16 / N-17 / N-20 / N-21 | **本行原文有误，b83 按代码证据逐条订正**：八条在本批之前就已收口 **六条**，把它们记成"未开工"会让下一批去已落地的码上重复造判据（正是 §5/§10 立案的那一族——判据读自己的旧断面而不是事实）。逐条归宿见下表；b83 另把剩下的两条补完（N-11 的 stdio 守卫扫描、N-17 回码复核后确认**锁其实早已存在**，见下表该行的第二次订正） |

**b83 订正（逐条回码核对，不是回台账核对）**：

| 项 | 真实状态 | 代码证据（现存、可跳转） |
|---|---|---|
| N-1 服务端"只看未读"筛选 | **b80 已收口** | `stepby-axum/src/service/sys_notice_service.rs:93`（`?isRead=` 谓词：缺省不过滤 / `"1"` 仅已读 / `"0"` 仅未读 / 其余 400）+ 同文件 `:330` 的 b80 说明；M87 的"未读服务端筛选"7 条判据即在判它 |
| N-9 通知已读半连接索引 | **b81 已收口** | `stepby-axum/migration/src/migrations/m20261021_000001_notice_read_user_index.rs:32`（`idx_sys_notice_read_user_tenant_notice`），该文件头注释还记着改造前的 `EXPLAIN QUERY PLAN` |
| N-11 判据脚本 stdio 码页 | **b83 收口**（此前只修了已入库的那把） | 缺的不是纪律而是**载体**：b83 补 `scripts/py_console_discipline.py`（自检 11 条双向，含"两种合规写法都认""纯 ASCII 不要求""采集面为空必须 FATAL"三组反脆弱），并给当时还没有守卫的四把补上（`iflet_ok_scan` / `rust_hygiene_scan` / `b71_scan` / `_deps.require_yaml`）；另删两份无人引用的一次性补丁脚本 |
| N-14 时序前置由工具自证 | **b79 已收口**（本批 §10 就在同一张表里写过"收口"） | `stepby-vue/tests/e2e/test-data-audit.mjs` 的 `ACTIVE_WRITE_MINUTES` + `activeWriteVerdict()`（距最近写入 <2min ⇒ 报告照打、EXIT=2 拒收结论） |
| N-16 时间戳时区口径 | **b81 已收口** | `scripts/tz_column_audit.py` + `test-data-audit.mjs:262` 的 `NOW_EXPR = "datetime('now','+1 hour')"`（**不含** `localtime`，并有自检钉住这一点） |
| N-17 清理族必须成对删已读 | **b81 已收口**（b83 第一次订正误写成"锁没有"，回码复核后确认锁存在——**这句错话本身就是本判据要抓的那一类**，只是"落地在代码里而不在台账标题里"的这一型机械查不出来，只能回码核对） | `test-data-audit.mjs:314` 的 `findUnpairedNoticeCleanup`：凡 `DELETE FROM sys_notice` 必须有一条**排在它之前**、标题前缀集合 ⊇ 本条的 `DELETE FROM sys_notice_read`；`:464` 对真实 `RESIDUE_STEPS` 现场执行，`:920` 钉"现存清单必须零未配对"，另有 6 组合成双向 |
| N-20 覆盖判据自己取窗口 | **b79 已收口** | `e2e/run/runner.mjs` 落 `windowStart/windowEnd`，`endpoint-coverage.mjs --gate` 自取；`run-gates.py` 常驻 `endpcov`/`storm` |
| N-21 已声明轮询清单 | **b81 已收口** | `stepby-vue/tests/e2e/polling-declarations.json` + `request-storm.mjs:55` 的 `DECLARATIONS`（含"清单缺失必须响亮失败"的自检） |

## 8. 悬挂提交分析

`git fsck --no-reflogs --unreachable` 在三仓的实测（本批收口时点）：

| 仓 | 不可达提交 | 定性 |
|---|---|---|
| 根仓 `stepby` | 0 | — |
| `stepby-axum` | 0 | — |
| `stepby-vue` | 16（8 对） | 全部是 `WIP on main:` + `index on main:` 成对的 stash 快照，`git stash list` 为 **0** ⇒ 都是已落盘的 lint-staged/手工 stash 备份残留 |

判定"是否含独有工作"的方法（不猜，也不再用只看工作树的行差集）：

**先记下两次错的方法**，因为它们是同族坑的第三、四次现身——

1. 第一版脚本对每个文件做 `tr -d '[:space:]' | sort` 再 `comm`：`[:space:]` **连换行一起删**，
   于是整份文件塌成一行，每个文件的差集恒为 0 或 1——"98 个文件对里每个都只差 1 行"这种
   整齐得可疑的结果就是它的自曝。判据坏在归一化上时，输出照样是数字，看起来完全正常。
2. 第二版改用"去掉全部空白后的**整文件哈希**，与工作树 + 该文件历史 60 个版本逐个比"：太严。
   lint-staged 的 stash 存的是钩子执行**前**的中间态，与最终提交版本本就不可能逐字节同构
   （19 对被误判成"未被收录"）。

最终用的判据是**包含式**：把 `{工作树版本 + 该文件 main 上最近 60 个版本 + stash 自身}` 全部
去掉空白拼成一整串语料，再取 stash 的每一行（去空白）问"这一串在语料里出现过吗"。
这样 prettier 的换行重排不会造出假独有行（一行被拆成两行时，其去空白形式仍是语料子串），
而真正丢掉的语句一定不在语料里。实测：

```text
### e5cf0bf src/store/modules/notice.test.ts ⇒ 连历史 60 个版本都没有的行：0
…（19 个被上一版误判的对，逐条都是 0）…
==== 合计真正独有行：0 ====
```

结论：8 对不可达提交都是 lint-staged / `git stash` 的快照残留，**无独有工作，不需要合并**；
`git stash list` 为 0 与之互证。对象**不删**：`gc --prune=now` 会永久抹掉它们，
而"别的会话是否还要用它"不是我该替它决定的事。一次性核对脚本用完即删，不入库
（本批删掉 `_dangling_check.sh` / `_dangling_lines.sh`，临时 Node 脚本写在 `%TEMP%` 下，不进仓）。

## 9. 真实缺陷 C：全量轮崩在半路却被写成"全量轮"（`full: true` 不证明跑完了）

### 9.1 现场

第一轮全量（窗口 UTC `2026-10-21 02:57:26 .. 03:25:01`，日志 `_deep_b82_full.log`）跑到 M38 时
Chromium 整个进程没了：

```text
[03:24:58] ✅ PASS [M38] 审计大屏: 图表数量 - 12/12 个图表已实际绘制
[03:25:01] ❌ FAIL [M38] 缓存监控: 图表 - 既无绘制出的图表（节点=-1），也无未连接说明
[03:25:01] ❌ FAIL [M38] 页面加载: /monitor/logininfor - 异常: page.goto: Target page, context or browser has been closed
[03:25:01] ❌ [M39] 模块执行异常: 无法创建浏览器上下文
[03:25:01] ❌ [M40] 模块执行异常: browser.newContext: Target page, context or browser has been closed
   …（M40–M90 同一条，共 52 个模块）
```

而这一轮**照样**打印"模块: 90"、照样把 `deep-e2e-reqstats.json` 写成 `full: true`。
拿它去 `--update-baseline` 会把 M39–M90 覆盖的端点全记成"未触达"、把风暴基线缩到只剩前 38 个模块——
与 §5 那条"旧断面当欠账清单"同族，只是这次由崩溃触发。

### 9.2 四处缺陷，逐条落地

| # | 缺陷 | 修法 | 证据 |
|---|---|---|---|
| 1 | `full` 只区分"是否带分段旗标"，不证明**跑完** | `runner.mjs` 每模块记 `verdicts = results.length - before`，数据集新增 `modulesPlanned` / `modulesAttempted` / `modulesWithZeroVerdicts` / `totalVerdictRows`；`dataset-window.mjs::assertFullRun` 三道闸：缺字段拒、`attempted≠planned` 拒、有零判定模块拒 | 消费侧 `endpoint-coverage` ㉔（5 条）与 `request-storm` ⑮（5 条）各钉双向；真数据集（崩轮）实测被两条闸 `[FATAL]` + EXIT=2 拒绝 |
| 2 | 模块异常**不进退出码**：`results.push({passed:false})` 绕过 `record()`，退出码只看 `getFailCount()` | 汇总取 `failForExit = max(计数器, 判定行里 passed===false 的条数)`，两者不等时在汇总行写明"其中 N 条来自执行异常/失联" | 原代码里就写着"直接 push results 不会累加 failCount，导致 exit 码失真"，但只在登录失败那一支做了补偿；崩轮实测 ❌3 而异常行 102 |
| 3 | 浏览器失联后仍把剩下 52 个模块空跑一遍 | 失联 ⇒ 重启 Chromium（预算 2 次）并**重试同一模块**；预算用尽或重启失败 ⇒ 立刻终止并打 `🛑`；`os.freemem()` 一并写进凭证行 | 模块本就自取自弃（新上下文 + API token 走 node fetch），重启后重跑同一模块不带上半场状态；`hubs.length = hubMark` 丢弃失联那半截采集 |
| 4 | 模块抛错时上下文**不关**（只在成功路径 `ctx.close()`） | 上下文的关闭移到 `finally`，成功 / 模块异常 / 失联重试三条出口都关 | 崩溃现场没有更早的模块异常，所以不能断言它是本次崩溃的成因；但泄漏本身是既成事实，不留 |

另有两条同批补上的判据前提：**SKIP 棘轮在提前终止的一轮里不比对也不许收紧**
（b82 实测崩轮 SKIP 32 < 基线 34，原逻辑打的是"✅ 低于基线，请 `--update-skip-baseline` 收紧"——
那是**没跑**，不是变好；而 `skipRatchet()` 对"比基线小"给 `writeAllowed=true`，
退出码拦不住已经写出去的文件，所以这一支必须拦在写入之前，`return 2`）；
以及 `for (;;)` 的重试循环里，普通模块异常必须 `break`（否则同一个坏模块无限重跑）。

### 9.3 变异证伪（不是只测拒绝面）

```text
把 `empty.length > 0` 改成永不成立            ⇒ ㉔ 崩轮 / ⑮ 崩轮 同红
把 `attempted !== planned` 改成永不成立      ⇒ ㉔ 提前终止 / ⑮ 提前终止 同红
把 assertFullRun 的三道闸整段 `return` 掉    ⇒ 两侧 6 条同时红，正控两侧仍绿
```

正控始终在场（"合法全量轮必须放行"），所以"一律拒"蒙不过去。还原后
`SYNTH_OK 写端点触达判据 53 条双向` / `SYNTH_OK 出站请求风暴棘轮 15 组双向`。

### 9.4 第二轮被打断：不是浏览器崩，是**整棵进程树被外部回收**

第二轮全量（`_deep_b82_full2.log`，用后台任务方式启动）停在 M24 的第一行：

```text
[04:12:21] ────── 模块 23 结束：✅ 13 / ❌ 0 ──────
[04:12:21]
────── 模块 24 开始 ──────
[04:12:21] === 登录（用户: admin）===
        …（此后 10 分钟文件再没长一行）
```

取证四条，方向一致：

| 观测 | 结论 |
|---|---|
| stdout 与 stderr 同一份文件，里面**没有** JS 栈、**没有** `FATAL ERROR: Reached heap limit` | 不是套件内的异常，也不是 Node 堆 OOM |
| Windows 应用日志近 30 分钟内**没有** node.exe / chrome.exe 的 WER 事件 | 不是进程自己崩溃（崩溃会留 Event 1000） |
| 进程表里 node / chrome **一个都不在** | 进程树整体没了 |
| 外层 shell 记的是 `DEEP_FULL2_EXIT=127` | 既不是 0（正常退出）也不是崩溃码 ⇒ 被外力 `TerminateProcess` |

而且这段时间里后台任务通知**两次**提前报 `completed (exit code 0)`——那个 0 是命令末尾
`echo` 的退出码，不是套件的（项目记忆里 2026-10-20 就为同一形态记过一条，这次是它的升级版：
不止"结论不能取通知的 0"，而是**后台任务本身会在 40–60 分钟的尺度上被打断**）。

### 9.5 落地：`tests/e2e/run-detached.mjs`（长套件脱离进程树启动）

不能分段的套件（只有全量单轮能收紧基线）必须像后端服务那样启动：`detached` + `unref` +
stdio 指向日志文件，启动器自己立刻返回 ⇒ 外层是个短命令，不受回收动作影响，结论只从日志正文取。

```bash
STEPBY_TEST_USER=admin STEPBY_TEST_PASS=admin123 \
  node tests/e2e/run-detached.mjs --log=tests/e2e/_deep_full.log -- node tests/e2e/deep-e2e.mjs
node tests/e2e/run-detached.mjs --wait=tests/e2e/_deep_full.log.pid --timeout=540   # 只探进程在不在
```

三条判据写在这 30 行工具里，都是本批（及此前）实测踩过的形状：

1. **`--log` 指向的文件必须不存在**：`open(path,'a')` 会把上一轮正文留在原地，
   "读整份日志"于是读到两轮拼接，汇总行取到旧那轮——第一轮 mutation 时我就差点这么骗了自己；
2. **必须有 `--` 分隔符**：少了它 `slice(sep+1)`（`sep=-1`）会把启动器自己的 argv 当命令再启动一遍
   （实测递归起了一个 `node run-detached.mjs`）；
3. **`--wait` 的 0 只代表"进程没了"**：PID 文件缺失/为空/非数字一律 EXIT=2，
   超时仍在跑返回 1（可再等一轮），绝不把"无从判断"读成"跑完了"。

## 10. 真实缺陷 D：`:8080` 服务的是**上一轮的前端产物**，而没有任何判据发现它

收口时核对产物新鲜度，实测：`stepby-axum/frontend-dist/index.html` 构建于 **06:37**，
而 `src/views/monitor/job/index.vue`、`src/views/system/user/index.vue` 属于 **07:27** 的提交
`3592eaf`（批八十一前端域：动态头部、树刷新、aria）。也就是说批八十一那轮"改动后复跑"的
UI 判据，浏览器加载的仍是改动**之前**的包。

这不是新的机理，是 AGENTS《测试门禁全景》① 早就写过的同一件事——"先证明测的是谁"——
只不过那一版只落在后端（`start-backend.mjs` 比对 :8080 监听进程的镜像路径属于本仓当前构建），
**前端这一侧从来没有判据把"src 改了"与"产物重建了"连起来**。人肉核对一次就漂移一次。

落地：新增 `stepby-vue/tests/e2e/build-freshness.mjs`，两道 fail-closed 判据——

1. **新鲜度**：`src/**`（排除 `*.test.ts` 与 `src/types/api/generated/**`，两者都不进包）
   里有文件 mtime 晚于产物 `index.html` ⇒ `[FATAL] 产物陈旧…首推 <文件>（比产物新 N 分钟）` + EXIT=2，
   并把重建顺序指回 RUN-RECIPE §1/§2（`build:embedded` → 拷入 `frontend-dist/` → `build:prod`）；
2. **服务即产物**：从产物 `index.html` 解析入口 chunk，向被测 `baseUrl` 取同一资源的
   `content-length`，与磁盘字节数对账 ⇒ 不一致就是"服务的是另一份产物"（比哈希不下 5.8 MB）。

采集面自身也带下限闸：应用源码扫到 `<100` 个文件 ⇒ 拒绝判据（"扫不到文件"不得读成"没有改动"）。

预检本体接在四个入口的启动路径上（`deep-e2e.mjs`、`main.mjs`、`a11y-full.mjs`、
`action-inventory.mjs`），`--plan` / `--selftest` 这些不启浏览器的路径不受影响
（实测 `node tests/e2e/deep-e2e.mjs --plan` 零凭据 EXIT=0）。自检 8 组双向接进
`run-gates.py` 的 `freshsynth` 与 `ci.yml` 的 `doc-gates`。

变异证伪实测：把 `job/index.vue` 的 mtime 推到产物之后 ⇒ `[FATAL] 产物陈旧…首推
src\views\monitor\job\index.vue（比产物新 98.5 分钟）`、EXIT=2；还原 ⇒ EXIT=0。
第一轮mutation（+1h）曾"没红"，原因是 +1h 仍早于 06:37→11:49 的新产物——
**变异必须算准它相对判据阈值的位置，否则测的是自己的算术而不是闸**。
本批已按 §1/§2 顺序重建并拷贝产物，收口轮全部跑在新产物上（入口 `index-BCc1RRrt.js` / 5 799 325 字节，
服务端与磁盘字节一致）。

## 11. 登记通道的两处接线缺陷（`request-storm`，b82 实测）

风暴棘轮在 b79 立过一条设计："新出网面必须能显式登记（`--accept-new-key=`），否则正常加一个接口
就把棘轮锁死，唯一出路变成放宽阈值=换判据"。b82 第一次真正需要这条通道时（M89 多访问一次
`GET /tool/http-debugger`，1 次 → 2 次、密度 0.0149 → 0.021），发现**旗标接不上**：

1. **登记逻辑是死代码**：入口里 `--gate` 与 `--update-baseline` 共用一段比较，
   那段无条件 `exit(1)`，而 `filterAccepted(...)` 只写在它**后面**的分支里 ⇒
   `--update-baseline --accept-new-key=…` 永远走不到登记，实测 `EXIT=1` 且基线纹丝不动。
   自检 ⑬ 钉的是纯函数 `filterAccepted` 本身（五组变异各自转红），**钉不到调用点**——
   "旗标存在但没人读"这类缺陷，纯函数双向用例是看不见。
2. **落盘的留痕是假话**：修好第 1 条后继续读代码，发现 `writeBaseline({...})` 的调用点
   **没传** `acceptedNewKeys`，而上面打印的话术是"已写进基线的 acceptedNewKeys"。
   注释里那句"谁都能在这份文件里看到它不是自然长出来的"因此从未成立。

修法：抽 `stormVerdict(base, agg, declared, acceptKeys, { gateOnly })` 一个纯函数给两条入口共用，
`--gate` 单独使用时**不认**命令行签字（否则任何一次比对都能被一句旗标放行，棘轮形同虚设），
只有收紧入口吃签字并真的写进 `acceptedNewKeys`。自检追加 ⑯ 五组双向：
签名生效 / 没签字照报 / `gateOnly` 时签名无效 / 拼错键名无效 / 干净轮上多余旗标不产生效果
（最后一条防"签字变成通配放行"）。现在 `SYNTH_OK … 16 组双向`。

同轮还修掉第三处同类：**窗口精度**。`runner.mjs` 把 `windowStart/windowEnd` 用
`toISOString().slice(0,19)` 截到整秒，而 `sys_oper_log.oper_time` 落库带小数
（实测 `2026-10-21 05:12:01.454591800`），SQL 里 `oper_time <= ?` 是**字符串比较** ⇒
`'...05:12:01.4545' <= '...05:12:01'` 恒假 ⇒ **最后一秒内写入的行全被排除**。
受害者恰好是本轮最后一个模块：M90 的 `POST /system/ipLocation/update`、
`PUT /system/tenant/menu`、`DELETE /system/tenant/menu/{l3Id}` 全在 05:12:01.38–.50 落库，
于是**同一轮里 M90 打出 29✅**，`endpoint-coverage` 却把这 3 个端点判成"未触达 + kind=todo"。
这就是 §5 那条"旧断面当欠账清单"的第三个变种，触发原因从"窗口不同"换成"窗口精度不够"。

落地三件：① `utcNaive` 改 `slice(0,23)`（毫秒），注释写明为什么必须带小数；
② 消费方新增 `dataset-window.mjs::assertWindowPrecision`——窗口没有小数就 `[FATAL]` EXIT=2，
**不得**靠"放宽一秒"消化（那会把不属于本轮的行一起放进来）；③ 自检 ㉕ 三条双向
（整秒必须拒且理由指向字符串比较 / 带毫秒必须放行 / 缺字段仍归 `readWindow` 管，不抢报）。
现行基线数：`SYNTH_OK 写端点触达判据 56 条双向`。

## 12. 真实缺陷 E：脱离启动器丢掉了自己的采集面，于是六段主套件的退出码无法归因

§9.5 刚为"后台任务会被外力回收"做了 `run-detached.mjs`，本批收口时它自己成了下一个缺陷的主体——
而且是同一族里最坏的那种：**证据通道坏，而坏的方式不报错**。

### 12.1 现场

六段主套件用这条命令脱离启动（`sh -c` 里逐段打 `=== SEG <范围> EXIT=<码> ===` 凭证）：

```text
日志正文：六段全在，逐段 `总计: 189/222/340/223/139/150  通过: 同数  失败: 0`（合计 1263）
`_main_b82_all.log.exit`：1
六条 SEG 凭证：**一条都没有**
```

`test-report.json`（第六段落盘）实测 `total=150 passed=150 failed=0 pageErrors=0 hubUnclass=0`
⇒ `main.mjs:18824` 那行 `exit(failed === 0 && hubPageErrors.length === 0 ? 0 : 1)` 只能给 0。
所以 **1 不是套件的结论**，而是包装层的。

### 12.2 根因（最小复现，两条都在本机实测）

`supervise()` 原来把 `fs.openSync(logPath,'a')` 拿到的**文件句柄直接当子进程 stdio**。
MSYS 的 `sh` 写这种由非 cygwin 进程创建的句柄会**写失败但不报错**，而 `echo` 是内建命令，
写失败直接反映成它自己的退出码：

```text
spawn('sh',['-c','echo HELLO1; echo HELLO2'], {stdio:['ignore', fd, fd]})
  ⇒ 退出码 1、正文 ""（close 时机两种都试了：立即 close 与延后 close 同样失败）
spawn('sh',['-c','echo HELLO1; echo HELLO2'], {stdio:['ignore','pipe','pipe']})
  ⇒ 退出码 0、正文 "HELLO1\nHELLO2\n"
```

症状因此是分裂的：**node 孙进程（原生 Win32）的输出照常落盘，只有包装层自己打的行消失**——
所以 1263 条断言一条不少，六条 `SEG … EXIT=` 一条没有。这不是"难看"，是判据断供：
`❌ 0` 与 `EXIT=0` 在本仓是**两条独立证据**（AGENTS《测试门禁全景》deep-e2e 行就写着这条），
现在第二条变成了一个既不是 0 也不是"套件红"的数字，谁也归因不了。

### 12.3 修法与自检

改走 pipe，由监管进程把两块管道逐块 `fs.writeSync` 进同一份日志；取码等 `'close'` 而不是 `'exit'`
（`exit` 只保证进程没了，管道里最后几 KB 可能还没排空）；被信号终止时在日志正文追加
`[SUPERVISOR] 子进程被信号终止：<sig>`，别让"退出码 1"冒充判据。`--wait` 侧补一条：
`.exit` 内容不是数字 ⇒ 退出码 3，不得让 `Number('garbage')=NaN` 走到 `process.exit` 上被读成 0。

新增 `run-detached.mjs --selftest`（**12 条双向**，全部真起子进程真落盘——本文件没有纯函数可测，
要证的正是"采集面 + 退出码"这条物理链路）：① 纯 shell 载荷两条 echo 都要在（旧实现正文空）；
①b 该载荷退出码必须忠实为 0（旧实现给 1）；② shell+node 混合载荷两侧输出都要在；
③ 子进程 `exit(7)` 必须原样落 `.exit` 并由 `--wait` 透出；④ stderr 与 stdout 同池（脱离启动只有这一份文件）；
⑤ 正控——`--wait` 对已退出的轮次必须报 `EXITED`（防"一律拒"蒙绿）；⑥ 命令不存在 ⇒ 127（"没跑成"≠"跑了且 0"）；
⑦⑧⑨⑩ 四条输入侧 fail-closed（日志已存在 / 缺 `--` / PID 文件缺失 / PID 非数字）；⑪ `.exit` 非数字 ⇒ 3。
自检在 `sh` 不在场时**拒绝运行**（EXIT=2）而不是跳过 ①②：要证的正是 shell 包装层，缺判据源不得打 OK。

接线：`run-gates.py` 的 `rdsynth` 与 `ci.yml` 的 `doc-gates`。实测 `SYNTH_OK run-detached 12 条双向`，
`run-gates.py --only=synth` 十二把全 PASS（8s）。

### 12.4 变异证伪（含一次方法论自曝）

四组变异、每组都还原并 `diff -q` 确认逐字节一致：

```text
摘掉 stdout 落盘            ⇒ ①② 红
摘掉 stderr 落盘            ⇒ ④ 红
退出码恒 0                  ⇒ ③ 红
换回旧的 fd 直传形态         ⇒ ①①b②③④ 五条同时红（正文空 + `.exit` 没落盘 ⇒ --wait 给 3）
```

第四条红出来的形态与 12.1 的现场一致，这条自检因此不是虚锁。

**方法论自曝**：前三次变异我起初是 `cp run-detached.mjs _rd_mut.mjs` 改副本再跑——结果**全绿**，
差点据此写下"自检抓不住这个缺陷"。真因是 `start()` 里监管进程固定
`spawn(process.execPath, [path.join(HERE,'run-detached.mjs'), …])`：**副本的 `start()` 委托回原件**，
变异根本没被执行。变异必须改在**被真正执行的那份文件**上（本仓的判据脚本大多有这种
"自己 spawn 自己"的入口，同族坑要防）。判据是 `MUT_APPLIED` 那类"改动确实落盘"的断言——
第 4 组第一次也因 sed 分隔符写错而 `MUT_M4_APPLIED false`，报出来的三条红其实是 M1+M2 的叠加，
差点记成"fd 形态复现成功"。

### 12.5 顺带的后果：本轮必须重跑

`.exit` 这个通道现在可信，但代价是本批此前所有用它记过的轮次都要重新取证——
`_deep_b82_full3.log` 只有 `.pid` 没有 `.exit`（它跑在监管改造之前），退出码只能从正文反推；
而它的窗口 `2026-10-21 04:24:48 .. 05:12:01` 仍是**整秒**（§11 的 `slice(0,23)` 在那一轮之后才落地），
`assertWindowPrecision` 现在会直接拒收这份数据集。所以收口必须以**修好启动器之后重跑的全量单轮**为准：
`_deep_b82_full4`（§13）。六段主套件同批重跑，这一次 `SEG … EXIT=` 必须逐段落盘。

## 13. 收口轮又抓出两处"旗标存在但没人执行"（同一族的第三次与第四次）

§11.1 立过这一族：`--accept-new-key=` 的登记逻辑写在一条无条件 `exit(1)` 之后，是死代码。
收口时用真实数据跑这两条通道，又抓到两支——**通道只有被真的用一次才算存在**。

### 13.1 `--retire-stale` 永远被自己的前提拒在门外

拿刚写好的新鲜基线去退役 28 条"本轮已证明打过、登记表里还挂着理由"的登记，结果是：

```text
❌ 拒绝退役登记：需要 --operlog + 可比对且窗口取自数据集自证的基线
   （实际 withOperLog=true comparable=false windowFromDataset=true 基线=有）
   先跑全量，同批 --update-baseline，再退役
```

而基线**恰恰**是 30 秒前用同一轮数据集 `--update-baseline` 写进去的（`sources`、`window` 逐字符相同）。
根因：`comparable` 只在 `args.includes('--gate') || args.includes('--update-baseline')` 那支里被赋值，
`--retire-stale` 不在其中 ⇒ 永远是 `false` ⇒ 退役通道 100% 拒绝，报的还是一句**把人往错方向支使**的话
（让人再去跑一轮全量，而问题根本不在断面）。
修法是把旗标本身纳入那道条件；同时补第二道：退役也**必须过新鲜度闸**（原先只 `--gate` 过），
否则拿旧断面退役等于把"旧断面没打过"这个假象永久签名进登记表——比记大欠账更糟，欠账至少还看得见。

实测收口：`已退役 28 条登记；剩余 108 条`，登记表 `other-suite 84 / by-design 12 / needs-fixture 12`、
**`kind=todo` 0 条**（N-22 到此才真的结案——§7.4 那格先前写的是"5 条本批真补 + 17 条退役"，
用的正是这条当时并不存在的通道）。`--gate` 复跑：`基线 108 → 本轮 108，消掉 0 条，新增 0 条`。

### 13.2 `--update-skip-baseline-from=` 被 import 期的凭据闸挡住

脱离启动跑完全量之后收口：

```text
$ node tests/e2e/deep-e2e.mjs --update-skip-baseline-from=…
    at file:///…/tests/e2e/test-config.mjs:24:3      ← 崩在 import 期
    at async file:///…/tests/e2e/deep-e2e.mjs:38:5
```

这一支的注释明明写着"不启浏览器、不读产物，所以排在所有预检之前"，但它排在**模块顶层的
静态条件导入之后**——而 b79 为 `--plan` 做的免凭据改造只认 `--plan` 一个旗标。
结局是：b82 新加的"由日志收紧基线"这条唯一合法通道，在脱离启动那种没有 `STEPBY_TEST_*` 的 shell 里
**必然崩**，报的还是与本次操作毫无关系的凭据错误。没有合法通道的下场在 §9.2 就写过：
要么有人手写基线 JSON（绕过两道闸），要么为搬一个数字再烧 45 分钟（等于不执行）。

修法：免凭据的入口按**是否需要浏览器**划，不按旗标名枚举——`noBrowserEntry = planOnly || skipBaselineFromArg`。
凭据纪律本身一字未松，实测 `--feature=1` 在无凭据 shell 里仍然 `throw 必须设置环境变量 STEPBY_TEST_USER`、
EXIT=1；而 `--plan` 与 `--update-skip-baseline-from=` 两条 EXIT=0。
收紧结果：`✅ SKIP 棘轮基线已由日志收紧为 32（原 32）`，`note` 现在指向**带 EXIT=0 凭证**的那一轮
（`_deep_b82_full4.log`），不再指向只有 `.pid`、退出码无从考证的 `_deep_b82_full3.log`。

## 14. 复验与基线（本批实测，权威轮 = 修好启动器之后重跑的那一轮）

### 14.1 两套件

| 套件 | 轮次与产物 | 结果 | 退出码证据 |
|---|---|---|---|
| deep-e2e | `_deep_b82_full4.log`（全量**单轮**，跑在重建后的 `frontend-dist` 上） | **90 模块 / ✅1311 / ❌0 / SKIP 32**（业务跳过 32 / 工具自曝 0）/ 2910.4s | `EXIT=0` 由 §12 修好的 `run-detached` 落 `.exit`（本批第一次有可归因的全量退出码） |
| 主套件 | `_main_b82_all2.log`（六段 1-24/25-48/49-72/73-96/97-120/121-144） | **189+222+340+223+139+150 = 1263 / ❌0 / 8 SKIP** | **六条 `=== SEG … EXIT=0 ===` 全部落盘**（上一轮一条都没有，成因见 §12） |

三条独立对账全过：

- **轮内自洽**：1311 + 32 + 0 = 1343 = 逐条判定行数 = 数据集 `totalVerdictRows`；
- **执行完整性**：`modulesPlanned 90 = modulesAttempted 90`、`modulesWithZeroVerdicts []`、`full true`，
  窗口 `2026-10-21 06:24:27.486 .. 07:12:59.620` **带毫秒**（§11 的 `slice(0,23)` 落地后第一次生效）；
- **轮间闭环**：b81 的 1282 + M90 的 29 条 = **1311**；主套件 1263 与 b81 六段逐段同数（同代码 ⇒ 同数字）。

其余入口：`a11y-full` 56 路由 / 560 PASS / 0 FAIL / EXIT=0（逐路由求和 == 汇总行）；
`action-inventory` 406 动作 / 覆盖 100% / 点击证据 338（83.3%，剔除点不动 22 后 88.0%，见 §7.3 的订正表）；
`vitest run` **102 文件 / 1260 例**（= b81 的 101/1257 + `e2eClickPolicy.guard.test.ts` 3 例）；
`cargo test -j 4 --lib` **1586 passed / 0 failed / 1 ignored**（`--list` 1587；`integration_tests::` 子集 310；
= b81 的 1580 + 本批 2 条集成回归锁 + 4 条 `prod_scan` 自检）；`RUSTDOCFLAGS=-D warnings cargo doc` EXIT=0。

### 14.2 基线收紧（四条通道全部"先比后写"，且都在同一批数据上）

| 基线 | 变化 | 判据 |
|---|---|---|
| SKIP 棘轮 | 32 → **32**（`note` 改指 `…_full4.log`） | 由 `--update-skip-baseline-from` 收紧；此前 `note` 指向只有 `.pid`、没有退出码的 `_full3`（§13.2 修完通道才走得通） |
| 写端点触达 | 未触达 115 → **108**（新增 0）；登记表退役 **28** 条，剩余 108 条签名 `other-suite 84 / by-design 12 / needs-fixture 12`，**`kind=todo` 0** | `--operlog` 两源并集 + 数据集自证窗口（毫秒）；`assertFreshBaseline` 要求基线断面逐字符等于本轮 |
| 出网密度棘轮 | 229 → **230 键** / 总 6731 次 / 口径 `density-per-nav-endpoint` | 唯一退步 `GET /tool/http-debugger`（0.01 → 0.02 nav）由 `--accept-new-key=` **真实登记**并写进 `acceptedNewKeys`——这是 §11 那条登记通道的第一次实战，此前它是死代码 |
| 动作清单 | 覆盖 406/406（100%）不变，基线按新产物重签 | `--update-baseline` 先比后写；`stateLocked/backlog` 两栏只进报告不进棘轮（§7.3） |

### 14.3 日志与审计两条判据（本轮窗口）

| 判据 | 实测 | 处置 |
|---|---|---|
| 后端日志（`backend-log-audit --gate`） | 4762 条记录 / WARN 104 + ERROR 2 / 未登记 **0** / 非 tracing 行 0 / 允许表 19 → **20** | 新增一条 `链写入乱序…降级为 NULL`（F143 压测并发写导致 `oper_id` 提交序颠倒，行为由 `chain_out_of_order_write_degrades_to_null_and_verify_skips` 单测钉住；报成篡改才是错的） |
| 失败操作（`oper-log-audit --gate`） | 窗口内操作 547 / 失败 99 / 未登记 **0** / 允许表 75 → **87** | 12 条逐一定性：① 6 条 TOTP 锁定态（登记，并把"锁定该 429 而实现给 400"记成 N-24，不冒充"码是对的"）；② IM 渠道夹具 id 漂移 566→579 ⇒ URL 改 `\d+`、原因仍由 msg 逐字前缀钉住；③ `self-export` 中间件拒绝时 `error_msg` 存原文且无 json_result ⇒ 补同判据的第二种审计形状；④ `ipLocation/update` 的 `oper_url` 含 query ⇒ URL 允许 `(\?source=[^&]*)?` |

### 14.4 门禁汇总

`python scripts/run-gates.py` 全量：**PASS 41 / FAIL 0**（含新接的 `rdsynth` 与 `docnum`/`docnumsynth`；
`recover` 由"未定性 1"转 0——`build-freshness` 自检里那个假 chunk 文件名登记为**自检夹具**并写明理由）；
十二把 `*synth` 自检全绿；`md_table_guard` 60 个文件零违例；`doc_baseline_check --gate` 11 项一致；
`tenant-audit --full --gate`、`db_state_audit`、`test-data-audit`、`view_reachability` 全部 PASS。

## 15. 登记为 N 项（有证据、有形状，本批不做）

- **N-23 `prod_scan` 的"第一个 `#[cfg(test)]` 即截断"是朴素口径**：同一文件里靠后出现的属性会把它之后的
  **生产**声明一并挡掉。实测 `src/common/mod.rs`：刀口在第 26 行（`pub(crate) mod prod_scan`），
  其后的 `pub mod redact / response / risk_control / sort / ssrf / tenant / upload / upload_scan / webhook`
  等声明**不在任何默认口径锁的视野里**。改成"按括号配对删除 cfg(test) 项"会同时改变十余把锁的输入
  （b81 起它们的基线数字都是按现口径量的），属另立批次的影响面。本批做的是：修注释误伤（§16）、
  并把既有限制**钉成断言** `first_attribute_wins_limitation_is_pinned`——谁改了口径，这条先红，
  红字直接写明"必须同步复核所有默认口径的锁并更新本条"。
- **N-24 TOTP 锁定态返回 400 而非 429**：`totp_handler.rs:209-215`（verify）与 `:372`（enable）在
  `totp:verify_fail >= MAX_TOTP_VERIFY_FAIL(5)` 时用 `AppError::bad_request("error.totp.login_locked")`，
  而文案本身就是"请 10 分钟后再试"。按 C.8（错误响应契约）与 C.10（敏感操作独立限流）这属"稍后再试"，
  应 429 + `Retry-After`（`error.rate_limit.too_many_requests` 与 AI 闸门的 429 是同源先例）。
  b82 已把这条行为**如实登记**在 `oper-log-allowlist.json`（why 里写明"登记的是这条失败会发生，不是这个码是对的"）。
  不在本批改的原因：改状态码会动 `auth_service.rs:712`（登录链同款）与前端对 429 的处理，
  需要重跑 F123/F143/M42 三个入口——而本批刚在这两套件上 certify 了 1263/1311 全绿，不能一边改契约一边引用旧绿灯。
- **N-25 `--retire-stale` / 登记通道类缺陷的系统性排查**：§11.1 与 §13.1 是同一形状的第二次与第三次。
  共同点是**纯函数自检看不见调用点**。可做的形状是一条扫描：对每个 `--flag` 断言"它出现在 `args.includes` 判定里"
  且"该分支能到达它自己的前提变量赋值"。本批只做记录，不新增这种半可靠扫描（宁可有一条台账，不要一条会漏报的锁）。
- b81 遗留 N-1 / N-9 / N-11 / N-14 / N-16 / N-17 / N-20 / N-21 仍按 b79 §10 那条的形状挂着，本批预算
  花在 §5 的断面缺陷与 §12 的采集面缺陷上。
  > **b83 订正**：这一句与 §7.4 那一行是同一个错的第二次出现，**且与本文件 §10 自相矛盾**——
  > N-14 / N-20 在 b79 §10 的表里就写着"收口（本批第三轮，见 §7.24 / §7.22）"。
  > 逐条实测归宿见 §7.4 的订正表（六条早已落地、两条真欠着）。这正是本批立
  > `scripts/n_claim_check.py` 的原因：**"某项未开工"是一句需要代码证据的断言，
  > 而台账自己就能证伪它**——同一份台账里既写着"收口"又写着"未开工"，人工通读会漏，
  > 机械对账不会。

## 16. `prod_scan`：注释里的 `#[cfg(test)]` 曾经删掉一整份生产码（真实缺陷 F）

**现场**：本批为过 rustdoc 门禁（D 组：`RUSTDOCFLAGS=-D warnings`），把 `outbound_client.rs` 里
一个链不到私有 test 项的 intra-doc 链接改成反引号文句，文字里含 `#[cfg(test)]`。收口跑 `cargo test --lib`
时两把出站指标锁同时红：

```text
src/common/outbound_client.rs 里找不到函数 build_with（登记表条目已腐化）
reqwest::Client 构造点与登记表双向对账失败。
新增未登记：[]  登记但已不存在（构造点被删/改名，请同步删条目）：["…outbound_client.rs::build_with（登记 2 处 / 实测 0 处）"]
```

**根因**：`prod_scan::normalize()` 的截断是一句 `text.find("#[cfg(test)]")`——在**整份原文**上找第一个
字面量，然后才剔除注释行。于是模块文档里那一句成了刀口，第 29 行之后 170 余行生产码**从采集面消失**。
锁报的是"登记表条目腐化"，把人往"删条目"的方向支使；实际坏的是它自己的输入。

**影响面实测**（不是"只有这一个文件"）：全仓 **11 个文件**在注释里写着这个字面量。除本批新加的那处，
`src/common/mod.rs:25` 的注释也是刀口（它把 `pub mod outbound_client;` 之后的声明挡在生产视图外——
不过那些行本来也在第 26 行真属性之后，所以历史上没造成可见后果）。这一条按"预先存在的问题也要一并修"处理：
刀口只认**代码行**。

**修法**：新增 `cut_at_test_attr()`——逐行推进（`split_inclusive('\n')` 保证字节偏移精确，CRLF 不漂移），
跳过 `//` / `/*` / `*` 开头的行，只在真属性处切。四条自检：
① 注释里的字面量不得当刀（两侧都钉：既不能把生产码丢掉，也不能让测试码混进来）；
② 块注释与 `*` 续行同样不是刀；③ CRLF 偏移逐字节精确；④ 真实文件对账——`outbound_client.rs`
的生产视图必须含 `pub fn build_with(` 且 `Client::builder(` 恰好 2 处（少一处就是当年那个假"登记表腐化"）。

**变异证伪**（改在被真正执行的文件上，还原后 `diff -q` 逐字节一致）：

```text
换回 text.find 口径        ⇒ 自检 2 条 + 两把真锁 共 4 条同时红（红字复现事故原文）
刀永远不切（usize::MAX）   ⇒ 7 条红
偏移量少算 2 字节          ⇒ 5 条红（其中 3 条是切片越界 panic，fail-loud 而非静默）
```

**同轮顺带修掉自己的两条 lint**：clippy `collapsible_if`（改成 let-chain）；
eslint `no-unreachable`——`runner.mjs` 的 `for(;;) { try{…break} catch{…break} finally{关上下文} }`
里，try 与 catch 都以跳转结束时 ESLint 把 `finally` 的**函数体**判成不可达（最小复现两种形态对照过：
try 改成正常完成即不报）。改法是 try 尾部置旗标、跳转挪到 `try/finally` 之外做——不为一条 CFA 误判
把"任何出口都关上下文"摊到五个跳出点上，那正是这条 `finally` 存在的理由。
