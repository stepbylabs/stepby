# 质量批次 b183 台账（2026-11-17）

轮次：**增量轮**（十轮节奏：b180 全量后 b181/b182/b183 增量，本轮只测变化面，不跑全量）。

立项：起点三仓有 b182 未收尾改动（vue 日期戳修复+守卫已改已验未提交）+ 4 路并行差异化只读深审
（后端并发/事务/租户、前端权限/UX/竞态、e2e 测试有效性、部署配置/门禁脚本）。对每条审计发现
**回代码取证**——举证失实、有 flake 风险、改动面大收益低的一律不落地并写明理由（§3）。
每项真实修复含级联影响点一并处理，禁止占位/TODO/mock。

## 0 起点核查（全部实测，非采信台账）

| 判据 | 读数 |
|---|---|
| 起点悬挂审计 `dangling_audit.py --json` | `red=[]`，根仓 0 / axum 0 / vue 3（均已定性登记） |
| 根仓树哈希 | `git write-tree` == `HEAD^{tree}` == `859e9319…` |
| axum `cargo check --lib` | 0 warning（2.79s） |
| vue `vue-tsc --noEmit` | EXIT=0 |
| 文档门禁 | `doc_baseline --gate` / `md_table_guard` / `n_ref_check` / `n_claim --selftest` / `dangling --selftest` 全绿 |
| 租户审计 `tenant-audit --full --gate` | PASS（566 文件 / 候选 8 / 差集 0） |

## 1 落地项：部署安全 P1 — CONFIG_ENC_KEY 占位值绕过 fail-closed

**【文件】** `stepby-axum/src/config/settings.rs`（validate_secrets + 新增 is_weak_secret）、
`stepby-axum/.env.example`、`stepby-axum/config/config.toml.example`。

**【触发】** `validate_secrets` 对 `jwt.secret` / `jwt.previous_secrets` 走弱模式 deny-list，
但对 `config_enc_key` / `config_enc_key_previous` **只查长度（≥32）**。`.env.example` 原占位值
`please-set-a-strong-random-key-at-least-32-chars-long` 长 53、不含任何弱模式 ⇒ 完整绕过校验。
`crypto.rs::seal_sensitive_value` 对非空 master_key 即启用 AES-256-GCM（PBKDF2 派生），于是该
**公开可查的占位串被当真密钥启用加密**——假安全（运营以为已加密）+ 离线可枚举（弱熵）。

**【立案复算】** `len=53, weak_hits=[], length≥32 ⇒ bypass=True`（实测确认，非推测）。

**【修复】** 抽取单一判据 `is_weak_secret(value)`（模块级函数），把 jwt 两通道与 config_enc 两通道
统一到同一份 deny-list；新增 `please-set` / `strong-random-key` 两个模式覆盖示例串；
`config_enc_key(_previous)` 非空时**先拒弱模式再验长度**。级联：
- `.env.example` 占位值改为 `CHANGE_ME_replace_with_openssl_rand_base64_48`（会被 deny-list 命中），
  注释说明"直接复制会被拒是刻意的 fail-closed"+ 生成命令；
- `config.toml.example` 同步移除"任意 ≥32 字符串"的误导措辞。
- 测试 `test_validate_secrets_rejects_weak_keys` 追加 4 组断言（占位串必须同时命中弱模式且长度达标、
  config_enc_key 占位被拒、PREVIOUS 占位被拒、真实随机密钥放行）。单一事实源避免"只给一把锁装闸"。

**【验证】** `cargo test --lib config::settings::tests::test_validate_secrets_rejects_weak_keys`：1/1 通过（含编译 4min）。

## 2 落地项：部署 P1 — config.toml.example 的 docs_enabled 模板矛盾

**【文件】** `stepby-axum/config/config.toml.example:108-110`。

**【触发】** 注释写"默认 false（生产 fail-closed）"，serde default 也是 `false`，但模板实值写
`docs_enabled = true`。`cp config.toml.example config.toml` 的生产部署直接暴露 Swagger UI/OpenAPI
JSON，与注释声明的安全姿态相反。

**【修复】** 模板实值改 `false`，与 serde 默认及注释三方一致；注释补充"模板取 false 的理由"（复制即安全，
开发需开启时显式改 true）。真实 `config.toml` 不受影响（本仓开发配置另有其值）。

## 3 落地项：前端写侧竞态 P1×2 + 只读竞态 P2×1（详情取数后发先至写错对象）

**【文件】** `stepby-vue/src/views/system/rateLimit/index.vue`、`src/views/system/dict/data.vue`、
`src/views/system/flow/index.vue`、`src/composables/latestRequest.guard.test.ts`（WIRED_TARGETS）。

**【触发】** 三个高频页的「修改/详情」入口 `handleUpdate`/`openDetail` 异步取详情后落地写状态
（`form.value` / `detail.value` + 打开弹窗），但**无并发守卫**：连点两行时先发响应后到，把 A 的
主键填进 B 的表单——rateLimit/dict 保存即**改错对象**（写侧事故），flow 显示错对象。
这与 b181 已修的 menu/user/job 是同族缺陷，但三页**不在 `WIRED_TARGETS` 承诺面白名单内**，
守卫恒绿（b181 台账自己记载的白名单盲区）。

**【方案取舍】** 考虑过"把白名单升级为自动派生所有 handleUpdate"——全仓大量 handleUpdate 多为
同步打开或无异步取数，自动派生会引入大量误报且需重构判据，风险高。沿用 b181 已验证的白名单范式
（承诺面显式登记 = 单一事实源），把三个写/展示事故面纳入，并新建独立 detailGuard（与各自列表
时间线分离，避免把在飞列表判过期）。

**【修复】** 三页各加 `detailGuard = createLatestGuard()`；`handleUpdate`/`openDetail` 入口
`invalidate()` + `begin()` 取票，落地块首行 `isCurrent(ticket)` 判票；新增/切换身份作废在飞详情。
`WIRED_TARGETS` 纳入三站点（承诺面 23→26 函数 / 14→17 文件）。守卫 ⑦/⑨ 逐函数判票 + 差异法活性锁住。

**【验证】** `vitest run latestRequest.guard.test.ts`：10/10 通过（承诺面 26 函数/17 文件，
含 3 新站点；差异法摘票/判票均被抓）；`vue-tsc --noEmit` EXIT=0；prettier 全合规。

## 4 落地项：e2e 测试隔离与落定判据（福哥长期关注点）

**【文件】** `stepby-vue/tests/e2e/deep-e2e.mjs`、`stepby-vue/tests/e2e/a11y-full.mjs`。

**【4.1 通知中心抽屉收起判据】** deep-e2e 的 `closeDrawer`/`closeDialog` 返回值在 40+ 调用点
被丢弃——"清理动作是否真的生效"从不判定。福哥长期明确要求"通知中心抽屉测试完必须真关、
不遮挡后续用例"。公告抽屉未收起会遮挡紧随其后的「阅读用户」行内按钮。**修复**：在通知中心
（M1，可 `--feature=1` 定向验证）把 `closeDrawer` 返回值判据化为一条真实 record
"公告详情抽屉已收起（无残留遮挡）"。其余 39+ 处保持（各有自身流程 + closeDialog 多重兜底
按钮点击→DOM click→Escape→轮询，且改 40+ 处面大易假红，增量轮不宜大改）。

**【4.2 a11y 落定判据】** `a11y-full.mjs::scanRoute` 的 `waitRenderSettled` 返回值被丢弃 ⇒ 页面
始终未落定（动态表格没渲染完）时仍照常 axe 扫描且"页面加载"记 PASS，控件可能压根没渲染 ⇒ 假绿。
**修复**：接住 `settle.settled` 并纳入 `pagePassed`，证据带 waitedMs/轮数；
登录处（login 函数）落定失败不改 loggedIn 判定（由 waitForURL 事实判）但打 WARNING 让
"证不了终态"可见（避免给首屏引导层跳过留静默失败）。

**【4.3 取舍核对：为何 settled 判红不会制造假红】** `pollToSettle` 的 `settled` 要求连续两拍
innerText 相同；有实时时钟/滚动公告的页面理论上会抖动。但 main.mjs 的 `visitPageRendered`
（:7354）早已用 `settled.settled` 判红并经过 b180 全量 1496 全绿——实证本仓页面在 150ms×2
窗口内稳定。a11y 采用同一判据是与正控对齐，不是新造尺度。若将来某页引入秒级抖动，main 与 a11y
会同时暴露，按真实缺陷处理，而非放宽判据（⑯(c)）。

**【验证】** `node --check` 两文件 OK；prettier 全合规；deep-e2e M1 定向 + a11y 单路由定向实测见 §5。

## 5 增量验证（只测变化面，全量按十轮节奏不跑）

| 判据 | 读数 |
|---|---|
| axum `cargo test --lib config::settings::tests::test_validate_secrets_rejects_weak_keys` | 1/1 通过（含首次编译 4min；占位串+PREVIOUS+放行四组断言全过） |
| axum `cargo build -j 4` | EXIT=0（新二进制含 b183 + b181 全部后端改动） |
| axum `cargo check --lib`（起点）/ `config_parity_scan --gate` | 0 warning / EXIT=0（docs_enabled 改 false 与 serde 默认三方一致、零漂移） |
| 前端守卫合跑 `latestRequest.guard + localDateStamp.guard + stepby.time` | 3 文件 / 50 例全过（承诺面 26 函数/17 文件，含 rateLimit/dict/data/flow 三新站点） |
| 前端 `vue-tsc --noEmit` / prettier / `node --check`（e2e 两文件） | EXIT=0 / 全合规 / EXIT=0 |
| 文档门禁 `doc_baseline --gate` / `md_table_guard` / `n_claim_check` / `doc_heading_guard` / `n_ref_check` / 两 selftest | 全绿（扫描 191 文件含新 b183 台账；N 项 0 未开工声明） |
| 租户审计 `tenant-audit --full --gate` | PASS（566 文件 / 候选 8 / 差集 0） |
| **deep-e2e M1 定向**（嵌入式 :8080，入口 `index-CjJVpQOA.js` / 166,623 字节） | **87 PASS / 0 FAIL / 1 SKIP**（101.3s；含新增"通知公告: 公告详情抽屉已收起（无残留遮挡）"判据 PASS、抽屉收起=true；失败请求 0 / 被吞异常 0 / 后端 ERROR-WARN 0 / 点击落地失败 0） |
| **a11y `--route=/system/user` 定向** | **10 PASS / 0 FAIL**（落定=true 164ms/2 拍，证明新 settled 判据执行且通过） |

环境插曲（非产品缺陷，如实登记）：① deep-e2e 首跑被"后端产物陈旧"预检拦下（exe 早于源码）——
按指引 cargo build + start-backend.mjs 重启后复跑全绿；② a11y 首跑因 Git Bash 把 `--route=/system/user`
路径转换成 `C:/.../system/user` 而失败——按台账既有配方加 `MSYS_NO_PATHCONV=1` 复跑全绿。
两次均为环境/工具层，产品代码零缺陷。

main/deep/a11y 全量断面仍属 b180（增量轮不刷新，十轮节奏下一次全量轮再跑）。

## 6 判定不落地的审计发现（逐条取证，写明理由）

### 6.1 后端审计 P2「数据集 SQL 模板缺租户谓词可跨租户」— 举证失实

- 审计称 `report_dataset_service.rs::preview_dataset` 执行 SQL 前无租户归属校验。
- 回代码取证：`preview_dataset` 有三层守卫——① `ensure_designer_read(operator_tid)` 能力位；
  ② 实体加载后 `ensure_access(m.tenant_id, operator_tid)`（走 `tenant_allowed` 单一事实源）归属校验；
  ③ SQL 模板 `validate_select_template` 白名单复验。数据集归属由**实体 owner** 决定，而非在 SQL
  模板内拼 tenant 谓词——这是正确设计。审计漏看了 479 行的 `ensure_access`。
- **判定**：不成立，不改代码。

### 6.2 e2e 审计 P2「F39 progressTriggered 算出后判定丢弃」— 设计取舍，非确定性假绿

- 回代码取证：`F39` 强判据（静态 start/done 调用存在）已充分；`progressTriggered` 靠
  MutationObserver 捕捉一闪而过的进度条 DOM，3s 超时抓不到会误红。detail 已带 `triggered=` 观测值。
- **判定**：若纳入 passed 会制造"每轮必红的判据最后只会被放宽"（铁律 ⑯(c)），与 b182 §2.3
  同类（断言强度取舍而非漏掉真实缺陷）。保留观测，不改判定。

### 6.3 e2e 审计「closeDrawer/closeDialog 全部 40+ 调用点返回值丢弃」— 面大收益低，局部落地

- 判定：全改 40+ 处面大、增量轮难全量验证、且部分点允许弹窗已关（改断言会假红）。
  按福哥明确关注点取通知中心一处落地（§4.1），其余保持（各有流程 + 原语多重兜底）。

## 7 剩余挂账

- N-177-D（MySQL/PG 实库，无环境，静态方言审计已覆盖）。
- tenant-audit 候选只减不报（P1，需台账登记机制配合，改动面较大，另批评估）。
- n_ref 同义 / heading 台账面 / md_table 分隔行（P2 已知 tradeoff）。
- e2e 其余 39+ 处清理返回值丢弃（§6.3，如需全局判据另批设计 harness 账本）。

## 8 悬挂提交审计与终态

**三仓提交**：
- axum `61d7d3b` — `security(config):` 密钥占位绕过 + docs_enabled 模板矛盾（3 文件）。
- vue `e345c69` — `fix(b182-b183):` 日期戳本地化 + 三页详情竞态 + e2e 判据（9 文件，含 b182 收尾）。
- 根仓 — 本台账 + b182 台账 §5 回填 + 两子模块指针 + 悬挂基线登记。

**悬挂审计**：
- 提交前（起点）`dangling_audit --json` `red=[]`（0/0/3，3 枚均已定性）。
- vue 提交时 lint-staged 留下 WIP 备份 `29a6919`：树哈希尺实测 `^{tree}=9c6b9b07…` 与最终
  `e345c69^{tree}` **逐字符相同**、`git diff --name-only 29a6919 e345c69` **空输出（0 文件）** ⇒
  钩子未改内容、9 文件改动 100% 落地。已用 `commit-tree` 以旧归档 tip `9f3a141` + 本枚为父生成
  `0db5db3`，`refs/archive/lint-staged-backups` 前移（覆盖 123→124 枚）。
- 基线 `dangling-audit-baseline.json`：`--update-baseline` 刷新 repos + 补 `29a6919` disposition
  （逐字符定性，含树哈希与归档 tip）。
- **终态**：`dangling_audit --json` `EXIT=0`、`red=[]`（根仓 0 / axum 0 / vue 3，与基线一致、无新增不可达提交）。

**终态核查**：提交后复跑守卫合跑（50/50）、文档门禁五把（全绿）、`config_parity --gate`（零漂移）、
`tenant-audit --full --gate`（PASS）、deep-e2e M1（87/0）、a11y /system/user（10/0）——均与提交前一致，
lint-staged 未改字节（树哈希尺已证）。全部错误与警告清零（axum cargo check/build/clippy 0 warning，
vue typecheck/eslint/prettier EXIT=0，浏览器面 console/后端 ERROR-WARN/点击落地失败全 0）。
