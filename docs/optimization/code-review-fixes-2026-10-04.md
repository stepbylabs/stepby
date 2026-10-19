# 代码审查修复轮（2026-10-04）

> 三路并行 review（后端域 / 前端域 / 领域语义）发现的缺陷全量修复记录。
> 原则：真实实现（零占位/零 TODO/零 mock）、每项修复同步核对影响面、
> 修复后补齐回归测试锁死契约。

## 一、后端修复（stepby-axum）

### 1.1 P0 · alertEval 调度断链

- **现象**：`register_alert_eval_task`（sys_alert_service.rs）零调用方，告警评估引擎从未被调度——
  告警规则只落库不评估，整条告警链路静默失效。
- **修复**：`src/scheduler/mod.rs` 在 cleanup_expired_logs 之后补注册
  `Job::new_async("30 * * * * *", alert_eval_once)`，克隆批次提前构建（db/store/config）。

### 1.2 P1 · 字段权限矩阵跨租户 role_id 枚举

- **现象**：`get_matrix`/`save_matrix` 未校验目标角色归属，租户管理员可枚举自增 role_id
  读写**他租户角色**的字段权限配置。
- **修复**：`sys_role_field_perm_service.rs` 新增 `ensure_role_tenant_allowed`（404 语义，
  不区分"不存在/越权"防探测；平台操作者 tid=0 恒放行），两个矩阵端点全部接入。
- **顺序契约**：开关链校验（403）必须**先于**资源归属校验（404）——能力位缺失时功能未开通，
  不得被资源 404 抢先。契约测试 `tenant_without_capability_is_blocked` 锁死该顺序。

### 1.3 P1 · 审计链乱序写入形成分支链

- **现象**：链锁（SETNX）只保证互斥、不保证写入顺序与 oper_id 一致。并发下若日志 A(id=5)
  的 attach 晚于 B(id=6) 执行，A、B 都会挂到 id=4 上（`find_prev_chain_hash` 语义是
  `oper_id < 当前` 的最大非 NULL），形成**分支链**；`verify_chain` 按 id 升序重算必在
  第二条分支上误报"篡改"。
- **修复**：
  - `repository/sys_oper_log.rs` 新增 `exists_later_chained(oper_id)`：是否存在
    oper_id 更大且已写链的行；
  - `attach_chain_hash` 锁内（查前驱之前）命中守卫即降级 `Ok(None)`——本条 chain_hash
    留 NULL，链在非 NULL 子序列续写（与锁抢占耗尽的降级语义一致，校验端跳过 NULL 行）。
- **新增回归测试**（真实 sqlite 迁移库 + LocalStore 共享态，零 mock）：
  - `chain_in_order_write_links_and_verifies`：顺序写链 → 全链 valid / checked=2；
  - `chain_out_of_order_write_degrades_to_null_and_verify_skips`：乱序降级 NULL、
    库内不回写、verify 跳过 NULL 后子链 valid；
  - `chain_verify_detects_tampered_hash`：真实篡改库内 chain_hash → verify 失败并
    定位 `broken_at_oper_id`。

### 1.4 P2 · AK nonce 槽位键未绑定凭据命名空间

- **现象**：nonce 键为全局 `ak:nonce:{nonce}`，攻击者可用已知 nonce 抢占**其他凭据**的
  槽位制造误拒（跨 AK nonce 槽位占用）。
- **修复**：键收敛为 `ak:nonce:{access_key}:{nonce}`（`nonce_key_for` 纯函数 + 单测
  `test_nonce_key_binds_access_key_namespace` 锁死命名空间契约）。

### 1.5 user.updated 事件投递租户口径

- **现象**：事件 tenant_id 取自操作者——平台管理员（tid=0）编辑租户用户时，事件被投递到
  平台租户的回调，目标租户收不到。
- **修复**：`sys_user_handler.rs` 的 event_tenant_id 改取**目标用户**所属租户。

## 二、前端修复（stepby-vue）

### 2.1 P1 · desensitize 指令缺已脱敏基线（updated 二次处理）

- **根因**：`beforeMount` 写入脱敏结果后**未记录 `_desensitized` 基线**。每次 `updated`
  （父组件任意重渲染触发）读到 textContent = 已脱敏文本 ≠ undefined → 误判为
  "新原文"重跑脱敏。
- **真实验证后的影响面**（测试实测定性，修正 review 初报）：各规则对自身输出**幂等**
  （email `a****@x` 重跑不变、address `min(len-6,10)` 封顶后长度不变），显示值侥幸无损；
  真实破坏是 ① `_rawContent`（原始内容仅存内存契约）被已脱敏值**污染**；② 每次 patch
  **冗余重算**；③ 行为依赖规则幂等**巧合**——规则一旦调整为非幂等立即劣化为数据破坏。
- **修复**：`beforeMount` 补 `dEl._desensitized = masked` 基线；`updated` 以基线区分
  "文本未变（短路跳过）"与"数据更新（重脱敏并刷新基线）"。
- **新增单测**（`src/directive/common/desensitize.test.ts`，9 用例）：
  - 规则层：六规则输出形态（含中文码元语义：address `substring(0,6)` = 前 6 字）、
    **幂等性锚定**（email/address/phone/idCard/bankCard/name 六例）；
  - 指令层：beforeMount 基线记录、同数据多次 updated 零扰动且 `_rawContent` 保持原文
    （email/address 双规则）、数据变化时重脱敏并刷新基线、对象参数形态不受影响。

### 2.2 P1 · webHook 事件目录下拉不全

- **根因**：订阅表单/测试发送下拉复用事件目录**第一页**分页数据（pageSize=10 且
  首载后置 `eventCatalogLoaded` 不再拉取），事件目录超一页时下拉选项缺失。
- **修复**：下拉数据源与目录对话框脱钩——新增 `eventOptionsFull` 全量拉取
  （pageSize: 500，事件目录为系统级枚举量级有限），setup 即加载；目录对话框保持分页展示。

## 三、验证矩阵

| 项 | 结果 |
|---|---|
| 前端 `vue-tsc --noEmit` | EXIT=0 |
| 后端 `cargo check` | EXIT=0 |
| 后端 `cargo clippy --all-targets -- -D warnings` | EXIT=0（零警告） |
| 后端 `cargo test --lib` | **1175 全绿**（基线 1171 + 新增 4：链集成 3 + nonce 键 1） |
| 前端 vitest 全量 | **880 全绿**（基线 871 + 新增 9） |
| e2e main.mjs 集成链 | 事件目录 API 已按 pageSize=50 拉取，无需改动 |

> 测试编写期踩坑记录：① 集成测试须在 `movedb` 后用 `ChainPayload::from_model(库内行)`
> 构建 attach 端负载——与 verify 端同口径，链哈希才能闭合（`from_parts(内存样例)` 口径
> 不一致会全链误报断裂）；② 后台跑 `cargo test` 会撞 120s 超时（无汇总输出即被杀），
> 全量测试须前台阻塞执行；③ 2 个 integration 在并行高峰出现共享态瞬时超时
> （fail-closed 设计的正常表现），复跑即过。

## 四、提交

| 仓库 | 提交 | 内容 |
|---|---|---|
| stepby-axum | `5025ba9` | 安全审查轮修复五处（本记录 §1） |
| stepby-vue | `4f59f9d` | 脱敏基线 + 事件目录全量（本记录 §2） |
| stepby（根） | `f4c7eec` | gitlink ×2 + graphify 同步（21275 nodes / 45660 edges） |
| stepby-axum / stepby-vue / stepby（根） | 本轮补测提交（见 git log） | 回归测试（链集成 ×3、nonce 键 ×1、desensitize ×9）+ 本文档 |

## 五、遗留与说明

- **push 三平台须在用户终端执行**（git.exe 被安全软件挂钩，非交互通道无法完成凭据流程）：
  axum 领先远程 5 提交、vue 领先 7 提交。
- `stepby-logo.miora` / `stepby-logo_assets/` 为根仓未跟踪外来文件，未纳入本轮提交。
