# b407：录制回放执行记录保留期清理（run + 终态任务行）

日期：2026-11-30 ｜ 专项：录制链路深挖（b406 延续）｜ 状态：已闭环

## 1. 立案取证

**B407-1（唯一立案）：`sys_op_recording_run` 与 `sys_task` 均无任何运行期清理。**

- `sys_op_recording_run`：每次回放一行（含逐步骤 `detail_json`；上界 = `MAX_STEPS_PER_RECORDING=200` × `RESPONSE_EXCERPT_BYTES` 截断 ≈ 数百 KB/行）。全仓 grep 无 `delete_older_than`、scheduler 清理轮无条目——**只有管理端逐条删除**。高频回放（每日数百次）一年数十万行无限增长。
- `sys_task`：任务进度中心（`replay` / `operlog_export` / `other`），每次任务一行，同样无清理。
- 同族定位：b397（调度日志）/ b398（推送记录）/ b404（AI 历史）/ b405（存量收敛）的延续——"高频写入无保留期清理"族的第四/五例（本批一次接两张表）。

## 2. 方案（跟随 job_log 先例）

- **配置面**：复用 `[sys_log].retention_days`（job_log 先例明示"运维观测数据价值半衰期一致，复用同一 retention_days"），**不新增配置键**；无防篡改链直接删。
- **run 删除器** `OpRecordingRepository::delete_runs_older_than(cutoff, tenant_scope)`：按 `started_at.lt(cutoff)`（非空、语义锚点）；running 行也可清（b177 回收器每 5 分钟把陈旧 running 落成 failed，能活到保留期还在 running 只可能是 DB 异常态，删除等价于回收）。
- **task 删除器** `SysTaskRepository::delete_finished_older_than(cutoff, tenant_scope)`：`status.is_not_in(OPEN_STATUSES)` + `create_time.lt(cutoff)`——**只清终态**（pending/running 可能还在跑，清理轮无权断言结局）；`create_time` 可空列对 `lt` 恒不匹配 ⇒ 无时间的行保守不删（fail-safe）。
- **scheduler 接线**：`cleanup_expired_logs_inner` 第十一类子清理（run + task 两删器独立失败各自 push）；failures 计数锁同批 10→12（b400 教训：新增一类必须同批改计数）。

## 3. 同类横向检索（铁律三）

| 维度 | 检索键 | 命中点与判定 |
|------|--------|-------------|
| 同判据（无限增长族） | 全部 entity 表逐一对照清理轮十类 | `sys_backup_log` 走备份轮转上限（`RETAIN_SUCCESS_BACKUPS`，`delete_backups` 连带删 log 行）**有界 ⇒ 证伪**；站内信/notify 表不存在；`sys_flow_*` 审批凭证（模块头声明永不清理）；`sys_op_recording` 本体是用户资产显式管理**不在本域**。十类 + 日志文件全覆盖，无漏网 |
| 同入口 | `cleanup_expired_logs_inner` 十一臂 | run 与 task 同臂接线（cutoff 同源同键） |
| 同渲染分支 | 管理端"任务中心 / 回放记录"页 | 清理只影响历史展示，在跑任务行（running）不删 ⇒ UI 无撕裂 |
| 共享工具全部调用方 | `delete_runs_older_than` / `delete_finished_older_than` 均为本轮新建 | 唯一调用方 = 清理轮；无既有调用点受影响 |

**证伪登记**：detail_json 有界（200 步 × excerpt 截断）；双通道提示互补不冲突（TaskProgress 浮层=进度中心、ElNotification=结论跳转，形态不同）；前端 store 命令缓存闭环（Manager 全走 `upsertLocal/removeLocal`，两处挂载核对）；导入走 `normalize_step` 共用校验（空步骤 + 步数上限 + 逐条判据）；命令列表按 `sort, command_id` 稳定排序；execute 资源闸在 replay service 层持至结束（b320 正确形态，handler 不重复取闸）。

## 4. 判据与验证

- **行为 4 测**（真实迁移 schema / mem_db + 真实 DB）：
  - `delete_runs_older_than_keeps_boundary_and_fresh_rows`：只删过期行，边界行（恰等于 cutoff）保留，过期 running 可清；
  - `delete_runs_older_than_respects_tenant_scope`：Some(tid) 只删该租户；
  - `deletes_only_finished_rows_older_than_cutoff`：**在跑行（running/pending）必须保住**（4≠2 当场红）；
  - `tenant_scope_filters_the_delete`：租户/平台行不动。
- **计数锁**：12 臂断言 + "run 与 task 两个删除器都必须接线"（少一个 = 另一张表继续无限增长）+ "必须读 `[sys_log].retention_days`"。
- **变异两向全红**：
  1. 摘 task 删除器的终态过滤 ⇒ 行为测试红（rows_affected 4≠2，在跑任务被误删被精确抓回）；
  2. 摘 scheduler 的 run 删除器接线 ⇒ 计数锁红（"两个删除器都必须接线"命中）。

## 5. 教训

- **Edit 工具吞闭括号**：以"方法 + impl 闭 `}`"为 old_string 追加方法时，new_string 忘了补 impl 闭括号 ⇒ E0583 未闭合分隔符。追加方法到 impl 尾部时 old/new 都必须含闭括号。
- **cargo test 过滤词匹配的是测试名不是函数名**：`delete_finished_older_than` 只匹配到方法定义所在文件不含该子串的测试名——过滤词要按完整路径或测试名（`sys_task::tests::retention`）取。
- 夹具形态照抄 job_log 先例（`test_support::migrated_db()` + seed 函数 + lt 边界三行组），零方言差异。

## 6. 提交

- stepby-axum：`repository/op_recording.rs`（run 删除器 + 2 测）/ `repository/sys_task.rs`（task 删除器 + 2 测）/ `scheduler/mod.rs`（接线 + 计数锁 10→12）
- 根仓：台账 + CHANGELOG + deploy/README 配置矩阵（无新键行）
