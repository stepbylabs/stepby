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
- **四维度横查**：① 同一判据：全仓"删除前判引用"的预检——`delete_dept`（已修，P0-H4）、
  `delete_role`（M-1 已把 `count_by_role_id` 移入事务，`sys_role_service.rs` 内取证）、
  `delete_channel`（判模板引用，无并发建模板路径）⇒ 本类三点全绿，`remove` 是最后一个；
  ② 同一入口：`remove` 仅平台操作者可达（`ensure_platform_operator`），无租户侧副本；
  ③ ④：N/A。

### 3.5 b335 遗留回归：VO 时间显示守卫把"配置时区墙钟"误判成 UTC 裸串（全量门禁抓出）

- **触发**：全量 `cargo test --workspace --lib` 中 `common::datetime::tests::vo_display_time_fields_use_local_wallclock_not_raw_utc_string` 红，
  唯一命中是 b335 的 `sys_job_service.rs: .map(|dt| dt.format("%Y-%m-%d %H:%M:%S")`。
- **定性**：**守卫的判据字形与 b335 的正确修复重合**，不是 b335 改错。守卫（b288/b309）
  按 `.map(|t| t.format("%Y-%m-%d %H:%M:%S"))` 抓"库 UTC naive 裸转"，而 b335 的 `dt` 是
  croner 返回的 `DateTime<Tz>`（配置时区墙钟）——正确的展示来源。
- **修复（不给守卫开豁免，而是给正确来源一个类型化出口）**：`common/datetime.rs` 新增
  `format_tz_wallclock(&DateTime<Tz>) -> String`（参数类型收口：DB naive 传不进来），
  job 展示改走它；守卫的 `map_fmt_re` 保持零豁免，并新增双向合成控制
  （`create_time: …map(|t| t.format(..))` 仍抓；`format_tz_wallclock(&dt)` 不误报）。
- **为什么不是"加白名单"**：白名单会让该函数体内任何 `.format()` 都免检（未来真写成
  DB naive 也不会红）；类型化出口把"两种来源"变成编译期可区分的事实。
- **同类横查**：全仓 `DateTime<Tz>` 直接 `.format` 的其它点——`cron_compat.rs` 的测试断言、
  `is_due` 的比较（不格式化）、`validate_cron`（丢弃结果）；生产展示仅此一处。

### 3.6 分片合并并发闸在并行测试下制造假失败

- **触发**：全量 lib 中 `integration_tests::upload_chunk::test_chunk_upload_error_branches` 红——
  "缺片 complete 应 400" 实际拿到 `429 合并任务繁忙`。
- **定性**：`CHUNK_COMPLETE_PERMITS = 2` 是**生产内存保护**（`try_acquire` fail-closed 不排队，
  A2 硬上限），本身正确；cargo test 默认并行跑同文件用例，4 个用例同时 complete 就会
  挤爆 2 张许可（AGENTS ㉒ 的"并行度决定绿红"同族，但根因在**测试临界区**而非 permits 取值——
  该闸守的是内存，不能为了测试放宽）。
- **修复**：测试侧新增 `static COMPLETE_SERIAL: tokio::sync::Mutex<()>`，4 个调用 complete 的
  用例在**自己的临界区**里串行；并发幂等用例仍在临界区内同时发两枪（恰 2 张许可），
  其"同一 session 幂等"语义不受影响。生产闸容量/语义零改动。
- **验证**：`integration_tests::upload_chunk` 全绿（4 用例）；全量 `--lib` 复跑见 §5。

### 3.7 recover 门禁：b334 台账占位路径未定性（预存红）

- **触发**：`recovery_gap.py --gate --strict-docs` 报 `scripts/xxx.py`（b334 台账:35）未定性。
- **定性**：该路径是"把六把门禁本体注释成 `# python scripts/xxx.py` 仍判绿"这句立案描述的
  **占位写法**，不是真实脚本引用（与已登记的 `scripts/x.py` 同类）。
- **修复**：登记 `recovery_gap_allow.json`（verdict=判据夹具/省略号式占位，reason 说明按字面
  补文件会污染脚本采集面）；`recover` 转 PASS（未定性 1→0）。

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
4. **SSO client secret 并发轮换**（已回码，成立但未落地）：`sso_service.rs::rotate_client_secret`
   是"读行 → 生成新 hash → 整行 update"，两次并发轮换各自基于同一旧快照 ⇒ 后写者把先写者的
   新 secret 覆盖掉，**先调用方拿到的 secret 立刻失效**（用户以为轮换成功却登录不上）。
   修法（下一轮）：`update_many` 带 `client_secret_hash = previous_hash` 期望谓词 + 影响行数判定，
   0 行返回 409"已被他人轮换，请刷新"；配并发/陈旧快照用例。未在本轮落地的原因：该项属
   安全域，需与 SSO 集成用例（client 凭证校验链）同轮验证，单独改会让本轮验证断面不完整。
5. **前端深审**：本轮 8 条候选经回码 5 条失准、3 条属既有已修机制的变体（导出重入 / 双 toast /
   定时器清理），无新增可证伪缺陷；前端下一轮改走"逐页 e2e 断言 + 控制台错误采集"路线，
   不再以静态猜测为主。

## 5 验证断面（变化面轮）

- **axum**：`cargo fmt` 0；`cargo clippy --all-targets -- -D warnings` 0；
  `service::sys_config_service` 10/10、`service::sys_msg_service` 23/23、
  `service::upload_config_service` 8/8、`ai::config_service` 1/1、
  `service::sys_tenant_service` 18/18 全绿。本轮新增 6 条：真库行为用例 4
  （平台写三例 + 渠道级联一例）+ 形状锁 2（`edit_channel_*` / `tenant_remove_*`）。
- **门禁**：`cilocksynth` / `cilock` PASS（受管命令 8 条，全带 `--locked`）；
  `tenantsynth` / `tenant` PASS（起点真红 R2=1 已清，报告重跑为 8 条 R6/R8 信息级候选）；
  `dangaudit` PASS（新增 1 枚 lint-staged WIP 已按树哈希尺归档登记，24→23 枚 = 基线，
  archived 216→217）；`cicheckout×2` / `docnum×2` / `eol×2` / `docdelta` / `dupdoc` /
  `mdtable` / `heading` / `linkaudit×2` 全 PASS。
- **链路级（真 HTTP + Redis 栈）**：`integration_tests::ai_config` **8/8**
  （含 `test_ai_config_update_hot_reload`、`test_ai_config_rejects_invalid_allowed_table_without_partial_write`）、
  `integration_tests::sys_msg` **13/13**（渠道 CRUD 链、批量删除去重、重试前置解析）、
  `integration_tests::clear_fields` **3/3**（渠道 configJson 保留/显式清空）、
  `integration_tests::upload_chunk` **5/5**（加测试串行临界区后）——
  四项改动对应的真实业务链路均跑通。
- **全量 lib（libtest 判据命令原样）**：`cargo test -j 4 --workspace --lib` ⇒
  governance 24 / migration 15 / stepby-axum **2632 passed, 0 failed, 1 ignored**（371s）。
  起点两红（VO 时间守卫 + 分片 429 假失败）均已转绿，见 §3.5/§3.6。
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
  axum `5e34edc`（3 文件：`format_tz_wallclock` 类型化出口 + job 展示改道 + 分片测试串行临界区）、
  根仓 `25d7bc7`（8 文件：`ci_lockfile_guard` + 租户白名单 + 审计报告 + 台账 + CHANGELOG + gitlink）、
  根仓 `1253aa3`（4 文件：recover 占位路径定性 + 台账/CHANGELOG + 双 gitlink 前移）。
- **全门禁扫（124 把）**：起点 PASS 115 / FAIL 2 / UNRUN 7；两把 FAIL 已在本轮修复
  （§3.5 `libtest`、§3.6/§3.7 `recover`+分片假失败），7 把 UNRUN 是浏览器级套件
  （需要起服务，按 RUN-RECIPE 单独跑）。
- **终态复跑（12 把关键门禁）**：`libtest` PASS（571s，全量 lib 2632 passed）、`recover` PASS、
  `eol` PASS、`dangaudit` PASS（23 枚全在基线）、`tenant` PASS、`cilock` PASS、`cicheckout` PASS；
  `docdelta` 提交前 PASS（提交后 UNRUN 属设计内）。
- 全量前端 vitest（全门禁扫顺带跑）：**342 文件 / 3144 测试全绿**。
- 三仓 tracked 干净；门禁数 124 不变；双 gitlink = axum `5e34edc` / vue `6c114ea`。
