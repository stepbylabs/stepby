# 质量优化台账 b236（2026-11-21）

## 1 起点与基线

- 起点：根仓 `4561670` / stepby-axum `fbe4cfd` / stepby-vue `7393ae0`，三仓 tracked 干净，无跨会话半成品。
- 本轮性质：**三路深审（后端可靠性 / 前端 UX / 门禁测试设施）+ 主审独立扫描 + 全量门禁基线暴露的预先存在问题 + 每项即时四维度横查**。
- 与 b235 刻意不重叠：不碰全局搜索净化判据 / SSO 缓存前缀 / TC3 单点取时 / dataRule 隐藏旧值。
- 悬挂提交：起点审计 17 枚均历史已归档（refs/archive 覆盖 160 枚），无新增 ⇒ 无需重做内容回查、无需合并。

## 2 立项清单与更优方案裁决

### 2.1 坐实项（本轮落地 4 项）

- **D0（P1，预先存在，全量门禁基线暴露）**：`docgate`（`cargo doc --document-private-items` + `RUSTDOCFLAGS=-D warnings`）自 b234 起一直红——`op_recording.rs` 三处 intra-doc 链接指向私有/pub(crate) 项（`OpRecordingRepository::append_step_once`、`Self::append_step_once`、`STEP_SLOT_FULL_TAG`），报 `private_intra_doc_links`。此前几轮只跑变化面子集未覆盖 docgate，本轮全量基线把它抓出来。
  - 更优方案：把三处内部实现细节的 `[`X`]` 链接降级为行内代码 `` `X` ``。提升私有 helper 可见性会污染公共 API（那些是内部重试/错误标记细节，不该成为公开契约），不可取。同类第四处 `is_step_limit_error`（pub(crate)，line 49）同文档块一并降级；`Self::find_run`（pub，line 498）与 `op_recording_replay` 模块（pub，line 509）目标为公开项，保留不动。
- **F1（P2，前端，两路深审共识）**：`useEchartsWidget.refresh()` 起始只重置 `error`，不重置 `empty`；`empty` 仅在成功分支写。真实可达序列（dashboard 有 `useAutoRefresh`，无需用户操作）：上次成功取数为空（`loaded=true, empty=true`）→ 本次刷新失败（`error=true, empty` 残留 true）→ 模板同时命中「`error && loaded` 陈旧数据横幅」与「`loaded && empty` 暂无数据空态」，而带重试的失败空态（`error && !loaded`）因 loaded=true 消失。用户看到两个自相矛盾提示，失败被"暂无数据"掩盖，分不清服务抖动还是真没数据（b107/b108 立意被部分回退）。
  - 更优方案：**起始同时重置 `error` 与 `empty`**（`empty` 是"本次取数结局"的一个维度，与 error 一起从干净态起算，只由成功分支依 `dataPresent` 重置）。否决"只在 catch 里补 `empty=false`"——那会漏掉"请求发出中"的过渡态；否决深审一度建议的"模板加 `!empty` 让两态互斥"——那会让空数据后失败只显示"暂无数据"，失败同样被掩盖。起始重置是一处覆盖全部 3 个 widget 的最小正确解。
- **G1（P1，门禁设施，采集面假绿）**：`scripts/prod_face.py::test_module_map` 用**原始行** `line.strip() == "#[cfg(test)]"` 判文件级测试模块声明（`#[cfg(test)] mod NAME;`）。块注释（含嵌套）/raw string 里独立成行的假属性被当真刀：`/*\n#[cfg(test)]\n*/\nmod fixture;` 会把整个 `fixture.rs` 剔出生产采集面，下游 `iflet_ok` / `rust_hygiene` 两把零容忍门禁从此看不见它（假绿）。这正是 b214 在 `prod_spans`（行级）已修、b219 建立 `code_view` 单源时文件级副本漏网的一族——"修一处不是修一类"的实锤。
  - 更优方案：`test_module_map` 委托 `code_view(lines)`（b219 已建立的唯一行级代码视图，`prod_spans` 已用）派生判定视图，属性行与 `mod` 声明行都消费 view 行；跳过注释的 while 循环也统一在 view 上（view 已把注释置空格，`strip()` 为空即跳过，口径比原 `startswith(("//","/*","*"))` 更彻底，含块注释续行）。结构上不再能产生第三份逐行副本。
- **G2（P2，门禁设施，b203 同类漏网）**：`scripts/md_fence.py::FENCE_RE = ^\s*(`{3,}|~{3,})` 不认 UTF-8 BOM（U+FEFF）。消费方 `md_table_guard` / `doc_heading_guard` 以 `encoding="utf-8"`（非 utf-8-sig）读取，BOM 留在文本首字符；若文档首行就是代码围栏，开启行被当普通文本 ⇒ 围栏状态整段错位（假绿/假红）。b203 已在 Vue SFC 扫描侧修过同一 BOM 维，b234 建 md_fence 单源时漏收。当前仓库 0 个 BOM Markdown（无现存 victim），但属"修一类"纪律的明确同类漏网且修法极小，一并收口。
  - 更优方案：`FENCE_RE` 改为 `^\ufeff?\s*(`{3,}|~{3,})`（BOM 按定义只出现在文件首，用 `\ufeff?` 而非逐行 strip），加首行 BOM + 围栏、BOM + 普通文本两条双向夹具。

### 2.2 深审命中但证伪/挂账（附理由）

- **后端幂等 cancel-after-commit（P2，挂账）**：`idempotency.rs` 用 `status.is_success()` 决定 keep/release，`IdempotencySlot::Drop` 在 future 被取消时一律删槽。理论缺口：业务已提交但响应送达前 future 被 drop（网关超时重发/per-route 超时层）→ 槽位被删 → 同 key 重试二次执行写。回码复核：触发窗口极窄（commit 后、Response 返回前），正解"结果回放"需把响应体（可能流式）序列化进双档 SharedStore，属大工程；fail-closed"取消即保槽"又会回退 b184 修好的"取消后可重试"。风险大于收益，挂账待专门幂等轮。
- **先前的担心"HTTP 200 业务失败被 keep"（证伪不立）**：回码确认所有生产 `AppError` 构造器用标准码（400/401/409/500/503，418 也非 2xx），`legacy` 档下映射为非 2xx HTTP，幂等判据能正确 release；无自定义业务码回落 200 的写路径 victim。这正是"深审结论必须回码复核"的价值。
- **其余后端候选（全部证伪不立）**：retry 固定间隔无抖动（模块头已声明为刻意权衡且有单测）、`let _ =` 各处（`?` 已传播或连接将终止）、租户运行时键写失败仅 WARN（DB 为事实源 + 启动兜底）、吊销记录 DB 双写失败仅 WARN（fail-closed + 幂等）、data_rule TOCTOU（tenant_id 不可变）、dataset `.ok()?`（三态已拆）。
- **其余前端候选（全部证伪不立）**：flow `actTitle` 缺 withdraw 键（无可达 victim，withdraw 走独立端点）、动态 i18n 键裸渲染（值域均有词条）、插值参数名不匹配（ES 简写致脚本误报）、硬编码 `#fff`（有色背景前景色/兜底值）、纯图标按钮缺 aria-label / 空 catch / 模板裸索引（全树 0 处）、el-table 无虚拟滚动（pageSize 已服务端钳到 100）。
- **长期挂账维持**：Pagination 双请求 / password 策略 / DST / AK 签名 / 配置 clamp / 租户配置兜底 / 2 处并发写唯一约束 / 发布包架构校验 / PageDomain.limit / 全局搜索下划线词被吞 / sensitive_route 采集面 / fieldLimits 全集对账 / G6-F4。挂账重评确认 15 项中 F3（data-value）已在 b230 结清，其余理由仍成立、无新 victim，本轮 A 类可落地 0 项——强行立项反致回归。

## 3 逐项落地与四维度横查

> 每项落地即触发一次四维度横查（同一判据 / 同一入口 / 同一渲染分支 / 共享工具调用方），发现同类一并修复。

### D0 私有 intra-doc 链接降级（P1）

- **落地**：`op_recording.rs` 三处 + 同文档块第四处 `[`X`]` → `` `X` ``；cargo doc（RUSTDOCFLAGS=-D warnings）EXIT 0。
- **四维度横查**：
  - ① 同一判据（指向私有/pub(crate) 项的 intra-doc 链接）：`grep '\[`'` 全文件 6 处，报错 3 处 + 同族 1 处降级，另 2 处目标为 pub 保留；cargo doc 是全仓权威横查器，EXIT 0 证明无同类遗漏。
  - ② 同一入口（rustdoc 文档出口）：唯一。
  - ③ 同一渲染分支：无（后端文档）。
  - ④ 共享工具调用方：无共享函数改动。

### F1 useEchartsWidget empty 残留（P2）

- **落地**：`refresh()` 起始 `error.value = false` 后加 `empty.value = false` + 缘由注释；新增"空数据后再刷新失败"组合序列单测（含容器可见性断言）。
- **四维度横查**：
  - ① 同一判据（error/empty 起始重置）：全 `src/composables/*.ts` 仅 useEchartsWidget 有 `empty.value`，无第二副本。
  - ② 同一入口（refresh）：唯一取数口。
  - ③ 同一渲染分支（三态模板）：LoginTrend / OperPie / UserTrend 三 widget 模板完全同构（`v-show="!empty && !(error && !loaded)"` + 两个 el-empty），全共享本 composable，一处修复全覆盖；`useWidgetLoad` 通道无 empty 状态（不同族）。
  - ④ 共享工具调用方：composable 单一实现，3 调用方自动共用。

### G1 prod_face 文件级采集面假绿（P1）

- **落地**：`test_module_map` 用 `code_view(lines)` 派生 view，属性判定 + mod 声明 + 跳过注释 while 循环都消费 view 行；`_selftest` 加块注释假属性、嵌套块注释假属性、真声明正控三条夹具（prodsynth 60→63 条）。
- **四维度横查**：
  - ① 同一判据（逐行 `#[cfg(test)]` 判定）：全 scripts 另有三处已用词法视图——`dialect_audit`（b221 用剥 raw 视图）、`pg_placeholder.prod_view`（b213 用 code 行）、`placeholder_flag_scan`（b207 声明形专用）；唯 `prod_face.test_module_map` 漏用，本轮补齐，无第四份副本。
  - ② 同一入口（生产采集面派生 `prod_rust_files`）：唯一入口，下游 iflet/rust_hygiene/placeholder 三把门禁自动共用修正后的面。
  - ③ 同一渲染分支：无（脚本）。
  - ④ 共享工具调用方：`code_view` 为 b219 单源，`prod_spans` 已用；本轮把 `test_module_map` 纳入，消掉同文件内双口径。

### G2 md_fence BOM 容忍（P2）

- **落地**：`FENCE_RE` 加 `^\ufeff?`；selftest 加 2 条双向夹具（5→7 cases）。
- **四维度横查**：
  - ① 同一判据（行首围栏正则）：全 scripts 仅 md_fence 一处围栏 FENCE_RE，无副本。
  - ② 同一入口（fenced_lines）：md_table_guard / doc_heading_guard 两消费方共用，自动受益。
  - ③ 同一渲染分支：无（脚本）。
  - ④ 共享工具调用方：md_fence 为 b234 单源；BOM 维与 b203 Vue 侧修复分属两端，无本仓共享函数改动。

## 4 验证（本轮只测变化面，全量仍 b226 断面）

> 上一全量在 b226（2026-11-20）；b236 为变化面轮。全量门禁基线本轮跑批时 docgate 暴露 D0（已修），其余在跑批到的范围内无新增 FAIL；libtest 全量段因本轮非全量轮主动停止（不为变化面轮空耗 cargo 锁）。

| 项 | 命令 | 结果 |
| --- | --- | --- |
| Rust 文档 | `RUSTDOCFLAGS=-D warnings cargo doc --no-deps --document-private-items` | EXIT 0（D0 修复） |
| Rust 单测 | `cargo test --lib repository::op_recording::tests` | 14/14 PASS |
| Rust clippy | `cargo clippy --lib -- -D warnings` | EXIT 0 / 0 warning |
| 前端组件 | `npx vitest run src/composables/useEchartsWidget.test.ts` | 6/6 PASS（含 1 新增） |
| 前端类型 | `npx vue-tsc --noEmit` | EXIT 0 |
| 前端 lint/格式 | `npx eslint src --max-warnings 0` / `prettier --check`（改动 2 文件） | 0 / 全合规 |
| 门禁设施 | `python scripts/prod_face.py --selftest`（prodsynth） | 63 条双向 OK（+3） |
| 围栏单源 | `python scripts/md_fence.py --selftest`（fencesynth） | 7 cases OK（+2） |
| 变化面门禁 | `run-gates.py --only docgate/fencesynth/mdtable/heading/prodsynth/rusthyg/iflet/hygqualified/gatesynth` | 见 §5 终态 |
| 悬挂审计 | `python scripts/dangling_audit.py` | 17 枚历史归档，无新增 |

**变异实证（非虚锁）**：
- F1：删掉 `empty.value = false` ⇒ 新增用例精确转红 `expected true to be false`（empty 断言），还原绿。
- G1：`test_module_map` 退回等价原始逐行形态（`codes = lines` + 原 while 条件）⇒ prodsynth 精确转红 "块注释内假 #[cfg(test)] 不得剔掉真生产文件"，还原绿。
- G2：`FENCE_RE` 退回 `^\s*` ⇒ fencesynth case 5 精确转红（BOM 围栏错位），还原绿。
- D0：docgate 由 `-D warnings` 自身钉死（三处私有链接同时报错），修复后 EXIT 0。

## 5 终态回填

- **提交哈希**：stepby-axum `e729967` → stepby-vue `5b0ed41` → 根仓 `ade5154`（脚本 + 台账 + TESTING + 2 gitlink）→ 悬挂基线回填（本次收口提交）。
- **悬挂审计**：vue 提交 `5b0ed41` 时 lint-staged 生成 WIP `b428a87`（tree=`d53d095`=HEAD 整树、diff 空 ⇒ 无独有内容），归档包装 `65ef6df`（父=`2b8affd`+`b428a87`，树=`d53d095`）并入 `refs/archive/lint-staged-backups`（覆盖 160→161 枚），逐枚证据写入 dispositions；终态审计 17 枚 red=[]、eol 三仓全合规。
- **三路深审最终裁决**：后端 1 项挂账（幂等 cancel-after-commit）+ 1 项证伪（HTTP 200 误判）+ 其余证伪；前端 1 项立项（F1）+ 6 项证伪；门禁 2 项立项（G1/G2，均变异实证非虚锁）；主审独立扫描 + 全量基线发现 1 项预先存在必改（D0）。
