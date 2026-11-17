# 质量批次 b179 台账（2026-11-17）

轮次：**增量轮**（全量轮按十轮节奏排在 b180；本轮只跑变化面、影响面与定向判据）。
本批从"上两轮未覆盖的面"深挖出 5 条真实缺陷并全部修复：后端同源部署下的敏感限流绕过，
前端手机号正则字面竖线放行、10 个高频表单页的回调式提交双投、会话超时警告框状态脱节。

## 0 立项取舍：挂账与新增

b178 剩余挂账逐条判定：

| 挂账 | 本轮判定 | 理由 |
|---|---|---|
| N-177-A（全量浏览器面） | 不动，b180 | 全量轮，增量轮不重跑 |
| N-177-B 余项（启动期 DB 图标对账） | 不动，b180 | 跨仓 + 需接在 migrate 后，属全量轮范围 |
| N-177-C（NTP 运维约定） | 不动，与台账说明一致 | 本批聚焦可证伪代码缺陷；运维约定随 b180 部署文档批落地 |
| N-177-D（MySQL/PG 实库） | 不动 | 无环境 |
| N-176-B / N-176-C | 不变 | — |

另从只读深挖新增 5 条真缺陷，全部本轮落地。分析后判定为合理取舍、未改动的面（避免为改而改）：
`ak_sign`/`rate_limit` 的 `SystemTime::unwrap_or(0)`（fail-closed）、`auth` 的 `tenant_expire.unwrap_or(0)`
（与状态机语义配套）、`platform_guard` 用 `req.uri().path()`（StripPrefix 已去前缀，正确）、
缓存两档原子语义、报表三态解码、i18n 硬编码（0 处）、暗黑模式组件内浅色（在深色背景上，语义不变）、
composables 定时器（成对注册/清理，有在途闸）。

## 1 后端：同源部署敏感限流绕过（P0）

### 1.1 缺陷

`middleware/rate_limit.rs:321-326`（修复前）取 `oper_url` 时用
`MatchedPath::as_str()` **未归一化**。而 axum 的 `MatchedPath` 会保留 `nest` 前缀
（`/prod-api/system/user/profile/updatePwd`，见 `middleware/mod.rs:47-63`），`sys_rate_limit.route_pattern`
与敏感档位矩阵 `SENSITIVE_LIMIT_TIERS`（改密 / TOTP / AK 轮换等 56 条）全以**去前缀**模板登记。
精确匹配必然失败 ⇒ 静默回退 `*` 全局默认 ⇒ **同源部署下所有敏感严档失效**。

同一 layer 栈里 `permission.rs:65-76` 早已因同款缺陷（曾让 `/prod-api/*` 整体绕过 RBAC）修为
`.map(|p| normalize_api_prefix(p.as_str()))`，`oper_log.rs`、`observability/mod.rs` 亦然；
唯独 `rate_limit.rs` 的注释声称"用 MatchedPath 避免前缀失配"——前提恰好相反（`StripPrefix` 只剥
`req.uri().path()`，不剥 `MatchedPath`）。9 个既有单测无一覆盖前缀，缺口未被任何锁守住。

### 1.2 修法

提取为纯函数 `rate_limit_route_of(&Request) -> String`：`MatchedPath` 分支套 `normalize_api_prefix`；
回退分支保留 `req.uri().path().to_string()`（nest 子路由内已被 StripPrefix 去前缀，不再归一化）。
主流程 `let oper_url = rate_limit_route_of(&req)`。

### 1.3 判据

`rate_limit_route_key_normalizes_api_prefix` 取生产码视图：提取函数必须存在且函数体内含
`normalize_api_prefix(`、主流程必须由该函数派生 `oper_url`、且 `MatchedPath::as_str` 裸提取计数为 0。
归一化函数本身已有 `middleware/mod.rs` 单测覆盖三类前缀 + 同前缀不误剥离。

## 2 前端：手机号正则字面竖线（P1）

`UserFormDialog.vue:313` 与 `system/dept/index.vue:234` 写成
`/^1[3|4|5|6|7|8|9][0-9]\d{8}$/`——字符类 `[3|4|…]` 里的 `|` 是**字面竖线**，
`1|123456789`（11 字符）能通过校验。两处改为 `/^1[3-9]\d{9}$/`。

新增 `phonePattern.guard.test.ts`（3 例）：采集面自证（两表单正则都扫到）、字符类内不得含字面 `|`、
行为双向（合法号通过 / 含竖线伪号被拒）。

## 3 前端：10 个表单页回调式提交双投（P1）

### 3.1 缺陷

`formRef.validate((valid) => { ... submitLoading.value = true ... })` 形态——占闸发生在**异步回调**里，
回调执行前（异步校验器 / 主线程繁忙 / 回车连击）按钮的 `:loading` 仍是 false，挡不住第二次进入，
一次操作投递两次写请求。`busyGateOrder.guard.test.ts:83` 只认语法上的 `await` 关键字，
回调式异步边界结构上在面外，判绿——本仓反复出现的"守卫有面、形态在面外"缺陷族。

### 3.2 修法

10 个页面在函数体第一行（`validate` 之前）加同步闸 `if (GATE.value) return`：
`UserFormDialog` / `userInfo` / `resetPwd` / `dict/data` / `role/index` / `oauth/client` /
`monitor/job` / `register` / `patToken` / `report/SubReportSection`。
（另核实 `login.vue` 已有同步闸、`CodeTypeDialog`/`TreeNodeDialog` 占闸本就在 validate 之前、
`editTable` 已有同步闸——这些合规，未动。）

### 3.3 判据

新增 `submitGuard.guard.test.ts`（3 例）：采集面为模板里 `:loading`/`:disabled`/`v-loading` 的裸标识符
（与 busyGateOrder 同口径，不把 `totpRequired`/`revealVisible` 这类 UI 状态开关误当闸）；
对每个回调式 `validate((valid` 提取外层函数，若其模板闸在回调内被占、而 `validate` 之前无 `if (gate.value) return`
即判红。合成双向 + login.vue 正控 + 真实树全绿。

## 4 前端：会话超时警告框状态脱节（P2）

`useSessionTimeout.ts`：`warningShown` 同时表达"弹过警告"与"弹框正显示"，
`handleUserActivity` 在用户点警告框按钮（click 冒泡）时单方面清标志 ⇒ 框还在、标志已清 ⇒ 下一拍再弹（叠框）；
`handleLogout` 清定时器 + 登出 + 跳转，但从不 `ElMessageBox.close()` ⇒ MessageBox（append 到 body）在登录页残留。

修法：`handleUserActivity` 只更新 `lastActivity`，不再动 `warningShown`（警告框生死只由
`handleWarning` 的 resolve/reject 与 `handleLogout` 管，单一事实源）；`handleLogout` 显式 `ElMessageBox.close()`
并复位标志。既有 12 例 + 新增 2 例（到点登出关框 / 框开期间活动不叠框）共 14 例全过。

## 5 验证读数

（增量轮；全量断面仍为 b178 沿用的 b177 数字，下一次全量轮 b180）

**后端**：

| 判据 | 读数 |
|---|---|
| `cargo test --lib rate_limit` | **30 passed / 0 failed**（含新增 `rate_limit_route_key_normalizes_api_prefix` 与 6 条 `integration_tests::sys_rate_limit`；2320 filtered out） |
| `cargo clippy --lib -- -D warnings` | EXIT=0（0 warning） |

> 后端测试首次跑出 24/6：6 条集成测试全因 `integration_tests/mod.rs:465` 连测试 Redis 超时而 panic，
> 与产品改动无关。根因：`.env` 的 `REDIS_PASSWORD=stepby123` 而本机 WSL Redis 无密码。
> 启动 Redis 并 `CONFIG SET requirepass stepby123` 后重跑 → 30/30 全绿（含全部 6 条集成测试）。

**浏览器面（嵌入式 `:8080`，入口 `index-Dc1uqptX.js` / 166,623 字节，新产物预检"新鲜且与服务一致"）**：

| 判据 | 读数 |
|---|---|
| `--feature=9,15,21,23,29` 定向 | **65 / 65 通过 / 0 失败**（`_b179_e2e_targeted.log`） |
| 覆盖 | F9 字典表单、F15 注册、F21 部门/字典 CRUD、F23 用户/角色 CRUD、F29 字典 API——10 页表单同步闸改动的提交链路全跑通 |
| 控制台未分类错误 / 后端 ERROR-WARN / 点击落地失败 | 0 / 0 / 0 |

> 增量轮：main 166 功能、deep 98 模块、a11y、perf-budget 的全量断面仍是 b177 数字；
> 前端单测总数（2736）与后端 lib 总数（2347）本批未全量重跑，断面数字待 b180 统一刷新。

**前端**：

| 判据 | 读数 |
|---|---|
| 新增守卫（submitGuard / phonePattern） | 6 / 6 全过 |
| useSessionTimeout.test.ts | 14 / 14（原 12 + 新增 2） |
| 级联守卫 + 改动页既有测试（10 文件） | 57 / 57 全过 |
| `vue-tsc --noEmit` | EXIT=0（类型债基线 0 未抬） |
| `eslint`（15 改动文件 --max-warnings=0） | EXIT=0（修掉 1 处测试正则无用转义警告） |
| `prettier --check`（15 改动文件） | All matched files use Prettier code style! |

## 6 剩余挂账

- N-177-A / N-177-B 余项 / N-177-C / N-177-D / N-176-B / N-176-C：同 §0，按既定节奏或环境约束处理。
- 后端 oper_log 的 body 读失败折叠（`to_bytes` 失败 → 空体继续）与 b142 已修形态同构，但触发条件窄
  （>10MB 且 Content-Length 缺失/撒谎）且修复需改错误契约，本轮不贸然动，记为后续候选。

## 7 悬挂提交审计与终态

**提交前**（三仓只读，基线 `docs/optimization/dangling-audit-baseline.json`）：根仓 0 枚 /
stepby-axum 0 枚 / stepby-vue 3 枚（`4c3689d` / `b4cf85f` / `84e032f`，均在册）⇒ `✅ 无新增`。
**提交后**：子仓提交时连续两次 amend 改 commit message（消 commitlint body-max-line-length 警告），
连同 lint-staged 的 WIP 备份共留 3 枚不可达提交 `4fdfd5f` / `19934c8` / `1cb9808`——三者 `^{tree}`
与最终 `77e100a^{tree}` 逐字符相同（`a7e62a3c4634536b9072e5ab36579dbbcad6783a`）、diff 文件数 0
⇒ 纯 message 迭代 + 钩子备份，内容零缺失。合并归档进 `refs/archive/lint-staged-backups`
（新 tip `723617f`，父 = 旧 ref `51bba2a` + 3 枚），`--update-baseline` 登记 dispositions 与
archived 段（覆盖 122→123），复跑审计 `✅ 无新增不可达提交`。**不做任何不可逆清理**。

**三仓提交**：`stepby-axum bed8bbf`（限流前缀归一化）/ `stepby-vue 77e100a`（手机号正则 +
10 页提交防重入 + 会话超时叠框）/ 根仓本批（台账 + 悬挂基线 + 三仓指针）。

**终态核查**：三仓工作树洁净；悬挂审计 EXIT=0（3 枚在册、覆盖 123、无新增）。
