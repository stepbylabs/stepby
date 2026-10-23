# 批八十七（2026-10-23）：把"抄数"变成锁、把"能红但不能定性"变成判定、把新判据的采集面交给变异

台账口径：本批所有数字均为**本轮实测**（日志文件、门禁退出码、库内查询），推断与事实分列。
批次起点是 b86 §17 的四项（N-1 条件型豁免的第二张表、N-2 console 豁免的形状、N-3 行内动作分母随数据消失、
N-7 陈旧判据的定性配方），外加三项本批新立（API 载荷类型守卫、四份登记表的"理由自足"收成一把、
悬挂提交审计做成锁）。
其中三项**动手前测量把原方案改了形**（§3、§4、§5），这在本仓是常态而不是意外：
立项写的是"症状 + 直觉修法"，测量给的是"缺陷真正的最小约束面"。
§6 与 §7 是"还有什么方法提升质量"这条追问盘出来的——两处的共同形状是
**同一句纪律/同一次取证被写了若干遍或做了一遍就没有第二遍**：前者最松的那处把纪律关掉，
后者让下一批只能把人工动作重做一遍。

---

## 1. 收 b86 N-7 / 项 1：同一事实两处抄数，就必然有一处在漂

`TESTING.md` 的 cargo 基线整段停在 b85 的断面（1665 / --list 1666 / 子集 331 / governance 16），
而 AGENTS 与 `current-baselines.json` 已经是 b86 的 1671 / 1672 / 332 / 21。
这不是"文档没更新"这么简单——`doc_baseline_check.py`（b81 项 ㉑）当时只把 **AGENTS 一份文档**
的现行行与 `current-baselines.json` 对账，所以 TESTING.md 根本不在锁的视野里：
抄数处从两处变成三处，锁只覆盖其中两处，第三处就按批次节奏漂。

修法不是"再人工刷新一次"，而是把第三处也纳入同一把锁：

| 改动 | 形状 |
|---|---|
| `PATTERNS` 扩为五元组 | 每条携带 `doc` 归属（`AGENTS` / `TESTING`），比对时只在**归属文档**里找该模式 |
| `extract(texts: dict)` | 一次读两份文档，按归属分派；任一文档读不到 ⇒ 直接 2/FAIL（不得"少一份输入就少一条判据"） |
| 新增两项 | `gates.freshSynth`（TESTING.md 的"产物新鲜度自检组数"）与 vitest 108/1315 的 TESTING 侧现行行 |
| 变异通道 | 逐项 `+1` 变异**只改归属文档**，另加两条删行反控（"零捕获 ≠ PASS"） |
| 打印 | `SYNTH_OK 文档现行基线锁 12 项（两份文档）`——条数由脚本自打，文档不抄（前言 ⑮ 那条自曝的同一口径） |

实测：`python scripts/doc_baseline_check.py` ⇒ `✅ 文档现行基线一致（12 项…）`，EXIT=0；
`--selftest` 12 项逐项变异全绿。TESTING.md 的 cargo 段按 b86 终值重写，并补上本批取数口径的
那条陷阱（慢测试提示行 `has been running for over 60 seconds` 也匹配 `^test integration_tests::` ⇒
按行数数会多算 1，一律按唯一名字集合并与 `--list` 前缀计数互证）。

## 2. 收 b86 N-1：条件型豁免扩到第二张表，并把生产者锚点抽成共用纯函数

`oper-log-audit.mjs`（84 条允许表）此前只有"本轮没出现 ⇒ 撤销"一条通道。b86 §8 给
`backend-log-audit` 装的 `producer: {file, contains}` 锚点解决的是同一类问题，
所以这一步不是重写一遍，而是**先把判据抽成单一事实源，再让两张表都消费它**——
两份实现必漂是本仓立过最多次的案。

新模块 `tests/e2e/producer-kit.mjs`（纯函数，不 import 任何入口脚本）：

- `normalizeProducer(raw, at)`：形状闸。非对象 / 空 `file` / 空 `contains` 一律抛
  （空串锚点等于 `includes('')` 恒真 = 把豁免打开，必须在装载时响亮失败，不能等到比对）。
- `makeProducerLive(repoRoot)`：读不到文件 / 找不到锚点 / 没挂锚点 ⇒ 返回 `{live:false, note}`
  而不是抛——**判定失败与判据坏掉是两件事**，前者是"这条豁免该撤销"（红），后者才是 UNRUN。
- `splitUnused(staleAll, verify)` → `{unused, held}`：`verify` 可注入，自检用它喂合成生产者。

`backend-log-audit.mjs` 与 `oper-log-audit.mjs` 都改为消费这三件；`--selftest` 从
`33 条双向`（原 24 + 本轮 9）里包含两条**真实树正控**：允许表条目数 ≥60、每条 `why` ≥10 字符、
所有挂了锚点的条目在真实源码里必须验得过。

⚠ 一处"正控差点编不出来"的自曝：原计划加一条"真实允许表里必须有条件型条目且验得过"作正控，
实测**该表一条 `producer` 都没有**（84/84 全部本轮命中）。按前言 ⑯(c) 的纪律，
此时正确动作不是"给它编一个锚点"，而是把这条换成"实测量"的正控
（`realAllow.length >= 60` + 全表命中 ⇒ `unused` 必须为空），并把"这一族今天不存在"这件事写进台账。
`held` 那一栏在 oper 侧今天恒 0，它的生效路径由合成用例覆盖，等第一条条件型豁免出现时自然接上。

收口实测（b86 窗口 2026-10-22 14:22:00 → 18:45:00 UTC，`STEPBY_OPER_SINCE/UNTIL` 显式给）：
`窗口内操作 770 条 / 失败未登记 0 / 允许表未命中 0 / 条件型未触发但生产者仍在 0`，`--gate` EXIT=0。

## 3. 收 b86 N-2：console 豁免按"本条消息自己的 URL"判，红在文案里点名是哪个 URL

原判据的形状：模块级累积 `unauthorizedUrls` 集合，任何一条 console 401 文本都对**整集合**做
`every()`。b86 §5 只补了 `/logout` 一条 URL（没换形状），本批换形状：

- 每条 console 消息取 `msg.location()?.url`——网络类失败消息的 location 就是**失败请求本身**，
  所以"这一条 401 是谁发的"在消息里就有，不必去猜集合。
- 豁免表按状态码分桶（`HARMLESS_STATUS_URLS[401|403|400|404]`），每桶一条 `why` 说明
  "为什么这一族 4xx 是设计内负路径"；`/logout` 那条的理由写成完整一句（守卫读到 401 后
  调 `logOut()`，而此刻令牌正是失效的 ⇒ 服务端吊销会话回 401 是这条自愈链的设计内结局）。
- 判红时不再只打 console 原文，而是 `statusEvidence(text, ownUrl, sets)` 附上
  "本条 URL + 该状态码的白名单集合"，方向明确：要么这条 URL 确实该登记（并写理由），
  要么它真的是一处新的失败。
- 顺带删掉一份重复的第二条 403 分支（同一判据写两遍 = 改一漏一，本批清扫静默形状时抓到）。

**订正 b86 前言 ㉓ 的一处放大**：原文写"新增任何一种 401 形态会击穿**此后所有模块**的豁免"。
不成立——`runner.mjs:293` 每模块新建页面，累积集合不跨模块；b86 首轮也只有 M9 红。
真实的击穿面是**同模块内双向**：集合里多一个未登记 URL ⇒ 该模块所有 401 一起判红；
反之集合里只要有一个已登记 URL ⇒ 同模块新出现的另一种 401 形态被一起洗绿。
AGENTS ㉓ 已按实测改写，并说明为什么 `clearSession`（b86 §5）与本轮的逐条判据治的不是同一件事：
前者让这条竞态不再由时机决定，后者让归因诚实——两条都要留。

定点复跑（`--feature=` 单模块，凭据由 `STEPBY_TEST_USER/PASS` 给；本轮实测缺凭据时 `test-config.mjs`
在 import 期直接抛，所以"没有输出"绝不能读成"没有失败"）：
`_logs/_b87_deep_targeted.log`（b86 产物上跑）七条模块 **逐条与 b86 全量同数、❌ 全 0**：

| 模块 | b86 全量 | b87 定点 |
|---|---|---|
| M8 | 20 ✅ / 0 ❌ | 20 / 0 |
| M9 | 12 / 0 | 12 / 0 |
| M12 | 11 / 0 | 11 / 0 |
| M26 | 8 / 0 | 8 / 0 |
| M32 | 22 / 0 | 22 / 0 |
| M41 | 13 / 0 | 13 / 0 |
| M87 | 95 / 0 | 95 / 0 |

判据换形不改结论、只加证据——这正是"改判据形状"与"改产品行为"的分离验证。

## 4. 项 4（新立）：API 载荷类型守卫——测量先把方案改了形，变异再把采集面的洞抓出来

b86 §6 立的案是"裸 `AjaxResult`（`data?: unknown`）让调用点读错 `msg`/`data` 毫无信号"。
原方案：`src/api` 裸 `Promise<AjaxResult>` 棘轮（基线 132，只许降）。

**第一步测量（动手前）**：122 处裸返回逐条按动词归类是
`del 32 / update 22 / add 14 / change 9 / clean 6 / revoke 4 / clear 3 / auth 3 / …`——**全是写操作**，
成功响应结构上没有载荷；三个看着像取值的裸站点（`testChannel` / `dataScope` / `verifyTotp`）
读实现后确认只消费"成/败"。反向数读取类动词
（`get|list|query|select|check|is|have|count|fetch|load`）：**123 处声明、0 处裸返回**。
结论：那条棘轮要爬的 132 格是纯文本改动、零信号，而真正的约定（reader 必须写载荷类型）
今天本来就踩着，只是没有锁。按前言 ⑯(c) 的纪律，判据改成它真正约束的那件事：

新守卫 `src/api/ajaxResultType.guard.test.ts`（7 条用例）：

1. reader 声明的正文里出现裸 `Promise<AjaxResult>` / `Promise<TableDataInfo>` ⇒ 违规（真实树 0 处）。
   含 `cachedApi` 包装形状——外层 `export const` 无注解、内层箭头才带返回类型，
   这正是 `getConfigKey` 的真实形状，只扫 `export function` 会漏。
2. `getConfigKey` 的结果绑定名不得被读 `.msg`（b86 §6 那个具体错误形状），两种绑定形状都认：
   `const res = await getConfigKey(…)` 与 `getConfigKey(…).then((response: …) => …)`。
3. 采集面自证：reader 声明 ≥100（实测 123）、其中带泛型 ≥60（实测 68）、
   `src/api` 生产 `.ts` ≥50、`src` 下 `.vue` ≥100 且 `views/system/user/index.vue` 必须在面里。
4. 真实树正控：两处消费点必须真在读 `data`，且**锚到赋值目标**
   （`initPassword.value = response.data`、`applyPlatformSideTheme(res?.data)`）——
   原先按 `response.data` 计数会撞上同文件其它同名绑定（实测 4 处），期望值就成了自己的算术错误。
5. 逐文件掩码长度不变式（共用 `e2eSuiteScanKit::muteNonCode`，行号可信的前提）。
6. 合成双向 10 组：裸 getter / 裸 TableDataInfo / `cachedApi` 内层裸 ⇒ 必须被抓；
   带泛型、写操作裸返回、注释与字符串里的反例 ⇒ 必须不被抓。
   "写操作裸返回必须不报"这一条就是把第一步的测量结果签进判据——
   否则下一次有人加 `delXxx(): Promise<AjaxResult>` 就红在无关处，照着提示补 `<unknown>`
   等于把事实签成与判据一致。
7. 差异法活性：往真实 `src/api/system/config.ts` 末尾（内存里）追加一条裸 getter，命中数必须 +1，
   且插入前必须是 0。

**第二步是盘上变异，它抓到的不是判据结论、而是判据自己的采集面**：
把 `views/system/user/index.vue:965` 的 `response.data` 改回 `response.msg` 后 **msg 腿照常绿**——
因为 `srcFiles` 用的是 `collectTs(SRC_DIR)`，只收 `.ts`，而所有真实消费点都在 `.vue` 里。
这与前言 ⑬/⑥"锁的输入非空且形状对"是同一件事：**新写的判据，其采集面必须先假设有洞**。
修法是 `collectSources(dir, ['.ts', '.vue'])`，并把"视图必须在这条腿的面里"写成断言。

两次变异各自独立转红、另一条腿保持绿（腿的独立性也是判据的一部分）：

| 变异 | 结果 |
|---|---|
| `getConfigKey` 退回裸 `Promise<AjaxResult>` | reader 腿 + 声明侧正控 + 差异法活性前置（"真实树这一条必须先是 0"）三条同时红；msg 腿 0 红 |
| `response.data` 退回 `response.msg` | msg 腿 + 消费点正控两条红；reader 腿 0 红 |

msg 腿的失败文案点名到行：`src/views/system/user/index.vue:965 response.msg`。
两处还原后 `diff -q` 逐字节一致（mtime 陷阱见 §5，`eslint` 对新文件 EXIT=0）。

## 5. 收 b86 N-3 + N-7：行内动作面的分母取自基线；还原变异要把 mtime 一起还原

### 5.1 为什么不是"造 17 页夹具"

b86 §10 把"动作数变小"做成了可归因的提示，但提示不判红。本批要解决的是它剩下的那一半：
**"数据没了"与"覆盖率变好"在同一个数上同形**。原方案（N-3）写的是
"让夹具保证该行集合恒非空，或把这些动作从分母移出并登记"。
先量的结果是：最新断面 56 页里 **17 页本轮 0 行**（`/user/profile/*` 8 页、`/system/report/*`、
`/system/webHook/*`、`/monitor/cache`、`/tool/pat`、`/system/oauth/client` 等）。
逐页造夹具 = 17 套建/删/清理谓词 + 每套的残留纪律，且其中多数页面本来就不该由 e2e 造数据
（profile 页的行数由用户自己的资产决定）。所以选了第三条路，它同时满足 N-3 的两个选项的意图：

- **分母固定取基线记录过的行内动作数**（`rowPerRoute[path].t`），分子取本轮覆盖数并按基线 `t` 封顶。
  于是"该页本轮 0 行"必然让 `rowSurfaceCoverage` 下降，而"给这页补数据或用例"能让它升回去。
- 动作没有消失、只是没数据可测的那些页，**留在分母里当欠账**（不是"移出分母"），
  因为这正是"这条动作没被测"的事实；把它摘掉就等于把判据改掉。

判据形状落在两个纯函数 + 一条口径闸，`--gate` 与 `--update-baseline` 共用同一比较式：

| 件 | 作用 |
|---|---|
| `rowSurface(baseRows, curRows)` | 返回 `{ratio, total, covered, shrunk}`；基线明细缺失/空对象/条目 `t` 非数值 ⇒ `null`（**不可比**，不得读成"没退步"） |
| `rowRatchetRegressions(base, curRows)` | 两条腿：相对超容差 **且** 净少动作数 ≥ `ROW_SURFACE_MIN_LOST_ACTIONS` 才判红；未达下限的缩水进 `notices`，`--gate` 判红与判绿两条路都打印（留痕不静默）；退步文案逐页点名并分开成因——本轮 0 行 ⇒"需要配数据夹具或用例"，仍有行 ⇒"控件被删或用例文案变了" |
| `baselineShapeGaps(base, curRows)` | 口径闸：缺 `rowPerRoute` / `rowSurfaceCoverage` / **参数与本常量不一致**，与原有两栏合并成一份名单，排在内容闸之前（前言 ⑨） |
| 基线写入 | `rowPerRoute`（含 `r`/`e`，只为失败文案能说出原因）+ `rowSurfaceCoverage` + `rowSurfaceMinLostActions` |

**为什么必须有第二条绝对腿**：本轮实测分母只有 **59 个行内动作**（`rowPerRoute` 56 页里 24 页
扫得到行内动作、Σt=59 / Σc=59；其余 32 页本轮一个行内动作都没扫到，其中 17 页是
"表头在、本轮 0 行"的那一类），1pp 容差 ≈ 0.6 个动作 ⇒ 单看相对容差，
"某页少掉一个按钮"就足以判红，而那由整数访问次数决定，不是回归。这正是前言 ⑱ 在
`request-storm` 上立过的同一族（"近零量上的相对容差是噪声放大器"），
所以参数进基线、由代码常量逐条核（换判据必须与重生成基线同批）。

### 5.1b 这条判据的第一次真实树运行，是它的自检把自己拦下来的

`--selftest` 里那组"真实基线正控"（读已提交的 `action-inventory-baseline.json`，不启浏览器）
上线第一次跑就 EXIT=1：

```
✅ [OK] 基线参数与本常量不一致 ⇒ 拒绝比对并点名两个数
✅ [OK] 真实基线自证：rowPerRoute 56 页 / Σt=59 / Σc=59 / 参数=undefined
❌ 已提交基线缺/不匹配 rowSurfaceMinLostActions（实测 undefined）⇒ 判据换形必须与重生成基线同批
```

——完全正确：那份基线是本批**加这条参数之前**那一轮 `--update-baseline` 落的盘。
如果只写合成用例、不读真实基线，这次漏改会一路绿到下一次 `--gate` 才发现，
而那时人的第一反应会是"判据坏了"。同一族还有第二条正控：
**基线记的 `rowSurfaceCoverage` 必须等于按自己明细重算的 `Σc/Σt`**（手改过数字的基线在这里出声）。

第一次口径迁移的实测（b86 产物重建后跑）：

```
[inventory] 完成：406 个动作 / 覆盖 406（100.0%） / 点击证据 338（83.3%）
⚠️ 旧格式基线（缺 rowPerRoute）⇒ 本次按口径迁移落盘，其余比对结果：无其他差异
[inventory] ✅ 基线已更新（覆盖 100.0%）
```

自检总数：`SYNTH_OK … + 行内动作面分母 6 条双向 + 不可比通道 3 条 + 两条腿 3 条 +
参数对账 1 条 + 已提交基线真实树正控 3 条`（条数全部由脚本自打，文档不抄——前言 ⑮ 的自曝口径）。
刻意**不**做成"0 行即 UNRUN"：那等于让绿红由数据态决定（前言 ④），而且今天 32 页 0 行会装出
一个"每轮必红直到有人造夹具"的闸，结局是被人去改阈值。棘轮只许升，方向本身就写在数上。

### 5.2 N-7 的配方落地：mtime 型陈旧判据的两条腿

本批对 `src/api/system/config.ts` 与 `src/views/system/user/index.vue` 做了盘上变异并逐字节还原，
还原后第一次跑批即 `[FATAL] 产物陈旧：… 首推 src\views\system\user\index.vue（比产物新 152.9 分钟）`——
字节完全一致，动的是 mtime。`cp` 式还原只还原内容不还原时间，这是 mtime 型判据的固有形状。
处置与结论都写进了 RUN-RECIPE §3.99，要点三条：

1. 还原前 `stat -c %y` 记下、还原后 `touch -d` 复原；忘了记就重建产物。
2. `vite.config.ts:84/100` 把 `__BUILD_TIME__` 打进入口 chunk ⇒ **每次重建入口 chunk 必然换名**，
   换名不是"生产码变了"的证据。本轮重建实测 23 个产物文件：15 个逐字节相同、
   5 个同路径不同（`index.html`、`sw.js`、`sw.js.gz`、`sw.js.map`、加一份 gzip 兄弟）、
   入口 chunk 由 `index-BbQUmCHI.js` 换成 `index-D_oybsWy.js`（+ 其 `.gz`/`.map`）。
3. 反向取证：段首预检打的"新鲜且服务一致"本身就是"该轮全部 `src/**` 的 mtime 早于那次构建"的证据，
   可事后坐实"某轮跑批测的是哪一份码"——b86 §16 用它反证过 §4/§6 的改动早于 17:02Z 那次构建
   （否则七个模块的定点复跑会在预检处当场 `[FATAL]`，一个都跑不起来）。

### 5.3 收口期这条新棘轮**自己**被判成环境耦合：读数改成轮询到落定

收口期连跑两把 `--update-baseline`（同一份产物、同一份运行库），
`/system/msg/channel` 一把读成 **0 行 / 7 动作**、另一把读成 **3 行 / 12 动作**
⇒ `rowPerRoute` 的分母取到 **56** 与 **59** 两个值。这是门禁表前言 ④ 明令禁止的形态，
而且比一般情形更糟：这个数喂给"只许升"的棘轮。

排除产品侧的取证（一次性诊断，跑完即删）：新会话进该页 ⇒
`GET /system/msg/channel/list?pageNum=1&pageSize=10` ⇒ `{"code":200,"total":3,"rows":[站内信, 邮件渠道, dbg渠道]}`，
DOM 侧 `rows=3`、空态文本为空 ⇒ 服务端与页面都正常，**坏的是采样时机**。
根因就一行：`goto(..., { waitUntil: 'domcontentloaded' })` 之后
**固定 `sleep(1400)` 再采样**——列表慢于 1.4 秒时读到的是 el-table 的"暂无数据"。

落法（一律"构造/等到该状态"，不放宽基线）：

| 件 | 内容 |
|---|---|
| 纯函数 `settleVerdict(samples)` | 连续两次 `(rows, loading)` 相同**且** `loading === false` ⇒ 落定；**真空表判落定**（合法的 0 行不得当成"没读完"）；遮罩不消失 ⇒ 未落定并指遮罩 |
| `waitTableSettled(page, 8000, 250)` | 每 250ms 采一次，上限 8 秒；`{settled, ms, reason}` 三个量都写进逐页凭证（b79 那条"把落定耗时写进凭证"的同一手法） |
| 口径闸位置 | 未落定的页 ⇒ `[FATAL] n/56 页表格读数未落定 ⇒ 本轮行内动作面不作数` + **EXIT=2（UNRUN）**，且排在任何内容比对之前（前言 ⑨：报 1 会把人支使去改阈值） |
| 页内下限 | `sleep(1400)` 改成 `sleep(600)`（只当"SPA 首屏挂载"的下限），读数完全交给上面的轮询 |

换尺的**副作用必须一起收**：新尺在同一页多扫出 5 个动作 ⇒ `totalBacklog 46 → 50`，
旧尺写下的基线于是把"扫出了更多面"判成退步、拒绝落盘。这不是退步，是旧尺量不出新面，
而那份被瞬时读数写脏的基线已经不能当比对基准。所以补上口径戳
`INVENTORY_SAMPLING = 'settled-poll-v1'`：写进基线、`baselineShapeGaps` 缺戳即点名 `sampling`、
`--gate` 走 UNRUN、`--update-baseline` 走口径迁移（与 `endpoint-coverage` 的 `metric`、
`request-storm` 的参数栏同一条纪律：**换判据必须与重生成基线同批**）。
自检随之补 `+ 表格读数落定 6 条双向（含两个正控）+ 生效路径反查 2 条`，
并把"已提交基线真实树正控"的条数从写死的 `3 条` 改成 `realCtl` 计数器派生
（写死的数字再加一条控制就变成假账——b84 那条自曝的同一族）。

变异证伪（落在被真正执行的那份文件上，§3.99 的 mtime 纪律）：把 `waitTableSettled`
的上限从 8000 改成 **0** ⇒ `--gate` **EXIT=2** 并逐页点名
`[FATAL] 56/56 页表格读数未落定 ⇒ …：/index(采样不足, 1ms) /dashboard(采样不足, 0ms) …`；
还原后 `diff -q` 逐字节一致、`stat -c %y` 复原，`--selftest` 与 `--gate` 双双回到 EXIT=0。

**落定后的终值**（替换本节此前所有按旧尺取的法子）：
56/56 页落定（最慢 `/tool/swagger` 1593ms）、`Σt=59 / Σc=59`、24 页有行内动作、
`totalActions 400 / backlog 50 / stateLocked 22`、行内动作面 100.0% ≥ 基线 100.0%、`--gate` EXIT=0。

## 6. 项 6（本批追加）：四份登记表把同一句纪律写了四遍、四个严格度 —— 收成一条共用判据

顺着"还有什么方法提升质量"这条追问盘登记表时量出来的：AGENTS 里那句
"登记表必须逐条自足（`同上` 类跨条目指代等于没登记）"在**四份表**上各有一份实现，严格度互不相同：

| 登记表 | 原先的口径 | 漏洞 |
|---|---|---|
| `endpoint-coverage-reasons.json`（106 条） | `why.includes('同上')` + 非空 | 不判长度；`见上条…` 这类换词指代漏网 |
| `oper-log-allowlist.json`（84 条） | 只判 `length >= 10` | **完全不判指代** |
| `backend-log-allowlist.json`（21 条） | 只判 `length >= 10` | 同上 |
| `click-failure-allowlist.json`（1 条） | 指代只在"整条 `why` 恰好等于 `同上`/`same`/`ditto`/`见上`/`见下`"时才算，另判 `length >= 12` | 只有"整条理由恰好等于『同上』"才算 —— **"同上一条同一判据，只是端点不同"这种更常见的写法漏网** |

也就是说"同一句话被写四遍"在这里不是风格问题，而是**最松的那一处把这条纪律实际关掉了**。
收成 `producer-kit.mjs` 的两个纯函数（②③ 单条自足性 + ④ 集合级重复文案），四处消费同一份：

- 单条：非空、**≥12 字符**（取四处的最严值，不因为共用而放松）、含 `同上/见上/见下/如上/如前/同前`
   anywhere、或以指代开头 ⇒ 违规；`same`/`ditto` 整串相等也算（沿用 click 的口径）。
- 集合级：同一份表内两条 `why` 逐字相同 ⇒ 装载即报。原先"重复文案组数 0"**只是 AGENTS 里的一次人工测量**，
  没有任何锁——下一批复制粘贴同一句话不会红。现在四处都有。
- 刻意不禁"参见"：`参见 M90 的 403/404 前后配对断言` 指向的是**测试用例**而不是另一条条目；
  把它一起 ban 掉，人会开始写短到没有信息量的理由。这一条配了正控（click 的 ⑫c、oper/backend 的
  "合法参见必须放行"）。

### 6.1 换上去就抓到一处真实缺陷，而且它以失效的形态存在着

`oper-log-allowlist.json` 里 `POST ^/system/backup/self-export$` 的理由原文以
**"同上一条同一判据的另一种审计形状"** 开头。它相邻的那一条（第 76 项）其实是
`POST ^/system/flow/demo/99999999/resubmit$`（M90 的 404 反证）——**指代早已指向另一个端点**，
正是这条规则预测的失效形状（"条目集合一变，指代就指向另一条理由"不是假设，是本批实测）。
修法是按 ⑯(c) 的纪律**改文本而不是加豁免**：把理由重写成自足的一段
（"本条覆盖的是无响应体那一支……另有逐字相同端点的一条登记走『已生成响应体』路径，两条互不替代"）。

盘查四份表的完整测量（换判据之前先量的，用来证明"新判据不会把存量洗红"）：

| 表 | 条数 | 短理由 | 指代 | 重复文案组 | 最短 `why` |
|---|---|---|---|---|---|
| oper | 84 | 0 | **1** | 0 | 30 |
| backend | 21 | 0 | 0 | 0 | 39 |
| endpoint | 106 | 0 | 0 | 0 | 25 |
| click | 1 | 0 | 0 | 0 | 326 |

⚠ 这张表的第一次尝试是**错的尺**：脚本按 `entries` / `reasons` 取条目，而
`endpoint-coverage-reasons.json` 其实是"以 `METHOD /path` 为键的扁平字典"⇒ 那一行报的是
`条目=0 短理由=0`，一条判据都没核对却打印得像"全部干净"。发现后改成按真实形状取数并加
`条数` 一列（前言 ⑥ 的同族：审计的"不得报 X"必须先证明 X 那行真的在采集面里）。

### 6.2 变异证伪打在真实表上，且带 mtime 还原

`selfContainedWhyViolation` 的四处生效路径都用真表证过一遍——把 `oper-log-allowlist.json`
第 76 项的理由临时改成"同上一条同一判据的另一种形状，只是端点不同"：

```
Error: entries[76].why：why 含"同上/见上/如上/如前"这类跨条目指代：条目集合一变，它就指向另一条理由
MUT_EXIT=1 → RESTORED_BYTE_EXACT_MTIME_KEPT
```

还原按 §3.99 的新纪律做：改前先 `stat -c %y` 记下 mtime，`cp` 还原后 `touch -d` 复原，
再 `diff -q` 证逐字节一致——本轮不再出现"内容没变却被新鲜度闸判陈旧"的连带修复。

### 6.3 自检条数（四处共用一份实现后各自的增量）

| 判据 | b86 末 | b87 收口 | 新增的形状 |
|---|---|---|---|
| `oper-log-audit --selftest` | 33 | **39** | 三条指代/短理由 + 集合级重复 + "参见某用例必须放行"正控 + 真表装载正控；另把 5 条坏形状用例升级为**断言抛出的话里点名哪个字段** |
| `backend-log-audit --selftest` | 68 | **76** | 同上四件 + "挂了 producer 锚点的真条目必须都验得过" |
| `endpoint-coverage --selftest` | 53 | **65** | 短理由/`见上条` 必红 + "参见某测试"正控 + 违规说明单独成表（`missingWhy`，打印时不再把"理由不合格"说成"无登记"） |
| `click-failure-audit --selftest` | 27 | **29** | ⑫b 共用文案必红 + ⑫c 反证（键不同、理由不同 ⇒ 不得误伤） |

顺带修掉两处"自检自己"的坑（都属于 ⑩"崩掉同样非零，但『红在哪条』这条信息丢了"）：
`oper-log-audit` 原先把 `url/error/msg` 三个正则合在一条 `try` 里，坏 `msg` 正则抛的是
"entries[0] 的正则不合法"，用例无法区分是哪一支坏 ⇒ 改为逐字段编译并**在文案里点名 `.msg`**；
坏形状夹具的理由原先统一写"理由足够长足够长"（8 字符），在新下限下会被 `.why` 抢先抛出，
于是"方法表外"这条用例其实没在检验 `.method` —— 改成自足长句 + 断言错误文案含 `.method`。
另外一处 Windows 实况：用例名里带引号时按名字落临时文件直接 `ENOENT` ⇒ 改用序号命名。

## 7. 项 7（本批追加）：把 b86 §12 那次人工悬挂取证做成每批自动跑的锁

顺着"分析是否有悬挂提交问题"这条追问盘了一遍三个仓（只读，不带 `--lost-found`）：

| 仓 | 不可达提交 | 与 b86 §12 的关系 |
|---|---|---|
| 根仓 | 0 | — |
| `stepby-axum` | 0 | — |
| `stepby-vue` | **13** | 数量与 b86 记的同为 13 |

⚠ "同为 13"**不足以**证明"没有新的"——b86 §12 的台账里**一个 SHA 都没记**，
所以今天无法做集合差（第一次尝试用 `grep -oE "[0-9a-f]{40}"` 从台账抽 SHA，得到 **0 条**，
`comm` 拿着空参考集把 13 枚全报成"新增"——这正是前言 ⑥ 立的"否定面必须先证明 X 那行真在采集面里"，
这次撞在我自己的审计脚本上）。可用的间接证据是时间：13 枚的作者时间全部落在
`2026-10-20 16:06 → 2026-10-22 20:02`，而 b86 之后没有再执行过任何 `git commit`
⇒ 本批没产生新悬挂。这条推理成立但**不可复跑**，所以把它做成载体：

新增 `scripts/dangling_audit.py`（三仓只读集合差）：

- **基线** `docs/optimization/dangling-audit-baseline.json` 记录"已做过内容回查、确认无内容缺失"的
  13 枚（SHA + 作者时间 + subject + `ancestorOfHead`），从此"有没有新的"是集合差而不是数数。
- **可达性一律 `--branches --tags`，绝不用 `--all`**（b86 的正控自曝：`--all` 含 `refs/stash`
  ⇒ "从未提交"看起来"已着落"）。这一条不是注释里的告诫，而是自检里的夹具（见下）。
- **只读**：不带 `--lost-found`（那会往 `.git/lost-found/` 写派生文件，b86 实测写过 17 + 9 个）。
- **判红只在一件事上**：出现基线之外的新不可达提交 ⇒ 必须重做 b86 §12 那套分层回查。
  基线里的枚数消失（被 gc）只打 ℹ 并说明"清理不可逆、须人工裁定后另行登记"（b86 N-5）。
- **正控与结论同行**：本轮断面三仓分别打印枚数；若基线记了非空集合而本轮三仓全空 ⇒ **红**
  （"都清理干净了"与"fsck 输出口径变了"必须可区分，前言 ⑧ 的同族）。
- **不判"内容有没有丢"**：那是 b86 的人工结论，判它要拿 13 枚的整份 diff 对全树做归一化匹配，
  而前三层尺都被证伪过（133 文件 / 602 行 / 70 行）——本脚本的边界是
  "集合没变大 ⇒ 不需要重做那次回查"，不是"重新做一次回查"。

`--selftest` 上线时 7 条双向（收口期补到 **12 条**，见 §10.9；条数一律由脚本自打）在**临时仓库**里造 A/B 夹具：
A = 内容从未提交（必须不在 `--branches --tags` 的可达集里）、B = 同一内容随后提交（必须在树里找得到）、
再 `update-ref refs/stash A` 之后**必须**出现"`--all` 把 A 算进参考集合而 `--branches --tags` 没有"
——这一条就是 b86 那次假绿的直接复现与永久反证；另有一条"若 `--all` 与 `--branches` 无差异 ⇒
说明夹具没造出来"的**失效检测**（反脆弱的反脆弱）。真仓探测断言三仓都取得到集合、
且 `stepby-vue` 至少数到 1 枚（数不到就是采集面腐化，不得读成"清理干净了"）。

### 7.1 载体与"CI 为什么故意不接"

`run-gates.py` 加了两条：`dangsynth`（`--selftest`）与 `dangaudit`（本体），实测
`PASS 2 / FAIL 0 / UNRUN 0（11s）`，常驻电池从 65 把变 **67 把**。
**`ci.yml` 故意不加**：CI 是新克隆，`.git/objects` 里根本不含本机这些不可达对象 ⇒
集合差与真实树探测在那边都无意义（甚至会把"fresh clone 没有悬挂"读成异常）。
这条边界写在这里而不是藏在代码注释里，按"生效状态必须说清"的口径：
**真正会执行它的载体只有本地电池**（根仓无 remote，CI 从未在任何平台跑过）。

### 7.2 变异证伪打在真基线上

从基线里摘掉一枚 `ff0e5b8`（模拟"新出现的悬挂"）⇒ 本体判红并点名：

```
❌ 判红：
  · stepby-vue：新增 1 枚不可达提交 ⇒ 必须逐条回查内容有没有着落：
    · ff0e5b8 2026-10-21T07:27:29+08:00 WIP on main: 809ea13 docs(e2e): 补 EP 弹窗/下拉定位坑与筛选类正反夹具模板（批八十）
MUT_EXIT=1
```

还原按 §3.99 的新纪律：`cp` 回原文件 + `touch -d` 复原 mtime + `diff -q` 证逐字节一致。

## 8. 项 8（追问"还有没有更好的方案"时盘出的一处**活的类型谎报**，本批已改码）

顺着 b86 §6 那条"生效值在 data、msg 恒是文案"再往反方向问一句：
**后端有没有把载荷放进 `msg` 的端点？**（那是 §6 的镜像缺陷：前端声明了 `data: T`，
真值却在 `msg` 里，读 `data` 的新消费点会静默拿到 `undefined`。）

实测（只读，`grep` 全 `stepby-axum/src`）：

| 量 | 数 | 说明 |
|---|---|---|
| `AjaxResult::success_msg(` 调用点 | **118** | 除一处外全部是 `&tr!("msg.…")` 或字面文案 ⇒ 这一族设计上就是"只出提示、不出载荷" |
| 其中参数是**运行时变量**的 | **1** | `src/ai/handler.rs:230` `test_config`：`let msg = state.ai_config_service.test_connectivity().await?;` ⇒ 连通性摘要**写在 `msg` 里** |
| 对应前端声明 | `src/api/system/aiConfig.ts:41` | `testAiConfig(): Promise<AjaxResult<string>>` ——**声明 `data` 是 string** |
| 后端返回类型 | `AjaxResult<serde_json::Value>` | 但 `success_msg` 不填 `data`（`response.rs:42`），响应里 `data` 被 `skip_serializing_if` 省掉 |
| 真实消费点 | `src/views/system/aiConfig/index.vue:170` | `ElMessage.success(...)` 取的是 `res.msg`（带译文兜底）⇒ **今天读的是 `msg`，行为正确** |

所以这不是"正在坏的 bug"，而是一处**活的类型谎报**：TS 说 data 有 string，服务端说不可能有。
今天对的人靠的是读实现，不是靠类型——下一个照着 `AjaxResult<string>` 写 `res.data` 的人
会拿到 `undefined` 且编译通过，正是 §6 的镜像形状。

### 8.1 落地形态，以及"这一节为什么改了两次口"

本节原先写的是"本批只立案不动码"，理由也记在原稿里（当时 `_deep_b87_full.log` 正跑在
20:1x 重建的产物上，改 `src/**` 会让那 50+ 分钟的逐条判定行不再是本批结论）。
**这个理由后来被 §9 作废了**：同一批里的项 9（只读页占位 API）落到 `src/composables` 与 8 个视图，
本来就必须重建产物并重跑全量轮——§8 自己立的条件（"必须落在本来就要重建产物并重跑全量轮的那一批"）
在本批内成立，所以谎报**在同批改掉**而不是留给下批。

采用修法 A（改前端声明，最小且不改变线上响应形状）：

```ts
// src/api/system/aiConfig.ts
// 连通性测试（独立 15s 超时）：后端这一支是 `AjaxResult::success_msg(&摘要)` ⇒
// 摘要在 **msg**、`data` 结构上缺席，所以载荷类型写 `void`（写 `string` 是在教调用点读 `.data`，
// 而那条路永远 undefined）。台账 b87 §8 取证。
export function testAiConfig(): Promise<AjaxResult<void>> {
```

修法 B（连通性摘要改置 `data`）没做，理由记在这儿备查：它会改响应形状，必须同步动
e2e 判据与 `PROTECTED_ROUTES` 侧断言，而"摘要放 msg"在 117 处里是一致的既有口径——
为一个端点破一致口径不是收敛。`AjaxResult<void>` 有先例（`src/api/tool/reportBoard.ts:96`
`deleteBoard(): Promise<AjaxResult<void>>`），不是为这一处发明的形状。

### 8.2 把"这一族还有几处"盘成一次跨语言对账（结果：谎报 0 处，但先误报了一次）

单个端点是人工读出来的，问"还有没有同类"必须做对账。取向：TS 侧取**声明了具体载荷类型**的
`Promise<AjaxResult<T>>`（`T ∉ {unknown, void, never}`），Rust 侧从 `router/*.rs` 的
`.route("<路径>", get(a).post(b))` 解出 `(方法, 路径) → handler`，再按 handler 正文判
"成功路径是否只走 `success_msg`"。

| 量 | 数 | 备注 |
|---|---|---|
| TS 侧带具体泛型的站点 | **34** | 修掉 `testAiConfig` 之后仍在面内 34 处（它自己因改成 `void` 而退出判据面） |
| 解析到唯一 handler | **34/34** | 这一列就是"输入没坏"的正控：`route/*.rs` 解出 **380** 条路由，按 `(文件, 函数名)` 收 **4288** 段正文 |
| 判为谎报（后端只出 `msg`、前端声明具体载荷） | **0** | §8 那一处已不在面内，即本批改动的自证 |
| 需人工归属的歧义 | **1** | `getAiConfig` 经 `use` 注册成裸 `handler::get_config`，同名函数 3 处 ⇒ 人工读 `src/ai/handler.rs:206` 确认是 `AjaxResult::success(masked())`，载荷真实 |

**自曝（第一版扫描器报的那 1 处是误报，而且误报得很有迷惑性）**：把 handler 正文按**裸函数名**
收进字典时，`ai::handler::test_config` 与 `upload_config_handler::test_config` 撞名，
字典里留下先扫到的那一条 ⇒ 判据把 `testUploadConfig(): Promise<AjaxResult<string>>` 报成谎报，
而它对应的真实正文是 `Ok(AjaxResult::success(message))`——载荷**确实存在**，声明是对的。
改成以 `(文件, 函数名)` 为键 + 用注册表里的**模块路径**过滤候选文件之后，误报消失、真值 0。
这与前言 ⑬（"锁的输入非空且形状对"与"锁的结论对"是两件事）、⑯（"判据读的必须是全文与事实，
不是名字"）同族：**按名字建索引就是按"我以为唯一"建索引**。

### 8.3 还缺的那把锁（N-6 收窄，不在本批建）

上面的对账脚本今天只是**一次性取证**：没有载体、没有自检、没有反证面，
按"写了没接线=没写"不得算锁。落地时必须先解决三件本批实测到的事——
① 正文索引必须 `(文件, 函数名)` + 模块路径归属（§8.2 的误报根因）；
② 条件型端点（某条早退分支只出文案、正常分支出 `data`，如 `monitor_cache_handler.rs:478`）
**不得**报：判据要看**全部**成功路径，而不是"存在一条 success_msg"；
③ 前端 URL 是模板串（`` `/system/x/${id}` ``），与 axum 的 `{id}` 形态必须归一到同一通配符再配对
——本批靠 `${...}`/`{...}` 双替换做到 34/34，这一步没做就会全量未匹配，
而"未匹配"必须**响亮**（计数为 0 时拒绝判据），不得被读成"没有谎报"。

## 9. 项 9（本批追加）：只读页向 `useCrudTable` 注入的 25 处占位 API 清零

起因是等权威轮时的只读排查（用户口径"不允许占位、TODO、假功能"）。先扫 Rust 侧，结论是**零发现**，
但每条都带取证方式（没有方式的"零"不算数）：

| 扫什么 | 数 | 取证 |
|---|---|---|
| `todo!(` / `unimplemented!(` | **0** | 全 `stepby-axum/src` + `governance/src` + `migration/src` |
| `TODO/FIXME/XXX/HACK` 注释 | 追述 **2** / 未决 **0** | `common/error.rs:104`（"原 TODO(M-3) 已随 SeaORM 1.1 落地"）、`service/sys_flow_service.rs:2915`（"M2 遗留 TODO 闭环"）——两句都是**已闭环的记史**，不是待办 |
| `dbg!` | **1**，且在测试里 | `utils/ip_location.rs:361` 落在 `#[cfg(test)]` 之后（按属性行切生产视图后为 0） |
| `println!/eprintln!` 生产视图 | **0** | 16 处全在 `src/bin/`（CLI 的正常输出通道）与 `integration_tests/` |
| `unreachable!` 生产视图 | **28** | 2 处是穷尽 match 且**故意**编译期钳住（`initialize/mod.rs:462/467` `CacheMode::Auto => unreachable!("resolve_mode 已裁决")`，无兜底臂）；其余 26 处形如 `_ => unreachable!("unknown backend")` ⇒ 见 N-7，**本批未定性** |
| 前端 `Promise.resolve(空)` / 空函数 / 硬编码能力位 | 桩 **25**（本节）+ `requestUpload() {}` 1 处（**正当**：EP `el-upload` 的 `:http-request` 覆盖位，注释写明"覆盖默认上传行为"，真实上传走 `uploadAvatar`） | 全 `src`（排除 `*.test.ts`） |

前端这 25 处是**真占位**，而且形态比 Rust 那侧更值得动：

| 量 | 数 | 取证方式 |
|---|---|---|
| `xApi: () => Promise.resolve({})` 桩站点 | **25** | 全 `src` 逐文件正则 |
| 涉及文件 | **8** | `monitor/{frontendError,logininfor,online,operlog}`、`system/{auditChange,backup,file,notice-center}` |
| 组合子契约里本已可选的槽位 | `getApi?` / `addApi?` / `updateApi?` | `src/composables/useCrudTable.ts:38-43`（并由 `hasFormApis` + 只读返回值重载双重表达） |
| 当时唯一必填的槽位 | `deleteApi`（第 45 行）、`deleteTipKey`（第 55 行） | "必填"把桩写进了生产码——`notice-center` 改动前第 297 行的原话就是"**deleteApi 为契约占位（deleteTipKey 必填约束）**"（该句随本批删除） |

**关键一问是"这些桩今天会不会被点到"**——会就是假功能，结构上不可达就只是死重量。
逐页取解构名单（`const { … } = useCrudTable`）：

| 页面 | 解构了表单/删除族？ | 结论 |
|---|---|---|
| frontendError / logininfor / operlog / backup | 只解构 `handleDelete`，且 `deleteApi` 是**真实** API | 删除链路真实，桩只在表单三件套 |
| online / auditChange / file / notice-center | **均未解构**组合子的 `handleDelete` | `deleteApi` 桩不可达；删除另有真实链路（`file` 页第 367 行本地 `handleDelete` 调 `deleteFile`，`online` 第 281 行走 `forceLogout`） |
| 8 页合计 | `handleAdd`/`handleUpdate`/`submitForm` 被解构的页数 = **0** | 表单桩不可达 |

⇒ 不是"用户已点到的假功能"，而是**下一个改动会被桩骗过去**：谁往这类页面加一个"新增/删除"按钮
并接上组合子处理器，`Promise.resolve({})` 会让请求"成功"、列表不刷新、toast 报"操作成功"，
真机与判据同时全绿。"两种相反状态同时判绿"正是前言 ⑭ 立案的形状。

### 9.1 四处改动（一次做完，不留半截）

1. `useCrudTable.ts`：`deleteApi` / `deleteTipKey` 改为可选（`?`），并把四个流程入口的
   **静默 return** 换成 `reportMissingCapability()` → `modal.msgError(t('common.crudCapabilityMissing'))`：
   `handleAdd`（原 `if (!hasFormApis) return`）、`handleUpdate`（原 `if (!getApi) return`）、
   `submitForm`（原 `if (!addApi || !updateApi) return`）、`handleDelete`（原先**根本没有**这一支）。
   动这一支的判据是"缺能力时静默 = 与按钮失灵同形"；安全性由实测保证：
   **解构了表单族却缺对应 API 注入的页面 = 0 处** ⇒ 今天不可能产生新报错。
2. 删除 25 处桩 + 4 处随之失去意义的 `deleteTipKey` + `notice-center` 那句"契约占位"注释，
   合计落盘 **30 行**；`src` 内 `Promise.resolve({})` 由 **25 → 0**。
3. i18n 双语各加一键 `common.crudCapabilityMissing`（zh 紧跟 `noPermission`、en 同行号），
   由 `src/i18n/i18n-keys.test.ts` 的双语键集对等锁钉住。
4. 新守卫 `src/composables/useCrudTable.stubApi.guard.test.ts`（6 条）：真实树 0 处 +
   采集面自证（`src` **500** 个文件 / 调用 `useCrudTable` **34** 个 / 8 个本批改过的页面必须进面）+
   四种桩形状（含**被 prettier 折成一行**的对象字面量）+ 七条反例（真实 API、跨行真实 API、
   必填的 `defaultForm: () => ({})`、非槽位、注释、字符串、换行分隔的接口形）+
   逐文件差异法活性（每个调用点文件末尾插桩，命中必须恰好 +1）+ 组合子侧的
   "1 定义 + 4 调用 = 5"与两个可选标记的正文锁。

### 9.2 合成用例先把自己的判据打回原形（行锚定 = 假阴性）

第一版扫描器按**行首**匹配槽位名。写合成用例时给的是单行对象字面量
`useCrudTable<Post>({ listApi: listPost, getApi: () => Promise.resolve({}) })`，
③ 与 ⑤ 双双 FAILED（`0 → 0`）——**不是用例写错了，是判据有假阴性**：
prettier 完全可能把短对象折成一行，那种形状里的桩结构上抓不到。
改成**字符级取值扫描**：从槽位冒号后按括号深度推进，深度 0 遇 `,`/`}`/`)` 收尾；
另加一条"换行且下一行看起来是另一个属性"的止步（`useCrudTable.ts` 自己的接口就用换行分隔属性，
不止步会把后面几行的 `() => ({})` 粘进前一个槽位 ⇒ 反过来变误报）。
④ 里因此补了一条专门钉"扫描器贪吃"的反例（把 `defaultForm: () => ({})` 放在**后面的**属性上）。

变异证伪（打在**被真正执行**的那份文件上，用 §3.99 的 mtime 纪律）：把
`getApi: () => Promise.resolve({})` 塞回 `system/backup/index.vue` ⇒
① FAILED 并点名 `src/views/system/backup/index.vue:237`；还原后 `diff -q` 逐字节一致、
`stat -c %y` 恢复到变异前那一刻，守卫复绿。

### 9.3 顺带清掉的两条既有 lint 警告

`npx eslint .` 全仓原本是 **0 errors / 3 warnings**，三条全是 `no-console`
（规则只放行 `warn`/`error`），来源都是"守卫自己打印采集面条数"这一族：
`e2eCwdPath.guard.test.ts`（b83）、`ajaxResultType.guard.test.ts`（本批项 4）与新守卫。
按规则自己的允许清单改用 `console.warn` 打印（文案一字未动，仍由脚本自打），
现在全仓 **0 errors / 0 warnings**。这不是风格洁癖：那两条是**既有**警告，
按"即使预先存在的问题也要一并优化修复"的口径属于本批该收的账。

### 9.4 这一族改动换来的两条运行侧凭证

- **产物新鲜度闸替本批挡了一次真事故**：改完 `src/**` 后启动 main 全量轮，入口预检当场
  `[FATAL] 产物陈旧：… 首推 src\\views\\system\\notice-center\\index.vue（比产物新 68.5 分钟）`
  并 EXIT=2（`_main_b87_full2.log.exit`），一条断言都没跑——这正是 b82 立这道闸要的结局
  （旧形态是"测的是改动之前的包却毫无提示"）。随后按 RUN-RECIPE §3.99 case 2 的顺序重建
  （`vite build --mode embedded` → 拷入 `frontend-dist`），入口 chunk 由
  `index-D_oybsWy.js`/5,801,481 变为 `index-eGCKEVx0.js`/5,800,900（**少 581 字节**，
  与"删 30 行生产码"同向），`build-freshness` 复跑 `✅ 产物新鲜且服务即产物`。
  顺带证伪了一条本批原先假设要动的事：dev 档的 :8080 **不需要重启**——`embedded_assets.rs:5,58`
  写明开发模式从文件系统 `frontend-dist/` 读，闸门按字节比对服务内容与磁盘产物即坐实。
- **三个 `.test.ts` 改 `console.warn` 不触发重建**：守卫文件不进包、也不进新鲜度采集面
  （`*.test.ts` 排除项），改完 `build-freshness` 仍绿——这正是该排除项存在的理由
  （否则每次跑 vitest 都被迫重构建，判据自己变成噪声源）。

### 9.5 改动前后的逐条判定行对账：30 行生产码删掉，1390 条结论一条没动

这是本节"桩结构上不可达"那个结论的**独立证据**（不靠解构名单的静态推理）：

| 轮 | 产物入口 chunk | 逐条判定行 | PASS / SKIP / FAIL | 耗时 |
|---|---|---|---|---|
| 改动前 `_deep_b87_full.log` | `index-D_oybsWy.js` / 5,801,481 | 1390 | 1358 / 32 / 0 | 3110.4s |
| 改动后 `_deep_b87_after.log` | `index-eGCKEVx0.js` / 5,800,900 | 1390 | 1358 / 32 / 0 | 3122.2s |

`node tests/e2e/deep-verdict-diff.mjs` 对这两份日志取逐条 verdict 差集：
**翻转 0、仅旧轮 0、仅新轮 0 ⇒ 完全一致**。
⚠ **这两轮是两个不同产物**（不是该工具横幅写的"同产物"），要证的正是
"这 30 行生产码的删除不改变任何判据结论"。把本批与上一批的四轮按产物指纹排开，
两两配对的含义就分得清（`__BUILD_TIME__` 被 vite 打进入口 chunk ⇒ 每次重建必换名，
所以"同一份码、不同产物"是本批的常态而不是意外）：

| 日志 | 入口 chunk | 字节 | 相对上一行的差异 |
|---|---|---|---|
| `_deep_b86_full2.log` | `index-CLQ4R0fg.js` | 5,801,481 | b86 收口轮（生产码 = b86 终态） |
| `_deep_b87_full.log` | `index-D_oybsWy.js` | 5,801,481 | **同码不同产物**（19:41Z 因 mtime 陷阱重建，`src/**` 一字未动） |
| `_deep_b87_after.log` | `index-eGCKEVx0.js` | 5,800,900 | **码与产物都不同**（本批项 9 的 30 行 + 项 8 的一处类型声明） |

于是两对差集各自隔离掉一个变量，且两对都是 0 翻转：

- **对 1（同码 / 跨产物）** `b86_full2` ↔ `b87_full`：1390 条逐条一致 ⇒ 判据不随"重新构建 + 换一台
  时刻的机器"漂——这一条比 b86 原先用的"同产物两轮"**更强**，因为它同时隔离了构建时刻；
- **对 2（改码 / 跨产物）** `b87_full` ↔ `b87_after`：1390 条逐条一致 ⇒ 项 9 删掉的桩与
  项 8 改掉的类型声明**没有改变任何一条结论**，与 §9 静态结论（"结构上不可达"）互为独立证据。

需求侧还有一条被这两轮同时坐实：改动后的轮子跑在 `build-freshness` 打印
`✅ 产物新鲜且服务即产物` 之后的那一刻，所以"测的是含改动的包"不是推断，是预检行自证。

## 10. 收口（全部数字取本批最终树上的实测，逐项给出处）

### 10.1 四路浏览器权威轮：改动后单轮，逐条求和与汇总行互证

| 套件 | 日志 | 窗口（UTC，数据集自证） | 逐条判定行 | 求和 | 汇总行 | `.exit` |
|---|---|---|---|---|---|---|
| deep-e2e 全量单轮 | `_deep_b87_after.log` | 21:01:50.973 → 21:53:59.511 | 1390 | 逐模块 92 段 `✅` 求和 = **1358**、`❌` = **0**；`⏭ SKIP` 行 **32** | `耗时: 3122.2s \| 模块: 92 \| 检查: ✅ 1358 / ❌ 0` | 0 |
| main 全量单轮 | `_main_b87_after.log` | 21:54:17.493 → 22:26:04.105（点击通道断面自证） | 1265 | `✅ PASS` **1257** + `⏭ SKIP` **8** + `❌ FAIL` **0** | `总计: 1265 通过: 1265 失败: 0 其中 SKIP: 8` | 0 |
| a11y 全站 | `_a11y_b87_after.log` | 收尾 22:32:06Z | 560 | 逐路由 **56 行**求和 = **560 / FAIL 0**（求和前剔除 `总计：` 同形行） | `总计：PASS=560 FAIL=0 RECORDS=560` | 0 |
| action-inventory | `_ai_b87_upd.log` + `actgate` | 207.2s | — | 56 页 / **400 动作** / 覆盖 **400（100.0%）** / 点击证据 **328（82.0%）** | `backlog 50 → 50`、`stateLocked 22 → 22`、行内动作面 **59/59**、`✅ 逐页明细与基线完全一致` | 0 |

三路判定行的**轮内自洽**（`PASS + FAIL + SKIP === 逐条判定行数`）同时由第二个来源对账：
`deep-e2e-reqstats.json` 的 `totalVerdictRows=1390 / modulesPlanned=modulesAttempted=92 / full=true`
与日志逐字段同数（两个来源同数才算数，单源自说自话不算——AGENTS 门禁表前言那条纪律）。

`main` 本轮与 b86 权威轮**逐数相同**（1265 / ❌0 / 8 SKIP），且 144 个功能逐条同数 ⇒
本批项 8、项 9 的前端改动对主套件零判据漂移，与 §9.5 那两对 `deep-verdict-diff`（各 0 翻转）互为三条独立证据。

### 10.2 SKIP 棘轮与基线同批重生成（三条通道，全部"先比后写"）

| 基线 | 本轮实测 | 写入动作与出处 |
|---|---|---|
| `deep-e2e-skip-baseline.json` | 32 == 基线 32（持平可写） | `--update-skip-baseline-from=tests/e2e/_logs/_deep_b87_after.log`，`note` 现指向**改动后**那一轮（此前停在 `_deep_b87_full.log`，即改动前断面） |
| `request-storm-baseline.json` | 230 键 / 总 7143 次 / 无退步 | `--update-baseline` 把断面刷到本轮（`21:01:50.973 .. 21:53:59.511`），复跑 `--gate` 打印"基线窗口 == 本轮窗口"并照常绿——写前先比、拒写退步，两条腿由 `stormVerdict` 同一份纯函数承担 |
| `endpoint-coverage-baseline.json` | 写路由 197 / 触达 106 种 / 未触达 **106 全签名**、`kind=todo` 欠账 **0**、基线 106 → 106 新增 0 | 已在 §5 之前用 `--operlog --update-baseline` 与本轮数据集同断面重生成（`assertFreshBaseline` 首跑拒过停在 b85 断面的旧基线） |
| `action-inventory-baseline.json` | `Σt=59` / `Σc=59` / `sampling=settled-poll-v1` / 400 动作 / backlog 50 / stateLocked 22 | §5.3 落定尺改造后同批重生成；`--gate` 本轮"逐页明细与基线完全一致" ⇒ 基线与事实同源 |

### 10.3 一处刻意的不对称：为什么密度棘轮跨轮比、写端点触达必须同断面

`request-storm.mjs` 打印 `窗口对账：基线 … 本轮 …` 但**不判闸**；`endpoint-coverage.mjs` 的
`assertFreshBaseline` 在同条件下 `[FATAL] EXIT=2`。这不是漏了一个闸，而是两个判据的**分母性质相反**：

- 触达集合是对运行库 `sys_oper_log` 在窗口内的 `DISTINCT (request_method, oper_url)` 取**集合差**——
  两个断面比的就是"两个时间点的库"，会把已被打过的端点记成欠账（AGENTS 前言 ⑩ 实证过：
  18 条 `todo` 里 17 条在基线断面之后已被真打过）。
- 密度是 `次数 / max(1, 导航数)` 的**比值**，跨轮比较正是它的用途（与 SKIP 棘轮同类）：
  本轮 7143 次 vs 上一轮 7170 次的绝对位移由"这一轮访问了几页"驱动，除以导航数才是可比量。
  若给它套同断面闸，唯一后果是每批必须"先跑轮、再改基线、再判"，而"改基线"这一步本身就是棘轮的收紧通道。

因此这一条记录为**设计差异**并在代码注释与本节同时留痕，而不是补一个闸。
判据要显式说出"窗口只用于人读对账"，否则下一个人会把它当成漏掉的 ⑩ 闸去补——那才是把判据改掉。

### 10.4 后端/操作日志判据：本批收口窗口

收口窗口 `2026-10-22 21:01 → 23:00 UTC`（`STEPBY_BACKEND_SINCE/UNTIL`、`STEPBY_OPER_SINCE/UNTIL` 显式给，
终点晚于最后一轮浏览器套件收尾 22:32Z，早于读数时刻 07:34 本地 = 23:34Z，满足 §10 那条"窗口终点必须早于读数时刻"）。

| 判据 | 实测 | 判定量 |
|---|---|---|
| `backendlog` | 窗口内 **2675** 条 / `INFO 2629 + WARN 45 + ERROR 1`（全文件 4801，窗口外 2126 条不参与判定） | 扫描 **46** / 已登记 46 / 未登记 **0** / 非 tracing 行 **0** / 允许表未命中 **0** / 条件型豁免未触发但生产者仍在 **5** / 整机停顿 **0**（允许表 21 条逐条带理由；自检 **76 条双向**） |
| `operlog` | 窗口内操作 **555** 条 / 失败 **94** 条 | 已登记 94 / 未登记 **0** / 允许表未命中 **0** / 条件型未触发但生产者仍在 0（允许表 84 条；自检 33（b86 末）→ 39（§2 项 2）→ **41**，最后 +2 是"合成夹具必须落在 `os.tmpdir()`"与"清理后不得留残留"两条，见 §10.8） |
| `clickfail` | deep **9 条失败 / 1 条未救回 / 3 类形状**，已登记 1 / 未登记 **0**；main **0** | 两路断面 deep 21:01:50.973~21:53:59.514、main 21:54:17.493~22:26:04.105 ⇒ 相差 **0.005h**（远小于 `BATCH_SPAN_HOURS = 8` 闸）；四条输入闸全绿（自检 **29 条双向**） |
| `testdata` | 67 张表 / 111 个候选列（豁免日志面 8 张） | 全部判据 **0**（自检 **98 条双向**） |

⚠ `backendlog` 的"全文件 4801 / 窗口内 2675"这个落差是本批**新断面**的正常形态：
`b86_r3.log` 里还留着上一批 14:22 之前与本轮 21:01 之后的写入。判据只按窗口取数（前言 ㉑），
所以这个数字不能被抄成"本轮记录数"，也不能与 b86 的 4256 直接互比——两者是两个不同窗口的断面。

### 10.5 其余常驻门禁与后端量（本批 Rust 生产码零改动）

| 门禁 | 终值 | 说明 |
|---|---|---|
| `run-gates.py` 全量 | **PASS 68 / FAIL 0 / UNRUN 0（588s，`_b87_battery6.log`）** | 逐条回数 68 行 `--- <name> EXIT=0` 凭证（详细日志里 `--- … EXIT=0` 恰 68 条、非零 0 条），与汇总行同源；汇总与标签同函数（`gate_state`/`gate_label`/`overall_exit`）。**这是第三把计数轮**：67 把 / 474s（`_b87_battery3`，`seedsynth` 尚未上面）→ 68 把 / 533s（`_b87_battery4`）→ 68 把 / 588s（终值，`_b87_battery6`）；中间的 `_b87_battery5` 判 `PASS 66 / FAIL 1 / UNRUN 1`，两项红都指向我自己的产物，见 §10.10 |
| `cargo test -j 4 --lib` | **1671 passed / 1 ignored**（133.8s） | 与 b86 同数——本批未改 `stepby-axum/src/**`，`#[ignore]` 那条仍是活库方言 smoke |
| `-p governance` / `-p migration` | **21** / **12** | 本批单独复跑（`run-gates.py` 不含这两把，按"写了没接线=没写"必须有本地载体：`cargo test -j 4 -p governance -p migration` EXIT=0） |
| `fmt` / `clippy -D warnings` / `docgate` | 全 EXIT=0 | clippy 1.3s、doc 0.9s 均为增量缓存命中；`docgate` 是 b85 补的本地载体（前言那条"承诺过的旗标必须有生效路径"） |
| `vitest` | **110 文件 / 1328 例**（15.58s） | b86 为 108/1315 ⇒ 本批 **+2 文件 / +13 例** = `src/api/ajaxResultType.guard.test.ts` 7（项 4）+ `src/composables/useCrudTable.stubApi.guard.test.ts` 6（项 9）；`eslint` 0 error / **0 warning**（§9.3 清掉最后 3 条 `no-console`） |
| `vuetsc` | EXIT=0 | 项 8 把 `testAiConfig` 的载荷类型改窄后仍过 |
| `tenant` | 全量扫 **606** 文件 / 候选 8（R6=1、R8=7）/ 基线差集 0 | `结论未变，报告保持原样`（b84 N-32 的落盘形态）；自检 21 条 |
| `placeholderbg` | 采集面 **400** 个生产文件 / 占位 0 处 / 豁免 1 条、未命中 0 | 与 b86 同数（本批未动 Rust 生产码）；自检 **19 条双向** |
| `assertscan` | 扫描面 **13** 个含记录点的 `.mjs` / 恒真断言 **0** | 面由事实派生（递归 `tests/e2e`），本批新增的 M92 模块文件已在面内 |
| `cfgparitygate` | 已知路径 **147** / 开放前缀 1 / 零漂移 | 生成物按**语义**对账（前言 ⑰）；自检 **46 条双向** |
| `dangaudit` | **无新增不可达提交**（收口期两次断面：电池跑时 13 枚在册 ⇒ 判绿；三段提交后新增 2 枚 ⇒ 判红，随即完成定性，见 §10.9） | 三仓只读；自检 7 ⇒ **12 条双向**（`dispositions` 携带 + 「登记必须带逐枚证据」两条硬约束，见 §10.9） |
| `freshsynth` | **19 组双向** | 含 b86 的 ⑰⑱⑲（governance / migration crate 陈旧必须点名、sibling crate 目录缺失即拒绝判据） |
| `actsynth` | **67 条双向** | = 归一 12 + 点击证据 12 + 棘轮比较式 12 + 无点击拆分 6 + 行内面分母 6 + 不可比通道 3 + 两条腿 3 + 参数对账 1 + 已提交基线真实树正控 4 + 表格读数落定 6 + 生效路径反查 2（§5.3 新增后两组） |
| `seed_diff` | **漂移 0 / 豁免 89 / PENDING 0 / 公共表 66 张**（`python scripts/seed_diff.py data/seed-check.db data/stepby.db` EXIT=0） | 本批 Rust 生产码零改动，与 b86 同数——但这个"同数"是**重建夹具之后**才成立的，见 §10.7 |

### 10.6 产物新鲜与服务即产物：本轮"测的是谁"由预检自证

- 前端：入口 chunk `index-eGCKEVx0.js` / **5,800,900 字节**；`build-freshness.mjs` 在本批改动后打印
  `✅ 产物新鲜且服务即产物：D:\Projects\stepby\stepby-axum\frontend-dist`。
  §9.4 那两条字节差（5,801,481 → 5,800,900 = **−581 字节**）与 §9 删掉的 30 行生产码同向。
- 后端：本批 `stepby-axum/src/**`、`governance/src/**`、`migration/src/**` **一字未动** ⇒ 未重建 exe，
  `:8080` 仍是 b86 收口期以 `cargo build -j 4 --bin stepby-axum` 重建并重启的那一枚；
  `staleBackendSources()`（三 crate 采集面，前言 ㉕）在本轮每段预检里都打印"新鲜"，
  所以"权威轮测的是最终生产码"这一条不需要靠"我没改后端"这句自证——它是被闸住的。


### 10.7 收口复跑抓到的第一条**本批新缺陷**：陈旧种子夹具报的是"看起来可修的假漂移"

收口纪律要求 `seed_diff` 在最终树上复跑一次。第一次复跑的结果不是零，而是

```
[seed_diff] 结论：漂移 4 | 豁免 85 | PENDING 0        （SEED_EXIT=1，"存在真实漂移"）
   key=('sys.index.skinName',) col=<row>: seed='种子有' -> live='运行库无'
   key=('sys.index.sideTheme',) col=config_value: seed='theme-dark' -> live='theme-auto'
   key=('sys.index.sideTheme',) col=remark:   seed='深色主题 theme-dark，浅色主题 theme-light'
                                              -> live='侧边栏主题，仅接受 theme-auto / theme-dark / theme-light'
   sys_user col=pwd_update_time: seed='缺失' -> live='存在'
```

四条**逐条都能指到一份"该改的文件"**——这正是它比 b79 那条"空库恒得零漂移"更危险的地方：
空库的结论是"没问题"，人会怀疑；陈旧夹具的结论是"种子侧少了三样、多了一列"，人会动手改码。
按那四条提示去把 `skinName` 补回种子、把 `sideTheme` 的默认值改回 `theme-dark`、
把 `remark` 抄回旧文案，就是把 b86 N-1 那一整批收口**逐条撤销**。

定性只花了一次对账的功夫——把两个库的迁移账本与关键列摊开：

| | `data/seed-check.db`（夹具） | `data/stepby.db`（运行库） |
|---|---|---|
| `seaql_migrations` 条数 | **121** | 121 |
| 仓内迁移文件数（`migration/src/migrations/m*.rs`，`mod.rs` 不计） | **124** | 同左 |
| `sys_user.pwd_update_time` | **无** | 有 |
| `sys.index.skinName` | **有**（b86 已退役） | 无 |

⇒ 夹具停在 b84 之前（少 `m20261021_000001_notice_read_user_index` /
`m20261022_000001_pwd_expire_policy` / `m20261022_000002_retire_dead_config_keys` 三条），
而它的 **mtime 是今天 06:38**——因为后来某个实例以"存量库"身份打开过它
（`src/initialize/mod.rs:45`：非空库跳过 `Migrator::up`），**只写 WAL、不推 schema**。
`data/` 里同时躺着 `seed-check-b84.db`、`seed-check-b86.db` 两份快照，说明历批都在建夹具，
只有**规范名那一份**没跟着换 ⇒ "夹具存在"与"夹具是当前码建的"是两件事，此前无人判后者。

正确动作是**加闸**，不是"这次记得重建"：

```python
MIG_LEDGER_TABLE = "seaql_migrations"
MIN_ON_DISK_MIGRATIONS = 100

def seed_migration_verdict(seed, on_disk, dir_path):
    if not os.path.isdir(dir_path):        return "迁移目录读不到 ⇒ 无法证明种子夹具新鲜"
    if len(on_disk) < MIN_ON_DISK_MIGRATIONS: return f"仓内迁移只数出 {len(on_disk)} 个 ⇒ 采集面坏了"
    try:  applied = {r[0] for r in seed.execute("SELECT version FROM seaql_migrations")}
    except sqlite3.Error: return "种子库没有 seaql_migrations 账本表（第二实例没跑 Migrator::up？）"
    gap = sorted(on_disk - applied)
    if gap: return f"种子库缺 {len(gap)}/{len(on_disk)} 条…（最后三条：{gap[-3:]}）⇒ 夹具早于当前码"
    return None
```

四条形状约束，逐条都有理由：

1. **只判种子侧，不判运行库。** 运行库走"存量库跳过 `Migrator::up` + `initialize` 兜底交付"那条路
   （AGENTS 项目定位一节写明的实际交付机制），它的账本停在 121 是**常态**；
   拿同一把尺量它 ⇒ 每轮必红 ⇒ 判据沦为噪声（前言 ⑯(c) 那条"前置条件根本不成立的判据是负资产"）。
2. **`迁移目录` 从脚本位置反推**，不接受 cwd 侥幸（前言 ⑯(b) 的落盘/采集面同一条纪律），
   读不到目录、或数出 `< 100` 条 ⇒ 一律拒绝判据——"扫不到迁移"不得读成"没有缺口"（前言 ⑥）。
3. **文案必须写动作**：`rm data/seed-check.db` 再建，并解释为什么 `touch` 不够
   ——`touch` 陈旧文件正是本次事故的成因；只说"重建"会被读成"touch 一下"，下一轮原地复现。
   提示语里那条 `initialize/mod.rs:45` 是本节定性的落点，不是装饰。
4. **采集面同时改文档头**：`seed_diff.py` 的用法注释原先教的是"必须先 `touch data/seed-check.db`"，
   这句在文件不存在时对、在文件陈旧时**恰好是错的**，已补"已存在必须先 `rm`"及其机理。

`--selftest` 4 条 ⇒ **11 条双向**（新增 7 条）：合成采集面恰好 100 且 `mod.rs` 不参与 / 无账本表必拒 /
**缺最后一条必拒且点名该条** / 全覆盖必须放行（正控）/ 迁移目录读不到必拒 / 采集面低于下限必拒 /
**真实仓采集面 ≥100 且不含 `mod`** 这条正控（实得 124）。
本体两侧都用真夹具做（不用合成库冒充）：

| 变异/复验 | 命令 | 结果 |
|---|---|---|
| 陈旧夹具必须被拒 | `seed_diff.py data/seed-check.db.stale-b87 data/stepby.db` | `EXIT=2` 并逐条点名缺的三条迁移名 ⇒ 判据红在**事实**上，不在文案里 |
| 重建后必须放行 | `seed_diff.py data/seed-check.db data/stepby.db` | `EXIT=0` / 漂移 **0** / 豁免 **89** / PENDING **0**（与 b86 同数） |

重建走的是 `rm + touch` 后 `DATABASE_URL=sqlite://./data/seed-check.db?mode=rwc SERVER_PORT=8094`
起第二实例，等它把 `seaql_migrations` 写到 124 条再掐掉——**掐掉是我做的，那个退出码 1 不是结论**
（前言 ⑪：通知/退出码不等于判据，结论从"账本 124 条"这条事实读）。

载体：`run-gates.py` 新增 `seedsynth`（电池 **67 → 68 把**）与 `ci.yml` 的 `doc-gates` 同载荷。
本体**故意不接自动跑**：它要第二实例、要占一个端口、要等初始化写完种子，塞进每批门禁会把自己变成
超时源；因此这一族的自动覆盖是"两道夹具闸的自检每批必跑，本体每批收口人工跑一次并在此留凭证"。
演示用的 `seed-check.db.stale-b87` 已在取证后删除（`data/*.db` 由 .gitignore 覆盖，不进仓）。

### 10.8 判据自己的产物两次落进工作树：一次被守卫抓回，一次改成不进仓

同一批里两处"工具把自己的临时件留在仓里"，结局不同，正好互为对照：

| # | 事件 | 抓到它的是谁 | 处置 |
|---|---|---|---|
| 1 | §5.3 定性采样时机时写的一次性诊断脚本 `tests/e2e/_tmp_channel_probe.mjs`（新会话进 `/system/msg/channel` 数行 + 打 `list` 响应体），用完没删 | **既有守卫** `src/utils/e2eBrowserBoundary.guard.test.ts` 里那条"套件文件面不得含 `_tmp` 命名的文件"的 pin ⇒ `npx vitest run` **EXIT=1**（110 文件里 1 个失败） | 删除脚本（诊断结论已写进 §5.3，脚本本身不留），vitest 回到 110/1328 EXIT=0 |
| 2 | `oper-log-audit --selftest` 的合成夹具库写在 `tests/e2e/_tmp_oper_*`：自检中途抛错就跳不到函数尾那句清理 ⇒ 实测工作树里**留下 4 个未跟踪的 `.db`** | 无人抓——`.db` 不在任何扫描器的面里，只会在下一次 `git add -A` 时被提进仓 | 落盘改 `fs.mkdtempSync(path.join(os.tmpdir(), 'oper-log-audit-'))`，并挂 `process.on('exit')` 同时关句柄 + `rmSync`（Windows 下文件仍被占用时留给系统回收，**不得让清理反过来把自检判成失败**）；自检 +2 条钉住"`!dir.startsWith(HERE)`"与"清理后无残留" ⇒ 39 → **41 条双向** |

第 1 处说明守卫是有效的，但**有效性靠运气**（那条 pin 是为另一件事立的，恰好覆盖到）；
第 2 处说明没有守卫时，同一个习惯就直接进仓。所以把纪律前置成一条：**判据/诊断脚本的临时件一律落
系统临时目录，清理挂退出钩子而不是挂在函数尾**——正常返回与 `process.exit` 与抛错三条路都要跑到。
同口径的既有先例：`build-freshness` / `endpoint-coverage` / `capture-kit` 早就写 `os.tmpdir()`，
本轮把 `oper-log-audit` 并入这一族，**四个判据共用同一条落盘约定**而不是各写各的（§6 的同一纪律的另一面）。


### 10.9 三段提交时 lint-staged 留下的两枚备份：定性用树哈希，不用「内容像不像」

提交顺序是 axum → vue → 根仓指针。vue 那一段先被 commitlint 挡下一次
（`header must not be longer than 100 characters, current length is 107`），第二次改短头部后通过；
两次都由 lint-staged `git stash create` 各留一枚不可达备份 ⇒ `dangaudit` 当场判红
「新增 2 枚」（这正是 ㉙ 那条锁第一次在真实节奏里工作：它拦的不是历史，是本批自己刚产生的东西）。

**定性比 b86 那套四层尺便宜得多，且更硬**——因为这两枚的来源明确（提交前的暂存态），
不需要逐行猜「这算不算已落地」：

| 备份 | 判据 | 结论 |
|---|---|---|
| `919a990` | `git rev-parse 919a990^{tree}` 与 `HEAD^{tree}` 对账 | **同一个树对象** `c697d71f…` ⇒ prettier / eslint --fix **一个字节都没改**，内容 100% 落进 `7c7408c` |
| `b0e23ea` | 与 `HEAD` 比 21 个文件；逐文件**去空白后**再比 | 20/21 逐字节相等（纯折行）；剩 `RUN-RECIPE.md` 用**逐格文本序列**对账 142 行完全相等 ⇒ 差异只是 prettier 把表格分隔行的短横线补足到列宽（`---` 变 `------`） |

第二枚需要那第三层，是因为 prettier 对 markdown 表格的规整会改变**字符**（不只是空白），
`''.join(text.split())` 这种最便宜的对账在这里必然判「不等」——b86 §12 写的「前三把都是错的尺」
在第四个工具上以另一种形态复现：错的不是判断，是**尺的粒度**。所以这一层的正确形状是「按语义单元（表格逐格 / 代码逐 token）比较」，而不是「再放宽一点字符差异」。
`git diff -w` 单独用也不够（折行不属于行内空白差异）。
⚠ **这一节自己也踩了同一族**：上面那张表的单元格里原先直接写着表格分隔行的字面竖线，
`md_table_guard` 在收口复跑时当场判红（`该行 7 列 ≠ 表头 3 列；疑似单元格内含字面竖线`）——
守卫立案的形状落到"正在写这条守卫的文档"上，抓它的仍然是守卫；已改成"短横线补足到列宽"的说法。

**顺带补的一处结构缺陷**：`dangling_audit.py --update-baseline` 原先把 `note` 写成一句常量，
每次落基线都**覆盖**掉人工写进去的定性 ⇒ 「逐枚证据」没有生效路径（写了没接线=没写）。
现在证据放进 `dispositions`（sha ⇒ 一句自足证据），落基线时原样携带，并新增两条硬约束：
`missing_dispositions`（登记了却没证据 ⇒ 拒绝落盘）与 `disposition_violations`
（短证据 / `同上` 类跨条目指代 ⇒ 拒绝落盘，口径与 §6 那把共用尺一致）。
`--selftest` 7 ⇒ **12 条双向**，五条新增：首次登记必被点名 / 既有证据必须携带 /
b86 那批集体定性落 `B86_COLLECTIVE_EVIDENCE` 而不是空串 / 合规证据**不得报**（反例，防判据退化成恒红）/
短证据与指代必须两条都点名。真仓复跑 `dangaudit` EXIT=0（15 枚全部在册，其中 2 枚带本批逐枚证据）。


### 10.10 同一批里判据拦下我自己两次：`mdtable` 红在字面竖线、`actgate` UNRUN 在格式化触碰的 mtime

`_b87_battery5` 是收口期唯一一把不是满绿的轮子（`PASS 66 / FAIL 1 / UNRUN 1`），两项红都指向本批自己的产物：

| 判据 | 报出来的话（原文要点） | 定性 | 动作 |
|---|---|---|---|
| `mdtable` | 台账第 811 行"该行 7 列 ≠ 表头 3 列；疑似单元格内含字面竖线" | §10.9 那张表的单元格里我直接写了分隔行的字面竖线形状 | 改写成"短横线补足到列宽"——**这条守卫立案防的正是台账里的字面竖线，第一次落到"正在写这条守卫的文档"上** |
| `actgate` | `[FATAL] 产物陈旧：frontend-dist/index.html 早于 8 个应用源码文件——首推 src/views/system/file/index.vue（比产物新 190.8 分钟）` ⇒ EXIT=2（UNRUN） | vue 提交时 lint-staged 的 `prettier --write` 重排了 8 个视图 ⇒ **mtime 越过产物**，而 `build-freshness` 判的是 mtime（前言 ㉕ 的形状） | 按提示走完整两步：`npm run build:embedded` → `cp -r dist/. ../stepby-axum/frontend-dist/`（RUN-RECIPE §1/§2）。**只 build 不拷是常见半截**：实测 `stepby-vue/dist/index.html` 已到 08:22 而 `frontend-dist/index.html` 仍停在 04:56 |

新包上的复跑给出本批最需要的那条数：`400 个动作 / 覆盖 400（100.0%） / 点击证据 328（82.0%） /
backlog 50 → 50 / stateLocked 22 → 22 / 行内动作面 59/59 / 逐页明细与基线完全一致`——
"格式化只动空白"这一句在**行为面**上被独立复证一次，不必靠推断。

还有一条被本轮实测夹出来的性质，写给下一个用 chunk 名做证据的人：
入口 chunk 按**内容哈希**命名，而 `__BUILD_TIME__` 被打进入口内容 ⇒ **同一份源码两次重建也会换名**
（b86_full2 与 b87_full 字节数相同、名字不同就是这一条）。所以"名字变了"本身不证明改动，
"字节数变了"才证明；本轮 `index-eGCKEVx0.js`（5,800,900）→ `index-CPMW1Yli.js`（5,800,899）
的差异里，除构建时刻串外还有 **8 个被重排视图的 `data-v-*` 作用域 ID**（SFC 源码含空白，
空白变了 ID 就变）。**"仅空白"不等于"仅 mtime"：它会走进产物，也会走进 DOM 属性**。
这既解释了本轮 `actgate` 该 UNRUN，也说明按 mtime 判比按名字判更保守——方向是对的。


## 11. 本批新增 N 项

| 编号 | 事项 | 处置 |
|---|---|---|
| N-1（b87） | 落定尺重测：56 页里 **32 页**扫不到任何行内动作、**28 页本轮 0 行**（其中 27 页两者同时成立）；⚠ 本批此前写的"17 页表头在、0 行"是按旧尺（固定 sleep）取的，同一条判据在 §5.3 被证伪为环境耦合 ⇒ 该数不再引用⇒ 这一族的动作今天直接落在分母之外（`rowPerRoute.t=0`），`rowSurfaceCoverage` 只能保住"曾被证明存在的 59 个" | 按页立项，一页一夹具一清理谓词；每补一页数据就把该页的 `t` 长回基线（棘轮只许升，收益直接写在数上）；禁止用"从分母摘掉"消化 |
| N-2（b87） | `producer-kit` 的 `held` 通道在 oper 侧今天恒 0（该表无条件型条目），生效路径只由合成用例覆盖 | 第一条条件型豁免登记进 oper 允许表时，必须同时补一条真实树正控 |
| N-3（b87） | msg 腿按**变量名**在整文件范围内配对 `.msg`，同文件其它同名绑定会误伤（实测 `user/index.vue` 有 4 处 `response.data`） | 今天 0 误报；若成为噪声，改法是配对到 `.then` 回调的作用域，而不是改名规避 |
| N-4（b87） | `deep-e2e` 的 console 状态码豁免表还是源码里的内联字典：没有 `why` 逐条自足、没有"本轮没出现 ⇒ 撤销"的退役通道，与另外四份登记表不同构 | 收成 `console-allowlist.json` + 消费 `producer-kit.selfContainedWhyViolation`；这是**行为中立换形**，必须落在本来就要重跑全量轮的批次 |
| N-5（b87） | `dangling_audit.py` 只判集合差，不判内容着落——内容回查仍是 b86 §12 的那套人工分层（133/602/70/13 四层尺） | 出现新悬挂时按台账那套分层做，并把该枚的最终定性追加进基线 `note`；不得给脚本加"自动判内容"的第二把尺（前三层都已被证伪为错的尺） |
| N-6（b87） | **"声明的 `<T>` 与生产者一致"的跨语言锁仍未建**（§8 的活谎报本批已改码；§8.2 的一次性对账 34/34 解析、谎报 0——但脚本无载体、无自检、无反证面 ⇒ 按"写了没接线=没写"不算锁） | 落地三要件写在 §8.3：正文索引必须 `(文件, 函数名)` + 模块路径归属；条件型端点不得报（要看**全部**成功路径）；URL 模板归一（`${id}` ↔ `{id}`），且"未匹配"必须响亮，不得把 0 匹配读成"没有谎报" |
| N-7（b87） | `unreachable!("unknown backend")` 生产视图 26 处（`DbBackend` 的兜底臂）**定性未决**：判它是"假完备"还是"上游被迫"需要 `DbBackend` 是否 `#[non_exhaustive]` 的证据，而本批在 vendor 源里 `grep` 不到定义点（sea-orm 2.0.4 只 re-export，sea-query 1.0.2 正文零提及）⇒ **取证未成立，不改口** | 下批取证路径写死：用 `cargo metadata` 定位真实定义 crate，读该 `enum` 的 `#[non_exhaustive]`。若存在 ⇒ 兜底臂是被迫的，登记为不可消除，并补一条"新增后端时该臂的 panic 文案必须点名后端名"的判据；若不存在 ⇒ 26 处应改成显式列全变形的穷尽 match，让"新增后端"变成**编译失败**而不是运行时 panic |
| N-8（b87） | `build-freshness` 按 **mtime** 判陈旧，而提交期 lint-staged 的 `prettier --write` **只改空白也会刷新 mtime** ⇒ 每批提交后必然出现一次"产物陈旧"（本轮代价：一次 vite build + 一次 `actgate` 复跑，另需把 `dist/` 拷进 `frontend-dist/`） | 若它成为常态噪声，正确动作**不是**把格式化触碰排除掉（那会把真改动一起放过），而是补一条**内容侧第二腿**：比较 `src` 的去空白规范化哈希集合与产物内对应物，只有两腿同时陈旧才 `[FATAL]`；仅 mtime 动、规范化内容未动 ⇒ 打 ℹ 并仍要求重建（留痕不静默，同前言 ⑱ 的两类输出）。落地前必须先用本轮那对 chunk（5,800,900 / 5,800,899，差在构建时刻 + 8 个 `data-v-*`）验证第二腿真的能区分 |

（原拟的"给 `action-inventory --selftest` 补 CI 载体"一条本批直接做了：`ci.yml` 的 `doc-gates`
新增该步骤，与 `run-gates.py` 的 `actsynth` 同载荷——两个载体都留，按"写了没接线=没写"的口径，
本地电池是真跑的那一个，根仓无 remote ⇒ CI 只是给 fork 用户的通道。）
