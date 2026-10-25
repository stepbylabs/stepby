# 批九十三：可观测清空写权限拆分与清空交互结局化

- 批次：b93（2026-10-26）
- 上游：b92 台账 §8 的 N-92-1（可观测页清空与列表共用读权限）；b90/b92 已收口的"失败态与成功提示必须锚定请求结局"在清空链路上仍有残留（清空后立即弹成功、未等取数）
- 范围：`stepby-axum`（迁移 + initialize 兜底 + 路由权限表 + 形状锁 + 真实角色集成测试）、`stepby-vue`（清空按钮权限键、加载态、提示等结局、页面单测、deep-e2e 文案）、根仓（台账/AGENTS/TESTING/基线、悬挂审计）
- 不做：N-90-3（N-F/N-G 采集面迁移，改 N-F 必须重签 deep 全量）；b88 N-H/N-I 继承项；N-91-1 的 `git gc --prune`（不可逆，留人工裁定）

## 1. 本批结论先行

| 项 | 结论 | 证据 |
|---|---|---|
| 可观测清空写权限（N-92-1 收口） | 两个 `DELETE …/clear` 端点与菜单 F 按钮 3551 由读权限 `monitor:slowSql:list` 改为写权限 `monitor:slowSql:remove`；迁移同时窄撤销 common(role 2) 对 3551 的历史授权；initialize 只改 perms 字面量、不发放/回收授权 | `m20261026_000001_observability_clear_perm.rs`；`PERM_ROUTE_TABLE`；形状锁 `destructive_clear_routes_must_not_use_read_only_perms`；真实角色集成测试 `it_mon_observability_clear_requires_write_perm`（只读 200/403 → 补授后 200 对照组） |
| 清空交互结局化 | 两个清空按钮绑定写权限键；清空期间按钮 loading；只有"清空成功 + 两路取数都成功"才弹 `clearSuccess`，清空失败或刷新失败都不弹；取消确认不发请求 | `observability/index.vue`；`observabilityPage.test.ts` 8 例（新增 3 例：loading/失败/刷新失败、取消与错误聚合、权限键源扫描） |
| 权限拆分不留假入口 | 前端按钮键与后端端点键同源（均为 `monitor:slowSql:remove`），只读角色看不到按钮、直接调用也 403 | 页面单测的源扫描断言 + 集成测试 403 双端点 |
| 两处既有并行假失败（本批实测） | ① `http_status` 默认档用例读全局未持锁，被相邻 restful 用例的写入窗口命中（`left: Restful / right: Legacy`）；② `sys_msg` 两个用例并发打 `retryPending`，`msg:outbound` 单许可闸把后到者判成业务 429。两处都按"闸/锁是产品护栏，不因测试放宽"修：读全局持同一把锁、测试侧串行化单许可入口 | 修复前两次全量 libtest 各红 1 条（`_logs/b93_gates2_inner.log` / `_logs/b93_libtest_final.log`）；修复后 1737 / 0 / 1 ignored |
| 悬挂提交（用户指令） | 三仓 dangling commit 归零；本批 lint-staged 备份（如有）并入归档引用并逐枚定性 | 见 §5 |
| 不做 | N-90-3、b88 N-H/N-I、`git gc --prune` | §7 |

## 2. 可观测清空写权限（b92 N-92-1）

### 2.1 立项事实

`PERM_ROUTE_TABLE` 中：

```rust
("DELETE", "/monitor/slow-sql/clear", "monitor:slowSql:list"),
("DELETE", "/monitor/error-log/clear", "monitor:slowSql:list"),
```

两个端点都是**不可逆的进程内缓冲清空**（`SlowRequestBus` / `ErrorLogBus` 无租户字段、无落库），却与列表/统计共用读权限；菜单 F 按钮 3551 也发同一读键。后果是任何只有"查看运行监控"的平台角色都能清空全进程缓冲。同域其它监控 clear/clean 端点全部使用写权限（`monitor:operlog:remove` / `monitor:frontendError:remove` / `monitor:cache:clearName`…），本条是口径裂缝而非设计取舍（b92 已按实登记 N-92-1）。

### 2.2 落法

1. **一次性迁移** `m20261026_000001_observability_clear_perm`：
   - `UPDATE sys_menu SET perms='monitor:slowSql:remove' WHERE menu_id=3551 AND perms='monitor:slowSql:list'`（按旧字面量守卫 ⇒ 幂等）；
   - `DELETE FROM sys_role_menu WHERE role_id=2 AND menu_id=3551`（窄撤销；common 是租户管理员菜单模板源，写权限不得习惯性发放）；
   - `down` 只还原 perms 字面量，**不恢复** common 的写授权。
2. **initialize 兜底**（存量库启动不跑迁移，只靠 initialize）：`ensure_menu_only_migration_menus` 的新库 INSERT 直接写 `monitor:slowSql:remove`；存量库按旧字面量窄 UPDATE 到新键。**刻意不发/不收任何角色授权**——回收只允许挂在一次性迁移（AGENTS 全局铁律 2）。
3. **路由权限表**：两个 clear 端点改用 `monitor:slowSql:remove`；四个读端点（list/stats）保持 `monitor:slowSql:list`。
4. **菜单种子**：迁移链 m20260819 的历史 INSERT 保持原样（历史不可改写），由 b93 迁移把终态收敛到新键；initialize 双写与迁移终态一致。

### 2.3 判据

| 判据 | 钉住什么 |
|---|---|
| `destructive_clear_routes_must_not_use_read_only_perms`（permission.rs） | 全表所有 `DELETE` 且路径含 `/clear`/`/clean` 的端点，perms 不得以 `governance::COMMON_ROLE_READONLY_PERM_SUFFIXES`（`:list`/`:query`/`:view`/`:center`）结尾；采集面自证 ≥6 条；合成夹具四支（读权限两支必抓、写权限与非 DELETE 两支必放）。**盘上变异**：把 error-log/clear 改回 list ⇒ 恰点名该行并 FAILED；还原后 md5 逐字节一致、测试转绿 |
| `it_mon_observability_clear_requires_write_perm`（integration_tests） | ① 种子契约：3550 仍是 `monitor:slowSql:list`、3551 是 `monitor:slowSql:remove`、common(role 2) 不持有 3551；② 只授 3550 的真实角色 + 真实登录令牌：四个读端点 200，两个 clear 都 403；③ **对照组**：同一角色补授 3551 后两个 clear 都 200 并返回 `cleared` 数字 ⇒ 403 精确来自该权限键，不是端点恒 403 |
| 菜单契约锁（既有） | `test_backend_required_perms_covered_by_menu` 保证新键 `monitor:slowSql:remove` 出现在 `sys_menu.perms`（迁移后终态），否则后端能力无法被授予 |

## 3. 清空交互结局化

### 3.1 立项事实

`handleClearSlow` / `handleClearError` 旧实现是 `confirm → clearXxx → 立刻 msgSuccess + 后台刷新`：

- 清空请求失败时 `.catch(() => {})` 吞掉，但成功提示在**同一个 then 链**里，只有 clear 成功才弹——这一半是对的；
- 真正的问题是**提示不等取数结局**：clear 成功后立即弹"清空成功"，随后两路刷新若失败，页面保留旧数据并亮错误条，而用户刚被告知"清空成功"；
- 按钮无 loading/禁用，清空在途可重复点击（重复 DELETE 无意义但会放大确认框竞态）。

### 3.2 落法

| 场景 | 旧行为 | 新行为 |
|---|---|---|
| clear 进行中 | 按钮可再点 | `:loading="slowClearing"` / `errorClearing`，结束（含失败）必复位 |
| clear 失败 | 不弹成功（对） | 不弹成功、不刷新，错误提示由拦截器统一负责 |
| clear 成功 + 刷新成功 | 立即弹成功（不等刷新） | 两路刷新都返回 true 才弹一次 `observability.clearSuccess` |
| clear 成功 + 刷新失败 | 先弹成功、随后页面亮错误条 | 不弹成功；保留旧数据 + 错误条（失败态归刷新链路） |
| 用户取消确认 | `.catch` 吞掉 | 显式 `return`，不发请求、不弹提示 |
| 权限 | 按钮键 = 读权限 | `v-hasPermi="['monitor:slowSql:remove']"`，与后端同键 |

### 3.3 判据

`observabilityPage.test.ts` 由 5 例扩到 **8 例**，仍只 mock API/modal/i18n，页面逻辑真实执行：

1. 清空进行中：`slowClearing=true`、未弹提示；释放 clear 后 `slowClearing=false`、提示恰好一次；
2. 清空失败：不刷新（`listSlowSql` 调用数不变）、不弹成功、loading 复位；
3. 清空成功但刷新失败：旧行保留（`slowList` 仍 1 行）、`slowListErrorBar=true`、不弹成功；
4. 取消确认：`clearSlowSql` 未被调用、无提示；错误聚合 clear 失败不提示、成功后提示一次；
5. 源扫描：`index.vue` 中 `v-hasPermi` 的 `monitor:slowSql:remove` 恰 2 处、`monitor:slowSql:list` 0 处（防"按钮键与端点键各走各的"）。

`deep-e2e` M87.14 的失败文案由 `monitor:slowSql:list` 更新为 `monitor:slowSql:remove`（该用例只验证"按钮可见 + 确认框 + 取消后不出网"，不真清）。

## 4. 验证

### 4.1 静态与单测

- `cargo fmt --all` EXIT=0；`cargo clippy -j 4 --all-targets -- -D warnings` EXIT=0（电池内）；`cargo doc`（`RUSTDOCFLAGS=-D warnings`）0 警告。
- 后端 lib：**1737 passed / 0 failed / 1 ignored**（最终字节 170.07s；电池内 166.53s；`--lib -- --list` **1738** = 1737 + 1 条 `#[ignore]` 活库方言 smoke；`integration_tests::` 唯一名 **342**，较 b92 的 341 **+1** = 本批新增的 `it_mon_observability_clear_requires_write_perm`；另 +1 单元锁为 `destructive_clear_routes_must_not_use_read_only_perms`，两处 flake 修复不增用例）。`-p governance` 24 / `-p migration` 12 单独复跑 EXIT=0。
- 前端：`vue-tsc --noEmit` EXIT=0；eslint 改动文件 EXIT=0；vitest **119 文件 / 1432 例**（EXIT=0，19.73s；较 b92 的 1429 **+3**，全部来自 `observabilityPage.test.ts` 5 → 8）。

### 4.2 浏览器全量（同一产物）

三段首预检同源：入口 `index-w64V2i5j.js` / **5,817,809 字节**，与 `:8080` 服务字节一致。

| 套件 | 结果 |
|---|---|
| main | **1265 = 1257 PASS + 8 SKIP + 0 ❌**（汇总行 `总计: 1265 通过: 1265 失败: 0 其中 SKIP: 8`）；144 功能逐数同 b92；`pageErrors=[]` / `bizPartialTotal=0` / hub console 未分类 0 / 主套件 clickfail 0 |
| deep | **93 模块 / 1366 ✅ / 0 ❌ / 32 SKIP / EXIT=0 / 3010.3s**（逐模块结束行求和 1366/0；数据集 `full=true` / `modulesPlanned=modulesAttempted=93` / `totalVerdictRows=1398` / 窗口 19:59:13.719–20:49:29.087 / `envNetworkAbort=0`）；SKIP 32 == 棘轮基线；与 b92 逐数相同 |
| a11y | **56 路由 / PASS=560 / FAIL=0 / EXIT=0**（20:50:05–20:54:35Z；逐路由 56 行求和 == 汇总行 560） |
| clickfail | deep 9 条失败 / 1 条未救回 / 3 类形状（已登记 1 类、未登记 0，未救回仍是 b83 登记的 M81 关闭动画）；main 0 / 0 / 0；两路断面跨度 < 8h 闸 |
| console 豁免 | 11 条全部本轮命中 / 条目命中合计 16 次 / 主通道 16 / 整页兜底 0 ⇒ 每条豁免都在用 |
| actgate | 56 页 / **404 动作 / 覆盖 100%** / 点击证据 338（83.7%）/ `Σt=Σc=59` / `backlog 44 → 44` / `stateLocked 22 → 22` / 56:56 落定（请求静默 56、时间兜底 0）/ `✅ 逐页明细与基线完全一致` |

### 4.3 80 把电池

最终权威轮 **PASS 80 / FAIL 0 / UNRUN 0**（773s，`_logs/b93_gates4_outer.log` + `_logs/b93_gates4_inner.log`）。走到这一轮经过四次断面，全部保留为过程证据：

1. 第一次 **77 / 2 / 1**：`backendlog` / `operlog` 的**日落条目**在本批窗口未再出现（b92 的 `.e2e.local` DNS 历史行，夹具已改 `.invalid`），按工具自身的"未命中必须撤销"退役（两表各 1 条）；`endpcov` 因 b92 基线窗口 ≠ 本轮数据集窗口而 **UNRUN**（AGENTS ⑩ 的口径闸，不是产品缺陷）。
2. 退役 + `endpoint-coverage --update-baseline --operlog` 同批重生成后 **79 / 1 / 0**：libtest 暴露两处既有并行假失败——`http_status::tests::test_global_convention_default_and_encoding` 读到相邻 restful 用例写入的中间态（`left: Restful / right: Legacy`）；`integration_tests::sys_msg::test_msg_send_log_lifecycle` 被 `msg:outbound`（`permits=1`）的并发 `retryPending` 判成 429。
3. 修复后 **80 / 0 / 0**（686s，`_logs/b93_gates3_*`）。
4. 收尾时把 `permission.rs` 一处多行注释的缩进归一（纯注释、语义零变化），但 Rust 侧产物新鲜度判据按 mtime 判"exe 比源码旧"（前言 ㉕）⇒ 停进程、重建 exe、重启（PID 24024，`logs/b93_r3.log`）、按三轮日志重建 union 后重跑完整电池 ⇒ **80 / 0 / 0（773s，`_logs/b93_gates4_*`）**。**第 4 轮为权威轮**；第 3 轮不是"同一棵树"，不得引用其结论。

### 4.4 两处既有并行假失败的根修

| 缺陷 | 根因 | 落法 | 证伪材料 |
|---|---|---|---|
| `http_status` 默认档用例 | 用例注释写着"读默认值、不写全局 ⇒ 互不干扰"，但 `error.rs` 的 restful 用例在**同进程内真实写全局**；未持锁的读者会读到 `set_convention(Restful)` 与复位之间的中间态 | 读取全局的用例也持 `CONVENTION_TEST_MUTEX`；所有显式写方本就持锁并复位 ⇒ 读写互斥 | b93 电池第二次 libtest 实测 1736/1；修复后 `cargo test --lib` 1737/0/1 |
| `sys_msg` 两个用例并发打 `retryPending` | `HeavyEntry::MsgOutbound` 刻意 `permits=1`（防两个管理员同时触发批量出站重投），而两个集成用例并行跑 ⇒ 后到者 429 | **不放宽产品闸**；用例侧新增 `MSG_OUTBOUND_TEST_LOCK`（tokio Mutex）串行化这条入口，两个用例都在 `TestContext::new()` 前取锁 | b93 全量 libtest 实测 `msg:outbound` 闸满 429（`_logs/b93_libtest_final.log`）；修复后 `integration_tests::sys_msg` 7/7、全量 1737/0/1 |

### 4.5 日志审计（权威窗口 19:25–22:01:45Z，覆盖 main/deep/a11y + 电池四轮）

- backendlog：输入 `logs/b93_union.log`（r1 19:26→21:31 + r2 21:32→21:47 + r3 21:48→，三个进程按时间拼接，21:31→21:32 与 21:47→21:48 两道重建接缝后即启动流水、无丢行）⇒ 窗口内 **2820** 条（INFO 2763 + WARN 56 + ERROR 1）/ 扫描 **57** / 已登记 57 / **未登记 0** / 非 tracing 行 0 / 允许表 24 条全部命中 / 条件型豁免未触发但生产者仍在 4 / 整机停顿 0 / EXIT=0（`_logs/b93_backendlog_battery4.log`）。电池内部那一把的窗口止于 21:46Z、读数 2479/54，是同一输入的**子集断面**；收口以 2820 为准，两者不互比。
- operlog：同一窗口 **562** 条操作 / **94** 条失败 / 已登记 94 / **未登记 0** / 允许表 84 条全部命中 / EXIT=0（`_logs/b93_operlog_battery4.log`）。与 21:46Z 那一刀逐数相同 ⇒ 电池末段没有新增失败写操作。
- 日落通道的退役是**动作**不是放宽：两条登记在 b92 有 `until=2026-10-26 00:00:00`，本批窗口内零命中（夹具已改 `.invalid`，DNS 故障不再产生 400/WARN），工具按"本轮没再出现 ⇒ 必须撤销"删除（backendlog 25 → 24、operlog 85 → 84）；退役后复判通过，且 `until` 语义仍在（未来同类信号未登记即红）。

### 4.6 endpcov 基线同批重生成

b92 基线窗口 `17:42:52.511–18:33:18.635` ≠ 本轮数据集 `19:59:13.719–20:49:29.087` ⇒ 按 AGENTS ⑩ 拒绝跨断面比对（第一次电池 UNRUN）。用 `--update-baseline --operlog` 与本轮全量同批重生成：**197 写路由 / 触达 106 / 未触达 106 / 登记 106 条已签名（`kind=todo` 欠账 0，可退役 0）**，重生成后 `--gate` 与本轮逐条一致。

### 4.7 实时链路（dev 存量库 + 重启后的 `:8080`）

- 重建 exe 后 `start-backend.mjs` 启动（新 PID，日志 `logs/b93_r2.log`），`/health` = `db UP / redis UP`；`GET /` 入口 chunk 与磁盘同字节。
- dev 库是**存量库**（`seaql_migrations` 121 行，启动不跑迁移）：initialize 兜底把菜单 3551 的 perms 收敛为 `monitor:slowSql:remove`，`sys_role_menu` 中无 3551 授权；admin 对四个读端点 200、两个 clear 200 并返回 `cleared=1`。
- 只读角色的 200/403/补授后 200 三态由集成测试在隔离库覆盖（不在 dev 库造角色/用户，避免污染跑批数据）。

## 5. 悬挂提交

- 审计口径：`python scripts/dangling_audit.py`（三仓只读，可达性一律 `--branches --tags`，不用 `--all`；不带 `--lost-found`）。提交前基线：三仓 dangling commit 均为 0，`archived` 22 枚（b91 的 21 + b92 的 `f6ac58f`）。
- 本次三仓提交后：root 0 / axum 0 / stepby-vue **新增 1 枚**——`50f634a21a903fec00ffffd3169200d2004d1133`（`2182d6b` 提交时 lint-staged 的 `WIP on main` 备份）。内容定性：`git rev-parse 50f634a^{tree}` 与提交后 `HEAD^{tree}` 逐字符相同（`2df802a213abcde4a39cdb8b1fb61369eeef56e7`），`git diff --name-only 50f634a HEAD` 为 **0 文件** ⇒ 未携带任何未提交内容。
- 归档：以旧归档 tip `ceaa88e` 与 `50f634a` 为父、tree 取 `HEAD^{tree}` 生成 `793723c532a65d5de6a5e4c9c1eeaf7cdc833fb2`，`refs/archive/lint-staged-backups` 前移至该提交；`archived` 22 → **23 枚**，`dispositions` 22 → 23（逐枚带自足证据）。
- 复判：`dangling_audit.py --update-baseline` 与 `--gate` 均 EXIT=0，打印"归档引用覆盖 archived 段登记的 23 枚提交（逐枚 `rev-list` 核对）"；`git fsck --dangling --no-reflogs` 的 **dangling commit = 0**。非 commit 残留按实：root 0 / axum 1 个 dangling tree / vue 40 个 blob+tree（承 N-91-1，未做不可逆清理）。

## 6. 待处置

| 编号 | 事项 | 建议 |
|---|---|---|
| N-90-3 | N-F / N-G 仍留给后续批次 | 理由见 b90 §6；改 N-F 必须重签 deep 全量 |
| b88 N-H / N-I | 非行内控件面动作总数无闸 / 测试库单轮积压 | 继承项，未在本批动；动之前先答"这一面按什么尺守恒"与"回收作用面" |
| N-91-1 | 非 commit dangling blob/tree | 无提交元数据、无内容着落判定对象；`git gc --prune` 不可逆，处置留人工裁定 |

## 7. 提交面

三仓按 axum → vue → root 顺序提交。每仓都在提交前 `git write-tree` 抢算一枚，提交后取 `git rev-parse HEAD^{tree}`，两枚**逐字符相同**（钩子未改写已 staged 内容）：

| 仓 | 提交 | 提交后 `HEAD^{tree}` | 与提交前 `write-tree` |
|---|---|---|---|
| stepby-axum | `dd9fd2ddcb6d0be712e64ea1ae141999c8c8693e` | `4a6427de7798e8c66f63c22d72bc40a655c18165` | 相同 |
| stepby-vue | `2182d6bd44f12983b9ce6f72bbe3a6eedcc5d124` | `2df802a213abcde4a39cdb8b1fb61369eeef56e7` | 相同（lint-staged 备份 `50f634a` 已定性并归档，见 §5） |
| 根仓 | `b3bf2b723165927c8fbc9ed66c0896a7ccd9dc03` | `70cc9ee6cc2bac5a897ee628178763a0c5ccab58` | 相同 |

- 提交前已手跑钩子会做的事：vue 侧 `eslint`（改动文件）EXIT=0、`prettier --check`（改动文件）全部合规，故钩子未改动任何字节；Rust/根仓无提交钩子。
- 根仓 `b3bf2b7` 为收口第一轮（代码 + 台账 §1–§4 + 基线刷新）；§5/§7 与 AGENTS 悬挂行的回填在第二轮提交。
- 收口第二轮根仓提交 `099deed`（悬挂证据入基线 + §5/§7 回填）同法对账：提交前 `git write-tree` = 提交后 `HEAD^{tree}` = `b36597fff4a9467baf312d58cfb3592e506ac585`。本轮（第三轮）为凭据轮，只补记第二轮哈希，不再自指。
- 未推送任何远端（根仓无 remote；两个子仓按指令只提交不推送）。
