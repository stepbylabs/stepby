# DATA_SCOPE_MATRIX：部门数据范围权限单一事实源（2026-10-07）

> 对应审计项 G-05（改判"补缺口"后的文档化交付）。本文是数据范围权限的**唯一权威口径**，
> 与 `TENANT_FILTER_MATRIX`（租户行级）正交叠加：**租户先收窄，部门范围再收窄**（与运算，严防放大）。

## 一、档位语义（sys_role.data_scope，common/data_scope.rs 单一实现）

| 值 | 档位 | 语义 | fail-closed 行为 |
|---|---|---|---|
| 1 | 全部 | 不限（租户内） | — |
| 2 | 自定义 | 角色绑定的部门集（`sys_role_dept` 关联表，结构化 i64） | 关联为空 ⇒ 空集（看不到任何数据） |
| 3 | 本部门 | 操作者 `sys_user.dept_id` 单值 | 无部门 ⇒ 空集 |
| 4 | 本部门及以下 | 操作者部门 + `find_descendant_ids` 递归子孙 | 无部门 ⇒ 空集 |
| 5 | 仅本人 | `create_by/user_id = 操作者` | — |
| 缺失/未知值 | — | **安全失败：限定为本人** | 绝不放大 |
| 无角色 | — | 同上（限定本人） | |
| 超管（user_id=1） | — | 短路返回"全部" | 显式白名单，非旁路 |

多角色取 **min_data_scope（最小可见域）**：`1 > 4 > 3 > 2 > 5`（数值小者可见域大，2 自定义与 3/4 并存时取并集语义由调用方合并——当前实现取数值最小档）。

## 二、双路径（自定义过滤的两条通道）

1. **部门集路径**（主路径）：`sys_role_dept` 关联表 + `resolve_user_data_scope`（sys_role_service）
   → `Vec<i64>` → sea-query **参数化 IN**。结构化数据，**零注入面**。
2. **custom_sql 文法路径**（用户列表专用加深）：`sys_role.custom_sql` 存储片段
   （形如 `status = '0' AND dept_id >= 100`），`common/custom_scope.rs` 白名单解析：
   - `split_and_fragments`：逐字符扫描 + 引号状态机（处理 `''` 转义）切分 AND 子条件
   - `parse_single`：**显式拒绝** `;` `--` `/*` `(` `)` `"` `UNION` `SELECT` `DROP` `DELETE` `UPDATE` `INSERT` ` OR ` 等载荷；
     严格正则文法 `^col op value$`（列名 `[A-Za-z_][A-Za-z0-9_]*`，op ∈ `= != > >= < <= LIKE`，值仅 `'...'` 字符串或整数）
   - **列白名单**：仅 `sys_user` 允许列（`USER_CUSTOM_COLUMNS`：dept_id/user_name/nick_name/phonenumber/email/status/sex）
   - `build_filter`：条件 → sea-query **参数绑定**，绝不拼接裸 SQL；解析失败 fail-closed（忽略过滤或拒绝请求）
   - 写入口径：仅管理员经角色编辑接口写入（permission `system:role:edit` 管辖）

## 三、消费面矩阵（当前接入）

| 查询 | 消费点 | 接入方式 |
|---|---|---|
| 用户列表分页 | sys_user_service（resolve_scope_role_ids + custom_conds） | role_ids 过滤 + custom_sql 文法路径 |
| 用户 authUser 已授权/未授权列表 | sys_role_service L1331/1352 | (scope_dept_ids, scope_user_id) 传 repo |
| 部门列表 | sys_dept_service L201 | min_data_scope |
| 角色详情读取（P0-6） | sys_role_service get_role_by_id | data_scope 过滤 |
| 审批流待办（方案 §7.6） | sys_flow_service L1519/1536 | 部门树 + 本人（复用 min_data_scope） |

**不接入判定**（运营/审计类数据，租户隔离已足够，部门范围无业务语义）：operlog、logininfor、
frontendError、config/dict（系统参数）、job（调度）、file（按上传者归属另有隔离）。

## 四、铁律与测试

- **铁律**：新增"按部门/个人过滤"的列表查询**必须**经 `resolve_user_data_scope`（或复用其产出的
  `(scope_dept_ids, scope_user_id)`），禁止在业务层自写 `data_scope` 判断（口径漂移即权限放大）。
- 单测：`common/data_scope.rs` 内置（min_data_scope 语义 + 未知值 fail-closed）；
  `common/custom_scope.rs` 内置（切分/文法/白名单/build_filter 边界）。
- 集成：跨租户越权（e2e 功能 74）+ 数据范围组合场景回归 `--feature=63-68` 相关链路。
