# 质量批次 b191 台账（2026-11-18）

> 增量轮（全量断面仍属 b180，按十轮节奏本轮不跑全量）。起点 axum 子模块有一处 b191
> 半成品改动（N-189-A 注释死代码收口），无其它未提交内容、无 TaskList 遗留任务。
> 本轮先核验半成品（方向正确并补齐级联遗漏），再接三路只读深审（Rust 后端 / 前端 /
> 门禁 e2e），回码逐行取证后落地 **4 条真缺陷**（后端 1 / 前端 2 / 门禁 1），
> 每项含级联影响修复与可证伪测试（3 项做了变异实证）。

## 0 取证方法与立项取舍

- 三路只读 deep agent 并行，各带"已覆盖面"排除清单与强制纪律：**所引文件:行号必须
  先 Read/grep 亲眼确认符号存在再报**（b189 曾遇整段幻觉，b190 三路 0 真缺陷）。
- agent 给线索不给结论；每条主审独立回码取证，区分真缺陷 / 设计取舍 / 已被更好机制
  取代 / 低收益候选。本轮 4 条均回码可见、可证伪、能复现才立项。
- 本轮为增量轮，只测变化面；全量断面仍属 b180，按"每十轮一次全量"节奏不重跑。

## 1 落地项（每项含级联影响点）

### 1.0【起点半成品核验 + 级联补齐】N-189-A：scheduler 陈旧文案收口

起点 `scheduler/mod.rs` 已删除未接线的死变量 `_now_ms` 并把函数内注释改为准确描述
（真正的过期共享键清扫由 `main.rs` 常驻的 `shared_store::gc::spawn_shared_store_gc`
承担）。核验：`main.rs:71` 在 local 档无条件常驻、`gc.rs` 有完整实现 + 集成测试，
删除方向正确、零行为风险。**级联补齐**：task 注册文案（2155 行）仍写"过期共享键"
（b189 台账点名的陈旧描述），改为"五类 + 过期共享键由 shared_store::gc 承担"，
N-189-A 两处文案全部一致。无测试/守卫依赖该文案（grep 确认）。

### 1.1【P2·后端】WebHook 请求构建失败提前 return ⇒ 日志卡死 + 出站指标漏记

**根因**：`service/sys_web_hook_service.rs` 的 `deliver()` 在 1270 行先 insert 日志行
（status="0" 处理中），但 1300 行 `.build().map_err(ServiceError::bad_request)?` 在构建
失败（如 target_url 含非法字符）时把 ServiceError 直接上抛、提前返回。注释（1275）
明确写着"刻意不提前 return，否则该行永久卡 status='0'、重试队列每轮跳过、管理端
永远显示投递中"——**注释与代码直接矛盾**。`finish_log`（回填 status=1/error_msg）
与 `record_outbound("webhook", ...)` 都不执行 ⇒ 数据面卡死态 + 指标漏记一次失败。
与 b72/b129"多出口 `?` 静默绕过补偿"同族。

**修法（单一事实源）**：把 `.build()?` 改为 `match builder.body(...).build()`，
`Err(e)` 映射成 `Err(String)` 融入 `resp` 的传输失败通道，照常走下面统一的
`finish_log`（status=1 + error_msg）+ `record_outbound("error")`，不引入重复回填 helper。

**级联**：① 生产码注释同步说明 b191；② 新增可证伪测试
`deliver_build_failure_finishes_log_instead_of_leaving_it_stuck`（非法 URL "bad host with
space" 触发 build 失败，断言 deliver 返回 Ok(ok=false) 而非 Err、日志 status=1、
error_msg 含"构建失败"）。**变异实证**：把生产码改回 `.build()?`，该测试精确变红
（MUTANT_EXIT=101，panic 在 expect 处），还原后 19/19 全绿。

### 1.2【P2·前端】HeaderSearch 数据搜索结果撞键（`:key="item.path"`）

**根因**：`components/HeaderSearch/index.vue` 的搜索结果列表 `:key="item.path"`，
而 `searchData()` 给每个数据项写死 path（`/system/user` 等）——同组返回 ≥2 条时 key
全部相同，Vue "Duplicate keys detected" + TransitionGroup DOM 复用错乱：关键词刷新后
行与数据错位，"看着是用户 A 的行"点击却带用户 B 的 query 跳转；`resultCount`
（options.length）也被虚增。Range：数据搜索（关键词≥2 字符）才触发，菜单项 path 唯一不受影响。

**修法**：SearchItem 加 `key?: string`；数据项 push 时用 `group:组内序号`
（`user:0`/`role:1`/`dict:2`，确定性且组内唯一，不依赖后端主键），菜单项不设该字段；
模板改 `:key="item.key ?? item.path"`（数据项用唯一键、菜单项回落 path）。

**级联**：① 新增行为测试——同组多条数据项 key 各不相同（5 条 5 个 key）、菜单项无 key；
② 新增静态形状锁测试（读模板源码，钉 `item.key ?? item.path` 存在、裸 `item.path`
不存在，含真实树 + 合成正反两面），防止只改数据层不改模板的假绿。

### 1.3【P2·前端】HeaderSearch 过期搜索回调文本判废失效 ⇒ 结果重复追加

**根因**：`querySearch()` 的防抖回调用 `if (search.value !== query) return` 判废。
场景：输入 "ab" → 在途请求（捕获 query="ab"）→ 删空（clearTimeout 对已触发 timer 是
no-op）→ 重输 "ab"（新 timer + 新请求）→ 旧请求返回时 `search.value === "ab" === query`
文本判废失效 ⇒ 同批结果被追加两次。同目录 CommandPalette 已用 `createLatestGuard()`
正确票据机制，HeaderSearch 自研字符串比较且不在 latestRequest 承诺面，守卫零覆盖。

**修法（对齐项目既有原语）**：import `createLatestGuard`，模块级建 `dataSearchGuard`；
`querySearch()` 开头 `invalidate()`（关键词一变含清空即在飞作废）；setTimeout 回调内
`await searchData` 之前 `const ticket = begin()`，落地前 `if (!isCurrent(ticket)) return`。

**级联 + 变异实证**：新增竞态测试（可控 deferred Promise 卡住两次 searchData 完成时机，
模拟"在途→清空→重输相同词→旧请求返回"，断言旧结果不落地、新结果只落地一次）。
中间版本测试未同步 `search.value` 导致证伪不精准（fresh=0 而非 stale=1），补 `setSearch`
后精确命中：正确实现 38/38 绿；换回文本判废 ⇒ `expected 1 to be +0`（旧结果被追加）
精确变红，还原后绿。

### 1.4【P2·门禁】run-gates libtest 漏 governance 成员 crate + workspace 锁不覆盖 test

**根因**：根 manifest 同时是 `[package]` + `[workspace]`（members=governance/migration）。
b190 已修 fmt/clippy 漏 `--workspace`，但 libtest 仍是 `cargo test --lib`（只根 crate），
**governance 的 24 个单测从未被本地门禁跑**（CI 的 `cargo test --workspace` 却覆盖）
⇒ 本地跑绿而 CI 抓到回归。实测 `cargo test --lib -- --list` 只收集根 crate 用例。

**修法（与 CI 对齐 + 防退化锁）**：
1. GATES 的 `libtest` 加 `--workspace`（`cargo test --workspace --lib`），三 crate lib
   测试一次全覆盖；migtest 保留（跑 migration 全类型，轻微冗余无害）。
2. `workspace_scope_flags` 判据扩展：新增 GATES libtest 带 `--workspace` + CI 主测试
   步骤带 `--workspace` 两项。CI 里 `cargo test --lib live_db_smoke -- --ignored` 是刻意
   单 crate 的方言冒烟，用 `--ignored`/`live_db_smoke` 排除，避免把合理特例误报成缺口。
3. selftest 项 12 加 2 条正反合成用例（libtest 缺 flag / CI test 缺 flag 必报），
   66→68 条。自检 68/68 EXIT=0。

## 2 增量验证（只测变化面，全量按十轮节奏不跑）

| 项 | 结果 |
|---|---|
| axum cargo fmt --all -- --check | EXIT 0 |
| axum cargo clippy --workspace --all-targets -- -D warnings | EXIT 0（三 crate 全过） |
| axum 定向测试 sys_web_hook_service | 19/19（含新增构建失败证伪用例） |
| 变异实证（后端 .build()? / 前端文本判废） | 两者均精确变红，还原后绿 |
| 前端 vitest（HeaderSearch + latestRequest guard） | 38/38 |
| 前端 vue-tsc --noEmit / eslint / prettier --check | 全 EXIT 0 |
| run-gates.py --selftest | 68/68（+2 条 libtest workspace 正反） |
| run-gates --only gatesynth | 1/1 PASS |
| run-gates --only libtest（改后命令，Redis 就绪） | EXIT 0：governance 24/24 + migration 15/15 + axum 2371/1（LIBTEST_EXIT=0） |
| 悬挂审计 | 起点与终态均 red=[]（vue 5 枚均既有归档） |
| doc 门禁 4 把 | 全 EXIT 0 |
| 租户审计 --full --gate | PASS（567 文件/候选 8，无新增） |

**环境插曲**：首次跑 `cargo test --workspace --lib` 时 399 个集成测试 panic 在
`integration_tests/mod.rs:465`（连接测试 Redis 失败）——环境层非产品缺陷，且与本轮改动
无关（原 `cargo test --lib` 跑同一批集成测试）。启动 WSL Redis（`CONFIG SET requirepass
stepby123`）后全绿。这也顺带证明 libtest 改动前本地从未覆盖 governance（那 24 个用例
此次首次进入本地门禁视野并通过）。

## 3 判定不落地的发现（逐条取证，写明理由）

三路 agent 的驳回清单经主审复核，均维持不落地：

- **前端**：HeaderNotice fetchDetail 无 detailGuard（抽屉遮罩使连点不可达）；
  flow designer `:key="i"`（编辑字段不丢焦、低收益）；isHttp 非锚定 indexOf（调用点
  无用户可控注入面）；sanitizeHtml 未强制 rel=noopener（管理面低概率）；isNumberStr
  的 /g 正则（字面量每次重建、lastIndex 不残留）——均举证不成立或低收益。
- **后端/门禁**：agent 给出的其它方向均为已被既有形状锁/纯函数/采集面下限守护的面，
  无 b191 之外的新形态。
- **候选维持**：N-187-B（n_claim `\b`）、N-186-A（数据集试跑租户谓词）、
  db_state_audit/doc_heading_guard/view_reachability_scan（增量轮收益低）——本轮不动。

## 4 剩余挂账

- N-187-B / N-186-A 等低收益候选维持，待更高优先级批次顺手处理。
- 全量测试断面仍属 b180，按十轮节奏在下个全量轮执行。

## 5 终态回填

**提交**：axum `9a0b719` / vue `0d209d6`（lint-staged 正常执行 eslint --fix + prettier
--write）/ 根仓本轮提交（run-gates.py + 台账 + 两个 gitlink 指针）。

**门禁终态**：axum fmt/clippy --workspace --all-targets -D warnings EXIT=0；
sys_web_hook 定向 19/19；libtest 三 crate 全绿（governance 24 + migration 15 + axum
2371/1，LIBTEST_EXIT=0）；前端 vitest 38/38 + vue-tsc --noEmit / eslint / prettier
--check 全 EXIT=0；run-gates selftest 68/68 + gatesynth 1/1；doc 门禁 5 把
（n_claim/heading/baseline/md_table/n_ref）全 EXIT=0；租户审计 --full --gate PASS
（567 文件/候选 8，无新增）。全量断面仍属 b180，本增量轮未跑全量（按十轮节奏）。

**悬挂审计**：vue 提交经 lint-staged 产生 2 枚 WIP（94f743f/79ff4d1）——提交卡在
Windows 原生 git 无法解析 husky `#!/usr/bin/env sh` shebang，改由 Git Bash 执行 commit
使 hook 正常跑 lint-staged（eslint --fix + prettier --write）。两枚 WIP 树哈希尺定性
（tree 均=9a76338=HEAD 0d209d6 整树、diff 空）⇒ 用 `commit-tree` 归档包装 877877b
（subject 以 archive 开头）收纳、dispositions 登记树哈希尺证据、`--update-baseline`
登记。终态 red=[]，archived 段 130→131，无不可逆清理。

**变异实证**：后端 `.build()?` / 前端文本判废两处均精确变红、还原后绿；
前端模板形状锁含合成反例（bad 形状必抓）。三项缺陷的可证伪性均已实证。
