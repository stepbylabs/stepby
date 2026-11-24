# 质量批次 b312（2026-11-24，第 83 轮·变化面轮）

起点：根仓 `e9691e8` / axum `0f6a305` / vue `32a9f51`（b311 终态）。三仓干净、
悬挂 `red: []` 零新增、无残留进程。全量断面 b304（前端）/ b308（后端），本轮第 83 轮
按约定只测变化面。

本轮打法延续 b292 的"同类副本专项横查"，但针对 b311 刚修的两把锁做**反向逃逸审计**：
新锁声称覆盖某契约时，是否还有第三种语法形状从采集面逃逸。三路深审 20+ 候选，
主审逐条回码坐实 4 项、证伪其余，前端 0 发现。

## 1 立项与处置总表

| 编号 | 级别 | 项目 | 来源 | 处置 |
| --- | --- | --- | --- | --- |
| B1 | P2 | gen_table 元数据排序无主键兜底（b311 锁的第三种逃逸形状） | 后端横查 | 落地 |
| G1 | 中 | probe 零容忍门禁 CI 全程缺席，L5 清单漏钉 | 门禁横查 | 落地 |
| G2 | 中 | L5 子串判据假锁：裸本体被 --gate-qualified 冒充 | 门禁横查 | 落地 |
| G3 | 低 | 两把 Rust 门禁注释"断面值 vs 阈值"数字漂移 | 门禁横查 | 落地 |
| — | — | 前端零发现 + 后端 4 条 + 门禁 5 条深审候选 | 三路深审 | 逐条回码证伪（见 §3） |

## 2 落地项

### B1 gen_table 元数据排序无主键兜底（b311 锁的第三种逃逸形状）

`gen_table` 元数据查询（代码生成/导入表选择器）的排序走两段：先在变量构造处
`format!("{col} ASC/DESC")` 拼出 `order_by`，再以 `ORDER BY {order_by}` 嵌进三处裸 SQL
（SQLite/PG/MySQL 各一）。白名单 `DB_TABLE_SORTABLE_COLUMNS` 放开了 `table_comment`：
SQLite 下 SELECT 是 `'' AS table_comment`（恒空串），PG/MySQL 下多表可同备注或都空——
按该非唯一列排序 + LIMIT/OFFSET 分页时同值行相邻页重复/漏显（b286/b311 同源症状）。

**为什么 b311 两把锁都没拦住**：① b286 的链式锁只认 `.order_by(s.column, s.dir)`；
② b311 的裸 SQL 锁 `MARKER = "format!(\"ORDER BY "` 与采集条件都要求 `format!` 字面量
**以 ORDER BY 开头**，而 gen_table 的 SQL 是 `"SELECT ... WHERE {} ORDER BY {order_by} ..."`
（`ORDER BY` 在字符串中段），且真正的排序键在变量构造处——整族从两把锁的采集面逃逸。

- 三分支 order_by 一律追加主键兜底：SQLite 用原生列 `name`、PG/MySQL 用输出列
  `table_name`，方向跟随排序列（保证全序唯一）。
- `page.rs::dynamic_sort_arms_always_have_primary_key_tiebreaker` 新增第三条并列判据
  `order_expr_has_tiebreaker`：扫 `format!("{col}` / `format!("name` / `format!("table_name`
  三种排序表达式前缀，字面量内必须有逗号（tie-breaker）。采集面下限 3（gen_table 三分支），
  合成双向（带/不带 `, {pk}`）可证伪。

### G1 probe 零容忍门禁 CI 全程缺席

`probe_path_audit.py`（b278 立）钉四件事：后端 `/ready` 路由、helm readinessProbe 指向
`/ready`、liveness/startup 保持 `/health`、rollback 默认端点 `/ready`。本体在 GATES 表
（`probesynth` + `probe`），但 `.github/workflows/ci.yml` 的 doc-gates job 只跑它的 selftest
（实际上连 selftest 都没有）——全仓 workflow grep `probe_path_audit` 为 0。四个输入文件
（deployment.yaml / public.rs / health.rs / rollback.sh）都在 doc-gates 的 checkout 范围内，
不存在 b295 当时"CI 没输入"的边界。后果：CI 名义守就绪探针与回滚端点，实际一个文件不扫，
坏实例不被摘流、回滚失败被误报成功可以带进交付。

- ci.yml doc-gates job 补本体步骤 `run: python scripts/probe_path_audit.py`。
- `ci_checkout_guard.py::CI_REQUIRED_BODIES` 从三把扩到四把（加 probe 项），
  L5 selftest 期望条数 3→4，加"缺 probe 本体须红"坏夹具。

### G2 L5 子串判据假锁（裸本体被 --gate-qualified 冒充）

`scan_gate_bodies`（b295 立）声称"缺任一零容忍门禁本体即红，含双向自检"，但对
`extra=()` 的裸本体项判据是 `all(tok in cmd for tok in extra)`——空 extra 恒真，只要
命令行含脚本路径就算接线存在。`--gate-qualified` 那行天然含 `rust_hygiene_scan.py`，
删掉裸本体行、只留 qualified 行时守卫仍绿。主审探针实证：
`删除的裸本体行数: 2 / 删后仍含裸本体行? False / problems: []`——声明的不变量被证伪。

- 裸本体（`extra=()`）要求脚本路径之后无其它 `--flag`（`re.search(r"--[\w-]+", after_script)`），
  有 extra 的项（hygqualified）仍按参数匹配，两者互斥不重叠。
- selftest 加 G2 变异实证夹具 `bodies_rusthyg_qualified_only`（删裸行只留 qualified），
  断言必须点名 rusthyg 缺失。

### G3 两处注释数字漂移

`iflet_ok_scan.py:92` 与 `rust_hygiene_scan.py:80` 注释称"真实树实测面 = 393/394，
低于此说明采集通道坏了"，紧接的阈值却是 `MIN_FACE = 250`，当前真树实测 559。
按注释判断"面缩到 300 已被拦住"是错的（300 ≥ 250 实际放行）。属文档侧漂移，不改退出码。

- 两处注释改写为"393/394 是 b89 断面历史值；低于 MIN_FACE=250 才 FATAL；真树随重构增长
  （b312 实测 559）"，不再把断面值写成假阈值。

## 3 证伪清单

| 候选 | 回码结论 |
| --- | --- |
| 前端 8 个横查靶子（字节格式/上传回调/状态确认/候选源分页/取数竞态/图标注册/confirm出口/字段长度） | 全部不成立：守卫普遍"事实派生采集面 + 下限自证 + 差异法活性 + 合成双向"四件套，逃逸副本均为刻意例外或本已合规；**前端 0 坐实** |
| LIKE 转义配对（gen_table 6 处 + notice_read + global_search） | 不成立：全部成对声明 ESCAPE 或走 like_contains/LikeExpr.escape |
| b297 IP 库锁键 | 不成立：handler 与 scheduler 共用 `IP_LOCATION_UPDATE_LOCK_KEY`，形状锁双向钉死 |
| b286 链式排序 23 处 | 不成立：page.rs 采集面 files≥20/checked≥20 + 逐 arm 判据，全合规 |
| `apply_order` 生产排序入口 | 不成立：仅出现在 4 处 `#[cfg(test)]` 夹具，生产不调用 |
| 门禁数三处漂移 / CHANGELOG 断点 / docdelta 假绿 / 47 脚本游离 GATES | 全部不成立：--count=122 三处一致、台账覆盖至 b311、docdelta 无差异退 2 符合契约、carrier_gaps 覆盖全部 selftest 派发 |

## 4 同类横向检索（全局铁律第 3 条）

| 维度 | 检索键 | 命中与逐点判定 |
| --- | --- | --- |
| 同一判据 | 动态排序三种形态：链式 `.order_by(s.column` / SQL 前缀 `format!("ORDER BY ` / 变量构造 `format!("{col}` | 链式 23 处（b286 锁）、SQL 前缀 2 处（b311 锁，sys_notice_read 合规）、变量构造 3 处（gen_table 本轮补齐第三把锁）；三形态各有锁，不再有逃逸面 |
| 同一入口 | `DB_TABLE_SORTABLE_COLUMNS` / `READ_USER_SORTABLE_COLUMNS` | 两个白名单都放开了非唯一列，都需主键兜底；notice_read（b311）与 gen_table（b312）分别补齐 |
| 共享工具调用方 | `scan_gate_bodies` 的 `extra=()` 项 | iflet / rusthyg / probe 三把裸本体都走新的"无其它 flag"判据；hygqualified 走 extra 匹配；全覆盖无遗漏 |
| 同一渲染分支 | CI 零容忍门禁本体接线 | 四把（iflet/rusthyg/hygqualified/probe）全部在 ci.yml doc-gates job 有本体步骤，L5 清单同步到四条 |
| 文档判据副本 | `MIN_FACE` 注释断面值 | iflet 393 / rusthyg 394 两处同源漂移，一并改写为历史值+当前阈值口径 |
| 变异实证 | 每把新判据 | B1 去 tie-breaker 转红、G1 缺 probe 本体转红、G2 裸本体被 qualified 冒充转红（均含合成双向夹具实证） |

**连带修复**：B1 改 gen_table 同文件三分支 + page.rs 锁；G1/G2 改 ci.yml + ci_checkout_guard.py
同链路（清单/selftest/绿消息/注释四处同步）；G3 两脚本同判据一并修。每项落地即触发横查，无跨项遗留。

## 5 验证

- 后端 `cargo fmt --all -- --check` 干净；`cargo clippy --all-targets --all-features -- -D warnings` **0 warning**；
  `dynamic_sort_arms_always_have_primary_key_tiebreaker` 1/1（新增第三条判据 + 合成双向）。
- 门禁变化面 8/8 PASS（iflet/ifletsynth/docgate/docnum/eolcheck/dangaudit/gatesynth）。
- `ci_checkout_guard.py --selftest` + 本体全绿（四把接线 + 双向自检）；`probe_path_audit.py` 本体绿；
  `iflet_ok_scan.py --selftest` 34 条、`rust_hygiene_scan.py --selftest` 33 条双向。
- 主审三探针：L5 假锁复现（删裸行仍绿）→ 修复后转红；gen_table 三形态全仓扫描；
  门禁基线 9/9（起点）与 8/8（终态）PASS。

## 6 终态与提交

- axum：`gen_table.rs`（order_by 三分支主键兜底）+ `page.rs`（第三条排序锁判据）。
- 根仓：`ci.yml`（probe 本体）+ `ci_checkout_guard.py`（四把 L5 + 假锁修复 + selftest）+
  `iflet_ok_scan.py` / `rust_hygiene_scan.py`（注释校正）+ 台账 + CHANGELOG。
- vue：零改动（前端 0 坐实）。

- axum 提交 `f212ea6`（2 文件）；vue 零改动（前端 0 坐实，无 WIP 悬挂）；根仓为本台账 +
  CHANGELOG + ci.yml + ci_checkout_guard.py + 两把 Rust 门禁注释 + gitlink。

终态验证：fmt/clippy 0、门禁变化面 8/8、ci_checkout_guard 四把接线 + 双向自检绿、
probe/iflet/hyg 本体与 selftest 全绿、悬挂 `red: []`（无新增，本轮无 vue 提交故无 WIP）。
