# 质量优化批次 b378（2026-11-29）

## 一、立案：yn 旗标族的残留字段——b377 闭合腿的采集面缺口

b377 的闭合腿只扫了 `Set(dto.status` / `Set(dto.enabled` 两种直写形态——
**`Set(dto.visible` / `Set(dto.is_frame` / `Set(dto.is_cache` /
`Set(dto.auto_create_user` 是同语义漏网**。逐字段取证（消费点全部精确匹配）：

| 字段 | 写侧判据（修前） | 精确匹配消费点 | 用户可见后果 |
|---|---|---|---|
| menu `visible` | `#[garde(skip)]`，add/edit 裸放行 | auth 2476 `== Some("1")`、2647 `== "0"`（alwaysShow） | 任意串 ⇒ 恒不隐藏/常显逻辑静默关闭 |
| menu `is_frame` | 同上 | auth 2614/2640/2647（外链路径/redirect/常显） | 外链判定漂移、路由路径拼装分叉 |
| menu `is_cache` | 同上 | auth 2604 `unwrap_or("0")` + noCache 判定 | 页面缓存开关静默失效 |
| oauth `auto_create_user` | `garde(skip)`，add/edit `unwrap_or("0"/existing)` | 1017 `== "1"`（登录**自动建号**） | **安全开关静默失效**（存 "true"/"yes" = 不建号，配置不生效无任何提示） |

同族豁免（本轮逐个核实）：tenant_nav `visible` = `visible_payload` **归一化即闸**
（仅 '1' 视为隐藏，其余一律 '0'，与 sso `normalize_flag` 同款）；sso
`consent_required` = `normalize_flag`；dict `is_default` 无后端精确匹配行为消费
（仅列映射/快照回显）⇒ 不立案；data_rule `op`/`value_type` 自有白名单
（`op_invalid`/`VALUE_TYPES`）✓；cron 族盘点：job（canonical 校验）✓、report
订阅（`validate_sub` → `parse_cron`）✓、ip_location `auto_update_cron` 为配置
文件字段（非管理 DTO）⇒ 不立案；timezone 无 String 字段（`parse_timezone`
在 config 加载路径）⇒ 不立案。

## 二、修复（全部真实实现）

1. **`common/yn_status.rs` 扩组合闸**：`ensure_yn_flags(&[(&str, Option<&String>)])`
   ——委托 [`ensure_yn_status`] 逐字段点名（复制判据=第二份实现，形状锁钉住委托）。
2. **menu add_menu_locked / edit_menu_locked**：三旗标组合闸 ×2（None=不改放行
   语义与 `if let Some` 条件写一致）。
3. **oauth add/edit_provider**：`auto_create_user` 闸 ×2（与 b376 URL 闸同链）。
4. **形状锁更新**：menu/oauth 接线 needle 改 `ensure_yn` 族前缀（status+flags
   同计数 ×2）；闭合腿扫描针扩四种旗标写形态；定义住所钉"单值+组合各恰一份"；
   组合闸存活锁（必须委托单值判据）。
5. **集成测试** `yn_leftover_b378.rs`：menu 三旗标逐个越界 400 点名（visible=x /
   isFrame=yes / isCache=2）+ 合法组合放行；oauth autoCreateUser=true/2/空串
   400 点名 + 显式 "0" 落库回读。

## 三、同类横向检索（四维，强制）

| 维度 | 检索键 | 命中点与判定 |
|---|---|---|
| ① 同一判据 | yn 旗标语义字段全仓盘点（visible/is_frame/is_cache/auto_create_user/consent_required/is_default） | menu×3 已接线、oauth×1 已接线；tenant_nav/sso=归一化豁免；dict is_default=无行为消费不立案 |
| ② 同一入口 | menu add/edit 与 oauth add/edit 全部写入口 | 4 入口全部接线（menu 经 *_locked，fn_body 按真实宿主钉）；无其它入口 |
| ③ 同一渲染分支 | 前端旗标输入 | menu 页 isFrame/isCache/visible 三组 radio（261/344/362）承诺 0/1——前端零改动 |
| ④ 共享工具调用方 | `ensure_yn`（status+flags）全部调用 | 闭合腿扫描针扩四字段后全仓命中仅 menu/oauth（已在登记表） |

## 四、验证（全部真绿）

单测 yn_status 9/9（新增组合闸用例表：全合法/None/越界点名）、形状锁 5/5、
集成 2/2、`fmt`/`clippy -D warnings` 零警告。**变异实证**：删 menu 两处组合闸
⇒ 集成红 + 形状锁红（双腿），还原（cp+touch）复绿 + fmt 复绿。存量不钳制：
旗标任意串语义不可判（b375/b376/b377 同款理由），auth 路由装配对未知值的既有
行为是确定性回退（`unwrap_or("0")`/`!= "0"`），编辑一次自愈。

## 五、过程踩坑

- **判据标记插错宿主**：存活锁把 `fn ensure_yn_flags` 标记塞进了
  `ensure_yn_status` 的函数体检查——组合闸是独立函数，应有自己的委托断言
  （`ensure_yn_flags` 体必须含 `ensure_yn_status(` = 委托而非复制）。
- **menu 新增返回 AjaxResult 无 data**：拿不到 menuId 回读/清理——TestContext
  按用例隔离建库，落库行无需清理（注释入档）。
- 测试串里 `\\"` 经 Write 工具落盘成字面反斜杠 ⇒ Rust 语法错——中文字符串内
  的引号一律用单引号或不带引号表述。

## 六、提交与悬挂处置

- axum `baf0fa12c6f362dd1aa3b0772fafd7e6da6c3a38`；vue 无改动（menu 页三组 radio
  承诺齐全，261/344/362）；根仓本提交（台账 + CHANGELOG + 子仓指针）。
- 悬挂处置：无新增（vue 本轮零提交）；`dangling_audit` 维持 27 枚、无新增。
