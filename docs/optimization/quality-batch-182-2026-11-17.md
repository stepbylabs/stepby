# 质量批次 b182 台账（2026-11-17）

轮次：**增量轮**（十轮节奏：b180 全量后 b181、b182 增量，本轮只测变化面，不跑全量）。

立项：三仓干净、无未完成任务、起点全绿（见 §0）。并行 4 路差异化只读深审（后端并发事务/租户、
前端权限UX、e2e测试有效性、部署配置运维），逐条**回代码取证**核实 agent 结论——不只信自述。
本轮高价值缺陷已在 b177–b181 清除大半，故对每一条审计发现都做"是否真实、是否值得动、改动
面与收益"判断；**举证失实、有 flake 风险、改动面大收益低的一律不落地并写明理由**（§3）。

## 0 起点核查（全部实测，非采信台账）

| 判据 | 读数 |
|---|---|
| 三仓工作树 | 根仓/axum/vue 全净（仅 `_b180_fullrun_start.txt` 哨兵按惯例不入库） |
| 起点悬挂审计 `dangling_audit.py --json` | `red=[]`，0/0/3 与基线一致 |
| 根仓树哈希 | `git write-tree` == `HEAD^{tree}` == `859e9319…`（工作树与 HEAD 一致） |
| axum `cargo check --lib` | 0 warning |
| vue `eslint . --max-warnings=0` / `prettier --check .` | EXIT=0 / 全合规 |
| 嵌入式产物新鲜度 `npm run check:embedded` | OK，入口 `index-CfWqTW5d.js`（与 b180 最终产物一致） |

## 1 落地项：文件名日期戳用 UTC → 改本地日期（P2）

**【文件:行】** `stepby-vue/src/views/monitor/aiHistory/index.vue:176`（导出 xlsx 文件名）、
`stepby-vue/src/views/monitor/audit-dashboard/useComplianceReport.ts:197`（导出 PDF 报告文件名）。

**【触发】** `new Date().toISOString().slice(0, 10)` 取的是 **UTC** 日期。中后台用户绝大多数在东八区，
本地 00:00–08:00 之间导出时，UTC 仍在前一日 ⇒ 文件名写成"昨天"。

**【影响】** 导出文件的归档、检索、对账与业务日期对不上；偏差只在凌晨窗口出现，白天手工验证
永远发现不了。全库取证确认仅此 2 处用 UTC 日期戳（`grep toISOString().slice(0,10)` 全库 2 命中）。

**【修复】** 复用项目已有的单一日期工具 `parseTime(d, '{y}-{m}-{d}')`（内部走
`getFullYear/getMonth/getDate`，本地时区；`src/utils/stepby.ts`），两处各加 import 并替换。
不新造第三个日期函数（workbench 页虽有手写本地拼串范式，但 parseTime 已能表达，复用优先）。

**【守卫】** 新增 `src/utils/localDateStamp.guard.test.ts`（3 例）：
① 全 `src/**` 生产码（.ts/.vue，排除 *.test.ts）不得出现 `toISOString()` 后接
`slice/substring/substr(0,10)` 的形状（`muteNonCode` 掩码注释/字符串，避免守卫自身字面量误报）；
② 合成双向（三种坏形状逐条点名、parseTime/手写本地日期/注释提及均不误报）；
③ 差异法活性（把 aiHistory 真实文件改坏必须被抓）。

## 2 判定不落地的审计发现（逐条取证，写明理由）

### 2.1 前端审计 P0「authRole 行内按钮用 userStore.userId 判断 ⇒ 接口层越权」— 取证后不成立

- 审计称 `member.ts` 用 `userStore.userId` 对比 `row.userId` 显隐行内按钮、后端 `authRole` 无
  owner-only 守卫，判 P0。
- 回代码取证：`PUT /system/user/authRole` 在 `permission.rs:359` 挂 **`system:user:edit`** 权限守卫，
  handler 带 `Operator` 并做角色层级校验（`P0-R81-005`，`assign_user_roles` 传 `operator_user_id`
  + `operator.tenant_id()`）。安全边界完整。
- **判定**：前端 `v-if` 是 UX（隐藏不该点的按钮），不是安全边界；后端已有 perm + 层级 + 租户三重
  守卫。审计自己标注"需后端确认"——确认后不成立，**不改代码**。

### 2.2 部署审计 P1「config 解析器不追函数调用链 ⇒ 假配置绕过」— 举证失实且改动面大

- 审计举证 `default_log_file_path()` 是"经另一函数转发"而不可判定 ⇒ C3 值对账跳过。
- 回代码取证：`settings.rs:2520` 该函数体是 `{ "logs".to_string() }`，解析器 `unwrap_default_body`
  剥 `.to_string()` 后得 `"logs"`，**能判定**。实测 110 个 serde default 引用中 79 个可判定。
- 31 个不可判定主要是 `RateLimitMode::default().as_str().to_string()` 这类 **enum 默认串**（两跳
  常量），解析器注释明确记"ℹ 不可判定，不判红也不冒充通过"——三态里是诚实的一档，不是假绿。
- **判定**：举证不成立；追 enum `#[default]`+`as_str()` 改动面大、收益仅少几条 ℹ 提示，**不改代码**。

### 2.3 e2e 审计 5 项（F1/F3 浅层断言、绝对行数、catch 吞失败等）— 断言强度改进非确定性缺陷

- 审计报 F1/F3 等早期功能用宽松 selector、绝对行数判定、`catch(()=>{})` 吞失败、轮询结果丢弃。
- 回代码取证：审计标注的行号与当前源码错位（如报 F1 首页卡片，实为 F4 `main.mjs:1337`）；
  b180 全量 main 1496/0 全绿，说明这些流程当前能跑通。改成强断言（尤其备份创建这种异步重资源
  操作的绝对行数判定）有引入 flake 的风险，与福哥"保证每个业务流程跑通"冲突。
- **判定**：属"断言强度"改进空间，不是"测试漏掉真实缺陷"的确定性假绿；且 deep-e2e 已有更严格的
  卡片值校验范式（正文须有数值）。**本轮不动**，保留作为后续单独评估项（避免为严格而制造假红）。

## 3 增量验证（只测变化面，全量按十轮节奏不跑）

| 判据 | 读数 |
|---|---|
| `vitest run localDateStamp.guard.test.ts + stepby.time.test.ts` | 2 文件 / 40 例全过 |
| `vue-tsc --noEmit` | EXIT=0（类型债基线 0） |
| `eslint`（3 改动文件）/ `prettier --check`（3 改动文件） | EXIT=0 / 全合规 |
| `doc_baseline_check --gate`（新增测试文件后） | EXIT=0（增量轮基线保持 b180 全量断面，不被增量测试文件扰动） |
| `n_claim_check --selftest` / `dangling_audit --selftest` | EXIT=0 / EXIT=0 |
| axum | 零改动 ⇒ 不重跑（起点 cargo check 已 0 warning） |

## 4 剩余挂账

- N-177-D（MySQL/PG 实库，无环境，静态方言审计已覆盖）。
- tenant-audit 候选"只减不报"（P1，需"候选消失但源码符号仍在"复核，改动面较大，另批评估）。
- e2e 早期功能断言强度（§2.3，另批单独评估强断言与 flake 的权衡）。
- n_ref 同义 / heading 台账面 / md_table 分隔行（P2 已知 tradeoff）。

## 5 悬挂提交审计与终态

**提交布局**：b182 的 vue 两处日期戳修复 + 守卫与 b183 前端改动同批提交（增量轮合并收尾，
避免多造一枚 lint-staged WIP 悬挂）——vue `e345c69`（`fix(b182-b183):`），axum `61d7d3b`（b183 安全），
根仓见本批 b183 台账 §8。三仓提交细节与悬挂终态统一记在 `quality-batch-183-2026-11-17.md §8`。

- vue `e345c69` 含 b182 的 3 文件（aiHistory/useComplianceReport 日期戳 + localDateStamp.guard）+ b183 的 6 文件。
- b182 起点的 vue 3 枚悬挂（4c3689d/b4cf85f/84e032f）均已在 `dangling-audit-baseline.json` 定性登记，
  `dangling_audit --json` `red=[]`；本批无新增不可达提交。
