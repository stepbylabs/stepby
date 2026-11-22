# 质量优化台账 b249（2026-11-22）

## 1 起点与基线

- 起点：根仓 `53fda39` / stepby-axum `b2c5916` / stepby-vue `938bfc3`，三仓 tracked 干净、无 stash、gitlink 逐字符一致、悬挂审计无新增（18 枚已登记）。任务清单 7 项为通用流程链（沿用）。
- 本轮性质：**第 22 个质量轮（变化面轮，全量断面仍 b247 第20轮）**——按「每十轮一次全量」规则不跑全量。三路深审（前端数据流、后端数据一致性、门禁语义）并行后台运行，全部回读。
- 基线门禁：`_b249_baseline.log` 18 把 **PASS 18 / FAIL 0 / UNRUN 0**，EXIT=0。
- 立项：**0 项**。三路深审各报 1 个候选，主审逐条亲自回码 + 端到端判定，均以 b238 G1 判例排除（详见 §2）。本轮不制造代码改动。
- **预先存在问题修复**：安装门禁依赖 PyYAML（`scripts/requirements.txt` 已声明但本环境未装），使 `config_structure` / `helmvalues` 两把门禁从长期 UNRUN（EXIT=2，判据未执行）恢复为真正生效并验证 0 违规。属环境依赖补齐，非仓库代码改动（见 §4）。

## 2 深审结论汇总（逐条回码判定）

### 前端路（数据流 / 状态一致性）：0 立项

七组新方向逐条回码，均无坐实缺陷：
| 方向 | 命中点 | 判定 |
|---|---|---|
| Pinia store 数据流 / reset | 各 store 的 `$reset` / logOut | 有意设计，无跨 store 过期值受害者 |
| URL ↔ 状态双向同步 | 列表筛选 query 回填 | 前进后退恢复正确，无串页 |
| provide/inject / 事件监听 | 布局级 inject | 默认值齐备，销毁时监听成对 |
| computed 响应性 | 解构 ref 处 | 均用 `toRefs`/`storeToRefs`，无失去响应性 |
| 动态 i18n 内容 | 错误码/枚举回落 | `safeT` 兜底 + 双语对称锁 |
| 表单数据转换 | clearFields / trim | 提交清洗有契约，无不可逆损坏 |
| 权限与数据联动 | 无权限列表请求 | fail-closed，字段权限回显有守卫 |

### 后端路（数据一致性 / 边界语义）：0 立项

七组新方向逐条回码：枚举状态机、时间语义(DST/区间)、数值边界、唯一性去重、排序稳定性、错误响应一致性、导出租户权限——均有成熟守卫或有意设计。**重点候选「report.status 值域未校验」经主审回码降级排除**：

- 现象坐实：`sys_report_service` 的 `ReportAddDto`/`ReportEditDto.status` 为 `#[garde(skip)]`、`ReportStatusDto.status` 仅 `length=1`，三写入口直写任意串；消费侧 `:1188` `report.status != "0"` ⇒ 写 `"x"` 使订阅静默失效。
- **排除理由（四维度横查）**：维度①全仓 `status: String/Option<String>` DTO 20+ 处，garde 注解混杂（`length(1,1)`/`skip`/无注解），**无一处用 pattern/oneof 做值域校验**——`report_dataset_service`（同模块）、`sys_dept`/`sys_dict`/`scim`/`sys_backup`/`flow_definition` 等全同构；维度②report 三入口与全仓 status 写入同口径；维度④无共享校验工具可复用。结论：status 字符串值域不校验是**项目级设计约定**，单改 report 会破坏 20+ 处一致性；要治理须另案统一，风险收益不符（b238 G1 判例）。

### 门禁路（判据语义正确性）：0 立项

七组新方向（比较方向、退出码语义、正则语义、编码规范化、状态机顺序、交叉验证假象、报告结论一致性）逐条回码。**重点候选「config_structure_audit 的 lstrip 误吞」经主审回码排除**：

- 现象坐实：`config_structure_audit.py:151` `claimed = … .lstrip("./")`，`".github/workflows/ci.yml"` → `"github/workflows/ci.yml"`（丢首点），使 :154 allowlist 的 `.github`/`.vscode` 分支不可达。
- **排除理由**：全树精准检索（Grep 全仓 `*.{yml,yaml,md,json,toml,rs,ts,vue,py,sh,mjs}`）**无任何文件首行自称 `.github/...` 或 `.vscode/...`** ⇒ 零真实载体、零当前受害者；且该门禁本环境长期 UNRUN（缺 PyYAML，装好后 selftest 7 类全抓、真树 0 FINDING），不存在被此瑕疵掩盖的实际违规。属"理论上不严谨但无受害者"的微观瑕疵，按"宁缺毋滥"不立项。

## 3 挂账与证伪

- 长期挂账维持：Pagination 双请求、password 策略、AK 签名不含 query、配置 clamp、并发写唯一约束、租户配置兜底、PROTECTED_ROUTES 全量派生、幂等 cancel-after-commit 窗口、status 值域全仓约定——本轮无新受害者，不动。
- 全量断面仍 b247（第20轮，SSO 本机环境限制已量化记录）；本轮变化面轮按约定不跑全量。

## 4 预先存在问题修复（依赖补齐）

- **发现**：`config_structure_audit` / `helmvalues` 等门禁因本环境缺 PyYAML 长期以 EXIT=2（UNRUN）结束——`scripts/requirements.txt` 已声明 `PyYAML>=6.0`，但当前 Python 3.13 环境未安装。门禁本身 design 正确（fail-closed，不把"没跑"伪装成"干净"）。
- **处置**：`python -m pip install -r scripts/requirements.txt` 安装 PyYAML 6.0.4（环境级，非仓库改动）。
- **验证**：`config_structure_audit --selftest` 7 类损坏全抓、干净树不误报；`--gate` 真树 0 FINDING（正文与路径/类型自洽）；`run-gates --only cfgstructsynth/cfgstruct/helmvalues*` 全 PASS。
- **仍 UNRUN（环境限制，非缺陷）**：`helmmatrix` 需本机 Docker Desktop（`docker info` 可达），当前未启动 ⇒ 正确 UNRUN 并写明动作，不在本轮强行处理。

## 5 验证汇总（只测变化面，全量仍 b247 断面）

| 项 | 命令 | 结果 |
|---|---|---|
| 起点门禁 | `run-gates.py --only {18 把}` (`_b249_baseline.log`) | PASS 18 / FAIL 0 / UNRUN 0 |
| 依赖补齐后门禁 | `config_structure_audit --selftest/--gate` | 7 类全抓 / 真树 0 FINDING |
| 相关门禁复验 | `run-gates.py --only {cfgstruct*,helmvalues*}` (`_b249_cfg.log`) | PASS 4 / UNRUN 1（helmmatrix 需 Docker） |
| E3-1 载体检索 | Grep 全仓首行自称 `.github/`/`.vscode/` | 0 命中 ⇒ 不立项 |
| 悬挂审计 | `python scripts/dangling_audit.py` | 18 枚已登记、无新增 |
| 行尾 | `python scripts/eol_discipline.py` | 三仓全绿 |

## 6 悬挂提交处理

- 起点与终点悬挂审计均：18 枚已登记（169 枚归档覆盖 + 根仓 1 枚 amend）、无新增不可达提交。本轮无子仓提交，未新增 WIP。

## 7 提交

- 本轮 0 代码立项，无子仓提交、gitlink 不变。根仓仅提交本台账（0 立项轮按 b244 惯例不更新 CHANGELOG；PyYAML 为环境安装，不入仓）。提交后复验悬挂与关键门禁。
