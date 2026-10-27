# 批九十八质量收口（2026-10-27）

> 范围：安全导出面（CSV 公式注入 / 截断可见性 / 行投影 / 重资源闸）、xlsx 公式安全回归锁、
> SQL 插值面参数化、AI NL2SQL 护栏与执行预算、导出族 blob 错误体、静态守卫掩码器盲区。
> 全部改动均为真实实现（无占位/TODO/假功能），每条新判据都配了反证或对照组。

## 1. 结论

本轮共落地十二组改动（七组安全/契约面 + 五组收口期失败可见性，后者见 §7.2）：

| 编号 | 改动 | 关键风险/缺陷 |
|---|---|---|
| N-98-1 | 审计留痕 CSV 导出：OWASP 公式前缀中和 + 导出行投影 + 重资源闸持许可 | 操作人昵称等业务字段可直接诱导 Excel 求值；导出读入 5 万行 before/after 快照大字段；CSV 链路在 `export:excel` 闸上不占许可 |
| N-98-2 | 前端 CSV 导出走共享 `utils/csv.ts` | AI 面板导出只处理 `"`/`,`/`\n`，未中和 `= + - @ \t \r`，且漏了 `\r` 引号 |
| N-98-3 | xlsx 文本单元格公式安全回归锁 | “文本写成字符串单元格”此前只是实现事实，没有判据；`read_xlsx_rows` 会把公式错误与字符串都折叠成文本，看不出差别 |
| N-98-4 | SQL 插值面参数化与标识符单一判据 | Initialize 的表/列探测、OAuth 保留 client_id 自检、RSA 私钥回写存在字符串拼接与手写单引号转义 |
| N-98-5 | AI NL2SQL 护栏重写 + 执行超时 + 提示词对账 | 逗号连写表名可绕过白名单；`LIMIT 100000000` 原样放行；子查询/UNION/OR 可绕开逐表租户谓词；SQLite 执行完全无界；提示词规则编号重复且与守卫口径不一致 |
| N-98-6 | 导出族 blob 错误体解析 | 导出请求的错误体也是 Blob ⇒ `data.msg` 恒 undefined，资源闸的 429 文案（点名入口 + Retry-After）在界面上只剩通用“请求过于频繁” |
| N-98-7 | 静态守卫掩码器识别关键字后的正则字面量 | `return /[",\r\n]/` 被当除法，正则里的引号开启永不闭合字符串 ⇒ 文件余下部分整片被掩掉（实测让 `utils/csv.ts` 的活性自证 `expected 500 to be 501`） |
| N-98-8 | 监控健康页失败可见 | `/metrics` 与连接池是 best-effort 支路，失败只留下“指标空白 / 连接池 0”，首次失败还永远停在“加载中”——两种形态都与真实采集结果同形 |
| N-98-9 | 数据规则页失败态 + 末页回退 + 确认单点 | 列表请求失败与“没有规则”同形；删掉末页最后一条后停在空页而前页仍有数据；删除确认绕过共享 `confirmAction` |
| N-98-10 | 用户列表响应竞态守卫 | 快速切部门/翻页时先发后到的响应把旧条件的结果盖在新条件上（筛选器写 B、表格显示 A） |
| N-98-11 | AI 历史删除确认 | 物理删除无确认，误点即永久丢历史（删除按钮就在每行操作列） |
| N-98-12 | 报表订阅“全部投递失败”不得推进 `last_run_time` | 旧实现无论成败都在末尾写执行时间 ⇒ 调度器把“一封都没发出去”记成“本轮已成功”，下一个 cron 周期前不再重试 |

## 2. N-98-1 审计留痕 CSV 导出

### 2.1 公式注入

`src/audit/handler.rs::csv_escape` 原先只做 RFC 4180 引号。留痕里的 `operator_name`、
`row_pk`、`changed_fields` 全部来自业务数据：低权用户把自己的昵称改成
`=HYPERLINK("http://evil","x")`，平台审计员导出后用 Excel 打开即触发外带。现改为：

1. 以 `=` `+` `-` `@` `\t` `\r` 开头的字段前缀单引号（Excel/WPS/LibreOffice 均按文本处理）；
2. **纯十进制数值豁免**（`-42` / `+3.5` / `-1e3`）——它们本身不会被求值，加前缀反而
   把数值列变成文本；`+inf` / `-NaN` 这类 `f64` 能解析但非十进制的形态不豁免；
3. 前缀必须**先于引号**，避免 `"'=…"` 这种各软件解释不一致的形态。

单测覆盖六类前缀、数字豁免、`\r` 引号、危险前缀 + 逗号/引号的组合、以及端到端
`build_csv`（危险昵称 + 主键必须带前缀、`operator_id=-1` 保持数值）。盘上变异：
把 `neutralize_formula` 改成恒等返回 ⇒ 三条新用例同时红（既有两条保持绿），还原后
`diff -q` 逐字节一致并 `touch` 到当下。

### 2.2 导出行投影

`SysAuditChangeRepository::find_all_filtered` 原先返回整表 `Model`，把
`before_data` / `after_data`（整行 JSON 快照）一并读进内存。CSV 只输出八列元信息，
5 万行上限下这些 JSON 是纯浪费，且可能达到数百 MB。现新增
`AuditChangeExportRow` 列投影（8 列），由 `select_only().columns([...])` 直接查回；
过滤/排序仍与分页共用 `build_filtered`，口径不变。

### 2.3 重资源闸

路由层的 `export_gate` 只做“闸满即早拒”（`precheck`，不占许可）。xlsx 族的许可由
`export_to_excel_with_fields` 构造点持有，而审计 CSV 不走该构造点 ⇒ 并发的 CSV 导出
谁都不占用 `export:excel` 的 8 路预算。现 handler 在 `export_changes` 之前
`try_enter(HeavyEntry::ExcelExport)`，并把该接线登记进
`heavy_entries_are_wired_into_handlers_before_their_work` 的反查表（18 个文件 /
23 条接线点）。取闸必须排在重活之前，由既有顺序判据逐行反查。

### 2.4 截断可见性

CSV 导出的 `export_changes` 受 `EXPORT_MAX_ROWS` 限制，但响应此前不标截断。现与 xlsx
族同口径：`is_export_truncated(count)` 在 `>= EXPORT_MAX_ROWS` 时设置
`X-Export-Truncated: true`；前端 `exportAuditChange` 消费拦截器挂在 Blob 上的
`_truncated` 并弹 `common.exportTruncated`。判据双向：刚好到上限必须为 true、少一行
必须为 false（只测一侧时把 `>=` 改成 `>` 也能过）；前端测试同时钉“有标记必须提示”
与“无标记不得打扰”的对照组。

## 3. N-98-2 前端 CSV 公式注入

新增 `src/utils/csv.ts::csvEscape`，与后端 `is_plain_number` 同口径：
危险前缀中和 → RFC 4180 引号（含 `\r`）。AI 面板 `exportCsv` 改用它，删除页内私有
`esc`。`src/utils/csv.test.ts` 12 例覆盖六类前缀、数字豁免、`inf/NaN` 反证、
引号/换行/`\r`、null/undefined。

## 4. N-98-3 xlsx 文本单元格锁

`xlsx` 侧刻意**不**做前缀中和——它写的是字符串单元格，公式只能由 `write_formula`
产生。新增单测直接用 calamine 断言：`=HYPERLINK("http://evil","x")` 经
`build_xlsx_inner` 回读必须是 `Data::String` 且文本逐字相等。此前 `read_xlsx_rows`
把错误与字符串都折叠成文本，这条类型断言才真正区分“字面量”与“公式”。

## 5. N-98-4 SQL 插值面参数化

- `initialize::oauth_sso::{sso_table_exists, sso_has_column}`：SQLite 的库表清单、
  PG/MySQL 的 `information_schema` 查询全部改为绑定参数；SQLite 的
  `PRAGMA table_info(...)` 不支持绑定 ⇒ 拼接前过共享的
  `common::sql_dialect::is_valid_identifier`（`[A-Za-z_][A-Za-z0-9_]*`）。
- OAuth 保留 `client_id` 撞名自检、RS256 私钥回写：绑定参数，删除手写
  `replace('\'', "''")`。
- AI 白名单表名：读取侧过滤非法标识符并 WARN（收敛可查询面），保存侧在任何
  `write_key` 之前 400（`error.ai.allowed_table_invalid`，zh/en 双份）——六键是逐条写的，
  校验放在写了一半之后会留下半应用配置。`AiService::build_schema` 再校验一次作为执行
  边界兜底；PG/MySQL 的 schema 查询同样参数化。
- `common::sql_dialect::is_valid_identifier` 配双向单测（大写/下划线/数字尾巴放行，
  引号/分号/空格/点号/注释符/非 ASCII 拒绝）。
- `AiService::build_schema` 的 PG 分支补 `AND table_schema = current_schema()`：`information_schema.columns`
  是全库视图，同名表在别的 schema 里也有行；不限定会把两套列混成一份 schema 喂给 LLM
  （MySQL 分支的 `DATABASE()` 是同一口径，此前 PG 漏了这一半）。

## 6. N-98-5 / N-98-6 / N-98-7

见 §1 表格；实现与判据细节由对应文件的模块文档与单测承载：

- `src/ai/sql_guard.rs`：词法化重写，逐表租户谓词、子查询/UNION/OR 拒绝、
  LIMIT 改写、危险函数拒绝；9 条新单测。
- `src/ai/service.rs`：执行预算 `[ai].timeout_secs`（LLM 与受控 SQL 同预算）、
  提示词规则编号去重并与守卫口径对齐（禁止子查询/UNION/OR、逐表谓词写法）。
- `src/integration_tests/ai_config.rs`：非法表名 400 且 enabled/白名单保持原值。
- `src/utils/request.ts::readBlobErrorBody`：JSON Blob / ArrayBuffer / 非 JSON /
  空消息归一；真实 service + 桩适配器证明拦截器真的用了它。
- `src/utils/e2eSuiteScanKit.ts`：关键字后的正则字面量识别；配
  “关键字后正则不得吞掉余下文件”与“属性名不是关键字”的正反用例。

## 7. 未改动项与理由

- `initialize/menu.rs`、`initialize/flow.rs` 的 `format!` SQL：值全部来自仓内常量
  （菜单表 / 演示流程定义），没有外部输入面；改动只会增加噪声。
- `repository/gen_table.rs` 与 `data_rule_service.rs` 各自的标识符校验：两处规则
  刻意更窄（后者只允许小写），属各域白名单口径，不强行并轨。
- 多步写路径（角色新增/修改/删除、用户角色分配、数据规则绑定）实测均已使用事务，
  无部分写缺口。
- **a11y / collect-warnings 的 56 条路由清单本轮不扩**：清单外还有 15 条菜单页
  （AI 面板与配置、租户空间、流程定义、报表设计器/大屏、数据规则、审计留痕等），
  主套件与 deep 已覆盖其渲染与交互，但**无障碍巡检未覆盖它们**——这是已知缺口，
  不是“已证明无问题”。扩面会同时抬 `a11y-full` 与 `action-inventory` 两条基线
  （56 → 71 页）并需要成批处理新暴露的 a11y 违规，按“换判据必须与重生成基线同批”
  单列批次处理，本轮不做。

## 7.1 收口期判据修复：F33 页面渲染改用正地标

主套件首轮权威跑（`b98_main_full5.log`）在 F33 `/dashboard` 报了一次失败，两处失败
（单条 + 12 项聚合）同源。取证与处置：

- **复现**：同功能隔离复跑 `--feature=33` 两次，均 17/17 全绿 ⇒ 不是稳定产品缺陷。
- **根因**：判据是"正文不得包含裸 `401`/`未授权`"，而看板的统计卡片与"最近操作日志"
  的耗时列本来就会渲染数字；页面数据里凑出 `401` 就把"渲染成功"判成"401 错误页"。
  失败 detail 只打正文前 80 字，命中的词在正文深处 ⇒ 复盘时无法归因。
- **改法**：`/dashboard` 必须有 `统计概览`、`/user/profile` 必须有 `基本资料`
  （错误页不含这两个地标）；`Vue warn` 仍禁止。`visitPageRendered` 失败时点名
  命中的禁止词 + 偏移 + 40 字上下文。判据本意（"渲染的是目标页而不是错误页"）
  不变且更强——正地标无法被页面数据误伤。
- **复核**：`--feature=33` 17/17；随后主套件在同一份 `main.mjs` 上重跑全量并作为
  权威轮（见 §8）。配方 RUN-RECIPE §3.111 ⑥。

## 7.2 收口期补充：失败可见性与本地状态（N-98-8..N-98-12）

这五项都属同一族缺陷：**失败态与“真的没有数据”同形**，或**本地状态与请求结局脱钩**。

- **健康页（N-98-8）**：`loadMetrics` / `loadDbPool` 改返回 `boolean`，`loadHealth`
  用 `Promise.all` 收两路结局，任一失败置 `loadError`；顶部 `el-alert`
  （`data-test="health-load-error"`）带重试，主链路数据照常渲染（失败不吞数据）。
  回归锁 `src/views/monitor/health/healthPage.test.ts` 四例：全成功无告警（对照组）、
  `/metrics` 失败告警且主数据仍在、连接池失败同样告警（分母是两路）、主链路失败后
  重试成功告警消失。
- **数据规则页（N-98-9）**：`loadError` + 告警条 + 重试；分页走
  `pageAfterEmptyResult`（只在本页有数据但为空时回退一页；筛选无结果不白发请求）；
  删除改用共享 `confirmAction`（取消折叠为 `false`，不抛错）。
- **用户列表（N-98-10）**：`listSeq` 序号守卫，`then` / `catch` / `finally` 三处同判——
  既防旧响应覆盖新条件的结果，也防旧请求提前关掉新请求的 loading。
- **AI 历史（N-98-11）**：物理删除前 `confirmAction`，取消不报错。
- **报表订阅（N-98-12）**：`delivery_attempts` 统计真实投递尝试，`attempts > 0` 且
  邮件 + 站内信均为 0 时返回 `error.report_sub.push_all_failed`（zh/en），**不写**
  `last_run_time`；无尝试（渠道全关/收件人为空）仍按“本轮已完成”处理，不制造假红。
  集成用例：停用 site 渠道 ⇒ 手动触发非 200 且 `last_run_time` 保持 NULL；恢复渠道后
  同一订阅必须 200 并写入时间（反证：不是把订阅推送整体关掉）。

## 8. 门禁结果

权威轮全部在最终字节上执行：前端最终产物 `index-DRMEz5HH.js`（5,825,428 字节，11:46
构建，各浏览器入口段首预检“新鲜且与服务一致”；本轮共构建两枚包，第二枚由提交前
`prettier --write` 规整后重建，两枚逐字节差异 **20 字节**，逐处为健康页 `__scopeId`
哈希与 About 页 `__BUILD_TIME__` 数字，无代码差异）；后端 exe 在源码仅注释改标
（`b95`→`b98`）后重建，重建前后逐字节差异 **33 字节 / 109,619,200**，全部落在 PE
TimeDateStamp、内嵌 `build_ts=…` 串与 RSDS GUID（`.text` 无差异），重启后电池重跑。

**最终包上的浏览器取证**：a11y 全站重跑 **560 / 0**（`b98r_a11y2.log`，03:52:37–03:57:22Z）；
主套件定点复跑 `--feature=91-101` **58/58**（含 `/system/dataRule` 渲染与角色回显）、
deep `--feature=2` **55/0**（健康检查页），证明被 `prettier` 触及的两个视图在新包上照常工作。
main 与 deep 全量跑在第一枚包上（源码逻辑相同，差异仅为格式化的空白与 scopeId），
按 ㊲ 的“产物差异必须逐处归类”口径记档。

- **后端**：`cargo fmt` / `clippy -D warnings` / `docgate` 全 EXIT=0；
  `cargo test -j 4 --lib` **1779 passed / 1 ignored**（门禁内 176.23s）；
  `integration_tests::` 唯一名 **350**；`-p governance` 24 / `-p migration` 12。
- **前端**：`vue-tsc --noEmit` 0 错、`eslint .` 0 告警；vitest **131 文件 / 1486 例**
  全绿（37.28s）。
- **main 全量**（第一枚包）：`b98r_main_full2.log`，`.exit`=0，会话 01:17:33–01:50:21Z；
  `✅ PASS` 1257 + `⏭ SKIP` 8 + ❌0 = **1265**，与汇总行
  `总计: 1265 通过: 1265 失败: 0 其中 SKIP: 8` 同源互证；点击落地失败 0 条 /
  pageErrors 0；数据集 `full=true / planned=attempted=144 / zero=[] / envAbort=0`。
- **deep 全量**（第一枚包）：`b98r_deep_full.log`，`.exit`=0，**93 模块 / 1366 ✅ / ❌0 / 32 SKIP**
  （3219.0s），数据集自证窗口 01:51:19.900–02:45:03.951Z、`totalVerdictRows=1398`、
  `planned=attempted=93`、`zero=[]`、`envAbort=0`；93 条模块结束行求和 = 1366/0。
- **a11y**：最终包 `b98r_a11y2.log`，`.exit`=0，56 路由 / **PASS=560 / FAIL=0**
  （03:52:37–03:57:22Z；第一枚包 `b98r_a11y.log` 同数 560/0）。
- **电池**：`_logs/b98r_gates4.log`，**PASS 80 / FAIL 0 / UNRUN 0**（851s），
  80 条 `--- <name> EXIT=0` 凭证逐条回数。电池内关键明细：
  - actgate：404 动作 / 覆盖 100% / 点击证据 338（83.7%）/ backlog 44→44 /
    stateLocked 22→22 / 行内动作面 59→59 / 56:56 落定（最慢 /tool/swagger 3953ms，
    通道=请求静默 56 / 时间兜底 0）/ 逐页明细与基线完全一致。
  - backendlog：窗口 01:16–04:12Z（覆盖 main + deep + 两轮 a11y + 电池 actgate/perfthrottle），
    **2959 条**（INFO 2905 + WARN 53 + ERROR 1）/ 扫描 54 / 已登记 54 / 未登记 0 /
    非 tracing 行 0 / 允许表未命中 0 / 允许表 25 条 / 条件型豁免未触发但生产者仍在 7 /
    整机停顿 0。
  - operlog：同窗 **596 条操作 / 99 条失败 / 已登记 99 / 未登记 0 / 允许表未命中 0**
    （允许表 83 条；电池内窗口止于 03:58Z 的那一把 596/99 同结论）。
  - clickfail：deep 9 条失败 / 1 条未救回（`deep|M81` 对话框关闭动画，已登记）/
    3 类形状 / 未登记 0；main 0 条；两路断面 01:17–02:45（跨度 1.5h < 8h），探针 OK。
  - console 豁免账：11 条全部真实命中 / 条目命中 16 次 / 主通道 16 / 整页兜底 0。
  - endpcov：197 条写路由 / 触达 106 种 / 未触达 106 条全部签名且与基线逐条一致
    （基线窗口已按本轮 deep 断面重生成，`--update-baseline` 与 `--gate` 同数）。
  - storm：230 键 / 7173 次出网，无密度退步（1 项近零翻倍按绝对下限放行并留痕）。
  - testdata：全部判据 0（时序前置满足，最近 oper_log 写入距今 57 分钟）；
    dbstate：CRIT 0 / WARN 0 / INFO 4（表 66）；tenant-audit：全量扫 534 文件 /
    候选 8（R6=1、R8=7）/ 基线差集 0；link-audit：tables 65 / routes 426 / apis 344 /
    pages 133，L1/L2 = 0；tsexport、helmmatrix、nginx、sensitive route 全过。
- **种子漂移**：按 b87 配方 `rm data/seed-check.db` 后用**当前 exe** + `SERVER_PORT=8094`
  重建（`seaql_migrations` 127 = 仓内 127 个迁移文件、67 张表、`sys_menu` 252 行），
  `seed_diff` **漂移 0 / 豁免 89 / PENDING 0**。
- **首轮 78/2 的两条红（已逐条修好，非产品回归）**：
  1. `vitest`：新加的 `healthPage.test.ts` mock 了 `useMotion` 却只返回 `{}`，
     组件模板调用 `staggerChildren(0)` ⇒ 4 例全红。修法是 mock 补齐
     `{ fadeInUp, staggerChildren: () => ({}) }`；单文件复跑 4/4 通过、全量 131/1486。
  2. `operlog`：允许表里有一条“TOTP 绑定会话过期 ⇒ 400”的登记本轮零命中——
     它来自更早一次被中止的并发运行，本批主套件不再产生该形态。按“未命中的豁免
     必须报撤销”走 `--retire-stale` 真删（允许表 84→83），退役后复判
     “允许表 83 条，全部本轮命中”通过。


## 9. 提交与树哈希

| 仓库 | 提交 | 提交前 `git write-tree` | 提交后 `HEAD^{tree}` | 变更 |
|---|---|---|---|---|
| `stepby-axum` | `8524688` | `a5f46b2b…` | `a5f46b2b…` | 18 文件 / +1406 −238 |
| `stepby-vue` | `eb100c9` | `cc9645b9…` | `cc9645b9…` | 22 文件 / +818 −64 |
| 根仓 | `dec3eb8` | `1c00aefd…` | `1c00aefd…` | 10 文件 / +308 −32 |

- 三仓的提交前树与提交后树**逐字符相同** ⇒ 钩子在提交时没有改写任何字节（b88 ㊲）。
- `stepby-vue` 的 pre-commit（lint-staged：`eslint --fix` + `prettier --write`）在提交时
  跑过两次（手跑一次、钩子一次），两次都留下备份：`5f02743`（手跑前，tree `9a0fb37`）
  与 `eb5de94`（钩子前，tree 与 `HEAD^{tree}` 相同）。两枚已在 §10 归档。
- lint-staged 唯一改写的文件是 `tests/e2e/RUN-RECIPE.md`（表格对齐 + 续行标记归一），
  **没有触碰任何进入产物的源码** ⇒ 最终包（`index-DRMEz5HH.js` / 5,825,428 字节）与
  后端 exe（`build_ts=1793069666`）都是在提交字节的源码上构建并服务的；最终包上的
  a11y / 电池 / 定点用例见 §8。
- 本台账 §9/§10 的补记提交为 `2515906`（其自身哈希由更后一次文档提交承载——递归截止于此处）。

## 10. 悬挂提交

- 三仓 `git fsck --dangling --no-reflogs`（只读，不带 `--lost-found`）：
  **不可达提交 0 枚**（根仓 / `stepby-axum` / `stepby-vue`）。
- 本轮 lint-staged 的 2 枚备份逐枚定性后归档：
  - `5f02743`（手跑 lint-staged 前）：`^{tree}=9a0fb37` 与 `HEAD^{tree}` 差 1 个文件
    `tests/e2e/RUN-RECIPE.md`；逐行核对差异为 prettier 把续行 `+` 归一为列表项 `-`
    并重排表格对齐，**无未提交内容**。
  - `eb5de94`（提交钩子前）：`^{tree}=cc9645b` 与提交后 `HEAD^{tree}` **逐字符相同**、
    `git diff --name-only` 0 文件 ⇒ 结构上未携带未提交内容。
  - 归档：`git commit-tree <HEAD tree> -p 34cdc30 -p 5f02743 -p eb5de94` ⇒ `91bc979`，
    `refs/archive/lint-staged-backups` 前移；`dangling-audit-baseline.json` 的
    `archived` 28 → **30 枚**、`dispositions` 28 → **30 条**，逐枚 `rev-list` 覆盖核对通过。
- 非 commit 残留按实登记（承 N-91-1，属可接受的历史 blob/tree）：
  根仓 1 tree / `stepby-axum` 1 tree / `stepby-vue` 35 blob + 5 tree
  （vue 的 blob 比 b96 记录多 1，来自本轮提交重写文件的旧版本）。
- `dangling_audit.py` 门禁：`不可达提交 0 枚 / 归档引用覆盖 30 枚 / 基线=有 ⇒ 无新增`；
  `--selftest` 30 条双向通过。

