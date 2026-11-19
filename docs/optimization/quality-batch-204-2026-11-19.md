# 质量批次 b204 台账（2026-11-19）— 门禁判据单一事实源根治 + 跨端可访问性/并发写闸加固

> **起点**：b203 完整收口（根仓 953b341 / axum 8e792f8 / vue 77bf034），三仓 tracked 干净、
> 无 stash、无新增悬挂（vue 15 枚悬挂 WIP 全部在基线 dispositions 内，逐枚回查无独有内容）。
> b204 增量轮（全量浏览器断面仍属 b180，按十轮节奏本轮不跑浏览器面）。
>
> **起点门禁基线**：111 把中 PASS 102 / FAIL 0 / UNRUN 9；UNRUN 全为环境缺位（libtest 的 Redis
> 6379 不通致 401 装载前置失败、helmmatrix/nginx 的 Docker daemon 未起、docdelta/actgate 等），
> 无真红。
>
> **方案分析纪律**：三路深审并行只读，主审逐条回码取证不采信描述；每条立项先做变异实证确认
> "当前可构造假绿/真实缺口"，再选更优方案落地；落地项必带可证伪测试 + 双向变异实证 +
> 级联收口（同类正则/入口/渲染分支全仓扫净）。

## 0 三路深审裁决总览

| 来源 | 结论 | 依据 |
|---|---|---|
| 门禁 agent | **2 真缺陷 + 2 P1**，全部立项 | 同一常量 `SENSITIVE_LIMIT_TIERS` 两把门禁解析口径漂移（F1/F2），主审独立变异实证复现；F4 tenant-audit 基线缺失 fail-open；F5 `on(MethodFilter)` 写法漏采 |
| 前端 agent | 无 P0/P1，3 个 P2 立项 | 函数式 toggle 家族整族逃逸 a11yAriaExpanded 守卫；printTable `window.open(_blank)` 缺 noopener（全仓 10 处唯一）；HeaderSearch 模块级 timer 无卸载清理 |
| 后端 agent | 无 P0/P1，1 个 P2 立项 | 匿名化"读-判断-写"缺原子闸（b129 类），并发重复撤权外部副作用；其余候选均回码证伪或幂等有界 |

**主审独立取证**：门禁 agent 报的 F1/F2/F5 全部用纯 Python 变异脚本在内存中复现（见 §1），
不采信描述；前端 P2-1 回码确认 dashboard 的 toggleVisible 状态在 composable 里（单文件函数体
解析抓不到），据此放弃"函数名含 toggle"的粗糙判据，改用"处理器调用 + aria-label 状态三元 +
模板受控区"三件精确判据；后端 P2-1 确认 UserErasureService 已持有 `Arc<dyn SharedStore>`，
可直接复用 write_guard，无需改构造签名。

## 1 门禁 F1+F2：敏感档位解析口径漂移 —— 抽单一事实源根治

### 1.1 根因（回码取证 + 变异实证）

两把门禁对同一常量 `SENSITIVE_LIMIT_TIERS` 各写一份解析，判据漂移：

- **F1**：`sensitive_route_audit.py::parse_tiers` 旧实现 `seg = body[1]` 从常量名第一次出现
  **扫到文件末尾**，无数组体边界。函数体里任何 `("/system/x", 5, 0.05, "…")` 同形元组都被
  当成"已登记档位"，真正缺档的敏感写路由因此逃过 gaps 报告。
  **变异实证**：数组体内 1 条真档 + 数组体外函数体 1 条同形元组 → 旧实现采到 2 条（误采），
  db_state 实现采到 1 条（正确）。
- **F2**：`db_state_audit.py::sensitive_tier_patterns` 旧实现路径字符类限为
  `[a-zA-Z0-9_/{}.-]*`，含 `:` `+` `@` 等合法路径字符的档位**漏采** → 逃过"是否落库/是否严于
  全局默认"这条**唯一**检查。
  **变异实证**：路径 `/system/foo:bar/doSensitive` → sensitive_route 的 `[^"]+` 能采，
  db_state 的窄字符类采到 0 条（漏采）。

当前真实仓读数：数组体内 67 条、数组体外误采 0、特殊字符路径 0 ⇒ 修复是**纯判据加固**
（不改变当前读数，只防未来假绿）。

### 1.2 方案取舍

| 方案 | 做法 | 结论 |
|---|---|---|
| A（补丁式） | 两把门禁各改一行正则（sensitive_route 加数组体边界、db_state 放宽字符类） | 拒绝：两个副本仍在，下次改一处又漂——F1/F2 的成因正是"两把门禁各写一份"，补丁保留病因 |
| **B（采纳）** | 抽 `scripts/lib/sensitive_tiers.py` 单一事实源，两把门禁只 import | 一处修复、两把门禁永久同口径；新增门禁直接复用。同 b89 `prod_face` / b202 `external_id_owner` 单源化先例 |

**公共判据**：① 采集面严格限定数组体 `&[` … `];`（挡 F1）；② 路径字符类 `/[^"]+`
（保留 `/` 前缀锚定——实测若用裸 `[^"]+` 会把多行元组的理由行 `"修改密码",` 误采为路径，
读数 67→133；`/` 前缀既挡理由行又不牺牲 F2 的特殊字符覆盖）；③ 多行 + 紧凑两格式；
④ 读不出/常量改名/数组体缺失/0 命中一律 `RuntimeError` ⇒ EXIT=2（fail-closed）。

### 1.3 落地

- 新建 `scripts/lib/sensitive_tiers.py`（含 `sensitive_tier_patterns` + 共用 `selftest`）
  和 `scripts/lib/__init__.py`。
- `sensitive_route_audit.py::parse_tiers` 删除自有正则副本，委托公共函数；`db_state_audit.py::
  sensitive_tier_patterns` 同样委托（保留 `src` 参数化接口与全部 FATAL 语义）。
- 两把门禁的 selftest 都调用公共 `selftest`（F1/F2 双向断言只维护一份）；db_state 原有的
  ⑧ 数组体外反控保留。

### 1.4 可证伪 + 同类横向检索

- **双向变异实证**（临时脚本已归档 `_scratch/`）：
  - 去掉数组体边界 → sensitive_route selftest 的 F1 断言精确变红（EXIT=1）；
  - 字符类改回窄白名单 → db_state selftest 的 F2 断言精确变红；
  - 三者还原后全绿。
- **同类横向检索**（四维度）：
  | 维度 | 检索键 | 命中与判定 |
  |---|---|---|
  | ① 同一判据 | `SENSITIVE_LIMIT_TIERS` 解析 | 全仓仅 `scripts/lib/sensitive_tiers.py` 一份活跃判据，其余命中都是 selftest 夹具字符串/注释 ⇒ 已单源化 |
  | ② 同一入口 | `sensitive_tier_patterns` 调用方 | 2 把门禁均委托公共函数，无第二实现 |
  | ③ 同一渲染分支 | N/A（门禁脚本无渲染分支） | — |
  | ④ 共享工具调用方 | 公共 `selftest` | 两把门禁 selftest 都调用，全绿 |

## 2 门禁 F4：tenant-audit 基线缺失 fail-open → fail-closed

- **根因**：`tenant-audit.mjs::gateAgainstBaseline` 的 `if (!baseline)` 分支直接 `console.log`
  + `return`（进程 0 = PASS）。新克隆、基线被误删、在未含基线的分支上跑 CI 时，`cur` 有几条
  都无所谓，永久假绿——与体系内 `e2e_assertion_scan` / `tz_column_audit` / `config_parity_scan`
  的"判据源缺失 ⇒ EXIT 2"口径完全相反。
- **方案**：抽纯判定函数 `baselineVerdict(baseline)` 三态（`UNRUN`/`BAD_BASELINE`/`COMPARE`），
  `!baseline` 改为 EXIT 2（本轮不作数，不是确认有回归的 FAIL），首次建档走显式 `--full`
  （无 `--gate`）通道，两者不混。
- **可证伪**：selftest 加 4 条三态断言；变异 `baselineVerdict(null)` 返回 COMPARE → selftest
  精确变红（"期望 UNRUN，实际 COMPARE"），还原绿。

## 3 门禁 F5：sensitive_route_audit 漏采 `on(MethodFilter)` 写法

- **根因**：`method_call` 正则只认 `method(` 形态，axum 合法的
  `.route("/x", MethodRouter::new().on(MethodFilter::DELETE, h))` 里方法名是大写枚举、后跟逗号，
  整条漏采 ⇒ 无自有档位的敏感 DELETE 路由不进 gaps（b200 只修了链式/全限定名，这一支残留）。
  当前仓 `grep .on(MethodFilter::*)` 0 处 ⇒ 4 条挂账里唯一"当前 0 处但结构缺陷"的，本次连带修。
- **落地**：新增 `method_filter` 正则 `MethodFilter::(get|post|put|delete|patch)`，与 method_call
  并集去重；selftest 加合成正控 `/zz/synth/unlock/methodfilter/{id}`。
- **可证伪**：变异去掉 method_filter 识别 → selftest 的 F5 断言精确变红（"F5 MethodFilter 被抓:
  False"），还原绿。

## 4 前端 P2-1：函数式 toggle 家族整族逃逸 a11y 守卫（连带修 5 处）

- **根因**：`a11yAriaExpanded` 守卫的 `SELF_NEGATION_RE` 只认模板内联 `x = !x`，而函数式
  `toggleXxx()` 的状态取反写在 `<script>`（甚至 composable）里，单文件模板扫描看不到 ⇒
  整族逃逸。
- **方案取舍**：① "函数名含 toggle" 不能作判据（全仓 14 处里 toggleTheme/toggleEditing/
  toggleFullscreenView 都不是 disclosure，实测误报 lock.vue 的 handleUnlock+loading）；
  ② **三件精确判据**（采纳）：点击处理器调用 + `:aria-label` 状态三元 `X ? a : b` + 模板存在
  `v-show/v-if` 由 X 控制的区域，且处理器名含 expand/collaps/visible/show/hide 语义。
- **连带修复**（同类横向检索结果，5 处全部补齐）：
  - `components/TaskProgress/index.vue:17` `:aria-expanded="!collapsed"`
  - `components/TreePanel/index.vue:40` `:aria-expanded="isExpandedAll"`
  - `components/TreePanel/index.vue:61` `:aria-expanded="!collapsed"`
  - `views/dashboard/index.vue:64` `:aria-expanded="element.visible"`
  - `views/dashboard/index.vue:81` `:aria-expanded="element.visible"`
  （其中 TreePanel 2 处是新判据上线后真实树扫描**新抓出**的同类漏网，原 agent 只报了
   TaskProgress + dashboard 3 处——正是"修一处连带扫描全类"的价值实证）
- **可证伪**：守卫加合成双向用例（函数式缺/已声明 + loading 非 disclosure 防护）；变异让
  `handlerCallName` 恒返回 null → 守卫精确变红（"函数式 toggle 缺 aria-expanded：期望 1 处实得
  []"），还原绿。采集面从 4 处扩到 8 处、违规 0。

## 5 前端 P2-2 + P2-3：printTable noopener + HeaderSearch 卸载清理

- **P2-2**：`utils/printTable.ts` 的 `window.open('', '_blank', 'width=1024,height=768')` 是
  全仓 10 处 `window.open(_blank)` 唯一缺 noopener 的（其余 9 处都是 `noopener,noreferrer`）。
  修：features 加 `noopener`。因 `blankNoopener.guard.test.ts` 只扫模板标签、不覆盖 JS 通道，
  **新建** `windowOpenNoopener.guard.test.ts` 扫全 `src` 的 `.ts/.vue`，用括号平衡解析第三参数，
  带合成双向 + 刀口活性（566 文件 / 10 处 _blank / 违规 0）。同步更新 `printTable.test.ts`
  的精确字符串断言为 `expect.stringContaining('noopener')`（受影响处一并修）。
  **可证伪**：变异删掉 noopener → 新守卫精确变红并点名 `printTable.ts:174`，还原绿。
- **P2-3**：`components/HeaderSearch/index.vue` 的模块级 `dataSearchTimer` 只在新查询时 clear，
  无 `onBeforeUnmount`。修：卸载时 clearTimeout + `dataSearchGuard.invalidate()`，与
  CommandPalette 既有清理口径对齐（弱 P2，触发条件苛刻，改动小）。

## 6 后端 P2-1：匿名化读-判断-写缺写闸

- **根因**：`UserErasureService::anonymize_user` 的"load_target → is_anonymized → 撤权
  （全量 SSO token 吊销出站）→ 字段置换事务提交"无互斥。并发两次都读到"未匿名化" ⇒
  各自执行撤权外部副作用与审计（结果幂等但副作用有界重复，b129 类）。
- **方案**：`write_guard.rs` 新增 `erasure_key(user_id)`（按目标用户分片）；公开方法只留
  `ensure_mode`/`ensure_platform_operator` 两个纯守卫（快速失败不占锁），随后
  `with_write_guard` 包裹整窗，核心逻辑抽到 `anonymize_user_locked`（只允许公开入口调用）。
  TTL 60s（含出站吊销，比 PAT 30s 长），失败/占用由 with_write_guard 统一 fail-closed。
- **可证伪**：新增形状锁单测 `anonymize_user_is_the_only_entry_into_the_erasure_guard`（闸内实现
  只 1 处调用、只抢 1 次锁、键按用户分片、守卫早于抢闸、抢闸早于闸内实现）——
  cargo test 2/2 绿。变异去掉写闸 → 形状锁精确变红（`assertion failed: 匿名化写闸只允许抢一次`，
  EXIT=101），还原绿——**已完成实证**。
- **同类横向检索**：全仓 `with_write_guard` 调用方（pat/dept/recording/chunk）逐一确认各自 key
  分片正确，匿名化复用同一机制，无第二套自研锁。

## 7 判定不落地 / 挂账

- 后端 `rules_for_roles` 读侧无租户谓词（P2，纵深防御缺口，当前调用链有两道兜底不可触发）、
  匿名化预检 count 失败按 0（P2，口径失真非守卫）、SCIM create 并发撞键 500（b203 已挂账）、
  免打扰时区口径（P2，大工程）——均维持挂账，不升格。
- 门禁 F3（BOM 失配残留）、F6（e2e 行尾注释例外名）——当前 0 触发，按 b201/b203 惯例记挂账。
- 全量浏览器断面仍属 b180（Redis/Docker 缺位），如实登记不补跑。

## 8 变化面验证（本轮增量，每十轮全量）

| 判据 | 读数 |
|---|---|
| 门禁基线（起点） | PASS 102 / FAIL 0 / UNRUN 9（UNRUN 全为 redis/docker/browser 环境缺位） |
| 门禁六把（dbsynth/senitsynth/tenantsynth/dbstate/sensit/tenant） | 全 PASS |
| 双向变异实证 | 门禁 F1/F2/F4/F5 + 前端 P2-1/P2-2 + 后端 P2-1 **全部变红-还原绿**（7 项，逐项 EXIT≠0→0） |
| vue-tsc | 类型债持平 0（基线 0），探针 2 条全命中 |
| 前端全量 vitest | 290 文件 / 2819 测试全绿（较 b203 的 289/2813 多 1 文件 6 测试＝新建 windowOpenNoopener 守卫） |
| 文档六把门禁 | heading/entryglue/dupdoc/docnum/mdtable/nclaim + docdelta 全 PASS |
| EOL 门禁 | eolsynth/eolcheck 全 PASS（编辑过程中 5 个 CRLF 文件已按 .gitattributes 归一为 LF） |
| cargo check --lib | EXIT=0 |
| 后端单测 | user_erasure_service::tests 2/2 绿 |

> 注：本轮虽是增量轮，但因改动了 a11y 守卫判据 + 多个组件模板 + 新建全 `src` 扫描守卫，
> 按 b203 教训（改共享刀口必须全量验证级联）仍跑了前端全量 vitest，不以"只测变化面"省略。

## 9 提交与终态

- **提交**：stepby-axum **`35b5c3b`**（2 文件 +96：erasure_key + 写闸包裹 + 2 形状锁单测）；
  stepby-vue **`e9eec47`**（8 文件 +250−3：5 处 aria-expanded + a11y 守卫函数式判据 +
  新建 windowOpenNoopener 守卫 + printTable noopener + HeaderSearch 卸载清理；lint-staged
  eslint+prettier 已跑，格式化后 21/21 + EOL 门禁复验绿）；根仓（3 门禁脚本 + lib 模块 +
  台账 + 悬挂基线 + gitlink）。
- **门禁数**：111 把不变（本轮未新增门禁，测试加到既有 vitest 面与公共 selftest）。
- **悬挂**：提交 vue 时 lint-staged 留 1 枚 WIP `5389967`（父 77bf034）。回查其含全部 8 个
  改动文件（250+/3-），与最终提交 e9eec47 的 `git diff` 仅 2 文件 16+/16- 的 prettier 折行
  （import 合并 / el-button 属性折行），逐行核对无独有内容丢失。证据已写入
  `dangling-audit-baseline.json::dispositions`（vue 15→16 枚），`--update-baseline` 落库成功，
  复检 red=[]、dangaudit PASS。`git gc --prune` 属不可逆人工裁定，不执行。
- **三仓干净**：提交后 vue / axum 工作区干净；根仓 gitlink 指向 vue `e9eec47` / axum `35b5c3b`
  （提交后 `git ls-tree` 核验）。

### 9.1 十轮全量轮追加提交

- **全量抓出的回归修复**：axum `9b60c02`（pwd_policy 豁免键随方法重命名 + cargo fmt）；
  vue `ae5b451`（printTable 撤回 noopener 恢复打印功能 + 条件型 opener=null 豁免守卫 +
  U19 判据适配带参调用）。两者都是"变化面测试抓不到、全量抓出"的真实修复。
- **悬挂追加**：vue `ae5b451` 提交时 lint-staged 留 WIP `5246658`，diff 仅 console.warn
  折行（3+/1-）无独有内容，已带证据归档 dispositions（vue 16→17 枚），复检 red=[]。
- **终态 gitlink**（全部提交完成后）：vue `ae5b451` / axum `9b60c02`，根仓 `git ls-tree` 核验一致。

## 10 十轮全量断面（本轮按节奏执行，抓出并修复 2 类真实回归）

> 起点环境：Redis/Docker 均不可用（111 把中 UNRUN 9）。本轮先启动 Docker Desktop →
> compose 容器自动拉起（stepby-redis/prod、postgres、mysql、backend、frontend 全 healthy，
> Redis `PONG`），把"环境缺位"转化为"真实可跑"，再按十轮节奏执行完整断面。

### 10.1 后端全量 libtest —— 抓出 1 处形状锁连带回归

- 首次全量 `cargo test --workspace --lib`：**2384 passed / 1 FAILED**（EXIT=101）。
- 唯一失败 `common::pwd_policy::password_write_sites_must_record_pwd_age`：
  `未登记口令年龄的改密路径 ["user_erasure_service.rs:anonymize_user_locked"]`。
  根因：b204 把匿名化写密码的逻辑从 `anonymize_user` 抽到 `anonymize_user_locked`，
  而 pwd_policy 形状锁的豁免表按**函数名**登记（`nearest_fn`），键还是 `anonymize_user`
  ⇒ 锁误报。这是**变化面测试抓不到、只有全量能抓**的连带回归。
- 修复：豁免键改为 `anonymize_user_locked` + 理由注明方法重构来路；cargo fmt 同步归
  （fmt 亦因新增代码格式不合规在门禁全量报红，一并修复）。复验：**2385 passed / 0 failed**
  （EXIT=0）、fmt PASS。提交 axum `9b60c02`。

### 10.2 全量 e2e 四断面 —— 抓出 1 处真实功能回归 + 2 处判据腐化

- **环境**：重建 embedded + prod 双产物（含本轮所有前端改动），用 embedded 后端 :8080
  启动（`/health` db UP / redis UP / status UP，产物预检"新鲜且与服务一致"）。
- **a11y-full**：EXIT=0，71 条路由全 PASS、"未发现无障碍问题"——本轮 a11y 改动真实验证通过。
- **main.mjs 三段全量**（`--shard=1/3`、`2/3`、`3/3` 串行，SQLite 档不并发）：
  - 首轮 S1 EXIT=1，4 个失败：U19 isRelogin（used=false）、U5+U14 综合（9/10，U19 连带）、
    F52 打印弹窗（弹窗行数=0）×2。
  - 逐条回码取证：
    - **F52 是本轮引入的真回归**：b204 给 `printTable.ts` 的 `window.open` features 加了
      `noopener` ⇒ Chromium 建无 opener 上下文，`document.write` 写不进内容 ⇒ 打印弹窗空白。
      探针实验（撤回 noopener 重建产物后独跑 F52）：弹窗行数=2、EXIT=0 ⇒ 坐实因果。
    - **U19 是预先存在的判据腐化**：判据钉死 `enqueue401Request()` 空参字面，而 d14f88c
      (b186-b187) 给队列加了 traceId 参数 ⇒ 调用变 `enqueue401Request(traceId)`，判据恒红。
      b180 断面（早于 b186）该条 PASS，证明与本轮改动无关。
  - **修复**：
    - printTable.ts 撤回 features 里的 noopener，安全改由代码层 `printWindow.opener = null`
      保证（该行本就存在且 printTable.test.ts 有断言）；windowOpenNoopener 守卫改为
      **条件型豁免**：登记文件 + 源码确有 `opener=null` 才放行，其它 9 处外部 URL 窗口仍强制
      noopener；加豁免击穿反控（删 opener=null 即变红）。
    - main.mjs U19 判据改为匹配带参调用 `enqueue401Request(`（排除 `function` 定义），
      数组合样本验证：当前代码 true、删调用点 false（可证伪）。
  - **修复后全量复跑**：S1 **EXIT=0**（U19 used=true、U5+U14 10/10、F52 弹窗行数=2）、
    S2 **EXIT=0**、S3 **EXIT=0**；三段合计 1498 PASS / 0 FAIL。
  - 中途遇到一次 S2 "产物陈旧"预检 EXIT=2（归一 CRLF 刷新了 printTable.ts 的 mtime）：
    重建产物刷新新鲜度后重跑通过——预检正确拦住了"源码比产物新"的假验证。
- **deep-e2e**：**EXIT=0**，98 模块 / 1444 检查 / 0 失败（耗时 2737s）；SKIP 31 < 基线 32
  （覆盖变好，提示可收紧；`--update-skip-baseline` 需带环境变量且会重跑全量，本轮未强改基线，
  deep 本体 EXIT=0 已坐实）。首轮并发跑时 M17 出现 75 条 `net::ERR_NETWORK_CHANGED`
  （脚本自判"环境性网络中断，本轮不作数"），串行重跑后 0 失败——印证配方"SQLite 档不并发"纪律。
- **全量闸门补跑**（全部从 UNRUN 转实跑）：
  | 门禁 | 结果 | 说明 |
  |---|---|---|
  | helmmatrix / nginx | PASS | Docker daemon 起后 |
  | perfthrottle | PASS | 浏览器 weak-net 断面 |
  | actgate | PASS (356s) | 首轮 180s 预算不足假 FAIL，给足后绿 |
  | backendlog | PASS | 须喂完整窗口 `--since=05:02Z --until=06:53Z`：3389 条 / 74 WARN-ERROR 全登记 / 0 未命中；默认尾部窗口会误判 10 条"未命中"，是喂参问题非产品缺陷 |
  | operlog | PASS | `STEPBY_OPER_SINCE=05:00Z`：815 操作 / 123 失败全登记 / 0 未登记 |
  | endpcov | 保持不作数（UNRUN 性质） | 本轮 deep 窗口(11-19 06:05..06:51Z) ≠ 基线窗口(11-08)，跨窗口对账违反判据 FATAL；`--update-baseline --operlog` 被棘轮正确拒绝（未触达 105 > 基线 102，新增 3 条均为 `other-suite` 由 main 段覆盖）。不放宽棘轮、不改基线，如实登记 |
  | libtest / fmt | PASS（修复后） | 见 §10.1 |
- **全量断面总计**：main 1498 PASS / deep 1444 PASS / a11y 71 路由全绿 / vitest 2819 / libtest 2385 —— 全绿，唯一不作数项为 endpcov（窗口跨轮，判据正确拒绝）。

### 10.3 全量抓出回归的同类横向检索

| 维度 | 检索键 | 命中与判定 |
|---|---|---|
| ① 同一判据 | `password` 写站点豁免按函数名 | 全仓仅 pwd_policy.rs 一份豁免表；重命名方法必须同步键——已修并加理由 |
| ② 同一入口 | `window.open(_blank)` 全部 10 处 | 9 处外部 URL 强制 features noopener；printTable about:blank 走代码层 opener=null 条件豁免，逐一判定无漏网 |
| ③ 同一渲染分支 | 打印弹窗 document.write | 仅 printTable.ts 一处，探针实证 opener 安全性与功能兼得 |
| ④ 共享工具调用方 | main.mjs U19 判据 | 只此一处，改后数组合样本双向验证 |

