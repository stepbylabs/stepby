# 质量优化批次 b377（2026-11-29）

## 一、立案：yn 状态（"0"=正常 / "1"=停用）写侧取值闸的全族缺位

**方法论延续**：b374 同语义异判据盘点施加到 **yn 状态语义**。全量盘点 service 层
`Set(dto.status` / `Set(dto.enabled` DTO 直写形态（12 文件），写侧判据现状：

| 通道 | 修前判据 | 精确匹配消费点 |
|---|---|---|
| alert/config/user/oauth-toggle/tenant/tenant_domain/job | 各自有内联校验（job 的 b144 A4） | — |
| sso client enabled / toggle | `normalize_flag` **归一化即闸** | `!= "1"` |
| rate_limit enabled | `bool` 类型闸（serde 只收 true/false） | — |
| **menu/msg/post/report(+sub)/role/dept/dict/data_rule/report_dataset** | **裸放行**（`garde(skip)` 或仅 `length(1,1)`——`"a"` 可过） | 见下 |

裸放行的后果：前端全部是 radio 0/1 / switch→'0'|'1' 承诺，API 任意串落库后——
`Status.eq("0")` 列表过滤 ⇒ 行**隐身**（存了 `status:"启用"` 的行任何过滤视图都看不到）；
`!= "0"` 运行闸（数据集/仪表盘预览 647/1261）⇒ 永远报已停用；
调度器 `find_by_status("0")` ⇒ 作业事实停摆（job 的 b144 A4 同型缺陷，本锁是全族推广）。

## 二、修复（全部真实实现）

1. **`common/yn_status.rs` 判据单源**：`ensure_yn_status(field, Option<&String>)`——
   None 放行（`unwrap_or("0")` 默认语义不变）、`Some` trim 后必须恰为 0/1、
   越界 400 点名字段；i18n 键 `error.common.yn_status_invalid`（双语，`%{field}`）。
2. **29 个写入口接线**（9 文件）：data_rule save×1、report_dataset
   add/edit_dataset+save_dashboard×3、menu add/edit_menu_locked×2、
   msg channel/template add/edit×4、post add/edit×2、report add/edit_report+
   add/edit_sub+change_report_status+change_sub_status×6、role add/edit+
   update_role_status×3、dept add/edit(locked)×2、dict type/data add/edit×4、
   **oauth provider add/edit×2**（本轮闭合腿抓出的补遗——provider enabled 同样
   裸放行，仅 toggle 端点有校验）。
3. **形状锁 `handler/status_enum_guard.rs`**：定义唯一住所（防第二份副本）+
   29 入口 fn_body 接线逐条计数 + `Set(dto.status/enabled` 直写形态闭合腿
   （11 文件登记表：9 wired + notice 自有校验 + oauth + rate_limit bool 豁免）。
   闸本体存活锁（None 放行/0/1 白名单/点名键样）。
4. **集成测试** `yn_status_b377.rs` 5 用例：dataRule（无判据形态）、dataset PUT+
   dashboard POST（skip 形态）、dict data（结构体字面量形态）、role changeStatus
   （&str 形参）、menu POST（or_else 默认形态）——越界 400 点名字段 + 合法落库。

## 三、同类横向检索（四维，强制）

| 维度 | 检索键 | 命中点与判定 |
|---|---|---|
| ① 同一判据 | `Set(dto.status/enabled` 全 service 扫描 | 12 文件全判定：9 wired、notice=自有枚举、oauth=本轮补接线、rate_limit=bool 类型闸豁免；专用状态端点族逐个查（oauth toggle/tenant/tenant_domain/alert/job 均已有校验） |
| ② 同一入口 | 各文件全部写入口 | 29 点接线表闭合（含 change_*_status 专用端点与 *_locked 内部实现——fn_body 切片按真实宿主函数钉住） |
| ③ 同一渲染分支 | 前端 status 输入 | dataRule switch→'0'/'1'、dataset radio 0/1、designer 发字面量 '0'——前端承诺齐全，无需改前端 |
| ④ 共享工具调用方 | `ensure_yn_status` 全部调用 | 闭合腿钉住：登记表外的直写形态文件即红 |

## 四、验证（全部真绿）

单测 yn_status 8/8（用例表：None/0/1/带空白放行 + 8 种越界点名 + 字段透传）、
形状锁 5/5、集成 5/5、`fmt`/`clippy -D warnings` 零警告。**变异实证**：删
data_rule 接线行 ⇒ 集成红 + 形状锁红（双腿），还原（cp+touch）复绿 + fmt 复绿。
存量不钳制：任意串语义不可判（"abc" 本意启用还是停用无从知晓，钳制=猜），
编辑一次自愈（b375/b376 同款理由）；job 的 b144 A4 先例证明这类状态污染会造成
真实停摆，但历史数据里是否存在无从证明——闸先立，污染行被触碰时即被拦截。

## 五、过程踩坑（修闸脚本的五轮编译迭代）

- **结构体字面量陷阱**：`status: Set(...)` 带尾逗号的是字面量字段而非语句——
  闸行插进去直接编译错（dict/msg/post/report 五处同踩）。修法：移到
  `let am = XxxActiveModel {` 之前。
- **事务闭包陷阱**：role add/edit 的 Set 在 `.transaction(|txn| {...})` 闭包内，
  ServiceError 的 `?` 与闭包的 DbErr Result 不符——闸移到公开入口校验链
  （i18n::validate 之后）。menu/dept 的闸本就在 `*_locked` 内部函数——形状锁
  按**真实宿主函数**登记（fn_body 切片以实际函数边界为准）。
- **DTO 字段 Option 性不一致**：add 的 status 是 String、edit 是 Option——
  接线参数形态逐点核对（`Some(&dto.status)` vs `.as_ref()`）。
- **i18n 键插错节**：`yn_status_invalid` 因锚点选了 oauth 节的行而落错节，
  `error.common.` 前缀查不到键 ⇒ rust_i18n 返回键名本身 ⇒ 单测"点名字段"
  断言被键名里的 "status" 字样**掩蔽**（b370 变异掩蔽教训的 i18n 版）——
  前七条断言全靠键名蒙混过关，只有透传字段名的第八条抓住了真相。

## 六、提交与悬挂处置

- axum `ea58be5eefb8915a3b564615fac47c753f1f8b20`；vue 无改动（前端承诺齐全，
  radio/switch 本就只发 0/1，无需改）；根仓本提交（台账 + CHANGELOG + 子仓指针）。
- 悬挂处置：无新增（vue 本轮零提交，无 lint-staged 残留）；`dangling_audit`
  维持 27 枚、无新增。
