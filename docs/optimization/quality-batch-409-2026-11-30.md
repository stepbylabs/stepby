# 质量批次 b409（2026-11-30）

## 一、扫描方式与结论（全门禁电池 127 把）

本轮不先挑代码看，而是**把整副门禁电池跑一遍**（`scripts/run-gates.py`，127 把 / 1482s），
让既有判据当扫描器：判据红的地方就是这个仓库里**已经被证明过的问题**再次出现的地方。

`PASS 114 / FAIL 5 / UNRUN 8`。5 条红逐条定性如下（UNRUN 8 条为设计内：`docdelta` 是提交前判据、
`actsynth`/`actgate`/`perfthrottle` 需浏览器、`backendlog`/`operlog`/`endpcov` 需在线服务、`clickfail` 需 e2e 套件）。

| 门禁 | 红的形态 | 定性 |
|---|---|---|
| `vitest` | 4 文件 5 例：`useRemoteOptions.ts:117` 孤儿链 / `alert` 页两处接线字面量 / `report/sub` 站点字面量 / 告警下拉两例行为断言 | ❌ **立案 b409-1**（b393 防抖收口的残留面 + 一条实质缺陷） |
| `cfgparity` + `cfgparitygate` | `ai.history_max_per_user` 结构体有、模板一字未提（C1 能力不可发现）；生成物 `KNOWN_CONFIG_PATHS` 陈旧 | ❌ **立案 b409-2** |
| `testdata` | 4 个**轮次探针族**（`bN.probe` / `bN-probe` / `bN_smoke_*` / `bN-smoke`）有测试信号、无任何清理谓词覆盖；`sys_dict_type` 软删残留 2 行 | ❌ **立案 b409-3** |
| `hygqualified` | 已定性豁免表 24 条里 1 条本轮零命中：`sys_backup_service.rs :: std::fs::create_dir_all(&dir)` | ❌ **立案 b409-4**（b402 重构后锚点失效） |
| `libtest` / `clippy` / `migtest` / `docgate` / `fmt` / `dialect` / `tenant` / `nclaim` 等 110 把 | 全 PASS | ✅（后端子仓本轮无代码改动，只有模板与生成物） |

## 二、b409-1：b393 防抖收口遗留的三处判据 + 一条实质缺陷

b393 把 `remote-method` 从"每敲一个字符发一次查询"改成绑防抖版（`searchDebounced`，300ms 窗口），
并把全仓 5 处绑定全部换绑。**换绑做了，钉住旧绑定的判据没跟着改**——于是三条判据从此恒红，
红点被推到与它们无关的批次：

| 位置 | 旧判据 | 现状 | 处置 |
|---|---|---|---|
| `src/utils/loadBeforeWrite.guard.test.ts:599` | 钉 `:remote-method="searchChannels"` | 生产已绑 `searchChannelsDebounced` | 改钉防抖版（判据原意"真的接了远程搜索"不变） |
| `src/utils/pageSizeLimit.guard.test.ts:111` | 站点表钉 `:remote-method="searchReports"` | 同上（`report/sub/index.vue:194`） | 同上 |
| `src/views/monitor/alert/alertOptions.test.ts:206` | "后发先回"连调两次 remote-method，期望发两次请求 | 防抖把两次合并成一次 ⇒ `slow.promise` 永不被 resolve ⇒ **30s 超时** | 用假定时器让两个窗口各自到点（判据仍是"慢的旧结果不得覆盖新结果"） |
| `src/views/monitor/alert/alertOptions.test.ts:232` | "失败可见"断言告警出现 | 上一例超时留下**未消费的 `mockXxxOnce`**，本例第一响应拿到"成功" ⇒ 假红 | `beforeEach` 改 `vi.resetAllMocks()`（清 once 队列，不只是调用记录） |

### 实质缺陷：`useRemoteOptions.searchDebounced` 的孤儿 Promise 链

`useRemoteOptions.ts:117`（改造前）是 `void search(keyword.value).then(() => { … })`——**一条无人认领的
Promise 链**（b72 静态守卫点名）。`search` 自己虽然吞掉了全部错误，但"当前不抛"不是结构保证：
将来在 resolver 里加一行就可能抛成未处理拒绝，而这里没有任何 catch 会看见它。

改法：抽 `settleAfterDebounce(waiting)` 为 async helper，`try { await search(...) } finally { 逐个 resolve }`。
对外契约（被合并的调用者**恒被 resolve**、失败态仍由 `loadError` 驱动 UI）不变，但结构上不再有
"没人认领的拒绝"这条路径。`unhandledPromise.guard` 复绿即为证。

## 三、b409-2：`ai.history_max_per_user` 能力不可发现

`stepby-axum/src/config/settings.rs:2996` 新增了 `history_max_per_user`（b404 的每用户历史窗口），
但出厂模板 `config/config.toml.example` 的 `[ai]` 段**一个字都没提**——按 AGENTS 的"能力矩阵文档化"，
这是**能力不可发现**：运维看模板会以为 AI 历史无限留存，而实际默认 500 条封顶。

处置（两步，缺一不可）：

1. 模板补 `history_max_per_user = 500` + 三类说明（为什么是条数窗口而不是日期保留期、预算估算、
   `0` = 不裁剪的逃生口语义）；
2. `python scripts/config_parity_scan.py --emit-schema` 重生成 `src/config/config_schema.rs`
   （`KNOWN_CONFIG_PATHS` 少一条 ⇒ 该键在运行时会被报成"拼错的键"，即"合法配置被当成错误"）。

顺带把同段 `max_concurrency` 从"只靠 ⑰ 末段同名豁免被放行"改为**真正写进模板**（含"启动只读、
不进 sys.ai.\* 热更面"的理由）——它此前在模板里也不存在，只是被跨段同名豁免挡住了。

## 四、b409-3：轮次探针族没有清理谓词（每轮累积）

`test-data-audit` 的判据是集合式的：库里出现的**任何**测试命名族，必须被 `residue-cleanup.mjs`
的某条 DELETE 谓词覆盖，否则判"清理盲区"。本轮实测 4 族零覆盖：

| 表.列 | 族 | 典型值 |
|---|---|---|
| `sys_config.config_key` | `bN.probe` | `b408.probe` |
| `sys_config.config_name` | `bN-probe` | `b408-probe` |
| `sys_dict_type.dict_type` | `bN_smoke_N` | `b408_smoke_1796002134_deleted_1005` |
| `sys_pat.name` | `bN-smoke` | `b408-smoke` |

来源是**每轮收尾的运行时冒烟**（启动真实二进制打接口，造完即弃），与 e2e 套件的 `e2e%` 族同性质，
但命名不同 ⇒ 谓词面没长出来。修法：`residue-cleanup.mjs:71-86` 补 4 条探针族谓词
（`dict_data_probe` 排在 `dict_type_probe` 之前，先子表后本体），形状取 `GLOB 'b[0-9][0-9][0-9]_*'`
这类**三位数字段**而不是 `LIKE 'b%'`——后者会命中任何 b 开头的真实数据。轮次编号进四位数时
`testdata` 会重新把新族报成盲区（这正是这把审计存在的意义），届时再加一段。

清理器实测删掉 19 行（`dict_type_probe=5 / pat_probe=1 / config_probe=1 / users=1 / shared_kv_expired=9 / recording_replay_task_e2e=2`），
审计转全绿。

## 五、b409-4：卫生豁免锚点随 b402 重构失效

`rust_hygiene_scan.py` 的"已定性豁免表"以**被豁免那一行的原文**为锚点（函数名锚点＝窗口一失效就静默
放过，b71 教训）。b402 把备份目录收紧为 0700 时把实现搬进了 `common::atomic_write::ensure_private_dir`，
`sys_backup_service.rs` 的生产码里**一行 `std::fs::create_dir_all(&dir)` 都不剩**（只剩三处测试夹具的
`.expect("建夹具目录失败")`）⇒ 该条恒"未命中"。

退役该条并留痕（同 b326 退役 ws_handler 裸 send 的处置）：锚点零命中留着就是给未来同类裸写留后门。
契约本身未变——`ensure_backup_dir` 仍是同步函数，唯一生产调用点是
`ensure_backup_dir_async` 里的 `spawn_blocking(ensure_backup_dir)`（`sys_backup_service.rs:438`）。

## 六、同类横向检索（铁律三）

| 维度 | 检索键 | 判定 |
|---|---|---|
| 同判据（钉 `:remote-method="searchXxx"` 的字面量） | `grep -rn ':remote-method="search'` 在 `*.ts` / `*.vue` 全仓 | 命中 3 处（`loadBeforeWrite` × 2、`pageSizeLimit` 站点表 × 1），全部同缺陷 ⇒ **已连带修复**；`remoteMethodDebounce.guard.test.ts` 已是全仓兜底（绑回非防抖版即红），无需新增 |
| 同入口（初始加载 vs 远程输入流） | 4 个消费页（alert / flow / message-template / report-sub）的 `search` 与 `searchDebounced` 调用面 | 初始加载一律用 `search`（不防抖，`alert:546`、`flow:717`、`message/template:472`、`report/sub:339`），输入流一律用 `searchDebounced` —— 与组合子文档的分工一致 ✅ |
| 同渲染分支（模板绑定） | 全仓 `:remote-method` 5 处 | 全部 `*Debounced` ✅（`remoteMethodDebounce.guard` 绿） |
| 共享工具的全部调用方 | `useRemoteOptions` 的 4 个消费页 + 3 个测试文件 | 孤儿链修复后跑 `useRemoteOptions.test.ts`（11 例）、`alertOptions.test.ts`（5 例）、两个守卫、`unhandledPromise.guard` 全绿 |
| 配置面（新增键的三处登记） | 结构体字段 / 模板 / 生成 schema | `history_max_per_user` 三处齐（`settings.rs:2996`、`config.toml.example:842`、`config_schema.rs` 由 `--emit-schema` 生成）；`max_concurrency` 补进模板以摆脱 ⑰ 豁免依赖 |
| 测试数据命名族（探针族） | `test-data-audit` 的 blind 报表 | 4 族全部补谓词；e2e 的 `e2e%` 族谓词未动（两族并存，各自覆盖） |

## 七、验证结果

| 项 | 结果 |
|---|---|
| `vitest` 全量（`--maxWorkers=4`） | 362 文件 / 3284 例：修前 **4 文件 5 例红**；修后 **3284 passed / 0 failed**（290s） |
| 变化面定向 | `useRemoteOptions` 11/11、`alertOptions` 5/5、`unhandledPromise.guard` 4/4、`loadBeforeWrite.guard` 11/11、`pageSizeLimit.guard` 7/7、`remoteMethodDebounce.guard` 1/1 |
| 变异（两刀，均观察具体失败消息） | ① `search` 里去掉 `guard.isCurrent(ticket)` ⇒ "后发先回"39ms 精确红（不是超时），报 `expected … to contain '新渠道'`；② `catch` 里去掉 `loadError.value = true` ⇒ "失败可见"红（`expected false to be true`）。两刀均 `cp` 还原 + `touch` 后复绿 |
| `cfgparitygate` / `cfgparity`（selftest） | 修前 `C1 ai.history_max_per_user` + `KNOWN_CONFIG_PATHS` 陈旧；修后 gate 0 漂移、selftest ㉓ 转绿 |
| `testdata` (+`--selftest`) | 修前 5 条发现（4 盲区 + 软删残留 2 行）；清理后 **全部判据为 0**，selftest 98 条双向绿 |
| `hygqualified` / `rusthyg` / `iflet` | 修前 1 条零命中；修后 0 未命中，`rust_hygiene_scan --selftest` 33 条双向绿 |
| 前端静态（`eslint` / `prettier` gate） | 全 PASS（4 改动文件零问题） |
| 后端静态（`fmt` / `clippy --workspace --all-targets`） | `fmt` 通过（`--emit-schema` 产出需再过一次 `cargo fmt`，见 §八）；`clippy` 0 警告 |
| `doc` 族（`mdtable` / `heading` / `dupdoc` / `entryglue` / `docdelta` / `docnum` / `metricsdoc`） | 7 把全 PASS（`docdelta` 为提交前判据，本轮提交前已绿） |
| 门禁电池整体 | 修前 `PASS 114 / FAIL 5 / UNRUN 8`；五条红逐条处置后，上述子集复跑全绿 |

## 八、遗留与边界（当轮闭环声明）

- **无挂账**。5 条红全部有结局：b409-1~4 已修（含 1 条实质缺陷），`vitest` 修后由全量复跑证明。
- `UNRUN 8` 属设计内边界，不是"没跑成"：`docdelta` 是**提交前**判据（提交后跑＝UNRUN 是它的语义）、
  `actsynth`/`actgate`/`perfthrottle`/`clickfail` 需浏览器与 e2e 套件、`backendlog`/`operlog`/`endpcov`
  需在线服务（本轮无后端代码改动，前一轮 b408 已在起真机的条件下验过这三把）。
- 刻意**不动**的相邻面：`residue-cleanup` 里 e2e 的 `dict_type` / `pat` / `config` 三条谓词保持原样
  （它们与探针族是两族，各自独立；合并会破坏"先子表后本体"的顺序判据）；`test-data-audit` 的
  `SYNTH_STEPS` 夹具也不动（它刻意与真表形状不同，用来验"族内分裂不得取样漏报"）。
- `docs/optimization/tenant-audit{.json,-report.md}` 是 `tenant` 门禁的产物，本轮由电池重生成
  （只有时间戳与扫描文件数 598→599 变化，候选 9 条与规则命中数不变），随本轮一并提交。
- **生成物与格式化器的先后顺序**（踩到的坑，写下来免下轮再踩）：`--emit-schema` 每行一项，
  而 `cargo fmt` 会把能放进 100 列的数组折成一行 ⇒ 重新生成后**必须再过一次 `cargo fmt`**，
  否则 `fmt` 门禁必红。判据本身刻意**只读内容不读排版**（`parse_schema_lists`，见其文档），
  所以这不是"判据与格式化器耦合"，只是生成流程少了一步。
