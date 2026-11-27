# b351 质量批次台账（2026-11-27）

> 批次 prompt 同前；变化面轮（b347 全量，下一全量 b357）。

## 一、结论总览

| # | 项 | 级 | 结论 |
| --- | --- | --- | --- |
| B1 | /health 探针 DbErr 原文进响应体 | 高 | **已修**（并入 B2 族收敛：probe_webhook 等全部 `internal(&format!("…: {e}"))` 改 with_source；sanitize_detail 只脱凭据不脱 SQL，泄漏链在源头关闭） |
| B2 | `internal(&format!(…{e}…))` 族泄漏（初始 41 处，实扫 67 处） | 中 | **已修** `ServiceError::with_source`（Into<Box<dyn Error>> 兼容 anyhow）+ `From<ServiceError> for AppError` 携带 source + 全族 sweep（13 文件 40 inline + operlog 24 comma + 3 手工），根因进 tracing、通用文案进响应 |
| B3 | remark/description 零长度约束（VARCHAR 255/500 → MySQL STRICT 500） | 中 | **已修** 服务侧写入口校验 ×4（domain remark、recording create/update/import description；与 validate_domain/name-120 同款口径）+ i18n 键 |
| B4 | N+1 两处 | 低 | **已修** sso 批量吊销（find_by_pks_conn + pairs_by_clients_conn + delete_by_clients_conn 三次 IN 替代逐客户端 3 往返）；msg 批量删渠道（find_referenced_channel_codes 单查替代逐渠道 count） |
| B5 | 通知循环串行 await 响应路径化 | 低 | **证伪**（三面证据见 §二.3） |
| B6 | probe_mail detail 带 host:port（内网拓扑公开面） | 低 | **已修** detail 固定文案，host:port 进 tracing |
| F1 | getRouters 瞬时失败后 SPA 永久失路 | 高 | **已修** permission.ts catch 回滚 roles/permissions（resetRoutes 先拆路由 + roles 已填充 ⇒ 后续导航全走假门；回滚后下一次导航重新建权自愈） |
| F2 | ExcelImportDialog 取消后迟到响应照常弹窗 | 中低 | **已修** handleSuccess 判可见性：b201 刷新义务照常履行（emit 不判可见性——单次 POST 取消只脱钩 UI 不回滚服务端），"结果弹窗+关闭"只在开着时执行；AbortController 不引入（中断连接制造 UI/库失同步，比迟到刷新更糟） |
| F3 | 表单输入缺 maxlength（对齐后端 garde） | 中低 | **已修** ×4（dict dictName/dictType=100、post 表单 postCode=64、role roleName=100；postName/postCode 查询位/roleKey 已有） |
| F4 | 排序数字无上限 | 低 | **已修** ×3 `:max="9999"`（roleSort/menu orderNum/dept orderNum；9999 上限兼容存量行，避免 999 收紧误伤；后端 i32+INT 为既有边界不动） |
| F5 | pwdChrtype 跨账号残留 | 中低 | **已修** `resetPwdChrTypeForLogout()` 单一清理出口挂 clearLocalSession（b343 sidetheme 同族）+ user.test mock 更新 |
| D1 | `From<DbErr>` 缺 Custom 分支（400→500 结构缺口） | 中 | **已修** `DbErr::Custom(msg) → bad_request` 单一映射 + 测试钉死；role/menu/dept 三处显式 match 成冗余保险，新事务闭包默认安全 |

## 二、证伪记录

1. **bad_request 嵌 `{e}`（ai/config_service 6 处）**：191/195 为 SSRF 校验文案（校验消息即 UX 交付物）；323/370 为 AI 测试连接的诊断面（admin-only，报错文本是端点功能本体）——均非泄漏，保留。
2. **B5 通知循环后台化**：flow_handler `send_flow_audit` 是 fire-and-forget（内部 warn 不上抛）、待办提醒人 = 单步骤审批人（个位数）；user_handler 转办/删除循环同口径；report:1321 `run_subscription_locked` 挂在 `report_sub_due` 集群锁后台任务（非响应路径），串行投递保留逐条可归因计数。后台化的收益（毫秒级）不抵停机丢通知窗口与任务簿记账成本——保留现状。
3. **i18n 键集**：zh/en 928/928 全对齐；1750 个生产 `tr!` 引用全解析（19 条"缺失"全为测试夹具/文档假阳性）。
4. **生产码 TODO/FIXME**：双仓扫描仅命中历史注释（原 TODO 已闭环的记载），无未完成标记。

## 三、机制取证

- `ServiceError` 增 `source: Option<Box<dyn Error + Send + Sync>>`（`with_source` 走
  `Into<Box<dyn Error + Send + Sync>>`——std 错误与 anyhow 通吃）；`From<ServiceError>
  for AppError` 逐字段携带；op_recording_replay 的 429 gate 字面构造与 backup 的
  truncate 字面构造同步补 `source: e.source` 字段。
- `From<DbErr>` 的 `DbErr::Custom → 400`：本仓约定"Custom 携带业务消息"（role 台账
  注释原话）；配额标记（QUOTA_MARKER）走专用 matcher 在 From 之前 match，不受影响；
  ScimError 有独立 From（其"非唯一约束 = 500"契约不变）。
- sweep 两轮教训：inline `{e}` 与 comma `{}", e)` 两种 format 形态要分别建正则；
  修复上下文插值（`{hint}`/`{backup_id}`）时保留 format!，纯静态上下文折回字面量。

## 四、验证（真值回填）

- axum 变化面（flow/report/sso/msg/user/tenant/backup/health/error/dict/oper_log/recording）：
  **960 passed / 0 failed**；clippy --lib --tests 0 warning；fmt 干净；错误映射测试
  （from_seaorm_dberr_maps_codes / service_error_source_carries_through_app_error）绿。
- vue：vuetsc 0 / eslint 0 / prettier 0；vitest 相关面 49 例绿（user store 23 含
  clearLocalSession 清单、passwordRule、ExcelImportDialog importResult 7）。
- **悬挂处置**：vue 新增 1 枚（010c9f4，lint-staged WIP；树哈希尺 = HEAD de01662 整树
  diff 1 行缩进 prettier 格式化，语义逐字相同）→ 归档链 c29c656b → dispositions 证据 →
  基线更新；axum 零悬挂。
- 终态哈希：axum `60d6856` / vue `de01662` / 根 `c66610c`（基线回填提交另计）。

## 五、经验

- **脱敏修在构造点不是修在出口**：sanitize_detail 只能脱"已知敏感形态"（凭据），
  SQL/表名/路径类泄漏必须在 `internal(&format!("…: {e}"))` 的构造点折回通用文案——
  with_source 机制让"根因留日志、文案进响应"成为一行接线，新代码不再有借口。
- **取消语义三档**：能真取消（服务端配合）才 Abort；只脱钩 UI 时，数据变更的
  刷新义务（b201）必须与可见性解耦——否则取消制造失同步。
- **sessionStorage 镜像的模块 ref 都是会话级状态**：凡挂 cache.session 的模块级
  状态，clearLocalSession 必须有对位清理（pwdChrtype 是继 sidetheme 之后第二个）。
