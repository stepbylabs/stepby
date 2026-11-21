# 质量优化台账 b235（2026-11-21）

## 1 起点与基线

- 起点：根仓 `09359ce` / stepby-axum `c5487a6` / stepby-vue `aceb2ef`，三仓 tracked 干净，无跨会话半成品。
- 本轮性质：**三路深审（后端数值/编码/时间边界、前端表单脏数据、门禁采集面/单向对账）+ 主审独立核查 + 每项即时四维度横查**。
- 与 b234 刻意不重叠：不碰步骤上限闸/dataRule 表单校验初版/md_fence 围栏单源。
- 悬挂提交：起点审计无新增（17 枚均历史已归档）。

## 2 立项清单与更优方案裁决

### 2.1 深审坐实项

- **B1（P1，后端）**：全局搜索"先校验、后净化"——空查询打穿 LIKE 全表扫描。
  - 证据（回码）：handler `common_search_handler.rs:63-68` 长度判据打在**原始 q**
    （`q.trim().chars().count() < 2`），净化 `sanitize_q` 却在 service `:62-64/:83`。
    输入 `%_`（2 字符）通过判据 → 净化成空串 → 10 处 `Col::Xxx.contains(q)` 生成 `LIKE '%%'`，
    每个域全表扫描（`PER_DOMAIN_CAP=5` 只限外泄条数，不改变守卫被绕过）。
    service 测试 `:434` 明确断言 `sanitize_q("%")==""`，证明维护者知道输出可空却没接回判据。
  - 更优方案：不是"在 service 再补一个 if"（两处判据必然漂），而是把净化+长度判据
    **收敛为 `sanitized_query(q) -> Option<String>` 单一入口**（service），handler 与
    `global_search` 内部都消费它；净化后不足 `MIN_QUERY_CHARS` 直接返回空不打 DB。
    未采用深审的 `LIKE ... ESCAPE` 根因修法——本仓 `common::like_escape` 注释明确
    SeaORM `.like()` 不支持 ESCAPE、SQLite 默认无转义字符，改法会动 12 处 contains 且
    与既定"删通配符"安全口径冲突，风险大于收益。
  - 副产（挂账）：账号含下划线 `zhang_san` 被净化成 `zhangsan` 搜不到——既定 trade-off，
    改它需 ESCAPE 全链路，本轮不动，记为挂账。
- **B2（P1，后端，含测试假绿）**：`/monitor/cache/getNames` 分组前缀与白名单口径不一致，SSO 缓存成死行。
  - 证据（回码）：`:233-246` 按首冒号分组（`sso:at:abc` → `"sso:"`），白名单 `:30-42` 只有
    `sso:at:`/`sso:user_at:` 不含 `sso:` ⇒ `retain` 丢弃整组，列表看不见；但 getKeys 能取到
    （可操作性存在、可见性缺失）。测试 `get_names_retains_only_whitelisted_prefix_groups`
    **手工塞 `"sso:at:"` 组名、没走真实 `key_prefix`** ⇒ 自证循环假绿；另一测试
    `key_prefix_keeps_colon...` 反证真实键必归一到首冒号，两测试互相矛盾。
  - 更优方案：抽 `key_prefix` 为单一事实源——对完整键按白名单**最长匹配**返回白名单前缀，
    未命中回退首冒号；getNames 与 prefixStats 共用；`key_in_allowlist` 同口径。
    测试改喂真实键、走真实分组，断言 SSO 组可见、非白名单不出现、无 `sso:` 伪分组。
- **B3（P2，后端）**：腾讯云 TC3 短信签名对同一时刻取两次 `Utc::now()`。
  - 证据（回码）：`sms_provider.rs:559-560` `let ts = Utc::now().timestamp(); let date = Utc::now()...`，
    `:574-584` ts 进 string_to_sign、date 进 scope 与 k_date。跨 UTC 00:00:00 时两者不同日
    ⇒ 云端验签失败、短信投递丢失（低频但真实）。
  - 更优方案：单点取时 `let now = Utc::now(); let ts = ...; let date = ...`；加静态守卫
    `tc3_signature_uses_a_single_time_snapshot` 钉死生产段 `Utc::now()` 恰好 2 次
    （阿里云路径 1 + TC3 快照 1）。未做"注入 now 的纯函数签名测试"——签名逻辑内联在异步
    发送函数，抽纯函数需大重构，静态守卫已覆盖根因形态。
- **F-self（P2，前端，b234 连锁面）**：dataRule 非必填态提交隐藏的旧规则值。
  - 证据（回码）：b234 把规则值框可见性改为 `ruleValueRequired(fixed||in)`，但 `submitRule`
    仍裸发 `form.ruleValue || undefined`。从 fixed 切到 current_user 等非必填态时输入框隐藏、
    form 留旧值，保存写回库（编辑切回 fixed 凭空冒出）。后端 `save` 用 `Set(dto.rule_value)`
    ⇒ `undefined`(None) 写 NULL 是正确清空语义。
  - 更优方案：提交时 `ruleValue` 用同一 `ruleValueRequired` 判据决定是否入 payload；
    守卫加 L3b 钉死"提交必须走判据、不得裸发 form.ruleValue"。

### 2.2 深审命中但证伪/暂缓（附理由）

- **前端候选 1（健康页 0 显示成 `-`）**：深审称 types 是 number，但回码显示 `health/index.vue`
  的 `interface ServerInfo` 中 `cpuUsage?: string`（后端也是格式化字符串），`"0"` truthy
  不会落 `-` 分支；`cpuNum?: number` 为 `sys.cpus().len()` 生产恒 ≥1。与 b233 裁决一致，证伪不立。
- **前端候选 2（ExcelImportDialog 双击竞态）**：EP `:loading` 在微任务 flush 后置 disabled，
  正常用户双击间隔 >50ms 远大于微任务；`submit()` 只取 `ready` 文件。与前端深审观察项一致，证伪不立。
- **门禁候选 1（sensitive_route 采集面固定枚举）**：回码确认 handler 目录**没有**真实
  `.route(`（深审定位不准）；middleware/ak_sign.rs 有一个 GET 开放端点，不在敏感写桶。
  采集面靠"router/*.rs + audit/router.rs 特例"确有结构性脆弱（未来加写端点会漏），但
  **当前无真实 victim** ⇒ 按"夸大项证伪不立项"暂缓，记挂账待有真实命中再改事实派生扫描。
- **门禁候选 2（fieldLimits 单向对账）**：后端 service 有 217 处 garde length，但绝大多数
  是纯后端字段、前端无对应表单；固定 7 项 FIELD_MAP 是"前后端共享字段"的有意窄口径。
  "全集双向对账"会误报一片 ⇒ 暂缓；若要补，应改为"扫 .vue 表单字面量 maxlength 与后端
  同名字段对账"的新判据，属独立立项。
- **长期挂账维持**：Pagination 双请求 / password 策略 / DST / AK 签名 / 配置 clamp /
  租户配置兜底 / 2 处并发写唯一约束 / 发布包架构校验 / PageDomain.limit /
  全局搜索下划线词被吞（本轮新增 trade-off 挂账）。

## 3 逐项落地与四维度横查

> 每项落地即触发一次四维度横查（同一判据 / 同一入口 / 同一渲染分支 / 共享工具调用方），发现同类一并修复。

### B1 全局搜索净化判据单源（P1）

- **落地**：service 新增 `MIN_QUERY_CHARS` + `pub fn sanitized_query(q)->Option<String>`；
  `global_search` 内部防御性判空；handler 删本地 `Q_MIN_CHARS` 改消费单一入口。证伪单测 2 条。
- **四维度横查**：
  - ① 同一判据（`chars().count()` 长度判据）：`ai/service.rs:223`（判在 trim 后串、无后续删字符
    净化，不同族）、`utils/sanitize.rs:102`（HTML 净化、无 LIKE 全表风险，不同族）、
    `sys_oauth_service.rs:118`（有 take + 空值兜底，正确对照）。"先校验后删字符净化"缺口本仓孤例。
  - ② 同一入口（搜索词流转）：handler → sanitized_query → global_search → 12 处 contains(q)，
    全链消费净化后值；global_search 内部二次净化幂等（防御绕过 handler 的直接调用）。
  - ③ 同一渲染分支：无（后端）。
  - ④ 共享工具调用方：`sanitize_q` 仅被 `sanitized_query` 与测试调用，单一实现无副本漂移。

### B2 SSO 缓存死行 + 假绿测试（P1）

- **落地**：`key_prefix` 改为完整键白名单最长匹配 + `key_in_allowlist` 同口径；
  getNames 分组与 retain 改用两者；假绿测试重写为喂真实键走真实分组；新增最长匹配测试。
- **四维度横查**：
  - ① 同一判据（缓存前缀分组）：`key_prefix` 全部调用点 = getNames(`:236`)、prefixStats(`:327`)、
    测试——两处生产调用自动共用新口径；`key.find(':')` 首冒号残留仅在未命中回退分支。
  - ② 同一入口（白名单判定）：`validate_cache_prefix`(`:78`) 对完整用户入参 starts_with，
    与 `key_in_allowlist` 同白名单源（ALLOWED_CACHE_PREFIXES），可见性与可操作性同源。
  - ③ 同一渲染分支：无（后端）。
  - ④ 共享工具调用方：`ALLOWED_CACHE_PREFIXES` 单一常量，三处消费，无副本。

### B3 TC3 单点取时（P2）

- **落地**：`let now = Utc::now()` 单点快照 + 静态守卫钉死生产段 2 次 now 调用。
- **四维度横查**：
  - ① 同一判据（成对 now）：横查 `sms_provider.rs:423`（阿里云单次，正确）、`storage/s3.rs`、
    `im_robot_provider.rs`、`ak_sign.rs`、`sso_service.rs` 的 exp/exp_at——均非"ts+date 必须同日"
    的验签配对，不同族。
  - ② 同一入口（TC3 签名构造）：string_to_sign / k_date 共用 now 派生的 ts/date。
  - ③ 同一渲染分支：无（后端）。
  - ④ 共享工具调用方：无共享函数改动。

### F-self dataRule 隐藏旧值（P2）

- **落地**：提交时 `ruleValue` 用 `ruleValueRequired` 判据决定入 payload；守卫加 L3b。
- **四维度横查**：
  - ① 同一判据（规则值必填）：可见性 v-if 与提交 payload 均走 `ruleValueRequired`，单一判据。
  - ② 同一入口（submitRule）：唯一提交口，无第二处发 ruleValue。
  - ③ 同一渲染分支（规则值输入框）：v-if 与 payload 同源，隐藏态不发旧值。
  - ④ 共享工具调用方：`buildDataRuleRules` 的 ruleValue validator 同用 ruleValueRequired，三处同源。

## 4 验证（本轮只测变化面，全量留第 10 轮）

> 上一全量在 b226（2026-11-20）；b235 为变化面轮。

| 项 | 命令 | 结果 |
| --- | --- | --- |
| Rust 编译 | `cargo fmt --all` / `cargo clippy --lib -- -D warnings` | EXIT 0 / 0 warning |
| 全局搜索 | `cargo test --lib service::global_search_service::tests` | 5/5 PASS（含 2 新增） |
| 缓存 handler | `cargo test --lib handler::monitor_cache_handler::tests` | 13/13 PASS（假绿测试重写） |
| 短信 provider | `cargo test --lib service::sms_provider::tests` | 11/11 PASS（含静态守卫） |
| 前端 | `npx vue-tsc --noEmit` / vitest dataRuleRules.guard | 0 / 5/5 PASS |
| 文档守卫 | heading / md_table / dup / n_claim / entry_glue / baseline | 6 把全 PASS |
| eol | `python scripts/eol_discipline.py` | 三仓 OK |

**变异实证（非虚锁）**：
- B1：把 `sanitized_query` 改回"长度判在原始串"（旧缺陷形态）⇒ 测试精确转红
  "纯通配符净化后为空 ⇒ 不打 DB"，还原绿。
- B2：把 `key_prefix` 删掉白名单最长匹配退回首冒号 ⇒ 测试精确转红
  "SSO AT 缓存必须可见（旧实现归到 sso: 被丢弃 = 死行）"，还原绿。
- F-self：把提交改回裸发 `form.ruleValue || undefined` ⇒ 守卫 L3b 转红，还原绿。
- B3：静态守卫本身（生产段 Utc::now() 计数）= 2，若拆回两次即红。

**环境说明**：`cargo test --lib global_search` 的 `integration_tests::common_search` 因本机
Redis 不可达失败（连接超时，重试 3 次）——环境缺位非代码缺陷；全局搜索 service 层 5 个
单测（含 2 新增）全绿，变化的判据由它们证伪。

## 5 终态回填

- **提交哈希**：stepby-axum `fbe4cfd` → stepby-vue `7393ae0` → 根仓 `41aba9d`（台账 +
  TESTING.md + 2 gitlink）→ 悬挂基线回填（本次收口提交）。
- **悬挂审计**：vue 提交生成 WIP `af3fea4`（tree=`c2612f5`=HEAD `7393ae0` 整树，diff 空）
  ⇒ 无独有内容；归档包装 `2b8affd`（父=`0858441`+`af3fea4`，树=`c2612f5`）并入
  `refs/archive/lint-staged-backups`（覆盖 159→160 枚），逐枚证据写入 dispositions。
  终态审计 17 枚 red=[]、无新增；eol 三仓全合规。
- **三路深审最终裁决**：后端 3 项全立项（B1/B2 P1、B3 P2）；前端 2 项证伪不立
  （健康页字段是 string、双击窗口微任务级）；门禁 2 项暂缓（sensitive_route 当前无真实
  victim、fieldLimits 全集对账会误报）；主审自发现 1 项（dataRule 隐藏旧值，b234 连锁面）。
