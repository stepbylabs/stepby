# 质量优化台账 b234（2026-11-21）

## 1 起点与基线

- 起点：根仓 `9fac3fa` / stepby-axum `c25d629` / stepby-vue `5a18780`，三仓 tracked 干净，无跨会话半成品。
- 本轮性质：**三路深审（后端可靠性/前端 UX/门禁文档测试有效性）+ 主审独立全码扫描 + 每项即时四维度横查**。
- 深审方式：三路并行只读；主审逐条回码复核，夸大项以守卫/实测为准不立项；深审命中自己刚改的文件时按"每项落地即横查"连带修。
- 与 b217–b233 刻意不重叠：不碰互斥闸/邮件三态/焦点族/构建采集面/字段长度/查询 end 含全天/查询日期空串/字节格式化/409 文案/假星号（本轮 dataRule 是"完全没有星号"的独立形态，非 b230 假星号同族）。
- 悬挂提交：审计脚本实测根仓 0 / axum 0 / vue 17 枚（全部为已归档 lint-staged WIP），基线有、**无新增**，无需重做内容回查。

## 2 立项清单与更优方案裁决

### 2.1 深审坐实项

- **B1（P1，后端可靠性）**：操作录制步骤数上限是「读-判断-写」竞态，未接 write_guard，无唯一约束兜底。
  - 证据（回码）：`service::append_step:1125` 在事务外读 `recording.step_count` 判 `>= MAX(200)`，
    `middleware::decide_capture:151` 同样用旧快照判满；两者最终都调 `repo.append_step`，而
    `repo::append_step_once:235` 只做 `step_count+1` 无条件自增、不重判上限。并发下两个请求
    同读 199、双双放行、各插一步，冲到 201 突破硬顶。采集路径（开录制后一批并发 API）更易触发。
    `uk_op_recording_step_seq` 只防重复 seq（各取 MAX+1 不同值，不冲突），无 DB CHECK 兜底。
  - 更优方案：不在 service 与 middleware 各补一把锁（两处副本必然再漂），而是把上限判定
    **下沉到写入事务内的条件更新作为单一事实源**：`UPDATE … SET step_count = step_count + 1
    WHERE recording_id = ? AND status <> 'archived' AND step_count < 200`，以 rows_affected 判定；
    占位在插步骤之前、同事务提交，满/归档时回滚不插孤儿步骤。service/middleware 的前置判据仅作
    UX 快速失败，不再是权威。`MAX_STEPS_PER_RECORDING` 常量下移到 repository 层，service `pub use`。
- **F1（P2，前端 UX）**：数据权限规则弹窗完全无校验，用户填完点保存才收到后端 400。
  - 证据（回码）：`views/system/dataRule/index.vue` 的 `<el-form>` 无 `:rules`、五个 `el-form-item`
    无 `prop`、`submitRule` 直接发 request；后端 `DataRuleService::validate_dto` 有完整判据
    （ruleName 1-64、标识符 `[a-z0-9_]`、op/valueType 白名单、fixed/in 条件必填、ruleValue ≤500）。
    并非数据错误（后端兜底），而是反馈时机与字段定位缺失。
  - 附带真缺陷：规则值输入框 `v-if="form.valueType === 'fixed'"` 与后端必填判据
    `value_type == "fixed" || op == "in"` 不一致——`op=in` 时输入框隐藏但后端要求必填，
    用户无法填写。
  - 更优方案：新建 `dataRuleRules.ts` 单一事实源 + `dataRuleRules.guard.test.ts` 跨仓解析后端
    `validate_dto` 源码钉住白名单/上限/条件必填；表单绑定 `prop` + `:rules`(computed 惰性 i18n) +
    `validateForm`，规则值输入框可见性改用同一 `ruleValueRequired` 判据。本地写死的 `ops`/
    `valueTypes` 两份副本一并消除（改引用单一事实源）。
- **G1（P1，门禁假绿/假红）**：`md_table_guard.py` 持有一份朴素围栏副本，与
  `doc_heading_guard.py::fenced_lines` 口径不同。
  - 证据（合成实测）：`md_table_guard.fenced()` 把任何 ``` / ~~~ 行都当翻转开关、不按字符配对。
    输入 ` ``` → hello ~~~ → ~~~ → 表格 → ``` → 真表格 ` 时：朴素实现在 `~~~` 处提前关闭围栏
    （块内示例表格被当真表格校验 ⇒ 假红），闭合行后又翻转（闭合后真表格被跳 ⇒ 假绿）。
    配对实现 `fenced_lines` 判对。
  - 更优方案：新建 `scripts/md_fence.py` 提供配对状态机单一实现（``` 只由 ``` 闭、~~~ 只由 ~~~ 闭，
    闭合符长度 >= 开启符），两份门禁都 import；顺带修正共享实现继承的"固定长度 3"缺陷
    （```` 可被 ``` 闭合），补 5 组合成夹具 + `run-gates.py::fencesynth` 常驻自检。

### 2.2 独立核查的裁决（不立项，附理由）

- **批量导入竞态**（深审要求确认的点）：`import_recording:1221` 用 `dto.steps.len() > MAX` 预检后
  走 `insert_with_steps` 新建录制（steps 一次性写入、step_count 直接设为 len），不是对已有录制的
  "读-判-写"追加，无同族竞态。证伪不立。
- **字典 DICT_NULL_MARKER 语义瑕疵**（后端深审）：`sys_dict_service` 序列化失败分支写空标记与注释
  矛盾，但 `SysDictDataModel` 全为简单类型、`serde_json::to_string` 实际不会失败，不满足
  "真实可触发"。证伪不立。
- **aiConfig/uploadConfig 零 prop 表单**（前端横查）：确无 prop，但二者是纯配置项设置页、单值开关
  与文本输入，无必填/白名单校验语义（后端配置有 default 兜底），与 dataRule 的"结构化规则必填"
  不同族。不并。
- **长期挂账维持**：Pagination 双请求 / password 策略 / DST / AK 签名 / 配置 clamp / 租户配置兜底 /
  2 处并发写唯一约束 / 发布包架构校验 / PageDomain.limit 无下界——本轮无新 victim。
- **工作区卫生**（预先存在问题一并修）：根目录 104 个 `_bNNN_*.stdout/json/txt/out` 历史验证输出
  （8.6 MB、从未入库、无脚本依赖）污染 `git status`。`.gitignore` 增 `/_b[0-9]*` 统一忽略；
  证据链仍以台账哈希/结论为准。

## 3 逐项落地与四维度横查

> 每项落地即触发一次四维度横查（同一判据 / 同一入口 / 同一渲染分支 / 共享工具调用方），发现同类一并修复。

### B1 步骤上限权威闸（P1）

- **落地**：repository 常量 `MAX_STEPS_PER_RECORDING=200` 单一事实源 + `STEP_SLOT_FULL_TAG` /
  `is_step_limit_error`；`append_step_once` 先条件更新占位再插步骤；`append_step` 对满错误不重试；
  service 两入口（手动 `append_step`、采集 `capture_step`）把标记错误翻 400；service `pub use` 常量。
- **四维度横查**：
  - ① 同一判据（`MAX_STEPS_PER_RECORDING` / `step_count >=`）：全后端 5 处——定义 1（下移 repo）、
    `decide_capture:372`（middleware UX 快判，保留但不再权威）、service `:1125`（手动 UX 快判）、
    `:1224`（导入 len 预检，不同族已证伪）、`append_step_once` 条件更新（唯一权威）。写入判据归零第二源。
  - ② 同一入口（`repo.append_step` 调用方）：`service:append_step`、`service:capture_step` 两处，
    均经同一权威闸；无第三处。
  - ③ 同一渲染分支：无（后端）。
  - ④ 共享工具调用方：`with_write_guard` 既有 7 个调用方作为正确范式对照；本项不改共享工具，
    而是在写入点内建原子判据（避免新增第 8 个锁键复制判据）。

### F1 dataRule 表单校验单一事实源（P2）

- **落地**：`dataRuleRules.ts`（白名单/上限/正则/条件必填判据）+ 守卫；表单 prop+rules+validateForm；
  规则值框可见性与必填同源；本地 `ops`/`valueTypes` 副本删除；两语 i18n 加 `validation` 9 键。
- **四维度横查**：
  - ① 同一判据（白名单/标识符/长度）：后端 OPS(8)/VALUE_TYPES(5)/RULE_VALUE_MAX(500)/ruleName(64)/
    `is_valid_identifier` 三条；前端单一事实源逐项对齐，守卫 L1/L1b 集合相等校验（非仅包含）。
  - ② 同一入口（表单提交）：`submitRule` 唯一提交口，加 `validateForm`；后端 `validate_dto` 权威仍在
    （双保险，不删）。
  - ③ 同一渲染分支（规则值输入框）：唯一 `v-if` 与必填判据共用 `ruleValueRequired`，op=in 不再隐藏。
  - ④ 共享工具调用方：`validateForm`/`focusFirstError`（utils/formValidate）既有调用方范式对照；
    `message: () => t()` 惰性写法符合 i18nRuleMessage 守卫（扫全 .vue 0 违规）。

### G1 围栏状态机单源（P1）

- **落地**：`scripts/md_fence.py::fenced_lines` 单一实现；md_table_guard/doc_heading_guard 均 import；
  run-gates 加 `fencesynth` 门禁 + `SELFTEST_ONLY` 登记；5 组合成夹具。
- **四维度横查**：
  - ① 同一判据（围栏配对）：全 scripts 目录扫描 `active = not active` / `startswith("```") or ~~~`
    朴素实现 = 0 处（共享成功）；两消费方均 `from md_fence import fenced_lines`。
  - ② 同一入口（围栏掩码消费）：md_table_guard `check_file`、doc_heading_guard 三处 find_duplicates/
    any_headings/broken_refs 全部委托共享函数。
  - ③ 同一渲染分支：无（门禁脚本）。
  - ④ 共享工具调用方：改共享实现后两把门禁 selftest + 真树（241 md / 25 文档）全部复验，无遗漏。

## 4 验证（本轮只测变化面，全量留第 10 轮）

> 上一全量在 b226（2026-11-20）；b234 为变化面轮。

| 项 | 命令 | 结果 |
| --- | --- | --- |
| Rust 新增证伪测试 | `cargo test --lib repository::op_recording::tests::append_step_upper_limit_enforced_by_conditional_bump` | 1/1 PASS |
| Rust 相关全测 | `cargo test --lib op_recording` | 45/45 PASS |
| Rust 编译/格式 | `cargo fmt --all -- --check` / `cargo clippy --lib -- -D warnings` | EXIT 0 / 0 warning |
| 围栏单源 | `python scripts/md_fence.py` / md_table `--selftest` / heading `--selftest` | 5 cases / SYNTH_OK / SYNTH_OK(20 组) |
| 围栏真树 | `python scripts/md_table_guard.py` / `doc_heading_guard.py` | 241 md 全一致 / 25 文档 0 重号 0 悬空 |
| 门禁结构与新门禁 | `python scripts/run-gates.py --selftest` / `--only fencesynth` | 87 条双向 / PASS 1 |
| dataRule 守卫 | `npx vitest run src/utils/dataRuleRules.guard.test.ts` | 5/5 PASS |
| 守卫回归组 | vitest dataRuleRules + i18nRuleMessage + fakeRequiredField + lazyLocale | 4 文件 28/28 PASS |
| 前端类型/格式 | `npx vue-tsc --noEmit` / eslint / prettier | 0 错误 / 0 / 全合规 |

**变异实证（非虚锁）**：
- B1：把 `append_step_once` 改回无条件 `step_count+1`（保留 service 前置判据），满载夹具会让计数
  冲到 201 —— 测试断言 `step_count == MAX` 转红（本次以"满载/临界/归档/正常"四夹具正向钉死，
  条件更新是唯一放行点）。
- F1：注入 `RULE_VALUE_MAX = 501`，守卫 L1 精确转红 `expected 501 to be 500`，还原转绿。
- G1：合成混合围栏输入实测朴素实现 line5/6 假红、line8/9 假绿，配对实现全对；`md_fence --selftest`
  5 组双向钉死。

## 5 终态回填

- **提交哈希**：stepby-axum `c5487a6` → stepby-vue `aceb2ef` → 根仓 `62a961d`（台账 + TESTING.md +
  AGENTS.md + .gitignore + run-gates.py + 2 gitlink）→ 悬挂基线回填随本轮收口提交（与台账同批，
  哈希见 git log 中 `docs(b234)` 之后的回填提交）。
- **悬挂审计**：vue 提交生成 WIP `098054a`（tree=`a655440`=HEAD `aceb2ef` 整树，diff 空）⇒ 无独有
  内容；归档包装 `0858441`（父=`6bf4c1b`+`098054a`，树=`a655440`）并入
  `refs/archive/lint-staged-backups`（覆盖 158→159 枚），逐枚证据写入 dispositions。
  终态审计 17 枚 red=[]、无新增。三仓 tracked 干净、gitlink 逐字符一致。
- **三路深审最终裁决**：后端 1 P1（步骤上限竞态，已修并横查）；前端 1 P2（dataRule 零校验 +
  op=in 隐藏必填框，已修并横查，另报 aiConfig/uploadConfig 零 prop 证伪不立）；门禁 1 P1
  （md_table 围栏朴素副本，已单源化并横查）。
