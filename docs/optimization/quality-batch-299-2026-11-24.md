# 质量优化台账 b299（2026-11-24，第70轮变化面轮）

## 1 起点与基线

- 起点：根仓 `d1ab866` / stepby-axum `a07bca6` / stepby-vue `42ba63e`（b298 终态），三仓 tracked 干净、gitlink 逐字符一致、悬挂 23 枚无新增、无 stash、无残留进程。无未完成任务。
- 本轮性质：第 70 个质量轮（变化面轮，按用户本轮指示只测变化面，全量断面仍 b284）。主审亲自全码深审（agent 网络不稳，本轮不启动）。
- 基线门禁：`_b299_baseline.log` 21 把 **PASS 21 / FAIL 0 / UNRUN 0**（vitest 176.8s / vuetsc / eslint / dialect / pgscan / pcdisc / cfgstruct / linkaudit / tenant / rusthyg / iflet / docgate / docnum / dangaudit + 合成夹具）；`cargo clippy -j4 --workspace --all-targets -- -D warnings` EXIT=0。
- 立项：**0 项**（深审 6+ 方向逐条回码坐实均无真实缺陷，按 b238 G1 判例不制造改动）。

## 2 深审覆盖清单（逐条回码判定，供后续轮次避免重复）

| 方向 | 命中点 | 判定 |
| --- | --- | --- |
| 数据规则（dataRule）SQL 拼接 | `data_rule_service.rs`：`is_valid_identifier`（表/列名全小写字母数字下划线、不以数字开头）、OPS 白名单、VALUE_TYPES 白名单、rule_value 字符长度上限、like 强制 fixed | 录入期单点闸门严格；求值期 `like`+非fixed/空值 `continue`（b185 防存量脏数据 fail-open）、`in` 空集 `continue`——写入侧+求值侧双保险，无注入面 |
| LIKE 通配注入面 | 全仓裸 `.like(format!("%{}%", …))` 扫描 | 命中 3 处：2 处是 dataRule 的 fixed 规则值（可信配置）且被 `FUZZY_ALLOWLIST` 登记；1 处是 `fuzzy_violation_detector_is_falsifiable` 的测试夹具缺陷样本（非生产码）。`fuzzy_violations` 守卫覆盖全仓 LIKE/CONTAINS（下限 40 处）——闭合 |
| 分片上传合并 | `upload_chunk.rs`：`expected_part_size` / `part_size_limit` / `validate_init` | 单片上限取 max(推导下界, min(声明片长, body_limit))（b255/b256 修正 9MiB 非整除误拒）、幂等 complete、扩展名 init 冻结、magic bytes 整扫、符号链接防护、并发闸——成熟 |
| 备份恢复缓存清理 | `sys_backup_handler::clear_business_caches` 5 类（dict/config/rate_limit:config/tenant:code/tenant:host）+ perm/rate_limit/jobs 收敛 | 形状锁钉住 5 类清单与调用顺序；短 TTL 安全态（webauthn 消费闸 60s / idempotency 24h / nonce 640s）不需清理且恢复不改这些键——非缺陷 |
| UriLimit 请求行闸 | `middleware/uri_limit.rs` | 判据量完整 request-target（含 absolute-form/authority-form，防 B7 绕过）、limit=0 显式放行、414/431 统一错误体、日志只记长度不记值、与 hyper 边界写清——成熟 |
| 缓存 tid 口径一致性 | `response_cache::tenant_scope_of` 读 `Claims.tid` vs handler `Operator::tenant_id()` 读 `self.0.tid` | 两者同源（都是 Claims.tid），缓存 key 的 tid 与 `dict_type_optionselect` 查询用的 `operator.tenant_id()` 逐字符一致——无跨租户串读 |
| 缓存命中权限 | `response_cache` 命中分支直接返回 body，白名单只 `optionselect` | 中间件在 auth 之后（未认证走不到）、白名单端点无 per-level 权限差异（下拉给所有已认证用户）、key 含 tid 与 query——安全 |

**结论**：6+ 方向逐条回码闭合，均为已修 / 有意设计 / 无真实受害者。按 b238 G1 判例 0 立项——不因"必须产出"制造假修复。

## 3 挂账与证伪

- 长期挂账维持：Pagination 双请求、password 策略、AK 签名不含 query、配置 clamp、并发写唯一约束、租户配置兜底、`PROTECTED_ROUTES` 全量派生（需另案）、幂等 cancel-after-commit 窗口——本轮无新受害者，不动。
- 全量断面仍 b284；用户明确本轮只测变化面，未跑全量。

## 4 验证（只测变化面，全量断面 b284）

| 项 | 命令 | 结果 |
|---|---|---|
| 变化面门禁基线 | `run-gates.py --only`（21 把，`_b299_baseline.log`） | PASS 21 / FAIL 0 / UNRUN 0 |
| 编译告警面 | `cargo clippy -j4 --workspace --all-targets -- -D warnings` | EXIT=0 |
| 悬挂审计 | `python scripts/dangling_audit.py` | 23 枚已登记、无新增 |

## 5 终态回填

- **改动面**：仅根仓新增本台账；无代码/子仓改动，gitlink 不变。CHANGELOG 不补条目——本轮 0 代码立项，修复段只记真实落地项（与 b291/b293/b296/b298 零立项轮同口径）。
- **横查结论留痕**：6+ 方向逐条回码闭合，0 新立项。
- **提交**：根仓一次提交（仅台账）。三仓 tracked 干净、双 gitlink 一致。
