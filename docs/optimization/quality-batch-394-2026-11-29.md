# 质量批次 b394（2026-11-29）

## 一、扫描结论（本轮新角度全部收敛）

| 角度 | 结论 |
|---|---|
| b393 涟漪：catch_panic × response_cache | ✅ 代码实证非 2xx 不入缓存（`if !resp.status().is_success() { return resp; }`），panic 500 不会被缓存 |
| b391 涟漪：StepTable 暗色适配 | ✅ 零 `<style>` 块纯透明包装，暗色由 EP css vars + `html.dark` 自动生效 |
| scheduler 任务隔离 | ✅ `run_once` AssertUnwindSafe + catch_unwind，panic 记录日志不影响运行时 |
| 后端 i18n 缺键回退 | ✅ fallback 分支 + contains_missing/prefix_missing 判据工具 |
| sourcemap 生产泄漏 | ✅ hidden 档（反代）+ false（嵌入档，b100 缺陷已收口） |
| SQLite WAL checkpoint | ✅ journal_mode(WAL) + SQLite 内建 autocheckpoint（默认 1000 页阈值），单写者模型安全 |
| 日志敏感面 | ✅ C9 统一出口（utils::masking 单源，oper_log 读写双向脱敏） |
| axios 请求取消 | ✅ 可辩护现状：页面级 latestRequest ticket 判废链完备（b105/b106），组件卸载后写权失效 |
| 后端 cron 校验 | ✅ common::cron_compat::parse_cron + calc_next_valid_time |
| 已登录访问 /login | ✅ 守卫重定向 '/'（44-47 行）+ 锁屏分支先行（P0-62） |
| /metrics 暴露面 | ✅ 可选 metrics_token 鉴权（配置即开），部署文档写明生产建议 token 或反代限 IP |
| build.target 兼容性 | ✅ 显式 es2020 |
| deep watch 性能面 | ✅ views 全仓仅 1 处 |
| 错误页 | ✅ 401/403/404/500/network-error 五件套 + 路由 |
| **cargo 依赖公告** | ❌ **立案 b394-1** |
| **npm 依赖公告** | ❌ **立案 b394-2** |

## 二、b394-1：rustix 升级 1.1.6 + heapless unsound 双条豁免登记

**立案事实**：RUSTSEC-2026-0486（rustix 1.1.5 xattr 零长度 buffer 将未写字节标为 initialized，unsound）——经两条链引入：tempfile（rust_xlsxwriter Excel 导出临时文件）与 xattr（tar 备份归档）。deny.toml/audit.toml 均未登记（2026-10-27 新公告，晚于 b389 上次依赖审计）。

**处置（b389 流程：有补丁⇒升级）**：`cargo update -p rustix` → 1.1.6（semver 兼容 patch）。

**连带发现**：升级后 audit 复扫浮现 RUSTSEC-2026-0581/0582（heapless 0.7.17 两条 unsound：make_contiguous / IndexMap::insert，2026-11-18 公告）——同链 phonenumber→postcard→heapless（与 deny.toml 既有 RUSTSEC-2023-0089 atomic-polyfill 同源）。

**处置（无补丁⇒攻击面定性豁免）**：0.7 线无补丁（`cargo update -p heapless` 锁定 0 packages，修复在 0.8/0.9 线而 postcard 1.1.3 仍依赖 0.7.x）。触发条件是容器达到 u16::MAX（65535）元素规模——电话号码解析中间态几十字符量级，差三个数量级 ⇒ 触发条件不存在。deny.toml 登记两条豁免（理由 + 复评条件：随 postcard 升级 heapless 删除本条并复扫）。

**验证**：cargo check 通过、excel 导出 21/21、backup 14/14（rustix 是这两面底层 syscall 库）、clippy 0 警告、cargo deny advisories ok（离线）、cargo audit allowed warnings 14→13。

## 三、b394-2：npm 依赖三漏洞定性豁免（防线实证）

**立案事实**：npmmirror 镜像不支持 audit 端点（`ERR_PNPM_AUDIT_ENDPOINT_NOT_EXISTS`）⇒ 用官方 registry 显式审计，发现 3 条（1 low + 2 moderate）。此前从未跑过（镜像限制导致审计盲区）。

| 漏洞 | 版本 | 路径 | 定性 |
|---|---|---|---|
| GHSA-3g3m-2fjr-6pw4（glob AbortSignal 取消绕过）moderate | >=9 <=14.0.1 → patched >=14.0.2 | js-beautify / workbox-build（**构建工具链 devDeps**） | 构建期处理本仓库自身文件模式，无攻击者可控 pattern ⇒ 攻击面不适用。overrides 强制 14.0.2 有构建链破坏风险，收益/风险不成立 |
| GHSA-g3hv-75wg-m249（minimatch globparts DoS）moderate | >=7 <11.0.1 → >=11.0.1 | editorconfig / js-beautify（同上） | 同上 |
| GHSA-v3m3-f69x-jf25（quill HTML export XSS）low | =2.0.3（无上游补丁） | 运行时依赖（Editor 富文本组件） | **渲染侧防线实证**：公告详情 v-html 前强制过 `sanitizeHtml`（DOMPurify + afterSanitizeAttributes 钩子拦 javascript:/data:，utils/index.ts:168）——即便导出 HTML 携带恶意结构，展示时被过滤；编辑者=受信管理员角色 |

**登记**：本台账即豁免登记处（npm 侧无 deny.toml 等价物）。复评条件：quill 上游发布修复版（advisory 标记 patched unknown）⇒ semver 内升级并复扫；glob/minimatch 由 workbox-build/js-beautify 上游传递修复 ⇒ 随版本跟进。

## 四、同类横向检索（铁律三）

| 维度 | 检索键 | 判定 |
|---|---|---|
| 同判据（依赖公告处置） | cargo 侧 deny.toml/audit.toml 全部 RUSTSEC 条目 | 逐条有理由有复评条件 ✅；本轮新增 0486 升级消除、0581/0582 登记豁免 |
| 同入口（依赖树） | rustix 反向树（--target all）| tempfile+tar 两链全升 ✅；heapless 反向树 postcard 单链 ✅ |
| 同渲染分支（v-html 面） | 公告/通知/任务/预览 4 文件 v-html | 公告过 sanitizeHtml ✅；其余 3 文件渲染的是受信结构化内容（任务表达式/代码预览/变更日志），DOMPurify 面由既有 sanitizeHtml 调用方清单约束 |
| 共享工具调用方 | Cargo.lock / package.json 变更 | rustix patch 级零 API 变化；前端零依赖变更 |

## 五、验证结果（变化面）

| 项 | 结果 |
|---|---|
| cargo check / clippy --lib | 通过 / 0 警告 |
| cargo test（excel + backup 受影响面） | 21/21 + 14/14 全绿 |
| cargo deny advisories（离线） | ok |
| cargo audit | allowed warnings 14→13（0486 消除） |
| pnpm audit（官方 registry） | 3 条全部定性豁免（防线实证在案） |

## 六、遗留与边界（当轮闭环声明）

- 无挂账。pnpm audit 的镜像端点限制是环境事实（npmmirror 不实现 bulk advisory API），复评方式已写进台账（官方 registry 显式审计命令）。
- glob/minimatch 的 overrides 强制升级被刻意不取（构建链破坏风险 > 构建期理论漏洞收益）——若未来这两条升级为运行时依赖路径，须重判。
