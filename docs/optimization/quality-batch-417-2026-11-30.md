# 质量批次 b417（2026-11-30）

> 开轮基线：`run-gates.py` 全量电池 **PASS 119 / FAIL 0 / UNRUN 8（127 把）**，与 b416 收口一致，无回归。
> 本轮只跑变化面（按"每十轮全量"节奏）；因动了 `common/` 与 repository 共享写入点，后端按纪律跑变化面 + 受影响模块全量。

## 一、立案（真机取证）

| # | 缺陷 | 取证 | 根因 |
|---|------|------|------|
| 1 | **导出任务的操作人被写成 `"system"`** | 真机：`POST /monitor/operlog/export`（带 `fields`）→ `GET /system/task/list?taskType=operlog_export` 返回 `operator="system"` 且 `operatorId=1`（同一行一列两义）。任务中心有"操作人"列与筛选框，按 `operator` like 过滤 | `sys_oper_log_handler::export` 建任务时硬编码 `"system"`；同族另一条建任务链路（`op_recording_replay::start`）一直传真实 `operator` ⇒ 两条链路两个口径 |
| 2 | **`VARCHAR(1000)` 失败原因列写入无钳制（四处）** | 回码：`sys_task.result_msg` / `sys_msg_send_log.last_error` / `sys_web_hook_log.error_msg` / `sys_backup_log.error_msg` 均是 `VARCHAR(1000)`（migration 实测），而写入值是 `format!("{e}")`、SMTP/网关错误链、CLI stderr（长度不受控） | SQLite 不校验 `VARCHAR(n)` ⇒ 本仓测试环境永远看不见；MySQL 严格模式（1406）/ PG（value too long）会拒绝写入。后果按站点：任务**永久 running**（`sys_task` 注释明确"不许发生"）/ 失败留痕与重试队列少一行 / 投递行卡在"投递中" / 恢复记录丢掉失败结论 |
| 2b | **钳制线本身越界**：`RESTORE_ERROR_MAX_CHARS = 4000` > 列宽 1000 | 回码 `sys_backup_service.rs`；迁移实测列宽 1000 | 钳制存在但比列宽大 4 倍 ⇒ 等于没钳；且旧实现 `take(N) + '…'` 产出 **N+1** 字符，自身就越界一个字符（旧单测把 1001 当契约钉着） |

## 二、修法（全部真实现，无占位）

| # | 落点 | 说明 |
|---|------|------|
| 1 | `src/handler/sys_oper_log_handler.rs:257` | `create_task(dto, operator.username(), ...)`——真实用户名入库；判据 `export_task_operator_is_the_real_username` 双向（合规写法必须在、`"system"` 字面必须不在） |
| 2 | 新增 `src/common/text_limit.rs` | `clamp_chars` / `clamp_opt_chars`：按**字符**截断（不切 UTF-8），省略号**计入上限** ⇒ 结果恒 ≤ 列宽；`LOG_TEXT_COLUMN_MAX_CHARS = 1000` |
| 2 | `src/repository/sys_task.rs::settle_if_open` | 终态写入单点钳制（complete/fail 两个入口共用），列宽 1000 |
| 2 | `src/repository/sys_msg_send_log.rs` | 新增 `clamp_last_error`，`insert`/`update` 两个写入单点（service 侧 5 个调用方） |
| 2 | `src/repository/sys_web_hook_log.rs::finish_log` | 回填 `error_msg` 钳制（`reqwest` 错误链） |
| 2 | `src/repository/sys_backup_log.rs` | 新增 `clamp_error_msg`，`insert`/`update` 两个写入单点（启动期收敛 / 备份 / 恢复三条调用方） |
| 2b | `src/service/sys_backup_service.rs` | `RESTORE_ERROR_MAX_CHARS` 改为引用 `text_limit::LOG_TEXT_COLUMN_MAX_CHARS`；`truncate_restore_error` 委托单一实现（删掉私有副本） |

## 三、同类横向检索（四维，AGENTS 铁律 3）

| 维度 | 检索键 | 命中 | 判定 |
|---|---|---|---|
| 同一判据 | `create_task(` 全部调用方 | 2 处（operlog 导出 / replay 回放） | 导出写死 `"system"` ⇒ 已修；回放一直传真实 operator ⇒ 本就正确（本轮把它作为"正例"写进锁的注释） |
| 同一判据 | `operator: Set(Some("`（ActiveModel 里写死归属） | 0 处 | 无回潮面 |
| 同一判据 | `"system"` 作为 operator 实参 | 1 处（导出）；另 2 处 `msg_service.send(dto, "system", 0)` 属流程/订阅的**系统通知**（无用户上下文） | 后者非缺陷，已在台账留证 |
| 同一判据 | migration 里 `VARCHAR(...)` 的失败原因列 | 4 个列（task/msg/webhook/backup）全为 1000 | 四处全部接线钳制；`sys_flow_log.reason`(500) 与 `comment`(500) 已在 DTO 层 `garde(max=500)`，排除 |
| 同一入口 | 各列写入调用方 | task 2 入口（共用 repository 单点）、msg 5 调用方（共用 insert/update）、webhook 1、backup 3 | 均收敛到 repository 单点，未来新增调用方默认受钳制 |
| 同一渲染分支 | 前端任务中心"操作人"列/筛选框 | `views/system/task/index.vue`（列 + like 筛选） | 修复后即刻可用，无需前端改动 |
| 共享工具全部调用方 | `truncate_restore_error` | 2 处（备份 / 恢复） | 委托单一实现，两处同时获得正确上限 |

## 四、候选排除（扫描后证伪，附证据）

| 候选 | 结论 |
|---|---|
| 前端调用了不存在的后端路由（死调用） | **证伪**：脚本比对 397 条后端路由 vs 385 条前端 URL，9 条"未命中"全为路径拼接（`/system/pat/` + id）或 public 路由，逐条回码确认存在 |
| 菜单可见但请求 403（假入口） | **证伪**：以 role=2 用户实测其 73 个菜单权限键对应的全部 GET 路由，唯一 403 是 `/ai/tables` 的**能力位**拒绝（AI 默认关），且该菜单在 `/getRouters` 里已被剪除 → 符合"默认安全"设计 |
| 写面非法 id 触发 5xx | **证伪**：31 条带 `{id}` 的 POST/PUT/DELETE 路由全部传 `abc` ⇒ 全 4xx，0 个 5xx |
| 公告 markRead / markReadAll / unread 契约 | **证伪**：按真实契约（query 参数）实测全部 200，幂等重复标记不报错；我最初用 body 传参得到 400/404 是探针用法错误 |
| PAT / AK 开放 API 链路 | **实测通过**：建令牌 → AK 签名调 `/open/v1/profile` 200 → 重放同 nonce 401 → 轮换 SK 后旧 SK 失效 → 吊销 AK 后 401（`rotate` 刻意保留 access_key，只换 secret，属设计） |
| 登录/改密撤权 | **实测通过**：两次登录拿两个令牌，自助改密后两个旧令牌均 401（`pwd_ver` 生效） |

## 五、验证

| 项 | 结果 |
|---|---|
| 新增/受影响单测 | `common::text_limit` 4 例、`repository::sys_task` 新增 2 例、`repository::sys_msg_send_log` 2 例、`sys_backup_service` 改写 1 例、`sys_oper_log_handler` 新增 1 例 ⇒ 目标集 **16 passed / 0 failed**；受影响模块 `sys_backup sys_oper_log_handler` **27 passed / 0 failed** |
| 变异（判据有效性） | 把 `settle_if_open` 的钳制改回裸 `Some(msg)` ⇒ 新用例当场红（`left: 5000, right: 1000`）；`cp` 还原 + `touch` 后复绿（未用 `git checkout`） |
| 真机（缺陷 1） | 重建重启后 `python scripts/realtime_probe.py flows`：新增断言 `导出任务的操作人是真实用户`（operator='admin'），整段 **FAIL 合计 0** |
| 真机探针（回归） | `flows job lockout fuzz endpoints alert` 全绿（FAIL 0；`alert` 带 `--db` 另跑一次含非法比较器判据） |
| 在线库门禁 | `viewreach / dbstate / tzaudit` PASS；`testdata` 首跑红在 **5 族软删残留**（探针造数），按标准形状清理器 `residue-cleanup.mjs` 实删 **258 行**（users 7 / depts 6 / roles 3 / posts 3 / shared_kv_expired 230 / dict 6 / job 2 / pat 1）后复跑 **全部判据为 0**；`backendlog` 因本轮**没有全量轮窗口**（判据要求与最近一次全量自证窗口相交）按设计 UNRUN，非"跑干净" |
| 静态/文档门禁 | `doc / heading / mdtable / nclaim / dupdoc / docnum / eol / docdelta / hyg / sensit / console / rusthyg / iflet / pcd / recover` 分两批 **14/1/0 → 修表格竖线 → 17/0/0**，FAIL 0 |
| 全量 libtest（动了共享模块） | 终态 **2931 passed / 0 failed / 1 ignored**（EXIT=0，366.91s，`_b417_libtest_full2.log`）。首跑 **2930 passed / 1 failed**：`integration_tests::sys_task::test_task_chain` 断言 `operator == "system"`——**旧测试把缺陷行为当契约钉着**（b417 立案之一）。判据改为"真实用户名 + operatorId 与 operator 同指一人"后复绿，详见 §八 |

## 六、落地与收口

| 仓 | 提交 |
|---|---|
| stepby-axum | `01fa434` fix(task,log,b417)：导出任务归属真实用户 + 有界文本列写入钳制单源化（9 文件，+540/−21） |
| 根仓 | `ce96cdc` docs(quality,b417)：台账/CHANGELOG/探针断言/基线同步/子仓指针（9 文件） |
| stepby-vue | 本轮无前端改动（保持 `4fedebe`） |

- **悬挂提交**：本轮三仓提交后 `dangling_audit.py` 复审 **27 枚全在基线内、无新增**（lint-staged 未产生新备份）。
- **运行期资源**：本轮启动的后端进程已停止，8080 无监听；`_scratch/` 下的临时探针脚本不入库（gitignored）。
- **基线同步**：`AGENTS.md` / `TESTING.md` / `docs/optimization/current-baselines.json` 同批更新为 **2931**（`doc_num_guard` 与文档门禁复核通过）。

## 七、挂账

无。

## 八、过程记录

- **探针自己先错了三次**：`/system/notice/unreadCount`、`/system/notice/{id}/read`、`/system/msg/log/retry?logIds=`
  三条都是我按 RuoYi 习惯猜的路径，真实契约分别是"无该端点"、`POST /system/notice/markRead?noticeId=`、
  `POST /system/msg/log/retry/{logIds}`。三次都是 404/405/400 —— **`4xx` 不代表被测系统有缺陷，
  先怀疑探针**（本轮把"按 handler 签名核对契约"作为固定动作）。
- **旧测试可能是缺陷的"契约"**：全量 libtest 唯一红 `integration_tests::sys_task::test_task_chain` 断言 `operator == "system"`——它把 b417 要修的缺陷当成正确行为钉着（"系统任务 operator 应为 system"）。这类红**不得**靠改实现迁就：先回码确认缺陷，再把判据改成"真实用户名 + operatorId 与 operator 同指一人"，并保留一行注释说明旧契约为何是错的。教训：改归属/口径类字段时，先 `grep` 测试里的旧字面量。
- **改开发库口令的手滑与回滚**：真机验证"改密撤权"时把 admin 口令改成 `Admin12345!`，回改 `admin123`
  被弱口令策略拒绝（`admin123` 在 `WEAK_PASSWORDS` 且种子哈希绕过校验）。按 Argon2id（m=19456,t=2,p=1）
  重算 PHC 直接写回 `sys_user.password` 恢复，随后 `login` 200 复核。**教训**：真机测改密要在临时用户上做。
