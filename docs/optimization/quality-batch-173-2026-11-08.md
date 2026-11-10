# 质量批次 b173 台账（2026-11-08）

> 主题：**类型欠债首次清偿（N-169-A 动手）——502 → **395**（-107，-21%），零逐文件退步**。
> 按族根修而不是散点 cast：三个家族里两个挖出了**真运行时洞**（Cron 清空 NaN 化、
> EP input-number 双向不对称），全部真实实现。

## 1 家族分析与根修

### 1.1 `number | undefined` 族（37 条 → 0）

| 子族 | 条数 | 根修 |
|---|---|---|
| `pageAfterEmptyResult(queryParams.pageNum, …)` | 9 | **工具签名收宽**（`useCrudTable.ts`）：pageNum 类型上可缺省（PageDomain 可选键）、运行时分页器恒保证——`?? 1` 在根上清偿，9 个调用点不必各自 `!` |
| el-input-number 双向不对称 | 11 | **EP 实证**（`input-number.d.ts`）：prop `modelValue: number \| null`（读）与 emit `number \| undefined`（清空）——v-model 永远无法双向自洽。分两路：本地必填字段只修写回（`$event ?? 默认值`，默认值逐一核对语义：days 1 / orderNum 0 / expireDays 90 / maxSteps 50）；Vo 可选字段两侧归一（alert threshold 0 / silentMinutes 30、rateLimit capacity 1 / refillPerSecond 0.1、webHook timeoutSecs 1） |
| CronField 全套绑定 | 16 | 见 §1.2 |
| store 类型谎言 | 2 | `settings.ts`：`{...DEFAULT_USER_PREFS, ...Partial<UserPrefs>}` 被 TS 推成每键 `\| undefined`，谎言传遍消费者——运行时恒完整，`as UserPrefs` 收回真相 |
| 页面级守卫不可见 | 4 | authUser roleId（页尾守卫保证：深链非法 ⇒ 列表空 ⇒ 按钮不可达）、flow actToUserId（needsTargetUser computed 守卫）——`!` 收窄 + 注释指向守卫 |
| 行 id 恒有 | 6 | UserFormDialog scimRoleIds.includes / view.vue postIds·roleIds.includes / user handleViewData——列表行是持久化实体，id 恒有 |
| 工具签名收宽 | 3 | workbench goToNotice（签名收宽 + 空守卫——无 id 不该导航，防御真实形状不是消音） |

### 1.2 Cron 清空 NaN 化（真运行时洞，16 条连根）

**实锤链路**：清空 `cycle01` 输入 ⇒ EP `update:modelValue` 发 `undefined` ⇒ 直写
`ref<number>` ⇒ sync watch 调 `checkNumber(undefined,…)` ⇒ `Math.floor(undefined)=NaN`，
**NaN 不命中 `< min` 也不命中 `> max` 分支 ⇒ 原样返回 NaN** ⇒ watch 把 NaN 写回 ⇒
cron 表达式拼出 **`NaN-NaN`**。类型报错只是这个洞的影子。

修复两层：
1. `checkNumber` 对非有限值回退下界（一处修复全部调用路径——watch 把合法边界值写回）；
2. CronField 模板 18 处绑定显式化：6×el-input-number + 2×el-select 走
   `normalizeNum(v, fallback, [min, max])`（非数值 ⇒ 语义默认，数值 ⇒ check 夹取；
   新增 `avgSecondMax` computed 与步长校正 watch 同公式），10×el-radio 用
   `$event as number` 收窄（`:value` 全为字面量 number）。

回归锁：main F57（Cron 生成器双向回传链）**14/14 全绿**（七字段页签/回显/执行时间
预览/重置/确定写回）；`useCron.test.ts` 35 例绿。

### 1.3 `CheckboxValueType` 族（11 行 → 0）

el-checkbox emit 是宽松联合（string|number|boolean）。boolean 语义复选框统一
`$event === true` 收窄（ExcelImportDialog / RightToolbar / flow designer / login /
ip-location / message channel / DataScopeDialog ×3——后者 @change 处理器同步收窄）。
**根修一处**：`LoginForm.rememberMe` 类型 `boolean | string` 里的 string 臂是死分支
（init false / 恢复 Boolean() / 复选框写 boolean），改必填 boolean。

### 1.4 `DefaultRow → Vo` 族（Top 7 文件 50 条 → 0）

el-table 作用域插槽 `scope.row` 类型为 DefaultRow，传给强类型处理器全部 TS2345。
调用点 cast（b172 `scope.row as SysTask` 先例）：auditChange SysAuditChange ×6 /
file FileInfo ×6 / flow SysFlowTask ×7 + FlowDemoDoc ×2 / oauth client
SsoClientVo ×6 + SsoClientUpsertDto ×1 / tenant TenantVo ×8 / webHook SysWebHook ×6 /
recording OpRecording ×5 + OpRecordingStep ×1 + `{stepId}` ×1 + OpReplayRun ×1。
其余 ~53 条分布在长尾文件，留给后续批（N-169-A 继续挂）。

## 2 连带修复（守卫把本轮改动拦下的三处）

1. **图标注册表**：任务页新图标 `VideoCamera` 未登记 ⇒ elementIcons.guard 红——
   `svgicon.ts` import + 注册表 + `vue-globals.d.ts` GlobalComponents 三处同步
   （第三处由 vueGlobals.guard 抓出：运行时注册了但类型层不知道 ⇒ strictTemplates
   假"未注册组件"）。
2. **源码契约锚**：flow `countersign.link.test` 断言 `openAct(row, 'countersign')`
   字面——cast 后锚随之更新（语义不变，注释说明）。
3. **产物预检**：e2e 首跑 UNRUN（vue-globals.d.ts 比产物新 2.1 分钟）——类型文件
   也是源码，重建后复跑。

## 3 验证

- **类型**：vue-tsc 全量 **395 / 502，-107（-21%），零逐文件退步**；
  基线 `check-vuetsc.mjs --update-baseline` 先比后写落盘（402 → oauth client 改用作用域内
  别名 SsoClient/SsoClientForm 后复落 **395**——eslint `vue/no-undef-properties` 拦下
  未导入类型名，别名精确匹配反而又消 7 条）；
  vuetsc 门禁 PASS（探针 2 条全命中 ⇒ 类型面活）。
- **单测**：vitest 全量 **273 文件 / 2698 例全绿**（中途 2 条被守卫拦下并修复：
  图标注册 ×2）。
- **E2E（变化面）**：F57 Cron 回传链 **14/14**；F158 录制 **20/20**（含 ⑲⑳）——
  两者都是本轮模板重写页的回归锁。
- **门禁**：vuetsc / prettier / prettiersynth 全 PASS；actgate 全站复跑见 §3 执行记录。
- axum 零改动。

## 4 剩余挂账

- N-169-A：395 条（DefaultRow 长尾 + TS2322 prop 族余量），跨批继续。
- N-167-A / N-172-A：维持。

## 3 门禁执行记录（补记）

- **actgate**：`--gate` 全站复跑 **PASS 356.4s**——`463 动作 / 覆盖 462（99.8%）/
  点击证据 395 / backlog 42 / stateLocked 26` 与基线一致，**逐页明细与基线完全一致**
  （本轮 50 处 cast + 30 处模板归一化均为运行时等价改写，动作面零漂移）；
- **e2e 产物预检**：F57 首跑 UNRUN（`vue-globals.d.ts` 比产物新 2.1 分钟——类型文件
  也是源码），重建复跑；**axum 零改动，后端进程未重启**（b172 的进程继续服务）。

## 5 悬挂提交审计

lint-staged 四条备份逐条回查后归档（archived 114→118，链尾 221c9fd）：

- **8ef62ca**（d2f51aa 提交时）：**staged 面树哈希尺成立**——对 CronField+useCron
  diff 空输出；整树含当时尚未提交的 30 文件（后由 46e14ef 落库）；
- **4fc5d09**（types 首次尝试，eslint `vue/no-undef-properties` 拦下回滚）：
  **语义等价尺**（如实记档）——与 46e14ef 差 2 files 恰是后来的两处演变
  （oauth cast 改作用域内别名 SsoClient/SsoClientForm＝SsoClientVo 的同型
  re-export + 基线 402→395 复落），实质变化全部落进最终提交；
- **7bb792b**（types 二次尝试，commitlint type-enum 拦下回滚）：**整树尺成立**
  ——commit-msg 钩子不动文件，与 46e14ef diff 空；
- **070be81**（46e14ef 提交时）：**整树树哈希尺成立**——diff 空输出；
- 复审：`✅ 无新增不可达提交`（覆盖 118 枚逐枚核对通过）。
