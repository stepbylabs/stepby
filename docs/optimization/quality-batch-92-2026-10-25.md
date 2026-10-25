# 批九十二：调度器告警评估进闸、运行监控页失败态与启动探活留痕

- 批次：b92（2026-10-25）
- 上游：b91 台账 §7 的 N-90-2（`alert:evaluate` 的定时/registry 执行路径未占闸）；b90/b91 已收口的"失败态不骗人"在运行监控页仍有整页复发；b90 §4 的"失败藏在成功形状里"在启动探活还有一处
- 范围：`stepby-axum`（告警评估定时路径进闸、启动探活 None 留痕）、`stepby-vue`（运行监控页五路取数失败态与刷新提示）、根仓（台账/AGENTS/TESTING/基线、悬挂备份归档）
- 不做：N-90-3（N-F/N-G 采集面迁移，改 N-F 必须重签 deep 全量）；b88 N-H/N-I 继承项；`git gc --prune`（不可逆，留人工裁定）

## 1. 本批结论先行

| 项 | 结论 | 证据 |
|---|---|---|
| 告警评估定时路径进闸（N-90-2 收口） | `alert_eval_once` 现在**持有** `alert:evaluate` 许可覆盖整轮评估；闸满 ⇒ 本轮跳过 + WARN + 决策指标，下一分钟重试，规则不丢 | `sys_alert_service.rs`；接线反查 16 → **17** 文件；单测钉"取闸先于 `service.evaluate_all()`"与"许可跨轮持有" |
| 运行监控页失败态（N-92-2） | 慢请求列表/Top 慢接口/错误列表/两个聚合卡/Redis 五路取数全部锚定结局：失败保留旧数据 + 持续错误条；空列表走 `ListEmpty`「加载失败 + 重试」；刷新提示等全部结局 | `observability/index.vue`；`observabilityPage.test.ts` 5 例（真实组件逻辑，只 mock API/modal/i18n） |
| 启动探活留痕（N-92-3） | `external_probes` 返回 `None`（轮次等待超时且无陈旧缓存）不再被 `unwrap_or_default()` 吞成空集合后打"健康检查完成"，改为 WARN + 明确跳过 | `health_probes.rs`；单测钉 `Some/None` 分形与 WARN 文案 |
| 域名验证负路径夹具 | 自定义域名夹具由 `.e2e.local`（mDNS，可能超时）改为 `.e2e.invalid`（RFC 6761 必 NXDOMAIN），断言收紧为 `200 + verified=false`；DNS 故障的 400 不再被误判为通过 | `main.mjs` 功能 71 复跑 16/16；`backend-log-audit` 补 `until` 日落语义（selftest 82 → 91），两表各一条窄口径日落登记 |
| 悬挂提交（用户指令） | 三仓 dangling commit **0**；本批提交产生的 lint-staged 备份继续并入 `refs/archive/lint-staged-backups`；基线 `archived` 逐枚核对 | 归档提交与基线更新见 §5 |
| 不做 | N-90-3、b88 N-H/N-I、`git gc --prune` | §7 |

## 2. 告警评估定时路径进闸（b91 N-90-2）

### 2.1 立项事实

b90 给 `POST /monitor/alert/{id}/evaluate` 的手动单条评估接入了 `alert:evaluate` 闸（`monitor_alert_handler.rs`），但**定时评估**（`alertEvalTask`，每分钟）与 registry 手动执行走的是 `alert_eval_once` → `SysAlertService::evaluate_all()`，整轮全表评估**没有占任何闸**。于是"管理员手点两条评估"与"调度器全表轮询"可以同时把 DB/Redis/sysinfo 压力叠加，闸只保护了较小的一条路径。b90 把这条登记为 N-90-2，理由是"要先设计闸满延后语义，不能静默跳过"。

### 2.2 落法：整轮持有许可 + 闸满可行动跳过

`alert_eval_once` 在构造 service、访问 DB 之前取闸，并把 permit 持有到整轮评估结束：

```rust
let _gate = match crate::common::resource_gate::try_enter(
    crate::common::resource_gate::HeavyEntry::AlertEvaluate,
) {
    Ok(permit) => permit,
    Err(err) => {
        tracing::warn!(entry = "alert:evaluate", action = "alert_eval_once", ...);
        return Ok(alert_eval_busy_summary().to_string());
    }
};
```

- **闸满不静默**：`try_enter` 已记 `rejected` 决策指标，`alert_eval_once` 再打一条带 `action` 的 WARN；返回文案进调度日志（`内置任务 alertEvalTask: …`）。
- **延后语义**：cron 每分钟一轮，本轮跳过即下一轮重试；`claim_fire` 的静默期判定不受影响，规则不会丢。
- **覆盖两条入口**：调度器与 registry 手动执行都经 `alert_eval_once`；单条手动评估仍由 handler 的 `try_enter` 覆盖，三者共用 `permits=2` 的同一把闸。

### 2.3 判据

| 判据 | 钉住什么 |
|---|---|
| `alert_eval_once_takes_the_gate_before_evaluating` | 生产码视图里 `alert_eval_once` 函数体内必须有 `try_enter(…HeavyEntry::AlertEvaluate)`、`let _gate =`（跨轮持有），且取闸位置在 `service.evaluate_all()` 之前；顺序反例必须能被同一条纯函数抓到；闸满文案必须点名入口/下一轮/规则不丢 |
| 接线反查表新增一行 | `alert:evaluate` 的第二条接线点 `src/service/sys_alert_service.rs` / `service.evaluate_all()`；反查文件数 16 → **17**，同一入口多行去重后仍等于 `HeavyEntry::ALL` 成员数 |

## 3. 运行监控页失败态（N-92-2）

### 3.1 立项事实

`monitor/observability` 的 `getSlowList` / `getSlowStats` / `getErrorList` / `getErrorStats` / `getRedisStats` 五路全部 `.catch(() => {})`：网络故障时统计卡片显示 0、表格显示"暂无数据"、Redis 指标显示「—」，与"真的没有慢请求/错误"无法区分；`handleRefresh` 先弹"刷新成功"再发请求，失败时用户以为数据已更新。`pageLoading` 声明后从未置真，根容器的 `v-loading` 是死绑定。

### 3.2 行为矩阵

| 场景 | 旧行为 | 新行为 |
|---|---|---|
| 初次加载失败（列表空） | 空表 + "暂无数据" | `ListEmpty`「加载失败 + 重试」；统计/Redis 顶部错误条 |
| 成功后再失败（列表非空） | 旧数据保留但无任何失败信号 | 旧数据保留 + 持续错误条（含重试） |
| 翻页/筛选失败 | 旧行 + 新页码，无信号 | 旧行保留 + 错误条；重试成功后错误条消失 |
| 刷新部分失败 | 立刻弹"刷新成功" | 任一路失败不弹成功；全部成功才弹一次 |
| Redis 失败 | 指标静默停在旧值/零值 | 旧值保留 + 统计错误条；重试恢复 |
| 加载中 | 根容器有一个永不生效的 loading | 顶部统计区与各卡片/表格分别有真实 loading |

### 3.3 测试

`observabilityPage.test.ts` 5 例（只 mock API/modal/i18n，页面逻辑全真实执行）：初次失败空态与错误条、成功后再失败保留旧数据并逐条重试、刷新提示等结局、翻页失败保留旧行、Redis 失败不覆盖旧值。运行监控页的空态改用 `ListEmpty` 单一实现（与 b88/b91 的列表失败态同形）。

## 4. 启动探活留痕（N-92-3）

`external_probes` 的返回类型是 `Option<Vec<…>>`：`None` 只来自"探针轮次等待超时且没有陈旧缓存"（off 档在调用前已早退），不是"零个外部依赖"。`startup_probe` 原先 `.unwrap_or_default()` 把 `None` 折成空集合，随后打印"启动探活：外部依赖健康检查完成"——什么都没探到却显示成功形状。现改为显式 `Some/None` 分形：`None` ⇒ WARN「本轮探活结果不可用（不阻断启动）」并返回；`Some` 的 DOWN/UP 聚合逻辑不变。

## 5. 域名验证夹具的确定性负路径与日志审计日落通道

### 5.1 立项事实

b92 首次 80 把电池红在两把审计上，来源同一条记录：main 功能 71 的自定义域名夹具写成 `custom<ts>.e2e.local`，而 `.local` 是 mDNS 保留后缀——解析器等待超时后，服务端按 DNS 故障返回 400 并打 WARN：

- backendlog：`DNS TXT 查询失败，域名验证未通过 domain=custom1792942940357.e2e.local error=DNS 查询超时`（15:42:30.838988Z，未登记 1 条）
- operlog：`POST /system/tenant/domain/verify/448 … HTTP 400`（15:42:30.840965Z，未登记 1 条）

这不是产品缺陷：DNS 故障 → 400 + WARN 是设计内行为。缺陷在**夹具**把"未配置 TXT"的负路径写成了"解析器可能超时"的环境耦合分支——断言当时写的是 `code !== 200 || verified === false`，于是 400（DNS 故障）和 200 + `verified:false`（NXDOMAIN）两种完全不同的结局都能把它判绿。

### 5.2 根修：`.invalid` 让负路径落在确定性 NXDOMAIN

`main.mjs` 功能 71 的自定义域名改为 `custom<ts>.e2e.invalid`（RFC 6761 保留 TLD，保证 NXDOMAIN），断言收紧为 `code === 200 && verified === false`——DNS 故障的 400 不再被接受。真跑复验：功能 71 **16/16**，自定义域名 verify 两次均 `code=200, verified=false`，17:07 之后日志里**零条**该 DNS WARN；子域名（免验证路径）保持 `.e2e.local` 不变。

### 5.3 审计侧：给"已修复缺陷的历史行"一条日落通道

历史行仍在日志/库里，审计窗口覆盖 15:20–16:52 时会被重新点名。两条处理都不是放宽判据：

- `oper-log-audit` 早有 `until` 日落语义（缺陷已修复、旧窗口审计行仍需定性）；新增一条窄口径登记 `POST ^/system/tenant/domain/verify/\d+$` + `HTTP 400`，`until: 2026-10-26 00:00:00`。
- `backend-log-audit` **原先没有 `until`**，只有"永久登记"与"窗口绕开"两条路——前者会把未来的 DNS 超时一起洗绿，后者把整段历史挡在采集面外。本批补齐同一语义：装载时校验 `until` 形状（坏形状抛错并点名字段）、匹配时 `record.ts < until` 才能命中（时刻取不到 ⇒ 不得借用日落豁免，fail-closed）、条目身份键包含 `until`（退役通道不会误删同名永久条目）、窗口越过 `until` 后条目进未命中（退役通道仍有效）。登记同样窄口径：`domain=custom\d+\.e2e\.local error=DNS 查询超时`，`until: 2026-10-26 00:00:00`。

`backend-log-audit --selftest` 82 → **91 条双向**（新增：`until` 之前命中 / 之后必红 / 窗口越过进未命中 / 时刻不可解析不得借用 / 合法值原样带出 / 四种坏形状必须抛且点名字段）。两条腿各自做盘上变异：忽略 `until` 条件 ⇒ 四条判定用例同时红；跳过装载校验 ⇒ 恰四条形状用例红，判定侧保持绿（两腿互不顶班）。还原后 `diff -q` 逐字节一致、md5 相同。

## 6. 悬挂提交

- 本批 `stepby-vue` 提交 `c4704fd` 时 lint-staged 新增备份 `f6ac58f`：其 `^{tree}` 与提交后 `HEAD^{tree}` 逐字符相同（`83209866c577b5ad6935ec85c9eecbe81ba71f56`），`git diff --name-only f6ac58f HEAD` 文件数 0 ⇒ 未携带任何未提交内容；逐枚证据写进基线 `dispositions`。
- 归档：`git commit-tree` 以旧归档 tip `0972a0e` 与 `f6ac58f` 为父生成 `ceaa88e`（tree = `HEAD^{tree}`），`refs/archive/lint-staged-backups` 前移；基线 `archived` **21 → 22 枚**，逐枚 `rev-list` 核对；`git fsck --dangling --no-reflogs` 的 dangling commit = **0**（仍有 40 个非 commit 的 blob/tree，按 N-91-1 留人工裁定）。
- 两次 `--update-baseline`：第一次在悬挂态按证据登记（不静默），归档后第二次把消失枚并入 `archived`；`--selftest` 保持 **30 条双向**，归档引用被改/被删两处盘上变异仍各判红。
- 三仓 `git write-tree`（提交前）与 `HEAD^{tree}`（提交后）逐字符相同：axum `af6ed3c5…`、vue `83209866…`、根仓见 §9。

## 7. 验证

### 7.1 构建与静态门禁（最终字节）

- `cargo fmt --check` / `clippy -j 4 --all-targets -- -D warnings` / `docgate` 全绿（电池内 2.3s / 25.6s / 41.6s）。
- 后端 lib：**1735 passed / 0 failed / 1 ignored**（`cargo test -j 4 --lib`，隔离轮 173.90s；电池内 229.7s）。`-p governance` **24** / `-p migration` **12** 单独复跑 EXIT=0（两把不在电池里，按"写了没接线=没写"保留本地载体）。
- 前端：`vue-tsc` / `eslint` / `prettier` 全绿；vitest **119 文件 / 1429 例**（21.44s）。
- 产物：`npm run build:embedded` 重建，`frontend-dist` 覆盖后由 `build-freshness.mjs` 自证「产物新鲜且服务即产物」——入口 `/static/js/index-BZXQuzHw.js` / **5,817,555** 字节。

### 7.2 浏览器套件（全部跑在最终产物上）

| 套件 | 结果 | 凭证 |
|---|---|---|
| main 全量 | **1265 通过 / 0 失败 / 8 SKIP**，会话 17:11:32–17:42:43Z | `tests/e2e/_logs/_main_b92_full_final.log`；段首预检入口 `index-BZXQuzHw.js`；clickfail 0 / pageErrors 0 / 未分类 console 0 |
| deep 全量 | **93 模块 / 1366 ✅ / 0 ❌ / 32 SKIP**，3021.1s，数据集窗口 17:42:52.511–18:33:18.635Z | `tests/e2e/_logs/_deep_b92_full_final.log`；与 b91 权威轮 `deep-verdict-diff` 两轮各 1398 条**逐条一致、翻转 0**；SKIP 棘轮 32 == 32 |
| a11y 全站 | **56 路由 / PASS=560 / FAIL=0** | `_logs/b92_a11y_final.log`；逐路由 56 行求和 560 == 汇总行，求和前剔除 `总计：` 同形行 |

### 7.3 80 把门禁电池

**PASS 80 / FAIL 0 / UNRUN 0（823s）**，逐门禁日志归档 `_logs/b92_gates_inner_final_gates.log`，汇总 `_logs/b92_gates_inner_final.log`。关键断面：

- `actgate`：**404 动作 / 覆盖 100% / 点击证据 338（83.7%）/ backlog 44 / stateLocked 22 / 56:56 落定**，逐页明细与基线完全一致。
- `backendlog`（窗口 15:20–18:52Z，读数时刻晚于窗口终点）：窗口内 **4421** 条（INFO 4322 + WARN 97 + ERROR 2）/ WARN·ERROR 扫描 **99** / 已登记 99 / 未登记 0 / 非 tracing 行 0 / 未命中 0 / 停顿 0；日落豁免恰命中 1 条历史行（15:42:30.838988Z）。
- `operlog`（同窗口）：操作 **1127** 条 / 失败 **193** 条 / 已登记 193 / 未登记 0 / 未命中 0；允许表 85 条逐条带理由。
- `clickfail`：deep 失败 9 条 / 未救回 1 条（b83 已登记的 M81 关闭动画）/ 未登记 0 类；main 0 条。
- `consolexempt`：表 11 条 / 命中条目 11 / 条目命中合计 16 次 / 主通道 16 / 兜底 0。
- `endpcov`：触达源 oper_log+reqstats / 写路由 197 / 触达 106 / 未触达 106，与基线逐条一致（基线窗口已按最终 deep 轮重生成）；`storm` 密度按 1695 次导航判定，无退步。
- 文档门禁（mdtable / heading / docnum / recover / linkaudit / nclaim / flagdisc / pyconsole）全部 PASS；`docnum` 对账 AGENTS 与 `current-baselines.json` 12 项 + 派生 1 组一致。

### 7.4 变异证伪（本轮新增判据）

- `backend-log-audit` 的 `until` 两条腿独立证伪：忽略条件 ⇒ 四条判定用例红；跳过装载校验 ⇒ 恰四条形状用例红、判定侧保持绿。还原后 `diff -q` 逐字节一致、md5 相同。
- 告警闸顺序锁：顺序反例（先 `evaluate_all` 后取闸）被同一条纯函数抓到；启动探活 `None` 分形由单测钉死。

## 8. 待处置

| 编号 | 事项 | 建议 |
|---|---|---|
| N-90-3 | N-F / N-G 仍留给后续批次 | 理由见 b90 §6；改 N-F 必须重签 deep 全量 |
| b88 N-H / N-I | 非行内控件面动作总数无闸 / 测试库单轮积压 | 继承项，未在本批动；动之前先答"这一面按什么尺守恒"与"回收作用面" |
| N-92-1 | 可观测页清空按钮与列表共用 `monitor:slowSql:list` 读权限 | 现状是迁移有意共用（平台专属前缀）；若要拆写权限，需同步迁移 + `PERM_ROUTE_TABLE` + 角色授权/治理，另立批次 |
| N-91-1 | 40 个非 commit dangling blob/tree | 无提交元数据、无内容着落判定对象；`git gc --prune` 不可逆，处置留人工裁定 |

## 9. 提交面

| 仓 | 提交 | 树哈希对账 |
|---|---|---|
| `stepby-axum` | `176cac815f7fdb8afd5a03e762c65c7bcbb68625`（`feat(quality): 批九十二后端——告警评估定时路径进闸、启动探活 None 留痕`） | 提交前 `git write-tree` = `af6ed3c5ffbf118c8dfc202e237b3a586446622e`；提交后 `HEAD^{tree}` 逐字符相同（无钩子改动）；提交后工作树干净 |
| `stepby-vue` | `c4704fdc9a4f0cc1b32dea0b3718120dc95d77fd`（`feat(quality): 批九十二前端与判据域——运行监控页五路失败态、域名负路径夹具改 .invalid、日志审计补 until 日落通道`） | 提交前 `git write-tree` = `83209866c577b5ad6935ec85c9eecbe81ba71f56`；提交后 `HEAD^{tree}` 逐字符相同（lint-staged 未改任何字节）；提交后工作树干净 |
| 悬挂归档 | 追加归档 `ceaa88ef406c8da2ad2be755c195003bc6980695`（parents = 旧 tip `0972a0e` + `f6ac58f`），`refs/archive/lint-staged-backups` 指向新 tip | `f6ac58f^{tree}` = `c4704fd^{tree}` = `83209866…` 且 `git diff --name-only f6ac58f HEAD` = 0 文件 ⇒ 归档前完成内容定性；基线 `archived` 21 → 22，两步 `--update-baseline` 均走工具通道 |
| 根仓 | `750f5564d3deaf04eb87b87d219a989ef43d6e2d`（`docs(quality): 批九十二收口——告警评估进闸、运行监控页失败态与启动探活留痕；until 日落通道与归档 22 枚`） | 提交前 `git write-tree` = `106e8ed9be47513201b20f499926ffa0ff54595b`；提交后 `HEAD^{tree}` 逐字符相同；提交后工作树干净 |

> 三仓提交前均手跑了钩子要做的事（`stepby-vue`：`eslint --fix` + `prettier --write` 全部 changed 文件，随后重建 `frontend-dist` 并在新包上重跑 main/deep/a11y 与 80 把电池；`stepby-axum`：`cargo fmt --check` 无差异），所以树哈希相等不是"钩子恰好没跑"，而是"将要测的字节就是将要提交的字节"。本表由收口第二轮根仓提交回填（与 b91 §8 同形）。
