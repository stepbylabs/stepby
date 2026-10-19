# 批六十九 —— 循环测试深化：信息捕获闭环 + 审计降噪 + 负载稳健性（b68 续）

> 日期：2026-10-15　范围：`stepby-vue`（e2e 捕获与用例）/ `stepby-axum`（审计降噪）/ 根仓文档
> 主题：按循环流程（覆盖分析 → 增强 → 测试 → 捕获 → 修复 → 复测）执行至少 3 轮至零错误警告。

---

## 一、R1 摸底分析（页面×按钮×数据×捕获面）

### 1.1 覆盖面盘点

- 140 features × 1204 断言；goto/动态路由/菜单点击三路导航合并后，全部 views 页面均有引用；
  瘦覆盖点逐一核验：`monitor/cache`、`monitor/health` 在 F22 硬编码页面扫描内；`my-session`/
  `my-login` 为**空目录本地残留**（git 未跟踪，已清除）。
- 捕获面既有能力：console error（含 EXT_NOISE 过滤）、网络 4xx/5xx、后端日志 ERROR/WARN
  聚合摘要（summarizeBackendLogErrors）、F135 运行时 metrics、capture-hub（Toast/pageerror/
  netFails/slowReqs/swallowed 镜像 + 失败自动取证）。

### 1.2 捕获面缺口（本批主攻）

**capture-hub 的数据只在用例失败时被 flush 消费——全绿运行的整轮异常样本完全不可见**：
- `pageerror`（未捕获页面异常）从未进汇总/报告/退出码；
- 全轮 Toast 流（含错误语义反馈）无聚合视图。

### 1.3 数据合理性审计（只读 API 探查）

- 用户/字典 e2e 残留 0（自清理闭环有效）；
- notice "e2e" 6 条为种子/系统告警公告（查询参数名误用致假阳性，非残留）；
- oper_log 总量 100054（90 天保留期内多轮开发+测试累积，规模合理），**真实失败（status=1）
  5641 条**、均为负路径探针/渠道测试的预期写库；
- **异常发现：最近 100 条 oper_log 中 97 条是 `/monitor/frontendError/report` 遥测上报**——
  每次页面导航的 vitals 批量上报各写一条操作日志，审计流水被遥测刷屏，真实失败审计信号
  （400/403/404）被淹没 → R2 修复项（见 §三）。

## 二、R2 增强 ①：信息捕获闭环（main.mjs）

终局汇聚三通道（`summarizeBackendLogErrors` 之后、报告落盘之前）：

1. **pageerror 聚合**（`[pageerror]` 前缀镜像 → 数字归一化去重 Top10）——**计入退出码**
   （未捕获异常 = 真缺陷，`failed===0 && pageErrors===0` 才 EXIT=0）；
2. **可疑 Toast 聚合**（命中 失败/错误/异常/超时/无权限/invalid/denied 语义 → Top10）——
   供人工信噪比分析，不参与判红（负路径用例的预期反馈也在列，与 record 条目对账）；
3. **hub 镜像 console error**（与 page.on('console') 双源交叉，防单通道漏采）。

报告 JSON 新增 `pageErrors / suspiciousToasts / toastTotal` 字段。

## 三、R2 增强 ②：审计降噪——遥测通道退出 oper_log（axum）

- **修复**：`oper_log_middleware` 新增 `is_telemetry_path`（精确匹配
  `/monitor/frontendError/report`，拒绝前缀通配防误伤），命中直接放行不记录；
- **理由**：遥测已有专属存储与审计面（sys_frontend_error 表 + 错误列表/统计页），oper_log
  记录属**重复写入**——每页导航数次 POST 把操作审计刷成遥测流水（本机实证 97/100）；
- **验证**：单测 `test_telemetry_path_exact_match`（含相近路径不误伤 5 例）；
  重启后实测探针上报 200/reported=1 且 oper_log 无新增行（重启前历史行不受影响）；
- **真实数据态复核**（轮 3 窗口，SQLite 只读直查）：重启（21:32，排除生效）后 oper_log
  新增 **370 行 = 369 真实业务操作 + 1 行 `DELETE /monitor/frontendError/{id}`**
  （e2e 清理前端错误列表——精确匹配的正确保留：相近但不相同的业务写接口未被误伤），
  **遥测行 0**；对比排除前"最近 100 条中 97 条遥测"，审计流水信噪比恢复。
- 上报链路本身零改动（关闭态安全：默认部署行为仅"审计更干净"）。

## 四、R2 增强 ③：负载稳健性（F36 waitFor 化）

- 轮 1 全量出现 4 失败（F32×2 + F36×2），取证：12:48-12:52 后端 `sqlx::pool::acquire` WARN
  （SQLite 连接池争用窗口，b64 已知环境模式）+ 同窗口 3×503 /monitor/server；
- F32 单跑复验 **EXIT=0**（三判据：时间点/负载/干净单跑成立 → 环境性非回归）；
- F36 根因为历史用例固定 `sleep(800)` 等待懒加载渲染，高负载下不足 → 改 `waitBodyText`
  helper（`waitForFunction` 8s 上限 + 探针正则参数化，超时降级读取实际值保留诊断信息）；
  单跑复验 10/10 绿。

## 五、循环轮记录（全量真实执行）

| 轮次 | 结果 | 判定与动作 |
|---|---|---|
| 轮 1 | 1200/1204（4 失败：F32×2/F36×2），pageerror=0，可疑 Toast 3 条均为负路径预期 | F32 环境性（单跑绿）；F36 脚本稳健性缺陷（sleep→waitFor 修复） |
| 轮 2 | **1204/1204 / 0 失败 / pageerror=0**，EXIT=0；可疑 Toast 3 条（验证码错误/SQL 模板校验/流程图校验——均为负路径预期反馈）；consoleErrors 8 + networkErrors 8 一一对应且全为负路径探针（403 register、401 unlock/login、400 channel/aiConfig/totp/dataset）；后端窗口（13:38–14:01 UTC）**0 ERROR / 0 WARN**（轮 1 的池争用噪声未复现） | 全绿无待修缺陷；唯一信号损耗点：hub 镜像 40 条 console error 中约 38 条为已知环境噪声（扩展 CSP + Playwright 阻断 SW），仅 2 条真实（均为负路径 400）——噪声与真错误混排，双源交叉价值被稀释 → 轮 3 信噪比治理（见 §七） |
| 轮 3 | **1204/1204 / 0 失败 / pageerror=0**，EXIT=0（33m44s）；hub 分类增强生效：镜像 40 条 = 已知环境噪声 38 + 未分类 2（2 条均为负路径 400 资源加载，与 networkErrors 对账一致）；可疑 Toast 3 条、consoleErrors 8、networkErrors 8 与轮 2 完全一致（负路径集合稳定复现，无新异常） | 三轮达标：全绿 + 零未捕获异常 + 全部残留告警可分类为预期负路径/环境噪声；无待修缺陷，循环收口 |

## 六、后端门禁（每轮修复后全跑）

| 门禁 | 结果 |
|---|---|
| cargo fmt --check | **PASS**（0 diff） |
| cargo clippy --lib --tests -D warnings | **PASS**（EXIT=0；仅增量锁文件删除的 os error 5 噪声警告，非代码问题） |
| cargo test --lib | **1371 passed / 1 failed**：`integration_tests::ai_config::test_ai_config_platform_only`——三判据环境性（①与上轮同点同例；②模块级 7/7 全绿含该例；③单跑 EXIT=0 3.86s），全量 1372 并行下 config 加载竞态，非回归（本批 axum 改动仅 oper_log.rs 遥测排除，与该用例无交集）；轮间遭遇 rustc 1.99 ICE，清增量缓存解决，详见 §八 |
| 公开仓 CI（GitHub） | **双仓四绿**：axum `973c02a`（CI + Security Scan）、vue `7f3e472`（CI + Security Scan）均 success（CI 全量 test 环境未复现本地 flake） |

## 七、R2 增强 ④：hub 镜像信噪比治理（轮 2→轮 3 之间）

- **问题**：capture-hub 镜像 console error 是**原始流**（不含主通道 EXT_NOISE 过滤），轮 2
  40 条中约 38 条是已知环境噪声（chrome-extension CSP 字体拦截 + Playwright 阻断
  serviceWorkers:'block' 注册），仅 2 条真实（均为负路径 400 资源加载——hub 镜像覆盖面
  窄于主通道的 8 条，双源互补各有漏采，这正是保留双通道的理由）。原始混排下"40 条里挑
  1 条真错误靠眼力"——双源交叉的设计价值被噪声稀释。
- **修复**：终局汇聚处按主通道同口径分类（`HUB_NOISE_RE` = EXT_NOISE_RE 源 + SW 阻断
  文案），环境噪声只计数，「未分类」条目才逐条打印；报告 JSON 新增
  `hubConsoleErrors: { total, noise, unclassified }` 供轮间对账（未分类数环比上升 = 新信号）。
- **验证**：分类正则单点验证 5 例（扩展 CSP/SW 阻断→噪声；4xx 资源加载/真实异常→真信号），
  `node --check` 通过；轮 3 全量终验（38 噪声 + 2 未分类且 2 条均与 networkErrors 对账一致）。

## 八、方法论沉淀

1. **捕获了却没人看 = 没捕获**：信息采集基建（capture-hub）若只在失败路径消费，全绿运行的
   异常样本全部丢失——采集通道必须在终局无条件汇聚并进报告。
2. **机器遥测不进操作审计**：telemetry/report 类机器通道与人类操作审计分离，否则审计流水
   被高频遥测淹没（本例 97/100）。排除判定用精确枚举不用前缀通配（防误伤业务写接口）。
3. **`sleep` 等待是负载脆弱点**：任何"固定等待 + 断言"用例在高负载窗口（SQLite 池争用）
   都是潜在假失败——waitFor 化要作为常驻巡查项（本轮即从既有 140 feature 中揪出 1 处）。
4. **查询参数名必须对 DTO**：`businessStatus`/`title` 等杜撰参数名会被 handler 静默忽略，
   产生"10 万失败"式假阳性——探查前先查 DTO 字段定义。
5. **双源交叉要先除噪再比对**：镜像/备份采集通道与主通道口径不一致时（一个过滤一个不过），
   先把已知环境噪声按同一口径分类计数，只让「未分类」进入人工视野——否则噪声量会淹没
   交叉比对本身（hub 40 条中 38 噪声 vs 主通道 8 条全真实）。

## 九、环境事件实录

- rustc 1.99.0 clippy ICE（`migration` crate 编译器内部 panic）：非代码问题，`cargo clean -p
  migration` + 删 `target/debug/incremental` 后恢复（ICE 处置惯例：先清增量缓存再怀疑代码）。
- `cargo build` 链接失败 os error 5：运行中后端进程锁定 exe——先 Stop 计划任务再编译（重启
  流程固化为 stop→build→start→StartTime 核验）。

