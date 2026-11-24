# 质量批次 b316（2026-11-24，第 87 轮·变化面轮）

起点：根仓 `0d44d40` / axum `f212ea6` / vue `4e18882`（b315 终态）。三仓干净、
悬挂 23 枚零新增、无残留进程。全量断面 b304（前端）/ b308（后端），本轮第 87 轮
按约定只测变化面。起点门禁 18/18 全绿（`_b316_baseline.log`，263s）。

本轮打法：**"口令纪律"全仓载体化**——b279 曾立"口令不进 argv"并写"全仓 0 残留"，
但那条锁只扫 preflight 自己；b316 深审在 rollback/compose 又抓到两处同族。四路深审
（后端/前端/门禁/部署），主审逐条回码 + 端到端复现，坐实 2 项（部署 D1/D2）、
前端 0 立项、后端 0 立项、门禁 2 候选逐条证伪排除。

## 1 立项与处置总表

| 编号 | 级别 | 项目 | 来源 | 处置 |
|---|---|---|---|---|
| D1 | P1 | `rollback.sh` pg_restore `--dbname="$DATABASE_URL"`（完整 conninfo 含明文口令进 argv，dry-run 还打进日志） | 部署深审 | 落地（拆 URL + PGPASSWORD + 无口令 conninfo + 端到端证伪） |
| D2 | P2 | 两处 compose 的 redis healthcheck `redis-cli -a "$$REDIS_PASSWORD"`（容器内 ps 可读口令） | 部署深审 | 落地（REDISCLI_AUTH 环境变量 + compose config 验证） |
| D1 连带 | P2 | `backup.sh` 错误日志打印完整 `$DATABASE_URL`（含口令） | 横查连带 | 落地（只打印协议前缀） |
| 门禁 G | — | pgscan S1 假正控 / 变量 SQL"假绿" | 门禁深审 | 排除（见 §4） |
| 前端/后端 | — | 六方向深审候选 | 深审 | 0 立项（逐条证伪） |

## 2 落地项

### D1：rollback pg_restore 口令进 argv（P1）

**取证链**：`scripts/rollback.sh:323`（修前）`run pg_restore --clean --if-exists --no-owner
--dbname="$DATABASE_URL" "$DB_RESTORE"`——`DATABASE_URL` 形如 `postgres://user:pass@host/db`，
整条进 argv（同机 `ps` / `/proc/<pid>/cmdline` 可读）；`run()` 在 dry-run 时 `echo "[dry-run] $*"`
又把口令打进日志。同脚本 mysql 分支用 `MYSQL_PWD`、同仓 `backup.sh` PostgreSQL 用 PG*
环境变量、b279 D2 立过"口令进 argv 同机可读"纪律并称"全仓 0 残留"——**只扫了 preflight，
漏了 rollback**。

**修复**：postgres 分支手拆 URL（scheme 后的 `user:pass@host:port/db?query`），口令做
百分号解码后走 `PGPASSWORD="$pg_pass"` 环境变量，`--dbname` 用无口令 conninfo
`postgresql://user@host:port/db?query`；dry-run 打印的命令因此也不含口令。提示语
（:289）从教用户 `--dbname="$DATABASE_URL"` 改为"PGPASSWORD 环境变量 + 无口令 conninfo"。
两处 `die` 只说缺哪段、不打印 URL。

**可证伪（端到端）**：mock `pg_restore` 在 PATH、`--dry-run` 跑通，输出中
`SUPERSECRET123` 出现 **0** 次、`--dbname=postgresql://admin@db.internal:5432/proddb?sslmode=require`
（无口令）；把脚本临时退化回旧口径，口令出现 **1** 次。

### D2：compose redis healthcheck 口令进 argv（P2）

**取证**：`deploy/docker-compose.db.yml:69`、`stepby-axum/docker-compose.yml:90`（修前）
`test: ["CMD-SHELL", "redis-cli --no-auth-warning -a \"$$REDIS_PASSWORD\" ping | grep -q PONG"]`
——`-a` 把口令进 redis-cli 的 argv。同仓 `backup.sh:224` 用 `export REDISCLI_AUTH`、
helm chart 也用环境变量，是既成纪律。

**修复**：两处改为 `REDISCLI_AUTH="$$REDIS_PASSWORD" redis-cli --no-auth-warning ping | grep -q PONG`
（该赋值只对这一条命令进程生效，不进 argv）。

**验证**：两处 `docker compose config` 均 EXIT=0，healthcheck 段显示 `REDISCLI_AUTH=...`；
改回 `-a "$PASS"` 时新门禁立即点名文件:行号。

### 连带：backup.sh 错误日志泄露完整 URL

横查"其它 `$DATABASE_URL` 进 argv/日志"发现 `deploy/scripts/backup.sh:287`
`err "无法识别 DATABASE_URL 协议：$DATABASE_URL"` 在协议不识别时把含口令完整串打进日志。
修为只打印 `%%://*` 协议前缀并注明"完整串含口令，不打印"。

### 新门禁：secret_argv_guard.py（口令不进 argv 全仓守卫）

根因是这条纪律**没有全仓载体**（preflight E3 只扫自身）。新建门禁扫
`scripts/*.sh`、`deploy/scripts/*.sh`、`scripts/*.py`、两处 `docker-compose*.yml`（现 53 文件），
剥注释后判三种形态：`redis-cli -a <口令>`、`mysql -p<口令>`、`pg_restore/psql --dbname="$DATABASE_URL"`；
自身文件豁免（只含规则说明与合成串）。selftest 4 合规 + 3 违禁 + 1 注释双向。

登记：`run-gates.py` GATES 新增 `secretargvsynth`/`secretargv` 两把（124 把），
`.github/workflows/ci.yml` 两把本体 + selftest 都登记（b312 G1 教训：GATES 与 CI 都不能漏），
`AGENTS.md`/`TESTING.md` 门禁电池数 122→124（docnum 门禁已复验 PASS）。

**可证伪**：临时把 compose 改回 `-a "$$REDIS_PASSWORD"` → 本体 EXIT=1 点名
`deploy/docker-compose.db.yml:71`；还原绿。

## 3 验证断面（变化面轮）

| 项 | 命令 | 结果 |
|---|---|---|
| 起点门禁 | run-gates.py 18 把 | PASS 18 / FAIL 0 / UNRUN 0（263s） |
| 门禁变化面批 | secretargv/docnum/prodsynth/helmmatrix/preflightsynth/dangaudit 等 8 把 | PASS 8 / FAIL 0 / UNRUN 0（21s） |
| 新门禁 | secret_argv_guard selftest + 本体 | 4+3+1 双向 / 53 文件 0 违规，变异即红 |
| rollback 端到端 | mock pg_restore + dry-run | 口令 0 次；退化回旧口径 1 次 |
| compose 解析 | `docker compose config` ×2 | EXIT=0，healthcheck 均走 REDISCLI_AUTH |
| shell 语法 | `bash -n` rollback/backup | 全 OK |
| run-gates selftest | `--selftest` | 89 条（新门禁清单结构不变式通过） |
| docnum | `--only docnum` | PASS（124 三处一致） |

## 4 不立项候选（逐条证伪）

- **门禁 G1（变量构造 SQL 假绿）**：pgscan 文件头明确记录"看不见 `format!` 拼出来、
  占位符来自另一个变量"，改造为"必须显式声明"后这类形态按设计放行（唯一漏网是
  "新增第四种声明"）。属有意设计权衡，非缺陷。
- **门禁 G2（S1/S2/S3 假正控）**：`s1_shared_helper` 夹具用 `sql_dialect::stmt(...)` 整体
  替换 `from_sql_and_values`，CALL_RE 命中 0，删 S1 分支确实仍绿——但真树无任何
  "from_sql_and_values + stmt(...) 组合"形态（grep 0），S1 分支本就不在扫描面内，
  删掉它不会造成任何真实假绿。属测试夹具不自洽，无真树受害者，非本轮缺陷。
- **前端 6 方向**（websocket/持久化/权限指令/表格高级/对话框/性能）：候选均已由既有
  守卫或框架语义覆盖，0 坐实。
- **后端 6 方向**（migration/调度/缓存/文件/错误码）：逐条证伪，与独立核查一致，0 坐实。

## 5 四维度横查汇总

- ① 同一判据：口令进 argv 三种 CLI 形态全仓 0 残留（新门禁 53 文件）；
  b279 E3 只扫自身的根因已由全仓载体补齐。
- ② 同一入口：rollback pg/mysql 两分支、backup.sh、compose 两处、helm 全部走环境变量。
- ③ 无 UI 渲染分支。
- ④ 共享工具：`DATABASE_URL` 的其它用法（backup.sh/db.sh 的 `case`/解析）不进 argv；
  连带修掉 backup.sh 错误日志泄露一处。

## 6 悬挂与提交

- 起点 23 枚已登记、无新增。本轮未改 vue/axum 源码，仅根仓脚本/配置/文档，
  预计无新增 lint-staged WIP；提交后复验。
- 提交：根仓（本提交）：新门禁 + rollback/compose/backup 修复 + GATES/CI 登记 +
  AGENTS/TESTING 计数 + CHANGELOG + 台账。
