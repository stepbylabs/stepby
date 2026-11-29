# 质量批次 b385（2026-11-29）—— b384 遗留：config schema 漏登记（双载体防线实战首胜）

## 一、扫描面与结论

| 面 | 结论 |
|---|---|
| HTTP 安全响应头 | 已收口：`security_headers.rs` 七头全套（nosniff/DENY/HSTS/CSP/Referrer/Permissions），全局最外层挂载 ✓ |
| 连接池配置 | 已收口：acquire_timeout/connect_timeout/max_connections 配置项 + `/monitor/db-pool` 单一事实源（G-12）✓ |
| 备份恢复链路测试 | 已收口：`sys_backup.rs` 14 处 restore 引用（含损坏 dump 回滚拒绝）✓ |
| 前端全局错误边界 | 已收口：三层（App.vue onErrorCaptured + app.config.errorHandler + ErrorBoundary 组件）✓ |
| 慢查询可观测 | 已收口：sqlx LogSettings 慢语句 WARN 独立于 sql_logging 开关 ✓ |
| sys_job 执行超时 | 已收口：TASK_TIMEOUT_SECS=60 + tokio::time::timeout 杀死 + 锁 TTL 联动续期（R8-CONC-007）✓ |
| 进程内缓存无界增长 | 已收口：breaker（键=出站目标，有界）/ rate_limit（Redis 桶 TTL=max(配置,补满×2) 防"过期当满桶"放宽限流）/ metrics 各族键均为枚举或路由模板 ✓ |
| **主 HTTP 指标接线** | **险些误判**：`record()` 疑似零调用——实为 `obs.metrics.record(...)` 跨行链式写法逃过单行 grep；`monitoring_middleware` 正是接线点且 b355 已有 unmatched 折叠防线 + 形状锁 ✓ |
| v-html 采集面 | 已收口：9 处逐一回码定性（sanitizeHtml 白名单 ×2、highlightText 先转义后包裹、i18n 本地资源 ×4、代码高亮本地源），a11yClickTarget.guard 钉住 ✓ |
| **config schema 对账** | **缺陷（本轮立案）**：`log.file_retention_days` 漏登记，双载体齐红 |

## 二、立案与修复

### b385-1：b384 加配置字段后 config_schema 生成物漏重生成

**缺陷链**：b384 给 `LogConfig` 加 `file_retention_days` 后，变化面测试清单缺了两个守护点——`KNOWN_CONFIG_PATHS`（生成物）落后结构体一条；`config.toml.example` 的生效键不在已知表。**双载体齐红**：
1. `cfgparitygate`（config_parity_scan --check-schema）：结构体有、文件没有
2. `config::config_paths` 两个测试（模板正控 + 运行时判据覆盖面）

**运行时后果**：新键会被启动期"未消费键"WARN 报成拼错的键（只 WARN 不拒绝——防线设计如此，但信号噪声）。

**修复**：`config_parity_scan.py --emit-schema` 重生成（150 条）+ fmt 归一。双载体复绿（11+1 测试 / cfgparitygate PASS）。

**防线价值确认**：这是"生成物+双独立载体"机制建成以来**首次实战抓到真实漂移**——两道载体（Python 门禁 + Rust 测试）各自独立生效，任何一道跑到位都能抓出。缺陷不在防线，在 b384 的变化面选择。

**流程教训（入 MEMORY）**：改 `settings.rs` 结构体字段（加/删/改配置键）⇒ 变化面必含 `cfgparitygate` + `config::config_paths` 测试。门禁电池 127 把内含此防线，`--only` 选择时易漏。

### 检索盲区教训（非缺陷，入 MEMORY）

主 HTTP 指标一度被误判"生产零接线"：`obs.metrics.record(...)` 跨行链式调用逃过单行 grep `\.record(` 模式（`bus.record` 噪声淹没 + 跨行断裂）。**跨行链式调用是 grep 单行模式的盲区**——搜方法调用时若宿主类型不确定，须按方法名+宿主变量名分开搜，或读 middleware 全文回码核实（铁律"先回码核实"同样适用于自己的检索产物）。

## 三、验证

- cfgparitygate PASS；config::config_paths 11/11 + settings::unknown_config_paths 1/1
- config 全族回归 55/55；fmt / clippy 零警告（含生成物 fmt 归一提交）
- 扫描面 10 项全部回码核实（含一次自我纠错的误判排除）

## 四、提交

- stepby-axum `64f9f94`（schema 重生成）+ `b46c39c`（fmt 归一）
- 根仓：台账 + 子仓指针
- stepby-vue 本轮零改动（保持 `5e725c2`）
