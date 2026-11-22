# 质量优化台账 b256（2026-11-22）

## 1 起点与基线

- 起点：根仓 `be5be5b` / stepby-axum `10b384b` / stepby-vue `daf81b8`；三仓 gitlink 逐字符一致。
- **接手时的未完成工作**：axum 工作区有 3 个未提交文件（`upload_chunk.rs` / `upload_chunk_handler.rs` / `integration_tests/upload_chunk.rs`），注释标注 b256，是 b255 分片上传 DoS 修复引入的**回归修补**——b255 用 `expected_part_size = ceil(total/parts)` 当单片上限，真实客户端按固定 5MiB 切片，非整除文件（9MiB/2 片 = 5MiB+4MiB）的首片是 5MiB > 4.5MiB，必被误拒。根仓另有本台账草稿 `quality-batch-256-2026-11-22.md`（§2-§7 待填）。**本轮先补齐该回归修补的验证与收口，再叠加新立项。**
- 本轮性质：**第 29 个质量轮（变化面轮，全量断面仍 b247 第20轮）**——按「每十轮一次全量」规则不跑全量。三路深审（前端交互/后端并发/门禁判据）并行后台运行，结果未回读（网络，与 b242-b244 历史一致），主审亲自独立回码坐实，不采信摘要。
- 基线门禁：`_b256_baseline.log` 71 把 **PASS 71 / FAIL 0 / UNRUN 0**，EXIT=0（244s）。
- 立项：**3 项**——B0（接手回归修补的完整性收口，含其暴露的三态缺陷）、G1（P2 方言门禁假绿）、G2（P3 文档门禁嵌套注释假红）。前端/后端深审 0 立项。

## 2 深审结论汇总（主审独立回码）

- **前端路**（结果未回读，主审独立回码）：0 立项。核查方向：async onMounted 的 await 后副作用注册（b252 已修 `useAliveGuard`，全仓 8 处无漏网）、emit/订阅配对（b255 WS 已接通）、会话边界在途 Promise 代次隔离（b253 已修）、401 队列/flush 幂等（b251 已修）、WS 生命周期、表单前后端校验口径、分页边界、i18n key。
- **后端路**（结果未回读，主审独立回码）：0 立项。核查方向：读-判断-写竞态、fail-open 折叠、tenant_scope 过滤、批量 N+1（b252 岗位已收敛）、资源闸（b140/b147/b240 已覆盖 17 入口）、tokio::spawn 守卫、`scan_out.txt` 已定性豁免清单。
- **门禁路**（结果未回读，主审独立回码并合成夹具实测）：报 2 项均坐实——G1（`dialect_audit.audit_file` 用保留字符串的视图定位方言臂 ⇒ 串内伪臂洗绿裸 `$1`）、G2（`doc_num_guard.strip_rust_comments` 不认嵌套块注释 ⇒ 注释内条目被数进 registry）。

## 3 立项实施与四维度同类横向检索

### B0（接手）分片上传单片上限回归修补 + 三态边界缺陷

- **背景**：b255 的单片上限回归修补（工作区未提交）——新增 `part_size_limit(total_size, total_parts, part_size_hint, body_limit) = max(ceil(total/parts), min(hint, body_limit))` 单源，`validate_init` 加"声明片长 × 片数 ≤ 总大小 + body"放大闸 + 收缩闸，`chunk_init` 会话记录 `part_size` 并回执真实上限，`chunk_part` 落盘前按上限校验。前端本就传 `partSize`（`api/upload.ts:112`），链路完整。
- **新暴露缺陷**：新增集成测试 `test_chunk_upload_accepts_real_client_slice_shape` 断言"超上限片被 400 拒后 session 进度 received=0"，实测报 500「共享态存储暂不可用」。根因：`received_from_disk` 对"目录不存在"与"目录读失败"都返回 `None`，handler 一律 fail-closed。而分片目录只在 `chunk_part` **成功**时创建——init 后 0 片落盘（或全被拒）查进度是**正常业务态**，不该报 500。这违反 b129 三态纪律（把"没有分片"误报成"存储坏了"）。
- **修法（更优方案判定）**：三选一——(A) init 时预建目录（引入副作用、要改 cleanup）；(B) `received_from_disk` 区分 NotFound→空集；(C) 改测试断言掩盖缺陷（否决）。选 B，且**复用 `list_dir` 单源**（本模块目录扫描唯一入口，用 `symlink_metadata` 精确区分 Absent/Unreadable，不依赖跨平台漂移的 `ErrorKind`）而非自写第四份 `kind` 判定。`Absent→Some(vec![])`、`Unreadable / entry_errors>0 / 元数据读不出来→None`、`Listed→实际索引`。
- **四维度同类横查**：
  - ① 同一判据：`read_dir + NotFound` 全模块命中点——cleanup 的 `list_dir`（line 212）已是单源，本处改为复用它；`sweep_stale_chunk_dirs` 的 NotFound 分支（`remove_outcome` / `not_found_outcome`）语义不同（删除结局 vs 进度判据），不连带。
  - ② 同一入口：`received_from_disk` 的 3 个生产调用——`merge_parts:666`（0 片→400 chunk_parts_missing，正确的业务错误）、`chunk_part 进度:260`、`session 进度:298`（0 片→received=0），三处语义逐一验证兼容；无第四处。
  - ③ 无 UI。
  - ④ 共享工具：`list_dir` 原有调用方（cleanup 414/428）行为不变，本处只新增一个调用方；upload_chunk 全测 36/36 即级联验证。
- **验证**：upload_chunk 36/36（31 单测 + 5 Redis 集成测试，含新增真实切片形状 + 放大闸用例 + 三态用例）；clippy 0 警告、fmt 0 diff。Docker Redis 7（`stepby-redis`，密码 `stepby123`）就绪后跑通集成链路——`D:\tools\redis` 的 Redis 5.0 无法加载仓库 RDB v12，且 redis-rs 客户端握手超时，故按 b247/b255 方法用 Docker Redis 7。

### G1（P2）方言门禁字符串内伪臂假绿（门禁）

- **根因**：`dialect_audit.audit_file:591` 用 `strip_comments(code)`（剥注释但**保留字符串字面量内容**）喂 `backend_match_ranges`。字符串文本里写 `if backend == DatabaseBackend::Postgres { SELECT … $1 }` 会被当成真 Postgres 方言臂，区间盖住串内裸 `$1` ⇒ 假绿。合成夹具实测：victim findings=0（应 1），control（MySql 臂）findings=1。**同源函数** `pg_placeholder_scan.py:197` 早在 b251 改用掩码视图，本脚本自身调用点漏改——"共享工具全部调用方"铁律的实锤。
- **修法**：`ranges = backend_match_ranges(rust_mask_noise(code))`——`rust_mask_noise` 与 pgscan 的 `mask_code_noise` 同为 `lib.rust_lex` 单源的等长视图，下标可直接用于 stripped 上的 token 位置；token 检出仍用 stripped（SQL 在字符串里，掩码后不可见）。selftest 新增 `string_fake_arm.rs`（期望 1）。
- **四维度同类横查**：
  - ① 同一判据：`backend_match_ranges` 全仓仅 2 调用方（dialect:591 + pgscan:197）——pgscan 已 masked，本处已修，无第三处。
  - ② 同一入口：`strip_comments` 的下游只有 token 检出与（修前的）臂定位；臂定位已换视图，token 检出必须保留字符串内容（不可换掩码），语义已分离。
  - ③ 无 UI。
  - ④ 共享工具：`rust_mask_noise` 单源已由 prod_face / pgscan / iflet 等使用，本处纳入；pgscan selftest 23 组级联全绿。
- **验证**：dialect selftest 29 类全绿（含新夹具）、真树 659 文件 0 FINDING（合规 282 不变）；pgscan selftest 23 组全绿；**变异实证**：退化回 `stripped` ⇒ `string_fake_arm` 假绿（findings=0≠1）selftest FAIL，恢复即绿。

### G2（P3）文档门禁嵌套块注释假红（门禁）

- **根因**：`doc_num_guard.strip_rust_comments` 自维护简化版注释剥离，`text.find("*/")` 遇 Rust 嵌套块注释 `/* /* */ 尾注 */` 在首个 `*/` 停，尾注里的 `"HeavyEntry::Fake",` 残留进 registry 段被多数。合成夹具（Fake 注入 registry 段内部）实测：旧实现 entries 3→4、报 3 条假红 problems；单源 `rust_code_lines` 下 Fake 不残留、全绿。
- **修法**：删除自维护实现，委托 `lib.rust_lex.rust_code_lines`（Rust 实在词法，处理嵌套块注释 / raw string / 字符字面量，`"\n".join()` 后等长等行）。selftest 新增负控 5（嵌套注释 Fake 不得数入，锚点插在 registry 段**内部**——插段外测不到牙齿）。
- **四维度同类横查**：
  - ① 同一判据：注释剥离副本——`lib.rust_lex`（单源）已被 prod_face / pgscan / dialect_audit 使用；本处自维护第四份已删除，全仓无第五份。
  - ② 同一入口：`code_facts` 是唯一消费方（`strip_rust_comments` 全文件仅此一处调用），已复验。
  - ③ 无 UI。
  - ④ 共享工具：`rust_code_lines` 单源自身未改（只新增一个调用方），其 selftest 10 类夹具未动、全绿。
- **验证**：doc_num selftest 6 条双向 + 2 解析失败夹具全绿、真树 21 文件/28 接线点/17 入口一致；**变异实证**：monkeypatch 回旧简化版 ⇒ Fake 残留 entries=4、3 条假红，新实现 entries=3 全绿。

## 4 挂账与证伪

- 三路深审结果未回读，主审独立回码覆盖前端交互/后端并发两路 0 立项；未回读摘要一律不采信。
- 环境缺位（非本轮引入）：本机 Redis 5.0（`D:\tools\redis`）RDB v12 不兼容 + redis-rs 握手超时 ⇒ 改 Docker Redis 7 跑集成测试；全量 libtest / E2E 按变化面轮约定不跑（断面仍 b247）。
- 长期挂账维持：SSO consent ticket DEL 失败仅 WARN、MySQL 恢复无事务、Helm RWO / scheduler env / RUST_LOG、Pagination 双请求、password 策略、AK 签名不含 query、配置 clamp、cancel-after-commit 窗口、status 值域全仓约定、getJSON 形状未校验、i18n 静态语言包。

## 5 验证汇总（只测变化面，全量仍 b247 断面）

| 项 | 命令 | 结果 |
|---|---|---|
| 起点门禁 | 71 把（`_b256_baseline.log`） | PASS 71 / FAIL 0 / UNRUN 0 |
| B0 后端 | `cargo test --lib upload_chunk`（Docker Redis 7） | 36/36（31 单测 + 5 集成） |
| B0 工具链 | `cargo clippy --all-targets` / `cargo fmt --check` | 0 警告 / 0 diff |
| G1 门禁 | `dialect_audit.py --selftest` + 真树 + pgscan selftest | 29 类全绿 / 0 FINDING / 23 组全绿 |
| G1 变异 | 退化回 stripped ⇒ string_fake_arm 假绿、selftest FAIL | 非虚锁 |
| G2 门禁 | `doc_num_guard.py --selftest` + 真树 | 6 条+2 解析失败夹具全绿 / 21-28-17 一致 |
| G2 变异 | monkeypatch 回旧简化版 ⇒ entries=4、3 假红 | 非虚锁 |
| 变化面门禁批 | `run-gates.py --only {12 组 19 把}`（`_b256_gates_changed.log`） | PASS 19 / FAIL 0 / UNRUN 0 |

**说明**：本轮变化面全绿，无 FAIL/UNRUN；全量 libtest 与 E2E 类门禁按约定不跑（断面仍 b247）。B0 集成测试用 Docker Redis 7（`stepby-redis` 容器，密码 `stepby123`）跑通，测完 shutdown 恢复环境。

## 6 终态回填

- **门禁终态**：起点 71 全绿 + 变化面 19 全绿；dialect 29 类 / pgscan 23 组 / doc_num 6+2 全绿；真树 0 FINDING、21-28-17 一致；两处变异实证均非虚锁。
- **错误警告终态**：axum clippy 0 警告 / cargo fmt 0 diff；前端无改动（vue-tsc/eslint/prettier 断面沿用 b255 全绿）。
- **改动文件**：根仓 `scripts/dialect_audit.py`、`scripts/doc_num_guard.py`、`CHANGELOG.md`、本台账；axum `src/common/upload_chunk.rs`、`src/handler/upload_chunk_handler.rs`、`src/integration_tests/upload_chunk.rs`（后两者为接手的 b255 回归修补）。vue 无改动。

## 7 悬挂提交处理与提交

- **悬挂分析**：起点 18 枚全在基线（根仓 `4682cf9` 为 b242 amend 旧提交 tree=a05b343 全等；vue 17 枚 WIP/archive 均在归档 ref），无新增、不需要内容回查。
- **提交序列**：axum（B0，含接手的 b255 回归修补）→ 根仓（G1+G2+台账+CHANGELOG+gitlink）。vue 无改动。
- **终态三仓哈希**：stepby-axum `8a97b7b` / stepby-vue `daf81b8`（无改动）/ 根仓 `6781e28`（主提交 fix(gates,b256)）。台账自引用哈希由本回填提交记录——本台账无法记录自己所在的回填提交哈希（按惯例）。
