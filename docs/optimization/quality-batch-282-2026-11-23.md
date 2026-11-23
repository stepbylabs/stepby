# 质量批次 b282（2026-11-23）

- **轮次**：第 55 轮·变化面轮（b281 后一轮，仍按"每十轮一次全量"规则只测变化面 + 受影响面）。
- **起点**：根仓 `51ef0a0` / axum `6a0a650` / vue `7b00b39`，三仓干净；悬挂 22 枚全在基线；门禁 120 把。
- **来源**：① b281 台账 §5 诚实登记的未落地缺陷 T1（下轮首项）；② 四路新方向深审（API 契约/错误处理、前端路由权限、可观测性/测试基建、安全边界）。四路各回读坐实：Explore-1 报 1 P1 + 2 P2，Explore-3 报 1 P1 + 2 P2，Explore-2/4 均无真缺陷。
- **主审回码结论**：两路 P1 全部坐实并立项；Explore-1 的两项 P2 回码判定为误报——成功响应 `trace_id: None` 是 G-13a 明确口径（`test_success_body_omits_trace_id` 钉住）、`sys_notice_service` 中未发现硬编码中文（全是注释与 i18n 键）；Explore-3 的两项 P2 只是命名/搜索面收紧建议而非可证伪缺陷。按"不臆测、不凑数"一律排除，不为此改代码。

## 1. 落地项

| 编号 | 缺陷 | 修复 | 危级 |
|---|---|---|---|
| T1 | `revoke_tenant_sessions` 只扫 `online:*` 与 `sso:rt:*`，**不扫 `sso:at:*`**。AT 签发虽写 `online:{hash}`（source=sso、TTL 同 AT），但三支明确不撤：online 写入失败跳过（`to_json_text_opt` 失败整支跳过）、归属回查失败判 Unproven、绑定解不开；而 `/sso/userinfo` 是公开路由，只验绑定 + `client.enabled`，不查 `tenant_state` ⇒ 这三支里的 AT 在 TTL 内仍可取身份声明。 | 新增与 RT 同构的 `②b` 全量扫描 + `④b` 处置：按绑定 `user_id`/`tid` 复用同一 `kick_decision` 与 `legacy_owner`（扫描必须排在回查**之前**，否则旧绑定 tid=0 全落 Unproven）；命中批量 DEL `sso:at:{h}` + `online:{h}`（与 `revoke_all_for_user` 同生共死口径）；`AccessBinding` 与 `RefreshBinding` 同为 `pub(crate)`；新增 `Site::TenantKickAt`（**追加**到 ALL 末尾，index=4，不打乱历史指标序号）+ 五档 verdict + 独立 INFO/WARN 日志。**返回值契约保持"在线会话数"不变**（初版误把 AT/RT 数加进去，既有计数测试当场假红，已回退）；AT 撤销由键状态、metrics site 与日志作证。形状锁钉住扫描建立动作 + 变异实证；新集成测试覆盖"无 online 键的本租 AT / tid=0 旧绑定 / 他租 AT"三态。 | P1（安全） |
| P1-1 | 初始化种子表有 30 档 `refill_per_second < 0.1`（审计销毁面刻意 0.02/s = 每 50s 一个额度），而后端两个 DTO 与前端表单都写 `min=0.1` ⇒ 管理员打开这些种子行原样保存即 400，合法配置无法回存、i18n 文案也写死 0.1。 | **修校验而非抬种子值**（避免削弱审计销毁面防护）：后端 Add/Edit DTO 两处 `min=0.02`、前端 `min=0.02`、两语言文案 0.02；新增跨仓守卫 `rateLimitRange.guard.test.ts`——L1 后端 min ≤ 种子表最小档、L2 前端 = 后端、L3 两 DTO 同值、L4 i18n 文案同值，附变异实证（任一侧回退 0.1 必红）。 | P1（配置） |
| P1-2 | `ErrorCaptureLayer::on_event` 只从**事件内联字段**取 `request_id`/`path`，但项目的 request_id 是 span 字段（`info_span!("request", request_id = %request_id)`），从不作为事件字段透传 ⇒ 错误面板里这两个归因字段恒空，"按请求检索 / 按路径聚合"两个功能名存实亡。 | 两级归因：事件内联字段优先（向后兼容），空则回退请求 task-local；`request_id` 复用 G-13a 的 `current_request_id()`，`path` 新增 `CURRENT_REQUEST_PATH` task-local，由中间件用 `uri().path()` 写入且经 `normalize_path_for_telemetry` 把数字段折 `{id}`、UUID 段折 `{uuid}`（防按路径聚合高基数）；后台任务无作用域仍留空、不编造。形状锁钉住两级来源 + 变异实证；路径归一化三态测试 + 双层 scope 测试。 | P1（可观测性） |

## 2. 同类横向检索（四维度铁律，逐项）

- **T1 族**（租户维度撤权）：
  - ① 同一判据：全仓按 tenant 撤权的入口只有 `revoke_tenant_sessions`；按 user（`revoke_all_for_user`）与按 client（`revoke_user_client_tokens`）两族已于 b281 接上带扫描兜底，无遗漏副本。
  - ② 同一入口：租户停用 `change_status` 与删除 `remove` 两条主路径都调本函数（`:1848`/`:1995`），一次修复全链路受益；`revoke_tenant_pats_conn` 是 DB 侧 PAT 链路，不同语义。
  - ③ 共享工具：`token_binding::Site` 新增变体后，ALL/label/variant/index 四处同步、`every_site_variant_is_wired_in_production_code` 有生产消费点（`Site::TenantKickAt`）、metrics 渲染按 ALL 自动扩面；`token_binding` 21 例、`metricsdoc` 门禁均绿。`common::session_owner::LegacyOwnerLookup` 复用同一份归属判定，未另造。
  - ④ 测试：3 处既有租户踢线集成用例计数断言在初版实现下假红（返回值契约被改），已恢复契约；4 例全绿 + 形状锁变异实证。
- **P1-1 族**（限流下限）：
  - ① 同一判据：全仓 `refill_per_second` 校验字面量只此 2 处 DTO + 1 处前端 rules + 2 处 i18n 文案，全部已同步并由守卫四腿钉死。
  - ② 同一入口：Add/Edit 两条写路径共用 DTO 结构，守卫 L3 钉住不得漂移；`sys_rate_limit_service` 的 `default` 值（100, 10.0）是读失败兜底，不属于合法区间校验面。
  - ③ 不再有第三处"按 refile 下限"的共享工具；`fieldLimits.guard.test.ts` 只管字段长度，不同族，未混改。
  - ④ 改判据后：守卫 3 例（含 3 条变异）、`cfgparity`/`docnum`/`eolcheck` 门禁全绿。
- **P1-2 族**（错误归因）：
  - ① 同一判据：`common::error::into_response` 与 `common::response::with_trace_id` 早已用 G-13a task-local 填 trace_id，做法一致；本次把同一通道扩展到错误总线，未造第二套归因协议。
  - ② 同一入口：所有 `tracing::error!` 事件都过 ErrorCaptureLayer，一次修复覆盖前端错误面板全部记录；`slow.rs` 的 path 是慢请求专用通道（有独立 `MatchedPath` 来源），不混用。
  - ③ 共享工具：`current_request_id()` 现 3 个调用方（error 响应、response helpers、错误总线），`current_request_path()` 1 个调用方；归一化函数独立纯函数、单测三态。
  - ④ 改判据后：`request_id` 12 例、`error_log` 10 例、`token_binding` 21 例全绿。

## 3. 验证断面（变化面轮）

| 项 | 命令 | 结果 |
|---|---|---|
| T1 集成 | `cargo test --lib tenant_kick_owner_lookup` | 4/4（含新 T1 三态用例） |
| 错误归因 | `cargo test --lib error_log` / `--lib request_id` | 10/10 / 12/12 |
| 观测站点 | `cargo test --lib token_binding` | 21/21（新 Site 全覆盖） |
| 限流服务 | `cargo test --lib sys_rate_limit` | 7/7 |
| 跨仓守卫 | `vitest run rateLimitRange.guard.test.ts` | 3/3（含变异实证） |
| 前端类型/格式 | `vue-tsc --noEmit` / prettier / eslint | EXIT=0 |
| 后端格式 | `cargo fmt -- --check` | 归一后 EXIT=0 |
| 变化面门禁 | `run-gates.py --only metrics --only cfgparity --only docnum --only eolcheck --only dang --only probe --only helmvalues` | PASS 13 / FAIL 0 / UNRUN 0 |
| 悬挂 | `dangling_audit.py`（起点 + 门禁 dangaudit） | 22 枚全在基线、零新增 |

## 4. 终态

- 提交链：axum `88e2a00` → vue `06b6165` → 根仓 `2cbd92d`（主提交）→ 本批基线/哈希回填提交。
- 悬挂：vue husky lint-staged 生成 1 枚 WIP `9e4327f`（tree 与提交后 HEAD 整树相同、`git diff` 零输出 ⇒ 内容已完整落地），已双父包装并入 `refs/archive/lint-staged-backups`（tip `b82fc86`）+ dispositions 完整 40 位 sha 登记；复审合计 22 枚全在基线、零新增。
- 三仓工作树干净、gitlink 与子仓 HEAD 一致；门禁电池仍 120 把（本批未新增/删除门禁）。

## 5. 未落地观察项

- P2 性能：`upload_chunk_handler.rs:260/298` 在 async handler 中同步调用含 `read_dir` 的 `received_from_disk`，违背 `upload_chunk.rs:400` 的 spawn_blocking 契约（scheduler 调用点遵守）。仅影响慢盘/多分片场景的 Tokio worker 延迟，非正确性缺陷，沿用 b281 判断不列入。
