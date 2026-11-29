# 质量批次 b399（2026-11-29）

## 一、扫描结论（6 个角度收敛，立案 1 项）

| 角度 | 结论 |
|---|---|
| 备份文件轮转 | ✅ `cleanup_excess_backups` 复用 `delete_backups`（canonicalize 校验 + spawn_blocking 异步删文件，文件+记录同删） |
| 分片上传孤儿文件 | ✅ `cleanup_chunk_dir` + 调度清理轮（chunk_cleanup_round_lock 分布式锁 + TTL+600s 余量防误删）已有 |
| 管理端清空按钮确认防护 | ✅ 全部清空/清空类按钮 i18n confirm 文案齐备（webhook/msg/job/oper/logininfor/frontendError） |
| web_hook_log create_time 索引 | ✅ `idx_web_hook_log_created` 迁移已建——保留期 DELETE 走索引。**大表首次清理的长事务窗口定性不立案**：低峰窗口（03:00 + 启动补跑）+ busy_timeout 5s + 幂等补跑 + 存量积压是一次性事件，与既有六类子清理同形态运行多轮；分批化引入"部分成功"失败语义，复杂度高于收益 |
| **webhook 出站投递 SSRF 面** | ❌ **立案 b399-1** |
| ACME/events/SMS/IM/http-debug 同族 | ✅ 见 §三横向检索 |

## 二、b399-1：webhook 投递期 DNS 守卫（封 rebinding TOCTOU）

**立案事实**：`deliver_body`（deliver/失败重试/手动测试发送的唯一出站通道，b345 收口）把 `hook.target_url` 直接交给 reqwest——SSRF 双层校验（`validate_target_url`）只在**配置时**跑一次。本表是全仓唯一的**租户可配置**出站面：租户管理员可在配置通过后把域名重新指向回环/内网/元数据地址（DNS rebinding TOCTOU），投递期响应体还截断存库、推送记录页**租户可见** ⇒ 完整 SSRF 读原语。同族对照：SMS/IM provider（`every_gateway_send_path_guarded_its_url` 形状锁强制发送时过 `guard_gateway_url`）、ACME/events 推送（b144 同口径）、http-debug（每跳静态+DNS）全部有**发送时**守卫——webhook 之所以漏网，是 b144 派生采集面按 `build_delivery_client(` 定义族，而 webhook 用 `build_with`（Policy::none）+ `execute(req)`，两把刀口（构造点、`.send()`）都扫不到它。

**设计**（两案比较）：
- 方案 A（采纳）：`deliver_body` 内、构造请求**之前**加投递期守卫——域名走 `ssrf::validate_host_resolution`（**webhook 严格档** = 与配置时同一函数，`is_blocked_ip` 含回环/私网/链路本地/元数据全段，口径单一不另开判据）；**IP 字面量跳过解析检查**——配置时静态层已按 `is_blocked_ip` 拒绝，字面量不存在"重新解析"，rebinding 只能经域名发生（与 `guard_gateway_url` 对字面量的既有口径一致；本机回环 listener 测试与自托管内网部署也因此照常可用）。拦截落"传输失败"终态（与构建失败同桶，b191：不得提前 return 卡"进行中"），error_msg 点名"SSRF 守卫"——**被拦的尝试本身是安全审计事实，必须留痕可见而非静默跳过**。
- 方案 B（否决）：复用 SMS 族的 `guard_gateway_url`（宽松档，只拦链路本地/元数据）。否决理由：宽松档允许私网/回环，为"自托管网关合法形态"而设——webhook 是租户可配面，配置时判据就是严格档，投递时放宽等于开"配置时拒、投递时放"的口径分裂。URL 解析失败的行交还既有构建失败路径（b191 语义更准，发不出去的 URL 没有 rebinding 面）。

**残余面（如实登记）**：守卫解析与 reqwest 连接解析是两次独立解析，毫秒级窗口仍存在（与 SMS/IM/ACME 族同一残面）；彻底消除需连接级 IP 钉扎（reqwest 自定义 resolver），改动面与收益不成比例，同族先例均接受此窗口。

## 三、同类横向检索（铁律三）

| 维度 | 检索键 | 判定 |
|---|---|---|
| 同判据（配置 URL 出站面的发送时 DNS 守卫） | 全部"配置/租户供给 URL → reqwest"面 | SMS provider ✅ / IM robot ✅（形状锁）/ ACME ✅（宽松档，平台级+内网接收端合法）/ events outbox ✅（同 ACME 口径，settings.rs:776-789）/ http-debug ✅（:162 静态 + :340 每跳 + :413 DNS）/ SSO logo ✅ / upload_scan ✅ / AI base_url ✅（平台级配置非租户面，更新时双层校验，config_service.rs:187-198——风险面不同不改）/ **webhook deliver_body ❌ 本轮补** |
| 同入口（webhook 出站通道） | deliver/retry/test 三条链路 | 汇于 `deliver_body` 唯一通道（b345）→ 守卫单点收口，三条链路同时被覆盖 ✅ |
| 同渲染分支（拦截原因可见性） | 推送记录页 error_msg 列 | 前端零改动，拦截原因经既有 error_msg 渲染可见 ✅ |
| 共享工具调用方 | `validate_host_resolution` 全部调用方 | 既有 2 处（webhook 配置时 :741、http-debug :413）签名语义不变，新增 deliver_body 投递时调用 ✅；`guard_gateway_url` 调用方零改动 ✅ |

**b144 教训的镜像入档**：派生采集面（`build_delivery_client(` / `.send()`）定义了"投递族"的边界——不在族内的出站面（webhook 的 `build_with`+`execute`）不受锁约束。**"同族"的边界必须按威胁模型（配置 URL 交给出站 HTTP）划，不能按实现形状（构造点函数名）划。**

## 四、验证结果（变化面）

| 项 | 结果 |
|---|---|
| 行为测试：`.invalid` 域名（RFC 2606，NXDOMAIN/离线同判 fail-closed）端到端 | deliver 返回 ok=false + error 点名"SSRF 守卫"；日志行 status=1 + 拦截原因落库 |
| 形状锁 `b399_delivery_dns_guard_stays_on_the_send_path` | deliver_body 段内守卫在 `.post(` 之前 + `Host::Ipv4/Ipv6` 字面量跳过分支在位 + 拦截文案点名（行序断言，删守卫/挪后即红） |
| 既有三测试（本机 listener 成功/127.0.0.1:1 不可达/含空格构建失败） | 不受影响：IP 字面量跳过解析；解析失败交还构建失败路径 |
| 变异 | 守卫块短路成 `None`（语法完整、脚本内断言删净）→ 形状锁精确红（"发送路径必须先过投递期 DNS 守卫"），还原复绿 4/4 |
| clippy --lib --all-features | 0 警告 0 错误 |
| `deliver web_hook` 过滤族 | **50/50**（既有 3 投递测试 + retry 集成族 + b398 保留期回归全过） |

## 五、遗留与边界（当轮闭环声明）

- 无挂账。投递期守卫对存量数据的影响：**含私网/回环 URL 的存量 hook 行只可能早于 SSRF 配置校验落地**（此后的配置写不进去），这些行投递时会得到点名守卫的可见失败，管理员改指公网域名即恢复——这正是把存量暴露面收口的行为，非回归。
- 重试链路（`retry_logs`）与手动测试发送经同一 `deliver_body`，守卫自动覆盖，无第二通道。
