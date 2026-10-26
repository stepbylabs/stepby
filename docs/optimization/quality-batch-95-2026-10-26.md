# 批九十五：菜单定义平台面、权限键格式闸、破坏性区间清理与角色横向越权收口

- 批次：b95（2026-10-26）
- 上游：b94 台账 §6 的继承项 + 本批立项勘察（`sys_menu` 全局表却对租户可写、菜单写面可写入 `*:*:*`、操作日志区间清理单侧缺省会删全部、角色授权三条写路径只校验“人同租”不校验“角色同租”、三处配置页加载失败仍可用默认值覆盖服务端）
- 范围：`stepby-axum`（路由拆分 + 服务门禁 + 一次性迁移 + 单测/集成测试 + 采集面审计）、`stepby-vue`（三个配置页失败态 + 页面单测 + e2e 执行完整性闸接线）、根仓（敏感路由审计采集面、台账/基线）
- 不做：b88 N-H/N-I 继承项；`git gc --prune`（不可逆，留人工裁定）

## 1. 本批结论先行

| 项 | 结论 | 证据 |
|---|---|---|
| 菜单定义面平台专属（N-95-1） | `sys_menu` 是全局表（无 `tenant_id`），菜单**定义面**（列表/详情/新增/修改/排序/删除）整组挂 `platform_only_guard`；`system:menu:` 登记进 `PLATFORM_ONLY_PERM_PREFIXES`，由一次性迁移窄撤销 role 2 与存量租户角色的授权。租户 `getRouters` 同步剪除菜单管理（展示层与请求层同口径） | `router/sys_menu_router.rs` 拆分；`common/tenant.rs` 前缀表；`m20261026_000003_platform_only_menu_manage.rs`；`it_tenant_router_tree_prunes_menu_management` |
| 租户角色授权树不被误伤（N-95-2） | 只读菜单树（`treeselect` / `roleMenuTreeselect`）**不挂**平台守卫：租户管理员给本租角色分配菜单必须读它。把整组圈掉会让角色页的树静默变空（前端 catch 成空数组），保存时把角色授权整体清掉。租户可见面由服务层按 `is_grantable_perm_with_features` 过滤——与保存前门禁同一把尺，勾得上的就是存得下的 | `get_menu_tree_select_scoped`；`prune_ungrantable_menus`；`it_tenant_menu_tree_is_scoped_not_blocked` |
| 权限键格式闸（N-95-3） | 菜单新增/修改在服务层拒绝通配符与任意分隔符（只允许 ASCII 字母数字与 `:` `_` `-`）。`*:*:*` 会直接命中超管短路，一次菜单编辑即可把普通角色变成超管 | `common/perm_format.rs` 3 单测；`ensure_menu_perm_format`；`test_menu_chain` 7b（新增与修改两条路径 400 且原值不变） |
| 操作日志区间清理（N-95-4） | `DELETE /monitor/operlog/clean` 的时间范围**两端必填**：单侧缺省会被解释成“从该侧起的全部”（只给 begin 删到今天、只给 end 删掉全部历史）。`end` 按本地日含全天（次日零点不含为上界），起止倒置 400，拒绝路径一行不删；两端空白串视同未提供，走 30 天保留期 | `clean_oper_logs_by_range`；`has_range` 判定；`range_cleanup_rejects_partial_bounds_without_deleting`、`range_cleanup_includes_the_whole_end_day`、`it_operlog_clean_partial_range_is_rejected_and_keeps_rows` |
| 角色授权横向越权（N-95-5） | `selectAll` / `cancelAll` / `cancel` 三条写路径除“目标用户同租”外，还必须校验**目标角色同租**——否则租户可把平台角色或他租角色挂到本租用户身上；读面（角色详情 / 角色菜单树）同样加租户边界，数据范围只回答“能看哪些角色”，不回答“角色属于哪个租户” | `ensure_role_in_operator_tenant`；`get_role_by_id_scoped`；`test_role_auth_user_cross_tenant_role_is_rejected`（写面三路径 + 读面两路径，含同租正控） |
| 配置页加载失败态（N-95-6） | AI 配置 / OSS 存储配置 / IP 定位三页：加载失败必须显示错误条并可重试；AI 与 OSS 表单在未成功读到服务端配置前**锁定且禁止保存**——否则表单里的默认值（`enabled=false`、空 endpoint/bucket）会被写回配置，一次加载失败就能清空 AI 配置或打瘫上传链路；IP 定位的“刷新成功”必须等两路都真的成功 | 三个视图 + `aiConfigPage.test.ts` 4、`uploadConfigPage.test.ts` 3、`ipLocationPage.test.ts` 3 |
| e2e 执行完整性闸统一（N-95-7） | “全量轮跑完了”的判据抽成 `dataset-window.mjs::executionCompletenessGaps` 单一实现：`full`、计划=入场、零判定模块、整轮环境性断网四条**收集全部缺口**。deep/main 的 click 与 console 数据集补齐四个字段；点击判据与 console 豁免判据不再各自只判 `planned==attempted`；主套件的 `full` 排除分片轮、入场数由事实计算 | `dataset-window.mjs`；`runner.mjs`；`main.mjs`；`click-failure-audit.mjs`；`console-allowlist-audit.mjs`（自检 34 / 30 条双向） |
| 敏感路由审计采集面（N-95-8） | 审计变更路由注册在 `src/audit/router.rs`（由 `router/mod.rs` merge 进同一张表），只扫 `src/router/` 会把这一面整体排除。现纳入采集面并配**采集面自证**：向 off-router 文件追加同类写路由必须同样被抓 | `scripts/sensitive_route_audit.py`；`--selftest` 三条（src/router / src/audit / 移除后回归）；`--strict` PASS |

## 2. 菜单定义平台面与角色授权树（N-95-1 / N-95-2）

### 2.1 立项事实

`sys_menu` 没有 `tenant_id`：它是**全平台唯一**的菜单定义表。b95 之前租户操作者能调用 `/system/menu/*`，于是：

1. 租户可改任意菜单的 `perms`，写成 `*:*:*` 时会直接命中 `middleware/permission.rs` 的超管短路；
2. 租户可把平台专属菜单挂进自己的授权面，影响的不只是本租户；
3. `getRouters` 的展示层已经按 `PLATFORM_ONLY_PERM_PREFIXES` 剪除，但 `system:menu:` 不在表里 ⇒ 菜单管理对租户**可见且可写**。

### 2.2 落法

1. `PLATFORM_ONLY_PERM_PREFIXES` 增加 `system:menu:`（14 项），一次性迁移 `m20261026_000003_platform_only_menu_manage` 按完整清单窄撤销 role 2（新租户管理员模板源）与 `tenant_id <> 0` 的存量租户角色授权。
2. **路由拆分**（关键取舍）：`menu_routes()` = 平台定义面 + 角色授权只读树。定义面（`list` / `{id}` / POST / PUT / updateSort / DELETE）整组挂 `platform_only_guard`；只读树（`treeselect` / `roleMenuTreeselect`）不挂。
   - 为什么不能整组圈：角色页 `handleAdd` / `handleUpdate` 调这两个接口，`getRoleMenuTreeselect` 的失败被 `.catch(() => ({ menus: [], checkedKeys: [] }))` 吞掉 ⇒ 编辑角色时树为空，保存会把 `menuIds` 写成空数组，**静默清空该角色的全部授权**。这不是“更安全”，是数据破坏。
3. **服务层过滤**：`get_menu_tree_select_scoped(caller_tid)`：
   - `caller_tid == 0` ⇒ 全量；
   - 租户 ⇒ 取 `tenant_features_conn`，先 `build_tree` 再 `prune_ungrantable_menus`（判据 = `is_grantable_perm_with_features`，与角色保存前 `ensure_menus_filter_coverage` 同源），空目录一并移除。
   - 必须先组树再剪：对平铺列表剪时 `children` 恒空，目录看不出“子节点被剪光”，会以空目录留在下拉树里。
4. `treeselect` 与 `roleMenuTreeselect` 都从 `Operator` 取 `tenant_id()`；后者再经 `get_role_by_id_scoped` 校验角色归属（见 §5）。

### 2.3 判据

- `it_tenant_operator_forbidden_on_platform_only_endpoints`：清单加入 `/system/menu/list`，租户 403、平台 200。
- `it_tenant_menu_tree_is_scoped_not_blocked`：租户读 `treeselect` **必须 200**（403 会让角色页清空授权）；树中必须保留 `system:role:list`（101），必须不含 `system:menu:list`（102）与 `monitor:cache:list`（113）。
- `it_tenant_router_tree_prunes_menu_management`：租户 `getRouters` 不含 `/system/menu`。
- `common_role_never_holds_platform_only_menus_on_either_path`：新装（完整迁移）与存量升级（基线条 + 全兜底）两条路径终态均不持有平台专属；对照组 148/3622 仍在。
- `platform_only_prefixes_match_migration_lists`：常量 14 项必须全部出现在最新迁移，`LATEST_SRC` 已推进到 `m20261026_000003`。

## 3. 权限键格式闸（N-95-3）

`common/perm_format.rs::is_well_formed_perm` 是**纯谓词**（错误文案由调用方决定），菜单写面与种子契约测试共用同一把尺——避免“测试合法、线上可写”的漂移。规则：非空，且只允许 ASCII 字母数字与 `:` `_` `-`；`*` 被刻意排除（它只属于超管内部标记）。

落点：

- `SysMenuService::add_menu` / `edit_menu` 在按 `menu_type` 规则收敛之后调用 `ensure_menu_perm_format`；
- 非法值 ⇒ `400 error.menu.perm_format_invalid`（中英双语）；
- `menu_perm_contract.rs` 原先复制了一份同样的谓词，现改为 `use crate::common::perm_format::is_well_formed_perm`（单一事实源）；
- 单测三支：正常键通过、通配/空白/斜杠/换行/空串拒绝、**可证伪控制组**（把 `*` 换成普通字符必须通过，证明不是“整串都拒”的退化实现）。

集成测试 `test_menu_chain` 7b：新增 `*:*:*` ⇒ 400；把既有菜单改成 `*:*:*` ⇒ 400 且库中原 `system:itMenu:list` 未被改动。

## 4. 操作日志区间清理（N-95-4）

### 4.1 立项事实

`clean_oper_logs_by_range` 原实现把单侧缺省解释成“该侧不设边界”：

- 只给 `beginTime` ⇒ 删除 `begin` 至今（不含 `end` 边界）；
- 只给 `endTime` ⇒ 删除全部历史到 `end`。

两种都不是调用方能表达的意图，而接口会返回“清理成功”。另外 `end` 原先把**当日零点**当上界，清理“到 10-04”实际只删到 10-04 00:00，当天其余行全部幸存。

### 4.2 落法

- 服务层：两个边界必须同时提供且非空白，否则 `400 error.oper_log.range_both_required`；`parse_query_date` 后 `end_exclusive = end + 1 day`，上界取 `end_exclusive - 1ns`（覆盖 end 当日）；`begin >= end_exclusive` ⇒ `400 error.oper_log.range_invalid`。
- Handler 侧与 service 同口径：`has_range` 只在“至少一侧非空白”时成立；两端空白串 ⇒ 走 30 天保留期清理，**不得退化成清空全部**。
- 锚点登记仍走 `register_anchor_and_delete`（手动区间清理与保留期清理同一条防篡改链编排）。

### 4.3 判据

- `range_cleanup_rejects_partial_bounds_without_deleting`：只给开始 / 只给结束 / 两端空白 / 起止倒置，四条都 400 且表内行数不变。
- `range_cleanup_includes_the_whole_end_day`：以服务端自己的 `parse_query_date` 为锚构造 01:00 / 12:00 / 23:00 / 次日 01:00 四行，清理 `10-04..10-04` 必须删 3 行、次日行幸存（避免测试机时区参与判定）。
- `it_operlog_clean_partial_range_is_rejected_and_keeps_rows`：HTTP 级两条单侧 400 + 空白串回落保留期（`affected=0`）+ 目标行仍在。

## 5. 角色授权横向越权（N-95-5）

### 5.1 立项事实

三条写路径原先只校验**目标用户**属于操作者租户，没校验**角色**归属：

- `selectAll`：租户可把平台角色（`tenant_id=0`）或他租角色授予本租用户；
- `cancelAll` / `cancel`：租户可解除他租角色的授权（跨租写入）。

“人没跨租”不等于“权限没跨租”。读面同理：`GET /system/role/{id}` 与 `roleMenuTreeselect` 只应用数据范围（`data_scope=1` 的租户管理员可读任意角色），数据范围不表达租户归属。

### 5.2 落法

- 新增 `ensure_role_in_operator_tenant(operator_tid, role_id)`：角色不存在 ⇒ 404；`tenant_allowed` 不通过 ⇒ 403；平台 `tid=0` 放行全部租户（代管）。
- 三条写路径在原有“用户同租”之外调用该函数；`cancel_auth_user` 的服务签名增加 `operator_tid`，handler 传入 `operator.tenant_id()`。
- 新增 `get_role_by_id_scoped(role_id, operator_user_id, operator_tid)`：先租户边界再数据范围；`sys_role_handler::get_info_by_id` 与 `sys_menu_handler::role_menu_treeselect` 改走它。

### 5.3 判据

`test_role_auth_user_cross_tenant_role_is_rejected` 用合成 `tid=5` 令牌（主体仍是超管，`*:*:*`，从而 403 只可能来自租户校验）：

1. 正控：同租角色 + 同租用户 ⇒ `selectAll` 200 且 `sys_user_role` 真落库；
2. 三条写路径 × 平台角色 / 他租角色 ⇒ 一律 403，且**不得留下**任何绑定行；
3. 同租角色仍可 `cancel` ⇒ 拒绝面只针对“角色跨租”，不是把功能整体关掉；
4. 读面：同租 `roleMenuTreeselect` 200 且菜单树非空；跨租的 `roleMenuTreeselect` 与 `GET /system/role/{id}` 均 403。

## 6. 配置页加载失败态（N-95-6）

三页的共同缺陷是“失败被吞成空/默认值，而写入口仍然可用”：

| 页面 | 失败后的真实后果 | 修法 |
|---|---|---|
| AI 助手配置 | 表单保留 `enabled=false`、空 `baseUrl/model`，保存会把 `sys.ai.*` 整段写空并关闭 AI | `loaded` 门控：未成功读取前保存按钮 disabled、表单 disabled、`onSave` 早退；失败亮错误条并可重试；重试成功恢复可保存 |
| OSS 存储配置 | 空 endpoint/region/bucket 写回 `sys.upload.s3.*`，上传链路直接打瘫 | 同上；同时 `el-empty` 只在“读成功但无数据”时出现，失败不得伪装成“暂无数据” |
| IP 定位 | `loadStatus` / `loadConfig` 各自吞错，`Promise.all` 永远 resolve ⇒ 网络故障也弹“刷新成功”，页面保留旧值 | 两个 loader 返回 `Promise<boolean>`；只有两路都成功才提示成功，否则置 `refreshError` 并显示错误条 + 重试 |

单测共 10 例（AI 4 / OSS 3 / IP 3），覆盖：失败态可见、表单锁定、保存不发请求；成功态恢复；失败后重试成功；IP 两路一真一假不得提示成功。

## 7. e2e 执行完整性闸统一（N-95-7）

### 7.1 立的案

`endpoint-coverage` / `request-storm` 早已通过 `assertFullRun` 判四件事，但**点击判据与 console 豁免判据各自只判了 `modulesPlanned === modulesAttempted`**：

- “进了模块却一条判定都没有”的空跑轮与“干净轮”在数据集里同形；
- 整轮环境性断网（b89 实测 15720 条 `ERR_NETWORK_IO_SUSPENDED`）期间“没有失败”是“没跑到”，同样与干净轮同形。

这两条通道恰好是这两个判据的**结论面**（“0 条未登记点击失败”“0 条未豁免噪声”）。

### 7.2 落法

1. `dataset-window.mjs`：把四道闸抽成 `executionCompletenessGaps(dataset, label) -> string[]`（**收集全部缺口**而不是抛第一条）；`assertFullRun` 保留抛出版签名，内部复用。
2. `runner.mjs`：deep 的 click 与 console 数据集都补齐 `modulesWithZeroVerdicts` / `envNetworkAbort`（与 reqstats 同一份执行完整性事实）。
3. `main.mjs`：click 数据集补齐 `modulesPlanned`（本轮选中的功能数）/ `modulesAttempted`（其中真的产出了判定的功能数）/ `modulesWithZeroVerdicts` / `envNetworkAbort`；`full` 排除 `--shard`（分片是子集，且分片轮改写 `main-clickfails.incremental.json`，不得顶替全量主文件）。
4. 两个消费方：
   - `click-failure-audit.mjs` 删除自写的 `full` 单判，改调共享函数；
   - `console-allowlist-audit.mjs` 删除自写的 `planned==attempted` 单判，改调共享函数。
5. 自检双向：点击 34 条（新增提前终止 / 零判定 / 环境断网 / 旧格式缺字段四条 + 全零放行对照）；console 30 条（新增零判定 / 环境断网 / 旧格式缺字段三条）。

## 8. 敏感路由审计采集面（N-95-8）

`/system/audit-change/*` 注册在 `src/audit/router.rs`，由 `router/mod.rs` 的 `merge` 挂进同一张路由表。审计原先只遍历 `src/router/*.rs`，这一面整体不在采集视野内——今天恰好只有 GET，所以没有漏判；但“今天没有敏感写端点”与“这个文件不在视野里”是两件事。

落法：

- 采集面增加 `src/audit/router.rs`；文件缺失 ⇒ `SystemExit`（采集面会静默缩小，必须由人改脚本，不得放行）；
- `--selftest` 增加**采集面自证**：向 `src/audit/router.rs` 追加一条合成写路由（`DELETE /zz/audit/unlock/{userName}`），必须被抓到；移除后回归基线。没有这条，旧实现照样能通过 `src/router` 的那条合成用例。

实测：`--selftest` 三条全绿；`--strict` 381 条路由 / 命中敏感面 58 条 / 已登记档位 56 条 / 缺口 0。

## 9. 验证与基线

### 9.1 本批实测（b95 收口轮断面）

| 门禁 | 本批结果 |
|---|---|
| 后端 `cargo test -j 4 --lib` | **1754 passed / 1 ignored**（独立跑 187.28s；电池内 155.30s） |
| `cargo clippy -j 4 --all-targets -- -D warnings` | EXIT=0 |
| `cargo fmt --all --check` | EXIT=0 |
| `-p migration` | 12 passed |
| 前端 vitest | **125 文件 / 1454 例**（24.80s，EXIT=0） |
| 前端 eslint / prettier | 改动文件 EXIT=0 |
| 主套件全量单轮 | **1257 ✅ + 8 SKIP + ❌0 = 1265**（`_main_b95_full.log`；数据集 `full=true / planned=144 / attempted=144 / zero=[] / envAbort=0`） |
| deep 全量单轮 | **93 模块 / 1366 ✅ / ❌0 / 32 SKIP**（3010.0s，`_logs/b95_deep_full.log`；数据集自证 `full=true / planned=attempted=93 / zero=[] / envAbort=0`；SKIP 32 == 棘轮基线） |
| a11y | **56 路由 / PASS=560 / FAIL=0**（`_logs/b95_a11y.log`；逐路由 56 行求和 == 汇总行 `总计：PASS=560 FAIL=0`） |
| action-inventory | **56 页 / 404 动作 / 覆盖 100.0% / 点击证据 338（83.7%）/ backlog 44 / stateLocked 22 / Σt=Σc=59 / 56:56 落定（请求静默 56、时间兜底 0）**；`✅ 逐页明细与基线完全一致`（`_logs/b95_actgate.log`，电池内 300.9s） |
| backend-log / oper-log | backendlog 窗口 04:01:12–05:36:00Z：**2187 条**（INFO 2141 / WARN 45 / ERROR 1）/ 未登记 0 / 非 tracing 行 0 / 允许表 24；operlog 同窗口：**555 条操作 / 94 条失败 / 未登记 0 / 允许表 83**（`_logs/b95_gates_inner.log`；两条 SSRF 登记按 `msg` 正则合并后 84 → 83，理由未放宽） |
| 80 把电池 | **PASS 80 / FAIL 0 / UNRUN 0**（615s，`_logs/b95_gates_outer2.log` + `_logs/b95_gates_inner.log`；电池内 libtest 1754 / vitest 125 文件-1454 例 / actgate 404-100%-44-22 / backendlog 2187 / operlog 555-94 与本表逐项同源） |
| seed_diff | **漂移 0 / 豁免 89 / PENDING 0**（`_tmp_b95_seed_diff.log`；夹具 13:34 由当前 exe 重建、晚于 exe 12:00，迁移账本齐全，非陈旧夹具） |
| 结构审计 | link-audit PASS（426 路由 / 65 表 / 344 API / 133 页）；tenant-audit `--full --gate` PASS（534 文件 / 8 候选）；view reachability 144/144；sensitive route `--strict` 缺口 0 |

### 9.2 产物与新鲜度

- 嵌入式构建入口 `index-Dya62oJf.js` / **5,821,990** 字节；`build-freshness --base-url=http://127.0.0.1:8080` 报“产物新鲜且服务即产物”；
- main 与 deep 段首预检读到同一枚入口（同一份产物）。

### 9.3 已知边界

- 租户角色授权树按 `is_grantable_perm_with_features` 过滤，**未**额外按套餐白名单裁剪：套餐白名单在保存时的 `ensure_menus_in_package` 仍然生效，树里可能出现“可授予但不在套餐内”的节点，保存时会被 400。把白名单也搬进树需要把 `package_menu_whitelist` 接到读路径，属另立项（当前不构成越权，只影响一次交互）。
- `PLATFORM_ONLY_PERM_PREFIXES` 只约束授权，不改变平台侧能力；菜单定义面在平台视角继续可用（能力全备、默认安全）。

## 10. 提交与树哈希（三仓）

按 ㊲ 的顺序先手跑钩子要做的事再提交：`stepby-vue` 的 lint-staged 覆盖面是 `*.{ts,tsx,vue,js,mjs,cjs}` + `*.{css,scss,json,md}`，提交前对 18 个改动文件跑 `prettier --check` 与 `eslint` 均 EXIT=0（无改写），因此权威轮测的就是提交的字节；三个仓库的"提交前 `git write-tree`"与"提交后 `HEAD^{tree}`"逐字符相同，独立坐实钩子在提交时一字未改。

| 仓库 | 提交 | 提交前 `git write-tree` = 提交后 `HEAD^{tree}` |
|---|---|---|
| `stepby-axum` | `57c6e28eef5195e58a23a97d6413819aa8fd05f0` | `61cef178fbe64fd2614022c84616599734467c9e` |
| `stepby-vue` | `a73c0e28c60183e9838f6ec6569ac58502053a8f` | `b3f477057dac28d6ade2f7d0d6d1136997de0901` |
| 根仓 | `bc60d83dd22d251755c3ebdcb5b67b390321c9fc` | `d62b3117edd6010d3f35cb023e836cd65ec9ccec` |

## 11. 悬挂提交

- 审计口径：`python scripts/dangling_audit.py`（三仓只读，可达性 `--branches --tags`，不用 `--all`；不带 `--lost-found`）。**提交前**：root 0 / axum 0 / stepby-vue 0 枚不可达提交，`archived` 24 枚经归档引用 `rev-list` 核对。
- **三仓提交后**：root 0 / axum 0 / stepby-vue **新增 1 枚**——`dc2d133a7d666f5e664e43232a9df9a60b7d4bc0`（`a73c0e2` 提交时 lint-staged 的 `WIP on main` 备份）。内容定性：`git rev-parse dc2d133^{tree}` 与提交后 `HEAD^{tree}` 逐字符相同（`b3f477057dac28d6ade2f7d0d6d1136997de0901`），`git diff --name-only dc2d133 HEAD` 为 **0 文件** ⇒ 结构上未携带任何未提交内容；这与上表"树哈希不变"互为两条独立证据。
- 归档：以旧归档 tip `c17b7ef08e4a26e161cc65ab72bcffbad39ea71e` 与 `dc2d133` 为父、tree 取 `HEAD^{tree}` 生成 `c7570924394c798ddc131249d0d1cce98a891c27`，`refs/archive/lint-staged-backups` 前移至该提交；`archived` 24 → **25 枚**，`dispositions` 24 → 25（逐枚带自足证据）。
- 复判：`dangling_audit.py --update-baseline` 与 plain 判定均 EXIT=0，打印"归档引用覆盖 archived 段登记的 25 枚提交（逐枚 `rev-list` 核对）"；三仓 `git fsck --dangling --no-reflogs` 的 dangling commit 均为 0（非 commit 残留按实承 N-91-1）；未做任何不可逆清理。
