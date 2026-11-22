# 质量优化台账 b266（2026-11-22，第39轮）

## 1 起点与基线

- 起点：根仓 `4d3fec1` / stepby-axum `e522414` / stepby-vue `eada57e`（b265 终态），三仓 tracked 干净、无 stash、无残留进程。
- 本轮性质：**四路限时深审（三路 15 tool turns + 主审独立回码）+ 全仓编译/文档告警面扫描 + 悬挂提交内容核对**。
- 全量断面 b257（第20轮），本轮增量第 9 轮，只测变化面。
- 起点关键门禁 **21/21 全绿**（gatesynth/docnumsynth/docnum/dialectsynth/dialect/recoversynth/recover/cfgparity/nclaimsynth/nclaim/eolcheck/dangsynth/dangaudit/pgsynth/pgscan/hygsynth/ifletsynth/hygqualified/rusthyg/iflet）。
- 悬挂审计 PASS：18 枚全部登记、red=[]，无新增。

## 2 四路深审与主审复核裁决

> 三路 agent 报告全部回读；主审逐条回码坐实，夸大项/无受害者项/已有约束项证伪不立项。

### 2.1 前端深审（fe266）：0 立项

覆盖对话框层叠状态残留（useDialogDirtyGuard 快照 flush:'post' + 三通道单一入口）、分页/排序/筛选跨视图串扰（useCrudTable applyUrlAsAuthority 先重置默认值 + listGuard 票据）、Blob URL 生命周期（system/file 起手 revoke + onBeforeUnmount + 测试）、number/date 边界（EditableCell Number.isFinite + editBaseline 回滚）、事件订阅 on/off 配对（useActivatedEvents inTree 记账）、列表刷新竞态（latestRequest 三段义务 + useRowActionGuard busy Set finally 必删）、键盘与 a11y（role/tabindex/Enter/Space/Esc + 焦点归还）——全部有针对性测试钉住，无真实受害者。

### 2.2 后端深审（be266）：0 立项

覆盖读-判-写 write_guard 七处调用点（均有形状锁）、定时幂等/版本快照（retry_pending 用加载时 retry_count、cluster fencing token CAS）、幂等键作用域（含 user_id）、分页 i64→usize 饱和转换、order_by 白名单（编译期枚举 + QueryOrder）、非 SCIM 端点错误映射（common/error.rs fold_abs_paths + From<DbErr> 通用文案）、b74 先读后派生写租户谓词（op_recording 批量删除同谓词）——全部已封或设计取舍。

### 2.3 门禁/部署深审（gate266）：0 立项

覆盖空 catch/except（均为 stdout reconfigure 或 selftest 正向断言）、自维护词法副本与 lib/ 单源（config_parity/doc_num_guard 已委托 rust_lex；placeholder_flag_scan 是哨兵语义不同族）、e2e assertion_scan 的 _pos_in_string（位置判定非第二份剥注释器）、部署热更新（checksum 注解滚动、replicaCount=1 RWO 对齐）、CI env/service 依赖、文档守卫新增 md 覆盖（历史归档目录按口径不参与）——全部证伪。

### 2.4 主审独立扫描：坐实 2 项预先存在的编译/文档告警缺陷

深审 0 立项后，主审对**全仓编译与文档告警面**做独立扫描（这部分 agent 三路不覆盖），坐实两处 b264 引入、b264 变化面验证漏跑 clippy/docgate 而潜伏的缺陷。二者都是真错误（`-D warnings` 下编译/文档失败），不是防御性加固，符合"预先存在的问题一并修复"立项门槛。

## 3 坐实修复与四维度横查

### B1（P1，预先存在）shape 守卫单参数 concat! 触发 clippy 错误且自毁判据

- **事实**：`scim_service.rs:936` 用 `concat!("ScimError::new(500, format!")`——单参数 `concat!` 在 `cargo clippy --workspace --all-targets -- -D warnings` 下报 `useless_concat`（EXIT=101）。更关键的是该测试注释明写"字面量用 split 拼出，避免自指恒红"，而单参数 concat! 根本没 split，字符串原样留在测试源码里，注释承诺与实际相反（同 b233「注释说做了、代码没做」假闸信号）。
- **方案对比**：① 改成普通字符串字面量——仍自指，违背注释；② 给 `scim_error_response` 提权只为 doc 链接（见 B2）——扩大可见面；③ **拆成两参数 `concat!("ScimError::new(500, ", "format!")`**——同时消除 clippy 错误、真正 split、运行时 needle 逐字符不变。选③。
- **四维度横查**：
  - ① 同一判据：全工作区 `concat!(` 扫描 18 处，17 处为多参数或嵌套在 `include_str!`/注释中的误报，唯一单参数实例即本处；clippy `--all-targets` 全绿反证无第二处。
  - ② 同一入口：该守卫同时扫 `scim_service.rs` + `scim_group_service.rs`（两源），逐行核对其余格式串均为请求参数回显（400/403/404）不同族。
  - ③ 同一渲染分支：非 UI 项，不适用。
  - ④ 共享工具调用方：`concat!` 是 Rust 内建宏、无自定义共享工具；改动仅一处 needle，影响面=该单一测试。
- **变异实证**：临时注入 `ScimError::new(500, format!("leak {e}")` 行 → 守卫精确转红并点名行号（EXIT=101），还原后绿。证明防自指修复未削弱判据牙齿。
- **落地**：仅 1 行改动；clippy 复跑 EXIT=0、shape 单测 PASS。

### B2（P2，预先存在）SCIM 错误文案 doc 注释 intra-doc 断链

- **事实**：`scim_service.rs:136` 写 `[`crate::handler::scim_handler::scim_error_response`]`，而 `scim_error_response` 是 `scim_handler` 模块**私有** fn（`fn`，非 `pub`），从另一模块文档引用解析不到，rustdoc 在 `RUSTDOCFLAGS="-D warnings"` 下报 `unresolved link`（EXIT=101）。同文件 `:160` 对同一函数已用普通反引号 `scim_error_response` 引用——一处链接一处不链接，口径不齐。
- **方案对比**：① 把 `scim_error_response` 改成 `pub(crate)` 只为让链接解析——为文档扩大函数可见面，破坏"SCIM 错误响应自成协议、不经 AppError"的封装边界；② 删掉该函数引用——丢信息；③ **改普通反引号并说明"模块私有故按名字引用"**——与同文件 160 行口径一致、零可见面变化、语义不丢。选③。
- **四维度横查**：
  - ① 同一判据：全仓 `[`crate::…`]` intra-doc 链接 87 处，带 `-D warnings` 的 `cargo doc` 只报这一处断链，其余全部解析成功。
  - ② 同一入口：`scim_error_response` 在 scim_service.rs 有 2 处文档引用（:136 断链、:160 普通反引号），统一为后者口径。
  - ③ 同一渲染分支：非 UI 项，不适用。
  - ④ 共享工具调用方：rustdoc 链接解析无共享工具；改动仅一处文档行。
- **落地**：文档 2 行；`docgate` 真实门禁（`GATE_ENV` 注 `RUSTDOCFLAGS=-D warnings`）PASS、`cargo doc -D warnings` EXIT=0。

### B3（P2，预先存在）CI checkout 守卫脚本缺 stdio 编码守卫

- **事实**：文档族门禁 `pcdisc`（py_console_discipline）在起点 21 把之外单跑时 FAIL——`scripts/ci_checkout_guard.py`（b261 新增）源码含中文 print（`main`/`selftest` 的判据输出），却没有 stdio 编码守卫；GBK 控制台上第一条中文 print 抛 `UnicodeEncodeError`，**判据还没跑就崩**，与 pcdisc 守护的失败形态完全一致。
- **方案对比**：① 把脚本内所有中文改 ASCII——丢判据可读性；② 把脚本移出 pcdisc 作用域——掩盖缺陷、破坏"所有会打印非 ASCII 的判据都必须切 UTF-8"的不变量；③ **按仓库标准口径加 `if hasattr(sys.stdout, "reconfigure"): … reconfigure(encoding="utf-8", errors="replace")`**（与 `py_console_discipline.py` 自身、`config_parity_scan.py` 等一致）。选③。
- **四维度横查**：
  - ① 同一判据：pcdisc 作用域 49 个 .py 全扫，修复前仅此 1 处违规、修复后 0（脚本自身 selftest 亦确认）。
  - ② 同一入口：`ci_checkout_guard.py` 的中文输出集中在 `main`/`selftest` 两处 print，模块级守卫对其全部覆盖，无需逐函数加。
  - ③ 同一渲染分支：非 UI 项，不适用。
  - ④ 共享工具调用方：stdio 编码守卫是每个判据脚本的模块级样板（非共享函数），逐脚本就地加；修复后 `ci_checkout_guard.py --selftest` 与 `cicheckout`/`cicheckoutsynth` 两把门禁全绿，无级联破损。
- **落地**：脚本 4 行注释+守卫；pcdisc 复跑 EXIT=0。

## 4 悬挂提交核对（用户要求"有则合并处理"）

- 18 枚登记悬挂（根仓 1 / axum 0 / vue 17），逐枚核对树哈希与其父提交差异：
  - 12 枚树已存在于可达历史（含 4682cf9 与 a05b343 同树、4c3689d/86ce9b5/b4cf85f 等 archive 包装的同树副本）——内容已在主线，无独有工作。
  - 6 枚树未逐字节复制（5389967/950ff6f/2e3b2ca/5246658/fe4a4ee/866cb9f），逐一回查其 diff 与历史台账 disposition：全部是 lint-staged 在 prettier 折行前生成的 WIP 快照，实质改动（如 HeaderSearch onBeforeUnmount、ExcelImportDialog 部分成功 emit、i18n label 冻结）均已由后续正式提交（b201/b204/b205/b208/b209/b210/b218 等）落地；个别 WIP 形态（如 printTable 的 noopener）是被 e2e 实测**主动否决**的旧方案，合并会倒退。
- **裁决**：无一枚携带未落地的独有工作；合并会把已被否决/已被更好方案取代的中间态倒灌主线。维持"带 disposition 证据归档、不合并"。这是"合并处理"的正确结论——核对后确认无需合并，而非无视。

## 5 验证（本轮只测变化面，全量断面 b257）

| 项 | 命令 | 结果 |
| --- | --- | --- |
| 起点关键门禁 | `run-gates.py --only`（首轮 21 把 + 复验 24 把含 pcdisc/cicheckout） | 首轮 21/21 PASS；复验 24/24 PASS（pcdisc 修复后） |
| 文档族门禁 | `run-gates.py --only`（22 把） | 修复前 21 PASS/1 FAIL(pcdisc) → 修复后全绿 |
| docgate 真实门禁 | `run-gates.py --only docgate --only gatesynth` | 2/2 PASS（RUSTDOCFLAGS=-D warnings） |
| clippy（变化面核心） | `cargo clippy -j 4 --workspace --all-targets -- -D warnings` | 修复前 EXIT=101 → 后 EXIT=0 |
| rustdoc（变化面核心） | `RUSTDOCFLAGS=-D warnings cargo doc --no-deps --document-private-items` | 修复前 EXIT=101 → 后 EXIT=0 |
| fmt | `cargo fmt --all -- --check` | EXIT=0 |
| SCIM 形状守卫 | `cargo test --lib scim_sources_have_no_raw_internal_error_format` | 1/1 PASS |
| SCIM 全链路 | `cargo test --lib scim`（含 10 集成测试） | 首轮 18/28（Redis 未启环境依赖）→ 启动 stepby-redis 后 **28/28 PASS**，测完 stop 恢复 |
| 变异实证 | 注入违规行 | 精确转红点名行号 EXIT=101，还原绿 |
| 文档基线/表格/标题 | doc_baseline_check --gate / md_table_guard / doc_heading_guard | 3/3 EXIT=0 |
| 前端告警面 | check-vuetsc / eslint . | 2/2 EXIT=0 |
| 门禁数 | `run-gates.py --count` | 116（无增删门禁） |
| 悬挂 | `dangling_audit.py` | 18 枚 red=[] 无新增 |

## 6 终态与经验

- **改动面**：`stepby-axum/src/service/scim_service.rs`（2 行代码/文档改动）+ `scripts/ci_checkout_guard.py`（4 行编码守卫）+ 本台账 + CHANGELOG + 工作日志；无新增门禁/脚本注册（门禁数 116 不变）。
- **经验**：
  - ㉨ 深审 0 立项 ≠ 无缺陷。三路深审聚焦业务判据，但**编译/文档告警面**（clippy `-D warnings`、rustdoc intra-doc）不在其扫描范围——本轮两处 b264 引入的缺陷正是由此潜伏。变化面验证必须至少含 clippy + docgate 两把，不能只跑"改了哪测哪"。
  - ㉩ "注释说 split、代码没 split"与 b233「注释说做了、代码没做」同族——自指判据（测试扫描自身源码）的防自指措施必须回码验证其真的生效（单参数 concat! 让注释承诺落空），否则测试可能恒红或恒绿而无人察觉。
  - ㉪ 悬挂提交"合并处理"不等于"一律 cherry-pick"：先按树哈希分类（在历史/仅在 WIP），再对仅在 WIP 的逐枚回查 disposition——已落地或被更好方案否决的中间态，维持归档才是正确处置；倒灌会引入回归。
  - ㉫ 变化面门禁子集不能只挑"与本轮改动同目录"的——本轮 pcdisc 用 22 把文档族才暴露 b261 新增脚本的编码守卫缺失（前 21 把不含 pcdisc）。新增/改动脚本后，pcdisc 应进入必跑子集。
  - ㉬ 集成测试的 Redis 依赖失败（18/28）与代码无关：先看失败名单是否全是 `integration_tests::*`，是则按 b264 经验启动 stepby-redis 复跑，不得把环境缺位误判为本轮缺陷去改代码。
