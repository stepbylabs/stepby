# 登记项深度分析与更优方案（2026-10-03）

> 对三项登记项做真实代码取证后的详细分析与推荐方案，供拍板。文中引用行号均为当日代码真值。

---

## 一、webHook 订阅双轨合并（event_types ↔ subscribed_events）

### 1.1 现状取证

| 维度 | 存量口径 | 新口径 |
|---|---|---|
| 字段 | `sys_web_hook.event_types VARCHAR(2000) NOT NULL`（逗号分隔，空串=全部；m20260820_000002:181） | `sys_web_hook.subscribed_events TEXT NULL`（JSON 数组，NULL/空=全部；m20261003_000002） |
| 匹配函数 | `hook_matches_event`（sys_web_hook_service.rs:411，trim+逗号拆分） | `hook_matches_subscribed`（:426，JSON 数组+trim+大小写不敏感） |
| 派发链 | `dispatch_event`（:1140，同步；user/scim/webauthn 等调用） | `emit_event`（:1586，异步；auth/role 等调用） |
| 数据 | 存量 hook 全走此口径 | 仅新配置的 hook |

### 1.2 双轨的真实缺陷（非风格问题）

1. **重复触发风险（已实证）**：登录成功点同时派发两条链
   （auth_handler.rs:179 注释「同时派发两条口径」，:182 dispatch + :192 emit）——
   若某 hook 同时配置了 `event_types="login"` 与 `subscribed_events=["login.success"]`，
   **同一事件会被发送两次**。
2. **语义不一致**：`event_types` NOT NULL（空串=全部）vs `subscribed_events` NULL=全部——
   用户在两处配置的行为不直观。
3. **维护税**：任何新业务事件若只接一条链，另一条口径的用户永远收不到。

### 1.3 方案对比

| 方案 | 说明 | 评价 |
|---|---|---|
| A. 双轨并存不动 | 零成本 | ❌ 缺陷 1/2/3 永久存在 |
| B. 一刀切换口径 | 直接删 event_types 字段与 dispatch 链 | ❌ 存量 hook 配置丢失（开源用户升级破坏性） |
| **C. 收敛合并（推荐）** | 数据迁移转换 + dispatch 变 emit 的兼容薄壳 + 保留影子列一个周期 | ✅ 存量无损、重复触发自然消除、实现量 M |

### 1.4 推荐方案 C 的落点（真实实现清单）

1. **迁移 m20261003_0000XX_webhook_unify.rs**：
   `UPDATE sys_web_hook SET subscribed_events = CASE WHEN event_types='' OR event_types IS NULL THEN NULL
   ELSE '["' || replace(trim(event_types), ',', '","') || '"]' END WHERE subscribed_events IS NULL`
   （三方言 SQL；SQLite 无 trim 多参数需注意——用嵌套 replace 兜空格；逐值 trim 由读取端
   `hook_matches_subscribed` 已兼容）。`event_types` 列**保留**为影子列（一个发布周期后另行迁移删除）。
2. **代码收敛**：`dispatch_event(event_type, payload, tid)` 保留签名，内部改为调
   `emit_event` 的同步入口（或直接把匹配逻辑统一到 `hook_matches_subscribed`，
   `hook_matches_event` 标记 deprecated）；**登录点删除双发**（auth_handler :182/:204 二选一）。
3. **写入收敛**：web_hook 保存 DTO 只接受 `subscribed_events`（JSON 数组串）；
   `event_types` 读接口映射显示为兼容字段（或前端隐藏列）。
4. **防回归**：契约测试断言「dispatch_event 与 emit_event 对同一 hook 的匹配结果一致」；
   集成测试断言登录事件只触发一次。
5. **影响面**：sys_web_hook_handler/export 列（:211/:233）、repository 过滤（:72/:109）、
   前端 webHook 页 eventTypes 列与表单——改动点已盘出，体量 **M（半天）**，风险低。

**结论：值得做，推荐 P1 排期，按方案 C 执行。**

---

## 二、迁移↔initialize 兜底一致性契约测试

### 2.1 现状取证

三个新域迁移（m20261003_000001/2/3）的建表/加列/索引/菜单种子 DDL，在
`initialize/mod.rs` 的 `ensure_audit_change_tables`（:4677）/`ensure_webhook_event_tables`（:4874）/
`ensure_alert_rule_tables`（:4991）中**逐字段手工双写**（存量库不跑 Migrator::up 的铁律要求）。
风险：任一侧改动（改列宽/加种子行）另一侧漂移 → 存量库与新库结构分叉，且**无任何测试兜底**
（`menu_perm_contract` 只管权限键，不管 DDL/种子）。

### 2.2 方案对比

| 方案 | 说明 | 评价 |
|---|---|---|
| A. 契约测试（diff 两条路径的产物） | 空 SQLite 内存库分别跑「Migrator up」与「initialize 兜底」，diff `sqlite_master` 表结构 + 种子行 | ✅ 可证伪防漂移；❌ 每加一个域要维护测试 |
| **B. 单一事实源（推荐）** | 把 DDL/种子 SQL 抽为迁移文件内 `pub const`（如 `AUDIT_CHANGE_TABLE_SQL`），**迁移 up 与 initialize 兜底引用同一常量** | ✅✅ 漂移物理不可能；测试都不用写；改动机械 |
| C. 兜底直接执行迁移 | initialize 调用单迁移 up | ❌ sea-orm Migrator 版本链限制，存量库不可行 |

### 2.3 推荐方案 B 的落点

1. 三个迁移文件把内联 SQL 改为 `pub const XXX_TABLE_SQL: &str` / `pub const XXX_SEED_SQL: &[&str]`
   （含菜单种子数组）；迁移 up 与 initialize 兜底共用。
2. `initialize/mod.rs` 的三个 ensure_* 删掉手抄 SQL，改引用常量——**净删代码**（估计 -300 行）。
3. 顺带统一：既有 `ensure_perf_indexes` 等旧双写点可按同法逐个收敛（非本轮，登记）。
4. 体量 **S（2 小时内）**，零风险（纯重构，编译期保证），建议 **P1 随下一次后端迭代顺带**。

**结论：方案 B 优于契约测试（漂移从"可测出"变为"不可能发生"），推荐执行。**

---

## 三、L 级远期项：字段级权限 / 大屏设计器

### 3.1 字段级权限（列隐藏/值脱敏，对标 #14）

- **自研方案的真实成本**：字段级权限需要「角色 × 表 × 字段」三维授权 + 序列化过滤 +
  前端动态列。若走 serde 序列化层过滤，每个 VO 都要接入上下文，侵入面大、性能有损。
- **更优方案（推荐）**：**列裁剪而非对象裁剪**——
  1. M1：统一脱敏工具（`utils` 已有 oper_log 脱敏函数，抽为通用 `mask_phone/email/id_card`，
     列表接口按权限对敏感列返回掩码值）——体量 S，立即有价值；
  2. M2：repository 层 `select 列子集`（按角色字段权限配置裁剪 SELECT 列），前端动态列渲染
     ——三层开关对齐 AGENTS.md（平台 config → 套餐 features → 角色），默认全关；
  3. M3：管理界面（角色字段授权矩阵页）——体量 M。
  拆三步后每步独立可用，避免一次性 L 级投入。
- **拍板建议**：M1 可随时做（低风险高感知）；M2/M3 建议等真实需求（开源用户反馈）再排期。

> **【2026-10-03 19:05 执行回填】**福哥拍板：M1/M2/M3 **全部执行完毕**——
> `sys_role_field_perm` 表 + 三层开关（sys_config `sys.fieldPerm.enabled` 默认 false →
> 套餐能力位 `role.field_perm` → 角色授权矩阵）+ sys_user 列表/导出列裁剪（隐藏优先于
> 掩码叠加）+ 矩阵读写 API（4120/4121）+ 前端角色管理"字段权限"矩阵对话框 +
> user 列表动态隐藏列（fieldHiddenReady 门控防闪现）+ 关闭态零行为变化可证伪单测 ×7。
> 脱敏影响面同步补齐：authRole VO、公告已读用户列表。迁移 m20261003_000005_role_field_perm。

### 3.2 大屏设计器（对标 #15）

- **明确建议：不自研拖拽画布**。对标体量（积木报表/JeecgBoot 大屏均为团队年级投入），
  自研 = 无限坑（组件体系/数据集绑定/布局引擎/导出），投入产出比全场最低。
- **更优方案（二选一，均保持「能力全备、默认关」）**：
  1. **集成开源**：评估 MIT 协议的开源大屏（如 DataRoom、datav-vue 系）做嵌入式集成点
     （菜单挂外链或 iframe + 数据集 API 对接），平台侧只做「数据集 API + 嵌入开关」；
  2. **降级为配置化只读报表**：基于现有 ECharts 体系做「图表卡片配置页」（非拖拽、表单配置），
     dashboard 已有雏形，扩为多页签/多布局——覆盖 80% 真实需求，体量 M。
- **拍板建议**：方案 2（配置化报表）作为路线写入能力矩阵；开源集成视用户需求再评估。
  维持「远期」登记但方向从"自研设计器"改为"配置化报表"。

> **【2026-10-03 19:05 路线改写确认】**大屏/报表能力路线正式定为**配置化只读报表**
> （基于现有 ECharts 体系做图表卡片配置页，dashboard 雏形扩展），**自研拖拽画布不做**；
> 开源集成（DataRoom 等）视用户需求评估。方向已同步能力矩阵与对标台账。

---

## 四、汇总排序建议

| 项 | 推荐 | 体量 | 建议时点 |
|---|---|---|---|
| webHook 双轨合并（方案 C） | 做 | M（半天） | P1，独立小专项 |
| 迁移↔兜底单一事实源（方案 B） | 做 | S（2h） | P1，下次后端迭代顺带 |
| 字段级权限 M1（统一脱敏工具） | 可做 | S | P2 |
| 字段级权限 M2/M3 | 缓 | M+L | 等真实需求 |
| 大屏：配置化报表路线 | 方向改写 | M | 远期，替代自研设计器 |
| 大屏：自研拖拽 | **不做** | XL | — |
