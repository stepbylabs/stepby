# 批一百四十九（2026-11-02）｜「读不出来」在加密、共享态与会话归属三条通道上不再冒充正常值；悬挂两个批次的前端交付落库

## 0. 一句话

b146 那批前端交付被台账记成"另一条线的未提交改动"，于是**悬了整整两个批次**——本批先把它按
取证落库（归属订正见 §1），再把自己这条线做完：把"失败被折成正常值"这一族从**注释纪律**升级成
**类型 + 共用尺 + 结局指标**，三处各写一份的私有谓词并轨成一条（取值方向取最严那一支），
顺手抓到三条真缺陷（流程超时提醒整轮不发、SSO userinfo 缓存失效被读成未登录、租户管理员踢不掉旧会话却收到 403）。

## 1. 工作面来源：这批落地的是两个窗口的产出

`git status` 给不出"谁写的"——未跟踪文件对两条线长得一模一样。本批用的尺是**会话 transcript 里
`Write`/`Edit` 工具调用的 `file_path` + `timestamp`**（脚本 `_scratch/b149_author_probe4.py` /
`who_wrote.py`，全程只读），逐路径打印"本会话改过几次、首末时刻"。据此把未提交面分档：

| 面 | 文件 | 产出窗口 | 本批动作 |
| --- | --- | --- | --- |
| 前端四族（§3） | `stepby-vue` 24 改 + 5 新 | **b146**（首末 `09:59:39Z … 12:21:09Z`，正落在 b146 收口窗口） | 落库 + 订正 b146/b147/b148 的归属句 |
| 后端会话归属（§2.1） | `common/session_owner.rs`（新）+ 三处调用点 | **b146**（`11:23:58Z … 11:53:25Z`） | 落库 |
| 限流 `auto` 档 | `config/settings.rs`、`config.toml.example`、locales | **b146**（`10:34:16Z … 10:37:23Z`） | 落库（配套审计见 §4） |
| 加密结局层 / 共享态三态 / 共用折叠尺（§2.2–§2.4） | `encrypted_value.rs`、`store_outcome.rs`、`fold_scan.rs`、`encrypted_backfill_contract.rs` | **b149**（`14:33:34Z … 15:59:43Z`） | 本批新写 |
| 录制线（对照） | `views/tool/recording/index.vue`、`api/tool/recording.ts`、`repository/op_recording.rs`、`service/op_recording_replay.rs`、`tests/e2e/main.mjs` | **另一条线**（本会话 `Write`/`Edit` 记录里一次都不出现） | 不碰——它已由 `a2f8ccd` / `6c64534` 自己落库 |

**反向对照必须同批做**：只证"前端是我写的"不够，还得证"录制不是我写的"，否则这把尺可能被读成
"整个工作树都归我"。两半用的是同一条判据（工具调用记录），方向相反。

**一条可推广的**（与 AGENTS ⑬「锁的输入必须实测」、㉖「结论只能由改回缺陷形状的那一次执行作证」同族，
只是这次的面在**归属**上）：**"这不是我写的"也是一句需要证据的断言**。拿"另一条线"当默认解释的代价不是
措辞不准，而是自己的交付悬着没人落库，而每一批的基线行都在替它把数字越记越远——`vitest` 从 236/2213
涨到 241/2253 的 5 把新判据，b147 与 b148 各记了一次"并行窗口未提交改动"，两次记的都是我自己的文件。
b146 台账的订正已经写在该批 §8 末尾（含方法与逐档结果），b147/b148 的原文不抹改，由本节收口。

## 2. 后端：把「失败折成正常值」做成类型，而不是做成注释

### 2.1 旧会话租户归属回查（`common::session_owner`，b146 线产出）

改造前三处站点（在线列表、强退、看板在线数）都写成
`tenant_ids_by_user_ids(..).await.unwrap_or_else(|_| HashMap::new())`，再把查不到的行折算成
`tenant_id = 0`。于是**数据事实**（"这个用户没有归属记录"）与**存储故障**（"这次查询失败了"）
产出同一个值。最贵的一处在强退：租户管理员踢本租户的 v2.13 旧会话时 `session_tid` 被算成 0，
与 `operator_tid != 0` 不等 ⇒ 返回 **403「无权限访问该资源」**——界面把一次数据库抖动说成"你越权了"，
管理员去提权限工单而不是重试，而那条会话仍然活着、没人知道为什么踢不掉（漏吊销不可归因）。

`LegacyOwnerLookup<K>` 三结局（`Resolved` / `Orphan` / `Failed`）把这条判断做成必须分支的类型；
泛型 `K` 同时覆盖主路径（按 `user_id`）与 Redis 故障降级路径（按 `user_name`）——两条路共用同一个
结局类型是刻意的，否则"失败折成空表"会在第二条路上重新长出来（b90 ①「修一处不是修一类」）。
租户侧遇到 `Failed` 一律 **503 响亮失败**并给出受影响条数，平台侧不受影响（它本来就看得全）。

### 2.2 字段加密的结局层（`common::encrypted_value` + `initialize::encrypted_backfill_contract`）

`EncryptedString` 是 sea-orm 自定义列类型：实体字段声明类型即"注解"，取存自动加解密。但它的
`Into<Value>` **结构上没有失败通道**——密钥没配 / 加密失败时只能返回一个值。改造前那条路径是
`sealed.unwrap_or_else(|e| { error!(..); plaintext })`：明文照样落库，而"这一次到底是**没密钥**还是
**密钥坏了**"只活在一行 error! 里，且每次写都打（刷成流水）。

三条腿：

1. **写侧五档 / 读侧四档结局类型**（`SealOutcome` / `UnsealOutcome` + `Site`）。分类是**纯函数**
   （`classify_seal` / `classify_unseal` 只吃输入与现状，因此每一支都能被单测喂到——真实存储不会
   配合造故障，与 b126 `TokenRevokeOps` 同一条理由）。
   "密钥可用后重启会补上"（`Degraded`）与"要先配 `CONFIG_ENC_KEY`"（`NoMasterKey`）是**两种整改动作**，
   折叠成一种就是让人做错事；解不开（`Undecryptable`）与"本来就是明文"（`LegacyPlaintext`）同理。
2. **首告 + 计数 + `/metrics` 渲染**：按站点 `AtomicBool` 只首告一次（每请求路径，刷成流水会淹掉真实
   信号——b69），计数数组必须是 `static [AtomicU64; N]` 而**不能是 `const`**——`const` 每个使用点各得一份
   副本 ⇒ 指标恒 0（clippy `declare_interior_mutable_const` 抓得到形状，但"恒 0"这个结局只有**同槽位两次
   必须严格递增**的运行时判据看得见）；`render_prometheus()` 的采集面取 `SealOutcome::ALL` /
   `UnsealOutcome::ALL`，少渲染一档即红（"有计数、`/metrics` 里看不见"与"写了没接线"是同一件事，⑮）。
3. **回填契约锁**（`encrypted_backfill_contract`，项 17a）：v5-E6 启动回填的 `TARGETS` 是手写清单，
   而"哪些列是密文列"这个事实长在 `src/entity/*.rs` 的列类型上。模块文档原先只写"新增加密列必须同步
   登记"——那是注释不是判据。现在按实体列类型派生采集面做**三腿双向**对账：漏登记必红、条目腐化必红、
   **两边都有但主键名不一致**必红（回填 SQL 是 `SELECT {pk} … WHERE {pk}` 拼出来的，主键名写错时每行
   读取失败被 warn 跳过 ⇒ 该列永不回填而集合看起来是对的——这一型只有腿 3 看得见）。
   这条锁是 `NoMasterKey` / `Degraded` 两个降级档**唯一的自愈前提**：17b 让降级可见，17a 让降级可恢复。

日志侧边界：错误串先过 `redact::fold_abs_paths` 再 `safe_truncate(.., 240)`，**不得**带上任何敏感值本身（C.9）。

### 2.3 共享态读写三态（`common::store_outcome`）

`SharedStore::get` 返回 `Result<Option<String>>`、`set_nx_ex` 返回 `Result<bool>`、`set_ex` 返回
`Result<()>`。改造前三者各自被调用点折叠，而**两处 `set_nx_ex(..).await.unwrap_or(false)` 的注释意图
恰好相反**：一处把故障算进"未抢占"（本轮不发提醒），一处写"最坏退化为本轮多实例各发一次"——代码都是
`unwrap_or(false)`，于是**两个意图都不可能由代码保证**。三态类型（`CacheRead` / `Window` / `WriteAck`）
让调用点必须为第三支 `Unavailable` 选一条路，而不是靠"记得写 match"：

| 调用 | 三态 | 折叠写法的后果（本批实测） |
| --- | --- | --- |
| `get` | 命中 / 确实不存在 / **读不出来** | `unwrap_or(None)` ⇒ 后端坏了被读成"未命中"；`sso_handler::userinfo` 正是这一型，鉴权类键更坏（会被读成"没有"） |
| `set_nx_ex` | 抢到 / 被别人抢到 / **存储不可用** | `unwrap_or(false)` ⇒ 存储坏了被读成"没抢到" ⇒ **该做的事整轮不做**（`sys_flow_service` 两处超时提醒窗口） |
| `set_ex` | 写成功 / **写失败** | `let _: Result<(), _> =` ⇒ 结局整条丢掉，日志照打"完成" |

留痕放在**通道里**而不是调用点（理由与 b145 `outbound_error_body` 相同：放在调用点就会漏，而漏掉的那一处
正是"故障与正常同形"的所在）。**日志不写键名**——键常含令牌哈希 / 会话标识（`sso:userinfo:{sha256}`、
`user_sessions:{uid}:{ip}:{browser}`），写了就是把 PII 放进日志（C.9）；只写站点标签。
指标同族（`Site::ALL` 派生三条量），`/health` 与 `/metrics` 两处接线由形状锁反查。

审计侧同族第二条（`middleware::oper_log::TargetTenant`）：`.lockx().ok()` 把**锁中毒**折成 `None`，
于是"审计字段没写到"与"锁被前一个 panic 弄坏了"同形——中毒是一支真实的、可复现的失败，必须有自己的结局。

### 2.4 三条私有谓词并轨成一条共用尺（`common::fold_scan`）

同一句纪律此前有三份**互不相等**的尺：`sys_report_service` 的只判三支、`redis_store` 的
`reports_bootstrap_failures` 锁死在一个函数、`response_cache` 的只判 `unwrap_or_default()`。
三份各自少一支，于是 `unwrap_or(false)`（抢占键）与 `unwrap_or(None)`（缓存读）这两型**长期没有任何判据
覆盖**——本批实测生产码各有 2 处，全部静默。

并轨时取值方向取**最严的那一支**而不是取交集（㉘：借"统一"之名放松另外两把锁是同一批最容易犯的错）。
形状清单 `FOLD_NEEDLES` 8 支 + `POISON_NEEDLES` 2 支，都由**编译期** `const _: () = assert!(len == N)`
与"每支 needle 必须被夹具抓到"的双向用例钉住——needle 表与夹具表数量必须同步变动，否则构建即失败
（这一族的历史形态就是"needle 拼错/漏写而真实树照样全绿"）。判据方向刻意要求**同一条语句里有 `.await`**：
`map.get(&k).copied().unwrap_or(0)` 是合法默认值，做成"见 `unwrap_or` 就红"会误报一片、结局是被放宽（⑯(c)）。
允许表当前为**空集**（三族缺陷全部按根修，不靠登记消化），而"登记未命中必须报撤销"这一支仍留在判据里，
免得将来加了豁免又忘了撤。

## 3. 前端四族（b146 线产出，本批落库）

四条判据文件 + 三处生产码改动，症状互不相干、成因同形——**"Promise 没抛异常"被当成"这次成了"**。

| 族 | 病灶（改造前 HEAD 实测） | 屏上结局 | 载体 |
| --- | --- | --- | --- |
| 导出/下载假成功 | `useExport` 的 `download().then(() => msgSuccess(..))`，而旧 `download()` 在 **HTTP 200 + JSON 错误体 / 0 字节载荷 / 保存通道被拒 / 请求层失败**四类出口上全部 resolve；`useCrudTable::exportRaw` 用"耗时 >800ms"当成功判据（30 个列表页共享）；`operlog` 靠 `.catch` 保留对话框而旧契约**从不 reject**（那次修复实际空转）；`backup::handleSelfExport` 把响应丢掉就说"导出成功" | 同一屏幕同时有"后端失败理由"与"导出成功" | `utils/downloadOutcome.guard.test.ts` 8 例（采集面由事实派生，不按文件名枚举） |
| FileUpload 声明上限被自己的分流跳过 | `if (shouldChunk(size)) return false` **排在** `fileSize` 校验之前，注释写着"fileSize 仅对单请求路径生效"，而组件提示是「大小不超过 {{fileSize}}MB」 | 9MB 文件绕过 5MB 声明直接传成功——屏上那句话没有判据支撑（b139"字段存在但没人消费"的同族） | `FileUpload/fileSizeGate.test.ts` 4 例（8MB 是传输方式，fileSize 是策略；策略不得被实现细节绕过） |
| 参数治理锁定清单 | `.then(赋值).catch(() => {})` ⇒ 一次抖动后 `lockedKeys` 恒空，而禁用判据是"这个键在清单里" | "没查到"渲染成"这个键没被锁"，平台专属键的治理三控件呈现成**可编辑**且没有任何一句话说明不知道（AGENTS 65 在**禁用态**上的断面） | `config/lockedKeysState.test.ts` 5 例（失败⇒告警+重试；**不**改成"全部禁用"——那是把一种误导换成另一种） |
| 用户详情抽屉陈旧 | `info` 是**永不复位**的 `reactive`，`Object.assign(info, res.data \|\| {})` 不删键，`catch` 只写 DEV 日志 | 看完 A 再看 B 而 B 没读到 ⇒ 抽屉里是 A 的账号/部门/状态冒充 B；B 成功但某字段为空 ⇒ A 的旧值原地幸存（㊷ 的第三断面） | `user/userViewDrawer.test.ts` 5 例（含"200 但 `data` 为空也算没读到"） |
| 上传配置「不带」与「带空串」同指令 | `buildCredentialPatch` 若把空串照发，后端语义是"写入空值"（回落出厂值），**不发这个字段**才是"不动那一列" | 页面级用例只能证明"载荷里没有空串"，证明不了"键在不在" | `api/system/uploadConfig.test.ts` 4 例（纯函数结局表） |

`uploadConfigPage.test.ts`（7 例）与 `request.download.test.ts`（8 例）、`useExport.test.ts`（10 例）、
`backupPage.test.ts`（7 例）、`capabilityGuard.test.ts`（7 例）、`loadBeforeWrite.guard.test.ts`（10 例）
是这五族的消费侧配套。**归属说清**：本批 `stepby-vue` **没有新的单测产出**——`vitest` 241 文件 / 2253 例
与 b148 记录的断面**逐数相同**（那一批把这套未提交面记成"并行窗口未提交改动"，实为本会话 b146 窗口的交付，
见 §1）。

## 4. 发布面：chart 写着 `auto` 而后端只有两档

`deploy/helm/stepby/values.yaml` 的 `rateLimitMode: auto` 与它自己的注释（`auto | local | redis`）
长期是**假旋钮**：后端 `RATE_LIMIT_MODES` 只有 `local|redis`，`auto` 被当非法值静默折成 `local`，
只剩一句启动 WARN。而该 chart `replicaCount` 默认 **2** ⇒ 进程内令牌桶在多副本下把配额放大 N 倍，
正是 `[rate_limit]` 这一档立项要关的口**由默认值重新打开**。

两条同时做，方向是"转正"而不是"删档"（项目定位：能力全备，砍掉等于没做）：

1. `auto` 成为正式档位：`RateLimitMode::parse` → `resolve(raw, shared_store_on_redis)`，裁决与
   `[cache].mode` **同源**（谓词只有一份；两边各写一次 `redis_url` 可用性判断必然漂）。显式
   `local` / `redis` 不受共享态档位影响——限流桶走 `state.redis_conn` 独立通道（AGENTS A.1 的"唯二例外"）。
2. `scripts/helm_values_audit.py` 新增第四条判据 **V「值不在档」**：env 名对了、**值**却是后端不认识的
   档位 ⇒ 判红。取值集合**跨语言对账回 `settings.rs` 的注册常量**，不建第二份清单（㉘）。
   原有 U（values 写了模板不读）/ D（模板引用 values 没有）/ E（模板设的 env 名后端不认）三条方向各异，
   V 补的是"名字对而值错"这一型——E 判据对它完全沉默。

## 5. 门禁与文档面

| 项 | 立的案 | 落法 |
| --- | --- | --- |
| 24a `docnum` 按行建集合 | 同一事实（vitest 断面）由 `AGENTS.md` 与 `TESTING.md` **两行**供给，而 PATTERNS 按 **JSON 路径**建字典 ⇒ 后一行静默覆盖前一行，"两份文档抄同一个数、只改对其中一份"照常绿。实测 `TESTING.md:139` 停在 235/2204（b144 断面）漂了 4 批 | 改按行（`Row = namedtuple("idx path label doc value")`），行身份含**所在文档**（只写路径会把另一份文档的同一项算成它的账）；派生项管辖集合由行派生；自检的期望值取"未变异的同一批行"按行下标取，+1 变异只点名它自己那一行 |
| 24b link-audit 不抄数 | `docs/optimization/link-audit-…-1-tables.md` 抄着 `routes=426`，而基线早已是 427（b140 重生成后没人回写文档）；本批真值 68/441/357/134 | 文档改为**现行计数只由工具给**（`--gate` 的 PASS 行 + 落盘基线 `link-audit-baseline.json`），并写明为什么改成不抄；基线由 `--baseline` 同批重生成（⑩「换判据必须与重生成基线同批」） |
| 24c 录制链写端点触达 | `endpcov --gate` 报"新增未触达 5 条"（`POST /tool/recording`、`/import`、`/{id}/export`、`/replay`、`/steps`） | 先按实登记 `kind=other-suite` + 逐条点名 F158/F159 的具体判据编号与"本判据窗口还是 b140 断面"这一事实；**不靠登记赢下闸**（`coverageRegressions` 是纯集合差，登记不豁免增长）——本批补一轮浏览器执行，窗口覆盖 F158/F159 后这 5 条由服务端 `sys_oper_log` 实证并入并集，登记随之由 `--retire-stale` 真删（见 §8）。⚠ **这句的后半句本批收口时被证伪**：增量轮的退役通道只认**数据集自证的全量窗口**，对本批结构上打不中；处置不是放宽窗口，而是把这 5 条补进 deep 侧本来就该负责它的载体（M88 第七族），收口点移到 b150 ⇒ 全程见 §8.5 |
| 24d 操作日志允许表 | `POST /system/uploadConfig/test` 的新草稿形态判据会产生一条设计内失败写 | 登记一条带 `msg` 的期望失败（能带 `msg` 必须带，否则同端点任何 400 都被吞） |
| 24e 失败操作允许表（本批新造的 2 条设计内失败写） | b149 窗口内 `operlog` 打出"未登记 4"：3 条 `POST /tool/recording/import` 400（M88 第七族 + F158/F159 的整批拒绝反证）与 1 条 `POST /system/backup` 400（60 秒频率锁被 `action-inventory` 的真点击触发）——都是**下一轮全量必然落在窗口内**的形状，不登记等于把事实留给 b150 去签 | 两条逐条自足登记（表 84 → **86**）：无条件那条不挂锚点、`msgRe` 只锚那一段具体理由；条件那条挂 `producer` 锚点（本表第一处真实使用，此前该字段实测 0 条在册）。落盘时反斜杠被 heredoc 吃掉 ⇒ `#d+` 装载合法但永远打不中，**由"未命中必须点名"那条腿当场抓住**，按根改写法而不是放宽正则（全过程与推论见 §8.6） |
| 24f 测试数据清理盲区（录制回放任务行） | `testdata` 报出清理盲区：`task_type='replay' 的 `sys_task` 行由 F159 每轮 +1~2，而后端 `DELETE /tool/recording/{id}` 只级联 steps/runs、不含 `sys_task`，5 张业务表的清理步骤里也没有它 ⇒ 库里只增不减（实测 11 行） | 在 `residue-cleanup.mjs` 末尾补一条谓词 `recording_replay_task_e2e`（`task_type='replay' AND task_name LIKE '回放：e2e-%'`），**前缀与后端 `op_recording_replay.rs:240` 的 `回放：` 同源**；命名族变了由 `testdata` 重新报盲区，故不建第二把对账锁（㉘）。按根修后 `testdata` EXIT=0，全过程见 §8.3 |
| 25a 租户隔离登记 | 录制链首次进入 `--full` 采集面（基线停在 b145），报 4 条候选：R1 `steps_of`/`recount_steps`、R2 `execute_steps`/`settle_run`、R5 `sys_op_recording_step.(sql)`、R9 调用点 | 四条**逐条按类定性**（不缩判据）：步骤读写由父键 `recording_id` 收口（`detail()` 的 404 闸 + 逐行 `s.tenant_id` 谓词 + `delete_step` 的 `TenantId.eq(t)` 且 `removed == 0 ⇒ 404`）；两个写点是**主键范围更新**，唯一的插入在建好租户之后带 `tenant_id: Set(..)`；唯一索引 `(recording_id, seq)` 中的 `recording_id` 是父表全局主键（三方言迁移逐条核对），跨租户不可能碰撞 |
| 28 归属订正 | b146 台账把前端十余文件记成"另一条线"，b147/b148 各抄一次"并行窗口未提交改动" | b146 §8 追加「订正（b149）」一节：方法、逐档结果、以及**处置动作本身仍然对**（半成品不冻进仓库）但前提不成立；b147/b148 原文不抹改，由本文 §1 收口 |
| 31 基线里有**没有载体的数** | `current-baselines.json` 的 `gates.selftestCount` 停在 47（工具早已打 49）、`gates.batteryPassed` 停在 84（电池已是 91），而全仓对这两个键**零引用**——`docnum` 的 PATTERNS 不认、两份文档不抄、没有任何脚本读它。它们不会让任何门禁变红，只会让下一批把旧断面抄进文档（72(a) 的第三个断面：⑰ 管生成物字节、㉘ 管登记表理由、72(a) 管正文手抄条数，这里是**基线文件自己的悬空键**） | 两条同时做：① 删键（verify-then-delete：先全仓 grep 证明零消费者，再删）；② 把这件事做成锁——`unpinned_keys()` 摊平 JSON 叶子路径，每条必须**或在 PATTERNS 里被某个文档行消费、或在 `KEY_CARRIERS` 里带一句自足理由**（`source` / `generatedAt` 各有一句），并**排在内容比对之前**（⑨：先命名「基线自己坏了」，再谈数字对不对；否则报出来的漂移里混着几条永远过不了的项，人照着提示去改文档数字就是把事实签反）。自检多三条腿：真实 JSON 当前必须 0 条（否则这条下限会变成每轮噪声）、注入一个未在册键必须点名、而**已在册与例外键不得被顺带报出**（防它退化成「报所有键」的恒红）。**它第一次真跑就红在自己的输入上**——`docnumsynth` 当场报出那两条，正是本项要消灭的形状，处置是删键而不是给它们补一条文档现行行（那两个数一个有 DERIVED 同源、一个从未有载体） |
| 30 注释声称的登记没有载体 | `session_owner.rs` / `monitor_online_handler.rs` / `dashboard_service.rs` 三处写"按实登记 **N-146-B**"，而 b146 台账的 N-146-B 是 Phase 3 remap 列存在性——**同一编号被用作两件事**，代码声称的登记实际上不存在 | 三处注释改指本批新挂账项（§6 N-149-A），并把该残余按实登记；编号冲突这件事本身按 §6 N-149-B 挂着（现有 `nclaim` 判据的采集面是台账正文，不覆盖"代码注释引用的编号在台账里有同名但不同义"这一型） |

## 6. 按实登记的待处置项

| 编号 | 事项 | 为什么本批不做 |
| --- | --- | --- |
| N-149-A | 平台操作者（`tenant_id = 0`）在旧会话归属回查失败时仍按"平台"标签处理：对它不遮蔽任何可见行、不阻断任何动作，但**标签不精确**（改造前是"整表为空 ⇒ 全是 0"，改造后至少 `Failed` 有 WARN 与受影响条数） | 真实动作差异为零；改成"平台侧也拒绝"会让一次 Redis 抖动踢掉平台管理员的全部在线视图，属新增退化。原三处注释误写的 N-146-B 已改指本条 |
| N-149-B | 代码注释里"按实登记 N-xxx"这类**自述式引用**没有任何判据核对它指向的台账条目是否同义（本批靠人工回查抓到一处冲突） | 判它需要"编号 → 条目正文"的语义匹配，而台账条目的证据句是散文；先把冲突消掉并留本条，做成锁需要定义"同义"的尺，属另一个采集面 |
| N-149-C | `EncryptedString` 的 `From<EncryptedString>` / `try_from` 仍会在读侧构造"解不开"的值（返回字符串本身），真正的分档发生在 `unseal_recorded` 通道；**直接 `String::from(v)` 的调用点绕不开降级语义** | 现有形状锁只钉住"读通道四臂必须经分类器"，`From` 这一支若将来出现消费点需要另判；本批实测生产码没有把它当消费点的站点（不给自己造不存在的分支，⑯(c)） |
| N-149-D | `doc_dup_guard` 的已知盲区：第二份正文**每行都 <400 字符**且**文档首行没被复制**时不报 | 两条腿都是实测语料定的尺（158 份 0 处违反）；补第三条腿（连续 k 行相同）的 k=6 有 3 处合法重复、k=10 恰好 0 ⇒ 余量不足即每轮噪声，按 ⑯(c) 不写。将来若真出现该形状，正确动作是换判据（如段落指纹）而不是放宽阈值 |
| N-149-E | `md_surface` 依赖 git：没有 git 时 ③④⑤ 腿打 `SYNTH_SKIP` 并返回 0，面退化成 walk（含 gitignored）；而 `recovery_gap` 的 `RE_REPO_PATH` 只认六个目录前缀，夹具若换用别的目录名就不会被抓 | 前者是"环境缺位 ⇒ 第三种结局"（⑳/㊵），后者属相邻判据的既有采集面，扩它要动 `recovery_gap` 的口径与基线，与本批的"面单源"是两件事，不顺手改 |

## 7. 盘上变异证伪（五支腿，逐支只红自己那条）

证伪脚本：`_scratch/b149_fold_mut.py`。跑法 `python -u _scratch/b149_fold_mut.py --only=<腿>`；
`--only` 的解析排在基线之前，且选中集合**同时**决定基线与收口的域——否则一轮五小时的整跑
会被 Bash 工具的 10 分钟回收打断（本批真被打断过一次，见本节末"两次事故"）。

| 腿 | 改回去的缺陷形状 | 期望红集合（精确相等） | 实测 |
| --- | --- | --- | --- |
| E-B `encrypted_value` | 降级那一支摘掉首告：`sealed.unwrap_or_else(\|_e\| v.0)`，只留"无密钥"一支说话 | `{write_channel_body_is_wired_through_the_outcome_type}`，文案须含「seal 失败这一支必须首告」 | 红 1 ／ 文案命中=True ／ 还原逐字节一致=True |
| E-I `encrypted_value` | `UnsealOutcome::Null` 臂绕开读通道（返回类型与行为逐字相同，**只有形状锁看得见**） | `{read_channel_arms_all_route_through_the_outcome_type}`，须含「这一臂没走读通道」 | 红 1 ／ 文案命中=True ／ 还原逐字节一致=True |
| M-A `store_outcome` | 异步读壳绕过纯分类器：自己 `match store.get(key).await` 把 `Err` 折成 `CacheRead::Miss` | `{async_wrappers_go_through_the_classifiers}`，须含「绕过分类器」 | 红 1 ／ 文案命中=True ／ 还原逐字节一致=True |
| M-E `store_outcome` | `/metrics` 摘掉共享态结局族挂载（三态只剩日志） | `{metrics_endpoint_mounts_the_store_outcome_family}`，须点名 `store_outcome::render_prometheus` | 红 1 ／ 文案命中=True ／ 还原逐字节一致=True |
| F-A `fold_scan` | 生产码重新出现 `state.store.get(&cache_key).await.unwrap_or(None)`（读失败=未命中，正是本批收口的 HEAD 原形状） | `{production_code_has_no_unlisted_fold_shapes, the_files_this_batch_changed_are_in_the_face}` | 红 2 ／ 文案命中=True ／ 还原逐字节一致=True |

**F-A 的红集合为什么是 2 而不是 1**：第一版期望写的是 1 条，实测红 2。第二条
`the_files_this_batch_changed_are_in_the_face` 是**活性正控**（"本批改过的文件必须在采集面里"），
锚点撤掉接线时它**本来就该红**——把我的期望写窄不是"判据过严"，是我漏算了一条独立生效路径。
处置是**按实测改期望并写明理由**，不是放宽判据（⑥「反脆弱用例必须配一条期望成功的正控」的镜像：
正控在缺陷形状下必须一起红，否则它没在约束任何东西）。

**两次事故都记在这里，因为它们都是判据/通道的洞而不是产品的洞**：

1. **变异体编译不过**（M-A 首版 `E0277: the size for values of type `str` cannot be known`：
   我把 `CacheRead::Hit(&str)` 位写成了 `Hit("…")` 的所有权形状；F-A 首版 `E0425: cannot find
   value `store``：`sso_handler` 里根本没有局部 `store`，`SharedStore` 也没 import）。
   教训：**变异文本必须是一条能编译的缺陷**，否则红的是 rustc 而不是判据，"红在哪条锁"这条信息整个丢失。
   F-A 最终取的是 HEAD 里真实存在过的那一行（`state.store.get(&cache_key).await.unwrap_or(None)`）。
2. **10 分钟回收把变异轮截在收口段**：进程被外力 `TerminateProcess`，`finally` 里的还原随之不执行。
   本批的处置**不是**"再跑一次赌它不被回收"，而是两条：① `--only` 的解析移到基线之前，
   基线与收口的域由**选中集合**派生（五支腿只需三域的基线）；② 结论一律从日志正文取
   （`MUT_COUNT` / `MUT_FAIL` / 每支的 `红的=` 与 `还原逐字节一致=`），不采信启动器的退出码。
   ⚠ 附带一条自曝：为"防截断留脏"我在启动后拍了一份 `_scratch/b149_snap/` 字节快照，
   但拍的时刻正落在 E-B 的变异窗口内 ⇒ **快照里是缺陷形状**。收口时 `diff` 报
   `encrypted_value.rs 不一致`（34728 vs 34652），第一反应以为是还原失败，逐行看差异才发现
   反了：**当前工作树才是对的**（`warn_once_seal(outcome, &e.to_string())` 在位），
   快照是脏的。真正的逐字节凭证是 harness 自己在变异前读的 `originals[rel]` + 它打印的
   `还原逐字节一致=True` + 该域收口红 0，外加一次独立 grep（四份生产文件里 `.await.unwrap_or(None)`
   的全部命中都在 `fold_scan.rs` 的模块文档与 `r#"…"#` 夹具里，生产视图 0 处）。
   **纪律**：任何"事后对照用"的快照必须在**动作之前**拍，且要么由被对照方自己给（harness 内存里的
   originals），要么校验它不含缺陷标记——按时刻猜"应该是干净的"就是㉔「参考集合含被审对象自己」的又一形态。

**六域收口**（还原后重跑）：`common::encrypted_value` 14 / `common::fold_scan` 13 /
`common::store_outcome` 15 / `middleware::oper_log` 36 / `service::sys_flow_service` 14 /
`shared_store::redis_store` 4 —— 全部 **红 0**，`MUT_COUNT=24 MUT_FAIL=0`，`MUT_EXIT=0`
（日志 `/tmp/b149_fold_mut3.log`）。

## 8. 门禁实跑（增量档）与读数

> **档位声明**：本批是**增量轮**（下一次全量轮 = b150）。按《测试门禁全景》前言的轮次节奏，
> 跑的是 ① 本批变化的判据链路、② 影响面（公共件 `fold_scan` / `store_outcome` /
> `encrypted_value` / `session_owner` / `build-freshness` / 门禁脚本本体）、③ 收口必跑的静态与数据面。
> 不跑的部分逐条写明**为什么不受本批影响**，不以"上次是绿的"代替理由。

### 8.1 后端（最终字节）

| 门禁 | 读数 |
| --- | --- |
| `cargo fmt --all -- --check` | EXIT=0 |
| `cargo clippy -j 4 --all-targets -- -D warnings` | EXIT=0 |
| `cargo build` | EXIT=0 |
| `docgate`（`RUSTDOCFLAGS="-D warnings" cargo doc`） | **首跑 EXIT=101**，红在 `common/store_outcome.rs` 第 6 行把公有项写成 `[`SharedStore::get`](crate::shared_store::SharedStore::get)` —— 目标已在链接文本里 ⇒ `redundant_explicit_links`；按 b70 的纪律改成完整路径链接（**不是**放开 lint、**不是**删注释）后 EXIT=0。这是"新写的注释也要自己先跑一遍"在文档面上的**第三个断面**（前两个：b145 §3.5 的用例夹具、b145 的 docgate 首跑） |
| `cargo test -j 4 --lib` | **2128 passed / 0 failed / 1 ignored**；相对 b148 的 2078 **+50 / 消失 0**，逐名闭合见 §2–§4 各条目的判据小节 |
| `-p governance` / `-p migration` | 24 / 12，同轮独立 EXIT=0 |

### 8.2 前端与产物

- `vitest` 全量 **241 文件 / 2253 例** EXIT=0；`vue-tsc --noEmit`、全量 `eslint .`、改动文件
  `prettier --check` 均 EXIT=0。**本批前端零新增单测**——+17 例相对 b147 的 2244 全部来自
  并行窗口（b148 已按实测把这条归属说清，本批沿用不再重复记账）。
- 产物：`npm run build:embedded` → `stepby-axum/frontend-dist/`（入口 `index-CPGMeY-g.js` /
  **162,183 字节**、1028 文件、`.map` **0** 个）。`:8080` 由本轮 exe 承载，四个浏览器入口的段首预检
  各自独立读到**同一枚**入口并打「新鲜且与服务一致」——这是"跑批测的是哪一份码"的可事后引用证据（㉕/㊲）。
- `perf-budget` **10/10**：首屏 433.4/480 KB(gzip)、CSS 35/40、单 chunk 258.4/300、
  全部 JS 1891.9/1950，两枚哨兵（设计器图标全集、布局树）各 0。

### 8.3 非重型门禁 60 把：`PASS 59 / FAIL 1 / UNRUN 0`，那 1 条按根修后转绿

一把 `run-gates.py --only=…`（46s）跑完静态面 + 数据面 + 各脚本自检，红的只有 `testdata`：

> ✘ 清理盲区 2 个命名族：`sys_task.task_name` 族 `回放：e2e-脚本-N`、`回放：e2e-import-N`（样本 pk=1 / 3）

**逐条回库定性**（不是"再放宽一格"）：这两族是 **b146 立的录制链在本批第一次被浏览器跑起来**才现形的——
回放会在 `sys_task` 落一行（`task_type='replay'`，名字由生产码
`op_recording_replay.rs:240` 的 `format!("回放：{}", recording.name)` 生成），而 F158/F159 的收尾只删
**录制本体**：后端 `DELETE /tool/recording/{id}` 级联清了 `steps` 与 `runs`（库里实测两表各 **0** 行），
但任务行不属于录制聚合、也没有任何表引用它 ⇒ **每跑一轮 +2**，本轮实测该族已累积 **11 行**
（`SELECT COUNT(*) … WHERE task_type='replay' AND task_name LIKE '回放：e2e-%'`）。
落法是**补清理谓词而不是补豁免**：`stepby-vue/tests/e2e/residue-cleanup.mjs` 新增
`recording_replay_task_e2e`（`task_type='replay'` **且** `task_name LIKE '回放：e2e-%'` 两条同时成立——
只按前缀会连坐真实录制的回放任务，只按 `e2e` 会误伤同名业务任务行）。清理器**自己跑过一遍**才算落地：
`_scratch/b149_residue_run.mjs`（库路径由**脚本位置**反推仓根，不接受 cwd 侥幸，⑯(b)）实测逐条非零
`recording_replay_task_e2e=11`，删除后该族 **0 行**；复跑 `testdata` ⇒ **清理盲区全部覆盖 / 数据终态全 0 / EXIT=0**。
前缀字面量来自生产码，若它将来改了，这条静默失效 ⇒ `testdata` 会把它**重新报成盲区**而不是放行，
所以不再额外造"前缀对账"的第二把锁（㉘：同一句话写两遍就有两个严格度）。

其余 59 把本轮全绿，含本批新写的 `entrygluesynth` / `entryglue`、改动过的
`docnum`（87 把与两条基线行逐项一致）、`freshsynth`（29 组双向，含 b145 那条第四腿）、
`prodsynth` / `hygsynth` / `ifletsynth` / `hygqualified`（`fold_scan` 并轨后的采集面与豁免活性）、
`tenant --full --gate`（**544** 文件 / 候选 8 / 差集 0，结论未变报告不重写）、
`cfgparity` / `cfgparitygate` / `cfgstruct*`（`auto` 档转正后配置面仍零漂移）、
`helmvaluessynth` / `helmvalues`（§4 新加的 V「值不在档」判据在册且真实命中）、
`dialect` / `pgscan` / `tzaudit` / `dbstate` / `seedsynth` / `dangsynth` / `dangaudit`（0 枚新增）/
`linkaudit` / `recover` / `assertscan`（`--strict --baseline` 0 处）/ `flagdisc` / `nclaim` / `pcdisc` /
`mdtable` / `heading` / `eolcheck` / `sensit` / `placeholderbg` / `viewreach` / `tsexport` /
`preflightsynth`（§发布面那条重写后的派生自检）等。

### 8.4 浏览器面

- `actgate` **EXIT=0**：**56 页 / 407 动作 / 覆盖 100% / 点击证据 344（84.5%）/ backlog 44→40 /
  stateLocked 22→23 / 行内动作面 100%（分母固定 59，本轮该面 60）/ 56:56 页落定**
  （最慢 `/monitor/server` 3355ms，通道=请求静默 56、时间兜底 0）。
  逐页 **5 处**差异全部归因清楚：`/monitor/task` 动作 6→9（该页本轮有 9 行**回放任务**——正是 §8.3 那 10 行，
  行内动作只在有数据行时存在于 DOM，㉗ 讲的就是这个面），其余 4 页（`/system/file` `/system/notice`
  `/system/role` `/system/user`）动作数与覆盖数逐页**不变**、只有"点击证据 +1"。
  **承诺面 `rowPerRoute.t` Σt=59 一字未动** ⇒ 换的是事实面不是尺（㉗/㊴③）。
  ⚠ 给下一批留话：本批已把这族任务行纳入清理，b150 那轮 `/monitor/task` 若无本轮新造的行，
  动作数会回到 6——那**不是**退步（棘轮分母仍是基线的 59），照 ㉗ 的分因读法它属于"本轮数据行没了"。
  `stateLocked` 22→23 的 +1 同样来自 `/monitor/task` 新增的行内动作，不是新页面状态锁。
- `main` **222 / 222 / ❌0 / 0 SKIP**（18 功能 + F0，逐功能求和闭合；`/tmp/b149_main.log`）。
- `deep` 定点 **9 模块 = 362✅ / ❌0 / 2 SKIP / `.exit`=0 / 414.7s**（`tests/e2e/_logs/b149_deep9.log`，
  脱离启动器跑，窗口由数据集自证 `2026-11-01 18:47:56.038 → 18:54:55.598Z`；
  `full=false / modulesPlanned=modulesAttempted=9 / totalVerdictRows=364` ⇒ 轮内自洽 `364 = 362 + 2 + 0`，
  逐模块求和 `86+55+13+6+15+95+71+11+10 = 362` 与工具自打的汇总行同源互证；㉘"用例数只能由 runner 给"）。
  段首预检读入口 `index-CPGMeY-g.js` / 162183 字节 — **新鲜且与服务一致**（与 `main` / `a11y` / `actgate` 同一枚产物）。
  两条 SKIP 逐条对因：M1「任务进度: 进度条」（表格无数据行）、M31「文件下载」（无文件可下载），
  均属 b103/b127 起既有的数据/前置族，**不是本轮新形状**。
  失败请求 2 条逐条为设计内负路径（M31 `POST /system/file/upload` ⇒ 400「无法识别的图片格式」、
  M87 `POST /tool/http-debug/execute` ⇒ 400「禁止访问保留域名后缀 localhost」——后者正是 §b145 那次
  "入参校验排在占闸之前"在真机上的可见形态）；部分失败响应 0、点击落地失败 **0 条 / 未救回 0 / 形状 0 类**、
  被吞掉的异常 **0 种**、`envNetworkAbort=0`；后端日志窗口内 ERROR/WARN **3 型**（webhook 重试未成功 /
  权限拒绝 / S3 请求失败）全部既有登记在册；残留自清理 **103 行**（`shared_kv_expired=95` 为最大族，逐条非零）。
  ⚠ **M88 的 71 有两个断面要分开记账**（条目 72(a) 的同一条纪律——条数只能由判定行给，且 delta 要逐名归因）：
  `63`（b141/b144/b145 三把日志逐名相同）→ `64`（本批首跑 `/tmp/b149_deep.log`，多出的那一条是
  `上传配置: 草稿 endpoint 被真实消费（拒绝理由点名 endpoint，不是回落测已存配置）`，
  `git log -S` 在整仓**查不到**该串 ⇒ 它来自 b146 那批**未落库**的前端改动，正是任务 #28 要随本批提交的悬挂文件，
  不是本批新增）→ `71`（本批第七族 +7，`/tmp/b149_deep88_new.log` 首跑 7/7）。
  本批 deep 未跑全量轮 ⇒ `consolexempt` / `clickfail` / `storm` 等依赖全量断面的判据按 ㊱ 记 UNRUN，
  断面仍属 b140，收口动作排在 b150。
- `a11y` 受影响 **8 路由 × 10 = 80 检查 / 0 FAIL**；其中第一把的那条 `EXIT=1` 是**我手抄错了路由**
  （`/monitor/operlog` 是 API 前缀，真实 UI 路径 `/system/log/operlog`），按 `route-list.mjs` 重跑即 10/10——
  记入本文条目 72(b)。全站 56 路由断面仍属 b140（560/0），排在 b150。

### 8.5 `endpcov`：5 条录制链写端点——§5 那行 24c 的承诺本轮**没有**兑现，按根修了另一条路

§5 表行 24c 当时写的是"本批补一轮浏览器执行，窗口覆盖 F158/F159 后这 5 条由服务端 `sys_oper_log`
实证并入并集，登记随之由 `--retire-stale` 真删（见 §8）"。**前半句成立、后半句不成立**，逐条说清：

1. **事实侧（成立）**：本批 `sys_oper_log` 在 `2026-11-01 18:03–18:47Z` 窗口内对
   `POST /tool/recording`、`POST /tool/recording/import`、`POST /tool/recording/{id}/export`、
   `POST /tool/recording/{id}/replay`、`POST /tool/recording/{id}/steps` **五类全部留有写痕**
   （按 `DISTINCT (request_method, oper_url)` 逐条可查，含成功与 400 反证两支）。
2. **通道侧（不成立）**：`--retire-stale` 与 `--update-baseline` 要求窗口**由数据集自证**且与基线可比
   （`assertFreshBaseline` / `windowFromDataset`，b82 那条"旗标的前提变量必须在旗标自己那条路径上算出来"
   的同一族）。本批是增量轮，数据集自证的是 **b140 那一段**，本批的写痕落在另一段 ⇒ 退役通道对本批
   **结构上打不中**。用显式 `--since/--until` 把它绕过 = 换判据（⑩），不做。
3. **那么红是不是噪声？**不是，而且**登记也赢不了它**（这点 §5 已写明）。真正的问题是：这 5 条
   端点只被 **main.mjs** 打，而 `endpcov` 的窗口取自 **deep 数据集** ⇒ 它们在 deep 窗口的并集里
   **永远不会出现**。这不是"下一轮再补"的欠账，是**采集面与承诺面对不上**的结构性缺口。
4. **修法（按根、不放宽）**：把这 5 条端点补进**deep 侧本来就该负责它的载体**——
   `testModule88`「写端点补漏」（b79 R-33 立的正是"deep 窗口内的写端点补漏"这一族），
   本批新增**第七族：操作录制链**，7 条判据（新建 → 两步追加 → 预检不联网且不建运行行 →
   导出完整快照 → 导出件回灌 → 非法方法整批 400 且零残留 → 删除后详情 404），
   模块由 64 → **71** 条（64 这个断面从哪来的，见 §8.4 那条 M88 归因）；
   首跑 **7/7 ✅**（`/tmp/b149_deep88_new.log`，逐条带 `code`/`seq`/`preview`
   读数）。全程走 `dryRun` ⇒ **不产生** `sys_task` 行，与 §8.3 的清理谓词互不依赖。
5. **收口点因此移到 b150**：全量轮的 deep 窗口会包含 M88 第七族 ⇒ 那 5 条由**同一把尺的断面**证明打过
   ⇒ `--retire-stale` 真删登记、`--update-baseline` 同批重生成基线（111 → 106）。本批把"该做的动作"
   做完了，剩下的是**它必须发生在一个全量轮里**——这正是每十轮一次全量的理由，不是把判据放宽的借口。

顺带一条按实登记（**N-149-D**）：`--gate` 用**显式窄窗口**跑时对"本轮没打但登记表里在册"的端点会报
"没登记理由 12 条"——那 12 条是**deep 全量轮天天在打**的端点（`/system/msg/log/{logIds}`、
`/system/tenant/menu*`、`/system/backup/self-export`、`/system/flow/demo*`、`/system/ipLocation/update`、
`/system/msg/send`、`/system/user/importData`、`PUT /system/user/profile/updatePwd`），
照提示去补登记就是把事实签成与判据一致（⑨）。**窄窗口只可用于"某条到底打过没有"的单点取证，
不可用于 `--gate`**；本批据此只做了单点取证（第 1 条），没有动登记表。

### 8.6 两把日志判据：按 ㊱ 诚实 UNRUN，但宽窗取证抓出两条"本批新造的设计内失败写"

浏览器轮全部停止后（deep 收尾 18:54:55Z）跑这两把，窗口起点取本批后端启动后的
`2026-11-01 18:03:00Z`、终点 `18:58:00Z`（早于读数时刻 19:00Z，且盖住 main / deep / a11y / actgate 四轮）：

- `backendlog` **EXIT=2（UNRUN）**：窗口内 **843** 条（INFO 819 / WARN 21 / ERROR 3；全文件 4741、
  窗口外 3898 条不参与判定）/ 扫描 **24** / 已登记 **24** / **未登记 0** / **非 tracing 行 0** /
  允许表未命中 8（按口径闸**跳过清单**，不作撤销依据）/ 条件型未触发但生产者仍在 6 / **整机停顿 0**。
  文案走 b134 的 `partialRunDetail` 分支并**正确自证本轮流量**：`incremental 自证：9 个模块 /
  18:47:56Z → 18:54:55Z`——这一次"9 个模块"就是真的（本批只调用了一次 `--module`，且用了逗号形态；
  b144 记的那句"自证字段只反映最后一次调用"在这一轮不再是误差，但纪律不变）。
- `operlog` **EXIT=2（UNRUN）**：同窗口 **368** 条操作 / 失败 **61** / 已登记 57 / **未登记 4** /
  未命中 58（跳过）/ 条件型未触发 0。UNRUN 的读法不变（增量轮无全量断面），但**汇总行仍然把
  "未登记 4"打了出来**，所以这 4 条必须逐条定性——它们是**本批新造的、b150 全量轮必然在窗口内出现的**
  设计内失败写，不登记就是让下一批替我把它签成缺陷。
- **宽窗取证（㊱ 自己给的动作通道：「把窗口给成覆盖最近一次全量轮的范围」）**：
  `--since=2026-10-31T07:42:00Z --until=2026-11-01T18:58:00Z` ⇒ 口径闸放行、清单打印出来，
  逐条数到 14 条未登记；其中落在我本批窗口内的是 4 条，另 10 条是 b140 断面之后、
  本轮窗口之前的**历史取证行**（`POST /system/dict/type` ×4 的"请求参数解析失败"、
  `POST /system/file/upload` ×2 的响应体已脱敏、`POST /tool/recording/import` ×4 的 12:53–13:26 段）。
  历史行**不登记**：登记一条"这个形状可能来自某个一次性探针"就是 ⑯(c) 立的"给不可能的分支编理由"，
  而 b150 的窗口里没有它们。
- **两条按根登记**（`tests/e2e/oper-log-allowlist.json` 84 → **86** 条，逐条自足、禁指代、能带 `msg` 必须带）：
  1. `POST ^/tool/recording/import$ / ^HTTP 400$ / ^这一步不合法 #\d+: 不支持的 HTTP 方法$`
     ——无条件型（M88 第七族 + F158/F159 每轮都打），不挂 `producer`；`msgRe` 只锚那一段具体理由，
     写宽了就把该端点任何 400 都算成设计内。
  2. `POST ^/system/backup$ / ^HTTP 400$ / ^备份操作过于频繁，请稍后再试$`
     ——**条件型**：`sys_backup_handler.rs:96` 以 `backup:create:{user_id}` 走 `set_nx_ex`、TTL 60s，
     抢不到 ⇒ 400（AGENTS C.10）；`action-inventory` 每轮在 `/monitor/backup` 真点「新建备份」，
     同轮 60 秒内更早的套件已创建过一次时这一条才会出现。因此**挂生产者锚点**
     （`producer: {file: stepby-axum/src/handler/sys_backup_handler.rs, contains: error.backup.too_frequent}`），
     "本轮没出现"不算作废证据——这是 b87 给条件型豁免立的锚点机制在**本仓第一处真实使用**
     （此前该表 `producer` 字段实测 0 条在册）。
- **第一条登记差点以坏形状落盘，而闸自己把它抓回来了**（值得单独记，因为它证的是登记通道的有效性）：
  我用 heredoc 写 JSON 时 `#\d+` 的反斜杠被吃掉 ⇒ 落盘是 `#d+`，`new RegExp('#d+')` **合法**、
  装载不抛、`why` 也自足，但对任何真实 `json_result.msg` **结构上永远打不中**。复跑宽窗后
  `未登记 14 → 13`（只少了备份那条）、`未命中 24 → 25`（多出来的正是我刚写的那条）——
  是"逐条自足 + 未命中必须点名"这张表的**未命中腿**抓住了它，而不是靠人眼。
  修法按根：改写法（用 `String.fromCharCode(92)` 拼出反斜杠）而不是放宽 `msgRe`；
  修后 `未登记 6 / 未命中 24`，且 6 条逐条定性为"历史行、不在本批窗口"。
  推论一句：**登记一条豁免时，必须同批复跑一次并确认它"命中"**——装载校验只保证形状，
  不保证它对得上事实（㉜(a) 那两条"永远匹配不到的豁免与天天在用的在源码里逐字节同形"，
  这一次是同形在**登记侧**发生）。

- **这条登记又抓出了自检自己的一枚根错**（`operlogsynth` 首跑 EXIT=1，49 → 修后 **49 条双向**）：
  真实表锚点的正控写的是 `makeProducerLive(HERE)`（`tests/e2e` 根），而生产路径
  `classify` 用的是 `PRODUCER_LIVE = makeProducerLive(REPO)`（根仓）⇒ 我这枚锚点被拼到
  `tests/e2e` 这个根底下去找 `stepby-axum` 里的文件，读出来是 ENOENT（原句在这里写过一条带反斜杠的
  拼接结果，被 heredoc 吃掉转义后塌成了一条既不是 A 也不是 B 的路径串——本批 b150 复核时发现并按散文重写）。
  **红得对，但红错了对象**：
  锚点在生产路径上是好的，坏的是自检把夹具的根喂给了真实表的正控（⑨ 的又一形态——错误提示把人
  支使去改锚点，而该改的是那句 `makeProducerLive(HERE)`）。处置不是把锚点路径写成
  `../../stepby-axum/…` 去迎合夹具根（那是把两条通道焊死），而是：正控改用与生产同源的
  `PRODUCER_LIVE`，并**新增一条反向对照**——"同一批锚点换成夹具根解析，至少有一条必须读不到"，
  把"解析根是承重的"这件事签进自检。此前这张表 `producer` 实测 0 条在册，所以这条通道从未被
  真实数据走过（"机制在册但没被消费"与"写了没接线"是同一件事的两个方向）。
- 复跑受影响面 26 把（文档族 `docnum(synth)` / `mdtable` / `heading(synth)` /
  `entryglue(synth)` / `nclaim(synth)` / `recover` / `pcdisc(synth)` +
  判据族 `flagdisc(synth)` / `assertscan` / `eol(synth)` / `freshsynth`（29 组）/
  `clicksynth`（34 条）/ `consolesynth` / `endpcovsynth`（67 条）/ `stormsynth`（20 组）/
  `operlogsynth`（49 条）/ `backendlogsynth`（101 条）/ `viewsynth` / `dangsynth`）
  ⇒ **PASS 26 / FAIL 0 / UNRUN 0**（`/tmp/b149_impact_gates2.log`，15s）。

## 9. 文档族：一次自己造出来的事故，逼出两条判据 + 一份采集面单源

本节全部数字都是**盘上实测**，且每条结论都能用本节给出的命令复跑。前八节收口时我在
`run-gates.py`、`AGENTS.md`、`ci.yml`、`doc_dup_guard.py` 四处写下过一句**没有实测支撑的话**
（"当时在跑的 26 把文档/判据门禁全部照常绿"）。那句话是被推断写成的结论——本节 §9.1 把它
换成逐把测量的读数，四处文档同步订正。**教训先说结论**：一句"某某门禁当时是绿的"和一句
"某某门禁当时看不见这件事"是两种断言，后者需要跑一遍才能说；写进常驻文档的断言，下一批
会当成事实引用（前言 ⑬"锁的输入必须实测"在**文档产出侧**的断面）。

### 9.1 既有文档族对"整篇被复制"的可见性（逐把实测）

样本用与事故**同一机制**重建：`git show HEAD:AGENTS.md` 取原始 974 行，
在 node 里用 `text.replace(锚点, 新文本)` 且新文本**以 `` $` `` 开头**（= "匹配点之前的整段原文"），
产出 1088 行的忠实损坏样本。第一次我把 `` $` `` 放在替换串**中间**，副本首行与正文粘成一行
⇒ `doc_dup_guard` 返回空集，差点据此写下"新锁也看不见"——**样本不忠实会让负结论变成假负结论**，
与 ⑥"反脆弱必须配正控"是同一件事的另一头。

| 判据 | 真实取数函数在损坏样本上的读数 | 定性 |
| --- | --- | --- |
| `md_table_guard` | **0 处** | 它只比同一张表内的列数，复制不改变列数 ⇒ 结构性看不见 |
| `doc_heading_guard` | **0 处**，且 `any_headings(损坏样本) == 0` | `AGENTS.md` 本来就没有 `§x.y` 式编号标题 ⇒ 这条判据在这个文件上**永远打不中**（㉜(a)：与天天在用的判据在报告里逐字节同形） |
| `doc_entry_glue_scan` | 只报样本**自带**的既有粘连 | 报的不是"文档被复制"这个事实 |
| `doc_baseline_check`（`docnum`） | **不是绿，是红在错方向**：抽到 `门禁电池=85`、`后端 lib=2078` | 它按 `re.search` 取**第一个**现行行，损坏样本里第一份是被复制进来的**旧断面**；提示语读起来像"文档忘了刷新"，照做就是把上一批的断面签回现行行（前言 ⑨ 在文档族上的断面） |

所以这张新锁必须排在 `docnum` **之前**：先命名"文档有第二份开头"，再谈数字对不对。

### 9.2 `doc_dup_guard`（`dupsynth` / `dupdoc`）

两腿，方向都是"重复即红"：D1 首个非空行全文必须恰好 1 次；D2 长度 ≥400 字符的行重复即红。
忠实样本复验读数：**D1 报"首行出现 2 次"，D2 报 13 条**（718 / 503 / 465 等长行重复 3 次）；
原始事故那枚 3896 行的文件同判红。真实语料 **158 份 .md / 红文件 0**，`--selftest` **9 条双向**。

两条**负结论**按实登记（不做，并写明为什么不做）：

- 不加第三条腿"连续 k 行完全相同"：实测同一语料 k=6 有 **3 处合法**重复
  （`docs/optimization/mode-matrix-2026-10-05.md` 的对照表段落），k=10 才恰为 0 ⇒ 余量不足即每轮噪声，
  按 ⑯(c) 不写成判据。方向是"少一条腿"，不是"放宽阈值"。
- 不给 `docnum` 加"每条 pattern 必须恰好匹配 1 次"这条腿（它本会顺带治好 §9.1 那个误指向）：
  实测 18 条现行行抽取里有 **1 条合法命中 12 次**——`e2e 主套件断言数` 的同一单元格正文里带着
  历次断面链 ⇒ 加它等于每轮必红，结局是被人去放宽，比不加更坏。**"重复"这一维的归属由
  `doc_dup_guard` 单一承担**。

已知局限（也写进脚本 docstring）：**每行都 <400 字符、且文档首行没被复制的第二份正文**
不在这一把尺的视野里（→ §6 N-149-D）。

### 9.3 `md_surface`：三把文档判据的采集面收成一份（`mdsurfsynth` / `mdsurfface`）

立项是"同一件事写了两遍"：`md_table_guard.default_targets` 是**枚举**清单（实测 **127** 份），
`doc_entry_glue_scan` 另写一份 `os.walk` + 目录名黑名单（**161** 份）。两把判据对
"哪些 Markdown 该被判"各有一份答案，而**枚举清单结构性看不见嵌套仓**
（`stepby-axum` / `stepby-vue` 是 root 仓的 submodule）。

并源后的口径是**"会被提交的 .md"**，实测对账：

| 集合 | 份数 | 说明 |
| --- | --- | --- |
| 旧枚举面 | 127 | 仓根 6 份 + `docs/optimization/*.md` |
| 旧 walk 面 | 161 | 含 gitignored 的取证残渣 |
| **新派生面** | **158** | = 枚举面 **+31**（24 份嵌套仓文档 + 7 份仓根/`deploy`/`docs` 子目录文档）；= walk 面 **−3**（两枚 `_tmp_*` 探针残渣 + `stepby-vue/tests/e2e/reports/action-inventory.md` 这类生成报告） |

两个方向各自的缺陷都是真的，且**都由第一次真跑暴露，不是想出来的**：

- **太窄**：扩面当天 `mdtable` 报出 `stepby-axum/docs/service-spec.md:62` —— 单元格里未转义的竖线
  把 2 列表格撑成 4 列。它从来不在枚举清单里，所以此前没有任何判据看过它一眼。按根修文档
  （`\|txn\|`），未放宽表格守卫。
- **太宽**：本批 `entryglue --gate` 一度 RC=1，红在 `_scratch/b149_dup_probe/AGENTS.orig.md:933`
  ——那是**上一批的字节、永远不会被提交**。取证件把判定面污染成噪声，正是 ⑯(c)
  "前置条件不成立的判据是每轮产出噪声的负资产"。所以面只收"会被提交的"。

两条实现细节各有反直觉处，均由盘上实测给出：

1. `git check-ignore --stdin -z` 的**输入也必须 NUL 分隔**。传换行分隔清单 ⇒ rc=1、
   一条都没判成忽略，`_tmp_s1.md` 因此泄漏进面。
2. **submodule 路径向父仓问会被拒绝**：rc=128 `Pathspec ... is in submodule` ⇒ 必须按所属仓分组问
   （`repos_under`）。⚠ 我第一次把那枚 128 读成"嵌套仓没被判忽略"，并据此在文档里写下过一句
   **错的"实测"**——这是前言 ㊱"取证命令的退出码也是证据"的又一形态：**判据自己的输入通道坏了时，
   报错的形态看起来像产品结论**。订正后写下的才是上表那组数。

`md_surface` 第一次真跑连爆 5 个自己的洞（`MIN_FILES` 崩掉临时夹具 ⇒ `min_files=0` 形参把夹具下限交回
消费者；异常走 stderr 未切码页；`check-ignore` 输入分隔；submodule rc=128；
腿⑥在"非 git 目录"下**红着通过**——抛的是 git 异常而不是下限，于是夹具补 `git init` 并断
`"下限" in str(exc)`，另加一条正面判据把"有效目录但不是仓"签成必抛）。

**"单源"这件事自己也有判据**：`mdsurfface` 逐文件对账三把消费者**实际取到**的集合
（注释里写"同源"不算，前言 ⑮）。差异比对抽成 `face_diff()`，由真判据与反脆弱腿**共用**——
第一版反脆弱自己现算集合差，于是删掉真判据那句比较循环它也照样绿（**反脆弱腿不承重**，⑥ 的同族）。
两条盘上变异各自只红自己那条：

| 变异 | 形状 | 期望红 | 实测 |
| --- | --- | --- | --- |
| M1 | `face_diff` 恒返空表 | 反脆弱腿 1 条 | RC=1，红 1，真判据保持绿 |
| M2 | 某消费者面 `[:-3]`（少 3 份） | 真判据 2 条 | RC=1，红 2，反脆弱腿保持绿 |

还原 `diff -q` 逐字节一致。`--selftest` **14 条双向**，含差异法活性（同一文件从被忽略区挪到跟踪区
必须**立刻**进面且面 +1）、"`node_modules` 取消忽略规则后仍不进面"（名字黑名单独立于 git，
两条通道互不顶班）、下限必须抛且必须抛在"下限"上。

### 9.4 新判据污染相邻判据：`recover` 当场抓回 3 条未定性悬挂

`md_surface` / `doc_entry_glue_scan` 的合成夹具把假文档路径写成"目录名 + 斜杠 + 文件名"的**字面串**
（`docs` 目录下的 `real.md` 与 `moved.md`，以及 `scripts` 目录下的 `x.py`），被 `recovery_gap.py`
的 `RE_REPO_PATH` 采集成"仓库路径引用" ⇒ `recover` RC=1，**未定性 3 条**。这是 b89 那条
"合成夹具的脚本名不得带目录前缀"的**第二断面**（那次是 `scripts/` 前缀 + 假 `.py`，这次是 `docs/`
前缀 + 假 `.md`），而更值得记的是**第四处**：我为了写这条纪律而留下的注释——`_j()` 的 docstring 里
举例外，又把那条纪律的错误形状**完整拼了出来**，于是"解释规则的文本自己触犯了规则"。
处置与前两批一致：**改写法**（`_j("docs", "real.md")` 在运行时拼接、注释与本文都用散文描述形状，
本节因此不含任何字面假路径）而不是登记豁免——登记等于承认"判据源码里可以写假路径"，
而这条判据的价值恰恰是"文档里的路径都得真存在"（㉘）。
修后 `recover` **RC=0，未定性 0 / 已定性 35**。

**同一批里这条纪律第二次咬到我本人**：写完本节复跑静态面，`recover` **又**红 3 条，红点就是
本节第一次落地的 §9.4 正文——描述"不要把假路径写成字面串"的那三行，本身就是三行字面假路径
（第一次是 `AGENTS.md` 里那句"未转义的竖线"把自己的单元格撑破，由 `mdtable` 抓回）。两句合起来是
同一条更一般的纪律：**写"什么样的形状是坏的"时，那段文字自己就是被判的对象**；所以描述缺陷形状
的句子必须与代码同标准过一遍门禁，而不是写完就当真。

推论一句并写进 `AGENTS.md`：**凡新写判据，必须把相邻判据复跑一遍**——本批若不是 `recover`
常驻在电池里，这三条会留到下一批才发现。

### 9.5 接线与现行值

- `run-gates.py`：`GATES` 85（b148 断面）→ 本批三组共 **+6** ⇒ **`--count` = 91**
  （`entrygluesynth`/`entryglue`、`dupsynth`/`dupdoc`、`mdsurfsynth`/`mdsurfface`；自检与本体两条都在册，㊳）。
  §8 那几处读数写的是 87 / 89 的**同批断面**（本节落地之前的那一把），不互相覆盖，也不参与对账。
- `.github/workflows/ci.yml`：新增 `markdown surface selftest`（`--selftest`）与
  `markdown surface single source`（`--consistency`）两步，并把 `document duplication` 上方那段
  未证实的注释换成 §9.1 的实测四条。
- `AGENTS.md` 门禁表现行行与 `TESTING.md`「门禁电池现 **91** 把」同步刷新；
  `docnum` 的派生项由 `run-gates.py --count` 现打，复跑两侧同数 ⇒ `docnumsynth` + `docnum` **EXIT=0**
  （18 项 + 派生 1 组覆盖 2 个文档行）。
- 受影响静态面复跑（含本节新写的两个脚本）：`mdtable` / `dupsynth` / `dupdoc` / `entrygluesynth` /
  `entryglue` / `mdsurfsynth` / `mdsurfface` / `docnumsynth` / `docnum` / `heading(synth)` /
  `nclaim(synth)` / `pcdisc` / `flagdisc` / `eol(synth)` / `recover` / `assertscan` / `linkaudit`
  ⇒ **PASS 20 / FAIL 0 / UNRUN 0**（`/tmp/b149_static3.log`，`--count` 的 91 把里这 20 把覆盖本批全部改动面）。
  这一族的**前两把都是 FAIL 1**：第一把红在 `mdtable`（`AGENTS.md` 里那句"未转义的竖线"自己把单元格撑破）
  与 `recover`（夹具的 3 条字面假路径）；第二把红在 `recover`，而红点是**我刚写下的 §9.4 正文本身**
  （§9.4 末尾按实记下这一条）。三次都是**改写法**，未放宽任何判据、未新增任何豁免条目。
  **门禁在写文档的当下就生效了两次，这是它该有的样子。**

### 9.6 本节交付的判据家谱（谁管哪一维，互不顶班）

| 判据 | 管的维度 | 抓不到的形状（按实登记） |
| --- | --- | --- |
| `md_surface` | 哪些 Markdown 该被判（采集面单源） | 非 `docs`/`scripts`/… 前缀的字面假路径不进 `recover` 的采集（→ N-149-E） |
| `md_table_guard` | 表内列数与单元格内字面竖线 | 跨表的结构性问题 |
| `doc_entry_glue_scan` | 条目标题必须独占一行 | 行首条目头之外的粘连语义 |
| `doc_dup_guard` | 同一文档有第二份开头 / 整行级粘贴块 | 每行 <400 字符且首行未被复制的第二份正文（→ N-149-D） |
| `doc_heading_guard` | `§编号` 在**同一文档内**唯一 | 本来就没有编号标题的文件（结构性打不中） |
| `doc_baseline_check` | 现行行数字 ↔ 基线对账 | "同一事实被复制成两份现行行"（上一行归 `dup` 管） |
| `nclaim` | 台账"未开工"断言可证伪 | 代码注释自述的登记号是否同义（→ N-149-B） |
| `recover` | 文档/脚本里的仓库路径引用是否真存在 | — |

## 10. 提交面闭环（三仓提交、树哈希对账、悬挂留痕）

| 仓 | 提交 | `HEAD^{tree}` | 提交前 `git write-tree` | 结论 |
| --- | --- | --- | --- | --- |
| `stepby-axum` | `5620f70` | `e19942fdb720f9b98ad17fdb1aa81d3690a17d42` | 同一枚 | 逐字符相同 ⇒ 钩子一字未改（该仓无 pre-commit 钩子） |
| `stepby-vue` | `23f02d6` | `a6e01e827a68e8a13904e937ef8763339242dce8` | 同一枚 | 逐字符相同 ⇒ **lint-staged 在提交时一字未改**（㊲ 三步的第一次"零改写"达成，成因见下） |
| 根仓 | `ec74dac` | `85e269f703ac7abbcbdb22cf7a189939a51a11b2`（父 `ff397be`） | 同一枚 | 逐字符相同；gitlink 两枚同批前移（`stepby-axum` → `5620f70`、`stepby-vue` → `23f02d6`） |

**为什么这一批的钩子无事可做**：㊲ 那三步的第 ① 步（先手跑钩子要做的事）本批做到位了——
`git add -A` 之后把 31 个暂存文件按 `lint-staged` 的同一配置（`*.{ts,tsx,vue,js,mjs,cjs}` 走
`eslint --fix` + `prettier --write`，其余 `css/scss/json/md` 走 `prettier --write`）先跑一遍，
prettier 对 **31/31 只报告 `unchanged`**（`/tmp/b149_vue_hook_prettier.log` 的 `unchanged` 行数 === 暂存文件数，
这一条是当场数的而不是推断），`eslint --fix` EXIT=0 且工作树零改动 ⇒ 钩子再跑时没有可改的东西。
前两批（b147/b148）那次备份与 `HEAD` 还差 3 个文件，本批差 **0** 个——
于是"权威轮测的字节 = 最终提交的字节"这条结论不再依赖"差异只是格式"的逐文件定性，而由一枚树哈希直接给出。
副作用是必然的：钩子仍会留下一枚 `git stash create` 备份（形状与内容无关，它保护的是**未暂存**改动），
处置见下表。

| 项 | 实测 |
| --- | --- |
| 备份枚 | `2ed201b650fa9e2095d593c2fa4a82dba7f234f0`（两父：第一父＝提交前 HEAD `6c64534`，第二父＝其 index） |
| 定性尺 | `2ed201b` 的 `^{tree}` **逐字符等于** 提交后 `HEAD^{tree}`，且 `git diff --name-only 2ed201b HEAD` = **0 文件** ⇒ 结构上不可能携带未提交内容 |
| 归档 | `git commit-tree HEAD^{tree} -p 7ae7a5e -p 2ed201b` ⇒ 新 tip `72959f0`；`refs/archive/lint-staged-backups` 前移；`git merge-base --is-ancestor 2ed201b refs/archive/lint-staged-backups` 通过 |
| 基线 | `archived` **86 → 87 枚**、`dispositions` **87 → 88 条**（逐枚自足证据）；`--update-baseline` 先打「ℹ 归档事实待登记：stepby-vue 1 枚 ⇒ 本轮由 archived 段的自动并集写入」再落盘，RC=0 |
| 复跑 | `dangsynth` / `dangaudit` / `eolsynth` / `eolcheck` ⇒ **PASS 4 / FAIL 0 / UNRUN 0**（`/tmp/b149_dang_final.log`），三仓**新增 0 枚** |
| 不可逆动作 | **零**——未跑 `git gc --prune`，未删任何对象（b86 N-5 持续有效） |

**这一节自己要被怎么读**：树哈希相等证明的是"提交时钩子没改东西"，不证明"权威轮跑在这枚树上"——
后者由 §8 那批读数里的段首预检凭证行承担（入口 chunk 名 + 字节数 + "新鲜且与服务一致"）。
两件事各有载体，缺一条都只是推断。


## 11. 推送远程（本批收口的最后一步）

| 仓 | 远程 | 推送前服务器 `refs/heads/main` | 推送后 | 退出码 |
| --- | --- | --- | --- | --- |
| `stepby-axum` | `github`（stepbylabs） | `f9e21a1`（b71） | **`5620f70`** | 0 |
| `stepby-axum` | `gitee`（stepbylabs） | `f9e21a1`（b71） | **`5620f70`** | 0 |
| `stepby-axum` | `labs`（gitcode/stepbylabs） | `f9e21a1`（b71） | **`5620f70`** | 0 |
| `stepby-axum` | `origin`（gitcode/bmate） | `f9e21a1`（b71） | **`5620f70`** | 0 |
| `stepby-vue` | `github` / `gitee` / `labs` / `origin` | `697de33`（b71） | **`23f02d6`** ×4 | 0 ×4 |

三条按实的边界：

1. **全部是 fast-forward，没有一次强推**。落法是先 `git push --dry-run` 把八条通道逐条量一遍
   （八条全部打印 `旧..新 main -> main` 而没有 `+` 强制标记），再落真推；
   服务器侧另用 `git ls-remote` 独立复核两枚代表（github 与 gitee 各一枚），
   读回的 SHA 与本地 `HEAD` 逐字符相同 ⇒ "推送成功"由服务器作证，不由本地 tracking ref 作证。
2. **根仓没有 remote，所以根仓的台账与判据脚本只在本地**（`git remote -v` 为空，八条批次以来一直如此）。
   这一条的实际含义写在 b146 起就立的纪律里：**批次提交不能省**——远程不是备份，
   `data/`、`_scratch/`、根仓 `docs/` 这三处从来没有第二份副本。
3. **推送前做过一次"要公开出去的东西"扫描**：`git ls-files` 的敏感形态命中逐条看过——
   命中的是功能名（`sys_user_credential`、`ipCredentialState`、`WebauthnCredentialVo`）与
   `.env.example` / `config.toml.example` 里的**占位串**（`JWT_SECRET=CHANGE_ME_…`、
   `CONFIG_ENC_KEY=please-set-a-strong-random-key-…`），另按真密钥形态抽样 grep
   （PEM 私钥块、`ghp_…`、`AKIA…`）在在册文件里 **0 命中**；`data/*.db`、`logs/`、`frontend-dist/`
   均不在版本库内。这一步不是仪式：一旦推上去，撤销要重写历史。

**发布 0.4 未做**：本轮明确只做到"推送到远程"。打 tag 与版本号变更属对外可见的不可逆动作，
等福哥单独点头再做（`deploy/scripts/preflight-check.sh --strict` 那一趟也排在那一批）。
