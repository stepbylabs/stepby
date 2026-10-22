# 批八十四（2026-10-22）：把"接口字段恒假"变成真判定，以及判据自己的三处形状假设失效

> 立项输入是上一批遗留的五项（项 A–项 E）。本批的实际产出比输入多一族：**收口期被自己的
> 判据点名的四处缺陷**（remark 漂移、`serde(default, flatten)` 不被识别、`cfg(test)` 排除面按目录名
> 硬编码、自检条数写死在两处打印里）。它们的共同形状是"判据读的是它自己对输入的想象"，
> 而不是"输入的事实"。
>
> 复验数字见本台账"复验与基线"一节（唯一事实源仍是 `docs/optimization/current-baselines.json`，
> 由 `scripts/doc_baseline_check.py --gate` 对账）。

## 1. 项 A：`is_password_expired` 曾长期写死 `false`——文档说有的能力其实不存在

`auth_service::get_info` 里这个字段是硬编码常量，注释写着"当前无密码过期策略"。同时：

- `stepby-axum/docs/auth-spec.md` 早就把"密码过期"当交付能力写着；
- 前端 `store/modules/user.ts` 备好了对应弹框分支（收到 `true` 就弹"口令已过期，请修改"）。

⇒ 三方都"就绪"，唯独事实不存在。这正是项目定位明令禁止的那一类（"能力存在但无处开启"= 没做）。
根因不在漏写判断，而在**库里没有"口令何时设置过"这个事实**：`sys_user` 只有
`create_time/update_time/login_date`，而 `update_time` 被 `impl_timestamped_active_model!`
在任何更新上刷新（改昵称、传头像、软删都动它），结构上不能当口令年龄。

落法（三层收敛，开关规范全条对照）：

| 层 | 落点 | 默认值 = 现状 |
|---|---|---|
| 平台热键 | `sys.user.pwdExpireDays`（天数，`0` = 永不过期） | `0` |
| 平台热键 | `sys.user.pwdChangeGate`（`deny_all \| deny_write \| off`，取模式而非裸 bool） | `off` |
| 事实列 | `sys_user.pwd_update_time`（`NULL` = 无本地口令年龄） | `NULL` |
| 总闸 | 既有 `sys.user.forceFirstLoginChangePwd`（闸门是它的执行面，不是并列的第二开关） | 关 |
| 服务端闸门 | `src/middleware/pwd_gate.rs`（白名单复用 `permission::is_login_only_path`，不抄第二份路由清单） | 不拦 |
| 前端 | `showMustChangePwd` / `isPasswordExpired` 由 `getInfo` 下发，前端只消费不推断 | 不弹 |

两个键的 `Coverage::Locked` 档位是有理由的，不是省事：**它们共同决定"多少人会被拦"**，
租户自行放宽等于让一个租户的口令姿态影响平台事故面 ⇒ 与 `forceFirstLoginChangePwd` 同档
（platform_only、租户不可见不可改）。

### 1.1 `pwd_update_time` 的 `NULL` 语义是可完成性判据，不是偷懒缺省

写入时机只有三种：用户自设、管理员下发初始口令、管理员重置。随机生成且**无人可知**的口令
（OAuth 首登自动建号、SCIM 供给）写 `NULL`。

为什么不能一律写时间戳：白名单里的自助出口 `PUT /system/user/profile/updatePwd` **要求旧口令**。
把用户不可能知道的口令标成"过期须改"，在 `deny_all` 档下等于把该账号永久锁死——闸门只能拦
"能自己走出去"的状态。这条口径由 `pwd_policy.rs` 的 `password_write_sites_must_record_pwd_age`
（写站点锁，四条 EXEMPT 各带理由）与 M91 的 91.3b/91.3c 两条判据共同钉住。

### 1.2 档位单调性与"翻档只会更松"是机器证明的

`PwdChangeGate::rank()` 的顺序即开放度顺序，`gate_tiers_are_monotone_by_permissiveness`
对 7 种方法 × 3 档逐对比较；非法档位回落 `off` 并 WARN（配错必须被看见，但不得因此拦人——
拦错人是不可逆事故，配错档位是可见事故）。

### 1.3 旧键名必须在种子里改名，不是"改了名就当没发生过"

`sys.user.passwordExpireDays` → `sys.user.pwdExpireDays` 共用 `config_id=9011`，而种子走
`INSERT OR IGNORE` ⇒ 已跑过旧版的存量库里那条新键会被**静默忽略**（能力从此在参数面消失）。
`rename_legacy_keys` 因此在迁移里做原地改名并保住管理员可能已改过的值。

这里有一处由 clippy 逼出来的真缺陷：该函数的五条语句原本是 `?` 占位符写的。
`Statement::from_sql_and_values` **不转译占位符**，`?` 在 PostgreSQL 是语法错误 ⇒ SQLite 上一切正常、
PG 上迁移必炸。已改为 `$N` + 本 crate 的 `adapt_placeholders`（S2 口径），由
`scripts/pg_placeholder_scan.py` 与 `-p migration` 12 条单测共同把守（含"改名在位、值幸存、
目标行已存在时不连坐"三支）。

## 2. 项 B：恒假/恒真占位常量的复发形态，需要一把按形状扫的锁

项 A 不是孤例："**公有能力靠一个常量兑现**"这一族在本仓至少出现过两次（`false` 与 `true`
两种极性）。新增 `scripts/placeholder_flag_scan.py`：

- 采集面 = `stepby-axum/src` 全部生产 `.rs`（`#[cfg(test)]` 之后的测试码不参与，刀口取属性行，
  与 `common::prod_scan::cut_at_test_attr` 同口径）；实测 **397 个生产文件**；
- 判据 = 赋给 `is_*` / `has_*` / `show_*` / `can_*` / `must_*` 一类"能力位形状"字段/返回值的
  **字面量布尔**，命中即红；
- 豁免表 `scripts/placeholder-flags.allow.json` 逐条带 `why`，且**未命中的豁免必须报撤销**
  （打在筛选前的原始集合上对账，否则每条豁免恒"未命中"、常红——同 b83 的允许表纪律）；
- 当前实测：占位 0 处、豁免 1 条且确已命中；`--selftest` 10 条双向（含"扫不到文件必须 FATAL"
  与"豁免方向写错不得生效"两支反证）。

## 3. 项 C：配置模板与结构体的双向对账（C1 可发现性 / C2 死键 / C3 值一致）

`scripts/config_parity_scan.py` 把"段名拼错 ⇒ 整段静默按默认值运行"和"代码有旋钮、模板没写 ⇒
能力不可发现"这两族变成每轮对账。口径与踩坑：

- **两条 C1 腿**：键级（`段.键` 是否出现在生效行或注释说明里）+ 段级（整段在模板里根本不存在）。
  只有键级时，"一个 `[scim]` 段都没写"会被报成一堆零散键，看不出是整段缺失；
- **"已文档化"的判据只认三种形状**：注释行里的键位 `=`、反引号标识符、大写蛇形环境变量名。
  不做全文子串匹配——否则 `mode` 会被 `response_mode` 的正文洗掉，那等于把判据关掉；
- 环境变量是本项目的一等配置通道（`Settings::from_file` → `apply_env_overrides` →
  `validate_secrets`），所以模板头部的 `SCIM_BEARER_TOKEN` 之类**算"可发现"**，不必写进生效行；
- 默认值取不出时**单独记"不可判定"，既不判红也不冒充通过**（本仓 64 条）；取值得穿过
  `"x".to_string()` / `Some(7)` 这类包装，还要能算 `30 * 24 * 3600` 这种 TTL 算式——
  求值用 ast 白名单解释器（只吃数字与四则运算），判据读仓库文本**不得有执行通道**；
- 豁免必须"命中才有效、未命中必须报撤销"。

真树实测：结构体 **30** 个 / 代码侧键 **147** / 模板键 **130**（模板段 29 个）/ 值不可判定 64 条 /
`--gate` 零漂移；`--selftest` **34 条双向**（合成 33 + 真实文件正控 1）。载体：`run-gates.py` 的
`cfgparity` / `cfgparitygate` 与 `ci.yml` 的 `doc-gates`。

模板侧补齐（这些都是"代码有、运维看不到"的存量缺口）：`[database]` 的 `max_lifetime_secs` /
`acquire_timeout_secs`，`[jwt].audience`，`[log].file_path`，`[ip_location]` 的 `xdb_path` /
`xdb_enabled` / `auto_update_cron`，`[sso].refresh_token_ttl_secs`，`[mail].from_name`，
**新段 `[scim]`**（`enabled = false`、凭据只走环境变量、`validate` fail-closed），
以及头部的环境变量清单（`CONFIG_ENC_KEY`、`CONFIG_ENC_KEY_PREVIOUS`、`SCIM_BEARER_TOKEN`、
`MAIL_PASSWORD`、`AI_API_KEY`、`MONITOR_METRICS_TOKEN`、`S3_*`、`JWT_PREVIOUS_SECRETS`）。
`[cache].mode` 是**唯一登记在允许表里的值差异**：代码缺省 `auto`，模板取 `local`，
理由写在模板与本仓注释两处（`auto` 在 url 无效时回落 `local`，取 `local` 是为了零配置起步）。

### 3.1 `--gate` 第一次真跑就点名的 `unknown_keys`，坏的是判据自己的两个形状假设

项 C 落地时给 `Settings` 加了一个 `#[serde(default, flatten)] pub unknown_keys` 收集器
（用途见下节），`--gate` 立刻把它报成"结构体有、模板既无生效行也无注释说明"。回代码定位，
**代码没错，是我的两把刀口钝了**：

1. `expand()` 用 `"serde(flatten)" in attr_text` 判成员 ⇒ 对 `serde(default, flatten)` 这种
   **带逗号的合法写法恒不成立**（字符串形状锁看不见参数表）。改为解析 `#[serde(...)]` 的参数表
   再判成员；属性行只认逐字符 `#[cfg(test)]` 那类"必须精确"的口径另见第 4.1 节。
2. `MAP_PREFIX` 用 `startswith("BTreeMap<")` ⇒ 认不出 `std::collections::BTreeMap<…>`
   **全路径写法**（本仓两种写法都真实存在）。改为取"尖括号前的最后一段标识符"。

两处各配一条合成用例（㉒a/㉒b），并配**真受约束的对照组** ㉒c：`#[serde(skip_serializing)]`
含 `skip` 字样但**不是** `skip` 条目，该键必须照常进采集面——挡住"放宽成含 skip 就跳过"这条
把规则关掉的捷径。三次变异证伪（去掉 `rsplit("::")` / 摘掉 flatten 一支 / 放宽 skip 匹配）
分别让 ㉒b / ㉒a / ㉒c 转红。附带一条实测观察：这三支变异**都不会**让真实树 `--gate` 转红，
因为 `unknown_keys` 同时具备两种被豁免的特征——真实树只证"结论对"，各支腿是否独立有效
只能由合成夹具证明，这正是夹具里要把两支拆成两个字段形状的理由。

### 3.2 拼错段名从"不可见"变成启动 WARN

`unknown_keys` 由 serde `flatten` 收集**顶层**未消费条目，`initialize::init_unknown_config_keys`
在启动序第 2.0 步打一条 WARN（只打键名，不打值——值可能含误填的口令）。
边界写在字段文档与单测里，两处都钉：

- 只覆盖**顶层**条目，已知段里拼错的**子键**仍被 serde 静默忽略（要覆盖子键需给 30 个结构体
  各加一个 flatten 兜底，属另立批次的改造面）——由
  `unknown_config_keys_capture_typos_but_not_subkeys` 的 ③ 正面钉住"这一支没覆盖"，
  改口径必须先红；
- 事实源就是 serde 自己的字段集，**没有第二份"已知段名"清单可漂移**；
- fail-safe：未知键一律忽略，行为与改造前逐字节等价（① 用模板本身喂进来必须得空集）。

模板里一个已知的"裸键"坑也写进了测试注释：把拼错的键追加在文件末尾，它会落进**上一个段**
（`[ai]`）而不是顶层——所以 ②b 的正控插在 `config_version = 1` 之后。

## 4. 项 D：分片边界不得再靠人抄

`main.mjs --plan` 与 `deep-e2e.mjs --plan` 同口径：**由注册表派生**功能总数与 6 段边界，
并顺带校验"编号 1..N 连续、无重复"。立项原因写在 b81/b82：手抄的 `76-86` 会在 M87 落地后
**静默少跑最后一个模块**，而每段照样报绿。本轮实测：

```
功能总数 144（唯一事实源 = main.mjs 里的 features 数组，最大编号 144）
分片口径：--feature=1-24 / 25-48 / 49-72 / 73-96 / 97-120 / 121-144
```

`--plan` 属"不启浏览器的入口"，因此按 b83 的免凭据纪律必须能在无凭据下跑（自检 `plansynth`
与本体 `plan` 双载体接进 `run-gates.py`）。

## 5. 项 E：N-31 引用归属与 N-32 报告落盘形态

`scripts/doc_heading_guard.py` 两条规则：**R1** 同一文档内 `§编号` 必须唯一（围栏代码块里的
伪标题不参与——那是本批踩过的：为了过 rustdoc 写进注释的字面量不能决定判定）；**R2** `§编号`
引用必须能按**归属**解析。R2 的口径是"只在引用自己写明目标时判"：

| 形状 | 判 | 例 |
|---|---|---|
| 写明目标文档且编号存在 | 放行 | `见 sub/B.md §3.7` |
| 写明目标文档但编号不存在 | 点名 | `见 sub/B.md §9.9` |
| 目标文档解析不到 / 同名多份 | **不判**（归属不明不得判红） | `见 Nope.md §1.1`、`见 C.md §2.1` |
| 有"本文档/如本文档"线索 | 按本文档判 | `如本文档 §4.4 所示` |
| 裸 `§x.y` | 不判 | `裸引用 §3.7` |

三条实测教训：① 点开头的镜像目录（`.release-build/` 这类发布拷贝）**不得进索引**——否则同名
文件变两份，`resolve_target` 一律按"归属不明"退出，本批实测 155 条引用只有 7 条真被核对过，
报告看上去只是"没问题"；② 根目录文档必须能按**裸文件名**解析（`AGENTS.md §…` 这一族）；
③ 计数与结论同源：`已核对 N 处 / 归属不明未判 M 处` 必须与"0 处悬空"同时打印，
否则"一条都没解析出来"和"确实全对"在输出里同形。自检 **17 组双向**。

N-32（`scripts/tenant-audit.mjs`）修的是**报告输出形态**：原先每次 `--full` 都重写
`tenant-audit.json` / `tenant-audit-report.md`，把 `generatedAt` 这类易变字段写进去 ⇒
"结论没变"也产生 diff，`--gate` 的差集证据与人工 review 都被噪声淹没。现在：

- 结论未变 ⇒ **不写文件**（打印"结论未变，报告保持原样"），本轮实测两次 `--full` 的
  md5 逐字节相同；
- 基线 JSON 里去掉 `root`（本机绝对路径），只留结论字段；
- JSON 与 MD 两份结论若不一致 ⇒ 打 WARN（同一判据不得有两个事实源）。

自检 21 条双向（含"报告落盘形态 5 条 + 易变字段 2 条"）。本轮 `--full --gate`：候选 8 条
（R6=1、R8=7，均为 info），基线差集 0 ⇒ PASS。

## 6. 收口期点名的第三族：自检条数写死在自己的打印里

`config_parity_scan.py` 打印"31 条双向"，实际跑了 34 条；`doc_heading_guard.py` 打印
"18 组双向"，而**它自己枚举出来的只有 6 + 11 = 17 条**。同一形状：数字是手写常量，
加用例时它不动 ⇒ 引用这个数字的文档从那一刻起就是错的，而且错得很安静。

修法一律是**条数由脚本自打**（b83 已对 `backend-log-audit` / `oper-log-audit` 立过这条）：
`config_parity_scan.py` 用合成/真实两个计数器分别累加，另加一条"真实文件正控为 0 条 ⇒ SYNTH_FAIL"
的反脆弱（只测合成夹具的自检证不了判据读得到真树）；`doc_heading_guard.py` 用 `expect(leg, …)`
把"跑了几条"与"哪几条"绑成同一处；`build-freshness.mjs` 的枚举改为数组求和（14 → 16 组）。

## 7. 收口期点名的第四族：`seed_diff` 的两条 remark 漂移，与"跑在旧 exe 上"第二次复现

`scripts/seed_diff.py data/seed-check-b84.db data/stepby.db` 报出两处漂移：
`sys.user.pwdExpireDays` / `sys.user.pwdChangeGate` 的 `remark` 在纯种子里是迁移写的专属文案，
在运行库里却是启动兜底那句通用的"治理注册表缺行补齐（批次十四）"。

成因是两写入者共用 `INSERT OR IGNORE`：兜底（`ensure_governance_config_rows`，启动序第 322 行）
**早于**迁移里那条专属种子（第 411 行的 `ensure_user_pwd_expire_policy` 所在启动段），
存量库先被兜底占了行，专属文案永远写不进去。修法不能是"兜底别插这两行"（那会让缺行补齐的
总闸对这两个键失效），也不能是"覆盖 remark"（会把管理员改过的说明洗掉）。落法是**受限收敛**：

```
UPDATE sys_config SET remark = <专属文案> WHERE config_key = ? AND remark = <兜底通用文案>
```

即只改"仍然等于兜底原文"的行，管理员改过的文本永不碰；两条键名与两段文案都取
`governance::GOVERNANCE_BACKFILL_REMARK` / `PWD_*_REMARK` 常量，字面量不散落。
由 `initialize::tests::backfilled_remark_converges_but_admin_text_survives`（⑥）钉住四件事：
收敛确实发生、`config_value` 不受牵连、管理员文本幸存、不新增行。

**然后同一批第二次踩到"跑在旧 exe 上"**：改完代码重启后端、`seed_diff` 仍报同样两条漂移。
根因是我此刻跑的 `target/debug/stepby-axum.exe` 编译于改动**之前**（06:43 vs 源文件 06:47），
而 `cargo test --lib` 只重建了测试二进制——启动收敛那条 UPDATE 从未在生产进程里执行过。
`build-freshness.mjs` 的后端陈旧腿（第 8 节）本该在重启前把它拦下，但它当时按**目录名**排除
测试文件，把真正拦住我的那条路走成了误报。重构建 + 重启后 `漂移 0 / 豁免 89 / PENDING 0 / EXIT=0`。

## 8. 收口期点名的第五族：`cfg(test)` 排除面按目录名硬编码，把收口动作判成"产物陈旧"

`build-freshness.mjs` 的后端腿（b83 新增）扫 `src/**/*.rs` 与 exe 的 mtime。它的排除面原先是
一条 `if (basename(dir) == 'src' && name == 'integration_tests') continue`。本批收口时
`cargo fmt --all` 把 `src/initialize/tests.rs` 的空白改了 1 秒（该文件挂在
`#[cfg(test)] mod tests;` 上，**一行生产码都没变**），闸却报
`[FATAL] 后端产物陈旧……先 cargo build 再重启`，并逼我为一件不存在的事重构建。

修法是**由声明派生排除面**：扫全部 `.rs`，把"属性行逐字符等于 `#[cfg(test)]` 且紧跟
`mod NAME;`"的声明解析成 `NAME.rs` 与 `NAME/` 目录，命中才排除。这样两条真实形状
（目录形 `integration_tests`、文件形 `initialize/tests.rs`）与未来任何新形状都自动同口径，
不再需要"发现一种漏一种"。三处细节：

- 只认逐字符 `#[cfg(test)]`：`#[cfg(all(test, feature = "gate"))]`、`#[cfg(not(test))]`、
  以及**没有任何属性的** `mod tests;` 一律不排除。方向必须是"宁可多要求一次重构建"，
  也不能把真生产文件静默剔出采集面——那是假绿方向。
- 该口径由 ⑯ 的**对照组**钉住：夹具里 `src/probe/tests.rs`（`mod tests;` 无属性）与
  `src/probe/gated.rs`（属性不是纯 `#[cfg(test)]`）晚于 exe 时**必须**出现在陈旧清单里。
  这一条专门挡"按文件名排除"那条捷径——b84 之前的实现恰好能蒙过它。
- ⑭ 加"排除面为空 ⇒ 红"（`excluded ≥ 2`）：否则派生逻辑坏掉时，"什么都没排除"会让
  三条排除用例同时变绿。这条判据上线第一轮就抓到我自己的算术缺陷——
  `excluded` 用 `all.length - files.length` 计算，而 `Cargo.toml` 等根文件是**加进面**的，
  于是它把根文件当成了"被排除的测试文件"，⑭ 当场转红。

自检 8 组 → **16 组双向**（`freshsynth` 载体不变）。

## 9. 顺带修掉的六条小口子

1. `governance::CONFIGS` 的字典序被我新加的两个键破坏 ⇒ `test_registry_ordering_and_uniqueness`
   转红；按 `forceFirstLoginChangePwd, initPassword, pwdChangeGate, pwdExpireDays` 重排，
   并把"排序锁在场"写进注释（顺序是判据，不是美观）。
2. `pwd_policy.rs` 一处 rustdoc intra-doc 链接把 `` `#[cfg(test)]` `` 当链接目标 ⇒
   `cargo doc -D warnings` 红；改为普通 code span（AGENTS ⑬ 那条"注释里的字面量不得决定刀口"
   在 rustdoc 侧的同族）。
3. 两处单调性断言写成 `pair[0] == false && pair[1] == true` ⇒ clippy `bool_comparison`
   在 `-D warnings` 下红；改 `!(!w[0] && w[1])`，语义不变。
4. 迁移里 `rename_legacy_keys` 的 `?` 占位符（见第 1.3 节）——由 clippy 的 `useless format!`
   顺带牵出，**这条如果只看 fmt 提示就会只删掉一个 `format!` 而放过 PG 语法错**。
5. 判据脚本的 UTF-8 stdio（`py_console_discipline.py` 那条锁）在新写的两把锁里默认执行；
   这把锁第一轮就因刀口太窄把七份已合规脚本判成违规，两种写法都认之后才干净。
6. `stepby-axum/scripts/_tmp_*.py` 十份一次性补丁脚本仍在仓里（**未被 git 跟踪**）。
   它们不影响任何判据，但会让 `git add -A` 式的收口把垃圾带进提交。本批按"只按名暂存"的
   纪律规避；是否删除属仓库历史洁癖，留给下一次有人认领，**不在本批顺手删**（无法确证
   它们不是别人留在树里的中间产物）。

## 10. 复验与基线（收口实测）

全部跑在**重构建后的 exe 与重建后的 frontend-dist** 上：四个浏览器入口段段预检
"产物新鲜且服务即产物"（`build-freshness.mjs` 16 组自检 + 真树 EXIT=0，入口 chunk
`/static/js/index-CmkmamSR.js` 磁盘 5,800,715 字节 = 服务端 `content-length`）。
窗口由 `deep-e2e-reqstats.json` 自证：`2026-10-21 23:15:29.705 → 2026-10-22 00:03:28.203`（UTC），
`full=true`、`modulesPlanned=modulesAttempted=91`、`totalVerdictRows=1377`。

| 门禁 | 本轮实测 | 与上一轮的对账 |
|---|---|---|
| 后端 lib tests | **1628 passed / 0 failed / 1 ignored**，`--list` 1629，`integration_tests::` 子集 **318** | +28 条逐条点名：`pwd_expiry` 7（子集 311→318）+ `pwd_policy` 8 + `pwd_gate` 3 + 已跟踪文件新增 10（remark 收敛/改名在位/列回填幂等/脱敏三支/`unknown_keys` 两支等），**消失 0 条** |
| `-p governance` / `-p migration` | 16 / 12，EXIT=0 | 迁移 12 条含本轮新增三支（占位符方言、改名在位、目标行已存在） |
| `cargo fmt --check` / `clippy -D warnings` / `cargo doc -D warnings` | 全部 EXIT=0，rustdoc 0 警告 | clippy 牵出第 9 节 2–4 三条 |
| `seed_diff.py` | 公共表 66 张 / **漂移 0** / 豁免 89 / PENDING 0 / EXIT=0 | 由 2 条 remark 漂移收敛而来（第 7 节） |
| deep-e2e 全量单轮 | **91 模块 / 1345✅ / ❌0 / 32 SKIP / EXIT=0 / 2873.1s**（`.exit` 落盘） | 判定行 1377 = 1345 + 32 + 0 轮内自洽；对 b83 `_deep_b83_auth.log` 逐条差集 = **恰好 14 条新增（M91 全部）、翻转 0、消失 0**；SKIP 32 = 棘轮基线同数，基线 `note` 已指向本轮 |
| main 六段 | 190 + 222 + 344 + 223 + 139 + 150 = **1268 断言 / ❌0 / 8 SKIP**，六条 `SEG … EXIT=0` 凭证逐段落盘 | 与 b83 权威轮 1263 的差 **+5 已归因**：逐功能差集只有 `功能 0` 一条（1 → 6），即 F0 每段各跑一次的**分段算术**；除 F0 外逐功能同数 ⇒ **本批 main 零新增**（项 A 的 UI 判据落在 M91） |
| a11y 全站 | **56 路由 / PASS=560 / FAIL=0 / EXIT=0** | 逐路由求和 560 = 汇总行 560（求和前已剔除 `RECORDS` 汇总行，同 b79 那条算术教训） |
| 后端日志判据 | 947 条记录 / 扫描 5 / 已登记 5 / **未登记 0** / 非 tracing 行 0（允许表 20 条） | WARN 47 + ERROR 1 聚合为 5 型逐条带理由 |
| 失败操作判据 | 窗口 23:15:29 → 00:45:00（含 main 与 a11y 段）/ 操作 552 / 失败 94 / **已登记 94** | 允许表 87 条 |
| 点击落地判据 | deep 9 条 / 未救回 1 / **已登记 1 类 / 未登记 0 类**；main 0 条 | 采集通道自证 `methodsPatched === expectedPatched`，探针 OK |
| 写端点触达 | 写路由 197 / 触达 105 种 / 未触达 107 / **kind=todo 欠账 0** | `--gate` 首轮按 `[FATAL] 基线窗口 ≠ 本轮自证窗口` 拒比 ⇒ 同批 `--update-baseline` 重生成（基线 107 → 107，消 0 增 0）后再 `--gate` EXIT=0 |
| 出站密度 | 230 键 / 总 6,747 次，无退步 | 已声明轮询 5 条本轮全命中 |
| `run-gates.py` 全量 | **PASS 61 / FAIL 0 / UNRUN 0**（334s） | 逐条 `PASS` 标签在场核对：61 条，`FAIL/UNRUN` 0 条 |
| 租户隔离门禁 | `--full --gate` PASS（候选 8，R6=1/R8=7） | 两次 `--full` 报告 md5 相同（N-32 落盘形态的实测自证） |
| 前端 vitest / vue-tsc | 107 文件 / 1299 例 EXIT=0；typecheck EXIT=0 | 与 b83 同数（项 A 的前端侧改动由 e2e 与 M91 覆盖） |
| 常驻扫描器 | `config_parity_scan` 34 条双向 + `--gate` 零漂移；`placeholder_flag_scan` 10 条 + 采集面 397/占位 0；`doc_heading_guard` 17 组；`build-freshness` 16 组；`pg_placeholder_scan` 双向 + 裸 SQL 站点 0 | 三处"自检条数写死"改正后，打印值与实跑值同源 |

## 11. 悬挂提交核对（本批三路取证）

1. `git status` 三仓对照：根仓（脚本/文档/两个子仓指针）、`stepby-axum`（项 A 实现 + 迁移 +
   配置模板 + 治理注册表）、`stepby-vue`（`main.mjs --plan`、`deep-e2e` M91、`build-freshness`、
   `RUN-RECIPE`）。本批**未产生任何"文档已写但码未提交"的组合**——第 6–8 节的四处判据修复与
   其对应的运行日志（`_logs/` 下四份）同批。
2. 前一批的备份对（`lint-staged` 产生的 `*.bak` / 格式化副本）已核对：工作树里无残留备份文件。
3. 提交顺序按既有纪律：`stepby-axum` → `stepby-vue` → 根仓指针，**不推送任何远程**
   （根仓 `git remote -v` 为空 ⇒ `ci.yml` 从未在任何平台执行过，真正在跑的是两个子仓的 CI
   与本批的本地门禁全量）。

## 12. 本批新增 N 项

| 编号 | 内容 | 状态 |
|---|---|---|
| N-33 | 项 A：口令有效期 + 服务端强改密闸门（含 `pwd_update_time` 事实列与三层收敛） | 收口 |
| N-34 | 项 B：恒假/恒真占位常量扫描锁（397 采集面、豁免逐轮对账） | 收口 |
| N-35 | 项 C：配置模板 ↔ 结构体双向对账（三条 C1/C2/C3 腿 + 启动 WARN + 未知顶层键） | 收口 |
| N-36 | 项 D：`main.mjs --plan`（分片边界由注册表派生） | 收口 |
| N-37 | 项 E：N-31 引用归属 R2 + N-32 报告落盘形态 | 收口 |
| N-38 | 判据形状假设三处失效的修复（serde 参数表、map 全路径、`cfg(test)` 声明派生） | 收口 |
| N-39 | 自检条数必须由脚本自打（三处硬编码改正 + "真实正控为 0 ⇒ 红"） | 收口 |
| N-40 | `settings.rs` 未知键 WARN 只覆盖**顶层**，子键未覆盖 —— 已知限制，由 ③ 钉住"改它必先红" | 登记 |
| N-41 | `stepby-axum/scripts/_tmp_*.py` 十份未跟踪一次性脚本（收口须防 `git add -A`） | 登记 |
