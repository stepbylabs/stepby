# 质量批次 b180 台账（2026-11-17）

> **b349 台账链登记**：**b181 无独立台账文件**——b181 的工作（守卫白名单盲区收口）已并入本台账（`quality-batch-183-2026-11-17.md:65` 的「b181 台账自己记载」应读作「b180（本文件）已记载」）；b227 为**跳号**（当日计划批次未立项即改期，无产出，于 b349 轮复核确认无未落地内容）。此后批次号必须连续或显式登记跳号。

轮次：**十轮全量轮**（十轮节奏到期：b170 全量后 b171–b179 九批增量，本批执行全量断面刷新）。
本批两件事：① 收口两笔排到全量轮的挂账（N-177-B 余项启动期 DB 图标对账、N-177-C 部署文档 NTP 约定）；
② 跑全量断面并刷新现行基线（main / deep / a11y / cw / actgate / operlog / backendlog / cargo / vitest /
eslint / prettier / vuetsc / 门禁电池）。

## 0 立项分析：挂账与方案取舍

| 项 | 分析 | 结论 |
|---|---|---|
| **N-177-B 余项**（启动期 DB 图标对账） | 静态守卫只覆盖"写进源码的种子/迁移"图标名；手工建菜单 / 直改库写入的未知名在源码里不存在，静态手段结构性够不着。运行时 SvgIcon 已回退到 `component` 兜底（不留空白），但数据面错误缺一个可观测落点。 | **本批落地**（见 §1） |
| **N-177-C**（跨副本时钟） | 回放孤儿回收陈旧判定用本地时钟，180s 余量吸收偏差；不做 NTP 在线校验是合理取舍（引入 DB CURRENT_TIMESTAMP 会在 MySQL/PG 带会话时区偏差，仓库静态锁明禁）。 | **只补运维约定**（见 §2），不改代码 |
| N-177-A（全量浏览器面） | 本批即全量轮 | **本批执行**（见 §4） |
| N-177-D（MySQL/PG 实库） | 无环境 | 不动 |
| N-176-B / N-176-C | 不变 | — |

### N-177-B 三方案取舍（为何选方案 B）

| 方案 | 做法 | 取舍 |
|---|---|---|
| A | 前端构建生成 icons-manifest.json → 后端 `include_str!` 嵌入 | 单一事实源，但引入"后端编译期依赖前端生成文件"的跨仓耦合——全新环境未构建前端即编译失败，且 `frontend-dist/` 是 gitignore 产物；代价大于收益，否决 |
| **B（采用）** | 后端 `menu.rs` 硬编码精灵图名快照 + 启动期 DB DISTINCT 对账；前端守卫把快照与 svg 目录**双向**对账防漂移 | 零新增生产文件、零跨仓编译耦合、可证伪；快照漂移由前端守卫立即判红（比后端静默漏检更早暴露） |
| C | 纯前端拉 DB 图标对账 | 前端拿不到全量 DB 图标（getRouters 只返回当前用户可见菜单），需新增后端 API = 碰后端，否决 |

**口径关键修正**：对账只针对 `menu_type IN ('C','M')`（页面/目录渲染图标），`F` 按钮行的 icon 不渲染、不纳入——与前端守卫口径一致。真实库实测：54 个 distinct icon 中 `delete`/`edit`/`list`/`message` 只出现在 F 行；73 个 C/M 行图标**全部命中**精灵图，全量对账在真实树上全绿（不误报）。

## 1 N-177-B 余项：启动期菜单图标对账

### 1.1 后端（stepby-axum `src/initialize/menu.rs` + `mod.rs`）

- `SPRITE_ICON_NAMES`：108 个精灵图名快照（事实源 = 前端 svg 目录文件名），前端守卫双向钉住。
- `unknown_menu_icons(db_icons: &[Option<String>]) -> Vec<String>`：纯函数，DB icon 集合 → 未知名（去重、字典序）；忽略空串 / `#` / NULL。
- `menu_icon_startup_audit(&db)`：走强类型 ORM `SysMenu::find().filter(del_flag='0').filter(menu_type IN ('C','M')).all(db)` 取行，`icon` 去重交给 Rust 侧 `BTreeSet`、占位/空值在纯函数里过滤（与前端守卫口径一致；三方言通用，不依赖 SQL `DISTINCT`）——**刻意不写裸 SQL `SELECT DISTINCT ... AND icon 非空非#`**，因为裸 SQL 的 `try_get` 会把解码失败折成默认值（全量首跑被 `raw_sql_decoding_must_not_fold_errors` 守卫抓到，见 §3）。调纯函数，未知名打结构化 `tracing::warn!(target="menu_icon_audit", unknown=?…)`，全绿打 `info!` 汇总；查询/解码失败随 `.all().await?` 上抛到 Err 分支只 WARN 不阻断。
- 调用点：`mod.rs` 在 `ensure_tenant_role_menu_governance` 之后（全部菜单兜底完成后）调用——顺序不变式：存量库后续兜底写入的图标必须在对账断面内。

### 1.2 前端守卫（`svgMenuIcons.guard.test.ts`）

- `spriteIconSnapshot()`：从后端 `menu.rs` 解析 `SPRITE_ICON_NAMES` 常量。
- 新增判据：快照与 svg 目录**双向集合相等** + 采集面下限（≥100）+ must-hit（`component`/`dashboard`/`peoples`）。新增/删 sprite 忘同步后端即红。

### 1.3 可证伪单测（后端 `menu_icon_audit_tests`，3 例）

- 快照采集面（≥100）+ must-hit + 无重复；
- 注入 `definitely-missing` / `ghost-icon-xyz` 被精确点名（格式完全合法，只有集合差能抓——证伪核心），重复去重、占位/NULL/合法名不进入；
- 全合法 → 空告警。

## 2 N-177-C：部署文档 NTP 约定（`deploy/README.md` §7.1）

新增"跨副本时钟同步"上线核对条目：所有副本接同一 NTP 源、偏差建议 <60s（远小于 180s 余量）；
180s = 600s 预算外的安全垫（吸收时钟偏差 + 收尾写库），非可调性能参数；时钟只可前校禁止大幅回拨
（未来时刻按"不陈旧"处理，不误杀）；上线用 `chronyc tracking` / `ntpq -p` 核对。

## 3 增量验证（本批改动）与全量首跑抓错修复

**增量（本批改动面）**：

| 判据 | 读数 |
|---|---|
| 后端 `menu_icon_audit` 单测 | 3 / 3 全过 |
| 前端 `svgMenuIcons.guard.test.ts`（含新增双向对账） | 8 / 8 全过 |
| `cargo check --lib` / `cargo clippy --lib -D warnings` | EXIT=0 / EXIT=0（0 warning） |
| 前端 prettier / eslint / vue-tsc（改动文件） | 全绿 |

**全量首跑抓到一处我引入的缺陷，已当场根修**（全量轮价值实证）：

`cargo test --lib` 全量首跑 **2351 passed / 1 failed**，失败是全仓守卫
`handler::api_contract_guard::raw_sql_decoding_must_not_fold_errors` 抓到
`menu.rs` 初版对账入口用 `.try_get_by_index::<Option<String>>(0).ok()` 的 `filter_map`
把解码失败**静默折叠丢弃**——正是本仓明令禁止的"裸 SQL 读失败折成默认值"形态。
增量定向测试因不跑这个全仓守卫而漏过，全量暴露。根修：对账入口改用**强类型 ORM**
（`SysMenu::find().filter(...).all(db)`，Model 自带 `icon`/`menu_type`），解码失败随
`.all().await?` 上抛到 Err 分支的 WARN 不阻断，从结构上消除折叠点（不靠登记豁免）。
复跑：折叠守卫 1/1 + 对账单测 3/3 全绿，libtest 全量复跑见 §4。

**浏览器全量首跑又抓出一笔预存测试缺陷**（与本批产品改动无关，但全量轮一并修）：

`main` 全量首跑 1495 PASS / 1 FAIL，唯一 FAIL 是 F114 ③"UI 错误反馈呈现"稳定红
（定向复跑仍红，排除瞬态）。根因：HTTP 调试器组件渲染的是 `<el-alert type="error">`，
Element Plus 2.14 的实类名是 `.el-alert--error`；而 F114 断言只找 `.el-alert--danger`
（同文件功能 32636 处已用正确类名）——产品告警明明渲染了，断言按一个 EP 不产出的类名采样，
**稳定假红**。修法：`tests/e2e/main.mjs` 的 F114 选择器补上 `.el-alert--error`（旧 danger
两名兼容保留），加注释说明。复验 F114 定向 **4/4 全过（alert=true）**、actsynth 证据窗守卫
PASS。r2 全量整跑（刷 clickfail 数据集 + 取修复后权威数字）见 §4.2。

**a11y 全站首跑又抓出一笔预存样式缺陷**：`/system/menu` 页错误监控角标
`span.error-monitor-badge`（b177 引入）`font-size: 10px`，被"正文文本字号≥12px"规则判违规
（709/1）。修法：`ErrorMonitor/index.vue` 角标字号 10px → **12px**（仍落在 16px 高/min-width
16px 圆形角标内，布局不变、可读性提升），不放宽判据、不豁免。因涉及前端样式，重建嵌入式
产物后定向复验 a11y（见 §4.2）。

## 4 全量断面（b180 权威读数）

全量起点 UTC `2026-11-17T03:42:04Z`（operlog / backendlog 口径闸窗口起点）。

### 4.1 静态面全量

| 判据 | 读数 |
|---|---|
| `cargo test --lib` | **2352 passed / 0 failed / 1 ignored**（首跑 2351/1 抓到折叠缺陷，根修后复跑全绿） |
| `cargo clippy --lib -- -D warnings` | EXIT=0（0 warning） |
| `npx vitest run` | **279 文件 / 2752 例全过**（b179 增量断面 277 文件/2736 例 → 全量口径刷新） |
| `npx eslint . --max-warnings=0` | EXIT=0（全仓） |
| `npx prettier --check .` | All matched files use Prettier code style!（全仓） |
| `vue-tsc --noEmit` | EXIT=0（类型债基线 0） |

### 4.2 浏览器全量（嵌入式 `:8080`，入口 `index-DzZw3cYY.js` / 166,623 字节，产物预检新鲜且与服务一致）

| 判据 | 读数 |
|---|---|
| `main.mjs --headless` 全量 r2（权威） | **1496 PASS / 0 FAIL / 18 SKIP**，EXIT=0（`_b180_main_full_r2.log`） |
| 首跑 r1 | 1495 PASS / 1 FAIL / 18 SKIP；唯一 FAIL = F114 ③ 选择器笔误（见 §3），修复后 r2 转绿，数字 +1 闭合 |
| 启动期对账自证 | `INFO menu_icon_audit: scanned=73 sprite_count=108 ...全部在精灵图里`（真实库 C/M 全绿） |
| deep 98 模块 | **✅ 1440 / ❌ 0**，EXIT=0，98/98 模块全过（`_b180_deep_full.log`，2827s） |
| a11y 全站 | **710 PASS / 0 FAIL / 710 records（71 路由）**，EXIT=0（`_b180_a11y_full_r2.log`，最终产物 index-CfWqTW5d.js）；首跑 709/1 = 角标字号缺陷，修后 r2 转绿 |
| collect-warnings 全站 | **0/71 路由有信号**（9 类信号全 0），EXIT=0（`_b180_cw_full.log`） |
| 新产物冒烟 e2e（F1/F52/F114，index-CfWqTW5d.js） | **26/26 通过 / 0 失败**，EXIT=0（`_b180_smoke_newbuild.log`，产物预检新鲜） |
| actgate 口径闸（b180 增量动作面） | **EXIT=0**：463 动作 / 覆盖 462（99.8% ≥ 基线 99.8%）/ 点击证据 395（85.3%）/ backlog 42→42 / stateLocked 26→26 / 逐页明细与基线一致（`_b180_actgate.log`） |
| operlog 口径闸（`--since=03:57Z --until=06:40Z` main+deep 合并窗口） | **EXIT=0**：窗口内操作 1159 条 / 失败未登记 0 / 允许表未命中 0（允许表 89 条，1 条条件型豁免生产者仍在）（`_b180_operlog_gate.log`） |
| backendlog 口径闸（同合并窗口，纯轮转日志 `logs/app.log.2026-11-17`） | **EXIT=0**：窗口内 3594 条 / 未登记 0 / 非 tracing 0 / 未命中 0（允许表 25 条，4 条条件型豁免生产者仍在）（本批收口实跑） |

> **产物字节说明**：main r2（1496/0）与 deep（1440/0）跑在入口 `index-DzZw3cYY.js`；
> a11y 首跑发现角标字号缺陷后改了一行 CSS，重建产物为 `index-CfWqTW5d.js`（唯一差异 = 角标
> font-size 10px→12px，无 DOM/类名/交互变化）。a11y 全站在最终产物上复跑 710/0；main/deep
> 断言不涉及该装饰角标，另跑新产物冒烟 e2e 证明链路一致（见下）。

> **口径闸窗口与日志源教训（收口复跑实证）**：operlog / backendlog 的 `--since` 必须取
> **main 全量起点**（`03:57Z`，main+deep 合并窗口），不能取 deep 段的 `05:23Z` 自证窗口——
> 负路径用例分布在 main（F25 头像/F143 totp/备份越权）与 deep（M 系越权）两段，只取 deep
> 会把 main 系负路径切在窗外，登记条目误报"未命中须撤销"（b170 §5 立案、b150 先例）。
> backendlog 另有一层日志源口径：必须用后端**按日轮转的纯 tracing 日志**
> `stepby-axum/logs/app.log.2026-11-17`，不能用 `cargo run` 重定向的 stdout 日志
> （`_b180_backend_run.log` 头部混入了 `Compiling/Finished/Running` 三行非 tracing 编译噪声，
> 虽未登记 0/未命中 0 仍被"非 tracing 行 3"判红）。两处都不是产品缺陷，是选错判定输入；
> 换对窗口与日志源后两闸真实转绿，**没有手改数据集或放宽判据**。

> clickfail 数据集 r2 仍有 1 条（"链完整性校验"按钮被 el-message-box 遮挡 3s，`unrecovered=0`
> 未影响判定）——交门禁电池 clickfail 把按形状定性，不手改数据集（手改 = 伪造证据，b170 §6.1 定案）。

## 5 剩余挂账

- N-177-D（MySQL/PG 实库，无环境）；N-176-B / N-176-C（不变）。
- ~~后端 oper_log body 读失败折叠（触发窄、改契约），维持后续候选。~~ **b181 收口**：
  "改契约"是误判——b142 `outbound_error_body::unreadable_sentinel` 已提供零成本范式，
  日志字段哨兵化不碰 HTTP 错误契约；见 §7.4。

## 6 悬挂提交审计与终态

**提交前**（三仓只读，基线 `docs/optimization/dangling-audit-baseline.json`）：根仓 0 枚 /
stepby-axum 0 枚 / stepby-vue 3 枚（`4c3689d` / `b4cf85f` / `84e032f`，均在册、归档覆盖 123）
⇒ `✅ 无新增不可达提交`。**提交后**：待子仓提交后复跑；若 lint-staged 留 WIP 备份，
按树哈希尺定性 + 归档 + 登记，不做不可逆清理。

**本批收口动作（提交前已落地）**：
- A1 台账 §1.1 口径修正：原文写"裸 SQL `SELECT DISTINCT ... icon 非空非#`"，与实现
  （强类型 ORM + Rust 侧 BTreeSet 去重/过滤）不符且暗示了被守卫明禁的裸 SQL 形态；
  已改为与代码一致的描述，并记明全量首跑抓到的解码折叠根修（§3）。**纯文档，不动代码/绿线**。
- 三个口径闸全部实跑转绿（读数见 §4.2）：actgate 99.8% / operlog 1159 操作失败未登记 0 /
  backendlog 3594 条未登记 0，均 EXIT=0；backendlog 的窗口+日志源口径教训已固化在 §4.2 注。

**三仓提交（b180 收尾 + b181 增量，已落地）**：
- stepby-axum `6174f05` — 回放双计根修 / SSO 解码留痕 / oper_log 读失败哨兵 / b180 菜单图标对账。
- stepby-vue `1ec5946` — 三页详情竞态 / dataRule 解绑 / b180 图标守卫与 F114/a11y 修复。
- 根仓 `6fec924` — b180 全量台账定稿 + 三仓指针 + b181 门禁断面回填；`cc78a75` — 悬挂基线登记。

**终态核查（已补记）**：悬挂审计 `--json` EXIT=0（根仓 0 / axum 0 / vue 3，与基线一致、无新增不可达提交）；
提交后 vue lint-staged 留 1 枚 WIP 备份 `fc145f4`，按树哈希尺定性（`^{tree}=bea78af` 与 `1ec5946^{tree}`
逐字符相同、diff 空输出）+ 并入 `refs/archive/lint-staged-backups`（`9f3a141` 包装）+ dispositions 证据 +
archived 并集 123→124，未做不可逆清理；三仓工作树洁净（仅 `_b180_fullrun_start.txt` 哨兵按惯例不入库）；
三仓 commit message 无 >200 字符行。


## 7 b181 增量轮：三路深审驱动的七项修复（每项含级联影响点）

本批为 b180 全量轮后的**增量轮**（十轮节奏：全量仅 b180 跑，本轮只测变化面）。立项前并行三路只读
深审（后端 axum / 前端 vue / 门禁脚本与挂账判活），逐条取证核实（不只信 agent 自述）后落地七项。
已覆盖面 b177–b180（回放补偿/限流前缀/图标对账/SvgIcon/logtail/IconSelect/手机号正则/表单防重入/
会话叠框/F114/a11y 角标）不重复。

### 7.1 前端 P1×3：三个高频管理页「修改」详情取数竞态（写侧错对象）

**盲区成因**：守卫 `latestRequest.guard.test.ts` 的规则 D 用手工 `WIRED_TARGETS` 承诺面，
三个页面的 `handleUpdate` 不在名单内 ⇒ 守卫恒绿。三处落地处写主键/角色/岗位/任务目标，
`open` 在 `.then` 里才置位 ⇒ 弹窗未开时表格仍可点，连点两行必并发，先发后到把 A 填进 B。

- `views/system/menu/index.vue::handleUpdate`（原 :609）：`getMenu` 后写 `form.value`（含 menuId）。
- `views/system/user/index.vue::handleUpdate`（原 :1094）：`getUser` 后写 `editUser`（主键/角色/岗位/scim）。
- `views/monitor/job/index.vue::handleUpdate`（原 :554）：`getJob` 后写 `form.value`（含 jobId/invokeTarget，
  执行即错任务）。

**修复**：三页各建独立 `detailGuard = createLatestGuard()`（与列表时间线分离，避免把在飞列表判过期），
入口 `invalidate()` + `begin()` 取票，`.then` 落地块首行 `isCurrent(ticket)` 判票；
`WIRED_TARGETS` 纳入三站点（承诺面函数 20→23、文件 11→14）。守卫 ⑦/⑨ 逐函数判票 + 差异法活性锁住。

### 7.2 前端 P2：数据规则空选解绑失效（空集 vs 未提供二义性）

`views/system/dataRule/index.vue::submitRule`（原 :289）`roleIds: form.roleIds.length > 0 ? form.roleIds : undefined`：
编辑后取消全选（空集）被折成 `undefined`，后端 `data_rule_service.rs:248` 是 `if let Some(role_ids)`，
`None` 跳过全量覆盖 ⇒ 旧绑定残留，用户以为已解绑实际未解绑。改为始终发 `form.roleIds`（`Some([])`
触发 `delete_many` 清空 = 正确解绑）。新增守卫 `dataRulePayload.guard.test.ts`（3 例）：
真实树载荷须为完整选择集 + 合成双向 + 差异法活性。

### 7.3 后端 P2：SSO 授权边界 JSON 解码失败静默折叠

`sso_service.rs` 授权判定用 `serde_json::from_str(...).unwrap_or_default()`：库里 JSON 损坏（手工改库/迁移异常）
折成空集合，与"没配"逐字节同形且零日志，授权整体失效时运维无从归因。两把现成判据（`folds_errors_into_defaults`
要求 `.await`、`raw_sql_decoding_must_not_fold_errors` 只判 `.try_get`）在结构上均打不中同步解码。

**修复**：新增 `decode_authz_list(raw, field, client_id)`，Err 打带 client_id+字段名的 `WARN`，
保持 fail-closed 返回空（不改拒绝语义）。覆盖全部 8 处授权判定解码（原审计 7 处 + 本轮顺带发现
`client_redirect_uris` 的 post_logout 白名单 1 处）；VO 展示 4 处（`list_user_grants`/`client_to_vo`）
保持折空（不改判定），按带理由的展示豁免区处理。守卫 `authz_boundary_decoding_never_folds_errors_silently`
用纯函数 `silent_fold_violations` 扫生产码视图：豁免区外裸解码逐处点名 + 合成双向 + 展示区不误报。

### 7.4 后端 P0（挂账判活）：oper_log body 读失败折叠用 b142 哨兵

`oper_log.rs` 请求体(:253)/响应体(:352) `to_bytes` 失败落 `Default::default()` 空字节，日志字段
`oper_param`/`json_result` 与"读成功但为空"同形。台账长期以"触发窄、改契约"维持候选——**误判**：
b142 `outbound_error_body::unreadable_sentinel(&e)` 已提供零成本范式，日志字段哨兵化不碰 HTTP 错误契约。

**修复**：两处 Err 分支把原因带进 `read_err`/`resp_read_err`（转发体仍为空，契约不变），
日志字段失败时落 `unreadable_sentinel(err)`（带原因的非空文本）、成功时走原 sanitize。
守卫 `body_read_failure_is_a_distinct_sentinel_not_empty_log_field` 钉两处 `to_bytes` 各有
`Some(e.to_string())` + 两字段 match 分支含哨兵 + 合成双向。

### 7.5 后端 P2：回放出站双计 + 幽灵出站（唯一真相收敛）

`execute_steps` 的 `OutboundGuard::start("recording_replay")` 在 Drop 无条件记一条（ok/error 二值），
`run_one` 的 `req.send()` 后又显式记一条（ok/error/timeout 三值）⇒ 真实出站双计、超时被记成
timeout+error 两条、未出网就失败的步骤被 Guard 记成 error 幽灵出站。

**取舍**：删 Guard（而非删显式记录）——唯一真相点是 send 后（三态准确、未出网不记）。
级联影响点：① 删 `execute_steps` 的 Guard + `succeeded()` + 顶层 import；② 守卫登记
`outbound_metrics_guard.rs` 的 recording_replay 条目从 `execute_steps::OutboundGuard` 改为
`run_one::ThisFn(record_outbound("recording_replay")`；③ 两处过时注释（1210/1872）改口径。
新守卫 `replay_outbound_is_recorded_once_at_send_not_by_a_guard` 钉主记录恰好 2 处（Ok/Err 两分支）、
无同名 Guard、合成双向。

### 7.6 门禁 P0：b180 断面回填 + docnum 三方一致假绿

`current-baselines.json`/`AGENTS.md`/`TESTING.md` 三方一致停在 b177 断面
（backend lib 2347 / vitest 277-2736），而 b180 §4 权威读数是 **2352 / 279-2752**——
内部一致性成立 ⇒ 门禁打绿，但与最新全量轮台账不符（采了不判）。
**修复**：三方同步回填三值 + source 追加 b180 段 + generatedAt 更新；`main.checks=1412`（断言数口径）
与台账 1496（PASS 用例口径）不同，已在 source 注明不判漂移。`doc_baseline_check --gate` 复跑全绿。

### 7.7 门禁 P1/P2：n_claim 候选措辞 + dangling 仓集合闸

- `n_claim_check.py`：`OPEN_MARKERS` 原只认 5 个措辞，台账"维持后续候选/记为后续候选"全漏采；
  纳入 4 个候选措辞（QUOTED_RES/BACKTICK_RES 自动派生排除式），selftest 加 S11/S11b 双向（16 条全过）。
- `dangling_audit.py`：`audit()` 原只判"当前仓不在基线"，不判反向"基线仓不在扫描面"；
  加形状闸 `set(baseline.repos)==set(REPOS)`，selftest 加缺仓/多仓两条双向（45 条全过）。
  当前三仓悬挂 0/0/3 与基线一致。

### 7.8 增量验证（只测变化面，全量按十轮节奏不跑）

| 判据 | 读数 |
|---|---|
| 后端 `cargo clippy --lib -- -D warnings` | EXIT=0（0 warning，含删除的 OutboundGuard import 无残留） |
| 后端 SSO 解码守卫 / oper_log 哨兵守卫 / 回放出站守卫（3 例合跑） | 3 / 3 全过 |
| 后端 outbound 登记守卫（11 例，含录制站点构造点双向对账） | 11 / 11 全过 |
| 后端受影响模块完整测试（sso_service / oper_log / op_recording_replay） | 25/25 / 41/41 / 23/23 全过 |
| 前端 vitest（latestRequest+dataRule 两守卫+页面） | 3 文件 / 17 例全过 |
| 前端 `vue-tsc --noEmit` / eslint / prettier（改动面） | EXIT=0 / EXIT=0 / All matched files use Prettier code style |
| `doc_baseline_check --gate` / `n_claim_check --selftest` / `dangling_audit --selftest` | 全绿 / 16 条 / 45 条 |

### 7.9 剩余挂账

- N-177-D（MySQL/PG 实库，无环境，静态方言审计已覆盖）；tenant-audit 候选只减不报（P1，需台账登记
  机制配合，本轮未动）；n_ref 同义 / heading 台账面 / md_table 分隔行（P2 已知 tradeoff）。
