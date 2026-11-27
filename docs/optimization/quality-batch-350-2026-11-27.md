# b350 质量批次台账（2026-11-27）

> 批次 prompt 同 b347/b348/b349（变化面轮；b347 为全量轮，下一全量轮 b357）。
> **本轮新铁律（用户裁决）**：**有缺陷必立项**——禁止"后果轻/危害较低⇒不立项"；
> 回码核实成立即当轮分析+修复。裁决只允许两种结论："已修（file:line）"或
> "证伪不成立（附证据）"。已入 `AGENTS.md` 全局铁律 5 与会话记忆。

## 一、结论总览

| # | 项 | 级 | 结论 |
| --- | --- | --- | --- |
| B1 | flow_definition 编辑口 CAS | P1 | **已修** `flow_definition_service.rs::edit`（形状锁 `edit_uses_update_time_cas_against_publish_race`） |
| B2 | report_dataset 编辑口 CAS | P1 | **已修** `report_dataset_service.rs::edit_dataset`（形状锁 `all_read_write_sites_carry_update_time_snapshot`，覆盖 3 CAS 点） |
| B3 | delete_menu L3 级联 × nav 三写口互斥（用户点名撤销"后果轻不立项"） | P1 | **已修** `write_guard.rs::nav_cascade_key` + `sys_menu_service::delete_menu` + nav 三写口外包（形状锁 ×2） |
| B4 | board 个人看板编辑 CAS（b348 登记候选） | P2 | **已修** `sys_report_board.rs::update_by_id_and_user` + service 冲突/不存在二分 |
| C4 | alert edit 显式回写引擎列 last_fired_at/created_at | P1 | **已修** `sys_alert_service.rs::edit`（形状锁 `edit_does_not_write_back_engine_owned_columns`） |
| C5 | user_pref 读-合并-upsert lost update | P1 | **已修** `write_guard.rs::user_pref_key` 每用户分片闸（形状锁 `update_holds_the_per_user_pref_gate`） |
| C6 | webauthn 注册并发败者"报错但凭据已建成" | P2 | **已修** `webauthn_service.rs::create_passkey` 幂等判据 + `register_finish` 闸败幂等完成（形状锁） |
| C7 | ip_location async 内同步 stat ×3 | P3 | **已修** `tokio::fs::try_exists`（unused Path import 一并清） |
| F1 | TaskProgress progress 无钳制（NaN/>100） | P2 | **已修** `clampPercent` 入口单点归一（对齐 monitor/server 先例） |
| F2 | logtail row.level 运行时不可信裸 toLowerCase | P2 | **已修** loadTail 落地单点归一 |
| F3 | 合规报告饼图按显示名反查 code（同名错扇区） | P2 | **已修** 扇区数据随行携带 businessType + 回调直读；`lastBusinessTypes` 反查缓存拆除 |
| F5 | Crontab result.vue 正则落空 NaN 进日期推算 | P2 | **已修** `#/L/W` 三分支缺数字段按"未约束"降级 |
| G1 | 遗失文件死链（OPTIMIZATION_PLAN.md 等） | P3 | **已修** `docs/optimization/lost-workspace-files-2026-10-19.md` 定性登记 + 死链改指 |
| G2 | compose 注释谎称"helm 暂未转发"（b348 已接线） | P3 | **已修** `deploy/docker-compose.prod.yml` 两注释更正 |

## 二、证伪记录（机制指控不成立，附证据）

1. **C1/C2/C3/C3b + scim ×3"整行写回覆盖引擎列"（Explore-1 扫描 7 条中的 5 条）——证伪**。
   机制证据：sea-orm-macros 2.0.4 `active_model.rs:115` `impl From<Model> for ActiveModel`
   生成 `ActiveValue::Unchanged`；sea-orm 2.0.2 `entity/active_model.rs:113-117` UPDATE
   SET 子句只收 `Set` 列、`Unchanged/NotSet` 跳过。⇒ `existing.into()` + 显式 Set 的
   既有形态**本来就是部分列写**，不存在"引擎列被回写"。扫描 Agent 的机制指控失准
   （再次验证铁律：Agent 报告必须回码核实）。已按证伪回滚全部无效改写（sys_user/
   sys_tenant_domain/sys_report_sub/scim_service），只保留真实缺陷 C4（显式
   `Set(existed.last_fired_at)` 陈旧回写——显式 Set 才会写引擎列）。
2. **真判据全族重扫**：`(Set|set)((existed|existing|m|row|model|old|stored|current|saved).(last_|created_at|updated_at|sign_count|verify_status|del_flag|status|password|login_|counter)`
   全 service 生产码仅命中 C4 一处（已修）⇒ 显式陈旧回写族归零。
3. **F4 HeaderSearch allSettled 拒绝静默——证伪**：`utils/request.ts:506` 拦截器对失败
   请求已 toast（双 toast 铁律），补 UI 提示反而违规；部分成功结果由 toast 覆盖反馈。
4. **G4 ROUNDS101-102 文件头日期 2026-07-17 与仓库起始不符——证伪**：`d9b7fa1`
   （2026-10-19 工作区丢失后的根仓重建）`--follow` 实证该文件系重建幸存者，日期为
   原始撰写日期，登记于 lost-workspace-files 定性文件。

## 三、关键机制取证（留档）

- **`Model.into()` = 全 Unchanged**：单行 `.update()` 与 `update_many().set()` 都只写
  显式 Set 列；MySQL 无 RETURNING 时 sea-orm `exec_update_and_return_updated` 落
  `find_updated_model_by_id` **重查 DB**（executor/update.rs:136-178）⇒ 部分列写返回
  的 Model 三方言都是全量新鲜行，无需补重查。此结论推翻了 b348 "④主键无条件整行
  覆盖"的**机制描述**（其 CAS 增强仍有效：防的是同面写后写覆盖，不是引擎列回写）。
- **B3 闸序**：所有方一致 cascade → tree → (rbac) → 事务；nav 三写口外层全局
  `nav_cascade_key` + 内层 `nav_tree_key(tid)` 嵌套（`with_write_guard` 两层）；
  delete_menu `acquire_named_lock` 三连（cascade/tree/rbac）。无锁序环：
  cascade 恒第一，menu_tree 与 nav_tree 互不反序嵌套。
- **C6 幂等语义**：`create_passkey` 同 user+同 credential_id+同公钥 = 同一次注册的
  并发双提交 → 幂等成功（含唯一索引冲突后复核）；`register_finish` 消费闸败者按幂等
  完成返回。串行重放到不了闸（lib `delete_state` 先删会话 → RegistrationSessionExpired）。
- **形状锁判据 bug 教训**：`body[cascade_gate..].find(...)` 的起点包含自身 ⇒ 级联闸与
  树闸同索引恒假——区间搜索必须 `+1` 起步（本轮三红之一，另两红=判据自吞注释文本
  `last_fired_at: Set(`、闸序断言钉了 key 派生行序而非 acquire 行序）。

## 四、验证（真值回填）

- **axum 全量 libtest**：2705 passed / 0 failed / 1 ignored（含本轮新增形状锁 8 枚全绿）；
  report_board 族 19 passed；`cargo check --lib --tests` 0 err 0 warning。
- **vue**：vuetsc 0 / eslint 0 / prettier 0；变化面 vitest 5 文件 60 例全绿
  （TaskProgress/auditDashboardFailure/asyncApiRejection/outboundSyncGate/useCron）。
- **门禁**：docnum PASS（21/29/17/67 对账无漂移）；全电池 117 PASS / 0 FAIL / 10 UNRUN。
- 终态哈希：axum `404dff2` / vue `ddaf296` / 根 `46e631f`（基线回填提交另计）。

## 五、门禁全电池（提交前后合并回填）

**127 把：PASS 117 / FAIL 0 / UNRUN 10（1557s，日志 `C:\Users\Jeff\AppData\Local\Temp\stepby-gates.log`）**。
UNRUN 均为环境缺位/设计内：docdelta（提交后跑=UNRUN 属设计内）、actsynth/actgate、
perfthrottle、backendlog、operlog、endpcov、clickfail、helmmatrix（docker 缺位）、nginx。
悬挂处置：vue 新增 1 枚（3589272，lint-staged WIP，树哈希尺 = HEAD ddaf296 整树 diff 空）
→ 归档链 a94be500（父 4cd5cef）→ dispositions 证据 → 基线更新；axum 零悬挂。
- 终态哈希：axum `404dff2` / vue `ddaf296` / 根 `46e631f`（基线回填提交另计）。

## 六、经验

- **Agent 扫描的机制指控必须拆到库源码层核实**：本轮 7 条后端候选中 5 条的"整行覆盖"
  机制在 sea-orm 源码层证伪（Unchanged 语义）——判据（grep 形状）对、机制解释错，
  照单全收会引入无语义的伪修复。
- **形状锁判据三忌**（本轮三红全是判据自己的坑）：区间搜索从命中点起步（含自身）、
  断言钉到 key 派生行而非 acquire 行、判据文本自吞生产注释的字面。
- **"后果轻"不是裁决词**（用户本轮裁决）：b348 的 delete_menu L3 悬空窗口由本轮 B3
  以全局闸结构化闭环——登记列表里不再存在"不修"项。
