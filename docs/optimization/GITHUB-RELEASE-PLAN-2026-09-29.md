# Stepby 开源发布倒排计划（目标：10/1 上午）

> 建立：2026-09-29 00:35 ／ 剩余约 **34 小时**（9/29 全天 + 9/30 全天 + 10/1 上午）
> 结论先行：**能按时完成**，前提是**福哥在 9/29 上午前完成 GitHub 组织与 3 个空仓创建**（唯一外部阻塞项）。

## 一、已完成（实测确认，非估算）

| 项 | 状态 | 证据 |
|---|---|---|
| 全仓改名 stepby（代码/文案/文件名/包名） | ✅ | 524 文件；`components/Stepby/*`、`stepby.scss`、`utils/stepby*.ts` |
| LICENSE holder | ✅ | 三仓 `Copyright (c) 2026 stepby` |
| 示例域名/邮箱 | ✅ | `stepby.tzkj.net` / `stepby@tzkj.net` |
| CI 流水线 | ✅ | `.github/workflows`：ci / fuzz / release / security（**已是 GitHub Actions 语法**，推 GitHub 直接可跑） |
| 门禁 | ✅ | `cargo test --lib` 1039、`-p migration` 7、`--workspace` 全绿；vue-tsc 0、eslint 0、vitest **826**（+5 列偏好解析用例） |
| 登录链路 | ✅ | admin / stepby 双账号登录实测 200（旧 stepby/yebot 已失效） |
| 密码盐 | ✅ | `LEGACY_SALT=stepby_admin`，库哈希一次性重算（无兼容债模式） |
| UX 全量核查 | ✅ | 见 `UX-AUDIT-2026-09-29.md`：22 页 0 溢出、标题已 Stepby、P0/P1/P2 不依赖 GitHub 的项全部落地 |

## 二、未完成 · 必做清单（按优先级）

### P0（阻塞发布）
1. **🚨 远程 URL 内嵌明文 gitcode PAT**
   - 现状：`origin = https://oauth2:<gitcode-oauth2-token>@gitcode.com/bmate/stepby-*.git`
   - 必须：推送 GitHub 前把 remote 换成 **GitHub 地址且不带 token**；旧 remote 重命名为 `gitcode` 备份。
   - 风险：带着 PAT 推 GitHub 会把凭据写进 GitHub 侧日志/URL 记录，**等于泄漏**。
2. **GitHub 组织 + 3 个空仓（福哥操作，我无 gh CLI）**
   - 组织 `stepby`；仓库：`stepby`（父仓 docs + 子模块引用）、`stepby-backend`、`stepby-vue`
   - 要求：免费计划即可（组织名全局唯一、邮箱验证、建议 2FA）；私有仓 Actions 配额 2000 分钟/月。
3. **子模块 URL 必须指向 GitHub 公开仓**
   - 现状 `.gitmodules`（父仓）指向 gitcode；若 gitcode 仓为私有，**外部用户 `clone --recursive` 会失败** → 开源即残。
   - 必须：改指向 GitHub 三个仓，并做一次全新 `git clone --recursive` 冒烟验证。

### P1（发布当天应完成）
4. ~~`deploy/helm/yebot/` 目录改名~~ → ✅ **已完成**（`deploy/helm/stepby/`，含 `_helpers.tpl`）
5. ~~`Chart.yaml` 的 `home`/`sources`~~ → ✅ **已完成**（指向 `github.com/stepbylabs/stepby-vue`，仓库创建后即可用）
6. ~~README 开源化重写~~ → ✅ **代码侧已完成**（三仓 README/CONTRIBUTING/SECURITY/TESTING 已 Stepby 化、gitcode 链接已换 GitHub、内网路径无残留；发布后如需补充截图/演示可迭代）
7. ~~敏感信息复扫~~ → ✅ **代码侧已完成**（docs/deploy 扫描无 PAT/内网 IP；`.env*` 未入库、`data/`、`logs/` 已在 .gitignore；`security.yml` 的 gitleaks 将在 GitHub 首次 CI 复核）
8. 首次 CI 在 GitHub 跑通（**预留 1 次修复窗口**：GHA 的缓存/依赖版本可能与本地不同）

### P2（发布后 1 天内）
9. 打 tag `v0.1.0` + Release Notes
10. 本地子模块目录 `stepby-vue → stepby-vue`（当前被 WorkBuddy 文件监听锁住，需关闭会话后操作；**不影响 GitHub 发布**）
11. 清理 `docs/optimization/*` 历史文档中指向 gitcode 的链接（技术考古，无害但可统一）

## 三、时间倒排

| 时间窗 | 我（AI） | 福哥（你） |
|---|---|---|
| **9/29 上午** | ① 改 helm 目录与 Chart.yaml ② README 开源化草稿 ③ 敏感扫描 + .gitignore 复核 ④ 准备 remote 切换脚本 | **🔴 建 GitHub 组织 `stepby` + 3 个空仓**（10 分钟） |
| **9/29 下午** | ① 换 remote（清 PAT）② 推三仓 ③ 改 `.gitmodules` 指向 GitHub ④ 首次 CI 触发 + 修复 | 验收 CI 首次结果 |
| **9/30 全天** | ① CI 全绿 ② README 完善 ③ 全新 `clone --recursive` 冒烟（能起服务 + 登录）④ 打 v0.1.0 Release | 终审：仓库公开、描述、Topics、LICENSE |
| **10/1 上午** | ① 最终核对（门禁 + 页面 + 文档）② 发布公告文案 | **点发布**（公开仓库 + Release 上线） |

## 四、风险与预案

| 风险 | 概率 | 预案 |
|---|---|---|
| 福哥未及时建仓（阻塞） | 中 | 我先把**代码侧全部就绪**，仓一建好即可推送；最坏延到 9/30 推送，10/1 上午仍能发布 |
| GitHub 首次 CI 失败（依赖/缓存差异） | 中 | 预留 9/29 下午 + 9/30 两个修复窗口；本地已全绿，差异多在缓存配置，修复快 |
| 子模块 clone 失败（URL 指向私有仓） | 中 | 子模块 URL 统一改 GitHub；若不想维护子模块，可临时改为「三个独立仓 + README 说明」（Plan B，30 分钟可切） |
| 敏感信息泄漏（PAT/内网 IP） | 低（已扫） | 推送前必跑 gitleaks；remote 清 PAT；`data/*.db` 确认忽略 |
| 历史文档体量大（docs/optimization 上百篇） | 低 | 不影响发布；如需精简可发布后单独处理 |

## 五、发布验收清单（10/1 上午逐条打勾）

- [ ] 三仓在 GitHub 组织下可见、描述/Topics 已填、LICENSE 为 MIT(stepby)
- [ ] `git clone --recursive https://github.com/stepbylabs/stepby.git` 全新克隆成功
- [ ] 全新克隆按 README 快速开始能起服务并登录（admin/admin123）
- [ ] 4 个 workflow 在 GitHub 全绿
- [ ] `v0.1.0` Release 已发布，含 Release Notes 与已知限制
- [ ] 页面标题/登录页/关于页均为 **Stepby**（无 Stepby 残留）
- [ ] gitleaks 无告警，仓库内无 PAT/内网 IP/53MB 数据库文件

## 批四十九附记：四工作流静态预检通过（2026-10-12，GitHub 推送前预检）

- 根仓 `.github/workflows/`（ci 476 行 / fuzz / release / security）静态预检**全过**：
  YAML 无 tab；working-directory 全部可解析（compose-config 任务的 `path: root` +
  `working-directory: root` 为成对设计——当前仓 checkout 到 root 目录执行）；引用文件齐全
  （compose×5 / stepby-vue build:prod / stepby-axum deny.toml / fuzz workspace）。
- **结论**：工作流休眠系设计（等待本计划 GitHub 推送激活），挂上去即绿概率高。
  激活前置：`stepby/stepby-axum` org 仓需先行建立（compose-config 任务 checkout 它的 main）。
- vue 仓 `.github/` 仅 FUNDING.yml（保留）；axum 仓无 .github（工作流在根仓 monorepo 布局，无需单发）。
