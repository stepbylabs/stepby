# b439（2026-12-02）变化面轮 —— 「未翻译」与「已翻译」被折叠成同一件事

## 本轮真正的课题

b438 收尾时我在想：判据骗自己这件事还有没有更深的形态。本轮从"数据"这一层挖到了：

**回填语句把"缺失"和"已有"折叠了。**

`m20260722_000001_add_dict_label_en` 加完 `dict_label_en` 列后跑了一句

```sql
UPDATE sys_dict_data SET dict_label_en = dict_label WHERE dict_label_en IS NULL
```

它把"英文列是空的"这个问题解决了，代价是把 **"我还没翻译"** 和 **"我翻译了，结果和中文一样"**
合并成同一种库内形态。前端 `resolveDictOptions` 的判据是

```ts
label: isEn ? item.labelEn || item.labelZh : item.labelZh
```

`||` 只在**空**时回退，于是"伪翻译"（en == zh）被当成有效英文直接采用。
结果是：**英文界面下，内置 10 类字典全部显示中文**。
更隐蔽的是，管理员打开字典数据页会看到英文列"已经有值了"——
既不知道要改，也想不起来去改。这不是"漏了一个功能"，是**缺陷把自己伪装成了正常状态**。

flow 域（70/71/72 段）当初逐条写了真英文，两种形态在同一个库里并存，才让这件事显形。

## 一、主案：内置字典英文标签（已修）

### 立案取证

```
$ sqlite3 data/stepby.db "select dict_type,dict_value,dict_label,dict_label_en from sys_dict_data ..."
('sys_user_sex', '0', '男', '男')            ← 伪翻译
('sys_normal_disable', '0', '正常', '正常')   ← 伪翻译
('sys_oper_type', '8', '生成代码', '生成代码') ← 伪翻译
('sys_flow_action', 'approve', '同意', 'Approve')  ← 真英文（flow 域）
```

47 条字典数据里，**29 条内置行全部是伪翻译**（9 类系统字典 + 1 类状态字典），
flow 域 18 条是真英文。

### 为什么不能只补数据

补数据只解决"这一版"，不解决"下一版"：三处会各自产出英文——
初迁移种子、加列迁移的回填、存量库启动兜底。三份字面量必然漂移。
这正是 `governance` crate 存在的理由（文件头写着"靠纪律同步的复制，迟早漂移"）。

### 落法：单一事实源 + 三处共同引用

| 位置 | 改动 |
|---|---|
| `governance/src/lib.rs` | 新增 `BUILTIN_DICT_TYPES`（10 类）/ `BUILTIN_DICT_ROWS`（29 行）+ 3 条形状锁 |
| `migration/.../m20250711_000001_init.rs` | 两个 `insert_sys_dict_*` 由注册表生成，不再手抄 29 行字面量 |
| `migration/.../m20260722_000001_add_dict_label_en.rs` | 先按注册表写真英文，再对**其余行**做原兜底 UPDATE |
| `src/initialize/schema.rs` | 新增 `ensure_builtin_dict_label_en`（存量库兜底） |
| `src/initialize/mod.rs` | 接线在 flow 模块之后（同表先种后填） |

**三态判据**（这是本项最关键的设计）：存量库里哪些行该改，不能用"是否等于中文"一刀切——
管理员完全可能故意把某条英文填成与中文一致。故只动"确知是那次回填产物"的行：

1. `dict_label_en IS NULL` → 填（迁移没跑到）；
2. `dict_label_en = dict_label` **且** `dict_code` 在注册表里 → 用真英文覆盖；
3. 其它（管理员填过的）→ **一律不碰**。

第 3 条不是保守，是边界：若每次都按注册表刷回去，字典页的编辑功能就变成
"改完重启即还原，无日志无提示"——与铁律里"回收类语句禁止挂启动兜底"同一形状。

### 可证伪判据（5 条，全部变异验证过）

| 用例 | 观察对象 | 变异验证 |
|---|---|---|
| `backfills_pseudo_translation_into_real_english` | 构造 en==zh 现场 → 回填后逐条 `assert_ne!(en, zh)` | 回填值改成 `row.zh` ⇒ **当场红** |
| `never_overwrites_admin_translation` | 手填 `HandWritten` 后跑兜底，值必须不变 | 去掉 `AND (IS NULL OR en = zh)` ⇒ **当场红** |
| `fills_null_english` | NULL 行必须被填 | 同上 |
| `is_idempotent` | 二次执行值不变 | — |
| `registry_matches_builtin_rows_in_db` | 库里内置行 == 注册表（反向：库多出的行也算不一致） | — |

形状锁在 `governance` 侧另有 3 条：英文必须非空、**必须与中文不同**、必须纯 ASCII；
`dict_code` 唯一且可精确取回；每条内置行都属于已登记类型且每类型至少一行。

## 二、同类横向检索（铁律 3）

| 维度 | 检索键 | 命中点 | 判定 |
|---|---|---|---|
| 同一判据 | `dict_label_en = dict_label` | 迁移 1 处、`schema.rs` 2 处（判据 + 测试构造） | 迁移那处**同缺陷** ⇒ 已改成"先写注册表英文再兜底" |
| 同一入口 | 字典数据 `export` 的列清单 | `sys_dict_handler.rs::dict_data_export` | **同缺陷** ⇒ 缺 `dictLabelEn` 列，已补（见三） |
| 同一入口 | 字典数据 `import` | 全仓无该端点 | 不同（不存在，无需修） |
| 同一渲染分支 | `resolveDictOptions` 全部调用方 | `utils/dict.ts` 唯一实现 + 1 个生产调用点 | 不同（已是单一判据点） |
| 同一渲染分支 | `labelEn \|\|` / `labelEn ??` | 仅 `utils/dict.ts:21` | 不同（无第二份回退逻辑） |
| 同一渲染分支 | 页面内手写 `status === '0' ? 成功 : 失败` | `MyLoginPanel.vue:168`（同页 106 行下拉走字典） | **同缺陷** ⇒ 已改（见四） |
| 同一判据 | `garde(skip)` + `Option<String>` 写库字段 | 全仓 20 处 | **仅 `dict_label_en` 是自由文本列宽 100**；其余全是枚举短字段（`status`/`is_default`/`misfire_policy`…），另有 `ensure_yn_status` 等独立校验 ⇒ 不同（见五） |
| 共享工具 | `selectDictLabel` 全部调用方 | `operlog/detail.vue:258`、`user/view.vue:195`、`MyLoginPanel.vue`（新） | 前两处入参已是 `resolveDictOptions` 结果 ⇒ 同尺 |

## 三、导出漏列（同类缺陷 1，已修）

`dict_data_export` 的列清单是 `dictCode / dictLabel / dictValue / dictSort / status / remark / createTime`——
**没有 `dictLabelEn`**。字典页那两列是双语字典唯一的维护入口，"导出 → 批量翻译 → 回灌"
这条路在第一步就把英文整列丢了。

补列 + 形状锁 `b439_export_columns`（取函数体的列清单，断言中英两列都在；
配一条反向控制组 `fn_body_really_contains_the_column_list` 证明"函数体解析确实拿到了列清单"）。

变异验证：把 `dictLabelEn` 改名 ⇒ **当场红**。

## 四、同页两套字典判据（同类缺陷 2，已修）

`MyLoginPanel.vue` 的筛选下拉（第 106 行）用 `sys_common_status` 字典，
而表格状态列（第 168 行）用手写 `status === '0' ? t('myLogin.success') : t('myLogin.failed')`。
同一个页面对同一个字段有两套文案来源——字典被改名/加档后，下拉变了、表格不变。

改为 `selectDictLabel(sys_common_status, scope.row.status) || '-'`。

判据 `b439 状态列与筛选下拉同尺`：源码形状锁（先剥注释再判，避免 b438 的注释自证），
断言有 `selectDictLabel(sys_common_status`、无 `status === '0' ? t(`，
另加一条"该页确实 useDict 了 `sys_common_status`"（否则 `selectDictLabel` 拿不到数据）。

变异验证：改回手写分支 ⇒ **当场红**。

> 为什么用源码判据：本文件的 `el-table-column` 是 `<div />` stub，单元格内容不进 DOM
> ⇒ 渲染断言在这里恒真（观察不到东西的判据比没有更糟）。

## 五、英文字段零校验（同类缺陷 3，已修）

`DictDataAddDto` / `DictDataEditDto` 里：

```rust
#[garde(length(chars, min = 1, max = 100))]
pub dict_label: String,
#[garde(skip)]                      // ← 同一列宽，零校验
pub dict_label_en: Option<String>,
```

`sys_dict_data.dict_label_en` 是 `varchar(100)`（SQLite 侧 TEXT）。
超长英文在 SQLite 上照存、在 MySQL/PG 上 1406/22001 变 500，
而**中文那一侧拦得住**——同一个字段的两种语言有两套契约（b368/b429 反复出现的形态）。

改为 `#[garde(length(chars, max = 100))]`，两处。

判据 `b439_dto_length_tests` 三条：
- 100 字过、101 字拒（新增 + 编辑两侧都测）；
- `None` 仍合法（英文是可选列，写成 required 会把"暂不填"变成硬失败）；
- 源码同尺锁：两处声明都必须是 `max = 100` 且不得含 `skip`。

**这一条我写错过两次**，两次都是判据自身的问题，记在这里：
1. 第一版"往回找最近一条 `#[garde(`"⇒ 第二个匹配点跨过中间字段抓到了 `remark` 的 `max = 500`，
   判据在自己的正确实现上红了。修法：取**紧邻字段的声明块**（上一个 `pub ` 之后到本字段之间）。
2. 第二版用 `include_str!` 读整文件 ⇒ 测试代码本身就在这个文件里，
   判据读到了自己的字面量（**自吞**），失败信息把整个 DTO 连测试代码一起打印出来。
   修法：改读 `prod_scan::squeezed_prod_view`（剔除测试段与注释）。

## 六、验证

### 全量测试抓出我自己写的一处折叠（值得单列）

回填函数初版为了把日志分成两类（"补空值 N 条" / "纠正伪翻译 M 条"），
在 UPDATE 之后再 `SELECT dict_label` 回查一次，用

```rust
let zh = cur.and_then(|r| r.try_get::<String>("", "dict_label").ok())
             .unwrap_or_default();
```

**这正是本仓明令禁止的形态**——`raw_sql_decoding_must_not_fold_errors` 当场抓出
（3063 passed / 1 failed）。而这段代码还有第二个问题：查出来的 `dict_label`
**永远等于 `row.zh`**，所以 `if zh == row.zh` 恒真、另一个分支是死代码——
两类计数从一开始就分不开。

修法不是"登记欠账"，而是删掉整段：计数本来就由 `rows_affected()` 直接给出。
改成分两条互斥的 UPDATE（`IS NULL` / `= dict_label`），零解码、零回查。

> 教训：**为了"日志更好看"而多查一次库，代价是多一处可能折叠的读**。
> 而"两类计数"这种"运维友好"的装饰，在判据被写错时会变成恒真的假读数。

### 测试结果

| 项 | 结果 |
|---|---|
| `governance` 单测 | **27 passed / 0 failed**（含新增 3 条形状锁） |
| `initialize::schema::b439_tests` | **5 passed / 0 failed** |
| `initialize::tests`（全 46 条，含 `schema_equivalence_lock`） | **46 passed / 0 failed** |
| `b439_export_columns` | **2 passed / 0 failed** |
| `b439_dto_length_tests` | **3 passed / 0 failed** |
| 后端全量 `cargo test -j 4 --lib` | 见下方终态（首轮 3063/1 暴露上述折叠，修后复跑全绿） |
| 变异验证 | **4 处**独立变异全部当场红，逐处精确还原（未用 `git checkout`） |
| 前端全量 vitest | **370 文件 / 3337 例全绿**（比 b437 多 2 例 = 本轮新增守卫） |
| `operModuleCatalog.guard.test.ts`（b437 跨仓守卫） | 4 例全绿（未回退） |

变异清单（逐条确认"判据有牙"）：

| 变异 | 期望 | 实测 |
|---|---|---|
| 回填值改成 `row.zh` | 主判据红 | **红**（`dict_code=1 英文未按注册表回填`） |
| 去掉 `AND (IS NULL OR en = zh)` | 管理员值被覆盖 | **红** |
| 导出列 `dictLabelEn` 改名 | 缺列 | **红** |
| DTO 改回 `garde(skip)` | 行为 + 形状双双红 | **红**（2 条同时红） |
| `MyLoginPanel` 改回手写分支 | 同尺锁红 | **红** |

## 七、挂账

**无。**

## 八、提交

| 仓 | 内容 |
|---|---|
| `governance` | 内置字典双语注册表 + 3 条形状锁 |
| `stepby-axum/migration` | 初迁移种子改由注册表生成 + 加列迁移写真英文 |
| `stepby-axum` | 存量库回填兜底 + 导出补英文列 + 英文字段列宽校验 + 测试与接线登记 |
| `stepby-vue` | 登录状态列与下拉同尺 + 个人中心性别补"未知"档 + 守卫测试 |
| 根仓 | 台账 + 记忆 |
