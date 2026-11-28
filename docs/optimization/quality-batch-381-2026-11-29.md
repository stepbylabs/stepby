# 质量优化批次 b381（2026-11-29）

## 一、立案：b334 两条"记档待查"观察项的当轮闭环（铁律 4）

### 观察项 1：录制徽标 z-index 2500 压住重登录弹窗（P3 存疑）

回码核实：**已由 b347/b352 闭环**——`OpRecordingIndicator/index.vue:49-53` 注释明示
"全局悬浮件 z-index 走 EP 弹层池（useZIndex），**显示时**取号"，`RecordingCommandMenu`
同款（b352，原硬编码 3100 已删）。硬编码 2500 不存在，非缺陷，记档结案。

### 观察项 2：useMobileTableCards 的 data-label 切语言可能冻结（i18n 第七族潜在）

回码实锤——**猜想成立且比记载的更严重**（两条缺陷腿）：

| 腿 | 机制 | 后果 |
|---|---|---|
| ① 一次性注入排除 | 注入后给表挂 `has-mobile-cards`，`scheduleInject` 以 `:not(.has-mobile-cards)` 永久排除该表；换页/排序/筛选重建的 tbody 新 td 拿不到 data-label | 卡片列名消失（CSS `content: attr(data-label)` 落空，回落无列名分支） |
| ② observer 只听 childList | vue-i18n 切语言就地更新表头文本节点（不动 DOM 结构），childList 不派发 | data-label 冻结旧语言，切语言后列名与内容错位 |

注释宣称"含分页/排序/筛选触发的重渲染自动生效"与实际行为相反。
`has-mobile-cards` 在 CSS 中零引用（卡片化开关是 `no-mobile-cards` 反向排除）——
它是纯 JS 侧"已注入"标记，删除无 CSS 影响。

## 二、修复（全部真实实现）

1. **注入幂等全量**：去掉"一次性注入 + has-mobile-cards 排除"，`injectLabelsIntoTable`
   每次调用都重新映射全表（`setAttribute` 是 attribute 变化，不触发本 observer 的
   childList/characterData 判据 ⇒ 幂等重跑不会自我循环；rAF 一帧一次节流兜成本）。
   合并表头表挂 `no-mobile-cards` 保持；列结构变化使合并消失时重评**摘除**标记并注入。
   无列名（如多选列）td 显式 `removeAttribute('data-label')`（对齐 CSS `:not([data-label])`
   紧凑分支，避免残留旧列名）。
2. **observer 补 `characterData: true`**：切语言的表头文本更新可触发重注入；
   刻意**不监听 attributes**（自身写 data-label 不会自我循环）。
3. **stopObserver 清理扩员**：`no-mobile-cards` + `has-mobile-cards` 一并摘除，
   重开时由注入重新评估。
4. `injectLabelsIntoTable` / `scheduleInject` **导出**：jsdom 的 MutationObserver
   派发时序在 vitest 下不可靠（同配置独立实例时通时断，b381 实测三轮诊断），
   行为测试同步直调注入单元；observer 的"变化 → scheduleInject"接线由形状锁钉源码。

## 三、行为测试（useMobileTableCards.test.ts，8 用例）

注入映射 / **换页重建 tbody 后重注入**（旧实现红腿①）/ **切语言重注入跟随新语言**
（旧实现红腿②）/ 合并表头跳过 + 合并消失重评摘除 / scheduleInject 全表 / 关闭开关
标记类清理 / 形状锁×2（observer 配置 childList+characterData 无 attributes、
回调接 scheduleInject、开启/关闭双臂接线、immediate）。

**变异实证**：`scripts/tmp_mutate_b381.py`（已删）把注入函数退回旧版一次性语义
（入口 `has-mobile-cards` early-return + 出口挂类）⇒ **恰两条缺陷腿红**（换页/合并
重评），还原（cp+utime）后 8/8 复绿。

## 四、同类横向检索（四维，强制）

| 维度 | 检索键 | 命中与判定 |
|---|---|---|
| ① 同一判据 | "注入一次 + 排除标记"模式全仓 | `has-mobile-cards` 唯一（本文件）；无第二处同族 |
| ② 同一入口 | MutationObserver 使用点全仓 | CommandPalette/Editor/RecordingCommandMenu/TreePanel/useAliveGuard/useSessionTimeout/useNetworkStatus 等逐个回码——均为"监听变化做动作"或"单次初始化"，无"标记后排除自身重处理"形态 |
| ③ 同一渲染分支 | `attr(data-label)` CSS 消费 | index.scss 卡片块唯一消费点；ip-location/detailDrawer 的 `:data-label` 是静态模板绑定（Vue 响应式），无此缺陷 |
| ④ 共享工具调用方 | `MOBILE_BREAKPOINT` / mobileTableCards prefs | useMobileFilter.test 既有形状锁（两把断点共用单一事实源）不变；本轮零改动该契约 |

## 五、验证

- `useMobileTableCards.test.ts` 8/8；变化面（useMobileFilter×2 / TenantColumn）全绿；
  vue-tsc 0 error（见 §六终态）
- 提交：vue 本轮提交；根仓台账 + CHANGELOG + 子仓指针。
