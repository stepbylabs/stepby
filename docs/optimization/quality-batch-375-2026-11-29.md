# 质量批次 b375（2026-11-29）：联系方式判据的通道盘点——"先回答语义是否相同，再决定是否统一"

> b374 的方法论（按语义盘点全部字段再逐个看判据）本轮施加到**联系方式**上。
> 立案过程中经历一次重要的**定性反转**：`is_valid_email` 两份同名实现起初被当作
> "b371 式漂移副本"，回码后发现是**两条语义各有判据**（通知收件邮箱刻意宽松，
> 是 b144 跨仓契约）——错误收口会砍掉自托管 SMTP 的合法能力。本轮的落地是
> "改名消歧 + 各归各家 + 单源锁"，而不是统一。

## 一、立案（回码取证）

| 通道 | 修前判据 | 位置 | 矛盾 |
| --- | --- | --- | --- |
| dept `phone`（add/edit） | `length(chars, min=1, max=11)` 只查长度 | `sys_dept_service.rs:59` | 前端 pattern `1[3-9]\d{9}` + maxlength=11 ⇒ **API 可存 `abcdefghijk`，同一行界面编辑被前端 pattern 拒**（b373 矛盾的 dept 版） |
| tenant `contact_email` | **无任何判据**（DTO 未接 garde，b374 已证） | `sys_tenant_service.rs:744/793` | 前端 `type: 'email'` 承诺格式 ⇒ API 绕过 |
| tenant `contact_phone`/`contact_email` 长度 | 无判据 | 同上 | 列宽 VARCHAR(20/64)、前端 maxlength=20 ⇒ API 超长写入 **MySQL 500 / SQLite 静默超长**（方言分叉） |
| report 订阅收件邮箱 | `is_valid_email`（宽松） | `sys_report_service.rs:364` | 与 user 的 `is_valid_email`（严版）**同名不同义**——陷阱而非漂移（见下） |
| user `phonenumber`/`email` | `validate_phone_by_region`（三入口）+ `is_valid_email`（导入）+ `garde(email)` | `sys_user_service.rs` | 已覆盖（本轮单源化） |

**定性反转**：两份 `is_valid_email` 不是漂移——report 版是"通知收件邮箱"（`ops@mail` /
`root@localhost` / `a@123` 是自托管 SMTP 与内网域的**正常形态**，b144 起与前端
`emailRecipients.ts` 共用用例表、`emailMirror.guard.test.ts` 双向钉住）；user 版是
"账号/联系邮箱"（真实可回信）。**收口严版 = 砍能力 + 破坏镜像契约**。正确落法 = 改名消歧。

## 二、落地

1. **`common/contact.rs` 判据单源**（新模块）：
   - `is_valid_email`（严版，从 user 搬入 + **两处收紧**：空白字符拒——单测抓出
     旧严版连 `"a b@example.com"` 都放行；local/domain 都按 HTML5 dot-atom 查点
     起止与连续点——旧版只查 domain，`.a@example.com` 漏判由单测抓出后补齐）；
   - `validate_phone_by_region` / `is_valid_phone` / 分流表（从 user 搬入，crate 优先
     + 表兜底 + 未知地区 fail-closed 语义不变，回归锁随迁）；
   - `ensure_contact_email(Option, max)` / `ensure_contact_phone_len(Option, max)`：
     None 放行；**`Some("")` 放行**（前端 async-validator 对空串放行、表单清空输入
     即提交空串——若 400 会把"清空输入框"卡死；正式清空声明走 clearFields，两条
     通道在"清成空"上等价）；非空按各自判据 + 列宽钳制。
2. **dept add/edit** 接 `validate_phone_by_region(&dto.phone, &None)`（部门无地区字段
   ⇒ 回退 CN，与前端口径一致）。
3. **tenant add/edit** 接 `ensure_contact_email(_, 64)` + `ensure_contact_phone_len(_, 20)`
   （clearFields 语义不受影响：None 放行）。`contact_phone` **不**接格式强校验：
   它是"联系人电话"自由文本（可座机 `010-12345678`），与认证/通知通道的账号手机号
   **语义不同**——强统一会拒掉合法联系方式，模块文档写明理由。
4. **report 判据改名消歧**：`is_valid_email` → `is_valid_recipient_email`（定义 + 调用点
   + 两个测试），doc 钉住跨仓契约与语义分界；**判据本体零改动**（宽松语义是特性）。
   前端镜像守卫同步（极性正则 `!is_valid_email` → `!is_valid_recipient_email`）。
5. **形状锁 `handler/contact_format_guard.rs`** 三腿：
   - ① 定义单源：六个判据 fn 各自只允许住在登记的家（`is_valid_email`/电话判据住
     `common/contact.rs`，收件邮箱判据住 report），别处出现同名定义即红；
   - ② 写入口接线计数：dept×2、tenant×4、user×5（profile/add/edit/import + 导入邮箱）；
   - ③ 闭合腿：全仓调用三个共享入口而未登记即红。
6. **i18n**：`error.common.email_too_long` / `error.common.contact_phone_too_long`
   双语新增；格式类错误复用既有 `error.user.email_invalid` / `error.user.phone_invalid`
   （文案通用）。

## 三、验证

- 单测：`common::contact` 5/0（严版含 `a@b`/空白/点规则 + ensure 边界 + 电话回归锁随迁）；
  `contact_format_guard` 5/0；user service 全量 22/0（判据搬家后行为等价）；
  report 镜像 2/0（改名后契约钉住不松动）。
- 集成：`contact_format_b375` 2/0——dept phone 非法 400 / 合法落库 / 留空放行 +
  清理链路；tenant contactEmail `a@b` 400 / contactPhone 21 字符 400 / 座机+合法邮箱
  200 落库（"010-12345678 放行"钉住自由文本语义）。
- 前端：`emailMirror.guard` 6/0 + `emailRecipients` 22/0（跨仓镜像改名后不松动）。
- 变异实证：删 tenant add 的 `ensure_contact_email` 行 ⇒ `test_tenant_contact_boundaries`
  红（`a@b` 放行）；还原（cp+touch）后复绿。
- `cargo check --all-targets` / `fmt --check` / `clippy --all-targets -D warnings` 零警告。

## 四、存量数据处置（不做有损钳制的理由）

写侧收紧后，存量脏值（dept.phone 非手机号、订阅收件箱 `a@b` 型）在**编辑该行时**
被 400 点名——但与 b374 的排序号不同：**字段本身就是待修对象**，用户改一次即自愈，
不存在"改 A 字段被 B 字段挡死"的死局；置空/钳制是有损处置，收益不抵。台账留档。

## 五、同类横向检索（四维）

| 维度 | 检索键 | 命中与判定 |
| --- | --- | --- |
| ① 同判据 | 全 service 层 `pub \w*(email\|phone)[a-z_]*` | 21 处声明逐一判定：dept/user（garde 或本轮接线）、tenant（本轮接线）、report 订阅（既有 `validate_sub` 逐地址校验）、role:210 是**分配用户查询 DTO**（读侧过滤，非写入口）、scim emails（协议路径，落库经 user DTO 判据）、notice `notify_email: bool` / mailer `failed_emails` / sms `phone_field`（非联系方式值）——无漏网 |
| ② 同入口 | `updateSort` 式批量入口 | 联系方式无批量入口；dept/tenant 均为 add/edit 两条，全部接线 |
| ③ 同渲染分支 | 前端 email/phone 规则 | dept phone pattern ✓、tenant contactEmail type:email ✓（后端本轮对齐）、tenant contactPhone maxlength=20 ✓（后端本轮对齐长度）、user/dept 页 email 规则 ✓——前端全部是既有承诺方，零改动 |
| ④ 共享工具全部调用方 | `common::contact` 三入口 + `is_valid_recipient_email` | 形状锁闭合腿钉住；跨仓镜像守卫同步更新（改名后 6/0 绿） |

## 六、提交与悬挂处置

- axum `dfabbf35b1ceb51f1fca37e4be965a4a2ce78613`；vue `502d40e0b822ea1a29d1f97b4700a69dd9471512`
  （镜像守卫同步）；根仓本提交（台账 + CHANGELOG + 子仓指针）。
- 悬挂处置：vue 提交时 lint-staged 留下 WIP `c9d141fa`（tree=aefc97b4 = HEAD 502d40e
  整树，diff 空 ⇒ 无独有内容）；以旧归档 tip `22a70197` + 本枚为父生成归档提交
  `a7d5ef7d`，并入 `refs/archive/lint-staged-backups`；dispositions 写 40 位证据，
  基线 archived 241 → 242，`dangling_audit` 复绿（27 枚、无新增）。
