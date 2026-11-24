# 质量优化台账 b300（2026-11-24，第71轮变化面轮）

## 1 起点与基线

- 起点：根仓 `6e8fc7a` / stepby-axum `a07bca6` / stepby-vue `42ba63e`（b299 终态），三仓 tracked 干净、gitlink 逐字符一致、悬挂 23 枚无新增、无 stash、无残留进程。无未完成任务。
- 本轮性质：第 71 个质量轮（变化面轮，按用户本轮指示只测变化面，全量断面仍 b284）。主审亲自全码深审（agent 网络不稳，本轮不启动）。
- 基线门禁：`_b300_baseline.log` 21 把 **PASS 21 / FAIL 0 / UNRUN 0**（vitest 169.4s / vuetsc 31.7s / eslint / dialect / pgscan / pcdisc / cfgstruct / linkaudit / tenant / rusthyg / iflet / docgate / docnum / dangaudit + 合成夹具）；`cargo clippy -j4 --workspace --all-targets -- -D warnings` EXIT=0。
- 立项：**0 项**（深审 8+ 方向逐条回码坐实均无真实缺陷，按 b238 G1 判例不制造改动）。

## 2 深审覆盖清单（逐条回码判定，供后续轮次避免重复）

| 方向 | 命中点 | 判定 |
| --- | --- | --- |
| AK 签名时间戳溢出边界 | `middleware/ak_sign.rs:216-222`：`(now - ts).abs() > TIMESTAMP_WINDOW_SECS(300)`，`ts` 用户可控 | 精算 i64 极端值：`now - i64::MIN` 经 wrapping 后 `abs` 仍远大于 300（无法构造回绕落到窗口内）；release profile 无 overflow-checks 但结果仍为超窗拒绝。nonce TTL 640s > 窗口 600s 完整覆盖重放窗、绑定 AK、`set_nx_ex` 一次性、错签不消耗 nonce（防 DoS）——闭合，证伪 |
| AK 凭据三态 | `sys_pat_service::verify_ak:555` status/过期/属主 del_flag+status/SK 解密 fail-closed | 四态逐一拒绝，与 Bearer 链路 `verify_token:436` 口径逐条一致（status='0'/exp<=now/属主存活），只是返回类型不同（enum vs Option）——合理，非漂移 |
| 密码重置 token 撤权 | `sys_user_handler::reset_pwd:900`：改密后 `revoke_credentials`（pwd_ver 递增 + SSO 吊销）fail-closed | b104 已修"仅 WARN 返回成功"的 fail-open；密码落库后撤权失败上抛 500 可重试（幂等），无旧会话残留窗口——成熟 |
| 前端 v-html XSS 面 | 全仓 9 处 v-html：`HeaderSearch`/`changelog` 的 highlightText/highlightSearch、`gen/preview` 的 Prism、`DetailView`/`notice-center` 的 sanitizeHtml、`useComplianceReport` 的 innerHTML | 逐处坐实：highlight 系列先 `escapeHtml(text)` + `escapeRegExp(escapeHtml(kw))`；Prism.highlight 自带转义、无 grammar 走 escapeHtml；notice 走 DOMPurify 白名单；报告 DOM 的 30+ 插值全部 `escapeHtml`（动态值无裸插）——XSS 面闭合 |
| ECharts tooltip 拼接 | `CacheOverview.vue:259`：`'{b} <br/>{a} : ' + data.info.used_memory_human` | `used_memory_human` 来自后端共享态监控内部指标（格式固定如 "1.5M"），前端另用 `parseMemoryMB` 正则取值——数据源不可控、无当前受害者，按 G1 不立项 |
| 代码生成器模板渲染 | `gen_table_service.rs` Tera 8 模板 + `pascal_case`/`camel_case`/`upper_camel` 过滤器；`entity.tera` 无 comment 字段 | 模板不使用表/列注释（避开注释注入面）；表名/列名导入期 `is_valid_identifier` 校验（小写字母数字下划线、不以数字开头）；GEN_TERA 进程级单例缓存——成熟 |
| 前端 i18n 占位符对账（自建探针） | `_scratch/_b300_i18n_probe.py`：227 个带占位符 key vs 235 个带参调用；`_b300_i18n_parity.py`：双语对账 | 修正两轮探针误报（简写 `{ a, b }`、双花括号 `{{var}}` 字面量、跨行 `key:\n 'value'`、单行内联对象 `ph: {…}`）后：0 缺参、双语 4162 key 完全对称、0 占位符漂移。`t()` 静态调用 3550 key 全部有定义（`...`/`k` 是注释示例、`ph.*` 是内联对象漏解析）——闭合 |
| i18n fallback | `i18n/index.ts:49` `fallbackLocale: DEFAULT_LOCALE`；en-US 按需 import | 缺键回退中文而非显示原始 key（但实测 0 缺键）——成熟 |

**结论**：8+ 方向逐条回码闭合，均为已修 / 有意设计 / 无真实受害者 / 探针误报。按 b238 G1 判例 0 立项——不因"必须产出"制造假修复。

## 3 挂账与证伪

- 长期挂账维持：Pagination 双请求、password 策略、AK 签名不含 query、配置 clamp、并发写唯一约束、租户配置兜底、`PROTECTED_ROUTES` 全量派生（需另案）、幂等 cancel-after-commit 窗口——本轮无新受害者，不动。
- 「AK 时间戳 i64 溢出」曾列候选，经精算证伪（见 §2）——非挂账，直接闭合。
- 全量断面仍 b284；用户明确本轮只测变化面，未跑全量。

## 4 验证（只测变化面，全量断面 b284）

| 项 | 命令 | 结果 |
|---|---|---|
| 变化面门禁基线 | `run-gates.py --only`（21 把，`_b300_baseline.log`） | PASS 21 / FAIL 0 / UNRUN 0 |
| 编译告警面 | `cargo clippy -j4 --workspace --all-targets -- -D warnings` | EXIT=0 |
| 悬挂审计 | `python scripts/dangling_audit.py` | 23 枚已登记、无新增 |

## 5 终态回填

- **改动面**：仅根仓新增本台账；无代码/子仓改动，gitlink 不变。CHANGELOG 不补条目——本轮 0 代码立项，修复段只记真实落地项（与 b291/b293/b296/b298/b299 零立项轮同口径）。
- **横查结论留痕**：8+ 方向逐条回码闭合，0 新立项。临时 i18n 探针留于 `_scratch/`（已 gitignore）供后续复用。
- **提交**：根仓一次提交（仅台账）。三仓 tracked 干净、双 gitlink 一致。
