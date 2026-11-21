# 质量优化台账 b230（2026-11-21）

## 1 起点与基线

- 起点：根仓 `a525537`（b229 终态）/ stepby-axum `8aced1c` / stepby-vue `a468c3d`，三仓 tracked 干净、gitlink 逐字符一致。
- 悬挂审计起点：根仓与 axum 不可达提交 0，vue 17 枚全部在基线、归档覆盖 154 枚，无新增。
- 本轮性质：**收尾 b229 挂账 + 双路深审新立项 + 每项即时四维度横查**。
- 深审方式：后端数据边界与前端 UX/交互两路并行只读，主审逐条回码复核；另对门禁脚本与 API 契约做定点复扫。
- 与 b228/b229 刻意不重叠：不碰 query end、AI 分页、webhook 导出、409 文案、流程连线表单、迁移方言。

## 2 立项清单与更优方案裁决

- **S1（P1，b217/b229 挂账）**：用户列表把完整手机号写进 `span[data-value]`，绕过 `v-desensitize` 的
  "原文仅存内存"契约；deep-e2e 又依赖该属性，缺陷被测试反向固化。
  - 更优方案：不是"把 e2e 改成读 DOM 断言脱敏结果"（原文仍进 DOM），而是**从拦截的 `/system/user/list`
    API 响应取原文**，DOM 只留掩码，e2e 日志也只打印掩码样例；生产模板用稳定 class 供选择器定位。
- **S2（P2，b229 挂账的 11 处同族）**：`<el-form-item required>` 只画红星，不注册校验、不拦提交。
  b229 只修了零反馈的连线端点，其余 11 处（报表看板 4 / 数据集 3 / 大屏设计器 2 / 流程单据 2）
  仍有"笼统 toast"，用户看不到哪一格错。
  - 更优方案：不是"每处再补一条 toast"，而是统一 `prop` + `:rules` + `validateForm` 的字段级红字/聚焦；
    保留与 rules 同口径的手工兜底，以便表单实例未挂载（组件单测桩）时也不跳过校验。
- **S3（P1，前端深审新增）**：webhook 测试投递、按事件测试发送、渠道连通性测试、SSO 授权确认的
  `:loading` 是渲染反馈，处理器是普通函数 + `.then()` 链；连点会在下一次渲染前各发一次真实出站请求，
  SSO 的第二发还会打在已消费的一次性 challenge 上。
  - 更优方案：不是"按钮加 disabled 样式"，而是**同步早退排在占闸之前**（不可重放的出站事实取拒绝而非排队），
    并把四个入口的形状钉进守卫。
- **S4（P1，后端深审新增）**：`GET /report/dataset/list` 与 `/report/dashboard/list` 的 handler 把
  `(0, 200)` 写死，前端 `pageNum/pageSize/datasetName` 全被吞掉；管理页翻页/搜索失效，设计器
  `fetchAllPages` 每页拿到同一批行，直到 1000 行上限才停。
  - 更优方案：不是"前端 fetchAllPages 自己切片"，也不是"在 repository 里特判 datasetName"，
    而是让 handler 消费 Query DTO、service 用 `page_args` 单一事实源推导 `(offset, limit)`，
    过滤与 `total` 共用同一 select；大屏默认 pageSize 保持 200，兼容旧调用方。

### 存疑挂账（本轮维持不动，附理由）

- **报表设计器缺必填参数不预拦**：回码确认 `save_dashboard` 已在 `validate_chart_refs` 中按 SQL 模板的
  全部占位符拒绝缺参并点名 `chartId`（b224 既有实现），前端属性面板也显示缺参清单；不存在"保存成功但运行必错"。
  再加一层前端预检只是重复提示，不构成缺陷修复。
- **告警条件表达式不参与规则求值**：设计器保存表达式是产品口径（由运行期规则引擎消费），不是本轮可判定的缺陷。
- **D2 DST 歧义时刻 / 配置 clamp / AK 签名不含 query / 登录名 create 与 import 口径 / password 策略**：
  沿用 b228/b229 裁决——无真实触发语料、无符号类型已 fail-closed、协议兼容或产品语义层差异。
- **G6-F4 / 2 处并发写唯一约束兜底 / 租户配置兜底**：沿用 b228 裁决（无语料 / 唯一约束已兜底 / 设计决定且有平台专属拦截）。
- **集成测试 Redis 依赖**：本轮曾新增一条走完整 handler 的集成测试，但当前环境 `127.0.0.1:6379` 不可达、
  Docker daemon 未运行，按"不把跑不了的测试留在树里"撤回；证伪下沉到不依赖 Redis 的 service 单测
  （内存 SQLite 最小表），覆盖同一判据。

## 3 逐项落地与四维度横查

> 每项落地即触发一次四维度横查（同一判据 / 同一入口 / 同一渲染分支 / 共享工具调用方），发现同类一并修复。

### S1 手机号原文落 DOM（P1）

- **落地**：`views/system/user/index.vue` 去掉 `:data-value="scope.row.phonenumber"`，改挂
  `class="desensitized-phone"`；`tests/e2e/deep-e2e.mjs` 的 52.D 改为监听 `/system/user/list` 响应，
  从 `rows[].phonenumber` 取原文，并对 DOM 做 `shown === mask(raw)` 对账；新增 `leakedRawAttrs` 断言，
  e2e 失败信息只含掩码样例。新增 `src/utils/desensitizeDomGuard.test.ts`（5 例，含逐文件刀口活性）。
- **四维度横查**：
  - ① 同一判据（`data-value` 绑定原文）：全仓 `src` 12 处命中——Quill 编辑器 10 处是静态枚举值
    （字号/字体，非敏感原文，不同类）；`msgPref.test.ts` 1 处是测试桩布尔值（不同类）；唯一生产敏感点
    本次已修。e2e 侧旧 `span[data-value]` 取样同步迁走。
  - ② 同一入口：用户列表页与`/system/user/list` 响应两侧同改；用户详情/导出路径不写 DOM 属性，无需改。
  - ③ 同一渲染分支（`v-desensitize` 元素）：生产模板仅此 1 处挂该指令，已修；守卫把"任意脱敏元素带
    data-value"整族钉成 0 处。
  - ④ 共享工具：`desensitize.ts` 未改（"原文仅存内存"契约本来正确），新增一个调用方守卫；既有
    `desensitize.test.ts` 10/10 回归通过。
- **验证**：`vitest run desensitizeDomGuard + desensitize.test.ts` 15/15 PASS；`node --check deep-e2e.mjs` 通过。

### S2 假必填星号同族（P2）

- **落地**：四个视图的 11 个 `required` 全部补 `prop` + `rules` + `:model`，提交改走 `validateForm`；
  新增 `src/utils/fakeRequiredField.guard.test.ts`（4 例，含逐文件刀口活性与 `v-if="cfg.required"` 反例）。
- **更优方案细节**：保留与 rules 同口径的手工兜底（仅作表单实例未挂载时的 fallback，不是第二套判据）；
  每处开锁前 `clearValidate()`，避免上一次错误红字残留。
- **四维度横查**：
  - ① 同一判据（裸 `required` 属性）：全 `src` 13 处扫描——12 处为 b229 已修/本次修复的 `el-form-item`，
    另 1 处 `RightPanel.vue:786` 是 `v-if="activeData.required !== undefined"` 绑定表达式，不是星号开关（不同类）。
  - ② 同一入口：四个视图的新建/编辑提交各自接线；`useCrudTable` 既有表单路径未受影响。
  - ③ 同一渲染分支：`el-form-item required` 全族覆盖，守卫要求全 src 0 处无 prop。
  - ④ 共享工具：`formValidate.ts::validateForm` 未改，新增 4 个调用点；既有
    `formValidate.guard.test.ts` 与 8 个受影响页面测试全绿。
- **验证**：新守卫 4/4；`designerPage` 8/8（含新建大屏确认链）、`viewPage` 11/11、`consent.ticket` 等合计 68/68 PASS。

### S3 出站动作同步在途闸（P1）

- **落地**：`webHook/index.vue::doTest` 与 `handleTestSendByEvent`、`message/channel/index.vue::runTest`、
  `sso/consent.vue::submit` 均在占闸前同步早退；新增 `src/utils/outboundSyncGate.guard.test.ts`
  （3 例：真实树、合成双向、逐文件摘闸活性）。
- **四维度横查**：
  - ① 同一判据（有闸位、有占闸点、但无同步早退）：全前端 `testLoading`/`testSendLoadingId`/`submitting`
    命中逐处判定——`createTable.vue:420`、`system/flow/index.vue:624` 已有 `if (submitting.value) return`
    （正确对照组）；四处已修；其余命中为模板 `:loading` 绑定与测试夹具。
  - ② 同一入口：webhook 两条测试入口、渠道测试、SSO 同意/拒绝共用 `submit`，全部覆盖。
  - ③ 同一渲染分支：所有"按钮 :loading + 处理器 .then 链"的同族入口按上面四处收敛。
  - ④ 共享工具：未改 `busyGateOrder.guard.test.ts`（它管"先 await 后占闸"，本族是"无 await 的 .then 链"，
    两把尺互补，不合并）；新守卫独立覆盖 4 个入口。
- **验证**：新守卫 3/3 PASS；`consent.ticket` 等受影响测试随 S2 一并 68/68 PASS。

### S4 报表列表分页与过滤（P1）

- **落地**：service 新增 `DatasetQueryDto` / `DashboardQueryDto` 作为查询参数单一事实源；handler 改为
  `Query(query)` 并透传；`get_dataset_page` 用 `page_args` 钳制 limit/推导 offset，按名称/编码/状态过滤，
  `total` 与 rows 共用同一 select；`get_dashboard_page` 用 `page_args_capped(..., 200)` 保持旧默认；
  前端 `listDashboard` 开放可选查询参数。
- **更优方案细节**：拒绝"前端 fetchAllPages 自己按 total 切片"——API 语义错误不该由调用方补；
  拒绝"repository 特判空串"——空串归一在 DTO 侧（`.filter(|s| !s.is_empty())`）一次完成。
- **四维度横查**：
  - ① 同一判据（handler 写死 `(0, 200)`）：全后端 handler 与 service 搜索无第二处，已修两处即清零。
  - ② 同一入口：`/report/dataset/list` 与 `/report/dashboard/list` 两入口同改；前端 API 声明同步开放参数；
    e2e 中 6 处带 `datasetName` 的旧请求从本轮起真正生效（此前恒被忽略）。
  - ③ 同一渲染分支：数据集管理页（`useCrudTable` 分页/搜索）与设计器（`fetchAllPages`）两条消费链一并覆盖。
  - ④ 共享工具：`common/page.rs::page_args` / `page_args_capped` 是单一事实源，本轮新增两个调用方；
    b229 的 `no_handrolled_page_offset_anywhere` 形状锁仍覆盖全仓。
- **验证**：新增两条不依赖 Redis 的 service 单测（内存 SQLite 最小表）：分页两页不重复、过滤后 total 收敛、
  默认 pageSize=200 不截断旧调用方、超大页码空集——`cargo test --lib query_dto` 2/2 PASS。

## 4 验证汇总

| 项 | 结果 |
|---|---|
| `cargo test --lib query_dto` | 2/2 PASS（S4 证伪） |
| `vitest run`（3 新守卫 + 脱敏单测 + 8 个受影响页面/工具单测） | 68/68 PASS（新守卫 12/12 含其中） |
| `cargo check --lib` / `cargo clippy --lib -- -D warnings` | 0 error / 0 warning |
| `vue-tsc --noEmit` | 0 错误 |
| eslint / prettier（全部改动文件） | 0 error / 0 warning / 全合规 |
| `cargo fmt -- --check` | 全合规（连带修复 b229 遗留的 4 个文件未格式化处） |
| `eol_discipline.py` / `doc_baseline_check.py` | `eolcheck` PASS / `docnum` PASS |
| 悬挂审计 | 17 枚全在基线（含本轮 2 枚 WIP 归档并登记），归档覆盖 155 枚，无新增 |
| 变化面门禁 | `gatesynth`/`vuetscsynth`/`vuetsc`/`eslint` 4/4 PASS |
| 文档门禁 | `mdtable`/`docnum`/`nclaim`/`heading`/`dupdoc`/`entryglue`/`eolcheck` 12/12 PASS |

本轮按约定只测变化面；全量测试留待第 10 轮会话。后台跑编译/类型检查期间持续以前台任务状态轮询，未使用固定 sleep。

## 5 悬挂提交与落地核查

- 本轮未使用 stash；根仓与 axum 无不可达提交。前端首次提交因 bash 误用 PowerShell here-string 触发
  commitlint 失败，lint-staged 留下两枚 WIP `dbc52ad`（成功提交备份）与 `bf8b313`（失败尝试备份）。
  树哈希尺：`dbc52ad^{tree} = bf8b313^{tree} = 394817d5 = ae285ce^{tree}`，`git diff` 空输出 ⇒
  无独有内容、钩子未改一字；已并入归档包装 `a48d853`（父 `9f90aaf` + 两枚 WIP），逐枚证据写入
  baseline dispositions 后 `--update-baseline` 登记。复跑审计：17 枚全在基线、归档覆盖 155 枚、无新增。
- 落地核查：无占位/TODO/mock/假功能；四项均有可证伪测试与四维度横查记录。
- **连带修复（预先存在）**：`cargo fmt` 顺带修正 b229 遗留的 `common/datetime.rs`、`common/page.rs`、
  `service/sys_config_service.rs`、`service/sys_web_hook_service.rs` 四处格式漂移；TESTING.md 静态守卫清单补齐三把新尺。

## 6 终态回填

- **三仓终态哈希**：stepby-vue `ae285ce` / stepby-axum `85946fe` / 根仓 `e52a1f4`（台账哈希回填为随后的 docs 提交）。
- **提交序列**：前端 `ae285ce`（S1/S2/S3 + 三把守卫 + e2e 改道）→ 后端 `85946fe`（S4 + 两条单测 + fmt）
  → 根仓（本台账 + CHANGELOG + TESTING + dangling baseline + 2 gitlink）。
- **门禁终态**：变化面门禁 4/4 PASS；文档门禁 12/12 PASS；`cargo check`/`clippy`/`vue-tsc`/`eslint`/`fmt`
  全 0 错误 0 警告；目标测试 70/70 PASS（Rust 2/2 + Vitest 68/68）。
- **错误与警告**：全部清零；预先存在的 b229 四处 Rust 格式漂移与本台账可能触发的文档门禁问题均已修复。
- **落地完整性**：S1/S2/S3/S4 四项真实落地，每项含四维度同类横查与可证伪测试；无占位、TODO、mock、假功能。
  存疑挂账 12 项维持不动并附理由（含报表必填参数的后端既有守卫复核结论）。

> 说明：根仓实际提交哈希以 `git rev-parse HEAD` 为准，由随后哈希回填提交写入真值。
