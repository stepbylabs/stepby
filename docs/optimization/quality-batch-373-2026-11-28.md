# 质量批次 b373（2026-11-28）：同一字段的两条入口，边界必须只有一个

> b372 修的是"界面发出去、链路上丢掉了"；本轮修的是**同一条链路上两处判据各说各话**：
> 单条编辑与批量排序对"排序号"的上界不同；本地存储的枚举结果被截断后仍被当成全量展示。
> 两项都不是崩溃级缺陷，但都会让用户在"保存成功"与"保存失败"之间拿到互相矛盾的结论。

## 一、立案（回码取证）

### 1.1 排序号：单条编辑有 999 上界，批量入口没有

| 入口 | 判据 | 1000 / -1 的结局 |
| --- | --- | --- |
| `POST/PUT /system/dept`、`/system/menu`、`/system/role` | `#[garde(range(min = 0, max = 999))]`（`sys_dept_service.rs:55/78`、`sys_menu_service.rs:54/95`、`sys_role_service.rs:56/83`） | **400** |
| `PUT /system/dept/updateSort`、`/system/menu/updateSort` | `DeptSortDto/MenuSortDto` 只有 `length(min = 1)`，`parse_id_list::<i32>` 后**原样写库**（`sys_dept_service.rs:275`、`sys_menu_service.rs:306`） | **200 排序成功** |

前端把差异放大了两档：

- 对话框 `:max="9999"`（role/dept/menu 三页）——比后端宽松 10 倍；
- 表格内联 `el-input-number` **完全没有 `:max`**（dept/menu 的排序列）。

真机后果：内联排序填 5000 → 保存成功；随后点该行「修改」→ 同一个 5000 在对话框里提交被
400 拒绝。同一条记录、同一个字段，两条入口给出相反结论，用户无法判断哪个才是真的。

变异实证（本轮的验收判据）：删掉 `update_dept_sort` 里那一行范围校验，
`PUT /system/dept/updateSort { orderNums: "1000" }` 回 **`{"code":200,"msg":"排序成功"}`**。

### 1.2 文件列表：枚举被硬顶截断，但响应里没有任何信号

`LocalBackend::list` 为控制"每开一页都全量枚举目录"的成本，设了 `MAX_LIST_ENTRIES = 10_000`
硬顶（b349）。截断事实只写在服务端 WARN 里，而 HTTP 响应只有 `{ rows, total }`：

- `total = files.len()` ⇒ 页面把"扫描到的前 1 万条"当成全量总数；
- **筛选发生在截断之后** ⇒ 文件名/类型过滤只能在这 1 万条里找；用户搜一个真实存在的文件会得到
  "暂无数据"，而界面上没有任何一句提示"列表不是全量"；
- S3 后端分页列举**没有**这个硬顶 ⇒ 同一份前端在两种后端下语义不同（本地丢文件、S3 正常）。

顺带抓出一个**真实的 off-by-one**（新判据写出来就红了）：旧实现把"是否到上限"的检查放在
循环顶部，`for entry in read_dir` 里先判 `len >= cap` 再判 `is_file`。于是"恰好 1 万个文件 +
目录里还有一个子目录"会被误报成截断——截断的语义应是"还有**文件**没返回"，不是"目录里还有条目"。

## 二、落地

### B373-1：排序号边界单源（后端）

- 新增 `common/order_num.rs`：`ORDER_NUM_MAX = 999` + `ensure_order_nums_in_range(&[i32])`
  （越界 400，错误信息点名**具体越界值**，新增 `error.common.order_num_out_of_range` zh/en）。
- `update_dept_sort` / `update_menu_sort` 在"非空 / 个数一致"之后统一走这一份校验。
- `garde` 属性宏只接受字面量，因此单条入口保留 `range(..., max = 999)` 字面量；
  两条入口的等价性由**行为测试**钉住（见 §四）：999 通过、1000 与 -1 拒绝，在两条入口上都成立。

### B373-2：排序号输入上限（前端）

- role / dept / menu 对话框 `:max="9999"` → `:max="999"`；dept / menu 表格内联输入补 `:max="999"`。
- 新增守卫 `src/views/sortOrderInput.guard.test.ts`：全仓 `.vue` 里任何绑定 `orderNum` / `roleSort`
  的 `el-input-number` 必须 `:min="0"` 且 `:max="999"`；登记表每个字段必须至少命中一次
  （字段改名后守卫不能恒绿），合成夹具双向自证（缺 max / max 过宽判红，=999 放行，
  非排序字段如 `accountCount` 不误判）。

### B373-3：存储列举截断信号（后端 + 前端）

- `StorageBackend::list` 返回类型 `Vec<StorageObject>` → `StorageListing { objects, truncated }`
  （`storage/mod.rs`）；local 返回真实截断位、S3 恒 `false`（它分页到底）；
  `TracedBackend` / `HotStorageBackend` / 测试用 `MockBackend` 同步签名。
- 本地实现拆出 `collect_top_level_files(dir, cap)`（纯目录遍历，单测可直接注入小 cap）：
  **先确认是文件、再判上限**，修掉 1.2 的 off-by-one。
- `GET /system/file/list` 响应新增 `truncated: bool`；前端适配器把它落到 `listTruncated`，
  表格上方渲染常驻警告「列表与搜索仅覆盖已扫描的一部分」（新 i18n key `file.tip.listTruncated`）。
  文案刻意**不写"1 万"**——上限是后端常量，写进文案就会变成第二份事实源。

## 三、同类横向检索（铁律 3）

| 维度 | 检索键 | 命中点 | 判定 |
| --- | --- | --- | --- |
| 同一判据 | `range(min = 0, max = 999)` | role_sort / dept.order_num / menu.order_num 三个 DTO 共 6 处 | 单条入口全部一致 ⇒ 批量入口对齐到同一常量（1 处新校验，两个 service） |
| 同一入口 | `updateSort` | dept / menu 两个批量端点 | 全部接 `ensure_order_nums_in_range`；role 无批量排序入口 |
| 同一渲染分支 | `el-input-number` + `orderNum`/`roleSort` | dept 对话框+内联、menu 对话框+内联、role 对话框（5 处） | 全部 `min=0/max=999`，由新守卫钉住 |
| 同一渲染分支（排除） | `:model-value` 单向绑定 | `tenant/nav` 的 `orderNum`（`:max="9999"`） | 后端 `TenantNavAdd/EditDto.order_num` **无 garde**，不存在"能填却被拒"的矛盾；该控件是 EP 双向不对称的 `:model-value + @update` 形态，语义独立 ⇒ 本轮不动（不把"数字都改 999"当成机械替换） |
| 共享工具调用方 | `StorageBackend::list` | 生产调用点仅 `file_handler::list`；实现 local/s3/traced/hot/mock；测试 5 处 | 全部改签名；`sys_oper_log` 归档断言同步取 `.objects` |
| 共享工具调用方 | `truncated` 语义 | 导出族 `X-Export-Truncated`（b226） | 复用同一口径："等于上限 ≠ 截断"；导出在响应头、列表在响应体（xlsx 无 body 可放标记） |

补充证伪（检查过、判定不是缺陷）：

- `parse_id_list::<i32>` 对超 i32 的字面量已经 400（`"99999999999"` → 解析失败），
  所以批量入口的真实缺口只有"i32 范围内越界"，不影响"溢出绕过"这条判断。
- S3 的 `list_all` 会翻完 continuation-token，不存在本地那种硬顶 ⇒ `truncated=false` 是事实而非占位。
- `file_handler` 的 `total` 语义保持"已扫描子集内、过滤后的条数"，不改成"磁盘全量"——
  全量数字需要完整枚举，正是硬顶要避免的成本；`truncated` 负责说明它不是全量。

## 四、验证

| 项 | 结果 |
| --- | --- |
| `cargo check --all-targets` | 通过 |
| `cargo fmt --all -- --check` | 通过 |
| `cargo clippy --all-targets -- -D warnings` | 通过 |
| `cargo test --lib common::order_num::` | 2 passed（边界值集合 / 越界点名具体值且 400） |
| `cargo test --lib collect_top_level_files` | 1 passed（3 文件 + 子目录、cap=2 ⇒ 截断；cap=3 ⇒ 不截断；目录不计入；缺失目录空集） |
| `cargo test --lib integration_tests::sys_menu_dept::` | 4 passed（含新用例：单条 1000=400、999=200；批量 1000/-1=400、999 落库；菜单批量同判据） |
| `cargo test --lib integration_tests::file_common::` | 8 passed（文件列表响应含布尔 `truncated`） |
| `cargo test --lib storage::` | **29 passed / 0 failed**（local 全量 + S3 内存回环；`s3_backend_roundtrip_live` 按探活跳过） |
| 前端定向 vitest（`sortOrderInput.guard` + `i18n-keys`） | 2 文件 / 6 例全绿 |
| `vue-tsc --noEmit` / `eslint`（8 个改动文件） / `prettier --check` | 全绿 |
| 变异实证（后端） | 删 `update_dept_sort` 的范围校验 ⇒ 集成用例红，回显 `{"code":200,"msg":"排序成功"}`；`cp`+`touch` 还原后复绿 |
| 变异实证（前端） | role 对话框 `:max` 改回 9999 ⇒ 守卫红（点名 `roleSort`），还原后复绿 |
| 变异实证（自然红） | `collect_top_level_files` 的首版实现（上限检查在 `is_file` 之前）被新单测当场判红 ⇒ 修 off-by-one 后复绿 |

> 按「变化面测试」口径执行；全量闪电测试留待每十轮会话。

## 五、悬挂提交

- 本轮前 `dangling_audit` 为 `合计 27 枚；基线=有`。
- 本轮若前端提交再次产生 lint-staged 备份，按 b372 的归档流程处理（树哈希尺核对 → `commit-tree`
  并入 `refs/archive/lint-staged-backups` → dispositions 逐枚 40 位证据 → `--update-baseline`）。

## 六、提交

- axum：`418cf6a`（15 文件；含 `common/order_num.rs` 新增、存储 trait 与 4 个实现、file handler）
- vue：`d62d2bd`（8 文件；lint-staged 备份 `3411ebd` 树哈希尺 = HEAD 整树，已并入
  `refs/archive/lint-staged-backups`（归档 `44e3fd0`），dispositions 逐枚证据后基线归档 239 → 240）
- 根仓：`5eb5bca`（台账 + CHANGELOG + 租户审计回填 + 子仓指针）
