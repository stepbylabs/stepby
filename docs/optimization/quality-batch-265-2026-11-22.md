# 质量优化台账 b265（2026-11-22）

## 1 起点与基线

- 起点：根仓 `f47fc04`（b264 终态）/ stepby-axum `e522414` / stepby-vue `eada57e`，三仓 tracked 干净、悬挂 18 枚无新增、无残留 stepby 进程。
- 本轮性质：**四路限时深审（三路 15 tool turns + 主审独立回码）+ 挂账项批判性重评 + 0 立项**。
- 全量断面 b257（第20轮），本轮增量第 8 轮，只测变化面。
- 与 b233–b264 刻意不重叠：本轮明确要求深审 agent 避开前 31 轮所有已落地/已证伪方向，只从新角度切入。
- 起点关键门禁 14/14 全绿（gatesynth/文档族/SQL/hygsynth/hygqualified/rusthyg/nclaim/cfgparity），悬挂审计 PASS（18 枚均登记）、eol 合规。

## 2 四路深审与主审复核裁决

> 深审结论一律以主审回码实测为准；夸大项、无受害者项、已有约束项证伪不立项。
> 三路 agent 报告全部回读，主审另做独立扫描。本轮**四路一致 0 立项**，与 b259（10 方向全 0）同类——项目在第 38 轮呈极高防御密度。

### 2.1 前端深审（fe265）：0 立项

逐角度核查证据：
- **i18n 完整性**：模板中文扫描命中均为技术名词（Axum/Tokio/Redis）或组件名，check-menu-i18n 门禁已覆盖；验证码失败态 `captchaLoadFailed` 是显式的"读取失败≠能力关闭"双事实，无假功能。
- **令牌刷新/401 链路**：`request.ts` 有 U19 并发 401 Promise 队列 + b251 重登录内部请求不入队（防死锁）+ b186 逐项 traceId；`sessionExpiredError` 补 `httpStatus=401`，`permission.ts:113` 用 `response?.status ?? httpStatus` 正确消费——链路闭合（注释里担心的"守卫读 response.status 死码"已修）。
- **store 并发**：`notice.ts:refreshTopNotices` 有 `refreshPromise` 去重 + trailing 补取 + finally 清理，完备。
- **tenantDomain**：`handleStatusChange` v-model 乐观更新 + 失败/成功双回滚，emit→宿主刷新，无受害者。
- **getJSON 形状**：见 2.4 主审独立重评（b250 已定性降级）。

### 2.2 后端深审（be265）：0 立项

逐角度核查证据：
- **会话/令牌**：`auth_service` blacklist 三态（`blacklist_list` 区分 None/空白/值）+ PAT 独立每请求查库路径；JWT `Validation::new(HS256)` 标准校验。
- **SCIM externalId 单源**：用户侧 `external_id_owner`（精确 tenant 谓词 + 形状守卫），组侧两处内联 `ExternalId.eq` 各带正确 tenant 谓词（create 用 `self.tenant_id`、put 用 `m.tenant_id`），并有逐行形状锁 `scim_group_service.rs:1593`；查重在事务外、插入在事务内，并发重复由 DB 唯一索引兜底，`db_err_500→scim_db_error` 按 `sql_err()` 判唯一冲突映射 409，与查重路径同码——语义一致，非缺陷。
- **脱敏单源**：`utils/masking.rs` 一源（mask_phone/email/id_card + log_mask_*），sys_user/sys_notice/mailer/report 全部走它；`upload_config` 本地 `mask_keep` 是**凭据脱敏口径**（AK/SK，掩码规则刻意与 PII 不同：固定 4 星、长度不定），不同族。
- **唯一约束判据**：`is_unique_violation` 在 scim_group/op_recording 用字符串匹配（UNIQUE/unique/duplicate，三方言文本均覆盖），与 `common/error`/`scim_service` 的结构化 `sql_err()` 并存——字符串版是宽松超集，误判需“非唯一错误文本恰好含 duplicate”的弱假设，无真实受害者。
- **MySQL 恢复事务**：用 `--single-transaction` + 守卫测试钉死（`mysql_restore_args` 测试），BEGIN 未 COMMIT 检测（:75/:618），恢复失败路径 b263 已收口清理——设计取舍，有守卫。

### 2.3 门禁深审（gate265）：0 立项

逐角度核查证据：
- **三态分类**：`gate_state/gate_label`（0/2/其他）、`env_absence` 四约束（b195 第三路堵 tail 洗白）、`gate_outcome` 只在 fail 分支归因；`--selftest` 87 条双向。
- **baseline 刷新**：link-audit `--baseline` 才写盘、`--gate` 逐 key 增减都红；doc_baseline_check 无 `--refresh`，`compare` 逐行精确比对。
- **解码/行尾**：`_decode` utf8→gb18030→replace 双向自检；`eol_discipline` 用 list 精确行匹配策略行，注释锚点不命中。
- **依赖顺序/跨仓**：`select_gates` unmatched 交调用方，任何 unmatched/空集执行前返回 UNRUN；`_norm_repo_path` 跨盘失败 fail-closed，b231 同名覆盖已修。
- **形状守卫活性**：全量 grep `assert True|assert 1|assert not not` 无匹配。
- **边缘观察**（不立项）：`doc_baseline_check.py:54` 的 `main.checks` 正则无 `^` 锚、真树命中 13 处（line 1046 一行 37263 字符的巨型汇总行，第一处 1412=现行值=baseline）。实测把现行值改错仍被 `compare` 抓红（re.search 取第一处即现行值）；构造"应红却绿"须人为在现行值前插入一条等于 baseline 的历史文字——防御性加固，无真实编辑路径，按"不要提无复现的防御性改进"不立项。

### 2.4 主审独立重评挂账项：0 立项

- **`getJSON` 形状未校验**（b250 降级项，本轮批判性重评）：坐实现象——`useMenuFavorites.ts:31`/`useRecentViews.ts:33` 用 `as T[] || []`，`|| []` 只挡 null 不挡 `{}`/数字/字符串（truthy 穿透后 `.some/.filter` 抛错）；对比 `useDashboardLayout` 走 `normalizeLayout` 有清洗。但维持 b250 裁决：① 三处 localStorage 键只有本站 `setJSON(key, list)` 写入，正常路径恒为数组；② 非数组只能来自手动篡改/旧版本残留，用户清站点数据可自修（可恢复）；③ `getJSON` 返回 `unknown`、形状由调用方判定是合理契约，其余调用方全仓同构，单改三处反而制造不一致（b249 判例）；④ 无真实、不可自修的受害者。
- **AK 签名不含 query**：`string_to_sign` 确不含 query，但唯一 AK 路由 `/open/v1/profile` 不读 query（身份来自验签后 `AkIdentity`），无受害者；修协议需所有 AK 客户端重签（breaking），按 b238 不立项。
- **MySQL 恢复无事务 / cancel-after-commit / 配置 clamp / status 值域 / i18n 静态语言包 / 部署三项**：逐条重评，均为深思熟虑的设计取舍或有守卫的既有机制，无一有"可证伪、不破坏链路、不 breaking"的更优方案。

## 3 本轮产出与四维度横查

- **产出**：四路深审的完整排除证据沉淀（本台账），避免后续轮次重复扫描已证伪方向。无代码改动（不制造假修复）。
- **四维度横查**：本轮无落地修复项，故无"连带修复"；但深审过程已对各候选做同一判据/同一入口/同一渲染分支/共享工具调用方的四维判定（见 §2 各条），确认无"一处有守卫、同类副本无守卫"的可坐实缺口。`getJSON` 的 `useDashboardLayout`（有 normalize）vs 其余调用方（无）是表面不齐，但经 b250 裁决为合理契约分层，非漏网。

## 4 验证（本轮只测变化面，全量断面 b257）

| 项 | 命令 | 结果 |
| --- | --- | --- |
| 起点关键门禁 | `run-gates.py --only`（14 把） | 14/14 PASS |
| 门禁结构自检 | `run-gates.py --selftest` | 87 条双向 PASS（门门禁） |
| rust_hygiene | `--selftest` / `--gate-qualified` | 33 条双向 PASS / EXIT=0，真树 open 122/qualified 50/未命中 0（b264 修复稳定） |
| doc_baseline | `--selftest` | 24 项逐项 +Δ 变异全被抓 |
| 悬挂 | `python scripts/dangling_audit.py` | 18 枚红=[] 无新增 |
| eol | `python scripts/eol_discipline.py` | 三仓合规 |
| 门禁数 | `run-gates.py --count` | 116 |

## 5 终态回填

- **改动面**：仅本台账（docs/optimization/quality-batch-265-2026-11-22.md）；无代码/脚本/文档基线改动。
- **深审结论留痕**：四路 + 主审独立重评，覆盖 30+ 候选/观察点，全部证伪或维持挂账；0 立项，未凑数。
- **悬挂**：wip 审计 18 枚 red=[] 无新增；三仓 tracked 干净、gitlink 一致。
- **结论**：项目在第 38 轮呈现极高防御密度，本轮无可坐实的新缺陷。诚实记录 0 立项，把资源留给下一个十轮全量断面（b257 之后的下一个整十轮）或新功能引入时的重新评估。
