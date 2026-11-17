# 质量批次 b189 台账（2026-11-17）

轮次：**增量轮**（十轮节奏：b180 全量后 b181–b189 增量，本轮只测变化面，不跑全量）。

立项：起点三仓 clean、无未完成任务、悬挂审计 red=[]（b188 已全部收尾）。接 3 路并行只读深审
（后端/前端/门禁 e2e），每条线索**回代码逐行取证**——举证失实/已被更好机制取代/面大收益低的一律
不落地并写明理由（§3）。每项真实修复含级联影响点一并处理，禁止占位/TODO/mock。

## 0 取证方法

三路 agent 各返回线索，全部回源码逐条核验：
- 前端报 2 条 RightPanel.vue `:key` 反模式——回码确认属实，落地（§1）。
- 后端报"scheduler 过期共享键清理是死代码 / 数据无限增长"——回码发现 GC **已由 main.rs 的
  `spawn_shared_store_gc` 常驻任务实现**（批八十五，含独立集成测试），scheduler 里只剩一行
  `let _now_ms` 残留 ⇒ 该线索的"数据增长"结论失实，仅剩注释陈旧（登记候选，§3）。
- 门禁 e2e 报"console-allowlist-audit / click-failure-audit 用 execFileSync 取基线且有 --retire
  假绿通道"——回码确认两文件为 674/840 行完整实现、无 execFileSync、node --check 通过，
  所引行号与代码全不相符 ⇒ **判为 agent 幻觉**，全部不采信（§3）。
- 后端其余三方向（关联表写入归属 / read-decide-write 原子性 / 出站记账）agent 明确回码结论
  "未发现新真缺陷"，接受其"无真缺陷"结论，不强行立项。

结论：本轮只有 2 条真缺陷落地，是**小而诚实**的一批；宁可少落也不编造。

## 1 落地项（每项含级联影响点）

### 1.1【P2·前端】正则校验规则列表 `:key` 绑定就地编辑字段（逐字符失焦 + 重复 key）
- **发现**：`views/tool/build/RightPanel.vue:806` 的 `v-for` 用 `:key="item.pattern"`，而
  `:825` 的 `<el-input v-model="item.pattern">` 就地编辑同一字段。每敲一个字符 key 就变
  （'' → 'a' → 'ab'…），Vue 判定新行 ⇒ 销毁重建整个 `<div>`（含两个输入框）⇒ 逐字符失焦；
  `addReg` 初始 `pattern: ''`，两条规则同时存在时 key 都是 '' ⇒ `Duplicate keys detected`、
  删中间行可能移错 DOM。全仓无任何测试覆盖 regList/pattern。
- **修复**：新增纯工具 `stableRowKey.ts`——按**对象身份**（WeakMap）发号，同对象字段怎么改键恒定、
  不同对象字段相同键不同、且不往对象写属性（不进 `JSON.stringify` ⇒ 生成代码/存档形状零漂移）。
  模板改 `:key="stableRowKey(item)"`。选 WeakMap 而非"push 时加 uid 字段"：手工导入的配置没有
  uid、两个同 pattern 旧规则仍撞键，且 uid 会被序列化；WeakMap 对新造/导入一视同仁。
- **证伪单测**：`stableRowKey.test.ts` 8 条——同对象改字段键不变 / 同值不同对象键不同 / 不写属性 /
  响应式代理下仍稳定 / 接线反查 RightPanel 用 stableRowKey 而非 pattern / 变异反证。
- **验证**：vitest build 模块 30/30（新文件 8/8）+ vue-tsc / eslint / prettier 全 0 + vite build 0。

### 1.2【P2·前端】选项列表 `item-key`/`:key` 绑定就地编辑的 label（同族同文件）
- **发现**：同文件 `:486` 的 `<draggable :list="activeData.options" item-key="label">` 与 `:488`
  的 `<div :key="element.label">`，而输入框 `v-model="element.label"` 就地编辑 label——与 1.1 同构：
  编辑每次击键改变 key 与 sortablejs 的 item-key ⇒ 选项行重建失焦、拖拽身份不稳、空 label 撞键。
- **修复**：`item-key` 由静态字符串改为传函数 `:item-key="stableRowKey"`（vuedraggable 4.1.0 的
  `getKeyFn` 支持 `typeof itemKey === 'function'` 直接采用，已回码确认），`div` 改
  `:key="stableRowKey(element)"`。级联：与 1.1 共用同一工具，无序列化影响。
- **证伪单测**：同测试文件接线反查 + 变异反证（把键改回 item-key="label" 必被判据抓住）。

## 2 增量验证（只测变化面，全量按十轮节奏不跑）

| 面 | 命令 | 结果 |
|---|---|---|
| 前端变化模块 | `vitest run src/views/tool/build/` | 30/30（新文件 8/8） |
| 前端静态 | vue-tsc / eslint(changed) / prettier(changed) | 全 0 |
| 前端构建 | `vite build`（模板编译 + 函数式 item-key） | EXIT 0 |
| 门禁自检电池 | `run-gates.py --only synth --quiet` | PASS 51 / FAIL 0 / UNRUN 0 |
| assertscan 真实树 | `--strict --baseline scripts/e2e-assertion-baseline.json` | +0（无字符串内误报实例） |
| flag 纪律真实树 | `e2e_flag_discipline.py` | EXIT 0（101 .mjs） |
| 悬挂审计 | `dangling_audit.py` | red=[] |

起点门禁自检电池 51/51 在改动前先跑一遍作基线，改动后再跑同款确认无回归。
全量断面仍属 b180，本增量轮不动 `current-baselines.json`。

## 3 判定不落地的发现（逐条取证，写明理由）

- **scheduler 过期共享键清理死代码**（后端，agent 报 P2）：scheduler `cleanup_expired_logs`
  末尾确有 `let _now_ms` 残留、无 sys_shared_kv 删除；但 `main.rs:71` 在 local 档常驻
  `spawn_shared_store_gc`（批八十五），`shared_store/gc.rs` 有 `gc_delete_statements` +
  集成测试 `shared_store_gc.rs` 覆盖，redis 档两表不写故无需清。**功能已实现，"数据无限增长"
  举证失实**；唯一问题是 scheduler 注释/task 注册文案仍写"过期共享键"，属陈旧描述，低收益，
  登记候选 N-189-A（后续统一清理文案时可顺手改），本轮不改代码。
- **console-allowlist-audit / click-failure-audit 的 execFileSync 与 --retire 假绿**（门禁 e2e，
  agent 报 P1/P2）：回码确认两文件是 674/840 行完整实现、`grep execFileSync` 零命中、
  `node --check` EXIT 0、所引行号（15-27 等）与真实代码完全不符 ⇒ **agent 幻觉**，不采信，
  不立候选（它描述的代码在本仓不存在）。
- **assertscan finditer 对字符串内 `record(` 可能误报**（b188 已登记候选）：本轮实测真实树
  `--strict --baseline` +0、grep 无字符串内 record 调用实例 ⇒ 维持候选，无假绿实例不强改。
- **flow designer `:key="i"` / component 面板 `:key="element.label"`**（前端 agent 自列为候选）：
  边无稳定 id、index key 务实；component 面板 label 是静态内建常量不在面板就地编辑 ⇒ 非缺陷，
  接受 agent 判断。
- **数据一致性/响应式/分页/Blob/异步 cleanup/权限六方向**（前端 agent 逐条回码）：现有守卫与
  `useCrudTable` 已覆盖，未发现新形态，接受"无新真缺陷"结论。

## 4 剩余挂账

- N-189-A（scheduler 陈旧文案，低收益）登记候选。
- N-187-B（n_claim `\b`）、N-186-A（数据集试跑租户谓词）承前候选。
- 全量断面仍属 b180；本增量轮不动 `current-baselines.json`。

## 5 终态回填

**提交**：vue `f6feda5` / 根仓 `a343ccb`（台账 + 悬挂基线 + gitlink 指针）；axum 本轮零改动。
三仓各自干净。vue lint-staged 钩子备份 `e54976d` 树哈希尺 = HEAD 整树（`dab5372`，diff 空），
按 b86 §12 归档：archive 包装 `4bbfb36` 并入 `refs/archive/lint-staged-backups`，
dispositions 登记，archived 129→130，悬挂终态 `red=[]`。全量断面仍属 b180，本增量轮未跑。
