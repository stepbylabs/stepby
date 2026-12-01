# 质量批次 b434：软删行的保留期——把"回收站"从只增不减变成有出有进

> 立项日期：2026-12-01 · 变化面轮（每十轮全量，本轮非全量）
> 结论：**给回收站补上"到期自动彻底删除"**（三档开关 + 与手动删除同一套实现），
> 并在落地过程中抓出 **1 个静默数据丢失缺陷**（级联删除按整批 ids 清关联）
> 与 **1 个只在 Postgres 上炸的隐患**（时间列绑字符串）。零挂账。

---

## 一、立项：b433 把"删除不可逆"改成了"删了能拿回来"，但没人负责把回收站清空

b433 交付的回收站有两个端点会**物理删除**软删行：`POST /system/recycle/purge`
（手动，逐条/批量）。除此之外**没有任何自动清理**。后果不是"不够优雅"，是**容量缺口**：

| 观察 | 数据 |
|---|---|
| 带 `del_flag` 的表 | 26 张（22 张进回收站 + 4 张逐条豁免） |
| 软删行的生命周期 | **永久**——删了就在库里躺着，直到有人手动点"彻底删除" |
| 自动清理入口 | 无（`cleanup_expired_logs` 管日志、管数据包、管回放记录，**不管软删行**） |

真实部署里没人会定期登进去点按钮（这正是"回收站会变成墓地"的经典形态）。
而且 b433 的界面里没有一句话告诉使用者"这些东西会留多久"——
`off`（永久留）与"会自己消失"两种语义对使用者是完全不同的决策依据。

## 二、实现

### 2.1 配置（`[recycle]` 段，平台级、启动只读）

| 键 | 默认 | 取值 | 说明 |
|---|---|---|---|
| `auto_purge_mode` | `off` | `off` / `dry_run` / `on` | 模式而非裸 bool。**非法值回落 `off`** |
| `auto_purge_retention_days` | `30` | 正整数天 | `≤0` 非法 ⇒ WARN + 回落默认（b419 口径） |
| `auto_purge_batch_limit` | `200` | `1..=1000`（夹取） | 单表单轮上限，积压大 ⇒ 多跑几天 |

**为什么非法值回落 `off` 而不是 `on`**：`[sys_log].retention_mode` 的非法值回落 `delete`，
因为那里的现状是"删"；这里现状是"不删"，回落 `on` 等于**一个字母的笔误开始物理删除用户数据**。
方向必须朝"少删"。

**为什么 `0` 天不是禁用**：`cutoff = now - 0` = 现在 ⇒ 下一轮清空全部软删行。
禁用只有 `auto_purge_mode = "off"` 一条路（与 `[log].file_retention_days = 0` 的"禁用"语义刻意不同）。

### 2.2 删除实现：与手动彻底删除**同一套**

`recycle_service::auto_purge(db, retention_days, batch_limit, dry_run)` 逐表：
同一事务内 `SELECT pk ... WHERE del_flag <> '0' AND COALESCE(update_time, create_time) < cutoff
ORDER BY <同表达式> ASC LIMIT n`，再逐条 `purge_one`（带时间谓词 + `del_flag` 条件 + 级联）。

四件事只有一份实现，因此不会分裂：

| 关注点 | 单源 |
|---|---|
| 哪些行算"已删除" | `del_flag <> '0'`（`sys_*` 用 `'2'`、`flow_*`/`report_dataset` 用 `'1'`） |
| 删除时间 | `DELETED_AT_EXPR` = `COALESCE(update_time, create_time)` |
| 级联关联行 | `RecycleTable::purge_children`（数值外键，登记表驱动） |
| 租户谓词 | `scope_predicate`（自动清理走平台视角 = 不过滤，与日志保留期同族） |

### 2.3 清理轮接线位置（不变量）

`cleanup_expired_logs_inner` 里，自动清理**必须排在 `retention_mode=keep` 早退之前**——
与 b420 数据包收敛同构：`retention_mode` 管的是"日志留不留"，回收站留多久是另一件事。
写在 keep 之后 ⇒ 为合规留日志的部署把回收站永久冻结，而管理端开关仍显示"已开启"。

## 三、落地过程抓出的两个缺陷

### 3.1 级联删除按**整批** ids 清关联 ⇒ 被恢复的行静默丢授权（b434 修）

旧 `purge(ids)` 的写法：`DELETE ... WHERE pk IN (ids) AND del_flag <> '0'`，
然后 `if removed > 0 { 按全部 ids 删 purge_children }`。

`rows_affected` 只说"删了几行"，**无法回答删的是哪几行**。同一批里混着
"刚被别人恢复的行"（`del_flag<>'0'` 把它排除在外）时：

```text
批量删 [role 90001(已删), role 90002(刚被恢复)]
  父行：只删掉 90001（removed = 1 > 0）
  关联：按 [90001, 90002] 全删 → 90002 的 sys_role_menu / sys_user_role 全没了
  结果：90002 这一行还在，但菜单权限与用户绑定消失（无日志、无归因）
```

修法：`purge_one` 逐条删（batch 上限 100/200，语句开销可忽略），
**只有父行真的删掉（`rows_affected == 1`）才动它的关联行**。
判据 `purge_cascade_only_touches_rows_it_actually_deleted`（一条能删一条不能删同批提交）。

### 3.2 时间列绑字符串：只有 Postgres 会炸

`COALESCE(update_time, create_time) < ?` 的 `?` 若绑格式化字符串，SQLite/MySQL 能比，
但 Postgres 的 `timestamp` 与 `text` 之间**没有隐式转换** ⇒ 类型错误。
本仓"只在某种后端炸"的形状已有多次教训（b430 的 `varchar(11)`、`purge_children` 的数值/文本外键）。
修法：`Binder::bind_datetime` 绑 `NaiveDateTime`（驱动按列类型编码）。

## 四、判据（每条都可证伪）

| 判据 | 钉住的退化 |
|---|---|
| `auto_purge_only_deletes_rows_past_retention` | 5 样本：超期删 / 期内留 / 在用留 / `update_time` 空回退 `create_time` 删 / 两列都空**永不删** |
| `auto_purge_dry_run_counts_but_deletes_nothing` | 演练只统计；同一判据下真删档删掉同一行（防"演练恒 0"的空转实现） |
| `auto_purge_respects_batch_limit_and_removes_oldest_first` | 单轮上限；**最老优先**（无序分批会让某些行永远轮不到） |
| `purge_cascade_only_touches_rows_it_actually_deleted` | 3.1 的回归钉 |
| `every_recycle_table_has_soft_delete_time_columns` | 22 张登记表在**真实 schema** 里都有 `update_time`/`create_time`（表达式不会引用不存在的列） |
| `cleanup_inner_every_err_arm_records_failure_and_folds_outcome` | 臂数 13 → **14**；且 `auto_purge` 调用点**早于** `LogRetentionMode::Keep` 早退 |
| `recycle_auto_purge_defaults_are_off` / `..._illegal_values_fall_back_to_safe_side` / `..._parses_from_toml...` | 默认 off；非法档位回落 off、`≤0` 天回落 30、批上限夹取；TOML 段级缺省与结构体一致 |
| `test_shipped_config_template_pins_auto_purge_off` | 入库模板不得把自动物理删除打开 |

## 五、同类横向检索（四维）

| 维度 | 检索键 | 命中点 | 判定 |
|---|---|---|---|
| 同一判据 | `COALESCE(update_time, create_time)` / `del_flag <> '0'` | `list`（b433）、`purge`（b433）、`auto_purge`（本轮） | 三处统一到 `DELETED_AT_EXPR` + `purge_one`；列表 SQL 改为引用常量 |
| 同一入口 | 清理轮 `cleanup_expired_logs_inner` | 日志 9 类 + 日志文件 2 类 + 数据包 1 类 + 回收站 1 类 | 回收站臂与数据包臂同位置（keep 早退之前），失败折叠进同一 `retention_outcome` |
| 同一渲染分支 | 回收站页面提示条 | `index.vue` 新增 policy alert | 三档文案各不相同（统一写"会自动清理"在 off 档是假承诺） |
| 共享工具调用方 | `Binder` / `purge()` | `purge()` 语义不变（返回真删行数），`purge_one` 新增；`Binder::bind_datetime` 新增 | 手动彻底删除的行为**只有一处变化**：级联只清真删行（3.1） |

## 六、验证

- 单测：`service::recycle_service::tests` 22 passed / 0 failed（含 7 条本轮新增）。
- 后端门禁：见 §七终态。
- 真机：见 §八。

## 七、门禁终态

```text
PASS 126 / FAIL 0 / UNRUN 5  （共 131，906s）
  ○ UNRUN actgate / backendlog / operlog / endpcov / clickfail
        （需要浏览器套件或后端运行日志，与本批无关的设计内未跑）
```

- 后端 `libtest`：**3038 passed / 0 failed / 1 ignored**（288s；b433 是 3028，本轮 +10 =
  回收站 6 条 + 配置 4 条）。
- 前端 `vitest`：**367 文件 / 3319 passed**（b433 3316，本轮 +3 = `recyclePolicy` 三档映射）。
- `cargo clippy -D warnings` / `cargo fmt --check` / `vue-tsc` / `eslint` 全绿。

**首轮门禁的 4 条红与本轮处置**（都是"新增内容没接进既有守卫"，没有一条是放宽判据）：

| 门禁 | 报什么 | 修法 |
|---|---|---|
| `fmt` | 新增 Rust 代码未 rustfmt | `cargo fmt --all` |
| `prettier` ×2（含自检） | 4 个前端文件不合规，且**两个新增文件未被 `git ls-files` 采集到**（自检 ⑩c 因此报"看得见但不合规、跟踪面里没有"） | `prettier --write` + `git add`；现 978 文件 / 不合规 **0**，自检 26 条双向 OK |
| `linkaudit` | `routes 454 → 455`、`apis 368 → 369` 计数漂移 | 新增 `GET /system/recycle/policy` 与前端 `getRecyclePolicy` 各 1 ⇒ 确认合理后 `--baseline`（L1 dangling-api / L2 orphan-table 仍为 0） |


## 七之二、预存红：`HeaderSearch` 的判据依赖调度运气

全量 vitest 首次跑（367 文件并行）报了一条：

```text
FAIL src/components/HeaderSearch/index.test.ts > querySearch：删空后重输相同词，旧在途响应不得重复追加（b191 票据证伪）
AssertionError: expected 2 to be 1  (index.test.ts:550)
```

单文件连跑 8 轮 **0 复现**（34/34 全绿），说明它是**载荷相关的假红**，不是我的改动引起
（本批没碰 `HeaderSearch`）。但假红会稀释所有信号（"看到红先怀疑是不是又 flaky"），按
「有缺陷必立项」一并处理：

- 根因形状：`vi.advanceTimersByTime(260)` 是**同步**推进——只跑定时器回调，**不排空回调里
  产生的 promise 作业**。全量并行（367 文件抢 CPU）时，回调后的微任务链会与随后的断言/
  下一段推进交错，观察到的 `pending` 计数取决于调度运气。
- 修法：改 `await vi.advanceTimersByTimeAsync(260)`（推进后先排空微任务再返回）。
  **判据不变**（`pending == 1` / `== 2`），只把"观察时刻"从运气变成确定。
- b304 已经在同一条用例上处理过一次（`Promise.resolve()` → `flushPromises`），
  同一条断言第二次因调度出问题 ⇒ 记录在此，若再复发就改为断言"落地结果只出现一次"
  （`options` 里 `stale` 计 0、`fresh` 计 1，这两条本就在用例里），而不是数在途请求。


## 八、真机验证（2026-12-01，`127.0.0.1:8080` + `data/stepby.db`）

### 8.1 `on` 档：远古软删行被清、保留期内的留下、级联跟着清

配置 `[recycle] auto_purge_mode = "on" / retention_days = 3000 / batch_limit = 200`，
重启后端后跑 `python scripts/realtime_probe.py recycle --db stepby-axum/data/stepby.db`：

```text
[PASS] 策略端点三键齐全 | status=200 mode='on' days=3000 limit=200
[PASS] 造数：两条角色删除成功（软删） | status=200
[PASS] 触发载体：清理任务创建成功（拿得到 jobId） | status=200 jobId=214
[PASS] 手动触发 cleanup_expired_logs 被受理 | status=200
[PASS] 远古软删行必须被自动彻底删除 | 剩余=0（retentionDays=3000）
[PASS] 保留期内的软删行必须留下（保留期不是空话） | 剩余=1
[PASS] 级联：被删父行的关联行一并清掉（不留孤儿） | 剩余=0
[PASS] 对照：未删父行的关联行必须保留 | 剩余=1
[PASS] 收尾：探针造的数据必须清空（不得留下下一轮的基线噪音） | 残留 total=0
子命令 recycle | FAIL 合计 0
```

后端日志实证（`scheduler/mod.rs:2480`）：

```text
INFO stepby_axum::scheduler: cleanup_expired_logs: 回收站自动彻底删除 1 行（保留 3000 天）: [("sys_role", 1)]
```

### 8.2 `dry_run` 档：只统计、不动数据

```text
policy 200 {'autoPurgeMode': 'dry_run', 'retentionDays': 3000, 'batchLimit': 200}
run 200
role94001_left [(1,)]            ← 远古行仍在库里
INFO ... cleanup_expired_logs: 回收站演练档（dry_run）——本会彻底删除 1 行（保留 3000 天），未动数据
```

### 8.3 默认档（整段缺省）：`off`，一行不删

把临时 `[recycle]` 段整段删掉重启后：

```text
policy_default: {'autoPurgeMode': 'off', 'retentionDays': 30, 'batchLimit': 200}
```

=> 存量部署升级上来**不需要任何动作**，界面会显示"未开启，数据一直保留"。

真机造的数据已全部清掉（`sys_role`/`sys_role_menu`/`sys_job` 里 `b434%` 残留均为 0），
临时配置段已删除（`config.toml` 中 `recycle` 出现次数 = 0）。


## 九、挂账

**无。**

## 十、提交

| 仓 | 提交 | 内容 |
|---|---|---|
| `stepby-axum` | `323e3bb` | `[recycle]` 三键 + `auto_purge` + `purge_one` 逐条级联 + `bind_datetime` + `/policy` + 10 条判据 |
| `stepby-vue` | `c015f9e` | `getRecyclePolicy` + `utils/recyclePolicy.ts`（3 条单测）+ 页面提示条 + HeaderSearch 假红治本 |
| 根仓 | `19f6ca4` | AGENTS 第 16 条 + deploy/README 配置矩阵 + CHANGELOG + 探针 b434 腿 + linkaudit/dangling 基线 + 本台账 |

悬挂提交：lint-staged 在 `stepby-vue` 留下的 WIP `03ef308`（`tree=35d712d` = `c015f9e` 整树、
`git diff` 0 行）⇒ 以旧归档 tip `5eaa0ea` 与本枚为父生成归档包装 `2266073`，
`refs/archive/lint-staged-backups` 前移并在 `dispositions` 写逐枚证据（40 位 sha），
`dangling_audit` 复跑 27 枚 = 基线。

