# 质量优化台账 b243（2026-11-22）

## 1 起点与基线

- 起点：根仓 `f08f6a1` / stepby-axum `f278a3c` / stepby-vue `9374f0a`，三仓 tracked 干净、无 stash、gitlink 逐字符一致、悬挂审计无新增（18 枚已登记：vue 17 枚归档 + 根仓 1 枚 amend 悬挂）。
- 本轮性质：第 16 个质量轮（变化面轮，全量断面仍 b237）+ 主审亲自全码扫描与三路深审。三路深审后台 agent 因网络不可达（502 ENETUNREACH）无产出（前端/后端两枚跑满 4 分钟无结果，主审主动取消避免悬挂进程）；未伪造其内容，主审亲自逐路深审。
- 基线门禁：`_b243_baseline.log` 18 把（vitest/vuetsc/eslint/dialect/pgscan/pcdisc/cfgstruct/linkaudit/tenant/rusthyg/dangaudit/docnum + selftest）**PASS 18 / FAIL 0 / UNRUN 0**。全量 libtest 按约定不跑（本轮变化面轮）。clippy `-D warnings` 起点与终点均全绿。
- 立项：1 项（后端 P2，防御性加固，单一事实源 + 值级可证伪测试）。

## 2 复核方法（深审候选一律回码坐实）

主审亲自扫描方向逐条回码判定，均无坐实的新缺陷：
- 前端 401 队列（`request.ts`）：60s 超时兜底 + 按项挂 traceId + flush 幂等，正确。
- 前端比率/百分比：`observability/index.vue` hitRate 有 `total<=0` 保护、后端 `eval_fail_rate` 有零总专项测试。
- 后端 `unwrap_or_default` 折叠：`sys_config_service:630` 是"行已存在、列可为 NULL ⇒ 展示空串"的合理降级；其余命中为有注释的有意降级或测试夹具。
- 后端字符串动态切片：全部为扫描工具/测试辅助（ASCII 边界/`char_indices`/`find`），b241 已坐实 OAuth 是唯一运行时用户数据切片并已修。
- 前端空 catch：均有 DEV warn / 错误态 / 同步闸降级，无吞错。
- 后端租户隔离/TENANT_FILTER_MATRIX、响应缓存 `tenant_scope_of` 三态（None vs Some(0)）、`held_lock` RAII 释放：成熟、有形状锁。
- `i18n` key 覆盖：已有 `every_i18n_key_literal_resolves_in_all_locales` 常驻锁（`i18n_key_shape` 排除测试夹具），无需重复立门禁。
- `sys_flow_service:3759` 的 `unwrap_or(false)`、`sys_oper_log_service` 的 fail_rate：均为测试夹具（判据活性反向对照/零除测试），非生产缺陷。
- 门禁"邻近窗口豁免"族（b241 pgscan S3 / b242 dialect 已修）：系统复扫全部固定窗切片命中——`doc_heading_guard:227` 是单行内归属提示词判定（非跨块）、其余均为日志/报告文本截断，语义不同无同族漏网。

## 3 逐项落地与四维度横查

### B1（后端 P2，防御性加固）响应缓存键缺 query 维度——未来带参端点会跨请求串数据

**缺陷（结构性开口，无当前受害者）**：`response_cache_middleware` 的键为 `format!("{} {}#tid={}", method, path, tid)`，只含 path 不含 query string。当前白名单唯一端点 `/system/dict/type/optionselect` 无查询参数、内容与用户无关，故**当前无真实受害者**；但键构造"不含 query"是一个结构性开口——未来任何带参 GET 端点被加进白名单，`pageNum=1` 与 `pageNum=2` 的响应会共用同一 key 串数据（b241/b242 门禁"结构锁"同族：判据必须在结构上成立，不靠"当前恰好无参"的偶然）。

**为何此次立项（与 b238 G1"无真实受害者不立项"判例的区别）**：b238 G1 的修法放宽/收紧都会误伤合法场景（真语料形态各异）；本项是把 query 纳入键，空 query 退化为旧形状、逐字符兼容当前白名单端点，不误伤任何场景，是纯增量加固。

**修法（更优方案：单一事实源 + 值级可证伪）**：
1. 在 `req` 被 `next.run(req)` move **之前**取 `req.uri().query().unwrap_or("").to_string()`。
2. 抽取纯函数 `cache_key(method, path, query, tid)` 为键构造的**单一事实源**：空 query → `METHOD path#tid=N`（与旧形状逐字符相同，完全兼容），非空 → `METHOD path?query#tid=N`。
3. 中间件改为调用 `cache_key(&method, &path, &query, tid)`（不再内联 format）。
4. 两把新锁：`cache_key_includes_query_before_req_is_moved`（形状锁：query 取值排在 move 之前 + 键委托单一事实源且传 query）、`cache_key_separates_query_tenant_and_method`（值级：不同 query 不同键、空 query 与旧形状逐字符相同、租户/方法维度仍隔离）。

**四维度横查**：
- ①同一判据（缓存键构造）：全仓 `let key = format!` / `fn ...cache_key` 命中逐点判定——`sys_config`/`sys_dict` 的键含 `tid`+业务键（服务端按业务键读，键即业务标识本身，不需要 query）、`idempotency` 的键是客户端幂等键（header）、`sys_rate_limit` 按路由全局限流（设计如此）、`auth_service` 会话键按 user/token、`sso_service` at_key 按令牌——语义均不同，无同族漏网；`op_recording`/`s3` 的 `uri().query()` 各自用于操作录制签名/请求签名，与缓存键无关。
- ②同一入口：响应缓存键构造只有 `cache_key` 一处（形状锁钉住中间件必须委托它）。
- ③同一渲染分支：无 UI 分支（后端中间件）。
- ④共享工具全部调用方：`masked_body_source`（形状锁只读源码掩码，不改原文）其它调用方、`function_body` 辅助不受影响；response_cache 全部 13 个单测（含既有 11 个）已跑全绿；集成测试 `integration_tests/response_cache.rs` 只做 HTTP 行为断言、不依赖键字符串，空 query 键不变 ⇒ 行为等价。

**变异实证**：`cache_key_separates_query_tenant_and_method` 直接断言不同 query 出不同键（旧实现两键相等 ⇒ 该断言当场红）且空 query 与旧形状逐字符相同（证明兼容性）；形状锁 `cache_key_includes_query_before_req_is_moved` 若删掉 query 取值或键不委托 `cache_key` 即红。`missing_claims_bails_out...` 既有形状锁的三条腿（Claims 唯一读点/无当 0 折叠/早退先于 key）在重构后仍全绿，证明租户隔离判据未被削弱。

## 4 挂账与证伪

- 三路深审 agent 网络失败（502 ENETUNREACH），无报告产出；主审亲自逐路深审覆盖，所有候选均回码判定为已修复/有意设计/测试夹具，本轮仅 B1 立项。
- 长期挂账维持：Pagination 双请求、password 策略、AK 签名不含 query、配置 clamp、并发写唯一约束、租户配置兜底、`PROTECTED_ROUTES` 全量派生（需另案）、幂等 cancel-after-commit 窗口——本轮无新受害者，不动。

## 5 验证汇总（只测变化面，全量仍 b237 断面）

| 项 | 命令 | 结果 |
|---|---|---|
| 起点门禁探测 | `run-gates.py --only {18 把}` (`_b243_baseline.log`) | PASS 18 / FAIL 0 / UNRUN 0 |
| response_cache 单测 | `cargo test --lib middleware::response_cache::tests` | 13/13（含 2 新增锁） |
| clippy | `cargo clippy --workspace --all-targets -- -D warnings` | 全绿（起点与终点各一次） |
| 变化面门禁 | `run-gates.py --only {rusthyg,iflet,prodsynth,senitsynth,tenant,cfgstruct,dialect,docnum,dangaudit}` (`_b243_verify1.log`) | PASS 14 / FAIL 0 / UNRUN 0 |
| 悬挂审计 | `python scripts/dangling_audit.py` | 18 枚已登记、无新增 |

## 6 提交

- 提交序：stepby-axum 先行（response_cache 1 文件 + 测试），根仓随后（台账 + CHANGELOG），无子仓代码改动时 vue 不动。gitlink 随 axum 更新。
- 悬挂：终点审计无新增悬挂提交；三仓 tracked 干净、无残留进程。
