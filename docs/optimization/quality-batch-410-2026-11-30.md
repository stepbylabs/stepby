# 质量批次 b410（2026-11-30）

> 档位：**全量轮**（b401–b410 第十轮）——全门禁电池 + 真机链路冒烟 + 数据面审计。
> 基线：`stepby-axum d838270` / `stepby-vue`（本轮改动前）/ 根仓 `c897f19`，三仓工作树 clean、悬挂提交审计 0 新增。

## 一、扫描方式与结论

两条腿并行，各自回答不同的问题：

| 腿 | 做法 | 结论 |
|---|---|---|
| ① 静态判据 | 整副门禁电池（`scripts/run-gates.py`，127 把） | 改动前 **PASS 119 / FAIL 0 / UNRUN 8**（1105s）；收尾复跑 **PASS 120 / FAIL 0 / UNRUN 7**（1215s，`docdelta` 由 UNRUN 转 PASS）。UNRUN 全部设计内：`actsynth`/`actgate`/`perfthrottle`/`clickfail` 需浏览器、`backendlog`/`operlog`/`endpcov` 需在线服务 |
| ② 真机链路 | 起真实二进制（SQLite + local 共享态），全端点打一遍 + 业务流程往返 | **134 个 GET 端点 0 个 5xx**；48 条业务断言全绿；唯一发现是**测试造数的清理面**（见 b410-1） |

真机腿的覆盖面：登录 / getInfo / getRouters / 186 条 GET 端点（跳过 69 条需路径参数或会改状态的）/
字典类型+数据 CRUD / 参数配置 CRUD / 岗位 / 部门（含"有子部门拒删父"负路径）/ 角色+菜单授权+分配用户+取消 /
用户新增+编辑+重置密码+删除 / PAT 创建→用 PAT 鉴权→吊销 / 公告新增+标记已读+已读用户+删除 /
Excel 导出（`Form` 提取器 + `application/x-www-form-urlencoded` 契约）/ 流程定义列表。

## 二、b410-1：轮次探针族的清理谓词是**逐表手写**的 ⇒ 每轮都在漏

### 立案（实测，不是推断）

b409 已为"运行时冒烟造数"补过四条探针族清理谓词。本轮做完同样的事（造数命名 `b410_probe_dict` /
`b410-probe-pat` / `b410probe` …）后跑 `test-data-audit`，**当场又冒出 3 个新盲区族**：

```
sys_dict_data.dict_type  族="bN_probe_dict"   值="b410_probe_dict"
sys_dict_data.dict_label 族="bN-probe-label"  值="b410-probe-label2"
sys_pat.name             族="bN-probe-pat"    值="b410-probe-pat"
```

造数方与 b409 完全同源（都是本工作流的收尾冒烟），差别只是**换了表**（PAT/dict_data）与**换了分隔符**。
根因不是"忘了补"，而是**判据面与清理面结构性不同步**：

- 判据面（`test-data-audit`）：自动发现 71 张表 / 115 个候选列，**跟着库结构走**；
- 清理面（`RESIDUE_STEPS`）：40 余条手写 DELETE，**跟着历史轮次的记忆走**。

两张面永远不同步，所以"补谓词"这个动作本身是漏的来源——b409 补 4 条、本轮又漏 3 条，
下一轮换个表还会漏。

### 落法（形状判据 + 采集面推导，结构性不再漏）

把"轮次探针族"从**逐表列举**改成**形状判据**，并把采集面做成**唯一事实源**：

1. `residue-cleanup.mjs` 新增 `probeSweepSteps(db)`：按 `sqlite_master` + `PRAGMA table_info`
   推导出与审计**同一张面**（同一个 `PROBE_SWEEP_COLUMN_RE`、同一个 `PROBE_SWEEP_EXEMPT_TABLES`），
   逐表生成一条 `DELETE ... WHERE <命名列> GLOB 'b[0-9][0-9][0-9]*' AND (… LIKE '%probe%' OR … '%smoke%')`。
   本轮实测生成 **48 条**（47 张表 + `sys_notice_read` 那条成对步骤）。
2. 判据取**两条同时成立**：值以轮次前缀（`b` + 三位数字）开头 **AND** 含 `probe`/`smoke` 信号词。
   单看前缀会连坐真实业务名（`backup-probe` 不匹配前缀）、单看信号词会删真实数据。
3. `test-data-audit.mjs` 的默认判据面改为 `[...RESIDUE_STEPS, ...probeSweepSteps(db)]`；
   `EXEMPT_TABLES` / `CANDIDATE_COL_RE` 两个常量从 clean 模块 import（**物理上只有一份**），
   于是"审计不扫的面"与"清理不碰的面"结构性一致。
4. **公告成对**不变式由推导保证：`sys_notice` 的步骤前自动插入 `sys_notice_read` 子查询删除
   （直连 SQL 绕过产品侧的级联事务，这是 `findUnpairedNoticeCleanup` 已经钉住的规则）。

### 补强（同轮自审发现）：父表按形状删时必须先清子表

第一版只处理了 `sys_notice` 这一对（因为成对判据会红）。但**其余父表**（`sys_user` / `sys_role` /
`sys_post` / `sys_dept` / `sys_tenant` / `flow_demo_doc`）按形状删掉父行后，子行会成永久孤儿——
产品侧是**事务级联**，直连 SQL 绕过它。本轮造数恰好先经 API 软删（静态步骤已清链），所以没暴露；
换个轮次留下**活跃**探针用户（不软删直接删）就会让「跨表孤儿」判据下一轮红。

落法：显式登记 `PROBE_SWEEP_CHILD_REFS`（**只登记已有孤儿判据的那几对**，与 `ORPHAN_CHECKS` 同步扩），
按父表主键推导 `DELETE FROM <child> WHERE <col> IN (SELECT <pk> FROM <parent> WHERE <形状>)`，
并排在父表步骤**之前**。

### 判据（可证伪，双向）

`test-data-audit --selftest` 由 98 条增至 **109 条**，新增 11 条：

| 判据 | 方向 |
|---|---|
| 形状清理覆盖非豁免表（`sys_user`）、且**不得**出现 `sys_oper_log` | 正向 + 证据表保护 |
| 命中 `b410probe_deleted_1` / `b410-probe-pat` / `b410_smoke_x` | 三种真实分隔符形态 |
| 不命中 `backup-probe`（无轮次前缀）/ `b410sales`（无信号词） | 反向（不许误删） |
| `sys_user_role` **序位**先于 `sys_user`；`sys_notice_read` 序位先于 `sys_notice` | 顺序（只判"有没有"会让顺序反了的实现照样绿） |
| 同一行在**不含**形状清理的判据面下必被判盲区 | 证明判据可证伪（否则恒绿） |
| 同一行在**含**形状清理的判据面下不再报 | 证明修复真的生效 |

### 影响面与清理实证

- 真实库执行形状清理：删 **30 行**（`sys_dept` 8 / `sys_dict_data` 4 / `sys_dict_type` 4 /
  `sys_pat` 3 / `sys_post` 4 / `sys_role` 3 / `sys_user` 4），全部为本轮探针造数；
  核对周边计数 `sys_user 6→2`、`sys_role 5→2`、`sys_dept 18→10`、`sys_pat 3→0`，**无在册数据被误删**。
- 复跑 `test-data-audit --gate`：`✅ 清理盲区…全部被覆盖` / `✅ 数据终态…全为 0` / `全部判据为 0`。

## 三、b410-2：抢锁三档语义有三份逐行同款的实现

### 立案

`common/write_guard.rs` 里 `acquire_rbac_bind` / `acquire_named_lock` / `acquire_report_dataset_refs`
各自内联了一份「抢锁 → 退避 3×200ms → 占用 429 / 存储不可用 503」循环（约 15 行 × 3）。
三份副本 = 三个严格度：改退避次数、改状态码、改日志措辞，都要记得改三处；
漏一处的后果是"同一条纪律在三条入口上不一致"，而**没有任何判据会发现**。

### 落法

只保留 `acquire_named_lock` 一份实现（键/TTL/文案入参），另两个按各自的键与文案委派过去。
对外契约不变（占用 ⇒ 退避后 429、存储不可用 ⇒ 503 fail-closed、抢到 ⇒ `HeldLock` RAII 持到作用域结束），
但由**同一段代码**保证。

### 判据（形状锁 + 变异）

新增 `lock_acquire_semantics_have_a_single_implementation`：

- 生产段里 `for attempt in 0..3u64` **恰出现 1 次**；
- `acquire_rbac_bind` / `acquire_report_dataset_refs` 的函数体内**不得**出现 `for attempt in`，
  且必须出现 `acquire_named_lock(`。

变异实证：把 `acquire_rbac_bind` 改回内联循环 ⇒ 计数 `2 ≠ 1` 当场红（`left: 2, right: 1`）；
`cp` 还原 + `touch` 后 11 条 write_guard 用例复绿。

## 四、同类横向检索（四维，缺一维即未完成）

| 维度 | 检索键 | 命中点 | 判定 |
|---|---|---|---|
| 同一判据 | `GLOB 'b[0-9][0-9][0-9]` / `probeSweepSteps` / `PROBE_SWEEP_EXEMPT_TABLES` | `residue-cleanup.mjs`（生成）、`test-data-audit.mjs`（判据面）、`test-data-audit` 自检 9 条 | 同缺陷 ⇒ 已收敛到单一实现（清理与判据共用同一函数与同一常量） |
| 同一入口 | `cleanupE2eResidue(` 的全部调用方 | `main.mjs:19261`（包装）、`deep-e2e.mjs:22947` | 签名未变 ⇒ 零改动；新步骤在函数内部执行，两条套件自动获得 |
| 同一渲染分支 | 无 UI 面参与 | — | 不适用（纯测试基础设施 + 后端共享工具） |
| 共享工具的全部调用方 | `acquire_rbac_bind(` / `acquire_report_dataset_refs(` / `acquire_named_lock(` | `sys_role_service` / `sys_report_*` 服务、`sys_dept_service`（树闸）等既有调用点；`write_guard` 11 条用例 | 签名未变；**共享工具改动已跑全量 libtest**（2902 例） |

## 五、非缺陷结论登记（回码取证，不留挂账）

| 现象 | 取证 | 结论 |
|---|---|---|
| `/system/msg/channel/list` 在 debug 构建下 ~600ms（随加密行线性：ps=1→8ms、ps=2→300ms、ps=3→588ms） | `utils/crypto.rs:70-90`：v2 信封每行随机 salt ⇒ 每行一次 PBKDF2(50k)。四个加密列实体中 `sys_oauth_user` 只按 `user_id` 读（`find_by_user_id`），其余三张表都是管理端小列表 | **非缺陷**：release 折算 15–30ms/行，且**无高基数批量读点**（不存在"一页百行加密列"的入口）。改动格式会重开一次安全决策（per-record salt + PBKDF2 是抵抗低熵主密钥的既有取舍），本轮不动 |
| `GET /system/user/field-hidden`、`/system/role/authUser/*`、`/monitor/log/tail`、`/system/notice/readUsers/list` 返回 400 | 各自 handler 的提取器要求必填 query（`noticeId` / `roleId` / `fileName`）；`field-hidden` 由 `tenantId` 派生 | **契约正确**：探针未带参数，非缺陷 |
| `POST /system/user/export` 415（JSON 载荷） | handler 取 `Form<UserQueryDto>`；前端 `utils/request.ts::download` 显式发 `application/x-www-form-urlencoded` | **契约正确**：跨层一致（探针改用表单编码后 200 + Excel MIME） |
| `PUT /system/role/authUser/cancel` 415（空体） | handler 取 `Json<CancelAuthUserDto>` | **契约正确**（b408 起缺 Content-Type 即 415） |
| `/ai/tables` 403、`/system/user/webauthn/credentials` 404、`/scim/v2/*` 404 | 能力位默认关（`ai.copilot` / `auth.webauthn` / `scim.enabled`） | **默认安全态**，与能力位矩阵逐条一致 |
| `/system/msg/channel/list` 出参含明文 `config_json` | `ChannelVo::from_model` 注释即"管理员配置回显"；租户侧按 `tenant_scope` 收窄 | **既有产品口径**（同 RuoYi 系）；跨租户不可达。登记为口径而非缺陷 |

## 六、验证凭证

| 项 | 命令 | 结果 |
|---|---|---|
| 全门禁电池（改动前） | `python scripts/run-gates.py --quiet` | `PASS 119 / FAIL 0 / UNRUN 8`，1105s |
| 数据面（改动后） | `--only testdata --only dbstate` | 3/3 PASS |
| 受改动影响面（改动后） | `--only fmt --only clippy --only iflet --only hyg --only testdata --only dbstate --only prodsynth` | 11/11 PASS（clippy 41.1s，`-D warnings` 零债） |
| 审计自检（改动后） | `node tests/e2e/test-data-audit.mjs --selftest` | `SYNTH_OK 109 条双向` |
| 数据审计（改动后，停库） | `node tests/e2e/test-data-audit.mjs --gate` | `✅ 全部判据为 0` |
| 后端全量单测（改共享工具必跑） | `cargo test -j 4 --workspace --lib` | **2901 passed / 0 failed / 1 ignored**（339s） |
| 行尾纪律（编辑工具写回 CRLF 后归一） | `python scripts/eol_discipline.py` | `[OK] 三仓工作树/索引行尾全部等于 .gitattributes 声明` |
| 悬挂提交（两次 vue 提交各留 1 枚 lint-staged WIP） | `python scripts/dangling_audit.py` | 两枚备份 `916c170` / `652b4dd` 的 `^{tree}` 均 **逐字符等于** 当次 HEAD 的 tree ⇒ 内容已被提交完整覆盖；归档包装 `39e7e20` / `b616694` 并入 `refs/archive/lint-staged-backups`，dispositions 双条登记 ⇒ `✅ 无新增不可达提交` |
| 真机冒烟 | `_scratch/b410_api_probe.py` + `b410_flows.sh` | 134 端点 0×5xx；48/48 断言 |
| 格式 | `npx prettier --check`（两个改动 JS） | 通过 |

## 七、收尾

- **挂账：无**。两条立案均已落地并附可证伪判据；六条"看起来像缺陷"的现象逐条回码定性为契约/口径。
- 全量 libtest：`cargo test -j 4 --workspace --lib` ⇒ **2901 passed / 0 failed / 1 ignored**（339.28s）。
- 提交：`stepby-axum e14c2ae`（抢锁单源）/ `stepby-vue e31a62a` + `bdd1c79`（形状清理 + 级联）/ 根仓
  `61b2aaf` / `c3d18f8` / `f4854bd`（台账、CHANGELOG、指针、悬挂基线）。
- 收尾复跑全门禁电池作为本轮证书：**PASS 120 / FAIL 0 / UNRUN 7**（1215s），UNRUN 7 条全部为
  浏览器/在线服务依赖（`actsynth` / `actgate` / `perfthrottle` / `clickfail` / `backendlog` /
  `operlog` / `endpcov`），与改动前那轮（119/0/8）相比 `docdelta` 由 UNRUN 转 PASS。
