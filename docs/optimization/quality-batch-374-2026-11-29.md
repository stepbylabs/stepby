# 质量批次 b374（2026-11-29）：排序号语义的漏网通道——横向检索的采集面盲区

> b373 收口"排序号 ≤ 999"时，同类检索按"**已有** `range(0..=999)` 判据"找同类；
> 本轮证明这个采集面本身有盲区：同语义却**判据更弱或缺失**的通道全部漏网。
> 五条通道四种口径，"保存成功但另一入口拒绝"的矛盾在其它表上一字不差重演。

## 一、立案（回码取证）

盘点全仓排序号家族字段（`*_sort` / `order_num` / `display_order` / `sort`，service 层 DTO）：

| 通道 | b374 前的判据 | 位置 | 矛盾 |
| --- | --- | --- | --- |
| `dict_sort`（add/edit） | `#[garde(range(min = 0))]` 无上界 | `sys_dict_service.rs:157/186` | UI 能存 20 亿 |
| `post_sort`（add/edit） | 同上 | `sys_post_service.rs:74/92` | 同上 |
| OAuth `display_order`（upsert） | `#[garde(skip)]` | `sys_oauth_service.rs:296` | 前端 `:max="9999"`，后端无界 |
| 租户 `order_num`（add/edit） | **整个 DTO 无 garde derive**（`TenantAddDto`/`TenantEditDto` 连 `Validate` 都没有，服务层也不调 `i18n::validate`） | `sys_tenant_service.rs:759/799` | 前端已被 b373 守卫钉 `:max="999"`，API 却无界——**前端承诺了后端不 enforce 的契约**；值实际落根部门 `sys_dept.order_num` |
| 租户导航 `order_num`（add/edit） | 同上（`TenantNavAddDto`/`TenantNavEditDto` 无 garde） | `sys_tenant_nav_service.rs:268/283` | 前端 `:model-value` + `:max="9999"`——**绕开只扫 `v-model` 的守卫**（采集面盲区），后端无界 |

b373 已收口的（对照）：dept/menu/role 单条 999、批量 `updateSort` 接 `ensure_order_nums_in_range`。

**结构性根因**：① b373 的横向检索按"已有 999 判据"检索，弱判据通道不可见；
② 前端守卫 `SORT_FIELDS` 按**字段名**登记（orderNum/roleSort），`dictSort`/`postSort`/
`displayOrder` 因名字不同漏网；③ `:model-value` 绑定形态不在守卫采集面里（nav 页整页绕开）。

## 二、落地

1. **后端 canonical 判据补齐（3 文件 5 处字面量）**：dict/post 的 `range(min = 0)` →
   `range(min = 0, max = 999)`；oauth `display_order` 的 `garde(skip)` → canonical。
   三条入口的校验本就由服务层 `i18n::validate` enforce，字面量改完即生效。
2. **未接 garde 的入口接线手动校验**：`common/order_num.rs` 新增单值版
   `ensure_order_num_in_range(Option<i32>)`（`None` = 未提供 = 合法；越界复用
   `error.common.order_num_out_of_range` 点名值）；tenant add/edit、nav add/edit
   四个入口在服务层首行接入（纯参数校验先于能力位/写闸——参数错误没有资格消耗锁资源）。
3. **存量数据钳制迁移**：`m20261129_000001_order_num_clamp` 把六表（dict_data/post/
   dept/menu/oauth_provider/tenant_menu）的 `>999 → 999`、`<0 → 0`；`down()` 不恢复
   （钳掉的信息无法还原）。SQL 与存量库兜底共用 `CLAMP_TABLES` 单一事实源；
   **逐表探测存在性**（schema 等价性总锁实测判红：最小 harness 库没有
   `sys_oauth_provider`，盲目 UPDATE 等于把存量库启动变成必炸 SQL）；存量库兜底
   `initialize::schema::ensure_order_num_clamped` 挂 `AppInitializer::run` 3.3c 位
   （种子/业务启动之前），harness 登记表同步（`fallback_harness_covers` 绿）。
   不修存量就等于半个修复：写侧 400 + 表单回显 5000 + `:max="999"` ⇒ 编辑存量行死局。
4. **形状锁 `handler/sort_range_guard.rs`（防第三次漏网）**：
   - 判据①：排序号家族字段**登记表闭合**——10 文件 21 处声明逐一登记
     （canonical 次数 + 无判据次数），登记之外出现家族字段即红（新增排序字段必须
     先回答"边界是哪个数"）；语义确实不同的带理由留档：
     `gen_table.sort`（镜像 information_schema 序数，宽表合法超界）、
     `recording_command.sort`（内部优先级，无 UI 入口）。
   - 判据②：手动校验接线按**函数体内出现次数**钉（tenant×2、nav×2、
     dept/menu 批量×1）+ 闭合腿（登记外调用 `ensure_order_num*_in_range` 即红）。
   - 控制组 4 例（属性距离/弱判据档/needle 函数内计数）证明判据能分辨正反。
5. **前端守卫扩员 + 采集面补口**：`SORT_FIELDS` += `dictSort`/`postSort`/
   `displayOrder`（= 999）；采集正则从 `\bv-model` 改 `(?<![\w-])(?:v-model|:model-value)`
   （`\b` 在冒号前不成立，`:model-value` 分支永不命中——双向自证用例当场判出）；
   nav 页 `:model-value` 改 `v-model`（`?? 0` 归一保留在提交载荷）、`:max` 9999→999；
   dict/post 输入补 `:max="999"`、oauth 9999→999。
6. **行为测试（5 条真实 HTTP 用例）**：dict/post/oauth/tenant/nav 五入口各自钉
   "1000/-1 → 400、999 → 200 且落库"；tenant 正向走真实创建链路（根部门由 API 创建
   ——手工夹具租户无根部门，值无处落，这正是"入口必须走真实链路"的原因）。

## 三、验证

- `cargo check --all-targets` 零警告；`schema_equivalence_lock_tests` 8/8 绿
  （含 fallback_harness_covers 新登记）；`migration_registry` 三集合/字典序/`down()` 绿。
- 单测：`order_num` 3/0（新单值版边界/点名值）；`sort_range_guard` 4/0。
- 集成：`sort_order_num_b374` 5/0（dict 400 消息含上界 999 可自查；
  oauth `providerType` 走白名单合法值 oidc）。
- **变异实证**：删 tenant add 的 `ensure_order_num_in_range` 行 ⇒
  `test_tenant_order_num_boundary` 红（orderNum=1000 放行）；弱化 dict 判据为
  `range(min = 0)` ⇒ 集成用例红（1000 放行）**且形状锁红**（canonical 0/2）；
  nav 输入去掉 `:max` ⇒ 前端守卫全仓扫描红。三处还原（cp+touch，防 mtime 假绿）后均复绿。
- 前端：`sortOrderInput.guard` 2/0（含 `:model-value` 采集面自证）+ vue-tsc
  （抓出 nav 表单 `orderNum: number` 与 `el-input-number` 的 `number|undefined`
  回写不匹配，对齐 tenant 页的 `number | undefined` 声明）+ eslint/prettier/vite build 绿。
- `cargo fmt --check` / `clippy --all-targets -D warnings` 绿（抓出迁移 crate
  冗余 import 与测试文件的 `let_and_return`）。

## 四、同类横向检索（四维）

| 维度 | 检索键 | 命中与判定 |
| --- | --- | --- |
| ① 同判据 | 全 service 层 `pub \w*(sort\|order_num\|display_order)` | 21 处声明 = 登记表（形状锁闭合腿自动抓）；entity 层是列镜像（无校验语义）豁免并注明；flow/report/msg 无排序家族字段 |
| ② 同入口 | `updateSort` / 批量排序入口 | dept/menu 已由 b373 接 `ensure_order_nums_in_range`；dict/post/oauth/tenant/nav 无批量入口（grep 证实），单条即全部 |
| ③ 同渲染分支 | `el-input-number` 绑定排序字段（v-model **与** :model-value） | 守卫全仓扫描 2/0 绿；tenant 页 `orderNum :max=999`（b373 已钉）、其余四页本轮补齐；tool/build 的 min/max/gutter 是表单设计器的属性面板（非排序语义，不在登记表） |
| ④ 共享工具全部调用方 | `common::order_num`（常量 + 两 ensure）与 `SORT_FIELDS`/`auditSortInput` | 后端调用点全部登记于 `MANUAL_CHECK_ENTRIES` + 闭合腿；前端守卫的登记表活性检查要求每字段至少命中一处（改名即红） |

**本轮抓出的采集面教训（沉淀）**：横向检索"按已有判据找同类"天然看不见"没有判据的
同类"——正确姿势是**按语义盘点全部字段再逐个看判据**（本轮 service 层 21 处全家福）。
按字段名登记的前端守卫同理：`:model-value` 形态、同语义异名字段都是采集面盲区，
锁报绿之前先问"它扫得到吗"。

## 五、提交与悬挂处置

- axum `9818f6553bd7becd61034c53bd5ea071fef95de1`（+ rustdoc 修正
  `c18e1a1bb5b5010012f31fef2a4bf373f7e419ba`——docgate 判红后修：schema.rs 跨 crate
  引用 `[CLAMP_STATEMENTS]` 旧名不可解析，改纯代码文本）；vue
  `21f31c57a45c82ef632b1a72ae06dd5c670a34ea`；根仓 `05889c5` + 本补记提交。
- 悬挂处置：vue 提交时 lint-staged 留下 WIP `2909bcf5`（tree=035b5cd9 = HEAD 21f31c5
  整树，diff 空 ⇒ 无独有内容）；以旧归档 tip `44e3fd04` + 本枚为父生成归档提交
  `22a7019`，并入 `refs/archive/lint-staged-backups`；dispositions 写 40 位证据，
  基线 archived 240 → 241，`dangling_audit` 复绿（27 枚、无新增）。
- 文档门禁子集 21 PASS / 0 FAIL（docgate 首跑抓 rustdoc 悬空链接，修正后复绿；
  docdelta 提交后跑 = UNRUN 属设计内）。
