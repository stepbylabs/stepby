# 质量批次 b222 台账（2026-11-20）— rust_lex 生命周期误吞根治（解 b221 挂账）

## 0 起点与立项来源

- **起点**：b221 收口态（根仓 `30eee88` / axum `866fe8d` / vue `354a1a9`），三仓 tracked 干净、
  悬挂 17 枚全在基线内、gitlink 逐字符一致、无 stash。
- **未完成任务（本轮第一优先级）**：工作区留 `scripts/lib/rust_lex.py` 未提交半成品（+46/-5，注释标 b222），
  是 b221 挂账项②「rust_lex 生命周期 `'a` 误吞」的实现尝试——上一会话开始但未验证、未测试、未提交。
- **用户要求**："有未完成任务先分析是否有更好的方案，再继续按要求/推荐方案执行所有剩余任务"。
  本轮先分析该半成品的方案与正确性，再决定继续/修正/撤销。

## 1 半成品方案分析与主审裁决

### 1.1 缺陷回顾（b221 已坐实）
`lib.rust_lex._scan` 字符字面量分支"见到闭合 `'` 就吞"，把 `&'static [&'static str]`、
`fn f<'a>(a: &'a str, b: &'b str)` 里从首个 `'` 到下一个 `'` 的 `<'a>(a: &` 整段抹成空格——
判据关键字若落在其中即假绿。b221 因"无法低成本证明真树零漂移"维持挂账。

### 1.2 半成品方案（分析结论：方向正确，可继续但有 bug）
半成品引入 `_is_one_char_literal(inner)`：找到闭合 `'` 后验证引号内**恰好一个逻辑字符**
（单字符 / 简单转义 `\n \' \\` / `\x41` / `\u{...}`），否则判为生命周期按普通字符继续。
这是对 b221 挂账所提"引入合法字符字面量形态判据"的正解方向——**最小侵入、不动状态机主体**，
优于"重写共享词法核心"。主审裁决：**继续完成**，但必须先修一个自带 bug（§1.3）。

### 1.3 主审发现的半成品 bug（真缺陷，必修）
半成品的 Unicode 判据写 `inner.startswith("u{")`，但 `inner` 是引号内原文、**含前导反斜杠**
（源码 `'\u{1b}'` ⇒ inner = `\u{1b}`）⇒ 合法 Unicode 转义被判为生命周期而不 mask，
在 `rust_mask_noise` 视图里残留字符字面量内容 ⇒ "取不到当没有"的假绿面。
主审用 `_is_one_char_literal` 直接调用实证：`'\u{1b}'`/`'\u{1F600}'` 均返回 False（错）。
**修正**：`inner.startswith("\\u{")` + 切片 `inner[3:-1]` + `len>4`。修正后 8 类形态判据全对。
- 真树价值说明：该 bug 的真树 victim **0 个**（Unicode 字面量仅出现在测试模块，prod 视图排除），
  按 b209/b210 纪律不单独构成立项；但它是本次新引入判据的一部分，不能带着已知 bug 提交，故一并修正并补夹具。

## 2 验证（本轮核心：完成 b221 未能完成的"真树零漂移"证明）

### 2.1 可证伪夹具与双向变异实证
- selftest 新增 2 类夹具：`lifetime_between_code`（生命周期标注不得被吞，mask 视图须保留 `'a, 'b`）、
  `char_escape_still_masked`（合法转义仍须被 mask，主审补 `\x41`/`\u{1b}`/`\u{1F600}`）。
- **双向变异实证**：把 Unicode 判据改回 bug 版 ⇒ selftest 精确点名
  "合法转义字符字面量未被 mask" EXIT=1；还原 ⇒ PASS。证明夹具是真刀口、修正可证伪。

### 2.2 真树 finding 对拍（解挂账的决定性证据）
加载 HEAD 版与修复版 `rust_lex`，对全部 **744 个 .rs 文件**逐文件比较：
- `rust_code_lines` 输出差异 **0 文件**；
- `rust_mask_noise` 输出差异 **47 文件**，逐片段分类（84 个恢复片段）：
  - **84/84 恢复片段全部含 `'`**（`'static` / `'a>` / `'_>` 等生命周期文本），0 个普通代码误恢复；
  - **0 个文件**新增残留字符字面量（Unicode/hex 转义均被正确 mask）；
  - 抽样确认差异全为"旧版误吞生命周期 → 新版正确保留"，如
    `&'           static str]` → `&'static [&'static str]`、`for<    a>` → `for<'a>`。
→ **零假红、零假绿引入**，正是 b221 挂账时无法低成本证明的"真树零漂移"，本轮以对拍坐实。

### 2.3 全部调用方验证（共享工具铁律④）
6 个调用方全部跑 selftest + 真树 gate：
| 调用方 | selftest | 真树读数（与 b221 基线对拍） |
|---|---|---|
| rust_hygiene_scan | 31 条双向 PASS | 面 556 / open 305 / qualified 50（基线一致） |
| iflet_ok_scan | 26 条双向 PASS | 面 556 / 站点 0（基线一致） |
| dialect_audit | 21 类 PASS | finding 0 / 合规 287 / 豁免 50（基线一致，含 b221 raw 假 cfg 反例仍报 1） |
| pg_placeholder_scan | 14 组双向 PASS | 裸 SQL 0（基线一致） |
| config_parity_scan | 51 条双向 PASS | `--gate` 零漂移 |
| prod_face | PASS（含 rust_lex selftest 接线） | 采集面库，真树由上述三把消费 |

### 2.4 全量门禁套件（共享工具改动，按"改共享刀口必全量"纪律）
`run-gates.py --quiet`：**PASS 101 / FAIL 0 / UNRUN 10（共 111，897s）**。
EXIT=1 是 run-gates 对 UNRUN 的返回码约定，非 FAIL。10 把 UNRUN 全为环境缺位：
libtest（Redis 未起）、helmmatrix/nginx（Docker 未起）、其余 7 把（需 :8080 在线服务与浏览器）、
docdelta（设计为提交前跑，台账未落盘时 UNRUN 属预期）。
→ **FAIL 0，零回归**。

## 3 同类横向检索（全局铁律强制四维度）

| 维度 | 检索键 | 命中点与逐点判定 |
|---|---|---|
| ①同一判据 | "见闭合 `'` 即吞" | rust_lex 唯一字符字面量分支（已修）；prod_face.code_of 有独立同形判据，但它是**逐行 + 保留内容**（`out.append(line[i:j+1])`），误识别也不丢代码——对照实验确认 `&'static [&'static str]`/`for<'a>` 完整保留，语义不同（b207 §5 既有裁定），**不改**。 |
| ②同一入口 | `_is_one_char_literal` | 定义 1 处，调用 1 处（`_scan` 字符分支），无第二副本；Unicode 修正同步覆盖全部 8 类形态。 |
| ③同一渲染分支 | N/A（词法工具，无 UI） | — |
| ④共享工具调用方 | `rust_lex` 6 调用方 | 6 把门禁 selftest+gate 全跑、读数与基线逐项一致（§2.3）；全量门禁 FAIL 0（§2.4）。 |

**结论**：唯一同类副本 prod_face 经语义对照判定"不同"（保留而非抹白，无误吞后果），不连带修改；
6 个调用方全量验证无漂移。

## 4 变化面验证汇总

| 验证项 | 结果 |
|---|---|
| rust_lex selftest | PASS 9 夹具 + 嵌套深度活性 |
| 双向变异实证 | bug 版精确变红 EXIT=1，还原绿 |
| 真树对拍（744 文件） | code_lines 0 差异；mask 47 文件差异全为生命周期恢复，0 残留字面量 |
| 6 调用方 selftest + gate | 全 PASS，读数与 b221 基线一致 |
| 全量门禁套件 | PASS 101 / FAIL 0 / UNRUN 10（环境缺位），零回归 |
| Python py_compile | EXIT=0 |
| 悬挂 / gitlink / EOL | 悬挂 17 枚全在基线无新增；gitlink 一致；EOL OK |
| 错误/警告 | 全项 0 |

本轮无前后端业务源码改动（仅门禁共享词法工具），不跑 vitest/cargo。

## 5 提交与终态

- **根仓 fix**：`34d343f`（`scripts/lib/rust_lex.py`（半成品收尾：_is_one_char_literal 形态判据 +
  Unicode 前缀修正 + 2 类夹具）。
- **子模块 axum/vue**：本轮无源码改动，gitlink 保持 `866fe8d` / `354a1a9`。
- **工作区**：三仓 tracked 干净、gitlink 逐字符一致、无 stash。
