# 质量批次 b433：回收站（软删恢复）—— 从"删除不可逆"到"删了还能拿回来"

> 立项日期：2026-12-01 · 变化面轮（每十轮全量，本轮非全量）
> 结论：**新增一个真实能力**（26 张软删表里 22 张可恢复），并把三条"落地过程被抓出来"的
> 缺陷一并闭环。零挂账。

---

## 一、立项：删除按钮就在每一行右侧，而它是不可逆的

全仓有 **26 张带 `del_flag` 的表**，删除一律是"置标记 + 改名释放唯一键"
（`common/soft_delete_key::freed_key`）。改造前**没有任何恢复入口**。真机取证（改造前）：

```text
POST   /system/role  {"roleName":"b433角色","roleKey":"b433rk"}   → 200
DELETE /system/role/2050                                          → 200
GET    /system/role/list?roleKey=b433rk                           → total=0     ← 界面上"没了"
直查库：role_id=2050, del_flag='2', role_key='b433rk_deleted_2050'             ← 数据还在
```

使用者手里的替代路径全都不成立：

| 替代路径 | 为什么不行 |
|---|---|
| 重建同名 | 得到**新主键**；`sys_role_menu` 授权、用户绑定、审计链上的旧主键关联全部悬空，等于重配一遍 |
| 管理端改库 | 需要登服务器，开源使用者没有这个权限 |
| 整库回滚 | 用一条误删换掉整段业务数据 |

这是"开源大而全"定位下最显眼的能力缺口——**能力缺失**而不是体验瑕疵。

## 二、实现（4 个端点 + 1 张登记表 + 1 个前端页面）

| 端点 | 权限键 | 语义 |
|---|---|---|
| `GET /system/recycle/tables` | `system:recycle:list` | 当前视角可用的分类（租户看不见平台专属表） |
| `GET /system/recycle/list` | `system:recycle:list` | 某张表的软删行分页列表（名称/主键/删除时间） |
| `POST /system/recycle/restore` | `system:recycle:restore` | 批量恢复，回 `{restored, skipped[], renamed[]}` |
| `POST /system/recycle/purge` | `system:recycle:purge` | 批量彻底删除（**只作用于软删行**） |

**登记表**（`service/recycle_service.rs`）：

- `RECYCLE_TABLES`（22 张）：表名 / 主键 / 展示列 / 租户列 / 改名列表 / 上级引用 / 是否平台专属；
- `EXEMPT`（4 张，逐条给理由）：`sys_tenant`（已有专用恢复链路，连动 status/域名/目录）、
  `sys_tenant_menu`（Revive 语义）、`sys_oauth_consent`（管理员不得替用户复活授权）、
  `sys_user_credential`（策略登记为 Physical，没有软删行）。

判据 `every_soft_delete_table_is_recyclable_or_exempt` 按**真实 schema**（`migrated_db()` 连库
枚举 `del_flag` 列）双向对账：实际 ⊆ 登记 ∪ 豁免，且登记 ∪ 豁免 ⊆ 实际。单向是不够的——
只查前者会放过"登记了已删除的表"（历史垃圾），只查后者会放过"新增软删表但没人登记它"
（b428 的教训：`sys_job`/`sys_scim_group` 不在采集面内，于是"残留为 0"一直被当成事实）。

### 四条不显然的设计约束

1. **标识符只来自常量登记表**：路径参数 `table` 只做**精确等值查找**（`lookup`），
   查不到即 404；`identifier_is_safe` 在构造 SQL 前再拦一次（`sys_user; DROP TABLE` 形态有控制组用例）。
2. **读侧与写侧共用同一租户谓词**（AGENTS 铁律 1）：`scope_predicate` 是唯一生成处，list /
   restore / purge 三处都调用它；租户视角遇**没有租户列**的表一律 403，**不得**退化成"不过滤"。
3. **恢复要反解删除时改的名字**：`split_freed_key` 反解，且要求反解出的主键 == 本行主键
   （否则这个值不是本次删除写的，不猜）；目标值被在用行占用、或同批次两条要恢复成同名 ⇒
   逐条跳过并**点名该值**（不做"让唯一索引抛 500"这种把数据问题变成故障的处理）。
4. **上级仍在回收站不恢复**（`sys_dept`/`sys_menu` 自引用树，`sys_dict_data`→`sys_dict_type`，
   `sys_report_sub`→`sys_report`，`flow_graph_doc`→`flow_definition`）：否则产生"父级列表里
   查不到、却仍占着唯一键"的隐形孤儿。同批次整枝恢复按**轮次推进**（每轮至少推进一层），
   故 `restore([父, 子])` 一次调用即可成功，而真孤儿会被如实报出。
5. **彻底删除要连带清掉数值外键关联行**：软删时刻意保留 `sys_role_menu` / `sys_user_role` /
   `sys_user_post` / `sys_tenant_menu`（恢复后授权与绑定要跟着回来），所以"物理删除父行"
   之后它们会变成指向不存在主键的孤儿。孤儿不参与鉴权（perms 来自 `sys_menu` join），
   但是**静默数据债**。`purge` 因此在同一事务内、**且只在父行真的删掉时**清这些行。
   字符串外键（`dict_data.dict_type`）刻意不级联：同名类型可能已被重建，按值删会连带
   毁掉新类型的数据——那些行仍可各自从"字典数据"分类里单独彻底删除。

### 两个真机才暴露的形态问题（改完立刻复验）

| 现象 | 根因 | 修法 |
|---|---|---|
| 列表显示 `b999probeuser_deleted_5428` | 展示列本身就是被改名释放的唯一键 | `list` 里对"展示列 ∈ 改名列表 且 反解主键 == 本行主键"的值反解回原名（附反向用例：真名字含 `_deleted_999` 但不属本行 ⇒ 不改写） |
| 删除时间显示得像"没转时区" | 库里是朴素 UTC 文本（可能带纳秒），前端 `parseTime` 只在看到 `T` 时按 UTC 解析 | `to_utc_iso` 归一成 `YYYY-MM-DDTHH:MM:SSZ`（认不出来的原样返回，不伪造时刻） |

### 前端

`views/system/recycle/index.vue`（分类选择 + 名称搜索 + 多选恢复/彻底删除 + 结果弹窗）
按本仓既有纪律接线：`createLatestGuard` 取票判票、`pageAfterEmptyResult` 删空回退、
占闸早于任何 `await`（含确认弹框）、`v-hasPermi` 控制按钮、`parseTime` 渲染时间、
失败态与"暂无数据"可区分。彻底删除走 `ElMessageBox.confirm` + 结果 toast。

## 三、落地过程被既有锁抓出的三处（都属"新能力没接进现有体系"）

1. **`menu_perm_contract` 红**：`system:recycle:list/restore/purge` 不在 `sys_menu.perms` 里
   ⇒ 这三项能力**任何角色都授不了**（超管靠 `*:*:*` 侥幸可用）。
   根因：只写了启动兜底 `ensure_recycle_menu`，而集成测试的隔离库**只跑 `Migrator::up`**
   + 少数 `ensure_*`，不跑 `run()` 的菜单段。
   修法：新增迁移 `m20261201_000002_recycle_menu` 建菜单，启动兜底复用迁移的
   `menu_seed_bodies()`（SQL 文本只在迁移里定义，两处只差方言幂等外壳）。
   顺带修掉一个真缺陷：兜底原先"菜单已存在即 `return Ok(())`"，而全新库先跑迁移再跑兜底
   ⇒ **`common` 永远拿不到只读入口**。现在授权单独判存在性（`sys_role_menu` 计数），幂等。
2. **`api_contract_guard::raw_sql_decoding_must_not_fold_errors` 红**：回收站服务是纯原生 SQL
   读取方（10 处 `raw_cell::` 消费点），必须登记进 `RAW_CELL_WIRING`（条数断言 18 → 19）。
   漏登记＝这批解码点没有判据盯着，下一条"把 `Err` 折成默认值"会静默通过。
3. **`initialize::tests::fallback_harness_covers_all_ensure_calls_in_run` 红**：新增的
   `ensure_recycle_menu` 未被 `run_all_initialize_fallbacks` 覆盖（该 harness 按 `run()` 原始
   顺序重放兜底，用于 schema 等价性总锁）。已按同序补在治理调用之前。
4. **`json_id_list_cap_guard::every_json_id_array_field_is_registered` 红**：`RecycleIdBody.ids`
   是新增的 `Vec<i64>` 入口，必须登记进 `JSON_ID_ARRAY_FIELDS` + `CAP_WIRING`。
   这轮同时把"上限判据"分层写清：① 全局硬上限走单源 `utils::ensure_id_list_len`
   （`MAX_ID_LIST_LEN` = 1000，防参数个数打爆驱动/内存）；② 本入口业务上限
   `MAX_BATCH_DELETE_SIZE` = 100（与批量删除同源，恢复结果要逐条列原因，1000 行等于
   一份人读不完的列表）。两层各有一条接线判据，删任一层都会红。
5. **`openapiaudit` 红**：4 个端点有 `#[utoipa::path]` 但没进 `docs.rs::ApiDoc` 的
   `paths(...)`/`schemas(...)` ⇒ 文档出口里看不见它们（客户端 SDK 会漏掉整个能力）。
6. **`sensit` 红**：新写面没有自有档位，回落全局 `*`。已登记：`/system/recycle/restore`
   （10 桶 / 0.1 每秒）、`/system/recycle/purge`（3 桶 / 0.02 每秒，与备份恢复同档——
   不可逆的物理删除面）。

另外四处**前端守卫**在首次全量 vitest 时红，全部是"新页面没接既有纪律"：
`latestRequest.guard`（缺竞态守卫与删空回退）、`busyGateOrder.guard`（占闸晚于 await）、
`confirmActionGate.guard`（弹框后出网前无同步占闸）、`svgMenuIcons.guard`（菜单图标
`delete` 不在精灵图里 ⇒ 侧边栏空白）。逐条按判据的要求改实现，未放宽任何判据。

## 四、同类横向检索（四维）

| 维度 | 检索键 | 命中 | 判定 |
|---|---|---|---|
| 同一判据 | `del_flag = '2'` 写死 | 28 张表里 `sys_*` 用 `'2'`、`flow_*`/`report_dataset` 用 `'1'`（b428 已记录） | 回收站一律用 `del_flag <> '0'` 作为"已删除"，写死任一个都会让一半表在回收站里恒空 |
| 同一入口 | `freed_key` 改名点 | 11 个调用点（user/role/dict_type/job/post/report/scim_group/tenant/tenant_domain/flow_definition/report_dataset/dashboard） | 全部纳入对应表的 `unrename`；`sys_tenant` 走自有恢复链路 ⇒ 进 `EXEMPT` 并写明理由 |
| 同一渲染分支 | 时间列渲染 | 新页面用 `parseTime`（b428 守卫同款） | 合规；顺带确认后端出 ISO+Z，否则 `parseTime` 会按本地解释 UTC |
| 共享工具 | `soft_delete_policy::Policy` 的 19 条登记 | 与回收站登记表是**两份清单**：前者管"删除时怎么释放唯一键"，后者管"怎么把人拿回来" | 不合并（职责不同），由 `every_soft_delete_table_is_recyclable_or_exempt` 保证「有 `del_flag` 的表」这个更高层的面**不漏** |
| 共享工具（前端） | 菜单图标名 | `delete` 不在精灵图（`src/assets/icons/svg/`） | 改 `history`；并把本地库已建的那行同步修正 |

## 五、验证

| 项 | 结果 |
|---|---|
| `service::recycle_service` 单测 | **15 passed**（登记表形状、真实 schema 双向对账、注入控制组、租户三态、分类裁剪、反解、时间归一、列表原名、恢复往返、冲突、整枝、孤儿、租户隔离、purge 边界） |
| 真机探针 `realtime_probe.py recycle` | **15 条断言全 PASS**（删→可见→恢复反解→冲突逐条说明→彻底删除→幂等→自清理） |
| 真机 UI | 页面渲染正常（截图）；期间发现并修掉"显示改名值"与"时间口径"两处 |
| `menu_perm_contract` / `api_contract_guard` / `initialize::tests` | 3 / 22 / 46 passed |
| 前端跨仓守卫 `recycleTables.guard.test.ts` | 5 passed（含变异：删一条词条 ⇒ L2 立刻红，还原后复绿） |
| 全量 vitest | 见 §六 |
| 门禁电池 | 见 §六 |

## 六、门禁与全量结果

| 项 | 结果 |
|---|---|
| 门禁电池（131 把） | **PASS 125 / FAIL 0 / UNRUN 6**（`docdelta` 是提交后设计内 UNRUN；`actgate`/`backendlog`/`operlog`/`endpcov`/`clickfail` 需浏览器套件先产出记录，与 b431/b432 同批） |
| 全量 `cargo test --lib` | **3028 passed / 0 failed / 1 ignored**（334.95s） |
| 全量 `vitest run` | **366 文件 / 3316 用例全绿** |
| `cargo clippy --all-targets` | 0 warning |
| `cargo doc -D warnings` | 通过（顺带修掉 1 处 `private_intra_doc_links`：`//!` 文档里链到私有项会直接 fail） |
| 真机 | `realtime_probe.py recycle` 15 条全 PASS；`flows`/`queryvalues`/`paging` 全 0 FAIL；UI 端到端（页面恢复 + 结果弹窗 + 删除时间按本地时区渲染） |

**本轮初次跑电池时红了 2 把**，都是"新增能力带来的计数漂移"，逐条确认合理后才刷新：

- `manualnum`：`AGENTS.md` 写敏感限流档位 67 条，代码实测 69 条（本轮 +2）⇒ 改文档为 69。
- `linkaudit`：routes 450→454、apis 364→368、pages 134→135（正是本轮的 4 端点 + 1 页面），
  L1 dangling-api / L2 orphan-table 均 0 ⇒ `--baseline` 刷新并在提交信息里记录原因。

## 七、已知边界（不是缺陷，附为何不是）

- **`purge` 不进 `common::resource_gate`**：它是单条 `DELETE … WHERE pk IN (≤100)`，被
  `MAX_BATCH_DELETE_SIZE` 与 `garde` 双重限制，不构成"耗时/重资源入口"；加进闸会让
  `ENTRY_COUNT`/接线等式无谓扩员。
- **恢复不改写 `create_by`/`create_time`**：只更新 `del_flag`、被反解的唯一键与
  `update_by/update_time`（写操作者语义），审计链因此能区分"谁恢复的"。
- **`sys_tenant` 不在回收站**：它的恢复要连动停用态、到期时间、租户管理员目录与域名，
  通用恢复只会造出"能登录但目录残缺"的半恢复租户——见 `EXEMPT` 第 1 条理由。
- **恢复不保证名字逐字等于删除前**：`freed_key` 按列宽截断过（`varchar(30)` 删 30 字符的名字
  只剩 20 字符），丢失部分不可逆。故 `renamed[]` 把实际写入值回给前端并在弹窗里提示核对。
