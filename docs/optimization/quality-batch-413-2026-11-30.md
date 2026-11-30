# 质量批次 b413（2026-11-30）

> 档位：**变化面轮**。本轮从"实时通道的安全面"切入，发现并修复一条**真机可复现的撤权缺口**。
> 基线：`stepby-axum 3fb374b` / `stepby-vue bdd1c79` / 根仓 `91424b1`，三仓工作树 clean、上轮 `挂账：无`。

## 一、扫描方式

| 腿 | 做法 | 结论 |
|---|---|---|
| ① 静态 | 整副门禁电池（127 把） | **PASS 118 / FAIL 0 / UNRUN 9**。UNRUN 全部环境/设计内：`docdelta`（提交前判据）、`actsynth`/`actgate`/`perfthrottle`/`clickfail`（需浏览器）、`backendlog`/`operlog`/`endpcov`（需在线服务）、`testdata`（本轮真机探针在跑，按设计跳过） |
| ② 真机 | 手写 RFC6455 客户端 + 真实二进制 | WS 推送链 **9/9**；撤权链 **12/12**（修复前 11/12）；业务往返 **48/48**（改鉴权中间件后必跑） |
| ③ 静态普查 | 长连接面 / 唯一约束 / 幂等与重复键 / 语言包 / 索引 | 仅长连接面有真缺陷（§二），其余逐条判定为非缺陷（§四） |

## 二、b413-1：撤权对**已建立的 WS 连接**不生效（安全）

### 立案（真机实证，不是推断）

用被停用用户的 token 建 WS，管理员停用该用户后：

```
PASS 停用用户 | 200
PASS 停用后 HTTP 必须 401 | 401          ← HTTP 每请求过闸，撤权立即生效
FAIL 停用后不得再收到推送 | 收到公告 {"noticeId": 1104, "title": "b413probe_kick_post"}
```

停用后 **1 秒**，该用户仍从 WS 收到新公告推送。同一 token 的 HTTP 已 401。

### 根因（两层）

1. **采集面缺位**：HTTP 每个请求都过 auth 闸门（blacklist / SSO 历史令牌 / pwd_ver / 租户运行时），
   而 WS **只在握手时校验一次**。连接建立后循环里只有 JWT `exp` 到期、心跳超时、通道关闭三种终止条件，
   没有一条看撤权状态 ⇒ 停用/删除/改密/强退/租户停用之后，旧连接继续收推送直到 JWT 到期（可达数天）。
2. **同一判据两份副本**：`middleware/auth.rs` 内联比对 `blacklisted` / `sso_at_bound` / `pwd_ver`，
   `ws_handler::ws_auth_gate_denies` 又各写一遍。b260 加了租户闸门时**只改进了 HTTP**，
   WS 连"租户停用"都没判——这就是"两份副本 = 两个严格度"的实证（且当时的形状锁钉的正是内联副本）。

### 落法（两件，互相补强）

**(a) 心跳拍复核**：`handle_ws` 每 `HEARTBEAT_INTERVAL_SECS`（30s）用**与握手同一个函数**复核；
命中 ⇒ 先发 `system/sessionExpired` 原因帧（客户端据此走统一登出，而不是"连接意外断开"）再 Close。
存储不可用一律 fail-closed 断开（与 HTTP 503 同向）。

> 为什么不"进程内主动关连接"：多实例部署下连接可能挂在**别的实例**上，进程内注册表关不到它；
> 只有共享态可判。所以正确性下限只能是复核，暴露窗口 = 1 个心跳拍（30s），**跨实例同样成立**。
> 相比修复前的"到 JWT 到期"，窗口从数小时/天级降到 30s。

**(b) 判据收敛为单一事实源**：`AuthGate::token_revoked(claims_pwd_ver) -> Option<TokenRevokeReason>`，
`TokenRevokeReason { Blacklisted, SsoHistoricalToken, PasswordChanged }`。HTTP 用它选三条文案（行为不变），
WS 只看 `is_some()`；同时把**租户运行时**也并入推送面判定（推送属"读"，宽限期放行、停用/超期拒绝）。

### 判据（4 条，全部可证伪）

| 判据 | 断言 | 变异实证 |
|---|---|---|
| `token_revoke_reasons_are_distinct_and_ordered` | 三种原因各自命中；同版本放行；"黑名单+改密"同时命中时结论稳定为黑名单（与旧 if 顺序等价） | 漏任一分支 ⇒ HTTP 与 WS 会同时放过该类旧令牌 |
| `tenant_runtime_blocks_push_only_after_grace` | Active/Grace 放行、Disabled 拒绝、到期后宽限期内仍放行、宽限期结束拒绝 | 把 Grace 判成拒绝 ⇒ "到期宽限"变成"立即断推" |
| `ws_revalidates_the_auth_gate_on_heartbeat` | 生产码里闸门调用 ≥3 处（定义+握手+心跳）**且**心跳臂之后出现过它 | 删掉复核臂 ⇒ 计数 `2 ≠ 3`，红（实测） |
| `ws_handshake_uses_shared_auth_gate_not_raw_blacklist_key`（改写） | 必须出现 `gate.token_revoked(`；**反向禁止** `gate.blacklisted` / `gate.sso_at_bound` / `gate.pwd_ver` 回潮 | 内联判定回潮 ⇒ 红（实测） |

### 真机复核（修复后 12/12）

| 判据 | 结果 |
|---|---|
| 停用前能收到推送（证明链路本身是通的，否则"收不到"无法归因） | 收到 `notice`（`b413probe_kick_pre`） |
| 停用后 HTTP 必须 401 | 401 |
| 停用后 **≤1 个心跳拍**内连接被服务端关闭 | 收到 `sessionExpired` 原因帧后关闭 |
| 关闭后**再发公告**必须一帧都收不到 | 零推送 |

## 三、真机链路（改鉴权中间件后的全链路回归）

| 链路 | 结果 |
|---|---|
| WS 实时推送（握手 101 / 子协议回显 / 发布公告 → 收到帧 / 载荷不回传正文） | **9/9** |
| 业务往返（登录/字典/参数/岗位/部门/角色授权/用户增删改查+PAT/公告/导出/流程） | **48/48** |
| 撤权链 | **12/12** |

`middleware/auth.rs` 是**所有** HTTP 请求的必经之路，改动后必须跑全链路——上面 48 条即为该回归。

## 四、非缺陷登记（逐条取证）

| 现象 | 判定 | 证据 |
|---|---|---|
| 其它长连接也需要撤权复核 | **无此面** | 全仓 `WebSocketUpgrade` / `on_upgrade` / `Sse` / `EventStream` 仅 `ws_handler` 一处；导出/下载都是请求级 |
| 重复创建撞唯一索引会不会 500 | **非缺陷** | 关键表唯一索引齐全（`uk_sys_user_name` / `uk_sys_role_tenant_key` / `uk_sys_config_tenant_key` 等）；`common/error.rs:134` 已按三方言错误码（23505/1062·1169·1586·1022/1555·2067）统一映射，用户创建另有 `write_guard` + 闸内双检 |
| WS 重连耗尽后"静默" | **非缺陷** | `reconnectFailed` 有消费者：`store/modules/notification.ts` 置位 + `WsReconnectNotice` 组件展示手动重连（b255） |
| 心跳 `interval` 未设 `MissedTickBehavior::Delay` | **非缺陷** | 心跳与超时检查均为幂等重算；与 gc/replay 的"重活"语义不同 |

## 五、验证与收尾

| 项 | 命令 | 结果 |
|---|---|---|
| 全量 libtest（改鉴权中间件 + 共享态 + WS） | `cargo test -j 4 --workspace --lib` | **2910 passed / 0 failed / 1 ignored**（335.47s；较 b412 的 2907 增加 3 条新判据） |
| 受影响门禁 | `doc / md / link / eol / fmt`（含 `docnum`/`docdelta` 合成夹具） | **PASS 16 / FAIL 0 / UNRUN 0** |
| 真机 | 见 §二/§三 | 12/12 + 9/9 + 48/48 |
| 探针残留（初检） | `sys_user` / `sys_notice` / `sys_alert_rule` 中 `b413probe%` | **9 条公告 + 4 个软删用户**（不是 0——见下） |
| 探针残留（形状清理后） | `probeSweepSteps` + 复检 | 删 29 行（含往轮残余：dict 4 / pat 2 / post 2 / role 2 / user 6 / notice 9），**复检 0 条** |

> **探针自身的教训（比残留本身更值得记）**：`POST /system/notice` 的响应体是
> `{"code":200,"msg":"新增成功"}`——**不带 `noticeId`**。探针按 `data.noticeId` 取 id，取不到就
> `if nid:` 静默跳过清理，"清理成功"与"根本没清理"在输出上完全同形（本轮 5 次运行累积 9 条）。
> 产品侧删除接口本身正常（实测 `DELETE → 200` 且行确实消失）。已改为**创建后经 list 查询取 id 并断言非空**；
> 同理，任何探针"取不到 id"都应当场失败，而不是把清理跳过当成通过。

- **挂账：无**。
- 遗留说明（非挂账）：`sys_user` 的 `status` 变更走 `revoke_credentials`（b104 收口），**所有**撤权入口
  （停用/删除/改密/强退/租户停用）现在都在 ≤30s 内收敛到 WS 面；若未来引入进程内主动关闭作为快路径，
  必须保留复核作为跨实例的正确性下限，不得用进程内注册表替代它。
