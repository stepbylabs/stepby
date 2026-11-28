# 质量批次 b371（2026-11-28）：审计日志敏感键判据三份副本漂移 + 兜底路径截断漏抹

## 一、立案（回码取证）

### B371-1：同一套「敏感键」判据在 `middleware/oper_log.rs` 里有三份副本，且已经漂移

代码里明确写着纪律（`compute_field_diff` 上方）：**三处必须同批扩**——
`SENSITIVE_FLAT_KEYS`（兜底路径的精确键名单）、`is_sensitive_key`（布尔判据）、
`sanitize_value`（内联四组布尔）。三份判据没有单一来源，全靠人记纪律，实测已漂移：

| 键 | `is_sensitive_key` | `sanitize_value` | `SENSITIVE_FLAT_KEYS` | 后果 |
| --- | --- | --- | --- | --- |
| `maxmindLicenseKey` / `license_key` | ✗ | ✗ | ✗ | **三份全不命中**：`PUT /system/ipLocation/config` 的付费许可密钥明文进 `sys_oper_log.oper_param`（跨租户可读面） |
| `contactEmail` / `notifyEmail` / `pushEmail` / `receiveEmail` / `tokenUrl` / `tokenHashes` / `emailNotify` / `contactPhone` | ✓（email/phone/token 子串） | ✓ | ✗ | JSON 路径脱了，**兜底路径**（截断体 / form-encoded，精确拼写匹配）不脱 |
| `accessKey` / `access_key`（对象存储） | ✗ | ✗ | ✗ | 与 license key 同类，三份全不命中 |

三处分工本身就不对称：前两处是**子串判据**（`contains("email")` 认 `notifyEmail`），
兜底路径是**精确拼写匹配**——所以「判断据改对了」并不能覆盖兜底路径，两份必须同时补。
这就是漂移的结构性原因：不是有人忘了纪律，而是**两半的形状不同，同批扩的成本天然不对称**。

### B371-2：字符串兜底通道在「截断恰好落在值的中间」时漏抹

`sanitize_param` 的字符串兜底（JSON 解不开时）逐键替换：找到 `"key":` 后找下一个 `"` 作
值终点。旧实现「找不到闭合引号」时直接 `break`——把这段**没闭合的半截值原样留在审计里**。
而「超长被截断」正是这条兜底路径存在的理由（请求体超过 `MAX_LOG_FIELD_LEN` 才会走它），
等于**最该抹的那一格反而最常漏**。

### B371-3：`sanitize_value` 的四组内联布尔是判据的第三份实现

b144 立过案：`is_sensitive_key`（布尔）与 `sanitize_value`（内联布尔）是同一判据的两份
副本，`oldPassword` 漏网正是「改了一处、另一处不动」。本轮改造后第三份副本仍然存在
（结构未变），只是清单补齐了——**结构上没有防再犯**。

## 二、落地

### B371-4：判据收口成单一分类函数 + 兜底名单闭合测试

- 新增 `enum SensitiveKind { Token, Phone, IdCard, Email, BankCard }` 与
  `classify_sensitive_key() -> Option<SensitiveKind>`——**唯一的判据来源**，优先序固定
  Token → Phone → IdCard → Email → BankCard（凭据材料一个字符都不能留，同时命中两类时
  整值抹掉永远优先）。`is_sensitive_key` 变成它的派生布尔视图（不再是第二份判据）。
- `sanitize_value` 重构为**按类别派发**：函数体内不再出现任何键名判据
  （`sanitize_value_must_delegate_instead_of_re_deciding` 锁住这一点：
  函数体出现 `lower.contains(` / `lower ==` 即红）。
- `SENSITIVE_FLAT_KEYS` 补 14 个键（8 个「判据认、名单没认」+ license/access 共 6 个拼写变体）。
- 新增闭合腿 `every_sensitive_dto_field_is_in_the_flat_list`：全仓扫描请求体形态的结构体
  （`*Dto` / `*Body` / `*Payload` / `*Request` / `*Form`），凡被判敏感的字段名（按 serde
  线上拼写转换）必须出现在兜底名单里——**「判据 ⊆ 名单」这半边第一次有了机器判据**，
  新增凭据字段漏登记兜底名单会当场红。采集面阈值 15 防塌陷恒真。
- 新增 `NON_SECRET_EXACT_NAMES = ["idtokenalg"]` 精确豁免：`idTokenAlg` 的值是 JWT 签名
  算法名（`RS256`），审计靠它排障「算法被悄悄改弱」；`contains("token")` 会把它整值抹掉
  ——把排障信息毁掉同样是缺陷（C.9 的另一半）。豁免必须是精确名：`idToken` 本身是凭据。

### B371-5：截断尾值 fail-closed

值没有闭合引号 ⇒ `truncate(value_start)` 后补 `***`：宁可多抹，不留半截。

## 三、验证

| 面 | 命令 | 结果 |
| --- | --- | --- |
| oper_log 全模块（含 4 新用例 + 既有 103） | `cargo test --lib -- oper_log` | **107 passed / 0 failed** |
| 全量后端（见提交说明） | `cargo test --lib` | 见终态 |
| clippy / fmt / doc | `cargo clippy --lib --tests -- -D warnings` 等 | 绿 |

**行为用例**（4 条）：

1. `license_key_and_contact_email_never_reach_the_audit_row`：许可密钥整值 `***`、联系人邮箱
   按邮箱掩码；对照组——账号 ID（`123456`）与算法名（`RS256`）不得被误伤。
2. `truncated_tail_value_is_masked_instead_of_leaked`：截断落在值中间 ⇒ 尾值抹掉。
3. `every_sensitive_dto_field_is_in_the_flat_list`：闭合腿（全仓 DTO 扫描）。
4. `sanitize_value_must_delegate_instead_of_re_deciding`：结构锁（判据只许住一处）。
5. 集成用例 `it_ip_location_license_key_never_reaches_oper_param`：真实
   `PUT /system/ipLocation/config` → 轮询审计行 → 明文不出现在 `oper_param`、
   `***` 在、`updateSource=maxmind` 留存（排障信息不丢）。

**变异实证**：把 `classify_sensitive_key` 里的 `license_key` 两行删掉 ⇒ 用例 1 判红
（`许可密钥不得进审计`）；闭合腿不受影响（它钉的是名单 vs 判据，判据删键后该键不再被判
敏感，与名单一致——这正是「闭合腿管不住判据本身漏键」的边界，判据漏键由行为用例 +
集成用例双钉）。

## 四、五维同类检索

| 维度 | 面 | 范围 | 结论 |
| --- | --- | --- | --- |
| 同一判据 | 敏感键名单 | `middleware/oper_log.rs` 全部三处 | 已收口成 `classify_sensitive_key` 单源 + 闭合测试 |
| 同一入口 | `sanitize_param` 调用方 | `oper_param` / `json_result` 两列 | 同一函数，改一处两列同受益 |
| 同类横切 | 其余脱敏面 | `common/redact.rs`（tracing 层） | 独立判据（`secret`/`password`/`token` 子串），覆盖面窄但**输出目标是日志文件**而非跨租户可读表；本轮不并（风险等级不同），已在模块文档登记差异 |
| 同类横切 | 导出链路 | xlsx 导出（`write_string`） | 单元格按字符串写，无公式注入；字段级权限在导出入口已接 |
| 共享工具 | `mask_phone` 等四个掩码器 | `middleware/oper_log.rs` 内部 | 类别派发后仍按 kind 调用，无第二份判断逻辑 |

## 五、证伪（不立项）

- **原子性扫描**：`break_authority` 是测试辅助；其余多写函数是启动期幂等 DDL 或种子步骤。
- **用户列表 N+1**：关联查询已批量化（`find_by_ids` + 内存组装）。
- **404 vs 400 语义**：引用型资源统一 `not_found`，参数校验统一 `bad_request`，未见混用。
- **LIKE 通配符**：`like_escape` / `like_contains` 已单源收口。
- **排序列前后端比对**：15 个页面 ∩ 30 份白名单全部命中，无 `sortable="custom"` 死列。
- **读-改-写丢失更新**：编辑类入口均为「读出 → 全字段 ActiveModel → update」，窗口内的
  并发写以「后写覆盖」为设计语义（非账户余额类场景），不立项。

## 六、终态

- 全量后端：`cargo test --lib` **2780 passed / 0 failed / 1 ignored**（b370 为 2775，本轮 +5：
  4 条单测 + 1 条集成用例；oper_log 模块内既有用例口径随之更新）。
- 编译与静态：`cargo clippy --lib --tests -- -D warnings` **0 warning**、
  `cargo fmt --all -- --check` 绿、`cargo doc --no-deps --document-private-items` 绿。
- 前端：本轮无前端改动，`stepby-vue` 未产生提交。
- 提交：`stepby-axum`（B371-4/5）、根仓（本台账 + CHANGELOG + 子仓指针）。
- 悬挂审计：`dangling_audit` 复核；`eolcheck` 三仓复核。
