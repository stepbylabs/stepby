# 质量优化台账 b336（2026-11-25，第 109 轮变化面）

## 1 起点与基线

- 起点：根仓 `dc238e5` / axum `ddd0df5` / vue `6c114ea`（b335 终态，三仓均已提交）。
- 门禁数 **124**（`run-gates.py --count` 实测；本轮无增删）。
- 本轮性质：**全代码面扫描 → 深审裁决 → 落地 4 项**（平台配置写入 / 渠道改码级联 /
  租户删除事务内复检 / CI 依赖锁门禁采集面）。变化面轮，按"每十轮全量"不跑全量
  （全量断面 b328 第 100 轮；下一轮全量为 b337）。

## 2 深审采集面与"报告必须回码"的方法论

三路并行：**后端并发/事务（AR）**、**前端交互/状态（AQ）**、**门禁采集面（AS）**，
再由主审逐条回码核实。本轮实测 agent 报告 **5 处失准**，全部在动工前被拦下：

| 报告断言 | 回码事实 | 处置 |
| --- | --- | --- |
| OSS `delete_objects` 先删 DB 再删 S3 | 全仓无 `delete_objects`/`delete_object`（存储删除走其它命名），断言不成立 | 丢弃 |
| 用户单条删除逐条发 N 个请求 | `handleDelete` 传 `[row.userId]` 数组、`delUser(ids)` 一次批量 | 丢弃 |
| 菜单只渲染三级，四级成"假入口" | `SidebarItem.vue` 自递归渲染 `item.children`，任意深度可达 | 丢弃 |
| 一次性口令对话框 Esc 关闭丢明文 | 无该组件（全仓 grep 无 `OneTimeSecret`） | 丢弃 |
| `flow/designer` 对数组调 `.split()` 会崩 | 该文件无 `.split(` 调用 | 丢弃 |

**结论（沿用 b321/b324 教训并加一条）**：agent 报告只能当"候选清单"，每条必须落成
`file:line + 代码片段` 才能进裁决；本轮 5 处失准全部属于"机制/路径凭印象"，若不回码
会直接改错文件。此表同时作为下一轮深审的输入质量基线。

## 3 逐项落地与四维度横查

### 3.1 平台配置写入三缺陷：越租界写 / 静默空写 / 多键非原子

- **命中点**：`stepby-axum/src/service/sys_config_service.rs::set_platform_value`（唯一内部写通道），
  调用方 `ai/config_service.rs`（六键）与 `service/upload_config_service.rs`（七键）。
- **缺陷（回码坐实）**：
  1. SQL 为 `UPDATE sys_config SET config_value=? WHERE config_key=?`——**没有租户谓词**。
     `sys_config` 的唯一域是 `(tenant_id, config_key)`（迁移 `m20260925_000004`），
     同名键在不同租户各有一行是合法形态；平台改一次默认值会把租户覆盖值一起覆盖。
     当前三个调用方服务的都是 `platform_only` 键（AI/OSS 管理页 handler 内 `tenant_id==0` 门控），
     所以**今天**未爆，但这条通道的语义是"写平台值"，缺谓词属结构性缺陷。
  2. `UPDATE` 影响 0 行时返回 `Ok(())`——键无种子行（被删过 / 代码新加键）时是"保存成功但没保存"。
  3. AI 六键、上传七键**逐条写**：中途失败留下半应用配置（`enabled=true` 而 `base_url` 空）。
- **修复**：
  - 新增 `set_platform_values(&[(key, value)])`：**值域/退役闸先对全部键跑一遍**，再开
    一个事务，逐键 upsert（`ON CONFLICT (tenant_id, config_key) DO UPDATE`，SeaORM 生成三方言）。
  - 新增行的治理列取 fail-closed 缺省：`scope=platform_only` / `tenant_editable='0'` /
    `visible_to_tenant='0'`——"补建一行"不得让租户看见或可改。
  - `set_platform_value` 变成单键薄壳；AI/OSS 的 `update()` 改为一次批量调用；
    两处只为旧用法存在的 `write_key` 一并删除（不留死代码）。
- **验证**：`platform_write_touches_only_tenant_zero_row`（平台行改、租户同名行原样）、
  `platform_write_upserts_missing_row_with_fail_closed_scope`（缺行补建 + 二次写不重复 +
  治理列 fail-closed）、`platform_batch_rejects_before_any_write`（第二键非法时第一键零落库）。
- **四维度横查**：① 同一判据：全仓 `UPDATE sys_config` 生产代码副本（`initialize/schema.rs`
  的 remark 回填、`initialize/tenant.rs` 的治理列下发）语义都是"对全部租户同名行生效"，
  属迁移/治理元数据，不是单键值写入，判定不同载体不误伤；② 同一入口：AI/OSS 两个调用方
  全部改走批量入口，`switch_backend` 走单键壳（同一实现）；③ 同一渲染分支：N/A；
  ④ 共享工具调用方：`set_platform_value` 调用方 4 处全列（ai×1 / upload×2 / upload switch×1），
  批量入口 2 处（ai update / upload update）。

### 3.2 消息渠道改码不级联模板 → 通知静默断链

- **命中点**：`stepby-axum/src/service/sys_msg_service.rs::edit_channel`。
- **缺陷**：`sys_msg_template.channel_code` 是按**编码字符串**引用渠道的；渠道管理页的
  编码字段可编辑（且 `onChannelTypeChange` 会把编码同步成类型名），改名后模板仍指旧码。
  发送链路 `validate_channel_exists` 按码查渠道 ⇒ `error.msg.channel_not_found`，
  表现是"模板看着正常、通知一条也发不出去"，管理端无任何提示。
- **修复**：`edit_channel` 的渠道行更新与模板改码放进**同一事务**；新增
  `cascade_template_channel_code(conn, tenant_id, old, new, operator)`：
  只改**同租户**的旧码模板（跨租户同名编码是各自的数据），并写 `update_by/update_time`。
  判据取 `into()` 之前的 `old_code` 快照，编码未变不触发写。
- **验证**：`channel_code_rename_cascades_same_tenant_templates_only`（真库三行：本租户旧码改、
  他租户同码不动、本租户其它码不动）；形状锁
  `edit_channel_cascades_code_inside_one_transaction`（事务包裹 + `old_code` 快照 + 仅改码时触发）。
- **四维度横查**：① 同一判据：`channel_code` 引用方全仓枚举——`sys_msg_template`（改）、
  `sys_msg_send_log.channel_code`（历史留痕，**不得**改）、告警规则用
  `notify_channel_id`/`notify_template_id`（ID 引用，自动跟随）、流程通知用 `template_code`
  （不涉渠道码）；② 同一入口：新增/编辑模板都走 `validate_channel_exists`，与级联同一判据；
  ③ 同一渲染分支：渠道页编码字段与"类型变化同步编码"是触发面，级联后端兜住；
  ④ 共享工具调用方：`cascade_template_channel_code` 仅 `edit_channel` 一处调用（唯一改码入口）。

### 3.3 CI 依赖锁门禁两处采集面漏洞

- **命中点**：`scripts/ci_lockfile_guard.py::scan_workflow`。
- **缺陷**：① 只认 `run: cargo …` 与缩进裸 `cargo …`，`run: cd stepby-axum && cargo clippy`
  整行逃出采集面；② `--locked` 按**整行**判定，`cargo fetch --locked && cargo build`
  的第二条裸跑被第一处 `--locked` 掩护。
- **修复**：改为「`run:` 行内 + `run: |` 块内」统一采集，按 `&&`/`||`/`;` 切段**逐条命令**
  判 `--locked`；注释行与 `echo …` 仍不算命令（与 b335 的 echo 口径一致）。
- **验证**：selftest 新增三条立案原形（行内前置命令 / 链式命令第二条 / 块内裸命令）
  与一条反向控制（块内 echo、注释、install、+nightly 不得误报）；真树采集面 8 条受管命令全绿。
- **四维度横查**：① 同一判据：`.github/workflows/*.yml` 全量复核，非 `run: cargo` 形态的
  `cargo` 文本只剩注释与 echo（逐行确认）；② 同一入口：selftest 与本体共用 `scan_workflow`
  单一实现；③ 同一渲染分支：N/A；④ 共享工具调用方：`run-gates.py` 的 `cilock`/`cilocksynth`
  两把门禁同源。

### 3.4 租户删除的用户数复检移入事务

- **命中点**：`stepby-axum/src/service/sys_tenant_service.rs::remove`。
- **缺陷**：`count_users_for_tenant` 在事务**外**执行；"预检 0 人"与"提交软删"之间并发建号，
  租户被删而用户仍是活跃行（登录被租户停用态挡住、数据成孤儿、无归因）。同类点
  `delete_dept` 早已把子部门/用户校验移入事务（P0-H4），本处是漏网的孪生副本。
- **修复**：事务错误类型改 `ServiceError`，在事务内**第一条语句**复检本租户活跃用户数，
  >0 直接 400（复用 `error.tenant.has_users` 文案与事务外预检同码）。
- **验证**：形状锁 `tenant_remove_rechecks_users_inside_transaction_before_soft_delete`
  （事务错误类型 + `count(txn)` + 排在软删之前 + 同一文案）。
- **四维度横查**：① 同一判据：全仓"删除前判引用"的事务外预检——`delete_dept`（已修）、
  `delete_channel`（判模板引用，无并发建模板路径）、`delete_role`（判用户绑定，下一轮挂账复核）；
  ② 同一入口：`remove` 仅平台操作者可达（`ensure_platform_operator`），无租户侧副本；
  ③ ④：N/A。

## 4 挂账（有意留到下一轮，附翻案/落地条件）

1. **定时任务启停与调度器同步的并发窗口**（`sys_job_service::change_status/edit_job`）：
   旧状态在事务外读、调度器动作在提交后按旧状态分支。两个并发启停可能让"DB 已停用、
   调度器仍注册"。现状兜底：调度器 DB 为 source of truth，失败只 WARN，重启自愈。
   落地条件：用 `write_guard` 按 `job_id` 分片串行化"读旧态 → 更新 → 同步调度器"，并加
   并发用例；与 b129 的写闸范式同源，需一轮完整编译+并发测试窗口。
2. **报告看板保存 vs 数据集删除**（agent 报告，已回码：**不成立**）：`sys_report_board` 只有
   `config` 自由 JSON 列，服务层无 `dataset` 字段/无跨表写，不存在"保存覆盖"路径；
   卡片引用数据集是软引用（无外键语义），与本轮各缺陷不同类。若日后要做引用完整性，
   应作为新能力（删除前提示 + 断链占位），不是缺陷修复。
3. **`delete_role` 的用户绑定预检**（已回码复核，闭合）：`delete_role` 在 M-1 修复里
   已把 `count_by_role_id` 移入事务（`sys_role_service.rs` 事务内 `count_by_role_id_conn`），
   与 `delete_dept` 同范式；本轮 `remove` 是第三个落队者，修完该类**三点全绿**，无剩余副本。
4. **SSO client secret 轮换 CAS**（agent 报告，未回码）：需先读 `sso_service` 写路径。
5. **前端深审**：本轮 8 条候选经回码 5 条失准、3 条属既有已修机制的变体（导出重入 / 双 toast /
   定时器清理），无新增可证伪缺陷；前端下一轮改走"逐页 e2e 断言 + 控制台错误采集"路线，
   不再以静态猜测为主。

## 5 验证断面（变化面轮）

- **axum**：`cargo fmt` 0；`cargo clippy --all-targets -- -D warnings` 0；
  `service::sys_config_service` 10/10、`service::sys_msg_service` 23/23、
  `service::upload_config_service` 8/8、`ai::config_service` 1/1、
  `service::sys_tenant_service` 18/18 全绿（4 个新用例均跑在真库 `migrated_db` 上）。
- **门禁**：`cilocksynth` / `cilock` PASS（受管命令 8 条，全带 `--locked`）；
  `tenantsynth` / `tenant` PASS（起点真红 R2=1 已清，报告重跑为 8 条 R6/R8 信息级候选）；
  `dangaudit` PASS（新增 1 枚 lint-staged WIP 已按树哈希尺归档登记，24→23 枚 = 基线，
  archived 216→217）；`cicheckout×2` / `docnum×2` / `eol×2` / `docdelta` / `dupdoc` /
  `mdtable` / `heading` / `linkaudit×2` 全 PASS。
- **链路级（真 HTTP + Redis 栈）**：`integration_tests::ai_config` **8/8**
  （含 `test_ai_config_update_hot_reload`、`test_ai_config_rejects_invalid_allowed_table_without_partial_write`）、
  `integration_tests::sys_msg` **13/13**（渠道 CRUD 链、批量删除去重、重试前置解析）、
  `integration_tests::clear_fields` **3/3**（渠道 configJson 保留/显式清空）——
  三项改动对应的真实业务链路均跑通。
- **vue**：本轮无前端代码改动（b335 的 15/15 守卫与 vue-tsc/eslint 已在上一提交验证）。
- 未跑全量（变化面轮纪律；b337 为第 110 轮全量断面）。

## 5.1 起点真红与处置（本轮实证）

| 门禁 | 起点形状 | 处置 |
| --- | --- | --- |
| `tenant` | `sys_config_service.rs::hardcoded0` 基线 0 → 当前 1（R2 medium） | 回码确认 `upsert_platform_row` 的 `Set(0)` 是**平台写入通道语义**（键全部 platform_only + handler `tenant_id==0` 门控），登记 `tenant-audit-allow.json` 的 `writes` 并写明三条事实；重跑 `--full` 报告 |
| `dangaudit` | vue 新增 1 枚不可达 `fae9a1a`（b335 提交的 lint-staged 备份） | `tree(fae9a1a) == tree(HEAD) = 7c141df`、`git diff` 0 文件 ⇒ 无独有内容；以旧归档 tip 与本枚为父生成归档包装 `6fbcad2`，`refs/archive/lint-staged-backups` 前移，dispositions 登记完整 40 位 sha + 证据，`--update-baseline` |

## 6 悬挂提交与提交

- 起点（b335 收口后）：三仓 tracked 干净；根仓/axum 无 stash。
- 本轮新增悬挂 1 枚（vue lint-staged 备份 `fae9a1a`）：按上表归档 + 登记，终态 23 枚全在基线、`red=[]`。
- 提交序：axum 先行（四项后端）→ 根仓（CI 门禁 + 白名单 + 报告 + 台账 + CHANGELOG + gitlink）。

## 7 终态（回填）

- axum `0f76fac`（5 文件：平台配置批量写 / 渠道级联 / 租户复检 / AI+OSS 调用方 / 三组测试）、
  根仓 `25d7bc7`（8 文件：`ci_lockfile_guard` + 租户白名单 + 审计报告 + 台账 + CHANGELOG + gitlink）。
- 提交后复跑：`eolcheck` PASS、`dangaudit` PASS（23 枚全在基线）、`tenant` PASS、`cilock` PASS；
  `docdelta` UNRUN 属设计内（提交后无未提交 .md 差异）。
- 三仓 tracked 干净；门禁数 124 不变。
