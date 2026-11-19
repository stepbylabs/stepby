# 质量批次 b202 台账（2026-11-19）— SCIM externalId 跨租隔离、搜索面板读屏可感知性与敏感档门禁假绿根治

> **起点**：b201 完整收口（根仓 428e125 / axum 4549f6d / vue 317d346），三仓 tracked 干净、
> 无 stash、无新增悬挂。门禁 111 把起点基线：前 4 把（gatesynth/fmt/clippy/docgate）全 PASS；
> `libtest` UNRUN（513.8s，1979 passed / 401 failed，全部为 Redis 装载前置失败
> `integration_tests/mod.rs:465`，正确归因为环境缺位，非代码回归）。
> b202 增量轮（全量断面仍属 b180，按十轮节奏本轮不跑全量浏览器面）。
>
> **方案分析纪律**：每项先回码取证（符号 + 触发链 + 用户可见后果）+ 对照实验，再问"有没有更优解"；
> 三条深审（后端 / 前端 / 门禁基建）并行只读，主审逐条回码裁决，不采信 agent 描述；
> 落地项必带可证伪测试 + 双向变异实证 + 级联收口。

## 0 三路深审裁决总览

| 候选 | 来源 | 裁决 | 依据 |
|---|---|---|---|
| SCIM externalId 查重缺 tenant 谓词（用户+组） | 后端 agent | **P1 立项** | 回码确认 3 处查询无谓词，与复合唯一索引 + 写侧口径双标 |
| HeaderSearch combobox/listbox ARIA 缺失 | 前端 agent | **P1 立项** | 与 b201 CommandPalette 同族，键盘主路径对读屏零播报 |
| db_state_audit 敏感档位正则漏单行紧凑格式 | 门禁 agent | **P1 立项** | 同源两把门禁正则口径不一致，真实档位逃过核验＝假绿 |
| 分片上传 P1 配额绕过 | b201 挂账 | 维持 P2 | 本轮复核 complete 链有 write_guard+semaphore+1GB 硬闸，影响有界 |
| dbstate 假红（改档位未播种）跨轮复现 | 主审独立 | 不立项 | 本地产物库与源码漂移的流程纪律，强改门禁会 fail-open 洗白真红 |

## 1【P1·多租户·后端】SCIM externalId 查重跨租户误判 409

### 1.1 根因（回码取证）

- `scim_service.rs::create_user`（原 :443）与 `ensure_external_id_available`（原 :535，被 PUT :582 /
  PATCH :642/:667 复用）的 `ScimExternalId.eq(ext)` 查询**无 tenant 谓词**。
- `scim_group_service.rs::create_group`（原 :487）同样无谓词；同文件 `put_user`（:560）**已有**
  `GroupCol::TenantId.eq(m.tenant_id)` —— 同一服务两种口径。
- DB 事实源：`uk_sys_user_tenant_scim (tenant_id, scim_external_id)` 与
  `uk_scim_group_tenant_external (tenant_id, external_id)` 均为**复合唯一索引**：同租户内唯一、
  跨租户合法同值（各 IdP 的 externalId 常从 1 开始编号，跨租户重复是常态）。
- 写侧落 `tenant_id: Set(self.tenant_id)`；读侧却全局查 —— 正是 AGENTS 铁律禁止的
  "先读后派生写两侧谓词不一致"。
- 用户可见后果：租户 A 已有 `externalId=idp-001`，租户 B 用同一值建号/PUT/PATCH 时被误判
  409「externalId 已存在」，合法 provisioning 被拒，用户无从自行修复。
- 为何长期存活：现有 SCIM 集成测试（`integration_tests/scim.rs` / `scim_groups.rs`）全在
  **单租户** context（`scim_ctx()`），从未构造跨租户同 ext 场景。

### 1.2 方案取舍

| 方案 | 做法 | 结论 |
|---|---|---|
| A | 就地给 3 处查询各加 `.filter(TenantId.eq(...))` | 可用但重复，未来新增写入口仍可能漏 |
| **B（采纳·用户侧）** | 抽 `external_id_owner(db, tenant_id, ext)` 单一事实源，create/ensure 复用 | 读侧一个谓词、可独立行为测试、可证伪 |
| **B′（采纳·组侧）** | create 就地加精确谓词，与同文件 put 既有写法对齐（改动最小） | 组侧已有正确先例，无需再抽 helper |

**关键决策**：用**精确** `TenantId.eq(tenant_id)`，**不用** `tenant_scope(tenant_id)`。
理由：唯一索引按精确 tenant_id 分组，平台租户 0 也是其中一组；`tenant_scope(0)=None`
会把全租户同 ext 都算冲突，反而在平台侧制造误报。精确匹配与写侧 `Set(self.tenant_id)`
严格同口径（对照 `scim_group_service::put_user` 的既有正确实现）。

### 1.3 落地与可证伪

- 用户侧：`external_id_owner` 用 `select_only().column(UserId).into_tuple::<(i64,)>()` 只投影
  user_id，DB 错误一律 `?` 上抛（fail-closed，b71 口径）。
- 行为测试 `external_id_owner_is_scoped_to_exact_tenant`：内存 SQLite 建跨租户同 ext 两行
  （tenant 7/9 各有 `idp-shared-001`），断言 7→user1、9→user2、11→None、平台 0→None。
  **变异实证**：删掉 helper 的 TenantId filter ⇒ "他租户占用不误判"断言精确变红（EXIT=1）。
- 形状锁 `external_id_checks_route_through_scoped_helper`：钉 create/ensure 两处都走 helper。
- 组侧形状锁 `external_id_checks_are_tenant_scoped`：钉两处 externalId 查重都带 tenant 谓词。
  **变异实证**：删掉 create 的谓词 ⇒ 精确变红（EXIT=1），还原绿。
- 级联确认：`uk_sys_user_name` 是**单列全局唯一**，userName 查重不带 tenant 是**正确的**，
  未改（避免把不该改的一起改坏）。

## 2【P1·a11y·前端】HeaderSearch 键盘主路径对读屏零播报

### 2.1 根因

- `HeaderSearch/index.vue` 的结果项有 `role=button` + `tabindex=0` + `aria-label`，可逐个 Tab 访问；
  但 ↑↓+Enter 这条**设计主路径**只改 `activeIndex` 与视觉高亮，焦点留在 input，
  input 无 `role=combobox` / `aria-activedescendant`。读屏用户按 ↓/↑ 听不到当前高亮项。
- 与 b201 已修的 `CommandPalette` 同族缺口；现有 a11y 全站扫描不打开搜索面板（需热键 +
  el-dialog），`a11yAriaExpanded` 不校验 `role=option` 的 listbox 父级与 activedescendant。

### 2.2 方案取舍

- 采纳 WAI-ARIA combobox 模式：input 加 combobox 全套属性（经 `comboboxAttrs` v-bind 对象
  透传，因 el-input props 白名单不含 aria-*，逐属性写会触发 vue-tsc TS2353），
  listbox 容器加 `role=listbox` + id，结果项加 `role=option` + `aria-selected` + id。
- 保留每项 `tabindex=0`（不打断"可逐个 Tab"的既有可访问性）。
- 驳回 roving focus：会让输入焦点丢失，破坏"边打字边选"的核心体验。

### 2.3 可证伪

- 行为测试：`activeId` 随方向键指向存在的 option id，无高亮/越界/空结果为 undefined。
- 形状锁：钉 combobox/listbox/option/aria-activedescendant 全套接线 + 合成反例。
- **变异实证**：移除 `aria-activedescendant` ⇒ 2 条形状锁精确变红（EXIT=1），还原绿。
- vue-tsc 类型债持平 0（0 条新增）。

## 3【P1·门禁假绿·基建】db_state_audit 敏感档正则漏单行紧凑格式

### 3.1 根因

- `scripts/db_state_audit.py::sensitive_tier_patterns` 旧正则 `r'^\s{8}"(/...)",'` 只认
  8 空格开头的**多行第一列**格式；`rate_limit.rs:287` 的 b102 条目
  `("/system/role/export", 10, 0.1, "角色导出")` 是**单行紧凑格式**，被漏采。
- 同源门禁 `sensitive_route_audit.py::parse_tiers:186` 的正则兼容两种格式 —— 两把门禁口径不一致。
- 后果：`/dbstate` 核验"敏感档是否落库 / 是否严于全局默认"时该档逃过检查。若漏播种或档位松于
  全局默认不会被发现 —— 真实假绿。

### 3.2 方案取舍

| 方案 | 做法 | 结论 |
|---|---|---|
| A | 直接套 sensitive_route_audit 的宽松正则扫 body[1] 全文 | 不足：函数体若出现同形元组会误采，采集面无界 |
| **B（采纳）** | 限定数组体（`&[`..`];`）+ 多行/紧凑两正则并集去重 | 采集面由事实界定，两种格式全覆盖 |

### 3.3 落地与可证伪

- selftest ⑤ 改用真实多行格式，⑥ 新增单行紧凑条目（`/system/role/export` 回归锁），
  ⑦ 新增"数组体外同形元组不得误采"。
- 读数：真实源码解析 **67 条**（修复前 66，补上漏采的 `/system/role/export`）。
- **双向变异实证**：改回旧单正则 ⇒ ⑥⑦ 两条精确变红（SYNTH_FAIL，EXIT=1），还原全绿。
- `dbstate` 本体 EXIT=0（CRIT 0；WARN 2 为超保留期积压的既有告警，非本轮引入）。

## 4 判定不落地 / 挂账（逐条回码取证）

- **分片上传 P1 维持 P2**：复核 complete 链路 —— `write_guard::chunk_complete_key` 分片锁 +
  `complete_semaphore` + merge 完整性判据 + `ensure_clean` 扫描 + `save_upload_bytes(CommonChunked)`
  1GB 硬闸（`upload.rs`），影响有界（配额诚实，非安全越权）。记台账供流式上传重构一并处理。
- **dbstate 跨轮假红**：b200/b201 连续踩"改 SENSITIVE_LIMIT_TIERS 后本地产物库未播种 ⇒
  dbstate 假红"，本质是本地 gitignore 产物库与源码漂移的流程纪律（生产由启动播种自动完成）。
  强改门禁为"自动补齐"会 fail-open 洗白生产库的真漏播种 —— 不立项，维持"改档位必跑 gate+播种"纪律。
- **用户侧 userName 查重无 tenant**：`uk_sys_user_name` 是单列全局唯一，不带 tenant 与索引对齐，
  是正确的，未改。

## 5 未完成项与全量断面

- 全量浏览器断面仍属 **b180**（b200 为第 20 轮全量节点因环境缺位未补，本轮同样）：
  本机 Redis 6379 不通、Docker daemon 未起、无 redis-server 二进制。起点 libtest UNRUN
  已正确归因环境缺位。按"只测变化面"要求本轮不跑浏览器 e2e；环境恢复后应补跑全量断面。

## 6 变化面验证

| 判据 | 读数 |
|---|---|
| 后端 scim_service 单测 | 3 passed / 0 failed（含行为测试 + 形状锁） |
| 后端 scim_group_service 单测 | 1 passed / 0 failed |
| 三项双向变异实证 | 各自精确变红（EXIT=1），还原绿 |
| 后端 fmt / clippy / docgate | 全 EXIT=0 |
| db_state_audit selftest / 本体 | SYNTH_OK / EXIT=0（CRIT 0） |
| sensitive_route_audit selftest | EXIT=0（真实仓 0 缺口） |
| prod_face selftest / iflet 扫描 | EXIT=0 / 0 Err 折叠站点 |
| HeaderSearch vitest | 31 passed / 0 failed |
| HeaderSearch vue-tsc / eslint | EXIT=0 / EXIT=0（类型债持平 0） |

## 7 提交与终态

- **提交**：stepby-axum **`8e792f8`**（SCIM 用户侧 helper + 组侧谓词 + 4 个测试，
  2 文件 / +172 −12；fmt/clippy/docgate EXIT=0）；stepby-vue **`7ad91dc`**
  （HeaderSearch combobox ARIA + 3 个测试，2 文件 / +100 −2；lint-staged eslint+prettier 已跑，
  格式化后 31/31 复验绿、vue-tsc 类型债持平 0）；根仓（脚本 + 台账 + 悬挂基线 + gitlink）。
- **门禁数**：111 把不变（本轮未新增门禁，测试加到既有 vitest / libtest 面）。
- **三仓干净**：提交后 axum / vue 工作区干净；根仓 gitlink 指向 vue `7ad91dc` / axum `8e792f8`
  （提交后 `git ls-tree` 核验）。
- **悬挂**：提交 vue 时 lint-staged 留下 2 枚 WIP（`0eef041` / `a1aaee6`，两次 commit 尝试各一枚）。
  逐枚回查：两枚 tree 哈希均 = `7f2da68` = 最终提交 `7ad91dc` 的树，`git diff <wip> 7ad91dc`
  空输出 ⇒ 零独有内容丢失（与 b201 `fe4a4ee` 同族）。证据已写入
  `dangling-audit-baseline.json::dispositions`（vue 6→8 枚），`--update-baseline` 落库成功；
  复检 `dangling_audit.py` 判无新增（EXIT=0），三仓无 stash。`git gc --prune` 属不可逆人工裁定，不执行。
