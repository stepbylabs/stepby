# 质量批次 b486 — 租户数据包截断必须随响应出站

- 日期：2026-12-15
- 起点：根仓 `c2adfcf` / axum `1973a22` / vue `5371a7c`，三仓 clean
- 终点：axum `1fabb29` / vue `ff905ef`；根仓随本台账一并提交
- 范围：租户数据包导出（平台代管导出 + 租户自助导出）

## 1. 扫描取证

b485 台账留下的下一轮线索是“其余导出 DTO 的 OpenAPI 是否仍暴露 pageNum/pageSize”。继续扫描导出链路时，先发现一个更直接的数据正确性问题：

`sys_backup_service::export_tenant_package` 在单表超过 `EXPORT_MAX_ROWS` 时会把表名放进离线包的 `truncatedTables`，并在 WARN 日志里记录；但：

- `BackupCreateVo` 没有这个字段；
- 平台侧租户页与租户侧备份页都只根据 `downloadBackup` 是否认账提示“已导出”，从未读取截断事实；
- 用户下载到的是一份不完整的数据包，界面却显示成功。

这不是“少一个提示”的体验问题：租户数据包被用于留档/迁移，使用者会把“下载成功”当成“数据完整”。b476 已经把截断事实写进包体，但没有让它到达**接口响应**与**页面**，属于“事实存在、消费点看不见”。

## 2. 落地

### F1 后端响应携带截断清单

`src/service/sys_backup_service.rs`：

- `BackupCreateVo` 新增 `truncated_tables: Vec<String>`，序列化为 `truncatedTables`；
- `#[serde(skip_serializing_if = "Vec::is_empty")]`：整库备份/自动备份响应形状不变；
- `export_tenant_package` 把同一个 `truncated_tables` 同时写入包体和响应 VO（包体使用 clone，避免响应侧只剩空值）；
- 新增序列化契约测试与接线锁：
  - `backup_create_vo_surfaces_tenant_export_truncation`；
  - `tenant_export_body_wires_truncated_tables_into_response`（静态检查包体与响应共用同一变量）。

### F2 两个前端入口都消费截断事实

- 新增 `src/utils/backupExport.ts::formatTruncatedTables`：最多展示前三个表名，超出用省略号，总数由调用方传入；
- `src/views/system/tenant/index.vue`（平台代管导出）：有 `truncatedTables` 时用 `msgWarning` 替代成功提示，点名表名与总数；
- `src/views/system/backup/index.vue`（租户自助导出）：同一逻辑，复用同一个格式化函数；
- 新增 `tenant.exportTruncated` 与 `backup.tip.selfExportTruncated` 中英文案；
- `TenantExportVo` 改为 `BackupCreateVo` 的类型别名，避免同一返回形状在两处各写一份后漂移。

### F3 测试

- 后端：`cargo test --lib backup_` **37 passed / 0 failed**；
  - `backup_create_vo` 2 passed；
  - `tenant_export_body` 1 passed。
- 前端：
  - `backupExport.test.ts` 3 passed；
  - `backupPage.test.ts` 8 passed（新增截断分支）；
  - `capabilityGuard.test.ts` 8 passed（新增平台侧截断分支）；
  - 三个文件合计 **19 passed**；
  - i18n 双语/占位符 **51 passed**；
  - `npm run typecheck` PASS；
  - 改动文件 ESLint PASS、Prettier PASS。

## 3. 真机探针

后端重启到 b486 二进制（PID 26600，`/health` UP，DB/Redis UP）。

### 无截断路径

- `POST /system/backup/tenant-export/2712` → `backupId=586`，响应没有 `truncatedTables`；
- 下载包体解析：`format=stepby-tenant-package`、`version=1`、`truncatedTables=[]`；
- 说明空数组不序列化，旧响应形状兼容。

### 截断路径

- 向 `sys_user_pref` 注入租户 2712 的 **50,001** 行探针数据；
- `POST /system/backup/tenant-export/2712` → `backupId=587`，响应：
  ```json
  {"backupId":587,"truncatedTables":["sys_user_pref"]}
  ```
- 下载 14,453,273 字节包体，解析：
  - `truncatedTables = ["sys_user_pref"]`
  - `tableCounts.sys_user_pref = 50000`
  - `tables.sys_user_pref` 实际 50000 行
- 探针数据与 backup 586/587 已清理，`sys_user_pref` 租户 2712 行数为 0，`sys_backup_log` 中 586/587 均为 0。
- 提交后复跑 `python scripts\dangling_audit.py`：stepby-vue 本轮 lint-staged 备份 `7e318b8` 与最终提交树哈希相同（`514974b…`），已并入归档引用并登记；基线归档 304→305，33 枚已知不可达、无新增。

## 4. 同类横向检索（四维）

| 维度 | 检索键 | 命中点 | 判定 |
|---|---|---|---|
| 同一判据 | `truncatedTables` / `truncated_tables` | 仅 `export_tenant_package` 的单表上限分支 | 同类点只有这一处，已覆盖 |
| 同一入口 | `tenant-export/{tenantId}` 与 `self-export` | 两个 handler 都调用同一 service | 同一 service 返回值同时修复，两个入口都覆盖 |
| 同一渲染分支 | `truncatedTables` 消费 | `views/system/tenant/index.vue`、`views/system/backup/index.vue` | 两处都改为警告分支，并共用 `formatTruncatedTables` |
| 共享工具全部调用方 | `formatTruncatedTables` | 上述两个页面 + `backupExport.test.ts` | 新增工具的全部调用方均在同一批覆盖 |

## 5. 验证记录

- `cargo fmt --all -- --check` PASS；
- `cargo clippy -j 4 --workspace --all-targets -- -D warnings` PASS（51.43s）；
- `npm run typecheck` PASS；
- 前端 19 + 51 条定向测试 PASS；
- 真机探针覆盖“无截断/有截断”两条路径。

## 6. 未纳入本轮（下一轮线索）

- 其余导出 DTO 的 OpenAPI 仍把 `pageNum/pageSize` 暴露给客户端，而导出服务实际只把 `PageDomain` 用于排序、不使用分页。这是契约文档准确性问题，不是本轮 b486 的数据完整性缺陷；下一轮可评估导出专用 DTO 或 OpenAPI 参数投影。