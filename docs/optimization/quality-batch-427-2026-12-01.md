# b427 质量批次（2026-12-01，变化面轮）

> 本轮先从 7 个新维度做**证伪式扫描**（全部干净，见 §5），再在"自己上一轮的实现"上
> 找到真缺陷——b426 给 `sys_logininfor` 加属主谓词时把"本表没有 user_id 列"写进了注释，
> 而那条事实早在 `m20260926_000003` 就不成立了。

## 结论摘要

| 项 | 类型 | 后果 | 落地 |
|---|---|---|---|
| 1 | 缺陷（b426 自引入） | 自助登录记录按 `user_name` 匹配：改名后查不到自己改名前的历史；同名换人会串（看到他人 IP/失败原因） | `owner: Option<(i64, &str)>`：**user_id 为主谓词**，`user_id=0` 的未回填行才按名字兜底 |
| 2 | 缺陷（同族，注释过时） | `/monitor/my-session/*` **降级路径**仍按 `user_name` 判属主（注释同样写"没有 user_id 列"） | 抽纯函数 `logininfor_row_owned_by`，主/降级两条路径共用；5 条断言 |
| 3 | 缺陷（判据盲区） | 形状锁按行 `contains("user_id().parse")`，**跨行链式**写法完全看不见 ⇒ 生产码 25 处绕过 b96 单一事实源，错误语义分裂（7 处 500 / 1 处 401） | 判据改为折叠空白后匹配；25 处统一 `user_id_i64()?`（畸形令牌一律 401） |
| 4 | 判据加强 | 后端 i18n 判据只校验**首段**，叶子键不存在时 rust-i18n 把键名原样显示给用户 | 新增全路径判据（1825 调用点 × 双语），root 判据保留（错误分类不同） |

真机证据（`stepby` / user_id=2，插一条 `user_id=2` 但 `user_name=stepby_oldname` 的"改名后"行）：

```
total = 3316 | 本页用户名 = ['stepby', 'stepby_oldname'] | 含他人(admin): False
```

按旧的 name-only 实现，`stepby_oldname` 这条**不会出现**（改名即丢历史）。

---

## §1 属主谓词必须是 user_id（b426 自引入缺陷）

### 1.1 事实

`m20260926_000003_logininfor_user_id` 给 `sys_logininfor` 加了 `user_id` 列 + 索引 +
**存量回填**（`initialize::ensure_logininfor_user_id_column` 兜底）。本机实测
30800/30852 行有值，只有 52 行是 0（0.17%）。

b426 的注释写"`sys_logininfor` 没有 user_id 列，只能用 user_name 精确匹配"——**事实错误**。
后果两条，都是用户可见的：

1. **改名丢历史**：旧行记的是旧名，改成新名后自助面查不到自己改名前的登录记录
   （含设备、IP、失败原因）；
2. **同名换人串号**：账号 A 删除后他人用同名注册，B 会看到 A 的全部登录记录——
   这是**越界读**，与 b419 的 my-session 越界同一形态。

### 1.2 修复

`find_page_filtered` 的属主参数由 `Option<&str>` 改为 `Option<(i64, &str)>`，谓词：

```
user_id = :uid   OR   (user_id = 0 AND user_name = :name)
```

- 主谓词是 `user_id`（改名、同名换人都不串）；
- `user_id = 0` 的未回填行按名字精确兜底（`eq`，不是 `like`）；
- 该列 NOT NULL DEFAULT 0，不存在 NULL 形态 ⇒ 只判 `eq(0)`（首版写了 `is_null()` 分支，
  编译期就暴露了类型不符，说明判据应该贴着真实列约束写）。

### 1.3 已知限制（如实登记，不伪装成通过）

**改名 **且** 未回填**的行仍会漏——本表不保存改名历史，任何静态谓词都无法把它归到
当前 `user_id` 上。实测这类行占 52/30852，且随回填推进继续收敛。测试里有一条断言
把这条限制显式写出来（`total_c == 2` 并注明"已知限制，非回归"），避免后人误以为是回归。

---

## §2 降级路径同族（主/降级必须共用同一谓词）

`list_sessions` 的主路径用会话 JSON 里的 `user_id`（正确），**降级路径**
（`fallback_to_logininfor`，SCAN online 失败时回退查 `sys_logininfor`）却按
`r.user_name != o.user_name` 判定，注释还写着"降级路径无 user_id 列"。

抽出纯函数：

```rust
fn logininfor_row_owned_by(r: &SysLogininforModel, owner: &SessionOwner) -> bool {
    if r.user_id > 0 { return r.user_id == owner.user_id; }
    r.user_name.as_deref() == Some(owner.user_name.as_str())
}
```

主/降级两条路径共用它（AGENTS 铁律 1「读侧与写侧共用同一谓词」）。纯函数形态让
"共用"这件事**可被单测钉住**——5 条断言覆盖：改名前的旧行仍属本人、同名换人不属本人、
未回填按名字兜底、未回填名字不符不属本人、无用户名的未回填行不得当成本人。

---

## §3 形状锁按行匹配 ⇒ 跨行链式完全隐形（25 处）

### 3.1 盲区

```rust
fn direct_sub_parse_hits(text: &str) -> Vec<(usize, String)> {
    let needle_parse = concat!("user_id().", "parse");
    text.lines().filter(|l| l.contains(needle_parse))   // ← 按行
}
```

rustfmt 会把链式调用折成三行：

```rust
    let user_id: i64 = operator
        .user_id()
        .parse()
```

于是 `contains("user_id().parse")` **永不命中**。采集面越完整（`prod_scan` 全 src）、
判据越是"零容忍"，这个排版假设的破坏力越大——它让一把"零容忍"锁对最常见的写法隐形。

### 3.2 修复

判据改为**折叠空白**后匹配：把非空白字符顺序收集成 `compact`，同时维护
`compact 字节偏移 → 原文偏移` 的映射（多字节字符要给每个字节建立映射，否则中文前缀会让
索引错位——首版按字符计数，实测越界 panic）。命中后回原文算行号与 snippet。

自检加三组：跨行形态必须被抓、行号指向违规 token 所在行、**多字节前缀下仍须命中**。

### 3.3 命中与处置（25 处）

修好判据后一次抓出 25 处（含 `#[cfg(test)]` 区），分布：
`sys_user_handler` 10、`totp_handler` 4、`auth_handler` 3、`sso_handler` 3、
`sys_role_handler` 3、`common_search_handler` 1、`sys_tenant_nav_handler` 1。

语义问题（不是抽象洁癖）：

- 7 处把"令牌 sub 不是数字"报成 **500 internal**——客户端不会重新登录，只会重试；
- 1 处（sso consent）报 401，1 处走专属文案，其余文案各不相同。

全部改为 `operator.user_id_i64()?`（401）。唯一保留专属文案的是 `webauthn` 的
`operator_user_id`：解析委托单一事实源，错误换回"用户身份无效"——
**单一事实源要统一的是判定与 HTTP 语义，不是把界面用语抹平**。

`error.user.operator_id_parse_failed` 因此失去唯一消费者，zh/en 两行一并删除。

---

## §4 i18n 判据只校验首段（判据加强）

上一条判据 `every_tr_call_key_root_is_a_real_locale_section` 只判"首段是不是语言包顶层节"。
首段存在、叶子不存在时判据照绿，而 rust-i18n 在键缺失时**回退成键名本身** ⇒ 用户界面
直接显示 `error.excel.fields_unknown`（一串 ASCII 点号）。

新增 `every_tr_call_key_resolves_to_a_real_localized_text`：1825 个 `tr!` 调用点 ×
两个语言包逐键核对，带三条体量下限（≥2 语言包 / 每包 ≥500 叶子 / ≥500 调用点），
"扫不到"必须响亮失败。

**变异证明判据分层是对的**：删掉 `error.excel.fields_unknown` 的 zh 叶子后——
新判据 FAILED，而旧 root 判据仍 ok（它确实看不见），还原后双绿。

---

## §5 证伪的 7 个维度（本轮没有缺陷，如实登记）

| 维度 | 结果 |
|---|---|
| 后端 `tr!` 完整路径 × 双语叶子 | 1770 处调用点 / 872 叶子，**0 缺失**、双语 0 差集 |
| 菜单 `component` × `src/views/*.vue` | 66 个带 component 的菜单，**0 文件缺失** |
| `sys_oper_type` 字典 × `oper_log` 实际分布 | 字典 0–9 齐全，实际分布 0/1/2/3/5/6/7/8/9 全在范围内 |
| 前端 `types/*.ts` 字段 × 后端序列化字段 | 同名类型 12 组逐字段比对，**前端多出 0 个** |
| 导出端点 × 前端入口 | 20 条 `/export` 路由，前端**全部有调用**（含 tenant-export 拼接与 xls 格式串） |
| 关键表索引覆盖 | `sys_oper_log` 9 / `sys_logininfor` 9 / `sys_user` 5 …，`(tenant_id, time)` 复合索引齐备 |
| `TODO/FIXME/unimplemented!` | 后端 3 处均为"已闭环说明"或测试字符串，前端 0 处 |

另：后端运行日志 7 条 WARN 全为设计内（local 档忽略 Redis 配置、mmdb 缺失、fail-closed
提示、探针 fuzz 的坏请求、危险扩展名拒收），0 条 ERROR。

---

## §6 同类横向检索（AGENTS 铁律 3）

| 检索键 | 维度 | 命中点 | 判定 |
|---|---|---|---|
| `user_id().parse` 裸解析 | 同一判据 | `direct_sub_parse_hits`（✗→已修）+ 25 处调用点（全修） | 全扫，修判据 + 修调用点 |
| `sys_logininfor` 属主 | 同一入口 | `get_my_logininfor_page`（✗→已修）、`fallback_to_logininfor`（✗→已修）、`find_page_filtered`（谓词处） | 三处同源 |
| `user_name` 作属主 | 同一判据 | `my_session_logout`（用 `session.user_id` ✓）、`unlock`（管理员操作，按名是语义正确） | 无同类 |
| i18n 判据 | 同一判据 | 后端 root 判据（弱→加强）、前端 `i18n-keys.test.ts`（已覆盖全键） | 后端补齐到前端强度 |
| "没有 X 列"类注释 | 共享工具 | `monitor_online_handler` 注释、`sys_logininfor` 注释 | 两处均过时，已订正 |

---

## §7 验证

| 项 | 结果 |
|---|---|
| `cargo check --all-targets` | 0 error / 0 warning |
| `cargo fmt --check` / `cargo clippy -D warnings` | 0 / 0 |
| **全量 libtest**（改动跨 7 模块，横切面） | **2973 passed / 0 failed / 1 ignored**（b426 基线 2969，+4 本轮新测试） |
| 新单测 | `owner_filter_keys_on_user_id_with_legacy_name_fallback`（改名/换人/兜底/旁观者四方向）、`logininfor_owner_predicate_keys_on_user_id`（纯函数 5 断言）、`every_tr_call_key_resolves_to_a_real_localized_text` |
| 变异验证 | ① 去掉 user_id 谓词 ⇒ 属主测试红；② 删 zh 叶子 ⇒ 新 i18n 判据红而 root 判据仍绿；③ 判据还原后双绿 |
| 真机 `auditops` | FAIL 0（含 my-login 属主断言） |
| 真机 `fuzz endpoints` | FAIL 0；`endpoints=189`、5xx=0 |
| 真机改名验证 | `total=3316`、用户名 `['stepby','stepby_oldname']`、不含 admin |
| 残留清理 / 测试数据审计 | `cleanupE2eResidue` 204 行；`test-data-audit` 判据 0 |

**仍未覆盖**：`/oauth2/*`、`/sso/*`、`/scim/*` 需外部夹具（与 b425/b426 同）。
