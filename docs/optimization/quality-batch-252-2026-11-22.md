# 质量优化台账 b252（2026-11-22）

## 1 起点与基线

- 起点：根仓 `390b35b` / stepby-axum `2603d6d` / stepby-vue `ea36d95`，三仓 tracked 干净、无 stash、gitlink 逐字符一致；悬挂审计 18 枚全在基线、归档覆盖 170 枚、无新增。
- 本轮性质：**第 25 个质量轮（变化面轮，全量断面仍 b247 第20轮）**——按「每十轮一次全量」规则不跑全量。三路深审（前端渲染/资源释放、后端查询/资源边界、门禁判据鲁棒性）并行后台运行，报告已回读，逐条主审亲自回码 + 可复现证据判定，不盲信口头摘要。
- 基线门禁：`_b252_baseline.json` 69 把 **PASS 69 / FAIL 0 / UNRUN 0**，EXIT=0（265s）。两把近期改过的门禁 `pg_placeholder_scan`(23 组) / `dialect_audit`(26 类) selftest 独立复验全绿，无回归。
- 立项：**4 项**（F1 前端卸载竞态 P1、B1 后端 N+1 P2、G1 门禁围栏副本假绿/假红 P1、G2 门禁解码口径假红 P2）。四项均有可复现证据与可证伪锁。另有 1 候选（G3 `except OSError` 漏 `UnicodeDecodeError`）按对照组排除，见 §4。

## 2 深审结论汇总（逐条回码判定）

- **前端路**（Explore-1）：报 4 类候选。坐实 2 处同族真实竞态（async onMounted 的 await 后注册副作用，卸载钩子先跑 → 泄漏）：`monitor/server`(poller 复活)、`system/flow`(mq+ws 泄漏)，合并为 F1 一项；「v-for key 用可编辑 n.id」「404 窄屏」为可用性/样式偏好，无坐实不可自修受害者，不立项。
- **后端路**（Explore-2）：报 1 处坐实缺陷 B1——`sys_post_handler::remove` 批量删除逐 ID 调 `get_post_by_id` N+1，是 user/role 同族（b71 已批量化）的最后漏网点，且漏 distinct 归一。其余 N+1 / 句柄 / 事务远程调用等候选均命中成熟守卫或有据设计取舍。
- **门禁路**（Explore-3）：报 3 处。G1（高，假绿+假红）坐实——`doc_entry_glue_scan` 自带第三份围栏正则副本，缺 b236 的 BOM 前缀且 opener 长度截 3；G2（中，假红）坐实——`scan_file` 严格 utf-8 与同脚本 `read_target_texts` 的 `errors="replace"` 口径分裂；G3（低）排除，见 §4。

## 3 立项实施与四维度同类横向检索

### F1（P1）前端：async onMounted 的 await 后注册副作用，卸载竞态泄漏

- **根因**：`onMounted(async () => { await load(); register() })` 中，组件若在 await 期间卸载，卸载钩子先执行（此刻无副作用可清），await 恢复仍调用 `register()`：`monitor/server` 的 `poller.start()` 复活定时器写已销毁组件；`system/flow` 的 `mq.addEventListener` + `wsService.on` 在卸载后注册，清理钩子已跑过 ⇒ 永久泄漏。
- **修复**：新增单一事实源 `useAliveGuard()`（`onScopeDispose` 置 alive=false，覆盖卸载与 scope stop），两处消费点顶层取 `isAlive`，onMounted 的 await 后、首个副作用注册前 `if (!isAlive()) return`。
- **四维度同类横查**：
  - 同一判据：全仓 `onMounted(async` 共 8 处，逐一回码——`audit-dashboard`/`MyLoginPanel`/`report/designer`/`recording`/`AnnouncementBanner` 的 await 后无"需卸载清理的副作用注册"（只加载数据），`workbench` 的 `setInterval` 在 await 之前（安全）；仅上述 2 处命中，**已连带修复**。
  - 同一入口：`useVisiblePolling` 内部 `onBeforeUnmount(stop)` + `shouldPoll`(inTree) 已挡住 KeepAlive 失活路径，但挡不住"调用方在 await 后重新 start"——修复在消费点判活，与内部闸门互补，无语义冲突。
  - 同一渲染分支：无。
  - 共享工具：`useAliveGuard` 为新增共享工具，调用方仅 2 处（本轮全部覆盖），单测 5 条 + 静态守卫 4 条全过。
- **验证**：`vitest run useAliveGuard.test.ts aliveGuardWiring.guard.test.ts` 9/9；vue-tsc/eslint/prettier 变化面全绿（见 §5）。守卫含反向断言（判活必须排在副作用注册之前），非虚锁。

### B1（P2）后端：post 批量删除审计归属预解析 N+1（user/role 同族漏修）

- **根因**：`sys_post_handler::remove` 逐 ID `get_post_by_id(pid, tenant_id)`（最多 MAX_BATCH_DELETE_SIZE 次往返，每次附带租户校验），只为读 tenant_id 做审计归属决议；user/role 同场景 b71 已改走 `tenant_ids_by_xxx_ids` 单条 `is_in`，post 是最后漏网点，且漏 distinct 归一（重复 id 会误判 all_resolved）。
- **修复**：`SysPostService::tenant_ids_by_post_ids` 用仓储现成 `find_by_ids`（单条 is_in，过滤 del_flag='0'）；handler 改一次批取 + `distinct` + `all_resolved`，并在**内存**用 `tenant_allowed` 复现原逐条口径的跨租 forbidden 语义（零 DB 往返）。授权真相仍在 `delete_posts` 事务内 `tenant_allowed`，审计预解析不承担授权。
- **四维度同类横查**：
  - 同一判据：全 handler 搜逐条 `get_xxx_by_id` 用于批量审计归属的点——user/role 已批量、post 本轮修，其余（dict/config 等）无此模式，**无残留**。
  - 同一入口：`find_by_ids` 已被 get/update 等复用；新增只读映射方法不改动既有查询语义。
  - 同一渲染分支：无（后端）。
  - 共享工具：`tenant_allowed` 判据未改，只复用到新决议路径；删除事务内的授权判据未动。
- **验证**：`cargo test --lib sys_post_service::tests` 2/2（批量映射口径 + 跨租语义 + 静态锁：remove 函数体不得再逐条 get_post_by_id）；clippy 0 warning。静态锁精确截取 `remove` 函数体，不误伤 get/update 的合法单条调用。

### G1（P1）门禁：doc_entry_glue_scan 围栏判据第三份副本（假绿+假红）

- **根因**：`doc_entry_glue_scan.py:86` 自持 `^\s*(`{3,}|~{3,})` 私有围栏正则（b231 加），与 b236 单源 `md_fence.FENCE_RE = ^\ufeff?\s*(...)` 有两处分歧：① 缺 BOM 前缀 ⇒ 首行 BOM+首行围栏时状态错位；② opener 强制截 3 字符 ⇒ 四反引号开启后三反引号被误判闭合。注释虽称"同源"实为复制粘贴第三份副本（另两家 doc_heading_guard / md_table_guard 已 import `fenced_lines`）。
- **修复**：`scan_text` 直接消费 `fenced_lines(text)` 布尔掩码，删除私有正则与配对逻辑，结构上不再漂移。
- **四维度同类横查**：
  - 同一判据：全仓 `scripts/*.py` 搜围栏正则，仅此一处私有副本，**已收敛**；单源 `md_fence` 三消费方（heading/table/glue）现同源。
  - 同一入口：scan_text 的条目检测输入不变，只替换围栏判定来源，行号逐行对齐（同一 `split("\n")`）。
  - 同一渲染分支：无（脚本）。
  - 共享工具：`fenced_lines` 未改，只新增调用方；其自身 selftest 26 类含 BOM/长围栏全绿。
- **验证**：`doc_entry_glue_scan.py --selftest` 12/12（新增 ⑥b BOM 首行围栏、⑥c 长围栏三反引号两夹具）；证伪——旧私有副本对 ⑥b 夹具粘连数=1（伪条目被当真），新逻辑 0，非虚锁。

### G2（P2）门禁：doc_heading_guard.scan_file 解码口径分裂（假红）

- **根因**：同一脚本 `read_target_texts`（b185）用 `errors="replace"` 容忍历史 GBK 文档，而 `scan_file` 用严格 `encoding="utf-8"`；两者扫同一批 `targets`，任一 GBK/非法字节文档令 `scan_file` 抛 `UnicodeDecodeError` ⇒ 门禁自身崩溃（假红），而引用核对路径正常。
- **修复**：`scan_file` 改 `errors="replace"`，与同文件口径一致；新增 R3 夹具 ㉑（GBK 含两个相同 ASCII 编号标题 → scan_file 不抛且抓到重号）。
- **四维度同类横查**：
  - 同一判据：全仓门禁 `open(..., encoding="utf-8")` 严格解码点逐一判定——读 UTF-8-by-spec 文件（.rs / AGENTS.md / TESTING.md）的 fail-closed 是正确设计（见 §4 G3）；读"历史文档面"的必须容忍 GBK。本处 scan_file 与 read_target_texts 同面 ⇒ 属后者，**已修**；无第三处同面严格解码。
  - 同一入口：scan_file 与 read_target_texts 同扫 targets，现口径统一。
  - 同一渲染分支：无（脚本）。
  - 共享工具：无（改的是文件自身读取口径）。
- **验证**：`doc_heading_guard.py --selftest` 21 组（新增 ㉑）；证伪——严格解码对 GBK 夹具抛 `UnicodeDecodeError: invalid byte 0xd6`，假红坐实。

## 4 挂账与证伪

- 长期挂账维持：Pagination 双请求、password 策略、AK 签名不含 query、配置 clamp、并发写唯一约束、租户配置兜底、PROTECTED_ROUTES 全量派生、幂等 cancel-after-commit 窗口、status 值域全仓约定、getJSON 形状未校验（b250 降级）——本轮无一有可证伪、不破坏链路的更优方案，不动。
  - getJSON 形状未校验：本轮复核 `webStorage.ts` 50 处调用方——所有写入均为本站 `setJSON(key, list)`，非数组只能来自手动篡改/旧版本残留（用户清站点数据可自修）；`getJSON` 返回 `unknown`、形状由调用方判定是合理契约，全仓同构。维持降级。
- **G3 排除（对照组）**：`ts_export_audit.py:98` / `doc_baseline_check.py:324,414` 的 `except OSError` 未捕获 `UnicodeDecodeError`。这三处读 UTF-8-by-spec 文件（.rs / AGENTS.md / TESTING.md），非法字节属输入损坏 ⇒ 未捕获异常仍响亮失败、退出码非 0、**不会假绿**；与 G2 的"历史 GBK 文档面应容忍"语义层不同（G2 有真实 GBK 语料，G3 无）。按「宁缺毋滥」不立项。
- 全量断面仍 b247（第20轮）；本轮变化面轮按约定不跑全量。
- 变异实证总表：F1 去掉判活 → 守卫红（判活必须排在副作用前）；B1 恢复逐条 get_post_by_id → 静态锁红；G1 换回私有正则 → ⑥b 夹具红；G2 换回严格解码 → ㉑ 夹具红。四项均非虚锁。

## 5 验证汇总（只测变化面，全量仍 b247 断面）

| 项 | 命令 | 结果 |
|---|---|---|
| 起点门禁 | `run-gates.py --only {69 把}` (`_b252_baseline.json`) | PASS 69 / FAIL 0 / UNRUN 0 |
| 门禁 selftest 复验 | pg_placeholder_scan / dialect_audit | 23 组 / 26 类全绿 |
| 前端 F1 | `vitest run useAliveGuard.test.ts aliveGuardWiring.guard.test.ts` | 9/9 |
| 后端 B1 | `cargo test --lib sys_post_service::tests` | 2/2 |
| 门禁 G1 | `doc_entry_glue_scan.py --selftest` | 12/12 |
| 门禁 G2 | `doc_heading_guard.py --selftest` | 21 组 |
| 前端 F1 + 修复的 relogin | `vitest run {useAliveGuard,aliveGuardWiring,reloginLogoutDeadlock}` | 12/12（格式化后复验） |
| 前端类型/lint/格式 | `vue-tsc --noEmit` / `eslint` / `prettier --check` | 0 错误 / 0 警告 / 全合规 |
| 后端 lint | `cargo clippy --lib -- -D warnings` | 0 警告 0 错误（含 migration/governance） |
| G1/G2 真树门禁 | `doc_entry_glue_scan.py` / `doc_heading_guard.py` | 0 粘连 / 无重号悬空，EXIT=0 |
| 变化面门禁批 | `run-gates.py --only {14 把}` (`_b252_changed_gates.json`) | PASS 70 / FAIL 1（prettier 时序）/ UNRUN 0 → 复验 PASS 71 |
| 悬挂审计 | `python scripts/dangling_audit.py` | 见 §7 回填 |

**预先存在问题一并修复**（用户明确要求）：`vue-tsc` 全项目检查暴露 `reloginLogoutDeadlock.test.ts:45`（b251 引入）的 `AxiosRequestConfig` → `InternalAxiosRequestConfig` 类型不兼容（AxiosError 构造器契约），本轮改为精确的 internal 类型，0 错误。变化面门禁首轮 `prettiersynth` FAIL 系门禁在我格式化新守卫文件**之前**读取（时序，同 b229），格式化后复验 PASS。

## 6 终态回填

- **三仓终态哈希**：stepby-vue `d2ee31b` / stepby-axum `07794aa` / 根仓 `4baaa26`
  （台账哈希回填为随后的 docs 提交，按惯例本台账无法记录自己的提交哈希）。
- **门禁终态**：起点 69 PASS + 变化面 70 PASS + prettier 复验 1 PASS = 全绿，FAIL 0 / UNRUN 0。
- **错误警告终态**：vue-tsc 0 / eslint 0 / prettier 全合规 / clippy 0 warning / py_compile OK / eol OK / doc_baseline 一致。

## 7 悬挂提交处理与提交

- 提交序列：vue `d2ee31b` → axum `07794aa` → 根仓 `4baaa26`（脚本 + CHANGELOG + 本台账 + 2 gitlink）→ 台账哈希回填 docs 提交。
- **悬挂**：vue 提交 d2ee31b 的 lint-staged 生成 1 枚 WIP `2667dc8`（父 ea36d95）。树哈希尺回查：`2667dc8^{tree}=e3e49d8` 与 `d2ee31b^{tree}` 逐字符相同、`git diff` 零输出 ⇒ 钩子未改一字、无独有内容。按 b86 §12 / b91 通道以 `commit-tree` 生成双父包装 `5bb8c17`（父=旧 ref a79a561+2667dc8，树=HEAD e3e49d8）挂 `refs/archive/lint-staged-backups`；disposition 登记入 dangling baseline，`--update-baseline` 重算后归档覆盖 170→171 枚。终点悬挂审计 ✅：18 枚全在基线、无新增不可达提交。三仓 tracked 干净、gitlink 逐字符一致。
