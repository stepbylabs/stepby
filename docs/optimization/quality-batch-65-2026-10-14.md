# 批六十五 —— 质量提升：webauthn 根因订正 + 覆盖率工程 + 真实缺陷修复

> 日期：2026-10-14　范围：`stepby-axum` / `stepby-vue` / 根仓
> 主题：在 b64 循环（14 轮 e2e + 质量工程）达成企业级基线后，回答"**还有什么能提升项目质量、
> 所有项是否有更好的解决方案**"，并逐项**真实落地**（无占位/TODO/假功能/mock 冒充）。

---

## 一、深度分析：还能从哪里提升质量？

对项目做了一次系统性体检（技术债扫描 / SKIP 定性 / 覆盖率热点 / 数据一致性 / 仓库卫生），
结论如下（按价值排序）：

| # | 发现 | 性质 | 处置 |
|---|---|---|---|
| A1 | 上一轮登记的"**后端缺陷：webauthn `pubKeyCredParams` 仅 ES256 缺 RS256 → finish 400**" | **误判**（真因是 origin 失配） | ✅ 根因订正 + 诊断增强 |
| A2 | e2e F106① passkeys 断言 `regOk = status===200 \|\| status>=400 \|\| ...`——**接受失败为通过** | **测试假绿**（真断链被放过） | ✅ 强化为成功链 |
| A3 | `CommandPalette` 输入 ≥2 字符即**整屏切全局搜索**，本地 UI 命令（锁屏/切主题）无法按名检索 | **真实 UX 缺陷** | ✅ 本地命中与全局结果合并 |
| A4 | `websocket.forceReconnect()` 关旧 socket 时 `isManualClose=false`，旧连接 `onclose` 触发**多余重连** | **真实健壮性缺陷** | ✅ 关闭前置手动标记 |
| A5 | 覆盖率：`src` 语句 55.80% / 函数 42.49%；`layout/*`、`Tour`、`CommandPalette`、`websocket` 等大文件近乎零覆盖 | **测试深度不足** | ✅ 新增 3 套 37 例，语句→61.51% |
| A6 | 根仓误建 `package.json`/`pnpm-lock.yaml`；e2e 目录一次性探针脚本未清 | **仓库卫生** | ✅ 清理 |
| A7 | passkeys 现走真实成功链后会落 `sys_user_credential` 行 | **测试残留** | ✅ 加入 `cleanupE2eResidue` |
| A8 | e2e F118② 未注入 `SCIM_BEARER_TOKEN` 时**硬失败**（注释却承诺 SKIP） | **环境耦合假失败**（全量唯一失败） | ✅ 补 SKIP 兜底 |

> 结论：**A1 是最有价值的一条**——它揭示了一个"被弱断言掩盖的真实故障"。若不订正，
> 团队会长期在错误方向（改算法）上消耗，而真实故障（部署 origin 配错）永远修不掉。

---

## 二、逐项处置（每项含"影响面一并修复"）

### A1 webauthn `register/finish` 400 根因订正 + 诊断增强

**取证（决定性实验）**：
1. 复现：CDP 虚拟认证器注册 → `register/start` 200（`pubKeyCredParams:[{alg:-7}]`）→
   `register/finish` **400「WebAuthn 响应无效」**；Chrome 警告
   `publicKey.pubKeyCredParams is missing at least one of the default algorithm identifiers: ES256 and RS256`。
2. 反证：把本地 `[webauthn].origin` 由推导值（`:5173`，来自 `cors_origins[0]`）改为页面真实服务源
   `http://localhost:8080` → **`register/finish` 200「Passkey 绑定成功」**（凭据落库、列表可见）。
3. 库源码核对：`passkey-server-0.1.4` 的 `start_registration` 硬编码 `alg:-7`（ES256），
   `verify_p256_signature` **只实现 P-256 验签**——故**只广播 ES256 才是正确的**；
   广播 RS256 会"注册成功但登录必失败"（更糟）。Chrome 的提示是**建议性警告**，非故障。

**真因**：`PasskeyError::OriginMismatch`（浏览器 `clientDataJSON.origin` `:8080` ≠ 配置 origin `:5173`）
落入 `map_passkey_error` 的 `_` 兜底分支，**当时无任何日志** ⇒ 运维只见无语境 400 ⇒ 被误读为算法问题。

**修复（影响面一并处理）**：
- 后端 `src/service/webauthn_service.rs`：`map_passkey_error` 新增 `OriginMismatch` 专用分支
  （WARN 记录期望/实到来源 + 处置指引）+ 其余校验类失败补 DEBUG 上下文；**响应仍统一 400（不泄露信任锚）**。
- 后端 `src/config/settings.rs`：`apply_env_overrides` 新增 `WEBAUTHN_ORIGIN` / `WEBAUTHN_RP_ID`
  覆盖（显式非空才覆盖，空白忽略 fail-safe）——容器/CI/E2E 可**自含注入**，无需改 gitignore 的本机配置；
  与既有 `RATE_LIMIT_MODE`/`CACHE_MODE`/`SCIM_*` 同纪律。
- 文档：`config/config.toml.example` 补 origin 信任锚说明 + 环境变量；`RUN-RECIPE` 订正误判为 origin 失配。
- 测试：`map_passkey_error` 契约锁 3 例 + `WEBAUTHN_*` 环境覆盖 1 例（可证伪：覆盖 / 空白忽略）。

**运行时验证**：以 `WEBAUTHN_ORIGIN=http://example.test:9999 WEBAUTHN_RP_ID=example.test` 起临时实例，
启动日志 `rp_id=example.test origin=http://example.test:9999`——**覆盖生效**（非仅单测）。

### A2 F106① 断言强化为成功链

- 原：`status===200 || status>=400 || list增长 || okToast || errToast`（**任何 4xx 都算过**）。
- 改：`status===200 && (okToast || list增长)`——链路真断即红。
- 实测：`✅ PASS [功能106] ① passkeys：注册成功链（registerFinish 200 + 列表新增） - reg=200, ok=true`。

### A3 CommandPalette 本地命令可检索（真实 UX 修复）

- 原 `filteredCommands`：`isSearchMode(≥2)` 直接返回全局搜索结果 ⇒ 本地命令被吞。
- 改：本地命中（标题/描述/分类）**始终参与**，搜索模式下与全局结果**合并（本地优先）**。
- 影响面：`components/CommandPalette/index.test.ts` 覆盖合并语义 + 外链/路由分支。

### A4 websocket `forceReconnect` 重连竞争（真实健壮性修复）

- 原：`reconnectCount=0; isManualClose=false; ws.close()` ⇒ 旧 socket `onclose`（真实异步时序）
  走 `scheduleReconnect()`，与紧随的 `connect()` 竞争。
- 改：关旧 socket **前**置 `isManualClose=true`，关闭后复位再 `connect()`。

### A5 覆盖率工程（广度 + 深度）

新增 4 套 **47 例**（全部真实行为，仅 mock 重依赖）：
- `utils/websocket.test.ts`（15 例）：token 短路 / 子协议传 token / 心跳 / ping→pong / 双派发 /
  非法 JSON 容错 / error / off / 指数退避重连 / 重连耗尽 `reconnectFailed` / disconnect /
  forceReconnect / getReconnectInfo / plugin 自动连接。
- `components/Tour/index.test.ts`（12 例）：显隐 / 计数 / next-prev-finish-skip / 遮罩 /
  键盘（Esc·←→·输入框忽略）/ 目标缺失跳步 / 定位与边界 / 重开重置 / 卸载移除监听。
- `components/CommandPalette/index.test.ts`（10 例）：菜单命令收集（嵌套/hidden/http 过滤）/
  本地+全局合并 / 防抖 / 外链 vs 路由 / 接口失败清空 / 执行异常兜底 / 遮罩关闭。
- `components/TaskProgress/index.test.ts`（10 例）：WS 订阅（登录态门控）/ 任务合并与截断回收 /
  状态文案·标签色·进度 status 映射 / 关闭单条 / 清除已完成 / 折叠切换。

**成效**：`src` 语句 **55.80% → 62.61%**、函数 **42.49% → 49.17%**、分支 **50.13% → 55.75%**；
测试文件 **70 → 78**、用例 **984 → 1066**。

### A8 e2e SCIM 环境耦合（假失败）修复

- F118② 注释承诺「缺失时 SKIP 兜底」，实现却直接 `record(false)` ⇒ 缺可选集成凭据被判硬失败
  （本轮全量 **1206/1207** 的唯一失败即此）。改为 `recordSkip`；注入凭据时实测 **12/12 通过**
  （真实建组 `id=14` + 尾部 DELETE 清理）。

### A6/A7 仓库卫生与测试残留

- 清理根仓误建 `package.json` / `pnpm-lock.yaml`；删除一次性探针脚本与临时备份。
- `cleanupE2eResidue` 新增 `sys_user_credential`（`e2e*`/`probe*` 前缀）物理清扫。

---

## 三、收尾：依赖安全（RUSTSEC 新披露）处置

公开仓 CI 的 **Security Scan** 在本轮推送后转红（`cargo-audit` / `cargo-deny` 均失败）——取证为
**上游新披露的 4 条 rustls 公告**（RUSTSEC-2026-0346/0347/0348/0349，2026-10-14 才分配，
`rustls 0.23.45` 命中；与本轮代码改动无关，是"时间点"问题）：

| 公告 | 标题 | 严重度 | 修复 |
|---|---|---|---|
| RUSTSEC-2026-0346 | `Debug` impls for client session values expose TLS secrets | 4.0 medium | ≥0.23.46 |
| RUSTSEC-2026-0347 | Buffered application data sent to outer server after ECH rejection | 2.3 low | ≥0.23.46 |
| RUSTSEC-2026-0348 | Brotli certificate decompression can allocate up to 1 GiB before authentication | 3.7 low | ≥0.23.46 |
| RUSTSEC-2026-0349 | Unauthenticated ServerHello can downgrade later connections to classical key exchange | 3.7 low | ≥0.23.46 |

**处置**：`cargo update -p rustls` → **0.23.45 → 0.23.46**（传递依赖，仅 Cargo.lock 变更，无 API 破坏）。
验证：本地 `cargo audit --no-fetch`（库含该 4 条）⇒ **0 vulnerabilities**（仅 1 条既有 allowlist 警告
RUSTSEC-2023-0089 atomic-polyfill unmaintained，与 CI "1 allowed warning" 一致）；
`cargo test --lib` **1356 passed / 0 failed**。

---

## 四、回归结论（全部真实执行）

| 门禁 | 结果 |
|---|---|
| 后端 `cargo fmt --check` | 0 diff |
| 后端 `cargo clippy --all-targets -- -D warnings` | **exit 0（零警告）** |
| 后端 `cargo test --lib` | **1356 passed / 0 failed**（+4 新测试） |
| 前端 `vue-tsc --noEmit` | 0 错误 |
| 前端 `eslint .` | 0 error / 0 warning |
| 前端 `vitest run` | **1066 通过 / 78 文件** |
| 前端覆盖率（`src`） | 语句 **62.61%** / 函数 49.17% / 分支 55.75% |
| e2e 全量 `main.mjs` | **1212 / 1212 通过 / 0 失败 / 1 SKIP（仅 F2 设计内）**，EXIT=0；最终窗口后端 0 ERROR |
| 公开仓 CI（GitHub） | **双仓双绿**：axum `bd4a370`（CI + Security Scan）、vue `298740a`（CI + Security Scan）均 success |
| `cargo audit` | **0 vulnerabilities**（rustls 升 0.23.46 后；1 条既有 allowlist 警告） |

---

## 五、方法论沉淀

1. **弱断言是缺陷的温床**：`|| status>=400` 这类"容错断言"会把真断链判绿。凡"成功或失败反馈
   均算过"的断言，必须重新审视——**能修成成功链就必须修**。
2. **报错无日志 = 误判之源**：兜底分支静默返回统一错误码，会让运维/工程在错误方向上排查
   （本例误判为算法缺陷）。**统一对外错误 ≠ 服务端不留痕**；信任锚类错误务必 WARN 留期望/实到。
3. **环境陷阱要能自含规避**：推导默认值（origin 从 cors_origins 推导）在多形态部署下会错配；
   提供环境变量覆盖，让 CI/E2E 自含，比"文档叮嘱改本机配置"可靠得多。
4. **覆盖率要抓大文件**：`layout/*` 等"重 mock"大文件是覆盖率洼地，也是真实缺陷高发区
   （本轮 Tour / CommandPalette / websocket 三处测试各挖出或锁定了一个真实问题）。
