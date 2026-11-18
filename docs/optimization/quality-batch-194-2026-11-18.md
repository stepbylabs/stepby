# 质量批次 b194 台账（2026-11-18）— 增量深审修复轮

> **起点**：b193 完整收口，任务 8/8 完成，三仓干净、无 stash、无悬挂（red=[]）、Redis 在线。
> 无遗留任务，本轮为全新增量轮。用户强指令"只测变化面、每十轮一次全量" ⇒ 增量深审修复轮，
> 全量断面仍属 b180（静态面 b193 顺带刷新过）。
>
> **方案分析**：b180–b193 已审透大量面，本轮给三路深审更严格的"已覆盖面排除清单"，聚焦
> 尚未系统审过的新面；主审独立深挖 6 个方向（配置热更分界 / xlsx 公式注入 / 上传路径穿越 /
> 分片合并 / verifySearchWorks fail-open / check() 记账族）。所有线索必须回码亲眼确认符号
> 存在才立项。

## 0 取证方法

- 三路 Explore agent 并行只读深审（后端 / 前端 / 门禁 e2e），各带 b193 更新后的排除清单 +
  "所引文件:行号必须亲眼确认"纪律。
- 主审独立深挖上述 6 个新方向，逐处回码。
- 门禁自检基线改动前先跑（run-gates selftest 72、dangling selftest 45、prod_face selftest 34）全绿。

## 1 落地项（每项含级联 + 可证伪）

### 1.1【P1·前端】分片上传失败分支不收敛，吞掉混合场景成功文件的附件

**根因（前端 agent 报，主审回码 + 变异实证）**：`src/components/FileUpload/index.vue` 的
`handleChunkedUpload` catch（:209-213）在分片上传失败时扣 `number`、关遮罩、报错后**没有调用
`uploadedSuccessfully()`**；而同文件单请求失败收尾 `handleUploadError`（:232-238）扣计数后
**有**调用。`uploadedSuccessfully()`（:261-269）是唯一把 `uploadList` 合并进 `fileList` 并
emit `update:modelValue` 的收敛口，判据是 `uploadList.length === number`。

触发链：>8MB 分片文件 A 失败 + 另一文件 B 成功 → A 失败只扣 number 不收敛；若 B 先成功时
number 仍含 A（number=2, uploadList.length=1）判据不成立，随后 A 失败扣到 number=1 但无人
再触发收敛 ⇒ B 的成功 URL 永不进 modelValue，用户看到"上传成功"却提交丢附件。同族
b117/b138 已修成功/失败提示，但这条分支漏网。

**修法**：catch 内补 `uploadedSuccessfully()`，与 `handleUploadError` 对齐；加 2 条可证伪测试
（`chunkedProgress.test.ts`：成功先到 / 失败先到两种时序，均断言成功文件 URL 进 modelValue）。
**变异实证**：移除新增的 `uploadedSuccessfully()`，"成功先到"用例精确变红（MUTANT_EXIT=1），
"反序"用例仍绿（后到成功会自行收敛）——两条覆盖不同分支，非冗余。恢复后 5/5 通过。

### 1.2【P1·门禁基建】e2e 断言质量扫描器漏整套 check() 记账族（采集面 + 判据双盲）

**根因（gate agent 上轮报过、主审本轮回码取证升级）**：`scripts/e2e_assertion_scan.py` 的
采集面判据 `RE_RECORD_SITE`（:66）只认 `record/recordSoft/recordSkip`；判据核心（正则
:108-124 + 主循环 :402-439）全面绑定 record 族的"第三参是判据位"。但仓内真实存在 3 个用
`check(name, cond, detail)` + `passCount/failCount` 记账的等价断言文件：
`editor-a11y.mjs:68`、`webauthn.mjs:56`、`http-status-convention.mjs:75`——全部不在
`e2e-assertion-baseline.json` 的 11 文件采集面里。强制 `--targets` 复扫这 3 文件当前 **0 处
违规**（潜伏盲区，非已发生假绿）：将来任何人在其中写 `check('x', foo || true)` 会永久逃过门禁。
双重盲区：① 文件不进面；② 即使进面，`scan_text` 的恒真正则也不认 check 调用。

**修法（两层，缺一不算修完）**：

1. 采集面：`has_record_site()` 同时识别"记账函数定义（`function check(`/`const check =`）
   - `passCount +=|++` 累加"的组合——真树实测恰好命中 3 文件、零误伤（`main.mjs` 等含 check
     但无 passCount，不误纳）。
2. 判据：新增 `RE_CHECK_CALL` + check 第二参（判据位）恒真检测，复用 `_call_args` 括号平衡
   解析；跳过 `function check(` 定义行（实参是形参）。覆盖字面 true / `|| true` / `>= 0` 三类。
3. selftest：新增独立 check 夹具（定义行不得报 / 变量不报 / 三类恒真必报）+ 采集面双向
   （记账 check 进面、普通 check helper 不进面）。**夹具用真树实际写法 `passCount += 1`**
   （首版夹具误用 `passCount++` 导致 selftest 绿而真树没进面——已按"变异夹具必须走到真实
   缺陷形态"纪律订正）。
4. 基线 `files` 段 11→14 同步 3 文件（total 保持 0，无自动抬高路径——本脚本无 --update-baseline）。

**级联 + 变异实证**：assertscan 门禁（--strict --baseline）EXIT=0、基线对账 0→0 无漂移。
变异移除 check 判据与采集面识别 ⇒ selftest 精确报 4 条红（3 判据 + 1 采集面），恢复全绿。

### 1.3【P1·后端】分片上传 received 并发读-改-写竞态（磁盘事实源根治）

详见 §3.1（方案演进取证）。落地摘要：`upload_chunk.rs` 新增 `received_from_disk` 纯函数；
`merge_parts`/`chunk_part`/`chunk_session` 三处判定源从 session.received（会丢的快照）迁到磁盘
分片文件（天然权威、无锁）；clippy 级联（`mut`/`collapsible_if`）一并修。新增 3 条纯函数测试 +
merge 接线测试（stale_meta：session 空但磁盘齐 ⇒ 必须成功），3 条集成全链测试通过。
首发方案（迁 set_add）经回码发现 local 档非原子而否决——这是"深入分析更优方案"的关键转折。

## 2 验证（变化面）

| 判据                                                    | 读数                                                                                                                          |
| ------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------- |
| 全量 vitest                                             | 282 文件 / 2783 例全过（b193 是 2781，本轮 +2 条混合场景用例）                                                                |
| FileUpload 定向                                         | 5/5（含 2 条 b194 新用例）；变异实证 MUTANT_EXIT=1                                                                            |
| prettier / eslint / vue-tsc（前端改动面）               | 全 EXIT=0                                                                                                                     |
| e2e_assertion_scan --selftest                           | SYNTH_OK（含新增 check 双向断言）                                                                                             |
| assertscan --strict --baseline                          | EXIT=0，基线对账 0→0                                                                                                          |
| run-gates selftest（改动前基线）                        | 72/72                                                                                                                         |
| run-gates 全门禁电池                                    | 首跑 PASS 102 / FAIL 2（eolsynth+eolcheck）/ UNRUN 7；归一两个 JSON 行尾后 eol 两把转绿（eolcheck 0 / eolsynth 22 条双向）    |
| cargo check --lib / clippy --lib -D warnings            | 全 EXIT=0（clippy 级联：mut + collapsible_if 已修）                                                                           |
| upload_chunk 定向                                       | 28/28（含 4 条 b194 新测试 + 3 条集成全链）；变异实证 MUTANT_EXIT=101（merge 判据退回 session.received 时 stale_meta 精确红） |
| doc 门禁 5 把 / config_parity / py_compile / assertscan | 全 EXIT=0                                                                                                                     |
| 租户审计 --full --gate / 悬挂审计                       | 见 §5                                                                                                                         |

**浏览器面 e2e 跳过**：本轮改动为前端组件（挂载单测覆盖）+ Python 门禁脚本；嵌入式产物未变
（无前端运行时代理链改动），按"只测变化面"指令不跑 1 小时+ 全量浏览器 e2e。

## 3 判定不落地 / 挂账（逐条回码取证）

### 3.1【P1·已落地·更优方案】分片上传 received 读-改-写竞态

**真缺陷（后端 agent 报 + 主审回码确认）**：`upload_chunk_handler.rs::chunk_part` 原实现
"读 session JSON → `received.insert(index)` → 整体写回 set_ex"是无锁 read-modify-write。前端
`upload.ts:248-249` 用 `Promise.allSettled` 3 路并发传片（CHUNK_CONCURRENCY=3），并发分片各读
同一旧 received、各自 insert 后整体覆盖 ⇒ 后写覆盖先写，received 永久少片 ⇒ `merge_parts`
判缺片、会话卡到 TTL 过期、用户白传。

**方案演进（"深入分析是否有更优方案"的直接产物）**：

1. 首发方案"迁到 `SharedStore::set_add`"被主审否决——`LocalStore::set_add`（local_store.rs:819-837）
   本身非原子（get→append→set_ex），源码注释已登记该局限，仅在 sso 吊销索引场景因有 SCAN
   兜底而"可接受"；分片上传无兜底，迁移只是把竞态挪到 store，默认 local 档仍丢 ⇒ 假修复。
2. 备选"write_guard 自旋闸"需新并发原语 + 防锁死测试，规模大。
3. **采纳"磁盘即事实源"（最简且正确）**：`merge_parts` 本就逐个读 `part_file_name(idx)` 文件，
   磁盘分片才是完整性的天然权威；session.received 只是个会丢的冗余快照。故彻底解耦：
   - `upload_chunk.rs` 新增 `received_from_disk(dir, total_parts)`：扫目录里严格
     `NNNNNNNN.part` 普通文件（排除目录/非法名/越界索引），返回有序去重索引；目录读不出来
     返回 None（与空集三态可分，fail-closed）。
   - `merge_parts`：完整性判据从 `session.received.len()` 改为磁盘扫描结果（同源、无锁）。
   - `chunk_part`：删除 received 读改写，只保留分片落盘 + 会话键滑动续期；进度从磁盘扫描。
   - `chunk_session`：断点续传 receivedIndexes 改从磁盘扫描（补传判据与磁盘同源）。
   - `chunk_abort`：无需额外清理（磁盘随目录清理，session 无 received 权威副本）。
     全链零新增锁/原子原语，竞态从根上消失。

**级联修复**：`session` 变量去掉多余 `mut`（clippy 零警告）；`collapsible_if` 改 let-chain；
测试夹具从误用的 `passCount++` 订正为真树 `+= 1`（另一处，见 §1.2）。

**可证伪测试**（upload_chunk.rs）：

- `received_from_disk_is_ordered_and_complete_regardless_of_write_order`：乱序落 0/2/1 三片 +
  越界/非法名噪声 ⇒ 扫出 [0,1,2]（并发落盘后事实不丢）。
- `received_from_disk_ignores_directory_disguised_as_part`：目录伪装成分片名不入索引。
- `received_from_disk_unreadable_is_none_not_empty`：目录不存在返回 None（fail-closed 非静默空集）。
- `test_merge_parts_order_and_missing` 增 `stale_meta`（session.received 空但磁盘齐全）⇒ merge
  必须成功——钉死"磁盘权威、不读 session.received"，退回旧判据立即红。
- **变异实证**：把 merge 判据换回 `session.received`，`stale_meta` 断言精确变红（见 §5）。
- 全链集成 `test_chunk_upload_full_chain` / `error_branches` / `test_switch_backend_chain` 全过。

### 3.2 其余驳回（回码取证）

- 【门禁 agent 4 条】endpoint-coverage "漏第二条链式方法"：实测正则用全局 finditer，
  同行两条 `.route()` 全抓到（:110），且有 120 条合成路由采集面自检 ⇒ 幻觉，驳回。
  "5xx 基线失败轮无条件覆盖"：定位到的基线写入（`dangling_audit.py`）有精密四项守卫
  （上轮刚验证），agent 所指符号未亲眼确认 ⇒ 驳回。"窗口相交闸 time fail-open" /
  "doc_delta_guard selftest 临时仓零清理"：符号未亲眼确认 / 系统临时目录不污染工作树 ⇒ 驳回。
- 【前端 agent 另 2 条】FileViewer onCancel 路径错误（找不到 `src/components/FileViewer/index.vue`，
  符号不存在）⇒ 驳回；single 模式 handleStart 提前 return 仅"错误提示不显示"（P3、有 onError
  兜底、低价值）⇒ 本批不立项。
- 【主审独立 6 向】配置热更分界（ai.max_concurrency 启动只读、config_service.rs:158 明确不透光
  sys 热值、masked 回显不含该字段，无假入口）、xlsx 公式注入（excel.rs:548 `Data::String` 类型
  断言钉死，写入字符串单元格不产生公式）、上传路径穿越（save_upload_bytes 用 gen_uuid_filename
  服务端生成文件名 + 扩展名白名单 + magic bytes，原始名仅展示）⇒ 均已有成熟防护，0 条。
  **分片合并完整性**：深挖后发现 session.received 的并发读改写竞态（见 §3.1，已落地修复）。
  `verifySearchWorks` serverRows=-1 退回 settled（:573）：明细 :6260 打印"响应 -1 行"评审可察觉，
  且改动牵动 deep-e2e 全量（本轮不跑）无法验证无回归 ⇒ 候选挂账，不立项。

## 4 剩余挂账

- P2/P3：verifySearchWorks fail-open（§3.2）、assertscan --strict 漏 pw-pseudo-in-dom 且基线只比
  total 不比 by_kind（当前 0 处、防未来，低收益，暂不扩大判据面）。
- 全量断面仍属 b180；按用户"每十轮一次全量"，下个十轮节点或明确要求时补跑浏览器面全量。

## 5 终态回填

**改动面**：

- `stepby-vue`：`src/components/FileUpload/index.vue`（catch 补 uploadedSuccessfully）、
  `chunkedProgress.test.ts`（+2 混合场景用例）。
- `stepby-axum`：`src/common/upload_chunk.rs`（received_from_disk + merge 判据 + 4 测试）、
  `src/handler/upload_chunk_handler.rs`（chunk_part/chunk_session 判据迁磁盘 + clippy 级联）。
- 根仓：`scripts/e2e_assertion_scan.py`（check 族采集面+判据+selftest）、
  `scripts/e2e-assertion-baseline.json`（files 11→14）、`docs/optimization/dangling-audit-baseline.json`
  （行尾归一，b193 遗留 CRLF）、本台账 + 两仓 gitlink。

**级联修复**：

1. 全门禁电池首跑 FAIL 2（eolsynth + eolcheck）——根因是两个 JSON 声明 eol=lf 但工作树 CRLF
   （dangling-audit-baseline.json 是 b193 我用 Python 文本写留下、本批 assert 基线同样）。
   二进制重写为纯 LF（338 + 63 处 CRLF 消除）后 eolcheck 0 / eolsynth 22 条双向全绿。
2. 后端改 `mut session` → 去 mut（clippy unused_mut）；`if let { if }` → let-chain（clippy
   collapsible_if）——两处都是改动引入的警告，全数清零（clippy -D warnings EXIT=0）。
3. 变异夹具 `passCount++` → `+= 1`（真树实际形态）订正，防"selftest 绿而真树没进面"。

**验证终态**：全量 vitest 282/2783 EXIT=0、FileUpload 定向 5/5 + 变异 MUTANT_EXIT=1、
upload_chunk 定向 28/28 + 变异 MUTANT_EXIT=101、全量 libtest（最终字节）
**2374 passed / 0 failed / 1 ignored EXIT=0**、cargo check + clippy -D warnings 全 0、
assertscan --strict --baseline 0→0、eol 两把全绿、run-gates selftest 72/72、
doc 门禁 5 把全 0、config_parity 0、py_compile 0、租户审计 PASS（567 文件/候选 8 无新增）、
悬挂 red=[]。门禁电池首跑 PASS 102 / FAIL 2（eol，已修）/ UNRUN 7（环境缺位：8080 未起 5 +
docker 2，均非本轮引入；libtest/clippy 已在最终代码上单独全量复跑转绿）。

**提交**：`stepby-vue` `976fda8`（分片上传失败收敛，lint-staged 正常执行）、
`stepby-axum` `729317d`（disk-as-truth 根治并发丢片）、根仓 `aea8b36`（断言扫描器 + 基线 +
台账 + 双 gitlink）；另一次根仓提交（悬挂基线终态）在下方归档后补记。

**悬挂终态**：审计 EXIT=0、red=[]（vue 不可达回到基线 5 枚）。vue 提交产生 lint-staged 备份
`964373f` 按 b191/b193 先例树哈希尺定性——`964373f^{tree}` = HEAD `976fda8^{tree}` =
`39f5cf24`（逐字符相同，`git diff --name-only` 0 文件）⇒ 钩子零改写、内容 100% 已落地；
用 `commit-tree`（父 = 旧 tip `234d9e7` + 本枚）生成归档 `e8244b6`，ref 前移、ancestor 校验通过，
`dangling-audit-baseline.json` 的 repos/archived(132→133)/tip/dispositions 四项同步（二进制写
LF 避免 eol 门禁），悬挂由 RED 转绿，全程无不可逆清理。
