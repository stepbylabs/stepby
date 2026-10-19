# Stepby 后台管理项目核查优化方案（2026-10-03）

> **触发**：福哥指令「整体分析后台管理功能模块优化增强空间 → 更新后台管理项目核查优化方案 → 统一核查后给出执行优化级排序；深入核查之前的后台管理项目核查优化方案落地执行情况 → 按推荐方案执行所有剩余项的全部优化修复」。
> **方法**：既有方案（OPTIMIZATION_PLAN 131 轮体系 + 专题台账 + UX/部署计划）未执行项逐项回代码取证（附件四）+ 本轮双向链路全量审计新发现（见 `multitenant-link-audit-2026-10-03.md`）统一排序。
> **详细记录**：附件四 `admin-console-audit-2026-10-03-4-plan-verify.md`（既有方案核查逐项，10KB）。

---

## 一、既有方案落地核查结论（附件四摘要）

### 1.1 分级计数（合计 19 项）

| 级别 | 数量 | 含义 |
|---|---|---|
| **A 立即可执行** | **2** | 本轮执行 |
| **B 需拍板** | **4** | 架构级/体量大，登记待拍板 |
| **C 登记不做** | **9** | 当时跳过理由仍成立 |
| **D 已修未标记（文档失真）** | **4** | 本轮回填状态 |

### 1.2 A 级（本轮执行）

| # | 问题 | 证据 | 修复 |
|---|---|---|---|
| A1 | 启动日志谎称"首次登录强制修改密码"但无强改机制（P1-35 残余） | `initialize/mod.rs:516` | 改正日志文案 |
| A2 | 参数设置页缺"config.toml 开关需重启生效"提示（UX-AUDIT §9.5） | `views/system/config/index.vue` | 加 el-alert 提示 |

### 1.3 D 级回填（文档失真订正）

- **R9-ERR-004**（DB 语句级超时）：已在 PG/MySQL/SQLite 三方言落地且代码注释自证，`ROUNDS8-10` 仍标 ❌ → 回填 ✅。
- **NL2SQL "整专题 0 代码" 结论过期**：`src/ai/` 5 文件 + `ai_router.rs:115` 已挂载 → 回填现状。
- 其余 2 项见附件四 §D。

### 1.4 B 级登记（需拍板，本轮不动）

1. ZERO-DEP v5 零依赖部署整方案（`ZERO-DEPENDENCY-DEPLOYMENT-PLAN-2026-10-01.md`）
2. 两子仓 gitee remote 内嵌明文 token（运维安全项，10-02 日志已提醒福哥轮换）
3. 1C 对标 M 级缺口 6 项（OpenAPI/变更留痕/审计防篡改/Webhook 增强/AK-SK/全局搜索/告警引擎）
4. 其余见附件四 §B

### 1.5 抽验防失真

multitenant/workflow 两台账抽验 8 项"已执行"标记**全真**，仅 X-2 行自述失真（已订正）。

---

## 二、本轮整体分析结论（汇总双向链路新发现）

- **链路健康度**：54 表 + 130 页面三向对账，孤儿按钮 0 / 断链 0 / 权限孤儿 0 —— 无结构性断裂。
- **核心短板三类**：①级联清理（user/tenant/provider 三处跨表 + 2 处事务化缺失）②能力空挂（后端有、前端无入口：排序 17+ 页、批量强退、reloadXdb、导出 7 页）③S 级功能补充（对标 5 项）。
- **安全级唯一项**：S1 被删用户 PAT 仍可用。

---

## 三、执行优化级排序（本轮执行清单）

| 优先级 | 批次 | 内容 | 执行方 |
|---|---|---|---|
| **P0 安全正确性** | E1 | S1 PAT 三连修：verify_token 校验属主 del_flag/status + delete_user 级联吊销 PAT + 回归测试 | 子代理 be-fix |
| **P0 级联清理** | E1 | C1 用户软删级联清理 credential/pref/oauth_user；C2 租户删除级联软删 domain/menu；C3 Provider 删除清理 oauth_user；C4 WebHook 日志清理事务化+日志；C5 报表删除事务化 | 子代理 be-fix |
| **P1 索引** | E2 | I1 flow_demo_doc(tenant_id) + I2 web_hook_log(status,event_type) 索引迁移 + initialize 幂等兜底 | 子代理 be-fix2 |
| **P1 快修** | E2 | A1 启动日志文案；V9 file:copy/download 权限取证与加固；operlog:query 假权限处置 | 子代理 be-fix2 |
| **P2 前端批量** | E3 | V1/V2 排序透传批量接入（job/log、msg/log、webHook/log、user、role、frontendError、notice、task 等，逐页核对后端白名单列名）；V7 msg/log+webHook/log 时间范围筛选；V8 task running 自动刷新 | 子代理 fe-fix |
| **P2 入口补全** | E4 | V4 在线用户批量强退入口；V3 reloadXdb IP 库更新入口；V5 flow 加签/转办用户选择器；V6 租户包导出 perm 语义修正；scimGroup 批量删除 | 子代理 fe-fix2 |
| **P2 快修** | E4 | A2 参数页 config.toml 重启提示 | 子代理 fe-fix2 |
| **P3 功能补充（S 级）** | E4 | G2 命令面板 Cmd+K；G9 健康面板+环境标识横幅；G10 页面水印；G14 Cron 预览；G15 套餐用量配额展示 | 子代理 fe-fix2 |

**登记待拍板（不在本轮）**：M 级对标缺口 6 项、ZERO-DEP v5、el-select aria 专项、连接池监控、字段级权限（L）、大屏设计器（L）、gitee token 脱敏（运维）。

---

## 四、执行结果回填（2026-10-03 03:15 收口）

### 4.1 逐批次执行结果

| 批次 | 内容 | 结果 |
|---|---|---|
| E1（be-fix） | S1 PAT 三连修（verify_token 属主失效校验 + delete_user/delete_users 事务内物理删 PAT + 集成测试 `sys_pat_owner_guard.rs`）；C1 用户软删清理 credential/pref/oauth_user；C2 租户删除五写单事务（租户/部门/角色/域名/自建菜单）+ restore 对称恢复；C3 Provider 删除清理 oauth_user 绑定（新增 `delete_by_providers_conn`）；C4 WebHook 日志清理事务化（去 `let _` 吞错）；C5 报表删除单事务（订阅 IN 批量软删） | ✅ 全部完成 |
| E2（be-fix） | I1/I2 索引迁移 `m20261002_000001_perf_indexes`（flow_doc_tenant + web_hook_log_status/event_type）+ initialize/mod.rs `ensure_perf_indexes` 幂等兜底（三库方言）；A1 启动日志文案订正；V9 取证：种子已有 `system:file:download/copy`（m20260802_000004，menu 3013/3014）→ `GET /common/download` 已入 PERM_ROUTE_TABLE 校验，file:copy 为纯前端剪贴板无端点（注释说明） | ✅ 全部完成 |
| E3（fe-fix） | 排序透传 8 页接入（job/log、msg/send-log、webHook/log、user、role、frontendError、notice、task——逐页与后端 SORTABLE_COLUMNS 白名单核对，`sortable="custom"` + @sort-change，resetQuery 清参数）；V7 msg/webHook 日志时间范围筛选（**连带后端**：两 DTO 加 begin_time/end_time + repository 真实 SQL 条件 + handler 导出同步，serde alias 兼容 addDateRange）；V8 task running 5s 静默轮询（隐藏页跳过、任务结束自停、onBeforeUnmount 清理） | ✅ 全部完成 |
| E4（fe-fix2） | V4 批量强退（**后端新增** POST /monitor/online/batchLogout：revoke_one_session 共用核心 + buffer_unordered(8) + 上限 100 + 逐项结果返回；前端多选+确认+部分失败警示）；V3 reloadXdb 入口（monitor/ip-location 页，xdb 未加载禁用）；V5 flow 加签/转办改用户远程搜索选择器；V6 租户包导出取证=后端确校验 backup:export（有意跨模块复用，注释说明不改）；scimGroup 批量删除（**后端** Path 多 id 事务化批量 + MAX_BATCH 上限；前端多选）；A2 config 页 config.toml 重启提示 el-alert；G15 租户配额 el-progress（≥90% warning 色） | ✅ 全部完成 |
| P3（fe-fix3） | G2 命令面板：发现已有 `CommandPalette` 组件——修复**双开冲突**（移除组件自持 Ctrl+K 改事件监听，useGlobalHotkeys 补 Cmd+K 映射）+ 新增 GitHub 仓库命令；**意外修复 Navbar 3 处截断表达式**（tru/fullPat/toggleThem）；G9 EnvBanner 环境横幅（VITE_APP_ENV 非 production 才渲染）+ health 页 /metrics 运行时指标卡（db_backend/db_connected/RSS/VMS）；G10 水印增强（昵称+日期时间到秒，既有 v-watermark 指令）；G14 Cron 预览（零依赖受限解析 `cronPreview.ts` 8 单测 + 修出 firstDay 标志真 bug + job 弹窗 debounce 400ms 展示未来 5 次触发） | ✅ 全部完成 |

### 4.2 收口验证（2026-10-03 03:15）

| 项 | 结果 |
|---|---|
| cargo clippy --all-targets -D warnings | **exit 0** |
| cargo test 全量 | **exit 0**（首轮 2 failed 为并行集成测试偶发状态干扰，单跑/复跑均绿——flaky 判定，登记测试健壮性专项） |
| vue-tsc --noEmit | **exit 0** |
| vitest | **835/835**（新增 cronPreview 8 用例） |
| eslint src 全量 | **0 error 0 warning**（清理 4 处存量未使用变量 + 顺带修复 RightToolbar `@change="dataChang"` 截断拼写真 bug——transfer 显隐列静默失效，与 R22 TagsView handleDropdownComman 同款模式） |
| e2e 冒烟（新二进制+新前端） | sort-verify **8/8**、deep M1/M69(多租户隔离)/M77(租户管理) **全 EXIT=0** |

### 4.3 遗留登记

- M 级对标缺口 6 项（OpenAPI/变更留痕/审计防篡改/Webhook 事件目录/AK-SK/全局搜索/告警引擎）→ **已全部执行（2026-10-03 12:40 收口，见 §五）**
- ZERO-DEP v5 整方案 → **已落地（此前轮次完成 B1-B5，AGENTS.md A1 已标注"SharedStore 双档已落地"；本轮核实 shared_store 三文件 + m20261001 迁移 + [cache].mode 配置 + 3 测试全过）**
- el-select aria 专项（0/95）→ **已执行：48 文件全量补齐 + i18n 双语**
- gitee remote 明文 token（运维）→ **已脱敏：8 个 remote URL 全部清理，凭据迁至 Windows 凭据管理器 + ~/.git-credentials（端到端验证受沙箱限制，见执行记录）**

---

## 五、M 级缺口全量执行结果回填（2026-10-03 12:40）

### 5.1 交付域清单（后端）

| 域 | 内容 | 关键落点 |
|---|---|---|
| 审计合规 | sys_audit_change 变更留痕（before/after 快照+字段 diff+敏感打码）+ oper_log.chain_hash HMAC-SHA256 防篡改链 + verify-chain + CSV 导出 | migration m20261003_000001；src/audit/*；菜单 4000-4002；perms system:audit-change:* |
| 集成开放 | sys_webhook_event 事件目录（16 种子）+ subscribed_events 订阅过滤（NULL=全部）+ test-send + AK/SK（X-CA 签名+nonce 防重放+SK AES-GCM 信封加密+rotate/revoke+/open/v1/profile） | m20261003_000002；middleware/ak_sign.rs（自带 metrics）；perms system:webhook:event:* |
| 告警引擎 | sys_alert_rule + 评估引擎（真实指标源）+ 静默期 + 消息中心联动 + evaluate | m20261003_000003；菜单 4110；perms monitor:alert:* |
| 监控增强 | /monitor/db-pool（sqlx pool 三方言分支）+ /common/global-search（10 域聚合+逐域权限+租户隔离） | monitor_server_handler/common_search_handler |
| OpenAPI | utoipa paths 338→354（含全部新域）；Swagger UI 本地自托管已就绪 | src/docs.rs |
| ZERO-DEP v5 | 已由前期轮次落地（本轮核实：shared_store trait+LocalStore 纯 SQL+RedisStore S1 双写+[cache].mode auto/local/redis） | src/shared_store/*；m20261001 |

### 5.2 交付域清单（前端）

- 变更留痕页（行展开 before/after diff 双栏）、告警规则 CRUD 页、webHook 事件目录对话框+订阅多选+测试发送、PAT 页 AK 开通/轮换/吊销、命令面板全局搜索（防抖+竞态丢弃）、健康页 db-pool 卡片、operlog 链完整性校验入口、**el-select aria 48 文件全量**；i18n 双语同步。

### 5.3 验证终态

- 后端：cargo check / clippy --all-targets -D warnings 全绿；cargo test --lib **1096 passed**（新增 ak_sign 6 用例、audit_change、webhook_event、common_search、db_pool 集成测试）
- 前端：vue-tsc / eslint --max-warnings 0 全绿；vitest **835/835**
- 三迁移幂等兜底：initialize/mod.rs `ensure_audit_change_tables` / `ensure_webhook_event_tables` / `ensure_alert_rule_tables`（DDL/种子与迁移逐字段一致）

### 5.4 登记事项

- remote 凭据脱敏端到端验证受沙箱非交互环境限制（helper 链行为异常），已实证：URL 清理 ✓ / 凭据管理器存储 ✓ / credential fill 通路 ✓ / HTTP 认证 200 ✓；最终确认待真实终端 `git ls-remote origin`，失败可回退 URL 内嵌（token 备份于凭据管理器）。
- 迁移与 initialize 兜底为双写惯例（一致性无契约测试兜底）——fix-be 建议 #5 登记测试健壮性专项。
- webHook 订阅双轨（存量 event_types 逗号口径 vs 新 subscribed_events JSON 口径）——fix-be 建议 #3 登记后续合并计划。
- 并行集成测试 2 用例偶发干扰（sys_config_dict::test_dict_type_chain / sys_http_debug 外部传输）→ 测试健壮性专项

---

## 六、2026-10-04 落地核查与剩余项执行记录（v1.1）

> 触发：福哥指令「深入核查本方案落地执行情况 → 按推荐方案执行所有剩余项全部优化修复（每项同步修复影响面，真实实现零占位）→ 全量验证 → git」。

### 6.1 落地核查结论

§三/§五 执行清单经 Explore 子代理逐项回代码取证：**19 项中 17 项已落地**（S1/C1-C5/I1-I2/V1-V7/G2/G9/G10/G15/A1/A2 ✅），B 级 4 项与 2 处收敛空间处置如下：

| 项 | 处置 | 理由/落点 |
|---|---|---|
| A1/A2 | ✅ 已落地（本轮核验确认） | initialize 失实文案已清除；config 页 configTomlTip 提示已上线（zh/en） |
| B1 | 登记维持 | ZERO-DEP v5 整方案待拍板 |
| B2 | **登记不动**（拍板项） | push 依赖 URL 内嵌 token（沙箱非交互环境 git.exe 受限），改 credential 链路需福哥终端操作拍板 |
| B3 | **登记维持** | useTableColumns 0 视图使用 = 需求未验证，强制接入属为接而接 |
| B4 | ✅ **本轮落地** | 详见 6.2 |
| C1-C9 | 维持不做 | 复核理由仍成立（C7 的 e2e 竞态已于十轮循环中实质增强） |
| D1-D4 | ✅ 本轮文档回填 | D1（R9-ERR-004 已修）/ D2/D3（AI 本体已落地）/ D4（陈旧行订正）状态已随 §四/§五 订正块与 10-04 核查报告确认 |
| V1 收敛 | **登记不改造** | 14 页手写排序透传工作正常，useCrudTable 全局收敛风险 > 收益 |
| V8 收敛 | **登记不改造** | task 页条件轮询（running 时 5s 自启自停）比 useAutoRefresh 固定间隔更贴场景 |

### 6.2 B4 强制首登改密（开关式落地）

**设计原则**：默认关闭 = 现有行为零变化（e2e/演示/存量用户不受影响），生产者可显式开启。

- **迁移 `m20261004_000003_force_pwd_change`**：sys_user 加列 `must_change_pwd CHAR(1) DEFAULT '0'`（仅建列时回填 admin='1'，防存量库重跑误标）+ sys_config 种子 `sys.user.forceFirstLoginChangePwd='false'`（INSERT OR IGNORE 不 UPDATE，尊重已改值）；
- **标志真实计算**：`auth_service.get_info` 的 `is_default_modify_pwd` 由历史恒 false 死代码改为 `user.must_change_pwd == '1'` 真实判定；新增 `GetInfoVo.must_change_password`（服务端单点判定 = 开关 && (初始未改 || 过期)，fail-safe 关闭态）；
- **标志生命周期**：个人改密 `update_user_password` 成功清除；管理员 `reset_user_pwd` 置回 '1'（重置=新初始密码语义）；租户管理员创建为 '0'；
- **initialize 兜底**：`ensure_user_must_change_pwd_column`（幂等加列 + admin 标记 + config 种子，与迁移同口径）；
- **前端**：store.mustChangePassword 落库（缺字段 fail-safe false）→ 强制 alert（不可关闭）跳 Profile resetPwd → 路由守卫拦截其它路由（仅放行 Profile）→ 改密成功 pwd_ver 失效重登 → 标志已清自然放行（闭环）；
- **修复过程记录**：迁移 has_column 的 SQLite PRAGMA 分支首版漏了 name 过滤（PRAGMA 返回全部列 ⇒ 恒"列存在" ⇒ ALTER 永不执行），测试 `no such column: sys_user.must_change_pwd` 实证暴露后修正（7 个受影响测试转绿）。

### 6.3 新增域表问题修复（6 表补录，附件一 §五/§5.7）

R-1 tokenRevocationCleanup 调度任务 / R-2 role_field_perm 角色删除级联 / R-3 alert_rule enabled 索引 / R-4 alert_rule 导出 EXPORT_MAX_ROWS / R-5 webhook_event.enabled 激活（后端端点 + 菜单 3564 + 前端 switch + 订阅/测试发送闸门）——全部真实实现，见附件一 §5.7 回执。

### 6.4 验证终态（2026-10-04）

- 后端：cargo check ✓；cargo test --lib 全量（含 B4/6 表修复回归）；cargo clippy --all-targets -D warnings ✓（结果见本轮提交核验）
- 前端：vue-tsc ✓；vitest **880/880** ✓
- 环境事故记录：Docker Desktop 于会话中两次崩溃（WSL 高负载），恢复链 = run_in_background 拉 GUI → compose up → 后端经 node detached 启动器重建；测试数据不受影响
