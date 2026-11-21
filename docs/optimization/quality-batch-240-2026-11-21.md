# 质量优化台账 b240（2026-11-21）

## 1 起点与基线

- 起点：根仓 `4bcf727` / stepby-axum `f8bf1a1` / stepby-vue `9a70c52`，三仓 tracked 干净、无跨会话半成品、无 stash。
- 本轮性质：**第 13 个质量轮（变化面轮，全量断面仍 b237）+ 三路深审（后端可靠性 / 前端交互 / 门禁与文档）+ 主审独立扫描 + 深审项逐条回码复核**。
- 悬挂提交：起点审计 **17 枚**历史归档（`refs/archive/lint-staged-backups` 覆盖 164 枚），`red=[]`、**无新增**。
- 本轮立项 3 项（后端 2 + 门禁 1），另**证伪 6 项**、挂账 3 项。深审幻觉率本轮偏高（后端 0/5、前端 3/6、门禁 2/6 的路径或前提不成立），逐条记录在 §2。

## 2 复核方法（深审项一律回码坐实）

- **后端路 5 条**：全部回码复核，3 条成立（1 条本轮落地、2 条无当前受害者/需专项）、2 条证伪。
  - `verify_chain` 无资源闸：**成立**，b89 立闸时漏了这条全表读入口（已落地 B2）。
  - `probe_columns_via_temp_view` 临时视图跨连接：回码后确认 `CREATE TEMPORARY VIEW` 与后续
    `PRAGMA table_info` 各取一次池连接，**SQLite 下临时视图是连接级作用域** ⇒ 探针可能永远读不到
    列（P2）。但该函数在 `report_dataset_service` 里已有"探测失败回落 `col1`"的兜底，且需要
    "池里恰好两个连接"才能复现（SQLite 档 `max_connections=1` 结构上不可能）。判为**方言相关
    的理论缺陷、无当前受害者**，挂账（见 §4）。
  - 租户域名"首个自动主域名"读-判断-写无锁：成立但需要"两个管理员同时给同一租户首绑域名"
    这一入口重叠；b129 的 `write_guard` 已覆盖同类形态，本项登记为**下一轮候选**（不在本轮
    扩面，避免与 b129 的锁键语义冲突）。
  - 幂等键不含 method+path：**证伪**——幂等键由客户端生成并在请求头传递，语义是"这次提交的
    幂等标识"，服务端拼 method/path 会让同一业务提交在不同端点上变成两次（与契约相反）。
  - 全局搜索 config 域可见面窄：**证伪**——`system:config:list` 是菜单发放的权限键，
    租户套餐默认不含该菜单，属于"能力位默认关"的既定形态，不是缺陷。
- **前端路 6 条**：3 条路径/前提不成立（`RedisInfo.vue` 不存在、`confirmAction` 清空逻辑在成功
  分支、通知"全部已读"走 `markAllUnreadRead` → `refreshTopNotices` 会刷新 `unreadCount`），
  1 条未确证（单输入框搜索表单的原生隐式提交——17 个候选页面里 `el-select` 内部的 input 是否
  参与 blocking field 未实测，且回车是搜索框最常用操作、无任何用户反馈），2 条属低价值
  （cookie 标签折叠、user 页表单重置），1 条部分成立但判不立项（MonitorServer 无
  `latestRequest` 守卫，却有 `useVisiblePolling` 的在途不叠加 + 采样语义）。
  **前端本轮 0 项**。
- **门禁路 6 条**：2 条函数/文件不存在（`lib_face`、`doc_num_check.py`），1 条证伪
  （`metrics_doc_coverage` 是**族级**口径，一个 `# HELP` 覆盖该族全部 label，不是 per-entry），
  2 条未确证（`http_contract` 采集面、`e2e_assertion_scan` 子仓），1 条部分成立并被**反向利用**：
  「手册里的规模数字没有机械判据」——这正是本轮 D1 立项的直接动因。

## 3 逐项落地与四维度横查

> 每项落地即四维度横查（同一判据 / 同一入口 / 同一渲染分支 / 共享工具全部调用方），关键项有变异实证（旧形态精确转红、还原绿）。

### B1（后端 P1）全局搜索把字面 `_` / `%` 当通配符吃掉 —— 结清 b235 挂账「下划线词被吞」

**缺陷**：`global_search_service::sanitize_q` 用 `replace(['%', '_'], "")` 把**两个**通配符一起删掉。
`%` 必须处理（一个 `%` 打穿全表），但 `_` 是**单字符**通配符，删掉它等于把用户搜的词改写成另一个词：

- 搜 `sys_user` → 净化成 `sysuser` → `LIKE '%sysuser%'` **不命中 `sys_user` 行**（配置键、字典类型、
  用户名 `zhang_san` 全是下划线命名），却会命中 `sysuser`；
- 搜 `50%` → 净化成 `50` → 命中 `500` / `501`；
- 用户搜自己的账号 `zhang_san`，结果列表里没有自己——这是"功能不可用"，不是安全取舍。

**修法**：

1. 新增 `SanitizedQuery { pattern, raw }`：`pattern` 是按 LIKE 规则转义 `\` / `%` / `_` 并两侧补 `%`
   的完整模式；`raw` 是 trim 后的原词，只用于 Rust 侧前缀排序（不进 SQL）。
2. `sanitized_query` 成为**唯一构造点**：长度判据打在"剔除通配符后的实质字符数"上（`%_` / `___`
   仍判 `None`，不打 DB），转义与判据在同一次调用里算清，调用方拿不到"半净化"的串。
3. 新增 `fuzzy_like(col, pattern)` 作为**全模块唯一的 LIKE 构造点**：`LikeExpr::new(pattern).escape('\\')`。
   `ESCAPE` 子句不可省——SQLite 的 LIKE **没有**默认转义符（MySQL 有），只转义不加 ESCAPE 时
   `\%` 在 SQLite 下是"字面反斜杠 + 任意串"，比不转义更糟；SeaQuery 的三方言渲染都会输出
   `ESCAPE`（`expr/trait.rs` 文档用例逐方言钉住）。
4. 10 个搜索域（user/dept/tenant/role/menu/job/config/notice/task/template）的 12 处 `.contains(q)`
   全部改走 `fuzzy_like`；`sort_prefix_first` 改用 `q.raw`（前缀比较要的是原词，不是转义串）。

**四维度横查**：

- ① **同一判据**（LIKE 转义的其它副本）：全仓 `.like(format!("%{}%", …))` 命中点逐条判定——
  `common::like_escape` 的 12+ 处 `.like()` 调用**不转义 `_`、也没有 ESCAPE 子句**（≡ 一个
  同族但不同严重度的副本，见 §4 挂账）；`gen_table.rs` 的 `from_sql_and_values` 链路已自带
  `ESCAPE '\\'`（注释写明"确保跨库一致"），**不属本缺陷**；`data_rule_service` 的裸 LIKE 是
  管理员有意写通配符（b74 B2 注释 + b239 白名单），**不动**。
- ② **同一入口**：`sanitized_query` 的调用方只有 handler `common_search_handler` 与 service
  `global_search` 两处，两者共用同一纯函数（handler 传 `&q.raw`、service 内部再算一次，结果必然
  一致——保留 service 侧的自防御，绕过 handler 也不会生成 `LIKE '%%'`）。
- ③ **同一渲染分支**：前端 `HeaderSearch` / `CommandPalette` 只消费结果数组，不参与匹配；
  无第二套净化。
- ④ **共享工具调用方**：改的是 service 私有实现（`sanitize_q` 已删除，无外部调用方）⇒
  `service::global_search_service` **6/6**，含新增的内存 SQLite 运行态用例。

**变异实证**：把 `escaped` 退回 `raw.replace(['%', '_'], "")`（旧实现）⇒
`sanitized_query_escapes_literal_wildcards_instead_of_stripping` 与
`global_search_matches_literal_underscore_in_sqlite` **双红**，后者实测 `left: [] / right: ["zhang_san"]`
（旧实现搜不到自己）；还原后 6/6 绿。

### B2（后端 P1）操作日志链校验从未进资源闸 —— 结清 b89 立闸时的一处漏网

**缺陷**：`GET /monitor/operlog/verify-chain` 的 `verify_chain()` 用 `find_chained_ascending()`
**无分页全表读**，然后逐条重算 HMAC（链哈希跨租户串联，任何子集校验都会因缺前驱误报断裂，
所以不能分页）。日志表随运行时间线性增长，这个入口的耗时与内存也线性增长——正是
`common/resource_gate` 要挡的形态，但它从未进闸（`HeavyEntry` 16 个成员里没有它）。

**修法**：

1. `HeavyEntry::ChainVerify`（label `operlog:chain-verify`），`permits = 4`。
2. handler 在 `verify_chain()` 之前 `try_enter`（闸满 429 + `Retry-After: 30` + 点名入口）。
3. `ENTRY_COUNT` 16→17、`ALL` / `index()` / `label()` / `permits()` / 接线反查表五处同步；
   `heavy_entries_are_wired_into_handlers_before_their_work` 的等式断言（21 文件 / 28 条）随之重数。

`permits` 取 4 的判据**不是"运维会点四次"**：三条 verify-chain 集成测试（平台专属链路）
会并发跑，取 1~2 会让门禁绿红由并行度决定（与 `export:excel=8` / `db:bulk-delete=4` 同一条
"不得制造时序性假失败"约束）；正常运维下这是人手动点的一次校验，4 路是上限。

**四维度横查**：

- ① **同一判据**（"全表读的入口必须进闸"）：`HeavyEntry::ALL` 17 项逐个对照
  "是否有全表读/整库扫描"——`backup:*` / `operlog:compliance-report` / `operlog:archive-download` /
  `report:*` / `db:bulk-delete` 均在册，本轮补齐最后一条 `verify-chain`；`archive-anchors` 是
  分页列表（`page_args` 驱动，≤100 行），不属全表读。
- ② **同一入口**：该端点只有 handler 一处取闸点（service 层无第二个调用方会绕过）；
  路由已挂平台专属 perm，租户侧无假入口。
- ③ **同一渲染分支**：前端按钮按 `monitor:operlogArchive:verify` 显示，闸满时走统一 429 提示
  （`error.common.resource_busy`），不新增第二套文案。
- ④ **共享工具调用方**：改的是 `resource_gate` 五张表 + 一处 handler ⇒ `common::resource_gate`
  **11/11**（含 `gate_metrics_cover_every_entry` 与接线反查的等式断言）。

**变异实证**：`ENTRY_COUNT` 只改枚举不改常量 ⇒ 编译失败；常量改 17 但 `ALL` 漏加 ⇒
`heavy_entry_table_is_self_consistent` 红（`ALL.len() != ENTRY_COUNT`）；接线反查表漏一行 ⇒
`wiring_gap_messages` 点名 `operlog:chain-verify` 不在 registry。三处都实测过（首轮 11 把里
`heavy_entry_table_is_self_consistent` 正是这样红的，修复后 11/11）。

### D1（门禁 P2）手册里的接线规模写着 18/23，代码实为 21/28 —— 新增机械对账

**缺陷**：`AGENTS.md` 工程硬基线 A.2 长期写「现 **18 个接线文件 / 23 条接线点**」。b140（看板取数 /
备份下载）、b147（录制回放）、b240（链校验）三次扩员后，代码 registry 是 **21 个文件 / 28 条接线点**。
这段话是**给下一个加资源闸的人看的**：他按 18/23 核对会发现"多出来三行"而怀疑自己改错。
b78 已为 `run-gates` 的 GATES 条数立过"条数不在任何注释里手写"，这一处是同族漏网。

**修法**：

1. 订正手册为 21/28，并把"b90 扩到 13 个入口"补成"b140/b147/b240 扩到 17 个"。
2. 新增门禁 `scripts/doc_num_guard.py`（`manualnum` + `manualnumsynth`）：
   - 代码侧从 `resource_gate.rs` 的 `let registry` 段数四元组与去重文件，**注释先剥再数**
     （registry 注释里就引用着 `"HeavyEntry::RecordingReplay"` 字面量，裸正则会把它算成接线点）；
   - 文档侧读 `AGENTS.md` 的两句自述；
   - 交叉校验 `files.len()` 等式、`ENTRY_COUNT` 与 `label()` 分支数（三处独立副本，任一处漂都红）；
   - 任一侧解析为空 ⇒ `[FATAL]` + EXIT=2（"扫不到"不得读成"一致"）。
3. 登记进 `run-gates` 的 GATES（命名避让既有的 `docnum`/`docnumsynth`——那两条属于
   `doc_baseline_check.py`）。新增 2 把 ⇒ AGENTS/TESTING 的"门禁电池总条数"由 112 改 114，
   由既有 `docnum` 判据逼着改（它先红，才改的）。

**四维度横查**：

- ① **同一判据**（"文档数字必须与代码事实一致"）：`doc_baseline_check.py` 管 22 项文档数字 +
  1 组派生（门禁条数、测试数），本项是第 23 项（接线规模），两者采集面不重叠。
- ② **同一入口**：手册里只有这一处写接线规模；`deploy/README.md` 不重复该数字（已 grep 确认）。
- ③ **同一渲染分支**：无 UI。
- ④ **共享工具调用方**：新增脚本被 `run-gates` 采集；`--selftest` 5 条双向 + 2 条解析失败夹具。

**变异实证**：把手册退回 `18 个接线文件 / 23 条接线点` ⇒ `manualnum` 逐条点名
（"写 18…实测 21"、"写 23…实测 28"）EXIT=1；还原后 EXIT=0。自检里另有"注释剥离失效"、
"等式断言没重数"、"入口数写错"三条负控，各自点名。

## 4 证伪与挂账

- **证伪 6 项**：幂等键加 method+path（与客户端幂等语义相反）；config 域可见面窄（能力位默认关）；
  `RedisInfo.vue` 不存在；`confirmAction` 失败清空选择集（清空在 `.then()` 成功分支）；
  通知"全部已读"不清徽标（`markAllUnreadRead` → `refreshTopNotices` 会刷新 `unreadCount`）；
  `metrics_doc_coverage` 缺 `export:excel`（族级口径，一个 `# HELP` 覆盖全族 label）。
- **未立项（有理论缺口、无当前受害者）**：`probe_columns_via_temp_view` 的连接级临时视图
  （SQLite 档 `max_connections=1` 结构上不可能复现）；租户域名首绑的读-判断-写（需两管理员
  同时首绑，b129 `write_guard` 已覆盖同类形态，下一轮候选）；MonitorServer 无 `latestRequest`
  （`useVisiblePolling` 在途不叠加 + 采样语义）。
- **维持挂账**：
  - **`like_escape` 的 12+ 处 `.like()` 没有 ESCAPE 子句**：`_` 在这些入口仍是单字符通配符
    （能命中自己，只是偶有 1 字符误命中，可接受），`%` 的转义在 SQLite 下退化成字面反斜杠
    （"搜 `50%` 在 SQLite 档 0 结果"）。根因修法与 B1 相同（`LikeExpr::escape('\\')` + 转义 `_`），
    但改动面 20+ 处、且 `like_escape` 是全仓共享工具 ⇒ 按 AGENTS 必须全量验证，
    需专项一轮，本轮不做。**这不是"修一处漏一类"**：本轮的受害者（搜不到自己）只存在于
    `sanitize_q` 的剥离式净化；`.like()` 族从未剥离，只是转义不完整。
  - 并发写唯一约束、幂等 cancel-after-commit 窗口、`PROTECTED_ROUTES` 全量派生（另案）。

## 5 验证汇总（只测变化面，全量断面仍 b237）

- 后端：`cargo fmt --all` 干净；`cargo clippy --all-targets --all-features -- -D warnings` **0 warning**；
  `service::global_search_service` **6/6**、`common::resource_gate` **11/11**。
- 门禁子集（9 把）：`manualnum` / `manualnumsynth` / `docnum` / `docnumsynth` / `eolcheck` / `eolsynth` /
  `pcdisc` / `prodsynth` / `rusthyg` **PASS 9 / FAIL 0 / UNRUN 0**。
- 门禁清单：`run-gates.py --count` = **114**（b239 断面 112 + 本轮 2），AGENTS/TESTING 现行行同步。
- 前端：本轮无前端改动，未跑（断面沿用 b239：vue-tsc/eslint/prettier 0、composables 581 测试）。

## 6 教训

1. **深审的 file:line 必须回码**：本轮后端 5 条里 4 条路径成立但严重度被高估，前端 3 条路径/前提
   直接不成立，门禁 2 条函数/文件不存在。**"建议很具体"≠"代码真的在那里"**，回码是唯一门槛
   （b239 已记过一次，本轮再次印证——幻觉率与轮次无关）。
2. **"安全净化"不能顺手把功能删掉**：`%` 与 `_` 在 LIKE 里是两种不同量级的东西（全表 vs 单字符），
   一起删掉看起来"更安全"，实际是把用户搜的词改写成了另一个词。安全的正确形态是**转义 + 显式
   ESCAPE**，不是"删掉可疑字符"——后者在小语料上永远测不出来，只在大表/真实命名上现形。
3. **跨方言行为必须由同一份代码保证**：SQLite 的 LIKE 没有默认转义符而 MySQL 有，同一句
   `.like(format!("%{}%", escaped))` 在两种方言下语义相反。凡"转义"就必须连 `ESCAPE` 一起写，
   否则默认档（零依赖 SQLite）与生产档（MySQL）行为分裂。
4. **资源闸的"全表读"清单要有判据**：b89 立闸时按"人能想到的重活"枚举，漏了 `verify-chain`
   这种"读全表但不写盘"的只读入口。只读不等于轻——HMAC 逐条重算比多数写操作更吃 CPU。
5. **文档里的规模数字是给下一个人看的**：写错不会报错，只会让下一个改代码的人怀疑自己。
   凡"手写数字描述代码结构"，要么不写，要么有机械判据（本轮补的 `manualnum`）。
6. **新增门禁先查命名冲突**：`docnum` 已被 `doc_baseline_check.py` 占用，第一版撞名导致
   `--only docnum` 命中 4 把、其中一把假红。GATES 的 name 是全局唯一的"门禁身份"，
   撞名会让 `--only` 与日志归因同时失真。

## 7 终态

- 提交顺序：axum `51fc584`（B1+B2，4 文件 +236/−73）→ 根仓 `42ad35f`（D1 + 台账 + CHANGELOG +
  TESTING + 文档数字）→ 本回填提交。
- 终态哈希：axum **`51fc584`** / vue **`9a70c52`**（本轮无前端改动，与 b239 终态一致）/
  根仓 **`42ad35f`**。
- 悬挂提交：本批无新增（起点 17 枚全部为历史归档，`red=[]`；本批提交后复跑仍 17 枚）。
- 三仓 tracked 干净、gitlink 逐字符一致；无残留 cargo 进程。
