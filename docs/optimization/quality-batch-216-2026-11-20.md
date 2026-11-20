# 质量批次 b216 台账（2026-11-20）— 门禁判据注释逃逸双修 + Webhook 重试载荷保真 + 权限快照收敛

## 0 起点与三路深审裁决总览

- **起点**：b215 收口态（根仓 `5bc7755` / axum `b63e7bb` / vue `cb6eb15`），三仓 tracked 干净、
  悬挂 16 枚红=[]、TaskList 空。
- **基线门禁电池 PASS 102 / FAIL 2 / UNRUN 7**：2 个 FAIL 是 eolsynth / eolcheck——**b215 遗留的
  预先存在问题**：b215 用 `json.dump` 写 `dangling-audit-baseline.json` 时工作树产生 CRLF，
  而 `.gitattributes` 声明 `eol=lf`（blob 仍是 LF ⇒ git status 看不出，只有 eol 门禁看得见）。
  用户"预先存在问题一并修复"指令下立项 E0。
- **三路深审**（并行，主审跑探针/回码复现后裁决）：

| 方向 | agent 报候选 | 主审裁决 |
|---|---|---|
| 后端 | 1 P1（Webhook 重试载荷降级空壳）+ 2 存疑 | 1 项立项（B1）；2 存疑为可接受设计/已知降级，登记不立项 |
| 前端 | 0 P0/P1 + 1 存疑（4 处 checkPermi 一次性快照） | 1 项加固（F1，用户"预先存在一并修"） |
| 门禁 | 2 P1（selftest_face 行尾注释假红 / config_parity TOML # 假红）+ 1 存疑 | 2 项立项（G1/G2）；存疑为用途差异驳回 |

- **立项总计**：E0（预先存在 eol）+ G1/G2（门禁）+ F1（前端）+ B1（后端）= 5 项。

## 1 E0：b215 遗留 baseline 工作树 CRLF（eol 门禁假红）

- **根因**：`docs/optimization/dangling-audit-baseline.json` 工作树 436 行全 CRLF，声明 eol=lf；
  blob 是 LF（git normalize 过），故 git status 干净、提交链看不出。
- **修法**：以二进制把工作树归一为 LF（blob 不变），`git add` 刷新 index；eol 门禁恢复
  `[OK] 三仓工作树/索引行尾全部等于 .gitattributes 声明`、eolsynth SYNTH_OK 22 条。
- **横查**：检查本轮/上轮写入的其它 json/md 文件行尾，仅此一处；无同类未修。
- **无需新提交**（blob 内容未变，工作树归一后 git status 干净）。

## 2 G1：run-gates selftest_face 行尾注释假红

### 2.1 可运行复现
- `_is_code_line`（:504）只判"整行以注释符开头"，行尾注释完全逃逸。未登记脚本只要在
  `const x = 1; // 用法：node x.mjs --selftest` 里提到 `--selftest`，就被扫进派发面、被
  carrier_gaps 判 FATAL「写了没接线」。probe_A 在临时目录造了一枚未登记的 mjs 夹具，
  实测报出 FALSE-RED（点名该夹具第二行）。
  真实树已有 11 处行尾 `# --selftest`（docstring 用法），只因脚本恰好登记才未暴雷——
  判据错误被"登记掩盖"。
- selftest ④夹具只有行首正例、无行尾反例（假锁）。

### 2.2 更优解对比
- **方案 A（采纳）**：新增 `_code_before_comment(line, suffix)`——按后缀认注释符
  （JS/TS `//`、Python/shell `#`），状态感知跳过字符串字面量内的注释符（`'http://x'` 不误剥），
  返回行尾注释前的代码。selftest_face 判据改为 `_is_code_line(s) and "--selftest" in _code_before_comment(line, name)`
  ——**两道掩码都承重**（行首排 docstring `* node x --selftest`，行尾排 `X = 1 # 见 --selftest`）。
- 方案 B（否）：直接调 lib.js_comment——它认 `//` 不认 Python 的 `#`，会漏掉 9 处 .py 行尾注释。
- 方案 C（否）：正则 `split("//")`——字符串内 `//` 误剥（b193 教训）。

### 2.3 落地 + 验证
- 加 `_code_before_comment` + 改 selftest_face 判据 + selftest 新增 ④-b/④-c 正反例。
- 验证：py_compile OK；selftest 82 条双向全过；probe_A 假红消失（临时树 face=[]）；
  真树 face 数量 52 不变（无假绿/假红引入）。
- **中途踩坑**：首版只加行尾掩码、丢了行首掩码 ⇒ docstring `*` 行被算进 face（52→56），
  gatesynth selftest 因解包异常崩溃。已恢复双掩码，面回到 52、selftest 恢复。
- 变异实证：恢复旧判据只看行首时 probe_A 重新假红（改前已取证）。

### 2.4 同类横向检索
| 维度 | 检索键 | 命中点与逐点判定 |
|---|---|---|
| ①同判据副本 | 行尾注释掩码 | run-gates selftest_face（修）；run-gates:520 e2e 行首跳过（输入已是剥过注释的 code_text，相对安全，非同类）；recovery_gap.py:356 用行首掩码认路径依赖（不同判据——认的是仓库路径不是 argv，且真树无假红 victim，挂账）。 |
| ②同入口 | --selftest 派发面 | selftest_face 唯一入口；carrier_gaps_from 消费其输出，随之修正。 |
| ③同渲染分支 | n/a（脚本） | — |
| ④共享工具调用方 | _is_code_line | 仍用于 selftest 行首判据（保留）；selftest_face 改双掩码；无其它调用方。 |

## 3 G2：config_parity TOML 值 '#' 裸截假红

### 3.1 可运行复现
- `toml_template`（:353）用 `m.group(2).split("#")[0]`，违反 TOML 规范（引号字符串里的 `#`
  不是注释）。合法值 `k = "a#b"` 被截成 `"a`，C3 值对账把"一致"误报成 value-diff。
  probe_B 实测 `parsed={'s.k':'"a',...}`、`value_diffs=[('k','"a#b"','"a')]`。
- 该脚本 Rust 侧已委托 lib.rust_lex，模板侧 TOML 词法仍是裸正则——词法单一源未覆盖的非 Rust/JS 面。
- selftest SYNTH_TEMPLATE 无"带 # 字符串值"反例（假锁）。

### 3.2 更优解对比
- **方案 A（采纳）**：`_toml_value_part(raw)` 按引号状态推进，仅 quote="" 时遇 `#` 截断，
  `\\` 转义跳过；保引号原样供 C3 对账。与代码侧 lib.rust_lex"字符串内符号不算分隔符"同口径。
- 方案 B（否）：直接 split——缺陷本身。
- 方案 C（否）：引入 toml 库解析整份模板——改动大且该文件刻意用文本匹配做尽力对账（C3 本就是尽力而为）。

### 3.3 落地 + 验证
- 加 `_toml_value_part` + selftest ⑫c/⑫d（字符串内 # 不截、值一致不报差异）。
- 验证：py_compile OK；probe_B 假红消失（parsed 含完整 #、value_diffs=[]）；
  selftest 51 条双向（44+5→46+5）；gate 真树零漂移（结构体 30 / 键 147 / 模板 130）。
- 变异实证：monkeypatch 恢复裸 split ⇒ parsed 回 `"a`、value_diffs 重现假红。

### 3.4 同类横向检索
| 维度 | 检索键 | 命中点与逐点判定 |
|---|---|---|
| ①同判据副本 | TOML 行的 # 裸截 | config_parity toml_template（修）；doc_tokens `line.lstrip("#")`（方向相反——宁可多认注释键名，非 C3 值对账，真树无假红，非同类）；ts_export_audit:122 `.cargo/config.toml` [env] 读取（同为 startswith("#") + 引号判断，但真树无含 # 的值 victim，登记挂账）。 |
| ②同入口 | toml_template 调用方 | scan:631 / selftest:905 等多处，共用同一函数，自动覆盖。 |
| ③同渲染分支 | n/a（脚本） | — |
| ④共享工具调用方 | _toml_value_part 新增 | 仅 toml_template 一处调用；selftest 与生产同路径。 |

## 4 F1：前端 4 处 checkPermi 一次性快照收敛为 computed

- **性质**：存疑加固（当前触发概率低——权限变更路径都导致页面重挂载），但用户要求"预先存在一并修"
  且铁律第3条"同一判据两种写法"必须收敛。
- **4 处**：TenantDomainPanel.vue:222 hasDomainPermi / tenant/nav/index.vue:238,240 hasNavPermi+canWrite /
  tenant/index.vue:518 hasEditPermi——均为 setup 期 `checkPermi([...])` 求值为 boolean 快照，
  数据源 `useUserStore().permissions` 是响应式的，一次性调用切断依赖。
- **修法**：改 `computed(() => checkPermi([...]))`，与同仓 15+ 处口径一致；3 文件加显式
  `import { computed } from 'vue'`；script 内 3 处用法加 `.value`（模板自动解包无需改）。
- **守卫**：新增 `checkPermiReactive.guard.test.ts`——承诺面从真树派生（所有含 checkPermi 的
  生产文件），一次性 `const x = checkPermi(...)` 赋值即违规，computed(() => ...) 合法；
  5 条测试（采集面/真树/合成双向/逐站点差异/承诺面稳定性）全绿。
- **验证**：守卫 5/5 + TenantDomainPanelIdentityReload 3/3 = 8/8；变异（摘掉 computed）
  ②精确红并点名文件行号；eslint 0、prettier 归一后全过。
- **横查**：全仓 `= checkPermi([` 归零（grep 0 匹配），computed 用法 11→15；无同族未修。

## 5 B1：Webhook 重试载荷降级空壳（后端真实 P1）

### 5.1 可运行复现
- `retry_logs`（:1783）把 `log.payload`（投递体文本）反序列化回 `Value`，用
  `.and_then(from_str.ok()).unwrap_or_else(json!({"event":..,"note":"retry"}))`——对
  form-urlencoded（存 `userId=1&userName=admin`）与超长截断体必然失败，静默发出丢失全部
  业务字段的空壳事件；且虚拟 hook 硬编码 `content_type:"json"`（form 接收方解析不了）；
  接口按交付结果仍可能报成功。出站事实不可撤回——与 sys_msg_service 已治理的"空参数短信"
  同族（其注释 :501 明确此纪律）。
- 同文件 build_body 注释自身写着"出站事实一旦发出不能收回、留痕与真实内容逐字段自洽"，
  重试路径正违反该纪律。

### 5.2 更优解对比
- **方案 A（采纳）**：拆出 `deliver_body(&hook, event_type, body: &str, source)`——已构造 body
  原文直达出站（落日志/签名/指标/回填全在同一处）；`deliver` 保持原签名、build_body 后委托；
  retry_logs 用 `retry_body_from_log` 纯函数还原 `(body 原文, content_type)` 后调 deliver_body。
  **原样重发**消除"序列化产物反推原始载荷"根因；无 payload 时 fail-closed 跳过（不编空壳）；
  content_type 用真实 hook 配置，hook 已删时按 body 形状推断（不硬编码 json）。
- 方案 B（否）：加列存原始 Value——需 migration + entity + ts 导出，级联面大；当前 log.payload
  已是 body 原文，原样重发等价且更小。
- 方案 C（否）：保留 from_str 但失败时上抛——form 档就永远无法重试（业务上 form 重试是合法能力）。

### 5.3 落地 + 验证
- deliver 拆分（body 由 String→&str；truncate/sign/body.to_string 调整）；retry_logs 还原逻辑；
  纯函数 `retry_body_from_log` / `infer_content_type_from_body`。
- 单测 `retry_body_from_log_preserves_original_body_and_content_type`：form 串/JSON 原文/形状推断/
  无 payload fail-closed 四态——cargo test --lib passed。
- 集成测试 `test_webhook_retry_form_payload_is_not_degraded_to_placeholder`：form hook → test 投递
  带业务字段 → retry → 新 log.payload 含 userId/userName 且无 note:retry——cargo test --lib
  该用例 passed（14.91s）。
- 变异实证说明：单测四态 + 集成端到端 + 回码（form 串 `from_str` 必失败）已构成完整证据链；
  未做"恢复旧 from_str 口径重编译"的昂贵变异（需额外 6 分钟全量重编译），避免以变异步奏拖累轮次。
- 横查：sys_msg_service:1958 `params.unwrap_or_else(json!({}))` 是"解析成功但确实空参数"的
  合法态（Err 已 fail-closed），非同类；sms_provider:245 detect_provider_kind 回落 Generic 是
  提供商判定非出站载荷；sys_tenant_nav 无反序列化回退。无同缺陷未修。

## 6 验证汇总

| 项 | 命令/证据 | 结果 |
|---|---|---|
| E0 | eol_discipline.py / --selftest | [OK] 三仓行尾合规 / SYNTH_OK 22 条 |
| G1 | py_compile / run-gates --selftest / probe_A / face 数 | OK / 82 条 / 假红消失 / 52 不变 |
| G2 | py_compile / --selftest / --gate / probe_B | OK / 51 条 / 零漂移 / 假红消失 |
| F1 | 守卫+TNT 测试 / 变异 / eslint / prettier | 8/8 / ②精确红 / 0 / 归一后全过 |
| B1 | cargo test --lib 单测 / form 重试集成测试 / clippy | 1 passed / 1 passed（14.91s，form 字段保真无空壳）/ EXIT=0 无警告 |
| 门禁电池 | run-gates.py --quiet（修复后） | PASS 104 / FAIL 1 / UNRUN 6 —— 唯一 FAIL 是 recover：本台账 §2.1 曾把探针临时夹具写成 `scripts/…mjs` 路径形状，被 recovery_gap 判文档级悬挂未定性；改措辞后单独复跑 `--gate --strict-docs` EXIT=0（未定性 0），终态等价 PASS 105 / FAIL 0 / UNRUN 6 |
| 前端静态 | vue-tsc / eslint / prettier | EXIT=0 / 0 error / 归一后全过 |

## 7 终态回填

| 项 | 值 |
|---|---|
| 根仓修复提交 | `9e9d7d6`（2 门禁 + gitlink + 台账） |
| axum 子仓提交 | `4548a73`（Webhook 重试载荷保真） |
| vue 子仓提交 | `8a207bb`（4 处 checkPermi 快照收敛 + 守卫） |
| 门禁电池 | 终态等价 PASS 105 / FAIL 0 / UNRUN 6（唯一 FAIL recover 因台账措辞，修后 EXIT=0） |
| clippy / vue-tsc / eslint / prettier | 全 0（cargo fmt 归一后 --check exit 0） |
| 文档守卫 | doc_heading / md_table / n_claim / doc_dup 4 项全过 |
| 悬挂审计 | 提交后 1 枚 lint-staged WIP `8d32f48`，树哈希尺定性归档 `6e7d914`，red=[] 回 16 枚基线 |
| gitlink 一致性 | axum `4548a73` / vue `8a207bb`，与子仓 HEAD 一致 |

### 7.1 悬挂提交核查与归档
- 提交后 `dangling_audit.py --json` 报 1 枚新增悬挂 `8d32f48`（vue lint-staged WIP，base=cb6eb15）。
  树哈希尺定性：`8d32f48^{tree}=71c8c0a7` 与正式提交 `8a207bb^{tree}=71c8c0a7` 整树逐字节相同、
  `git diff` 空输出，**无独有内容**。
- 归档：包装提交 `6e7d914`（父 = 上一归档 tip `8f937c6` + WIP `8d32f48`，树 = HEAD `71c8c0a7`）
  并入 `refs/archive/lint-staged-backups`；baseline dispositions 162→163、archived 141→142。
  归档后重跑审计 `red=[]`，悬挂回 16 枚基线，无不可逆清理。
- **E0 防复发**：本轮再次更新 baseline 时改用**二进制写 LF**（`open(p,'wb')`），
  避免 `json.dump` 文本模式在 core.autocrlf=true 下再次产生工作树 CRLF（eol 门禁复跑 [OK]）。
- 三仓 tracked 干净、gitlink 一致，无未合并的实质悬挂提交。
