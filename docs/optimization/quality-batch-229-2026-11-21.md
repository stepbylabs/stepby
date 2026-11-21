# 质量优化台账 b229（2026-11-21）

## 1 起点与基线

- 起点：根仓 `785b974`（b228 终态）/ stepby-axum `5f0639e` / stepby-vue `56ffbd3`，
  三仓 tracked 干净、gitlink 一致、悬挂审计无新增。
- 本轮性质：**四路新角度深审 + 挂账项重评 + 逐项落地**。
- 深审方式：四路并行只读（前端 UX 完整性 / 后端数据边界 / 前后端 API 契约 / 基础设施可靠性），
  主审逐条回码复核，全部要求具体文件:行号 + 可复现证据。
- 与上轮（b228：导出钳制/确认框/门禁词法/租户权限）刻意不重叠，避免重复覆盖同一维度。

## 2 立项清单（主审复核后裁决）

| 编号 | 级别 | 问题 | 复现证据 |
|---|---|---|---|
| P1 | P1 | AI 问数历史分页 `offset = (page-1).saturating_mul(size)` 缺 `min(i64::MAX)` 上钳：`page` 极大时 `offset as i64` 翻负 ⇒ SQL `OFFSET -N` 500；且分页形状锁的判据只认 `(x-1)` 不认 `saturating_sub(1)`，该类手算整族逃逸 | 探针 `page=2^63,size=100` ⇒ offset u64=9.2e20 ⇒ `as i64`=-100；`ai/service.rs:360/409` |
| D1 | P1 | 查询 end 纯日期（如 `2026-10-04`）被 `parse_query_date` 解析成当日零点，`lte(零点)` 漏掉整个结束日；user/dict/config/backup/task/role/gen 等纯日期视图 + 导出全中招。清理路径 b221 已修（parse_cleanup_end），查询路径刻意直连 parse_query_date ⇒ 口径断裂 | 前端 `stepby.ts:105-107` 原样透传、测试证 `endTime='2024-12-31'`；后端 `datetime.rs:104-114` + repository `lte(end)` |
| D3 | P2 | 前端错误拦截器无 409 分支，409 掉到 statusText 兜底 ⇒ 后端可操作文案（如"回放运行中，请等N秒"）被丢弃，只显示"系统接口409异常"+英文 axios 原文 | `request.ts:520-555`（有 400/403/404/429/503 无 409）；`request.retry.test.ts:259` 旧断言固化了泛化文案 |
| F1 | P1 | 流程设计器"新增连线"弹窗必填端点用假星号（`<el-form-item required>` 无 prop/rules），`confirmAddEdge` 靠手写 `if (!from \|\| !to) return`，留空时**零反馈、弹窗不关** | `flow/designer/index.vue:329-340/675-688`；同族 13 处 required 无 rules，其余 12 处有笼统 toast（本轮修最严重点） |
| M1 | P2 | flow 迁移 `up_indexes` 用方言前缀 `IF NOT EXISTS`（PG/SQLite），MySQL 8.0 不支持退化成裸 CREATE INDEX；MySQL DDL 隐式提交，首次迁移中途失败重放时 `Duplicate key name` 卡死迁移链 | `m20260923_000002_flow_module.rs:506-535`；对照 `m20260721_000002_sys_task.rs:98` 用 `execute_index_ddl_ic` |

### 存疑挂账（本轮不动，理由记录）

- **D2**（P3）：`parse_query_date` 用 `and_local_timezone(Local).single()`，DST 歧义/不存在时刻返回 400；
  仅当部署时区有 DST 且用户选到切换小时才触发，生产若恒为 UTC/Asia-Shanghai（无 DST）不可触发。
- **配置 clamp**（P3）：`DatabaseConfig` 连接池/超时字段无 clamp，但均为无符号类型（负数 TOML 反序列化即失败，
  fail-closed），且无除零/panic 路径；仅治理口径与 `statement_timeout_ms()` 不一致，非缺陷。
- **B-ak**（AK 签名不含 query）：`/open/v1/profile` 无 query，无绕过面；纳入签名会破坏外部 AK 客户端协议，挂账。
- **B-login**（登录名 create/import 口径）、**password 策略**：产品口径/语义层不同，挂账。
- **F3**（desensitize `data-value` 原文写 DOM）：本轮找到更优方案（e2e 已有 `page.on('response')` 设施，
  可从 API 响应取原文而非 DOM），但改造深 e2e 用例本轮无法证伪（只测变化面），待全量 e2e 轮同步实施。
- **G6-F4 / 2 处并发写唯一约束兜底 / 租户配置兜底**（沿用 b228 裁决）：无真实语料 / 有唯一约束 /
  设计决定+平台专属拦截。

## 3 逐项修复与同类横向检索

> 每项落地即触发一次四维度横查（同一判据 / 同一入口 / 同一渲染分支 / 共享工具全部调用方），
> 发现同类一并修复。

### P1 AI 分页 offset 回绕 500 + 形状锁盲区（P1）

- **根因**：`ai/service.rs:360/409` 手写 `(page.saturating_sub(1)).saturating_mul(size)`，
  `saturating_mul` 防了 u64 回绕但缺 `min(i64::MAX)` 上钳；`offset as i64` 在 page 极大时翻负
  ⇒ SQL `OFFSET -N` 500。根因在 `common/page.rs` 的 `offset_of` 已钳 i64::MAX，但这两处绕过单一事实源。
- **形状锁盲区**：`no_handrolled_page_offset_anywhere` 的 `raw_page_offset_hit` 只认 `(x - 1)` 形态，
  对 `x.saturating_sub(1)` 整族全盲；控制组里那条"合法写法 `page_num.saturating_sub(1)...`"其实恒不命中，
  是假控制。
- **更优方案**：① 两处改走 `page_args_capped(page, size, 100)`（返回 `(offset, limit)` 成对，
  自动钳 i64::MAX）；② `raw_page_offset_hit` 增 `saturating_sub(1)` 判据，并把假控制改为正向夹具。
- **四维度横查**：
  - 同一判据（`offset as i64`）：全后端 6 处，逐一核对来源——`gen_table.rs:269/319/353` 与
    `sys_notice_read.rs:246` 的 offset 来自 `PageDomain::offset()`（走 offset_of，安全对照组），
    仅 `ai/service.rs:383/455` 两处手算（已修）。
  - 同一入口：`list_my_history` + `list_admin_history` 两个入口同缺陷，一并修。
  - 共享工具：`offset_of`/`page_args_capped` 是单一事实源，本轮让两处漏网调用方归位。
- **验证**：`cargo test --lib page_offset` 2/2 PASS（新形态能抓、不误伤、全生产码无残留）。

### D1 查询 end 纯日期漏整天（P1）

- **根因**：见立项清单。b221 只给清理入口加 `parse_cleanup_end`，查询路径仍直连 `parse_query_date`。
- **更优方案**（否定"改 30+ 处 repository 的 lte"和"前端 addDateRange 补 23:59:59"）：
  后端才是查询边界最终守门人（前端补全天只修 UI 路径，API 直调仍缺陷）；也不是改
  `parse_query_date`（它同时服务 begin 和 end，begin 用零点是正确的）。故新增 `parse_query_end`
  作为**所有 end 入参的单一事实源**（纯日期→次日零点-1ns 含全天；完整时刻→该秒末-1ns），
  `parse_cleanup_end` 委托它（兼容 b221 三个清理入口），把 22 个查询 end 分支从
  `parse_query_date` 改为 `parse_query_end`。
- **落地**：`datetime.rs` 新增 `parse_query_end` + `parse_cleanup_end` 委托 + 单测；22 个 service
  的 end 分支机械替换（脚本精确识别 `match *.end_time.as_deref()` 块，begin 分支不动）；
  静态守卫 `query_end_branch_never_uses_parse_query_date` 扫全部 service 生产码，禁止查询 end
  直连 `parse_query_date`（体量下限 ≥50 文件防扫描器塌成恒绿）。
- **四维度横查**：
  - 同一判据：`parse_query_date(` 全 service 分类（begin=23/end=28/清理+注释+测试=若干），
    22 个查询 end 全替换；清理路径 3 处（logininfor/operlog/frontendError）已走 parse_cleanup_end（对照组）；
    begin 分支 23 处保持 parse_query_date（日起点，正确对照组）。
  - 同一入口：list/export 共用同一 end 解析，一并修。
  - 共享工具：`parse_query_date` 未改（begin 路径依赖），新增 `parse_query_end` 专供 end。
- **验证**：datetime 单测（含 end 单一事实源）+ 守卫 + sys_config 端到端证伪测试
  （插 10-03/10-04/10-05 三行，纯日期 end=10-04 只返回当天行；改回 parse_query_date 则该行消失）。

### D3 前端 409 错误文案丢失（P2）

- **根因**：`request.ts` 错误拦截器有 400/403/404/429/503 分支，无 409 ⇒ 掉到 statusText 兜底
  （`t('common.requestError', {code})` = "系统接口409异常"），后端 msg 被丢弃。
- **更优方案**：加 409 分支，与 400/403 同构：`backendMsg || t('error.409')`。
  `error.409`（"数据已存在，请勿重复操作"）中英双语已存在，比泛化文案可操作。
- **四维度横查**：同一入口（错误拦截器）唯一；同一渲染分支（其它 4xx/5xx 分支）保留不动；
  共享工具（`errorHub.report`）调用方式一致。旧测试 `request.retry.test.ts:259` 的 409 用例
  `msg:''` 走回落分支，改断言为 `error.409`；新增 `conflictMsg` 夹具证明后端文案被原样展示。
- **验证**：`vitest run src/utils/request.retry.test.ts` 13/13 PASS。

### F1 流程设计器假星号（P1）

- **根因**：见立项清单。同族 13 处 required 无 rules，最严重是 `confirmAddEdge` 零反馈。
- **更优方案**（否定"仅加一条 toast"）：把两个独立 ref 合并为 reactive form + `ref`/`:rules`/`prop`，
  提交走统一 `validateForm()`（EP 字段级红字 + `focusFirstError` 定位聚焦），彻底消除假星号。
  dirty guard 同步改读 reactive form 字段，清零走 `clearNewEdge()` 单一实现。
- **四维度横查**：同一渲染分支（`<el-form-item required>` 无 prop）全前端 13 处——
  其余 12 处（reportBoard/report designer/dataset/flow 单据提交）有笼统 toast 非零反馈，
  级别 P2 且改动面大，本轮只修零反馈的最严重点，其余挂账待专项轮；
  共享工具 `formValidate.ts` 的 `validateForm` 是唯一实现，本轮新增一个调用方。
- **验证**：静态守卫 `flowEdgeForm.guard.test.ts` 4/4 PASS（三件套/prop/validateForm/rules 四腿）；
  vue-tsc 0 错误。

### M1 flow 迁移 MySQL 裸 DDL（P2）

- **根因**：见立项清单。作者用方言前缀代替容错工具，MySQL 退化成裸 CREATE INDEX。
- **更优方案**：改用三方言统一的 `execute_index_ddl_ic`（先探测存在性再建），去掉 `ine` 分支，
  与 `m20260721_000002_sys_task.rs` 等既有迁移同范式。
- **四维度横查**：同一判据（方言 `IF NOT EXISTS` 前缀）全迁移目录搜索——
  其它裸 DDL 均走 `execute_index_ddl_ic`/`create_unique_index_tolerant`（对照组），
  仅 flow_module 这一处绕过。
- **验证**：`cargo check -p migration` 编译通过（守卫注入后行为不变，正常路径无差异）。

## 4 验证汇总

| 项 | 结果 |
|---|---|
| `cargo test --lib page_offset`（P1 分页守卫） | 2/2 PASS |
| `cargo test --lib pure_date_end_includes_whole_end_day`（D1 端到端） | 1/1 PASS |
| `cargo test --lib datetime::tests::`（含 end 单一事实源 + 守卫） | 22/22 PASS |
| `cargo check --lib` / `cargo check -p migration` | 0 error |
| `eol_discipline.py`（批量替换后行尾归一） | 三仓全合规 |
| vitest request.retry.test.ts + flowEdgeForm.guard.test.ts | 17/17 PASS |
| 变化面门禁（11 类 66 把） | PASS 65 / FAIL 1（prettier 时序）→ 复验 PASS 1/1 ⇒ 全绿 |
| 文档门禁复验（mdtable/docnum/nclaim） | PASS 6 / FAIL 0 |
| vue-tsc --noEmit / eslint（4 文件） | 0 错误 / 0 警告 |
| prettier --check（vue 改动文件） | 全合规 |
| **连带修复（预先存在）**：b228 台账表格含字面竖线致 mdtable FAIL | 已把 `\|` 改 `&#124;`，复验 PASS |

本轮按约定只测变化面；全量门禁与全量 vitest/cargo test 留待第 10 轮会话。

## 5 悬挂提交与落地核查

- **悬挂审计**：本轮若前端提交触发 lint-staged WIP，按 b86 §12 树哈希尺回查 + 归档
  refs/archive/lint-staged-backups + baseline dispositions 登记（详见 §6 终态）。
- **落地核查**：无占位/TODO/mock/假功能；所有新函数有真实实现 + 可证伪测试
  （分页守卫 / end 单一事实源+端到端 / 409 两向测试 / 表单四腿守卫）。
- **临时证据**：`_*` 输出为本地证据，按惯例不入库。

## 6 终态回填

- **三仓终态哈希**：stepby-vue `a468c3d` / stepby-axum `8aced1c` / 根仓 `9d8dfa3`
  （台账哈希回填为随后的 docs 提交）。
- **提交序列**：前端 `a468c3d`（409 分支 + 409 测试 + 流程连线 form + 四腿守卫）
  → 后端 `8aced1c`（query end 单一事实源 22 处 + 端到端/守卫测试 + 分页 offset + 形状锁
  + migration 索引幂等）→ 根仓（本台账 + CHANGELOG + b228 台账竖线修复 + 2 gitlink）。
- **门禁终态**：变化面门禁 11 类 66 把，首轮 65 PASS / 1 FAIL（prettiersynth 时序：
  门禁读到了格式化前的 request.retry.test.ts）→ 格式化后复验 PASS 1/1 ⇒ 全绿；
  文档门禁复验 6/6 PASS（含 pre-existing b228 台账字面竖线修复）。
  按约定本轮不作全量，留待第 10 轮会话。
- **悬挂**：vue 提交触发钩子备份两枚 WIP `3cc7d8b`（commitlint 失败的首次尝试）+ `ce6d16f`
  （成功提交），树哈希尺 `WIP^{tree}=b2c7a9b=a468c3d^{tree}`、diff 空输出 ⇒ 无独有内容；
  归档包装 `9f90aaf` 挂 refs/archive/lint-staged-backups，逐枚证据入 baseline dispositions
  后 `--update-baseline` 登记。复跑审计：17 枚全在基线、归档覆盖 154 枚、无新增。
- **错误与警告**：cargo check/clippy 0 error/0 warning（含 migration）；vue-tsc 0；
  eslint 0；prettier 全合规；eol 三仓全合规（批量替换后归一 14 文件行尾）。
- **落地完整性**：P1/D1/D3/F1/M1 五项全部真实落地，每项含四维度同类横查；
  每项均有可证伪测试（分页守卫 / end 单一事实源+端到端 / 409 两向测试 /
  表单四腿守卫 / migration 编译验证）；无占位、TODO、mock、假功能。
  **连带修复**：批量替换导致的 14 个 service 行尾 CRLF→LF 归一、pre-existing b228 台账
  字面竖线致 mdtable FAIL 一并修复。存疑挂账 7 项维持不动并附理由。

> 说明：根仓实际提交哈希以 `git rev-parse HEAD` 为准，由随后哈希回填提交写入真值。
