# 质量优化台账 b255（2026-11-22）

## 1 起点与基线

- 起点：根仓 `6ccfa19` / stepby-axum `f0cea2d` / stepby-vue `2815e81`，三仓 tracked 干净、无 stash、gitlink 逐字符一致；悬挂审计 18 枚全在基线、归档覆盖 172 枚、无新增。
- 本轮性质：**第 28 个质量轮（变化面轮，全量断面仍 b247 第20轮）**——按「每十轮一次全量」规则不跑全量。四路深审（前端新方向/后端新方向/门禁判据鲁棒性/部署运维新方向）并行后台运行，四路报告全部回读；结论一律主审亲自回码 + 端到端复现判定，不采信摘要。
- 基线门禁：`_b255_baseline.json` 71 把 **PASS 71 / FAIL 0 / UNRUN 0**，EXIT=0（273s）。
- 立项：**3 项**（F1 前端 WS 重连耗尽静默 P1、B1 后端分片上传放大 DoS P1、G1 文档引用判据漏判 P2）。三项均有可证伪锁；F1/B1 有真实受害者链。

## 2 深审结论汇总（逐条回码判定）

- **前端路**（已回读）：报 2 项。F1（P1）坐实——`websocket.ts` 的 `reconnectFailed` 事件零订阅者，WS 通知永久静默；F2（P2）"心跳只发不探"经主审回码降级——后端 `ws_handler.rs:499` 有 90s 心跳超时主动断开 + 前端 onclose→重连兜底，半开连接会被清理，属已守卫对照组。
- **后端路**（已回读）：报 4 项。B1（P1）坐实——分片落盘无单片字节数上限校验，累计落盘可达 `total_parts × body_limit`；B2（P2-）"同意票据 get+del 非原子"经回码降级——有明确 WARN 留痕、需票据泄露+存储故障并发、强参数绑定，且修法要扩 SharedStore trait，本轮挂账；B3（P3）"MySQL 恢复无事务"是已知设计权衡、B4（P3）"discovery 少报 pairwise"属元数据漂移，均挂账。
- **门禁路**（已回读）：报 1 族 2 项 G1（P2）——反引号包裹的 `§` 引用与 `## §N` 标题判据缺口，61 条真树合法引用沉在未判桶，同源同批修。
- **部署路**（已回读）：0 立项。报的 CI compose-config 路径断裂、preflight 口令进 argv、日志无清理、redis LASTSAVE 秒级判据四项，经主审逐条回码均属环境/取舍/已守卫；另 b255 已挂账的 Helm RWO / scheduler env / RUST_LOG 三项不重复报。

## 3 立项实施与四维度同类横向检索

### F1（P1）WS 重连耗尽静默失效（前端）

- **根因**：`websocket.ts` 在自动重连 10 次（约 95s）耗尽后 `emitter.emit('reconnectFailed')`，但 `notification.ts` 只订阅 open/close/notice/operLog/system 五个事件——全仓 `reconnectFailed` 的唯一订阅者在测试文件里。注释承诺"UI 可展示提示并允许手动重连"从未落地；`forceReconnect`/`getReconnectInfo` 也只有测试调用。后果：公告/操作日志/系统消息/强制下线等 WS 推送永久静默，用户无感知、无恢复入口。
- **修法**：`notification` store 增 `reconnectFailed` 标记，模块级具名回调 `onReconnectFailed` 接住事件（置标记 + 通知中心留系统消息）；`onOpen`/`disconnect` 双向清标记；新增 `reconnect()` action 走 `wsService.forceReconnect()`；新建 App 级 `WsReconnectNotice` 横幅（仿 SwUpdateNotice 的非模态可点提示，与 SW 提示同区时用 offsetStyle 错开）提供真实"重新连接"按钮。i18n 中英各加 `wsReconnectFailed`/`wsReconnectRetry`。
- **四维度同类横查**：
  - ① 同一判据：`reconnectFailed` emit 与订阅必须成对——全仓 grep 确认 emit(websocket.ts:208) ↔ 订阅(notification.ts:155) ↔ UI(WsReconnectNotice) 全链路接通，无第二处 emit 遗漏。
  - ② 同一入口：`forceReconnect` 唯一生产调用是新横幅（测试另有）；`init` 是 WS 连接唯一生产入口（notification.ts:115-121），第 6 个订阅在此注册。
  - ③ 同一渲染分支：WsReconnectNotice 是新增 App 级组件，与 SwUpdateNotice 同处左下，加了 offsetStyle 避让；无其它 WS 状态渲染分支副本。
  - ④ 共享工具：`wsService.on/off` 的其它订阅方（TaskProgress/layout/flow）不涉及 reconnectFailed；测试把写死的"five listeners/5 off"改为 6——旧断言固化了遗漏（同 b248"基线 0 不等于干净"）。
- **验证**：vitest notification+websocket 47/47（含新增耗尽/重试用例）、i18n keys 2/2、vue-tsc 0、eslint 0、prettier 全合规。

### B1（P1）分片上传累计放大 DoS（后端）

- **根因**：`chunk_part` 落盘前只用 `read_field_limited(..., DEFAULT_BODY_LIMIT_BYTES)` 限制单片 ≤ 全局 body limit；init 校验虽算 `expected_part = total_size.div_ceil(total_parts)` 并确认 ≤ body limit，却没有把"单片实际字节数 ≤ expected_part"作为落盘闸。攻击者声明 `total_size=1MB, total_parts=10000`（expected_part=105B），每片写满 body limit ⇒ 落盘累计可达 `10000 × body_limit`（远超 total_size），merge 时全部读入 Vec ⇒ 磁盘耗尽 + OOM，发生在 `save_upload_bytes` 总大小校验之前。
- **修法**：提取 `expected_part_size(total_size, total_parts)` 为单一事实源（init 预检与落盘校验共用）；`chunk_part` 在 `tokio::fs::write` 前拒绝 `bytes.len() > expected_part_size(...)`，复用既有 `chunk_parts_invalid` 文案（"单片大小与总大小不一致"），无需新 i18n key。
- **四维度同类横查**：
  - ① 同一判据：`expected_part_size` 全仓只 2 个生产调用（validate_init 预检 + chunk_part 落盘），共用单源；宏/正则类副本无。
  - ② 同一入口：分片落盘唯一入口 `chunk_part`；merge 只在 complete 调用，落盘闸覆盖全部写入路径。
  - ③ 无 UI。
  - ④ 共享工具：`read_field_limited` 另 4 个调用方（common/file/user-import/avatar）均传明确业务上限且单次上传无分片放大面——对照组，不连带。
- **验证**：upload_chunk 32/32（含 4 个 Redis 集成测试，本机 Redis 已按 b247 方法启动）；新增 `expected_part_size_is_server_derived_and_bounded`（推导边界 + 1MB/10000 片放大形态）与 `chunk_part_checks_actual_bytes_before_writing`（编译期读源码，断言校验在落盘前）；形状锁变异实证（摘掉校验即红、恢复即绿）。

### G1（P2）文档引用判据漏判（门禁）

- **根因**：`doc_heading_guard` 的 `TRAILING_TOKEN_RE` 要求 § 前紧邻 ASCII token，`` `RUN-RECIPE.md` 的 §3.7 ``（文件名在行内码里 + 助词分隔）被闭合反引号挡住 ⇒ 归属不明不判；`ANY_HEADING_RE` 只认 `^#{1,4} <数字>`，`## §3.7` 标题不被识别为可寻址编号（真树 129 处此类标题，虽在历史台账不参与核对，但现行文档将来采用会假红）。本体实测核对数仅 39、未判 509。
- **修法**：`TRAILING_TOKEN_RE` 允许 token 后跟一个闭合反引号再接助词（解析仍走 md 索引，解析不到依旧不判，窄口径不变）；`ANY_HEADING_RE` 接受可选 `§` 前缀。selftest 加 ㉑（反引号+助词合法引用放行/悬空点名双向）与 ㉒（`## §N` 可寻址）三条夹具。
- **四维度同类横查**：
  - ① 同一判据：`TRAILING_TOKEN_RE`/`ANY_HEADING_RE` 全仓只在 doc_heading_guard 一处（其它 doc 门禁用不同正则），无副本。
  - ② 同一入口：`broken_refs`/`any_headings` 被本体 + selftest 消费，已复验；归属解析仍走 `md_index` 单一事实源。
  - ③ 无 UI。
  - ④ 共享工具：`fenced_lines` 来自 md_fence 单源，未改。
- **验证**：核对数 39→100（多判 61 条正是深审报数）、未判 509→448、本体 0 悬空；selftest 21→24 组；变异实证（正则改回旧形态 ⇒ ㉑㉒ 红、恢复即绿）。

## 4 挂账与证伪

- 后端 SSO consent ticket 一次性消费 DEL 失败仅 WARN（有留痕、强参数绑定、需票据泄露+存储故障并发，修法要扩 SharedStore trait）；MySQL 恢复无事务（已知设计）；discovery pairwise 元数据。
- 部署四项（CI compose-config / preflight 口令 argv / 日志无清理 / redis LASTSAVE 秒级）逐条回码为环境/取舍/已守卫；b255 已挂账的 Helm RWO / scheduler env / RUST_LOG 三项不重复。
- WS 心跳只发不探：后端 90s 超时兜底（对照组）。
- 长期挂账维持：Pagination 双请求、password 策略、AK 签名不含 query、配置 clamp、cancel-after-commit 窗口、status 值域全仓约定、getJSON 形状未校验、i18n 静态语言包。
- 全量断面仍 b247（第20轮）；本轮变化面轮按约定不跑全量。

## 5 验证汇总（只测变化面，全量仍 b247 断面）

| 项 | 命令 | 结果 |
|---|---|---|
| 起点门禁 | 71 把（`_b255_baseline.json`） | PASS 71 / FAIL 0 / UNRUN 0 |
| F1 前端 | vitest notification+websocket / i18n keys | 47/47、2/2 |
| F1 类型/lint/格式 | vue-tsc / eslint / prettier | 0 错误 / 0 警告 / 全合规 |
| B1 后端 | `cargo test -p stepby-axum --lib upload_chunk` | 32/32（含 4 集成测试，Redis 就绪） |
| B1 变异 | 摘掉落盘校验 → 形状锁红；恢复 → 绿 | 非虚锁 |
| G1 门禁 | `doc_heading_guard.py --selftest` + 本体 | 24 组全绿、核对 100、0 悬空 |
| G1 变异 | 正则改回旧形态 → ㉑㉒ 红；恢复 → 绿 | 非虚锁 |
| fmt/clippy | `cargo fmt --check` / `cargo clippy -D warnings` | 0 diff / 0 警告 |
| 变化面门禁批 | `run-gates.py --only {14 组 24 把}` (`_b255_changed_gates.log`) | PASS 24 / FAIL 0 / UNRUN 0，全绿 |

**说明**：本轮变化面全绿，无 FAIL/UNRUN；全量 libtest 与 E2E 类门禁按约定不跑（断面仍 b247）。本机 Redis 按 b247 方法启动（`--dir /tmp/stepby-redis-b255` 避开 RDB v12 不兼容）供 4 个分片上传集成测试，测完 shutdown。

## 6 终态回填

- **门禁终态**：起点 71 全绿 + 变化面 24 全绿；G1 核对 100、0 悬空；F1 47/47 + i18n 2/2；B1 32/32（4 集成测试）；三项变异实证均非虚锁。
- **错误警告终态**：axum clippy 0 警告 / cargo fmt 0 diff / docgate EXIT=0；vue vue-tsc 0 错误 / eslint 0 警告 / prettier 全合规 / i18n keys 一致。
- **改动文件**：根仓 `scripts/doc_heading_guard.py`、`CHANGELOG.md`、本台账；axum `src/common/upload_chunk.rs`、`src/handler/upload_chunk_handler.rs`；vue `src/store/modules/notification.ts` + test、`src/components/WsReconnectNotice/index.vue`（新）、`src/App.vue`、i18n 中英 error.ts。

## 7 悬挂提交处理与提交

- **悬挂分析**：起点唯一裸悬挂 `4682cf9` 仍是 b242 amend 旧提交（tree 与 a05b343 全等、无独有内容），早已登记为已知悬挂；按树哈希尺维持登记不合并。
- **提交序列**：axum（B1）→ vue（F1）→ 根仓（G1 + 台账 + CHANGELOG + gitlink）。
- **悬挂处理**：vue 提交 daf81b8 时 husky 生成 WIP `61e64fa`，树哈希 `d56f532` 与 HEAD daf81b8 逐字符相同、diff 零输出 ⇒ 钩子未改一字。双父包装 `51de1df`（父=旧 ref 3975fb2 + 61e64fa，树=HEAD）挂 `refs/archive/lint-staged-backups`；disposition 写证据、`--update-baseline` 后 archived 172→173 枚。终点悬挂审计：18 枚全在基线、无新增。
- **终态三仓哈希**：stepby-axum `10b384b` / stepby-vue `daf81b8` / 根仓 `4e82fa0`（主提交；台账自引用哈希由随后的 docs 回填提交记录，按惯例本台账无法记录自己所在的提交哈希）。
