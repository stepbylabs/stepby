# 质量优化台账 b334（2026-11-25，第 107 轮变化面）

## 1 起点与基线

- 起点：根仓 `aa04f12` / axum `a20cac6` / vue `7fa0992`（b333 终态；三仓 tracked 干净、gitlink 一致、无 stash、Redis PONG）。
- 门禁数 **124**（AGENTS.md 同步，本轮无增删）。悬挂 23 枚全在基线。
- 全量门禁电池基线：**PASS 115 / FAIL 1 / UNRUN 8**（共 124，1699s）。FAIL = `tenant`（真实新增 1 条，见 §2）；UNRUN 8 为环境缺位（docdelta 提交前时态 + 6 个 e2e 需实跑），按"本轮只测变化面"不补跑。
- 用户本轮特别要求"**扫描分析项目的全部代码**"，三路深审均按全代码面铺开并附覆盖清单。

## 2 起点真红：`tenant` R2 hardcoded0（预存，b332 漏登记）

- 症状：`tenant-audit --full --gate` 报 `sys_msg_service.rs::hardcoded0`（基线 0 → 当前 1），门禁 FAIL。
- 回码：命中 `record_unresolved_failure`（b332 新增，告警规则解析失败落待重试行）的 `tenant_id: Set(0)`；函数注释已写明"告警规则是平台级配置（sys_alert_rule 无 tenant_id 列），与 b325 site 渠道测试 tenant=0 同口径"。**代码正确，b332 落地时漏登记白名单**。
- 修法：`scripts/tenant-audit-allow.json` 的 `writes` 段登记该键 + `notes` 段写明理由（平台级共享、无操作者租户上下文、改 tenant_id 会凭空给平台级规则安上不存在的归属）。报告与 JSON 产物随门禁重跑更新（候选 9 → 8）。`tenant` + `tenantsynth` 复核 PASS。
- **同类横向检索**：R2 规则按文件级 key（`file::hardcoded0`），真树其它 hardcoded0 站点（auth/sso/ip_location/webhook/webhook-log 等）均已在 `writes` 段登记；门禁转绿即证明无未登记同类。

## 3 深审与裁决

三路全代码深审（后端/前端/门禁 e2e）共 **7 候选**，主审逐条回码 + 脚本取证后 **立项 4 项 + 起点真红 1 项**，驳回/挂账 3 项。

| 来源 | 候选 | 裁决 |
|---|---|---|
| 门禁 | CI 六把零容忍门禁本体可注释行冒充（P2 假绿） | 立项（可运行复现，6 本体全注释判绿） |
| 门禁 | main.mjs 551 处裸 fetch 零超时（P1 挂死） | 立项（全 e2e 唯一无包装巨脚本） |
| 前端 | FormData 上传被重复提交闸误杀（P2 多文件只成功第一个） | 立项（机制 100% 坐实） |
| 前端 | 导出页缺同步重入闸（P3） | 立项（agent 报 2 页，横查又抓出第 3 页） |
| 后端 | cron「下次执行时间」展示口径与 `[scheduler].timezone` 不同源（P2 存疑） | **挂账**（需推翻 b309 显式裁决 + 同步门禁形状锁 + 实机 TZ 实验，属专门口径重裁；见 §7） |
| 前端 | 录制徽标 z-index 固定 2500 压住重登录弹窗（P3 存疑） | 不立案（右下角徽标与居中 MessageBox 重叠面积未做运行时验证） |
| 前端 | useMobileTableCards 的 data-label 切语言可能冻结（i18n 第七族潜在） | 不立案（无真实 vue-i18n 运行时实验，记档） |

## 4 逐项落地与四维度横查

### P1-A　CI 门禁本体注释行冒充（假绿）

- **缺陷**：`ci_checkout_guard.py::scan_gate_bodies` docstring 承诺"跳过注释"，但收集 `run:` 块内命令时未过滤 `#` 开头行——把六把零容忍门禁本体全部写成 `# python scripts/xxx.py` 仍判绿（实跑：6 把全注释 → `problems=[]`）。
- **修法**：两处收集点（inline `run:` 与块内行）加 `not startswith("#")`，与 `scan_workflow` 同口径；块内注释只跳过收集、不结束块。selftest 新增"六把全注释"双向夹具。
- **可证伪 + 变异实证**：修复后全注释夹具抓出 6 把；变异（去掉过滤）selftest 精确报"应抓出 6 把，实际 0"，还原绿。真树 ci.yml 不误报。
- **四维度横查**：① 同一判据：`scan_gate_bodies` 是本仓唯一"CI 本体接线"判据，无副本；② 同一入口：六把本体共用同一收集函数，一处修覆盖全部；③ 同一渲染分支：N/A；④ 共享工具调用方：真树 selftest + 本体两调用点均复验通过。

### P1-B　main.mjs 裸 fetch 零超时（CI 挂死）

- **缺陷**：`tests/e2e/main.mjs` 551 处 `fetch(`、0 处 `AbortSignal`/`signal`。后端卡死/半开连接时脚本无限挂起，只能靠外层 job timeout 兜底，届时连失败断面都来不及落盘。全 e2e 目录另 9 个脚本都在用 b323 立的"模块作用域遮蔽包装"纪律，唯独这个最大脚本漏网。
- **修法**：同 b323 同款包装一处覆盖全部调用点：
  `const fetch = (url, opts = {}) => _rawFetch(url, { ...opts, signal: opts.signal ?? AbortSignal.timeout(10_000) })`。
  **不静态 import** `test-config.mjs` 的 `HTTP_TIMEOUT_MS`——main.mjs 的 `--plan` 走免凭据分支，静态导入会在 import 期触发凭据 fail-fast（已有 PLAN_ONLY 注释锁定）。
- **可证伪**：`node --check` 0；`--plan` 免凭据路径仍正常输出 166 功能/7 分片；运行时验证注入 signal 且保留显式 signal。
- **四维度横查**：① 同一判据：全 e2e 扫描 fetch/signal/wrapper 三列，9 个脚本有包装、main.mjs 唯一无包装；② 同一入口：551 处调用全部经遮蔽包装（显式 `signal` 的调用保持原样）；③ 同一渲染分支：N/A；④ 共享工具调用方：`test-config.mjs::HTTP_TIMEOUT_MS` 单源不破坏（就地取同值避免 --plan 回归）。

### P2　FormData 上传被重复提交闸误杀

- **缺陷**：`utils/request.ts:325-353` 的重复提交闸按 `(url, JSON.stringify(data), 1s)` 去重；`JSON.stringify(FormData)` 恒为 `'{}'`，同 URL 1s 内两个**不同文件**互判重复，第二个在出网前被 reject。文件页 `<el-upload multiple>` 经 EP `use-handlers.mjs:88` 同帧 forEach 并发上传 → 只成功第一个，还各弹"请勿重复提交"+"上传失败"；提交表单后静默丢附件。分片链走裸 axios 早已豁免（b138），故只有小文件多传中招。测试文件 `request.upload.test.ts:65` 的 `clearRepeatSubmit()` workaround 一直掩盖此缺陷。
- **更优解**：否掉"每个上传调用点加 `repeatSubmit:false`"（留盲区、违反修一类）与"FormData 建精细键"（同文件重复仍误拦）；采纳**共享工具根修**：`!isRepeatSubmit && !isUploadPayload(config.data) && (post|put)`——`isUploadPayload()` 已存在（Content-Type 处理在用），上传天然非幂等不应按 URL 去重。
- **可证伪 + 变异实证**：`request.upload.test.ts` 新增两用例（两个不同文件同 URL 并发必须都出网 + 正控相同 JSON 表单仍被拦）。变异（删豁免）第一条精确红、还原绿。
- **四维度横查**：① 同一判据：全 src `repeatSubmit` 仅 request.ts 一处实现 + 6 处豁免，无第二副本；② 同一入口：`/common/upload`（FileUpload）与 `/system/file/upload`（file 页）同缺陷、一处修覆盖；③ 同一渲染分支：两处 `<el-upload multiple :http-request>` 共享 EP 同帧分发，同缺陷；④ 共享工具调用方：`uploadViaRequest` 另 4 个单文件调用方（无并发碰撞，不同）、分片链裸 axios（b138 豁免，不同）、`uploadFile` 单调用方（同缺陷，已覆盖）。

### P3　导出按钮同步重入闸（3 页，agent 报 2 + 横查抓 1）

- **缺陷**：`:loading` 只改 DOM 样式，同帧双击两次 `handleExport()` 都进入、各发一次导出请求（重复落盘 `x.xlsx` + `x(1).xlsx`、后端同查询跑两遍）。b261/b272 已修 5+ 页，本轮发现 `auditChange`、`flow` 漏闸；**横向扫描全仓 11 处 handler 又抓出 `webHook/log` 第三页——连 `:loading` 都没有、裸调 `exportWebHookLog`**。
- **修法**：三页均补首行同步闸（`if (X.value) return`）+ loading；webHook-log 另把 API `exportWebHookLog` 返回值由 `void` 改为透传 `download()` 的 `Promise<boolean>`（b146 口径），页面 `finally` 精确复位（否掉 `nextTick` 猜时机方案）。
- **静态守卫**：新增 `exportReentry.guard.test.ts`——11 处承诺面逐处判定四种合法闸形态（ref / Set.has / useExport 组合子 / confirmAction 模块闸）+ 双向合成 + ④ 差异法活性。守卫开发中纠正三处判据缺陷：路径多拼一层 `src`、注释里的"await"干扰闸位截取（改用 `executable()` 去注释）、行内带参按钮不匹配（改为模板出现 handleExport）。
- **可证伪 + 变异实证**：摘掉 auditChange 真实闸 → 守卫②精确点名 + ④ 转红，还原绿。
- **四维度横查**：① 同一判据：同步闸无共享实现（散在 useExport / 各手写页）——故用承诺面守卫收敛；② 同一入口：全仓 11 处导出 handler 逐点判定（7 处初扫 NO-GUARD 中：3 处 useExport 组合子内闸、1 处字段对话框转发、1 处 confirmAction 模块闸、1 处 Set 分键闸均属不同形态的合规；3 处真漏已修）；③ 同一渲染分支：各页 `el-button :loading` 导出按钮同形，三处新修与 b261/b272 已修页对齐；④ 共享工具调用方：`useExport` 3 个调用方直调 `rawHandleExport` 无绕过、`exportWebHookLog` 唯一调用方已同步改签名、`download` 返回值口径未变。

## 5 验证断面（变化面轮）

- **前端**：全量 `vitest run` **341 文件 / 3139 测试全绿**（基线约 340/3135，+1 文件 +4 测试 = 新守卫）——本轮改了共享 `request.ts`，按 b203 铁律跑全量级联；定向 34/34、导出守卫 4/4、上传测试 6/6；`vue-tsc --noEmit` 0、eslint 0（修掉一个 `prefer-const` warning）、prettier 全绿。
- **门禁**：变化面 13/13 全绿（cicheckout + synth、tenant + synth、flagdisc + synth、docgate、docnum、eol、linkaudit）；起点 tenant FAIL 已转 PASS；`py_compile` 与 `node --check main.mjs` 0。
- **后端**：本轮无生产码改动，未跑 cargo（b332 已全绿；b334 唯一后端相关动作是白名单登记，不触编译）。
- **eslint 纪律**：vue commit 的 commitlint 拒了首版 subject（以大写 `FormData` 开头触发 `subject-case`），改中文开头一次写对；两次 hook 各留一枚 WIP（见 §6）。

## 6 悬挂提交与提交

- 提交前：23 枚悬挂全在基线、无新不可达、无 stash。
- vue 提交留下两枚 WIP：`c9ee95e`（失败 commit 的格式化前快照，与 HEAD 仅 main.mjs 一行 prettier 折行差异）+ `8fdcecd`（成功提交的整树相同备份）。逐一树哈希尺定性：无独有语义内容。归档包装 `2ebbc81`（父 ced1d1f+c9ee95e）与 `d60936b`（父 2ebbc81+8fdcecd）并入 `refs/archive/lint-staged-backups`；dispositions 248→250（完整 40 位 sha）、archived 同步，`dangling_audit` 回 23 枚 red=[]。

## 7 挂账：cron 展示时区口径（未立项，供下轮专案）

- 事实：`sys_job_service.rs::calc_next_valid_time` 用 `find_next_occurrence(&Utc::now().with_timezone(&tz)).with_timezone(&Local)` 展示。croner 4.0.1 依赖源码 `resolve_civil` 用 `self.timezone().from_local_datetime()`，**返回入参时区的 DateTime 而非 UTC**——b309 声称"给的是 UTC 瞬间"这一机制前提是错的；b321 的 `scheduler::timezone()` 契约注释又写"展示与注册同源"，与现行 `Local` 展示直接矛盾。
- 未坐实原因：需推翻 b309 显式裁决、同步门禁形状锁（若存在）、并在 TZ=UTC 环境实机取证（纯静态推理不足以立口径重裁）。更优解候选：A 删除 `with_timezone(&Local)` 直接格式化 `dt`；B 显式 `dt.with_timezone(&tz)`。可证伪测试：拆出 `next_valid_time_with(cron, tz, now)` 纯函数，固定 base 断言小时段为配置时区墙钟（当前实现 TZ=UTC 得 19，期望 03）。
- 同类四维度已记：① `find_next_occurrence` 三处生产调用（scheduler 装载 / 展示 / is_due，唯展示二次转换）；② `next_valid_time` 唯一填充点 `JobVo::from_model`；③ 前端单列消费者；④ `calc_next_valid_time` 5 处调用方已全列。

## 8 提交与门禁数（终态）

- **提交**：vue `73c54c8`（8 文件：request/upload 测试/导出守卫/三页导出/webHook API/main.mjs）→ 根仓 `a1e788b`（CI 守卫 + 租户白名单 + 2 报告产物 + 台账 + CHANGELOG + 悬挂基线 + 双 gitlink）；随后本文件终态回填提交。
- **门禁数 124 不变**；起点 tenant 真红已转绿；悬挂 23 枚全在基线、red=[]。
- 三仓 tracked 干净、双 gitlink 一致；本轮无后端生产码改动（axum HEAD 仍 `a20cac6`）。
