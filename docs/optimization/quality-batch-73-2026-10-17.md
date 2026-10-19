# 批七十三 —— 测试面深度治理：假断言族清零 + 断言工具自身缺陷取证 + 缓存图表空白、排序被丢、保留期漏跑、`/health` 路径泄露、深链畸形请求五类真缺陷根除

> 日期：2026-10-17　范围：`stepby-vue`（产品码 6 文件：`composables/useChart.ts` `composables/useCrudTable.ts` `views/monitor/cache/CacheOverview.vue` `views/monitor/operlog/index.vue` `views/monitor/logininfor/index.vue` + 4 个页面的排序键声明；测试面 `tests/e2e/deep-e2e.mjs` `main.mjs` `e2e/run/runner.mjs` `capture-kit.mjs` `composables/useChart.test.ts` `useCrudTable.test.ts`；文档 `tests/e2e/RUN-RECIPE.md`）/ `stepby-axum`（`repository/sys_notice_read.rs` + 集成测试 6b/6c；轮 15 追加：`governance/src/lib.rs` 策略单一事实源、`migration` 6 个种子迁移改造 + 新增 `m20261017_000001_common_role_grant_erosion`、`initialize::{menu,scim,flow,tenant,tests}`、`migration/src/lib.rs` 与 3 处历史 rustdoc 警告订正）/ 根仓 `scripts/e2e_assertion_scan.py` `scripts/e2e-assertion-baseline.json` `scripts/view_reachability_scan.py` `scripts/view_reachability_selftest.py` `docs/optimization/topic-multitenant-sso-audit-2026-09-23.md`（新增 §8.6）`deploy/README.md`（升级公告）；轮 1-9 后端项（补录）：`src/logger.rs`（层注册顺序 + `IsTerminal` + `build_subscriber` 拆分与双锁）、`src/scheduler/mod.rs`（保留期启动补跑 + SharedStore 标记/抢占键 + `spawn_tracked` + 编译期阈值不变式）、`src/service/sys_backup_service.rs` + `src/repository/sys_backup_log.rs` + `src/initialize/mod.rs`（中断备份启动期收敛）、`src/handler/health_probes.rs` + `src/integration_tests/common_handler.rs`（`/health` 免鉴权端点绝对路径脱敏）、`src/config/settings.rs` + `config/config.toml.example` + `src/integration_tests/mod.rs`（`retention_catchup_on_start` 开关与⑧钳制登记）、`src/integration_tests/{retention_cleanup,sys_backup}.rs`；轮 16：`src/utils/validate.ts`（`toPositiveInt`）+ 五处接线（`useCrudTable.ts` 与 4 个视图）+ `src/utils/{routeParamNumber.guard.test.ts,validate.test.ts}` + `tests/e2e/main.mjs`（F117 + 注册表自检）+ `tests/e2e/deep-e2e.mjs`（M32 出网计数）+ `docs/optimization/switch-catalog-2026-10-05.md`（补 2 项开关登记）
> 主题：用户的指令是"提升项目质量 + 保证每个业务流程和链路都能跑通 + 不允许占位/假功能/mock + 真实循环测试直到没有错误和警告"。本批把火力对准**测试面本身**：先证明"哪些断言其实什么都没检验"，再把它们换成**可对账、可失败**的判据；过程中被真实抓出的产品缺陷一律根因修复，**连断言工具自己的缺陷也纳入取证**（工具静默兜底会把工具 bug 报成产品 bug）。

---

## 一、执行口径（对应用户要求逐条）

1. **深入分析所有项是否有更优方案**：本批的"所有项"= b72 遗留的测试深度债 + 143 features × 86 模块的断言质量。逐项问"这个判据能失败吗？失败说明什么？"，结论直接写进实现（§三）。
2. **每项执行后一并修复有影响的地方**：改 `verifyListLoaded` → 全量复核 20 个调用点的 hint 口径；改 `capture-kit` 上限 → 同步补 `tag` 归因；修 `useChart` → 同步补 4 例回归锁 + 变异证伪；修排序丢失 → 同族 4 个页面一起补键 + 2 个页面回灌表头箭头 + reset 拉回默认。
3. **保证每个业务流程和链路都能跑通**：deep-e2e 全 86 模块分段复跑（§五）+ main.mjs 相关特性 + 九项门禁。
4. **真实实现，零占位/TODO/假功能/mock**：本批 5 个产品缺陷全部改实现（等待容器、按档位分支、值缺失显示占位、排序键回灌），未新增任何"开关绕过"或注释式处理；新增回归锁全部做过**变异证伪**（把实现改回旧写法，锁必须红）。
5. **并行 + 长任务前台阻塞监控**：取证探针（浏览器侧 DOM/请求）与代码修复并行推进；deep-e2e 分段前台直跑，单段超 10 分钟被系统转后台时，前台等待完成通知后读**整份**日志。
6. **完成后核查落地 + 更新测试脚本与所有文档**：§六落地核查 + §七文档矩阵。
7 **预先存在的问题一并修复**（全部为存量，本批修掉）：`--feature` 集合语法只跑首模块、失败请求汇总只打印 4/11 条、`textContent()` 未命中时白等 30s、M84 的"后端忽略排序参数"**假结论**（§3.7–§3.10）；`verifyListLoaded` 容器限域漏传实参（工具 bug 冒充产品缺陷）；`useUnsavedGuard` 基线快照依赖页面自觉；`common` 角色写权限被逐批侵蚀（12 处漂移，§3.11）；主套件 **117 号注册表空洞** + `TESTING.md` 把该洞写成"F117 为设计内 SKIP"的假结论（§3.17）；`gotoDynamicRoute` 名义重试 5 次却对"导航超时"完全不生效、一次抖动吞掉 F58 剩余目标的全部覆盖（§5.2 轮 17 取证，RUN-RECIPE §3.59.15）；保留期清理"错过 03:00 即整日无补偿"、备份日志永久卡 `running`、`/health` 免鉴权端点泄露绝对路径、磁盘日志被 ANSI 污染致按 `request_id=` 聚合失效（§3.13–§3.16）；`switch-catalog` 漏登记 b72 的 `[health].external_probes` 且小节标题"（20 项）"与总览"21 项"自相矛盾；migration crate 7 处历史 rustdoc 警告（此前不在门禁命令覆盖范围内）。
8. **悬挂提交分析**：§九。
9. **修错误与警告后 git**：§十。

## 二、本批的判据标准（写进代码的可失败性要求）

| 反模式（改前） | 为什么等于没检验 | 改后判据 |
|---|---|---|
| `record(M, 'x 行数', n >= 0)` | 接口 500 / 空表 / 表格没挂载全记 ✅ | `verifyListLoaded`：请求被调用 + 响应 <400 + 表格落确定态 + **DOM 行数 === 响应 rows** + 业务下限 `minRows` |
| `record(M, 'x', true, '可见/不可见')` | 两向皆 ✅ | 与后端响应或 DOM 几何对账，或如实 `recordSkip` 并写明条件 |
| 点 Tab 当作"触发请求" | EP **非 lazy** 面板在挂载时就发自己的请求，点击不产生新请求 → 误报"接口未被调用" | 缺省 reload 触发 + `activate` 切面板 + `container: '.el-tab-pane:visible'` 限域 |
| `listHint: /\/x\/list\?/` | axios 入参全 undefined 时**不生成查询串**（实测 `/monitor/online/list` 无 `?`）→ 永远不命中 | 统一 `(\?\|$)` 收尾；同页多面板共用端点时按查询串区分（如登录日志带不带 `userName=`） |
| `isVisible()` 判定抽屉式侧栏收起 | Playwright 的 visible 只看"有无非零盒"，`translate3d(-210px)` 移出视口**仍算可见** | 取 `getBoundingClientRect()` 几何：关闭态 `right<=1`，展开态 `left>=0 且 right>1` |
| `[class*="memory"]` 猜类名 | 页面用 i18n 文案、DOM 无该类 ⇒ 永远 SKIP，真故障也长期隐身 | 卡片**可见文本**锚定 + 必须含数值 |
| `button:has-text("执行")` 找图标按钮 | 行内操作是纯图标 el-tooltip，文案只在 hover 后出现 ⇒ 永远 SKIP | 逐个 hover 行内按钮，要求出现「执行一次」提示 |
| 首行文本变化判定排序生效 | 同名行（admin 占绝大多数）与同秒记录会洗白 | **整列单调性**：按该轮请求真正携带的方向逐行比较 |

## 三、执行明细

### 3.1 真缺陷①：缓存概览两张图表静默不画（`Transition mode="out-in"` × 模板 ref）

- **现象**（探针实证）：`/monitor/cache` 概览卡片渲染出"命令统计/内存信息"标题，但 `canvas=0`、`[_echarts_instance_]=0`、`chart-error=0` —— 两块 420px 纯空白，用户得不到任何解释。
- **根因**：`CacheOverview.vue` 的数据分支是 `<Transition mode="out-in">`，新分支要等旧分支 **leave 动画结束**才插入 DOM；`renderCharts()` 在 `cache.value = data` 后只做 `await nextTick()` + `setTimeout(0)`，此时模板 ref 仍是 `null` → `getChart(commandstats.value!)` 走 `if (!el) return null` 分支 → 旧代码 `if (!cmdChart) return` **直接放弃，且不置 `chartError`**。切换主题时 `watch(isDark)` 再次 `renderCharts`，容器已在 DOM，图才出现——这解释了"空白直到刷新主题"。
- **修复**：
  1. `useChart.ts` 新增 `waitForRef(getEl, timeoutMs)`（轮询到容器进入 DOM 为止，超时返回 `null`）；
  2. `renderCharts` 改为 `getChart(await waitForRef(() => ref.value))`，**两张图各自独立**（旧代码第一张失败就 `return`，会连累第二张——一处失败掩盖两处）；仍拿不到实例才置 `chartError`；
  3. 无数据的图不再留白：`commandStats` 为空 / 缺 `used_memory_human`（SharedStore `local` 档的真实返回）时改渲染 `el-empty` 说明，容器也不挂（避免空等）；
  4. 基本信息卡按档位诚实显示：`dash()` 统一占位，`redis_mode` 缺失时显示后端真实 `mode`（`local`）而不是臆造"集群"，`aof_enabled` 只在明确 `0/1` 时回答"否/是"，网络行缺失显示 `-`（改前是 `kps/kps` 与一片空白）。
- **回归锁**：`useChart.test.ts` +4 例（迟到挂载 / 超时返回 null / `waitForRef`→`getChart` 组合 / 已存在立即返回），其中"迟到挂载"带**控制组**：断言旧写法 `await nextTick()` 确实拿不到节点，否则该锁是虚锁。**变异证伪**：把 `waitForRef` 改回"单次 nextTick"实现 → 2 例转红。

### 3.2 真缺陷②：列头排序被页面重建丢弃（4 个页面缺排序键）

- **现象**（探针实证）：操作日志点「操作日期」→ 请求序列为 `…&orderByColumn=operTime&isAsc=asc` → `…?pageNum=1&pageSize=10` → `…?pageNum=1&pageSize=10`，最终渲染仍是倒序：**用户的排序被自己触发的重建丢掉了**。
- **根因链**：`useCrudTable.getList()` 先 `syncUrlQuery()` 把查询条件写进 URL（`router.replace`）；`AppMain.vue:11` 用 `:key="route.fullPath"` 缓存页面 ⇒ query 变化即**重建组件**；新实例用 `restoreQueryFromUrl()` 回填条件，而它只接受"**初始查询对象里已存在的键**"。`operlog` / `notice` / `alert` / `auditChange` 四页的 `queryParams` 初始对象**没有声明** `orderByColumn` / `isAsc`（`handleSortChange` 是事后挂属性），于是这两个键在重建时被丢弃 → 重建成默认排序重查 → 排序失效。
- **修复**：四页 `queryParams` 初始对象显式声明 `orderByColumn: undefined, isAsc: undefined`；并给 `operlog` / `logininfor` 增加**表头箭头回灌**（从 URL 恢复的排序写回 `defaultSort`，否则 EP 以自身 sortState 轮转，实测第二次点击仍落在同一方向、降序点不出来），`resetQuery` 同时把 `defaultSort` 拉回页面默认，避免"清空排序后箭头仍指上一次排序列、`sort()` 又把它种回去"。
- **复核**：`/monitor/operlog` 点击后请求序列只剩带排序的请求，渲染值升序单调；M84 从"6 处 SKIP（两条基于假结论）"变为 **16 项硬断言全绿**，含 `登录日志 访问时间 asc/desc` 两向单调与 `操作日志 操作日期 asc/desc` 两向单调。

### 3.3 真缺陷③：公告"标记已读"非幂等（后端）

- **根因**：`sys_notice_read.rs::mark_read` 用 `Insert::on_conflict_do_nothing()`（无冲突目标）。sea-orm 在 SQLite 上**不注入 `ON CONFLICT` 子句**（同文件 `mark_read_batch` 早已按 §5.53 改用带目标列版本，单条路径漏改）→ 重复标记直接 UNIQUE 冲突上抛。
- **用户可见后果**：通知中心重复点已读 → `code:400 数据重复` + 后端 `WARN 唯一约束冲突`，而语义上"已读过再标一次"必须静默成功。
- **修复**：统一为 `on_conflict_do_nothing_on([Column::NoticeId, Column::UserId])`（三方言均正确，MySQL 走 ON DUPLICATE KEY polyfill），删除方言分支。
- **回归锁**：`integration_tests/sys_notice.rs` 新增 6b（重复 `markRead?noticeId=` 必须 200）+ 6c（`readUsers/list` 中 admin 恰 1 行）。改前该测试红（400 + WARN），改后绿。

### 3.4 真缺陷④：弹窗脏表单守卫误报（前端，轮 13）

- **根因**：`useUnsavedGuard` 的基线快照依赖每个页面在 `handleAdd` 里记得调 `snapshotForm()`；页面覆写处理器时极易漏调 → 快照停留在上一轮编辑的表单上 → "打开新增、一个字没改、点关闭"弹出"尚未保存"（角色管理/部门管理真机复现）。
- **修复**：`useCrudTable` 在弹窗打开的**下一帧**（`flush: 'post'` + `nextTick`）统一补一次快照——新增/编辑/页面自行置 `open` 三种路径都由挂载点兜底。
- **回归锁**：`useCrudTable.test.ts` 新增 4 例，含**对照组**：编辑态关闭必须弹确认（证明守卫真在工作）；关闭该 watcher 后 2 例转红。

### 3.5 假断言族清零（deep-e2e / main.mjs）

- `ge-zero`（`n >= 0` 恒真）24 处 → 全部改为 `verifyListLoaded` / `readRenderedCharts` / `readSearchHits` / 契约推导的存在性判据，或如实 `recordSkip`；
- `catch(() => record(..., true))`（异常即通过）5 处、`catch(() => true)` 2 处 → 改为 `recordSkip` + 原因，并把状态恢复移进 `finally`（M32.5 网络故障注入此前恢复是 no-op、M32.7 会话过期不重新登录，属于**污染共享状态**的存量缺陷）；
- 伪路由 → 字面 true 的一族（M21/M70/M71）改为真实界面 + **字段级对账**（如抽屉登录账号 === 接口 `userName` === 列表首行；字典类型回显同时校验请求 `dictType` 与 `.el-select__placeholder` 文本 + `is-transparent`）；
- M26「唯一性校验」由 `dialogStillOpen || errorMsg` 改为三段对账：`POST /system/post` 被调用 + 后端确实拒绝（HTTP≥400 或 body.code≠200）+ **提示文案必须包含后端 `msg`**（取证：HTTP 400 走 `errorHub.report('warning')` → `.el-message--warning`，且经 600ms 聚合窗口、存活 5s，只数 `--error` 必然假失败）；
- 常驻门禁：`scripts/e2e_assertion_scan.py` + `scripts/e2e-assertion-baseline.json` 棘轮基线（只允许下降），本批 **158 → 157**；轮 17 修正扫描器自身判据后按新口径重算为 **155**（构成变化见 §3.19，规则本身未放宽）；**轮 18-19 把"页面加载"与"登录取 token"两大家族分别换成 `assertPageLoaded` / `!!adminToken`，终值 0**（快照已重生成，批七十四开工前用独立于扫描器的第二套判据对六文件复核同为 0）。

### 3.6 新增常驻门禁：视图可达性扫描

- `scripts/view_reachability_scan.py`：孤儿 `.vue`（144 视图 0 孤儿）+ `sys_menu.component` 断链（0）+ `Layout`/`ParentView` 哨兵特判仍在；
- `scripts/view_reachability_selftest.py`：注入一个孤儿视图 + 一个假 `component` 到临时副本，断言两条都转红、干净仓库转绿（`SYNTH_OK`）——证明门禁不是虚锁。

### 3.7 断言工具自身缺陷被当成产品失败（必须可归因）

- `verifyListLoaded` 的容器限域分支调用 `page.evaluate((c) => …)` **漏传第二个实参** → `c.replace` 抛错 → `catch` 静默返回兜底对象 → 所有带 `container` 的判据（M28 双面板、M1 已读用户对话框）一律报"表格未落定"。**这是工具 bug 冒充产品缺陷**；
- 修复：补传实参，并把 `evaluate` 异常文本收进 `evalError`，在 `why` 里显式标注"⟵ 断言工具异常，非产品问题"——工具失效必须当场自曝，不允许降级成被测系统的失败；
- 同族加固：未命中的 `locator.textContent()` 会等满默认 **30s**（M47 执行一次一段实测拖到 60s+）→ 统一改为"先 `waitFor` 再取文本 + 显式超时"。

### 3.8 失败请求可观测性缺口（对账前提）

- 旧汇总：每个 hub 只取**最后 2 条**、总量截到 12 行 → 实测"总数 11 / 只打印 4 行"，而门禁判据要求"失败请求与负路径断言逐条对账"，抽样打印使其无法执行；
- 修复：`capture-kit` 单 hub 上限 30 → 200 并暴露 `tag`（M<id> 归因）；`runner` 改为按（模块, 方法, 状态, 路径, 响应体）聚合去重、打印**全部种类 + 重复计数**，并把全量清单落盘 `deep-e2e-net-*.json` 供轮后复核。

### 3.9 `--feature` 集合语法静默缩水

- `runner.mjs` 文档承诺 `--feature=1-20,51`，但 `deep-e2e.mjs` 用 `parseInt` 解析 → `--feature=1,21,70,71,39,47` **只跑了模块 1** 且退出码 0（分片覆盖率被静默高估，台账数字会失真）；
- 修复：deep-e2e 支持单值 / 逗号分段 / 连字符区间；参数解析失败、命中未注册模块号、`--range` 非法 → **退出码 2 当场失败**（三条路径都实测转红）。

### 3.10 存量假结论订正：「后端忽略排序参数」

- M84 注释与 SKIP 文案断言"后端 `sys_logininfor_service.rs:58` / `sys_oper_log_service.rs:66` 把 `order_by_column`/`is_asc` 硬编码为 None，全库没有任何 service 消费 `PageDomain.order_by_column`"。
- 复核为**假**：两表均有 `SORTABLE_COLUMNS` 白名单并经 `sort::resolve_column` + `SortOrder` 落到 repository 的 `order_by`；curl 实测 `loginTime` 升/降首行 `2026-09-30T13:58:27Z` / `2026-10-17T05:25:40Z`，`userName` 升序 admin… 降序 tu…，`costTime` 升序 0,0,0 ——排序确实生效。真正的缺陷在**前端**（§3.2），而当时的探针用了 UI 从不发送的 prop（`accessTime`，实际是 `loginTime`）才得出相反结论。
- 已把假结论从代码注释与 SKIP 文案中清除，并改写成带实测数据的取证记录。

### 3.11 真缺陷⑤：普通角色（common）写权限被逐批侵蚀（种子 vs 运行库 12 处漂移的根因）

- **入口**：全量 86 模块复跑后其余门禁皆绿，唯独常驻门禁 `scripts/seed_diff.py` 由"漂移 0"变 **FAIL：漂移 12**，
  全部形如 `sys_role_menu key=(2, <menu_id>) col=<row>: seed='种子有' -> live='运行库无'`。
- **机械取证**（纯种子库 = 全新空库跑完整 `Migrator::up` + 全部 `ensure_*` 兜底，端口 8094 二次实例）：
  种子 role 2 共 94 行，其中 **12 行是 F 写权限按钮**（`monitor:pat:revoke`、`system:webhook:test-send`、
  `system:webhook:event:edit`、`system:scimgroup:edit|remove`、`system:audit-change:export`、
  `tool:reportBoard:save`、`flow:definition:add|edit|publish|remove`、`report:dataset:edit`）；运行库 0 行。
- **根因**：`m20260924_000010_common_role_readonly`（§8.2 安全发现修复）把 common 收紧为"页面 + 只读按钮"，
  但**收紧之后**新增菜单的 6 个迁移与 4 个兜底文件里的 common 补授权语句（`initialize::{menu,scim,flow,tenant}`）
  仍沿用 RuoYi 上游习惯把写按钮一并授权，
  判据散落十余处、没有任何一处引用收紧规则 ⇒ 种子逐批复潮。**判据散落两处必然漂移**（AGENTS 开关规范⑤），
  这次漂的是"种子 vs 测试前置"，靠 seed_diff 才暴露——若没有该常驻门禁，缺陷会一直隐身。
- **不能一刀切**：例外必须保留并写明依据。
  - 4131 `tool:reportBoard:save` 作用于**本人**看板（`sys_report_board.user_id` 属主，v1 仅本人可读写）；
  - 4142-4145 / 4147 是批次十三 **用户拍板**"G-01/G-02 菜单 4140-4148 全量授权 role 2"，理由：common 同时是
    "新建租户默认管理员角色"的**菜单模板复制源**（`sys_tenant_service::tenant_role_menu_ids`，
    见 `initialize/tenant.rs` Phase 3.5h 文档），且写面由 `flow.designer` / `report.designer` 能力位（默认 off）
    + 租户过滤三层守卫封顶。砍掉它等于违反"能力全备"定位。
  - 其余 6 条（吊销他人令牌 / 构造真实出站投递 / 改 SCIM 组→角色映射＝间接提权 / 导出审计留痕）是纯越权面 ⇒ 回收。
- **修复（单一事实源 + 三条路径同时收敛）**：
  1. `governance`（零依赖共享 crate，`stepby-axum` 与 `migration` 都用它）新增
     `COMMON_ROLE_ID` / `COMMON_ROLE_READONLY_PERM_SUFFIXES` / `COMMON_ROLE_WRITE_EXCEPTIONS`（逐条带理由）/
     `common_role_may_grant(menu_id, menu_type, perms)`（Rust 侧）/ `common_role_grant_where()`（SQL 侧，
     与 Rust 侧同源展开）/ `common_role_grant_select_body()` + `common_role_backfill_sql()`（兜底补授）/
     `common_role_realign_sql()`（全量重排，仅迁移可用）/ `common_role_erosion_sql()`（**窄撤销**，只减不增）；
  2. **迁移侧**：`m20260924_000010` 删除本地后缀副本改用 governance；`audit_change` / `webhook_event` /
     `webhook_event_edit` / `report_board` 的种子生成按策略过滤 `role_menu` 行（菜单行照旧发放）；
     `sys_pat` / `flow_report_role_menus` 改 `INSERT … SELECT`（策略在 DB 侧生效，调用方无法绕过）；
  3. **兜底侧**：`initialize::{menu,scim,flow,tenant}` 的 6 处 common 授权语句全部改走策略体
     （`governance::common_role_grant_select_body`；顺带消灭 `menu.rs` 一处
     `_ => unreachable!("unknown backend")` 方言分支，及 `scim.rs` / `tenant.rs` 各自的多条
     逐 id 发放合并为一条策略语句）；
  4. **新迁移** `m20261017_000001_common_role_grant_erosion`：对已跑过迁移的部署做一次**窄撤销**。
     刻意不用全量 DELETE+INSERT：common 可被管理员编辑（实测 `PUT /system/role` 对 role_id=2 生效），
     全量重排会连带抹掉管理员手工勾选的合规授权；窄撤销只回收策略判定的越权行。
     **刻意不配 ensure 孪生**（每次启动回收会反复摧毁运营意图，与 AGENTS 开关规范⑥"存量授权回收只在显式动作触发"一致），
     不跑迁移的存量库由运维在管理端收紧——已登记 `SECURITY.md §安全措施`（批七十四开工前补：本句原写
     "`docs/SECURITY.md`"，既路径不存在、文件也未真改，属"声明了没落地"，现按实物订正）与 `deploy/README.md §3.3`
     升级公告 + 本台账。
  5. **测试前置对齐**：`deep-e2e.mjs` M9 的目标集合补 6 条例外，并把
    `PLATFORM_ONLY_PREFIXES` 与后端 12 条前缀同步（改前只有 10 条，漏
     `monitor:operlogArchive:` / `system:aiConfig:` ⇒ 运行库多出 2 项授权，正是本轮 seed_diff 的"运行库独有行"来源）；
     前置记录由"PUT 返回 200"升级为**写后读回闭环**（`roleMenuTreeselect/2` 读回 === 目标集合，
     并打印收敛差集 `补N/剔M`——种子正确时应为 `补0/剔0（种子即终态）`）。
- **回归锁**（全部做过变异证伪）：
  - `governance` +6 例：策略矩阵（含"同一条写 perms 挂在例外 id 上必须放行"的对照组）、
    例外表自洽（id 唯一/理由非空/不得形似权限后缀）、SQL 子句同时展开后缀与例外 + **单引号必须成对**、
    兜底语句形状（必须 `INSERT … SELECT`、禁止退回裸 `VALUES (2,`、语句体不得夹带前后缀）、
    重排/窄撤销形状锁。变异证伪：把子句里的 `'%:list'` 写成 `'%:list`（漏闭引号）⇒ 引号成对锁红；
    去掉例外展开 ⇒ 展开锁红；
  - `initialize/tests.rs`：`audit_menu_seed_bodies`（6→5 行 + 断言 4002 无授权）、
    `webhook_menu_seed_bodies`（4→3 行 + 断言 3563 无授权）、SCIM 兜底 `role_menu` 计数 4→2（148/3622 为对照组）；
  - **终态锁** `migration_path_common_role_grants_follow_policy`：库 = 全新空库 + 完整 `Migrator::up`，
    三条断言——① common 持有的非只读 F 授权必须在例外表内（反向侵蚀锁）；② 例外表每条必须真实存在、
    确为 F、perms 非只读且**确实已发放**（防空转豁免）；③ 6 条已知越权不在 + 4 条合规仍在（对照组）。
    变异证伪（两步，证明①③真受约束）：把 `common_role_erosion_sql()` 改成 no-op **且**撤掉 audit 生成器过滤
    ⇒ 立即红并点名 `4002:system:audit-change:export`；仅撤其一仍绿 ⇒ 说明"生成器过滤 + 窄撤销迁移"是
    两层独立防线，不是互相顶替；
  - 静态守卫 `fallback_grants_never_use_bare_common_role_values`：`initialize` 四个文件里不得再出现
    裸 `sys_role_menu (role_id, menu_id) VALUES (2` 形态（参数化的租户自助回填不在此列）。
- **过程中被测试抓回的真实工具缺陷**：策略子句首版写成 `perms LIKE '%:list`（漏闭引号）⇒ 引号失配后
  `:query` 被 SQLite 当命名参数，`sqlx` 报 `unsupported SQL parameter format: :query`，
  三例 `initialize` 兜底测试当场转红——**不是**"迁移里同款 SQL 能跑"（迁移走 `execute_unprepared`，
  兜底走 `Statement::from_string`，参数解析路径不同）。故引号成对进入常驻锁。
- **落地终值**：`python scripts/seed_diff.py data/seed-check.db` → **漂移 0 / 豁免 48 / PENDING 0**（PASS）。
  本轮**不需要**给 seed_diff 加"PENDING 豁免表"——那只会把真信号永久登记成噪声；
  正确解法是让种子真的等于目标态（判据单一事实源），门禁继续保留"任何新漂移当场红"的能力。

### 3.12 测试数据卫生：软删 e2e 账号残留物理清扫

- `scripts/db_state_audit.py` 回库取证：CRIT 0 / WARN 0 / INFO 5，其中 1 条指向
  `sys_user` 里 `del_flag='2'` 的 `e2e_ui_*_deleted_*` 账号（自 2026-10-13 起长期留存）。
- 逐表核引用：`sys_logininfor` / `sys_user_role` / `sys_audit_change` 对该 user_id 的引用均为 **0**
  ⇒ 属可安全物理清除的测试垃圾（**不是**"审计引用必须保留"），已在 `cleanupE2eResidue()`
  补 5 步（先清 `sys_user_role` / `sys_user_post` / `sys_user_dept` / `sys_pat` 关联，再清 `sys_user`，
  且只碰 `del_flag='2'` 且 `user_name LIKE 'e2e%'` 的行 ⇒ 活跃账号零风险）。
- 另两条 INFO（`sys_menu` 3 行"测试连接/测试发送"、`sys_dept` 1 行"测试部门"）经核为**产品自带**
  菜单/部门名称命中"测试"字样的扫描假阳性，非残留——判据是"中文功能名撞上英文 test 语义指纹"，
  已在此登记定性，不改数据（改指纹口径需另行立项，避免把真残留一起放过）。

### 3.13 真缺陷⑥：保留期清理"错过 03:00 即整日无补偿"（轮 1-9 补录）

- **取证**：`sys_frontend_error` 保留期 7 天，但 dev 机连续错过两个 03:00 窗口后仍有
  **30529 行**超期在库（回库实测，非估算）。结构性缺口：cron 固定在 03:00，而发布/重启
  窗口几乎总在凌晨之外 ⇒ "漏跑"没有任何补偿路径，也没有任何地方记录"到底跑过没有"。
- **修复**（AGENTS B.6「异步任务漏跑必须可观测并可自愈」）：
  1. 清理体成功后写 SharedStore 标记 `retention:last_success_at`（TTL 7 天）——判据与执行同源；
  2. 启动期 `catch_up_retention_if_stale`：标记缺失 / 不可解析 / 距今 **≥20 小时** ⇒ 补跑一轮
     （取 20 < 24：错过整日能补上，但"今天 03:00 刚跑过"的清晨重启不会白扫一轮全表）；
  3. 阈值之间用**编译期断言**钳住结构不变式（`CATCHUP_AFTER_HOURS < 24`、`MARKER_TTL > 阈值×3600`）——
     比运行时测试更强：写错就编不过；
  4. 多副本共库经 `set_nx_ex` 抢占键收敛到单实例执行（claim TTL 600s），其余静默跳过；
  5. 整体走 `spawn_tracked`（超时 600s + panic 隔离 + 失败留痕 + `bg:` 指标），不是 fire-and-forget；
  6. 开关 `[sys_log].retention_catchup_on_start` **默认 true**：它只决定"启动那一次是否补跑"，
     删除口径仍完全由 `retention_mode` / 各 `*_retention_days` 决定（`keep` 档下补跑为空转跳过），
     故默认开不构成新增删除风险；归类**启动时只读**（AGENTS C.7），并已按开关规范⑧在
     `integration_tests/mod.rs` 钳制为 `false`（否则每个 TestContext 启动都跑一轮清理，
     既拖慢测试又把补跑 WARN 刷进测试窗口，干扰 WARN 对账）。
- **判据取 fail-safe**：标记**读失败按"需要补跑"处理**——删除幂等无害，而漏跑会让积压无限增长。
- **回归锁**：纯函数 `retention_catchup_needed(marker, now)` 的缺失/不可解析/边界矩阵 +
  集成测试 `it_ret_cleanup_writes_last_success_marker`（清理真跑后标记必须落 SharedStore）。

### 3.14 真缺陷⑦：进程被杀后备份日志永久卡在 `running`（轮 1-9 补录）

- **取证**：dev 库 `sys_backup_log` 实测 **3 条** `status='running'` 挂起，最早一条已 6 天。
- **根因**：`create_backup` 先插 `running` 占位行、由子进程结束后写终态；进程在子进程运行期间
  被杀（发布重启 / OOM / Ctrl-C）⇒ 该行**永久停在 running**：备份页显示一个"永远在跑"的备份，
  运维无法判断结局，且轮转口径 `find_excess_success_ids` 也绕开它（既不删也不收敛）。
- **修复**：启动期 `reconcile_interrupted_backups()`（`initialize/mod.rs` 4.2c，**失败不阻断启动**）
  把早于阈值的 `running` 行收敛为终态。三点口径写死在实现里：
  ① 阈值显著大于备份子进程超时（`BACKUP_TIMEOUT` = 2×300s + 60s），故不会误判**本进程或另一副本
  正在执行**的合法在途任务；② **只改状态不删行**，保留可追溯（删除属运维决策，不由启动期擅自做）；
  ③ 幂等，重复启动不产生新副作用。
- **回归锁**：repository 层 `find_stale_running` 的时间边界 + 集成测试
  `test_backup_running_rows_reconciled_only_when_stale`（"新→不动、旧→收敛"两侧都必须成立，
  只测一侧会让"阈值写反"这类缺陷照样绿）。

### 3.15 真缺陷⑧：`/health` 公开端点把文件系统绝对路径交给未认证访问者（轮 1-9 补录）

- **取证**：`[health].external_probes = basic` 档运行栈实测，storage 探针的 detail 原样带出
  `D:\...\uploads\file`；而 `/health` 挂在 `router/public.rs`（**免鉴权 200**）⇒ 部署目录结构
  直接暴露给未认证访问者，属 C.9 脱敏口径的漏项（此前只覆盖密码/token/PII，未覆盖路径）。
- **修复双层**（源头收敛 + 纵深防御，任一层单独失效都不致暴露）：
  1. `writable_probe` 的 detail **只放目录名**（`file_name()`），不再拼绝对路径；
  2. `sanitize_detail()` 增第④步：绝对路径折叠为 `<path>`。两条分支边界口径刻意钉死，
     防"过度脱敏把有用的排障信息也抹了"：Windows 走 `盘符:分隔符 + ASCII 段`（段字符集不含
     括号/空格/CJK ⇒ `（D:\a\b）` 只吃路径不吃 `）`）；POSIX 必须**行首或空白起手**且 ≥3 层段
     ⇒ `https://host/v1/models`（紧跟域名）与 `GET /models`（单段 API 片段）**不误伤**。
- **回归锁**：单测 `sanitize_detail_collapses_filesystem_paths_but_keeps_urls` 四组边界
  （Windows 折叠 / POSIX 折叠 / URL 端口完好 / 单段路径保留）+ 集成测试在 basic 档响应上以
  **同源正则**断言"detail 不得出现文件系统绝对路径"。

### 3.16 轮 9：磁盘日志不可 grep 的根因是 **tracing 层注册顺序**（ANSI 叠加，补录）

- **现象**：`app.log.*` 里每条都带 ESC 转义码（`<ESC>[3mrequest_id<ESC>[0m<ESC>[2m=<ESC>[0m…`），
  尽管文件层早已写了 `.with_ansi(false)`。后果三层：日志文件不可 grep、`/monitor/logtail`
  页面显示乱码、**测试侧按 `request_id=` 归一聚合完全失效**（实测 438 行被裂成 751 型，
  等于把同一故障重复计数、把真实信号稀释）。
- **根因（两个叠加快因，缺一个都修不好）**：
  ① `tracing-subscriber` 0.3 把"span 的字段串"缓存在 registry 扩展里，由**第一个执行
  `on_new_span` 的层**生成、后续层直接复用（`fmt_layer.rs:878` 的 `is_none()` 判据；
  分发顺序"先 `.with()` 的先跑"，`layered.rs:286`）⇒ 旧代码 stdout 层（ANSI 开）先注册，
  它先生成**带色**字段串，文件层自己的 `with_ansi(false)` 只管 level/target，拦不住字段串；
  ② stdout 被重定向（systemd / 容器 / CI / e2e 起进程）时仍打颜色，污染捕获文件。
- **修复**：文件层**先于** stdout 层注册（顺序即契约，写进函数文档注释）；stdout 层 ANSI
  按 `std::io::IsTerminal` 判定；订阅栈构造收敛为独立 `build_subscriber(...)`——`init_logger`
  走 `.init()` 全局安装且绑 `WorkerGuard`，测试无法复用，拆出来才能直接验证"顺序"。
  顺带修 `LOG_GUARD.set()` 重复初始化时覆盖丢失 guard 的问题（已存在则跳过并 WARN）。
- **回归锁（含对照组，防虚锁）**：`file_layer_registered_first_keeps_disk_log_free_of_ansi`
  + `reversed_layer_order_leaks_ansi_into_the_plain_sink`（**反序必须漏 ANSI**，
  证明前一条真的在约束顺序而不是恒真）。
- **落地复核**：本轮重建二进制后重启服务，现网 `app.log.2026-10-17` 实测
  **ESC 计数 0**、`request_id=` 命中 2525 次（改前同一文件内每处 `request_id` 都被转义码打断）。

### 3.17 真缺陷⑨：畸形深链出网 + 功能注册表空洞（轮 16，§5.3 原"刻意不并入"项已提前收口）

- **立案依据（真机取证，非推断）**：`screenshots/deep-e2e-net-1792217728192.json` 抓到
  `GET /system/user/authRole/1.111111111111111e+99` → 后端 `400 Invalid URL: Cannot parse … to a i64`。
  成因是四处深链入口用裸 `Number(route.params.x)`：IEEE754 对 100 位数字串**不报错**，
  而是折成 `1.11e+99` 后**照常拼进 URL**——用户得到"点了没反应 + 一次注定失败的往返"，
  而"参数不合法"本该在本地就能判定。
- **为什么本批并入（原计划推迟）**：推迟的唯一理由是"改前端产物会使已跑完的 e2e 作废"。
  而轮 15 改了 common 角色授权 ⇒ 菜单/perms 面变化，deep-e2e 全量与主套件**本来就必须重跑**；
  重跑既然不可省，多修一个缺陷的边际成本只是一次 `build:embedded`（实测 13s）+ 一次全量，
  推迟反而要再付一遍同样的钱。判据：**"验证成本是否已沉没"决定并入与否，而非"改动大小"**。
- **修复**：
  1. 新增 `utils/validate.ts::toPositiveInt`（`^\d{1,15}$` + `Number.isSafeInteger` 双闸，
     非法一律返回 0，调用方以 0 判"不发请求"）。15 位是安全整数的十进制位数边界。
     放 `validate.ts` 而非 `utils/index.ts` 是刻意的：后者 import 了 `i18n` 与 DOMPurify，
     而 `useCrudTable` 的单测整体禁真实加载这些重依赖（会拖垮 fork worker）；
  2. 四处接线：`authRole.vue` / `authUser.vue`（非法 roleId 时连列表请求都不发，并显式
     把 `loading` 落回 false，防"永久骨架屏"）/ `data.vue`（初始 + `watch(dictId)` 两处）/
     `gen/index.vue`（`route.query.pageNum`）；
  3. **同族第五处**（`useCrudTable.restoreQueryFromUrl`，杠杆最大的一处）：
     `pageNum/pageSize` 改走 `toPositiveInt`；其它**数值型查询键**改为"只在
     `String(Number(v)) === v.trim()` 即**往返无损**时才接受 URL 注入"——
     `007` / `1e99` / 100 位串一律保持页面默认，而 `0`、负数、`1.5` 这类**字面自洽**的值
     仍按原语义注入（不为了安全把正常查询也挡掉）。页面自己 `syncUrlQuery` 写出的值必然
     往返无损，因此正常深链与刷新恢复不受影响。
- **形状锁（防复发，也让"改回旧写法"必须经过守卫）**：
  `src/utils/routeParamNumber.guard.test.ts` 全 src 扫裸 `Number(route.params|query)` ⇒ 必须 0 处，
  并钉住五处站点确实在用 `toPositiveInt(`；含**扫描器自检控制组**（合成样本必须被抓住、
  注释行必须不被误抓），证明守卫不是虚锁。
- **变异证伪（三处分别做）**：正则放宽为 `\d+` ⇒ 1 例转红（16 位那条只由正则闸挡住，
  证明两闸都必要）；`restoreQueryFromUrl` 换回旧三元表达式 ⇒ 3 例转红（含控制组）；
  `authRole.vue` 改回 `Number(route.params.userId)` ⇒ 2 例转红（扫描锁 + 接线锁双报，
  报错信息带 `文件:行号`）。三处恢复后 3 文件 117 例全绿。
- **e2e 侧闭环（把"闸门"变成可对账的判据，两侧都要钉）**：
  - `main.mjs` 新增 **F117**：三个深链入口 × 三判据 = 9 项 —— ①畸形（100 位）请求**不得出网**、
    ②页面仍落确定态（壳层可见 + 正文非空）、③**对照组**：合法但不存在的 ID `999999` 必须
    **照常出网且路径尾为该 ID**（只测①会允许"什么都不做"的假修复）。实测 10/10 绿，
    对照组同时给出后端诚实结局（`authRole/999999 → 404 用户不存在`、`dict/type/999999 → 404`、
    `allocatedList?roleId=999999 → 200 空列表`）；
  - `deep-e2e` M32 的 32.3/32.4 从"页面渲染即通过"的 `recordSoft` 升级为**按请求出网计数**的
    硬断言 + 新增 32.4b 对照组（M32 由 15 项变 17 项，❌ 0）。
- **顺带根除的注册表空洞**：主套件 features 数组**从未注册 117**（历史注释里的"F117"指一次
  测试债改造的标签），后果是双重的：①分段跑批 `--feature=97-143` 必然报"未注册"硬失败
  （本轮实测唯一 ❌），②全量跑批永远看不出该洞，于是 AGENTS/台账写的"143 features"与
  真实注册数 **142** 长期不符。处置：F117 用真实用例补上该编号，并在 features 数组之后加
  **无条件注册表自检**（编号 1..N 连续、无重复、且"用例数 === 最大编号"——第三项防
  "重复 + 空洞互相抵消成假绿"）。自检每段贡献 1 条记录，基线数字随之刷新为 **143 项 / 编号 1..143**。

### 3.18 轮 17：harness 的"假重试"与一次抖动吞掉覆盖（跑批现场抓出，非预防性改造）

- **现场**：主套件分段 49-96 出现本批唯一 ❌——`[功能58] 测试执行 - 异常: page.goto: Timeout 30000ms
  exceeded.（navigating to /system/menu, waiting until "load"）`。同段同时有 5 条"可疑慢"
  （F54 99.7s / F56 74s / F52 52.4s / F87 49.1s），而后端窗口**零 ERROR、零 5xx、失败资源为空**
  ⇒ 判为高负载抖动（embedded 模式下后端在同一 CPU 上做 gzip 解压，与 Chromium 争核；
  SPA 的 `load` 要等全部子资源）。
- **它抓出两个真实的测试面缺陷**（都属于 §3.7 那一族："测试自己的缺陷被记成被测系统的失败"）：
  1. `gotoDynamicRoute` 注释与调用方都以为它"重试 5 次"，但它只对**落到错误 URL**重试——
     `page.goto` **抛错**时直接上抛，即对最常见的失败形态（超时）零防护；
  2. 一次上抛使**整个功能中止**：F58 循环四个目标（user/dept/menu/notice），menu 抖动
     ⇒ notice 的全部覆盖丢失，报告里只剩一条无归因的"测试执行 异常"。
     这与 §3.9 的"分片静默缩水"同族：**覆盖不得因一次抖动缩水**。
- **处置（加固 harness，不放宽判据）**：
  - `main.mjs::gotoDynamicRoute`、`deep-e2e.mjs::safeGoto` 增加"**仅对超时重试**"环
    （`if (!/Timeout/i.test(err.message)) break`）。判据取舍：连接被拒/空响应说明后端或整台机器
    已经没了 ⇒ **必须快失败**，重试只会把一个坏环境跑成三倍时长，并把"环境已死"伪装成
    "某模块偶发慢"（这是"重试要不要区分失败形态"的一般口径，不是一律加重试）；
  - F58 循环体改**逐目标 try/catch**，异常记在该目标名下并继续下一个目标；
  - 重试耗尽后仍**照实记 ❌**（`safeGoto` 记 `异常: …`；`gotoDynamicRoute` 抛出带"5 次均未成功"的
    归因信息）——判据硬度未降。
- **复跑口径**：harness 改动不影响被测产物，但为让 §5.2 的数字来自**同一份源码 + 同一份 harness**，
  三段主套件在加固后**整体重跑**（不因"段 1 已绿"而混用两轮结果）。

### 3.19 轮 17：断言扫描器自己的两处判据缺陷（**误报与漏报同时存在**）

- **触发点**：为注册表自检写代码时，扫描器把一条 `record(0, '…', false, \`features=${…}\`)`
  的**失败分支**记成了 literal-true。按 §3.7 的纪律（工具失效必须当场自曝，不得降级成被测系统问题），
  先修工具而不是改用例去迁就它。
- **缺陷 ①（误报）**：literal-true 判据用"本行 + 两行续写"的窗口配 `re.S` + `[^;]*?`，
  会**跨过本调用的右括号**摸到下一条 `record(..., true)` ⇒ 上一条被冒名记账。
  deep-e2e 因此**多报 3 处**（118 → 115）。
- **缺陷 ②（漏报）**：同一段窗口只覆盖三行，跨 4 行书写的 `record(\n id,\n name,\n true,\n detail)`
  抓不到 ⇒ main.mjs 因此**少报 1 处**（39 → 40）。误报让人改用例消警，漏报让恒真断言蒙混过关，
  两者都让棘轮基线与真实代码脱钩。
- **修法**：新增 `_call_args()` 按**括号平衡 + 引号/模板串跳过**取出顶层实参，判据变成
  "第三个实参 strip 后 === `true`"（实参粒度，天然不跨调用、不受行数限制）。
  顺带修掉偏移换算：旧写法拿 `line.strip()` 的相对位置加行首偏移，缩进行的偏移整体左移。
- **自检**：`python scripts/e2e_assertion_scan.py --selftest` 对合成样本断言
  **该报的 4 处（含模板含括号、跨行 recordSoft）恰好报、不该报的（失败分支 `false`、变量判据、
  缩进行、注释里的文档引用）一处不报**，输出 `SYNTH_OK`；这是本批第 3 把"工具自检"
  （另两把：`view_reachability_selftest.py`、`capture-kit-selftest.mjs`）。
- **基线口径变化（关键：不是放宽）**：`157 → 155`，构成为 `main 39→40`（补回漏报）+
  `deep-e2e 118→115`（去掉误报），净 −2。**棘轮"只允许下降"的规则本身未动**，
  自 155 起新增恒真断言仍然当场红。

### 3.20 轮 17 跑批纪律：源码冻结前不得启动全量

本批两次被迫重跑全量主套件，原因都是**跑批进行中又改了 harness**
（一次加固 `gotoDynamicRoute`/F58，一次改注册表自检的记法）：
分段之间混用不同版本的测试脚本 ⇒ §5.2 的数字不再是"同一份源码 + 同一份 harness"的产物，
无法与 `record(` 调用点总量做量级对账（§七第 5 条）。正确顺序固定为
**改完 → 静态门禁（语法/lint/扫描器）→ 冻结 → 起跑**；起跑后只读日志，不再动被测或测试代码。

### 3.21 真缺陷⑩：模板裸绑把 `PointerEvent` 洗成导出文件名（轮 19，7 个页面）

轮 19 把 M24 的"导出必须真的下载"改成硬断言后，浏览器里抓到的第一份物证是：

```
❌ FAIL [M24] 导出: 无对话框时必须直接下载 - 未观测到下载事件
（改造为"先建监听再动作"后）✅ PASS ... - 下载文件=[object PointerEvent].txt（点击后 5050ms）
```

`[object PointerEvent].txt` 不是测试造出来的——它是**用户真的会拿到的文件名**。根因链：

1. `src/composables/useCrudTable.ts` 的 `handleExport(filename?: string)` 用 `filename || 默认名` 取值；
2. 页面写成 `@click="handleExport"`（**不带括号**），Vue 把原生 `PointerEvent` 送进第一个实参；
3. `el-button` 的 `click` 载荷类型是宽松的 ⇒ `vue-tsc` 全程 0 错误，类型系统在这条缝上不提供保护；
4. 事件对象是 truthy ⇒ 成为"文件名" ⇒ `saveAs(blob, String(event))` ⇒ `[object PointerEvent]`，
   file-saver 再按 MIME 补一个 `.txt` 后缀。

机械取证范围（不猜）：全仓 17 处 `@click="handleExport"`，按 `handleExport` 的实际来源分诊——

| 来源 | 处数 | 结论 |
|---|---|---|
| 页面自备无参 `function handleExport()`（事件被丢弃） | 10 | 安全（job/log、logininfor、operlog、auditChange、dict/data、flow、rateLimit、user、webHook/log 等，逐个读定义确认形参为空） |
| `useCrudTable` 直发 | **7** | **受影响**：`monitor/alert`、`monitor/job`、`system/config`、`system/dict/index`、`system/post`、`system/role`、`system/webHook` |
| `useExport` 直发 | 0 | 现有消费者都走无参包装 |

同族顺手核查（结论：**无缺陷，但必须记下来查过**）：`@click="handleDelete"` 也是裸绑 20+ 处，
`handleDelete(row?: T)` 内 `row?.[idField]` 会从事件对象上取键。把全部 23 个 `idField` 取值
与 `Event`/`PointerEvent` 属性名做交集 ⇒ 零命中（`type`/`target`/`detail`/`id` 等都不是主键名），
所以它退化到"批量选择"分支，恰好是工具栏按钮的 intended 语义。

修复（根因处设防，不做 17 处模板大扫除）：

- `useCrudTable.handleExport` 形参改 `unknown`，**只接受非空字符串**覆写，其余一律自动命名；
  对外契约仍是 `(filename?: string) => void`（内部 `exportRaw` + 一处类型别名，避免 TS2394 重载不兼容）；
- `useExport.handleExport` 同缝另一半：`params instanceof Event ⇒ {}`（否则事件当查询条件会**静默丢筛选**），
  filename 同样只认非空字符串；
- 顺带修掉命名无信息量：默认前缀从"URL 末段"（永远是 `export`，7 个页面导出物同名）
  改为**倒数第二段**（`/system/post/export` → `post_<ts>.xlsx`）。

回归锁（vitest 新增 5 例，全部变异证伪）：

| 锁 | 变异 | 结果 |
|---|---|---|
| 事件对象不得进文件名 | 实现退回 `filename \|\| 默认` | **1 例红** |
| 默认前缀取倒数第二段 | 退回 `.split('/').pop()` | **3 例红** |
| `useExport` 拒收事件当查询条件 | 退回 `params ?? {}` | **1 例红** |
| 对照组：普通对象仍透传 `{deptId:103,status:'0'}` | — | 绿（证明上一条不是把入口一律焊死的虚锁） |
| 对照组：旧写法确实洗成 `[object Event]` | — | 绿（把缺陷本身钉成可执行事实） |

物证（改后实测，`--feature=24,31`）：`下载文件=post_1792240012416.xlsx（点击后 49ms 到达）`、
`岗位导出: 实际导出文件 - 导出文件: post_1792240076479.xlsx`；`用户导出` 仍为 `user_*.xlsx`（自备包装，未受影响）。

### 3.22 假失败①：下载监听器建在动作之后（Playwright 事件不回放）+ 一处"零记录"覆盖洞（轮 19）

`[M24] 导出` 的 ❌ 与 §3.21 的真缺陷**同时存在但根因不同**，必须分开处理，
否则会把产品缺陷当成测试噪声一起抹掉：

- 旧代码 `点击 → sleep(1000) → 等确认框(2s) → 等配置框(2s) → waitForEvent('download', 5s)`。
  Playwright 的 `download` 事件**不回放**，监听器建在事件之后必然错过；实测事件在点击后 **49ms** 到达
  （本地库 5.9KB xlsx），5s 后才建的监听器永远等不到 ⇒ "导出真的很快"反而被判 ❌。
- 正确姿势：`waitForEvent` 先建、再点击（M19/M31.4 一直是对的，M24/M31.5 是唯一两处反例）。
- 计时必须写在 `.then()` 里当场取（`点击后 49ms 到达`）；写在 `await` 之后会把
  5s 的分支探测时长混进"下载耗时"，读数全是假的。
- 顺手把两处同族审计到底：deep-e2e 9 处 + main.mjs 4 处 `waitForEvent` **全部**逐点核对时序，
  改后除这两处外无反例。
- `[M31] 岗位导出` 更糟：旧代码只在"出现确认框"分支内 `record`，无确认框时**一条记录都不产生**。
  全量日志实证（`_b73_final_03_31-45.log`）：该段有 `用户导出`、`下载模板` 两条下载断言，
  **独缺** `岗位导出` ⇒ 一个占着模块名额却零断言的覆盖洞。改后两分支都记，段内记录数 +1。

### 3.23 假失败②：关框不认"未保存守卫"，而断言只报数量不报身份（轮 19）

`[M55] 菜单管理: 关闭对话框（结果对账） - 残留可见浮层=2` —— 两个节点是谁？旧助手只回一个数字，
无从判定是产品没关成还是测试自己没走完流程。改造分两步：

1. **助手自曝身份**：`assertOverlayClosed` 改为输出每个残留节点的
   `类名 尺寸 «标题» [按钮文本]`（取证才能归因，"=2" 不可诊断）。
2. **根因**：M55 只是把「菜单类型」从 目录 切成 菜单（`radios.nth(1).click()`）就构成**脏表单**，
   `cancel()` → `useUnsavedGuard.confirmLeave()` 弹出「当前表单内容尚未保存，确定要离开吗？」，
   旧 `closeDialog` 点完「取消」就返回，**没人应答那层拦截** ⇒
   残留 = 未关的 `.el-dialog` + 无人应答的 `.el-message-box`，正好 2。
   这是 §3.4 脏表单守卫（本批轮 18 刚加固）的**预期产品行为**，缺的是测试的善后。
3. 修复：新增 `dismissUnsavedGuard(page)`，**按文案匹配**才动（`尚未保存|未保存|unsaved|Leave without saving`），
   点「不保存并离开」；文案不匹配一律不动——删除/清空类确认框绝不能被顺手点成"确定"。
   `closeDialog` 两条出口（点取消 / Escape 兜底）都接。
   main.mjs 早在 §3.4 就有同能力的 `closeGuardThenDialog`（循环收敛 3 轮），deep-e2e 是漏掉的一半。

改后实测：`[M55] 菜单管理: 关闭对话框（结果对账） - 浮层已全部关闭`。

### 3.24 假失败③：聚合断言按记录名回读，被上一轮的后缀改名静默打断（轮 19，154 处）

`[功能18] IP 库管理综合验证 - 8 项检查通过 7/8` 的 ❌ 出现时，它自己的 8 条子记录**全部 ✅**——
这是最难查的一类假失败：聚合与被聚合的记录互相矛盾，而日志里没有任何一行说"我找不到那条记录"。

根因：轮 18 把页面加载族恒真断言改成 `await assertPageLoaded(...)` 时，落库名多了后缀
（`admin 页面可访问` → `admin 页面可访问（确定态对账）`），而 main.mjs 有 **154 处**
`results.find((r) => r.feature === N && r.name === 'X')?.passed || false` 按**原名精确回读**
⇒ 恒 `undefined` ⇒ `|| false` ⇒ 聚合恒 ❌。名字还在源码里（失败分支 `record(18,'admin 页面可访问',false,…)`
也写了同一个字符串），所以**静态扫描看不出问题**（本轮回写的那版审计脚本就是这么漏的），
只有真跑一遍才暴露。

修复（语义保守，不改判据强弱）：

- 新增 `readFeatureRecord(feature, name)`：**① 先精确同名**（保留既有行为，绝不误抢同名他记录）
  **② 再按剥掉「（确定态对账）/（结果对账）」后缀兜底 ③ 两次都取不到才打
  `⚠️ 聚合回读缺失：功能N 无名为「X」的记录（本项按未通过计）`**——静默当 false 是这类假失败的病根；
- 机械改写 154 处（含 prettier 折行的多种形态），改后 `results.find` 残留 **0**，
  `e2e_assertion_scan --baseline` 仍 0，段 1 复跑 F18 由 `7/8` 转 `8/8` 且**无一条回读缺失警告**。

教训（写进 §3.59.17）：**记录名是断言之间的隐式契约**，任何"给落库名加后缀"的重构
都必须同步改所有按名回读的聚合，否则聚合会退化成"永远缺一项"。

### 3.25 过期 DOM 判据与异步中间态抢跑（M3 预览 / M8 错误页 / iframe 承载页，轮 19）

`--range=1-15` 复跑抓出的三条 ❌，逐条回产品代码取证后**全部是判据与现状不符**，
一条都不是产品缺陷——但每一条都必须"改判据 + 补物证"，不许改成 `true` 了事：

| 现场 | 取证 | 处置 |
|---|---|---|
| `[M3] 代码生成器: 预览对话框 - 代码 Tabs=false` | `src/views/tool/gen/preview.vue` 已改为「文件下拉 + 行号代码面板 + 复制按钮」，**没有 `el-tabs`**（Tabs 方案是被替换掉的历史 UI） | 按现契约判：`.gen-preview-select` 可见 ∧ `code.gen-preview-source` 字符数 > 0 ∧ 行号节点 > 0；实测 `代码字符=785, 行号=28, 复制按钮=true` |
| 同一条改后仍 `空态=true` | `openPreview()` 是"先开框、清 `dataMap`、再 GET `/tool/gen/preview/{id}`"，加载中 `v-if=false` 渲染的就是 `el-empty`；curl 同一 tableId 返回 **200 + 完整生成代码** ⇒ 浏览器里的"空态"是**抢跑**，不是缺陷 | 判定前先 `waitFor('.el-dialog:visible .gen-preview-code', 8s)`；detail 同时打印 `代码面板可见/空态/toast`，把"加载中判空"与"真的空"区分开 |
| `[M8] 401/404 错误页加载（确定态对账） - contentRoot=false, notFound=true…` | `assertPageLoaded` 的内容根清单里没有 401 页的 `.errPage-container`，而 404 页**命中 `notFound` 正是测试目的**（判据与意图相反） | 新增 `assertErrorPageRendered(page, M, name, containerSel)`：容器可见 ∧ 有文本 ∧ 无错误 Toast；401 用 `.errPage-container`、404 用 `.wscn-http404-container`；403/500/网络错误页本就走 `.el-result`，保持 `assertPageLoaded` |
| `[M3] 接口文档页面加载 - contentRoot=false, text=190` | `/tool/swagger` 是 `<i-frame :src="/swagger-ui/index.html">`，**100% 内容在 iframe 里**，宿主 DOM 永远是空壳 | 改为对 iframe 本身定性：iframe 可见 ∧ src 含 swagger ∧ **进 iframe 文档**读 `readyState/title/文本量/Swagger UI 节点数`；实测 `ready=complete, title=Stepby Axum Backend API - Swagger UI, text=37519, swaggerUI节点=323`（404 页/空白 iframe 在这里必然现形，比原来"宿主有内容"强得多） |

### 3.26 真缺陷⑪（测试面）：F62 用裸 `page.goto`，不享受 §3.18 的重试环（轮 20，收尾跑批现场抓出）

- **现场**：`--feature=49-96` 首轮唯一 ❌ —— `locator.fill: Timeout 30000ms`，等待
  `input[placeholder="请输入用户名称"]`（`/system/user` 的搜索框）。
- **定性为抖动而非产品缺陷**（回单跑 + 回负载取证）：`--feature=62` 单跑 **9/9 全绿**，
  但被慢用例 Top5 标 `⏱ 17.6s 可疑慢`；后端窗口零 ERROR。根因是 §3.18 已定性的同一形态
  （embedded 模式下后端解压与 Chromium 争核，重页面 `getRouters` + 用户列表 + 部门树重建超过 `fill` 默认窗口）。
- **但它暴露两个真实测试面缺陷**：① §3.18 的"仅对超时重试"只加在 `gotoDynamicRoute`/`safeGoto`，
  而 F62 用的是**裸 `page.goto`**（同族站点仍有若干，见下"未做完的部分"）；
  ② 失败只报"fill 超时"，**不带当前路径** ⇒ 无法区分"页面没渲染出来"与"被重定向到 /login"
  （登录页占位文案与此不同，若真是重定向，这条 ❌ 会被误读成产品缺陷）——属 §3.23
  "断言只报数量不报身份"那一族。
- **处置（改动面严格限制在 `testFeature62` 内）**：仅对超时重试一次导航（连接被拒/非超时错误
  一律快失败上抛，§3.18 口径）+ `searchBox.waitFor({visible, 20s})` 显式落定 +
  新增一条 `用户页搜索框可达（导航对账）`，**按判据变量**记录（成功/失败都记，失败 detail 带
  `location.pathname`）。刻意不写成 `record(..., true, …)`：那是断言棘轮扫描器点名的字面 true
  形态，会让基线从 0 变 1（改后 `e2e_assertion_scan` 实测仍 0）。
- **效果**：段 2 复跑 **550/❌0**（改前 542/❌1），F62 由 9 条变 10 条——
  多出的 1 条是新的导航对账，另外 6 条是**原本被一次抖动吞掉、如今恢复的覆盖**。
- **未做完的部分（移交批七十四 T 组）**：`main.mjs` 里"裸 `page.goto` + `sleep` + 直接交互"
  的站点不止 F62（F63 :14165 起即同形）。本批只修被现场抓到的那处，避免"为了修 harness
  把所有分段全部作废重跑"；系统性改造（统一 `requireControl` 助手 + 全站接线 + 一轮全量）
  进批七十四，因其必然要求重跑全套件，与本批已跑的基线不可混用。

### 3.27 假失败④（deep-e2e M41）：固定 sleep 撞 Argon2 校验窗口，把"慢"报成"密码不匹配"（轮 22，六段跑批现场抓出）

- **现场**：收尾 six-segment 复跑中，段 `31-45` 唯一 ❌ = `锁屏: 正确密码解锁 - 解锁失败（可能密码不匹配）`，
  伴随 `POST 401 /unlockscreen`。单跑 `--feature=41` **稳定复现**（非一次性抖动）。
- **取证（三层，逐层排除）**：
  1. **后端侧排除**：`curl` 直连 `POST /unlockscreen {"password":"admin123"}` ⇒ **200 解锁成功**；
     先连打 3 次错误密码再打正确密码 ⇒ 仍 200。故不存在"锁屏次数阈值/锁定"类语义。
  2. **服务端耗时取证**（`sys_oper_log.cost_time`，同库只读查）：`/unlockscreen` 成功与失败一律
     **3482–4282ms**（Argon2id 校验，`status=0` 那条 3973ms / `status=1` 那条 4165ms；
     对比 `code=400` 短路那条 **2ms**）。⇒ 校验期 4 秒量级，跑批高负载下更长（浏览器探针实测首请求
     **15.0s** 才回落）。
  3. **前端行为核对**（`src/views/lock.vue` + `src/utils/request.ts`）：按钮 `:disabled="loading"`
     是**防重复提交的正确设计**；401 在 `/login`、`/lock` 两个路径有专门豁免（显示具体错误而非
     "重新登录"对话框）。⇒ 产品链路正确，缺陷在测试判据。
- **原判据为什么必然错**：41.5 点完只 `sleep(2000)`、41.6 点完只 `sleep(3000)` 就去读 DOM；
  校验还在飞 ⇒ 按钮仍 disabled ⇒ `click({timeout:3000}).catch(() => {})` **把"点不动"吞成无声**，
  随后断言按"页面仍在 /lock"给出 `可能密码不匹配` 这个**误归因结论**（同 §3.23"只报数量不报身份"族）。
- **处置（改动面严格限制在模块 41）**：① 新增 `unlockResp()` —— **先挂 `waitForResponse`（30s）再点击**，
  以真实 HTTP 状态判"拒绝/放行"；② 错误密码用例改为 `status === 401 && 仍锁屏` **双条件**；
  ③ 正确密码用例等按钮恢复可用后再点，200 之后用 `waitForFunction`（≤10s）等**锁屏视图真的卸载**，
  不再用 1s 可见性轮询把"路由过渡中"读成"仍锁屏"；④ 失败 detail 同时带 `HTTP=?` /
  `按钮曾恢复可用` / `点击失败原因`，下次一眼可辨是凭据、守卫还是环境负载。
- **踩到的第二个坑（工具判据本身）**：`locator.waitFor({ state: 'enabled' })` —— Playwright 的
  `waitFor` **只接受 visible/hidden/attached/detached**，写 `'enabled'` 会立刻抛错；被 `.catch(() => false)`
  吞掉后表现为"按钮从未恢复可用"的**假证据**（第一版改造就是这样）。可用性必须用 `isEnabled()` 轮询。
  ⇒ 与 §3.24（按记录名回读）、扫描器口径修正同族：**判据改造自身也要能被证伪**。
- **效果**：`--feature=41` **12✅ / ❌0**（改前 11✅/1❌，记录数不变）；段 `31-45` 复跑见 §5.2。
  `e2e_assertion_scan --strict` 改后实测仍 **0 处**（新判据全部按变量记录，无字面 true / `>= 0` / catch→true）。
- **移交批七十四**：`Argon2::default()` 的**参数从未显式声明**（`src/utils/password.rs:181`），
  单次校验 3.5–4.3s 意味着"每次凭据校验 = 数秒 CPU"，即使有敏感档独立限流，仍是自伤面；
  且 crate 升级改默认值即静默改变安全强度与延迟。⇒ B6：KDF 参数显式化（默认 = 现状）+ 成本入指标
  + 登录/解锁延迟基线断言。

## 四、循环轮次（真实执行，非计划）


| 轮 | 动作 | 关键取证与产出 |
|---|---|---|
| 轮 1-9（**补录**，此前只在代码注释里） | 环境与数据面取证 → 后端三项可观测性/自愈根因修复（§3.13-§3.15）+ 日志 ANSI 层顺序根因（§3.16） | `sys_frontend_error` 超期 30529 行 / 备份日志 3 行卡 `running` 最长 11 天 / `/health` 免鉴权端点 detail 带出 `D:\...\uploads\file` / 磁盘日志 ESC 污染使 `request_id=` 归一聚合把 438 行裂成 751 型；产出：启动补跑 + SharedStore 标记与抢占键 + `spawn_tracked` + 中断备份收敛 + `sanitize_detail` 第④步 + 文件层先注册 + 编译期阈值不变式 + ⑧基线钳制登记（详见 §3.13-§3.16，轮次归属以代码注释 `b73 轮 9` 为准，其余未标轮次的一律记为"轮 1-9 补录"，不事后虚构轮号） |
| 轮 10 | 断言判据标准成文（§二）+ `verifyListLoaded` 口径重构 | 23 处 `listHint` 正则 `\?` → `(\?\|$)`；`activate` + `container` 限域；`evalError` 自曝（§3.7） |
| 轮 11 | 假断言族清零 | `ge-zero` 24 处 / `catch→true` 7 处 / 伪路由字面 true 一族改造；棘轮基线 158 → **157**（§3.5；轮 17 修扫描器后按新口径重算为 155，§3.19） |
| 轮 12 | 失败请求可观测性 + 分片语法 | `capture-kit` 上限 30→200 + `tag` 归因；`runner` 聚合去重打印全部种类并落盘全量清单；`--feature` 集合解析 + 三类非法入参退出码 2（§3.8–§3.9） |
| 轮 13 | 真缺陷④（弹窗脏表单误报）+ tooltip/文本读取超时纪律 | `useCrudTable` 挂载点统一补快照；`waitFor` + 显式超时取代默认 30s 空等（§3.4、§3.7） |
| 轮 14 | deep-e2e **全 86 模块分 6 段复跑** | ✅ **1079 / ❌ 0 / SKIP 39**（分段 302+183+135+167+145+147，与单轮同数量级对账通过）；后端窗口 0 ERROR |
| 轮 14.5 | 轮 14 后常驻门禁逐项复核 | `cargo test --lib` / vitest / `db_state_audit`（CRIT 0）全绿，唯 `seed_diff` 报 **FAIL 漂移 12** ⇒ 引出轮 15 |
| 轮 15 | common 授权侵蚀根因治理（§3.11）+ 测试数据卫生（§3.12） | governance 单一事实源 + 7 个迁移文件（`m20260924_000010` 判据上移 + 6 处种子生成过滤/改形）+ 4 个兜底文件 6 处授权语句 + 窄撤销新迁移 + **8 把新锁**（governance 6 + 迁移终态锁 + 兜底静态守卫，全部变异证伪）+ 3 处既有序列锁期望值订正 + M9 写后读回闭环 + 平台专属前缀 JS 镜像补齐 2 条 ⇒ `seed_diff` **漂移 0** |
| 轮 15 附 | 门禁复跑（本轮内已完成的） | `cargo test -j4 --lib` **1437/0**；`-p governance` **16/0**（本轮 +6 条策略锁）；clippy `--all-targets` 0 警告；`cargo fmt --check` 干净；`cargo doc -D warnings` 主 crate 0 警告，并**顺带清掉 migration crate 7 处历史 rustdoc 警告**（该 crate 此前不在门禁命令覆盖范围内）；vitest **92 文件 / 1169 例**；`vue-tsc` 0 错误；eslint 对改动文件 0 error / 0 warning（顺手 `--fix` 两处 `prefer-const`）；`e2e_assertion_scan` 157=基线；`db_state_audit` CRIT 0 |
| 轮 16 | §5.3 推迟项提前收口：深链数字参数闸门 + 注册表自检（§3.17） | `toPositiveInt` 双闸 + 五处接线（含 `restoreQueryFromUrl` 同族第五处）+ 形状锁 1 文件 + `validate.test.ts` 20 例 + `useCrudTable` URL 注入 6 例；**三处变异证伪**（1 红 / 3 红 / 2 红，恢复后 117 例全绿）；F117 注册（三入口 × 三判据，实测 10/10）+ M32 32.3/32.4 升级为出网计数 + 32.4b 对照组；注册表自检（143 项 / 编号 1..143）根除 117 空洞；产物重建后 `vue-tsc` 0 错误、eslint 改动 11 文件 0/0、vitest **93 文件 / 1198 例** |
| 轮 17 | 全量门禁复跑（最终二进制 + 最终产物）；跑批现场抓出 harness"假重试"缺陷并加固（§3.18） | 主套件 49-96 唯一 ❌（F58 `/system/menu` `load` 超时）经回日志/回网络面定性为**高负载抖动**，但顺带证伪了 `gotoDynamicRoute` 的"重试 5 次"承诺并暴露"一次抖动吞掉 notice 全部覆盖"⇒ 仅对超时重试 + F58 逐目标隔离 + `safeGoto` 同修；三段在加固后整体重跑以保证同一源码/同一 harness 的一份基线。deep-e2e 六段、a11y、其余常驻门禁见 §5.1/§5.2 |
| 轮 18-19 | 弹窗脏表单挂载点兜底、模板裸绑导出名（真缺陷⑩，§3.21）、下载监听时序与聚合回读 154 处改写、过期 DOM 判据（§3.4/§3.22-§3.25） | `assertPageLoaded` 族 81 站点接线；断言棘轮 **155 → 0**（两大家族清零，快照重生成）；vitest +5 例（导出名/前缀/事件当查询条件） |
| 轮 20 | 收尾静态门禁全绿复跑 + 台账数字与实物对账 + F62 裸 `page.goto` 抖动加固（§3.26） | fmt / clippy `--all-targets --all-features -D warnings` 0、`cargo test --lib` **1437/0**、`-p governance` **16/0**、`cargo doc -D warnings`（含 `-p migration -p governance`）0；`vue-tsc` 0、`eslint` 全仓 0/0、`vitest` **93 文件 / 1203 例**；四把扫描器 + `seed_diff` **漂移 0 / 豁免 48 / PENDING 0** + perf-budget 6/6 + duplicate-deps 0 全绿；主套件三段 **1229 ✅ / ❌ 0**（§5.2）；**订正三处"文档 ≠ 实物"**：断言棘轮 155→0（AGENTS/TESTING/§5.1/§5.3-3，并用独立于扫描器的第二套判据对六文件复核同为 0）、vitest 1169/1198→**1203**、"已登记 `docs/SECURITY.md`"属未落地声明（已真写入 `SECURITY.md §安全措施` 并订正引用路径）；`db_state_audit` 由 CRIT0/WARN0 变 **WARN 1** ⇒ 立案为批七十四 B1（时间写入口径分裂），非本批回归 |
| 轮 21 | 功能数三处口径对账（`main.mjs` 头 / RUN-RECIPE / AGENTS 各写 142·142·143，真实注册数机械数得 **141**） | `git show HEAD:tests/e2e/main.mjs` 数 `{ id: N, fn: … }` 条目 = 141 条 / 最大编号 142 / 空洞 `[117]` ⇒ "142"这个数本身是**把最大编号当条目数**的误读，AGENTS 的 143 则是把"补注册后应有的数"提前写成现状。处置：补注册 F117 + 新增 F143 ⇒ 现 143 项连续；两处手写总数改为**指向注册表自检**（唯一事实源），RUN-RECIPE §3.57.5 / §3.59.13 加订正注记而不删历史测量值 |
| 轮 22 | deep-e2e M41 锁屏解锁假失败根除（§3.27）+ 段 31-45 复跑 | curl 三组 + `sys_oper_log.cost_time`（3482–4282ms，400 短路仅 2ms）+ 浏览器探针（首请求 15.0s 回落）三层排除证明**产品链路正确、判据在抢时间**；41.5/41.6 改为"先挂 waitForResponse 再点击 + 200 后等锁屏视图卸载"，并踩出 `waitFor({state:'enabled'})` 不是合法状态名这个坑（改 `isEnabled()` 轮询）；`--feature=41` 11✅/1❌ → **12✅/0❌**，断言棘轮实测仍 0 |

## 四之二、轮 20 的判据复核（防"清零即安全"的自我安慰）

断言棘轮归零后仍**不等于**判据变强：`assertPageLoaded` 的 `contentRoot` 含 SPA 外壳
`.app-container`（该文件自己的注释即写"等于没等页面渲染"）与 `.el-empty`，`text` 取
`document.body.innerText`（导航壳恒有文字）⇒ 五条条件里有两条近乎恒真，"空壳页 vs 正常页"
仍不可区分。此债连同 SKIP 无棘轮、`main.mjs` 把 SKIP 计入"通过"两笔，一并移交批七十四 T 组，
并在 AGENTS 门禁行写下"判据清零 ≠ 判据变强"的提示，避免后续批次误读为已收口。

## 五、落地核查（逐项对账：改了什么 → 用什么证据证明它真的生效）

| 项 | 证据（真实执行，非推断） | 状态 |
|---|---|---|
| §3.1 缓存图表 | `waitForRef` 单测 4 例（含"旧写法拿不到节点"控制组）+ 变异证伪 2 红；M38 判据按档位分支后 `--feature=38` 绿 | ✅ |
| §3.2 排序被丢 | 4 页补键后探针实测请求与渲染同为升序；M84 16 项硬断言（含两列 asc/desc 单调） | ✅ |
| §3.3 标记已读幂等 | 集成测试 6b/6c 由红转绿（改前 400 + WARN 唯一约束） | ✅ |
| §3.4 脏表单守卫 | `useCrudTable.test.ts` 4 例 + 关闭 watcher 后 2 例转红 | ✅ |
| §3.5 假断言族 | 常驻扫描器终值 **合计 0 处**（轨迹 158 → 157 → 轮 17 修扫描器口径 155 → 轮 18-19 两大家族清零 → **0**；棘轮规则"只允许下降"未变，见 §3.19 与 §5.3-3）；`--selftest` 输出 `SYNTH_OK`；另用独立于扫描器的第二套判据（剥注释 + 跨行匹配）对六文件复核同为 0 | ✅ |
| §3.6 视图可达性门禁 | 144 视图 0 孤儿 / 0 断链；自检注入两个缺陷必红（`SYNTH_OK`） | ✅ |
| §3.7 工具自曝 | `evalError` 进入 `why` 文案；23 处 `(\?\|$)` 改造后 M28 17✅/0❌ | ✅ |
| §3.8 失败请求可观测 | 本轮 `--feature=9` 实跑输出"总数 2 / 打印 2 类"且落盘 `deep-e2e-net-*.json` | ✅ |
| §3.9 分片语法 | 三条非法入参实测均退出码 2 | ✅ |
| §3.10 假结论订正 | curl 三组实测（loginTime / userName / costTime 两向）写入注释 | ✅ |
| §3.11 common 授权治理 | 新种子库 `seed_diff` **漂移 0 / 豁免 48 / PENDING 0**；`Migrator::up` 终态锁 + 静态守卫双绿；两轮 `--feature=9` 写后读回 `补0/剔1→补0/剔0` | ✅ |
| §3.12 测试数据卫生 | 清理步已入 `cleanupE2eResidue`（后续分段实跑生效：`sys_user` "e2e" 软删行由 1 → 0） | ✅ |
| §3.13 保留期补跑 | 轮 17 重启**实跑取证**：启动日志 `错过 03:00 调度窗口，启动期补跑一轮保留期清理 last_run="<无标记>"` → `cleanup_expired_logs: 清理前端错误/埋点 **8020** 条（保留 7 天）` → `结局留痕 … 完成（耗时 66 ms）`（改前该轮清理只能等下一个 03:00） | ✅ |
| §3.14 中断备份收敛 | 回库核数：`sys_backup_log` 中 `status='running'` **0 行**，`status='failed'` **3 行**且 `error_msg` 为收敛文案"备份进程未回写终态（超 N 分钟仍为 running），已由启动期收敛判为失败"（create_time 分别为 10-11 / 10-13 / 10-13，即取证时挂起的 3 条） | ✅ |
| §3.15 `/health` 路径泄露 | 单测四组边界（Windows/POSIX 折叠 + URL/端口与单段路径不误伤）+ basic 档集成判据以同源正则断言 detail 不含绝对路径；`/health` off 档现网响应体键集合仍为 `status,version,db,redis`（F143①） | ✅ |
| §3.16 日志 ANSI | 正反序双锁（反序必须漏 ANSI 才算约束住）；现网 `app.log.2026-10-17` 实测 **ESC 计数 0**、`request_id=` 命中 2525 次 | ✅ |
| §3.17 深链闸门 | F117 实测 **10/10**（三入口各"不出网 + 落确定态 + 对照照常出网"）；M32 17✅/0❌；变异证伪三处分别转红 1/3/2 例；形状锁全 src `Number(route.` **0 处**；注册表自检输出"143 项，编号 1..143" | ✅ |

### 5.1 门禁终值（本批权威基线）

| 门禁 | 本批实测 |
|---|---|
| `cargo test -j 4 --lib` | **1437 passed / 0 failed**（b72 为 1426；+11 = 本批前段轮次新增（含 markRead 幂等 2 例）+ 轮 15 的 common 授权 2 把锁；`-- --list` 交叉核对同为 **1437 tests, 0 benchmarks**，其中 integration_tests **276**（b72 为 274）） |
| `cargo test -j 4 -p governance` | **16 passed / 0 failed**（独立零依赖 crate；本轮 +6 条策略锁，此前该 crate 只有 10 例） |
| fmt / clippy `--all-targets` / `cargo doc -D warnings` | 全部干净；`-p migration -p governance` 的 rustdoc 也纳入本地复核（清掉 7 处历史警告） |
| `vitest run` | **93 文件 / 1203 例**（终值实测；b72 为 92/1162）。台账此前在本表记 92/1169、在 AGENTS 记 93/1198，两处都是**轮中途快照**（轮 15 / 轮 16），轮 19 给 `useExport` 与 `useCrudTable.handleExport` 补的 5 例未回写 ⇒ 批七十四开工前按 `vitest run` 实值统一订正（方法论 §七.9 同条纪律） |
| `vue-tsc --noEmit` / `eslint` | 0 错误 / 0 error 0 warning（改动文件全量复核） |
| e2e 主套件（`main.mjs`，143 features） | 见 §5.2 分段 | 
| deep-e2e（86 模块） | 见 §5.2 分段 |
| a11y 全站 | **560 PASS / 0 FAIL**（56 路由 × 10 检查，见 §5.2） |
| ux-compat | **11/11 PASS**（三视口，见 §5.2） |
| `seed_diff.py` | **漂移 0 / 豁免 48 / PENDING 0（PASS）**（轮 15 前为 FAIL 漂移 12） |
| `db_state_audit.py` | CRIT 0 / WARN 0 / INFO 5（3 条经逐条回库定性为产品自带中文名假阳性与已定性的保留期边界） |
| 断言质量棘轮 | **0**（= 基线，轮 18-19 两大家族清零后重生成快照）；`--selftest` SYNTH_OK（扫描器自身判据已修，§3.19） |
| 后端窗口 | 0 ERROR（WARN 均为设计内负路径：权限拒绝 / 危险扩展名拒绝 / 负路径 JSON 解析失败） |

### 5.2 e2e 分段实测（最终源码，前台阻塞直跑；批七十四收尾轮补测）

> 跑批口径：**同一份源码 + 同一份 harness**（§3.20 纪律）。本表是 b73 终值；
> 其中主套件段 2 复跑过一次，原因是跑批现场抓出 F62 的测试面缺陷（见 §3.26），
> 修复严格限定在 `testFeature62` 函数体内 ⇒ 段 1（1-48）与段 3（97-143）所执行的代码未变，
> 其数字仍属同一份 harness，无需重跑（"最小爆炸半径 ⇒ 最小复跑面"）。

| 套件 | 分段 | 结果 | 退出码 |
|---|---|---|---|
| 主套件 main.mjs（143 features） | `--feature=1-48` | **407 ✅ / ❌ 0 / SKIP 1**（含注册表自检"143 项，编号 1..143"） | 0 |
| | `--feature=49-96`（F62 加固后复跑） | **550 ✅ / ❌ 0 / SKIP 1** | 0 |
| | `--feature=97-143` | **272 ✅ / ❌ 0 / SKIP 4** | 0 |
| | **三段合计** | **1229 ✅ / ❌ 0 / SKIP 6** | 全 0 |
| deep-e2e（86 模块，6 段） | `--range=1-15 … 76-86` | **1080 ✅ / ❌ 0 / SKIP 41**（分段 302 + 182 + 138 + 167 + 144 + 147；墙钟 46.2 min） | 全 0 |
| a11y 全站 | `node a11y-full.mjs`（**禁传 `--headless`**，见 RUN-RECIPE §3.59） | **560 PASS / 0 FAIL**（RECORDS=560 = 56 路由 × 10 检查；17:30:51→17:35:36Z 墙钟 4.75 min；日志逐路由均为 `PASS=10 FAIL=0`，"未发现无障碍问题"） | 0 |
| ux-compat | `STEPBY_UI_URL=http://localhost:8080 node ux-compat-verify.mjs` | **11/11 PASS**（desktop-1366 ×4 / tablet-820 ×4 / tablet-768 ×3，全部 `tabbar=false labelPolluted=false overflow=+0`） | 0 |

**deep-e2e 分段明细（含每段失败请求数，供对账）**

| 段 | ✅ | ❌ | SKIP | 墙钟 | 失败请求(HTTP≥400) |
|---|---|---|---|---|---|
| `1-15` | 302 | 0 | 6 | 506.3s | 2 |
| `16-30` | 182 | 0 | 7 | 698.4s | 1 |
| `31-45`（M41 加固后复跑） | 138 | 0 | 11 | 490.2s | 12 |
| `46-60` | 167 | 0 | 7 | 306.9s | 0 |
| `61-75` | 144 | 0 | 9 | 390.2s | 0 |
| `76-86` | 147 | 0 | 1 | 380.2s | 2 |
| 合计 | **1080** | **0** | **41** | 46.2 min | **17** |

**17 条失败请求逐条对账**（判据：每条必须能指到一条显式负路径断言或一个已知成因，否则就是"没人看管的 400/401"）

| 归一化端点 | 次数 | 状态 | 归属与对账 |
|---|---|---|---|
| `GET /system/user/list`、`GET /system/user/field-hidden` | 3 + 2 | 401 无效的会话 | **M32「会话过期: 401 处理」自造未登录态**（该模块第 32.x 步先失效会话再观察落点），由 `✅ PASS [M32] 会话过期: 401 处理` 显式覆盖 ⇒ 设计内 |
| `GET /system/user/authRole/{id}` | 2 | 404 用户不存在 | M32 深链**对照组**（合法但不存在的 999999 必须照常出网并给出后端诚实结局，§3.17 / M32 32.4b）⇒ 设计内 |
| `GET /tool/gen/{id}`、`GET /monitor/job/{id}` | 1 + 1 | 404 | 同上对照组 ⇒ 设计内 |
| `POST /system/file/upload` | 1 | 400 无法识别的图片格式 | M31 magic-bytes 负路径断言 ⇒ 设计内 |
| `POST /system/user/totp/verify` | 1 | 400 验证码错误或已过期 | M42 TOTP 错误码负路径 ⇒ 设计内 |
| `POST /unlockscreen` | 1 | 401 用户名或密码错误 | M41 错误密码负路径（§3.27 改造后**同时**断言 `status===401 && 仍锁屏`）⇒ 设计内 |
| `POST /system/post` | 1 | 400 岗位编码已存在 | M26 唯一性校验显式断言 ⇒ 设计内 |
| `POST /prod-api/system/user` | 1 | 403 没有权限访问该资源 | M9「写操作权限隔离」断言 `status=403, code=403`（并复核审计日志落库）⇒ 设计内 |
| `GET /system/notice/listTop` | 1 | 401 请求未携带 token | ⚠️ **唯一无显式断言的一条**：M9 切租户/清 cookie 的编排期间，`HeaderNotice`/`notification` 侧的 `refreshTopNotices()` **无 token 守卫**，照发鉴权请求。产品侧属"未登录不该拉鉴权轮询"（且 401 会走拦截器的重新登录分支）⇒ 登记为批七十四 **F7**（补 `getToken()` 前置守卫 + 该请求的显式负路径断言），不改判据消化 |
| `POST /system/msg/channel/test/{id}`、`PUT /system/flow/definition` | 1 + 1 | 400 | M80 `消息渠道: runTest 发送测试`、M85 `不可变契约: 已发布版本改图保存 → PUT 400` 两条显式断言 ⇒ 设计内 |

⇒ **16/17 设计内、1 条在案待修（F7）**。

**量级对账**（方法论 §七.5）：deep-e2e 全文调用点实测 `record( 1115 + recordSoft( 66 = 1181` 可发记录点、
`recordSkip( 170`；本轮实发 1080 + 41 = **1121**，落在上界内且与 86 模块规模同量级
（差值来自条件分支未进入的调用点）。AGENTS 此前写的"1167 处"是 b71 口径，本轮已按实测重数并同步。

**量级对账**（方法论 §七.5）：主套件三段合计 1229 与 `main.mjs` 全文 `record(` 调用点数量级相符；
段 2 由 543 → 550 的 +7 分解为"F62 因抖动被吞掉的 6 条覆盖恢复 + 新增 1 条导航对账"，
**不是**判据放宽（`e2e_assertion_scan` 仍为 0，无字面 true 新增）。

### 5.3 推迟项处置台账（原样保留判定与证据，含**被推翻的推迟理由**）

1. ~~**路由数字参数被 `Number()` 静默转成浮点记法**~~ —— **已在轮 16 收口**（§3.17）。
   原推迟理由（"会使已跑完的 e2e 作废"）被轮 15 推翻：授权面变化本就要求全量重跑，
   重跑成本已沉没，推迟反而要再付一遍。**教训已写进 §七方法论**：判定"是否并入本批"
   应看"验证成本是否已沉没"，而不是看改动大小。
2. **排序触发的页面重建会产生重复列表请求**（`syncUrlQuery → router.replace → fullPath 变 → 组件重建 → 再查一次）：
   功能正确但每次点列头多发 1-2 个请求。根因在 `AppMain.vue:11` 的 `:key="route.fullPath"` 缓存粒度，
   改造涉及页签/keep-alive 语义，属独立立项（需先做影响面分析，AGENTS 性能条）。
3. ~~**155 处 `literal-true` 的两大家族**（下一批的主要深度债）~~ —— **已在本批轮 18-19 收口，本条为台账自身过期**（轮 17 撰写，此后未回写）：
   - `record(M, 'x 页面加载', true)` 族 → `assertPageLoaded`（main.mjs 11 站点 + deep-e2e 70 站点，共 81 处）；
   - `record(n, 'admin 登录获取 token', true)` 族 → `!!adminToken`（main.mjs:3096 / 3428 / 3599 / 4108 / 4503 / 5007 …）。
   机器口径复核（批七十四开工前实测）：`python scripts/e2e_assertion_scan.py` = **合计 0 处**、
   `scripts/e2e-assertion-baseline.json` `total = 0`，并用**独立于扫描器的第二套判据**（剥注释 + 跨行
   `record(...)` 匹配）对 `main.mjs` / `deep-e2e.mjs` / `capture-kit.mjs` / `a11y-full.mjs` /
   `collect-warnings.mjs` / `runner.mjs` 六文件复核，同为 **0**。
   ⇒ AGENTS 与本台账原文写的"基线 155"是**轮 17 的快照**，属方法论 §七.9"凡文档里写的数量都必须有工具可对账"
   的再次违例，已在 AGENTS/TESTING 同步为扫描器实值 0。
   **但清零不等于判据变强**——`assertPageLoaded` 自身的五个条件里 `contentRoot`（含 SPA 外壳
   `.app-container` 与 `.el-empty`）与 `text`（取 `document.body.innerText`，布局外壳恒有文字）两条
   近乎恒真，"空壳页"与"正常页"仍不可区分；这笔深度债移交批七十四 T1（含变异证伪）。
4. **缺失的捕获通道：每页"请求数上界"信号**（本批识别、未并入）。现有通道覆盖
   console/pageerror/HTTP≥400/Toast 语义/后端窗口 WARN-ERROR/hub 镜像/i18n 泄漏/图片解码失败/
   慢用例 Top5/失败请求全量 JSON/注册表自检/数据面审计，但**没有任何一路监"同一个页面动作发出
   了几次同类请求"**——于是 ①"点一次列头产生 2-3 次列表请求"（上面第 2 项）长期只能靠人工读
   请求序列发现，②未来同类"重复外呼"回归（重挂载 + watch + keep-alive 三重触发）无法自动转红。
   设计好的判据：在 `capture-kit` 增加按 `(tag, 归一化端点, 方法)` 的**每动作请求计数**，
   与"该动作的期望上界"对账（列表页初始 1 次、翻页 1 次），超界即记 ❌ 并落盘全部实例；
   归一化必须剥掉分页/排序参数（否则正常翻页也算重复）。
   **不在本批做的理由（与上面第 1 项不同，这次前提未被推翻）**：上界值必须由**实测**给出而非拍脑袋，
   而实测会因 86 模块 × 数十动作产生大量待定性样本；把它塞进本批等于用一条新噪声通道污染
   已经跑完的 ❌0 基线。正确顺序是先有数据、再定阈值 ⇒ 下一批先只**采集不判红**跑一轮，
   按分布定上界后再升为硬判据。

## 六、文档矩阵（改动即同步，防"代码对、文档错"）

| 文档 | 本批写入内容 |
|---|---|
| `AGENTS.md` | 门禁表基线刷新（lib 1437 / governance 16 / vitest 93 文件 1198 例 / 主套件 143 features 且由注册表自检钉死 / seed_diff 判据单一事实源 / deep-e2e 与主套件终值）+ **新增"b73 四把常驻扫描器"门禁行** + **新增《前端外部输入归一规范》整节**（禁裸 `Number(route.…)`、URL 注入须往返无损、闸门判据必须双侧）+ C.9 日志脱敏补**绝对路径 / 免鉴权端点每字段都是泄露面** + B.6 异步任务范式补**周期任务漏跑必须自愈**（标记 / 抢占键 / 编译期阈值不变式 / ⑧钳制）+ 保留期清理门禁行改写 + 权限铁律补"角色默认授权判据必须有单一事实源（`governance::common_role_*`），新增菜单的写按钮不得习惯性发放给 common" |
| `TESTING.md` | §3 基线订正（**F117"设计内 SKIP"是假结论**：`git log -S` 证明从未注册，已改为真实用例 + 注册表自检）+ **新增 §3.5 常驻扫描器表**（断言棘轮 / 视图可达性 + 其自检 / 运行库数据卫生 / capture-kit 自检，逐把写清判据、命令、何时必跑）+ 覆盖率与新增锁清单 |
| `stepby-vue/tests/e2e/RUN-RECIPE.md` | §3.59 十五条配方：前 11 条（无查询串 URL / 非 lazy 面板 / visible≠在画布内 / 30s 空等 / warning 通道与聚合窗口 / 工具自曝 / 失败请求全量对账 / 分片退出码 / `out-in`×ref / 排序键声明 / 跨语言镜像靠 seed_diff 对账 / `from_string` 与 `execute_unprepared` 参数解析差异）+ **12 深链数字参数禁裸 `Number(route.…)`** + **13 分段跑批撞编号空洞（全量永远看不出）** + **14 免鉴权端点的每个响应字段都是泄露面** + **15 `load` 超时重试只对超时生效（坏环境必须快失败）** |
| `docs/optimization/switch-catalog-2026-10-05.md` | **补两行登记**：`[health].external_probes`（b72 上线时漏登记，本批补）与 `[sys_log].retention_catchup_on_start`（b73）；总览计数 21 → **23**，小节标题"（20 项）"→"（23 项）"（此前标题与总览本就自相矛盾，一并订正） |
| `docs/optimization/topic-multitenant-sso-audit-2026-09-23.md` | 新增 §8.6：§8.2 安全发现**回潮**的取证、逐条定性与单一事实源落地口径 |
| `deploy/README.md` | §3.3 升级公告（窄撤销迁移的影响面 + 存量库需管理端动作）；§7.2 单一事实源段补 `COMMON_ROLE_*` 判据；可观测档位表补 `retention_catchup_on_start` 行 + `external_probes` 的 detail 脱敏口径补"绝对路径折叠" |
| 本台账 | 判据标准表、**17 项执行明细**（§3.13-§3.16 为轮 1-9 补录，此前只存在于代码注释）、循环轮次（含轮 1-9 补录行，轮号不事后虚构）、落地核查（含 5 行后端项的回库/回日志对账）、推迟项处置台账（含**被推翻的推迟理由**）、方法论 10 条 |

## 七、方法论沉淀（可复用的判据，不是本批专属）

1. **"两个库"对账是唯一能抓跨语言判据漂移的门禁**。JS 镜像 Rust 常量必然漂（本批漂了 2 条前缀 + 12 条授权），
   人肉"对齐注释"不作数；把"纯种子库 vs 运行库逐行 diff"做成常驻脚本后，漂移会自己冒出来。
2. **判据要落在数据层，而不是调用方自觉**。`INSERT … VALUES (2, id)` 依赖每个作者记得判断；
   `INSERT … SELECT … WHERE <策略子句>` 让绕过在物理上不可能——同一原则适用于本批的
   `flow_insert` / `execute_idempotent_insert` 改造与 `spawn_tracked`（b72）。
3. **"回收类"改动必须区分一次性路径与每次启动路径**。迁移可回收（跑一次），启动兜底不可回收
   （会反复摧毁运营意图）。这条决定了本轮为何"窄撤销 + 无 ensure 孪生"。
4. **断言工具的失败要自曝**（`evalError` 进 `why`），否则工具 bug 会被记账成产品缺陷，
   修的是错的东西。
5. **基线数字要与总量级对账**。`record(` 调用点总数、分段求和、单轮总数三者互证
   （b71 因此推翻"2106✅"，本批 1079 同理）。
6. **变异证伪分两种**：只撤一层防线仍绿 ⇒ 说明防线是冗余而非互相顶替（本轮窄撤销迁移 + 生成器过滤）；
   撤一层即红 ⇒ 说明该锁真受约束（例外展开、引号成对、终态锁）。**只测后者会高估单点锁的强度**。
7. **"是否并入本批"取决于验证成本是否已沉没，而不是改动大小**。轮 16 的深链闸门原定推迟，
   理由是"改产物会使已跑完的 e2e 作废"；但轮 15 改了授权面，全量重跑本就必须发生——
   重跑既然不可省，多修一个缺陷的边际成本只是一次 13 秒的构建。**推迟理由的前提被后续改动推翻时要重算**。
8. **免鉴权端点的每个字段都是泄露面**。`/health` 的 `detail` 曾把 `D:\...\uploads\file` 原样交给
   未认证访问者——脱敏口径此前只覆盖密码/token/PII，没人想到"路径"。新增对外可见字段时，
   判据是"未认证者能从这条字符串推断出什么"，不是"这算不算敏感字段"。
9. **凡"文档里写的数量"都必须有工具可对账**。主套件"143 features"与真实注册数 142 漂了若干批：
   全量跑批看不出编号空洞，只有分段跑批的 `--feature` 卫生检查才撞上，而分段跑批又不是常态。
   注册表自检（连续 + 无重复 + 数量===最大编号）把这类数字从"人记"变成"可对账"。
   同族教训：判据若只在一侧生效（单点），它就只是装饰——与第 6 条同理。
10. **闸门类修复必须同时钉住"拦得住"和"不误伤"**。只断言"畸形入参不发请求"，实现可以是
    "这个按钮永远不发请求"。F117 与 M32 都配了对照组（合法不存在的 ID 必须照常出网并给出
    后端诚实结局），这与 §3.1/§3.4 的"控制组"是同一条纪律的两种形态。

## 八、悬挂提交分析（三仓逐项）

| 仓 | 事实（机械取证） | 定性 | 处置 |
|---|---|---|---|
| `stepby-axum` | `git branch -a --contains f61b2b3` = 仅 `clean-main`；该提交 `git show --stat` 为**整树初始导入**（`.github/`、`.gitignore`、`Cargo.toml` 全量为 `+`）⇒ 无父提交的历史重建孤儿根 | **非未合并工作**，是 safe-delete 事故后重建历史期的并行根分支 | 不 merge（合并孤儿根只会得到重复树）、不删（保留为可追溯的干净根基线），与 b71/b72 同口径 |
| `stepby-vue` | 同上（`c99eb81` 仅 `clean-main`；另有 `archive/with-yangzongzhuan-history` 上游历史归档分支） | 同上 + 归档分支刻意为之 | 同上 |
| 根仓 | 无 `.gitmodules`（`git log -- .gitmodules` 空 ⇒ **从未存在过**），`git ls-files -s` 两条 `160000` gitlink | 根仓是"聚合仓 + 裸 gitlink"形态，`git submodule status` 因此报 `no submodule mapping`（属预期，不是损坏） | 维持形态；本批按"先提交两子仓、再更新两个 gitlink"的既有顺序收尾 |

- `git log --branches --not --remotes`：axum `37ca4a0`（b72）与 vue `f0f9d38`（b72）等**未推送**提交为既有事实——
  本会话从未收到 push 指令，故一律不 push（推送需用户明确指示）。
- 提交后 `git fsck --no-reflogs --unreachable` 复扫：见 §九 末（与 b72 基线逐项比对，本批零新增残骸）。

### 8.1 `git fsck --dangling` 本身就是一个**假零探针**（本轮实测订正）

先按 `git fsck --dangling` 跑三仓，得到 **0 / 0 / 0**——看似"残骸已被自动 gc 回收"。
但项目纪律要求"每个 0 都要有非零探针"，于是回查 b72 在案的 7 个悬挂体是否还在：
`git cat-file -e <h>^{commit}` **7 个全部命中** ⇒ 对象都还在，`--dangling` 报 0 是**假零**。

- **机理**：`git fsck` 默认把 **reflog 也当作可达根**，而 amend 残骸恰恰还挂在
  `HEAD@{n}` 上 ⇒ 被判可达 ⇒ 不进 dangling 名单。b72 之所以数出 `2 / 5`，用的是
  `--no-reflogs --unreachable` 口径。
- **正确判据（本批起固定）**：`git fsck --no-reflogs --unreachable | grep -c 'unreachable commit'`，
  实测 **根仓 2（`04cbc86` / `e15d753`）/ `stepby-vue` 5（`fb045f1` `7796775` `28c83c0` `4048c53` `bdf4179`）/
  `stepby-axum` 0**，与 b72 基线**逐项同集合、零新增**。
- **未合并内容复核**（不靠"看着像 amend 残骸"下结论）：`fb045f1` 与 `7796775` 的
  **tree 与 parent 完全相同**（同为 `1c6096ed…` / `ae959a2e`）⇒ 纯 message-only amend 对，零内容差；
  `4048c53`（tree `b8987f4c`）与 `bdf4179`（tree `024e9f5a`）为**内容递增的 amend 前后两态**，
  且 `git merge-base --is-ancestor` 判两者均非 HEAD 祖先 ⇒ 属"被 amend 取代的前一态"，非待合并工作。
- **教训泛化**：探针的**口径**必须与其要证的命题一致。`--dangling` 回答的是
  "有没有脱离所有引用（含 reflog）的悬空对象"，而"amend 有没有落下未合并内容"要用
  `--no-reflogs` + `merge-base --is-ancestor` + `^{tree}` 三件组合。同一命令换一批人跑，
  会得到一个方向相反但"看起来更干净"的结论——这正是 §3.8 里"基线键 0 → 0"那类假绿的镜像形态。

## 九、Git 收尾

| 仓 | 提交 | 规模 | 内容口径 |
|---|---|---|---|
| `stepby-axum` | `69f8a6a` | 32 文件 **+1616 / −196** | `governance::COMMON_ROLE_*` 单一判据（crate 10 → 16 例）+ 窄撤销迁移 `m20261017_000001_common_role_grant_erosion`（只挂一次性迁移，不挂启动兜底）+ 兜底一律经 `common_role_grant_select_body` + `catch_up_retention_if_stale` 启动漏跑补偿（编译期不变式钳制 + `set_nx_ex` 收敛 + `spawn_tracked`）+ `/health` 探活 detail 绝对路径脱敏 + 日志 ANSI 叠加根因；lib **1437**、integration **276** |
| `stepby-vue` | `2d8954d` | 26 文件 **+4759 / −1370** | `toPositiveInt` 双闸 + 五处深链接线 + `useCrudTable.restoreQueryFromUrl` "往返无损才注入" + 形状锁 `routeParamNumber.guard.test.ts`；模板裸绑导出真缺陷（7 页）；主套件注册表自检钉死编号连续（F117 空洞）；F62 纳入重试环；M41 Argon2 窗口假失败根除；vitest **93/1203** |
| 根仓 | 本次提交（台账 + 工具 + 两个 gitlink） | — | 五把常驻扫描器**首次真正入库**（此前 `db_state_audit.py` / `e2e_assertion_scan.py` / `view_reachability_*.py` / `md_table_guard.py` / `sensitive_route_audit.py` 与 `e2e-assertion-baseline.json` 全是 `??` 未跟踪态——AGENTS 门禁表已把它们写成"已落地"，按"写了没接线＝没写"口径，未跟踪同样属未落地；本轮起 `ci.yml` 的 `doc-gates` job 与 preflight §7 提供载体）+ tenant-audit 假绿根除 + preflight `have()` 定义 + 编码崩溃家族修复 |

**排除清单（刻意不入本批，逐条带理由）**：

- `stepby-logo.miora`、`stepby-logo_assets/*.png`（6 张）、`stepby-vue/src/assets/logo/logo.svg`、
  `logo-monochrome.svg` —— 品牌资产生成物，与本批质量面无关，且 `.miora` 为工具私有格式。
- 根仓 scratch：`_b73_coupling_audit.py` / `_b73_patch_*.py` / `_b73_rename_f117.py` /
  `_b73_coupling_audit.txt` / `_probe_post.xlsx` / `_b74_a11y.log` / `_b74_ux.log` ——
  一次性取证与改号脚本，产物已落进正式文件；日志与 xlsx 属跑批现场物证，留工作区不入库。

**悬挂提交复扫（`git fsck --no-reflogs --unreachable | grep -c 'unreachable commit'`）**：
根仓 **2**（`04cbc867` / `e15d7530`）、`stepby-vue` **5**（`fb045f16` `7796775f` `28c83c0e` `4048c534` `bdf41795`）、
`stepby-axum` **0** —— 与 §8.1 的 b72 基线**逐项同集合、零新增残骸**（哈希全等，非仅计数相等）。

**push 口径**：本会话未收到 push 指令，三仓一律不推送（根仓 `git remote -v` 为空、
两子仓的 b72/b73 提交均为 `--branches --not --remotes` 在案状态），与 b71/b72 同纪律。


