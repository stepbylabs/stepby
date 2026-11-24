# 质量批次 b315（2026-11-24，第 86 轮·变化面轮）

起点：根仓 `5bd8b7a` / axum `f212ea6` / vue `6596229`（b314 终态）。三仓干净、
悬挂 23 枚零新增、无残留进程。全量断面 b304（前端）/ b308（后端），本轮第 86 轮
按约定只测变化面。起点门禁 18/18 全绿（`_b281_baseline.log`，342s）。

本轮打法：**"判据自身"的接线与采集面审计**——深审四路（后端/前端/门禁/部署），
主审逐条回码 + 端到端复现，坐实 6 项（门禁 3 / 前端 2 / 部署 1），
后端路 0 立项（候选逐条证伪，与独立核查一致）。重点不是业务代码本身，而是
**"守卫测的函数主流程是否真调用、采集面目录消失是否静默跳过、两处字面量是否漂移"**
这类"守卫存在但不承重"的假绿。

## 1 立项与处置总表

| 编号 | 级别 | 项目 | 来源 | 处置 |
|---|---|---|---|---|
| G1 | P1 | `run-gates.py` 的 `overall_exit()` 是死函数：5 条 selftest 测它，主流程却用内联式，空结果集时误报 EXIT_PASS | 门禁深审 | 落地（主流程委托 + 接线锁 2 条） |
| G1b | P1 | `n_ref_check` 单支引用面目录消失 `continue` 静默跳过（丢 80 条引用仍 109≥10）；连带 `doc_heading_guard` 同族（b281 报过未修） | 门禁深审+横查 | 落地（两把门禁面完整性 FATAL + 反例夹具） |
| G3 | P2 | `doc_delta_guard` 的 `LEDGER_DIR` 与 `is_ledger` 各写一份 `docs/optimization` 字面量，改一处另一处失配 | 门禁深审 | 落地（单一事实源 + 迁移夹具） |
| F1 | P2 | Editor 粘贴图片 magic bytes/大小校验失败直接 return，工具栏同款失败有提示 ⇒ Ctrl+V 无反应无反馈 | 前端深审 | 落地（两入口同口径 + 守卫） |
| F2 | P2 | Editor `handleUploadSuccess` 用 `res.fileName` 无 b274 断言 ⇒ 缺字段拼出 `base/undefined` 坏图（b274 W-5 同族漏网） | 前端深审 | 落地（契约断言 + 守卫） |
| D1 | P2 | Helm `mail.existingSecret` 假旋钮：只给外部 Secret、password 留空时 MAIL_PASSWORD 不注入，邮件静默失败 | 部署深审 | 落地（if/else if 分支 + 渲染矩阵 + 静态锁） |
| 门禁立项1（doc_heading_guard 引用面） | — | 与 G1b 同族，已并入 G1b 连带修复 | 门禁深审 | 并入 G1b |
| 部署立项B（JWT 24h vs 6h） | — | 模板示例值与部署路径 6h 属有意收紧（代码默认 24h），防御性建议非缺陷；b280 agent 同判定 | 部署深审 | 排除（防御性/约定） |
| 后端深审（6 方向） | — | 幂等/Webhook/TOTP/验证码/oper_param/分页边界逐条证伪 | 后端深审 | 0 立项（与独立核查一致） |

## 2 落地项

### G1：`overall_exit` 死函数假绿（P1）

**取证链**：`overall_exit()`（`scripts/run-gates.py:75`）实现"任何 fail/unrun 非零；空结果集=UNRUN"
（b89 项11 立的原子不变量）。全文件该函数只出现在定义与 5 条 selftest 断言（:1236-1242），
主流程 `:2045` 用独立内联式 `return EXIT_FAIL if (fails or unrun) else EXIT_PASS`。
端到端证伪（runpy 加载实测）：`overall_exit([])=EXIT_UNRUN(2)`，而主流程表达式在
`results=[]` 时 `fails=[] unrun=[] ⇒ 0(PASS)`——**空结果集假绿**。`--only` 拼错有 unmatched
检查兜住，但"清单被清空/全部门禁在更上游被跳过"这条 b89 明确要防的输入在主流程没接线。

**修复**：主流程改 `return overall_exit(results)`（单一事实源复活）。加 selftest 接线锁 2 条：
读自身源码取 `main()` 体、剥纯注释行后断言 `return overall_exit(results)` 必在、内联式必不在。

**可证伪**：内存变异体（把主流程改回内联式）→ selftest EXIT=1，两条 G1 断言逐条点名。

**四维度横查**：① 其它脚本无"selftest 断言函数与主流程脱钩"形态（grep `overall|汇总` 无命中）；
② 汇总入口唯一（main→overall_exit）；③ 不适用（Python 脚本）；④ `overall_exit` 唯一实现 :84，
主流程已真调用，注释里的旧字面量被剥注释判据排除。无同类漏网。

### G1b：引用面/文档目录整支消失静默跳过（P1，2 把门禁）

**取证链**：`n_ref_check.py:120-123` 对 `REF_FACES` 7 支逐一 `if not isdir: continue`，
下限只卡全局引用总数（`MIN_REFERENCES=10`）。真树各支引用数实测：
`stepby-vue/tests` 80、`stepby-axum/src` 61、`scripts` 22、`stepby-vue/src` 25、`deploy` 1、
`stepby-axum/scripts` 0、`docs` 0——丢掉 tests 整支（80 条）后仍 109≥10，门禁全绿，
里面的悬挂编号永远进不了 refs。同一脚本定义侧（:158）对台账目录缺失是 `raise`——
**两侧口径分裂**。`doc_heading_guard.py:98` 同形态（b281 agent 报过但台账未立项、未修）：
`LIVING_DOC_DIRS` 两支缺一 `continue`，`MIN_FILES=6` 兜不住（真树 25 份，丢 17 份仍 8≥6）。

**修复**：
- `n_ref_check`：`scan()` 加 `check_faces: bool=False` 参数（夹具树天生缺支，默认 False 兼容），
  main 的 gate 调用传 True；缺失支写入 problems（FATAL），只查目录存在性不查引用数（真树两支
  实测 0，卡数量会假红）。
- `doc_heading_guard`：`LIVING_DOC_DIRS` 缺支直接 `raise SystemExit("[FATAL] 现行文档目录缺失…")`
  （与 LIVING_DOCS 单文件缺失同口径）。

**可证伪**：`n_ref_check` selftest ⑧b（真树全在正控 / 空目录+check_faces 点名缺失反控 /
关闭时不误报），19 条双向；`doc_heading_guard` selftest ⑥b（文件齐但缺一支目录必 FATAL、
理由点名目录），25 组双向。

**四维度横查**：`py_console_discipline.py:180` 同形 `isdir→` 但有 `found_any_dir` + 注释
"子仓允许缺省（单检出）"+ MIN_FILES 兜底，属有意设计，不改。无遗漏。

### G3：台账路径双字面量漂移（P2）

**取证**：`doc_delta_guard.py:86` `LEDGER_DIR=os.path.join("docs","optimization")` 与
`:171` `is_ledger` 的 `startswith("docs/optimization/")` 各写一份，改一处另一处失配 ⇒
台账不被认作台账 → `r1_lost_headings`/`attestations` 静默漏算。selftest 不覆盖。

**修复**：`is_ledger` 从 `LEDGER_DIR` 派生（`LEDGER_DIR.replace("\\","/") + "/"`）。
selftest ㉒：monkeypatch LEDGER_DIR→`docs/quality-ledger`，断言 is_ledger 新路径认/旧路径不认。

**可证伪**：内存变异体（退化回字面量）→ selftest EXIT=1，G3 断言点名。

**四维度横查**：横向 `"docs/optimization"` 另硬编码于 n_claim_check/dangling_audit/
doc_baseline_check/prettier_ratchet——各脚本独立采集源，不在 doc_delta_guard 的 is_ledger
契约内（它们的路径用法各异、无"分类另一份"的分裂），不改。

### F1+F2：Editor 图片上传两入口契约（P2）

**F1 取证**：`insertImage`（粘贴路径）的 magic bytes 失败/超限两处直接 `return`；
`handleBeforeUpload`（工具栏）同款失败都 `modal.msgError`。用户 Ctrl+V 图片无反应无反馈。
**F2 取证**：`handleUploadSuccess` 直接拼 `VITE_APP_BASE_API + res.fileName`，无 b274 W-5
的 fileName 断言（b274 台账点名 FileUpload/ImageUpload，漏了 Editor 这第三处调用方）。

**修复**：`insertImage` 两处 return 前补 `modal.msgError(editor.imageFormatError / fileSizeExceeded)`
（i18n 键已存在）；`handleUploadSuccess` 拼 URL 前加 `res.fileName` 契约断言（缺则报
`editor.imageInsertFailed` 且不插图）。新增 `uploadGuard.guard.test.ts`：函数体花括号配平
定位 + 合成双向（去掉提示/去掉断言逐条红、好形状不误报）。

**四维度横查**：`verifyImageMagicBytes` 全部 4 调用方（Editor 两处/ImageUpload/userAvatar），
其余 3 处已有提示，仅 insertImage 静默（已修）；`res.fileName` 全部 3 消费点
（Editor/FileUpload/ImageUpload）现均有断言。无同类漏网。

### D1：Helm mail.existingSecret 假旋钮（P2）

**取证**：`_helpers.tpl:179-185` 把 MAIL_PASSWORD 整块包在 `{{- if .Values.mail.password }}`，
仅 name 处用 `mail.existingSecret | default`；`secret.yaml:23-25` 同。values/README 声明
existingSecret 是合法外部凭据路径。只给 `mail.existingSecret`、password 留空 ⇒ 渲染出的
Deployment 无 MAIL_PASSWORD env，邮件静默认证失败而 `helm get values` 仍显示已配置。
同文件 metricsToken 用 `if/else if` 正确分支，证明遗漏。

**修复**：`_helpers.tpl` mail 块改 `if password / else if existingSecret`（对齐 metricsToken）。
验证双层：`helm_render_matrix.py` 加"外部 Secret"渲染用例 + `_mail_env_from_external_secret()`
断言 MAIL_PASSWORD 指向外部 Secret；`helm_values_audit.py` selftest 静态钉住 `else if` 分支。

**排除（D2 JWT 24h vs 6h）**：代码默认 24h、部署路径统一 6h 属有意收紧；模板是示例、裸机
运维按自身策略设值，属防御性建议非缺陷（b280 agent 同判定）。

## 3 验证断面（变化面轮）

| 项 | 命令 | 结果 |
|---|---|---|
| 起点门禁 | run-gates.py 18 把 | PASS 18 / FAIL 0 / UNRUN 0（342s） |
| run-gates selftest | `python scripts/run-gates.py --selftest` | 89 条双向（+2 接线锁），变异实证红 |
| n_ref_check | selftest + --gate | 19 条 / gate PASS，⑧b 正反例 |
| doc_heading_guard | selftest + 本体 | 25 组 / 本体 25 份文档 PASS，⑥b 反例 |
| doc_delta_guard | selftest | 31 条（+1 G3 迁移锁），变异实证红 |
| helm_values_audit | selftest + --gate | 全绿（+1 D1 静态锁） |
| helm_render_matrix | run-gates helmmatrix | PASS（11 条形态 + 外部 Secret 指纹 + D1 邮件外部 Secret 注入端到端断言过） |
| 门禁变化面批 | run-gates 8 把（ncite/heading/docdeltasynth/helmvaluessynth/helmvalues/helmmatrix 等） | PASS 8 / FAIL 0 / UNRUN 0（18s） |
| Editor 守卫+相关 | vitest 5 文件 | 16/16 PASS |
| 前端类型/lint | vue-tsc / eslint | 0 错误 / 0 警告 |

## 4 四维度横查汇总

每落地项 §2 各有独立横查。总判定：G1/G1b/G3/F1/F2/D1 六项均无同族漏网；
G1b 连带修复 doc_heading_guard（b281 历史遗漏）；F2 是 b274 W-5 的第三处调用方漏网。

## 5 悬挂与提交

- 起点 23 枚已登记、无新增。本轮 vue 提交 `4e18882` 的 husky lint-staged 生成 WIP `aa9cd1b`：
  与 HEAD 差 2+/4- 全为 prettier 对 guard 测试的长断言换行（功能逐字一致、测试仍 3/3 绿），
  按树哈希尺定性为已落地，双父包装归档 `204e0eb`，disposition 登记（完整 40 位 sha），
  `--update-baseline` 后终点审计 PASS、无新增不可达。未执行任何不可逆清理。

## 6 提交

- vue `4e18882`（Editor 粘贴提示 + fileName 断言 + 守卫）
- 根仓（本提交）：6 脚本 + helm 模板 + CHANGELOG + 台账 + 悬挂基线 + gitlink
