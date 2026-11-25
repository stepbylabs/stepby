# 质量优化台账 b335（2026-11-25，第 108 轮变化面）

## 1 起点与基线

- 起点：根仓 `af31273` / axum `a20cac6` / vue `73c54c8`（b334 终态）。
- **特殊性：本轮起点三仓有未提交半成品**（根 2 脚本 + axum 2 文件 + vue 5 文件，含 1 个新守卫）。按用户指令"有未完成任务先分析再继续"，主审逐一回码判定：这是一轮进行到一半的 b335 工作（代码/测试齐、缺变异实证/台账/验证/提交），方向全部正确，本会话收口落地。
- 门禁数 **124**（AGENTS.md 同步，本轮无增删）。
- 三路深审新打法：前端交互细节（AQ）/ 后端 SQL 数据一致性（AR）/ 门禁采集面盲区（AS），均按全代码面铺开。
- 本轮变化面轮，按"每十轮全量"不跑全量（全量断面 b328 第 100 轮）。

## 2 逐项落地与四维度横查

### 2.1 cron 下次执行时间时区口径（接续 b334 §7 挂账专案）

- **命中点**：`stepby-axum/src/service/sys_job_service.rs::calc_next_valid_time`。
- **缺陷**：`find_next_occurrence(&Utc::now().with_timezone(&tz)).with_timezone(&Local)` 二次转换展示，把 `tz` 墙钟拖到进程本地时区。TZ=UTC 容器 + 配 `Asia/Shanghai` 时，03:00 的任务显示成前一天 19:00，而调度器按 03:00 触发——"页面显示与注册同源"（b321 契约）被破坏。b309 声称"find_next_occurrence 给 UTC 瞬间"是错误机制前提。
- **机制核实（本会话亲自回码）**：croner 4.0.1 `time/chrono_impl.rs::resolve_civil` 用 `self.timezone().from_local_datetime(&naive)`，返回 `DateTime<Tz>` = 入参时区墙钟，非 UTC。b334 §7 挂账的"方案 A（删除二次转换）+ 纯函数化"为最优解。
- **修复**：拆 `next_valid_time_with(cron, tz, now)` 纯函数（注入 now 供固定 base 取证）；`calc_next_valid_time` 转调它；展示直接 `dt.format(...)` 不再转 Local。
- **验证**：真值表 `next_valid_time_is_configured_timezone_wall_clock_not_process_local`（固定 base + America/New_York，期望次日 03:00；反证同 instant GMT+8=16:00 不同）；形状锁 `next_valid_time_never_converts_to_process_local`。**变异实证**：退回 `with_timezone(&Local)` → 2 条测试红（EXIT=101）。
- **用户可见链路**：`JobVo::from_model`（:232）填充 → 前端 `job/detail.vue:158` 展示，价值坐实。
- **四维度横查**：① `find_next_occurrence` 生产 3 处——scheduler 装载（丢弃结果）/ 展示（本修）/ is_due（同域比较），唯展示有二次转换；② `JobVo` 唯一填充点；③ 前端单列消费者；④ `calc_next_valid_time` 5 处调用方全列（校验用 is_none，不受展示影响）。同类闭合。

### 2.2 SQLite 元数据查询三个排除前缀的 LIKE 通配符转义

- **命中点**：`stepby-axum/src/repository/gen_table.rs::list_tables` 的 `base_where`。
- **缺陷**：`sqlite_%`/`_cf_%`/`AUTHS_%` 中 `_` 是 LIKE 单字符通配符，误排除"前缀 + 任一字符"的真实用户表（如 `AUTHSXcfg`）。b309 只修了 `_cf_`，另两处漏网。
- **修复**：三个前缀统一用 `LIKE_ESCAPE_CHAR` 单源转义 + `ESCAPE` 子句，杜绝副本漂移。
- **验证**：形状锁 `sqlite_excluded_prefixes_all_escape_wildcard`（三前缀各带转义 + 恰 3 个 ESCAPE 子句 + 合成反证）。**变异实证**：退回未转义 `sqlite_%` → 红（EXIT=101）。
- **四维度横查**：① 全仓 `NOT LIKE '…_%'` 副本——`soft_delete_policy.rs:440`/`initialize/tests.rs:1031` 是**测试夹具**内部表枚举（固定测试库、表由迁移产出，`sqliteXxx` 用户表不可达），判为同判据不同载体/后果（测试面 vs 生产元数据），不误伤故不动；生产查询唯 gen_table 一处。横查判定已记录，非漏网。

### 2.3 CI echo 伪接线假绿

- **命中点**：`scripts/ci_checkout_guard.py::scan_gate_bodies`。
- **缺陷**：b334 已堵"注释掉本体假绿"，但 `echo "python scripts/xxx"` 只打印不执行，子串判据仍认成"本体已接线"——与 `ci_lockfile_guard.py` 的 echo 过滤口径分裂。
- **修复**：`run_lines` 收集过滤 `echo ` 开头行；selftest 加 `bodies_all_echo` 合成反例（六把本体全 echo 必须抓 6 把缺失）；注释行过滤口径与 `ci_lockfile_guard` 对齐。
- **验证**：`cicheckoutsynth` PASS（合成双向）、`cicheckout` PASS（真树采集面）。

### 2.4 redis-cli 明文口令无空格形态漏判

- **命中点**：`scripts/secret_argv_guard.py::bad_redis_argv`。
- **缺陷**：`\s+` 只认 `-a secret`，`-a"secret"`/`-a'secret'`（无空格、口令紧跟引号，语义相同）漏判；对照组 `bad_mysql_argv` 已用 `\s*`。
- **修复**：`\s+` → `\s*` 与 mysql 口径对齐；selftest 加两条无空格引号形态。
- **验证**：`secretargvsynth` PASS（6 合规 + 11 违禁双向）、`secretargv` PASS。

### 2.5 异步失败双 toast

- **命中点**：`system/user/index.vue`（initPassword 配置失败）、`components/ExcelImportDialog/index.vue`（上传失败）的 catch 补弹 `msgError(t('common.failed'))`。
- **缺陷**：b324/b325/b331 已立"request 层 errorHub 统一弹 toast，页面 catch 再弹=同失败两条"纪律，但 b331 守卫只扫 notice-center 单文件，这两个逃逸副本未纳入。
- **修复**：两处删除重复 msgError（401 由会话框、其它由 errorHub）；`uploadRequest.ts` 注释订正为"所有失败已有可见结局"；新增 `doubleToast.guard.test.ts` 全 src 守卫（catch 块内禁 `msgError(t('common.failed'))`，本地失败例外白名单逐条带理由）。
- **本会话追加修复（同类自查）**：新守卫初稿手写 `scriptRegion` 用 `text.match(/<script…<\/script>/)` 只取第一 script 块——正是 b277 AG-1 已根治的双块 SFC 失明同族（真实载体 ChartCard.vue 两块）。改用共享 `maskVueForScan(src, true, {keepStrings:true})`（覆盖全部块），并加"重复 toast 写第二 script 块也必须扫到"合成正控。
- **验证**：守卫 5/5 PASS（含双块正控）；`exportReentry.guard.test.ts` 的 expect 参数顺序订正（vitest message 位置兼容）随改。

## 3 验证断面（变化面轮）

- 起点相关门禁 10/10 PASS（cicheckout×2 / secretargv×2 / docnum×2 / dangaudit / pcdisc / tenant×2 / 各 synth）。
- axum：fmt 0、clippy `-D warnings` 0（全 targets，本会话实测）；时区测试 2 passed（`next_valid_time_*`，含形状锁）、LIKE 测试 1 passed；**双变异实证**均红后还原（证据见 §4.1）。
- vue：doubleToast 守卫 5/5、exportReentry 4/4、request.upload 6/6（合计 15/15）；vue-tsc 0 条、eslint PASS、prettier 已格式化。
- eol 全绿；门禁数 124 不变（`run-gates.py --count` 实测 124）。

## 4 深审裁决（三路采集面 + 逐项回码）

本轮三路：**AQ 前端交互细节 / AR 后端 SQL 与时间口径 / AS 门禁采集面**。命中项已全数落入 §2（2.1～2.5），
下列为**逐项回码后判"不立项"**的候选，与命中项同源记录，供下轮复核：

1. **`sys_user_pref_service::now_hm_str` 用进程 `Local` 判免打扰窗口**（AR 候选，不立项）：
   DND 的 `now_hm` 与 `PrefModel` 的时间字段同属"服务器本地墙钟"口径（`common/datetime.rs`
   的存量纪律），单独改成 `[scheduler].timezone` 会让"用户设置 22:00 免打扰"与"邮件时间戳"
   两套时区并存；真正解法是引入用户级时区字段（新功能，需 DB 列 + 前后端契约），非本轮缺陷修复。
   **翻案条件**：出现"跨时区租户投诉免打扰时段错位"的实证。
2. **`ci_lockfile_guard` 的 echo 过滤用 `"echo " in stripped`（宽于本轮的 `startswith("echo ")`）**
   （AS 候选，不立项）：过度过滤的方向是**漏认本体 ⇒ 报"缺失"⇒ 响亮 FAIL**，不产生假绿；
   收紧成前缀匹配反而可能让 `run: cargo build && echo ok` 这类行重新进入判据面而误报。
   两处口径差异已在本节留档，不作为同类缺陷连改。
3. **`ci_lockfile_guard` 只认行首 `cargo <sub>`（`run: cd x && cargo clippy` 不在采集面）**
   （AS 候选，观察）：真树 `.github/workflows/*.yml` 逐行核对，11 条受管命令全部是
   `run: cargo …` 或块内缩进裸命令，当前零逃逸；改成"行内任意位置匹配"会把注释/echo 文案里的
   `cargo build` 拉回判据面，需要更强的上下文判别。**翻案条件**：CI 出现非行首形态的 cargo 命令。
4. **`find_next_occurrence` 另两处生产调用无同类缺陷**（AR 横查，已闭合）：
   `scheduler::validate_cron`（只判能否算出、结果丢弃）与 `sys_report_service::is_due`
   （`DateTime<Tz>` 与 `DateTime<Tz>` 比瞬时，两侧同源）均无二次转 `Local`，唯展示路径有问题。

## 4.1 变异实证（本会话复跑，非声明）

| 项 | 变异 | 结果 |
| --- | --- | --- |
| 2.1 时区 | `next_valid_time_with` 退回 `dt.with_timezone(&chrono::Local).format(..)` | `next_valid_time_*` 2 条 FAILED（left `2026-11-26 16:00:00` / right `03:00:00`），还原后 2 passed |
| 2.2 LIKE | `base_where` 退回 b309 旧串（只转义 `_cf_`） | `sqlite_excluded_prefixes_all_escape_wildcard` FAILED（gen_table.rs:647），还原后 passed |

## 5 悬挂提交

- 起点悬挂 23 枚全在基线。axum 提交无 WIP；vue 提交若生成 lint-staged WIP 按 b86 §12 树哈希尺回查归档。

## 6 提交

- 提交序：axum 先行（时区 + LIKE），vue 随后（双 toast + 守卫），根仓收口（两门禁 + 台账 + CHANGELOG + gitlink）。
