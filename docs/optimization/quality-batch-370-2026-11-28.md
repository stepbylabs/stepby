# 质量批次 b370（2026-11-28）：身份/标识字段的首尾归一化

> 接 b368/b369。前两轮修的是「同一判据的另一个实现形态」（garde 属性 → 手写校验），
> 本轮的判据是**"什么算同一个名字"**：长度校验管不到首尾空白，而 `"admin "` 与 `"admin"`
> 在列表里长得一模一样。

## 一、立案（回码取证）

### 1.1 三条用户可感知的后果

`UserAddDto.user_name` 只有 `#[garde(length(chars, max = 30), length(min = 2))]`，
**没有字符集约束**，写入侧（`add_user`）与登录侧（`AuthService::login`）都没有归一化：

| # | 输入 | 修前行为 | 用户看到 |
| --- | --- | --- | --- |
| ① | `userName: "  "`（两个空格） | 通过 `min = 2` ⇒ **建出账号** | 用户列表里一个空行，点进去才知道登录名是两个空格 |
| ② | `userName: "admin "` | 与 `"admin"` **并存**（`uk_sys_user_name` 按字节判等） | 两个账号在列表里并排渲染，肉眼不可分——仿冒面 |
| ③ | 登录时粘贴出尾随空格 / U+200B | 查库按原串，未命中 | 「用户名或密码错误」，而库里根本没有这个字符串 |

③ 不是臆测：从网页、聊天、工单复制用户名时，尾随空格与零宽字符（U+200B/U+FEFF，
富文本复制的常见残留）是最常见的两种污染。它们**浏览器不可见**，用户与客服都无法自证。

### 1.2 为什么长度校验管不到

`length(chars, min = 2)` 数的是字符数，空格本身就是字符。所以 `"  "` 是**合法的两字符**。
b368 把计数口径从字节改成字符、b369 把 11 处手写判据改成字符——两轮都在正确答案上，
但**判据本身选错了维度**：长度不表达"这个名字是不是空的"。

### 1.3 同类：主数据标识字段全都没有归一化

按铁律 3 做横向检索，`min = 1` 的标识字段比用户名更松（一个空格就能过）：

| 服务 | 字段 | 约束 | 修前的坏形态 |
| --- | --- | --- | --- |
| `sys_post_service` | `post_code` / `post_name` | `min = 1` | `" "` 建出下拉里的空行 |
| `sys_role_service` | `role_key`（**权限判据**） | `min = 2` | `"role_key "` 与 `"role_key"` 并存成两个权限键 |
| `sys_dict_service` | `dict_type` / `dict_value` / `dict_label` | `min = 1` | 同上，且字典值参与业务判定 |
| `sys_config_service` | `config_key` | `min = 1` | 同键不同串 ⇒ 配置读取按精确键匹配会取不到 |
| `sys_menu_service` | `path` / `component` | 只有 `max` | 带尾随空格的 `path` 让前端路由**匹配不上**（静默 404） |
| `sys_dept_service` | `dept_name` | `min = 2` | 树里两个同名部门 |

`role_key` 与 `config_key` 是**判定键**（不是展示名），带空白的副本会让"按名字挑角色/按键读配置"
出现无法解释的行为差异——所以本轮把主数据也一并收口，而不是只修用户名。

## 二、落地

### B370-1：`utils::text_norm`（归一化的唯一实现）

- `trim_identity(&str) -> &str`：`trim_matches` 复合判据 = Unicode 空白 **或** 不可见零宽字符
  （U+200B/200C/200D/2060/FEFF、U+00AD）。用复合判据而不是"先剥空白再剥零宽"，
  是因为 `" \u{200B} "` 这类**交替嵌套**的输入只剥一轮会留残。
- `trim_in_place(&mut String)` / `trim_opt_in_place(&mut Option<String>)`。
- **刻意不做**：不 trim 中间空白（`"张 三"` 是合法姓名）；不 trim 密码（口令首尾空格可能是
  用户刻意的熵，静默去掉会让同一口令在登录/改密/API 三处算出不同哈希）；
  不把 `Some("")` 折成 `None`（编辑接口里 `None` = 不修改，折掉会让"想清空"变成
  "保存成功但值没变"——伪装成功）。

### B370-2：写入侧接线（18 个入口 / 44 次调用）

| 文件 | 入口 | 字段数 |
| --- | --- | --- |
| `sys_user_service` | `add_user` / `edit_user` | 4 / 3（user_name、nick_name、email、phonenumber） |
| `auth_service` | `register` / `login` | 1 / 1 |
| `sys_role_service` | `add_role` / `edit_role` | 2 / 2（role_name、role_key） |
| `sys_dept_service` | `add_dept` / `edit_dept` | 4 / 4（dept_name、leader、email、phone） |
| `sys_post_service` | `add_post` / `edit_post` | 2 / 2（post_code、post_name） |
| `sys_menu_service` | `add_menu` / `edit_menu` | 5 / 5（menu_name、path、component、perms、route_name） |
| `sys_dict_service` | `add/edit_dict_type`、`add/edit_dict_data` | 2 / 2 / 4 / 4 |
| `sys_config_service` | `add_config` / `edit_config` | 2 / 2（config_key、config_name） |

顺序要求写在每个入口的注释里：**归一化必须早于 `i18n::validate`**，否则等于按未归一化值
判 `min` —— `" "` 仍然长度 1、`"  "` 仍然长度 2。

### B370-3：读取侧 + 历史兼容

`AuthService::login` 在 `i18n::validate` 之前归一化用户名，于是：
- 以用户名为键的**限流计数**与**失败次数**也一并归一到同一键（同一个人不再被拆成多个计数桶）；
- `verify_user_credentials` 先按归一化名查，**未命中且原串不同时按原串再查一次**——
  修复前可能已存在带首尾空白的账号，一刀切会把它们永久锁在门外。

### B370-4：形状锁 `handler/identity_trim_guard.rs`（8 例）

- 腿①：18 个入口的函数体内 `text_norm::` 调用次数必须等于登记值（少 = 有人删了归一化，
  多 = 新增字段没回来登记）；
- 腿②：登录必须保留历史回退（两次按名查库 + `raw_username` 判定）；
- 腿③：全仓按用户名查库的**调用点**集合必须等于登记表（新增读路径先回答"归一化了吗"）；
  计数用带前导点的 `.find_by_user_name(` / `.get_active_user_by_username(`，
  仓库里的**定义**不会误入采集面；
- 腿④：零宽字符表与 `is_noise` 只允许住在 `utils/text_norm.rs`（防第二份实现）；
- 四个控制组：函数内计数只算目标函数 / 缺回退必须判红 / 定义行不计入 / 第二张零宽表必须判红。

### B370-5：行为用例 6 条（真实 app 栈）

`integration_tests/identity_trim.rs`：纯空白用户名 400 + 零写；`" it_trim_u "` / `" 张三 "`
归一化落库且带空白同名判重；登录容忍首尾空格与 U+200B；**历史带尾随空格账号仍能登录**
（直接改库造脏数据）；纯空白岗位编码 400；角色键归一化后同键判重。

## 三、同类检索（含证伪，不重复立项）

| 候选 | 结论 |
| --- | --- |
| `scim_service` 的 `userName` | **已受防护**：`.map(str::trim).filter(!is_empty)`（`scim_service.rs:456-460`） |
| OAuth 自动开户的用户名 | **证伪**：来自 `sanitize_username_fragment`，只保留 ASCII 字母数字（`sys_oauth_service.rs:131-142`） |
| 租户短码 → `{code}_admin` 管理员名 | **证伪**：`validate_tenant_code` 限定 `[a-z0-9_-]`（`sys_tenant_service.rs:3145-3156`），空格进不来 |
| 口令（password/old/new） | **刻意不 trim**：见 B370-1 的边界说明 |
| `remark` / 富文本正文 | **刻意不 trim**：自由文本的首尾空白可能是排版意图，且不参与任何判定 |
| 前端表单 | **不改**：后端是权威边界；前端再 trim 一次会形成两处口径（本项目最反复的缺陷形态） |

## 四、验证

| 面 | 命令 | 结果 |
| --- | --- | --- |
| 归一化工具单测 | `cargo test --lib -- text_norm` | **7 passed**（ASCII/全角/NBSP/6 个零宽字符/交替嵌套/中间空白保留/幂等/`Option` 语义） |
| 接线锁 | `cargo test --lib -- identity_trim_guard` | **8 passed**（4 条腿 + 4 控制组，18 个入口全部按次数对上） |
| 行为用例 | `cargo test --lib -- identity_trim::` | **6 passed**（真实 app 栈 + 真实 SQLite） |
| 全量后端 | `cargo test --lib` | **2775 passed / 0 failed / 1 ignored**（b369 为 2754，本轮 +21） |
| clippy / fmt / rustdoc | `cargo clippy --lib --tests -- -D warnings`、`cargo fmt --all -- --check`、`cargo doc --no-deps --document-private-items` | 绿（0 warning） |
| 文档门禁 | mdtable / heading / dup / docdelta / docnum / entryglue / mdsurface | 绿 |

### 变异实证（两处，其中一处抓出了**测试自己的缺陷**）

1. **删掉 `add_post` 的两行归一化** ⇒ 锁报
   `sys_post_service.rs pub async fn add_post: 归一化调用 0 次，登记 2 次`，
   且 `whitespace_only_post_code_is_rejected` 判红并回显
   **`实际: HTTP 200 OK {"code":200,"msg":"新增成功"}`**——纯空白岗位编码真的建出来了。
2. **删掉 `add_user` 的四行归一化** ⇒ 首次运行时
   `whitespace_only_username_is_rejected` **仍然是绿的**。查明原因是**测试自己的缺陷**：
   载荷把邮箱从用户名派生，`"  "` 对应的邮箱是 `@stepby.test`（非法），`garde(email)`
   抢在用户名判据之前返回 400——判据被掩蔽。改成从手机号派生邮箱后，同一次变异立即判红：
   `实际: HTTP 200 OK {"code":200,"msg":"新增用户    成功"}`（回显里那两格空白就是落库的名字）。
   这条记下来的价值：**变异测试也必须被怀疑**，"绿"可能是别的判据挡在前面。
3. 同一批还抓到一个构建陷阱：还原变异用 `mv *.bak` 会把 mtime 带回**变异前**，
   cargo 认为源码没变而**复用变异版本的产物** ⇒ 单跑绿、全量红的假红。纪律改为
   还原后 `touch` 相关文件（见记忆日志）。

## 五、终态

- 全量后端：`cargo test --lib` **2775 passed / 0 failed / 1 ignored**。
- 前端：本轮无前端改动（`stepby-vue` 不产生提交，因此没有新的 lint-staged 备份）。
- 提交：`stepby-axum`（B370-1..5）、根仓（本台账 + CHANGELOG + 子仓指针）。
- 悬挂审计：`dangling_audit` 复核；`eolcheck` 三仓复核。
