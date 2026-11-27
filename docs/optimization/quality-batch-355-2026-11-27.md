# b355 质量批次台账（2026-11-27）

> 批次 prompt 同前；变化面轮（b347 全量，下一全量 b357）。vue 代理扫描 5 条命中；axum 代理任务输出丢失（TaskList 清理），后端候选改为定向手工扫描立项（3 条全部回码核实）。

## 一、结论总览

| # | 项 | 级 | 结论 |
| --- | --- | --- | --- |
| V1 | **通知中心深链 `?id` 残留**：消费 `?id` 开窗后全程不清参 ⇒ F5/分享链接反复自动开窗、重复发 getNotice（公告已删时每次进入重复弹"公告不存在"）。b172 recording 页已确立"落地后清参"模式而本页未对齐 | 中 | **已修**（`clearDeepLinkQuery` 按 b172 模式，consume 即清） |
| V2 | **userPrefs.timezone 死旋钮**：偏好对话框提供 9 时区选择并持久化，全仓 0 个运行时消费点（时间渲染固定浏览器本地时区）——"界面以为有、实际没有"的假旋钮（b151 假配置同族） | 中 | **已修**（移除 UI 段 + 9 时区选项 + 双语言 11 孤立键；存量已存值随 prefs 合并自然忽略；用户级时区展示需服务端 UTC 全链路换算，属新功能非缺陷修复） |
| V3 | 代码生成页深链 `?t` 残留：一次性 token 被 keep-alive F5 重放 ⇒ "重置筛选 + 回跳深链页码"每次刷新重演 | 低 | **已修**（落地即清 `t`/`pageNum`，b172 同模式） |
| V4 | FileUpload 长无空格文件名（哈希名）撑破宿主容器且无全文提示 | 低 | **已修**（min-width:0 + ellipsis + title，flex 子项收缩语义对齐全站收口模式） |
| V5 | useColumnPreferences 的 applyTo/watchColumns 生产死代码（全仓仅测试命中），头部注释仍在指引该用法——其形状缺"至少保留一列"守卫，存档 key 失效时整表列隐藏为空 | 低 | **已修**（删除两函数，注释改指向 useTableColumns 注入式路径；测试重写为注入面契约三用例） |
| B1 | **数据集列探针 MySQL 分支结构性失效**：`CREATE TEMPORARY VIEW` 在 MySQL 是语法错误 ⇒ 探针必然 None，`SELECT *` 模板永远落到词法推断只推出 `col1`（b343 注释已点名但未修） | 中 | **已修**（MySQL 分支改 `CREATE TEMPORARY TABLE … LIMIT 0`（优化器短路不执行全查询）+ `SHOW COLUMNS` 读列 + `DROP TABLE` 清理；LIMIT 0 前剥尾分号；形状锁扩员钉住四字面量 + 剥分号前提） |
| B2 | **metrics 路径标签无界基数**：fallback/未匹配请求没有 MatchedPath（axum 不注入），此前回落 raw path 直接做标签 ⇒ 扫描器任意随机路径每次探测创建新指标序列 | 中 | **已修**（折叠成 `"unmatched"` 常量；总量/状态码口径保留；+ 形状锁两断言防回退 raw path） |
| B3 | **414/431 传输层拒绝漏计**：uri_length_guard 挂在 monitoring **之外**（后添加=外层），短路响应到不了 metrics.record——恰是该防护 targeted 的扫描流量在指标上失明（与同族 408/413/415 计数口径矛盾） | 低 | **已修**（层序重排：monitoring 外移到 uri 外、uri 仍保持在 request_id 外——locale 协商先于 uri（i18n 测试口径不变）、被拒请求不生成 trace_id 的取舍不变） |

## 二、同类横向检索（铁律 3，逐项）

**V1/V3 同判据**（深链 query 落地不清参）：全仓 `route.query` 消费点复扫——recording（b172 已清）、notice-center（修）、gen（修）、dict/data 与 job/log（`toPositiveInt` 闸门消费、无残留开窗语义）、redirect（isSafeRedirect 消费即跳离）——无其他残留点。`clearDeepLinkQuery` 两处复用同一命名/形态，未抽公共函数（各页 query 键不同、体量两行，抽象收益为负——在两处注释互指）。

**V2 同判据**（偏好对话框假旋钮）：UserPrefsDialog 全字段逐个核对运行时消费点——density/sortOrder/watermark/sessionTimeout/mobileTableCards/followSystemDark 均有消费；timezone 是唯一死字段，UI 与持久化模型一并收口（模型字段保留兼容存量存储，测试引用 `DEFAULT_USER_PREFS.timezone` 不受影响）。

**B1 同判据**（方言分支探针）：report_dataset 的三方言分支全貌核对——preview 执行（shared `query_all_raw`）、导入路径无探针；SQLite/PG 探针路径保持不变。`strip_trailing_semicolon` 追加点与既有形状锁（`preview_limited_sql`）同判据——MySQL 建表追加同走该前提并写进形状锁。

**B2/B3 同判据**（metrics 标签基数与层序）：monitoring_middleware 是唯一 record 出口；MatchedPath 缺失面 = fallback 族（api_not_found/spa_or_api_not_found/method_not_allowed）全覆盖于 `"unmatched"`；层序重排后 locale(外)→monitoring→uri→request_id(内) 的既有两条取证（i18n 协商测试、trace_id 取舍）均不受扰，`integration_tests::i18n_keys`/`uri_limit`/`switch_modes` 全绿。

**vue 无命中维度**：unhandledrejection（main.ts 四源 + dialog-cancel 区分 + 守卫测试）、权限指令（mounted+updated 双钩子 + 权限集仅登录时变更）、EP locale 同步（el-config-provider 响应式）、列偏好持久化（交集语义 + reportPersistWrite 单出口）、PDF 导出（重入闸 + 白底克隆 + 分页策略）——均已有治理。

## 三、机制取证

- V2 的修复方向裁决：接线用户级时区 = 服务端下发 UTC 时间戳全链路换算的新功能（涉及 VO 展示串口径与导出/邮件三面），非缺陷修复——按"当轮给默认实现"铁律取"移除假旋钮"（默认值=现状等价），并在代码注释留档后续路径。
- B1 的 LIMIT 0 取舍：`WHERE 1=0` 包裹需子查询（重复列名会炸），`AS {sql} LIMIT 0` 直拼由优化器短路——两害取其轻，前提（剥尾分号）进形状锁。
- B3 的层序方向教训：`.layer` 后添加=外层，重排时先写目标 flow 序再倒推代码序（第一版就写反了，靠"locale→monitoring→uri→request_id→timeout"目标序自查纠正）。

## 四、验证（真值回填）

- axum：`cargo fmt --check` 干净；`cargo clippy --lib --tests` 0 warning；变化面 libtest **187 passed / 0 failed**（新增 monitoring 形状锁 1 + dataset 形状锁扩员）+ dataset 26/0 + uri_limit/i18n_keys/switch_modes 44/0 + i18n/ws 11/0。
- vue：`vue-tsc` 0 / `eslint` 0 / vitest：useColumnPreferences 重写 3 例 + settings 4 例 + utils 族全绿。
- 悬挂审计：✅ 无新增不可达提交。
- 终态哈希：见提交记录。
