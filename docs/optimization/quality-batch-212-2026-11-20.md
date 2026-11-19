# 质量批次 b212 台账（2026-11-20）— 跨租户写错对象根治 + 两把门禁潜伏盲区收口

## 0 起点与三路深审裁决总览

- **起点**：b211 收口态（根仓 `6f54912` / axum `9b60c02` / vue `579a3ef`），三仓 tracked 干净、
  悬挂 16 枚全在基线内、gitlink 一致、无 stash。Redis PONG。
- **基线快照**：门禁电池 111 把 PASS 104 / FAIL 0 / UNRUN 7（环境缺位），无真红；
  vitest 295/2851 绿、vue-tsc 0。
- **三路深审**（并行，主审逐条回码 + 脚本取证 + 变异实证后才立项）：

| 方向 | agent 报候选 | 主审裁决 |
|---|---|---|
| 后端 | 0 P0/P1（6 方向防护到位） | 0 立项 |
| 前端 | 1 P1（域名面板切租户不重取数）+ 4 存疑 | **1 项 P1 立项**（确定性写侧跨租户） |
| 门禁 | 2 P2 存疑（可运行复现的状态机/掩码 bug，真树 0 victim） | **2 项立项**（用户要求"预先存在的一并修复"+共享工具 bug 影响两把门禁） |

- **立项总计**：3 项（前端跨租户 P1 + 两把门禁潜伏盲区）。

## 1 前端 P1：平台代管域名面板切租户不重取数 → 跨租户写错对象（b198 姊妹页）

### 1.1 缺陷与触发链
`domain/index.vue` 的目标租户下拉（`v-model="selectedTenantId"`）无 `@change`，传给
`TenantDomainPanel` 的 `:tenant-id` 无 `:key`；子组件只有 `onMounted(loadList)`，**无 `watch(props.tenantId)`**。
平台操作者选 A→组件以 A 取数、rows=A 域名；改选 B→prop 变 B 但组件不重挂载、不重取，rows 仍 A；
而验证/设主/启停/删除 API 只收 `row.domainId`（后端按行归属执行）⇒ **操作者以为管 B、实际改了 A 的域名**
（跨租户写错对象，平台权限下后端不拦），新增却写进 B。确定性复现，非时序竞态。

### 1.2 根因与对照
正是 b198 已修 `tenant/nav` 的姊妹页——nav 有 `@change="loadAll"` + `loadGuard`，domain 漏修。
正中全局铁律第 3 条"修一处不是修一类"。既有守卫不覆盖：不在 WIRED_TARGETS（只有 nav），
函数叫 `loadList` 不在规则 A 的 getList 派生面，`domainLoadFailure.test.ts` 只测失败态。

### 1.3 更优解对比
- **方案 A（采纳）**：组件自治——`TenantDomainPanel` 加 `watch(() => props.tenantId, ...)`（invalidate +
  loadList）+ `createLatestGuard` 包住 loadList（begin/三落地块判票）。身份变化与竞态一并收敛在组件内，
  所有调用方（含未来）自动受益。
- 方案 B（否）：宿主加 `:key`/`@change`——职责留宿主，新调用方仍可能漏。
- 方案 C（否）：只加 `@change` 不加 guard——慢网 A→B 连切旧响应仍覆盖，重蹈 b198 覆辙。

### 1.4 同类横向检索（铁律第 3 条四维度）
| 维度 | 检索键 | 命中点与逐点判定 |
|---|---|---|
| ①同判据副本 | 平台目标租户下拉 + 身份作废 | 2 处：nav（b198 已修，合规反例）、domain（本项修复）。无遗漏。 |
| ②同入口 | TenantDomainPanel 调用方 | 2 处：domain/index（受害，修）、TenantDomainDrawer（destroy-on-close 每次重挂载，不受害）。方案 A 落组件内全覆盖。 |
| ③同渲染分支 | 平台选租户→身份变化→取数 | nav/domain 同构；nav 已修 domain 漏修即本次遗漏。 |
| ④共享工具全部调用方 | loadList / listTenantDomain(tenantId?) | loadList 由 onMounted/reload/保存后回调触发，唯一身份源 props.tenantId；方案 A 改一处覆盖全部触发点。 |

**连带修复清单**：domain 组件加 watch + guard；无"同缺陷未修"条目。

### 1.5 可证伪测试（三把锁）
- 行为测试 `TenantDomainPanelIdentityReload.test.ts`（3 例）：①切 A→B 必以 B 重取且不残留 A；②竞态 A 慢 B 快
  A 后到不覆盖 B；③正控同 tenantId 不重复取。变异摘 watch→①②精确红、③恒绿，还原全绿。
- 静态守卫 `tenantIdentityReload.guard.test.ts`（4 例）：承诺面 nav+domain，宿主 @change/:key 或子组件
  `watch(props.<identity>)` 三者缺一即红；合成双向+差异法活性。变异摘 domain watch→②精确报"跨租户写错对象"。
- `latestRequest.guard.test.ts` WIRED_TARGETS 新增 `TenantDomainPanel::loadList`（承诺面 31→32），逐落地块判票。

## 2 门禁 P2-1：placeholder_flag_scan R3「注释自曝」只认 `//`，块注释整类逃逸

- **缺陷**：`placeholder_flag_scan.py:175-181` 注释面只收 `l.lstrip().startswith("//")` 的行，
  等价的 `/* 当前无… */` / 跨行块注释对 GIVEAWAY 完全不可见——与代码面 strip_comment_line 口径不一。
- **更优解**：方案 A（采纳）新增 `extract_comment_text(lines)` 统一提取 `//` + `/* */`（含跨行），
  字符串/原始串内注释符不算注释；替换内联过滤。方案 B（否）各调用点各自正则提取易漂移。
- **证伪**：selftest 新增 ④b（块注释自曝必抓）/④c（跨行块注释）/④d（字符串自曝词正控）；
  复现命令修复前 `block -> []`、修复后 `block -> [(2,'R3',...)]`。变异改回只认 `//`→④b/④c 精确红，还原绿。

## 3 门禁 P2-2：共享注释剥离器 lib/js_comment.py 跨行模板串丢状态

- **缺陷**：`js_comment.py:46` 的 `quote` 在 for 循环体内每行重置，跨行模板反引号第二行的 `//`/`/*`
  被误当注释剥掉；闭合行残留 quote 又让真实行尾注释剥不掉。该模块是 b205 F6 单一事实源，
  被 `e2e_flag_discipline.py` + `e2e_assertion_scan.py` 两把门禁共用，一处坏影响两把。
- **更优解**：方案 A（采纳）把 `quote` 提到循环外与 `in_block` 一样跨行保留。方案 B（否）整份文本
  单流词法重写面大退化风险高。方案 C（否）各调用点各自处理重现 b205 F6 消灭的多份实现。
- **证伪**：selftest 加 2 夹具（跨行模板内 // 保留、闭合行尾注释剥掉）；复现命令修复前第2行被清空、
  修复后完整保留。变异 quote 每行重置→跨行夹具精确红，还原绿。
- **同类横向检索**：逐行字符串态刀口全 scripts 4 份——本模块（修）、config_parity_scan（整份单流，跨行正确，
  非同类）、config_structure_audit（JSONC 串不跨行，安全）、placeholder_flag_scan::strip_comment_line
  （Rust raw string r#"..."# 可跨行却按单行，但真树 0 受害，本轮不动、记录存疑）。改本模块单点覆盖全部调用方。

## 4 验证（变化面 + 共享工具级联）

| 判据 | 读数 |
|---|---|
| 门禁电池（起点落地核查） | PASS 104 / FAIL 0 / UNRUN 7（环境缺位）无真红 |
| **全量 vitest（改共享组件+承诺面，按 b203 跑级联）** | **297 文件/2858 测试全绿**（基线 295/2851） |
| 三把新锁（行为 3 + 身份守卫 4 + latestRequest 10 + 门禁 2 selftest） | 全绿 |
| 变异实证（前端 watch / R3 块注释 / js_comment quote） | 三处各精确变红、还原绿 |
| 级联门禁复验（flagdisc/assertscan/placeholder synth+真树） | 5/5 PASS |
| doc/eol/config 门禁 | 13/13 PASS |
| vue-tsc / eslint / prettier / py_compile | 全 EXIT=0 |
| 悬挂审计 | 归档后 red=[]，16 枚全在基线内 |

**浏览器断面**：前端仅组件级取数逻辑+守卫，无页面结构变化，属 b204 断面不重跑。

## 5 判定不落地 / 挂账（逐条回码取证）

- 后端 0 P0/P1，6 方向防护到位。
- 前端 4 存疑：uploadConfig::load、ip-location 双 loader（同源固定数据/有同步闸，无写侧事故）、
  favicon/watermark fillText（非 t() 冻结源）、TenantDomainPanel 独立竞态（已并入立案项方案 A）——均不另立。
- 门禁 2 条已立项（见 §2/§3）；其余 fail-open/采集面下限/synth 载体/门禁数漂移确认无新缺陷。

## 6 悬挂提交分析

vue commit 留新 WIP `8be768e`——树哈希尺定性：WIP^{tree}=13eb767 与 HEAD 663818e^{tree}=13eb767 整树逐字节
相同、git diff 空输出，无独有内容；归档包装 `c656386`（父 3a5c908+8be768e，树=HEAD 13eb767）并入
`refs/archive/lint-staged-backups`；dispositions 159→160、archived 138→139，悬挂回 16 枚、red=[]。

## 7 提交与门禁数（终态）

- **提交**：vue `663818e`（域名面板切租户重载 + 2 新守卫/测试，4 文件，lint-staged 后守卫 7/7 复验）/
  根仓 `47c271f`（2 门禁脚本 + 台账 + 悬挂基线 + gitlink）；axum 本轮无改动，gitlink 保持 `9b60c02`。
- **门禁数**：run-gates 111 把不变（本轮修的是既有门禁脚本内部判据，未新增门禁）。
- **三仓干净**：tracked 工作区无改动（历史 `_b*.stdout` 过程日志未跟踪、按惯例不提交）；
  gitlink 指向 axum `9b60c02` / vue `663818e`；无 stash。
- **悬挂**：WIP `8be768e` 已归档包装 `c656386`、基线四项同步，悬挂回 16 枚、red=[]。
