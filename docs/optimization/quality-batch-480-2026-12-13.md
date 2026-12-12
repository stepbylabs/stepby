# 质量批次 b480：有 `tenant_id` 但不在授权矩阵的表——文档事实源迁进代码

**日期**：2026-12-13
**起点**：b479 已提交（三仓干净）。根仓 HEAD=d08a710 / axum=f8a1e54 / vue=37f30ba。

---

## 1. 立项依据

b479 台账 §5.3 留了 1 项方法论缺口：

> **`Tier2` 侧的同类缺口**：有 `tenant_id` 但集合读未接过滤的表，目前只靠
> `TENANT_FILTER_MATRIX` + 文档对账，**缺"新增带 `tenant_id` 的表必须进矩阵"的强制判据**
> （与 b479 第 1 条完全同构）。

### 1.1 先验证缺口规模（实测，不是推断）

| 项 | 数量 |
|---|---|
| 实体里带 `tenant_id` 列的表 | **48** |
| `TENANT_FILTER_MATRIX` 覆盖 | 38 |
| **不在矩阵** | **13** |
| 其中**连矩阵文档 §4 都没登记** | **10** |

`docs/optimization/tier2-filter-matrix-2026-09-25.md` 的统计表写"36 张表"，
**实际 48 张** —— 文档从建立时就没覆盖全。

### 1.2 逐张核实：10 张"未登记"的表真的安全吗

这是必须做的第一步——**先确认没有真缺陷，再谈机制**。

| 表 | 租户谓词 | 证据 |
|---|---|---|
| `flow_demo_doc` | ✅ | `find_all_page(tenant_scope, data_scope)` 双层过滤 |
| `flow_graph_doc` | ✅ | 随 `flow_demo_doc` 的同一次查询关联收取 |
| `sys_notice_read` | ✅ | `Column::TenantId.eq(tid)`（`repository/sys_notice_read.rs:296`） |
| `sys_oauth_provider` | ✅ | `Column::TenantId.eq(...)`（`repository/sys_oauth_provider.rs`） |
| `sys_op_recording` | ✅ | `Column::TenantId.eq(t)`（`repository/op_recording.rs:91/186/236`） |
| `sys_op_recording_run` | ✅ | `RunColumn::TenantId.eq(tid)`（`:570/643`） |
| `sys_op_recording_step` | ✅ | `StepColumn::TenantId.eq(t)`（`:482`） |
| `sys_recording_command` | ✅ | `Column::TenantId.eq(...)`（`repository/recording_command.rs`，3 处） |
| `sys_report_board` | ✅ | `Column::TenantId.eq(tid)`（`service/sys_report_board_service.rs:696`） |
| `sys_user_credential` | ✅ | `Column::TenantId.eq(tenant_id)`（`repository/sys_user_credential.rs:52/68/146/171`） |

**结论：10 张全部有租户谓词，没有安全缺陷。** 缺的只是**登记**。

> **取证过程中的自我纠错（值得记）**：我第一轮用"实体名 → 文件名"推导
> （`sys_op_recording` → `sys_op_recording.rs`），得出"4 张录制表无租户谓词"的
> **错误结论**。实际仓储是 `op_recording.rs`（三个表共用一个仓储文件）、
> 实体别名是 `RunColumn` / `StepColumn` 而非 `Column`。
> **教训：grep 不到 ≠ 不存在。** 判"有没有某能力"要看数据流出口，
> 不能只看某个命名约定下的文件。

---

## 2. 方案对比（为什么不是"必须进矩阵"）

| 方案 | 问题 |
|---|---|
| A. 强制"带 `tenant_id` 的表必须进 `TENANT_FILTER_MATRIX`" | ❌ 矩阵的语义是"perms → 表 → 档位"，只对有**菜单面**的表有意义。13 张里多数无菜单面，硬塞进去会造出 13 条 `perms` 为空的假条目，且 `is_grantable_perm` 的语义被污染 |
| B. 把文档 §4 搬进代码，做台账 + 双向对账 | ✅ **采用**。与 b479 的 `TENANT_SURFACE_LEDGER` 完全同构，判据可执行 |
| C. 只更新文档（把 10 张补进 §4） | ❌ 文档改动代码时不会红——**这正是 b478/b479 反复修的形态**（承诺写在文档里，没有生效路径） |

**选 B，并额外做一件事**：把文档从"事实源"**降级为"背景说明"**，明确指向代码。

---

## 3. 落地

### 3.1 `TENANT_ID_OFF_MATRIX` 台账（13 条）

```rust
pub struct TenantIdOffMatrixEntry {
    pub table: &'static str,
    pub why: &'static str,        // 为什么无菜单面
    pub read_path: &'static str,  // 具体读路径收窄键（必须点名函数/列）
}
```

与 `TENANT_SURFACE_LEDGER` 的分工必须写清（否则两份台账会被混用）：

| 台账 | 覆盖 | 判据问题 |
|---|---|---|
| `TENANT_SURFACE_LEDGER` | **无** `tenant_id` 的表 | "凭什么不需要 `tenant_id`" |
| `TENANT_ID_OFF_MATRIX` | **有** `tenant_id` 但**不在矩阵**的表 | "凭什么不进授权矩阵" |

两张台账的并集 + 矩阵 = 全库所有表（可双向对账）。

### 3.2 判据 `every_tenant_id_table_is_either_matrixed_or_registered`（三向）

| 方向 | 断言 |
|---|---|
| ① 不漏 | 带 `tenant_id` 的表必须在矩阵里 **或** 在 off-matrix 台账里 |
| ② 不打架 | off-matrix 台账登记的表**不得**同时在矩阵里（两份台账不能各说各话） |
| ③ 不说空话 | `read_path` 必须点名具体函数/列（含反引号 / `::` / `(`）；`why` 长度 ≥ 10 |

第 ③ 条是本轮的设计要点：**"仅按主体键查询"这种话无法核对**，
必须写成「`find_by_user_id` 按 user_id」。这与 AGENTS「台账 why 不得写无法证伪的话」同源。

### 3.3 文档订正

`tier2-filter-matrix-2026-09-25.md` 的统计表加了 b480 订正块：
- 指出"36 张"与"实际 48 张"的差额
- **明确声明本文件不再是事实源**，指向 `TENANT_FILTER_MATRIX` / `TENANT_ID_OFF_MATRIX`
- 说明降级理由（文档改动代码时不会红）

---

## 4. 变异验证（11 条，全红）

`stepby-axum/scripts/verify_b479_tenant_surface_mutations.py` 扩到 11 条，新增：

| # | 变异 | 命中的判据文案 |
|---|---|---|
| M9 | off-matrix 里某表名改成未登记的 | 两条路必须走一条 |
| M10 | off-matrix 里追加一张已在矩阵的表 | 两份台账说不一样的话 |
| M11 | `read_path` 改成"仅按主体键查询" | 没有点名具体函数/列 |

**11/11 全部当场红并命中各自文案，还原后复核复绿。**

### 4.1 变异设计的两处自我修正（都是"命中错断言"）

- **M10 首版用替换**（把 `sys_user_pref` 改成 `sys_user`）⇒ 命中的是"`sys_user_pref`
  未登记"（前一条断言先触发）。改为**追加**才走到"两份台账打架"。
- **M2（b479）首版用 `];` 作锚点** ⇒ 插到了别的常量数组末尾，编译报
  `expected &str, found TenantSurfaceEntry`。改用台账自己的最后一条作锚点。

**教训**：变异必须**只触发目标断言**。若前一条断言先红，测的就不是想测的东西——
虽然也算"判据红了"，但掩盖了目标断言可能已失效。

---

## 5. 变化面测试

| 面 | 结果 |
|---|---|
| `cargo test --lib common::tenant::tests` | 31 passed（含新增 1 条） |
| `cargo test -j 4 --workspace --lib` | 见 §6 |
| 变异验证 | 11/11 全红 |
| `cargo fmt --check` | 0 差异 |
| `md_table_guard` / `doc_heading_guard` | 通过 |

---

## 6. 结论

- b479 留的最后 1 项方法论缺口**已收敛**：文档事实源迁进代码，判据可执行
- **没有业务缺陷**——10 张"未登记"的表全部有租户谓词，缺的只是登记
- 文档从"事实源"降级为"背景说明"：`36 张` 与 `48 张` 的差额说明文档从来就没覆盖全
- 变异验证 11/11 全红；其中 2 条首版"命中错断言"，已改为只触发目标断言

### 6.1 留给下一轮

1. **`ensure_platform` 只有 8 处调用**（`upload_config_handler` 5 / `ai/handler` 3），
   说明平台门控主要靠 perms 清单。哪些"应当"用 `ServiceGuard` 而未用的，可系统性盘一遍。
2. **前端 `useCrudTable` 的 `getList` 清选对本地切片分页**（非服务端分页）的语义
   是否需要区分——b479 只核了 `reserve-selection` 那 6 个页面，本地切片分页未查。
