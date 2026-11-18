# 质量批次 b197 台账（2026-11-18）— 增量深审修复轮

> **起点**：b196 完整收口（根仓 1924f6d），三仓干净、无 stash、无新增悬挂（red=[]）、
> Redis 关闭（本轮启动 WSL Redis + PONG）。无遗留任务、无半成品，本轮为全新增量轮。
> 用户强指令"只测变化面、每十轮一次全量" ⇒ 增量深审修复轮；全量断面仍属 b180（按要求不跑全量浏览器 e2e）。
>
> **方案分析纪律**：每项先回码取证（符号 + 触发链 + 用户可见后果），再问"有没有更优解"；
> 驳回项逐条给出回码依据，不凑数；落地项必带可证伪测试 + 变异实证 + 级联。

## 0 取证方法

- 起点先跑**全量门禁电池**（run-gates.py 111 把）作落地核查基线：PASS 102 / FAIL 0 /
  UNRUN 9（libtest/docdelta/actgate/perfthrottle/backendlog/operlog/endpcov/helmmatrix/nginx，
  环境缺位：docker/浏览器/产物/日志窗口）——基线无真红。
- 三路 Explore agent 并行只读深审（后端 / 前端 / 门禁 e2e），带 b196 排除清单 +
  "所引文件:行号必须亲眼确认"纪律；主审对每条回报再回码复核，重复历史裁决的先查台账。
- 主审独立深挖共享态原语（createLatestGuard / write_guard / HeldKeyLease）、i18n key 解析、
  export 闸采集面、CI 工作流、悬挂基线——均已有防护，不重复立项。

## 1 落地项（每项含级联 + 可证伪）

### 1.1【P1·后端数据完整性】分片 complete 并发重复提交 → 两份最终文件（一份永久孤儿）+ 重试反馈分裂

**根因（backend agent 报 + 主审回码确认）**：`handler/upload_chunk_handler.rs::chunk_complete`
的窗口是"读会话键 → 拼接 → 整对象扫描 → `save_upload_bytes`（每次 `Uuid::new_v4()` 新文件名）
→ 删会话键"。全局 `complete_semaphore`（permits=2）只控内存峰值，**不是同会话互斥**；前端
`upload.ts::completeChunk` 在 `LONG_TASK_TIMEOUT=390s` 后按网络错误重试（`isRetryableCompleteError`
判无 status 可重试）。两个 complete 并发时都 `get` 到尚未删除的会话键、都 merge 磁盘分片
（b194 改成磁盘事实源后天然抑制消失）、都落一份不同 UUID 的最终文件 ⇒ 一份成永久孤儿
（`chunk_cleanup` 只扫暂存区、不扫最终对象，用户无该 URL 无法自删）。若重试在首个 complete
删键后到达则拿 400 session_missing——用户看到失败而文件已上传成功（反馈分裂）。

**方案分析**：
- 候选 A（agent 首发）：入口用 `store.consume(&key)` 原子取会话键。**否决**——consume 在写入前
  就把会话删了，若中途扫描/存储失败则会话丢失，客户端重试直接 400，被迫整份重传（大文件=灾难）。
- 候选 B：`write_guard` 按会话加跨方言闸。**不足**——只解决并发双写，不解决"闸释放后迟到请求
  拿到 400 session_missing"的反馈分裂。
- 候选 C（**采纳**）：**幂等 complete = B + 幂等结果键回放**。
  1. `write_guard::chunk_complete_key(tid, sid)` 把"判首次→读会话→拼接→扫描→落盘→写结果键→删会话键"
     收进同一原子窗口（AGENTS b129 三条义务：窗口覆盖全段、RAII 释放、fail-closed 429）；
  2. 成功后把 `CompletedUpload`（url/fileName/newFileName/originalFilename）写进独立结果键
     `upload_complete:{tid}:{sid}`（TTL=会话 TTL），**先写结果键、后删会话键**——删键失败时回放凭据仍在；
  3. 闸外快路径 + 闸内双检都先读结果键命中即原样回放同一 URL，不再二次落盘。
  C 同时灭掉两个面：并发双写（闸互斥）+ 反馈分裂（结果键回放），且不牺牲失败重试（会话键在写入前后仍在）。

**级联**：
- `common/write_guard.rs` 新增 `chunk_complete_key` + 键粒度单测（同会话同锁、异会话/异租户不同锁）。
- `common/upload_chunk.rs` 新增 `CompletedUpload` 结构（Serialize/Deserialize）+ 往返/键隔离单测。
- 集成测试 `upload_chunk.rs`：① 快乐路径第 5 步从"重复 complete → 400"改为"幂等回放 200 + 同 URL"；
  ② 新增 `test_chunk_upload_concurrent_complete_is_idempotent`（3 片拼接放大窗口，两个 complete 并发，
  合法结局为一票 200 落盘 + 另一票 200 回放或 429 闸忙，429 票重试必须回放首票同 URL）。
- **证伪**：删掉结果键回放（重复 complete 退回 400）快乐路径第 5 步精确变红；去掉互斥闸键的会话维度
  则 `chunk_complete_key_is_scoped_by_tenant_and_session` 变红；实测去掉闸时并发用例拿到两份不同 URL。

### 1.2【P1·前端 UX】monitor/job 任务详情 handleView 无竞态守卫 + 空载荷崩溃

**根因（frontend agent 报 + 主审回码确认）**：`views/monitor/job/index.vue::handleView`（:491）是全流程
唯一未接 `detailGuard` 的详情取数入口——`handleUpdate`（:562）有 `invalidate→begin→isCurrent` 完整三段，
`handleView` 只有 `getJob().then(form.value=data; openView=true)`。慢网下先点 A 行名称、再点 B 行，
A 的迟到响应把 form 写成 A 并以详情框展示 A（用户最后点的是 B）；因 form/openView 与新增/修改弹窗复用，
A 的迟到响应还会污染表单。另 `getJob` 200+`data:null`（并发删除）时 `form.value=null`，job-detail 的
`jobForm = computed(() => props.row)` 直接渲染 `jobForm.jobId` ⇒ TypeError 被 ErrorBoundary 接管成整页兜底。

**方案分析**：候选 A 在打开前禁用链接（改模板 + 与 dirty guard 快照打架）；候选 B（**采纳**）复用本仓
单一原语 `detailGuard`：入口 `invalidate()+begin()`、回调 `isCurrent(ticket)`、并对 `data` 做非空/对象校验。
`handleView` 与 `handleUpdate/handleAdd` 共用同一 guard，任一新入口都让在飞旧详情作废。

**证伪**：静态形状守卫 `detailViewGuard.guard.test.ts`（括号平衡取 handleView 函数体，钉 invalidate/begin/
isCurrent/data 校验四段 + 合成反证），删任一段精确变红；实测 5/5 绿。

### 1.3【P2·前端 UX】report/view 列表加载无 latest guard，过期响应清空新选看板

**根因（frontend agent 报 + 主审回码确认）**：`views/report/view/index.vue::loadDashboards`（:86）无判票，
其"选中项不在列表里就置 `selectedId=undefined`"逻辑会被过期响应触发——用户在列表在途时手动选了
刚建的看板 C（不在旧列表快照里），旧响应返回后清空 `selectedId`，`watch(selectedId)` 随即把 charts 清空
⇒ 画布空白。`refreshAll` 的 `finally` 也会让旧刷新关掉新刷新的 loading。

**方案分析**：候选 A 只在 `loadSelected` 加票（无效——清 `selectedId` 的是 `loadDashboards` 本身）；
候选 B（**采纳**）双原语：`listGuard`/`refreshGuard` 两个 `createLatestGuard` 分别守列表与刷新时间线，
加 `selectionAtStart` 身份快照——下拉改选经 `watch(selectedId)→loadSelected` 另起链路、不走本守卫 begin()，
故必须记下发起时选中项，返回后仅在它没变时才做"不在列表则清空"对账。

**证伪**：`viewPage.test.ts` 新增两例（在途改选不被过期列表清空、连点刷新的旧响应/旧 finally 不改写新结果），
变异去掉 `selectionAtStart` 身份判断后第一例精确变红；实测 11/11 绿。

### 1.4【P1·门禁基建】prod_face workspace Cargo.toml 解析失败 fail-open（两把零容忍门禁假绿）

**根因（gate agent 报 + 主审回码 + 变异实证）**：`scripts/prod_face.py::workspace_crate_roots` 的
`except (OSError, UnicodeDecodeError, ValueError)` 把"Cargo.toml 解析失败"与"无 workspace 段"折成同一支
`return [root]`。Cargo.toml 一旦损坏（截断/非法 TOML），派生出的 crate 面只剩根 crate，governance/migration
两个成员静默逃出 `iflet_ok` / `rust_hygiene` 两把零容忍门禁——与同函数下游"成员目录消失 ⇒ FATAL"是
同一族 fail-open 却口径相反，违反 AGENTS「范围读失败不得回退成不限制 / Err 与 NULL 分三态」。

**方案分析**：候选 A 硬编码成员清单（b89 教训：手抄必腐化）；候选 B（**采纳**）按状态三态分治——
Cargo.toml 缺失 / 解析成功但无 `[workspace]` ⇒ 合法单 crate 退回 `[root]`；在场但读不出/解析失败 ⇒
`fatal()` FATAL EXIT=2（判据失去输入，本轮不作数）。

**证伪**：`prod_face.py --selftest` 把"解析失败退回 [root]"旧断言改为"非法/截断 TOML 必须 EXIT=2"，
并补正控（合法单 crate 不受影响、还原后成员照常派生）；变异把 FATAL 改回 `return roots` 后精确红 2 条
（MUTANT selftest exit=1）。

### 1.5【P2·门禁基建】view_reachability_scan 源文件读失败静默丢边 → 误报孤儿

**根因（gate agent 报 + 主审回码 + 变异实证）**：`scripts/view_reachability_scan.py::extract_specs` 在
`open()` 抛 `OSError/UnicodeDecodeError` 时 `return []`，静默丢掉该文件全部 import ⇒ 它引用的视图在
可达图里少一条入边，可能被误报成孤儿（false-red，让人去查不存在的死页面）。与该脚本的 MIN_VIEWS
下限、`prod_face` 缺根 FATAL 的 fail-closed 口径不一致。

**方案分析**：候选 A 跳过并对账到"已知不可读白名单"（需人工维护，易腐化）；候选 B（**采纳**）
读失败返回 `__UNREADABLE__` 标记，`build_graph` 收集到列表，`main()` 有任一不可读即 FATAL EXIT=2
（可达性判据不完整，本轮不作数），并点名文件与原因。新增 `--src-root`（仅自检用）注入不可读文件。

**证伪**：`view_reachability_selftest.py` 新增 ⑤——临时 src 根放非法 UTF-8 的 .ts，必须 EXIT=2 且文案
含"读取失败/判据不完整"；变异把标记改回 `return []` 后 ⑤ 精确变红（SYNTH_FAIL），还原后 SYNTH_OK。

## 2 验证（变化面，本轮增量）

| 判据 | 读数 |
| --- | --- |
| 全量门禁电池（起点落地核查） | PASS 102 / FAIL 0 / UNRUN 9（环境缺位）；无真红 |
| cargo fmt --all -- --check | EXIT=0（修复 3 处格式后） |
| cargo clippy --workspace --all-targets -D warnings | EXIT=0 |
| cargo check --workspace | EXIT=0 |
| 后端 upload_chunk 单测 + 集成 | 30 passed / 0 failed（含新增幂等结果往返、键隔离、并发 complete 3 项） |
| 前端定向 vitest（job/view 4 文件） | 19/19（含新增 detailViewGuard 5 + view 竞态 2） |
| vue-tsc / eslint / prettier（改动面） | 全 EXIT=0 |
| prodsynth / iflet / rusthyg 门禁 | 全 PASS（prod_face 改动级联） |
| view_reachability_selftest / scan --strict | SYNTH_OK / 147 视图全可达 0 孤儿 |
| 门禁 --selftest 双向 + 变异实证 | prodfacesynth 47 条、viewreach ⑤ 各精确变红 |
| py_compile（3 个改动脚本） | EXIT=0 |
| md table / eol / dangling / tenant-audit --full --gate | 全 EXIT=0 |

**浏览器面 e2e 跳过**：本轮改动为后端 handler/公共库、前端组件守卫接线、门禁 Python 脚本，
嵌入式产物未变，按"只测变化面"不跑全量浏览器 e2e。全量断面仍属 b180（下批十轮节点补跑）。

## 3 判定不落地 / 挂账（逐条回码取证）

- 【后端 agent 7 项"已核查有防护"】报表 SQL（b193/b196 裁决）、串行重复 complete（本轮升级为幂等）、
  PAT 写闸、出站事件、用户匿名化、备份并发锁、中间件 fail-closed——均回码确认有防护/已在本轮处理。
- 【前端 agent "已核查有防护"】useCrudTable 全链路、权限判定、路由守卫、轮询组合子、弹窗脏值守卫、
  已接 latest guard 的列表/详情、下载导出、i18n——全仓静态扫描确认，不立项。
- 【主审独立深挖】i18n key 全语言解析（backend 已有 `every_i18n_key_literal_resolves_in_all_locales`）、
  export 闸 17 路由采集面（已有反查）、CI Redis service（`ci.yml:37` 已声明）、悬挂基线（red=[]）——均已有防护。

## 4 悬挂提交分析

起点三仓 `git fsck --dangling --no-reflogs`：根仓 0 / axum 0 / vue 5，全部在 dispositions 有逐枚定性
（历史归档包装作废件），`dangling_audit.py` 判 `✅ 无新增不可达提交`。**无待合并悬挂提交**。
本轮 vue/axum commit 若留 lint-staged WIP 备份，按树哈希尺定性后归档（见 §5）。

## 5 提交与门禁数（终态）

- **提交**：axum `9fa4aab`（分片 complete 幂等化：write_guard + 结果键回放，4 文件）/
  vue `0259bdc`（任务详情竞态守卫 + 大屏列表过期对账，4 文件含 1 新增守卫测试）/
  根仓 `（本文件提交哈希）`（3 门禁脚本 + b197 台账 + 双 gitlink + 悬挂基线）。
- **lint-staged WIP**：vue commit 留备份 `611537e`；树哈希尺定性——WIP^{tree}=fd9c33d 与提交后
  HEAD 0259bdc^{tree}=fd9c33d 整树逐字节相同、git diff 空输出，无独有内容。归档包装 `89d37e2`
  （父 9f5f39e+611537e、树=HEAD fd9c33d）并入 `refs/archive/lint-staged-backups`；
  dispositions 145→146、archived 135→136，悬挂 red=[]，无不可逆清理。
- **门禁数**：run-gates 111 把不变（本轮未新增门禁；prod_face/viewreach 改动均在既有脚本内 + selftest 扩员）。
- **三仓干净**：提交后 axum/vue 工作区无改动；根仓 gitlink 指向 axum `9fa4aab` / vue `0259bdc`。
