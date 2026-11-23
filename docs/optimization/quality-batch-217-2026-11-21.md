# 质量优化台账 b217（2026-11-21）

> **⚠️ 一号两账辨析（b278 补记）**：本台账批次号 `b217` 与 `quality-batch-217-2026-11-20.md`（起点 `504d302`，主题 stripTests/PATCH/iflet 假绿 + 前端竞态）**重号**，两者立项清单完全不同。本份起点为 `cb35bbf`，主题 G1 词法 / G2 TOML / G3 CJK / F1 水印 / F2 脱敏 / A1 字段长度 / B1 钉钉——**源码注释中的 `b217 F1/F2/A1/B1/P2-1` 均指本份**。成因是历史 compaction 期编号混乱（本应顺延为 b227，故 `quality-batch-270` 中"b227 号段不存在"的陈述与此一致）；因引用面广不重命名，在此显式辨析以免取证迷路。

## 1 起点与基线
- 起点：根仓 `cb35bbf` / axum `87176f4` / vue `43b418a`，三仓 tracked 干净、gitlink 一致、悬挂 red=[]、eol 合规。
- 门禁基线：`_b217_baseline_gates.log`（后台运行中，结果待回填）。
- 深审方式：四路并行（后端 / 前端 / 门禁工具链 / 架构跨端），全部要求回码验证 + 可运行探针复现，主审逐条复核。

## 2 立项清单（主审复核后裁决）

| 编号 | 级别 | 问题 | 复现证据 |
|---|---|---|---|
| G1 | P1 | run-gates `selftest_face` 只认行首注释，Python 多行 docstring / JS 跨行模板续行里的 `--selftest` 逃逸成假 FATAL；`_code_before_comment` 不认反引号（模板串 `//` 误剥真派发） | 主审探针 `b217_gate_probes.py`：docstring 第 3 行被计入 face 并触 carrier_gaps FATAL；反引号行 code 视图被截为 `const base = \`http:` |
| G2 | P1 | config_parity `toml_template`/`toml_sections` 段正则要求行尾 `]`，`[scim] # 注释` 段被整段漏识⇒段级 missing-section + 键级 template-only 双假红；ts_export_audit `[env]` 同族 | 主审探针：`[scim] # identity` → sections=set()、keys 丢段前缀，reconcile 报 2 处假红 |
| G3 | P1 | n_claim_check `NKEY_RE` 用 `\b`，Python `\w` 含 CJK，`N-11未开工`/`第N-11项未开工` 采不到编号⇒声明矛盾漏报（假绿）；config_structure_audit 批次号 `\b` 同族 | 主审探针：`N-11未开工`→set()、`N-11 未开工`→{11}，同一事实仅排版不同结论相反 |
| F1 | P2 | 水印指令 canvas 画 PNG 写死颜色，挂载时读一次 CSS 变量，切主题不重绘⇒暗色背景下深水印不可见，防截图泄露静默失效（非 ECharts 的暗黑冻结新形态，无 guard） | 回码：`watermark.ts:31-38/67` 颜色入 canvas，`layout/index.vue` watermarkValue computed 不含 isDark |
| F2 | P2 | desensitize 指令 hover `title` 只在 `beforeMount` 用 `i18n.global.t()` 求值一次，切语言停在旧语言（指令写 DOM 属性的 i18n 冻结新形态，六种既有形态不覆盖） | 回码：`desensitize.ts:107` beforeMount 设 title，updated 不刷新 |
| B1 | P2 | 钉钉加签 URL 硬编码 `&` 拼 `timestamp`/`sign`，webhookUrl 不带 query 时参数拼进 path⇒投递必失败 | 回码：`im_robot_provider.rs:96-99`，配置层只做 SSRF 校验不保证带 `?` |
| A1 | P1 | 前后端校验口径系统性漂移：`nick_name`/`dept_name`/`role_name`/`menu_name` 后端 garde min=2，前端只 required⇒1 字前端过后端 400；`userName` 后端 max=30，前端 rule/文案 max=20（前端内部 20 vs maxlength=30 自相矛盾） | 回码双端：`sys_user_service.rs:209-212` vs `UserFormDialog.vue:307-311`、i18n `between 2 and 20` |

### 存疑挂账（本轮不动，理由记录）
- **F3**（前端 desensitize `data-value` 把完整手机号写进 DOM 属性，绕过"原文仅在内存"契约，e2e 依赖该属性取原文比对）：修它必须同步改造全量 e2e 取样（改为从拦截的 API 响应取原文），本轮按约定只测变化面、不跑全量 e2e，无法证伪改造正确性。登记后续批次处理，须与 e2e 全量轮同步。
- **B-ak**（AK 签名 `string_to_sign` 只含 path 不含 query，协议上无法防 query 篡改）：当前 AK 保护端点仅 `GET /open/v1/profile` 无敏感 query，无实际绕过点；协议文档明确写 PATH 属有意取舍。新增带 query 的 AK 端点前再纳入。
- **B-login**（登录名 create 宽松 / import 严格 `^[a-zA-Z0-9_]+$` 口径不同）：可能有意（手工建号宽松、导入严格），需产品口径确认，避免擅自收紧破坏现存中文登录名。

## 3 逐项修复与同类横向检索

> 每项落地即触发一次四维度横查（同一判据 / 同一入口 / 同一渲染分支 / 共享工具全部调用方），
> 发现同类一并修复。起点基线 `_b217_baseline_gates.log`：PASS 101 / FAIL 0 / UNRUN 10（UNRUN 均为
> 环境缺位 redis / docker / 在线服务，非回归）。

### G1 门禁 selftest_face 跨行假判（P1）

- **根因**：`_code_before_comment`（b216 加）逐行重起 quote、只认行尾注释，不认反引号/三引号/
  块注释。可运行探针 `_b217_probe_g1.py` 改前实测三缺陷：① Python `"""` docstring 续行的
  `node x --selftest` 被当真派发→假 FATAL；② JS 反引号模板续行同族假 FATAL；③ 反引号内
  `const base = \`http://x\`; if(…'--selftest')` 的 `//` 被误剥→同行真派发丢失→假绿。
- **更优方案**（否定"逐行再打补丁"）：引入**跨行词法状态机** `_selftest_line_view`
  （`py_triple`/`js_block`/`js_template` 三态逐行推进）作为判 `--selftest` 派发的唯一实现，
  `_code_before_comment` 与 `selftest_code_views` 都委托它，杜绝第二份漂移。与通用
  `lib/js_comment.py` 分工明确（那份保留模板内容供取数，这份折叠模板内容供派发判定）。
- **落地**：`scripts/run-gates.py` 新增 `_new_lex_state`/`_selftest_line_view`/`selftest_code_views`，
  `selftest_face` 改用跨行视图；selftest 加 ④-d/e/f/g 四条双向夹具。
- **四维度横查**：
  - 同一判据：`grep '"--selftest" in'` 全仓 10 处均为各脚本**自身 argv 入口**，非扫描判据，判定不同类；
    `_code_before_comment` 唯一调用方 = `selftest_face`（已改）+ selftest（已覆盖）。
  - 同一入口：`selftest_face` 读盘一次→`selftest_code_views` 整段算，无第二入口。
  - 同一渲染分支：无 UI。
  - 共享工具调用方：`selftest_code_views` 被 `selftest_face` + 4 条新夹具调用，全量 gatesynth 已跑。
- **连带修复**：无其它副本；`.release-build/scripts/run-gates.py` 是 2026-10-20 冻结发布快照
  （差 1000+ 行、无本判据），判定不同源不同步（同步会破坏发布确定性）。
- **验证**：`_b217_probe_g1.py` 改后反引号假绿消除、整段复验 docstring/模板续行折叠为空而真派发保留；
  `run-gates.py --selftest` 82→86 条全过。

### G2 TOML 段头带行尾注释整段漏识（P1）

- **根因**：`config_parity.toml_template/toml_sections` 段正则要求行尾紧邻 `]`，
  `[scim] # identity` 整段漏识→段级 missing-section + 键级 template-only 双假红；
  `ts_export_audit.cargo_env_declarations` 的 `line == "[env]"` 同族。
- **更优方案**（否定"两处各改一份正则"）：抽出 `_toml_code_line`（复用已有引号感知的
  `_toml_value_part`）作为段头识别单一事实源，`toml_template`/`toml_sections` 共用；
  ts_export 抽出纯函数 `cargo_env_from_text`，段头先剥行尾注释再判 `[env]`——两侧同源口径。
- **落地**：`scripts/config_parity_scan.py`（+ selftest ⑲c/⑲d，含引号内 `#` 防洗绿正控）；
  `scripts/ts_export_audit.py`（+ selftest `[env] # 注释` 双向）。
- **四维度横查**：同一判据 `grep 'line == "[env]"\|^\\[…\\]$'` 全仓仅此两处，均已修；
  同一入口（模板段/键、cargo env 段）各归一到单一函数；无渲染分支；共享 `_toml_value_part`
  调用方全量 config_parity selftest 53 条已跑。
- **连带修复**：引号内 `#`（`k="a#b" # note`）由同源剥离保证不误截，⑲d 钉住。
- **验证**：config_parity 53 条、ts_export selftest 全过。

### G3 `\b` 对 CJK 假绿（P1）

- **根因**：Python `\w` 含 CJK，`\bN-(\d{1,3})\b` 在 `N-11未开工`/`第N-11项` 的 `1`|`未`
  之间不成立→编号采不到→"声明矛盾"整类漏报；`config_structure_audit` 批次号
  `批[次]?\s*(\d{2,3})\b` 同族（`批次71台账` 漏采）。
- **更优方案**（否定"只在声明侧换边界"）：把边界统一改为前拒字母数字 `(?<![0-9A-Za-z])`、
  后拒数字 `(?![0-9])`，**声明侧与落地侧同源**改，避免"声明采到、落地采不到"的新假绿；
  数字连写不得截断（`N-111` 不被截成 `N-11`）。
- **落地**：`scripts/n_claim_check.py` 的 `NKEY_RE`/`LANDING_HEADING_RE`/`LANDING_ROW_RE` 三处；
  `scripts/config_structure_audit.py` 批次号一处；selftest 加 S12/S12b/S12c + md-title CJK 用例。
- **四维度横查**：同一判据 `grep '\\bN-\|批[次].*\\b'` 全仓仅上述四处，均已修；
  `XXN-11` 前导边界仍拒绝（对比探针验证），无放宽。
- **连带修复**：落地侧标题 `## 2. N-11：` 全角冒号相邻仍采到（S12c 钉）。
- **验证**：对比脚本证伪 CJK 三排版结论一致；n_claim 19 条、cfgstruct 7 类损坏自检全过。

### F1 水印主题切换静默失效（P2）

- **根因**：`watermark.ts` 挂载时把 CSS 变量 `--el-text-color-primary` 画进 canvas PNG，
  切主题（html.dark）不重绘→暗色背景深水印不可见，防截图泄露静默失效；
  `layout/index.vue` 的 `watermarkValue` computed 不含 isDark。
- **更优方案**（否定"改调用方 computed 把 isDark 编进绑定值"）：在**指令内部**挂
  `MutationObserver` 监听 `document.documentElement.class`，暗色态真正翻转时重绘——所有
  `v-watermark` 使用点自动受益，结构上不可能因调用方忘了编 isDark 而漏（修一类而非修一处）。
  只在 dark 态翻转时重绘，避免 View Transitions 频繁改 class 的无谓重画；WeakMap 管理 observer，
  unmounted / 关闭水印时断开。
- **落地**：
  `stepby-vue/src/directive/common/watermark.ts`（`themeObservers` + `attachThemeObserver`）；
  新建 `watermark.test.ts` 3 用例（切 dark 重绘 / 无关 class 不重绘 / 卸载断开）。
- **四维度横查**：同一渲染分支 `grep` 全仓 `v-watermark` 仅 layout 一处（但指令方案覆盖未来所有）；
  同一判据"挂载时读一次 CSS 变量写画布"仅 watermark.ts；共享工具 `resolveWatermarkColor`
  调用方全量 3 用例已跑。
- **连带修复**：无其它主题冻结副本（copyText 事件内求值、permission 指令 display 快照非同类）。
- **验证**：watermark.test.ts 3/3；vue-tsc 0；eslint 0；prettier 合规。

### F2 脱敏 title 语言冻结（P2）

- **根因**：`desensitize.ts:107` 在 beforeMount 用 `i18n.global.t()` 求一次 title，切语言停在旧语言
  （i18n 写 DOM 属性的新形态，六种既有冻结形态不覆盖）。
- **更优方案**（否定"仅在 updated 里刷新"——组件未因切语言重渲染时 updated 不触发）：
  指令内部 `watch(i18n.global.locale.value, refreshTitle)`，stopper 存 WeakMap、unmounted 释放，
  即使宿主组件不重渲染也刷新；六种既有 i18n 冻结形态之外的新副本一并根治。
- **落地**：`desensitize.ts` 加 `watch`/`titleWatchers` + beforeMount 订阅 + unmounted 释放；
  `desensitize.test.ts` 加 F2 用例（切语言 title 变更 + 卸载后停止订阅 + 消息完整恢复不污染）。
- **四维度横查**：同一渲染分支 `grep 'i18n.global.t\|setAttribute'` 全仓指令：
  copyText 是事件回调内求值（非挂载快照）、permission 两指令是权限/尺寸快照（非语言）——判定不同类；
  title 唯一冻结点在 desensitize，已修。
- **连带修复**：无。
- **验证**：desensitize.test.ts 10/10；vue-tsc 0；vitest 全 97/97。

### B1 钉钉加签 URL `&` 硬拼（P2）

- **根因**：`im_robot_provider.rs:96-99` 硬编码 `&timestamp=&sign=`，隐含"webhookUrl 必带 `?`"
  未验证假设；配置层只 SSRF 校验不保证带 query，不带 query 时参数进 path→投递必失败。
- **更优方案**（否定"判断有无 `?` 再选 `&`/`?`"的补丁）：用 `url::Url::query_pairs_mut()`
  按 URL 类型自动选分隔符并对 base64 保留字符做正确 form-urlencode，移除手写
  `encode_base64_for_url`（单一事实源）；非法 URL ⇒ `Err` fail-closed（不 panic、不静默错投）。
- **落地**：`dingtalk_signed_url` 返回 `Result<String,String>`，调用点 `?` 传播；单测新增
  `test_dingtalk_signed_url_without_existing_query`（证伪 B1）+ `..._rejects_invalid_url`。
- **四维度横查**：同一入口 `grep 'format!("…?…\|&timestamp=\|access_token='` 全仓出站 URL：
  sso/oauth 各自构造完整 query 串且有 `?` 字面、非"追加参数到未知形态 URL"——判定不同类；
  `url = "2"` 与 `ssrf::validate_url` 已是现成依赖同源。
- **连带修复**：无其它 provider 有同缺陷（企微不加签、无 query 追加）。
- **验证**：cargo test --lib im_robot_provider 8/8（含 2 新用例）；cargo 编译无警告。

### A1 前后端校验口径系统性漂移（P1）

- **根因**：后端 garde 权威 name 类 2..30 / menu 2..50 / roleKey 2..100，前端各表单 rules
  只 required 或错值：`userName` rule max=20 / 文案"2 和 20" / 模板 maxlength=30 三处矛盾；
  `nickName`/`deptName`/`menuName`/`roleName`/`roleKey` 只 required→1 字前端过、后端 400。
- **更优方案**（否定"逐表单补 min/max 且文案各写死数字"）：新建
  `src/utils/fieldLimits.ts` 作为**单一事实源**，各表单 rules 引用它，i18n 文案参数化
  `{min}/{max}`；再加 `fieldLimits.guard.test.ts` 跨仓解析后端 garde 源码钉住前端常量——
  任一侧改数字守卫即红，结构上不再能漂移。
- **落地**：新建 `fieldLimits.ts` + `fieldLimits.guard.test.ts`（3 腿：L1 常量=后端 garde、
  L2 双向漂移红、L3 i18n 不写死数字）；改 `UserFormDialog.vue`、`dept/menu/role/index.vue`
  五处 rules；i18n zh/en `userNameLength` 参数化 + 新增通用 `user.validate.lengthRange`。
- **四维度横查**：同一判据 `grep 'min: 2\|max: 20\|max: 30\|required.*Name'` 覆盖 system 全部表单，
  name 类 5 处全补、password 为配置驱动策略（`usePasswordRule`/`getPwdRules`）不同语义层不并；
  同一入口（后端 garde）由守卫读源码钉住；同一渲染分支（表单 rules + 文案）五表单齐改；
  共享 `t('user.validate.lengthRange')` 全部调用方传参，无遗留无参调用显示 `{min}` 字面。
- **连带修复**：i18n-keys 完整性测试确认新 key 双语齐全（97/97 通过）。
- **验证**：fieldLimits.guard.test.ts 2/2；vitest 相关 97/97；vue-tsc 0；eslint 0；prettier 合规。

### 存疑挂账（维持不动，理由复核）

- **F3**（desensitize `data-value` 写完整手机号进 DOM）：改造需同步全量 e2e 取样，本轮只测变化面
  无法证伪，维持挂账待全量轮。
- **B-ak**（AK 签名不含 query）：当前 AK 端点无敏感 query，协议有意取舍，新增带 query 端点前再纳入。
- **B-login**（create/import 登录名口径不同）：可能有意（手工宽松/导入严格），需产品口径确认，不擅自收紧。
- **password 6-20 vs garde 5-20**：配置驱动的密码复杂度策略，与 DTO 兜底不同语义层，不并（A1 横查判定）。

## 4 验证结果

| 验证项 | 结果 |
|---|---|
| G1 探针 `_b217_probe_g1.py` 改前 | 三缺陷全复现（假 FATAL×2 + 假绿×1） |
| G1 探针改后 + 整段复验 | 反引号假绿消除；docstring/模板续行折叠空、真派发保留 |
| run-gates --selftest | 86 条双向全过（82→86，+④-d/e/f/g） |
| config_parity --selftest | 53 条全过（+⑲c/⑲d） |
| ts_export_audit --selftest | 全过（+[env] 注释段头双向） |
| n_claim_check --selftest | 19 条全过（+S12/S12b/S12c） |
| config_structure_audit --selftest | 7 类损坏全抓（+CJK 批次号） |
| 门禁子集 run-gates --only（12 把） | PASS 12 / FAIL 0 / UNRUN 0（gatesynth/docgate/dialect×2/placeholder×2/cfgparity×2/nclaim×2/tsexport×2；tsexport 本体 164s cargo 编译后 PASS） |
| 前端 vitest（i18n+指令+守卫+role） | 10 文件 97/97 |
| watermark.test.ts | 3/3 |
| desensitize.test.ts | 10/10 |
| fieldLimits.guard.test.ts | 2/2 |
| cargo test --lib im_robot_provider | 8/8（含 B1 两个证伪用例） |
| vue-tsc --noEmit | 0 错误 |
| eslint（12 改动文件） | 0 警告 |
| prettier --check | 4 文件先不合规→--write 修复后全合规 |

本轮按约定只测变化面；全量门禁留待第 10 轮会话。基线 UNRUN 10 把（redis/docker/在线服务）非本轮引入。

## 5 悬挂提交与落地核查

- **悬挂审计**：`dangling_audit.py` 三仓只读——根仓 0 / axum 0 / vue 17 枚（全为历史 WIP stash
  + 已归档 lint-staged 备份，基线已登记、归档引用覆盖 150 枚）。结论：✅ 无新增不可达提交，
  不需要重做内容回查。本轮未用 `git stash`，未产生新悬挂，**无需合并处理**。
- **落地核查**（三仓 git status）：
  - 根仓 tracked：5 个门禁脚本（config_parity/config_structure_audit/n_claim_check/run-gates/
    ts_export_audit）；gitlink stepby-axum/stepby-vue 随子仓提交更新。
  - axum：`src/service/im_robot_provider.rs`。
  - vue：改 9 文件（desensitize.ts+test、watermark.ts、i18n zh/en system.ts、user/dept/menu/role
    四表单）+ 新增 3 文件（watermark.test.ts、fieldLimits.ts、fieldLimits.guard.test.ts）。
  - 无占位/TODO/mock/假功能；所有新函数有真实实现 + 可证伪测试。
- **临时探针**：`_b217_probe_g1.py` 与 `_*` 测试输出为未跟踪证据文件，按项目惯例不入库（gitignore 或
  留作本地证据），不污染提交。

## 6 终态回填

- **三仓终态哈希**：根仓 `3763aaa` / stepby-axum `4b1584b` / stepby-vue `93d4ddd`。
- **提交序列**：前端 `93d4ddd`（12 文件：F1/F2/A1）→ 后端 `4b1584b`（B1）→ 根仓 `3763aaa`
  （5 门禁脚本 + 台账 + 2 gitlink）。gitlink 指向子仓终态提交，三仓一致。
- **门禁终态**：基线 `_b217_baseline_gates.log` PASS 101 / FAIL 0 / UNRUN 10（UNRUN 全环境缺位）；
  变化面门禁子集 12/12 PASS / 0 FAIL / 0 UNRUN。按约定本轮不作全量，留待第 10 轮会话。
- **悬挂**：审计 17 枚均为历史已归档 WIP/备份、无新增，无需合并处理。
- **错误与警告**：cargo clippy（--lib）0 warning / 0 error；vue-tsc 0；eslint 0；prettier 全合规。
- **落地完整性**：G1/G2/G3/F1/F2/B1/A1 七项全部真实落地，每项含四维度同类横查；每项均有可证伪
  测试（探针 / 双向夹具 / 单测 / 守卫）；无占位、TODO、mock、假功能。存疑挂账 4 项（F3/B-ak/
  B-login/password 策略）维持不动并附理由。
