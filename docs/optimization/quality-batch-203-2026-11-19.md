# 质量批次 b203 台账（2026-11-19）— UTF-8 BOM 采集面假绿根治（起点真红）

> **起点**：b202 完整收口（根仓 42f9576 / axum 8e792f8 / vue 7ad91dc），三仓 tracked 干净、
> 无 stash、无新增悬挂（vue 8 枚均在基线内）。
> b203 增量轮（全量断面仍属 b180，按十轮节奏本轮不跑浏览器面）。
>
> **起点门禁基线**：111 把中前 4 把（gatesynth/fmt/clippy/docgate）全 PASS；`libtest` UNRUN
> （535.5s，1982 passed / 401 failed 全为 Redis 装载前置失败 `integration_tests/mod.rs:465`，
> 正确归因环境缺位）；**`vitest` FAIL——4 文件失败，这是本轮起点真红，必须修复**。
>
> **方案分析纪律**：三路深审并行只读，主审逐条回码取证不采信描述；起点真红先于新立项修复；
> 落地项必带可证伪测试 + 双向变异实证 + 级联收口（同类正则全仓扫净）。

## 0 三路深审裁决总览

| 来源 | 结论 | 依据 |
|---|---|---|
| 后端 agent | 无新增 P0/P1 | 三路候选逐条回码：role_key/config_key/dataset_code 查重均有 tenant 谓词；免打扰时区是 P2 设计取舍无回归证据 |
| 前端 agent | 无新增 P0/P1（唯一实质发现＝BOM 采集面假绿，与起点真红同一根因） | 竞态/i18n/a11y/上传/权限/错误处理方向防护到位 |
| 门禁 agent | 无新增立项项，4 条挂账 | 候选均有 b202 真实假绿作证但当前 0 处，按 b201 惯例记挂账 |

**主审独立深审**：横向扫全部复合租户唯一索引（`uk_sys_role_tenant_key` /
`uk_sys_config_tenant_key` / `uq_report_dataset_code` / `uq_flow_def_code_ver`）对应的查重/反查点，
确认 b202 的 SCIM 修复已带动全仓防护意识，无同类遗漏。发现 SCIM `create_user` 的
`RecordNotInserted => 409` 只认单一错误类型、并发撞唯一索引实际落到 `500`（b202 已分析并有意
保留的 TOCTOU 边界，影响有界/窗口窄）⇒ 记 P2 挂账，不升格。

## 1 起点真红根治：UTF-8 BOM 让 a11y/安全守卫整文件逃逸扫描

### 1.1 根因（回码取证）

- `vitest` 全量 4 文件失败：`a11yClickTarget.guard.test.ts` / `blankNoopener.guard.test.ts` /
  `elementIcons.guard.test.ts`（+ 修复过程中暴露的 `epModelTabs.guard.test.ts`）。
- 根因：`components/CommandPalette/index.vue` 与 `components/ExcelImportDialog/index.vue` 两个文件
  带 **UTF-8 BOM**（`\uFEFF`，b201 由 Windows 编辑器保存引入）。共享工具
  `e2eSuiteScanKit.ts::vueTemplateRegion` 用 `/^<template[\s>]/m` 要求 `<template>` 严格在行首 ⇒
  BOM 前缀使其返回 `null` ⇒ 所有基于它的守卫（a11yClickTarget / blankNoopener / elementIcons /
  a11yAriaExpanded / clipboard / dialogCloseSemantics / epModelTabs …）对这两个文件**完全逃逸扫描**。
- 这是**真实假绿**：这两个文件的点击站点/图标/`target=_blank`/`el-tabs` 绑定从未被门禁校验，
  而守卫的"采集面自证"测试正确报红（正是它存在的意义）。
- 为何 b201/b202 未暴露：两轮只跑定向测试，未跑 vitest 全量。基线 FAIL 被误归因于 b202 改动，
  回码后确认是 b201 遗留的起点真红。

### 1.2 方案取舍

| 方案 | 做法 | 结论 |
|---|---|---|
| A | 去掉两个源文件的 BOM | 只治当前两文件，守卫仍不接受 BOM，下次复发；且产生无关 diff |
| **B（采纳）** | 共享工具正则容忍 BOM（`[\uFEFF]?` 前缀） | 一处修复，8+ 守卫全部受益，等长掩码与行号不变 |

**关键**：不是逐个守卫打补丁，而是修共享刀口 + 全仓扫净所有 BOM 敏感正则。共修 3 处：
1. `e2eSuiteScanKit.ts::vueTemplateRegion`（采集入口，`:340`）
2. `e2eSuiteScanKit.ts::plantInVueTemplate`（刀口植入，`:445`）
3. `epModelTabs.guard.test.ts:163`（该守卫内联的植入正则，未走共享工具）

全仓扫描确认无第 4 处 BOM 敏感的 `<template` 行首正则。

### 1.3 落地与可证伪

- 新增 BOM 回归测试（`e2eSuiteScanKit.test.ts`）：带 BOM 的 SFC 仍取到模板区间、内容逐字等于
  无 BOM 版、行号不偏、合成正控仍工作。
- **双向变异实证（三处各自成立）**：
  - `vueTemplateRegion` 改回旧正则 ⇒ BOM 回归测试精确变红（EXIT=1）；
  - `plantInVueTemplate` 删 BOM 容忍 ⇒ a11yClickTarget + blankNoopener 刀口活性 2 条精确变红；
  - `epModelTabs` 内联正则删 BOM 容忍 ⇒ 其"植入未被抓"精确变红。
  - 三处还原后全绿。
- 级联确认：去掉 BOM 后两个文件被纳入扫描，逐站点复核其 `@click` 均带键盘通道
  （CommandPalette 的 `role=option` 有 `tabindex` + `@keydown.enter`；el-button 原生可聚焦），
  未暴露新违规。

### 1.4 同类横向检索（强制规则 b203 立，本项如实执行）

> 检索键：`^<template` 行首锚定正则 / BOM（U+FEFF）敏感的文本解析。四维度逐条过。

| 维度 | 检索动作 | 命中点与逐点判定 |
|---|---|---|
| ① 同一判据 | 全仓 `grep -rn '\^<template'` + BOM 敏感检查 | `vueTemplateRegion`(已修)、`plantInVueTemplate`(已修)、`epModelTabs.guard.test.ts:163` 内联正则(已修) 共 **3 处同缺陷，全部连带修复**；其余命中仅注释提及根因，无第 4 处 |
| ② 同一入口 | BOM 文件的读取/解析入口 | `collectByExt` 读文件走 `readFileSync(...,'utf8')` 原样保留 BOM ⇒ 不能靠读取层剥离，必须在各判据处容忍；确认无其它读取入口绕过 |
| ③ 同一渲染分支 | BOM 两个文件的所有模板解析守卫 | a11yClickTarget / blankNoopener / elementIcons / a11yAriaExpanded / clipboard / dialogCloseSemantics / epModelTabs 均经共享刀口或自身正则，逐一确认覆盖；其中 epModelTabs 自带正则故单独修 |
| ④ 共享工具调用方 | `vueTemplateRegion` / `plantInVueTemplate` 的全部调用点 | 8+ 守卫调用，改后**跑全量 vitest 289 文件**验证级联（正是这一步抓出第一遍漏改的 `epModelTabs`） |

**过程实录（规则的血泪证据）**：第一遍只修 `vueTemplateRegion` → 全量 vitest 仍 4 文件红；
第二遍补 `plantInVueTemplate` → 降到 1 文件红（`epModelTabs` 内联正则）；第三遍全仓扫净 3 处 → 全绿。
**若按"只测变化面"跑定向测试，第一遍就会误判完成**——这正是"一处修复必须连带所有同类点"的实证。
本项已按此规则闭合，三处全部修复 + 各自双向变异实证。

## 2 判定不落地 / 挂账

- **SCIM create 并发撞键 500（P2）**：`scim_service.rs:500-505` 只把 `DbErr::RecordNotInserted`
  映射 409，而 sea-orm 唯一约束冲突实际是文本形态（`UNIQUE constraint failed: …`），会落到
  `other => 500`。项目已有 `is_unique_violation(&DbErr)` 跨方言识别工具（`scim_group_service.rs:1280`），
  用户侧 create 未复用。影响有界（并发窗口、前置查重已挡绝大多数），且是 b202 分析过并有意保留
  的 TOCTOU 边界 ⇒ 记 P2 挂账，供流式上传/SCIM 重构一并处理，不升格 P1。
- **免打扰窗口时区口径（P2）**：`now_hm_str()` 用服务器本地时区，用户设置的 "22:00" 无时区标注，
  跨国/分布式部署会错位。修复需引入用户时区字段 + 全链路传递 + 迁移，是大工程；单机同地区部署
  （主场景）不受影响 ⇒ 不立项。
- **门禁 4 条挂账**：均有 b202 真实假绿作证但当前 0 处（按 b201 "当前 0 处不立项"惯例）。

## 3 未完成项与全量断面

- 全量浏览器断面仍属 **b180**（Redis 6379 不通、Docker daemon 未起），如实登记不补跑。
- **本轮静态面全量刷新**：`vitest` 全量 289 文件 / 2813 测试全绿（因修的是全仓共享扫描工具，
  必须全量验证其级联，不以"只测变化面"为由省略）；libtest 仍因 Redis UNRUN。

## 4 变化面验证

| 判据 | 读数 |
|---|---|
| vitest 全量 | 289 文件 / 2813 测试全绿（起点 4 文件 FAIL → 全 PASS） |
| 三处 BOM 双向变异实证 | 各自精确变红（EXIT=1），还原绿 |
| vue-tsc | 类型债持平 0（0 条新增） |
| eslint（3 改动文件） | EXIT=0 |
| 前端门禁基线 libtest | UNRUN（Redis 环境缺位，正确归因） |

## 5 提交与终态

- **提交**：stepby-vue **`77bf034`**（3 文件 / +30 −4：两处共享工具 BOM 容忍 + 一处守卫内联正则 +
  BOM 回归测试；lint-staged eslint+prettier 已跑，格式化后定向 39/39 复验绿）。axum 无代码改动。
  根仓（台账 + 悬挂基线 + gitlink）。
- **门禁数**：111 把不变（本轮未新增门禁，测试加到既有 vitest 面）。
- **三仓干净**：提交后 vue / axum 工作区干净；根仓 gitlink 指向 vue `77bf034` / axum `8e792f8`
  （提交后 `git ls-tree` 核验）。
- **悬挂**：提交 vue 时 lint-staged 留下 1 枚 WIP `cd8fb20`（父 7ad91dc）。回查其 tree =
  `a3a58a2` = 最终提交 77bf034 的树，`git diff` 空输出 ⇒ 零独有内容丢失（与 b201/b202 同族）。
  证据已写入 `dangling-audit-baseline.json::dispositions`（vue 8→9 枚），`--update-baseline` 落库成功；
  复检无新增（EXIT=0），三仓无 stash。`git gc --prune` 属不可逆人工裁定，不执行。
