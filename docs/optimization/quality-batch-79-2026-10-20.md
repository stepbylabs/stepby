# 批七十九（2026-10-20）：R-28~R-32 全部落地 + 三轮收口——四个真产品缺陷、多处判据自欺订正、两条"采了不判"变成棘轮

> 起因：福哥指令「深入分析所有剩余项是否有更好的解决方案 → 执行所有剩余项的优化修复（每项执行后
> 一并修复有影响的地方）→ 保证每条链路真跑通 → 核查落地、更新脚本与文档（预先存在的问题也一并修）→
> 分析悬挂提交 → 修完错误警告后 git」。
>
> 方法沿用 b78：**先证明测的是这棵树**，判据缺陷与产品缺陷分开记，判据出问题一律修判据而不是改断言
> 把红洗绿；每一条因果结论都必须有一手取证，转述（含我自己上一轮的推断）一律复核后才写。

## 0. 一句话结论

五个剩余项全部落地，并挖出**四个真实的产品缺陷**：
1. 富文本表单"打开、一个字没改、点关闭"会弹「当前表单内容尚未保存」——根因是 Quill 初始化把纯文本
   规范化成 `<p>…</p>` 回写表单，而 **Quill 把这笔程序写入也报成 `source='user'`**（dev 打印实测），
   所以按 `source` 过滤的修法无效（§2）。
2. **表单校验的拒绝逸出成 unhandledrejection（P1）**：`await ref.value?.validate()` 裸写在点击处理器里，
   校验失败 ⇒ ErrorBoundary 接管 ⇒ **整页被换成「页面加载失败」兜底**，用户看不到"哪一格没填"。全仓 6 处调用点
   里 4 处是这个形态，另有 2 处早已写对（`.catch(() => false)` + 注释点名该风险）⇒ 规则存在但没锁
   （§7.1，新增单一入口 `utils/formValidate` + 形状锁）。
3. **HTTP 调试器把 axios 技术串当失败结局显示（P2）**（`Request failed with status code 400`），
   后端按统一错误契约准备好的中文原因只在 Toast 里（§7 表 4）。
4. **公告 `isRead` 是"前端一直在读、后端从来没有发"的字段（P3）**：已读态刷新后整页退回「未读」，
   而同一时刻铃铛角标（服务端 `count_unread`）显示 0 —— 同一事实两个界面各说各话（§7.4）。

同轮修掉**四处"判据自己在骗人"**：扫描器对守卫的应答选择器在中文环境命中数为 0（b78 注释里写"点确定"，
实际一下都没点到）、动作清单把已测过的控件记成盲区（动态计数/徽章/状态成对文案）、
INTERACT 基线只写在文档里（54/56 两处口径漂移）、
**`.el-message-box:visible` 写进浏览器原生 `querySelector` ⇒ 必抛 SyntaxError 又被 `.catch(() => '')`
咽成空串**（"判据没跑"被读成"跑了且结果为空"，已上常驻锁 `pw-pseudo-in-dom`）。
另把分片边界从手抄改为注册表派生，把外链判据从"等 popup 真加载"改为"断 `window.open` 入参"，
把树表展开判据从"数 DOM 节点"改为"数可见行 + 双向对账"。

**收口末程又抓到两个"判据基础设施自己骗人"**（都不是产品缺陷，但都会让**下一批**读到一个假绿）：
① `run-gates.py` 的汇总把 `clippy` 的退出码 101 **算进 PASS**（标签写 `FAIL(101)`，计数按 `rc == 1`），
实测打的是 `PASS 31 / FAIL 2` 且被点名的没有 clippy——它当时是真的编译失败（§7.27）；
② `seed_diff.py` 拿一个 **0 字节空种子库**比出"零漂移 PASS"——因为它的 R3 方向语义
（"运行库有、种子无 = 运行数据不计失败"）天然把"没建库"读成"没漂移"（§7.28）。
两条同属《门禁全景》前言第 ⑤ 条那一族：**"取不到数"不得读成"没有退步"**；
本批把它们的修法都做成"先证明前置成立，再谈结论"，并各配一条 `--selftest` 双向 + 变异证伪。

**本批自己产出的两个缺陷也被门禁拦下**（不是产品存量，记下来是因为它们同样会伤下一次跑批）：
① P3 新增的行内已读查询没带租户谓词，而同屏铃铛 `count_unread` 带了 ⇒ `tenant-audit` R1 直接红，
改成同源谓词后门禁转绿（§7.10）；② 本批新入库的门禁载体 `run-gates.py` 在中文 Windows 上
打完汇总就 `UnicodeEncodeError` 裸栈——"哪几把红了"被编码异常吃掉、退出码与门禁 FAIL 不可区分（§7.11）。

## 1. 服务身份（先证明"测的是这棵树"）

| 判据 | 实测 |
|---|---|
| 监听 8080 的进程 | **六段第三轮起跑时实测 pid 11892**（`Get-NetTCPConnection -LocalPort 8080` 反查 `Path`），路径 `D:\Projects\stepby\stepby-axum\target\debug\stepby-axum.exe` = 本仓当前树；§8 那两轮复跑时是 pid 25864（同一路径）。本批先后重启多次：R-32b Editor 改造后、P1/P2/P3 前端改造后、R-31/notice 后端改造后、§7.10 租户谓词修正后 |
| 前端产物 | `build:embedded`（实测 17.9s）→ `rm -rf frontend-dist && cp -r dist/. stepby-axum/frontend-dist/` → **重启后端**；`/index.html` 实际返回 chunk `static/js/index-BAE7_ZfO.js`，与 `stepby-vue/dist/static/js/index-BAE7_ZfO.js` 逐字相等（早先一轮的 `index-CgsJRjla.js` 已被后续构建取代，两处必须同时看才算"测的是这棵树"）。**六段第三轮起跑后再次核对：`curl /index.html` 与 `frontend-dist/static/js/` 双向都是 `index-BAE7_ZfO.js`** |
| `/health` | `HTTP 200`；`/captchaImage` 返回 `code=200`（该档 `captchaEnabled=false` 是测试基线钳制态） |

**本批踩过并当场记下的坑（值得进 RUN-RECIPE）**：第一次改完 Editor 后只跑了 `build:embedded`，
产物落在 `stepby-vue/dist/`，**没有同步进 `frontend-dist/`**，于是复验探针测的仍是旧构建，
结论是"修复无效"。差一步就据此回滚代码。嵌入档的完整链路是
`build:embedded` → `cp dist/. ../stepby-axum/frontend-dist/` → 重启后端（RUN-RECIPE §2/§7 早已写明，
这次是我没照做）。**判据：复验前必须核对 `/index.html` 返回的 chunk hash 与本次构建产物一致。**

## 2. R-32：从"扫描器残留"追到一个产品缺陷（取证链完整可复现）

### 2.1 现象与第一轮取证

b78 立案时看到的是"INTERACT 扫描在 `/system/notice` 结束残留编辑框 + 守卫 msgbox ×2"，
定性为"扫描器自诱导、非产品错误"。本轮先用最小探针复现（`_scratch/probe-guard.mjs`）：

| 探针步骤 | 实测 |
|---|---|
| 打开「修改公告管理」，**零输入** | 对话框可见，无 msgbox |
| 按一次 Esc | 弹出 msgbox：标题`提示`、正文`当前表单内容尚未保存，确定要离开吗？` |
| 该 msgbox 的按钮 | `取 消`(default) + **`不保存并离开`(`el-button--primary`)** |
| 现有扫描器选择器命中数 | `button:has-text("确定"),("确 定"),("OK"),("Leave")` ⇒ **0** |
| 再按一次 Esc | msgbox 消失（Esc = 取消），**编辑框仍开** |

⇒ 两个结论，都不是推测：
1. **判据缺陷**：b78 的 `dismissOverlays` 注释写"弹守卫时点『确定』是安全的"，而守卫确认按钮的真实文案是
   i18n `common.leaveWithoutSaving` =「不保存并离开」，中文环境下四个候选文案一个都不命中 ⇒ 从未点到过；
   关不掉就每轮再 Esc/点 ×，每次再叠一个守卫框 ⇒ 这就是"残留 msgbox ×2"。
2. **产品缺陷**：扫描器从不输入内容，守卫却弹出 ⇒ "打开即脏"是真的，与扫描器无关。

### 2.2 脏从哪里来（三轮取证，第一轮结论被证伪）

| 轮次 | 手段 | 结论 |
|---|---|---|
| ① 推断 | 看到 `<editor>` 就认定是 Quill 回写 | **被证伪**：改完单向绑定后生产产物上守卫照弹 |
| ② DOM 采样 | 对比 API 返回值与编辑器 DOM | API `noticeContent="新版本内容"`，DOM=`<p>新版本内容</p>`；但 `form` 取数路径错（从 body 向下找 `modelValue` 命中了别的控件）⇒ 该轮的"数据丢失回归"结论**不成立，是探针坏了** |
| ③ DEV 精确采样 | 起 vite dev（`__vueParentComponent`），从 `.ql-editor` **向上**找实例，按时间片读 form | form 出现的第一帧 `noticeContent` 已是 `<p>新版本内容</p>`，此后 1.8s 内不再变化 ⇒ 规范化写入发生在 `useCrudTable` 的 nextTick 快照之前/之间 |
| ④ 定性 | 在 `handleEditorTextChange` 里打印 `source`（一次性诊断） | **初始化那一笔 text-change 的 `source` 就是 `user`** |

④ 是关键：Quill 的编辑区是 contenteditable，程序写 `innerHTML` 会被它自己的 MutationObserver 当成用户改动。
所以 `if (source === 'user') 回写` 这种"看起来正确"的修法**在这个场景里没有信息量**——
如果我只跑到 ① 就动手，会留下一个改了等于没改的修复，并把错误因果写进注释。

### 2.3 落地实现

**产品侧** `stepby-vue/src/components/Editor/index.vue`：

- `v-model:content="modelValue"` → `:content="modelValue"` + `@text-change`，切断 vue-quill 对
  `update:content` 的无条件回写；
- 回写的判据取「**用户是否在编辑区/工具栏落下过操作**」：`keydown/mousedown/touchstart/paste/input/compositionstart`
  任一命中即置 `userArmed`（一次性，不回退），此后 text-change 才写回 modelValue。
  初始化阶段这些事件一个都不会触发 ⇒ 规范化不再污染表单；
- 工具栏容器额外挂 `mousedown`（**只改格式不改文本**的操作也必须算用户参与，否则丢格式）；
- `insertEmbed` / `format('image', false)` 走 Quill API、不产生上述事件 ⇒ 在 `handleUploadSuccess`
  与 image handler 里**显式同步**，保证"插图/删图后关闭有守卫"。

**扫描器侧** `stepby-vue/tests/e2e/collect-warnings.mjs`：

- 守卫文案不再手抄：从 `src/i18n/locales/{zh-CN,en-US}/common.ts` 解析 `unsavedConfirm` 作为唯一事实源，
  解析不到 ⇒ **直接抛错**（判据源缺失必须响亮失败，不许退化成"没有守卫"）；
- 应答一律点 `.el-message-box__btns button.el-button--primary`（EP 的 confirm 主按钮，与 locale 无关），
  无 primary 才回落文案枚举；
- **只应答守卫，不应答其它确认框**：删除/清空一类的主按钮会真的执行破坏性操作，广度巡检没资格按；
  识别依据是正文与守卫文案逐字一致；
- 循环顺序改为"先应答守卫再关主体"（脏表单的 before-close 不放行，先关是空转）；上限 4→6；
  循环耗尽仍残留 ⇒ 记 `guardLeftover` 信号，不再静默；
- 新增一类独立信号：**扫描器零输入 ⇒ 守卫每弹一次都是"打开即判脏"的误报**，单独计数进汇总与退出码，
  不与 dialog 混桶。

### 2.4 实测

四场景对照（`_scratch/probe-verify.mjs`，dev 与生产产物各跑，结论一致）：

| 场景 | 期望 | 实测 |
|---|---|---|
| 打开新增、零输入 → Esc | 不弹 | ✅ 守卫=0 |
| 打开编辑、零输入 → Esc | 不弹 | ✅ 守卫=0 |
| 打开编辑、真键入 → Esc | **必须弹** | ✅ 守卫=1 |
| 打开编辑、只点工具栏加粗（文本不变）→ Esc | **必须弹** | ✅ 守卫=1 |

③④ 是 ①② 的对照组：没有它们，"永不弹守卫"这种更坏的退化（静默丢掉用户改动）看不见。

该四场景已固化为 `deep-e2e.mjs` 模块 1 的 4 条 `record`（不再只活在临时探针里），
定向复跑 `--feature=1`：**81 ✅ / 0 ❌ / 3 SKIP，工具自曝 0，失败请求 0，EXIT=0**。

全站 INTERACT（56 页，修复后）：**有信号路由 0/56（b78 为 1/56）、守卫误弹 0 次/0 页、收尾残留浮层 0 个**，
交互覆盖计数与 b78 逐项同数（只读 68 / 新增 21 页开 19 / 行内 18 页开 18 / 导出 12 页物证 12）。

## 3. R-30a：盲区清单里 7/15 组是判据噪音，不是没测

`action-inventory.mjs` 的覆盖判据是"按钮文案在测试源码里出现过"。DOM 文案带着运行时状态，
原样比对必然把已测的记成盲区。b78 首轮 15 组盲区逐条定性：

| 形态 | 实例 | 定性 |
|---|---|---|
| 文案内插计数 | `批量已读 (0)` | **假盲区**——b78 已补该用例（模板就是 `批量已读 ({{n}})`） |
| 独立元素的徽章 | `我的通知\n6` | **假盲区**——innerText 把徽章挤成第二行 |
| 装饰箭头 | `查看全部快捷键 →` | **假盲区** |
| 同一按钮的两个状态文案 | `收起全部` / `展开全部`、`收起当前行` / `展开当前行` | **假盲区**——点过任一状态即等于点过该控件 |
| 其余 | 发送请求、更新 xdb 库、清空慢请求、导出租户数据包、提交请假单、添加规则、源码仓库、刷新信息、访问主页、保存排序、`展开/收起` | **真盲区** |

修法（`normalizeActionName` + `coverageKeys` + `makeCoveredChecker`）刻意保守，只做四类：
按行剔除纯数字徽章行、剥括号计数与装饰符、状态成对**同后缀**互换、斜杠并列**保持整串**。

明确**不做**的放松（都写成自检的反例钉住）：拆词匹配（`展开/收起` 不能因为源码里有"展开"就算覆盖）、
跨后缀互换（源码测过 `展开当前行` 不得顶替 `收起全部`）、不同数字互相顶替（`清空 3 天` ≠ `清空 30 天`）。
顺带剔掉 `controls` 里的 `el-id-3177-122`（EP 自动生成的 aria-label，既非文案也不可定位，只污染报告）。

自检 `--selftest` 双向 12 条（6 条必须判"已覆盖"、6 条必须判"未覆盖"），
**已接进 `scripts/run-gates.py` 的 GATES**（新增 `actsynth` 一项）——纯函数不启浏览器，
所以它有常驻载体；否则又变成"写了没接线=没写"。实测 `SYNTH_OK 动作名归一自检通过（12 条双向判据）`。

## 4. R-31：分档保留期——先把"暂缓"变成"能配"，再把默认钉成现状

b78 把"是否按 source 分开保留期"记为"收益待观测暂缓"。本轮重新定性：
**统一埋点表本身不是缺陷**（entity 注释与 b54 的保留期独立配置都写明这是设计），
但"按错误的 7 天清掉 99.93% 的采样"确实有害——性能回归往往隔几个月回头才对基线，
按周丢掉历史等于永远没有基线可比。开源用户要的正是"能自己选"，所以应当**提供开关**而不是搁置。

| 方案 | 代价 | 结论 |
|---|---|---|
| 拆表（vitals 独立表） | 迁移 + 双写 + API/前端全改 | 过度工程，否 |
| 搁置（b78 原结论） | 用户想留长历史也留不了 | 否（违背"能力齐备、用户自选"定位） |
| **新增可选档 `frontend_vital_retention_days`** | 配置 1 键 + 仓储 1 方法 + 调度 1 分支 | ✅ 采用 |

实现要点（默认值 = 现状 = 关闭态即安全态）：

- 配置类型为 `Option<i64>`，`None` ⇒ 调度层走**改造前那一条无条件删除**（同一函数、同一谓词）；
  `Some(d)` 且 `d == frontend_error_retention_days` ⇒ 仍短路为单档（平白拆两条 SQL 没有意义）；
  `Some(≤0)` ⇒ WARN 后回落单档。**`days=0` 的条件是"早于此刻"，等于删光全表**，
  所以这不是"取值不好看"而是数据销毁，必须拦（单测把 0/-1/-365 三个值都钉住）。
- 仓储 `delete_older_than_sources(cutoff, tenant_scope, SourceFilter)`；
  `SourceFilter` 用枚举 `Only / Except` 而不是 `include: bool`——布尔传反就是把"只清采样"执行成
  "清掉所有错误日志"，而这类物理删除不可回滚。空来源集合直接返回 0 且不执行
  （`IN ()` 非法、`NOT IN ()` 恒真 = 清全表，两种都比不清更糟）。
- 两档谓词互斥且并集覆盖全表 ⇒ 不存在漏清，也不存在同一行删两次。
- 多租户：两档删除**共用同一个 `tenant_scope` 参数**（铁律一：读侧与写侧同一谓词），
  单独锁一条"租户 1 清理不得动租户 2 的行"。
- 开关规范⑧登记：`integration_tests/mod.rs` 基线把 `frontend_vital_retention_days` 与
  `frontend_error_retention_days` 一并钳回 Default（本机 config 若留着 30，
  "清掉多少行"就随机器漂移）。
- 文档：`config.toml.example` 补齐 `[sys_log]` 段——顺带发现三个既有键
  （`frontend_error_retention_days` / `audit_change_retention_days` / `msg_send_log_retention_days`）
  **代码里有、模板里从来没写过**，运维看不出"可以分域调"（开关规范⑦欠账，本批补上）；
  `deploy/README.md` 能力矩阵新增一行。

## 5. R-30b：新增模块 87 承接真盲区，按副作用分级设计判据

`deep-e2e.mjs` 新增 `testModule87`（注册表 `87: testModule87`）。分级是这一节的设计前提：

- **零副作用**（纯前端状态 / 路由跳转 / popup）⇒ 真点 + 断言结果；
- **写库但影响面限于一行** ⇒ 真点 + 收尾还原；
- **不可逆或波及他人** ⇒ 只断言"闸门确实在"（确认框出现 → 取消 → 请求不得出网；
  能力位关 → 拿到诚实拒绝），**绝不真执行**。

最后一类是有意的执行边界，不是漏测，注释逐条写明理由：

| 动作 | 为什么到此为止 |
|---|---|
| 清空慢请求 | `SlowRequestBus` 是进程内全局环形缓冲，`clear()` 无条件清空 ⇒ 一按会抹掉本轮其它用例刚制造的证据，且不落库、不可恢复 |
| 导出租户数据包 | `export_tenant_package` 扫 33 张表把全量行导成单个 JSON 落盘 + 插 `backup_log` 行；admin 属 tenant 0 ⇒ 体量接近整库；产物只能靠轮转被动回收，测试无法自助清理，且同用户 60s 限流会让后续点击连锁失真 |
| 提交请假单 | 真提交会建单据 + 给审批人推 ws 待办 + 写 `flow_audit`；`/withdraw` 能撤单据但**撤不回已发出的通知与审计行** ⇒ 属"对他人可见的副作用"。改为断言"空必填被前端拦下 ⇒ `submit` 请求数为 0 且对话框仍开" |
| 保存排序（menu） | `order_num` 是平台级共享资源，误发一次 PUT 会改掉**所有租户**侧边栏顺序。改为断言 `useTreeTableSort` 的契约"未改动 ⇒ 不发请求 + 给可见提示" |

**一处定性订正（转述未经核实就会被写错）**：子代理报告把"清空慢请求"标为**跨租户隔离破口**。
回库核对 `src/observability/slow.rs:33-44`（记录确实无 tenant 字段）与 `clear()`（确实无过滤），
但 `monitor:slowSql:` 在 `src/common/tenant.rs:135` 的 `PLATFORM_ONLY_PERM_PREFIXES` 内
⇒ 它是**平台专属**能力，租户操作者既拿不到 perms 也被菜单剪除，"平台管理员清全局观测缓冲"
是既定语义（与清缓存、重启同级），**不是隔离缺陷**。上表的理由因此是测试工程理由，不是产品理由。

（其余各条用例与实测数字见 §7 复跑表。）

## 6. R-28：把基线从文档数字变成棘轮文件；把分片边界从手抄变成派生

两件事同源——**数字写在哪，哪就会漂移**：

1. `collect-warnings.mjs` 的 INTERACT 结论此前只写在 `TESTING.md`/`AGENTS.md` 正文里
   （"54/54 页 0 信号"），路由清单收到 56 条后就再没人对过账。本轮新增
   `collect-warnings-baseline.json` + `--gate` / `--update-baseline`：
   信号路由数、守卫误弹次数/页数、收尾残留浮层数**只许降不许升**，路由数不得减少；
   基线缺失 ⇒ **判红**（沿用 R-20 的纪律："判据没跑"与"跑了且干净"必须可区分）；
   基线未标 `full` ⇒ 拒绝比对；分段跑批（`ROUTE_ONLY`）禁止读写基线；
   实际采集页数 ≠ 计划页数 ⇒ 判红并明示"跑批中断"，不拿半截数据去比全站基线。
2. `deep-e2e.mjs` 新增 `--plan`：从注册表 `testFns` 派生模块总数与分片边界，
   顺带校验「编号 1..max 连续」（有空洞 ⇒ 退出码 2，因为分片会静默跳过那个编号）。
   此前 `--range=…/76-86` 手抄在 `RUN-RECIPE.md` 与 `AGENTS.md` 两处，
   本批加了 M87 之后，照旧文档跑最后一片会**静默少跑一个模块**而每段照样报绿
   ——与 b78 的"两份手抄路由清单"完全同类。`AGENTS.md` 与 `RUN-RECIPE §3.58.5` 已改为引用 `--plan`。

## 7. R-30b 二轮：M87 首跑 8 红 ⇒ 3 个真产品缺陷 + 4 类判据自欺

`--feature=87` 首轮 ✅32 / ❌8。逐条取证后，8 条红**没有一条是"产品按钮坏了"**，
但它们挖出了两个真缺陷和三处"判据在骗自己"：

| # | 红的那条 | 一手取证 | 定性 |
|---|---|---|---|
| 1 | 部门 / 菜单「展开/收起」切换生效 | 实测 `/system/menu` 折叠态 `{nodes:244, visible:8, expandedIcons:0}`、展开态 `{visible:244, expandedIcons:56}` ⇒ EP 树表**把子行留在 DOM 里** | **恒假判据**：`.el-table__row` 的 `count()` 数的是 DOM 节点，折叠/展开两态都是 244 ⇒ 这个判据**改一万次也不会绿**。必须按 `getClientRects()` 数可见行 + 展开图标数，并双向对账 |
| 2 | 观测「清空慢请求」必须先确认（`确认框文案=""`） | 直接跑 `document.querySelector('.el-message-box:visible')`：Chrome 151 抛 **`SyntaxError: … is not a valid selector`**（`:visible` 是 Playwright 专有伪类，浏览器原生 CSS 不认） | **判据没跑，却被读成"跑了且为空"**：外层 `.catch(() => '')` 把 SyntaxError 咽成空串。而同一时刻 harness 的 toast 证据里明明白白有「系统提示 确认清空所有慢请求记录？」⇒ 确认框弹了、判据没执行。同族教训在 `deep-e2e.mjs:6789` 早已记过一次（"浏览器原生 CSS 不认 `:visible`"），但**只写了解释、没上锁**，所以本批又踩 |
| 3 | 关于「源码仓库」/ 引导页「访问主页」打开新标签 | 关于页 8s 拿不到 popup 句柄（`popup=`）；引导页拿到 `chrome-error://chromewebdata/` | **判据耦合环境**：外链可达性不是被测对象；且 `noopener` 切断 opener 关系后 popup 时序本就不稳定。改成拦截 `window.open` **断入参**（`_blank` + `noopener,noreferrer` + 绝对 https + 指向声明的站点），三件事都在参数里，与网络无关 |
| 4 | HTTP 调试器被拒后的确定态 | 页面 `.el-alert` 显示 `Request failed with status code 400`，中文原因只在拦截器 Toast 里 | **产品缺陷（P2）**：`utils/request.ts` 对 HTTP 400 是 `Promise.reject(error)`（原样抛 axios error），页面直接取 `e.message`。调试器的内联结果区是给使用者看的，必须显示后端 `body.msg`（统一错误契约 §C.8 已经准备好的可读原因） |
| 5 | 流程待办「必填为空时提交被拦下」 | 探针：对话框 `dialogsAll 1→0`、`.el-form-item__error` **0 条**、同刻 console `[ErrorBoundary] … #runtime-6`；**失败截图直接拍到「页面加载失败」兜底页** | **产品缺陷（P1）**：`await submitRef.value?.validate()` 的拒绝逸出点击处理器（`runtime-6` = `ErrorCodes.COMPONENT_EVENT_HANDLER`），ErrorBoundary 接管后**整页被换成错误兜底**。"submit 请求数=0"是假象——用户以为提交成功，实际丢掉已填内容且没有任何校验提示 |
| 6 | 通知中心夹具公告创建（`HTTP=200 id=null`） | `POST /system/notice` 契约是 `AjaxResult<()>`（`sys_notice_handler.rs:97-117`，只回 msg 不回主键） | **不是缺陷**：RuoYi 系既有约定，不该为一条测试改公开契约。夹具改为**按标题回查列表**取 id——回查顺带成了"确实落库"的第二条证据链 |
| 7 | 修完 6 之后新暴露的两条：`刷新后仍显示未读` + `listTop isRead=undefined` | `entity/sys_notice.rs` 的 `Model` **没有 `is_read` 字段**，`get_notice_top`/`get_notice_page` 直接返回裸 model；而前端 `store/modules/notice.ts:74` 注释写着"listTop 返回的每条公告带 isRead 字段"、`notice-center/index.vue:281` 按 `item.isRead` 合并 store | **产品缺陷（P3）**：`isRead` 这个字段**从未存在过** ⇒ 整条已读链路只在内存里成立，刷新后 `readIds` 重建为空、全部退回「未读」，而同一时刻铃铛的 `unreadCount` 是服务端 `count_unread` 算出的 0 —— 两个界面互相矛盾（详见 §7.4） |

### 7.0.1 一条被我自己写错又当场证伪的因果（记录过程比记录结论重要）

首版 §7 把 1/2 两条红归因给"首访引导 Tour 遮罩吞点击"——证据是探针里 Playwright 明确报
`<div class="stepby-tour-mask … pointer-events-auto"> intercepts pointer events`。
**那条证据是真的，但对象错了**：探针脚本自己不走 `login()`，从没写过 `localStorage['stepby-layout-tour']`，
所以遮罩只在探针里出现；真跑第二轮把点击策略打进 detail 后实测 **10 次点击全部 `落地=click`**
（无一次走 `force`/`evaluate`）⇒ 真跑环境根本没有遮罩。
⇒ "点击落地"这条纪律仍然要（它把"什么都没发生"与"闸门生效"分开，见 §7.2），
但**归因必须来自被测环境本身**，不能来自手边最像的那个探针。

> **本条结论在收口时被二次订正**：`§7.0.1 的二次订正`（见 §7.9）用两份一手证据表明
> 遮罩在真跑里**确实**会出现（r2/r3 的 `落地=force` + `可见行 8→8`、探针在按钮盒中心
> `elementFromPoint` 命中 `stepby-tour-mask`），只是出现时刻与 `dismissTour` 的 300ms peek 构成竞态。
> 上面"真跑环境根本没有遮罩"这句**是错的**——它由"那次跑批没赶上"推出"不存在"，
> 属同一个直觉的第二次犯错；保留原文是为了留下"证伪自己也要留证据"的路径。

### 7.1 P1 是全仓同类缺陷的收敛，不是就地打补丁

`grep -rn "\.validate()" src` 命中 6 处，其中 **4 处是这个形态**：
`views/system/flow/index.vue`、`views/system/tenant/index.vue`、`views/system/tenant/nav/index.vue`、
`views/system/tenant/TenantDomainPanel.vue`（另外 `tool/gen/createTable.vue` 用 `try/catch` 已经正确、
`monitor/ip-location/index.vue` 用 `.catch(() => false)` 正确且**注释里点名了这个风险**）。
⇒ 规则早就存在，只是没人锁住，所以新功能按最顺手的写法重新长出来。

落法：新增单一入口 [`src/utils/formValidate.ts`](file:///absolute/D:/Projects/stepby/stepby-vue/src/utils/formValidate.ts)
的 `validateForm(ref) → Promise<boolean>`，六处调用点全部收敛（含两处已正确的，让"合法写法"只有一种形状）；
新增形状锁 `src/utils/formValidate.guard.test.ts`（7 例）：

* 全 src 扫"空实参 `.validate()` 且同语句无 `.catch(`"⇒ 实测 0 处；
* `注释 / 字符串 / 跨行 .catch / 回调形式 / validateForm` 五类合法写法**零误报**（控制组 B）；
* 四段合成违规必须转红（控制组 A）；
* **控制组 C 是这个缺陷存在的数值证据**：复刻"裸 await 且外层不 await"，`process.on('unhandledRejection')`
  确实收到拒绝——证明守卫拦的是活 hazard，不是理论；`validateForm` 走同一形态时收到 0 条；
* 五处已接线站点必须同时"含 `validateForm(`"且"无裸 validate"（防改回旧写法还绕过守卫）。

**变异证伪实测**：临时把 `flow/index.vue` 改回 `await submitRef.value?.validate()` ⇒
该锁立刻 2 条转红（全 src 扫描 + 已接线站点），还原后恢复 7 例全绿。

### 7.2 「点击落地」成为本模块的一等判据

M87 里所有交互改走 `realClick(locator)`：普通点击 → `force` → 元素自身 `dispatch`，
**返回用到的策略字符串**（`'click'|'force'|'evaluate'|false`），失败返回 `false`；
每条"不得出网 / 不得落库"的判据一律 `!!how && …`。配套 `gotoPage()`（`safeGoto` + `dismissTour`）
替换本模块全部 12 处裸导航。

纪律的通用形态（已进 RUN-RECIPE §3.60.1 与 AGENTS 归一规范第 3 条）：
**任何"请求数=0"的断言，都必须配一条"交互确实发生"的正向证据**，
否则它同时被"闸门生效"和"按钮失灵"两种相反状态满足——后者是**绿**的，比红更难发现。
本轮的实际价值不在"修好了哪条红"，而在把这一类**尚未发生的漂移**提前变成会报警的形态：
旧 `clickBtn` 的 `return true`（"按钮可见"当成"点击落地"）在两处守卫类判据上都是潜在的假绿来源。

### 7.3 顺带修掉的三处判据耦合

`「刷新信息」不发多余请求`、`「添加规则」不发任何请求`、`保存排序空点` 原写法是
"期间出网 0 条"，而通知中心心跳 `GET /system/notice/listTop` 在任何页面都会周期性出网
（实测 reqstats 里 24 次）⇒ 判据随轮询相位漂移。改为：写方法类判据只数 `PUT/POST/DELETE/PATCH`；
纯本地判据显式剔除 `BG_POLL_RE`。同批把 `toastTexts()` 的选择器从 `.el-message` 扩到
`.el-message, .el-message-box`（确认框文案此前根本取不到，见 §7 表 2）。

**新增常驻判据（把 §7 表 2 那类"判据没跑"锁死）**：`scripts/e2e_assertion_scan.py` 增第 6 类
`pw-pseudo-in-dom` —— `querySelector/querySelectorAll/closest/matches` 的选择器串里出现
Playwright 专有伪类（`:visible`、`:has-text`、`:text(`、`:nth-match`、`:contains`）一律红。
理由：这类写法**必然**在运行时抛 `SyntaxError`，而它几乎总被 `.catch(() => 默认值)` 包住 ⇒
表现为"检查跑了，结果为空"。存量实测 0 处（本批唯一一处已随 §7 表 2 修掉），
合成违规与 Playwright 合法用法（`page.locator('.x:visible')`）双向写进 `--selftest`。

### 7.4 P3：公告 `isRead` 是一个"前端一直在读、后端从来没有发"的字段

发现路径本身就是这条缺陷的说明——M87 的"批量已读落库证明"在修完夹具后才红出来：

| 事实 | 取证 |
|---|---|
| 前端按 `row.isRead` 渲染未读标签、并把它合并进共享 store | `views/system/notice-center/index.vue:140/281`、`store/modules/notice.ts:74`（注释原文："listTop 返回的每条公告带 isRead 字段"） |
| 后端两个列表端点返回的是裸 sea-orm `Model` | `get_notice_top` → `Vec<SysNoticeModel>`；`list` → `TableDataInfo<SysNoticeModel>`；`entity/sys_notice.rs` 的 `Model` **无 `is_read` 列** |
| 已读态**确实**在库里 | `sys_notice_read` 表 + `count_unread()`（铃铛角标用的就是它，所以角标一直是对的） |
| 用户可见后果 | 标为已读后刷新 ⇒ 全部退回「未读」，而角标显示 0 未读；跨设备/跨标签同样丢失 |

⇒ 这不是"少个字段"，而是**同一事实的两个界面各说各话**：角标走服务端，行内标签走内存。
内存态在刷新时由 `listTop.isRead` 重建，而该字段恒为 `undefined` ⇒ 重建结果恒为空集。

修法（默认态不变、只补既有契约里已声明的字段）：
新增 `NoticeRowVo { #[serde(flatten)] notice, is_read }` —— `flatten` 保证既有消费方
（按 `noticeId`/`noticeTitle` 取数的页面与测试）**逐字段等价**，新增面只有 `isRead` 一个；
读侧走新加的 `find_read_notice_ids_in(user_id, 本页 ids)`（**按页规模收敛**，
不像既有 `find_read_notice_ids` 那样按用户拉全量——那是给"跨页全部已读"用的后台动作）。

**多租户口径（铁律 1）——本条经过一次自我订正**：初版实现**刻意不带**操作者租户过滤，理由写在注释里是
"`mark_read` 把读记录写在父公告租户名下，再按操作者租户过滤会让代管视角永远显示未读"。
这个理由**被门禁证伪**（`tenant-audit` R1 报"查询未带租户过滤"，见 §7.10）：同一屏上的铃铛未读数走
`count_unread(user_id, tenant_scope(operator_tid))`，它**带**租户谓词 ⇒ 两个查询读同一张表却两套谓词，
而这正是 P3 立案时那个"角标与行内标签各说各话"的形状。终态：`find_read_notice_ids_in` 收同一个
`tenant_scope`，与 `count_unread` 严格同源；平台操作者 `tenant_scope` 返回 `None` ⇒ 两侧都不加过滤，
代管视角不受影响（`mark_read` 落父公告租户，与操作者租户在租户侧恒等，故补过滤也不会漏行）。
泄露面另判：`isRead` 只描述调用者自己的状态。

锁：`integration_tests/sys_notice.rs` 新增 4 支判据 —— ①已标记行 `isRead=true`；
②**对照组**同页未标记行必须 `false`（否则实现可以是"恒真"）；③`listTop` 每行 `isRead` 必须是布尔
（字段缺失即复现本缺陷）；④"全部已读"之后所有行翻转为 `true`（同一事实源不得两套口径）。
实测 `test_notice_chain ... ok`（终程复跑见 §8）。

性能口径（AGENTS 规范 11 的判据边界）：本次给既有端点 `list`/`listTop` 各加**一条**查询，
谓词是 `user_id = ? AND notice_id IN (本页 ≤100 个 id)`，`notice_id` 是
`UNIQUE(notice_id, user_id)` 的**前导列**（`migration/src/migrations/m20250716_000001_gen_and_notice_read.rs:259-279`
三库方言均如此）⇒ 走索引点查、规模钉在页内。刻意**不**为此加 `criterion` 基准：
`benches/hot_paths.rs` 的五组全是纯 CPU 基准（masking/ak_sign/sort/webhook_legacy_events/password_verify），
没有 DB 承载，硬造一条"带库基准"会把基准的确定性换掉——该差异留给 §10 的 N 项跟踪。

### 7.5 顺手把"断言棘轮"这把锁自身的漏报修了 —— 修完立刻暴露 4 处存量违规

`scripts/e2e_assertion_scan.py` 的 `ge-zero` 类此前是**按行**判的：只有 `record(` 与 `X >= 0`
写在同一行才报。而 `record(` 一旦换行书写（本仓大量如此），判定实参在另一行 ⇒ **看不见**。
本轮把判据改成"按 `_call_args` 取到的**第三个实参**判"（与 b73 轮 17 修 literal-true 同法），
跑完真实文件后从 6 处涨到 10 处 —— 逐条定性后分成两半：

| 方向 | 数量 | 处置 |
|---|---|---|
| 工具误报（detail 模板里的显示三元 `rowCount >= 0 ? ', rows=' : ''`；以及 `findIndex()` / `?? -1` / `count().catch(() => -1)` / `let x = -1` 这类**带 -1 哨兵**的可假判据） | 6 处 | **修工具判据**：detail 不参与判定；先按同文件内的赋值来源收集"可为负"的名字（含对象成员与缩进声明），再决定报不报。合成控制组双向钉：`count()` 无哨兵的 `>= 0` 必须报，`findIndex`/`?? -1`/`catch(() => -1)`/`= -1` 不得报 |
| 真违规（`isDisabled().catch(() => true)` 三处 + `record(..., true, ...)` 字面真一处） | 4 处 | **修代码**：三态读取（`null` = 没读到，不得折成布尔参与判定）；xdb 那条把"看到禁用就记通过"换成**与服务端 `xdbLoaded` 对账**的一条双向可假判据（`:disabled="!status?.xdbLoaded"` 是页面既有绑定，实测两端闭合） |

关键订正：**这 4 处真违规是 b78 之前就存在的存量，而 `e2e-assertion-baseline.json` 记的是 `total: 0`**
—— 逐条与 `git show HEAD:…` 对账确认 2 处 `isDisabled().catch(() => true)` 与 2 处 detail 误报
都在 HEAD 里，说明**上一批收尾根本没跑这把门禁**（跑了就会红）。
⇒ 这属于"基线与代码状态脱钩"，处置只能是**修代码到基线声明的状态**（0 处），
不得反向把基线抬到 4 处了事（那是把"没跑"洗成"跑过且干净"，与 R-20 同一条纪律的反面）。
修完实测：`--selftest` SYNTH_OK（六类双向）+ 五个目标文件全 0 处。

### 7.6 M87 二轮/三轮复跑实测（判据修完后的真值）

`--feature=87`：首跑 ✅32/❌8 → 二轮 ✅60/❌3（三条全是上表 1/2/6 的下游）→ 三轮 **✅63 / ❌0 / SKIP 0**，
EXIT=0，失败请求 1 条（就是 SSRF 负路径本身），后端窗口 ERROR/WARN 0 条。关键几条的原始证据：

```
✅ 部门: 「展开/收起」切换生效 - 点击落地=click 可见行 10→1、展开图标 3→0
✅ 部门: 「展开/收起」可逆（点回来复原） - 二次点击后可见行=10、展开图标=3
✅ 菜单: 「展开/收起」切换生效 - 点击落地=click 可见行 8→244、展开图标 0→56
✅ 观测: 「清空慢请求」必须先确认 - 点击落地=click 确认框文案="系统提示 确认清空所有慢请求记录？ 取 消 确 定"
✅ 观测: 「清空慢请求」取消后 DELETE 不出网 - 取消点击落地=click，请求数=0
✅ 流程待办: 必填为空时提交被拦下 - submit 请求数=0，对话框仍开=true
✅ 流程待办: 校验失败给出可见红字且对话框不塌 - 红字=["请输入单据标题"]
✅ 流程待办: 补上必填后同一条校验放行（闸门输入敏感，非恒拦） - 剩余红字段数=0
✅ IP归属地: 禁用态与服务端 xdbLoaded 一致 - xdbLoaded=false，disabled=true
✅ 通知中心: 夹具公告按标题回查得到 id - 回查命中=true id=315
✅ 通知中心: 批量已读在刷新后仍然成立（落库而非内存态） - 刷新后行文本=" 已读 通知 E2E87批量已读… "
✅ 通知中心: 服务端 listTop 标记该公告 isRead=true - 命中=true isRead=true
```

`点击落地=click` 这一路同时证伪了我上一轮的归因：**真跑环境 10 次点击全部走普通点击**，
没有一次需要 `force`/`evaluate` ⇒ 引导遮罩从未出现在真跑里（见 §7.0.1）。
「已读」两行是 P3 修好之后才可能出现的输出——修复前同一行刷新后仍是「未读」。

### 7.7 P3 修好之后，M1 的一条老用例立刻红了——红得对，但原因不在产品

`--feature=1` 复跑：`❌ 通知中心: 批量已读选中态 - 未选中禁用=true, 选中后可用=false, 文案="批量已读 (0)"`。
定性过程（这一步不能跳，否则会把"测试耦合"记成"产品回归"）：

1. 该用例的前置是"第 0 行是可勾选的未读公告"，而它**从不自己造数据**；
2. P3 之前 `isRead` 恒为 `undefined` ⇒ 每一行都"看起来未读" ⇒ 前置**偶然成立**；
3. P3 之后已读态来自服务端，而 admin 在历史轮次里点过「全部已读」（`markAllUnreadRead`
   会把该用户可见的全部公告写进 `sys_notice_read`）⇒ 现在所有行都是已读、复选框按设计禁用
   ⇒ `(0)` 且按钮禁用是**正确行为**。
   同轮另外两条 `SKIP 跳过（无未读通知）` 也是同一事实的另一种表现。

⇒ 缺陷在测试：**判据耦合到运行库历史**。修法不是放宽断言，而是让用例自带前置——
建一条 `E2EM1未读<ts>` 夹具公告 ⇒ 重新加载 ⇒ **按标题定位它所在行**再勾选 ⇒ 断 `(0)→(1)`
与按钮由禁用转可用 ⇒ 确认框取消 ⇒ 收尾 DELETE 夹具，并在 `residue-cleanup.mjs` 登记
`E2EM1%` 前缀（`notice_read` 先于 `notice`，已读记录没有对外删除接口）。
夹具创建失败时**不得记通过**：取不到 token ⇒ SKIP（环境缺），拿到 token 却建不出来/回查不到 ⇒ 判红。

顺带把这条用例里 b78 留下的 `.catch(() => false)`（读取失败当成"未禁用"）改成三态读取，
`disabledBefore === true` 才是"未选中时确实禁用"的证据。

实测：改造前 `--feature=1` = **✅79 / ❌1 / SKIP 4**（两条"全部已读"因"无未读通知"被 SKIP），
改造后 = **✅84 / ❌0 / SKIP 1**，且三条相关判据都拿到正向证据：
`选中后可用=true, 文案="批量已读 (1)"`、`确认文案="将选中的 1 条通知标记为已读？"`、
`未读夹具收尾删除 HTTP=200`。SKIP 从 4 降到 1 不是"放宽"，而是**前置被用例自己满足了**
（原来因缺数据跳过的两条现在真跑）。

### 7.8 R-30b 收口：四个盲区动作清零，代价是把我自己写的判据推翻三次

`action-inventory` 首轮报出 4 条未覆盖动作，补成 M87 的 87.19–87.22 后覆盖率 **384/405（94.8%）→ 404/404（100%）**，
盲区清单表为空、`--gate` 通过。但"补上"不等于"补对"——新写的判据首跑就红 4 条，
三处是**我自己的判据缺陷**，一处是**结构性竞态**：

| # | 现象（一手证据） | 定性 |
|---|---|---|
| 1 | 菜单行内展开：`可见行 8→9 已展开图标 0→1` 都对了，判据却判红 | **链式 `replace`  bug**：`'展开当前行'.replace('展开','收起').replace('收起','展开')` 第二步把刚换好的"收起"又换回"展开" ⇒ 期望值恒等于原值。对立文案改成显式二值映射，并加注释钉住这条 |
| 2 | 部门行内收起：第一跳绿、复原跳 `落地=false` | **按 aria-label 定位按钮＝定位器随状态漂移**：EP 树表折叠态只隐藏不卸载子行（菜单 nodes=244 / visible=8），展开后新出现的可见行自带同名 `aria-label` ⇒ `[aria-label="展开当前行"]:visible` 的第二次解析指向**另一个按钮**（实测可见行 9→32、图标 1→2）；收起方向更狠，那个选择器一个都不剩，点击直接失败。改成按 **tbody 内的 DOM 序位**锁同一个节点，判据才是在说"刚才那一个" |
| 3 | 复原跳断言 `aria-expanded === 'false'` | **把"复原"写成了"到某个固定终态"**：收起方向复原后 `aria-expanded` 本就是 `true`。复原的期望值必须是**点击前采集的那个值**（`exp2 === exp0`），不是常量 |
| 4 | 工具栏「展开/收起」：同一份代码 r1 全绿、r2/r3 `落地=force` 且 `可见行 8→8` | **竞态，不是产品坏了也不是环境缺**：见下方"§7.0.1 的二次订正" |

三处共同的教训是**新写的判据必须先被自己证伪一次**：1/2/3 都是"页面确实按预期变了、判据却判红"，
即假红；而假红与假绿在同一次跑批里长得一模一样，只有把 `可见行 8→9` 这类原始量写进凭证才看得出
红的是判据不是产品。第 2 条还留下一条可复用纪律：**行内交互的定位器不得用会随交互结果变化的属性**。

顺带把两个"红得不分明"的形态也修了（都是我这批新写的代码，重读时发现的）：
`treeState()`/`visNodes()` 的 `.catch(() => -1)` 把"探针自己没跑成"和"页面上真没有这个按钮"
混成同一条产品红——现在两者分开记（`evaluate 失败＝工具自曝` 与 `按钮存在` 是两条判据、两种文案），
否则一条工具裸奔的红会被当成产品缺陷去改产品。

### 7.9 §7.0.1 的二次订正：引导遮罩在真跑里确实会出现（我上一轮订正过头了）

§7.0.1 当时把"Tour 遮罩吞点击"证伪成"真跑环境根本没有遮罩"，理由是 r1 的 10 次点击全部 `落地=click`。
**这个结论错了**——它把"那次没赶上"证伪成了"不存在"。本批收口时的两份一手证据：

1. r2/r3 同一份代码、同一个 `/system/menu`：`落地=force` + **可见行 8→8、展开图标 0→0**，
   第二跳才 `8→244 / 0→56`。`force` 会跳过 actionability 按坐标点，事件打在**遮挡物自己身上**
   ⇒ "点了没反应"被记成"点击成功"，这正是 §7.2 立"落地"这条纪律要防的形态。
2. 探针（走完整 UI 登录、fresh context ⇒ localStorage 为空，用完即删）在 `/system/menu`
   按钮盒中心做 `document.elementFromPoint`：命中
   `div[stepby-tour-mask] z=9998 pointer-events-auto`（`src/components/Tour/index.vue:6`），
   Playwright 原文报 `… intercepts pointer events`；按 Escape 后 `mask=false`。

正确表述是**时序竞态**：引导在页面数据加载之后才挂出来，而 `dismissTour` 只在"300ms 内可见"时按 Esc
⇒ 赶上就绿（r1/r4/r5）、没赶上就 `force`（r2/r3）。修复没有放宽判据，而是把动作前置条件补全：
`realClick` 每按下一次**之前**重做"收引导 + 等遮罩"，普通点击失败即重收再试（上限 3 次），
三次都不成才降级 `force`/`evaluate`——按钮真坏时三次都不会让状态改变，照样被
"可见行/可见节点确实变了"那条判据判红。修完 r4/r5 复跑 **✅77 / ❌0**。
凭证里从此带上 `等掉的遮罩="…"` 与 Playwright 报错尾两行，
下次再出现 `落地=force` 时**不必猜**被什么挡住（本批就是靠这两个字段把 r3 定位到遮罩的）。

### 7.10 P3 新增的读查询被租户门禁拦下：改代码，不登记豁免

`run-gates.py` 全量跑出 **PASS 23 / FAIL 1**，唯一红的正是本批新增的
`sys_notice_read.rs::find_read_notice_ids_in`——`tenant-audit` R1 报"查询未带租户过滤"（候选 9 条 vs 基线 8 条）。
我的第一版注释写的是"刻意不叠加 tenant 过滤，读写谓词由父公告租户保证"，**这个理由是错的**：
同一屏上铃铛未读数走 `count_unread(user_id, tenant_scope(operator_tid))`，它**带**租户谓词；
行内 `isRead` 不带 ⇒ 两个界面读同一张表却用两套谓词，而 P3 立案的原始症状就是"角标说 0 未读、
行却全显示未读"。把谓词补成与 `count_unread` 同源之后：租户操作者可见公告的读记录恒等于其操作者租户
（写侧 `mark_read` 落父公告 `tenant_id`，`sys_notice_service.rs:749`），平台操作者 `tenant_scope` 返回 `None`
⇒ 两侧都不加过滤、代管视角不变。复跑 `node scripts/tenant-audit.mjs --full --gate`：
**候选 8 条（R6=1、R8=7），与基线差集为空 ⇒ PASS**。
⇒ 这条纪律值得记下来：**同一屏上读同一张表的两个查询，谓词必须同源**；否则"修好了矛盾"的下一步
就是把矛盾换个位置再长出来。

### 7.11 门禁跑批入口自身有个"只在中文 Windows 上炸"的缺陷

同一次 `run-gates.py` 在打完 `PASS 23 / FAIL 1` 之后**裸栈退出**：
`UnicodeEncodeError: 'gbk' codec can't encode character '\u2718'`——汇总段用 `✘`/`○` 标记失败项，
而 Windows 控制台默认码页是 GBK。后果比"难看"严重得多：
**"哪几把红了"这个本脚本存在的意义被编码异常吃掉**，退出码也变成裸栈的 1（与"某把门禁 FAIL"的 1 不可区分），
日志只剩半份汇总。修法在输出通道而不是字符（不做"换成 ASCII 标记"的规避）：
`main()` 起手对 stdout/stderr `reconfigure(encoding='utf-8', errors='replace')`。
复跑验证：FAIL 项与汇总完整打印、退出码 1 来自判据而非异常。
⇒ 与 §7 前面几条同族：**判据脚本的"能跑"不等于"能把结论交出来"**，这条对本批新入库的
`run-gates.py` 尤其成立——它是别的判据的载体。

### 7.12 视图可达性扫描的断链分母把**软删菜单**算进去了：口径订正 + 自证接线

顺 `run-gates.py` 排查时读 `scripts/view_reachability_scan.py` 发现的（不是跑批报红报出来的）：
`menu_components()` 的 SQL 是 `where component is not null and component <> ''`——**没有 `del_flag` 条件**，
而它自己的 docstring 写的是"读 sys_menu 里**实际下发**的 component"。代码与意图分叉：

| 事实 | 出处 |
|---|---|
| `getRouters` 建路由树时跳过 `del_flag='2'` 的行（父节点同样跳过） | `stepby-axum/src/service/sys_menu_service.rs:324`、`:349` |
| 运行库里现存 6 条软删菜单（`del_flag` 分布 `'0'`=244 / `'2'`=6） | `sqlite3 stepby-axum/data/stepby.db` 直查 |
| 后果 | 任何被软删的菜单只要 component 指向一个不存在的视图，就会被算进"断链"⇒ 报的是一条**系统已经不再下发的面**；而 `residue-cleanup.mjs` 把软删夹具物理清掉之后这条红又自己消失 ⇒ **结论取决于跑批顺序** |

修法是订正口径（`and del_flag = '0'`），不是放宽判据。并且给它配了**双向自证**：
`view_reachability_selftest.py` 原来的两条变异只覆盖"孤儿视图"和"活菜单断链必报"，
把过滤删掉照样全绿 ⇒ 新加第 ②b 条：同一份库副本里再插一条 `del_flag='2'` 的同型断链行，
要求它**不得**出现在报告里。变异证伪实测：临时删掉 SQL 里的 `del_flag = '0'` ⇒
`SYNTH_FAIL: 软删菜单（del_flag='2'，不再下发路由）被算进断链分母（判据②b 失效）`（exit 1）；
还原后 ⇒ `SYNTH_OK`，扫描本体 `144 视图 / 0 孤儿 / 0 断链 / 0 哨兵失配`。

**同轮还把这条自证接了线**：`view_reachability_selftest.py` 此前在 AGENTS 的文字里被记为
"②的自证"，但 `run-gates.py` 的清单里**没有它**（只有 `viewreach` 本体）——属"写了没接线=没写"。
现在作为第 25 把门禁 `viewsynth` 进清单（0.7s，不启浏览器），门禁总数由清单运行时打印、不写进任何注释。

### 7.13 SKIP 基线从 35 收到 34 的那一条，根因是判据与竞态耦合（不是"这次跑得快"）

§8 里 deep-e2e 两轮的差集（A `1175✅/35 SKIP`、B `1176✅/34 SKIP`）我按用户要求必须归因，
不得留"差一条大概是被抓到/没抓到"这种说法。归因方法：把两轮**逐条 verdict**（去掉 detail）
排序做差集——同一产物 `index-BAE7_ZfO.js`、同一服务 pid 25864，两轮各 1210 条断言，
差集只有 2 行：

```
< ⏭ SKIP [M25] SkeletonTable: 骨架屏（瞬时）      （A 轮）
> ✅ PASS [M25] SkeletonTable: 骨架屏（瞬时）      （B 轮）
```

即：**1210 条里唯一会翻脸的判据就是这条瞬时元素软断言**。骨架屏只在请求在途那一瞬存在，
原判据是 `goto` 后 500ms 内看一眼——同一份代码的结论由网络快慢决定，而 SKIP 总数走"只许降"的
棘轮基线 ⇒ 等于把门禁的绿/红交给环境。这正是 AGENTS「门禁不得与环境耦合」那条铁律的形态，
只是它藏在一条软断言里。

修法不是放宽基线，而是**把该状态造出来**（`deep-e2e.mjs` 25.11 重写）：

| 判据 | 构造 | 断言 |
|---|---|---|
| 在途加载态渲染骨架屏 | `page.route(/\/system\/role\/list/)` 按住响应 ⇒ `loading` 恒真 | `.skeleton-table, .el-skeleton` 8s 内**必可见** |
| 放行后骨架屏消失（不泄漏加载态） | `finally` 里 `release()` + `unroute` | 同一选择器 10s 内**必 hidden** |

三条实现纪律（都已写进 RUN-RECIPE §3.60.7）：① `release()` 必须在 `finally`——半途抛错时按住不放
会把后续模块拖到 axios 30s 超时；② **拦截器 0 次命中走工具自曝通道**（`recordSkip` 文案含
「断言工具异常」⇒ 命中 `runner.mjs` 的 `TOOL_BROKEN_RE` ⇒ 退出码 1），既不记 PASS 也不冤枉成产品 ❌；
③ 反向锁"消失"是原来根本没有的一条，判据从 1 条变 2 条 ⇒ 全量总数必须由**新一轮实测**刷新，不手算。

M25 单模块复跑实测：`✅ 14 / ❌ 0 / SKIP 1 / EXIT=0`，两条新判据均
`拦截命中=1 在途可见=true 放行后已消失=true`。

顺带把这套"两轮 verdict 差集"记成**可复用的竞态耦合检测配方**（零额外跑批成本，任意两轮同产物全量日志即可）：
本批此前只把它当"两轮数字不一致"去解释，方法本身没沉淀——下次再有 SKIP 数抖动应先跑这个差集，
而不是先改基线。

沉淀成了工具 `stepby-vue/tests/e2e/deep-verdict-diff.mjs`（不是只留一段 bash）：

| 面 | 实测 |
|---|---|
| 真实两轮对账 | `node deep-verdict-diff.mjs deep-full-a.log deep-b79-clean.log` ⇒ 逐条 1210 / 1210，`PASS 1175+SKIP 35` 与 `PASS 1176+SKIP 34`，**结论翻转 1 条** = `M25\|SkeletonTable: 骨架屏（瞬时） -> ⏭ SKIP / ✅ PASS`，EXIT=1 |
| 自检 | `--selftest` ⇒ `SYNTH_OK 5 类合成用例双向 + 3 条反证（噪声行不计入 / 竖线名必须计入 / 无凭证行必须计入）`，EXIT=0 |
| 接线 | `run-gates.py` 新增 `verdictsynth`（跑 `--selftest`，0.1s），`--only=verdict --only=actsynth` 实测 `PASS 2 / FAIL 0`；门禁总数不写进文档，由清单运行时打印（本批收口共 27 把，`--only=synth --only=verdict --only=actsynth` 四把自检 `PASS 4 / FAIL 0`）|

工具**自己的解析前提也被自己的判据钉住**——这条是修自己时发现出来的：早期版本用
`grep -o '… [^|]*'` 那套 bash 口径 + "必须有 ` - `" 来切判据，真实日志 1210 条里只有 783 条带凭证
⇒ 427 条判据**静默不参与对账**，而差集照样报"两轮一致"；另有 5 条 PASS 的**凭证**里含 `|`
（`全部名称=online:\|dict:\|login_ip:`、`版本列=v2\|v1`），用 `[^|]*` 匹配名字会把它们整行漏掉。
三种变异证伪实测（换回 `[^|]*` / 跳过无凭证行 / 从 `ok` 里摘掉 dups）⇒ 自检全部转红 EXIT=1。
"少报比报错更坏"在这里第三次应验（前两次见 b74 轮 25 的 `db_state_audit`、§3.57.6 的 2106）。

### 7.14 三个"收紧入口"都在失败路径上照样回写基线——棘轮的"只许降"只剩字面意思

起因是 §7.13 那句"SKIP 34 < 基线 37 时用 `--update-skip-baseline` 收紧"。我去读回写代码时发现
**三个棘轮的收紧入口都是无条件落盘**：

| 入口 | 原行为 | 放松后果 |
|---|---|---|
| `deep-e2e` `--update-skip-baseline`（`e2e/run/runner.mjs`） | 跑完直接 `writeSkipBaseline(skipRows.length)` | SKIP 变多的一轮照样把天花板抬高；退出码 1 只活在这次终端，文件已被改 |
| `action-inventory.mjs --update-baseline` | 直接 `writeFileSync(BASELINE_PATH, ...)` | 覆盖率下降/路由被删也照样写，下次 `--gate` 读的就是被放松的值 |
| `collect-warnings.mjs --update-baseline` | 直接 `writeFileSync(BASELINE_FILE, payload)` | INTERACT 四项"不得高于"的上限被退步轮自己抬高 |

共同形状：**判据只在 `--gate` 那一路比较，写入那一路不比较**。而"只许降"这个不变式的真正守护者
必须是写入本身——比较结果只影响退出码，退出码不撤回已经写出去的文件。

三条一起改成**先比后写**，并把比较式抽成单一事实源（`--gate` 与收紧入口共用同一份，禁止两处各写）：
`skipRatchet(baseline, now)`（runner.mjs 导出）、`ratchetRegressions(base, cur)`（action-inventory）、
`makeChecks(summary, base)`（collect-warnings）。退步方向一律 `基线文件未改动` + 非零退出。

**三条新自检在写的过程中各抓到一个真缺陷**（不是写完就绿的摆设）：

1. `action-inventory` 的比较式首版用 `base.coverage - cur.coverage > 容差` 判退步 ⇒ 当 `cur.coverage`
   是 `undefined` 时得 `NaN`，而 **`NaN > x` 恒 false** ⇒ "扫描器自己没产出"被读成"没有退步"并放行写入。
   新增第 5 条合成用例（取不到数必须报退步）后补了非数值守卫。
2. `collect-warnings` 的自检首跑 2/6 红：基线字段是 `guardPopups`/`overlayLeftover`，而本轮 summary
   字段是 `guards`/`leftover`，我照抄基线形状造夹具 ⇒ "完全持平"被判成退步。**是夹具错，不是判据错**——
   但这条恰好证明两形状不同名时必须走同一张表，否则人会本能地按一边的字段名写另一边。
3. 我把 `runner.mjs` 的比较抽成 `skipRatchet` 时，顺手把 **`baseline === null ⇒ 判红`** 这条也"抽进"了
   比较式（`skipRatchet` 对基线缺失给的是 `writeAllowed: true`，语义是"允许首建"，不是"允许通过"）⇒
   基线丢失会被静默放行。复读原实现才发现，已还原，并在代码里写明这一支与比较式无关、不得一起抽掉。

**载体**：`skipRatchet` 自检 = 新文件 `tests/e2e/skip-ratchet-selftest.mjs`（6 条双向）→ 接进
`run-gates.py` 的 `skiprsynth`；`ratchetRegressions` 自检并入 `action-inventory --selftest`
（原 12 条 + 新 5 条 = `SYNTH_OK ... + 棘轮比较式 5 条双向`，载体仍是 `actsynth`）；
`collect-warnings --selftest` **不进 run-gates**——它 import 期就要求凭据（同 N-3 那个墙），
改为挂在 INTERACT 跑批配方的第一条（RUN-RECIPE §3.61）。四把自检实测 `PASS 4 / FAIL 0`。

### 7.15 捕获通道逐个盘：一个候选缺口被证伪，一个真缺口被补上

按"每轮都要分析是否有遗漏的信息捕获方式"的要求，本轮把两套件的通道清单列出来逐条问"这一族失败
谁看得见"。现有 12 条：console error、pageerror、失败请求(HTTP≥400)、Toast 语义、慢请求、
后端日志窗口 ERROR/WARN、`/metrics` 运行时增量(F135)、每动作请求分布(reqstats，采集态)、
a11y 断言、动作覆盖清单、INTERACT 守卫误弹/残留浮层、DB 状态审计。

**候选缺口 ①「HTTP 200 但 `body.code` 是失败码」——查证后否定，不是缺口。**
直觉上 `netFails` 只在 `status >= 400` 时读体，业务错若走 200 就全盲。实测口径：

| 事实 | 出处 |
|---|---|
| `legacy` 档（默认档）把 `400/401/403/404/409/422/429/500/503` 全映射成**同名真实状态码**，只有"未知业务码"才回落 200 | `stepby-axum/src/common/http_status.rs:118-131` |
| 全仓 `src/` 除成功响应的 `code: 200` 之外**没有任何非标准失败码**（按"非常码 `code:`"形状扫，0 命中） | `grep` 扫 `src/handler`、`src/common`、`src/service` |

⇒ 这一族今天不存在，**不为它加通道**（加了就是"为不可能发生的场景写校验"，还要白付一次全量读体的成本）。

**真缺口 ②「HTTP 200 且 `body.code=200`，但响应体里写着『有一部分失败』」——补上。**
批量接口是**刻意**这么设计的：`POST /monitor/online/batchLogout` 返回
`{code:200, data:{successCount, failed:[{tokenHash, code, msg}]}}`
（`src/handler/monitor_online_handler.rs:599-606`）。撤不掉的会话只出现在 `data.failed` 里——
HTTP 层、`body.code` 层、Toast 层可以同时是绿的。新增纯函数判据
`detectPartialFailure(method, status, contentType, text)`：写请求 + 2xx + JSON + `body.code===200` +
`data.failed[]`/`data.errors[]` 非空或 `failCount>0`。三条实现约束：

1. **只读写请求的体**（读接口一律不读）——`netFails` 那句"成功请求读 body 会拖慢整体运行"的性能
   约束必须保住，否则全量跑批要付几千次读体；
2. 有 `PARTIAL_BODY_MAX = 20000` 长度上限，超限直接不解析；
3. 判据做窄不做宽：GET 带 `failed`、空数组、无 `data`、非 JSON、`code≠200` 全部**必须不报**——
   噪声会把真信号淹掉（同 b69 `oper_log` 被遥测刷成流水的教训）。

接线：`capture-kit.mjs` 新增 `bizPartials` + `bizPartialCount`；`runner.mjs`（深测）与 `main.mjs`
（主套件此前**完全不消费** hub 的失败请求面）都按"模块 | 方法 状态 端点 | 形态 | 所属动作"聚合枚举，
深测另落 `deep-e2e-partial-<ts>.json` 全量清单，主套件把 `bizPartialTotal` 写进报告 JSON 供轮间对账。
口径与失败请求一致：**枚举 + 逐条对账，不单独判红**（负路径本来就会故意造部分失败）。

**自检**：`capture-kit-selftest.mjs` 追加 12 条双向（4 必抓 / 8 必不抓，含"小写方法名要归一"、
"超长度不得解析"、"非 JSON 不得抛"），实测 `SYNTH_OK（含部分失败判据 12 条双向…）`；
变异证伪实测：删掉 `WRITE_METHODS` 那道守卫 ⇒ `SYNTH_FAIL: 读接口不得算部分失败`（exit 1），
还原 ⇒ `SYNTH_OK`。

**同轮还修掉一个采集缺陷**：`deep-e2e-reqstats.json` 此前**不分全量/分段一律覆盖**写盘，
本批为验证 M25 重写而单跑 `--feature=25`，把全站动作分布刷成了只剩 M25 的 27 行——而它是将来
"接口风暴"判据的唯一数据源。现在按 `isFullRun` 分流到 `deep-e2e-reqstats.json` / `.incremental.json`
并在载荷里写 `full`，与 `collect-warnings` 基线的 `full: true`、`tenant-audit.incremental.*` 同口径。

### 7.16 由通道分析牵出的零覆盖接口：`batchLogout` 改前一条断言都没有

发现新通道的同时顺手查了覆盖：`grep -n batchLogout main.mjs deep-e2e.mjs` **改之前 0 命中** ⇒
这个批量强退接口两套套件从未断言过。M28 里相近的那条是
`recordSoft(M, '在线用户: 批量强退启用契约', …)`，跳过理由"在线列表为空，无行可选中" ⇒
它是**随库里数据漂移**的软断言（没数据就 SKIP），不等于契约被验过。

本轮补 `deep-e2e` 87.23 组（API 级、自建会话，不依赖 UI 有没有行），**八条**判据（M87 由 77✅ 变 85✅）：

| # | 判据 | 为什么必须是这条 |
|---|---|---|
| 1 | 前置：两个会话都从**本人** `my-session/list` 取（带 `pageSize=100`） | 用管理员列表按名字找会话会随历史会话数漂到第一页之外（b72 F8 同族）；本人面天然对齐"我撤哪条 / 我手里哪张票该失效" |
| 2 | 撤销前先取 `/getInfo=200`，撤销后必须 **401** | 没有这组前后对照，"撤销后 401"可以是"这张票从来就没通过" |
| 3 | 部分失败仍 **HTTP 200 + body.code 200** | 批量语义的契约本身（逐项结果在 body） |
| 4 | `successCount === 1` 且 `failed.length === 2` | 真会话才计成功；超管与不存在的都不许被算进成功 |
| 5 | 逐项原因码含 **404**（不存在）与 **403**（超管保护） | 只看条数不看码 ⇒ 任意失败都能凑对；顺序不保证（`buffer_unordered`）故按码值找 |
| 6 | 幸存会话不受影响（admin 被 403 之后票据仍可取 `getInfo`） | **部分失败不得连坐**，这条只能实测 |
| 7 | 被撤会话从**在线列表**消失 | 列表态必须与吊销态一致——否则"撤不掉"会伪装成"撤掉了"（计数对了、列表还在） |
| 8 | 空 token 列表响亮 **400 + 可读 msg** | 空入参不得静默成功（`error.monitor.batch_logout_empty`）；这也是本组唯一的纯负路径项 |

多租户/权限口径：`revoke_one_session` 的租户谓词（`operator_tid != 0` 时跨租会话 403，
`monitor_online_handler.rs:462-483`）与超管保护（`:485-491`）就是"逐项失败"的来源；本组以 admin
（平台租户 + 超管）为操作者，正落在"能撤他人、不能撤超管"的边界上。`batchLogout` 属
`monitor:online:*` 授权面，不在 `PLATFORM_ONLY_PERM_PREFIXES`，无需新增登记。

### 7.17 写端点覆盖判据：静态 grep 会双向犯错，只有运行期出网路径能答"这一轮真测了什么"

顺着 §7.16 把"还有多少写接口没人碰"系统化。先用一次性静态脚本对账（实测口径）：

| 静态扫描结果 | 数 |
|---|---|
| 后端注册的写路由（`src/router/*.rs` 里 `post/put/delete/patch`，去重） | **197** |
| 套件源码里找得到路径尾段 | 180 |
| 找不到 | 17（11 条有前端 api 面，6 条连 api 面都没有） |

**但静态判据两个方向都会错**，两处都是本仓的真实代码：

1. **假报未覆盖**：UI 触发的端点在套件里往往只有按钮文案，没有路径字面量——
   `main.mjs:27065` 拿的是 `getByRole('button', { name: '清空错误日志' })`，
   静态扫 `/monitor/error-log/clear` 就找不到（虽然按钮渲染与权限态确实被测过）。
2. **假报已覆盖**（更危险）：`deep-e2e.mjs:20836-20849` 里出现了 `slow-sql/clear` 这个字符串，
   但它是**"取消后 DELETE 不得出网"的跨租户护栏断言**——
   `record(… '观测: 「清空慢请求」取消后 DELETE 不出网（跨租户护栏）', … 请求数必须 0)`。
   静态法会把这条判成"该端点已被覆盖"，而实际语义恰好相反：**设计上就永不触达**。

⇒ 判据只能取运行期实际出过的网。新增 `stepby-vue/tests/e2e/endpoint-coverage.mjs`：
把全量轮 `deep-e2e-reqstats.json`（本轮起带 `full: true`）里的 `(方法 端点)` 与后端路由模板做
**逐段匹配**（`{id}` 匹配任意段；数字段 / UUID / 32+ 位十六进制哈希折成 `N`；`/prod-api` 前缀剥离；
段数不同绝不互相顶替），输出"本轮全量从未触达的写端点"。四条硬约束都做成自检：

| 判据 | 反脆弱用例 |
|---|---|
| 路由源解析条数 < 100 ⇒ 抛错 | 否则"正则腐化"会交出空集合让 gate 打 OK |
| 路由目录缺失 ⇒ 抛错 | 同上（默认路径必须从脚本位置反推本仓根） |
| 数据集未标 `full` ⇒ 抛错 | 分段跑的键集合是子集，用它判覆盖＝把"没跑"读成"没覆盖" |
| `full` 但没有任何写端点 ⇒ 抛错 | 采集面坏了不得冒充"零触达"结论 |

实测：`node endpoint-coverage.mjs --selftest` ⇒
`SYNTH_OK 写端点触达判据 9 条双向（含 4 类"必须响亮失败"的反脆弱用例）`，EXIT=0；
另钉住两条语义：GET 触达不得算 POST 端点的覆盖、短模板不得顶替长路径。
载体：`run-gates.py` 的 `endpcovsynth`（只跑自检，不依赖产物）；真正的 `--update-baseline` /
`--gate` 在权威轮之后执行（§8 待收口清单）。**"设计上永不触达"的端点由基线逐条带理由登记**，
不是代码里的通配白名单——将来它真被触达或被删掉，基线差集会当场说出来。

### 7.18 数据态巡检从"一次性手抄探针"改成入库门禁：清理盲区必须与谓词表对账，而不是与我的记忆对账

**起因（自我打脸的一条）**：§8 待收口里"跑批后数据态巡检"这项，我原本用的是
`%TEMP%/data_state_probe.py`——它的清理谓词清单是**手抄** `residue-cleanup.mjs` 的 LIKE 出来的。
这正是本批反复立案的同一个形状（N-10 手抄聚合数、§6 手抄分片边界、b78 手抄清理前缀）：
两份清单必然漂移，而漂移的方向是**静默少报**。所以这一项不是"跑一次探针记个数"，
而是做成常驻门禁 `stepby-vue/tests/e2e/test-data-audit.mjs`，并把 `residue-cleanup.mjs`
的 `steps` 数组提升为**模块级导出的 `RESIDUE_STEPS`**（实测 54 条 → 本批补到 58 条），
判据与清理动作共用同一份事实源。

**它答的两个问题**：

| 判据族 | 问法 | 为什么既有门禁答不了 |
|---|---|---|
| 清理盲区 | 命中测试命名族的行，**有没有任何一条清理谓词会删掉它**？ | `residue-cleanup` 只删不判；`db_state_audit.py` 判的是业务数据卫生（超期未清 / 锚点段完整性），两边不重叠。b78 实测过这个缺口：清理写 `'e2e75-%'`、用例产出 `'e2e75b-doc-…'`，两边各自"看着对"，残留每轮 +1 而**没有任何门禁会报** |
| 数据终态 | 测试写的行，跑完之后**状态对不对**（软删残留 / 跨表孤儿 / 状态枚举越界 / 未来时间） | 同上：清理谓词不看终态，套件只断言业务链路 |

**发现面（运行库实测）**：67 张表 / **109 个候选列** / 豁免 8 张日志面表 / 无主键 0 张。
候选列由 `PRAGMA table_info` **自动发现**（列名匹配 `(name\|title\|key\|code\|question\|type)`），
不是手列清单——手列的清单加一张表就少扫一张。发现数低于下限 20 直接 `fatal`：
"扫了 0 列且干净"与"根本没扫"必须可区分（同 §7.17 的四条硬约束同源）。
日志/遥测八张表（`sys_oper_log` / `sys_logininfor` / `sys_frontend_error` /
`sys_msg_send_log` / `sys_web_hook_log` / `sys_flow_log` / `sys_audit_change` / `sys_job_log`）
**按名字清它们等于毁审计证据**，其体积由保留期清理负责，不属本判据管辖面。

**覆盖判定必须是集合式的（这一条被变异证伪逼出来，不是设计时想通的）**：
第一版是"每个命名族取前 3 行、逐行做一次存在性查询，任一行未被覆盖即报盲区"。
我先给它配的自检里有一条"同族分裂"用例，把取样上限从 3 抬到 999 做变异 ⇒ **全部用例照样绿**
（上限只是个没人检验的成本旋钮，这说明自检当时并没有真正盯住"取样"这件事）。
真正的危险在范式本身：同族里 `del_flag`/`status` 不同 ⇒ 覆盖结果不同
（`sys_pat` 谓词要求 `status='1'`，同名的活跃行并不被覆盖），而**已覆盖的行按主键序恰好排在前面**，
取样窗口就永远看不见后面的未覆盖行 ⇒ 静默漏报。
改法：把该表每条清理谓词原样写成 `CASE WHEN (<谓词>) THEN 1 ELSE 0 END AS cN` 一起 SELECT，
"一行被覆盖" ⇔ 任一列为真 ⇒ **没有取样概念，也就没有取样偏差**，且一次查询替代 N 次。
夹具里那条"未覆盖行特意排在同族第 4 位"（`sys_pat` 四行：前三行 `status='1'` 已覆盖、
第四行 `status='0'` 未覆盖）就是取样式实现蒙混不过去的地方，并由三条 `夹具核对` 用例
钉住这四种排列确实存在于库里。
配套：单列扫描失败（谓词引用了该表没有的列）**记成发现**，不得 `continue` 静默跳过；
命中行数超过上限时报"本列结论不完整"，同样算发现。


**首跑（round C 还在写库时）实测 6 条发现**，逐条定性：

| 发现 | 定性 | 处置 |
|---|---|---|
| `sys_scim_group.display_name` 两族（`e2e_scim_grp_N` / `e2e_scim_probe_N`） | **首跑时确有残留（15 行），且我的第一反应是错的**（**复测注记**：补谓词后 10:44 回库再测，`sys_scim_group` 与 `sys_report_sub` 均已 0 行，而**删除者未定性**——已排除产品侧无 `sys_scim_group` 删除路径、`deep-e2e` M76 只 `GET`、round D 的 `cleanupResidue` 尚未执行、审计与自检全只读 ⇒ 立案 §10 N-18，不得写成"补了谓词所以归零"）：我按"SCIM 没有删除接口"写成产品缺陷，回仓核查 `main.mjs:3373 scimDeleteGroupByName` + `:24605` 的 ③ 清理确实存在；再回库看 15 行**全部 `del_flag='2'`** ⇒ 删除成功、产品侧 SCIM 删除是软删，缺的是"软删行的物理清扫"（与 `sys_post` / `sys_menu` / `sys_user` 三族同形） | 补三条谓词（成员/绑定两张子表先清，再清本体），并限定 `AND del_flag = '2'` ⇒ 活跃组零风险，活跃残留仍会被报成盲区（那是"用例中断"的真实信号，不该静默清掉） |
| `sys_report_sub.sub_name` 一族 | 真残留：已有 `report_e2e`（报表本体）与 `report_sub_orphan`（父报表已删）两把，但**父报表在册、订阅名却是 e2e 族**的行两把都不碰（实测 1 行） | 补 `report_sub_e2e` |
| `软删残留：sys_post = 1` | 判据**过宽**造成的误报（见下一段） | 收窄 |
| `软删残留：sys_menu = 6` | **软删本身可以是设计终态**：回库看是 3800-3804（域名按钮组）与 4115（AI 历史查询），`create_time` 都是 2026-09-30/10-07，`m20261007_000011`（批十四菜单卫生）**故意**软删的假入口，`initialize/tenant.rs:165` 还专门写了孪生语句防止兜底把它们复活 | 判据改为"软删 **且** 命名命中测试信号"，信号仍取 `signalPrefilter()`（与盲区判据同源）；另在夹具里放一行非信号软删 `sys_tenant` 作反证——把信号过滤摘掉，那条必翻红（实测抓到） |
| `查询失败：sys_oper_log.create_time` / `sys_logininfor.check_time` | **我自己的列名写错了**：真实列是 `oper_time` / `login_time`（`initialize/tenant.rs:66-68` 建索引处即写明"时间列名各异"） | "查询失败必须算发现"这条设计上线第一跑就把两处臆测列名抓了出来；改正后运行库再无此项 |

**判据写错方向的三处，全部是被自己的自检抓出来的**（这比"写完一次绿"值钱）：

1. **空跑用例**：我给"盲区不得报 sys_config"加了期望值，却忘了 `INSERT` 那行（两次 python
   改写因转义没落盘）⇒ 该用例**恒绿**。补了 `SYNTH_PRESENCE` 十二条夹具实弹核对
   （"每条不得报用例所依赖的触发行必须真的在库里"），补 INSERT 后立刻从 0 变 6 条必报，
   三条缺失的行也当场报红。判据的否定面必须先证明条件成立——与 §7.17 "对照组"同一条纪律。
2. **预筛少一族是静默的**：SQLite 的 `LIKE` 只认 `%`/`_`，**没有默认转义符也没有字符类**。
   实测四条模式对 `'test_dict_e2e','test-dash-1'` 两行的命中数：
   `'test\_%'` → 0、`'test[_-]%'` → 0、`'test-%'` → 1（只覆盖横杠族）、`'test_%'` → 2。
   ⇒ 旧预筛把 `^test[_-]` 这一族整族漏掉（漏报方向）。抽成 `signalPrefilter()` 并新增
   "预筛捞出全部六个信号族 / 不捞非信号行 / 与终审正则同源"三条双向用例；
   变异证伪实测：把任一族的预筛条件摘掉（`1=0` 或整条删除）⇒ `预筛捞出全部六个信号族` 必红。
3. **候选面 token 没有实弹**：`name\|title\|key\|code\|question\|label\|type` 七个 token，
   逐个摘掉跑自检，`label`/`code`/`question`/`type` 四个摘掉时**全部用例照样绿**
   ⇒ 那四个是"写了没接线的判据面"。我当时的处置是把 `label` **删掉**，理由是
   "运行库里没有以 label 承载命名的表"——**这条理由是错的**，回库实测
   `sys_dict_data.dict_label` 与 `dict_label_en` 各有 48 行非空值（e2e 信号命中 0），
   它确实是命名承载列。正确处置是复回该 token 并补一行只在 `*_label` 列带信号的证人
   （`sys_dict_data.dict_label='e2e_label_only'` 且 `dict_type` 不带信号），
   其余三个 token 各补一行只在 `*_code` / `*_question` / `*_key` / `*_type` 列带信号的行。
   补齐后实测七个 token 逐个摘掉都能转红（`盲区必报 sys_dict_data.e2e_label_only` 等）。
   ⇒ 与 §11 同一条纪律：**"删掉一个判据面"必须由实测证明它没有承载面，不能由我没找到证明。**


**时区这条差点做成"每行都像未来时间"**：落库文本是服务器本地时间，而
`toISOString()` 是 UTC；本地 UTC+8 的机器上用 UTC 串做阈值等于把阈值往前挪 8 小时。
改成"现在"由 SQL 侧给（`NOW_EXPR = datetime('now','localtime','+1 hour')`，与
`db_state_audit.py` 同口径），自检传字面量把未来/过去钉成确定值。
另外 `FUTURE_CHECKS` 只列**创建类**时间戳：`sys_pat.expire_time` 设计上就在未来，
算进来等于把设计态判成缺陷——自检里有一条"终态不得报 未来时间\|sys_pat.expire_time"钉住它。

**谓词表可执行性对账**（清理脚本把 SQL 错误吞成一行日志 ⇒ 必须另有凭证）：把 58 条谓词逐条改写成 `SELECT COUNT(*) FROM <表> WHERE <谓词>` 在**只读**运行库连接上执行，实测 `谓词总数 58 / 不可执行 0`。（首轮我自己那个改写器把 58 条全判成语法错——`DELETE FROM x WHERE` 是跨行写法，正则得按 `[\s\S]` 吃；**那是探针炸了，不是判据红**，本批第三次踩同一类，见 §10 N-11。）当前库内会被删掉的行实测为：`posts=1, sys_post_e2e=1, shared_kv_expired=119, rolemenu_role2_residue=3`。

**收口实测**：`node tests/e2e/test-data-audit.mjs --selftest` ⇒
`SYNTH_OK 测试数据态审计 79 条双向（盲区/覆盖/终态/缺表与发现面响亮失败）`，EXIT=0；
变异证伪分两轮共 **27 条，全部被抓**（一批打印 `== 变异 25/25 被抓 ==`，追加 `label`/`name`
两个 token 各一条也抓到）：`盲区恒覆盖` / `盲区恒不覆盖` / `只看第一条谓词` /
`族归一不折数字` / `族归一不截窗口` / `扫描截断静默接受` / `扫描失败静默 continue` /
`查询失败静默当 0` / `发现面下限失效` / `终审信号正则恒真` / `豁免表失效` /
`无主键跳过失效` / `族去重失效` / `不上报盲区` / `谓词不分表` / `预筛少某族` ×5 /
`软删判据摘掉信号过滤` / `候选面摘 token` ×7。
接线：`run-gates.py` 新增 `testdatasynth`（自检，零外部依赖，实测 `PASS 0.2s`；
`--only=synth` 现跑 6 把全绿：`actsynth` / `verdictsynth` / `skiprsynth` / `endpcovsynth` /
`testdatasynth` / `viewsynth`）与 `testdata`（读运行库 ⇒ 归入 `LIVE_DB_GATES`，
**必须排在浏览器套件停止之后**）。

**一条必须写清的前置**：本工具第一次跑是在 round C 还在写库时跑的，于是
`软删残留：sys_post = 1` 与 `sys_msg_template` 两族"盲区"都是**在途数据**
（M24 刚软删的岗位、M86 建到一半的模板，套件自己的清理排在收尾）。
停库后复测：`ai_chat_history` e2e 0 行、`sys_notice_read` 孤儿 0 行、
`sys_notice` 未来时间 0 行、`flow_definition` 软删 it_/e2e- 2 行（`it_*` 属 Rust 集成测试
命名族，`residue-cleanup.mjs:113` 明示"保留不动"，且不在本判据的命名信号面内）。
⇒ 判据没错，**跑批时序**才是结论的一部分：跑在套件中间得到的是"此刻库里有什么"，
不是"套件收尾后漏了什么"，两者不得混用同一个数字。

### 7.19 写端点触达判据的两处自欺：`re.entries` 从未成功过，而"只期望抛错"的自检全绿

§7.17 交付的 `endpoint-coverage.mjs` 在 §8 待收口里挂着"生成基线并逐条定性"。本轮去收口时，
第一件事就是它**跑不起来**：

```
[FATAL] re.entries is not a function or its return value is not iterable   （EXIT=2，响亮）
```

`RegExp` 没有 `.entries` 这个方法（该写 `text.matchAll(re)`）。所以从交付那一刻起，
`parseWriteRoutes()` 每次都在第一个文件上抛错，**从未解析出过一条路由**。
而 `--selftest` 一直是 `SYNTH_OK 9 条双向`——因为那四条反脆弱用例**全部只期望抛错**：

| 自检用例 | 期望 | 对"永远抛错"的实现 |
|---|---|---|
| 路由条数 < 下限 ⇒ 抛错 | 抛错 | **通过**（它就是靠抛错判绿的） |
| 路由目录缺失 ⇒ 抛错 | 抛错 | 通过 |
| 数据集非 full ⇒ 抛错 | 抛错 | 通过 |
| full 但零写请求 ⇒ 抛错 | 抛错 | 通过 |

⇒ **"必须响亮失败"这类用例只证明了失败会响亮，没证明成功路径存在过。**
一个恒失败的实现能骗过全部判据，且它的下游（基线、`--gate`）看起来"只是还没跑"。
补的正控（用例 ⑩）：合成 121 条注册（120 `post` + 1 跨行 `delete` + 1 `get`）必须解析出**恰好 121**、
必须吃到跨行写法、必须滤掉读方法；再对真仓 `src/router/` 断言三条已知字面路由在册
（`POST /system/config`、`PUT /system/config`、`POST /common/upload`）。
修好后实测：`⑩ 正控：合成 121 条 / 真仓 D:\Projects\stepby\stepby-axum\src\router 解析到 197 条写路由`
——197 与本批静态分析的写路由总数**互证**（两条独立路径同数）。
变异证伪：把正控的期望条数改成不可能值 ⇒ 立刻红（`⑩ 正控条数不符`）。

**第二处自欺在覆盖面本身**：单用 `deep-e2e` 客户端数据集判"未触达"，161/197 条未触达里
一大片是 `PUT /system/user`、`DELETE /system/user/{id}`、`PUT /system/user/resetPwd`、
`POST /system/user/importData` 这类 **`main.mjs` 天天在打、deep-e2e 不打**的端点。
判据没算错——它判的对象错了：问的是"deep-e2e 测了什么"，写的却是"这一轮全量测了什么"。
补第二路触达源（用例 ⑪-⑭）：

| 用例 | 钉住的形状 |
|---|---|
| ⑪ 服务端独有触达 ⇒ 必须算覆盖；同时**单用客户端源**必须剩 2 条未触达 | 双向：并集真的在并，且两路的差集可观测 |
| ⑫ `serverTouchedFromRows([])` 必须抛 | 空集合不得当成"服务端零触达"继续判（窗口写错 / 表被清） |
| ⑬ `oper_url` 的查询串/锚点必须剥掉、重复与小写方法必须去重归一 | 否则 `/system/user/resetPwd?x=1` 与模板永不相等（漏判覆盖） |
| ⑭ 真开一个内存库跑 SQL：窗口内一行、窗口外一行 ⇒ 只许看见前者 | **"窗口由 SQL 负责"不能只是注释**——取数层的 seam 必须真跑一次 |

配套两条硬约束：`--operlog` 不给 `--since/--until` 直接 FATAL；基线新增 `sources` 字段，
`--gate` 时源集合不一致**拒绝比对**——拿两源结果去对一源基线会白赚一个更低的数字，
那是换判据而不是变好（与 §7.14"退出码不撤回已写出的文件"同一条纪律的另一侧）。
已知不足**写进注释而不是藏进白名单**：机器遥测通道按 b69 纪律不写 `oper_log`
（`/monitor/frontendError/report` 等），所以客户端那一路必须一直留着，两路是并集而非替换。

实测时间口径（读库判据的坑，与 §7.18 同源）：`sys_oper_log.oper_time` 落库是 **UTC 文本**
（当日 `max(oper_time) = 2026-10-20 02:29` 而本地 10:29），窗口值必须按库内口径写；
而 `sys_notice.create_time` 是本地口径。两表约定不同，属既有事实（b74 轮 25 的解析问题即同源），
本批不代为实现"统一时间戳约定"，只在两处注释里点名。

---

### 7.20 覆盖率判据的用法必须是"补面"，不是"记账"：M88 写端点补漏模块

两源基线（`endpoint-coverage.mjs --operlog --since='2026-10-20 00:40:00' --until='2026-10-20 03:03:17'`，
窗口 = main.mjs 收口复跑 + r1 + r2 的全部时间，`oper_log` 侧按库内 UTC 口径）实测：

| 口径 | 写路由 | 触达 | 未触达 |
|---|---|---|---|
| 只认 `reqstats`（客户端采集，单轮 r2） | 197 | 36 | 161 |
| `reqstats` ∪ `sys_oper_log`（同一窗口，服务端权威面） | 197 | 42 | 155 |
| `reqstats` ∪ `oper_log`（三轮合并窗口，**人工对账口径**） | 197 | **167** | **58** |

> 前两行的差别全部来自"UI 触发但源码里没有路径字面量"的端点——服务端那一路白捡 6 条，
> 这正是 §7.19 坚持两源并集的理由。第三行说明另一件事：**触达数主要由"跑了哪些套件"决定，
> 不是由判据决定**。窗口从一轮扩到三轮，167 与 58 就出来了；所以基线必须连窗口一起钉住
> （`sources` 字段），否则下次缩窗口就"自动变差"。

58 条不补就是"知道有洞然后记在文档里"。本批补了 **M88（六族、`--feature=88` 实测 46✅ / ❌0 / SKIP 0，21.9s）**，
全部是"写 → 读回 → 反证 → 自清理"闭环，每条判据的期望值都来自**改前实测**：

| 族 | 补上的端点 | 关键判据（实测数字，不是叙述） |
|---|---|---|
| 部门 | `PUT /system/dept`、`PUT /system/dept/updateSort`、`DELETE /system/dept/{id}` | 两 id 两 orderNum ⇒ 读回 `A=5 B=7`；2 id + 1 num ⇒ `400 deptIds 与 orderNums 数量不一致`；空串 ⇒ garde `长度不能少于 1` |
| 定时任务 | `POST/PUT /monitor/job`、`DELETE /monitor/job/{jobId}` | 以 `status='1'` 创建才安全（`sys_job_service.rs:409` 缺省给 `'0'`，`:453` 会 `scheduler.add_job` 装载成**真跑**）；判据含 `jobLog total 2 → 2`（增量必须 0，证明确实没执行）；重名 ⇒ `400 任务名称已存在`，非法 cron ⇒ `400 cron 表达式非法` **且按名回查 0 行** |
| 回调 | `PUT /monitor/webHook/{id}/status`、`POST …/{id}/test`、`POST …/log/{ids}/retry` | 目标只能出网：`127.0.0.1` 与 `192.0.2.1` 都被 SSRF 守卫拒（两次实测），故取 `http://1.1.1.1:81` + `timeoutSecs=1`；`test` 判据是 `data.ok=false costMs=1009 logId=72353`（**不得谎报成功**）；`retry` 判据两半：`data.count=0`（成功数）AND 日志 `total 1 → 2`（确实重投）——只写前半，"什么都没做"也能绿 |
| 报表三件套 | `PUT /report/dataset`、`PUT /system/report/{id}/status`、`POST /system/report/sub`、`PUT /system/report/sub/{subId}/status` | 非 SELECT ⇒ `400 SQL 模板校验失败: 仅允许 SELECT 查询`；`status='99'` ⇒ `400 status: 长度不能超过 1`；两渠道全关 ⇒ `400 至少开启一种推送渠道（邮件或站内信）`；启停双向可逆且**两次都读回** |
| 角色 | `PUT /system/role/dataScope`、`PUT …/authUser/selectAll`、`PUT …/authUser/cancelAll` | 授权→取消配对判据 `total 1 → 0`（恰减 1）；档位白名单见 §7.21 |
| 限流 | `POST/PUT/DELETE /system/rateLimit` | 只新建 `/e2e88/unused-{id}` 这种**不存在的路由**行，不碰 `*` 与业务档（b72 F71 的饿死教训）；`capacity 5 → 6` 读回，`capacity=0` ⇒ `400 capacity: 数值不能小于 1`；收尾必须 DELETE（活规则留在库里会改变全局节流） |
| 登录日志 | `POST /monitor/logininfor/unlock/{userName}` | 用**不存在的 e2e 账号名**调用 ⇒ `200 解锁成功` 且 `logininfor total 15452 → 15452`（不连坐：这个端点物理删除该用户名的登录行）；次级账号 ⇒ `403` |

清理面同步跟上（否则 §7.18 的盲区判据下一轮就红）：`RESIDUE_STEPS` 新增 `job_softdel_e2e`
（`sys_job` 产品侧删除是软删，实测每轮 +1），并把两条同名条目 `notice` / `notice_read`
合并成单条 OR 语句——**57 条 / 唯一名 57 个**（此前 58 条里有两个重名，任何按 name 建索引的下游会静默吞掉一条）。
`cleanupE2eResidue` 现在**逐条打印非零计数**（`清理逐条非零：posts=1, …`），
这是对 §10 N-18 那条"归因要花 5 次只读查询"的结构性了结。

#### 探针阶段自己骗了自己两次（都写进 M88 的代码纪律）

1. 只建了 A 没建 B，`idB` 是 `undefined`，于是发出去的 `deptIds` 是 `"2477,undefined"`。
   服务端 `parse_id_list` 丢掉非数字 ⇒ 1 个 id 对 2 个 num ⇒ `400 数量不一致`；
   而另一条 `"2477,undefined"` + `"9"` ⇒ 1 对 1 ⇒ `200`。**看起来是"判据反了"的产品缺陷，实际是探针发了畸形入参。**
   M88 因此内置 `needId()`：拿不到有限数字就记 FAIL 自曝，绝不把 `undefined` 拼进 URL。
2. `JSON.stringify(undefined)` 返回 `undefined`（不是字符串），探针在一次 `console.log` 后直接
   `Cannot read properties of undefined` 崩在半路——**第三次**踩 N-11 那一类"探针炸了 ≠ 判据红"。

其余 40 余条未触达端点的定性（不补的理由，逐类，条目全量在 `endpoint-coverage` 的 `--gate` 输出里）：

| 类 | 例子 | 为什么不补 |
|---|---|---|
| 清库类 | `*/clean`、`/monitor/error-log/clear`、`/monitor/slow-sql/clear` | 物理删除或清空进程内环形缓冲，**同轮其他模块的判据面正是那些行**；判据价值在"确认取消后不发请求"（`/monitor/slow-sql/clear` 已因此被断言为 0 次），把它做成必发请求等于自毁对账面 |
| 需真实外部凭据/硬件 | `POST /sso/token`、`/sso/introspect`、`/sso/revoke`、`/login/webauthn/start\|finish`、`/system/user/webauthn/register/*`、`/oauth2/unbind` | 需要真授权码流/passkey 硬件/三方 client 凭据；这些面已有后端 integration_tests 与 F106 passkey 成功链，浏览器侧伪造等于测 mock |
| 会改全局部署态 | `POST /system/uploadConfig/switchBackend\|test`、`PUT /system/tenant/package/features`、`POST /system/ipLocation/update`、`/system/backup/*-export` | 切存储后端 / 改套餐能力位 / 换 xdb 库都是**改变其他用例运行前提**的动作，跑完不可逆或需重启；`ipLocation/update` 的 UI 禁用态已由 M87 判据钉住（`xdbLoaded=false` ⇒ 按钮 disabled） |
| 破坏在册业务数据 | `POST /system/user/{userId}/anonymize`、`DELETE /system/user/webauthn/credentials/{credId}`、`POST /system/user/importData` | 匿名化不可逆、删凭据影响真实登录面；`importData` 需要一份 xlsx 夹具且会批量建用户 |
| 平台专属，且判据需要"未挂载候选"这一层枚举 | `POST/PUT/DELETE /system/tenant/menu*` | `nav.l3` 在运行库处于放开态（实测重复挂载返回 `400 该菜单已加入本租户导航，不能重复挂载`，不是关闭态 403），要写自包含闭环需先枚举"未挂载候选"面，属另一条链路 ⇒ 立案 §10 N-19 |

---

### 7.21 真缺陷（M88 探针实测）：`dataScope` 非法档位被 200 接受并落库

**现象**（改造前实测，非推断）：`PUT /system/role/dataScope` 传 `dataScope="9"` ⇒
`{"http":200,"code":200,"msg":"修改成功"}`，回查 `GET /system/role/{id}` 得 `dataScope=9`，
库里 `sys_role.data_scope` 真的写下 `'9'`。

**为什么"读取侧已经 fail-safe"不足以结案**：`min_data_scope` 取数值**最小**档，消费点按
`match scope { 1..5, _ => 本部门 }` 分支，未知档确实不会越权。但——

1. 显示与行为分裂：管理端显示"9"，实际过滤是"本部门"。管理员据此"改回正常档"的操作失去依据。
2. `0` / 负数档会**压过**同用户其他角色的合法档（取最小值），故障形态是"权限莫名变小"，
   比越权更难归因。
3. `'02'` 这类形态能 `parse` 成 2 却**不等于** `'2'`：全仓 5 处
   `data_scope.as_deref() == Some("2")` 的自定义档判定静默失配（`sys_dept_service.rs:210`、
   `sys_flow_service.rs:2302`、`sys_user_service.rs:1076`、`custom_scope.rs:262` 等），
   而 `min_data_scope` 仍把它当 2 ⇒ "取最小值生效、自定义部门分支不触发"。

**修法（写入侧拒，判据单一事实源）**：`common/data_scope.rs` 新增 `DATA_SCOPE_VALUES = [1,2,3,4,5]`
与 `is_valid_data_scope()`（**单字符 + 白名单**，两条都要：只判 parse 会放进 `'02'`，只判长度会放进 `'9'`）；
`sys_role_service.rs` 加 `ensure_data_scope()` 并挂在**三条**写入路径（`add_role` / `edit_role` /
`update_data_scope`）上；文案 `error.role.data_scope_invalid` 同时进 zh / en 两份 yml。

**为什么这条改动没有打断真实流程**：前端 `DataScopeDialog.vue:89-94` 的候选值恰为 `'1'`–`'5'`
（写死在组件里，不是自由输入），运行库 `sys_role` 改造前后都只有在册合法档；实测当时库里唯一的
`'9'` 是**我自己的探针**造的（2 行，`role_name LIKE 'e2e88%'`，已被清理谓词覆盖）。
顺带一次 YAML 自爆：en 文案里写了 `allowed: 1=all` 这种"值里带冒号"的裸标量，
直接把整份 locale 打坏，编译期报 `cannot find _rust_i18n_t in the crate root`（1551 个错误的根因是 locale 解析失败）
⇒ 文案里不得出现 `: `，或必须加引号。

**锁与变异证伪**（都是实跑，不是"写了就算"）：

| 锁 | 内容 | 变异实测 |
|---|---|---|
| 单测 ×3（`common::data_scope::tests`） | 五个合法档逐个接受；`0/6/9/10/-1/x/空串/带空格/'01'/'1.0'` 逐个拒；**反证条**"白名单必须窄于任何可解析整数" | 把实现换成 `raw.parse::<i32>().is_ok()` ⇒ 2 条红（含反证条） |
| 集成 `test_role_data_scope_rejects_unknown_tier` | 三条写入路径各判一次 400（HTTP 状态码 + 业务码 + 文案非空且不以 `error.` 开头）；被拒的新增**不落库**；合法档 `2`→`4` 正控照常写；被拒的 `9` **不留痕**（读回仍 `4`） | 只摘掉 `update_data_scope` 一处守卫 ⇒ 该测试红，并复现改造前的 `{"code":200,"msg":"修改成功"}` |

**写这个测试时自己踩的两处**（都属"测试面比产品面更早出错"）：
① `TestContext` 的 `post_json/put_json/delete_json` 内部就断言 `code==200`，
拿它发"期望 400"的请求会先炸在自己的 helper 上（报的是"业务码应为 200"，容易被误读成守卫没生效）
⇒ 非快乐路径必须走 `send_raw(ctx.request(...))`；
② `roleName` 的 garde 长度按**字节**算，`集成测试角色-档位守卫` 是 31 字节 ⇒ `400 role_name: 长度不能超过 30`。
这条红不是我判据写错，而是我按"字符数"臆测了契约；实测文案之后改成合法短名。

### 7.22 收口第三轮：把"采了不判"的那一轴变成棘轮，顺带清掉一条跨脚本的自欺

§7.19 给数据集加了 `full` 标记、§7.20 用它做了**触达**对账，但同一份 `deep-e2e-reqstats.json`
里的 `count` 维度**一直没有人读**——runner 每轮打印 Top8 之后就把全量分布扔在磁盘上。
这一轴的失败形态不是"报错"而是"变多"：某个页面改成每次渲染都全量拉列表，套件全绿，只有翻 JSON 才看得见。
本轮补 `request-storm.mjs`（出站请求量棘轮），并把两条跨脚本的坑一并清掉。

**判据口径必须是"每导航均值"，不是"每轮总次数"**——这条不是我原设计的口径，是 §10 N-13 早在 b74 就给出的结论：
总次数同时由"这个模块本轮访问了几页"与"机器快慢（轮询/心跳类端点与墙钟时长成正比）"驱动，
任何绝对阈值、甚至"总数相对增幅"都是**与环境耦合**的判据（AGENTS《门禁全景》铁律），当初因此只落盘不判。
本批把它的采集前提补上（`capture-kit.mjs` 新增 `navCount`：只数 main frame 的 http(s) `framenavigated`；
子 iframe 与 `about:blank` 不计——少计让密度偏高、属可发现的错，多计让密度偏低、属发现不了的错），
判据才第一次能落地：按 `(动作, 端点)` 键聚合 ⇒ `density = total / max(1, 触达它的各模块导航数之和)` ⇒
与基线逐键比密度（容差 `STORM_TOLERANCE` 内不报）⇒ 基线没有的新键按 `NEW_DENSITY_FLOOR`（**每导航**次数）分档 ⇒
基线缺 `window`/`perKey`/`full`、`metric` 不是 `density-per-nav`、或记录的 `tolerance`/`newDensityFloor`
与代码常量不一致 ⇒ **拒绝比对（EXIT=2）** ⇒ `--update-baseline` **先比后写**（退步时一个字都不落，同 §7.14）。
纯 API 动作（如 M88，一次都不导航）分母取 `max(1, 0)=1` 按"一次工作单元"计，不会算出 `Infinity`。

**采集侧自己也要有锁**：`navCount` 坏掉不会报错，只会让全体密度一起变大或变小，其中"变小"那一半是静默放行
⇒ `capture-kit-selftest.mjs` 用桩 page 直接 fire `framenavigated` / `request`，钉住"main frame 的 http/https
各计一次、`about:blank` 与子 frame 不计、数字归一、`beginAction` 换桶、快照条数与降序"共 5 条
（条数由计数器 `hubChecks` 打印，不写进文案——写死的数字抄一次就漂一次，同 `md_table_guard` 的口径）。
真实服务上的端到端证明：M87 单模块复跑落盘 `navs=65`、`load | GET /system/notice/listTop ×36` ⇒ 密度 0.55/导航，
而同一条数据在旧口径里是"×36 次"这个无法判断的数（b74 的 Top8 报的就是它）。

| 交付 | 内容 | 变异证伪实测 |
|---|---|---|
| `capture-kit.mjs` | 新增 `navCount`（main frame http(s) 导航计数）并以 `navs` 字段随每行落盘（`runner.mjs` 写入） | `capture-kit-selftest.mjs` 5 条判据（桩 page 直接 fire 事件）：about:blank / 子 frame 计入即红 |
| `tests/e2e/dataset-window.mjs`（新） | `readWindow()` + `assertFullRun()` 两份**纯函数**，被 `endpoint-coverage` 与 `request-storm` 共同引用 ⇒ 两条闸只有一份实现 | 见下两行（两侧消费者的自检各自转红） |
| `request-storm.mjs --selftest` | 12 组合成双向：聚合与密度口径（求和 / 分母 / 峰值归属 / **最密动作定位** / `navs=0` 不为 Infinity）；五类响亮失败（非 full、缺窗口、空 rows、**不带 navs**、坏基线）；容差正反；**页数变多而密度不变不得报**；新键与"基线 0"双向；fail-closed；畸形行；基线形状闸（1 正控 + 9 坏输入） | 四组变异各自转红：摘掉 `noNavs` 闸 ⇒ ⑤ 红；分母去掉 `max(1, …)` ⇒ ① 红（`Infinity`）；去掉 `metric` 闸 ⇒ ⑫ 红；**把比较式从 `cur.density` 改回 `cur.total` ⇒ ⑥⑧ 同时红**。还原后 `SYNTH_OK … 12 组`，EXIT 0 |
| `endpoint-coverage.mjs` | `loadWindow`/`loadTouched` 改为引用共享模块，删掉本地那份 `full` 判定副本 | 自检仍 `SYNTH_OK … 18 条双向`，正控条数未变（`合成 121 / 真仓 197 条写路由`） |
| 旧格式数据集的响亮失败 | 拿本轮早期（加窗口字段之前）的 round D/E 产物分别跑两条判据 ⇒ 都打 `[FATAL] 数据集没有 windowStart/windowEnd（旧格式…）`、**EXIT=2** | 这是设计判据而非事后补的锁：拿它冒充"窗口内没有请求"就是把"没跑"读成"没覆盖" |
| 载体 | `run-gates.py` 新增 `stormsynth`（常驻自检）与 `storm`（`--gate`，前置同 `endpcov`：缺数据集 EXIT=2 ⇒ 汇总打 UNRUN、整体非零）；`ci.yml` 的 `doc-gates` 补 `node request-storm.mjs --selftest` | 根仓无 remote ⇒ CI 今天仍不会真跑，实际载体是 `run-gates.py` 与 preflight（§10 立案不变） |

**换判据的两条静默通道，各配一道闸**（都属于"永不红"那一侧，比写反比较式更危险）：

* 参数：`tolerance` / `newDensityFloor` 写进基线，比对时与代码常量逐条核——把容差从 0.25 调到 0.6
  再拿旧基线比，数字确实"变好"，但那是换判据（与 §7.19 的 `sources` 源集合对账同一条纪律）。
* **口径名** `metric`：`perKey` 里的数从"每轮总次数"换成"每导航均值"，形状一模一样、数字量级也overlap，
  没有 `metric` 这条闸的话新旧基线互换不会有任何动静。

**两处"我自己差点被洗白"的形状**（都属于跨脚本复用时的新坑）：

1. **判据脚本之间共享的只能是纯函数模块**。`request-storm` 最初写 `import { loadWindow } from './endpoint-coverage.mjs'`，
   而 `endpoint-coverage.mjs` 底部按 `argv` 直接执行 ⇒ 跑 `request-storm --selftest` 打出的是**对方**的
   `SYNTH_OK 写端点触达判据 18 条双向` 并且 `process.exit(0)`：自己的 12 组一条没跑，却留下一条"绿"的记录。
   这比缺判据更坏——它带着一份看起来正确的自检输出。同族约束本仓早已存在
   （`collect-warnings` 因"import 期就要凭据"而不进 `run-gates.py` 清单），本轮是把同一条规则用到"脚本互相 import"上。
2. **提示语必须点名调用方**。抽出来的 `readWindow()` 文案写"请显式给 `--since=/--until=`"，
   而 `request-storm` 根本没有这两个旗标（它判的是本轮自己的出网分布，"任意窗口"无意义）；
   `endpoint-coverage` 才有，且只在 `--operlog` 路径生效（已回查 `main()` 的旗标解析确认，不是凭印象）。
   一条不存在的恢复路径会被照着敲，然后变成"判据看起来坏了"的误报 ⇒ 文案改为按两个消费者分别给正确做法。

顺带把 §10 的两条立案结掉：

* **N-20**（"`endpoint-coverage --gate` 不能进固定清单，因为窗口得每轮改写"）——它自己给出的解法
  （把最近一次全量轮的起止写进机器可读产物、让 `--gate` 自己取窗口）本批已落地（`runner.mjs` 写
  `windowStart/windowEnd`，UTC 裸文本与 `sys_oper_log.oper_time` 同口径，实测 `windowStart=2026-10-20 04:56:54`
  而本地 12:56），所以 `endpcov` 与 `storm` 两条现在都在 `run-gates.py` 常驻，缺数据集时 EXIT=2（UNRUN），不是静默 PASS。
* **N-13**（"接口风暴判据不能按每动作请求数判"）——分母（`navs`）本批已采、密度判据已实现并有变异锁；
  立案里设计的第二步（把端点分"已声明轮询"与"未声明"两类、各自设阈）**本批未做**，转下批 ⇒ §10 N-21。

### 7.23 round E 抓到的第二条时序耦合判据：整表重建 244 行的耗时超过固定 sleep

round E（88 模块全量，`✅1229 / ❌2 / SKIP 34`，EXIT=1）的两条红都在 M87 菜单页的
「展开/收起」toolbar 判据上：

```
[04:52:11] ❌ 菜单: 「展开/收起」切换生效 - 点击落地=click 可见行 8→8（期望增加）、展开图标 0→0、等掉的遮罩="无"
[04:52:15] ❌ 菜单: 「展开/收起」可逆（点回来复原） - 二次点击后可见行=244（期望回到 8）、展开图标=56
```

同一轮里，部门页 toolbar（`10→1`，10 行的重建）在 04:51:58 就**绿**，菜单页**行内**展开/收起（`8→9`）
在 04:53:47 也**绿**，`不发列表请求` 那条同样绿（期间 0 条请求）⇒ 不是产品没实现，也不是网络问题：
红的只有"菜单页整树重建 244 行"这一种负载。把两行凭证并起来读就是答案——第一次读到的 `8→8` 是
"重建还没完成"，第二次读到的 `244` 是"第一次的效果刚落地、第二次的效果还没落地"——
处理函数是 `refreshTable=false→nextTick→true` 的**整表销毁重建**（`useTreeTableSort.ts:69-74`），
菜单页 244 行的重建耗时能超过判据里写死的 `sleep(1600)`。**固定 sleep + 采样一次**在这族判据上必然
随负载翻红/翻绿（与 §3.60.7 的骨架屏、§7.13 的 M25 是同一条形状，只是这次栽在 244 行的重建上）。

修法不是把 sleep 调大（换个机器负载又会犯），而是**轮询到落定**：`waitTreeSettled(predicate)`
每 300ms 采样一次，要求"期望条件成立 AND 连续两次采样的 `visible` 与 `expandedIcons` 完全相等"才认账，
上限 9s；并把**落定耗时与 `settled` 写进凭证**（说不清等了多久的那条红，下批无从判断是慢还是坏）。
另加一条与数据量无关的下限守卫 `visible > 0`：重建中途有一瞬空表，不加这条时"塌成空表"会被
"期望减少"的方向判据读成一次成功的收起。

| 验证 | 实测 |
|---|---|
| 单模块复跑（真实服务 + 当前产物） | `模块 87 结束：✅ 85 / ❌ 0`，EXIT=0，135.2s；后端窗口 ERROR/WARN **0 条**；失败请求仅 1 条设计内负路径（`/tool/http-debug/execute` SSRF）；数据集落盘 `full=false` ⇒ 走 `deep-e2e-reqstats.incremental.json`，不覆盖全量产物（§3.63） |
| 落定耗时与方向明细（**round F 复跑回填，实测非印象**） | 四条 toolbar 判据全绿且都带上了落定凭证：部门 `10→1` **313ms** / 部门可逆 `=10` **319ms** / 菜单 `8→244` **328ms** / 菜单可逆 `=8` **324ms**（四条均 `settled=true`、`等掉的遮罩="无"`、`点击落地=click`）。同轮 `模块 87 结束：✅ 85 / ❌ 0`、全量 `✅1231 / ❌0 / SKIP 34 / 2748.1s / EXIT=0`。**与 round E 那两行红对照**：E 读到 `8→8`（重建未落定）与 `244`（第二次效果未落定），F 在同一个 244 行负载上用 ~330ms 的轮询拿到终态 ⇒ 证实根因是"采样太早"，不是产品缺陷，也不是把 sleep 调大就能稳（330ms 是本轮实测，换慢机器仍可能超过固定值，这正是轮询存在的理由） |
| 为什么这不是"放宽基线" | 判据的**结论条件一个字没松**（仍要求方向正确 + 图标数变化 + 复原到点击前实测值），改的只是"什么时候读" |

### 7.24 另两条立案做成机器闸：N-14（审计的时序前置）与 N-3（`--plan` 不该要凭据）

**N-14**：`test-data-audit` 的本体只在"浏览器套件已停"时成立，此前这条前置**只是文档纪律**。
本轮把它做成工具自证——`activeWriteVerdict(report.timing)`：距最近一条 `sys_oper_log` 写入不足
`ACTIVE_WRITE_MINUTES=2` 分钟 ⇒ 打印 `[FATAL] 时序前置不成立…以上发现**不作数**` 并 **EXIT=2**（UNRUN）。
阈值 2 分钟不是拍的：round E 实测 88 模块 / 2722.3s ⇒ 平均 31s 一个模块，2 分钟跨约 4 个模块的写入窗口。
报告照常打印（证据不能藏），只是退出码拒绝把它当结论。

**自然实验（就在 round F 写库期间跑的，不用事后编）**：

```
ℹ 时序提示：库内最近 oper_log 写入 = 2026-10-20 05:14:17.154534800（UTC，距今 0 分钟）
✘ 软删残留：sys_post.post_code = 1
[FATAL] 时序前置不成立：最近一条操作日志距 0 分钟前（阈值 2 分钟）⇒ 浏览器套件仍在写库…
LIVE_EXIT=2
```

同一条 `sys_post` 软删残留正是 §7.18 定性过的"在途数据"（停库复测归零）——现在工具自己拒绝把它读成缺陷。

**自检把我自己写错的 fail-open 抓了出来**（两条，都属于 `Number()` 对 `null` 的态度）：

* 第一版写 `const mins = Number(timing?.minsAgo)`，而 **`Number(null) === 0`** 且 `Number('') === 0` ⇒
  "空库（oper_log 无行）"被判成"0 分钟前刚写过"而**错误拒绝**，同时"有行但时间不可解析"那一支
  **永远走不到**（本该拒绝却会被当成很旧而放行）。自检 ⑫ 组的"空库必须放行"直接转红把它暴露出来。
  修法是先把 `null/undefined/''` 归成 `NaN`（=判不了）再比较，且 `maxTime` 有值而解析不出 ⇒ 拒绝。
* 这与 §门禁前言第 ⑤ 条"非数值一律 fail-closed"是同一条纪律的**另一面**：`NaN < 2` 恒 false 会放行，
  `Number(null) === 0` 会误拒——两个方向都错，必须先区分"取不到"与"取到了 0"。
* 新增 12 组双向（7 类输入 + 5 类边界：0 分钟前 / 1 分钟前 / 负差值 / 恰等于阈值 / 停库后 5 分钟），
  每条"必须拒"都有配对的"必须放行"。审计自检从 88 条涨到 **`SYNTH_OK … 97 条双向`**（条数由脚本自己打印）。

**N-3**：`node tests/e2e/deep-e2e.mjs --plan` 此前要先注入 `STEPBY_TEST_*` 才能跑——规划类命令被凭据挡住，
而 `test-config.mjs` 的 fail-fast 发生在**模块导入期**，静态 `import` 无法"先看 argv 再决定要不要载它"。
改成条件式动态导入（ESM 顶层 await）：`--plan` 不载 `test-config`，真跑用例的路径照旧 fail-fast。
**凭据纪律本身一个字没松**，变的是加载时机。双向实测：无凭据 `--plan` ⇒ `模块总数 88 … --range=76-88`，EXIT=0；
无凭据 `--feature=1` ⇒ `必须设置环境变量 STEPBY_TEST_USER`，EXIT=1。
**"改完动态导入后真跑路径还活着"这一侧另跑过一次**（收口链第一步，带凭据、单模块）：
`模块 1 结束：✅ 84 / ❌ 0`、`耗时 103.4s`、`SKIP 1（业务跳过 1 / 工具自曝 0）`、
`失败请求（HTTP>=400）总数: 0`、`后端日志 ERROR/WARN 种类: 0`、**EXIT=0**
⇒ 条件式动态导入没有把凭据链洗成"看起来能跑"（只测 `--plan` 那一侧是不够的）。



### 7.25 §7.20 那张"定性表"落成机器可查的登记表：未触达理由必须逐条签名

§7.20 把 58 条未触达端点按五类给了理由，但那五类**只写在台账里**——判据只数条数，
下一批新添一条未触达，只要总数还在降，`--gate` 照样绿。这就是 AGENTS《门禁全景》"写了没接线=没写"
的又一副面孔：**理由写在文档里不是判据**。本批把它做成 `endpoint-coverage-reasons.json`
（与基线同目录，`auditReasons()` 纯函数对账，`--gate` 与 `--update-baseline` 两路都拦）。

四条形状约束（每条都由一条自检用例钉住，见下）：

| 约束 | 落法 | 为什么是这个方向 |
|---|---|---|
| 未触达 ∖ 已登记 ⇒ **红** | `missing`：条目缺失**或** `why` 只有空白都算没登记 | "空字符串理由"与"没写"必须同罪，否则登记表能靠 `why: " "` 刷绿 |
| `kind` 表外值 ⇒ **红** | `badKind`：只允许 `by-design \| needs-fixture \| other-suite \| todo` 四值 | 分类散开之后，"这条到底欠不欠账"重新变成口口相传 |
| 已登记但**这轮打过了** ⇒ 只打 ℹ | `stale`（不进红灯） | 这是好消息。把好消息报成红灯的判据，下一轮就没人再登记了——登记率会掉到 0 |
| `kind=todo` 单独计数并打印 | `todo` | 欠账不许化进水里：`136/136 条已签名（kind=todo 欠账 18 条）` 这一行是**每轮必看的数** |

实测（F 窗口两源基线，`node tests/e2e/endpoint-coverage.mjs --gate --operlog`）：

```
[endpcov] 未触达登记：136/136 条已签名（kind=todo 欠账 18 条；登记可退役 0 条）
```

136 条按类：`other-suite 94 / by-design 12 / todo 18 / needs-fixture 12`。登记表缺失或 JSON 坏掉
一律 `loadReasons()` 抛错（"没登记"与"表坏了"必须可区分，同 §7.22 的 EXIT=2 那一路）。

**自检 ㉑ 组 10 条双向**（7 条必须红 + 3 条正控：全干净时零发现、`uncovered` 传非数组不得抛、
**自足的理由不得被"同上"规则误伤**），`--selftest` 从 30 条涨到
**`SYNTH_OK 写端点触达判据 40 条双向`**（条数由脚本打印）。变异证伪两次：

1. **真数据侧**：从登记表删掉 `POST /system/user/importData` ⇒ `--gate` **EXIT=1** 并点名该条
   （`MUT_B_EXIT=1`），还原后 `RESTORED_EXIT=0`。
2. **代码侧**：把 `missing.push(k)` 改成 `missing.push(...(e ? [k] : []))`——保留"检测"、只丢"未登记那一路的上报"
   ⇒ `SYNTH_FAIL: ㉑ 未登记的新洞必须点名：实际 POST /e`，**EXIT=1**，还原后 40 条全绿。
   第一次尝试的变异写的是 `if (false) missing.push(k)`，结果**不是**一条干净的 `㉑` 红线而是
   `TypeError: Cannot read properties of undefined (reading 'kind')`：`!e` 那一支被摘掉后
   `else if (!kinds.includes(e.kind))` 直接吃到 `undefined`。崩掉同样是 EXIT≠0（fail-closed 没破），
   但**"红在哪条用例上"这条信息丢了**，拿它当变异证据等于没做 ⇒ 改成只在"上报"上动刀，
   让 `if/else if` 链保持结构有效，红线才精确指到 ㉑ 的第 1 条用例。

顺带把 §7.20 的 5 类理由与登记表四值做了映射（`by-design`=清库/改全局部署态，`needs-fixture`=需凭据或硬件，
`other-suite`=另一套件天天在打，`todo`=本可自动化但本批未做）——**台账里的分类文字没删**，
登记表是它的可执行副本，两边不一致时 `--gate` 红的是判据侧，这是唯一能防止"文档改了就忘"的方向。

#### 7.25.1 判据上线后第一个被抓的是我自己填的表：136 条里 93 条是同一句话

登记表 `--gate` 转绿之后，我按 §7.11 的教训回查**内容**（不是判据形状），实测：

| 指标 | 上线首版实测 | 说明 |
|---|---|---|
| 最多复用的同一条 `why` | **93 条**共用一句"本轮窗口（…）内未触达；同日其他轮在 sys_oper_log 留有该端点的写痕迹" | 判据只查"有没有签名"，查不出签名是**模板** |
| 最短 `why` | **2 个字符**：`同上`（`POST /system/user/webauthn/register/finish`） | 字面意义上的没写 |
| 含"同上"的条目 | **11 条** | 跨条目指代：条目集合一变（新增/删除/改序），"同上"指向的就是另一条理由 |

这正是本批 §3.68 自己写下的那句"不能留模板句"——**写完规则的那一轮就违反了它**，
而且是判据拦不住的违反（"签了名"与"签的是空话"在 `missing` 判据眼里一样）。两处修复：

1. **内容改成逐条实测证据**。写一次性生成器（`_scratch/gen-reasons-evidence.mjs`，不入库）
   只读运行库，对每条 `other-suite` 端点在 **F 窗口之外**的 `sys_oper_log` 里取真实留痕：
   `行数 + 首末 UTC 时刻 + 一条样例 URL`，写进各自的 `why`。
   实测：今日 `oper_log` 写痕迹 1394 行、窗口外 1287 行、**94 条全部有留痕**（⇒ 没有一条 `other-suite`
   是凭印象分的；生成器对"窗口外零留痕"的条目直接 `exit(1)` 拒绝落盘——**先判后写**，同三个收紧入口）。
   改写后再量：**重复文案组数 0**、最短 `why` **25 字符**、`--gate --operlog` 仍 **EXIT=0 / 136/136**。
   剩下 11 条"同上"（含 `by-design`/`todo`/`needs-fixture` 三类）逐条手写自足理由，无一条留指代。
2. **把"同上"做成机械判据**：`why` 含"同上"即计入 `missing` ⇒ 红。自检 ㉑ 补两条：
   含"同上"必须报（红）、自足理由不得被这条规则误伤（正控）。
   规则能机械化的原因很朴素：**登记表要能被独立复读**——只在整表里读得通的理由，不是理由。

顺带一条对表本身的读数订正：`--gate` 的"登记可退役 N 条"就是 `stale`，本批一直是 **0**——
它不是"判据没工作"，而是"没有一条已登记的端点在这轮被真打过"；
`POST /system/user/importData` 那一次真数据变异（删登记 ⇒ EXIT=1）才是这条判据的正向证明。

### 7.26 登记表闸排错位置：拿错旗标跑会把人引去给"服务端证明打过"的端点补登记

§7.25 的登记表上线后，我第一次用 `--update-baseline`（**漏了 `--operlog`**）验证拦截，实测：

```
❌ 未触达但没登记理由：25 条…
    · 无登记：PUT /report/dataset
    · 无登记：PUT /system/dept
    · 无登记：PUT /system/dept/updateSort
```

而这三条**都是 M88 天天在打的端点**（`sys_oper_log` 里就在窗口内）。也就是说：入口把
**登记表闸排在了口径闸之前**，于是一个"旗标与基线不同口径"的问题被报成了 **25 条**"没登记理由"
（单源未触达 161 与两源登记表 136 的差集，逐条都是"服务端已证明打过"的那一路白捡的条目）。
这个方向比漏判更坏——它给出的**修复建议是错的**：照着提示去补登记，就等于给服务端已证明打过的
端点签上"永不触达"的理由，登记表从此与事实相反，而 `--gate` 会一直绿。

修法是把 `assertComparableBaseline` **提到登记表闸之前**（`endpoint-coverage.mjs` 的 `main()`），
顺带删掉 `--update-baseline` 分支里那份**重复的**可比性判定（两处判据必然漂移，现在写基线用的是
上面那道已经跑过的闸的结果 `comparable`）。修完实测三种旗标组合：

| 组合 | 实测 |
|---|---|
| `--gate --operlog`（与基线同口径） | `未触达登记：136/136 条已签名（kind=todo 欠账 18 条）`，**GATE_OPERLOG_EXIT=0** |
| `--gate`（漏 `--operlog`） | `[FATAL] 基线源集合是 oper_log+reqstats，本轮是 reqstats——换源必须先换基线…`，**GATE_SINGLE_EXIT=2**（不再报"无登记"） |
| `--update-baseline`（漏 `--operlog`） | 同上一条，**UB_SINGLE_EXIT=2**，且基线文件 md5 未变（`endpoint-coverage-baseline.json: OK`） |

另外把"当前用的是哪套触达源"打进未登记报错的**上下文行**（`注意口径：本表的签名集合按触达源划分，
当前用的是 X，基线记的是 Y——换旗标请先换登记表`），因为这条错的第一反应是"是不是漏登记了"，
不写出来就会照着补。

同批补上第三处同类"静默/误导"形态：**基线文件本身坏了**此前是 `JSON.parse` 直接抛裸栈
（和 §7.19 抓过的 `re.entries` 一样属于"入口没有兜底的响亮失败"）。现在解析失败 ⇒
`[FATAL] 基线文件解析失败：<路径> — <原因>（"没有基线"与"基线坏了"必须可区分）`、**EXIT=2**。
实测：把基线写成 `{oops` ⇒ `BADBASE_EXIT=2` 并打出该 FATAL 行；还原后 `md5sum -c` 通过、
`--gate --operlog` **EXIT=0**、`--selftest` EXIT=0。

**归纳成一句**：判据栈里"闸的顺序"和"闸的内容"一样是判据的一部分。同一批输入，
先跑哪道闸决定了**报错信息把用户导向哪个动作**；导错的闸比没有闸更糟，因为它会让人主动把事实改成与判据一致。

### 7.27 门禁汇总器自己把 clippy 洗成 PASS：标签写着 FAIL(101)，计数算它 PASS

终程 `python scripts/run-gates.py`（33 把，316s）打印：

```
fmt         FAIL     3.9s
clippy      FAIL(101)   48.9s
...
PASS 31 / FAIL 2 / UNRUN 0  （共 33，316s）
  ✘ FAIL  fmt
  ✘ FAIL  mdtable
```

**被点名的两条里没有 clippy**，而它当时是真的编译失败：

```
error: this `if` statement can be collapsed
   --> src\service\sys_role_service.rs:563:9
error: could not compile `stepby-axum` (lib) due to 1 previous error
```

根因是同一份退出码被**两处不同口径**读：

```python
state = {0: "PASS ", 1: "FAIL ", 2: "UNRUN"}.get(rc, f"FAIL({rc})")   # 打印：101 ⇒ "FAIL(101)"
fails = [r for r in results if r[1] == EXIT_FAIL]                     # 计数：只有 rc==1 才算失败
```

`cargo`/`clippy` 失败退出的是 **101**，于是"标签红、计数绿"：`PASS 31` 里含着那条真红，
`FAIL 2` 不含它；整体退出码只因别的门禁而非零——**假如这轮 fmt 与 mdtable 都是绿的，
汇总就会打 `PASS 33 / FAIL 0` 并返回 0**。这是本表前言第 ⑤ 条"非数值一律 fail-closed"的
又一副面孔：**"取不到分类"被读成了"没有失败"**，与 `NaN > 容差` 恒 false、`Number(null) === 0` 同源。

修法（`scripts/run-gates.py`）：

| 改动 | 内容 |
|---|---|
| `gate_state(rc)` | 纯函数，三态归一：`0 ⇒ pass`、`2 ⇒ unrun`、**其余一律 fail**（101/127/负信号） |
| `gate_label(rc)` | 展示标签与计数**同源**（`FAIL ` / `FAIL(101)`），杜绝"两处各写一份" |
| `overall_exit(results)` | 任何非 pass 都返回非零 |
| `--selftest` | 11 条合成双向：`0/1/2` 各归其位 + `101/127/-6` 必须 fail + 标签与计数同源 + "只有一把 101 时整体非零" + "全 PASS 才返回 0"（正控）+ "混合输入不得把 fail 洗成 0" |
| 载体 | `ci.yml` 的 `doc-gates` 新增 `python run-gates.py --selftest`（排在所有自检之前）；本地由收口流程直接跑 |

**变异证伪**：把 `gate_state` 的兜底改回 `return "fail" if rc == EXIT_FAIL else "pass"`（即原口径）⇒
`SYNTH_FAIL` 六条同时转红（101 / 127 / -6 / 标签同源 / 只有 101 时整体非零 / 混合输入不得洗白），
**EXIT=1**；还原后 `SYNTH_OK … 11 条双向`，EXIT=0。

顺带修掉这条红本身：`ensure_data_scope` 的嵌套 `if let` 按仓内既有风格改成 let-chain
（`gen_table_service.rs:2298`、`scim_service.rs:176` 都注明"嵌套 if 会触发 `clippy::collapsible_if`"，
项目已在用该语法），改后 `cargo fmt --check` 与 `cargo clippy --all-targets -- -D warnings` 复跑。
**为什么这条值得单独成节**：它不是"某个门禁红"，而是"汇总器把红记成绿"——
同一份日志里所有此前引用 `PASS 31 / FAIL 2` 的结论都可能少算一条真红。
收口期凡引用过汇总计数处都得复核：**本轮逐条数过 `--- <name> EXIT=<rc> ---`**
⇒ `EXIT=0` 30 条、`EXIT=1` 2 条、`EXIT=101` 1 条，**被洗掉的只有 clippy 这一条**，
其余红都是 rc=1（本来就会被计入），所以本批此前引用的其他汇总数没有连带失真。

### 7.28 `seed_diff` 拿 0 字节空库比出"零漂移 PASS"：R3 的方向语义天然会把"没建库"读成"没漂移"

终程跑种子漂移审计，第一版链脚本是 `timeout 240 cargo run` 建纯种子库再比对。实测：

```
=== 第二实例退出码 101 （timeout 124=跑够时间后正常掐掉）END 15:26:44 ===
=== seed_diff EXIT=0 END 15:26:44 ===
```

第二实例**根本没起来**：`cargo run` 要先重写 `target/debug/stepby-axum.exe`，而 8080 上跑着的后端
正占着这个文件 ⇒ `error: failed to remove file ...` ⇒ rc=101。留下的 `data/seed-check.db` 是
**0 字节、0 张表**的空文件（`sqlite3` 实测 `tables 0`、`no such table: sys_menu`）。

而 `seed_diff.py` 照样打 **EXIT=0**。它的口径里第 ③ 条规则（b54-b57 实证沉淀）是：

> R3 方向语义：种子有→运行库无 = 漂移(丢失)；两库都有但值不同 = 漂移(篡改)；
> **运行库有→种子无 = 运行数据（e2e/运营产生），仅汇总不计失败。**

种子库空 ⇒ 公共表 0 张 ⇒ 每条差异都落进"运行库有、种子无"这一类 ⇒ **恒不计失败**。
也就是说 **R3 的方向语义天然把"没建库"读成"没漂移"**——这不是用法错误，是判据本身的形状缺陷，
和 §7.27 同族（"取不到数"被读成"没有退步"），只是这次在另一个工具里。

修法（`stepby-axum/scripts/seed_diff.py`）：

| 改动 | 内容 |
|---|---|
| `seed_db_verdict()` | 比对**之前**先证明"种子库真的建起来了"：表数下限 `MIN_SEED_TABLES=40`、三张哨兵表 `sys_menu/sys_user/sys_config` 必须**存在且非空**；不合格 ⇒ 打 `[FATAL] 种子库不合格：<原因> ⇒ 本次对账**不作数**` 并 **EXIT=2**（UNRUN，不是 1——这不是"种子丢了"，是"校验没跑"） |
| FATAL 文案 | 点名这次的真因（后端正占着 exe ⇒ cargo `failed to remove file`）并给出"退出码必须是 124/被掐，不是 101"这条判据，避免下一个人再把 101 当"跑过了" |
| `--selftest` | 4 条双向：0 表必须拒 / 表数够但缺哨兵必须拒 / **哨兵存在但零行必须拒**（这是"库建了、种子没写"那一半）/ 合格库必须放行（正控）⇒ `SYNTH_OK 种子库发现面 4 条双向`，EXIT=0 |
| 编码 | FATAL 分支首次实跑就撞上 `UnicodeEncodeError` 裸栈（中文 Windows GBK 控制台打 `⇒`）⇒ 加 `sys.stdout/stderr.reconfigure(encoding='utf-8', errors='replace')`，**与 §7.11 给 `run-gates.py` 的修法是同一条**——同一个坑在第三个工具上复发，说明它属于"新写判据脚本必须自带"的默认动作，不该靠记忆 |

链脚本自身也修了：第一版**忽略了第二实例的退出码**（`cargo run` 失败仍继续比），现在改成
"跑已构建好的 exe（不经 cargo，避开文件锁）+ 有界轮询确认 `sys_menu` 行数 >0 + 没写出来就 EXIT=2 不比"。

### 7.29 我自己用错口径，把"量级对账"判成不成立——复算后撤回该结论

写 §7.29 的动机是这条纪律（AGENTS《门禁全景》deep-e2e 行）："基线数字必须与断言调用点总量做量级对账（超出即错）"。
我第一次量的是：

| 量 | 我第一次的数 | 怎么来的 |
|---|---|---|
| round F 判定行 | 1265 | `deep-verdict-diff` 逐条解析（1231 PASS + 34 SKIP + 0 FAIL） |
| "调用点数" | **1243** | `grep -cE "record\(" deep-e2e.mjs` ⇒ **按行计数（一行两处只算一次），且只数这一个函数名** |

于是写下"1265 > 1243 ⇒ 这条判据不成立"。**这个结论是错的**，错在口径，不是错在判据：

* 纪律里写明的口径是 `grep -o 'record(\|recordSkip(\|recordSoft(' deep-e2e.mjs | wc -l`
  （RUN-RECIPE §3.57.6 ③ 明文给了这条命令），按**出现次数**数、**含三个记录函数**；
* 我用的 `grep -c 'record('` 是**按行**数（一行两处只算一次），又漏掉 `recordSkip(`（34 条 SKIP 全靠它）
  与 `recordSoft(`；
* 用回文档口径实测：`grep -o ... | wc -l` = **1496**（b79 早期记的是 1448，本批 M88/M33 之后涨到 1496，
  这条计数由命令现打、不抄文档），**1265 ≤ 1496 ⇒ 判据成立，round F 没有违例**。

所以 §7.29 原先那句"这条量级对账本身不成立"**撤回**。保留两点仍然成立的结论：

1. **循环驱动让上界变松，不是让它无效**：按"该行向上 40 行内是否有 `for(` / `.forEach(` / `.map(` /
   `while(` 且缩进更深"粗数，`record(` 行里有 **99 处**在循环体内 ⇒ "总数 ≤ 出现次数"是**必要条件而非充分条件**，
   违反它一定有问题，满足它不证明没问题。这正是原文写"超出即错"（判红方向）而不是"相等即对"的原因。
2. **它必须与两条 sound 的对账并用**，本批都已实测：**轮内自洽**
   `PASS + FAIL + SKIP === 逐条判定行数`（1265 = 1231 + 34 + 0）+ 逐模块求和 == 汇总行；
   **轮间对账**同产物两轮跑 `deep-verdict-diff` 取逐条 verdict 差集（§7.23）。

**这一节为什么留在台账里而不是删掉**：它是我本批第二次"用错口径去评审判据"
（第一次是 §7.25.1 之前把 `--gate` 的窗口口径想错、写下"每轮收口必须重生成登记表"，
复看实测后订正）。两次都是同一形状——**先按记忆里的定义算，再拿算出的数去判原定义**。
纪律应当是：**引用判据时先把它自己的定义原文/命令抄过来执行**，不按同名直觉重算。

## 8. 门禁与跑批复核

已收口（本批实测，全部在 **D 盘新鲜服务 + 本仓产物** 上跑，服务身份见 §1）：

| 门禁 | 实测 | 结论 |
|---|---|---|
| 前端单测 vitest（全 src） | `Test Files 100 passed (100) / Tests 1253 passed (1253)`，16.78s | 绿（含本批新增 `formValidate.guard.test.ts` 7 例） |
| 前端 eslint（`eslint .`） | 0 error / 0 warning | 绿 |
| 前端 typecheck（`vue-tsc --noEmit`） | 无输出 | 绿 |
| 后端 lib + integration（`cargo test -j 4 --lib`） | **终程值 1554 passed / 0 failed / 1 ignored**（`--list` 1555；`integration_tests::` 子集 305，由 `--list` 按模块名前缀数出），见本节末尾 `run-gates.py` 全量那行。本行原记的 1550（b77 为 1544）是**批内中途值**，随后 §7.21 的 dataScope 三档锁与 b79 后续用例把它推到 1554——两个数都真实，差别在采集时点，**以终程那行为准** | 绿 |
| 后端 clippy（`--all-targets -D warnings`） | 首轮 2 处 `field_reassign_with_default`（本批 R-31 单测自己写的）⇒ 改结构体更新语法后复跑 0 error | 绿 |
| 后端文档门禁（`RUSTDOCFLAGS=-D warnings cargo doc`） | `Finished` + 生成 index.html，0 警告 | 绿 |
| 断言棘轮 `e2e_assertion_scan.py` | `--selftest` SYNTH_OK（六类双向）+ 五目标 **合计 0 处** | 绿（与基线 0 一致；修具过程中曾报 10 处，见 §7.5） |
| Markdown 表格守卫 | 本批 4 份文档（AGENTS / RUN-RECIPE / deploy/README / b79 台账）列数一致、无字面竖线 | 绿 |
| `deep-e2e` 全量单轮（87 模块） | **✅1161 / ❌0 / SKIP 35 / 工具自曝 0 / EXIT=0**，2615.7s（b78 为 86 模块 1085✅/37 SKIP/2737.6s）；失败请求逐条为负路径（`/unlockscreen` 401、`totp/verify` 400、`msg/channel/test` 400、`flow/definition` PUT 400、`http-debug/execute` 400 SSRF）；后端窗口 WARN 2 条均设计内 | 绿；SKIP 35 < 基线 37 ⇒ 棘轮打印"低于基线，请收紧"，收口前用 `--update-skip-baseline` 复跑一轮写入 |
| `deep-e2e` M87 单模块（§7.16 新判据落地后） | **85✅ / ❌0 / SKIP 0 / 工具自曝 0 / EXIT=0**，138.3s（此前同模块 77✅ ⇒ 恰为新增的 8 条批量强退判据）。逐条凭证：`codes=[403,404] msgs=[会话不存在或已过期 \| 不允许强退超级管理员会话]`、`撤销前 /getInfo=200 … 撤销后=401 msg=会话已注销，请重新登录`、`admin /getInfo=200`（幸存不连坐）、`在线列表仍在=false（列表条数=2）`、`空列表 HTTP=400 msg=请选择要强退的会话` | 绿。这 8 条把"改前两套件对 `batchLogout` 零断言"的接口变成**契约级**判据：码值逐条对账、撤销前后配对、成功/失败计数都不允许含糊 |
| `main.mjs` 六段全量（同一服务、同一产物） | `1-24`=186 / `25-48`=222 / `49-72`=**340** / `73-96`=223 / `97-120`=139 / `121-144`=150 ⇒ **合计 1260 ✅ / ❌0 / SKIP 8**，六段 EXIT 全 0；每段都打 `注册表自检 … 144 项，编号 1..144`。**收口复跑（§7.10 租户修复后的产物 `index-BAE7_ZfO.js` + pid 25864，08:40:05→09:12:35 = 32.5min）逐段同数**：186/222/340/223/139/150 ⇒ 1260 ✅ / ❌0 / SKIP 8（1+0+0+1+4+2），六段 EXIT 全 0；打出产物指纹的是**功能 37 的 U3 那行**（`找到 30000 in index-BAE7_ZfO.js`，全份日志只出现过这一个 bundle 名；文件实体同时存在于 `stepby-vue/dist/static/js/` 与 `stepby-axum/frontend-dist/static/js/`，curl 首页引用的也是它）⇒ 本轮确证测的是当前产物。**订正**：这里原先记成“F135 那行”，回日志核对 F135 打的是 `/metrics` 的 bytes / uptime / DB 池，与产物名无关——又一处“文档转述日志却没回查原件” | 绿。与 b78 的 1257 差 3 条，**全部落在 49-72 段（337→340）**。**订正（收口后归因完成）**：这里原先写"`main.mjs` 本批一行未改 ⇒ 差异来自数据面"是**未经实测的因果推断**，已按功能级对账替换——49-72 段 b78 与 b79 逐功能 PASS 计数为 **336 → 339**，唯一差异功能 **53（26 → 29）**，多出的三条判据是 `列表请求带 excludeSource=vital`、`返回行无性能采样`、`默认不含性能采样（开关关）`；它们由前端提交 `1a88fbe`（2026-10-20 00:13:58）加入，而 `_main_b78_49-72.log` 产出于 2026-10-19 20:04，`grep -c "excludeSource"` = **0** ⇒ **差异在测试代码，不在数据面**。所以"三轮取到同一个 340"也不是"数据态位移一档"的证据，而是"同一份测试代码 ⇒ 同一个数字"这一恒等式；我把恒等式当成了证据，属 §7.29 那类"引用判据时按同名直觉重算"的镜像错误（这次是**给差集安了一个没测过的原因**）。教训：轮间条数差必须落到"哪个功能、哪几条、哪次提交"才可定性，且**跨文件来源要一起查**——只看 `main.mjs` 一个文件的 git 历史确实"一行未改"，但同批前端提交改了同一功能段的判据，单文件视野会把真因洗成"数据面"。`main.mjs` 该段一行未改这句本身成立，只是它推不出结论。本轮后端窗口 WARN 逐条仍为设计内负路径：权限拒绝（GET/POST/PUT 若干）、`拒绝上传危险扩展名 ext=exe`、`JSON 请求体解析失败`（负路径用例故意发畸形 body）、`id_token_hint 验签失败` ×2（SSO 登出负路径）；收尾 `e2e 残留自清理完成：82 行`、上传残留 0 新增 |
| `a11y-full.mjs` 全站 | **56 路由 / PASS=560 / FAIL=0 / RECORDS=560 / EXIT=0**（09:13:33→09:18:08，与 b71、b78 同数 ⇒ 清单零漂移）。**round F 之后复跑同数**（14:36:04→14:40:22，4m18s，EXIT=0），并加做一次**逐路由求和 ↔ 汇总行**双向对账：56 条逐路由行的 `PASS` 求和 = **560** = `总计：PASS=560 FAIL=0 RECORDS=560`（第一次手算得 1120 是把 `总计` 那行也加进去了 ⇒ **同一份日志里"汇总行"与"逐条目行"同形，聚合前必须剔除**，否则量级对账自己会造一个恰好翻倍的可疑数） | 绿 |
| `collect-warnings.mjs --gate`（`INTERACT=1`，56 路由） | **有信号路由 0/56**；交互覆盖：只读点击 68 次、新增 21 页(开框 19)、行内编辑/查看 18 页(开框 18)、导出 12 页(物证 12)；**守卫误弹 0 次 / 0 页**、收尾残留浮层 0 个 ⇒ `[gate] INTERACT 棘轮通过`，EXIT=0（09:18:08→09:24:19）；**round F 之后复跑逐项同数**（14:40:22→14:46:32，EXIT=0：路由数 56/56、有信号 0/0、误弹 0/0、误弹页 0/0、残留浮层 0/0 五条全 ✅，交互计数 68 / 21(19) / 18(18) / 12(12) 一字未变）。配方第一条的 `--selftest` 实测 `SYNTH_OK INTERACT 棘轮比较式 6 条双向`，EXIT=0 | 绿。这是 R-28 的**读路径实证**：五条判据逐条与基线比过（路由数 56/56 不得低于，其余四项不得高于），且比较式与收紧入口同源（§7.14），不是"文件存在就算跑过" |
| `action-inventory.mjs --gate` | `完成：404 个动作 / 覆盖 404（100.0%）` ⇒ `✅ 覆盖率棘轮通过：100.0% ≥ 基线 100.0%（容差 1pp）`，EXIT=0（09:24:19→09:27:02）；**round F 之后复跑**（14:46:32→14:49:16，EXIT=0）：`404 个动作 / 覆盖 404（100.0%）` 且新增一行 **`✅ 逐页明细与基线完全一致`** ⇒ 上一轮那句"基线没有逐页明细（旧格式）"已经变成**真比对**（N-10 的归因前提由此落地，不再只是写了没跑）；新加的逐页对账段落如实报出 **`ℹ 现存基线没有逐页明细（旧格式）——本轮起由 --update-baseline 写入 perRoute`** ⇒ N-10 的归因前提本轮补齐（下一轮 `--gate` 会直接打逐页增减） | 绿。基线刷新见上表随后的 `--update-baseline` 复跑 |
| `deep-e2e --plan` | `模块总数 87` + 六段 `1-15 / … / 76-87` | 分片边界已随 M87 自动扩到 87（旧文档手抄的是 76-86） |
| `main.mjs` 六段全量**第三轮**（round F 之后，同一服务同一产物） | 逐段：`1-24`=**186**（SKIP 1）/ `25-48`=**222**（SKIP 0）/ `49-72`=**340**（SKIP 0）/ `73-96`=**223**（SKIP 1）/ `97-120`=**139**（SKIP 4）/ `121-144`=**150**（SKIP 2）⇒ **合计 1260 ✅ / ❌0 / SKIP 8**，六段 EXIT 全 0（13:56:34 → 14:29:00，32.4min）。每段都打 `注册表自检 … 144 项，编号 1..144`。**测的是这棵树已双向核对**：`curl /index.html` 与 `stepby-axum/frontend-dist/static/js/` 都是 `index-BAE7_ZfO.js`，8080 监听进程 pid **11892** 的 `Path` = `D:\Projects\stepby\stepby-axum\target\debug\stepby-axum.exe` | 绿。与 §8 前两轮**逐段同数**（186/222/340/223/139/150）⇒ 三轮之间零漂移。捕获面：`未分类 console error 0 条` × 六段、`unhandled pageerror errs=0`、后端 **ERROR 0 条**，异常 WARN 共 **22 条 / 6 型**逐条为设计内负路径（`middleware::permission` 权限拒绝与"令牌不得管理令牌本身" ×10、`handler::common_handler` **文件预览/下载越权被拒** ×2、`common::upload` 危险扩展名 ext=exe ×1、`common::extract` 畸形 JSON body ×1、`service::sso_service` id_token_hint 验签失败 ×2、`service::auth_service` 租户闸门拒绝登录 ×2）；后两段窗口内 **0 条** ERROR/WARN。`部分失败响应` 通道零命中；上传残留逐段自清理（0/3/0/1/1/0 个） |
| `deep-e2e` 权威轮 r1（`--update-skip-baseline`） | **87 模块 / ✅1185 / ❌0 / SKIP 34 / 工具自曝 0 / EXIT=0**，2697.3s（09:33:30→10:18:29）；`SKIP 棘轮基线已更新为 34`（原 35 ⇒ 这是**收紧**，且经 `skipRatchet` 先比后写）；收尾 `e2e 残留自清理完成：197 行`；失败请求 18 条逐条为设计内负路径，后端窗口 WARN 2 条（权限拒绝、短信渠道配置无效）均设计内 | 绿。判定行数与本轮内更早两批（`1175 PASS + 35 SKIP = 1210` 条判定行）**逐条可对账**：§7.13 把 M25 那条骨架屏软断言换成"在途必见 \+ 放行必消失"两条 ⇒ `+2 PASS / -1 SKIP`；§7.16 给 M87 批量强退加 8 条 ⇒ `+8 PASS`。合计 `+10 PASS / -1 SKIP` ⇒ `1185 / 34 = 1219` 条，与实际完全相符（无一条判定行的出现或消失是说不清的） |
| `deep-e2e` round E（88 模块全量，M88 已入注册表） | **88 模块 / ✅1229 / ❌2 / SKIP 34 / 工具自曝 0**，2722.3s，**EXIT=1**（收尾 12:54:33，按耗时倒推起于 12:08:51）。两条红都在 M87 菜单页 toolbar：`可见行 8→8（期望增加）` 与 `二次点击后可见行=244（期望回到 8）`；同轮部门页 toolbar（10 行）与菜单页**行内**展开（8→9）全绿，`不发列表请求` 也绿 ⇒ 定性为"固定 sleep 遇上 244 行整表重建"的时序耦合判据，**不是产品缺陷**（§7.23）。其余复核：失败请求 18 条逐条设计内负路径；后端窗口 WARN 4 条（权限拒绝 ×2、短信渠道配置无效、WebHook 重试未成功）均设计内；`部分失败响应 0`；被吞异常 0；收尾清理 136 行，**逐条非零首次可见**：`depts=2, roles=1, posts=1, flow_def=2, webhook_e2e=2, report_e2e=2, dataset_e2e=1, shared_kv_expired=119, rolemenu_role2_residue=3, report_sub_e2e=2, job_softdel_e2e=1`（后两条是本轮新增谓词，第一次跑就删到了行 ⇒ 谓词不是虚设） | 判红是对的，红的原因在判据自己。修完判据（轮询到落定）后单模块复跑 `模块 87 结束：✅ 85 / ❌ 0`，EXIT=0，135.2s，后端窗口 ERROR/WARN 0 条 |
| `deep-e2e` round F（权威轮，含 M88 + 新 M33 + `navs` 采集 + M87 落定判据） | **88 模块 / ✅1231 / ❌0 / SKIP 34 / 工具自曝 0 / EXIT=0**，2748.1s（13:45:21 收尾，按耗时倒推起于 12:59:33）。SKIP 分桶 `业务跳过 34 / 工具自曝 0`；SKIP 最多 M43/M45/M53/M67 各 3。收尾 `e2e 残留自清理` 逐条非零照旧打印。**与 r1（87 模块 1185）的差额可逐条对账**：M88 一整模块 `+46`、M33 文案改写 `±0`、M87 toolbar 四条从"采样一次"改成"轮询到落定"后由 E 的 2 红转绿（`+2`），1185 + 46 = 1231 且 E→F 的 `+2` 恰好补回 E 那两条红 ⇒ 无一条判定行的出现或消失说不清 | 绿。这一轮的数据集同时是 `endpcov` 与 `storm` 两条判据的**唯一合法输入**（带 `full=true` 与窗口） |
| `deep-verdict-diff.mjs` 两轮逐条对账（E ↔ F，同产物同服务） | `A: 逐条 1265（PASS 1229 / SKIP 34 / FAIL 2）`、`B: 逐条 1265（PASS 1231 / SKIP 34 / FAIL 0）`；**结论翻转恰好 2 条，就是 §7.23 那两条 M87 toolbar 判据**（`❌ FAIL / ✅ PASS`），另有 2 条"只在单轮出现"是 M33 那一行**改了判据文案**（`ARIA: 关键交互元素标签` → `…可访问名挂在可交互节点上`），属预期。**除这三处之外 1261 条逐条同 verdict**，`VD_EXIT=1`（有翻转即非零，不静默放行） | 这条对账是 §7.23 定性的**独立证据**：如果 M87 那两条红是产品缺陷，改判据之后不可能在同一份数据上转绿；反之如果是竞态，翻转必须**只**出现在这两条上——实测正是"只"。（同工具在 b79 更早两轮的输出见 §7.13：1210 条里唯一翻转的是骨架屏软断言） |
| `request-storm.mjs`（新增） | `--selftest` ⇒ `SYNTH_OK 出站请求风暴棘轮 13 组双向 … 口径 density-per-nav`，EXIT=0；四组变异（摘 `noNavs` 闸 / 去掉分母 `max(1,…)` / 去掉 `metric` 闸 / 比较式退回总次数）分别打红，另加"登记通道 `acceptedNewKeys` 被写死成 `[]`"⇒ ⑬ 三条红；拿 round D、E 的旧格式数据集跑本体 ⇒ `[FATAL] 数据集没有 windowStart/windowEnd（旧格式…）`，**EXIT=2**；M87 单模块实跑证明分母可采（`navs=65`、`listTop ×36` ⇒ 0.55/导航）。**round F 基线已生成并 `--gate` 复核**：`端点键 226 类 / 总请求 6550 次`，Top1 `listTop` 875 次 ⇒ **0.53/导航**（最密动作 0.83 @ M20），`✅ 无出网密度退步（基线 226 键 → 本轮 226 键 / 总 6550 次）`，`STORM_GATE_EXIT=0`，窗口逐字对账 `04:59:30 .. 05:45:20` | 绿。判的是**每导航均值**（本轮分母 1638 次导航），与"这轮跑了多久/几页"解耦 ⇒ 机器快慢不改变结论（§7.22） |
| `capture-kit-selftest.mjs` | `SYNTH_OK 捕获工具自检：部分失败判据 12 条双向（4 必抓 / 8 必不抓）+ hub 采集侧 5 条（导航只算 main frame 的 http(s)、数字归一、beginAction 换桶、快照条数、降序）`，EXIT=0（条数全部由脚本自己派生打印，不写进文案） | 绿 |
| `endpoint-coverage.mjs`（§7.17 交付物的收口） | `--selftest` ⇒ `SYNTH_OK 写端点触达判据 40 条双向`（既有 18 + 基线可比性 9 + 集合式棘轮 3 + 未触达登记表对账 10），EXIT=0；正控打印 `合成 121 条 / 真仓解析到 197 条写路由`。**两源基线已由 round F 生成**：`sources=oper_log+reqstats`、窗口 `04:59:30 .. 05:45:20`、未触达 **136**、`migratedFrom` 保留单源旧值 161；`--gate --operlog` ⇒ `[endpcov] 未触达登记：136/136 条已签名（kind=todo 欠账 18 条；登记可退役 0 条）`，`GATE_EXIT=0` | 绿。**修掉两处"从未成功/静默放行"**：`re.entries` → `text.matchAll`（§7.19）；**旧一源基线喂给新两源判据时 `--gate` 静默通过**（实测 `GATE_OLD_EXIT=2` 于 `assertComparableBaseline` 上线前是绿的）⇒ 现在缺 `sources`/`window` 一律拒绝比对，迁移走 `--migrate-baseline`（`GATE_NEW_EXIT=0`）。理由登记表见 §7.25 |
| `test-data-audit.mjs`（新增 ⑧） | `--selftest` ⇒ `SYNTH_OK 测试数据态审计 97 条双向（盲区/覆盖/终态/缺表与发现面响亮失败）`，EXIT=0；变异证伪 27 条全部被抓；本体首跑（在 round C 还在写库时）报出 7 条发现：3 个命名族盲区（`sys_scim_group.display_name` ×2、`sys_report_sub.sub_name` ×1）、2 条软删残留（`sys_post=1`、`sys_menu=6`）、2 条查询失败（臆测列名 `sys_oper_log.create_time` / `sys_logininfor.check_time`） | 定性见 §7.18 那张表：SCIM/订阅是**真残留**（已补 `RESIDUE_STEPS`），`sys_menu=6` 是判据过宽（`m20261007_000011` 故意软删的假入口 ⇒ 已收窄为"软删且命中命名信号"），两处列名已按真实 schema 改正，`sys_post=1` 是 M24 在途数据（round C 收尾清理已带走）。**停库复测已做：六段 + a11y + INTERACT + action-inventory 全部停止后（14:51 实测）`TDA_EXIT=0`、`✅ 测试数据态审计：全部判据为 0`，时序提示同时自证前置成立（`最近 oper_log 写入 06:44:45 UTC，距今 7 分钟` > 阈值 2 分钟）⇒ 本轮跑批没把库留脏；§7.24 那道时序闸在 round F 写库期间已实测拒绝（`LIVE_EXIT=2`），拒绝与放行两侧都有凭证 |
| `run-gates.py --only=synth`（六把自检） | `actsynth` / `verdictsynth` / `skiprsynth` / `endpcovsynth` / `testdatasynth` / `viewsynth` ⇒ **PASS 6 / FAIL 0 / UNRUN 0**（2s） | 绿 |
| `run-gates.py` **全量 33 把（终程复跑）** | **两次全绿**：`PASS 33 / FAIL 0 / UNRUN 0`（第一次 350s，修完后终程复跑 232s 再确认），逐把退出码实测 `EXIT=0` 33 条。修红过程见 §7.27：第一轮是 `PASS 31 / FAIL 2` 加 **clippy 被洗成 PASS**（rc=101），修完分类器与两处代码后 33 把全绿 | 绿。关键计数（同一次电池日志逐条取）：`fmt` 1.9s、`clippy` 26.6s、`libtest` **1554 passed / 1 ignored**（`--list` 1555；`integration_tests::` 子集 **305**）、`migtest` 12、`vitest` **100 文件 / 1253 例**、`vuetsc` 无错、`eslint` 0 error 0 warning、`tenant`（`--full --gate`）PASS、`dbstate` / `viewreach` / `testdata` / `endpcov` / `storm` 全 PASS |
| `cargo doc`（rustdoc 门禁） | `RUSTDOCFLAGS="-D warnings" cargo doc --no-deps --document-private-items` ⇒ **EXIT=0，0 警告**（`ensure_data_scope` 改 let-chain 之后再跑一次，确认没引入 intra-doc 问题） | 绿 |
| **钩子改写后的复验**（pre-commit 的 `eslint --fix` + `prettier --write` 动过 31 个已暂存文件） | 同一棵提交后的树：`run-gates.py` 全量 **PASS 33 / FAIL 0 / UNRUN 0（206s）**；六把判据自检逐个 `SYNTH_OK`（40 条 / 13 组 / 97 条 / 5 类 + 3 反证 / capture-kit / SKIP 棘轮）；抽跑改写最多的两个模块 `--feature=87-88` ⇒ **模块 87 ✅85、模块 88 ✅46，合计 ✅131 / ❌0 / SKIP 0 / 工具自曝 0 / EXIT=0**，159.2s，失败请求 1 条（设计内 SSRF 负路径） | 绿。**为什么这条必须单独记**：钩子改的是"我用来验证的那份代码"，测试凭证属于改写**之前**的那份——只重跑快检（自检、单测）不足以证明两条最重的浏览器套件还活着，所以补一次真跑到模块级；两模块条数与改写前完全相同（85 / 46）⇒ 改写是排版级，没有触碰判据 |
| `seed_diff.py`（种子漂移，在 axum 仓内） | 第一跑是**假绿**（§7.28：第二实例 rc=101、种子库 0 字节 ⇒ 公共表 0 张 ⇒ 漂移恒 0 ⇒ EXIT=0）。改用"跑已构建的 exe + 有界轮询确认 `sys_menu` 有行"重建后实测：`公共表 66 张（比对）、仅运行库 空、仅种子库 空`，结论行 `漂移 0（豁免 85、PENDING 0、运行库独有 196756 行）`、`PASS：种子零漂移`，**EXIT=0**；新增前置闸的 `--selftest` ⇒ `SYNTH_OK 种子库发现面 4 条双向` | 绿，且这次"绿"是有前提的：先证明种子库非空，再谈零漂移 |
| 悬挂提交（**批内两趟**） | **提交前**：三仓 `git fsck --no-reflogs --unreachable` 计得 unreachable **0**（root `0e0e570` / axum `f8b3428` / vue `1a88fbe`）。**提交后**：root `008ac9c` = **0**、axum `cd37b17` = **0**、**vue `3802c90` = 34 个不可达对象**（其中 **commit 恰好 2 个**：`2b636a8 WIP on main`、`1f68c0b index on main`，其余 32 是这两个快照的 tree/blob） | 无未合并工作、无需合并处理。那 2 个 commit 是 **pre-commit 钩子（lint-staged）自己打的暂存备份**，`--is-ancestor` 判**不是 HEAD 祖先**；定性方法不是"看着像备份"，而是**把两个快照与 HEAD 做 `diff --numstat` 后逐文件读**——差异面全部落在钩子改写的 20 个文件上（`residue-cleanup.mjs` 281 行这类"整行重排"是 prettier 换行，不是内容删除），且钩子跑完后**同一棵树再过一遍全部门禁**（33 把全绿 + 六把判据自检逐条 SYNTH_OK + 抽 M87/M88 两模块真跑），所以"备份里没有 HEAD 缺失的工作"是有凭证的，不是推断。**收口探针复核已做，并当场证伪了旧口径**：在 Temp 造一个"被 `reset --hard` 甩掉一个 commit"的对照仓库，同一套命令下 `--dangling` 报 **0** 而 `--no-reflogs --unreachable` 报 **1**（`unreachable commit 0bba0ab0…`）⇒ `--dangling` 把 reflog 也当可达根，amend/reset 残留会被它洗成"干净"。本行原先那句"三仓 `git fsck --dangling` 均无输出"属**假零形态**（结论恰好没错、证据是空的），现已换成硬化口径 + 合成对照双向；**b79 追加一条同类"零值不可信"**：批内那次报 0 是真的，但**提交后必须再数一次**——钩子产生的对象只在提交后才出现，拿提交前的 0 当终态凭证就是另一个假零 |

待收口清单（本批全部跑完并逐项回填实测值；每一项都写"实测"而不是"应该"，未做的绝不写成已完成）：

- [x] `main.mjs` 六段全量复跑（当前产物 `index-BAE7_ZfO.js` + 后端 pid 25864，§7.10 修复之后）⇒ **1260 ✅ / ❌0 / SKIP 8，六段 EXIT=0**，已回填上表
- [x] `a11y-full.mjs` 全站 + `collect-warnings.mjs --gate`（`INTERACT=1`）⇒ **560/0/EXIT=0** 与 **有信号 0/56、五项判据逐条 ✅**，已回填上表；按 §3.61，配方第一条先跑 `collect-warnings --selftest`（`SYNTH_OK 6 条双向`）
- [x] `action-inventory.mjs --gate` ⇒ **404/404（100.0%）棘轮通过**，并确认逐页明细缺失提示生效（N-10 前提已补）
- [x] `deep-e2e` 全量**两轮**：r1 **1185✅ / ❌0 / SKIP 34 / 2697.3s**（87 模块，SKIP 基线由 35 收紧到 34）；round E（88 模块，❌2，判据自身时序耦合）与 round F（**1231✅ / ❌0 / SKIP 34 / 2748.1s**）是 M88 入注册表之后的两轮；`deep-verdict-diff.mjs` 已喂 **E ↔ F** 两份全量日志逐条对账 ⇒ 1265 条里翻转**只有**那两条 M87 toolbar 判据（§7.13 的收口证据已在表内回填）。**r1 ↔ F 未做**：r1 是 87 模块（M88 尚未注册），差集里必然混入"整模块新增"，那不是确定性对账而是记账
- [x] `main.mjs` 六段全量**第三轮**（当前产物 `index-BAE7_ZfO.js` + pid 11892，13:56:34 → 14:29:00）⇒ **1260 ✅ / ❌0 / SKIP 8，六段 EXIT=0**，与 §8 前两轮逐段同数，已回填上表。登记表面不受这一轮影响：`--operlog` 的窗口取的是**数据集自证的 round F 窗口**，主套件的写落在窗口之外 ⇒ 这里没有"每轮重生成"的必要（原先我把它写成必须重生成，是**没回查窗口口径**就转述因果，已订正）。真正需要重生成的时机只有一个：**换了一轮新的 deep-e2e 全量轮**（窗口与触达集合同时变）
- [x] `run-gates.py` 全量三态汇总（浏览器套件停止后跑）⇒ **PASS 33 / FAIL 0 / UNRUN 0（350s）**，已回填上表；过程中抓出并修掉**汇总器把 rc=101 洗成 PASS** 的判据缺陷（§7.27）
- [x] `seed_diff.py` ⇒ 第一次是**假绿**（空种子库比出零漂移），已给它补"先证明种子库建起来了"的前置闸 + 4 条双向自检，重建后实测 **漂移 0 / 豁免 85 / PENDING 0**（§7.28）；`db_state_audit.py` 在电池里 PASS（CRIT 0）
- [x] 跑批后**数据态巡检** ⇒ 已从一次性手抄探针升级为入库门禁 `tests/e2e/test-data-audit.mjs`（§7.18）：清理盲区与 `RESIDUE_STEPS` 逐族对账 \+ 四类数据终态；`--selftest` **97 条双向**、27 条变异全被抓，已接 `run-gates.py` 的 `testdatasynth` / `testdata`。**时序前置已做成机器闸**（§7.24，round F 写库期间实测 `LIVE_EXIT=2`）；**停库复测已做**（14:51，四套浏览器套件全停）：`TDA_EXIT=0`、`✅ 全部判据为 0`，时序提示自证前置成立（最近写入距今 7 分钟 > 阈值 2 分钟）
- [x] `endpoint-coverage.mjs --update-baseline`：单源基线曾为 `未触达 161 / 197`；收口抓出两处自欺（`re.entries` 从未成功解析、单源把主套件天天打的端点报成盲区，见 §7.19），已补正控 + 服务端 `sys_oper_log` 第二源与 `sources` 源集合对账。**两源基线已由 round F 生成（未触达 136）并 `--gate` 绿**；逐条定性已从台账文字升级为**登记表判据** `endpoint-coverage-reasons.json`（136/136 签名，`todo` 欠账 18 条 ⇒ §10 N-15 收口，欠账本身转 §10 N-22）

## 9. 本批改了哪些文件

### 9.1 `stepby-vue`（前端）

| 文件 | 改了什么 | 为什么 |
|---|---|---|
| `src/components/Editor/index.vue` | Quill 由 `v-model:content` 改单向 `:content` + `@text-change`，并新增"用户真实操作才回写"的 `userArmed` 闸门 | R-32b 产品缺陷：初始化规范化写入被 Quill 报成 `source='user'` ⇒ 打开即脏 |
| `src/utils/formValidate.ts`（新增） | `validateForm(ref) → Promise<boolean>`，EP 校验的单一入口 | P1：拒绝逸出成 unhandledrejection |
| `src/utils/formValidate.guard.test.ts`（新增） | 形状锁 7 例（全 src 扫描 + 四段合成违规 + 五类合法写法 + "拒绝确实逸出"活体对照） | 锁住 P1 这一类，防新功能再长出来 |
| `src/views/system/flow/index.vue`、`src/views/system/tenant/index.vue`、`src/views/system/tenant/nav/index.vue`、`src/views/system/tenant/TenantDomainPanel.vue`、`src/views/tool/gen/createTable.vue` | 五处 `await ref.value?.validate()` → `if (!(await validateForm(ref.value))) return` | 同上（含一处已用 try/catch 的，一并收敛到同一形状） |
| `src/views/tool/http-debugger/index.vue` | catch 分支取 `error.response.data.msg` 作内联危险提示；补 `AxiosError` 类型导入 | P2：内联区曾显示 `Request failed with status code 400` |
| `src/types/api/system/notice.ts` | `isRead` 注释订正为"服务端逐行下发" | P3 后该字段来源变了，注释必须跟着改（旧注释写的是"后端契约不含此列"） |
| `tests/e2e/test-data-audit.mjs`（**新增**） | 测试数据态审计：清理盲区（谓词取 `RESIDUE_STEPS` 原文做集合式覆盖判定）\+ 四类数据终态 \+ 候选面自动发现与体量下限 \+ 扫描失败/截断算发现；`--selftest` 79 条双向（含 13 条夹具实弹核对），27 条变异证伪全部被抓 | §7.18：一次性 python 探针的谓词清单是手抄的，手抄必漂；这条把"跑批把库弄脏了没有"变成可失败门禁 |
| `tests/e2e/residue-cleanup.mjs` | `steps` 提升为模块级导出的 `RESIDUE_STEPS`；新增 SCIM 组（成员/绑定两张子表先清）与 `report_sub_e2e` 两族清理；**M88 轮**再补 `job_softdel_e2e`（产品侧任务删除是软删）并把 `notice` / `notice_read` 的两对同名条目各合并成一条 OR 语句 ⇒ **57 条 / 唯一名 57 个**；`cleanupE2eResidue` 追加逐条非零计数打印 | 审计判据必须与清理动作**共用一份事实源**；两族是审计首跑抓到的真残留（SCIM 15 行全部 `del_flag='2'`、订阅 1 行），修法见 §7.18 那张定性表。同名条目合并的理由不是美观：`RESIDUE_STEPS` 一旦有重名，任何按 name 建索引的下游（报告/对账）都会**静默吞掉一条**。逐条计数是对 §10 N-18 那条归因成本的了结 |
| `tests/e2e/endpoint-coverage.mjs` | `re.entries` → `text.matchAll`（修一处"从未成功解析过任何路由"的实现）；新增服务端触达第二源 `serverTouchedFromRows` / `serverTouchedFromOperLog` \+ `--operlog --since --until` \+ 基线 `sources` 字段；自检 9 → 14 条（补"期望成功"的正控与并集双向） | §7.19：只期望抛错的自检放过了恒失败实现；单源把主套件天天打的端点报成盲区（真仓解析 197 条写路由，与本批静态分析互证） |
| `tests/e2e/deep-e2e-skip-baseline.json` | 35 → **34**（由权威轮 r1 的 `--update-skip-baseline` 写入） | 棘轮"只许降"：这次是收紧，且写入前经 `skipRatchet` 比较——§7.14 修的就是这条路径 |
| `tests/e2e/endpoint-coverage-baseline.json`（**新增**） | 首版基线（源集合 `reqstats`，未触达 161 / 197） | 先把"当前判据看见了什么"钉成可差集的事实；两源并集基线随后由本轮重生成并覆盖此数 |
| `tests/e2e/collect-warnings.mjs` | 守卫应答改按 EP 主按钮类名（locale 无关）、`GUARD_TEXTS` 从 locale 解析（缺源即抛）、`--gate`/`--update-baseline` 棘轮、跑批中断判红 | R-32a + R-28 |
| `tests/e2e/collect-warnings-baseline.json`（新增） | 全站 56 路由实测快照（`full: true`） | R-28：基线入库，缺失即红 |
| `tests/e2e/action-inventory.mjs` | 动作名归一化（状态成对词/动态计数/徽章/EP 自动 id）、`--selftest` 12 条双向用例 | R-30a：消灭"已测却记成盲区" |
| `tests/e2e/deep-e2e.mjs` | 新增 M87（18 组动作盲区，按副作用分级）；M1 新增守卫四向用例并改为**自建未读夹具**；`--plan` 从注册表派生分片；`realClick`/`gotoPage`/`treeState`/`armWindowOpen` 等判据工具。**收口追加**：87.19–87.22 四条盲区用例（行内展开/收起双向、TreePanel 整树开关、帮助页路由跳转）+ 共用的 `rowExpandRoundTrip()`（按 tbody DOM 序位锁同一节点，见 §7.8）+ `waitNoOverlay()`/`lastClickBlock`（把"遮罩已消失"变成点击前置条件、把 Playwright 报错原文写进凭证，见 §7.9）+ `visNodes` 三态化（"探针取不到数"与"面板真没有"分成两条判据）。**收口再追加**：25.11 骨架屏由"导航后 500ms 看一眼"的软断言改成 `page.route` 按住 `/system/role/list` **构造加载态**（在途必见 + 放行后必消失两条确定态判据，拦截器 0 命中走工具自曝通道），见 §7.13 | R-30b + R-28 + §7 全部判据订正 + §7.13 竞态耦合根治 |
| `tests/e2e/deep-verdict-diff.mjs`（**新增工具**） | 同产物两轮全量日志的逐条 verdict 差集：总数对账 + 结论翻转 + 单轮缺失 + 同模块重名四类输出；`--selftest` 5 类合成用例双向 + 3 条解析反证 | §7.13；把一次性 bash 沉淀成带自证的可复用判据，已接 `run-gates.py` 的 `verdictsynth` |
| `tests/e2e/e2e/run/runner.mjs` | `--update-skip-baseline` 改**先比后写**（退步则拒绝落盘、退出码 1）；比较式抽成导出的纯函数 `skipRatchet(baseline, now)`，`--gate` 语义与收紧入口同源；`baseline === null ⇒ 判红`那一支明确留在调用侧并加禁止性注释 | §7.14 |
| `tests/e2e/action-inventory.mjs` | 新增 `ratchetRegressions(base, cur)` 单一比较式（含**非数值 fail-closed**守卫），`--gate` 与 `--update-baseline` 都走它，退步时基线**未改动**；`runSelftest()` 追加棘轮比较式 5 条双向（下降超容差必报 / 容差内不得报 / 路由减少必报 / 上升不得报 / 取不到数不得放行）⇒ 输出改为 `SYNTH_OK … + 棘轮比较式 5 条双向` | §7.14；第 5 条当场抓出我自己写的 `NaN > tol` 放行漏洞 |
| `tests/e2e/collect-warnings.mjs` | `makeChecks` / `compareChecks` 抽成单一判据表，`--gate` 与 `--update-baseline` 共用；退步轮拒绝回写基线；新增 `--selftest`（6 条双向，纯函数、不启浏览器） | §7.14；首跑 2/6 红是**夹具把基线字段名照抄成本轮字段名**（`guardPopups` ↔ `guards`），已按各自形状重写 |
| `tests/e2e/skip-ratchet-selftest.mjs`（**新增**） | `skipRatchet` 的 6 条双向用例（退步 / 持平 / 收紧 / 首建 / 本轮断电 / 基线不可读） | 载体 = `run-gates.py` 的 `skiprsynth`（`collect-warnings --selftest` 因 import 期要凭据不入清单，改挂 INTERACT 配方第一条） |
| `tests/e2e/capture-kit.mjs` | 新增导出纯函数 `detectPartialFailure(method,status,contentType,text)` + `bizPartials`/`bizPartialCount` 通道；**只读写请求的 2xx JSON 体**（保住"成功请求读体拖慢全量"的原约束），`PARTIAL_BODY_MAX=20000` 超限不解析 | §7.15 真缺口②：批量接口"整体 200 + 逐项失败"对 HTTP 层/`body.code` 层/Toast 层全隐形 |
| `tests/e2e/capture-kit-selftest.mjs` | 追加 12 条双向（4 必抓 / 8 必不抓）；变异证伪：删 `WRITE_METHODS` 守卫 ⇒ `SYNTH_FAIL: 读接口不得算部分失败`，还原 ⇒ `SYNTH_OK` | 同上；8 条"必不抓"防的是"几十条噪声里挑一条真信号"（b69 `oper_log` 同形态） |
| `tests/e2e/main.mjs` | 终局聚合新增 `🧩 部分失败响应` 枚举段 + 报告 JSON 字段 `bizPartialTotal`（主套件此前完全不消费 hub 的失败面） | §7.15；两套件同口径：枚举 + 逐条对账，不单独判红 |
| `tests/e2e/deep-e2e.mjs`（87.23 组） | 新增**八条** `batchLogout` 契约判据（自建双账号会话 + 撤销前/后票据对照 + `successCount=1`/`failed=2` 含 404 与 403 逐条码值 + 幸存不连坐 + 列表态一致 + 空列表响亮 400） | §7.16：该接口改前两套件**零断言**（`grep -n batchLogout` 0 命中） |
| `tests/e2e/e2e/run/runner.mjs`（同文件第二处） | `reqstats` 按 `isFullRun` 分流写 `deep-e2e-reqstats.json` / `.incremental.json` 并带 `full` 标记；新增部分失败枚举段 + `deep-e2e-partial-<ts>.json` 全量清单 | §7.15 末：单模块复跑曾把全站动作分布覆盖成 27 行而无人报错 |
| `tests/e2e/RUN-RECIPE.md`（同文件续） | 新增 §3.62（部分失败通道四条约束 + 一条**否定结论**：`body.code` 非 200 那一族经查不是缺口）、§3.63（采集态数据集必须区分全量/分段轮） | 把方法沉淀成配方，避免下批重新发现一遍 |
| `tests/e2e/action-inventory-baseline.json` | `--update-baseline` 重写：新增 `perRoute` 逐页明细（56 页，明细求和 == 聚合 404/404 自洽） | N-10 的归因前提——聚合相等不代表同一份数据 |
| `tests/e2e/endpoint-coverage.mjs`（**新增工具**） | 写端点**触达**覆盖对账：后端路由模板 × 全量轮 `(方法 端点)` 逐段匹配（`{id}`/数字/UUID/长哈希归一、`prod-api` 前缀剥离、段数不同不互替）；`--gate` / `--update-baseline` 先比后写；`--selftest` 9 条双向含 4 类"必须响亮失败" | §7.17：静态 grep 双向犯错（UI 触发无字面量 ⇒ 假报未覆盖；护栏断言里出现路径 ⇒ 假报已覆盖） |
| `tests/e2e/residue-cleanup.mjs` | 新增 `E2E87%` / `E2EM1%` 公告与 `sys_notice_read` 连带清理 | 夹具自造后必须自清（已读记录无对外删除接口） |
| `tests/e2e/RUN-RECIPE.md` | 新增 §3.60（"绿了也不可信"的取证配方，收口时扩到 §3.60.1–**3.60.7**）；§3.60.1 补上"每次按下前重收遮罩"；**§3.60.7 新增**（同产物两轮 verdict 差集 = 竞态耦合判据的检测配方 + route 构造加载态的三条实现纪律）；§3.57.6 追加 b79 三点订正（"现行基线"改指 `AGENTS` + `--plan`、把"差 1 为时间敏感软断言"落实到具体判据、量级对账口径写成可复现命令 = 1448 处）；§3.39 标题的"87 模块"订正为 86（M85/M86 是在 84 上 +2，87 是本批 M87 之后才有的数，不得回填历史行）；删掉 §8.4 a11y 命令里残留的 `PLAYWRIGHT_BROWSERS_PATH` | 把本轮教训写成可复用配方；那条写死目录是 b78 R-23 的第 4 处漏网文档，与 §3 自己的"一律不写"直接矛盾（全仓复扫后其余提及均为反面注释）；§3.39/§3.57.6 两处是"历史行被当成现行值"的同类漂移（N-5） |
| `tests/e2e/deep-e2e.mjs`（**M88，收口第二轮追加**） | 新增模块 88「写端点补漏」六族 46 条判据（部门 PUT/updateSort/DELETE、任务 POST/PUT/DELETE、回调 status+test+retry、数据集/报表/订阅 PUT 启停、角色 dataScope+selectAll/cancelAll、限流 POST/PUT/DELETE、登录日志 unlock 正控+权限反证）。三条内置纪律：`needId()` 前置闸（ID 非有限数字当场自曝，绝不把 `undefined` 拼进 URL）、`waitFor()` 轮询替代固定 sleep（异步落库）、基线值**改前采集**按增量判 | R-33 / §7.20：`--gate` 报出的 58 条未触达不能只记账，一半确实不该触达（逐类理由见那张定性表），可自动化的六族本批补齐 |
| `tests/e2e/RUN-RECIPE.md`（**§3.66，收口第二轮追加**） | "补未触达写端点"的三步配方（量基线 → 单模块验证 → 全量轮后按窗口重生成基线）+ 五条纪律（非破坏探针优先、探针畸形入参不等于产品缺陷、异步落库用轮询、不可达目标两半都判、SSRF 守卫决定了可用目标） | 把 M88 这一轮踩的坑写成配方，下批不必重新发现一遍 |

### 9.2 `stepby-axum`（后端）

| 文件 | 改了什么 | 为什么 |
|---|---|---|
| `src/config/settings.rs` | `[sys_log].frontend_vital_retention_days`（`Option<i64>` + 三态解析 + 非法值 WARN 回落）与单测 | R-31：埋点按 source 分档，默认=现状 |
| `src/repository/sys_frontend_error.rs` | `SourceFilter::{Only,Except}` + `delete_older_than_sources`（返回 `u64`，空集合不执行） | 同上（`DeleteResult` 是 non-exhaustive，不能构造） |
| `src/service/sys_frontend_error_service.rs` | `SOURCE_VITAL` 常量 + `clean_split_vital` | 同上 |
| `src/scheduler/mod.rs` | 保留期清理按配置分派单桶/双桶 | 同上 |
| `src/integration_tests/retention_cleanup.rs` | 4 条真实链路用例（vital 更长/默认单桶/vital 更短/租户隔离） | 可证伪：两方向都能判红 |
| `src/integration_tests/mod.rs` | 测试基线钳制 `frontend_error_retention_days` / `frontend_vital_retention_days = None` | 开关规范⑧（部署态漂移不得污染测试） |
| `src/repository/sys_notice_read.rs` | `find_read_notice_ids_in(user_id, tenant_scope, 本页 ids)` | P3：按页规模收敛，不在热路径拉全量；租户谓词与同屏 `count_unread` **同源**（首版没带，被 `tenant-audit` R1 拦下，见 §7.10） |
| `src/service/sys_notice_service.rs` | `NoticeRowVo`（flatten + `is_read`）+ `get_notice_top_with_read` / `get_notice_page_with_read` / `attach_read_state(rows, user_id, operator_tid)` | P3；`attach_read_state` 收操作者租户，与同屏 `count_unread` 用**同一个** `tenant_scope` 谓词（§7.10） |
| `src/handler/sys_notice_handler.rs` | `list` / `listTop` 改出带 `isRead` 的行；utoipa 响应体同步 | P3 |
| `src/integration_tests/sys_notice.rs` | 4 支新判据（已标记 true / 对照组 false / listTop 每行必为布尔 / 全部已读后翻转） | 锁住 P3，含防"恒真"对照组 |
| `config/config.toml.example` | 补 `frontend_vital_retention_days` 与此前**漏记**的三条 `[sys_log]` 保留期键 | 配置模板必须与 settings 同步（规范⑥） |
| `src/common/data_scope.rs` | 新增 `DATA_SCOPE_VALUES = [1,2,3,4,5]` 与 `is_valid_data_scope()`（单字符 **且** 白名单，两条都要）+ 3 条单测（五档逐个接受 / 十种非法形态逐个拒 / "白名单必须窄于任何可解析整数"反证条） | §7.21：读取侧 `_ =>` 兜底只保证不越权，不保证"显示与行为一致"，且 `'02'` 会让全仓 5 处 `== Some("2")` 静默失配 |
| `src/service/sys_role_service.rs` | `ensure_data_scope()` 挂在**三条**写入路径（`add_role` / `edit_role` / `update_data_scope`），共用同一判据 | 实测改造前 `dataScope="9"` 返回 `200 修改成功` 并落库；只补一条等于另外两条继续漏 |
| `src/integration_tests/sys_role.rs` | 新增 `test_role_data_scope_rejects_unknown_tier`（三路径各 400 + HTTP 码与业务码双判 + 文案非空且不以 `error.` 开头 + 被拒新增不落库 + 合法档正控 + 被拒写入不留痕） | 变异证伪实测：只摘掉 `update_data_scope` 一处守卫 ⇒ 本条红并复现改造前的 `200 修改成功` |
| `locales/zh-CN.yml`、`locales/en-US.yml` | 各加一条 `error.role.data_scope_invalid`（双语键集相等，`locale_files_have_identical_key_sets` 会判） | 拒绝必须给可读原因；en 侧裸标量含 `: ` 会打坏整份 locale（实测 1551 个 `cannot find _rust_i18n_t` 错误的唯一根因），已改无冒号写法并 `yaml.safe_load` 复验 |

### 9.3 根仓（文档 / 门禁）

| 文件 | 改了什么 |
|---|---|
| `AGENTS.md` | 归一规范第 3 条扩为"三侧"（新增"交互确实发生"）+ 新增第 4 条（表单校验单一入口）；分片口径改引用 `--plan`；《测试门禁全景》前言加**第 ③ 条**（定位器禁用具"会被交互改变的属性"、复原期望值取实测基线、成对文案禁链式 `replace`、遮罩竞态的前置条件化）；门禁表里 vitest / 后端 lib / integration / Markdown 守卫 / 视图可达性五处数字按实测刷新，并把"扫描面文件数"改成由脚本自己打印；**收口再改**：《常驻扫描器》由六把扩为**七把**，新增 ⑦ `deep-verdict-diff.mjs`（含其接线载体 `verdictsynth` 与"生效状态必须说清"的口径），⑦ 的说明里把三条解析前提与三种变异证伪写实（§7.13） |
| `scripts/e2e_assertion_scan.py` | 新增 `pw-pseudo-in-dom` 类；`ge-zero` 改按**判定实参 + 赋值来源哨兵**双条件判（修 4 处漏报与 6 处误报）；`--selftest` 扩到六类双向 |
| `scripts/run-gates.py` | 门禁清单去硬编码条数（运行时打印）、新增 `actsynth` 一把；口径注释重写；**收口追加**：`main()` 起手对 stdout/stderr `reconfigure(utf-8, replace)`（中文 GBK 码页下汇总段的 `✘` 会裸栈，§7.11）、新增 `viewsynth` 一把（视图可达性自证此前"写了没接线"，§7.12）、**再追加 `verdictsynth` 一把**（§7.13 新工具的自检）、**`skiprsynth` 一把**（§7.14 SKIP 棘轮比较式自检；`collect-warnings --selftest` 因 import 期要凭据不入清单，改挂 INTERACT 配方第一条），`--only=synth --only=verdict --only=actsynth` 实测 `PASS 4 / FAIL 0`、`LIVE_DB_GATES` 失败时打印"读运行库、与浏览器套件并行不可信"的口径提醒 |
| `scripts/view_reachability_scan.py` | **收口新增修复**：`menu_components()` 的 SQL 补 `del_flag = '0'`——原口径把软删菜单也算进"断链"分母，而 `getRouters` 建树时跳过软删行（`sys_menu_service.rs:324`/`:349`），且软删夹具会被 `residue-cleanup.mjs` 物理清掉 ⇒ 该红随跑批顺序出现/消失（§7.12） |
| `scripts/view_reachability_selftest.py` | 追加反例 ②b：库副本里插一条 `del_flag='2'` 的同型断链菜单，要求它**不得**出现在报告里。变异证伪实测：删掉上述过滤 ⇒ `SYNTH_FAIL: 软删菜单…被算进断链分母`（exit 1），还原 ⇒ `SYNTH_OK` |
| `docs/optimization/tenant-audit-report.md` / `tenant-audit.json` | `--full` 重跑产物：R1 候选随 §7.10 的谓词修正归零，候选回到基线 8 条（R6=1、R8=7），`--gate` 转 PASS |
| `deploy/README.md` | 能力矩阵新增 `[sys_log].frontend_vital_retention_days` 行 |
| `.gitignore` | 忽略 `.workbuddy-ai/` |
| `AGENTS.md`（§7.18-§7.19 追加） | 门禁前言新增 ⑥"自检只期望抛错等于没测 + 否定面必须先证明触发行存在"与⑦"覆盖面判据必须并服务端权威留痕，并集不是替换"；扫描器家族 七把 → **八把**（⑧ = 测试数据态审计） |
| `TESTING.md`（追加） | §3.5 去掉写死的"这四把"（条数由 `run-gates.py` 打印）；新增四行：判据确定性对账 / SKIP 棘轮比较式自检 / 写端点触达对账 / 测试数据态审计 |
| `stepby-vue/tests/e2e/RUN-RECIPE.md`（追加） | §3.64 补"触达源必须两路并集"三条边界与命令；新增 §3.65（测试数据态审计：四条纪律 \+ "时序是结论的一部分"） |
| `.github/workflows/ci.yml` | `doc-gates` job 补四把 b79 自检（verdict-diff / SKIP 棘轮 / 写端点触达 / 数据态审计），并把该 job 的 Node 由 22 升 **24**——`node:sqlite` 在 22 仍带 `--experimental-sqlite`，不开就 import 失败，会表现成"CI 里判据坏了"而实际只是运行时版本不够 |
| `scripts/run-gates.py` | 新增 `testdatasynth`（自检）与 `testdata`（读运行库，归入 `LIVE_DB_GATES`）；`--only=synth` 现跑 6 把全绿 |
| `stepby-vue/tests/e2e/request-storm.mjs`（**收口第三轮新增**） | 出站请求**每导航均值**棘轮：12 组自检双向、五类响亮失败、基线形状与 `metric` 口径闸、先比后写。四组变异证伪见 §7.22 那张表 |
| `stepby-vue/tests/e2e/dataset-window.mjs`（**新增，纯函数**） | `readWindow()` + `assertFullRun()` 两份闸的唯一实现，被 `endpoint-coverage` 与 `request-storm` 共同引用。**为什么不放在任一消费者里**：判据脚本入口 import 即按 `argv` 执行并 `process.exit`，共享入口脚本会把调用方的自检洗成对方的 `SYNTH_OK`（本批实测踩过，§7.22） |
| `stepby-vue/tests/e2e/capture-kit.mjs` | 新增 `navCount`：只数 main frame 的 http(s) `framenavigated`（子 iframe 与 `about:blank` 不计，理由见 §7.22 的"少计可发现、多计不可发现"）。它是风暴判据的分母，也是 N-13 立案里唯一缺的字段 |
| `stepby-vue/tests/e2e/e2e/run/runner.mjs` | reqstats 每行带 `navs`、整份带 `windowStart/windowEnd`（UTC 裸文本，与 `sys_oper_log.oper_time` 同口径）；采集侧改动全部经 `capture-kit-selftest` 的桩事件与 M87 实跑双向核对 |
| `stepby-vue/tests/e2e/capture-kit-selftest.mjs` | 追加 hub 采集侧 5 条判据（导航只算 main frame 的 http(s)、数字归一、`beginAction` 换桶、快照条数、降序）；断言条数由计数器 `hubChecks` 打印，文案不写死数字。汇总行同时把"必抓 / 必不抓"改为从用例数组派生 |
| `stepby-vue/tests/e2e/endpoint-coverage.mjs` | `loadWindow` 委托给共享模块、`loadTouched` 删掉本地那份 `full` 判定副本；**收口第三轮**追加 `REASON_KINDS` / `auditReasons()` / `loadReasons()` 与 `--gate`、`--update-baseline` 两路拦截（未登记、空 `why`、**含"同上"指代** ⇒ 红，表外 `kind` ⇒ 红，已打过 ⇒ 只 ℹ）；基线 JSON 解析失败改打 `[FATAL]` + EXIT=2（§7.26 第 3 条）；**口径闸提到登记表闸之前**并删掉 `--update-baseline` 分支里重复的那次可比性判定（§7.26）；入口加 `invokedDirectly` 守卫（同 §7.22 那条跨脚本纪律）。`--selftest` 18 → **40 条双向** |
| `stepby-vue/tests/e2e/endpoint-coverage-reasons.json`（**新增**） | 136 条未触达端点逐条签名：`other-suite 94 / by-design 12 / todo 18 / needs-fixture 12`。把 §7.20 那张"定性表"从文档变成判据（§7.25）；**上线后回查内容**发现 93 条同模板 + 1 条"同上"⇒ 已逐条换成只读实测证据（窗口外留痕行数 + 首末 UTC 时刻 + 样例 URL），并把"含同上即未登记"做成判据（§7.25.1） |
| `stepby-vue/tests/e2e/deep-e2e.mjs`（M87） | 「展开/收起」toolbar 判据从"固定 sleep + 采样一次"改成 **轮询到落定**（300ms 采样、期望条件成立且连续两次采样相等、上限 9s），加 `visible > 0` 下限守卫，并把落定耗时与 `settled` 写进凭证。根因与 round E 取证见 §7.23 |
| `stepby-vue/tests/e2e/test-data-audit.mjs` | 新增 `ACTIVE_WRITE_MINUTES` + `activeWriteVerdict()`，入口在打印报告后做**时序前置**：证明不了"没人写库"就 EXIT=2 拒收结论（§10 N-14 收口）。自检 88 → **97 条双向**，其中 12 条是这道闸的双向（含把 `Number(null)===0` 两处 fail-open 抓红的正控）；`report.timing` 改到 `runAudit` 开头取，`fatal` 提前返回的路径也带得上 |
| `stepby-vue/tests/e2e/deep-e2e.mjs`（N-3） | 顶部 `import { TEST_USER… } from './test-config.mjs'` 改为**条件式动态导入**：`--plan` 不再被凭据挡住（实测无凭据 EXIT=0），真跑路径无凭据仍 EXIT=1，凭据纪律未松。同文件 `--plan` 上方那段"本命令同样要求注入凭据"的注释按实测订正 |
| `stepby-vue/tests/e2e/RUN-RECIPE.md` | 新增 §3.67（每导航均值棘轮的用法、五条判据形状、两条跨脚本纪律、N-13/N-20 的收口口径）；§3.65 的数据态审计配方补"停库前它会拒绝出结论"这一条 |
| `scripts/run-gates.py` | **收口第三轮**新增 `stormsynth`（常驻自检）与 `storm`（`--gate`，缺数据集 EXIT=2 ⇒ UNRUN）；`endpcov` 的窗口不再由人抄，与 `storm` 共用 `dataset-window` 那条闸 |
| `.github/workflows/ci.yml` | **收口第三轮**在 `doc-gates` 补 `node request-storm.mjs --selftest`（根仓无 remote ⇒ 该 job 今天仍不会真跑，实际载体是 `run-gates.py`，口径见《测试门禁全景》末段） |
| `scripts/run-gates.py`（**收口第四轮**） | 退出码分类抽成三个纯函数 `gate_state` / `gate_label` / `overall_exit` 并新增 `--selftest`（11 条双向，含 101/127/负信号 + 两条正控）；修掉"标签写 FAIL(101)、计数算 PASS"的汇总缺陷（§7.27）；`stormsynth` / `endpcovsynth` / `endpcov` 的注释补上登记通道、闸顺序与窗口口径 |
| `.github/workflows/ci.yml` | `doc-gates` 新增 `python scripts/run-gates.py --selftest`（排在所有自检之前），并把 endpoint coverage 那一步的名字补上"未触达理由登记表" |
| `stepby-axum/src/service/sys_role_service.rs` | `ensure_data_scope` 的嵌套 `if let` 改 let-chain（消 `clippy::collapsible_if`，该错误此前被汇总器洗成 PASS）；同文件其余改动见 §7.21 |
| `stepby-axum`（`cargo fmt`） | 本批新增的测试代码（`integration_tests/sys_role.rs` 等 16 文件）按 rustfmt 落一遍——`fmt` 那把红就是我自己写的断言换行不合规 |
| `docs/optimization/quality-batch-79-2026-10-20.md` | 本台账 |

## 10. 下一轮（立案，不写成已完成）

| # | 立案项 | 为什么这一轮不做 |
|---|---|---|
| N-1 | 通知中心「只看未读」筛选仍是**前端过滤当前页**（`notice-center/index.vue:319/350` 两处注释点名"后端不支持 isRead 查询"）。P3 之后 `isRead` 已逐行下发，加服务端筛选参数的条件成熟了 | 要动 `NoticeQueryDto` + 三库方言的 `NOT EXISTS` 子查询 + 租户谓词对账，属"新查询能力"，需单独做影响面分析（分页 total 语义会随之变化） |
| N-2 | `deep-e2e` 的「全部已读」用例会一次性把 admin 可见的全部公告写进 `sys_notice_read`（这是它把 M1 前置洗掉的原因）。当前处置是让依赖未读态的用例**各自建夹具**，但"跑过一次就把库变成全已读"这个副作用本身值得收口（跑完恢复 admin 的已读集合，或把 markAllUnreadRead 类用例挪到最后一个模块） | 需要"快照-恢复"机制（`sys_notice_read` 无对外写接口），本轮先用自建夹具消除耦合，不改执行顺序 |
| N-3 | **收口（本批第三轮，见 §7.24）**：`--plan` 原先要先有 `STEPBY_TEST_USER` 才能跑（`test-config.mjs` 在 import 期就抛"必须设置环境变量"）。规划类命令应当零凭据可用 | 已改成条件式动态导入：`--plan` 不载 `test-config`（实测无凭据 EXIT=0 打出 88 模块与六段口径），真跑路径无凭据照旧 EXIT=1（fail-fast 未放松） |
| N-4 | `stepby-vue` 根目录三个未跟踪文件 `logo-c2-{canvas,editor,preview}.html`（2026-10-18 遗留，非本批产物） | 不是我的产物、也不在 `.gitignore` 里 ⇒ **存疑则保留**，等福哥定性（入库 / 删除 / 忽略） |
| N-5 | 台账与 `AGENTS.md` 里若干**历史数字漂移**（`md_table_guard` 写"89 文件"、vitest 写 95/1212、deep-e2e 模块数写 86）：本轮按实测逐条刷新，但同类漂移会随每批再产生 | 需要一个"文档数字 ↔ 实测"对账锁（形状锁思路的文档版），下一轮立项 |
| N-6 | R-29（页面状态判据的两处误判）主套件已在 b78 收口，但 `page-state-selftest` 只覆盖合成用例，真站上"iframe 内容页 / 纯文本页"的多样性仍需一次全量 INTERACT 复跑确认 | 本轮已排在全部门禁里跑，若仍有残留则升为下一轮立案 |
| N-7 | **收口（本批四轮归因，见 §8 那行的订正段）**：原立案写"要按功能级对账定位是哪三条"，本轮做了——49-72 段 b78 与 b79 逐功能 PASS 计数 **336 → 339**，唯一差异功能 **53（26 → 29）**，多出的三条是功能 53 的 `列表请求带 excludeSource=vital`、`返回行无性能采样`、`默认不含性能采样（开关关）`。这三条由前端提交 `1a88fbe`（2026-10-20 00:13:58）加入，`_main_b78_49-72.log` 产出于 2026-10-19 20:04，同份日志 `grep -c "excludeSource"` = **0** ⇒ 差异在**测试代码**、不在数据面。原立案里那句"`main.mjs` 本批未改，故差异在数据面"是**给差集安了一个没测过的原因**，已按实测替换；"三次六段复跑恒为 340"也不是"数据态位移一档"的证据，而是"同一份测试代码 ⇒ 同一个数字"这一恒等式被当成了证据。1257 与 1260 分别是两个时点各自的诚实数字，1260 已写入 AGENTS 现行值 | 结案。留下的纪律（已进 AGENTS 主套件那行）：轮间条数差必须落到"哪个功能、哪几条、哪次提交"才可定性，且**跨文件来源一起查**——单看 `main.mjs` 的历史确实"一行未改"，但同批前端提交改的是同一功能段的判据。它不是"判据随数据量漂移"（b72 F8 那一类），所以不需要把口径改成区间 |
| N-8 | `main.mjs` 有 **78 行**含 `force: true`（实测口径：`grep -c 'force: true' main.mjs` = 78，其中 `click({ force: true` **74 处** + `check({ force: true` **2 处** + 2 行是注释；另有 `{ timeout: 3000, force: true }` 这类**键序变体**不在"紧邻 `{`"的口径内 ⇒ 复扫必须写明正则，否则每轮得到不同数）。`deep-e2e.mjs` 同样有 **6 行**，含 §7.9 之前那个旧统一点击器的 step-2 与两处散点。这与本批 §7.9 定性掉的 `realClick` force 回退**是同一种形状**：`force` 跳过 actionability 按坐标点，遮挡物存在时事件打在遮挡物上，"点了没反应"会被记成"点成功了"。主套件目前全绿，只说明这些站点**这一轮**没被遮罩赶上，不等于机制安全 | 收敛成一个带落地证据的统一点击器要改几十处并**重跑六段全量**（本批六段的实测总耗时见 §8 那一行，不在这里估；还要逐条复核判据是否已含"状态确实变了"）才能证明没引入假绿。正确做法是下一轮**按动作分批**改：每改一类站点只跑对应 feature 段，并且改法优先是"摘掉 `force`"而不是"加判据"——原本已经断着状态变化的站点是安全的，`force` 只是多余保险；真正危险的只有"点击结果就是唯一证据"的那几条。本批先登记实测数，不动主套件 |
| N-9 | P3 给 `list`/`listTop` 各加了一条索引点查（见 §7.4 性能口径）。`benches/hot_paths.rs` 现在只有纯 CPU 基准，**没有带 DB 的基准载体**，所以"每页多一次往返"这类改动无法用基准钉住 | 需要先设计"隔离库 + 固定数据量"的基准骨架（跑一次建库/播种的耗时本身就大于 measurement 窗口），属基准设施立项，不是本批的判据缺陷 |
| N-10 | `action-inventory` 的分母从 b78 的 **405** 变成本批的 **404**。原因**未定性**：基线 JSON 只存聚合数（`totalActions/totalCovered/coverage/routes`），逐页明细在刷新基线时被覆盖，本批已无一手数据可比 | 直觉解释是"行内动作数随库内数据漂移"，但**本批没有任何证据支持那句**，所以 `TESTING.md` 里按"未定性 + 立案"写，不写成因果。要收口得先让基线带上逐页明细（`{path: {actions, covered}}`），下一轮直接 diff 即可定位是哪个页面少了一个动作 |
| N-11 | 本批踩到三次"同一类 Windows 控制台码页"裸栈：`run-gates.py` 打 `✘`（§7.11，已修）、我一次性提取脚本打 `✅`（同一类，未入库所以不修）、**第三次**是给 `TESTING.md` 做行检查的探针打 `✅` ⇒ `UnicodeEncodeError: 'gbk' codec can't encode character '\u2705'`。同类风险还散在其余判据脚本的 `print` 上 | 已入库的那把按规范修了（`reconfigure(utf-8, replace)`）；三次都是"脚本自己炸"冒充"判据红"的同一种误读，**我自己的临时脚本也连踩两次**说明这条纪律得写进开头而不是靠回忆——本轮已在所有临时探针里显式 `reconfigure`，并把结果改写进 UTF-8 文件再读。其余脚本若哪天入库必须先带这条自检 |
| N-12 | 软断言（`recordSoft`）在 `deep-e2e.mjs` 里还有 **66 处调用**（`grep -c "recordSoft(" = 67` 行，其中 1 行是函数定义 ⇒ 66 个调用点）。本批的"两轮 verdict 差集"只证明了两轮样本内唯一翻转的是 25.11 骨架屏——**n=2 不能外推成"其余 66 处都确定"**，低频竞态（缓存命中、高负载、库里恰好有/无数据行）仍可能在下批翻出新的抖动判据 | 已把"两轮对账"做成工具 + 门禁（`verdictsynth`）和收口动作（§3.60.7）。下一轮的正确姿势不是再放宽 SKIP 基线，而是**每批收口固定跑两轮并跑一次 `deep-verdict-diff`**；对确实"构造不出来"的瞬时态（例：真实外呼失败），应改成主动注入故障而不是等它自然发生 |
| N-13 | **收口（本批第三轮，见 §7.22）**：「接口风暴」判据（b74 起就在为它采集 `deep-e2e-reqstats.json`）。**当时的结论是：不能按"每动作请求数 ≤ N"判**——实测 Top8 里 `GET /system/notice/listTop ×103`、`/system/notice/list ×61`、`/fonts/rbicon.woffN ×55` 全挂在 `load` 这个**聚合桶**上（一个模块访问几十个页面时，`load` 把全部导航的请求并成一个数），所以这个数随"该模块跑了多少页 + 机器快慢（轮询次数）"两个因素变，任何绝对阈值都会把 §3.60.7 刚立的"判据不得与环境耦合"再违反一次 | 立案里 ① 已落地：`capture-kit.mjs` 新增 `navCount`（只数 main frame 的 http(s) `framenavigated`），`request-storm.mjs` 按 `次数 / max(1, 导航数)` 判，实测 M87 单模块 `navs=65` / `listTop ×36` ⇒ 密度 0.55/导航。② ③（端点分"已声明轮询"与"未声明"两类、各自设阈）**本批未做** ⇒ 转下批 N-21 |
| N-14 | **收口（本批第三轮，见 §7.24）**：`test-data-audit.mjs` 的**时序前置条件此前只是纪律**（本批实测：跑在 round C 中途会得到 `软删残留：sys_post=1` 与两族 `sys_msg_template` "盲区"，停库复测全部归零——同一个数字在两种时序下含义不同）。现在由工具自证：`activeWriteVerdict` 读 `operLogFreshness`，距最近写入 < `ACTIVE_WRITE_MINUTES` ⇒ 报告照常打但**退出码 2 拒收结论** | 立案里写的"近 60s"实现为 **2 分钟**，理由是可测的：round E 实测 88 模块 / 2722.3s ⇒ 平均 31s 一模块，2 分钟跨约 4 个模块的写入窗口，60s 只跨 2 个、模块间的读库相位更容易漏判。就在 round F 写库期间实测：`LIVE_EXIT=2`，同一条 `sys_post` 在途残留被拒绝当成结论（不再是"人记得要停库"）。自检新增 12 组双向，并把两处 `Number(null)===0` 的 fail-open 当场抓红 |
| N-15 | **收口（本批第三轮，见 §7.25）**：原立案两件事都做了——① 基线由单源 `reqstats`（161/197）换成 round F 的两源版（`sources=oper_log+reqstats`，未触达 **136**，`migratedFrom` 保留旧值）；② 136 条**逐条带理由**登记进 `endpoint-coverage-reasons.json`（`other-suite 94 / by-design 12 / todo 18 / needs-fixture 12`），并做成 `--gate` 拦截的判据而不是台账里的一段话 | 未结的部分转下批 ⇒ **N-22**（`todo` 那 18 条是真欠账）；`other-suite` 那一类是**相对窗口**的归属判定，但窗口由数据集自证字段给出（round F 的 `04:59:30 .. 05:45:20`），主套件后续写库不改变它（实测写库期间三次 `136/136`、EXIT=0）⇒ 重生成的触发条件是"换一轮新的 deep-e2e 全量轮"，不是"每轮收口" |
| N-22 | `endpoint-coverage-reasons.json` 里 `kind=todo` 的 **18 条**是"本可自动化、本批未做"的欠账（每轮 `--gate` 都会打这一行，但打印本身不会让它变少）。里面最典型的是 `POST /system/user/importData`（缺 xlsx 夹具）、`/monitor/*\/clean` 类（只能做成"确认框取消 ⇒ 请求数 0"的形状）、`/system/tenant/menu*` 三件套（需先枚举"未挂载候选"面，见 N-19） | 每一类都要新夹具或新用例族，成本高于本轮预算；关键是**欠账现在有可核对的条数与逐条理由**，下一批按这张表清，清完就把 `kind` 改成实际归属或整条删除（`--gate` 会把删除的登记报成 `stale` ⇒ ℹ，不会反向惩罚） |
| N-16 | 时间戳**约定混用**是既有事实：`sys_oper_log.oper_time` / `sys_logininfor.login_time` 落库是 UTC 文本（当日 `max=02:29` 而本地 10:29，实测），`sys_notice.create_time` 一类是本地文本。本批两条判据都受影响：`test-data-audit` 的未来时间判据（阈值取 `datetime('now','localtime','+1 hour')`，对 UTC 列偏松、对本地列正好）、`endpoint-coverage` 的窗口取数（必须按库内口径传参） | 统一约定属数据迁移 + 全部读写路径改造（±8h 批量改写本批明确**不做**——无法证明每行真实来源时区，见 §3.2-4）。下一轮应先做一次"每表每列到底什么约定"的实测登记，再谈收敛 |
| N-17 | `sys_notice_read` 孤儿的**结构性来源**是清理脚本自己：产品侧删除公告会在同事务里级联删已读记录（`sys_notice_service.rs:660`），而 `residue-cleanup.mjs` 用直连 SQL `DELETE FROM sys_notice WHERE …` 删公告，**绕过那个事务**。本批只给 `E2E87%` / `E2EM1%` 两族配了对偶的已读删除步骤（当前实测孤儿 0） | 任何新增的"按标题删公告"清理族都必须成对写已读记录删除，否则每轮留下永久孤儿。可做成锁：扫描 `RESIDUE_STEPS` 里所有 `DELETE FROM sys_notice WHERE` 步骤，要求同表存在对应 `sys_notice_read` 步骤（形状锁思路，与 §7.14 那三把同源） |
| N-18 | **收口（本批第二轮）**：审计首跑（10:15-10:30）实测 `sys_scim_group` 有 15 行 `del_flag='2'` 的 e2e 组、`sys_report_sub` 有 1 行 e2e 订阅；补完覆盖谓词后复测报"盲区 0"。两条当时误记的"排除项"已订正：① **产品侧确有 SCIM 组删除路径**——主套件 F118 的 `scimDeleteGroupByName` → `DELETE /scim/v2/Groups`（`main.mjs:3373` / `:24605`），而产品侧该删除是**软删**，15 行 `del_flag='2'` 正是它的产物（缺的只是"软删行的物理清扫"，与 `sys_post`/`sys_menu`/`sys_user` 三族同形）；② 10:44 那次"两表 0 行"里，**盲区归零是判据定义使然**（该判据判的是"有命名信号而无覆盖谓词"，补谓词即消失），行的物理清除发生在 round D 收尾 `03:03:17` 那条 `🧹 e2e 残留自清理完成：183 行`；当时用来"证伪"的 `%TEMP%` 副本探针**不构成证据**——`cp` 单文件不带 `-wal`，未 checkpoint 的行在副本里根本不存在，所以它报的 0 只是快照陈旧 | 定性链已闭合，但"每轮到底谁删了几行"此前只能靠事后 forensic（本条花了 5 次只读查询 + 1 次 transcript 回查）。结构性了结已做：`cleanupE2eResidue` 现在逐条打印非零计数（§9.1 那行），下一轮起归因是自证的，不需要再挖 |
| N-19 | 未触达写端点里剩下的三类**本批没做**且理由已逐条登记（§7.20 那张定性表）：① `/system/tenant/menu` 三件套要写成自包含闭环，先得有"未挂载候选菜单"的枚举面（运行库 `nav.l3` 处于放开态，实测重复挂载返回 `400 该菜单已加入本租户导航，不能重复挂载`，不是关闭态 403）；② `clean` 类若要覆盖，只能做成"确认对话框取消 ⇒ 请求数为 0"的形状（与 `/monitor/slow-sql/clear` 已有判据同构），不能真发；③ `importData` 需要 xlsx 夹具、`anonymize` 不可逆、webauthn/sso/ai-replay 需要真凭据或硬件 | ②③ 各需新夹具或新用例族，成本高于本轮预算；①需要先把"能力位放开态 + 未挂载候选"做成不依赖库内历史的判据——**耦合数据量的判据本身就是缺陷**（`AGENTS` 门禁表里 F8 那类教训同一族），不做成"换个数据量也成立"的形状就宁可不写 |
| N-20 | **收口（本批第三轮，见 §7.22）**：原立案写的是"`endpoint-coverage --gate` **不进** `run-gates.py` 的固定清单：判据的窗口必须随每次全量轮改写，写死窗口会让 `oper_log` 过 90 天保留期后**静默少报**（窗口内已无行 ⇒ 触达数暴跌，看起来像覆盖退化）"。它自己给出的解法已落地：`runner.mjs` 把本轮起止写进 `deep-e2e-reqstats.json` 的 `windowStart/windowEnd`（UTC 裸文本，实测 `windowStart=2026-10-20 04:56:54` 而本地 12:56），`--gate` **自己取窗口**，人不再抄时间串 | 现在 `run-gates.py` 里常驻两条：`endpcovsynth`（自检）+ `endpcov`（`--gate --operlog`，读运行库 ⇒ 归 `LIVE_DB_GATES`），另加 `stormsynth` + `storm`（每导航均值棘轮，不读库）。缺数据集/旧格式一律 EXIT=2 ⇒ 汇总打 **UNRUN、整体非零**（`没跑` 不冒充 `干净`）；`oper_log` 过保留期那一条仍在：窗口来自本轮实测，不是历史区间，所以本立案担心的那种"写死窗口慢慢失效"结构上不会发生 |
| N-21 | 风暴判据还缺"已声明轮询 / 未声明"二分（N-13 立案里的 ②③）。现在所有端点共用一条容差 + 一个**新键密度下限**（`NEW_DENSITY_FLOOR=5`），含义是"任何新增的每导航高密度面都必须被看见并被登记"，代价是：将来给某个页面**故意**加一个合法轮询（如 1s 心跳），第一次跑就会被判成风暴 | 这不是误报而是**设计如此**（同 `residue-cleanup` 的"先有谓词再有残留"），但登记通道目前只存在于人眼：需要把声明清单做成事实源（端点 + 间隔出处 + 代码位置），`request-storm` 读它并把已声明项从"新键必报"降级为"只记密度不设阈"。要新造一份跨语言清单与自检，本批预算不做 |

## 11. 交付口径自查（写这份台账时用的判据）

* 台账里每一条因果都指到一次具体执行（探针脚本 / 失败明细 JSON / 截图 / `cargo test` 输出），
  没有"应该是这样"的句子；被证伪的两条推断（Tour 遮罩归因、`source!=='user'` 修法）
  都**保留在台账里并写明证伪方法**，而不是删掉——否则下一轮还会有人按同样的直觉动手。
* 所有数字均为本批实测值；跑批未完成的行留在 §8 空着，不用预估值填。
* 收口第三轮新加的两条闸都做在**"永不红"那一侧**：基线口径名 `metric` 与分母 `navs` 缺失一律**拒绝比对**
  （EXIT=2），而不是放宽阈值或当成 0——放宽只会被下一个人当成"判据变好了"；每条都配了变异输入实测转红
  （§7.22 那张表的四组变异）。判据脚本之间只共享纯函数模块，不 import 入口脚本，也是同一类"错了不会响"的坑。
* round E 的两条红**定性成判据自身缺陷**并给出机制（244 行整表重建超过 `sleep(1600)`），改的是"什么时候读"
  而不是"读到什么算过"（§7.23）。红先读完失败原文再下结论——这条在本批已经是第三次救我（§7.0.1、§7.19、本轮）。
* 凡"取不到"的地方都单独成支，不与"取到了 0"共用一条比较：本轮两处 `Number(null) === 0` 的 fail-open
  是靠**自检里的正控**（"空库必须放行"）抓出来的，不是靠读代码看出来的——只期望抛错的自检看不见这一类
  （同 §门禁前言第 ⑥ 条）。§10 的 N-13/N-14/N-20 三条已收口并在原行写明"实现与立案的差别"（阈值 60s→2min 的
  算术依据、`--plan` 松的是加载时机而不是凭据纪律），未做完的 ②③ 步另立 N-21，不改写成"已完成"。
* **"为什么不补"这类判断必须落成判据，不能只进台账**（§7.25）。§7.20 那张五类定性表写得再具体，
  判据也只数条数——新添一条未触达、只要总数还在降就照样绿。本批把它做成 `endpoint-coverage-reasons.json`
  并要求 `--gate` 与 `--update-baseline` **两路都拦**；同时留一条反向纪律：**"这轮打过了"只打 ℹ 不判红**，
  否则登记退役会变成惩罚，登记率自己归零。判据的方向要按"哪种错法不会被发现"来定，不按"哪种写法更严"来定。
* 变异证伪的**刀法本身**也是证据的一部分：`if (false) missing.push(k)` 会让 `else if` 吃到 `undefined`，
  得到的是 `TypeError` 而不是"某条用例红了"——非零退出证明不了判据在**哪**失效。
  要挑"只动上报、不动结构"的变异（§7.25 第 2 条），这样红线才精确指到用例名。
* **引用一条判据时，先把它自己的定义原文/命令抄过来执行**，不按同名直觉重算（§7.29 的教训，
  本批第二次犯同类）：我用 `grep -c 'record('`（按行、只数一个函数）算出 1243，据此判 AGENTS 里
  "与断言记录点总量对账"这条纪律**不成立**并写进台账；用回文档口径（三个记录函数的出现次数 = 1496）
  复算，1265 ≤ 1496，判据成立、**结论撤回**。同名指标的两个口径差 20%，足以把一条好判据说成坏的。
* **"先证明前置成立，再谈结论"这一族在本批新增三处**：`testdata` 的时序闸（§7.24）、
  `run-gates.py` 的退出码分类（§7.27）、`seed_diff.py` 的种子库发现面闸（§7.28）。
  三处的共同形状都是"输入不合格时工具照样打 0"，而 **0 是最响亮的假绿**——
  所以一律改成 EXIT=2（UNRUN）并写明"本次不作数"，而不是返回 0 让人继续引用。
