# 质量优化台账 b233（2026-11-21）

## 1 起点与基线

- 起点：根仓 `ee6b6df` / stepby-axum `6d06a76` / stepby-vue `7ab2d87`，三仓 tracked 干净，无跨会话半成品。
- 本轮性质：**三路深审（后端 DB/契约、前端数据展示、测试有效性）+ 独立全码扫描 + 每项即时四维度横查**。
- 深审方式：三路并行只读；主审逐条回码复核，夸大项以守卫/实测为准不立项。
- 独立全码扫描（主审亲做，不依赖 agent）：生产代码 TODO/占位/mock=0（双端）、挂账重评无新 victim、
  `let _ =` 吞错均由 fold_scan 守卫覆盖、e2e 覆盖健全（deep 31 模块）、ts_export 86=86=86 无漂移。
- 与 b217–b232 刻意不重叠：不碰互斥闸/邮件三态/焦点族/构建采集面/字段长度/查询 end 含全天
  （本轮 B1 修的是**空串**守卫，是 b229 查询 end 族的遗漏副本，属新 victim）。

## 2 立项清单与更优方案裁决

### 2.1 深审坐实项

- **B1（P1，后端 DB/契约）**：查询日期解析的空串守卫不一致。
  - 证据（回码）：全后端 44 处 `Some(s) if !s.is_empty() => parse_query_*` 是正确范式，但
    gen_table(begin/end)、dict×2(begin/end)、notice(begin/end) 共 **4 文件 8 处**仍是裸
    `Some(s) => parse_query_*(s)?`——`parse_query_date("")` 返回 400，而前端 daterange 清空会发
    空串（同 `deserialize_double_opt` 的"兼容清空空串"语义已佐证）。用户清空日期筛选 ⇒ 400。
    深审只报 notice 一处，横查抓出另 3 个文件 6 处同族漏网。
  - 更优方案：不是"给 notice 补一个 if"（补丁式，其余 6 处继续漏），而是
    ① 8 处全部改为与 44 处同源的 `Some(s) if !s.is_empty()` + `_ => None`（guard arm 必须配
    通配 arm 才穷尽——首轮替换漏了这步导致 E0004，已补）；
    ② 加静态守卫扫全 service 源码，任何无守卫的 `Some(x) => Some(parse_query_*)` 一律判红，
    结构上不再能漏。
- **F1（P2，前端数据展示）**：字节格式化 6 份拷贝、口径互不相同。
  - 证据（回码）：utils 的 `formatFileSize`（log 算法/2 位小数/非有限值→0 B）+ CacheStats/
    health/observability 的 `formatBytes`（0/1/2 位小数三种、health 无效值→'-'）+ ip-location
    的 `formatSize`（单位表止于 GB）+ http-debugger 内联（止于 MB）= 6 份。非有限值分别渲染成
    "NaN undefined"/"Infinity TB"/"0 B"/"-"，监控页把"取不到"显示成"零占用"。
  - 更优方案：不是"给每份加个 isFinite 判断"（6 份继续漂），而是把 `formatFileSize` 强化为
    全项目唯一实现（兼容 number|string、非有限值/负数→'—'、1024 进制止于 TB、2 位小数去零），
    6 个消费点全部委托；加静态守卫钉死"不得再有本地 formatBytes/formatSize 定义"（带采集面自证
    + 合成双向），行为测试覆盖 NaN/Infinity/负数/超 TB。

### 2.2 独立核查的裁决（不立项，附理由）

- **发布包架构校验缺失**（上轮深审 P2-2，本轮复核）：`package-release.ps1` 取二进制只验存在，
  无 PE Machine/ELF class 校验，确为缺口。但脚本刻意零 Python 依赖（236 行注释明确），复用
  `exe_diff_regions.py` 会破坏该约束；纯 PS 读 PE/ELF 头是中等改动，且默认发布路径本就正确，
  属"增强"而非缺陷触发。本轮聚焦 B1/F1 两个确凿可触发项，此项挂账待专门发布链批次。
- **config.toml vs example 段落差异**：初看 25 vs 28 段以为漂移，回码确认 example 是完整超集
  （含 ai/risk_control/upload_scan），config.toml 是本地精简版（缺段有 serde default），非缺陷。
- **ContextMenu 测试图标解析警告**：`refresh-right` 等全局图标未 stub 导致 Vue warn，测试仍通过
  （焦点行为不依赖图标）；属项目测试惯例（多处测试有同类警告），非缺陷，不单独改。
- **长期挂账**：Pagination 双请求 / password 策略 / DST / AK 签名 / 配置 clamp / 租户配置兜底 /
  2 处并发写唯一约束——沿用 b217–b232 裁决，本轮无新 victim。

## 3 逐项落地与四维度横查

> 每项落地即触发一次四维度横查（同一判据 / 同一入口 / 同一渲染分支 / 共享工具调用方），发现同类一并修复。

### B1 查询日期空串守卫（P1）

- **落地**：4 文件 8 处改为 `Some(s) if !s.is_empty()` + `_ => None`（E0004 中间态已修）；
  `datetime.rs` 加静态守卫 `all_query_date_parse_arms_guard_empty_string` 扫全 service 源码。
- **四维度横查**：
  - ① 同一判据（日期解析空串守卫）：全 service `begin_time.as_deref`/`end_time.as_deref` 解析点
    49 个调用，按形态分三类——44 处 `Some(s) if !s.is_empty()`（正确）、4 处 `Some(v) if
    !v.is_empty()`（job_service，另一变量名同守卫，正确）、oper_log 的 `.filter(|s| !s.trim()
    .is_empty())` 前置过滤（正确）+ 2 处测试夹具 `.unwrap()`。修后无守卫点归零。
  - ② 同一入口（begin/end 解析）：唯一事实源 `parse_query_date`/`parse_query_end` 未改实现，
    只统一调用侧守卫；end 侧含全天语义（b229）保持。
  - ③ 同一渲染分支：无（后端）。
  - ④ 共享工具调用方：`parse_query_*` 49 处全部核过，未改共享函数，无级联。

### F1 字节格式化单一事实源（P2）

- **落地**：`utils/index.ts::formatFileSize` 强化为唯一实现（number|string / 非有限值→'—' /
  负数→'—' / 1024 止于 TB / 2 位小数去零）；6 消费点全部 import 并委托，本地定义全删；
  行为测试 5 例 + 静态守卫 3 例（L1 无本地定义 / L2 采集面自证 6 消费点 / L3 合成双向）。
- **四维度横查**：
  - ① 同一判据（字节→可读字符串）：grep `function formatBytes|formatSize|const formatBytes` 全 src
    生产段=0（仅测试夹具注释提及）；`formatFileSize` 覆盖 7 文件（1 定义 + 6 消费）。
  - ② 同一入口（格式化调用点）：6 个消费点全部就位且 import，守卫 L2 逐一点名。
  - ③ 同一渲染分支（监控/工具页容量列）：CacheStats/health/observability/ip-location/http-debugger
    五页的容量展示统一口径，backup 页本就复用 formatFileSize（未动）。
  - ④ 共享工具调用方：`formatFileSize` 是共享只读工具，本轮改其实现（强化边界），6 调用方全部
    复验（vitest 22/22 + vue-tsc 0 + eslint 0 + prettier 合规），无遗漏。

## 4 验证（本轮只测变化面，全量留第 10 轮）

> 上一全量在 b226（2026-11-20）；b233 为变化面轮。

| 项 | 命令 | 结果 |
| --- | --- | --- |
| axum 编译 | `cargo fmt --all && cargo test --lib common::datetime::tests::all_query_date_parse_arms_guard_empty_string` | 1/1 PASS（FMT=0） |
| B1 变异实证 | 注入一处裸 `Some(s) => parse` 到 notice | 守卫精确转红并点名 `sys_notice_service.rs:371`，EXIT=101；还原 grep=2 |
| axum clippy | `cargo clippy --lib -- -D warnings` | 0 warning（还原后复验，Finished 无警告） |
| 前端格式化 | `vitest run utils/index.test.ts utils/formatFileSize.guard.test.ts` | 22/22 PASS（19 行为 + 3 守卫） |
| F1 变异实证 | 注入本地 `formatBytes` 定义 | L1 守卫转红（1 failed），还原 grep=0 |
| vue-tsc / eslint / prettier | 8 文件变化面 | 0 / 0 / 全合规 |
| ts-rs 契约 | `ts_export_audit.py` | 86=86=86，正文逐字相同 |
| 文档守卫 | heading / md_table / dup / n_claim / entry_glue / baseline | 6 把全 PASS（241 md 0 违规，无悬空引用） |

## 5 终态回填

- **提交哈希**：stepby-axum `c25d629` → stepby-vue `5a18780` → 根仓 `bb6e83d`（台账 +
  TESTING.md + 2 gitlink）→ 本轮 baseline 回填。
- **lint-staged WIP**：vue 提交生成 `3471d90`，tree=`990e35f`=HEAD `5a18780` 整树，diff 空
  ⇒ 无独有内容；归档包装 `6bf4c1b`（父=`112e02c`+`3471d90`，树=`990e35f`）并入
  `refs/archive/lint-staged-backups`（覆盖 157→158 枚），详见 baseline dispositions。
- **终态**：三仓 tracked 干净、gitlink 逐字符一致；悬挂审计 17 枚 red=[]、无新增。
- **三路深审最终裁决**：后端 2 P2（notice 空串已修并横查扩至 4 文件 8 处；PageDomain.limit
  无下界——`page_size` 是 u64 且经 `page_args_capped` 钳制，纯 0 值仅返回空页不越权，挂账）、
  前端 1 P2（格式化收敛已落地）、基础设施 2 P2（ts_export `--gate` 候选经查 CI 用
  `--selftest`/`--build`、`prepare-release-assets.ps1` 文件不存在，均证伪不立项）。
- **环境说明**：变异实证期间有外部 `cargo run -p tongzi-automation`（1.99.0 工具链，非本仓）
  并行，但在独立 target 目录不争锁；本仓 cargo test/clippy 串行执行，无假绿。
- **悬挂审计**：提交后跑 `dangling_audit.py`，新增 WIP 归档后应回到 red=[]。
