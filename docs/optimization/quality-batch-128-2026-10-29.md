# 质量批次 b128 — 软删行占用唯一索引的整族治理（2026-10-29）

- 轮次档位：**增量轮**（全量轮每十轮一次，下一次 b130）
- 施工面：`stepby-axum`（新建 2 个公共件 + 改 15 个服务/仓储 + 5 个集成测试文件、2 个 i18n 文件）
- 前端：零改动（本批只改后端删除语义与新增判据）

## 1. 立项：缺陷形状与取证

### 1.1 病灶

`del_flag` 只是应用层可见性，**唯一索引不看它**。一张表只要有「`del_flag` 列 + 非主键唯一索引」，删除就必然留下占坑行；若删除路径只改 `del_flag`：

1. 管理端列表看不到那一行（按 `del_flag` 过滤）；
2. 数据库唯一索引仍然拦着，重建同名撞索引；
3. 映射出来的是一句通用错误（`数据重复，请检查唯一字段` / 500），使用者既看不到占用者、也不知道该删什么；
4. 唯一出路是改库 —— 死路。

### 1.2 采集面：运行库实测 19 张表 / 21 个唯一索引

`PRAGMA index_list` 于 `stepby-axum/data/stepby.db`（口径：有 `del_flag` 列且存在 `origin != 'pk'` 的唯一索引）：

| 表 | 唯一索引列 |
|---|---|
| `sys_user` | `user_name`；`tenant_id, scim_external_id` |
| `sys_role` | `tenant_id, role_key` |
| `sys_dict_type` | `tenant_id, dict_type` |
| `sys_job` | `job_name, job_group` |
| `sys_post` | `post_code` |
| `sys_msg_channel` | `channel_code` |
| `sys_msg_template` | `template_code` |
| `sys_report` | `report_code`（全局唯一） |
| `sys_oauth_client` | `client_id` |
| `sys_oauth_consent` | `user_id, client_id`（另有一条同列重复索引） |
| `sys_scim_group` | `tenant_id, external_id` |
| `sys_tenant` | `tenant_code` |
| `sys_tenant_package` | `package_name` |
| `sys_tenant_domain` | `domain`（全局唯一） |
| `sys_tenant_menu` | `tenant_id, ref_menu_id` |
| `sys_user_credential` | `credential_id` |
| `flow_definition` | `tenant_id, flow_code, version` |
| `report_dataset` | `tenant_id, dataset_code` |
| `report_dashboard` | `tenant_id, dashboard_code` |

### 1.3 真机取证（改前）

在运行中的 `:8080` 上按真实 HTTP 链路建 → 删 → 重建同名：

- `POST /report/dataset` 建 `b128probe`（id 474）→ `DELETE /report/dataset/474` 200 → 再 `POST` 同 code ⇒ **HTTP 400 / `{"code":400,"msg":"数据重复，请检查唯一字段"}`**，同时后端日志 `WARN 唯一约束冲突: UNIQUE constraint failed: report_dataset.tenant_id, report_dataset.dataset_code`；
- `POST /report/dashboard` 大屏 id 112 同形。

这两条是"删除后无法重建"的最小复现，也解释了为什么它长期没被发现：列表页看不到软删行，使用者只会以为"这个字段不让重复用"。

### 1.4 顺带清出的同族缺陷

- **列宽溢出**：`sys_dict_type` / `sys_job` / `sys_post` / `sys_role` 各自手写了一份"按字节安全截断"的改名逻辑（四份实现、三种写法），而 `sys_user.user_name` 是 `varchar(30)` —— 21 个字符以上的用户名被删除时，`{原名}_deleted_{id}` 在 MySQL 严格模式下必触发 1406（数据过长），删除直接失败。全仓没有一处按**列宽**截断。
- **`sys_tenant` 是第五份实现**：`truncate_code_with_suffix(code, "_del_", id)` + `restore_tenant_code` 的私有格式，与其余表不一致，无法被统一解析。
- **`sys_report` / `flow_definition` / `report_dashboard` / `sys_tenant_domain::remove` 根本没改名** —— 四个独立的死路，其中 `sys_tenant_domain` 还多一层：域名是**全局唯一**，其他租户想接管一个被删掉的域名只能改库。

## 2. 实施

### 2.1 单一实现 `common/soft_delete_key.rs`

```rust
pub fn freed_key(original: &str, id: i64, max_len: usize) -> String
pub fn split_freed_key(value: &str) -> Option<(&str, i64)>
```

- **列宽感知**：`max_len.saturating_sub(tail.chars().count())` 之后按**字符**截断（不是字节），`i64::MAX` 也放得下；
- 列宽小于后缀时保留主键、让主键"响亮溢出"而不是悄悄截断成空串；
- 6 条单测（短值直通 / 长值截断到列宽 / 多字节按字符截断 / `i64::MAX` / 列宽不足 / split 往返与拒绝异形）。

### 2.2 逐表处置（19 张表，5 种模式）

| 模式 | 表 | 落地 |
|---|---|---|
| Rename | `sys_user` / `sys_role` / `sys_dict_type` / `sys_job` / `sys_post` / `sys_scim_group` / `sys_report` / `flow_definition` / `report_dataset` / `report_dashboard` / `sys_tenant` | 软删同时把唯一键改成 `freed_key` |
| Revive | `sys_tenant_menu` / `sys_tenant_domain` | 保留原名，同属主重建时复活软删行 |
| Physical | `sys_msg_channel` / `sys_msg_template` / `sys_oauth_consent` / `sys_user_credential` | 删除即物理删，无残留 |
| Block | `sys_oauth_client` | 刻意不释放（重建同名会继承旧授权记录），创建路径用含软删的 `exists_by_client_id` 先 400 |
| NoDeletePath | `sys_tenant_package` | 只有查询与 features 写面，没有删除入口 |

**修前是 Rename 的只有 5 张**（dict/job/post/role/tenant，且四份实现口径不一）；本批补齐 6 张（user/scim_group/report/flow_definition/report_dataset/report_dashboard）+ 域名改名为"手工删除即放弃"，并把 tenant 的私有格式收敛到统一实现。

### 2.3 关键实现点（各自有反直觉处）

1. **`report_dataset` / `report_dashboard` 不能再用一条批量 UPDATE**：每行的新值含主键、各不相同。改动后是"事务内逐行 `update_many`"，注释写明为什么放弃批量（否则下一个人会把它"优化"回去，且优化回去时测试仍可能绿——因为两行同 code 的情况不会在单条用例里出现）。
2. **`flow_definition` 的改名不是可选**：唯一键是 `(tenant_id, flow_code, version)`，`add()` 总是插 `version=1`，而查重只看未删行 ⇒ 删光某 code 后重建必撞。
3. **`sys_tenant` 统一到 `freed_key` 并保留向后兼容**：`restore_tenant_code` 先试 `split_freed_key`（新格式，且只认本租户 id），再回落 `_del_{id}` / `_r_{id}`（存量与恢复期二次让位）。单测补了"别家 id 的尾巴不得剥掉"这条反证。
4. **域名是两种删除，语义刻意不同**：
   - **手工删除域名 = 放弃**：改名释放全局唯一键，任何租户都能重新绑定（重新绑定要过 DNS TXT 验证，验证即所有权证明）；
   - **租户删除 = 回收站**：级联软删**不改名**，`restore` 会把域名一起恢复。改成同一套会破坏恢复语义。
   - `add()` 三分支：无行 ⇒ 新建；软删行同租户 ⇒ **复活原行**（重置验证态与主域名标记，DNS 记录可能已改）；软删行属于其他租户 ⇒ 400 + 新文案 `error.tenant.domain_taken_by_other_tenant`（点名"其他租户"，否则使用者不知道该找谁）。
5. **`sys_user` 释放两条键**：`user_name`（列宽 30）与 `scim_external_id`（255）。GDPR 擦除路径**故意不同**——它用 `deleted_{id}` 抹掉原值，那是隐私要求，不回填原名。

### 2.4 策略完备性锁 `common/soft_delete_policy.rs`

登记表 + 四条判据（仅测试期编译）：

1. `registry_is_well_formed`：19 条 + 表名不重复 + 理由 ≥12 字符、禁"同上"、禁复制粘贴 + 模式与锚点一致（Rename 必须有 `freed_key` 锚点、Physical 必须有 `delete_many` 锚点）；
2. `policies_match_migrated_schema`：跑**真实迁移**到临时库，`PRAGMA` 枚举「del_flag + 唯一索引」集合，与登记表**双向**对账（未登记必红；登记了但库里没这种形态 ⇒ 报"撤销"）；
3. `anchors_are_live_in_production_code`：每条锚点在**生产码**（`prod_scan` 口径：剔注释、剔 `#[cfg(test)]`）里命中指定次数，`anchor2` 用于同文件两处；
   **按 `anchor_form` 归一化后比对**（去全部空白与逗号，只比 token 序列）——立项收口时 `cargo fmt` 把 `freed_key(...)` 折成四行，三处锚点（sys_role 2→1、sys_job 1→0、sys_post 1→0）当场失配，而代码事实一字未改：逐字节比对把**排版**当成了**证据**。这与 AGENTS ⑰「生成物的陈旧性只能判语义，不能判字节」同形。归一化另有反证腿：改掉列宽参数（64 → 65）必须不再命中，否则"格式无关"退化成通配。
4. `no_delete_path_tables_have_no_delete_calls`：`NoDeletePath` 表的实体在生产码里不得出现 `::delete_many`；
5. 三条合成双向：schema 两个方向各报一条且不连带 / 坏理由与坏模式逐项点名 / 锚点腿与负向腿各自可证伪（负向腿用**真实有删除调用**的 `SysMsgChannel` 反证，另配 `TenantPackage` 干净反例）。

### 2.5 集成用例（真实 HTTP / 真实 DB）

| 用例 | 判据 |
|---|---|
| `report_dataset::test_b128_dataset_and_dashboard_can_be_recreated_with_same_code` | 数据集与大屏：建 → 删 → 同名重建 200；软删行 code 已改名、行仍在 |
| `flow_definition::test_b128_flow_definition_can_be_recreated_with_same_code` | 建 → 删 → 同名重建 200、version=1；软删行 code 已改名 |
| `scim_groups::test_b128_group_can_be_recreated_with_same_external_id` | 建（带 externalId）→ DELETE 204 → 同 externalId 重建 201；软删行 external_id 已改名 |
| `scim::test_b128_user_can_be_recreated_with_same_name_and_external_id` | SCIM 建号 → 管理端删除 → **两条键**都已改名 → 同 userName + externalId 重建 201 |
| `tenant_domain_self_service::test_b128_domain_delete_releases_key_and_revives_same_tenant` | ① 改名释放后同租户重建成功（新行）；② 未改名软删行 + 同租户 ⇒ 复活原主键并重置验证态；③ 未改名软删行属于其他租户 ⇒ 400 且文案点名"其他租户" |

## 3. 盘上变异（每条只红自己那条腿）

| 变异 | 改动 | 结果 |
|---|---|---|
| A | 登记表插入一张库里不存在的表 `b128_fake_table` | `policies_match_migrated_schema` 红：`b128_fake_table: 已登记，但迁移后的库里没有「del_flag + 唯一索引」这种形态 —— 撤销这条登记`；其余 6 条绿 |
| B | `sys_user_service` 的 `freed_key(..., 30)` 改成 `31`（锚点失效） | `anchors_are_live_in_production_code` 红并点名"命中 0 次，少于 2 次"；`registry_is_well_formed` 与 schema 腿保持绿 |
| C | `sys_tenant_package` 的 `entity` 指向 `SysMsgChannel` | `no_delete_path_tables_have_no_delete_calls` 红并点名 `src/repository/sys_msg_channel.rs`；其余 6 条绿 |
| D | `report_dataset_service` 两处 `freed_key` 改回原值（只软删不改名） | 集成用例红：`业务码应为 200（HTTP 400），实际 {"code":400,"msg":"数据重复，请检查唯一字段"}` —— **原缺陷形状在盘上被完整复现** |
| E | `sys_user_service` 两处 `freed_key` 改回 `existing.user_name.clone()` | 用户用例红：`软删行的 user_name 必须改名为释放键` |
| F | `sys_tenant_domain_service::remove` 的 `freed` 改回 `model.domain.clone()` | 域名用例红：`软删行的 domain 必须改名释放唯一键` |
| G | `anchor_form` 退化为 `s.to_string()`（逐字节比对，即收口前口径） | 恰 `anchors_are_live_in_production_code` 1 条红（点名 sys_role 1<2、sys_job 0<1、sys_post 0<1），其余 6 条绿 ⇒ **格式无关这条腿是"红→绿"的唯一原因**，不是别处顺手改好的 |
| H | `anchor_form` 退化为 `String::new()`（归一化变通配） | 恰 2 条红（`anchors_are_live_in_production_code` 的 64→65 反证 + `anchor_gaps_and_no_delete_path_are_falsifiable` 的坏锚点腿），其余 5 条绿 ⇒ 归一化没有把判据放宽成"什么都能匹配" |

还原一律 `diff -q` 逐字节相同 + `touch` 到当下（Rust 侧 mtime 纪律）。G/H 两条的还原各跑一遍 `common::soft_delete_policy::` 全组 **7/7 绿**。

## 4. 验证读数（2026-10-29，增量轮；数字全部本轮现打）

### 4.1 后端（最终字节）

| 判据 | 读数 | 凭证 |
|---|---|---|
| `cargo fmt --all -- --check` | EXIT=0 | `/tmp/b128_final_fmt.log` |
| `cargo clippy -j 4 --all-targets -- -D warnings` | EXIT=0（28.53s） | `/tmp/b128_clippy2.log`、`/tmp/b128_final_clippy.log` |
| `cargo test -j 4 --lib` | **1837 passed / 0 failed / 1 ignored**（171.87s） | `/tmp/b128_final_libtest.log` |
| `cargo test -j 4 -p governance` | **24 passed** | `/tmp/b128_final_gov.log` |
| `cargo test -j 4 -p migration` | **12 passed** | `/tmp/b128_final_mig.log` |
| `cargo build`（debug exe） | EXIT=0（18.14s） | `/tmp/b128_final_build2.log` |

**+18 的逐条来源**：策略锁 7 + `common::soft_delete_key` 6 + 集成用例 5 = 18（b127 为 1819，差集无消失项）。

⚠ **构建首轮失败是环境而非代码**：`BUILD_EXIT=101` + `拒绝访问。 (os error 5)` —— 旧 `:8080` 进程（PID 31160）正映射着 `target/debug/stepby-axum.exe`，链接器无法替换。停旧进程后重建 18.14s 绿。这条按实记录：**"先停旧服务再构建"是嵌入式调试链的固定前置**，不是偶发。

### 4.2 嵌入产物的新鲜度闸（本批唯一一次"非代码"红）

`main.mjs` 段首预检拦下：`产物陈旧：frontend-dist/index.html 的构建时间早于 1 个应用源码文件——首推 src\views\system\scimGroup\index.vue（比产物新 6.0 分钟）`，EXIT=2。

- 源码事实：`stepby-vue` 工作树**干净**（`git status --short` 空），该文件内容与 HEAD 逐字节相同；
- 成因：b127 提交时 pre-commit 钩子的 `prettier --write` 落笔在产物构建**之后**，于是 mtime 永久晚于产物；
- 处置：按 RUN-RECIPE §1 重建并镜像 —— `build:embedded` EXIT=0 → `sync:embedded` EXIT=0（**1021 个文件 / 入口 `index-BdfOAVV2.js` / 0 个 `.map`**）→ `check:embedded` EXIT=0。**没有用 `touch` 把 mtime 扳回去冒充新鲜**（那正是 ㉖ 明令禁止的"把判据的输入改到绿灯"）。

### 4.3 浏览器面

| 判据 | 读数 | 凭证 |
|---|---|---|
| main 受影响 5 功能（F52 / F94 / F107 / F110 / F118） | **41 通过 / 0 失败 / 2 SKIP**（入口 `index-BdfOAVV2.js` / 161,886 字节，段首预检"新鲜且与服务一致"） | `/tmp/b128_main_subset.log` |
| deep 定点 M76（SCIM 组） | **11 ✅ / 0 ❌**（12.5s，同一枚入口） | `/tmp/b128_deep_m76.log` |
| a11y | **不重跑**：`src/**` 与路由/可访问名零改动（`git status` 干净），判据输入面不变 | — |

两条 SKIP 是 F118 的 SCIM 前置（无 IdP 凭据 / 无组数据行），与 b103、b127 同因；兜底 API=200 仍被断言。

F94（覆盖数据集建→删→同名重建的 UI 链：新增落库、试跑、删除后不再命中）与 F107（报表新增→删除→API 复核）都命中本批改动的删除路径；F110 覆盖流程定义列表/设计器渲染（改名逻辑所在服务）；F52 覆盖用户管理全 UI CRUD（`sys_user` 两条键的改名）；F118 覆盖 SCIM 组页与批量按钮（改名与负路径）。

### 4.4 静态与文档面

| 门禁 | 读数 |
|---|---|
| `docgate`（`RUSTDOCFLAGS=-D warnings cargo doc --no-deps --document-private-items`） | PASS（94.0s） |
| `cfgparity` / `cfgparitygate` | PASS |
| `prodsynth` / `hygsynth` / `ifletsynth` / `hygqualified` / `rusthyg` / `iflet` | 6 把 PASS |
| `pgscan`（PG 占位扫描）/ `tzaudit`（时区列） | PASS |
| `tenant --full --gate` | PASS：`基线键 0 → 当前 0，全量扫 **536** 文件 / 候选 8 条`（采集面 534 → 536 = 本批两个新文件进面） |
| `mdtable` / `headingsynth` / `heading` / `recover` / `assertscan` / `flagdisc` / `nclaimsynth` / `nclaim` / `pcdisc` / `docnumsynth` / `docnum` | 11 项 PASS |
| `seedsynth` / `viewsynth` / `freshsynth` | PASS |
| `perf-budget` + 自检 | **10/10** 且自检 **23/23**：首屏 **432.1/480KB(gzip)**、首屏 CSS **34.9/40KB**、全部 JS **1876.7/1950KB**、单 chunk **258.4/300KB**、全部 CSS **111.6/120KB**、单图 126.4/140KB、字体 0/100KB、**两枚哨兵 0** |
| `vitest` / `vue-tsc` / `eslint` | **不跑**：`stepby-vue` 工作树零改动（`git status` 空），三者都只读源码，本批结构性不受影响 |

### 4.5 数据面判据（诚实 UNRUN）

| 判据 | 结果 |
|---|---|
| `backendlog` | **UNRUN（EXIT=2）**：窗口 `11:13–11:19Z` 与最近一次 deep 全量轮自证窗口（2026-10-28 18:58–19:48Z）不相交 ⇒ 本轮不作数；窗口内 123 条（INFO 117 / WARN 6，全部已登记、未登记 0、非 tracing 行 0、整机停顿 0） |
| `operlog` | **UNRUN（EXIT=2）**：同窗口闸；窗口内 14 条操作 / 失败 1 / 已登记 1 / 未登记 0 |

这两条**不是"跑绿了"，也不是"缺陷"**：增量轮没有全量浏览器断面，窗口闸（前言 ㊱）按设计把它判成"本轮不作数"。下一次全量轮（b130）用完整断面重跑。

## 5. 文档与基线

- `AGENTS.md`：新增前言第 61 条（软删唯一键策略：schema 派生采集面 / 列宽与字符截断 / 三种让位语义 / 批量 UPDATE 的反例 / 锚点读语义不读字节 / NoDeletePath 负向反证 / 修复不回溯存量）+ 门禁表"门禁电池总条数"与"后端 lib tests"两行刷新，`e2e 主套件`/`deep-e2e` 行补本批增量断面；
- `TESTING.md`：libtest 基线行同步到本轮实测；
- `docs/optimization/current-baselines.json`：`backend.libPassed` 与 `source` 追加 b128 段（main / deep / a11y / frontend 四栏断面不变，本批前端零改动、未重跑全量）；
- 判据载体：策略锁是 `libtest` 内的一条（不新增电池条目，`--count` 仍 82 把）。

## 6. 悬挂审计与提交面

### 6.1 三仓提交与树哈希（㊲）

| 仓 | 提交 | `git write-tree`（提交前） | `HEAD^{tree}`（提交后） | 结论 |
|---|---|---|---|---|
| `stepby-axum` | `ed2524d` | `64494b0f66a5089c1179e3af02be34db66aa40ae` | `64494b0f66a5089c1179e3af02be34db66aa40ae` | **逐字符相同 ⇒ 钩子未改写任何一个字节，权威轮测的就是提交的树** |
| `stepby`（根） | `7d6434a` | `e487b092face53efa49c0afb3000dedf8c9f23a6` | `e487b092face53efa49c0afb3000dedf8c9f23a6` | 同上（根仓无钩子） |
| `stepby-vue` | 无（工作树 `git status` 为空，本批前端零改动） | — | — | 不产生提交 ⇒ 不产生 lint-staged 备份 |

`stepby-axum` 22 个文件（20 改 + 2 新增）/ +1519 −96；根仓 7 个文件（AGENTS / TESTING / 基线 / 租户审计报告与 JSON / 台账 / `stepby-axum` gitlink）。

### 6.2 悬挂审计（只读，本体即判定）

```
根仓：不可达提交 0 枚
stepby-axum：不可达提交 0 枚
stepby-vue：不可达提交 1 枚
  · b4cf85f 2026-10-29T00:33:59+08:00 archive: 7d27dcb b119 lint-staged backup
ℹ stepby-vue：归档引用 refs/archive/lint-staged-backups 覆盖 archived 段登记的 64 枚提交（逐枚 rev-list 核对）
合计 1 枚；基线=有
✅ 无新增不可达提交 ⇒ 不需要重做 b86 §12 那套内容回查
```

- 本轮**三仓都没有走 pre-commit 钩子**（axum 与根仓无钩子；vue 零改动不提交），所以没有新的 `git stash create` 备份；
- 剩的 1 枚是 b119 已登记并归档的 `b4cf85f`（`archived` 64 枚不变），不是"新出现却当成老账"；
- 未做任何不可逆清理（`git gc --prune` 一律不做，处置留人工裁定）。

## 7. 待处置

- **N-128-A**：运行库里 b128 之前产生的软删行仍占着唯一键（本批探针遗留的数据集 id 474 / 大屏 id 112 也在其中）。一次性改名迁移会改动运行库数据，属不可逆动作，**留人工裁定**；新代码路径不再产生新的占坑行。
- **N-128-B**：`sys_report_sub` / `sys_dict_data` / `sys_web_hook` / `sys_menu` / `sys_dept` 等表也有软删但**没有唯一索引**，不属于本族（已在策略锁里由 schema 派生自动排除）。
- **N-128-C**：`scim_service::create_user` 的用户名查重仍"含软删"，语义上是保守的 fail-closed；修复后删除即改名，不会形成死路。若将来新增第二条不经过 `sys_user_service` 的软删路径，策略锁的锚点（`am.user_name` 与 `freed_key` 两处）会先红。
- **N-128-D**：`sys_tenant_domain` 的跨租户占用在"上家是回收站租户"时仍拒绝绑定，需要平台先恢复/清理该租户。这是反劫持与可恢复性的取舍，文案已点名"其他租户"。
