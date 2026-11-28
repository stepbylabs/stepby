# 质量批次 b369（2026-11-28）：手写长度校验的计数口径（b368 的同类检索补完）

> 接 b368。b368 把 222 处 `garde` 长度上限从字节改成字符，但它的采集面**只有 garde 属性**——
> 服务层**手写**的长度判据不在里面。本轮按铁律 3 补完这一维，并加一把锁把这类点关进登记表。

## 一、立案（回码取证）

### 1.1 同一个缺陷，在 garde 之外还有 11 处

`sys_scim_group.display_name` 是 `VARCHAR(255)`（`m20260924_000008_scim_groups.rs:106`），
列按**字符**收 255 个；而校验是：

```rust
if display_name.len() > 255 {                       // 字节
    return Err(ScimError::new(400, "displayName 长度须 ≤255"));
}
```

86 个汉字（258 字节）就被拒，而列宽与文案都是 255。同类点：

| 文件 | 判据 | 语义 | 修前可用长度 |
| --- | --- | --- | --- |
| `common/flow_graph.rs:236` | `n.id.len() > 64` | 节点 id，文案写「1-64 **字符**」 | 21 个汉字 |
| `service/op_recording.rs:335` | `p.len() > 512` | 步骤路径，文案写「上限 512 **字符**」 | 170 个汉字 |
| `service/scim_group_service.rs` ×6 | `display_name/ext/dn.len() > 255` | 列宽 255 字符 | 85 个汉字 |
| `service/scim_service.rs` ×3 | `user_name.len() > 30` / `ext.len() > 255` | 列宽 30 / 255 字符 | 10 / 85 个汉字 |

最刺眼的是前两条：**文案自己就写着"字符"**，判据却按字节——用户数了 22 个汉字被告知
"超过 64 字符"，怎么数都对不上。

### 1.2 为什么 b368 没抓到

b368 的判据是「含 `max` 的 `garde(length(…))` 必须声明 `chars`」，采集面 = `#[garde(...)]` 属性。
手写校验既没有属性也没有 `length(` 字面量，两条腿都扫不到。这正是铁律 3 说的
「同一判据的其它副本」——**判据不是"用了 garde"，而是"这个上限的单位是什么"**。

### 1.3 顺带发现：文案说谎的三处字节预算

`config/settings.rs` 的密钥强度下限是**按字节**判（对熵而言字节才是正确单位），
但 5 处文案写「32 字符」「当前 {} 字符」——**含中文的密钥会得到自相矛盾的提示**
（"长度不足 32 字符，当前 36 字符"）。`common/constants.rs` 的
`PASSWORD_LEN_MIN` 注释同样写「字符数」，实现用的是 `str::len()`。

## 二、落地

### B369-1：11 处手写判据改为按字符（4 个文件）

- `common/flow_graph.rs`：节点 id（1 处）
- `service/op_recording.rs`：步骤路径（1 处）
- `service/scim_group_service.rs`：`display_name` ×2、`external_id` ×2、PATCH `dn` ×2（6 处）
- `service/scim_service.rs`：`user_name`（2-30）×1、`external_id` ×2（3 处）

全是**放宽**方向（`chars ≤ bytes`），不会让任何既有数据变得不合法；列宽本身按字符，
所以也不会引入"超列宽 500"。

### B369-2：文案与注释的单位说真话（不改判据）

- `config/settings.rs`：5 条 `bail!` 文案「32 字符 / 当前 {} 字符」→「32 字节 / 当前 {} 字节」，
  另修 2 处注释（`<32 字符` → `<32 字节（判据是 str::len()）`）；
- `common/constants.rs`：`PASSWORD_LEN_MIN/STRONG` 的注释由「字符数」改为「字节」，
  并写明对 CJK 口令评分偏**宽松**、真正的强制门槛是 `validate_password_complexity`。

**为什么密钥不改成按字符**：改成字符会让"12 个汉字的既有密钥"在**启动校验**这一步被拒 ⇒
服务起不来（fail-closed 的代价在这里是停机）。字节下限对熵而言是正确单位，改文案即可。

### B369-3：新锁 `handler/text_length_unit_guard.rs`（6 例 + 26 条登记）

- **腿①（文案与判据同单位）**：`.len()` 比较行 + 后 3 行内出现「数字 + 字符」的单位声明 ⇒ 红。
  卡"数字紧邻"是为了不误伤 `请使用 ≥32 随机字符` 这类**建议**文案（第一版就是被它红的）。
- **腿②（文本字段名的列举闭合）**：接收者名字像文本（`*_name` / `remark` / `display_name` /
  `domain` / `secret` / `password` / `key` …）且用 `.len()` 与上界比较的**每一行**都要在
  `TEXT_BOUNDS` 登记；登记为 `Chars` 的行实际形态必须是 `chars().count()`。
  登记表按「文件 + 接收者 + 期望行数」对账，两个方向都判。
- 26 条登记里 7 条是**按字符**（覆盖 11 个判据点）、19 条是**刻意按字节**并给出理由：DNS label 63 字节（RFC 1035 明文 octets）、
  HTTP 头名/值字节预算、密钥熵下限、生成的 id、ASCII 标识符（表名/列名/perm key/验证码）。
- 已知局限按实登记：腿②的采集面是**名字**启发式，短名（`p`）进不了面，由腿①兜住；
  两者都看不见"短名 + 字节判据 + 文案不提字符"，那需要 AST 级扫描，不在本锁承诺内。

### B369-4：3 条行为用例（钉住"验收真的变了"）

- `common/flow_graph.rs`：64 个汉字的节点 id 通过、65 个拒且点名 64；
- `service/op_recording.rs`：512 字符（含前导 `/`）通过、513 拒，另配 ASCII 对照组；
- `integration_tests/scim_groups.rs`：走真实 SCIM 端点——255 个汉字建组 201 且**回读逐字相同**
  （防"按字节截断"这种更坏的通过方式）、256 个 400。

## 三、验证

| 面 | 命令 | 结果 |
| --- | --- | --- |
| 新锁 | `cargo test --lib -- text_length_unit_guard` | **6 passed** |
| 三条行为用例 | `cargo test --lib -- node_id_bound_counts_characters step_path_bound_counts scim_group_display_name_bound` | **3 passed** |
| 全量后端 | `cargo test --lib` | 见"终态"（跑批结果） |
| 编译/静态 | `cargo clippy --lib --tests -D warnings`、`cargo fmt --check`、`cargo doc` | 见"终态" |

**变异实证**（备份文件覆盖还原，未用 `git checkout --`）：

把 `scim_group_service.rs` 两处 `display_name.chars().count() > 255` 退回 `.len()`：

- 腿②判红，逐条点名 `src/service/scim_group_service.rs:509 / :590`「登记为「按字符」，实际仍是 `str::len()`」；
- 集成用例判红（`create_group_via_api` 的 201 断言触发，因为 255 个汉字 = 765 字节被 400 拒）。

还原后复跑全绿。

## 四、同类横向检索（四维度）

| 维度 | 采集面 | 结论 |
| --- | --- | --- |
| 同判据 | 全仓生产码 **143 处** `.len()` 比较 | 逐条分类：11 处文本判据已改字符；其余为集合长度（ids/keys/nodes/buckets…）或刻意字节预算，26 条进登记表 |
| 同入口 | `garde` 侧（b368 已修 222 处）↔ 手写侧（本轮 11 处） | 两侧口径现已同为「上限按字符」 |
| 同渲染分支 | 错误文案：`i18n.rs::length_greater_than` + 各服务字面量 | 文案里的 N 现在都等于真实可用字符数；密钥文案改为字节（判据不动） |
| 共享工具 | `chars().count()` 无单一封装 | 不引入封装：`garde` 的 `chars` 模式与手写 `chars().count()` 已是同一语义，再加一层只会多一处要维护的间接 |

## 五、证伪（不立项，附证据）

- **`utils/password.rs` 的 `password_strength_score` 按字节**：这是**评分**不是门槛，
  字节对熵更友好；改成字符会让存量 CJK 口令评分变低（用户可见的"突然变弱"）。改注释即可。
- **`sys_pat_service::is_valid_perm_key` 的 128 字节**：字符集被限定为 `[A-Za-z0-9_-:]`，
  字节 == 字符，无差异。
- **`sys_tenant_domain_service` 的 253 / 63**：DNS 规范按**octets** 定义上限（RFC 1035），
  域名本身只允许 ASCII，按字节是正确口径。
- **`middleware/idempotency` 的 128**、**`utils/captcha` 的 target_len**：字符集限定 ASCII。
- **`gen_table_service::sanitize_zip_path_prefix` 的 200 字节**：ZIP 条目名要跨平台可解压，
  按字节是文件系统约束；且文案不含数字单位，未声称字符。

## 六、终态

- 全量后端：`cargo test --lib` **2754 passed / 0 failed / 1 ignored**（b368 为 2745，本轮 +9：
  6 条锁用例 + 3 条行为用例）。
- 编译与静态：`cargo clippy --lib --tests -- -D warnings` **0 warning**、
  `cargo fmt --all -- --check` 绿、`cargo doc --no-deps --document-private-items` 绿。
- 前端：本轮无前端改动（`stepby-vue` 未产生提交，也就没有新增 lint-staged 备份）。
- 提交：`stepby-axum`（B369-1/2/3/4）、根仓（本台账 + CHANGELOG + 子仓指针）。
- 悬挂审计：`dangling_audit` 复核；`eolcheck` 三仓复核。
