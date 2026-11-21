# 质量优化台账 b237（2026-11-21）

## 1 起点与基线

- 起点：根仓 `fdc21d5` / stepby-axum `e729967` / stepby-vue `5b0ed41`，三仓 tracked 干净，无跨会话半成品。
- 本轮性质：**第十轮完整全量测试（按"每十轮一次全量"纪律）+ 三路深审 + 主审独立扫描 + 全量暴露的失败与预先问题修复**。刻意避开 b236 的 docgate/useEchartsWidget/prod_face/md_fence。
- 悬挂提交：起点与终点审计均 17 枚历史归档（refs/archive 覆盖 161 枚），无新增。
- 全量断面：上一全量 b226（2026-11-20）；b228–b236 为 9 个变化面轮，本轮 b237 执行完整全量。

## 2 全量测试发现（本轮核心）

### 2.1 全量 vitest：4 个失败（变化面轮未覆盖的跨批漂移）

首次全量 `npx vitest run`：2944/2948 通过，**4 失败**，逐条回码判定：

- **V1（真缺陷，P2）** `busyGateOrder.guard.test.ts` → `system/dataRule/index.vue::submitRule`：
  b234 插入 `await validateForm` 时把 `saving.value=true` 占闸推到 await 之后，两次快速点击各通过校验、各发一次 POST（同一规则落两份）。守卫判据正确（同族 `flow/tenant/tenantNav` 早已先占闸）。**修**：占闸+防重入移到函数体首句，校验/请求在闸内，校验失败 try 内 return 由 finally 释放。
- **V2/V3（守卫假红，P2）** `i18nSetupMessage.guard.test.ts` + `i18nFactoryTranslation.guard.test.ts`（共享 `stripExecutableBodies` 单源）→ `user/profile/userInfo.vue`：
  b232 的 `message: () => t('lengthRange', { field: t('nickName') })` 是惰性函数（切语言重算），守卫只抹 `=>{}` / `()=>(...)` 两种执行体，漏了"**无参数箭头 + 直接函数调用**" `() => t(...)`（含换行），把参数对象里的 `field: t()` 误判为 setup 期冻结。**修**：`stripExecutableBodies` 加 `blankArrowCallBodies`（仅 `()` 空参数箭头 + IDENT(，不碰带参数箭头 `(key)=>t(key)` 那种冻结坏形状）。
- **V4（守卫假红，P3）** `addEdgeReset.guard.test.ts` → `flow/designer/index.vue`：
  b196 守卫写死 `newEdgeFrom.value`/`newEdgeTo.value` 两个独立 ref；后续重构成 reactive `newEdgeForm.from/.to`（同一 clearNewEdge 回调，功能等价），守卫正则没跟上导致真树恒红。守卫注释自称"判接线而非具体实现"却违背自身原则。**修**：从 `onClosed: NAME` 取回调名、定位其函数体，断言体内**同时**给 from/to 赋空串——换载体不误报，删任一端点仍转红。

### 2.2 全量 libtest：406 失败 = 环境缺位（非代码缺陷）

`cargo test --workspace --lib`：2041 通过 / 406 失败 / 1 ignored。逐个抽样（如 `write_guards::test_pat_create...`）确认：全部是 `integration_tests::*` 连接本机 `127.0.0.1:6379` Redis 超时（重试 3 次×5s），本机无 redis-server、6379 关闭。与 b226/b235 台账环境说明一致，**环境缺位非代码缺陷**，不盲目改代码；2041 个不依赖 Redis 的测试（含全部 service/repository 单测）全绿。

### 2.3 主审自发现（P1）：多文件/多图上传遮罩残留卡死

回码发现 `FileUpload`/`ImageUpload` 默认 `limit=5 / multiple=true`，before-upload **每文件**各压一层 `modal.loading()`（`lock:true`），收敛只 close 一次 ⇒ 一次选 3 文件残留 2 层全屏遮罩、页面卡死。`system/file/index.vue` 早在 b118 用"引用计数单遮罩"修过同类（注释明确写"若每个都 modal.loading 会 LIFO 错关"），两个组件漏横查——"修一处不是修一类"。

### 2.4 全量门禁：4 个 FAIL（2 回归 + 2 预先存在）

全量门禁（112 把）PASS 99 / FAIL 4 / UNRUN 9，4 个 FAIL 逐条修复：

- **R1/R2（我 b236 引入的回归，P1）** `pcdisc` + `pcdsynth`：b236 给 `md_fence.py` 加中文 BOM 注释后，该文件变成"含非 ASCII 的脚本"，触发 `py_console_discipline`（含中文的判据脚本必须设 stdio UTF-8，否则 GBK 控制台打印中文 FATAL 会崩）。变化面轮没覆盖这两把门禁故漏检。**修**：`md_fence.py` 入口加 `sys.stdout/stderr.reconfigure(encoding='utf-8', errors='replace')`，与 `config_structure_audit.py` 等同族脚本一致。
- **R3（预先存在，P2）** `cfgstruct`：`_b228_changed_gates.json`（b228 门禁日志，实为文本非 JSON，gitignored 临时产物）被 `config_structure_audit` 的 json-shape 规则当 JSON 校验而失败。b228 遗留垃圾，变化面轮从未扫到。**修**：删除该文件 + 同族 4 个 `_b215/_b216_*dangling*.json` 临时产物（均 gitignored、无脚本依赖）。
- **R4（预先存在，P2）** `recover`：`stepby-vue/scripts/run-gates.py` 未定性——b231 在 `scripts/run-gates.py` 注释/selftest 里写这个**按设计不存在的反例路径**（验证"跨仓同名登记不得假覆盖"），recover 文本扫描当真悬挂。b231–b236 只跑变化面未覆盖 recover，全量首曝。**修**：在 `recovery_gap_allow.json` 登记为"判据反例路径（按设计不存在）"，与 `scripts/definitely_not_a_real_gate.py` 同族；不补空文件（补了等于把反例变恒绿）。

UNRUN 9 把为环境缺位（libtest Redis 缺位、actgate/perfthrottle/backendlog/operlog/endpcov/clickfail/helmmatrix/nginx 需服务或环境），非代码缺陷。

## 3 逐项落地与四维度横查

> 每项落地即四维度横查；4 项全有变异实证（旧形态精确转红、还原绿）。

### V1 dataRule 占闸（P2）

- **落地**：`submitRule` 首句 `if (saving.value) return; saving.value = true; try { validate → request } finally { saving=false }`。
- **横查**：① busyGate 守卫覆盖全 src 204 .vue / 81 占闸点，违规 0、活性探针 81/81；② 同入口 submitRule 唯一；③ 无渲染分支；④ 范式与 flow/tenant/tenantNav 一致，无新共享工具。

### V2/V3 i18n 抹白单源（P2）

- **落地**：`stripExecutableBodies` 新增 `blankArrowCallBodies`（空参数箭头 + 直接调用体），加 2 条好形状合成夹具；两把守卫共用单源同时转绿。
- **横查**：① 抹白判据全仓唯一单源，2 调用方（i18nSetupMessage/i18nFactoryTranslation）全验 18/18；② 入口 scanFrozenSetupMessages/scanFrozenFactoryCalls 各自唯一；③ 无渲染分支；④ 共享函数改动后两调用方 + 全量 vitest 全跑。**踩坑**：第一版正则写成 `=>\s*IDENT\(`（不限定空参数），把 i18nFactoryTranslation 要抓的冻结坏形状 `(key)=>t(key)` 误抹 ⇒ 那把守卫的合成坏形状/刀口活性转红；改为必须 `()` 空参数后修正。

### V4 addEdgeReset 守卫（P3）

- **落地**：守卫改为取 `onClosed` 回调名 → 定位函数体 → 断言体内同时复位 from/to（载体无关）。
- **横查**：① onClosed 复位判据全仓唯一守卫；② 入口 clearNewEdge 唯一；③ 该对话框唯一渲染分支；④ 无共享工具改动。

### P1 多文件遮罩（P1）

- **落地**：FileUpload/ImageUpload 各引入 `beginUploadMask`（`number.value++ === 0` 才开）/`endUploadMask`（归零才关），失败路径（分片 catch / onError / 业务码失败）全改走 endUploadMask，删除裸 `modal.closeLoading`；新增 `FileUpload/multiFileMask.test.ts`（真实 modal mock，3 文件/混合失败各开1关1）+ `components/multiFileMask.guard.test.ts`（静态钉两个组件副本都守范式）。
- **横查**：① `modal.loading` 全 src 5 调用方——3 个上传场景（两组件+file/index.vue）全用引用计数，另 2 个（Settings 保存/重置、CacheOverview）是单动作各自配对，不同族；② 数个组件入口各自；③ 无渲染分支；④ 无新共享模块，两组件独立同构实现，守卫逐副本钉住。

## 4 验证（第十轮完整全量）

| 项 | 命令 | 结果 |
| --- | --- | --- |
| 全量 vitest（修复后） | `npx vitest run` | **315 文件 / 2952 测试全 PASS**（3 次全量：首轮 4 FAIL → 修复后 2948 全绿 → 加上传测试 2952 全绿） |
| 全量 libtest | `cargo test -j4 --workspace --lib` | 2041 PASS / 406 FAIL（**全 Redis 环境缺位**）/ 1 ignored；不依赖 Redis 的测试全绿 |
| 前端类型 | `npx vue-tsc --noEmit` | EXIT 0 |
| 前端 lint | `npx eslint src --max-warnings 0` | EXIT 0 |
| 前端格式 | `npx prettier --check`（7 改动文件） | 全合规 |
| 门禁全集 | `python scripts/run-gates.py`（112 把） | 首轮 PASS99/FAIL4/UNRUN9 → 4 FAIL 修复后逐把复验 PASS（recover/pcdsynth/pcdisc/cfgstruct + 相关 synth 8/8） |
| 悬挂审计 | `python scripts/dangling_audit.py` | 17 枚历史归档，无新增 |

**变异实证（4 项全做）**：
- V1：去掉 dataRule 前置占闸 ⇒ busyGateOrder 转红（占闸晚于 await）。
- V2/V3：注释掉 `blankArrowCallBodies` ⇒ 两把 i18n 守卫真树腿转红（冻结文案）。
- V4：删 clearNewEdge 的 to 复位 ⇒ addEdgeReset 转红（"未复位终点 to"）。
- P1：FileUpload 退回每文件 loading ⇒ multiFileMask.test 转红（`got 3 times`）；ImageUpload 退回旧形态 ⇒ guard 逐副本转红（FileUpload 不受影响）。

## 5 终态回填

- **提交哈希**：stepby-vue `__VUE_HASH__` → 根仓 `__ROOT_HASH__`（台账 + TESTING + gitlink）→ 悬挂基线回填（本次收口提交）。axum 本轮无源码改动，HEAD 仍 `e729967`。
- **悬挂审计**：无新增不可达提交；17 枚历史归档维持不动，覆盖 161 枚。
- **全量裁决**：vitest 全绿；libtest 406 失败均为 Redis 环境缺位（非代码缺陷）；门禁全集见终态提交后复验。
- **未立项（证伪/挂账维持）**：三路深审中后端 5 项、前端 6 项、门禁候选（引用了不存在的 `load-test/smoke.sh` 与 smoke job，定位错误）全部证伪不立；b236 幂等 cancel-after-commit、Pagination 双请求等 14 项长期挂账理由仍成立、无新 victim。
