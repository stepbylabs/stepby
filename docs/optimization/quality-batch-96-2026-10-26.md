# 批九十六：授权树套餐同尺、操作者 ID 严格解析、控件面守恒与公告失败态

- 批次：b96（2026-10-26）
- 上游：b95 台账 §9.3 的已知边界（租户角色授权树未按套餐白名单裁剪）+ b94 台账 §9 的继承项
  （b88 N-H 非行内控件面无闸）+ 本批全仓扫描（操作者 `sub` 裸解析的 fail-open 形状、
  顶部公告把"加载失败"显示成"暂无公告"、日志导出任务创建失败被 `.ok()` 吞掉）
- 范围：`stepby-axum`（菜单树/权限剪除、Operator 解析单一事实源、导出任务留痕）、
  `stepby-vue`（公告失败态、action-inventory 控件面守恒）、根仓（台账/基线）
- 不做：N-91-1（非 commit dangling 对象，无提交元数据可判、`git gc --prune` 不可逆）、
  b88 N-I（测试库单轮积压，回收面只能由"谁产生的"界定，当前 2h 后自愈）、
  `parse_id_list` 上限提高（全部调用点批量语义 <1000，更大批量应走分页/任务化）

## 1. 结论先行

| 项 | 结论 | 证据 |
|---|---|---|
| 授权树与保存侧同尺（N-96-1） | 租户角色授权树在能力位/平台专属过滤之外，再按 `sys_tenant_package.menu_ids` 裁剪——读侧与保存侧 `ensure_menus_in_package` 共用同一份白名单实现。"可授予但不在套餐内"的节点不再出现在树里，消除保存时的一次性 403 | `get_menu_tree_select_scoped`；`prune_unassignable_menus`；`it_role_assign_tree_respects_package_whitelist`（树含 101、不含 100；保存 100 ⇒ 403、保存 101 ⇒ 200） |
| 空目录剪除不再吞菜单（N-96-1 派生） | 剪枝只清理**空目录**（M）：C 菜单的 perms 在自己身上，按钮被能力位全部剪掉时页面仍应可授权（否则"只读角色"连页面都拿不到）。同一缺陷也存在于 getRouters 的 `prune_capability_gated_menus`，一并修 | `prune_unassignable_menus` / `prune_capability_gated_menus`；`test_prune_capability_keeps_menu_whose_buttons_are_all_gated` |
| 操作者 ID 严格解析（N-96-2） | 新增 `Operator::user_id_i64()`：非数值 `sub` ⇒ 401，严禁回落 `None`（`None` 在数据范围服务里等于"不过滤"）。替换 5 个本地 `parse_user_id` 与 11 处 `user_id().parse().ok()`/`unwrap_or(0)`；常驻形状锁扫描 `src/handler` 防回归 | `middleware/auth.rs`；`operator_user_id_parse_is_strict_and_fails_closed`；`handler_layer_never_parses_operator_sub_directly`（变异：塞回一处裸解析 ⇒ 点名文件行） |
| 控件面守恒（N-96-3 / b88 N-H） | `action-inventory` 基线 `perRoute[path].k` 记非行内按钮名集合；`--gate` 判"基线有过的按钮本轮必须在场"，页面消失/0 行/控件被删三岔分因；缺 `k` 的旧基线走 UNRUN + 迁移通道 | `action-inventory.mjs`；自检新增 8 条双向；盘上变异（`missing=[]`）恰红两条；基线同批重生成后 `--gate` 逐页一致 |
| 公告加载失败态（N-96-4） | `notice` store 增加 `loadFailed`（失败留痕、保留旧列表、成功清除）；HeaderNotice 失败且无数据 ⇒ 错误文案 + 重试（不再显示"暂无公告"），有旧数据 ⇒ 列表上方"可能不是最新 + 重试" | `store/modules/notice.ts`；`HeaderNotice/index.vue`；store 单测 1 条 + 组件 2 条；zh/en 文案 |
| 导出任务静默失败（N-96-5） | `create_task(...).ok()` 改为失败 WARN（任务类型 + 错误，不落 PII），导出仍走同步路径；"任务中心没有这条导出"从此可查 | `sys_oper_log_handler.rs` |

## 2. 授权树 ∩ 套餐白名单（N-96-1）

### 2.1 立案事实

b95 把菜单定义面收成平台专属，并把只读授权树按"可授予"过滤（平台专属/tier2）。但保存侧还有第二道门：
`ensure_menus_in_package`（§27.6 生效点①）要求授权菜单 ⊆ 套餐白名单。读侧没接这道门 ⇒ 租户管理员
能看到并勾选"可授予但不在套餐内"的菜单，保存时整单 403，理由不在页面上。
AGENTS 铁律①要求"读侧与写侧必须共用同一租户谓词"，这一处正是它的反例。

### 2.2 落法

1. `get_menu_tree_select_scoped(tenant)` 同时取 `tenant_features_conn`（能力位）与
   `package_menu_whitelist_conn`（套餐白名单，`None` = 不限制）；
2. `prune_unassignable_menus(tree, features, whitelist)`：节点 blocked = 有 perms 且不可授予，
   或自身 id 不在白名单；**只清理空目录**，C 菜单即使按钮被全部剪掉也保留；
3. 与保存侧共用 `package_menu_whitelist_conn`（本来就同时服务 `ensure_menus_in_package`），
   没有第二份解析。

### 2.3 判据

`it_role_assign_tree_respects_package_whitelist`（集成，真实路由栈 + 隔离库）：

- 夹具：套餐 `menu_ids = {1,101}`（101 = `system:role:list`，1 = 其祖先目录），租户绑定该套餐；
- 读侧：`GET /system/menu/treeselect` 200，含 101，不含 100（`system:user:list`，白名单外）；
- 写侧：`POST /system/role` 带 `menuIds=[100]` ⇒ **403**（`菜单 100 不在当前租户套餐范围内`）；
  带 `menuIds=[101]` ⇒ 200；
- 可证伪：忽略白名单 ⇒ 第一条读到 100；摘掉保存侧校验 ⇒ 第二条从 403 变 200。

派生缺陷（同批修复）：旧剪枝用"有子节点但全被剪光 ⇒ 连自身一起丢"，对 C 菜单是错的
（页面 perms 在自己身上）。实测现象：上面夹具里 101 的按钮全被白名单剪掉 ⇒ 101 被丢弃 ⇒
整棵树成了空数组。现只对目录（M）执行该规则；getRouters 的 `prune_capability_gated_menus`
有同一形状，一并修并配 `test_prune_capability_keeps_menu_whose_buttons_are_all_gated`。

## 3. 操作者 ID 严格解析（N-96-2）

### 3.1 立案事实

数据范围服务把 `operator_user_id: None` 定义为"无操作人上下文 ⇒ 不过滤"（fail-open，见
`sys_dept_service::list_exclude` 的注释）。handler 层此前有 5 个本地 `fn parse_user_id`（返回
`Result`）与 11 处 `operator.user_id().parse().ok()` / `unwrap_or(0)`。后者在 `sub` 畸形时把
"拒绝"降级成"不做数据范围过滤"或"user_id=0"，是结构性的越权形状（当前签发路径 sub 恒为数值，
所以今天不可达；但任何新的令牌来源/迁移一旦改变 sub 形状，第一反应就是静默越权）。

### 3.2 落法

- `Operator::user_id_i64() -> Result<i64, AppError>`：解析失败 401（复用
  `error.auth.user_id_parse_failed`），文案不落 sub 值；
- 全部 handler 站点改走该方法（含 `monitor_online` 的 `unwrap_or(0)`）；删除 5 个本地副本；
- `user_id()`（字符串）保留：流式/审计等确实需要原值的地方继续用，但"转数值"只有一条路。

### 3.3 判据

1. `operator_user_id_parse_is_strict_and_fails_closed`：`"42"` ⇒ Ok(42)；`"alice@example.com"`
   ⇒ Err(401) 且 message 非空；改回 `unwrap_or(0)` / `.ok()` 两种退化都换不过去。
2. `sub_parse_detector_is_falsifiable`：合成文本里 1 处函数定义 + 1 处裸解析必须抓 2 条，
   注释与合规写法不得计入。
3. `handler_layer_never_parses_operator_sub_directly`：扫 `src/handler/**/*.rs`（≥20 文件自证），
   命中即点名文件:行。**盘上变异**：往 `sys_pat_handler.rs` 追加一处裸解析 ⇒ 恰红并打印
   `sys_pat_handler.rs:283`；还原后 `diff -q` 逐字节一致并 `touch` 到当下。

## 4. 非行内控件面守恒（N-96-3 / b88 N-H）

**尺**：按钮身份 = (路由, 归一后的按钮名)。基线 `perRoute[path].k` 记去重升序集合；
`--gate` 判"基线有过的身份本轮必须在场"。分因三岔：页面消失 / 0 行（提示配夹具或用例）/
仍有数据行（控件被删或用例文案变了）。增长允许，不设绝对下限（缺一个按钮就是一次入口变更）。
缺 `k` 的旧基线 ⇒ EXIT=2（UNRUN），`--update-baseline` 的口径迁移通道落盘。

实现要点：`toolbar` 已跨 tab 按名字去重合并（b88 `/tool/build` 8→6 正是这个成因，不是丢失）；
`curControls` 与 `curRows` 分开采集——"这页现在有几个按钮"与"这页曾经被证明有几个行内动作"
问的不是同一件事。逐页对账（信息项）也把 `k` 纳入，否则"一页换掉一个按钮而聚合不变"时
仍会打印"完全一致"。

自检 6 条双向（顺序不敏感、空页合法、增长不拦、页面消失点名、0 行仍报、缺栏通道）+
缺栏前缀 + 分因可执行；盘上变异 `missing=[]` ⇒ 恰红两条、EXIT=1，还原逐字节一致。
同一批重生成基线（404 动作 / 覆盖 100% / backlog 44 / stateLocked 22 与旧值一致），
`--gate` 打印"逐页明细与基线完全一致"。

## 5. 公告加载失败态（N-96-4）

`refreshTopNotices` 失败时列表保持空（或旧数据），调用方 `.catch(() => {})` ⇒ 用户看到
"暂无公告"。现改为：

- store 增 `loadFailed`：失败置 true 并继续上抛（调用方可感知），成功置 false，**不清空旧列表**；
- HeaderNotice：加载中 → 失败且无数据（错误文案 + 重试）→ 空态 → 列表（若失败则列表上方
  显示"可能不是最新 + 重试"）。重试与挂载/展开共用 `refreshNoticeQuietly()`；
- i18n 新增 `layout.headerNotice.loadFailed`（zh/en 成对）。

单测：store 失败留痕/旧数据保留/成功清除/clearAll 复位 1 条；组件失败空态与旧数据两种 2 条
（`vitest` 下 EP 未注册，`el-empty.description` 以属性出现，故断言 html + 文本两路）。

## 6. 导出任务静默失败（N-96-5）

`sys_oper_log_handler` 的 `create_task(...).await.ok()` 改为 match：失败 `tracing::warn!`
（`task_type=operlog_export` + 错误链），导出继续走同步路径。行为不变、可观测性补齐。

## 7. 未落地项（本批分析后仍不做）

| 项 | 结论 | 理由 |
|---|---|---|
| N-91-1 非 commit dangling blob/tree | 不做清理 | 无提交元数据、无"内容是否着落"的判定对象；`git gc --prune` 不可逆，处置留人工裁定 |
| b88 N-I 测试库单轮积压 | 不做 | 作用面只能由"谁产生的"界定；现有 2h 后自愈的回收通道已覆盖跨轮泄漏，单轮保留是失败现场 |
| `parse_id_list` 上限 1000 | 不改 | 全部调用点批量语义 <1000；更大批量应走服务端分页/任务化，提高上限只是把 OOM 风险往后挪 |
| N-F/N-G 采集面迁移（N-90-3） | 不做 | 改 N-F 必须重签 deep 全量；与本批无依赖 |
| 授权树显示"套餐未包含（禁用）"而非隐藏 | 不采用 | 禁用节点若仍被 `getCheckedKeys` 带上会 100% 保存 403；隐藏 + 读写同尺是唯一不会产生假入口的形态 |

## 8. 验证与基线

### 8.1 本批实测（收口轮断面）

| 门禁 | 本批结果 |
|---|---|
| 后端 `cargo test -j 4 --lib` | **1759 passed / 1 ignored**（电池内 192.81s；`--list` 1760；`integration_tests::` 唯一名 348；+5 / 消失 0 = 套餐树集成 1 + Operator 严格解析 3 + 空目录剪枝 1） |
| `cargo clippy -j 4 --all-targets -- -D warnings` | EXIT=0 |
| `cargo fmt --all --check` | EXIT=0 |
| `-p migration` / `-p governance` | **12 passed / 24 passed**（各自 EXIT=0） |
| 前端 vitest | **125 文件 / 1457 例**（EXIT=0，电池内 22.99s；+3 例 / 0 文件 = HeaderNotice 2 + notice store 1） |
| 前端 vue-tsc / eslint | EXIT=0 |
| 主套件全量单轮 | **1257 ✅ + 8 SKIP + ❌0 = 1265**（`_logs/b96_main_final.log`；入口 `index-Bj4qN9Ky.js` / 5,822,814 字节；会话 09:56:21–10:28:29 UTC；数据集 full=true / planned=attempted=144 / zero=[] / envAbort=0） |
| deep 全量单轮 | **93 模块 / 1366 ✅ / ❌0 / 32 SKIP / 3131.2s / EXIT=0**（`_logs/b96_deep_final.log`；自证窗口 09:03:47.907–09:56:04.658 UTC，full=true / planned=attempted=93 / zero=[] / totalVerdictRows=1398 / envAbort=0；93 条模块结束行求和 1366/0） |
| a11y | **56 路由 / PASS=560 / FAIL=0 / EXIT=0**（`_logs/b96_a11y_final.log`，10:28:48–10:33:19 UTC；逐路由 56 行求和 == 汇总行） |
| action-inventory | 56 页 / 404 动作 / 覆盖 100% / 点击证据 338 / backlog 44 / stateLocked 22 / Σt=Σc=59 / 56:56 落定；基线新增 `perRoute.k` 并同批重生成，`--gate` 逐页一致（电池 `actgate` 段） |
| backend-log / oper-log | **backendlog 4682 条**（INFO 4588 + WARN 92 + ERROR 2）/ 扫描 94 / 已登记 94 / 未登记 0 / 非 tracing 0 / 未命中 0 / 允许表 24；**operlog 1111 条操作 / 188 失败 / 已登记 188 / 未登记 0 / 允许表 83**（窗口 06:54:50–11:00:00Z，`_logs/b96_backendlog_final2.log` / `_logs/b96_operlog_final2.log`） |
| 其余数据集判据 | clickfail deep 9 条失败 / 1 条未救回 / 3 类（已登记 1、未登记 0）/ main 0；console 11/11、主通道 16、兜底 0；endpcov 106/106 已签名（kind=todo 0），基线按本批 deep 窗口同批重生成（`_logs/b96_endpoint_update_final.log` / `_logs/b96_endpoint_gate_final.log`）；storm 230 键无退步（总 7210，1 项近零密度留痕不判） |
| 80 把电池 | **PASS 80 / FAIL 0 / UNRUN 0（899s，`_logs/b96_gates_final.log`；80 条 `--- <name> EXIT=0` 凭证逐条回数）**；电池内 endpcov 106/106、tenant 534 文件/8 候选、linkaudit 426 路由/65 表/344 API/133 页、viewreach 144/0/0/0、sensroute 0、docnum 12 项 + 派生 1 |
| seed_diff | **漂移 0 / 豁免 89 / PENDING 0**（夹具按当前 exe 重建：`seaql_migrations` 127 = 仓内迁移文件数（`mod.rs` 不计）、`sys_menu` 252、`sqlite_master` 68） |

### 8.2 产物与新鲜度（最终字节轮）

- 收口前 `prettier --check` 发现 6 个改动文件未规整（`HeaderNotice/index.vue`、`index.test.ts`、
  `notice.test.ts`、`RUN-RECIPE.md`、`action-inventory.mjs`、`action-inventory-baseline.json`）。
  按 AGENTS ㊲ 的顺序**先格式化、再重建、再在最终字节上跑门禁**：`prettier --write` →
  `vue-tsc`/`vitest`/`eslint` 全绿 → `npm run build:embedded` 覆盖 `stepby-axum/frontend-dist`。
- 第一轮（格式化前构建）与最终轮的结论量逐项相同（main 1265 / deep 1366 / a11y 560 / actgate 404），
  入口 chunk 由 `index-CLKmKa4d.js` 换名为 `index-Bj4qN9Ky.js`，两枚字节数同为 **5,822,814**
  （格式化只动空白，压缩后长度不变）；`build-freshness --base-url=http://127.0.0.1:8080`
  报"产物新鲜且服务即产物"，main/deep/a11y/actgate 四段段首预检各自读到同一枚入口。
- 后端未改动、未重建未重启（单进程 PID 34812，06:54:50Z 启动），日志 `stepby-axum/logs/b96_r1.log`；
  `backendlog` 窗口 06:54:50–11:00:00Z 同时覆盖两轮浏览器套件与电池 actgate。

### 8.3 已知边界

- 控件面守恒只覆盖主文档工具栏；iframe 内部（`/tool/swagger`）不在采集面，承 b88 N-H 剩余部分；
- `Operator::user_id_i64` 只收紧"字符串转数值"这一层；数据范围语义本身（`None` = 不过滤）
  保留给确有内部调用场景的服务签名，handler 层已无 `None` 入口；
- 套餐白名单为 `None`（无套餐 / 菜单未配置）时授权树不裁剪，与保存侧同口径（不限制）。

## 9. 提交与树哈希（三仓）

| 仓 | 提交 | 树哈希（提交前 `git write-tree` == 提交后 `HEAD^{tree}`） |
|---|---|---|
| stepby-axum | `de90e16` feat(security) | `61d278489a867038ecefb636026dc8131f9be925` |
| stepby-vue | `0aeb461` fix(ui+e2e) | `c5f4511f86ab731167b5ae848db1e4971afbf3b3` |
| 根仓 | 首个提交（代码/文档/两处子仓 gitlink） | `7faefd53cc862cbdb89526cd69d294d17187db00` |

- 三仓提交前 `git write-tree` 与提交后 `git rev-parse HEAD^{tree}` 逐字符相同 ⇒ 钩子一字未改
  （`stepby-vue` 的 lint-staged 仍留下了备份对象，见 §10；其 tree 与 HEAD 同值）。
- 最终字节轮：`prettier --write` 归一 6 个文件后重建 embedded 产物（入口 `index-Bj4qN9Ky.js` /
  5,822,814 字节），main / deep / a11y / actgate 全部在该产物上跑完；本台账所有数字取自最终字节轮
  的日志与数据集。首轮（格式化前构建）与最终轮结论量逐项相同，只有入口 chunk 换名。
- 根仓紧随后的文档补记提交 `f0ec519`（悬挂基线 `archived` 26 枚 + 本 §9/§10 回填）：
  提交前 `git write-tree` 与提交后 `HEAD^{tree}` 同为
  `866251727809169d252a19119347f73a980b018a`。

## 10. 悬挂提交

- 本批 `stepby-vue` 提交 `0aeb461` 时 lint-staged 新增一枚 `git stash create` 备份
  `652c75ac23fc16eeb12bcc37f09266f2efd6bc69`：其 `^{tree}` = `c5f4511f86ab731167b5ae848db1e4971afbf3b3`
  = 提交后 `HEAD^{tree}`，且 `git diff --name-only 652c75a HEAD` = **0 文件**
  ⇒ 结构上不可能携带未提交内容，无需分层回查。
- 处置：以旧归档 tip `c757092` 与该备份为父生成归档提交
  `3d4bd5742a084470d4b3dddc7cf2856bc055e6c8`（tree = `HEAD^{tree}`），
  `refs/archive/lint-staged-backups` 前移；`archived` 25 → **26 枚**逐枚 `rev-list` 核对，
  三仓 `git fsck --dangling --no-reflogs` 的 dangling commit 全为 **0**
  （非 commit 残留按实：root 0 / axum 1 tree / vue 35 blob + 5 tree，承 N-91-1）。
- `--update-baseline` 带逐枚证据登记（`dispositions` 26 枚）后 `--gate` 通过；
  `--selftest` 保持 **30 条双向**。没有做任何不可逆清理（`git gc --prune` 一律禁止，b86 N-5）。
