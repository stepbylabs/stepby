# 质量优化台账 b244（2026-11-22）

## 1 起点与基线

- 起点：根仓 `0493a00` / stepby-axum `6942007` / stepby-vue `9374f0a`，三仓 tracked 干净、无 stash、gitlink 逐字符一致、悬挂审计无新增（18 枚已登记）。无未完成任务（上轮 b243 全部完成）。
- 本轮性质：第 17 个质量轮（变化面轮，全量断面仍 b237）+ 主审亲自全码深审。三路深审 agent 前两轮（b242/b243）均因网络不可达（502 ENETUNREACH）失败，本轮不再启动、避免浪费与悬挂进程；全部由主审亲自深审。
- 基线门禁：`_b244_baseline.log` 18 把 **PASS 18 / FAIL 0 / UNRUN 0**；clippy `-D warnings` 全绿。全量 libtest 按约定不跑（变化面轮）。
- 立项：**0 项**（深审覆盖的全部方向均无坐实的新缺陷，亦无"改了不误伤"的可加固点）。本轮不制造改动——按 b238 G1 判例，无真实受害者且改法可能误伤的候选一律不立项。

## 2 深审覆盖清单（逐条回码判定）

主审亲自扫描并回码坐实，逐条判定如下（供后续轮次避免重复劳动）：

### 前端（Vue）
| 方向 | 命中点 | 判定 |
|---|---|---|
| 401 并发队列 | `request.ts:145-192` enqueue/flush/60s 超时 | 正确：按项挂 traceId（b186）、超时移队列、flush 幂等；无泄漏/串号 |
| 比率除零 | `observability/index.vue:553` hitRate | 正确：`total<=0` 早退 |
| 表单重置/深拷贝 | `utils/clone.ts` | 正确：`structuredClone(toRaw(v))` 有专测，避开 reactive Proxy 抛错 |
| 分页收敛 | `useCrudTable.ts:25-51` | 正确：b132/b173 末页一次性收敛 + 前端切片 clamp |
| 百分比/数字输入 | `el-input-number` 各处 | 均有 min/max/precision 边界 |
| WebSocket 连接管理 | `utils/websocket.ts` 全文 | 正确：单例/CONNECTING 闸（b100）、事件绑具体 socket、身份校验、心跳去重、退避上限、sessionExpired 语义事件、forceReconnect 关旧 socket 前的 isManualClose 次序、token 缺失早退 + 登录成功后 `user.ts:149` 调 init |
| WS 消息订阅方 | TaskProgress/layout/flow/index、notification store | on/off 成对；forceLogout 只在 layout 单一处理 |
| 空 catch | 全量扫描 | 均有 DEV warn/错误态/同步闸降级，无吞错 |

### 后端（Rust）
| 方向 | 命中点 | 判定 |
|---|---|---|
| `unwrap_or_default` 折叠 | auth/dashboard/config service | 有注释的有意降级或测试夹具；dashboard 有形状锁 |
| 字符串动态切片 | 全量 `&s[a..b]` | 均为扫描工具/测试辅助（ASCII 边界/char_indices/find），b241 已坐实 OAuth 是唯一运行时用户数据切片且已修 |
| i18n key 覆盖 | `common/i18n.rs` | 已有 `every_i18n_key_literal_resolves_in_all_locales` 常驻锁 + 双语对称锁；缺键 fallback 原始 key有锁兜底 |
| 响应缓存键 | `middleware/response_cache.rs` | b243 已加 query 维度；white list 唯一无参端点；`tenant_scope_of` 三态 + 形状锁；集成测试行为级 |
| WS 连接计数 | `handler/ws_handler.rs:122-228` | 正确：原子 INCR+24h TTL、RAII 守卫（Drop spawn DECR）、正常路径 disarm+手动 DECR、incr 失败回滚、DECR 单次原子（P2 竞态已修） |
| WS 会话到期 | `ws_handler.rs:427-443` | 正确：发原因帧 + Close 帧 + break，前端 onclose 停心跳 |
| 分片上传状态机 | `common/upload_chunk.rs` | 正确：b197 幂等 complete、租户隔离、并发闸、TTL、stale sweep |
| 密码策略 | `common/pwd_policy.rs` | 正确：days=0/-1/越界保守回落、过期边界精确测试 |
| fail_rate | `sys_oper_log_service.rs` | 正确：`eval_fail_rate` 零总专项测试 |
| Excel 导出/导入 | `common/excel.rs` | 正确：xlsx 二进制（非 CSV 公式注入面）、行数上限、常量内存阈值、资源闸；导入小数秒归一化有 b74 依据 |
| 吞错形态 | `if let Err(e)` 全量 | 均带 e 日志/处理；fold_scan 锁 `.is_ok()/is_some_and/flatten/let _ =` 写结局折叠 |
| 租户口径 | TENANT_FILTER_MATRIX / dashboard / 各 service | 成熟，有单一事实源与形状锁 |

### 门禁/脚本
| 方向 | 命中点 | 判定 |
|---|---|---|
| 邻近窗口豁免族 | 全量固定窗切片 | b241 pgscan S3 / b242 dialect 已修；`doc_heading_guard:227` 80 字符窗是**单行内**归属提示词判定（非跨块），其余均为日志/报告截断，语义不同无同族 |
| fail-open `return text` | py_console/config_parity/db_state | py_console tokenize 失败已 fail-closed（b241）；config_parity 常量解析失败回 None（多报方向，保守）；db_state 时间归一化 6 位内原样返回（b74 依据），均正确 |

## 3 挂账与证伪

- 长期挂账维持：Pagination 双请求、password 策略、AK 签名不含 query、配置 clamp、并发写唯一约束、租户配置兜底、`PROTECTED_ROUTES` 全量派生（需另案）、幂等 cancel-after-commit 窗口——本轮无新受害者，不动。
- 决定性判据：深审命中的每一项要么已有守卫/测试，要么改法会误伤合法场景，无坐实的新缺陷 —— 0 立项符合项目"宁缺毋滥、不制造假功能"纪律。

## 4 验证汇总（只测变化面，全量仍 b237 断面）

| 项 | 命令 | 结果 |
|---|---|---|
| 变化面门禁基线 | `run-gates.py --only {18 把}` (`_b244_baseline.log`) | PASS 18 / FAIL 0 / UNRUN 0 |
| clippy | `cargo clippy --workspace --all-targets -- -D warnings` | 全绿 |
| 悬挂审计 | `python scripts/dangling_audit.py` | 18 枚已登记、无新增 |

## 5 提交

- 本轮无代码改动，仅新增本台账（深审覆盖清单，供后续轮次复用）。三仓 tracked 干净、gitlink 不变、无残留进程。
