# b361 质量批次台账（2026-11-27）

> 批次 prompt 同前；变化面测试轮。
> 本轮立项来自「导入/导出闭环的取值语义」：模板示例值随语言变化，但解析只认中文，
> 英文用户（或英文导出件回导）会把账号属性写错且**没有任何报错**。

## 一、立项与取证

| 编号 | 缺陷 | 取证（回码） | 影响 |
| --- | --- | --- | --- |
| B361-1 | 用户导入的性别/状态只认中文（或数字），未知值静默落默认 | `service/sys_user_service.rs:520-528`（旧）：`_ => Some("2")` / `_ => "0"` | 英文模板示例 `Male`/`Enabled`、或英文导出件里的 `Disabled` 回导 ⇒ 性别变"未知"、**停用账号被静默启用** |
| B361-2 | 模板示例值恒中文 | `handler/sys_user_handler.rs:255-290`（旧）：表头已双语，但 `sample` 写死 `张三/研发部/男/正常` | 英文界面下载模板仍教用户填中文；结合 B361-1 形成"看起来能填、填了错值"的陷阱 |
| B361-3 | 无法识别的取值没有逐行错误 | `validate_import_row`（旧）只校验登录名/姓名/手机/邮箱 | 静默错值不可发现；导入结果 `success/errorList` 里看不出哪行有问题 |

**闭环证据**（为什么这不是"理论风险"）：用户**导出**走 `tr!("common.status.normal/disabled")`，
英文本地化下写出 `Normal` / `Disabled`（`locales/en-US.yml:889-890`）。旧解析只认
`停用`/`1`，于是「英文导出 → 再导入」这条最常见的往返链路会把停用账号批量改成启用。
本轮修复后该往返自洽（`Disabled` → `1`）。

## 二、逐项落地

### B361-1 双语取值归一（单一实现）

新增两个纯函数（`service/sys_user_service.rs:304` / `:317`）：

- `normalize_import_sex`：`男|male|m|0` → `0`；`女|female|f|1` → `1`；`未知|unknown|2` → `2`；其它 → `None`
- `normalize_import_status`：`正常|启用|enabled|active|0` → `0`；`停用|禁用|disabled|inactive|1` → `1`；其它 → `None`

大小写不敏感（`to_ascii_lowercase`，中文不受影响）、单元格先 trim。
`ImportUserRow` 增加 `invalid_sex_value` / `invalid_status_value`（`sys_user_service.rs:292`）
承载"非空但看不懂"的原文，供逐行报错。

### B361-2 模板示例值随语言

`import_template` 里 4 个枚举/示例值改成 `if locale_zh { … } else { … }`：
姓名 `张三/Zhang San`、部门 `研发部/R&D`、性别 `男/Male`、状态 `正常/Enabled`
（`sys_user_handler.rs:261/266/281/286`）。表头本来就双语，不改。

### B361-3 逐行显式错误

`validate_import_row` 增加两支（`sys_user_service.rs:703` 起）：`invalid_*_value` 命中即返回
`error.user.import_sex_invalid` / `error.user.import_status_invalid`，文案带**用户填的原文**
（`%{value}`），双语言键已加（`locales/zh-CN.yml` / `locales/en-US.yml`）。
空单元格仍按原语义取默认（性别=未知、状态=启用），只有"填了但看不懂"才失败。

## 三、同类横向检索（铁律 3，逐维）

| 维度 | 检索键 | 命中点 | 判定 |
| --- | --- | --- | --- |
| 同一判据 | 导入取值枚举映射 | 全仓 `build_import_template_bytes` 仅 1 个生产调用点（用户导入）；无字典/岗位/角色 xlsx 导入 | 单点收口；SCIM 走 JSON、代码生成走库表，不适用 |
| 同一入口 | `ImportUserRow.sex/status` 消费点 | 仅 `import_users` 构造 ActiveModel 一处（`sys_user_service.rs` 3689 附近） | 归一在解析阶段完成，消费端零改动 |
| 同一渲染分支 | 导出 ↔ 导入往返 | 导出列 `status` 用 `tr!`（英文 `Normal`/`Disabled`） | 本轮修复后往返自洽；已由新增用例钉住 |
| 共享工具调用方 | `parse_import_rows` / `validate_import_row` | 各 1 个调用方（`import_users`），另有 4 个既有单测 | 无旁路 |

## 四、验证

| 面 | 命令 | 结果 |
| --- | --- | --- |
| 编译 | `cargo check --lib --tests` | 绿 |
| 格式 | `cargo fmt --check` | 绿 |
| 静态 | `cargo clippy --lib --tests -- -D warnings` | 绿（0 warning） |
| 用户服务单测 | `cargo test --lib sys_user_service` | 29/0（含新增 3 例） |
| 导入集成 | `cargo test --lib sys_user_extra` | 10/0（模板下载 + importData 成功链 + 邮箱占用预检） |
| i18n 键 | `cargo test --lib i18n` | 25/0（新键双语齐全、占位符匹配） |

新增用例：
- `normalize_import_sex_and_status_accept_both_languages`（中/英/数字/缩写 + 非法值）
- `parse_import_rows_accepts_english_template_values`（英文表头 + `Male`/`Disabled` ⇒ 0/1，且校验通过）
- `validate_import_row_rejects_unrecognized_sex_and_status`（错误文案必须点名用户填的原文）

## 五、终态

- 提交：axum 子仓 + 根仓台账/CHANGELOG。
- 悬挂审计：提交后 `python scripts/dangling_audit.py` 复核（axum 无 lint-staged 钩子、本轮不动 vue）。
