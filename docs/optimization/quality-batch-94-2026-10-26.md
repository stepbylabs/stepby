# 批九十四：报告大屏写权限拆分、批量 ID 严格解析与报告/确认交互收口

- 批次：b94（2026-10-26）
- 上游：b93 台账 §6 的继承项 + 本批立项勘察（报告大屏写操作挂在读权限下、共享 ID 解析器静默丢弃畸形项、确认框取消在 async 处理器里逸出、报告两页失败态不可见、redis-rs 500ms 内部超时截断应用配置）
- 范围：`stepby-axum`（迁移 + initialize 兜底 + 路由权限表 + 形状锁 + 共享解析器 + Redis 连接管理器超时 + 真实角色集成测试）、`stepby-vue`（报告设计器/运行态可靠性、确认框布尔出口、页面单测）、根仓（tenant-audit R3 采集面、台账/AGENTS/TESTING/基线、悬挂审计）
- 不做：N-90-3（N-F/N-G 采集面迁移，改 N-F 必须重签 deep 全量）；b88 N-H/N-I 继承项；N-91-1 的 `git gc --prune`（不可逆，留人工裁定）

## 1. 本批结论先行

| 项 | 结论 | 证据 |
|---|---|---|
| 报告大屏写权限（N-94-1） | `POST /report/dashboard`（新增/保存）与 `DELETE /report/dashboard/{dashboardId}` 由读权限 `report:dashboard:view` 改为 `report:dashboard:edit` / `report:dashboard:remove`；菜单新增 F 按钮 4149/4150，4148 只承载查看键；迁移窄撤销 common(role 2) 对两个写按钮的授权，initialize 只做幂等补齐与文案收敛 | `m20261026_000002_report_dashboard_write_perm.rs`；`initialize/menu.rs`（MENUS 4148-4150）；`PERM_ROUTE_TABLE`；形状锁 `non_get_routes_must_not_use_read_only_perms`；集成测试 `test_report_dashboard_write_perm_and_strict_id_list` |
| 批量 ID 解析（N-94-2） | 共享 `parse_id_list` 从"静默丢弃非法项"改为**整批可判定**：空项/非法项/超 1000 项一律 `Err` ⇒ 400；38 处调用点（27 个文件，含 3 处原先内联 `filter_map(...ok())`）全部改为 `?` 传播。旧语义 `1,abc,2 → [1,2]` 会让删除端点"按畸形输入删掉一部分"却返回成功 | `src/utils/mod.rs`；`common/error.rs` 的 `From<ParseIdListError>`；`locales/{zh-CN,en-US}.yml` 的 `error.common.id_list_*`；HTTP 实测见 §3.3 |
| 确认框取消泄漏（N-94-3） | 4 个页面 10 处 `const ok = await proxy?.$modal.confirm(...)` 改为 `confirmAction()`：取消/关闭折叠为 `false`，不再让 rejected Promise 从 async 事件处理器逸出成 `unhandledrejection`（会被前端错误监控记录） | `src/utils/confirm.ts` + `confirm.test.ts` 3 例；tenant/scim/tenant-nav 四页 |
| 报告页可靠性 | 设计器与运行态两页：列表/布局/数据集加载失败各自亮错误条并可重试；布局失败清空旧画布；保存/删除/新建失败不弹成功且 loading 复位；删除确认取消不发请求；设计态入口与写按钮按 `report:dashboard:edit` / `:remove` 显隐；**先发后到的过期响应不得覆盖当前画布**（两页都加 `selectedId` 归属校验） | `views/report/designer/index.vue`、`views/report/view/index.vue`；`designerPage.test.ts` 4 例、`viewPage.test.ts` 5 例 |
| 既有并行假失败（redis-rs 500ms） | redis-rs 1.7.1 的 `ConnectionManagerConfig::default()` 把 `response_timeout` 定为 **500ms**、`connection_timeout` 定为 1s，应用层 `[redis] cmd_timeout_secs = 3` 永远走不到 ⇒ 全量并行时登录的 TOTP 状态 GET 偶发 `共享态后端操作失败: timed out` → fail-closed 503。改为用应用配置构造 ConnectionManager（命令 3s / 建连 5s），配置模板里"负载尖峰可调高"从此成立 | `src/db/redis.rs::connection_manager_config` + 2 条单测；修复前 `cargo test --lib` 1742/1743（唯一红），修复后 1745/0/1 ignored |
| tenant-audit R3 采集面 | R3 把 `src/integration_tests/**` 当生产码扫描（该模块由 `lib.rs` 的 `#[cfg(test)] mod integration_tests;` 声明，只在 test 下编译），且把 migration crate 的 DDL/种子字符串当运行期 Redis 键 ⇒ 新权限键 `report:dashboard:*` 被读成"无 tid 前缀"。修法：由声明派生测试专属模块并排除、R3 只扫服务端生产码；规则一条未放宽，真实 `format!("report:{}", id)` 仍必报 | `scripts/tenant-audit.mjs`（`testOnlyModuleNames` / `isTestOnlySource` / `r3ScansFile`）；`--selftest` 29 → **37 条双向**；全量扫 **532** 文件 / 候选 8 条 / `--full --gate` PASS |
| 悬挂提交（用户指令） | 见 §8（收口回填三仓 dangling、归档备份与树哈希证据） | §8 |

## 2. 报告大屏写权限（N-94-1）

### 2.1 立项事实

`PERM_ROUTE_TABLE` 原先：

```rust
("GET", "/report/dashboard/list", "report:dashboard:view"),
("GET", "/report/dashboard/{dashboardId}", "report:dashboard:view"),
("POST", "/report/dashboard", "report:dashboard:view"),          // 新增/保存
("DELETE", "/report/dashboard/{dashboardId}", "report:dashboard:view"), // 软删
```

菜单 4148（C 行，`report:dashboard:view`）是唯一载体，前端新增/保存/删除按钮也全部检查这一个读键。后果：任何只有"查看大屏"权限的角色都能改写/软删共享大屏；与 b93 修复的可观测清空属同一族（写操作挂在只读键下）。报告大屏没有行级租户归属之外的额外写保护，`report_dataset` 的写入口早已是独立 `:edit`/`:remove`，本处是口径裂缝而非设计取舍。

### 2.2 落法

1. **一次性迁移** `m20261026_000002_report_dashboard_write_perm`：
   - 新增菜单 4149（`大屏编辑` / `report:dashboard:edit`）/ 4150（`大屏删除` / `report:dashboard:remove`），parent=4148，menu_type=F，`INSERT OR IGNORE`（SQLite）/ `ON CONFLICT DO NOTHING`（PG）/ `INSERT IGNORE`（MySQL）；
   - 4148 的 remark 按旧字面量收敛为"查看入口，写权限见按钮"；
   - `DELETE FROM sys_role_menu WHERE role_id=2 AND menu_id IN (4149,4150)`（窄撤销；此前不存在，防御历史 e2e/手工写入）；
   - `down` 删除两个按钮并还原 4148 文案，**不恢复** common 的写授权。
2. **initialize 兜底**（存量库启动不跑迁移）：`ensure_flow_report_menus` 的 MENUS 增加 4149/4150，4148 remark 同步；role 2 补授仍走 `governance::common_role_grant_select_body`，两个新写按钮不在 `COMMON_ROLE_WRITE_EXCEPTIONS` 内 ⇒ 策略拒发（不是注释声明，而是既有单一事实源生效）。
3. **路由权限表**：两条写路由改为新键；两条读路由保持 `report:dashboard:view`。
4. **前端**：设计器的新增/添加图表/保存 `v-hasPermi="['report:dashboard:edit']"`、删除 `v-hasPermi="['report:dashboard:remove']"`；运行态的设计模式单选与设计器渲染按 `report:dashboard:edit` 显隐；图表工具条（上移/下移/宽度/设置/移除）只在 `canEdit` 时渲染。加图表/保存/删除/新建处理器同时做 `canEdit`/`canRemove` 早退，避免"按钮藏了但事件仍可被脚本触发"。

### 2.3 判据

| 判据 | 钉住什么 |
|---|---|
| `non_get_routes_must_not_use_read_only_perms`（permission.rs，新增） | 全表所有非 GET 且 perms 以只读后缀（`:list/:query/:view/:center`）结尾的端点必须为 **0**；采集面自证"非 GET+只读后缀"的条数恰等于显式例外表 `NON_GET_READ_PERM_ALLOW`（5 条：四个导出端点 + `/tool/http-debug/execute`，均为只读语义/显式放行），例外表每条必须仍在真实路由表中；合成双向覆盖"写面挂读键两支必抓、写键/导出例外/GET 三支必放过" |
| `test_report_dashboard_write_perm_and_strict_id_list`（integration_tests） | ① 种子契约：4148=`view`、4149=`edit`、4150=`remove`，common(role 2) 不持有 4149/4150；② admin 建大屏；③ 只授 4148 的真实角色 + 真实登录：两条读端点 200、POST/DELETE 均 **403**；④ 补授 4149：保存 200、删除仍 403；⑤ 授 4150 后：畸形 `id,abc` ⇒ **400 且大屏仍在**，合法删除 200、info 404 ⇒ 400 来自 ID 解析而非端点失效 |
| 真实 HTTP 探针（dev 库，见 §3.3） | admin 建大屏 → `DELETE /report/dashboard/94,abc` ⇒ 400（文案 `ID 列表格式不正确…`）→ `GET` 仍 200 → 合法 `DELETE` 200 → info 404 |
| 菜单契约锁（既有） | `PERM_ROUTE_TABLE` 的每个键必须出现在 `sys_menu.perms`（4149/4150 入种子后通过） |

## 3. 批量 ID 严格解析（N-94-2）

### 3.1 立项事实

共享解析器原实现：

```rust
pub fn parse_id_list<T: FromStr>(s: &str) -> Vec<T> {
    s.split(',').filter_map(|x| x.trim().parse().ok()).collect()
}
```

`1,abc,2 → [1,2]`：批量删除端点会**按畸形输入删掉一部分**并返回成功；调用方无从知道哪一条没有生效。更糟的是 `abc` 被静默丢弃后，若列表变空，部分处理器直接 `return Ok(())`（成功），前端收到 200 而实际什么都没删；若列表非空，则"清空/删除所选项"的语义与用户选择不一致。这是**批量破坏性操作的输入必须整批可判定**的问题，不是"宽容解析"的便利。

### 3.2 落法

1. `src/utils/mod.rs`：
   - `parse_id_list<T: FromStr>(s) -> Result<Vec<T>, ParseIdListError>`；
   - 错误枚举 `EmptyItem` / `InvalidItem` / `TooMany`（不携带原始输入，避免反射进日志/响应）；
   - 空串/纯空白 ⇒ `Ok(vec![])`（保留"未提供"语义，由调用点决定是否拒绝）；
   - `MAX_ID_LIST_LEN = 1000`，解析阶段即拒绝超长列表（先解析后查库的写法会让资源先被消耗）；
   - 4 条单测：trim 合法、空输入、部分垃圾/空项/小数必须拒、1000 边界与 1001 拒绝。
2. `common/error.rs`：`From<ParseIdListError> for ServiceError`——`TooMany` ⇒ `error.common.id_list_too_many`（带 max 参数），其余 ⇒ `error.common.id_list_invalid`；加入 `impl_app_error_from!` 使 handler 的 `?` 直达统一 400 契约。i18n 两语同步新增键。
3. **38 处调用点 / 27 个文件**改为 `?`（handler：monitor_alert、sso、backup、config、dict、frontend_error、job、job_log、logininfor、notice、oauth、oper_log、post、rate_limit、report、role、scim_group、task、user、web_hook、tool_gen；service：dept、menu、notice、role、msg、report），其中 3 处原先是内联 `split(',').filter_map(|s| s.trim().parse().ok())`（`report_dataset_handler` 两个删除、`flow_definition_handler` 一个删除）。`SysMsgService::parse_ids` 由 `Vec<i64>` 改为 `Result`，五个调用点同步；`sys_report_service` 的两个可选接收人列表改 `.map(parse_id_list::<i64>).transpose()?`。
4. **不改变内部解析**：`sys_dept_service::ancestor_contains` 解析的是数据库内部的 `ancestors` 列（不是用户输入），保持不变；`data_scope` 的档位解析有独立写入侧校验，保持不变。

### 3.3 判据与实测

- 单测 4 条（上）；集成测试 `test_report_dashboard_write_perm_and_strict_id_list` 的 ⑤ 是真实 HTTP 级回归锁：畸形列表 400 且对象未删、合法列表 200 且对象删除后 404。
- dev 库真实探针（22:47:32Z，admin）：`POST /report/dashboard` 200（dashboardId=94）→ `DELETE /report/dashboard/94,abc` **400**（`code=400`，文案点明逗号分隔与数字要求）→ `GET /report/dashboard/94` 仍 200 且 `data` 为真 → `DELETE /report/dashboard/94` 200 → `GET` 404。这条探针的重要结论是"400 发生在删除之前"（对象仍在），不是"删了一部分再报错"。
- 该探针属**人工负路径**，不在可重复用例面；因此 operlog 权威窗口从主套件启动的 22:48:00 起算（见 §7），而不是把一次手工探针登记成永久豁免。

## 4. 前端：报告页可靠性 + 确认取消单点

### 4.1 确认框取消泄漏（N-94-3）

`plugins/modal.ts` 的 `confirm()` 在用户取消/关闭时返回 **rejected** Promise（Element Plus 语义）。`const ok = await proxy?.$modal.confirm(...)` 写在 async 事件处理器里时，取消路径没有 catch ⇒ 拒绝逸出成 `unhandledrejection`，被全局 errorReporter 写进前端错误监控；页面表现为"点了取消，控制台多一条错误"。

落法：`src/utils/confirm.ts::confirmAction(content): Promise<boolean>` 把取消/关闭折叠为 `false`，调用方只判布尔；真正的接口失败仍由各自 try/catch 与响应拦截器负责。替换 4 个页面的 10 处（`system/tenant/index.vue` 4、`TenantDomainPanel.vue` 3、`nav/index.vue` 1、`scimGroup/index.vue` 2——按 `git diff` 逐处核对）。`confirm.test.ts` 3 例：确认 ⇒ true、取消（reject `'cancel'`）⇒ false、关闭（reject 其它值）⇒ false 且不抛。

其余仍用 `await modal.confirm` 的站点均已有 catch（`file/index.vue`、`monitor/observability`、`monitor/alert` 等），且 catch 区分取消与接口失败，未改。

### 4.2 报告设计器（`views/report/designer/index.vue`）

- 写面拆键：新增/添加图表/保存 `v-hasPermi edit`，删除 `v-hasPermi remove`，图表工具条 `v-if="canEdit"`；处理器再做权限早退（纵深）。
- 三路加载各自独立失败态：大屏列表 `dashboardsError`、数据集 `datasetsError`、当前布局 `layoutError`，每条错误条带"重试"按钮；`v-loading` 覆盖列表与布局。
- 布局失败清空画布（保留上一屏卡片会让用户以为当前看板已加载成功）；响应归属校验 `selectedId !== id` 时丢弃过期响应（快速切换大屏时先发后到）。
- 新建/保存/删除失败不弹成功、loading 复位、对话框不关闭；删除确认取消不发请求。
- `handleRemove` 使用 `confirmAction`；`handleCreate/handleSave` 的 catch 保留 DEV 日志（生产不刷屏）。

### 4.3 报告运行态（`views/report/view/index.vue`）

- 列表/布局失败 ⇒ 错误条 + 重试；布局失败清空 `charts`；`v-loading` 覆盖刷新。
- `refreshAll()` 串行刷新列表与当前布局，**只有两者都成功才重建卡片并清错误**；事件处理器 `@click="refreshAll()"` 不再把拒绝留给 Vue。
- 设计模式单选与 `<Designer>` 仅 `canEdit` 时渲染；`watch(mode)` 在无编辑权限时强制回 `view`（即使脚本改 `mode` 也不会渲染写面）。
- 全屏 `requestFullscreen/exitFullscreen` 失败提示 `common.failed`，不再逸出。
- `loadSelected` 的过期响应守卫（同上）；切换看板清空旧卡片由 watcher 负责。

### 4.4 页面单测

- `designerPage.test.ts` 4 例：列表/数据集失败 ⇒ 两个错误条且不崩；保存失败不弹成功且 `saving` 复位；删除取消 ⇒ 不发请求、`removing` 复位；只有 view 权限时三个写处理器 no-op。
- `viewPage.test.ts` 5 例：列表失败错误条；布局失败清空旧卡片；只有 view 时切 design 被强制回 view 且不渲染设计器；重试成功清错误并取得看板；快速切换时先发后到的过期响应不覆盖当前画布。

## 5. 既有并行假失败根修：redis-rs 的 500ms 内部超时

### 5.1 立项事实

本批第一次全量 libtest（`cargo test -j 4 --lib`）为 **1742 passed / 1 failed / 1 ignored**，唯一红：

```
integration_tests::pwd_expiry::gate_is_per_account_not_per_tenant
login 业务码应为 200（HTTP 503 Service Unavailable）
ERROR stepby_axum::service::auth_service: TOTP 状态查询失败（fail-closed 503）
  error=共享态后端操作失败: timed out
```

隔离单跑恒绿（2.98s）。归因：`RedisStore::get` 用 `cmd_timeout`（3s）包裹 GET，但 `db::init_redis` 用的是 `ConnectionManager::new(client)`，redis-rs 1.7.1 的 `ConnectionManagerConfig::default()` 给 **`response_timeout = 500ms`**、`connection_timeout = 1s`；命令在 500ms 就被库内部判死并返回 io `timed out`，外层 3s 预算根本走不到。全量 4 线程 + 运行中的 `:8080` 共享 Docker Desktop 端口代理时，登录的 TOTP GET 偶发 >500ms ⇒ 与 `pwd_expiry` 用例的登录前置撞上。配置模板里"负载尖峰可调高到 5 减少 fail-closed 503"这句此前是**假的**（调高不会生效）。

### 5.2 落法

`db::redis` 新增纯函数：

```rust
fn connection_manager_config(
    response_timeout_secs: u64,
    connection_timeout_secs: u64,
) -> ConnectionManagerConfig {
    ConnectionManagerConfig::new()
        .set_response_timeout(Some(Duration::from_secs(response_timeout_secs)))
        .set_connection_timeout(Some(Duration::from_secs(connection_timeout_secs)))
}
```

`init_redis` 改用 `ConnectionManager::new_with_config(client, manager_config)`，两个入参分别取 `redis_cmd_timeout_secs()`（启动期注入 `[redis] cmd_timeout_secs`）与 `REDIS_CONN_TIMEOUT_SECS`（5s）。外层建连 `tokio::time::timeout` 保留。`config.toml.example` 与 `settings.rs` 注释同步写明该值同时作为 ConnectionManager 的 response_timeout（库默认 500ms 会截短），不再留下"调高无效"的文档。

### 5.3 判据

`db::redis::tests` 2 条（配置形状锁）：

- `connection_manager_timeouts_follow_application_config`：`(5,7)` ⇒ 5s/7s；换 `(2,9)` ⇒ 2s/9s 且与前者不等（活性正控，防止有人写成常量）；
- `default_command_budget_is_not_the_library_default`：`(3, REDIS_CONN_TIMEOUT_SECS)` ⇒ response=3s，且 `assert_ne!(…, 500ms)`——直接钉住"不得被库默认值截断"。

修复后全量 libtest **1745 passed / 0 failed / 1 ignored**（194.99s）。这是**产品配置契约**的修复，不是测试侧放宽；超时后仍 fail-closed 503，计数与日志不变。

## 6. tenant-audit R3 采集面根修

### 6.1 立项事实

本批新代码让 `node scripts/tenant-audit.mjs --full --gate` 报：

```
[gate] FAIL：租户隔离候选新增 1 项（非 info 级）
  - R3|report:（基线 0 → 当前 1）
```

候选位置恰是**权限键**：

- `src/integration_tests/report_dataset.rs:462-464` 的种子契约 `(4148_i64, "report:dashboard:view")`；
- `migration/src/migrations/m20261026_000002_report_dashboard_write_perm.rs:50/57` 的 `"report:dashboard:edit"` / `"...:remove"`。

它们不是 Redis 键。根因是采集面：`src/integration_tests/**` 由 `lib.rs:77-78` 的 `#[cfg(test)] mod integration_tests;` 声明、只在 `cargo test` 下编译，却被当生产码逐条跑规则；migration crate 只产 DDL/种子，不构造运行期 Redis 键，也被 R3 扫描。

### 6.2 落法（修采集面，不放宽规则）

`scripts/tenant-audit.mjs`：

1. `testOnlyModuleNames(libCode)`：由 `lib.rs` **逐字符等于** `#[cfg(test)]` 的属性行派生下一行 `(pub) mod NAME;`（注释里的同名字面量不参与，沿用 b82 刀口纪律）；`isTestOnlySource(relPath)` 同时认 `src/<name>.rs` 与 `src/<name>/**`。
2. `gatherTargets()` 与 R7/R8 的 `srcFiles` 统一过滤测试专属模块；migration 子树仍进目标（R4/R5 需要它）。
3. `r3ScansFile(relPath)`：R3 只扫服务端生产码，migration 子树不进入 R3（DDL/种子不构造运行期键）。
4. 自检从 29 → **37 条双向**：派生器含 `pub mod`、非测试 mod 不排除、注释行不参与、真实树 `integration_tests/report_dataset.rs` 必须排除、真实 `service` 文件必须保留、真实 `lib.rs` 必须识别 `integration_tests`、真实迁移文件必须不参与 R3、真实服务端文件必须参与；**规则本体一条未改**（`r3KeyHits` 的合成双向仍在）。

### 6.3 结果

`--full --gate` ⇒ **PASS：无新增候选（基线键 0 → 当前 0），本轮全量扫 532 文件 / 候选 8 条（R6=1，R8=7）**；`docs/optimization/{tenant-audit-report.md,tenant-audit.json}` 同批重生成（`full:true` / `scannedFiles:532` / 8 条）。另一条副产品：自检里原先用了一个**带真实仓前缀的合成迁移文件名**，被 `recover --strict-docs` 读成引用悬挂；已改为真实文件路径做正控（文档里也不再写出该合成路径——写出来等于把它变成一条新的悬挂引用），`recover` 复跑 **未定性 0**。

## 7. 验证

### 7.1 静态与单测

- `cargo fmt --all` EXIT=0；`cargo clippy -j 4 --all-targets -- -D warnings` EXIT=0（均在 80 把电池内）；`RUSTDOCFLAGS="-D warnings" cargo doc` 0 警告（`docgate`）。
- 后端 lib：**1745 passed / 0 failed / 1 ignored**（最终字节 194.99s；电池内 1745 / 174.26s；`--lib -- --list` **1746** = 1745 + 1 条 `#[ignore]` 活库方言 smoke；`integration_tests::` 唯一名 **343** = 342 执行 + 1 ignored；较 b93 的 1737 执行 **+8 / 消失 0**，逐条 = 4 条 `parse_id_list` 单测 + `non_get_routes_must_not_use_read_only_perms` + `test_report_dashboard_write_perm_and_strict_id_list` + 2 条 Redis 连接管理器超时锁）。`-p governance` 24 / `-p migration` 12 单独复跑 EXIT=0。
- 前端：`vue-tsc --noEmit` EXIT=0；eslint 改动文件 EXIT=0；vitest **122 文件 / 1444 例**（EXIT=0，21.26s；较 b93 的 119/1432 **+3 文件 / +12 例** = `confirm.test.ts` 3 + `designerPage.test.ts` 4 + `viewPage.test.ts` 5）。

### 7.2 浏览器全量（同一产物）

三段首预检同源：入口 `index-Bg_rXTqm.js` / **5,820,042 字节**，与 `:8080` 服务字节一致。

| 套件 | 结果 |
|---|---|
| main | **1265 = 1257 PASS + 8 SKIP + 0 ❌**（`_logs/b94_main_full.log`，22:48:59–23:20:13 UTC；汇总行 `总计: 1265 通过: 1265 失败: 0 其中 SKIP: 8`）；144 功能逐数同 b93；`pageErrors=[]` / `bizPartialTotal=0` / hub console 未分类 0 / 主套件 clickfail 0 |
| deep | **93 模块 / 1366 ✅ / 0 ❌ / 32 SKIP / EXIT=0 / 3022.9s**（`_logs/b94_deep_full.log`，窗口 23:20:42.944–00:11:10.866 UTC；数据集 `full=true` / `modulesPlanned=modulesAttempted=93` / `totalVerdictRows=1398` / `envNetworkAbort=0`）；逐模块结束行求和 1366/0；SKIP 32 == 棘轮基线；与 b93 逐数相同 |
| a11y | **56 路由 / PASS=560 / FAIL=0 / EXIT=0**（`_logs/b94_a11y.log`，00:11:30–00:15:50 UTC；逐路由 56 行求和 == 汇总行 560） |
| clickfail | deep 9 条失败 / 1 条未救回 / 3 类形状（已登记 1 类、未登记 0，未救回仍是 b83 登记的 M81 关闭动画）；main 0 / 0 / 0；两路断面跨度 1.5h < 8h 闸 |
| console 豁免 | 11 条全部本轮命中 / 条目命中合计 16 次 / 主通道 16 / 整页兜底 0 ⇒ 每条豁免都在用 |
| actgate | 56 页 / **404 动作 / 覆盖 100%** / 点击证据 338（83.7%）/ `Σt=Σc=59` / `backlog 44` / `stateLocked 22` / 56:56 落定（请求静默 56、时间兜底 0）/ `✅ 逐页明细与基线完全一致` |

### 7.3 80 把电池：四轮断面

最终权威轮 **PASS 80 / FAIL 0 / UNRUN 0**（625s，`_logs/b94_gates4_outer.log` + `_logs/b94_gates4.log`）。四轮全程保留：

1. **78 / 2 / 0**（`_logs/b94_gates_outer.log`）：`operlog` 与 `tenant` 红。
   - `operlog`：`DELETE /report/dashboard/94,abc` 于 22:47:32 的 **400** 是 §3.3 的人工严格解析探针，窗口起点 22:47:00 把它算了进来；
   - `tenant`：R3 把集成测试的权限键 `report:dashboard:view` 与迁移种子里的 `report:dashboard:edit/remove` 读成"`report:` 前缀无 tid 的 Redis 键"。
2. **79 / 1 / 0**（`_logs/b94_gates2_outer.log`）：`recover --strict-docs` 报 2 条未定性路径——`tenant-audit.mjs` 自检里的两个**带仓内前缀的合成文件名**。合成夹具换成真实存在的正控文件，判据不放宽。
3. **79 / 1 / 0**（`_logs/b94_gates3_outer.log`）：同一条 `recover` 剩 1 条——本台账上一稿把那个合成路径**原样写进了正文**，判据把它当真实引用。处置是**改文档写法**（不写假路径）而不是加豁免。
4. **80 / 0 / 0**（625s，`_logs/b94_gates4_*`）：权威轮。四次断面里没有一次是产品回归；两次 `recover` 都按"文档里不得出现假路径"收口，`operlog` 按"人工探针不入权威窗口"收口（窗口起点改为主套件登录的 22:48:00），`tenant` 按 §6 修采集面收口。

### 7.4 日志审计（权威窗口 22:47:00–01:04:30Z，覆盖 main/deep/a11y + 电池四轮）

- backendlog：输入 `stepby-axum/logs/b94_r1.log`（本批唯一后端进程，22:47 启动后未重启）⇒ 窗口内 **2627** 条（INFO 2578 + WARN 48 + ERROR 1；全文件 2628、窗口外 1 条不参与判定）/ 扫描 **49** / 已登记 49 / **未登记 0** / 非 tracing 行 0 / 允许表 24 条全部命中 / 条件型豁免未触发但生产者仍在 5 / 整机停顿 0 / EXIT=0（`_logs/b94_backendlog_final.log`）。电池内那一把窗口止于 deep 结束（1995 条 / 扫描 49 / 未登记 0），与最终窗结论逐条相同。
- operlog：窗口 **22:48:00–01:04:30Z**（起点取主套件登录启动，刻意排除 22:47:32 人工探针）⇒ **555** 条操作 / **94** 条失败 / 已登记 94 / **未登记 0** / 允许表 84 条全部命中 / 条件型未触发但生产者仍在 0 / EXIT=0（`_logs/b94_operlog_final.log`）。

### 7.5 种子漂移

`python scripts/seed_diff.py data/seed-check.db data/stepby.db`：种子库由当前 exe 在全新空库上跑完 `Migrator::up` 建成（`seaql_migrations` **126** 条 = 仓内 126 个迁移文件、`sqlite_master` 68 张表），比对结果 **漂移 0 / 豁免 89 / PENDING 0 / 运行库独有 243838 行（运行数据，不计失败）**，EXIT=0（`_logs/b94_seed_diff.log`）。本批新增菜单 4149/4150 与 4148 的 remark 收敛在种子侧与兜底侧同源，未产生漂移。

### 7.6 收口后文档与形状门禁

在 AGENTS/TESTING/基线/台账全部刷新之后复跑（`_logs/b94_*_docs.log`，均 EXIT=0）：

- `doc_baseline_check.py --gate`：**JSON 12 项 + 派生 1 组（覆盖 2 个文档行）一致**；
- `md_table_guard.py`：73 个文件、表格列数一致、单元格内字面竖线 0；
- `doc_heading_guard.py`：25 份现行文档 / 108 个可解析引用目标；R2 已核对 34 处、归属不明 239 处、**重号 0 / 悬空 0**；
- `recovery_gap.py --gate --strict-docs`：基线缺失 0 / 代码级悬挂 0 / 文档级悬挂 36（已定性 36 / **未定性 0**）；
- `tenant-audit.mjs --full --gate`：**PASS，532 文件 / 候选 8 条（R6=1、R8=7）/ 基线差集 0**，报告结论未变、按 b84 N-32 不重写正文；
- `dangling_audit.py`（提交前）：三仓不可达提交 **0 枚**；归档引用覆盖 `archived` 段 23 枚（逐枚 `rev-list` 核对）。

### 7.7 真实链路

- 报告大屏写权限：集成测试在**迁移建出的隔离库**上验证"种子契约 4148/4149/4150 → role 2 不含写键 → admin 创建 → 只读角色 GET 200 / POST+DELETE 403 → 补 edit 后保存 200、删除仍 403 → 补 remove 后畸形列表 400 且对象仍在 → 合法删除 200 → 再查 404"全链。
- 严格 ID 解析：§3.3 的 dev 库真实探针确认 400 发生在删除之前（对象仍在），不存在"删一部分再报错"。
- 入口产物：main / deep / a11y 三段段首预检读到同一枚 `index-Bg_rXTqm.js`，且字节数与磁盘产物一致 ⇒ 三套件测的是同一份构建。

## 8. 悬挂提交

- 审计口径：`python scripts/dangling_audit.py`（三仓只读，可达性一律 `--branches --tags`，不用 `--all`；不带 `--lost-found`）。**提交前**：root 0 / axum 0 / stepby-vue 0 枚不可达提交，`archived` 23 枚逐枚经归档引用 `refs/archive/lint-staged-backups` 的 `rev-list` 核对。
- **本次三仓提交后**：root 0 / axum 0 / stepby-vue **新增 1 枚**——`7a95fc9045ce1a7949c2ebe8326ceb07d4847de5`（`e096496` 提交时 lint-staged 的 `WIP on main` 备份）。内容定性：`git rev-parse 7a95fc9^{tree}` 与提交后 `HEAD^{tree}` 逐字符相同（`cd7034422edc289237f94672f454e9c38f669834`），`git diff --name-only 7a95fc9 HEAD` 为 **0 文件** ⇒ 未携带任何未提交内容。
- 归档：以旧归档 tip `793723c` 与 `7a95fc9` 为父、tree 取 `HEAD^{tree}` 生成 `c17b7ef08e4a26e161cc65ab72bcffbad39ea71e`，`refs/archive/lint-staged-backups` 前移至该提交；`archived` 23 → **24 枚**，`dispositions` 23 → 24（逐枚带自足证据）。
- 复判：`dangling_audit.py --update-baseline` 与 `--gate` 均 EXIT=0，打印"归档引用覆盖 archived 段登记的 24 枚提交（逐枚 `rev-list` 核对）"；`git fsck --dangling --no-reflogs` 的 dangling commit = 0。非 commit 残留承 N-91-1，未做不可逆清理。

## 9. 待处置

| 编号 | 事项 | 建议 |
|---|---|---|
| N-91-1 | 非 commit 的 dangling blob/tree（root 0 / axum 1 tree / vue 40 blob+tree） | 无提交元数据、无内容着落判定对象；`git gc --prune` 不可逆，处置留人工裁定 |
| b88 N-H | 非行内控件面动作总数下降无闸 | 继承项；动之前先答"这一面按什么尺守恒" |
| b88 N-I | 测试库单轮积压（本轮自己的库不删） | 继承项；回收作用面只能由"谁产生的"界定 |
| — | `parse_id_list` 上限 1000 是硬编码 | 当前全部调用点的批量语义都在此范围内；若将来需要更大批量，应改为服务端分页/任务化，而不是提高上限 |

## 10. 提交面

三仓按 axum → vue → root 顺序提交。每仓都在提交前 `git write-tree` 抢算一枚，提交后取 `git rev-parse HEAD^{tree}`，两枚**逐字符相同**（钩子未改写已 staged 内容）：

| 仓 | 提交 | 提交后 `HEAD^{tree}` | 与提交前 `write-tree` |
|---|---|---|---|
| stepby-axum | `db644f4cba8bd2775cf9b72f7a32a7dd49ba234e` | `b7598e191d5ca6c51803cc249e8a9d3fb533a795` | 相同 |
| stepby-vue | `e096496ad0fde77cf33396c1e5cb39ffa39ba3bf` | `cd7034422edc289237f94672f454e9c38f669834` | 相同（lint-staged 备份 `7a95fc9` 已定性并归档，见 §8） |
| 根仓 | `dc417e49abf23c19d203991f62f4a7a34582cd0e` | `62f9701186a70aa70ae12527294540f5f85bde4f` | 相同 |

- 提交前已手跑钩子会做的事：vue 侧 `eslint`（改动文件）与 `prettier --check`（改动文件）全部通过；Rust/根仓无提交钩子。`stepby-vue` 的 lint-staged 实际执行了 `eslint --fix` / `prettier --write`，但提交后的树哈希与提交前 `write-tree` **逐字符相同** ⇒ 钩子一字未改。
- 根仓第一轮 `dc417e4` 为代码 + 台账 §1–§7 + 基线刷新；§8/§10 的实际哈希与悬挂归档结果、`dangling-audit-baseline.json`（archived 24 / dispositions 24）在收口第二轮根仓提交回填；该回填提交不再自指哈希，可由 `git log` 复核。
- 未推送任何远端（根仓无 remote；两个子仓按指令只提交不推送）。
