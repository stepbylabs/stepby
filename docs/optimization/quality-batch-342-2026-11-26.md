# 质量批次 b342（2026-11-26）— 批量删除语义族 + 并发写覆盖 + 调度快照 + 前端交互态

> 轮次定位：**变化面轮**。承接 b341（门禁白名单活性），本轮深审换新领域：
> 缓存一致性 / 幂等与重复提交 / 状态机 / 后台任务（后端）+ 对话框脏状态 / 路由中断 /
> 批量操作 / 导出 / i18n（前端）。全量测试轮仍按节奏留给 b347 前后。

## 〇、扫描面与方法

| 维度 | 方法 | 结论概要 |
|---|---|---|
| 批量删除语义普查 | 探针列出全部 `Vec<i64>` 的 `delete_*/remove` 入口（service 层 24 个），逐个回码判定 | "静默部分成功"8 处，已全部收敛；物理删/日志类 7 处登记为幂等例外（形状锁） |
| 并发写覆盖 | 逐个回码 `existing.into()` 后的 `Set` 字段清单（SeaORM 只写 Set 列 ⇒ 整行快照不覆盖 Unchanged） | 真缺陷只在"本不该由本入口写的共享列被显式 Set"：`edit_user.status`、`tenant_domain.verify_status` |
| 定时任务 | 逐个核对 `ClusterLock`（无续期）的 TTL 与执行时间关系 + cron 闭包快照 | 3 处：内置任务锁 TTL、调度器快照过期、审计链删除锁 TTL |
| 前端交互态 | 深审报告逐条回码（EP 2.14.3 `setData`/`reserveSelection` 行为核对） | 5 条全部坐实落地；另 2 条候选被既有注释/测试证伪不采纳 |

起点断言基线：静态门禁 23 PASS / 0 FAIL / 1 UNRUN（docdelta 无未提交 md，设计内）。
`DbErr::Custom` 收敛面复查：16 个 `transaction::<_, (), DbErr>` 入口全部带 match 或已走 ServiceError 通道（b341 零漏网）。
i18n 硬编码普查：207 个 .vue 模板文本节点中文 0 处；N-152-C（b152 残留面）已在后续轮次由
`role_grant_is_consistent` 仓储级单源收敛，无待修。

## 一、落地项

### D1（P2）批量删除的"静默部分成功"族（8 处入口）

- **缺陷形状**：勾 3 条删 3 条，其中 1 条已被别人删掉 ⇒ 返回 200"删除成功"而实际只删了 2 条
  （`find_by_ids` 过滤存活行后**不比较数量**，循环里 `if let Some` 静默跳过缺失）。与本仓主流
  （`delete_posts`/`delete_dict_types`/`delete_notice`/`delete_users` 的"任一不存在 ⇒ 404 点名、零删除"）
  两套语义。AGENTS 判据：批量里错一个却只说成功，比整批拒绝或整批成功都坏。
- **命中并修复**（全部改为"去重保序 → 整体存在性判定 → 404 点名"）：
  `sys_config_service::delete_configs`（治理面！）、`sys_dict_service::delete_dict_data`（顺带修掉
  "重复 id 二次软删 + 双审计"，`error.dict.data_not_found` 文案早已备好却无调用点）、
  `sys_job_service::delete_jobs`（重复 id 双审计同修）、`sys_web_hook_service::remove`、
  `sys_role_service::delete_roles`（404 前移到抢闸前，原在事务内折 400——同 id 两条路径两个码）、
  `sys_rate_limit_service::remove`、`sys_alert_service::remove`、`flow_definition_service::remove`。
- **幂等例外（登记而非一刀切）**：物理删除的日志/记录类保留跳过语义——
  `delete_tasks`（注释已声明 + 有"未结束不得删"约束）、`delete_backups`、`remove`(frontend_error)、
  `delete_job_logs`、`delete_logininfors`、`delete_oper_logs`、`delete_clients`(sso，令牌吊销 + 重试友好)。
- **形状锁**：`integration_tests/batch_delete_semantics.rs`——采集面 = `src/service/**` 签名含
  `Vec<i64>` 的 `delete_*/remove`；判据 = 函数体必须含 `not_found`，否则必须在 `IDEMPOTENT`
  登记表（带理由）；**登记项必须真实存在**（函数删/改名即红，白名单不得腐化，b341 R10 同族）；
  合成双向自证（违规/合规/单 id/读接口）。

### D2（P1）`edit_user` 无条件写 `status` —— 并发停用被普通编辑静默撤销

- **缺陷**：编辑表单全量提交（读到的 status 原样回传），`if let Some(status) { am.status = Set(...) }`
  无条件写。失败序：A 打开编辑框（status='0'）→ B 停用该用户（status='1' 且已撤权，返回"已停用"）
  → A 保存昵称 → status 写回 '0' ⇒ **安全操作被普通编辑覆盖**（经典 lost update）。
  本轮取证确认 SeaORM 只写 `Set` 列，所以唯一的覆盖源就是这一条显式 `Set`。
- **修法**：只在"真的改了"（与读到的行不同）时才 `Set`；表单未改状态 ⇒ `Unchanged` ⇒ 不会覆盖
  并发变更。事务后的"结果状态为停用即撤权"（b104）保持不变——幂等撤权对两种路径都成立。
- **核实但排除**：`update_user_status` / `reset_user_pwd` / `delete_user` 都只 `Set` 各自业务列
  （status / password / del_flag），不存在覆盖面；`edit_user` 的"编辑成停用不撤权"是误报
  （b104 撤权块就写在事务后，深审报告漏看）。

### D3（P2）租户域名验证：失败分支可把"并发的验证成功"打回未验证

- **缺陷**：用户连点两次"验证"，第一次 DNS 通过（置 `'1'` + 签发证书），第二次 DNS 超时/未命中
  读到的还是 `'0'`，无条件回写 `'2'` ⇒ 已验证域名不可用（证书已签发、host 解析失败）。
- **修法**：改条件 UPDATE——成功分支无条件推进，**失败分支加 `verify_status <> '1'`**；
  影响 0 行说明并发已置成功 ⇒ 日志改打"不回退已验证状态"（避免误导排障方向）。
  `update_by/update_time/verified_at` 一并迁入同一语句，保持整行审计字段一致。

### D4（P2）内置定时任务锁 TTL（55s）短于真实执行时间 —— 重复投递通知/报表

- **缺陷**：`msg_send_retry` / `report_sub_due` 的整轮互斥锁取 `55`（周期 60s - 5s），而
  `ClusterLock` **没有续期任务**（只有用户任务的 `JobLockGuard` 有 `lock_renew`）。一批最多
  100 条消息重试、单条外部投递超时就是秒级 ⇒ 整批轻易越过 55s；锁一过期另一实例立刻拿到
  并发执行 ⇒ **同一批通知/报表被重复投递**（用户收到两封邮件），两轮都记成功、
  `last_run_time` 被后完成的一轮覆盖。
- **修法**：新增 `BUILTIN_ROUND_LOCK_TTL_SECS = 600` 并在注释里立死判据——**无续期锁的
  TTL 语义是"崩溃兜底"，必须覆盖 p99 执行时间，而不是"周期 + 余量"**；同族 `chunk_cleanup`
  的 1500s 早就是这个道理，本轮把剩下两个成员对齐。崩溃后最多延迟 10 分钟恢复轮询（可接受）。

### D5（P1）多实例下"暂停/删除任务"只在当前实例生效 —— 其它副本按旧快照继续跑

- **缺陷**：cron 闭包捕获的是**注册时快照**（`job_clone.clone()`），`execute_with_logging` 全程
  使用快照、从不回读 DB。双副本部署：A 上暂停/删除任务 J（CAS 写库 + A 移除调度器，返回
  "已暂停"）⇒ B 到点仍按快照执行（继续外呼/清理），用户看到"已暂停却还在跑"；
  已删任务还会继续写 `sys_job_log`。编辑的 cron/invoke_target 同样要到下次注册才生效。
- **修法**：cron 触发路径在抢锁**之前**用主键重读一行——读不到/已删/已停用即静默跳过
  （不写日志：那不是一次执行）；读到则**用最新行**执行（配置改动即时生效）。
  读失败 fail-closed 跳过（宁可漏跑一轮，不按过期快照跑）。手动执行入口不走该校验
  （暂停状态下"手动跑一次"是合法需求）。

### D6（P2）审计链删除锁 TTL（30s）无续期 —— 大清理超时后互斥静默失效

- **缺陷**：`lock:oper_chain` 覆盖"窗口统计 → 段切分 → 登记锚点 → 删除"，`HeldLock` 只在正常
  路径 CAS 释放。大表清理（按时间区间删几十万行）轻易越过 30s：锁过期后并发的链写入立刻
  拿到闸 ⇒ 删除与链计算交错，链哈希按已删/新增行算出前后不连续的值，`verify` 从此报
  broken——**审计链这一合规防线出现假阳性，并按设计短路掉断点之后的真篡改检测**。
- **修法**：同 D4 的判据，TTL 30 → 300s（崩溃后最多 5 分钟不可写链，可接受降级），
  注释里写死"无续期 ⇒ TTL 必须覆盖 p99 执行时间"。

### F1（P1）录制自动摘除判据与后端 locale 分叉 —— 英文环境下采集永不摘除

- **缺陷**：`maybeAutoDisarmCapture` 靠文案子串区分"录制链失败"与业务自己的 404/400/403
  （采集头是全局注入的，只看状态码会把业务失败误判成录制被删——这是**有意**的文案判定）。
  但 `service::op_recording` 的 404 走 `pick("录制不存在","Recording not found")`（按请求 locale
  切换），英文环境返回英文 ⇒ 判据永不命中：录制已被别人删掉，采集却继续带 `X-Record-Into`
  头把每个业务请求打成 404。
- **修法**：四组判定子串抽成导出常量（`RECORDING_*_TEXTS`），404 组补英文变体；
  归档组保持"两子串同时命中"（`hitAll`，防"某业务文案恰好含归档二字"被误摘）。
  **对账守卫** `recordingRejectTexts.guard.test.ts`：读后端 `src/{service,middleware}/op_recording.rs`
  逐个断言每个判定子串仍存在——后端改文案而前端没同步 ⇒ 红（文案漂移 = 采集静默失效，
  不能靠人工记性兜）。页面测试补英文 404 用例。

### F2（P2）在线用户批量强退成功后选中集不清 —— 按钮残留可点、再点必失败

- **缺陷**：`reserve-selection`（b279：勾选跨自动刷新存活）+ 行已强退下线 ⇒ EP 按 row-key
  仍保留其选中态，`selectedTokenIds` 不清 ⇒ 按钮可点、确认框仍显示旧数量、再点必然失败
  （"部分撤不掉"）。
- **修法**：批量强退成功（含部分失败）后 `clearSelection()` + 清 `selectedTokenIds`，与
  `authUser.vue` 同口径。部分失败也整体清选：失败会话仍在列表，重新勾选即可（比半清半留
  可预期）。

### F3/F4（P2）对话框校验红字残留（两处同族）

- `system/flow/index.vue::openSubmit` 与 `flow/designer/index.vue` 的「新增连线」：
  el-dialog 无 `destroy-on-close`、只重置值不触发 revalidate ⇒ "必填校验失败 → 取消 → 再打开"
  时表单一打开就是错误态（用户还没输入就被否定）。
- 修法：打开入口统一 `nextTick(() => formRef.clearValidate())`；设计器的打开从模板内联
  `addEdgeOpen = true` 收口成 `openAddEdge()`（单一入口，两条打开路径不再各写一遍）。

### F5（P2）租户"导出数据包"用单值行 loading —— A 完成清掉 B 的在途态，B 可重复导出

- **缺陷**：`exportingId` 单值描述不了"两行同时在导出"：A 未完成点 B ⇒ A 转圈消失；
  A 先完成 ⇒ `finally` 置 null 把 B 的转圈也提前清掉 ⇒ B 看似已完成、可再点一次
  （重复触发重资源导出 + 重复备份记录）。b140 已在本仓多处把同类"单值 loading 冒充行级"
  改 runningIds，本页漏网。
- **修法**：`exportingIds: number[]` 行集 + 同租户双击防重 + `finally` 只清自己。
  测试断言同步（`capabilityGuard.test.ts` 的 3 处 `exportingId` 断言）。

## 二、同类横向检索（四维度）

| 触发项 | 检索键 | 命中与判定 |
|---|---|---|
| D1 静默部分成功 | 探针全列 service 层 `Vec<i64>` 的 `delete_*/remove`（24 个） | 8 处修复 + 7 处登记幂等 + 9 处既有合规；`DbErr::Custom` 收敛面 16 入口复查零漏网 |
| D2 status 覆盖 | `existing.into()` 后 `Set` 清单逐入口 | `edit_user.status`（修）；`update_user_status`/`reset_user_pwd`/`delete_user` 只写业务列（排除）；`edit_user` 撤权块已存在（深审误报，排除） |
| D3 域名 CAS | `verify_status` 的全部写点 | 仅 `verify` 一处（change_status/remove 不触该列）；`remove` 用定向 UPDATE（软删不会被复活——`into()` 后 del_flag 是 Unchanged，深审报告该断面证伪） |
| D4/D6 锁 TTL | `ClusterLock::acquire` / `lock_acquire` 全部调用点的 TTL vs 执行时间 | `chunk_cleanup` 1500s 既有；`msg_retry`/`report_sub` 55→600；`oper_chain` 删除 30→300；用户任务 `LOCK_TTL_SECS` 有续期（排除） |
| D5 快照 | `execute_with_logging` 调用点 | cron 触发（修）+ 手动执行（保留语义）+ 测试 2 处（不经闭包） |
| F1 文案判定 | `includes('中文')` 全仓 | 仅 `opRecordingCapture.ts` 一处族（4 组）；i18n 硬编码普查：模板中文 0 处 |
| F2 清选 | `reserve-selection` 全仓 | authUser/selectUser/importTable 已 clearSelection；online 唯一漏网 |
| F5 单值行 loading | `exportingId` / `xxxingId` 全仓 | oauth/alert/role 等已 runningIds（b140）；tenant 唯一漏网 |

## 三、验证断面（变化面轮）

**前端**（`stepby-vue`）
- `opRecordingCapture`（含新英文用例）+ `recordingRejectTexts.guard` **27/27**；
  `capabilityGuard`（断言同步）**7/7**；tenant/flow/online/designer 相关测试 **35/35**
- `vue-tsc --noEmit` **0**；`eslint` 变化 8 文件 **0**；`prettier` **0**
**后端**（`stepby-axum`）
- `cargo fmt --check` **0**；`cargo clippy --workspace --all-targets -D warnings` **0**
- 新形状锁 `batch_delete_semantics`（本体 + 双向自证）**2/2**；既有 `rbac_binding_integrity`
  形状锁（22 条）`every_binding_writer_holds_the_gate_before_db_access` ok
**门禁**：见 §五。
**真实冒烟**（`_scratch/b342_smoke.sh`，真后端 + 真库，**8 项断言全 PASS**）：
1. `/health` 200
2. `DELETE /system/role/999998,999999` ⇒ **404** 且文案点名 `999998`（改前 400/静默）
3. `DELETE /system/config/999998,999999` ⇒ 404（改前 200 静默跳过）
4. `DELETE /monitor/job/999998,999999` ⇒ 404（改前 200 静默跳过）
5. `DELETE /system/dict/data/999998,999999` ⇒ 404（改前 200 静默跳过）
6. `DELETE /system/dict/data/990010`（真实行）⇒ 200
7. **库内取证**：`sys_dict_data.del_flag='2'`（正常删除链路未被新判定误伤）
8. 夹具行全部清理（`CLEANED`）

## 四、教训

1. **"静默部分成功"是批量操作最坏的结局**——比整批拒绝（用户重试即可）和整批成功都坏：
   它让"你以为发生了什么"与"实际发生了什么"分叉，且没有任何信号。整批 404 点名是
   可复制的模板：去重保序 → 存活版批查 → 长度比较 → 404。
2. **无续期锁的 TTL 不是"周期"**：`ClusterLock`/`HeldLock` 没有续期任务，TTL 的唯一语义是
   "崩溃兜底"，必须按 p99 执行时间取数量级（10 分钟 / 5 分钟），而不是"周期 - 5s"。
   判据要写进常量注释，防止下一个成员再取 55。
3. **SeaORM 的 `into()` 快照只写 `Set` 列**——"整行回写覆盖并发"只可能发生在**显式 Set 了
   共享列**的入口。审计每个写入口的 `Set` 清单（而不是笼统说"整行回写"）才能既修真缺陷
   又不误报。
4. **文案不能当协议**：`pick(zh, en)` 的存在让"按文案判定"天然按 locale 分叉。能改契约就改
   契约（err_code）；改不动就把文案常量单源化 + 对账守卫（后端改文案 ⇒ 前端门禁红）。
5. **深审报告必须逐条回码**（延续 b337/b339/b340 的纪律）：本轮后端 5 条中 2 条部分失准
   （`edit_user` 撤权块已存在、域名软删复活不成立——`into()` 后 Unchanged 不写），
   前端 5 条全部成立；9 条里 2 条证伪、其余修正范围后落地。

## 五、终态

- 提交顺序：axum（D1–D6，`1001f90`）→ vue（F1–F5，`1163703`）→ 根仓（台账/CHANGELOG/R9 类 F 豁免 + 双仓指针，主提交 `232cf50`；终态回填提交不再追记）。
- 门禁：收尾 **26 把全 PASS**（mdtable/eolcheck/tenant/docdelta/docnum/heading/nclaim/placeholder/rusthyg/cfgstruct/linkaudit/recover/cilock/pcdisc/hygqualified + 各 synth）；`tenant-audit --full` 候选 8 条（R9 的 2 条名称碰撞已按类 F 登记）。
- 悬挂：起点 23 枚全在基线；vue lint-staged 备份 `2eea3c6`（tree=f1021bd=HEAD 逐字符相同）→ 双父包装 `763cee5` 归档 + 完整 40 位 sha disposition；过程产生的孤儿重影 `07c21a2`（update-ref 旧 tip 误预期所致，与 763cee5 同 tree/同备份末父，diff 零输出）已带证据登记。复审 **24 枚零新增**。
- 后端验证：`cargo fmt --check` / `clippy -D warnings` **0**；`batch_delete_semantics`（2 例）与 `every_binding_writer`（22 条）形状锁绿；真实冒烟 8 项断言全 PASS（四条入口 404 点名 + 真实行正常删除闭环 + 库内取证）。
- 前端验证：`vue-tsc` / `eslint` / `prettier` **0**；`opRecordingCapture`+对账守卫 **27/27**、`capabilityGuard` **7/7**、tenant/flow/online/designer 相关 **35/35**。
