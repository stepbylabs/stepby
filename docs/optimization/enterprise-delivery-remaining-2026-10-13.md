# 企业级交付剩余工作盘点与处置（2026-10-13，批六十四）

> 起因：福哥指令「深入分析所有剩余工作是否有更优方案 → 执行全部剩余工作的优化修复 →
> 回归验证 → 更新文档 → 悬挂提交 → git」。
>
> 方法：逐项回代码/回库取证（不依赖文档自述），对每条"疑似剩余项"给出**现状真值 + 更优方案判定 + 处置**。
> 结论：**v0.2.0 基线已达企业级**（六门禁全绿 + CI/Security/Release/smoke/checksums 全通 +
> G-01~G-16 缺口全闭环）。本轮实际可执行的剩余项为 4 类：2 处新发现加固（R-1 代码 / R-2 测试）+
> 3 项决策落地（D-1~D-3）+ 文档漂移订正；其余 P1 属环境内运维动作、P3 属触发式立项，不在本轮代码范围。

## 一、本轮新发现的真实缺口（代码修复）

### R-1【已修】多实例 + `[rate_limit].mode = local` 无启动自检 ⇒ 配额静默放大 N 倍（M-8）

- **现状取证**：`[scheduler].replicas > 1` + `cluster_mode = auto` 有启动 WARN（`scheduler/mod.rs:276`）；
  `[cache].mode = local` + 多实例有启动 WARN（`initialize/helpers.rs:13` `init_cache_mode_guards`）；
  **唯独 `[rate_limit].mode = local`（默认）+ 多副本无任何自检**——`deploy/README.md §7.1` 只以
  文档"必须置 redis"提示，未做机器自检。与 WF-2 / §4.2 同族缺口（"配了不生效/静默退化"）。
- **影响**：进程内令牌桶在多副本下各实例独立计数，攻击者轮询不同副本即可把配额放大 N 倍
  （长期登记的 M-8 限制），而运维**在日志里看不到任何提示**。
- **更优方案判定**：不做"进程内探测副本数"（该结论此前已被否掉——副本数无法在进程内可靠探测），
  沿用既有 WF-2 范式：由部署方如实声明 `replicas`，启动期做**纯函数判定 + WARN**。
- **落地**：
  - `initialize/helpers.rs` 新增 `init_rate_limit_guards(&Settings) -> bool` +
    纯函数 `rate_limit_local_multi_instance_misconfigured(replicas, mode)`（判定与副作用分离，可单测证伪）；
  - `initialize/mod.rs` 2.6 段接线（settings-only，DB 之前）；
  - `initialize/tests.rs` 新增 `rate_limit_guard_tests`：四象限矩阵（多实例×local/redis、单实例×local/redis）
    + 默认档位（`replicas=1` + `local`）不触发——**锁住"缺省值 = 现状 = 安全态"**；
  - `deploy/README.md §7.1` M-8 条 + `config/config.toml.example [rate_limit]` 同步注明自检与处置。
- **关闭态安全**：默认 `replicas = 1` ⇒ 不触发，对存量单实例部署**零行为变更**。

### R-2【已修】provider 本地监听测试受环境代理污染 ⇒ 假失败/假绿（测试稳健性）

- **现状取证**：本机/企业环境设 `HTTP_PROXY`/`HTTPS_PROXY` 时，`reqwest` 默认**尊重环境代理**，
  把发往 `127.0.0.1` 的请求也交给代理 ⇒ `im_robot_provider`（钉钉加签投递）与
  `sms_provider`（generic 500 负例）两个"本地 listener"用例连接失败（实测 `cargo test --lib`
  `1349 passed; 2 failed`；设 `NO_PROXY=127.0.0.1` 后即全绿 ⇒ 定性为**环境性**，非代码缺陷）。
  CI 无代理故不暴露；但**本地开发/企业网络下会随机红**，且负例用例可能"因代理失败而假绿"。
- **更优方案判定**：**不改生产客户端**（生产出站经企业代理是合法需求，`::new()` 继续尊重代理），
  改**测试注入**——测试模块可访问父模块私有字段 `http`，用显式 `.no_proxy()` 客户端构造 provider。
- **落地**：`im_robot_provider.rs` / `sms_provider.rs` 两测试模块各加 `local_client()`
  （`.no_proxy()` + 10s 超时），替换 7 处本地 listener 用例的 `::new()` 构造；
  **在保留代理变量的环境下复跑 6/6 + 10/10 全绿**（证明修复生效，非靠环境变量绕过）。

## 二、P0 决策落地（原"待拍板"三项）

### D-1【定案】`sys.account.captchaEnabled` 默认值 = 种子 `true`（安全默认）

- **现状真值**（回库取证）：种子库（新装）= `true`；本地/e2e 运行库 = `false`。
  e2e 套件内建 `restoreCaptchaDisabled()`（`main.mjs:17569`）——功能 51-55 会临时置 true 测验证码链路，
  用例尾部**主动恢复 false**，即运行库的 false 是 e2e **有意维持**的便利态。
- **更优方案判定**：**种子保持 `true`**——登录验证码默认开启是防撞库的**企业级安全默认**
  （与 RuoYi 上游一致，且 `auth_service::is_captcha_enabled` 对"配置缺失/读取失败"亦 fail-safe 返回 true）；
  改为 false 会削弱交付默认姿态，**否决**。e2e 侧继续显式维持 false（其用例卫生已闭环）。
- **落地**：
  - `scripts/seed_diff.py`：新增 **K5 有意运行态覆写** 分类（`INTENTIONAL_OVERRIDES`），
    把 captchaEnabled 从"PENDING 待拍板"移入 informational 豁免——**不再计入待拍板**；
  - `AGENTS.md` 门禁表 seed diff 行同步（K5 登记，去掉 PENDING 口径）；
  - `config/config.toml.example` 运维提示段补"captchaEnabled 种子 true = 安全默认 + 关闭方式"。

### D-2【定案】`sys_role.custom_sql` —— 已实现为受限白名单解析，**不开放写入入口**

- **现状真值**（回代码取证）：字段**非预留**——
  - 实体 `entity/sys_role.rs:38` 注释明确"运行时由 `common::custom_scope` 白名单解析为参数化条件，绝不拼接裸 SQL"；
  - `common/custom_scope.rs` 实现严格文法解析（状态机切分 + 载荷显式拒绝 + 列白名单 `USER_CUSTOM_COLUMNS` +
    参数化 + fail-closed），**有 14+ 单测**；
  - **消费面真实存在**：`sys_user_service`（列表 + 导出）对 `data_scope="2"` 角色附加 custom_sql 条件；
  - **写入面无入口**：`handler/`、`dto/` 全仓 grep 无 `custom_sql` 写入路径；`sys_tenant_service` 建租户角色时
    `custom_sql: Set(None)`。
- **更优方案判定**：**维持"不做自由 SQL 写入 UI"**（安全反模式：注入面/横向越权面全开），
  但**订正文档口径**——不是"不实现/预留"，而是"**已实现为受限白名单解析（纵深防御），有意不开放写入入口**"。
  数据权限精细化由 **DP-01 结构化规则引擎**（`sys_data_rule` + `sys_role_data_rule`，§5.53 已落地）承担。
- **落地**：订正 `link-audit-2026-10-05.md §5.38-8` 的过时结论（原写"不实现/预留"）；
  本台账登记准确状态。

### D-3【定案】平台普通角色（role 2）F 按钮授权 —— 维持"查询只读"安全默认

- **现状真值**（回库取证）：`sys_menu` F 按钮共 **172** 个；**零角色持有 134** 个；
  role 2（`common`）持有 94 项菜单，其中 F 按钮 36 个，**全部为 `:query` 型**（用户/角色/菜单/部门/岗位/字典/参数/公告/操作/登录查询）。
- **更优方案判定**：**维持现状**——平台管理动作（新增/修改/删除/授权）属超管域，
  普通角色"可见页面 + 仅查询按钮"是**合理安全默认**；租户角色的 F 按钮走**套餐白名单独立路径**初始化，
  不受影响。批量开放会扩大平台面误操作/越权风险，收益为负。
- **落地**：本台账登记设计决策（防后续审计重复怀疑）；无需代码改动。

## 三、P1 上线前运维动作（代码侧已就绪，环境内执行）

> 均已在 `deploy/README.md §7` / `§7.1` 成文，**属运维执行项**，非代码缺口：

| # | 动作 | 依据 |
|---|---|---|
| 1 | 多实例：`[scheduler].cluster_mode="leader"` + `[rate_limit].mode="redis"` + `[scheduler].replicas` 显式声明 | §7.1（WF-2 / M-8；**本轮新增 M-8 启动自检**） |
| 2 | 反代：`server.trusted_proxies` 白名单（多租户域名链路，启动 `tenant_host_chain_self_check` 自检）+ TLS + 关闭 `docs_enabled` + Prometheus 接入告警 | §7.1（MT-4） |
| 3 | 租户域名证书实际签发（ACME webhook 集成点已就绪） | §7.1（MT-5） |
| 4 | pg/mysql 生产规模 EXPLAIN 复核（容器已实测） | §7.1（MT-6） |
| 5 | `.env` 密钥卫生（`JWT_SECRET` ≥32）+ 默认账号改密 | §7 |

## 四、P2 工程硬化

| # | 事项 | 处置 |
|---|---|---|
| 1 | 前端 dev 依赖 25 high（brace-expansion 族） | 【批六十四续轮更新】brace-expansion 已由 dependabot 周更修掉（lockfile 1.1.21/2.1.7 均 ≥ 修复版）；续轮以官方源 audit 全量重盘（65 = 9 low/35 mod/21 high），**12 条同 major 修复**经 pnpm-workspace.yaml overrides 精准钉版落地（65→45，high 21→13）——braces@3.0.4 因 npmmirror 未同步暂缓（CI frozen install 走镜像，404 实证）；剩余 13 high 全为 major 跳级老树（svg-baker 的 braces@2/micromatch@3/postcss@5、eslint 树 postcss-selector-parser@7，禁盲改交上游）+ quill low 无上游补丁挂待 |
| 2 | `rsa` RUSTSEC-2023-0071 | 已定性豁免（全仓零 RSA 解密，仅 SSO RS256 签名）；`deny.toml` 理由在案，持续监控上游 |
| 3 | **TESTING.md 文档漂移** | 本轮**全量刷新**至现行基线（见 §五） |
| 4 | 覆盖率（Rust lib 76.36% 行 / Vue 55.79% 行，2026-10-14 llvm-cov/v8 基线） | 首批补测已落（request/theme/Breadcrumb/index 22 用例，Vue +3.2%）；达标（Rust 80%/Vue 65%）为多轮迭代目标——llvm-cov 工具链已验证可用 |

## 五、文档漂移订正清单（本轮）

> **b71 对账（2026-10-16）**：本节所列"现行基线"已被后续批次推进，且其中一项是错的——
> e2e 142 features / **1211 断言**、**deep-e2e 86 模块 / 1053✅（原记 1029/2106 均不可复现，
> b71 以全量单轮 + 分 6 段求和 + `record(` 调用点总量 1167 三重对账证伪，见 RUN-RECIPE §3.57.6）**、
> a11y 560、**vitest 87 文件 / 1096 例**、**后端 lib 1394 / integration_tests 270**；
> §四表第 4 项的 "Vue 55.79% 行" 亦为旧口径（b70 起全 src 默认口径实测语句 67.50% / 行 68.55%，
> b71 覆盖率复跑值以 `AGENTS.md` 门禁表为准）。正文保留作 2026-10-13 当时的快照。

- `TESTING.md`：仍写 "50 features / 400 checks、vitest 768" ⇒ 刷新为现行基线
  （e2e **135 features / 1173 断言**、deep-e2e **84 模块 / 1029✅**、a11y **560**、
  vitest **973**、后端 lib **1349**、集成 **262**）。
- `docs/optimization/link-audit-2026-10-05.md §5.38-8`：custom_sql 结论订正（见 D-2）。
- `AGENTS.md` 门禁表：seed diff 行 K5 口径。
- `deploy/README.md §7.1` + `config/config.toml.example`：M-8 自检 + captchaEnabled 安全默认。

## 六、P3 触发式立项（维持挂起，非本轮范围）

- G-14 国密 SM4（信创触发，落地形态已定稿：`enc4:sm4:k1:` 信封前缀 + `enc.algorithm` 配置位）；
- G-15b 移动端/小程序（按需）；
- F-MW-4 `oper_log` 快照同步（维持一致性设计——异步化破坏 before 语义）；
- `oper_log` 审计批量路径（缓——批量化破坏 chain_hash 链可验证性）；
- `sys_report_board.enabled` 沉睡字段（依赖 v2 看板共享场景）。

## 七、悬挂提交核查与处置

- **核查**：三仓 `git fsck` + `stash list` + `status`。root / stepby-axum 干净（无 dangling、无 stash）；
  **stepby-vue 发现 10 个 dangling commit**（全部为 `WIP on main: <sha>`，时间戳 2026-10-12，
  `stash list` 已空 = 孤儿 stash 残骸）。
- **定性（逐文件比对 main）**：10 个 WIP 共涉 26 个变更文件，逐 blob 与 main 比对——
  4 个测试文件与 `CHANGELOG.md` 与 main **逐字节一致**；其余差异经 `git diff <wip>:f main:f` 取证，
  唯一实质差异为 **prettier 重排**（如 `frontendErrorReporter.ts` 的数组字面量换行），
  **内容语义等价** ⇒ 全部已被正式提交超越（对应批五十四~批六十的正式提交均在 main 历史中）。
- **处置**：`git reflog expire --expire=now --all && git gc --prune=now` 剪枝（10 → 0），
  剪枝后 main/分支/远端 ref 完好（与批四十八同款处置，precedent 一致）。
- **结论**：无"未合并的真实工作"悬挂——不需合并，只需剪枝。

## 八、回归验证结论

| 门禁 | 结果 |
|---|---|
| 后端 `cargo fmt --check` | PASS（0 diff） |
| 后端 `cargo clippy --all-targets -- -D warnings` | exit 0（零 lint 警告） |
| 后端 `cargo test --lib` | **1351 passed / 0 failed**（1349 基线 + 2 新守卫用例） |
| 前端 `vue-tsc --noEmit` / `eslint .` | 0 错误 / 0 警告 |
| 前端 `vitest run` | **69 文件 / 976 通过** |
| 种子漂移审计 `seed_diff.py` | **漂移 0 / 豁免 30 / PENDING 0**，EXIT=0 |
| e2e 全量 `main.mjs` | **1173 / 1173 通过 / 0 失败**（EXIT=0，窗口后端零 ERROR） |
| 生产核对清单 | `deploy/README.md §7`（P1 运维项，代码侧就绪） |
| 公开仓 CI（GitHub Actions） | **双仓双绿**：axum `a776405` CI + Security Scan 均 success；vue `44c8b2a` CI + Security Scan 均 success |

> 说明：首轮全量 e2e 出现 6 项失败（功能 3/17/60/66），取证为**负载型偶发**——
> 证据含 `503 数据库连接获取失败`（SQLite 单连接池在 31 分钟长跑下的争用）与备份操作超时；
> 这 4 个功能**单跑 36/36 全绿**，随后全量复跑 **1173/1173 零失败**，三判据（时间点/负载/干净复跑）成立 ⇒
> 环境性，非代码回归。

## 九、方法论沉淀

1. **"同族缺口收散点"要收干净**：WF-2（scheduler）与 §4.2（cache）都有多实例自检，唯独
   rate_limit 漏掉——**新加任一"部署形态 vs 配置"守卫时，须同时 grep 全部同族段**（本项即由此发现）。
2. **"待拍板"项要落到分类，而非长期悬空**：seed_diff 的 PENDING 机制会把已定案的项一直挂在
   "待拍板"，掩盖真实漂移信号——定案后应**显式迁入 informational 分类并注明决策**。
3. **审计文档会滞后于代码**：custom_sql 的"不实现"结论早于其 `custom_scope` 白名单落地——
   引用审计结论前必须**回代码取证**（本项目反复验证的铁律）。

---

## 十、批六十四循环测试深化（2026-10-13 晚，续轮实录）

以「页面 × 按钮 × 覆盖度盘点」驱动的 e2e 循环加深轮，连带修复三个真实缺陷：

| # | 缺陷 | 级别 | 修复 | 回归锁 |
|---|---|---|---|---|
| R-3 | `tab.refreshPage`/`closePage` 把同步 action 当 Promise（`delCachedView(...).then`）——顶栏「刷新当前页」全局动作**必然崩 /500**，且错误在返回 Promise 前同步抛出、调用方 `.catch()` 兜不住；生产 ErrorBoundary 静默吞错零诊断信号 | P0 UX | tab.ts 同步调用后构造 Promise；App.vue 错误边界补 `errorReporter.report` | F136⑧ + `plugins/tab.test.ts` |
| R-4 | observability 页 local 档把「无 Redis」渲染成 `0s/0 B/0`（不适用误呈现为真实 0） | UX 误导 | 后端 `RedisStats.storeKind` 单点判定下发；前端 `isRedisStore` 消费 + 档位提示 | F136⑥ 双档判定 |
| R-5 | **useCrudTable 重置失效**（波及全部 URL 同步页）：AppMain 按 `route.fullPath` 重挂载（P1 设计）× `syncUrlQuery` 写 URL × `restoreQueryFromUrl` 回填 ⇒ 重挂载实例的 EP form-item `initialValue` 被污染为搜索值 ⇒ `resetFields()` 只会"重置回搜索值"。35 个 useTemplateRef 页面同模式 | P1 UX | useCrudTable 在 URL 恢复**前**快照干净默认值（WeakMap），resetQuery 显式恢复；导出 `resetQueryDefaults()` 供 13 个本地 shadow 页接入；user/index 显式清键；顺带修 `syncUrlQuery` 的 `params=[object Object]` 垃圾参数 | `useCrudTable.test.ts` ×2 + F137⑤ |

配套：e2e 新增 F136-140 五个页面级用例（30 断言）；verify-nick-edit.mjs 手机号时间戳化；
后端 `m20261013_000001_normalize_menu_del_flag` 迁移 + initialize 幂等兜底（`del_flag 1→2` 归一，
批十四遗留写入与应用约定 `2` 分裂——"已删"语义单值化，直连 API 取回已删菜单的口子闭合）。

**验证（本轮回填）**：后端 fmt/clippy 0 + lib **1352**；前端 typecheck/eslint 0 + vitest **984（70 文件）**；
seed_diff **漂移 0 / 豁免 30 / PENDING 0**（del_flag 归一双库路径一致）；e2e 全量见 §3.55 回填。

**e2e 时序纪律沉淀（本轮实证）**：触发 fullPath 变化的动作（搜索/重置）后页面 out-in 重挂载，
下一动作前必须等新实例按钮就绪（`_visible`），否则 evaluate 点击落在 detached 节点被静默吞掉；
搜索/重置断言以**列表请求参数**为取证（waitForResponse），固定 sleep 在深链慢挂载时两侧假失败。

**环境风暴取证增强**：本轮全量首跑 15 项失败，F135③ 直接采样到 **64 个 503**
（`/getInfo`、`/getRouters`、`/monitor/frontendError/report`）= SQLite 连接风暴（后端重启后立即
全量的启动期负载）；失败功能单跑 **59/59 全绿** ⇒ 三判据（时间点/负载/干净单跑）成立，环境性非回归。

---

## 十一、批六十四续轮（2026-10-14 凌晨）：剩余项深审与收尾

**R-5 深审追加（params 容器隔离）**：addDateRange（utils/stepby.ts:106-110）对 `search.params`
**就地写键**——快照若与 queryParams.value 共享该引用，运行期写入同步污染快照。
当前调用图下 addDateRange 每次全量覆盖同键（range 空写 undefined）可自愈 ⇒ 无活跃缺陷；
但落地零成本防御隔离：快照对 params 容器独立拷贝（snapshotQueryDefaults）+ resetQueryDefaults
将 params 总是恢复快照时点态。单测：就地写键污染场景回归锁（首版红→修正恢复语义后绿，48/48）。

**P2-1 依赖安全收尾**：官方源 audit 全盘（65 = 9 low/35 mod/21 high）——brace-expansion 已被
dependabot 修掉；12 条同 major 修复经 pnpm-workspace.yaml overrides 钉版（65→45，high 21→13）；
剩余 13 high 定性：svg-baker 老树（braces@2/micromatch@3/postcss@5）、eslint 树
postcss-selector-parser@7（major 跳级禁盲改）+ quill low 无上游补丁。教训：pnpm 11+ 不再读
package.json 的 pnpm 字段（WARN 实证），overrides 家在 pnpm-workspace.yaml；npmmirror 镜像
同步滞后会卡 frozen install（braces@3.0.4 404 实证），钉版前须核镜像同步状态。

**axum origin 补推（批六十三遗留收尾）**：axum 仓缺 origin（gitcode bmate 归档线，20MiB
当时网络受阻）；补配 remote 并完成全史推送——bmate 旧 main（bb86565，重写前废弃线）先锚定
`backup/old-rewritten-line-bb86565` 再强推对齐全史（4ec7d9a）；两仓 v0.2.0 tag 补推 origin 存档。

**运行残留**：seed-check.db（seed_diff 审计库，gitignore 已覆盖）清理；e2e 临时脚本清理。
