# 批次一百五十二（b152）· 增量轮 · 2026-11-03

> **档位：增量轮。** 本批只跑「产生变化的判据 + 影响面 + 收口必跑的静态与数据面」；
> 全量轮排在 b160（每十轮一次）。不跑的部分在 §12.7 逐条写出**为什么不受本批影响**，
> 而不是"上次是绿的"。

## 0 本轮的立项问法

本轮全部缺陷（前端 5 族 + 后端 5 族）出自同一个问法：**这一步到底由谁判定，判定结果被谁消费？**
三个反复出现的形状：

1. **判定做了、结果被丢掉**（后端 B1/B2/B3、B5）：算出了租户归属/存在性，后续却用另一份数据继续干活。
2. **失败被折成"没有"**（后端 B2/B3、前端 F1）：`Err` 与空集合产出同一个结局，界面与日志同时说谎。
3. **占闸排在 `await` 之后**（前端 F2，六处）：两次点击都停在同一个 `await` 上，都还没占闸，于是各做一遍。

「修一处不是修一类」在本轮又成立三次：B5 的模板半边（b130 只修了渠道）、F2 的六个站点
（b140 立过这条纪律但只做了组合子覆盖的页面）、B4 的链式 `&& let Ok`（iflet 门禁的三类刀口
之一从来没被扫到）。

## 1 前端 F1：录制详情抽屉把「加载失败」显示成「没有内容」

- **取证**：`src/views/tool/recording/index.vue` 的详情抽屉只有 `v-if="detail"` 一支。
  取数失败时 `detail` 保持上一条录制的值（换查询身份没丢快照），或一片空白。
- **根因**：三种状态共用一个界面——「没读到」「真的没内容」「上一次的成功值」。
  这是 b109/b118/b133/b140 那条纪律（失败与没有必须可区分）在**抽屉**这一面上的断面。
- **修法**：新增 `detailError` 与 `resetDetailSnapshot()`（清数据 + 作废在飞票据），
  换录制的入口一律先 reset 再取数；`200 但载荷为空` 同样按「没读到」计（`detail.value === null`）；
  失败出口给两条文案——屏上还有旧数据 ⇒ 说「刷新失败，显示的是上次加载的数据」，
  从未成功 ⇒ 说「加载失败」（㊷①）；补 `createLatestGuard` 票据，先开 A 再开 B 时 A 的后发响应
  不得写进 B 的抽屉。新增文案键 `recording.detailLoadFailed`、`recording.diffRowNotAvailable`
  （zh/en 同批，`tool.ts`）。
- **判据**：`src/views/tool/recording/detailDrawerFailure.test.ts`（组件级，真实取数链桩）+
  e2e F158 的抽屉分支。

## 2 前端 F2：占闸必须排在任何 `await` 之前（六处真实站点）

b140 立过这条纪律，但当时的守卫只管**组合子覆盖的页面**；本轮由守卫扫出六处手写站点：

| 站点 | 缺陷形状 | 用户侧后果 |
|---|---|---|
| `views/flow/designer/index.vue` 发布 | 先 `await` 确认框才置 `saving` | 连点两次各发一次发布 |
| `views/flow/designer/index.vue` 删除 | 同上 | 连点各发一次删除 |
| `views/system/user/profile/totp.vue` 启用验证 | 先 `await validate()` 才置位 | 第二次带**同一个已上屏的动态码**请求，必然失败并**错误地起 429 闸**（用户被自己锁住） |
| `views/tool/gen/createTable.vue` 提交建表 | 闸排在表单校验与「无主键」确认框之后 | 两次点击各建一张表 |
| `views/tool/gen/editTable.vue` 提交 | 闸排在 `await nextTick()` 之后 | 两次点击各发一次 `updateGenTable`，后一次盖掉前一次 |
| `views/monitor/observability/index.vue` 两处清空 | 闸排在 `await modal.confirm` 之后 | 两个确认框、两条「清空」审计事实 |
| `views/tool/reportBoard/index.vue` 新建看板 | 闸排在 `await ElMessageBox.prompt` 之后 | 两个输入框、两块看板 |

- **修法共性**：`if (busy) return; busy = true` 一律上移到函数体第一件事，取消/失败路径必须复位；
  `totp.vue` 顺带把 `validate(callback)` 老写法换成 `validateForm`（AGENTS 前端归一规范 §4：
  零参 `validate()` 失败会抛拒绝并逸出处理器）。
- **判据**：`src/utils/busyGateOrder.guard.test.ts` 由「闸位取模板 `:loading`/`:disabled`/`v-loading`
  裸标识符 + 占闸点取 `IDENT.value = true` 且落在检测到的函数体内」派生采集面，
  违规 ⇔ 任一 enclosing 函数体在写入之前出现过 `await`。本轮把面扩到 `ref()` 直持的闸位
  （原先只认组合子），并把六处站点加进 must-hit 正控。

## 3 前端 F3：日志尾部页的轮询在卸载后复活

- **取证**：`views/monitor/logtail/index.vue` 用页内手写的递归 `setTimeout`。
  `onBeforeUnmount` 只 `clearTimeout` **当前那一发**；若此刻请求正在途中，它的 `await` 回来后
  仍会 `scheduleRefresh()` 再排一次 ⇒ 离开页面之后定时器复活，继续向已卸载的组件写状态。
  另两条同时存在的洞：隐藏标签页照样每 10 秒拉一次尾部日志；慢请求不重叠只靠「排期在 await 之后」，
  人工点刷新时会并发。
- **修法**：改走 `useVisiblePolling`（b113 立的单一实现：隐藏即停、可见立即补一次、在途不叠加、
  卸载即 stop 含在途那一路）；间隔字面量提成 `AUTO_REFRESH_INTERVAL_MS`。
- **判据**：`src/composables/visiblePolling.guard.test.ts` 的承诺面加这一处站点，
  并保留「周期取数不得再写裸 `setInterval`/递归 `setTimeout`」的白名单逐条带理由 + 仍命中。
- **共用件**：`src/utils/e2eSuiteScanKit.ts` 新增 `skipScanWs` / `blockEndAfter` /
  `scanFunctionRanges` / `namedFunctionRanges` 四个扫描原语——F2 的守卫与 F3 的守卫原先各写一份
  「函数体边界」，两份实现必漂（㉘）；现由一处实现，`src/utils/e2eSuiteScanKit.test.ts` 补双向用例
  （含「形参类型注解的花括号不得当函数体」这一支，AGENTS ㉞/68(j) 同一课的第五次复发）。

## 4 前端 F4：常量路由的缓存身份锁（收台账 b151 N-151-D）

- **立案**：`<keep-alive :include>` 比的是**组件的 `name`**。动态（菜单）路由有补名通道
  （`permission.ts` 在 `loadView` 调用点补），**常量路由不经过它** ⇒ 新增一枚 `Layout` 下的
  常量路由而忘写 `name`，这一页结构性永不缓存，症状与 b151 那个"从 Initial commit 起就没生效的
  缓存旋钮"同族：页面看起来一切正常。本轮实测**今天零缺陷**（9 枚叶子里 8 枚已声明，
  唯一没声明的 `redirect/index.vue` 是过渡壳页），缺的是**载体**。
- **判据**：`src/router/cacheIdentity.guard.test.ts` 三条方向各异：① 缺失即红（豁免逐条带理由、
  本轮没再命中就要撤销）；② 重名即红（组件名是缓存的键，两页同名会共享同一份缓存实例，
  关一个页签带走另一个的缓存）；③ 面自证（叶子数低于下限 ⇒ 抛错，"扫不到"与"干净"必须可区分）。
  区间终点用花括号配平取，不复用「声明后第一个花括号」。刀口只落在掩码后的代码上
  ——`src/router/index.ts` 的文件注释里就写着 `name:'router-name'` 这个形状。

## 5 后端 B1：操作者角色解析收进单一事实源 + 审批人 `Role` 策略按租户收窄

- **两处真缺陷**（同一个文件，一次改造一并修）：
  1. `sys_flow_service` 的 `operator_roles` 手写「`sys_user_role` 取 role_id → `sys_role` 批查」
     两跳，与仓储 `SysRoleRepository::find_by_user_id` 同形但**少了 `del_flag='0'` 与
     `status='0'` 两道过滤** ⇒ 软删角色（回收站里的历史角色）只要 `data_scope='1'` 就让单据管理视图
     对操作者放开**全部**可见范围；停用角色同理（P0-43 定的就是"角色禁用后权限不再生效"）。
     两者都往**更宽**的方向漂 ⇒ 权限面缺陷，不是显示差异。
  2. `Role` 策略按 `role_key` 取角色不带租户。`sys_role` 的唯一索引是
     `uk_sys_role_tenant_key (tenant_id, role_key)`——同名角色在**每个租户**都合法，
     于是会命中**另一个租户**的角色，把他租用户变成本单据的审批人（待办出现在别人租户的成员名下）。
- **修法**：`operator_roles` 委托仓储（单一事实源）；审批人作用域取**单据归属租户**（= 提交人租户，
  Phase 2 定案）作为解析上下文传入，平台图（`tenant_id=0`）被租户引用时解析的是**引用方租户**
  自己的同名角色；上下文缺失且节点含 `Role` 策略 ⇒ 显式 400，**不回退成"不限租户"**
  （AGENTS 铁律「范围读失败不得回退成不限制」）。
- **判据**：单元 2 条（委托反查 + 审批人解析按租户收窄）+ 集成 4 条
  （`integration_tests/flow_approver_tenant.rs`：租户未知 fail-closed / 停用与软删角色不是审批来源 /
  单据作用域排除停用删除角色 / 永不解析他租角色）。

## 6 后端 B2：租户停用踢线把「没证明是谁的」当成「不是这个租户的」

- **取证**：`revoke_tenant_sessions` 的回查原先 `let Ok(..)` 折成空映射，随后按 `tenant_id = 0`
  参与比较 ⇒ 一次数据库抖动让**每条**旧会话都算成平台租户，`NotMine` 与 `Unproven` 走同一条
  `continue`——返回值、日志、界面三处逐字节同形（AGENTS 69(a) 族）。
- **修法**：引入三档 `Kick::{Revoke, NotMine, Unproven}` 与结局类型
  `LegacyOwnerLookup::{Resolved, Failed, NotNeeded}`；`kick_decision` 做成**纯函数**
  （三档各有用例、各有盘上变异）。一条**承重**不变式：凭证自带 `tenant_id != 0` 时判定
  **完全不看回查**——否则一次抖动会把 v2.13+ 的新会话一起拖成 `Unproven`，那是把故障放大成
  「整轮吊销全都不做」。第三档做成一个**值**之后才能对它计数、留痕，判据才有东西可钉。
- **判据**：`sys_tenant_service::tests::kick_decision_keeps_unprovable_and_absent_apart`、
  `revocation_owner_lookup_uses_the_repository_single_source`（接线反查取函数体）+
  集成 3 条（`integration_tests/tenant_kick_owner_lookup.rs`：健康回查排除他租 /
  同一批旧会话在两路下判定一致 / 回查不可用时跳过旧会话但**保住自带归属**的会话）。
- **盘上变异**：六支（MA/MB/MC/MD/MD2/MF）各自只红自己那条，`MUT_RESULT OK`；
  MF 那支把「回查失败」做成"整轮不踢"，同时红两条（判定 + 集成）。

## 7 后端 B3：看板在线数租户回查的三条在线面同源锁

- **立案的两件事**：
  1. 手搓投影把一次数据库故障读成「这些旧会话都不在本租户」，在线数**静默变短**而日志一条没有
     （b152 前一轮已换成仓储批量方法 + 结局类型，本轮修的是**它留下的两句假注释**和**缺载体**）。
  2. 注释声称「与首页/列表同一条谓词天然成立」，实测**不成立**：首页/列表走
     `SysUserService::tenant_ids_by_user_ids`，看板**直连** `SysUserRepository::find_tenant_ids_by_user_ids`，
     而服务层那个方法体内还套了一层仓储调用——"同源"这件事由一条委托保证，但没有任何判据看它。
- **修法**：读侧统一（看板经仓储、首页/列表经服务层透传，二者最终落到同一个仓储方法）；
  回查失败一律 WARN + 按「不含这些旧会话」计（少算可归因，静默不可归因）。
  同时把两句假注释改成实话——判据落地的完整形态是"每次跑批自己证明一遍"，不是"注释声明天然成立"。
- **判据**：`common::session_owner::the_online_surfaces_share_one_owner_predicate`
  是**关系锁**而不是点名锁，三段方向各异：
  ① **唯一决策点**——`sys_user_service::tenant_ids_by_user_ids` 的委托体必须**恰好**点到仓储的
  一份（排软删的 `find_tenant_ids_by_user_ids` 或不过滤的 `tenant_ids_by_user_ids`），
  两份都在或都不在 ⇒ 决策点被拆开，锁红在**输入**上；
  ② **经 service 的两个站点**（首页 / 在线列表）必须出现 service 那一次调用、
  **不得**出现仓储那一次调用——绕开 service 直连就是第二个决策点；
  ③ **唯一直连仓储的站点**（看板）必须点与 ① **同一份**。
  于是"整体换谓词"合法（那是语义决定，三段一起跟着翻），"一处漂移"必红。
  两条 needle 的互斥性本身也有断言：`.find_tenant_ids_by_user_ids(` 之所以不包含
  `.tenant_ids_by_user_ids(`，是因为 `tenant_ids` 前面那位在排软删那份里是 `_`（来自 `find_`）
  而不是 `.`——这个前提不成立时判据恒真，所以先把它签成一条 `assert!`。
- **盘上变异**：五支（MG-A 看板改用不过滤那一份 / MG-B 摘掉看板留痕 / MG-C 摘掉首页留痕 /
  MG-D 改回手搓投影 / MG-E 把唯一决策点翻成不过滤软删）**各自只红自己那条**，`MUT_RESULT OK`。
  MG-D 是**按实登记的锚点盲区**：它同时红站点锁与同源锁，而 `owner_read_folding_and_unwired_sites_are_zero_in_production_code`
  保持绿（该锁的锚点是"结局类型的消费点"，手搓投影恰好不落在它的视野里）——
  这条局限由 `must_pass` 显式钉住，而不是留在注释里，免得下一批把这枚"预期不红"读成"锁坏了"。

## 8 后端 B4：`if let Ok` 门禁补链式 `&& let Ok(..) = … .await` 刀口

- **立案**：B3 那条手搓投影的原始形状是
  `if … && let Ok(rows) = SysUser::find()… .await { }` —— `if` 守卫与 `let Ok(..)` 用 `&&` 串起来，
  折叠发生在**同一条语句**里。Python 门禁 `scripts/iflet_ok_scan.py` 原有三类刀口
  （`if let Ok` 行首 / `let Ok(..) = .. else` / 单独成行的折叠），这一族**结构上打不中**：
  它既不满足"行首是 `if let Ok`"，也不满足"独立语句"。也就是说：**门禁在册，缺陷在门禁鼻子底下活着**。
- **修法**：新增链式腿——`&& let Ok(`/`|| let Ok(`/`} else if let Ok(` 三种行首变体，
  `.await` 的起算点取**链所在那一行**；同步 Result 的链式（`parse()/from_str()`）
  **不得**被上一行的 `await` 牵连（否则每次读文件都要误报一片）。折叠形状四类必抓、
  合法形状四类不报（留痕 `else`、显式 `Err` 分流、同步 Result、同步链式）。
- **判据与证据**：`IFLET_SYNTH_OK 17 条双向`；`--gate` 现值
  「面 416 个文件 / Err 静默折叠站点 = 0」。三支柱上变异（GA 摘链式腿 / GB 摘 `} else if let Ok(`
  变体 / GC 把 `.await` 起算点挪到上一条）各红自己那几条；
  另用**立案原形状**（改造前那份 `&& let Ok(rows) = SysUser::find()`）在还原文件上实测
  「站点 = 1」——这才是"补刀口"这件事的真实证伪，而不只是合成用例绿。

## 9 后端 B5：重试批次的前置解析（批查 + 收窄进纯函数）

- **两处真缺陷**，同一个形状的两侧：
  1. b130（N-129-B）修的是渠道：前置解析必须全部完成才允许认领与投递。
     但**模板那一次单键读仍坐在投递循环里**且带 `?` 上抛 ⇒ 批内第 k 行遇到一次数据库故障时，
     前 k-1 行已经 `dispatch` 出去（不可回滚），接口却整批报错**且不返回 `processed`**——
     用户不知道哪些真的发出去了。这是 b130 那个形状在另一半上原样活着。
  2. 渠道与模板都是**每行一次 SELECT**（N 行 = 2N 次往返），与 AGENTS「列表里的 N+1 有两种形态」
     （b127）同族；本轮实测投递链在批量重试场景下每行两次单键查询。
- **修法**：两条仓储各加 `find_by_codes`（单次 `is_in` 批查；空入参在入口短路——
  这一句本批**先写成"不生成 `IN ()`，SQLite/PG 对此行为不同"，后被盘上变异证伪**，
  负结论与更正见下面「一条没跑过的注释」）；
  `retry_loaded_logs` 的前置阶段改成「渠道一次批查 → 纯函数分组 → 模板一次批查」，
  投递循环里只剩「认领」与「回写」两个必须发生的写。
- **为什么把租户收窄抽成纯函数**（本轮的设计决定，比原方案更好的一处）：
  批量读不带租户条件（`channel_code`/`template_code` 是全局 UNIQUE，由 b150 的
  `code_columns_are_globally_unique_in_migrated_schema` 钉住"按 code 取行只能取到一行"），
  谓词因此从 SQL 侧搬进内存侧。**搬错了没有任何编译错误或既有用例报错**，
  只会把别租的渠道/模板当自己的投出去。原方案打算用形状计数钉它（`scope_allows(` 出现两次），
  但计数只证明"这一行字面还在"，不证明"收窄真的生效"——所以改成两条纯函数
  `split_retry_targets`（可投递/孤儿分组）与 `sms_cloud_template_code`（云端模板 code），
  由**行为断言**逐档驱动：本租命中 / 他租落孤儿 / 平台（`scope=None`）不过滤 / 空编码 / 缺行 /
  模板没配云端 code。形状锁随之退化成**只钉接线**。
  「只有 sms 才需要云端模板」这条规则也只写一次（`sms_template_lookup_key`），
  批查取哪些编码与逐行取 code 两处都经它——写两遍就有两种严格度（㉘）。
- **判据**（三条，方向互不顶班）：
  - `split_retry_targets_applies_the_tenant_scope_in_memory`：同一份渠道集合、只变行的 `tenant_id`，
    断言「(1,7),(3,8) 可投／(2,5,6,7) 落孤儿」+「两组之和 == 全部行」（不许丢行也不许一行两处）。
  - `sms_cloud_template_code_requires_matching_tenant_scope`：六个 `None` 方向 + 两个 `Some` 方向
    成对存在（只判 `None` 会奖励"永远返回 None 的假修复"，AGENTS ⑭）。
  - `retry_targets_are_resolved_in_batch_before_any_claim`：判定条件抽成 closure，聚合式与归因式
    共用同一份实现；四种缺陷形状各由**指定那一支**抓到（① 退回每行单键取行 → 「无单键取行」；
    ② 批查排在认领之后 → 「批查早于认领」；③ 体内另写一份 `scope_allows` → 否定面；
    ④ 纯函数定义了没接线 → 「三条纯函数各调用一次」）；掩码这一腿有独立正控。
    每枚夹具除"被点名的那一支"之外，**其余各腿都必须照常判绿**（三条 `assert!(other_legs_hold)`），
    否则"只红自己那条"是假的——夹具同时坏两处时，摘掉任何一支都还红，独立性就没了。
- **判据自己的形状假设被第一次真跑证伪**（本轮唯一一条红在判据身上的用例，记下来是因为它可推广）：
    定义侧探针写的是 `masked.matches("fn 名字(")`，而 `sms_template_lookup_key` 的签名带生命周期
    （`fn sms_template_lookup_key<'a>(`）——左括号前多了一段泛型参数，于是那份**真实存在**的定义
    被读成 0 处，用例红在 `assert_eq!(…, 1)` 上。这不是产品的错：按字面 `fn 名字(` 取定义
    结构上看不见带泛型的定义，"被搬走或改名"这一支在带泛型的函数上永远打不中
    （正向 needle 被自己的形状假设吃掉，与 ㉔/㊴ 同族，只是这次的形状是 Rust 泛型而不是注释/字符串）。
    修法两条同时改：定义侧改成「`fn 名字` 之后必须落在标识符边界」（同时挡 `fn 名字_extra` 撞名），
    调用侧改成 `Self::名字(`（三个 helper 都是固有方法，前缀天然把定义行排除在外，不必猜签名形状）；
    并给这两条探针各补可证伪用例（无泛型必取到 / 带泛型必取到 / 后缀撞名不得算 / 复制一份必须数得到）——
    **探针恒真时，逐函数对账那一圈等于没判**。
  - 仓储侧等价性：`batch_scope_narrowing_matches_find_by_code_scope` 在**真实迁移库**上
    两路逐档对账（三档 scope × 渠道/模板两张表 × 存在/软删/不存在三种行态），
    并配方向性反证（批查**确实**取回跨租的两行，"没拿到"与"被收窄掉了"必须可区分）。
- **顺带修掉的一处假承诺**：`sys_msg_channel::find_by_codes` 的文档原先指向
  `integration_tests::sys_msg::test_msg_retry_batch_lookup_matches_single_lookup_scope`
  ——那个用例**从来没存在过**（"给不存在的载体记账"比不记更坏，b110 的同一课）。
  两处仓储文档现改为指向真实存在的用例与真实存在的实现位置。
- **本批新写的后端码第一次编译时被自己的门禁拦下**（AGENTS「先自己跑一遍」的又一处兑现，
  不是产品回归，但必须按根改而不是 `#[allow]`）：`fmt` / `clippy -D warnings` / `docgate`
  首跑 1 绿 2 红，逐条是 3 × `doc_list_item_without_indentation`（文档列表项续行没缩进，
  在 `sys_msg_service` / `sys_flow_service` 两处）、2 × `collapsible_if`（`if let Ok(..)` 紧跟
  `if ..`）、2 × `cloned_ref_to_slice_refs`（`.find_by_codes(&[code.to_string()])` 应写
  `std::slice::from_ref(code)`），以及 1 × `rustdoc::private_intra_doc_links`
  （公有项 `resolve_node_assignees` 的文档链到**私有**项 `resolve_policy`——
  按 b70 那条纪律改成代码 Span，**不把私有项放开、也不删注释**）。
  两条 `to_string` 站点顺手并成一份私有 `unique_codes`：渠道与模板两次批查各写一份
  "去重保序"是同一件事的第二份实现（㉘ 两份必漂），且原先那份 `HashSet<String>` + `code.to_string()`
  在借用期内多拷了一次。改完 `fmt` / `clippy` / `docgate` 三把在同一批字节上复跑全绿。


## 10 前端 F5：确认框之后的出网动作原先**一把同步闸都没有**

- **取证尺先错过两次**（记下来是因为错法可推广）：第一把尺
  `_scratch/b152_confirm_gate_probe.py` 把「合规」定义成"函数体里出现过 `guarded(` 字面"，
  于是把流程设计器判成缺陷——它写的是解构改名
  `const { guarded: guardRowAction } = useRowActionGuard()`（本仓主流写法）。
  第二把尺 `_scratch/b152_confirm_gate_probe2.py` 改为「认 `useRowActionGuard` 解构出来的**任一**别名」，
  并同时要求"确认之后调用的那个绑定确实来自 `@/api/*`"（否则"确认后清本地数组"这类
  纯本地动作也会进面），现值 13 处面 / 修复前 8 处无闸。
  **第三把尺 `_scratch/b152_dialog_family_probe.py` 又发现面本身窄了**：只认
  `ElMessageBox.confirm` 时，`modal.confirm`（站内 `@/plugins/modal` 的封装）与
  `ElMessageBox.prompt`（改口令那类"确认后还要输入"的动作）**整族隐身**——按名字枚举的判据
  永远落后于写法一种。终版面由 `DIALOG` 这一份模板拼出的两条正则给出
  （不带 `g` 的做存在性、带 `g` 的只交给 `matchAll`，两份字面量必漂）。
  现值（全部由守卫 `--` 自打，见下）：**面 = 35 处；其中经守卫单一实现 31 处、
  函数体内已同步占位 3 处、两个都不占而靠调用者反查覆盖 1 处；违规 = 0 处**。
- **本轮改造的真实站点**（`git diff` 逐名给，不由推断）：**10 个视图新接入单一实现
  `useRowActionGuard`** —— `flow/designer`、`monitor/online`（两文件：主面板 + `MySessionPanel`）、
  `monitor/pat`（撤销 PAT）、`system/file`、`system/user`（GDPR 匿名化）、
  `profile/oauth`（解绑）、`profile/passkeys`（删通行密钥）、`profile/ssoGrants`（撤销 SSO 授权）、
  `tool/recording`（删录制 / 清空步骤 / 删单步三条共用一把闸，键取本次目标集合）。
  另两处各按自身形状修：`tool/reportBoard`（删看板）原先**没有闸位**，新增 `deletingBoard`
  与既有 `creating` 成对、占位排在 `confirm()` **之前**；`tool/gen/createTable` 的弹框在子组件里，
  由父层 `handleSubmit` 的同步占位经**调用者反查**兜住。
  原先的写法四处是 `.then(...).catch(() => {})` 链、两处是 `await confirm()` 之后再 `await api()`。
  用户侧症状同一条：**连点两次 ⇒ 弹两个确认框 ⇒ 各自确认就是做两遍**；
  第二次的服务端结局是一条 4xx，于是"在一件已经成功的事情后面看到一条错误"。
- **三处顺带的形状修正，各有理由**：
  ① 匿名化把**只读预检也放进闸**（原先预检在飞时连点，两个确认框都能弹出，而这件事不可逆）；
  预检失败/载荷为空一律上抛，让 `guarded` 按"未确认"处理 ⇒ 执行端点一次都不发（b140(f) 的同一句）。
  ② 删看板的取消走内层 `catch { return }`、外层 `finally` 复位——一次取消不得把闸永久留死。
  ③ 匿名化按钮只加 `:loading`，**不再并加 `:disabled`**：EP 的 `loading` 本身就拦点击，
  两个绑定就是两份判定，必然漂。
- **PAT 那一处是"修一个缺陷造出一个新缺陷"**：`useRowActionGuard` 的默认键是数字，
  而 `revokePat(patId: string)` 线上就是字符串——泛型不写 `<string>` 就把类型错留给调用点，
  `check-vuetsc` 的棘轮当场从 545 涨到 546（`pat/index.vue:206` TS2345）。
  **处置是改产品的泛型参数，不是抬高基线**；这一条是"本轮自己的改动被本轮自己的尺抓住"的实例。
- **新守卫**：`stepby-vue/src/utils/confirmActionGate.guard.test.ts`。面**由事实派生**
  （同一函数体内出现**弹框**，且**其后**出现 `@/api/*` 导入绑定的调用），
  合规 ⇔ 弹框之前有一次同步 ref 赋值 **或** 该函数经守卫别名调用。掩码走 `muteNonCode`
  （只在注释里提到确认框的文件不进面）。用例条数一律由 runner 给、面大小由守卫自打（本文不抄数）；
  除"合成缺陷必须被抓"之外还配了**同夹具的反向正控**（⑤⑦ 各把本地动作换成 API 调用 ⇒
  必须立刻报）——原写法只有"不得报"的那一半，采集面为空时同样绿（前言 ⑥）。
  **面按「处」计**：`scanFunctionRanges` 同时给出外层函数区间与其中的回调区间，
  所以面按**弹框的绝对下标**去重，且判定与面自证**共用 `dialogSiteHits` 这一份遍历**（两份实现必漂）。
  违规文案的行号取**弹框自己**那一行而不是函数体首行——一个函数里可以有两个弹框
  （合规的本地清理 + 后接出网的那个），报首行会把人指向错的那一句。
- **三条自曝都在这把尺自己身上**：
  ① `CLAIM_RE` 第一版带 `g`（`.test()` 会推进 `lastIndex`，同一把尺两次调用结果不同）；
  ② 违规文案原先把 `<script>` 的行偏移**加了两遍**
  （`lineNumberAt` 在"整份文件掩码"的坐标里本来就是全文件行号）；
  ③ 去重第一版写成 `if (!seen.add(key)) continue`——**`Set.add()` 返回集合本身而不是布尔**，
  这一句是永真的死闸，实际行为是"一枚弹框报两遍"。真树上没有嵌套重复的形状，
  光看真实树读数**一条也发现不了**；把它逼出来的是新加的合成正控 ⑫（嵌套 `forEach` 回调的
  弹框必须**只报一处**，且期望的行号由夹具自己派生、不手抄）。
  这一支现在由 F5-E 那把盘上变异（删掉整段去重）钉住：摘掉后恰红 ⑫ 与面自证两条。
- **调用者反查不是豁免表**：`callerCovered` 取该函数**每一个**调用点所在的全部函数区间，
  要求区间内在调用之前有一次同步占位或守卫调用。方向一律取"证不了就算违规"：
  调用点在模板里（不在任何函数区间内）、一个调用点都找不到、或有一个调用点没占闸 ⇒ 照常报红。
  反证 ⑩/⑪ 把"摘掉外层那句占位必须重新报红"与"另有一个没占闸的入口必须照常报"签进用例。
- **已知局限按实登记**（写在守卫文件头）：面只覆盖「同一个函数体内，弹框之后出现 API 绑定的
  调用」这一形状；跨函数那一层由调用者反查兜住，但它认的是**写占位**（`X.value = true`）与守卫
  调用——调用者只用 `if (x.value) return` 这种"读而不写"的早退仍会被报成违规（写占位才是可证的
  承诺面）。对象/类里的**方法简写**不进函数区间（`e2eSuiteScanKit` 的既有局限），那里的在途约束由
  `busyGateOrder.guard.test.ts` 与 `useRowActionGuard` 的接线反查兜住。
  一次性取证尺（`_scratch/b152_dialog_family_probe.py`）自打 **34** 处、本把尺自打 **35** 处：
  两把尺的**函数区间取法与掩码器都不同**（取证尺只认 `function NAME` / `const NAME = (` 两形、
  自带一份粗略 mask）。本批**没有**把这 1 处的差逐文件对账到名——它不影响结论
  （承重的是本把尺与它的五支盘上变异），但也**不得**写成"两把尺一致"。


## 11 判据落地清单（本轮新增/改动）

| 载体 | 位置 | 状态 |
|---|---|---|
| 抽屉失败态单测 | `stepby-vue/src/views/tool/recording/detailDrawerFailure.test.ts` | 新增 |
| 常量路由缓存身份锁 | `stepby-vue/src/router/cacheIdentity.guard.test.ts` | 新增 |
| 确认框出网同步闸守卫 | `stepby-vue/src/utils/confirmActionGate.guard.test.ts` | 新增 |
| 占闸顺序守卫（扩面 + must-hit） | `stepby-vue/src/utils/busyGateOrder.guard.test.ts` | 改动 |
| 轮询接线守卫（承诺面 +1） | `stepby-vue/src/composables/visiblePolling.guard.test.ts` | 改动 |
| 扫描原语共用件与其单测 | `stepby-vue/src/utils/e2eSuiteScanKit.ts` / `.test.ts` | 改动 |
| 审批人租户作用域集成 | `stepby-axum/src/integration_tests/flow_approver_tenant.rs` | 新增 |
| 踢线归属回查集成 | `stepby-axum/src/integration_tests/tenant_kick_owner_lookup.rs` | 新增 |
| 归属同源关系锁 | `stepby-axum/src/common/session_owner.rs` | 改动 |
| 批查 + 收窄判据 | `stepby-axum/src/service/sys_msg_service.rs` / `src/repository/sys_msg_channel.rs` | 改动 |
| 链式 `&& let Ok` 刀口 | `scripts/iflet_ok_scan.py` | 改动 |

## 11.1 盘上变异复验记录（本轮，全部落在**被真正执行的那份文件**上）

> 两把 harness 都在实现字节改动**之后**重跑过一遍（B5 那批在 `unique_codes` 重构之后、
> F5 那批在去重修复 + `pat` 泛型修正之后），所以这里记的是**最终字节**上的结论，不是早先那一版。
> 每支都先验基线绿、再验「恰红自己那条 + 指定的其余各腿照常绿」、还原后逐字节对账。

| 支 | 改回缺陷的位置 | 必须红 | 必须照常绿 | 结果 |
|---|---|---|---|---|
| MB-A | `retry_loaded_logs` 批查退回逐行单键取行 | `retry_targets_are_resolved_in_batch_before_any_claim` | 其余三条 B5 判据 | OK（rc=101，红集 == 期望集） |
| MB-B | `split_retry_targets` 不套租户谓词 | `split_retry_targets_applies_the_tenant_scope_in_memory` | 同上 | OK |
| MB-C | `sms_cloud_template_code` 不比对模板行租户 | `sms_cloud_template_code_requires_matching_tenant_scope` | 同上 | OK |
| MB-D / MB-E / MB-F | 仓储等价性对账的三个相反方向（收窄失效 / 批查不取回跨租行 / 单键路径改动） | `batch_scope_narrowing_matches_find_by_code_scope` | 三条服务侧判据 | OK ×3 |
| F5-A | 弹框族退回只认 `ElMessageBox.confirm` | ⑨（族写法）+ 面自证 | 真实生产码 0 处 | OK |
| F5-B | 摘掉调用者反查（`callerCovered` 恒真） | ⑩（分层不得报）+ 真实树 0 处 | ⑨、⑪ | OK |
| F5-C | 摘掉掩码（注释里的弹框也进面） | ②⑤⑦⑨⑩⑪⑫（误报会把"不得报"那一半全部顶红） | 面自证 | OK |
| F5-D | 合规判据只认守卫、不认体内同步占位 | 真实生产码 0 处 | ②⑨⑩⑪ | OK |
| F5-E | **删掉整段按绝对下标的去重**（回到"一枚弹框报两遍"） | ⑫ | 真实生产码 0 处、面自证 | OK |

- 五个 F5 结局、六个 B5 结局均 `MUT_PROBLEMS=0`、harness 退出码 0（`/tmp/b152_b5_mut2.log`、
  `/tmp/b152_f5_mut2.log`）。
- **F5-E 这一支是本轮唯一"由新增正控逼出来的自曝"**：真实树上没有嵌套区间重复的形状，
  所以摘掉去重之后「真实生产码 0 处」照常绿、面自证照常绿——只有 ⑫ 那条合成用例（嵌套
  `forEach` 回调的弹框必须只报一处）会红。没有这一支，⑫ 就没有载体；没有 ⑫，
  `if (!seen.add(key)) continue` 这枚死闸会一路带着"面重复计数"活着。

## 12 增量轮权威读数（最终字节）

### 12.1 谁在被测：字节同一性（逐条可从盘上复核，不是推断）

- 后端：`stepby-axum/src/**` 最后一处改动是 15:50:10 的 `sys_flow_service.rs`，exe 落盘 16:02:08，
  `:8080` 那个进程在日志里的启动接缝是 `2026-11-03T08:02:10.126866Z`（本地 16:02:10）
  ⇒ 运行中的服务与本轮编出来的字节同一枚。
- 前端：`frontend-dist/index.html` 15:58:54，入口 chunk `index-BHiWPQ8A.js` / 163,263 字节；
  `node tests/e2e/build-freshness.mjs` 打 `✅ 产物新鲜且服务即产物`（rc=0）。
- **四路浏览器套件段首预检同读这一枚**（㉕ 的取证形态，逐条从各自日志的预检行取）：
  main / deep / actgate / a11y 四条日志里都写着同一枚入口 chunk 与同一串字节数。
- 白名单修复那次整跑**之后**改过三样：`scripts/tenant-audit-allow.json`、`scripts/run-gates.py`、
  两份 tenant 报告。白名单的读取面经 `grep -rln` 实测**只有** `scripts/tenant-audit.mjs`
  与 `scripts/recovery_gap.py`（另有三处 Rust 文档注释只是提到文件名，不读它）
  ⇒ 受影响的只有 `tenant` 与 `recover` 两把，已各自复跑（§12.5、§12.2）。
  那两份报告后来**按 b84 N-32 还原成 HEAD 内容**（见 §12.5 末），所以收口整跑时它们不再产生
  零信息量 diff。

### 12.2 门禁电池（本批净 +1 ⇒ 101 把，条数由 `--count` 现打）

- 白名单修复**之前**那次整跑：**PASS 97 / FAIL 1 / UNRUN 2（共 100，1037s）**。
  唯一 FAIL 是 `tenant`（4 条新增候选，见 §12.5）；两把 UNRUN 是 `backendlog` / `operlog`
  未给窗口（§12.6），不是缺陷。
- 修复与新增 `tenantsynth` 之后，受影响面复跑：**PASS 7 / FAIL 0 / UNRUN 0**
  （`gatesynth`、`recoversynth` + `recover`、`eolsynth` + `eolcheck`、`tenantsynth` + `tenant`）。
- **收口整跑（最终字节，代码与文档此刻都已冻结）：101 把 = PASS 99 / FAIL 0 / UNRUN 2，656s**
  （`%TEMP%/b152_gates_final.log` + 外层 `%TEMP%/b152_gates_outer2.log`；整体退出码 **1** 是
  UNRUN 的既定折算，不是 FAIL——㊸ 那条"标签与计数同源"在这一把上就是它的形状）。
  上一句"不重跑整电池"因此**作废并被这条替代**：b150 那次违例（改文档与跑门禁并发）之后，
  本轮把文档全部写完、冻结，再整跑一次，才是可以被提交的读数。
  同轮内被重跑并**逐字复现**的现行值：`libtest` 2168 / 0 / 1（与 §12.3 那两把同数，
  三次独立读数）、`vitest` 257 文件、`vuetsc` 545 条 / 114 文件 / **探针 2 条已知错误全部命中**
  ⇒ 类型面活着、棘轮持平、b151 收的 246 条没有回涨、`actgate` 见下方第三条、
  `tenant` **559 文件 / 候选 8 / R6=1、R8=7 / 差集 0** 且打印"结论未变，报告保持原样"。
- **这两把 UNRUN 在本轮没有"补跑成 PASS"这条路**：`backendlog` / `operlog` 不带窗口是设计
  （路径与窗口是"这一批的事实"），而本批**带显式窗口补跑过一把仍是 EXIT=2**（§12.6：增量轮的
  判定窗口与最近一次 deep 全量自证窗口 `2026-11-02 12:23 → 13:11Z` 不相交，㊱）。
  所以 AGENTS 与 TESTING 记的是 **99 / 0 / 2**，不写"等价 101 / 0 / 0"——b150 那句"等价"成立的
  前提是补跑真拿到了 PASS，本轮前提不成立就不能抄那个结局（㉗：拿更松的结论冒充同一口径）。
- 证据通道自曝（前言 77(g) 第①条）：电池的逐把正文写在 `%TEMP%` 下同一个固定文件里，随后的
  `--only` 子集跑批把它**覆盖**了，本批只从覆盖前抢救出 libtest / vitest 的汇总三行。
  「本轮 +18 逐名闭合」因此是**重跑一遍** `cargo test` 才证得到的，代价一次 209s。

### 12.3 后端族

- `cargo test -j 4 --lib`：**2168 passed / 0 failed / 1 ignored**，209.55s
  （`b152_libtest_final.log`）；与电池内那一把（2168 / 0 / 1，307.1s 含编译）**两轮同数**
  ⇒ 条数不是单源自说自话。
- 相对上一断面（b150 的 2150）：**新增 19 / 消失 1，逐名闭合**，由常驻工具
  `python scripts/libtest_diff.py` 直接比两份日志给（四个前提写进代码：只取第一段、
  面下限 500、汇总与名字集合同数、消失区分改名与删除）：
  `common::session_owner` +4、`integration_tests::flow_approver_tenant` +4（新文件）、
  `integration_tests::tenant_kick_owner_lookup` +3（新文件）、`service::sys_msg_service` +3、
  `service::sys_flow_service` +2、`service::sys_tenant_service` +2、`repository::sys_msg_channel` +1。
  那唯一一枚"消失"经逐行回查是**改名不是删除**：结局类型接管的真实站点由 4 处增至 6 处
  （本批 B2 / B3 各加一处），用例名同步从 four 改成 six ⇒ 正是 ㉗ 说的"总数相同而成员换了"，
  只有名字集合能区分。
- `-p governance` **24** / `-p migration` **12**（同一串跑，rc=0；这两把不在电池里，
  按"写了没接线=没写"必须有本地载体）。
- `fmt` / `clippy -j 4 --all-targets -D warnings` / `docgate`（163.7s）在电池内 EXIT=0。

### 12.4 前端族与浏览器族

- `vitest` 全量 **257 文件 / 2449 例**（电池内 61.6s，由 runner 自打的汇总行给）。相对 b151 的
  254 / 2415 = **+3 文件 / +34 例**；三枚新文件单跑实测 **25 例**（`cacheIdentity.guard` +
  `confirmActionGate.guard` + `detailDrawerFailure`），余 **9 例**加在本批改动的
  `busyGateOrder.guard.test.ts`、`visiblePolling.guard.test.ts`、`e2eSuiteScanKit.test.ts` 之内。
  **逐文件 delta 本轮未单独测**（测它要把 HEAD 版换回工作树，代价是 mtime 与产物新鲜度腿被污染，
  ㉖），归因依据是一条封闭事实：`git status` 里除这三枚新文件与这三枚改动文件之外没有任何
  `.test.ts` 变化（㉘ + ⑯(c)）。
- `check-vuetsc`：**545 条 / 114 个文件**（与基线同数，**0 增量**），活性探针 **2/2** 命中
  ⇒ 这一栏没被"重新致盲所以计数暴跌"奖励（76(b) 的那一族）。
- `eslint` 全量与改动文件 `prettier --check` 在电池内 EXIT=0。
- `main.mjs` 受影响子集（30 功能 + F0）：**560 判定 / 560 通过 / ❌0 / 4 SKIP**（工具自打汇总行；
  数据集自证 `full=false / planned=attempted=53`）。4 条 SKIP 逐条对因：功能 80（列表里没有带
  手机号的行 ⇒ 掩码无从判）、功能 106 与功能 129 的第③条（能力位 `auth.webauthn` 关 ⇒ 页签按
  `v-if` 不渲染）、功能 129 的第①条（原头像不可取，跳过以免无法恢复）⇒ 均属 b103 / b127 起的
  既有数据·前置族，不是本批新形状；分段轮不触发 SKIP 棘轮口径。
- `deep-e2e` 定点 16 模块：**494 ✅ / ❌0 / 676.0s**；数据集自证
  `full=false / 计划=入场=16 / totalVerdictRows=497` ⇒ 轮内自洽 `497 = 494 + 3 + 0`（⑧），
  3 条 SKIP 属同一族既有前置。
- `a11y` 受影响 **12 条路由，每路由 10 检查 = 120 / 0 FAIL**（逐腿汇总行同源）。
  ⚠ 第一轮那 12 条腿全 `RC=1`、每腿只有 1 条记录——红的是启动方式（`--route` 值被 MSYS
  路径转换改写，前言 77(d)），不是产品；带 `MSYS_NO_PATHCONV=1` 复跑即上表读数。
- `action-inventory`：**58 页 / 413 动作 / 覆盖 412（99.8%）/ 点击证据 349（84.5%）/
  backlog 44→42 / stateLocked 22→22 / 行内动作面 100%（分母固定 Σt=59）/ 58:58 页落定**
  （最慢 `/tool/swagger` 4816ms；通道=请求静默 58、时间兜底 0；数据事件 1093 次、下溢 0 次）。
  逐页 6 处差异：4 处老页只有「点击证据 +1」（file、notice、role、user 四页），2 处是新增页
  （`/tool/recording` 动作 7 / 覆盖 6 / 点击 6；`/tool/reportBoard` 动作 2 / 覆盖 2 / 点击 1）。
  - **换面（采集清单 56 → 58）的合法性由没动的那一栏作证**（㊴③）：承诺面 `rowPerRoute`
    Σt=59 **一字未动**、老页动作数与覆盖数逐页不变 ⇒ 新尺没有少扫承诺面。
  - **覆盖率 99.8% 不改写基线**（㉗）：未覆盖的那一个是 `/tool/recording` 的「导入脚本」
    （要文件选择夹具；F158 走的是 `POST /tool/recording/import` 加列表来源列回显，
    按钮本身没有 UI 点击判据，N-152-D）。它落在 1pp 容差内所以门禁绿；
    跑 `--update-baseline` 会把一次数据态签成更松的承诺 ⇒ **刻意没跑**，
    `/tool/reportBoard` 的「刷新数据」同理登记为待补而不放宽。
  - **收口整跑电池内那一把同数**（413 动作 / 覆盖 412（99.8%）/ 点击证据 349（84.5%）/
    backlog 44→42 / stateLocked 22→22 / 行内 59/59 / 58:58 页落定，逐页仍是同样 6 处差异、
    同样全是「点击证据 +1」或「新增页」）。两把之间唯一动过的是"哪一页最慢"这一条量级观测
    （`/tool/swagger` 4816ms → `/monitor/server` 3605ms）与数据事件次数（1093 → 1098），
    **四条判据量逐字相同** ⇒ 这是同一份字节上的两次独立读数互证，不是同一把尺读了两遍；
    「最慢页」属落定耗时观测、不是承诺面，因此它变了不代表判据变了（㉗ 的镜像：
    会随数据态漂的量不进棘轮）。
  - 站点清单的来源：`tests/e2e/route-list.mjs` 的 `ROUTES` 由 56 增到 **58**（新增
    `/tool/reportBoard` 与 `/tool/recording`），`a11y` 与 `action-inventory` **共用**这一份实现，
    所以下一轮全站 a11y 的预期是 **580**（58 × 10）；本轮的 560 仍是 b150 全量断面。

### 12.5 数据面与租户门禁

- `tenant-audit --full --gate`：**本轮全量扫 559 文件 / 候选 8 条（R6=1、R8=7）/ 基线差集 0**
  ⇒ 与基线结论一致；`--selftest` **37 条双向 SYNTH_OK**（本批起有常驻载体 `tenantsynth`）。
  采集面 559 与 b150 断面相同：本批新增的两枚文件都在 `src/integration_tests/`，该模块在
  `src/lib.rs:77` 由 `#[cfg(test)] mod integration_tests;` 声明、整体剔出采集面（b84 那条派生
  排除口径，方向是"宁可多算生产码"，但集成测试树本来就不是候选来源）。
- **门禁先是红在产品身上的**：整跑那一次它报 4 条新增候选——R1 的两个批查方法（渠道 / 模板各一）、
  R2 的投递后半段、R9 的用户到角色两跳调用点。逐条读实现定性为「有意为之 / 谓词搬进纯函数」
  之后才落登记（`queries` 2 条 + `writes` 1 条 + `callSites` 3 条，各配一段自足理由，
  见前言 77(f)）：全局唯一列由**真实迁移产出的库**上的
  `code_columns_are_globally_unique_in_migrated_schema` 钉住；收窄逻辑搬进
  `split_retry_targets` 与 `sms_cloud_template_code` 两个纯函数后由「行为断言 + 与单键路径等价
  对账 + 方向反证」三条腿覆盖；R9 那条的残留（跨租脏关联）按实登记为 **N-152-C**，
  不是把这条候选登记掉就算完。
- 其余数据面逐把实跑（本轮独立复跑，正文读数是工具自己打的，不是"电池里绿过"）：
  `endpcov` **写路由 202 / 触达 113 种 / 未触达 105 条，105/105 已签名（kind=todo 欠账 0）**，
  窗口对账逐字符相等（基线与本轮同为 b150 全量轮自证窗口）；
  `storm` **无出网密度退步（基线 230 键到本轮 721 键 / 总 107078 次）**，
  另有 1 项相对翻倍但整轮增量 < 25 次（`GET /system/notice/N` 多 5 次）按 ⑱ 只留痕不判退步；
  `clickfail` **形状 5 类 / 失败 8 条 / 未被救回 1 条（已登记）/ 未登记 0 类 / 全部被救回 4 类**，
  两路断面均取自 b150 全量轮（跨度 1.5h，在 8h 那道断面闸内）；
  `consolexempt` **表 11 条 / 命中条目 11 / 条目命中合计 12 次 / 主通道 12 / 兜底 0**；
  `testdata` **全部判据为 0**，时序提示「库内最近 oper_log 写入 = 08:29:07Z，距今 59 分钟」⇒
  时序前置成立；`dbstate` / `tzaudit` / `pgscan` / `sensit` / `seedsynth` 各 EXIT=0。
  ⚠ 这几把读的是 **b150 全量轮的断面**（增量轮不刷新数据集）——本批没有新形状，
  但结论的证据属于上一轮那一次跑批，不能当"本轮浏览器面"的凭证（⑲）。
- **两份 tenant 报告按 b84 N-32 还原成 HEAD 内容**：整跑之后它们只剩一行差异，
  而那一行是 `generatedAt` / `生成时间`。测量而不是推断——JSON 两侧各剥掉 `generatedAt`
  后逐字段序列化相等，MD 剥掉生成时间后逐字符相等（全文件差异行数 **1**，内容就是那行时间戳）
  ⇒ 结论没变，"跑过一次"不是留痕。还原后再跑一次 `--full --gate`，工具自己打出
  **「结论未变，报告保持原样」**，`git status docs/` 只剩基线 JSON 与本台账 ⇒ 这条不落盘
  的路径在**还原后的字节**上复现了一次（不是只在事故里成立）。
  留在盘上的 `generatedAt` 语义因此是"上次**结论**变化发生在何时"（b150），
  而不是"上次谁跑过门禁"。
- `seed_diff` 本体**不跑**，理由按文件集合给：本批 `git status` 实测 `initialize/`、
  `migration/`、`governance/` 三处零改动，种子与兜底 DDL 的产出一字未变 ⇒ 这一把没有结论可取
  （它要第二实例、要占端口、要等初始化写完，塞进增量轮只会把自己变成超时源）。

### 12.6 两把日志判据：诚实 UNRUN（EXIT=2），窗口内读数照实留痕

- 输入 `stepby-axum/logs/app.log.2026-11-03`（本批唯一后端进程），窗口
  `2026-11-03T08:02:15Z → 08:40:00Z`（起点取 §12.1 那条启动接缝之后 5 秒，终点晚于最后一轮
  浏览器收尾 08:38:04Z、早于读数时刻 09:14Z ⇒ ㉑ 与 ㊱ 同时满足）。
- `backendlog`：窗口内 **795 条**（INFO 782 / WARN 12 / ERROR 1；全文件 2439，
  **窗口外 1644 条不参与判定**）/ 扫描 **13** / 已登记 **13** / **未登记 0** /
  **非 tracing 行 0** / 允许表未命中 7（口径闸跳过清单，不作撤销依据）/
  条件型豁免未触发但生产者仍在 10 / **整机停顿 0** ⇒ **UNRUN**。
- `operlog`：窗口内 **287 条操作 / 失败 47 / 已登记 47 / 未登记 0** / 未命中 46（同上）/
  条件型未触发 1 ⇒ **UNRUN**；允许表未改动（本批新增的负路径走隔离临时库，不写运行库，
  所以没有新的失败写面）。
- UNRUN 的成因与需要的动作（㊱ + b134 的分段轮文案分支，两把都点名"分段轮"）：
  判定窗口与最近一次 deep **全量**轮自证窗口（2026-11-02 12:23 → 13:11Z）**不相交**。
  需要的动作是"跑一轮全量 deep-e2e（分段轮不算）"，那正是 b160；
  **不是**把窗口抄宽去盖上一轮（⑩：那等于拿两个时间断面的库做差集）。
- `backendlogsynth` / `operlogsynth` 两把自检各 EXIT=0。

### 12.7 全量轮没跑的那部分，逐条说"为什么不受本批影响"

| 未跑项 | 理由（按文件集合或依赖关系给，不按"上次是绿的"） |
|---|---|
| main 全量 160 功能 | 本批前端改动落在 26 个文件（20 个视图与组件 + 3 枚新测试 + `e2eSuiteScanKit`），其消费面逐个映射到已跑的 30 功能；未跑功能引用的组件与 store 零改动 |
| deep 全量 98 模块 | 同上，16 个模块按"改了哪个页面、哪条链"选取（含系统页两模块、通知、逐页动作盲区、失败不卸载整页） |
| a11y 全站 58 路由 | 可访问名零新增，改动页面恰是已跑的 12 条路由；App 级组件那一条腿在 b151 已按全站跑过，本批未再动它 |
| `seed_diff` 本体 | 种子、迁移、`governance` 三处零改动（§12.5） |
| `helmmatrix`、`nginx`、`helmvalues` | `deploy/**` 零改动，电池内 EXIT=0 |
| `tsexport` | 未改 DTO 字段集合（只改函数体与注释），电池内 EXIT=0；它对产出做同名正文比对，字段真变了会自己红 |
| 需要两份全量轮日志的对账类本体 | 跑批时机只能由人给（`SELFTEST_ONLY` 的自足理由在册）；本批 `libtest_diff` 本体已手动跑过一次（§12.3） |

### 12.8 文档面收口（AGENTS 门禁表 + TESTING.md + 基线 JSON）

- 改动面：`AGENTS.md` 门禁表 9 行（门禁电池总条数 / 后端 lib tests / 前端单测 / e2e 主套件 /
  deep-e2e / a11y / 动作清单 / 后端日志判据 / 失败操作判据 / 点击落地 / console 豁免账 /
  前端类型面 / 租户隔离门禁 / 常驻扫描器 ㉖——同一行内的两个编号算一处）、`TESTING.md` 三处现行值
  + 一条 b152 读数项、`docs/optimization/current-baselines.json` 四个字段。
  `docnum` 的机器对账因此必须跑在**最终字节**上，见下面第 3 条。
- **自曝一：一次 `Edit` 把上一批的历史读数整段替换掉了**。改 `e2e 主套件` 那一行时，我把
  「行首锚点 + b151 那一整段」一起写进了 `old_string`（那一行有 2.9 万字符，锚点与历史段在视觉上
  离得太近），于是替换之后 b151 的 `266 项判定 / 266 通过 / ❌0 / 1 SKIP` 连同它的取证一起消失，
  而文件**照样能通过语法检查**。发现它靠的不是肉眼，是同一条改完立刻跑的三条检查：
  `266 项判定` 是否还在场、`**下一句的 b150 全量断面…**` 这句是否只剩一处（我当时多插了一遍，计数 2）、
  `docnum` 的第一匹配（`re.search` 取行内最早的一次）是否还指向 `= 1412 断言 / ❌0 / 8 SKIP`。
  三条里第二条先红 ⇒ 逐字还原 b151 段。**由是定一条**：改超长单行表格时 `old_string` **只能取行首锚点**，
  历史段一律留在锚点之外由新文本原样重复；改完必须验「历史段在场 + 首匹配位置未变 + 被复制的措辞不重复」。
- **自曝二：一句未经测量的归因**。我在 `动作清单` 行写下「backlog 44→42 是本批给 `/tool/gen`
  两页补在途闸后真点到的两个动作」——写的时候它听起来合理，但一查基线结构就**被证伪**：
  `action-inventory-baseline.json` 只存 `totalBacklog` 这个**聚合**，逐页存的是
  `perRoute.a/c/i/k` 与 `rowPerRoute.t/c/r/rt/e`，**没有 per-page 的 backlog 集合**；而本轮报告
  已覆盖上一轮的 `reports/action-inventory.json`（不入 git）⇒ 这句话没有任何测量能支撑。
  撤回归因，改写成「−2 看得见、归不了因」并按实登记 **N-152-E**。附带一条实测细节：两枚新增页
  各自带 **1** 条 backlog（`/tool/reportBoard` 的「刷新数据」、`/tool/recording` 的「导入脚本」，
  逐条从 `backlogNames` 读出，与 N-152-D 互为证据），聚合却降 2 ⇒ 老页合计降 4，
  这 4 条**本轮说不出是哪四页**。这是 ⑯(a)/72(a) 的又一形态：**把"合理"当成"已测"**。
- **自曝三：证据通道的覆盖事故按纪律补齐了动作**。电池的逐把正文固定写 `%TEMP%/stepby-gates.log`，
  本批多次 `--only` 子集跑批互相覆盖（前言 77(g) 第①条）。`run-gates.py` 本来就有 `--log <路径>`，
  **缺的是我用它**而不是工具缺通道 ⇒ 此后一律带 `--log=<批名>.log`；`backendlogsynth` **101 条双向**、
  `operlogsynth` **49 条双向**这两条现行数就是改带 `--log` 之后才从工具正文里取到的。
  另记一笔盘上事实：`stepby-vue/src/types/api/generated/*.ts` 在 17:23:54 被重写（跑批中的 TS 契约导出
  通道），`git status` 对该目录**零条目** ⇒ 只是把同样字节重写一遍、mtime 变新；
  `build-freshness` 的采集面本来就把它排除在外（"两者不进包"），所以四轮预检没有一条被它带歪——
  但"源码谁比产物新"这类核对以后要单独看一眼这一族，否则哪天它真进了包就会红在无关处。

## 13 待处置（按实登记，不在本轮动）

- **N-152-A｜软删用户的存量会话对租户既不可见也踢不掉**：删除用户只 `invalidate_perm_cache`，
  在线会话按 `sys_user.tenant_id` 回查时软删行被过滤掉 ⇒ 归属读成「查不到」，
  该租的管理员在在线列表看不见它，踢线也踢不到（只有 `auth_service` 在下次登录时拦）。
  会话本身仍带有效令牌，属**真实可达面**。不在本轮动的理由：修法要在删除路径写归属或给
  `OwnerVerdict::Orphan` 一条独立处置，涉及三条在线面 + 删除路径的影响面，
  与 b150 的「只锁不迁」同一取向，须先量再立项。
- **N-152-B｜显式重试已成功的发送记录仍被允许**（「或直接对指定记录重发」）：
  本轮判定**不是缺陷**——这是既有能力的显式入口，幂等由 `claim_retry` 的版本号收敛保证。
  记在这里是为了下次不再重新怀疑。
- **N-152-C｜脏 `sys_user_role` 关联可让他人租户的角色参与数据权限档位计算**：
  本轮把 `operator_roles` 收进单一事实源（§5 B1）时，`SysRoleRepository::find_by_user_id` 只按
  `user_id` 取角色行（并过滤 `del_flag='0'` / `status='0'`），**不看角色行自己的 `tenant_id`**。
  正常数据下这不会发生：`sys_user_role` 由本仓的分配路径写，用户与角色同租户。但关联表是**可脏面**
  （手工改库 / 外部同步 / 历史迁移残缺），一行跨租关联就会让 `min_data_scope(&roles)` 取到**别的
  租户**角色的档位，进而放宽本租可见范围。不在本轮动的三条理由：① **修法不是加一处过滤**——
  以 `SysRoleRepository::find_by_user_id` 为被调方的调用点在册 **16 条**（本轮那条例外登记完之后），
  其中**真把档位喂给数据权限的有 5 个**：`sys_user_service::resolve_data_scope`、
  `sys_role_service::resolve_scope_role_ids` / `resolve_user_data_scope`、
  `sys_dept_service::resolve_scope_dept_ids` 与本批的 `sys_flow_service::operator_roles`
  （该函数自己只有一个调用点，即 `sys_flow_service.rs:2430` 的 `resolve_doc_scope`）；
  只修 flow 一处就是 65 那条「修一处不是修一类」的又一次复发；② 正确形态是把
  「角色必须属于操作者所在租户」做成一条**共用谓词** + 一条集成用例（构造脏关联，断言跨租角色
  不参与档位），这属 AGENTS 铁律「读侧与写侧共用同一租户谓词」的一次成体系落地，影响面要先量；
  ③ 本轮已把可观测性补齐：`operator_roles` 现为 flow 侧唯一入口（形状锁
  `operator_roles_delegates_to_the_single_role_source` 钉住，`sys_flow_service.rs:3326`），
  且这一跳在租户门禁的 `callSites` 补偿锁在册 ⇒ 将来收窄时**新增调用点会当场红**，
  不会静默扩散。
- **N-152-D｜`/tool/recording` 的「导入脚本」动作在动作清单面**无 UI 点击证据：
  F158/F159 走的是 **API 导入 + 列表来源列回显**（`main.mjs:21662` 走 `POST /tool/recording/import`），录制页那个按钮本身
  由文件选择器驱动，采集器没有 `setInputFiles` 通道 ⇒ b152 扩面（§12.4）后它进面并报为未覆盖，
  覆盖率因此从 100% 落到 **99.8%**（容差 1pp 内通过）。**正确动作是补一条真点那个按钮的判据**，
  不是给 `action-inventory` 加豁免（65(c)：给不可能的形状编理由），也不是把基线改写成 99.8%
  （㉗：那等于把一次数据态签成更松的承诺）。`/tool/reportBoard` 的「刷新数据」属同类，
  已被覆盖但未留点击证据（backlog 一员），一并补。
- **N-152-E｜`totalBacklog` 只有聚合、没有逐页集合 ⇒ 「本轮少了两个待办」归不了因**：
  `action-inventory` 的 `--gate` 判 `totalBacklog` 只许降（容差 2），但基线里**没有** per-page 的
  backlog 集合（只有 `perRoute.a/c/i/k` 与 `rowPerRoute.t/c/r/rt/e`），而生成的
  `reports/action-inventory.json` 每轮被覆盖且不入库 ⇒ 降了之后说不出是哪几页变好、
  升了也说不出是哪几页变坏（只能看聚合的符号）。本轮实测：两枚新增页各带 1 条 backlog，
  聚合却 −2 ⇒ 老页合计 −4，这 4 条**逐页说不出**。修法不是把本轮读数手抄进台账（那正是 72(a)
  "记下来的数漂的时候不报错"），而是让基线也存逐页 backlog 名集合、由 `--gate` 做集合差对账
  ——属判据扩张（要同批改写基线口径戳与形状闸），按 ㉙ 的形态另行立项，本轮只登记。

## 14 提交面闭环（结论的字节 = 提交的字节）

| 仓 | 提交 | 提交前 `git write-tree` | 提交后 `HEAD^{tree}` | 同一性 |
| --- | --- | --- | --- | --- |
| stepby-axum | `5a241f3` | `38cc0e4e325b135ed5d7d377a7063da5fb45254f` | 同左 | ✅ 逐字符相同 |
| stepby-vue | `ffd6cc7` | `62b55612d4d27efe8a8d8835ab6a9b1d1154db4a` | 同左 | ✅ 逐字符相同 |
| 根仓 | `17b4470` | `ef051d0518e04d19c83d7516b8e6d33c76a8f818` | 同左 | ✅ 逐字符相同 |

- **㊲ 那三步的顺序本轮是"先手跑钩子要做的事"⇒ 重构建 ⇒ 树哈希对账**：`stepby-vue` 的
  `pre-commit` 是 husky + lint-staged（`eslint --fix` + `prettier --write`）。提交前对 30 枚
  暂存文件先手跑同一对口径，`git status` 第二列全空 ⇒ 钩子无事可改；跑完再核
  `node tests/e2e/build-freshness.mjs` = **EXIT=0、入口仍是 `index-BHiWPQ8A.js` / 163,263 字节**
  ⇒ 四段浏览器套件的权威读数与提交的字节是同一棵树，**不需要重构建、也不需要重跑浏览器面**。
  这条不是仪式：`git commit` 前算的那枚树与提交后 `HEAD^{tree}` 相等，才是"钩子一字未改"的
  判据本体（它唯一的失败形态——提交后树变了——恰是 b88 立这条时要消除的盲区）。
- **悬挂提交按用户授权"合并处理"**：钩子仍留下一枚备份 `e5667c85a5a360165585f014ef6b10c5d78d8ed4`
  （两父形状：第一父＝提交前 HEAD `8a069e3`，第二父＝其 index 提交 `4ad29ac`）。定性用最便宜也
  最强的一把尺——其 `^{tree}` 与提交后 `HEAD^{tree}` 逐字符相同、`git diff --name-only e5667c8 HEAD`
  为 **0 文件** ⇒ 结构上不可能携带未提交内容。`git commit-tree` 以旧归档 tip `4820af1` 与该枚为父
  生成新 tip `e7aed0d`，`refs/archive/lint-staged-backups` 前移；证据逐枚写进
  `dispositions` 后走 `--update-baseline` 登记通道落盘（工具先打「ℹ 归档事实待登记：stepby-vue
  1 枚 ⇒ 本轮由 archived 段的自动并集写入」），复跑三仓 **新增 0 枚**、归档覆盖 **89 → 90 枚**、
  `dispositions` **90 → 91 条**，`dangsynth` + `dangaudit` 两把 **PASS 2 / FAIL 0 / UNRUN 0**。
  **没有执行任何不可逆清理**（`git gc --prune` 一律禁止，b86 N-5）。
- **第二次根仓提交的树哈希核对**第一次是**无效的**：我把 `git write-tree` 排在 `git add`
  **之前**，于是 TB 取到的是"提交前"的那棵树（= 上一笔 `ef051d0`），而提交后的
  `HEAD^{tree}` 是 `13487f3` ⇒ 打出的 `TREE_MATCH=NO` 报的是**我的核对顺序**，不是钩子改写了
  字节（根仓根本没有 hook）。换一柄更强、且不因顺序而失效的尺：**提交后工作树干净时再算一次
  `git write-tree`**，实测 `13487f3b4119a6c9f59747d60fc2131d8e455329` 与 `HEAD^{tree}`
  逐字符相同、`git diff HEAD --name-only` 为 **0 行** ⇒ 被文档族 26 把判过的那份字节
  就是落库的字节。**纪律的形状**：`TB=$(git write-tree)` 这一步必须排在 `git add` 之后，
  否则它比的不是"暂存内容 vs 提交内容"，而是"旧提交 vs 新提交"——恒定不等，
  且恒定不说明任何事（比恒等更坏，因为它会把人支使去查一个不存在的钩子）。
- **提交之后再动文档的那一笔（本节自己）必须重跑文档族**，否则"99 绿"这条结论对最终提交的
  文档面不成立（b150 记过一次自我违例）。本轮的顺序是：整跑电池（冻结字节）→ 提交三仓 →
  补写本节 + 基线 JSON → 文档族 24 把复跑 → 第二次根仓提交。`docs/optimization/dangling-audit-baseline.json`
  与本节同批，因为**登记不落在同一批里，下一批的 `dangaudit` 就会把这一枚报成"基线外的新增"**。
