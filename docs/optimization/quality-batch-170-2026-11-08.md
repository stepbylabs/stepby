# 质量批次 b170（2026-11-08）——十轮全量轮（N-161-C 执行）+ 全仓 prettier 清零

## 0 一句话

b161 全量后八批增量，十轮节奏到期——本批全量：main（166 功能）/ deep / a11y / cw /
actgate / operlog / backendlog 口径闸转绿 / cargo / vitest / eslint / prettier 全仓 /
vuetsc。静态面先跑出**全仓 prettier --check 红 255 文件**的预存问题（产物目录混入 +
从未 staged 的辅助脚本），甄别两类处置相反后清零。浏览器全量读数见 §4（链 A 完成后填）。

## 1 立项分析

| 项 | 分析 | 结论 |
|---|---|---|
| **N-161-C 全量轮** | 十轮节奏到期（b161 全量后 b162-169 八批增量） | **本批执行** |
| 全仓 prettier --check | 首跑红 255：230 个 = `tests/e2e/screenshots/`（gitignore 产物，工具写的字节——b154 (c) 节形态）；21 个 = 从未 staged 的辅助/诊断脚本 + 根 html + scripts | **修**——产物入 ignore（三行）、源码 --write 清零 |
| N-167-A | 全量 cargo 2334/0/1（连续第三轮未复现） | 维持登记 |
| N-169-A | 类型欠债 502——全量轮不动尺（跨批工程） | 维持 |

## 2 prettier 清零（已提交 `6858119`）

- **判据一条**：人对着改的 ⇒ 格式化；工具自己写的 ⇒ ignore。复查尺 `--check .` 全绿。
- `.prettierignore` 加 `reports` / `tests/e2e/screenshots` / `tests/e2e/_logs` 三行
  （230 个产物 json 与 dist/reports 同待遇——格式化它们 = 让下一次工具再生成的字节
  永远对不上，b154 (c) 节实证过的事故链）。
- 21 个真实源文件 `--write`（19 个辅助/诊断 .mjs——写完后从未 staged ⇒ 从未过钩子；
  根 html×4、scripts×3）。
- **ANSI 颜色码陷阱**：prettier 输出 `[ESC[33mwarnESC[39m]`——grep -c 255 但按行提取
  0 行（静默失配），机器读先剥色码。固化 RUN-RECIPE §3.145。
- 格式化后 actsynth EXIT=0（72 承诺名 / 661 承诺点全部在场——全 e2e 扫描面未受损）、
  route-coverage-check --selftest EXIT=0（test-config.mjs 惰性导入链路完好）。
- 悬挂提交：备份 59beea1 树哈希尺成立（预防连续第七批生效），归档 tip d618b48，
  dispositions 109→110 / archived 107→108。

## 3 静态面全量（链 B/链 C 读数）

- cargo libtest：**2334 passed / 0 failed / 1 ignored**（EXIT=0；N-167-A 连续第三轮未复现）
- vitest：**272 文件全过**；eslint 0；**prettier --check . 全绿**（清零后）；vuetsc 502
  （探针活性 2/2，基线持平）

## 4 浏览器全量（链 A/A2 权威读数）

- **main 全量**（r2 权威：**PASS 1492 / FAIL 0 / SKIP 16**，EXIT=0，`D:/tmp/b170_main_full_r2.log`；r1 1487/2/16 的 2 条 FAIL 全部是
  F3 下载链路（03:39，既无 download 事件也无 200 响应 + frame.click 超时 8s），**定向
  复跑 --feature=3 EXIT=0 全绿**（下载文件成功 + 负路径文案/追踪号/页面不卸载/对照组
  5 判据）——定性为链 A 启动期与 cargo 编译同机 CPU 抢占的瞬态；**r2 全量整跑零 FAIL 坐实**（同时刷新 main-clickfails.json 数据集 ⇒ clickfail 复验 **EXIT=0 未登记 0**，见 §6.1）。其余 164 功能两轮全绿。
- **deep 全量**（r2，98 模块）：**✅ 1440 / ❌ 0**，EXIT=0。
- **a11y 全站**：**PASS=710 / FAIL=0 RECORDS=710**（71 路由 × 10，与基线一致）。
- **collect-warnings 全站**：**0/71 路由有信号**。
- **actgate gate**（新产物 `index-BH9fP7PR.js` 新鲜且与服务一致）：463 动作 / 覆盖 462
  （99.8%）/ 点击 395 / backlog 42→42 / stateLocked 26→26 / **逐页明细与基线完全一致**。
- **operlog 口径闸：自 b152 以来首次转绿**——`--since=03:37Z`（**main+deep 两段全量的
  合并窗口**）653 条操作 / 失败未登记 0 / 允许表未命中 0（允许表 87 条）。
- **backendlog 口径闸：自 b152 以来首次转绿**——同窗口 2309 条记录 / 未登记 0 /
  非 tracing 0 / 未命中 0（允许表 25 条）。

### 4.1 链 A 首跑的三处红与根因（全部当场处置）

1. **deep EXIT=2 / a11y EXIT=1（__setup__ FAIL）**：产物预检正确拦截——**我在链 A 运行
   中提交了 `6858119`**（含 index.html 格式化），提交后的 index.html 比产物（03:27 构建）
   新 18.8 分钟，"浏览器加载的必然不含这些改动"。处置：`build:embedded`+`sync:embedded`
   重建（入口 `index-BH9fP7PR.js`）后链 A2 复跑全绿。**教训**：浏览器全量链运行中不得
   提交任何被产物预检覆盖的源文件（index.html 在列）——预检把我的时序失误拦成了 UNRUN
   而不是假绿，闸的价值实证。
2. **main EXIT=1（F3×2）**：瞬态（见 §4 定向复验）。
3. **F106 ② 的 framenavigated handler 泄漏**：`page.on('framenavigated')` 注册后未 off，
   F106 之后的每个功能导航都刷"⚠ [F106 ②] 导航发生"（累计 436 条）——**日志噪声缺陷**，
   不影响判定（main 读数按 ✅/❌/⏭ 前缀统计不受污染）。**按实登记 N-170-A**：handler
   用完须 `page.off`（或注册前先 off 同款），下批修。

## 5 按实登记

- **N-161-C 结案**：本批执行全量轮（main/deep/a11y/cw/actgate/cargo/静态面/电池），
  十轮节奏重新起算（b180 下一次）。
- **N-167-A 维持**：cargo 2334/0/1（连续第三轮未复现瞬态）。
- **N-169-A 维持**：类型欠债 502（全量轮不动尺）。
- **N-170-A（新）**：main.mjs F106 ② 的 `page.on('framenavigated')` handler 泄漏
  （注册后未 off，F106 之后全部功能的导航都刷"F106 ②"警告，本轮累计 436 条）——
  日志噪声不影响判定，下批修（用完 off 或注册前先 off）。
- **N-170-B（新）**：operlog 允许表的 url 变体并存债——同一操作存在带 `$` 与不带 `$`
  两条（如 `^/system/backup/list` 与 `^/system/backup/list$`），宽条目命中后严条目
  永远"未命中"。本轮以"宽条目在场 ⇒ 删严条目重复"清了 2 条；**变体清查未做全表
  扫描**（86 条逐对核验另行批次），duplicates 检查只查 why 不查 url 变体的缺口一并修。
- **operlog/backendlog 口径闸转绿的窗口口径教训**：`--since` 必须取 **main 全量的起点**
  而不是 deep 的——负路径用例分布在 main（F25 头像/F143 totp/备份越权）与 deep（M 系
  越权）两段，只覆盖 deep 会把 main 系负路径切在窗外 ⇒ 50 条登记被误报"未命中"
  （操作在窗外 ⇒ 登记没打中 ⇒ 按 b85 项 F 判"须撤销"）。b150 先例的窗口是全链路
  合并窗口，本轮照做后转绿。

## 6 文档面

- RUN-RECIPE §3.145（prettier 源码/产物二分 + ANSI 陷阱）；台账本文档；
  TESTING b170 bullet；AGENTS 读数段更新；current-baselines.json source 追加。
- 允许表：oper-log-allowlist.json +1（F166 ④ `GET /system/tenant/menu/list` 403——
  b163 立判据后首次全量实测产生）+ 净变化对账（我中途误加 4 条后撤销 + 删 2 条
  变体重复，现存 87 条全部带理由）。

## 6.1 门禁电池 107 把全量（GATES_EXIT=1 的四条 FAIL 逐一把根修，无一是放宽判据）

**PASS 100 / FAIL 4 / UNRUN 3**（1079s）：

| 把 | 红因 | 处置 | 复验 |
|---|---|---|---|
| eolsynth | E9 真实树正控期望 0 违规实际 1——`oper-log-allowlist.json` 被 python `json.dump` 文本模式写出 CRLF（b164 同款坑第三次现身） | binary 模式重写归一 LF（602 处） | **PASS** |
| dbstate | CRIT `sys_backup_log` 1 行超 2×备份超时仍 running（backup 555，03:38——链 A 首跑 F3 瞬态被杀的备份，结局未知） | **重启后端触发 `reconcile_interrupted_backups` 启动期收敛**（initialize/mod.rs:515 接线在位，555 → failed，running 残留 0）——工具修不是改数据 | **EXIT=0（CRIT 0 / WARN 0 / INFO 4）** |
| clickfail | main 数据集 F3 下载按钮超时 ×2 未被救回——瞬态同源（数据集断面 03:37~04:20 = 第一轮 main），F3 定向只写 incremental 不刷全量数据集 | **跑 main 全量第二轮刷新数据集**（豁免表三个 kind 都不诚实——瞬态非 by-design/needs-fixture/todo；手改数据集=伪造证据，否决） | **EXIT=0**（形状 5 类 / 未登记 0 / 已登记 1=M81 by-design / 全部被救回 4——r2 数据集里 F3 失败行已被成功记录覆盖） |
| endpcov | FATAL 基线窗口（2026-11-02 b150 断面）≠ 本轮数据集自证窗口——b81 定案"必须与重生成基线同批" | `--operlog --update-baseline`（**不带 --gate**——同跑时 gate 前置检查先拦）重生成后复跑 | **EXIT=0**（102/102 已签名、todo 0、可退役 3） |
| backendlog/operlog UNRUN | 缺显式窗口 | `--since=03:37Z`（main+deep 合并窗口）补跑 | **双双转绿**（见 §4）——**自 b152 以来首次** |

## 7 悬挂提交审计

prettier 清零提交 `6858119` 的备份 59beea1 已归档（tip d618b48，dispositions 109→110 /
archived 107→108，见 §2）。本批其余提交（b170 台账/TESTING/AGENTS/允许表/指针）的
悬挂审计见收口提交后的复跑段。
