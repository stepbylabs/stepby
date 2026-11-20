# 质量批次 b225 台账（2026-11-20）— 用户"不选部门"归属错租户 + 导入跨租同名部门错配 + 导入行数无上限

> **起点**：b224 收口态（根仓 `46a78c3` / axum `372f6d5` / vue `56e7c2b`），三仓 tracked 干净、
> 悬挂 17 枚全在基线、gitlink 一致、无 stash。b217 的两条 P2 挂账已在既有批次落地（b224 §起点复核）。
>
> **本轮选题**：换域扫描（用户/导入），沿"同一判据副本"找**入口一致性**：
> `resolve_user_tenant(None) == 0` 这一句同时喂给新增用户与批量导入 ⇒ 租户管理员只要**不选主部门**
> 就整条链路不可用（403 / 每行"无权限"）。顺着这条线又查出导入侧的跨租同名部门错配与行数无上限（§1–§3）。

## 0 裁决总览

| 来源 | 项 | 裁决 |
|---|---|---|
| 入口一致性扫描 | `resolve_user_tenant(None)` 返回 **平台租户 0**：租户管理员新增用户不选主部门 ⇒ `tenant_allowed(租户, 0)` 判越权 ⇒ **403**；导入不填部门 ⇒ **每行"无权限"，整批 0 成功** | **真缺陷（链路断裂）**：无主部门 ⇒ 操作者租户（新增/导入）、用户当前租户（编辑） |
| 多租户扫描 | 导入的部门候选 `find_active_all(None)` 全量加载 + `or_insert` **先到先赢**：同名部门分属两租户时，租户管理员可能命中他租部门（再报"无权限"），**平台管理员会把用户静默写进排序靠前的租户** | **真缺陷（静默错配）**：候选按操作者可见范围收窄，仍有多个 ⇒ 显式歧义并点名租户 |
| 更新语义 | `update_support` 重传租户用户且不填部门 ⇒ 归属算成 0 ≠ 现有租户 ⇒ 报"用户名不能重复"（b201 的"修正后重传"闭环对租户用户走不通） | **真缺陷**：登录名全局唯一 ⇒ 更新分支"不填部门"读成"不改部门"，维持现有部门与租户 |
| 资源上限 | 导入只封文件字节（5 MiB），**不封行数**：短行 xlsx 可塞几十万行，先全量解析再逐行入事务（内存 + 租户配额行锁放大） | **真缺陷（资源）**：读取阶段 10 000 行硬顶，超限 400 给上限 |
| 前后端契约 | 上传选择器 `accept=".xlsx, .xls"`，后端只收 `.xlsx` ⇒ 用户能选一个**必然 400** 的文件 | **真缺陷（假入口）**：`accept=".xlsx"` |

## 1 无主部门 ⇒ 归属错租户（同一句判据喂给两个入口）

### 1.1 回码

`resolve_user_tenant(dept_id)` 的 `None` 分支写死 `Ok(0)`，调用方两处：

| 入口 | 现状 | 用户可见面 |
|---|---|---|
| `add_user`（新增用户） | `user_tenant_id = 0` → `tenant_allowed(9053, 0)` = false → `forbidden` | 租户管理员**不选主部门**就建不了用户（主部门不是必填项） |
| `import_users`（批量导入） | 无部门行 `(None, 0)` → 越权检查逐行失败 | 模板里"部门名称"非必填，但租户管理员不填 ⇒ **每行"无权限"，整批 0 成功** |

平台操作者（tid=0）两处都不受影响（`tenant_allowed(0, 0)` 恒真）——这就是它能活到现在的盲区：
既有集成用例 `test_user_import_data_success` 用 admin（平台）导入无部门行，一路绿灯。

### 1.2 裁决与落地

- 判据收成一句：**没有主部门时，归属由"谁建的"决定**——新增/导入传 `operator_tid`，编辑传
  `existing.tenant_id`（清空主部门不得把用户搬去平台）。
  `resolve_user_tenant(dept_id, fallback_tid)` 的签名把这条规则**写进类型**（调用方必须给值，
  不再有"忘了传就回落到 0"的默认）。
- 导入侧的同一条规则独立成纯函数 `resolve_import_target`：`部门留空 ⇒ (None, operator_tid)`，
  与新增共用同一句语义；两处都带单测/集成用例钉住。

## 2 导入的跨租同名部门错配（"先到先赢"）

- **回码**：候选部门用 `find_active_all(None)`（全租户）加载，`HashMap` 以部门名为键、`or_insert`
  先到先赢。两种租户的受害面不同：
  - 租户管理员：命中他租同名部门 → 归属算成他租 → 越权检查拒绝 ⇒ 报"无权限"（用户看到的是
    "我明明有这个部门"）；
  - 平台管理员：命中谁就是谁 ⇒ **用户被静默写进排序靠前的那个租户**（数据错投且无任何提示）。
- **落地**：候选按 `tenant_scope(operator_tid)` 收窄加载，匹配时再用
  `scope_allows(scope, row_tid)` 判一次（读侧/内存侧同一谓词）；收窄后**多于一个命中** ⇒
  `DeptAmbiguous`，错误点名候选租户（按 tid 升序，文案稳定）。
- **为什么不做"带租户限定符的部门名"**（如 `9053/研发部`）：列语义会变成"作者要懂 tenant_id"，
  且模板列宽/双语表头都要跟着变；显式歧义错误已经可行动（改名或在目标租户内导入）。

## 3 更新分支："不填部门"= 不改部门

登录名全局唯一（`uk_sys_user_name`），一行导入的**身份**在查 `existing_users` 时就已确定。
因此 `update_support=true` 且部门留空时：

- 目标部门/租户 = 该用户**现有**值（并按 `tenant_allowed` 校验操作者能否碰）；
- 否则平台管理员重传租户用户的修正行会被"租户不一致 ⇒ 用户名不能重复"挡住，
  b201 立的"部分成功后修正重传"闭环在租户用户上等于不可用。

新增分支仍是"归操作者租户"——两条语义在代码里紧挨着写清（`dept_name.is_none()` 的两个分支）。

## 4 导入行数上限（资源）

- `read_xlsx_rows` 把整表读成 `Vec<Vec<String>>`；文件字节上限 5 MiB **封不住行数**
  （短字符串行可塞几十万行），随后还要在**单事务**里逐行 insert，并在此期间持有租户配额行的
  `lock_exclusive`。
- 新增 `MAX_IMPORT_ROWS = 10_000` 与 `read_xlsx_rows_limited(bytes, max_rows)`：**逐行 take**，
  到上限立即 400（不先 collect 再判长度——最坏输入上那笔内存已经付过了）。
  `read_xlsx_rows` 委托给它，保持既有调用点语义不变。

## 5 上传接受类型与后端一致

`ExcelImportDialog` 的 `accept=".xlsx, .xls"` 与后端 `import_data`（`ends_with(".xlsx")` 二次校验）
不一致：用户能选 `.xls`，上传完才看到 400。改为 `accept=".xlsx"`，并加源码守卫（含负例断言）。

## 6 同类横向检索（四维度，逐点判定）

### ① 同一判据的其它副本

| 检索键 | 命中点 | 判定 / 处置 |
|---|---|---|
| `resolve_user_tenant(...)` 的 `None` 分支 | `add_user`、`edit_user`（仅两处） | 同一句"无部门 ⇒ 0"喂给两个入口 ⇒ 改成 `fallback_tid` 参数（新增=操作者、编辑=现有），两处同步 |
| "部门名 → (dept_id, tenant_id)" | 仅导入一处（`dept_map`） | 与新增走同一条 `tenant_allowed` 语义；歧义改显式错误 |
| `find_active_all(None)`（全租户加载后内存匹配） | 全仓 grep：**仅导入一处** | 已收窄为 `tenant_scope`；其余 `find_active_all(...)` 调用方都显式传了 scope（`sys_dept_service` 的 None 分支有注释说明并已修） |
| "无 X ⇒ 平台租户 0" 的写法 | `resolve_user_tenant` 旧实现、导入 `None => (None, 0)` | 两处同源，本轮一起消灭。全仓 `return Ok(0)` 另 9 处**逐处抽查**（op_recording 步骤序号、config/msg/notice/operlog 的"空集 ⇒ 删除 0 条"计数）均非租户归属，不属同类 |
| 行数/大小上限 | `op_recording::import_recording`（`MAX_STEPS_PER_RECORDING`）、导出（`EXPORT_MAX_ROWS`） | 同族守卫已存在；导入是缺的那一处，本轮补齐 |

### ② 同一入口 / 同一业务键的分层口径

| 检索键 | 命中点 | 判定 |
|---|---|---|
| `sys_user.tenant_id` 的写入口 | `add_user`（租户随部门）、`edit_user`（随主部门变更）、`import_users`（行级）、SCIM（externalId 映射）、租户迁移 | 本轮统一了前三处的"无部门"回退；SCIM/迁移不涉及"无部门"语义（无改动） |
| 部门名的可见性口径 | 部门树/下拉（`tenant_scope` 过滤）、导入（本轮）、新增用户（`tenant_allowed` 校验） | 三处现在同尺：先按可见范围取候选，再判越权 |
| 导入的"同一批内"两阶段 | 阶段 2 收集 + 阶段 3 逐行解析 | 候选集与逐行判定共用 `resolve_import_target`（不存在"收集用一套、判定用另一套"） |

### ③ 同一渲染分支

| 检索键 | 命中点 | 判定 |
|---|---|---|
| 导入结果展示 | `ExcelImportDialog`（用户导入唯一使用方） | 行级错误表已存在（b201），本轮新增的歧义错误走同一条 `errorList` 渲染，无需改模板 |
| 上传接受类型 | 仅该组件一处 `accept` | 改一处即全链一致 |

### ④ 共享工具的全部调用方

| 共享件 | 调用方 | 判定 |
|---|---|---|
| `common::excel::read_xlsx_rows` | 产品代码仅 `import_users` + 若干单测 | 改为委托 `read_xlsx_rows_limited(MAX_IMPORT_ROWS)`；单测全部跑过 |
| `common::tenant::{tenant_scope, scope_allows}` | 大量 | 本批新增两处调用都走这对原语，不另写 `==` |

## 7 变异实证（判据活性，三次）

| 变异 | 期望 | 实测 |
|---|---|---|
| `resolve_import_target` 空部门回退改回 `0`，且 `resolve_user_tenant` 的 `None` 分支改回 `0` | 集成用例红 | 红在"不填部门的行必须成功"，错误正是 `无权限访问该资源`（用户可见症状） |
| 歧义分支改为"取第一个" | 集成用例红 | 红在"跨租同名部门不得静默选中一个" |
| 更新分支的"维持现有归属"置 false | 集成用例红 | 红在"更新分支不填部门必须放行"，错误正是 `用户名不能重复` |

还原后同命令全绿（`test_b225_import_resolves_tenant_and_dept_scope` 1 passed；
`resolve_import_target_*` 与 `read_xlsx_rows_limited_caps_rows` 1+1 passed）。

## 8 测试

- 后端单测：`service::sys_user_service::tests::resolve_import_target_scopes_depts_to_operator`
  （5 组断言：空部门、同租同名、平台歧义、租户看不到平台部门、平台唯一命中）；
  `common::excel::tests::read_xlsx_rows_limited_caps_rows`（恰好等于上限放行 / 超过 400 且给上限）。
- 集成：`integration_tests::sys_user_extra::test_b225_import_resolves_tenant_and_dept_scope`
  五段（无部门导入落在本租 / 无部门新增用户可用 / 平台重传租户用户维持归属 / 租户命中自己同名部门 /
  平台遇歧义逐行报错且不落库）。
- 回归：`integration_tests::sys_user*` **17 passed**（CRUD、禁用撤权、导入导出、模板、头像等）。
- 前端：`vitest run src/components` **191 passed**（含新增的 accept 守卫）。

## 9 兼容性与存量影响

- **行为变化（正向）**：租户管理员现在可以新增/导入**不选主部门**的用户（此前 403 / 整批失败）。
  已有用户不受影响（不改存量行）。
- **行为变化（收紧）**：平台管理员导入时，若部门名在**多个租户**下同名 ⇒ 该行报歧义并点名租户，
  需改用唯一部门名或在目标租户内导入。此前是"静默写进某个租户"，属于要消灭的错投。
- **导入上限**：单文件 10 000 行（含表头）以内不受影响；超过则 400 并提示拆分。
- 无数据库迁移、无配置项新增。

## 10 门禁与提交

### 10.1 全量门禁电池（共享 excel 读取 + 用户服务改动，按铁律整跑）

`python scripts/run-gates.py --quiet`：**PASS 103 / FAIL 0 / UNRUN 8**（111 把，849s；
runner 退出码因"有 UNRUN"为 1，属三态设计本意，不是回归）。

- `libtest`（`cargo test -j 4 --workspace --lib`）：EXIT=0，149.12s，根 crate **2423 passed / 0 failed / 1 ignored**
  （governance 24 / migration 15 为独立二进制，另计）——比 b224 的 2420 多 3 条（2 单测 + 1 集成）。
- `vitest`：EXIT=0，81.7s，**301 文件 / 2886 例**（b224 为 301 / 2885；本批 +1：accept 守卫）。
- `fmt` / `clippy -D warnings` / `docgate` / `vuetsc` / `eslint` / `prettier` / `migtest` / `tenant` /
  `dbstate` / `tzaudit` 全 PASS。8 条 UNRUN 全为环境缺位（docker 2 + 需在线服务/浏览器 6）。

### 10.2 基线文档刷新（同一事实三处）

`libtest` 2423/1、`vitest` 301 文件 2886 例按工具读数写入 `AGENTS.md` / `TESTING.md` /
`current-baselines.json`，`doc_baseline_check.py` 对账 **PASS**。

### 10.3 悬挂提交与提交

- 本批前端提交触发 husky/lint-staged 备份 `975dc1f`（`WIP on main: 56e7c2b`）。
  **内容回查（树哈希尺）**：`git diff --stat 975dc1f HEAD` **空输出** ⇒ 备份整树 = 已提交的 `d544200` 整树，
  钩子未改任何字节；按 b86 §12 / b91 通道 `commit-tree` 生成 `4cda363` 挂
  `refs/archive/lint-staged-backups`，逐枚证据写进 baseline `dispositions` 后 `--update-baseline` 登记。
  复跑：**无新增不可达提交**（合计 17 枚全在基线、归档引用覆盖 149 枚逐枚核对）。
- `eol_discipline.py`：三仓工作树/索引行尾与 `.gitattributes` 声明一致。
- 终态提交：**stepby-axum `2edc191`** · **stepby-vue `d544200`** · **根仓 `68c0b18`**（本台账 + CHANGELOG +
  基线 + 子模块 gitlink）。三仓 tracked 干净、gitlink 逐字符一致（`2edc191` / `d544200`）、无 stash。
