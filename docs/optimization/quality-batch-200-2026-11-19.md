# 质量批次 b200 台账（2026-11-19）— 敏感写端点反向审计的正则盲区根治（真实假绿收口）

> **起点**：b199 完整收口（根仓 8ca52cd），三仓干净、无 stash、无新增悬挂。
> b200 是**十轮全量节点**（b180 全量断面后 b181–b199 十九批增量）。
> 起点落地核查：门禁电池 `gatesynth/fmt/clippy/docgate` 前四把全 PASS；`cargo test --workspace --lib`
> 1979 passed / 401 failed——逐条回码取证确认 401 例全是 **Redis 缺位**（panic 在
> `src/integration_tests/mod.rs:465`「连接测试 Redis 失败（已重试 3 次）」），非代码回归；
> 本机无 redis-server 二进制、Docker daemon 未起（npipe 不可用），全量浏览器断面因环境前置缺位
> **本轮不补跑**（如实登记，不冒充通过、不为此改代码）。按用户"每十轮全量"节奏，环境恢复后应补。
>
> **方案分析纪律**：每项先回码取证（符号 + 触发链 + 用户可见后果），再问"有没有更优解"；
> 驳回项逐条给出依据，不凑数；落地项必带可证伪测试 + 变异实证 + 级联。

## 0 取证方法

- 三路 Explore agent 并行只读深审（后端 / 前端 / 门禁基建），带 b198/b199 排除清单。
- 主审对门禁 agent 报出的候选逐条回码复核，不凭 agent 描述直接立项。
- 对照实验（宽采集面 vs 现行正则）+ 双向变异实证（改坏正则/删档位必须变红）。

## 1 落地项：敏感写端点审计的正则盲区（P1·门禁真实假绿）

### 1.1 根因（主审回码 + 对照实验）

`scripts/sensitive_route_audit.py::parse_routes` 的采集正则原为
`\.route("p", (get|post|put|delete|patch)\s*\(`——只认"紧跟在 `.route()` 第二个参数首位的
裸方法名"。它漏掉两种**完全合法**的 axum 写法：

- **链式组合**：`.route("/system/backup/{backupId}", get(h).delete(h2))` —— DELETE 藏在
  `get(...).delete(...)` 链的非首位；
- **全限定名**：`.route("/system/dataRule/{id}", axum::routing::delete(h))` —— 方法名前带
  `axum::routing::` 前缀。

对照实验：宽采集面（括号平衡 + 表达式段内逐方法识别）得 437 条，原正则 392 条，
**45 条合法路由被漏采**；其中 **5 条命中敏感面且无自有档位**：

| 桶 | 方法 | 路由模板 | 来源 |
|---|---|---|---|
| governance-write | DELETE | `/system/dataRule/{}` | `data_rule_router.rs`（全限定名写法） |
| governance-write | DELETE | `/system/rateLimit/{}` | `sys_rate_limit_router.rs`（链式） |
| governance-write | PUT | `/system/role/field-perm/{}` | `sys_role_field_perm_router.rs`（链式） |
| restore-and-backup | DELETE | `/system/backup/{}` | `sys_backup_router.rs`（链式） |
| secret-issue-rotate-revoke | POST | `/system/user/profile/tokens` | `sys_pat_router.rs`（链式） |

**用户可见后果**：限流中间件按 `MatchedPath`（路由模板）**精确匹配**档位、未命中回落全局
`*`（`middleware/rate_limit.rs:331,337`）。这 5 条写端点（删数据规则/删限流规则/改字段权限矩阵/
删备份/签发 PAT）此前一直回落到宽松的 `*` 全局档位，而审计却报"敏感写端点全部拥有自有档位"
——门禁给出**与事实相反的绿灯**，是可被绕过的核心安全约束假绿。

### 1.2 方案取舍

| 方案 | 做法 | 结论 |
|---|---|---|
| A | 只在档位表补 5 条，不改正则 | 不足——盲区还在，下次新增敏感端点用链式/全限定名写法照样漏采，问题复发 |
| B | 只修正则让它采全 | 不足——修完审计立刻报 5 条真缺口，门禁变红却不补档位，留红灯 |
| **C（采纳）** | 修正则采全 + 补 5 条档位 + 把两种写法钉进 selftest + 双向变异实证 | 根治盲区、补齐真实缺口、把写法形状钉进自检，未来同类写法不再漏 |

### 1.3 落地

- **`scripts/sensitive_route_audit.py::parse_routes`**：正则只定位 `.route("path", <参数起点>`，
  随后括号平衡抽出第二参数完整表达式段，段内逐方法识别 `method\(`（可选 `routing::` 前缀）。
  既采全链式/全限定名，又只在 method-routing 表达式段内找 `method(`，不把 handler 名或注释里的
  `delete` 误当方法。
- **`scripts/sensitive_route_audit.py::selftest`**：新增两条合成用例——
  链式 `get(...).delete(...)` 与全限定名 `axum::routing::delete(...)`，路径含 `/unlock/`
  （命中 session-kill 桶），各自必须被精确抓到并判为 DELETE 才算通过。
- **`stepby-axum/src/initialize/rate_limit.rs::SENSITIVE_LIMIT_TIERS`**：新增 5 条自有档位
  （b200 分组，逐条带理由）。参数参考同桶同类：治理写面 10/0.1、审计销毁面（删备份）3/0.02、
  凭据签发（PAT）5/0.05。

### 1.4 可证伪实证

| 判据 | 读数 |
|---|---|
| 现行审计（修复后） | routes 437 / sensitive 68 / tiers 67 / **gaps 0** / EXIT=0 |
| selftest 五断言 | 合成 src/router / 链式 / 全限定名 / src/audit 采集面 / 回归基线 **全 True**，EXIT=0 |
| 误采检查 | 437 条路由 suspicious path 0；方法分布 POST121/GET190/PUT61/DELETE63/PATCH2 |
| **变异 A**（正则退回旧版） | 旧正则在合成链式上只抓到首位 GET、**漏掉两条 DELETE**；修复后审计精确抓到 2 条 ⇒ 盲区真实且已根治 |
| **变异 B**（删 `/system/dataRule/{id}` 档位） | 审计精确报 gap `/system/dataRule/{}` ⇒ 5 条档位是真防护 |
| 过程中自纠 | 变异实证当场抓到 selftest 第一版合成路径 `lock-chain` 不含桶关键词、断言形同虚设；已改为 `/unlock/...` 并复验通过 |

### 1.5 级联

- `db_state_audit.py::sensitive_tier_patterns` 从同一常量解析档位，自检解析出 66 条（原 61 + 5），
  `--selftest` PASS——新档位 tuple 格式与既有完全一致，不破坏该工具解析。
- 档位数量无硬编码契约锁（CHANGELOG 的"56 条"为 b72 历史快照文字，非运行判据）。

## 2 变化面验证（本轮增量）

| 判据 | 读数 |
|---|---|
| `cargo fmt --all -- --check` | EXIT=0 |
| `cargo clippy --workspace --all-targets -D warnings` | EXIT=0（0 warning） |
| `run-gates.py --only sensit` | PASS 1 / FAIL 0 / UNRUN 0 |
| `cargo test --lib initialize::`（定向） | 67 passed / 0 failed（档位播种契约域） |
| `db_state_audit.py --selftest` | SYNTH_OK / EXIT=0 |

**全量浏览器断面本轮不跑**：本机 Redis 缺位（6379 拒绝）+ Docker daemon 未起，环境前置不具备；
起点 libtest 401 失败已逐条定性为 Redis 缺位的环境性失败（非回归）。按用户"只测变化面"与
"每十轮全量"要求，登记为环境阻塞，环境恢复后补跑全量断面（main/deep/a11y/cw/actgate 等）。

## 3 判定不落地 / 挂账（逐条回码取证）

- 【后端 agent】无 P0/P1；六大高风险面（租户三态、事务边界、并发幂等、fail-open、出站失败、
  权限超管识别）防护到位。
- 【前端 agent】无 P0/P1；展示侧存疑（loadHealth / handlePreview / HeaderNotice 同类）按
  b198/b199 同类裁决维持后果轻/无写侧事故，不重复立项。
- 【门禁 agent】唯一候选即本轮落地项（正则盲区），其余判据无盲区。
- 主台账仍开放项（X-3 NL2SQL 范围外、MT-4/5/6/WF-2 运维执行、MT-1 默认关能力位）均非代码缺口，维持。

## 4 悬挂提交分析

三仓 `git fsck --dangling --no-reflogs`：无新增不可达提交（vue 5 枚均在
`dangling-audit-baseline.json` 定性为历史归档包装作废件，axum/根仓 0 commit），
`dangling_audit.py` 判无新增，三仓无 stash。**无待合并悬挂提交**。本轮根仓（台账）
+ stepby-axum（档位）改动；vue 无改动，其 commit hook 不触发、不产生新 lint-staged WIP。

## 5 提交与门禁数（终态）

- **提交**：
  - stepby-axum **`4549f6d`**（`SENSITIVE_LIMIT_TIERS` 补 5 条档位，1 文件 / 33 插入）；
  - 根仓 **`fb3011e`**（`sensitive_route_audit.py` 正则 + selftest 强化 + b200 台账 + gitlink 指针，
    3 文件 / +182 −6）；本段哈希回填为后续 docs 提交。
  - vue 本轮无改动（不触发 lint-staged，无新 WIP）。
- **门禁数**：run-gates 111 把不变（本轮改的是既有 `sensit` 门禁的采集判据与自检，未新增门禁）。
- **三仓干净**：提交后 axum/vue 工作区干净；根仓 gitlink 指向 axum `4549f6d` / vue `b839eb4`
  （`git ls-tree HEAD` 实测逐字符一致）。根仓另有本轮门禁电池中断留下的未跟踪过程日志
  `_b200_gates_baseline.stdout`，非源码改动、不提交。
- **悬挂**：无新增 WIP、无待合并悬挂，red=[]，dispositions/archived 不变；三仓无 stash。
