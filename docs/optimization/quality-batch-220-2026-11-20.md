# 质量批次 b220 台账（2026-11-20）— b219 双视图残留根治 + 方言审计 raw 假绿 + 报表跨租方案定稿

> **起点**：b219 完整收口（根仓 `a288176`，axum `7da814b` / vue `354a1a9` gitlink 一致），
> 三仓 tracked 干净、无 stash、`git fsck` 无悬挂提交。十轮全量断面在 b204 跑过，b205–b219 增量轮；
> 本轮 b220 增量轮（按用户约定只测变化面）。
>
> **方案分析纪律**：每项先回码 + 可运行反例坐实根因，与候选修法做对拍（b214 D6 教训：不盲目单源替换），
> 选最小侵入且真树零漂移的方案；每项落地即触发四维度同类横向检索并连带修复。

## 0 裁决总览

| 来源 | 项 | 裁决 |
|---|---|---|
| 门禁深审 | `prod_spans` 双视图 raw 口径漂移：raw 串内 `#[cfg(test)]` 吞掉整段生产码（P1 假绿） | 真缺陷（b219 修法残留），统一为单视图，已落地 |
| 门禁深审 | `dialect_audit.strip_comments` 不认 raw string，URL `//` 洗掉同行 SQL（P2 假绿） | 真缺陷，最小侵入加 raw 识别，已落地（对拍否决整体单源替换） |
| 后端深审 | 报表数据集 SQL 跨租读（b217 挂账） | 维持挂账，但升级为"确定性落地方案已就绪"：执行面收敛到 `preview_dataset` 单点 + TENANT_FILTER_MATRIX 豁免单一源 + 路径 C 设计完成；增量轮改 SQL 执行链违反"保证链路跑通"更高铁律 |
| 前端深审 | Promise.all / 异步组件 errorComponent 两候选 | 经拦截器契约与全局兜底证伪/降级为 P2，不立项；前端 0 P0/P1 |

## 1 门禁 P1（假绿）：`prod_spans` 双视图 raw 口径漂移（b219 修法残留）

### 1.1 根因（可运行反例坐实）

- b219 把 `prod_spans` 的属性判定留用 `rust_code_lines`（按语义**保留** raw string 内容），
  形状/配对改用 `code_view`（raw 跨行置空格）——**同一份代码被两套视图判出相反口径**。
- 反例（合法 Rust：raw 串作返回表达式，内容为含测试配置的文档文本）：
  ```
  fn doc() -> &'static str { r#"\n#[cfg(test)]\n"# }
  fn prod() { if let Ok(x) = risky().await {…} tokio::spawn(…); }
  ```
  `rust_code_lines` 把 raw 里独占一行的 `#[cfg(test)]` 当真属性，`code_view` 又看不到它，
  于是把 raw 闭合后的真生产块整段剔出采集面。
  修前：`prod_spans=[(0,1)]`、生产行不在面内、iflet/spawn **均漏报**；
  对照（把 `#[cfg(test)]` 换成 `#[cfg(foo)]`）：iflet 正确报 `v.rs:7`、spawn 正确报两条——证明漏报由假属性触发。
- 传导面：`iflet_ok_scan` / `rust_hygiene_scan` / `placeholder_flag_scan` 均经 `prod_spans` 继承此缺陷。

### 1.2 修法（更优方案判定）

- 属性判定 + 形状 + 块配对**统一消费 `code_view` 唯一一份视图**。属性是语法结构，本就不该在
  字符串/raw 内判定；`is_test_only_attr` 的 `^…$` 全匹配也保证字符串内容不会误命中。
  移除 `prod_face` 对 `rust_code_lines` 的 import（selftest 链仍用 `rust_lex_selftest`）。
- **为何优于保留双视图**：双视图对 raw 的口径天然相反且都要各自维护，任何一侧漂移就假绿；
  统一单视图从结构上消除这一类，而非再打补丁。

### 1.3 验证

- 反例修复后：生产行在面内 `True`，iflet 报 `v.rs:7`，spawn 报 `tokio_spawn`+`spawn_unguarded`。
- selftest 补 **prod_spans 级双向夹具 2 条**（此前只测 `code_of` 单函数，是"自我循环论证"盲区——
  正是本例逃逸原因）：raw 内假属性不得吞生产码 + 真 `#[cfg(test)] mod tests{}` 块内须剔除、块外保留。
- PRODFACE_SYNTH_OK 56 条、IFLET 26、HYG 31；真树 iflet 0 站点、rusthyg open305/qual50
  与基线 `diff` 逐字节一致。

## 2 门禁 P2（假绿）：`dialect_audit.strip_comments` 不认 raw string

### 2.1 根因 + 对拍否决"整体单源替换"

- `strip_comments` 是独立于 `lib.rust_lex` 的手写副本，b214 补过嵌套块注释但从不认
  `r#"…"#`。raw 串里 JSON 的裸 `"` 被当普通字符串起点，随后 URL 的 `//` 被判行注释，
  把同一行后面的真 SQL（`INSERT OR IGNORE INTO …`）一并剥掉 ⇒ 假绿
  （victim 0 finding；control 把 `//` 改 `XX` 就报）。
- **对拍验证（b214 D6 教训）**：先对真树 655 个 .rs 文件对拍
  `strip_comments` vs `"\n".join(rust_code_lines())` 的 finding 差异——
  **新法引入 2 处新命中**，均在 `#[test]` 夹具里（`api_contract_guard.rs:3594` 内联 SQL 字符串、
  `report_dataset_service.rs:1237` 的 `assert_eq!`）。根因是旧法把字符字面量置空格、
  "意外"洗掉了夹具文本，而 rust_code_lines 保留字符字面量。直接替换会引入真树假红 ⇒ **否决**。

### 2.2 修法（最小侵入）

- 只在 `strip_comments` 的 `"` 分支前加 raw string 识别（`r"`/`r#"…"#`/`r##`/`br`），
  raw 串整体原样保留（含换行保行号），不改字符字面量等其它行为。
  既修 raw 假绿，又保持与旧法在字符字面量上的语义等价（真树零漂移）。

### 2.3 验证

- 反例 victim 现正确报 `INSERT OR IGNORE`，control 同等报（两者一致）。
- selftest 加 `raw_json_url.rs` 夹具（期望 1 finding），DIALECT SELFTEST OK **19 类**。
- 真树 656 文件 0 finding、合规 287 条、豁免 50——与历史基线一致，无新假红。

## 3 后端 P1 挂账复核：报表数据集 SQL 跨租读（方案定稿，维持挂账）

### 3.1 本轮新增的确定性结论（相对 b219 的升级）

- **7 条事实全部回码确认仍成立**（当前 HEAD 7da814b）。
- **执行面收敛到单点**：全仓唯一"用户可控 SQL 模板 → 返回行数据"的执行点是
  `preview_dataset:527`；`probe_columns_via_temp_view` 只返回列名元数据，
  `sys_report_service`/`gen_table_service`/看板链路无原始行数据执行面。⇒ 不需要多面一并改。
- **豁免单一源已找到**：`common/tenant.rs:361` `TENANT_FILTER_MATRIX` 逐表标注
  `Covered`（有 tenant_id）/全局表（如 `sys_menu` 明确无 tenant_id），可作全局表豁免的事实源，
  解决 b217 所述"纯函数无 schema 上下文"障碍。
- **关键语义障碍（具体到行）**：`sql_guard.rs:376-383` `tenant_filter_matches` 只认
  `tenant_id = <数字字面量>`，`lex()` 把 `:` 当标点 ⇒ 参数化 `tenant_id = :tid` 不被识别，
  直接复用会误判合法参数化报表。必须新增"保留参数"形态。

### 3.2 推荐方案（路径 C，供全量节点交付）

1. **执行侧兜底优先**（`preview_dataset:479` 后、`:527` 前）：owner≠0 且缺 tenant 谓词 ⇒ fail-closed 400；
   服务端保留参数 `:__scope_tid` 强制绑定为 `m.tenant_id`（覆盖客户端值）。
2. **写入侧配套**：`validate_select_template` 增 `owner_tid`，租户 owner 保存时同判据 fail-closed。
3. **平台侧零改动**：所有新逻辑在 `if m.tenant_id != 0` 分支内，b183/186/206 裁决的跨租统计能力原样保留。
4. **四组判据**：平台无谓词成功 / 租户带 scope 仅本租行 / 租户无谓词 400 / 伪字面量与客户端参数覆盖 400。

### 3.3 为何本轮仍不落地（更高优先级铁律）

- 全局表豁免判据（复用 TENANT_FILTER_MATRIX 的分类需处理多表别名、视图）、参数保留语义
  （须同时改校验器与 `bind_named_params` 的"params ⊆ 声明占位符"核对）、
  存量租户模板无自动迁移路径——三者都需全量 e2e 才能证伪。
- 本轮按约定只测变化面；强行改 SQL 执行链违反"保证每个业务流程和链路都能跑通"的更高铁律。
  与 b217/b219 的挂账判断一致，但本轮把"需子系统设计"的笼统表述升级为**已定稿的可执行方案**。

## 4 同类横向检索汇总（全局铁律四维度）

| 维度 | 检索键 | 命中与判定 |
|---|---|---|
| ① 同一判据 | `is_test_only_attr` / `rust_code_lines` 用于 cfg(test) 判定 | prod_face 唯一属性判定点已统一为 code_view；config_parity/pg_placeholder 的 rust_code_lines 用于方言掩码/视图，非属性判定，不改 |
| ① 同一判据 | 手写剥注释副本 `in_str`/`find('/*')` | dialect_audit.strip_comments 已补 raw 识别；dialect_audit._match_brace 处理的是已剥注释视图、raw 内容须保留供 SQL 检出（权衡取舍，非缺陷）；config_structure_audit._jsonc_ok 是 JSONC 语义无 raw 概念，非同类 |
| ② 同一入口 | `prod_spans` 传导面 | iflet_ok / rust_hygiene / placeholder_flag 三把均经 prod_spans，统一修一点即全覆盖；真树三把零漂移实证 |
| ② 同一入口 | `strip_comments` 调用点 | 唯一调用点 dialect_audit.audit_file:392，已覆盖 |
| ③ 同一渲染分支 | — | 本轮无前端生产码改动（前端 0 立项） |
| ④ 共享工具调用方 | `code_view` / `strip_comments` | code_view 单一产出点未变，属性判定改消费它；strip_comments 只加 raw 分支、字符语义保持（655 文件对拍证据） |

## 5 验证与终态

| 项 | 结果 |
|---|---|
| 变化面门禁 | prodsynth/ifletsynth/hygsynth/dialectsynth/dialect/rusthyg/iflet/hygqualified **8/8 PASS** |
| selftest | PRODFACE 56 / IFLET 26 / HYG 31 / DIALECT 19 条双向 + rust_lex 7 夹具全过 |
| 真树对拍 | iflet 0 站点；rusthyg open305/qual50 与基线逐字节一致；dialect 0 finding / 合规 287 |
| 反例双向 | 两候选 victim 修前漏报→修后正确报，control 对照证明判据未被放宽 |
| py_compile | prod_face / iflet_ok_scan / rust_hygiene_scan / dialect_audit 全 OK |

**终态提交**（三仓按文件 add、UTF-8 无 BOM、无悬挂提交）：
```
根仓（修复）：dd14725  fix(gates,b220): prod_spans 双视图 raw 口径漂移 + dialect_audit raw 假绿根治
根仓（台账）：7e85acf  docs(b220): 台账 —— b219 双视图残留根治 + 方言 raw 假绿 + 报表跨租方案定稿
stepby-axum：无改动（报表 SQL 跨租维持挂账，方案已定稿）
stepby-vue ：无改动
```

**悬挂核查**：`git fsck --no-reflogs --unreachable` 无悬挂提交。
