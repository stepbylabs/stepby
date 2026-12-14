# 质量批次 b485：导出排序与列表同源（告警规则 / 审计变更）

**日期**：2026-12-15
**起点**：b484 已提交，三仓 clean。根仓 `24e70c5` / axum `bdebef3` / vue `5371a7c`。
**立项来源**：b484 台账「下一轮建议」+ 全仓 `export_*` 服务扫描 + 告警/审计页面排序链路复核。

---

## 1. 立项依据

### 1.1 基线断面

| 断面 | 结果 |
|---|---|
| 视图可达性 / 孤儿 | 151/151 / 0 |
| 权限键 / OpenAPI / 敏感端点 | 基线审计全 PASS |
| 指标文档覆盖 / 恢复缺口 / if-let 折叠 | 全 PASS |
| 时区与 DB 状态 | `tzaudit` / `dbstate` PASS |
| 本轮全仓导出服务 | 20 个 `export_*`；其中 14 个收 `QueryDto` |

### 1.2 扫描结论

告警与审计页都支持 `sortable="custom"`，`useCrudTable` 会把 `orderByColumn` / `isAsc`
同时用于列表与导出参数；但后端两个导出服务收到 DTO 后没有解析排序白名单：

- `SysAlertService::export_rules` 固定 `find_all_filtered` → `id DESC`；
- `SysAuditChangeService::export_changes` 同样固定 `id DESC`。

其余 12 个收 `QueryDto` 的导出服务（config / dict / job / logininfor / operlog / post /
role / user / webHook）都已接 `PageDomain::from + resolve_column`。这两个是同一判据的
漏网副本：**页面按名称/表名排序，导出的文件却按 id 倒序，且没有任何提示**。

---

## 2. 修复总览

| # | 项 | 严重度 | 判据 |
|---|---|---|---|
| F1 | 告警规则导出忽略 `orderByColumn/isAsc` | P3（契约/体验一致性） | `export_rules_honours_sort_whitelist` |
| F2 | 审计变更导出忽略 `orderByColumn/isAsc` | P3（契约/体验一致性） | `export_changes_honours_sort_whitelist` |
| F3 | 未来新增 `export_*` 可能再次漏接排序 | P2（判据缺失） | `export_query_services_honour_sort_whitelist` 全服务扫描 + 合成控制组 |

**设计取舍**：排序解析不复制一份新逻辑，直接复用列表路径的 `PageDomain::from` 与
`sort::resolve_column`；仓储导出方法增加 `sort` 参数，并在有排序时仍以 `id DESC`
作为同值行的稳定次序。这样"列表能排的列，导出一定能排"，未命中的列继续回退 `id DESC`。

---

## 3. 落地细节

### F1 / F2：导出复用列表排序

`sys_alert_rule.rs` / `sys_audit_change.rs` 的 `find_all_filtered` 增加
`sort: Option<SortOrder<Column>>`：

```text
Some(s) => query.order_by(s.column, s.dir).order_by_desc(Column::Id)
None    => query.order_by_desc(Column::Id)
```

服务侧不再自己判断，直接复用列表的同一份 `SORTABLE_COLUMNS`：

```text
let page = PageDomain::from(&query);
let sort = page.order_by_column.as_deref().and_then(|prop| {
    sort::resolve_column::<Entity>(prop, SORTABLE_COLUMNS)
        .map(|col| SortOrder::new(col, sort::parse_direction(page.is_asc.as_deref())))
});
```

告警仓储的调用点只有 `export_rules`，审计仓储的调用点只有 `export_changes`；
改签名后全仓编译通过，没有第三处调用点。

### F3：新增排序接入静态锁

`api_contract_guard.rs` 新增 `export_query_services_without_sort`：

- 采集面 = 全部生产 `src/service/*.rs`；
- 找出所有签名含 `QueryDto` 的 `export_*` 服务；
- 函数体必须同时出现 `PageDomain::from(` 与 `resolve_column`。

判据带合成双向控制组：缺排序的 `export_bad` 必须被抓，带排序的 `export_good`
不得误报；同时用 `require_volume` 证明采集面不是空集。

---

## 4. 同类横向检索（四维）

### 4.1 同一判据

全仓 `pub async fn export_*` 扫描（20 个）：14 个收 `QueryDto`，12 个原本已接排序；
只有告警与审计两个漏网，已连带修复。其余 6 个（脚本 / 备份 / 流程导出）签名不含
`QueryDto`，不适用排序参数。

### 4.2 同一入口

- 告警：`list` 与 `export` 都走 `SORTABLE_COLUMNS` + `parse_direction`；
- 审计：`get_change_page` 与 `export_changes` 都走同一组 `SORTABLE_COLUMNS`；
- 前端两个页面都通过 `useCrudTable` 的 `handleSortChange` 写入 `queryParams`，
  导出参数从同一 `queryParams` 取值，没有第二套排序状态。

### 4.3 同一渲染分支

告警页与审计页的表格列均已有 `sortable="custom"`，导出按钮不另建查询对象；
本轮无前端改动，避免把后端已同源的参数再复制一份。

### 4.4 共享工具的全部调用方

`find_all_filtered` 在本轮只被告警/审计两个导出服务调用；改签名后全仓
`cargo test --lib export_` 134 条通过，未出现第三个调用点。`sort` 的解析仍集中在
`common::sort`，未新增第二份方向/列白名单实现。

---

## 5. 验证

| 项 | 结果 |
|---|---|
| `cargo test --lib export_` | **134 passed / 0 failed** |
| `cargo test --lib sort_whitelist` | **3 passed / 0 failed** |
| `cargo clippy -j 4 --workspace --all-targets -- -D warnings` | **PASS**（1m51s） |
| `cargo fmt --all -- --check` | **PASS** |

**变异验证**：把两个仓储的 `Some(s) => order_by(...)` 改成忽略 `s` 的
`order_by_desc(Id)` 后，`honours_sort` 两条行为测试**同时变红**
（`0 passed; 2 failed`，退出码 101）；脚本以 `read_bytes` / `write_bytes`
还原并逐字节核对 SHA256（`RESTORE_OK`）。首版脚本按文件全局替换时命中 2 处
（分页 + 导出），已收紧到 `find_all_filtered` 函数区间，避免误伤分页路径。

---

## 6. 真机探针

新后端二进制（8080，PID 5884）上：

- `POST /monitor/alert/export`，表单 `orderByColumn=name&isAsc=asc`：
  导出 xlsx 的名称列顺序为 `b485-alpha → b485-mu → b485-zeta`；
  三条探针规则用后已通过 `DELETE /monitor/alert/{ids}` 清理，DB 残留 0。
- `GET /system/audit-change/export?orderByColumn=table_name&isAsc=asc`：
  导出 CSV 共 2732 行数据，表名列 `sorted == True`，首段 `gen_table`、末段
  `sys_web_hook`。
- 两个导出都经过真实鉴权、真实 Excel/CSV 生成路径；不是 mock。

---

## 7. 下一轮建议起点

- 检查其余导出 DTO 的 OpenAPI 是否仍暴露 `pageNum/pageSize`（本轮只修排序语义，
  未改导出 DTO 形状；`LenientForm` 仍会忽略这些字段）。
- 复核 `sys_alert` / `sys_audit_change` 的前端导出是否需要在失败时展示“排序已应用”
  的额外提示（当前无提示是设计取舍，不是缺陷）。
- 继续按每 10 轮一次全量测试的节奏，下一轮只覆盖变化面。