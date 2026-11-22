# 质量优化台账 b257（2026-11-22）

## 1 起点与基线

- 起点：根仓 `4554808` / stepby-axum `8a97b7b` / stepby-vue `daf81b8`；三仓 tracked 干净、无 stash、gitlink 逐字符一致；悬挂审计 18 枚全在基线、无新增。
- 本轮性质：**第 30 个质量轮（全量触发轮，距 b247 第20轮全量恰好 10 轮）**——按「每十轮一次全量」规则跑全量。三路深审（前端交互/后端并发/门禁判据）并行后台运行，前端与门禁路报告回读、后端路报告回读；结论一律主审亲自回码 + 合成夹具坐实，不采信摘要。
- 全量起点基线：
  - 全量门禁（`_b257_baseline.json`）：PASS 106 / FAIL 1 / UNRUN 7（共 114）——唯一 FAIL `cfgstruct` 是**预先存在的门禁判据缺口**（把 run-gates 文本日志 `.json` 当坏 JSON），7 UNRUN 全是环境类（docdelta 无未提交 md、actgate/perfthrottle 需浏览器、backendlog/operlog/endpcov/clickfail 需在线服务），按 b254 口径"证不了"非 FAIL。
  - 全量 libtest（`_b257_libtest_full.log`）：**2478 passed / 0 failed / 1 ignored**（Docker Redis 7 环境正常，比 b247 断面 14 个 SSO 环境失败更干净）。
  - 全量 vitest 起点（`_b257_vitest_full.log`）：321 文件 / 2985 pass / **1 FAIL**——`activatedEvents.guard.test.ts` 报 `notification.ts:155` 的 `reconnectFailed` 订阅未经守卫（b255 引入、b255 只跑变化面 vitest 未触发全量）。
- 立项：**4 项**——F1（P2 前端 apiCache 显式失效在途竞态）、F2（P2 前端守卫豁免表漏更新回归）、G1（P2 两把 SQL 门禁 workspace 成员硬编码）、G2（P2 门禁 cfgstruct 文本日志误报）。后端深审 0 立项。

## 2 深审结论汇总（逐条回码判定）

- **前端路**（已回读）：报 1 项 P2 坐实——`apiCache` 显式失效函数不处理在途 Promise（与 b253 会话边界同族漏网）。其余 8 个方向（async onMounted 竞态、emit 无订阅者、401 队列、WS 生命周期、定时器配对、表单校验假入口、i18n/暗黑/a11y、分页边界）逐段回码无坐实缺陷。
- **后端路**（已回读）：0 立项。逐点核验读-判断-写、fail-open、tenant_scope、批量 N+1、资源闸、分片状态机、spawn 守卫、字符串切片/溢出、事务边界——全部已单源化+形状锁钉死或已定性豁免。项目在第 30 轮呈极高防御密度。
- **门禁路**（已回读）：报 2 项 P2。① e2e_assertion_scan 的 record 判据位派生只认 `function record(...)`（漏箭头/import 形态）——**主审回码降级不立项**：全仓 e2e 的 record 全是 `function` 定义，真树无受害者，且改法要重构判据位派生逻辑有误伤风险（b238 判例）。② 两把 SQL 门禁 workspace 成员硬编码——**立项 G1**，但改法取"零风险折中"（接 `workspace_crate_roots` 派生成员根，不碰文件过滤逻辑），当前派生集合逐字符兼容、无当前受害者但封住结构开口（同 b243 缓存键加固判例）。
- **全量轮暴露的预先问题**：cfgstruct FAIL（G2 立项）、vitest 守卫失败（F2 立项）——均为变化面轮测不到、全量轮才暴露，正是全量触发轮的价值。

## 3 立项实施与四维度同类横向检索

### F1（P2）apiCache 显式失效在途竞态（前端）

- **根因**：b253 只给 `clearAllApiCache()`（会话边界入口）加了 sessionEpoch++，两个非会话显式失效入口漏处理：① `invalidateApiCache(key)` 只调 `removeEntry`（只删 cacheMap 清 timer，**不删 pendingMap**）——某 key 有在途请求时（只在 pendingMap、尚无 cacheMap 条目），失效后立即再调命中旧 pending 直接复用 ⇒ **刷新按钮空操作**（部门树 `refreshDeptTree` 真实受害者）。② `invalidateByPrefix` 只遍历 cacheMap 的 key，纯在途 key 不在范围 ⇒ 同样漏删。③ 两者不递增代次 ⇒ 在途旧响应 resolve 后写回缓存污染 TTL（配置改完拿旧口令）。
- **修法（更优方案判定）**：agent 建议升格 sessionEpoch→全局 cacheEpoch（三入口都递增，作废无关 key 在途回写，下次读回填、安全），另建议按 key 细粒度 version map（更精确但三表同步复杂度高）。选前者：保留 `sessionEpoch` 变量名（b253 测试注释沿用），语义升格为通用缓存代次；三入口统一递增；`invalidateApiCache` 补 `pendingMap.delete(key)`；`invalidateByPrefix` 遍历面扩到 `cacheMap.keys() ∪ pendingMap.keys()` 并改用 `removeEntry`（幂等清 timer）。这是对 b253 单一事实源的最小一致扩展，零误伤无关 key 的正确性。
- **四维度同类横查**：
  - ① 同一判据：缓存失效入口全仓仅 3 个（invalidateApiCache/clearAllApiCache/invalidateByPrefix），全部纳入；回写/清理判据 `sessionEpoch === epochAtStart` 是单一事实源，未改。
  - ② 同一入口：失效函数调用方 config/menu/user/store.user 全部核对，均为"改后失效"正确用法，无需连带。
  - ③ 前端渲染分支：无。
  - ④ 共享工具：`cachedApi` 的 pending 去重语义未改（只补失效入口的删除），b253 会话边界测试 1 例原样通过。
- **验证**：apiCache.test.ts 22/22（新增 2 例：在途失效后必须出网 mock 计数 2、旧响应不写回）、全量 vitest 2988/2988；变异实证（去掉 invalidateApiCache 的 pending 删除+代次 ⇒ 新增用例红、恢复绿）。

### F2（P2）activatedEvents 守卫豁免表漏更新（前端回归）

- **根因**：全量 vitest 起点失败 1/2986——`notification.ts:155` 的 `reconnectFailed` 订阅被 `activatedEvents.guard.test.ts` 报"缓存页订阅未经守卫"。守卫的 EXEMPTIONS 表已豁免同文件 open/close/notice/operLog/system 五条（理由一致：pinia store 无组件生命周期），b255 新增第六条订阅时漏登记豁免。b255 只跑变化面 vitest（notification+websocket 47/47），未触发全量守卫测试。
- **修法（更优方案判定）**：候选 A 加第六条豁免（与同文件五条同构）；候选 B 把订阅包 guard——否决（store 无 onActivated，guard 是空操作，引入假守卫反而丢失耗尽态）。选 A，理由逐字自足（全局重连状态标记供 App 横幅+通知中心读取，open 时双向清标记）。这不是"改测试洗绿"——守卫有面自证（站点 11/经守卫 2/豁免 9 由扫描自打，非硬编码），豁免是结构性正确分类补全。
- **四维度同类横查**：
  - ① 同一判据：EXEMPTIONS 表是守卫的唯一豁免判据，本处补第六条，其余五条与布局/TaskProgress 的豁免语义核对无同类漏网。
  - ② 同一入口：`auditActivatedEventSites` 全仓唯一消费方是守卫测试本体，已复验。
  - ③ 前端渲染分支：WsReconnectNotice 是 App 级组件（非缓存页），不涉及。
  - ④ 共享工具：`muteNonCode`/`topLevelArgs` 等共用扫描原语未改。
- **验证**：守卫测试 11/11（豁免 8→9、面自证通过）、全量 vitest 2988/2988。

### G1（P2）两把 SQL 门禁 workspace 成员硬编码（门禁）

- **根因**：`pg_placeholder_scan.py:71` `ROOTS=["src","migration/src","governance/src"]` 与 `dialect_audit.py:1098` `for sub in ("stepby-axum/src",...)` 硬编码三目录。当前 Cargo.toml 成员恰为 `["governance","migration"]` 都在清单内 ⇒ **真树无受害者**；但新增成员 crate 会静默漏扫裸 `?`/方言 SQL，报告照打"零违规"。项目另有 4 把零容忍门禁（rust_hygiene/iflet_ok/placeholder_flag/metrics_doc）已接 `prod_face.workspace_prod_rust_files()` 单源——这两把漏接。
- **修法（更优方案判定）**：候选 A 直接换 `workspace_prod_rust_files`（但它会过滤测试专用文件，而这两把靠 `walk()` 扫全部 .rs + 内部 in_cfg_test 逐点豁免，语义会变，有误伤风险）——否决。候选 B 换 `workspace_crate_roots` 派生**成员根目录**，保留原 `walk()` 与文件过滤逻辑：**零误伤**。选 B。pgscan `ROOTS` 改为从 `workspace_crate_roots(AXUM)` 派生（当前 `["src","governance/src","migration/src"]` 与原集合逐字符一致）；dialect main 的 `for sub` 改为遍历派生 crate 根下的 `src`。
- **四维度同类横查**：
  - ① 同一判据：硬编码三目录全仓 grep 仅此两处（其余 4 门禁已用 workspace 单源），无第三处。
  - ② 同一入口：`workspace_crate_roots` 调用方共 6 处（prod_face 内部 + 本轮两把 + 原 4 把的单源上游），本处只新增调用方未改单源。
  - ③ 无 UI。
  - ④ 共享工具：两把门禁的 selftest / 真树 / 变异实证均通过，级联无回归。
- **验证**：合成 workspace（Cargo.toml 加 `newcrate`）派生 roots 含 newcrate（硬编码不含）——证伪"新成员漏扫"；pgscan selftest 23 组 + 真树 0 违规、dialect selftest 29 类 + 真树 659 文件 0 FINDING（与改前逐字符一致）。

### G2（P2）cfgstruct 把门禁文本日志当坏 JSON（门禁，预先问题）

- **根因**：全量门禁起点唯一 FAIL。`config_structure_audit.py` 的 walk 采集所有 `.json`，但 run-gates `--log xxx.json` 写的是**文本日志**（首行 `# interpreter=...` 固定自打前缀，run-gates.py:1941），被 .gitignore `/_b[0-9]*` 排除、是验证留证非配置。b252/b253 的同类日志早已在报（说明非本轮引入），本轮 `_b257_baseline.json` 让它从 4 条变 5 条。
- **修法（更优方案判定）**：候选 A 按文件名 allow 表（名单补丁，违反 b194"按事实派生"，未来新日志名还会漏）——否决。候选 B 让 run-gates 输出真 JSON（改动大且历史日志已存在）——否决。候选 C **按内容事实**：.json 首行 `# interpreter=` 即门禁日志，跳过 json-shape/parse（合法 JSON 配置不可能以此开头，零误伤）——选 C。
- **四维度同类横查**：
  - ① 同一判据：根目录 `_` 开头日志扩展名统计——门禁日志只产 `.json`/`.log`/`.stdout`，后两者不在 CFG_EXT 采集面；`.yml`/`.md` 门禁日志 0 个，无同类。
  - ② 同一入口：json 分支唯一，`_first_line` 单源未改。
  - ③ 无 UI。
  - ④ 共享工具：无。
- **验证**：selftest 8 类含新增正负控（门禁日志不报 / 真坏 JSON 仍报）、真树 cfgstruct 从 EXIT=1 转 EXIT=0；变异实证（退化豁免 ⇒ 日志夹具被误判、selftest FAIL）。

## 4 挂账与证伪

- 门禁路报的"e2e record 箭头/import 形态漏判"：**降级不立项**——全仓 e2e record 全是 `function` 定义，真树无受害者，改法需重构判据位派生（有误伤风险），按 b238 判例不制造防御性改动。
- 部署三项（Helm RWO / scheduler env / RUST_LOG）沿用挂账（需改后端 config+Helm+文档，全量轮不塞）。
- 7 个 UNRUN 门禁全是环境类（浏览器/在线服务/无未提交 md），按 b254 口径"证不了"非 FAIL，不为凑绿去启浏览器/服务。
- 长期挂账维持：SSO consent ticket DEL 失败仅 WARN、WS 心跳只发不探、Pagination 双请求、password 策略、AK 签名不含 query、配置 clamp、cancel-after-commit 窗口、status 值域全仓约定、i18n 静态语言包。

## 5 验证汇总（全量触发轮）

| 项 | 命令 | 结果 |
|---|---|---|
| 全量 libtest（起点） | `cargo test -j4 --workspace --lib` | 2478 passed / 0 failed / 1 ignored |
| 全量 vitest（起点） | `npx vitest run` | 2985 pass / 1 FAIL（F2） |
| F1+F2 针对性 | `vitest apiCache + activatedEvents.guard` | 33/33 |
| F1 变异 | 退化 pending 删除+代次 ⇒ 新增用例红 | 非虚锁 |
| F2 全量复验 | `npx vitest run`（修改后） | 321 文件 / **2988 passed / 0 failed** |
| G1 门禁 | pgscan selftest + dialect selftest + 真树 | 23 组 / 29 类 / 0 违规 / 0 FINDING |
| G1 证伪 | 合成 workspace 加 newcrate ⇒ 派生 roots 含它 | 封住结构开口 |
| G2 门禁 | cfgstruct selftest + 真树 gate | 8 类 / EXIT=0（起点 FAIL 转绿） |
| G2 变异 | 退化豁免 ⇒ 日志夹具被误判、selftest FAIL | 非虚锁 |
| 类型/lint/格式 | vue-tsc / eslint / prettier（改动文件） | 0 / 0 / 全合规 |
| 全量门禁终点 | `run-gates.py --log _b257_final.json` | **PASS 108 / FAIL 0 / UNRUN 6**（617s） |

**说明**：本轮为全量触发轮，全量 libtest 与 vitest 均已跑；全量门禁起点 106 PASS/1 FAIL/7 UNRUN → 终点 **108 PASS / 0 FAIL / 6 UNRUN**（G2 修掉唯一 FAIL cfgstruct；docdelta 因本轮有未提交 .md 台账而可判从 UNRUN 转 PASS）。6 UNRUN 全是环境类（actgate/perfthrottle 需浏览器、backendlog/operlog/endpcov/clickfail 需在线服务），按 b254 口径"证不了"非 FAIL。前端 vue-tsc/eslint/prettier 全绿。axum 无代码改动，clippy/fmt 在本轮全量门禁中已跑（EXIT=0）。Docker Redis 7（stepby-redis）供 libtest，测完 shutdown 恢复环境。

## 6 终态回填

- **门禁终态**：起点 106 PASS/1 FAIL/7 UNRUN → 终点 **108 PASS/0 FAIL/6 UNRUN**；唯一 FAIL cfgstruct 已修（G2），其余 6 UNRUN 为环境类。
- **全量测试终态**：libtest 2478/0/1；vitest 2988/0；门禁见上。
- **错误警告终态**：vue-tsc 0 错误 / eslint 0 警告 / prettier 全合规；axum clippy 0 警告 / fmt 0 diff（断面沿用 b256）。
- **改动文件**：根仓 `scripts/dialect_audit.py`、`scripts/pg_placeholder_scan.py`、`scripts/config_structure_audit.py`、`CHANGELOG.md`、本台账；vue `src/utils/apiCache.ts` + test、`src/composables/activatedEvents.guard.test.ts`。axum 无改动。

## 7 悬挂提交处理与提交

- **悬挂分析**：起点 18 枚全在基线（根仓 `4682cf9` 为 b242 amend 旧提交 tree=a05b343 全等；vue 17 枚 WIP/archive 均在归档 ref），无新增。
- **提交序列**：vue（F1+F2）→ 根仓（G1+G2+台账+CHANGELOG+gitlink）。axum 无改动。
- **悬挂处理**：vue 提交 577bec0 时 husky 生成 WIP `8eb35f6`，树哈希 `7213540` 与 HEAD 577bec0 逐字符相同、diff 零输出 ⇒ 钩子未改一字。双父包装 `914fabb`（父=旧 ref 51de1df + 8eb35f6，树=HEAD）挂 `refs/archive/lint-staged-backups`；`--update-baseline` 后 archived 段登记更新、generatedAt 刷新。终点悬挂审计：18 枚全在基线、无新增。
- **终态三仓哈希**：stepby-axum `8a97b7b`（无改动）/ stepby-vue `577bec0` / 根仓 `d4c01c6`（主提交 fix(gates,b257)）。台账自引用哈希由本回填提交记录——本台账无法记录自己所在的回填提交哈希（按惯例）。
