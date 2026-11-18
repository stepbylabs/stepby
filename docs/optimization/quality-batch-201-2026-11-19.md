# 质量批次 b201 台账（2026-11-19）— 导入结局刷新接线、命令面板读屏可感知性与起点真红收口

> **起点**：b200 完整收口（根仓 854ad93），三仓 tracked 干净。
> b201 增量轮（b200 是第 20 轮全量节点，浏览器面因 Redis/Docker 环境缺位未补，见 §4）。
> 起点落地核查：门禁 21 把快把中 **20 PASS / 1 FAIL（dbstate）**；逐条取证确认 dbstate FAIL 是
> **b200 自身级联遗漏**——b200 往 `SENSITIVE_LIMIT_TIERS` 加了 5 条档位，只跑了 `--selftest`
> 没跑 `--gate`，本地产物库 `data/stepby.db` 未播种这 5 条。已按源码事实源幂等播种修复（§1）。
>
> **方案分析纪律**：每项先回码取证（符号 + 触发链 + 用户可见后果），再问"有没有更优解"；
> 驳回项逐条给出依据，不凑数；落地项必带可证伪测试 + 双向变异实证 + 级联。

## 0 取证方法

- 三路 Explore agent 并行只读深审（后端 / 前端 / 门禁基建），带 b200 排除清单 + 换角度指引；
  主审对每条候选逐条回码 + 对照实验，不凭 agent 描述立项。
- 起点门禁电池 21 把静态判据（排除依赖 Redis 的 libtest 与需服务的浏览器族）。

## 1 起点真红收口：dbstate（b200 级联遗漏）

### 1.1 根因

`db_state_audit.py --gate` 检查源码 `SENSITIVE_LIMIT_TIERS` 的每个 route_pattern 是否都已落库
（`sys_rate_limit` 表）。b200 加了 5 条档位到源码，但本地库（gitignore 产物）未执行播种——
生产环境启动时 `ensure_sensitive_rate_limit_tiers`（`initialize/mod.rs:497`）会自动补，
而本机 Redis 起不来、backend 无法启动，播种未发生。审计报 5 条"敏感档位未落库"。

### 1.2 方案取舍

| 方案 | 做法 | 结论 |
|---|---|---|
| A | 手写 SQL 硬编码 5 条 pattern 插入 | 不足——事实源是源码常量，硬编码清单会漂 |
| B | 起 backend 执行播种 | 环境阻塞（Redis 缺位），本轮不可行 |
| **C（采纳）** | 用 `db_state_audit.sensitive_tier_patterns()` 作事实源解析全部 pattern，从同一源码 tuple 解析 capacity/refill，只 INSERT 缺失行（复刻 `ensure_sensitive_rate_limit_tiers` 的幂等语义、不覆盖已有） | 事实源驱动、幂等、与生产播种语义一致 |

### 1.3 落地与验证

按源码事实源播种 5 条：`/system/dataRule/{id}` 10/0.1、`/system/rateLimit/{id}` 10/0.1、
`/system/role/field-perm/{roleId}` 10/0.1、`/system/backup/{backupId}` 3/0.02、
`/system/user/profile/tokens` 5/0.05。播种后 `dbstate` FAIL → PASS（EXIT=0）。
说明：这是**本地产物库数据同步**，不改任何代码/文档；生产环境由启动播种自动完成。

## 2 落地项：前端两个 P1

### 2.1【P1·写侧结局接线缺失】批量导入部分成功不刷新列表

**根因**：`ExcelImportDialog/index.vue::handleSuccess` 把 `emit('success')` 卡在
`if (errorList.value.length === 0)` 分支内。后端部分成功时成功行已在事务内写入
（`sys_user_service.rs:3063-3082,3226-3249`），`errorList` 只列校验失败行——前端文案如实显示
"成功 N"，但 `emit('success')` 不触发 ⇒ 父组件 `handleImportSuccess → getList()`（`user/index.vue:917`）
不执行 ⇒ 用户眼前列表不出现刚导入的行，界面与库不一致。

**次生缺口**：`open()` 把 `updateSupport` 恒重置 false（:160），用户修正失败行后重传同一文件
撞 `name_duplicate`（后端 `sys_user_service.rs:3203-3220`）——默认配置下无法完成"修正重传"闭环。

**方案取舍**：

| 方案 | 做法 | 结论 |
|---|---|---|
| **A（采纳）** | `emit('success')` 移出 if，`successCount>0` 即发；全成功弹框+关闭仍在原分支 | 语义正确（有成功行=数据变了=该刷新）、改动最小、不动父组件契约 |
| B | 新增 `emit('partial-success', …)` + 父组件接线 | 徒增契约面，收益不抵复杂度 |

**落地**：① `emit` 改为 `if (successCount.value > 0) emit('success')`；
② 部分成功时在结果区加一条 `el-alert` 引导"重传请勾选覆盖更新"（新增 i18n 键
`excelImport.retryWithUpdateHint`，zh-CN/en-US 双档齐备）。

**可证伪**：新增 `importResult.test.ts` 4 例（部分成功必 emit / 对话框保持打开+引导 / 全成功恰好一次 /
零成功不 emit）。**变异实证**：把 emit 移回 if 内 ⇒ 2 例精确变红（EXIT=1），还原后 4/4 绿。

### 2.2【P1·a11y 盲区】命令面板方向键导航对读屏不可感知

**根因**：`CommandPalette/index.vue` 的 option 有 `role="option"` 却无 `listbox` 父容器、无 `id`；
input 是普通 text input，无 `role="combobox"` / `aria-activedescendant`。方向键只改 `activeIndex`
与视觉高亮，焦点留在 input 且无 aria 播报——读屏用户按 ↓/↑ 听不到当前高亮项，按 Enter 直接跳转，
命令面板（键盘用户全站快捷导航核心）对该群体实质不可用。

**现有防护为何没覆盖**：a11y 全站 560/0 的 `scanKeyboard()` 只查 Tab 可聚焦元素的可访问名，
且逐路由扫描不会打开命令面板（需热键 + teleport）；`a11yAriaExpanded`/`a11yClickTarget` 都不校验
`role=option` 的 listbox 父级与 `aria-activedescendant`。

**方案取舍**：候选 A（combobox 模式：input 加 combobox/expanded/controls/activedescendant，
listbox 加 id/role，option 加 id）是 WAI-ARIA 标准且保留"边打字边选"；候选 B（roving focus）会让
输入框失焦、打断核心体验。**采纳 A**。

**落地**：加 `listboxId` 常量、`optionId(idx)`、`activeId` computed（随 activeIndex 派生，越界/空列表
返回 undefined），模板补齐 combobox 模式属性，`autocomplete="off"`。

**可证伪**：`CommandPalette/index.test.ts` 追加 1 例（combobox/listbox 完整 + aria-activedescendant
随方向键指向存在的 option id）。**变异实证**：去掉 combobox/listbox 角色 ⇒ 该例精确变红（EXIT=1），
还原后 12/12 绿。

## 3 判定不落地 / 挂账（逐条回码取证 + 对照实验）

- **【门禁 agent】3 个候选均驳回**（b194 "当前 0 处、防未来、低收益" 同类），对照实验取证：
  - `md_table_guard` 只认前导竖线表格行——全仓无前导竖线表格 **0 处**；
  - `config_structure_audit.walk` 漏采 `.sql/.tera`——22 个此类文件全在 `.release-build` 产物内、
    无 FOREIGN 特征串，正常采集面 **0 处**；
  - `config_parity_scan.toml_sections` 不认 `[[array]]` 段——当前配置模板无该写法，**0 处**。
    三者当前均无真实缺陷被掩盖，改门禁属为不存在的缺陷引入回归风险，记台账供累计阈值再议。
- **【后端 agent】分片上传 P1 降级为 P2 观察**：`chunk_part` 单片只受 10MB 全局 body limit、
  未按会话 `total_size/total_parts` 派生上限校验（init 的 `part_size_hint` 校验可 `hint=0` 跳过），
  存在"声明小 total_size、实际多片传满"的配额绕过。但完整链路确认最终落盘走
  `save_upload_bytes(CommonChunked)` 的 **1GB 硬闸**，且端点需认证 + resource_gate 守卫 +
  并发许可 2 + merge 预分配 clamp 1GB——影响有界（配额诚实，非安全越权），本轮不立项大改，
  记台账供后续与流式上传重构一并处理。
- **【前端 agent】其余面（错误边界/i18n/上传下载/响应式/长列表）确认防护到位，无新增缺口。**

## 4 未完成项与全量断面

- **全量浏览器断面仍属 b180**（第 20 轮 b200 因环境缺位未补，本轮同样）：本机 Redis 6379 不通、
  Docker daemon 未起、无 redis-server 二进制。起点 libtest 401 failed 全为 Redis 装载前置失败
  (`integration_tests/mod.rs:465`)，非代码回归。按用户"只测变化面"要求本轮不跑浏览器 e2e；
  环境恢复后应补跑全量断面（main/deep/a11y/cw/actgate/operlog/backendlog/cargo/vitest/门禁电池）。

## 5 变化面验证

| 判据 | 读数 |
|---|---|
| 前端定向 vitest（两改动文件） | 16 passed / 0 failed |
| 变异实证（emit 移除 / ARIA 移除） | 各自精确变红（EXIT=1），还原绿 |
| i18n 键一致性 `i18n-keys.test.ts` | 2 passed（新增键 zh/en 双档齐） |
| ESLint（6 改动文件） | EXIT=0 |
| `check-vuetsc.mjs` | EXIT=0（0 条，类型面活跃） |
| 静态门禁 eolcheck / mdtable / nclaim | 全 PASS |
| `dbstate`（起点真红修复后） | FAIL → PASS |

## 6 悬挂提交分析（提交后闭环）

提交 vue（317d346）后 `dangling_audit.py` 抓到 **1 枚新增不可达提交**
`fe4a4ee WIP on main: b839eb4`——lint-staged 在 `prettier --write` 之前生成的 WIP 快照
（两父 b839eb4 HEAD + f352d39 index，git stash create 同形）。按 b86 §12 逐枚回查：

- `git diff fe4a4ee 317d346` 仅 1 文件 `en-US/tool.ts`（2+/1−）：`retryWithUpdateHint` 长英文文案
  在 WIP 里单行、在最终提交里被 prettier 折成两行，**文案逐字符相同**。
- 结论：纯排版差异、无独有内容丢失，与 b0e23ea（prettier 折行备份作废件）同族。
- 证据已写入 `dangling-audit-baseline.json::dispositions`，`--update-baseline` 落库成功
  （vue 5→6 枚）；复检 `dangling_audit.py` 判无新增（EXIT=0），`--selftest` 25 条双向全过。
- 三仓无 stash。**无待合并悬挂提交**。`git gc --prune` 属不可逆人工裁定，不执行。

## 7 提交与门禁数（终态）

- **提交**：stepby-vue **`317d346`**（前端两 P1 + 双 locale 文案 + 2 测试文件，6 文件 / +197 −4，
  lint-staged eslint+prettier 已跑、格式化后 16/16 复验绿）；根仓 **`b7f3634`**（b201 台账 +
  悬挂基线 + gitlink 指针，3 文件 / +157 −2）。axum 无代码改动（dbstate 是本地库数据播种）。
- **门禁数**：run-gates 111 把不变（本轮未新增门禁，测试加到既有 vitest 面）。
- **三仓干净**：提交后 vue 工作区干净（无 lint-staged WIP 残留）；根仓 gitlink 指向
  vue `317d346` / axum `cb1e6a5`（提交后 `git ls-tree` 核验）。
- **悬挂**：fe4a4ee 已带证据归档（§6），无新增、red=[]。
