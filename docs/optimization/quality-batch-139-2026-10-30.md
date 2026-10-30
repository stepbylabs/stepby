# b139 质量批次 —— 代码生成「自定义路径」三重假功能收口、Content-Disposition 单一实现、ZIP 可复现（增量轮）

> 轮次：**b139 增量轮**（下一次全量轮为 b140）。依据 AGENTS《测试门禁全景》轮次节奏：
> 本轮只跑**本批产生变化的判据 + 影响面 + 收口静态/数据面**，并在 §4 逐项写清"为什么它不受影响"。
> 时间：2026-10-30。HEAD 起点：根仓 `a4d618c` / axum `9ecc145` / vue `d5360bd`（b138 收口轮）。

## §0 一句话

「生成代码（自定义路径）」这条链路上，**前端拿的是 ZIP、却按 JSON 解析；后端存着 `gen_path`、却从不读；
而界面上写着"成功生成到自定义路径"**——三件事各自独立、合起来是一次结构完整的假成功。
本轮把它做成真链路：`genPath` 从死字段转为**压缩包内目录前缀**（后端真实消费 + Zip Slip 防线），
前端改真实 blob 下载并按结局提示；顺带把 `Content-Disposition` 的六处手拼收编成单一实现，
把 ZIP 条目顺序从 `HashMap` 换成 `BTreeMap`（同输入两次字节相同）。

## §1 立项与取证（HEAD 断面）

### 1.1 单表生成是三重假功能（链路上每一段都不做真事）

| 环节 | HEAD 断面 | 后果 |
| --- | --- | --- |
| 前端请求 | `api/tool/gen.ts:121-126` 用主通道 `request({ url, method: 'get' })`，**没有** `responseType: 'blob'` | `application/zip` 响应被当 JSON 解析，字节直接丢弃 |
| 前端判定 | `utils/request.ts` 拦截器 `const code = data.code \|\| 200`——ZIP 解析出的对象里没有 `code` | 请求**必然**判成功（没有任何失败信号能到达调用方） |
| 后端 | `service/gen_table_service.rs::gen_code` 从不读 `gen_table.gen_path`，也不写磁盘 | 数据库里 `gen_path` 是纯死字段（默认值 `"/"`） |
| 界面 | `views/tool/gen/index.vue:327-332` 在 `.then` 里弹 `gen.msg.genCustomSuccess`（旧文案「成功生成到自定义路径：{path}」） | 文件从未到达浏览器，用户却被告知已生成到磁盘 |

同一页的「批量生成」走的是 download 插件（真下载），只有单表生成走了主通道——**同一个按钮组里两条通道**，
这正是"同一件事写两遍就有两个严格度"的现场。

### 1.2 `Content-Disposition` 六处各自拼、三种降级路径

勘察实测 6 处 `/attachment; filename=/`（生产码，排除测试）：

| 站点 | 非 ASCII 文件名时的实际结局 |
| --- | --- |
| `common/excel.rs` | 唯一正确：清洗 + RFC 5987 `filename*=UTF-8''` |
| `audit/handler.rs` | `&str` 直接进响应头元组（axum 内部转换失败即 500） |
| `sys_backup_handler.rs` | `HeaderValue::from_str` 失败回落固定名 `backup` |
| `sys_oper_log_handler.rs` | 失败回落固定名 `oper-log-archive.jsonl` |
| `tool_gen_handler.rs::gen_code` | `if let Ok(..)` **静默不设头**（浏览器按 URL 末段猜名） |
| `tool_gen_handler.rs::batch_gen_code` | 固定 `batch.zip`（本轮施工中补收编） |
| `sys_user_handler.rs:301` | 固定 `user_import_template.xlsx`（**本轮新写的形状锁第一次真跑抓出来的**） |

三条不同的降级里只有第一条是设计，其余都是"没想到"：用户侧统一表现为**下载名不对**，服务端没有任何信号。

### 1.3 同一个表两次生成的 ZIP 字节不同

`render_templates` 返回 `HashMap<String, String>`，ZIP 条目按迭代顺序写入 ⇒ 内容完全一致的两个包字节不同，
无法做校验和/缓存/跨环境比对。本批把 `PreviewCodeVo` 改为 `BTreeMap`（预览与打包共用同一份产出）。

## §2 实施

### 2.1 新公共件 `src/common/http_download.rs`（单一实现）

- `sanitize_filename`：移除 CRLF / NUL / 引号 / 反斜杠（防头注入与破坏引号结构），其余控制字符→`_`；
- `rfc5987_encode`：只保留 attr-char，其余按 UTF-8 逐字节 `%XX`；
- `build_content_disposition(filename, fallback)`：ASCII 直接 `filename="…"`；含非 ASCII 给 ASCII 兜底 +
  `filename*=UTF-8''…`；兜底名本身也清洗并校验为 ASCII（否则退化为 `download`）；
- `content_disposition_header`：**必有头**——构造失败回落 `attachment; filename="download"`，
  这是"静默不设头"的对立面。

六处调用点全部改用该实现（`excel` / `audit` / `backup` / `operlog` / `gen_code` / `batch_gen_code` / `user 导入模板`）。

### 2.2 `gen_code` 消费 `path` 前缀（死字段转正）

- handler 新增 `GenCodeQuery { path: Option<String> }`，透传给 service；
- service `sanitize_zip_path_prefix`：按 `/` 分段，`..`/`.`/空段归一（`a//b` → `a/b`，`/` → 平铺），
  拒绝反斜杠 / NUL / 控制字符 / 长度 > 200 / 绝对路径 / Windows 保留字符（`< > : " | ? *`，部分解压器会拒绝或截断）；
- 打包时条目名拼为 `{prefix}/{template_path}`；`prefix` 为空即平铺（与批量生成的多表子目录同构）。

**为什么 `"/"` 必须是"平铺"而不是"绝对路径错误"**：`sys_gen_table.gen_path` 的数据库默认值就是 `"/"`——
把它判成 400 会让默认配置直接不可用（本函数第一版正是这么写的，被 §3 的单测第 5 条钉住）。

### 2.3 前端：单表生成改真实下载并按结局提示

- `api/tool/gen.ts`：`genCode()` → `genCodeUrl(tableName, pathPrefix?)`，只构造地址（与 `batchGenCode` 同构），
  `"/"` 与空白不下发 `?path`；
- `plugins/download.ts`：`runDownload` / `saveAs` / 三个入口**返回结局**（`true` = 已交给保存通道，
  `false` = 失败且已上报一次）。此前调用方拿不到结局，只能 `await` 结束就弹成功——这正是本缺陷的机制；
- `views/tool/gen/index.vue`：两个分支都 `downloadPlugin.zip(...).then((ok) => ok && msgSuccess(...))`；
  成功文案改为「已按前缀 {path} 打包并发起下载，请留意浏览器下载记录」（`saveBlob` 的 `true` **不证明落盘**，b112 口径）。

### 2.4 i18n 文案纠偏（zh/en 同改，叶子集合保持对等）

| 键 | 旧 | 新 |
| --- | --- | --- |
| `genTypeTip` | 默认为 zip 压缩包下载，也可以自定义生成路径 | 两种方式都下载 zip 压缩包；目录前缀只是把文件组织到压缩包内的指定目录下 |
| `genTypeCustom` | 自定义路径 | 按目录前缀组织 |
| `genPath` | 自定义路径 | 压缩包内路径前缀 |
| `genPathTip` | 填写磁盘绝对路径，若不填写，则生成到当前 Web 项目下 | 如 module/system；留空或 / 表示平铺在压缩包根目录，不允许 .. 或绝对路径 |
| `genPathReset` | 恢复默认的生成基础路径 | 恢复默认为平铺（/） |
| `genCustomSuccess` | 成功生成到自定义路径：{path} | 已按前缀 {path} 打包并发起下载，请留意浏览器下载记录 |
| `genZipSuccess` | （新增） | 已发起下载，请留意浏览器下载记录 |

## §3 判据与盘上变异

### 3.1 后端形状锁（`http_download::tests::content_disposition_is_built_only_by_this_module`）

- 采集面：`prod_scan` 生产码（`strip_test_code` + 注释置空 + 自身豁免 + `require_volume(300 文件 / 20k 行)`）；
- 判据：任何一行同时含 `attachment;` 与 `filename=` ⇒ 红；
- **采集面活性正控**：六个已知下载站点必须在面里，且都含 `http_download::content_disposition_header`；
- **合成双向**：`format!("attachment; filename=\"{}\"")` 必抓；`content_disposition_header(...)` 不得误报。

### 3.2 后端集成测试（`integration_tests::tool_gen::test_gen_code_zip_entries_follow_path_prefix`，5 段）

① 建表 + 导入；② 缺省生成：`content-type` / `content-disposition: filename="…zip"` / 条目**不带**调用方前缀；
②b 同输入两次**逐字节相同**；③ `path=module/system`：条目数不变、全部带前缀、集合 = 前缀 + 缺省条目名；
④ `../etc` / `/etc` / `a\b` / NUL 四种穿越输入一律 400；⑤ 清理。
新增 `TestContext::send_binary`（下载族的结论在字节与响应头里，`send_raw` 读成 `Value::Null` 是盲区）。

### 3.3 前端判据（`src/api/tool/gen.test.ts` 10 例 + `plugins/download.test.ts` +5 例）

- `genCodeUrl` 的 6 条纯函数断言（无前缀 / `/` / 空白 / 编码 / 表名编码 / 批量契约不变）；
- 接线反查：视图必须导入并调用 `genCodeUrl`、**不得**出现 `\bgenCode\(`、成功文案不得声称"生成到磁盘路径"；
- `runDownload` 的结局：成功 `true`；网络失败 / 非 blob 错误体 / 空载荷 / 保存通道抛错一律 `false` **且已上报**。

### 3.4 盘上变异（每支只红自己那条腿）

| 变异 | 改动 | 预期 | 实测 |
| --- | --- | --- | --- |
| A | `gen_code` 忽略 `path_prefix`（`let prefix = String::new()`） | 只红集成测试"带前缀"段；两条前缀单测保持绿 | 集成 `FAILED`（`tool_gen.rs:355`）、`zip_path_prefix` 两条 **ok** |
| B | 前缀清洗去掉 `sanitize_path_component`（穿越段放行） | 单测 traversal + 集成 400 段红；归一化单测绿 | 单测 `FAILED`（`gen_table_service.rs:2570`）+ 集成 `FAILED`（`tool_gen.rs:375`），归一化条 **ok** |
| C | `sys_backup_handler` 改回裸拼 `attachment; filename="{}"` | 只红形状锁，其余 5 条绿，并点名到行 | `FAILED`，点名 `sys_backup_handler.rs:384/388`，其余 5 条 **ok** |
| D1 | 视图不再用 `genCodeUrl`（手拼 URL） | 只红"导入并使用 genCodeUrl" | 恰 1 条红 |
| D2 | 自定义分支去掉 `if (ok)` 判断（不读结局） | 只红"必须读 download 结局" | **首轮照常绿** ⇒ 判据太宽（见下） |

**D2 自曝（本批最重要的判据教训）**：第一版判据是"函数体内出现过 `.then((ok) => { if (ok) …`"，
而 `handleGenTable` 有**两个**调用点（自定义分支 + 批量分支）——把自定义分支的结局判断删掉后，
批量那一处仍满足该正则，**照常绿**。这与 AGENTS ㉞(c)"接线反查要计数，不要'存在'"是同一形状：
"这个文件里提到过它"不能证明"每个入口都接了它"。
修法是把判据改成**按调用点逐个判**（`split('downloadPlugin.zip(')` 后每段都必须以
`.then((ok) => {` 开头且紧跟 `if (ok) modal.msgSuccess`），并额外要求两个分支各用各的文案（防接错）。
改后 D2 恰红 1 条、正确代码 10/10 绿。

## §4 验证矩阵（增量轮：本批变化面 + 影响面 + 收口必跑）

> 轮次档位：**增量轮**（下一次全量轮 b140）。三仓都有改动：`stepby-axum` 新增公共件与路由参数、
> `stepby-vue` 改下载通道与 i18n、根仓改文档。

### 4.1 后端

`stepby-axum` 有改动（新增 `common/http_download.rs`、`gen_code` 收 `path`、6 处收编），按影响面实跑：

| 判据 | 实测 | 说明 |
| --- | --- | --- |
| `cargo test -j 4 --lib` | **1900 passed / 0 failed / 1 ignored**（1901 个用例，169.27s） | b138 断面 1894 passed / 1 ignored ⇒ **+6**。按用例名集合做差：新增 **9**（`common::http_download::tests` 6 + `integration_tests::tool_gen::test_gen_code_zip_entries_follow_path_prefix` 1 + `service::gen_table_service::gen_table_template_tests` 前缀清洗 2），消失 **3**（`common::excel::tests` 的三个同名用例**迁入** `http_download`，不是删除）。`9 − 3 = 6` 与 passed 差值逐条对得上 |
| `cargo fmt --all -- --check` | EXIT=0 | 首跑 EXIT=1（`http_download.rs:199/238`、`integration_tests/mod.rs:804`、`tool_gen.rs:295/306/321`），`cargo fmt --all` 后复跑 0 |
| `cargo clippy -j 4 --all-targets -- -D warnings` | EXIT=0，**0 warning** | |
| `cargo test -j 4 -p governance` | **24 passed** | 与 b132 同数（本批未动治理注册表） |
| `cargo test -j 4 -p migration` | **12 passed** | 与 b132 同数 |
| `cargo doc --no-deps --document-private-items`（`RUSTDOCFLAGS=-D warnings`） | EXIT=0，**0 warning**（1m 50s） | 新公共件的 rustdoc 链接全部可解析 |

### 4.2 前端

`stepby-vue` 改动面 = 8 改 + 2 新增（`src/api/tool/gen.test.ts`、`tests/e2e/zip-inspect.mjs`）。

| 判据 | 实测 | 说明 |
| --- | --- | --- |
| `vitest run`（全量） | **222 文件 / 2104 例全绿**，EXIT=0，49.92s | b138 断面 221 / 2089 ⇒ **+1 文件 / +15 例** = `src/api/tool/gen.test.ts` 10 + `src/plugins/download.test.ts` +5，逐项对得上 |
| `eslint`（改动文件） | EXIT=0 | |
| `prettier --check`（改动文件） | EXIT=0 | 首跑 2 个文件不合规（`src/types/api/tool/gen.ts` 长期未过 prettier、`tests/e2e/main.mjs`），按 ㊲ **先手跑钩子的动作**（`prettier --write`）再复跑 = 0 |

**本批有一次"既有守卫抓回本批新增代码"，已按根因修**（记在这里是因为它是本轮唯一一次首跑红）：

`unhandledPromise.guard.test.ts`（b72）首轮全量 vitest 报 **1 failed**，点名
`src/views/tool/gen/index.vue:330` 与 `:335` —— 本批新写的两条
`void downloadPlugin.zip(...).then((ok) => {...})` 没有 `.catch()`，正是"孤儿 Promise 链"。
修法不是给守卫加豁免，而是补 `.catch`（下载原语内部已上报失败并 `resolve(false)`，这一支兜的是
"成功提示自身抛错"，绝不能让拒绝逸出成 `unhandledrejection`）。补完后 `gen.test.ts` 的接线反查
又红了一次——prettier 把链折成 `downloadPlugin
  .zip(…)`，而判据按原文匹配
`downloadPlugin\.zip\(`；按 b128 ㉞「读语义不读字节」改成 `flatWs()` 去空白后比对，复跑 12/12 绿。

> 这次两连红是本批唯一自曝的判据脆弱面：**新增生产码要先过既有静态守卫**（它们是全量 vitest 的一部分，
> 只在收口跑），而**自己写的判据不能按排版匹配**。两条都已按根因修，没有放宽任何门禁。

### 4.3 浏览器面

前置：`cargo build` 重建 exe（**首跑 EXIT=101**——旧 exe 正被 `:8080` 占用，Windows 拒绝覆盖；
停掉 PID 7128 后重建 20.63s 成功），`node start-backend.mjs` 拉起 **PID 31236**，
日志 `stepby-axum/logs/b139_r1.log`。前端 `build:embedded` + `sync:embedded` + `check:embedded` 全 EXIT=0，
入口 **`/static/js/index-DIR5ojah.js` / 162,183 字节**；`build-freshness` 通过（"产物新鲜且服务即产物"）。

| 套件 | 实测 | 说明 |
| --- | --- | --- |
| main `--feature=66,157` | **28 / 28 通过、❌0**，EXIT=0 | `F0` 1 + `F66` 15 + `F157` 12；段首预检读同一枚入口；clickfail **0 失败 / 0 未救回 / 0 形状**（incremental） |
| deep `--module 3` / `15` / `17` | **29 / 14 / 10 ✅，合计 53✅ / ❌0** | `/tool/gen` 导入链 / `/tool/build` 的 `TreeNodeDialog` / `CodeTypeDialog`；与 b136 的 29/14/10 逐数相同 |
| a11y `--route=/tool/gen` | **10 / 10 PASS，`A11Y_EXIT=0`** | |
| backendlog `--gate` | **UNRUN（EXIT=2）** | 窗口 17:15→17:26Z：窗口内 **194 条 / WARN 8 全部已登记 / 未登记 0 / 非 tracing 行 0 / 整机停顿 0**；按 ㊱ 判"本轮不作数"（与最近全量轮 2026-10-29T14:45–15:32Z 不相交，窗口内只有分段轮流量），"允许表未命中 14"按口径闸跳过 |
| operlog `--gate` | **UNRUN（EXIT=2）** | 同口径；以**修复后起点** 17:19→17:26Z 读：**20 条操作 / 失败 0 / 未登记 0** |

**F157 首跑 5 条红全部是判据自己的缺陷，已逐条按根因修**（本节是本批唯一一处"判据坏而不是产品坏"，
逐条留证以免下一轮把它们当产品回归）：

| 首跑现象 | 根因 | 修法 |
| --- | --- | --- |
| ③ `table=无` | 详情端点载荷是 `{ data: { info, rows } }`，判据写成 `detail.data` | 改读 `detail.data.info` |
| ④ `code=undefined` | 由上一条派生：`{...undefined, ...patch}` 丢掉 `tableId`，后端 422 | 随 ③ 消失（复跑 `code=200 genType=1 genPath=module/system`） |
| ⑧ 条目无前缀 / ⑨ 找不到 entity | 同 ④（配置没写进去，仍走默认 `genType=0` 平铺） | 随 ④ 消失 |
| ⑩ `toast=无` | **先等满 8s 下载超时再采样提示**，而 `el-message` 3s 自消——提示早已消失 | 改成**与下载等待并行**的累积采样（b125 ⑤ 同族；复跑拿到后端理由原文 + 追踪号 `路径组件包含非法字符（不允许 .. / \）：..（追踪号：…）`） |
| 失败行残留（`PUT /tool/gen` 422 ×4、`DELETE /tool/gen/undefined` 400） | `if (!base) return` 在 `try` **之前**早退，`finally` 里"本轮导入则删除"从未执行 | 早退分支自己清导入行；复跑后 `sys_notice` 生成行不留存（本轮另手工删掉首跑残留的 307） |

> **窗口起点的处置沿用 b94 先例**：首跑的 4 条 422 与 1 条 400 是**我的判据写错**造成的失败写，
> 已从源头修掉；权威读数取修复后的 `17:19Z` 起（**不是**给这 5 条加永久豁免——那等于给一次性的
> 取证缺陷配常驻白名单）。

### 4.4 静态与文档面

`run-gates.py` 一把连跑 22 项（**不增删门禁，电池仍 82 把**）：

```
PASS 21 / FAIL 1 / UNRUN 0（共 22，33s）—— 唯一红的是 mdtable
```

| 判据 | 结果 | 说明 |
| --- | --- | --- |
| `mdtable` | **首跑 FAIL → 修后 PASS** | 红在**本批台账自己**：§1 的表格单元格里写了 `const code = data.code \|\| 200`，字面 `\|\|` 被守卫读成两个列分隔符（5 列 ≠ 表头 3 列）。按仓内既有写法转义成 `\|\|` 后复跑 0 处 |
| `headingsynth` / `heading` / `recover` / `assertscan` / `flagdisc` / `nclaimsynth` / `nclaim` / `pcdisc` | PASS | 文档面与判据面；`assertscan` 覆盖含本批新增的 `tests/e2e/zip-inspect.mjs` 与改过的 `main.mjs`（F157 无恒真断言） |
| `dangsynth` / `dangaudit` | PASS | 悬挂审计本体见 §6 |
| `prodsynth` / `hygsynth` / `ifletsynth` / `hygqualified` / `rusthyg` / `placeholderbg` | PASS | **本批新增 `src/common/http_download.rs` 进了这些扫描器的采集面**（按目录派生，不按名字枚举），新文件没有引入占位布尔 / `if let Ok` 折故障 / 裸 unwrap |
| `pgscan` / `tzaudit` | PASS | |
| `cfgparity` / `cfgparitygate` | PASS | 本批未新增配置项（`genPath` 是请求参数，不是配置） |
| `tenant --full --gate` | PASS | `gen_code` 只读 `sys_gen_table`（平台配置表，与 b74 轮 26 同一归属面），新增的 `path` 参数不引入租户数据读写 |

前端补漏三把（不进门禁表）：`deps:check` **无重复依赖**（68 个依赖声明）；`perf-budget` **10/10**
（首屏 **432.3/480KB(gzip)**、CSS 34.9/40、单 chunk 258.4/300、全部 JS 1884.6/1950、两枚哨兵 0）；
`vue-tsc --noEmit` 与 **全量** `eslint .` 均 EXIT=0。

## §5 文档与基线

**门禁条数不变**：本批未增删任何门禁（`GATES` 一字未改），`python scripts/run-gates.py --count` 现打 **82**。

| 载体 | 改动 | 实测/核对 |
| --- | --- | --- |
| `AGENTS.md` | 新增纪律条目 **67**（"字段存在"不等于"字段被消费"、下载返回值只证明到保存通道为止），含 (a)–(e) 五条子则 | 本轮三处独立假象、修法取"转正"而非删开关、形状锁要带活性正控、`saveBlob` 语义上限、接线反查按调用点计数 |
| `AGENTS.md` | 五处行首基线刷新：main `157 features` / deep `b139 定点 3 模块 53✅` / a11y `b139 单路由 10/10` / libtest `1900 passed / 1 ignored` / vitest `222 文件 / 2104 例`；另电池行补一句 b139 档位说明 | 数字全部来自本轮实测（§4），历史段落原样保留 |
| `TESTING.md` | 同两行（libtest +6 差集逐条点名；vitest +1 文件 / +15 例，含两连红说明） | 与 AGENTS 同源同数 |
| `docs/optimization/current-baselines.json` | `main.features=157`、`backend={libPassed:1900,ignored:1}`、`frontend={files:222,cases:2104}`、`generatedAt=2026-10-30T17:40:00+08:00`、`source` 追加 b139 段落 | `python scripts/doc_baseline_check.py` ⇒ **✅ 12 项一致**（`docnum` 扫的是行首现行单元格，历史段落不参与） |
| `docs/optimization/tenant-audit.{json,report.md}` | `generatedAt`（13:45→17:11Z）、`scannedFiles` **539→540**（新增 `src/common/http_download.rs`）、前端普查行 api 60→61 文件 | 结论未变（候选 8 条 / 基线差集 0）⇒ 按 b84 N-32 **保持原样不重写**，diff 只有这三类 |
| `docs/optimization/quality-batch-139-2026-10-30.md` | 本台账（新增） | §0–§7 |

**docnum 之外的人工核对**：AGENTS 与 TESTING 里本批新增的因果句都能指到 §1/§4 的实测读数；
没有把"预期下一次全量轮 1334 = 1322 + 12"写成已实测（main 全量本轮未跑）。

## §6 提交面闭环（钩子改写的不是工作树，是结论）

`stepby-vue` 的 pre-commit 是 lint-staged（`eslint --fix` + `prettier --write`），会改写已 staged 的文件再提交
（AGENTS ㊲）。本批 10 个文件在 vue 仓（8 改 + 2 新增：`src/api/tool/gen.test.ts`、`tests/e2e/zip-inspect.mjs`），
顺序按 ㊲ 三步走：

1. **先手跑钩子要做的事**：对 10 个文件跑 `prettier --write` + `eslint`——实测**全部 unchanged**（`main.mjs`
   在最近一次 F157 修补后已随之前一轮 `prettier --write` 定形），EXIT=0；全仓 `eslint .`、
   `prettier --check` 与 `vue-tsc --noEmit` 均 EXIT=0（§4.2）。
2. **重建受影响产物并重跑判据**：`build:embedded` + `sync:embedded` + `check:embedded` 全 EXIT=0，
   入口 `index-DIR5ojah.js` / 162,183 字节；main / deep / a11y 全部跑在这枚产物上（§4.3），
   后端 exe 重建后 `:8080` 由本批 exe（PID 31236）承载。
3. **用树哈希作证**：`git add` 之后、`git commit` 之前取 `TB=$(git write-tree)`，提交后取
   `git rev-parse HEAD^{tree}`，两枚逐字符相同才算"钩子在提交时一字未改"。

本批实测：

| 仓 | 提交 | `git write-tree`（提交前） | `HEAD^{tree}`（提交后） | 结论 |
| --- | --- | --- | --- | --- |
| `stepby-axum` | `0fec63a` | `21d9887e3e240925863be09d480b25b6c755d0b6` | `21d9887e3e240925863be09d480b25b6c755d0b6` | **逐字符相同** ⇒ 11 文件 / +635 −154（Rust 仓无 lint-staged 钩子） |
| `stepby-vue` | `e525b21` | `6b18d27827ec710760b15e5e4d9958f2c3777a8e` | `6b18d27827ec710760b15e5e4d9958f2c3777a8e` | **逐字符相同** ⇒ 钩子跑了 `eslint --fix` + `prettier --write`（10 文件）但**一字未改**，与第 1 步手跑结果一致 |
| 根仓 | `fe84777` | `e3d0515162901b41ff8cf749c0b1757787215f30` | `e3d0515162901b41ff8cf749c0b1757787215f30` | **逐字符相同** ⇒ 8 文件（台账 / AGENTS / TESTING / 基线 / 两个 tenant-audit 产物 / 两个子仓指针） |
| 根仓（补记 1） | `1347c7e` | `1448ba714bbc56ea1afe915fd4699ce97d507fc0` | `1448ba714bbc56ea1afe915fd4699ce97d507fc0` | **逐字符相同** ⇒ 台账 §5/§6 + 悬挂审计基线 |

钩子留下的一枚 `git stash create` 备份 **`baa7e18`**（`stepby-vue` 对象库）按 AGENTS ㉙ 处置：
其 `^{tree}` = `6b18d27…`（与提交前后**逐字符相同**）、`git diff --name-only baa7e18 HEAD` = **0 文件**
⇒ 结构上未携带任何未提交内容，不需要做 b86 §12 那套分层内容回查。已并入
`refs/archive/lint-staged-backups`（归档 tip `1b444bf`，父为旧 tip `dd1e95d` 与该备份），
证据写进 `dispositions`（74 → **75** 条）后 `--update-baseline` 落盘；复跑三仓审计：
根仓 0 / axum 0 / vue 1（`b4cf85f`，历史归档提交）⇒ **无新增不可达提交**（归档覆盖逐枚 `rev-list` 核对 73 → **74** 枚）。
清理一律不做（`git gc --prune` 不可逆，处置留人工裁定）。

> 本节的树哈希、归档 tip 与 dispositions 条数由随后的**补记提交**落盘（提交后才知道自己的 tree），
> 与 b138 的"补记 1 / 补记 2"同一做法；补记只改台账与悬挂基线，不改任何生产码。

## §7 已知边界与待处置

- **N-139-A**：`gen_type = '1'`（按前缀组织）目前只在**单表**生成时生效；批量生成仍是 `{table_name}/` 子目录。
  这是刻意的：批量没有"给一批表指定同一个前缀"的 UI 需求，后端 `batchGenCode` 也就不引入未使用的参数。
  将来若要支持，应在 `BatchGenCodeParams` 加 `path` 并复用同一 `sanitize_zip_path_prefix`。
- **N-139-B**：`Content-Disposition` 形状锁只认 `attachment;` + `filename=` 的组合。
  写成 `filename=foo`（无分号形式）或 `inline` 的下载不会命中——本仓没有这两种形态，且"下载"语义要求
  `attachment`，故不为此扩正则（扩了会让 `inline` 的图片预览也被卷进来）。
- **N-139-C**：ZIP 写入仍带 `SimpleFileOptions::default()` 的压缩参数；本批只钉了"同输入两次字节相同"，
  没有钉"跨版本/跨平台字节相同"（zip crate 升级可能改变 deflate 输出）。
