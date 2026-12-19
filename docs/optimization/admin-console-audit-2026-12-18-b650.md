# Stepby 后台管理全链路核查优化方案（2026-12-20 b650）

> 本专题为 b649 §7 优先级排序中的 **P3 首项：OTLP protobuf / 官方 SDK 互操作、Exemplars、采样策略**。
> 主题：在 b646 OTLP/HTTP JSON 单一出口基础上，零新增依赖补齐 OTLP/HTTP protobuf 编码与官方
> `opentelemetry-proto` 互操作验证、真实 Exemplar 关联、与官方 OpenTelemetry SDK 判定一致的
> 确定性采样策略，并修复预存的直方图累计桶语义缺陷与 2xx `partial_success` 误记成功问题；
> 真实实现，无占位/TODO/假功能/mock。

## 1. 现状复核、方案比较与本轮结论

### 1.1 现状复核

- b646 仅实现 OTLP/HTTP JSON 载荷（`application/json`），虽然覆盖 Collector/APM 主流 HTTP 接入，但：
  官方 OTel SDK / Collector 更常用 protobuf 编码，JSON 浮点/整数精度、Exemplar 与直方图桶在
  protojson 下存在兼容性差异；运维无法通过标准 `OTEL_EXPORTER_OTLP_PROTOCOL` 切换编码。
- b646 trace 导出为全量入队，没有采样比例、错误强制保留或父链路采样语义，高流量下队列与后端成本不可控；
  也没有标准 `OTEL_TRACES_SAMPLER` / `OTEL_TRACES_SAMPLER_ARG` 环境变量支持。
- b646 metrics 只导出 counter/gauge/histogram 数值，没有 Exemplar（反之 APM 无法从指标跳转到 trace）；
  同时发现预存真实语义缺陷：Prometheus `_bucket{le=...}` 是累计计数，b646 直接写入
  OTLP HistogramDataPoint.bucketCounts（OTLP 规范要求单桶增量），Collector/Jaeger 再按增量累加会得到
  膨胀的错误桶计数（单测还曾把 `["1","3","4"]` 累计值当成期望）。
- b646 `post_signal` 只判断 HTTP 2xx，不读取响应体；Collector 返回 HTTP 200 但
  `partial_success.rejectedSpans/rejectedDataPoints/rejectedLogRecords > 0` 时仍被记为 `outcome="ok"`，
  造成“导出成功”假象与告警漏报。
- 结论：缺口集中在**协议编码与官方线格式互操作、采样策略、Exemplar、OTLP 响应语义与直方图桶语义**，
  不需要替换现有 TraceBus/MetricsRegistry/ErrorLogBus 三总线，也不应引入第二套 OTel SDK 管道。

### 1.2 方案比较

- A **引入官方 `opentelemetry`/`opentelemetry-sdk`/`opentelemetry-otlp` + `tonic` gRPC 全量替换**：
  与现有 TraceBus、Prometheus 快照、ErrorLogBus 形成两套口径与两套生命周期，回归面大；
  新增 tonic/h2/prost/tower 等重依赖，构建产物与离线环境成本高；本机没有真实 gRPC Collector
  可用于端到端验证，容易滑向“接了一半”或 mock 服务；否决为默认主路径。
- B **零新增依赖手写 OTLP protobuf 编码器（复用同一套 OTLP/JSON 语义载荷）+ 官方
  `opentelemetry-proto 0.33.1`/`prost 0.14.4` 独立解码器验证线格式 + 标准环境变量协议/采样 +
  Collector OTLP/HTTP 单一出口**：同一字段/脱敏/时间戳/Exemplar 组装同时产出 JSON 或 protobuf，
  不产生两套口径；用独立官方 proto crate 解码真实请求体证明字段编号/类型/打包数组/Exemplar/
  `partial_success` 与官方线格式一致；`grpc` 未实现时启动 WARN 禁用外部导出而不是伪造或静默降级；
  **采纳**。
- C **只文档说明用 Collector 做协议转换，不做应用内改进**：无法解决采样成本、Exemplar 跳转、
  直方图桶错误与 `partial_success` 误记，否决。
- D **用假 gRPC/mock Collector 宣称支持 gRPC，或把 `grpc` 静默降级成 JSON**：违反真实实现要求且
  会掩盖配置错误，否决；文档明确 OTLP/HTTP 单一出口与 Collector 的 gRPC 转换边界。

### 1.3 横向同类问题与边界

- **同一套 OTLP 语义载荷**：`build_traces_payload`/`build_metrics_payload`/`build_logs_payload` 只维护一份
  OTLP 语义结构，JSON 直接序列化，protobuf 走 `otlp_proto::encode_request(signal, &Value)` 映射；
  新增协议不会出现两套字段/脱敏/时间戳逻辑漂移。
- **同一采样入口**：采样判定只发生在 `notify_trace`（`TraceBus::record` 的唯一 OTLP 入口），
  JSON 与 protobuf 协议共用；父链路沿用父采样、根链路确定性比例采样、5xx 强制保留、被比例丢弃计入
  `sampled_out` 且不触发错误告警；Exemplar 采集复用同一采样判定，避免给已丢弃 trace 附 Exemplar。
- **同一响应语义处理**：`post_signal` 对 traces/metrics/logs 三个信号统一读取并解析 2xx 响应体的
  JSON/protobuf `partial_success`（兼容 camelCase 与 snake_case 别名），统一走失败计数/近期事件/限频
  WARN；2xx 响应体 64 KiB 上限防止异常对端耗尽内存。
- **同一桶换算**：`build_metrics_payload` 统一解析所有 Prometheus histogram 族（HTTP、凭据校验、AK
  请求、前端性能、任务耗时、出站耗时 6 族），逐桶做差输出非累计 `bucketCounts`，`sum(bucketCounts) == count`。
- **同一配置口径**：`OtlpConfig` 新增 `protocol`/`trace_sample_ratio`/`trace_sample_errors` 三个字段，由
  `config.toml`、`.env.example`、`config_schema.rs`、部署文档统一对账；默认 `http-json`/`1.0`/`true`
  保证既有配置零行为变化。
- 边界：`grpc` 协议未实现（应用只提供 OTLP/HTTP JSON 与 protobuf，二者为 OTLP 官方 HTTP 传输；
  需要 gRPC 接入时由 OpenTelemetry Collector 承担协议转换）；不新增 OTel SDK 依赖，不替换进程内
  TraceBus/MetricsRegistry/ErrorLogBus/Prometheus `/metrics` 文本；真实外部商用 APM 服务不在本机验证
  范围（由本地真实 HTTP Collector + 官方 `opentelemetry-proto` 独立解码器覆盖线格式与协议行为）。

## 2. 本轮改动面与基线

| 项 | 值 |
| --- | --- |
| 起点基线 | 三仓 clean：根 `1a1feed`、axum `2a822dc`、vue `82337e8`（b649） |
| 盘点复核 | 实体 72 / views 151 不变；无新表/迁移/权限键/菜单/前端路由/OpenAPI 路由；OpenAPI 文档出口 366 / 声明 462 / 运行面 409（欠账 93 不扩大）；配置面结构体 38 / 代码键 195 / 模板键 168 / 模板段 38（schema 已知路径 195 / 开放前缀 1） |
| 后端改动 | `src/observability/otlp_proto.rs`（新）、`src/observability/otlp.rs`、`src/observability/metrics.rs`、`src/observability/trace.rs`、`src/observability/mod.rs`、`src/config/settings.rs`、`src/config/config_schema.rs`、`config/config.toml.example`、`.env.example`、`tests/otlp_export_integration.rs`、`tests/otlp_protobuf_exemplar_integration.rs`（新） |
| 部署/脚本改动 | 无产品部署脚本改动；`deploy/README.md` 指标说明同步；探针/独立解码器位于忽略目录 `_logs/`（不提交） |
| 文档改动 | `docs/optimization/admin-console-audit-2026-12-18-b650.md`、主台账 §59、`CHANGELOG.md`、`stepby-axum/docs/testing-guide.md`、`stepby-axum/docs/deployment.md` 4.1.1、`deploy/README.md` |
| 明确不做 | 应用内 gRPC 客户端/tonic；官方 OTel SDK 替换现有总线；多后端直连（Loki/ES/ClickHouse/Mimir）；伪 gRPC/mock；占位/TODO/假功能 |

## 3. 实体表 → 后端 → 前端逐项核查记录

- 本轮无新增/修改表结构与迁移；可观测性数据面均为进程内环形缓冲/内存快照（TraceBus、MetricsRegistry、
  ErrorLogBus），OTLP 导出配置来自 `[monitor.otlp]`/`OTEL_*` 环境变量，不落库。
- 逐表向前：`sys_oper_log`/`sys_logininfor` 等业务审计表不参与 OTLP 导出；`ErrorLogBus` 仅收集运行时
  ERROR 事件，经 `sanitize_telemetry_text` 脱敏后由独立 worker 发往 Collector（不写业务表）；
  `TraceBus` 记录请求时间线并由运行监控页面读取；`MetricsRegistry` 渲染 `/metrics` 与 OTLP metrics 快照。
- 逐界面向后：运行监控页读取 `/monitor/trace`、`/monitor/metrics`（既有接口/页面）展示进程内数据，
  本轮新增字段不改变接口结构；OTLP 导出仅由启动配置/环境变量控制，不经浏览器写入，避免在管理面暴露
  Collector 鉴权头；前端无新增页面、菜单或 API。
- 其他持久化/中间件：Exemplar 存储为 `MetricsRegistry` 内有界 `HashMap`（容量 1024，最旧淘汰），
  仅驻留内存；采样决策不写数据库；OTLP 入队/响应处理均在内存与出站 HTTP 完成，失败不改写业务状态。

## 4. 前端界面 → API → 后端 → 实体表反向核查记录

- 前端本轮无改动；`stepby-vue` 保持 clean。既有监控/配置相关页面读取的 API 响应结构未变。
- 反向核查：`/monitor/metrics` → `observability::metrics::MetricsRegistry::render_prometheus` 文本格式
  保持不变（未新增 `stepby_*` 族名，仅 `stepby_otlp_exports_total` 的 `outcome` 取值集扩展 `sampled_out`）；
  `/monitor/trace` → TraceBus 记录结构未变；`/system/config` 等系统配置接口对新增 `[monitor.otlp]` 字段按既有
  配置 schema 透传且不返回 `OTEL_EXPORTER_OTLP_*` 环境变量中的鉴权头。
- 契约一致性：`config_schema.rs` 由 `scripts/config_parity_scan.py --emit-schema` 重新生成并与
  `config.toml.example` 对账（195 路径/1 开放前缀）；前端无对应枚举/校验分支需要同步；OTLP 协议与采样
  仅影响后端出站与内存指标，无前端到实体表的新链路。

## 5. 中间层专项核查（协议编码、采样、Exemplar、响应与桶语义）

- **protobuf 编码器**：`otlp_proto.rs` 手写 protobuf wire 编码（varint/fixed32/fixed64/length-delimited/
  packed repeated），按官方 `opentelemetry-proto` 字段编号编码 ExportTrace/Metrics/LogsServiceRequest 与
  Resource/Scope/Span/LogRecord/Metric/NumberDataPoint/HistogramDataPoint/Exemplar/AnyValue/Status/partial_success；
  `encode_request` 对未知 signal、类型不符、非法十六进制 ID 明确返回错误而非静默缺字段；`decode_partial_success_protobuf`
  独立解析 2xx 响应 field1；4 个单元测试覆盖 trace/log/metrics（packed histogram + exemplar）与非法输入/partial_success。
- **协议选择与互操作**：`OtlpWireFormat::{Json,Protobuf}` 映射 `content_type()` 与 `as_str()`；`post_signal`
  按协议编码并强制设置 `Content-Type`（`application/json` 或 `application/x-protobuf`），沿用 b646 的
  endpoint 校验、不跟随重定向与鉴权头注入；`protocol` 解析接受 `http-json`/`json` 与
  `http-protobuf`/`protobuf`，`grpc` 返回明确 Err 并在启动时 WARN 禁用外部导出。
- **采样策略**：`TraceSamplingConfig` 在 `init_from_settings` 成功后写入 `TRACE_SAMPLING`；`notify_trace`
  入队前调用 `trace_sampling_decision`：带父链路的记录沿用父采样；根链路取 trace_id 末 8 字节（最后 16
  个十六进制字符）大端 u64 右移 1 位，与 `ratio * 2^63` 做严格小于比较（与官方 SDK
  `sample_based_on_probability` 一致）；`sample_errors=true` 时 5xx 返回 `SampledErrorOverride`；
  被比例丢弃返回 `DroppedByRatio` 并计入 `stepby_otlp_exports_total{signal="traces",outcome="sampled_out"}`，
  不登记 `otlp_export_error` 事件。`OTEL_TRACES_SAMPLER` 六档与 `OTEL_TRACES_SAMPLER_ARG` 在 env 覆盖中映射到
  `ratio`/`sample_errors`，非法比例写入 NaN 交由 `resolve_config` 统一告警禁用。
- **Exemplars**：`MetricsRegistry` 新增 `MetricExemplar { trace_id, span_id, value, time_unix_nano }` 有界映射
  （1024 条，最旧淘汰）；`request_id_middleware` 在响应返回前把 `TraceSamplingSnapshot { trace_id, span_id,
  has_parent, locally_sampled }` 写入响应 extensions，位于 trace task-local 作用域之外的 `monitoring_middleware`
  读取该快照并调用 `MetricsRegistry::record_with_trace(...)`，`otlp::exemplar_trace_ids(status, snapshot)` 结合
  当前采样判定，仅在 metrics 信号启用、本地已采样且采样判定通过时写入 counter（1.0）与 histogram
  （duration_secs）两条 Exemplar；无快照的显式 `CURRENT_TRACE` 作用域（直接调用/集成测试）回退 task-local；
  `build_metrics_payload` 同时为 JSON 与 protobuf 的 NumberDataPoint/HistogramDataPoint 输出 `exemplars`
  （timeUnixNano/asDouble/traceId/spanId）；Prometheus `/metrics` 文本不输出 Exemplar，格式不变。
  （修复运行态探针发现的中间件层序缺陷：首版只在 `record` 中读 task-local，真实请求下 Exemplar 永不写入。）
- **响应语义与失败口径**：`post_signal` 读取 2xx 响应体（`read_limited_response_body` 上限 64 KiB，
  Content-Length 与流式累积双重检查）；`partial_success_detail` 解析 JSON（camelCase 与 snake_case 别名）与
  protobuf；存在 rejected>0 或非空 errorMessage 即走 `record_otlp_failure`（outcome=error、登记
  `RECENT_EVENT_OTLP_ERROR`、限频 WARN 且 reason 脱敏），HTTP 200 不再被误记为 ok。
- **直方图桶语义**：`build_metrics_payload` 对 Prometheus `_bucket` 累计值逐桶 `saturating_sub` 做差后写入
  OTLP 非累计 `bucketCounts`（+Inf 桶包含在差分序列中，不写入 explicitBounds），显式整数/整数字符串保持
  OTLP JSON 兼容；单测与集成测试/探针校验 `sum(bucketCounts) == count`。
- **配置面与校验**：`settings.rs` 的 `OtlpConfig` 新增 `protocol`、`trace_sample_ratio`、`trace_sample_errors`
  并补齐 Default；`apply_env_overrides` 支持 `OTEL_EXPORTER_OTLP_PROTOCOL`、`OTEL_TRACES_SAMPLER`、
  `OTEL_TRACES_SAMPLER_ARG`；`resolve_config` 校验协议枚举与比例 `0.0..=1.0` 且有限；配置模板、`.env.example`
  与 `config_schema.rs` 同步，默认 `off`/`http-json`/`1.0`/`true` 零行为变化。

## 6. 国内外开源后台与专业后台管理功能对标

| 能力 | 开源后台常见现状 | 专业后台常见现状 | 本项目 b649 后缺口 | b650 处置与后续 |
| --- | --- | --- | --- | --- |
| OTLP 线协议 | 多数接入 OTel SDK 默认 protobuf/gRPC | 同时支持 OTLP/HTTP JSON 与 protobuf，协议可切换 | 仅 HTTP JSON，无 protobuf 线格式 | 新增零依赖 protobuf 编码器与官方 proto 独立解码校验；`grpc` 边界文档化并由 Collector 转换 |
| 采样策略 | 固定全采样或简单随机采样 | 父级采样 + 比例 + 错误优先/尾部采样，标准环境变量 | 全量入队，无比例/错误保留环境变量 | 父链路继承 + 官方同款 TraceIdRatioBased 确定性比例 + 5xx 强制保留 + 标准 env；`sampled_out` 可观测 |
| Exemplars | 多数仅有指标数值，无 trace 关联 | 指标 Exemplar 一键跳转 trace，Prometheus/OTLP 双兼容 | 无 Exemplar | HTTP counter/histogram 带 traceId/spanId Exemplar，有界存储，仅采样保留链路写入 |
| OTLP 响应语义 | 仅判断 HTTP 状态码 | 识别 `partial_success` 并告警/重试/降级 | HTTP 200 部分拒绝误记 ok | JSON/protobuf `partial_success` 统一按 error 计数/告警限频，响应体限长 |
| 直方图语义 | 常见直接搬运累计桶导致桶膨胀 | 按 OTLP 增量桶语义换算并校验 | b646 预存累计桶缺陷 | 统一逐桶差分覆盖全部 6 族 histogram，校验 sum(buckets)==count |

借鉴结论：参考 OpenTelemetry Collector/SDK、Jaeger/Tempo 与 Prometheus Exemplar 的成熟语义，用最小依赖
补齐“协议-采样-Exemplar-响应-桶”全链路；不重复造官方 SDK 的采集管道，不虚构 gRPC 传输，保持 Collector
作为统一可观测性出口。

## 7. 后台管理整体分析、优先级排序与执行结果

| 优先级 | 专题 | 价值/缺口 | 方案比较 | 状态 |
| --- | --- | --- | --- | --- |
| P3（本轮已完成） | OTLP protobuf/官方 SDK 互操作、Exemplars、采样策略 | 中高（可观测性接入深度与生产流量成本控制）；此前仅 HTTP JSON、无采样/Exemplar、响应与桶语义有缺陷 | 官方 OTel SDK + tonic gRPC 全量替换（否决：双总线/重依赖/无真实 gRPC 验证）vs 零依赖 protobuf 编码 + 官方 proto 独立解码 + 标准 env + 采样/Exemplar/响应/桶语义补齐（采纳）vs 仅 Collector 转换文档（否决）vs 假 gRPC/静默降级（否决） | 已完成真实实现并验证，详见 §8/§9 |
| P3 | 多后端直连（Loki/Elasticsearch/ClickHouse/Mimir） | 低中 | 每种协议鉴权/批量/重试/脱敏各异，建议保持 OTLP 单一出口由 Collector 扇出 | 不立项应用内多协议 |
| P3 | 国密 TLCP 应用内直连 | 中低（已有外部国密网关矩阵） | 纯 Rust 生态不成熟，维持外部网关终止 | 不立项应用内自建 |
| P1（建议下一批） | 全链路质量复评与运营巡检（实体表→后端→前端逐页 + 既有 UNRUN 外部环境验证矩阵复核） | 高（避免已有能力回归与文档/脚本漂移） | 直接继续堆新功能（风险高）vs 按台账/UNRUN 清单开展定向复评与预存缺陷收口（采纳） | 建议下一专题：按最新台账复评排序后再立项，不占位 |

说明：b650 不新增表结构/迁移/权限键/菜单/前端路由/OpenAPI 路由/前端代码；每项修复均横向核查同类：
协议编码复用单一 OTLP 语义载荷；采样集中在 `notify_trace` 且与官方 SDK 算法一致；响应解析覆盖三信号与
JSON/protobuf/snake_case；响应体限长保护全部 OTLP 出站；桶差分覆盖所有 histogram 族；配置三处模板/schema/env
对账且默认值保持兼容。

## 8. b650 落地明细（真实实现与横向核查）

### 8.1 后端实现

- `src/observability/otlp_proto.rs`（新，零新增依赖）：实现 OTLP protobuf wire 编码与
  `decode_partial_success_protobuf`；支持 ExportTraceServiceRequest/ExportMetricsServiceRequest/
  ExportLogsServiceRequest 及嵌套 Resource/Scope/Span/Status/LogRecord/Metric/Gauge/Sum/Histogram/
  NumberDataPoint/HistogramDataPoint/Exemplar/AnyValue/KeyValue；含 trace/log/metrics（packed histogram+
  exemplar）/非法载荷与 partial_success 4 个单元测试；不依赖 `prost` 运行时。
- `src/observability/otlp.rs`：新增 `OtlpWireFormat`、`TraceSamplingConfig`/`TRACE_SAMPLING`/
  `TraceSamplingDecision`/`trace_sampling_decision`/`current_sampling`、`exemplar_trace_ids`/`exemplar_key`；
  `ResolvedOtlpConfig`/`WorkerConfig`/`init_from_settings` 接入 protocol 与采样配置；
  `notify_trace` 执行采样丢弃与 `sampled_out` 计数；`build_metrics_payload` 支持 Exemplar 且把累计桶改为
  非累计差分；`post_signal` 按协议编码、强制 Content-Type、2xx 响应体限长读取并解析 `partial_success`；
  新增/更新 16 个以上 OTLP 单测（含官方采样低位边界、snake_case、64KiB 超限响应等）。
- `src/observability/metrics.rs`：新增 `MetricExemplar`、`EXEMPLAR_MAX_ENTRIES=1024`、
  `record_exemplar`/`exemplar_snapshot`；`MetricsRegistry::record_with_trace` 在 metrics 启用、本地采样与
  采样判定通过时记录 counter/histogram Exemplar（`record` 保留为无快照入口，回退 task-local）。
- `src/observability/trace.rs`：新增 `TraceSamplingSnapshot` 响应扩展载体与 `TraceCollector::sampling_snapshot`；
  `sampling_context`/`current_trace_sampling_context` 供显式作用域回退，不改动 TraceRecord 结构与前端展示字段。
- `src/middleware/request_id.rs`：在响应返回前写入 `TraceSamplingSnapshot` extensions（覆盖按比例丢弃与
  未采样父链路，携带 `locally_sampled=false`）；新增中间件级单测校验响应扩展与 traceparent 一致。
- `src/observability/mod.rs`：`monitoring_middleware` 在 `next.run` 之后从响应 extensions 读取采样快照并调用
  `record_with_trace`；保持 monitoring 位于 request_id 之外的既有层序（仍覆盖 414/431 与 unmatched 流量）。
- `src/observability/otlp.rs`：`protocol` 启动日志字段改为无引号 Display；新增
  `exemplar_ids_from_snapshot` 纯判定单测（本地采样门控与 ID 回填）。
- `src/config/settings.rs`、`config/config.toml.example`、`.env.example`、`src/config/config_schema.rs`：
  `OtlpConfig` 新增 3 字段并补齐默认值/env 覆盖（`OTEL_EXPORTER_OTLP_PROTOCOL`、`OTEL_TRACES_SAMPLER`、
  `OTEL_TRACES_SAMPLER_ARG`）；`resolve_config` 校验协议与比例 fail-safe；schema 重新生成（195 路径/1 开放前缀）。

### 8.2 测试与探针脚本实现

- `tests/otlp_protobuf_exemplar_integration.rs`（新）：独立进程初始化 `protocol="http-protobuf"`、
  `trace_sample_ratio=0.0`、`trace_sample_errors=true`，使用真实 `TraceBus::global().record`、
  `CURRENT_TRACE.scope`、`MetricsRegistry::global().record`、`ErrorLogBus::global().record` 与
  `otlp::shutdown()` 走完整队列/drain/flush；本地 Collector 捕获原始二进制请求，独立 wire 解析器校验
  Content-Type、仅 5xx 根链路导出、ERROR/17 日志 traceId 关联与令牌脱敏、Counter/Histogram Exemplar 与
  导出 span 一致、直方图 bucketCounts 打包差分和等于 count、`sampled_out` 自监控计数。
- `tests/otlp_export_integration.rs`：`OtlpConfig` 字面量补 `..OtlpConfig::default()` 保持旧 JSON 集成路径。
- 运行态探针（`_logs/`，不提交）：`b650_probe_prep.py` 复制主库为 `data/b650_probe.db`、关闭验证码并创建
  损坏密文 TOTP 用户 `b650_totp` 触发真实 500+ERROR 日志；`b650_collector_server.py` 本地 OTLP Collector
  捕获 protobuf/JSON 原始 body 与请求头，支持 `/reset` 与 `x-b650-partial` 部分拒绝响应；
  `b650_probe.py` 覆盖 protobuf、sampling、grpc、partial 四个场景；`b650_run_probe.ps1` 负责停旧 8080、
  重建真实 exe、准备独立库、逐场景启动 18081 实例与 Collector 18082、清理并恢复 8080 `/health` 200。
- 官方互操作解码器（`_logs/b650_proto_decode/`，不提交、不改 Cargo.toml/Cargo.lock）：独立 cargo 项目依赖
  官方 `opentelemetry-proto 0.33.1`（features `gen-tonic-messages`,`trace`,`logs`,`metrics`）与
  `prost 0.14.4`，按官方类型解码探针捕获的 traces/logs/metrics 请求体并输出 span/log/metric/Exemplar/
  bucketCounts 摘要，验证字段编号/类型/packed 数组/partial_success 与官方线格式一致。

### 8.3 横向同类与影响面

- 同一语义载荷：JSON 与 protobuf 共用 trace/log/metrics payload 构建、脱敏与时间戳；协议切换仅改变
  `post_signal` 编码与 Content-Type，不改变采集、队列与失败口径。
- 同一采样入口与官方一致性：所有 trace 入队经 `notify_trace` 单点判定；根链路采样算法与官方 SDK
  `sample_based_on_probability` 一致（末 8 字节大端右移 1 位 + strict `<` 阈值 `ratio * 2^63`）；父链路沿用
  父采样；5xx 可强制保留；`sampled_out` 不登记错误事件、不影响业务响应。
- 同一 Exemplar 生命周期：Exemplar 只在 metrics 启用 + 本地采样 + 当前采样判定通过时写入；有界 1024
  淘汰最旧；与导出的 trace_id/span_id 一致；Prometheus `/metrics` 不变。
- 同一响应处理：traces/metrics/logs 三信号共用 `post_signal` 2xx 响应体读取（64 KiB 上限）与
  `partial_success_detail`（JSON/protobuf、camelCase/snake_case、`errorMessage` 非空即失败），失败统一
  `outcome="error"`+近期事件+限频脱敏 WARN。
- 同一桶换算：6 个 histogram 族均走 `build_metrics_payload` 统一差分逻辑；`+Inf` 桶参与差分不写入
  explicitBounds；JSON 与 protobuf 两端均以增量桶导出并校验和等于 count。
- 对既有链路影响：默认 `mode="off"` 零出站；默认 `protocol="http-json"` 保持 b646 线格式与 JSON 集成；
  默认 `trace_sample_ratio=1.0`/`trace_sample_errors=true` 保持全采样；`/metrics` 文本族名与 48 族 HELP
  不变；`grpc` 配置启动告警禁用外部导出但业务与进程内可观测性正常；旧 `OtlpConfig` 反序列化由 serde
  default 兼容。

## 9. 验证、审计与门禁

### 9.1 定向/影响面测试与修复闭环

- 修复闭环（均由单测/集成/运行态探针实际暴露后修复，真实实现无占位）：
  - **采样算法首版取错字节**：首轮 lib 单测 `trace_sampling_decision_is_deterministic_and_error_aware` 失败，
    根因把 `trace_id.get(8..16)` 当成末 8 字节；改为官方 SDK 等价的末 16 个十六进制字符 `get(16..32)` 大端
    `u64 >> 1` 与 `ratio * 2^63` 严格小于比较，并用 `trace_high="0000000000000001ffffffffffffffff"`
    锁定边界。
  - **运行态 Exemplar 永不记录（层序缺陷）**：首轮探针 sampling 场景 `counter_exemplar_matches_exported`
    失败；根因 `monitoring_middleware` 位于 `request_id_middleware` 之外，`next.run(req).await` 返回后
    `CURRENT_TRACE` task-local 已退出作用域。修复为 `request_id_middleware` 在响应返回前把
    `TraceSamplingSnapshot { trace_id, span_id, has_parent, locally_sampled }` 写入响应 extensions，
    `monitoring_middleware` 从响应读取并调用 `MetricsRegistry::record_with_trace(...)`；显式作用域/直调
    仍回退 task-local。新增 `test_response_carries_trace_sampling_snapshot_for_monitoring`（含 sampled=1/0
    父链路）与 `exemplar_snapshot_requires_local_sampling_and_returns_ids`。
  - **protobuf AnyValue.intValue 缺少 field 3 tag**：首轮探针官方解码器对 `0004_traces.bin` 报
    `InvalidTag [("KeyValue","value"),("Span","attributes")]`；根因 `encode_any_value` 把 intValue 写成
    `put_varint(&mut out, 3); put_varint(&mut out, i as u64)`（裸 0x03 被当作 field 0/wire 3）。修复为
    `put_varint_field(&mut out, 3, i as u64)`；并横向对照 `opentelemetry-proto 0.33.1` 官方生成类型逐字段
    复核：修正 `NumberDataPoint.flags`（field 8）与 `HistogramDataPoint.flags`（field 10）为 `uint32`
    varint（原误用 fixed32），补 `LogRecord.flags`（field 8 fixed32）；新增
    `encodes_any_value_and_metric_flags_with_official_wire_types` 并在 trace 单测断言
    `http.response.status_code=500` 的 AnyValue 编码。
  - **启动日志 `protocol` 字段带 Debug 引号**：`protocol = %resolved.protocol.as_str()` 改 Display，使启动
    日志与文档/探针一致（`protocol=http-json` / `protocol=http-protobuf`）。
  - **测试/构建侧问题**：`tests/otlp_protobuf_exemplar_integration.rs::metric_by_name` 借用局部
    `scope_metrics` 触发 E0515，改为返回拥有值 `(Vec<u8>, Vec<Field>)`；8080 旧 exe 占用导致链接
    `os error 32`，停旧进程释放后重跑通过。
- 定向测试（`_logs/b650_tests4.log`，全部 EXIT=0）：
  - `cargo test --lib --offline observability::otlp`：**22 passed / 0 failed**（含 `otlp_proto` 5 项：
    trace/log/metrics/AnyValue+flags/invalid+partial_success）。
  - `cargo test --lib --offline middleware::request_id::tests`：**15 passed / 0 failed**（含新增快照扩展测试）。
  - `cargo test --test otlp_protobuf_exemplar_integration --offline`：**1 passed / 0 failed**。
  - `cargo test --test otlp_export_integration --offline`：**1 passed / 0 failed**。
- 影响面 7 个 filter（`_logs/b650_impact_tests.log`，全部 EXIT=0）：**195 passed / 0 failed**——
  `observability::` 52、`config::settings::` 50、`config_paths` 12、`middleware::oper_log::tests` 55、
  `handler::monitor_observability_handler` 1、`handler::api_contract_guard` 24、`docs::tests` 1。
- 格式/静态检查：`cargo fmt --all -- --check` EXIT=0；`cargo clippy --all-targets --offline -- -D warnings`
  首轮暴露 6 处测试侧告警（`needless_lifetimes` 2、`needless_update` 1、`chunks_exact_to_as_chunks` 3），
  修复后复跑 EXIT=0（`_logs/b650_post_clippy.log`，clippy 用时 2m37s）；修复后复跑
  `observability::otlp` **22 passed / 0 failed**（同日志），停 8080 释放 exe 锁后复跑
  `otlp_protobuf_exemplar_integration` 与 `otlp_export_integration` 均 **1 passed / 0 failed**
  （`_logs/b650_post_clippy_retest.log`），确认无回归。

### 9.2 运行态探针（官方 proto 解码器实测）

- 探针脚本：`_logs/b650_probe_prep.py`（从 `data/stepby.db` 复制独立 `data/b650_probe.db`，关闭验证码，
  准备 `b650_totp` 损坏密文用户与 `sys_shared_kv` 记录）、`_logs/b650_collector_server.py`（端口 18082，
  保存原始请求并可选返回 JSON/protobuf `partial_success`）、`_logs/b650_probe.py`、
  `_logs/b650_run_probe.ps1`（按场景启停 18081 服务与 18082 collector，结束后清理并恢复 8080）。
- 官方解码器：`_logs/b650_proto_decode`（`opentelemetry-proto 0.33.1` features
  `gen-tonic-messages,trace,logs,metrics` + `prost 0.14.4`），独立二进制
  `_logs/b650_proto_decode/target/debug/b650-proto-decode.exe`。
- 结果（`_logs/b650_probe_run.log`，`DONE errors=0 8080up=True`）：**4 场景合计 67 PASS / 0 FAIL**——
  - protobuf：**30 PASS**（官方解码器解码三信号；`application/x-protobuf`、`x-api-key`、
    `service.name=stepby-axum-b650`；traceparent 延续、kind、200/500 状态、子 span；TOTP ERROR 日志
    severity 17/ERROR、traceId/spanId 关联、`request.id`/`url.path=/login` 属性与脱敏；
    三信号 metrics 名称、OTLP 自监控 ok 点、直方图增量桶 `sum(bucketCounts)==count` 且 sum 非零、
    counter/histogram Exemplar traceId/spanId 与导出 span 一致、启动日志字段）。
  - sampling（`OTEL_TRACES_SAMPLER=traceidratio`、`ARG=0`、5xx 强制、父 flags=01 保留、父 flags=00 不导出）：
    **25 PASS**（根 200 不导出且 `outcome="sampled_out"` 计数正值、5xx 强制导出且 status=2、
    父链路 parent_span_id 保留、Exemplar 只引用已导出 trace、JSON 直方图增量桶、ERROR 日志与启动日志）。
  - grpc（`protocol=grpc` 配置）：**5 PASS**（`/health` 200、登录/业务 `/getInfo` 200、collector 零出站、
    启动日志含 `OTLP 导出配置非法` 与 `protocol=grpc` 禁用外部导出）。
  - partial_success（collector 对 logs 返回 `rejected=1` + 脱敏错误消息）：**7 PASS**
    （携带 `x-b650-partial=1`、`stepby_otlp_exports_total{signal="logs",outcome="error"}` 计数增长、
    WARN 含 `b650 simulated partial reject`/`rejected=1`、业务路由仍 200）。
- 过程记录：首轮探针暴露 Exemplar 层序与 intValue 编码缺陷（sampling/grpc/partial 在 Exemplar/日志修复后
  通过；protobuf 在 AnyValue/flags 修复后通过）；最终轮次 8080 `/health` 已恢复 200，18081/18082 已停止，
  `data/b650_probe.db` 已清理。

### 9.3 静态审计

- 非 cargo 静态审计 8 项全部 EXIT=0（`_logs/b650_static_audits_final.log`）：
  - `config_parity_scan.py --gate`：结构体 38 / 代码键 195 / 模板键 168 / 模板段 38（值不可判定 81 条），
    schema 已知路径 195 / 开放前缀 1，双向对账零漂移；`--selftest` EXIT=0。
  - `helm_values_audit.py --gate`：未被模板消费的键 0 条、模板引用但 values.yaml 没有的键 0 条；
    `--selftest` EXIT=0。
  - `perm_key_audit.py`：前端权限键 176 个（引用点 324）/ 后端键 546 个 / 已撤销菜单键 2 个，全部存在有效发放点。
  - `openapi_route_audit.py`：文档出口 366 / 声明 462 / 运行面 path 409，基线内无文档端点 93 条不扩大。
  - `view_reachability_scan.py`：views 151 / 可达 151 / 孤儿 0 / 断链 component 0 / 哨兵失配 0。
  - `metrics_doc_coverage.py`：代码侧 48 族 `# HELP` / 说明书 53 个 `stepby_` token，48 族全部说明。
- `ts_export_audit.py`：**EXIT=0，TS_EXPORT_AUDIT 通过**——声明 export_to 89 / export_ts 实出 89 /
  前端库内 89 / 可比对正文 89（`_logs/b650_ts_export_audit_final.log`）。

### 9.4 文档门禁、守卫、graphify、悬挂审计与三仓收尾

- **文档门禁**：`python scripts/run-gates.py --only doc --log _logs/b650_gates_doc.log`：
  **PASS 7 / FAIL 0 / UNRUN 0**（共 7）——docgate `cargo doc --no-deps --document-private-items`
  （`RUSTDOCFLAGS=-D warnings`）PASS、dupdoc PASS、docdeltasynth PASS（31 条双向：R1 6 / R2 4 /
  结局与通道 21）、docdelta PASS、metricsdoc PASS（代码侧 48 族 `# HELP` / 说明书 53 个 `stepby_` token）、
  docnumsynth PASS、docnum PASS。
- **11 项手工守卫**（`_logs/b650_manual_guards_final.log`，最终复跑）全部 EXIT=0：`md_table_guard.py`、
  `doc_heading_guard.py`、`eol_discipline.py`、`doc_entry_glue_scan.py --gate`、`doc_dup_guard.py --gate`、
  `doc_num_guard.py`、`n_claim_check.py`、`n_ref_check.py --gate`、`md_surface.py --consistency`、
  `doc_baseline_check.py --gate`、`doc_delta_guard.py`。
- **graphify**：`graphify update .` EXIT=0（`_logs/b650_graphify.log`）：重建 50470 nodes / 105955 edges /
  1753 communities，`graphify-out` 产物不入库。
- **悬挂审计**：提交前 `python scripts/dangling_audit.py` EXIT=0（`_logs/b650_dangling_pre.log`：
  合计 46 枚在基线内、无新增不可达提交，无需重做 b86 §12 内容回查）；提交后复核
  `_logs/b650_dangling_post.log`。
- **三仓 Git 收尾**：axum 提交 b650 实现/配置/测试/文档，root 提交 `deploy/README.md`、b650 专题文档、主台账 §59、
  CHANGELOG 与 `stepby-axum` gitlink（子模块指针 == axum HEAD），vue 无改动保持 clean；三仓提交与指针一致性
  输出见 `_logs/b650_git_*.log`。