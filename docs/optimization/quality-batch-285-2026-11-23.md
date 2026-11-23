# 质量优化台账 b285（2026-11-23）

## 1 起点与基线

- 起点：`cfa8b1d` 之前已完成 b284，本轮起点根仓 `e3f3e99` / axum `9d7c03e` / vue `758c4d6`（三仓干净，gitlink 一致）。
- 本轮性质：**第 58 个质量轮（变化面轮，全量断面仍 b284 第 57 轮）+ 挂账项分析 + 三路深审（前端交互 / 后端事务缓存 / 门禁测试日志）+ 主审回码复核**。
- 悬挂：22 枚全在基线，无新增。
- 会话续接说明：本段开始时工作树无遗留，前一轮 b284 已完整收口（W1-W5 + W6 + B0 + W6-b/c + M1 + S1 + F1）。

## 2 复核方法（深审项一律回码坐实）

- 三路深审报告：后端 1 项（host 缓存）、门禁 4 项（其中 SLO 分母与 job status 两项主审坐实立项）、前端 0 项。
- 主审对每项**亲自回码 + 合成夹具 + 变异实证**后才立项；不采信测试 mock 与 agent 摘要。
- 本轮 P1（SLO 分母）由主审**真实启动 `/metrics` 冒烟**独立发现（与门禁路报告一致），并用真实抓取输出坐实。
- 深审幻觉噪声仍在：后端路报告的行号/函数名（`config_version@sys_tenant_service:90-120`、`delete_with_children`）与真码不符，主审按符号名重新定位到 `remove()@1864` 后才判定。

## 3 逐项落地与四维度横查

### M1（P1）SLO 分母被无标签同名样本二次计入，可用性告警永不触发

**缺陷**：`src/observability/metrics.rs:933-936` 在带标签族 `stepby_http_requests_total{method,status,path}` 之后追加一条**同名无标签**聚合样本 `stepby_http_requests_total {} N`。抓取后带 `job="stepby"` 与明细序列同名，`deploy/prometheus/rules.yml:142` 的分母 `sum(rate(stepby_http_requests_total{job="stepby"}[1h]))` 把两者相加 ⇒ 分母 2N；分子 `:145` 因 `status=~"5.."` 只取带标签序列 ⇒ 错误率减半，`StepbyAvailabilitySloFastBurn/SlowBurn` 永不触发（真实错误率 1.44× 被观测成 0.72×）。

**主审实证**：真实启动后端抓取 `/metrics`，实测同时出现 `stepby_http_requests_total{method="GET",status="200",path="/health"} 1` 与 `stepby_http_requests_total {} 12`——同名二次计入坐实。

**更优方案**（不砍能力）：项目定位"大而全"，不删除全局总数能力，而是**改名**为独立族 `stepby_http_requests_all_total`（带 `# HELP`/`# TYPE`）。同名族结构上不再可能被无标签样本污染，全局总数查询能力完整保留。

**修法**：`metrics.rs` 改无标签样本指标名 + 补 HELP/TYPE；`deploy/README.md` 指标段说明；新增单测 `test_no_unlabeled_sample_in_labeled_http_counter_family`（逐行断言同名族每行都带 `{`，并要求独立总量族存在 + 类型声明）。

**四维度横查**：①同一判据——全 `metrics.rs` 仅此一处无标签同名样本，grep `total {}` 无第二处；②同一入口——`total_requests()` 唯一消费者就是这条样本 + 一个单测断言，改名无其它调用方；③无 UI；④共享工具——未改公共函数签名，只改渲染输出，`metrics_doc_coverage` 按 `# HELP` 采集面自动纳入新族，门禁 16/16 PASS。

**验证**：单测绿；真实冒烟复验——带标签族每行带 method/status/path、无同名无标签样本、`stepby_http_requests_all_total 4` 独立存在。

### B2（P2）定时任务结局指标被白名单静默丢弃，形状锁还是假绿

**缺陷**：`src/scheduler/mod.rs:1873/1894` 的 `cleanup_expired_logs` 启动补跑结局传 `"success"`/`"failed"`，而 `metrics.rs:712` 的 `record_job_execution` 白名单只收 `"0"`/`"1"`（与 `sys_job_log.status` 同口径）⇒ 两条结局被静默丢弃。原形状锁只查源码含 `"failed"` 字面量，传错口径时字面量仍在 ⇒ 守卫恒绿。真实后果：b187 修的"DB 故障时过期日志无限堆积而 `/metrics` 绿灯"在观测侧复辟。

**修法**：两处调用改传 `"0"`/`"1"`（与 `execute_with_logging` 主路径口径一致）；形状锁升级为逐字钉 `"0"`/`"1"` 且**禁止**这两个调用点出现 `"success"`/`"failed"`；同步订正注释里过期的 `"failed"` 描述。

**四维度横查**：①同一判据——`record_job_execution` 白名单全仓唯一，所有调用点逐一核对：主路径 `execute_with_logging` 传 `status`（来自 sys_job_log，"0"/"1"）正确，`metrics.rs` 单测用 `"0"`/`"1"`/`"2"`（负控）正确，仅 cleanup 两处错口径已修；②同一入口——cleanup 结局 Ok/Err 两分支全覆盖；③无 UI；④共享工具——白名单未改，调用方口径单一化后无级联。

**变异实证**：把两处改回 `"success"`/`"failed"`，形状锁立刻红（点名"Ok 结局必须传 status=\"0\""）；还原后绿。

### B3（P2）租户级联删除未失效域名 host 缓存，已删租户域名 TTL 内仍指向旧 tid

**缺陷**：`SysTenantService::remove()`（`src/service/sys_tenant_service.rs:1864`）事务④级联软删该租户全部域名行，事务外只 `invalidate_code_cache`（tenant:code），**未失效 `tenant:host:{domain}` 缓存**（`sys_tenant_domain_service.rs` 的 cache-aside，TTL 300s）。受害者：用自定义域名访问的租户被删除后，5 分钟内带该 Host 头的请求仍被解析到已删租户上下文（软删行被 `find_active_by_domain` 过滤，但缓存命中直接返回旧 tid、绕过回源）。

**更优方案**（单源键构造）：把 `domain_host_key` 从 private 提升为 `pub(crate)` 作为唯一键构造点（禁止复制 `"tenant:host:"` 前缀）；remove() 事务前用与事务④同谓词（`TenantId` + `DelFlag='0'`）采集域名，事务提交后用 `store.del` 批量失效——与既有 `invalidate_code_cache` 同位置、对称，不需注入 domain_service。采集失败不阻断删除（最坏 TTL 自然过期）。

**修法**：`domain_host_key` 提升可见性 + 注释；remove() 加采集 + 批量失效；新增形状锁 `tenant_remove_invalidates_cascaded_domain_host_cache`（钉三要素：采集未删域名 / `domain_host_key` 单源 / `store.del`，附合成双向）。

**四维度横查**：①同一判据——`tenant:host:` 前缀所有引用逐一核对：注释/形状锁字面量/备份恢复 patterns 均非键构造，真实构造只有 `domain_host_key`（resolve、invalidate、remove 三处均调用它）；②同一入口——域名单条软删在 `sys_tenant_domain_service.rs:596/720/750` 已各调 `invalidate_domain_cache`，本就覆盖；remove 的对称入口 restore() 经分析**无需连带**（resolve miss 不写负缓存，恢复后首次 resolve 回源自然拿到新值）；③无 UI；④共享工具——`domain_host_key` 只提升可见性不改语义，全部调用方无级联。

**变异实证**：摘掉 remove() 的 `store.del` 调用，形状锁立刻红；还原后绿。

## 4 挂账项分析结论（用户要求"先分析更优方案再执行剩余任务"）

- **like_escape（b240 登记 12+ 处）**：已闭环。`common::like_escape` 全站单源（PG/MySQL `\%` 正确、SQLite 已知限制有注释），77 处 `.like()` 绝大部分已包裹；剩余 2 处均有据——`data_rule_service.rs:471` 是管理员编写规则、`%` 为有意通配符且在 `sys_webhook_event.rs` 的 `FUZZY_ALLOWLIST` 逐条登记豁免，`webhook_event:322` 是形状锁夹具字面量。**无需重做专项轮**。
- **分片上传取消（前端 #1）**：`abortChunk(sessionId)` 已在 `upload.ts:154` 落地，用于"彻底失败"best-effort 清理；用户主动取消能力（AbortController 贯穿上传+合并）仍是产品能力缺口，跨 UI+协议+清理，本轮不硬塞。
- **缓存页全量渲染+静默截断（前端 #2）**：后端已有 export 截断契约（`X-Export-Truncated`），但缓存页 5000 条键前端静默截断无提示——跨端契约（需后端返 `truncated`），本轮不立项。
- **归档下载孤儿文件（后端 #6）**：已有 b97 留痕 + `chunk_cleanup` 每 30 分钟巡检 + 轮转机制，部分闭环。
- **表单长度同类（F1 横查）**：`scimGroup` 表单字段全 disabled 只读（仅查询框，有 like_escape 100 字符兜底），无"超长必 400"受害者；`task`/`job` 需逐个核对后端 garde 上限后再定，本轮证据不足不立项。

## 5 验证汇总

- 后端：`cargo check --all-targets` 0 error/0 warning；`cargo fmt --all -- --check` 干净；`cargo clippy --workspace --all-targets -- -D warnings` 0 warning。
- **全量 lib 测试 2547 passed / 0 failed / 1 ignored**（EXIT 0，237s）——本轮改了 `observability::metrics`（共享观测模块），按 AGENTS 触发全量级联，实测零回归；比 b284 的 2545 多 2 条新增单测。
- 三项新增/升级单测：SLO 分母守卫、cleanup 结局形状锁、remove host 缓存形状锁——格式化后逐一复验全绿。
- 门禁子集 16/16 PASS（metricsdoc / docdelta / docnum / heading / mdtable / eolcheck / pcdisc / rusthyg / placeholder / cfgstruct 及各自 synth）。
- 真实业务链路冒烟两轮：重启后 `/health` 200、登录 200、getInfo/部门树/字典/用户/角色/配置/在线列表全 200；第二轮专验 metrics 新形态（无同名无标签样本 + 独立总量族）；启动日志无 ERROR/panic，测完停进程无残留。

## 6 教训

1. **监控指标的同名无标签聚合样本是"看起来更方便"的陷阱**：`sum(rate(同名[1h]))` 会把明细与聚合一起加，分母静默翻倍——指标渲染时"多给一个总数"不是增强而是污染，要保留能力必须**异名**。
2. **形状锁必须检验"被接受"而非"字面量存在"**：cleanup 传 `"failed"` 时旧锁因字面量在而恒绿，但白名单只收 `"1"`——锁要钉到判据的消费侧口径（白名单值），不是生产侧字符串。
3. **cache-aside 的写路径必须覆盖所有使源数据失效的编排**：软删域名行≠缓存失效，TTL 内旧映射仍生效；级联写之后要逐键失效，且与既有失效（code 缓存）对称、键构造单源。
4. **深审报告的符号名/行号必须先 grep 验证**：本轮后端路给的函数名与真码不符，直接照抄会误判；按符号名重新定位后才坐实真实缺陷。
5. **挂账不等于"必须本轮做"**：先分析现状是否已闭环（like_escape 三项已闭环）、是否跨端大改（分片取消/缓存截断需产品裁决）、是否真有受害者（scimGroup 只读表单无受害）——"分析更优方案"的结论可以是不做，并写清理由。

## 7 终态

- 提交顺序：axum（M1+B2+B3）`880b60a` → 根仓（README + 台账 + CHANGELOG + gitlink）→ 回填。
- 终态哈希：axum **`880b60a`** / vue **`758c4d6`**（无改动）/ 根仓主提交 **`c48019e`**（本条回填提交为其后一条，不再追记）。
- 悬挂审计：提交后复验 22 枚全在基线、无新增（本轮 vue 无提交，未产生 husky WIP）；三仓干净、gitlink 逐字符一致。
