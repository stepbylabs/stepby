# 质量批次 b412（2026-11-30）

> 档位：**变化面轮**（b411 之后）。上一轮修好"服务每 30 秒自杀"后，本轮第一次能在**真实进程上跑分钟级链路**——
> 这条新能力直接被用来验证调度链路与资源闸契约。
> 基线：`stepby-axum 3dbf4d2` / `stepby-vue bdd1c79` / 根仓 `4b25083`，三仓工作树 clean。

## 一、扫描方式

| 腿 | 做法 | 结论 |
|---|---|---|
| ① 静态 | 整副门禁电池（127 把，1042s） | **PASS 117 / FAIL 2 / UNRUN 8**。两条 FAIL 均为我编辑期写入的 CRLF（`eolsynth`/`eolcheck`），归一后复跑 **PASS 19 / FAIL 0**（eol/fmt/clippy/iflet/hyg/doc/md，`docdelta` 提交前 UNRUN 属设计内）。UNRUN 8 条全为设计内（浏览器 / 需在线服务 / 提交前判据） |
| ② 真机 | 真实二进制 + SQLite，长窗口（>3 分钟） | 业务往返 **48/48**、告警模块读写面 **8/8**、调度链路**双向**、资源闸 429 契约**实测**（详见 §三、§四） |
| ③ 静态普查 | 索引覆盖 / 语言包 / 周期任务漏拍 / 出站客户端 | 逐项判定为非缺陷（§五） |

## 二、b412-1：内置告警任务「空转」每分钟刷一行 INFO（默认部署 1440 行/天）

### 立案

b411 的真机日志里能直接看到（`/tmp/b411_after.log`）：

```
06:15:30 INFO scheduler: 内置任务 alertEvalTask: 无启用告警规则，本轮评估跳过
06:16:30 INFO scheduler: 内置任务 alertEvalTask: 无启用告警规则，本轮评估跳过
```

`alertEvalTask` 的 cron 是 `30 * * * * *`（每分钟）。**无告警规则是默认状态**，于是默认部署每天写
1440 行"什么都没发生"，与业务日志同级别混排（保留期 / 告警阈值 / 排障全被稀释）。

### 根因不是"日志写多了"，而是**同一文件里两个严格度**

`scheduler/mod.rs` 里另外两个同类内置任务早已是"有工作才 info"：

| 任务 | 空转时的级别 | 代码 |
|---|---|---|
| `tokenRevocationCleanup` | debug | `Ok(n) if n > 0 => info!(…)` / `Ok(_) => debug!(…)` |
| `webhookStaleConverge` | debug | 同上（有工作才 `warn!`） |
| **`alertEvalTask`** | **info（无条件）** | `Ok(summary) => tracing::info!("内置任务 alertEvalTask: {}", summary)` |

而且 `alert_eval_once` 把"跳过"编码进**字符串**，调度器只能无差别播报——想按"是否真干活"分级就得
`summary.contains("跳过")`，那是把文案当判据（改一句文案判据即失效）。

### 落法：结局类型化 + 级别按 `did_work()` 分派

`service/sys_alert_service.rs`：

```rust
pub enum AlertEvalOutcome { NoEnabledRules, GateBusy, Evaluated { rules: usize, fired: usize } }
impl AlertEvalOutcome {
    pub fn did_work(self) -> bool { matches!(self, Self::Evaluated { .. }) }
    pub fn message(self) -> String { /* 三种结局各自的人话摘要，走既有 i18n */ }
}
```

- `alert_eval_once` 返回 `AlertEvalOutcome`（闸满不再拼字符串，直接 `GateBusy`）；
- registry 手动执行路径 `.map(|o| o.message())`——**手动执行页展示的文案不变**；
- 调度器：`Ok(o) if o.did_work() => info!` / `Ok(o) => debug!`。

### 判据（可证伪，双向）

| 判据 | 断言 | 变异 |
|---|---|---|
| `alert_eval_outcome_distinguishes_idle_from_work` | 空转两种结局 `did_work()==false`、`Evaluated{rules:1,fired:0}==true`；闸满摘要与单一事实源 `alert_eval_busy_summary()` **逐字相等**；评估摘要带条数 | `did_work()` 改成恒 `true`（继续刷屏）或恒 `false`（真触发也静默）都会红 |
| `builtin_alert_task_logs_idle_rounds_at_debug_only`（形状锁） | 生产段必须出现 `outcome.did_work()` 与 `tracing::debug!("内置任务 alertEvalTask:`；**反向**禁止 `Ok(summary) => tracing::info!("内置任务 alertEvalTask` 回来 | 把分派改回无条件 info ⇒ 正向断言红（实证：`alertEvalTask 的日志级别必须按 AlertEvalOutcome::did_work() 分派`） |
| **真机双方向**（`_scratch/b412_alert_chain.py`） | A 段：无规则时跨 **2 个 :30 tick**，`内置任务 alertEvalTask` 新增 **0** 行（旧实现应为 2 行）；B 段：建一条必然命中的规则后跨 1 个 tick，日志出现 `评估告警规则 1 条，触发 1 条` 且带条数 | 只验 A ⇒ 可能把日志整个关掉；只验 B ⇒ 可能仍在刷屏。两段必须同时绿 |

真机结果：**9/9 通过**（A 段 0 行、B 段 `评估告警规则 1 条，触发 1 条`）。

> 探针踩坑（已修）：Windows 原生 Python 把 `/tmp/xxx` 解析成 `D:\tmp\xxx`，读空文件会让 A 段"零 INFO"
> **假通过**。现在日志路径走 `B412_LOG` 显式传入，且文件不存在时**直接 FATAL 退出**——
> "读不到日志"与"没有日志行"不得同形。

## 三、真机链路（b411 修好生命周期后才可执行）

| 链路 | 结果 |
|---|---|
| 业务往返（登录/字典/参数/岗位/部门/角色授权/用户增删改查+PAT/公告/导出/流程） | **48/48** |
| 告警模块读写面（列表/新增/详情/启停双向/导出 xlsx/删除/删除后 404） | **8/8** |
| **分钟级调度链路**（建规则 → 下个 :30 tick → 评估并触发） | 通过：`评估告警规则 1 条，触发 1 条`，同时 `告警规则 id=380（…）命中阈值 14.07，未配置通知渠道，仅记录触发不发送` |
| 资源闸 429 契约 | 见 §四 |

这是本轮最实质的收获之一：**b411 之前这类验证在物理上不可能**（服务 30 秒就死），此前"定时告警评估链路
断裂"一类缺陷只能靠读代码发现。

## 四、资源闸 429 契约：文档声明 vs 真实响应

AGENTS 写明闸满 ⇒ `429 + Retry-After: 30 + error.common.resource_busy（文案点名入口）`。实测：

| 入口 | 并发 | 结果 |
|---|---|---|
| `export:excel`（permits=8） | 24 | **全部 200**，`decisions_total{admitted}=42 / rejected=0`，`available_permits` 回到 8 |
| `operlog:chain-verify`（permits=4，单次 ~200ms） | 12 | **5×200 + 7×429**；`Retry-After: 30`；体为 `该操作正在进行中（operlog:chain-verify），请稍后重试（约 30 秒后）`；指标 `admitted=8 / rejected=7` |

结论：**契约完整**。导出族没打出 429 不是缺陷，是导出太快（许可在 xlsx 构建段持有，几十毫秒就释放），
并发从未真正超过 8；指标 `admitted` 证明闸确实被调用（"没拒绝"与"没生效"必须分开判）。

## 五、非缺陷登记（逐条回码/回测取证）

| 现象 | 判定 | 证据 |
|---|---|---|
| 索引缺口 | **非缺陷** | 9 张日志类大表（`sys_oper_log`/`sys_logininfor`/`sys_audit_change` 等）全部具备 `tenant_id + time` 复合索引与按需单列索引 |
| `en-US` 语言包夹中文 | **非缺陷** | 扫描 0 条（只判"键: 值"的值部分，注释不计） |
| WS 心跳 `interval` 未设 `MissedTickBehavior::Delay` | **非缺陷** | 心跳与超时检查都是幂等重算（重复触发只是再算一次 `last_pong` 间隔）；`gc`/`replay` 设 `Delay` 是因为它们有重活，语义不同，不得"统一" |
| 告警规则 `silent_minutes` 传了不生效 | **非缺陷** | DTO 是 `#[serde(rename_all = "camelCase")]`，前端也发 `silentMinutes`；是我探针用了 snake_case 被忽略（落到默认 30） |
| 出站 HTTP 无超时 | **非缺陷** | `common/outbound_client.rs` 是唯一构造点，`handler/outbound_metrics_guard.rs` 反查裸 `Client::builder()/Client::new()`；残余两处均在测试代码 |

## 六、验证与收尾

| 项 | 命令 | 结果 |
|---|---|---|
| 全量 libtest（改调度器 + 服务层） | `cargo test -j 4 --workspace --lib` | **2907 passed / 0 failed / 1 ignored**（323.91s；较 b411 的 2905 增加 2 条新判据） |
| 受影响门禁 | `--only eol/fmt/clippy/iflet/hyg/doc/md` | **PASS 19 / FAIL 0 / UNRUN 1**（`docdelta` 提交前 UNRUN） |
| 真机 | 见 §三/§四 | 48/48 + 8/8 + 9/9 + 契约通过 |
| 探针残留 | `sys_alert_rule` 中 `b412probe%` | **0 条**（规则被探针自行删除） |

- **挂账：无**。
- 本轮未新增门禁：分钟级链路判据依赖在线服务与至少 1 个整分窗口，塞进电池会把 1042s 抬成 1200s+ 且
  仍然被 UNRUN 门禁的同一原因跳过；改为在台账记录可复现命令（`_scratch/b412_alert_chain.py` 的双向判据），
  并在下次全量轮的部署验证里复用。
