# 质量批次 b368（2026-11-28）：DTO 长度上限的计数口径（字节 → 字符）

> 接 b367。本轮做的是"同一句纪律写几遍就有几个严格度"的横向检索：
> **长度上限到底按字节还是按字符**，仓里同时存在三种答案，
> 而用户看到的是三处互相矛盾的提示。

## 一、立案（回码取证）

### 1.1 四个事实，两套口径

| 环节 | 计数单位 | 证据 |
| --- | --- | --- |
| garde 默认 `length` | **字节** | `garde-0.23.0/src/rules/length/simple.rs:1-4`「the length of a `String` is defined as the number of _bytes_」 |
| MySQL / PG 的 `VARCHAR(N)` | **字符** | MySQL: N characters；PG: `character varying(N)` 按字符；SQLite 不校验 |
| 前端 `<el-input :maxlength="N" show-word-limit>` | **字符**（UTF-16 码元） | `views/system/dept/index.vue:144-146` |
| 错误文案 | 数字 | `common/i18n.rs:244` `format!("长度不能超过 {max}")` |

### 1.2 用户可见形态（部门名，列宽 `VARCHAR(30)`）

```text
输入 12 个汉字 → 计数器显示 12/30（没超） → 点确定 → 400「长度不能超过 30」
```

三个数互相矛盾：计数器说 12、列宽说 30、后端按字节算出 36。这不是推演出来的：
同一句道理**本仓自己写过**——`service/data_rule_service.rs:629`

> 「判据取 `chars().count()`：按字节会把 167 个汉字当超限拒掉（过严）」

批七十四 B2 为 `rule_value` 修过一次，但没做同类横向检索，于是这条口径在
**全仓 237 处 `garde(length(…))` 中的 222 处**（含 `max` 且无模式声明）继续按字节生效。
命中面覆盖所有中文主数据字段：部门名、角色名、菜单名、公告标题、昵称、字典标签、
岗位名、任务名、配置名、各类 remark / description / 模板主题。

### 1.3 为什么这是"可靠性 + 用户体验"而不是风格问题

- 用户无法通过界面判断真实上限（计数器在骗人），只能反复试错；
- 越是中文名（业务侧最常见）可用长度越短，英文名却能用满——同一字段两种预算；
- 前端 `maxlength` 与后端上限**永久失配**，任何"按字符"的后端文档都是错的。

## 二、落地

### B368-1：222 处上限改为 `chars`（30 个文件）

规则：**含 `max` 的 `length` 规则必须显式声明 `chars`**。

- 覆盖面：`src/{service,handler,ai}/*.rs` 共 30 个文件、222 条规则；
- 新增 `chars` 规则后全仓 `garde(length(chars…))` 从 37 条增至 267 条（含测试夹具）。

**凭据例外（13 处 / 5 个字段）**：`password`、`old_password`、`new_password`、
`username`、`user_name` 的**下限**保持字节模式，写法拆成两条规则：

```rust
#[garde(length(chars, max = 20), length(min = 5))]
pub password: String,
```

理由（写进锁的模块文档）：字节下限对 CJK 更宽（"密码12" = 4 字符 = 8 字节）。
把下限改成字符会让这类**存量凭据在登录校验这一步**被拒 ⇒ 用户永久锁死、无自助恢复路径。
上限侧没有这个风险（放宽安全），所以上限一律已按字符。

### 安全性论证（为什么不会把 500 变成新的 500）

1. `chars(s) ≤ bytes(s)` 恒成立 ⇒ 旧口径允许的每个字符串在新口径下仍被允许（**只放宽**）；
2. 新口径的上界是 `chars ≤ N`，因此列宽只要 `≥ N` 就不会溢出；
3. 逐一核对核心表列宽与 DTO 上限（`migration/src/migrations/m20250711_000001_init.rs`）：

| 表.列 | 列宽 | DTO 上限 | 结论 |
| --- | --- | --- | --- |
| `sys_dept.dept_name` | 30 | 30 | 相等 |
| `sys_role.role_name` | 30 | 30 | 相等 |
| `sys_user.nick_name` | 30 | 30 | 相等 |
| `sys_menu.menu_name` | 50 | 50 | 相等 |
| `sys_notice.notice_title` | 50 | 50 | 相等 |
| `sys_pat.name` | 100 | 100（服务层 `chars().count()`） | 相等 |

4. 若某处列宽 `< N`，那是**ASCII 也会溢出**的既存缺陷（与本轮无关），本轮不放宽任何上界。

### B368-2：形状锁 `handler/dto_length_chars_guard.rs`（8 个用例）

两条腿 + 四个控制组 + 两个真实 DTO 行为用例：

- **腿①（形态）**：生产码里任何含 `max` 的 `length` 规则必须带 `chars` 模式；
  出现无模式（默认字节）或 `bytes` ⇒ 立红并给出 `文件:行 字段 —— 原因`。
- **腿②（登记）**：字节下限例外表按 **字段名 + 期望条数**对账，两个方向都判——
  少一条（有人顺手把凭据下限也改成 chars ⇒ 存量锁死）与多一条（新增凭据字段没进表）。
  `min = 1` 不登记：两种模式下都是"非空"，不构成口径分歧。
- **控制组**：默认字节判红、`chars` 放行、凭据双规则只记下限、`dive + length` 的集合长度不误判、
  `max = CHARS_MAX` 不被误当成模式声明（位置语义）。
- **行为用例（真实 DTO，不是合成结构体）**：
  - `DeptAddDto`：15 个汉字（45 字节）与 30 个汉字必须通过、31 个必须拒且文案点名 30；
  - `UnlockScreenDto`：4 字符 / 8 字节的存量凭据形态必须放行，20 个汉字通过、21 个拒。

### B368-3：webhook 密钥前端上限 256 → 255

后端 `length(chars, max = 255)`（`service/sys_web_hook_service.rs:226`），
前端 `:maxlength="256"`（`views/system/webHook/index.vue:325`）——
用户能输入第 256 个字符，然后被后端以「长度不能超过 255」拒绝。
同批核对了其余长度上限：`pat.name` 100/100、`recording.name` 120/120、`alert.name` 64/64 均对齐；
`passkeys.name` 前端 50 < 后端 64（更严，不产生拒绝），不动。

### B368-4：全量电池抓出的两处**预存红灯**（b367 只跑变化面留下的）

全量 `cargo test --lib` 首轮 2743 passed / **2 failed**，两处都不是本轮引入，而是 b367
"锁口径同步更新"只同步了一半：

| 红灯 | 判据 | 原因 | 修法 |
| --- | --- | --- | --- |
| `common::alive::all_read_sites_route_through_the_shared_predicate` | dashboard 用户读点 `>= 4` 且角色 `>= 2` | b367 把一处用户读点改成裸 SQL（`USER_ALIVE_SQL`），`user_alive_condition()` 从 4 降到 3 | 改成**按合计判**（ORM 构造器 + 共享裸 SQL 常量），精确条数仍由 `dashboard_service` 自己的锁钉——两把锁各管一个维度，不重复维护同一组数字 |
| `api_contract_guard::raw_sql_decoding_must_not_fold_errors` | `RAW_CELL_WIRING` 必须与生产码 `raw_cell::` 引用面同集合 | b367 新增的 `required_str` / `cell_i64` 两个消费者没登记 | 登记 `("src/service/dashboard_service.rs", 2)`，条数断言 17 → 18 |

这正是"每十轮全量"的价值：b367 的变化面测试（32 例）里不含这两把锁，
所以它那句"`clippy` / `fmt` / `doc` 全绿"是真的，但**电池里有两把锁红着**。

## 三、验证

| 面 | 命令 | 结果 |
| --- | --- | --- |
| 新锁（两条腿 + 4 控制组 + 2 行为） | `cargo test --lib -- dto_length_chars_guard` | **8 passed / 0 failed** |
| 全量后端（本轮改动面 = 全部 DTO 校验） | `cargo test --lib` | 首轮 **2743 passed / 2 failed**（两处均为 b367 遗留锁，已修，见 B368-4）；复跑见"终态"节 |
| 编译 / 格式 | `cargo check --lib --tests`、`cargo fmt --all -- --check` | 绿 |
| 前端 | `eslint` + `prettier --check`（webHook/index.vue） | 绿 |

**变异实证**（备份文件覆盖还原，未用 `git checkout --`）：

把 `sys_dept_service.rs` 两处 `dept_name` 退回 `#[garde(length(min = 2, max = 30))]`：

- 腿①判红，回显 `src/service/sys_dept_service.rs:53 dept_name —— 上限未声明计数口径 ⇒ 默认按字节`（两处都报）；
- 行为用例判红，回显 `15 个汉字（45 字节）必须通过——列宽与前端计数器都按字符`。

还原后 8/8 复绿。

## 四、同类横向检索（四维度）

| 维度 | 采集面 | 结论 |
| --- | --- | --- |
| 同判据 | 全仓 `garde(length(…)` 共 237 处 | 222 处改为 `chars`；其余 15 处：`dive` 集合长度 1、`min`-only 12、已有 `chars` 的重复计数 |
| 同入口 | 前端 `:maxlength` 与后端上限比对（116 处可比对） | 1 处真不一致（webhook secret）已修；其余为同名字段跨 DTO 误配或前端更严 |
| 同渲染分支 | 错误文案 `length_greater_than` | 无需改：N 现在真的等于"字符数"，文案与实现首次一致 |
| 共享工具 | `common/i18n.rs::validate` 是唯一校验入口 | 所有 DTO 都经它，无第二套字符串长度判据 |

## 五、证伪（不立项，附证据）

- **36 个"无 `Validate` derive 的请求体 DTO"**：逐个回码核实，均有等价手写校验且口径正确——
  `CreatePatDto` 在 `sys_pat_service.rs:228-236` 用 `chars().count() > 100`；
  `BoardCreateDto/BoardUpdateDto` 走 `validate_name`（`MAX_NAME_LEN = 64`，`chars().count()`）；
  `Recording*Dto` 在 `op_recording.rs:1024/1071/1279` 用 `chars().count() > 120`。
  "有没有 derive Validate"不是判据，"写库前有没有等价上限"才是。
- **`ai/config_service.rs:68` 的 `length(max = 2000)`**：字段是 `Vec<String>`，
  上限是"几个表名"，属集合长度，不是字符串口径（锁按类型排除并有控制组盯着）。
- **`sys_http_debug_service` 的 2048 字节上限**：出站 URL 的**传输**上限，按字节是刻意的，
  与本轮"用户可读文本按字符"不同族，不动。
- **`data_rule_service::rule_value`**：批七十四 B2 已按字符（`chars().count()`），本轮无需再动。

## 六、终态

- 全量后端：`cargo test --lib` **2745 passed / 0 failed / 1 ignored**（首轮 2743/2 的两处红灯见 B368-4，修后复跑）。
- 编译与静态：`cargo clippy --lib --tests -- -D warnings` **0 warning**、`cargo fmt --all -- --check` 绿、
  `cargo doc --no-deps --document-private-items` 绿。
- 前端：`eslint` / `prettier --check` 于 `views/system/webHook/index.vue` 绿（本轮前端只改一个数值，
  无 TS 类型变化，未跑 vue-tsc）。
- 提交：`stepby-axum`（B368-1/2/4）、`stepby-vue`（B368-3）、根仓（本台账 + CHANGELOG + 子仓指针）。
- 悬挂审计：本轮两次提交（axum / vue）各会留一枚 lint-staged 备份，按既有流程树哈希尺归档回填。
- 行尾纪律：`eolcheck` 三仓复核。
