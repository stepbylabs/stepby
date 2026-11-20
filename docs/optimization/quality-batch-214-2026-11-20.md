# 质量批次 b214 台账（2026-11-20）— Rust 注释词法单一源收口 + 门禁潜伏盲区六连清

## 0 起点与三路深审裁决总览

- **起点**：b213 收口态（根仓 `0f04ce6` / axum `9b60c02` / vue `85143e6`），三仓 tracked 干净、
  门禁 111 把、悬挂 16 枚无新增、TaskList 空。
- **本轮铁律执行**：福哥 2026-11-20 明示"每一项修复完成后都要做横向检查 + 同类排查，
  发现问题一并修复"。本台账每项 §x.4 均为该项落地后立即触发的横查记录；横查过程中
  **又发现 3 个 agent 未报的同类点**（dialect_audit / placeholder 单行嵌套 / dialect in_cfg_test），
  前两个一并修复，第三个判定非同类（见 §6）。
- **三路深审**（并行，主审逐条回码 + 8 个可运行探针复现后裁决）：

| 方向 | agent 报候选 | 主审裁决 |
|---|---|---|
| 后端 | 0 P0/P1（8 方向到位）+ 2 存疑 | 0 立项 |
| 前端 | 0 P0/P1 + 1 P2 存疑 | 0 立项 |
| 门禁 | 5 P1（4 真树 0 受害潜伏 + 1 假红）+ 2 存疑 | **5 项全立项**（D1-D5） |

- **立项总计**：5 项门禁修复（D1-D5）+ 横查连带 2 项（D6/D7）。

## 1 总根因：Rust 块注释词法三处独立实现漂移（D1/D2/D3）

### 1.1 三个可运行复现的同一根因
- **D1（prod_face.prod_spans）**：`:362` 只 `line.strip()` 字面匹配 `#[cfg(test)]`，
  块注释内独立成行的属性（无 `*` 前缀）被当真刀。probe3 实测 spans 从 `(0,6)` 变
  `(0,0),(6,6)`，下游 iflet_ok / placeholder 两把零容忍门禁整段漏扫（假绿）。
- **D2（pg_placeholder.prod_view）**：第二份逐行匹配同缺陷，probe1-B 实测反例 prod_view
  从 128 字符截到 15、裸 `?` SQL 消失。
- **D3（pg_placeholder.mask_code_noise，b213 我刚修）**：块注释遇首个 `*/` 即停，
  Rust 其实支持嵌套 `/* /* */ */`，嵌套内 `DatabaseBackend::Postgres` 残留到代码面 ⇒
  S3 假绿。probe1-A/probe2 实测 classify 从 `None`（报违规）变 `S3-方言分支`。

### 1.2 更优解对比
- **方案 A（采纳）**：新建 `scripts/lib/rust_lex.py` 单一事实源，提供
  `rust_code_lines`（剥注释含嵌套、保字符串）与 `rust_mask_noise`（字符串/字符/注释全掩码），
  三处一律 import，禁止第四份。
- 方案 B（否）：各脚本内联加嵌套 depth——三份实现再次漂移，重蹈本次根因。
- 方案 C（否）：改用正则近似——嵌套/raw string/`'/'` 字符字面量都处理不了。

### 1.3 落地
- `rust_lex.py` 完整实现 Rust 词法：块注释嵌套 depth、raw string `r#"…"#`、普通字符串、
  字符字面量 `'x'`（生命周期 `'a` 不当字面量）、行注释 `//`；等长保偏移；selftest 7 夹具 +
  嵌套深度活性全过。
- D1：`prod_face.prod_spans` 属性判定改走 `rust_code_lines` 代码视图；selftest 47→49（新增
  块注释内属性 / 嵌套块注释内属性两条反例）。
- D2：`pg_placeholder.prod_view` 改走 `rust_mask_noise`，保持"截断"语义（非 prod_spans 的
  区间语义——直接复用 prod_spans 会让声明形属性后的生产码重新被扫，引入真树假红，否掉该方案）。
- D3：`mask_code_noise` 删内联实现，委托 `rust_mask_noise`；selftest 11→14。

### 1.4 同类横向检索（每项落地即触发）
| 维度 | 检索键 | 命中点与逐点判定 |
|---|---|---|
| ①同判据副本 | `#[cfg(test)]` 字面判定 / 块注释 `*/` 即停 | grep 全仓 8 文件：iflet_ok/rust_hygiene/placeholder 共用 prod_spans（D1 覆盖）；pg 两份（D2/D3 修）；dialect_audit 两份（D6 + 判定非同类）；js_comment 是 JS 词法（JS 块注释不支持嵌套，不认嵌套正确，非同类）。 |
| ②同入口 | 生产视图生成 | prod_spans（区间）/ prod_view（截断）语义不同，各自保留但共用词法原语，无口径漂移。 |
| ③同渲染分支 | n/a（脚本） | — |
| ④共享工具调用方 | rust_lex 新增 | 三处调用方 + 各自 selftest 全过；真树门禁见 §5。 |

**连带修复清单**：rust_lex.py 新建；prod_face / pg_placeholder 两脚本三处判据；三条 selftest 扩容。

## 2 D4：placeholder_flag R3 注释面窗口状态重置（假绿）

- **缺陷**：`extract_comment_text(window)` 每次从 `in_block=False` 开始，与 scan_text 的
  逐行状态脱节。块注释起始行在窗口外、自曝词落在窗口内首行时，续行被当代码 ⇒ R3
  唯一检出点消失。probe1-C/probe2 实测 `timeout = 0` / `None` 形态对照命中 R3、反例规则集 ∅。
- **更优解（采纳）**：新增 `comment_text_per_line(lines)` 从文件首行逐行推进、缓存每行注释
  文本（含嵌套 depth），scan_text 预计算一次后 R3 取窗口切片；`extract_comment_text` 降为薄包装。
- **同类横查**：①同判据——`rust_lex.rust_code_lines`（代码面）同族但用途相反（本项要注释文本），
  保留独立实现但共用嵌套口径；②同入口——R3 唯一调用方已改；③④——scan_text 单点预计算。
- **证伪**：selftest +2（跨行块注释窗口边界 / 嵌套自曝），28→30；probe 反例从只报 R1 变 R1+R3。

## 3 D5：e2e_assertion 字符串文本里的 record 调用误报（假红）

- **缺陷**：b213 把判据切到剥注释的 code 视图，但字符串内容保留；`CALL_RE`/`RE_CHECK_CALL`
  逐行 `finditer` 不区分 `record(` 是否位于字符串内，`const doc = "示例 record(1,'x',true)"` 
  被记 literal-true 假红。probe4 三种引号形态全中招。
- **更优解（采纳）**：新增 `_pos_in_string(line, pos)` 轻量状态机（`"'\\`` 三引号 + 转义），
  两处 finditer 命中后先判位置，字符串内则跳过。不改 code 视图生成、不碰其它判据。
- **同类横查**：①同判据——check 族 RE_CHECK_CALL 同风险，已一并加过滤；②同入口——
  record/check 两入口全覆盖；③n/a；④共享工具——_pos_in_string 新函数仅本脚本两处调用。
- **证伪**：selftest +3（三引号文档串不得报、真代码正控照报），真树 assertscan 2/2 PASS。

## 4 D6/D7：横查新发现的连带同类点

- **D6（dialect_audit 嵌套块注释）**：横查 grep 发现 `strip_comments` 块注释 `find("*/")` 遇
  首个即停。实测 `/* outer /* inner */ INSERT OR IGNORE */` 里 SQL 关键字残留 ⇒ 假红。
  **第一次修法失败（重要教训）**：把整个 strip_comments 委托 `rust_code_lines` 后，真树从 0
  FINDING 变 4 处假红——根因是 rust_code_lines **保留字符字面量**（`sql.matches('\'')`），
  而 dialect_audit 老语义要把字符字面量置空，逐行 diff 定位到 16/59/14 行差异。
  **回退到 HEAD**（修复自身回归）后改最小侵入：只在块注释分支加嵌套 depth 扫描，保留字符
  字面量置空的老行为。修后 selftest 18 类全过、真树 0 FINDING、嵌套残留消失。
- **D7（placeholder 单行嵌套块注释）**：横查发现 `strip_comment_line` 同样首个 `*/` 即停。
  实测 `/* outer /* inner */ is_fake: true, */` 里 R2 命中假红。修法：状态从 bool 升为 int
  depth（兼容 bool 传入），块注释分支计嵌套；selftest +1（31 条）、真树 2/2 PASS、反例消失。

## 5 验证

| 判据 | 读数 |
|---|---|
| rust_lex selftest | 7 夹具 + 嵌套深度活性 PASS |
| prod_face selftest | 49 条双向 PASS（原 47 + 2） |
| pg_placeholder selftest | 14 组双向 PASS（原 11 + 3），真树违规 0 |
| placeholder_flag selftest | 31 条双向 PASS（原 25 + 6），真树违规 0 |
| e2e_assertion selftest | 全过（新增 3 条文档串夹具），真树 2/2 PASS |
| dialect_audit selftest + 真树 | 18 类全过 + 真树 0 FINDING |
| 五个探针 + 嵌套反例 | 修复前全部复现、修复后全部精确转正常 |
| 门禁电池（111 把） | **PASS 105 / FAIL 0 / UNRUN 6**（环境缺位，无真红；比 b213 的 104/7 多 1 把 docdelta 跑起来） |
| py_compile（6 改动脚本 + 新库） | 全 EXIT=0 |

本轮**无前端/后端生产码改动**，全是门禁脚本，属变化面测试；按福哥"本轮只测变化面"要求，
未跑全量 vitest（b213 刚跑过 297/2860 全绿）。

## 6 判定不落地 / 挂账（逐条取证）

- **后端 2 存疑**：①匿名化后 `sys_oauth_user` 绑定行残留（当前证据指向不可绕过，需真实
  SQLite 回调复现才能证伪，建议 b215 优先）；
  ②审计链毫秒级交错误报（方向保守不漏真篡改，文档化边界）。均不立项。
- **前端 1 存疑（P2）**：TenantDomainPanel 验证弹窗慢网切租户显示串台——只读生成 TXT 不写库、
  域名来源自证、关闭即恢复，不立项。
- **门禁挂账**：js_comment 正则字面量同行引号卡死（b213 已取证：真树 0 受害、词法器 b207 回退史，
  本轮复审无新证据，维持挂账）。
- **非同类判定（横查）**：dialect_audit.in_cfg_test 的 `rfind("#[cfg(test)]")` 输入是
  strip_comments 剥注释后文本（已修嵌套），块注释内属性已不在 ⇒ 非同类，无需改；
  js_comment 的 `find("*/")` 是 JS 词法，JS 块注释不支持嵌套 ⇒ 不认嵌套正确，非同类。

## 7 终态

- **提交**：根仓 `fdf31e2`（6 脚本 + rust_lex 新库 + 台账，7 文件，569+/111-）；
  axum `9b60c02` / vue `85143e6` 本轮无改动，gitlink 一致。三仓 tracked 干净、无 stash。
- **悬挂**：审计 `✅ 无新增不可达提交`（16 枚全在基线，archived 140 枚）。历史 `_b*.stdout`
  过程日志未跟踪、按惯例不提交。
- 门禁数：111 把不变（修的是既有脚本内部判据 + 新增 lib 工具，未新增门禁）。
  rust_lex 的 selftest 挂到 prodsynth 门禁的 selftest 链上（prod_face._selftest 末尾调用），
  新库夹具随电池常驻验证，避免"写了没接线"的假绿隐患，门禁数不增。
