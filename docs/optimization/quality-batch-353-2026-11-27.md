# b353 质量批次台账（2026-11-27）

> 批次 prompt 同前；变化面轮（b347 全量，下一全量 b357）。双 Explore 新维度扫描（调度/上传/分页/HTTP 语义/吞错/配置缺省/大整数 + 定时器泄漏/v-html/Blob/焦点/可达性/空状态/keep-alive/路由权限），自查 7 维全无命中。

## 一、结论总览

| # | 项 | 级 | 结论 |
| --- | --- | --- | --- |
| F1 | TagsView 全屏态经锁屏/登出走布局卸载，`body.style.overflow='hidden'` 永久残留（恢复只存在于 toggle 关闭分支；/lock 与 /login 是独立路由，Layout 整体卸载；组件重建后 isFullscreen 复位 ⇒ toggle 永远走不进恢复分支；savedSidebarHide 随实例丢失） | 中 | **已修**（`restoreFullscreenState` 单点提取，onBeforeUnmount 全屏态兜底回收） |
| B1 | 上传/存储 io 吞错族（write/delete/list/read 共 10 处 `map_err(\|_\|…)` 把 io::Error 整体丢弃——磁盘满/权限/路径过长不可归因，运维只剩一句通用文案） | 中 | **已修**（全部接 `AppError::with_source`：通用文案进响应、io 根因进 tracing，R8-CONC-016 既有机制；b352 AI 构造点同口径） |
| B2 | 报表订阅推送闸固定 TTL 120s < 大订阅投递耗时（receive_email ≤2000 字符装 ~134 地址 × 串行 `MAIL_SEND_TIMEOUT` 10s = 1340s——第二实例投递中段抢闸 ⇒ **同一轮订阅重复推送**，外部副作用不可撤回） | 中 | **已修**（`report_sub_push_ttl` 按收件人数量级定租约：邮件 10s×2/封 + 站内信 2s/封 + 30s 余量，clamp(120, 3600) 封顶防崩溃恢复窗口拖到天级；120s 保留为空订阅兜底；+可证伪单测 4 断言） |
| B3 | multipart 分块读失败错误原文进响应体（`bad_request(&tr!("…read_failed", e=e))`，b351 bad_request 形态漏网的最后一处 io 家族） | 低 | **已修**（通用文案 + with_source，双语言键去 `%{e}`） |
| B4 | SCIM Users/Groups `startIndex` 无深翻页钳制（u64 原样透传折 `(start-1)*count` OFFSET——恶意/失配 IdP 可触发十亿行扫描，b323 PageDomain 已治而 SCIM 旁路入口漏网） | 低 | **已修**（两列表端点 `min(MAX_PAGE_NUM)`，复用 b323 单一常量） |

## 二、同类横向检索（铁律 3，逐项）

**B1 同判据**（`map_err(|_|` 吞 io/带 source 错误）：upload.rs write/delete ×4、storage/local.rs save/read/list ×6 全部接线；横向复扫 `map_err(|_|` 在 storage/common 路径下仅剩"确实无 source 可附"的 JoinError 已附（map_err(e|…)）与测试；`error.file.read_failed` 键唯一调用方即 B3。

**B2 同判据**（write_guard 固定 TTL vs 动态耗时）：`REPORT_SUB_PUSH_LOCK_TTL_SECS` 是全仓唯一"锁租约覆盖串行外部投递"形态（其余闸均为校验/写库窗，耗时恒定）；横向核对 `with_write_guard` 全部调用方的 TTL 注释，仅此一处需按负载放量。站内信走统一投递内核（本地写库+重试链）按 2s/封保守估算。

**B4 同判据**（分页/偏移钳制）：`PageDomain`（MAX_PAGE_SIZE=100/MAX_PAGE_NUM=1000 + saturating_mul 前钳制，b323）覆盖管理端全部列表；SCIM 是唯一旁路入口（自有 Query 解析）；两端点（Users/Groups）均已接线。回执 `totalResults` 语义不变。

**F1 同判据**（document body 全局态逃逸）：全仓 `document.body.style` 写点复扫——仅 TagsView 全屏一处写 overflow；其余 body 操作（click 监听、classList）均有对位清理（b241 onBeforeUnmount / ContextMenu dismiss）。

**vue 新维度**（代理扫描 + 自查复核）：定时器/监听器（visiblePolling 守卫白名单 + 逐组件具名清理）、v-html（9 点全部先 escape 或 sanitize）、Blob（saveBlob 单源 + 守卫 + 生命周期测试）、焦点归还、键盘可达性（a11y 守卫）、空态/加载态（loadError+ListEmpty 铺满）、keep-alive（useVisiblePolling 四轴裁决）、路由深链（toPositiveInt 闸门）——均无命中；后端新维度：分页上限（b323）、大整数精度（b294）、调度器 panic 隔离（catch_unwind + spawn_tracked）、后台吞错（atomic_write 有孤儿清扫兜底）——均已有治理。

## 三、机制取证

- B2 取舍：写闸租约放量的代价是"实例崩溃后止损窗口变长"（最长 1h），收益是消除重复推送这一不可撤回外部副作用——推送幂等性无法廉价实现（邮件已发出无法撤回），故取放大租约。3600s 封顶 = 现实收件上限（~134 封 × 20s = 2680s）内恒可达。
- B4 复用 `MAX_PAGE_NUM` 而非新常量——b323 的立案文（深翻页 = 全索引扫描）对 SCIM 同样成立，两入口共享同一判据。

## 四、验证（真值回填）

- axum：`cargo check --lib --tests` 绿；`cargo fmt --check` 干净；`cargo clippy --lib --tests` 0 warning（clamp 用法/repeat_n 当轮收敛）；变化面 libtest **186 passed / 0 failed**（新增 `test_report_sub_push_ttl_scales_with_recipients` 4 断言：小订阅兜底 / 大订阅放量 / 巨型订阅封顶 / 空订阅回落）；集成 SCIM/report/upload 用例全绿。
- vue：`vue-tsc` 0 / `eslint` 0；TagsView 族 vitest **15 例绿**。
- 悬挂审计：✅ 无新增不可达提交。
- 终态哈希：见提交记录。
