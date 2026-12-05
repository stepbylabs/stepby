# 质量批次 b475：可空 del_flag 三值逻辑横向收口 + 备份产物状态三态 + 租户启停 CAS + 前后端可观测性

**日期**：2026-12-05
**起点**：b474 已提交（三仓干净）。基线 b415 全量 libtest 3164 passed 绿。

---

## 1. 本轮立项方式

沿 b473/b474 工作流：

1. 逐条回码核实审计结论（审计一律当假设）；
2. 按「真缺陷 / 判据缺口 / 体验缺陷」分档修复，每项修后立即横向检索同类（双端）；
3. 变化面测试（本轮不做全量，按「每十轮一次全量」纪律；下次全量 b480）；
4. 门禁逐把复核 + 文档更新 + 每项独立 commit（**不推送**）。

本轮后端立项 3 P1 + 6 P2/疑似，前端 3 P1 + 4 P2 + 2 疑似；横向收口 5 张可空 `del_flag` 表。

---

## 2. 后端

### 2.1 P1-1：备份 metadata 折 0 误删完整备份（`sys_backup_service::create_backup`）

**病根**：spawn_blocking 读产物 metadata 的结果 `Ok(Ok(m)) => m.len()`、`_ => 0` 把"读失败"折成
`file_size = 0`，而下游 `Ok(()) if file_size <= 0` 分支把 0 当成"空产物" ⇒ 状态落 `failed` +
`remove_partial_backup`。一次 stat 失败就删掉一份子进程退出码 0 写出的完整备份。

**修法**：三态枚举

```rust
#[derive(PartialEq)]
enum ProductSize { Measured(i64), Unknown(String) }
```

- 空产物判据收窄为 `collected_size == ProductSize::Measured(0)`；
- metadata 未知（`Unknown`）→ 状态 `failed` + `error_msg = "stat_unknown: {why}"`，**保留产物**；
- 加密钩子条件 `(Ok(()), Measured(v)) if v > 0`（未知不加密）；
- 清理唯一出口加 `let keep_unknown_product = matches!(.., Unknown(_)); if status=="failed" && !keep_unknown_product`。

形状锁 `partial_backup_cleanup_is_single_sourced_at_failed_status` 补两条结构断言
（`!keep_unknown_product` 与 `ProductSize::Measured(0)`）。

**回归**：`test_backup_restore_rolls_back_and_rejects_broken_dump` 曾 FAILED（500 vs 200）——回码发现
是本轮初版把**成功分支 `Ok(())` 误写成失败分支**（吞掉所有成功路径）。修正为显式三分支
（空产物 / 未知 / 成功 / 子进程失败）后 `cargo test --lib backup` **35 passed**（含 `test_backup_chain`）。

### 2.2 P1-2：租户启停无 CAS（`sys_tenant_service::change_status`）

**病根**：读旧快照 → 无条件写新状态 → 按意图吊销/踢线。两个并发请求（A 停用、B 启用）各自基于
同一旧快照，DB 写序与"吊销 PAT + 踢线"动作序可相反，终态出现"界面显示启用但 PAT 全吊销、会话全踢"。

**修法**：`repository/sys_tenant::cas_update_status`
（`update_many` + `filter(TenantId, Status.eq(from), DelFlag)` + `rows_affected==1` 判胜）+
`change_status` 落败重读裁决（同态幂等 Ok / 异态 409 `error.tenant.status_conflict`）。
PAT 吊销仍在该分支的事务内（形状锁 `tenant_write_paths_keep_credential_and_grant_changes_inside_the_transaction` 保持满足）。

**测试**：`cas_tenant_status_only_wins_from_expected_state`（真库插 9101/9102，断言陈旧快照落败 /
匹配成功 / 同跃迁二次落败 / 软删行不命中）+ 形状锁 `tenant_change_status_gates_side_effects_behind_cas`。
`cargo test --lib tenant` **260 passed**。

### 2.3 疑似-9（升级为真缺陷）：`sys_dept.del_flag` 三值逻辑

**证据链**：`m20250711_000001_init.rs:997` 建表的 `del_flag` 为 `.char().default("0")`（无 NOT NULL）
→ NULL 存活行真实存在（同 sys_user/sys_role，recycle_service 已有 NULL 夹具先例）
→ `DelFlag.eq("0")` 漏掉 NULL 存活部门。

**修法**：`sys_dept_service` 5 处（delete 子部门计数、list_depts、list_exclude、`update_children_ancestors_conn` 两方言）
+ `repository/sys_dept` 6 处（4 个 ORM 读点 + 递归 CTE 两支裸 SQL）→ `del_flag_alive_condition` /
`(del_flag IS NULL OR del_flag = '0')`。

**测试**：`dept_delete_counts_null_del_flag_children_as_alive`（真库对账 count==1）+ 形状锁
`dept_del_flag_reads_are_null_safe`（repo `DelFlag.eq("0")` 计数 0、递归 CTE `del_flag IS NULL` 计数 4、service >= 2）。
`cargo test --lib dept` **27 passed**（形状锁初版把计数写成 `(del_flag IS NULL OR del_flag = '0')` 精确串 4，
实测递归臂带 `d.` 前缀只匹配锚点 2 → 改用 `del_flag IS NULL` 计数 4）。

### 2.4 P1-3 / P2-4：在线会话 SCAN 触顶 + 幽灵过滤失败静默（`monitor_online_handler`）

- 提常量 `ONLINE_SCAN_CAP = 5000`；`scan(online:*)` 命中上限打 WARN（对齐 dashboard b474 先例）。
- `scan(user_sessions:*)` 原 `unwrap_or_default()` 把故障折成空集 → 改为 match + WARN（降级保留全部会话）。

`cargo test --lib monitor_online` **6 passed**。

### 2.5 P2-5：归档超限 fail-closed 提示 i18n（`sys_oper_log_service`）

硬编码中文串 → `error.oper_log.archive_overflow`（zh/en 成对），文案含可操作出口（缩窗口 / 外部归档）。

### 2.6 P2-6：WebHook 加载启用回调失败无指标（`sys_web_hook_service`）

`dispatch_event` / `emit` 两路 `find_all_enabled` 失败原仅 WARN → 补记
`outbound{component="webhook",outcome="rejected"}`（未出网口径与客户端不可用一致），"根本没派发"与"没触发"从此可区分。

### 2.7 P2-7：恢复后缓存清理失败静默跳过（`sys_backup_handler::clear_business_caches`）

SCAN/DEL 单次失败原 `continue` 跳过 → 改 `retry_async(CACHE_CLEAR_RETRY{3, 200ms})`，仍失败 ERROR 点名 pattern
与人工出口（`tenant:code:*` / `tenant:host:*` 残留会把请求路由到错误租户）。

### 2.8 疑似-10：系统随机源失败升级为 panic（`sys_pat_service`）

三处 `StdRng::try_from_rng(&mut SysRng).expect("OS RNG seed failed")`（PAT 明文、AK、SK）→ 返回
`ServiceError::internal(error.common.secure_random_failed)`（zh/en）。生成函数改签名 `-> Result<String, ServiceError>`，
三调用点 `?` 透传，两测试改 `.expect()`。生产码 `OS RNG seed failed` 计数归 0（仅 integration 夹具保留）。

### 2.9 疑似-11：匿名化影响面计数读取失败折 0（`user_erasure_service`）

三个计数（PAT / SSO 绑定 / 在线会话）原读取失败 `warn` 后折 0 → 改返回 `(u64, bool)`，`collect_counts`
返回第 4 元 `counts_incomplete`（任一失败即 true）。`UserErasureReport` 新增 `counts_incomplete`，
`export_ts` 重导 → 前端确认框在 `countsIncomplete` 时追加 `user.erasure.countsIncomplete`（zh/en）明示"计数可能被低估"。
`cargo test --lib user_erasure` **9 passed**。

### 2.10 横向收口：可空 `del_flag` 五表（sys_post / sys_job / sys_dict_type / sys_dict_data / sys_menu）

**调研结论**（只读 agent 核实建表 DDL + 实体 + 全部写点）：

| 表 | 建表 del_flag | 实体 | 结论 |
|---|---|---|---|
| sys_post | `.char().default("0")` 无 NOT NULL | Option | 可空，需修 |
| sys_job | 同上 | Option | 可空，需修 |
| sys_dict_type | 同上 | Option | 可空，需修 |
| sys_dict_data | 同上 | Option | 可空，需修 |
| sys_menu | 同上 | Option | 可空，需修（最高危） |
| sys_user_credential | `.string_len(1).not_null()` | Option | 非可空，不修 |
| sys_data_rule | `.char_len(1).not_null()` | Option | 非可空，不修 |
| tenant 系 4 表 | DDL `VARCHAR(1) NOT NULL DEFAULT '0'` | Option | 非可空，b326 裁决成立 |

写侧全仓无 `del_flag = Set(None)`；运行态唯一 NULL 来源是外部/存量数据（b318 型）。

**修法**：

- `repository/sys_post.rs`（7 处）、`sys_job.rs`（6 处）、`sys_dict_type.rs`（6 处）、
  `sys_dict_data.rs`（7 处）、`sys_menu.rs`（6 处 ORM）+ `find_by_user_id` 两支裸 SQL
  → `del_flag_alive_condition` / `(m.del_flag IS NULL OR m.del_flag = '0')`。
- `service/sys_menu_service.rs`（4 处）、`initialize/menu.rs`（1 处）、
  `service/sys_job_service.rs::cas_job_status` 的 CAS filter（NULL 存活任务 CAS 恒落败 → 启停不了）、
  `service/sys_tenant_service.rs` 的 MenuColumn（3 处，L235/247/3375）。

**后果（修复前）**：NULL 存活岗位/任务/字典/菜单从列表与解析中整类消失；任务不被调度器注册（静默停摆）；
字典下拉空白；菜单从路由树与 perms 集消失（按钮 403）；同 code/name 查重漏判（撞唯一索引 500 而非 400）。

**测试**：`post_null_del_flag_is_treated_as_alive`（真库插 NULL/'2' 两行，断言列表/点查/`active_id_tenant_pairs`
均含 NULL 行且排除 '2'）+ 形状锁 `nullable_del_flag_tables_use_shared_null_safe_predicate`
（六文件 `DelFlag.eq("0")` 计 0 + menu 裸 SQL `m.del_flag IS NULL` 计 2）。`cargo test --lib sys_post` **7 passed**。

`cargo test --lib menu` 61 / `sys_job` 29 / `dict` 40 / `tenant` 260 全绿。

---

## 3. 前端

### 3.1 P1-2：日期筛选只刷统计不刷列表（`views/monitor/frontendError/index.vue`）

**病根**：只有 `watch(dateRange, loadStats)`——改日期后**列表不刷新**（只有统计变了），同屏上下两半口径分裂。
EP 的 `el-date-picker` **没有 `change` 事件**（类型定义只有 `update:modelValue`，写 `@change` 会 vue-tsc TS2353），
这正是原实现只能靠 watch 兜统计的成因。

**修法**：`el-date-picker` 补 `@update:model-value="handleQueryAll"`（列表+统计同刷），删除只做统计的
`watch(dateRange)` 避免双取数。接线锁 `statsWindow.test.ts`：日期联动判据从"有 watch"改为"date-picker 绑
`@update:model-value="handleQueryAll"` + 不得残留 watch"，配两条变异（删 @update / 加回 watch）。

### 3.2 P1-3：HTTP 错误分支丢弃用户可见文案（`utils/request.ts`）

**病根**：400/403/409/422/500/404/429/503 与兜底分支 `reject(原始 error)`——保留 `response` 等结构化字段是对的，
但 `error.message` 仍是 axios 英文原文。组件层（手写 `err.message`、`useWidgetLoad` 失败原因、各页 catch）读到的
是英文 axios 文本，与 errorHub 聚合弹窗里已说清楚的中文文案形成两套口径。

**修法**：新增 `withVisibleMessage(error, message)` 回写 `error.message`（仅改文本，结构化字段不动），
各分支 reject 时传入已解析的用户可见文案（后端 msg 优先 / 映射码兜底）。兜底分支同样回写翻译后的 `message`。

### 3.3 P2-1：命令执行作废误报失败（`composables/useCommandRun.ts`）

**病根**：`guard.invalidate()` 后 `runAndWatchInner` 返回 `{started:true, outcome:'error'}` → 外层
`if (result.started && result.outcome) notifyOutcome` 弹一条"执行出错"通知。用户切页/关工作台不是任务失败。

**修法**：作废分支返回 `{started:true}`（无 outcome），不触发 notify。测试改为断言 `outcome` 为 `undefined`。

### 3.4 P2-3：主题色函数不自设防（`utils/theme.ts`）

`handleThemeStyle` 是 public 出口，原直传 `theme` 进 `getLightColor`——3 位简写/脏值会按两位切分组出 NaN，
`--el-color-primary-light-*` 整族变 `#NaNNaNNaN`。内部再走 `normalizeThemeColor`。测试补"3 位简写展开 +
脏值回落默认 + 两态色阶永不含 NaN"。

### 3.5 P2-4：删除后选择集残留（`views/monitor/job/index.vue` + `job/log.vue`）

手写页不经 `useCrudTable` 的通用 `handleDelete`（那里已清选择集）。两页删除成功后显式清 `ids`/`single`/`multiple`，
避免"批量删除"带已删 ID 保持可用（再点即 404）。

### 3.6 疑似：代码生成重置依赖排序副作用（`views/tool/gen/index.vue`）

`resetQuery` 只靠 `genRef.sort(...)`，而 sort 仅在排序**真的变化时**才 emit sort-change（进而 getList）；
本就在默认排序下点「重置」时不 emit ⇒ 筛选框清空而列表不刷新。改为"排序未变化时显式 getList()"（避免双请求）。

### 3.7 疑似：健康页进度条越界值（`views/monitor/health/index.vue`）

`memUsage` / 磁盘 `usage` 直接进 `el-progress`。新增 `clampPercent`（`Number` + `isFinite` + `[0,100]` + 四舍五入）。

---

## 4. 判定误报（不修，落账）

| 条目 | 判定 | 理由 |
|---|---|---|
| 生成器 `utils/generator/{js,html}.js` 中文字面量 | 误报 | 是**生成给用户下载的代码模板内容**（非应用 UI）；i18n 化会让生成的 .vue 混入当前界面语言 key，不适用 |
| `role/index.vue` 的 `handleStatusChange` 取消/失败回滚 | 误报 | 已用 `useRowActionGuard` 三出口（被挡/取消/失败）全回滚，`if (!executed)` 语义正确 |

---

## 5. 同类横向检索四维表

| 维度 | 检索范围 | 结论 |
|---|---|---|
| 可空 del_flag 读点 | 21 个 `Option<String>` 实体 × del_flag | sys_user/sys_role/SCIM/dashboard/global_search（b326 已收口）+ dept（本轮）+ post/job/dict_type/dict_data/menu（本轮）；tenant 系与 credential/data_rule 非可空不修 |
| metadata 折 0 族 | spawn_blocking metadata | 仅 `sys_backup_service::create_backup`（本轮修）；`process_backup_tmp_candidate` 已是三态、restore 侧带根因，不动 |
| SCAN 触顶/失败静默 | `store.scan(..)` 截断版调用点 | dashboard b474 已修；monitor_online（本轮）；其余截断版均为列表展示且已有日志 |
| RNG expect | `try_from_rng(..).expect` | 生产码 3 处（sys_pat，本轮清 0）；integration 夹具 1 处保留 |
| HTTP 错误 reject 原文 | `request.ts` 各状态分支 | 全部 9 个分支 + 兜底统一回写 `withVisibleMessage` |

---

## 6. 变化面测试

| 面 | 命令 | 结果 |
|---|---|---|
| Rust 格式 | `cargo fmt --check` | 0 差异 |
| Rust lint | `cargo clippy --lib --all-targets` | 0 告警 |
| i18n 三锁 | `cargo test --lib i18n` | 27 passed |
| 备份族 | `cargo test --lib backup` | 35 passed |
| 租户族 | `cargo test --lib tenant` | 260 passed |
| dept 族 | `cargo test --lib dept` | 27 passed |
| online 族 | `cargo test --lib monitor_online` | 6 passed |
| menu/job/dict/post | `cargo test --lib {menu,sys_job,dict,sys_post}` | 61/29/40/7 passed |
| erasure 族 | `cargo test --lib user_erasure` | 9 passed |
| 前端类型 | `vue-tsc --noEmit` | 0 错误 |
| 前端格式 | `prettier --check`（变化文件） | 已 --write 修正 3 文件 |
| 前端单测 | `vitest run`（变化面 5 文件） | 48 passed + statsWindow 16 passed |

按「每十轮一次全量」纪律，本轮不做全量；**下次全量 b480**。

---

## 7. 门禁

| 门禁 | 结果 |
|---|---|
| ts_export_audit | 声明 89 = 实出 89 = 库内 89，正文逐字相同 ✅ |
| link-audit（verify/link-audit.mjs） | ✅ |
| tenant-audit `--full --gate` | PASS（基线 0 → 当前 0，扫 617 文件 / 候选 8 条）✅ |
| md_table_guard | 483 文件全部表格列数一致 ✅ |
| doc_num_guard | 手册数字与代码事实一致 ✅ |
| doc_heading_guard | 无重号、无悬空引用 ✅ |
| n_claim_check | 每条「N 项未开工」均未被证伪 ✅ |
| n_ref_check | 引用侧全部有载体（0 未在册）✅ |

---

## 8. 结论与后续

- 后端 9 项 + 前端 7 项 + 5 表横向收口全部当轮闭环，无挂账、无 TODO/占位/mock。
- b99 元凶（成功分支误写失败）已修并回归 35 passed——非 metadata 竞态，是当轮引入的回归，已收敛。
- 全量 libtest 待 b480 执行（本轮按纪律只跑变化面）。
