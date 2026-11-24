# 质量优化台账 b294（2026-11-24，第65轮变化面轮）

## 1 起点与基线

- 起点：根仓 `ed33ac4` / stepby-axum `a99b05c` / stepby-vue `d8be667`（b293 终态），三仓 tracked 干净、gitlink 一致、悬挂 22 枚无新增、无残留进程。
- 本轮性质：三路限时深审（15 tool turns）+ 主审逐条回码坐实 + **5 项落地**（2 前端 P1/P3 + 2 后端 P1 + 1 部署 P2，其中 B2 为预先存在问题）。
- 全量断面 b286（第 59 轮），本轮第 65 个质量轮、变化面轮，只测变化面。
- 起点关键门禁 24/24 全绿（gatesynth/docnum/dialect/hyg/rusthyg/iflet/pgscan/cfgstruct/cfgparity/nclaim/eol/pcdisc/dangaudit/cicheckout 等）。

## 2 深审裁决（候选逐条回码）

| 候选 | 裁定 | 理由 |
| --- | --- | --- |
| 前端 跨标签页同步/登出敏感数据 | 证伪 | crossTab 三类广播严格解析、来源区隔离、clearLocalSession 统一清理，防御完整 |
| 前端 表格列配置版本漂移 | 证伪 | resolveTableColumns 按「存档∩现有列」过滤，新增列隐藏是尊重偏好的既定设计 |
| 前端 Ellipsis/ResizeObserver 泄漏 | 证伪 | 命中均为图表，无 tooltip 显隐泄漏形态 |
| **前端 lock.vue IME 选字回车误解锁** | **成立（F1）** | 见 §3 |
| **前端 暗色模式错误表表头撞色** | **成立（F2）** | 见 §3 |
| **后端 flow_graph f64 精度致审批错路由** | **成立（B1）** | 见 §3 |
| **部署 外部 Secret 轮转不滚动 Pod** | **成立（D1）** | 见 §3 |
| 门禁 --log 并发截断 / deploy 相对路径 / baseline 刷新洗白 | 证伪 | CI 不并行跑主体；deploy 脚本按自身位置回溯绝对路径；baseline 只记 count、死链独立判红 |

## 3 坐实修复与四维度横查

### F1（P1）锁屏密码框 keydown.enter 把输入法选字回车当解锁提交

- **事实**：`lock.vue:51` 用 `@keydown.enter="handleUnlock"`，是全仓**唯一**的文本输入控件（`<input>`）用 keydown 提交站点（脚本扫描 `<input|textarea>` 全仓确认）。全局 `installImeKeyGuard` 刻意不吞 keydown 的 Enter（要留给输入法选字），只在 keyup 捕获阶段吞组合态；`keyboard.guard.test.ts` 又只扫 `addEventListener('keydown')`、模板 `@keydown` 明确"不进面"——两侧都不管。中文用户拼音未上屏时按回车选候选词，直接把拼音串当密码提交，失败后 `password.value=''` 清空输入，反复输入反复被清。对照 `login.vue` 三处均 `@keyup.enter`（落全局守卫保护）。
- **方案对比**：① 处理器入口引 `isImeComposing(e)` 早退——可行但要给 handleUnlock 加事件参数、且是单点补丁；② **改 `@keyup.enter`（全站一致写法，落全局守卫）**——零新代码、语义与登录框一致。选②。
- **四维度横查**：① 同一判据：脚本扫描全仓 `<input|textarea @keydown.enter`，仅 lock.vue 一处；其余 30 处 keydown.enter 全在 role=button/菜单项/图标等非文本控件（无组合态）；② 同一入口：handleUnlock 同时挂 click 与 enter，改 keyup 只影响键盘路径、click 不变；③ 同一渲染分支：登录/注册/验证码输入框均 keyup，统一；④ 共享工具：keyboard 守卫未改，仅补一条模板采集规则。
- **结构锁**：在 `keyboard.guard.test.ts` 新增 `collectImeSensitiveKeydownSites`，扫原始模板文本输入控件上的 keydown.enter，真树 0 违规 + 4 组合成正控（input/textarea 命中、keyup/role=button 不命中）。
- **变异实证**：把 lock.vue 改回 keydown → 守卫精确点名 `views/lock.vue:44`，EXIT=1；还原绿。

### B1（P1）流程条件数值比较 as_f64 精度丢失致审批错路由

- **事实**：`flow_graph.rs:94-107` 数值条件把 want/got 都 `as_f64()` 再比较。serde_json 对 i64/u64 字面量精确存储，但 |v|>2^53 时相邻整数折叠成同一 f64。雪花 ID / 外部订单 ID 常在此量级：`want=9007199254740993`、`got=9007199254740992` 本应不等/大于，旧实现判等 ⇒ 条件边误选、审批错路由；单据字段快照提交时冻结，重放同路径，用户无法自修。
- **方案对比**：① 保留 f64 口径、validate 阶段拒绝 >2^53 整数——breaking（存量流程图配的大整数条件被拒）；② **整数走 i128 精确路径（u64 无损转 i128），任一侧为非整数 f64 才回退 f64**——语义兼容、覆盖 6 比较符、零 breaking。选②。f64 回退另加 finite 校验，NaN/Inf fail-closed。
- **四维度横查**：① 同一判据：全仓 `as_f64()` 生产站点中，flow_graph 是唯一"两侧数值互比决定路由"处；report_dataset_service 先 as_i64 再 as_f64 送 SQL（已类型化、不同族）；integration_tests 里均为断言；② 同一入口：EdgeCondition::evaluate 只由 route_graph 调用（图驱动审批唯一入口）；③ 同族比较符白名单：custom_scope 用 `Op` 枚举 + 列类型校验（b254 覆盖），非 f64 折叠；④ 共享工具：无。
- **TDD + 变异**：先加 `test_evaluate_condition_large_integer_exact`（want=2^53+1、got=2^53），旧实现 EXIT=101 报"相邻整数不得判等"；i128 修复后 EXIT=0；还原旧比较即红。

### D1（P2）外部 Secret 轮转 Helm upgrade 不滚动 Pod（部署假绿）

- **事实**：`deployment.yaml:27` 的 `checksum/secret` 只覆盖 chart 自建 `secret.yaml`；用 `database.existingSecret` / `mail.existingSecret` / `credentialsExistingSecret` / `extraEnvFromSecretKeys` 注入凭据时，`hasChartSecret` 为假、`secret.yaml` 整段不渲染，外部 Secret 内容既不进注解也不在 chart 产物里。外部口令轮换后 helm upgrade 成功但 Pod 不滚动、容器继续用旧 env，旧凭据吊销即全线连库失败。
- **方案对比**：agent 建议"出现 existingSecret 就必须提供指纹否则渲染 fail"——**breaking**（存量部署全部渲染失败，违反"默认值=现状/关闭态即安全态"）。**选更好的方案**：新增可选 `externalSecretsChecksum`（默认空 = 零行为变化）作为集成点，值变即经 `checksum/external-secret` 注解触发滚动；README 写明轮转命令。符合项目定位"原判不进本仓的项改为提供集成点/开关"。
- **四维度横查**：① 同一判据：全仓 `checksum/*` 注解仅 secret/nginx-config 两处，外部 Secret 源是新增第三支；② 同一入口：四个 existingSecret 来源（database/mail/s3/extraEnvFrom）统一由一个可选指纹覆盖，不逐个配；③ 不适用；④ 共享工具：values-audit 的 consumed() 祖先前缀匹配把新值认作已消费，渲染矩阵 10 形态不回归。
- **活性锁**：`helm_render_matrix.py` 新增一条——同 values 只改 externalSecretsChecksum 两次，注解必须不同；留空必须无注解。Docker helm 实渲染证明 v1/v2 注解不同、空值无注解；摘掉模板接线即红。

### B2（P1，预先存在）SCIM 组映射测试冗余 `as i32` 触发 clippy 编译失败

- **事实**：起点变化面门禁子集按惯例不含 clippy（b266 ㉨ 教训是"必含"，本轮基线漏了）；跑全 `-D warnings` 时发现 `sys_scim_group_handler.rs:222`（b288 提交 `6fbf41e` 引入）写 `app.code, expect as i32`——`expect` 由 `app.code: i32` 约束已推断为 i32，cast 是 no-op，clippy `unnecessary_cast` 报 EXIT=101，**任何 `cargo clippy -D warnings` 都编译失败**。属预先存在、非本轮代码引入。
- **方案**：去掉冗余 `as i32`（最小改动，语义不变）。四维度横查：① 同一判据：全仓 `expect as i32` 仅此一处，`as i32` 其余命中均为不同源类型（`usize→i32` 等）的合法窄化；② 同一入口：scim_to_app 映射测试唯一；③ 不适用；④ clippy `--workspace --all-targets` 全仓覆盖，修后零错误即证无同类漏网。
- **落地**：1 行；clippy 复跑 EXIT=0。教训补记 ㉳。

### F2（P3）暗色模式导入错误表表头浅字压浅底不可读

- **事实**：`ExcelImportDialog/index.vue:74` 的 `:header-cell-style="{ background: '#f5f7fa' }"` 内联硬编码浅灰底；暗色主题表头文字色是浅色，浅字压浅底不可读。内联样式优先级高于主题 CSS 变量，主题切换管不到。
- **方案**：改用 CSS 变量 `var(--el-fill-color-light)` + `var(--el-table-header-text-color)`，交给 Element Plus 主题接管。
- **四维度横查**：① 同一判据：全仓 header-cell-style 仅此一处硬编码 hex；② 不适用；③ 同渲染分支：其它表格表头无内联背景；④ 不适用。
- **结构锁**：`importResult.test.ts` 新增源码形状断言（不得含旧 hex、必须含两个 CSS 变量）。

## 4 验证（本轮只测变化面，全量断面 b286）

| 项 | 命令 | 结果 |
| --- | --- | --- |
| 起点关键门禁 | `run-gates.py --only`（24 把） | 24/24 PASS |
| 修复后变化面门禁 | `run-gates.py --only`（27 把） | 27/27 PASS |
| flow_graph 全模块 | `cargo test --lib common::flow_graph::tests` | 27/27 PASS（含新精度例） |
| F1 键盘守卫 | `vitest run keyboard.guard.test.ts` | 6/6 PASS + 变异红点名 |
| F2 导入结果 | `vitest run importResult.test.ts` | 7/7 PASS + 源码形状锁 |
| B1 精度单测 | `cargo test --lib test_evaluate_condition_large_integer_exact` | TDD 红(101)→修复绿(0) |
| D1 Helm 渲染 | `helm_render_matrix.py`（10 形态 + 指纹活性） | 全 PASS |
| D1 values 审计 | `helm_values_audit.py --gate` | PASS |
| 后端编译 | cargo fmt --check / clippy --workspace --all-targets -D warnings | 修前 fmt 1+clippy 101 → 修后 FMT=0 / CLIPPY=0 |
| 前端类型/ESLint | check-vuetsc / eslint（改动面） | 2/2 EXIT=0 |
| 悬挂 | `dangling_audit.py` | 22 枚无新增 |

## 5 终态与经验

- **改动面**：vue `lock.vue` + `keyboard.guard.test.ts` + `ExcelImportDialog/index.vue` + `importResult.test.ts`；axum `flow_graph.rs` + `sys_scim_group_handler.rs`；根仓 `values.yaml` + `deployment.yaml` + `helm_render_matrix.py` + `README.md` + 悬挂基线 JSON + 本台账 + CHANGELOG。
- **悬挂**：vue 提交留 1 枚 lint-staged WIP `ffc41dd`，逐字节回查 4 文件——3 枚与 HEAD 全等、1 枚仅 prettier 引号风格差异（同一断言、语义全等），无独有工作，带 disposition 登记入基线；audit 复验无新增（23 枚）。
- **经验**：
  - ㉰ 全局守卫的"刻意不拦"会留缝：`installImeKeyGuard` 不吞 keydown Enter 是正确设计（要留输入法选字），但模板 `@keydown.enter` 提交就落在"全局不拦 + 静态守卫不扫模板"的缝里。补守卫要按控件类型（文本输入 vs role=button）分面，不能一刀切。
  - ㉱ `as_f64()` 比较是审批/金额路由的隐形精度闸：serde_json 对整数精确，精度损失全是这一句引入的。整数先走 i128、小数才回退 f64，是兼容存量的正解；validate 阶段拒绝大整数是 breaking，不作首选。
  - ㉲ Helm `checksum/secret` 只覆盖 chart 自建 Secret，外部 Secret 轮转是结构性盲区。修法要选"可选指纹集成点（默认空=现状）"而非"强制指纹否则渲染失败"——后者违反"能力全备、默认安全、默认值=现状"，会把顺手升级变成大面积 breaking。
  - ㉳ b266 ㉨ 说"变化面必含 clippy"——本轮起点子集又漏了，全量 clippy 才抓出 b288 遗留的冗余 cast 编译失败。**教训要落到清单而非记忆**：起点门禁子集应固定含 clippy/docgate，不能靠每轮临时想起。
