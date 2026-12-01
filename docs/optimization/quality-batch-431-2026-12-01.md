# 质量批次 b431：查询参数的「空值」与「区间」终于有了唯一事实源（含 5 项）

- 日期：2026-12-01
- 轮次性质：**变化面轮**（不跑全量；改动集中在 `common/{query_norm,extract,page,datetime}`、
  `middleware/query_normalize`、15 个 service 的区间解析与 15 个导出/清理入口的提取器）
- 立项方式：延续 b426「同一事实多份派生」的对账法，本轮对的是
  **「同一次用户输入（把筛选条件清空 / 把日期选反）在服务端有几种结论」**。

---

## 一、四项缺陷 + 一项判据缺口（真机取证 → 修复 → 复验）

### 1. 「清空筛选条件」有三种互不相同的服务端结论

在任何一层都**没有**「参数值为空」的语义定义：`serde_urlencoded` 把 `""` 当合法值交给 DTO，
DTO 再把它当「用户真的要按空串过滤」。于是同一个动作分裂成三态（真机，改造前）：

| 请求 | 响应 | 用户看到 |
|---|---|---|
| `GET /system/user/list?deptId=` | `400 请求参数解析失败` | 一条**不点名字段**的报错 |
| `GET /system/user/list?tenantId=` | `400 请求参数解析失败` | 同上 |
| `GET /system/user/list?status=` | `200 {"total":0,"rows":[]}` | **空列表**（以为"没数据"） |
| `GET /system/user/list?status=%20` | `200 {"total":0,...}` | 同上（值是一个空格） |
| `GET /system/user/list?pageSize=` / `?pageNum=` | `400 请求参数解析失败` | 同上 |
| `GET /system/dict/data/list?dictType=` | `200 {"total":0,...}` | 同上（实际有 48 行） |
| `POST /system/user/export`（form）`deptId=` | `422 请求参数解析失败` | 导出按钮点了没反应 |
| `POST /system/user/export`（form）`status=` | `200` + **空 xlsx** | 导出"成功"但表里没数据 |

**静默 0 行比 400 更坏**：`eq("")` 让筛选条件恒假，用户没有任何线索。

这不是理论问题——仓内已有**两处手工补丁**：`sys_web_hook_handler.rs:215/484` 的注释写着
「把'未选状态'折成 `Some("")` ⇒ repository 加 `status = ''` 过滤 ⇒ 导出恒空」（b228 修过一次）。
补丁只覆盖那两个调用点；其余 20+ 个查询 DTO 上同一形状依旧存在，正是「修一处不是修一类」。

**修法（单一事实源 + 两个载体共用一个纯函数）**

- `common/query_norm.rs`（新）：`raw_value_is_blank` / `normalize_query_pairs`。
  口径 = 值为零长度，**或整体由空白编码序列构成**（`+` / `%20` / `%09` / `%0A` / `%0D`）；
  键、顺序、重复键全部原样保留；**在编码前判断**，不解码不重编码（否则 `%2B` 与 `+` 会互换语义）。
- `middleware/query_normalize.rs`（新）：GET/HEAD/DELETE/OPTIONS 请求在**进入任何提取器之前**
  重写 URI 查询串。挂全局层而不是逐 DTO 加 `deserialize_with`，理由是采集面：
  200+ 处 `Query<T>`、80+ 个查询 DTO，逐字段标注既无法穷举也挡不住新增——放这一层，**新接口默认继承**。
- `common::extract::LenientForm`（新）：表单体（导出/清理族 15 处）走同一纯函数后再委托
  `axum::Form`（415/413/422 的拒绝语义必须与其它表单入口逐条一致，自己解析会造出第二套映射——
  正是 b408 在 JSON 侧刚修过的同类缺陷）。非法 UTF-8 与归一前后相同的字节**原样透传**。

**两条不显然但必须的取舍**

1. **AK 签名请求跳过归一**：`ak_sign` 对「带 query 的请求」是 fail-closed 拒绝
   （`error.ak.query_not_covered`，协议只签 PATH）。把 `?a=` 归一成"无 query"会让同一个请求
   从"拒绝"变"放行"——归一**不得放宽验签闸的判定面**。
2. **归一后为空仍保留 `?` 占位**（写回 `Some("")` 而不是 `None`）：真机实测
   `GET /open/v1/profile?a=` 现在仍回 `401 开放 API 签名协议不覆盖查询串`，
   与改造前一致。若清成 `None`，这条 fail-closed 会静默失效。

**真机复验（改造后）**

```
200 /system/user/list?pageNum=1&pageSize=10&deptId=              total=2
200 /system/user/list?pageNum=1&pageSize=10&tenantId=            total=2
200 /system/user/list?pageNum=1&pageSize=10&status=              total=2   ← 改造前 0
200 /system/user/list?pageNum=1&pageSize=10&status=%20           total=2   ← 改造前 0
200 /system/user/list?pageSize=                                   total=2   ← 改造前 400
200 /system/dict/data/list?pageNum=1&pageSize=10&dictType=       total=48  ← 改造前 0
200 POST /system/user/export [deptId=]   -> xlsx                          ← 改造前 422
200 POST /system/user/export [status=]   -> xlsx（有数据）                 ← 改造前空表
```

**未过度归一**（同一次复验）：`userName=admin` → 1、`userName=zzz` → 0、`status=9` → 0、
`deptId=103` → 1、`deptId=999999` → 0、`userName=admin&status=` → 1（真条件生效、空条件被忽略）。

### 2. `pageSize=0` ⇒ `LIMIT 0`，与同一响应里的 `total` 自相矛盾

```
GET /system/user/list?pageNum=1&pageSize=0
  改造前 -> 200 {"total":2,"rows":[]}      ← 「共 2 条 / 本页无数据」
  改造后 -> 200 {"total":2,"rows":[1 条]}
```

根因是**两条分页通道口径不一致**：`page_args_capped` 早就把下限钳到 1，
而 `PageDomain::limit()` 是 `page_size.min(MAX)`（0 就真的是 0）。
旧测试 `page_domain_limit_clamps_to_max` 甚至把 `limit()==0` 断言成了契约——等于把矛盾固化。

修法：`PageDomain::limit()` 改为 `clamp(1, MAX_PAGE_SIZE)`，测试改为断言 1 并**加一条
与 `page_args` 的等式**（`(d.offset(), d.limit()) == page_args(d.page_num, 0)`），
两通道从此结构上不可能漂移。

### 3. 时间区间被手抄 31 份，且**没有任何一份**校验两端顺序

同一段 8 行（"空串当缺省 + 分别解析 begin/end"）在 15 个 service 里被复制了 31 份。
副本必然漂移，漂移已经发生：

- 判据写 `!s.is_empty()` 而**不是** `!s.trim().is_empty()` ⇒ `?beginTime=%20` 把一个空格
  送进解析器，回 `400 时间格式不正确:  `（用户看到一条只有空白的报错）；
- **零份**校验顺序 ⇒ `?beginTime=2026-12-01&endTime=2026-01-01` 回
  `200 {"total":0,"rows":[]}`。用户把日期选反，界面显示"没有数据"，真正原因没人说。

修法：`common::datetime::parse_query_range(begin, end) -> QueryTimeRange`
（trim/空白 ⇒ 该端视为未提供；两端齐备且 `begin > end` ⇒ 400 新键
`error.common.time_range_inverted`，文案点名两端），31 处调用点全部改走它
（`sys_job_service` 两处是实参位置、`sys_role_service` 一处是已有的 `parse_role_window`
包装、`sys_frontend_error_handler` 一处是"区间 vs 天数二选一"的统计入口，均按各自形状收敛）。

真机复验：

```
400 /monitor/operlog/list?beginTime=2026-12-01&endTime=2026-01-01
    msg=时间范围不合法：开始时间（2026-12-01）不能晚于结束时间（2026-01-01）
400 /system/config/list? 同上
400 /system/user/list?   同上
400 POST /system/config/export  [表单体] 同上         ← 导出与列表同源
200 /monitor/operlog/list?beginTime=%20&endTime=      ← 空白端 = 未提供（改造前 400）
200 /monitor/operlog/list?beginTime=2026-11-30&endTime=2026-12-01   total=2581
```

### 4. 判据 5 的采集面里有一个**根本不存在的类型**

`api_contract_guard::validated_extractor_dtos` 的 `MARKS` 含 `"ValidatedForm<"`——
全仓没有这个类型（`grep -rn ValidatedForm src` 只命中它自己这行注释与常量）。
后果：任何**只**经表单体提取的查询 DTO 不在「线上字段名必须显式 camelCase」的采集面内，
判据 5 对这些 DTO 恒绿。本轮把 `LenientForm<` 加入 `MARKS`（真实类型、且正是改造后的提取点），
15 个表单 DTO 立刻纳入采集面并通过（说明它们的 `rename_all` 本来就对）——
**这属于"锁看得见的东西变多了"，不是放宽**。

---

## 二、判据（这一轮真正防再犯的部分）

### 1. `common::query_norm` 的双向自证

- 正向：空白六种编码形态都判空白；`%2B` / `%2B86` / `a+b` / `%00` / `%%20` / `%25` 都判有内容；
- 反向活性：**故意写出两个退化实现**并断言它们各自的漏项被本模块覆盖
  （退化 A "只认零长度" 漏 `%20`；退化 B "把 `+` 一律当空白" 误伤 `a+b`）——
  没有这两条，判据退化成装饰时测试照样绿。

### 2. `middleware::query_normalize::middleware_is_wired_after_uri_limit`

判据读 `router/mod.rs` 生产码，钉两件事：接线存在（缺了等于归一不存在）、
且**晚于** `uri_length_guard`（先归一后量长度 = 一长串 `?a=&a=&…` 会被丢弃后再计数，闸失效）。
反向活性：要求锚点确实在 `.layer(` 链上，不是文档注释里提了一句。

### 3. `common::extract::query_form_points_must_go_through_lenient_form`

`src/handler/*.rs` 生产码里每个裸 `Form<` 提取点必须在白名单内；白名单只有
`sso_handler.rs` 三处（OAuth token 端点：`client_id`/`client_secret`/`code` 的空值语义由
RFC 6749 与第三方客户端决定，服务端改写凭据载体等于替协议做假设）。
另钉 `LenientForm` 接线数 ≥15——否则"把 `Form<` 全删了"也能让判据常绿。

### 4. `datetime::range_parsing_has_no_hand_rolled_copies`

`parse_query_date(` / `parse_query_end(` 只允许出现在 `common/datetime.rs` 与
`common/cleanup_range.rs`（清理区间必须成对，是另一条契约）；其余生产码必须走
`parse_query_range`。另钉调用点数 ≥24，防止"把解析整段删掉"也通过。

### 5. 夹具与生产不同源的一次实证

`LenientForm` 的首版测试夹具用 `Request::builder()` 没写方法 ⇒ 默认 GET ⇒
`axum::Form` 内部走 `RawForm` 的 GET 分支（读 `uri.query()` 而非请求体，axum 0.8
`extract/raw_form.rs:39`）⇒ **请求体被完全忽略**，断言"全默认值"却看着像通过。
夹具加上 `method(POST)` 后立刻变成真判据。这条写进测试注释，因为它是"假绿"的典型形态。

---

## 三、一处**刻意的行为变更**（必须写清，否则是偷偷改契约）

`DELETE /oauth2/unbind?provider=` 由 **404** 变 **400**。

- 改造前：空串作为真实值参与查询 ⇒ 查无此行 ⇒ 404；
- 改造后：归一成"参数未提交" ⇒ 与 `DELETE /oauth2/unbind`（不带参数）同一分支 ⇒ 400。

同一个"用户没填 provider"的动作，改造前在两条 URL 上给出两种状态码，这正是本轮要消除的分裂。
**安全不变量不变**：两条路径都不得删除任何绑定，集成测试的"零删除"断言保留并继续生效
（`integration_tests/oauth_unbind_http.rs` 的注释已同步改写）。

---

## 四、判据缺口之二：`testdata` 判红后**没有任何处置通道**

本轮跑真机探针（`realtime_probe.py flows`）后，`testdata` 判红 5 条：

```
✘ 软删残留：sys_user.user_name = 1   ← b999probeuser_deleted_5421
✘ 软删残留：sys_dept.dept_name = 2   ← b999probe-dept / b999probe-dept-child
✘ 软删残留：sys_role.role_name = 1
✘ 软删残留：sys_post.post_code = 1
✘ 软删残留：sys_dict_type.dict_type = 1
```

判据是对的（API 删除就是软删，探针造的这些行确实留在库里），但它给出的指令是
"**需逐条回库定性**"——而**通道不存在**：`RESIDUE_STEPS` / `probeSweepSteps` 只在
`main.mjs` / `deep-e2e.mjs` 的收尾里被调用，没有命令行入口。操作者面对这条红只有两条路：
手写 `DELETE`（第二份谓词，b78 已经实测过它必然漂移）或放宽判据（审计文本自己写着禁止）。

修法（同一份谓词 + 两个调用方，差别只在**失败怎么报**）：

- 抽出 `applyResidueSteps(db, log)`（导出），`cleanupE2eResidue` 改为调用它——
  收尾是旁路动作，失败继续静默跳过（不影响测试结果）；**不允许**再存在第二份"怎么执行这些谓词"。
- 新增 CLI：`node tests/e2e/residue-cleanup.mjs [--dry-run] [--db <path>]`。
  `--dry-run` 把每条谓词改写成 `SELECT COUNT(*)`（**数不出来即失败退出 1**，不读成 0 行）；
  真清时任何一步失败也退出 1（"清了一半"不得当作已清理）。
- 写进 `RUN-RECIPE.md`：判红后的正确动作是这两条命令，不得手写 DELETE、不得放宽判据。

真机复验（本轮实际执行）：

```
--dry-run  -> users 1 / depts 2 / roles 1 / posts 1 / probe_shape:* 6 族，合计 21 行
真清        -> 合计删除 16 行（静态清单先删掉软删行，形状腿随之归零）
testdata    -> 清理盲区 0 / 数据终态全 0 / 全部判据为 0
```

## 五、预存缺陷：跑门禁电池时浮出来的三处红（一并修掉）

本轮不是为了它们改代码，是**电池第一次把它们照出来**。按"预先存在的问题也一并修"的要求全部闭环：

### 1. `docgate`：4 个断链（b420/b430 遗留）

`RUSTDOCFLAGS=-D warnings cargo doc` 在四处 `[`item`]` 上失败——它们都在**别的模块**里引用
`common::disk_space` 的公开项，而文档上下文里没有该名字：

| 位置 | 断链 | 处置 |
|---|---|---|
| `common/disk_space.rs:14`（`//!` 模块文档） | `MIN_HEADROOM_BYTES` | 改绝对路径 `crate::common::disk_space::…` |
| `common/disk_space.rs:15`（同上） | `headroom_is_sufficient` | 同上 |
| `service/sys_backup_service.rs:1153-1154` | `headroom_is_sufficient` / `free_bytes_for` | 同上 |
| `initialize/schema.rs:391` | `backfill_statements`（在 `migration` crate） | 改全路径 `migration::migrations::…` |

实测订正一条认知：**`//!` 模块文档里的链接解析上下文不是"本模块"**（`self::MIN_HEADROOM_BYTES`
同样报 `no item named`），只有绝对路径可靠。写在这里，免得下一个人再试一遍 `self::`。

### 2. `vitest`：6 个用例红，全是"判据/夹具与实现漂移"（无一是实现缺陷）

| 文件 | 症状 | 真因 | 处置 |
|---|---|---|---|
| `api/blobTimeout.guard.test.ts` | 找不到 `...config` | b422 给 `download()` 的 config 形参加了 `preferServerName` 解构，展开对象改名 `axiosConfig`；判据写死了字面量 | 判据改为"timeout 之后必须有一个展开表达式，且它源自形参 `config`"（`...config` 或解构剩余都合法） |
| `utils/downloadOutcome.guard.test.ts` | `download()` 返回类型扫不到 | 正则 `[\s\S]{0,400}?` 的**固定窗口**小于新签名的长度（JSDoc 撑爆） | 改成结构化定位：从函数名往下找首个 `: Promise<T>`；`downloadBackup` 是单行签名，同一判据覆盖 |
| `utils/phonePattern.guard.test.ts` ×2 | `UserFormDialog.vue` 扫不到手机号正则 | b430 已把该表单改为 `isValidPhoneByRegion`（更强的按地区校验），判据仍要求"必须有写死正则"——**判据在要求实现回退** | 采集面拆两组：`dept/index.vue` 守字符类竖线；`UserFormDialog.vue` 改守"必须调用地区校验器、不得再有写死 `pattern`" |
| `views/monitor/logininfor/MyLoginPanel.test.ts` ×2 | 成功加载后 `data-rows=0`、`msgSuccess` 未被调用 | mock 只导出 `list`，而面板 b426 已改调 `listMyLogin` ⇒ 每次调用抛 `TypeError` 被 catch 吃成"网络失败"。**"空列表失败"那条用例因此一直是假绿**（它观察到的是缺 mock） | mock 改导出 `listMyLogin`；并给"失败"用例补一条 `toHaveBeenCalledTimes(1)`——失败必须来自注入的 reject，否则"根本没发请求"也会绿 |

第 4 条是本轮第二次撞到同一族：**判据观察的必须是它声称的那个对象**（第一次是 `LenientForm`
夹具用默认 GET，见 §二.5）。

### 3. `recover`：6 条"未定性"文档级悬挂

全部来自 **b426 我自己新增的** `scripts/perm_key_audit.py`——它的自检里写着 6 条合成样本路径
（`migration/src/migrations/m_x.rs`、`views/a.vue`…），扫描器把 `.py` 注释当文档引用。

处置：加进 `recovery_gap.py` 的 `SELF_SOURCE_SKIP`（该表就是为"判据工具自身的合成夹具"建的），
**不逐条塞 allow**——夹具随判据演进增删，逐条登记等于每改一次自检就要改一次 allow，
下一轮就会有人选择"不跑 `--strict-docs`"。修后 `RECOVERY_GAP 通过（45 已定性 / 0 未定性）`。

---

## 六、同类横向检索（四维）

| 维度 | 检索键 | 命中 | 判定 |
|---|---|---|---|
| 同一判据 | `normalize_query_pairs` / `raw_value_is_blank` | `middleware/query_normalize.rs`、`common/extract.rs::LenientForm` | 两处**共用同一纯函数**（不是各写一份）；其余任何地方都不得再实现"空值判定" |
| 同一入口 | 「值为空 ⇒ 未提交」的入口 | URI 查询串（全局中间件，覆盖 200+ 处 `Query<T>`）；表单体（15 处 `LenientForm`）；OAuth token 端点 | 前两类已收敛；第三类**白名单豁免**并写明理由 |
| 同一渲染分支 | 前端把筛选值置空的路径 | `el-select` clear（EP 2.14.9 `valueOnClear` 默认 `undefined`）、`el-input` clear（`''` → 对 LIKE 无害）、`resetQueryDefaults`（含 `pageNum=1`）、`queryUrlAuthority`（URL 同步时过滤空值） | 现网正常路径本就发 `undefined`；本轮修的是**第三方/脚本调用与 fork 把值置成 `''`** 的形态，以及后端自身对 `Some("")` 的三种分裂 |
| 共享工具 | `parse_query_date` / `parse_query_end` 全部调用方 | 31 处（15 个 service） | 全部改走 `parse_query_range`；`cleanup_range` 保留（不同契约） |

---

## 七、验证

| 项 | 结果 |
|---|---|
| `cargo check --all-targets` | 0 error |
| `cargo clippy --all-targets` | 0 warning |
| `cargo fmt` | 通过 |
| `cargo doc -D warnings --document-private-items` | 通过（修前 4 处断链） |
| 全量 `cargo test --lib` | **3006 passed / 0 failed / 1 ignored**（309s；过程中红过 1 条：`oauth_unbind` 空 provider 404→400，属 §三 的刻意变更，已按新契约改写并复跑绿） |
| 新增单测 | 15 条（query_norm 5 / 中间件 3 / LenientForm 3+形状锁 1 / page 改写 1 / datetime 6） |
| `cargo test --lib api_contract_guard` | 22 passed（含判据 5 采集面扩员后仍绿） |
| `cargo test --lib common::datetime::tests` | 45 passed |
| `cargo test --lib common::page::tests` | 20 passed |
| `npx vitest run`（全量） | **364 文件 / 3302 用例全绿**（修前 4 文件 6 用例红） |
| `npx prettier --check` / `npx eslint`（4 个改动文件） | 通过 / 0 问题 |
| 真机探针 `scripts/realtime_probe.py queryvalues`（**本轮新增子命令，22 条断言**） | 全 PASS |
| 真机手工取证 | 见 §一 各条（含 AK 闸未被放宽：`/open/v1/profile?a=` 仍 401 query_not_covered） |
| 门禁电池 131 把 | **PASS 125 / FAIL 0 / UNRUN 6**（修前 121/3/7）。6 条 UNRUN 里有 1 条是设计内（`docdelta` 是提交前判据，提交后跑即 UNRUN）；其余 5 条需要浏览器套件：`actgate`/`backendlog`/`operlog`/`endpcov`/`clickfail` 需要 `tests/e2e/main.mjs` 那套 10~40 分钟的浏览器套件先产出记录，属被刻意排除在每轮批跑之外的层级 |
| `dangling_audit` | 27 枚不可达 = 基线，无新增 |

---

## 八、已知边界（不是缺陷，附为何不是）


1. **表单体的「空值」只在 15 个已知入口生效**。新增导出/清理入口若用裸 `Form<T>` 会重新引入
   `deptId=` ⇒ 422；这一点由 §二.3 的形状锁拦住（裸 `Form<` 即红）。
2. **`LenientForm` 不执行 garde 校验**。若将来给表单 DTO 加 `#[garde]` 规则，判据 4
   （`garde_rules_must_be_executed_at_every_extraction_site`）会红——因为 `LenientForm`
   刻意**不在**它的"会执行校验"名单里。这是设计：要么走 `ValidatedForm`，要么别加规则。
3. **`?flag`（裸键）被当作空值丢弃**。本仓没有任何端点用"裸键即真"的协议（所有布尔都是
   显式 `=true`），而 `serde_urlencoded` 对裸键给的就是 `""`，与 `?flag=` 不可区分。
4. **`beginTime` 早于 `endTime` 的校验只看"解析后的瞬间"**：`begin=2026-10-04 00:00:00`
   与 `end=2026-10-04`（纯日期）合法（前者早于后者当日 23:59:59.999…），
   与"同日闭区间"直觉一致。
