# 质量批次 b321（2026-11-25，第 92 轮·变化面轮）

起点：根仓 `d709f55` / axum `99bd557` / vue `01bad09`（b320 终态）。三仓干净。
本轮主题：**广度深审**——转向 b320 未覆盖域（WS 连接生命周期 / 调度器 / tenant_host / 全局组件层），Explore×2 very-thorough 双路 + 六方向逐域核查。

## 1 深审发现与分诊（10 项落地 / 3 项记档）

### 1.1 后端（axum-wide 报 5，落地 4、记档 1）

| # | 级别 | 问题 | 处置 |
|---|---|---|---|
| B1 | **P1** | WS 下行写全部裸 `sender.send`——半开 TCP（WiFi→蜂窝切换）下发送缓冲填满后永久 pending；**心跳超时臂自己的 Close 写也卡在同一死 socket 上**，"90s 无响应断开"退化为 OS 级 TCP 重传（15~30 分钟），期间连接计数/注册表滞留、重连被逐次 429 | **修复**：`send_with_deadline`（10s 写超时）收口全部 8 个下行写点（welcome/广播/到期原因帧+Close/定向/ping-pong/心跳超时 Close/心跳 ping/循环后 Close），超时或对端关闭统一裁决终结走 RAII 清理；形状锁 `handle_ws_never_sends_without_a_deadline`（真文件禁裸 `sender.send(` + 封装接线断言 + 反向对照防恒真） |
| B2 | P2 | `ws_conn:{uid}` 计数 TTL 只在首次 INCR 设置——常驻大屏类长连接存活超 24h 后 key 过期计数归零，每用户 20 连接上限可被累积突破 | **修复**：SharedStore 新增 `expire` trait 方法（**连接计数专用**，文档钉死禁用面——限流/锁定是固定窗，续期=语义破坏）；redis 档 `EXPIRE`+cmd_timeout+返回值判 1（形状锁防"键不存在谎报续期成功"）；local 档 UPDATE expire_at（存活键续/缺失或过期行 no-op，契约测试四态）；心跳臂每 30s best-effort 续期，计数生命周期跟随连接存活窗口 |
| B3 | P2 | tenant_host 解析异常静默降级 `HostTenant(None)`——域名一致性闸门在共享态故障窗口整体失效且**零观测**；`trusted_proxies` 为空时闸门常关无提示 | **修复（观测先行）**：降级统一走 `note_degraded`——计数进 `/metrics`（`stepby_outbound_requests_total{component="tenant_host",outcome="degraded"}`）+ WARN 限频 60s/条；启动期 `tenant.management && trusted_proxies 为空` 打点名 WARN。**不收紧为 503 的理由**（记档）：auth 闸 fail-closed 的对象是凭据有效性硬边界，本闸是部署约束——共享态抖动把全部租户流量打成 503 的可用性代价大于闸门短窗失效的安全代价，翻案需显式决策 |
| B4 | P2 | sys_job misfire 深审报告称"重启错过即静默漏跑" | **核实后记档（报告部分失准）**：misfire_policy='1'/'2' 启动时已有补跑（`run_once`）；'3'（缺省）= Quartz 标准 do-nothing 语义，不是缺陷。`update_job` add→remove 窗口对 concurrent='1' 任务由 executing_jobs 原子 CAS 保护、'0'（允许并行）本就是设计语义——窗口无真实危害，代码不改 |
| B5 | P2 | **cron 字段恒按 UTC 解释**（实锤：`Job::new_async` 内部就是 `new_async_tz(schedule, Utc, ..)`，比 agent 报告的"进程本地时区"更严重）——注释承诺的"每日凌晨 3:00 清理"在中国部署实际北京时间 11:00 触发，错峰设计被时区漂移抵消；且注册/校验/展示三口径各自为政 | **修复**：新增 `[scheduler].timezone`（IANA 名，缺省 `utc`=历史行为零变更，非法值回落 UTC+告警，与 cluster_mode 同款三态）；`parse_timezone` 单一事实源；贯穿**全部四个口径**：内置任务注册（`add_builtin_job` 8 点 + mmdb）、sys_job 注册（`add_job`）、`validate_cron`（校验与注册同时区，防非法模式漏检）、`calc_next_valid_time` 展示、报表订阅 `is_due`（last_run/now 按配置时区墙钟解释，缺省 UTC 与历史逐字节等价）；`chrono-tz` 提为直接依赖（本就是 tokio-cron-scheduler 的直接依赖，零新增构建成本）；端到端语义锁：同一表达式 UTC vs Asia/Shanghai 的下次触发必须按各自墙钟解释；本仓 config.toml 显式配 `Asia/Shanghai` |

### 1.2 前端（vue-wide 报 5，落地 5）

| # | 级别 | 问题 | 处置 |
|---|---|---|---|
| F1 | **P1** | TaskProgress 完全依赖 WS 帧驱动：断线窗口帧不可重放（ws_queue 口径：帧是提示、权威在库），重连后"运行中"条目停在断线时刻、任务早已终态却永挂 Loading；页面刷新全量丢失 | **修复**：`reconcileWithServer` 对账——挂载时 + WS 每次 `open`（重连成功）拉 pending/running 快照（`listTask` 两态各 20 条）merge 进本地列表；合并逻辑收敛单一入口 `mergeTask`（WS 帧与快照共用） |
| F5 | P2 | 终态任务永久驻留浮层，只能逐条手动 ×，长会话被历史终态填满 | **修复**：进入终态（且此前非终态）安排 30s 自动收走（用户可提前手动关）；定时器按 taskId 管理（dismiss/截断/清空/卸载四路清理，无泄漏） |
| F2 | P2 | CommandPalette Esc 冒泡到 document——EP 的 useEscapeKeydown 同时触发，一次 Esc 连 palette 和它压着的对话框一起关（未保存输入丢失） | **修复**：Esc 分支 `e.stopPropagation()`（input 层拦截，document 级 EP 监听不再触发；palette 关闭时 input 未聚焦不触发，无副作用） |
| F3 | P2 | palette 遮罩固定 `z-[3000]`、SwUpdate/WsReconnect 通知条固定 `z-[2500]`——EP MessageBox（弹层池取号，通常 <2500）被压住，**会话过期弹窗既看不见也点不到** | **修复**：三者统一走 EP `useZIndex()` 池动态取号（palette 打开时取、通知条挂载时取），层叠顺序由打开顺序决定 |
| F4 | P2 | forceLogout/sessionExpired 处理器挂在 layout——**锁屏路由不渲染 layout**，强退帧在锁屏页失联；叠加 request.ts /lock 分支以 `getToken()` 判"token 过期 vs 密码错误"，强退后本地 token 残留 ⇒ 用户拿正确密码永远解不开锁 | **修复**：① 处理器迁 `utils/wsSessionEvents.ts` 全局注册一次（main.ts、pinia 之后），layout 不再挂监听；② /lock 401 分支简化为恒"会话失效"（unlockscreen 需 Operator，密码错误走 HTTP 400 业务码分支根本不进 401 桶），reject 载体改 `sessionExpiredError`（httpStatus=401，路由守卫按会话失效链路收场） |

### 1.3 六方向无问题结论（排除面）

auth JWT/PAT 边界（fail-closed 完备）、background.rs spawn_tracked（超时 drop future 无孤儿写）、WS 广播主体（有界队列+三态结局+租户谓词+全局广播形状锁）、上传/下载/备份（拒穿越/流式限长/原子落盘）、配置双源（两范式收敛）、登出清理链（clearLocalSession 单一清单）、keep-alive（b151 形状锁）、PWA（API 缓存默认关+守卫）、CommandPalette IME（b114）。

## 2 同类横向检索（四维度，逐点判定）

检索键：`sender.send(` / `expire` / `HostTenant(None)` 降级 / `find_next_occurrence` / `z-[3000]|z-[2500]` / `new_async`。

- **① 同一判据（裸 WS 下行写）**：全仓 `\.send(Message::` 生产码仅 ws_handler 一文件，8 处已全部收口+形状锁；无第二处 WS 读循环。判定：**收口完备**。
- **② 同一入口（cron 字段求值）**：`find_next_occurrence` 全仓生产码 3 处（validate_cron / calc_next_valid_time / is_due），已全部接 `parse_timezone` 同源时区；注册侧 3 点（add_builtin_job×8 内置 + mmdb + add_job）全部 `new_async_tz`。判定：**无漏网**。
- **③ 同一渲染分支（浮层 z-index）**：固定 z 值的全局悬浮件三处（palette 3000 + 两通知 2500）已全改 EP 池取号；grep 无其它 `z-[2500]|z-[3000]` 悬浮件。判定：**无副本**。
- **④ 共享工具的全部调用方**：`expire`（trait 新增，唯一调用方=ws 心跳续期，限流族调用方零波及—— incr_with_ttl 语义未动）；`parse_timezone`（4 调用点：build、register_builtin_scheduled_jobs、SysReportService::new、calc 经由传参）；`send_with_deadline`（handle_ws 单点）；`registerWsSessionEvents`（main.ts 单点，layout 监听已拆除无双注册）；`reconcileWithServer`/`mergeTask`（组件内单一实现）。

结论：无"同缺陷未修"点。

## 3 验证断面（变化面轮）

| 项 | 命令 | 结果 |
|---|---|---|
| 后端调度器（含时区注册） | `cargo test --lib scheduler` | **48 passed** |
| 共享态存储（含 expire 两档新测） | `cargo test --lib shared_store` | **41 passed** |
| WS（含写超时形状锁） | `cargo test --lib ws_handler` | **12 passed** |
| cron 兼容层（含时区语义锁） | `cargo test --lib cron_compat` | **8 passed** |
| middleware 全组 + tenant_host | `cargo test --lib middleware` / `--lib tenant_host` | **241** / **3 passed** |
| 配置 schema 对账 | `config_parity_scan.py --check-schema`（regenerate 后） | 148 路径一致 |
| 后端 fmt / clippy | `cargo fmt --all` / `cargo clippy --lib --all-targets` | 0 warning 0 error |
| 前端受影响三件套（relogin/deadlock/palette） | `vitest run` | **21 passed** |
| 前端 user/notice store 预热 | `vitest run` | **43 passed** |
| vue-tsc / eslint（全部变更文件） | `npx vue-tsc --noEmit` / `npx eslint` | RC=0 |
| 门禁子集 | cfgparity / sensit / rusthyg / mdtable / headingsynth / mdsurfface | 全 PASS |

## 4 悬挂与提交

- 提交终态：vue `2d886ab`（8 文件，含 wsSessionEvents 新增）· axum `6d23185`（15 文件，含 chrono-tz 依赖与配置双份）· 根仓本提交（台账/CHANGELOG/悬挂基线/gitlink）。
- 悬挂：vue `2d886ab` 提交时 lint-staged 留 WIP `312cc42`，
  WIP tree `ac8b2fe` 与提交后 HEAD^{tree} **完全相同**（diff 零输出，最强证据形态）⇒ 无独有内容缺失。
  以旧归档 tip `55b3ebc` 与本枚为父生成双父包装 `fcfac1b`（tree=HEAD^{tree}=`ac8b2fe`），
  `refs/archive/lint-staged-backups` 前移，dispositions 以完整 40 位 sha `312cc423cd5784bb6b57255cc36d3ea2154591fa` 登记证据，`--update-baseline` 刷新。
  复审合计 23 枚全在基线、归档引用覆盖 205 枚、零新增。
- 提交顺序：vue → axum → root（台账/CHANGELOG/悬挂基线/gitlink）。
