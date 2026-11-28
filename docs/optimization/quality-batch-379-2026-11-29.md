# 质量优化批次 b379（2026-11-29）

## 一、立案：menu_type 白名单闸缺位（持久化契约枚举裸放行）

盘点**枚举字符串分发行**的写侧判据（b377/b378 方法论施加到"分发型枚举"语义）：

| 字段 | 写侧判据 | 判定 |
|---|---|---|
| msg `channel_type` | `CHANNEL_TYPES` 白名单（108） | ✓ |
| report `report_type` | `REPORT_TYPES`（306） | ✓ |
| notice `notice_type` | `notice_type_invalid`（42） | ✓ |
| alert `metric` | `VALID_METRICS`（887） | ✓ |
| sms config `provider` | config-JSON 解析显式 Err（282-290） | ✓ |
| data_rule `op`/`value_type` | `op_invalid`/`VALUE_TYPES` | ✓ |
| role `data_scope` | `ensure_data_scope` | ✓ |
| user `status`/`sex` | 0/1/2 内联 match | ✓ |
| **menu `menu_type`** | **仅 `length(1,1)`——任意单字符落库** | ❌ 本轮立案 |

menu_type 是**持久化契约枚举**（`constants::menu_type` 模块，M/C/F，常量有单测
锁死）。消费点在 auth 路由装配用**混合分支**：2602 `unwrap_or(MENU)`（未知值
当 C）、2647 `!= MENU`（未知值当非 C）⇒ 同一行树形装配时而按 C、时而按非 C，
互相矛盾；perms 查重分支（443，仅 C/F）对未知值静默跳过。前端 radio 只发 M/C/F。

同轮排除面（顺带盘点，均已有闸或非 DTO）：ORDER BY 注入面——全部列表端点
`order_by_column` 走 `camel_to_snake` + match 白名单 → sea_query 类型列
（`_ => None` 兜底），**零拼接**，注入安全 ✓；data_rule 引擎 `table_name/field_name`
走 sea_query `Alias`（引号标识符）✓。

## 二、修复（全部真实实现）

1. **menu add_menu_locked / edit_menu_locked 白名单闸 ×2**：`matches!(menu_type,
   DIR|MENU|BUTTON)`（用 `menu_type` 模块常量——持久化契约），越界 400 回显值
   （`error.menu.menu_type_invalid` 双语键，锚在 menu 节 parent_deleted）。
   edit 解析链 `unwrap_or_default()` 的空串同样被点名拒——存量坏行的编辑自愈入口。
2. **形状锁** `status_enum_guard` WIRING：menu 两入口各加 `menu_type_invalid` ×1 行
   （与 ensure_yn ×2 行并存——同一函数多判据逐行钉）。
3. **集成测试** `menu_type_b379.rs`：menuType=X/m/空串/D 逐个 400 回显 + 合法 M 放行。

## 三、同类横向检索（四维，强制）

| 维度 | 检索键 | 命中点与判定 |
|---|---|---|
| ① 同一判据 | 全 service 枚举字符串分发行白名单盘点 | 见 §一表——唯一漏网 menu_type 已接线 |
| ② 同一入口 | menu 全部写入口 | add/edit（经 *_locked）两处均闸；无其它写入口 |
| ③ 同一渲染分支 | 前端 menuType 输入 | radio 只发 M/C/F——前端零改动 |
| ④ 共享工具调用方 | ORDER BY 白名单映射 / sea_query Alias | 全列表端点白名单化 ✓、data_rule Alias 引号标识符 ✓——注入面整体安全，不立案 |

## 四、验证（全部真绿）

集成 1/1（X/m/空串/D 逐个 400 回显 + 合法 M 放行）、形状锁 5/5（含新行）、
`fmt`/`clippy -D warnings` 零警告。**变异实证**：删两处闸 ⇒ 集成红 + 形状锁红
（双腿），还原（cp+touch）复绿 + fmt 复绿。存量不钳制：菜单类型无合理替身值，
auth 装配对未知值已确定性回退（unwrap_or(MENU)），编辑时闸点名自愈。

## 五、提交与悬挂处置

- axum `a682a451daf5191e29df880aa8360bfc344ae22a`；vue 无改动（menu 页 menuType
  radio 承诺齐全）；根仓本提交（台账 + CHANGELOG + 子仓指针）。
- 悬挂处置：无新增（vue 本轮零提交）；`dangling_audit` 维持 27 枚、无新增。
