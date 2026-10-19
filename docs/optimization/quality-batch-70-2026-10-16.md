# 批七十 —— 质量提升批：rustdoc 纪律门禁 + 文件页双轨漂移修复 + 全仓死代码清理（b69 续）

> 日期：2026-10-16　范围：`stepby-axum`（rustdoc/CI/bench 注释）/ `stepby-vue`（文件页接线、e2e F141/F142、死代码清理）/ 根仓文档
> 主题：深入分析全部质量提升项并逐项真实执行——每项修复同步处理影响面，全部门禁 + 全量 e2e 实证后收口。
> **终态修订**：首轮推送后 vue CI 生产构建红（死代码扫描漏 `.js` 文件误删 generator 依赖），已定位修复并二次核验，见 §3.7；下述数字均为修订后终值。

---

## 一、执行口径（对应用户要求）

1. **深入分析所有项是否有更好方案**：先扫描后判定，不盲改（§二）；
2. **每项执行后一并修复有影响的地方**：如删 api 函数后同步清 import/注释/测试（§三）；
3. **保证每个业务流程和链路都能跑通**：所有修复过真实门禁 + 全量 e2e（§五/§六）；
4. **真实的实现，不允许占位/TODO/假功能/mock**：本批零新增占位；删除的均是**已实证零引用**代码；
5. **合适的任务并行、耗时任务后台 + 前台监控**：axum 四门禁后台跑（前台等结果）；e2e 全量后台跑 +
   前台阻塞监控，遇错分析修复再续；
6. **全部完成后核查落地 + 更新优化测试脚本和所有文档**：§七落地核查清单 + §八文档更新矩阵；
7. **预先存在的问题一并优化修复**：文件页双轨漂移与 multipart boundary 隐患属"预先存在"（§三.3）；
8. **悬挂提交分析**：§九（结论：无悬挂）；
9. **修复错误和警告后 git**：§十。

## 二、R1 候选项深挖与更优方案判定

| # | 候选项 | 分析结论 | 更优方案判定 |
|---|---|---|---|
| 1 | rustdoc intra-doc 链接警告 107 条 | `[beginTime]`（serde 别名）、`[a-z0-9_]`（正则片段）、`KEYS[1]`、`<Reader>`（泛型被当未闭合 HTML）、公有文档链私有项（error）——**全部是误判，非真链接** | 反引号代码 Span 化 / 全路径链接，**保留文档信息量**（优于删链接）；CI 加 `-D warnings` 门禁防回归 |
| 2 | `cargo bench` 调用方式 | 裸 `cargo bench`/`--benches` 会把 criterion 参数透传给 lib 单测目标 → "Unrecognized option" 必败 | Cargo.toml 注释订正为 `--bench hot_paths`（实证 EXIT=0），记录陷阱原因 |
| 3 | 文件页双轨漂移 | `views/system/file/index.vue` 自带本地接口 + 裸 `request`，与 `api/system/file.ts` 并存；手动设 `Content-Type: multipart/form-data`（无 boundary）——浏览器不补 boundary，**后端解析失败的潜在 bug** | 页面全量接线到类型化 api 层；上传改 `uploadFile(formData)` 直传（去掉手动头，boundary 回归锁）；新增 `downloadFileBlob` 补下载能力 |
| 4 | e2e 覆盖缺口 | 文件页无任何 UI 全链用例；redirect 防护（开放重定向）无用例 | 新增 F141/F142（§三.4） |
| 5 | 死代码 | 10 个零引用 api 函数 + utils/composables 17 项死导出（仅自有测试引用或零引用） | 删除导出 + 同步删对应用例 + 清理 import/注释（§三.5） |
| 6 | `api/upload.ts` 疑点 | 疑"3 个 helper 死代码"——核查**反转**：`initChunk`/`uploadChunkPart`/`getChunkSession`/`completeChunk`/`abortChunk`/`calcParts`/`calcMissing`/`sliceParts`/`CHUNK_*`/`RESUME_ROUNDS` 均为 `uploadFileChunked`（FileUpload 生产在用）的**内部依赖**，导出仅为测试可见 | **全部保留**——"外部零引用"≠死代码，内部依赖链必须一起看 |
| 7 | 误删回收（CI 红后新增） | `makeMap`/`titleCase` 被误判死代码删除——`src/utils/generator/*.js`（代码生成器）消费它们，但首轮扫描只覆盖 ts/vue/mjs，漏 `.js` | 恢复 + 补回归测试 + 固化扫描口径与本地构建门禁（§3.7） |

## 三、执行明细

### 3.1 rustdoc intra-doc 链接纪律治理（axum，62 个 src 文件）

- 107 条警告 → **0**（`RUSTDOCFLAGS="-D warnings" cargo doc --no-deps --document-private-items` EXIT=0 实证）；
- 修法分类：serde 别名/正则片段/数组下标（`KEYS[1]`）→ 反引号代码 Span；`Option<NaiveDateTime>` 等泛型 → 反引号；`[Self::finalize_login]` 等公有链私有项 → 代码 Span 或全路径；`<Reader>` → 反引号消歧；
- 首轮 sed 误伤 4 行（在既有单一代码 Span 内插反引号致断链）→ 批次 3 精确修复为完整单 Span；
- 零代码行改动（62 文件 ±105 行均为注释）。

### 3.2 CI Doc 门禁（axum `.github/workflows/ci.yml`）

```yaml
- name: Doc check (deny rustdoc warnings)
  run: RUSTDOCFLAGS="-D warnings" cargo doc --no-deps --document-private-items
```

Clippy 之后新增——intra-doc 链接纪律从此有机器门禁，防回归。

### 3.3 文件页双轨漂移修复 + multipart boundary 潜在 bug 修复（vue）

- `api/system/file.ts`：新增 `downloadFileBlob(fileName)`（`/common/download` 代理 + `responseType: 'blob'`）；
- `views/system/file/index.vue`：删本地接口定义与裸 `request` import，`listApi`/`handleUpload`/`handleDelete`/批量删除/PDF 预览全量接线到 `listFiles`/`uploadFile`/`deleteFile`/`downloadFileBlob`；`handleUpload` 改 `await uploadFile(formData)`——**去掉手动 `Content-Type`**，浏览器自动生成带 boundary 的头（手动设无 boundary 头时浏览器不补，后端解析失败）；
- 新增 `src/api/system/file.test.ts`（9 例全绿）：api 契约 4 + 页面接线守卫 5（禁裸 request / 禁 `headers:` 赋值 / 类型单一事实源 / uploadFile 直传 / allSettled deleteFile）；
- 影响面同步：`fa-vue-infra.md` 记载的 P2（user.ts importUserData 手动 header）随死代码删除**根因消除**（§3.5）。

### 3.4 e2e 缺口补齐（vue `tests/e2e/main.mjs`，+F141/F142）

- **F141 文件页 UI 全链**（5 断言）：② 工具栏/上传入口（fileInput `.count()>0` 判存在——EP 隐藏 input 按设计）③ 表格 ④ UI 上传落库（**上传前后首行对比**——后端 UUID 文件名 + contains 过滤 + 时间倒序，原名过滤断言必不稳）⑤ UI 删除 + API 复核；
- **F142 redirect 防护**（2 断言）：安全路径跳转 + `//evil.example.com` 开放重定向不外跳；
- 全量实证 5/5 + 2/2 绿（§六）；日志行 75→142 个功能，头部历史枚举补漂移说明。

### 3.5 死代码清理（vue，净删 25 个导出 + 2 个整文件；初版 27 项含 2 项误删，见 §3.6）

**判定标准**：全仓（src/tests/e2e，含 barrel/reexport）零生产引用，且非任何存活函数的内部依赖。
逐项 grep 复核后删除——**api 层 10 个函数**：

| 文件 | 删除 | 备注 |
|---|---|---|
| `api/system/backup.ts` | `getBackup` | |
| `api/monitor/frontendError.ts` | `getFrontendError` | |
| `api/system/task.ts` | `getTask` | |
| `api/tool/reportBoard.ts` | `getBoard` | |
| `api/system/config.ts` | `refreshConfigKey` | 同步清 `invalidateApiCache` import |
| `api/monitor/alert.ts` | `exportAlert` | 同步删 `download` import（唯一用户） |
| `api/system/auditChange.ts` | `getAuditChange` | 取代 `link-audit-2026-10-03` 的"登记保留"决定（该决定基于"防御价值"，本批以零消费实证删除）；同步清 `AjaxResult` import |
| `api/system/user.ts` | `importUserTemplate`/`importUserData`/`ImportUserResult` | importUserData 的 multipart 手动 header 隐患（fa-vue-infra P2）根除 |
| `api/system/webHook.ts` | `exportWebHook` | `download`/`WebHookQueryParams` 仍有其他用户，保留 |

**utils/composables 17 项 + 2 个整文件**：

| 文件 | 删除 |
|---|---|
| `utils/index.ts` | `makeMap`/`hasClass`/`addClass`/`removeClass`/`titleCase`（watermark.ts 内的 hasClass 是局部变量，非导入；**makeMap/titleCase 后经 CI 抓回恢复，见 §3.6**） |
| `utils/validate.ts` | `validURL`/`validLowerCase`/`validUpperCase`/`validAlphabets`/`validEmail`/`isString`/`isArray`（isArray 是 `Array.isArray` 薄包装） |
| `utils/errorCode.ts` | `getErrorMessage`（Proxy default export 仍在用：request.ts/download.ts） |
| `utils/navigation.ts` | `logoutAndGoLogin`（登出链走 user store + goLogin） |
| `utils/pdf.ts` | `printPage` |
| `utils/phone.ts` | `isPossiblePhoneByRegion`/`formatPhoneByRegion`（同步清 libphonenumber-js import） |
| `utils/fieldPerm.ts` | `filterColumnsByHidden`（isColumnVisible 是在用替代） |
| `utils/progress.ts` | `hasPendingProgress`（pending 态由 NProgress.done 副作用外显，测试改观测式断言） |
| `utils/apiCache.ts` | `refreshCachedApi`（invalidateApiCache/invalidateByPrefix/clearAllApiCache 是在用面） |
| `utils/stepby.ts` | `sprintf` |
| `composables/useGlobalHotkeys.ts` | `validateHotkey` |
| `composables/useFormDraft.ts` | **整文件**（useFormDraft + cleanupExpiredDrafts + FormDraftMeta，零消费） |
| `utils/websocket.ts` | `wsPlugin`（wsService 由 notification store init 接线，main.ts 从未 app.use） |
| `utils/sanitizeHtml.ts` | **整文件**（sanitizeForPrint，唯一导入方是自有测试） |

**同步影响面**：13 个测试文件更新（删 95 个对应用例：useFormDraft 13 + sanitizeHtml 9 + validate 39 + stepby 11 + phone 8 + index 4 + phone.error 2 + fieldPerm 3 + apiCache 3 + navigation 1 + useGlobalHotkeys 1 + websocket 1）；注释订正 3 处（errorCode Proxy 说明、apiCache 头部"clear/refresh"表述、main.mjs 头部功能数漂移）。
**终值修订**：`makeMap`/`titleCase` 两项经 CI 构建红后恢复（§3.6）——**净删除 25 个导出 + 2 个整文件**，恢复的 2 项补回归测试后 vitest 基线 1043 → **1047**。

### 3.6 CI 构建红 → 误删回收（vue CI 生产构建失败事故）

- **现象**：四远端推送后 GitHub vue CI 红——typecheck/lint/test 全过，**Build (production) 失败**：
  `[MISSING_EXPORT] "makeMap" is not exported by "src/utils/index.ts"`（render.js:2）、
  `"titleCase"`（js.js:1）。
- **根因**：死代码引用扫描的 `--include` 只覆盖 `*.ts/*.vue/*.mjs`，**漏 `src/utils/generator/*.js`**——
  代码生成器（`/tool/gen` 链路）消费这两个函数；而 `.js` 不在 vue-tsc 编译范围、eslint 也不覆盖该目录，
  所以本地三门禁全绿，只有生产构建（rolldown 真实打包）才会炸。
- **修复**：恢复两函数原实现（Vue2 式真值语义——未命中返 `undefined` 而非 `false`，generator 只在布尔上下文用）；
  titleCase 测试还原 + **makeMap 首补测试**（此前零覆盖亦是误判诱因之一）；本地补跑生产构建门禁
  （`NODE_OPTIONS="" sh node_modules/.bin/vite build` EXIT=0）。
- **固化**：① 死代码扫描口径改为**全扩展名**（`--include='*'`）再过滤目录，禁止再用白名单扩展名；
  ② 删除类批次的本地门禁清单追加"生产构建"——CI 的 build 步骤是最后防线但太贵（一轮 10 分钟+推送），
  本地先拦；③ 零覆盖率 + 零引用双假象要警惕：makeMap 正因"无测试+扫描盲区"双重隐身。

## 四、门禁结果（全量真实执行）

| 门禁 | 结果 |
|---|---|
| `cargo fmt --check`（axum） | **PASS**（0 diff） |
| `cargo clippy --all-targets -- -D warnings` | **PASS**（EXIT=0，23.35s） |
| `cargo test --lib` | **1372 passed / 0 failed / 0 ignored**（106.17s；b69 的 1 例环境性 flake 本轮未复现） |
| `RUSTDOCFLAGS="-D warnings" cargo doc` | **PASS**（0 警告，25.61s） |
| `vue-tsc --noEmit` | **0 错误** |
| `eslint .` | **0 error / 0 warning**（清理过程暴露的 2 个未用 import 警告已同步修复） |
| `vitest run` | **81 文件 / 1047 用例全绿**（终值；含误删回收后恢复的 4 例） |
| `vite build`（生产构建，CI 同款步骤本地化） | **EXIT=0**（8.6s；§3.6 事故后固化进本地门禁清单） |
| e2e 全量（main.mjs） | **142 features / 1211 断言 / 0 失败 / 0 pageerror**（29m27s，见 §六） |

## 五、循环轮记录（全量 e2e 单轮达标）

| 轮次 | 结果 | 判定与动作 |
|---|---|---|
| 轮 1（唯一轮） | **1211/1211 / 0 失败 / pageerror=0**，EXIT=0（29m27s）；可疑 Toast 3 条（验证码错误/SQL 模板校验/流程图校验——负路径预期）；consoleErrors 9 = networkErrors 9，一一对应全为负路径探针（403 register、401 unlock/login×2、400 channel/aiConfig/totp/dataset/channel-test）；hub 镜像 40 = 噪声 38 + 未分类 2（2 条均与 networkErrors 对账）；后端窗口零 ERROR/WARN | 一次达标：全绿 + 零未捕获异常 + 全部残留告警可分类；无待修缺陷 |

前置：重启后端计划任务（新进程 StartTime 核验 2:16:13）→ 探活 200 → 全量；期间零并行编译/测试。

## 六、落地核查清单（逐项实证）

- [x] rustdoc 107→0：`cargo doc` EXIT=0 + CI 步骤在 yml 中（grep 实证）；
- [x] 文件页接线：grep 实证 listFiles/uploadFile/deleteFile/downloadFileBlob 四 API 全接线、无裸 request/无手动 headers；
- [x] F141/F142：全量 5/5 + 2/2 绿（报告 JSON results 计数实证）；
- [x] 死代码：删除后 `eslint`/`vue-tsc`/`vitest` 全绿（无断链、无孤儿测试）；`.js` 盲区经 CI 构建红暴露后已恢复+补测+固化扫描口径（§3.6）；
- [x] 门禁九项全绿（§四，含生产构建本地化）；
- [x] 文档：TESTING.md/AGENTS.md/RUN-RECIPE §3.55/本台账（§八）。

## 七、文档更新矩阵

| 文档 | 更新 |
|---|---|
| `TESTING.md` | vitest 基线 82/1126→**81/1047**（§3.6 误删回收后订正）；覆盖率表改全 src 默认口径实测（67.50/61.14/53.46/68.55，b67 同口径 67.96/54.36/61.52/68.53）；e2e 基线 140/1204→**142/1211** + F141/F142 说明 |
| `AGENTS.md` | e2e 行 140→142 features（含 F141/F142 明细）；后端 lib tests 1371→**1372**；vitest 行 81/1047 + 新覆盖率；新增"后端文档门禁（cargo doc）"行 |
| `tests/e2e/RUN-RECIPE.md` | 追加 §3.55（F141/F142 判据 + 1211 基线 + 本批门禁） |
| `tests/e2e/main.mjs` | F141/F142 注册；日志行 75→142；头部枚举漂移说明 |
| 本台账 | `docs/optimization/quality-batch-70-2026-10-16.md` |

历史台账类文档（file-audit/link-audit/testing-deepening 等dated 快照）按惯例不改写；其与被删项的
取代关系记于本台账 §3.5（getAuditChange 登记保留决定、fa-vue-infra P2 header 隐患）。

## 八、方法论沉淀

1. **"外部零引用"≠死代码**：先查内部依赖链再定性——`api/upload.ts` 疑案 12 个"零外部引用"导出
   实为生产编排器 `uploadFileChunked` 的内部依赖，误删即断链。死代码判定 = 全仓零引用 **且**
   非存活函数内部依赖。
2. **删导出必须删干净三层**：定义 → 对应用例 → import/注释残留。本轮 `eslint` 抓出 2 个未用
   import（alert.ts 的 download、config.ts 的 invalidateApiCache），注释层还查出 3 处过期表述
   （errorCode Proxy、apiCache 头部、main.mjs 功能数）——静态门禁 + 定向 grep 双保险。
3. **隐藏 input 判存在不判可见**：EP el-upload 的 file input 按设计 `display:none`，
   e2e 断言必须 `.count()>0`；判可见是假失败（F141 首跑即踩）。
4. **后端 UUID 文件名的断言范式**：落库文件名被 UUID 化 + 列表 contains 过滤 + 时间倒序，
   "按原名过滤命中"必不稳——上传落库断言一律用"上传前后首行对比"。
5. **rustdoc 警告大多是链接误判不是链接**：serde 别名、正则片段、泛型尖括号都会被当作
   intra-doc 链接/HTML 标签——反引号化既消警又保信息，配 CI `-D warnings` 门禁固化纪律。
6. **覆盖率数字要连同口径一起记**：b67 的"子集口径 98.14"与默认命令口径（67.5）差 30 个百分点，
   不同 include 的数字混用会制造"覆盖率暴跌"错觉——本批起 TESTING.md 只记默认命令可复现口径。
7. **死代码扫描的扩展名盲区 = CI 构建红的固定配方**（本批唯一事故，§3.6）：`--include='*.ts,*.vue'`
   式白名单会漏 `.js`/`.mjs`/`.cjs`/`.jsx` 消费方——而 `.js` 不在 tsc 编译范围、eslint 也可能不覆盖，
   三门禁全绿照常红构建。**扫描必须全扩展名**（`--include='*'` 再过滤目录），且删除类批次必须把
   **生产构建**拉进本地门禁清单（CI 的 build 步骤是最后防线，但发现成本是一轮完整推送+等待）。
8. **"零引用 + 零覆盖"双假象最危险**：makeMap 既没测试又逢扫描盲区，双重隐身；反之
   `api/upload.ts` 的 12 个"零外部引用"导出全是被生产编排器消费的内部依赖——死代码判定必须
   同时回答"谁在编译期/运行期消费它"，grep 不到 ≠ 没人用。

## 九、环境事件实录

- **vue CI 生产构建红**（本批唯一事故，非环境性）：死代码扫描漏 `.js` 扩展名误删 generator 依赖的
  makeMap/titleCase → CI `[MISSING_EXPORT]` 构建失败；定位修复（§3.6）后二次推送核绿。
  定位关键：GitHub API 拉 job 日志（`/actions/jobs/{job_id}/logs`，注意是 job id 不是 run id），
  grep `##[error]` 与 `MISSING_EXPORT`。
- 其余无：axum 四门禁与 e2e 全量均一次通过，未遇 rustc ICE / 假失败 / 容器异常。

## 十、Git 收尾

- axum：rustdoc 治理 62 文件 + CI Doc check + bench 注释（1 commit，c95c6c0）；
- vue：e2e F141/F142（acb282e）、文件页接线 + file.test.ts（0395cd6）、死代码清理（2136767）、
  **误删回收修复（a014c56）**——main 分支用后续提交修复，不强推已推历史；
- 根仓：台账 + TESTING/AGENTS/RUN-RECIPE + gitlink（1 commit，403b9b8）；
- 推送四远端（origin/labs/github/gitee）× 2 仓；CI 双仓四路核绿 + fsck 终验（**回填**：axum c95c6c0
  CI + Security Scan 均 success；vue a014c56 CI success、Security Scan 完成——轮询至双仓
  completed 实证 `BOTH_DONE axum=CI completed success vue=CI completed success`；三仓 0 dirty，
  八个 remote ref 与本地 HEAD 全一致，fsck 干净）。

## 十一、遗留维度核查收口（维度 4/5/6）

前期分析批留下的三个"核查类"任务在本批末全部实证收口（非文档推断，均为当轮实跑）：

- **维度 4 文档一致性核对** ✅：本地全量 vitest 实跑 `Test Files 81 passed (81) / Tests 1047 passed (1047)`
  （14.74s）——与 TESTING.md 的 81/1047 完全一致；e2e 报告 JSON 实证 141 个唯一 feature 值 +
  1211 条断言级条目（F117 为设计内 SKIP 不产条目 → 142 features），与 TESTING.md 的 142/1211 一致；
  台账、TESTING.md、AGENTS.md、RUN-RECIPE 四处数字互相对账无漂移。
- **维度 5 类型/lint 隐患统计** ✅：`as any` 5 处（**生产代码 0**——3 处在测试文件、2 处是 settings.ts
  说明"已去除 as any"的注释）；`: any` 显式声明 3 处（global.d.ts 2 处 shim + ai/panel 模板 1 处）；
  `@ts-ignore` 0；`@ts-expect-error` 7 处（4 处测试注入 + 3 处第三方库类型缺失：html2pdf/js-beautify/
  Sortable，均带原因注释）；`eslint-disable` 15 处（.d.ts shim 3 文件 4 处、测试文件 3 处带理由、
  设计器 vue/no-mutating-props 7 处 + no-explicit-any 1 处——递归树/拖拽组件的既有约定模式）。
  结论：生产路径无裸 any，抑制指令全部带理由或限定在 shim/测试/设计器场景，无需整改。
- **维度 6 router/菜单种子一致性** ✅：`constantRoutes`/`extraConstantRoutes` 全部为隐藏系统路由
  （登录/错误页/锁屏/个人页），按设计不进 sys_menu；`dynamicRoutes` 6 条的 `activeMenu` 指向
  （/system/user=菜单100、/system/role=101、/system/dict=105、/monitor/job=110、/tool/gen=116）
  与权限键（system:user:edit=1002、system:role:edit=1009、tool:gen:edit=1056、monitor:health:list=133）
  在 init 种子与迁移中全部存在；`/monitor/server` 隐藏路由用 `monitor:health:list` 的注释口径
  经 m20260802_000001_merge_server_to_health 实证（menu 112 已删、health 菜单 133 承接授权）；
  permission.ts 白名单（/login /register /oauth-login /privacy /403 /500 /network-error）与
  P2-34 注释逐条对齐。/401 不入白名单、/sso-consent 需登录态均为既定设计。**零漂移**。

