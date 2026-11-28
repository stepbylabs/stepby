# 质量批次 b384（2026-11-29）—— 轮转日志文件保留期清理（堆积缺陷收口）

## 一、扫描面与结论

本轮探针逐面核查（历轮已收口面快速复核）：

| 面 | 结论 |
|---|---|
| CSV/Excel 公式注入 | 已收口：`audit/handler.rs::neutralize_formula` + `common/excel.rs` 文本单元格防公式锁（`text_cells_starting_with_formula_prefix_stay_literal`）✓ |
| 定时任务重入 | 已收口：`lock:scheduler:{job_id}` 逐任务防重入锁 + 集群整轮互斥（scheduler/cluster.rs）✓ |
| 备份目录堆积 | 已收口：`BACKUP_KEEP_COUNT=10` 成功备份后自动轮转（含 130+ 份/15GB 历史教训注释）✓ |
| WS 断线重连 | 已收口：指数退避 1s→30s 上限 10 次 + CONNECTING 状态挡重入（b100）✓ |
| 上传大小上限 | 已收口：后端分场景 `max_size` 边读边累计中止 + 前端 Editor 5MB 预检（前端 ≤ 后端，方向正确）✓ |
| 日志按日轮转 | tracing_appender::rolling::daily 正常轮转 ✓ |
| **日志文件保留期** | **缺陷（本轮立案）**：轮转只新建不删除，`logs/app.log.YYYY-MM-DD` 无限堆积 |
| 前端 403/404 | 已收口：/403 路由 + whiteList + permission.ts 403 分支保留登录态 ✓ |
| 日志 DB 表清理 | 已收口：cleanup_expired_logs 五类（oper_log/logininfor/frontend_error/audit_change/msg_send_log）retention_days ✓ |

## 二、立案与修复

### b384-1：按日轮转日志文件无保留期清理（无限堆积）

**缺陷定性**：`tracing_appender::rolling::daily` 语义是"每次写按当日日期选文件"，**从不删除旧文件**——`cleanup_expired_logs` 内置任务（每日 03:00 + 启动补跑 + invoke_target 手动触发三径）此前只覆盖**数据库表**五类，文件面零覆盖。长期运行下 `logs/` 目录单调膨胀（同族先例：整库备份曾堆积 130+ 份/峰值 3.3GB/累计 15GB+ 后才补轮转，`sys_backup_service` 注释在案——日志文件是同族问题，且日志比备份更容易被忽视：没有"备份成功"事件提醒有人在看）。

**修法（三件套）**：

1. **判据单源** `src/common/log_file.rs`（新）：
   - `is_valid_log_file_name`：`app.log.` 前缀 + 严格 YYYY-MM-DD 数字段（4-2-2、纯数字、防穿越）——从 `monitor_log_handler` 私有副本**上收**（b375 教训：同名判据双副本 = 漂移温床）
   - `parse_log_file_date`：格式判据之上再过 `NaiveDate::from_ymd_opt`（拒绝 `2026-13-99` 形状合法假日期；**清理必须用它**，解析失败一律跳过不删——误删比漏删不可逆）
   - `resolve_log_root`：相对路径按进程 CWD 解析（与写入侧 tracing_appender 同口径，否则清理扫错目录）
   - `cleanup_expired_log_files(dir, retention_days, today_utc)`：白名单 + 日期 + 保留期三条件同时成立才删；`retention_days == 0` = 显式禁用（`Ok(None)`，不误报失败）；目录不存在 = noop；单文件失败计数不中断；NotFound 幂等按已删计（并发清理者安全）；子目录/白名单外文件只计数不触碰
2. **配置** `[log].file_retention_days`（`config.toml.example` 同步注释；serde 默认 30；`0 = 禁用`保留历史行为档）
3. **接线** `run_cleanup_expired_logs` 第六类：`Ok(None)` 打禁用日志；`Ok(Some)` 打四元统计（removed/kept/skipped/failed）；`stats.failed > 0` 与目录级 `Err` **两臂都登记** failures（语义不同：部分文件可重试失败 vs 整类 I/O 失败）；UTC 日期口径与文件名同源

### 四维同类检索（铁律 3）

| 维度 | 命中点 | 判定 |
|---|---|---|
| ① 同一判据 | `app.log.YYYY-MM-DD` 文件名判据副本 | handler 私有副本上收 `common::log_file` 单源（handler 5 处调用点改引用，其白名单行为锁测试原样保留仍绿）；全仓检索无第三副本（仅注释提及） |
| ② 同一入口 | cleanup_expired_logs 三触发径 | cron / invoke_target / 启动补跑三径同源 `run_cleanup_expired_logs`，单点接线自动全覆盖 ✓ |
| ③ 同一渲染分支 | 前端服务日志页 | `logtail.ts` 只传文件名参数、文件列表动态读目录，无"文件永不删除"假设 ✓ |
| ④ 共享工具全部调用方 | `common::log_file` 调用方 | handler + scheduler 两处；`LogConfig` 构造点 4 处（from_env_only + settings 测试夹具×2 + logger 测试夹具）全部补字段编译期强制 ✓ |

**顺带接线修正**：`failures.push` 形状锁 5→7（第六类两臂）+ b191 注释段"只折叠五类"同步改六类口径——形状锁刀口（`cleanup_expired_logs_inner` 函数体）恰覆盖新接线，编译期+测试期双防回归。

## 三、验证

- 新增单测 5：格式判据（穿越/畸形名）/ 日期语义（假日期拒绝）/ 清理行为（删 1 保留 4 跳过 3：cutoff 当天、保留期内、今天、未来日期均保留；假日期/白名单外/子目录不触碰）/ 禁用档与目录不存在 / 幂等二轮
- 夹具教训：首版断言把"9 天前"误计为过期（30 天保留期内应保留）——cutoff 语义是"早于 cutoff 才删"，注释与断言打架时信注释演算，不要信直觉
- 变异实证（两刀）：删 failures.push 一处 ⇒ 形状锁红（7→6 实测）；删 `retention_days == 0` 禁用档 ⇒ 禁用测试红；还原后三组全绿
- 受影响面回归：scheduler 49/49、config 55/55、monitor_log 3/3、common::log_file 5/5
- fmt / clippy 全 workspace 零警告

## 四、提交

- stepby-axum：`common/log_file.rs`（新）+ `config/settings.rs` + `handler/monitor_log_handler.rs` + `scheduler/mod.rs` + `config/config.toml.example`
- 根仓：台账 + CHANGELOG + 子仓指针
