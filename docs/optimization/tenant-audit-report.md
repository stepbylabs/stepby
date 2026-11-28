# 多租户隔离审计报告（自动扫描候选）

- 生成时间：2026-11-28T16:20:42.319Z
- 扫描文件：589（跳过未变更 0）
- 候选总计：9
- 规则命中：R1=1，R6=1，R8=7
- 白名单规模：queries 109 / writes 13 / callSites 84 / uniques 12 / redisKeys 10 / roleKeyAdmin 0（键活性见 R10）

> 本报告为**候选集**：每条均需回代码人工复核后才可写入定案文档。
> 白名单见 `scripts/tenant-audit-allow.json`。

## R1 查询过滤可达性（读路径无租户过滤）（1）

| 严重度 | 位置 | 符号 | 说明 |
| --- | --- | --- | --- |
| medium | stepby-axum/src/repository/sys_oauth_client.rs:150 | stepby-axum/src/repository/sys_oauth_client.rs::find_by_pks_conn | find_by_pks_conn() 查询租户表 [sys_oauth_client] 但函数体内无 tenant 过滤/归属证据；1/1 个调用方含 tenant 维度 → 需逐条调用路径确认是否都过滤 |

## R2 写路径归属（落库未写 tenant_id）（0）

无候选。

## R3 Redis key 命名空间租户维度（0）

无候选。

## R4 迁移 ↔ AppInitializer 双源一致性（0）

无候选。

## R5 唯一域未含 tenant_id（0）

无候选。

## R6 前端租户感知普查（信息级）（1）

| 严重度 | 位置 | 符号 | 说明 |
| --- | --- | --- | --- |
| info | stepby-vue/src | frontend-census | 前端租户感知普查：api 目录 64 文件 tenant 字段=有；views 目录 134 文件 tenant 字段=有（windows=需人工判定各域列表页是否展示租户列/筛选） |

## R7 会话/令牌结构体缺租户标识（0）

无候选。

## R8 Phase 3 就绪度断言（§27 五项决策 + 提权/门禁断言 ↔ 代码现状）（7）

| 严重度 | 位置 | 符号 | 说明 |
| --- | --- | --- | --- |
| info | stepby-axum/src | R8 PASS R8.1 | R8.1 已就绪：4 张表实体齐备（sys_tenant、sys_tenant_package、sys_tenant_domain、sys_tenant_menu）且 AppInitializer 有兜底 |
| info | stepby-axum/src | R8 PASS R8.2 | R8.2 已就绪：config 缓存已两层（平台默认 + 租户覆盖，key 含 tid） |
| info | stepby-axum/src | R8 PASS R8.3 | R8.3 已就绪：已找到 host→租户 解析/注入点（stepby-axum/src/middleware/auth.rs、stepby-axum/src/middleware/tenant_host.rs、stepby-axum/src/middleware/uri_limit.rs） |
| info | stepby-axum/src | R8 PASS R8.4 | R8.4 已就绪：套餐白名单三处生效点齐备（授权∩ ensure_menus_in_package / 路由剪枝 prune_menu_tree_by_whitelist / 降级收敛 converge_tenant_role_menus） |
| info | stepby-axum/src | R8 PASS R8.5 | R8.5 已就绪：get_routers 已带租户/套餐维度（&self, user_id: i64, caller_tid: i64, ) -> Result<Vec<RouterVo>, ServiceError> {） |
| info | stepby-axum/src | R8 PASS R8.6 | R8.6 已就绪：超管判定基于 sys_role.is_system + tenant_id==0（is_platform_super_admin），无 role_key 依赖 |
| info | stepby-axum/src | R8 PASS R8.7 | R8.7 已就绪：tier 2 过滤矩阵与授予前门禁齐备（tier2-filter-matrix-2026-09-25.md + stepby-axum/src/common/dataset_scope.rs、stepby-axum/src/common/tenant.rs、stepby-axum/src/repository/sys_tenant_menu.rs） |

## R9 白名单函数的调用点复核锁（R1 函数级豁免的补偿规则）（0）

无候选。

## R10 白名单活性（登记指向的符号/表字段是否还存在）（b341）（0）

无候选。
