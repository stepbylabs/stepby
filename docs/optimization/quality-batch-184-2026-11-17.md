# 质量批次 b184 台账（2026-11-17）

轮次：**增量轮**（十轮节奏：b180 全量后 b181/b182/b183/b184 增量，本轮只测变化面，不跑全量）。

立项：起点三仓有一批 b184 进行中未提交改动（根仓 `n_ref_check.py`、axum `breaker.rs`/
`idempotency_slot.rs`/`idempotency.rs`/`mod.rs`、vue `deep-e2e.mjs`），先逐项核验正确性与
"是否有更优方案"，再接 3 路并行差异化只读深审（后端并发/事务、前端权限/竞态、门禁/e2e 判据）。
每条审计发现**回代码取证**——举证失实、有 flake 风险、改动面大收益低的一律不落地并写明理由（§5）。
每项真实修复含级联影响点一并处理，禁止占位/TODO/mock。

## 0 起点核查（全部实测，非采信台账）

| 判据 | 读数 |
|---|---|
| 起点悬挂审计 `dangling_audit.py --json` | `red=[]`，根仓 0 / axum 0 / vue 3（均已定性登记） |
| 起点工作区 | 三仓各有未提交改动（b184 前半程产物），无 stash |
| axum `cargo check --lib` | 0 warning / EXIT=0 |
| vue `vue-tsc --noEmit` | EXIT=0 |
| 文档门禁 `n_ref_check --gate` | 引用面 45 编号 / 185 处，0 未在册 |

## 1 落地项：b184 前半程产物（起点已有，本轮逐项核验正确性后纳入）

### 1.1 门禁 P0 — `n_ref_check.py` 两处假绿修复
- **① ASCII `\b` 后边界漏采**：`ID_RE = N-(\d{3}-[A-Z])\b` 在中文紧邻（`N-155-G条`）时
  `\b` 不成立（中文是 `\w`）⇒ 紧贴中文写的无载体引用被漏采 = 假绿。改负向先行断言
  `(?![A-Za-z0-9-])`：中文紧邻能采、ASCII 延续（`N-155-GXYZ`）仍不误采。
  定义侧 `DEF_*_RE` 刻意**仍用 `\b`**（两侧方向不同：引用侧放宽只多抓悬挂=安全方向，
  定义侧放宽会把台账正文误当登记=假绿方向，故不统一）。
- **② 非 UTF-8 / 读失败静默跳过**：`except (UnicodeDecodeError, OSError): continue` 会把整份
  GBK 文件跳过 ⇒ 里面的未登记编号漏报。改 `errors="replace"` 宽容解码（替换字符不触发
  ID_RE，ASCII 编号仍可读）；真·OSError 则 `RuntimeError` FATAL，不得降级成"跳过=没有悬挂"。
- **判据**：selftest +4 条（⑥c 非 UTF-8、⑥c2/⑥c2b 中文紧邻与 ASCII 延续双向、⑥d 定义侧
  OSError FATAL）；`--selftest` 16 条双向、`--gate` 全绿。

### 1.2 后端 P1 — breaker 熔断探测取消后永久停摆
- `BreakerState::HalfOpen` 加 `since`：探测 future 被 drop（超时/进程收尾）时 `record_at`
  永不调用，`probe_pending` 会永久卡 true 让该 URL 出站静默停摆。`try_acquire_at` 在探测
  在途超过一个冷却周期仍无 `record_at` 时 reset 成 Open 重新计时（本次仍不放行，避免探测风暴）。
- **本轮追加修复**：防御性分支 `probe_pending:false` 注释声称"刷新自愈时钟"却沿用了旧 `since`，
  一旦走到该分支会把刚放行的探测立刻误判超时 reset（与语义自相矛盾）。改为 `since: now`
  并用 `..` 忽略解构字段，消除 unused 警告。判据：`test_cancelled_probe_self_heals_after_cooldown`
  （探测取消→一个冷却后自愈→再一个冷却能重新探测），breaker 12/12。

### 1.3 后端 P1 — 幂等槽 future 取消后挂满 TTL
- 新增 `common/idempotency_slot.rs` RAII 守卫（复刻已验证的 `held_lock.rs`）：`middleware/idempotency`
  原本只在 `next.run().await` 返回后按状态 DEL，future 被丢弃时 DEL 永不执行 ⇒ 槽位挂 24h，
  同 key 重试一律 409。守卫：成功 `keep()` disarm、失败 `release().await` 删除、取消 Drop 兜底
  spawn 后台删除（超时+panic 隔离+`bg:idempSlotRelease` 指标；运行时已关闭时不 spawn）。
- 判据 5 例（keep/release/失败/Drop 兜底/key accessor）全过。

### 1.4 e2e 判据三处修复（deep-e2e.mjs）
- **M2 批量强退启用契约**：`disabledBefore` 读失败折 false、`enabledAfter` 折 null，高负载下
  `isDisabled` 超时把正确行为误记 FAIL（假红）。统一三态：读不出来=null ⇒ `recordSkip`，
  确定状态才判契约。
- **M32 网络异常 500 注入**：旧 `evaluate` 覆写 `window.fetch` 拦不到 axios(XHR) ⇒ 500 注入
  从未生效、用例长期恒 SKIP（假绿）。改 `page.route('**/system/user/list*')` 拦截（SW 已被
  `createPage` 全局 `serviceWorkers:'block'`，与 M24 骨架屏同款成功范式）；加 `routeHit` 探针
  证明注入真生效，未命中不判反馈；finally 用 `unroute` 而非整页 reload，避免污染后续模块。
- **M42 TOTP 错误验证码不绑定**：断言名是安全契约"不绑定"，旧判据只看错误提示（弹任意提示
  即 PASS、从不验证"未绑定"）。补核心证据：错误码提交后 `.totp-card .enabled-state` 不得可见，
  误绑定即 FAIL；错误提示另记软断言。
- **M32 500 注入的 console 级联（本轮实测发现并修）**：page.route 让 500 真正生效后，Chromium
  把该预期失败记成 console error（`status of 500 (Internal Server Error)`），被模块末尾
  `checkConsoleErrors` 判红（e2e 首跑 91/1）。这恰反证旧 fetch-hook 版是假绿（注入根本没生效、
  自然没有 console 噪声）。修法：M32 调用点传精确 ignorePattern 只豁免这一条消息形态，
  其它状态码照常判红、失败请求清单仍完整记录该 500（code=500 msg=模拟服务器错误）可追溯，
  且不进全局 console-allowlist 登记表（谁注入谁豁免，与 M32 既有 400 豁免同范式）。

## 2 落地项：本轮深审新增（每项含级联影响点）

### 2.1 后端 P1 — `with_write_guard` future 取消后闸挂满 TTL（b184 同族遗漏）
- **触发**：`with_write_guard` 在 `fut.await` **之后**才 `store.del(...)`。handler future 被丢弃
  （客户端断开 / router 120s 止损层 / 进程收尾）时那行永不执行 ⇒ 闸挂满 TTL（PAT 30s / 部门树 /
  回放启动），期间该用户/租户/录制的所有写操作收到假 409，而并没有并发。与 §1.2/§1.3 同族。
- **方案**：复用 §1.3 的 RAII 守卫——在 `idempotency_slot.rs` 加语义中性别名 `HeldKeyLease<S>`，
  与幂等槽共用同一份释放实现（避免"两把锁两个严格度"，AGENTS ㉘）。`with_write_guard` 签名改
  `&Arc<dyn SharedStore>`（Drop 里 spawn 要求 'static，三个调用点都持有 Arc），抢到闸后
  `HeldKeyLease::new(store.clone(), key)` 覆盖整个 await 窗口，成功/失败一律 `release().await`
  （写闸不像幂等槽成功时 keep），取消走 Drop 兜底。
- **级联**：三个调用点 `sys_pat_service.rs` / `sys_dept_service.rs` / `op_recording_replay.rs` 的
  实参从 `self.store.as_ref()` 改 `&self.store`；write_guard.rs 测试内 `store.as_ref()`→`&store`、
  fail-closed 测试的 LocalStore 包成 `Arc<dyn SharedStore>`。
- **判据**：新增 `cancelled_future_releases_guard_via_drop`（oneshot 驱动到业务 await 点后 drop
  future，轮询重抢证明 Drop 兜底已释放）；write_guard 6/6、breaker 12/12、idempotency 11/11、
  idempotency_slot 5/5，`cargo check`/`clippy --lib` 0 warning。

### 2.2 前端 P2 — 通知中心详情取数竞态
- **触发**：`views/system/notice-center/index.vue::handleViewDetail` 异步 `getNotice` 后写
  `currentNotice.value` + 打开弹窗，无并发守卫；连点两行/深链快速切换时先发后到把 A 的正文
  显示成 B 的。不在 latestRequest guard 承诺面（白名单盲区，b181/b183 同族）。
- **修复**：建独立 `detailGuard`，入口 `invalidate()+begin()`，落地块 `isCurrent(ticket)` 判票；
  行点击与工作台深链 watcher 两条入口都汇入 handleViewDetail，一处覆盖。
- **级联**：纳入 `latestRequest.guard.test.ts` 的 `WIRED_TARGETS`（承诺面 26→27 函数 / 17→18 文件），
  ⑦ 逐函数判票 + ⑨ 差异法活性自动覆盖新站点。守卫 10/10。

### 2.3 前端 P1 — submitGuard 判据假绿：`validate(async (valid` 漏采 + passkeys 双投
- **判据假绿**：`submitGuard.guard.test.ts::VALIDATE_RE = /\.validate\(\s*\(\s*valid\b/` 只认
  `validate((valid`，不认 `validate(async (valid`。全树唯一一处 async 变体是
  `views/system/user/profile/passkeys.vue::handleAdd`——恰好绕过守卫，成为恒绿假绿。
- **真实缺陷**：passkeys 的 `adding.value = true` 写在 validate 的 async 回调里，回调前无同步闸；
  回调延迟执行时按钮 `:loading="adding"` 仍 false，连点可双投 `registerStart`。
- **修复**：① VALIDATE_RE 加可选 `async\s*`；② passkeys handleAdd 首行加 `if (adding.value) return`；
  ③ 合成双向 +2 例（async 缺闸红 / 有闸绿）。**活性实证**：临时摘掉 passkeys 同步闸⇒真实树用例
  点名 `passkeys.vue#handleAdd(adding)` 变红，还原后绿。submitGuard 4/4。

## 3 增量验证（只测变化面，全量按十轮节奏不跑）

| 判据 | 读数 |
|---|---|
| axum `cargo check --lib` / `clippy --lib` | EXIT=0 / 0 warning |
| axum `cargo test --lib common::breaker` | 12/12（含探测取消自愈） |
| axum `cargo test --lib common::idempotency_slot` | 5/5 |
| axum `cargo test --lib middleware::idempotency` | 11/11 |
| axum `cargo test --lib common::write_guard` | 6/6（含 future 取消 Drop 兜底） |
| 根仓 `n_ref_check --selftest` / `--gate` | 16 条双向 / 引用面 0 未在册 |
| 前端 `latestRequest.guard` / `submitGuard` | 10/10（承诺面 27 函数/18 文件）/ 4/4 |
| 前端 `vue-tsc --noEmit` / prettier（改动文件） | EXIT=0 / 全合规 |
| deep-e2e `--feature=2,32,42` 定向（嵌入式 :8080，入口 `index-B5X86EMG.js` / 166,623 字节） | **92 PASS / 0 FAIL / 1 SKIP**（M2 55/0、M32 24/0、M42 13/0；首跑 91/1 的 M32 console 500 级联已修；500 注入 routeHit=true 确证生效、错误提示可见、"错误验证码不绑定"安全契约 PASS、失败请求 9 条全为预期负向测试、后端 ERROR/WARN 0、点击落地失败 0） |

## 4 判定不落地的审计发现（逐条取证，写明理由）

### 4.1 门禁 `n_claim_check.py::NKEY_RE` 的 `\b` — 举证不足
- 审计称其 `\bN-(\d{1,3})\b` 有与 n_ref_check 同款的中文紧邻漏采。取证：台账中 N 编号均为
  `N-数字` 或 `N-数字-字母` 形态，数字后 `\b` 在紧跟中文/标点/`-` 时**恒成立**（只有后接另一
  字母数字才不成立，而该格式不存在）；扫描全台账"N-数字紧贴中文" 0 处。无真实触发形态，
  改动反而可能引入误报。**不落地**。

### 4.2 e2e `main.mjs::recordSkip` 的 `apiOk=null` 计 PASS — 设计取舍，非假绿
- 审计称 `const passed = apiOk !== false` 让 apiOk=null（无兜底 API）计 PASS 是假通过。取证：
  这是 b110「测试债轮」的明确重构——SKIP 用 `skipped:true` 单列统计、明细以 ⏭ SKIP 打印，
  apiOk=null 表示"场景确无 API 可兜底"（如可选集成缺凭据，见 b303 SCIM_BEARER_TOKEN 实证），
  刻意计 passed 以避免可选集成缺失让全量必红。有完整注释缘由与正控。**不落地**。

### 4.3 其余审计线（db_state_audit 档位解析 / doc_heading_guard 读失败 / view_reachability_scan）
- 增量轮聚焦已确证的 fail-open 与取消兜底族；这几条或需全量断面配合、或改动面超出增量轮
  可验证边界，登记为后续批次候选，本批不动（避免无证据的大范围改写）。

## 5 剩余挂账（承接 b183）

- N-177-D（MySQL/PG 实库，无环境，静态方言审计已覆盖）。
- tenant-audit 候选只减不报（P1，需台账登记机制配合，改动面较大，另批评估）。
- n_ref 同义 / heading 台账面 / md_table 分隔行（P2 已知 tradeoff）。
- e2e 其余 closeDrawer/closeDialog 返回值丢弃（§4.3 同批候选）。
- §4.3 三条门禁/e2e 线（本批判定不落地，留作后续批次取证）。

## 6 终态回填

**三仓提交**（按主题拆分）：
- axum `2ee8c04` — `fix(reliability):` 熔断自愈 / 幂等槽 RAII / 写闸取消兜底 + 全量 cargo fmt（12 文件）。
- vue `907f5e7` — `test(e2e):` deep-e2e 三处判据 + 500 console 级联（1 文件）。
- vue `17ea0c1` — `fix(race):` 通知详情竞态 + submitGuard async 假绿 + passkeys 同步闸（4 文件）。
- 根仓 — 本台账 + `n_ref_check.py` 假绿修复 + tenant-audit 全量副作用 + 两子模块指针。

**增量验证读数**（均为最终字节）：axum `check`/`clippy --lib` EXIT=0、0 warning；breaker 12/12、
idempotency_slot 5/5、idempotency 11/11、write_guard 6/6（含 future 取消 Drop 兜底）、
menu 3/3；`cargo fmt --check` 0 处（含 5 个预存格式债清零）；根仓 n_ref selftest 16 条双向 /
gate 0 未在册；前端 svgMenuIcons 8/8、latestRequest 10/10（承诺面 27 函数/18 文件）、
submitGuard 4/4、vue-tsc/prettier/eslint EXIT=0；deep-e2e `--feature=2,32,42`
**92 PASS / 0 FAIL / 1 SKIP**（入口 index-B5X86EMG.js / 166,623 字节）；文档门禁六把
（doc_baseline/md_table/n_claim/heading/n_ref/tenant-audit --full --gate）全 EXIT=0。

**悬挂审计**：起点 `dangling_audit --json` `red=[]`（根仓 0 / axum 0 / vue 3 枚已定性登记）。
vue 两次提交各留一枚 lint-staged WIP 备份 `701c62d` / `ff7dab7`：两枚的 `^{tree}` 均为
`fb14dac62f6d9df47a298d35efb52ee825deb8b5`，与最终 HEAD `17ea0c1^{tree}` **逐字符相同**、
`git diff --name-only` 对 HEAD 均空输出 ⇒ 钩子未改字节、本批 5 文件改动 100% 落地（树哈希尺成立）。
用 `commit-tree`（父=旧归档 tip `0db5db3` + 两枚备份）生成包装提交 `c2f3bad`，归档 ref 前移
（覆盖 124→126 枚）；两枚 disposition 逐条登记。**终态** `dangling_audit --json` `red=[]`
（根仓 0 / axum 0 / vue 3，与基线一致、无新增不可达提交），自检 45 条双向通过。

**残留警告说明**：vue 两条提交各有一条 commitlint `body-max-line-length` warning（不阻断），
系 commit message body 单行超 200 字符的格式提示，非代码/测试警告；所有代码层 clippy/
vue-tsc/eslint/prettier/cargo fmt 均为 0 warning。
