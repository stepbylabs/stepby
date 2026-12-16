# 质量批次 b559 — SSO 客户端编辑可选字段回退与各服务编辑路径 remark 数据丢失

- 日期：2026-12-17
- 起点：根 `aec31c091abe0e7e03e5695b48c838ab889df387` / 后端 `11cdcae169debd1fc0fad9be218c754c6e2d2ef7` / 前端 `205a0261c520bd30a26638cae9f01e0c5e1f3884`（三仓 clean，b558 终态）
- 性质：OIDC 客户端编辑的“未回传保留原值”契约被实现反向破坏——只改名称的 PUT 会把 HS256 重置为 RS256、pairwise 重置为 public，并清掉 sector/logo/refresh_token/remark，造成身份连续性/签名配置与数据丢失；同时多个声明“部分更新语义”的服务编辑接口漏了 remark，未传即清空既有备注。P1 正确性 + 配置不回退 + 横向一致

## 1. 扫描取证

本轮继续沿服务层编辑路径的“可选字段未传 = 保持现值”契约做全量核对，覆盖 SSO/OAuth、通知公告、岗位、消息渠道与模板、定时任务、WebHook、报表、流程定义、代码生成表，以及前端工具/组件/composables 的只读扫描：

| 扫描面 | 结果 | 判定 |
| --- | --- | --- |
| `stepby-axum/src/service/sso_service.rs::edit_client` | 注释明确“算法与 subject 类型可选更新（未回传保留原值）”，但直接把 `None` 传给 `normalize_id_token_alg` / `normalize_subject_type`，分别回落默认 `RS256` / `public`；`sector_identifier_uri` 与 `logo_uri` 的 `None` 也被清空；`grant_types` 的 `None` 走默认归一丢掉 `refresh_token`；`remark` 直接 `Set(dto.remark)` | 确认真实缺陷（P1 正确性/身份连续性：省略可选字段的编辑会静默重置签名算法、subject 类型、回调相关配置与备注） |
| `sys_notice_service::edit_notice`、`sys_post_service::edit_post`、`sys_msg_service::edit_channel/edit_template`、`sys_job_service::edit_job`、`sys_web_hook_service::edit`、`sys_oauth_service::edit_provider`、`sys_report_service::edit_report/edit_sub`、`flow_definition_service::edit_definition`、`gen_table_service::update_table` | 各方法均已对 `status`/`display_order`/`content`/`config`/`misfire` 等可选字段做“未传保留”快照，但 `remark` 仍用 `Set(dto.remark)` 无条件覆盖；只改主字段的 PUT 会清空既有备注 | 确认真实缺陷（P1/P2 数据丢失，与 b555 字典 remark、b556 看板/数据集 remark 同族；横向检索后一起修复） |
| 其余写侧 remark 命中 | `sys_config_service`、`sys_menu_service`、`sys_role_service` 等编辑路径已做 `if let Some` 保留；`sys_tenant_service` 注释明确 `remark` 是“未传即写 NULL”的显式契约；剩余 `remark: Set(dto.remark)` 均为新增 insert 路径 | 已区分，不误改 |
| 前端只读扫描 | 复核 `utils/stepby.ts`、`retryAfter.ts`、`requestError.ts`、`theme.ts`、`validate.ts`、`queryUrl.ts`、`queryUrlAuthority.ts`、`composables` 的轮询/偏好/快捷键/会话超时/未保存守卫与组件交互边界，均已是此前批次的硬化形态，未发现新的确证缺陷 | 本轮不改前端，不制造无证据改动 |

## 2. 缺陷取证

- SSO 编辑：存量客户端为 `id_token_alg="HS256"`、`subject_type="pairwise"`、`sector_identifier_uri="https://sector.example"`、`grant_types=["authorization_code","refresh_token"]`、`logo_uri="https://cdn.example/logo.png"`、`remark="keep-me"`。调用方只提交 `client_name`、`redirect_uris`、`scopes`（其余可选字段缺省）时，旧实现会把算法改回 `RS256`（且因 `dto.id_token_alg` 为 `None` 不触发生成密钥路径）、subject 改成 `public`、sector/logo/remark 清空、grant_types 退回仅 `authorization_code`——一次改名造成 RP 验签不匹配、用户 sub 漂移与 refresh_token 丢失。
- remark 编辑：例如 `NoticeEditDto { notice_id, notice_title, notice_type, remark: None, notice_content: None, status: None }`，旧实现虽保留 content/status，却把已有 `remark="keep-me"` 写成 NULL；岗位/消息渠道/模板/任务/WebHook/OAuth/报表/流程/代码生成表同形。
- 既有测试未覆盖“未传可选字段”的编辑组合，导致上述缺陷在编译与常规测试下都保持绿色。

## 3. 方案比较

| 方案 | 做法 | 结论 |
| --- | --- | --- |
| A. 只修 SSO 的算法与 subject_type | 仅把两处 `normalize_*` 改成保留旧值 | 不采用：同一编辑入口的 sector/logo/grant_types/remark 同样违反“未回传保留原值”，会留下同一契约的其余缺口 |
| B. 将 None 视为“清空”，要求调用方每次发送完整表单 | 保留 `Set(dto.xxx)`，只补文档 | 不采用：各服务注释与既有 `status`/`content` 快照已确立“部分更新未传保留、显式空串清空”，改契约会破坏既有 API 调用方并扩大数据丢失面 |
| C. 编辑入口统一快照旧值，None 保留现值、显式空串/数组清空；SSO 可选字段分别保留（采用） | 各 remark 编辑路径保存 `existing_remark` 后用 `dto.remark.or(...)`；SSO 对 `id_token_alg`/`subject_type` 未传保留原值，`sector_identifier_uri`/`logo_uri`/`grant_types` 通过 patch Option 区分未传与显式传入，显式空串仍清空 | **采用**：与 b555/b556 修复口径一致，不改变新增路径与显式更新语义，也不改 API 字段 |
| D. 把“None 一律当保持”套到所有表 | 全仓批量改所有 `Option` 写入 | 不采用：`sys_tenant_service` 有明确“remark 未传写 NULL”契约，新增 insert 路径也需要缺省值，必须逐入口按既有语义区分 |

## 4. 落地

### F1 后端主项：`src/service/sso_service.rs::edit_client`

- 载入客户端后按字段分别处理可选更新：`grant_types` 仅在显式传入时归一，未传沿用原 JSON；`logo_uri` 仅在显式传入时校验，未传沿用原值；`sector_identifier_uri` 仅在显式传入时校验，未传沿用原值（显式空串仍清空）；`id_token_alg`、`subject_type` 未传沿用原值，显式传入仍走原归一/校验；`remark` 未传保留原值，显式空串清空。
- 保持显式切 RS256 且无 RSA 私钥时的即时生成路径不变（仍由 `dto.id_token_alg.is_some()` 判定，未传不会触发密钥生成）。

### F2 后端横向项：编辑路径 remark 部分更新保护

- `flow_definition_service::edit_definition`、`gen_table_service::update_table`、`sys_msg_service::edit_channel/edit_template`、`sys_notice_service::edit_notice`、`sys_oauth_service::edit_provider`、`sys_post_service::edit_post`、`sys_report_service::edit_report/edit_sub`、`sys_job_service::edit_job`、`sys_web_hook_service::edit` 均在 `into()`/移动前快照 `existing_remark`，改为 `dto.remark.or(existing_remark)`（或 `or_else`）；显式空串仍清空，新增路径仍按默认写入。
- 顺带删除 `gen_table_service::update_table` 重复赋值的两行 `update_by`/`update_time`（原代码同一值写两遍，无行为变化）。

### F3 后端回归测试

- `sys_notice_service::tests::edit_notice_preserves_remark_when_omitted`：真迁移库插入公告，先只改标题断言 remark/content/status 全保留，再显式空串断言清空成功。
- `sys_post_service::tests::edit_post_preserves_remark_when_omitted`：真迁移库验证岗位未传 remark/sort/status 保留，显式空串清空。
- `sso_service::tests::edit_client_preserves_omitted_optional_fields`：真迁移库构造 HS256 + pairwise + sector/logo/refresh_token/remark 客户端，只改名称后逐项断言保留，再显式空串验证 logo/sector/remark 可清空（同时覆盖 `grant_types` 未传不丢 `refresh_token`）。

## 5. 验证

| 命令 | 结果 |
| --- | --- |
| 后端新增定向测试 `cargo test --lib edit_notice_preserves_remark_when_omitted` / `edit_post_preserves_remark_when_omitted` / `edit_client_preserves_omitted_optional_fields` | 3 项均 1 passed、0 failed（逐项 EXIT=0） |
| 后端受影响模块测试（notice/post/sso/msg/job/web_hook/oauth/report/flow_definition） | 合计 166 passed、0 failed（notice 11、post 5、sso 30、msg 27、job 12、web_hook 28、oauth 18、report 34、flow 1） |
| 后端 `cargo fmt -- --check` | FMT_EXIT=0 |
| 后端 `cargo clippy --all-targets -- -D warnings` | CLIPPY_EXIT=0，零 warning（`Finished dev profile ... in 1m 48s`） |
| 后端完整集成套件 | 按每十轮全量约定本轮未跑；本机 Redis 6379 未启动，完整 integration_tests 依赖该 fixture，沿用 b555～b558 已记边界 |
| 前端 | 本轮无代码改动；只读扫描范围见第 1 节，无变化面测试需跑 |

## 6. 同类横向检索

| 维度 | 检索键 | 命中与判定 |
| --- | --- | --- |
| 服务层 remark 编辑遗漏 | 检索 `am.remark = Set(dto.remark)` 与 `remark: Set(dto.remark)`（排除测试） | 编辑入口已全部改为保留旧值；剩余命中均为新增 insert 路径（notice/post/msg/job/oauth/report/dict/report_dataset/sso add、webhook add、config add 等）；菜单/角色/参数此前已按 `if let Some` 保留；租户服务明确注释 remark 未传写 NULL，保持原契约 |
| SSO 可选字段默认回退 | 核对 `edit_client` 内所有 `normalize_*` / `validate_*` 可选入参 | 7 个可选字段全部区分 None（保持）与显式传入（更新/空串清空），`consent_required`/`enabled` 原有 `normalize_flag(existing)` 保持不动 |
| 前端输入归一/竞态线 | 只读复查日期解析、错误重试、主题色、校验器、查询串权威、轮询、偏好存储、快捷键与会话超时等工具与 composable | 未发现本轮可确证的新缺陷；不新增无证据改动 |

## 7. 已知边界

- 约定不变：未传（字段缺省/`null`）保留现值，显式空串 `""` 清空 remark/logo/sector；显式传数组更新 `grant_types`，未传沿用存量 JSON。前端编辑表单始终回传完整字段，正常用户路径行为不变。
- SSO 存量客户端的 `id_token_alg`/`subject_type` 若本身已是异常脏值，未传编辑会原样保留，直到显式传入合法值才归一；未新增数据库迁移、接口字段或依赖变更。
- 完整集成套件按每十轮全量约定与本机 Redis 边界未跑；本轮只运行受影响服务模块与新增回归测试。

## 8. 提交、悬挂提交与 graphify

- 起点基线三仓 clean：根 `aec31c091abe0e7e03e5695b48c838ab889df387`、后端 `11cdcae169debd1fc0fad9be218c754c6e2d2ef7`、前端 `205a0261c520bd30a26638cae9f01e0c5e1f3884`。
- 后端代码提交 `a94998bdeddce9dacb857dda7198bbc423a145f7` `fix(backend,b559): preserve omitted edit fields and remark across services`（10 文件 +279/−23）。
- 前端本轮无代码提交，HEAD 维持 `205a0261c520bd30a26638cae9f01e0c5e1f3884`（clean）。
- 悬挂提交审计：提交后只读审计 `python scripts\dangling_audit.py` EXIT=0，三仓不可达提交维持 43 枚（根 11 / 后端 6 / 前端 26），无新增，归档引用覆盖 archived 372 枚；本轮仅后端提交无 lint-staged 备份，不新增归档，基线无需更新。
- graphify 已执行 `graphify update . *> _b559_graphify.log`（EXIT=0）：增量重提取 22/2759 个扫描文件，重建 45900 nodes / 95683 edges / 1680 communities（b558 为 45875 / 95677 / 1698）；保留 400 saved labels，242 communities 按 hub 重命名；warning 为 55 个不支持扩展跳过、2 个 `.sql` 缺 `tree_sitter_sql`；`graphify-out` 已被 ignore，不纳入提交。
- 根仓首提交 `4f32d7b9ee7947c8e47fcf39fb44a5af1feced00` `docs(b559): record SSO optional-field preservation and edit remark fixes`（本台账、`CHANGELOG.md` 与后端子模块指针；无前端指针变化）。
- 首轮文档门禁（`python scripts\run-gates.py --only doc --log _b559_docgate1.log`）：PASS 6 / FAIL 0 / UNRUN 1（docgate、dupdoc、docdeltasynth、metricsdoc、docnumsynth、docnum 均 PASS；docdelta 因根仓首提交后无未提交 md 差异而 UNRUN）；首轮 10 项可直接运行的文档手工守卫逐项 EXIT=0（`md_table_guard.py`、`doc_heading_guard.py`、`doc_entry_glue_scan.py --gate`、`doc_dup_guard.py --gate`、`md_surface.py --consistency`、`doc_baseline_check.py --gate`、`n_claim_check.py`、`doc_num_guard.py`、`n_ref_check.py --gate`、`eol_discipline.py`）。

### 收尾记录

- 收尾文档门禁（`python scripts\run-gates.py --only doc --log _b559_docgate2.log`）：**PASS 7 / FAIL 0 / UNRUN 0**（7 把合计 13s，EXIT=0；docdelta 在有未提交台账差异时真实执行并通过）。
- 收尾 11 项手工守卫逐项运行并打印 EXIT，全部 EXIT=0（`md_table_guard.py`、`doc_heading_guard.py`、`doc_entry_glue_scan.py --gate`、`doc_dup_guard.py --gate`、`md_surface.py --consistency`、`doc_delta_guard.py`、`doc_baseline_check.py --gate`、`n_claim_check.py`、`doc_num_guard.py`、`n_ref_check.py --gate`、`eol_discipline.py`）；台账定稿后终态以根仓最终文档提交为准。

## 9. 文件清单

- 修改：`stepby-axum/src/service/flow_definition_service.rs`
- 修改：`stepby-axum/src/service/gen_table_service.rs`
- 修改：`stepby-axum/src/service/sso_service.rs`
- 修改：`stepby-axum/src/service/sys_job_service.rs`
- 修改：`stepby-axum/src/service/sys_msg_service.rs`
- 修改：`stepby-axum/src/service/sys_notice_service.rs`
- 修改：`stepby-axum/src/service/sys_oauth_service.rs`
- 修改：`stepby-axum/src/service/sys_post_service.rs`
- 修改：`stepby-axum/src/service/sys_report_service.rs`
- 修改：`stepby-axum/src/service/sys_web_hook_service.rs`
- 新增：`docs/optimization/quality-batch-559-2026-12-17.md`
- 修改：`CHANGELOG.md`
- 未改：`docs/optimization/dangling-audit-baseline.json`（无新增悬挂提交）