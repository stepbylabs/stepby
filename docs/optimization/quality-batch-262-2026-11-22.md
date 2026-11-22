# 质量优化台账 b262（2026-11-22）

## 1 起点与基线

- 起点：根仓 `904de01`（b261 终态）/ stepby-axum `0c2833d` / stepby-vue `eada57e`，三仓 tracked 干净、无半成品。
- 本轮性质：**三路限时深审（15 tool turns 内回读）+ 主审逐条回码复核 + 1 项真实落地 + 1 项预先存在问题修复**。
- 全量断面 b257，本轮为增量第 5 轮，按节奏只测变化面。
- 与 b233–b261 刻意不重叠：不碰互斥闸/邮件三态/PII 日志/焦点族/字段长度/查询空串/
  字节格式化/提交假闸/SCIM 错误脱敏/WS 握手鉴权/i18n冻结/apiCache/固定窗/方言门禁/
  悬挂归档/步骤上限闸/全局搜索净化/SSO缓存/TC3取时/useExport重入闸/CI checkout。

## 2 三路深审与主审复核裁决

> 深审结论一律以主审回码实测为准；夸大项、无受害者项、已有约束项证伪不立项（宁缺毋滥）。

| 来源 | 候选 | 主审复核 | 裁决 |
| --- | --- | --- | --- |
| 后端深审 | 批量部分成功语义 | 回码批量族均有事务/错误上抛，未找到"报全成功但部分没写"的真实路径 | 证伪，不立项 |
| 后端深审 | 幂等键作用域缺租户维度 | 涉事键均带 tenant_id 或平台专属门控，无跨租户撞键受害者 | 证伪，不立项 |
| 后端深审 | 状态机非法跃迁 | 终态实体均有状态检查/约束，未找到可回退的真实入口 | 证伪，不立项 |
| 前端深审 | 跨页/跨筛选 selection 残留 | useCrudTable 的 clearSelection 在翻页/筛选/刷新链均接线，无脱节 | 证伪，不立项 |
| 前端深审 | 对话框层叠 Esc/遮罩串扰 | 嵌套 dialog 各自 close 语义独立，无下层表单被一起关闭的路径 | 证伪，不立项 |
| 前端深审 | ErrorMonitor 动态键越界 | `ErrorLevel`/`ErrorSource` 联合类型钉死值域，两语 locale 键集合完全一致，写入方无强转 | 证伪，不立项 |
| 门禁深审 | check-menu-i18n 缺翻译仍 EXIT=0 | 脚本未被任何自动链以退出码消费（非门禁、不在 CI/package.json），同族 `check-*.mjs` 一律"业务缺失只打印、仅运行错误 exit(1)" | 不立项（若单独加失败码反制造第 5 种口径漂移） |
| **主审独立发现** | **doc_baseline 门禁数漂移 114→116** | b261 新增 `cicheckoutsynth`/`cicheckout` 两把门禁后 AGENTS/TESTING 仍写 114，`doc_baseline_check` 实测 EXIT=1 点名两处 | **坐实并修复** |

## 3 落地项与四维度横查

### 3.1 门禁数文档同步（P2，预先存在问题）

- **证据**：`python scripts/doc_baseline_check.py` 修复前 EXIT=1，点名
  `gates.countAgents（文档=114 / 工具 --count=116）`、`gates.countTesting（文档=114 / 工具=116）`。
  根因是 b261 加了两把 CI checkout 门禁（114→116）但漏同步两处文档写死值；
  且 b261 变化面验证跑的文档守卫子集（heading/md_table/dup/n_claim/entry_glue）不含 docnum，故漏网。
- **更优方案**：不新增守卫——`doc_baseline_check.py` 的 `--gate`（门禁名 `docnum`）已是正确对账点，
  权威源是 `run-gates.py --count`（GATES 清单派生），文档只是派生值。重复加守卫只会制造第二事实源。
  真正的教训是"新增门禁轮次的变化面验证必须包含 docnum"，记入本台账。
- **四维度横查**：
  - ① 同一判据（门禁电池现行条数）：全仓写死门禁数的位置——`AGENTS.md:1044`（`| 门禁电池总条数 | **114 把** |`）
    与 `TESTING.md`（`门禁电池现 114 把`）两处，均改为 116；`doc_baseline_check.py:71-74` 的
    两个 carrier 正则正是钉这两处，无需改。无第三处写死。
  - ② 同一入口（门禁数权威值）：`run-gates.py --count` 单点派生，三处对账一致（116）。
  - ③ 同一渲染分支：无（文档数字）。
  - ④ 共享工具调用方：`doc_baseline_check.py` 是只读对账脚本，`--gate`/`--selftest` 两种模式均未改其判据，无级联。

## 4 验证（本轮只测变化面，全量断面 b257）

| 项 | 命令 | 结果 |
| --- | --- | --- |
| 门禁数漂移修复 | `python scripts/doc_baseline_check.py` | 修复前 EXIT=1（点名两处）→ 修复后 EXIT=0 |
| 文档守卫全套 | heading / md_table / doc_dup / n_claim / entry_glue / doc_baseline | 6 把全 PASS |
| 门禁数三处对账 | `--count` / AGENTS / TESTING | 116 / 116 / 116 一致 |
| docnum 门禁独立 | `run-gates.py --only docnum` | PASS 2 / FAIL 0 / UNRUN 0 |
| eol 纪律 | `python scripts/eol_discipline.py` | 三仓工作树/索引全部合规 |
| 悬挂审计 | `python scripts/dangling_audit.py` | 无新增不可达提交（18 枚基线覆盖） |

## 5 终态回填

- **改动面**：仅根仓 2 文件（AGENTS.md、TESTING.md 各一处门禁数）+ 本台账；无子仓代码改动，gitlink 不变。
- **深审结论留痕**：7 个候选逐条回码复核，6 个证伪/不立项、1 个（门禁数漂移）由主审独立坐实并修复；未凑数。
- **提交**：根仓（本次提交，门禁数同步 + 台账 + gitlink 不变）。子仓无新提交，无 lint-staged WIP 悬挂。
- **终态**：三仓 tracked 干净、gitlink 逐字符一致、门禁数三处对账一致、eol 合规、悬挂 red=[]。
