# 批一百零五（b105）质量收口 —— 显式操作的结局必须真实：刷新缓存不得假成功、列表失败不得装成空、提交/删除不得重复触发

- 日期：2026-10-28
- 轮次档位：**增量轮**（非十的倍数；按 2026-10-27 轮次节奏只跑变化链路 + 影响面 + 静态/数据面）
- 主题：**「结局真实性」**——三类"用户点了、界面说成功/说没有数据，但系统里什么也没发生"的形态
  1. 显式"刷新缓存"端点无论成败都回 `200 刷新成功`（后端假成功）；
  2. 8 个手写列表页把取数失败吞成"暂无数据"（无重试入口，其中 2 个连拒绝都逸出到全局）；
  3. 提交/删除在"校验/确认框"的异步窗口内可被连点两次（新增两条、叠两个确认框）。

## 0. 结论表

| 编号 | 级别 | 缺陷（改造前实测行为） | 落法 | 证据 |
|---|---|---|---|---|
| N-105-1 | 中 | `SysConfigService::refresh_cache` 的 scan/del 失败只打 WARN 后 `Ok(())` ⇒ `DELETE /system/config/refreshCache` 恒 200"刷新成功"，而 Redis 里一个键都没删（其它节点继续读旧值至 TTL 300s）。同族的字典刷新端点却是 fail-closed ⇒ 两个"刷新缓存"语义相反。且 handler 文档写"当前后端参数查询直接走 DB，无 Redis 缓存层"——**与实现相反**（H-4 已上两层缓存） | `refresh_cache` 改严格（失败 `Err`，返回真实删除数）；拆出 `refresh_cache_best_effort(who)` 供写路径旁路（主写已提交不阻断）；AI/上传三处写路径改走旁路；订正 handler 文档与 utoipa 响应（429/500） | 单测 `refresh_cache_is_strict_for_explicit_calls_and_best_effort_for_side_effects`：正常路径只删两层 `config:*`（`perm:`/`dict:` 一个不动）+ 故障注入（`db.close()`）严格入口 `Err(500, 点名扫描阶段)`、旁路档不 panic；盘上变异（恢复"失败即 Ok(0)"）⇒ 该用例转红 |
| N-105-2 | 中 | 手写列表页（不走 `useCrudTable`）的失败态仍是"暂无数据"：`system/dict/data`、`role/authUser`、`role/selectUser`、`notice/ReadUsers`、`online/MySessionPanel`、`scimGroup`、`tenant/index`、`tool/gen/importTable` 共 8 页。其中 `tenant` 与 `scimGroup` 的 `getList` **连 catch 都没有**（拒绝逸出到全局 errorHandler）；`importTable` 只用一条会自动消失的 toast | 统一接 `ListEmpty`（`loadError` + 重试）；失败清空陈旧行并置 `loadError`；成功置假；有旧数据的静默轮询失败不清屏（`MySessionPanel.silentRefresh`） | vitest：`listEmptyLoadError.guard.test.ts` 新增 ⑦（真实树 13 个手写列表页 / 0 违规）⑧（合成双向：缺接线必红、已接线/无取数/组合子页不误报）；盘上变异 A（把 `tenant` 页改回 `el-empty`）⇒ ⑦ 点名该文件；变异 B（判据恒 false）⇒ ⑧ 必红 |
| N-105-3 | 中 | `useCrudTable.submitForm` 的防重只在 `validate()` 回调里置 `submitLoading` ⇒ 校验窗口内第二次点击会再走一遍（新增两条记录）；`handleDelete` 无确认框互斥 ⇒ 连点叠两个确认框，依次确认发两次 DELETE（第二次对已删除行报错） | 入口**同步**置位 `submitBusy`/`deleteBusy`（响应式 ref 要等 DOM tick，来不及），「校验失败 / 取消 / 请求失败」三条出口全部释放；同步段抛错也释放 | vitest：同步连点两次只调一次 API（校验回调挂起模拟真实异步窗口）、校验失败/请求失败后闸复位可重试；删除连点只弹一次确认框、取消后闸释放。盘上变异（删 `if (submitBusy) return`）⇒ 对应用例转红 |
| N-105-4 | 低 | 告警规则页：渠道/模板下拉加载失败被 `catch(() => {})` 吞掉 ⇒ 空下拉无任何提示，用户会把规则存成"仅记录不通知"；行内启停的 `switchLoading` 是**全局单值**（注释写"该行 switch 置 loading"，代码锁住整张表：A 行在飞时点 B 行，B 行开关被静默翻回） | 下拉失败在弹窗内显示 `el-alert` + 重试（i18n `alert.form.optionsLoadFailed`）；启停改用 `useRowActionGuard` 的**按行互斥**（单一实现），并按 `guarded` 返回值回滚乐观状态（新增 `false`=被挡掉/取消语义）；接口失败在 action 内回滚后交回组合子 | vitest：`useRowActionGuard` 新增"返回本次是否真的执行"4 支断言 + 告警页接线反查（按行 loading、`if (!executed)` 回滚、catch 内回滚并 `throw`、失败提示与重试接线） |
| N-105-5 | 低 | `useRowActionGuard.guarded` 原先返回 `void`，页面无法区分"动作执行了但失败"与"根本没执行（被同步闸挡掉/用户取消）"——乐观更新的页面只能二选一：要么漏回滚失败、要么把失败当没点过 | 返回 `Promise<boolean>`（`false` = 被挡掉或取消；动作执行过即 `true`，失败由 `onError`/日志留痕）；既有两处"立即推送"调用方忽略返回值，行为不变 | 组合子 8 条用例（含旧 6 条全绿）+ 告警页接线 |

## 1. 立项取证（为什么是这三类、而不是"再加点功能"）

### 1.1 后端：同一族两个端点语义相反

`sys_dict_service::refresh_all_dict_cache` 早已是严格语义（scan/del 失败 `ServiceError::internal`），
而 `sys_config_service::refresh_cache` 是"失败即 WARN + `Ok(())`"。两个 handler 的文档也都写着
"刷新成功"。字典那一路遇到 Redis 故障会 500，配置这一路会 200 —— **同一个按钮文案、两种事实**。
更刺眼的是 handler 的文档注释：

```text
/// 当前后端参数查询直接走 DB，无 Redis 缓存层，此接口直接返回成功。
```

而 `get_config_value_by_key_cached` 的模块文档写着"两层缓存（`config:def:` + `config:{tid}:`）TTL 300s（H-4）"。
文档与实现相反，会让调用方以为这是 no-op 接口（"反正没缓存"）——**错的方向还是"少刷新一次没事"**。

### 1.2 前端：b102 修了 7 个面板，手写列表页这一族还剩 8 个

b102 N-102-12 把"加载失败装成暂无数据"收口到 `ListEmpty`，但采集面是 `useCrudTable` 页面与
个人中心面板。本轮用"有 `getList` + 渲染 `el-table` + 非组合子"派生采集面，实测 **13 个**手写列表页，
其中 **8 个**失败态仍与空态同形：

| 页面 | 改造前失败分支 | 后果 |
|---|---|---|
| `system/dict/data` | `.catch(() => {})` | 字典数据页显示"暂无数据" |
| `system/role/authUser` | 同上 | 角色的已分配用户列表空 |
| `system/role/selectUser` | 清空列表 | "没有可分配用户"（其实是请求失败） |
| `system/notice/ReadUsers` | `.catch(() => {})` | "无人已读" |
| `monitor/online/MySessionPanel` | `catch { /* 静默处理 */ }` | "没有其它会话" |
| `system/scimGroup` | **无 catch**（`try/finally`） | 拒绝逸出到全局；空表 |
| `system/tenant` | **无 catch**（`try/finally`） | 拒绝逸出到全局；空表 |
| `tool/gen/importTable` | 一条 toast（5 秒消失） | 空表，无重试 |

另 5 个手写列表页（`MyLoginPanel` / `patToken` 等）在 b102 已接好，故它们本轮只做回归。

### 1.3 前端：可重入闸只覆盖了行内动作，提交与删除没有

b102 N-102-10 给"立即推送"立了 `useRowActionGuard`（同步 `busy` Set + 确认后 `runningIds`），
但组合子的 `submitForm`/`handleDelete` 仍是"先 `validate`/`confirm`、成功后才置 loading"：

- `submitForm`：`submitLoading` 在 `validate` 回调里才置位 ⇒ 校验窗口内的第二次点击会各发一次请求；
- `handleDelete`：确认框渲染前的第二次点击会再弹一个确认框，两次都确认就发两次 DELETE。

告警页的启停开关还叠了第三种形态：`switchLoading` 是全局单值，注释写"该行"，实现锁的是整张表
（A 行在飞时点 B 行，B 行开关被静默翻回，且无任何提示）。

## 2. 落法

### 2.1 后端两档语义、一份实现

```rust
/// 严格：显式"刷新缓存"端点用（刷新本身就是用户动作，失败必须如实上报）
pub async fn refresh_cache(&self) -> Result<u64, ServiceError>   // scan/del 失败 ⇒ Err(500)
/// 旁路：写路径后用（主写已提交，失败只留痕）
pub async fn refresh_cache_best_effort(&self, who: &str)          // Err ⇒ WARN
```

- 调用面：`sys_config_handler::refresh_cache` 用严格档；`ai/config_service`、`upload_config_service`
  两文件三处写路径改走旁路（`?` 删除）——**不能**把"配置已写成功、只是缓存没刷新"变成 5xx；
- handler 文档订正为"两层共享缓存 + 扫描 `config:*` + 失败 5xx"，utoipa 增加 429（资源闸）/500；
- 错误文案点阶段（"扫描配置缓存键失败"/"删除配置缓存键失败"），便于直接排障。

### 2.2 前端：失败态、可重入、按行互斥

- `ListEmpty` 统一接线：`loadError` 失败置真 + 清空陈旧行 + `@retry="getList"`；
  `MySessionPanel.silentRefresh` 失败**不**置 `loadError`（后台轮询不该清屏，成功时清除历史失败态）；
- `useCrudTable`：`submitBusy`/`deleteBusy` 在**函数入口同步**置位（不能用响应式 ref——DOM 更新等
  下一个 tick）；`validate` 失败、`confirm` 取消、请求失败、`beforeSubmit` 同步抛错四条出口都释放；
- `useRowActionGuard.guarded` 返回执行结局；告警页按行 `runningIds` 绑 loading，用返回值回滚
  "被挡掉/取消"，接口失败在 action 内回滚后 `throw`（日志由组合子留）；
- 告警页下拉失败显示 `el-alert`（`alert.form.optionsLoadFailed`，zh/en 同步）+ 重试（一次补两路）。

### 2.3 判据（不是"再人工看一遍"）

`src/utils/listEmptyLoadError.guard.test.ts` 新增两腿：

- ⑦ 真实树：采集面由事实派生（`getList` + `el-table` + 非组合子调用），要求 `:load-error="loadError"`；
  采集面 `< 8` ⇒ 拒绝判据（"扫不全 ≠ 没缺口"）；实测 **13** 个 / 违规 0；
- ⑧ 合成双向：缺接线必红；已接线、静态表格（无取数）、组合子页面（由 ① 负责，不双罚）不误报。

## 3. 测试与变异证伪

### 3.1 新增/变化的用例（条数由 runner 自打）

| 文件 | 新增 | 覆盖 |
|---|---|---|
| `src/composables/useCrudTable.test.ts` | +5 | 同步连点只提交一次、校验失败释放闸、请求失败释放闸、删除连点只弹一次确认框、取消确认释放闸（既有 75 条全绿） |
| `src/composables/useRowActionGuard.test.ts` | +2 | 返回值语义（被挡掉/取消 false、动作失败仍 true）+ 告警页接线反查 |
| `src/utils/listEmptyLoadError.guard.test.ts` | +2 | ⑦ 真实树 13/13、⑧ 合成双向 |
| `service::sys_config_service::tests` | +1 | 严格/旁路两档 + 故障注入（关闭连接池） |

### 3.2 盘上变异（每条独立转红，还原逐字节一致）

| 变异 | 期望 | 实测 |
|---|---|---|
| A 把 `tenant/index.vue` 的 `list-empty` 改回 `el-empty` | ⑦ 点名该文件 | `FAIL … 手写列表页失败态回流：src/views/system/tenant/index.vue` |
| B `handwrittenListViolation` 恒 `false` | ⑧ "缺接线必须被抓"红（⑦ 会空转 ⇒ 合成正控是它可证伪的唯一来源） | `AssertionError: 缺 loadError 接线的手写列表页必须被抓: expected false to be true` |
| C 删掉 `if (submitBusy) return` | 连点用例红 | `FAIL … 同步连点两次只提交一次` |
| E `refresh_cache` 恢复"失败即 Ok(0)" | 严格档用例红 | `panicked … 不得回复'刷新成功': 0` |

> 前端还原按 RUN-RECIPE §3.99 连 mtime 一起还原（产物新鲜度闸读 mtime）；
> Rust 还原按 b88 §13.7 改 `touch` 到当下（cargo 按 mtime 判新鲜），否则会复用变异体二进制。

## 4. 影响面与"为什么没跑全量"

- 本批改动集合：后端 4 文件（配置缓存语义/调用面/文档/单测）；前端 16 文件（2 个组合子 + 8 个视图
  + 1 个告警视图 + 2 个 locale + 3 个判据/用例）。
- 全量（main 144 / deep 95 模块 / a11y 560）排在 **b110**；本批按轮次节奏跑：
  ① 本批产生变化的判据（组合子/守卫/页面用例 + 后端单测）；
  ② 影响面（受影响 main 功能组 + a11y 全站——8 个页面都在路由清单里）；
  ③ 静态与数据面（fmt/clippy/doc/vitest/vue-tsc/eslint/i18n）。
- **不跑 deep 的理由**：本批无 WS / 通知推送 / 深链 / 上传链路改动；受影响面全部由 main 的
  F21/F35/F64/F66/F69/F92/F104/F118/F126 覆盖（含 dict/refreshCache/tenant/scimGroup/alert 负路径）。
- **不跑两把日志判据的理由**：本轮只有分段（`--feature=`）主套件，没有全量轮数据集；
  按 AGENTS 前言 ㊱ 的窗口相交闸会判 UNRUN（"没跑"不是"通过"）。允许表**未改动**（本轮没有新增 WARN/ERROR 形态）。
- **提交面纪律（AGENTS ㊲）**：`stepby-vue` 的 pre-commit 是 lint-staged（`eslint --fix` + `prettier --write`），
  实测**改写 4 个被改视图**（`ReadUsers.vue` / `authUser.vue` / `selectUser.vue` / `importTable.vue`
  的属性换行，语义不变）。按纪律顺序执行：① 先手跑钩子要做的两件事 → 重新构建嵌入产物
  （`npm run build:embedded` → `npm run sync:embedded` → `--check` 通过，入口由 `index-Bu-N5aYp.js`
  换成 `index-D3069AGm.js`，20 文件 / `.map` 0）→ ② **在最终字节上重跑整轮判据**
  （main 受影响子集、a11y 全站、vitest、vue-tsc、eslint）→ ③ 提交时以 `git write-tree` == `HEAD^{tree}` 作证；
  钩子前那一轮的数字与最终轮**逐数相同**（见 §5 表），因此产物换名不是"行为变了"。

## 5. 收口数字与门禁

> 状态：**最终产物后的权威轮**（`index-D3069AGm.js`）；括号里另注钩子前那一轮的数字，两轮逐数相同。

| 门禁 | 结果 |
|---|---|
| `cargo test -j 4 --lib` | **1805 passed / 1 ignored**（EXIT=0，163.19s；`--list` 1806；`integration_tests::` 唯一名 361 不变） |
| `cargo fmt --all -- --check` | EXIT=0 |
| `cargo clippy -j 4 --all-targets -- -D warnings` | EXIT=0 |
| `RUSTDOCFLAGS="-D warnings" cargo doc --no-deps --document-private-items` | EXIT=0 |
| vitest（全量） | **140 文件 / 1555 例** 全绿（`Test Files 140 passed (140)` / `Tests 1555 passed (1555)` 由 runner 给；最终字节 29.62s，`_logs/b105_vitest2.log`；钩子前 23.79s，`_logs/b105_vitest.log`，逐数相同） |
| `vue-tsc --noEmit` / `eslint src`（最终字节） | EXIT=0（`_logs/b105_vuetsc2.log` / `_logs/b105_eslint2.log`） |
| main 受影响功能（21,35,64,66,69,92,104,118,126） | **100 检查 / 0 失败 / 2 SKIP**，EXIT=0；段首预检"入口 `index-D3069AGm.js` / 5,831,508 字节 — 新鲜且与服务一致"（`_logs/b105_main_affected2.log`；钩子前 `_logs/b105_main_affected.log` 同数，入口 `index-Bu-N5aYp.js`）；两轮 clickfail 0 / 未救回 0 |
| a11y 全站 | **560 检查 / 0 FAIL**（56 路由；最终轮见 §5.1） |
| 文档/基线锁（`docnum` / `mdtable` / `docheading` / `n_claim_check`） | EXIT=0（`_logs/b105_docnum.log` / `b105_mdtable.log` / `b105_docheading.log` / `b105_nclaim.log`；三处基线同批更新，见 §7） |
| `DELETE /system/config/refreshCache` 冒烟 | HTTP 200 `{"code":200,"msg":"刷新成功"}`（新 exe / PID 34260） |

### 5.1 a11y 明细

`stepby-vue/tests/e2e/_logs/b105_a11y2.log`（2026-10-28 01:00:42–01:05:18Z，`A11Y_EXIT=0`，**最终产物**）：

- 段首产物预检：`入口 /static/js/index-D3069AGm.js / 5831508 字节 — 新鲜且与服务一致`
  ——与同批 main 权威轮读到的是**同一枚 chunk**（两条腿跑在同一份产物上）；
- 逐路由 56 行（形如 `/xxx：PASS=10 FAIL=0`）求和 = **PASS=560 / FAIL=0**，
  与汇总行 `总计：PASS=560 FAIL=0 RECORDS=560` 逐数相同（求和时剔除 `总计：` 那条同形行，
  它是 AGENTS 前言 ⑧ 记过的翻倍陷阱）；
- 钩子前同一全量另有一轮 `_logs/b105_a11y.log`（00:50:06–00:54:29Z，入口 `index-Bu-N5aYp.js`）
  同为 56 路由 / 560 / 0，收尾打印 `未发现无障碍问题` ⇒ 跨产物同数。

## 6. 遗留与风险（按实登记）

- **N-105-A**：`refresh_cache` 严格化后，若 Redis 短暂不可用，管理员点"刷新缓存"会看到 5xx；
  这是**期望语义**（刷新没做成必须说没做成），但需要文案可读。若后续要"失败但已尽力"，
  应返回结构化结果（`deleted/failed`）而不是回到"永远成功"。
- **N-105-B**：`useCrudTable.handleUpdate` 的双击仍会发两次 GET（有 `updateRequestId` 丢弃旧响应，
  无副作用），未加同步闸——它不写库，优先级低于 submit/delete。
- **N-105-C**：`listEmptyLoadError` 的 ⑦ 腿按"有 `getList` + `el-table`"派生；若未来某页把取数
  函数改名（如 `loadRows`），该页会**静默退出采集面**。判据有"采集面 ≥ 8"下限，但单页改名
  仍可能不触发下限。根治需要从 API 调用点派生（成本高，登记为观察项）。
- **N-105-D**：两把日志判据与 deep/main 全量仍为 b100 口径（93 模块 / 1366 / 32 SKIP），
  b110 全量重生成；在此之前任何引用都要带批次口径。
- **N-105-E**：`alert` 页的下拉失败提示只覆盖"编辑弹窗打开期间"；若用户在**列表页**依赖
  `channelName()` 展示渠道名而后台下拉加载失败，列表会回退显示渠道 ID（现状保留：
  列表列有 `show-overflow-tooltip`，ID 可读且不误导为"无渠道"）。

## 7. 提交面闭环（树哈希 + 悬挂处置）

### 7.1 三仓提交与树哈希（AGENTS ㊲）

提交顺序 `stepby-axum → stepby-vue → 根仓`；每仓**先 `git add` 再 `git write-tree` 抢先取树**，
提交后取 `git rev-parse HEAD^{tree}` 逐字符比对（"钩子在提交时一字未改"本身就是判据）：

| 仓 | 提交 | `write-tree` == `HEAD^{tree}` | 树哈希 | 备注 |
|---|---|---|---|---|
| stepby-axum | `d1f65d5` | yes | `f4edbfe160e19f93011e022ed3cea57524636f87` | 无 pre-commit 钩子 |
| stepby-vue | `c0ec1df` | yes | `88f3f3bfabe79efd0f5b317604692fe3cca3159f` | 钩子跑了 eslint --fix + prettier --write，**字节未变**（内容已在提交前手跑过） |
| 根仓 | `9abc884` | yes | `19b212e6069bf49e19eec443fd4b53ab868ef44f` | 无钩子；含两枚 gitlink（指向上面两个提交） |

钩子前的准备按 ㊲ 三步执行：① 手跑 `eslint --fix` + `prettier --write`（改写 4 个视图）→
② `npm run build:embedded` + `sync:embedded`（入口 `index-Bu-N5aYp.js` → `index-D3069AGm.js`，
20 文件 / `.map` 0）并在最终字节上重跑 main 子集 / a11y 全站 / vitest / vue-tsc / eslint
（见 §5，两轮逐数相同）→ ③ 以树哈希作证。

### 7.2 悬挂提交处置（AGENTS ㉙/㊲）

`git fsck --dangling --no-reflogs`（只用可读口径，不写 `--lost-found`）实测新增 **2 枚**，
两枚都做了内容定性，然后归档进 `refs/archive/lint-staged-backups`（37 → **39 枚**，逐枚 `rev-list` 核对）：

- `656bdede139b6c759ab3d55191ba513935510829`（09:07:50，提交 `c0ec1df` 时 lint-staged 生成）：
  `^{tree}` 与提交后 `HEAD^{tree}` **逐字符相同**（`88f3f3bf…`）且 `git diff --name-only 656bded HEAD`
  为 **0 文件** ⇒ 结构上不可能携带未提交内容（b89 那条"比树不比行"的便宜尺）；
- `dcad94f7081e691be8ad467ca7e37e23e136352c`（08:56:49，**收口期我自己**执行 `git stash create`
  探钩子行为时留下，早于 `prettier --write` 4 秒）：与 HEAD 的差异恰为 4 个被格式化视图
  （ReadUsers / authUser / selectUser / importTable），**逐文件去空白后字符序列完全相等**
  ⇒ 内容已全部落地，差异仅为 prettier 的属性换行（`git diff -w` 会因行边界变化误报，不用它当尺）。

归档实现：`git commit-tree HEAD^{tree} -p <旧 tip> -p <备份>` 逐枚前移，末 tip `a56d679`；
基线 `dispositions` 从 37 → 39 且**每枚都带自足证据**（无"同上"指代），
末次审计 `EXIT=0`：三仓不可达提交 **0 枚**、归档引用覆盖 39 枚。**未做任何不可逆清理**
（`git gc --prune` 一律留待人工裁定，b86 N-5）。

### 7.3 收口后的状态

- 三仓工作树干净（根仓只剩本补记提交本身）；
- `docnum` / `mdtable` / `docheading` / `n_claim_check` / `dangling_audit` 在最终字节上全部 EXIT=0；
- 本轮**未推送**任何远程（根仓无 remote；子仓推送需显式指示）。
