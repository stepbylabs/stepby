# P3 八项方案深审：是否有更好的解决方案（2026-10-06）

> 输入：`audit-oss-benchmark-2026-10-05.md` L227-280 的八项方案概要 + 全量代码事实核查（本会话三路并行探查，全部带行号佐证）。
> 结论先行：**八项中 3 项报告已过时（代码走在报告前面），4 项有更优实现路径，仅 G-10 原方案基本为最优解。** 另有一个横向建议：先做一次"报告-代码漂移校准"再立项，避免按过时缺口排期。

## 0. 结论总览

| 项 | 报告方案评估 | 更优解 | 重定级建议 |
|---|---|---|---|
| G-09 定时任务运行报表 | 方向对，缺 2 个关键点 | 先补 `duration_ms` 独立列 + MetricsRegistry job 指标，再做聚合报表 | P3 小，提前收 |
| G-10 分片上传 | **基本最优** | 仅补 3 个实施约束 | P3 中，按需 |
| G-11 OSS 配置动态管理 | 方向对，漏了真正的难点 | 复用 `sys.ai.*` 热生效范式；难点在 storage 热切换（ArcSwap） | P3 中，分两档 |
| G-12 连接池/SQL 监控页 | **报告低估现状** | 池指标已存在（/monitor/server），补 /metrics 出口 + 慢 SQL 配置即可 | **降级为 P3 小，半天级** |
| G-13 OpenTelemetry | 顺序反了 | 先做零依赖"trace_id 进错误契约"，OTLP feature 排后 | 拆成 G-13a/G-13b |
| G-14 传输/存储加密层 | 服务层 encryptor 非地道解 | sea-orm 自定义列类型 `EncryptedText` + SM4 优先 | P3，信创触发再排 |
| G-15 移动端/小程序 | **报告过时：PWA 已落地** | 重定义为"PWA 质量补完"；小程序按需立项 | 改题收散点 |
| G-16 消息模板管理 | **报告过时：已实现 90%** | 只剩 3 处硬编码调用点迁移 | **改判"已达成+收尾"** |

---

## 1. G-09 定时任务运行统计报表 —— 原方案缺 2 个关键点

### 代码事实
- `sys_job_log` 实体（`src/entity/sys_job_log.rs:11-38`）：有 status/exception_info/create_time，**没有 `duration_ms` 独立列**。
- 耗时记录方式（`src/scheduler/mod.rs:1285,1391,1407`）：`start.elapsed()` 拿到毫秒后，仅以 `format!("{} (elapsed {}ms)")` **拼进 job_message 字符串**。
- 查询基础已备（`src/repository/sys_job_log.rs:92-137` `find_page_filtered`：job_name/group/status/时间范围）；前端调度日志页已存在（`stepby-vue/src/views/monitor/job/log.vue`）。
- `MetricsRegistry`（`src/observability/metrics.rs:57-84`）**无任何 job 执行指标**；调度器全路径未接 metrics。

### 原方案评估
报告方案（"调度日志聚合查询 + echarts 卡片"）方向对，但按现状直接做聚合有一个**不可接受的暗坑**：成功率趋势/耗时分布必须按 `duration_ms` 聚合，而现在耗时藏在 job_message 文本里——要么 SQL `LIKE` 反析文本（脆弱且慢），要么全量捞日志在应用层正则（O(n) 换 L（大写 L）的 O(1)）。**先补列才有报表可言。**

### 更优解（顺序调整 + 两点补强）
1. **第一步：`duration_ms BIGINT` 独立列**——新增 sea-orm 迁移 `m2026xxxx_add_job_log_duration` + **同步在 `src/initialize/mod.rs` 写幂等兜底**（AGENTS.md 铁律：存量库不跑 Migrator::up）；写入点 `scheduler/mod.rs:1407` 从拼字符串改为落列（字符串可保留兼容展示）。
2. **第二步：MetricsRegistry 加 job 指标**（counter `job_executions_total{job_name,status}` + histogram `job_execution_ms`）——这是观测分层的正确位置：专业运维看 Prometheus，普通用户看页面卡片，两者共用同一计时点，**不是二选一**。报告未提此点。
3. **第三步：报表聚合**——成功率/失败 TOP 用 SQL `GROUP BY`（status + create_time 窗口），耗时分布用 histogram 桶（对 duration_ms 分桶 CASE WHEN），前端 echarts 复用审计大屏既有图表组件。
4. 多实例口径：本批已给 `msg_send_retry`/`report_sub_due` 补 ClusterLock，但**业务 job 的分布式锁已在 `execute_with_logging`（scheduler/mod.rs:1236-1259）统一存在**——报表天然多实例正确，无需额外处理。

### 重定级
工作量小（迁移+一处写入+聚合接口+一个卡片），建议**并入下一批"小项"与 G-12 一起收**。

---

## 2. G-10 大文件分片上传/断点续传 —— 原方案基本最优，补 3 个实施约束

### 代码事实
- 存储抽象 `StorageBackend` trait（`src/storage/mod.rs:63-100`，dyn-compatible：save/read/delete/list）；`new_backend` 仅 local/s3 两档（mod.rs:107-116）；RustFS 走 s3 兼容端点。
- S3 后端为**自研 SigV4 + reqwest**（`src/storage/sigv4.rs` + `s3.rs`），`save` 是单次整对象 PUT（`s3.rs:382-411`）；全仓无 multipart upload 代码。
- 全局 body limit **10MB**（`router/mod.rs:81` `DEFAULT_BODY_LIMIT_BYTES`）。
- 安全面完整：危险扩展黑名单（`common/upload.rs:18-22`）、magic bytes fail-closed（:344-358）、流式限长 `read_field_limited`（:389-419）、UUID 命名防穿越（:258-266）、`upload_scan` 闸门（`upload_scan.rs:149-190`，Rejected 400/Unavailable fail-closed）、幂等中间件全覆盖（`idempotency.rs:144-177`）。
- `AppState.storage` 启动时构建一次 `Arc<dyn StorageBackend>`，运行期不可切换（`initialize/mod.rs:554-555`）。

### 原方案评估
报告方案（init 声明分片 → 分片 PUT 记账 → merge 复验）**结构正确**，且有两点报告没说透的优势：
- 自研 SigV4 已有 PutObject/GetObject 基础调用，multipart 只需**增量加 3 个 API 调用**（CreateMultipartUpload / UploadPart / CompleteMultipartUpload + ListParts 供续传查询）——不需要为此引入 aws-sdk（那会把依赖姿态从"自研轻量"倒退回"全家桶"）。
- 10MB body limit 天然成为"每片上限"，无冲突。

### 更优解 = 原方案 + 3 个实施约束
1. **merge 时必须整对象复验 magic bytes**：分片上传时每个分片过 upload_scan 是无意义的（分片字节不构成完整文件），**唯一有效扫描点是 merge 完成后**——报告方案里"分片 PUT（记账）→ merge（MIME 复验 + 扫描）"顺序是对的，但要明确**分片不调 ensure_clean、merge 调一次**，否则要么漏扫要么误拒。
2. **续传记账进 SharedStore trait 方法集**：uploadId/分片位图/过期时间是一个新的共享态用途——按 AGENTS.md A1 铁律必须**先归入 `SharedStore` trait 方法集**（如 `upload_session_*`），禁止直接 redis 裸调用。报告只写了"SharedStore 记账"四个字，这是本项最大的规范落点。
3. **并发硬上限**：分片并发 merge/写入是新增耗时重资源入口，按 AGENTS.md A2 必须带 `Semaphore` 上限 + 满载 429（fail-closed），且单用户并发分片数独立限额（防单租户吃满全局并发）。

### 重定级
维持 P3 中、按需立项。**立项前无前置依赖**，S3/local 双路径工作量均衡（local 侧只是文件追加+拼接）。

---

## 3. G-11 OSS 存储配置动态管理 —— 方向对，但漏了真正的难点

### 代码事实
- `sys_oss_config` 表/实体/迁移**全仓零命中**——纯静态 config.toml（`config.toml.example:156-188`）。
- 但"凭据型 Locked 运行时键"范式已完整存在两套：`ip_location.*` 四键（`governance/src/lib.rs:241-244`）与 `sys.ai.*` 六键**带 api_key seal + 管理页 + refresh_cache 热生效**（`src/ai/config_service.rs:175-212`）。
- 真正的难点报告没提：`AppState.storage` 是启动时一次构建的 `Arc<dyn StorageBackend>`（`initialize/mod.rs:554-555`），**运行期不可切换**。

### 原方案评估
"`sys_oss_config` 表 + 管理页 + 工厂读运行时配置"方向对，但"热加载"三个字背后是 storage 实例热切换，这才是工作量主体；报告对此零着墨。

### 更优解（分两档，别一步到位）
1. **第一档（推荐先做）：凭据/参数动态化，backend 档位重启生效。** 把 `upload.s3.*` 的六个字段搬进 sys_config（Locked 键，完全复用 `sys.ai.*` 范式：管理页 + `seal_sensitive_value` 加密 secret_key + `refresh_cache`），存储工厂**每次使用时**读配置构建（或缓存短 TTL）。S3 凭据轮换/换 bucket/换 endpoint 是 99% 的运维实际诉求，而 local↔s3 档位切换本身极低频（一年一次的事，重启一次无伤大雅）——**不必为 1% 的场景引入热切换复杂度**。
2. **第二档（确有诉求再做）：backend 档位热切换。** `AppState.storage` 改 `arc_swap::ArcSwap<StorageBackend>`（读侧无锁、写侧整指针替换，Rust 生态标准解，比 `RwLock<Arc<dyn>>` 读性能好一个数量级），管理页保存后调 swap。此时需考虑：切换瞬间在途请求的旧 backend 生命周期（ArcSwap 天然保证旧 Arc 存活到最后一个使用者）。
3. 若未来出现"租户级 OSS"（每租户各配各的 S3），那是 per-tenant StorageBackend 路由，属于另一个工程量级，**不要混进本项**。

### 重定级
第一档 = 复用现成范式，中等工作量；第二档单独评估。维持 P3。

---

## 4. G-12 连接池/SQL 监控页 —— 报告低估现状，缺口比写的小一半

### 代码事实
- **池指标已经存在**：`src/handler/monitor_server_handler.rs:299-321` 按 backend 取 `pool.size()` / `pool.num_idle()`，`busy = size - idle`，经 `/monitor/server` JSON 已下发。
- `health.rs:132-133` 的注释（"sea-orm 1.1 未公开 size()/num_idle()，故不可用"）是 **sea-orm 1.1 时代的陈旧残留**，sea-orm 2.0 已可达（monitor handler 就是证据）——`/metrics` 端点只是没接。
- 慢 SQL：MySQL 路径已有 `log_slow_statements`（`db/pool.rs:120-127`）；sqlite/pg 未配。逐条 SQL 计时因无统一钩子未做，现行替代是 HTTP 慢请求环形缓冲（`observability/slow.rs:1-16`，阈值 300ms/容量 200）。
- `/metrics` + `metrics_token` Bearer 鉴权范式在 `health.rs:134-143,144-162`。
- sqlx 0.9 + sea-orm 2.0（`Cargo.toml:21-39`）。

### 原方案评估
"pool 指标经 /monitor 面板暴露 + 慢 SQL 记录表 + 页面展示"——**前半已经做完了**，报告写于现状漂移之前。真实缺口只有三个小块。

### 更优解
1. **`/metrics` 补池三指标**（size/idle/busy 直接复用 monitor_server_handler 同一取值逻辑，抽一个 `pool_gauges(db) -> [(name,value)]` 小函数两处共用）+ 顺手**删掉 health.rs:132-133 陈旧注释**（不删会误导下一个维护者）。
2. **慢 SQL：不要建"记录表"**。理由：a) 逐条 SQL 计时本就无钩子，硬做要在 sea-orm 层包一层（侵入面大）；b) 慢 SQL 的消费者是运维，Prometheus histogram（`sql_duration_seconds`）+ 现有 HTTP 慢请求面板已覆盖 90% 诉求；c) 记录表是新的写放大点（高 QPS 下每条慢 SQL 一行 insert，需要配额/清理策略——为一个 P3 引入一套台账治理不值）。**更优路径**：sqlite/pg 的 ConnectOptions 补上与 MySQL 对齐的 `log_slow_statements` 配置（一个函数三处统一），慢 SQL 观测交给结构化日志 + metrics，不落表。
3. **前端页面：复用而非新建。** `/monitor/server` JSON 已含池数据，监控面板加一张"连接池"卡片（gauge + busy 告警色）即可，不需要独立"SQL 监控"页面。

### 重定级
**降为 P3 小（半天级）**，建议与 G-09 同批收掉。

---

## 5. G-13 OpenTelemetry —— 原方案顺序反了，先摘零依赖果子

### 代码事实
- request_id 已全链路：复用入站 `X-Request-Id`（校验 ≤128 字符）否则 UUID v4，注入 extensions + `info_span!("request", request_id=...)` + 回写响应头（`middleware/request_id.rs:18-42`）。
- **但错误响应 body 无 trace_id**：统一响应体 `AjaxResult` 仅 code/msg/data（`common/response.rs:16-22`）；`AppError::into_response` 的 body 同样无（`common/error.rs:320-362`）；request_id 目前只在响应头。
- OpenTelemetry 依赖零命中（Cargo.toml/Cargo.lock 均无）；`TraceLayer::new_for_http()` 默认配置未自定义 make_span（`router/mod.rs:304`）。
- 日志已结构化（json_stdout + 按日轮转 + ErrorCaptureLayer，`logger.rs:26-85`）。

### 原方案评估
"tracing-opentelemetry + OTLP（feature flag）+ trace_id 注入错误响应"三项并列——但第一项才是大工程（opentelemetry-sdk + opentelemetry-otlp → 拉进 tonic/prost/flate2 一整条依赖链），后两项几乎免费。**先做后两项，等于把 G-13 的实际价值前置，OTLP 变成"已预留接入点、按需开"的可选增强。**

### 更优解（拆成 G-13a/G-13b）
- **G-13a（零依赖，建议随下一批收）**：`AjaxResult` 加可选 `trace_id` 字段（serde `skip_serializing_if`，兼容口径——老客户端不读不报错），`AppError::into_response` 与成功响应出口从 request extensions 取 request_id 填入。这是**所有错误追踪工具（Sentry/Grafana/用户报障）通用的关联键**：用户贴一个 trace_id，运维直接 grep 结构化日志命中整条请求。报告把它和 OTLP 绑在一起，导致这个 10 分钟价值点被大工程拖着。
- **G-13b（维持 feature flag 默认关）**：`[features] otlp` → tracing-opentelemetry + OTLP exporter；span 建议自定义 `make_span` 让 TraceLayer 与 request_id 中间件共用同一 span（消除当前双层 span）。等 K8s/集群形态确有诉求再开——单二进制形态里此需求确实弱（报告这点判断正确）。

### 重定级
G-13a 升"下一批小项"；G-13b 维持 P3 按需。

---

## 6. G-14 传输/存储字段加密通用层 —— 服务层 encryptor 非地道解，改自定义列类型

### 代码事实
- 信封加密已两代：`enc:`（v1 无盐）/ `enc2:`（v2 PBKDF2-HMAC-SHA256 50k 迭代 + 随机盐 + AES-256-GCM），`seal_sensitive_value` 幂等防双加密、解密失败 fail-open 原样返回（`utils/crypto.rs:19-27,61-69,92-115`）。
- 密钥单主密钥（env `CONFIG_ENC_KEY`，<32 字符拒绝启动），**无 key-version/多密钥/轮换**。
- 已加密敏感列存量不少：`sys_oauth_provider.client_secret`、`sys_oauth_user.access_token/refresh_token`、`sys_msg_channel.config_json`、`sys_web_hook.secret`、SSO 私钥 PEM、`sys.ai.api_key`（`initialize/mod.rs:4129,4197-4220`；`ai/config_service.rs:196-198`）。
- ip_location 凭据写入存在**无密钥时 fail-open 明文落库**（`ip_location_service.rs:233-245`）——这是现存的一个口子。
- 国密零依赖；应用内无 TLS 终结（反代承担，`main.rs:63,79`）。

### 原方案评估
"SQLx 自定义 Type 或服务层 encryptor"两案并列。**服务层 encryptor 是次优**：每个调用点手动 seal/unseal，散点必然漂移（现状 6+ 张表的加密列就是散点风格，读侧 unseal 与写侧 seal 分布在各自 service 里）。**Rust 对应 RuoYi"注解式 + mybatis 拦截器"的地道做法是 sea-orm 自定义列类型**：一个 `EncryptedText` newtype 实现 sea-orm 的列类型 trait，实体字段声明处即"注解"，取存自动加解密——拦截器模式在 ORM 类型系统里的等价物。报告没点破这一层。

### 更优解（分层排序）
1. **密钥轮换先于通用层**（否则通用层上线即欠债）：信封格式升 `enc3:`（前缀带 key_id），读侧按 key_id 选密钥兼容解 enc2:/enc:，写侧恒新格式；轮换 = 后台按表分批 re-encrypt（`enc2:` 前缀扫描即迁移清单）。现网单主密钥下"丢密钥=全量敏感列裸奔"，这是等保审计真会被抓的点，优先级高于新增加密字段能力。
2. **通用层 = `EncryptedText` 自定义列类型**：字段声明即生效，零调用点散落。**必须写死的边界：密文列不可 LIKE/等值/排序查询**（RuoYi 注解式同此限制），所以它只适用于"取回后完整消费"的字段（secret/token/私钥），不适用于需要按手机号查询的场景——信创台账里要按列逐个标注"可查询性"。
3. **body 加密（RSA/SM2 混合 + crypto-js）**维持独立主题：它是"传输面"不是"存储面"，且前端密码学实现坑多（nonce 复用、随机数源），需要自己的方案文档，不与字段加密捆绑。
4. **国密 SM4 优先、SM2/SM3 按需**：等保/信创标的里字段加密几乎都是 SM4（对称、替换 AES-GCM 即可），SM2 只在"登录口令加密传输"一个点、SM3 只在完整性校验——先只评估 SM4 纯 Rust crate（候选 smcrypto/libsm，需核 license/MSRV/维护活跃度），把国密做成 cipher 策略档（`enc3:` 信封里 cipher 字段可选 aes/sm4），**信封格式一次设计到位，国密就不是第二个格式迁移**。
5. 顺手收口子：ip_location 凭据 fail-open 明文落库改为 fail-closed（无密钥拒绝保存 + 明确报错），与"默认关闭态即安全态"铁律对齐。

### 重定级
维持 P3、信创场景触发优先——但**密钥轮换（第 1 点）建议独立提前**，它不依赖国密、不依赖通用层，是纯安全债。

---

## 7. G-15 移动端/小程序 —— 报告过时：PWA 已完整落地，改题"PWA 质量补完"

### 代码事实
- **PWA 已完整**：`vite-plugin-pwa@1.3.0`（`stepby-vue/package.json:99`），manifest 完整（standalone/portrait/SVG icon）、workbox 预缓存（上限 20MB）+ API NetworkFirst（仅 GET）+ 敏感路径 denylist（`vite/plugins/pwa.ts:12-83`），构建已接入（`vite/plugins/index.ts:10,21`），SW 已注册（`src/main.ts:173-174`）——**"可安装的移动 Web 应用"这个交付物其实已经存在**。
- 移动端档位覆盖远超报告描述：全站布局壳三档判定（<768/768-991/≥992，`layout/index.vue:225-253`）、MobileTabBar 底部导航（`MobileTabBar/index.vue`）、全站表格卡片化运行时增强（`useMobileTableCards.ts`，App.vue:61 零页面改动覆盖所有 el-table）、侧边栏 off-canvas、触控目标自动升 large（`App.vue:37-41`）。
- 真实缺口（文档自证）：`useMobileFilter` 筛选收纳**未落地**（MOBILE-UX-GUIDELINES.md:54-58，grep 确认不存在）；真机验收仅 3 页有结论（`U3-mobile-check-2026-08-21.md:48-64`），monitor/*/menu 树表未验证（:95-97）；TabBar 模块自定义未做。

### 原方案评估
"P3a 自适应打分全覆盖 → P3b 小程序"的路线本身没错，但**对现状的缺口描述已过时**——按报告立项会从零谈起，实际是从 80 分谈起。且 P3b 小程序（Uniapp 或微信原生）是**引入全新端**（新工程、新 UI、双端维护），与项目"单前端仓库 + PWA 可安装"的形态对比，性价比要重估。

### 更优解（改题）
1. **G-15 重定义为"PWA 质量补完"**，收三件套：`useMobileFilter` 落地（P1 列表页筛选收纳，样板可从 user 页起步）；补齐未验证页面真机验收（按 U3 文档遗留清单跑三视口）；TabBar 自定义项按需。**PWA 相对小程序的差异化卖点写进 README**：离线可用、零商店审核、桌面+移动同码——这是开源项目传播面的加分项。
2. **小程序降级为"按需立项"**：仅当出现明确的租户/商业化诉求（微信生态触达）再开独立方案文档，且优先评估"PWA 串联企业微信内置浏览器"这条不用新端的路。

### 重定级
P3a 改题后是**收散点级小活**；P3b 移出常规排期。

---

## 8. G-16 消息模板管理 —— 报告过时：已实现 90%，只剩 3 处硬编码调用点迁移

### 代码事实（与报告"通知内容为即时编写"直接矛盾）
- `sys_msg_template` 表已存在且字段完备：template_code 唯一、channel_code、subject/content 均支持 `{{var}}`（`entity/sys_msg_template.rs:26-60`）。
- 渲染、发送、重试全链路已有：`render_template`（`sys_msg_service.rs:66-81`，含单测）→ `dispatch` 按渠道（email 真发/sms 占位/site 留痕，:944-987）→ `sys_msg_send_log` 带重试字段（`entity/sys_msg_send_log.rs:26-63`）→ 定时重试任务（`scheduler/mod.rs:491-548`，本批已补 ClusterLock）。
- **前端管理页三件套已存在**：`stepby-vue/src/views/system/message/{channel,template,log}/`。
- 已走模板的业务调用点：告警（`sys_alert_service.rs:492-555`，参数化）、审批流（`sys_flow_service.rs:1931-1944`，固定模板编码）。

### 原方案评估
报告方案（"建表 + minijinja 渲染 + 与 G-07 共用渲染层"）**主体已成事实**，剩下的不是"建能力"而是"补一致性"：

### 更优解（收尾清单，3 处）
1. **公告邮件硬编码 HTML 迁移**：`sys_notice_service.rs:424-439` 内联 HTML + 硬编码主题前缀 → 迁到 sys_msg_template（`notice_email` 模板，seed 兜底）。
2. **报表订阅站内信硬编码迁移**：`sys_report_service.rs:1104-1129` 直接 insert send_log 且 template_code 为运行时拼接（`report_push_{report_code}`）→ 改走模板 + `dispatch` 统一路径（顺带获得重试能力，现状直插 status="0" 绕过了重试链）。
3. **渲染引擎不引 minijinja**：现手写 `{{var}}` 替换已有单测，能力面（变量替换 + 缺变量空串）与模板需求吻合；引模板引擎是为"控制流模板"（if/for）付费，而消息模板场景不需要控制流——**保持轻依赖姿态，手写实现加注释说明"有意不引引擎"防后人重复立项**。若未来确需循环渲染（如列表类消息），届时再评估 tera（已在依赖树里，仅 gen 用）复用。

### 重定级
**改判"已达成 + 收尾散点"**——3 处迁移 + audit 报告勘误，半天级。

---

## 9. 横向发现：audit 报告存在系统性漂移，建议先校准再立项

本次核查发现 `audit-oss-benchmark-2026-10-05.md` 至少 3 处缺口描述落后于代码现状：

| 项 | 报告描述 | 实际 |
|---|---|---|
| G-16 | "通知内容为即时编写"（模板管理缺失） | sys_msg_template + 前端三页 + 渲染/重试链路全在 |
| G-12 | "无管理页面"、池指标暗示缺失 | 池指标已在 /monitor/server，前端只差卡片 |
| G-15 | "无独立移动端交付物" | PWA 已完整可安装 |

**建议**：下一批动工前，对 audit 报告做一次"报告-代码漂移校准"（逐项勾验 L321-333 优先级表的现状列），避免按过时缺口排期——本次 P3 八项深审即是该表 P3 部分的校准产出。

## 10. 建议的下一批执行顺序（更新版）

| 批次 | 项 | 说明 |
|---|---|---|
| 小项批（半天~1 天） | G-16 收尾、G-12 收尾、G-13a、G-09 | 四项均为"半成品收口"，互相无依赖 |
| 中项批 | G-11 第一档（凭据动态化）、G-14-1（enc3 密钥轮换） | 复用现成范式，各自独立 |
| 按需项 | G-10 分片上传、G-11 第二档（ArcSwap）、G-13b（OTLP）、G-14 通用层+国密、G-15a PWA 补完、G-15b 小程序 | 触发条件见各节 |
