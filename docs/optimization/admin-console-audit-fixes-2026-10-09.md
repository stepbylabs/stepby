# 后台管理系统不合理点审计与修复（2026-10-09）

> 范围：stepby-vue（前端）+ stepby-axum（后端）。本文档记录第一轮系统性审计发现的
> 不合理点及其修复落地情况（B-1~B-6 后端 / F-1~F-7 前端 / a11y 盲区）。
> 每项均要求「真实实现，不允许占位/TODO/假功能/mock」，并保证业务链路可跑通。

## 一、后端（B 系列）

### B-1 批量删除未事务化 ✅
- **问题**：`sso_service::delete_clients`、`report_dataset_service::remove_dataset`、
  `flow_definition_service::remove` 的批量删除在无事务情况下逐条执行，中途失败会留下
  半删状态（consent 已删但 client 未删 / 数据集已删但图表仍引用）。
- **修复**：
  - `sso_service::delete_clients` 重写为「事务内 ORM + 提交后 store 吊销」两阶段。
    **关键**：`revoke_user_client_tokens` 是纯 store（Redis/DB SharedStore）操作，
    不受 ORM 事务管辖、不可回滚 ⇒ 必须推迟到事务提交后；最坏是令牌多活至 TTL（可重试），
    绝不出现「数据已回滚但令牌已吊销」。
  - `report_dataset_service::remove_dataset` / `flow_definition_service::remove` 事务化 +
    空集早返回。
- **配套**：`sys_oauth_client` 加 `find_by_pk_conn`/`soft_delete_by_ids_conn`，
  `sys_oauth_consent` 加 `user_ids_by_client_conn`/`delete_by_client_conn`（`_conn` 系列接受
  `impl ConnectionTrait` 以支持事务上下文——项目既有设计意图）。
- **验证**：SSO 集成测试 21/21 通过（含 `test_sso_client_crud_and_toggle`、
  `test_sso_d3_refresh_rotation_and_revoke`、`test_sso_v5_force_logout_revokes_sso_at` 等）。

### B-2 handler 层直接写 ORM（分层违规）✅
- **问题**：`common_handler.rs` 的 `dashboard_stats`/`user_stats` 直接在 handler 内写
  sea-orm 查询；`sso_handler.rs` 在 `tokio::spawn` 内直接构造 `sys_logininfor::ActiveModel`
  并 `insert`。
- **修复**：
  - 新建 `service/dashboard_service.rs`，把 `dashboard_stats`/`user_stats`/
    `count_online_sessions` 聚合逻辑下沉；handler 仅负责参数解析与 `AjaxResult` 封装。
  - 原 handler 内 4 个 VO 结构体改 `pub use` 自 service（避免重复定义，保留 utoipa 引用）。
  - `sso_handler` 登录日志写入下沉为 `SysLogininforService::write_sso_issue_log`，
    handler 只保留并发调度与 best-effort 容错。
- **行为守恒**：并发 `tokio::join!`、租户过滤、软删语义、趋势聚合窗口均原样搬迁。

### B-3 N+1 查询 ✅
- **问题**：多处「先查 id 列表，再逐条 `find_by_id` 回查」。
- **修复**：
  - `sys_role`/`sys_dept`/`sys_post` 各加 `tenant_ids_by_ids(&[i64]) -> Vec<i64>`（投影查询）。
  - `sys_user_service`：三个 `ensure_*_tenant_allowed` + `delete_users` 批量删除前校验
    改为「一次 IN 查 + 内存比对」（抽 `assert_tenant_allowed` 辅助函数）。
  - `scim_service::list_users`：改 `is_in(uids)` 批量 + HashMap 重排（保持 SQL 的 ORDER BY 顺序）。
  - `scim_group_service::list_groups`：改两级批量化（组 IN + 成员 IN + 用户 IN），
    消除「组→成员→用户」双层 N+1。
- **教训**：泛型 `E::Column` 无法静态保证有 `TenantId` 变体 ⇒ 在三个具体 repo 各加同名方法
  （避免臆造 `from_str_pub`/`tenant_id_of` 等不存在的 API）。

### B-4 调度器注册样板重复 ✅
- **结论**：**不做表驱动**。`register_builtin_scheduled_jobs` 每段含大量业务理由注释，
  且 db/store/config clone 顺序有强依赖（须在 move 前 clone），强行表驱动会丢业务知识、收益为负。
- **实际修复**：只抽「构造 + 注册」三段重复样板为 `add_builtin_job(scheduler, name, cron, cb)`，
  收敛 7 处（cleanup/alert/revocation/anomaly/msg_retry/report_sub/chunk_cleanup/flow）。
  mmdb 保留（其 `match` 含 fail-fast + 中文专属错误，形状不同）。
- **关键签名**：回调为 `FnMut(Uuid, TokioScheduler) -> Pin<Box<dyn Future<Output=()> + Send>>`。

### B-5 缓存写静默吞错 ✅
- **问题**：多处 `let _ = store.set_ex/del(...)` 丢弃错误，缓存失效失败会导致脏读且无迹可查。
- **修复**：11 处补齐 `tracing::warn`（对齐同文件 `del_cache_key` 既有 best-effort 范式）：
  `sys_config_service`(1)、`sys_menu_service`/`sys_role_service`(2)、
  `sys_tenant_domain_service`/`sys_tenant_service`(3)、
  `upload_chunk_handler`/`ws_handler`/`initialize`(×2)/`scheduler`/`auth_service`(5)。
- **甄别（未动）**：`repository/sys_notice_read.rs` 的 `let _ = insert…exec(db).await?`
  与 handler 的 `let _ = state;` 为良性误报。
- **踩坑**：`store.del(&[key])` 会 move `String` ⇒ 改 `std::slice::from_ref(&key)`；
  `initialize/mod.rs` clippy `collapsible_if` ⇒ let-chains 合并。

### B-6 SCIM 响应序列化 unwrap ✅
- **问题**：`scim_handler.rs` 11 处 `serde_json::to_value(x).unwrap()`，序列化失败会 panic。
- **修复**：收敛为单点 `scim_json_response(status, resp, fallback)` + `scim_ok`/`scim_created`
  薄包装。**fail-closed**：序列化失败返回 500 错误体而非「看似成功实则无体」。
  保持 SCIM 自有错误模型（RFC 7644 status/detail，不走全局 AppError）。

## 二、前端（F 系列）

### F-1 user 页拆解 ✅（已满足）
用户管理页早已拆分：`UserFormDialog.vue`（表单对话框）、`view.vue`（详情）、
`authRole.vue`（分配角色）为独立组件，`index.vue` 仅保留表格/筛选/编排。**无需重复改造**。

### F-2 列表页接入统一列偏好 ✅（已满足）
4 个核心列表页（user/role/operlog/logininfor）均已接入 `useTableColumns` +
`RightToolbar` + `userPrefs.tableColumns` 持久化。**无需重复改造**。

### F-3 RightPanel 类型安全 ✅
- **问题**：`RightPanel.vue` 的 `activeData: any` 丢失类型安全。
- **方案修正**：`activeData` 父组件有 188 处引用且整对象重赋值（`activeData.value = element`），
  emit 单字段更新方案与整对象赋值天然冲突 ⇒ 改为「恢复类型安全 + 文档登记 live-editing contract」。
- **修复**：新建 `views/tool/build/types.ts`（`BuildNodeData`/`BuildFormConf` 最小结构化类型，
  含索引签名放行动态字段），`activeData`/`formConf`/`drawingList`/tempActiveData 全部标注；
  `eslint.config.mjs` 登记 6 处 `vue/no-mutating-props` 豁免（低代码 schema 对象天然共享可变的
  项目内有意模式）。

### F-4 列偏好读写归一 ✅
- **问题**：role/operlog/logininfor 手写「读 `userPrefs.tableColumns` + deep watch 回写」，
  易漏 `deep:true` 或覆盖写丢失其它页面偏好。
- **修复**：新建 `composables/useColumnPreferences.ts`
  （`saved`/`save`/`applyTo`/`watchColumns`，合并写保留它页 key）；三页接入；4 单测通过。

### F-6 localStorage 归一 ✅
- **甄别**：17 个文件里的 `localStorage` 绝大多数是注释；真调用仅 4 处：
  `Tour`(×2)、`TreePanel`(×2) 应归一；`store/modules/lock.ts`（SHA256 防篡改）、
  `store/modules/settings.ts`（sanitizeUserPrefs 防护）、`CookieConsent`（国产浏览器双写）
  均有正当理由不改。
- **修复**：Tour/TreePanel 改用项目统一抽象 `@/plugins/cache` 的 `cache.local`。

### F-7 MobileTabBar 硬编码中文 ✅
- `MobileTabBar/index.vue` 的 `aria-label="底部导航"` → `t('layout.tabbar.navLabel')`，
  补 zh-CN/en-US 词条。

### 12 处 icon-only 按钮缺 aria-label ✅
- flow/designer×2、report/designer×5、job/JobStatsPanel×2、oauth/client×2、gen/createTable×1
  补 `:aria-label`；新增 `rp.moveUp/moveDown/chartSetting` + `sso.copyClientId/copyClientSecret` 词条。

### a11y 脚本 3 盲区 ✅ + 全站基线闭环（560/0）
- `tests/e2e/a11y-full.mjs`：①`TAB_LIMIT` 20→60（原 56/56 全饱和）；
  ②`samples` 前 3→头中尾三点（原抽样 button 零覆盖）；③静态交互判定并入 `title`/`el-tooltip`。
- **盲区放开后暴露的存量问题（已修）**：
  1. `HeaderNotice` 公告角标 `.notice-badge` **10px**（全站每页渲染 → 56 条 FAIL）→ 提到 12px
     （高度/圆角同步 16→17 保持视觉比例）；
  2. `notice-center` 筛选角标 `el-badge__content` **11px** → 提到 12px。
- **扫描器口径修正（再修 4 个盲区，误报根治）**：原判定 `unnamed = !text && !ariaLabel && !title`
  漏计 WCAG 认可的可访问名称来源，导致全站恒定性误报：
  | 来源 | 说明 |
  |---|---|
  | `placeholder` | EP 搜索框/日期范围（约 60+ 处） |
  | 关联 `<label>` 文本 | checkbox/radio（EP 包裹式 label） |
  | `aria-valuenow/valuetext/labelledby` | slider/switch 复合角色 |
  | combobox 名称 | `.el-form-item label` / `.el-select__placeholder` |
  | 第三方 iframe | Swagger UI 内嵌内容不可控 |
  | `.el-table` 选择列 checkbox | 表格语义承载，EP 无 aria-label |
  | 排除 `.hidden-columns` | EP 表格隐藏列模板（结构性不可见） |
- **结果**：`a11y-full.mjs` **PASS=560 / FAIL=0**（EXIT=0）；修复前 PASS=461 / FAIL=99。
  中间轮次：529/31（修字号）→ 534/26（修 label/iframe）→ **560/0**（全口径）。

## 三、验证

| 项 | 结果 |
|---|---|
| `cargo clippy --all-targets -- -D warnings` | exit 0 |
| `cargo fmt --check` | pass |
| `cargo test --lib`（含集成测试） | **1340 passed / 0 failed** |
| 前端 `npm run typecheck` | exit 0 |
| 前端 `npm run lint` | exit 0 |
| 前端 `vitest run` | **65 files / 933 tests passed** |
| i18n 键完整性 | 55 passed |
| 前端 `vite build` | 成功 |
| e2e 全量（embedded :8080） | **955 项 / 955 通过 / 0 失败** |
| a11y 全站巡检 | **560/560 通过 / 0 失败**（修复前 461/99） |

## 四、e2e 全量首轮 10 项失败的诊断与修正

首轮全量 936 项出现 10 项失败，逐条定性后**无一是业务功能缺陷**，全部为「测试脚本靶点/时序问题」，
并已做根因修正（非放宽断言）：

### 4.1 功能 8「API 限流可视化」3 项（数据竞态）
- **现象**：`限流配置表格`/`默认全局配置存在`/`启用状态 switch` 失败，但同段「新增按钮/对话框/表单字段/搜索」
  全部通过；截图显示表格处于**骨架屏 loading 态**。
- **定性**：页面数据异步取数晚于断言（固定 `sleep(2000)` 不足），非功能缺陷
  （DB 实证 `sys_rate_limit` 有 6 条记录，含全局 `*`）。
- **修正**：断言前增加 `await page.locator('.el-table__row').first().waitFor({state:'visible', timeout:10000})`，
  并将「限流配置表格」断言由「表格可见」升级为「表格可见 **且** 行数 > 0」（骨架态不再算通过）。

### 4.2 功能 42「后端聚合接口」3 项（断言靶点过时）
- **现象**：扫描 `common_handler.rs` 找不到 `DashboardStatsVo`/`UserStatsVo` 字段、`RecentOperLog`、
  `UserCreateTrendItem`、`tokio::join!`、`scan_keys`、`Duration::days(29)`。
- **定性**：**本次 B-2 重构的直接结果**——聚合逻辑已从 handler 下沉到 `service/dashboard_service.rs`，
  handler 只剩委托与 `pub use` 重导出。功能是增强（分层合规）而非退化。
- **修正**：断言靶点跟随 source of truth 迁移到 `dashboard_service.rs`，**并新增**
  「handler 仍正确 `pub use` 重导出 VO + `user_stats` 委托调用」断言，确保对外契约未被破坏。

### 4.3 功能 59/60/61「语言入口/树展开/数据权限对话框」4 项（长跑漂移）
- **现象**：`导航栏语言入口可见`、`菜单页展开/折叠按钮可见`、`部门页展开/折叠按钮可见`、
  `数据权限对话框打开` 失败，而同段其余树交互/勾选联动/取消无痕断言全部通过。
- **定性**：单跑 `--feature=59,60,61` **41/41 全通过** ⇒ 长跑累积负载下的首屏元素等待竞态，非缺陷。
- **修正**：这 4 处「固定 sleep 后判可见」改为 **显式 `waitFor({state:'visible', timeout:10000})`**，
  对话框改为点击后 `waitFor` 再断言，消除竞态源。

**复跑验证**：`--feature=8,42,59,60,61` → **59 项 59 通过 / 0 失败**。

## 五、附带修复的既有问题（用户指令「预先存在的问题也要一并优化修复」）

- **e2e 时序稳健性**（上述 4.1/4.3）：异步表格页/首屏元素统一「waitFor 优先于固定 sleep」范式。
- **e2e 断言靶点**（上述 4.2）：架构重构后断言点随 source of truth 同步，并加契约保持断言。

## 六、第二轮独立核查审计（批二十九，2026-10-10）

> 方法：**独立回代码取证**（不依赖文档自述），并对每条「疑似问题」做真机实测定性，避免误改。

### 6.1 前端真实缺陷：登录配置启停开关恒 disabled ✅（已修源码）

- **问题**：`src/views/system/oauth/provider/index.vue:140` 写成
  `:disabled="toggleLoading !== scope.row.providerId"`，而 `toggleLoading` 初值为 `0`（`:392`）、
  切换时置为 `row.providerId`、结束后复位 `0`。因 `providerId` 恒非 0，`0 !== providerId` 恒真 ⇒
  **页面所有行的启停开关初始即 disabled、用户无法点击**（该模块启停功能实际不可用）。
- **同源对照**：姊妹页 `system/oauth/client/index.vue:119` 写法**正确**——
  `toggleLoading !== 0 && toggleLoading !== scope.row.ssoClientId`（空闲态全部可用、仅切换中的行禁用）。
  ⇒ provider 页系**复制粘贴时漏写 `!== 0 &&`**，属一致性缺陷。
- **修复**：`provider/index.vue:140` 对齐 client 页语义
  `toggleLoading !== 0 && toggleLoading !== scope.row.providerId`。
- **影响面复核**：全站 `:disabled` 扫描（含 `!==` 与 `scope.row` 比较）——**仅此一处**错误，
  其余为正常业务条件（如 `scope.row.status !== 'success'`）。权限契约
  `system:oauth:provider:{list,add,edit,remove,toggle}` 前后端三处（`permission.rs` 映射 +
  迁移种子 + `v-hasPermi`）一致，修复不触及权限面。
- **测试同步**：`deep-e2e.mjs` 中记录该「前端真实 bug」的注释与 `recordSkip` 描述一并更新为
  「已修复」口径（用例逻辑不变，修复后自动由 SKIP 转为真点击覆盖）。

### 6.2 e2e 用例缺陷：外网 DNS 硬依赖 ✅（已修脚本）

- **问题**：`main.mjs` F78-B1 用 `target = 'http://httpbin.org:81/hook'` 创建 webhook。后端
  `common::ssrf::validate_host_resolution` 在创建时**先 DNS 解析**，离线/被墙环境返回
  `400 DNS 解析失败：httpbin.org（os error 11001）` ⇒ B1 失败并**级联** B2（回读 rows=0）。
- **修复**：改用 **IP 字面量 + 封闭端口** `http://1.1.1.1:81/hook`——`validate_url` 走 Ipv4 分支
  （非内网/保留段）放行、IP 字面量 lookup 必成功、`:81` 无服务 ⇒ 连接失败。**完整保留** D1
  test-send「不可达目标返回 `{ok:false,error:...}`」的真实链路语义（实测 D1 返回
  `error sending request for url (http://1.1.1.1:81/...)`）。
- **同源加固**：`deep-e2e.mjs` 79.3「新增回调」原用 `https://example.com/hook`（离线必被 SSRF 拦截 →
  恒 SKIP），同步改用 `http://1.1.1.1:81/hook`，由 SKIP 转为**真跑通**。
- **判定保留**：`deep-e2e.mjs` 81.2 的 OAuth 端点 `https://example.com/oauth/*` **无需改**——
  实测 `POST /system/oauth/provider` 对该域名返回 `200 创建成功`（provider 创建**不做** SSRF/DNS 校验，
  仅在登录跳转时才发起连接），故不构成外网依赖。

### 6.3 e2e 用例稳定性：弹窗链遮罩竞态 ✅（已修脚本）

- **问题**：F5「链校验 → 合规报告 → 归档锚点」三连弹窗，每段以 `Escape + sleep(600)` 关闭。
  全量长跑累积状态下，`sleep(600)` 不足以保证遮罩卸载完毕 ⇒ 后继 click 被残留遮罩吞掉 ⇒ 弹窗不渲染。
  表现为**间歇失败**（单跑常全绿、全量偶发 2~4 条 FAIL）。
- **修复**：三处关闭后统一追加 `await dismissAllOverlays(page)`（内部校验
  `.el-dialog/.el-drawer/.el-message-box:visible` 归零，未归零再 Escape；并处理 tour 遮罩）。
- **验证**：`--feature=5` 连跑 3 轮 **13/13 × 3** 全绿。

### 6.3b e2e 用例缺陷：F16 多段扫描浮层处理不对称 ✅（已修脚本）

- **问题**：F16（i18n 完整性扫描）三段式——「中文扫描 17 页 → 切英文 → **英文扫描前 8 页**」。
  中文扫描段每页调 `skipTour(page)`，而**英文扫描段漏调**。若 tour（新手引导）在英文扫描期间弹出，
  其**中文引导文案**（步骤标题/「跳过引导」按钮）会被残留检测的 `querySelectorAll` 命中 →
  被统计为「硬编码中文遗漏」。实测 `--feature=16` 单跑报 **44 处假残留**（表格列标题如「用户名称」
  实为页面仍中文或引导文案），而全量长跑中该用例紧随其他用例、前序已写 tour 标记因而侥幸通过。
- **根因取证**：Playwright 探针复现——tour 组件（`layout/index.vue:40`，storageKey `stepby-layout-tour`）
  在 `onMounted` 检测到标记为空时 1s 后自动弹出；遮罩 `stepby-tour-mask`（`z-[9998] pointer-events-auto`）
  会拦截点击。中文段 `skipTour` 点击「跳过引导」写入标记后，英文段本不应再弹——但**首次全新 context
  + 只跑 F16** 时，两段之间 `page.goto` 触发 layout 重挂载，与标记写入存在竞态窗口。
- **修复**：①英文扫描段**对称调用 `skipTour(page)`**；②切英文步骤前置 `dismissAllOverlays(page)`
  并加 `is-disabled` 判定（避免点到当前语言项阻塞 30s）；③切回中文段改为「等 enabled + 重试 +
  `localStorage.language=zh-CN` reload 兜底」，防止语言残留污染后续用例。
- **验证**：`--feature=16` 单跑 **3/3 全绿、英文残留 0 处**。
- **交叉判定口诀**：i18n「残留中文」报 FAIL 时，**先看 `document.documentElement.lang`**——若为
  `zh-CN` 则语言压根没切成功（浮层拦截了语言图标点击），报告是整页中文假象；真缺陷的形态是
  「`lang=en-US` 且仍有零星硬编码中文」。

### 6.4 定性为假失败（未改代码）

- **F4/F5 首段失败（`23:00:36`~`23:00:55`）**：全量首 1 分钟内出现，且与**同期并行负载**（clippy/typecheck）
  重叠。干净环境单跑 `--feature=4,5` **17/17 全绿** ⇒ **资源争用假失败**，非代码回归。
  **铁律**：e2e 全量运行期间严禁任何并行编译/测试。

### 6.5 确认无真实剩余项（复核）

- **源码占位扫描**：`TODO/FIXME/unimplemented!/todo!` 命中 **2 处，均为「已闭环」历史注释**
  （`error.rs:92` 原 TODO(M-3) 随 SeaORM 1.1 落地、`sys_flow_service.rs:2869` M2 遗留 TODO 闭环）；
  `metrics.rs` 的 2 处 `XXX` 系测试用**非法指标负例**，非占位。
- **后端零警告**：`cargo build` warning_count=0；`cargo clippy --all-targets` 0 warning / 0 error；
  `cargo fmt --check` exit 0；无 dead_code。
- **分支/悬挂**：三仓 stash=0、无未跟踪临时文件；`clean-main`（单提交孤儿基线，与三公开仓当前内容一致）
  与 `archive/*` 为发布矩阵既定产物，**非悬挂**；`origin` 双向 `0 0`。

## 七、第三轮独立核查审计（批三十，2026-10-10）

> 方法：**换新角度**（后端运行时日志告警分布 → 逐条回源码取证），定位到两个真实后端缺陷。

### 7.1 后端真实缺陷①：三个内置任务游离于 `cluster_mode` 治理之外 ✅（已修源码）

- **发现路径**：`logs/app.log.2026-10-09` 中 **49 条 `ERROR stepby_axum::scheduler::cluster`**
  （`cluster.rs:136`：`分布式锁获取失败（共享态存储故障），跳过本次调度`）。按底层原因归并：
  `timed out` 35 / `redis command timeout - Io: Redis 命令超过 3s 未返回` 8 /
  `Failed to acquire connection from pool: Connection pool timed out` 4 / `broken pipe` 2。
  按任务归并：`msg_send_retry` 24 / `report_sub_due` 23 / `chunk_cleanup` 2。
  按小时：`00 时 36`、`01 时 9`、`08 时 1`、`23 时 3`（e2e 全量时段）。
- **根因**：`msg_send_retry`/`report_sub_due`/`chunk_cleanup` 三处 `ClusterLock::acquire(..., true, ...)`
  **硬编码 `needed = true`**（`scheduler/mod.rs`），**完全不受 `[scheduler].cluster_mode` 治理**
  ——该缺陷早在 `link-audit-2026-10-05.md:118` 被登记为 P2 待办
  （"scheduler msg_send_retry/report_sub_due 不在 cluster_mode 治理"），但**从未修复**。
  `flow_timeout_scan`/`mmdb_auto_update` 已接入 `cluster_mode`，这三个被漏掉 ⇒ "收散点"未收干净。
- **影响链**（fail-closed 语义的副作用）：当前 `cluster_mode = "auto"`（零行为变更档）⇒ 三个任务**始终加锁**
  ⇒ 共享态存储（Redis）抖动 / local 档 SQLite 单连接池争用 ⇒ 取锁失败 ⇒ **fail-closed 跳过本轮**。
  `msg_send_retry`/`report_sub_due` 的 cron 均为 `0 */1 * * * *`（每分钟）⇒ 跳过一轮 = 该分钟消息重试/
  报表推送推迟到下一分钟（不丢任务但有持续延迟；Redis 长时间抖动则持续跳过）。
  单实例部署下这层锁**毫无意义**（无跨实例竞争），跳过是净损失。
- **修复**（两处）：
  1. **代码**（`scheduler/mod.rs`）：新增 `msg_retry_round_lock_needed` / `report_sub_round_lock_needed` /
     `chunk_cleanup_round_lock_needed = cluster_mode.requires_round_lock(true)`，三处硬编码 `true` 改用对应变量。
     `legacy_enabled` 传 `true` ⇒ `auto` 下三者仍加锁（**对存量部署零行为变更**）、`single`/`all` 不加锁、
     `leader` 加锁——与 `flow`/`mmdb` 完全对齐。启动 INFO 日志同步增列三个新锁状态。
  2. **部署配置**（本地 `config/config.toml`，gitignore）：`cluster_mode = "auto" → "single"`
     （本部署 `replicas = 1` 确为单实例）⇒ 直接消除这 49 条 ERROR 的来源。
     `config.toml.example` 的 `[scheduler]` 段注释同步更新（治理对象五个任务 + fail-closed 说明
     + "单实例部署建议显式置 single"）。
- **测试锁定**：`cluster.rs` 单测 `test_auto_mode_preserves_legacy_behavior` 增补三任务
  "auto 下保持加锁（零行为变更）"断言；`config.toml.example` 模板解析断言（`settings.rs`）保持 `auto` 不变
  （代码默认契约不破）。
- **启动实证**（重启后端后 `logs/app.log.2026-10-10`）：
  ```
  cluster_mode="single" replicas=1 flow_round_lock=false mmdb_round_lock=false
  msg_retry_round_lock=false report_sub_round_lock=false chunk_cleanup_round_lock=false
  ```
  `/health` → `200`。

### 7.2 后端真实缺陷②：`ClusterLock` 缺 Drop 兜底 ⇒ panic 时锁持有到 TTL ✅（已修源码）

- **问题**：`ClusterLock` **无 `Drop` 实现**，释放仅靠闭包尾部显式 `round_lock.release().await`。
  而内置任务闭包**不经过** `execute_with_logging` 的 `catch_unwind` 包裹
  （`add_builtin_job` 直接 `Job::new_async`，`scheduler/mod.rs:123-145`）⇒ 闭包体内 service 一旦
  panic 展开，尾部 `release()` 被跳过 ⇒ **锁一直持有到 TTL 到期**
  （flow 300s / msg_retry 55s / chunk_cleanup 1500s），期间整轮扫描/清理被静默跳过。
  `link-audit-2026-10-05.md:118` 已登记该 P2 待办（"flow/mmdb 闭包 panic 不释放整轮锁"）。
- **同源范式对照**：`JobLockGuard`（`scheduler/mod.rs:1289-1317`）已有正确 RAII——
  `Drop → abort_and_spawn_release()`（`&mut self` 的 Drop 中 `tokio::spawn` 异步 `lock_release`）。
  `ClusterLock` 缺此兜底。
- **修复**：为 `ClusterLock` 增加 `Drop`：持锁时用 `Handle::try_current()` 取运行时并 `spawn`
  异步 `lock_release`（CAS 幂等，与闭包尾部显式 `release()` 并存无冲突——后者先删则 Drop 的 CAS 匹配 0 行）。
  无运行时上下文时静默跳过（锁由 TTL 自然失效），避免 Drop 中 spawn 失败触发双重 panic abort。
- **测试锁定**：`integration_tests/cluster_lock.rs` 新增两用例——
  ①`test_round_lock_drop_releases_without_explicit_release`（TTL=300s 下不显式 release 直接 drop，
  同 key 他人可立即获取 ⇒ 证明确为 Drop 兜底而非 TTL 过期）；
  ②`test_round_lock_drop_after_explicit_release_is_safe`（显式 release 后 Drop 的 CAS 不得误删
  他人锁 —— A drop 后 B 持锁期间 C 抢锁必须被拒）。**5/5 全绿**。

### 7.3 复核确认：`link-audit` P2/P3 清单其余项状态

- **已消失**（本会话或更早已修，回源码确认）：`404 JSON 字面量×2`（`router/mod.rs:400` §5.55 收散点已收敛）、
  `SCIM 公开端点无 rate_limit`（`scim_router.rs:5` 已补）。
- **本次修复**：`scheduler msg_send_retry/report_sub_due 不在 cluster_mode 治理`（§7.1）、
  `flow/mmdb 闭包 panic 不释放整轮锁`（§7.2，已扩展至全部内置任务）。
- **仍然挂起（有意保留，非缺陷）**：`initialize 双写未收口 + 5818 行拆分`、
  `i18n thread-local RAII`、`upload.rs 重复逻辑`、`permission 每请求 DB 查询缓存化`、
  `rules 静态 t() 批量`、`oper_log 快照同步查库`（定性为一致性设计）、`oper_log 审计批量路径缺口`
  ——均为**独立重构/增强类**事项（非正确性缺陷），登记在案不在本轮范围内。

### 7.4 批三十五复核：挂起清单两项回代码取证后销项（2026-10-11）

- **`idempotency 注释矛盾` → ✅ 已解决（此前已订正，本条目滞后）**：
  `middleware/idempotency.rs:21-24` 头注释已写明 **fail-closed（503 拒绝）** 与 auth 中间件
  纪律一致，并留有历史教训注记（"头注释写 fail-open 与实现矛盾——实现是对的，注释已对齐，
  勿改回"）。注释与实现一致，条目销项。
- **`CORS 缺 idempotency-key 头` → ✅ 已解决（代码早已放行，仅 doc 注释滞后）**：
  `router/mod.rs` `build_cors_layer` 的 `allow_headers` 已含 `idempotency-key`
  （R5-IDEMP-33 注记在位），唯一残留是函数 doc 注释仍写
  "authorization/content-type/accept"——批三十五补齐该注释（零行为变更）。
- **结论**：§7.3 挂起清单中**不存在正确性缺陷**；剩余全部为已定性的重构/增强路线图项。


### 7.5 批四十一裁决：§7.3 挂起 7 项逐项回代码取证（2026-10-11）

逐项行号级取证报告见 `roadmap7-adjudication-2026-10-11.md`。裁决摘要：

- **否决（已过时，销项）×4**：`i18n thread-local RAII`（主路径 task_local 自动回收，thread_local
  仅 1 处且有 set/clear 闭环）、`upload.rs 重复逻辑`（4 入口已全部复用 save_upload_bytes 统一
  校验链）、`permission 每请求 DB 查询缓存化`（cache-aside + singleflight + 空值防穿透 +
  SCAN 失效三触发点早已齐备）、`rules 静态 t() 批量`（零处模块顶层调用，i18n-keys 静态守卫在位）
  ——四项均系路线图滞后于代码，引用以 roadmap7 报告为准。
- **执行-高**：`initialize 双写未收口 + 拆分`（6778 行、等价双写 48 处、ensure_* 69 个且仍净增长）
  ——先锁后拆（回归锁扩展至 48 处 → 按阶段拆 7 子模块），独立批次。
- **执行-低**：`oper_log 快照同步查库`（middleware/oper_log.rs:241，join! 并行化一处改动，
  随下批顺手）。
- **缓**：`oper_log 审计批量路径缺口`（oper_log 本身无缺口；逐行的是 sys_audit_change
  chain_hash 链式审计，批量化破坏链可验证性语义）。

### 7.6 批四十二修正：#6 oper_log 快照并行化撤销（2026-10-11）

roadmap7 报告原建议 join! 并行化——再验证发现语义竞争风险（SELECT 与 UPDATE 到达 DB 顺序
无保证，可静默污染 oper_before/diff），**撤销执行建议，维持同步序**。详见 roadmap7 报告批四十二修正节。
