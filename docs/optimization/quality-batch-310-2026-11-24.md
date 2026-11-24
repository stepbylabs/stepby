# 质量批次 b310（2026-11-24，第 81 轮·变化面轮）

起点：根仓 `4972f41` / axum `9bc8951` / vue `c63a212`（b308 终态）。b309 的改动在本轮开始时**尚未提交**（47 个文件在 1.5 个工作树里），本轮一并落地（见 §7）。

本轮目标：结清 b309 §6 的三条挂账 + 三路新方向深审（并发与幂等 / 错误处理与泄漏 / 前端 UX）的坐实项。

## 1 立项与处置总表

| 编号 | 级别 | 项目 | 来源 | 处置 |
| --- | --- | --- | --- | --- |
| B1 | P2 | 缓存四个只读端点静默截断（扫 5000 就停但不告知） | b309 §6 挂账 | 落地 |
| B2 | P2 | 分片上传无法取消；关弹窗/切路由后请求跑完并落整文件 | b309 §6 挂账 | 落地 |
| B3 | P2 | 归档事务失败留下无主 JSONL 对象（不可下载、不被轮转） | b309 §6 挂账 | 落地 |
| B4 | P2 | 加签未纳入单据写闸 ⇒ 结算后插入脏待办 | 后端深审 | 落地 |
| B5 | P2 | 上传/存储落盘用 `fs::write` ⇒ 进程中断留半截最终文件 | 后端深审 | 落地 |
| B6 | P2 | 保留期清理无整轮互斥 ⇒ 多副本重复归档 + 重复锚点 | 后端深审 | 落地 |
| B7 | P2 | 菜单防环校验与落库不互斥 ⇒ 并发移动成环 | 后端深审 | 落地 |
| B8 | P3 | 租户导航卸载"查子节点"与"软删"非原子 ⇒ 孤儿不可达节点 | 后端深审 | 落地 |
| — | — | 整行回写覆盖口令 | 后端深审 | 证伪（见 §3） |
| — | — | 其余 12 条深审候选 | 三路深审 | 逐条证伪（见 §3） |

## 2 落地项

### B1 缓存扫描截断（跨端契约）

四个只读端点（`getNames` / `hotKeys` / `prefixStats` / `getKeys`）都调
`scan("*", Some(5000))`：达到上限即停，而响应体里**没有任何标记**。运维把"扫到 5000 就停"
当成"只有这么多键"，据此判断内存占用、清理影响面、热 key 排名全部是错的，页面上看不出差别。

- 新增 `CACHE_SCAN_LIMIT` 单一常量 + `CacheScanVo<T>{scanned,limit,truncated,rows}`；
  `scan_keys_with_overflow` 扫 `LIMIT + 1` 判溢出（多读 1 条键名，不是多跑一次全量遍历）。
  恰好 5000 **不**判截断——无法证明还有更多。
- 只修三个端点会漏掉 `getKeys`（同一条判据、同一个坑），故四端点一并收编。
- 前端：三页消费 `rows/truncated`，截断时在对应面板给警示条（"统计不完整/排名可能遗漏"）；
  换目标时清掉上一个目标的截断态（否则 A 的"不完整"挂到 B 名下）。
- 判据：`detect_overflow` 边界单测（0/4999/5000/5001）+ 形状锁（四端点全走助手、
  溢出实现唯一、无 `Some(5000)` 字面量残留）+ 集成断言 `limit/truncated/scanned` 回传。

### B2 分片上传取消

分片链是"可能跑几分钟"的长任务，而遮罩不可交互：用户关弹窗/切路由时请求会继续跑完并把文件
**完整落盘**——用户以为取消了，服务端却多了一份没有任何记录引用的整文件（孤儿），期间持续
占用上行带宽。

- `uploadFileChunked` 接受 `AbortSignal`：中断在飞分片、后续批次不再发新片、不调 `complete`，
  catch 里调 `abort` 端点清理服务端会话与暂存分片。
- 取消与失败分离：`isUploadAborted` 认 `DOMException(AbortError)` 与 axios `CanceledError`
  两种来源；取消不弹红条、不计失败，且仍要收敛在飞计数（否则遮罩不关、合并永远等不到）。
- `FileUpload`：Esc 取消（遮罩无按钮，文案显式提示）+ 组件卸载自动取消 +
  `defineExpose(abortUploads)` 供父容器在关闭时主动取消。
- 判据：取消时机两例（init 后 / 传片途中）+ `isUploadAborted` 双向。

### B3 归档对象补偿删除

`register_anchor_and_delete` 先在事务外把整窗口导成 JSONL 落盘，再开事务写锚点 + 删行。
事务失败回滚后那份对象**没有任何锚点指向它**：下载端点按 `anchor_id` 取对象 ⇒ 永远读不到，
也不受任何轮转清理 ⇒ 永久孤儿，占着磁盘且内容是全量操作日志（含请求参数/IP）。

- 保留 `(存储句柄, key)`，事务段包成可失败单元；`Err` 时补偿删除对象再上抛原始错误
  （补偿成功 WARN、失败 ERROR 点名"需人工清理"，不掩盖根因）。
- 判据：`BEFORE DELETE` 触发器 `RAISE(ABORT)` 让事务内删除必失败，断言 ①整体 Err
  ②无锚点 ③原始数据保留 ④归档目录无新增对象。**变异实证**：关掉补偿 ⇒ 用例点名
  漏出 `anchor_101_101_*.jsonl`。

### B4 加签纳入单据写闸

b309 只把 `approve` / 减签裹进 `flow_act_key` 单据闸，**加签没有**：它同样改变节点票型与
票数（单人行升级为会签 + 追加一行），读的是同一份节点快照。缺闸的后果：加签校验时读到
"待审"，对方此刻把节点办结（同轮兄弟行 cancelled、投影已推进），加签仍会升级并插入
pending 行——节点早已结算，这条待办永远没人处理，单据看起来却已办完。并发两次加签同一人
则双双击穿判重，靠唯一索引兜底报 500。

- 拆「闸外壳 + `countersign_add_locked`」；判重移入闸内。
- 事务内 `mark_node_countersign_conn` 的 `rows_affected` 兼作**新鲜度判据**：改到 0 行即
  节点已办结 ⇒ 整体回滚并返回 `task_not_pending`（与 approve 同一条用户可见语义）。
- 结构锁扩员到三个入口（approve / 减签 / 加签）。

### B5 原子落盘

`storage/local.rs::save` 与 `common/upload.rs::write_upload_file` 都用 `fs::write`
（`O_TRUNC` 再写）。进程中途退出（OOM kill、部署重启、断电）会在**最终 key** 上留下半截
文件：读者拿到"存在但打不开"，没有任何信号说明它残缺；覆盖同名文件时窗口更宽。

- 新增 `common::atomic_write::write_atomic`：同目录临时文件 → 写全 → `fsync` → `rename`
  （同文件系统 rename 原子；fsync 在 rename 前，避免"长度对、内容空"）。
- 失败路径清理临时文件（否则每次失败都在上传目录留 `*.tmp` 垃圾，不被任何轮转识别）。
- 单测四例：内容一致无残留 / 覆盖已存在文件 / 自动建父目录 / 目标为目录时失败且不留垃圾。

### B6 保留期清理整轮互斥

三条触发径（03:00 cron / 手动 `invoke_target` / 启动补跑）都落到
`run_cleanup_expired_logs`，而它此前**没有任何互斥**（只有启动补跑自己那条 catchup_claim）。
多副本共库且各副本都跑调度器时同一窗口被并发处理：两份内容相同的 JSONL（归档目录重复对象）
+ 同一段 `(first,last)` 重复锚点（链校验对同一段重复记账）+ 后到者 DELETE 影响 0 行却报成功。
单副本结构上不可见，正是它长期没被发现的原因。

- `RETENTION_RUN_LOCK_KEY` + TTL 3600s，闸放在三条路径的共同汇合点（单点收敛）。
- 抢不到 ⇒ 报告"跳过"（正确结局，不写成功标记、不计失败指标）；共享态故障 ⇒ fail-closed
  跳过并记失败（宁可少跑一轮，不可重复归档）；释放前比对 owner（TTL 过期后不得误删对方锁）。
- 判据：锁被占 ⇒ 报告跳过且零删除（保留期压到 0 天使"跳过"与"真删"在数据上可区分）；
  释放后同一窗口正常清理。**变异实证**：去掉抢占 ⇒ 用例点名"必须报告跳过，实际: 完成"。

### B7 菜单防环互斥

`edit_menu` 先 `is_descendant` 判"新父不是自己的后代"，再 UPDATE，两步之间无互斥。两个管理员
并发把 A 挂到 B、B 挂到 A 时各自读到旧树、都判无环，提交后成环：菜单从根不可达（界面凭空
少两个菜单），授权/面包屑/可见性一起断；读侧虽有 `MAX_MENU_TREE_DEPTH` 兜底不至于卡死，
但用户无法自查"菜单去哪了"。

- `write_guard` 新增 `menu_tree_key()`（菜单树全局一棵，键不分片；与 `dept_tree_key` 同纪律）。
- `edit_menu` 拆「闸外壳 + `_locked`」，载荷校验留在锁外（纯函数不占互斥窗口）。
- 判据：锁被他人持有 ⇒ 429 且未落库；释放后同一编辑成功（SQLite 上无法行为复现并发，
  用这条证明闸确实覆盖写路径）。

### B8 租户导航卸载原子化

`remove` 是「`count_children` 判空」+「`soft_delete`」两条独立语句。并发下（A 删父、
B 同时在该父下挂子）两边各自通过判据 ⇒ 父被软删而子已落库：子节点从根**不可达**
（导航永不显示，管理员以为没保存成功），只能改库清理。

- 仓储新增 `soft_delete_if_childless`：把"无存活子节点"做成 UPDATE 的 `NOT EXISTS` 谓词，
  判定与写是同一条语句（`rows_affected` 即权威结论）。
- 用例覆盖新谓词两分支：有子 ⇒ 400 且父仍在；删子后 ⇒ 父可删。

## 3 证伪清单（回码后判定**不是**缺陷）

| 候选 | 回码结论 |
| --- | --- |
| 用户写路径整行回写覆盖口令 | **不成立**：sea-orm 2.x 的 `Model → ActiveModel` 产出 `Unchanged`，`UpdateOne` 只写 `Set` 列。已改为**语义锁** `test_model_into_active_model_only_writes_set_columns`（窗口内改口令后快照整体 update，口令必须保留）——依赖升级若改回整行回写立刻红 |
| 业务组织数据范围脱敏 fails open | **不成立**：全仓无 `middleware/data_scope.rs`、无 `business_org` 符号，候选引用的文件不存在 |
| 备份导出 session 错误映射 500 | **不成立**：`resolve_export_session` 不存在 |
| 短信重试删除 pending 行 | **不成立**：`dispatch` 失败返回 Err，调用方记 `status='2'` 待重试（函数名也不同） |
| SCIM 批量删除无事务 | **不成立**：`admin_batch_delete` 已是单事务（b273 合并 N+1 时一并落地） |
| 自定义数据范围"零区域"fail-open | **不成立**：b254 已在派生层 `validate_condition_types` 预检 + 未知列按解析错拒绝 |
| AI 导出文件名注入 | **不成立**：文件名是常量 `ai_chat_history`，无用户输入面 |
| 暗色主题 CSS 变量缺失 | **不成立**：`main.ts` 引入 `element-plus/theme-chalk/dark/css-vars.css`，相关变量由 EP 提供 |
| 401 会话失效对话框不去重 | **不成立**：`request.ts` 有 `pending401Queue` + `reloginPromise` 合并且有专门测试 |
| 水印偏好未接线 | **不成立**：`layout/index.vue` 读 `userPrefs.watermarkEnabled` 渲染 |
| 审计 CSV 导出未持并发许可 | **不成立**：`audit/handler.rs` 显式 `try_enter(ExcelExport)`（代码注释即说明 CSV 不走统一构造点） |
| 选择器跨页勾选丢失 | **不成立**：b309 F1 已修（`reserve-selection` + 清选择集） |

## 4 同类横向检索

| 维度 | 检索键 | 命中与判定 |
| --- | --- | --- |
| 同一判据 | `scan(`, `Some(5000)` | 4 个只读端点全部收编；`get_keys` 是同一坑的第四处，一并修 |
| 同一判据 | `fs::write`（生产路径） | 2 处（`storage/local.rs` / `common/upload.rs`）全改原子写；分片暂存写（`upload_chunk_handler`）为中间产物、由 merge 校验长度，不改 |
| 同一入口 | `storage.save(` | 仅 `sys_oper_log` 一处"先落对象后写库" ⇒ 补补偿删除；`sys_backup` 已在 b284 改为先登记 |
| 同一入口 | 长任务取消（前端） | 分片链是唯一长任务（单请求上传由 EP XHR 管理、无长尾）；`blobRequest` 下载类不涉及 |
| 同一判据 | 树形结构的"防环 → 落库" | 部门树 b129 已有闸；菜单树本轮补；租户导航改用条件更新（无环概念，只需父子原子） |
| 同一判据 | 定时任务互斥 | `retention` 已补；其余内置任务（flow 超时 / mmdb）走 `cluster_mode=leader` 或各自锁，未发现同类缺口 |
| 共享工具调用方 | `write_guard::*_key` | 新增 `menu_tree_key` 后，`with_write_guard` 调用点全部在结构锁覆盖内 |

## 5 验证

- `cargo fmt --all -- --check` 干净；`cargo clippy --all-targets --all-features -- -D warnings` **0 warning**。
- 全量 libtest（b309+b310 变更在工作树内）**2564 passed / 0 failed**（本轮开始时实测）；
  变化面复跑：`common::atomic_write` 4/4、`common::like_*` 8/8、`common::datetime` 35/35、
  `handler::monitor_cache_handler` 15/15、`integration_tests::monitor` 22/22、
  `integration_tests::path_param_decode` 6/6、`integration_tests::flow` 53/53、
  `integration_tests::sys_oper_log`（含新增 2 例）、`integration_tests::sys_menu_dept`、
  `integration_tests::tenant_nav_mount` 2/2、`integration_tests::sys_user_extra` 9/9。
- 前端：`vue-tsc --noEmit` 0；`vitest`（upload / FileUpload / monitor cache / i18n）**111 passed**。
- 变异实证三处：归档补偿删除、清理互斥、promise 队列桩隔离（各自点名到具体断言）。

### 5.1 门禁与既有缺陷（本轮连带修）

- `mdtable` 红在 `quality-batch-304` 的 F1 行：单元格内含字面竖线（`三处副本） | 早期 P1 …`）
  ⇒ 该行被解析成 5 列。属**预先存在**的文档缺陷（表格守卫此前未在本机跑过），本轮改成分号。
- `linkaudit` 计数 `apis 358→359`：根因是 `api/upload.ts` 里新增的两个纯判定助手
  （`uploadAbortError` / `isUploadAborted`）被"api 子树导出函数"口径算成一条 api——它们不发请求、
  不构成接口面。**没有刷新基线**，而是把二者移到 `utils/uploadAbort.ts`（`api/` 只留真实请求
  函数），计数回到 358。这比"确认合理后刷基线"更符合该门禁的立节目（api 面 = 真实请求面）。
- `dangaudit` 新增 2 枚 lint-staged 备份：按既有流程并入 `refs/archive/lint-staged-backups`
  （`commit-tree` 双父），逐枚写 dispositions 证据（25a183b 的 tree 与 HEAD 完全相同；
  4bc1b30 的 b309 内容已在 7faea5a/24d4220 落地，与 HEAD 仅差助手迁移），再 `--update-baseline`。

## 6 未立项（逐条理由）

- **流程"提交"无幂等键**：提交即 INSERT 新单据，两次点击产生两张单据——与全站其它"新建"
  接口语义一致（不是同一资源的重复副作用），且客户端可用既有 `Idempotency-Key` 中间件兜底。
  真正的重复副作用面（审批/转办/加签/减签）已在 b284/b309/b310 全部纳入单据闸。
- **租户导航"挂子"方向**：父被并发软删时新子节点会成为不可达节点。影响限于"管理员以为没保存
  成功"，重加即可恢复；要彻底闭合需给 `add` 也上写闸（按租户分片），收益低于改动面，记录备查。

## 7 b309 落地说明

b309 的 47 个文件在本轮开始时仍是工作树改动（未提交）。本轮先做 `fmt/clippy/全量 libtest`
基线复核（fmt 干净、2564 全绿、clippy 仅一处 `needless_borrow` 已修），随后作为
`fix(search,b309)` 一次提交入库。其中 `common/mod.rs`（`like_contains`）、`write_guard.rs`
（`flow_act_key`）、`sys_flow_service.rs`（闸外壳）因与本轮 B4/B7 同文件，已随对应 b310 提交
先行入库——提交信息中已注明。

## 8 终态

- axum：`9bc8951` → `99c18bf`（B1）→ `9957fe9`（B4）→ `2adf53a`（B5）→ `3106453`（B3）
  → `bbcdc05`（B6）→ `a0406eb`（B7）→ `20f7d07`（B8）→ `8f157d8`（b309 剩余）。
- vue：`c63a212` → `7faea5a`（B2 + 缓存截断 UI）。
- 根仓：`4972f41` → `04babc1`（b310 台账+CHANGELOG）→ `220eae9`（移除临时脚本）→
  本轮文档提交（mdtable 修复 + 悬挂基线 + 本节回填）。
- 门禁：变化面 18/18 PASS（含 docdelta 之外的 docnum/docgate/eolcheck/dupdoc/dupsynth/
  heading/nclaim/rusthyg/placeholder/mdtable/dangaudit/linkaudit）。
- 前端：`c63a212` → `7faea5a`（b310 缓存 UI + 上传取消）→ `24d4220`（b309 前端剩余 + 助手迁移）。
- 推送：axum `8f157d8`、vue `24d4220` 已推 origin（gitcode bmate），远端 hooks PASSED；
  另有 gitee / github / labs 三个镜像源停在 2026-11-02（落后 111 提交）——属预先存在的
  镜像滞后，不在本轮推送范围（根仓无 remote，台账只在本地产物内）。
