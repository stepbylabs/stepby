# 质量批次 b523 — SSRF IPv6 字面量解析、特殊地址段、重定向协议降级与空解析结果

- 日期：2026-12-16
- 起点：根 `c27143b8` / 前端 `5e61ae7b` / 后端 `f738e55c`（三仓 clean）
- 性质：SSRF 动态校验把带方括号的 IPv6 字面量交给系统解析器导致公网 IPv6 被误拒；网关守卫同样把 IPv6 字面量误送 DNS；重定向判据允许 `https→http` 降级与非 http(s) 协议；特殊 IPv6 转换段未纳入阻断表；链路本地掩码写错把组播误判为链路本地

## 1. 扫描取证

本轮聚焦 `stepby-axum/src/common/ssrf.rs` 及其全部调用方（HTTP 调试器、WebHook、AI 配置、上传配置、上传扫描、SSO Logo、投递网关），核对“主机字面量分流是否与 `url::Url` 的 `Host` 枚举同口径”“重定向是否只允许安全方向”“IPv6 特殊用途段是否覆盖转换机制”“DNS 空答案是否 fail-closed”：

| 扫描面 | 结果 | 判定 |
| ---------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------ | ------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `ssrf.rs::validate_host_resolution` 与各调用方传入的 `url.host_str()` | `host_str()` 对 IPv6 返回带方括号文本，函数直接交给 `tokio::net::lookup_host`；公网 IPv6 字面量解析失败被拒，IP 字面量规则与域名解析规则混用 | 合法公网 IPv6 的 WebHook、HTTP 调试器、AI base_url、上传配置、上传扫描、SSO Logo 等全部被误拒；环回/映射地址虽被拒但判定路径错误 |
| `ssrf.rs::guard_gateway_url` | 静态层放行后仍执行 `host_str().parse::<IpAddr>()`，IPv6 带方括号解析失败，继续走 DNS | 自托管 `http://[::1]:9000/hook` 等 IPv6 网关被误拒，与静态层测试“内网 IPv6 放行”口径冲突 |
| `ssrf.rs::validate_host_resolution` DNS 分支 | 遍历解析结果但未检查结果是否为空集 | 解析器返回空迭代时函数返回 Ok，属于 fail-closed 缺口 |
| `ssrf.rs::may_follow_redirect` | 只比主机与目标字面量，未校验协议方向 | `https→http` 降级会把鉴权头与 webhook 凭据发往明文链路；非 http(s) 目标也未在纯函数层拒绝 |
| `ssrf.rs::is_blocked_ipv6` | 阻断表缺少 `::/96` IPv4-compatible、`64:ff9b::/96` 与 `64:ff9b:1::/48` NAT64、`100::/64`、`2001::/32` Teredo、`2002::/16` 6to4 | 这些地址可把内网 IPv4 编码成 IPv6 字面量，形成 SSRF 绕过通道 |
| `ssrf.rs::is_never_gateway_ip` | 链路本地掩码写成 `0xfe_c0` 而非 `/10` 的 `0xffc0` | `ff80::/10` 组播被误判为链路本地；链路本地本身未漏，但判据边界错误 |
| `stepby-vue/src/utils/*`、后端其它 `common`/`utils` 候选复核 | 抽查 `requestAbort`、`saveBlob`、`saveHttpBlob`、`retryAfter`、`errorHub`、`sessionToken`、`tableColumnPersist`、`validate`、`userPrefs` 等有注释与测试覆盖 | 未确认同等确定缺陷，本轮不改 |

## 2. 缺陷取证

- IPv6 字面量：`validate_url` 已注释说明 `host_str()` 对 IPv6 返回 `"[::1]"` 并改用 `parsed.host()` 避免绕过；但动态层仍把同一 `host_str()` 交给 `lookup_host`。`sys_http_debug_service::validate_dns`、`sys_web_hook_service::validate_target_url`、`ai::config_service`、`upload_config_service`、`upload_scan`、`sso_service` 均沿用该参数，公网 IPv6 字面量在静态层被放行后于 DNS 层失败，功能不可用；`guard_gateway_url` 另有直接 `parse::<IpAddr>()` 的同源错误。
- DNS 空结果：`validate_host_resolution` 只对 `lookup_host` 的 Err 做拦截，空的 `addrs` 迭代直接返回 Ok；`guard_gateway_url` 已有空集拒绝分支，两者判据不一致。
- 重定向降级：`may_follow_redirect` 文档明确只允许 `http→https` 升级与换端口，但实现只检查 `base.host_str() == target.host_str()` 以及目标是否永不可用 IP。`https://gw` 返回 `Location: http://gw/...` 时主机相同，reqwest 会继续跟随并把自定义鉴权头发到明文端口；非 http(s) 目标也缺少纯函数层拒绝。
- 特殊 IPv6 段：`is_blocked_ipv6` 只覆盖未指定/环回/映射/ULA/链路本地/文档/组播。NAT64 知名前缀 `64:ff9b::/96` 可直接写 `64:ff9b::7f00:1` 对应 `127.0.0.1`，在启用 NAT64 的宿主机上由协议转换访问内网；Teredo、6to4、IPv4-compatible 与丢弃段同属非正常公网目标，应整体拒绝。
- 掩码错误：链路本地是 `fe80::/10`，16 位掩码应为 `0xffc0`。`0xfec0` 只固定高 7 位与低字节高 2 位，额外匹配 `ff80::/10` 组播段，导致 `is_never_gateway_ip("ff80::1")` 错误返回 true。

## 3. 方案比较

| 方案 | 做法 | 结论 |
| -------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------ | ------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| A. 动态层先识别 IP 字面量，含方括号 IPv6 直接按 `is_blocked_ip` 判定 | `validate_host_resolution` 去除一层方括号后尝试 `parse::<IpAddr>()`，成功则直接判定阻断或放行；域名才走 `lookup_host` 且空结果拒绝 | **采用**：同时修复全部 6 个调用方，公网 IPv6 不再误送 DNS，环回/映射/新增特殊段仍被拒；不改变函数签名 |
| B. 在各调用方分别改用 `url.host()` 枚举后再决定是否传 DNS | 每个调用点各写一份分流 | 不采用：调用点分散在 AI、上传、WebHook、调试器、扫描与 SSO，重复形状迟早漂移；共享函数收口才是单一事实源 |
| C. 只把方括号剥掉后继续 DNS 查询 | 不短路 IP 字面量 | 不采用：对字面量做系统解析没有意义，还会受平台解析器差异影响 |
| D. `guard_gateway_url` 改用 `parsed.host()` 枚举分流 | `Host::Ipv4` 与 `Host::Ipv6` 静态层已判，直接返回 Ok；仅 `Host::Domain` 进入 DNS 查询 | **采用**：与 `validate_url`、`may_follow_redirect` 的既有 `Host` 枚举口径统一，IPv6 网关恢复可用 |
| E. 重定向限制协议方向并收紧协议白名单 | 双方 scheme 必须在 `ALLOWED_SCHEMES`；`https` 起点只允许 `https` 目标；保留 `http→https` 与换端口 | **采用**：保留自托管网关升级形态，封死明文降级与协议切换外流 |
| F. 一律禁止 http 起点重定向或一律要求 origin 完全相同 | 只允许完全同 origin | 不采用：会砍掉 `http→https` 升级与 TLS 端口切换这两类合法自托管形态 |
| G. 在 `is_blocked_ipv6` 增加特殊转换段并整体阻断 | 增加 `::/96`、`64:ff9b::/96`、`64:ff9b:1::/48`、`100::/64`、`2001::/32`、`2002::/16` | **采用**：这些段不是正常公网单播目标，整体拒绝比逆向解出内嵌 IPv4 后逐段比较更简单且无遗漏 |
| H. 仅对 NAT64 前缀解出末 32 位再套 `is_blocked_ipv4` | 只拦截内嵌私网 IPv4 | 不采用：本地使用前缀与隧道布局并非统一 `/96`，且这些段本身不应作为调试/投递目标 |
| I. 修正链路本地掩码为 `0xffc0` | 与 `is_blocked_ipv6` 使用同一 `/10` 掩码 | **采用**：消除 `ff80::/10` 组播误判，边界与 RFC 4291 一致 |

## 4. 落地

### F1 后端 `common/ssrf.rs` IPv6 字面量与 DNS 空结果收口

- `validate_host_resolution` 先剥除一层 `[` `]` 并尝试解析为 `IpAddr`：命中 `is_blocked_ip` 返回拦截错误，否则直接 Ok，不再把字面量交给系统解析器；域名分支收集全部地址后，空集合返回 fail-closed 错误，再交给新增纯函数 `first_blocked_ip` 判定。
- `guard_gateway_url` 改用 `parsed.host()` 枚举分流：`Host::Domain` 才取域名执行 `lookup_host`，`Host::Ipv4` 与 `Host::Ipv6` 直接放行（静态层已完成 `is_never_gateway_ip` 校验）。
- 测试新增：`validate_host_resolution` 对 `[2606:4700:4700::1111]` 直接 Ok、对 `[::1]` 与 `[::ffff:127.0.0.1]` 返回 Err；`guard_gateway_url` 对 `http://[::1]:9000/hook` 与公网 IPv6 字面量 Ok、对 `[::ffff:169.254.169.254]` Err；`first_blocked_ip` 混合结果、全干净与空集合三类纯函数断言。

### F2 后端 `common/ssrf.rs` 重定向协议方向收紧

- `may_follow_redirect` 在主机比较前增加：base 与 target 的 scheme 必须都在 `ALLOWED_SCHEMES`；base 为 `https` 时 target 必须仍为 `https`。保留 `http→https`、同协议换端口与同主机 query 变化。
- 同步更新 `ssrf.rs` 模块文档与 `common/outbound_client.rs` 投递客户端注释，明确禁止 `https→http` 降级。
- 测试新增 `https→http` 降级、`https→ftp`、`http→ftp` 三类必须停止的断言；既有跨主机、元数据同主机、IPv6 元数据与 `http→https` 放行断言保留。

### F3 后端 `common/ssrf.rs` 特殊 IPv6 段与链路本地掩码

- `is_blocked_ipv6` 增加 `::/96`、NAT64 知名前缀 `64:ff9b::/96`、NAT64 本地使用前缀 `64:ff9b:1::/48`、`100::/64`、`2001::/32` Teredo、`2002::/16` 6to4 的阻断；保留既有未指定、环回、映射、ULA、链路本地、文档与组播判定。
- `is_never_gateway_ip` 的 IPv6 链路本地掩码由 `0xfe_c0` 修正为 `0xffc0`，并补 `ff80::1` 不得被误判为链路本地的反证。
- 测试新增 `::7f00:1`、`::a00:1`、`64:ff9b::7f00:1`、`64:ff9b:1::1`、`100::1`、`2001::1`、`2002:7f00:1::` 命中，以及公网 `2001:4860:4860::8888`、`2606:4700:4700::1111` 仍放行。

### F4 后端 `utils/ip_location.rs` 测试辅助函数死代码警告清理

- 文档门禁编译期发现 `is_private_ip` 仅被单元测试使用（生产 `locate` 已先解析并调用 `is_private_addr`），触发 Rust `dead_code` 警告；为该测试辅助函数补充 `#[cfg(test)]` 与说明注释，非测试构建不再产生死代码，单测仍覆盖字符串归一完整口径。
- `cargo check --lib` 与 `cargo test --lib utils::ip_location::tests` 均无 warning/error，7 tests passed。

### F5 判据与验证口径

- 后端 10 组变化面与直接调用方定向过滤共 **123 tests passed**（ssrf 19、outbound_client 17、fuzz_invariants 4、sys_http_debug_service 8、upload_scan 4、sys_web_hook_service 28、ai::config_service 1、upload_config_service 7、sso_service 28、ip_location 7）；`cargo fmt -- --check` PASS；`cargo check --lib` 无 warning/error。
- 本轮未改前端；整仓全量测试按“每十轮一次”约定本轮未跑，仅覆盖变化与直接影响面。

## 5. 验证

| 命令 | 结果 |
| --------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------- |
| 后端 `cargo fmt -- --check` | PASS |
| 后端 `cargo test --lib common::ssrf::tests` | **19 tests passed**（新增 IPv6 字面量、特殊段、重定向协议方向、掩码反证与空集合纯函数用例） |
| 后端 `cargo test --lib common::outbound_client::tests` | **17 tests passed**（投递重定向与出站构造族既有判据） |
| 后端 `cargo test --lib common::fuzz_invariants` | **4 tests passed**（SSRF 静态校验不变量） |
| 后端 `cargo test --lib common::upload_scan::tests` | **4 tests passed** |
| 后端 `cargo test --lib service::sys_http_debug_service::tests` | **8 tests passed** |
| 后端 `cargo test --lib service::sys_web_hook_service::tests` | **28 tests passed** |
| 后端 `cargo test --lib ai::config_service::tests` | **1 test passed** |
| 后端 `cargo test --lib service::upload_config_service::tests` | **7 tests passed** |
| 后端 `cargo test --lib service::sso_service::tests` | **28 tests passed** |
| 后端 `cargo test --lib utils::ip_location::tests` | **7 tests passed**（测试辅助函数 `cfg(test)` 后仍覆盖文本入参私有地址判定） |
| 后端 `cargo check --lib` | PASS；0 warning / 0 error（原 `is_private_ip` 死代码警告已消除） |
| 后端测试日志 `_b523_backend_ssrf.log`、`_b523_backend_outbound.log`、`_b523_backend_fuzz.log` 等 | 未见 warning 或 error |
| 文档门禁 | 写文档后执行 `python scripts\run-gates.py --only doc` 与 11 把手工文档守卫，结果见 §8 |
| 全量测试 | 按“每十轮一次”约定本轮仅跑变化面与影响面，未跑全量 |

## 6. 同类横向检索

| 维度 | 检索键 | 命中与判定 |
| -------------------- | ---------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| IPv6 字面量分流 | `host_str()`、`Host::Ipv6`、`validate_host_resolution` | `validate_host_resolution` 收口后，AI 配置、上传配置、上传扫描、WebHook 配置与投递期、HTTP 调试器、SSO Logo 六个调用方自动获得一致行为；`sys_web_hook_service::deliver_body` 已显式跳过字面量，无需改；`guard_gateway_url` 单独修复 |
| 重定向判据 | `may_follow_redirect`、`should_follow_delivery_redirect`、`Policy::custom` | 重定向策略唯一纯函数为 `may_follow_redirect`；`outbound_client::delivery_redirect` 与 `should_follow_delivery_redirect` 均委托给它；HTTP 调试器每跳另走 `validate_url` 与 DNS 校验，已受同一协议白名单约束；无第二份实现 |
| IPv6 阻断表 | `is_blocked_ipv6`、`is_blocked_ip`、`to_ipv4_mapped` | 共用阻断入口为 `is_blocked_ip`；`is_blocked_ipv6` 是唯一 IPv6 阻断表；`is_never_gateway_ip` 走宽松档并只修掩码，保持“内网放行、元数据永拒”设计；两把尺分工测试通过 |
| DNS 解析结果 | `guard_gateway_url`、`validate_host_resolution`、`first_blocked_ip`、`first_never_gateway_ip` | 两处 DNS 守卫均对空结果 fail-closed；`guard_gateway_url` 保持 `first_never_gateway_ip` 宽松判据，动态调试/投递守卫使用 `first_blocked_ip` 严格判据 |
| 前端候选复核 | `saveHttpBlob`、`retryAfter`、`errorHub`、`tableColumnPersist` | 抽查未确认与本轮同等级确定缺陷；`retryAfter` 测试锁定上限钳制行为，本次不改实现；前端零改动，无 lint-staged 备份与构建变化 |

## 7. 已知边界

- `validate_host_resolution` 对 IP 字面量直接短路后不再调用系统解析器；域名仍会解析全部 A/AAAA 并要求全部不在阻断段，解析与连接之间的 DNS rebinding 窗口与既有边界一致。
- `guard_gateway_url` 的 IPv6 字面量放行范围仍由 `is_never_gateway_ip` 决定：`::1` 等自托管环回合法，`fe80::/10`、`::`、`::ffff:169.254.*` 仍拒。
- 重定向现在禁止 `https→http` 降级与非 http(s) 协议；依赖明文降级的非标准网关会停止跟随并得到可见的 3xx 投递失败，这是预期的安全收紧。
- `is_blocked_ipv6` 整体拒绝 NAT64、Teredo、6to4、IPv4-compatible 与丢弃段；在纯 IPv6 网络依赖 NAT64 访问公网 IPv4 的调试器目标会被拒，符合本模块“只允许正常公网目标”的安全取向。
- 按约定本轮不跑全量测试套件；前端无改动，未重复执行前端构建与性能预算。

## 8. 提交、悬挂提交与 graphify

- 后端提交：`9acb837d9522c95a0c89fffae093639c7b750191` `fix(backend,b523): harden SSRF IPv6 literals, redirect scheme and special ranges`（2 文件，+170/−44）；补充提交 `37a67c7fb90ffd36d705083550fc8c7ca2594c75` `fix(backend,b523): mark test-only IP helper cfg(test) to clear dead-code warning`（1 文件，+4）；后端最终树 `169b69bfbb8c8005e9db9be248853c3c0a05e3d7`。
- 前端提交：本轮前端零改动，沿用起点 `5e61ae7b96e49d553dbb5334b44f65586cc8dca5`，未触发 lint-staged 备份，无新增悬挂。
- 文档门禁：写文档后首次与补 F4 后复跑 `python scripts\run-gates.py --only doc` 均 **7 把全 PASS**；复跑耗时 docgate 57.0s、dupdoc 0.6s、docdeltasynth 7.5s、docdelta 0.5s、metricsdoc 0.5s、docnumsynth 1.6s、docnum 0.3s，共 68s，docgate 输出已无任何 warning；11 把手工文档守卫（md_table_guard、doc_heading_guard、doc_entry_glue_scan --gate、doc_dup_guard --gate、md_surface --consistency、doc_delta_guard、doc_baseline_check --gate、n_claim_check、doc_num_guard、n_ref_check --gate、eol_discipline）全部 **EXIT=0**；回填本段后复跑仍全绿。
- 根仓文档首次提交：`63474b0e5df5fe49ba09977e25390a3569f7fdbd` `fix(b523): harden SSRF IPv6/redirect guard and document batch`（本台账 + `CHANGELOG.md` + 后端子模块指针 `37a67c7f`，3 文件 +144/−1，树 `bb7bbfd1b40e1162048f5b5fc2864d1116f8d7b0`）；本段实测值回填后再做一次根仓文档提交。
- graphify：根仓首次提交后执行 `graphify update .`，增量重提取 **16/2713** 个扫描文件（AST 缓存 0/50），重建 **44901 nodes / 94294 edges / 1705 communities**（b522 为 44878 / 94267 / 1641）；428 个已保存标签，242 个社区按 hub 重命名；warning 为 55 个无受支持扩展名文件跳过、2 个 `.sql` 缺 `tree_sitter_sql`；`graphify-out/graph.json` **49,971,912 bytes**，产物被 `.gitignore` 忽略，不入库。
- 只读悬挂审计：`python scripts\dangling_audit.py` 在提交后复核，输出根仓 **11**、前端 **26**、后端 **4**，合计 **41 枚**；归档引用 `refs/archive/lint-staged-backups` 逐枚覆盖 archived 段登记的 **345 枚**；baseline 已存在且无新增不可达提交，无需 `--update-baseline`，审计绿灯。

## 9. 文件清单

- 修改：`stepby-axum/src/common/ssrf.rs`
- 修改：`stepby-axum/src/common/outbound_client.rs`
- 修改：`stepby-axum/src/utils/ip_location.rs`
- 新增：`docs/optimization/quality-batch-523-2026-12-16.md`
- 修改：`CHANGELOG.md`