# 批六十八 —— CI 假绿根因修复 + 依赖安全续盘 + Rust 覆盖增量（剩余项收口轮）

> 日期：2026-10-15　范围：`stepby-vue` / `stepby-axum` / 根仓文档
> 起因：福哥明示——b67 TopNav 测试 CI 假绿根因已定位（`vi.stubGlobal('window', {...})`
> 整体替换 jsdom window），立即修复；随后按既有惯例执行"剩余项深审 → 全部处置 →
> 全链路回归 → 文档同步 → 悬挂提交核查 → git"。

---

## 一、根因修复：TopNav 测试整替 window（vue CI 红的实锤）

### 根因链（GitHub Actions run 38712904917 日志实锤）

- 现象：b67 提交 `76b3426` CI **failure**，但 82 个测试文件 **1126 用例全 passed**——
  真凶是 **Uncaught Exception**：
  `TypeError: window.getComputedStyle is not a function`
  at `@vue/runtime-dom` `getTransitionInfo` → `whenTransitionEnds`，经 jsdom
  `runAnimationFrameCallbacks`（rAF 定时回调）在测试结束后异步引爆。
- 机制：`vi.stubGlobal('window', {...window})` 用 spread 浅拷贝**整体替换 window**——
  Vue runtime-dom（CJS 构建）在 Transition 结束回调里以 `window.getComputedStyle`
  取过渡时长；替换后的 window 在 CI 时序下丢失该成员（本地 rAF 时序未触发 ⇒ 假绿），
  回调崩溃升级为整个 run 失败。
- 本地取证（jsdom 30.1.2 直连）：`getComputedStyle` 在该版本是 window 的 own property、
  spread 可复制——故本地不可复现，属**时序性环境差异**；但"整替 window"这一模式本身
  对任何 jsdom 版本/成员位置变化都脆弱，必须根除。

### 修复（`src/layout/components/TopNav/index.test.ts`）

- **删除** `vi.stubGlobal('window', {...})`（beforeEach 与 resize 用例各一处）；
- 改为 `vi.spyOn(window, 'open' / 'addEventListener' / 'removeEventListener')` 单点替身，
  **保留真实 jsdom window 身份**与全部成员（Vue Transition 回调恢复正常）；
- 新增 `afterEach(() => vi.restoreAllMocks())` 统一还原（含 getBoundingClientRect spy）；
- resize 监听用例改用 `window.addEventListener` spy 直接断言；
- 顺带清理 `void ref` 未使用 import 抑制 hack。
- 影响面排查：全仓 `stubGlobal('window'` 仅此一处，其余均为单成员替身（安全范式）。
- 回归：本文件 12/12 绿；vitest 全量 82 文件 / 1126 例绿。

## 二、剩余项深审结论与处置

> 依据《enterprise-delivery-remaining-2026-10-13》§四/§六 + b67 遗留 + CI 状态回查，
> 逐项"现状真值 + 更优方案判定"：

| # | 剩余项 | 真值取证 | 判定与处置 |
|---|---|---|---|
| 1 | b67 CI 红 | run 38712904917 唯一失败步骤 = Test（Uncaught Exception） | 本轮 §一 修复，推送后复跑核绿 |
| 2 | dev 依赖 13 high | **audit 库滚动**：官方源重盘 = 14 条（b64 时 45 条，range-style overrides + dependabot 已消化大半） | 见 §三 |
| 3 | braces@3.0.4"镜像未同步" | **误判订正：braces@3.0.4 上游根本不存在**（npmjs dist-tags latest=3.0.3），且 audit 新公告 `vuln<=3.0.3 / patched>=3.0.4`（未发布）——404 真因是版本号错误 | braces 两条公告均**无可用上游修复版**，登记挂待（svg-baker 的 braces@2 同理） |
| 4 | Rust 覆盖率 76.36%→80% | llvm-cov 实测基线 **行 76.33%**；最大缺口 = sys_tenant_service(1642 行)/sys_user(909)/sso(812)/sys_backup(761)/scheduler(592) | 多轮迭代目标，本轮做 **local 档增量**（见 §四） |
| 5 | b67 后 e2e 全量未跑 | b67 仅加单测、零运行时改动；按纪律重启后端后全量复跑 | 见 §五 |
| 6 | P3 触发式立项（G-14 SM4 / G-15b / F-MW-4 / oper_log 批量 / sys_report_board.enabled） | 台账明确"维持挂起" | 维持，复核登记 |
| 7 | P1 上线前运维动作（多实例开关/反代/证书/EXPLAIN/密钥卫生） | 代码侧就绪，环境内执行 | 维持（deploy/README §7） |
| 8 | 悬挂提交 | 三仓 `git fsck --dangling` + `stash list`：**0 悬挂 / 0 stash** | 无需处置（批六十四剪枝后保持干净） |

## 三、依赖安全续盘（14 → 11 条）

**落地（pnpm-workspace.yaml overrides 阈值抬升 + lockfile 重解析）**：

| 包 | 旧 → 新 | 清除公告 |
|---|---|---|
| dompurify | 3.4.12 → **3.4.17**（`>=3.4.16`） | moderate（≥3.4.13）+ low（≥3.4.16）两条 |
| decode-uri-component | 0.2.1 → **0.5.0**（`>=0.4.3`） | moderate 一条（svg-baker 深层构建期依赖） |

- 兼容性证伪：`vite build` 生产构建全绿（dompurify 为 monaco 运行时依赖、decode-uri-component
  为 svg 雪碧图构建链依赖，真实构建覆盖二者消费路径）+ vitest 全量绿。
- **pnpm 纪律复训**：`pnpm install` 后 prepare 复活 husky ⇒ 已重新
  `git config core.hooksPath .git/no-hooks`（铁律照办）。
- 镜像同步核验：五个目标包（micromatch/postcss-selector-parser/decode-uri-component/
  dompurify/postcss）npmmirror 均已同步到修复版 ⇒ CI frozen install 无 404 风险。

**登记挂待（无同 major 可修路径，实证）**：postcss ×4（svg-baker 老树 postcss@5/6 →
修复版全在 8.x，major 跳级）、micromatch@3（4.0.8 已同步但 3→4 破坏 svg-baker）、
braces ×2（@2 无补丁；@3 需未发布的 3.0.4）、postcss-selector-parser 6→7（eslint 树 major
跳级）、quill low（无上游补丁）。**终态 11 条：moderate 6 / high 4 / low 1**。

## 四、Rust 覆盖增量：shared_store LocalStore 全 trait 面（15 例）

**选题理由**：`[cache].mode = local` 是单机零配置部署的**默认档**（SharedStore 双档 A.1），
而集成测试固定走 redis 档 ⇒ local_store.rs 仅 **17.57%** 覆盖——默认部署路径的核心基础设施
几乎无回归保护，且属"纯 SQL 可隔离测"的最高性价比缺口。

**配套重构（单一事实源）**：`initialize/schema.rs` 抽出
`pub(crate) async fn create_shared_store_tables`（三表纯 DDL + GC 索引），
`ensure_shared_store_tables` 内部复用——**测试库建表与生产启动兜底同一 DDL 源**，
杜绝脚手架漂移（schema 等价性总锁全绿证明无 drift）。

**新增 15 例（`shared_store::local_store::tests`，独立临时 SQLite 文件库）**：

1. KV 生命周期：set/get 覆盖写、ttl=0 立即过期 + 惰性删除（双读验证行消失）；
2. set_nx_ex 抢占：首抢 true / 占用 false 不覆盖 / 过期行可再抢占；
3. consume 原子取删：一次性语义、缺键 None、过期行清理；
4. del / get_many 批量：返回删除数、缺键 None 洞、空入参 0；
5. incr_with_ttl / decr 连接计数语义：递增、减到 ≤0 删行、空键 -1、非整数 Corrupted
   fail-fast、过期行空键语义；
6. 分布式锁 CAS：首抢 / 互斥 / 持有人续期 / **伪造 token 续期被拒** / 伪造 release 幂等
   不影响真锁 / 释放后重抢；
7. revocation max 语义 + source 归类：logout → blacklisted；小 exp 幂等不降级；
   sso_legacy_at → sso_at_bound（不 blacklisted）；过期吊销行失效；
8. auth_gate 三段投影：pwd_ver（NULL=None / 0=Some(0) / 3=Some(3) / 缺行=None /
   非数值 uid fail-safe=None）+ 租户三态（Active / 停用 Disabled / 超宽限 Disabled /
   缺行 None）+ tid=0 平台租户短路；
9. pwd_ver_incr 事务语义：NULL→1、递增、缺行保守 1、非数值 uid 显式 Err；
10. 集合语义：add 去重 / rem 幂等 / 空集删键 + **revoke_all_for_user 双侧真吊销计数**
    （悬空成员自愈跳过、online 同生共死、索引键删除、无集合用户 0）；
11. scan：glob 匹配 + 过期排除 + max 截断 / max=0 / 无通配符点查退化；
12. ping / info_summary / count_table；
13. revoke_session：blacklist 生效 + online/sso:at 同删 + 重复吊销幂等；
14-15. 纯函数锁：is_expired 边界、is_unique_conflict 三方言报文 + 真错误不误判。

**结果**：`cargo test --lib` **1371 通过 / 0 失败**（1356 + 15）；local_store.rs 行覆盖
**17.57% → 85.14%**；全仓 **行 76.33% → 76.63% / 函数 74.43% → 74.84% / 区域 79.07% → 79.29%**。
fmt --check 0 diff；clippy --lib --tests -D warnings 0 告警。

> 80% 目标登记：剩余 5300 行缺口集中在 sys_tenant/sys_user/sso/sys_backup/scheduler 的
> 深度分支与集成路径，维持"多轮迭代"节奏，后续批次按本批范式（低覆盖×可隔离测优先）推进。

## 五、全链路回归（全部真实执行）

| 门禁 | 结果 |
|---|---|
| 前端 `vue-tsc --noEmit` / `eslint .` | 0 错误 / 0 告警 |
| 前端 `vitest run` | **82 文件 / 1126 通过 / 0 失败**（含修复后 TopNav 12 例） |
| 前端 `vite build`（生产） | 绿（依赖升级兼容性证伪） |
| perf-budget / duplicate-deps | 6/6 ✅ / 0 重复 ✅ |
| 后端 `cargo fmt --check` | 0 diff |
| 后端 `cargo clippy --lib --tests -- -D warnings` | 0 告警 |
| 后端 `cargo test --lib` | **1371 passed / 0 failed** |
| seed_diff / a11y / deep-e2e | 本轮无 schema/种子/views 结构改动，基线沿用（b66/b67 实测口径） |
| e2e 全量 main.mjs | **1204 / 1204 通过 / 0 失败（EXIT=0，29m47s）**；后端重启（新进程 StartTime 19:38 已核）后全量复跑；窗口内 console 网络错误 9 条均为负路径用例预期探针（403 注册关闭 / 401 失效凭据 / 400 负参）；残留自清理 1276 行 + 上传残留 5 文件 11MB |
| GitHub Actions | **双仓双绿**：vue `980b239` CI + Security Scan 均 success（b67 红 → b68 绿，修复在真实 CI 核验）；axum `dabc6f0` CI + Security Scan 均 success |

## 六、悬挂提交核查与 git 收尾

- 三仓 `git fsck --no-progress --dangling` + `stash list`：**0 悬挂对象 / 0 stash**（批六十四剪枝后持续保持干净）；本轮无悬挂提交需合并。
- 意外产物处置：首轮 `pnpm install` 误跑根仓（纯文档仓）生成空 `package.json`/`pnpm-lock.yaml`（untracked），已删除。
- 提交：vue `980b239`（TopNav 根因修复 + 依赖续盘）/ axum `dabc6f0`（LocalStore 15 例 + DDL 抽取同源）/ root `1547f2b`（台账 + 基线同步 + gitlink）；vue/axum 四远端（origin/labs/github/gitee）全推成功。
- CI 终验：**双仓 CI + Security Scan 四绿**（上表 §五）。


## 七、方法论沉淀

1. **测试禁整体替身 window/document 等宿主对象**：spread 浅拷贝对 jsdom 成员位置/时序
   脆弱（CI 与本地产 rAF 回调时序差 ⇒ 假绿/假红）。范式：一律 `spyOn` 单成员替身 +
   `afterEach(restoreAllMocks)`。
2. **audit 目标版本必须回上游 registry 核实存在性**：b64"braces@3.0.4 镜像未同步"实为
   **版本号不存在**（latest=3.0.3）——钉版前先查 dist-tags，404 ≠ 未同步。
3. **低覆盖模块优先级 = 部署形态权重 × 可隔离测性**：local 档是单机默认主路径，
   集成测试却全走 redis 档——"测试档位 ≠ 部署默认档位"的盲区要用覆盖数据反查。
4. **测试建表必须与生产兜底同一 DDL 源**（create_shared_store_tables 抽取范式），
   schema 等价性总锁是这层保障的回归锁。

