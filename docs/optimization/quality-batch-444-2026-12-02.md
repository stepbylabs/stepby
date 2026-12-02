# 优化批次 b444（2026-12-02）

> 本轮两组缺陷，都是**前几轮立过案却没扫全的同一族**，加上一个**真机才暴露的存量数据缺陷**。
> 它们共同的教训是：**"扫了一遍"不等于"扫全了"；白名单收录时不核对理由，等于永久免检。**

## 一、主案 A：导出侧「状态列」手写二元分支（9 处 / 6 个 handler）

### 1.1 缺陷本体

b439 修了 `MyLoginPanel`（筛选走字典、列渲染手写），b440 修了 5 个页面 + 1 个导出
（`jobGroup`）—— **但两轮都没系统扫过导出侧**。b444 把「界面走字典」与「导出走手写」
逐页对照，抓出 6 个 handler / 9 处：

| 导出 | 界面事实源 | 导出原写法 |
| --- | --- | --- |
| `sys_role_handler` status | `sys_normal_disable` | `if status=="0" {正常} else {停用}` |
| `sys_post_handler` status | `sys_normal_disable` | 同上 |
| `sys_user_handler` status | `sys_normal_disable` | 同上 |
| `sys_web_hook_handler` status | `sys_normal_disable` | `if … {启用} else {停用}` |
| `sys_web_hook_handler` log status | `sys_common_status` | `if … {成功} else {失败}` |
| `sys_job_log_handler` status | `sys_common_status` | 同上 |
| `sys_logininfor_handler` status | `sys_common_status` | 同上 |
| `sys_oper_log_handler` status | `sys_common_status` | `if … {正常} else {异常}` |

**两个后果**（与 b440 记录的逐字相同）：
1. **未知值被冒充**成某一档（字典版未命中显示原 code，至少可诊断）；
2. 管理员在字典页改名后**列表变了、导出不变**。

`sys_oper_log` 那处最刺眼：界面 `dict-tag` 显示「成功/失败」，导出写「正常/异常」——
**同一字段第三套词**。

### 1.2 刻意不改的两处（反向控制组）

`sys_dict_handler` 的 `dict_type_export` / `dict_data_export` **保留**手写分支：

- 它们导的就是字典表本身，查字典是**自引用**；
- 字典导出的用途是**备份/迁移/回灌**，原始 code 才可回灌。

这两处进了 `dict_self_export_keeps_raw_branch` 反向控制组。

## 二、主案 B：`webHook/log` 状态列手写分支（它的白名单误收录）

### 2.1 缺陷本体

`views/system/webHook/log/index.vue` 的**同一屏**里：

- 筛选下拉（第 23 行）：`<el-option v-for="dict in sys_common_status">`
- 列渲染（第 173 行）：`statusLabel(scope.row.status)`
- 详情（第 228 行）：`statusLabel(currentLog?.status || '1')`

而 `statusLabel` 是 `status === '0' ? t('...success') : t('...fail')`
—— 这是 b439 `MyLoginPanel` 的**逐字同形**。

### 2.2 它为什么躲过了 b440

该文件当时被登记进 `ACTION_TEXT_FILES`（动作语义白名单），
但本页**没有任何启停动作**（`handleStatusChange` / `changeStatus` 都是 0 处）。
`statusLabel` 是纯粹的列渲染。

**白名单的代价是"进名单即免检"** —— 收录时没核对"真有动作语义"，该页就被永久豁免了扫描。

### 2.3 修法与防线

- `statusLabel` 改 `selectDictLabel(sys_common_status.value, status)`（未命中返回原值）；
- 新增 `statusTagType()`：tag 颜色也从字典 `elTagType` 取，不再写死
  `status === '0' ? 'success' : 'danger'`（管理员加第三档时会被渲染成 danger，
  而字典里那档可能是 warning）；
- **反向控制组**：白名单里每个文件必须真含 `StatusChange|changeStatus`，
  否则判红要求移出。这条当场抓出另一个误收录（`monitor/alert`，该页根本没有
  status 二元分支，白名单纯属多收）。

⚠ 该控制组第一版只写 `handleStatusChange`，把 `SubReportSection`
（函数名是 `handleSubStatusChange`）误判成"无动作"⇒ 放宽到 `StatusChange` 才准。

## 三、主案 C：存量库内置字典缺档 / 重复（真机取证）

### 3.1 发现经过

真机验证主案 A 时，发现改了 `sys_normal_disable` 的 0 档标签后，**导出仍是「正常」**。
直查 `data/stepby.db` 才看到根因：

| dict_type | 注册表行数 | 库里行数 | 后果 |
| --- | --- | --- | --- |
| `sys_user_sex` | 3（男/女/未知） | **2** | **「男」整档消失** |
| `sys_normal_disable` | 2 | **3** | 同值重复（`dict_code` 1 与 6 都是 `0/正常`） |

其余 8 类完全一致。全库仅此两处异常。

### 3.2 「男」这档缺失是用户可见的

用户详情/编辑表单的性别单选里**没有「男」**；b442 新补的性别导出列对男用户
只能输出裸 `0`。这是本轮最有实际影响的缺陷。

### 3.3 成因

b439 把种子改成 `governance::BUILTIN_DICT_ROWS` 注册表（`dict_code` 从固定编号重排），
而老库里同类型同值的行**用的是旧编号**。启动兜底整段只做 `UPDATE`（按 `dict_code`
改英文列），**从不 INSERT** ⇒ 缺失档位永远补不上，旧编号行也永远不删。

### 3.4 修法

`ensure_builtin_dict_label_en` 末尾追加补齐段：

- **按 `(dict_type, value)` 判缺失**，不按 `dict_code`（编号是历史分配、各库可能不同，
  正是本缺陷的成因；`value` 才是语义键）；
- 缺失则 `INSERT`；`dict_code` 取注册表编号，若已被占用（老库编号漂移）
  改用 **全表 `MAX(dict_code) + 1`**，避免主键冲突；
- **补行失败不中止启动**（缺一档是体验退化，不是数据损坏），但 `WARN` 点名；
- **重复行只计数 + WARN，不删除**：删数据不可逆，而重复同值行的实际危害是
  "两个 code 指向同一档"，读侧 `dict_label_map` 后者覆盖前者、结果仍正确。
  真要清理应走一次性迁移（有明确撤销路径）。

### 3.5 修这个缺陷的过程中又踩三个坑（都必须记下来）

1. **`now_naive()` 的 Display 不带引号**：直接拼进 INSERT 让 SQLite 在 `-` 处断句
   （真机 WARN `near "09": syntax error`）。必须 `sql_text(&ts.to_string())`。
2. **`dict_code` 是全表主键，不是"每类型内部编号"**：第一版写
   `MAX(dict_code) WHERE dict_type = ?`，得到本类型的 3，+1=4 —— 而 4 已被
   `sys_show_hide` 占用 ⇒ `UNIQUE constraint failed`，该档仍然补不上。
   **失败只在 WARN 里**，所以"看起来跑了"和"真的补上了"是两件事。
3. **`cargo test` 不更新 exe**：改完 MAX 逻辑后跑测试全绿，但真机仍报旧错误——
   因为测试编的是测试二进制，`target/debug/stepby-axum.exe` 还是旧的。
   真机验证前必须 `cargo build` + 重启（`start-backend.mjs` 判定 `ALREADY_UP`
   时不会自动换 exe，这也是 b83 记录的坑）。

## 四、同类横向检索（铁律 3，四维度）

| 维度 | 检索键 | 命中 | 判定 |
| --- | --- | --- | --- |
| ① 同一判据 | `ExcelColumn` 内 `tr!` + `if` | 13 处 | 9 处改字典；2 处字典自导出保留（反向控制组）；2 处是布尔/数值（`enabled: bool`、`enabled: Some("1")`）不改 |
| ② 同一入口 | `status === '0' ? t(` | 剔除注释后 10 处 | 7 处是 `handleStatusChange` 的确认弹窗**动作语义**（"确认设为启用吗"）保留；1 处数值映射；1 处 tenant 确认文案保留；**1 处 `webHook/log` 真渲染 → 已修** |
| ③ 同一渲染分支 | `el-tag :type` 二元色档 | `webHook/log` 2 处 | 已改为 `statusTagType()` 走字典 `elTagType` |
| ④ 共享工具全部调用方 | `dict_label_map` / `dict_label_or_code` | 8 个 handler | 全部按同一语义调用；前端全量已跑 |

**白名单校验（新立的防线）**：`ACTION_TEXT_FILES` 每项必须真含 `StatusChange`，
防止再次误收录使某页永久免检。

## 五、判据与变异验证

新增判据 7 条（后端 +3 / 前端 +4）：

| 判据 | 位置 | 观测对象 |
| --- | --- | --- |
| 8 个导出的 status 列必须经字典 | `common/excel.rs::b444_export_status_dict` | 6 个 handler 的 `export`/`log_export` 函数体 |
| 字典自导出必须保留手写分支 | 同上 | `dict_type_export` / `dict_data_export` |
| `fn_body` 采集面自检 | 同上 | 切片必须拿到 `ExcelColumn` + `export_to_excel` |
| `statusLabel` 走 `selectDictLabel` | `statusDictSameRuler.guard.test.ts` | 剥注释后的源码 |
| tag 颜色由 `elTagType` 驱动 | 同上 | `:type` 不得出现 `status === '0'` |
| 该页确实 load 了字典 | 同上 | `useDict('sys_common_status')` |
| **白名单必须真有动作语义** | 同上 | 每个白名单文件的 `StatusChange` |

**变异 4 处，全部当场红**：

| # | 变异 | 红的判据 |
| --- | --- | --- |
| 1 | `sys_role` status 列改回手写分支 | 导出字典判据 |
| 2 | `sys_dict_handler` 手写分支被"统一"掉 | 反向控制组 |
| 3 | `statusLabel` 退回手写 | 白名单判据 + 正向判据（双保险） |
| 4 | tag 颜色退回二元 | tag 判据 |

⚠ 判据自身两个坑，都当场修正：
1. **判据自吞**：修复时我在同一函数里写了说明「原写法是 `if r.status == "0" {…}`」，
   按字面扫命中了**那段注释** ⇒ 正确实现上报红。改为先 `strip_comments` 再判。
2. **反向控制组正则过窄**：只写 `handleStatusChange` 会把 `handleSubStatusChange`
   （子报表变体）误判成"无动作" ⇒ 放宽到 `StatusChange`。

## 六、真机验证

| 项 | 结果 |
| --- | --- |
| `system/role/export` 状态列 | 「正常」（字典词） |
| `system/post/export` 状态列 | 「正常」（字典词） |
| `sys_normal_disable` 字典值 | 0→正常 / 1→停用（与界面一致） |
| `sys_common_status` 字典值 | 0→成功 / 1→失败 |

**改字典后重新导出**这一步暴露了主案 C（导出仍是「正常」→ 查出重复行），
这是本轮真机验证最有价值的副产品。

## 七、终态

- 后端全量 **3077 passed / 0 failed / 1 ignored**（+3，325.27s）
- 前端全量 **371 文件 / 3386 例全绿**（+4）
- `vue-tsc` 0 error；eslint / prettier 全绿
- 提交见下

## 八、本轮教训

1. **"扫了一遍"不等于"扫全了"**：b440 已立过「同一字段多套文案」的案，但它只扫了
   **界面渲染**这一面，导出侧整面没扫。本轮一对照就抓出 9 处。
   立案时的**扫描面（哪个目录/哪类文件/哪个层）必须写进台账**，否则下一轮无法判断"扫到哪了"。
2. **白名单收录必须核对理由**：`ACTION_TEXT_FILES` 把 `webHook/log` 收成"动作语义"，
   而该页根本没有启停动作 ⇒ 它的手写分支被永久豁免。**进名单即免检**，
   所以收录时要有反向控制组（本轮新立：白名单每项必须真含 `StatusChange`）。
3. **"只 UPDATE 不 INSERT"的兜底会留下永远补不上的洞**：启动兜底按 `dict_code` 更新，
   而老库编号已漂移 ⇒ 缺的档位永远缺失（真机上「男」整档消失）。
   **幂等兜底要按语义键（`(type, value)`）判断，不是按历史分配的编号。**
4. **判据自吞的第三种形态**：前两次是 `include_str!` 读整文件、注释里的反例原文；
   这次是**我在修复处写的说明文字**被同一函数的判据扫到。
   凡"判据扫某函数体"且"修复说明写在同一函数里"，一律先剥注释。
5. **真机验证不只是"验证通过"，它是发现新缺陷的手段**：主案 C 完全是
   「改字典 → 重新导出 → 发现没变」这条看似多余的追加动作挖出来的。
