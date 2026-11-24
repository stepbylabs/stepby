# 质量批次 b317（2026-11-24，第 88 轮·变化面轮）

起点：根仓 `561e556` / axum `2858993` / vue `4e18882`（b316 终态）。三仓干净、
悬挂 23 枚零新增、无残留进程。全量断面 b304（前端）/ b308（后端），第 88 轮
按约定只测变化面。起点门禁子集 15/15 全绿（`docnum`/`heading`/`mdtable`/
`tenant`/`dupdoc`/`eolcheck`/`dangaudit`/`secretargv`/`cicheckout`）。

本轮打法：四路并行深扫（后端/前端/门禁/部署，Explore×4 very-thorough），
主审对每条候选**回码 + 可执行证伪**逐条核实——6 项门禁候选中 1 项被证伪排除（A1），
1 项部署族候选工具化复核后无真树受害者，最终坐实 4 项真缺陷并全部落地。

## 1 立项与处置总表

| 编号 | 级别 | 项目 | 来源 | 处置 |
|---|---|---|---|---|
| F1 | P2 | `audit/handler.rs::neutralize_formula` 危险前缀漏 `\n`（LF），CSV 公式注入同族绕过 | 后端深扫 | 落地（补前缀 + 可证伪断言） |
| F2 | P2 | 12 个手写列表页 `handleSortChange` 排序后不重置页码，第 N 页排序常落空集 | 前端深扫 | 落地（收敛到共享 `applySortChange`，一处覆盖全部调用方） |
| G1 | P2 | `secret_argv_guard` 用 `os.listdir` 只扫平面目录，嵌套脚本（真树 `scripts/bench/wrk-smoke.sh`）天然逃逸，与自称"全仓"矛盾 | 门禁深扫 | 落地（递归采集 + 采集链双向自检） |
| G2 | P2 | `bad_pg_argv` 正则写死字面 `$DATABASE_URL`，`${DATABASE_URL}` / `$DB_URL` 等整类逃逸 | 门禁深扫 | 落地（花括号 + 语义别名集，且不放宽到任意变量以免误报合规写法） |
| A1 | — | L5 本体接线被注释/echo 行冒充 | 门禁深扫 | **证伪排除**（见 §4） |
| 部署族 | — | migration down / health 分级 / 备份校验 / 配置空值 | 部署深扫 | 0 坐实（工具化复核无真树受害者，见 §4） |

## 2 落地项

### F1：CSV 公式注入 LF 前缀（`stepby-axum/src/audit/handler.rs`）

**取证**：`neutralize_formula` 的危险前缀数组为 `['=', '+', '-', '@', '\t', '\r']`，
OWASP CSV 注入的危险起始字符含换行 LF——与已列的 CR/TAB 同属控制字符前缀。
`csv_escape` 对含换行的字段会加双引号，于是 `"\n=1+1"` 这种"引号内以危险字符开头"
的形态此前不被加单引号中和。审计留痕导出人是平台审计员、被导出内容写入者是业务用户，
攻击链可达。

**修复**：危险前缀补 `'\n'`，与 `'\r'` 对称；测试加 `csv_escape("\n=1+1") == "\"'\n=1+1\""`
（修前返回裸 `"\n=1+1"`，可证伪）。

### F2：排序后页码归位（`stepby-vue`）

**取证**：`useCrudTable::handleSortChange` 写有 `queryParams.value.pageNum = 1`，
但 12 个手写列表页（frontendError / job-log / logininfor / MyLoginPanel / operlog /
message-log / role / task / user / webHook-EventCatalogSection / webHook-log / gen）
各自 `applySortChange(...); getList()` 漏了归位。第 5 页点表头排序仍请求第 5 页，
新排序下该页常为空集 ⇒ 用户见"排序后列表空了"，须手动翻回第一页。

**修复（单源收敛，非逐页补丁）**：全部排序入口的唯一实现 `applySortChange`
内部归位——`if ('pageNum' in target) target.pageNum = 1`，取消排序分支同样归位。
用 `in` 判定而非无条件赋值，保护 `sortDirection.test` 中只有排序键的纯方向对象
（不被塞入 `pageNum`，既有 `toEqual` 断言不破）。`useCrudTable` 删去自己的重复重置，
消除两处口径分裂。新增列表页自动获得此语义，结构上无法再漏。

**可证伪**：`sortDirection.test` 新增两条——携带 pageNum 的查询对象排序/取消排序后
归 1；不带 pageNum 的纯对象不得被塞字段。

### G1：口令守卫递归采集（`scripts/secret_argv_guard.py`）

**取证**：`collect_files` 用 `os.listdir` + `os.path.isfile` 只扫五目录的平面层，
而脚本 docstring 与 R1 声称"任何 shell 脚本"受管。真树 `scripts/bench/wrk-smoke.sh`
是 git 跟踪的 `.sh`，却因子目录天然逃逸——正是 b316 经验㉔"全仓结论必须有全仓载体"
的同型漏网。

**修复**：`collect_files` 改 `os.walk` 递归（目录名排序保证确定性），compose 仍按
文件名前缀识别。采集面 53→58 文件。selftest 加两腿：① 真树嵌套脚本必须在面内；
② 临时目录建嵌套违禁脚本，`scan()` 整条采集链必须点名（不只测谓词层）。
真树临时注入 `scripts/bench/_t/x.sh` 含 `redis-cli -a "$PASS"` ⇒ 门禁点名文件:行号；
清理后复绿。

### G2：口令守卫 pg 变量展开（`scripts/secret_argv_guard.py`）

**取证**：`bad_pg_argv` 正则写死 `\x24DATABASE_URL`（即 `$DATABASE_URL`），
`${DATABASE_URL}`（花括号展开）与 `$DB_URL` / `${PG_URL}` 别名同样会把完整 conninfo
（含明文口令）塞进 argv，却整类逃逸；selftest 只喂登记形状故恒绿。

**修复**：正则覆盖花括号 + 语义明确"整条 URL"的别名集（DATABASE_URL/DB_URL/
PG_URL/POSTGRES_URL/CONNECTION_URL，各含花括号形态）。**刻意不放宽到任意 `$VAR`**：
b316 的合规写法 `--dbname="$pg_safe_db"` 是无口令 conninfo 变量，泛化会误报——
"把合规判成违禁"比漏报更伤门禁可信度。selftest 违禁夹具 3→6 条。

## 3 四维度同类横查（每项落地即触发）

- **F1**：① 同一判据——`neutralize_formula` 是 CSV 公式中和唯一实现，`csv_escape`
  唯一调用方；② 同一入口——审计留痕导出全经 `csv_escape`（handler 内 3 处字段）；
  ③ 无 UI 渲染分支；④ 共享工具调用方——`csv_escape` 全调用点仅本文件，测试已全跑。
- **F2**：① 同一判据——`applySortChange` 是方向裁定唯一实现（b140 立），本轮把
  "页码归位"并入该函数；② 同一入口——13 个调用方（12 手写页 + useCrudTable）
  全部经此函数，grep 确认无一例外；③ 同一渲染分支——`sortWiring.guard` 采集面 15 个
  `.vue` 的 L1（调用 applySortChange）保持成立，归位随函数自动生效；④ 共享工具
  ——`useCrudTable` 重复重置已删，`sortDirection.test`/`sortWiring.guard` 全绿。
- **G1/G2**：① 同一判据——`RULES` 三谓词 + `collect_files` 唯一采集实现；
  ② 同一入口——`scan()` 被 `main` 真树检查与 selftest 合成立体共用，本轮把 selftest
  从"只测谓词"补到"测采集链"；③ 无 UI 分支；④ 共享工具调用方——run-gates 的
  `secretargv`/`secretargvsynth` 两把均指向本脚本，本体 + selftest 双绿。

## 4 证伪排除与不立项（逐条带证据）

- **A1（L5 注释/echo 冒充）**：门禁深审称 `scan_gate_bodies` 的 `in_run_block` 循环
  只跳过空行，注释掉的门禁本体与 echo 回显会被 `script in cmd` 子串命中而假绿。
  主审用只读导入实测：四把本体全注释 ⇒ `scan_gate_bodies` 返回 **4 条** finding
  （全报缺失，不是 0）；`echo ... --gate-qualified` 单行 ⇒ 4 条；裸 echo ⇒ 3 条。
  根因：`echo python scripts/x.py` 仍含脚本路径，而 `extra=()` 的裸本体还要求
  "脚本后无其它 flag"——注释/回显形态**照样命中 finding**。docstring 措辞"跳过注释"
  不精确，但无可达假绿 ⇒ 不立项。
- **部署族**：① migration down 用 `fn up` 搜索口径不符（实际在 `src/migrations/`
  且为 SeaORM 迁移 trait）；② health 已有 `ready`/`live` 分级与就绪 503 测试
  （`health.rs:578`）；③ rollback 的恢复有 `--confirm` + 预备份 + 产物名校验，
  backup 有 sha256 + `pg_restore --list` 结构校验；④ preflight 的口令/Redis 项有
  `-n`/`url_host` 兜底。逐条无真树受害者 ⇒ 0 坐实。
- **挂账重评**：B1–B8、C1–C3 已闭合（b303/304c 权威清单）；C4 password 策略
  （触发：合规要求）、C5 i18n 静态语言包（触发：体积影响首屏）触发条件在 b317
  均未满足，维持挂账。AK query fail-closed、配置 clamp、data-value、cancel-after-commit
  等逐项复核无新受害者，维持既有裁决。

## 5 验证断面（变化面轮）

| 项 | 命令 | 结果 |
|---|---|---|
| 后端 audit handler（F1） | `cargo test --lib audit::handler` | **6 passed**（含新 LF 前缀断言）|
| 前端排序（F2） | `vitest run sortDirection.test + sortWiring.guard` | **14 passed**（10+4）|
| 口令守卫 selftest + 本体 | `secret_argv_guard.py --selftest` / 本体 | 4 合规 + 6 违禁 + 1 注释 + G1 采集链；58 文件 0 违规 |
| G1 嵌套证伪 | 临时 `scripts/bench/_t/x.sh` 违禁串 | 点名文件:行号；清理后复绿 |
| fmt / clippy | `cargo fmt --check` | PASS |
| 前端类型 | `vue-tsc --noEmit` | PASS |
| 门禁子集 | `run-gates.py` 15 把 | PASS 15 / FAIL 0 / UNRUN 0 |

## 6 悬挂与提交

- 提交终态：vue `a6fd01a`（3 文件 +37/-2）· axum `58ce41c`（1 文件 +6/-1）·
  根仓 `884f23a`（6 文件 +189/-14，含台账/CHANGELOG/悬挂基线/gitlink）。三仓
  `git status --porcelain` 全 0，gitlink 与子仓 HEAD 一致。
- 悬挂：vue 提交时 lint-staged 备份 `736265f`（WIP tree = 提交后 HEAD^{tree} 整树，
  diff 零输出）已归档 `9a7d39a`（旧 tip + 本枚双父）+ dispositions 逐枚证据 +
  `--update-baseline` 登记；复审合计 23 枚全在基线、零新增。
- 提交顺序：vue → axum → root（脚本/台账/CHANGELOG + gitlink）→ backfill（本 hash 回填）。
