# 质量批次 b366（2026-11-28）：JSON id 数组入口的上下限对等 + 提交闸的漏网两处

> 接 b365。本轮做一次"输入边界 × 提交闸"的横向体检：同一语义（**一个 id 列表**、**一次提交动作**）
> 在两条入口上有两套边界，缺的那一侧不会报错，只会以 500 或"重复一次"的形态出现。
> 口径与既往相同：每项先回码取证（`file:line`）→ 至少两案比较 → 取"结构上不可再犯"的落地 → 变异实证。

## 一、立案（回码取证）

### 1.1 JSON 数组 id 入口没有上限，逗号列表有（同一语义两套边界）

`utils::parse_id_list`（`src/utils/mod.rs:60`）在**解析期**就拒绝超过 `MAX_ID_LIST_LEN = 1000`
（`src/utils/mod.rs:26`）的 id 列表，并由 `From<ParseIdListError> for ServiceError`
（`src/common/error.rs:260`）统一翻成 400 `error.common.id_list_too_many`。

而 JSON body 里的 `Vec<i64>` **不经过这个解析器**：

| DTO 字段 | 声明处 | 消费入口 | 落库/SQL 形态 |
| --- | --- | --- | --- |
| `UserAddDto.role_ids/post_ids/dept_ids` | `service/sys_user_service.rs:228-236` | `add_user` | `id_tenant_pairs_by_ids` / `active_id_tenant_pairs` 的 `Column::is_in(ids.to_vec())` |
| `UserEditDto.role_ids/post_ids/dept_ids` | `service/sys_user_service.rs:263-271` | `edit_user` | 同上 + `converge_roles_to_user_tenant` |
| `RoleAddDto.menu_ids` | `service/sys_role_service.rs:66` | `add_role` | `ensure_menus_exist` / `ensure_menus_in_package` 的 `is_in` |
| `RoleEditDto.menu_ids` | `service/sys_role_service.rs:93` | `edit_role` | 同上 |
| `DataScopeDto.dept_ids` | `service/sys_role_service.rs:156` | `update_data_scope` | `sys_role_dept` 逐行插入 |
| `ScimGroupAdminUpsertDto.binding_target_ids` | `handler/sys_scim_group_handler.rs:124` | `admin_update` | `sys_role::Column::RoleId.is_in(targets.clone())` |

失败形态（方言相关，非"理论风险"）：SQLite 超过 `SQLITE_MAX_VARIABLE_NUMBER` 即报
`too many SQL variables` ⇒ 客户端看到 **500 服务错误**，而不是可判定的 400；即便未触限，
把上万个 id 直接塞进一条 `IN` 本身也是一次可被放大的资源消耗。`common/batch_ids.rs:55`
（b283 立案）已经写明"任何把 id 原样塞进 IN 的批量读都必须分片"，这几个入口当时没被纳入。

**同类面已有先例但没推广**：`data_rule_service.rs:97-100`（b339）单独给 `DataRuleDto.role_ids`
设过界（`MAX_BATCH_DELETE_SIZE`），注释也写着"本 DTO 无 garde"——说明"某处加过界"既不会
推广、也不会被记住。

### 1.2 提交闸：`reportBoard` 两个入口 + `flow/designer` 加连线

b152/b140/b231 已经把"同步占闸必须早于任何 `await`"做成了常驻守卫
（`src/utils/busyGateOrder.guard.test.ts`），但它的采集面是**模板里有 `:loading`/`:disabled` 裸标识符绑定**
的页面；下面三处的闸位缺失或错位因此没被看见：

- `views/tool/reportBoard/index.vue:592 saveBoard`：函数只置 `loading`，**从不检查**它；
  两次连点各发一次全量覆盖 PUT 并各弹一条"保存成功"；
- `views/tool/reportBoard/index.vue:533 confirmAddCard`：`await validateForm(...)` 之前没有任何闸，
  两次点击各过校验、各 `addCard`——两张卡片 id 不同（`genCardId`），`validateConfig`
  （`utils/reportBoard.ts:74`）不认为重复 ⇒ 看板里真的出现两张一模一样的卡片；
- `views/flow/designer/index.vue:764 confirmAddEdge`：连闸都没有。加连线是**本地**动作
  （推一条边 + 关窗），没有接口替它兜重复 ⇒ 两条 `from/to` 完全相同的边进图并持久化，
  图上重合，用户看不出哪条多余。

## 二、落地

### B366-1：`utils::ensure_id_list_len` + 六处入口十次接线（结构：与逗号列表同一常量、同一错误类型）

- 新增 `utils::ensure_id_list_len(len) -> Result<(), ParseIdListError>`（`src/utils/mod.rs`）：
  **复用** `ParseIdListError::TooMany` 而不是新造错误——两个入口对"列表太长"必须给同一句
  用户可见文案，否则同一件事在两处有不同的可判定性。
- 接线：6 个服务入口共 **10 次**调用——`add_user` / `edit_user`（各 3 处）、`add_role` / `edit_role`（各 1 处）、
  `update_data_scope`（1 处）、`scim_group_service::admin_update`（1 处，SCIM 错误体走
  `ScimError::new(400, tr!(...))` 保持同一文案）；`data_rule_service::validate_dto` 保留 b339
  的更紧上限（批量写 100），在锁的登记表里注明理由。
- 判据位置：**任何 `await` / 抢闸之前**（非法输入不该占着 RBAC 闸、也不该先算 Argon2）。

方案比较（铁律 4）：

| 方案 | 取舍 | 失败面 |
| --- | --- | --- |
| A. 只加在 handler 层（`Json(dto)` 之后） | 改动少 | 绕过 handler 的内部调用（SCIM 服务、导入链路）不受保护；且 handler 有 7 个入口重复判断 |
| B. 在 DTO 上挂 `#[garde(length(max = 1000))]` | 声明式、自动 400 | 错误文案是 garde 的通用长度文案，与逗号列表的 `id_list_too_many` **不同句**；`ValidatedJson` 覆盖面还要逐个确认 |
| **C（采纳）** | 服务入口一个共享判据 + 复用既有错误类型 | 需要一张登记表防止新字段漏接 ⇒ 由 B366-1 的形状锁补齐 |

### B366-1 配套：形状锁 `handler/json_id_list_cap_guard.rs`

三腿判据（都配合成控制组，防"恒绿"）：

1. **字段面**：全仓 `#[derive(…Deserialize…)]` 结构体的 `Vec<i64>` 字段集合 **必须等于**
   `JSON_ID_ARRAY_FIELDS`（11 条）。新增 JSON id 数组 ⇒ 立红，逼作者决定"要不要界 + 接到哪"；
2. **接线面**：`CAP_WIRING` 逐入口断言 `ensure_id_list_len(` 的**出现次数**（`add_user`/`edit_user`
   各 3 次）——只判 ≥1 会让某一组绑定被静默删掉而锁仍然绿；
3. **单源面**：`pub fn ensure_id_list_len(` 只允许存在于 `src/utils/mod.rs`。

### B366-2：三处提交闸（同步占位 + 模板 `:loading`）

- `saveBoard`：`if (loading.value) return` + 保存按钮 `:loading="loading"`（`loading` 兼作页面遮罩，
  闸覆盖整个请求窗口）；
- `confirmAddCard`：新增 `savingCard` 闸，**置位排在 `await validateForm` 之前**，`finally` 释放，
  确认按钮 `:loading="savingCard"`；
- `confirmAddEdge`：新增 `addingEdge` 闸（同样先占位再校验），确认按钮 `:loading="addingEdge"`——
  这条绑定同时把它拉进 `busyGateOrder` 守卫的采集面，下次谁把闸位挪到 await 之后就会当场红。

## 三、同类横向检索（铁律 3，逐维）

| 维度 | 检索键 | 命中点 | 判定 |
| --- | --- | --- | --- |
| 同一判据（后端） | `pub \w+: (Option<)?Vec<i64>>` 且结构体 `derive(Deserialize)` | 全仓 **11** 个字段（见锁 `JSON_ID_ARRAY_FIELDS`） | 10 个字段本轮接线（6 入口）、1 个 b339 已设更紧的界、其余为同一批字段的不同 DTO（`UserAdd`/`UserEdit`）——**全部**在锁的登记表内 |
| 同一入口（后端） | `parse_id_list` / `MAX_ID_LIST_LEN` / `MAX_BATCH_DELETE_SIZE` | 逗号列表入口 100 余处 | 已受解析期上限保护，无需改动 |
| 同一入口（后端） | `is_in(` 的入参来源 | 仓库层全部 `is_in(` 调用点 | 除本表六处外，其余入参均来自 `parse_id_list`（≤1000）或内部分页批次（≤50k，且已按 `IN_CHUNK` 分片，`sys_user_service.rs:1450`）；不存在第二族“用户可控数组直塞 IN” |
| 同一渲染分支（前端） | `await validateForm(` / `await formRef…validate(` | 16 处 | 13 处已有"同步占位在 await 之前"（b140/b231/b237/b342 已逐个立项）；本轮补 3 处（reportBoard ×2、flow designer ×1）；余下 0 处 |
| 共享工具调用方 | `ensure_id_list_len` | 6 个入口 / 10 次调用（+ `data_rule` 既有 1 处） | 定义单源（锁第 3 腿）；`From<ParseIdListError>` 未新增第二份文案 |
| 提交闸同族复查 | `X.value = true` 后无 `if (X.value) return` 的点击处理器 | 25 处（清理/保存/测试/导入类） | **证伪不成立**：这些点位的置位都在函数体第一句，且绑定 `:loading`，第二次点击落在已渲染的 disabled 按钮上；b152/b140 立案的是"闸位在 `await` 之后"（本轮修的 3 处正是该形态）。其中 `observability` 两处在代码注释里已对本形态做过同一裁决，本轮不重复变更（避免与既有明确决定冲突） |

## 四、验证

| 面 | 命令 | 结果 |
| --- | --- | --- |
| 形状锁（三腿 + 控制组） | `cargo test --lib -- json_id_list_cap_guard` | **6 passed / 0 failed** |
| 行为·边界（1001 项） | `cargo test --lib -- test_add_user_rejects_oversized_id_array_like_comma_list` | **1 passed**：1001 → 400 + 上限文案 + 零写；同一 payload 去掉数组 → 200 |
| 行为·结构（40000 项） | `cargo test --lib -- test_huge_id_array_is_rejected_before_sql` | **1 passed**：40000 → 400（修前 **HTTP 500 `数据库操作失败`**） |
| 工具单测 | `cargo test --lib -- ensure_id_list_len` | **1 passed**（1000 放行 / 1001 拒绝，且与逗号列表同一错误值） |
| 编译与格式 | `cargo check --lib` / `cargo fmt --all -- --check` | 绿 |
| 前端·看板 | `vitest run src/views/tool/reportBoard` | **15 passed**（含 2 个新并发用例） |
| 前端·忙闸守卫 | `vitest run src/utils/busyGateOrder.guard.test.ts` | **5 passed**（采集面 207 个 .vue / 82 个受约束页面 / 违规 0） |
| 前端·设计器 | `vitest run src/views/flow/designer` | **18 passed**（4 个文件） |
| 前端静态 | `eslint` + `prettier --check` | 绿 |

**变异实证**：

- 后端（边界）：删掉 `add_user` 的三行上限判据 ⇒ 1001 项用例判红，回显正是**另一句**文案
  `有 999 个角色不存在或已删除（ID: 3, 4, …）`——证明修前这条路径靠存在性校验"顺带"挡住，
  与逗号列表的 `ID 列表超过上限（最多 1000 项）` **不是同一句话**；
- 后端（结构）：同一变体下 40000 项用例判红，回显 `HTTP 500 {"code":500,"msg":"数据库操作失败，请联系管理员"}`——
  即"超量数组变成 500"的真实形态（SQLite 绑定变量上限），修后为 400 + 上限文案；
- 前端：删掉 `if (loading.value) return` 与 `if (savingCard.value) return` ⇒ 两个新用例各判红；
  把 `addingEdge.value = true` 挪到 `await validateForm` 之后 ⇒ `busyGateOrder` 报 **1 处违规**。
- 还原一律用备份文件覆盖（禁 `git checkout -- <file>`），还原后复跑全绿。

## 五、探针（避免下轮重复立项）

- 上限判据刻意**不复用**到 `data_rule_service`：那里是批量写（规则 × 角色），100 比 1000 更紧，
  放宽等于给"一次请求绑上千角色"开口子；锁的登记表里记着这条理由；
- 前端 `:loading` 与函数内同步闸是**两层**：`:loading` 是用户可见反馈，函数闸是安全边界
  （b133① 的"两处都要有"），新加提交入口照此写；
- 本轮未改 `USER_MAX_*` 之类配额常量、未动分页上限（`MAX_PAGE_SIZE`/`MAX_PAGE_NUM`），
  这些面的既有判据继续有效。

## 六、终态

- 提交：
  - `stepby-axum`：`f78bb5d`（B366-1 + 形状锁）、`b100f43`（移出误入仓的提交信息草稿）、`755a6da`（修 intra-doc 破链）；
  - `stepby-vue`：`f7484db`（B366-2 三处提交闸 + 2 例单测）；
  - 根仓：`b59375f`（台账/CHANGELOG/子仓指针）、`383f987`（lint-staged 备份归档 + dispositions + 基线回填）、`a15a86e`（子仓指针跟上 axum 755a6da）。
- 悬挂审计：vue 提交的 lint-staged 备份 `21865bd1e` 树哈希 = HEAD 整树（diff 0 文件）⇒ 生成归档包装 `3c377333`
  并入 `refs/archive/lint-staged-backups`，dispositions 记逐枚证据后 `--update-baseline`；复跑"无新增不可达提交"。
- 行尾纪律：`eolcheck` 三仓 OK。
