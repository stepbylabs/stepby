# 批八十五（2026-10-22）：三条登记理由是错的，两处判据读的是自己的旧断面

> 本批的入口问题是"还有什么方法提升项目质量"。做法与 b83/b84 相同：**先机械取证，再动代码**。
> 取证阶段就推翻了三条既有结论（§8 两条、§9 若干），其中一条把"需要外部凭据所以测不了"
> 写在登记表里，而代码里那条路径一次网络都不发。凡是这类"理由与事实相反"的条目，
> 后续每一批都会照着理由绕过去——它比缺判据更贵。
>
> 反复出现的两条纪律在本批各有实例：
> · **判据读的必须是事实，不是自己的旧断面**（§2、§8、§9）；
> · **只打提示、没有动作通道 = 没判**（§6、§7）。

## 1. 项 E：SSO 刷新把认证强度声明写死成 `pwd`

`RefreshBinding` 快照里没有 TOTP 事实位，`token_refresh` 重建绑定时无条件写 `totp_enabled: false`
⇒ 签发时算好的 `acr`/`amr` 在**第一次刷新后**降级为 `pwd` / `amr=["pwd"]`。
外部后果是风控与合规面读到"只用口令登录"的声明，而该会话实际做过二次因子；
内部后果是 step-up 判定与审计链与真实认证强度脱钩。

- 单一事实源：`src/service/sso_service.rs::auth_strength(totp_enabled) -> (acr, amr)`，
  签发与刷新**同一函数**；此前该映射在签发处内联、刷新处写死，两处可各自漂。
- `RefreshBinding` 增 `#[serde(default)] totp_enabled: bool`，刷新时取回快照值
  （`default` 让存量令牌快照缺字段仍读成 `false`——缺省=现状，不给兼容垫片）。
- 单测 `refresh_binding_carries_totp_snapshot` / `acr_claim_follows_restored_snapshot`；
- 集成用例 `test_sso_refresh_preserves_acr_claim`：对照组（无 TOTP ⇒ `pwd`、`amr` 长度 1、连跳两次刷新）
  **加**正向（`set_ex("totp:enabled:{uid}")` ⇒ `mfa`、`amr == "pwd,totp"` 且两次刷新后仍是 `mfa`）。
  只测正向会让"恒返回 mfa"蒙过；只测对照会让"恒返回 pwd"蒙过——两支必须同一用例内。

## 2. 项 B：拼错的**子键**从静默失效变成启动 WARN（收 b84 N-40）

b84 用 `#[serde(default, flatten)] unknown_keys` 收集器只覆盖**顶层**：段名 `[sdow]` 能报，
`[redis]` 段里 `cmd_tiemout_secs` 拼错仍然无声（serde 视作"该字段未出现"，读默认值）。

方向换掉：**不在 `Settings` 上继续堆 flatten 收集器**（每段一个，且拿不到"合法子键集合"），
改为"合法路径集合由已有对账工具生成，运行期只做集合差"：

- `scripts/config_parity_scan.py` 新增 `--emit-schema` / `--check-schema`，生成
  `src/config/config_schema.rs`（`KNOWN_CONFIG_PATHS` 147 条 + `OPEN_CONFIG_PREFIXES = ["features"]`）；
  `--gate` 在三腿对账之后**再判一次生成物与源码是否一致** ⇒ 新增配置项忘了重生成，这里先红；
- `src/config/config_paths.rs`（新）：`unknown_config_paths(text)` 逐段比对合法集合，
  `has_known_descendant(prefix, node)` 让开放前缀（`[features]`）下的深层键不误报；
- `Settings.unknown_config_paths: Vec<String>`（`#[serde(skip)]`，由 `from_toml_text` 填）
  ——**只存键名不存值**（C.9：误填的值可能就是口令），env 与 config.toml 两条通道都算；
- `initialize/helpers.rs::init_unknown_config_paths` 启动期一条 WARN 列出全部未知路径。

自曝的一条：**`raw.parse::<toml::Value>()` 解析的是"单个值"，TOML 文档恒 Err** ⇒
`unknown_config_paths` 一直返回空集，而当时"必须报"的四条用例照样通过——它们期望的是
抛错/非空，实现坏了就让每条都落进"没发现"分支，形状与 `NaN > 容差` 恒 false 同族。
现 11 条 config_paths 单测里既有拒绝面也有**期望成功**的正控（数出条数、验过滤方向）。

配套：`config_parity_scan.py --selftest` 由 34 条扩到 **41 条双向**（合成 36 + 真实正控 5）。

## 3. 项 C（扫描器）：占位能力位扫描扩到 `*_enabled` 族

`placeholder_flag_scan.py` 原先只抓 `is_*` / `has_*` / `show_*` 这类函数内局部常量。本批把
`CAP_NAME` 扩成单一事实源（新增 `[A-Za-z0-9_]+_(enabled|supported|required|verified|available|active)`），
于是 `pub fn xxx_enabled() -> bool { false }` 这类"函数体即占位"的形态也进面。

扩面的代价是作用域问题：`Default::default()` / `from_env()` 里的字面量是**出厂默认值**，
不是假功能。刀口改成"按所在函数排除"：`FN_HEADER` 逐行推进 + 花括号深度记账，
`enclosing_fn` 在深度回落到函数头那一层时清空；**注释与字符串不参与判定**（AGENTS《门禁全景》⑬）。

第一次的作用域变异**没被抓到**：把排除面写宽之后，下一条函数头会把残留状态洗掉。
补第 ⑰ 条——在 `fn default` **之后**放一条模块级 `const` 构造，证明排除只在函数体内生效。
现打印 19 条双向；`--gate` 采集面 397 个生产文件 / 0 违规 / 1 条豁免命中
（豁免必须命中，未命中即报撤销——b85 项 F 把这条纪律推广到全部三张表）。

## 4. 项 D（crypto）：轮换旧密钥有两个读取口，配置文件那个永不生效

`[security].config_enc_key_previous` 写进 `config.toml` 后**没有任何消费点**——
`decrypt_config_value` 的隐式路径读的是环境变量那个口。部署方按文档配置就以为能轮换，
实际旧值一律解不开，报错还是一句"密钥不匹配"。

- `src/utils/crypto.rs`：`RUNTIME_PREVIOUS_KEY: OnceLock<String>` +
  `set_runtime_previous_key(...)`（空串 = 不注入），`initialize/mod.rs` 第 1.05 步
  （`Settings::from_file` 之后第一件事）注入 ⇒ env 与 config.toml 两条通道收敛成一个运行期事实；
- 单测 `runtime_injected_previous_key_is_consumed_by_the_implicit_path`（用常量注入值证"真被消费"）；
- 文本锁 `previous_key_has_exactly_one_read_port`（prod_scan，采集面下限 120）：隐式路径只允许
  一个读取点，出现第二口（例如又去读 env）必须报错；合成违规 + 注释形态不误报两支都在；
- 变异证伪：把注入改成 `let _ = std::env::var("CONFIG_ENC_KEY_PREVIOUS");` ⇒ 文本锁转红；还原逐字节一致。

## 5. 项 C（shared_store）：`[cache].gc_interval_secs` 承诺的 GC 循环现在真在跑

配置面早有这一位（b84 的对账甚至给它生成了 schema），但**没有任何循环消费它**：
local 档的 `sys_shared_kv` / `sys_shared_lock` 过期行只被读侧惰性判定，行本身永不删除。

- `src/shared_store/gc.rs`（新）：`resolve_gc_interval`（`0` = 显式关闭、`30..=86400` 原样、
  区间外夹到边界并 WARN；三条结构不变式用 `const _: () = assert!(…)` 编译期钳）、
  `gc_delete_statements(now_epoch)`、`cleanup_expired_shared_rows`、
  `spawn_shared_store_gc`（`tokio::time::interval` + `MissedTickBehavior::Delay`，
  **首轮立即执行** ⇒ 停机很久后重启即补一次；每轮包 `background::run_tracked`，与 B.6 同源）；
- `main.rs`：仅 `local` 档建闸（redis 档由 Redis TTL 自过期，重复清就是双写打架）；
- 语句文本锁 `gc_sql_predicates_match_reader_side`：GC 侧 `expire_at <= now` 与读侧 `is_expired`
  必须同向；反脆弱 `statements_carry_the_supplied_epoch` 断语句由**实参**拼出，不许写死常量；
- 集成用例 `src/integration_tests/shared_store_gc.rs`：过期行被清 / 未过期与永不过期
  （`expire_at IS NULL`）幸存 / 边界 `±3600` 与 `now-1` / 间隔解析三档。

**启动即有的实测证据**（本轮重启后端 `logs/b85_r1.log`）：
`local 档共享态过期行 GC 已启动：每 600s 一轮（首轮立即执行）`，紧随其后
`共享态 GC: 清理 local 档过期行 kv_deleted=96 lock_deleted=3`——库里积压的过期行第一次被真的收掉。

`config.toml.example` 的注释同步改成可执行口径（0 = 关闭、夹取区间、清理对象、永不过期不碰）。

## 6. 项 F：三张允许表的"逐轮对账 + 退役通道"

三张表同一个形状：**登记了但本轮没出现**不报，于是条目腐化（正则因截断/改名永远对不上）
或缺陷修好后旧条目长期隐身——同端点下一次真 4xx 会被旧条目静默认领，判据照常打
"未登记 0 / EXIT=0"。这既有对账缺位，也有动作通道缺位。

| 判据 | 新通道 | 现自检 | 变异证伪 |
|---|---|---|---|
| `backend-log-audit.mjs` | `classify` 返回 `unused`；`--gate` 判"登记了但本轮未出现"并打 `[允许表未命中]`；`--retire-stale` 真删后**重判一次** | 27 条双向 | 摘掉 `unused` 上报 ⇒ 未命中支路全绿；退役改成只打印 ⇒ 落盘断言红 |
| `oper-log-audit.mjs` | 同上，键取 `[method,url,error,msg,until]`（对象同一性）；`until` **日落过期**的条目单独点名（过期不等于永久白名单） | 23 条双向 | 豁免过期不报 ⇒ 过期支路红 |
| `request-storm.mjs` | 轮询声明同为豁免：`planRetire` + `retireDeclarations`，未命中即判红；`--retire-stale` 只在全量单轮数据集上允许；全清 ⇒ FATAL EXIT=2（不许把判据自己打坏） | 17 组双向 | 把 `planRetire` 写成恒不删 ⇒ 4 条同时红（含两条正控） |

本批自己贡献的一条方法论：**自检组号重号会被"条数自打"暴露**。
`request-storm` 的打印早已改成"从本文件分组注释里数"（b83 纪律）。新加一组时我把它也编号 ⑯，
与既有 ⑯ 重号 ⇒ 派生计数把两组当成一组，打印"16 组"而实际跑 17 组。如果数字仍是硬编码，
这个漂移会一直静默。已改编号 ⑰，现在打印 17 组。

同族风险（"用例组号重复"能不能做静态锁）**本批只修实例、不立锁**：`main.mjs` 里圈号大量用于
散文枚举，"组标题"与"条目编号"无法机械区分——写宽了误报一片，写窄了形同虚设
（与 AGENTS ⑮"控制流可达性那一型不静态判"同一取舍）。

## 7. 两条"判了没载体"的门禁，与 `perf-throttle-check` 自己的四处缺陷

`action-inventory.mjs --gate`（逐页动作覆盖率棘轮本体）与 `perf-throttle-check.mjs`
（弱网/弱设备首屏）都在代码里判红，但 `run-gates.py` 与两份 CI 里**零条目**，
`npm run perf:throttle` 也无人调用。本批接入 `actgate` / `perfthrottlesynth` / `perfthrottle`，
并把"需要在线服务 + 浏览器"的两把归进新的 `BROWSER_GATES`：退 2 时额外打一行口径
（UNRUN = 没跑成，不是"这一侧没有回归"）。`ci.yml` 的 `doc-gates` 补三步纯自检
（`perf-throttle --selftest`、`backend-log-audit --selftest`、`oper-log-audit --selftest`）。

`actgate` 第一次真跑就被自己的预检拦下并退 2，报的是**后端产物陈旧**（`:8080` 上的 exe 编译于
2026-10-21T22:54Z，而 12 个后端文件比它新，首推 `src/shared_store/gc.rs`）——
这正是 b82/b84 那条产物预检该有的行为：宁可 UNRUN，不许把旧产物的结论记在本批账上。

接入前先修 `perf-throttle-check.mjs` 自己——它此前**任何前置失败都退 1**，等于把
"判据没跑成"报成"性能回归"：

1. 预算文件缺失 / JSON 坏 / `runtime.lcpMs` 不是有限正数 ⇒ 退 2 并逐条点名。
   旧版更隐蔽的一支是 `undefined * 5 = NaN`，`lcp <= NaN` 恒 false ⇒ 报的是"越限"，实际是读不到数；
2. **`fcp === null` 原先判通过**（而 `lcp === null` 判失败）——"取不到数被读成没有退步"，
   现两档一律判不达标并把理由写成"未测得"；
3. 注入的 paint 观察器取"这一批的最后一条"，`first-paint` 单独成批时把 **FP 记成 FCP**
   （FP 恒 ≤ FCP ⇒ 报出一个比真实值更好的数），现按 `name === 'first-contentful-paint'` 过滤；
4. 目标地址先探活（不可达 ⇒ EXIT=2），浏览器起不来 ⇒ EXIT=2，跑批中断 ⇒ EXIT=2；
   `--selftest` 不读预算、不连网络、不加载 playwright（`require` 挪进真跑批路径），零依赖可常驻；
5. 默认 URL 从 `:4173`（预览服平时不起 ⇒ 常驻门禁永远 UNRUN，载体成装饰）改为 `:8080`
   （与其余 e2e 同入口，`run-gates` 常驻时它一定在）。

`--selftest` 现打印 25 条双向，其中三条锁的是**单位与倍数表**：CDP 的 `downloadThroughput`
单位是**字节/秒**，写成 `400 * 1024`（漏除 8）会让"慢速 3G"实际跑成 3.2Mbps 快网——
首屏回归从此测不出来而**照样全绿**。变异证伪三组：FCP 未测得改回放行 ⇒ ⑬/⑬b 红；
限速漏除 8 ⇒ ⑰/⑱ 红；把 `budgetIssues` 写成恒报 ⇒ 两条正控 ①/㉓ 红。
本轮实测两档：Slow3G FCP/LCP 4532ms（上限 7200/12500）、CPU4x 736ms（上限 3600/5000），EXIT=0。

## 8. 项 C：三条 `needs-fixture` 里，两条的理由与代码相反

`endpoint-coverage-reasons.json` 给这三条写的是"需要真实夹具/外部凭据"：
`DELETE /oauth2/unbind`、`DELETE /system/ai/history/{id}`、`POST /ai/replay`。逐条回代码：

- `AiService::replay`（`src/ai/service.rs:308-346`）**不调模型**——它把库里存的 SQL 重新过一遍
  `sql_guard` 再本地执行，`token_usage: None`，一次网络都不发。登记的"需要真实 AI provider 凭据，
  否则测出来的是 mock"是**错的**；夹具只是一行 `INSERT`。
- `sys_oauth_user` 是普通表，`integration_tests/user_erasure.rs` 早就在用 ActiveModel 直插造夹具。
  "要先有已绑定账号"成立，"造不出来"不成立。

于是本批落 6 条 **HTTP 层**集成用例（既有 `test_ai_history_tenant_isolation` /
`test_ai_replay_guard_and_ownership` 判的是 service 层，路由、鉴权、提取器、DTO 线上名、
响应体形状全不在它们视野里）：

| 文件 | 用例 | 判到 |
|---|---|---|
| `ai_history_http.rs` | 删除闭环 | 本人行删后 COUNT=0；他人行与他租同 uid 行**幸存**且只回 `deleted:false`（200 幂等，不泄露存在性）；关闭态仍可删自己的历史 |
| 同上 | 重放成功 | **前端那把键 `historyId` 必须被接受**、返回真实行（SQL 重新过 guard ⇒ 带 `LIMIT` 收敛）、异步留痕轮询到落定；snake 键 `history_id` 必须 400 且文案不回显字段名 |
| 同上 | 三类必须被拒的重放 | 他人历史 / 失败留痕行 / 白名单已不含该表 ⇒ 400 且**不返回任何数据体** |
| `oauth_unbind_http.rs` | 解绑闭环 | my-bindings 与库里同时收敛；重复解绑 404 `error.oauth.no_binding`；解他人 provider ⇒ 404 且他人行幸存；他租同 provider 不连坐 |
| 同上 | 参数缺失 | 缺 `provider` ⇒ 400 且一条都不删；空 `provider` ⇒ 404 且不删真实绑定（缺参不得读成"全解"） |

**顺带抓出一条真实缺陷**：`AiReplayDto` 是全仓 48 个被 `ValidatedJson/Query` 消费的 DTO 里
**唯一**没写 `#[serde(rename_all = "camelCase")]` 的那个，而前端
`views/ai/panel/index.vue:252` 发 `{historyId}` ⇒ `POST /ai/replay` 自上线起**每次都 400**
`error.common.parse_failed`，AI 面板的"重放"按钮从来没通过。两套件从没点过它，
登记理由又写着"需要外部凭据所以测不了"——两道静默叠在一起，缺陷就一直活着。

修 DTO 后新增形状锁 `api_contract_guard::dto_field_wire_names_must_be_declared`
（+ `dto_wire_shape_guard_catches_synthetic_violations`，十支双向：跨行属性不得造成豁免、
逐字段 rename/alias 视为已声明、限定名 `mod::Dto` 必须取最后一段、泛型形参 `T` 不得当 DTO、
消费却定位不到定义必须点名），并配**真实文件正控**："AiReplayDto 必须在采集面里且带 rename_all"
——否则那个 0 可能只是"没扫到它"。

变异证伪（本批共七次，全部还原后 `diff -q` 逐字节一致）：

| 变异 | 红在哪 |
|---|---|
| 删掉 `AiReplayDto` 的 `rename_all` | 形状锁点名 `history_id`；HTTP 用例红在 173 行——解析失败排在能力位闸门**之前**，连"关闭态 403"那条都保不住 |
| `find_by_user_id` 摘掉用户过滤 | 解绑用例立刻在 my-bindings 集合断言上转红，且打印出"别人的绑定被列进来了" |
| `planRetire` 恒不删 | storm ⑰ 四支同时红 |
| `perf-throttle` 三组（见 §7） | 各落在自己的支路上 |

登记表三条随之改为 `other-suite` 并逐条写证据。当前登记断面（工具自打，非人抄）：
`未触达登记：107/107 条已签名（kind=todo 欠账 0 条；登记可退役 0 条）`，
分类 `other-suite 87 / by-design 12 / needs-fixture 8`，`--gate` EXIT=0。

## 9. 项 D：陈旧登记与文档断言逐条订正（每条都回代码核过）

| 文档位置 | 原表述 | 实测事实 |
|---|---|---|
| `switch-catalog-2026-10-05.md:10` | `report.designer` 为"M1 登记态（端点消费 M2 接入）" | 守卫 `ensure_designer_write` 在 `report_dataset_service.rs:213`，被报表数据集 5 处 + 流程定义 4 处**生产码**调用，另有 `integration_tests/flow_definition.rs` 关闭态用例 |
| 同 `:36` | "`[upload].backend` … s3 档零测试（需 MinIO，登记）" | `src/storage/s3.rs:969` 真实 HTTP 往返含签名校验，`:1100` live 探针按 TCP 可达性自动跳过 |
| 同 `:40` | 引用 `db/pool.rs:52 sqlx_logging` | 真实站点 `:67`（行号漂） |
| `ZERO-DEPENDENCY-DEPLOYMENT-PLAN-2026-10-01.md:166` | "定时 GC（复用 scheduler 内置任务范式）" | 落地为 `shared_store::gc` 自己的 interval loop，`gc.rs:12-16` 写了不复用的理由（故障面合并 + cron 粒度） |
| 同 `:224` | "local 档 sys_shared_kv/sys_token_revocation 过期行 GC 周期" | GC 只清 `sys_shared_kv` + `sys_shared_lock`（`gc.rs:74-76`）；`sys_token_revocation` 由每日 04:30 任务清 |
| `deploy/README.md:641` | "`/ai/chat` 与 `/ai/replay` 共用同一闸"（读起来像两者都调模型） | 共用闸属实（两者都占推理额度），但 replay 不调 LLM；补了一句"为什么不调模型也要占额度" |
| `stepby-vue/docs/performance.md:158` | "属本地回归工具（不进 CI、不进 devDeps）" | 本体常驻 `run-gates.py`（`perfthrottle`），根仓 `ci.yml` 跑其 `--selftest`；根仓无远端 ⇒ 真正每天在跑的是 run-gates。已改写为"载体三条 + 退出码三态" |
| `src/handler/sys_oauth_handler.rs` unbind 的 utoipa 注记 | `400 = provider 非法或未绑定` | "未绑定"实际 404（`ServiceError::not_found`），400 只在参数缺失/不可反序列化时出现；已拆两条 |
| `quality-batch-82-2026-10-21.md:673` | "N-24 TOTP 锁定态返回 400 而非 429" | 那是 b82 时点的诚实观察，b83 已改成 429 + `Retry-After`（`totp_handler.rs:222`/`:391`，用例 `totp.rs:333`）。**历史台账按批次冻结，不改正文**，本批在此登记"已被 b83 结案" |

另有三处是"数字抄在文档里"造成的漂移，一律按工具自打口径刷新（AGENTS ⑳ 那条锁的存在理由）：
`endpoint-coverage` 自检 53 条 ⇒ **62 条双向**；`request-storm` 自检 15 组 ⇒ **17 组**；
登记表断面 "136 条 / todo 18 / other-suite 94 / needs-fixture 12" ⇒ "107 / 0 / 87 / 8"。

## 10. 复验与基线（收口实测）

**权威轮断面**：后端为本批重建的 exe（`cargo build -j 4` 于源改动与 `cargo fmt` 之后，
`STEPBY_BACKEND_LOG=stepby-axum/logs/b85_r2.log`，启动 `2026-10-22T06:17:16Z`），
四个浏览器入口段段预检"产物新鲜且服务即产物"。收口窗口 = **06:17:00 → 08:35:00 UTC**
（起点取后端那一次启动，终点取 a11y 收尾；理由与配方见 `RUN-RECIPE.md` §3.89）。

| 判据 | 本批实测 | 与上一批 |
|---|---|---|
| 主套件六段 | `190+222+344+223+139+150 = 1268` / ❌0 / 六段 EXIT=0 | 与 b84 逐段同数 |
| 主套件全量单轮 | **1263 / ❌0 / 8 SKIP**（`_logs/_main_b85_full.log`，`.exit`=0） | 与 b83 的 1263 同数；六段−单轮 = 5 = F0 每段各跑一次 |
| deep-e2e 全量单轮 r2 | **91 模块 / 1345✅ / ❌0 / 32 SKIP / 2920.3s**，判定行 `1345+32+0 = 1377` 轮内自洽，`modulesPlanned=modulesAttempted=91`、零判定模块 `[]` | 与 b84 的 1345/32 **逐数相同 ⇒ 本批 deep 零漂移** |
| 两轮逐条差集 | `_deep_b85_full.log`(r1) vs `_deep_b85_r2.log`：翻转**恰 2 条**（M30 i18n、M31 控制台错误），另有 2 条"仅 r2"（M30 因停顿没执行到的两条）⇒ 判据集合 1375→1377 的差完全由这两条解释，**无其它"同判据两轮结论不同"** | r1 的那 2 条失败已定性为主机整机停顿（§14），单独复跑 M30 8✅ / M31 13✅ |
| a11y 全站 | 56 路由 / PASS=560 / FAIL=0 / EXIT=0（逐路由求和 56 行 = 560 = 汇总行，求和前剔除同形的 `总计：` 行） | 同数 ⇒ 清单零漂移 |
| 后端日志判据 | **窗口内 2840 条记录** / WARN 92 + ERROR 1 / **已登记 93、未登记 0、非 tracing 行 0、整机停顿 0**；允许表 20 条本轮逐条命中（退役 1 条）。⚠ 这一行原先写的"2852 条"是**全文件**计数——判据的统计量当时没过窗，收口后后端继续写日志会让同一个窗口每次跑出不同数字，已连判据一并修（§18） | 新增一条导出慢语句登记（§10.2） |
| 失败操作判据 | 933 条操作 / 154 条失败 / **未登记 0**；允许表 84 条本轮逐条命中（退役 3 条） | 见 §10.3 |
| 出站风暴 | 230 端点键 / 总 6746 次 / 分母 1678 导航 / **无退步**；5 条已声明轮询本轮全部命中；基线口径升 `density-per-nav-endpoint-v2` 并与本轮同批重建 | 见 §15 |
| 写端点触达 | 写路由 197 条 / 触达 105 种 / 未触达 **107 条全签名（kind=todo 欠账 0）** / 基线 107→107、消 0 新增 0 | todo 欠账从 b84 的 18 清零是 b85 §8 的结果 |
| 点击落地 | deep 9 条 / 1 条未救回 / 3 类形状（已登记 1、未登记 0）；main 0 条；两路断面相差 1.4h（< 8h 闸） | 见 §16 |
| 后端 lib tests | **1662 passed / 0 failed / 1 ignored**（`running 1663`，ignored = 活库方言 smoke），138.07s；`integration_tests::` 子集 **328**（按 `^test integration_tests::` 行数数出，与 `--list` 同集合）。⚠ **本行随后被 §19 推翻一半**：`libtest` 在提交后复跑里红了 5 条（并发假失败），修完后终值是 **1665 passed / --list 1666 / 子集 331**（+3 = `env_discipline` 新锁），并且那一轮记的"cargo doc EXIT=0"**当时并无实测支撑**（见 §19.2） | 逐条对账本轮与 `_tmp_b84_libtest.log` 的 `… ok` 名字集合：**新增 44、消失 0**（config_paths 11 + shared_store/gc 6 + pwd_expire_policy_backfill 6 + ai_history_http 4 + sys_config_service 3 + crypto 2 + sso_service 2 + integration_tests::shared_store_gc 2 + oauth_unbind_http 2 + api_contract_guard 2 + settings 2 + sso 1 + i18n_keys 1）。⚠ 那份旧日志解析出的名字数是 **1618**，与 b84 台账记的 1628 不同源（差 10 属该次运行的日志截断/解析口径），⇒ **总数一律以本轮实测 `--list 1663 / passed 1662` 为准**，44 这个差只用于证"消失 0" |
| 其它 crate | migration **12 passed**、governance **16**（独立零依赖） | 同 |
| 前端 | vitest **107 文件 / 1299 例** 全绿、`vue-tsc` 与 eslint 无错 | 与 b84 同数（本批未动 `src/**`） |
| `run-gates.py` 全量 | **PASS 64 / FAIL 0 / UNRUN 0**（共 64，447s；这是 §18 判据修完后的**收口复跑**，凭证行数 64、`EXIT=` 非零 0 条由 `grep "^--- .* EXIT=" \| awk` 逐条回数，不采信汇总行）——含 `fmt`/`clippy`/`libtest`/`migtest`/`vitest`/`vuetsc`/`eslint`。**同一次复跑把"窗口内 2840"这条钉死了**：日志文件此刻已长到 3153 行（窗口外 313 条），窗口内计数与更早那次跑出 2852 全文件计数的时刻**仍然是 2840**，与 `awk` 独立统计逐字相等。⚠ **本行的"全绿"随后被 §19 推翻**：提交后再复跑一次就红了 `libtest`（并发假失败），终值见 §19.3（65 把 / 423s） | 上一轮曾 5 FAIL + 1 UNRUN，全部关闭（§14–§18） |
| 深度轮信息捕获 | 失败请求 18 条逐条为负路径（401 未带 token、403 越权、400 重复编码/伪图/已发布版本、404 不存在 ID、429 TOTP 锁定…）；部分失败响应 0；被吞异常 0；工具自曝 0 | 同口径 |

### 10.1 为什么必须重跑一轮（而不是"把 r1 的 2 条失败解释掉"就收口）

r1 那一轮里 37.7 秒的整机停顿污染的不只是两条用例：**日志判据的断面、oper_log 的窗口、
风暴基线的分母、点击落地的两路断面全都取自那一轮**。按 §14 的新判据，r1 断面直接判 UNRUN；
而 storm/endpcov 的基线若拿 r1 重生成，就是"把被冻结拉长过的 36 秒里的采样面签成基线"。
所以收口动作是**重建后端 + 新日志文件 + 重跑两套件**，不是刷新数字。

### 10.2 允许表新增的一条，与它差点被写成的样子

`slow statement` 的登记第一次写成 `FROM "sys_audit_change" ORDER BY …`——**对真实日志永不匹配**
（日志里 `db.statement` 的引号是 `\"` 转义形态）。这种条目的危害不是报错，而是"登记了却永远用不上"：
下一轮它被自己的未命中判据退役掉，而人以为豁免还在。现条目按实测形态写，并配两条对照组
（同表带 WHERE 的分页列表、`sys_oper_log` 的慢语句）**必须不命中**，防它退化成"任何慢语句都放行"。

### 10.3 三条未命中逐条回库定性后才退役

未命中对账（b85 项 F）本轮报出 3 条，逐条查 `sys_oper_log` 后的结论**并不相同**：

1. `POST /system/backup/self-export` + `HTTP 403` + `没有权限访问该资源`：**形状不可达的重复条目**。
   该路由的权限拒绝由中间件在写出响应体之前落库，`error_msg` 存的是
   `权限拒绝：缺少所需权限 system:backup:export` 且 `json_result` 为空——表里**另有一条**按这个真实形状登记的条目，
   本轮正是它命中。删的是重复，不是保护。
2. `totp/verify` + `HTTP 400` + `绑定会话已过期…`：i18n 键 `totp.pending_expired` 真实存在、分支可达，
   只是本轮压测路径拿到的是 `code_invalid`（另一条条目已覆盖）。属"设计内信号本轮没发生" ⇒ 按规则撤销，
   若下次再出现会以未登记红回来重新取证。
3. `totp/verify` + `HTTP 422`（`until=2026-10-20 22:20`）：日落豁免到期，历史缺陷形态（请求体缺 `secret`）
   已修 ⇒ 退役，这正是 `until` 的设计用途。

把这三条混成一句"本轮没出现，退役"是可以的（动作相同），但**结论不同**：第 1 条说明表里有虚条目，
第 2 条说明判据覆盖的是偶发分支，第 3 条说明历史豁免按时出清。台账只写动作不写定性，下一批就没人知道
该去查重复条目。

## 11. 悬挂提交核对

- **三仓 HEAD 与根仓记录的指针一致**（提交前实测）：根 `14afe02` 记 `stepby-axum=13a6809`、`stepby-vue=df68e5d`，
  两个子仓 HEAD 正是这两个值，`git diff --submodule=short` 只报 `-dirty`（本批未提交的改动），
  不存在"文档写了但子仓没提"或"子仓提了但根指针没跟"的悬挂。
- **本批改动全部在工作树**，收口按 `stepby-axum` → `stepby-vue` → 根仓（含指针）三段提交，
  最后 `git status` 必须回到干净（唯一例外见下条）。
- 门禁扫描会把 `docs/optimization/tenant-audit.{json,md}` 的 `generatedAt` 重写、并把采集面
  `598 → 604` 写进去（b85 新增 6 个生产/测试文件），候选仍 8 条（R6=1、R8=7）零新增 ⇒ 这两份一并提交，
  属 b83 N-32 已登记的常态脏工作树，不是遗漏。
- **推送不在本批范围内**：根仓 `git remote -v` 为空 ⇒ 根 `ci.yml` 从未在任何平台执行过；
  两个子仓 `main` 分支未配 upstream，`github/main`、`origin/main` 的已抓取引用分别落后 18 / 16 个提交
  （历次批次累积、非本批引入）。推送需用户明确指示，本批只落提交。

## 12. 本批新增 N 项

### N-1（b86 项）参数页三个死键收口：`sideTheme` 变真旋钮，另两行退役

见任务台账 #34 的完整接线点清单。要点：键名是 `sys.index.sideTheme`（不是 `sys.ui.sideTheme`）；
`governance/src/lib.rs:280-282` 的 §5.23 早已把三键"退出注册表、数据保留"，
**当时只做了注册表那一半**，参数页三行仍可见可编辑而零消费者——正是开关规范 §5.15-5.17
定义的假入口。真旋钮只做 `sideTheme`（`Coverage::Free` 的定义原文就是"值本身无有序档位，如主题名"），
`sys.index.skinName` 与 `sys.login.background` 走一次性窄迁移 DELETE（禁止挂启动兜底），
连带必须同步改 F72 的覆盖载体、`sys_config_dict` 集成断言、`response_cache.rs` 键清单与 demo 种子行。

### N-2 参数值域校验的结构缺口（登记，暂不立案）

`governance` 的 `is_known_mode` 有零个生产调用点，而 `test_configs_have_no_modes` 明令参数项
不得带档位 ⇒ 注册表**结构上无法**承担"参数值域"校验。现状是 `sys_config` 保存路径把任意字符串
写库（`sys_config_service.rs:742-744`），只有治理列受注册表约束。N-1 的 sideTheme 白名单因此
只能做在 service 层纯函数里，成为**第二套值域规则**。要么给 `Item` 增一个与 `modes` 不同的
`value_domain` 并改那条锁的理由，要么把"参数值域"正式定为 service 层职责并写进开关规范——
这是设计选择，需单独立批（涉及十余处消费点）。

### N-3 `include_str!` 这类宏名尾缀会污染按字面匹配的正则

`integration_tests/i18n_keys.rs` 的 `tr!` 提取器把 `include_str!("settings.rs")` 里的
`tr!("settings.rs"` 当成一个 i18n 键，于是"zh-CN.yml 缺失 key: settings.rs"——
本批自己写文本锁时踩中（见 §13）。已锚定前缀（行首或非标识符字符）并补四支双向用例。
纪律：**任何按字面匹配的扫描器都要问一句"这个名字还出现在哪个更大的 token 里"**。

## 13. 本批顺带修掉的静默形态（小而真实）

- `auth_service.rs` 的两处 `CaptchaVo` 构造把 `captcha_enabled` **重述成字面量**：
  一旦分支条件与字段值分叉（分支关了却还写 `captcha_enabled: true`），前端拿到的就是假开关。
  改成字段简写，使二者不可能分叉（编译器保证，不靠注释）。
- `settings.rs` 的 `gc_interval_secs` 文档补上"0 = 关闭 / 区间夹取 / local 档专属 / 启动只读"，
  并把 redis 档不建闸的理由写进注释（避免下一批"顺手给 redis 档也加个 GC"）。

## 14. 项 G：整机停顿不得登记成"设计内"（后端日志判据的第三种结局）

**取证在先**（`stepby-axum/logs/b85_r1.log`，本批全量 deep 轮）：

- 日志在 `05:11:30.103210`（调度器 alertEvalTask 跳过）之后**整整 37.7 秒一个字都没有**，
  到 `05:12:07.861232` 才继续；其间连每 1.6 秒一对、完全不碰数据库的
  `WebSocket 连接建立/关闭` 也停了。
- 恢复瞬间 **4 毫秒内**同时冒出 7 条：`auth 闸门查询超时（fail-closed）`×1、
  `Redis 黑名单/pwd_ver 查询失败（fail-closed）`×1、`WebSocket 黑名单查询失败 … Connection pool timed out`×1、
  `response failed … 503`×3（latency 分别 36245 / 35176 / 33488 ms）、`slow statement … elapsed=36.25s`×1。
- 测试侧同一窗口同形状：`[05:11:36] ❌ M30 i18n: 切换到英文` → `[05:12:06] safeGoto 第 1 次导航超时 30000ms`，
  M31 报 `net::ERR_NETWORK_CHANGED` ×5。**客户端与服务端同时冻住**。
- 决定性的一条：闸门自己写的是 `tokio::time::timeout(3s, …)`（`src/middleware/auth.rs:96`）。
  如果定时器在推进，三条请求会在各自起点 +3s 的**不同时刻**被拒；实测三条挤在同一毫秒冒出来，
  且 latency 恰好等于"各自起点到恢复点"⇒ **停顿期间定时器不推进** ⇒ 异步运行时整体没被调度。
  这不是连接池、不是慢 SQL、不是我们的代码路径。
- 收尾核对：M30、M31 在同一产物上单独复跑分别 8✅ / 13✅ 全绿。

**为什么三条出路里只有"UNRUN"是诚实的**：

1. 登记进 `backend-log-allowlist.json`？那张表的语义是"这条**设计内**失败会发生"。
   把一次主机级冻结签成设计内，等于给"用户真实收到 503"配一个永久豁免——下一次真出 503 也被这条洗掉。
   这正是 AGENTS ⑯(c) 立案的那一型：**前置条件根本不成立的判据不是弱判据，而是每轮产出噪声的负资产**；
   按"允许表逐条带理由"走下去，下一步就是给一个不可能发生的分支编理由。
2. 判成 EXIT=1？报出来的话术是"未登记 7 条"，把人支使去补登记。错。
3. 判成 EXIT=2（本轮不作数）：既不是通过，也不是缺陷，而是"这一轮证明不了任何一侧"——
   与 ⑥"没跑 ≠ 干净"、⑨"口径闸先于内容闸"同一条纪律。

**落法**：`detectStalls()` 用日志自己作证的两条硬事实，不取"看起来像"——
(a) 恢复瞬间的记录自带 `latency=N ms` 且 `N ≥ 0.8 × 停顿长度`（这条请求**横跨**整段停顿）；
(b) 恢复瞬间 2 秒内成簇（≥2 条）超时/fail-closed 族。
gap 用**全部级别**量（冻结时什么都不写），证据只看 WARN/ERROR。命中即 `[FATAL]` + EXIT=2，
并**跳过**未登记/未命中两张清单（否则报出来的还是那句把人往错方向支使的话）。

**阈值参与判定，不得"看谁都像"**：自检新增 6 条反脆弱——无停顿的同样三条 ERROR 必须照常判未登记、
gap 之后 2 秒以外才出现的超时行必须照常判、孤零零一条超时行不足以定性、19 秒静默不触发、
长时间空闲但没有任何 WARN/ERROR 不得报、窗口外的静默不得算进本轮。
`--selftest` 27 条 ⇒ **38 条双向**；真实日志实测 `--gate EXIT=2` 并打印
`⏸ [整机停顿] … 静默 38s，恢复瞬间 7 条`。

**本批的处置不是"重跑一次就完了"**：r2 权威轮（§10）要求主机无并行负载。
`cargo` 与浏览器套件同时在跑是本形状的已知放大器（AGENTS 测试门禁全景"运行前置"那条：
可用内存 <2GB 换页会放大 auth 闸门超时造成环境性假失败），本轮实测空闲内存 6.25GB、
跑批期间零并行编译，正是为了把这一支的证据面干净地拿回来。

## 15. 项 H：近零密度上的相对容差是噪声放大器（出站风暴退步的绝对下限）

**取证**：`request-storm.mjs --gate` 本批报 13 项退步，逐条形如

```
· GET /tool/help 基线 0.01 → 本轮 0.02：密度增幅 0.00 > 基线 0.01 × 0.25
```

打印里的"增幅 0.00"与阈值"0.0025"自相矛盾——比较用的是未截断值，显示用的是两位小数。
按**r1 断面**分母 1624 次导航折算，这条真正在说的是"某个页面多访问了一次"。
这批被点名的 13 个键（`/tool/gen`、`/tool/help`、`/tool/shortcuts`、`swagger-ui` 静态资源…）
次数只由"这一轮访问了几次那个页面"决定，与请求风暴无关：**相对容差在 0.01 量级上是整数噪声放大器**。

**修法不是放宽数字，而是给退步加第二条腿**：`grew > b × tol` **且** `grew × 分母 ≥ MIN_STORM_REQUESTS`（25 次/轮）。
取 25 的依据与 `NEW_DENSITY_FLOOR` 同源——合法波动是个位数，真风暴一上来就是几百次（本轮总请求 6524，
单键 25 次 ≈ 0.4%）。参数写进基线 `minStormRequests`，并由 `assertBaselineShape` 与 `tolerance`/`newDensityFloor`
一起逐条与代码常量核 ⇒ **换判据必须与重生成基线同批**，旧基线缺这一项一律拒绝比对（实测 `[FATAL]` EXIT=2）。

**判定与显示必须同源**（AGENTS ⑯(a)）：凭证行改为打未截断密度与可核对的"整轮多几次"——
`每导航 0.0300 → 0.1300（整轮多 100 次 / 分母 1000 导航）`，并在自检 ⑲ 里同时断
"必须出现 0.0300 → 0.1300 / 多 100 次"与"不得再出现 `增幅 0.00 >` 这句自相矛盾的话术"。

**低于下限的相对翻倍不静默吞掉**：`stormScan()` 一次扫描产出 `regression` / `below-floor` 两类，
`--gate` 打一行 `ℹ 另有 N 项相对翻倍但整轮增量 < 25 次`，比较式与留痕共用同一次扫描
（两份实现必漂）。哪天真涨成风暴，前一天的记录就在这里。

**双向**：⑱ 下限正反 + "把下限调成 0 ⇒ 两条都报"的对照组真受约束；⑳ 纯 API 动作（`navs=0` ⇒ 分母取
`max(1,0)`）同受约束；⑲ 显示同源。`--selftest` 17 组 ⇒ **20 组双向**。
夹具 `⑯` 的两条量被同步放大（原来"多访问一次 http-debugger"在新规则下根本不算退步，
那一组判的是签字通道的接线，不是下限）——**改判据时凡是拿它做对照的夹具都要重算它相对阈值的位置**，
同 b82 那条"第一次变异 +1h 没红"的教训。

## 16. 项 I：两路输入必须来自同一批（点击落地判据的断面对账）

**取证**：`click-failure-audit.mjs --gate` 本批实测打印

```
输入 [deep] … 断面 2026-10-22 04:51:37.672 ~ 05:39:58.558 / 探针 OK
输入 [main] … 断面 2026-10-21 18:27:40.851 ~ 18:57:53.870 / 探针 OK
⇒ 通过
```

两路相差 **11.2 小时**，而"main 0 条失败"是上一批那轮的记录。成因是采集侧的既定设计：
分段跑批只写 `main-clickfails.incremental.json`，主文件留给全量单轮 ⇒ 只要本批没跑全量单轮，
这一侧就**从来没有被 judge 过**，而结论里完全看不见这件事。与 ⑩"基线读自己的旧断面"、
⑯(b)"跨轮断面算 delta"是同族第三面：前两次都是聚合数字，这一次是**把昨天的零失败当今天的证据**。

**修法 = 加闸，不是补数字**：两路断面跨度超 `BATCH_SPAN_HOURS = 8` ⇒ `FATAL` + UNRUN，
并在文案里点名判为陈旧的那一路与它需要的动作（"重跑一轮全量单轮 main 套件"）。
阈值单独成常量并写清依据：一批收口的实测顺序是六段主套件(~35min) → 全量单轮(~30min) →
全量深度(~50min) → a11y(~5min)，b83/b84 两批的收口跨度分别是 3.5h 与 4h；8h 给的是"同批内先后"的余量。
单路输入**不得**触发这一支（否则"缺一路"会被报成"断面不对"，指错方向）——由 ㉑c 钉住。

**双向**：㉑ 真实事故形状必须 UNRUN；㉑b 相差 3h 的同批断面必须放行；㉑c 单路不得触发。
`--selftest` 24 条 ⇒ **27 条双向**。

## 17. 项 J：生成物比对从逐字节改成键集（`cfgparity` 每次提交后必红）

**取证**：门禁扫描里 `cfgparity` 与 `cfgparitygate` 两条红，报的是

```
行 171: 文件里 'pub const OPEN_CONFIG_PREFIXES: &[&str] = &["features"];' ≠ 重算 '… = &['
行 172: 文件里 '' ≠ 重算 '    "features",'
```

即 `--emit-schema` 每行一项，而 `cargo fmt` 把能放进 100 列的数组折成一行 ⇒ committed 生成物与
重算文本**永远不等**。处置提示写着"重生成后一并提交"，可照着做完下一次提交又被折回去——
**判据绑在格式化器上**（AGENTS ④"判据自身不得与环境耦合"在这里的新形态：环境是工具链）。
短数组（≤2 项）恒红、长数组恒绿，等于"配置面漂了没人知道，排版变了全员知道"。

**修法**：比较对象从整份文本改为**两个常量的字符串项集合**——
`parse_schema_lists()` 读回 `KNOWN_CONFIG_PATHS` / `OPEN_CONFIG_PREFIXES`，
`schema_drift()` 判三件事（缺项、多项、重复项），`--check-schema` 与自检 ㉓ 共用这一份纯函数。
采集面三条反脆弱一律 fail-closed：解析不到常量 ⇒ `[FATAL]`（不得把空字典当"一致"）、
已知路径 `<60` ⇒ `[FATAL]`、文件不存在 ⇒ `[FATAL]`。

**写判据的过程自己也受同一条纪律约束**：第一版 `parse_schema_lists` 的正则写成 `&[&str]`，
而 `[...]` 在正则里是字符类 ⇒ 真实文件也解析成 `{}`，`㉓b` 的明细直接打出 `实得折行解析 {}`。
如果没有那条"解析不到常量必须 FATAL"的闸，这一版会静默恒绿。已改为 `&\[&str\]`，
并保留 ㉑㉓f 这条"空字典不得当真值"的反证。

**双向**：㉓ 真实生成物键集必须等于结构体重算；㉓b 同一键集被折行必须判等；
㉓c 折行文本里真少一个键必须判漂移（防修法退化成"一律判等"）；㉓d 结构体新增键而生成物没跟上必须点名
（这一支正是运行时把新旋钮报成"拼错的键"的形态）；㉓e 重复项不得被集合差洗掉；㉓f 采集面坏了走 FATAL。
`--selftest` 41 ⇒ **46 条双向（合成 41 + 真实正控 5）**——条数仍由脚本自打。

**变异证伪**（改在被真正执行的那份文件上）：从 `config_schema.rs` 删掉 `"webauthn.rp_id",` 一行 ⇒
`--check-schema EXIT=1` 并点名 `KNOWN_CONFIG_PATHS 结构体里有、文件里没有…['webauthn.rp_id']`；
还原后 `diff -q` 逐字节一致、`--check-schema EXIT=0`。再跑一遍 `cargo fmt` ⇒ 那一行又被折成一行，
判据照常绿（这正是这次修改要买到的东西）。

## 18. 项 K：统计量也必须过窗（后端日志判据的"记录 N"每次跑都不同）

**取证**（收口复跑，判据本身还没改的时候）：同一份 `logs/b85_r2.log`、同一个窗口
`06:17:00 → 08:35:00`，`--gate` 两次分别打 **2852 条**与 **3137 条**记录，而
"未登记 0 / 非 tracing 行 0 / 停顿 0"的结论一个字没变。差的 285 条全部晚于 08:35——
**后端在收口之后还在往同一个文件里写**。查 `parseLog` 的消费方才看清成因：窗口只喂给了
`classify`（WARN/ERROR 扫描）与 `detectStalls`（停顿），而打印与判定用的三个量
`记录 N`、`级别直方图`、`非 tracing 行`直接取 `parsed.records.length` / `parsed.unparsed.length`，
是**整份文件**的计数。

两个后果分属两类，都得修：

1. **文档抄住的数字一直在动**（§10 表里那行"2852 条记录"就是这么写歪的）。
2. 更坏的一支：`unparsed` 参与判定（`bad = unknown + unparsed + unused`）。于是**下一轮**
   后端启动时崩在 stderr 的一条裸 panic，会把**本批**那次收口判红——这与 §14 刚立的
   "窗口外的静默不得算进本轮"是同一条纪律的反面：静默不能算进来，裸行同样不能。
   收口之后才发生的失败，既不该由本轮负责，也不该被登记进允许表。

**修法 = 一个过滤器，三处共用**：新增 `withinWindowTs(ts, {sinceMs, untilMs})` 与
`filterWindow(list, win)`（records 与 unparsed 都带 `.ts`，两份实现必漂，同 `dataset-window.mjs`
那条纪律），`classify`/`detectStalls` 的内联比较一并收敛过去。`detectStalls` 额外要求
`Date.parse` 可解析——gap 是减法算出来的，`NaN >= 20000` 恒 false，一条定不了位的记录会**静默**
漏判停顿；而裸行那条路径反过来要求"定不了位 ⇒ 算窗口内"（宁可多判一条红，也不能让真 panic
因为没时间戳而被筛掉）。同一个 helper 在两处取相反的第二条件，是刻意的，注释里写清了各自理由。

裸行的时刻从哪来：它自己**没有**时间戳（这正是抓它的特征），所以 `parseLog` 让它继承
"前面最近一条 tracing 记录"的时刻。日志按时间顺序写，这个近似足以把裸行归到正确的窗口；
文件最开头、任何记录之前的裸行 `ts=null`，按窗口内计。

**输出改为**：`窗口内记录 2840 / 级别 {INFO:2747,WARN:92,ERROR:1}（全文件 3153 条，窗口外 313 条不参与判定）`
——窗口内是判据视野，全文件留给排障，两者同屏就不再有人拿后者去对文档。
"日志为空"与"日志非空但窗口内什么都没有"也分成两条文案（前者的动作是查产物，
后者是查时间串抄反了方向），两者都是 EXIT=2。

**独立复核**：修完后窗口内计数 2840 与判据外的 `awk` 时间戳逐行统计**恰好相等**（同窗口、同文件）。
这一步不能省——判据自证自，与"基线读自己的旧断面"是同族。

**双向**（`--selftest` 38 ⇒ **46 条**）：窗口外 INFO 不得进计数、窗口外 ERROR 不得进直方图、
窗口外裸行不得判红、**对照组**把窗口挪到裸行之后必须计入（防修法退化成"裸行一律排除"）、
定不了位的裸行必须算窗口内、窗口内零记录必须与"日志为空"分文案、
`classify` 的 `scanned` 与 `filterWindow` 同口径。

**变异证伪**：把 `filterWindow` 改回 `return list` ⇒ 自检 4 条同时红（含那条对照组），
且真日志上的 `--gate` 当场把"窗口内记录"打成 3152（全文件数）。还原后 `SYNTH_OK 46 条`、
`--gate` 回到 2840 / 未登记 0 / EXIT=0。

§10 表里那行随之订正为**窗口内 2840 条**（原来记的 2852 是当时全文件计数，
它当时就比窗口内的真值多 12 条）。

## 19. 项 L／项 M：提交后复跑抓到的两件事（一件是真缺陷，一件是"门禁没有本地载体"）

§18 之后按纪律又跑了一次全量门禁做收口终值。这一次 `libtest` **红了**（`EXIT=101`，5 条集成用例失败），
而同一份代码在几十分钟前的那次全量里是 64 把全绿。两件事由此挖出来，都不是"重跑一次就过了"的问题。

### 19.1 项 L：`.env` 是逐行写进进程环境的，读到半份就把并行用例洗红

**取证链**（顺序不能倒，否则结论站不住）：

1. 5 条失败里 3 条是 `login 业务码应为 200 … {"code":401,"msg":"用户名或密码错误"}`，2 条是行数对账
   （`租户 A 只能看到本租户 1 条：left 2`、`应登记 1 条锚点：left 4`）。
2. 单线程复跑那 3 条 ⇒ 全绿。换一组同模块用例、`--test-threads=20` 连跑 3 轮 ⇒ 第 2 轮红一条
   **不同的**用例。⇒ 结论不是"这 3 条用例坏了"，而是**绿红由并行度决定**（AGENTS ④ 禁止的形态）。
3. 抓失败用例自己的输出块（`cargo test` 的 `---- <test> stdout ----` 是按用例归属的，
   而夹在 `test … ok` 之间的裸 WARN 行**不是**——并发 20 线程时按时间邻近去归因会把别人的日志
   算到这条用例头上，这一步差点把人支使去查"租户闸门为什么拒绝 tenant 9001"）。
   块内第一行就是硬证据：

   ```
   panicked at src\integration_tests\mod.rs:305:10
   加载 config/config.toml 失败…: SSO_ENABLED=true 时必须显式配置 SSO_ISSUER（https URL）
   ```

**根因**：harness 把 `dotenvy::dotenv()` 排在 `Settings::from_file()` **之后**。`dotenvy` 逐行写
环境变量，`from_file` 在同一条语句里读环境并做 fail-closed 校验。本机 `.env` 里
`SSO_ENABLED`（第 36 行）先进环境、`SSO_ISSUER`（第 38 行）后进，于是并发中有用例正好读到
"`enabled=true` 而 `issuer` 还是空默认值"的中间态 ⇒ 装载在 `from_file` 里就抛 ⇒ 该用例连应用都建不起来，
表现为后续登录断言失败。本进程**第一个**用例看不到 `.env`（恒绿），后面的用例看到的是"全"或"半"——
这一条还顺带解释了为什么"同一份代码两次全量，一次全绿一次红"。

**修法**（`src/integration_tests/mod.rs`）：`JWT_SECRET` / `CONFIG_ENC_KEY` 的注入与 `dotenv()`
全部收进一个 `static TEST_ENV: Once` 的 `call_once` 块，并排在 `from_file` **之前**。
`Once` 的语义是后到的线程**阻塞等装载完成** ⇒ 读侧只会看到"全有"或"全无"，不存在中间态。

**顺带抓到的同一族两处**（`cargo test` 不红，因为它们的值恰好也能工作）：
`scim.rs` / `scim_groups.rs` 在 `scim_ctx()` 里 `set_var("SCIM_ENABLED"/"SCIM_BEARER_TOKEN")`——
而 harness 早就统一给了（`mod.rs` 里 `settings.scim.enabled = true` + 同一个 token），这两处是
**纯冗余**，代价是把档位写进进程环境给所有并行用例；`totp.rs` 更直接：它写的
`CONFIG_ENC_KEY` 与 harness 写的是**两个不同的值**，注释还声称"全部测试写入同一常量，无实际竞争"
（事实与注释相反）。谁后写谁生效 ⇒ 一个用例用 A 密钥加密的 TOTP secret，下一个用例起的应用实例
可能拿着 B 密钥去解。⇒ 三处全部删掉，档位一律走 harness 的 `configure`/钳制通道（AGENTS 开关规范⑧）。

**新锁**（`src/integration_tests/env_discipline.rs`，3 条）：进程环境改动站点必须全部落在
`TEST_ENV.call_once` 块内（`dotenvy::dotenv` / `env::set_var` / `env::remove_var` 三个模式，
用 `concat!` 拼装免得判据抓到自己源码），且 `Settings::from_file` 必须排在块**之后**；
采集面用 `prod_files` 同一份掩码管道（注释置空、行号不错位）+ `require_volume` 体量下限；
被禁形态的合成双向各一条（含"没有块时不许放行任何改动"的反证）。
**变异证伪**：把 `dotenv()` 挪回块外（复现修复前的顺序）⇒ `mod.rs:316 在装载块之外改动进程环境` 点名并
`FAILED`；还原后 `diff -q` 逐字节一致、3 条全绿。

**修完的实测**：同一组用例 `--test-threads=20` 连跑 **8 轮 0 红**（修复前 3 轮里红 1 轮、6 轮里红 1 轮）；
全量 `cargo test -j 4 --lib` **两轮连跑** `1665 passed / 0 failed / 1 ignored`（`--list` 1666，150.1s / 136.4s）。
`integration_tests::` 子集 328 ⇒ **331**（+3 = 本锁），消失 0。

### 19.2 项 M：`cargo doc` 写在 AGENTS 里，但本地没有任何载体

复跑时顺手把 AGENTS 那行"RUSTDOCFLAGS=-D warnings cargo doc 全部 EXIT=0"当成既有事实，**真跑一次**才知道
它红了：`src/shared_store/gc.rs:69` 用 `[`gc_sql_predicates_match_reader_side`]` 指向本模块
`#[cfg(test)]` 里的用例名，rustdoc 解析不到私有测试项 ⇒ `unresolved link` + `EXIT=101`。
这条断链是本批 项 C 写 GC 时引入的，已经跟着 `03f850b` 进了历史。

为什么一直没被抓到：b70 把这条门禁写成**根仓 CI 步骤**，而本根仓 `git remote -v` 为空 ⇒ 那个 job
从未在任何平台执行过；`run-gates.py` 里也没有它。于是 AGENTS 的"0 警告"是**没有生效路径的承诺**
（本批 §7、AGENTS ⑩/⑮ 立过的同族第四面：写在文档里 ≠ 判据里）。两处一起修：

- 断链改为代码 Span（`` `gc_sql_predicates_match_reader_side` `` + 补一句"本模块 `#[cfg(test)]` 用例"，
  读文档的人仍能找到它）；
- `run-gates.py` 新增 `docgate`（`cargo doc --no-deps --document-private-items`，
  `RUSTDOCFLAGS=-D warnings` 经新增的 `GATE_ENV` 通道单独给，不污染其它 cargo 门禁，且把 env 写进日志留痕）。

**cargo 缓存不会把这条洗成恒绿**：实测先跑一次不带 `RUSTDOCFLAGS` 的 `cargo doc`（24.6s 重跑），
再跑 `--only docgate` ⇒ 仍然真跑 24.6s（`RUSTDOCFLAGS` 参与 fingerprint）——这条不是"恰好没警告"。
**变异证伪**：把断链改回去 ⇒ `docgate FAIL(101)` 并打 `unresolved link to gc_sql_predicates_match_reader_side`；
还原后 `diff -q` 逐字节一致、`docgate PASS`。

### 19.3 收口终值（提交后复跑，含 §18 与 §19 的改动）

| 判据 | 终值 |
|---|---|
| `cargo fmt --check` / `clippy -j 4 --all-targets -- -D warnings` | EXIT=0 / EXIT=0 |
| `cargo doc --no-deps --document-private-items`（RUSTDOCFLAGS=-D warnings） | **EXIT=0，rustdoc 0 警告**（新增本地载体 `docgate`） |
| 后端 lib tests | **1665 passed / 0 failed / 1 ignored**（`--list` 1666；两轮连跑同数；`integration_tests::` 子集 **331**） |
| `run-gates.py` 全量 | 修复前一次 **PASS 64/FAIL 0/UNRUN 0（447s）** ⇒ 提交后复跑 **FAIL 1（libtest 101）** ⇒ 项 L/M 关闭后 **PASS 65/FAIL 0/UNRUN 0（共 65，423s）**，65 条 `--- name EXIT=rc ---` 凭证逐条回数、非零 0（门禁数 64 ⇒ 65 = 新增 `docgate`） |
| 中间那次复跑的两条非绿凭证（都记下来，不事后抹平） | **`mdtable FAIL`** = §10 表里我插入的那句以一个竖线字符收尾，与原有第三列之间多出一个空单元格（该行 4 列 ≠ 表头 3 列）——守卫当场点名到行号；**`actgate UNRUN(EXIT=2)`** = 产物预检抓到"`exe` 编译于 06:17，而 `src/shared_store/gc.rs` 比它新 304 分钟"⇒ **这条判据按设计生效了**：我改了 `gc.rs` 的文档注释却没重建。处置不是放宽预检，而是 `cargo build -j 4` 重建 → 重启后端（新日志 `logs/b85_r3.log`，`/health` 自报 `version=0.3.0`、db/redis UP）→ 复跑：`action-inventory --gate` EXIT=0（406 动作 / 覆盖 100% / 逐页明细与基线完全一致），随后全量 65 把全绿 |

### 11.1 提交**之后**的悬挂核对（b83 §17 那条订正的再一次执行）

核对必须排在提交之后——排在之前核对的是"我打算提交什么"，不是"仓库里现在有什么"。

| 检查 | 实测 |
|---|---|
| 三仓工作树 | `git status --short` 行数：根 **0** / axum **0** / vue **0**（两份 `tenant-audit.*` 的重写已单独随批提交 `4c1c5bd`，属 b83 N-32 登记的常态，不是遗漏） |
| 根仓记录的指针 vs 子仓 HEAD | `stepby-axum=bf87fb8`、`stepby-vue=68715ee`，两个子仓 HEAD 正是这两个值 ⇒ 无"文档写了但子仓没提"、也无"子仓提了但根指针没跟" |
| 本批提交序列 | 根：`80d6896`（§1–§18 主体）→ `3490b67`（§19 订正 + 指针）→ `4c1c5bd`（审计产物）；axum：`03f850b` → `bf87fb8`；vue：`ec590dc` → `68715ee`。⇒ 本批每个子仓提交都被某个根提交引用，无孤儿 |
| 历次根提交的指针可达性 | 最近 6 个根提交记录的 12 个子仓 SHA 全部 `git cat-file -e <sha>^{commit}` 可达（含 `14afe02`/`9e4950f`/`c1c7c87`/`1c1d5a7`/`56c5409`/`19e2139`） |
| 提交后复跑（字节变了就要重跑） | vue 的 `lint-staged` 在提交时重排了 `RUN-RECIPE.md` ⇒ 对**已提交**字节复跑 16 把文档/扫描器门禁（`mdtable`/`heading`/`docnum`/`flagdisc`/`nclaim`/`pcdisc`/`assertscan`/`linkaudit`/`tenant`/`placeholder`/`cfgparity` 等）= **PASS 16 / FAIL 0 / UNRUN 0**，逐条 `EXIT=` 无非零 |
| 推送 | **不在本批范围**：根仓 `git remote -v` 为空 ⇒ 根 `ci.yml` 从未执行；两个子仓 `main` 未配 upstream，历史抓取的远程引用落后 16–18 个提交（历次批次累积、非本批引入）。推送需用户明确指示 |

### 19.4 权威轮断面与"重建后的 exe"之间的关系（不藏缺口）

§10 那批权威轮（main 六段 + 全量单轮、deep 全量单轮 r1/r2、a11y）跑在 **06:17 构建的 exe** 上；
本批在那之后对生产码的唯一改动是 `shared_store/gc.rs` 的**两行文档注释**
（`git show bf87fb8 --stat` 逐文件核对：其余五个文件全在 `src/integration_tests/` 下，不进产物）。
⇒ 没有行为差异，因此**不重跑** 50 分钟量级的 deep/main 全量轮——但也不是"口头说不用跑"：
把能检出漂移的那把浏览器门禁在当前 exe 上真跑了一遍（`action-inventory --gate`：406 动作 /
覆盖 100.0% / 逐页明细与基线完全一致 / EXIT=0），并在 §19.3 留下"`actgate` 曾因 exe 陈旧而 UNRUN、
处置是重建而非放宽预检"这条凭证。若那两行注释之外还有任何生产码改动，本节的结论就不成立，
必须重跑权威轮——这句话写在这里，就是给下一批人看的判据前提。
