# 质量批次 b367（2026-11-28）：用户创建趋势下推 SQL 分桶（与三处兄弟实现并轨）

> 接 b366。本轮继续"同类横向检索"：同一条**近 N 天按日分桶**在仓里有四份消费面，
> 其中三份早已在 SQL 侧聚合，只有用户创建趋势还在把窗口内逐行读进内存再分桶。

## 一、立案（回码取证）

四份"近 N 天按日分桶"的实现：

| 消费面 | 实现 | 形态 |
| --- | --- | --- |
| 登录统计 | `repository/sys_logininfor.rs:289 daily_counts` | SQL `GROUP BY day_bucket_sql` |
| 审计大屏操作量 | `repository/sys_oper_log.rs:580 stats_daily` | SQL `GROUP BY day_bucket_sql` |
| 前端错误趋势 | `repository/sys_frontend_error.rs:281 stats_daily_errors` | SQL `GROUP BY day_bucket_sql` |
| **用户创建趋势** | `service/dashboard_service.rs:437 list_create_times_since` | **逐行读 `create_time` → 内存 `HashMap` 分桶** |

第 4 处的代价：缓冲量 = 窗口内注册量（开放注册期无界），而消费方只要 `USER_TREND_DAYS = 30`
个点；它同时是 **两处** 的共用原语（工作台 `user_stats` 与报表快照 `snapshot_user`，
`sys_report_service.rs:1099`），一处形态落后两处都受影响。

不是"崩溃类"缺陷，是**资源上界与单源一致性**：三份兄弟实现已经确立了"日分桶在 SQL 侧、
日期键走 `day_bucket_sql`、窗口下界走 `local_day_start_utc`"的口径（b346），第 4 处留在内存里
既没有上界、也让"改偏移只改一处"的风险多了一个入口。

## 二、落地

### B367-1：`count_created_by_local_day` + `fill_create_trend`

- 新增 `dashboard_service::count_created_by_local_day(db, tenant_scope, begin) -> Vec<(String, i64)>`：
  - 裸 SQL + `GROUP BY {day_bucket_sql}`，与三兄弟同源（同一条方言表达式、同一偏移）；
  - 存活谓词走 `common::alive::USER_ALIVE_SQL`（NULL 也算存活——与 ORM 侧
    `user_alive_condition()` 由同一个 `$deleted` 字面量派生，不是第二版判据）；
  - 占位符按方言给（Postgres `$n` / 其余 `?`），日期键读取**上抛**（`raw_cell::required_str`），
    计数走 `raw_cell::cell_i64`（与兄弟实现同一严格度）；
  - 窗口起点由调用方传（`trend_begin()` = 本地零点对应的 UTC 瞬时），不在 SQL 函数里重算——
    窗口与补齐序列只能有一个来源。
- `bucket_create_trend(rows: &[NaiveDateTime])` → `fill_create_trend(day_counts: &[(String, i64)])`：
  仍是纯函数、仍负责"缺席的那天补 0"，只是输入从原始时刻换成 SQL 的日键计数。
- 两处调用点并轨：`dashboard_service::user_stats`、`sys_report_service::snapshot_user`；
  报表侧形状锁的 needle 同步改成新函数名（`snapshot_user_reads_the_shared_user_aggregates`）。

方案比较（铁律 4）：

| 方案 | 取舍 | 失败面 |
| --- | --- | --- |
| A. 保持内存分桶 | 零改动 | 行数无界；与三兄弟两套口径，改偏移要改两处 |
| B. 每消费面各写一条 SQL | 局部最省事 | 又回到"四份实现"（b89 的老故事） |
| **C（采纳）** | 一条 SQL 原语 + 一个纯函数补齐，两处调用点共用 | 需要同步两处形状锁 needle（已做） |

### B367-2：两把锁的口径更新（结构上防回退）

- `null_del_flag_rows_count_as_alive`：用户 4 处生产读点的判据从"4 处 ORM 构造器"改为
  "ORM 3 处 + 裸 SQL 常量 1 处"，并新增两条否定断言（不得手写 `del_flag` 比较）。
  只把数字从 4 改成 3 会让"裸 SQL 那处随便写"变成盲区，所以两种形态各钉一处。
- 新增 `day_bucket_is_not_hand_rolled`：生产视图必须出现 `day_bucket_sql(`，且不得出现
  `strftime` / `DATE_FORMAT` / `date_trunc` / `to_char(`——手写方言日期函数就是给三方言各留一份实现。

## 三、同类横向检索（铁律 3，逐维）

| 维度 | 检索键 | 命中点 | 判定 |
| --- | --- | --- | --- |
| 同一判据（分桶） | `day_bucket_sql(` | 4 处消费面（logininfor / oper_log / frontend_error / dashboard） | 4 处全部走单源；本轮把最后一份内存实现并轨 |
| 同一入口（窗口下界） | `local_day_start_utc(` + `today_local()` | 三兄弟各自计算窗口；dashboard 由 `trend_begin()` 提供 | 全部按本地日；生产码无 `::today_utc()`（datetime 锁继续钉住） |
| 同一渲染分支（前端） | `createTrend` | `UserTrendWidget.vue` + `echartsWidgetFailure.test.ts` | b156 已钉"`null` ⇒ 失败态、`[]` ⇒ 暂无数据"，本轮不改前端 |
| 共享工具调用方 | `list_create_times_since` / `bucket_create_trend` | 全仓 | 改名后零残留（形状锁 needle 已同步，活性能被 `snapshot_user_reads_the_shared_user_aggregates` 抓到） |
| 相邻面证伪① | 响应缓存失效 | `middleware/response_cache.rs` 白名单只有 `optionselect`（只回**类型**行） | 字典**数据**写不需要失效——不是缺陷（回码确认返回类型为 `Vec<SysDictTypeModel>`） |
| 相邻面证伪② | `dataset_delete_blockers` 全表扫描 | `service/report_dataset_service.rs:1307` | LIKE 预筛会因 JSON 空格/转义差异**漏判**（漏判=允许删掉仍被引用的数据集），保留"宁多扫不漏判"的既有裁决 |

## 四、验证

| 面 | 命令 | 结果 |
| --- | --- | --- |
| 变化面（看板/报表/趋势/两把锁） | `cargo test --lib -- dashboard snapshot_user it_user_create_trend trend_window_is_declared_once day_bucket_is_not_hand_rolled null_del_flag_rows_count_as_alive` | **32 passed / 0 failed** |
| 等价性（新增集成用例） | `it_user_create_trend_matches_window_count` | **passed**：分桶总和 == 同窗口 `COUNT(*)`；补齐后 30 点、最后一天 == 本地今天；`/dashboard/user-stats` 返回 30 点 |
| 编译 / 格式 / 文档 | `cargo check --lib --tests`、`cargo fmt --all -- --check`、`cargo clippy --lib --tests -D warnings`、`cargo doc` | 绿（0 warning） |

**变异实证**：把 `fill_create_trend` 的区间改成 `(1..=days)`（补齐序列整体后移一天）⇒
`trend_window_is_declared_once_and_used_by_both_products` 立即判红，回显
`[("2026-01-02",0),…]` 对 `[("2026-01-01",2),…]`——证明"最后一天必须是本地今天"这条判据真的在看日期。
备份文件覆盖还原后复跑 32/32 全绿（未用 `git checkout --`）。

## 五、探针（避免下轮重复立项）

- 只剩 `snapshot_login` / `snapshot_msg` 两条快照读点：前者走 `logininfor::daily_counts`（SQL），
  后者是计数聚合，均无逐行回传；
- `USER_ALIVE_SQL` 是裸 SQL 的**唯一**合法来路（`common/alive.rs` 头注释），新增裸 SQL 读点
  照此接线即可被两把锁同时覆盖。

## 六、终态

- 提交：`stepby-axum` `5ca6b80`（B367-1 + 两把锁口径）、`abedf3a`（移出误入仓的提交信息草稿）；
  根仓本台账 + CHANGELOG + 子仓指针。
- 悬挂审计：本轮无 vue 提交、无 stash 备份；复跑 `dangling_audit` 复核"无新增不可达提交"。
- 行尾纪律：`eolcheck` 三仓 OK。
