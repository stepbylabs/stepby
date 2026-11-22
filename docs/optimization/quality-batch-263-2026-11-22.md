# 质量优化台账 b263（2026-11-22）

## 1 起点与基线

- 起点：根仓 `b6bd1cf`（b262 终态）/ stepby-axum `0c2833d` / stepby-vue `eada57e`，三仓 tracked 干净、悬挂 18 枚无新增、无残留进程。
- 本轮性质：**三路限时深审（15 tool turns）+ 主审独立回码 + 1 项落地**。
- 全量断面 b257，本轮增量第 6 轮，只测变化面。
- 与 b233–b262 刻意不重叠：不碰步骤上限闸/全局搜索净化/SSO缓存/TC3/PII日志/邮件三态/
  dataRule/围栏单源/门禁数同步/CI checkout/useExport重入闸/焦点族/字段长度/查询空串/
  写闸族/方言门禁/i18n冻结/悬挂归档。

## 2 三路深审与主审复核裁决

> 深审结论一律以主审回码实测为准；夸大项、无受害者项、已有约束项证伪不立项。

| 来源 | 候选 | 主审复核 | 裁决 |
| --- | --- | --- | --- |
| 后端深审 | 备份失败路径半份产物泄漏 | 回码坐实：`File::create` 先落盘，spawn/timeout/wait 三条 `?` 早退不清理，清理散落 3 副本 | **坐实并修复** |
| 前端深审 | 跨页 selection 残留 | useCrudTable 翻页/筛选/刷新 clearSelection 已接线 | 证伪，不立项 |
| 前端深审 | 对话框层叠 Esc 串扰 | 嵌套 dialog 各自 close 语义独立 | 证伪，不立项 |
| 前端深审 | ErrorMonitor 动态键越界 | 联合类型钉死值域 + 两语键集合一致 + 无强转 | 证伪，不立项 |
| 门禁深审 | link-audit `--baseline` 无脑接受减少 | 人工手动刷新命令，未被 run-gates/CI 消费，提示语已含"确认合理后" | 不立项（设计意图，同 b262 check-menu-i18n） |
| 门禁深审 | e2e_flag_discipline 采集面只验数量 | 它递归扫全部 .mjs（不靠内容正则选文件），与 assertion_scan 的 `has_record_site` 正则选面不同，后者才需 MUST_INCLUDE 成员锁；"新增 .spec.ts 逃逸"不成立（单测非 e2e mjs） | 不立项 |
| 主审独立 | v-html XSS 面 | `escapeHtml`/`sanitizeHtml` 单一事实源，highlight 函数先转义再插标签 | 证伪（干净面） |
| 主审独立 | order_by_column 注入 | `common/page.rs` 标识符白名单 + 主动归一化，全 handler 共用 | 证伪（干净面） |

## 3 落地项与四维度横查

### 3.1 备份失败路径清理收口（P2）

- **证据**：`sys_backup_service.rs` 的 `run_backup_process`（:1058）在 SQLite 分支 `File::create(file_path)`（:1071）先建产物文件，随后
  - spawn 失败（:1080 `?`）、timeout（:1091 `?`）、wait 错误（:1092 `?`）三条早退路径直接返回，不清产物；
  - PG/MySQL 分支同样（:1136 spawn、:1145 timeout、:1151 wait 错误）。
  - 清理散落三处：`run_backup_process` 非零退出两处（:1094/:1154）+ `create_backup` 空产物一处（:842）。
  - 用户反复触发 spawn 失败/超时（如 sqlite3/pg_dump 缺失、慢库超时）即持续残留半份文件，磁盘膨胀不可自修复。
- **更优方案**：清理责任收敛到 `create_backup` 的 `status == "failed"` 唯一出口（:866 附近）——无论子进程 Ok/Err、
  退出码 0 但空产物、非零退出，失败一律在此清理一次；删掉子进程层两处散落清理。
  **结构上禁止再漏**：新增任何 Err 路径最终都会归并到 status=failed，自动被唯一出口覆盖。
- **四维度横查**：
  - ① 同一判据（半产物/临时文件清理）：全 service 清理点——`sys_backup_service` 的 `cleanup_sqlite_temp`（恢复临时库，
    :499/:708 + :536 sweep 兜底）、`remove_partial_backup`（本次收口）、`ip_location_service.rs:475/502`（临时下载文件，
    显式 `if let Err` 清理）——后两者各有独立收口，不同族，无遗漏。
  - ② 同一入口（写入文件后 spawn 的失败路径）：备份路径是唯一"先 create 产物再 spawn"的族；restore 路径
    （:1317/:1368 spawn）只读现存备份文件、不 create 新产物，SQLite 临时库走内部 cleanup——不同族。
  - ③ 同一渲染分支：无（后端）。
  - ④ 共享工具调用方：`remove_partial_backup` 改后仅一个生产调用点（唯一出口）+ 测试内的形状断言引用，无残留散落调用。
- **证伪测试**：`partial_backup_cleanup_is_single_sourced_at_failed_status` 以 `include_str!` 取生产段，断言
  ①`create_backup` 段内 `remove_partial_backup(&file_path)` 恰好 1 处；②`run_backup_process` 段内零清理副本；
  ③子进程执行链仍在（防守卫空转）。**变异实证**：注入第二份清理 → 精确转红"实际 2"，还原绿。

## 4 验证（本轮只测变化面，全量断面 b257）

| 项 | 命令 | 结果 |
| --- | --- | --- |
| 格式/clippy | `cargo fmt --all --check` / `cargo clippy --lib -- -D warnings` | 0 警告 |
| 备份模块 | `cargo test --lib sys_backup_service` | 8/8 PASS |
| 清理守卫变异 | 注入第二份清理 | 精确转红"实际 2"，还原绿 |
| 文档守卫（等待期抽验） | doc_baseline / md_table / heading / dup / n_claim / entry_glue | 6 把全 PASS |
| 门禁结构（等待期抽验） | `run-gates.py --selftest` + 文档族门禁 | 87 条 + 5/5 PASS，selftest 无状态污染 |
| b262 落地复验 | 门禁数三处对账 | 116/116/116 一致，doc_baseline PASS |

## 5 终态回填

- **改动面**：stepby-axum 1 文件（sys_backup_service.rs）+ 本台账；无前端/门禁脚本改动，gitlink 随 axum 更新。
- **深审结论留痕**：8 个候选/观察点逐条回码复核，7 个证伪/不立项、1 个坐实修复；未凑数。
- **提交**：stepby-axum `befb104` → 根仓（本次提交，台账 + 1 gitlink）。无 lint-staged WIP（axum 提交不触发 vue 钩子）。
- **悬挂**：wip 审计 18 枚 red=[] 无新增；eol 合规；门禁数三处一致。
