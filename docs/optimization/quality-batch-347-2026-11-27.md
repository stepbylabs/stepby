# 质量批次 b347（2026-11-27）— 邮箱占用收口 + OAuth 建号进闸 + TOTP 原子认领 + 前端守卫面补盲

> 轮次定位：**全量轮**（b337 全量 → b338–b346 九轮变化面 → 本轮按"每十轮一次全量"恢复全量；且本轮落地的是横切全部建号路径的占用谓词与种子数据，变化面不足以覆盖）。
> 起点：根仓 `4889e97` / axum `4229079` / vue `68e233d`，三仓干净、gitlink 一致、悬挂 `red=[]`（根仓 3 枚 + vue 若干均在基线内，无新增）。

## 〇、深审与裁决

四路只读深审（后端可靠性 / 前端 UX / 安全专项 / 工程卫生）并行，候选**逐条回码**到 `file:line` 后才进裁决。安全专项本轮 **0 上报**（11 个方向全部确认已有有效防护：路径穿越、SSRF 双尺度校验、注入白名单、认证撤销、上传 magic bytes、日志脱敏、CORS 白名单、v-html DOMPurify、CSRF header-only、限流三面、argon2/JWT/双 key 轮换）。

| 路线 | 候选 | 裁决 |
|---|---|---|
| 后端 | `update_profile` 无条件 Set email；email 无唯一索引、OAuth 建号以 `find_by_email` 判冲突 ⇒ 自助资料页即可蹲占邮箱并**永久阻断该邮箱的 OAuth 自动建号**（用户不可自修复） | **成立并落地**（B1，连带 add_user / edit_user / SCIM create+PUT+PATCH 五面 + 种子数据 + 23 处测试夹具） |
| 后端 | OAuth 自动建号 `find_available_username` 在 RBAC 闸外；且 `sys_oauth_user(provider, provider_user_id)` **无唯一索引**，caller 的"绑定不存在"检查对并发放行 ⇒ 双回调可建出**两个账号**（比撞唯一索引 500 更糟） | **成立并落地**（B2，闸内三检：绑定重查 + 邮箱重查 + 用户名生成） |
| 后端 | TOTP verify 的"已启用检查"与 `set_ex` 写入之间无互斥：并发 verify 双写 enabled，生效 secret 取决于写序，"已启用不可重复绑定"承诺在并发窗口内失效 | **成立并落地**（B3，`set_nx_ex` 原子认领） |
| 后端 | `HttpDebugDto` 完全无界：url/body/headers/单头 name+value 无长度条数上限，10MB body + 数万头整段转发（闸 permits=2 挡不住单请求自重） | **成立并落地**（B4，precheck 单点硬上限，全部调用方自动继承） |
| 前端 | HeaderNotice 详情抽屉 `fetchDetail` 无代次守卫（b344 同族残留）；守卫采集面只 walk `views/`，`layout/components` 是盲区 | **成立并落地**（F1，抽屉三段判票 + 新形状锁） |
| 前端 | TenantDomainPanel `formatTime` 用 `replace('T',' ')` 不转时区（UTC 墙钟直出，与租户列表页差 8 小时）；HeaderNotice 列表+详情裸渲染 ISO 串 | **成立并落地**（F2+F3，统一 `parseTime`） |
| 前端 | TaskProgress / CookieConsent / OpRecordingIndicator 三个全局悬浮件 z-index 硬编码（2000/2000/2500 恰压 EP 弹层基线），被任意后开对话框整体压住 | **成立并落地**（F4，useZIndex **显示时取号**，后显示者在上） |
| 前端 | i18n 位置插值残留：tenant/scimGroup 命名空间 12 处 `t('k', [x])` + 双语言 13 键 `{0}/{1}`——"活着的违规面"，任一处改命名传参即整键渲染裸 `{0}` | **成立并落地**（F5，整簇迁命名参数 + 禁新增形状锁） |
| 工程 | `stepby-axum/_start_server.py`（一次性会话启动器）被跟踪入库——根仓 `/_*.py` 纪律的子仓缺口 | **成立并落地**（G1，正名迁 `scripts/start_server.py`：门禁覆盖保留、路径派生兼容、SCOPE_FILES 收空） |
| 工程 | `stepby-vue/probe-v4-final.png`（111KB 探针截图）被跟踪，全仓零引用 | **成立并落地**（G2，git rm + `/probe*.png` ignore） |
| 工程 | `config.toml`（本地件）注释"auto（默认）"与"[收尾十三] 默认 local"两个"默认"未区分 serde 缺省与模板出厂姿态 | **成立并落地**（G4，措辞消歧；`config.toml.example` 核查后本已清晰，不动） |
| 工程 | 三仓工作区约 800+ 跑批残留（`_b*` log/stdout/json、`_tmp_*`、`dump.rdb`） | **不立项（清理）**：全部被 ignore 覆盖、未入库；属台账证据链与本机 Redis 持久化态，动用户盘面风险大于收益，只在 §二 记录 |
| 工程 | Cargo 依赖树多版本共存（base64 ×3、digest ×2 等传递依赖） | **不立项**：`cargo metadata --locked` 通过、无 CVE 信号；升级持有旧版的直接依赖时自然收敛 |
| 前端 | TagsView ContextMenu(3000) / RecordingCommandMenu(3100) / Tour(9999) 硬编码 z-index | **不立项（豁免登记）**：三者是页面局部弹层/引导层，层序是**设计意图**（引导必须压一切、右键菜单压页面内卡片），不属"全局悬浮件"面；F4 的三件是 layout 级常驻悬浮件 |

## 一、落地项

### B1（P0）邮箱占用收口——五面写口 + 种子数据 + 夹具连锁

`sys_user.email` 无唯一索引，"邮箱是否被占"的唯一事实源是 `find_by_email`（**全局、含软删行**——OAuth 自动建号 `auto_create_and_bind` 以它判 `email_conflict`）。改造前 `update_profile` 无条件 `Set` email，自助资料页即可把邮箱改成他人/第三方账号的邮箱：此后携带该邮箱的第三方身份登录永远 400 `email_conflict`，受影响者界面上无从得知是哪条本地记录占用了邮箱，**无法自修复**；同时两个本地账号共享邮箱污染一切"按邮箱找人"语义。

**修法**：`sys_user_service::ensure_email_available(email, except_user_id)`（谓词与 OAuth 受害读侧同源——铁律"读侧写侧共用同一谓词"），五面写口全部接线：

| 写入口 | except | 位置 |
|---|---|---|
| `add_user` | None | RBAC 闸内（用户名查重之后，b346 同位） |
| `edit_user` | 目标用户 | RBAC 闸内 |
| `update_profile` | 本人 | 既有取数后 |
| SCIM `create` | 0 | userName 唯一性检查之后（`ensure_email_available`，409 同族语义） |
| SCIM `PUT` / `PATCH`（`emails` path 与无 path 两分支） | 目标用户 | 写 `am.email` 之前 |

**连锁（同类横向检索的实证收获）**：
- **种子数据**（`m20250711_000001_init.rs`）：admin(id=1) 与 stepby(id=2) 共用 `stepby@tzkj.net`——`find_by_email().one()` 命中行不确定，admin 自助改邮箱是否放行取决于行序；且该邮箱对 OAuth 是双重占用。stepby 改 `stepby2@tzkj.net`（fresh 库即生效；既有库不回改——一次性迁移不可重放，存量重复属数据治理不属本迁移）。
- **测试夹具 23 处**（13 文件）：夹具沿用种子邮箱建号，全量轮当场被新判据拦截（`test_scim_deprovision_revokes_existing_sessions` 红）——这正是判据要拦的形态在夹具里的同族。全部改为 userName 派生唯一邮箱（`{userName}@stepby.test` / 变量型 `format!("{name}@stepby.test")`）；`sys_menu_dept.rs` 的 email 是 `sys_dept.email`（不同表不同判据）与 `sys_user.rs` admin 自改 profile（except=self）保持原样；`sys_user_extra.rs` 导入模板样例同源派生。

**守卫**（3 个可证伪测试 + 变异实证）：
- `test_email_occupancy_rejected_on_add_and_profile`：①add_user 带种子 admin 邮箱 → 400；②stepby 改成 admin 邮箱 → 400、改回自己 → 200（except=self 放行）。
- `test_scim_email_occupancy_rejected`：create 占用 → 409；独立夹具 PUT 改成他人邮箱 → 409。
- `test_http_debug_rejects_oversized_input`（见 B4）。
- **变异实证**：移除 `update_profile` 的占用校验调用 → 上述用例精确转红 → 还原转绿。

### B2（P1）OAuth 自动建号闸内三检——修掉"重复账号"竞态

caller `oauth_callback` 的「绑定不存在 → auto_create」是闸外 check-then-act；`sys_oauth_user` 只有 `idx_oauth_user_user_id` 普通索引，`(provider, provider_user_id)` 无唯一约束。两个并发回调（第三方登录页双击/重试）都通过检查后：原实现各自闸外跑 `find_available_username` 拿同一候选 → 后者事务撞 `uk_sys_user_name` 折 500；仅把用户名查重搬进闸内反而**更糟**（后到者挑新后缀、两路都建号成功 = 同一第三方身份两个账号）。

**修法**：`auto_create_and_bind` 内闸覆盖范围扩为「绑定重查 → 邮箱占用重查 → 用户名生成 → 解析默认角色 → 插入用户 → 写绑定 → 提交」：
1. **绑定重查**（权威）：并发对手刚建完号 → 本回调 400 `auto_create_conflict`（新 i18n 键，重试即走正常登录路径）；
2. **邮箱占用重查**（权威）：闸外保留预检（提前失败），闸内以同谓词重判（b346"提前失败 + 闸内权威"双检同构）；
3. **用户名生成进闸**：并发下闸内重查自动挑新后缀，不再白付事务撞索引。

Argon2 留在闸外（同 add_user b346 取舍：不让全局闸串行化 CPU 密集活）。`rbac_binding_integrity` 形状锁对 `auto_create_and_bind` 的「acquire_rbac_bind + transaction 双判据」核查后仍成立。

### B3（P2）TOTP verify 原子认领

`totp_handler::verify` 第 2 步读 `totp:enabled:{uid}` 判未启用、第 5 步 `set_ex` 写入，中间无互斥。改 `set_nx_ex` 原子认领："未启用才允许写入"成为同一个原子决定——认领失败 ⇒ 并发对手已启用 ⇒ 与第 2 步同口径返回 `already_enabled`（重试走 status 查询确认，无双写歧义）。`SharedStore::set_nx_ex` 既有 trait 方法（write_guard 同源），local/redis 两档语义一致。

### B4（P2）http-debug 入参硬上限

`HttpDebugDto` 是 transient 调试请求（不落库），不走 garde/ValidatedJson；校验单点在 `precheck`（b145 抽取的初衷就是"校验只有一份实现"），处理器与 service 全部调用方自动继承。新增：url ≤ 2048B、headers ≤ 32 条、单头 name ≤ 256B / value ≤ 4096B、body ≤ 1MiB（与出站响应 `MAX_BODY_BYTES` 同源）。全部检查在占闸（permits=2）与出网之前——超大输入根本不该消耗调试并发。

### F1（P1）通知抽屉取数代次 + layout 守卫面补盲

`HeaderNotice/DetailView.vue::fetchDetail` 裸写 `getNotice(id).then(res => detail.value = ...)`：慢网下点公告 A（慢）再点 B（快），B 先渲染、A 的响应后到覆盖 `detail.value`——抽屉显示 A 用户以为在读 B。接 `createLatestGuard` 三段判票（then/catch/finally 各判一次，b344 用户详情抽屉同款）；`open()` 换身份（含 preset 直显路径）一律 `invalidate()`。

**形状锁**（新文件 `src/layout/components/detailFetchGuard.test.ts`，4 例）：`layout/components` 下凡 import `@/api/` 且有异步取数形状（`.then(` / `await get|list|query|fetch[A-Z]`）的组件必须出现 `createLatestGuard(`。三条腿：真实树 0 违规（普查 20 个 .vue：TagsView/Navbar/HeaderNotice 的 `.then(` 均为登出/router/通知授权等非取数 promise，不进判据）+ b347 修复文件必在面内 + 合成双向（坏形状红 / 已接守卫不误报 / 非 @/api 的 promise 不误报）。

### F2+F3（P2）时间渲染统一 parseTime

- `TenantDomainPanel.vue`：删本地 `formatTime`（`replace('T',' ')` 不转时区），两列改 `parseTime`，与租户列表页同口径。
- `HeaderNotice/index.vue:77` 铃铛下拉与 `DetailView.vue:50` 详情：裸渲染 ISO 串改 `parseTime`（下拉用 `'{y}-{m}-{d}'` 短格式防固定宽溢出）。

### F4（P2）全局悬浮件 z-index 走 EP 弹层池

TaskProgress(2000) / CookieConsent(2000) / OpRecordingIndicator(2500) 硬编码恰压/贴 EP 弹层基线，后开的对话框把浮层整体压住（看不到进度、点不了"清除已完成"）。改 `useZIndex().nextZIndex()`（WsReconnectNotice b321 同款），且**显示时取号**而非挂载时取号：v-if 渲染的浮层在"弹窗先开、浮层后现"（后台任务完成/录制在弹窗场景开启）时仍在上层；"浮层先现、弹窗后开"时弹窗在上（模态聚焦语义，与 EP 自身行为一致——层叠由打开顺序决定，b321 同哲学）。CSS 侧 `z-index` 行删除，单源挂在 `:style` 绑定。

### F5（P2）i18n 位置插值整簇迁命名参数

tenant/scimGroup 命名空间 12 处 `t('k', [x])` + zh-CN/en-US `system.ts` 13 键 `{0}/{1}` 全部迁命名参数（`{name}/{count}/{user}/{password}/{package}/{domain}`），双语言成对。**形状锁**：`i18n-keys.test.ts` 新增"语言包文案禁止 `{0}/{1}`（必须命名参数）"——递归扫两语言包，位置占位即红（防回潮；legacy:false 下两种风格并存无任何编译/运行时告警）。

### G1+G2+G4（P3）工程卫生

- **G1**：`stepby-axum/_start_server.py`（detached 启动器，历轮会话工具）违反根仓 `/_*.py` 不入库纪律。`git mv` 正名为 `scripts/start_server.py`：路径派生改"scripts/ 内取父目录"（兼容放回仓根的旧用法）、docstring 更新；`scripts/py_console_discipline.py` 的 `SCOPE_FILES` 收空（文件仍在 `stepby-axum/scripts` 目录扫描覆盖内——自检 17 条双向全绿、真树 52 文件 0 违规实证覆盖未丢）。
- **G2**：`git rm stepby-vue/probe-v4-final.png`（零引用探针截图）；两子仓 `.gitignore` 补根级规则（axum：`/_*.py`、`/_tmp_*`、`/probe*.png`；vue：`/probe*.png`），`git check-ignore` 逐条验证生效。
- **G4**：`config/config.toml`（本地件）`[收尾十三]` 措辞消歧："模板出厂默认 local"与"代码 serde 缺省 auto"显式区分；`config.toml.example` 核查本已写明"起步值 = local（注意：代码缺省是 auto，这是有意的一处例外，不是漂移）"，不动。

## 二、同类横向检索（铁律 3，逐维记录）

| 判据/形状 | 检索键 | 命中点与逐点判定 |
|---|---|---|
| ①写 email 前占用校验 | `grep "email" service/sys_user_service.rs`、`scim_service.rs`、`sys_oauth_service.rs` | add_user/edit_user/update_profile/OAuth 预检+闸内/SCIM create+PUT+PATCH×2 全接线 ✅；`sys_menu_dept.rs:203` 是 `sys_dept.email`（不同表无 OAuth 受害面）⇒ 不适用；`scim_group_service` 不写 email ⇒ 不适用 |
| ②唯一键查重进闸 | `grep "find_available_username\|find_by_user_name\|acquire_rbac_bind"` | OAuth `find_available_username`（本轮修）；add_user/add_role（b346 已修）；SCIM create userName 有 `RecordNotInserted→409` 事务内兜底（结构保证不同）⇒ 不适用；绑定表无唯一索引 ⇒ 以闸内绑定重查补位（B2） |
| ③KV check-then-act 原子认领 | `grep "set_ex(&enabled\|totp:"` | `totp:enabled` 写点唯一（本轮修）；`totp:pending` 由 setup 独占写（last-wins 即语义）、`fail` 计数原子 INCR ⇒ 不适用；disable 路径 `del` 幂等无害 ⇒ 不适用 |
| ④工具入参无界 | `grep "precheck\|HttpDebugDto"` 全调用方 | precheck 是唯一校验入口（b145 抽取），`execute` handler + service 调用方全部继承 ✅；其余 DTO 全部挂 garde（工程深审 `grep -L Validate` 复核）⇒ 无同类 |
| ⑤取数代次守卫 | `layout/components` 20 文件普查（API import × 异步取数形状） | 仅 HeaderNotice/DetailView 缺守卫（本轮修）；AnnouncementBanner 在 `components/` 且已有 loadGuard、ErrorMonitor 无取数 ⇒ 无同类；`views/` 面由既有 `latestRequest.guard.test.ts` 覆盖 ✅ |
| ⑥时间渲染不转时区 | `grep "replace\('T'\|\{\{\s*(item\|detail\|row)\.createTime"` | `replace('T'` 全仓仅 TenantDomainPanel 1 处（修）；裸 createTime 渲染 2 处（修）；views/ 40+ 处均已 parseTime、dashboard widgets 已核查 ⇒ 无同类 |
| ⑦z-index 硬编码 | `grep "z-index:\s*2000\|2[0-9]{3}\|9{3,4}"` | 全局悬浮件 3 处（修）；TagsView ContextMenu/RecordingCommandMenu/Tour 属局部/引导层（设计意图，§〇 豁免）；layout 布局层 999 不在悬浮件面 ⇒ 豁免 |
| ⑧i18n 数组实参 | `grep "t\('[^']*',\s*\["` | 12 处全部迁移 ✅；locales `{0}/{1}` 全清零 ✅；新增形状锁禁回潮 |
| ⑨种子/夹具邮箱唯一性 | `grep "stepby@tzkj.net"`（全仓） | 种子 2 处（user 2 改 stepby2）、夹具 23 处（全部派生）、`sys_tenant` 行 1 处（不同表）⇒ 保持、sys_dept 1 处 ⇒ 保持 |

## 三、预存失败与当轮闭环

- **全量轮抓出 1 项**：`test_scim_deprovision_revokes_existing_sessions` 因夹具邮箱撞种子被新判据拦截——正是 B1 判据的同族实证，当轮以"种子 stepby2 + 23 夹具派生"闭环（见 B1 连锁），无挂账。

## 四、验证

- **axum**：fmt 0 / clippy 0 warning；变化面 10 模块（scim/sys_user/sys_role/flow/monitor/webhook/report/pat/log_clean/oauth）**612 例绿**；新增 3 测试绿；变异 1 次（update_profile 校验移除）精确转红并还原；全量 lib（结果见 §五回填）。
- **vue**：变化面 18 文件 163 例绿（含新形状锁 4 例 + i18n 禁新增锁）；vuetsc 0 / eslint 0 / prettier 0（Prettier 修复仅限本次修改行，diff 核查无无关重排）；行尾 `git ls-files --eol` 全对齐（w/lf）；全量 vitest（结果见 §五回填）。
- **静态门禁**：受影响子集 25 条全 PASS（docgate/docnum/dialect/rusthyg/iflet/cfgstruct/eolcheck/dangaudit/pcdisc/cfgparity/secretargv/hygqualified/tz/tenant/tsexport/linkaudit/prod 等及其 synth），`run-gates.py` 汇总 PASS 25 / FAIL 0 / UNRUN 0。
- **Redis 环境**：WSL `redis-server --bind 0.0.0.0 --protected-mode no --requirepass stepby123`（对齐 `config/config.toml` `[redis].url`），Windows 127.0.0.1:6379 转发可达。

## 五、全量与终态

- **后端全量 lib**：**2688 passed / 0 failed / 1 ignored**（`live_db_smoke` 为文档化跳过，275s）——横切谓词 + 种子变更下无一处远处模块回归。
- **前端全量 vitest**：**352 文件 / 3207 passed / 0 failed**（146s）。
- 终态哈希：axum `50c332b85617add6205977b3d88a90e12390833e` / vue `6de10725ccf36ac0c9beee59faa10be0c6851965` / 根 `{{ROOT}}`。

## 六、经验

- **守卫采集面的盲区是"目录边界"**：形状锁按目录 walk（views/），新代码落在目录外（layout/components）就整族漏检——修一处必须同步评估"这把锁的采集面是否也要跟着走"，宁可加一把聚焦锁（本轮 detailFetchGuard）也不留已知盲区。
- **横切谓词的修复必须全量**：email 占用是所有建号路径的公共判据 + 种子数据变更，变化面测试必然漏掉远处夹具——本轮全量当场抓出 1 项预存失败，印证"每十轮全量"的节奏不是仪式而是覆盖兜底。
- **"修 A 别制造 B"**：仅把 OAuth 用户名查重搬进闸内会让并发双回调**都建号成功**（重复账号比 500 更糟）——闸内重查的对象必须包含"竞态的真正决定者"（绑定存在性），不是只搬当初看见的那一步。
- **取号时机决定层叠语义**：v-if 悬浮件在挂载时取号等于没修（后开弹窗必反超），显示时取号才实现"后显示者在上"。
