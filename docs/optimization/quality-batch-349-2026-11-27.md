# 质量批次 b349 台账（2026-11-27）— 运行时正确性 + 审计完整性 + 元数据腐化收口

> **起点**：b348 收口态（根仓 `3fc8a7e` / axum `b93fe85` / vue `c9bdfe4`），三仓 tracked 干净、
> dangaudit PASS、无挂账任务。
>
> **轮次定位**：变化面轮（b347 全量后第 2 轮，下次全量 b356）。
>
> **本轮选题**：四路并行深审聚焦**近三轮未覆盖的区域**——后端 A 路（上传导入/动态参数/
> 缓存/审计面/i18n 完整性）+ 后端 B 路（**运行时正确性**：限流/会话/验证码/审计落库/
> 分页/边界值的并发与时序真实行为）+ 前端（公共组件/富文本/上传/字典/主题/i18n 运行时）
> + 工程（CI/e2e 脚本老化/脚本间重复实现/文档间一致性）。

## 0. 深审裁决（27 候选 → 26 落地 / 1 记档）

| 路 | 候选 | 落地 | 记档/说明 |
|---|---|---|---|
| 后端 A | 6 | 6 | i18n 键集/上传三面/审计面/写治理全数核实为干净（见 §5） |
| 后端 B | 7 | 6 | B7（SSO RT 活性：消费后签发失败的重新认证代价）记档不修——写回有重放窗口需专项设计 |
| 前端 | 7 | 7 | XSS 面/字典/排序/暗色/错误边界/多选/404 兜底核实为干净（见 §5） |
| 工程 | 7 | 7 | npm scripts↔文档/CI 引用/lock 卫生/其余重复实现轴全数核实为干净（见 §5） |

## 一、后端落地（12 项）

### B1（P0）local 档 incr/decr 原子化——登录锁定与 IP 限流被并发稀释绕过

**立案（B 路深审，file:line 全核实）**：`local_store.rs::try_incr_once` 是
SELECT → Rust 计算 → UPDATE **字面量**回写（:1051-1053），无 CAS、无行锁——MySQL/PG
池化连接 + REPEATABLE READ 快照读下，N 个并发事务都读到 `cur=0` 各自回写 `1`
（教科书级丢失更新）。消费点：`login_fail:{user}` 账号锁定（≤5 次）、`login_ip:{ip}`
限流、TOTP 失败计数——**默认零配置档（local）即触发，账号锁定被并发坏密码稀释绕过**。
Redis 档是原子 Lua 不受影响；`consume`（GETDEL）早已用 `rows_affected==1` 判赢家，
唯独 UPDATE 路径漏了同款防护。

**修复**：旧值比对 CAS（`UPDATE ... WHERE kv_value = <读到的旧值>`，落空回滚重读
重试，4 轮耗尽 fail-closed 报错——消费方对 `Failed` 处置是 503 绝不静默放行）；
`decr` 同族连带修（连接计数虚高泄漏槽位，8 轮重试 + 归零删除也带 CAS）；
`cur.saturating_add(1)` 顺手收掉溢出 panic 面。三方言语义一致，不依赖
`kv_value + 1` 隐式类型转换。

**活性验证**：SQLite 下 sea-orm 2.0.4 强制单连接池（`sqlx_sqlite.rs:91-92
max_connections(1)`），测试环境无法重现竞态——显式 `max_connections(8)` 构造下
**变异实证**：撤 CAS 条件即 FAILED（SQLite busy 与丢失更新并存；生产 MySQL 无
busy 语义，丢失更新是确定性竞态）。常驻防线 = `try_incr_once_cas_shape` 形状锁
（三处 CAS 条件 + rows_affected 判定齐备）+ 精确计数回归（20 次串行 = 20）。
**教训**：变异验证还原**严禁 `git checkout --`**（本轮误操作回退了已完成的 B1 全部
修改被迫重做——工作区有未提交改动时只允许精确反向替换）。

### B2（P1）safe_truncate 标记预算溢出——超长审计行静默丢失

**立案**：`oper_log.rs::safe_truncate` 先截满 `max_bytes` 再追加 14 字节
`...(truncated)` ⇒ 结果最长 `max_bytes+14`；`MAX_LOG_FIELD_LEN=2000` 恰是
`sys_oper_log` 的 `oper_param`/`json_result` 列宽（VARCHAR(2000)），MySQL STRICT
1406 ⇒ 重试 3 次同错后**整行审计丢弃**——恰恰是内容最"有料"的超长请求在审计面上
系统性缺行，且防御代码本身是诱因。

**修复**：标记预算从截断额内预留（`max_bytes.saturating_sub(MARKER.len())`），
结果恒 ≤ max_bytes；一处改全 6 个调用点继承；极端小 max_bytes（<14）宁缺标记不超
预算。**既有两枚测试编码了旧（超预算）行为**——正是绊线设计，按新契约（预算硬顶
优先于标记展示）更新，并加 2000 场景精确断言（=2000 且含标记）。

### A1（P1）import_users 邮箱占用预检——b347 六面收口闭环

**立案**：`import_users` 插入/更新分支 `email: Set(p.email)` 全程无
`ensure_email_available`（b347 收口的三处单条写口之外的**漏网第六面**）——持
`system:user:import` 即可蹲占他人/第三方身份的邮箱，永久阻断其 OAuth 自动建号且
不可自修复；同文件两行同 email 也会双落（email 无唯一索引、批内只查重 login_name）。

**修复**：阶段 2 收集全部 email → 一次 `find_email_owners`（IN 查询，谓词与
`find_by_email` 含软删行同源）→ 行循环批内去重（`seen_email`）+ 占用判定
（更新行 owner==自身放行，与 edit_user except_user_id 同语义）→ 命中行报
`import_email_occupied` 不中断整批。**变异实证**：删预检 → 红，还原 → 绿。

### A2（P1）config 敏感值三面掩码统一

**立案**：详情端点对敏感键（`is_sensitive_key` 启发式）返回 `***`（对平台操作者
也掩），但列表 JSON 与 Excel 导出**明文直出**——同一操作者两面口径自相矛盾，
掩码仅剩 UI 装饰，密钥明文随可下载文件离开服务器。

**修复**：`is_sensitive_key` 升 pub(crate)，列表 handler 逐行掩码 + 导出 getter
掩码（与详情同一判定）。测试：敏感键三面 ***、非敏感键（captchaEnabled 族）不被误伤。

### A4+A3（P2）config NULL 折叠 + 缓存回填竞态双删

**A4**：租户覆盖行 `config_value=NULL` 被 `and_then` 折叠成"无覆盖"回落平台层——
违反 Err/NULL 三态铁律（列表显示"已覆盖"、运行时静默回落平台默认，两页面口径不
一致且无提示）。修复：行存在值 NULL ⇒ `Some("")`（显式空串），只有行不存在才回落；
写入闸拒绝租户覆盖行 None 新建（覆盖为空的正确表达是提交空串）。测试：SQL 直插
NULL 历史形态行 → 读取 `Some("")` 不回落 + 无覆盖租户仍回落平台默认（双向）；
变异实证（改回 and_then 折叠 → 红）。

**A3**：cache-aside 写后删除竞态——读请求 miss → 查 DB 旧值 → 写提交 + DEL →
读回填旧值 ⇒ 脏读直至 TTL（config 300s / **字典 1800s**）。修复：`del_cache_key`
与 dict `invalidate_cache(s)` 单点加 **1s 延迟二次 DEL**（spawn 兜底，立即 DEL 覆盖
早回填窗口、延迟 DEL 覆盖慢回填窗口），全部写路径调用方（add/edit/delete/租户刷新）
自动继承。

### A5（P2）file list 列举硬顶

`/system/file/list` 每次分页请求全量枚举 + 全量排序，分片上传长期积累数万文件后
O(n) 退化。修复：local 存储列举加 `MAX_LIST_ENTRIES=10000` 截断 + WARN（不静默——
运维需知列举被截断；S3 档 ListObjectsV2 分页另行批次 cursor 化）。

### A6（P2）oper_log 补 user_agent 审计列（迁移四件套 + 兜底）

**立案**：`sys_oper_log` 有 oper_ip/oper_location/oper_param 全字段**唯独没有 UA**；
登录日志与前端错误都落 UA（同仓已认定 UA 是审计必要字段）——会话被盗用后"同 IP
脚本操作"无法区分终端指纹，与登录日志对账缺关联键。

**落地**：迁移 `m20261126_000002_oper_log_user_agent`（VARCHAR(512)，MySQL AFTER
oper_ip / PG / SQLite 三方言 + down）+ entity 字段 + 中间件提取（512B 截断，与
sys_frontend_error MAX_USER_AGENT_LEN 同口径）+ OperLogRecord 五个构造点全接线
（中间件/permission 拒绝审计/register/SSO 授权/**egress_audit 空缺如实 NULL**——
EgressActor 签名不含 headers，扩签名另行批次，不伪造）。`schema_equivalence_lock`
当场抓到迁移侧↔兜底侧列指纹漂移 ⇒ 补 `ensure_oper_log_user_agent_column`
（三方言幂等 ALTER）+ mod.rs/tests harness/harness_covers 三处接线，锁转绿。
oper_log 族 103 测试全绿。

### B3（P2）幽灵会话展示过滤

同设备并发登录的 GET→SETEX 竞态（finalize_login 四步无原子性）产生孤儿 `online:{newA}`
——以 JWT 有效期寿命留在在线列表虚增"在线人数"。修复：`list_sessions` SCAN
`user_sessions:*` 取全部"最新会话指针"，只保留被指针引用的 online 行（展示侧过滤，
指针读取失败 WARN 跳过过滤不清空列表——兜底不因辅助读取失败而致盲）。

### B4（P2）限流桶内存护栏 + 部署语义文档

**立案**：`trusted_proxies` 配置下限流身份取自 XFF（客户端可控）——伪造 XFF 每请求
一个新键 ⇒ local 档 HashMap 以请求速率线性增长（惰性清理只回收 30 分钟未访问桶，
千 rps 稳态 ≈180 万条目），且每伪造 IP 配额全额重置。

**修复（两层）**：①local 档 `try_acquire` 加绝对硬顶（10 万桶）——超限**新键**
fail-closed 拒绝（Retry-After 60s），存量桶保留（正常部署远达不到该量级，宁可误伤
此刻新客户端也不让内存攻击得逞）；可证伪测试（10 万新键 + 超限拒绝 + 存量保留三段）。
②**配额绕过面由部署语义收口**：config.toml.example 与 deploy/README §7 显式声明
"trusted_proxies 仅当反代**重写** XFF（`$remote_addr`）时可启用"——追加式反代
（默认 `$proxy_add_x_forwarded_for`）保留客户端伪造段，必须配合清洗。

### B5（P3）登录黑名单 CIDR 双匹配

`sys.login.blackIPList` 此前只做精确字符串比对——运维按网段拉黑（`203.0.113.0/24`）
时每个 IP 照常登录，黑名单页显示"已生效"实则零拦截。修复：`ip_matches_entry`
通用助手（is_trusted_proxy 的逐条判定提炼）+ 精确/CIDR 双匹配；测试覆盖精确/网段/
短前缀/跨族/非法条目 fail-open。

### B6（P3）TTL 推导单源钳制

auth 侧 `u64::try_from(expire_hours * SECS_PER_HOUR).unwrap_or(0)`：负值/溢出折叠
为 0 ⇒ `set_ex(.., 0)` **登录成功但 online 键立即过期**（在线监控/强退/自助会话
三屏全空且只有 warn）；monitor 侧 saturating_mul 口径分裂。修复：`JwtConfig::
effective_expire_secs()` 单源（1..=8760 钳制 + WARN），两处消费点统一。测试：
负值/0/天文数字三向钳制。

## 二、前端落地（10 项）

### F1（P1）面包屑段切分与隐藏路由回落

`/\w+/gi` 不含连字符——`dict-data`/`user-auth`/`job-log` 段被截成 `dict`/`user`/`job`，
getMatched 命中错误菜单 ⇒ "字典数据详情"错挂"字典管理"且当前页整段丢失；且
`pathNum > 2` 分支抢在 route.matched 之前，隐藏详情路由（前端 dynamicRoutes 不在
defaultRoutes）错挂父菜单、最后一项渲染为不可点的"当前页"与实际所在页完全不符。
修复：段切分改 `/\/[^/]+/g`；匹配链尾段与 `route.name` 不符时回落 `route.matched`。

### F2（P1）FileUpload 分片成功分支契约断言（b274 W-5 同族漏网）

分片 complete 的 `fileName` 是 200 分支必要字段——`completeChunk` 有 `body.data ??
body` 回退路径，契约漂移时 push url:undefined 被 listToString 过滤 ⇒ "上传成功"但
提交后附件静默丢失。照抄 b274 单请求分支判据（断言失败走失败分支绝不静默）。

### F3（P2）ImageUpload 上传中删除被"复活"

handleDelete 仅在无在飞批时 splice 组件数组——上传进行中删除只删 EP 内部列表项，
收敛时 `uploadedSuccessfully` 把已删项从旧数组拼回 ⇒ 删除被静默回滚（FileUpload 同
族不同实现本就无条件 splice）。对齐修复。

### F4（P2）useChart fallbackTimer 单槽互踩

单槽在"同页两图同帧走 fallback"时互踩——容器 B clearTimeout 掉容器 A 已排入的
清理定时器 ⇒ A 的临时内联尺寸永不回收、图表尺寸锁死在 fallback 值（b155 项 2 对
fitTimers 的逐容器 Map 教训没有镜像）。Map 化 + unmount 遍历清理。

### F5-F7（P3）三小件

IconSelect 搜索 toLowerCase（图标名全小写，输入 `User` 恒空——"搜索无结果"与
"图标库没有"同形；HeaderSearch/CommandPalette 早已不区分大小写，全仓最后一处裸
indexOf）；Editor locale watch 补 `.ql-editor` data-placeholder 同步（aria 更新了
但可见 placeholder 仍是旧语言，同一组件内新旧语言同屏）；Editor insertImage 删死
代码 FormData（uploadImage 内部自建载荷，这份从未消费误导维护者）。

### b348 遗留两处 typecheck 错（本轮 typecheck 抓出）

- `dashboard/index.vue`：b348 迁移裸 resize 走 `useWindowResize` **漏 import**（vuetsc
  红 `TS2304`）——补 import。
- `monitor/alert/index.vue`：b348 渠道补齐 watch 引用 `r.channelId`，生成类型字段实为
  `notifyChannelId` ⇒ `TS2339`——对齐字段名。**b348 报告声称 vuetsc 0 为假绿**
  （变化面跑批未覆盖这两个文件的全量 typecheck 形态；本轮全量 typecheck 抓出并闭环）。

## 三、工程落地（G 族）

- **G2（P2）SKIP 基线锚点活性腿**：`scripts/e2e-skip-baseline.json` 的 26 条
  `entries[].source` 锚点 **26/26 全部指错行**（系统性漂移 44-54 行）——"登记后
  元数据静默腐化"的形态。修复：26 条全部校准回写真值；新增
  `scripts/e2e_skip_anchor_audit.py`（真树 ±5 行窗口活性校验 + `--recalibrate`
  回写 + selftest 四夹具）登记电池 `skipanchor`+`skipanchorsynth` 配对（电池 125→127 把）。
- **G3（P3）stdio 守卫单源化**：42 个判据脚本各自内联同一段 UTF-8 守卫——
  新建 `scripts/lib/stdio_utf8.py::setup_stdio`，41 处机械收敛（四种形态：for 循环/
  try-except 包装/hasattr 包装/双行直调），run-gates.py 宿主 line_buffering 特殊
  形态豁免不动。守卫形状升级从此单点。
- **G1（P2）台账断档登记**：b181 无独立台账文件（内容折在 b180，b183 引用应读作
  b180）、b227 跳号（无产出）——b180 台账补登记行 + 命名约定"批次号必须连续或显式
  登记跳号"。
- **G6（P4）memory b323 缺日志**：补 `2026-11-25-b323.md` 摘要文件（按台账反查）。
- **G5（P2）AGENTS:160 内嵌"80 把电池"**：改"全量门禁电池（条数以
  `run-gates.py --count` 为准，勿在本文复制数字）"——记下来的数漂的时候不报错（72(a)）。
- **G4（P4）Justfile 注释**：与 rust-toolchain.toml 政策（跟随 stable、rust-version
  钉底）对齐。
- **G7（P4）AGENTS 内联路径**：`docs/auth-spec.md` → `stepby-axum/docs/auth-spec.md`。

## 四、同类横向检索（九判据逐维记录）

1. **同判据**：`incr` CAS → `decr` 连带（同文件同形态，8 轮重试 + 归零删 CAS）；
   safe_truncate 预算 → 全部 6 调用点继承；`is_sensitive_key` 升 pub 后三面共用
   （详情/列表/导出）；effective_expire_secs 单源 → auth+monitor 两消费点统一。
2. **同入口**：邮箱占用第六面（import）补齐后，`grep Set(p.email)` 全仓唯一写口
   已全覆盖；`del_cache_key`/`invalidate_cache` 失效单点改，add/edit/delete/租户刷新
   全部调用方继承。
3. **同渲染分支**：面包屑回落判据覆盖全部 dynamicRoutes 详情页（gen-edit/dict-data/
   job-log/user-auth/role-auth）。
4. **共享工具**：`ip_matches_entry` 从 is_trusted_proxy 提炼（CIDR 能力单源），
   黑名单与可信代理白名单共用 ip_in_cidr 底座。
5. **文档数字**：电池 125→127 把（AGENTS/TESTING 同步 + 表格行 b349 增量说明）；
   限流档位/导出路由数本轮实测未漂。
6. **绊线用例**：safe_truncate 两枚旧契约测试按新契约更新（预算硬顶优先），
   b349 正是它们等待的改动者。
7. **记档不修**：B7（SSO RT 消费后签发失败）——写回有重放窗口需专项设计，记档。
8. **干净面核实**（下轮省力）：i18n 键集 846 奇偶一致 + tr! 773 键全可解析；上传
   三面收口（magic bytes/UUID/租户目录）；审计面 delete=true GET 已进；分页
   MAX_PAGE_SIZE=100 + 深翻页护栏 + offset_of 单源；验证码 GETDEL 一次性消费；
   XSS v-html 6 处全过 sanitizeHtml；npm scripts↔文档 15 条全存在；CI 引用脚本
   路径全存在；pnpm-lock 与 package.json 双向一致。
9. **形态锁**：`try_incr_once_cas_shape`（3 处 CAS 条件）+ `e2e_skip_anchor_audit
   selftest`（4 夹具）+ `local_buckets_reject_new_keys_beyond_absolute_cap`。

## 五、验证（真值回填）

- axum 变化面 + **全量 libtest**：2699 passed / 0 failed / 1 ignored（migration 24 +
  governance 15 独立二进制另计）；变化面族（local_store/oper_log/config/dict/auth/
  schema/migration）286+ 全绿。
- clippy --lib --tests -D warnings / fmt：0 错 0 警（clippy 曾红一处
  redundant_pattern_matching 已修）。
- vue 变化面（6 组件族 vitest 69 例）+ **全量 typecheck**（抓出 b348 两处遗留——
  dashboard 漏 import / alert 字段名错——并修复归零）：vuetsc 0 / eslint / prettier 0。
- 门禁全电池 127 把：**首轮 108 PASS / 11 FAIL**——11 条全部当轮闭环（libtest 三把
  形状锁抓真问题：fold_scan 抓 `let _ =` 写结局丢弃（shutdown/initialize 两处）、
  api_contract 抓 find_email_owners 未投影整行读（password 摘要进内存）、
  fail_closed 抓两处裸 spawn；py_console 形状耦合（判据钉字面形态，单源化后全红）
  → 判据接受单源形态；helmvalues 抓 **b348 假落地**（两键只加 values 声明没接模板
  ——真缺 secret/env 接线，补齐）；helmmatrix 判定行被 docker 缺位伪装成 10 条红
  → 脚本显式 UNRUN+动作；tenant 抓 find_email_owners R1 候选 → 白名单登记（故意
  全局谓词）+ R9 三条调用点复核登记；recover 抓 _start_server 改名后的历史引用未定性
  → 定性登记）。**终轮 127 把：全 PASS（UNRUN 仅环境缺位类）**。
- 终态哈希：axum `{{AXUM}}` / vue `{{VUE}}` / 根 `{{ROOT}}`。

## 六、经验

- **"全量绿 ≠ 无缺陷"（续 b348）**：b348 报告的 vuetsc 0 是变化面假绿——本轮全量
  typecheck 抓出两处 b348 遗留（漏 import + 字段名错）；helmvalues 全电池抓出 b348
  的 helm 双键**只加声明没接模板**（假落地）。变化面跑批的采集面永远小于全量，
  凡声称"XX 门禁 0"必须注明采集面。
- **全量门禁电池是最后的防线（本轮 11 FAIL 全部是真收获）**：三把形状锁抓的三个真
  问题（写结局丢弃 / 未投影整行读 / 裸 spawn）都是新代码引入的——**形状锁的价值
  正在"新代码撞旧契约"的时刻**；判据形状耦合（pcdisc 钉字面）与门禁产物回写
  （tenant-audit）是单源化/自动化改造的必撞面，撞上即修判据语义而非放宽。
- **SQLite 测试环境的三重约束**：sea-orm 2.0.4 对 SQLite 强制单连接池（并发竞态不可
  重现）；多连接显式构造会撞 busy（code:5）噪音；生产载体（MySQL/PG 池化）才是竞态
  真实面——活性防线改为形状锁 + 语义论证，并发测试只做功能回归。
- **变异还原严禁 git checkout**：工作区有未提交改动时 `git checkout -- <file>` 会
  连带撤掉全部修复（本轮 B1 被迫重做一次）。精确反向替换是唯一安全还原路径。
- **登记后无人复核的元数据必然腐化**：26/26 锚点漂移 44-54 行是"不被消费的字段
  无人维护"的必然（同族：b348 的 helm selftest 缺失、b349 的 doc_num_guard 扩展腿）。
  解法只有结构性的：把元数据纳入判据（skipanchor 腿）或删除字段。
