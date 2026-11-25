# 质量轮台账 b328（2026-11-25）

## 一、起点与基线

- 起点：根仓 `fca07cd` / axum `9bc8951`（b308 后经 b309…b327 多轮） / vue `98ef421`，三仓干净。
- 本轮性质：**变化面轮**（全量断面在 b327，第 100 轮）+ 承接 b327 移交的 perfbudget 专项 + 三路深审（前端分包 / 后端可靠性 / 由 perf 修复暴露的门禁误判面）。
- 悬挂：23 枚全在基线，本轮无新增。

## 二、落地项

### P1 perfbudget 回归（b327 移交的"下一轮首项"）

**症状**：全部 JS chunk 1973.9 > 1950KB(gzip)；设计器图标目录哨兵 `IceCream` 首屏命中 1（预算 0）。

**根因（真因，不是"新增功能累积"）**：`RecordingCommandMenu` 与 `workbench` 各自
`import * as ElementPlusIconsVue from '@element-plus/icons-vue'`。图标包是**单个 ESM 模块**，
命名空间导入迫使全部 293 个图标被保留，并因此钉进与首屏具名导入**共享**的 chunk
（首屏 `icon-*.js` 42.4KB，而真正用到的只有 13.6KB）。b121 只把设计器改成 `?catalog` 实例，
另两处消费者从未被管——b327 的"体积逐年累积"判断只对了一半，**直接原因是这两处**。

**第一版修法（已落地但不够）**：两处改 `?catalog` 独立实例 → 门禁转绿（首屏 446.7 / 总量 1945.0）。
但深审指出：`RecordingCommandMenu` 挂在 **layout** 上，全集实例因此进入**每个已登录页面**的静态依赖
（41.5KB/页）——只是把成本从门禁口径挪到门禁看不见的地方。

**最终修法（单一事实源）**：图标名的取值域本来就是有限的（编辑器只从下拉里选），
新增 `src/components/RecordingCommand/commandIcons.ts`：12 个**具名导入** + `COMMAND_ICON_CHOICES`
+ `resolveCommandIcon()`（未知/空回落 `VideoPlay`）。三处消费者（编辑器下拉 / 右键菜单 / 工作台）
全部收编，`?catalog` 全集实例只剩设计器（用户要浏览全部 293 个）。
**顺带修掉一个静默功能缺陷**：候选里的 `'Play'` **在图标包里不存在**（只有 `VideoPlay` 一族），
管理员选了它 → 存 `Play` → 渲染静默回落 → "图标设置不生效"。

**判据**：
- 新增 `commandIcons.guard.test.ts`：候选名逐条与**真实导出**对账（`Play` 这种幽灵名当场红）、
  `MAP` 键集合 == 候选集合、每个值都是组件对象、未知/空名字回落同一组件。
- `elementIcons.guard.test.ts` 新增**扫全仓**用例：任何 `import * as … from '@element-plus/icons-vue'`
  （不带 `?catalog`）一律判红——此前只钉 `svgicon.ts` 与 `IconsDialog.vue` 两个文件，
  第三个消费者出现时静默（b327 回归正是从这个盲区进门）。
- perfbudget 的 10 项全部真绿（**未放宽任何预算**）。

**实测（同一构建口径）**：首屏 JS 475.4 → **409.7KB**（预算 480）；全部 JS 1973.9 → **1860.7KB**（预算 1950）；
图标目录首屏命中 1 → **0**；首屏图标 chunk 42.4 → 13.6KB；layout 对全集实例的静态依赖 **已断开**。

### P2 构建级体积：两处"静态引入重库"

- **`crypto-js` 全量打包（首屏）**：`store/modules/lock.ts` 用 `import { SHA256 } from 'crypto-js'`，
  而根入口 `index.js` 把 md5/sha1/sha3/sha512/aes/tripledes/rc4/rabbit/blowfish/pbkdf2 全部 require
  且无法 tree-shake（首屏 chunk 45.3KB，其中约 25KB 是没用到的算法）。改**子路径** `crypto-js/sha256`
  （只带 core + x64-core + sha256）。首屏 −21.5KB。
- **`html2pdf` 静态链进审计仪表盘路由（258.4KB）**：`useComplianceReport.ts` 顶层
  `import { exportElementToPdf } from '@/utils/pdf'`，使路由 chunk 静态依赖
  `pdf-*.js`（258.4KB gzip / 915KB raw）——只看图表的人也要下。改函数内 `await import(...)`。
  核查：产物里 `pdf-*.js` 只剩 `__vite__mapDeps` 条目，**无任何静态 import**。
- **`vuedraggable` 解析到 UMD 构建（≈40KB）**：包 `module` 指向 `dist/vuedraggable.umd.js`，
  其 `import Vue from 'vue'` 解析到 **含编译器的完整版** `vue/dist/vue.cjs.prod.js`，
  于是产物里多一份 Vue 运行时 + compiler-dom 并内联 sortablejs（该 chunk 59.2KB）。
  vite alias 指向库内 ESM 源 `node_modules/vuedraggable/src/vuedraggable.js`（具名导入 `h/defineComponent/nextTick`）。

### P1 跨租户读取（后端深审，已回码坐实）

`get_user_form_data`（`GET /system/user/{id}` 表单回显）只有**数据范围**判据、**没有租户谓词**：
`resolve_data_scope` 的"全部数据"分支对任何 uid 都放行。而 `edit_user`（2210）与 `delete_user`
都已有 `tenant_allowed`——**读侧是唯一漏网点**。租户管理员据此可读取他租用户的（掩码）昵称/手机号
与**真实** role_ids / post_ids / dept_id（用户归属可枚举）。

修法：在 `del_flag` 判定之后补同一条 `tenant_allowed(tenant_scope.unwrap_or(0), user_model.tenant_id)`，
返回与"不存在"同形的 404（不泄露"该 id 属于别的租户"）。
**变异实证**：把 `tenant_scope.unwrap_or(0)` 改回 `0`（等价于旧的无判据）⇒ 新用例立刻红，
并打印出 `tenant_id: 9031` 的他租用户整行（含角色/岗位归属），还原后绿。

### P1 平台专属能力漏登记（后端深审）

`monitor:iplocation:` 不在 `PLATFORM_ONLY_PERM_PREFIXES`，而它暴露 `mmdb_path`（服务器文件路径）、
可改下载源并触发**服务端出网**抓取（`POST /system/ipLocation/update`）——与已在表内的
`monitor:cache:` / `monitor:health:` / `monitor:slowSql:` 同类，是平台级运维能力。
修法：前缀表登记（`common/features.rs` 与 `tenant.rs` 两处消费者自动生效：租户不再被发放该菜单）
+ 路由挂 `platform_only_guard`（第二道，`guarded_platform_routes_have_registered_perm_prefixes` 对齐通过）。

**全量测试立刻抓出两处配套缺口（同一契约的第二、第三副本）**：
1. `platform_only_prefixes_match_migration_lists` 红——仓库的硬契约是「**每新增一个平台专属前缀，
   必须同步开一个新迁移（含完整清单）**」，否则走迁移的**新库**不会剔除对应菜单（假入口）。
   补 `m20261125_000001_platform_only_iplocation`（15 项全量清单，按完整前缀清单剔除
   role_id=2 与 tenant_id<>0 的存量角色），并把判据的 `LATEST_SRC` 指向它。
2. `common_role_never_holds_platform_only_menus_on_either_path` 红——菜单 122（IP 库管理）
   仍被种给 role 2（租户管理员模板源）⇒ 新租户会继承"看得见点不进"的假入口。
   上述新迁移即剔除它（种子不动，治理在迁移里做，与 m20261026_000003 同款）。
3. 迁移注册表还要求 `pub mod` 按**字典序（时间序）**，首次追加到文件末尾被判红 ⇒ 按序插入。

### P2 匿名化的残留标识（后端深审）

`anonymize_user_locked` 清了 password/login_ip/邮箱等，但漏了三个字段：
- `scim_external_id`——**外部 IdP 的稳定标识**：留着等于给"已注销"的人留一把可重新关联的钥匙
  （SCIM 再同步按 externalId 匹配到该行即恢复身份），也是 GDPR 意义的可再识别信息；
- `login_date`（最后登录时间）、`country_code`（归属地区）——个人数据。
修法：三处置空 + 同步进 `ERASURE_FIELDS`（对外报告字段清单与实际动作一致）+ 集成测试补三断言。

### P2 门禁三态诚实化（b327 记为"另案"的 6 条误判）

**症状**：全量门禁固定有 6 把 e2e 判据 FAIL，b327 人工归因为"环境缺位（缺测试账号）"。

**根因**：`tests/e2e/test-config.mjs` 在模块加载期 `throw`（缺 `STEPBY_TEST_USER/PASS`），
node 以 **exit 1** 结束，而 `run-gates.py` 的三态约定是 `0=PASS / 1=FAIL / 2=UNRUN`
⇒ **"没跑成"被记成"判据失败"**。每轮靠人工解释，真回归就混在这 6 条噪声里。

修法：缺凭据时打印原因并 `process.exit(2)`（UNRUN，整体退出码仍非零 ⇒ 不会把"没跑"伪装成干净）。
实测该子集从 **6 FAIL** 变为 **0 FAIL / 7 UNRUN**（actgate/actsynth/backendlog/operlog/endpcov/clickfail/perfthrottle）。

**这条改动的直接收益**：同一子集里 `backendlogsynth` 由 FAIL 转 PASS——回码发现它**不是**环境问题，
而是允许表里一条 `producer` 锚点腐化：锚点写的是 `like_escape(n)`，而 b309 已把该调用改成
`like_contains(n)` ⇒ 条件型豁免退化成"永远验不过"。**b327 把它误判成环境缺位而放过**。
修锚点后自检 103 条全过。

## 三、同类横向检索（四维度）

| 维度 | 检索键 | 命中与判定 |
| --- | --- | --- |
| 同一判据 | `import * as … from '@element-plus/icons-vue'` | 2 处（菜单/工作台）同缺陷已修；新增扫全仓形状锁；`?catalog` 只剩设计器 |
| 同一判据 | `from 'crypto-js'` 根导入 | 全仓 1 处（lock.ts）已改子路径；无第二处 |
| 同一判据 | `from '@/utils/pdf'` 静态导入 | 全仓 0 处（operlog 早已动态）；审计仪表盘是最后一个 |
| 同一入口 | 用户详情的租户谓词 | `edit_user`/`delete_user` 已有，`get_user_form_data` 补上 ⇒ 三类入口同口径；`assign_user_roles` 等分配面由 b284 覆盖 |
| 同一入口 | `PLATFORM_ONLY_PERM_PREFIXES` | 消费面两处（`features.rs` 发放判定、`tenant.rs` grantable）自动生效；新增路由守卫与前缀表由既有测试对齐 |
| 同一渲染分支 | 图标名解析（编辑器/菜单/工作台） | 三处手写清单 → 单一事实源 `commandIcons.ts`；`Play` 幽灵选项删除 |
| 共享工具调用方 | `ERASURE_FIELDS` | 补齐三字段后，报告契约与实现由集成测试同批断言 |
| 共享工具调用方 | `run-gates.py` 三态 | exit 2 改动影响所有 import test-config 的脚本：实测 5 把转 UNRUN + 1 把真缺陷转 PASS |

## 四、验证

- 后端：`cargo fmt` 干净；`clippy --all-targets --all-features -D warnings` **0 warning**；
  **全量 libtest 2614 passed / 0 failed / 1 ignored**（267s，EXIT 0）——比 b327 起点 2613 多 1 条
  （跨租详情回归用例）。改了 `PLATFORM_ONLY_PERM_PREFIXES` 共享判据 ⇒ 按铁律跑全量，
  首跑红 3 条：2 条真缺陷（见 §二「全量测试立刻抓出两处配套缺口」）+ 1 条并行 flake
  （`upload_chunk::test_chunk_upload_concurrent_complete_is_idempotent` 单跑 2/2 绿，
  与 b327 记录的 `test_alert_rule_crud_chain` 同因：集成测试并行资源竞争）。
- 后端变化面：`tenant_binding_guard`（含新增跨租详情用例 + 变异实证）、`user_erasure` **5/5**、
  `middleware::permission::guarded_platform_routes_have_registered_perm_prefixes`、
  `common::tenant::platform_only_prefixes_match_migration_lists`、迁移注册表 4/4。
- 前端：`vue-tsc --noEmit` **0**；改动面 vitest **16 文件 / 227 例**；
  **全量 vitest 338 文件 / 3123 例全绿**（185s）——比 b327 起点 337/3117 多 1 文件 6 例
  （`commandIcons.guard` 5 条 + 图标扫全仓 1 条），文件数与用例数逐项对得上。
- 构建：`pnpm build:prod` 成功；`check-perf-budget.mjs` **10/10 全 ✅**（首屏 409.7/480、
  全部 JS 1860.7/1950、单 chunk 258.4/300、两枚哨兵各 0）。
- 门禁：环境类子集 **4 PASS / 0 FAIL / 7 UNRUN**（此前 6 FAIL）。

## 五、终态

- 提交顺序：axum `dc519f2`（B1/B2/B3 + 配套迁移）→ vue `0ff311d`（体积回归 + 三处重库 + 门禁三态）
  → 根仓 `9346a70`（台账/CHANGELOG/gitlink）→ 回填与本页 `ac57d8b`（悬挂归档登记）。
- 悬挂：vue 提交触发 lint-staged 备份 `fab1280`，树哈希尺核对（`tree=f5369d0` = HEAD 整树、
  `git diff --name-only` 空输出）后归档为 `3b178e0`（覆盖 209→210 枚，dispositions 记完整 40 位 sha），
  复验 **23 枚、red=[]**。
- 门禁：文档/悬挂子集 16 PASS / 0 FAIL / 1 UNRUN（docdelta 提交后无对象可判，属设计）。
