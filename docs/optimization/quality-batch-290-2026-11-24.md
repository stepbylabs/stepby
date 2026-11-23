# 质量优化台账 b290（2026-11-24）

## 1 起点与基线

- 起点：根仓 `446b523` / axum `68b3778` / vue `931e99a`（b289 终态，三仓干净、gitlink 一致）。
- 本轮性质：**三路限时深审（15 tool turns）+ 主审独立回码 + 2 项落地**（键盘可达性 / 零容忍门禁判据）。
- 全量断面 b286（第 59 轮），本轮第 61 个质量轮、变化面轮，只测变化面。
- 悬挂：22 枚全在基线，无新增。
- 深审回读：后端全证伪（配置缺省保守态、导入逐行校验、分页饱和钳制、正则编译期常量）；
  前端 2 高置信（popover/dropdown reference 键盘不可达）成立；门禁 1 高置信（iflet 判据漏
  turbofish/path）成立。主审独立回码 8 方向（b289 落地/布尔语义/SCIM active/i18n 动态键/
  数值窄化/文档基线/日志读取/权限铁律/配置校验）全干净。

## 2 复核方法（深审项一律回码坐实）

- 深审候选逐条回码；两处成立项均带四维度横查 + 变异实证，且都"修一类而非修一处"。
- 深审夸大实证：门禁候选「变异夹具同源假绿」经主审独立核查——`doc_baseline` 的 Δ 由期望值
  反推且有 `avoid` 避让逻辑、`.generatedAt` 是落盘时刻（:294 明确豁免）、`a11y.fail` 由
  `doc_baseline_check.py:59` 钉住，描述与真码不符，不立项。

## 3 逐项落地与四维度横查

### 3.1 键盘可达：role=button 容器的 Enter/Space 激活（P2，前端深审）

**缺陷**：`ErrorMonitor/index.vue:13` 的 popover reference 是 `div[role=button][tabindex=0]`，
却写 `@keydown.enter.prevent`（无表达式）——只阻止默认、按 Enter 无动作；键盘用户聚焦后按键
打不开错误面板。同族：`Navbar.vue:41/76/154` 的收藏夹/最近访问/头像 `el-dropdown` reference
同样是 `div[role=button][tabindex=0]` 无键盘处理器——按 Enter 打不开下拉菜单。

**更优方案（修一类）**：
1. 共享工具 `utils/keyboard.ts` 新增 `activateDecorativeByKeyboard(e)`：Enter/Space 派发一次
   `click`，让键盘与鼠标走**同一条** Element Plus trigger 路径（不用 v-model 另开一个开关打架）；
   对原生 button/a/input 不派发（浏览器自带激活，重复会触发两次）、IME 组合态 Enter 不派发。
2. 4 处站点（ErrorMonitor 1 + Navbar 3）统一绑定 `@keydown.enter/space.prevent="activateDecorativeByKeyboard"`。
3. **守卫采集面扩展**（这是根因）：`a11yClickTarget.guard.test.ts` 原口径只扫"显式挂 @click"
   的元素，而 el-popover/el-dropdown 把 click 绑在 reference 上、模板看不到 @click ⇒ 整族逃逸；
   且 `hasActivationKeyHandler` 只看修饰键名、不看处理器体 ⇒ `@keydown.enter.prevent`（空体）
   被判"键盘已可达"。修：采集面纳入"role=button/link + tabindex 的容器"、并要求处理器体非空。

**四维度横查**：
- ①同一判据（role=button 容器键盘可达）：全树 59 处 role=button，扩展采集面后非原生可聚焦
  容器全部有键盘激活（点击站点 918→922、容器 62→66、违规 0）✓
- ②同一入口（popover/dropdown reference 隐式 click）：含 #reference/el-dropdown 且 role=button
  且无 keydown 的文件 0 处（4 处全修）✓
- ③同一渲染分支（activateDecorativeByKeyboard 调用方）：8 处（ErrorMonitor 2 + Navbar 6），
  共享函数单一事实源 ✓
- ④共享工具 keyboard.ts：`isImeComposing`/`isEditableTarget` 等既有 7 个调用方未改，只新增函数
  无级联 ✓

**证伪测试**：keyboard.test.ts 4 条（div 派发一次 click / 原生元素不派发 / IME 组合态不派发 /
无 currentTarget 不抛）；a11yClickTarget 合成夹具 2 条（空体 enter/space 必抓）。
**变异实证**：去掉 Navbar:41 键盘激活 → 守卫精确点名 `Navbar.vue:41 缺 @keydown.enter`，还原绿。

### 3.2 iflet_ok_scan 零容忍门禁漏判合法 Rust 限定形态（P2，门禁深审）

**缺陷**：`scripts/iflet_ok_scan.py` 的 `IF_LET`/`LET_OK`/`CHAIN` 正则只认裸 `Ok(`，
而 `if let Ok::<_, E>(v)`（turbofish）与 `if let Result::Ok(v)`（路径限定）语义完全相同、
吞 Err 的缺陷也相同——这两族合法 Rust 写法整族逃逸零容忍门禁（实测 5 种形态 3 种漏判）。
当前真树 0 处，但与 b152 补 `else if let`/链式分支先例同类：零容忍门禁不因"今天没有"留洞。

**修法（单一事实源）**：抽 `OK_HEAD = (?:Result::)?Ok(?:::<[^>]*>)?` 片段，三个正则统一复用，
覆盖裸/turbofish/路径/两者兼有四种形态；selftest 补 3 条 b290 正控（26→29 条双向）。
**四维度横查**：
- ①同一判据：`rust_hygiene_scan.py:20-22` 明确把 silent_iflet 交给本脚本单源判定，
  `prod_face.py` 只提供采集面不含判据副本——无同族漏网 ✓
- ②同一入口：run-gates 的 `iflet`/`ifletsynth` 两把门禁消费本脚本 ✓
- ③同一渲染分支：无（静态判据）。
- ④共享工具调用方：无脚本 import 本模块判据，独立脚本 ✓

**证伪测试**：8 种形态实测全命中；**变异实证**：OK_HEAD 退回裸 `Ok` → 3 条 b290 夹具精确
转红，还原 29 条全过。

## 4 证伪与不立项

| 候选 | 来源 | 判定 | 理由 |
|---|---|---|---|
| 配置缺省静默填默认值 | 后端深审 | 证伪 | 配置缺省一律取保守态/关闭态，deny_unknown_fields 刻意不用（存量兼容，config_paths.rs:17） |
| 导入 JSON 字段容错 | 后端深审 | 证伪 | 导入逐行校验、错误进 error_list，无静默默认值 |
| 整数/浮点边界 | 后端深审 | 证伪 | 分页 saturating_mul + min(i64::MAX) 单一事实源；正则全编译期常量 |
| i18n 动态键缺翻译 | 主审独立 | 证伪 | HeaderSearch group 值域 {user,role,dict} 与两语 locale 完全一致 |
| SCIM active 缺省 | 主审独立 | 证伪 | create 缺省 true 合 RFC，PUT 全量语义，PATCH 是另一函数 |
| 文档派生值漂移 | 门禁深审 | 证伪 | a11y.fail 由 doc_baseline:59 钉住、generatedAt 明确豁免 |
| e2e/守卫共享状态污染 | 门禁深审 | 证伪 | 真树临时目录均 finally rmtree，无残留 |

## 5 验证汇总

| 项 | 命令 | 结果 |
|---|---|---|
| 前端类型/lint/格式 | vue-tsc / eslint / prettier | 0 / 0 / 全合规（keyboard.test.ts CRLF 已归一 LF） |
| 前端单测 | `vitest run a11yClickTarget.guard.test.ts keyboard.test.ts` | 23/23 PASS |
| a11y 守卫变异 | 去 Navbar:41 键盘激活 | 精确点名 Navbar.vue:41，还原绿 |
| iflet 门禁 | `--selftest` + 真树 | 29 条双向 + 真树 0 站点 |
| iflet 变异 | OK_HEAD 退回裸 Ok | 3 条 b290 夹具转红，还原绿 |
| 门禁变化面 | iflet/ifletsynth/docnum/dupdoc/cicheckout/cilock | 9/9 PASS |
| 文档守卫 | heading / md_table / dup / n_claim / entry_glue / doc_baseline | 6 把全 PASS |
| eol | `python scripts/eol_discipline.py` | 归一后 OK |

## 6 终态回填

- **落地 2 项**：① 键盘可达共享工具 + 4 站点修复 + 守卫采集面扩展（vue 5 文件）；
  ② iflet 零容忍门禁限定形态判据（iflet_ok_scan.py）。
- **未跑全量**：变化面轮，全量断面仍 b286。
- **提交**：根仓（台账 + iflet 守卫）+ stepby-vue（键盘可达）。axum 零改动（68b3778）。
- **悬挂**：vue 提交若产生 lint-staged WIP，验证树哈希=HEAD 空 diff 后归档 + 逐枚证据。
- **门禁数**：122 不变（本轮无新增门禁）。
