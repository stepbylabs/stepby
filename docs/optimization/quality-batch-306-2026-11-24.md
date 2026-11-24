# 质量轮 b306（2026-11-24）：可靠性扫描收敛确认轮

## 1 本轮定位

b304d 全码 8 面扫描后，本轮继续外扩 14 个此前未系统覆盖的面。**结论：全部闭合，零新坐实项**——
300+ 轮质量工程后，扫描面收敛到"既有防线覆盖"形态。本轮为**零代码改动轮**（仅台账），这是
G1 修正后纪律的正确产出：无缺陷不制造改动，不为了"有产出"而制造无意义 diff。

## 2 扫描面与逐面证据（14 面）

| # | 面 | 证据（回码） | 结论 |
|---|---|---|---|
| 1 | 调度器循环型 job panic 恢复 | scheduler/mod.rs:1158-1171 `AssertUnwindSafe(execute_with_logging).catch_unwind()`，panic 记 job_id/job_name 不影响调度循环；cluster.rs 同款 | 闭合 |
| 2 | tokio::spawn 统一范式 | b72 已建 `common/background.rs`（panic 隔离+超时包装）+ `fail_closed_guard.rs` 形状锁全量扫描（含运行时句柄别名，b102 扩面）；acme/outbox 两处裸 handle.spawn 均有注释声明并收口 | 闭合 |
| 3 | DB 连接池配置 | config_schema.rs 驱动：acquire_timeout_secs/connect_timeout/idle_timeout/max_connections 全部注册 | 闭合 |
| 4 | HTTP 服务器超时 | main.rs:123-126 axum 0.8 改 tower_http TimeoutLayer（请求级）+ 注明系统层需 client_header/body_timeout 纵深；停机 tokio::time::timeout 包裹 | 闭合 |
| 5 | 审计日志写失败 | sys_oper_log_service.rs:1297 `retry_async(OPER_LOG_WRITE_RETRY)` 有界重试；耗尽 error 日志带 oper_url/method/oper_name 可定位；链哈希失败降级 NULL 由后续节点续写 | 闭合 |
| 6 | 后端 i18n key 完整性 | i18n.rs:990 `every_tr_call_key_root_is_a_real_locale_section`（裸 key 回退 L-6 形态守卫）+ `placeholder_problems` 四向占位符双向校验（裸 `{x}`/缺参/多参/双语不等） | 闭合 |
| 7 | v-html XSS 面 | 8 处逐点：HeaderSearch×3（escapeHtml 源文本+关键词）、DetailView（sanitizeHtml）、notice-center（sanitizeHtml）、job（静态 i18n+注释声明）、changelog（escapeHtml+escapeRegex）、preview（highlight.js 转义输出） | 闭合 |
| 8 | 路由守卫异常 | router/index.ts:272 `router.onError` 兜底（isChunkLoadError → 整页刷新） | 闭合 |
| 9 | CSV 公式注入 | audit/handler.rs:223 `csv_escape` + 单测 `csv_escape_neutralizes_every_formula_prefix`/`build_csv_neutralizes_dangerous_business_fields` | 闭合 |
| 10 | Excel 公式注入 | excel.rs 单元格类型化（Text/Number/DateTime/Empty）+ 形状锁 `text_cells_starting_with_formula_prefix_stay_literal`（文本 `=` 开头不成为公式） | 闭合 |
| 11 | 列表请求竞态 | useCrudTable.ts:483 `listGuard.isCurrent(ticket)` 票据守卫丢弃过期响应 | 闭合 |
| 12 | 后台标签页轮询浪费 | `useVisibilityPause.ts`/`useVisiblePolling.ts` 组合式已系统化，7 处消费 | 闭合 |
| 13 | 登录暴力破解 | auth_service.rs L-2 顺序（captcha → rate_limit → fail_count → verify）+ fail_count_from_store 异常态按已锁定（TTL 自收敛） | 闭合 |
| 14 | WS 断线重连风暴 | websocket.ts 指数退避（1s→30s 上限）+ 会话到期禁重连（防 401 风暴）+ b100 实例绑定回调 | 闭合 |

## 3 附带核查（2 面）

- **安全响应头**：security_headers.rs 六件套（nosniff/DENY→SAMEORIGIN/HSTS/CSP/Referrer-Policy/Permissions-Policy）齐备。
- **导出并发饱和**：AI 推理闸 `ai/gate.rs` Semaphore try_admit 满即拒；Excel 导出 EXPORT_MAX_ROWS 行上限 + constant_memory O(1) 内存 + spawn_blocking 隔离（tokio 阻塞池自带 512 上限排队）+ 请求超时——失败形态是优雅降级（排队变慢）非资源死亡，设计内权衡，不动。
- **门禁脚本一致性**：scripts/ 43 个 py 逐个对照 run-gates.py 注册表，唯一"未注册"的 `_deps.py` 为共享内部库（helm/py_console 脚本 import），零游离脚本。

## 4 验证

零代码改动 ⇒ 无变化面测试义务（每十轮全量节奏不受影响；b305 刚做过 vitest 全量 329 文件 3077 条全绿，
b304d 刚做过 clippy -D warnings EXIT 0，HEAD 未变 ⇒ 验证状态延续有效）。

## 5 改动面

- vue 0 文件；axum 0 文件；根仓仅本台账。
- 无悬挂提交新增（无 lint-staged 触发路径）。
