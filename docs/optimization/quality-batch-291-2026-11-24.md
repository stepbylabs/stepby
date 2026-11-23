# 质量优化台账 b291（2026-11-24）

## 1 起点与基线

- 起点：根仓 `9f119cd` / axum `68b3778` / vue `d8be667`（b290 终态，三仓 tracked 干净、gitlink 一致）。
- 本轮性质：**四路限时深审（三路后台 + 一路前台复查）+ 主审独立回码 + 0 立项**。
- 全量断面 b286（第 59 轮），本轮第 62 个质量轮、变化面轮，只测变化面。
- 悬挂 22 枚全在基线、无新增；eol 三仓合规；无残留 stepby 进程。
- 起点关键门禁 13/13 全绿（gatesynth/文档族/SQL/hygsynth/hygqualified/rusthyg/iflet/docnum/nclaim）。
- 与 b266–b290 刻意不重叠：深审指令明确列出近 25 轮全部已落地/已证伪方向要求避开。

## 2 四路深审与主审复核裁决

> 深审结论一律以主审回码实测为准；夸大项、无受害者项、已有约束项证伪不立项。
> 四路报告全部回读（前端 agent 一次、后端/门禁后台任务因会话切换失效后前台重发复查），
> 主审另做独立扫描。**四路一致 0 立项**，与 b259/b265 先例同类。

### 2.1 前端深审：0 立项

逐角度核查：剪贴板降级（b111 单通道 + clipboard.guard.test）、WS 消息乱序/身份（b100 逐 socket 校验 + 心跳单机 + reconnect 状态机）、WS 重连耗尽（b255 reconnectFailed 横幅）、v-model 回写（defineModel + epModel 受控 computed）、异步 validator 串味（全部同步 callback，无 Promise）、watch 深监听（report/sub 单向同步无循环）、提交重入（b259 占闸在 validate 前）——全部已覆盖或证伪。

**唯一弱候选经主审回码证伪**：动态路由参数变化时授权页复用旧实例（`authRole.vue:158`/`authUser.vue:143` 只在 setup 读一次 `route.params`）。主审查 `AppMain.vue:14` 确认为 `<component :is="Component" :key="route.path" />`——path 变化即组件重建、setup 重跑、参数重新读取，复用假设不成立（b131 特意把 key 从 fullPath 改成 path）。且 dict data 路由 `index/:dictId` 参数也在 path 内。候选证伪。

### 2.2 后端深审（含前台复查）：0 立项

- **软删 del_flag 同实体跨方法一致性**：sys_dict_data/dict_type/dept/report_sub 所有读方法带 DelFlag 过滤；`sys_user::find_by_user_name` 不过滤是刻意语义分离（只用于查重/解锁，登录走 `find_active_by_user_name`）；`soft_delete_policy.rs:385-427` 用 anchor_gaps/schema_gaps/no_delete_path_gaps 双向钉住 19 张表。
- **Handler 参数边界**：分页统一委托 `common/page.rs`，`monitor_log_handler` 用常量+min+saturating_sub，手写解析全 map_err；生产 service 无租户业务全表读。
- **邮件收件人校验**：`mailer_service` lettre Address.parse + send_batch 逐封失败隔离；`sys_notice_service` 收件人查询含 status/del_flag/email 非空 + tenant_scope；`sys_report_service` split_emails+is_valid_email 写侧校验、partition_recipients 跨租户去重。
- **主审独立补查**：ak_sign 验签（constant-time 逐字节异或、时间戳窗口、nonce 绑定 AK 命名空间、验签先于 nonce 消耗防 DoS、SharedStore set_nx_ex fail-closed）、配置缓存失效（增删改都调 invalidate 含 old_key）、路径规范化（upload/backup/download 全覆盖）、AI SQL 注入面（where_sql 是代码常量+绑定参数、sql_guard 白名单含文件函数）、调度器 round lock+TTL+fencing——全部完备。

### 2.3 门禁深审（含前台复查）：0 立项

- **selftest 变异夹具活性**：`ci_lockfile_guard.py:83-146` 的变异（同行删 `--locked`）正落在 `LOCK_RE.search(line)` 判据区间内，非假绿正控。观测的两处理论缺口（跨行 `run:|` 块、行尾注释 `# --locked`）真树 10 条受管 cargo 命令无一命中，无受害者。
- **部署 env 拼写漂移**：helm `_helpers.tpl:111-171` + compose.prod.yml 注入 31 个 env，是 `settings.rs:3016-3330` 读取 39 个的严格子集，差集为空；SSO_ENABLED/SSO_ACCESS_TOKEN_TTL_SECS/CACHE_MODE/RATE_LIMIT_MODE 等易错映射均真实消费；config.toml↔settings.rs 对账由 config_parity_scan 覆盖。
- **CI cache/artifact 并发**：`ci.yml:26-29` concurrency 同 ref cancel-in-progress，upload-artifact@v4 按 run 隔离，rust-cache 按 lockfile hash 分键——无冲突窗口。
- **主审独立补查 doc_heading 采集面**：后台 agent 曾提"非递归漏扫 docs/optimization/ 263 份文档"，主审端到端复现：`living_targets` 25 份，`docs/optimization/` 0 份；37 份非台账文档中 1 份历史审计蓝本（`topic-multitenant-sso-audit-2026-09-23.md`）有 5.1/5.2/5.3 重号。但 `doc_heading_guard.py:74-75` 注释明确"不含 quality-batch-*.md：历史台账编号是批次内部坐标，重复只作历史噪声不判"——该重号文档正是被多处引用的 2026-09-23 历史蓝本（b73/b77 追加时改用 §8.6 避开重号区），纳入判据会破坏引用链制造假红。判定为设计意图，不立项。

## 3 本轮产出与四维度横查

- **产出**：四路深审的完整排除证据沉淀（本台账），避免后续轮次重复扫描已证伪方向。无代码改动（不制造假修复）。
- **四维度横查**：本轮无落地修复项，无连带修复；但深审过程已对各候选做同一判据/同一入口/同一渲染分支/共享工具调用方的四维判定（见 §2），确认无"一处有守卫、同类副本无守卫"的可坐实缺口。

## 4 验证（本轮只测变化面，全量断面 b286）

| 项 | 命令 | 结果 |
| --- | --- | --- |
| 起点关键门禁 | `run-gates.py --only`（13 把） | 13/13 PASS |
| rust_hygiene | `--selftest` | 33 条双向 PASS（b264 修复稳定） |
| iflet | `--selftest` | 29 条双向 PASS（b290 修复稳定） |
| 悬挂 | `python scripts/dangling_audit.py` | 22 枚红=[] 无新增 |
| eol | `python scripts/eol_discipline.py` | 三仓合规 |
| 门禁数 | `run-gates.py --count` | 122（三处文档一致） |

## 5 终态回填

- **改动面**：仅本台账（docs/optimization/quality-batch-291-2026-11-24.md）；无代码/脚本/文档基线改动。
- **深审结论留痕**：四路 + 主审独立，覆盖 25+ 候选/观察点，全部证伪或维持设计意图；0 立项，未凑数。
- **悬挂**：wip 审计 22 枚 red=[] 无新增；三仓 tracked 干净、gitlink 一致。
- **结论**：项目在第 62 轮呈极高防御密度，本轮无可坐实的新缺陷。诚实记录 0 立项，把资源留给下一个十轮全量断面或新功能引入时的重新评估。
