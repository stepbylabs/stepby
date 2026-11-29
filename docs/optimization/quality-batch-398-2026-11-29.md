# 质量批次 b398（2026-11-29）

## 一、扫描结论（含对 b397 检索结论的证伪，立案 1 项）

| 角度 | 结论 |
|---|---|
| **b397「同判据」维度复核** | ❌ b397 台账判「sys_job_log 是唯一缺口」**被证伪**：`sys_web_hook_log` 同为 insert 高频运维日志（每次出站投递一行 + 失败重试再一行）且无调度保留期清理——立案 b398-1 |
| sys_flow_log | ✅ 非缺陷：模块头明确声明「审批凭证，永不纳入日志保留期清理」——业务凭证非运维日志（同 audit_change 防篡改域的排除逻辑） |
| sys_backup_log | ✅ 已有数量保留（`find_excess_success_ids(keep)`）+ `find_stale_running` 收敛 |
| sys_rate_limit / sys_alert_rule / sys_webhook_event / sys_report_* / gen_table | ✅ 管理员配置表（CRUD 低频），非增长面 |
| sys_notice_read / sys_oauth_consent / sys_user_pref | ✅ 有界表（随 notice/用户×客户端生命周期），非保留期清理域 |
| op_recording / recording_command | ✅ 用户内容（随录制管理），与文档同域 |

## 二、b398-1：WebHook 推送记录纳入保留期清理 + 保留口径单一事实源

**立案事实**：`sys_web_hook_log` 只有管理端手动"清空"（`clean_retention_and_all`），每日清理轮无此表——每次出站投递插一行（`log_repo.insert`，web_hook_service.rs），失败重试再一行，活跃租户长期运行无限增长。且保留天数存在**双源**：服务内遮蔽常量 `LOG_RETENTION_DAYS = 30`（sys_web_hook_service.rs:164）与 `common::constants::LOG_RETENTION_DAYS = 90` 同名异值——清理轮若照 b397 惯性复用后者会静默改变手动入口语义。

**设计**（两案比较）：
- 方案 A（采纳）：新配置键 `[sys_log].web_hook_log_retention_days`（默认 30 = 遮蔽常量语义等价），成为**唯一事实源**：每日清理轮与管理端"清空"保留段同读此键；删除服务内遮蔽常量（形状锁钉住不复活）。依据：msg_send_log 先例（同族投递日志有独立键）；投递结果价值半衰期短于操作日志，90 天会改变现状。
- 方案 B（否决）：复用 `[sys_log].retention_days`（b397 同款）。否决理由：默认从 30 变 90 = 改变现有手动入口行为；与 msg_send_log（同类面独立键）口径不一致；两源合一后遮蔽常量问题依旧无解（clean_logs 仍要一个值来源）。

**落地**：
1. `constants.rs` 新增 `WEB_HOOK_LOG_RETENTION_DAYS = 30`；`settings.rs` 加字段（serde default → constants 单源）+ Default/Debug 补齐；`config_schema.rs` 经 parity 扫描再生（154 条）；`config.toml.example` 补文档行；`deploy/README.md` 能力矩阵补行。
2. repository 新增 `delete_older_than(cutoff, tenant_scope)`——**薄封装**复用既有自由函数 `delete_older_than_conn`（与 `clean_retention_and_all` 保留段同一谓词，零复制）。
3. 清理轮第六类子清理（排 msg_send_log 后，投递日志同族相邻）：直调 repository、平台视角 None、失败进 failures 折叠；`retention_mode=keep` 整轮早退对其同样生效。
4. `clean_logs(operator_tid, retention_days)` 签名改造：handler 传 `state.config.sys_log.web_hook_log_retention_days`；集成测试调用点同步。

**判据**：
- 真实 DB 行为测试 2 条（migrated_db + 原始 SQL 种行——`before_save` 会把 create_time 覆盖成现在，ActiveModel 种不出过期行，集成测试同款坑）：严格 `lt` 边界 + 租户过滤；
- 形状锁 `b398_cleanup_round_includes_web_hook_log_branch` 四断言：清理分支存在 + 读配置键 + 失败折叠 + **遮蔽常量不复活**；
- 配置测试：空配置反序列化默认值成立（serde default 接线，防存量配置起不来）+ 显式覆盖生效；
- 变异：删清理分支 → 形状锁精确红，还原复绿。

## 三、同类横向检索（铁律三）

| 维度 | 检索键 | 判定 |
|---|---|---|
| 同判据（insert 高频日志面全量盘库） | 逐文件盘点 `src/repository/` 全部 44 张表 | 运维日志 7 面：oper/logininfor/job_log/frontend_error/audit_change/msg_send_log 有清理 ✅，**web_hook_log 缺口已补**；其余 37 面逐一判定为凭证/配置/有界表（见 §一）✅ |
| 同入口（清理轮子清理 + 手动清空） | `run_cleanup_expired_logs` 分支序列；`clean_logs` 全部调用点 | 第七类分支与既有同构（Ok 日志 / Err 进 failures）✅；`clean_logs` 恰 2 调用点（handler + 集成测试）已同步签名 ✅ |
| 同渲染分支（管理端清空按钮） | 前端 webhook 日志页 | 端点路径/请求/响应形状不变（`{expired, cleaned}`），**零前端改动** ✅ |
| 共享工具调用方 | `delete_older_than_conn` 全部调用方；`LOG_RETENTION_DAYS` 全部引用点 | conn 自由函数 2 调用方（`clean_retention_and_all` 保留段 + 新 `delete_older_than`）谓词单源 ✅；遮蔽常量定义+引用全部清除，constants 90 天同名常量属 retention_days 域不受影响 ✅ |

**对 b397 的修正**：其「同判据」维度的枚举不完整（只枚举了六面运维日志，漏盘 webhook 投递日志）。教训入档：**枚举驱动检索必须机械盘库（逐 repository 文件过一遍），不得凭记忆列清单**——"唯一缺口"这类全称结论的证明责任在枚举完整性上。

## 四、验证结果（变化面）

| 项 | 结果 |
|---|---|
| `delete_older_than_tests`（webhook 行为 2 + 形状锁 1）+ b397 族回归 + serde 缺省测试 + 集成测试 clean | **9/9** 全绿 |
| 重资源接线反查 + config_paths 门 + retention_cleanup 集成族 | **21/21** 全绿 |
| clippy --lib --all-features | 0 警告 |
| 变异 b398：语法完整删推送记录分支 | 形状锁断言精确红（"保留期清理轮必须包含推送记录分支"），还原复绿 |
| 变异 b397 复验：语法完整删调度日志分支 | 同上精确红（"…必须包含调度日志分支"），还原复绿——**修正 b397 原变异证据**（见下） |

**变异协议勘误（重要）**：首轮变异脚本用 `find("    }")` 找块尾，撞上 8 空格 Err 臂闭合行的**子串**导致切割错位——变异后是编译错误而非断言红，且 grep 模式未含编译错误特征 ⇒ RED-RUN 段空输出、险些把"无输出"当"命中"。b397 台账原记的"变异精确红"经复验实为同类编译错误红（证据不成立），本轮以语法完整移除（切至下一子清理注释锚点）重跑补齐。教训入档：**变异必须观察到目标断言的具体失败消息文本**；"测试没跑/没输出"与"断言红"是三种不同结局（还有第三种：过滤串不连续匹配 0 个测试的假绿，b397 已入档）。

## 五、遗留与边界（当轮闭环声明）

- 无挂账。重试链路（`retry_logs`）产生的行同样落入保留期语义（按 create_time），无需单独处理。
- archive 档不适用本表：无防篡改链（与 logininfor/job_log 同形态直删），`keep` 档经整轮早退覆盖全部子清理。
- 测试基建再入档：`cargo test` 只接受**一个**位置过滤参数——多过滤串必须放 `--` 之后交 libtest（`cargo test --lib -- a b c`），否则 `unexpected argument` 直接拒绝。
