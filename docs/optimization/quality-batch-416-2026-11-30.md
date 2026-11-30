# 质量批次 b416（2026-11-30）：账号锁定生命周期单源化——「解锁成功但仍锁定」立案与修复

轮次类型：**变化面轮**（全量门禁电池于开轮已跑；变化面 libtest / vitest / 门禁 + 真机探针）

## 一、立案（真机取证）

开轮全量电池 **PASS 115 / FAIL 4 / UNRUN 8（127 把，960s）**。4 条红全部当轮收口（见 §二·7），
其余扫描发现的缺陷如下。

| # | 症状 | 取证 | 根因 |
|---|------|------|------|
| 1 | 管理员点「解锁」返回 **200「解锁成功」**，账号仍 429 | 真机（旧二进制）：造用户 → 5 次错口令 → 正确口令 429 → `POST /monitor/logininfor/unlock/B416PROBE` 得 200 → 再登录**仍 429** → 改用精确名再解锁才 200 | 解锁口用**原始路径参数**拼键（`login_fail:{路径参数}`），登录链用 `trim + 小写折叠`（`auth_service::login_fail_key`）。MySQL 默认 `*_ci` 下 `Admin`/`admin` 是同一账号、日志行保留用户输入的大小写 ⇒ 删的是不存在的 `login_fail:Admin`，计数实际在 `login_fail:admin` |
| 2 | 被 TOTP 锁定的账号「解锁」后仍登不进去 | 代码取证：`auth_service.rs` 的登录 TOTP 锁定键 `totp:login_fail:{归一化名}`（连续错 5 次 / 10 分钟，429）；解锁口只碰 `login_fail:` 一族 | 界面承诺是「解锁用户」，实现只清密码一族——半个动作 |
| 3 | TOTP 自助操作「错 4 次 → 成功 → 再错 1 次」即被锁 10 分钟 | `totp_handler.rs` verify/disable 的成功路径都不清 `totp:{verify,disable}_fail:{uid}`；而登录链成功后**是**清的（`finalize_login` / TOTP 登录成功 DEL） | 同一类计数两个口径：锁定语义从「连续失败」漂移成「窗口内累计」 |
| 4 | 同上两处的**畸形计数 fail-open** | verify/disable 用 `.and_then(\|v\| v.parse::<i64>().ok())`（畸形 ⇒ `None` ⇒ 当作"从未失败"）；登录链是 `fail_count_from_store`（畸形/负值 ⇒ 按上限=已锁定） | 同一威胁模型两处严格度相反：把计数改成非数字即可解锁 |
| 5 | 管理员重置口令后，用户拿着新口令仍被 429 | 代码取证：`reset_user_pwd` 只写口令/强改密标记，不清计数；同类操作 `change_status` 停用→启用、`unlock` 都是"能重置/放行"的入口 | 旧口令的失败锁定在新口令下已无意义，却继续挡住唯一合法用户（窗口 5 分钟） |
| 6 | 解锁成功但**列表不刷新**；空用户名行可把请求打成 `/unlock/undefined`；中文确认文案说「解锁用户 X **数据项**」 | `views/monitor/logininfor/index.vue`：`handleUnlock` 成功后无 `getList()`（同页删除/清空都刷新，`operlog` 清空也刷新）；`selection.map(item => item.userName!)` 用非空断言；`zh-CN/monitor.ts` 的 `confirmUnlock` 是删除族模板照抄 | 三个独立小缺陷，同一入口 |
| 7 | 开轮电池 4 红 | `recover`/`recoversynth`：仓根 `logs/`（后端 `[log].file_path` 默认落点，起过一次就出现、被 `.gitignore` 覆盖）未在采集面定性；`pcdisc`/`pcdsynth`：b415 入库的 `scripts/realtime_probe.py` 含大量中文却没有 stdio 编码守卫（GBK 控制台第一条中文 print 即 `UnicodeEncodeError`，整批输出变空串） | 工具/采集面缺口，非业务代码 |
| 8 | 报表列探针 `db.begin().await.ok()?` 静默降级 | `report_dataset_service.rs`：同函数其它失败臂（读列失败、0 列）都留 WARN，只有"事务都开不起来"这条没有 | 基础设施故障与"模板真的没有列"在日志里同形 |
| 9 | 真机探针批跑在第 6 次登录被限流挡死 | `flows job lockout fuzz endpoints` → `endpoints` 段 `[FATAL] 登录失败（status=429）`；且 `endpoints` 把 429 直接放过（429 不是 5xx）⇒ 限流吞掉一半采集面仍判绿 | 探针工具自身：每子命令重登（登录 IP 限流 20 次/分钟）；扫描面没有"被限流吞掉"的覆盖率判据 |
| 10 | `flows` 的「部门可查」恒红，且每轮**遗留一条探针部门** | 批跑 FAIL 1（`部门可查`）；库内实测 3 条同名 `b999probe-dept`（三次运行各留一条）；`/system/dept/list` 响应是 `{data:[…]}` 而探针用读 `rows` 的 `first_id` | 部门树是**非分页**端点，形状与分页端点不同；取不到 id 后整段子部门/拒删/清理被 `if dept_id:` 跳过——断言红 + 残留同时发生 |
| 11 | 全量 libtest 红 1 条：`every_sensitive_dto_field_is_in_the_flat_list` panic `start byte index 1516 is not a char boundary` | 全量跑（2919 passed / 1 failed）；`oper_log.rs` 的 `dto_sensitive_fields` 用 `idx.saturating_sub(400)` 当**字节**切片起点 | 判据在中文注释上按字节回退 400，可能落进 3 字节字符中间；**是否触发取决于同文件其它内容的长短**（本轮只是改了相邻 DTO 的注释）。判据自己 panic = 真缺陷被掩盖 |

## 二、修法（全部真实现，无占位）

| 项 | 落点 |
|---|------|
| ① 键派生/读取/清零单源 | 新增 `src/shared_store/lockout.rs`：`LOGIN_FAIL_PREFIX` / `TOTP_*_PREFIX` 常量、`login_fail_key`（trim+小写）、`user_fail_key`（按 uid）、`fail_count_from_store`（fail-closed）、`account_lockout_keys`（密码+登录 TOTP 两族）、`clear_account_lockouts`。`auth_service` 的私有实现整段移除并改为导入（4 处调用点全部走常量） |
| ② 解锁真生效 | `sys_logininfor_handler::unlock`：目标存在时以**账号本名**为准（`target.user_name`，SQLite 下大小写敏感也不会漏删日志）；DB 删除与计数清零共用该名；清零走 `clear_account_lockouts`（两族一次 DEL）；`Ok(0)/Ok(n)/Err` 三态分别 debug/info/warn，失败不静默 |
| ③ TOTP 计数生命周期 | `totp_handler`：读取改 `fail_count_from_store`（畸形 ⇒ 按已锁定 + WARN）；新增 `clear_fail_counter`，verify/disable 成功后清零（失败留 WARN，注明"残留会让下一次失败提前锁定"） |
| ④ 口令重置/停用即清计数 | `sys_user_service::reset_user_pwd`（落库成功后清）、`update_user_status`（停用分支撤权后清）；均 best-effort + WARN |
| ⑤ 前端解锁 | 成功后 `getList()`；选择集只收**有用户名**的行（`typeof name === 'string' && name !== ''`）；`zh-CN` 文案改为「是否确认解锁用户"{name}"？登录失败计数将清零，账号可立即重新登录。」（en-US 同步） |
| ⑥ 列探针留痕 | `report_dataset_service`：`match db.begin().await` 失败 → WARN「列元数据探针开启事务失败（回退词法推断…）」后返回 `None` |
| ⑦ 工具缺口 | `recovery_gap.py` 的 `SKIP_DIRNAME` 登记 `logs`（产物身份，含"干净克隆上不存在 ⇒ 不能进排除表"的理由）；`realtime_probe.py` 补 `setup_stdio()`；`ensure_auth` 令牌复用（`/getInfo` 复核，401/403 才重登，429 视为限流继续但由子命令正向对照暴露）；`endpoints` 对 429 按 `Retry-After` 退避重试一次并新增「扫描面未被限流吞掉」覆盖率断言；新增 `Ctx.data_rows`（`{data:[]}` 形状）并把部门段改为按 deptName 精确取 id（顺带补「子部门可查」正向断言） |
| ⑧ 判据自身 panic | `oper_log.rs::dto_sensitive_fields`：`attr_start` 从 `idx-400` 起**逐字节前移**到最近的字符边界（`is_char_boundary`），并新增回归用例（402 字节中文前缀 ⇒ 旧实现 `index 2 is not a char boundary`） |

判据（新增）：
`shared_store::lockout::tests` 4 条（归一化 / fail-closed 五结局 / 两族键与单源归一化 / uid 族隔离）、
`sys_logininfor_handler::tests::unlock_clears_lockouts_via_single_source`（反向禁止裸 `format!("login_fail:` + 正向要求调用清零）、
`totp_handler::tests::totp_fail_counters_are_single_sourced_and_cleared_on_success`（双向：键与两处清零各 1 次）、
`report_dataset_service::tests::temp_view_probe_binds_all_statements_to_one_connection` 增补"开启事务失败必须留痕"、
`middleware::oper_log::tests::dto_sensitive_fields_survives_multibyte_prefix_at_slice_edge`（402 字节中文前缀；变异回裸切片 ⇒ panic 当场红）。
原 `auth_service` 的两条键/读取用例随实现迁入 `lockout` 模块（同一判据不留两份）。

## 三、同类横向检索（四维，AGENTS 铁律 3）

| 维度 | 检索键 | 命中与判定 |
|------|--------|-----------|
| 同一判据 | `login_fail` / `totp:*_fail` / `format!("login_fail` | 生产码唯一派生点收敛到 `shared_store::lockout`；剩余字面命中逐条判定：`entity/sys_shared_kv.rs` 文档、`monitor_cache_handler` 的缓存前缀清单（只做键前缀展示，不派生计数键）、`auth_service` 文档注释、`sys_logininfor_handler` 的反向判据字面（测试夹具）——均非第二份派生 |
| 同一入口 | 解锁 / 重置密码 / 停用 / TOTP 自助 | 四个入口全部接线 `clear_account_lockouts` / `clear_fail_counter`；**删除用户不接线**：行已物理/软删、计数 5 分钟内自过期，同名账号重建窗口内的继承属可自愈的极端边界（已在 §四 记录，不作为缺陷挂账） |
| 同一渲染分支 | 「操作成功后是否刷新列表」 | `logininfor` 解锁是唯一缺口（同页删除/清空、`operlog` 清空、`dataRule` 保存均已有 `getList/load`）；`userName!` 全仓仅此一处 |
| 共享工具调用方 | `login_fail_key` / `fail_count_from_store` 的调用点、`realtime_probe` 的 `ensure_auth` | 迁移后调用点：`auth_service` 4 处（check/record/成功 DEL/TOTP 登录）＋ `unlock` ＋ `reset_user_pwd` ＋ `update_user_status`；`ensure_auth` 是全仓唯一探针登录点（`Ctx.login` 仅被它调用，已核）⇒ 令牌复用不改变任何子命令的鉴权语义 |

## 四、候选排除（扫描后证伪，附证据）

| 候选 | 结论 |
|------|------|
| 「TOTP 登录成功后不清失败计数」 | **不成立**：`auth_service` 的 `verify_totp_if_enabled` 成功分支已有 `store.del(&[fail_key])`（含"清除失败会提前锁定"的 WARN）——缺陷只在**自助 verify/disable** 两处 |
| 「解锁只清密码一族是产品设计（TOTP 有独立 TTL）」 | **不成立**：`logininfor.tip.confirmUnlock` 的承诺是"解锁用户"，而 TOTP 锁定同样让该用户无法登录；管理员没有任何其它入口清 TOTP 登录锁定 |
| 登录 429 缺 `Retry-After` | **证伪**：密码锁定分支 `ServiceError::with_retry_after` → `AppError::from` 委托（`common/error.rs` 有 `service_error_delegation_carries_retry_after` 单测）→ `IntoResponse` 写头；真机实测锁定响应头 `Retry-After: 299`（早先探针"没读到"是读取侧把 429 的 IP 限流分支当成了账号锁定） |
| `components/CodeEditor` / `MarkdownEditor` 零引用 | **非缺陷**：开源定位下属于可复用组件能力（AGENTS「大而全」），删除等于砍能力；且未被任何路由引用 ⇒ 不进主包 |
| `sys_task` 表无运行期清理 | **不成立**：b407 已在 `cleanup_expired_logs` 第十二臂按 `retention_days` 清终态行 |
| 定时任务跨实例重复执行 | **不成立**：`execute_with_logging` 统一持分布式锁（P0-58），手动执行与 cron 同路径 |

## 五、验证

| 项 | 结果 |
|---|------|
| 变化面 libtest | `lockout totp_handler sys_logininfor` **17 passed / 0 failed**；`temp_view_probe auth_service sys_user_service` **86 passed / 0 failed** |
| 全量 libtest（改了共享模块） | 首跑 **2919 passed / 1 failed / 1 ignored**——唯一红是 §一·11 的判据自身 panic（预存缺陷，按字节切片），修复 + 新增回归用例后复跑见下行 |
| 全量 libtest（最终字节） | **2921 passed / 0 failed / 1 ignored**（`cargo test -j 4 --workspace --lib` EXIT=0，313.47s；较 b415 的 2916 增 5 = lockout 4 + oper_log 回归 1） |
| 前端 | `vue-tsc --noEmit` 0 错；`eslint` 3 个变化文件 0 错；`vitest src/i18n` **71 passed**（5 文件） |
| 真机探针 `lockout` | **9/9 PASS**（造用户 → 5 次失败 429 → 变体名解锁 200 → **正确口令 200** → 清理日志 7 行/用户，残留 0） |
| 变异（判据有效性） | ① 把解锁清零改回裸键删除 → 重编重启 → `lockout` 当场红在「解锁后必须立刻能登录（status=429）」；② 把 `attr_start` 改回裸 `idx-400` 切片 → 新用例当场 panic（`not a char boundary`）。两次均 `cp` 还原 + `touch` + 重编后复绿（**未用 `git checkout`**） |
| 真机探针 `flows job lockout fuzz endpoints` | **76 PASS / 0 FAIL / RC=0**（含 `lockout` 9 条；`job` 的"遗留坏行"1 条按设计 SKIP——未传 `--db`，不当作通过）。首跑暴露并当轮修掉两处探针缺陷：登录限流挡死 `endpoints`（→ 令牌复用）、部门树 `{data:[]}` 形状用 `rows` 读取导致恒红 + 每轮残留（→ `data_rows` + 精确取 id）；库内 3 条历史 `b999probe-dept` 已清 0 |
| 登录锁定响应头 | 真机实测：5 次失败后用**正确口令**请求 → `429 密码错误次数过多` + `Retry-After: 299`（`Retry-After` 存在性证伪见 §四） |
| 测试数据态 | 探针按设计走产品 `DELETE`（顺带验证删除链路）⇒ 软删行由标准形状清理收口：`cleanupE2eResidue` 实删 **293 行**（users 15 / depts 7 / roles 5 / posts 5 / dict_data 5 / dict_type 5 / job 9 / 过期共享态 242），随后 `testdata` 门禁 **PASS 2 / FAIL 0** |
| 门禁 | 开轮全量电池 **115 PASS / 4 FAIL / 8 UNRUN**（4 红全修，见 §一·7）；收尾按变化面分批复跑：`recover/pcd/eol/rusthyg/iflet/doc*` **22/0/0**、`doc*` **18/0/0** 与 **15/0/0**、`prod/dialect/pg/tsexport/cfg` **12/0/1**（UNRUN=`endpcov`：基线窗口与数据集自证窗口不一致，设计内）、`hyg/sensit/console` **6/0/0**、`testdata` **2/0/0**；门禁总数仍 **127** 把 |

## 六、落地与收口

| 仓 | 提交 |
|---|------|
| stepby-axum | `8c87cd5` fix(auth,b416)：锁定计数键单源化 + 解锁/重置/停用真清零 + 判据字符边界（8 文件，+473/−120） |
| stepby-vue | `4fedebe` fix(monitor,b416)：解锁成功后刷新 + 只收有用户名行 + 文案澄清（3 文件） |
| 根仓 | `69b2324` docs(quality,b416)：台账/CHANGELOG/探针与采集面修复/子仓指针（6 文件） |

- **悬挂提交**：vue 提交时 lint-staged 留下 `c1c1664`——树哈希尺 `c1c1664^{tree}` = `HEAD(4fedebe)^{tree}` = `551a77f6…`，`git diff --name-only` 0 文件 ⇒ 无独有内容；以旧归档 tip `10e9326` 与本枚为父生成包装 `a653167`（tree=HEAD^{tree}）并入 `refs/archive/lint-staged-backups`，dispositions 逐枚证据（40 位 sha）写入基线，`--update-baseline` 后复审 **0 新增**（27 枚均在基线内）。
- 运行期资源：本轮启动的后端进程已停止；三仓工作树干净。
- 基线同步：`AGENTS.md` / `TESTING.md` / `docs/optimization/current-baselines.json` 的 libtest 基线同批更新为 **2921**（`doc_num_guard` 双向核对：文档 = JSON = 实测；只改一处会红，本轮实测先红后绿）。

## 七、挂账

无。

## 八、过程插曲（判据与工具的有效性记录）

- **变异还原按 b370 教训执行**：只做精确反向替换、用 `cp`（不用 `mv`）还原备份并 `touch` 源文件，
  避免 cargo 以 mtime 判"源码没变"而复用变异产物（单跑绿、全量红的假红）。
- **写文件统一 `newline='\n'`**：本轮用 Python 做批量文本替换时显式声明，避免把 LF 写成 CRLF（`eolcheck` 守护）。
- **探针自己也会骗人**：批跑第 6 次登录撞登录 IP 限流（20 次/分钟）导致 `endpoints` 整段 `EnvUnusable`；
  修复令牌复用后，`endpoints` 又暴露"429 不是 5xx ⇒ 限流吞掉采集面仍判绿"——两条都按"没跑到 ≠ 通过"收口。
