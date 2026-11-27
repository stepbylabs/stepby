# b354 质量批次台账（2026-11-27）

> 批次 prompt 同前；变化面轮（b347 全量，下一全量 b357）。双 Explore 新维度扫描 + 后端维度自查（WS 生命周期/租户隔离、备份三方言原子性 b99、分页钳制、useChart 通道、v-for key 等）。

## 一、结论总览

| # | 项 | 级 | 结论 |
| --- | --- | --- | --- |
| F1 | **审计大屏饼图点击跳转完全失效**：b350 契约"消费端直读 data.businessType"，但 ECharts 事件包装层（useAuditCharts）只透传 `{name}` 把 `params.data` 丢弃 ⇒ code 恒 undefined、`handlePieChartClick` 在 `if (code === undefined) return` 恒短路——b350 的修复在中间层断链，整条"扇区点击反查日志"链路死路（测试 mock 了 on/回调故未抓到） | 高 | **已修**（包装层透传 `data`，类型与 b350 契约对齐） |
| F2 | JobStatsPanel 趋势图裸 `echarts.init` 绕过 useChart 尺寸通道（全仓 8 处图表页唯一漏网）——窗口缩放/侧栏折叠后画布不自适应（setOption 不改变画布缓冲尺寸） | 中 | **已修**（迁移到 `getChart` 单源：实例 + ResizeObserver 归 useChart 统一 dispose，删手工 dispose 与孤儿导入） |
| B1 | **登录 TOTP 验证码无重放防护**：`check_current` 通过后不消耗 code——30s 步长 × skew 1 ⇒ 一个验证码在 ±90s 窗口内无限复用（窃得密码 + 嗅探验证码可窗口内反复登录） | 中 | **已修**（`set_nx_ex` 原子认领 `totp:used:{uid}:{code}` TTL 90s：抢不到 = 已消费，按 code_invalid 同分支计数 + 1003——嗅探重放在第一次复用即失效；+ 集成测试 `test_totp_login_code_is_single_use` 四步断言：裸登录 1003 → 正确码成功 → 同码重放 1003 → disable 复原） |

## 二、同类横向检索（铁律 3，逐项）

**F1 同判据**（事件包装层丢字段）：useAuditCharts 是 audit-dashboard 全部图表事件的唯一桥接层，click 之外无其它消费端；`PieClickParams` 类型同步补 `data` 字段（消费端早已按此形状声明）。测试盲区记档：`auditDashboardFailure.test.ts` 把 `chart.on` 与回调双双 mock，透传链路零覆盖——本轮不做 mock 层面的补测（改 mock 只会复述实现），真值由 b350 的端到端语义与类型对齐保证。

**F2 同判据**（绕过 useChart 的裸 init）：全仓 `echarts.init` 复扫——仅 utils/echarts.ts（单源封装）与 useChart.ts（单源实现）两处，业务组件全部经 getChart 通道。JobStatsPanel 是最后一个漏网，已迁移。

**B1 同判据**（TOTP 校验入口）：全仓 `check_current` 三处——auth_service 登录（修，唯一无认证会话的凭据门）；totp_handler verify@304（紧随 `set_nx_ex` enabled 认领，重放只会撞 already_enabled 幂等）、disable@495（已认证会话 + 密码 + 状态幂等，复用窗口内不产生新副作用）——判定不同，不接线。

**后端代理维度自查**（代理任务输出丢失，改为定向手工扫描）：WS 层（b155/b156/b324 三代治理齐全；租户隔离由 broadcast_to_tenant/broadcast_to_user 承担，全局 broadcast 无业务调用方）；备份恢复（b99 三方言原子性口径立案 + b141 RAII 锁 + 恢复后五族缓存清理 + 调度器重同步）；分页/大整数/调度 panic/吞错——均已有治理，无新立项。

## 三、机制取证

- F1 的教训：b350 修复链路是"扇区数据随行携带 code（构建点）→ ECharts click 携带 data（运行时）→ 消费端直读（契约）"，但**中间的包装层**是 2026 年 6 月 P1-3 时代的旧形状——三段契约中两端改了、中间没人改。跨层契约变更时必须枚举全部中间透传层。
- B1 的 fail-closed 取向：认领写入失败（SharedStore 不可用）⇒ 503 拒绝登录而非放行——与同函数 enabled 查询失败同口径（A.1 铁律：存储不可用不得当"可以继续"）。

## 四、验证（真值回填）

- axum：`cargo fmt --check` 干净；`cargo clippy --lib --tests` 0 warning；变化面 libtest **186 passed / 0 failed**；集成 TOTP **4 passed / 0 failed**（含新防重放用例）+ auth **61 passed / 0 failed**。
- vue：`vue-tsc` 0 / `eslint` 0 / audit-dashboard vitest **4 passed**。
- 悬挂审计：✅ 无新增不可达提交。
- 终态哈希：见提交记录。
