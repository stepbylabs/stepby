# 质量批次 b187 台账（2026-11-17）

轮次：**增量轮**（十轮节奏：b180 全量后 b181–b187 增量，本轮只测变化面，不跑全量）。

立项：b186 收尾时接 3 路并行只读深审（后端 / 前端 / 门禁 e2e），每条发现**回代码取证并实测复现**——
举证失实、口径依赖属设计取舍、面大收益低的一律不落地并写明理由（§3）。每项真实修复含级联影响点
一并处理，禁止占位/TODO/mock。

## 0 取证方法

三路 agent 各出 4–6 条线索，全部回源码逐条核验：`retention cleanup`、`data_rule` 绑定、role 页两函数、
runner 分桶、main.mjs recordSkip、cfgstruct/dialect/sensitive 采集面、n_claim `\b`。确认 6 条真实缺陷
落地（§2），2 条登记候选（§3）。agent 给的是线索不是结论，未回码验证的一律不采信。

## 1 落地项（每项含级联影响点）

### 2.1【P1·后端】保留期清理把失败洗成成功（fail-open，补跑/metric 成死代码）
- **发现**：`scheduler/mod.rs::cleanup_expired_logs_inner` 五类子清理（oper_log/logininfor/
  frontend_error/audit_change/msg_send）的 `Err` 臂全部只 `tracing::error!`，函数末尾无条件
  `Ok(...)`。外层据此恒走 `Ok` 分支 ⇒ 恒写成功标记 + `record_job_execution(...,"success")`，
  其"失败不写标记⇒下次补跑"与 `...,"failed"` 两处**全是死代码**。DB 故障时过期日志无限堆积
  而 `/metrics` 全程绿灯。
- **修复**：新增纯函数 `retention_outcome(&[String])`，内层各 Err 臂 push 失败标签（各表仍独立清理
  不中断），末尾经 `retention_outcome` 折叠；有失败 ⇒ Err（外层自然不写标记 + metric failed + 补跑）。
- **证伪单测**：`retention_outcome_folds_failures_and_never_washes_them_ok`（空⇒Ok / 1 类⇒Err 点名 /
  5 类全列 + 声明补跑）+ 形状锁 `cleanup_inner_every_err_arm_records_failure_and_folds_outcome`
  （5 处 push + outcome 调用 + 外层 failed 分支，改回恒 Ok 必红）。
- **验证**：`cargo test --lib scheduler::tests::retention` 3/3 + 形状锁 1/1；clippy -D warnings / fmt 0。

### 2.2【P1·前端】角色管理两枚弹窗详情取数竞态（写侧事故）
- **发现**：`views/system/role/index.vue` 的 `handleUpdate`(L652) 与 `handleDataScope`(L832) 都在
  `await Promise.all([getRole, ...])` 之后才 `open=true`，取数期间遮罩未起、表格行仍可点；且两弹窗
  **共用同一个 `form`**。连点两行（或在两弹窗间切换）时先发的响应后到 ⇒ `form.roleId` 连同
  A 的菜单/部门勾选写进表单，保存按 `form.roleId` 全量覆盖 ⇒ 把 A 的授权写到 B 角色（越权/漏权）。
  现有 `latestRequest.guard.test.ts` 规则 D 是白名单制，role 只登记 `handleFieldPerm`，这两处手写
  取数零覆盖。
- **修复**：新增与 `fieldPermGuard` 独立的 `detailGuard`（两弹窗互斥、共用 form ⇒ 共用一枚）；
  handleUpdate/handleDataScope 换身份 `invalidate()` + 取票 + 数据/开框/勾选落地处判票；
  handleAdd 也 `invalidate()`（作废在飞详情，防止以"新增"空白身份被旧响应写回）。
- **级联**：守卫承诺面 `WIRED_TARGETS` 的 role 条目扩为 `handleFieldPerm/handleUpdate/handleDataScope`，
  `INVALIDATE_SITES` 补 role::handleAdd（承诺面函数 28→30）。
- **验证**：latestRequest.guard 10/10（承诺面 30 函数/18 文件）+ latestRequest/relogin 合跑 22/22。

### 2.3【P1·门禁 e2e】runner SKIP 工具自曝分桶漏判（harness 崩溃洗成业务 SKIP）
- **发现**：`tests/e2e/e2e/run/runner.mjs` 的 `TOOL_BROKEN_RE` 穷举六前缀，而 deep-e2e.mjs 里真实
  catch 理由 `测试自身异常，本轮无法判定`（L10904/L11036）与 `验证异常（跳过）`（L5397）都不在表内
  ⇒ 计入 businessSkip 被棘轮基线吸收，harness 永久坏掉仍全绿。
- **修复**：抽导出纯函数 `isToolBrokenSkip(reason)`，按共同语义判 `自身异常|验证异常|evaluate 失败|
  工具异常|harness`；业务性"无法判定"（无数据/headless 剪贴板受限/未触发）不含这些词，不误报。
- **级联**：`skip-ratchet-selftest.mjs` 新增 11 条双向分类用例（6 真 / 5 业务不误报）。
- **验证**：selftest SYNTH_OK（6+9+3+11）；runner node --check EXIT=0。

### 2.4【P1·门禁 e2e】recordSkip 第四参字面 true 伪造"兜底 API=200"
- **发现**：`main.mjs` 三处 recordSkip（L30357/L30510/L30307）在无任何兜底 API 的分支传 `apiOk=true`
  ⇒ 明细打印"兜底 API=200 ✓"，把一次从未发出的请求写成通过证据（SKIP 冒充 PASS）。`assertscan`
  的 `record(?:Soft)?` 正则打不中 `recordSkip`，判据位又在第四参（非第三参），双重隐身。
- **修复**：三处改传 `null`（"无 API"，与 b110 明示口径一致）；assertscan 新增 `_skip_fake_200`
  检测第四参字面 true，新 kind `skip-fake-200` 纳入 --strict；SYNTH 补 5 条（1 真 / 4 对照）。
- **验证**：assertscan --selftest SYNTH_OK（含 skip-fake-200 1 处）；--strict --baseline 0 处 +0。

### 2.5【中·门禁】config_structure_audit / dialect_audit / sensitive_route_audit 采集面无下限
- **发现**：三把脚本 `--root` 指错或目录/过滤被改坏使采集面塌成 0 时，findings/gaps 为空 ⇒ 报告
  "全部自洽/全部合规"并 EXIT=0——"没扫到"被读成"没有缺陷"。b186 只堵了 PyYAML 缺位，未堵面塌 0。
- **修复**：main 生产路径加采集面下限：`config_structure` walk 文件 ≥1000（实测 3524）、`dialect`
  .rs targets ≥200（实测 656）、`sensitive_route` .route ≥150（实测 392），低于下限 EXIT=2（UNRUN）；
  selftest 路径在闸前先行返回，不受影响。
- **验证**：三把 --selftest OK；cfgstruct --gate（带 PyYAML 解释器）/ dialect --gate / sensitive 真实树
  全 PASS（下限未误触发）。

## 3 判定不落地的发现（逐条取证，写明理由）

- **data_rule 绑定写侧无租户校验 + 平台视角不过滤**（后端，P1 线索）：`set_role_bindings` 不校验
  role_ids 归属，读侧 `ctx.tenant_id=0` 不过滤规则租户，理论上租户可把规则绑到平台角色影响平台
  非超管视图。但此路径牵涉"平台代管视角该不该看租户规则"的产品口径，与 b185 N-186-A（数据集试跑
  跨租户）同族——需单独立项评审 capability / tenant_scope 收口，不在本增量轮强改。**登记候选 N-187-A**。
- **n_claim_check `\b` 中文漏采**（门禁，潜伏面）：`\bN-(\d)\b` 的 ASCII 词边界对 "N-9未开工" 这类
  汉字紧邻写法漏采，与 b184 在 n_ref_check 修的是同一 bug。但当前台账全用空格/ASCII 标点包裹 N-x，
  **无假绿实例**；按 b185 对同类潜伏面的处置登记候选，非本轮强改。**登记候选 N-187-B**。

## 4 增量验证（只测变化面，全量按十轮节奏不跑）

| 面 | 命令 | 结果 |
|---|---|---|
| 保留期清理折叠 | `cargo test --lib scheduler::tests::retention` + 形状锁 | 3/3 + 1/1 |
| 后端 lint/格式 | `cargo clippy --lib -- -D warnings` / `cargo fmt --check` | 0 / 0 |
| 角色页竞态守卫 | `vitest latestRequest.guard + latestRequest + request.relogin` | 22/22（承诺面 30 函数） |
| 前端静态 | vue-tsc / eslint / prettier | 全 0 |
| runner 分桶 | `skip-ratchet-selftest.mjs` + node --check | SYNTH_OK / 0 |
| assertscan | `--selftest` + `--strict --baseline` | SYNTH_OK / 0 处 +0 |
| 三把采集面门禁 | 各 `--selftest` + 真实树 `--gate` | 全 OK / 全 PASS |
| 门禁自检电池 | `run-gates.py --only synth` | PASS 51 / FAIL 0 / UNRUN 0 |
| 悬挂审计 | `dangling_audit.py --json` | red=[] |

起点全量基线（本轮未重跑）：前端 vitest 281 文件、后端 lib 2364 passed。全量断面按十轮节奏
仍属 b180，下个全量轮再跑。

## 5 剩余挂账

- N-187-A（data_rule 平台代管口径）、N-187-B（n_claim `\b` 潜伏面）登记候选，需单独立项。
- N-186-A（数据集试跑租户谓词）承 b186 候选。
- 全量断面仍属 b180；本增量轮不动 `current-baselines.json`。

## 6 终态回填

**提交**：与 b186 合并收尾——axum `d4d6278` / vue `d14f88c` / 根仓 `9bd3100`。三仓干净；
vue lint-staged 钩子备份 `039da4b` 树哈希尺 = HEAD 整树（diff 空），归档包装 `e698672`
并入 `refs/archive/lint-staged-backups`，悬挂终态 `red=[]`（vue archived 127→128）。
全量断面仍属 b180，本增量轮未跑。
