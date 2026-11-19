# 质量批次 b207 台账（2026-11-19）— 上轮半成品证伪撤销 + 门禁截除/配对刀口单源化

## 0 起点与三路深审裁决总览

- **起点**：b206 收口态（根仓 `8846e45` / axum `9b60c02` / vue `db10803`），三仓 gitlink 一致。
  发现 stepby-vue 工作区留有未提交的 **b207 半成品**（`useSessionTimeout` 登出单飞闸 + 测试），
  系上一会话遗留。本轮先证伪/证实该半成品，再继续深审。
- **三路深审**（并行，主审逐条回码取证、对照实验复现后才立项，不采信描述）：
  - **后端**：0 立项。10 个高价值候选全部回码证伪（匿名化写闸范本、data_scope fail-closed、
    SCIM 单源、spawn 窗口形状锁、pwd_ver 回填档位设计、角色授权单源等），与 b205/b206 结论一致。
  - **前端**：0 立项。6 个候选回码证伪；1 个低置信度观察项（WS `forceLogout`/`sessionExpired`
    双事件并发双登出）因属服务端行为、无法用真实库复现，按 b207 假缺陷教训不立项。
  - **门禁**：3 个候选，主审独立对照实验——1 个证伪回退（F1）、2 个成立落地（F2/F3）。

| 项 | 结论 | 核心证据 |
|---|---|---|
| b207 半成品（useSessionTimeout 单飞闸） | **证伪撤销** | 真实 Element Plus 2.14.3 对照探针：`close()` 对挂起 confirm 保持 pending 不 reject |
| F1 js_comment 跨行字符串状态丢失 | **立项后回退** | 合成假绿可复现，但掩码方案对真实 e2e 文件的正则字面量误判致假红 |
| F2 placeholder_flag_scan `production_lines` 弱刀口 | **立项修复** | 声明形 `#[cfg(test)] mod x;` 后生产码被整段吞掉；复用 `prod_face.prod_spans` 单源 |
| F3 config_parity `split_structs` 裸数括号 | **立项修复** | doc 注释里的不平衡 `}` 致 struct 体截断、字段全漏假绿；词法掩码根治 |

---

## 1 上轮半成品证伪：useSessionTimeout 登出单飞闸（假缺陷 + 假测试）

### 1.1 半成品声称的缺陷
`handleLogout()` 里 `ElMessageBox.close()` 会用 `'cancel'` **reject** 仍挂起的 confirm promise
（`messageBox.mjs:54`），触发 `handleWarning.catch → handleLogout` 重入 ⇒ 两次 `logOut()`。
半成品加 `loggingOut` 单飞闸 + 一条用 mock 注入 `close()→rejectConfirm('cancel')` 的测试。

### 1.2 主审回码取证 + 对照探针（证伪）
回码 Element Plus `2.14.3` 真实源码：
- `MessageBox.close()` → 遍历 `vm.doClose()` → `doClose()` 内 `if (state.action) emit('action', ...)`；
- `state.action` 默认为 `""`（空字符串，falsy），只在用户**真实点击** Cancel/OK 的
  `handleAction` 里被赋值；外部 `close()` 不设置它 ⇒ **不 emit action** ⇒ promise 既不 resolve
  也不 reject，保持 `pending`；
- `onAction` 的 `reject("cancel")` 分支只在 `emit('action')` 真正发生时才走。

**对照探针**（临时文件，跑完即删，正对照已校准）：
```
PROBE_RESULT  settled=pending   （close() 对挂起 confirm，无用户操作）
PROBE_CONTROL settled=reject    （正对照：真实点击 Cancel 按钮 → reject，证明探针装置有效）
```

结论：**`close()` 不会 reject 挂起 confirm**，半成品测试用 mock 编造了真实库不会发生的行为
（AGENTS ⑮「测试夹具谎称已实现」同族）= 假缺陷 + 假测试。按「不允许假功能/mock」铁律，
**撤销整个半成品**（`git checkout --` 两文件），证据备份于根仓 `_b207_reverted_evidence.stdout`（不提交）。

### 1.3 竞态补充核查
真实能触发 `handleWarning.catch` 的只有用户点 Cancel（logoutNow）；此时 `handleLogout` 同步
`clearInterval` 在 `await` 之前，定时器已被清，两次 `logOut` 的可达竞态不成立。无独立价值。

---

## 2 F1（立项后回退）：js_comment 跨行字符串状态丢失

### 2.1 合成假绿可复现（立项依据）
`scripts/lib/js_comment.py` 的 `strip_js_comments_keep_lines` 每行把 `quote` 重置为空，跨行模板串
续行被当新代码行。对照实验（完整判据链 `scan_text`）：
```
单行模板串 `x let hit=-1; y` + check(hit>=0)  → ge-zero=1（正确报）
跨行模板串续行 let hit=-1 + check(hit>=0)     → ge-zero=0（假绿：真断言被错误豁免）
```
根因：续行的 `let hit = -1;` 以行首声明形状被 `_negative_capable_names` 误登记为"可为负"来源。

### 2.2 修复尝试与回退（净收益为负，如实记录）
先尝试「加 `mask_multiline_string_content` 参数，跨行续行字符串段掩码为空格」，并连带改
两个调用方（`e2e_assertion_scan`、`e2e_flag_discipline`）。selftest + 合成对照全过。
但**真实树 strict 门禁 `assertscan` 由基线 0 → 2 处假红**（`deep-e2e.mjs:9924 stepbyList.total`、
`main.mjs:15950 baseTotal`）。主审定位：掩码状态机不认识 JS **正则字面量**里的引号
（如 `/target\s*:\s*['"]es2020['"]/` 的 `'` 被当字符串起始且行内不闭合），导致 quote 状态
从某行起"卡住"，其后整段真实代码（`baseTotal` 声明等）被误掩码 ⇒ 真豁免信号丢失 ⇒ 假红。

**决策：回退 F1 全部改动**（含两个调用方），验证 `assertscan` 回基线 0。
理由：合成假绿在真实树无对应 victim（取证未发现跨行模板串续行伪声明的真实案例）；
掩码方案修好合成假绿却引入真实假红，净收益为负。按「修一处不能引入新假红/假绿」纪律不落地。
**残留风险登记**：跨行字符串状态机 + 正则字面量识别仍是潜在面，留给后续专门轮次带完整
JS 词法（含正则字面量）再修，不在本轮用半成品方案占坑。

---

## 3 F2（落地）：placeholder_flag_scan 生产码截除刀口单源化

- **文件**：`scripts/placeholder_flag_scan.py`
- **缺陷**：`production_lines` 遇 `line.lstrip().startswith("#[cfg(test)]")` 无条件 `break`。
  对**声明形** `#[cfg(test)] mod tests;`（其后合法跟生产码）会把整段生产码吞掉——这是
  `scripts/prod_face.py::_shape_after_attr` 早已修掉并单源化的退化形态（b71/b89 同族）。
  真实树 `handler/mod.rs` 等大量 `mod.rs` 命中该形状，只是恰好生产 `pub mod` 行不含占位
  常量才未暴雷（留洞纪律：刀口歪就必须修，不依赖"恰好没人这么写"）。
- **修复**：① 新增 `sys.path.insert` + `from prod_face import prod_spans, in_prod`；
  ② `production_lines` 改为 `[line for i,line in enumerate(lines) if in_prod(spans,i)]`，
  删除本地 break 副本；③ 抽 `production_lines_from_text(text)` 纯函数供 selftest 注入；
  ④ selftest 加两条双向夹具（声明形之后的生产常量必须仍被抓 / 测试块内常量必须被剔）。
- **验证**：selftest 19 条双向全过（含 2 条新增），`--gate` 真实树 435 文件 0 违规、EXIT=0。
- **双向变异实证**：修复版含声明后的 `email_enabled`=True，回退 break 版=False。

---

## 4 F3（落地）：config_parity 花括号配对与注释剥离词法化

- **文件**：`scripts/config_parity_scan.py`
- **缺陷**：`split_structs` 逐字符裸数 `{`/`}`，doc 注释里的不平衡 `}`（如 `/// 见 } 分支`）
  或字符串里的 `{` 被当结构边界，导致 struct 体提前截断、字段全漏 ⇒ 配置漂移假绿。
  另 `struct_fields` 用正则剥注释，只处理整行 `//` 与块注释，行尾 `//` 注释残留吞字段。
- **修复**：① 新增纯函数 `mask_comments_and_strings(text, mask_strings=True)`——最小 Rust 词法，
  处理行注释/块注释（跨行）/普通字符串/字符字面量/原始字符串，内容替换为空格保列宽行号；
  `mask_strings=False` 时只剥注释保字符串（供默认值解析）。
  ② `split_structs` 在掩码视图上做括号配对，body 仍从**原文**截取（保字段文本给下游）。
  ③ `struct_fields` 注释剥离改用该词法视图（mask_strings=False），连带修行尾 `//` 吞字段问题。
  ④ selftest 加 2 条夹具（注释/字符串内不平衡括号不截断 + 相邻 struct 各自闭合反向正控）。
- **验证**：selftest 48 条双向全过（含 2 条新增），`--gate` 真实树 30 struct/147 键 0 漂移、EXIT=0。
- **双向变异实证**：修复版三字段全在=True，裸数括号回退版=False。

---

## 5 同类横向检索（全局铁律强制，一处修必连带）

| 修复项 | 检索键 | 四维度命中点与逐点判定 |
|---|---|---|
| F1（已回退） | `strip_js_comments_keep_lines` | ①同一判据：两调用方 `e2e_assertion_scan`/`e2e_flag_discipline` 均已尝试连带（随 F1 一并回退）；②同一入口：见下"正则字面量"维度；③渲染分支：N/A（脚本）；④共享工具调用方：全仓 grep 仅此 2 处，无遗漏。附：掩码引入正则字面量假红 ⇒ 反向证明方案不安全，回退。 |
| F2 | `#[cfg(test)]` 截除 / `prod_spans` | ①同一判据：`dialect_audit`(strip_comments)、`iflet_ok_scan`/`rust_hygiene_scan`(prod_spans) 已单源；②同一入口：`pg_placeholder_scan.prod_view` 表面同类但**语义不同**——它依赖"遇 cfg(test) 截断到文件尾"吞噬 `local_store.rs` 后半段裸 `#[tokio::test]` 函数（不在 `mod tests` 块内、prod_spans 认不出）；实测改用 prod_spans 反致 1 处测试夹具假红，**判定不改并回退**（返工已还原）；③渲染分支：N/A；④共享工具：`prod_face.prod_spans` 全部调用方已核，无遗漏。 |
| F3 | 裸数花括号 / 弱注释正则 | ①同一判据：`dialect_audit._match_brace`(已有 in_str 词法)、`e2e_assertion_scan._call_args`(已处理模板 `${}`)、`sensitive_route_audit`(b200/b204 已裁决) 均有保护；`struct_fields` 同文件的行尾 `//` 弱点**已连带修复**；②同一入口：`split_structs` 唯一；③渲染分支：N/A；④共享工具：新词法仅本脚本用，无外部调用方。 |

**结论**：F2/F3 的同类点已全扫；F1 因方案不安全整体回退；`pg_placeholder_scan` 经对照实验判定为
"同入口不同语义"故不改（有实证，非漏改）。

---

## 6 变化面验证（本轮增量，非第十轮）

- **门禁子集**（受影响 8 把）：assertscan / assertscansynth / placeholder / placeholderbg /
  cfgparity / cfgparitygate / flagsynth / flagdisc —— 全 PASS（8/8）。
  （中途 F1 掩码方案导致 assertscan 由基线 0→2 假红，回退 F1 后恢复 PASS。）
- **全量门禁套件**（改共享扫描工具按 b203 教训跑全量级联）：
  **PASS 102 / FAIL 0 / UNRUN 9**（111 把，722s）。9 把 UNRUN 全为环境缺位
  （libtest/actgate/perfthrottle 需 redis/docker、helmmatrix/nginx 需 docker）或并行跑批时
  读运行库不可信（backendlog/operlog/endpcov/clickfail），与 b206 基线一致，**无真红**。
  `GATES_EXIT=1` 源于 UNRUN 非零（非 FAIL），历史惯例如实登记不强改。
  本轮未改 axum/vue 源码，UNRUN 的浏览器/libtest 套件不覆盖变化面。
- **vue-tsc**：EXIT=0（本轮未改前端源码，保险跑，类型债 0）。
- **EOL gate**：PASS（eolsynth / eolcheck）—— 改动的两个 .py 保持 LF。
- **后端 cargo**：本轮未改 axum 源码，不重跑。
- **悬挂提交**：三仓审计无新增不可达提交（vue 13 枚均历史归档 lint-staged WIP，全在基线内），
  无需合并处理。三仓无 stash。

---

## 7 提交与终态

- **根仓提交**：fix `8c5dbc7`（F2/F3 两脚本） + docs `b04a8d1`（本台账）。
- **子模块**：axum / vue 本轮均无源码改动，gitlink 保持 `9b60c02` / `db10803` 不变。
- **工作区**：三仓 tracked 干净（未跟踪 `_b*.stdout` 为门禁过程日志，历史惯例不提交）。
- **未落地项**：F1（js_comment 跨行状态 + 正则字面量）整体回退，残留风险登记在 §2，
  留后续专门轮次带完整 JS 词法再修；`pg_placeholder_scan.prod_view` 经对照判定同入口
  不同语义（§5），不改。前端 WS 双事件并发观察项（§0）不立项。

