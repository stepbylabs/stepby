# 质量批次 b400（2026-11-29）

## 一、扫描结论（六个角度，立案 3 项）

| 角度 | 结论 |
|---|---|
| 用户删除 / 擦除的私有数据面 | ❌ **立案 b400-1**（四张用户私属表两条删除路径都没清；两份清单无人对账） |
| 文本长度单位守卫（`text_length_unit_guard`） | ❌ **立案 b400-2**：b395 的备份加密密钥判据 `key.len() < 32` 未登记字节档 ⇒ 该守卫在全量 lib 测试里恒红（既有红，非本轮引入） |
| `cargo fmt --check` / clippy 警告 | ❌ **立案 b400-3**：b395–b399 落地的 8 个文件未过 rustfmt，另有 1 条 clippy 警告（测试夹具 `..Default::default()` 冗余） |
| 保留期清理族（b384/b397/b398 复扫） | ✅ 六类子清理（oper/logininfor/audit_change/frontend_error/job_log/web_hook_log）+ `sys_msg_send_log` 各自有键；`sys_task` / `sys_op_recording_run` 属**有读者的业务进度/回放历史**（`GET /tool/recording/{id}/runs` 明码返回最近 20 次），删除需产品口径而非"清理残留"，本轮不按缺陷处理（见 §七） |
| `useCrudTable` 翻页收敛 / 深链 | ✅ b132 的 `pageAfterEmptyResult` + `clampPageToRowCount` 已在位；`handleQuery` 统一 `pageNum=1` |
| 软删唯一键策略 / 索引覆盖 / PAT 生命周期 | ✅ 19 张表逐条登记（`soft_delete_policy`）、b383 租户索引总锁、PAT 每用户上限 + 属主回查均在位 |

## 二、b400-1：用户删除的私有数据清理面（单一事实源）

**立案事实**：用户删除 = 软删 `sys_user` + 同事务物理清理私有数据。这份清单**写了两遍**——单条 `delete_user`（`src/service/sys_user_service.rs:2576` 起的 6 段 `delete_many`）与批量 `delete_users`（`:2819` 起的 8 条 `delete_many`）各自维护一套，两条清单没有任何判据钉住"同一集合"。实测四张用户私属表**两条路径都没有清理**：

| 表 | 内容 | 漏删后果 |
|---|---|---|
| `ai_chat_history` | 用户提问原文 + 按其提问生成的 SQL | 提问常含人名/订单号/手机号；`user_id` 自增永不复用 ⇒ 无读者、无保留期约束的 PII 残留 |
| `sys_oauth_consent` | 用户对 OAuth 客户端的授权同意 | "用户已删、授权关系仍在"长期可见；`del_flag='2'` 是用户自助撤销的审计语义，被误当成删除语义 |
| `sys_scim_group_member` | SCIM 组成员关系 | **功能缺陷**：`GET /Groups` 按 `group_id` 展开成员（`scim_group_service.rs:187-196`），昵称从 `sys_user` 批查**不过滤 `del_flag`** ⇒ IdP 成员列表仍挂着已删用户；而该成员的 `GET /Users/{id}` 经 `find_active`（`scim_service.rs:818-826`，过滤 `del_flag='2'`）恒 404 ⇒ **成员可枚举、资源不可解析**，组成员数失真 |
| `sys_report_board` | 个人报表看板（实体注释：v1 仅本人可读写） | 属主删除后无人可读，纯死行 |

**两案比较**：

- 方案 A（采纳）：把清单上收成**唯一事实源** `service::user_private_data`（`PURGED_TABLES` 登记表 + `purge()` 单点），两个删除入口都只调 `purge`。新增一张带 `user_id`/`owner_id` 的表时，登记表/接线计数/入口唯一性三条锁同时变红，逼作者回答"清不清、为什么"。
- 方案 B（否决）：只在这两条路径各补四行 `delete_many`。否决理由——这正是缺陷的**成因**：两份清单继续分叉，下一次新增私有表仍然可以只改一边，且没有任何判据会发现。修一处而结构上仍可再犯，等于把问题推迟一轮。

**落地**：

1. 新模块 `src/service/user_private_data.rs`：`Purged { table, entity, delegated_to }` 登记 12 张表（11 张有实体 + `ai_chat_history` 无实体转发），`EXEMPT_TABLES` 登记 4 张（含理由）；`purge(conn, ids)` 在调用方事务内逐表 `delete_many().filter(user_id is_in)`。
2. `sys_user_service` 两条路径改为单行调用（并删除原 6 段/8 条本地清单与三个不再使用的 repo 克隆）。
3. `ai_chat_history` 无 SeaORM 实体（表结构归 AI 模块裸 SQL 维护），删除语句收敛在 `ai::service::purge_user_history`（唯一构造点），`purge` 只转发——不在清理模块复制一份 DDL 知识。
4. 擦除（`anonymize_user`）按**自己的契约**处理：只清 AI 查询历史（提问原文属可识别内容），**不**复用 `purge`——擦除的既有语义是「身份匿名化 + 停用 + 审计留痕保留」，其中 PAT 停用态（`status='1'` 且行仍在）由 `user_erasure.rs:238` 的可证伪断言钉住，全量 purge 会把契约改成"凭据消失"。
5. 仓储层 `SysUserRepository::soft_delete` 补文档：只改 `del_flag`、不碰私有数据，用户删除必须走 service（该方法是零调用者的原语，留着是为了不让下一个人"顺手"用它删人）。

## 三、b400-2：文本长度单位守卫的既有红（b395 漏登记）

`handler::text_length_unit_guard::text_length_bounds_use_characters_or_are_registered` 在全量 lib 测试里报：

```text
src/config/settings.rs:3743 `key` 的长度上限未登记——用户文本请改 `chars().count()`，确属字节预算请进 TEXT_BOUNDS 写清理由
```

该行是 b395 的备份加密密钥强度判据（`if key.len() < 32`）。语义确属**字节预算**（密钥熵按字节才反映，与 `secret` / `config_enc_key` / `bt` 同档），因此按登记表口径补 `Unit::Bytes` 条目 + 理由，而不是改成 `chars().count()`（后者会让 32 个多字节字符（约 96 字节）通过、把"≥32 字符"的强度承诺变成"≥32 个字符的短串"）。

**过程入档**：b395 的变化面清单里没有跑这条守卫（它只跑 crypto 二进制族 + parity + clippy），于是红了整整四个批次而无人发现——**新增"验收判据"的批次必须把该判据本身跑一遍**，否则判据的首个红点会落在下一个无关批次头上。

## 四、b400-3：fmt / clippy 漂移收口

`cargo fmt --all` 在 b395–b399 落地的 8 个文件上产生纯格式化差异（`src/utils/crypto.rs`、`src/service/sys_backup_service.rs`、`src/router/mod.rs`、`src/config/settings.rs` 等，均为断行归属），说明这几批的提交没跑 `cargo fmt`。门禁条目 `fmt` 是 `cargo fmt --all -- --check`，即 HEAD 处该门禁恒红。本轮一并格式化（与功能改动分两个提交，便于审阅）；另修 `sys_job_log` 测试夹具的 clippy 警告（字段全给足后 `..Default::default()` 无效果）。

## 五、同类横向检索（铁律三）

| 维度 | 检索键 | 判定 |
|---|---|---|
| 同判据（user 私属表的清理面） | `src/entity/*.rs` 里 `pub user_id:` / `pub owner_id:` 字段的全部表（机械枚举，15 张） | 11 张已清（`PURGED_TABLES`）/ 4 张豁免（`sys_user` 软删本体、`sys_logininfor` 审计、`sys_op_recording` + `sys_recording_command` 租户资产可跨用户使用）。枚举由 `every_user_owned_table_is_registered` 每次跑一遍 |
| 同入口（用户软删的三条写点） | 全仓写 `sys_user.del_flag='2'` 的位置 | `sys_user_service.rs:2575`（单条）/`:2804`（批量）/`user_erasure_service.rs:391`（擦除）——前两条统一走 `purge`，擦除按 §二.4 只清内容；`SysUserRepository::soft_delete` 零调用者，已补"不得直接用于删除用户"的文档 |
| 同渲染分支（前端可见面） | SCIM Group 成员列表 / OAuth 授权页 / 个人看板列表 | 三者都按 `user_id` 读各自的表：成员列表（`to_scim_group`）、授权页（`list_my_consents`）、看板（`find_by_id_and_user`）——清理后自动一致，前端零改动 |
| 共享工具调用方 | `ai_chat_history` 的全部删除路径 | 单条删除（`ai/service.rs:543` 按 id+tenant+user，用户自助删历史）语义不变；新增批量删除 `purge_user_history` 是唯一批量构造点，调用方 2 处（`purge` + 擦除） |

## 六、验证结果（变化面）

| 项 | 结果 |
|---|---|
| 新增静态锁（`service::user_private_data::tests`） | 5/5：登记表自洽 / 占位符个数 / 实体集合对账（含采集面 ≥12 张地板）/ purge 体内逐表恰 1 次 / 两入口只调 purge 且无本地清单 |
| 新增行为测试（真实 DB + 真实 HTTP） | 2/2：单条删除、批量删除后四张表归零且 `sys_logininfor` 审计行保留 |
| 擦除族 | 9/9（含新增断言：擦除后 AI 历史归零、PAT 仍为停用行） |
| 用户关联族 | 25/25（`user_erasure` / `sys_pat_owner_guard` / `tenant_binding_guard` / `batch_delete_semantics`） |
| 格式化波及模块 | 100/100（crypto / backup / web_hook / job_log / user_private_data / user_erasure） |
| 静态守卫族 | 97/97（settings / config_parity / rate_limit / dead_face / text_length / tenant_index / json_id_list / soft_delete_policy） |
| 变异（四刀，均观察具体失败消息） | ① 删 `SysOauthConsent::delete_many` ⇒ 形状锁"恰出现 1 次（当前 0 次）" + 两条集成测试 `[1,0,0,0]` 红；② 摘单条路径 `purge` 调用 ⇒ 入口计数锁 `left:1 right:2` + 单条集成 `[1,0,1,1]` 红；③ 摘 `sys_report_board` 登记项 ⇒ 登记自洽 + 实体对账双红；④ 摘擦除的 `purge_user_history` ⇒ "擦除必须清理该用户的 AI 查询历史"红。四刀均 `cp` 备份精确还原 + `touch` 后复绿 |
| clippy | `cargo clippy --lib --tests` 0 警告 0 错误 |
| fmt | `cargo fmt --all -- --check` 通过（本轮新文件 + 8 个漂移文件） |

## 七、遗留与边界（当轮闭环声明）

- **无挂账**。`sys_task` / `sys_op_recording_run` 的保留期：两表都有**读者**（任务进度浮层 / 回放历史页面明码返回最近 20 次），按天数删除属于产品口径而不是"清残留"；把它们与日志族并列会删掉用户能在界面上看到的历史。若要做，应走"按录制保留最近 N 次"的语义，与本轮"用户私有数据"不是同一件事——已在此登记结论（不是缺陷，是未立项的产品口径）。
- 存量数据：本轮修复只影响**此后**的删除动作。历史已被删除用户留下的四张表残行仍在库中（`user_id` 已不可解析、界面无入口），是否要一次性清理由部署方按合规要求决定；不自动删除，避免把"误删他租户数据"的风险引进启动路径。
- `sys_oauth_consent` 的软删语义（用户自助撤销保留审计）保持不变：本轮只清"用户整行被删"这一种情形。
