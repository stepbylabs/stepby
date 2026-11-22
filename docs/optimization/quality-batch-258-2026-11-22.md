# 质量优化台账 b258（2026-11-22）

## 1 起点与基线

- 起点：根仓 `41c5b91` / stepby-axum `8a97b7b` / stepby-vue `577bec0`；悬挂审计 18 枚全在基线、无新增。
- 本轮性质：**第 31 个质量轮（变化面轮，全量断面仍 b257 第 30 轮）**——按「每十轮一次全量」规则本轮不跑全量。三路深审（前端交互竞态 / 后端并发租户 / 门禁判据+部署）并行后台运行，三份报告全部回读；结论一律主审亲自回码 + 合成夹具坐实，不采信摘要。
- 接手遗留：stepby-vue 工作区有上一轮未提交的 b258 `apiCache.ts` + 测试改动（b257 代次递增引入的僵尸 pending 缺陷），先验证其完整性再纳入本轮。
- 立项：**5 项**——F1（P2 前端 apiCache 僵尸 pending，接手遗留）、F2（P2 前端 useCrudTable 互斥锁与判活票不同源）、G1（P2 门禁 n_claim 引用排除固定窗假红）、G2（P2 门禁 config_structure 两处固定窗：md-title 假绿 + .rs 假红）、D1（P2 部署 Helm 默认 RWO×多副本矛盾）。后端深审 0 立项。

## 2 深审结论汇总（逐条回码判定）

- **前端路**（已回读）：报 1 项 P2（useCrudTable `updateBusy` 与 `detailGuard` 不同源）。主审回码坐实：新回归测试在旧实现上红（第二次 handleUpdate 只发 1 次请求）⇒ 立项 F2。其余 6 方向（emit 配对、跨代污染、分页、权限、i18n、同模式副本）逐段回码 0 立项。
- **后端路**（已回读）：0 项。四个 `scan_out.txt` 候选（backup spawn / scim N+1 / fs blocking / regex_new）逐条回码全部排除，与主审独立核实一致：spawn 有 catch_unwind+超时 abort、N+1 在事务内且有界 100、fs 在 spawn_blocking 内或单次元数据、regex 全为编译期常量 LazyLock。六方向（租户谓词/权限/共享态/背压/错误传播/事务）0 立项。
- **门禁+部署路**（已回读）：报 4 项。主审逐条合成复现后：立项 3 项（n_claim 引用窗、config_structure md-title 12 行窗、Helm RWO×多副本）；config_structure 的 `.rs text[:4000]` 与另外两项同族一并纳入 G2。0 立项方向（cfg(test) 裸判据、解码口径分裂、selftest toothlessness 独立案例、探针/env/config 漂移）排除理由见报告。

## 3 立项实施与四维度同类横向检索

### F1（P2）apiCache 显式失效后 `.finally` 僵尸 pending（前端，接手遗留）

- **根因**：b253 引入 `sessionEpoch` 判活、b257 让三个失效入口都递增代次；apiCache `.finally` 里原实现额外加了 `sessionEpoch === epochAtStart` 条件。b257 后，失效**任一**前缀导致 epoch+1，**无关 key** 的在途请求完成时 epoch 不匹配 ⇒ 不删自己的 pending ⇒ `pendingMap` 残留已 resolve 的僵尸 Promise（旧数据）。下次调用命中它直接返回旧值——配置页改配置后部门树仍看到旧树。
- **修法（更优方案判定）**：候选 A 给 `.finally` 的 epoch 条件补新判据（越修越复杂）；候选 B **删掉 `.finally` 里的 epoch 条件**，只保留 `pendingMap.get(cacheKey) === p` 的 identity check——删自己那枚去重条目与"旧数据不写缓存"（`.then` 的 epoch 判据）是两件独立的事，identity check 已足以防误删失效后新建的同 key 在途项。选 B（最小、单源）。
- **四维度同类横查**：
  - ① 同一判据：全前端 epoch 判据只 4 处——apiCache.ts（`sessionEpoch`）、dict.ts（`store.epoch`，pending key 自带 `:${epoch}:${type}` 且 `.finally` 无条件删自己那枚，是正确写法、非同族）、两个视图的重建 key（`selectEpoch`/`modeEpoch`，与 pending 无关）。无同族漏网。
  - ② 同一入口：三个失效入口本轮未改逻辑；调用方 config.ts/menu.ts/user.ts/store.user 逐点核对，无需连带。
  - ③ 渲染分支：无（缓存消费者为派生读）。
  - ④ 共享工具：`cachedApi` 调用方 3 处 + 测试全覆盖，改的是内部 `.finally`、签名不变，b253 会话边界测试原样通过。
- **验证**：apiCache.test.ts 23/23（新增 1 例）；变异实证：退化回 epoch 条件 ⇒ 新用例红（`OLD_DEPT` vs `NEW_DEPT`），恢复绿。

### F2（P2）useCrudTable 互斥锁与判活票不同源（前端）

- **根因**：`handleAdd`（b185）学会 `detailGuard.invalidate()` 作废在飞详情 GET，却漏掉与它配对的同步互斥锁 `updateBusy`——后者只在那个已作废、但仍要等 `CONTROL_REQUEST_TIMEOUT=30s` 才 settle 的 Promise `.finally` 里释放。用户在慢网下点「修改」→「新增」→ 立刻点另一行「修改」，第二次被 `if (updateBusy) return` 静默吞掉，只能等超时或刷新。更深一层：旧 GET settle 时无条件 `finally` 释放还会误清新请求的锁。现有 b185 测试在第④步前先 resolve 了 d，恰好掩盖了这个窗口。
- **修法（更优方案判定）**：候选 A 再加第三个补丁标志（agent 建议的 `detailInFlight`）——否决（与其自身"单源化"建议矛盾，三标志同步更易漂移）。候选 B 提取 `invalidateDetail()` 局部函数，把"作废票 + 释放锁"作为**唯一收口点**：`detailGuard.invalidate()` 与 `updateBusy=false` 同处执行；handleAdd 与 handleUpdate 开头都调它；handleUpdate 随后才置新锁、开新票；`.finally` 改为 `if (detailGuard.isCurrent(ticket)) updateBusy=false`（createLatestGuard 第三条义务：finally 也要判票）。选 B——票与锁结构上无法再分家。
- **四维度同类横查**：
  - ① 同一判据：`updateBusy` 全仓唯一（useCrudTable 内），4 处出现已全改；`detailGuard.invalidate()` 的两个调用点（handleAdd/handleUpdate）全部改走 `invalidateDetail()`。
  - ② 同一入口：修改有行内与工具栏两个入口，都汇聚 `handleUpdate`，统一收口。
  - ③ 同一渲染分支：另有 `submitBusy`/`deleteBusy`/`importBusy` 三个布尔闸，逐一回码——它们只在自己的 Promise `.finally` 释放、**无第三方 invalidate 作废入口**，非同族，无需连带。`useCrudTable.stubApi.guard.test.ts` 无 updateBusy 断言，无需改。
  - ④ 共享工具：`createLatestGuard` 未改（只消费它的 `isCurrent`），14 个调用方零级联。
- **验证**：useCrudTable.test.ts 91/91（新增 2 例：在途点新增后立刻再修改、作废的旧 GET settle 不得误清新锁）；两例分别变异实证（退化收口/退化 finally 判票各红一条）；vue-tsc 0、eslint 0、prettier 0。

### G1（P2）n_claim 引用排除固定窗假红（门禁）

- **根因**：`find_open_claims` 用两个固定字符窗判"引用式出现"——`QUOTED_RES` 认标记紧邻引号 ±2 字符、`BACKTICK_RES` 认距反引号 ±20 字符，都不是"标记是否落在配对引号内"的结构判定。订正表抄一句稍长的引用 `“其中某项未开工，已收口”，此处仅引用 N-1`（标记离引号 >2 且是中文引号非反引号）⇒ 两窗都判不出 ⇒ 假红，逼人改台账洗绿。
- **合成复现**：`find_open_claims('订正表原文：“其中某项未开工，已收口”，此处仅引用 N-1')` 旧实现返回 `[(1,{1})]`（应 `[]`）；短引用对照正确排除。
- **修法（更优方案判定）**：候选 A 把 ±20 放大（换个窗照样漏）；候选 B **结构定位**：新增 `_quoted_spans()` 按行扫出所有配对引号/反引号区间（反引/英文引同字符按序配对、中文引按最近同类闭引号配对），`_in_quoted_span()` 判标记起点是否落在区间内。选 B——位置无关、配对结构保证，与 b241/b242/b245/b250 固定窗收敛同方向。
- **四维度同类横查**：① 引用排除窗判据全仓仅此一处（QUOTED_RES/BACKTICK_RES 定义唯一）；② `find_open_claims` 唯一消费方是 `scan`，无其它调用；③ 无 UI；④ `QUOTE_OPEN/CLOSE` 常量被新函数复用作配对源，未改常量。无连带。
- **验证**：selftest 21 条双向（新增 S12d 长引号假红回归 + S12e 引号外真声明负控）、真树 192 份台账 1 处真声明不变；变异实证：退化回固定窗 ⇒ S12d 红。

### G2（P2）config_structure 两处固定窗（门禁）

- **G2-a md-title 前 12 行窗假绿**：`top = text.split("\n")[:12]` 只在头 12 个非空行找批次号/日期。合成：正文第 14 行写 `# 批次 71 台账 2026-10-17` ⇒ `findings=[]`（假绿），同句放首行则报。判据注释自述针对"MFT 通道把别的文件装到这个路径"（helm 三条先例），标题因前言/长头落到第 13 行后即失守。
  - **修法**：结构边界——取**文档头区**（第一个 `## ` 二级标题之前）内的**标题形态行**（`#{1,4} ` 开头），批次号前加行首/空白锚定（避免 `### 4.3 …一批 12 把` 被采成 12），保留 b217 的 CJK 边界与"日期唯一才报"过滤。真树 192 份复验零误报。
- **G2-b `.rs text[:4000]` 窗假红**：合成 21KB 合法 `//!` 模块文档后才出现 `pub fn real_item()` ⇒ 假红"找不到 Rust 顶层项"；反过来注释里写 `fn` 的文件假绿。
  - **修法**：委托 `lib.rust_lex.rust_mask_noise` 抹掉全部注释/字符串后对**全文**判断（与 prod_face/doc_num_guard/pgscan 同一单源，本处是最后一个未接的脚本）。位置无关，注释不再冒充顶层项。
- **四维度同类横查**：① 两处固定窗判据各唯一，无副本；② `audit_file` 无其它调用形态变化；③ 无 UI；④ 新增 `rust_lex` import 是**新增单源消费者**，不改单源本身，其余消费者无级联。
- **验证**：selftest 10 类损坏全抓（新增长文档标题假绿正控 + 纯注释真损坏正控 + 2 条干净对照）、真树门禁 0 FINDING；变异实证：退化两判据 ⇒ selftest 同时红（假绿正控 + 假红对照）。

### D1（P2）Helm 默认 RWO PVC × 多副本矛盾（部署，连续挂账 4 轮落地）

- **根因**：`values.yaml` 默认 `replicaCount: 2` + `autoscaling.enabled: true/minReplicas: 2`，而 uploads/backups 是 RWO PVC、所有副本挂同一 claimName（非 per-pod / 非 StatefulSet）。多节点集群第 2 副本被调度到别的节点 ⇒ PVC attach 失败永久 Pending，开箱即坏。`helm_render_matrix` 只验渲染+YAML 解析，对该资源语义矛盾恒绿。
- **更优方案判定**：候选 A 默认值收敛为单副本（牺牲开箱高可用）；候选 B 默认 RWX（依赖集群有 NFS/CephFS，普通集群没有）；候选 C 默认 S3 档（引入外部依赖，违背零依赖部署定位）。选 A + 结构门禁：默认单副本（**默认可用/默认安全**），多副本能力全保留（显式开，须同时切 RWX/S3 + cluster_mode=leader + rate_limit=redis），并新增门禁防止未来默认值再自相矛盾。符合项目"能力全备、默认安全"定位。
- **落地**：① `values.yaml`：`replicaCount: 1`、`autoscaling.enabled: false`/`minReplicas: 1`，注释写明多副本三前置；② `helm_values_audit.py` 新增第 5 类判据 `storage_semantics_audit()`——从 replicaCount/HPA 派生**生效副本数**（与 deployment.yaml 模板公式逐字一致：HPA 开时取 `max(minReplicas, replicaCount)`），遍历所有启用的持久化卷，凡 accessModes 仅含 ReadWriteOnce 即报；不依赖 Docker（区别于 UNRUN 的 helmmatrix），读不到按不可判定打绿（推理判据，假红比放过更伤）；③ 文档：`deploy/helm/stepby/README.md` 第 5 条、`deploy/README.md` M-8 段同步更新口径。
- **四维度同类横查**：① 生效副本数判据与 deployment.yaml 渲染公式同源、无第二判据；② 三个持久化卷（uploads/backups/data）全遍历，无遗漏；③ 无 UI；④ `helm_render_matrix` 职责（渲染形态）与新判据（存储语义）分离，无级联；`helm_values_audit` 的 U/D/E/V 四判据签名未动，只在 main 新增第 5 类独立调用。
- **验证**：selftest RWO 判据 5 组（正控 + 单副本/RWX/关卷/HPA 绕过四负控）；真树注入 `replicaCount: 2` ⇒ 门禁红并精确点名两个 RWO 卷，还原即绿；默认配置 gate 绿。

## 4 挂账与证伪

- 门禁路报的 config_structure `md-title` 全文标题方案：主审先验证发现 `### 4.3 …一批 12 把` 会被误采（真树 2 份误报），改为"头区 + 标题形态 + 行首锚定"结构判据，192 份零误报后才落地。
- 部署路另两项挂账维持：`scheduler.cluster_mode` env 注入缺口、`RUST_LOG` env-only——本轮未改，理由：两者是"能力缺失/配置策略"而非运行时缺陷，Helm 已注入 RUST_LOG（logger 用 `try_from_default_env` 读，实际可用）；cluster_mode 需改后端 `apply_env_overrides` + schema + 文档，但无当前受害者（单实例默认下 auto 即现状），按 b238 判例不塞入变化面轮（精确方案留待专门的能力轮）。
- 长期挂账维持：SSO consent ticket DEL 失败仅 WARN、MySQL 恢复无事务、Pagination 双请求、password 策略、AK 签名不含 query、配置 clamp、cancel-after-commit 窗口、status 值域全仓约定、getJSON 形状未校验、i18n 静态语言包。

## 5 验证汇总（变化面轮）

| 项 | 命令 | 结果 |
|---|---|---|
| 变化面门禁 | `run-gates.py --only cfgstruct --only nclaim --only helmvalues` | 6/6 PASS（含 3 把 synth） |
| 文档守卫 | `run-gates.py --only heading/docnum/mdtable/nclaim/linkaudit/eolcheck/docdelta` | 13/13 PASS |
| 前端全量 vitest | `npx vitest run` | 321 文件 / **2991/2991 PASS** |
| 前端针对性 | `vitest useCrudTable + apiCache` | 114/114 PASS |
| 前端静态 | `vue-tsc --noEmit` / `eslint` / `prettier --check` | 全 0 |
| 后端静态 | `cargo fmt --all --check` / `cargo clippy --workspace --all-targets -D warnings` | 全 0 |
| 变异实证 | F1/F2/G1/G2/D1 各退化回旧判据 | 对应新用例/门禁全红，非虚锁 |

- 全量断面仍 b257（第 30 轮）：全量 libtest 2478/0/1、全量门禁 108/0/6 UNRUN。本轮 5 项改动无后端 `.rs` 变更，clippy/fmt 已复验；前端只跑变化面 + 全量 vitest（前端全量 2 分钟可执行，已跑），libtest 按约定不重跑。
- 悬挂审计：起点 18 枚全在基线、无新增；提交后复验。

## 6 终态

- 终态哈希：stepby-vue `398d859`（F1+F2 两项前端修复）、stepby-axum `8a97b7b`（本轮无改动）、根仓 `31424ec`（G1/G2/D1 + 台账/CHANGELOG/gitlink → vue 398d859）。
- 悬挂审计：vue husky 生成 1 枚 WIP `8750f2f`（tree=`b5ec77e0` 与 HEAD 398d859 逐字符相同、diff 空 ⇒ 钩子未改一字），双父包装归档 `e9d417c`（父=914fabb+8750f2f）、写 disposition 证据、`--update-baseline` 登记；复验 18 枚全在基线、无新增。
- 三仓 tracked 干净、gitlink 逐字符一致（根仓 stepby-vue 指向 398d859）。
- 验证终态：变化面门禁 6/6、文档守卫（含提交后复验）13/13、前端全量 vitest 2991/2991、针对性 114/114、vue-tsc/eslint/prettier/cargo-fmt/clippy 全 0；5 项修复各有退化即红的变异实证。
