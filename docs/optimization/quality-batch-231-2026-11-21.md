# 质量优化台账 b231（2026-11-21）

## 1 起点与基线

- 起点：根仓 `9408e16`（b230 终态）/ stepby-axum `85946fe` / stepby-vue `ae285ce`，三仓 tracked 除 axum 一处中断残留外干净。
- 中断残留：axum `src/handler/report_dataset_handler.rs` 有一处未提交的新增静态守卫 `list_paging_guard`，
  复验发现它 `cargo test --lib` 假红（自匹配自身注释）⇒ 本轮先修好再纳入。
- 悬挂审计起点：根仓与 axum 不可达提交 0；vue 19 枚全部为 11-08～11-20 的历史 lint-staged WIP/index 备份
  （工作日志逐批审计归档、树哈希尺空 diff 或对应已落地批次），无 b230 之后新增，维持不动。
- 本轮性质：**收尾中断残留 + 四路深审新立项 + 每项即时四维度横查**。
- 深审方式：后端可靠性 / 前端 UX / API 契约 / 门禁基础设施四路并行只读；主审逐条回码复核，
  深审夸大或未证实的项不立项（例：前端深审称"12 页提交闸缺陷"，守卫实测只有 2 页，按实测办）。
- 与 b217–b230 刻意不重叠：不碰水印/脱敏 DOM/i18n 冻结/字段长度/查询 end/AI 分页/导出钳制/
  status 折叠/SCIM externalId/409 文案本身（本轮修的是 409 回落键的错误，属新缺陷）。

## 2 立项清单与更优方案裁决

- **G0（P1，中断残留收尾）**：`list_paging_guard` 的形状匹配不区分代码与注释，自身注释里的
  `_page( 0 ,` 样例被当成真调用，命中自身第 275 行 ⇒ `cargo test --lib` 当前红。
  - 更优方案：不是删守卫（它锁的是 b230 S4"列表 handler 不得写死分页起点"的真回归），而是加
    **字符级词法屏蔽 `mask_lex`**（注释/字符串/字符字面量/原始串内容替换为等长空格，保留 `\n`），
    只对真实代码做形状匹配；夹具继续走纯形状匹配以保持证伪能力，并补一条词法屏蔽证伪用例。
- **F1（P1，API 契约深审）**：`request.ts` 的 409 分支回落写成 `t('error.409')`，但 i18n 里 409
  只登记在 `errorCode.409` 命名空间 ⇒ 缺后端 msg 时 vue-i18n 渲染裸键 `error.409`（i18n-keys 守卫实测红，
  而测试里同样用错键自证假绿）。
  - 更优方案：不是"把键名改成 errorCode.409 了事"（继续手写键、随部署档位漂移），而是改用项目
    已有的**单一解析出口 `resolveApiErrorMessage(409, backendMsg)`**——后端 msg 优先、映射码兜底，
    与成功拦截器同源；测试改断言真实文案并加"不得为裸键"守卫，杜绝自证同缺陷。
- **F2（P1，API 契约深审，F1 同类）**：error 拦截器的 HTTP 状态码分支有 400/403/409/404/429/503，
  缺 **422**（restful 档 extractor 反序列化失败）与 **500**（边界层 AppError）；且末位 statusText 兜底
  无条件用通用文案，把 405/408/413/415/502/504 的后端 msg 吞掉。
  - 更优方案：补 422/500 分支走 `resolveApiErrorMessage`（与 F1 同一出口）；statusText 兜底改成
    后端 msg 优先、通用文案兜底，与所有专门分支同口径。
- **G1（P1，门禁深审）**：`run-gates.py::_covers` 用 `rel.endswith("/" + p)` 后缀近似判"脚本已登记"，
  跨仓同名相对路径会假覆盖（新增 `stepby-vue/scripts/run-gates.py` 被根仓 `scripts/run-gates.py` 覆盖），
  规则 ④-A/④-B 假绿。
  - 更优方案：登记路径连同各自 cwd 用 `os.path.join + relpath(REPO)` 归一为仓根相对 posix 路径后
    **精确相等**（`derived_face_dirs` 已有同一归一口径，复用）；EXTERNAL/SELFTEST_ONLY 键同步改为仓根口径。
    连带修一处被后缀近似掩盖的既有 3 元组解包 bug（缺口非空时门禁会自己崩）。
- **G2（P2，门禁深审）**：`doc_heading_guard.py::FENCE_RE` 只认 ``` 代码围栏，CommonMark 合法的 `~~~`
  围栏里的伪标题/伪 § 引用被当成真的 ⇒ `find_duplicates`/`broken_refs` 假红（探针实证）。
  - 更优方案：抽 `fenced_lines()` 共享生成器，认两种围栏并按**围栏字符配对**（~~~ 不能被 ``` 闭合），
    三处调用点统一委托；`md_table_guard.fenced()` 已认两种，作为正确范式对照。
    横向检索发现 `doc_entry_glue_scan.py` 同型（只认 ``` + 裸布尔切换），一并修。
- **G3（P2，门禁深审）**：`md_table_guard.py` 采集门 `startswith("|")` 把合法的无前导竖线 GFM 表格
  （`A | B` / `--- | ---`）整段跳过 ⇒ 单元格内字面竖线撑破列却不报（假绿）。
  - 更优方案：采集放宽为"含未转义竖线"，再由"下一行是分隔行 或 两行都以 | 开头"确认表格块——
    后者保留"缺分隔行/坏分隔行"检测（强制要求 SEP_RE 会让该分支永远走不到，判据自相矛盾），
    前者覆盖无前导竖线表格；普通 prose 两行含 | 但都不以 | 开头且非分隔行则不误报。
- **F3（P1，前端深审 + 守卫实测）**：`busyGateOrder` 守卫实测红——`flow/designer/index.vue` 与
  `report/dataset/index.vue` 的提交处理器在 `await validateForm` **之后**才置占闸标志 ⇒
  两次点击都停在 await 上、都还没占闸，同一份数据提交两次。
  - 更优方案：不是"按钮加 disabled 样式"，而是把**同步占闸移到函数体第一件事**，校验/解析失败在
    `finally` 释放；守卫的 ④ 活性探针（81 页逐页插入 await 必须转红）保证不是虚锁。

### 存疑挂账（本轮维持不动，附理由）

- **前端深审称"12 页提交闸缺陷"**：守卫实测只有 2 页（flow/designer、report/dataset），已全修；
  Explore 报的 12 页未经回码证实，以守卫事实为准，不为凑数改其余页面。
- **后端深审"报表订阅单条认领"**：本轮未取得深审 agent 完整报告文本，无可执行触发路径取证，
  不基于推断立项；下轮拿到实证再评。
- **EditableCell 焦点归还 / Pagination pageSize 双请求**：同上，无本轮回码实证，挂账。
- **password 策略 / DST 歧义 / AK 签名不含 query / 配置 clamp / 租户配置兜底 / 2 处并发写唯一约束兜底**：
  沿用 b217–b230 裁决（产品语义层差异 / 无触发语料 / 协议兼容 / fail-closed / 设计决定 / 唯一约束已兜底）。

## 3 逐项落地与四维度横查

> 每项落地即触发一次四维度横查（同一判据 / 同一入口 / 同一渲染分支 / 共享工具调用方），发现同类一并修复。

### G0 list_paging_guard 自匹配假红（P1）

- **落地**：`report_dataset_handler.rs::list_paging_guard` 新增 `mask_lex`（字符级状态机：行注释、
  嵌套块注释、`r#"... "#` 原始串、普通字符串含 `\"` 转义、字符字面量 `'x'`/`'\n'`，全部替换为等长空格，
  保留 `\n`）；`real_tree_never_hardcodes_a_page_start` 扫描前先过 `mask_lex`；
  新增 `mask_lex_blinds_comments_and_literals_but_keeps_real_calls` 证伪夹具（4 类假形态被屏蔽、
  1 条真调用在第 6 行被抓、行号不漂移）。`cargo test --lib list_paging_guard` 3/3 绿。
- **四维度横查**：
  - ① 同一判据（形状匹配不区分代码/注释/字符串）：全 `stepby-axum/src` 的静态守卫检索——
    `integration_tests/ddl_dialect_discipline.rs::code_of` 只剥 `//` 不剥块注释/字符串，但其判据
    （索引 DDL 字面量、错误文案容错）不含会被字符串伪装的调用形态，且已有 `is_self_lock` 排除自身，
    判定**同类但不同触发**（本守卫判的是 `_page( 0 ,` 调用，恰好会被自身注释样例命中）——不改，理由留痕。
  - ② 同一入口（handler 分页起点）：全 `src/handler` 配对 `_page(` 调用点，业务代码全部透传 `query`
    （`get_dataset_page(query, …)`/`get_dashboard_page(query, …)`），无写死残留；`grep` 唯一命中是守卫注释。
  - ③ 同一渲染分支：后端无 UI 分支，不适用。
  - ④ 共享工具调用方：`page_call_sites` 的两个调用方（真树扫描 + 合成夹具）分别走屏蔽/不屏蔽两条路径，
    已在夹具中双向钉死；全量 `cargo test --lib` 编译通过（2434 filtered 说明采集面未塌）。

### F1 error.409 错键（P1）

- **落地**：`request.ts` 409 分支改用 `resolveApiErrorMessage(409, backendMsg)`；
  `request.retry.test.ts` 的 ⑨ 用例断言改为 `resolveApiErrorMessage(409)` 并加两条"不得为裸键 error.409"
  守卫。`i18n-keys` 守卫（改前实测红：`error.409 <- utils/request.ts`）转绿。
- **四维度横查**：
  - ① 同一判据（手写 `t('error.NNN')` 不存在的键）：全仓生产码 `grep t('error.数字')` 唯一命中即本处，
    已修；`errorCode.ts` 的 9 个数字键映射表是唯一事实源，无第二副本。
  - ② 同一入口（409 错误文案）：success 分支走 `resolveApiErrorMessage(code, data.msg)`（正确），
    error 分支原本手写错键——本轮统一到同一出口，两档口径收敛。
  - ③ 同一渲染分支（错误 toast）：`errorHub.report`/聚合弹窗是所有错误分支唯一出口，本处未新增分支。
  - ④ 共享工具调用方：`resolveApiErrorMessage` 的调用方（success 拦截器、`plugins/download`、
    本轮 error 分支 409/422/500）全部保留"后端 msg 优先"语义，未破坏 b125 单一出口契约。

### F2 HTTP 422/500 缺失 + statusText 吞 msg（P1）

- **落地**：`request.ts` error 拦截器补 `httpStatus === 422`（warning，映射码 422）、
  `=== 500`（error，映射码 500）分支；statusText 兜底改为 `backendMsg || t('common.requestError', {code})`。
  `request.retry.test.ts` 的 stubAdapter 增 `unprocessable`/`serverError`/`gatewayMsg` 三场景，
  新增 ⑨c/⑨d/⑨e 三条测试（422 回落映射码、500 回落映射码、502 带后端 msg 原样透出）。
- **四维度横查**：
  - ① 同一判据（HTTP 状态码分支覆盖集合）：后端 `http_status.rs` 已知码集合
    `400/401/403/404/409/422/429/500/503` 与前端 error 分支逐一对账——补 422/500 后**全部覆盖**；
    401 有登录/锁屏/重登子分支，其余各有专门分支，无遗漏。
  - ② 同一入口（后端 msg 的展示优先级）：success 分支、error 专门分支、statusText 兜底三处统一为
    "后端 msg 优先、映射码/通用文案兜底"，与 `apiError.ts` 的设计说明一致。
  - ③ 同一渲染分支（聚合弹窗）：三条新测试经 `captureAggregateToasts()` 断言走真实 UI 出口。
  - ④ 共享工具调用方：`resolveApiErrorMessage` 新增 3 个调用点，双语言 422/500 键均已登记
    （zh-CN/en-US `error.ts`），i18n-keys 守卫覆盖之。

### G1 _covers 后缀匹配假绿（P1）

- **落地**：`run-gates.py` 新增 `_norm_repo_path(script, cwd)`；`_registered_paths`/
  `synth_carrier_paths`/EXTERNAL 键检查统一归一为仓根相对 posix 路径，`_covers` 改精确相等；
  EXTERNAL 键 `tests/e2e/collect-warnings.mjs` → `stepby-vue/tests/e2e/collect-warnings.mjs`（与派发面同口径）；
  修 `④-B 真树正控` 处既有的 3 元组解包 bug（改为遍历问题字符串）；补合成用例
  "跨仓同名不得假覆盖"。真树 synth 缺口从 1（假绿掩盖的 collect-warnings）归零后自检 87 条全绿。
- **四维度横查**：
  - ① 同一判据（路径后缀近似代替归一）：`config_structure_audit.py:155-157` 有双向 `endswith`
    （首行路径头 vs 实际路径），语境是"文档声明路径与实际路径是否指同一文件"，方向对称、
    不做跨仓登记覆盖判定，判定**同型不同入口**，留痕不改（若后续出现跨仓同名文档再评）。
  - ② 同一入口（脚本登记路径口径）：GATES cwd+script、SELFTEST_ONLY 键、EXTERNAL 键三处统一仓根口径，
    `derived_face_dirs` 早已如此（复用其归一法），无第二口径残留。
  - ③ 同一渲染分支：门禁纯函数无 UI，不适用。
  - ④ 共享工具调用方：`_covers` 的 3 个调用点（④-A、④-B、EXTERNAL 载体检查）全部随精确相等改动，
    `run-gates.py --selftest` 87 条双向覆盖三调用点。

### G2 doc_heading_guard ~~~ 围栏假红（P2）

- **落地**：`doc_heading_guard.py` 的 `FENCE_RE` 扩为 `` (`{3,}|~{3,}) ``，新增 `fenced_lines()`
  按围栏字符配对；`find_duplicates`/`any_headings`/`broken_refs` 三处统一委托。
  `doc_entry_glue_scan.py::scan_text` 同步改为认两种围栏并按字符配对。四腿探针：~~~ 围栏假红消除、
  混合围栏不误闭合、``` 围栏仍工作、真重复仍能抓。
- **四维度横查**：
  - ① 同一判据（代码围栏只认 ```）：`md_table_guard.py::fenced()` 同时认 ```/~~~（正确范式，未改）；
    `doc_entry_glue_scan.py` 同型（已连带修）。全仓再无"只认 ``` 且用于文档/表格扫描"的围栏判据。
  - ② 同一入口（围栏状态切换）：三处 `fence = not fence` 裸布尔切换全部替换为共享 `fenced_lines`/配对逻辑，
    无残留的裸切换点。
  - ③ 同一渲染分支：文档门禁无 UI，不适用。
  - ④ 共享工具调用方：`FENCE_RE` 三个调用方全改为委托共享函数；`py_compile` 三脚本通过。

### G3 md_table_guard 无前导竖线假绿（P2）

- **落地**：`md_table_guard.py` 新增 `_has_unescaped_pipe()`；采集门从 `startswith("|")` 放宽为含未转义竖线，
  表格块确认取"下一行是分隔行 或 两行都以 | 开头"；selftest 加 ⑨b/⑨c 两腿（无前导竖线坏表必抓、
  好表不误报），六腿 SYNTH_OK；真树 238 个 md 全量扫描 0 违规。
- **四维度横查**：
  - ① 同一判据（表格行必须以 | 开头）：`split_row` 本就支持无前导竖线（能去掉首尾空单元），
    只有采集门卡住——本轮修采集门即恢复其设计能力，无第二处同判据副本。
  - ② 同一入口（表格采集）：check_file 单一采集循环，无其它入口。
  - ③ 同一渲染分支：文档门禁无 UI，不适用。
  - ④ 共享工具调用方：`SEP_RE`/`split_row`/`fenced` 三个共享件未改语义，selftest 六腿覆盖全部调用路径。

### F3 提交占闸晚于 await（P1）

- **落地**：`flow/designer/index.vue::confirmGraphSubmit` 与 `report/dataset/index.vue::handleSave`
  把同步占闸移到函数体第一件事，校验/JSON 解析包进 `try`，`finally` 释放。
  `busyGateOrder.guard.test.ts` 从实测红（2 页违规）转绿（违规 0，活性探针 81 页全可抓）。
- **四维度横查**：
  - ① 同一判据（占闸点在 await 之后）：守卫实测全 `src` 204 个 .vue / 81 个有函数内占闸点，
    违规从 2 归零；其余 79 页本就合规，无同类残留。
  - ② 同一入口（提交处理器的同步占闸）：与 b230 S3 的同步早退闸同族——那四处（webhook 测试投递等）
    已由 `outboundSyncGate.guard.test.ts` 持有，本轮两页由 `busyGateOrder` 持有，无遗漏。
  - ③ 同一渲染分支（按钮 :loading）：两页的占闸标志与模板 `:loading` 绑定一致，守卫的闸位来自模板派生，
    改后仍进面。
  - ④ 共享工具调用方：`validateForm` 的调用方很多，但本缺陷不在 `validateForm` 本身而在调用它的
    处理器占闸顺序；未改共享工具，无级联。

## 4 验证（本轮只测变化面，全量留第 10 轮）

> 上一全量在 b226（2026-11-20 全量 EXIT=0：302 文件 / 2894 测试）；b231 为变化面轮。

| 项 | 命令 | 结果 |
| --- | --- | --- |
| axum 守卫 | `cargo test --lib list_paging_guard` | 3/3 PASS（含词法屏蔽证伪腿） |
| axum 编译 | `cargo check --lib` / `cargo clippy --lib` | 0 error / 0 warning |
| run-gates 自检 | `python scripts/run-gates.py --selftest` | SYNTH_OK 87 条，真树 synth 缺口 0 |
| 围栏守卫 | `_b231_probe_fence.py` 四腿 + `py_compile` | 假红消除/真重复仍抓，语法 OK |
| 表格守卫 | `md_table_guard.py --selftest` + 真树扫描 | SYNTH_OK 六腿，238 md 0 违规 |
| i18n 键守卫 | `vitest run src/i18n/i18n-keys.test.ts` | 2/2 PASS（改前 1 FAIL，error.409） |
| request 分支 | `vitest run src/utils/request.retry.test.ts request.test.ts` | 全 PASS（含新增 422/500/502 三腿） |
| 提交闸守卫 | `vitest run src/utils/busyGateOrder.guard.test.ts` | 5/5 PASS（改前真实 2 违规） |
| 前端类型 | `npx vue-tsc --noEmit` | EXIT=0 |
| 前端 lint | `npx eslint` 变化 4 文件 | EXIT=0 |
| 前端格式 | `npx prettier --check` 变化 4 文件 | 全合规（retry.test 先 --write） |

## 5 悬挂、提交与落地核查

- 悬挂：lint-staged 在本轮 vue 提交时产生 2 枚 WIP/index 备份（`f4a7268`/`a6e9aab`，树哈希均 = HEAD
  `9f2efe8` 整树、diff 空输出），已并入 `refs/archive/lint-staged-backups` 归档链（新归档 `c52c306`），
  两枚均已可达；其余 32 枚为 11-08～11-20 历史备份（起点已存在，非本轮新增），维持既有归档覆盖。
- 提交链：vue `3a10710` → axum `297eb9b` → 根仓 `b1013a2`（脚本 + 台账 + CHANGELOG + 2 gitlink）→ 哈希回填 `1c5f3b5`。
- 落地核查：每项均有"改前实测证据 → 更优方案 → 落地 → 四维度横查 → 改后验证"闭环，无占位/TODO/mock。
- 终态：三仓 tracked 干净、gitlink 逐字符一致；变化面全绿（§4），全量轮按十轮节奏留待后续。
