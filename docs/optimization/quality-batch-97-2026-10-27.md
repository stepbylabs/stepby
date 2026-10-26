# 批九十七：全生产面操作者 ID 闸、失败计数 fail-closed、AI 历史租户/用户列与静默失败留痕

- 批次：b97（2026-10-26 深夜 → 2026-10-27）
- 上游：b96 台账 §1 的"形状锁只覆盖 `src/handler`"这一已知边界 + 本批全仓扫描
  （fail-open 形状、`try_get` 列名、best-effort 清理、前端手写列表页的失败态）
- 范围：`stepby-axum`（AI 面板操作者 ID、登录/TOTP 失败计数、AI 历史字段映射、
  调度器存储构造、备份文件删除、WebAuthn 过期 state 清理）、`stepby-vue`
  （AI 历史页租户筛选归一 + 失败态 + 回归测试）、根仓（台账/基线/门禁文档）
- 不做：§7 逐条列出（初始化期 `try_get(...).ok()`、事务 rollback、WS 发送、
  SSO cookie 用户解析等均经证据判定不属于本批缺陷类）

## 1. 结论先行

| 项 | 结论 | 证据 |
|---|---|---|
| AI 面板/历史操作者 ID fail-open（N-97-1） | `src/ai/handler.rs` 四处 `operator.user_id().parse().unwrap_or(0)` 全部改为 `user_id_i64()?`（畸形 `sub` ⇒ 401）。b96 的形状锁只扫 `src/handler/**`，而该文件在 `src/ai/` ⇒ 四处从未进过视野；锁的采集面改由 `prod_scan` 派生到**全 `src` 生产码**（`#[cfg(test)]` 刀口 + 测试专用模块剔除 + 体量下限） | `ai/handler.rs:81/251/397/448`；`middleware/auth.rs` 的 `production_code_never_parses_operator_sub_directly`；盘上变异（改回一处裸解析）⇒ 点名 `src/ai/handler.rs:81` 并 FAILED，还原后 `diff -q` 一致 + `touch` 到当下 |
| 登录/TOTP 失败计数 fail-open（N-97-2） | 计数存储值不可解析（或为负）时原先被 `.and_then(parse().ok())` 读成 `None` ⇒ 视作 0 ⇒ **锁定窗口被重置**。新增 `fail_count_from_store()`：缺失 ⇒ 0、合法非负 ⇒ 原值、**畸形/负 ⇒ 上限（按已锁定处理）+ WARN**；读失败仍是 503（不变） | `auth_service.rs:70`（纯函数）、`:713`（TOTP）、`:863`（密码）；单测 `fail_counter_parse_is_fail_closed_on_garbage`（7 条断言，含"超上限合法值不得夹取"对照）；盘上变异（改回 `.ok().unwrap_or(0)`）⇒ 红在"非数字必须按已锁定处理" |
| AI 历史管理视图租户/用户列恒 0（N-97-3） | `list_admin_history` 用 **camelCase** `try_get("tenantId"/"userId")` 去取 **snake_case** 列 ⇒ 两列对每一行都返回 0，前端「租户 / 用户」两列全显示 0；`unwrap_or(0)` 把"取不到列"洗成合法值 | `ai/service.rs:510-511`；回归测试 `admin_history_maps_tenant_and_user_from_snake_case_columns`（真实内存库、夹具 tenant=7/user=9）；盘上变异（改回 `tenantId`）⇒ `left: 0, right: 7`；全仓 `try_get` 列的 camelCase 形状扫描**仅此两处** |
| 静默失败留痕（N-97-4） | ① 调度器三处 `new_backend(...).ok()` 改为 `storage_for_archive()`：失败 WARN 带原因（归档/导出类任务不可用的**为什么**从此可查，控制流不变）；② 备份文件删除：目录不可解析 / 文件不在目录内 / 文件不可解析 / 删除失败**四类结局各自留痕**（此前一律静默跳过，而数据库记录照删 ⇒ 磁盘孤儿无人知晓）；③ WebAuthn 过期 state 清理失败 WARN（此前 `.ok()`） | `scheduler/mod.rs:160/195/331/1705`；`sys_backup_service.rs:1025-1060`；`webauthn_service.rs:622-626`；日志只带 `file_name()`，不写绝对路径（C.9） |
| AI 历史页筛选与失败态（N-97-5） | 租户筛选原为裸 `Number(tid)`：`abc` ⇒ `NaN` 拼进查询串、超长数字串 ⇒ `1e+21`，两者都只在后端 400 时才可见。改为 `parseTenantFilter()`：空 ⇒ 不筛选、非法 ⇒ 当场提示且**不发请求**（查询与导出同口径）；列表失败接 `ListEmpty` 的 `loadError` + 重试（此前失败与「暂无数据」不可分辨） | `views/monitor/aiHistory/index.vue`；`aiHistoryPage.test.ts` 3 例（非法输入不发请求 / 合法输入下发数字 / 失败态 + 重试恢复）；zh/en `aiHistory.tenantInvalid` |

## 2. 全生产面操作者 sub 形状锁（N-97-1）

### 2.1 立案事实

b96 引入 `Operator::user_id_i64()` 并替换了 `src/handler` 下所有裸解析，
但形状锁的采集根写的是 `CARGO_MANIFEST_DIR/src/handler`。`src/ai/handler.rs` 属于 `src/ai/`：

```
src/ai/handler.rs:81    let uid: i64 = operator.user_id().parse().unwrap_or(0);   // chat
src/ai/handler.rs:251   let uid: i64 = operator.user_id().parse().unwrap_or(0);   // list_my_history
src/ai/handler.rs:397   let uid: i64 = operator.user_id().parse().unwrap_or(0);   // remove_my_history
src/ai/handler.rs:448   let uid: i64 = operator.user_id().parse().unwrap_or(0);   // replay
```

`None`/0 在这条链上意味着"以用户 0 的身份查/删 AI 历史"：畸形令牌不会拿到 401，
而是落到一个**存在但不属于它的 user_id**。四处全部改为 `user_id_i64()?`。

### 2.2 落法：采集面由 `prod_scan` 派生

- `crate::common::prod_scan::{prod_files, require_volume, Scan}`：`strip_test_code = true`
  （注释里的 `#[cfg(test)]` 不作刀口）、剔除 `#[cfg(test)] mod …;` 声明的测试专用模块、
  跳过 `src/integration_tests/**`；
- 体量下限 **350 文件 / 50 000 行**（实测面远高于此；下限只挡"目录改名导致扫空"）；
- 检测器仍是原来那两个 needle（`user_id().parse` / `fn parse_user_id`），但 needle 用
  `concat!` 拼接 ⇒ 锁自己的源码不构成命中；测试代码在刀口之后，合成串不参与。

这条修的是一族缺陷而不止一处站点：任何**新增在 `src/handler` 之外**的 handler 都自动进面。

### 2.3 判据与变异

- 正控：真实树 0 命中（`production_code_never_parses_operator_sub_directly` 通过）；
- 盘上变异：把 `ai/handler.rs:81` 改回裸解析 ⇒ 该测试 FAILED 并逐行点名，
  `MUT_RC=101`；还原 `cp` 后 `diff -q` 逐字节一致并 `touch` 到当下（Rust 侧 mtime 纪律）。

## 3. 失败计数读取 fail-closed（N-97-2）

### 3.1 立案事实

两处（`check_totp` 与 `check_fail_count`）都写成：

```rust
let fail_count: Option<i64> = store.get(&key).await.map_err(503)?
    .and_then(|s| s.parse::<i64>().ok());
if let Some(count) = fail_count && count >= MAX { ... 429 ... }
```

读失败是 fail-closed（503），但**解析失败**落进 `None` ⇒ 与"键不存在"同义 ⇒ 0。
计数本服务只用 `incr_with_ttl` 写十进制，负值/非数字只可能来自外部写入——
而它恰好是"把锁定窗口清零"的最短路径（一次写入即绕过 5 次失败锁定）。

### 3.2 语义

`fail_count_from_store(raw, max) -> (i64, bool)`：

| 存储值 | 返回 | 理由 |
|---|---|---|
| 缺失 | `(0, false)` | 首次失败，正常起点 |
| `" 4\n"` / `"3"` | `(4, false)` / `(3, false)` | 容忍写入侧空白；不夹取超上限值（比较式负责判） |
| 非数字 / 空串 / 负数 | `(max, true)` | 本服务从不写这些值 ⇒ 按**已锁定**处理，WARN 留痕；键 TTL 会让异常态自行收敛 |

读错误照旧 503；WARN 不带键名（键含用户名，属可避免的 PII 落日志）。

### 3.3 判据与变异

`fail_counter_parse_is_fail_closed_on_garbage` 7 条断言覆盖上表每一行 + 超上限合法值对照。
盘上变异：把实现改回 `.parse().ok().filter(|n| *n >= 0).unwrap_or(0)` ⇒ 红在
"非数字必须按已锁定处理（fail-closed），不得读成 0"（`left: (0,false) / right: (5,true)`）；
还原后 `diff -q` 一致 + `touch`。

## 4. AI 历史管理视图：租户/用户列恒 0（N-97-3）

`list_admin_history` 的 SELECT 选的是 `tenant_id, user_id`，而 JSON 映射写的是：

```rust
"tenantId": r.try_get::<i64>("", "tenantId").unwrap_or(0),
"userId":   r.try_get::<i64>("", "userId").unwrap_or(0),
```

`try_get` 按列名取，camelCase 与 snake_case 不可能相等 ⇒ 两列恒 0；
`unwrap_or(0)` 让"取不到列"看起来像一个合法值，所以纯 UI 复核也发现不了
（0 也是平台租户 ID）。前端 `views/monitor/aiHistory/index.vue` 直接把这两列渲染出来。

- 修：`try_get("", "tenant_id")` / `try_get("", "user_id")`（JSON 键仍是 camelCase）；
- 回归锁：`admin_history_maps_tenant_and_user_from_snake_case_columns` 用真实内存库
  建表 + 夹具（tenant=7 / user=9），断言 `tenantId == 7`、`userId == 9`；
- 变异：改回 `tenantId` ⇒ `left: Number(0) / right: 7`；
- 全仓扫描 `try_get::<…>("", "<含大写>")`：生产码**仅此两处**，没有第二组同形站点。

## 5. 静默失败留痕（N-97-4）

### 5.1 调度器存储后端构造

`archive_storage_for_registry` / 日志清理 job / 启动补跑三处都写 `new_backend(...).ok()`。
`None` 的语义是"归档不可用"：archive 档保留期清理会 fail-closed 报"配置矛盾"、
依赖归档的导出任务直接失败——但构造原因（未知 backend / S3 凭据或 endpoint 缺失）
整个丢掉。抽成 `JobScheduler::storage_for_archive(&config)`：失败 WARN + 错误串
（只含 i18n 文案与 backend 名，不含凭据/绝对路径），控制流与返回值不变。

### 5.2 备份文件删除

原实现：`dir_canonical = backup_dir.canonicalize().ok()`，随后一条 `if let` 链——
目录不可解析、文件不可解析、文件不在目录内、删除失败**四种结局全部静默跳过**，
而 `delete_by_ids` 照常删记录 ⇒ 磁盘上留下无人知晓的孤儿文件。现改为四类结局
各自 WARN（带 `file_name()`，不写绝对路径）。

### 5.3 WebAuthn 过期 state

`get_state` 对过期 state 调 `delete_state(id).await.ok()`：删除失败被吞，
而键还有 TTL 兜底 ⇒ 行为不变，但"存储侧一直删不掉"不可见。改为失败 WARN。

### 5.4 判据

这三处都是**观测面**修复，不改控制流；它们由既有集成测试与门禁电池覆盖
（lib 1761 / 电池 80 把全绿），没有新增"形状"需要单独锁——按前言 ⑯(c)，
为不可能失败的场景补判据是负资产。

## 6. AI 历史页筛选与失败态（N-97-5）

- `parseTenantFilter()`：空 ⇒ `null`（不筛选）；`Number.isSafeInteger(n) && n >= 0` ⇒ 数值；
  否则 `'invalid'` ⇒ `ElMessage.warning` + **不请求**（查询与导出共用）。
  保留 `0` 的合法性（平台租户行可筛），与后端 `Option<i64>` 同口径；
- `<el-table>` 的 `#empty` 槽接 `ListEmpty`：`loadError=true` ⇒「加载失败 + 重试」，
  否则「暂无数据」；
- `aiHistoryPage.test.ts` 3 例：非法输入（`abc`）不发请求且提示；合法输入 `7` 下发的
  是**数字 7**（不是字符串/NaN）；失败态 → 重试成功回到正常态。

## 7. 分析过但**不**改的项（附证据）

| 项 | 结论 | 理由 |
|---|---|---|
| `initialize/{menu,tenant}.rs` 的 `try_get(...).ok()` | 不改 | 查询列名由本文件 SQL 写定、与 schema 同源；失配会先在其他路径响亮失败。改成 fail-loud 只会把初始化噪声化 |
| `shared_store/local_store.rs` 的 `txn.rollback().await` 丢弃 | 不改 | 已处于错误返回路径，rollback 失败无补救动作；再加日志只会在"磁盘满"时放大噪声 |
| `ws_handler` 的 `sender.send(...)` 丢弃 | 不改 | 客户端已断开时的正常结局；记录它等于给每次断线刷 WARN |
| SSO `end_session` 的 `claims.sub.parse().ok()` | 不改 | `None` 只会**少**做一次跨端吊销（fail-closed 方向），且 hint 校验独立成立 |
| 30 个列表页"缺 ListEmpty"候选 | **证伪** | 它们用的是 kebab-case `<list-empty>`，grep `ListEmpty` 漏掉；逐页核对 dept/logininfor/operlog/alert/webHook-log/backup 均已接线 |
| 前端其余 `.catch(() => {})` | 不改 | 绝大多数是 `router.push(...).catch()` / `ElMessageBox.confirm` 取消链；数据加载类的失败已由拦截器 Toast + 本批 `loadError` 通道覆盖 |

## 8. 验证与基线（收口轮断面）

### 8.1 本批实测

| 门禁 | 本批结果 |
|---|---|
| 后端 `cargo test -j 4 --lib` | **1761 passed / 1 ignored**（175.73s；电池内 1761 / 174.41s；`--list` 1762；`integration_tests::` 唯一名 348；**+2 / 消失 0** = AI 历史映射 1 + 失败计数 1） |
| `-p migration` / `-p governance` | **12** / **24**，均 EXIT=0 |
| `cargo clippy -j 4 --all-targets -- -D warnings` | EXIT=0（33.87s，真跑：`Checking stepby-axum`） |
| `cargo fmt --all --check` | EXIT=0 |
| 前端 vitest | **126 文件 / 1460 例**（EXIT=0，32.60s；电池内 24.6s；+1 文件 / +3 例 = `aiHistoryPage.test.ts`） |
| vue-tsc / eslint | EXIT=0 |
| 主套件全量单轮 | **1257 ✅ + 8 SKIP + ❌0 = 1265**（`_logs/b97_main_full.log`，`.exit`=0；入口 `index-TTV7IAcb.js` / **5,823,323** 字节；会话 13:24:13–13:56:12 UTC；数据集 full=true / planned=attempted=144 / zero=[] / envAbort=0；clickfail 0 / pageErrors 0） |
| deep 全量单轮（权威） | **93 模块 / 1366 ✅ / ❌0 / 32 SKIP / 3228.6s**（`_logs/b97_deep_full2.log`，`.exit`=0；数据集窗口 14:52:14.116–15:46:07.936 UTC，full=true / planned=attempted=93 / totalVerdictRows=1398 / envAbort=0；click 9 失败 / 1 未救回 / 3 形状） |
| a11y | **56 路由 / PASS=560 / FAIL=0**（`_logs/b97_a11y.log`，15:46:22–15:50:44 UTC，入口同 main） |
| 80 把电池 | **PASS 80 / FAIL 0 / UNRUN 0**（635s，`_logs/b97_gates2.log`；actgate 404 动作 / 覆盖 100% / 点击证据 338 / backlog 44 / stateLocked 22 / 56:56 落定（最慢 3699ms）/ 行内面 59/59 / 逐页一致；backendlog 窗 13:24–15:50Z = 3277 条 / 未登记 0；operlog = 729 条 / 失败 128 / 未登记 0） |
| backend-log 权威窗 | 13:24:00 → **16:15:00Z**：**3558** 条（INFO 3505 + WARN 51 + ERROR 2；全文件 3648、窗口外 90 不参与）/ 扫描 53 / 已登记 53 / 未登记 0 / 非 tracing 0 / 允许表未命中 0 / 条件型未触发但生产者仍在 8 / 停顿 0 / 允许表 24 |
| oper-log 权威窗 | 同窗：**729** 条操作 / **128** 失败 / 已登记 128 / 未登记 0 / 允许表未命中 0 / 允许表 83 |
| action-inventory | 56 页 / 404 动作 / 覆盖 100% / Σt=Σc=59 / backlog 44 / stateLocked 22（`_logs/b97_gates2.log` 内） |
| clickfail / console 豁免 | deep 9/1/3、已登记 1、未登记 0；main 0/0/0；两路断面 13:24–15:46（2.4h < 8h）。console 表 11 条 / 命中 11 / 主通道 16 / 兜底 0 |
| endpcov | 197 写路由 / 106 种已触达 / 106 未触达且全签名（`kind=todo` 0）；基线窗口同批更新为 14:52:14–15:46:07 |
| storm | 230 键 / 总 7176 次，无退步 |
| tenant-audit | `--full --gate` PASS（534 文件 / 候选 8，与基线差集 0） |
| sensitive route | `--strict` 缺口 0（381 路由 / 命中 58 / 已登记 56） |
| link-audit | tables=65 / routes=426 / apis=344 / pages=133；L0/L1/L2 全 0 |
| dbstate / testdata | CRIT 0 / WARN 0 / INFO 4（66 表）；testdata PASS |
| seed_diff | **漂移 0 / 豁免 89 / PENDING 0**（夹具按当前 exe `rm` 重建：127 迁移 / 252 菜单） |

### 8.2 两处偏差与处置（诚实记录）

1. **电池首轮 79/0/1（UNRUN `endpcov`）**：基线窗口停在 b96 的 09:03–09:56，
   而本轮数据集自证窗口是 14:52–15:46 ⇒ `assertFreshBaseline` 按设计拒绝比对。
   动作是**同批** `endpoint-coverage --update-baseline --operlog` 重生成（106 → 106，
   无放松），随后 `--gate` 绿，整把电池重跑得 80/0/0。这不是产品缺陷。
2. **deep 首轮 1365/1（M32「无控制台错误」）**：唯一错误是
   `Failed to load resource: net::ERR_INSUFFICIENT_RESOURCES`——浏览器内部资源耗尽，
   与产品码无关。处置按"先证明是环境耦合"走：
   - M32 单独复跑 ⇒ 0 控制台错误、EXIT=0；
   - 对两轮全量跑 `deep-verdict-diff` ⇒ **恰 1 条翻转**（`M32|无控制台错误 ❌→✅`），
     其余 1397 条逐条一致 ⇒ 没有第二处噪声；
   - 重跑全量单轮得 1366/0（权威轮 `b97_deep_full2.log`）。
   不把这条登记进豁免表：那是给"浏览器资源耗尽"配永久白名单，方向与 ⑯(c) 相反。

### 8.3 产物与新鲜度

- 嵌入式入口 `index-TTV7IAcb.js` / **5,823,323** 字节；main / deep / a11y 三段段首预检
  均打"产物新鲜且服务即产物"（同一枚 chunk 三次出现）；
- 后端重建并重启（PID 31308），日志 `stepby-axum/logs/b97_r1.log`（单进程，未重启）；
- 提交前对 `stepby-vue` 跑 `prettier --check` + `eslint --fix`——本批格式改动只有
  `aiHistory/index.vue`（在构建与门禁**之前**完成，产物即最终字节）。

## 9. 提交与树哈希（三仓）

`git write-tree`（提交前）与 `git rev-parse HEAD^{tree}`（提交后）**逐字符相同**才算
"权威轮测的字节就是提交的字节"（AGENTS ㊲）：

| 仓 | 提交 | 树哈希（前 == 后） | 变更 |
|---|---|---|---|
| `stepby-vue` | `34e7971` fix(ai+ui): 修正 AI 历史租户/用户列恒 0 与租户筛选裸 Number，补失败态与回归锁 | `ea52439976ea32eb81d631f86adaca5a741fa02c` | 6 文件 +196/−15（含新测试 1 + RUN-RECIPE §3.110 + endpcov 基线） |
| `stepby-axum` | `478fe91` fix(ai+auth): 操作者 sub 形状锁扩到全生产码、失败计数异常值按已锁定、AI 历史字段映射与静默失败留痕 | `16abca5c72f501c6ef82e36aec5432c7dba0287c` | 7 文件 +218/−65 |
| 根仓 | `e9098a8` feat(quality): 批九十七收口——全生产面操作者 ID 闸、失败计数 fail-closed、AI 历史字段映射与静默失败留痕 | `d5279f9e4880f7e1ecbbaaa9fe5d6de310711a6f` | 7 文件 +271/−23（台账、AGENTS、TESTING、两份基线、两个 gitlink） |

`stepby-vue` 的 pre-commit（lint-staged：`eslint --fix` + `prettier --write`）在提交时
**一字未改**：提交前手跑两把之后的 `git write-tree` 与提交后 `HEAD^{tree}` 相同；
它留下的两枚备份（`85ea753` / `62fbe21`）的树也都等于同一枚树哈希（见 §10）。

### 9.1 根仓补记

根仓提交 `e9098a8`：提交前 `git write-tree` = `d5279f9e4880f7e1ecbbaaa9fe5d6de310711a6f`，
提交后 `HEAD^{tree}` 同值 ⇒ 钩子（根仓无 hook）一字未改；两个 gitlink 一并指向
`stepby-axum 478fe91` / `stepby-vue 34e7971`。本段自身的补记由紧随其后的文档提交 `b0e7be4` 落盘（树
`b5a9abea5595fe86d47c1319cb716a9f8729689f`，仅改本段；同 b96 §9 的口径：树哈希只能在提交后读到）。

## 10. 悬挂提交

- 提交 `34e7971` 过程中出现 **2 枚** lint-staged 备份：
  `85ea753`（00:20:56，commitlint `subject-case` 拒绝那一次）与
  `62fbe21`（00:21:13，成功那一次）；
- 定性（比"分层回查"便宜且更强）：两枚的 `^{tree}` 与提交后 `HEAD^{tree}` **逐字符相同**
  （`ea524399…`），且 `git diff --name-only <backup> HEAD` 均为 **0 文件**
  ⇒ 结构上不可能携带未提交内容；
- 归档：`git commit-tree HEAD^{tree} -p 3d4bd57 -p 85ea753 -p 62fbe21` ⇒
  `34cdc30`，`refs/archive/lint-staged-backups` 前移；`archived` 26 → **28 枚**，
  逐枚 `rev-list` 核对；`dispositions` 26 → 28（每枚一句自足证据，无"同上"）；
- 三仓 `git fsck --dangling --no-reflogs` 的 **dangling commit 全为 0**；
  非 commit 残留按实：根仓 0 / `stepby-axum` 1 tree / `stepby-vue` 34 blob + 5 tree
  （承 N-91-1：无提交元数据、`git gc --prune` 不可逆，处置留人工裁定）；
- `dangling_audit.py` ⇒ `✅ 无新增不可达提交`；`--selftest` 保持 30 条双向。

