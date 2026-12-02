# 优化批次 b446（2026-12-02）

> 本轮三组缺陷，共同形状是**「用历史编号当语义键」**与**「同一事实存在两套选行规则」**。
> 其中主案 B 是 **b444 那次修复引入的新缺陷**——上轮的修改只改了"判缺失"的键，
> 漏了同一个函数里"回填英文"两条 UPDATE。

## 一、主案 A：webHook `status` 写入侧缺值域闸（功能性静默失效）

### 1.1 立案取证

`sys_web_hook_service::normalize`（改前）：

```rust
let status = status.clone().unwrap_or_else(default_enabled_status);
```

—— **只给默认值，不校验值域**。而 DTO 侧 `WebHookAddDto::status` 只有
`#[garde(length(chars, min = 1, max = 1))]`（**只限长度**），于是 `"7"` / `"x"` 都能落库。

### 1.2 后果是功能性静默失效（比"文案/颜色不对"严重）

派发链只取 `status = '0'`：

```rust
// src/repository/sys_web_hook.rs:52
pub async fn find_all_enabled(&self) -> Result<Vec<(i64, Vec<Model>)>, DbErr> {
    let rows = SysWebHook::find()
        .filter(Column::Status.eq("0"))
```

非法值 ⇒ 该回调 **永不投递，且无任何报错**；管理员在列表里能看到这个非法值，
却没有任何线索说明它为什么不生效。

### 1.3 为什么这明确是缺陷而不是"边角"

**同一文件里 `change_status`（启停接口）有正确的闸**：

```rust
// src/service/sys_web_hook_service.rs:1262
pub async fn change_status(&self, id: i64, status: &str, operator_tid: i64) {
    if status != "0" && status != "1" {
        return Err(ServiceError::bad_request(&crate::tr!("error.common.invalid_param")));
    }
```

⇒ 同一个 `status` 字段**两条写入路径、两种校验强度**：绕过启停接口走
`POST/PUT /monitor/webHook` 就能写入任意值。这不是"漏了一处"，是**规则不唯一**。

### 1.4 落法

`normalize` 签名改为 `Result<..., ServiceError>` 并接线到 `ensure_yn_status`
（全仓 88 处同口径：trim 后必须恰为 `"0"`/`"1"`），错误文案沿用 `change_status`
的 `error.common.invalid_param`（同一字段的错误不说两套话）。

两个调用点（`add` / `edit`）补 `?`。`edit` 的"未传时保持现值"语义**不受影响**
（`dto.status.or(Some(existing_status))` 先取现值再进 `normalize`）。

## 二、主案 B：内置字典英文被按 `dict_code` 打串（**b444 引入**）

### 2.1 真机取证

```
dict_code=1  sys_normal_disable  0  正常  dict_label_en='Male'   ← 错
dict_code=6  sys_normal_disable  0  正常  dict_label_en='Enabled'
dict_code=7  sys_normal_disable  1  停用  dict_label_en='Disabled'
```

`sys_normal_disable` 的「正常」英文是 **`Male`**——那是 `sys_user_sex / 0 / 男` 的英文。

链路：前端 `utils/dict.ts:21` 是 `labelEn || labelZh`（**非空即采用**）
⇒ **en-US 界面下「正常」显示成 "Male"**。

### 2.2 成因（两重破损，同一根因）

`ensure_builtin_dict_label_en` 的两条 UPDATE 原先按 `dict_code` 定位：

```sql
UPDATE sys_dict_data SET dict_label_en = ? WHERE dict_code = ? AND dict_label_en IS NULL
UPDATE sys_dict_data SET dict_label_en = ? WHERE dict_code = ? AND dict_label_en = dict_label
```

而 `dict_code` 是**历史分配、各库不同**的主键。老库里 `sys_normal_disable` 的
「正常」占着 `dict_code=1`（b444 记录的"旧编号行"），注册表 `code=1` 却是
`sys_user_sex / 0 / 男 / Male`。于是：

| 破损 | 表现 |
| --- | --- |
| **打错行** | `Male` 被写进 `sys_normal_disable/正常` |
| **打不到** | 注册表的 `code=6` 在库里属于别的行 ⇒ 本该修正的行永不命中（旧行英文一直是伪翻译值） |

**这与 b444 补齐段是同一个结论**：b444 已经把"判缺失"改成按 `(dict_type, value)`，
**但漏了"回填英文"这两条 UPDATE**——同一个函数里两种定位键并存，改一半等于没改。

### 2.3 落法（三件一起，缺一不可）

1. **两条 UPDATE 改按 `(dict_type, dict_value)` 定位** ⇒ 编号漂移不再影响命中，
   且**结构上不可能串到别的类型**；
2. **加"交叉修正"段**：只加限定只能防新增，**已经写错的存量行不会自己好**
   （它们现在既不 NULL、也不等于 `dict_label`，两条 UPDATE 都不命中）。
   判据必须窄到能区分"被打错"与"管理员自己填的"——只认一种精确形状：
   该行 `(dict_type, value)` 与注册表一致，但 `dict_label_en` **恰好等于另一条
   注册表记录的 `en`，且那条属于别的 `dict_type`**（注册表 29 条 `en` 全局唯一，已核实）。
3. **反向控制组**：管理员自己填的英文**不得被启动兜底覆盖**（否则字典页的编辑
   功能形同虚设——这与铁律里"回收类语句禁止挂启动兜底"是同一形状的风险）。

### 2.4 真机闭环

修复前 `dict_code=1` 的 `dict_label_en = 'Male'`；重启后启动兜底把它改成 `Enabled`，
接口 `/system/dict/data/type/sys_normal_disable` 返回：

```
code=1 value=0 zh=正常 en=Enabled  listClass=''
code=6 value=0 zh=正常 en=Enabled  listClass=primary
code=7 value=1 zh=停用 en=Disabled listClass=danger
```

`sys_user_sex` 的「男」仍是 `Male`（对照类型没被改坏）。

## 三、主案 C：文案与色档可能来自**不同的字典行**

### 3.1 立案取证

`selectDictLabel`（文案）与 `selectDictTagType`（色档）是两个独立函数、各自遍历。
b445 给 `selectDictTagType` 加了"跳过空档位"的择优，**但 `selectDictLabel` 仍是首个匹配**
⇒ 两个函数的选行规则不同 ⇒ 重复 `dict_value` 时会拼出**字典里不存在的组合**：

```js
datas = [ {value:'0', label:'A', elTagType:''},      // 首行：有文案、无档位
          {value:'0', label:'', elTagType:'primary'} ] // 次行：无文案、有档位
// 修前：label→'A'（首行）   tagType→'primary'（次行）
//       ⇒ 单元格显示「A + 蓝色」，而这两样东西从未出现在同一行
```

### 3.2 为什么真机上"看不出来"

真机 `sys_normal_disable` 的重复两行在修复主案 B 之后 `zh`/`en` 已完全一致，
只剩 `listClass` 差异（b445 已处理）⇒ **碰巧没坏，不是结构上不会坏**。
只要管理员改其中一行的文案，缺陷立刻可见。

### 3.3 落法：选行规则只留一份

抽出 `pickDictRow(datas, value)`：按「信息更全」打分（label 非空 +1、档位合法 +1），
取**得分最高**的行，同分取**最先出现**的；`selectDictLabel` 与 `selectDictTagType`
**都调它、用同一个偏好**（偏好不同等于规则有两份，只是把缺陷挪了位置）。

这同时保持了两条既有语义：

- 单行场景（绝大多数）与改造前**逐字一致**；
- 未命中仍返回**原值**（不是空串），与服务端 `dict_label_or_code` 同口径。

## 四、同类横向检索（铁律 3，四维度）

| 维度 | 检索键 | 命中点 | 判定 |
| --- | --- | --- | --- |
| 同一判据 | `length(chars, min = 1, max = 1)`（用长度代替值域） | 全仓 19 处 / 10 文件 | **只 1 处真缺陷**（webHook `normalize`）。其余逐处回码：`dept`/`menu`/`report`/`role_service` 有 `ensure_yn_status`；`job`/`notice` 有 `validate_*_enum`；`alert` 有 `validate_enabled`；`report_board` 有 `validate_enabled`；`tenant`/`tenant_domain` 有内联 `!= "0" && != "1"`；`role_handler`/`user_handler` 的启停 DTO 由服务层 `ensure_yn_status`/`normalize_user_status` 兜住 |
| 同一入口 | 写入 DTO 里 `status`/`enabled: String` 字段 | 13 处 | 逐个核对写入路径，仅 webHook 新增/编辑缺闸 |
| 同一入口 | 按 `dict_code` 定位的 `UPDATE`/`DELETE` | 产品代码 **0 处**（其余都在测试内断言里） | 已清零 |
| 同一判据 | 前端"从重复集合里取一个" | `selectDictLabel`/`selectDictTagType`/`DictTag` | **文案与色档同缺陷 ⇒ 已收敛**；`DictTag` 用 `v-for` 渲染全部匹配项，语义不同 ⇒ 不改（写进说明） |

**判"不同"的两处依据**（防"顺手统一"）：

- `DictTag` 是"把所有匹配项都渲染出来"，重复行在视觉上并列，**不需要选一个**；
  而 `selectDictLabel`/`selectDictTagType` 必须**单选**。同一份数据两种消费方式，
  "重复"的语义不同。
- `role_handler` / `user_handler` 的 `length(1,1)` 看着像缺闸，但值域闸在服务层
  （`update_role_status` → `ensure_yn_status`；`update_user_status` → `normalize_user_status`）
  ——**handler 只做 DTO 形状、服务层做值域**是本仓既有分层，不算缺陷。

## 五、判据（6 条，3 处变异验证）

| 位置 | 条数 | 内容 |
| --- | --- | --- |
| `sys_web_hook_service::tests` | 3 | 非法值（`7`/`x`/`2`/``/`  `/`01`/`true`）一律 400 · 合法值与缺省照常通过 · **签名必须 `Result` 且接线 `ensure_yn_status`**（形状锁） |
| `initialize::schema::b444_tests` | 4 | 英文回填不得跨类型 · **已被打错的存量行必须被修正** · 管理员自填不得被覆盖（反向控制组）· **定位键必须 `(dict_type, dict_value)`**（形状锁） |
| `selectDictTagType.test.ts` | 3 | 文案与色档必须来自同一行 · 信息更全的行优先 · 单行场景与改造前逐字一致 |

### 变异验证（3 处）

| # | 变异 | 结果 |
| --- | --- | --- |
| 1 | 删掉 `normalize` 的值域闸 | **红 2 条**（行为判据 + 形状锁） |
| 2 | `normalize` 签名改回非受检 | **测试代码编译失败**（调用点 `.expect()` 不再存在）——最硬的判据 |
| 3 | 英文回填改回 `dict_code` 定位 | **红 1 条**（形状锁） |
| 4 | 删掉交叉修正段 | **红 2 条**（存量修正 + 形状锁） |
| 5 | `selectDictTagType` 回到独立遍历 | **红 1 条**（文案/色档同源） |

⚠ **变异 3 第一版是绿的**，必须记下来：行为判据 `english_backfill_must_not_cross_dict_type`
在"定位键改回 `dict_code`"时仍通过——因为紧随其后的「交叉修正段」也按
`(dict_type, value)` 定位，它把打错的行**顺手修回来了**，外部观察到的最终状态一样。
这是"判据被别的路径抢先修正"的假绿（b370 记录过同形：非法邮箱先被 `garde(email)` 拒
⇒ 用户名判据被掩蔽）。因此补了**形状锁**直接观测 UPDATE 的定位键。

⚠ 同理，主案 C 的判据第一版（`label:'正常(旧行)'` + `label:'启用'`）在变异下也是绿的
——两种数据形态下两个函数恰好都选到同一行。实测筛过 3 种组合才找到唯一能暴露差异的：
**首行有文案无档位 + 次行无文案有档位**。

## 六、真机验证（`tests/e2e/webhook-status-probe-b446.mjs`）

一个探针两组腿，可反复跑（自建数据 → 验证 → 自动清理）：

**A 组（webHook status 值域）**

```
addWithInvalidStatus  {"httpStatus":400,"code":400,"msg":"status 取值非法（仅允许 0=正常 / 1=停用）"}
addWithValidStatus    {"httpStatus":200,"code":200,"msg":"新增成功"}
validStatusStored     {"found":1,"status":"1"}
editWithoutStatus     {"httpStatus":200,"code":200,"msg":"修改成功"}
statusAfterEditWithoutIt {"status":"1","expect":"1"}
```

**B 组（字典英文不串行）**

```
sys_normal_disable: code=1 en=Enabled / code=6 en=Enabled / code=7 en=Disabled
sys_user_sex:       code=723 男 en=Male / code=2 女 en=Female / code=3 未知 en=Unknown
```

三条证据链：① 非法值确实被 400 拒（不是 200 + 落库）；② 合法值原样落库 `1`；
③ 编辑不传 status 时原值保持（部分更新语义没被闸改坏）；④ 字典每一行英文都正确，
且对照类型 `sys_user_sex` 没被改坏。

探针踩的坑（值得记）：`targetUrl` 不能用 `127.0.0.1`/`localhost`
——SSRF 闸明确拒收内网/保留地址（实测 400「禁止访问内网/保留地址 127.0.0.1」），
改用公网域名（探针从不真的发送）。路由是 `/monitor/webHook` 不是 `/system/webhook`。

## 七、验证

| 项 | 结果 |
| --- | --- |
| `sys_web_hook_service` | **30 passed**（+3） |
| `initialize::` | **87 passed** |
| `sys_dict` | **8 passed** |
| 前端字典工具 | **48 passed**（+3） |
| 前端受影响页面（dict/monitor/dashboard） | **137 passed** |
| 前端全量 | 见 §九 |
| `vue-tsc --noEmit` | 0 error |
| `cargo clippy -D warnings` / `cargo fmt` | 干净 |
| 变异验证 | 5 处（含 2 处"第一版假绿"） |

## 八、挂账

**无。**

## 九、本轮教训

1. **"改了一半"比"没改"更危险**。b444 把补齐段的键改成 `(dict_type, value)`，
   却把同一个函数里"回填英文"的两条 UPDATE 留在 `dict_code` 上——于是**修完仍然错**，
   而且因为"已经改过一次"，下一轮更难被怀疑到。**改一类的时候要数清楚这一类有几处**，
   不能只改手上正在看的那一处。
2. **编号不是语义**。`dict_code`、`id`、`sort` 这类历史分配的编号，一旦被当作
   跨库/跨版本的定位键，漂移就会把写操作打到别的记录上。**定位键必须是语义键**
   （`(dict_type, dict_value)`），这是本轮两处缺陷（打错行 + 打不到）的同一根因。
3. **"加了限定"只防新增，治不了旧账**。加 `dict_type` 限定之后错值不再产生，
   但已经写进库的 `Male` 不会自己好——它们既不 NULL、也不等于 `dict_label`，
   两条 UPDATE 都不命中。**修复必须同时回答"新数据怎么办"和"旧数据怎么办"**。
4. **判据可能被别的路径抢先修正**（本轮变异 3 第一版假绿）。当修复包含"新增 A +
   新增 B 兜底"时，只测最终状态无法分辨 A 有没有生效——**B 会把 A 的错误掩盖掉**。
   要么单独观测 A（形状锁），要么让 B 不存在于该用例里。
5. **"碰巧没坏"不等于"不会坏"**。主案 C 在真机上完全看不出来，因为重复的两行
   文案恰好一致。**判断某处是否缺陷，不能只看当前数据下的表现**，要看
   "换成另一组合法数据会怎样"——这正是我上一轮把 `selectDictLabel` 判成"不同类"时
   漏掉的问法（当时的理由是"label 无空值"，但真正的风险是"两行 label 不同"）。
