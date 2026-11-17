# 质量批次 b186 台账（2026-11-17）

轮次：**增量轮**（十轮节奏：b180 全量后 b181–b186 增量，本轮只测变化面，不跑全量）。

立项：起点三仓干净（b185 已全收尾，`red=[]`）。本轮接 3 路并行只读深审（后端 SQL 构造层、
前端组合子/契约层、门禁判据/e2e），每条发现**回代码取证并实测复现**——举证失实、
口径依赖属设计取舍、面大收益低的一律不落地并写明理由（§4）。每项真实修复含级联影响点
一并处理，禁止占位/TODO/mock。

## 0 起点核查（全部实测，非采信台账）

| 判据 | 读数 |
|---|---|
| 起点悬挂审计 `dangling_audit.py --json` | `red=[]`，根仓 0 / axum 0 / vue 历史已定性枚 |
| 起点工作区 | 三仓干净，无 stash |
| 前端全量单测 `vitest run` | 281 文件全过（EXIT=0） |
| 后端全量 `cargo test --lib` | 2364 passed / 0 failed / 1 ignored |
| **起点门禁实测** | `assertscan`（`--strict --baseline`）**FAIL：+2 literal-true**——b184 遗留真红（详见 §2.1） |
| `config_structure_audit` | 本机 `_yaml=None`⇒ 坏 YAML 报 0 finding（fail-open 实测复现） |
| `e2e_flag_discipline` | 仅注释提及的死字段 `config_reads=1`⇒ 漏报（实测复现） |

## 1 深审结论概览

| 面 | 结论 |
|---|---|
| 后端 SQL 构造层 | 4 条发现：3 条真实落地（`#` 注释族 ×2、SCIM 溢出）、1 条口径依赖登记候选 |
| 前端组合子/契约层 | 见 §2.5（代理报告回落，以本轮实测为准） |
| 门禁判据/e2e | 3 条真实落地（assertscan 真红、cfgstruct YAML fail-open、flagdiscipline 注释背书） |

## 2 落地项（每项含级联影响点）

### 2.1【严重·真红修复】assertscan 恒真断言 + fail-open（b184 遗留）
- **发现**：`deep-e2e.mjs:12987-13007` 的 TOTP「错误验证码不绑定」安全契约断言有两处缺陷：
  ① `.isVisible().catch(()=>false)` 把 locator 查询异常与"确实不可见"折成同一态——选择器改版/
  页面卡住时安全契约直接判 PASS（fail-open）；② 两条 `record(..., true, ...)` 是恒真断言，
  与 `assertscan --strict --baseline`（基线 total=0）直接冲突。起点门禁实测 **FAIL（+2）**，
  说明 b184 那批未跑全门禁就落地。
- **修复**：`visibleTri` 助手返回三态（`null`=查询抛错 → `recordSkip` 工具自曝，绝不冒充"未绑定"
  证据）；"未绑定"改为**正向证据**判据 `notBound = !enabledVisible && setupStillVisible`
  （`.verify-section` setup 向导仍在 = 确实没绑上），错误提示直接用 `errorMsg` 变量——均为
  可证伪表达式，无字面 true。
- **级联**：`assertscan` 基线保持 0（无需抬高棘轮）；`node --check` / eslint / prettier 全绿。
- **验证**：`assertscan --strict --baseline` 从 FAIL 转 **PASS**（0 处 / +0）；`run-gates --only
  assertscan` PASS；`assertscan --selftest` 自检全绿。

### 2.2【P1 安全】MySQL `#` 行注释绕过（AI SQL 守卫 + 数据集模板）
- **发现①** `ai/sql_guard.rs::strip_comments` 只剥 `--` / `/* */`，漏 MySQL 的 `#`（本项目支持
  `mysql://`）。`lex()` 把 `#` 当 Punct、其后文本继续词法化 ⇒ `SELECT * FROM sys_user # WHERE
  tenant_id = 5` 在守卫眼里"带租户谓词"、MySQL 实际执行时 `#` 后整行是注释 ⇒ 跨租户全表读 +
  LIMIT 硬顶双重绕过（PG/SQLite 下退化为 500，属拒绝方向）。
- **发现②** `common/dataset_sql.rs::validate_select_template` 注释黑名单同样漏 `#` ⇒
  试跑 `SELECT ... # note` 追加 `LIMIT 100` 后 MySQL 下 LIMIT 被注释吞掉、返回全表，
  与同模块 B4「末尾分号吞 LIMIT」是同一类"校验器放行的形态无法安全追加子句"缺陷漏网方言面。
- **修复**：① `strip_comments` 增 `#` 剥离分支（字面量内 `#` 由 `in_single` 先行保护）+ 模块文档
  补三方言统一口径；② 校验器注释检查加 `upper.contains('#')`（`upper` 来自 strip_string_literals，
  字面量 `#` 已抹为空格不误伤）。
- **证伪单测**：`mysql_hash_comment_cannot_smuggle_tenant_predicate_or_limit`（注释伪谓词必拒、
  字面量 `#` 不误伤、换行后 DML 现形、执行 SQL 不残留 `#`）；`test_comment_rejected` 补 3 条
  `#` 形态（含字面量对照组）。
- **验证**：`cargo test --lib sql_guard` 18/18、`dataset_sql` 17/17。

### 2.3【P2 可靠性】SCIM Users startIndex 溢出 DoS
- **发现**：`scim_service.rs:254` 用 `start_index.max(1)` 只有下界，OFFSET 以字面量拼进 SQL；
  u64 超大值（`18446744073709551615`）在 PG(bigint)/SQLite 溢出成 500——任意已认证 IdP 凭据
  可单请求打挂。同仓 `scim_group_service.rs:303` 早已 `clamp(1, i64::MAX)` 并注释说明，Users 漏改。
- **修复**：改 `start_index.clamp(1, i64::MAX as u64)`，与 Groups 同口径。
- **证伪单测**：`list_users_start_index_clamped_like_groups`（行为断言 + 与旧 `.max(1)` 的
  差异法活性断言 + 生产码形状锁）。`cargo test --lib scim` 22/22。

### 2.4【高·门禁】config_structure_audit 缺 PyYAML 静默 SKIP
- **发现**：`_yaml is None` 时 `_yaml_load` 返回 `"SKIP"`，所有 YAML 结构判据（yaml-parse /
  yaml-shape / compose services / CI jobs / Prometheus groups）静默跳过，报告照打"全部自洽"并
  返回 0。实测坏 YAML `findings=[]`。"读不出来"折叠成"没有缺陷"= 假绿。虽然主跑批 `run-gates
  pick_python()` 用带 PyYAML 的解释器，但该脚本 `--gate` 是可独立调用的门禁载体。
- **修复**：`main()` 生产路径 `_yaml is None` ⇒ EXIT=2（UNRUN：本轮判据没跑，不是通过），
  selftest 路径在其之前返回不受影响；selftest 显式跳过 yaml-parse 类并注明，且新增一条
  "缺 PyYAML 时坏 YAML 确实报不出 yaml-parse"的正控，为 EXIT=2 闸提供事实基础。
- **验证**：`--selftest` OK；独立 `--gate` EXIT=2；电池 `cfgstruct` PASS（带 yaml 解释器）。

### 2.5【中·门禁】e2e_flag_discipline 注释给死字段背书
- **发现**：`config_reads` 在含注释的 `tree_text` 上数读点 ⇒ `// CONFIG.dead is set here`
  即构成"有人读"，死字段漏报。实测 `config_reads=1`、`scan_source` 空。selftest 的 S3 夹具
  用真实代码读点，永远测不到这个漏判分支（夹具与生产口径脱钩）。
- **修复**：新增 `_strip_js_comments_keep_lines` 纯函数（逐行剥行注释/块注释、保留行结构，
  字符串内 `//` 不误判），`config_reads` 只在剥离后的代码视图数读点；SYNTH 增 S8 双向
  （仅注释提及必报 / 真实代码读点不报）。
- **验证**：`--selftest` 11 组 OK；原缺陷输入现在 `config_reads=0` 且死字段被点名；门禁 PASS。

### 2.6【附带】b185 预存格式债清零
起点 `cargo fmt --check` 对 b185 提交的 `data_rule.rs` / `data_rule_service.rs` 报格式差异
（长元组/长条件未折行）。本轮 `cargo fmt` 一次性清零，`git diff -w` 确认仅空白变化、零行为
影响（同 b184 全量 fmt 先例）。

### 2.7【会话中断半成品收尾·前端 P1】401 并发队列取消语义反向 + traceId 丢失 + 共享 error 串项
起点工作区有未记入本台账的 `request.ts` / `request.relogin.test.ts` 改动（会话中断留下）：
方向正确（两个真实缺陷）但留有 **1 处 TS2322 + 2 个失败测试**，且实现仍有第三个缺陷。
逐项收尾：
- **缺陷①（取消语义反向）**：旧实现 `triggerReloginDialog()` 用 `.catch(()=>{})` 吞掉用户取消
  ⇒ resolve ⇒ 调用方"取消"分支恒死，队列请求以 `sessionExpiredError`（带 `httpStatus=401`）reject，
  `permission.ts` 据此强制登出——用户明确选择"留在当前页"却被踢出。改为显式回传 `'confirm'|'cancel'`
  决策，取消走 `reloginCanceled`（不带 httpStatus）。
- **缺陷②（traceId 全丢）**：队列分支 reject 裸 error，唯一 attachTraceId 的 `.then` 因恒 reject
  不可达（死代码）。改为 `Pending401` 携带各自 traceId，flush/超时出口按项挂回。
- **缺陷③（半成品自带·共享 error 串项）**：半成品的 `flush401Queue(true, error)` 把**同一个**
  Error 传给所有排队项，`attachTraceId` 原地改写 ⇒ 不同 traceId 的并发 401 都读到**最后一项**的号；
  其测试给两项喂同一 TRACE 恰好掩盖。改为 `queueRejectionFor(decision)` 工厂逐项 new 错误，测试改
  用 **TRACE1/TRACE2 不同值**证伪。
- **TS2322**：`notifySessionExpired(): Promise<void>` 显式 `.then(() => undefined)` 保持公开契约。
- **测试竞态（两例超时根因）**：错误拦截器有 `await readBlobErrorBody` 微任务边界，`release()` 早于
  第二请求入队 ⇒ 触发二次对话框永久挂起；跨例残留 `reloginPromise` 让下例 `waitFor(show)` 恒假。
  加 `__testables.pending401Count()/resetReloginState()` 测试缝（生产零调用），测试等到队列 2 项再放、
  beforeEach 复位状态；断言改用 `i18n.global.t(...)` 译文比较（不绑定具体语言）。
- **验证**：relogin 6/6、级联 11 文件 103/103、vue-tsc/eslint/prettier 全绿。

## 3 判定不落地的发现（逐条取证，写明理由）

- **数据集试跑无租户谓词跨租户读取**（SQL 审计发现 3，P1 口径依赖）：`preview_dataset` 直接
  执行管理员预注册的 `sql_template`，无 tenant_id 注入。但这是**显式能力位管控的高危能力**
  （`report.designer=full` 按租户下发 + `report:dataset:edit` 菜单权限 + `ensure_designer_read`
  三层守卫），且模板定位是"管理员预注册参数化报表"，跨租户统计是合法用例。强行注入谓词会
  破坏"大而全 + 默认安全/显式开高危能力"的产品定位（AGENTS 最高优先级）。代理本人亦标注
  "若产品定义为受信任跨租户能力则属设计豁免"。**登记候选**：若后续产品明确禁止，则按
  `operator_tid==0` 收紧 capability 或引入租户视图白名单，需单独立项评审，不在本增量轮强改。
- **前端审计代理报告**：原代理任务记录被任务列表清理丢失，无法取证重述；已重新派发独立取证，
  以本轮实测为准，不采信任何未经回码验证的线索（见 §1）。

## 4 增量验证（只测变化面，全量按十轮节奏不跑）

| 面 | 命令 | 结果 |
|---|---|---|
| assertscan（真红修复） | `e2e_assertion_scan.py --strict --baseline` + `run-gates --only assertscan` | FAIL→PASS，0 处 / +0 |
| e2e 语法/lint | `node --check deep-e2e.mjs` / eslint / prettier | EXIT=0 / 0 / 合规 |
| AI SQL 守卫 | `cargo test --lib sql_guard` | 18/18 |
| 数据集 SQL | `cargo test --lib dataset_sql` | 17/17 |
| SCIM | `cargo test --lib scim` | 22/22 |
| flagdiscipline | `--selftest` + gate | 11 组 OK / PASS |
| cfgstruct | `--selftest` + 独立 `--gate` + 电池 | OK / EXIT=2(fail-closed) / PASS |
| 门禁自检电池 | `run-gates.py --only synth` | PASS 51 / FAIL 0 / UNRUN 0 |
| 后端 lint/格式 | `cargo clippy --lib -- -D warnings` / `cargo fmt --check` | 0 warning / EXIT=0 |

起点全量基线（本轮未重跑）：前端 vitest 281 文件、后端 lib 2364 passed。全量断面按十轮节奏
仍属 b180，下个全量轮再跑。

## 5 剩余挂账

- N-186-A（数据集试跑租户谓词）登记候选，需产品口径评审（§3）。
- 全量断面仍属 b180；本增量轮不动 `current-baselines.json`（承 b181–b185 惯例）。

## 6 终态回填

**提交**：axum `d4d6278` / vue `d14f88c`（含 §2.7 半成品收尾）/ 根仓 `9bd3100`（b186+b187 合并提交）。
三仓干净；vue lint-staged 钩子备份 `039da4b` 树哈希尺 = HEAD `d14f88c` 整树（diff 空输出）⇒
归档包装 `e698672` 并入 `refs/archive/lint-staged-backups`，`dispositions` 逐枚证据登记，
悬挂审计终态 `red=[]`（vue archived 127→128）。全量断面仍属 b180，本增量轮未跑。
