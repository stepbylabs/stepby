# 质量优化台账 b330（2026-11-25）

## 1 起点与基线

- 起点：根仓 `ce77125` / axum `389a69d` / vue `0ff311d`（b329 已收口，三仓干净、gitlink 一致）。
- 本轮性质：**变化面轮（全量断面 b328 第 100 轮）+ 三路深审（后端缓存一致性 / 前端路由状态 / 门禁基线与测试环境）+ 主审独立回码**。
- 悬挂：23 枚全在基线，无新增。
- 深审报告：后端路 1 个 P0 成立（部门祖先链 REPLACE 全局替换）；前端路 1 个 P2 证伪；门禁路 1 个 P1 证伪。主审独立回码 10+ 方向（参数签名扫读端点 / 全局搜索 / 导出截断 / store 租户残留 / 配置缓存失效 / ip_location 配置写 / 菜单 perms / 平台前缀）全 0 发现。

## 2 复核方法（深审项一律回码坐实）

- 三路深审共 2 候选，逐条回码后 1 成立、1 证伪；门禁候选核心论据与真码相反（见 §4）。
- 成立项带四维度横查 + **真 SQLite 行为测试**（含 id 含 '0' 的后代 victim）+ 形状守卫 + 变异实证。

## 3 逐项落地与四维度横查

### P0　移动部门用全局 REPLACE 改写祖先链 → 祖先串损坏（数据完整性）

**缺陷**：`src/service/sys_dept_service.rs::update_children_ancestors_conn` 用
`REPLACE(ancestors, old_ancestors, new_ancestors)` 批量改所有后代的祖先链。`WHERE`
的 `%,dept_id,%` 虽精确筛出后代（避免 "1" 误匹配 "100"），但 `SET` 的 REPLACE 是
**全局子串替换**：后代 ancestors 里每一处 old 子串都被换。移动顶层部门
（old="0" → new="0,5"）时，孙部门 `ancestors="0,2,10"` 中 "10" 的 '0' 也被替换 ⇒
变成 `0,5,2,1` + `0,5` = **`0,5,2,10,5`**（多出一截）。ancestors 是数据范围/树查询
事实源，损坏后子树归属错乱且已随事务提交（`txn` 内调用），不可自愈。

**修法**（结构化，非补丁式）：祖先链是**有序前缀串**——所有后代 ancestors 必以
old_ancestors 开头（子 = old + "," + dept_id，孙 = 子 + "," + ...）。因此只需换前缀：
```
SET ancestors = new_ancestors || SUBSTRING(ancestors, LENGTH(old_ancestors) + 1)
```
后缀原样保留，不误伤中间同名子串。MySQL 用 CONCAT + CHAR_LENGTH，PG/SQLite 用
`||` + LENGTH；占位符全方言统一（`$1..$4` / `?×4`）。

**四维度横查**：
- ①同一判据：`REPLACE(ancestors` 全仓仅此一处（grep 生产码 0 其它命中）✓
- ②同一入口：`update_children_ancestors_conn` 仅 `edit_dept` 事务内一处调用（`697`），修一处全覆盖 ✓
- ③同一渲染分支：无 UI 分支，纯数据链 ✓
- ④共享工具调用方：`sys_dept_service` 的 `production_src()` 守卫已钉 edit_dept 唯一入口，本轮新增祖先链守卫不改动该工具 ✓

**守卫与测试**：
- 形状守卫 `ancestors_rewrite_replaces_prefix_only_never_global_substring`：生产段禁用 `SET ancestors = REPLACE(` 的 SQL 子句、两方言分支必须各一处 `SUBSTRING(ancestors, …+1)`（下限断言）、带合成反例双向。首版用裸 `REPLACE(ancestors` 与 `count==2` 精确匹配，被本函数**讲历史缺陷的注释**喂饱致两次假红（AGENTS ㊴），改为查 SET 子句形态 + 下限断言后转绿。
- 行为测试 `moving_root_department_rewrites_descendant_ancestors_without_corruption`：真 SQLite 内存库建表，插入顶层(id=2,"0") + 子(id=10,"0,2") + 孙(id=20,"0,2,10")，移动顶层到 id=5 下，回读断言子="0,5,2"、孙="0,5,2,10"（旧形态会变成 "0,5,2,10,5"）。

## 4 证伪与不立项

| 候选 | 来源 | 判定 | 理由 |
|---|---|---|---|
| CacheOverview 裸 visibilitychange 绕失活轴 | 前端深审 P2 | 证伪 | `useChart::resize()` 公共入口已在 283-289 行注释明载"缓存页失活容器 0，任何事件源 resize 会把画布刷成 0×0，轴补在公共入口就不必要求每页记得用自己的通道"——正是为此裸监听设计 |
| tz_column_audit unknown 不算退步 + update-baseline 固化退化 | 门禁深审 P1 | 证伪 | 真码 `regressions()` 是 `if verdict=="local" and prev not in ("local",)`——unknown 会算退步；`update-baseline` 在 problems 非空时明确拒绝重写。agent 描述与真码相反 |
| 读侧租户谓词 / 全局搜索 / 导出截断 / store 残留 / 配置缓存 / ip_location 配置写 | 主审独立回码 | 0 发现 | 全部已单源化+守卫：参数签名横查 4 处 tenant_scope 均有判据、`search_menu` 由 handler 的 system:menu:list 权限门控且 b328 已剔 role 2、截断走 excel.rs:242 单点、logout 清 tenantId/roles/permissions、invalidate_tenant_cache 覆盖 update/delete/batch |

## 5 验证汇总

| 项 | 命令 | 结果 |
|---|---|---|
| 后端格式/编译 | `cargo fmt --all` / `cargo check --lib --tests` | 0 / 0（中途 4 处 SeaORM 2 API 误用与守卫自喂假红均当场修） |
| 祖先链形状守卫 | `cargo test --lib ancestors_rewrite_replaces_prefix_only_never_global_substring` | 1/1 PASS |
| 祖先链行为测试 | `cargo test --lib moving_root_department_rewrites_descendant_ancestors_without_corruption` | 1/1 PASS（真 SQLite） |
| 变异实证 | PG/SQLite SET 改回 `REPLACE(ancestors,…)` | 行为测试精确转红：`left="0,5,2,10,5"`（损坏）vs `right="0,5,2,10"`（正确），EXIT=101，与深审预测逐字一致；还原绿 |
| 文档守卫 | heading / md_table / dup / n_claim / entry_glue | 全过（339 md，无悬空/重号/粘连） |

## 6 终态回填

- **落地 1 项**：P0 部门祖先链改写从全局 REPLACE 改为前缀 SUBSTRING 拼接（sys_dept_service.rs），带形状守卫 + 真 SQLite 行为测试。深审另 1 候选 + 门禁 1 候选 + 主审 10+ 方向全证伪/0 发现。
- **验证**：fmt 0、check 0、clippy 0 warning、形状守卫 1/1、行为测试 1/1（真 SQLite）、变异实证逐字复现损坏串 `0,5,2,10,5`、文档守卫 5 把（339 md）全过。
- **未跑全量**：变化面轮，全量断面 b328（第 100 轮），下一十轮全量另行安排。
- **提交**：stepby-axum → 根仓（台账 + gitlink）。vue 零改动（`0ff311d`）。提交哈希见收口记录。
