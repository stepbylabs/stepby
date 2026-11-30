# 质量批次 b420（2026-12-01）

> 开轮基线（`_b420_gates_baseline.log`，全电池 **PASS 115 / FAIL 5 / UNRUN 7（共 127，2096s）**）：
> - FAIL `libtest`：**环境**——Redis 闸门查询 `timed out` ⇒ 认证层 fail-closed 503，
>   `integration_tests::report_dataset::test_b128_...` 单条红（2946 passed / 1 failed）。同机另一项目
>   正在跑 `cargo build --release` + `cargo test` 抢 CPU，Redis 槽位排队 30s 后超时。收口时复跑归零（见 §五）。
> - FAIL `cfgparity` / `cfgparitygate`：本轮新增配置字段后 `config_schema.rs` 未重生成（已 `--emit-schema` 修）。
> - FAIL `tenant`：本轮新增查询缺租户谓词（已按类登记，见 §二.3）。
> - FAIL `testdata`：**探针造数的物理残留**（5 张表 8 行），已清理并复跑归零（见 §二.4）。
> - UNRUN 7：`docdelta`（提交后判据，设计内）+ `actsynth`/`actgate`/`backendlog`/`operlog`/`endpcov`/`clickfail`
>   （需浏览器套件/时间窗口，本轮为变化面轮，设计内）。
> 节奏：变化面轮（b419 已跑全量 libtest 2947）。

## 一、立案（回码 + 真机取证）

| # | 缺陷 / 能力缺口 | 取证 | 根因 |
|---|------|------|------|
| 1 | **备份响应体回传服务器绝对路径** | 真机：`POST /system/backup` → `"filePath":"\\\\?\\D:\\Projects\\stepby\\stepby-axum\\backups\\20261201_025951_….db"`；`GET /system/backup/list`、`GET /system/backup/{id}` 同源（三条出口共用 `entity::sys_backup_log::Model`）。前端 `types/api/system/backup.ts` 声明了 `filePath` 但 **`.vue` 视图层零引用**——下载/恢复一律按 `backupId` | `Model` 直接序列化，`file_path` 是 DB 里的真实绝对路径。该字段对外价值为零、侦察价值为全部（盘符 / 部署目录 / Windows 扩展长度前缀）。同族纪律：`common::redact` 早就有 `file_name_of`，C.9 的口径是"源头只报 file_name"——**结构化响应字段从来没被这条纪律覆盖过**（它此前只管日志与错误文案） |
| 2 | **租户数据包（`tenant_export`）无任何自动收敛手段** | 回码：整库备份有 `RETAIN_SUCCESS_BACKUPS = 10` + `find_excess_success_ids`（只收 `manual`/`auto`）；`tenant_export` 被**明确排除**（注释："租户留档不参与轮转"）⇒ 它是全仓唯一"只增不减"的备份产物。每次导出一个租户几十~几百 MB 的 JSON，清理路径只有管理端逐条手删 | "留档不轮转"是**有意的语义决策**，但它只回答了"不要按份数删"，没回答"那什么时候删"。缺口在**没有可配置的收敛能力**（开源部署方的合规周期各不相同），不在"默认删得太凶" |
| 3 | 探针"自己造数自己清理"的承诺**只到软删** | 真机：跑完 `flows job lockout ws` 后 `testdata` 门禁立刻报 5 处软删残留（`sys_user`3 / `sys_dept`2 / `sys_role`1 / `sys_post`1 / `sys_dict_type`1）；`residue-cleanup` 的形状清理（`b<N>`+`probe`）一次清掉 29 行 | 本仓业务表是软删（`del_flag='2'`），探针走产品 `DELETE` 接口 ⇒ 物理行仍在。脚本头注释写的"自己清理"在**产品语义**上成立、在**库态语义**上不成立，而 `testdata` 门禁判的正是后者 |

## 二、修法（全部真实现，无占位）

| # | 落点 | 说明 |
|---|------|------|
| 1 | `common/redact.rs` | 新增 `file_name_only(&str)`（末段，兼容 `/` 与 `\`，尾部分隔符不返回空串、空串回 `<unknown>`）与 `serialize_file_name_only`（serde `serialize_with` 入口）。与既有 `fold_abs_paths`（自由文本 → `<path>` 占位）分工：结构化字段要保留"是哪个文件"的语义，只去目录 |
| 1 | `entity/sys_backup_log.rs:25` | `file_path` 字段挂 `#[serde(serialize_with = "...serialize_file_name_only")]`——**挂在字段上而不是逐个 handler 改值**：list / info / create 三条出口共用同一份 Model，手改必然漏一条。反序列化面不受影响（`serialize_with` 只改出口），`delete_backups` / `restore` 内部仍用 DB 真值 |
| 1 | `service/sys_backup_service.rs:133` | `BackupCreateVo.file_path` 同挂属性（create 是**独立 VO**，与 Model 是两条出口，缺一条就等于没修） |
| 1 | `stepby-vue/src/types/api/system/backup.ts` | 两处 `filePath` 补注释：值只有文件名、不得用于拼路径、下载走 `backupId` |
| 2 | `config/settings.rs:1922` | `BackupConfig.tenant_export_retain_count: usize`，`0`（默认）= 不清理 = 改造前逐字节等价（留档删不删由部署方决定）；`>0` = 保留最近 N 份 |
| 2 | `repository/sys_backup_log.rs:132` | `find_excess_tenant_export_ids(keep)`：只收 `backup_type='tenant_export'` + `status='success'`，倒序 skip keep。**与整库备份分池计数**——混池会出现"导一次数据包挤掉一份整库备份"，即留档动作导致可恢复性下降 |
| 2 | `service/sys_backup_service.rs:1466` | `cleanup_excess_tenant_exports()`（读配置）→ `prune_tenant_exports_to(keep)`（可显式传参，配置读取与"选谁删"分别可证伪）。删除复用 `delete_backups`（canonicalize 路径二次校验 + spawn_blocking），不新写删除实现 |
| 2 | `service/sys_backup_service.rs:1454` | `export_tenant_package` 成功后调用（fail-open：清理失败只 WARN，不影响本次导出——与 `create_backup` 的轮转完全对称） |
| 2 | `scheduler/mod.rs:2426` | 每日清理轮调用一次，**排在 `retention_mode=keep` 早退之前**：`keep` 说的是"日志不清理"，不该连带关掉备份产物收敛（否则两个无关开关被一个字段绑架）。keep 档下若收敛失败，结局**如实上报**而不是被"跳过"洗掉 |
| 2 | `scripts/tenant-audit-allow.json` | 登记 `find_excess_tenant_export_ids` + 调用点，理由（类 C 后台任务 + 类 4 平台专属）：收敛目标是**整机磁盘**、返回值只在服务内部转成删除 id、从不回给客户端；多租户读侧走既有的 `find_page_filtered` + `ensure_backup_visible` |
| 3 | `scripts/realtime_probe.py` 头注释 + `TESTING.md` | 写明"清理 = 产品语义的软删"，物理残留由 `residue-cleanup.mjs` 的形状判据收敛，并给出可执行收尾命令 |
| 4 | `scripts/config_parity_scan.py --emit-schema` | 重生成 `config/config_schema.rs`（已知路径 156 / 开放前缀 1）；`config.toml.example` 补 `[backup].tenant_export_retain_count` 说明（含与整库轮转的区别） |
| 5 | `common/disk_space.rs`（新模块） | 落盘前的磁盘余量判据：`required_bytes(hint) = max(hint × 1.25, 256MB)`、`headroom_is_sufficient(free, hint) = free > required`（**严格大于**）、`free_bytes_for(path)`（sysinfo `Disks` 按**最长挂载点前缀**匹配，容器里 `/` 与 `/data` 必须选后者）、`human_bytes`（文案用）。三条设计取舍写进模块文档：**取不到可用空间一律 fail-open**（容器 bind mount 与路径前缀对不上，拒绝会让那台机器永远备份不了——比写满盘更确定的事故）、**估不出来用保底余量兜底**（不因为没历史就跳过检查）、**判据是纯函数**（否则只能在"恰好快满"的机器上验证） |
| 5 | `service/sys_backup_service.rs` | `ensure_disk_headroom(hint)`：取不到 ⇒ WARN + 放行；不够 ⇒ 400 + 文案点名"可用多少 / 需要多少"（两处数值都由 `disk_space::required_bytes` 算，文案与判定同源）。**整库备份**用"最近一次成功备份体积"当估计（`find_excess_success_ids(0)` + `find_by_id`，两处都已登记）；**租户数据包导出**传 `None` 走保底余量（体积与租户数据量成正比、拿不出估计）。两处都排在插入 `running` 占位行**之前**——否则被拒的那次会留一条永不终结的任务行（b418 的孤儿形态） |
| 5 | `locales/zh-CN.yml` / `en-US.yml` | `error.backup.insufficient_disk`（双语言，`%{free}` / `%{need}` 占位） |
| 5 | 判据 | `disk_space::tests` 4 条（判据边界含"恰好等于余量必须拒"与"极大估计不得回绕成够"、`free_bytes_for(cwd)` 必须可观测、缺路径不 panic、`human_bytes`）+ `disk_headroom_wiring_tests` 2 条（两个入口都必须过闸且早于 `insert`；正控：两条入口取到的不是同一段函数体） |

### 探针扩面（本轮新增 4 个子命令，真机 49 条断言）

| 子命令 | 覆盖 | 关键判据（都能红） |
|---|---|---|
| `upload` | multipart 上传 → 列表可见 → 逐字节下载 → 白名单拒收 → 删除 | 回填字节数 `==` 上传字节数；下载内容**逐字节相等**；`.exe` 必须 400；删除后列表不可见；重复删除不 5xx |
| `gen` | `db/list` → `importTable` → 详情列元数据 → 预览 → 打包 ZIP → 删除 | 预览必须同时出 SQL/后端/前端**三类**产物；预览内容必须引用真实表与列；ZIP 可解且文件名集合 ⊇ 预览键集（两条出口同源）；删除后列表清零 |
| `report` | 数据集增删查 → 明文回填 → 试跑 → 坏 SQL 拒收 → 大屏存取 | 试跑列名 `==` 模板列、且返回真实行（不是回显模板）；出参不含 SQL 明文；非 SELECT 必须 400 **且不落库**；大屏 `layoutJson` 读回原样、`schemaVersion` 已落库 |
| `backup` | 列表 → 详情 → 按 `backupId` 下载 → 创建 → 清理 | **每条 filePath 不得含 `/` 或 `\`**（缺陷 1 的真机判据）；下载不依赖 filePath；创建响应同验；本轮产物即时删除（不占磁盘、不给下一轮留垃圾） |

## 三、同类横向检索（四维，AGENTS 铁律 3）

| 维度 | 检索键 | 命中点与判定 |
|---|---|---|
| 同一判据（绝对路径出口） | `entity/*.rs` 中含 `path`/`dir` 的 `String` 字段 | 全仓 3 处：`sys_backup_log.file_path`（**已修**）、`sys_op_recording_step.path`（HTTP 请求路径，非文件系统 ⇒ 不同）、`sys_oauth_client.redirect_uris` / `sys_oauth_provider.redirect_uri`（URL ⇒ 不同）。另查 `file_path` 字面在 `service`/`handler` 的其它出现：只有备份族与 `common/upload.rs`（内部构造，不进响应） |
| 同一入口（备份路径的出口） | `BackupCreateVo` / `SysBackupLogModel` | 两条独立类型 = list/info（Model）与 create（VO），**都挂了属性**；`download` 走 `backupId` + 响应头文件名（`http_download` b139 已收口，与本次无关） |
| 同一入口（备份产物保留） | `RETAIN_SUCCESS_BACKUPS` / `find_excess_success_ids` / `cleanup_excess_backups` | 整库族（manual/auto）保持原样（固定 10 份）；本次新增的是**被排除在外**的 tenant_export 族。两族共用 `delete_backups` 删除链路（含路径校验），不产生第二份删除实现 |
| 共享工具调用方 | `file_name_only` / `serialize_file_name_only` | 新增函数，调用方仅两处（entity 字段 + VO 字段）+ 单测。未改动 `fold_abs_paths` / `file_name_of`（它们服务日志面，语义不同） |
| 渲染分支（前端消费方） | `filePath` in `stepby-vue/src/**` | 只有 `types/api/system/backup.ts` 两处类型声明，`.vue` 零引用 ⇒ 值变文件名对页面无影响（已补注释防误用） |
| 工具契约（探针清理语义） | 探针"自己清理"的承诺 vs `testdata` 判据 | 全仓只有 `realtime_probe.py` 自称造数自清；`main.mjs`/`deep-e2e.mjs` 走 `residue-cleanup` 的物理清理。已把两者的语义差写进探针头注释与 TESTING.md，并给出收尾命令 |

## 四、候选排除（扫描后证伪，附证据）

| 候选 | 结论 | 证据 |
|---|---|---|
| 备份完全没有保留机制（"磁盘只增不减"） | **证伪：整库备份有轮转** | `create_backup` 成功后 `cleanup_excess_backups()` → `find_excess_success_ids(10)`；`delete_backups` 同事务删文件+行。真实缺口只是 `tenant_export` 那一族（§一.2） |
| 搜索不重置页码（第 N 页搜索得空列表） | **证伪：共享 composable 已重置** | 扫全仓"有 `el-pagination` + 有 `pageNum` + 未用 `useCrudTable`"的页面：`useCrudTable.handleQuery` 首行即 `queryParams.value.pageNum = 1`；手写页 `handleQuery` 全部命中 `pageNum = 1`（脚本 `_scratch/_b420_pagenum.py` 实测可疑 0 个）；`dept`/`menu`/`mySession` 是树/不分页 |
| `/system/file/list` 响应包 `data` 导致前端列表恒空 | **证伪：前端已双形状兼容** | `views/system/file/index.vue:242` 同时读 `r.data?.rows` 与 `r.rows`（b70 双轨漂移修复时已收口，有守卫测试 `api/system/file.test.ts`） |
| 代码生成把 `datetime_text` 这种非法类型写进 DDL | **证伪：是 SQLite 的真实列类型** | 库内 `sys_dict_type` 的 DDL 就是 `create_time datetime_text`（SeaORM 在 SQLite 上的 `DateTimeWithTimeZone` 映射）；预览里的 SQL 是 SQLite 方言、且标注"仅供参考"；MySQL/PG 部署下 `db_list` 读 `information_schema`，类型正常 |
| 备份创建未做磁盘余量检查（写满盘会让全站 500） | **确认成立，本轮已落地**（从候选表移入 §二） | 见 §二 第 5 行：`common::disk_space` + 两个落盘入口接线 + 顺序锁 |

## 五、验证

**后端静态**：`cargo check --all-targets --all-features` EXIT=0（2m23s）；`cargo fmt -- --check` FMT=0；
`cargo clippy --all-targets --all-features -- -D warnings` **EXIT=0**（58s，无警告输出）。

**后端测试**：**全量 libtest 2962 passed / 0 failed / 1 ignored**（490.81s；b419 为 2947，本轮 +15 = 脱敏 4 + 保留 3 + 余量闸 6 + 接线 2）。
分组：`path_redaction_tests` 4/4；`tenant_export_retention_tests` 3/3（其中库级用例在真实迁移库上跑，8.1s）；
`service::sys_backup_service::` 全组 **27 passed / 0 failed**（含既有 restore 契约与租户可见性）；`common::disk_space::` 6/6。

**变异三刀（一次编译验四把锁，全部转红）**：

| 变异 | 转红的判据 | 证据 |
|---|---|---|
| entity 删掉 `serialize_with` | `backup_log_model_serializes_only_file_name` + `both_backup_path_exits_declare_serialize_with` | 序列化回绝对路径；形状锁点名"某条出口没挂脱敏属性" |
| repo 去掉 `backup_type='tenant_export'` 过滤 | `excess_ids_only_cover_tenant_export_success` | 实得 `[9101..9105, 9201]`——**manual 混进数据包清单**，正是"分池"要防的交叉影响 |
| 调度器把收敛块搬到 `keep` 早退之后 | `cleanup_round_prunes_tenant_exports_before_keep_early_return` | 报"必须排在 keep 早退之前（当前顺序相反）" |

还原方式：`cp` 备份覆盖 + `touch` 三个文件（不用 `git checkout --`，也不用 `mv`——`mv` 会把 mtime 带回变异前，cargo 复用变异产物）。
还原后复跑同组 **25 passed**。

**余量闸的两刀（分开跑，因为两个入口在同一测试里顺序判定，第一刀会遮住第二刀）**：

| 变异 | 结果 |
|---|---|
| `create_backup` 的闸搬到 `insert` 之后 | 红：`当前顺序相反（gate=1723 insert=1619）` |
| 删掉 `export_tenant_package` 的闸（其余不变） | 红：`没接磁盘余量闸 ⇒ 该入口仍可能把盘写满（全站 500）` |

两刀都被单独抓到 ⇒ 这条判据同时覆盖"接没接"与"接在哪"，不是纯存在性检查。
`common::disk_space` 自己的 6 条测试里，有两条是**首版就踩中的真坑**被测试当场抓出
（Windows `\\?\` 前缀让挂载点匹配恒假；`u64` 里的 `saturating_mul` 让极大估计反而要求更少空间）。

**同批修正的既有锁（本轮真实回归）**：第一次全量 libtest 红在
`scheduler::tests::cleanup_inner_every_err_arm_records_failure_and_folds_outcome`——它数清理轮里
`failures.push(` 的臂数（12），我新增的备份产物臂让它变成 13。这正是该锁注释里写着的 b400 教训
（"新增一类清理必须同批改计数锁"，b397/b398 曾漏改导致该测试恒红两批）。已同批把计数改 13、
文案补第 13 臂、并新增一条"该臂必须真的是备份产物保留"的断言。**教训**：改清理轮必须同批跑
`scheduler::tests::cleanup*`，不能只跑自己新写的测试。

**门禁（变化面 20 把，28s）**：`docnum / heading / mdtable / eol / cfgparity / pcdisc / placeholder /
tenant / probe / rusthyg / dialect` 全部 PASS → **PASS 20 / FAIL 0 / UNRUN 0**。
另外单跑：`config_parity_scan.py --gate` 零漂移 + `--selftest` **53 条双向** SYNTH_OK；
`tenant-audit.mjs --full --gate` **PASS**（全量 602 文件 / 候选 9 条，基线键 1 → 1）；
`test-data-audit.mjs` **全部判据为 0**（先跑 `cleanupE2eResidue` 清 251 行探针残留，其中 239 条 shared_kv 过期行）。

**真机探针（12 子命令）**：`python scripts/realtime_probe.py all` → **FAIL 合计 0**。新增四个子命令 **49 条断言**
（upload 11 / gen 13 / report 15 / backup 10）。本轮修复的真机证据：
```
[PASS] 列表 filePath 已脱敏（无目录结构） | 样例='20261201_025951_d509fbc85f0f49a58942601c793b722b.db'
[PASS] 详情 filePath 已脱敏 | filePath='20261201_025951_….db'
[PASS] 创建响应 filePath 已脱敏 | filePath='20261201_035251_….db'
```
（改造前同一字段是 `\\?\D:\Projects\stepby\stepby-axum\backups\20261201_…db`。）

**前端**：`npx vue-tsc --noEmit` 无输出；`npx eslint src/types/api/system/backup.ts` EXIT=0；
`npx prettier --check` 通过；`npx vitest run` 受影响的 2 个文件 **16 passed**
（`views/system/backup/backupPage.test.ts` 7 + `api/system/file.test.ts` 9）。

## 六、本轮新增的常驻判据（下一轮必跑）

| 判据 | 位置 | 何时必跑 |
|---|---|---|
| `path_redaction_tests`（4 条） | `service/sys_backup_service.rs` | 改备份响应类型 / 改 `common::redact` 后 |
| `tenant_export_retention_tests`（3 条） | 同上 | 改备份轮转 / 清理轮 / `[backup]` 配置后 |
| `cleanup_inner_every_err_arm_records_failure_and_folds_outcome`（13 臂） | `scheduler/mod.rs` | **任何**往清理轮加一类子清理时同批改计数 |
| `realtime_probe.py upload/gen/report/backup` | `scripts/realtime_probe.py` | 改文件上传 / 代码生成 / 报表数据集 / 备份链路后 |
| 探针收尾清理语义 | 探针头注释 + `TESTING.md` | 跑完探针必接 `residue-cleanup`（否则 `testdata` 红） |

## 七、提交与收口

- `stepby-axum` **51bacf7**（8 文件，+393/-8）：路径脱敏 + 数据包保留 + 清理轮臂数锁 12→13。
- `stepby-axum` **a386f22**（5 文件，+343）：磁盘余量闸 `common::disk_space` + 两个落盘入口接线（本轮从"候选排除"翻成立案的第 4 项）。
- `stepby-vue` **1b55592**（1 文件，+8）：两处 `filePath` 类型注释。
- 根仓 **fffceda**（10 文件，+529/-10）：探针扩面 + TESTING/CHANGELOG/台账 + 配置生成器形态 + 租户审计豁免。
- 根仓 **a2bc1dc**：悬挂基线登记。
- 根仓 **ccc2d15**：余量闸入账 + 台账收口（含行尾归一）。
- 根仓 **5085d49**：租户审计登记 `find_excess_success_ids` 的第二个消费点（登记时踩到"`_doc` 里 ASCII 双引号让整表 JSON 解析失败 ⇒ 审计器降级成空表、一次报 142 条候选"的坑，已改中文引号并复核 `json.load`）。
- 悬挂处置：`stepby-vue` 新增 1 枚 lint-staged WIP（`1a57c94`），树哈希 `bb071c4` = HEAD `1b55592` 整树、
  `git diff --stat` 空输出 ⇒ 内容已着落；`git commit-tree HEAD^{tree} -p e026f51 -p 1a57c94` 并入
  `refs/archive/lint-staged-backups`（链尾 **01c9eb1**），dispositions 写逐枚证据后 `--update-baseline`。
  复跑：合计 **27 枚** / 归档覆盖 **260 枚** / 无新增不可达提交。
- 三仓工作树收口后 `git status --short` 均为空。


