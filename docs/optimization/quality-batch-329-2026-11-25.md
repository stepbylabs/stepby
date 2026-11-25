# 质量优化台账 b329（2026-11-25）

## 1 起点与基线

- 起点：根仓 `106fc91` / axum `dc519f2` / vue `0ff311d`（b328 已收口，三仓干净、gitlink 一致）。
- 本轮性质：**变化面轮（全量断面 b328 第 100 轮）+ 三路深审（后端权限边界 / 前端交互一致性 / 门禁测试有效性）+ 主审独立回码**。距上轮 2 日，中间 b289–b328 由其它会话推进。
- 悬挂：23 枚全在基线，无新增。
- 深审报告：三路均限时 15 turns 并及时回读。后端路 3 候选（1 成立 2 证伪/不立项）；前端路 2 候选（全部证伪）；门禁路 2 候选（全部不立项）。主审独立回码 6 方向（读侧租户谓词 / 平台专属前缀 / 公共壳重库 / 匿名化字段 / SCIM 鉴权 / aiConfig 回显）1 方向命中 P0 同族但被深审先落地、其余 0 发现。

## 2 复核方法（深审项一律回码坐实）

- 三路深审共 7 候选，逐条回码后 1 成立、6 证伪/不立项。
- 本轮深审**补上了主审盲区**：主审扫 sys_user 读端点时只看了 get_user_by_id/get_profile/get_info_by_id，漏了 `get_auth_role`；后端深审从"tenant_scope 参数"横查命中，回码确认真实跨租读。这是双路并行的价值实证。
- 成立项带四维度横查 + 集成测试（同租户对照防"一律拒绝"），变异实证见 §5。

## 3 逐项落地与四维度横查

### P0　get_auth_role 授权回显缺租户谓词 → 跨租户读（读侧唯一漏网）

**缺陷**：`src/service/sys_user_service.rs::get_auth_role` 有 `check_vertical_auth_by_user_id`（**角色优先级**，垂直越权判据）但没有 `tenant_allowed(tenant_scope, user.tenant_id)`（**租户归属**，水平越权判据）。二者是两件事：租户 A 管理员角色优先级可高于租户 B 用户，通过垂直校验后，随后读到他租用户的（掩码后）手机号/邮箱、真实 role_ids、以及本租户角色对本租用户的授权 flag。对照同文件 `get_user_form_data`（b328 已修同缺口）、`edit_user`/`delete_user` 都有该谓词——授权回显读侧是最后一个漏网点。

**handler 入口**：`sys_user_handler.rs::auth_role`（GET /system/user/authRole/{userId}）传了 `tenant_scope(operator.tenant_id())`，但 service 没用它做归属判定（只用于 `role_repo.find_active_all(tenant_scope)` 过滤角色列表）。

**修法**（与 b328 单一口径同形）：`find_by_id` + `del_flag` 检查后、查询角色前，补
```rust
if !tenant_allowed(tenant_scope.unwrap_or(0), user.tenant_id) {
    return Err(ServiceError::not_found(&tr!("error.user.not_found")));
}
```
平台操作者 `tenant_scope=None` → `unwrap_or(0)`，`tenant_allowed(0, x)` 恒真（平台代管不破坏）；与他租"不存在"同形 404，不泄漏归属信息。

**四维度横查**：
- ①同一判据：`tenant_allowed` 在同 service 已有 36 处，本处是读侧唯一漏网；`check_vertical_auth_by_user_id` 的 6 处调用点均另有租户判据（写侧）或本处修复后覆盖 ✓
- ②同一入口：`tenant_scope: Option<i64>` 在 sys_user_service 共 4 处（get_user_page / export_users / get_user_form_data / get_auth_role）：前两者是 list/export（repository 内部按 scope 过滤，非按单 user_id 读）、后两者为按 id 读（b328 与本轮各修其一）✓
- ③同一渲染分支：前端 authRole 页读该 VO 勾选角色，无其它出口 ✓
- ④共享工具调用方：`tenant_allowed` 函数未改，仅新增一处调用 ✓

**集成测试**：在 `integration_tests/tenant_binding_guard.rs` 补 `test_get_auth_role_rejects_cross_tenant_user`（9204/TID_B 跨租目标 → 404；同租 TARGET_USER_ID → 放行对照，精确归因租户维度）。与 b328 的 `test_user_form_data_rejects_cross_tenant_user` 同 harness 同形。

## 4 证伪与不立项

| 候选 | 来源 | 判定 | 理由 |
|---|---|---|---|
| 错误文案绕过 i18n（英文请求返中文） | 后端深审 P2 | 不立项 | 需逐端点确认真实英文 API 消费者；本轮无具体受害端点，防御性改进按判例不立 |
| 批量写归属/404 同形 | 后端深审 | 0 发现 | 主审与深审均未找到具体漏网端点 |
| 删除后选择态未清（scimGroup） | 前端深审 P1 | 证伪 | `groupList.value = res.rows` 赋新数组，el-table 无 row-key 按引用比较触发 EP 自动 clearSelection；项目 notice-center 的显式清空是保险，此处由 EP 自身覆盖 |
| 编辑回显 null 覆盖 `[]`（aiConfig） | 前端深审 P2 | 证伪 | `AiConfigMaskedVo.allowedTables` 编译期 `Array<string>`（非 nullable），`?? []` 不触发 |
| link-audit 漏 `.tsx` 采集面 | 门禁深审 P1 | 不立项 | 真树 `.tsx` 文件数=0，且 `view_reachability_scan.py` 已含 `.tsx`；属未来引入时的潜在风险，非当前缺陷，记存疑 |
| e2e 断言缺基线误记 FAIL | 门禁深审 P2 | 不立项 | 脚本对扫描目标缺失返回 2（UNRUN 语义已实现），真树 baseline 存在，无当前受害者 |
| 读侧租户谓词（主审扫 sys_user） | 主审独立回码 | 已被深审命中 | 主审漏掉 get_auth_role，深审从 tenant_scope 参数横查命中并落地（见 §3） |
| 平台专属前缀 / 公共壳重库 / 匿名化字段 / SCIM 鉴权 | 主审独立回码 | 0 发现 | 22 项前缀表完整、生产代码仅 `?catalog` 一处命名空间导入、18 项 ERASURE_FIELDS 同步、SCIM Bearer 三重 fail-closed |

## 5 验证汇总

| 项 | 命令 | 结果 |
|---|---|---|
| 后端格式 | `cargo fmt --all -- --check` | 0 |
| 跨租回归用例 | `cargo test --lib integration_tests::tenant_binding_guard::test_get_auth_role_rejects_cross_tenant_user` | 1/1 PASS |
| P0 变异实证 | 移除 get_auth_role 的 tenant_allowed 判据 | 精确转红（EXIT=101），panic 打印出租户 9031 用户完整资料 + 9030 角色列表 = 跨租泄漏硬证据；还原绿 |
| 后端 clippy | `cargo clippy --lib -- -D warnings` | 见 §6 回填 |
| 文档守卫 | heading / md_table / dup / n_claim / entry_glue | 全过（338 md，无悬空/重号/粘连） |

## 6 终态回填

- **落地 1 项**：P0 `get_auth_role` 授权回显补 `tenant_allowed`（sys_user_service.rs）+ 集成用例（tenant_binding_guard.rs）。深审另 6 候选 + 主审 6 方向全不立项/0 发现。
- **验证**：fmt 0、clippy 0 warning、跨租用例 1/1；变异实证精确转红且 panic 打印出租户 9031 用户资料 + 9030 角色列表（跨租泄漏硬证据），还原后绿；文档守卫 5 把（338 md）全过。
- **未跑全量**：变化面轮，全量断面 b328（第 100 轮），下一十轮全量另行安排。
- **提交**：stepby-axum → 根仓（台账 + gitlink）。vue 零改动（`0ff311d`）。提交哈希见收口记录。
