# 质量批次 b389（2026-11-29）—— cargo deny advisories 清零（tokio 升级 + 3 条定性豁免）

## 一、扫描面与结论

| 面 | 结论 |
|---|---|
| API 响应缓存策略 | 已收口：Cache-Control 分资源类型**与响应状态**精细策略（REGRESS-005：非成功响应 no-store 防重部署后旧 hash 资源 404 缓存）✓ |
| 前端构建警告 | 零警告（grep 命中的 warning 是警告页组件 chunk 文件名）✓ |
| 网络错误页重试 | 手动重试（reload）+ 回首页 + ariaLabel 可达性 ✓ |
| 导出临时文件 | 内存 Vec<u8> 构建（spawn_blocking），无临时文件无清理面 ✓ |
| cargo deny bans/licenses/sources | ok ✓ |

## 二、立案与修复

### b389-1：cargo deny advisories FAILED（3 条公告，两类处置）

**扫描命中**：`cargo deny check` 的 advisories 检查失败——deny.toml 的 ignore 清单缺三条 2026 年新公告：

**处置一（升级，有补丁）**：tokio 1.53.2 的 RUSTSEC-2026-0386（AsyncFd IO 安全 unsound）——
- 本仓 grep 零 `AsyncFd` 使用（攻击面不适用），但**有补丁版 1.53.3**
- `cargo update -p tokio` → 1.54.1（运行时核心 patch 级升级，API 兼容）
- 按纪律跑**全量 lib 测试**验证运行时兼容（tokio 影响面全仓）

**处置二（豁免，无适用补丁 + 攻击面不适用）**：
1. chrono 0.4.45 / chrono-tz 0.10.4 的 RUSTSEC-2026-0543/0555（unmaintained 维护状态声明，chronotope#1768）——b380 cargo audit 已独立定性一致：无漏洞内容、仓库实际活跃；全仓时间面深度耦合，替换 time/jiff 属高风险重构非缺陷修复；随 sea-orm 生态迁移复核
2. crypto-bigint 0.5.5 的 RUSTSEC-2026-0387（常时运算时序可变性 vulnerability）——**攻击面定性**：经 jsonwebtoken→elliptic-curve→ecdsa/p256/p384 传递引入；本仓 JWT 仅 **RS256/HS256**（`id_token_signing_alg_values_supported` 白名单 + grep 零 ES256/ECDSA 实证），公告针对 ECDSA/Montgomery 常时运算侧信道，本仓零 ECDSA 路径，**攻击面不适用**；补丁需椭圆曲线族跨 major 升级（elliptic-curve 0.13 锁定 crypto-bigint 0.5.x），随 RustCrypto 族升级复核。与批六十二 rsa Marvin Attack 条目同模式。

**结果**：`cargo deny check` 四项全 ok（advisories/bans/licenses/sources）。

### 扫描方法论沉淀

`cargo deny` 与 `cargo audit` 的差异：deny 的 advisories 检查会因 unmaintained/unsound **公告**（非漏洞）失败，且 ignore 清单需要逐条带理由登记（与 pnpm-workspace.yaml overrides 同为"活文档"——登记即取证）。此前 b380 只跑了 cargo audit（漏洞视角），本轮首次跑 cargo deny（策略全视角）补齐了这条防线。

## 三、验证

- cargo deny check 四项全 ok
- tokio 升级后全量 lib 测试 + migration 测试（后台跑，结果见提交时点）
- fmt / clippy 零警告

## 四、提交

- stepby-axum：deny.toml（3 条豁免登记）+ Cargo.lock（tokio 1.54.1）
- 根仓：台账 + CHANGELOG + 子仓指针
