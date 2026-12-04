# 质量批次 b470：审计归因缺口 + 台账理由的可验证性

**日期**：2026-12-04
**起点**：b469 已提交（后端 `be6b821`、根仓 `ea37c4b`），三仓干净、无悬挂。
**本轮主线**：接 b469 §7 挂账②（`sys_report_board` 的 operator 语义），把它扩展成一次**全仓归因体检**。

---

## 1. 本轮最重要的发现：一堆审计答不出「谁」

`sys_audit_change` 的 `operator_id` / `operator_name` 都是**可空列**，所以
「忘了传操作人」编译器不会拦。真机统计：

| 表 | 总行 | 无 operator | 全部集中在 |
|---|---|---|---|
| `sys_web_hook` | 2517 | **1128（45%）** | DELETE |
| `sys_role` | 2230 | **295（13%）** | DELETE |
| `gen_table` | 905 | **363（40%）** | DELETE |

三处的代码注释几乎是同一句话：

> `// remove 签名无操作人信息，操作人两列留空（列可空）`

而 handler **明明拿到了 `Operator`**（含 `user_id_i64()` / `username()`）——
**是服务层签名把它丢了，不是拿不到**。

> 审计的目的是答「谁在什么时候改了什么」。答不出「谁」，那行留痕就只剩
> 「有过一次变更」——而**「有过变更」恰恰是最不需要审计提供的信息**，
> 业务表自己的 `update_time` 就够了。

### 更值得记的一点：这个坑修过一半

`delete_role`（单条）的注释写着：

> `// b131：审计操作人改为真实署名（原实现传 None/None，删除留痕无法归因到人）`

**单条修了，批量 `delete_roles` 漏了**。这比「完全没修」更危险：
「单条有、批量没有」在 review 里看着像有意设计。

## 2. 修了什么

| 位置 | 改动 |
|---|---|
| `sys_role_service::delete_role` / `delete_roles` | 新增 `operator_uid: Option<i64>` 参数；两处 `audit_delete` / `resolve_operator` 改用它，不再只靠用户名回查 |
| `sys_web_hook_service::remove` | 新增 `operator_uid` + `operator_name`，`resolve_operator` 直接收（原为 `(None, None)`） |
| `gen_table_service::delete_tables` | 新增 `operator_uid` + `operator_name`；`tool_gen_handler::delete_table` **此前连 `Operator` 都没提取**，一并补上 |
| handler 三处 | 透传 `operator.user_id_i64().ok()` / `operator.username()` |

## 3. 修完顺手抓到的第二个问题：台账里的假理由（又两条）

b469 已抓到一条假理由（`sys_op_recording_step` 的「主体已审计」）。
本轮复核剩下四句「已审计」断言，**又证伪两条**：

| 条目 | 原文断言 | 实际 |
|---|---|---|
| `sys_scim_group_binding` | 「改组成员/绑定都在组的 before/after 快照里」 | 组的快照是 `&group`（**组抬头 Model**），**不含成员也不含绑定** |
| `sys_scim_group_member` | 「组的审计快照已记录成员集合的前后差异」 | 同上，**不含成员** |

回码核实后，**成立**的部分是：成员/绑定的全部变更入口（`insert_members_batch`、
`diff_members`、`delete_many`、用户删除时的派生清理）都在 `scim_group_service`
的同一批事务内，而这些事务同时给组抬头留痕 ⇒ **「这个组在什么时候被谁改过」
答得出，但「改前有哪些成员」答不出**。

这是**已知取舍**而非完备：要答出成员集合 diff 需要给组审计加复合快照
（抬头 + 成员 id 列表），本轮不做，登记备查。

## 4. 两条新判据（这是本轮的结构性产出）

### 4.1 `audit_calls_must_carry_an_attributable_operator`

扫源码里**四类审计入口**（`audit_insert` / `audit_update` / `audit_delete` /
底层 `record_change`），任何解析出「operator 两个实参都是 `None`」的调用判红。
豁免只有一类：后台系统动作，登记在 `SYSTEM_ACTOR_ALLOW` 并写清是哪个。

**采集面错了五次，全部是「判据先错」：**

| 第几次 | 错在哪 | 现象 |
|---|---|---|
| 1 | 只扫 `record_change(` | 漏掉三个便捷封装；改 `audit_delete` 实参时判据绿 |
| 2 | 固定 600 字符窗口 + `contains` | 窗口跨进下一次调用，把合法的 `None, Some(...)` 误报成 `None, None`（首跑误报 10 处） |
| 3 | `find(')')` 截断 | `Some(operator_owned.as_str())` 里 `as_str()` 自带 `)` ⇒ 截在嵌套括号处 |
| 4 | **判据对象整个选错** | 扫 `record_change` 的实参——而它收到的是**局部变量** `audit_operator`，源码里没有 `None` 字面量，永远扫不到。operator 的真实来源是 `resolve_operator` 的上游实参 |
| 5 | **没去掉尾逗号** | Rust 多行实参允许尾逗号 ⇒ 去空白后是 `txn,None,None,`，`ends_with("None,None")` 恒 false |

> 五次里有四次是**静默漏**（判据绿着放过缺陷），只有一次是误报。
> 静默漏比误报危险得多：误报会逼你回看，静默漏只会让你以为已经守住了。
>
> **唯一能抓住静默漏的是变异验证**——一个「改了但判据不变」的变异，
> 就是在说「判据没看见」。但变异本身也会骗人（见 §7 M2 的第三次）。
>
> 第 4 条最值得记：**判据要盯「信息的上游」，不是「调用的下游」**。
> 下游收到的是变量，变量名里没有信息；上游的实参才有。

### 4.2 `audit_ledger_reasons_must_not_assert_unverifiable_coverage`

禁止 `why` 里出现「主体已审计」「两者已审计」「组本身已审计」「那条已审计」
「已记录成员集合」「含成员集合」这类**不可验证的覆盖断言**。

**为什么是「禁止」而不是「校验」**：
「XX 已审计」这句话有两个自由变量（XX 是哪张表、"已审计"指哪个动作），
在自然语言里解析它们需要一套引用语法；而引用语法一定下来，台账的写法就被判据
绑架了（写理由变成填表格）。更根本的是：**这个断言本身不承载信息** ——
能验证「表 A 随表 B 一起变更」的是**代码结构**，不是理由文本。

所以正确的落点是让理由写**实质判断**：「改一行之后，谁的能力变了 = 没人，因为……」。
可回码核实的写法是「全部变更入口都在 X 的事务内（已逐入口核实）」，
不是「X 已审计」这种免责声明。

> 这条断言**已经三次被证伪**（b469 一次、b470 两次）。
> 第一次可以说是疏忽，第二三次说明**允许写这种断言本身就是缺陷**。

## 5. 验证

| 项 | 结果 |
|---|---|
| 台账四条判据 | ✅ 全绿 |
| 审计相关测试 | ✅ 41 passed |
| 真机 E1–E4 | ✅ 全绿（见 §6） |
| 变异 3 处 | 见 §7 |

### 真机取证（`stepby-axum/scripts/verify_b470_delete_attribution.py`）

```
PASS  E1 sys_role#94043 删除审计带操作人  action=DELETE operator_id=1 operator_name=admin
PASS  E1 sys_role#94044 删除审计带操作人  action=DELETE operator_id=1 operator_name=admin
PASS  E2 sys_web_hook 删除审计带操作人  action=DELETE operator_id=1 operator_name=admin
PASS  E3 gen_table 删除审计带操作人     action=DELETE operator_id=1 operator_name=admin
PASS  E4 历史无操作人行保持原样（未被回填篡改）  历史 295 条仍为 NULL
```

E4 是关键的反向断言：**历史 NULL 行不回填**。审计是不可变日志，
回填等于篡改历史——它会让人以为「当时就记下了谁」，而事实是没有。

## 6. 探针过程中的两次环境修正（都不是缺陷）

1. **SSRF 防护拒绝了 `http://127.0.0.1:9/`** —— `400 禁止访问内网/保留地址`。
   这是**正确行为**，改用公网地址做探测。
2. `/system/webhook` 返回 404 —— 真实路由是 `/monitor/webHook`（驼峰大 W）。

## 7. 变异（3 处）

```
OK   M1 sys_web_hook 的 operator 改回 (None, None)      → 红
OK   M2 sys_role 的 audit_delete 把 operator 两列置空   → 红
OK   M3 往 sys_task 的 why 里塞不可验证断言              → 红
=== 全部 3 处变异均被捕获 ===
```

### M2 逃逸了三次，但三次的原因完全不同

| 第几次 | 现象 | 真因 |
|---|---|---|
| 1 | 绿 | 判据只扫 `record_change(`，看不到 `audit_delete(` 的实参 |
| 2 | 绿 | 判据用 `find(')')` 截断，`Some(operator_owned.as_str())` 里 `as_str()` 自带 `)` ⇒ 截在嵌套括号处 |
| 3 | 绿 | **变异选错了**：我只把 `operator_uid` 改成 `None`，保留 `Some(name)` —— `(None, Some(name))` 是**合法**的（回查补 id），本来就不该红 |

前两次是判据的缺陷，第三次是**变异自己的缺陷**。

> 这与 b463 的教训同族，但更狠：那次的变异是「编译失败」，`judge_fired` 能判出来；
> 这次的变异**编译通过、语义合法**，所以看起来像「判据没牙」。
> 判据绿的时候，除了怀疑判据，还要问一句：**这个变异真的对应判据要抓的那件事吗？**

## 8. §7 挂账剩余

| 项 | 说明 |
|---|---|
| 成员集合 diff 不可回溯 | `sys_scim_group` 的审计快照只有组抬头。要补齐需设计复合快照（抬头 + 成员 id 列表），本轮不做 |
| 其余 `(None, Some(name))` 的可靠性 | 这类调用依赖「按用户名回查 user_id」。回查失败时 `(0, name)` —— 名字在、id 缺。数量已降到 0，但**回查本身仍是脆的**（用户被删/改名就取不到）。长期应收敛为「所有写路径都透传 user_id」 |
