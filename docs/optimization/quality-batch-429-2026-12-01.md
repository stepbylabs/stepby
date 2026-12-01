# 质量批次 429（2026-12-01）— 写入路径的列宽契约 / 判据补上执行面

> 变化面轮。全量 libtest 排在 b427（2973 passed / 0 failed / 1 ignored）。
> 立项链：**"同一条规则被手工扫过、但没有判据"** —— b368 系统地修过"写库 String 必带
> `length(chars, max=列宽)`"222 处，却**没有留下任何守护**，于是同类点必然重犯（本轮实测两处）。

## 一、结论摘要

| 项 | 类型 | 结论 |
|---|---|---|
| ① `sys_user` 三处 `email` 缺长度约束（列 50） | 真缺陷 | 已修（`length(chars, max = 50)`） |
| ② `sys_config.config_value` 三处口径不一致（前端 500 / 列 255 / 后端无约束） | 真缺陷 | 已修（三处统一 255） |
| ③ `role/index.vue:280` 模板 `maxlength="100"` 而 `FIELD_LIMITS.roleName.max = 30` | 真缺陷（UX） | 已修（改绑定单一事实源） |
| ④ 没有任何判据在守"列宽契约" | 判据缺口 | 新增 `db_state_audit` 列宽腿 + 4 条自检 |
| ⑤ `fieldLimits.guard` 文档声称覆盖模板 `maxlength` 但**没有那条腿** | 判据缺口 | 新增 L7（含体量下限） |
| ⑥ `sys_oper_log.json_result` 17 行超声明列宽 | **历史存量，非回归** | 登记 `KNOWN_WIDTH_OVERFLOWS`，只报 WARN |
| ⑦ `sys_dict_data.css_class` / `list_class` 缺长度约束（列 100） | 真缺陷（横向检索命中） | 已修 |
| ⑧ `gen_table` / `gen_table_column` 注释列：手输链缺约束 + 导入链绕过 DTO 直接写 | 真缺陷（横向检索命中） | 已修（前者拒收、后者按列宽钳制） |

## 二、真机取证（修前 → 修后）

```
修前：POST /system/user   {"email": "aaaa…@example.com"}   (63 字)
      → 200「新增用户成功」，库里完整存了 63 字（列宽 50）
修后：→ 400 "email: 长度不能超过 50"

修前：POST /system/config {"configValue": "xxx…"}          (300 字)
      → 200「新增成功」，库里完整存了 300 字（列宽 255）
修后：→ 400 "config_value: 长度不能超过 255"

边界（不得误伤合法输入）：
      50 字邮箱  → 200
      255 字配置 → 200
```

为什么这是真缺陷而不是洁癖：

- SQLite 把 `varchar(N)` 只当**类型亲和性**，超长写入一声不吭 ⇒ 本仓默认部署形态上**完全不可见**；
- 严格方言（MySQL 1406 / PG 22001）在 INSERT 时失败 → **500**，用户拿到的是"服务器错误"而不是
  "邮箱太长，最多 50 字"，无从自我修正；
- 而且**正好炸在内容最长的那些请求上**——审计与排障最需要的数据恰恰最先丢。

## 三、② 三处口径不一致的取舍

| 位置 | 修前 | 修后 | 依据 |
|---|---|---|---|
| `sys_config.config_value` 列 | `varchar(255)` | 255 | 迁移 `m20250711_000001_init` 的 `string_len(255)` |
| 后端 `ConfigAddDto` / `ConfigEditDto` | `#[garde(skip)]`（不校验） | `length(chars, min = 0, max = 255)` | 对齐列宽 |
| 前端 `maxlength`（行内 + 对话框） | 字面量 `500` | `FIELD_LIMITS.configValue.max`（255） | 与后端同源 |

**为什么收紧前端到 255 而不是把列放宽到 500**：SQLite 无 `ALTER COLUMN`，放宽要走整表重建，
不在变化面轮的风险预算内；而 255 是当前**唯一被写进 schema 的数字**。前端原来那个 500 是照抄
RuoYi 的 `varchar(500)`，在本仓**从来没有真正成立过**（只是 SQLite 不报错）。要支持更长，
三处必须同时改：本上限 + `sys_config` 列宽（迁移 / rebuild）+ 前端 maxlength——这条写进了代码注释。

`min = 0` 是显式的空下界：garde 可以省 `min`，但 `fieldLimits.guard` 的 L1 按"min/max 成对"
解析后端源码，省掉会让它读成"后端无约束"而误报。

## 四、③ 模板 `maxlength` 与单一事实源漂移

`views/system/role/index.vue:280` 的 `:maxlength="100"`，而 `FIELD_LIMITS.roleName.max = 30`、
后端 `role_name` 也是 `2..30` ⇒ 用户能把角色名打到 100 字，提交时被 el-form 规则拦下。
**输入框承诺了规则不允许的长度**，这是纯粹的 UX 摩擦而非硬 bug，但它证明了"模板不是同源"。

修法：`:maxlength="FIELD_LIMITS.roleName.max"`。

新增守卫 L7：页面里每个 `<el-form-item prop="x">` 元素体内的 `maxlength="N"`（静态数字），
若 `x` 在 `FIELD_LIMITS` 中有条目，则 `N` 必须等于该条目的 `max`；写成绑定自然合规。
不在 `FIELD_LIMITS` 里的字段（`remark` 500、`phone` 11 等纯前端上限）不参与——硬塞进来会造出
"每轮必红"的噪声。带体量下限（扫到 < 3 处 ⇒ 采集面塌陷 ⇒ 判据坏，不是真绿）。

**变异验证**：把 `roleName` 改回 `:maxlength="100"` ⇒ L7 FAILED 并精确点名
`role/index.vue:280 prop="roleName" maxlength=100，FIELD_LIMITS.max=30`；还原后 7/7 绿。

改造过程中的一次自伤：我先用 `s.replace(':maxlength="500"', ...)` 全量替换，**把 remark 的 500 也改成了 255**
（`config/index.vue` 有 3 处 `:maxlength="500"`，只有 2 处是 configValue）。逐处核对后回退 remarks。
教训：**按字面量批量替换前先数命中数与字段归属**，不是每个同字面量都属于同一契约。

## 五、④ 新增判据：`db_state_audit` 列宽腿

这是本项目**唯一能在 SQLite 上发现"schema 契约被破"的手段**。

判据：对每张表每个 `varchar(N)`/`char(N)` 列统计 `length(col) > N` 的行数
（SQLite 对 TEXT 的 `length()` 返回**字符数**，与 DDL 的 VARCHAR 语义一致）。

| 情况 | 级别 | 理由 |
|---|---|---|
| 未登记的列宽违约 | **CRIT** | 写入路径没校验长度，`EXIT=1` |
| `KNOWN_WIDTH_OVERFLOWS` 里的登记项 | WARN | 历史审计行**不得改写**（删/截断历史审计行等于毁证据） |
| 无宽度声明的列（TEXT） | 不进判据 | 没有契约就没有违约 |

登记的已知存量只有一处根因：

```
sys_oper_log.json_result / oper_param   VARCHAR(2000)  17 行超宽（最长 2014）
```

b349 之前的 `safe_truncate` 先截满 2000 字节**再**追加 14 字节的 `...(truncated)` 标记
⇒ 结果最长 2014。b349 已把标记预算挪进额度内（结果恒 ≤ max_bytes），**代码不再产生**这类行；
历史行留在库里是审计留痕的正确行为。

自检 4 条双向：未登记超宽必须 CRIT / 已登记只 WARN 不 CRIT / 未超宽不得报 / TEXT 列不进判据。
自检总数 14 → **18**。

## 六、同类横向检索（四维）

| 维度 | 检索键 | 命中 | 判定 |
|---|---|---|---|
| 同一判据 | `#[garde(email)]` 且无 `length(chars` | 5 处 | `sys_dept` 2 处**已有** `max = 50`（正确）；`sys_user` 3 处缺（已修） |
| 同一判据 | `Validate` DTO 的 `String`/`Option<String>` 字段无 `length(chars` 且存在同名 `varchar(N)` 列 | 66 处 | 逐条核：绝大多数是 `char(1)` 状态位（`status`/`visible`/`enabled`）与 `#[cfg(test)]` 合成夹具；真命中 `config_value`（已修）。`css_class`/`list_class`（100）与 `gen_table.table_comment`（500）**未修**——见下 |
| 同一入口 | 前端表单 `maxlength` × `FIELD_LIMITS` | 8 个受约束字段 | 1 处漂移（`roleName`，已修），其余 7 处一致 |
| 同一渲染分支 | 前端 `:maxlength` 字面量全量 | 3 处 500 在 `config/index.vue` | 2 处 configValue（改绑定）、1 处 remark（保持 500，列也是 500） |
| 共享工具的全部调用方 | `ensure_contact_email(x, max_len)` 的调用方 | 2 处（租户 Add/Edit） | 租户侧早已按列宽 64 校验（b375），无缺口 |
| 数据面 | 全库所有 `varchar(N)` 列的实际数据 | 3 处违约 | `json_result` 17 行（历史，已登记）、`email` 1 行（我的探针，已清）、`config_value` 1 行（同） |

### 横向检索额外命中的三类（本轮一并闭环）

- **`sys_dict_data.css_class` / `list_class`**（`varchar(100)` + `garde(skip)`）：补 `length(chars, max = 100)`
  （Add/Edit 各一处）。前端 `cssClass` 本来就有 `maxlength="100"`、`listClass` 是固定选项下拉
  ⇒ 只是后端没跟上，补上即三处一致。
- **`gen_table.table_comment` / `gen_table_column.column_comment`**（都是 `varchar(500)`）：
  分两条链——① **用户手输链**（`CreateTableDto` 结构化建表）：补 `length(chars, max = 500)`，
  超长 400 点名字段（不截断：这是用户写的注释，静默改掉比拒收更糟）；
  ② **导入链**（`import_table` 从数据库自己的 COMMENT 读）：**绕过 DTO**，
  而 MySQL 表注释上限 2048 字符 ⇒ 直接写 500 列在严格方言上 1406/22001 变 500，
  后果是"这张表永远导不进来"。改用本仓既有的唯一钳制实现
  `common::text_limit::clamp_opt_chars(…, GEN_COMMENT_MAX_CHARS)`。
- **常量 × DDL 的锁扩员**：`text_limit::constants_never_exceed_column_widths` 原来只量四条日志列
  （1000），新增 `GEN_COMMENT_MAX_CHARS`（500）后一起量——常量与迁移任一侧改动即红。
  变异：常量改 400 ⇒ `期望 table_comment VARCHAR(400) … 实际 0 / 0` 精确报出；还原后绿。

## 七、验证

| 项 | 结果 |
|---|---|
| `cargo check --all-targets` | 0 error / 0 warning |
| `cargo fmt --all -- --check` | 0 diff |
| `cargo clippy --all-targets -D warnings` | 0 |
| `cargo test --lib sys_user` | 73 passed |
| `cargo test --lib sys_dept` | 5 passed |
| `cargo test --lib sys_config` | 20 passed |
| `cargo test --lib api_contract` | 22 passed |
| `cargo test --lib sys_dict` | 3 passed |
| `cargo test --lib gen_table` | 15 passed |
| `cargo test --lib text_limit` | 5 passed（含新增的注释列常量 × DDL 锁） |
| 变异：`GEN_COMMENT_MAX_CHARS` 改 400 | 锁精确报出 `期望 VARCHAR(400) … 实际 0 / 0`；还原后绿 |
| 真机：63 字邮箱 / 300 字配置 | 均 **400** 且文案点名字段与上限 |
| 真机：50 字邮箱 / 255 字配置（边界） | 均 **200**（不误伤） |
| `npx vue-tsc --noEmit` | 0 error |
| `eslint`（4 个改动文件） | 0 |
| `prettier --check` | 全匹配 |
| `vitest fieldLimits.guard` | **7 passed**（含新 L7） |
| L7 变异（恢复 `maxlength="100"`） | FAILED 并点名文件行；还原后 7/7 |
| `npm run build:prod` | EXIT=0 |
| `db_state_audit --selftest` | 14 → **18 条双向**全过 |
| `db_state_audit`（真实库） | CRIT 0 / WARN 1（17 行历史存量）/ INFO 3 |

本轮**未跑全量 libtest**（变化面轮；改了 3 个 DTO 的校验规则，已分模块跑受影响面）。

## 八、已知判据边界（不是缺陷，附为何不是）

1. **模板 `maxlength` 的采集面只覆盖 `el-form-item prop=…` 结构**。脱离 form-item 的输入框
   （表格行内 `EditableCell` 的 `:maxlength`）不在 L7 面上。**为什么现在不算缺陷**：
   本轮 `configValue` 的行内那处与对话框那处**取的是同一个常量**
   （`FIELD_LIMITS.configValue.max`），而常量被 L1 钉在后端 garde 上 ⇒ 三处仍同源；
   L7 是"防止有人写死字面量"的第二道网，不是唯一保证。要扩到行内输入框，先得定义
   "这个 `EditableCell` 编辑的是哪个字段"——模板里没有可靠锚点，靠启发式只会造误报。
2. **`fieldLimits.guard` 的 L1 依赖"min/max 成对"**，新增无下界字段时必须显式写 `min = 0`，
   否则判据把该字段读成"无约束"。**为什么不算缺陷**：读成"无约束"会让 L1 **红**（不是静默绿），
   方向是 fail-closed 的——写错会立刻被门禁拦住，代价只是必须先想清楚下界。
   本轮 `config_value` 就是这么处理的（`length(chars, min = 0, max = 255)`）。
3. **`db_state_audit` 的列宽腿只查 `varchar(N)`/`char(N)`**。`TEXT`/`BLOB` 列没有宽度契约，
   不进判据。**为什么不是缺陷**：没有声明就没有违约；"应该声明多少"是 schema 设计问题，
   不是数据一致性问题，把它拉进判据会让门禁退化设计评审。
