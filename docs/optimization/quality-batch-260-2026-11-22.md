# 质量优化台账 b260（2026-11-22）

## 1 起点与基线

- 起点：根仓 `8602b2c`（b259 终态）/ stepby-axum `825e149` / stepby-vue `6f233e5`，三仓 tracked 干净、无跨会话半成品。
- 本轮性质：**三路深审（及时回读）+ 主审独立回码 + 1 项坐实落地**。
- 深审改进：吸取 b259 教训（agent 任务 ID 在长会话失效、报告无法回读），本轮三路均限 15 tool turns
  且**及时回读**——两路按时回、门禁路因轮次耗尽未回完整结论，按纪律不采信其摘要不立项。
- 与 b233–b259 刻意不重叠：不碰互斥闸/邮件三态/焦点族/字段长度/查询空串/字节格式化/提交假闸/
  SCIM 错误脱敏/i18n/apiCache/detailGuard/固定窗/方言门禁/workspace 派生/悬挂归档。

## 2 立项清单与更优方案裁决

### 2.1 坐实落地项

- **B1（P1，主审独立回码）**：WebSocket 握手绕过共享安全闸门，登出/强退/改密旧令牌仍可连 WS。
  - 证据（回码）：`ws_handler.rs` 旧 `is_token_blacklisted` 直接 `store.get("blacklist:{hash}")`
    裸查一个键；而登出/强退/改密在 `SharedStore` 抽象下走复合闸门 `auth_gate_check`
    （local 档由 `sys_token_revocation` DB 表承载，**根本不写裸 `blacklist:` 键**——
    `shared_store/local_store.rs:28` 注释明确）。HTTP 路由已被中间件闸门拒绝，WS 却连得上，
    同一令牌两个入口口径相反；改密/SSO 历史令牌在 WS 侧完全没判。
  - **历史同类实证**：`sso_service.rs:2073` 注释记载 b102 曾修过完全相同的缺陷
    （直接 `get("blacklist:...")` → `auth_gate_check`），WS 是同判据漏网副本。
  - 更优方案：不是"给 WS 补一次裸键查询"（补丁式，两处判据必漂），而是复用与 HTTP 中间件
    **同一个** `auth_gate_check` 单一事实源，并对 blacklisted / sso_at_bound / pwd_ver 三项
    做同口径判定（租户运行时/host 属 HTTP 请求维度，WS 握手无此上下文，不纳入）；
    超时/存储异常两路 fail-closed 转 503。形状守卫钉死四项（取数同源 + 三判定 + 两 fail-closed +
    无裸键），并验证调用点传齐 tid/pwd_ver。

### 2.2 深审候选逐条裁决（不立项，附理由）

- **前端 P2「checkPermi 一键多码语义不清」**：回码 `checkPermi.ts` 的 `permission?: string[]` 参数
  注释明确"传入数组时任一命中即允许"，且全仓调用方均传单元素数组——无语义分歧的实际受害者，
  属文档表达优化，按 b238/b243"防御性改进不立项"裁决。
- **前端 P2「动态组件 `<component :is>` 轻量方案」**：b176 已建受控注册中心 guard，当前真树 0 违规；
  无新增绕过面，不立项。
- **前端 P2「Swagger 文档 token 经 sessionStorage 持久化」**：回码 `src/views/tool/swagger/index.vue`
  无任何 token/sessionStorage 代码（仅跳转/iframe 页），后端 `docs.rs` 也无 persistedToken——
  候选为虚构，驳回。
- **门禁 P1「CI 类型检查用裸 vue-tsc 假绿」**：回码 CI 确用裸 `npx vue-tsc --noEmit`，门禁体系用
  `check-vuetsc.mjs`（活性+棘轮），但 deep-agent 的核心论据"global.d.ts 声明 `declare module 'vue'`
  使 vue-tsc 看不见"不成立（实际只声明 `*.vue`）；实测裸 vue-tsc 与包装器当前都报 0 且结论一致。
  无当前受害者，属工具统一加固，不立项。
- **门禁 P2「findings 打印不影响退出码」**：run-gates 整体靠 `gate_state(rc)` 汇总（非 0 一律 fail，
  b79 已修 101 隐身假绿），findings 打印是各门禁自身行为；agent 未给具体"打印 findings 但 rc=0"
  的脚本 victim，按"无合成复现不立项"裁决。
- **门禁路其余结论**：轮次耗尽未回完整报告，不采信、不立项。
- **长期挂账**：Pagination 双请求 / password 策略 / DST / AK 签名 / 配置 clamp / 租户配置兜底 /
  2 处并发写唯一约束 / PageDomain.limit 无下界（u64+钳制，0 值只返空页不越权）——沿用裁决，无新 victim。

## 3 逐项落地与四维度横查

> 每项落地即触发一次四维度横查（同一判据 / 同一入口 / 同一渲染分支 / 共享工具调用方）。

### B1 WS 握手共享安全闸门（P1）

- **落地**：`ws_handler.rs` 新增 `ws_auth_gate_denies(state, token, uid, tid, claims_pwd_ver)`，
  内部 `tokio::time::timeout` 包 `state.store.auth_gate_check`，判定 `blacklisted || sso_at_bound ||
  pwd_ver > claims_pwd_ver`，超时/异常两路 503 fail-closed；握手调用点改调该函数并传齐
  `claims.tid`/`claims.pwd_ver`；形状守卫 `ws_handshake_uses_shared_auth_gate_not_raw_blacklist_key`。
- **四维度横查**：
  - ① 同一判据（令牌吊销取数）：`auth_gate_check` 全 `src` 调用方——middleware/auth.rs（JWT 路径
    100 行 + PAT 路径 250 行）、sso_service.rs（b102 已修）、ws_handler.rs（本轮）——四处同一事实源，
    无自建裸键查询残留（grep `store.get.*blacklist` 仅剩注释说明）。
  - ② 同一入口（长连接鉴权）：全 `src` 长连接入口仅 WS 一处（`WebSocketUpgrade` 仅 ws_handler），
    无 SSE/EventStream 同类入口；WS 是唯一曾绕过闸门的入口，已修。
  - ③ 同一渲染分支：无（后端）。
  - ④ 共享工具调用方：改的是 WS 唯一调用点，`auth_gate_check` 接口本身未改，无级联；
    `redis_cmd_timeout_secs()` 与中间件同函数（档位一致），无新配置面。

## 4 验证（本轮只测变化面，全量断面 b257）

| 项 | 命令 | 结果 |
| --- | --- | --- |
| axum 格式 | `cargo fmt --all -- --check` | 0 |
| WS 形状守卫 | `cargo test --lib ...ws_handshake_uses_shared_auth_gate_not_raw_blacklist_key` | 1/1 PASS |
| axum clippy | `cargo clippy --lib -- -D warnings` | 0 warning（首轮因新增 doc 列表续行未缩进触发 doc_lazy_continuation，加空行分段后复验 0） |
| 守卫变异实证 | 去掉 `gate.pwd_ver` 判定（模拟改密后旧令牌放行） | 守卫精确转红并点名"必须判定 pwd_ver"，EXIT=101；还原 grep=2 |
| 既有鉴权测试 | `cargo test --lib middleware::auth::tests` | 9/9 PASS |
| 文档守卫 | heading / md_table / dup / n_claim / entry_glue | 5 把全 PASS（268 md 0 违规） |

## 5 终态回填

- **改动面**：仅 `stepby-axum/src/handler/ws_handler.rs`（+99/-10）+ 本台账；vue 零改动。
- **中途踩坑两处（均已修）**：
  ① 形状守卫首版用全文件 `SERVICE_UNAVAILABLE` 计数（期望 2），实测 3——第三处来自连接数超限
  的 fail-closed（合法），改为只取 `ws_auth_gate_denies` 函数体计数；
  ② clippy 对新注释列表项后的续行报 `doc_lazy_continuation`，加空行分段后归零。
- **边界说明**：WS 只在握手时判一次闸门（令牌吊销三态），租户运行时/域名归属属 HTTP 逐请求
  维度（依赖 host/读写方法），WS 无此上下文；连接存活期的租户停用走既有 `forceLogout` 定向
  推送 + b100 token_exp 到期断开链路，不在本轮扩大面。
- **提交**：stepby-axum → 根仓（台账 + gitlink）→ 悬挂审计（无新增则无需归档）。
- **悬挂审计**：见提交后记录（预期无新增，vue 无提交故无 lint-staged WIP）。
