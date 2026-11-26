# 质量优化台账 b339（2026-11-26，全项目扫描轮）

## 1 起点与性质

- 起点：b338 终态（axum `eee6942` / vue `c7f8e62` / 根 `8fbbf3d`，门禁 124 把，挂账 0）。
- 本轮性质：按福哥指令做**全项目扫描 → 逐项方案比较 → 全部落地**。四项并行深审
  （后端数据层 / 后端 API 层 / 前端生命周期 / 前端交互一致性）产出候选，逐条回码核实后
  落地；**其中 1 条候选经核实为误报并排除**（见 §5）。
- 测试策略：b337 刚做过第 110 轮全量，本轮按"只测变化面"；但后端改到了共享层
  （分页形状锁、审计中间件、缓存刷新、批删仓库方法），故**后端仍跑了全量 lib**
  （结论见 §4），前端跑相关守卫 + i18n + 类型/eslint/prettier。
- 门禁数 **124 不变**（本轮不新增门禁脚本；新增的是两把 vitest 形状守卫与一把 Rust 形状锁，
  都在既有测试面内）。

## 2 后端落地

### 2.1 分页确定性：静态排序 + OFFSET 必须有主键 tie-breaker

- **命中点**：`repository/sys_pat.rs:66,93`（`order_by_desc(CreateTime)` + offset）。
- **缺陷（可构造失败序）**：MySQL `DATETIME` 默认秒精度，脚本在一秒内创建 5 枚 PAT 时
  `create_time` 完全相同；单列排序不构成全序，翻页时同值行按 DB 任意序重排 ⇒
  第 1 页 `[t1,t2]`、第 2 页 `[t2,t3]`，t2 重复且 t5 永不可见。管理员视图 `find_page_all`
  同缺陷（跨用户并列更多）。
- **方案比较**：
  - A. 把 `create_time` 改成微秒精度：迁移改列 + 存量值语义变化，且不解决"非唯一列排序"这一类。
  - B. **加主键 tie-breaker（取）**：`order_by_desc(Column::PatId)`，零迁移、零语义变化。
  - C. keyset 分页：收益在深翻页，管理面数据量不需要，且改动面覆盖前端页码协议。
- **同类横向检索**（四维度）：
  - ① **同一判据**：全仓 `src/repository` 43 处 `.offset(` 逐条核对排序键——`sys_pat` 2 处
    非唯一单列（已修）；`sys_job::find_active_page` **完全没有 ORDER BY**、
    `sys_job_log::find_page_desc` 按 `create_time` 单列、`sys_role::find_page_filtered`
    按 `role_sort` 单列——三处**全仓零调用点**（`grep` 只命中定义），按 b323 "不留死代码"
    直接删除；其余 38 处已是"双键"或"主键单键"。
  - ② **同一入口**：`find_page_by_user`（自助）与 `find_page_all`（管理员）两处同修。
  - ③ **同一渲染分支**：前端分页只消费后端顺序，无第二份排序实现。
  - ④ **共享工具**：`common/page.rs` 新增形状锁
    `static_order_pages_always_have_primary_key_tiebreaker`——扫全部 repository 的
    `.offset(` 链：≥2 个排序键合规；恰 1 个必须是实体主键（主键集合从
    `src/entity/*.rs` 的 `#[sea_orm(primary_key…)]` 派生）；0 个判红。
    变异自检：去掉 `sys_pat` 的主键兜底 ⇒ 锁立刻红并点名 `sys_pat.rs:56`。
- **判据**：新锁 + 变异实证；`common::page::tests` 20 例全绿。

### 2.2 配置租户生效视图：内存排序无 tie-breaker + 输入序不确定

- **命中点**：`repository/sys_config.rs:159-185`（`sort_models_by`）、`:137-149`（两条无 ORDER BY 的 SELECT）。
- **缺陷**：`config_type/create_time` 大量并列时比较器返回 `Equal`，内存排序保留"输入序"，
  而输入序来自两条无 ORDER BY 的查询（PG heap 重排即变）⇒ 翻页重复/漏行。
- **修复**：每个排序分支 `.then_with(config_id)`；两条 SQL 显式 `ORDER BY config_id`。
  全量读进内存是既有设计（小表 + 跨层合并去重，注释写明），本轮不动。
- **同类横向检索**：① 同一判据：全仓内存排序（`sort_by`）只有本处；② 同一入口：
  `find_effective_all` 与 `find_effective_page` 共用同一排序函数；③ 无渲染分支；④ 无共享工具。
- **判据**：新形状锁覆盖 SQL 侧；内存侧由"比较器全序"代码结构保证（每分支必带 config_id）。

### 2.3 登录失败计数可被跨租户清零

- **命中点**：`handler/sys_logininfor_handler.rs:117-140`。
- **缺陷（可构造失败序）**：A 租管理员对 B 租用户 `bob` 调 `POST /monitor/logininfor/unlock/bob`
  → `get_user_by_username` 是全局查询（能读到 B 租用户）→ 超管检查只拦 `user_id=1` →
  `unlock_user` 按 tenant_scope 删 0 行仍返回 Ok → 随后**无条件** `del login_fail:bob`。
  失败计数键 `login_fail:{username}` 无租户维度 ⇒ B 租的 5 次/5 分钟爆破锁定被一条 200 静默重置。
- **方案比较**：
  - A. 键改 `login_fail:{tid}:{username}`：要同步改登录/解锁/限流三处读写口径，且**存量键**
    在滚动发布期两代并存（一半命中、一半不命中），风险高于收益。
  - B. **解锁前校验目标用户归属（取）**：判定复用 `common::tenant::tenant_allowed`，
    平台放行、同租放行、异租 403；用户名不存在保持幂等（无真实计数可清）。
- **同类横向检索**：① 同一判据：`unlock` 是全仓唯一"按用户名清共享态"的入口（`grep login_fail:`
  只有 auth 写入与本处删除）；② 同一入口：DB 删除与 store 删除现在共用同一个归属判定，
  且判定**先于**两者（旧实现"删 0 行看起来像成功"）；③ 无渲染分支；④ 无共享工具。
- **判据**：`unlock_target_scope_is_tenant_aware` 四档（平台/同租/异租/不存在）。

### 2.4 写库 DTO 的可变长字段无上限（同一类，四处）

- **命中点与缺陷**：
  1. `FlowActionDto`（`sys_flow_service.rs:562`）无任何 garde，handler 裸 `Json` ⇒
     `comment` 原样写 `sys_flow_log.comment VARCHAR(500)`；
  2. `DatasetUpsertDto.remark` / `FlowDefUpsertDto.remark` 是 `garde(skip)`，`sql_template` /
     `graph_json` 无长度上限（TEXT，10MB body 可整段落库）；
  3. `DataRuleDto.role_ids` 无上限数组（20 万个 id ⇒ 巨型 `IN` + 事务内 20 万次 INSERT）；
  4. `GenTableEditDto` **全部字段 `garde(skip)`** 且 handler 裸 `Json`，`update_table` 原样写
     `gen_table`（含嵌套 `columns` 全部 skip）。
- **共同症状**：同一份超长输入在 PG/MySQL 严格模式是 22001/1406（500），SQLite 静默落库；
  数组无上限则是长事务占满连接池。
- **方案比较**：
  - A. 只做服务层截断：静默改用户输入，且 `role_ids` 截断会改变授权面 —— 不可接受。
  - B. **入口 garde 拦截 + 服务层兜底（取）**：入口 400 明确文案；服务层只对"系统落痕"
    类（审批意见）截断，业务数据不截断（超长就是 400）。
- **修复**：
  - `FlowActionDto` 加 `garde::Validate`（action ≤24 ascii、comment ≤500），handler 改
    `ValidatedJson`；`flow_log_model` / submit 两处写点统一 `clip_flow_comment`（服务层兜底，
    内部调用不经 HTTP 提取器）。
  - dataset：`sql_template` 1..65536、`remark` ≤500；flow definition：`graph_json` 1..262144、
    `remark` ≤500。
  - `DataRuleDto.role_ids`：≤`MAX_BATCH_DELETE_SIZE`(100) + 拒绝非正 id（去重已有）。
  - `GenTableEditDto`：逐字段按建表列宽（table_name 200 / comment 500 / class 100 /
    function 50 / tpl_category 200 / tpl_web_type 30 / package 100 / module 30 /
    business 30 / gen_type 1 / gen_path 200 / options 1000 / remark 500 / sub_* 64），
    嵌套列 `#[garde(dive, length(max = 500))]` + 逐字段列宽；handler 改 `ValidatedJson`。
- **同类横向检索**：① 同一判据：全仓 `garde(skip)` 的 String/Option<String> 逐个回码——
  auth 验证码类不落库（只比较），gen_table 四处已修；② 同一入口：四个 handler 与 service
  双端同改；③ 无渲染分支；④ 共享工具：`api_contract_guard` 真跑一遍（21 例绿），
  证明"写了 garde 必须执行"的锁没有漏；
- **判据**：`api_contract_guard` 21 例 + `tool_gen` / `sys_post` / `sys_job` / `scim` 全绿；
  新增 i18n 键 `error.dataRule.too_many_roles` 双语。

### 2.5 录制运行表缺索引 + 步骤抬头在事务外

- **命中点**：`repository/op_recording.rs:532`（`find_stale_running`）、`:516`（`find_run_by_task`）、
  `:449`（`compact_seq`）。
- **缺陷**：
  1. 建表迁移只建 `(recording_id)` 索引；`status+started_at` 全表扫被 300s 周期的孤儿回收
     调用，`task_id` 全表扫在每次任务详情跨链；该表每次回放追加一行且无自动删除 ⇒ 代价线性增长。
  2. `compact_seq` 在 commit 之后才 `recount_steps`（独立 UPDATE）：commit 成功后该 UPDATE
     抖动/超时 ⇒ 步骤已改、抬头 `step_count` 仍旧值，列表"N 步"与详情永久不一致且无补偿点。
- **方案比较**：
  - 索引：A. 只建 status 单列（选择度低）；B. **(status, started_at) 组合 + task_id（取）**；
    C. 分区表（跨方言成本高，收益在千万级）。
  - 事务：A. commit 后失败重试（无幂等补偿点）；B. **事务内 COUNT + 更新抬头（取）**；
    C. 用 `steps.len()`（读在事务外，可能已漂移）。
- **修复**：新迁移 `m20261126_000001_op_recording_run_query_idx`（两枚索引 + `down()` 方言守卫，
  已登记 `migrations/mod.rs` 与 `lib.rs`）；`compact_seq` 改为事务内 COUNT + 更新抬头，
  返回真实步数，服务层删除重复 recount。
  **运行行保留期不新增自动删除**：回放历史是审计事实，静默按天数删除等于销毁证据；
  索引已把两条热查询从全表扫降为索引扫，容量问题转为"可配置保留策略"另行立项，不作为缺陷静默改。
- **同类横向检索**：① 同一判据：全仓"事务外补写抬头"回码——`compact_seq` 是唯一
  两段提交的步骤链；② 同一入口：`service/op_recording.rs:1379` 的重复 recount 一并删除；
  ③ 无渲染分支；④ 迁移四件套（索引 + 无 entity 变更 + 无需白名单 + down）齐备。
- **判据**：既有 `compact_seq_closes_gaps_after_step_delete` 断言抬头 =2（现走新路径）；
  迁移注册守卫（down 存在性）全量 lib 绿。

### 2.6 批删 N+1（岗位 / 定时任务）与 SCIM 逐用户事务

- **命中点**：`sys_post_service.rs:399`、`sys_job_service.rs:698`、`sys_user_handler.rs:683`。
- **缺陷**：100 个 id 的批删在一个写事务内做 200 次点查 + 200 次写；SCIM 更是每个用户
  一个独立事务 + 一次全量权限缓存失效，全部串行。
- **修复**：新增 `find_active_by_ids_conn`（post/job，过滤口径与单条版同源）与
  `find_occupied_post_ids_conn`（一次 `IN` 只投影 post_id），循环内按原 id 顺序判定
  （报错仍点名第一个冲突项）；SCIM 新增 `cleanup_users_membership(&[i64])`——一个事务
  三条 `IN` DELETE + 一次 `invalidate_perms`，单条版改为委托。
  被替代的单条仓库方法（`find_by_post_id(_conn)` / job、post 的 `find_active_by_id_conn`）
  已无调用点，一并删除（b323 纪律）。
- **同类横向检索**：① 同一判据：全仓 `for … in &*_ids` 内的点查——批删族只有 post/job，
  用户删除的 SCIM 联动是第三处（已改批量）；② 同一入口：repo/service/handler 三层同改；
  ③ 无渲染分支；④ 共享工具：`every_binding_writer_holds_the_gate_before_db_access`
  的 SCIM 登记从单条版改到批量版（锁跟着写事务走），并保留变异自检。
- **判据**：`sys_post` 5 例 / `sys_job` 20 例 / `scim` 31 例 / `sys_user` 65 例全绿；
  RBAC 形状锁 1 例绿。

### 2.7 缓存刷新按租户收敛（字典 / 参数）

- **命中点**：`sys_dict_handler.rs:102`、`sys_config_handler.rs:248`。
- **缺陷**：键空间是 `dict:{tid}:{type}` / `config:{tid}:{key}`（+ `config:def:*`），但刷新
  无条件扫 `dict:*` / `config:*` ⇒ 任一持 `system:dict:remove` / `system:config:remove`
  的租户管理员点一次「刷新缓存」就清掉**所有租户**的缓存，全站回源（跨租户可用性影响）。
- **方案比较**：
  - A. 把刷新端点收成平台专属：租户管理员失去自救能力（缓存脏了只能等 TTL），与"能力全备"冲突。
  - B. **按调用者租户收敛（取）**：租户只清自己的命名空间；平台（tid=0）保留全量
    （含默认层）。写路径的旁路失效仍走全量（平台改默认值必须让所有租户失效，正确性优先）。
- **修复**：`refresh_all_dict_cache(Option<i64>)` / `refresh_cache(Option<i64>)`；两个 handler
  取 `tenant_scope(operator.tenant_id())`。`config:def:*` 不被租户刷新波及。
- **同类横向检索**：① 同一判据：全仓"按前缀全量刷新"的入口只有这两处
  （`monitor_cache` 的 delete_keys 是用户显式选中键，不属同类）；② 同一入口：
  service 签名与 handler 同改，写路径调用点显式 `None`（语义可读）；③ 无渲染分支；
  ④ 共享工具：`resource_gate` 的接线形状（`config_service.refresh_cache(` /
  `refresh_all_dict_cache(`）保持可采集，锁仍绿。
- **判据**：`refresh_cache_is_strict_...` 扩展租户作用域断面（只删 `config:7:*`，
  `config:def:*` 与 `config:8:*` 原样）；新增 `dict_cache_refresh_is_tenant_scoped`
  （三档 + 平台全量 + 非 dict 前缀不动）。

### 2.8 有副作用的 GET 不进审计

- **命中点**：`middleware/oper_log.rs:175`、`handler/common_handler.rs:277`。
- **缺陷**：`GET /common/download?delete=true` 下载后删除文件，而审计中间件只记
  POST/PUT/DELETE ⇒ 这条删除在 `sys_oper_log` 零记录（内部人员可逐个下载删除清证据文件）。
- **方案比较**：
  - A. 改成 `DELETE /common/file`：API 契约变更，e2e 与既有调用方全要改，收益只在语义洁癖。
  - B. **审计中间件识别 `delete=true` 的 GET（取）**：一处改动覆盖所有同类端点，
    业务行为零变化；`business_type` 归为 3（删除）。
- **修复**：`is_destructive_get(method, query)`（精确键值对、大小写不敏感，不做子串匹配）；
  早退判定与 `business_type` 两处接线。
- **同类横向检索**：① 同一判据：全仓 `delete=true` 调用面只有 `/common/download`
  （前端 `file.ts` 恒 `delete=false`；e2e 两处清理用）；② 同一入口：中间件是唯一审计入口；
  ③ 无渲染分支；④ 共享工具：`is_write_method` 保持原语义（GET 仍非写），新判据独立，
  避免把"所有 GET"卷进审计。
- **判据**：`test_is_destructive_get` 七档（真值/大小写/`delete=false`/`nodelete=true`/
  无 query/非 GET）。

### 2.9 AI 历史内部错误原文外泄

- **命中点**：`ai/handler.rs:259,282,303,430`。
- **缺陷**：`AppError::internal(&format!("查询历史失败: {e}"))`，`e` 是 anyhow 链，可能带
  SQL 片段/表列名；500 body 直接回给客户端。
- **修复**：四处统一 `tracing::error!(error = %e, "…")` + 稳定文案
  `error.common.internal`（保留 trace 供排障）。
- **同类横向检索**：① 同一判据：全仓 `AppError::internal(&format!` 回码——
  ai/handler 四处已修，其余命中均在测试或消息常量；② 同一入口：chat 的 400 保留
  "AI 查询失败: {e}"（用户可据此修正配置/提问，且不含 SQL），不属 500 泄露面；
  ③ 无渲染分支；④ 无共享工具。
- **判据**：编译 + `ai` 相关测试全绿（无行为变化，仅文案收敛）。

## 3 前端落地

### 3.1 时间列/详情把 UTC 裸串当本地时间显示（21 列 + 9 处详情）

- **命中点**：`monitor/logininfor/MyLoginPanel.vue:160` 等 21 个表格列；`operlog/detail.vue:34`、
  `job/detail.vue:37/220`、`user/view.vue:101/115`、`notice-center:224`、`profile/index:53`、
  `ssoGrants:27`、`tenant:109` 等详情字段。
- **缺陷**：后端统一 UTC 存储 + RFC3339 带 `Z` 序列化（`common/datetime.rs:374`）。裸 `prop`
  渲染显示 `2026-11-26T05:45:12Z`，比中国时区少 8 小时且格式难看；同一页两个 Tab 里同一
  字段一个走 `parseTime`、一个裸渲染 ⇒ 相差 8 小时。`scimGroup` 的
  `.replace('T',' ').slice(0,19)` 与 tenant 的本地 `formatTime` 只去 T、不转时区，同缺陷。
- **方案比较**：
  - A. 后端序列化成 `YYYY-MM-DD HH:mm:ss` 本地串：破坏"所有 JSON 消费者按 UTC 解析"的契约，
    且服务端时区与浏览器时区可能不同，跨区必错。
  - B. **前端统一 `parseTime`（取）**：既有工具正确处理 UTC→本地（含 `Z` 缺失补齐），
    只改渲染点。
- **修复**：20 个自闭合列 + 5 处已有模板（scimGroup/tenant/webHook log/importTable 两列）
  统一为 `#default` + `parseTime(scope.row.x)`；详情 9 处同改；删除 tenant 的本地
  `formatTime`（只做字符串截断，已无调用）。
- **同类横向检索**：① 同一判据：写脚本扫全部 `.vue` 的 `<el-table-column prop="*Time|*At">`，
  逐条判"列体是否 parseTime"——修复前 27 处（含 costTime/timeoutSecs 两个非时间点），
  修复后 0；`{{ x.createTime }}` 形态另扫，`generatedAt` 是后端已格式化的本地串（保留）；
  ② 同一入口：列/详情/卡片三种渲染面同口径；③ 同一渲染分支：`parseTime` 是唯一工具，
  `utils/index.ts::formatTime` 是"相对时间"语义，不用于绝对时间列；④ 共享工具：
  新增 vitest 形状守卫 `src/views/timeColumnFormat.guard.test.ts`（采集面由事实派生 +
  合成双向：裸列必红、parseTime 必绿、costTime/name 不误报）。
- **判据**：新守卫 2 例绿；`vue-tsc` 0；i18n 0 缺失。

### 3.2 锁屏 Enter 可重入

- **命中点**：`views/lock.vue:164`。
- **缺陷**：`@keyup.enter="handleUnlock"` 是第二条提交入口，`handleUnlock` 无
  `if (loading) return`、输入框不禁用 ⇒ 弱网下按两次回车并发两次解锁（可能 429/失败计数，
  或首个成功后第二个响应把错误渲染在跳转中的页面）。`login.vue`/`register.vue` 都有同步早退。
- **修复**：首行同步早退 + 输入框 `:disabled="loading"`。
- **同类横向检索**：① 同一判据：全仓"async 提交函数首行无重入闸"由 `busyGateOrder` 守卫覆盖；
  本处是"第二条入口绕过按钮禁用"的形状；② 同一入口：按钮与 Enter 共用同一函数；
  ③ 无渲染分支；④ 无共享工具。
- **判据**：`busyGateOrder` 守卫绿（既有）+ 手工构造（Enter 二连）由早退拦截。

### 3.3 TOTP 状态读取失败被渲染成"未启用"

- **命中点**：`views/system/user/profile/totp.vue:189`。
- **缺陷**：catch 只 DEV log，`status` 保持 `{enabled:false}` ⇒ 已开启 TOTP 的用户遇到 500/超时，
  页面显示"未启用"并引导重新生成密钥（旧密钥/恢复码事实被界面抹掉，关闭入口消失）。
- **修复**：`loadState: loading|ok|error` 三态；失败态给"状态读取失败 + 重试"，未知态不渲染
  启用/停用标签、不进入 setup/disable 流程。新增双语 `profile.totp.statusLoadFailed`。
- **同类横向检索**：① 同一判据：全仓"安全开关状态读取失败回落默认 false"回码——
  TOTP 是唯一一处把安全事实默认成 false 的页面；② 同一入口：标签、主体、按钮三处同判据；
  ③ 同一渲染分支：`v-if/v-else` 链改为 `ok` 门控；④ 共享工具：未引入新工具（页面级三态）。
- **判据**：i18n 键完整性 3 例 + `vue-tsc` 0。

### 3.4 服务器监控手动刷新无闸

- **命中点**：`views/monitor/server/index.vue:315`。
- **缺陷**：`loadServer(true)` 不置 `loading`，刷新按钮永不禁用；无 latest guard ⇒ 连点/与轮询
  并发，旧响应最后落地覆盖 `server/lastUpdate`，曲线追加重复时间戳（x 轴时间倒退）。
- **修复**：`createLatestGuard` 覆盖三段落（数据/失败/loading），按钮独立 `refreshing` 同步闸
  （轮询不走它，避免互相挡）。
- **同类横向检索**：① 同一判据：全仓"手动刷新绕开轮询闸"的形状——`CacheKeys`/`CacheStats` 有
  `latestRequest`；server 是唯一漏点；② 同一入口：list-empty 重试与按钮同走 `refresh()`；
  ③ 同一渲染分支：`loading` 与 `refreshing` 分工（首屏骨架 vs 按钮）；④ 共享工具：
  `createLatestGuard` 单一实现（b119）。
- **判据**：`latestRequest` 测试绿 + 手工构造（连点两次）由票据拦截。

### 3.5 报表卡片切图型泄漏 ECharts 实例

- **命中点**：`views/report/components/ChartCard.vue:135`。
- **缺陷**：容器在 `v-else` 分支；从 echarts 切到 table/stat 时 DOM 卸载，但实例/ResizeObserver
  仍被 `useChart` 的 Map 持有（只在组件卸载时全量释放）⇒ 设计器里反复切图型持续创建实例
  与游离 DOM，resize 对 0×0 旧容器调用。
- **修复**：记录 `lastChartEl`，容器变更/离开 echarts 分支时就地 `dispose(lastChartEl)`。
- **同类横向检索**：① 同一判据：全仓 `v-if` 分支切换图表容器的只有 ChartCard
  （其余图表页容器常驻）；② 同一入口：`renderEcharts` 是唯一创建点；③ 同一渲染分支：
  stat/table/echarts 三分支；④ 共享工具：`useChart.dispose(el)` 已有逐元素能力，直接复用。
- **判据**：`useChart` 37 例绿 + `chartDarkMode` 守卫绿。

### 3.6 交互一致性（同族多点）

| 项 | 命中 | 修复 | 同类横向检索 |
|---|---|---|---|
| 操作列未固定 | user/config/oauth-client/webHook/message-log/alert/backup 7 页表格宽 1265–1525px | 加 `fixed="right"` | 全仓 48 个操作列：11 个已有 fixed，flow 有响应式 `opFixed`，其余宽度在 1366 内可容纳 |
| 行内状态开关无可访问名 | report/report-sub/SubReportSection/tenant-domain/webhook-event 5 处 | 补 `:aria-label="row 标识 + 状态"` | role/job/alert 3 页已做对；a11y 门禁对 switch 豁免，故静态抓不到（本轮不加豁免改动，补实现） |
| 硬编码顿号连接 | `join('、')` 5 处（MyLoginPanel/designer/user-view×2/recording） | 新增 `common.listSeparator`（zh `、` / en `, `） | workbench 已有 `workbench.roleSeparator` 正确范式；其余 4 处同改；测试文件里的连接符不属于 UI |
| 弹窗固定像素宽 | createTable 1100 / IconsDialog 980 / importTable 800 / TreeNodeDialog 800 | `min(95%, Npx)` | 全仓 59 个弹窗已用 `min(92%, …)` 范式，仅这 4 个漏改 |
| 缓存键全量渲染 | `CacheKeys.vue:113`（后端上限 5000） | 前端切片分页（50/100/200）+ 序号连续 + 目标切换重置页 | 同页左栏是缓存名（数量级小）；`CacheStats` 是聚合表不属同类 |
| 暗色对比不足 | `text-gray-500/400` 12 处（recording 10 + flow 1 + recording 1） | 改 `text-text-secondary` / `text-text-placeholder` | 全仓 `.vue` 再扫 0 处；新增 `themeToken.guard.test.ts`（双向自证，`bg-gray-*` 不在判据面） |
| 历史只显示 20 条无说明 | `ai/panel/index.vue:268` | 标题旁"仅显示最近 20 条" + 有权限时"查看全部"跳 `/monitor/aiHistory` | 同数据的管理页 `aiHistory` 有完整分页；本页是工作台摘要，不重复造分页 |
| 待办计数并发覆盖 | `system/flow/index.vue:509` | `pendingCountGuard`（独立于四列表守卫） | 四列表与详情各有守卫；计数原是唯一无主状态 |
| 部门树每次深拷贝 | `UserFormDialog.vue:274` | 结构共享剪枝（只复制受影响路径） | 全仓 `JSON.parse(JSON.stringify` 在热路径的只有本处（其余为提交前快照） |
| 图标弹窗无标题(读屏) | `IconsDialog.vue:3`（header 插槽未挂 titleId） | 补 `:title` | 同目录 CodeTypeDialog/TreeNodeDialog 已正确 |

## 4 验证断面

- **backend 全量 lib**：`cargo test -j 4 --lib` → **2649 passed / 0 failed / 1 ignored**
  （起点 2645；本轮 +4：分页静态锁 1、解锁归属 1、字典缓存作用域 1、破坏性 GET 1；
  配置缓存作用域断言并入既有用例）。
- **首跑抓住 2 处形状锁红（都是锁在起作用，不是放宽）**：
  1. `resource_gate` 要求 `config_service.refresh_cache(` 单行可采集——把 handler 改成
     `let scope = …; let deleted = state.config_service.refresh_cache(scope).await?;`；
  2. `every_binding_writer_holds_the_gate_before_db_access` 的 SCIM 登记从单条版
     `cleanup_user_membership` 改到写事务所在的批量版 `cleanup_users_membership`
     （单条版委托后不再自持事务）。
- **clippy `--all-targets` / `cargo fmt --check`**：0 警告 0 差异。
- **frontend**：`vue-tsc --noEmit` 0；`eslint`（全部改动文件）0；`prettier --check` 全绿；
  相关 vitest **10 文件 / 131 例 + 守卫 9 文件 / 93 例 + i18n/主题守卫 74 例**全绿。
- **迁移**：新迁移含 `down()` 且已登记两处（`migrations/mod.rs` + `lib.rs`），
  `migration_registry` 的 down 存在性判据随全量 lib 绿。
- **行尾纪律**：两仓 `eol=lf`，提交前按声明把工作树 CRLF 归一（b272 已知形状）。

## 5 排除的候选（经回码证明为误报 / 非缺陷）

1. **`system/webHook/index.vue` 首屏不取数**（深审报告称"无 onMounted 也无 getList"）：
   实际文件末尾有 `handleQuery()`（解构别名为 `crudHandleQuery`），setup 同步段即触发首屏
   取数。**误报，未改**。（b321/b324 之后第三次实证"深审报告必须回码核实"。）
2. **`/uploads/{tid}/kind/key` 同租户横向读**：设计上附件/头像按租户共享，逐文件 ACL
   没有归属模型（通知附件要全员可读、头像要 `<img>` 直出）；跨租户已被 `tenant_allowed`
   拦住。**非缺陷（设计取舍），不改**。
3. **`msg send` 重复投递**：当前前端无发送入口（消息模块只有渠道/模板/日志），重复只可能来自
   外部 API 客户端；`idempotency` 中间件已提供可选头，强制要求属于破坏性契约变更。
   **非缺陷（当前产品面无暴露），不改**。
4. **AI chat 400 带 `{e}`**：保留（用户需据此修正配置/提问，错误链不含凭据/SQL；
   500 面已收敛）。**非缺陷**。

## 6 规则与记忆

- 新增两把前端形状守卫（时间列 / 硬编码灰色）与一把后端形状锁（静态排序 + OFFSET），
  均是"采集面由事实派生 + 合成双向自证"的既有范式。
- `MEMORY.md` 追加：静态排序分页同样需要主键 tie-breaker；写库 DTO 的 `garde(skip)` 是
  长度校验盲区；缓存刷新必须按调用者租户收敛；有副作用的 GET 要进审计面。

## 7 终态（回填）

- 三仓提交：axum `c38c269`（fix(backend,b339): 分页确定性+写库DTO长度+批删批量化+缓存刷新租户域+GET删除审计）/
  vue `fefba53`（fix(frontend,b339): 时间列统一按本地时区渲染+两把守卫+锁屏重入+TOTP三态+刷新闸+交互一致性）/
  根 `6464e21`（docs(b339): 台账+CHANGELOG+租户审计报告）+ 终态回填提交（本枚）。
- 提交后复跑：`eolcheck` PASS / `tenant` PASS / `recover` PASS / `docdelta` PASS（提交前判据，
  提交后 UNRUN 1 属设计内）。
- 悬挂处置：vue 仓 2 枚 lint-staged 备份（`c2d92d02…` / `b65e1eec…`，WIP on main: c7f8e62），
  两枚 `^{tree}` = `9d6bc26a…` = `fefba53^{tree}` 逐字符相同、`git diff` 零输出 ⇒ 无独有内容缺失；
  已并入归档包装 `18fda5ae`（refs/archive/lint-staged-backups 前移），dispositions 逐枚登记证据
  （253→255），`--update-baseline` 后 `dangaudit` PASS（归档引用逐枚 rev-list 核对 219 枚）。
- 首次提交时 vue 提交信息含 "Windows" 字样被会话钩子拦截一次，按合规措辞重提交成功（b272 已知形状）。
- 后端二次全量 lib（gen_table DTO 加固之后）：2649 passed / 0 failed；clippy all-targets 0 警告。
- 前端全量 vitest（importTable 测试桩修复之后）：**346 文件 / 3160 例全部通过**，101s，exit 0。
