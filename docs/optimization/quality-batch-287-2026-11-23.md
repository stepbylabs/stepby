# 质量优化台账 b287（2026-11-23）

## 1 起点与基线

- 起点：根仓 `01e8ca0` / axum `efedb8f` / vue `758c4d6`（b286 已收口，三仓干净、gitlink 一致）。
- 本轮性质：**第 60 个质量轮（变化面轮，全量断面仍 b286 第 59 轮）+ 三路深审（后端事务批量 / 前端竞态清理 / 门禁 CI 载体）+ 主审独立回码**。
- 悬挂：22 枚全在基线，无新增。
- 深审报告收取：三路均限时 15 turns 并及时回读。后端路 2 候选（数值 PII fail-open 无受害者不立、导出字段口径分裂属用户选择设计证伪）；前端路 1 候选成立（favicon lost update）；门禁路 3 候选（P0 compose-config 恒红成立、P1 守卫盲区部分成立、P2 守卫无 CI 载体按 b261 判例不单列）。主审独立回码 6 方向（perm 键 / 公式注入 / WS 租户隔离 / 日志 PII / 调度并发 / 导出路径）全 0 发现。

## 2 复核方法（深审项一律回码坐实）

- 三路深审共 6 候选，逐条回码后 2 成立（1 前端 + 1 门禁 P0）、1 部分成立（守卫盲区，作为 P0 连带修复）、3 证伪/不立项。
- 深审幻觉再次实证：门禁路把 `path: root` 描述成"含斜杠的嵌套 checkout"，回码发现真实形态是"working-directory 指向 checkout 目录 + run 裸路径引用另一根部子仓"，据真实形态重写判据而非照抄描述。
- 所有立项均带变异实证：注入缺陷形态 → 守卫/测试转红并点名，还原转绿。

## 3 逐项落地与四维度横查

### F1（P2）useFaviconBadge 在途去重导致 lost update（红点数字停在旧值）

**缺陷**：`src/composables/useFaviconBadge.ts` 的 `refreshAggregatedBadge()` 用 `if (refreshPromise) return refreshPromise` 串行化，但 `maxCount` 由 `for (const inst of instanceCounts)` 在 `await loadOriginalFavicon()` **之前**同步算定。首次调用挂在 `Image.onload`（真异步窗口）期间，第二次 `updateBadge(12)` 只改了 `instanceTracker.count` 却被去重直接返回旧 promise，不重算 maxCount ⇒ 红点永久停在旧值（5），直到下一次调用才纠正。通知数快速变化（5→12）时用户看到过期红点。

**可运行复现**：基于现有 Image stub 改为延迟触发 onload，`void updateBadge(5); void updateBadge(12); triggerLoad(); await both` ⇒ `fillText` 画的是 `5` 而非 `12`。

**修法**（单一事实源 + 最小改动）：把 maxCount 聚合循环移到 `await loadOriginalFavicon()` 之后、`drawBadge()` 之前。在途期间写入的 instanceTracker.count 被纳入；不改变刷新串行化语义，不引入 trailing 调度复杂度。`maxCount<=0` 的 favicon 还原判断同步移到 await 后（逻辑等价：归零还原不受图片加载失败影响，因为该判断在 `!baseData` 之前）。

**四维度横查**：
- ①同一判据："在途去重 + await 前快照"——全 composable 扫 `refreshPromise`/`if (xxxPromise) return`，仅此一处；`errorHub.ts`/`frontendErrorReporter.ts` 的 flushTimer 属 trailing flush，不同形态 ✓
- ②同一入口：`updateBadge` 是红点唯一入口，`resetBadge` 也走 `refreshAggregatedBadge`，同修复覆盖 ✓
- ③同一渲染分支：favicon 红点仅此一组件 ✓
- ④共享工具调用方：改的是 composable 内部函数，无外部依赖 ✓

**验证**：新增 lost update 回归测试（延迟 Image stub），18/18 PASS；变异实证——把聚合移回 await 前 → 该用例精确转红（1 failed / 17 passed），还原转绿。

### G1（P0）CI compose-config job 路径错位 → 恒红（预先存在的配置错误）

**缺陷**：`.github/workflows/ci.yml` 的 `compose-config` job 把根仓 checkout 到 `root/` 子目录（`path: root`），校验步骤设 `working-directory: root`，run 内以顶层裸路径 `stepby-axum/docker-compose{,.dev,.prod}.yml` 引用 compose 文件。但 axum 实际 checkout 在 `$GITHUB_WORKSPACE/stepby-axum`（与 root/ 平级），root/ 下的 `stepby-axum/` 只是根仓的空 gitlink（无 .gitmodules）⇒ 这 3 个文件在校验时不存在，`docker compose config --quiet` 恒 FATAL。其余 2 个 `deploy/...` 文件在 root/ 下存在。

**更优方案**（对比"把 axum checkout 改到 `root/stepby-axum`"）：让根仓 checkout 回到 `$GITHUB_WORKSPACE` 根（与其它 7 个 job 一致），并移除 `working-directory: root`。这样两个 checkout 回到同一层级，5 个文件路径全部解析到真实文件，守卫判据无需改动。实施此方案。

**验证**：YAML 解析 8 job 通过；compose-config 三个 step 均无 path / working-directory；真树 5 个 compose 文件存在；`ci_checkout_guard` 真树仍绿。

### G2（P0 连带）ci_checkout_guard.py 补 working-directory 层级错位判据（L4）

**缺陷**：b261 写的 `ci_checkout_guard.py` 只认 checkout path 存在性，看不见"working-directory 指向 checkout 目录 X、run 以顶层裸路径引用另一根部 checkout 子仓 repo"的层级错位——这正是 G1 逃逸的原因。

**修法**（L4 判据）：对每个 wd ∈ working-directory 集合，若 wd 本身是某 checkout path，且存在另一 repo ∈ checkout_paths 且 run 内出现裸 `repo/` 引用，则判红（该引用实际解析到 `wd/repo`，空 gitlink）。带合成正控：`bad_wd_alignment`（修复前形态须抓）/ `good_wd_alignment`（修复后须绿）。文档字符串同步补 L4 说明。

**验证**：selftest 合成双向 + 真树采集面 OK；真树绿；变异实证——把真树 compose-config 恢复成修复前形态（注入 `path: root` + `working-directory: root`）→ 守卫精确点名 `compose-config` 并说明"解析到 root/stepby-axum（空 gitlink）"。run-gates 两把门禁 `cicheckoutsynth` / `cicheckout` 均 PASS。

**四维度横查（G1/G2 合并）**：
- ①同一判据：全仓 CI 检查"checkout 完整性"仅 `ci_checkout_guard.py` 一处；security.yml/fuzz.yml 的 checkout 均正确（path 与 working-directory 对齐），L4 判据对其合成形态不误报 ✓
- ②同一入口：`.github/workflows/` 三份 workflow，`ci.yml` 的 8 个 job 逐一核对 working-directory（L4 只命中修复前 compose-config），security/fuzz 的 checkout 已正确 ✓
- ③同一渲染分支：CI 路径解析无渲染分支概念，N/A ✓
- ④共享工具调用方：守卫脚本改动经 run-gates 两把门禁（synth + 本体）+ selftest + 真树四路验证，全绿 ✓

## 4 证伪与不立项

| 候选 | 来源 | 判定 | 理由 |
|---|---|---|---|
| 数值型 PII 脱敏 fail-open | 后端深审 | 不立项 | 本系统 phone/email DTO 全为 String，无数值受害者；防御性改进按 b238/b243 判例不立 |
| 导出字段口径分裂（15 条全量 vs oper_log 等 3 条可选字段） | 后端深审 | 证伪 | 前端有 ExportDialog 统一组件，用户可在 UI 选字段（4 个视图传 fields:），符合 AGENTS"用户自己选择"设计，非缺陷 |
| checkPermi 键与后端种子漂移 | 主审独立回码 | 0 发现 | 前端 135 键 vs 后端 281 键，FE_ONLY 6 个均在 migration/ 种子定义或有注释说明，非假入口 |
| 导出 Excel/CSV 公式注入 | 主审独立回码 | 0 发现 | CSV 走 neutralize_formula 前缀中和、xlsx 走字符串单元格 + 运行时 Data::String 断言锁 |
| WS 推送跨租户泄漏 | 主审独立回码 | 0 发现 | 全局 broadcast 零调用守卫，仅 broadcast_to_tenant/broadcast_to_user 单源 |
| 日志 PII（phone/idcard/token 明文） | 主审独立回码 | 0 发现 | 无裸值进日志，仅错误信息文本 |
| 定时任务并发/错过补偿 | 主审独立回码 | 0 发现 | per-job 锁 + executing_jobs 跳重叠 + TTL 续期，misfire_policy/concurrent 三态齐全 |
| 守卫无 CI 载体（ci_checkout_guard 仅本地手动跑） | 门禁深审 P2 | 不单列 | 根仓尚无 remote、CI 从未执行；按 b261 判例"写了没载体"已由 run-gates 本体门禁承接，不重复立项 |

## 5 验证汇总

| 项 | 命令 | 结果 |
|---|---|---|
| 前端 lost update 测试 | `vitest run useFaviconBadge.test.ts` | 18/18 PASS |
| favicon 变异实证 | 聚合移回 await 前 | 精确转红（1 failed），还原绿 |
| 前端类型/lint/格式 | vue-tsc / eslint / prettier | 0 / 0 / 全合规 |
| CI YAML 解析 | `yaml.safe_load` + job/step 结构 | 8 job，compose-config 3 step 无错位 |
| CI 守卫 selftest/真树 | `ci_checkout_guard.py --selftest` + 本体 | OK + 真树 0 findings |
| CI 守卫 L4 变异 | 真树注入修复前 compose-config | 精确点名 compose-config（可运行复现） |
| run-gates 接线 | `--only cicheckoutsynth` / `--only cicheckout` | 1/1 + 2/2 PASS |
| 文档守卫 | heading / md_table / dup / n_claim / entry_glue / baseline | 全过（295 md，无悬空/重号/粘连，baseline ✅） |

## 6 终态回填

- **提交哈希**：stepby-vue `931e99a` → 根仓 `4064144`（ci.yml + ci_checkout_guard.py + 台账 + gitlink）→ 悬挂归档回填。axum 本轮零改动（`efedb8f`）。
- **lint-staged WIP**：vue 提交生成 `5c940c1`，树哈希尺比对 HEAD `931e99a` 整树（`4bfa7a6`，diff 零输出）归档 `fea8ab9`（覆盖 185→186 枚），悬挂审计最终 22 枚 red=[]、无新增。
- **变化面验证**：vitest 18/18（含 lost update 回归）、vue-tsc/eslint/prettier 真实执行全 0、run-gates 两把 1/1 + 2/2、文档守卫 6 把（295 md）全过。
- **未跑全量**：按约定变化面轮，全量断面仍 b286（第 59 轮），下一十轮全量另行安排。
