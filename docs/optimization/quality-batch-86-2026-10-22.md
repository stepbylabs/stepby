# 批八十六（2026-10-22）：补齐"注册表那一半"时，治理收敛先洗到租户层；冷加载的 401 到不了守卫；新鲜度闸看不见 sibling crate

台账口径：本批所有数字均为**本轮实测**（日志文件、门禁退出码、库内查询），推断与事实分列。
批次起点是 b85 留下的两项（N-1 参数页三死键、N-2 参数值域的结构缺口）；做完这两项之后，
"让它真跑通"的核对又抓出四处既有缺陷（一处后端治理收敛、一处前端 401 通道、一处前端初始密码读取、
一处判据采集面的 crate 边界）与两处测试自身缺陷。

---

## 1. 项 N-1：参数页三个死键收口（`sideTheme` 转真旋钮，另两键退役）

b85 §12 记的原文是"§5.23 当时只做了注册表那一半"。这一句在本批被做成了两半都不缺的形态：

| 键 | 处置 | 通道 |
|---|---|---|
| `sys.index.sideTheme` | **转为真旋钮**（`Coverage::Free` 首项） | 重新登记进 `governance::CONFIGS` + `value_domain` 三值 + 前端按**租户层生效值**应用为侧边栏缺省 |
| `sys.index.skinName` | **退役** | 窄迁移 `m20261022_000002` DELETE + 存量库兜底 `ensure_dead_config_keys_retired` + 写入闸门拒绝 |
| `sys.login.background` | **退役** | 同上 |

**为什么"DELETE 挂启动兜底"这一次是允许的**（《开关规范》第 2 条禁止的是回收类语句挂兜底，会反复摧毁管理员授权）：
退役键没有任何运行时消费者，而服务层 `ensure_value_writable` 已把这两个键名拒绝在 add / edit / 内部写三条通道之外。
两条腿缺一即不成立——只有 DELETE 没有闸门 = 反复摧毁；只有闸门没有 DELETE = 存量库的假入口永久留在参数页。
这段理由写进了 `src/initialize/menu.rs` 的函数文档，因为它正是下一批最容易"顺手删掉"的那类注释。

执行序：`ensure_side_theme_defaults`（4.5c-i）与 `ensure_dead_config_keys_retired`（4.5c-i'）排在
`ensure_governance_config_rows`（注册表补行）**之后**——与 b74 那条"收回必须晚于任何发放"的顺序不变式同一口径。

替代关系：原 `ensure_skin_governance`（批五十六）的治理列职责不再需要兜底，因为治理列现在由
`ensure_tenant_saas_governance` 的注册表驱动收敛 UPDATE 无条件给出（且见 §3 的层限定）；
留着原函数 = 每次启动试图洗一个已被删除的行。

判据（本轮实测全绿）：

- `governance`：5 把新锁（`test_value_domain_is_single_source`、`test_retired_keys_are_not_registered`、
  `test_retire_and_normalize_sql_shape`、`side_theme_domain_matches_frontend_mirror`、
  `side_theme_mirror_parser_is_falsifiable`）；`-p governance` 16 → **21**。
- `service`：2 把（`write_gate_rejects_out_of_domain_and_retired_keys` / `write_gate_allows_unconstrained_keys`，
  后者是"值域为空集的键不得被顺手拦掉"的对照组）。
- `initialize`：3 条（新库无死行且旋钮已归一 / 存量库兜底幂等清行 / 治理收敛只作用平台层，见 §3）。
- 集成：1 条 `test_config_retired_keys_and_value_domain`（真 HTTP 写侧：越界值 400、退役键 400、合法值往返）。
- e2e：F45 在真浏览器里把平台值改成 `theme-dark` 并验证侧栏 class 真的变了，含"用户显式选过优先"与"复原"三段
  （凭证 `_tmp_b86_f4572.log:52`：`平台=…theme-dark | 用户覆盖=…theme-light | 复原=…theme-auto`）；
  F72 的"租户覆盖 platform_default 键"载体从被退役的 `skinName` 换成这个真旋钮，并补
  "清理：租户覆盖行删除后回落到平台默认层"。
- 文案：`error.config.value_domain_invalid`（带 `%{allowed}` 回显）与 `error.config.key_retired` 双语各 2 键。

前端唯一事实源 `src/utils/sideTheme.ts`（新增）：合法取值、平台键名、出厂缺省、"用户是否显式选过"标记。
立项理由与此前反复立案的"两处各写一份必漂"同族——原先设置抽屉三张卡片、主题编辑器三个 radio、
`handleReset` 里写死的 `'theme-auto'` 是三份内联字面量，加一档要改三处，漏一处的表现是"选了但不生效"。

## 2. 项 N-2：参数值域进 governance 单一事实源

b85 记的是"要么给 `Item` 增一个与 `modes` 不同的值域、要么正式定为 service 层职责——需单独立批"。
本批取前一条并落了地：`Item.value_domain`（**无序**合法值集合，与有序且安全单调的 `modes` 是两种语义），
`test_configs_have_no_modes` 的锁理由同步改写为"参数项可带值域，但不得带有序档位"。
判据取 `is_known_mode` 之外新增的 `governance::value_domain(key)` 单一读取口，service 层不再自持一份白名单
（原 b85 §12 担心的"第二套值域规则"因此不成立）。

## 3. 真缺陷 A：治理收敛 UPDATE 没有 `tenant_id` 条件

`ensure_tenant_saas_governance` 的注册表驱动收敛语句原先是
`UPDATE sys_config SET scope=…, tenant_editable=…, visible_to_tenant=… WHERE config_key IN (…)`——**全库**。

此前它碰不到事：注册表里 `Coverage::Locked` 的键，租户写路径直接 403，结构上不可能存在"租户层的该键行"；
而"无 `tenant_id` 条件"这一支条件因此**从未被触发过**。本批把 `sideTheme` 登记成第一个 `Coverage::Free` 参数项后，
同一 key 的租户覆盖行会**每次启动被洗成 `platform_default`**——租户覆盖行伪装成平台默认行，读侧与治理侧当场分裂。

修法：语句补 `AND tenant_id = 0`（注册表声明的是平台层姿态，租户覆盖行的治理列由服务层写路径固定为
`tenant_private`）。判据 `initialize::tests::governance_convergence_touches_platform_layer_only`
先建租户覆盖行、跑生产函数、再逐行回查治理列——**没有这条夹具时该用例恒绿**（与 b85 前言"阴性判据必须先证明条件确实成立"同一条纪律）。

## 4. 真缺陷 B：会话过期冷加载落 `/500`——守卫的 401 分支是死码

链路事实（两条 401 通道）：后端把业务码放在 HTTP 200 的响应体里（`body.code = 401`），
只有在 `[server].http_status_convention` 走真实状态码时才是 HTTP 401。
`src/utils/request.ts` 的拦截器把两条通道**都**重写成 `new Error(t('common.sessionExpired'))`——裸 Error 没有
`.response`，于是 `src/permission.ts` 里 `const status = err?.response?.status` 恒 `undefined`，
下面那段"登出 + 回登录页"的分支**从未执行过**，冷加载（地址栏直进业务页 + 死令牌）落 `/500`。

这不是"新缺陷"，而是**一直没被任何判据见过**的缺陷：此前 M32 的会话过期判据用的是
"造一个带 `response.status` 的桩错误"——夹具形状与生产产出形状不等，所以它对生产链路约束为零。
本批按这个认识两头修：

1. 生产侧：拦截器统一改用 `sessionExpiredError()` 工厂，把 `httpStatus = 401` 带在拒绝对象上
   （5 处站点；`/login`、`/lock` 的凭据 401 与"用户取消重登"**刻意不带**——那三类不是会话过期，
   带了会让守卫把"密码打错了"也登出）；守卫读 `response?.status ?? httpStatus`。
2. 判据侧：`src/utils/request.sessionExpired.test.ts`（8 例，真实 service + 桩适配器）断言
   **HTTP 401 通道产出的错误对象 `response === undefined` 且 `httpStatus === 401`**——即按生产的产出形状测；
   `src/permission.test.ts` 增加一行同形状错误（只有 `httpStatus`、无 `response`）必须登出（17 → 18 例）；
   deep-e2e M32 补两条真浏览器判据（凭证 `_deep_b86_full2.log:788-789`）：
   `冷加载必须落回登录页（不得落 /500 错误页） - 落地=/login?redirect=/index`、`冷加载后死令牌已清除 - cookie 残留=false`。

踩到的一条工具性教训：桩适配器必须带 `request: {}`——成功拦截器第一行读 `res.request.responseType`，
缺它就在"body 码 401"这一支先抛 `TypeError`，症状看起来是"标记没带上"，实际是拦截器自己崩了。
另一条是自己的笔误：注释里写 `**/500` 时，`*/` 把块注释就地终止，两个文件当场语法错。

## 5. 测试自身缺陷 C：`goto('/logout')` 把认证链劈成两半

deep 第一轮（`_deep_b86_full.log`，`.exit`=1）唯一失败是 M9 的三条 console 401
（`149:… ❌ FAIL [M9] 无控制台错误 - 3 个错误`）。本轮汇总面的失败请求清单把三条 URL 逐条点名（同文件 2062-2064 行），
响应体一律 `{"code":401,"msg":"请求未携带 token，请重新登录"}`：

```
[M9] GET 401 /system/config/configKey/sys.index.sideTheme
[M9] GET 401 /getRouters
[M9] GET 401 /system/notice/listTop
```

取证结论不是产品缺陷，是 harness：

- `/logout` **不是路由**（本仓登出走 store 的 `logOut`），`page.goto('/logout')` 反而**启动了 SPA**；
- 启动后的 SPA 会跑一串串行认证请求（`configKey` → `getRouters` → `listTop`），
  `waitUntil: 'load'` 在这串还没跑完时就返回，随后的清 cookie 把它劈成"前半带令牌、后半 `auth=(none)`"；
- 那三条 401 因此是**用例自己造的**，而豁免表按"整页寿命累积的 URL 集合 + `every()`"判定：
  集合里只要出现任何一个不在清单上的 URL（本轮是新增的 `configKey` 那一发），**整族** 401 一起失去豁免——
  这是结构性的破损面，不是本轮漏登记（`getRouters` 与 `/system/notice/` 两条本来就在清单里）。

落法是两条，都不涉及放宽：① 新增共享 `clearSession(page, frontendUrl)`（`tests/e2e/e2e/run/auth.mjs`），
先到白名单页 `/privacy`、等串跑完、再清 localStorage/sessionStorage/cookies，并回查 `Admin-Token` 不残留；
M9 与 M12 各加一条**前置判据**（凭证 `_deep_b86_full2.log:334 / 378`：
`前置: 浏览器会话已清除（Admin-Token 不残留） - 白名单页落地=true, cookie 残留=false`）；
② 另加一条 `/logout` 豁免——但它不属于本条缺陷，而是 §4 修好之后**新出现的自愈链**：守卫读到 401 后按既有设计
调用 `logOut()`，会先向服务端吊销会话，而此刻令牌正是失效的 ⇒ `POST /logout` 回 401 是设计内负路径
（由 M32 32.7b 的两条判据坐实"落地 `/login` 且死 cookie 已清除"）。
**没有**把 `configKey` 之类"这轮恰好出现的 URL"塞进豁免表去让它变绿——那是把判据改掉；
`every()` 这个形状本身登记为 N-2（本批只消除了产生该形态的动作）。

## 6. 既有缺陷：新增用户的初始密码预填成了"操作成功"

`views/system/user/index.vue` 把 `getConfigKey('sys.user.initPassword')` 的 `response.msg` 当初始密码用。
后端这一支是 `AjaxResult::success(value)`：生效值在 **data**，`msg` 恒是提示文案。
`src/api/system/config.ts` 的 `getConfigKey` 原先返回裸 `AjaxResult`（`data?: unknown`），
类型层看不见约束，所以调用点读错字段没有任何信号。修法：返回类型收紧为 `AjaxResult<string>` + 调用点读 `data`，
两处各写一句"为什么"（含"界面看着有值、实际不是配置的口令"这一表现）。

## 7. M92：把"永不执行的分支"做成真夹具（收 b83 N-29）

b83 登记的 N-29 是："登录期安全提示框的分支在本环境从未执行（两套件都以 admin 登录，而 admin
`must_change_pwd='0'`）"。"若出现则判三条"在这里不够——**一支永不执行的分支判什么都可以是绿的**。

新模块 `tests/e2e/modules/securityMessageBox.mjs`（M92，9 条）造出让它必然执行的事实：
新建账号（`add_user` 会把 `must_change_pwd` 置 '1'）→ 三次真实登录 → 三条分支各自判到位 + 一条闭环：

- 92.3 弹框确实出现，**文案回读**（`框数=2 text=安全提示 您的密码还是初始密码，请修改密码！ 取 消 确 定`）；
- 92.4 「确 定」落地证据 = 框关闭 **AND** 路由落到 `user/profile/resetPwd`；
- 92.5 对照组：「取 消」→ 框关闭 AND **没有**被踢回登录页（少了这支，实现可以是"取消也跳改密"而 ①②全绿）；
- 92.6-92.7 自助改密后第三次登录**不再弹**——提示位由事实驱动，不是每次登录都提示；
- 92.8 夹具自包含收尾（按 userId 物理删除并回查 0 行）。

N-28（M19/M24 导出确认框分支）走的是另一条：它的"这支不存在"经实测确认——`views/system/backup`、
用户/岗位导出链路里没有确认步骤。按 b85 前言 ⑯(c) 的纪律，正确动作不是给一个不可能发生的分支编理由登记掉，
而是**改判据形状**：`deep-e2e.mjs:7790-7800` 现在两支都判——出现框就判三条，没出现就**必须**观测到下载事件
（`导出: 无对话框时必须直接下载 - 下载文件=post_1792679418564.xlsx（点击后 43ms 到达）`）。
两支都判 ⇒ 实现不能靠"永远不弹"蒙过其中一支。

## 8. 后端日志判据：条件型豁免（`producer` 锚点）取代"本轮没出现 ⇒ 撤销"

b85 §6 给三张允许表配的退役通道，在本批第一轮把它自己的语义暴露出来了：两条**条件型**豁免
（"错过 03:00 的保留期补跑"只在标记缺失/超 20h 的那一次启动出现；"审计留痕导出慢"只在真慢过 1s 时出现）
本轮没命中 ⇒ 判据说"撤销"。撤销的后果是条件再次成立时判红、把人支使去补回同一句理由——
比登记着更糟，因为下一批看到红会以为是新缺陷。

落法（`backend-log-audit.mjs`）：条目可选 `producer: {file, contains}`，命中条件用**生产者是否仍在源码里**来判：

- 生产者锚点在源码里找得到 ⇒ 本轮没出现算 `held`，打 `ℹ [条件型豁免未触发] … 生产者仍在 <file>（锚点已核）`，不判红；
- 没挂锚点 / 文件读不到 / 锚点找不到 ⇒ 照旧按未命中判红（不得把"验证不过"读成"它是条件型"）；
- `producer` 形状坏了（空串 `contains` = `includes('')` 恒真）在 `loadAllowlist` 直接抛；
- 采集面锚点由 `REPO_ROOT`（脚本位置反推，AGENTS 前言 ②）拼绝对路径，不写死任何副本树。

自检 46 → **68 条双向**，其中两条是**真实树正控**（两个锚点必须在真源码里找得到）。
变异证伪实测：把某条锚点改成不存在的串 ⇒ `未命中 1 / held 1 / EXIT=1`，另一条不受影响；还原后 `diff -q` 逐字节一致。
配方见 `RUN-RECIPE §3.97`。

本轮新增一条登记（不是条件型）：`sqlx::pool::acquire … time to acquire exceeded slow threshold`。
实测恰 1 条、`acquired_after_secs=2.3153` 对 sqlx 自带阈 2.0；**不调高阈值**——调高等于把"池在排队"从观测面抹掉。
窄口径同时锚 `sqlx::pool::acquire` 与"slow threshold"两段，真耗尽走的是 `acquire timeout` 错误路径、形态不同不会被它吃掉。

收口断面（`b86_r1.log`，窗口 14:22:00 → 18:45:00 UTC，覆盖后端启动 + deep 全量 + main 全量 + a11y + 两次 action-inventory）：
窗口内 4256 条记录 / INFO 4194 + WARN 60 + ERROR 2（全文件 4271，窗口外 15 条不参与判定）；
异常族扫描 62 条 / 已登记 62 / 未登记 0 / 非 tracing 行 0 / 未命中 0 / 条件型未触发但生产者仍在 2 / 停顿 0；
允许表 21 条（其中 3 条带 `producer` 锚点）；EXIT=0。
操作日志同窗口：770 条操作 / 132 条失败 / 已登记 132 / 未登记 0；允许表 84 条逐条带理由，本轮零未命中 ⇒ 无退役动作。

⚠ 这一条里 **4256 与 §15 先前记的 3977 不是同一个断面的两次结论，而是同一窗口的两次读数**：
批次内第一次读是在 18:30Z 前后做的，而窗口终点 18:45Z、旧 `:8080` 进程一直活到 18:58Z，
⇒ 窗口内最后 15 分钟那段日志当时还没落进文件。两次读数的 WARN/ERROR/扫描/登记四个判定量完全相同
（60 / 2 / 62 / 62），动的只有 INFO 吞吐，结论没变。教训与前言 ㉑ 是同一条纪律的另一面：
**窗口终点必须早于读数时刻**，否则"窗口内 N" still in motion；收口一律以门禁正文（本轮 `run-gates.py` 的
`backendlog` 块）为准，不以人中途 grep 的数为终值。

## 9. 跨语言值域镜像锁（governance ↔ 前端）

`sideTheme` 的合法集合在两个语言里各存一份，跨 crate/跨包无法共享常量。此前对账只有一条 e2e（F45 真浏览器）。
本批补一把**静态**锁：`governance` 读 `../../stepby-vue/src/utils/sideTheme.ts` 与 `src/settings.ts`，
把 `SIDE_THEME_OPTIONS` 的引号项解析回来与 `SIDE_THEME_DOMAIN`、`SIDE_THEME_CONFIG_KEY`、`CONFIG_DEFAULTS`
逐项对账（`side_theme_domain_matches_frontend_mirror`），并配**解析器自己的可证伪反证**
（`side_theme_mirror_parser_is_falsifiable`：合成违规必须被抓、合规形状必须不报）——
与 b83/⑥"自检只期望抛错等于没测"同族，一把读文本的锁必须先证明它能读到东西。

两条通道判的是不同的事，不是重复：静态锁拦"集合漂了但本轮没测到那一档"，F45 拦"集合对但没接线"。

## 10. action-inventory 的分母归因（0 行页 ⇒ 行内动作消失）

逐页动作数在轮间会变小，本批把"为什么变小"落到**数据事实**上：每页现在带
`本轮该页行数` 与 `空态文案`，当分母缩是因为该页本轮 0 行 ⇒ 行内动作随数据消失时，
打印 `（本轮该页 0 行、空态「暂无数据」⇒ 行内动作在缩，不等于覆盖率变好）`。
立项原因是这条轴原先只能看见数字变化、不能定性，而"覆盖率变好"与"数据没了"在纯计数上同形。
本轮断面：56 路由 / 406 动作 / 406 覆盖（`coverage=1`）/ 点击落地 338 / 状态锁定 22 / 欠账 46 /
交互覆盖 83.3%（仅可点击项 88.0%）。

## 11. 新鲜度闸的采集面看不见 sibling crate（本批的第四处既有缺陷）

`build-freshness.mjs::staleBackendSources` 只扫 `stepby-axum/src/**`，而 `governance` 与 `migration` 两个 crate
**被主 crate 依赖、编进同一个 exe**——`governance::CONFIGS` 的登记、`RETIRED_CONFIG_KEYS`、
`side_theme_normalize_sql()` 这些产出种子 SQL 的纯函数改了就改变 `:8080` 的真实行为。
收口时人工核对 exe mtime 才想起这一层，当场让新判据在真树上跑出：

```
[FATAL] 后端产物陈旧：exe 编译于 2026-10-22T14:22:34.061Z，而 1 个后端文件比它新——
首推 governance\src\lib.rs（比 exe 新 219.5 分钟）
```

补面后自检 8 → 14 → 16 → **19 组双向**（后端 11 组：原 8 组 + governance crate 陈旧必须点名 +
migration crate 同理 + "sibling crate 目录缺失 ⇒ 拒绝判据，不得静默缩面"）。
变异证伪实测：把默认 `crateSrcDirs` 改回 `['src']` ⇒ ⑰⑱⑲ **三条同时红**且红的就是新增用例本身；还原后 `diff -q` 逐字节一致。
取向与 b84 那条一致：这两个 crate 的测试是文件内 `mod tests`（不是独立的 `#[cfg(test)] mod` 声明），
所以改它们的测试同样会要求重构建——**宁可多要求一次重构建，绝不把真生产文件静默剔出采集面**。

顺带得到一条可复用的判别法（本轮实测）：用那枚 22:22Z 的旧 exe 与重建后的新 exe 逐字节对账，
**差异 = 28 字节 / 109,324,288（2.56e-07），7 个区间**，全部落在 PE TimeDateStamp、内嵌
`build_ts=…` 字符串、RSDS/PDB 的 GUID+age 与几处指向时间戳的指针上——`.text` 一个字节都没变。
这就把"这次源码改动到底是不是只动了测试"从猜测变成测量，也回证了本批权威轮的有效性：
14:22Z 的 exe 与重建后的二进制在生产码上逐字节相同（且 F45 的平台旋钮判据在 14:25Z 就已通过，
说明生产行为当时在场）。登记为 N-7，作为"陈旧判据红之后如何定性"的配方，而不是新增一把闸
（自动比对 .text 需要每次构建留一份旧 exe，成本与本批这一问不匹配）。

## 12. 悬挂提交核对（13 枚 lint-staged 备份；判据自己也被正控过）

`git fsck`（不带 `--lost-found`）实测：根仓 0、`stepby-axum` 0、`stepby-vue` **13 枚 dangling commit**，
标题一律 `WIP on main: <基提交>` ⇒ lint-staged 在每次提交前建的备份 stash。

"内容有没有着落"这道判据在本批被逐层收紧，每一层都换过一次结论：

| 口径 | 无着落数 | 为什么这个数字不算数 |
|---|---|---|
| 整树 blob 是否等于 HEAD/工作树 | 133 / 187 文件 | 比的是**字节**：prettier 换行、eslint 修复后的字节必然不等 |
| stash 相对第一父的新增**整行**是否存在于 HEAD/工作树/同基子提交 | 602 行 | 长行被折成多行 ⇒ 整行匹配结构上不可能成立 |
| 去空白后作为**子串**出现在该文件任一历史版本 | 70 行 | markdown 项目符号 `*`→`-`、表格分隔行的连笔数被 prettier 改 |
| 再容错 `` ` `` / 引号 / 逗号 / 分号 / `-+` 折叠 | **13 行** | 这 13 行逐条手工回查（见下），全部是**同一内容的前身形状** |

13 行的逐条结论（每条都给现在的行号）：`let i =` → `const i =`（prefer-const，`e2e/run/plan.mjs:57`）；
`let fixtureIds = []` → `const fixtureIds = []`（`deep-e2e.mjs:23164`）；
单引号转义串 `'thread \'main\' panicked…'` → `"thread 'main' panicked…" `（`backend-log-audit.mjs:695`）；
`ins('INSERT … \'e2e-no-pk\'')` → `ins("INSERT … ('e2e-no-pk')")`（`test-data-audit.mjs:625`）；
`mockResolvedValue({ data: [], unreadCount: 9, totalCount: 4 } …)` → 现在的版本多了 `code: 200, msg: 'ok'` 且被折行
（`notice.test.ts:72-77`，另两支 5/12、0/12 在 `:88-89`）；两条 `return p.ok && …` 的条件现在写作
`return ( … )` 折行形（`plan.mjs:188 / 196-198`，谓词逐字仍在）。⇒ **没有任何内容留在 stash 里**，
本批不做合并、也不 `git gc`（清理不可逆，且这 13 枚是别的批次留下的既有状态，处置需单独裁定 = N-8）。

判据自身的两级正控（b85 前言 ⑥"自检只期望抛错等于没测"的再一次执行）：在临时仓里造两枚夹具——
(A) stash 内容从未提交 ⇒ 判据必须报"无着落 1"；(B) 同一内容随后提交但被 prettier 重排 ⇒ 必须报"无着落 0"。
第一次跑 A **没红**：`git stash` 会把备份挂到 `refs/stash`，而判据用了 `git log --all` ⇒ 集合把被测对象自己算了进去。
改成 `--branches --tags` 后 A 报 1、B 报 0。这条"参考集合不得包含被审对象"登记为前言 ㉔（下一节）。
另：`git fsck --lost-found` 会写出 `.git/lost-found/`（本批实测 17 + 9 个派生文件），已删除恢复原状——
只读核对该用不带 `--lost-found` 的 `git fsck`。

## 13. 本批顺带修掉的静默形态（小而真实）

- `middleware/response_cache.rs` 的白名单反例夹具原先拿**已退役的** `sys.index.skinName` 当样本：
  URL 形状相同，但那条请求永远不会再发生 ⇒ 测的是空气。改成在册真旋钮 `sys.index.sideTheme`。
- `migration/m20261012_000001` 顶部补一段"后续（批八十六，仅记账不回改本迁移）"，
  把 `skinName` 已退役、F72 载体已换这件事写在**当时那句叙述**旁边——不回改历史迁移（一次性迁移不可变），
  但也不让读者以为那句话还成立。
- `src/api/system/config.ts` 的 `getConfigKey` 返回类型收紧（见 §6）：类型层的约束缺失是本批两处
  "界面看着有值"的共同成因。

## 14. 前言新增（本批贡献给 AGENTS《测试门禁全景》的纪律）

- **㉓ 夹具的形状必须等于生产的产出形状**：§4 那条 `/500` 缺陷此前"被 M32 判过"，
  而 M32 用的是带 `response.status` 的桩错误——生产拒绝根本没有 `response`。
  同族的还有 §5 的豁免表：对"整页寿命累积的 URL 集合"做 `every()`，是一条结构上迟早会破的判据；
  以及本轮自己的两次空断言（`if ! grep` 在 `while read` 子 shell 里数不出任何计数 ⇒ 十三个"0"全是空的）。
- **㉔ 审计"内容有没有着落"时，参考集合不得包含被审对象自己**：`git log --all` 会把 `refs/stash`
  （以及任何为审计临时建的 ref）算进"历史",于是"从未提交的 stash"看起来"已经着落"。
  判据必须配"内容确实没提交 ⇒ 必须报无着落"这条正控，否则会拿一个恒真的尺子签下"零丢失"。
- 新鲜度那条补一句：**采集面 = 链进同一个二进制的所有 crate 源码**，不是"主 crate 的 `src/`"；
  而两枚 exe 的逐字节差异（只看区间落在 `.text` 还是 build_ts/PDB 串）是把"陈旧"定性地分成
  "测的确实是旧码"与"只是改了测试"的最便宜手段。

## 15. 权威轮断面与门禁终值

- 后端二进制：`cargo build -j 4 --bin stepby-axum` 于 19:00Z 重建（1m22s），`:8080` 由
  `start-backend.mjs` 以新 exe 重启（pid 20660，日志 `logs/b86_r3.log`）；重建前后 exe 差异见 §11。
- **deep-e2e 全量单轮**（权威轮 `_deep_b86_full2.log`，`.exit`=0，数据集自证窗口
  2026-10-22 16:07:44.674 → 16:59:17.851 UTC）：**92 模块 / ✅1358 / ❌0 / 32 SKIP / 3087.9s**；
  判定行自洽 `1358 + 32 + 0 = 1390` 与 `deep-e2e-reqstats.json` 的
  `totalVerdictRows=1390 / modulesPlanned=modulesAttempted=92 / full=true` **两个来源同数**；
  SKIP 分桶：业务跳过 32 / 工具自曝 **0**。
  相对 b85 权威轮 `_deep_b85_r2.log`（91 模块 / 1345✅ / 32 SKIP / 判定行 1377）的 +13 **逐模块归因**：
  M9 11→12、M12 10→11（各 +1 = §5 的前置判据）、M32 22→24（+2 = §4 的冷加载两条）、M92 0→9（§7 新模块），
  其余 88 个模块逐条同数 ⇒ 1345 + 13 = 1358、1377 + 13 = 1390 两处同时闭合。
  第一轮 `_deep_b86_full.log`（`.exit`=1）92 模块 / 1353✅ / ❌1 / 32 SKIP，
  唯一失败是 §5 的 M9 harness 竞态——定性后重跑，不放宽任何判据；
  对首轮跑 `deep-verdict-diff` 得翻转恰 1 条（M9「无控制台错误」❌→✅）+ 仅新轮 4 条，`1353 + 1 + 4 = 1358`。
  SKIP 棘轮由 `--update-skip-baseline-from=…_deep_b86_full2.log` 复证 **32 == 基线 32**（持平），基线 `note` 指向本轮。
- **main 全量单轮**（`_main_b86_full.log`，`.exit`=0，浏览器会话 17:02:18 → 17:34:44 UTC）：
  **144 功能 / 1265 断言 / ❌0 / 8 SKIP**（`1257 + 8 + 0 = 1265` 判定行自洽，与汇总行
  `总计: 1265 通过: 1265 失败: 0 其中 SKIP: 8` 同源；F0 注册表自检报 `144 项，编号 1..144`，
  逐功能计数覆盖 145 个键 = F0 + F1..F144）。相对 b85 全量单轮 `_main_b85_full.log`（1263）的 +2
  **逐功能归因**：F45 14→15（平台旋钮三段对账）、F72 18→19（覆盖行删除后回落平台默认层），其余 142 个功能逐条同数。
- **a11y**（`_a11y_r22.log`，17:39:10 → 17:44:30 UTC）：**56 路由 / PASS=560 / FAIL=0 / EXIT=0**；
  逐条判定行计数 560（FAIL 计数 0）与汇总行 `总计：PASS=560 FAIL=0 RECORDS=560` 同源同数；段首产物预检"新鲜且与服务一致"。
- **点击落地**（`click-failure-audit --gate`）：deep **9 / 1 未救回 / 3 类形状**（M81 对话框关闭动画那类已登记），
  main **0 / 0 / 0**；两路断面 deep `16:07:44→16:59:17`、main `17:02:18→17:34:44`（相差 35 分钟，
  远低于 `BATCH_SPAN_HOURS = 8` ⇒ b85 §19 那支断面对账本轮**真触发过**、不是恒绿通道）；
  两枚数据集的 `channelProbe.ok=true` 且 `instrumented/handleInstrumented/expectedPatched` 全对。
- **出站密度**：`request-storm-baseline.json` 按本轮全量单轮重生成（`full=true`，窗口与 deep 数据集逐字符相同，
  `assertFreshBaseline` 通过），参数 `tolerance=0.25 / newDensityFloor=5 / minStormRequests=25`、`totalRequests=7170`。
- **写端点触达**：基线与本轮数据集同断面（`16:07:44.674 → 16:59:17.851`，两源 `oper_log+reqstats`，
  `total=197`），`--update-baseline` 后跑 `--retire-stale` 真退役 1 条（`PUT /system/user/profile/updatePwd`，
  本轮被真打过）⇒ 未触达 107 → **106，登记表 106/106 全签名**（`other-suite 86 / by-design 12 / needs-fixture 8 / todo 0`，
  重复文案组数 0、最短 `why` 25 字符）。
- **后端 lib tests**：`--list` 1672 = **1671 passed / 1 ignored**（`#[ignore]` = `live_db_smoke`）；
  `integration_tests::` 唯一名 **332**（数法：`--list` 前缀去重，不用 `^test …` 行数——libtest 那句
  `… has been running for over 60 seconds` 同样以 `test ` 开头，按行数会多数 1）。相对 b85 +6 =
  service 写闸 2 + initialize 3 + 集成 1（governance 的 +5 走 `-p governance` 独立 crate：16 → 21）。
- **前端 vitest**：**108 文件 / 1315 例**（+1 文件 = `request.sessionExpired.test.ts` 8 例；
  `permission.test.ts` 17 → 18；`store/modules/settings.test.ts` 新增旋钮消费与非法值不生效两族）。
- **种子漂移**：第二实例（`SERVER_PORT=8094`、`DATABASE_URL=sqlite://./data/seed-check-b86.db`）建纯种子库后停掉，
  `python scripts/seed_diff.py data/seed-check-b86.db data/stepby.db` ⇒
  **漂移 0 / 豁免 89 / PENDING 0**，EXIT=0；并单独回查两库的 `sys_config`：退役两键 **0 行**、
  `sys.index.sideTheme` 恰 1 行（`theme-auto`）——"新库跑迁移"与"存量库跑兜底"两条路径的终态一致。
- **租户隔离门禁**：`tenant-audit --full --gate` PASS，采集面 606 文件 / 候选 8 条（R6=1、R8=7）/ 基线差集 0。
- **门禁电池**：`run-gates.py` 全量 65 把（`STEPBY_BACKEND_LOG` 给绝对路径、`STEPBY_*_SINCE/UNTIL` 给本轮窗口）
  的结果写在 §16。

## 16. 收口终值（门禁电池）

载体：`_tmp_b86_gates2.log`（`python run-gates.py`，本轮把 `STEPBY_BACKEND_LOG` 指到
`stepby-axum/logs/b86_r1.log`、`STEPBY_BACKEND_SINCE/UNTIL` 与 `STEPBY_OPER_SINCE/UNTIL`
都给到覆盖整批的窗口 14:22:00 → 18:45:00 UTC）。
**结论从日志正文取，不取后台通知的退出码**（本表 ⑪ 那条：通知的 0 是命令末尾 `echo` 的码）。

逐条凭证行 `--- <name> EXIT=<rc> ---` 共 **65 条，全部 EXIT=0**；各条耗时求和 **490.8s**。
汇总行打 `PASS 65 / FAIL 0 / UNRUN 0`（三态归一：0 ⇒ pass、2 ⇒ unrun、其余一律 fail，
标签与计数同源，见本表前言 ⑧）。

本轮电池里值得一提的实测断面（其余逐条同数即略）：

| 门禁 | 本轮实测（日志正文原样） |
|---|---|
| `backendlog` | `窗口内记录 4256 / 级别 {"INFO":4194,"WARN":60,"ERROR":2}（全文件 4271 条，窗口外 15 条不参与判定）`；`WARN/ERROR 扫描 62 / 已登记 62 / 未登记 0 / 非 tracing 行 0 / 允许表未命中 0 / 条件型豁免未触发但生产者仍在 2 / 整机停顿 0 次` |
| `backendlogsynth` | `SYNTH_OK 后端日志判据 68 条双向`（本批 +22：条件型 `producer` 锚点的正反两面 + 两条真实树正控，见 §8） |
| `operlog` | `窗口内操作 770 条 / 失败未登记 0 条 / 允许表未命中 0 条（允许表 84 条，逐条带理由）` |
| `assertscan` | 扫描面 `13 个含记录点的 .mjs`（由"记录族调用点"派生，不按名字枚举，见前言 ⑯ 推论） |
| `placeholderbg` | `占位能力位 0 处、未命中豁免 0 条`，自检 19 条双向 |
| `cfgparitygate` | `配置面双向对账零漂移`；自检含 ㉓c"折行文本里真少一个键时必须判漂移"（前言 ⑰ 的反面） |
| `headingguard` | `SYNTH_OK 章节编号守卫 17 组双向`（条数由脚本自打，见前言 ⑮ 的自曝） |
| `tenantaudit` | `候选 8 条`、`结论未变，报告保持原样`（b84 N-32 的落盘形态） |
| `docnum` | `✅ 文档现行基线一致（11 项…）`——⚠ 这一条**随批推进**：b87 项 1 把它扩到两份文档 12 项（TESTING.md 的产物新鲜度组数也进对账），所以"11"是本批断面、不是现存值 |
| `freshsynth` | `SYNTH_OK 产物新鲜度 19 组双向`（§11 补的 crate 采集面三支） |

⚠ 与 §11 那条"重建 exe"同理的一处收口后核对：本轮四路浏览器权威轮跑的 `frontend-dist`
入口 chunk 是 `index-BbQUmCHI.js`（5 801 481 字节，构建于 `2026-10-22T17:02:09Z`）。
b87 那批用 `cp` 逐字节还原变异时把 `src/views/system/user/index.vue` 与
`src/api/system/config.ts` 的 **mtime** 推到了产物之后，产物新鲜度闸随即 `[FATAL]`——
这是 mtime 型判据的固有形状（它判的是"改动时间"，看不见"内容没变"），
处置按 §11 的方法论走：重建产物（`vite-plugin` 把 `__BUILD_TIME__` 打进入口 chunk ⇒
每次重建入口 chunk 文件名必变，这本身不是生产码变化），并用"19:25 那轮七个模块定点复跑的段首预检
打的是 `新鲜且服务一致`"这条**当时**的实测，证明 §6/§4 的源码改动确实早于 17:02Z 那次构建——
否则预检会当场 `[FATAL]`，七个模块一个都跑不起来。还原类操作的 mtime 陷阱已写进 RUN-RECIPE。

## 17. 本批新增 N 项

| 编号 | 事项 | 处置 |
|---|---|---|
| N-1（b86） | `oper-log-audit` 还没有 `producer` 条件型豁免通道：84 条允许表里凡是"只在某个条件下才出现"的失败写操作，被同一句"本轮没出现 ⇒ 撤销"支配 | 与 §8 同修法，扩到第二张表；需先逐条挑出条件型条目 |
| N-2（b86） | `deep-e2e.mjs` 的 401/403 豁免判定仍是"整页寿命累积 URL 集合 + `every()`"（§5 只补了 `/logout` 一条，没换形状） | 改成按"本条 console 消息对应的请求 URL 自身"判；集合式判据是结构上迟早破的破损面 |
| N-3（b86） | `/system/msg/channel` 一类页面本轮 0 行 ⇒ 行内动作从分母里消失（§10 已能归因，但没解决"动作其实没被测"） | 让夹具保证该行集合恒非空，或把这些动作从分母移出并登记 |
| N-4（b86） | 新鲜度判据要求"多一次重构建"的情形里包含**只改 sibling crate 测试**（§11 的取向代价） | 若成为噪声，做法是比对 `.text`（§11 的判别法自动化），不是把这两个 crate 移出采集面 |
| N-5（b86） | 13 枚 lint-staged dangling commit 已证明无内容缺失，但**是否清理需人裁定**（`git gc --prune` 不可逆） | 保留原状；本批只做核对与正控 |
| N-6（b86） | PWA 推送需要 VAPID 密钥与部署侧配置（企业能力，开源形态不内置密钥） | 提供集成点与文档，不占位实现 |
| N-7（b86） | "陈旧判据红之后如何定性"缺一条配方（本轮靠手工逐字节比对 28 字节差异） | 写进 `RUN-RECIPE`（见 §11），配一把可选的 `.text` 等价性小判据 |
| N-8（b86） | `endpoint-coverage` 剩余 `needs-fixture 8` 条要的是夹具而不是判据 | 逐条造夹具；禁止用放宽阈值或登记 `other-suite` 消化 |
| N-9（b86） | 上游依赖两处大版本升级仍受阻（框架侧 breaking change 未消） | 保持登记，不半途升一半 |
