# 批八十九 · 质量优化台账（2026-10-24）

> 口径与前言编号沿用 `AGENTS.md` 的"测试门禁全景"（①–㉞ 及 ㉟–㊴）。本批新立两条：
> **㊳**（接线的动作本身可以是拆线的动作，见 §16）与 **㊴**（反查型判据的锚点不得由判据自己供给 +
> 换尺的合法性由"承诺面没动"作证，见 §14 ⑤）。
> 本节所有数字都是**写这一行的那一刻重新数过**的：判据条数一律由脚本自打（⑬/⑯），
> 测试数一律由 runner 给（㉘），产物一律由 `build-freshness` 的两条腿作证（①/㉕），
> 权威轮跑在**格式化之后的字节**上（㊲），终值表见 §18。

---

## 1. 本批的取证起点

上一批（b88）收口时，门禁电池 70 把全绿、四路浏览器权威轮零失败。本批不是在"修红"，
而是按"还能不能再提升质量/可靠性/体验"逐面盘缺陷，动的是**结构性**的东西：
并发资源上限、跨租户派生写的谓词同源、单一事实源（三处）、采集面（两处）、
以及一类新的结局（环境性网络中断 ⇒ 本轮不作数）。

盘点得到的项（每项都回代码坐实后才写）：

| 项 | 主题 | 落点 |
|---|---|---|
| 1 | 报表订阅接收人的**跨租户投递** | `service/sys_report_service.rs` + 7 单测 + 1 集成 |
| 2 | `common` 角色回填语句必须走 governance 单一事实源 | `governance/src/lib.rs`、`initialize/tenant.rs` + 2 锁 |
| 3 | 审计链删除区间端点**由值导出**（`chain_range`） | `service/oper_log_chain_seed.rs` + 4 单测 |
| 4 | 数据集试跑参数**不得静默洗成 NULL** | `service/report_dataset_service.rs` + 4 单测 |
| 5 | Rust 生产码采集面：由**声明侧**排除"仅测试模块" | `common/prod_scan.rs` + 2 自检、`handler/no_panic_guard.rs` + 2 锁 |
| 6 | 设计器能力位**读写同尺**（三层收敛） | `common/features.rs`、`governance`、`config.toml.example`、集成 `flow_definition.rs`（off 档读面 + 写面 + 平台放行）＋ 影响面两份矩阵文档（§8 末） |
| 8 | 浏览器存储**单一通道** `utils/webStorage` | 18 处裸站点 → 0，含 3 个新文件 |
| 9 | a11y 三把守卫采集面 `src/views` → **全 `src`** | 16 处站点补齐 |
| 10 | `target="_blank"` 必须带 `rel="noopener"` | 4 处站点 + 新守卫 |
| 11 | 汇总器：空选择 ⇒ **UNRUN** 而不是 PASS | `scripts/run-gates.py` |
| 12 | 五把"自检从未有载体"接上线 | run-gates + `ci.yml` |
| 13 | 单一事实源两则：Rust 采集面（`prod_face.py`）+ `perm:user:*` 失效（`perm_cache.rs`） | 面 250 → 393；四份实现 → 一份 |
| 14 | 门禁**条数由清单派生**，文档不再手抄 | `doc_baseline_check.py` 的派生项 |
| 15 | 环境性网络中断 ⇒ **本轮不作数**（第三种结局） | `tests/e2e/e2e-env-abort.mjs` 等六处接线 |
| E1 | AI provider 不得构造**无超时**的 HTTP 客户端 | `src/ai/provider.rs` + 2 锁 |
| E2 | 重资源入口的**全局并发闸门**（fail-closed 429 + 指标） | `common/resource_gate.rs` + 9 单测 + 1 集成 |
| E6 | 数据库限制快照去死码 + 收口期补的**上限夹取单一出口** | `db/limits.rs`、`db/pool.rs`、`config/settings.rs` + 3 锁 |

---

## 2. 项 E2：重资源入口的全局并发闸门

**立的案**（只读取证，`handler` 全量盘点）：仓里已有三道闸各管一件事——`ai/gate.rs`（推理，
闸满立即 429 + `Retry-After`）、`dataset_gate`（数据集试跑 4 permits）、WebHook 投递（16 permits，
**排队**）。缺的是第四族：**整库 / 整窗口级的重 IO 入口**。实测这些面只有 per-user 60s 频率锁、
没有任何全局并发上限：

- `POST /system/backup`（pg_dump / mysqldump / sqlite3 子进程 + 整库读）
- `POST /system/backup/tenant-export/{id}`、`POST /system/backup/self-export`
- `GET /monitor/operlog/complianceReport`（窗口全量读 + 导出）
- `GET /monitor/operlog/archiveDownload`（归档下载，单卷上限 512 MB）
- `POST /system/user/importData`（批量写：每行一次 upsert）

60s 的 per-user 锁挡不住**两个不同管理员**同时点，也挡不住同一人开两个浏览器；
"反复触发耗尽磁盘"这句话写在注释里，生效的只是"同一人 60 秒内一次"。

**落法**：`common/resource_gate.rs`（新，606 行）= 每入口一个 `Semaphore` + RAII 守卫，
`try_enter` 拿不到许可 ⇒ 立即 `429 + Retry-After + error.common.resource_busy`，**不阻塞、不自旋、
不降级放行**。取拒绝而非排队的判据是 AGENTS A.2 那句"能否重来"——这一族全是人类点一下按钮、
失败再点一下的请求；WebHook 那种不可重放的出站事实才排队，**两处语义相反是刻意保留的**。

**六个真实接线点**（不是"写了没跑"）：`sys_backup_handler.rs:96/140/185`、
`sys_oper_log_handler.rs:532/744`、`sys_user_handler.rs:336`。

**指标（AGENTS B-4：背压只有客户端能看见 = 背压被藏了起来）**：`HeavyEntry::ALL` 同时是
`render_prometheus()` 的**采集面**，每个入口三条：`stepby_resource_gate_permits{entry}`（承诺上限）、
`_available_permits{entry}`（事实余量）、`_decisions_total{entry,outcome}`（`admitted|rejected`）。
新增成员不改渲染代码就被覆盖，漏一项 ⇒ `gate_metrics_cover_every_entry` 红。

**锁**：单测 9 条（表自洽、每入口独立槽位、计数两向都动、配对表逐 outcome、拒绝文案点名入口、
**接线反查** `heavy_entries_are_wired_into_handlers_before_their_work`、顺序反查
`wiring_order_detector_is_falsifiable`、本地闸门递减/回升/满时拒绝、指标覆盖每个成员）+
集成 1 条 `compliance_report_rejects_when_gate_is_full_then_recovers`（真发两次满闸请求，
实测响应体 `重资源入口闸满，已按 fail-closed 拒绝（429） entry="operlog:compliance-report" permits=2`）。

## 3. 项 1：报表订阅接收人的跨租户投递（真缺陷）

**立的案**：`receive_user_ids` 此前只校验"非空可解析"，投递时逐个 `to_addr = uid` 落
`sys_msg_send_log`，**接收人从未按报表/订阅的租户收敛** ⇒ 租户 A 在订阅里填租户 B 的用户 ID，
就把 A 的聚合报表内容投进了 B 的站内信（而 B 从未订阅）。这正是 AGENTS 铁律 1
"先读后派生写的编排里，读侧与写侧必须共用同一租户谓词"的形状（b74 B5 的第三例）。

**落法**：新增纯函数 `partition_recipients(ids, owned, tenant_id) -> (allowed, rejected)`，
三条口径各自有理由：

1. `owned` 来自 `find_tenant_ids_by_user_ids`（已排 `del_flag='2'`）⇒ **查无此人即拒**，
   不"跳过就当没这回事"——把内容投进一个不存在/已删的收件箱，比 400 更难排查；
2. 归属用 `tenant_allowed(订阅的 tenant_id, 用户的 tenant_id)` ⇒ 平台（`tenant_id=0`）代管照常放行；
3. 入参去重：`1,1,2` 过去会**投两封**，去重属派生写的幂等修复。

**锁**：7 条单测（`allows_platform_operator` / `deduplicates` / `is_exhaustive` / `keeps_own_tenant_users` /
`rejects_foreign_tenant_users` / `rejects_unknown_users` / `with_empty_ownership_rejects_everything`）
+ 1 条集成 `test_report_sub_recipients_are_tenant_scoped`。

## 4. 项 2：`common` 角色回填语句走单一事实源（b74 盲区的第二个形状）

**立的案**：`initialize/tenant.rs` 的 Phase 3.5h 回填过去自己拼
`… SELECT 2, menu_id FROM sys_menu WHERE del_flag='0' AND perms IN (…)`，**不套策略** ⇒
平台能力位一开就把「备份下载 / 数据包导出 / 租户导航增删改 / 租户域名增删改验证」这 9 个
写按钮发给 `common`（`role_id=2` 是**新租户管理员角色的菜单模板源**），
而这 9 条与 `COMMON_ROLE_WRITE_EXCEPTIONS` 的交集是 **0**。

b74 立的字符串锁 `fallback_grants_never_use_bare_common_role_values` 的 needle 只覆盖 `VALUES (2`，
**看不见 `SELECT 2,`** ——同一族盲区的第二个形状。

**落法**：新增 `governance::common_role_grant_select_body_by_perms(&ph_list)`，
与既有 `common_role_grant_select_body` **共用同一个 `common_role_grant_where` 谓词** ⇒
"common 能被授什么"仍然只有一份判据；`initialize/tenant.rs` 改调它，不再手拼。

**锁**（`initialize/tests.rs` 的 schema_equivalence 族 +2）：
`common_role_never_gains_non_exception_write_buttons_when_features_unlocked`（逐条按 perms 判产出语句）、
`fallback_grants_select_shape_must_route_through_governance`（兜底可达路径不得出现裸 `SELECT 2,`）。
`-p governance` 由 21 → **24** 条（含项 6 的登记与镜像锁复跑），单独 `cargo test -p governance` EXIT=0。

## 5. 项 3：审计链删除区间端点由**值**导出

**立的案**：`delete_oper_logs` 原先写 `oper_ids.first()` / `.last()` 求 `(min, max)`。
调用方确实对**请求集**排过序，但请求集在中间被 `filter_ids_in_scope` 换成**授权集**，
而那一查**没有 `ORDER BY`** ⇒ 返回顺序由 DB 的扫描序决定（SQLite 常按 rowid 升序，
PostgreSQL / MySQL 未定义）。传反的 `min_id > max_id` 时 `find_chain_rows_in_range` 的
`gte AND lte` **恒空** ⇒ 一段锚点都不登记而 DELETE 照跑 ⇒ 链上留下无人认领的缺口，
且 verify 看不见（比"少一条锚点"更糟：它让后续篡改落在缺口里不被发现）。

**落法**：`oper_log_chain_seed::chain_range(&[i64]) -> Option<(i64, i64)>`（空集 ⇒ `None`，
**不是** `(0,0)`），两条物理删除路径都改用它；端点取 `iter().min()/max()` 的值，
不取位置。

**锁**：4 条（`empty_is_none_not_zero` / `handles_single_and_duplicate` / `is_order_independent` /
`is_falsifiable`）。多租户面：谓词收敛仍由 b74 那把 `it_opl_delete_anchor_follows_tenant_scope` 管，
本项修的是"收敛之后的区间怎么算"。

## 6. 项 4：数据集试跑的参数绑定不得静默洗成 NULL

**立的案**：`report_dataset_service` 的命名参数绑定把"无法映射成 SQL 标量"的形状
（数组 / 对象 / 解析不了的数值 / 缺失）**一律落成 `Value::String(None)` = SQL NULL**。
调用方传 `{"flag": true}` 得到的是 `WHERE flag = NULL` ⇒ **空结果 + HTTP 200 + 零提示**：
错的是返回的数据而不是请求，而"数据集试跑"这一面的用户正是拿它判断 SQL 对不对的人，
空集会被读成"库里确实没这条数据"（前言 ⑯(a) 的产出侧：判据/工具的静默降级最贵）。

**落法**：绑定返回 `Err(明细)` 并**点名参数名**；JSON `null` 仍按 SQL NULL 绑定
（模板作者显式写的 `null` 是意图，不是脏输入）；字符串字面量里的冒号不参与命名参数扫描。

**锁**：4 条（`rejects_unmappable_values_and_names_them` / `maps_scalars_and_keeps_null_explicit` /
`ignores_colons_inside_string_literals` / `numbers_postgres_placeholders_per_occurrence`）。

## 7. 项 5 + 项 13：采集面必须由**声明**派生，两处同族

### 7.1 Rust 侧文件级（`scripts/prod_face.py`，新）

**立的案**：`rust_hygiene_scan.py` / `iflet_ok_scan.py` / `b71_scan.py` 三把扫描器各自内联了
同一份 `ALLOW = ("src/service/", "src/handler/", …)` 十一项目录清单——三份文本必然漂移，
而漂移已经发生：实测 `stepby-axum/src` 有 20 个目录，清单只覆盖 11 个，
**8 个生产目录 + 7 个 `src/*.rs` 散文件一个判据都没扫过**
（`bin(1) config(4) db(5) entity(67) initialize(10) jwt(2) observability(4) router(50)`
＋ `docs.rs / embedded_assets.rs / lib.rs / logger.rs / main.rs / state.rs`）。
旧面 250 个文件，派生面 **393** 个（+143）。

这不是抽象风险：`iflet_ok_scan` 判的是"`if let Ok(..) = …await` 把故障折成没值"，
**补面当天就报出 4 处**（其中 3 处在从未被扫过的 `initialize/`、`service/` 深水区），
本轮修掉并逐条留名（`initialize/oauth_sso.rs`、`service/sys_rate_limit_service.rs` 等）。

测试形状同样**不靠名字识别**：`src/lib.rs` 的 `#[cfg(test)] mod integration_tests;`
加 `integration_tests/mod.rs` 的存在，才是"整个子树是测试码"的事实来源。

**行级**：找不到闭合花括号时原先退化成"属性行 → 文件末尾"，于是 `src/handler/mod.rs`
第 4–5 行的**声明形**属性把 61/74 行从视野里删掉。现在排除只认两种形状，
且方向取"宁可多算生产码"：属性行**逐字符**等于 `#[cfg(test)]` 且下一个非空非注释行是
`(pub )? mod NAME;`；`#[cfg(all(test, feature = "x"))]`、`#[cfg(not(test))]` 与无属性的
`mod NAME;` 一律不排除。

`b71_scan.py` 按"verify-then-delete"处置：HEAD 的 `run-gates.py` 与 `ci.yml` 对它**零条目**
（两条 grep 均为空），而它的职责（按 `cfg(test)` 切生产码 + 形状扫描）由 `prod_face.py`
与三把消费者接管 ⇒ 已 `git rm`，历史留在 `56c5409`。

**锁**：`prodsynth`（`prod_face.py --selftest`）**28 条双向**（自打），
`hygsynth` **25 条**、`ifletsynth` **11 条**（条数由脚本自打，本文不抄第二遍）。

### 7.2 Rust 侧 crate 内（`common/prod_scan.rs`，项 5）

`src/common/mod.rs` 写着 `#[cfg(test)] pub mod fuzz_invariants;`、`src/repository/mod.rs` 写着
`#[cfg(test)] pub mod test_support;`——这两个文件**自身没有** `#[cfg(test)]` 刀口，
于是默认口径把整份**测试码**当成生产码视图。本批加 `unreachable!` 归因锁之前，这一面会把
测试里的 `unwrap()` 判成"生产代码禁止 unwrap"，把人支使去改一处本来合法的断言（前言 ⑨）。
新增 `test_only_module_files(roots)` 由**声明侧**派生排除集 + 2 条自检
（`test_only_derivation_is_falsifiable_on_shapes` 两侧夹具、
`test_only_modules_leave_the_production_view_but_stay_visible` 钉"排除只作用于文件级，
行级视图仍完整"）。

### 7.3 `perm:user:*` 缓存失效（`common/perm_cache.rs`，项 13）

同一段"SCAN `perm:user:*` → 批量 DEL"在仓里有**四份**实现，而漂移的方向已经发生：

| 站点 | `scan` 失败时 | 原注释 |
|---|---|---|
| `sys_menu_service.rs:210` | `let Ok(keys) = … else { return; }` ⇒ **静默返回** | "失败即中止（best-effort）" |
| `sys_role_service.rs:357` | 同上 ⇒ **静默返回** | 同上 |
| `sys_tenant_service.rs:1673` | `tracing::warn!` 后返回 | "失败仅记日志" |
| `initialize/tenant.rs:1502` | `if let Ok(keys) = …` ⇒ **整段跳过，无日志** | — |

`sys_tenant_service` 的注释写着"对齐 `sys_menu_service` 同名语义"——**与事实相反**
（本批第二处"注释与事实相反"，第一处是 b85 的 `CONFIG_ENC_KEY`）。
后果：管理员改角色授权后用户仍见旧菜单，Redis 抖动时**日志一条没有**，
直到 TTL（300s）自愈，排障时无法区分"没失效"与"失效失败"。

取向：缓存失效是**旁路动作**，主流程已成功 ⇒ 沿用 best-effort（不上抛成 5xx），
但把"静默"这一支消掉——Err 一律 `warn!`（前言 ⑳/㉓：结局可以是"不阻断"，不可以是"看不见"）。
`who` 参数只做日志归因，**不得**用它分叉行为。四条消费点全部改为委托单一实现。

**锁**：4 条（`invalidates_every_perm_user_key_and_only_those` / `empty_key_set_is_a_quiet_no_op` /
接线反查 `every_service_perm_invalidation_delegates_to_the_single_source` /
`the_wiring_judge_is_falsifiable`）。

⚠ 一处**按实登记的项号不一致**：`perm_cache.rs` 模块头写的是"b89 项 13"，
而四处消费者与两把锁标的是"项 2"。本批把它归到 §7（单一事实源族），消费者保留项 2 标注。
不为一个注释重构建 exe（重构建要重跑 40–60 分钟的权威轮）；下一批任何 Rust 改动同批改正。

## 8. 项 6：设计器能力位读写同尺（三层收敛）

**立的案**：`flow.designer` / `report.designer` 原先**只挡写面**。`off` 档租户照常列表、
照常看详情、照常打开大屏，而写按钮一律 403 ——《开关规范》③"禁止只做前端隐藏而不做服务端守卫"
的反面形态：这里是"只做了写面守卫、漏了读面"，效果等于能力位在读面上形同虚设，
且 `getRouters` 的整面剪退化成"仅显示层隐藏"。

**落法（按盘上事实分层，不写成"一处判定"**：档位的**权威判定在注册表**，两个入口只是消费——

- `governance`：`designer_tier_allows_endpoint(mode, is_write)`（`lib.rs:748`）与
  `designer_tier_hides_menu(mode, perms)`（`:737`）+ 面归属 `designer_capability_for`（`:707`）；
- `common/features.rs`：`designer_write_allowed`（`:111`，批十二已有）与**本批新增**
  `designer_read_allowed`（`:122`）、`designer_menu_hidden`（`:131`）——三者都是
  `operator_tid == 0 || governance::…` 的薄封装，所以"看得见 / 打得通 / 平台例外"三件事
  **结构上不可能分家**（此前正是"两个视图各写一遍"造成的漏读面守卫）；

- `off` ⇒ **整面拒绝**（读写都拒），`view` ⇒ 只读放行、写面拒，`full` ⇒ 放行；非法值 fail-closed；
- 菜单剪除按**节点自身 perms**（不按子树整剪），`off` 整面剪、`view` 只剪写按钮；
- 平台（`tenant_id = 0`）照常；面外 perms 一律不剪（平台专属面由
  `is_grantable_perm_with_features` 管，两条不重叠）。
- 端点侧消费点（`grep ensure_designer_` 逐点数出，**不沿用上一批的方法计数叙述**）：
  剪枝入口 `auth_service.rs:2202`；flow 读 2（`get_page:171` / `get_by_id:199`）+ 写 4
  （`add:216` / `edit:265` / `publish:302` / `remove:361`）；report 读 5
  （`get_dataset_page:266` / `get_dataset_by_id:286` / `preview_dataset:463` /
  `get_dashboard_page:593` / `get_dashboard_by_id:614`）+ 写 6（`get_dataset_sql:307` /
  `add_dataset:325` / `edit_dataset:373` / `remove_dataset:405` / `save_dashboard:632` /
  `remove_dashboard:709`）。

注册表侧新增前缀表（`governance::DESIGNER_CAPABILITY_PERM_PREFIXES`，`:699-700`）：
`flow.designer → ["flow:definition:"]`、`report.designer → ["report:dataset:", "report:dashboard:"]`。
`config.toml.example` 补**注释块**说明三档语义与"三处同尺"（cfgparity 仍是
结构体 30 / 代码键 147 / 模板键 130 / 零漂移，自检 46 条不变 ⇒ 没有借文档顺手换判据）。

**锁**：`features` 4 条（`test_designer_write_allowed_matrix`（既有）+ 本批
`test_designer_read_allowed_matrix:386` / `test_designer_menu_hidden_matches_endpoint_tier:411` /
`test_designer_prefix_table_is_live:495`）+ `governance` 3 条（`lib.rs:984` 读写面分形 /
`:1009` 最长前缀与越面归属 / `:1039` **两个视图的档位单调性**）
+ 集成 `flow_definition` / `sys_report` 两族的关闭态断言。

⚠ 一条**夹具形状的自我修正**（写进用例注释）：每个用例必须**同时**给另一个设计器能力位显式
`full`。只喂单键是错的尺——注册表默认全 off，于是"面外 perms 不得被剪"那条反证会被
**它自己能力位的默认档**剪红（实测红在 `report:dataset:list 不属于 flow.designer 的面`，
而当时前缀表是对的）。反证的作用域由"另一个能力位正开着"构成，否则它约束的是默认值而不是越面剪除。

**影响面（文档两处，按"改了实现就要同时改写着相反事实的文档"处理）**：
`switch-catalog-2026-10-05.md` 的 `flow.designer` / `report.designer` 两行与
`mode-matrix-2026-10-05.md:86-87` 原本都写着**"读面（列表/详情/预览）恒放行"**——
这句在批八十九之后是**错的**，而且错的方向是"文档保证了一个实现已经撤掉的宽松行为"，
下一个读者会据此认为读面加守卫是回归。两处的历史句子改为**带批次的过去式**
（"当时读面恒放行"）再补本批事实，而不是抹掉历史。补的时候按盘上实测数点位，不抄旧口径：

- `report.designer`：**5 个读点**（`get_dataset_page:266` / `get_dataset_by_id:286` /
  `preview_dataset:463` / `get_dashboard_page:593` / `get_dashboard_by_id:614`）+
  **6 个写点**（dataset add/edit/remove + `get_dataset_sql:307` + dashboard save/remove）。
  批十二的文档写"五个写方法"漏了 `get_dataset_sql`——它执行任意 SQL，按写面档处理才是同尺，
  这条差异是本次逐点数时才浮出来的（**"文档里的方法数"必须由 `pub async fn` + 守卫调用点对账**，
  不能沿用上一批的叙述）。
- `flow.designer`：2 读点（`get_page:171` / `get_by_id:199`）+ 4 写点（add/edit/publish/remove）。
- 两条关闭态文案的 i18n 键（`error.flow.def_designer_off` / `error.report.designer_off`）
  在 zh-CN 与 en-US 两侧同现（`locales/*.yml:144` 与 `:475`），文案写明"列表与详情同样不可用"，
  即拒绝语义**对外暴露档位而不暴露数据**（《开关规范》③）。

**存量行为影响（必须说清，不能只说"修了个缺陷"）**：

- **单机模式与平台操作者零变化**：判定第一步是 `operator_tid == 0` 直接放行，
  而单机部署里所有用户都是 tid=0（集成用例的"平台放行"对照组钉住这一支）。
- **只有"套餐里没有 `report.designer` / `flow.designer` 的租户操作者"的行为变了**：
  改造前他们能列表 / 看详情 / 打开大屏，只是写按钮 403；改造后整面 403，且菜单同步剪除
  （`report:dashboard:view` 就在前缀表里）。这是**把既有语义做实**而不是新增限制——
  注册表一直写着 `off（默认）：关闭态即安全态`，"能读不能写"从来不是任何一处声明过的档位。
- **没有留下断链**：五个读点的全部消费者只有 `handler/report_dataset_handler.rs`
  （`:34/:54/:142/:164/:191/:211`，逐点核对），**报表订阅与调度器一条都不经过这两个 service**
  （`sys_report_service.rs` / `scheduler/mod.rs` 全文无 `report_dataset_service` 引用，实测 grep 为空）
  ⇒ 投递链、定时链不受该闸影响，不存在"给用户修好可见性却把后台投递修红"。
  流程侧同理：定义读点只有 `flow_definition_handler.rs:58/:86`，而**发起流程 / 待办**这条链
  走 `sys_flow_service.rs:1048-1052` —— 它按 `FlowCode + IsLatest + Status + DelFlag +
  TenantId ∈ {0, 申请人租户}` **直接查实体**，不经过 `flow_definition_service::get_by_id`，
  所以"套餐没买设计器的租户仍能提单/审单"照旧成立（这条如果也走守卫，就是把能力位
  错用到了**运行时消费面**——设计器是"造流程"，待办是"走流程"，两面必须分开）。
- **要让租户只看不能改**：把套餐档位给到 `view` 即可（读放行、写 403、只剪写按钮），
  这正是三档取"模式"而非裸 bool 的用途（《开关规范》②）。

复跑：`md_table_guard`（67 文件，0 处）/ `doc_heading_guard`（25 份文档，无重号、无悬空引用，
33 处引用按归属核对）/ `n_claim_check`（未开工声明 0 处被证伪）三把 EXIT=0。

## 9. 项 8：浏览器存储只能经 `utils/webStorage` 这一条通道

**改造前实测 `src/**` 生产码 18 处裸 `localStorage.*` / `sessionStorage.*`，分散在 6 个文件、
三种互不相同的"防御姿势"**：

| 形状 | 站点 | 坏在哪 |
|---|---|---|
| `if (!localStorage) return` | `plugins/cache.ts`（两份复制粘贴） | 挡的是"全局对象不存在"（只在非浏览器成立）。Safari 隐私模式 / Chrome「阻止站点数据」下**读这个属性本身就抛 SecurityError**，守卫表达式自己先炸 |
| `try { … } catch { ignore }` | `CookieConsent`、`oauth.ts` | 把失败吞成"什么都没发生"：handoff 存不下仍提示"登录后自动绑定"，用户照做之后绑定**无声丢失** |
| **一处守卫都没有** | `store/modules/lock.ts`（7 处）、`routerError.ts`（2 处） | 配额满时 `setItem` 抛 `QuotaExceededError` 直接穿到调用点；`removeItem` 全仓**一处**守卫都没有 |

`routerError.ts` 那一处最说明问题：它在 `router.onError` 里读 `sessionStorage`，
于是**"chunk 加载失败"这条兜底路径自己会抛**——白屏从"资源 404"变成"兜底逻辑崩了"；
而同一个函数用 `sessionStorage` 当"最多刷一次"的循环防护：存储被禁时防护消失，
剩下的就是无限刷新（自造 DDoS）。

**落法**：新增 `utils/webStorage.ts`（读写删 + JSON 编解码，四类失败各有可观测的结局：
不可用 / 配额满 / 隐私模式拒绝 / 解析坏），18 处站点全部收敛；
**不做棘轮**——已经归零的集合签成棘轮基线等于给"下次再裸写一处"预留合法通道（前言 ⑯(c)）。

**守卫自打的现值**（`npx vitest run` 本轮）：
`[webStorage] 扫描面 500 个文件（.ts + .vue）/ 裸存储访问 0 处 / 豁免 2 条`，
活性自证覆盖 `499/500`（另 1 个无 `<script>` 区间，逐条核对过成因）。
`.vue` 只取 `<script>` 区间（模板与样式等长置空），掩码器与 force 守卫共用
`utils/e2eSuiteScanKit.ts`（两份实现必漂）。

## 10. 项 9 + 项 10：a11y 与 `rel="noopener"` 的采集面与站点

**项 9 扩面**：`a11yClickTarget.guard` / `a11yAriaExpanded.guard` 原口径只扫 `src/views`，
于是**布局、组件与 composable 里的同类站点全部在视野外**——实测 16 处
（`ThemeEditor` 的主题卡片、`EditableCell` 的可编辑单元格、`TagsView` 的右键菜单项 …）
都是"只有指针、键盘到不了"的交互控件。这一族缺陷的分布**与目录无关**，
它跟着"作者想做一个能点的容器"这个意图走（前言 ⑩ 推论"扫描器的目标面必须跟着缺陷面走"）。

**现值**（本轮由守卫自打）：
`[a11yClickTarget] 扫描面 199 个 .vue / 点击语义标签 788 处 / 其中容器型标签 62 处 / 背板豁免 4 处 / 违规 0 处`
`[a11yAriaExpanded] 扫描面 199 个 .vue / 布尔取反型点击控件 4 处 / 已声明状态 4 处（其中条件型豁免命中 1 条）/ 违规 0 处`

EP 组件白名单的收录判据只有一条：**去看它渲染出来的 DOM**——`el-tag`→span、`el-card`→div、
`el-icon`→i、`el-col`/`el-row`→div 都不在此列（它们正是本批的站点）。

**项 10**：四处 `target="_blank"` 全部没有 `rel`——`FileUpload` 的已上传文件链接、
`CookieConsent` 的隐私政策、首页产品官网、代码生成器右侧面板文档链接。后三处指向**站外**，
第一处指向用户自行部署的对象存储（文件名与 URL 都由上传者控制），同属外部面 ⇒
reverse tabnabbing 的用武之地。落法统一 `rel="noopener noreferrer"`，
但**判据只钉 `noopener`**（那才是安全属性；把 `noreferrer` 也判红会把"只补 noopener"的
合规改动误报）。绑定型 `:target="x"` 静态看不出值 ⇒ 不参与判定，但**单独计数写进凭证行**
（"绑定了 target 却看不见值"必须可归因，不得静默）：
`[blankNoopener] 扫描面 199 个 .vue / 字面 _blank 4 处 / 绑定型 :target 0 处（不参与判定）/ 违规 0 处`。

## 11. 项 15：环境性网络中断 ⇒ 本轮**不作数**（第三种结局）

**立的案**：本批第一把 deep 全量轮（`_logs/_deep_b89_full.log`，93 模块）出现一条 ❌，
取证后是 `net::ERR_NETWORK_IO_SUSPENDED` **一万五千余条 console 消息**——主机网络栈被挂起，
不是产品缺陷；M85 隔离复跑 13✅/❌0。旧的两条出路都不诚实：
登记进允许表 = 给"整站断网"配永久豁免（前言 ⑯(c)）；判 EXIT=1 = 把人支使去补登记。
与前两批同族（⑳ 整机停顿、㉑ 窗口管统计量），**第三种结局是 UNRUN**。

**落法**（通道分开、判据不动）：

1. 新增纯函数模块 `tests/e2e/e2e-env-abort.mjs`：
   `ENV_ABORT_KINDS = ERR_NETWORK_IO_SUSPENDED / ERR_NETWORK_CHANGED / ERR_INTERNET_DISCONNECTED`；
   ⚠ `ERR_CONNECTION_REFUSED` **刻意不在这三族里**——它属登录失败连击那条通道，
   两条通道不得互顶（谁都能认领 = 谁都不认领）。
2. `deep-e2e.mjs::checkConsoleErrors` 的 ❌ **保留**，凭证行补
   `（其中 N 条属环境性网络中断 ⇒ 本轮轮末判「不作数」，不是产品缺陷）`——
   摘掉 ❌ 就等于把断网读成通过。
3. `runner.mjs` 轮末：打 `🛑 本轮**不作数**…`、把 `envNetworkAbort` 计数写进
   `deep-e2e-reqstats.json`、**SKIP 棘轮基线文件不得改动**、最终 `return 2`。
4. `dataset-window.mjs::assertFullRun` 加第四道判据：缺 `envNetworkAbort` 字段（旧格式）⇒ 拒，
   `> 0` ⇒ 拒（"这是复跑一轮的活"）。下游两个判据（`request-storm`、`endpoint-coverage`）
   的夹具与用例同步补这一族。

**自检**：`e2e-env-abort.mjs --selftest` 自打 **13 条双向**；下游 `endpcov` 65 → **67 条**、
`storm` **20 组**。载体：`run-gates.py` 的 `envabortsynth` + `ci.yml` 的 doc-gates。
⚠ 这里**刻意不写"第几把"**：条目的序号会随清单增删漂移（前言 ⑬/㉘"能由工具算的数必须现打"），
现行总数只由 `python scripts/run-gates.py --count` 给、并由 `docnum` 的派生项对账两份文档。

**盘上变异两处，各自只红一条腿**：
① `windowsOverlap` 型——把"轮末判不作数"注进 `if (hasErrors)` 分支里 ⇒ **空跑**（干净模块不进那一支），
退出 0 且一句 🛑 都没有。这一支的教训单独记：**变异必须落在被执行路径的入口**，
我最初那一版差点据此写下"这条通道抓不住"；改注到函数入口后 ⇒ EXIT=2 + 🛑 落盘。
② 摘掉 `envNetworkAbort > 0 ⇒ return 2` ⇒ 断网轮照常退 0 且基线被"复证"，正是本项要消除的形状。

## 12. 项 11 + 项 12 + 项 14：汇总器自己那三条

**项 11（空选择不得读成"全部通过"）**：`overall_exit([])` 原先走 `any(...)` 恒 False ⇒ 返回 0。
而"结果为空"恰恰是最需要响亮失败的那种输入（筛选拼错、清单被清空），
它与"全部通过"在退出码上**逐字节同形**——前言 ⑧（`NaN > 容差` 恒 false）的第四个断面。
现改：空结果 ⇒ `EXIT_UNRUN`，且 `--only` 未命中在**任何门禁执行之前**拦下并给出相近真实名字
（`near_names`：拼错时给一个相近的错名字比不给人名字更坏）。

**项 12（五把从未有载体的 `--selftest`）**：`dialect_audit` / `db_state_audit` /
`sensitive_route_audit` / `config_structure_audit` / `helm_values_audit` 的自检**只写在用法注释里**，
`run-gates.py` 与两份 CI 里零条目 ⇒「判据自己坏了」这件事只能靠人偶然手跑一次才发现。
现五把进电池（排在本体之前，都是合成夹具、不进 LIVE_DB_GATES）并接 `ci.yml` 的 `doc-gates`。
本轮现打：`16 类样本`（dialect）、`SELFTEST OK：6 类损坏`（cfgstruct）、
`三类注入全部被抓到`（helmvalues）、`SYNTH_OK`（dbstate）、`真实仓当前缺口数: 0`（senit）。

⚠ **本批最重要的一条自我纠正**（详见 §16 ㊳）：接这五条时我是**改写**了本体那一行而不是新增一行，
于是五把判据的本体整轮不跑，而五条新自检条条绿、汇总打 `PASS 75 / FAIL 0`。
发现方式是收口期人肉对账 `--count` 与 HEAD 清单（70 → 75，净 +5，但预期 +10），
`config_structure_audit --gate` 手工复跑立刻抓出一条**被藏住的真实红**
（`_tmp_b89_pool_good.rs` 这条 scratch 备份的首行自称 `stepby-axum/src/db/pool.rs` ⇒ 路径↔内容同源审计 FINDING 1；
处置是删掉我自己的 scratch 文件，而不是放宽那条判据）。
现在这条做成结构不变式：`manifest_gaps()` 三查（① 每个脚本要么有本体条目、要么在
`SELFTEST_ONLY` 里带**自足理由**登记；② 登记过又出现本体 ⇒ 豁免该撤；
③ `LIVE_DB_GATES` / `BROWSER_GATES` 的名字必须是真实条目），
`run-gates.py` 真跑路径把它排在**一切执行之前**，`--selftest` 19 → **28 条双向**。
盘上变异：删掉 `("dialect", … --gate)` 那一行 ⇒ `--selftest EXIT=1` 且真跑路径打
`[FATAL] 门禁清单有结构缺口 ⇒ 本轮不作数`；还原 `diff -q` 逐字节一致 + `touch` 到当下。

**项 14（条数由清单给）**：`doc_baseline_check.py` 加**派生项**——电池条数由
`python scripts/run-gates.py --count` 现打，与 AGENTS / TESTING 同一事实对账（判红），
文档那一行不再是人抄的数。历史批次里的"65 → 67 → 68 → 70 把"是**当时那一轮的**条数，不参与对账。
本批真值：**70（HEAD）→ 80**。

## 13. 项 E1 / E6：客户端与限制值两处

**E1（AI provider）**：原先是 `.build().unwrap_or_default()`——构建失败（TLS/代理环境异常）时
`Default::default()` 给的是一个**没有任何超时**的客户端 ⇒ 上游挂住就整条 AI 链路无限等待。
本仓 fail-closed 取向禁止"取不到就换默认"。修法：退回默认客户端这件事本身可以接受（请求照样能发），
但**超时必须结构上存在**——客户端级与每请求级两处都挂（`complete_detailed` 里补 `.timeout(...)`）。
锁：`provider_must_never_build_an_unbounded_http_client` + `unbounded_build_detector_is_falsifiable`；
同批 `handler/outbound_metrics_guard.rs` 的构造点登记表补第二处 `("src/ai/provider.rs", "new")`
（新增回落构造点 ⇒ 那条"登记条目已腐化"的锁当场红，登记而不是调阈值；结局计数仍由唯一发送路径记）。

**E6（数据库限制快照）**：`db/limits.rs` 里那份 `statement_timeout_secs()` 快照**全仓没有任何消费点**，
而模块文档声称"仓库层零签名穿透读取"——**注释与事实相反**的第三例。
删掉死 getter 之后回头盘消费侧，抓出一个更值钱的洞（下面这段是收口期补的，属本项第二半）：

`statement_timeout_secs` 在 PG 与 MySQL 两条路径上都是**按原值** `saturating_mul(1000)` 下发。
两个方言的会话变量各有类型上限（MySQL `max_execution_time` 毫秒 ≤ 4294967295、
PG `statement_timeout` 按毫秒的整数上限），于是脏值（如 `u64::MAX`）越界的失败形态
**不是启动期拒绝，而是每一次建连接都报错** ⇒ 连接池全灭 ⇒ 全站 503，
而归因链上没有任何一处写着"配置"。原先唯一的夹取 `.min(3600)` 恰恰住在那份没人读的快照里。

落法：秒→毫秒的换算与上限夹取收进 `DatabaseConfig::statement_timeout_ms()` **唯一出口**
（`0` 保持 `0` = 显式关闭，夹成 1 秒等于把"关闭"读成"最严档"），两条方言路径都改走它；
`db/limits::init` 的启动日志改打**生效值** `statement_timeout_ms`（AGENTS C.7 禁止
"管理端显示 8、实际 4"这类行为分裂）；`config.toml.example` 与字段文档同步写上限与失败形态
（cfgparity 仍零漂移）。

**锁 3 条**：`test_statement_timeout_ms_bounds_absurd_values_and_keeps_zero_as_off`（5 档实测，
只调真实方法、不在测试里重算夹取式）、`db::pool::statement_timeout_flows_only_through_the_single_getter`
（**接线反查**：生产视图里 `config.statement_timeout_ms()` ≥ 2 处、裸读字段 0 处、本地
`saturating_mul(1000)` 0 处；采集面走 `prod_scan::prod_file` ⇒ 判据字面量住在 `#[cfg(test)]` 之后，
不会匹配到自己那一行）、`db::pool::wiring_judge_is_falsifiable`（坏形状三条计数 + 合规形状不报）。
**盘上变异**：把 MySQL 那一处改回 `config.statement_timeout_secs` ⇒
`statement_timeout_flows_only_through_the_single_getter` FAILED 并打
`实测 1 处`（`via_getter` 腿先红），而 `wiring_judge_is_falsifiable` 保持绿 ⇒ 两条腿互不顶班；
还原 `diff -q` 逐字节一致 + `touch`（RUN-RECIPE §3.99），复跑 2 条全绿。

## 14. 收口期判据侧修复（本批共 ①–⑤ 五条，都按根修、没有一条走登记）

**① `tenant-audit` 的 R3 候选是采集面缺的**：门禁把 `features.rs` **用例表**里的
`"report:dataset:list"` 读成"`report:` 前缀无 tid"的 medium 候选。R3 是七条规则里
**唯一没走 `stripTests` 的那一条**。修法只补采集面，判据一条没放宽。

顺着这条把 `stripTests` 也修了——它的刀口原先是 `code.indexOf('#[cfg(test)]')`，
在**整份原文**上找第一个字面量（AGENTS 前言 ⑬ 在 Rust 侧立案的那个形状，JS 侧潜伏了三批）：
注释里为过 rustdoc 而写的同名字面量会把那一行之后的**生产码**从采集面删干净。
实测本仓有 **9 个 `.rs`** 命中这一形状，其中 `src/common/outbound_client.rs` 注释在 29 行、
真属性在 114 行 ⇒ **85 行生产码从未进入任何规则视野**。现改为"逐字符等于 `#[cfg(test)]`
的属性行"处切，方向仍是"宁可多算生产码"（`#[cfg(all(test, …))]` 不截）。

`tenant-audit --selftest` 21 → **27 条**（新增 6 条含"注释不得决定刀口"与"无属性整份可见"）。
两个变异各自只红自己那条：`r3KeyHits` 摘掉生产码视图 ⇒ 红"测试样本不得凑候选"；
`stripTests` 改回 `indexOf` ⇒ 红"注释里的 #[cfg(test)] 不得成为截断点"。
还原后 `diff -q` 逐字节一致。`--full --gate` 现 **PASS**：610 文件 / 候选 8（R6=1、R8=7）/ 基线差集 0，
`结论未变 ⇒ 报告按 b84 N-32 保持原样`，diff 只有 `generatedAt` 与 `scannedFiles` 两行（607 → 610）。

**② `recover` 的未定性 1 条是判据自己的夹具**：`scripts/definitely_not_a_real_gate.py` 被
`doc_baseline_check.py:284` 当"派生命令取不到数"的反脆弱输入（断言必须回 `(None, 原因)`，
否则"算不出来"被读成"没有漂移"）。它**必须不存在**——建一个空文件就等于把反脆弱用例变成恒绿用例。
现按"逐条带自足理由"进 `recovery_gap_allow.json` ⇒ 未定性 1 → **0**（`--strict-docs --gate` EXIT=0，
文档级悬挂 36 / 已定性 36）。

**③ clippy 九处**（收口 1）：`int_plus_one`、借用类 ×3、`needless_option_as_deref`、
`collapsible_if`、`manual_contains` 等，逐条改在真实形状上（不是 `#[allow]`），
`cargo clippy -j 4 --all-targets -- -D warnings` 现 EXIT=0。

**④ 一条自己的操作失误**：脱离启动器第一次启动 deep 全量时我没把
`STEPBY_TEST_USER` / `STEPBY_TEST_PASS` 带进同一条命令（Bash 调用之间不保留 shell 状态），
套件在 `test-config.mjs` 的 import 期 fail-fast，`.exit` 忠实记 1、日志留完整栈。
按 ① 的规则 `--log` 目标必须不存在，先删四件产物再带凭据重启，段首预检打出
`入口 /static/js/index-CHiRyzE8.js / 5812101 字节 — 新鲜且服务一致` 才算真开始。

**⑤ `action-inventory` 的采集作用域在"没有页面容器类"的那些页一直是"整份文档"**（权威轮跑完后才被 `ℹ 逐页明细有 2 处差异` 牵出来）：
`collectActions` 的根写成 `document.querySelector('.app-container') || document.body`，
而 `.app-container` **只有部分视图在用**——它定义在 `src/assets/styles/index.scss:139`，`src/` 实测 **64 个文件 / 68 处命中**。
⇒ 兜底不是"恒生效"，而是**恰好在没有它的那几页生效**，那几页量的是整份文档。后果不是"多两条"而是**度量对象错**：
公告横幅与环境横幅渲染在 `layout/index.vue:25-29` 的 `.fixed-header`（navbar 之上），
于是 `关闭该公告提示` / `查看详情` 这类**全站壳层**按钮被逐页计入"这一页的动作"——
本轮实测 `/tool/build` 多出那条、`/tool/swagger` 的两条 backlog **全是同一个横幅控件**，
而分母从此随**公告发布状态**漂移（㉗"分母随数据消失"的镜像形态：分母随全局数据**出现**）。

⚠⚠ **本条第一版在这里写的是"`.app-container` 这个类在本仓不存在（`grep -rn "app-container" stepby-vue/src/` 实测为空）"——那句话是错的，而它错的方式正是本台账反复立的那条纪律**：
那条 grep 的执行目录是 `stepby-vue`，于是路径 `stepby-vue/src/` **不存在**，grep 的**退出码是 2（No such file or directory），不是 1（没有命中）**；
我只读了 stdout——空的 stdout 有两种成因，而我把"我没扫到"签成了"它不存在"。这是前言 ②「判据源缺失必须响亮失败」、
⑥「零捕获 ≠ PASS」、⑧「`NaN > 容差` 恒 false 不得读成没有退步」、⑳「没跑 ≠ 跑干净」的**同族第五面**：
**取证命令的退出码也是证据**，只读输出流等于把失败读成结论。
订正后的量法是在跑批断面里探一次（b89 收口一次性 Playwright 探针，跑完即删，不入任何清单）：
**56/56 页都取到 `.app-main`**；`.app-main` 内**没有** `.app-container` 的恰好是 `/tool/build` 与 `/tool/swagger` 两页，
且这两页连整份文档都没有该类（`doc=0`）⇒ 兜底只在这两页生效，与"净 −2 动作 / backlog −2、两条都是 `关闭该公告提示`"
**逐页一一对上**——缺陷范围由探针给出，不由 grep 的沉默给出。
修法三条同时做：① 根改成路由页面容器 `.app-main`，**取不到就交回 `{scopeMissing:true}` 而不是回落整份文档**；
② Node 侧 `pageScopeFailure(got)` 纯函数把"缺容器 / evaluate 抛错被收成 null / 形状对不上"三类都判坏，
而**合法的空动作页必须不判坏**（否则每轮必红，结局是被放宽）；
③ 口径闸排在一切内容比对之前，`EXIT=2`（UNRUN）而不是 1——"作用域坏了"没有产品缺陷可修（⑳ 的第三种结局）。
口径戳 `settled-poll-v3` → **`page-scope-v4`**，换尺与重生成基线**同批**：
新基线 `56 页 / 404 动作 / 覆盖 100% / Σt=Σc=59 / backlog 44 / stateLocked 22`
（相对旧基线净 **−2 个动作**，减的就是那两条横幅噪声；backlog 46 → 44 同因），
而**承诺面 `rowPerRoute` 逐页 0 处变化** ⇒ 换尺没有顺手改动"曾被证明存在的行内动作"那一栏（㉗ 的纪律）；
`--gate` 那一把与写基线那一把**同数**，`✅ 逐页明细与基线完全一致`、56/56 页走请求静默通道、时间兜底 0
（`_act_b89_v4_write.log` / `_act_b89_v4_gate.log`，两把 `.exit` 均 0）。

⚠ **这一条真正的教训在变异阶段，而不是在修好的判据上**：第一次盘上变异（把根改回旧形状）
`--selftest` **照常绿（EXIT=0）**。根因是我新写的反查锚点 `pageScopeAnchor = "document.querySelector('.app-main')"`
——**这个字面量本身就写在判据自己的代码里**，于是"文件里提到过 `.app-main`"恒成立，
反查判的是"有没有一处文本长这样"，而不是"采集器有没有用它"。这是 ⑬/㉘ 那条纪律的**第四个断面**
（前三次：注释决定刀口、清单自己当证据、needle 落在掩码序列内；这一次是**反查型判据的锚点由判据自己供给**）。
两条同时改才算修好：① 锚点一律**拼接**得到，源码里不出现连续字面量；
② 检查范围从整份文件**收窄到 `collectActions` 函数体**（函数体边界取"下一个顶格 `}`"，
且刻意不用哨兵定位尾部——哨兵本身就是被测对象，它缺失时边界不得跟着算歪）。
改完复验：变异 A（根退回整份文档）⇒ **两条同时红**（"锚点不在采集器里（函数体 2581 字符）" + "函数体出现整份文档兜底"）；
变异 B（`pageScopeFailure` 恒 `false`）⇒ 三条"必须判坏"的用例同时红，而"合法空页不得判坏"那两条保持绿；
还原 `diff -q` 逐字节相同 + `touch` 到当下（㉖），复跑 `--selftest EXIT=0`。
另加一条**活性正控**：反证用的旧形状夹具也必须由同一份拼接常量构造，否则"没抓到"可能只是"匹配不上任何东西"（⑥）。

## 15. 顺序与字节（㊲ 的三步在本批怎么走的）

㊲ 要治的是"权威轮测的字节 ≠ 提交的字节"。本批三步的实际执行与**为什么成立**：

① **先把钩子要做的事手动做一遍**（`stepby-vue` 的 pre-commit 是 lint-staged：`eslint --fix` + `prettier --write`）。
对本批那 52 个改动文件跑 `prettier --write` + `eslint --fix`，实际被改写的只有 **2 个文件**
= `tests/e2e/action-inventory.mjs` 与 `tests/e2e/action-inventory-baseline.json`——都在 `tests/` 面内、**不进包**。
② **产物是否需要重构建由判据回答，不由推断回答**：格式化之后立刻复跑 `build-freshness.mjs` ⇒
`✅ 产物新鲜且服务即产物：…（入口 /static/js/index-CHiRyzE8.js / 5812101 字节）`，
而这枚 chunk 与四路权威轮段首预检读到的是**同一枚**（deep 11:11:19Z / main 12:07:15Z / a11y 12:41:22Z / actgate 两轮各自自打）
⇒ 本批**不需要**重构建，也不需要为此重跑浏览器轮。反过来说：如果 prettier 真的动了 `src/**`，
"重构建 + 至少在新包上再跑一把 actgate"就是必做项（b88 §11 走的正是这条路，那一次入口 chunk 换了名）。
③ **eslint 全量 0 error / 0 warning**：本批收口抓到一条**警告**（`src/utils/webStorage.test.ts:43` 的
`'k' is defined but never used`），修法是把它改成 `_k`（该规则的允许形），
**不是**给 `--max-warnings` 开口子、**不是**加 `// eslint-disable`——警告被阈值吸收等于把这条信号从观测面抹掉（⑳ 的同族）。
④ **树哈希对账在提交那一刻做**（`git write-tree` ⇄ `git rev-parse HEAD^{tree}`），结果见 §19 的"提交面闭环"行。

⚠ 一句不自欺的话：㊲ 原本要求的顺序是"格式化 → 重构建 → 复跑门禁 → 提交"，而本批的格式化发生在四路权威轮**之后**。
这句话之所以仍然站得住，靠的不是顺序而是**两条证据**：(a) 被改写的两个文件不在采集包内（`tests/` 面），
(b) `build-freshness` 的前后两次读数逐字节相同（含 `src/**` 全部 mtime 早于产物、服务字节等于磁盘）。
如果这两条里任何一条取不到数，正确动作就是**重跑**而不是"解释过去"（⑳）。

## 16. 收口第二批：第一次 80 把全跑之后的六处红，以及它们各自的根因

第一次全量电池（`_logs_b89_battery_v4.log`，80 条凭证齐）读到 **PASS 75 / FAIL 4 / UNRUN 1**。
逐条回数之后（前言 ⑧：凡引用"汇总计数"的结论都要逐条 `--- <name> EXIT=<rc> ---` 复核），
六处非绿没有一条是产品缺陷，也没有一条靠放宽判据解决——**每一条坏在判据或文档自己的输入上**：

| # | 门禁 | 症状 | 根因（实测） | 动作 |
|---|---|---|---|---|
| 1 | `mdtable` | `TESTING.md:228` 该行 6 列 ≠ 表头 4 列 | 我在本批新写的那句里把 JS 的"逻辑或"运算符（两个连续竖线，本行刻意**不**把它原样写出来——原样写出来就正好撑破这一行，而那正是 §16 附带③ 记过的同一个错误：描述坏形状的文档自己撞进坏形状）放进了单元格，没有转义——这是 `md_table_guard` 立的同一族的第五次咬人（AGENTS 前言 ⑤） | 转义成反斜杠竖线两对，复跑 67 文件 0 违规 |
| 2 | `recover` | 代码级悬挂 6 处 | 两处**变异草稿副本** `_tmp_b89_act_orig.mjs` / `_tmp_b89_act_preB.mjs` 放在**仓根**，里面的 `./route-list.mjs` 一类相对 import 在仓根解析不到 ⇒ 悬挂。判据报的是"有人引用了这个路径但文件不在"，指的是我自己的临时文件 | 先 `diff -q` 证"草稿 == 现役文件"再删（草稿是本批造的，职责已完成）；复跑 代码级 0 / 文档级 36 全已定性 |
| 3 | `dangaudit` | 新增 1 枚不可达提交 `ed13a73`（stepby-vue） | 内容回查按 ㉙ 的分层尺做：48 个差异文件 / **1988** 条新增行 ⇒ **1985** 条在现存工作树按"归一化同行 / 同文件去空白折叠"有着落；剩 3 条逐条人工判定（1 条是 prettier 把双引号归一成单引号的合成夹具、2 条是 `deep-e2e-skip-baseline.json` 的 `generatedAt` / `note` 易变字段）⇒ **无内容缺失** | 逐枚证据写进基线 `dispositions` 并走登记通道落盘（b88 修好的那条通道本批第一次真用上）；**没做任何不可逆清理** |
| 4 | `backendlog` | 未登记 1 条 WARN | `sqlx::query` 的 `slow statement`：`SELECT COUNT(*) AS num_items … FROM "sys_frontend_error" WHERE "sys_frontend_error"."name" LIKE ?`，实测 `elapsed=1.1421332s / slow_threshold=1s`（12:26:25.145Z，恰 1 条）。慢在**谓词形状**：仓储侧是中缀 LIKE（`sys_frontend_error.rs:96` 的 `format!("%{}", like_escape(n))`），B-tree 索引结构上服务不了它，而该表实测 153135 行（遥测通道、保留期 7 天） | 新增一条**窄**条件型豁免（正则同时锚住表名与 `"name" LIKE ?` 两段相邻形状；正控=真日志恰命中 1 行，四条反证由 `node` 侧 `new RegExp` 复核全不命中），**不调阈值**（调高等于把"管理端搜索开始排队"从观测面抹掉，与 b87/b88 那三条同取向）；若这一族扩到默认列表也报，正确动作是换前缀匹配 / FTS，不是放宽这条 |
| 5 | `backendlog`（第 4 条上线后的**第二次**红） | 登记了却照旧"未登记 1 条" | **判据自己的转义层数**：JSON 里写 `\"` 解码成 JS 字符串 `\"`，`new RegExp` 把 `\"` 读成"字面引号"；而日志正文里的引号**前面带一个反斜杠**（sqlx 把 `db.statement` 当 JSON 串打），所以模式必须写 `\\"`，与同族三条一致。写浅一层的条目**永远匹配不到**，症状与"该条不存在"完全相同 | 与同族三条对齐转义，复验：真日志恰命中 1 行 + 四条反证不命中；`--gate` EXIT=0 |
| 6 | `endpcov` UNRUN | `[FATAL] 基线窗口 ≠ 本轮数据集自证窗口` | ⑩ 立的闸按设计生效：基线还停在 b88 的 08:37–09:30 断面，本轮数据集是 11:11–12:05。**差集比的是两个时间断面的库** | 与重生成基线**同批**：`--update-baseline --operlog` 之后 `--gate` 通过（基线 106 → 本轮 106，消掉 0 条、新增 0 条、`kind=todo` 0 条）；`request-storm` 同批重生（230 键 / 总 7222 次 / 口径 `density-per-nav-endpoint-v2`），复跑 `--gate` 打"基线窗口 == 本轮窗口"逐字符相等 |

另三处**不是红但必须记账**的收口动作：

- ⚠ 补记（同批第三次落盘后）：上面第 1 条那句"第五次咬人"在**本批后续轮里又咬了一次**——
  §17 N-F 行末尾写 JS 的 `||` 时没转义，`mdtable` 当场报 6 列 ≠ 4 列。这条不是新缺陷，是**同一条纪律的
  第六次生效**；把它写在这里而不是悄悄改掉，是因为"描述坏形状的文档自己撞进坏形状"这件事已经发生两次
  （§16 附带③ 是第一次），说明**只要正文需要出现竖线，就必须走"先写转义、再跑 `mdtable`"这一步**，
  它不是记忆题。
- `operlog` 用与 `backendlog` **同一窗口口径**（11:09 → 13:13Z）复跑：555 条操作 / 94 条失败 / 未登记 0 / 未命中 0 /
  条件型未触发但生产者仍在 0 / 允许表 84 条 ⇒ 无退役动作。窗口起点取 `:8080` 当前进程（PID 13784）的启动接缝 11:08:57Z **之后**，
  终点取在最后一轮浏览器收尾（12:45:57Z actgate 那把 21:09 结束）与读数时刻之间 ⇒ ㉑（统计量不得仍在动）与
  ㊱（判定窗口必须与那轮浏览器流量相交）两道闸同时成立。
- `seed_diff` **本体**（电池里只有 `seedsynth` 自检）用**当前 exe** 重建夹具后跑：`rm data/seed-check.db*` →
  `SERVER_PORT=8094` 第二实例 → `seaql_migrations` 124 条 = 仓内迁移文件数（不含 `mod.rs`）、`sqlite_master` 68 张 →
  `python scripts/seed_diff.py data/seed-check.db data/stepby.db` ⇒ **漂移 0 / 豁免 89 / PENDING 0 / 公共表 66 张 / EXIT=0**。
  ⚠ 这里踩回一个本批自己写下的配方：`seed_diff.py` 的**位置参数是必需的**（`<种子库> <运行库>`），
  我第一次只 `python scripts/seed_diff.py` 不带参数 ⇒ `SEEDDIFF_EXIT=2` 并把用法全文打到 stdout，
  那一句"结论 = 零漂移"根本没跑。**退出码 2 与"跑完了且干净"是两回事**（前言 ⑧ 的形态，这次长在我自己的收口指令上）。

## 17. 按实登记的 N 项（本批没做的，都写清"为什么现在不做"）

| 项 | 内容 | 现状与证据 | 处置 |
|---|---|---|---|
| **N-B** | 重资源闸门**刻意不做成配置段** | `common/resource_gate.rs` 的 permits 写在代码里（1/2/2/2/4），`HeavyEntry::ALL` 是指标采集面；默认安全态应由代码保证而不是由运维记得去开 | **决定，不是欠账**。要翻这个决定，先要 `stepby_resource_gate_decisions_total{outcome="rejected"}` 的实测证据（AGENTS A.2） |
| **N-D** | 外链判定的"第三种写法"——**实测六处形状，不是原先登记的两处**；形状锁仍未落 | 收口期逐条盘（`startsWith('http` / 正则 / `indexOf` 偏移三个族）：① `CommandPalette/index.vue:187` 的 `!r.path.startsWith('http')`（漏 `tel:` 与 `mailto:`，二者被当内部路径 `router.push` ⇒ 落 404 页；`//evil.com` 被 `/\/+/g` 折叠成 `/evil.com` ⇒ 不外跳）② `views/tool/help/index.vue:318` 的 `startsWith('http')` 与 `startsWith('mailto')`（漏 `tel:` ⇒ 卡片可点、可聚焦、有 `role="link"`，按下去**静默无动作**）③ `CommandPalette/index.vue:355` 的 `/^https?:\/\//i`（**这是第三处**，且与前两处互不相同：锚定 + 必须带 `//`，`tel:` 与 `mailto:` 落进 `router.push` 支）④ `layout/components/IframeToggle/index.vue:21` 的 `/^(https?:)?\/\//i`（认 `//`、不认 `tel:`）⑤ `views/tool/http-debugger/index.vue:205` 的 `!/^https?:\/\//i`（**语义不同**：这是"必须是绝对 http(s)"的入参校验，刻意不接受 `//`，不该并轨）⑥ `components/HeaderSearch/index.vue:243` 的判定本身用的是合规的 `isHttp(p)`，但**偏移量另算**——`p.indexOf('http')` 在 `isHttp` 的协议相对支里返回 -1 ⇒ `p.slice(-1)` 取到**最后一个字符**，新标签页打开的是一个单字符串 ⇒ **这一处不是口径散落，是真缺陷，本批已修**（见 §20 项 17） | b90：①②③④ 并轨到 `isExternal` / `isHttp`，⑤ 保留并注明是另一种校验；守卫与 `webStorage.guard` 同形状（真实树 0 违规 + 合成违规必抓 + `isExternal(...)` 本身不得误报）。**顺带订正本行原先的说法**：`isExternal` 现有 8 文件 / 12 处调用点（复测仍成立），但"第三种写法只有两处"这句已被上面的实测推翻——**登记数自己也要被盘**：只盘调用面、不盘旁通面，就会把"我以为只有两处"当成采集面（⑬ 的反面：锁的输入非空且形状对，对"已登记的清单"同样成立） |
| **N-E** | 重资源端点闸门**只覆盖 6 处接线 / 语义上有 40 余个候选入口**（b89 项 18 已把"新增成员忘接线"这一半变成机械锁，扩员仍属 b90） | 收口期按**终结动作**逐族盘（不是按文件归属——第一版按文件把 `restore` 读成"已挂闸"）。已挂闸的 6 处：`sys_backup_handler.rs:95/139/184`、`sys_oper_log_handler.rs:531/743`、`sys_user_handler.rs:335`。**未挂闸的候选按"已有其他防护"分三档**：① **已有等价防护，不该再叠闸**——`/ai/chat` 与 `/ai/replay`（`ai/gate.rs` 的 `inference_gate`，默认 4）、`/report/dataset/preview`（`dataset_gate` 4 permits + LIMIT 100）、webhook 重投（`webhook_delivery_gate` 16 permits，**排队**语义）、`backup/restore` 与 `ipLocation/reload*`（`lock_acquire(600)` 全局互斥）、分片上传 complete（独立 semaphore）；② **只有速率档、没有并发上限**——约 20 个 `export`（全量拉取 + Excel/CSV，多数只受 `EXPORT_MAX_ROWS=50000` 行数上限约束，5 万行级仍能把连接池与 CPU 打满）、6 个 `clean`（全表 DELETE + 锚点写）、`refreshCache` 与 `clearCacheName`（全 SCAN）、`batchGenCode`（≤20 表 ZIP）、`msg/log/retryPending/{batch}`（批量出站，**无**任何档）；③ **既无档也无闸**——`/system/report/{id}/preview`、`/system/report/sub/{id}/run`、`/monitor/alert/{id}/evaluate`（规则引擎全表评估）、`/tool/http-debug/execute`（管理员任意 URL 出网）、`/monitor/slow-sql/clear` 与 `error-log/clear` | b90 的正确动作**不是把 40 个入口全塞进 `HeavyEntry`**：A2 的取向是"耗时/重资源入口默认带并发上限"，而 ① 已经有语义不同的闸（拒绝 vs 排队在 AGENTS A.2 里刻意相反），叠第二道只会让两个闸门互相顶。落法应是：先给 ②③ 里**能耗尽资源的那几族**分组建闸（导出族、清空族、缓存重建族各一闸，而不是每端点一闸——否则 permits 表会膨胀到没人敢改），并复用项 18 那条"表与 `ALL` 双向闭合"的锁形状；`SENSITIVE_LIMIT_TIERS` 与 `HeavyEntry` 的关系要写成一张矩阵（哪个入口靠速率、哪个靠并发、哪个两者都有），否则下一批只会继续加闸而不做减闸 |
| **N-F** | 两套件里 `.app-container` 锚点**只在部分视图成立**，而改造**不是机械替换** | **数字先订正**（原写"约 134 处 / 约 15 处"其实是**行数**）：`deep-e2e.mjs` 134 行 / **167 次**、`main.mjs` 15 行 / **17 次**，另有 `action-inventory.mjs` 10 行 / 11 次（9 行注释 + 1 行是刻意拆开字面量的**反向 needle**，不属改造面）、`page-state.mjs` 3 行（其中 2 处是"内容清单成员"而不是作用域锚）、`modules/*.mjs` **0**（实测 `grep -l` 无命中）；合计 166 行 / 203 次。按**终结动作**分四类，结论各不相同：**(a) 作用域前缀 / 点击目标**（deep 约 70 行）⇒ 换 `.app-main` 等价安全——该类在 62 个视图里都是 template 唯一根（扫顶层兄弟节点 = 0），`.app-main` 多出的四个节点（breadcrumb / iframe-toggle / backtop / copyright）里**没有任何 button、input 或 EP 结构**，`.first()` 的 DOM 序也不变；**(b) 在场标记类**（deep 17 行裸 `.app-container` + 34 行并集里的一支）⇒ 换锚会把判据从"视图渲染了"**弱化**成"壳层渲染了"（`AppMain.vue:9` 连 ErrorBoundary 崩页兜底都在 `.app-main` 内），`deep-e2e.mjs:17514` 与 `main.mjs:311` 两处注释本来就写着这个顾虑；**(c) 无 Layout 页**（`/privacy`、`/network-error`）⇒ 这两页连 `.app-main` 都不存在，换锚等于删掉一支仍生效的备胎，断言**当场翻红**；**(d) 今天恒不匹配、换后才生效**的四组（`/tool/build`、`/tool/swagger`、M85 在 flowDefinition 的四条 `clickButton`）⇒ **结论会变，不是等价改写**：M85 那四条当前走的是 `deep-e2e.mjs:1465-1475` 的 DOM 兜底（把选择器整段丢掉、只取 `:has-text` 文本，再在全页 `button` 里找第一个可见的，含壳层按钮），换锚会把"无作用域点击"变成"有作用域点击" | b90 分两步：**(a)(d) 换锚**（(d) 必须先在轮次里取证新结论再落账），**(b)(c) 不换**并各自写下为什么不换。整批改完必须重跑 deep 全量（54min 权威轮）+ main + a11y ⇒ 本批不做，**不是不坏，而是改了就不能沿用已经落账的权威轮**（㊲）。本批只清掉一处**死码**：M87 里 `const box = document.querySelector('.app-container') \|\| …` 取出后从未被消费（返回对象里没有它，是"这条判据其实读的是整份文档"的化石）——删掉并把该事实写在原地，收窄到 `.app-main` 归本项 |
| **N-G** | 0 行页的数据夹具（沿用 b88 项 F） | `rowPerRoute` 的分母已经由"承诺面"守住（㉗），但 28 页本轮 0 行这一事实仍在 | 保持 b88 的定性：刻意不做成"0 行即 UNRUN"（每轮必红的判据结局是被放宽，⑯(c)），补夹具是让那一栏变好的唯一动作 |

## 18. 项 16：环境缺位的第三种结局（把 316 条同源 FAIL 读对）

§16 那次全量电池里 `libtest` / `helmmatrix` / `nginx` 三把报的是 **FAIL**，而三条的成因是同一件事：
Docker Desktop 停了，它带着本机 dev Redis 一起没了。症状的分布很说明问题——

| 门禁 | 原判据结局 | 实测正文 |
|---|---|---|
| `libtest` | `EXIT=101`，**316** 个 `---- <用例> stdout ----` 失败块 | 每一块的 panic 都是同一句 `连接测试 Redis 失败（已重试 3 次，请确认本机 Redis 可达，默认 127.0.0.1:6379）`，站点同一处（harness 的装载前置） |
| `helmmatrix` | `EXIT=1` | 7 条 `✘ […] 渲染失败：failed to connect to the docker API at npipe:////./pipe/dockerDesktopLinuxEngine` + 3 条 `✔ [反例…] 如期失败：`同一句 + 一行汇总 `HELM_MATRIX FAIL：7/10 条不符` |
| `nginx` | `EXIT=1` | 整份输出只有一行 `helm template 失败：failed to connect to the docker API …` |

FAIL 的读法是"产品坏了"。把 316 条集成用例同时读成坏，就是前言 ⑨ 说的**错误提示把人支使去把事实签反**；
而按 ⑳/㊱，环境性缺位的诚实结局只有第三种：**本轮不作数**（UNRUN，整体仍非零）+ 写出需要的动作
（⑩：只打提示、没有动作通道 = 没判）。这一族与 §11 的"环境性网络中断"是同一条纪律的两个断面——
那一条管**跑批进程内**（`runner.mjs` 轮末计数），这一条管**汇总器**（`run-gates.py` 折算）。

### 18.1 落法（四条，每条各自有反证）

1. **`env_absence(out)`：逐块归因，不按全文匹配**。按 `---- x stdout ----` 切块（前言 ㉒ 的同一条：
   并发轮次的日志只能按块归因，"整份输出里出现过这句"会把别人的失败算成环境的）。
2. **三条腿，任一不成立就不归因**（方向一律取"宁可照常红，多查一轮"）：
   ① **标记腿**——每条判定行/失败块都必须带该依赖的标记；
   ② **站点腿**——块里的 panic 必须**全部**落在 harness 装载处（用例自己抛错、消息里引用了那句文案，
   不能算成依赖没起来）；
   ③ **内容黑名单腿**——块内出现 `assertion` / `error[E` / `unwrap()` / `Expect(` ⇒ 直接不认，
   哪怕同一块也带着环境标记。
3. **`gate_outcome(rc, out)` 折算 + 主循环接线反查**。折算抽成纯函数才能双向证伪
   （PASS 不得被改判、UNRUN(2) 不得再折一次、真红原码保留），而"抽出来没人调"正是前言 ⑮ 那一族，
   所以另加一条 `own_top_level_body("main")` 反查：**只看 `main` 的函数体**里有没有调用点，
   并配一条采集面正控（函数体里必须看得见 `subprocess.run(`）——取错函数体时两条一起红。
4. **`_decode`：先 UTF-8、失败整段按 GB18030**。这是**证据通道**的修复而非判据的修复：
   电池原先固定 `encoding="utf-8", errors="replace"`，而 `helm_nginx_conf_render_check.py` 的 `print()`
   走 GBK 控制台 ⇒ 日志里落的是 `helm template ʧܣfailed to…`，中文整段成替换字符，
   **连归因要匹配的 `失败：` 都被吃掉**（前言 ⑫"证据通道自己也是判据对象"、⑯(a)"判定读的是全文"）。

### 18.2 两处由盘上变异抓回的、判据自己的洞

- **第一版把 `panicked at src\\` 写进了内容黑名单**，而 Redis 缺位时 panic 站点**本身**就写在 `src\\` 下
  ⇒ 这支分类器**结构上永远打不中**它立项要治的那把门禁。这不是"判据太松"，是 ⑯(c) 那一族：
  前置条件在这套代码里根本不成立的判据是负资产。换成**站点白名单**（且按段拼字面量，
  同 ㊴ ② 的"反向 needle 不得出现在判据源码里"）。
- **`helmmatrix` 的汇总行**：`HELM_MATRIX FAIL：7/10 条不符` 是对上面 7 条 ✘ 的**复述**，本身不携带原因；
  把它也算进"必须被解释的失败行"，同样永远打不中。现只把 `✘` / `失败：` 当**逐用例判定行**，
  残留口径按实登记在源码注释里：若某脚本把唯一原因只写在 `FAIL` 行里，本轮不归因 ⇒ 照常红（安全方向）。
- 还有一条自曝：自检里 `env_absence(_ENV_HELM_ALL)[0] == "docker"` 在"分类器恒 None"这一变异下
  **崩在 TypeError**——退出码仍是 1，但"红在哪条"丢了（㉙ 那条 `IndexError` 自曝的第二个断面）。
  改成"读不到也给名字"的写法（`… if got else "<分类器对 docker 夹具返回 None>"`），
  复验同一变异：现在点名两条正控而不是崩。

### 18.3 证伪与复验（全部盘上，改在被真正执行的那份文件上，还原 `diff -q` 逐字节一致）

`--selftest` 由 **28 → 47 条双向**（条数由脚本自打），九组变异各自只红自己那条腿：

| 变异 | 红在哪条 |
|---|---|
| 摘掉站点腿 | 环境：有标记但 panic 落在产品码里 ⇒ None |
| 摘掉标记腿 | 环境：装载处 panic 但消息里没有标记 ⇒ None |
| 摘掉内容黑名单 | 环境：块里同时出现标记与 assertion ⇒ 黑名单先赢 |
| 分类器恒返回 None | 两条正控同时红（redis 夹具 / docker 夹具），不再崩栈 |
| 摘掉"窄路至少要有一条失败行" | 环境：日志只是提到过这句 ⇒ 不得归因 |
| 摘掉主循环的折算接线 | 接线：主循环必须真的调用折算函数 |
| 折算对非 fail 分支也生效 | 折算：PASS 不得被改判 + UNRUN 不得再折一次（两条同时红） |
| 反查取错函数体 | 接线反查 + 采集面正控（两条同时红） |
| 解码只按 UTF-8 | 解码：GBK 字节里的 `失败：` 必须还原成可匹配文本 |

**真日志三条断面**（把 `_logs_b89_battery_final.log` 按段切出来直接喂给 `env_absence`，
不是只看合成夹具）：`libtest` ⇒ `('redis', 316)`；`helmmatrix` ⇒ `('docker', 10)`（7 条 ✘ + 3 条
`✔ … 如期失败：`，汇总行按 §18.2 排除）；`nginx` ⇒ `None` —— 那一份日志产在解码修复**之前**，
读到的正是乱码，所以 `None` 是**如实**的（修复后该行含 `失败：`，由 `_ENV_NGINX_ALL` 这条同源夹具代证）。

**依赖起来之后的复跑**（Docker Desktop 14:30:16Z 起来，`docker ps -a` 里 dev `stepby-redis` 已 Up healthy）：
`helmmatrix PASS 6.1s` / `nginx PASS 1.2s` / `libtest PASS 135.9s`（`1724 passed; 1 ignored`，
`integration_tests::` 唯一名 **339** 条，与 §19 记的断面同数）⇒ 三把红的成因确为环境，不是回归；
本轮没有把任何一条 FAIL 洗成绿——**绿是自己跑出来的**，归因通道只在真的缺依赖时才生效。

## 19. 终值表（本批全部权威断面，全部取自已提交字节或同批重跑）

| 面 | 终值 | 来源与对账 |
|---|---|---|
| 门禁电池 | **80 把：PASS 80 / FAIL 0 / UNRUN 0**（最终字节上整跑 763s，`_logs_b89_battery_final2.log`；此前一版 `_logs_b89_battery_v5.log` 是 78/0/2，那两把 UNRUN 是 `backendlog` / `operlog` **未给窗口**——按设计"没给就 UNRUN，不读别的轮次冒充"） | 逐条回数 `--- <name> EXIT=<rc> ---`：**80 条凭证、EXIT=0 共 80**（前言 ⑧：凡引用汇总计数必须逐条复核，两次的 78+2 也是这么定的）。补跑时把窗口交给滚动文件 `logs/app.log.2026-10-24` ⇒ 与 §19 下面那行的读数**逐字同数** |
| 环境归因通道 | 本轮 `ENV_ABSENT` **0 条** | 依赖齐时这支分类器必须**静默**（它只在真的缺依赖时才说话）；能说话的那一面由 §18.3 的九组盘上变异与真日志三条断面作证 |
| `libtest` | **1725 passed / 1 ignored**，`integration_tests::` 唯一名 **339** | b89 项 18 之后在最终字节上整跑 153.52s EXIT=0（+1 = `wiring_gap_detector_catches_both_directions`，逐条点名）；依赖起来后的第一次单跑是 1724/135.9s，两数相差的正是那一条新锁——**取数一律按本轮实测，不沿用上一把**（⑩） |
| 前端单测 | **116 文件 / 1402 例**（`Duration 22.49s`） | b89 项 17 之后由 runner 给（1397 + 5：HeaderSearch 20→23 与 validate +2）；用例数只能由 runner 给（㉘），本批不做静态行数对账 |
| `actgate` | 56 页 / 行内动作面 **100.0%**（分母固定 59）/ `✅ 逐页明细与基线完全一致` | 电池内 308.1s EXIT=0 —— 这一条顺带补上 ㊲ 的"浏览器面必须有新字节上的一轮"：提交之后 `actgate` 又在最终字节上跑了一遍 |
| 后端日志判据 | 窗口 `2026-10-24 11:09 → 13:13` UTC：窗口内 **2425** 条 / 扫描 46 / 已登记 46 / 未登记 0 / 非 tracing 0 / 未命中 0 / 条件型未触发但生产者仍在 8 / 停顿 0 / 允许表 **24** 条 | 与 §16 第 4、5 条同一窗口，复跑仍 EXIT=0；㊱ 的相交闸由 deep 全量自证的 11:11–12:05 窗口满足 |
| 失败操作判据 | 同窗口：555 条操作 / 94 条失败 / 未登记 0 / 未命中 0 / 条件型未触发 0 / 允许表 84 条 | ⚠ 第一次只给 `HH:MM` 被判 EXIT=2「窗口必须是 YYYY-MM-DD HH:MM:SS」——**判据红在自己的输入格式上**，补齐秒之后 EXIT=0；与 §16 末尾那条 `seed_diff` 位置参数的教训同族（提示语必须写到动作粒度） |
| deep-e2e | 93 模块 / 1366✅ / ❌0 / 32 SKIP / 3251.3s | `_logs/_deep_b89_full3.log`（`.exit`=0）+ `deep-e2e-reqstats.json` 两源互证；对 `full2` 跑 `deep-verdict-diff` 翻转 0 |
| main | 144 功能 / 1265 断言 / ❌0 / 8 SKIP | `_logs/_main_b89_full2.log`（`.exit`=0），逐条求和与汇总行同源 |
| a11y | 56 路由 / PASS 560 / FAIL 0 | `_logs/_a11y_b89_r1.log`，逐路由求和 = 汇总行（剔除同形汇总行） |
| 提交面闭环（㊲） | `stepby-vue` 两枚：**`d699fd5`**（提交前 `git write-tree` = `c478cf024ef4718230a61bd67d5b2e37f935b209` ⇄ 提交后 `HEAD^{tree}` **逐字符相同**）与 **`ef25b2f`**（`8ff40097184cc15bea4c23afe7e2afff77651478` ⇄ 同一枚）⇒ lint-staged 在两次提交时都**一字未改**；`stepby-axum` 一枚 `8e57f0a902e6fa4d6d8624993cdf3dc9a88325fd` ⇄ 同（该仓无改写型钩子，等式平凡成立，仍然按同一口径记） | 这是 ㊲ 立的判据第一次在本仓**连续两次**落账。附：提交前 `prettier --check` 对全部改动文件打 `All matched files use Prettier code style!` ⇒ 树哈希相等是**预期**而不是运气；两次提交之间 `src/**` 的改动都要求重构建，已由 §20.3 那一行接管 |
| 悬挂提交 | 合计 **19 枚**、无新增；b89 三枚逐枚带证据：`ed13a73`（分层尺：1988 行 / 1985 有着落 / 3 条人工判定）、`c591ac8` 与 `9df63c9`（**树哈希**尺：枚的 `^{tree}` 与提交后 `HEAD^{tree}` 逐字符相同、与 HEAD 差异文件数 0）⇒ 均**无内容缺失** | **推论（本批新发现，值得写进纪律）**：㊲ 那条"提交前后树哈希必须相等"一旦成立，lint-staged 备份的内容回查就**退化成一次哈希比对**——两条原本各自独立的纪律（"被测字节 == 提交字节"与"备份有没有落下内容"）在同一个事故面上咬合。比 b86 §12 那四把尺（133 文件 → 602 行 → 70 行 → 13 行）便宜得多，因为它比的是**树**而不是行。**没有做任何不可逆清理**（`git gc --prune` 禁止，b86 N-5）。⚠ 登记时踩到一次键形态：`dispositions` 的键必须是**完整 40 位 SHA**，写 7 位短号会被读成"证据为空"（报错诚实，但把人多支使了一步 ⇒ 写在动作粒度，⑩） |

## 20. 收口第三轮：两项落地（项 17 / 项 18）与其影响面闭环

§17 那张"本批没做"的表盘完之后，有两项**当场就能做完且不需要重跑权威轮**，另有三项（N-E / N-F / N-D 的守卫）按实留在 b90。区别不是工作量，是**改了会不会让已经落账的权威轮作废**。

### 20.1 项 17：`HeaderSearch` 的协议相对外链是真缺陷，而掩盖它的那条通道是恒绿的

盘 N-D 时抓出的不是"口径散落"而是**坏行为**：`change()` 无条件 `p.slice(p.indexOf('http'))`，
用意是剥掉"http 出现在串中间"时的前缀；但 `isHttp` 认三支，其中**协议相对 `//host` 一支里根本没有
`http` 这四个字符** ⇒ `indexOf` 返回 `-1` ⇒ `slice(-1)` 取到**最后一个字符**，
`window.open` 打开的是一个单字符串。另一半：`validate.ts` 的注释明写"同时处理以 `//` 开头的"，
而 `validate.test.ts` 的 `isHttp` 五条用例**一条都没覆盖这一支**——注释声称的能力没有断言钉住（⑮：
写过的字段必须有生效路径；这里是"写过的注释必须有用例"）。

**更值得记的是取证过程中的第二次自曝**：给该组件加"内部路径必须走 `router.push`"这条正控时，
`hoisted.push` 一次都没收到——原因不是组件不走 push，而是**测试 mock 的是 `@/router`，
而组件用的是 auto-import 的 `useRouter`**（实测 `auto-imports.d.ts:80`：
`const useRouter: typeof import('vue-router').useRouter`）⇒ 那条 mock **从未生效**，
这个文件里所有关于 `push` 的断言（含一条 `not.toHaveBeenCalled()`）都跑在一条不存在的通道上。
改 mock `'vue-router'` 之后，负控与正控两侧才第一次真的受约束。这与 ㉓（夹具形状 ≠ 产出形状）
同族，但更隐蔽：**夹具不是形状错，而是接在了被测方不用的模块上**。

落法与证伪（三步都可复跑）：

| 动作 | 结果 |
|---|---|
| `pindex === -1 ? p : p.slice(pindex)`（协议相对整串交出去；中间出现 http 的剥前缀行为**刻意保留**） | 新增三条走**真实点击通道**的用例（点 `.search-item`，不直接调内部函数）⇒ 该文件 20 → **23 条** |
| 变异 A：把修复改回 `p.slice(pindex)` | 起初**三条同红**——后两条是级联：断言失败时用例尾句 `mockRestore()` 跑不到，下一条 `vi.spyOn` 拿回**同一枚带着历史调用的 spy** ⇒ `toHaveBeenCalledTimes(1)` 命中 2 次。补 `vi.restoreAllMocks()` 进 `afterEach` 后复跑 ⇒ **恰红 `//host` 那一条**，22 passed |
| 变异 B：摘掉 `validate.ts` 的 `startsWith('//')` 支 | 三条红（两条单元断言 + 依赖 `isHttp` 为真的组件用例），证明这两支是**同一条事实的两端**而不是两条独立口径 |

`isHttp('//')` 与 `isHttp('///')` 一并签进用例（形状边界，不是安全声明）。
全量 vitest 由 runner 给数：**116 文件 / 1402 例**（1397 + 5，其中 3 条在 HeaderSearch、2 条在 validate）。

### 20.2 项 18：接线反查的采集面改由 `HeavyEntry::ALL` 派生

这是 b90 项 N-E 的**前置锁**，不是 N-E 本身。原先 `heavy_entries_are_wired_into_handlers_before_their_work`
的 `cases` 是**手写的五条三元组** ⇒ "给 `ALL` 加了第六个成员、但忘了接进 handler 也忘了在这里登记"
这件事**结构上抓不到**——反查表照常绿，因为它只对自己那五条负责（症状与 ㊳ 那条
"跑着跑着被替换掉了"同族：判据的采集面由判据自己的字面量供给，见 ㉔ 的第四个断面）。

落法：抽 `wiring_gap_messages(entries, registry)` 纯函数，两个方向都判（`ALL` 有而表无 ⇒ 点名哪个成员；
表有而 `ALL` 无 ⇒ 点名哪条腐化），真实树那条继续跑逐成员的"取闸必须排在重活之前"与三个 handler 文件的覆盖面；
另加 `wiring_gap_detector_catches_both_directions` 六条合成双向（闭合正控 / 缺一条必须点名 /
表外一条必须点名 / **两侧同时坏必须报两条** / 空表不得读成闭合 / `ALL` 成员数 canary）。
`cargo test --lib` ⇒ **1725 passed / 1 ignored**（1724 + 1），`integration_tests::` 唯一名仍 **339**。

顺带清掉 §17 N-F 那一处死码（M87 的 `box` 取出后从未被消费），并把"该判据读的是整份文档"写在原地。

### 20.3 影响面闭环：这两项改完之后，哪些证据必须重取、哪些沿用

| 侧 | 事实 | 处置 |
|---|---|---|
| 后端 exe | 唯一改动是 `#[cfg(test)] mod tests` ⇒ 二进制**不进**测试码。重建前后两枚 exe 逐字节对账：**29 字节 / 109,384,192（2.651e-07），6 个区间** = PE `TimeDateStamp`(0x100) + 内嵌 `build_ts=1792826624 → 1792847786` 的 5 位数字 + 三处 RSDS/PDB 的 GUID+age ⇒ **`.text` 一字节未变** | ㉕ 的那把尺第二次管用：电池里 `libtest` 的新鲜度腿要求重构建，而重构建的**唯一**产物差异是元数据 ⇒ 本批已落账的 deep/main/a11y 权威轮**不是**"测的是旧码"（前提是生产 `.text` 未变，这一点由字节区间作证，不由推断作证） |
| `:8080` 进程 | Windows 不允许覆盖正在运行的 exe（首次 `cargo build` 报 `failed to remove file … 拒绝访问 (os error 5)`）⇒ 必须停进程再构建 | 停 PID 13784 → 构建 → `node start-backend.mjs` → **新 PID 23312**，`/health` 回 `db UP / redis UP`（顺带证明 §18 那三把红的成因确为环境，Redis 起来后一切正常） |
| 前端生产码 | `HeaderSearch/index.vue` **真的改了** ⇒ 内嵌包必须重建：`npm run build:embedded` → 覆盖 `stepby-axum/frontend-dist/`；入口 chunk 由 `index-CHiRyzE8.js`（5,812,101 B）换成 `index-CNUTgHuU.js`（**5,812,110 B，+9 字节**）——与"只是重新构建"不同，这一次字节数也变了，正是生产码改动的下游 | ㊲ 的"浏览器面必须有新包上的一轮"：deep **M22（HeaderSearch 所在模块）在新 chunk 上单跑 16✅ / ❌0**，段首预检打的就是 `入口 /static/js/index-CNUTgHuU.js / 5812110 字节 — 新鲜且服务一致`；`actgate`（56 页真实交互，308s）在随后的最终电池里再跑一遍。不需要重跑 deep 全量：**被改的组件只有 M22 与 main 的搜索类用例消费它**，而那两处的判据（`搜索结果` / `可见`）与外链分支无关；这条边界写在 §20.3 而不是藏在注释里 |
| 后端日志判据的输入文件 | 换用滚动文件 `logs/app.log.2026-10-24`（跨度 `00:00:30Z → 15:31:32Z`，含 deep 全量那一段）而不是 §16 的 tee 文件 `b89_r1.log` | **结论量逐字同数**：窗口内 2425 / 扫描 46 / 已登记 46 / 未登记 0 / 非 tracing 0 / 未命中 0 / 条件型未触发但生产者仍在 8 / 停顿 0 / 允许表 24 ⇒ 两份输入互为两条独立证据（㉑ 的"必须有一个外部数对得上"），同时满足 ㊱ 的相交闸 |
| `operlog` | 第一次只给 `HH:MM` ⇒ `EXIT=2`，判据打"窗口必须是 YYYY-MM-DD HH:MM:SS" | 补齐秒 ⇒ 555 条操作 / 94 条失败 / 未登记 0 / 未命中 0 / 84 条允许表 / EXIT=0。这是 §16 末尾 `seed_diff` 位置参数那条教训的**同族再现**：跑批指令本身也是判据的输入，**退出码 2 不是"跑完了且干净"** |
