# 质量批次 b397（2026-11-29）

## 一、扫描结论（5 个新角度收敛，立案 1 项）

| 角度 | 结论 |
|---|---|
| 测试覆盖盲区审计（模块级密度） | ✅ repository 密度最低（3/1k）是**薄封装 + service 集成覆盖**的合理形态；手写 SQL 的 5 个 repository 中 op_recording（15 测试）/sys_webhook_event（5）已覆盖，sys_notice 族被 service 集成测试覆盖——无真实盲区 |
| 静态资源 ETag/304 | ✅ b289 已收口：带 hash 资源 `immutable` 1 年、非成功响应 no-store（防 404 被钉死）——ETag 在 immutable 长缓存下无增量价值 |
| 字典缓存失效链 | ✅ 单键失效 + 批量 DEL + 击穿防护 |
| SQLite busy_timeout | ✅ pool.rs:81 已配 5s |
| **调度日志保留期清理** | ❌ **立案 b397-1** |

## 二、b397-1：调度日志纳入保留期清理

**立案事实**：`sys_job_log` 只有管理端手动删除/清空（`delete_by_ids` / `clean_all`），无自动保留期清理——对比 oper/logininfor/frontendError 三类运维日志均有每日清理任务。调度器每次任务执行插一行，高频任务（每分钟）一年约 52 万行无限增长。

**设计**：
- 保留期清理轮（`run_cleanup_expired_logs`，每日 03:00 + 启动补跑 + 手动触发三径共用）新增第五类子清理；**repository 直调**——`SysJobService::new` 构造签名依赖 `Arc<JobScheduler>`，清理轮在调度器内部拉进来是循环依赖（取舍写入注释）。
- **复用 `[sys_log].retention_days` 同一保留语义**：调度日志与操作/登录日志同族（运维观测数据、价值半衰期一致），不另开独立键（两档取值相同的键是口径分裂的起点——frontendError 独立键的理由是价值半衰期不同，job 日志不具备该特殊性）。
- 无防篡改链 → 直接按期删除（与 logininfor 同形态）；失败进 failures 折叠（b187：子清理失败不得静默）。
- 多租户：后台清理无操作人上下文，走平台视角 None（与 logininfor/oper_log 保留期清理同口径）；repository 函数保留 tenant_scope 参数并钉住过滤分支。

**判据**：
- 真实 DB 行为测试 2 条（migrated_db + 真实迁移 schema）：严格 `lt` 边界语义（恰好等于 cutoff 的行保留）+ 租户过滤分支；
- 形状锁 `b397_cleanup_round_includes_job_log_branch`：清理分支存在 + 复用 retention_days + 失败折叠三断言；
- 变异：删清理分支 → 形状锁精确红（"保留期清理轮必须包含调度日志分支"），还原复绿。

## 三、同类横向检索（铁律三）

| 维度 | 检索键 | 判定 |
|---|---|---|
| 同判据（无限增长日志表） | 全部 insert 高频日志面 | oper/logininfor/frontendError/audit_change/msg_send_log 五类有保留清理 ✅；**sys_job_log 是唯一缺口**——已补 |
| 同入口（清理轮子清理） | run_cleanup_expired_logs 的分支序列 | 五类分支结构同构（Ok 日志 / Err 进 failures）✅ |
| 同渲染分支（管理端删除按钮） | job_log 的 delete_by_ids/clean_all | 保留（管理员即时清理通道与保留期清理互补，语义不同） |
| 共享工具调用方 | delete_older_than 新函数 | 单调用方（清理轮）✅ |

## 四、验证结果（变化面）

| 项 | 结果 |
|---|---|
| sys_job_log 测试族（行为 2 + 形状锁 1 + 既有 1） | **4/4** 全绿 |
| clippy --lib | 0 警告 |
| 变异 | 精确命中 + 还原复绿 |

## 五、遗留与边界（当轮闭环声明）

- 无挂账。`sys_job_log.duration_ms` 运行报表（find_window_for_stats）窗口 ≤30 天，远小于保留期——清理不影响报表。
- 测试基建入档：cargo test 过滤串是**连续子串**匹配——`sys_job_log::b397` 不连续（中间隔 delete_older_than_tests::）匹配 0 个测试 = 假绿陷阱，变异验证必须用真实测试全名的连续片段。
