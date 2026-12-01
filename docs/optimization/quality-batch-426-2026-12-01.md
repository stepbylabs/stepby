# b426 质量批次（2026-12-01，变化面轮）

> 立项方法换了：本轮不从"模块清单"挑，而是从**三条跨栈契约链**对账——
> `docs.rs 文档出口 × utoipa 声明 × 运行路由表`、`前端 url × 后端 .route`、
> `前端权限键 × 后端发放点`。三条链的共同点是**同一事实有多份派生**，
> 而项目此前的锁只管链内一致性、不管链间漂移。

## 结论摘要

| 项 | 类型 | 后果 | 落地 |
|---|---|---|---|
| 1 | 缺陷（判据采集面） | 两处门禁/探针在 `.route(` 与路径之间夹注释时静默漏采 | `sensitive_route_audit.py`（445→**447** 条）、`realtime_probe.py`（endpoints **188** 条）；`export_gate` **证伪**（见 §1.3） |
| 2 | 缺陷（文档假象） | OpenAPI 声明 `DELETE /monitor/cache/clearCacheAll`，实际必 404 | 删 handler + utoipa + docs.rs 出口 + i18n 键；新增 `openapi_route_audit.py` 门禁（95 条历史欠账进棘轮基线） |
| 3 | 缺陷（权限判据漂移 + 能力缺口） | 「我的会话 / 我的登录」页签引用**已删除**的权限键 ⇒ 除超管外永不渲染；且「我的登录」复用管理员接口把**全租户日志**下发到浏览器 | 前端判据改"登录即可"（与后端 `is_login_only_path` 同源）；**新增** `GET /monitor/my-login/list`（仅登录 + 属主精确）；新增 `perm_key_audit.py` 门禁 |

真机取证（b426 实测，`stepby` = common 角色 / 73 个权限键 / **不含** `monitor:mylogin:list`）：

```
/* 管理员面 /monitor/logininfor/list */ status=200 total=30847 用户名=['admin','b999probeflow','b999probews','stepby']
/* 自助面   /monitor/my-login/list   */ status=200 total=3314  用户名=['stepby']
```

即：改前普通用户从"我的登录"拿到的是**全租户** 30847 条（含他人 IP、失败原因、登录时刻），
改后同一入口只剩本人 3314 条，且**不依赖任何 RBAC 键**（该用户没有 `monitor:mylogin:list`）。

---

## §1 route 采集器的注释盲区（缺陷 · 判据采集面）

### 1.1 形态

`.route(` 与路径字面量之间夹注释本身就是本仓的**合法排版**——为了解释 axum 0.8
"同位置不同参数名"的构建期冲突，两处路由把注释写在路径之前：

- `src/router/report_dataset_router.rs:21`
- `src/router/flow_definition_router.rs:21`

```rust
.route(
    // 删除段按 GET 段命名（{datasetId}/{dashboardId}）避免 axum 0.8 同位置不同参数名构建期冲突
    "/report/dataset/{datasetId}",
    delete(report_dataset_handler::dataset_remove),
)
```

凡是用 `\.route\(\s*"…"` 或在**原文**上 `\s*"` 匹配的实现，都会在这一行静默 `continue`。
总量下限（"至少 N 条"）照样满足 ⇒ **采集面缺项而判据恒绿**。

### 1.2 修复

| 文件 | 改法 | 效果 |
|---|---|---|
| `scripts/sensitive_route_audit.py` | 新增 `code_view`（`rust_code_lines`：抹注释、保留字符串、等长）；`masked` 只用于定位 `.route(`（避开字符串里的判据 needle） | 路由 **445 → 447**；selftest 新增"路径前夹注释的敏感写路由被抓" |
| `scripts/realtime_probe.py::cmd_endpoints` | 改用 `rust_code_lines` + 括号配对取实参 + 方法正则允许 `axum::routing::get` | GET 扫描面 **188** 条，无 5xx |

两处都补了**非字面量记账**：路径是变量时进 `skipped` 并打印文件，
不再静默跳过（"采集面缺项"与"本来没有"必须可分）。同时排除空实参形态
`kind.route()`（`common/egress_audit.rs` 的方法调用，不是注册）。

### 1.3 `export_gate` 证伪（不修，附证据）

初判它也漏。回码后**不成立**：该测试用的是 `prod_files(&Scan::default())`，
而 `Scan::default().comments = Comments::Blank`（`common/prod_scan.rs:63`）——
`f.text()` 里注释已被抹成空行，`trim_start()` 之后紧跟 `"`，解析正常。
`prod_scan::route_blocks` 另用 `tail.find('"')`，同样能跳过注释。

**教训**：判"某采集器有盲区"之前必须确认它拿到的文本是否已归一；
"看着像同一份实现"不等于"跑在同一份输入上"。

---

## §2 OpenAPI 文档假象：`DELETE /monitor/cache/clearCacheAll`

### 2.1 三处口径互不一致

| 面 | 事实 |
|---|---|
| 路由 | `router/monitor_cache_router.rs` **已移除注册**（FLUSHDB 会误清 blacklist/online/login_fail） |
| 权限 | `middleware/permission.rs` **已删映射**（注释写明"端点已从路由中移除"） |
| handler 注释 | "此端点**已改为返回 403** 禁止访问" |
| OpenAPI | `#[utoipa::path(...)]` + `docs.rs` 的 `paths(...)` 引用 ⇒ 文档继续声明该端点 |

调用方按文档调用拿到的是 **404**（不是注释承诺的 403），第三方集成会认为服务端契约坏了。

### 2.2 修复

1. 删 `monitor_cache_handler::clear_cache_all`（整段，含 utoipa 注解），原位留一段说明为什么删；
2. `docs.rs` 移除该出口，并注明"这是文档的第二处出口"；
3. `locales/zh-CN.yml` / `en-US.yml` 删 `error.cache.flushdb_disabled`（唯一消费者已消失）。

判定为**终局**而非待恢复能力：`clearCacheName` 提供按白名单前缀逐类清理的替代路径，
保留一个永不注册的 handler 只会继续产出一条假文档（"能力死面也是缺陷"）。

### 2.3 新门禁 `scripts/openapi_route_audit.py`

三段链：`docs.rs 出口 → handler 的 #[utoipa::path] → 运行路由表`。

- **[A]** 出口引用了没有声明注解的 handler ⇒ 红；
- **[B]** 声明 `(method, path)` 在运行面不存在/方法不符 ⇒ 红；
- **[C]** 运行面端点无文档 ⇒ 进**棘轮基线**（`docs/optimization/openapi-undoc-baseline.json`，95 条历史欠账），只许缩小。

自检 9 组，其中两组是**自检当场抓出的自己的 bug**：

1. 豁免表里写了 `"/"`，`startswith("/")` 恒真 ⇒ **[C] 一条都不会报**（判据形同删除）；
   改为 `UNDOC_EXEMPT_EXACT`（精确）与 `UNDOC_EXEMPT_PREFIXES`（前缀）两张表。
2. 采集面只扫 `src/handler/` ⇒ `crate::audit::handler::*` 三个被误报成 [A] 幽灵；
   改为全生产面按 `module_of()` 过滤。

另外两处必须的形态：**方法变量回溯**（`let login_method = get(..).post(..)`，
`auth_router` 就这么写，否则 `/login` 会被记成无方法）、**字符串里的 `.route(` 不算注册**
（`common/egress_audit.rs` 把 `.route("…")` 当判据 needle 写成字符串常量）。

---

## §3 权限判据漂移：两个自助页签永久隐藏 + 一个数据范围越界

### 3.1 事实链

1. `m20260726_000001` 插入 menu 125（通知中心，`system:notice:center`）与
   menu 126（会话管理，`monitor:session:list`），并授权 common 角色；
2. `m20260802_000003_merge_session_login_menus` 把 126 合并进「在线会话」、123 合并进
   「登录日志」，**删除 menu 126/123**；
3. 前端仍用 `checkPermi(['monitor:session:list'])` / `checkPermi(['monitor:mylogin:list'])`
   控制页签 ⇒ 这两个键在 `sys_menu.perms` 里**已不存在** ⇒ 除超管（`*:*:*`）外恒 false；
4. 后端 `/monitor/my-session/list`（v5-N5）与新增的 `/monitor/my-login/list` 都是
   **仅登录**（`is_login_only_path`）⇒ 前端比后端更严格 ⇒ **能力存在、入口永久隐藏**。

同时「我的登录」改前复用 `/monitor/logininfor/list`（管理员接口，按**租户**全量返回），
前端再按 `userName` 筛 ⇒ 全租户日志先下发到浏览器（真机实测：普通用户拿到 30847 条，
含 admin 与探针账号的记录）。

### 3.2 修复

**前端**（`views/monitor/online/index.vue`、`views/monitor/logininfor/index.vue`）
- 两个页签去掉 `v-if`（登录即可见，与后端判据同源）；
- 删掉因此永不可达的 `empty` 提示页签与 `hasSessionPerm` / `hasMyLoginPerm`；
- 注释写明"键已随菜单合并删除"，防止下次有人"补回来"。

**后端**（新增自助端点，与 my-session 对称）
- `GET /monitor/my-login/list`：`sys_logininfor_handler::my_login_list`；
- `service::get_my_logininfor_page`：属主恒由登录态给出，**忽略**调用方传入的 `userName`；
- `repository::find_page_filtered` 新增 `owner_user_name: Option<&str>`，用
  `UserName.eq`（**不是** `like`）——`sys_logininfor` **没有 user_id 列**，
  模糊匹配会让"用户名是他人前缀"的账号看到他人记录（与 b419 的 my-session 越界同形）；
  属主为空 ⇒ fail-closed 返回空集，绝不放宽成"不过滤"；
- `permission.rs::is_login_only_path` 加白名单；`docs.rs` 加出口；router 注册。

**前端接线**：`api/monitor/logininfor.ts` 新增 `listMyLogin`（注释说明为何不传 userName），
`MyLoginPanel.vue` 改调它并移除 `queryParams.userName`。

### 3.3 新门禁 `scripts/perm_key_audit.py`

- 前端键（抹注释后、排除 `'…'`/`` `…` `` 字符串内的提示文案）× 后端发放点
  （`sys_menu` 种子 SQL 单引号键 / `PERM_ROUTE_TABLE` / `pub const`）⇒ 缺失即红；
- **已知撤销清单**（`REVOKED_PERM_KEYS`）命中即红，并做**活性校验**
  （清单里的键若在源码里彻底消失 ⇒ 提示移除，防清单腐化成永久豁免）；
- 自检 8 组。

为什么不用"静态重放迁移生命周期"自动推导：实测误报一片——菜单 id 复用、
同 perms 换 id 重建、`INSERT OR IGNORE` 的结局依赖运行时；`down()` 里的 `DELETE`
更是回滚路径（首版把它算进来，`m20260725` 的 down 删 123/124 直接把仍在线的
「关于系统」判成已删除）。**判据要么确定、要么会退化成噪声。**

---

## §4 同类横向检索（AGENTS 铁律 3）

| 检索键 | 维度 | 命中点 | 判定 |
|---|---|---|---|
| `.route(` 解析 | 同一判据 | `link-audit.mjs`(清注释 ✓)、`prod_scan::route_blocks`(`find('"')` ✓)、`export_gate` 测试(证伪)、`sensitive_route_audit.py`(✗→已修)、`realtime_probe.py`(✗→已修)、`openapi_route_audit.py`(新建，自带形态) | 全扫，两处修、一处证伪 |
| `sys_menu.perms` 种子 | 同一入口 | `src/initialize/menu.rs`、`migration/src/migrations/*.rs`、`docs/*` | 前端键对账已覆盖三者 |
| 自助端点 | 同一入口 | `my-session/list`、`my-session/{tokenHash}`、`my-login/list` | 三条同在仅登录白名单；新增单测钉"必须在白名单且不得进 PERM_ROUTE_TABLE" |
| 页签判据 | 同一渲染分支 | `online/index.vue`、`logininfor/index.vue`（另有 `notice-center` 用 `system:notice:center` 单键，键存在 ✓） | 两处修；notice-center 判据有效 |
| 文档出口 | 共享工具 | `docs.rs` 是 OpenAPI 唯一出口；`utoipa::path` 是声明面 | 新门禁覆盖三段链，95 条欠账入基线 |
| 采集面工具 | 共享工具 | `scripts/lib/rust_lex.rust_code_lines`、`prod_face.prod_mask` | 两处修复均改为复用单一事实源，不再各写一份 |

---

## §5 验证

| 项 | 结果 |
|---|---|
| `cargo check --all-targets` | 0 error / 0 warning |
| `cargo fmt --check` / `cargo clippy -D warnings` | 0 / 0 |
| libtest **变化面**（本轮非全量轮） | `sys_logininfor` 10 passed、`middleware::permission` 56 passed、`api_contract` 22 passed、`i18n` 25 passed、`docs` 4 passed；全量基线仍为 b419 的 2969 passed / 0 failed / 1 ignored |
| 新单测 | `owner_filter_is_exact_not_prefix_like`（eq vs like 对照）、`self_service_monitor_entries_are_login_only_and_not_in_rbac_table` |
| 变异验证 | `eq`→`like` ⇒ 属主测试红；前端恢复 `monitor:session:list` ⇒ `perm_key_audit` 红 |
| `openapi_route_audit` | 出口 324 / 声明 420 / 运行面 371 path；[A][B] **0**；[C] 93 条入基线（补 my-session 两条文档后从 95 缩到 93） |
| `perm_key_audit` | 前端 174 键全部有当前有效发放点；撤销清单 2 条活性正常 |
| `sensitive_route_audit` | 447 条路由 / 敏感面 69 / 缺口 0 |
| `link-audit --gate` | routes 450 / apis 364 / L1=0 / L2=0（基线已刷新并记录原因） |
| `realtime_probe endpoints` | 188 条 GET，5xx=0 |
| `realtime_probe all`（17 子命令） | **FAIL 合计 0** |
| OpenAPI 实跑 `/api-docs/openapi.json` | 287 paths；`clearCacheAll` 已消失；两条自助入口都在 |
| 前端 `vue-tsc --noEmit` / eslint / `build:prod` | 0 error / 0 / 构建成功 |
| 前端 vitest（3 个受影响守卫） | 19 passed |
| `test-data-audit` / `cleanupE2eResidue` | 全部判据 0 / 清理 0 行 |
| 悬挂提交 | 27 枚 = 基线（1 枚 lint-staged WIP 按树哈希尺归档） |

**仍未覆盖**（与 b425 同）：`/oauth2/*`、`/sso/*`、`/scim/*` 需外部夹具。
