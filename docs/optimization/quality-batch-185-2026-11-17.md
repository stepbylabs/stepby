# 质量批次 b185 台账（2026-11-17）

轮次：**增量轮**（十轮节奏：b180 全量后 b181/b182/b183/b184/b185 增量，本轮只测变化面，不跑全量）。

立项：起点三仓有 b185 进行中未提交改动（根仓 `db_state_audit.py`/`doc_heading_guard.py`/
`tenant-audit.mjs`、axum `data_rule_service.rs`+集成测试+locales、vue `latestRequest.guard.test.ts`/
`dict/data.vue`/`user/index.vue`），先逐项核验正确性与"是否有更优方案"，再接 3 路并行只读
深审（后端共享态/出站/事务、前端写侧竞态/表单双投/权限、门禁假绿/fail-open）。每条审计发现
**回代码取证**——举证失实、面大收益低、会引入 flake 的不落地并写明理由（§4）。每项真实修复
含级联影响点一并处理，禁止占位/TODO/mock。

## 0 起点核查（全部实测，非采信台账）

| 判据 | 读数 |
|---|---|
| 起点悬挂审计 `dangling_audit.py --json` | `red=[]`，根仓 0 / axum 0 / vue 3（均已定性登记） |
| 起点工作区 | 三仓各有未提交改动（b185 前半程产物），无 stash |
| 三个改动脚本 `--selftest` | db_state/doc_heading/tenant 全 `SYNTH_OK` EXIT=0 |
| 起点 Redis | WSL redis 已起但 `requirepass` 为空 ⇒ 后端带密码连不上（环境层，非产品缺陷）；`CONFIG SET requirepass stepby123` 后复跑全绿 |

## 1 落地项：b185 前半程产物（起点已有，逐项核验正确性后纳入）

### 1.1 后端 P0 — `like` 数据规则 fail-open 越权（写入侧 + 求值侧双向）
- **写入侧** `data_rule_service.rs::validate_dto`：新增 `like && value_type != fixed ⇒ 400
  error.dataRule.like_requires_fixed`。理由：`like` 是字面子串匹配，模式串只能来自 fixed 的
  `rule_value`（前端仅 valueType=fixed 才展示输入框）；放行 like+current_user/current_tenant
  会在求值期退化成 `LIKE '%%'` 匹配全部行，`Condition::any()` 的 OR 语意下一条放宽即整批
  越权（跨用户/跨租户可见）。空值仍由 `fixed_value_required` 拦。
- **求值侧** `build_conditions` 的 `"like"` 分支：求不出有效约束（非 fixed 或 rule_value 空白）
  就 `continue` 跳过该规则，与 `in`/`current_dept` 同口径——防存量脏数据/迁移写入绕过
  validate_dto 的路径。
- **locales** en-US/zh-CN 各加 `error.dataRule.like_requires_fixed`。
- **验证**：单测 `validate_like_requires_fixed_value_type`（like+fixed+非空放行、四种非 fixed
  拒绝、like+fixed 空值由另一判据拒、非 like 不受约束）+ 集成测试
  `test_data_rule_like_dirty_rule_is_skipped_not_match_all`（直插 3 条脏 like + 1 条生效 eq，
  断言只剩 eq 的 stepby，证明脏规则没把条件放宽成全表）。`cargo test --lib data_rule` 9/9。

### 1.2 门禁 P0 — 三个脚本的"读不出来 ≠ 没有"收口
- **db_state_audit.py**：`sensitive_tier_patterns` 过去对读失败/常量改名/解析 0 条返回空元组，
  让"敏感档是否严于全局"这条**唯一**检查静默跳过（假绿）。改一律 `RuntimeError`，`main()` 转
  退出码 2（FATAL，映射 UNRUN=本轮不作数，与 `gate_state` 三态兼容）；`src` 参数化供双向自检。
- **doc_heading_guard.py**：抽 `read_target_texts` 纯函数，`errors="replace"` 让 GBK 历史文件的
  ASCII 标题仍可判（与 n_ref_check 同口径），真 `OSError` 一律 FATAL——旧版
  `UnicodeDecodeError/OSError: continue` 会让 rel 留在索引却漏出 headings，令合法引用误报悬空
  （假红）。R3 leg 3 条双向。
- **tenant-audit.mjs**：`cursorDecision` 纯函数，读失败文件永不推进游标、永不当"未变化"跳过。

### 1.3 前端 P0/P1 — detailGuard 承诺面扩员（b181 起的"新增须作废在飞详情"族）
- `dict/data.vue`：`getTypes` 是第三条独立时间线（路由参数 watcher 含 keep-alive 失活期触发），
  加 `typeGuard`（invalidate/begin/isCurrent），防旧响应串 `dictType/defaultDictType/loadError`。
- `user/index.vue`：`handleAdd` 加 `detailGuard.invalidate()`，防在飞 `getUser(A)` 以"新增"身份写回。
- `latestRequest.guard.test.ts`：WIRED_TARGETS 的 dict/data 增 `getTypes`；INVALIDATE_SITES 增
  user/rateLimit/dict/data 的 handleAdd（rateLimit/dict 在 b183 已补代码但一直未进承诺面）。

## 2 落地项：本轮深审新增（每项含级联影响点）

### 2.1 【真实回归修复】tenant-audit 增量游标塌缩（P0）
- **发现**：1.2 的 `cursorDecision` 初版把 `advance = !skip && code !== null`，而 `nextCursor`
  每轮**整体重建**。未变化且可读的文件 `skip=true ⇒ advance=false ⇒ 不写 nextCursor[key]`，
  于是该文件从新游标消失。实测：无变更连续跑两轮，游标从 **567 条塌缩到 1 条**，增量退化为
  近乎全扫，且 `skippedFiles` 归零会误触发 `annotateCallers`/`ruleAllowlistedCallSites` 全量副产物。
  更隐蔽的是 1.2 加的 selftest 把这条坏行为写成了断言（`未变化读成功 ⇒ advance:false`），
  **self-test 自身编码了 bug**，是典型的内部一致假绿。
- **修复**：`advance = (code !== null)` 与 `skip` 正交——凡成功读到（含被跳过的未变化文件）
  都登记 sig，仅读失败不登记；循环里把"先登记游标"提到 skip 分支之前。selftest 改为
  `未变化 ⇒ {skip:true, advance:true}`，并补 `sig 变 + 读失败 ⇒ 不推进` 一条，共 6 条双向。
- **验证**：`--selftest` 43 条全过；真实树连续两轮增量游标记数 567→567→567（稳定不塌缩）；
  `--full --gate` 全量扫 567 文件、候选 8 条、无新增候选 PASS。

### 2.2 handleAdd 未作废在飞详情族（P1 写侧，深审前端确认 4 处）
深审确认这是 b181 起"新增须作废在飞详情"纪律的**类级漏网**：4 个页面的 `handleAdd` 切到
"新增"身份时未作废在飞的详情 GET，旧响应后到会把 A 的数据写回表单并以"修改"标题打开，
保存/执行即改错对象（写侧事故，非显示错位）。与 §1.3 的 user/dict 同为一条链：
- `views/system/menu/index.vue::handleAdd` + `detailGuard.invalidate()`
- `views/monitor/job/index.vue::handleAdd` + `detailGuard.invalidate()`
- `views/system/report/SubReportSection.vue::handleSubAdd` + `subDetailGuard.invalidate()`
- `composables/useCrudTable.ts`（30+ 消费页共用）：`handleUpdate` 的 `updateBusy` 布尔只保证
  "详情单飞"，不处理"详情在途时点新增"。新增 `detailGuard`，`handleAdd` 作废 + `handleUpdate`
  取票并在 `.then` 首行判票；`updateBusy` 保留（仍负责请求去重）。
- **承诺面**：`latestRequest.guard.test.ts::INVALIDATE_SITES` 增三个 view 站点（menu/job/sub），
  守卫从守卫实例集合派生名字而非字面量猜测；useCrudTable 是 `.ts` 组合子（`maskVueScript`
  对无 `<script>` 文件返空），改用 `useCrudTable.test.ts` 的运行时回归用例覆盖。
- **验证**：`latestRequest.guard` 10/10（含 ⑩），**变异实证**——手动摘掉 menu 的 invalidate
  后 ⑩ 精确转红、还原绿；`useCrudTable.test.ts` 86/86（新增用例：详情在途点新增 ⇒ 旧响应
  不写回 + 新一轮详情照常可加载）；两文件合跑 96/96。

### 2.3 recovery_gap.py 读失败 fail-open（P1 门禁）
- **发现**：`dangling_refs` 的 `except OSError: continue` 把读失败折叠成"跳过该文件"⇒ 该文件
  的悬挂引用静默漏报（"读不出来"被当成"没有悬挂"），与 §1.2 两条同族，而 `recover` 是电池里
  真实门禁（`--gate --strict-docs`）。
- **修复**：`reader` 参数化 + `read_failures` 收集器；读失败登记相对路径，调用方在
  `--gate`/`--strict-docs` 下据此 fail-closed（本轮不作数），不再伪装成"扫过且干净"。
- **验证**：selftest 加 4 条双向（正控：可读悬挂照常点名+失败清单空；读失败必登记、不产悬挂
  结论、不连坐其它可读文件），共 34 组 `SYNTH_OK`；全失败 reader 注入实测收集 1 条、
  悬挂 0 条（FAIL_CLOSED_OK）；`--gate --strict-docs` EXIT=0。

## 3 增量验证（只测变化面，全量按十轮节奏不跑）

| 面 | 命令 | 结果 |
|---|---|---|
| 后端 data_rule（写入+求值+集成） | `cargo test --lib data_rule` | 9 passed / 0 failed |
| 后端 lint/格式 | `cargo clippy --lib -- -D warnings` / `cargo fmt --check` | 0 warning / EXIT=0 |
| 前端竞态守卫 | `vitest run latestRequest.guard.test.ts` | 10/10 + 变异实证转红/还原绿 |
| 前端 useCrudTable | `vitest run useCrudTable.test.ts` | 86/86（含新增回归 1 条） |
| 前端类型/lint/格式 | `vue-tsc --noEmit` / `eslint`（改动文件）/ `prettier --check` | EXIT=0 / 0 / All matched |
| 文档门禁 | n_claim / n_ref / md_table / doc_heading / doc_baseline / config_parity | 全 EXIT=0 |
| 租户审计 | `tenant-audit.mjs --full --gate` | PASS，567 文件 / 候选 8 / 无新增候选 |
| 恢复对账 | `recovery_gap.py --gate --strict-docs` | 阻断 0（悬挂 36 已全定性） |
| 门禁自检电池 | `run-gates.py --only synth` | PASS 51 / FAIL 0 / UNRUN 0 |
| 悬挂审计 | `dangling_audit.py --json` | `red=[]` |

## 4 判定不落地的审计发现（逐条取证，写明理由）

- **门禁 `config_structure_audit.py` 的 ASCII `\b`**：`re.findall(r"批[次]?\s*(\d{2,3})\b", top)`
  在"批次184台账"（数字紧贴中文）时 `\b` 不成立会漏采，与 b184 n_ref_check 同族。但真实树
  台账标题全用 `b184`/`quality-batch-184` 形态，`grep 批次[0-9]{2,3}[^0-9 -]` 命中 0；且
  selftest 夹具用"批次七十一"（中文数字）根本不走该正则。属**潜伏面、当前无假绿实例**，
  改动面涉及判据语义，登记候选，本批不落地。
- **`view_reachability_scan.py::sentinel_still_handled`** 用裸子串 `=== 'Layout'` 判哨兵特判，
  注释里出现同样字样会误导。但当前 `permission.ts` 的特判是真实代码（非注释），守卫本轮有效；
  加"剥注释再判"属增强，收益低且要改判据口径，登记候选。
- **前端 `report/index.vue::handlePreview`** 连点两行预览：A 的 `previewReport` 后到会覆盖 B 的
  快照（展示侧，非写侧），且 `previewLoading` 在 A 的 finally 里复位。属 P2 展示问题，且该文件
  当前无 detailGuard，加守卫需新建承诺站点、面较大；登记候选。
- **`config_structure_audit.py` pyyaml 缺失**：本机 `import yaml` 失败 ⇒ YAML 检查退化为 SKIP
  哨兵（显式非静默）。`scripts/requirements.txt` 已声明 `PyYAML>=6.0`，是环境安装缺口非产品
  缺陷，不落地代码改动。
- **后端深审（共享态 fail-open / 出站 metrics / 事务边界 / tenant 谓词 / 错误处理）**：逐面回码
  取证后未发现符合"真实可证伪"标准的新缺陷（详见深审报告），不凑数。

## 5 剩余挂账（承接 b184）

- N-184 候选（n_claim `\b`、main.mjs recordSkip、db_state_audit/doc_heading/view_reachability
  增量轮收益低者）维持候选。
- 全量断面仍属 **b180**：main 1496 PASS / deep 1440 / a11y 710 / backend lib 2352（依十轮节奏
  下个全量轮再跑）；本批增量不动 `current-baselines.json`（承 b181-b184 惯例）。

## 6 终态回填

**三仓提交**（按主题拆分）：
- axum `ed38f45` — `fix(security):` like 数据规则 fail-open 越权（写入拒绝 + 求值跳过 + 单测/集成 + 双语 locales，4 文件）。
- vue `807f27e` — `fix(race):` handleAdd 在飞详情族（menu/job/sub/useCrudTable）+ dict 类型时间线 + 承诺面扩员（8 文件，lint-staged 钩子 eslint/prettier 通过、无 WIP 悬挂）。
- 根仓 `a101a54` — `fix(gates):` db_state/doc_heading/recovery_gap 读失败 fail-closed + tenant 游标塌缩回归 + 三把 selftest 双向 + b185 台账（7 文件）。

提交后复验：三仓 `git status` 干净；悬挂审计 `red=[]`；文档门禁五把 + config_parity 全 EXIT=0。全量断面仍属 b180，按十轮节奏下个全量轮再跑。

**悬挂归档登记**：vue `lint-staged` 钩子在本批 vue 提交时留 WIP `53662cf`（树哈希尺：tree=
`40a6db8` = HEAD `807f27e` 整树、diff 空输出），用 `commit-tree <HEAD tree> -p c2f3bad -p 53662cf`
生成合规包装 `17dccba`、归档 ref 前移并 `--update-baseline` 登记：`archived` 126→127、WIP 入册。
归档包装试错期间产生 3 枚作废包装 `723e115`/`86ce9b5`/`d2dcc24`（三枚 tree 均 = HEAD 整树、diff
空输出、无独有内容），按实登记 dispositions（不执行 `git gc --prune`），随 gc 自然消亡；悬挂终态
`red=[]`（根仓 0 / axum 0 / vue 历史已定性枚 + 本批 4 枚均已定性）。
