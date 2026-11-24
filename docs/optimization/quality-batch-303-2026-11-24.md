# 专项清理台账 b303（2026-11-24）：G1 挡案候选全面重评与落地修复

> 用户裁决（原话要点）："无真实受害者不立项"不是挡箭牌，有问题就要优化修复。核查之前所有类似情况整理成**待核实清单**，全部重新深入分析是否有更好的优化修复方案，有则修复。
>
> 本轮方法论修正：G1 判例（b238）的本意是"不制造**假功能**"（占位/TODO/mock），不是"发现问题也放着"。此后判定标准改为：**真实存在且能不破坏链路地修复 ⇒ 修**；只有"修法本身会引入更大风险（破坏协议/回归既有行为）"才挂账，且挂账必须写明触发条件与触发时的动作。

## 1 起点与基线

- 起点：根仓 `d088e5b` / axum `a07bca6` / vue `42ba63e`（b302 终态），三仓 tracked 干净、gitlink 一致、悬挂 23 枚无新增。
- 基线门禁：`_b303_baseline.log` 21 把 **PASS 21 / FAIL 0 / UNRUN 0**（b302 跑批，起点与 b302 终态一致未变）；本轮修后重跑变化面（见 §4）。
- **待核实清单**：237 份台账全文检索 `无真实受害者|不立项|证伪|挂账|无当前受害者|未来风险`（721 处），去重合并为 17 项（见 §2），逐项回码重评。

## 2 待核实清单与逐项重评判定（17 项）

### A 组：本轮落地修复（4 项）

| # | 候选 | 原挡案理由 | 重评结论 → 修复 |
|---|---|---|---|
| A1 | CSV 纯数字豁免双端口径差异（b302 发现） | "两端都安全，无安全后果" | 注释声称"同口径"实为漂移——`-1e999` 前端放行/后端中和。口径漂移必须消除（否则未来任一端改动无对齐基准）。**修复**：前端 `isPlainNumber`（字符集白名单+`Number.isFinite`）逐输入对齐后端 `f64::is_finite`，双语测试补 `-1e999` 用例 |
| A2 | AK 签名不含 query（b217 起挂账） | "纳入签名破坏外部客户端协议" | 协议确实不能改，但**服务端可 fail-closed**：带 query 的请求其 query 不受签名保护，与其靠"当前唯一端点无参"的偶然，不如结构上拒绝（客户端去掉 query 重签即可，无任何合法客户端被破坏——协议文档本就写 PATH）。**修复**：`verify_and_inject` 第 0 步拒绝 query（401+`query_not_covered` 双语文案），模块头写明协议约束，形状锁钉住"闸必须在验签/nonce 之前" |
| A3 | getJSON 形状未校验（b250 降级） | "脏数据由通道清理"——只挡语法错误 | 重评坐实**形状错误穿透**：3 处调用方（菜单收藏/最近视图/标签页）裸 `as T[]` + truthy 兜底，对象形状会让 `.filter()` 抛 TypeError；且 `useDashboardLayout` 已有 normalize 范式——同族漏网。**修复**：`webStorage.getJSONArray`（形状不符返回 [] **不清理原值**——可能是新版本结构，盲删丢数据）+ cache 插件透传 + 3 处调用方收敛；4 条测试（往返/形状错不清理/语法脏/空 key） |
| A4 | Pagination pageSize 双请求（b231 挂账"无回码实证"） | 挂账 70 轮从未坐实 | **本轮坐实**：el-pagination 改 size 且当前页超界时连发 size-change + current-change（内部钳页补发），两 handler 各自 emit ⇒ 双请求；且 size-change 里读 props.page（父渲染未 flush）是**旧页码** ⇒ 首个请求参数错位。**修复**：`requestSoon` 同渲染周期合并出口（多次调用只 emit 最后一次、参数取最终值；跨事件循环独立点击不受影响）+ size-change 用局部钳页值；新建组件测试 5 条 |
| A4' | flow/designer 裸用 el-pagination 双事件（A4 四维度横查发现） | 同上 | 横查发现 3 页绕过统一组件：仅 flow/designer 同时绑 `@size-change="load"` + `@current-change="load"` ⇒ 同参数双请求（operlog 归档固定 size 无 sizes 选择器、dataRule layout 无 sizes，均无双请求面）。**修复**：`requestLoad` 同周期合并（与 A4 同语义）；103 条 flow 相关测试全绿 |

### B 组：重评后维持闭合（理由经本轮复核仍成立，8 项）

| # | 候选 | 复核证据 |
|---|---|---|
| B1 | 配置 clamp | 全字段无符号类型，负值 TOML 反序列化即失败（fail-closed）；上界异常配置在启动/首请求即暴露于日志与 DB 连接错误——修 clamp 属"替运维写配置"，收益不抵行为变更风险 |
| B2 | 幂等 cancel-after-commit 窗口 | 触发窗（commit 后、Response 返回前 future 被 drop）极窄；"结果回放"需把响应体（可流式）序列化进双档 SharedStore；"取消即保槽"回退 b184 修好的可重试性——两条修法都破坏更大不变量 |
| B3 | AK 时间戳 i64 溢出（b300 列候选） | 精算：`now-i64::MIN` wrapping 后 abs 仍远超 300s 窗，无法构造回绕落窗——数学上不可触发 |
| B4 | WS 心跳只发不探 | 后端 90s 心跳超时主动断开 + 前端 onclose→重连（b255 回码坐实的已守卫对照组） |
| B5 | ECharts tooltip 拼接 used_memory_human | 数据源为后端内部监控指标（格式固定），非用户可控 |
| B6 | DraggableItem 设计态 `:required` | 画布预览态（非运行态表单），schema 驱动的视觉反馈 |
| B7 | status 值域全仓约定（b249 降级） | 回码确认生产写路径值域均有源头约束 |
| B8 | response_cache HTTP 级 60s 陈旧 | 字典写路径已失效业务缓存 `dict:*`；HTTP 级 60s TTL 自愈为注释明示的权衡 |

### C 组：确认维持挂账（修复会破坏更大不变量/属架构级，5 项——每项写明触发条件）

| # | 候选 | 挂账条件（触发时必须处理） |
|---|---|---|
| C1 | PROTECTED_ROUTES 全量派生（327 条手工清单） | axum Router 无路由枚举 API，静态派生需编译期宏工程；**触发**：新增受保护路由漏登记被 test_all_protected_routes_covered 抓到时 |
| C2 | SSO consent ticket get+del 非原子 | 需扩 SharedStore trait；触发条件：票据泄露+存储故障并发 |
| C3 | MySQL 恢复无事务 | 已知设计（b255 裁决）；**触发**：恢复中断导致半态时 |
| C4 | password 策略（复杂度/有效期） | 产品语义层；**触发**：安全合规要求提出时 |
| C5 | i18n 静态语言包（不按需加载） | 架构级；**触发**：语言包体积影响首屏时 |

（Pagination 双请求与 getJSON 形状两项已从"挂账"移入 A 组修复；原 15 项挂账清单中的 DST 歧义时刻、租户配置兜底、并发写唯一约束、发布包架构校验、PageDomain.limit、全局搜索下划线、sensitive_route 采集面、fieldLimits 对账、G6-F4 等此前批次已逐项结清或并入上述分类。）

## 3 逐项落地与四维度横查

### A1 CSV 口径对齐（`stepby-vue/src/utils/csv.ts`）

- 判据从单正则改为**字符集白名单 + `Number.isFinite`**，与后端 `is_plain_number`（字符集 + `f64::parse` + `is_finite`）逐输入一致；`-1e999`/`+1e999` 不再豁免（与后端同判），范围内指数（`-1e308`/`1e-300`）仍豁免。
- **横查**：①同一判据——前端 NUMERIC 仅 csv.ts 一处；②同一入口——csvEscape 唯一（ai/panel 导出）；③无 UI 分支；④共享工具调用方——csvEscape 仅 1 处消费，行为变化方向为更安全（超范围数字加前缀成文本）。
- 测试：csv.test.ts 13 条（含新增 b303 对齐 4 断言）全绿。

### A2 AK query fail-closed（`stepby-axum/src/middleware/ak_sign.rs`）

- `verify_and_inject` 第 0 步：`parts.uri.query().is_some()` ⇒ 401 + `error.ak.query_not_covered`（双语新增，放在头提取/验签/nonce 之前——早失败不烧 nonce）。
- 契约沿用 `ak_fail!` 统一 401（集成测试首版断 400 被真实运行抓出——正是"每步可证伪"的价值；401 与错签/超窗/重放同族：都是"该请求无法验证"，客户端分支不变）。
- **横查**：①同一判据——string_to_sign 构造全仓唯一（im_robot/sms/s3 是各自 provider 的独立协议，语义不同）；②同一入口——ak_sign_middleware 唯一验签口；③无 UI；④ak_protected_routes 仅挂 open_profile。
- 测试：单测形状锁 `test_query_fail_closed_is_first_step_of_verify`（闸必须先于第 1/5/6 步 + 文案键）+ 集成测试 5.1（带 query 签名正确也 401+文案）全绿。

### A3 getJSONArray 形状校验（webStorage + cache 插件 + 3 调用方）

- **横查**：①同一判据（数组形状校验）——全仓 `as T[] | null || []` 形态 3 处全收口，`normalizeLayout`（对象形状）不同族保留；②同一入口——cache.local.getJSONArray 新透传；③渲染分支——tagsView 持久化读口唯一；④共享工具——getJSONArray 新单源。
- 语义差异点：形状错**不清理原值**（与语法脏数据清行不同——可能是新版本写入的新结构，盲删丢数据），测试钉住该差异。
- 测试：cache.test.ts +6 条、tagsView 既有 68 条全绿（测试 mock 同步生产语义）。

### A4/A4' 分页双请求（Pagination 组件 + flow/designer）

- 组件：`requestSoon` 合并出口 + size-change 局部钳页值（修复首版 emit 旧页码被组件测试抓出——变异实证）；跨事件循环独立点击不受合并影响（测试钉住）。
- **横查**：①同一判据——全仓 `@size-change`/`@current-change` 监听除统一组件外仅 flow/designer 一处双绑（operlog/dataRule 无 sizes 选择器无双请求面，逐点判定）；②同一入口——`<Pagination>` 组件 45 页消费，行为变化为"双请求→单请求+参数修正"，对外契约（pagination 事件）不变；③渲染分支——无；④共享工具——scrollTo 调用时机移入 flush 后，无语义变化。
- 测试：新建 index.test.ts 5 条全绿 + flow 全部 103 条既有测试回归全绿。

## 4 验证（变化面）

| 项 | 命令 | 结果 |
|---|---|---|
| vitest 全量（3045 条） | `vitest run` | **325 文件 3045 条全绿**（含首轮门禁抓出的 useRecentViews mock 缺方法 11 条——已修 mock 后复跑） |
| ak_sign 单测 + 形状锁 | `cargo test --lib middleware::ak_sign::tests` | 7/7 |
| ak_sign 集成测试（含 query fail-closed） | `cargo test integration_tests::ak_sign` | 1/1（首版断 400 被真实运行抓出 → 改 401 契约） |
| vue-tsc / eslint（修复文件） | `vue-tsc --noEmit` / `eslint --max-warnings=0` | EXIT 0 |
| clippy | `cargo clippy --workspace --all-targets -- -D warnings` | EXIT 0 |
| i18n 守锁（新键双语对称） | `cargo test --lib every_i18n` | PASS |
| 变化面门禁（除 vitest 外 33 把） | `run-gates.py --only`（`_b303_final.log`） | PASS 33 / FAIL 0（vitest 单独全量复跑见上） |

**首轮门禁抓出的自检缺口**（如实记录）：①集成测试首版断 400，实际 `ak_fail!` 统一 401——契约修正；②分页组件测试首版断言旧页码 emit，暴露 handleSizeChange 读未 flush props 的残留缺陷——改局部钳页值；③useRecentViews 测试 mock 缺 `getJSONArray`——改共享工具后测试 mock 同步（这正是"共享工具改动调用方全跑"铁律的实测价值；其余 5 个 mock 的被测对象不调用该方法，无实际影响，不制造无意义 diff）。

## 5 终态回填

- **改动面**：vue 8 文件（csv/webStorage/cache/3 调用方/Pagination+新测试/flow designer）；axum 4 文件（ak_sign/双语 yml/集成测试）；根仓台账 + CHANGELOG + gitlink。
- **方法论修正落档**：G1 判例收窄为"不制造假功能"；"真实存在且能不破坏链路地修复 ⇒ 修"；挂账必须写明触发条件。
- 提交：vue → axum → 根仓（台账/CHANGELOG/gitlink）。
