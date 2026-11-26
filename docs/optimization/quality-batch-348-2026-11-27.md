# 质量批次 b348（2026-11-27）— 锁定键归一 + job cron 跨实例 + 树闸收敛 + 前端六族

> 轮次定位：**变化面轮**（b347 全量；本轮改动含横切谓词但种子未动，按节奏走变化面 + 受影响模块全量单测）。
> 起点：根仓 `6119c24` / axum `50c332b` / vue `6de1072`，三仓干净、悬挂基线内、dangaudit PASS。
> 四路深审（后端 A：消息/任务/AI/报表/审批；后端 B：树/租户/分页/导出/认证；前端：dashboard/AI/flow/monitor/profile/register；工程：文档/脚本/配置一致性）共 29 候选，**全部成立落地（25 项）+ 3 项裁决保留现状 + 2 项并入同类**，证伪 0（本轮候选全部带可构造失败序列）。

## 一、后端落地（10 项）

### B1（P1）登录/TOTP 失败计数键归一化——MySQL ci 下变体爆破绕过锁定
`login_fail:{username}` / `totp:login_fail:{username}` 用**原始 DTO 字符串**分键，而 `find_active_by_user_name` 的大小写折叠交由 DB collation（MySQL 部署默认 `*_ci`）：`Admin`/`ADMIN` 与 `admin` 命中同一行但各自享有独立 5 次配额 ⇒ 账号锁定被 32 个大小写变体完全绕过（密码与 TOTP 同族）。新增 `login_fail_key(prefix, username)`（trim + lowercase）单一事实源，四处（check_fail_count / record_login_failure / TOTP 计数 / 成功 DEL）共用；SQLite（BINARY）下变体本就查不到行，归一化无害。**守卫**：`login_fail_key_folds_case_and_whitespace` 单测（变体同键、不同用户不污染）。

### A1（P1）job cron 编辑只热更本实例——多实例下旧 cron 真实触发
`edit_job` 提交后只调本实例 `scheduler.update_job`（remove+add）；b342 执行前重读只校验 status/del_flag 并刷新执行参数，**触发时刻仍由旧注册决定**：A 改 03:00→04:00 后，B 在 03:00 照常真实执行（外部副作用），04:00 只有 A 跑。修复：add_job 闭包捕获归一化 cron 快照 + 自引用弱句柄（`OnceLock<Weak<JobScheduler>>`，构造点 `initialize/mod.rs` 在 `load_from_db` 之前 set）；触发时比对 DB 当前 cron，失配 ⇒ 跳过本次执行并 spawn remove+add 重注册（自愈）。**递归 future 类型循环**（add_job 的 future ∋ Job ∋ 触发闭包 ∋ spawn ∋ add_job）以类型擦除边 `add_job_erased`（`Pin<Box<dyn Future + Send>>`）断开。**守卫**：形状锁 `cron_mismatch_check_stays_in_fire_closure` 四段断言（快照捕获/失配比对/重注册/擦除边）。

### A6（P1）resubmit_demo 全程无闸——双击 500 / 幽灵待办
approve/countersign 都走 `flow_act_key` 单据闸，唯独 resubmit 全程无闸：doc 快照判断 + 主键无条件覆盖 ⇒ 双击重提交时两请求都读 rejected/round=R 都开 R+1 轮；assignee 相同则第二个事务撞 `uk_flow_task_biz` 折 500，主管换人则两批插入都成功 ⇒ 同轮同节点两行 pending（幽灵待办，settle 不清兄弟行）。修复：公开入口做快照预检（提前失败）→ `flow_act_key(tid, biz, doc_id, current_round)` 闸 → `resubmit_demo_locked` 闸内重读 doc 权威判定（status=pending ⇒ 幂等 400 而非 500）。

### A4+A5（P2）看板保存/数据集列回写丢失更新——update_time CAS
`save_dashboard` 主键无条件整行覆盖：设计者 A 基于 v1 的后写静默抹掉 B 已提交的 v2（纯 JSON 无 diff，事后无法发现）。`preview_dataset` 的 columns_meta 回写同形状：慢查询期间另一设计者换了模板 ⇒ 旧模板采样列覆盖新模板行（字段映射静默错位）。修复：两处 UPDATE 带 `update_time` 快照 CAS（NULL 行用 `is_null()`——`= NULL` 恒假），dashboard 0 行 ⇒ 409 `dashboard_conflict` 提示刷新；preview 回写前先比对 `sql_template` 未变 + CAS，落空/放弃只 INFO 不报错（试跑结果照常返回）。

### A2（P2）AI 失败流量 token 用量归零
LLM 成功但 `extract_sql`/`sql_guard`/执行失败时 usage 随 anyhow::Err 整体丢弃，handler 失败留痕 `save_history(..., None)` 三列落 NULL——提示词调优期守卫拒绝是高频结局，失败流量成本观测整体失真。修复：`chat` 失败改携 `AiChatFailure { error, token_usage }`（LLM 前失败 None 即如实；post-LLM async 块携带已耗用量），handler 失败分支如实落列。

### A3（P2）公告邮件群发零留痕 fire-and-forget
收件人/偏好查询 Err 整批放弃、`send_batch` Err 仅 WARN——公告照常"发布成功"，零 DB 留痕、无补发载体。修复：`SysMsgService::record_notice_batch_outcome` 批次汇总行（to_addr 空、max_retry_count=0 ⇒ 重试查询永不认领——汇总行不可逐行重发，补发由重发公告承担；对照 record_unresolved_failure 同族语义），四个出口（查询失败/偏好失败/发送失败/成功）全留痕。

### A7（P2）site 渠道 to_addr 非数字静默假成功
`parse::<i64>()` 失败 `return Ok(())` ⇒ 上层落 status='0' 带发送时间，实际零投递且与真实成功同形。修复：非数字/非正数/目标用户不存在（find_by_id + del_flag 判定）一律 Err ⇒ status='2' 可归因进重试链；新 i18n 键 `error.msg.site_addr_invalid`。

### B2（P2）M2 字段权限详情面穿透
GET /system/user/{id} 兼任详情查看与编辑回显，此前只做 M1 掩码——列表被隐藏的手机号详情仍返回 `138****5678`（违反 M2"隐藏连形态都不给"）。`get_user_form_data` 接入与 list/export 同一判定入口的隐藏集合（签名加第 4 参），隐藏字段回 None——**编辑流不受影响**（edit_user 的 None=不修改语义天然兼容）；原"编辑回显不裁剪"登记口径按契约更强一侧收敛并在注释里留案。**守卫**：`it_form_data_honours_hidden_fields`（隐藏⇒None + 未隐藏照常掩码 + 空集合零变化）。

### B3+B4（P2）菜单/部门树三写口收敛同闸
`add_menu`/`add_dept` 全程无闸（父行校验→插入 TOCTOU：并发 delete 软删父 ⇒ 新节点从树永久不可达，perms 幽灵授权面）；`delete_menu` 走 rbac_bind 与 edit 的 `menu_tree_key` 互不互斥、`delete_dept` 无任何树闸（edit 换父校验与 delete 软删交错 ⇒ data_scope 漏整棵子树）。修复：add 收敛进 edit 同款 `with_write_guard`（menu 全局/dept 按分片租户，闸外读父行只算分片键、闸内重读权威判定——b337 纪律）；delete 经新增 `acquire_named_lock`（通用 HeldLock 形态，三档语义与 rbac 闸同口径）持树键，menu 的 rbac 闸保留（关联清理与授权写入方互斥；两闸无嵌套调用方无锁序环）。

### B5+B6（P2）注册归属档位 + 停用租户键复活
注册 `add_user` 硬编码 operator_tid=0：HostTenant 只用于开关/验证码，租户域名开放注册的账号恒落平台（配额/列表错位）。修复：`[register].tenant_from = platform（默认=现状等价）| host` 模式开关（settings.rs `RegisterTenantFrom`，非法值回落 platform + WARN），register 按档解析归属；config.toml.example 同步（config_parity 双侧）。租户运行时键 30 天 TTL 过期后停用/宽限态"键缺失⇒Active"原地复活（jwt.expire_hours>720 + 停用后无人触发写键即复现）：非 Active 态键改 10 年持久 TTL（`TENANT_NONACTIVE_KEY_TTL_SECS`），Active 保持 TTL（等价表达），回 Active 走既有五处 sync 重写。

### B7（P1）WS 停机臂与首帧竞态——潜伏缺陷，本轮实测暴露（补记）

现象：b348 变化面跑 WS 全族 6 用例全红（`期望文本帧，实际 Close(Away, server shutdown)`），
且 **pristine b347 代码同样失败**（stash 二分实证）——b347 全量轮却 2688 全绿。
根因回码：`shutdown::subscribe()` 在 `init` 未调用的进程（**测试进程无人调用 init**——
它只在 main.rs）退化为裸 `watch::channel(false).1`，sender 即刻被丢弃 ⇒
`changed()` 立即返回 `Err(Dropped)` ⇒ `tokio::select!` 的 shutdown 臂瞬间完成，
与首帧到达**赛跑**：全量轮恰逢帧赢、过滤跑/重载时段 shutdown 臂赢。这不是测试环境问题，
是**生产同形状的潜伏缺陷**（main 先 init 所以生产不受影响，但任何"未走 main 装配的宿主"
——嵌入形态/测试/未来子进程——都会命中）。
修复：`subscribe()` 未 init 时**自建共享通道并收纳 sender**（幂等，与 init 同一把 OnceLock），
`changed()` 如实等待置位。修复后 WS 全族过滤跑全绿。
教训：**"全量绿 ≠ 无缺陷"**——过滤跑与全量跑的差异本身就是信号（见 §八）。

## 二、前端落地（8 项）

- **F1（P1）注册页验证码失败全静默**：`getCode` 空 catch + 图区无失败分支（login 同族已修）——移植 `captchaLoadFailed` 通道 + 加载图标/失败 span/重试按钮三态（`<Loading>` 全局注册）。
- **F2（P2）告警渠道列名被弹窗远程搜索污染**：列表解析直接在表单候选 `channelList` 里 find——弹窗内搜索收敛候选后，列表不在收敛集的渠道退化成裸数字 ID。展示通道独立：`displayChannels`（keyword='' 一页）+ `watch(dataList)` 补齐缺失 + `#id` 回退兜底。
- **F3（P2）流程设计器节点改名/删除不联动边**：id 直写/直接 splice 留下孤儿端点（保存才报 edgeFromMissing 且满屏找不到该节点）。`onNodeIdChange` 改名同步替换全部 `e.from/e.to`；`removeNode` 级联删引用边。
- **F4（P3）固定 px 弹窗窄屏溢出批量收口**：48 处 `width="NNNpx"` + 4 处 drawer `size="NNNpx"` 统一 `min(90%, Npx)`（alert 页既有布场为参照）。**误伤修正**：首轮正则把 47 处 `label-width` 一并改掉——表单标签列宽是布局语义非浮层宽度，全部回退；终态 grep 确认 52 处全部落在 el-dialog/el-drawer（多行属性形态逐一抽验）。
- **F5（P2）AI 面板 replay 不清 errorMsg**：进入态清理与 ask() 同口径（否则成功后"出错横幅"挂在结果卡上方）。
- **F6（P3）在线用户自动刷新不判 tab**：回调补 `activeTab.value === 'admin'`（"我的会话"页签下全量列表照发）。
- **F7（P2）手写 formatTime 残留两处**：MySessionPanel（loginTime）与 ip-location（mmdbModified，秒级时间戳 parseTime 原生支持）迁 `parseTime`；ip-location 保留 `|| '-'` 空态语义。
- **F8（P3）dashboard 裸 window resize**：走 `useWindowResize` 单一通道（b155 项 2 同族）；**守卫白名单撤销** dashboard 豁免项（bare 注册消失，豁免表"必须仍命中"活性检查会挡 stale 项）。

## 三、工程落地（8 项）

- **G1 限流档位 19→67**：AGENTS.md 与 deploy/README 的"19 条"均为 b72 时代快照。文档更新为 67 + **doc_num_guard.py 扩展**：`rate_tier_facts`（代码侧数 `SENSITIVE_LIMIT_TIERS` 元组）× `doc_rate_tiers`（文档侧 `（**N 条**` 句）双向对账，selftest 补正控/负控/解析失败三夹具（"selftest 6 条双向 + 3 条解析失败"）。
- **G2 重资源清单 13→17**：deploy/README 缺 b140/b147/b240 四项——补 `backup:download 2` / `report:board-source 8` / `tool:recording-replay 2` / `operlog:chain-verify 4`（label/permits 逐项从 resource_gate.rs 实取）。
- **G3 导出路由 17→18**：AGENTS 的"17 条 /export 路由"（export_gate 采集面）实测 18 条更新；"16 条导出端点统一收口"经核仍准确（16 个 handler 文件引用 excel 构造点）保留。
- **G4 CHANGELOG b343 断档**：台账有 P1 级修复（域名验证 CAS 重复签发 / 告警伪 code / 锁屏卡死）但三仓 CHANGELOG 零命中——根仓补合并条目，"台账批次号 ↔ CHANGELOG"一一对应链修复。
- **G5 Helm 两键缺转发**：`CONFIG_ENC_KEY_PREVIOUS`（密钥轮换过渡，存量信封解密）与 `SSO_ACCESS_TOKEN_TTL_SECS` 补 values.yaml + _helpers.tpl（configEncKeyPrevious 走 existingSecret 同风格；TTL 0=代码缺省不注入）——helm_values_audit 的 chart env ↔ settings env 交叉核对自动覆盖新键。
- **G6 helm_render_matrix 自检孤例**：全仓唯一"本体在册、自检缺失且无豁免"的门禁脚本。补 `--selftest`（CASES 表形状含正反例配额、chart 路径真实存在、`<no value>` 探针 + YAML 解析双向——不碰 docker）；主体重构为 `run_matrix()` 支持 `__main__` 前置分发；run-gates 配对登记 `helmmatrixsynth`（电池 124→125）。
- **G7 MSRV 无机械强制**：Cargo.toml 补 `rust-version = "1.96"`（与 rust-toolchain 注释/Dockerfile 三处同源，cargo 原生 fail-fast）。
- **G8 JWT_EXPIRE_HOURS 双默认无口径**：compose 注释补"部署面 6h 是生产收紧、代码缺省 24h，有意差值非漂移"。

## 四、同类横向检索（铁律 3，逐维记录）

| 判据/形状 | 检索键 | 逐点判定 |
|---|---|---|
| ①失败计数按原始串分键 | `grep "login_fail:\|record_login_failure"` | auth_service 四处全归一 ✅；webauthn 无失败计数（凭据唯一索引兜底）⇒ 不适用；IP 锁键（IP 串）无大小写语义 ⇒ 不适用 |
| ②单实例热更类调度 | `grep "update_job\|add_job\|remove_job\|reload_jobs"` | sys_job_service 4 处写口全部经调度器单实例方法（失配检测在闭包统一兜住）✅；reload_jobs 仅备份恢复（全量重建）⇒ 语义不同不适用 |
| ③流程动作无闸 | `grep "flow_act_key("（4 处）` | approve/countersign_del/ countersign 已有；resubmit 本轮补 ✅；withdraw/transfer/delegate 走条件更新（`*_if_pending`）+ 行锁，终态收敛一致 ⇒ 深审已证伪不适用 |
| ④主键无条件整行覆盖 | `grep ".update(&self.db)"`（report 族 3 处） | save_dashboard/preview 回写本轮 CAS ✅；`sys_report_board_service:465`（属主个人看板）危害较低 + 同形状 ⇒ 登记为后续候选（本轮不动，避免变化面失控） |
| ⑤守卫拒绝丢观测 | `grep "save_history"`（3 调用点） | chat 失败/成功双路携 usage ✅；replay 无 LLM 调用 None 即如实 ✅ |
| ⑥树写口闸覆盖 | `grep "tree_key\|acquire_rbac_bind"`（menu/dept/nav） | menu add/edit/delete 三口同键 ✅；dept add/edit/delete 三口同键 ✅；L3 nav 三口 b337 已同闸 ✅；delete_menu 的 L3 级联（b341）持 rbac 键与 nav 闸的"删一半-挂一半"残留窗口后果轻（悬空配置行加载期跳过）⇒ 登记不立项 |
| ⑦注册链路归属 | `grep "add_user("` 全写口 | register 本轮开关化 ✅；OAuth/SSO/SCIM 归属各有明确来源（供应商租户/凭据租户）⇒ 不适用；add_user/edit_user 走 operator 数据范围 ⇒ 不适用 |
| ⑧验证码失败静默 | `grep "getCodeImg"` | login（b173 已修）/register（本轮修）全仓仅此两处 ✅ |
| ⑨远程候选污染展示 | `grep "useRemoteOptions"` 消费点 | alert 渠道列（本轮分离）✅；模板列不渲染于列表 ⇒ 不适用；其余消费点均为纯表单下拉无列表回查 ⇒ 不适用 |
| ⑩手写时间格式化 | `grep "function formatTime"`（views） | MySessionPanel/ip-location 两处迁移 ✅；guard 采集规则（TIME_PROPS 字段作唯一实参的自定义函数）登记为形状锁候选 |

## 五、验证

- **axum**：cargo check lib+tests 0 err / fmt 0 / clippy 0 warning；受影响模块（auth/msg/notice/flow/report/menu/dept/scheduler/job/ai/field_perm/tenant/pii/binding/config/settings）变化面测试全绿（结果回填 §七）；新增测试 3（login_fail_key / cron 形状锁 / it_form_data_honours_hidden_fields）。
- **vue**：vuetsc 0 / eslint 0（dashboard 未用导入清理）/ prettier 0；变化面 vitest（alert/ai/online/dashboard/designer/register/守卫测试）结果回填 §七。
- **门禁**：docnum（含新限流对账腿）PASS；helmmatrixsynth 新增 PASS（helmmatrix 本体依赖 docker，本机未运行属环境缺位，与 b89 环境归因口径一致）；mdtable/fence/heading/docgate PASS。
- **误伤修正记录**：F4 首轮正则误改 47 处 label-width——全部回退，终态 52 处浮层逐一抽验归属组件。

## 六、不立项 / 保留现状（裁决记录）

1. **工作区跑批残留**（b347 同款裁决）：保留证据链。
2. **sys_report_board 个人看板同形状 CAS**：属主单一写者、危害低，避免本轮变化面失控，登记后续候选。
3. **delete_menu 的 L3 级联悬空窗口**：后果轻（悬空配置行加载期跳过），已登记。
4. **Cargo 依赖多版本**（b347 同款）：传递依赖生态常态，无 CVE 信号。
5. **AI 配置六键顺序读瞬时撕裂**：cache-aside TTL 有界，未达立案标准（深审 A 路证伪段）。

## 七、测试结果回填

- **axum 变化面**：19 过滤词族（auth/msg/notice/flow/report/menu/dept/scheduler/job/ai/field_perm/tenant/pii/binding/config/settings/rbac/write_guard/excel/ws）**1298 passed / 0 failed**（153s；含修复后 WS 全族、msg 契约反转用例、dept 三写口形状锁、B7 修复验证）；clippy --tests 0 warning。
- **vue 变化面**：vuetsc 0 / eslint 0 / prettier 0；变化面 vitest **78 例绿**（alert/ai/online/dashboard/designer/register/守卫 10 文件 68 例 + layout/i18n 8 文件 100 例中的变化面部分）。
- **门禁**：docnum（含新限流对账腿，selftest 6+3 夹具）/mdtable/docgate/gatesynth/helmmatrixsynth PASS；电池 124→125 把（AGENTS/TESTING 同步）。
- **终态哈希**：axum `b93fe85` / vue `c9bdfe4` / 根 `cc71c88`（含悬挂归档补记 f4240aa）。

## 八、经验

- **过滤跑红 + 全量绿 = 差异本身就是信号**：先怀疑环境（本轮先怀疑了 bash 通道 ctrl_c——pwsh 复跑仍红才排除；通道差异是真实变量，b272 已有一次），再 stash 二分证伪"我改的"，最后回码找"什么在两个形态之间不同"——本条是共享通道 vs 即弃通道的竞态。
- **pristine stash 二分是"是不是我改的"的最快裁决**，但两条通道各跑一次更稳。

- **helm 参数是成对的**：CASES 形状校验第一版把 `['--set', 'k=v']` 逐元素判 `--` 前缀，70 条全红——参数对必须配对消费。
- **递归 future 用类型擦除边断**：spawn 里 await 会让 future 类型自嵌套（Job ∋ 闭包 ∋ spawn ∋ 同一函数），`Pin<Box<dyn Future + Send>>` 命名返回函数是标准断点。
- **批量正则先看属性语义**：`width="..."` 在 el-form 上是 label-width（布局语义）、在 el-dialog 上是浮层宽度——同一属性名两种语义，正则必须锚定组件上下文或先全量 diff 抽验。
- **签名变更先 grep 测试调用方**：lib check 绿 ≠ test 编译绿（#[cfg(test)] 是独立编译单元），`cargo check --lib --tests` 才是签名变更的完整门。
- **文档数字更新必须连对账机制**：19→67 若只改数字，下一轮扩员再漂；doc_num_guard 双向对账（代码数 × 文档数）才是闭环。
