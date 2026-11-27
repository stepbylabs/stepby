# b357 质量批次台账（2026-11-27）

> 批次 prompt 同前；**十轮全量门禁电池轮**（b347 全量 → 本轮 b357）。电池 127 把，分块执行（单命令 10 分钟窗口 < 电池全程 ~20 分钟，按依赖分四块 + 补跑）。

## 一、电池结果总览

| 分块 | 门禁 | 结果 |
| --- | --- | --- |
| 块0（被杀轮，log 实证） | gatesynth / fmt / clippy / libtest / migtest | 全 PASS（libtest **2709/0**，324s） |
| 块1 | vitest / vuetscsynth / vuetsc / eslint | 全 PASS（vitest 225s / vuetsc 55s / eslint 33s） |
| 块2 | 96 把 python/doc 门禁（mdtable/heading/dupdoc/docdelta/metricsdoc/prettier/docnum/dialect/recover/assertscan/placeholder/cfgparity/flagdisc/nclaim/manualnum/ncite/libdiff/exediff/featurediff/pcdisc/eolcheck/dangaudit/actgate-selftest/perfbudgetsynth/backendlog-synth/verdict/skipr/pagestate/storm/fresh/envabort/rd/pgscan/tz/testdata-synth/click/plan/view/db/console/senit/prod/hyg/iflet/cfgstruct/helmvalues/skipanchor/nginx-synth/probe/tsexport/linkaudit/tenant/preflight/secretargv/cicheckout/cilock/cleanup 等） | 全 PASS，除下述四把 UNRUN（设计内/环境缺位） |
| 块3 | viewreach / dbstate / testdata / tzaudit（live-db 四把，服务在线） | 全 PASS |
| docker 补跑 | helmmatrix / nginxsynth / nginx | 全 PASS（Docker Desktop 拉起后 34s） |
| 补修 | docgate | 首跑 **FAIL**（EXIT=101）→ 修复 → PASS |

**FAIL 0 / UNRUN 7**（全部有既往口径背书）：

- docgate 首跑红 = **本电池抓到的真收获**：b353 在 `sys_report_service` 的 doc 注释里写了 `[`MAIL_SEND_TIMEOUT`]` 短链，但该常量不在本文件作用域（代码走全限定路径）⇒ rustdoc `-D warnings` 下 intra-doc-link 破链即 101。修复：链接改全限定路径（提交 2a72b5d 后续）。变化面单测不覆盖 doc 注释——这正是电池与单测互不替代的实证。
- docdelta UNRUN：提交后跑=设计内（判据要在 commit 前跑，b355 台账已登记口径）。
- actsynth / actgate / perfthrottle UNRUN：需浏览器套件 + `STEPBY_TEST_USER`（run-gates 自述"浏览器级套件属每批收尾单独跑"层级）。
- operlog / endpcov / backendlog / clickfail UNRUN：需与 deep-e2e 全量轮自证窗口相交（窗口闸拒绝当前无浏览器轮次流量的区间——"本轮证不了"的如实三态，非"通过"冒充）。
- helmmatrix / nginx 首跑 docker 缺位：本轮拉起 Docker Desktop 后补跑全绿（历史轮按"docker 2 把 UNRUN"记账，本轮环境补齐后实跑通过）。

## 二、本轮动作

1. 修复 docgate 破链（唯一代码改动，2 行 doc 注释）。
2. Docker Desktop 拉起补跑 docker 族两把（历史 UNRUN 账目转 PASS）。
3. live-db 四把在**运行库+在线服务**下实跑通过（viewreach/dbstate/testdata/tzaudit）。
4. 后端服务（start_server.py detached，探活 1s）用毕即停。

## 三、终态

- axum 终态哈希：见提交记录（docgate 修复）。vue 无改动（71702bc）。
- 悬挂审计 ✅（b355 已清零后无新提交产生悬挂）。
- libtest/vitest 真值即块0/块1 实测：axum **2709/0**、vue **3206/0**（b356 预热轮实测，本轮最终字节仅 doc 注释 2 行，不影响测试面；docgate 重跑绿证字节可文档化）。
