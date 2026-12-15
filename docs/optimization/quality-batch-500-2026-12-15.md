# 质量批次 b500 — Web Vitals 采样口径与重复上报的真实收口

- 日期：2026-12-15
- 起点：根 `e4c5cce` / 前端 `c22b407` / 后端 `459c3ac`（三仓 clean）
- 性质：前端 Web Vitals 采集算法与上报去重；后端零改动

## 1. 扫描取证

| 扫描               | 结果                                                                      | 判定         |
| ------------------ | ------------------------------------------------------------------------- | ------------ |
| 后端 Rust 卫生     | `rust_hygiene_scan.py` 扫 602 文件（open 183 / qualified 52）             | 无新增阻塞项 |
| OpenAPI 路由一致性 | 330 文档项 / 426 声明 / 377 运行路由，文档声明未扩大                      | 通过         |
| 权限键一致性       | 前端 175 键 / 300 引用，后端 499 键，全部存在                             | 通过         |
| 敏感路由档位       | 454 路由 / 71 敏感面 / 69 登记，全部有档位                                | 通过         |
| 生产码占位能力位   | `placeholder_flag_scan.py --gate`：0 处、豁免 0 条                        | 通过         |
| 视图可达性         | 151/151 可达，孤儿 0，断链 0，哨兵失配 0                                  | 通过         |
| Web Vitals 生产端  | 全仓仅 `frontendErrorReporter.ts` 一处原生观察器                          | 单一事实源   |
| Web Vitals 消费端  | 列表页按 `name === 'CLS'` 显示比例；后端 CLS 走 gauge，其余按毫秒换算为秒 | 口径一致     |

## 2. 缺陷取证

三个缺陷都出在“指标已经采到，但数值或条数不可信”这一层，业务错误上报链路本身是通的：

1. **`visibilitychange(hidden)` 与 `pagehide` 连续触发时重复落库**：两个监听器都调用
   `flushVitals()` + `flush()`；`send()` 没有同值判断，第一次 flush 清空 buffer 后，
   第二次又把同一组 LCP/CLS/INP 入队并再发一次。移动端切后台/关闭页面时常见两次事件，
   同一次页面访问会留下两份相同采样，Prometheus 直方图也会多计一次。
2. **CLS 累加整页偏移，不是最大会话窗口**：旧实现 `cls += shift.value` 把全页所有
   `hadRecentInput=false` 的偏移相加。Web Vitals 的 CLS 是“最大会话窗口”（相邻偏移间隔
   ≤1s、窗口总长 ≤5s），长会话页面会被系统性高估。举例：`0.1@0ms`、`0.2@500ms`、
   `0.3@2000ms` 三段，旧值 `0.6`，正确值 `0.3`。
3. **INP 取所有 event 时长最大值，且不区分 `interactionId`**：旧实现
   `if (e.duration > inp) inp = e.duration` 会把非交互事件（`interactionId=0`）和单次
   离群事件都算进来。INP 应先按每个 interaction 取最长事件，再取 98 分位；旧算法在
   事件多、离群值大的页面上会偏高，告警更容易误触发。

影响面：

- 同一次访问的重复 vital 行会把 `sys_frontend_error` 中本已占 99.93% 的采样继续放大，
  并让 `stepby_frontend_vital_seconds` 的样本数虚高。
- CLS 高估会直接触发 `stepby-frontend-vitals` 的 CLS 退化告警；INP 高估同理。
- 列表页 `formatVital()` 对 CLS 按比例、对其余按毫秒显示，算法修正后无需改 UI 口径。

## 3. 方案比较

| 方案                                | 做法                                         | 结论                                                                                 |
| ----------------------------------- | -------------------------------------------- | ------------------------------------------------------------------------------------ |
| A. 引入 `web-vitals` 包             | 用官方库计算 LCP/CLS/INP                     | 不采用：项目明确零依赖约束；为一个已有链路新增运行时依赖，收益不抵体积               |
| B. 只修重复上报，不改算法           | 加同值判断                                   | 不采用：数据条数对了，但 CLS/INP 数值仍然错                                          |
| C. 原生观察器 + 正确算法 + 同值去重 | 保持零依赖，按 Web Vitals 定义重写计算与出口 | **采用**                                                                             |
| D. 服务端按 (name,value) 去重       | 后端拦重复                                   | 不采用：服务端无法区分“同一次访问的两次 flush”和“两个用户恰好同值”，且指标已进直方图 |

## 4. 落地

### F1 CLS 最大会话窗口（`utils/frontendErrorReporter.ts`）

- 新增 `LayoutShiftLike`、`ClsState`、`createClsState()`、`addClsEntry()`、`calculateCls()`。
- `addClsEntry()`：忽略 `hadRecentInput`、非有限值、非正值；相邻偏移间隔 >1s 或
  距窗口起点 >5s 时开新会话；`sessionValue` 累加当前窗口，`value` 保留历史最大窗口。
- `calculateCls()` 与观察器共用同一算法，单测可直接喂入偏移序列。

### F2 INP 按 interaction 取 98 分位

- 观察器用 `Map<interactionId, maxDuration>`，只接受 `interactionId > 0` 的事件；
  每个 interaction 只保留最长一次。
- 新增 `calculateInp(durations)`：过滤非有限值/非正值，升序后取
  `ceil(n * 0.98) - 1` 的最近秩；空输入返回 0。
- 汇总时把 Map 的值数组交给 `calculateInp()`，不再取全局最大值。

### F3 同指标同值去重（`emitVital`）

- 模块级 `lastVitalValues: Map<string, number>` 记录每个指标已上报的最大值。
- `emitVital()`：非有限值/非正值直接丢弃；同值或更小值不重发；值变大才更新并 `enqueue`。
- `visibilitychange(hidden)` 与 `pagehide` 仍各自调用 `flushVitals()`，但第二次同值被
  `emitVital` 拦掉；`flush()` 仍执行，保证第一批真正发出去。
- `__testables.reset()` 同时清空 `lastVitalValues`，避免测试间串值；新增
  `emitVital` / `calculateCls` / `calculateInp` 三个测试观测点。

### F4 观察器兼容性保持

- `safeObserve()` 保留：不支持的 entryType 仍静默跳过，不让性能采集影响业务。
- 观察器仍只在 `setupFrontendErrorReporter()` 安装一次，`installed` 幂等标记不变。

### F5 判据

- `frontendErrorReporter.test.ts` 新增：
  - CLS 最大会话窗口：`0.1@0 + 0.2@500 + 0.3@2000` 得 `0.3`，不是 `0.6`；
    `0..5000ms` 六段同窗口得 `0.6`，`6000ms` 另起窗口不再加。
  - INP 98 分位：`1..100` 得 `98`，不是 `100`；空数组、NaN、负数得 `0`。
  - 同值去重：连续两次 `LCP=1000` 只落一条，`LCP=1200` 再落一条。

## 5. 验证

| 命令                   | 结果                                                                                         |
| ---------------------- | -------------------------------------------------------------------------------------------- |
| 变化面                 | **1 file / 16 tests passed**                                                                 |
| `npm run typecheck`    | PASS                                                                                         |
| `npm run lint`         | 0 errors / 0 warnings（`--max-warnings=0`）                                                  |
| `npm run build:prod`   | PASS（`✓ built in 24.24s`）                                                                  |
| `npm run check:budget` | PASS（首屏 JS 435.5/480KB，全部 JS 1904.8/1950KB，单 chunk 257.9/300KB，首屏 CSS 36.6/40KB） |
| 文档门禁               | 17 PASS / 0 FAIL / 0 UNRUN                                                                   |
| 后端 clippy            | PASS（`--all-targets -- -D warnings`）                                                       |
| 仓库级扫描             | Rust 卫生 / 占位 / OpenAPI / 权限键 / 敏感路由 / 视图可达性全部通过                          |
| 后端                   | 零改动（`459c3ac` 不变）                                                                     |

## 6. 同类横向检索

| 维度          | 检索键                          | 命中与判定                                                                                   |
| ------------- | ------------------------------- | -------------------------------------------------------------------------------------------- |
| 同一采集器    | `PerformanceObserver`           | 生产端仅 `frontendErrorReporter.ts`；e2e 的 `perf-throttle-check.mjs` 只测 FCP/LCP，互不复用 |
| 同一 CLS 入口 | `layout-shift`                  | 仅本文件一处；已统一到 `addClsEntry` / `calculateCls`                                        |
| 同一 INP 入口 | `interactionId`                 | 仅本文件一处；非交互事件已排除                                                               |
| 同一致命重复  | `visibilitychange` / `pagehide` | 仅本文件一对监听器；去重收口在 `emitVital`，不是各监听器各写一份                             |
| 同一上报出口  | `source='vital'`                | 采集端 `emitVital`、列表页格式化、后端 gauge/直方图三处口径已核对                            |
| 同一时间单位  | `value / 1000.0`                | 后端只对非 CLS 指标换算秒；CLS 保持比例，未误除                                              |
| 同一采样噪音  | 服务端 `dedupe_identical`       | 仍保留为旧客户端兜底；本次修的是新客户端的根因，不替代服务端闸门                             |

## 7. 已知边界

- 本轮只有 jsdom 单测与生产构建，没有真人浏览器/移动端切后台的手工验收；
  `PerformanceObserver` 在 jsdom 中不可用，算法通过纯函数判据锁定。
- INP 为原生近似实现：按 interaction 取最长事件后取 98 分位，未实现完整 Web Vitals
  的交互计数/ LoAF 归因；与官方库在边缘场景可能有小数级差异。
- CLS 仍是页面生命周期口径，不做 SPA 路由级重置；bfcache 恢复后的新会话窗口按算法自然续算。
- 历史已落库的重复 vital 行不回洗；本轮只阻止新采样继续重复。
- 同值去重是“页面内最大值”语义：指标只可能增长，因此同值不再发；若未来引入会回退的指标，
  需要单独的单调性判断。

## 8. 悬挂提交与 graphify

- 提交前 `python scripts\dangling_audit.py`：**合计 40 枚；基线=有；无新增不可达提交**。
  归档引用 `refs/archive/lint-staged-backups` 覆盖 archived 段登记的 **317 枚**提交
  （本批新增 `66e12d0`，包装归档 tip `55d8c86`，树 `ad00ead` 与提交 `57f7480` 逐字符相同）。
- `graphify update .`：**44291 nodes / 92826 edges / 1653 communities**；
  增量重提取 17/2684 个变化文件，产物在 `graphify-out/`（被 `.gitignore` 忽略，不入库）。
  warning 仍是 2 个 `.sql` 缺 `tree_sitter_sql`、55 个非符号文件跳过；
  community 集合由 1657 变为 1653，478 个保存标签中 278 个按 hub 重命名（`graphify label`
  可重新生成语义名，不影响代码图）。

## 9. 文件清单

- 修改：`stepby-vue/src/utils/frontendErrorReporter.ts`
- 修改：`stepby-vue/src/utils/frontendErrorReporter.test.ts`
- 修改：`stepby-vue/docs/performance.md`
- 修改：`CHANGELOG.md`
- 新增：`docs/optimization/quality-batch-500-2026-12-15.md`

## 10. 后端

- 零改动；后端仍为 `459c3ac`。`sys_frontend_error_service` 的 CLS gauge 与时间指标换算
  已核对，无需修改。
