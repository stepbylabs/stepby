# 质量轮台账 b304c（2026-11-24）：B/C 组 13 项二轮重评与 B8 落地

> 指令：重新分析所有复核闭合与挂账的项目，看对本项目是否有意义或提升，重新判断后按推荐方案执行。
> 方法论（b303 定稿）：真实存在且能不破坏链路地修复 ⇒ 修；挂账必须写明触发条件。

## 1 逐项重评结论（B 组 8 项 + C 组 5 项）

| # | 候选 | 二轮重评结论 | 动作 |
|---|---|---|---|
| B1 | 配置 clamp | 上界异常在启动/首请求即暴露于日志与 DB 连接错误（观测面已在）；加 clamp 属替运维写配置 | 维持闭合 |
| B2 | 幂等 cancel-after-commit 窗口 | 两条修法（结果回放/取消保槽）都破坏更大不变量（b184 修好的可重试性 / 响应体可流式）；窗口极窄且无实证数据表明真实发生 | 维持闭合 |
| B3 | AK 时间戳 i64 溢出 | 数学证伪（wrapping 后 abs 仍远超 300s 窗，不可构造） | 维持闭合 |
| B4 | WS 心跳只发不探 | 链路闭合（后端 90s 超时主动断 → 前端 onclose 重连），半开网络最终也由后端断开兜底 | 维持闭合 |
| B5 | ECharts tooltip 拼接 | 数据源为后端内部监控指标（格式固定），非用户可控 | 维持闭合 |
| B6 | DraggableItem `:required` | 画布预览态（schema 驱动的视觉反馈），非运行态表单 | 维持闭合 |
| B7 | status 值域约定 | 生产写路径值域均有源头约束 | 维持闭合 |
| **B8** | **response_cache 写后陈旧** | **白名单唯一端点 optionselect 的内容会被字典类型增/改/删改变；写路径零失效 ⇒ 本进程最长 60s 旧值。moka 有 invalidate_all、AppState 可承载实例——零风险改进存在** | **落地**（见 §2） |
| C1 | PROTECTED_ROUTES 全量派生 | **挂账理由已失效**：`test_scanned_protected_routes_are_registered`（O-5）已以源码扫描实现"路由注册 ⊆ 权限登记"守卫（扫描 >250 条、漏登记即红）——这正是挂账理由里"需编译期宏工程"的测试侧替代，**早已在位**；327 条手工清单降级为人读辅助 | 状态修正：已闭合 |
| C2 | SSO consent ticket get+del 非原子 | **挂账理由已过时**：b274（W-1）已改 `store.consume`（GETDEL 原子取删，sso_service.rs:1037 注释完整记录），"需扩 SharedStore trait"的前提也已失效（consume 原语本就在 trait 中） | 状态修正：已闭合（b274） |
| C3 | MySQL 恢复无事务 | b255 裁决 + restore 收尾动作形状锁（缓存失效序列缺失即红）兜底半态善后；恢复为极低频运维操作 | 维持闭合 |
| C4 | password 策略 | 产品语义层，触发条件（安全合规要求提出）未满足 | 维持挂账 |
| C5 | i18n 静态语言包 | 架构级，触发条件（语言包体积影响首屏）未满足 | 维持挂账 |

**状态修正的价值**：b303 的 C1/C2 是基于"需要做什么"的工程量判断挂账，本轮回码发现**两者所需的能力（源码扫描守卫 / consume 原语）均已存在甚至已用上**——挂账清单里残留过时条目会持续制造"待办"的错觉，修正后待办面收敛到真实存在的 C4/C5 两项。

## 2 B8 落地：response_cache 写路径主动失效

- **缺陷**：白名单唯一端点 `/system/dict/type/optionselect`（字典类型下拉）内容随字典类型增/改/删变化，但缓存层此前"不做写操作失效"——管理页刚加的类型最长 60s 在下拉里看不见（TTL 自愈）；备份恢复整体替换字典类型表后同病。
- **修复**：
  1. `ResponseCache::invalidate_all()`（moka 0.12 同步 API）；
  2. `ResponseCache` 实例从 route_layer 独立 `default()` 收编进 `AppState.response_cache`（独立实例状态下写路径拿不到它，失效会打在没人读的缓存上）；router 挂载改 `state.response_cache.clone()`；
  3. 字典类型写路径 add/edit/remove 三处成功分支配对调用；
  4. 备份恢复收尾 `restore` 补失效（与限流 local_cache 的 P0-H2 同款形状：进程内缓存不随 Redis 键族清理失效）。
- **锁**：
  - 行为锁 `invalidate_all_evicts_cached_entries`（条目真实进缓存 → 失效 → 读不到，防安慰剂）；
  - 跨文件结构锁 `dict_type_write_paths_invalidate_response_cache`（花括号配平提取三个 handler 函数体，各含失效调用；新增写入口漏配对即红）；
  - restore 收尾形状锁补 `response_cache.invalidate_all()` 断言（sys_backup_handler.rs 测试，跟随既有 `invalidate_all_cache` 判据形态）。
- **语义边界**（文档同步更新）：本进程失效即时生效；多实例其它节点按 TTL 60s 自愈（进程内缓存不跨节点，属本层既有边界，非本轮引入）。
- **四维度横查**：① 同一判据——invalidate_all 唯一实现，消费面 4 处（3 handler + restore）全配对；② 同一入口——optionselect 白名单端点唯一、字典类型写路径三处唯一（字典**数据**写路径不影响类型下拉，无需失效）；③ 渲染分支——前端零改动（后端行为变化 = 更快看到新值）；④ 共享工具调用方——AppState 新字段构造点唯一，全量 cargo check + clippy -D warnings EXIT 0。

## 3 验证（变化面）

| 项 | 结果 |
|---|---|
| cargo check --workspace | EXIT 0 |
| cargo clippy --workspace --all-targets -D warnings | EXIT 0（两轮） |
| response_cache 单测（含 3 新测试 + 掩码反证） | 15/15 |
| sys_backup_handler 形状锁（含新断言） | 2/2 |
| dict 相关单测/集成 | 20/20 |
| response_cache 集成（含新端到端用例 (e)） | 6/6 |
| 变异实证 | 摘掉 dict_type_add 失效调用 ⇒ 端到端用例精确红（"新增后必须立即反映"）；裸 contains 被注释行骗绿的弱点由掩码+反证修复 |

## 3b b304d 追加轮（全码扫描 8 面 + B8 端到端补强）

### 扫描面结论（全部回码）

| 面 | 结论 |
|---|---|
| addEventListener/removeEventListener 配对 | 生产码 ~48 注册 48 清理，抽查 6 个高风险文件（TreePanel 拖拽临时监听/Tour/HeaderNotice popper 动态属性/Cache 系/lock/dashboard）配对全正确；应用级全局监听（main.ts/crossTab/keyboard/useNetworkStatus）不清理属合理设计 |
| setInterval 清理 | 抽查 4 持有文件（useRetryAfterLock onScopeDispose/404 onBeforeUnmount/workbench onUnmounted/useSessionTimeout onBeforeUnmount）全配对 |
| TODO/FIXME 残留 | 两仓生产码 0 处（3 处命中全为测试夹具/历史注释引用） |
| 空 catch 吞异常 | vue 0 处；axum `let _ =` 命中全为测试夹具/守卫扫描器自身/合理忽略（JoinHandle 等待、列宽装饰性设置），fold_scan 零豁免纪律在位 |
| `as any`/`@ts-ignore` | 真实 any 仅 ai/panel 模板 1 处 → 已修（类型推断已覆盖，内联注解纯多余）；@ts-nocheck 仅 unplugin 自动生成文件 |
| window.open/target=_blank 安全属性 | printTable（opener=null 等效 + 单测钉住）/RightPanel（rel 属性在位）闭合 |
| route.query 数字解析 | oauthlogin 全 typeof 守卫/tool/gen toPositiveInt/recording Number.isInteger/operlog applyRouteQuery 校验——全防护 |
| 错误边界/优雅停机/分片上传 | App.vue 全局 onErrorCaptured 上报 + SIGTERM 10s 超时 + 调度器关闭；upload.ts b118 重试判据/b188 会话失效/abort 清理完备 |

### B8 连带补强（铁律：修复后立即横查同类）

1. **进程内缓存面横查**：moka 实例仅 response_cache/rate_limit 两处（均有失效路径）；其余 OnceLock 全为启动期只读快照（features/gate/breaker/config_policy WARNED 去重集），无写后失效缺口。
2. **端到端集成测试 (e)** `test_dict_type_write_invalidates_optionselect_cache`：写前快照 → 新增类型 → optionselect 必含新类型 → 删除 → 必不含——真实应用栈（oneshot）端到端坐实写后失效；变异实证摘掉失效调用即红。
3. **结构锁掩码强化 + 反证**：变异过程中发现裸 `contains` 会被**注释行**骗绿（`// state.response_cache...` 仍含该子串）——判据改在 `masked_body_source`（注释/字符串掩码）之后提取，并加反证用例（合成注释形状必须被抓）钉住掩码的承重性。

## 4 改动面

- axum 7 文件：`middleware/response_cache.rs`（invalidate_all + 文档 + 3 新测试 + fn_body 泛化）、`state.rs`（字段 + 构造）、`router/mod.rs`（共享实例挂载）、`handler/sys_dict_handler.rs`（三处配对失效）、`handler/sys_backup_handler.rs`（恢复收尾 + 形状锁断言）、`integration_tests/response_cache.rs`（端到端 (e)）。
- vue 1 文件：`views/ai/panel/index.vue`（模板内联 `(c: any)` → 类型推断）。
- 根仓台账 + CHANGELOG + gitlink。
- 提交序：axum → vue → 根仓。
