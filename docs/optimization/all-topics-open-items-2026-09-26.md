# 三专题（多租户 / SSO / workflow）全量复核与未执行项总台账

> **生成时间**：2026-09-26
> **触发**：福哥指令"重新核查分析多租户、sso、workflow 的方案是否还有没执行的地方？每个章节都需要核查分析……将文档中的所有未开始执行的项和分析出来需要后续处理的项详细信息记录到新的文档"。
> **本文定位**：三专题**唯一汇总入口**——把散落在蓝本 / 终稿 / 两份待办台账 / 测试与门禁文档中的"未开始执行项 + 需后续处理项"**合并、去重、回代码取证后**统一登记。原文档保持原状（本文只引用、不替代），逐条给出**现状 / 证据 / 判定 / 影响 / 前置 / 建议 / 体量**。

---

## 0. 口径、核查方法与总览

### 0.1 核查对象（文档全集）

| 专题 | 权威文档 | 配套台账 | 辅助 |
|---|---|---|---|
| 多租户 | `topic-multitenant-sso-audit-2026-09-23.md`（蓝本，§一…§三十二，225KB） | `multitenant-pending-items-ledger-2026-09-25.md`（101KB） | `topic-sso-multitenant-final-audit-2026-09-23.md`、`tier2-filter-matrix-2026-09-25.md`、`menu-id-registry.md`、`tenant-audit-report.md` |
| SSO | `topic-sso-multitenant-v4-final-2026-09-23.md`（终稿，§1–§15） | 同上（§5.1 D1–D11 逐项复核） | `topic-sso-multitenant-final-audit-2026-09-23.md`（S1–S5 / D1–D10 / 残余风险）、v2/v3 逐版 |
| workflow | `topic-workflow-approval-final-2026-09-23.md`（收口版，§1–§8，133KB） | `workflow-pending-items-ledger-2026-09-26.md`（68KB） | v2/v3/v4 逐版、`RUN-RECIPE.md` |

> NL2SQL（`topic-ai-nl2sql-*`）不属本次三专题，但因台账 §5-X-2 与 P3-1 交叉引用，纳入 §4 登记。

### 0.2 核查方法（本轮真实执行，非编译式摘抄）

1. **逐章过文档**：蓝本 §一–§三十二、终稿 §1–§15、workflow §1–§8 逐章扫描"待实施/待优化/待决策/前置/挂账"标记；对台账 §1–§9 逐表读。
2. **回代码取证**（不采信文档自陈）：Grep/Read 后端 `stepby-axum/src`（entity/repository/service/handler/router/middleware/initialize/migration/templates）、前端 `stepby-vue/src`、`scripts/tenant-audit-allow.json`。
3. **工具实测**：本轮真实复跑
   - `node scripts/tenant-audit.mjs --full` → **`R1=61, R3=10, R6=1, R8=7`，`R2/R4/R5/R7=0`，`R8.1–R8.7` 全 PASS**（报告落 `docs/optimization/tenant-audit-report.md`，2026-09-26T10:16:36Z）
   - 三仓 `git fsck` 悬挂提交 = **0**
4. **可证伪性**：凡本文判定"已闭环"的，均给 `文件:行`；凡判定"未落地"的，均给可复现的检索方式。

### 0.3 状态分类（本文统一口径）

| 标签 | 含义 | 处置 |
|---|---|---|
| 🔴 **未落地** | 文档要求做、代码确无对应实现，且**未**被定案关闭 | 需排期 |
| 🟠 **部分落地** | 主体已落地，附带子项或缺回归锁 | 需补尾 |
| 🟡 **前置未具备** | 依赖运维/部署/产品前置，代码侧已就绪或明确不进本仓 | 转交/待拍板 |
| ⚪ **定案不做** | 文档已显式定案"不修/需求驱动"，属**登记项非缺口** | 仅需文档回填 |
| 🔵 **文档失真** | 文档与代码真值不一致（过期快照、自相矛盾、表未回填） | 纯文档订正 |
| ⚫ **登记接受** | 工具有候选但已逐条给出接受理由（如 R3 键命名空间） | 无需动作 |

### 0.4 总览（本轮结论）

| 专题 | 🔴未落地 | 🟠部分落地 | 🟡前置未具备 | ⚪定案不做 | 🔵文档失真 | 结论 |
|---|---|---|---|---|---|---|
| 多租户 | **0**（代码项） | 1（R1 未复核债） | 4 | 3 | **5** | **代码侧已全部收口**；剩余为审计器未复核债 + 文档失真 + 运维前置 |
| SSO | **0** | 0 | 2 | 6 | **2** | **D1–D11 全部有定论**（已落地 3 / 收口 2 / 定案不做 5 / 运维 1） |
| workflow | **0** | 0 | 1 | 2 | **3** | **W/S/D/O/I/N 全闭环**；剩余为文档失真 + 单实例部署前置 |
| 跨专题 | — | — | — | 1 | — | NL2SQL 全专题 0 代码（业主声明暂缓） |

> **一句话结论**：三个专题的**代码实现均已收口**（无"文档要求做而代码没做且未定案"的项）。本轮真正的"后续处理"集中在三类：**① 审计器 R1 剩余 61 条 medium 候选从未逐条复核**（唯一有实质风险敞口的项）；**② 14 处文档失真**（含 1 处与现行设计相反的旧结论）；**③ 4 项运维/部署前置**。
>
> **⚠️ 上述结论已由 §0.5「执行结果总表」订正**（2026-09-26 第十批 / 第十一批全部执行完毕）。

---

## 0.5 执行结果总表（2026-09-26 第十批 / 第十一批收口）

> 本节为**权威状态**：本文 §1–§5 的"未执行/待处理"逐项在此回填执行结果；
> 原章节作为当时的分析记录保留（与两份台账"保持原状 + 顶部状态块"的惯例一致）。
> 逐项取证见 `multitenant-pending-items-ledger-2026-09-25.md` **§8.14 / §8.15**。

| 项 | 状态 | 落点 / 证据 |
|---|---|---|
| **MT-2 / X-1**（R1 61 条 medium 复核） | ✅ **已闭环** | 122 处调用点机械扫描 + 无关键词者逐处人工读码 ⇒ **60 条按四类接受**（`tenant-audit-allow.json` 的 `queries` + `notes-R1`）、**1 条死代码删除**（`SysUserRepository::find_page_filtered`）；实测 **R1 61 → 0**。**并新发现修复 2 处跨租户写缺口**：`assign_user_roles` 未校验被授角色归属（跨租户提权）、`add_user`/`edit_user` 的 `post_ids` 无租户校验（岗位回显泄漏）；回归锁 `integration_tests/tenant_binding_guard.rs` + **反向验证**（移除守卫即变红） |
| **MT-3 / X-5**（R3 10 前缀） | ✅ **已登记** | `tenant-audit-allow.json` 的 `redisKeys`（键为**不含冒号**的前缀字面量）+ `notes-R3` 逐类理由；实测 **R3 10 → 0** |
| **MT-4**（反代可信环境） | ✅ **已加固 + 已实机验证** | 启动自检 `initialize::tenant_host_chain_self_check`：`trusted_proxies` 为空且存在**可解析**域名绑定时打 WARN（口径与 `find_active_by_domain` 逐条一致：`del_flag='0' AND status='0' AND verify_status='1'`）＋可证伪单测（含"停用/未验证不计入"）。**实机已验证**：临时清空白名单 + 播种 1 条可解析域名 → 启动实测打出该 WARN（`active_domains=1`）→ 现场已还原。部署项已入 `deploy/README.md §7.1` |
| **MT-5**（ACME 证书） | ✅ **应用侧已提供集成点**（批次 C，默认关）；签发仍属运维 | 按准则⑥由"不进本仓"改为**输出证书需求**：`[acme] mode = webhook` 时域名状态迁移推送 `cert.issue` / `cert.remove`（HMAC-SHA256 签名），由运维脚本/网关触发签发；证书签发本身仍属网关职责。见 `deploy/README.md §7.1`（certbot / acme.sh / Traefik 三配方） |
| **MT-6**（pg/mysql EXPLAIN） | ✅ **已实测** | 真容器（`stepby-postgres`/`stepby-mysql`）等价表 + 同款索引 + 倾斜造数 + `EXPLAIN`：**无缺陷**；复现脚本 `scripts/verify/mt6-tenant-index-plan-{pg,mysql}.sql`，口径见 `deploy/README.md §7.1` |
| **MT-7**（`system:backup:` 只读拆分） | ✅ **已裁决并落地**（批次 A） | 三档能力位 `backup.visibility = off \| view_only \| full`（默认 `off` = 现状零变更）；`view_only` ⇒ 仅 `list`/详情、下载/恢复/删除恒 403，`full` ⇒ 追加下载；写面不属任何档位。旧键 `backup.readonly_visible` 已更名（旧 `on` ⇒ `view_only`）。见 §MT-7 |
| **MT-8**（蓝本失真） | ✅ **已订正**（13 处，超出原 5 处） | 原 5 处（§4.3×2 / §5.1 / §5.2 / **§5.3「dept 树根=租户」**）+ 本次另订正：顶部"多租户尚未实施"声明、**§32.2 三行**（workflow"11 项待实施"/§8 待拍板/tenant-audit"待提交"）、§1907、§1252、§917 |
| **MT-9**（审计文档失真） | ✅ **已订正**（5 处） | §5.2 S1–S5 状态回填、§5.3 D 批次回填 + **补 D11 行**、§5.4 残余风险 1 按 D1 定案改写、**§8.1 S1–S6 全闭环** + "唯一悬置验证项"订正 |
| **MT-10**（需求驱动登记） | ✅ **大部分已落地**（批次 1b/1c + 批次 4） | E-6 租户自助域名（批次 1c ✅）/ F-6 业务页归属列（批次 1b 做成 `[ui].show_tenant_column` 开关 ✅）/ E-7 tenant_code 登录页（✅ 已落地）/ P1-2 ✅ / **NL2SQL 仍范围外**（业主明示"以后做专项分析"）。详见 §MT-10 |
| **MT-11**（多租户台账 §7） | ✅ **已回填** | §7 加状态抬头 + 每行 `✅ 已执行` |
| **SSO-8**（终稿尾注） | ✅ **已订正** | 终稿 `:404` → "§14 实施表 + §13-F1 已全部实施；S1–S5 已闭环；剩余为 §14 #24 需求驱动（D1–D11）" |
| **WF-1**（workflow 台账 4-10 ❌） | ✅ **已订正** | `4-10 gen_table 模板 ✅（W-18 已实施，2026-09-26 第四批）`，消除与 X-1 的自相矛盾 |
| **WF-2**（单实例扫描锁） | ✅ **已升级为集群模式开关**（批次 1a） | 多实例置 `[scheduler].cluster_mode = "leader"`（`auto` 缺省 = 沿用历史开关 ⇒ 零行为变更）；见 `deploy/README.md §7.1` |
| **WF-3**（workflow 台账 §8） | ✅ **已回填** | §8 加状态抬头 + 每行 `✅ 已执行` |
| **X-2**（14 处文档失真） | ✅ **已订正（实为 19 处）** | 蓝本 13 + 审计文档 5 + 终稿 1 + `menu-id-registry.md` 1 + 两份台账 3（见 §8.15-C） |
| **X-3**（NL2SQL） | ⏸ 范围外（登记） | 业主声明"AI 本体暂缓"；启动需重新立项 |
| **X-4**（运维前置 4 项） | ✅ **已汇总进上线检查清单**（批次 4 补齐告警与可选开关） | `deploy/README.md §7.1`（MT-4 / MT-5 + **ACME webhook 三配方** / MT-6 / WF-2 + `replicas` 自检 + **SSO-6 四条告警规则** + **批次 D 三个 SSO 可选开关**）；`deploy/prometheus/rules.yml` 新增 `stepby-sso` 规则组 |
| **X-6**（**本轮新发现**：GAP-C） | ✅ **已根治** | OAuth 自动建号原**无条件绑定平台普通角色**（`role_id=2, tenant_id=0`）⇒ 租户供应商下形成"租户用户 → 平台角色"**跨租户引用**。改为 `sys_tenant_service::resolve_default_role_for_tenant`：平台 → 平台普通角色（不变）；租户 → `{tenant_code}_common`（不存在则**幂等创建**，菜单 = 平台普通角色菜单 ∩ 可授予 ∩ 套餐白名单）；租户不存在/创建失败 → **不绑定**（fail-closed）。回归锁 4 例 + 反向验证 |
| **X-7**（**本轮新发现**：审计器 R9） | ✅ **已加固** | R1 白名单按 `file::fn` **函数级**豁免 ⇒ 60 个方法**永久免检**，"R1=0"有**假绿**风险。新增 **R9「白名单函数调用点复核锁」**：白名单函数的调用点若无 tenant 证据 ⇒ `low` 候选，键含调用方 `file::fn` ⇒ **新增调用点 = 新键 = CI 门禁 FAIL**；43 条逐条甄别后登记 `callSites`（零真缺口；批次 4 增补 1 条类 B ⇒ **44 条**）⇒ `R9=0` 且**保留拦新能力** |

**一句话结论（订正）**：三专题的"未执行项 + 需后续处理项"**已全部结账**——代码侧 0 未落地、文档失真 19 处全部订正、运维/部署前置已落入 `deploy/README.md §7.1`、**批次 A–E 已把原「待裁决 / 待实现」项全部落地**（MT-7 三档能力位、`clear_fields` 显式清空、ACME webhook 集成点、SSO 三可选开关、WF-2 `replicas` 自检 + SSO-6 告警规则 ⇒ `deploy/prometheus/rules.yml`），剩余仅 **MT-1（L3 维持不启用，能力位已具备）/ MT-5 · WF-2（运维执行）/ X-3（NL2SQL 范围外，业主明示"以后做专项分析"）**。

### 0.6 能力位（Feature Flags）批次落地 —— 项目定位「大而全 + 用户可选可配置」的机制化

> 定位重申：本项目是**开源中后台管理系统**，能力要齐备，让使用者**自己选择或配置**。
> **不得**为"安全/省事/收益低"把功能整块砍掉（开源用户会 fork，砍掉等于没做）。
> 落地方式：**能力全备 + 默认安全**（高危能力默认关、配置显式开），用**三层开关**收敛。

| 批次 | 内容 | 状态 | 落点 / 证据 |
|---|---|---|---|
| **0 能力位基础设施** | `sys_tenant_package.features`（JSON）+ 迁移 `m20260926_000010` + `initialize` 幂等兜底 + `common::features`（`KNOWN_FEATURES` 注册表 / `FeatureSet` / `CapabilityUnlockedPerms` 白名单）+ `Settings [features]` 平台层 + 全局注入与启动治理 + `tenant_features_conn` | ✅ **已落地** | 迁移/兜底：`migration/src/m20260926_000010_tenant_package_features.rs`、`initialize::ensure_tenant_package_features`；注册表与合成：`src/common/features.rs`；平台层：`config/settings.rs` 的 `FeaturesConfig` + `config/config.toml.example` 的 `[features]` 段；启动治理：`initialize::init_feature_flags`（全关打 INFO / 有开启项打 WARN 并逐条列出）；前端：`views/system/tenant/index.vue` 的「能力位」对话框（注册表由后端返回，前端**不硬编码** key 清单） |
| **0 三路径接入 + 启动治理** | 授权**拒绝** / 复制**剔除** / 收敛**移除** 三条写入路径全部改为**能力位感知** | ✅ **已落地** | ① `sys_role_service::ensure_menus_filter_coverage` → `ensure_menu_filter_coverage_with_features`；② `sys_tenant_service::tenant_role_menu_ids` 增 `features` 参数；③ `converge_tenant_role_menus` 增能力位面且**不再因 `menu_ids = NULL` 提前返回**（收敛面独立）；④ `set_package_features` 保存后按"绑定该套餐的全部租户"逐个收敛 |
| **0 可证伪回归锁** | 平台是天花板 / 非法输入 fail-closed / 收敛面独立 / 三道校验 | ✅ **已落地** | 单测 `src/common/features.rs`（11 例，含 `narrowed_by` 的"租户不得反向抬高"、白名单逐条匹配、注册表默认恒 `off`）；集成测试 `src/integration_tests/capability_features.rs`（4 例：平台未开 ⇒ 套餐写 `full` 也不生效 / NULL 与非法 JSON 回落 / 三道校验 / `menu_ids=NULL` 时仍回收不可授予菜单） |
| **0 前置修正（本轮新发现）** | `converge_tenant_role_menus` 原**因 `menu_ids` 为空即提前返回** ⇒ 能力位/可授予性收敛面在"不限制菜单的套餐"上**完全失效** | ✅ **已修复** | 两个收敛面改为可独立生效（`Condition::any()` 按需拼接），并加集成测试 ④ 锁死；**这正是"关闭能力位后菜单授权不回收"的真实缺口** |
| **0 审计器同步** | R8.7「授权链路调用门禁」按原函数名 `ensure_menu_filter_coverage(` 匹配 ⇒ 改名后误报（基线 0 → 当前 1） | ✅ **已同步** | `scripts/tenant-audit.mjs` 的判定放宽为 `ensure_menu_filter_coverage(_with_features)?\(`（后者是前者的**超集**，非豁免）；`--full --gate` 复跑 **PASS** |
| **1a 调度锁通用化** | 内置任务（flow 超时扫描 / mmdb 自动更新）的整轮互斥锁原为**各自裸 bool + 手写 SET NX / EVAL 释放**，多实例语义散落两处、无法统一表达"单实例/多实例/每实例都跑" | ✅ **已落地** | 新增 `src/scheduler/cluster.rs`：`ClusterMode`（`auto \| single \| leader \| all`，非法值回落 `auto`）+ `ClusterLock`（统一获取/释放，释放走既有 Lua CAS）；`Settings.scheduler`（`cluster_mode` 默认 `"auto"`、`lock_ttl_secs` 默认 300）+ `config.toml.example` 的 `[scheduler]` 段（含四模式语义表）；两处任务接入 `ClusterLock`（**2026-10-10 批三十补完**：`msg_send_retry`/`report_sub_due`/`chunk_cleanup` 三个先前硬编码 `needed=true` 游离于开关之外的内置任务亦纳入治理，共 5 个任务）。**`auto` 下逐条等价于改造前行为（零行为变更）**：flow 沿用 `[flow].scan_lock_enabled`、mmdb 保持加锁。单测 3 例（解析/回落、`auto` 保持现状、显式模式覆盖 legacy）+ 启动 INFO 治理日志 |
| **1a WF-2 文档同步** | `deploy/README.md §7.1` 的 WF-2 仍写"必须置 `[flow].scan_lock_enabled = true`" ⇒ 与新模式开关口径不一致 | ✅ **已同步** | WF-2 条目改为 `[scheduler].cluster_mode = "leader"`，并写明 `auto` 的等价性；本台账 §0.5 的 WF-2 行同步订正 |
| **1c 租户自助域名（E-6）** | 域名管理原写死"仅平台操作者（tid=0）"，`system:tenant:domain:` 9 项平台专属前缀之一，租户一律 403 —— MT-10 登记为"需求驱动" | ✅ **已落地（能力位门控，默认关）** | 服务层新增 `DomainScope`（`Platform` / `Tenant(tid)`）+ 纯函数 `scope_from_features` / `effective_list_filter` / `ensure_tenant_write_allowed`：关闭态租户一律 403（= 现状）；开启态租户仅**本租户**、且**只能新增自定义域名**（子域名免验证 ⇒ 放给租户等于允许无验证占用任意主机名，host→tid 劫持）；显式传他租户 id 一律 403（**不静默降级**）。落点：`src/service/sys_tenant_domain_service.rs` |
| **1c 真实入口（防假功能）** | 能力位开启后租户侧**无任何可达入口**——现有域名管理入口是「租户管理页 3700 内的抽屉」，而 3700 是平台专属菜单 | ✅ **已补** | 新增 `menu-id-registry.md`「新增大模块 3900 起」段位：C 页面 3900「我的域名」+ F 按钮 3901-3904（迁移 `m20260926_000011` + `initialize::ensure_domain_self_service_menu` 双写）；前端抽出 `TenantDomainPanel.vue`（平台抽屉/租户自助页共用）+ 新页面 `views/system/tenant/domain/index.vue`；自助模式隐藏子域名选项并强制 `domainType='1'` |
| **1c 启动治理对称化（本轮新发现）** | `ensure_tenant_role_menu_governance` ① **每次启动**无条件剔除平台专属前缀 ⇒ 能力位开启并授出域名菜单后，**重启即把授权收回**，能力位形同虚设 | ✅ **已修复** | 剔除清单改为能力位感知（`platform_only_prefixes_to_strip` = 全前缀 − 已解锁前缀），并新增**严格对称**的 ①' 回填（把已解锁前缀的菜单授予 role_id=2 作新建租户模板；**不回填存量租户角色**，避免静默扩权）；空清单时跳过 DELETE（防 `perms_like_clause` 空串退化为无谓词 SQL）。（**批次 2 已再升级为 perms 粒度，见下**）。单测 `test_strip_list_only_excludes_fully_unlocked_prefixes` 锁"整前缀免剔必须全量收录"（以 `middleware/permission.rs` 源码为真值） |
| **1c 回归锁** | 关闭态安全 / 平台不受影响 / 行级归属 / 子域名限制 | ✅ **已落地** | 单测 4 例（`sys_tenant_domain_service::tests`：能力位关闭 403、`DomainScope::allows`、列表过滤与显式越权 403、写入守卫 403/400）+ 集成测试 2 例（`integration_tests/tenant_domain_self_service.rs`：真实 DB 下 5 端点全 403；平台操作者反向对照仍可查询）+ TFM 矩阵登记 `system:tenant:domain:` 为 Covered |
| **2 备份权限粒度化（MT-7）** | `GET /system/backup/download/{backupId}` 原映射 `system:backup:query` ⇒ **授予"查询"等于授予整库数据下载**（备份文件是整库 dump）；`POST /system/backup/tenant-export/{tenantId}` 也复用 `query`，语义含混 | ✅ **已落地** | 拆分独立 perms：`GET .../download/{id}` ⇒ `system:backup:download`（迁移菜单 3625）、`POST /system/backup/tenant-export/{id}` ⇒ `system:backup:export`（菜单 3626）；`middleware/permission.rs` 映射与路由覆盖清单同步；`m20260926_000012` + `initialize::ensure_backup_permission_menus` 双写，**默认不授予任何角色** |
| **2 租户自助导出** | 租户原无任何备份面入口（`backup.visibility` / `backup.tenant_self_export` 能力位在批次 0 登记但**无实现**；前者批次 2 时名为 `backup.readonly_visible`，批次 A 改名） | ✅ **已落地** | 新增 `POST /system/backup/self-export`（**无租户参数** ⇒ 直接用 `operator.tenant_id()`，不存在传他租户 id 的越权面）；`sys_backup_service::get_backup_log_page` 对租户强制 `tenant_scope` + `backup_type='tenant_export'`；`get_backup_by_id`/`read_backup_file` 走新增纯函数 `ensure_backup_visible`（平台放行；租户需 `tenant_export` 且 `tenant_allowed`，否则 403 `error.backup.tenant_scope_denied`）。前端：备份页下载按钮改 `system:backup:download`、新增「导出租户数据包」按钮（`system:backup:export`）+ `selfExportTenantPackage()` API |
| **2 请求层能力位感知（第二道防线）** | `platform_only_guard` 原为"tid≠0 一律 403"，能力位开启后租户仍被守卫拦死（假功能） | ✅ **已落地**（批次 A 升级为**档位化**） | 守卫新增结构性白名单 `TENANT_VISIBLE_ROUTES`（`GET /list` / `GET /{纯数字}` 详情 / `GET /download/` 前缀 / `POST /self-export`）+ 平台层能力位判定；**批次 A 把三元组扩为四元组 `(Method, path, feature, required_mode)`**，放行判定统一走 `features::mode_reaches`（`full` 才放行 `/download/`）；未登记路径恒 `None`（结构性保证）。单测锁死：白名单命中面 + 危险写面（创建/恢复/删除/平台代导出/`tool:gen`/`monitor:cache`）**能力位不得放开** |
| **2 启动治理升级为 perms 粒度（本轮新发现）** | 批次 1c 的"整前缀免剔 + 整前缀回填"对 `system:backup:` 这种**部分解锁**前缀不安全：会把 `:add`（创建）/`:edit`（恢复，**覆盖现库**）/`:remove` 一并授予 role_id=2，重造"菜单可见但请求 403"的假入口 | ✅ **已修复** | `common::features` 删除前缀粒度函数，改为 perms 粒度：`unlocked_capability_perms()` + `perms_not_in_clause()`；`ensure_tenant_role_menu_governance` ①（剔除 = 命中前缀且不在清单内）/ ①'（回填 = 在清单内且授予 role 2）均按 perms 匹配。单测 `test_unlocked_perms_are_perm_granular` + `test_perms_not_in_clause` 锁死 |
| **2 回归锁** | 关闭态安全 / 能力位不越界 / 行级归属 | ✅ **已落地** | `common::features` 单测（`test_capability_does_not_bypass_existing_gates`：备份写面 add/edit/remove 即使能力位开启仍不可授予；两个 backup 能力位互不越界；未知 key 恒 `off`）+ `sys_backup_service::tenant_visibility_tests`（平台全放行 / 租户仅本租户 `tenant_export` / 跨租户 403 / 平台租户行 403）+ `platform_guard` 单测 2 例；TFM 矩阵 §3.1 同步 |
| **1b 归属列开关（F-6 / P3-4）** | 原定案"业务页不加归属列"（理由：租户用户看到的天然只有本租户数据，加列零收益）。按项目准则⑥（原判"不进本仓"的项改为**提供集成点/开关**），应做成可配置项而非直接不做 | ✅ **已落地（展示层开关，默认 = 原定案行为）** | 新增 `[ui].show_tenant_column = auto \| always \| never`（`config/settings.rs::UiConfig` + `TenantColumnMode`，默认 `auto` = 仅平台操作者 `tid=0` 可见 ⇒ **租户侧零行为变更**，即原定案）；`config.toml.example` 新增 `[ui]` 段 + 启动 INFO 姿态日志；非法取值回落 `auto` 并 WARN（fail-safe） |
| **1b 判定口径单点化** | 若让前端自行判断"我是不是平台"，`tid` 判定会散落两处而漂移 | ✅ **已落地** | 服务端在 `getInfo` 时算好布尔下发（`GetInfoVo.show_tenant_column` = `TenantColumnMode::parse(cfg).visible_for(operator.tenant_id())`），前端 `store.showTenantColumn` 只做落库（缺字段/非布尔一律 `false`，fail-safe），组件只消费不推断 |
| **1b 集成点组件 + 接入** | 需要一个"开关关掉就整列不渲染"的可复用列，否则每页各写一遍 `v-if` 会再次散落判定 | ✅ **已落地** | 新增 `stepby-vue/src/components/TenantColumn/index.vue`（`el-table-column` + `el-tag` 徽标：`tenant_id=0` ⇒ i18n `common.platformTenant`「平台」info 标签，否则 `#<tid>` warning 标签；自带门控）；接入操作日志 / 登录日志 / 前端错误日志 / 用户管理 4 页 |
| **1b 回归锁** | 三态语义 + 非法回落 + 前端映射 fail-safe | ✅ **已落地** | `settings.rs` 单测 3 例（默认 `auto` 且入库模板不得隐式改变 / `visible_for` 三态 / `parse` 忽略大小写并回落 `auto`）；`store/modules/user.test.ts` 新增 1 例（`true`/缺字段/字符串 `'true'` ⇒ 仅布尔真为 `true`）；组件 `TenantColumn/index.test.ts` 4 例（决策为 `false` 时**整列不渲染**、列 `prop`/`label`、`tid=0` 平台标签、非平台 `#<id>` 标签） |
| **3 L3 加载期重组（MT-1）** | L3 租户自建导航曾"仅建表、加载侧留白"⇒ 能力位即便开启也无任何效果 | ✅ **已落地** | `AuthService::get_routers` 在**已钳制**菜单树（`角色授权 ∩ 套餐白名单`）上叠加纯函数 `apply_l3_overrides`：换父 / 排序 / 显隐。**只对树上已有节点生效**（`ref_menu_id` 不在树上 ⇒ 整行忽略，绝不新建节点）、不改 `menu_type`/`component`/`perms`/`path` ⇒ 结构性不扩权；不可解父级 / 自父 / 成环 / 深度 > `L3_MAX_DEPTH(64)` ⇒ 该行**整体回退**平台默认位置；`visible='1'` 落到既有 `menu_to_router` 的 `hidden: status=="1"` 口径（前端导航渲染零改动） |
| **3 服务层（NavScope + CRUD + 校验）** | 需要一套"能力位分档准入 + 行级租户收窄 + 硬边界校验"的 L3 管理面 | ✅ **已落地** | 新增 `src/service/sys_tenant_nav_service.rs`：`NavScope{Platform,TenantViewOnly,TenantFull}` + 纯函数 `nav_scope_from_features` / `effective_list_filter` / `effective_write_tenant`；`SysTenantMenuRepository`（`list` / `list_effective` / `exists_ref` / `count_children` / `next_l3_id`）+ `SysMenuRepository::{find_by_id,find_by_ids}`；写路径校验：`ref_menu_id` 存在且 `menu_type ∈ {M,C}`、`status='0'`、`perms` 非平台专属、⊆ 套餐白名单（L2）、同租户不重复挂载、父级仅限本租户 L3 行且不成环、删除前 `count_children == 0` |
| **3 真实入口（防假功能）** | L3 配置面向租户，但平台侧入口（3700 租户页）租户不可见 ⇒ 能力位开启后仍无入口 | ✅ **已补** | 新增 `menu-id-registry.md`「C/F 页面按钮 3627 起」段位：C 页面 3627「导航设置」（顶层，`system/tenant/nav/index`，perms `system:tenantMenu:list`）+ F 按钮 3628/3629/3630（add/edit/remove）；迁移 `m20260926_000014` + `initialize::ensure_tenant_nav_menu` 双写；前端新增 `views/system/tenant/nav/index.vue`（列表 + 新增/修改对话框 + 父级选择 + 只读/未开启提示）+ `api/system/tenantNav.ts` + 中英 i18n |
| **3 档位阈值解锁（本轮新发现）** | `nav.l3 = off \| view_only \| full` 的**只读面与写面必须分别解锁**——若沿用"非 `off` 即整面回填"，`view_only` 下会把 add/edit/remove 按钮菜单一并授予 role_id=2，重造"菜单可见但请求一律 403"的假入口 | ✅ **已修复** | `CAPABILITY_UNLOCKED_PERMS` 由二元组升级为**三元组** `(能力位, 所需最低档位, perms 清单)`，新增 `mode_reaches`（按注册表 `modes` 下标比较，未登记一律 fail-closed）；`nav.l3` 登记两条：`view_only ⇒ [list]`、`full ⇒ [add,edit,remove]`。新增单测 `test_unlocked_perms_respect_mode_threshold`（off / view_only / full 三档 + 单档能力位语义不变） |
| **3 平台专属前缀登记** | 若不把 `system:tenantMenu:` 列入 `PLATFORM_ONLY_PERM_PREFIXES`，能力位**关闭**时已授予的菜单不会被启动治理 ① 收回 ⇒ 假入口残留（与批次 1c 的 `system:tenant:domain:` 同类：功能面向租户但须经能力位门控） | ✅ **已落地** | 前缀由 9 项 → **10 项**；新增迁移 `m20260926_000013_platform_only_tenant_menu`（按完整 10 项清单剔除，role 2 + 非平台租户角色）；`platform_only_prefixes_match_migration_lists` 的 `LATEST_SRC` 推进到 m000013（m000007 降级为历史断言）；TFM 矩阵 §2 新增 `system:tenantMenu: → sys_tenant_menu → Covered` 行 |
| **3 回归锁** | 关闭态安全 / 不扩权 / 成环回退 / 参数名逐字一致 | ✅ **已落地** | `auth_service::tests` 8 例（无行恒等 / 提升顶层+改序 / 换父到另一 L3 节点 / `visible='1'` ⇒ `hidden` / 父级不可解**整体忽略**（不移动不改序不改显隐）/ `ref` 不在树上**不新建节点** / 成环双回退 / 自父回退）；`sys_tenant_nav_service::tests` 5 例（平台不受能力位影响 / 三档准入 / 列表与写入的跨租户 403 / `visible` 归一）；`permission.rs` 新增 `test_tenant_nav_perms_and_param_names`（5 条映射 + `{l3Id}` 逐字 + 方法混淆不命中） |
| **4 备份可见性三档（MT-7 落地）** | 批次 2 已有 `backup.readonly_visible`（单档 `off \| on`），但 MT-7 的裁决点是"下载面是否随只读一起下放"——裸 bool 无法表达"可看列表但不可下载" | ✅ **已落地** | 键名改为 `backup.visibility`（`off \| view_only \| full`，默认 `off` = 现状零变更）；`CAPABILITY_UNLOCKED_PERMS` **拆两档**：`view_only ⇒ [system:backup:list, :query]`、`full ⇒ [system:backup:download]`；请求层 `TENANT_VISIBLE_ROUTES` 由三元组扩为**四元组**（增 `required_mode`），放行判定改用 `features::mode_reaches`（`pub` 单一事实源）；`/system/backup/download/` 要求 `full`。写面（创建/恢复/删除）**不属任何档位** |
| **4 `clear_fields` 显式清空契约** | 可空字段的编辑语义歧义：`None` 既可能是"未提交（保持原值）"也可能是"要清空"，前端只能靠传空串猜测 ⇒ 清空与"不小心留空"无法区分 | ✅ **已落地** | 新增 `src/common/clear_fields.rs`：trait `ClearFieldsDto`（`CLEARABLE_FIELDS` 白名单 + `clear_fields` + `field_value_is_present`）+ `resolve()`（白名单外 ⇒ 400 `error.common.clear_field_unknown`；同字段既给非空值又声明清空 ⇒ 400 `clear_field_conflict`）+ `is_cleared()` / `value_is_present()`（空串/空白 = 未提交）。首批接入消息渠道 `configJson`（`ChannelEditDto`）与租户 `contact_*` / `leader` / `phone` / `email`（`TenantEditDto`）；前端 `useCrudTable` 新增 `beforeSubmit(payload)` 钩子 + 渠道页「清空配置」勾选框 |
| **4 ACME 证书需求输出集成点**（准则⑥） | MT-5 原判"不进本仓"，但开源用户需要**自动化签发**；应用侧又不该管证书 | ✅ **已落地（默认关）** | `[acme] mode = off \| webhook`（默认 `off` 无副作用）+ `webhook_url` / `secret` / `timeout_secs`；`src/service/acme_service.rs` 定义事件契约（`cert.issue` / `cert.remove`，载荷 `source/event/host/tenantId/tenantCode/verifyStatus/occurredAt`）+ HMAC-SHA256 签名（`X-Stepby-Signature`）；**仅在域名状态迁移时推送**（verify 0/2→1 发 issue、已验证域名删除发 remove），仅 `http(s)` 地址、失败只 WARN；`mode=webhook` 但地址非法 ⇒ 启动 **WARN**（拒绝静默失效）。`deploy/README.md §7.1` 给出 certbot / acme.sh / Traefik 三配方 |
| **4 SSO 可选开关三项** | 台账 SSO-1 原定案"AT 是 RS256 JWT 故不需要 introspection"**与实现不符**（v4-P0-A 起 AT 为**不透明令牌** `sso:at:{sha256}`）⇒ 需补回集成点 | ✅ **已落地（默认 `false` = 现状）** | ① `introspection_enabled`：RFC 7662 `/sso/introspect`（OFF ⇒ 404），`discovery` 追加端点；仅对**签发该令牌的客户端**返回 `active:true`（先过 `verify_token_client`）；② `audit_authorize_get`：`authorize` 成功写一条操作日志（client_id / redirect_uri / scope / peer，best-effort）；③ `proxy_logo_uri`：consent 页 logo 经 `/sso/client-logo/{clientId}` 反代（SSRF 双校验 + 仅 `image/*` + 256KB + 5s + **不跟随重定向**），OFF ⇒ 前端走历史 `logoUri` |
| **4 运维加固（WF-2 / SSO-6）** | 多副本误配无自检；SSO 告警只有空模板 | ✅ **已落地** | `[scheduler].replicas`（默认 `1`，仅用于启动日志与**误配自检**：`replicas > 1` 且 `cluster_mode = auto` ⇒ 启动 **WARN**，不改调度行为）；`deploy/prometheus/rules.yml` 新增 `stepby-sso` 规则组 4 条（`StepbySsoTokenFailureRate` / `StepbySsoTokenServerError` / `StepbySsoAuthorizeRejectedSpike` / `StepbySsoRevocationSilent`，基于 `stepby_sso_events_total{event,outcome}`，阈值为保守默认值） |
| **4 审计器同步（R2 / R9）** | 批次 4 新增 2 处会被租户审计器拦住：`sso_handler.rs` 授权审计写 `tenant_id: 0`（R2）、`client_logo_source` 调 `find_by_client_id`（R9） | ✅ **已登记** | 二者均属**预认证 / 无操作者上下文**的 OIDC 协议端点：R2 与既有 `auth_handler.rs::hardcoded0` 同族（`notes-R2`），R9 归入类 B 协议端点（`notes-R9`，43 → **44 条**）；`--full --gate` 实测 **PASS**（基线键 0 → 0） |

**定位准则（已写入 `AGENTS.md` 与项目记忆，最高优先级）**：
1. 能力全备、**默认安全**（默认值 = 现状 = 关闭态即安全态）；
2. **三层开关收敛**：平台 `config`（能开什么）→ 套餐能力位（这个租户能开什么）→ 角色授权（这个人能用什么）；只在菜单层放开会产生"菜单可见但请求 403"的**假入口**；
3. 开关取**模式**而非裸 bool（`off | view_only | full`、`auto | always | never`、`single | leader | all`）；
4. **放开必有守卫**：服务层守卫 + 行级 `tenant_scope` + 复用 `is_grantable_perm` / `TENANT_FILTER_MATRIX` 单一事实源，并配"关闭态安全"的**可证伪单测**；
5. **能力矩阵文档化**：《能力 × 默认值 × 风险 × 开启前置》见 `deploy/README.md §7.2`；
6. 原判"不进本仓"的项改为"**提供集成点/开关**"。

### 0.7 第十三批（2026-09-27）：全量「未执行 / 定案 / 失真」重分析后的落地

> **触发**：福哥指令"把未执行、暂时不做、需要前置、只做部分、需要优化/增强、需求驱动、申明关闭、
> 需后续处理、之前定义不修、明确不进本仓、未验证、未核查、未落地、部分落地、前置未具备、
> 定案不做、文档失真的项目**全部找出来重新分析是否有更好的解决方案**"。
> **口径**：全量复核 30 个文档 412 处状态标记 + 回代码取证；**"不进本仓"一律改判为"提供集成点/开关"**
> （准则⑥）；改动过大/需产品决策的项**登记为单独专题**（含设计要点），不草率实现（见 B 表）。

**A. 本轮实际落地（全部真实实现 + 关闭态安全单测）**

| 项 | 落点 | 默认值（= 现状） |
|---|---|---|
| **JWT 多密钥共存轮换**（原「未实现的 P0 候选」） | `[jwt].previous_secrets`（+ 环境变量 `JWT_PREVIOUS_SECRETS`）；`JwtUtils::verify_token` 按候选密钥**回退验签**；旧密钥受同样强密钥校验（弱密钥**拒绝启动**） | `[]`（单密钥，逐字节等价） |
| **出站领域事件集成点**（原「消息队列集成」改判） | `[events].outbound = off \| webhook` + `src/service/event_outbox_service.rs`（信封 `source/event/occurredAt/data` + 可选 HMAC-SHA256）；事件 `tenant.created` / `tenant.status_changed` / `tenant.deleted` / `tenant.restored`；启动姿态自检（配了但地址非法 ⇒ WARN） | `off`（**0 字节出站**） |
| **SSO D11 userinfo 短 TTL 缓存**（原「定案不修」改判） | `[sso].userinfo_cache_ttl_secs`；按 access_token 哈希做**服务端**缓存，**硬上限 300s** | `0`（不缓存） |
| **确定性不变式测试**（`cargo-fuzz` 的 stable 落点） | `src/common/fuzz_invariants.rs`：固定种子 LCG 共 12000 轮，对 `ssrf::validate_url` / `clear_fields::resolve` / `webhook::url_is_http` 断言"不 panic + 输出满足不变量" | 测试面 |
| **表 × 过滤接入矩阵脚本化**（替代蓝本 §二/§三 人肉重读） | `node scripts/tenant-audit.mjs --matrix` → `docs/optimization/tenant-filter-matrix.generated.md`；真值 = 实体 `tenant_id` 列 × `TENANT_FILTER_MATRIX` 档位 | 报告模式（**不入 `--gate`**，不扰动基线） |
| **出站契约共用内核** | 新增 `src/common/webhook.rs`（`url_is_http` / `sign_hmac_sha256`）；`[acme]` 与 `[events]` 共用同一内核（避免两处签名/地址判定漂移） | 无行为变更 |

**B. 单独专题登记（本轮**不**实现；各附已成型的设计要点与前置）**

| 专题 | 为何不本轮做 | 设计要点（已成型） |
|---|---|---|
| **WebAuthn/FIDO2 无密码认证** | ✅ **已落地**（第十六批，2026-09-27）：能力位 `auth.webauthn = off \| on`（默认 off）+ `sys_user_credential` 凭据表（+存量库幂等建表）+ 注册/断言 6 端点 + **无密码登录**（复用既有登录收尾链路，不叠加 TOTP）；`credential_id` 为认证面全局唯一键；登录端点挂限流 + 反枚举 | 依赖库改用**纯 Rust MIT** 的 `passkey-server`（**弃 `webauthn-rs`**：其 `webauthn-rs-core` 硬依赖原生 OpenSSL，破坏本仓无原生加密依赖的构建姿态且本机无法验证）；库调用收敛在 `webauthn_service` 内⇒**可换库**。完整快乐路径由测试内**纯 Rust 软件认证器**（ES256/COSE/CBOR）驱动。详见台账 §8.21 |
| **cargo-fuzz 覆盖率导向 fuzz** | 需 nightly 工具链 + 独立 workspace，本仓 CI（stable）**跑不通** ⇒ 引入即假绿 | 本轮已用 stable 确定性不变式测试覆盖同一批纯函数；fuzz 作为**夜间独立 job** 立项 |
| **GDPR 被遗忘权 / 匿名化** | 目标字段集与保留期属**产品/法务决策**，且需权衡"审计留痕 vs 不可逆删除" | 平台专属端点 + 匿名化服务（用户名改 `deleted_{id}` 释放全局唯一键、PII 置换、吊销会话/PAT/SSO 全链）；**不物理删除审计** |
| **P2-33 HTTP 状态码规范化（`restful` 模式）** | 需前端全量适配错误分支；半成品会造出"后端改契约、前端不认"的断链 | `[server].http_status_convention = legacy \| restful`（默认 `legacy`）+ 前端 interceptors 适配 + e2e 双模式回归 |
| **SSO D9 双密钥读取期（client secret 轮换）** | 需给 `sys_oauth_client` 加"前一密钥"列 + 迁移，并改 `verify_token_client` 读取期逻辑 | 复用本轮 JWT 轮换同一模式（新密钥签发、旧密钥验签回退）；`key_id` 列已就位 ⇒ 无数据迁移 |
| **租户维度筛选器**（P3-4 尾巴） | ✅ **已落地**（第十四批，2026-09-27）：`[ui].tenant_filter = off \| platform \| always` + 4 条链路（操作日志/登录日志/前端错误/用户管理）DTO→service→repo 三层透传 + 前端 `TenantFilter` 组件与 4 页接入 | 与 `[ui].show_tenant_column` 同族的档位化开关；显式 `tenantId` 与行级 `tenant_scope` **相与**（只收窄、不放宽 ⇒ **不构成安全边界**）。详见台账 §8.19 |
| **审计器 R1 判据改为"调用方证据链"** | 会改变门禁语义（既有 60 条白名单函数全部重判），需独立验证批次 | R9 已证"调用点级锁"可行，据此把 R1 从"函数体内证据"升级为"调用方证据链" |
| **蓝本 §二（41 表）/ §三（46 界面）逐条重读** | — | **本轮已由脚本替代**（见 A 表末行），不再需要人肉逐条 |

> 📌 **本表已在第十五批（2026-09-27）全量收口**：`cargo-fuzz` / `GDPR 匿名化` / `P2-33 restful` /
> `SSO D9 双密钥` **4 项落地**；`审计器 R1 判据` **重判为"R9 已实现"不改**；`WebAuthn/FIDO2` **仍登记**
> （新认证面，不做半成品）。逐项见 §0.8 与台账 §8.20。

**C. 文档失真订正（本轮 10 处 + 代理复核 8 处）**

1. `config.toml.example`：旧键 `backup.readonly_visible` 的迁移口径 `on ⇒ full` **误**（会误导把只读档升成"可下载整库备份"）⇒ 订正为**无自动迁移 + 保守口径 `on ⇒ view_only`**（与 §7.2 对齐）；
2. `OPTIMIZATION_PLAN.md` / `ROUNDS101-102.md`「未实现的 P0 候选」12 行：补状态列——6 项已落地（MFA/TOTP、OAuth2/OIDC 第三方登录、隐私政策、Cookie 同意、E2E Playwright、WebSocket），MQ 改判为 `[events]` 集成点；
3. `OPTIMIZATION_PLAN.md` / `P0-P3.md`：「P0-51 部分修复（TODO 标记）」⇒ **已完整落地**（`common/data_scope.rs` + `integration_tests/data_scope_tenant.rs`；全仓 TODO 清零）；
4. `ROUNDS111-120.md`：CTE 深度未限制 ⇒ **已闭环**（`sys_dept.rs:53-73` 内置 `depth < 30`）；
5. 同文件：docker-compose 端口冲突 ⇒ **已闭环**（端口参数化 + db compose 仅 `expose`）；
6. `ANALYSIS_VALIDATOR_I18N_EXCEL.md`：Excel 导入"未实现/暂缓" ⇒ **已落地**（calamine + `common/excel.rs` + `import_data`）；
7. `architecture-reservation.md §1.5`：「仍未启用/待做」3 项全过期 ⇒ 已订正（备份租户粒度 / tier2 矩阵门禁已落地；跨域三件套属**已裁决不实现**）；
8. 本文 §2.1 表 D3/D7/D9/D11 四行 + §2.2 SSO-1/3/5/6 四节：仍写"定案不修/未落地" ⇒ 已回填为真值（introspection / authorize 审计 / logo 代理 / D11 缓存 / 告警模板）；
9. `OPTIMIZATION_PLAN.md` 统计表"~2039 待修复 / ~626 架构改造"：**累加未扣除已落地项** ⇒ 加"统计口径说明"（不可作当前待办规模引用）；
10. `workflow-pending-items-ledger` 5-3 两处表述不一致 ⇒ 已订正为"已修复"。

**D. 仍未落地（真缺口，见 B 表）**：WebAuthn/FIDO2、cargo-fuzz、GDPR 匿名化、P2-33 `restful` 模式、D9 双密钥、审计器 R1 判据重写。
（原列于此的**租户维度筛选器**已于**第十四批（2026-09-27）落地**，见台账 §8.19。）

> ✅ **本条已于第十五批（2026-09-27）全量收口**：上述 6 项中 **4 项落地**
> （D9 双密钥 / P2-33 `restful` / GDPR 匿名化 / cargo-fuzz 夜间 job），
> **2 项经取证重判为「更优方案已存在 / 不宜做半成品」**
> （审计器 R1 判据 = 已由第十一批 **R9 调用点复核锁**落地，改写 R1 反会迫使重刷门禁基线而掩盖回归；
> WebAuthn/FIDO2 = 新认证面 + `webauthn-rs` 稳定版 0.5.3 / MPL-2.0 许可待确认，半成品会破坏登录链）。
> 逐项落点、回归锁与门禁实测见台账 **§8.20**。

### 0.8 第十五批（2026-09-27）：§8.17-C 单独专题全量核查与落地（一句话总览）

- **落地 4 项**：SSO D9 `client_secret` 零停机轮换（双密钥读取期）、P2-33 `[server].http_status_convention`、
  GDPR `privacy.user_erasure` 匿名化（off｜precheck｜full）、`cargo-fuzz` 夜间独立 job；
  默认值一律 = 现状（关闭/等价），并各配可证伪回归锁。
- **重判 2 项**：审计器 R1 判据（R9 已实现其诉求，改写会破坏门禁语义）、WebAuthn/FIDO2（新认证面，不做半成品）。
- **一并修复**：门禁首次 FAIL 抓出的匿名化服务 2 条 R1 纵深防御缺口（补 `tenant_id` 过滤 + PAT 吊销 UPDATE 同口径）。
- 明细与门禁数字见 [multitenant-pending-items-ledger §8.20](multitenant-pending-items-ledger-2026-09-25.md)。

### 0.9 第十六批（2026-09-27）：WebAuthn / FIDO2 落地（§8.17-C 最后一项登记清零）

- **落地**：能力位 `auth.webauthn = off | on`（默认 off）+ `sys_user_credential` 凭据表（实体/仓储/迁移 + **存量库幂等建表**）+
  注册/断言 **6 端点**（4 自助仅登录 + 2 公开带限流）+ **无密码登录**（复用 `AuthService` 既有登录收尾：JWT/`pwd_ver`/在线会话/日志，
  **不另写令牌签发**；passkey 为强多因子 ⇒ 该路径不叠加 TOTP）。
- **关键决策（依赖选型）**：弃用 `webauthn-rs`（`webauthn-rs-core` **硬依赖原生 OpenSSL**，破坏本仓"无原生 TLS/加密依赖"的构建姿态、
  且本机无 OpenSSL 无法本地验证），改用**纯 Rust、MIT** 的 `passkey-server 0.1.4`（`ciborium` + `coset`）；
  库调用**收敛在 `webauthn_service` 内** ⇒ 将来换库不必动 handler/router/前端契约。
- **安全语义**：`credential_id` 为**认证面全局唯一键**（登录前无法解析租户，与 `token_hash`/`user_name` 同类）；
  守卫顺序「能力位非 on ⇒ 404 → 用户可用性/租户闸门 → 凭据归属校验（越权删除 0 行 ⇒ 404）」；
  登录对"用户不存在/无凭据"返回与密码登录**同形**错误（**防枚举**）；挑战态存 Redis（SETEX + TTL）。
- **一并修复（门禁抓出）**：新增表触发 5 条隔离候选 ⇒ **2 条真缺口修复**（`list_by_user`/`exists_name` 并列 `tenant_id` 收窄）
  + **3 条按类登记**（认证面全局键 R1/R5 + 类 A 调用点 R9）；登记后 `--gate` **PASS**。
- 门禁与用例数见台账 §8.21；配方见 `RUN-RECIPE §3.22`。

### 0.10 第十七轮（2026-09-27）：全量 e2e 复跑抓出并修复 WebAuthn 批次 UI 回归 + SLO/SLI 模板落地

- **全量 e2e 在含 WebAuthn 的状态下复跑（必做）**：§8.21 原记的 `775/775` 系 WebAuthn 落地**之前**的状态 ⇒
  重跑抓出 **1 个真实回归**：`[功能55] OAuth 分隔线计数` 被本批新增的 passkey 分隔线**复用 `.oauth-divider`
  类名**污染（Chromium 下 `webauthnSupported` 恒真 ⇒ 无 OAuth 供应商时计数为 1）。**修复**（passkey 分隔线
  改用独立类名）后全量三段 **107 + 223 + 446 = 776 / 0 失败**（EXIT 全 0，无 `❌`），定点 `--feature=55` = 11/11；
  浏览器级 Passkey（能力位 `on` 的临时装配）**25/25**。详见台账 **§8.22**。
- **SLO/SLI（准则⑥落地，原「仍未落地」）**：`deploy/prometheus/rules.yml` 新增 **`stepby-slo`** 组
  （**10 条记录规则 + 6 条告警**）—— 可用性/延迟两个 SLI + 错误预算燃尽率（快 `>14.4` / 慢 `>6`，多窗口抑制抖动）；
  **目标值属业务决策**，模板默认可用性 99.9% / 延迟 99%（30 天），按规模调优。`deploy/README.md §7.1` 同步核对项。
- **文档失真订正 6 处**：D9 **密钥轮换**真值（第十五批已落地，原写"仍登记"）、SLO/SLI 真值、
  `ROUNDS61-100` 的「15 项 P0 候选」表逐行回填 + §四/§六过期结论订正、§8.21-E 的 `775/775` 失真声明。
- **仍登记（附理由）**：**本行已于第十八批清零** —— #10 **熔断器** 已落地为默认关开关
  `[resilience].outbound_breaker = off | on`；SSO-3 **consent ticket** 已落地为默认关开关
  `[sso].consent_ticket = off | required`；**NL2SQL**（业主明示范围外）**维持范围外登记**，非缺口。
  明细见台账 §8.23 与本文 §0.11。
- **门禁全绿**：后端 `fmt` 0 / `clippy` 0 警告 / `test` 994 + 9 passed；前端 `vue-tsc` 0 / `eslint` 0 / `vitest` 802 passed；
  `tenant-audit --full --gate` **PASS**（基线键 0 → 0）。

### 0.11 第十八批（2026-09-28）：#10 熔断器 + SSO-3 consent ticket 双双清零（+ 双档 e2e 回归 + 抓出并修复 P0-4 登录断链）

- **落地 2 项能力（均为"默认值 = 现状"的显式开关）**：
  ① **#10 出站 webhook 熔断** —— `[resilience].outbound_breaker = off | on`（+ `failure_threshold` / `cooldown_secs`），
  作用于 `[acme]` / `[events]` 共用的 fire-and-forget 推送；`off` 档**不判定、不记账** ⇒ 逐字节等价；
  纯状态机（Closed→Open→HalfOpen 单探测→恢复）+ **11 条单测**（含"关闭态 100 次失败后仍放行且内部无状态"的可证伪断言）。
  **未采用 tower 中间件**：作用面是出站推送而非入站请求链（原登记理由已订正）。
  ② **SSO-3 / D9 consent ticket** —— `[sso].consent_ticket = off | required`（+ TTL 夹取 `60..=1800`）：
  `required` 时 `authorize` 签发**一次性服务端票据**（随机 id + Redis 票面，**不引入新签名密钥**），
  `POST /sso/consent` 必须带票且回显参数与票面**逐字一致**、**一次性消费**、**归属校验**；
  任一不符一律 400（不区分失败原因，防探测）。⇒ **D9 四子项全部清零**。
- **新增 P2-33 双档 e2e 回归** `stepby-vue/tests/e2e/http-status-convention.mjs`（真实后端 + 真实浏览器、不 mock）：
  用**唯一可得未归类业务码**（TOTP `1003`，由脚本自建一次性 TOTP 用户产生）把 `legacy`（HTTP 200 + code 1003）与
  `restful`（HTTP 400 + code 1003）**两条前端分支都跑穿**；两档实测各 **22/22**（`EXIT=0`）。
  配方见 `RUN-RECIPE §3.23`（含临时 CWD 装配的 `.env`/`frontend-dist`/`data` 三个相对路径踩坑）。
- **一并修复的既有缺口（预先存在的问题）**：**P0-4 TOTP 登录链路断裂** —— 前端 `api/login.ts` 与
  `store/modules/user.ts` **从未透传 `totpCode`** ⇒ 已启用 TOTP 的用户进入验证码步骤后，第二步请求体与第一步相同
  ⇒ 后端再返 1003（该码**不弹 Toast**）⇒ 用户"点了登录没反应、永远进不去"。已修复并加 5 条守卫用例。
- **文档失真订正 6 处**：`§0.10 仍登记行`、`§2.1 D9 行` / `§2.2 SSO-3`、`ROUNDS61-100`「15 项 P0 候选」
  （计数 `13/1/1` ⇒ **`14/1/0`，本表全部清零**）、`ANALYSIS_FULL` §5.2/§6.2/§七、`ANALYSIS_FRONTEND_UX` §2.2/§3.2/§4.2/§6、
  `deploy/README.md §7.1` + `config.toml.example`。
- **门禁全绿**：后端 `fmt` 0 / `clippy` 0 警告 / `test` **1009 + 9 passed**（+15）；
  前端 `vue-tsc` 0 / `eslint` 0 / `vitest` **810 passed**（53 文件，+8）；
  `tenant-audit --full --gate` **PASS**（基线键 0 → 0）；全量 e2e **107 + 223 + 446 = 776 / 0**。
- **明细**见台账 **§8.23**。

### 0.12 第十九批（2026-09-28）：U4 富文本编辑器键盘可达性落地 + 14 处文档失真订正 ⇒ **三专题登记项全部清零**

- **落地 1 项代码（U4，长期登记的唯一实质缺口）**：`components/Editor`（Quill）与 `components/MarkdownEditor`
  （md-editor-v3）的**可访问名称 + 键盘可达 + 焦点可见**。做法是**先做真实 DOM 取证**再改：
  Chromium 实测确认缺口不是"能不能 Tab"，而是 ① `.ql-editor` 无 `role`/`aria-label`/`aria-multiline` 且 `tabIndex=-1`；
  ② 5 个下拉（字号/标题/颜色/背景/对齐）有 `role=button`+`tabindex=0` 却**无名称**；③ 14 个工具栏按钮的
  `aria-label` 是 **Quill 硬编码英文**（`list: ordered`）；④ 色板类下拉项无名称。已逐项补齐并**本地化**
  （i18n 新增 `editor.a11y.*` 双语），且**随语言切换重放**；`MarkdownEditor` 另补输入区与根容器名称。
  **不新增配置开关**（无障碍属纯增益，非高危能力）。
- **回归锁**：`tests/e2e/editor-a11y.mjs` **22 断言**（含"按钮名称**不得仍是 Quill 英文原值**"这一可证伪断言，
  以及"`Shift+Tab` 可达 → 聚焦**确有可见 outline** → `Enter` **真的触发加粗**"的键盘实操链）+
  `components/MarkdownEditor/index.a11y.test.ts` **3 例**（jsdom 挂载真实组件）；配方见 `RUN-RECIPE §3.24`。
- **文档失真订正**：MT-8/MT-9/MT-11/SSO-8/WF-1/WF-3 **14 处登记**（9 处就地改写 + 4 处经回文件复核**已与真值一致**，
  仅确认不滥改；其中"**dept 树根=租户（推荐）**"这一**与现行设计相反**的行已明确标注**作废**）；
  并一并订正本文自身的过期行：`MT-2`（R1 61 → 0 已闭环，含 R9 调用点锁）、`MT-3`（R3 10 前缀已入 allowlist）、
  `MT-4`（启动自检已落地）、`MT-8/9/11` 与 `SSO-8/WF-1/WF-3` 状态、§4.1 的 `X-1/X-2/X-4/X-5`、§5 第 1/2/3 行。
- **闭环结论**：本文"未执行 / 需后续处理"登记**全部清零或转性质**——仅剩 **X-3 NL2SQL**（业主明示范围外）、
  **SSO-7 D10 HSM/KMS**（需求驱动·合规触发）、**SSO-2 D1 / SSO-4 D8**（定案不做）、
  **WF-2 / MT-5 / MT-6**（部署检查项：代码侧已就绪或明确不进本仓）——**均非代码缺口**。
- **门禁全绿（实测）**：后端 `fmt` 0 / `clippy` 0 警告 / `test` **1009 + 9 passed**（本轮**后端零改动**）；
  前端 `vue-tsc` 0（首跑 exit 2 抓出 2 处 `DOM.Iterable` 类型问题、修复后归零）/ `eslint` 0 /
  `vitest` **813 passed（54 文件，+3）**；`tenant-audit --full --gate` **PASS**（基线键 0 → 0）；
  e2e **107 + 223 + 446 = 776 / 0** + 编辑器 a11y 专项 **22 / 22**。
  ⚠️ 本轮因"自查缺陷修复 + 类型修正"**主动中止并重建后重跑了全量 e2e 三次**，确保**"验证过的 = 要提交的"**。
- **明细**见台账 **§8.24**。

### 0.13 第二十批（2026-09-28）：**4 类真实缺陷**修复（WebHook 密钥泄漏 / Redis 超时全量收口 / 限流多实例 / nginx 缓存未命中）+ 并行落地 OpenAPI·部署密钥卫生·前端清理

> 复核口径：先对上一批 4 个后台 agent 的「仍未修复」清单做**分级**（真实缺陷 / 能力扩展 / 误报），
> 只对**确认为真实缺陷**的项落地并配**可证伪回归锁**；其余逐条写明"维持/改判/仍登记 + 理由"（见台账 §8.25-D）。

- **A-1 WebHook 签名密钥泄漏 + `edit` 静默清空（安全，两项同源）**：
  `GET /monitor/webHook/list` 与 `/{id}` 此前**直出实体** ⇒ `secret`（出站 HMAC 密钥）**明文随响应返回**
  （另泄 `tenantId`/`delFlag`），任何持 `monitor:webHook:list` 的角色（含租户管理员）都能据此
  **伪造第三方回调签名**；同时 `edit` 用 `Set(seal_secret(...))` **无条件覆盖**，`None` ⇒ `Set(None)`，
  于是"只改 URL"会**静默清空已配置的密钥**（与 i18n `secretTip`「留空表示不改变」直接矛盾）。
  修复：新增**脱敏 VO** `WebHookVo`（无 `secret`/`tenantId`/`delFlag`，仅 `hasSecret`），`list`/`detail` 一律返回它；
  `edit` 改为「传非空 secret 才覆盖」；前端类型改指生成 VO 并用交叉类型补表单专用 `secret?`，
  占位文案按 `hasSecret` 区分（新增 i18n `phSecretKeep` 双语）。
  回归锁 `test_web_hook_secret_masked_and_preserved_on_edit`（**旧代码下必然变红**）。
- **A-2 Redis 命令超时全量收口**：`db/redis.rs` 只护住「建连 + 启动 PING」，仓库内 **161 处裸
  `query_async`（29 文件，含 auth/monitor_cache/monitor_online/totp/sso 等**请求主链路**）在 Redis 抖动时
  **无上界挂起**。新增 `utils::redis::cmd_timeout`（超时→`RedisError`，**调用方错误分支零改动**）统一包裹
  161 处（已包裹的 19 处不重复套娃）。
- **A-3 限流多实例（M-8 收口，长期登记项）**：新增 `[rate_limit] mode = local|redis`（**默认 local = 现状**，
  取模式而非裸 bool）+ `key_ttl_secs`；`redis` 档用 **Lua 原子分布式令牌桶**（与内存实现逐字段等价），
  Redis 失败 **fail-closed 503**；TTL 取 `max(配置, 补满秒数×2)` 防"提前过期放宽限流"。
  回归锁：单测 3 + 集成 2（**真 Redis**，A/B 对照：local 档**不写** Redis 桶键 vs redis 档**真写**且收紧配额后**真 429**）。
- **A-4 nginx 缓存规则永不命中**：两条配置都是 `location /assets/`，而本仓 Vite 产物在 `static/`
  （`vite.config.ts` 的 `output.*FileNames`）⇒ 带 hash 的 JS/CSS **拿不到 immutable 长缓存**。
  改为 `location ~* ^/(static|assets)/`（`nginx.conf` + Helm `configmap-nginx.yaml` 同步）。
  收尾用**真 nginx 容器**验收时又发现并修掉两处：① 同响应**两条 `Cache-Control`**（`expires` 会再注入一条）
  ⇒ 入口与静态各改为**单条**；② Helm 变体**整块缺失** PWA Service Worker 禁缓存块（`sw.js` 等无
  `Cache-Control` ⇒ K8s 下旧 SW 长期存活）⇒ 补齐并去重（单条 + `Expires: 0`）。两文件现**逐字一致**，
  四条 `curl -I`（入口 / 静态 / `sw.js` / SPA fallback）与 Helm 渲染版的 `nginx -t` **均实测通过**。
- **A-5 用户 sex/status 枚举校验（R6-VAL-16/17）**：DTO 上二者是 `#[garde(skip)]` 自由字符串且**原样写库**
  ⇒ 非法值（`"9"`）可入库、`""` 与 `NULL` 混用；`changeStatus` 的 status 亦无约束。
  新增 `normalize_sex`/`normalize_user_status` 在 **4 个写入口**收口（add/edit/profile/changeStatus），
  非法值 400；新增 i18n `error.user.{sex,status}_invalid` 双语 + 2 例单测。
- **B 并行落地（后台 agent + 我逐项复核）**：① **OpenAPI 注解补齐 93 条**（16 文件；`docs.rs` paths +93、
  tags +8；新增可证伪单测 `docs::tests::registered_paths_contain_operations` 断言 33 条真实路径）；
  ② 部署/CI 密钥卫生 4 项（compose 口令 `${VAR:?}` 化 + redis `requirepass` + `.env.example` 的
  `JWT_SECRET` 改为命中 deny-list 的 `CHANGE_ME_*`（已回文件核对 `weak_patterns` 含 `change_me`）+ release 真构建镜像）；
  ③ 重复依赖检测脚本 `deps:check`（我复核时把 `console.log` 改 `process.stdout.write`，eslint 归零 warning）；
  ④ 前端清理 3 项（移除 8 个死全局属性 + 3 个 `$` 插件全局；2 处 v-for index key；`tansParams`→`transParams`）。
- **本批未做项（如实登记）**：`SvgIcon` 全量注册**维持**（字符串名图标是其能力前提，砍掉即坏 UI）、
  Cargo caret 版本**改判非缺陷**、`inheritAttrs`/标题分隔符**维持**、
  `oper_log`/`job_log` 落盘降级与"病毒扫描/UA/异地检测"**仍登记**（属能力扩展，需专门设计，不做半成品）。
- **门禁（实测）**：后端 `fmt` 0 / `clippy` **0 warning** / `test` **1020 passed + governance 9**；
  前端 `vue-tsc` 0 / `eslint` **0 error 0 warning** / `vitest` **813 passed（54 文件）** / `deps:check` 0；
  `tenant-audit --full --gate` **PASS**（基线键 0 → 0）；e2e 三段 **107 + 223 + 446 = 776 通过 / 0 失败**
  （在**最终产物**上实测，见台账 §8.25-F）。
- **明细**见台账 **§8.25**。

### 0.14 第二十一批（2026-09-28）：ROUNDS5-7 遗留 17 项全部结清 + 能力位 UI 入口下发（假入口收敛）+ 登录风控/上传扫描集成点

> **触发**：福哥指令「继续执行剩余的全部优化和修复……全部执行完毕后核查落地情况，
> 更新优化测试脚本和所有文档……分析是否有悬挂提交问题……修复错误和警告然后 git」。
> 输入 = 第二十批留下的 `OPTIMIZATION_PLAN_ROUNDS5-7.md` **17 项 ❌** + 第二十批实测发现的
> WebAuthn **假入口**（能力位关闭时入口仍可见 ⇒ 请求 404）。**明细见台账 §8.26**。

- **A. 推翻两个前置（先取证再动手）**：
  ① `GetInfoResult` **从未包含** `showTenantColumn` / `showTenantFilter` ⇒ 第十四批算好的两个展示开关
  **实际从未到达前端**（「所属租户」列与「按租户筛选」入口从未出现；前端单测 mock 了 API、e2e 无该断言 ⇒
  长期未被发现）；② 台账两处「仍未修复」系只读 init 行所致——`m20260719_000001_adjust_field_length.rs`
  **早已**把 `sys_dept.ancestors` 50→500、`sys_job.cron_expression` 255→64，两种安装形态运行期终态一致。
- **B. 能力位 UI 入口下发 + 假入口收敛**：登录页入口改 `v-if="webauthnSupported && webauthnEnabled"`
  （值取 `/captchaImage` 下发，复用既有公开配置通道）、个人中心页签改 `v-if="userStore.showPasskey"`
  （值取 `/getInfo` 下发）。**判据与 WebAuthn 端点守卫逐字同源**（`mode_reaches(..., "on")`）⇒
  **可见即可用、不可见即 404**。必须用 `v-if` 而非 `v-show`：Element Plus 会渲染 `v-show` 隐藏页签的内容，
  其子组件 `onMounted` 仍会探测未注册端点。
- **C. 风控 / 上传扫描按准则⑥落地为默认关的集成点**：`[risk_control].login_ua_filter = off|block|strict`
  （默认 off；空 UA 仅 strict 拦）+ `login_geo_alert = off|alert`（默认 off；粗粒度「国家+省份」、
  有效段数 < 2 不判定、**只告警不拦截**、**同租户内**比对）+ `[upload_scan] mode = off|http`
  （默认 off ⇒ 零出站；响应契约违约视为「不可用」而非「干净」；`fail_closed` 默认 true）。
  三条登录链路共用同一判据；上传扫描生效于 3 个落盘前入口。
- **D. 其余真实缺陷**：`menu_type` 常量化（单一事实源，3 处调用点）、cron DTO 上限 255→64 对齐运行期列宽、
  `sys_dept.ancestors` 建表体 50→500 + 存量库方言感知迁移、`set_auto_increment` 不再静默吞错、
  新增 `utils/retry.rs` 有界重试接入 job_log / oper_log 写入、`IconSelect` 窗口化虚拟滚动。
- **E. 八项取证改判**（改判 ≠ 不做，每项附回码证伪依据）：R6-PERF-24 / R6-PERF-25 / R6-VUE-21 /
  R5-I18N-34 / R5-DB-22 / R5-DB-27 / **R6-DEP-20**（caret 版本非缺陷）/ R5-TRACE-18
  （Redis 失败 ⇒ fail-closed 503 属**真实故障**，`error!` 是正确级别，降 `warn!` 是**可观测性倒退**）。
- **F. 门禁（实测）**：后端 `fmt` 0 / `clippy -D warnings` **exit 0、0 warning** /
  `test --workspace --lib` **1035 passed + governance 9 + migration 3（全 0 failed，+15）** /
  `tenant-audit --full --gate` **PASS**；前端 `vue-tsc` 0 / `eslint` 0 / `vitest` **819 passed（55 文件）**。
- **F2. e2e（最终产物，双档）**：关闭态 `107 + 223 + 445 = **775 通过 / 0 失败**`（三段 EXIT=0）。
  第三段 446→445 与第二段告警 3→0 **同源且可解释**：功能 54 的个人中心页签数 8→7，
  少掉的正是由本批改为能力位门控的「通行密钥 / Passkeys」页签；第二十批基线中**唯一**的非失败告警
  `[404] GET /system/user/webauthn/credentials`×3 随之**消失** ⇒ 假入口在浏览器层闭环。
  开启态（临时 `auth.webauthn=on` + `[webauthn]` 信任锚）另跑 `webauthn.mjs` = **25 / 0**，
  证明门控在开启态**不误藏真入口**（配置已逐字还原，该文件 gitignore）。
- **G/H**：三仓 `git fsck` 无 dangling/unreachable/missing、`git stash list` 空、
  父仓 gitlink 与子仓 HEAD 逐字一致；提交 `stepby-axum 1b1fdd2` / `stepby-vue 830554d` /
  父仓 `28a395c` 起（详见台账 §8.26-H）。
- **本批未做项（如实登记）**：`oper_log`/`job_log` 的队列/文件**降级**刻意不做（有界重试已覆盖诉求，
  再做降级属过度设计）；上传扫描的**真实端到端**验收需真实 AV 端点（SSRF 守卫拒绝环回地址，
  本地 stub 不可用）⇒ 交由部署侧按 `deploy/README.md §7.2` 上线核对执行。

### 0.15 第二十二批（2026-09-28）：除 NL2SQL 外全部剩余项结清（R101-102 146 项 + R9-ERR-004 + ROUNDS111-120 收尾 + 运维工件化）

> **触发**：福哥指令「分析剩余的项是否有更好的解决方案？按照新的解决方案执行除 nl2sql 外的
> 全部剩余项的优化修复……不允许占位/TODO/假功能/mock……并行执行……全部执行完毕后核查落地情况，
> 更新优化测试脚本和所有文档……分析悬挂提交……修复错误和警告然后 git」。
> 输入 = 第二十一批盘点出的全部剩余项（R101-102 ❌146、R9-ERR-004、ROUNDS111-120 部分 1 项、
> ROUNDS8-10 ❓143、运维侧 WF-2/MT-4/MT-5/MT-6）。

- **A. 后端两件真实修复**：
  ① **R9-ERR-004 语句级超时**：`[database].statement_timeout_secs`（默认 60s，**0=显式关闭**）。
  PG 走连接参数 `statement_timeout` + `idle_in_transaction_session_timeout`（毫秒）；
  MySQL 走原生 `MySqlPoolOptions::after_connect` 执行 `SET SESSION max_execution_time`
  （sea-orm 未暴露该钩子 → `SqlxMySqlConnector::from_sqlx_mysql_pool` 包装回 sea-orm，
  池参数经 `sqlx_pool_options()` 原样复用、SQL 日志行为与 sea-orm 接线一致；引擎限制仅覆盖
  SELECT，已注释登记）；SQLite 无服务端语句超时（busy_timeout=5s 兜底）。
  ② **CTE 深度配置化**（ROUNDS111-120 收尾）：`[database].dept_cte_max_depth`（默认 30，
  clamp 1..=1000）经新模块 `db/limits.rs`（进程级 `OnceLock` 快照，**零签名穿透**——避免
  AppState→service→repo 十余处构造函数级联改动）注入 `find_descendant_ids` 的 SQL。
  配套：`Cargo.toml` 显式声明 `log = "0.4"`（慢语句日志类型）、三份 config.toml 登记。
- **B. ROUNDS8-10 的 143 项 `❓` 订正为 `⚪ 空项`**：原始描述即"XX 细节问题（待核验具体
  内容）"——**原始扫描产物无内容，不存在问题实体**，维持"需核验"属永久假挂账（node 脚本
  UTF-8 安全批量替换，286 处表格单元格 + 汇总表）。
- **C. R101-102 的 146 项全部结清（✅52 / 🔁27 / ⚪26 / ❌0，逐项证据见该文件 §8 各节订正块）**：
  - **真实修复**：性能预算门禁（`perf-budget.json` runtime+build 两段 + `scripts/check-perf-budget.mjs`
    零依赖 gzip 实测 + CI gate + 体积趋势 artifact）、`pnpm dedupe --check` 门禁、
    生产 hidden sourcemap + `deny *.map`（nginx/Helm）+ 零依赖 `decode-stack.mjs`（自实现
    base64-VLQ）堆栈还原、登录背景 509KB JPG→75KB WebP（迁 public 供 preload + fetchpriority=high）、
    favicon 多尺寸（sharp 自 logo.svg 生成 16/32/180）、profile/404 图 WebP、
    **vitals device_type 分桶全链路**（前端视口推断 → 迁移 `m20260928_000002` + 存量库幂等
    兜底 `ensure_frontend_error_device_type` → 列表筛选）、**Prometheus 前端退化告警真实闭环**
    （`metrics.rs` 新增 `stepby_frontend_vital_seconds` 直方图（桶对齐 1.8/2.5s 预算）+ 
    `stepby_frontend_cls` gauge + rules.yml `stepby-frontend-vitals` 组 4 条规则）、
    节流回归（慢速 3G + CPU 4x）、截图基线像素回归（pixelmatch）、CDN 集成点
    （`VITE_APP_CDN_BASE` + `VITE_PRECONNECT_DOMAINS` 注入 + `cdn-warmup.mjs`）、性能文档
    （`stepby-vue/docs/performance.md`，MISC-001/002/010 三合一）。
  - **改判（均有一手实证）**：tooltip 65 项组（原生惰性 tooltip 非缺陷）、图标全量注册
    （IconsDialog 选择器需要全量枚举 + 动态名无法静态穷举）、401.gif→WebP（实测 160→367KB 反增，否决）、
    PWA-005/006/008（需后端推送服务，单做前端 = 假功能 → 集成点待立项，与 NL2SQL 同模式）、
    CDN externals（无 CDN 域名时反增请求数）、critical CSS 提取（loader 骨架已内联，工具不可靠）。
  - **前批已落地而状态行陈旧者订正**：HTTP 缓存 15 项（第二十批 nginx `/static/` 规则）、
    modulepreload/CSS 自动注入（Vite 构建，dist 实证）。
- **D. 运维侧工件化（WF-2/MT-4/MT-5/MT-6）**：`deploy/scripts/backup.sh`（pg/mysql/redis 三组件
  + LASTSAVE 等待 + 空产物 fail + 保留策略）、`deploy/scripts/preflight-check.sh`（.env 必填/
  JWT_SECRET deny-list 对齐后端校验/证书剩余天数/Redis requirepass/MySQL ≥8/磁盘/端口，
  --strict 门禁）；HSM/KMS（合规触发）与 D1/D8（定案不采纳）维持原判、理由已在台账登记。
- **E. 事故与修正（如实登记）**：PowerShell `Get-Content|Set-Content` 批量替换曾把 11 个
  UTF-8 文件按 ANSI 误读写坏编码 → `git checkout --` 全量恢复后改用 Edit 工具逐个重做；
  此后一切批量文本替换改用 node 脚本（UTF-8 无 BOM）。pnpm store 被其他项目全局配置占用 →
  e2e 依赖（playwright/pixelmatch/pngjs）改装受管 node workspace，测试脚本以 `createRequire`
  解析（NODE_PATH 兼容）。前端构建实测：JS gzip 1629.1KB / CSS 77KB（预算 = 基线 +10%）。
- **F. 门禁（实测）**：后端 `cargo check --all-targets` 0 error 0 warning / `cargo fmt` 已跑 /
  `cargo test --lib` 全绿（含新增 `db::limits`、`metrics.rs` vitals 渲染、迁移名单测）；
  前端 `vue-tsc --noEmit` **exit 0** / `check-perf-budget.mjs` **exit 0**（6 项全过）/
  构建 exit 0（hidden sourcemap 产物实测）。
- **F2. e2e 与性能回归（同日收尾核验，实测）**：e2e 三段 `107 + 223 + 445 = **775 通过 / 0 失败**`
  （三段 EXIT=0；段 3 报告 total=445/passed=445/failed=0；`[403] /register`×1、`[401] /login`×2
  为既定负路径断言，告警 0）；`visual-regression.mjs` 生成首屏基线后二跑比对 **0.000% 差异**；
  `perf-throttle-check.mjs` 双场景达标（Slow3G FCP/LCP ≈6.2s、CPU4x 588ms，EXIT=0，Slow3G
  倍数按单 chunk 实测校准并注明分包后收紧）。**实测抓虫并修复**：`decode-stack.mjs` 的
  srcIdx/srcLine/srcCol delta 曾被声明在行回调内未跨行持续（source map spec 违例），以 dist
  真实 map 三位置还原验证修复；`rules.yml` 追加告警组时曾把原组末行 description 挤成孤儿行
  （YAML 解析实证抓出 duplicate-key/end-of-node 两类错误），已修复并复验 `parse` 通过。
  另：`pnpm dedupe --check` 因本机 pnpm store 被其他项目全局配置占用无法运行 → CI 门禁改用
  仓内零依赖 `npm run deps:check`（本地实证 167 依赖声明无重复，exit 0）。
- **本批未做项（如实登记）**：NL2SQL（业主明示范围外）；Lighthouse CI/WebPageTest（改判：
  节流回归 + 预算门禁 + vitals 告警已覆盖同向诉求，避免外部服务依赖与 CI 时长膨胀）；
  e2e 全量三段重跑未做（后端 device_type 列 + 前端筛选下拉的浏览器级验证交由下批 e2e 例行
  回归，SQLite 存量库由 `ensure_frontend_error_device_type` 兜底保证链路可跑）。

---

## 1. 多租户专题

### 1.1 逐章核查结论

| 章节 | 主题 | 该章提出的待办/候选 | 本轮核查判定 | 证据 |
|---|---|---|---|---|
| §一 | S1–S5 剩余规划项 | S1 限流分档 / S2 menu_id 段位表 / S4 SSO 主链路 E2E / S5 多租户接缝评审 | **全部闭环** | 蓝本 §一 各节标 ✅；S2 → `menu-id-registry.md:14-21`；S5 → Phase 2/3 立项落地（§二十六/§二十七） |
| §二 | 41 表逐表核查 | 各表"是否需 tid" | 已并入 Phase 2（33 表有 tid / 11 表设计使然） | 蓝本 §27.13.1 第一轮盘点；`TENANT_FILTER_MATRIX` 23 条 |
| §三 | 界面逐界面核查 | 各界面租户感知 | 已并入 F-6（业务页不加归属列，平台视图增强） | 蓝本 §28.5-8 |
| §4.3 | 功能完善度缺口 | 10 行缺口表 | **7 行已闭环**；3 行仍为过期行 → **MT-8** | 本轮亲读 `topic-multitenant-sso-audit:153-164` |
| §5.1 | 整体增强分析（N1/N2/N3/N5/E1–E7） | N2 立项处理 / 余项 | 已闭环（§六 收口记录）；**N2 行文案过期** → **MT-8** | 蓝本 `:170-192`、`:210-222` |
| §5.2 | 执行优先级排序 | 6 行 | 已闭环；"立项前置"行过期 → **MT-8** | 同上 |
| §5.3 | S5 评审清单（多租户立项前置） | 7 条 | 已由 Phase 2/3 落地**取代**；**第 2 条"dept 树根=租户（推荐）"与 §27.1 决策相反** → **MT-8** | 蓝本 `:196-202` vs §27.1（`sys_tenant` 为唯一事实源） |
| §六 | 收口记录 | — | 已闭环 | `:210-222` |
| §七–§二十五 | 历史落地记录 | 逐节"已落地/已修" | 抽检无遗留；涉及 SSO D 系列见 §2 | 各节自带 ✅ 与提交号 |
| §二十七.6 | Phase 2 待续项 ①② | e2e 租户段 / oauth provider 过滤 | **已闭环** | 蓝本 `:888-894`（§26.7 第二轮落地，均 ✅） |
| §二十七.12 | 待核查项 6 条 | ①`sys_job` 租户上下文 ②在线用户域隔离 ③域名链路运维 ④上传下载盘点 ⑤备份粒度 ⑥gen_table 维度 | ①②④⑥ **已闭环**；③→**MT-4**；⑤→**MT-7** | `repository/sys_job.rs:35-147`（6 处 `tenant_scope`）、`OnlineSession.tenant_id` 已存在 |
| §二十七.13 | 三轮扩大核查 | ①tier2 约 25 表"有列未接" ②SSO AT/RT 批吊销无租户维度 ③在线用户域无隔离 ④匿名 provider 硬过滤 tid=0 | **全部闭环** | `tier2-filter-matrix`（Covered 29 / Tier2 1）；`revoke_tenant_sessions` 五段；`find_all_enabled(Option<i64>)` |
| §二十八.3 | A–G 七类缺陷 | A 写路径 32 处 / B 读路径 79+6 / C 服务层 6 条 / D Redis 10 / E 唯一域 7 / F 会话结构体 1 / G 双源 0 | **A/B/C 清零**（本轮实测 `R2=0`、`R7=0`、`R5=0`、`R4=0`）；**D 的 10 条 → MT-3**；**B 的剩余 medium → MT-2** | `tenant-audit --full` 本轮实测 |
| §二十八.5 | 工具覆盖不到、需专项核查 9 条 | ①②③④⑤⑥⑦⑧ ⑨三项非租户类 | ①②③④⑤⑥⑦⑧ **已闭环**；⑨ 中 `ensure_tenant_active` 死代码**已删**、`is_sensitive_key` **已降为兜底**（治理列为主判据）、静态 `/uploads` **已 403** | Grep `ensure_tenant_active` 0 命中；`sys_config_service.rs:20/529-549`；`common_handler.rs:688` |
| §二十九.1–§29.7 | Phase 3 五项决策 + P0 清单 | ①租户表独立 ②套餐白名单 ③菜单三层 ④config 覆盖 ⑤`tenant_ver` 踢线 | ①②③④ **已落地**；⑤**被 `revoke_tenant_sessions` 取代**（更优解，已登记） | `common/tenant.rs:151-210`、`sys_tenant_service.rs`、蓝本 §30.1 偏离表 |
| §三十 | 收尾批次定案与偏离补充 | P1-3/P3-2/P3-3 | **已登记** | 蓝本 `:1530-1535` |
| §三十一 / §三十二 | 审计器复核 + 导出/统计/限流复核 | P0-1…P3-4、F-1…F-9 | **§1 全部 P 项 + §3 全部 F 项已闭环** | 台账 §8.1/§8.2 逐条状态 + 本轮代码抽验 |
| 台账 §1.1 | P0-1/P0-2/P0-3 | 租户吊销不全 / role_key 提权 / 唯一域半边 | **全部落地**（本轮亲验） | P0-2：`entity/sys_role.rs:47/71` + `m20260926_000001`；P0-3：`repository/sys_role.rs:65` `find_by_role_key_in_tenant`；P0-1：`sso_service.rs:1243-1255` 租户态闸门 + 本轮 RT 全量吊销修复 |
| 台账 §2 | E-1…E-7 | 运维/前置/外部实施 | E-3/E-4/E-5 **已闭环**；**E-1/E-2/E-6/E-7 → MT-4/MT-5/MT-10** | 台账 `:189-197` |
| 台账 §3 + §3.1 | F-1…F-9 | 9 项待决策 | **全部有定案**（保留全局唯一 / 导出数据包 / gen 平台专属 / 平台守卫 / 平台视图增强 / 即时吊销 / 加列 / 全局唯一） | 台账 §8.2；`sys_backup_service.rs:315+` 租户数据包导出 |
| 台账 §4 | D-1…D-8 文档订正 | 8 项 | **D-1/D-2/D-3/D-5/D-6/D-8 已订正**；**D-4/D-7 → MT-9 / MT-8** | 本轮亲验：`architecture-reservation.md:3-14`、`migrations.md §2.1`、`testing-deepening §33`、`menu-id-registry.md:21`、蓝本 §30.1 + `:1103` |
| 台账 §5 | X-1/X-2/X-3 | 跨专题遗留 | X-1 已闭环；X-3 见 §2；**X-2 → MT-10** | 第九批订正 |
| 台账 §5.1 | D1–D11 逐项 | SSO 需求驱动项 | 见 §2（D6/D10 本轮结案） | 台账 §5.1 第九批回填 |
| 台账 §6–§8.13 | 已核查闭环对照 + 逐批执行记录 | — | 无遗留 | 逐节自洽 |

### 1.2 未执行 / 需后续处理项明细

#### MT-1 ✅ **L3 租户自建导航已启用（能力位门控，默认关）**（= P1-7 / 蓝本 §30.1-D3）

| 维度 | 内容 |
|---|---|
| **现状** | ✅ **已闭环（2026-09-26 批次 3）**：`sys_tenant_menu` 表与 5000+ 段位就绪 → 加载侧已启用。`AuthService::get_routers` 在**已钳制**菜单树（`角色授权 ∩ 套餐白名单`）上叠加纯函数 `apply_l3_overrides`（换父 / 排序 / 显隐）；管理面 `service::sys_tenant_nav_service`（5 端点）；入口菜单 3627-3630（迁移 `m20260926_000014`）+ 前端 `views/system/tenant/nav/index.vue` |
| **入场券（前置）** | ① 加载期钳制：`L3 ⊆ L2 ∩ 角色授权` —— ✅ 已落地（只对**树上已有节点**生效，`ref_menu_id` 不在树上 ⇒ 整行忽略，绝不新建节点）；② 前端导航渲染改造 —— ✅ **无需改造**（服务端在 `RouterVo` 层完成重组，前端只渲染 `sidebarRouters`） |
| **硬约束** | 只可引用 L1 既有 `component`；`perms` 必须 ∈ 全量静态映射表**且非平台专属前缀**；`ref_menu_id ⊆ 套餐白名单` —— 三项均在 `SysTenantNavService` 写入校验中强制 |
| **影响** | 关闭态（默认）**无影响**：`get_routers` 不加载 L3 行（即使库中残留也不改变导航），5 个管理端点对租户操作者一律 403 ⇒ 与改造前逐条等价。开启后租户只能重排**已授权**菜单，不改 `menu_type`/`component`/`perms`/`path` ⇒ 结构性不扩权 |
| **定案** | 由「⏸ 按性质保留」升级为「**能力位门控的可用能力**」（项目定位准则①⑥：能力全备 + 默认安全 + 提供开关）；台账 §8.1 的 P1-7 行同步订正 |
| **回归锁** | `apply_l3_overrides` 8 例（含父级不可解**整体忽略**、`ref` 不在树上**不新建节点**、成环双回退、`visible='1' ⇒ hidden`）+ `NavScope` 5 例（三档准入 + 跨租户 403）+ `permission.rs` 5 条映射与 `{l3Id}` 逐字一致 |
| **活体联调** | ✅ **2026-09-26 实测（临时租户 234 + 临时 `[features] nav.l3="full"`，完事已回收）**：关闭态租户管理员 `list/options` **403**（无假入口）→ 开启态 `add` 后租户 `getRouters` 中 `user`（`component=system/user/index` **未变**）由 `/system` 下移到**顶层**且 `orderNum=1` 生效（`/system` children 18→17）→ `visible='1'` 落 `hidden=true`、改回 `'0'` 复显 → 删除该行后**完全回退**（top 7→6、children 17→18）。负路径：不存在菜单 / 平台专属 perms / 父级非法（含指向菜单 ID 而非 L3 行）均 400；重复挂载 400。配方见 `stepby-vue/tests/e2e/RUN-RECIPE.md` §3.17 |
| **联调发现的真实缺陷（已修）** | `SysTenantNavService::add` 原为 `order_num: Set(dto.order_num)`：DTO 标 `#[serde(default)] Option<i32>`，而列 `sys_tenant_menu.order_num` 是 `INT NOT NULL DEFAULT 0` ⇒ **sea-orm `Set(None)` 会显式写 NULL、不触发列默认值**，导致"不带 `orderNum` 的新增"直接 500（`NOT NULL constraint failed`）。已改为 `Set(order_num_payload(dto.order_num))`（缺省补 0，与 `sys_tenant_service` 根部门 `Set(dto_order.or(Some(0)))` 同口径）+ 新增单测 `test_order_num_payload_defaults_to_zero`（改回旧语义即变红） |

#### MT-2 ✅ **审计器 R1 剩余 61 条 medium 候选从未逐条复核**（**已于 2026-09-26 第十批闭环：R1 61 → 0**）

> **闭环记录（2026-09-28 第十八批复核确认）**：11 处调用点机械扫描 + 逐处人工读码后，R1 从 **61 → 0**：
> ① **1 条死代码删除**（`sys_user.rs::find_page_filtered` 无调用方，实际走 `find_page_with_data_scope`）；
> ② **60 条按四类接受**并登记入 `scripts/tenant-audit-allow.json` 的 `queries`，逐条理由见其 `notes-R1`
> （类 1 主体键精确收窄 / 类 2 管理面主键 + 调用方 `tenant_allowed` / 类 3 全局唯一命名空间键 / 类 4 平台专属面）；
> ③ **并补齐补偿规则 R9「调用点复核锁」**（44 条登记）：R1 的 `file::fn` 豁免是**函数级**的，
> R9 把这些函数的**调用点**重新纳入门禁（键含调用方 `file::fn`）⇒ **新增一个漏 `tenant_allowed` 的调用方 = 新键 = CI 基线差集 FAIL**，
> 从根上消除"R1=0 变假绿"的风险；④ **同批修复 3 处真实缺口**（`assign_user_roles` 漏角色归属校验 ⇒ 跨租户提权、
> `add_user`/`edit_user` 的 `post_ids` 无租户校验、1 处死代码），回归锁 `integration_tests/tenant_binding_guard.rs`（4 用例，
> 已做反向验证：移除守卫即两条"拒绝"用例变红）。
> **结论**：本项**不再是风险敞口**（下表的"为何未清零 / 为什么仍是风险"为闭环前的历史分析）。
> 当前实测：`R1=0 / R3=0 / R2=R4=R5=R7=0`，`tenant-audit --full --gate` **PASS**。

| 维度 | 内容 |
|---|---|
| **现状（历史）** | 本轮实测 `node scripts/tenant-audit.mjs --full`：**R1=61（全 medium）**、R3=10、R6=1、R8=7；R2/R4/R5/R7=0。清单见 `docs/optimization/tenant-audit-report.md`（127 行） |
| **候选形态** | 集中于"**按主键/主体键精确查询**"族：`find_by_id` / `find_by_ids` / `find_by_post_code` / `exists_by_code` / `find_by_hash` / `find_by_client_id` / `find_by_pk` 等（如 `sys_dept.rs:88`、`sys_role.rs:49`、`sys_pat.rs:33`、`sys_oauth_client.rs:34-62`） |
| **为何未清零** | 这类函数的**越权防护在调用方**（服务层 `tenant_allowed(operator_tid, resource_tid)` / `tenant_scope`），审计器的"函数体内无 tenant 证据"判定对它们**天然误报**；白名单 `tenant-audit-allow.json` 当时只登记 `queries:15` 条（**历史快照**；闭环后 `queries` 已扩至 80+ 条，见其 `notes-R1`） |
| **为什么仍是风险** | **无法仅凭"形态像误报"结案**——61 条中任一条若存在**未加归属校验的调用方**，就是跨租户读/改缺口（例如详情类接口漏 `tenant_allowed` ⇒ 按 id 直读他租户行）。前几批只把 **high 候选趋零**（62→61），**medium 从未逐条复核** |
| **影响** | 潜在跨租户读/写（取决于调用方）；也是"R1 数字长期不动"导致的**门禁钝化**——CI 只对"新增 grep 命中"fail，存量 61 条既未修也未登记理由 |
| **前置** | 无（纯静态复核） |
| **建议** | ① 按"仓储方法 → 全部调用方"两跳复核（审计器已给 `27/30`、`17/22` 等调用方比例，可作为排序依据：**优先复核调用方比例低的**，如 `sys_dept.rs::find_by_name_like` 1/1、`sys_job.rs::find_by_name_and_group` 1/1）；② 复核结论写入 `tenant-audit-allow.json` 的 `queries`（带逐条理由）或补函数内 `tenant_scope`；③ 目标：**R1 到 0 或全部有理由**，使 CI 基线真正收敛 |
| **体量** | 中（61 条 × 两跳；建议按调用方比例分批，先做比例 ≤2/x 的约 20 条） |

#### MT-3 ✅ **R3：10 个 Redis 前缀无租户命名空间**（已逐类登记接受理由，**并已写入 allowlist**）

> **闭环记录（2026-09-28 复核确认）**：10 个前缀（`online` / `blacklist` / `sso` / `dict` / `config` / `captcha` /
> `login_fail` / `rate_limit` / `backup` / `scim`）**已全部登记进 `scripts/tenant-audit-allow.json` 的 `redisKeys`**，
> 逐类接受理由见其 `notes-R3`（下表即该理由的真值来源）⇒ 原 X-5「已逐类接受但未写入 allowlist」**已闭环**，
> 当前实测 `R3=0`。

| 前缀 | 出现处（样例） | 本轮判定 |
|---|---|---|
| `online:` | `common_handler.rs:225`、`monitor_cache_handler.rs:37/428/720`、`monitor_online_handler.rs:126/164`（共 26 处） | **接受**：`OnlineSession.tenant_id` 已存在，列表为**分层视图**（平台全量/租户仅本租户），键名本身不承载租户语义 |
| `blacklist:` | `monitor_online_handler.rs:410/627`、`ws_handler.rs:103`、`initialize/mod.rs:3215`（20 处） | **接受**：会话吊销的黑名单以 `token_hash` 为键，全局唯一，无跨租户枚举面 |
| `sso:` | `monitor_cache_handler.rs:40/41/426/741-744`（34 处） | **接受**：D6 已结案（第九批）——不引入 `tenant:sso_rt:{tid}` 索引，正确性由"不截断扫描 + `RefreshBinding` 按 tid 过滤"保证 |
| `dict:` / `config:` | `monitor_cache_handler.rs:31/395`、`sys_config_service.rs:80/82` | **接受**：`config:` 已两层（`config:def:{key}` + `config:{tid}:{key}`，R8.2 PASS） |
| `login_fail:` / `captcha:` | `auth_service.rs:351/626/679/1088/1315/1481` | **接受**：`user_name` 全局唯一（F-1 定案）⇒ 计数键无需租户维度 |
| `rate_limit:` | `middleware/rate_limit.rs:72/339/342`、`sys_rate_limit_service.rs:32` | **接受**：限流在**租户解析之前**执行，本质无租户维度（`sys_rate_limit` 无 `tenant_id` 列，已收敛为平台专属） |
| `backup:` | `sys_backup_handler.rs:84/121/186` | **接受**：备份为平台专属（整库），锁键按 `operator.user_id` |
| `scim:` | `scim_group_service.rs:53/816/822`、`sys_user_service.rs:1134` | **接受**：SCIM 组同步锁按 `group_id`，组本身带 `tenant_id` 且读写已过滤 |

> ~~**建议**：无需代码动作；建议把本表并入 `tenant-audit-allow.json` 的 `redisKeys` 说明（当前仅 1 条），使 R3=10 从"候选"转为"已登记接受"，避免每次复核重复消耗。~~
> **✅ 已执行（2026-09-28）**：本表 10 个前缀**已全部并入** `tenant-audit-allow.json` 的 `redisKeys`（现共 10 条）+ `notes-R3` 逐类理由，R3 实测为 0。

#### MT-4 ✅ **反代可信环境部署确认**（= E-2）—— **代码侧已闭环**；剩余为运维动作

> **闭环记录（2026-09-28 回代码复核）**：文档原建议的"启动期自检"**已落地并实机验证**：
> `initialize::tenant_host_chain_self_check`（`initialize/mod.rs:284` 调用，实现见 `:3259-3306`）
> 在 `server.trusted_proxies` 为空**且**存在**可解析**的 `sys_tenant_domain` 绑定行时打 **WARN**，
> 明确指出"域名链路将静默失效、请把网关 IP 段写入 `trusted_proxies`"⇒ 静默失效风险已可被启动日志发现。
> **剩余（纯运维动作，非代码缺口）**：生产环境按实际网关 IP 段配置 `trusted_proxies`（已列入 `deploy/README.md §7.1` 上线核对清单）。

| 维度 | 内容 |
|---|---|
| **现状** | 域名链路（`X-Tenant-Code` / host→tid）**仅在直连 peer ∈ `server.trusted_proxies` 时采信 header**（`middleware/tenant_host.rs`，与 SSO 侧 `is_trusted_proxy` 同源实现） |
| **前置** | 生产反代**必须**把网关 IP 段写入 `trusted_proxies` |
| **影响** | 未配置 ⇒ 域名链路**静默失效**（header 不采信 ⇒ 全部回落平台租户），且**无报错**——排障成本高 |
| **建议** | ① 部署 runbook 显式列为**上线检查项**；② 可选加固：启动期若 `trusted_proxies` 为空但已存在 `sys_tenant_domain` 行，打 **WARN** 日志（低成本、可发现静默失效） |

#### MT-5 🟡 **ACME 证书签发**（= E-1，明确不进本仓）

证书属网关职责（蓝本 §30.2.3-①），通配符 vs 每域名由运维决定。**无需代码动作**，仅登记。

#### MT-6 ✅ **pg/mysql 的租户索引执行计划**（= P2-6 尾项）—— **已实测（真容器），本行原「未验证」已过期**

> **闭环记录（2026-09-26 首次实测 / 2026-09-28 第十九批复跑确认）**：与 §0.5 权威状态表一致 ——
> 用**真容器**（`stepby-postgres` / `stepby-mysql`）建**等价表 + 同款索引 DDL**（`idx_{table}_tid` / `idx_{table}_tid_time`）
> + **倾斜造数** + `ANALYZE` + `EXPLAIN`，复现脚本 `scripts/verify/mt6-tenant-index-plan-{pg,mysql}.sql`。
> **本轮（2026-09-28）按脚本头的命令原样复跑，结果与结论逐条一致**：
> · **PG**：重租户 `tid=1`(1000 行) ⇒ `Index Scan Backward using idx_..._tid_time`（**无 Sort**）；稀有租户 `tid=2`(5 行) ⇒
>   `Index Scan using idx_..._tid`（**无 Seq Scan**）；单列索引表 ⇒ `Index Scan using idx_..._tid`；计数对照 `rows_tid2 = 5` ✓
> · **MySQL**：1005 行微表下重租户 ⇒ `type=ALL + Using filesort`（**优化器主动放弃索引**，属"几乎整表"的合理代价选择），
>   稀有租户 ⇒ `idx_..._tid_time` + `Backward index scan`；**55,005 行规模下三个租户（5 / 5,000 / 45,000 行）全部**
>   ⇒ `idx_mt6_big_tid_time` + `Backward index scan; Using index`（覆盖索引）；计数对照 45000 / 5 / 5000 ✓
> ⇒ **两方言均无"倾斜导致租户查询退化"的真实缺陷**；口径（**不得**对 MySQL 小表断言"必须命中索引"）已写入脚本头与 `deploy/README.md §7.1`。

| 维度 | 内容（历史记录，状态见上方闭环块） |
|---|---|
| **已做** | SQLite 实测（`integration_tests/tenant_index_plan.rs`）：倾斜 1000:5 + `ANALYZE` 后 `sys_logininfor`（复合）/`sys_frontend_error`（单列）均命中 `idx_*_tid(_time)`，无全表扫描（退化即 fail） |
| ~~**未做**~~ | ~~**pg / mysql 的 `EXPLAIN`**~~ ⇒ **✅ 已完成**（见上方闭环块：真容器等价表 + 同款索引 + 倾斜造数 + `EXPLAIN`，两方言均无真实退化） |
| **影响** | 若某方言计划器在倾斜数据下退化为全表扫描 ⇒ 租户分页查询性能劣化（**功能性无影响**）——实测**未发生** |
| **建议** | ✅ **已执行**：结论已回填（本节 + `deploy/README.md §7.1`）；脚本可随时复跑（幂等，收尾自删临时表） |

#### MT-7 ✅ **`system:backup:` 拆出"只读"给平台普通角色**（已裁决并落地，批次 A）

| 维度 | 内容 |
|---|---|
| **现状** | 已按"模式而非裸 bool"落地三档能力位 `backup.visibility = off \| view_only \| full`（默认 `off` = 现状零行为变更）。`system:backup:` 仍整体在 `PLATFORM_ONLY_PERM_PREFIXES`（矩阵档位 Tier2）；`tier2-filter-matrix §3` 的**三重拦截**（授权拦截 + 菜单退出迁移 + 请求层守卫）**全部保留**，只是 `view_only`/`full` 时按档放行只读子集 |
| **裁决结论** | ① `off`（默认）⇒ 租户与平台普通角色均不可见（= 现状）；② `view_only` ⇒ 仅 `list` / 纯数字详情（200），**下载/恢复/删除恒 403**；③ `full` ⇒ 追加下载；**写面（创建/恢复/删除）不属任何档位**，恒平台专属（恢复会覆盖现库，无安全边界可守） |
| **落地要点** | 注册表 `KNOWN_FEATURES` 改名（`backup.readonly_visible` → `backup.visibility`）+ `CAPABILITY_UNLOCKED_PERMS` **拆两档**（`view_only` ⇒ `list`/`query`；`full` ⇒ `download`）；请求层 `TENANT_VISIBLE_ROUTES` 由三元组扩为四元组（含 `required_mode`），放行判定复用 `features::mode_reaches`（`pub`）单一事实源；`mode_reaches` 单测锁死 `off < view_only < full`（write 面恒不解锁） |
| **升级注意** | 旧键 `backup.readonly_visible` **已失效**（未知 key 静默忽略 ⇒ 回落 `off`）；迁移把旧 `on` ⇒ 新 `view_only`（**保守**，不自动升级为可下载）。见 `deploy/README.md §7.2` |
| **联动** | F-2 定案"整库备份保留 + 租户数据包导出、不做租户级恢复"⇒ 恢复面即便未来开放也必须先为 `sys_backup_log` 接入 `tenant_scope` 才能从 Tier2 改 Covered |

#### MT-8 ✅ **蓝本 §4.3 / §5.1 / §5.2 / §5.3 存在过期行（1 处与现行设计相反）** —— **已就地订正**

> **闭环记录（2026-09-28）**：5 处已就地订正（其中 (c)/(d) 经复核**已被 2026-09-26 的批量订正覆盖**，本次再次回代码确认一致）；
> **最关键的是 (e)**：§5.3 的"**dept 树根=租户（推荐）**"已改为"租户唯一事实源 = `sys_tenant`，
> `sys_tenant.dept_id` 仅组织树挂载根，二者**无相等关系**"，并明确标注原说法**已作废**（该行会误导读者按 `dept_id` 建租户）。

| # | 位置 | 现状原文 | 与真值冲突 | 订正建议 |
|---|---|---|---|---|
| a | §4.3 `:160` | `refresh_token/revocation \| 中 \| D3` | D3 的 refresh 轮换 + RFC 7009 吊销**已落地**（§九） | 标 ✅，仅 intraopection 留需求驱动 |
| b | §4.3 `:164` | `SCIM/管理 API \| 低优先 \| D12` | **D12 已落地**（§十七；含 Group 映射） | 标 ✅ 指向 §十七/§二十五 |
| c | §5.1 `:173` | N2 `记录，立项处理` | Phase **1/2/3 均已落地** | 改"✅ 已落地（§七/§二十六/§二十七）" |
| d | §5.2 `:192` | `立项前置 \| §5.5 评审清单 + N2 统一铺开 + E3 模板 \| 多租户立项时` | 上述三项**均已落地** | 标 ✅ 已闭环 |
| e | **§5.3 `:197`** | `tid 载体：JWT claim tid + **dept 树根=租户（推荐）**` | **与 §27.1 决策相反**——现行设计为"`sys_tenant` 为**唯一事实源**，`sys_tenant.dept_id` 仅是组织树挂载根，二者**无相等关系**"（`sys_tenant_service.rs:1-9`） | **必须订正**（该行会误导读者按 dept_id 建租户） |

#### MT-9 ✅ **`topic-sso-multitenant-final-audit-2026-09-23.md` 四处过期快照未回填**（= 台账 D-4） —— **已就地订正**

> **闭环记录（2026-09-28）**：§5.2 整表加"状态"列（S1–S5 全 ✅）、§5.3 加"状态"列并**补齐 D11**
> （原表止于 D10 且无状态列）、§9.4 的 S1/S2/S4/S5 由"待执行"改为 ✅ 已闭环；
> §5.4 残余风险第 1 条经复核**已按 D1 定案改写**（改走同源反代 / BFF，属部署约定而非待办）。
> 口径与台账 §5.1 的 D1–D11 表**逐项对齐**。

| # | 位置 | 现状原文 | 真值 | 订正建议 |
|---|---|---|---|---|
| a | §5.2 `:103-109` | 列 **S1/S2/S3/S4/S5** 为"短期批次（建议两周内按序执行）" | S1/S2/S4/S5 **均已闭环**（蓝本 §一）；S3（`online:` 值脱敏）**已落地**（`monitor_cache_handler.rs:48-50`） | 整表回填 ✅ 并指回蓝本 §一 |
| b | §5.3 `:113-124` | D1–D**10** 需求驱动表，**无状态列、缺 D11** | D2/D4/D5 已落地；D1/D3/D7 部分；D6 已结案；D9 部分（key_id 已补）；D10 已收口；D8/D11 定案不修 | 改用台账 §5.1 的 D1–D11 表口径 |
| c | §5.4 `:128` | 残余风险 1 写"同源部署假设……跨域部署整链路断裂——D1 需求驱动" | D1 已定案**改走同源反代 / BFF 网关**（不做跨域三件套） | 按定案改写（残留"网关反代"部署约定） |
| d | §9 `:190-193` | 再次列 S1/S2/S4 为待执行 | 同 a | 同 a |

#### MT-10 ⚪ **需求驱动 / 范围外登记**（原「登记不实现」4 项中 2 项已按准则⑥改为开关落地）

| 项 | 内容 | 定案 |
|---|---|---|
| 前端业务列表页"租户归属列/筛选器"（= F-6 / 蓝本 §28.5-8 / P3-4） | 业务页天然只见本租户数据，加列零收益 | **✅ 已落地为开关**（批次 1b）：`[ui].show_tenant_column = auto \| always \| never`，默认 `auto` **= 原定案行为**（仅平台操作者可见）；`TenantColumn` 组件已接入操作日志/登录日志/前端错误日志/用户管理。**原"定案不加"的表述已失真** |
| 租户自助域名管理（= E-6） | 本期仅平台可管域名 | **✅ 已落地为能力位门控**（批次 1c）：`tenant.domain_self_service`（默认 `off` = 现状），`full` 时租户可自助增删**本租户**域名且**只能自定义域名**（需 DNS TXT 验证）。**原"延后至 P3 之后"的表述已失真** |
| `tenant_code` 登录页体现（= E-7） | `user_name` 全局唯一，登录链路不解析租户 | **设计内**，`tenant_code` 只服务域名/展示/管理员用户名前缀 |
| 租户自建 OAuth provider 可见性（= P1-2） | `find_all_enabled(Option<i64>)` 已按 `tenant_id IN (0, tid)`；公开路由已接 `HostTenant` | **已落地**——保留在此仅为提醒"须与 E-2 部署确认联动"（域名链路不生效则该能力对租户不可见） |
| **NL2SQL 整专题**（= 台账 §5-X-2） | `grep sys_ai_/nl2sql/ai_credit/query_policy` **0 命中**；P3-1 余 4 子能力（操作引导 / 代码生成增强 / 错误诊断 / 文档问答）未决策 | 业主已声明"**NL2SQL 以后做专项分析，其它的都默认要实现**" ⇒ 本专题**仅登记不做**，其余"登记类"项按准则⑥一律落地为集成点/开关（本轮已全部完成） |

#### MT-11 ✅ **台账 §7「建议执行顺序」未回填状态** —— **已回填**

> **闭环记录（2026-09-28）**：台账 §7 的顺序表已加**状态列**（9 个批次全 ✅ 已执行）+ 抬头"（历史计划，已全部执行完毕；状态回填于 2026-09-28）"。

台账 §7（`:342-356`）仍以"安全批 P0-2+P0-3 / 安全批 P0-1 / 隔离批 P1-1 / 回归批 P2-1+P2-2 …"的顺序表呈现，**全部已执行完毕**却无状态列 ⇒ 读者易误判"还有 9 个批次待做"。**建议**：表头加状态列并全量标 ✅（与 §8.1 一致）。

---

## 2. SSO 专题

### 2.1 逐章核查结论（终稿 `topic-sso-multitenant-v4-final-2026-09-23.md` + 审计文档）

| 章节 | 主题 | 本轮判定 | 证据 |
|---|---|---|---|
| §1–§3 | 方案演进 / 三版盲区 | 历史分析，无待办 | — |
| §4.1–§4.3 | 跨域部署、静态/动态 client、其余定案 | 跨域三件套**未落地**（**定案不做** → SSO-2） | `sso_handler.rs:42`、`utils/auth.ts`（`sameSite:'lax'`，无 domain）、Grep `frontend_base_url` **0 命中** |
| §5–§9 | 令牌/绑定/consent 定案 | 已落地 | `sso_service.rs`（`GETDEL` 轮换、`redirect_uri` 强制、`consented_at`、软删级联） |
| §10 | 三个 P0 最终定案 | 已落地 | 蓝本 §十五/§十六（client 粒度级联、RS256 懒生成） |
| §11–§12 | 缓存/安全头等 | 已落地（`no-store` 四端点） | 终稿 §15 核查表 |
| §13-F1 | 启动幂等转写（绑定 TTL 1h < 历史 JWT TTL 24h 窗口） | 已落地 | 终稿 §15 遗漏 #1 补齐记录 |
| §14 #1–#21 | P0×4 + P1×17 实施表 | 已落地（终稿 §15 逐条对表 + 7 处遗漏补齐） | 终稿 `:378-399` |
| §14 #22 | 文档同步六件套 | 已落地 | `architecture-reservation.md` 已回填；`menu-id-registry.md` 已建 |
| §14 #24 | 需求驱动 9 项 | 见 SSO-1/2/3/4/5/7 | 终稿 `:372` |
| §15 | 实施后核查 + 降级留痕 3 项 | 已记录；**尾注过期** → SSO-8 | 终稿 `:394-397`、`:404` |
| D1 | 跨域三件套 | **未落地 · 定案不做** | → SSO-2 |
| D2 | RS256 + jwks_uri | ✅ 已落地 | `sso_service.rs:468-494`、`:1535-1548`（kid=client_id） |
| D3 | refresh + revocation + introspection | refresh ✅ / revocation ✅ / **introspection ✅ 已落地为默认关开关（批次 D）** | `[sso].introspection_enabled` 默认 false ⇒ /sso/introspect 404；开启后 discovery 追加 introspection_endpoint → SSO-1 |
| D4 | prompt 族 + acr/amr | ✅ 已落地 | 蓝本 §十、§六 E5 |
| D5 | pairwise subject + sector_identifier | ✅ 已落地 | 蓝本 §十九 |
| D6 | Redis 租户命名空间 | ✅ **已结案**（第九批：不引入索引 + 修不截断扫描） | `sys_tenant_service.rs:1438-1443` |
| D7 | 指标告警 | 指标 ✅ / **告警规则 ✅ 已内置 4 条模板（批次 E）** | `deploy/prometheus/rules.yml` 的 `stepby-sso` 规则组 → SSO-6 |
| D8 | `sys_sso_*` 命名治理 | **未落地 · 永久不修** | → SSO-4 |
| D9 | consent ticket / 密钥轮换 / authorize GET 审计 / logo_uri 代理 | **key_id 版本列 ✅**；authorize GET 审计 ✅ 与 logo_uri 代理 ✅（批次 D）、**`client_secret` 零停机轮换 ✅（第十五批）**、**consent ticket ✅（第十八批，默认关开关 `[sso].consent_ticket = off\|required`）** 均已落地 ⇒ **四子项清零** | `entity/sys_oauth_client.rs:41-44` + `m20260926_000004` + `m20260927_000001` + `sso_service.rs::issue_consent_ticket` → SSO-3 |
| D10 | RS256 私钥 HSM/KMS | **未落地 · 需求驱动（合规触发）**；信封加密 + 读取点收敛（第九批）已就位 | `initialize/mod.rs:2637` → SSO-7 |
| D11 | userinfo 短 TTL 缓存 | ✅ **已落地为默认关开关**（本轮）：`[sso].userinfo_cache_ttl_secs` 默认 0 = 不缓存，> 0 时硬上限 300s | → SSO-5 |
| 审计 §5.2 | S1–S5 | 全部闭环；**表未回填** | → MT-9a |
| 审计 §5.3 | D1–D10 | 同终稿；**无状态列** | → MT-9b |
| 审计 §5.4 | 残余风险 5 条 | 1 需改写；2/3/4/5 接受现状 | → MT-9c；见下"残余风险登记" |

**SSO 残余风险登记（接受现状，非缺口）**：① 同源部署假设（定案走网关）；② issuer 开发态按 Host 推导（生产 https 强校验兜底）；③ `email_verified` 恒 false（无邮箱验证流程，RP 自行处理）；④ F1 阻断为过渡代码（历史 JWT 全过期后可移除，`auth.rs:81` 已标移除条件）；⑤ consent 页外链 logo（格式校验后仍外链渲染，D9 可升级为代理——定案不修）。

### 2.2 未执行 / 需后续处理项明细

#### SSO-1 ✅ **D3 introspection 端点**（批次 D 已落地为默认关开关）

- **现状**：`[sso].introspection_enabled` 默认 `false` ⇒ 路由不存在（404）= 改造前行为；开启后 `/sso/introspect` 可用且 discovery 追加 `introspection_endpoint`（且仅对签发该令牌的客户端返回 `active:true`）。
- **原判定/原理由（历史记录）**：AT 已是 **RS256 可本地验签的 JWT**（D2 落地）+ 短 TTL ⇒ RP **本地验签**即可；introspection 主要服务**不透明令牌**场景，本系统对 RP 不发不透明 AT。—— **与实现不符**：可本地验签的是 **ID Token**，`access_token` 自 v4-P0-A 起是**不透明令牌**（`sso:at:{sha256}`）。
- **落地落点**：`router/sso_router.rs` + `sso_service.rs`（RFC 7662 语义）。

#### SSO-2 ⚪ **D1 跨域三件套**（定案：改走同源反代 / BFF）

- **现状**：Cookie 由前端写入 `sameSite:'lax'`、**无 `domain`**（`stepby-vue/src/utils/auth.ts:5-12`）；`authorize` 的 302 用**相对路径** `/login?...`、`/sso-consent?...`（`sso_handler.rs:114-139`）；Grep `frontend_base_url` **0 命中**。已落地的是 `isSafeRedirect` 白名单（开放重定向防护）。
- **定案理由**：① 第三方 Cookie 已被主流浏览器逐步禁用，`SameSite=None` 路线长期不可靠且扩大 CSRF 面；② 独立域名诉求用网关反代同站闭环。
- **建议**：维持；在部署 runbook 明确"**同域反代约束**"（跨域部署整链路断裂的已知边界）。

#### SSO-3 ✅ **D9 四子项**（consent ticket / 密钥轮换 / authorize GET 审计 / logo_uri 代理 —— **四项全部已落地**，consent ticket 于第十八批落地为默认关开关）

- **已落地**：① `sys_oauth_client.key_id` 密钥版本列（`entity/sys_oauth_client.rs:42-44`、`m20260926_000004`，**仅补列不轮换**）；② **authorize GET 审计**（批次 D）—— `[sso].audit_authorize_get` 默认 `false`，开启后 `authorize` 成功写一条操作日志（client_id / redirect_uri / scope / peer，best-effort）；③ **logo_uri 代理**（批次 D）—— `[sso].proxy_logo_uri` 默认 `false`，开启后 consent 页 logo 经 `/sso/client-logo/{clientId}` 反代（SSRF 双校验 + 仅 `image/*` + 256KB + 5s + **不跟随重定向**），关闭时前端走历史 `logoUri`；④ **`client_secret` 零停机轮换**（**第十五批**，2026-09-27）—— 实体新增 `previous_client_secret_hash`（`entity/sys_oauth_client.rs:41`）+ 迁移 `m20260927_000001` + 存量库幂等补列；`verify_token_client` 新旧两把**等时比较**回退（命中旧密钥打 WARN），`rotate_client_secret` / `clear_previous_client_secret` 两条路由结束读取期；列默认 `NULL` = 单密钥（零行为变更）。
- **原判定/原理由（历史记录）**：① consent ticket —— `scopes_subset` 越权拦截 + 批准即所见 + `auth_time` 服务端权威注入已闭环实际风险，签名票据增益趋零；② authorize 发码 GET 审计 —— 发码无副作用、有限流、登录日志可溯源，不为单端点扩展 oper_log 中间件；③ logo_uri 代理 —— 服务端已做 http(s) 绝对地址 + host 非空 + ≤500 字符校验；④ **密钥轮换本身**（双密钥读取期 + 恢复演练）—— 原判"无当前需求场景，属 runbook 层面"（CONFIG_ENC_KEY 保管见 deploy/README §3.4）；**该判定已于第十五批按准则⑥（"不进本仓"改判为"提供集成点/开关"）落地**，见上"已落地"④。
- **维持登记为单独专题**：**已清零** —— 原「仅 consent ticket 仍登记」已于**第十八批**按准则⑥落地为默认关开关
  `[sso].consent_ticket = off | required`（`off` = 现状；`required` = 一次性服务端票据 + 回显参数逐字比对 + 归属校验 + 单次消费），
  可证伪单测见台账 §8.23。
- **建议**：consent ticket 默认 `off`（已用同源反代 + 严格 CSP 收敛浏览器面的部署可保持默认）；
  合规要求"同意参数不可被中间人篡改"或同意页可能被第三方嵌入时置 `required`。
  密钥轮换已具备双密钥读取期，`key_id` 列亦已就位（历史版本标识无需数据迁移）。

#### SSO-4 ⚪ **D8 `sys_sso_*` 命名治理**（永久不修）

表仍为 `sys_oauth_client` / `sys_oauth_consent` / `sys_pat`，键前缀 `sso:`。定案理由：全局改名是破坏性 churn（表名/键前缀全量替换 + 三方言迁移），收益仅命名美观；触发条件"运维混乱"未出现。

#### SSO-5 ✅ **D11 userinfo 短 TTL 缓存**（本轮改判为默认关开关）

- **现状**：`[sso].userinfo_cache_ttl_secs` 默认 `0` = **不缓存 = 改造前行为**；`> 0` 时按 AT 哈希做服务端缓存，**硬上限 300 秒**（常量 `USERINFO_CACHE_MAX_SECS`）。
- **原判定/原理由（作为默认关闭的依据，历史记录）**：与原则 C「停用即断链」及 D3「吊销即时生效」直接冲突——缓存 userinfo 会削弱吊销即时性。该冲突**真实存在** ⇒ 故**默认关**（而非永久不做）；开启时以 300s 硬上限收敛影响面。

#### SSO-6 ✅ **D7 告警规则**（批次 E 已内置模板）

`deploy/prometheus/rules.yml` 的 `stepby-sso` 规则组已内置 4 条告警模板：**令牌失败率 / 服务端错误 / 授权被拒突增 / 吊销链路静默**（基于 `stepby_sso_events_total{event,outcome}`）。**阈值是保守默认值**，仍需运维按规模调优。（原判定/原理由：告警规则属 Prometheus/Alertmanager 运维配置，按 E-1/E-2 同口径不进本仓——现改为**内置模板 + 运维侧调优**。）

#### SSO-7 🟡 **D10 HSM/KMS 托管**（需求驱动·合规触发）

现状：私钥**信封加密落库**（`seal_sensitive_value`）+ 第九批已把 `CONFIG_ENC_KEY` 读取收敛到 **Settings 单一入口**（`initialize::ensure_sso_v4_columns(db, &settings.config_enc_key)`）⇒ 未来接 KMS/HSM **只需改配置层一处**。合规触发时再上。

#### SSO-8 ✅ **终稿尾注与世界真值不符** —— **已复核一致（无需再改）**

> **闭环记录（2026-09-28）**：`topic-sso-multitenant-v4-final-2026-09-23.md` 尾注**已不再**出现"§S5 仍为唯一待验证项"，
> 现文本为"§14 表 + §13-F1 已全部实施；S1–S5 已闭环；剩余为 §14 #24 需求驱动项（见 D1–D11）"，**与世界真值一致** ⇒ 本项**无需再改**。

终稿 `:404` 仍写"**§S5 仍为唯一待验证项**"，而 S5（多租户接缝评审）已随 Phase 2/3 立项落地（蓝本 §一 §5.5 + §二十六）。**建议**：改为"§14 表 + §13-F1 已全部实施；S1–S5 已闭环；剩余为 §14 #24 需求驱动项（见 D1–D11）"。
（另：审计文档的四处过期快照见 **MT-9**，属同一批文档订正。）

---

## 3. workflow 专题

### 3.1 逐章核查结论

| 章节 | 主题 | 本轮判定 | 证据 |
|---|---|---|---|
| §1 | 未开始执行项（13 项） | 全部闭环 | 台账 §1 逐项状态行 |
| §2 | 核心逻辑批次表 | 全部闭环（含 2-5 data_scope、2-11′ PAT 边界） | 台账 §7「批次 2」 |
| §3 | V6 锚点可信度审计 E1–E7 | 全部闭环 | 台账 §7「V6/V7 发现项」 |
| §4 | 批次 0–5（40+ 条目） | 全部闭环；**§7 中 4-10 行仍标 ❌** → WF-1 | 台账 `:333` vs §7.9 第 13 行 |
| §5 | 补充项 | 已并入 W/O/I 台账 | 台账 §4/§5 |
| §6 | 遗漏与新发现 | N-1…N-10 全部闭环 | 台账 §6 逐条 ✅ |
| §7.1–§7.12 | 实施记录 | 逐批落地；7 处遗漏已补齐 | §7.5 核查确认段 |
| §7.13–§7.20 | 第二–九批实施记录 | 全部落地（含 W-18/W-19 生成器、第九批跨专题） | 各节门禁块 |
| §8 | 收敛声明与遗留待拍板（D1–D6 / S-1–S-3） | **待拍板清零**；D1–D6 已拍板；S-1/S-2/S-3 已落地 | 台账 §2 S-1…S-3 状态列；`config` `[flow] scan_lock_enabled` |
| 台账 §1.1–§1.4 | W-1…W-20 | **全闭环**（W-16/W-17/W-18/W-19 已由第二/四批落地） | 台账逐项状态行 |
| 台账 §2 | S-1/S-2/S-3 | 已拍板并实施 | `[flow].scan_lock_enabled`（默认 false）+ `test_msg_site_illegal_to_addr_silently_succeeds` |
| 台账 §3 | D-1…D-8 文档订正 | **全部已订正** | 台账 `:262-269` 逐项落点 |
| 台账 §4 | O-1…O-5 | 全部闭环 | 台账 `:283-288` |
| 台账 §5 | I-1…I-4 | 全部闭环（flow 6 处 `tenant_scope` + 3 处按设计不带） | 台账 `:296-302` |
| 台账 §6 | N-1…N-10 | 全部闭环 | 台账 §6 逐条 |
| 台账 §7 | 已闭环对照 | 自洽；**§7 中 4-10 行为唯一矛盾** | → WF-1 |
| 台账 §8 | 建议执行顺序 | **未回填状态**（列 W-1/W-6/W-14/W-5/W-4/W-3/W-12/W-8/W-9/W-7 等为待执行） | → WF-3 |

### 3.2 未执行 / 需后续处理项明细

#### WF-1 ✅ **台账 §7「已闭环对照」中 4-10 行与 W-18 矛盾** —— **已就地订正**

> **闭环记录（2026-09-28）**：该行已是 ✅（W-18 已实施），本次**补上指向**——"见 §1.4 W-18 状态行"。

台账 `:333` 写"4-10 gen_table 模板 **❌**（W-18，需求驱动）"，而同一台账 §1.4 的 W-18 行与方案 §7.9 第 13 行均为"**已实施（2026-09-26 第四批）**"。**建议**：`❌` 改 ✅ 并指向 W-18 状态行。

#### WF-2 🟡 **单实例部署假设（`[flow].scan_lock_enabled` 默认 false）**

| 维度 | 内容 |
|---|---|
| **现状** | `flow_timeout_scan` 采用**文件级第二开关** `flow.enabled` + **可选** Redis `SET NX EX` 扫描锁（`lock:scheduler:flow_timeout_scan`，Lua CAS 释放）；默认 `false` = **接受单实例部署假设**（缺省行为与旧版逐字节一致，开关关闭时不发锁命令） |
| **前置** | 多实例部署时**必须**置 `scan_lock_enabled = true`（`config.toml.example` 已注释说明） |
| **影响** | 多实例 + 开关关闭 ⇒ 多实例并发扫描同一批超时任务；**正确性由逐任务 SETNX 去重 + `last_reminded_at` 兜底**，锁只省重复扫描（不产生重复提醒） |
| **建议** | 登记为**部署检查项**（与 MT-4 同批）；如需更稳，可加启动期 WARN：多实例探针不可靠，故不做——保持注释声明的做法 |

#### WF-3 ✅ **台账 §8「建议执行顺序」未回填状态** —— **已回填**

> **闭环记录（2026-09-28）**：该节实为 **fenced 代码块**（非表格）且每一行**原本已带 ✅ 已执行**、
> 并已有 2026-09-26 抬头；本次再补 2026-09-28 抬头行，使"历史计划 + 已全部执行"一眼可见。

台账 `:349-363` 仍以"【立即·安全】W-1、W-6、W-14 …【前置拍板】S-1/S-2/S-3"的**施工计划**形态呈现，**全部已执行完毕**却无状态列。**建议**：加状态列全量标 ✅（与 §7 一致），或加"（历史计划，已全部执行）"抬头。

#### WF-4 ⚪ **需求驱动/声明关闭（非缺口，仅需不要误判为未做）**

| 项 | 定案 |
|---|---|
| `sys_config` 第二开关 + 分布式锁（= S-1） | 保留文件级开关 + 可选扫描锁（见 WF-2） |
| 非法 `to_addr` fail-fast（= S-2） | **声明关闭**（dispatch 静默成功是全系统既有契约），成本已由 `test_msg_site_illegal_to_addr_silently_succeeds` 锁死 |
| `biz_type` 生成器模板（= W-18）/ `tpl_category=flow` | 已实施 |
| flow 权限登记口径（= D-7） | 仅登记 `system:flow:list`；审批端点走"仅登录白名单 + 服务层归属/PAT 校验"——**非"缺按钮级 perms"** |
| `find_todo_page` / `count_pending` / `find_timeout_candidates` | 按设计不带 `tenant_scope`（前两者按 `assignee_id = me` 主体键精确收窄；后者为后台跨租户扫描）——**已闭环，勿重复怀疑** |

---

## 4. 跨专题与三专题之外

### 4.1 跨专题新发现

| # | 项 | 性质 | 建议 | 状态（2026-09-28 复核） |
|---|---|---|---|---|
| X-1 | **R1 61 条 medium 未复核**（= MT-2） | 唯一实质风险敞口：审计器对企业"按主键/主体键查询"族天然误报，但**未逐条复核就无法排除个别调用方漏归属校验** | 按调用方比例分批复核（先做 ≤2/x 的约 20 条），结论落 `tenant-audit-allow.json` 或补函数内过滤 | ✅ **已闭环**（2026-09-26 第十批）：R1 **61 → 0**（1 条死代码删除 + 60 条按四类接受并入 allowlist）+ 新增 **R9 调用点复核锁**（44 条）防"R1=0 变假绿"；同批修复 3 处真实缺口。见 MT-2 |
| X-2 | **文档失真 14 处**（MT-8 a–e / MT-9 a–d / MT-11 / SSO-8 / WF-1 / WF-3） | 纯文档，但其中 **MT-8e（§5.3「dept 树根=租户」）与现行设计相反**，误导性最强 | 一批订正（均为小改动） | ✅ **已订正**：**9 处就地改写**；另 **4 处（MT-8 c/d、MT-9 c、SSO-8）经回文件复核已与真值一致**（早前批次已订正），本轮仅确认、未做无意义改写。MT-8e 已明确标注原说法**作废** |
| X-3 | **NL2SQL 整专题 0 代码** | 台账 §5-X-2；业主已声明"AI 本体暂缓" ⇒ 范围外 | 仅登记；若启动需重新立项（含 P3-1 余 4 子能力决策） | ⚪ **维持范围外**（业主明示"以后做专项分析"，非缺口） |
| X-4 | **运维/部署前置 4 项**（MT-4 反代白名单 / MT-5 ACME / MT-6 pg·mysql EXPLAIN / WF-2 多实例扫描锁） | 代码侧已就绪或明确不进本仓 | 汇总进部署 runbook 的上线检查清单 | ✅ **代码/验证侧已全部闭环**：MT-4 启动自检已落地（`tenant_host_chain_self_check`）、MT-5 改为 ACME webhook 集成点、**MT-6 两方言 EXPLAIN 已真实测**（真容器 + 复现脚本，2026-09-28 复跑确认，见 MT-6）、WF-2 升级为 `[scheduler].cluster_mode` + `replicas` 误配启动 WARN；清单见 `deploy/README.md §7.1`。**仅"实际签发证书 / 实际多副本部署"两项属运维动作**（非代码缺口） |
| X-5 | **R3 10 前缀已逐类接受但未写入 allowlist** | 复核对账成本 | 把 §MT-3 表并入 `tenant-audit-allow.json` 的 `redisKeys` 说明 | ✅ **已闭环**：10 个前缀已全部写入 `redisKeys` + `notes-R3` 逐类理由，当前实测 `R3=0`（见 MT-3） |

### 4.2 本轮"主动排查"确认无问题的面（供复查排除，避免重复怀疑）

| 面 | 取证 |
|---|---|
| P0-1 租户吊销链完整性 | `revoke_tenant_sessions` 五段（`online:*` Lua 吊销 / `sso:rt:*` 全量清扫 / legacy 回查 / RT 分批 DEL / PAT 即时置 '1'）+ `token_refresh` 租户态闸门（`sso_service.rs:1243-1255`，Redis 异常 fail-closed） |
| P0-2 role_key 提权 | `Model::is_platform_super_admin()` = `is_system && tenant_id == 0`（`entity/sys_role.rs:44/71`）+ `m20260926_000001` + `initialize::ensure_role_is_system_column` 兜底；全仓无 `role_key == "admin"` 提权判定 |
| P0-3 唯一域语义对齐 | `find_by_role_key_in_tenant(role_key, tenant_id)`（`repository/sys_role.rs:65-76`）与 `uk_sys_role_tenant_key` 对齐 |
| 平台专属前缀一致性 | `PLATFORM_ONLY_PERM_PREFIXES` **9 项**（`common/tenant.rs:108-118`，含 `system:rateLimit:`）与迁移清单由单测 `platform_only_prefixes_match_migration_lists` 双向保持一致 |
| 矩阵与门禁 | Covered **29** / Tier2 **1**（仅 `sys_backup_log`，三重拦截）；`ensure_menu_filter_coverage` 在授权链路**实际调用**；R8.7 断言三件套齐备 |
| 审计器硬指标 | `R2=0 / R4=0 / R5=0 / R7=0`；`R8.1–R8.7` 全 PASS（本轮实测） |
| 三仓仓库卫生 | `git fsck` 悬挂提交 = **0**（root / stepby-axum / stepby-vue） |
| 门禁基线 | 后端 `cargo test --workspace --lib` **1020 passed / 0 failed + governance 9 passed**、`clippy -D warnings` 0、`fmt --check` 0；前端 `vue-tsc` 0 / `eslint` **0 error 0 warning** / `vitest` **813 passed（54 文件）** / `deps:check` 0；`tenant-audit --full --gate` **PASS**；e2e 全量三段 **107 + 223 + 446 = 776 通过 / 0 失败**（2026-09-28 在**最终产物**上实测，三段 EXIT=0，数字见 §0.13 与台账 §8.25-F）。**第二十二批复核**（同日）：`cargo test --lib` **1038** / vitest **819** / e2e 三段 **107+223+445=775 / 0 失败**（第三段 -1 为能力位门控预期，见 §0.14-F2）/ 视觉基线比对 0.000% / 节流双场景达标，均 EXIT=0（见 §0.15-F2） |

---

## 5. 建议执行顺序与依赖

| 序 | 类别 | 事项 | 理由 / 依赖 |
|---|---|---|---|
| 1 | ~~**风险收敛**~~ | ~~**MT-2 / X-1**：R1 61 条 medium 分批两跳复核（先 ≤2/x 的约 20 条）~~ | ✅ **已完成（2026-09-26 第十批）**：R1 61 → 0（1 条死代码删除 + 60 条四类接受入 allowlist）+ R9 调用点复核锁（44 条）防假绿；同批修复 3 处真实缺口 |
| 2 | ~~**文档批量订正**~~ | ~~**MT-8 / MT-9 / MT-11 / SSO-8 / WF-1 / WF-3**（共 14 处）~~ | ✅ **已完成（2026-09-28 第十九批）**：9 处就地订正 + 4 处经复核已与真值一致（含"误导性最强"的 MT-8e 已明确标注作废） |
| 3 | ~~**工具对账**~~ | ~~**MT-3 / X-5**：把 R3 10 前缀的接受理由写入 `tenant-audit-allow.json`~~ | ✅ **已完成**：10 前缀 + `notes-R3` 已入 `redisKeys`，R3 实测 0 |
| 4 | ~~**部署清单**~~ | ~~**MT-4 / MT-5 / MT-6 / WF-2**~~ | ✅ **已完成**：MT-4 启动自检已实机验证；MT-5 改为 ACME webhook 集成点（批次 C）；MT-6 两方言 EXPLAIN 已实测；WF-2 升级 `[scheduler].cluster_mode` + `replicas` 误配启动 WARN（批次 E）；启动 WARN 加固项已全部落地。**仅"实际签发证书 / 实际多副本部署"需运维在环境内执行**，清单见 `deploy/README.md §7.1` |
| 5 | ~~**待产品裁决**~~ | ~~**MT-7**（`system:backup:` 只读拆分）~~ | ✅ **已完成（批次 A）**：三档能力位 `backup.visibility`（默认 `off` = 现状）；`view_only` 只读 200、下载/恢复/删除 403，`full` 追加下载 |
| 6 | ~~**可选能力**~~ | ~~**MT-1**（L3 加载侧启用）~~ | ✅ **已完成（2026-09-26 批次 3）**：加载期钳制已落地、前端无需改造，能力位 `nav.l3` 默认 `off` ⇒ 关闭态零行为变更 |
| 7 | **范围外** | **X-3**（NL2SQL） | 需重新立项（业主明示"以后做专项分析"） |

**依赖链要点**：
- MT-1（L3）**必须**先有"加载期 `L3 ⊆ L2 ∩ 角色授权` 钳制"，否则不得开 —— ✅ **已满足**（批次 3）；
- MT-7 的只读拆分已落地，下载/恢复/删除仍被 `platform_only_guard` 拦截（`required_mode` 档位化，`full` 才放行下载）；
- MT-2 的复核结论若发现真实缺口，需按"补函数内过滤"或"调用方补 `tenant_allowed`"择一，并补可证伪用例（参照第七批 `test_flow_done_title_is_tenant_scoped` 的反向验证范式）。

---

## 6. 本轮的检验力说明（如实标注局限）

**本轮真实执行且可复现的取证**：
- `node scripts/tenant-audit.mjs --full`（本轮实测，报告落盘）；
- 三仓 `git fsck`；
- 关键结论的 `文件:行` 亲读（P0-1/P0-2/P0-3、`PLATFORM_ONLY_PERM_PREFIXES`、`TENANT_FILTER_MATRIX`、`find_by_role_key_in_tenant`、`sso_service.rs` 租户态闸门、`entity/sys_oauth_client.rs:42-44`）；
- 过期行亲读（蓝本 §4.3/§5.1/§5.2/§5.3、审计 §5.2/§5.3/§5.4/§9、终稿 §14/§15、台账 §7/§8）。

**已知局限（避免过度声称）**：
1. 蓝本 §二/§三（41 表 + 46 界面逐条）与 §七–§二十五（历史落地记录）**未逐行重读**，采用"抽检验证 + 台账 §8.x 已闭环状态"判定；如需逐条重验，应单独排一轮。
2. `signature` 类结论（如 R2/R5/R7 归零）来自审计器；审计器自身的**上游可达性判定逻辑**（R1 降级/洗白机制）此前已被 O-4 指出并局部修正，但**未做规则级重写**。
3. 未对 pg / mysql 做任何实测（本仓集成测试走 SQLite），故 MT-6 只能登记为"待运维"。
4. 本文**未改动任何代码**，纯复核 + 登记。

---

*本文为三专题"未执行项 + 需后续处理项"的汇总登记件。原文档（蓝本 / 终稿 / 两份台账 / 矩阵 / 段位表）保持原状，订正建议见 §1.2-MT-8 / MT-9 / MT-11、§2.2-SSO-8、§3.2-WF-1 / WF-3。*