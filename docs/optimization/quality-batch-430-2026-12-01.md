# 质量批次 b430：账号手机号的三份契约与「数据迁移永不执行」的结构缺口

- 日期：2026-12-01
- 轮次性质：**变化面轮**（不跑全量；改动集中在 user/contact/tenant/import 与 initialize）
- 立项方式：延续 b426「同一事实多份派生」的对账法，本轮对的是
  **`sys_user.phonenumber` / `country_code` 的三份契约**（schema 列宽 / 前端输入规则 / 后端校验器），
  以及随之暴露的 **「存量库不跑迁移 ⇒ 数据迁移静默不执行」** 结构缺口。

---

## 一、四项缺陷（全部真机取证 → 修复 → 复验）

### 1. 导入链完全不校验列宽（`nick_name` 30 / `email` 50）

`import_users` 的行校验 `validate_import_row` 只判：

- `nick_name` **非空**（不判长度）
- `email` **格式**（不判长度）

真机（xlsx：姓名 40 个汉字 + 邮箱 68 字符）：

```
POST /system/user/importData  ->  200 {"msg":"成功导入 1 个用户","success":1}
落库: nick_len=40 (列宽 30) / email_len=68 (列宽 50)
```

同一类缺陷 b429 已在 DTO 链修过（`UserAddDto` 等补 `length(chars, max=...)`），但**导入链绕过 DTO**，
所以 b429 的修复对这条路完全无效——这正是「修一处不是修一类」的又一实例。

修法：`validate_import_row` 补 `nick_name ≤ 30`、`email ≤ 50`（按**字符**数，中文姓名 30 字 = 90 字节，
按字节判会误拒），并把签名改为 `&mut ImportUserRow`（理由见 §二.2）。

复验：

```
导入（超宽）  -> 200 {"success":0,"errorList":[{"rowNum":2,"error":"用户姓名过长：40 个字符，上限 30 个字符"}]}
导入（恰好 30/50）-> 通过（上限是闭区间）
```

### 2. 清空手机号不可能（空串被当成非法号码）

真机：

```
PUT /system/user/profile {"phonenumber": ""}  -> 400 手机号格式不正确（请检查国家/地区代码）
PUT /system/user/profile {"phonenumber": "13800138000"} -> 200
```

`validate_phone_by_region` 的 `Some("")` 走 `is_valid_phone("")` = false ⇒ 400。
后果：**用户一旦填过手机号就再也删不掉**（前端清空输入框提交空串）。这是
`Option` 折叠掉三态（未提交 / 显式清空 / 设值）的典型代价，与 AGENTS 铁律 1 的
「`Err`/`NULL` 三态」同族。

修法：新增 `common::contact::PhoneUpdate { Absent, Clear, Set { national, region } }` +
`normalize_phone_update`，把三态显式化；`Clear` 在写库时落 `NULL`（号码与区码一并清空）。

复验：`PUT phone="" -> 200`，`DB admin=(None, None, None)`；随后设置回来 → `('13800138000','CN',11)`。

### 3. 国际写法撑破 `varchar(11)`，且地区与号码可能互不相认

`sys_user.phonenumber` 是 `varchar(11)`（按国内号码定宽），但：

- 前端个人中心按 libphonenumber 收国际号，把 `+86 138 0013 8000` 归一成 `+8613800138000`（14 字）；
- 后端只判「合法吗」，通过就**原样写库**。

真机（修复前）：

```
POST /system/user {"phonenumber":"+8613800138000"} -> 200
落库: '+8613800138000' (14)  ← 列宽 11
```

修法（不动 schema，理由见 §四）：写入边界归一成「**国内号码 + ISO 地区码**」——
`phonenumber` 只存国内号码（7 个可选地区都 ≤ 11 位，能力零损失），`country_code` 存 alpha-2。

归一的第二个必要动作：**地区以号码里的 `+` 为准**。用户在下拉框选 CN 却粘贴 `+14155552671` 时，
libphonenumber 语义是显式国家码压过缺省地区；若仍记 CN，库里就是「US 国内号码 + CN 地区码」，
下一次按 CN 重新校验必然 400——与下面 §1.4 的 `'86'` 是同一形状。

复验：

```
POST +8613800138000 (CN) -> DB ('13800138000','CN',11)
POST +14155552671  (CN) -> DB ('4155552671','US',10)   ← 显式 +1 覆盖下拉框
PUT  '+86 138 0013 8000' -> DB ('13800138000','CN',11) ← 分隔符一并吃掉
导入 '+86 138 0013 8003' -> DB ('13800138003','CN',11) ← 导入链同口径
```

### 4. 租户初始化把 `country_code` 写成拨号前缀 `"86"`

`sys_tenant_service::add` 创建租户管理员时：

```rust
phonenumber: Set(dto_phone.clone()),      // 原样
country_code: Set(Some("86".to_string())), // ← 该列是 ISO 3166-1 alpha-2
```

`"86".parse::<country::Id>()` 必然失败、正则分流表也没有这个键 ⇒ `is_valid_phone` 返回 false
⇒ 该管理员**此后带手机号保存个人资料必 400**（自己改不掉自己的号码）。

修法：与用户三条路径共用 `normalize_phone_update`（地区落 `CN`），并把租户管理员手机号纳入
`contact_format_guard` 的接线登记表——它是**账号手机号语义**，与同一函数里
「自由联系文本 `contact_phone`（可座机、只钳长度 20）」不是一回事。

---

## 二、判据（这一轮真正防再犯的部分）

### 1. `db_state_audit` 的列宽腿第一次真正派上用场

b429 新增的列宽腿在本轮**上线即报警**：

```
CRIT sys_user.nick_name: 1 行长度超声明列宽 30
CRIT sys_user.email:     1 行长度超声明列宽 50
CRIT sys_user.phonenumber: 1 行长度超声明列宽 11
```

这不是巧合：SQLite 把 `varchar(N)` 当类型亲和性，超长写入一声不吭，所以上述三处缺陷
在任何本地测试里都不可见，只有这条腿能看见。

### 2. `validate_import_row` 改为 `&mut`：归一化必须**在唯一位置**发生

导入链先校验、后写库（两个阶段）。若「校验」只判合法性、到写库段再归一，就有两份算法；
两份算法一定漂移（这一轮已见：DTO 链归一处、导入链归另一处）。
改为在**校验函数里就写回归一结果**，写库段只负责搬运。

### 3. 列宽常量 × DDL 锁（`user_column_widths_match_migration_ddl`）

`USER_NICK_MAX_CHARS` / `USER_EMAIL_MAX_CHARS` / `USER_PHONE_MAX_CHARS` 三个常量
逐一钉在迁移源码的 `string_len(N)` 上。改列宽不改常量 ⇒ 校验按旧上限放行、
写入被严格方言拒收，两处各自「正确」却互相矛盾。

### 4. `contact_format_guard` 的接线登记换成归一化入口

四条 user 入口（profile / add / edit / import）的 needle 从 `validate_phone_by_region`
改为 `normalize_phone_update`：前者只答「合法吗」，不答「存得下吗」。
归一化内部仍走同一个 `is_valid_phone`，所以这是**加强**而非放宽。

该锁的「闭合腿」当场抓到新增的租户调用点（`sys_tenant_service.rs` 未登记 ⇒ 红），
按提示登记后才绿——说明这条腿是活的。

### 5. 新增棘轮锁：数据迁移必须有启动兜底（`data_migration_fallback_lock_tests`）

见 §三。判据约束 `m20261201_000001` 之后新增的、含 `UPDATE`/`DELETE FROM` 的迁移：
必须在 `REGISTER` 里登记启动兜底函数名（断言 `initialize::mod.rs` 的 `run()` 里**确实调用**），
或显式声明为纯迁移并写理由。自检三组（`mutates_rows` 正反、`down()` 不计入、
**SQL 抽到 helper 也必须被采集**——正是本轮踩到的形态）。

变异验证：把登记里的函数名改成 `ensure_user_phone_canonicalizedX` ⇒
判据红并点名「找不到 `...X(&db)`」。

---

## 三、结构发现：**数据迁移在老部署上永远不会执行**

写迁移、编译通过、单测全绿之后，真机启动日志是：

```
INFO 检测到存量库（seaql_migrations + sys_user 均存在），跳过 Migrator::up（启动不跑迁移）
```

本仓架构约定「存量库启动不跑 `Migrator::up`」，于是：

| 迁移类型 | 漏兜底的后果 | 现有判据 |
|---|---|---|
| DDL 迁移 | 老库缺列/缺表 ⇒ 实体查询 500 | `schema_equivalence_lock_tests` 会红 |
| **数据迁移** | 老库脏数据**永远留着** | **没有判据**（本轮新增） |

本轮的数据迁移若不补启动兜底，修复只对「今天新装的库」生效——这类"绿着但没生效"比红更危险，
因为它看起来完全正常。修法：

1. 归一语句抽成 `migration::m20261201_000001_...::backfill_statements()`（唯一事实源）；
2. 迁移 `up()` 与 `initialize::schema::ensure_user_phone_canonicalized` **执行同一份语句**；
3. 探针 `needs_backfill()` 用 `crate::probe_count`（读不出来就上抛，不折成 0）。

真机复验（存量脏行直接在 DB 里造）：

```
插入 ('+8613800138000','86') 与 ('13800138001','CN')
启动日志: 账号手机号存量已归一（国内号码 + ISO 地区码，等价 m20261201_000001） statements=16
归一后:   ('13800138000','CN',11) / ('13800138001','CN',11)
再验一次 H K：('+852 6123 4567','852') -> ('61234567','HK',8)
```

---

## 四、为什么不动 schema（放宽 `varchar(11)`）

`m20260719_000001_adjust_field_length` 已经确立了本仓的口径：

> SQLite：不强制 VARCHAR 长度…且不支持 `ALTER COLUMN TYPE`/`MODIFY COLUMN`，故跳过。

也就是说「改列宽」只在 MySQL/PG 上生效，而默认部署是 SQLite。在这种前提下：

- 放宽到 `varchar(20)`：SQLite 上**没有任何变化**（本来就存得下），只是让 MySQL 部署不再 500，
  但库里的形态仍然一半带国家码、一半不带（同一列两种编码），下游任何按号码做匹配的逻辑都要兼容两种形态；
- 收紧/归一（本轮做法）：**所有后端形态一致**，且 7 个可选地区的国内号码都 ≤ 11，能力零损失。

因此选择归一。若将来确有地区国内号码 > 11，走的路径是：`USER_PHONE_MAX_CHARS` +
迁移 `string_len` + 前端 `maxlength` **三处同时改**（由 §二.3 的锁钉住），而不是只改一处。

---

## 五、同类横向检索（四维）

| 维度 | 检索键 | 命中 | 判定 |
|---|---|---|---|
| 同一判据 | `is_valid_phone` / `validate_phone_by_region` 调用点 | dept add/edit、user ×4、tenant add | dept 维持只校验（负责人电话语义不同，仍由 `contact_format_guard` 钉住）；user ×4 与 tenant add 改走归一化 |
| 同一入口 | `sys_user.phonenumber` 的所有写入点 | `add_user` / `edit_user` / `update_profile` / `import_users`（insert + update 两分支）/ `sys_tenant_service::add` | 全部归一；导入两个分支还补了 `country_code`（否则是「有号码没区码」的半截行） |
| 同一渲染分支 | 前端手机号输入 | `profile/userInfo.vue`（已支持地区）、`user/UserFormDialog.vue`（写死 CN 正则 + `maxlength=11`） | 管理端改为与个人中心同口径（区号选择器 + 按地区校验 + `maxlength=20` + 提交前归一）；**同一字段两套输入契约**正是「API 建的国际号码用户在管理端改不动」的根因 |
| 共享工具 | `normalize_phone_update` 的全部调用方 | user ×4、tenant add | 闭合腿锁要求逐个登记，已登记 |

---

## 六、验证

| 项 | 结果 |
|---|---|
| `cargo check --all-targets` | 0 error / 0 warning |
| `cargo fmt --all -- --check` | 通过 |
| `cargo clippy --all-targets -- -D warnings` | 0 |
| `cargo test --lib common::contact` | 11 passed（新增 6：三态 / 剥国家码 / 显式码优先 / 拒收不截断 / 形状校验保留 / 区码归一） |
| `cargo test --lib sys_user` | 75 passed（含新增列宽用例与 DDL 锁） |
| `cargo test --lib sys_tenant` | 42 passed |
| `cargo test --lib contact_format` | 7 passed（接线登记 + 闭合腿） |
| `cargo test --lib i18n` | 26 passed |
| `cargo test --lib api_contract` | 22 passed（两把既有锁各抓到我一次：`probe_count` 单源、`try_get` 折叠） |
| `cargo test --lib initialize::` | 74 passed（含 schema 等价性总锁 + 新增棘轮锁） |
| `cargo test -p migration` | 16 passed |
| 变异：登记里函数名写错 | 棘轮锁红并点名 |
| 真机：见 §一 各条 | 全部通过 |
| `db_state_audit` | CRIT 0（修复前 3 条 CRIT 全消） |
| 前端 `vue-tsc` / `eslint` / `build:prod` | 0 / 0 / 成功 |

---

## 七、已知边界（不是缺陷，附为何不是）

1. **导入表没有「国家/地区」列**：因此导入的手机号一律按缺省地区（CN）解释并落
   `country_code='CN'`。要导入其它地区必须逐行带国家码（`+852…` 这类可被显式识别）。
   **为什么不算缺陷**：导入模板是面向批量开户的简化格式，加列会破坏既有模板兼容性；
   而带国家码的写法已经能正确落到对应地区（本轮已验证 HK）。
2. **`USER_PHONE_MAX_CHARS` 对「国内号码 > 11 位」的地区会 400**：这是列宽的硬边界，
   按 §四 的三处同步规则放宽才合法，不能在代码里单方面放宽。
3. **`validate_phone_by_region` 仍保留**（dept 负责人电话在用）：它答的是「合法吗」，
   与归一化不是替代关系；`contact_format_guard` 的定义单源锁把它钉在 `common/contact.rs`。
