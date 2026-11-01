# 批一百四十五（2026-11-01）｜"读不出来"的两侧收口：出站错误体、入站 multipart、凭据三态，以及一次背压冒充参数错误

> 档位＝**增量轮**。只跑本批产生变化的判据 + 影响面 + 收口必跑的静态与数据面；全量浏览器三套件与 84 把电池整跑排在 **b150**。

## 0. 一句话

b145 把"读不出来"这一族从**服务端判定**（b144 的 A 族）延伸到它剩下的三个断面：出站**错误响应体**被 11 处折成空串（依赖明明说了"为什么拒绝我"，日志与告警里只剩一个状态码）、入站 **multipart 字段**读失败被折成"你没带这个字段"（把传输故障报成用户的错）、IP 库凭据**解不开**被写成"没填"并且会让一次毫不相关的保存把坏密文**永久删掉**；外加一条批内新立案——在线调试器把**背压冒充参数错误**（同一个坏 URL 时而 400 时而 429，绿红由并行度决定），以及 b144 按实登记的三件遗留（N-144-F 死壳、N-144-G 逃逸访问器、N-144-H 新鲜度归因）一并收口。

凭证：本批 libtest **2014 passed / 0 failed / 1 ignored**（+21 / 消失 0）、vitest **236 文件 / 2213 例**（+1 / +9）、`governance` 24 / `migration` 12 / `fmt` / `clippy -D warnings` / `docgate` / `cargo build` 全 EXIT=0；§4 逐条给数。

---

## 1. 立项与取证

### 1.1 N-144-J｜出站错误体被折成空串：依赖说了理由，运维一个字也看不见

取证（HEAD 口径）：`resp.text().await.unwrap_or_default()` 与它的两个变体（`unwrap_or(String::new())`、`.ok()` 后直接丢弃）在**出站族**里共 **11 处 / 7 个文件**：

| 文件 | 处数 | 这条链失败时运维本来能看见什么 |
|---|---|---|
| `ai/config_service.rs` | 1 | 模型网关的具体拒绝（额度用尽 / 模型名不存在 / 上下文超限） |
| `ai/provider.rs` | 1 | 推理流的 4xx 理由 |
| `common/upload_scan.rs` | 1 | 病毒扫描服务"哪个文件、命中什么规则" |
| `service/im_robot_provider.rs` | 2 | 企微/钉钉的 `errcode`+`errmsg`（`45009 api freq out of limit` 这类只能从体里读） |
| `service/ip_location_service.rs` | 1 | MaxMind 的 `Account access denied` / `ip_blocked` |
| `service/sms_provider.rs` | 3 | 阿里云/腾讯云的具体错误码（`isv.AMOUNT_NOT_ENOUGH`） |
| `storage/s3.rs` | 2 | S3/兼容网关的 `<Message>`（`SignatureDoesNotMatch`、`AccessDenied`） |

为什么这不只是"可观测性削减"所以可以推 later：AGENTS B.4 的 `outcome` 是**闭合词表**（`ok|error|timeout|panic|rejected`），指标层没有自由文本槽——"为什么被拒"这件事**只能**落在日志与告警文本里。旧写法把它统一折成空串，于是 `record_outbound(.., "error", ..)` 计数正确而理由为空，运维看到的是"短信通道坏了"，看不见"余额不足"。判据不是"这算不算敏感字段"，而是**未认证者能推断出什么 / 值班人还差什么才能动手**（C.9 的同一条尺，两个方向）。

落法（`src/common/outbound_error_body.rs`，新公共件，374 行含 8 条用例）：

1. **两个哨兵而不是一个**：`EMPTY_BODY_SENTINEL = "（响应体为空）"`（依赖确实给了空体，这本身是事实）与 `unreadable_sentinel(detail)`（读体这一步失败，带 io 原因）。把二者并成一个"（未取到）"就丢了一次可归因的区分。
2. **只有 JSON 才过 `sanitize_response_body`**：XML/HTML 依赖的原因必须原样留下。第一版对全部文本做 JSON 遮蔽，实测把 S3 的 `<Message>AccessDenied</Message>` 与 maxmind 的 HTML 错误页整段洗成 `[REDACTED]`——那是换了一种方式藏起来，不是把理由取回来。判据形状改成"先判是不是 JSON（`{`/`[` 起头且能 parse）"，并由 `real_dependency_reasons_survive_masking` 钉住。
3. **顺序是"先脱敏后截断"**（b138 同源）：先截 480 字节会把 `D:\deploy\uploads\…` 截成一个看起来无害的前缀而漏掉后半段，也会把 `?token=abc…` 截在中间使遮蔽规则看不见键名。管线固定为 `fold_abs_paths` → `redact_query_values` →（仅 JSON）`sanitize_response_body` → 折叠成单行 → `safe_truncate`（UTF-8 边界安全，b99 那条截断不破坏字符的要求直接复用）。
4. **读侧限长** `MAX_BODY_READ_BYTES = 64 KiB`：错误体再大也不该把内存吃穿，超限打 `…（已截断）` 的可见标记，不做静默丢弃。
5. 指标**不新增自由文本槽**（闭合词表 + 基数控制，AGENTS B.4「口径失真比缺指标更糟」的反面即"把原因塞进标签"）。

11 处调用点全部改走 `read_error_body(resp, label).await`，`label` 沿用既有指标口径（`sms:aliyun` / `storage:s3` / `im_robot:wecom` …），因此 `/metrics` 的标签集合一字未变。

### 1.2 入站断面｜multipart 字段读失败被折成"你没带这个字段"

HEAD 的 `handler/upload_chunk_handler.rs::chunk_part` 三个读点各有自己的坏法：

- `multipart.next_field().await.map_err(...)`：这一处**有**上抛，但把 `e` 原样拼进 400 文案；`field.text()` 底下是临时文件写入，它的 `io::Error` 文本可以带 `D:\…\uploads\tmp\part-3.bin`，即**部署目录结构被写进未认证者可见的响应体**（b73 `/health` 泄漏路径的同族，只是这次走 400）。
- `session_id = field.text().await.unwrap_or_default();`：读失败折成空串 ⇒ 走进 `validate_session_id` 的"格式非法"分支 ⇒ 客户端被告知"sessionId 非法"，而它明明给了合法的那个，照着提示重试**永远失败**。
- `part_index = field.text().await.ok().and_then(|t| t.trim().parse().ok());`：读失败与"没带字段"折成同一个 `None` ⇒ 一次连接中断被报成客户端漏字段（`缺少 partIndex 字段`）。

这三处与 b144 A 族同形，只是面在**入站**：失败被写成"用户的错"。修法是一条唯一出口 `multipart_rejected`（键 `error.file.multipart_parse_failed` 全仓仍只出现 **1** 次），三处共用，回显细节先过 `common::redact::fold_abs_paths`。
判据不是"改完了"而是三条同时成立：**故障与漏字段给不同结局**、**路径不进响应体**、**三处都在同一条出口上**（§3.3）。

### 1.3 N-144-I｜IP 库："解不开"被写成"没填"，并且会让一次无关保存把坏密文永久删掉

HEAD 侧两处折叠叠成一条数据丢失链：

```rust
// service/ip_location_service.rs（HEAD）
decrypt_config_value(&account_id_enc, master_key).unwrap_or_default()   // 解不开 ⇒ ""
// handler/ip_location_handler.rs（HEAD）
let aid = if dto.maxmind_account_id.is_empty() { existing.maxmind_account_id } else { … }  // 空 ⇒ "保留原值"，而原值已是 ""
// service/ip_location_service.rs（HEAD）
let account_id_stored = if account_id.is_empty() { String::new() } else { encrypt(..)? };   // 空 ⇒ 写空串覆盖
```

于是：管理员只想把更新源从 p3terx 切到 maxmind，`read_config` 因 `CONFIG_ENC_KEY` 轮换/损坏解不开旧密文 ⇒ 拿到空串 ⇒ "保留原值"分支保留的是**空** ⇒ 落库把那一列**写成空**。原本只要恢复旧密钥还能解回来的凭据，被一次无关保存静默删除。同时 `get_status` 那句 `self.read_config().await.unwrap_or_default()`（b144 N-144-I 点名的那行）把"配置读不出来"显示成默认档：`auto_update_enabled=false`、凭据空 ⇒ 与"确实没配"逐字段同形，运维会去"填一个库里本来就有的凭据"。

修法取三态而不是布尔（AGENTS 铁律的读侧断面，㊷ 的镜像）：

- 服务侧 `credential_outcome(cipher, master_key, decrypt) -> (值, present, unreadable)`；**解不开不再是空串**，`present=true, unreadable=true`。
- 写侧签名改 `Option<&str>`：`None` = 这一列不碰。这是本条的关键——修复"报什么"之前先修复"会不会写坏数据"。空串 `Some("")` 才是"清空"，而清空只有一个入口（`clear_credentials` 勾选框），语义不再靠"留空"这种含糊约定。
- `CONFIG_ENC_KEY` 缺失的 fail-closed 闸收窄到**确实要存新凭据**时（`storing_credential`）：只想改开关而不带凭据的保存不该被一条密钥未配置的错误挡住（那会把"默认安全"做成"默认不可用"）。
- `get_status` 保留文件事实（那半边仍然有用），只把 `config_available=false` 一并下发——这正是 N-144-I 里我自己写下的"正确形状不是 `?` 上抛"。
- maxmind 更新前置检查：`Unreadable` 必须先于"请填写凭据"报出（两条坏法各有专属文案），且**文案键必须真的不同**（§3.2）。

### 1.4 批内新立案｜调试器把背压冒充参数错误：同一次坏输入时而 400 时而 429

`handler/sys_http_debug_handler.rs` 改造后第一句是 `try_enter(HttpDebugExecute)`（`permits = 2`），**然后**才校验 URL。一个根本不会出网的请求（`ftp://…`、`TRACE`、环回地址）也要先抢许可：闸满时拿到 `429「该操作正在进行中（tool:http-debug）」`，而正确答案是 `400「URL 格式非法」`。这不是理论形状——本批两条既有集成用例（`integration_tests::sys_http_debug::{test_http_debug_rejects_invalid_url, test_http_debug_rejects_unsupported_method}`）在同轮三个调试用例并发时**随机红**（AGENTS ㉒：绿红由并行度决定）。

修法是把校验从 `execute` 里**抽出来**（不是复制一份，㉘）成纯函数 `precheck(dto) -> Result<Prepared, ServiceError>`：不发请求、不解析 DNS，因此可以排在占闸之前；`execute` 现在消费同一个 `Prepared`，两处不可能漂。闸满时非法输入仍走 400，合法输入才排队。

### 1.5 N-144-F / N-144-G｜两处"靠没人调用"成立的载体

- **N-144-G**：`repository/sys_task.rs` 的 `pub fn base()` 把 `BaseRepository<SysTask>` 交出去，而后者自带整行 `update(model)` ⇒ "任务状态类写入只剩两条受闸通道"这句话靠的是**没人调用**，谓词形状锁（扫 `update_many(`）抓不到 `.base().update(` 这一支。b144 的取证是 HEAD 全仓 156 处 `.base()` **零处**落在 `SysTaskRepository` 上。本批删掉访问器，并补一条负向锁把这句话从"没人用"变成"结构上不可能"（§3.3 同族的计数式反查）。
- **N-144-F**：`src/api/login.ts` 的 `checkRegisterEnabled()` 是零调用点的向后兼容壳（唯一"引用"是 `register.vue` 里那句说明它**不再被调用**的注释）。按「不留兼容壳 / 确证无用即删」删除，同时把注释改直、把 `docs/testing-guide.md` 那一行改到真实通道（`/captchaImage` 的 `registerEnabled`）。两处都属"改动会触发整轮重跑"的形状，因此刻意攒到本批与真正的改动同批做（b144 登记时写的就是这个理由）。

### 1.6 N-144-H｜新鲜度闸报"陈旧"时说不出"谁在服务 :8080"

b144 §3.9 那次事故：一句注释落盘 ⇒ `build-freshness` 正确地把后续浏览器阶段拦在段首预检上，但文案只有"后端产物陈旧，请重构建"，人无法一眼分清"拦的是我刚写的注释"还是"真有一棵树没编"。本批按当时登记的两案取**第二案**（判据输出改进，不靠人守）：`describeListener({port, exeHint, runImpl})` 由 `netstat -ano` 取监听 PID、再用 `Get-CimInstance` 取该 PID 的 exe 路径，与 `target/debug/stepby-axum.exe` 做**同路径判定**，端口从被测 `baseUrl` 派生（不是硬编码 8080）；归因行有**四种结局各说各话**：同一枚（⇒ 重构建后要重启进程）、另一枚（⇒ 先确认端口服务的是哪棵树，AGENTS ①）、取不到（⇒ 不作为"服务已就绪"的证据）、没探测（⇒ 这道闸没接线）。探针可注入，自检因此不依赖宿主命令；真机正例由一次性探针实测（`_scratch/b145_listener_probe.mjs`，本机 `:8080` 取到 `pid=31460 / sameAsExpected=true`）。

---

## 2. 修复（逐文件）

> 下面两处的文件数与增删行数**一律取提交断面**：后端 = `git show --stat b88dadd`（19 文件 / +1497 / −181），前端 = `git show --stat bc40afe`（13 文件 / +786 / −74，另有补记 `c5086ca` 只改 `RUN-RECIPE.md` 一枚文件 / +10 / −8）。批次中段那两个断面（+1123 与 +741）是"判据族还没补齐、`ipCredentialState` 还没抽出"时的数，抄进来就成了拿旧尺量新树（前言 ⑩）。
>
> ⚠ **`bc40afe` 的树哈希与提交前不等**（㊲ 那一步本轮真的被抓到一次）：提交前 `git write-tree` = `071bf09b…`，提交后 `HEAD^{tree}` = `b3d0b3b4…`，`git diff` 两棵树**只有一个文件、一处差异**——`tests/e2e/RUN-RECIPE.md` 里我新写的那段被 prettier 重排（正文一字未增删，但 ①/② 的悬挂缩进被压平、`` `--log` `` 与中文之间的空格被吃掉）。这一处不影响任何判据的输入（配方正文不在 `build-freshness` 的 `src/**` 采集面里，也不进产物），所以浏览器腿无需重跑；但**形状本身必须补一次提交**而不是"知道就好"，于是有 `c5086ca` 把那段改成两个并列小段（prettier 恒等）并把一句写错的措辞按实改掉。第二枚提交的树哈希**逐字符相等**（`b3b0cf81…` == `b3b0cf81…`）⇒ 钩子在提交时一字未改。

### 2.1 后端（18 改 + 1 新 = 19 文件，+1497 / −181；新件 374 行含 8 条用例）

| 文件 | 改动 |
|---|---|
| `src/common/outbound_error_body.rs` **新** | 错误体读取唯一通道：两哨兵 + 仅 JSON 遮蔽 + 脱敏后截断 + 64 KiB 限长；8 条用例（含真起 TCP 服务器的活体正控、形状锁、11 站点接线反查） |
| `src/common/mod.rs` | 登记新模块 |
| `src/ai/config_service.rs` / `src/ai/provider.rs` / `src/common/upload_scan.rs` / `src/service/im_robot_provider.rs`（2 处）/ `src/service/sms_provider.rs`（3 处）/ `src/storage/s3.rs`（2 处）/ `src/service/ip_location_service.rs`（1 处） | 11 处 `text().await.unwrap_or_default()` 全部改走 `read_error_body(resp, label)`，label 沿用既有指标口径 |
| `src/service/ip_location_service.rs` | `credential_outcome` 三态；`save_config(source, Option<&str>, Option<&str>, bool)`——`None` 不碰该列；`CONFIG_ENC_KEY` 闸收窄到 `storing_credential`；`IpLocationConfig` / `IpLocationStatus` 新增 `config_available` + `*_present` + `*_unreadable`；`get_status` 保留文件事实；maxmind 分支先报 `credentials_unreadable`；5 条用例 |
| `src/handler/ip_location_handler.rs` | `CredentialFacts` / `CredentialGap{NotStored, Unreadable}` / `gap_message` / `maxmind_credential_error` / `credential_write`；写侧不再"空 ⇒ 用解出来的旧值覆盖"；4 条用例（含 `the_two_gaps_render_two_distinct_messages` 这条产出式判据） |
| `src/integration_tests/ip_location.rs` | 新增 `it_ipl_unreadable_credential_survives_unrelated_save`：五件事同判（坏密文可见 / 无关保存照常成功 / 该列一字未改 / 切 maxmind 给"无法解密" / 重填真的覆盖）；两条负路径走 `send_raw`（harness 的 `send_json` 断言 200） |
| `src/handler/upload_chunk_handler.rs` | `multipart_reject_detail` + `multipart_rejected` 唯一出口，三读点 `.map_err(multipart_rejected)?`；3 条用例（路径折叠保留 `os error 28` / 明文原因不误伤 / 接线锁计数 ≥3 且键字面量恰 1） |
| `src/service/sys_http_debug_service.rs` | `pub struct Prepared` + `pub fn precheck`（纯计算）；`execute` 改为消费它，规则只有一份；6 条用例（含 `precheck_normalizes_without_any_io_and_rejects_bad_input_with_400`） |
| `src/handler/sys_http_debug_handler.rs` | `precheck(&dto)?` 排在 `try_enter` 之前；顺序锁 `input_precheck_runs_before_the_gate` 按偏移比三处（校验 / 抢闸 / 真正出网） |
| `src/repository/sys_task.rs` | 删 `pub fn base()`；新增 `sys_task_repository_exposes_no_raw_base_handle`（"递出裸句柄"的签名形态由事实派生 + 采集面自证 + 合成双向） |
| `locales/zh-CN.yml` / `locales/en-US.yml` | 新增 `error.ip_location.credentials_unreadable`（与"请填写凭据"分开的第二条坏法） |
| `docs/testing-guide.md` | 注册开关一行改指真实通道（`/captchaImage.registerEnabled`），删掉对已不存在的 `checkRegisterEnabled()` 的引用 |

### 2.2 前端（7 个 `src/` 改 + 4 个判据/配方改 + 2 新 = 13 文件，+786 / −74；新文件 38 + 46 行）

| 文件 | 改动 |
|---|---|
| `src/utils/ipCredentialState.ts` **新** | 三态优先级 `unknown > unreadable > configured > absent` 的唯一判定；只返回状态，**文案留在模板**（i18n 键锁扫 `t()` 字面量，把文案搬进 util 会让键失去载体） |
| `src/utils/ipCredentialState.test.ts` **新** | 5 例：四态各一 + "present 与 unreadable 同时为真必须是 unreadable"（并成"没填"正是被修掉的那一支） |
| `src/views/monitor/ip-location/index.vue` | `configAvailable` 计算属性（**刻意不对称**：只有后端明说 `false` 才显示"未取到"）；两条新 `el-alert`（`data-test="ip-location-config-unavailable"` / `"ip-location-credential-unreadable"`）；凭据标签按三态给色与名；`hasStoredCredentials` 也认 `*Present`（解不开的凭据同样是"存过"，否则用户看不到"清空"这条出路）；删掉客户端那份 maxmind 前置判断（与后端同一件事的两份实现，㉘） |
| `src/views/monitor/ip-location/ipLocationPage.test.ts` | `el-descriptions-item` 桩补 `:data-label`；夹具带真实 5+4 新字段；+4 例（配置未取到 / 单侧解不开 / 健康对照 / 清空出口）⇒ 本文件 3 → 7 例 |
| `src/api/monitor/ipLocation.ts` | `IpLocationStatus` / `IpLocationConfig` 类型补三态字段 |
| `src/i18n/locales/{zh-CN,en-US}/monitor.ts` | 新增 `stat.configUnavailable`、`stat.credentialUnreadable`、`hint.configUnavailableTip`、`hint.credentialUnreadableTip`、`hint.phAccountIdUnreadable`、`hint.phLicenseKeyUnreadable`；删除 `validate.maxmindCredentialsRequired`（客户端前置判断已撤，该键全仓零引用） |
| `src/api/login.ts` / `src/views/register.vue` | 删零调用点壳 `checkRegisterEnabled()`；注释改直 |
| `tests/e2e/build-freshness.mjs` | `defaultExeFile` / `parseNetstatPids` / `portOf` / `describeListener` / `listenerAttributionLine`；`assertFreshServedApp` 的 `listenerProbe` 可注入；自检 23 → **29 组双向** |
| `tests/e2e/RUN-RECIPE.md` | 新增 §3.133：浏览器轮次在飞时源码树只读 + 归因腿怎么读 |
| `tests/e2e/action-inventory.mjs` / `tests/e2e/deep-e2e.mjs` | 段首预检**凭证行统一带结论**「— 新鲜且与服务一致」（`action-inventory` 原先只打字节、`deep-e2e` 少一个"与"字）；凭证行必须自带结论，否则台账引用时"跑到了预检"与"预检判它新鲜"分不清（前言 ⑧"标签与计数同源"在预检行上的形态）|

### 2.3 根仓

`docs/optimization/file-audit/fa-vue-infra.md`（`api/login.ts` 那一行改到真实通道并写明删除理由）、`docs/optimization/tenant-audit.json` / `tenant-audit-report.md`（`--full` 重跑，采集面 543 → **544** = 新公共件进面，**结论未变 ⇒ 报告只有 `generatedAt` / `scannedFiles` 两行动**）、台账本文件、`current-baselines.json`、`AGENTS.md` / `TESTING.md` 基线行同批更新（§4、§5）。

---

## 3. 判据与盘上变异

### 3.1 出站错误体：形状锁 + 活体正控 + 11 站点接线

`production_code_never_folds_error_body_reads_to_default` 两件事同判：① 生产码采集面内 `.text().await.unwrap_or_default()` / `.unwrap_or(` 必须 **0** 处；② `WIRED` 表逐文件断 `read_error_body(` 命中数（config_service 1 / provider 1 / upload_scan 1 / im_robot 2 / sms 3 / ip_location 1 / s3 2 = **11**）——只判"0 违规"而不判"已知站点仍在"的锁，会在有人整段删除时保持绿（㉔/67(c) 同族）。接线反查用**计数**而非"出现过一次"（66(c)）。

`read_error_body_works_against_a_real_server` 是本批唯一一条活体正控：用例内起一个 `tokio::net::TcpListener` 回 `400 + 带路径与 token 的 JSON`，把**真实 `Response`** 喂进通道——夹具形状 = 生产码真实产出的形状（㉓），否则"resp 已经是内存里的字符串"这种桩证明不了 `read_capped` 与解码那一段。变异 M3（把锁退化成只判 `contains("unwrap_or")`）当场只红这一族。

### 3.2 "解不开"与"没填"必须是两种产出，不是两条注释（M6 自曝）

第一版 `the_two_gaps_...` 扫的是**文本**（要求 `error.ip_location.credentials_unreadable` 这个键在 match 分支里出现）。盘上变异 M6 把 `Unreadable` 分支改成与 `NotStored` 同一个键之后**照常绿**——同一个键名在本文件的 `update_now` 里也在用，needle 永远命中。这是 ㉔/㊴「正向 needle 会被别处的合法字面量洗绿」在本仓的**第四次**复发。

修法是把判据改成判**产出**：抽出 `gap_message(gap)`，两个变体各调一次，断"非空且互不相等"（`assert_ne!`）。改完 M6 立刻红，并同时把集成用例 `it_ipl_unreadable_credential_survives_unrelated_save` 顶出来（它断的是同一条契约的端到端面）。键能否双语解析由既有总锁 `every_i18n_key_literal_resolves_in_all_locales` 负责，本条不重复判，也不因此放松"必须不同"。

### 3.3 唯一出口的接线反查：计数、遮蔽、以及"结构上不可能"

- multipart：`map_err(multipart_rejected)` 命中数必须 **≥ 3**，且键字面量 `error.file.multipart_parse_failed` 在全仓生产码里必须**恰 1 次**（第二条来路＝两份实现的直接信号）。变异 M7 把 `sessionId` 那一处改回 `unwrap_or_default()` ⇒ 锁红并打「实测 2」。
- `SysTaskRepository`：新锁不看"有没有人调用"，看**能不能拿到裸句柄**——采集面由 `pub struct SysTaskRepository` 所在文件派生，判据取"该 impl 内任何 `pub fn` 的返回类型若为 `&BaseRepository<…>` 即违规"，配"删掉判据必须放过合成违规"与"合规的 `find()` 返回类型不误报"双向。这样"下一批有人顺手加一个 `base()`"会当场红，而不是等到出事。

### 3.4 入参校验排在占闸之前：顺序锁 + 两条既有集成用例的并行假失败

`input_precheck_runs_before_the_gate` 比的是三处**偏移**（`precheck(&dto)` < `resource_gate::try_enter(` < `http_debug_service.execute(`），不是"三个调用都在文件里"。变异 M4（把校验挪到闸后，形状完全合法）只红这一条 + 那条从未通过的真缺陷用例（§3.5）；变异 M4b（再把 `execute` 内部的二次校验删掉、让"闸后无校验"成为新形状）额外点名两条集成用例。

### 3.5 判据自曝：一条新写的锁**从未通过过**，因为夹具 host 撞在黑名单上

`precheck_normalizes_without_any_io_and_rejects_bad_input_with_400` 第一版四个坏输入用 `example.test` 作 host，而 `common::ssrf` 的保留域名后缀黑名单里就有 `test`（实测抛文：`合法入参必须过 precheck: ServiceError { code: 400, message: "禁止访问保留域名后缀 example.test" }`，panic 站点是**正控**那一行——"合法入参必须过校验"先过不去）。这条用例是本批新写的，写完没有单独跑过它所在的过滤器；把它跑出来的恰恰是**变异 M4**（那次把整个 `sys_http_debug` 过滤器重跑了一遍），于是一枚"新判据自己坏了"和一枚"新判据抓住了缺陷"同时红在一份日志里。教训不是"变异有用"（那已经写过很多遍），而是**新写的用例必须先单跑一遍再谈变异**：否则第一次红的时候无法分辨红的是产品还是夹具。

改法：夹具 host 全部换成 `api.example.com`（`common::ssrf` 自己那条非拦截正控用的同一 host），并在注释里逐条写明**这一条被拒必须归因于它自己那个维度**（方法 / 协议 / 环回 / 不成形），否则下一条批处理会把"换一个 host"当成修复。同批把这条用例改成断**错误码是 400 而非 429**——那才是本批立案的那件事。

### 3.6 build-freshness 归因腿的第四种结局（FM-B 首跑**照常绿**）

盘上变异 FM-A（`parseNetstatPids` 恒返回 `[]`，即"取不到 PID"被当成"没服务"）⇒ 自检恰红 ㉒e/㉓/㉓b 三条，方向对。FM-B（`listenerAttributionLine(null, …)` 返回空串）⇒ **29 组照常绿**：那一组当时只喂了三个有 pid 的变量，第四支（`info` 为假）从来没有输入——正是 ⑥「反脆弱用例必须配一条真能转红的正控」在归因面上的复发。

修法：把"根本没探测"签成**第四种专属结局**并加两条判定（㉓d 文案必须含"未探测"、㉓e 必须写明问的是哪个端口），组名从"三种结局"改为"四种结局"（标签与判定同一事实源）。复验：FM-B 在**新判定下**红（`SYNTH_FAIL: ㉓d …"" / ㉓e …""`，EXIT=1），还原后 29 组绿（EXIT=0）。

⚠ **上面那句"组名改为四种结局"在本批写下的那一刻并不成立**——收口复跑 `--selftest` 打印出来的仍是"归因三种结局各说各话"：判定与用例（㉓d/㉓e）确实落了盘，改的只有**标签**和 `listenerAttributionLine` 的文档注释，而这两处当时漏改。这是 ⑮「承诺过的东西必须有生效路径」在**台账句子自己**上的形状：一句已经写进台账的"改了"，没有任何载体去读它，于是它可以对代码是假的而台账照常绿。收口时补齐（注释与自检标签都写"四结局（未探测 / 取不到 / 同一枚 / 另一枚）"，RUN-RECIPE §3.133 同批），复跑 `node tests/e2e/build-freshness.mjs --selftest` ⇒ `SYNTH_OK 产物新鲜度 29 组双向`、`EXIT=0`（`/tmp/b145_bf_synth2.log`）。**纪律**：凡是"标签/文案/条数"这类由脚本自打的量，改完必须把脚本再跑一遍并把那一行贴进台账，不能只改判定。

附带一条本次事故自己踩到的输入侧纪律：变异用 `Path.write_text` 落盘，Windows 文本模式把整份文件写成 **CRLF**（975 行全量漂移），`git diff` 立刻变成"整份文件替换"。还原靠"字节级 `replace(b'\r\n', b'\n')` + `prettier --write`"，随后该文件的 `git diff --stat` 回到真实的 **+295 / −7**（提交断面 `bc40afe`；收口前那一读是 +288，两处标签修正之后才是 +295——**同一个文件在一批之内也会被自己改两次，引用条数一律取提交那一次**）。这正是 68(i) 那条"批量改文件必须保持行尾、判据读源码先折叠行尾"的第 N 次复发——这次红在我自己的变异脚本上，`eolcheck` 在收口批次实跑通过（`/tmp/b145_static4.log`，PASS 16 / FAIL 0 / UNRUN 0），证明工作树行尾仍等于 `.gitattributes` 声明（判据有效，只是我给它喂了新形状）。

### 3.7 本批写入/改动的锁清单

| 判据 | 载体 | 条数与形态 |
|---|---|---|
| 出站错误体不得折成默认值 | `common::outbound_error_body::tests::*` | 8 条（含活体 TCP 正控 + 形状锁 + 11 站点计数接线） |
| 凭据三态不得把"解不开"写成"没填" | `service::ip_location_service::tests` 2 + `handler::ip_location_handler::tests` 4 + 集成 1 | 产出式 `assert_ne!`、列不被触碰的库侧实读、`None`/`Some("")` 分流 |
| multipart 三读点唯一出口 | `handler::upload_chunk_handler::tests` 3 | 计数 ≥3 + 键字面量恰 1 + 路径折叠保留 io 原因 + 明文不误伤对照 |
| 入参校验排在占闸之前 | `handler::sys_http_debug_handler::tests` 1 + `service::sys_http_debug_service::tests` 1 | 偏移顺序锁 + 纯函数无 I/O 与 400 归因 |
| 任务仓储不得递出裸句柄 | `repository::sys_task::tests` 1 | 签名形态由事实派生 + 采集面自证 + 双向合成 |
| 监听者归因四态 | `tests/e2e/build-freshness.mjs --selftest` | 23 → **29 组双向**（新增 PID 解析 / 五态 / 四结局 / `portOf` 三形 / 总闸文案带 PID 接线 / 探针抛错照常红） |
| 前端凭据状态优先级 | `src/utils/ipCredentialState.test.ts` 5 + `ipLocationPage.test.ts` +4 | 四态 + 界面出口（含"解不开的凭据也要看得见清空入口"） |

---

## 4. 本轮门禁读数（增量轮）

> 档位＝**增量轮**：只跑本批产生变化的判据 + 影响面 + 收口必跑的静态与数据面；
> 全量浏览器三套件与 84 把电池整跑排在 **b150**。

### 4.1 静态与单测（已定稿）

| 门禁 | 读数 |
|---|---|
| `cargo fmt --all -- --check` | EXIT=0 |
| `cargo clippy -j 4 --all-targets -- -D warnings` | EXIT=0（0 warning） |
| `cargo test -j 4 --lib` | **2014 passed / 0 failed / 1 ignored**（`/tmp/b145_libtest_g.log`，171.06s；同一条线在最终字节之前另跑过一轮同数 182.83s `/tmp/b145_libtest_f.log` ⇒ "两轮同数"是条数的独立证据，不是单源自证）。相对 b144 的 1993 **+21 / 消失 0**（按用例名集合差逐模块对上）：`common::outbound_error_body` 8 / `handler::ip_location_handler` 4 / `handler::upload_chunk_handler` 3 / `service::ip_location_service` 2 / `handler::sys_http_debug_handler` 1 / `service::sys_http_debug_service` 1 / `repository::sys_task` 1 / `integration_tests::ip_location` 1 = **21**；消失 **0**（本批没有把任何既有用例挪走，改名也为 0） |
| `cargo test -p governance` / `-p migration` | **24** / **12**，各 EXIT=0 |
| `RUSTDOCFLAGS="-D warnings" cargo doc` | **首跑 EXIT=101**——两条真实错误都出在本批新写的文档注释上：`sys_http_debug_service.rs:81/85` 的 `[`method`]` / `[`timeout`]` 指向模块私有常量 `ALLOWED_METHODS` / `MAX_TIMEOUT_SECS`（公有文档链私有项，rustdoc 判 unresolved）。按 b70 那条纪律改成代码 Span（不是加 `pub`、也不是把注释删掉）后 **EXIT=0**（`/tmp/b145_doc_g.log`）。这一条同时是 §3.5 那句"新写的东西必须先自己跑一遍"的第二次实证：**文档注释也要跑**，不然它就只在收口时红 |
| `cargo build`（嵌入产物用） | EXIT=0，3m23s。**前置**：`:8080` 正在服务 `target/debug/stepby-axum.exe`（PID 31460）⇒ 文件被占用，构建必然失败；先停旧链（`taskkill //PID 31460 //F` → `PORT_8080_FREE`），构建后重启取 `BACKEND_UP pid=23120` |
| `vue-tsc --noEmit` / `eslint .` / 改动文件 `prettier --check` | EXIT=0 |
| `vitest` 全量 | **236 文件 / 2213 例**，EXIT=0（`/tmp/b145_vitest_final.log`）。相对 b144 的 235/2204 = **+1 文件 / +9 例**，且逐只闭合：新文件 `src/utils/ipCredentialState.test.ts` **5** 例 + `views/monitor/ip-location/ipLocationPage.test.ts` 3 → **7**（+4）⇒ 5 + 4 = **9**，文件 +1 = 新文件恰 1 枚。条数由 runner 给（AGENTS ㉘"用例数只能由 runner 给"），不按 `it(` 静态行数记账 |
| `perf-budget`（**最终字节**：钩子格式化 + 重建嵌入产物之后重读） | **10/10**：首屏 JS **433.4 / 480**KB(gzip)、首屏 CSS **35 / 40**、全部 JS **1891.6 / 1950**、单 chunk 258.4 / 300、全部 CSS 111.7 / 120、单图 126.4 / 140、字体 0 / 100、第三方跨域脚本 0 / 0，**两枚哨兵各 0**（懒加载 chunk 为 `IconsDialog-DVzjjAV0.js` 与 `layout-CkF0DPKf.js`）——`/tmp/b145_perf_final.log`；批次中段那把（`/tmp/b145_perfbudget.log`）全部 JS 1891.4、layout 名为 `layout-DouEd9T6.js`，差 0.2KB 属重构建抖动，两枚哨兵在各自的 chunk 名上都命中 0 |
| 判据自检 | `freshsynth` ⇒ **29 组双向**（b144 断面 23，本批 +6，见 §3.6）；`perfbudgetsynth` / `prodsynth` / `hygsynth` / `ifletsynth` / `hygqualified` / `seedsynth` / `testdatasynth` / `clicksynth` / `endpcovsynth` / `stormsynth` / `tzsynth` / `pgsynth` / `dbsynth` / `consolesynth` / `verdictsynth` / `skiprsynth` / `flagsynth` / `envabortsynth` / `rdsynth` / `dialectsynth` / `cfgstructsynth` / `helmvaluessynth` / `cfgparity` / `cfgparitygate` / `plansynth` / `viewsynth` / `nclaimsynth` / `headingsynth` / `docnumsynth` / `eolsynth` / `dangsynth` / `actsynth` / `perfthrottlesynth` / `backendlogsynth` / `operlogsynth` / `senitsynth` / `iflet` / `rusthyg` / `pcdsynth` 等自检与本体族整批实跑 ⇒ **PASS 40 / FAIL 0 / UNRUN 0**（`/tmp/b145_static2.log`，28s） |
| 静态/文档批次 | `mdtable` `headingsynth` `heading` `recover` `assertscan` `flagdisc` `nclaimsynth` `nclaim` `pcdisc` `eolsynth` `eolcheck` `dangsynth` `dangaudit` `linkaudit` ⇒ **PASS 14 / FAIL 0 / UNRUN 0**（`/tmp/b145_static1.log`，27s）；`action-inventory` / `deep-e2e` 预检行统一之后复跑 `actsynth` `plansynth` `assertscan` ⇒ **PASS 3 / FAIL 0 / UNRUN 0**（`/tmp/b145_static3.log`） |

### 4.2 浏览器面（**权威断面**：四路段首预检同读入口 `index-C1SvYb2X.js` / 162,183 字节 — 新鲜且与服务一致）

| 门禁 | 读数 |
|---|---|
| e2e 主套件（受影响面） | **72 断言 / 72 通过 / ❌0 / 0 SKIP**（权威断面 `_scratch/b145_final/main_subset.log`，08:44:29–08:48:24Z，段首预检读入口 `index-C1SvYb2X.js` / 162,183 字节；逐条 `✅ PASS [功能]` 计数 72 与 0 条 `⏭ SKIP` 行共同构成轮内自洽，汇总行 `总计: 72 通过: 72 失败: 0` 同源）。功能集合按本批改动页选取：F0 注册表自检 1 + **F18**（IP 库页全链，本批改了它的读侧与写侧语义）9 + **F87** 7 + **F90** 6 + **F92** 3 + **F98** 7 + **F99** 5 + **F101** 13 + **F114** 3 + **F134** 6 + **F141**（文件页上传/分片/剪贴板全链，multipart 读点在本批收口）12 = **72**。段末自清理：软删测试数据物理清除 **71** 行（`shared_kv_expired=70` / `data_rule_e2e=1`，逐条非零；比批次内那一把的 70 行多 1，正是它把**中途作废那两把**留下的同类残留一并清掉了——谓词按命名族取，不按"本轮 id"取，所以清得干净）+ 上传残留删除 1 个文件、释放 11.00 MB；点击落地采集通道三面各 +1（locator / page.click / handle.click），`main-clickfails.incremental.json` 失败 0 / 未救回 0 / 形状 0 类。批次中段在上一枚产物 `index-BehKyewg.js` 上另有一把同数（`/tmp/b145_main.log`，07:42:28–07:46:25Z）⇒ 跨产物对照，两把逐数相同 |
| deep 定点模块 | **7 模块 = 342✅ / ❌0 / 3 SKIP**（权威断面 `_scratch/b145_final/deep{1,2,31,80,87,88,95}.log`，08:48:24–08:55:56Z，七段段首预检同读 `index-C1SvYb2X.js`），七份日志各自末尾打工具自打的 `✅ 全部模块通过` 与 `结束：✅ N / ❌ 0`（逐模块：`1`=86 / `2`=55 / `31`=13 / `80`=19 / `87`=95 / `88`=63 / `95`=11；求和 342 + 3 SKIP = 345 判定行，轮内自洽；七个 `=== SEG deepN EXIT=0 ===` 逐条落 `_scratch/b145_final/SEGMENTS.log`）。选取依据＝改动面：M1（系统页与备份）/ M2（监控与健康）/ **M31**（文件与导入导出＝multipart 读点）/ **M80**（消息渠道与发送＝出站错误体）/ **M87**（逐页动作盲区，含 `/tool/http-debug/execute` 入参闸）/ **M88**（写端点补漏）/ **M95**（接口失败不得卸载整页＝本批 400 归因的界面面）。三条 SKIP 逐条对因：M1「任务进度: 进度条」表格无数据行、M31「文件下载」无文件可下载、M80「发送记录: 重试-确认框」对成功态记录不弹确认（符合设计）——均属 b103/b127 起既有数据/前置族，**不是本轮新形状**。失败请求 3 条逐条为设计内负路径（M31 / M80 / M87 各 1）：M31 `POST /system/file/upload` ⇒ 400「无法识别的图片格式（仅支持 jpg/jpeg/png/gif）」、M80 `POST /system/msg/channel/test/777` ⇒ 400「渠道配置无效」、**M87 `POST /tool/http-debug/execute` ⇒ 400「禁止访问保留域名后缀 localhost」**——最后一条正是 §3.4 那次"入参校验排在占闸之前"修复在真机上的可见形态（修复前：闸满时这类根本不会出网的请求会先排在闸后，收到 429「该操作正在进行中」）；被吞掉的异常种类 0；批次中段在上一枚产物上另有同数七把（`/tmp/b145_deep_*.log`）⇒ 两把逐数相同，跨产物互证 |
| a11y（受影响路由） | `/monitor/ip-location` **10 检查 / PASS=10 / FAIL=0**（`_scratch/b145_final/a11y_ipl.log`，08:55:56–08:56:06Z，段首预检同读 `index-C1SvYb2X.js`；逐条 `PASS [` 行 10 == 汇总行 `总计：PASS=10 FAIL=0 RECORDS=10`）。本批在该页新增两条 `el-alert` 失败/未知态出口并改了 `:data-label`，属可访问面变化 ⇒ 按受影响路由复跑而非按"没变"推断；全站 56 路由断面仍属 b140（560/0），排在 b150。批次中段在上一枚产物上另有一把同数（`/tmp/b145_a11y_ipl.log`，07:56:02–07:56:11Z） |
| actgate（action-inventory --gate） | **EXIT=0**（`_scratch/b145_final/actgate.log`，08:56:06–09:01:03Z；段首预检行在 §5 末行"凭证行四处统一"之后，四路同句：「产物预检：…（入口 `/static/js/index-C1SvYb2X.js` / 162183 字节）**— 新鲜且与服务一致**」）。56 页 / **404** 动作 / 覆盖 404（**100.0%**）/ 点击证据 **342**（84.7%）/ backlog **44 → 40** / stateLocked **22 → 22** / 行内动作面 **59/59（100%）** / **56:56 页落定**（最慢 `/monitor/server` 3357ms；通道=请求静默 56、时间兜底 0；数据事件 1074 次、下溢 0 次）。逐页明细与基线 **4 处差异全部是"点击证据 +1"**（`/system/file` 8→9、`/system/notice` 11→12、`/system/role` 14→15、`/system/user` 17→18），动作数与覆盖数逐页不变 ⇒ 与 b142/b144 同形：多出来的是点击落地通道的取证条数，不是页面控件变化。本批把 IP 库页的失败/未知态出口做成两条 `el-alert`（`/monitor/ip-location` 不在动作清单里新增控件——按钮集合未变，由 a11y 那一路判可访问面）。批次中段在上一枚产物上另有一把同数（`/tmp/b145_actgate2.log`；两把之间只有 `/monitor/server` 落定 3380→3357ms 与数据事件 1068→1074 的抖动） |
| backendlog / operlog | **诚实 UNRUN（EXIT=2）**——见 §4.3 |

> **取证顺序（这段留在这里是因为它一度是缺口）**：四路的**段首预检行文案原本分三种**——`main` / `a11y` 打「新鲜且与服务一致」，`deep` 打「新鲜且服务一致」（少一个"与"），`action-inventory` 那一路**只打字节、不带结论**。§5 最后一行把四处统一成同一句之后，四路都在**统一后的脚本**与**重构建后的最终字节**（入口 `index-C1SvYb2X.js`）上各重跑了一把，即上表的权威断面；上一枚产物 `index-BehKyewg.js` 上那四把（`/tmp/b145_main.log`、`/tmp/b145_deep_*.log`、`/tmp/b145_a11y_ipl.log`、`/tmp/b145_actgate2.log`）逐数相同，作为跨产物对照保留。
>
> **重构建到底改了什么**（㉖"换名本身不是'生产码变了'的证据"的第四次用法，这次是反向：证明它**只**换了名）：钩子格式化后重构建嵌入产物，入口 chunk 由 `index-BehKyewg.js` 换成 `index-C1SvYb2X.js`——两侧均 **162,183 字节**，逐字节差异 **106 字节 / 15 个区间**，把每个差异区间回扩到完整 token 后**全部是 `./xxx-<哈希>.js` 形态的引用**（非名字区间 **0** 个）；种子在懒加载的 `about-*.js`：**14 字节 / 8 个区间**，逐条落在同一句 `__BUILD_TIME__` 时刻串里（`07:29:28.788Z` → `08:28:09.871Z`），它换哈希 ⇒ 引用它的每一层跟着换名。整树级对账用 RUN-RECIPE **§3.134** 新立的尺（把 chunk 名与时刻串归一后比内容多重集）：可配对的 js/css **620 / 620 枚，归一化内容漂移 0 组**。⇒ "权威轮测的字节"与"提交的字节"之间没有语义差，㊲ 那一步（重构建 + 重跑浏览器面 + 树哈希对账）照做，但不是因为怀疑产物，而是因为**凭证必须落在最终字节上**；对账尺本身按实立进配方，下次一次命令给结论。
>
> **作废的两把**：为了省一次等待，我在最终字节上同时起了两把浏览器面（一把沿用上一批的功能集合、一把用本批集合），它们**共用同一份追加日志**，`=== SEG … EXIT=` 因此混进两轮正文。处置见 §7 **N-145-H**：两棵树一起 `taskkill /T` 终止、改成每腿独立日志 + 启动前探 chrome 计数，**上表没有任何一格取自那两把**。

### 4.3 数据面（浏览器流量停止后跑；`run-gates.py` 一批 12 把 ⇒ **PASS 12 / FAIL 0 / UNRUN 0**，5s，`/tmp/b145_data4.log`——这是 §4.2 最终字节那把四路**之后**的重跑，与批次中段的 `/tmp/b145_data3.log` 逐数相同）

| 门禁 | 读数 |
|---|---|
| `testdata` | 发现面 **67 张表 / 111 个候选列**（豁免日志面 8 张、无主键 0 张）⇒ **全部判据为 0**（清理盲区 / 软删残留 / 跨表孤儿 / 状态枚举 / 未来时间）；非终态在途按实列出（`sys_notice_read` 6 条，其余 0）；`testdatasynth` **98 条双向** PASS；**"时序前置"闸未拒**——库内最近一条 `sys_oper_log` 写入 `08:55:45.385351100Z`，距读数 8 分钟 ⇒ 浏览器套件确已停笔，这一份快照才是停库后的那一份 |
| `dbstate` | 合计 **CRIT 0** / WARN 0 / INFO 4（表 66；3.0s） |
| `tzaudit` / `pgscan` | 各 PASS（0.1s / 0.3s；`tzsynth` / `pgsynth` 同批绿） |
| `tenant --full --gate` | 全量扫 **544** 文件 / 候选 **8** 条（R6=1、R8=7）/ 基线差集 **0** ⇒ PASS；**结论未变 ⇒ 报告保持原样**（b84 N-32 的落盘形态；两份产物的 diff 只有 `generatedAt` 与 `scannedFiles` 两行）。采集面 543 → **544** = 本批新增的 `src/common/outbound_error_body.rs` 进面——"扫得更多而候选没变"正是这条门禁应有的形状 |
| `endpcov --gate --operlog` | 窗口**取自数据集自证字段 = b140 全量轮**（2026-10-31 07:42:54.998 .. 08:28:55.761Z），写路由 197 条 / 触达写端点类型 106 种 / 未触达 106 条 **全部已签名**（`kind=todo` 欠账 **0**、可退役 0）⇒ 与基线逐条一致（106 → 106，消掉 0 / 新增 0）。⚠ **断面属 b140，不是本批**——增量轮没有全量浏览器断面可给它读，这一条只证"判据与基线仍自洽"，不证"本批改动面被触达"（那由本批 main / deep 的定点覆盖负责，见 §4.2） |
| `storm --gate` | 同 b140 窗口；基线 230 键 → 本轮 **713 键 / 总 105,712 次**，✅ **无出网密度退步**；**已声明轮询 5 条全部命中**（`GET /monitor/server`=0.01/nav / `/health`=0.01 / `/monitor/db-pool`=0.01 / `/monitor/metrics-summary`=0.01 / `/system/task/list`=0.03/nav）⇒ `polling-declarations.json` v2 的 needle 锚点在本批改过 `handler/upload_chunk_handler.rs` 与文件页之后**仍然命中**（"声明未命中 ⇒ 报撤销"那条判据没响，就是它还在生效的证据）；`stormsynth` 20 组双向 PASS |
| `clickfail --gate` | 形状 **4** 类 / 失败 **6** 条（deep 5 行 + main 1 行）/ 未被救回 **1** 条（已登记：`deep\|M81\|取消` 对话框关闭动画）/ 已登记 **1** 类 / **未登记 0** 类 / 全部被救回 3 类；两路断面 main 05:02:52–05:38:12、deep 07:42:54–08:28:55 ⇒ 跨 **3.4h** < `BATCH_SPAN_HOURS=8`；采集通道自证 OK（deep `full=true`、main 行 1）。与 b142 / b144 记的"deep 5 + main 1 = 6 条失败"**逐数相同** ⇒ 三个批次之间没有新形状 |
| `consolexempt --gate` | 表 **11** 条 / 命中条目 **11** 个 / 条目命中合计 **12** 次 / 主通道 **12** / 兜底 **0** ⇒ PASS（零命中条目 0 ⇒ 无退役动作）。⚠ 命中数从 b140 断面的 16 变成本轮的 12 不是退化：`--gate` 读的是**当前** `deep-e2e-reqstats.json` 所指向那一轮的账，b140 之后运行库与数据集被多轮分段覆盖过；判据只判"在册的每条都被命中过、兜底没成主通道" |
| `backendlog --gate` | **诚实 UNRUN（EXIT=2）**——输入 `stepby-axum/logs/app.log.2026-11-01`，窗口 `08:43:00 → 09:03:00Z`（盖住 §4.2 权威断面那四路：main 08:44:29–08:48:24 / deep 08:48:24–08:55:56 / a11y 08:55:56–08:56:06 / actgate 08:56:06–09:01:03，终点早于读数时刻）；与最近一次 deep **全量**轮（b140）自证窗口**不相交** ⇒ 本轮不作数。窗口内 **391** 条（INFO 381 / WARN 9 / ERROR 1；全文件 2660 条、窗口外 2269 条不参与判定）/ 扫描 **10** / 已登记 **10** / **未登记 0** / 非 tracing 行 **0** / 允许表未命中 9（按口径闸**跳过清单**，不作撤销依据）/ 条件型豁免未触发但生产者仍在 10 / **整机停顿 0**；`backendlogsynth` **101 条双向** PASS（`/tmp/b145_backendlog4.log`）。批次中段那把（窗口 `07:41 → 08:10Z`，477 条 / 扫描 11 / 已登记 11 / 未登记 0 / 非 tracing 0 / 未命中 9 / 条件型 7 / 停顿 0，`/tmp/b145_logs2.log`）结论同为"未登记 0 + 不作数"，两把之间只差覆盖的浏览器轮次断面 |
| `operlog --gate` | **诚实 UNRUN（EXIT=2）**——同一窗口口径，读运行库 `stepby-axum/data/stepby.db`：**144** 条操作 / **失败 29** / 已登记 **29** / **未登记 0** / 允许表未命中 59（同上，跳过）/ 条件型未触发 0；`operlogsynth` **48 条双向** PASS（`/tmp/b145_operlog4.log`）。批次中段那把（同窗口形状、覆盖上一枚产物的四路）为 **127** 条操作 / 失败 26 / 已登记 26 / 未登记 0——**两把之间的差（+17 条操作 / +3 条失败）没有逐条归因**：窗口不同、库里写入是连续的，这个差只说明"权威断面那把覆盖的流量更多"，不说明任何一条具体写操作是谁做的；要按条归因得按 `oper_time` + `oper_url` 两把窗口做集合差，本批不做（登记面没有跟着长：未登记仍 0）。 |
| 两把日志判据的 UNRUN 文案 | 打印的是 b134 落地的 `partialRunDetail` 分支（"窗口内只有**分段轮**流量（`deep-e2e-reqstats.incremental.json` 自证：**1 个模块** / 08:55:45 → 08:55:56Z）"）⇒ 通道在位。**"1 个模块"是最后一次 `--module` 调用的自证，不是本轮模块数**（本批 deep 实跑 7 个模块，每模块一次调用，各自覆盖同一份 incremental 文件；最后一个是 M95）——按实记在这里，免得下一个人把 1 读成"本轮只跑了一个模块"（b144 §4.3 同一句，第三次需要它；这一句本身也是一条"提示会被人当行动指令"的形状，长期解法见 N-145 之外另立） |

> 数据面这批的取数时刻在 §4.2 权威断面四路（08:44:29–09:01:03Z）**全部停止之后**、也在 §5 那两处 e2e 脚本改动与标签统一**之后**，因此两把日志判据的输入里同时有本轮全部四路浏览器流量；"未命中 9 / 59"两个数按口径闸进**跳过清单**而不是撤销依据（㊱），这正是它在增量轮应有的形态。`testdata` 的"时序前置"闸（最近一条 `sys_oper_log` 距读数 8 分钟）同时证明确实是停库后取的快照（㉑ 的那条"窗口终点必须早于读数时刻"在数据面上的同一条纪律）。

---

## 5. 影响面同步（改了事实，就必须同批改掉引用它的地方）

| 改了什么事实 | 同批同步的引用面 |
|---|---|
| 11 处错误体读取收进 `common::outbound_error_body` | ① `handler/outbound_metrics_guard.rs` 的构造点登记**不受影响**（本批没动任何 `Client::builder()` / `outbound_client::build*` 站点，10 条登记照旧命中）；② `common::egress_audit` 继续复用中间件的 `sanitize_param` / `sanitize_response_body` / `safe_truncate`，**没有新增第二份脱敏实现**（b138 那条"三份清单收成一条"不被本批拆回去）；③ §3.1 的 `WIRED` 计数表成为新基线——以后新增出站读点必须同时扩这张表，否则"0 违规"会带着"站点被删"一起绿 |
| IP 库写侧改成 `Option<&str>`（不带 = 不动那一列） | ① handler 撤掉"空 ⇒ 用解出来的旧值覆盖"那一支（它正是把坏密文冲掉的那一步）；② 前端不再靠"留空保留原值"的含糊约定，清空只有 `clear_credentials` 一个出口；③ `hint.*` 双语文案按新语义重写（旧话"留空会覆盖密文"与实现相反）；④ **顺带修掉一条与实现相反的老文档**：`stepby-axum/docs/deployment.md §6.3` 写着"覆盖 mmdb 后需重启服务生效"，而 `POST /system/ipLocation/reload` 早就存在且 main F18 每轮在打——改成"点热加载即可，不点才需要重启"，并把三态（未配置 / 已存储但解不开 / 配置未取到）写成运维动作 |
| `IpLocationStatus` / `IpLocationConfig` 新增 9 个线上名 | ① `service::ip_location_service::tests::status_serializes_the_three_new_online_names` 钉住 serde 线上名（防止 camelCase 漂移）；② `src/api/monitor/ipLocation.ts` 类型同步；③ zh/en `monitor.ts` 新增 6 键、删除 1 死键，键集对等由既有 `i18n-keys` 总锁复核 |
| 调试器把纯校验抽成 `precheck` 并排到占闸之前 | ① `execute` 内部改为消费同一个 `Prepared`，规则只有一份；② `common/resource_gate.rs::heavy_entries_are_wired_into_handlers_before_their_work` **照旧绿**（它取的工作锚点是真正出网那一步，`precheck` 不是"工作"——本批 2014 条全过即为实测证据，不是推断）；③ 两条既有集成用例的随机红根因消除 |
| 删 `SysTaskRepository::base()` | b144 N-144-G 收口；同文件补"不得递出裸句柄"的负向锁，把"靠没人调用"换成"结构上不可能"；b144 §5 那行"谓词形状锁抓不到这一支"的已知盲区随之关闭 |
| 删 `checkRegisterEnabled()` | 两处引用它的文档同批改直：`stepby-axum/docs/testing-guide.md` 那一行 + `docs/optimization/file-audit/fa-vue-infra.md` 那一行；`src/views/register.vue` 的注释改成陈述真实通道 |
| `build-freshness` 新增监听者归因腿 | ① 四个浏览器入口（`main` / `deep-e2e` / `a11y-full` / `action-inventory`）的段首预检自动带出 PID 行，无需入口改代码；② `RUN-RECIPE` 新增 §3.133；③ 自检条数由脚本自打（23 → **29**），`current-baselines.json` 的 `gates.freshSynth` 与 AGENTS 基线行同批刷新 |
| 变异脚本把整份 `.mjs` 写成 CRLF（§3.6） | 还原用字节级 `replace(b'\r\n', b'\n')` + `prettier --write`，`git diff --stat` 回到真实断面；收口时按提交对账：`bc40afe` 13 文件 / **+786 / −74**（批次中段记的 +652 与 +741 都不是提交断面，见 §2 开头那条）；`eolsynth` / `eolcheck` 两把（b140 新增）在收口批次复跑，证明工作树行尾仍等于 `.gitattributes` 声明 |
| 段首预检凭证行四处统一成「— 新鲜且与服务一致」 | ① 四个浏览器入口（`main` / `deep-e2e` / `a11y-full` / `action-inventory`）共用 `build-freshness` 的返回文案，本次只动**打印那一句**，不动判定；② 统一之后**四路全部重跑**，而不是只重跑被点名的那一路：`/tmp/b145_actgate2.log`（`ACTGATE2_EXIT=0`）是批次中段那一把，权威断面是 §4.2 表里 08:44–09:01Z 那一轮四路（`_scratch/b145_final/*.log` + `SEGMENTS.log` 逐条 `EXIT=0`），两把逐数相同 ⇒ "统一了文案"这句话有四条真机生效路径，不只是我自己的一段描述（⑮"写了没接线=没写"在输出面上的形态）；③ `assertscan` / `actsynth` / `plansynth` 复跑 PASS 3，收口批次再复跑 `mdtable` / `headingsynth` / `heading` / `recover` / `linkaudit` PASS 5（`/tmp/b145_static5.log`）；④ `RUN-RECIPE` §3.133 写明"预检行自带结论，引用时不必再去分辨" |
| 两处"现行值停在历史断面"（预先存在，按 mandate 一并修） | ① `AGENTS.md`「租户隔离门禁」行首停在 **b132 的 538**，而 b142 / b144 实测均为 543、本轮 544 ⇒ 按实测刷新，并把"漂了 13 批"的经过写进该行（不是悄悄改掉）；② `TESTING.md` 的校验门槛行停在 **b123 的 1870/189**，而真实断面早已是 2204/235 ⇒ 按实测刷新并写明"现行值以 `AGENTS.md` 行 + `current-baselines.json` 两处（由 `docnum` 对账）为准，本行只是引用"。两处共同成因：**`docnum` 的采集面只覆盖它登记的那 12 项**，同一事实的第三处抄本不在锁的面上，抄一次就漂一次。本轮**刻意不扩 `docnum`**——给 TESTING 增设 JSON 键等于在 JSON 里再造第二事实源（同一事实两个字段），正确取向是"要么不抄，抄了就必须锁；两处都锁不住时，让第三处只做引用并写明它不是尺"（㉘ 在数字面的同形） |

---

## 6. 悬挂提交分析（三仓，全程只读）

`python scripts/dangling_audit.py`（`/tmp/b145_dang1.log`，登记前那把判红 ⇒ 按流程逐枚回查再登记）：

| 仓 | 不可达提交 | 定性 |
|---|---|---|
| 根仓 | **0** 枚 | — |
| `stepby-axum` | **0** 枚 | 本批后端提交 `b88dadd` 的 pre-commit 未留下备份（该仓无 lint-staged 钩子） |
| `stepby-vue` | **3** 枚 | 基线内的归档提交 `b4cf85f`（已登记，形状是 `archive:` 提交自身）+ **本批新增 2 枚**（下表） |

新增两枚逐枚回查（两把都用**最便宜也最强**的那把尺——比树不比行，㉙/㊲ 那条"提交前后树哈希一旦相等，备份的内容回查就退化成一次哈希比对"）：

| 备份 | 产生于 | `^{tree}` | 与 HEAD 的差异 | 结论 |
|---|---|---|---|---|
| `d02e273`（`d02e273fab438088f277da1cd7c9a82476642966`） | `bc40afe` 提交时（钩子改写**之前**的暂存断面） | `071bf09b…` = 提交前 `git write-tree` | 与 `bc40afe` 的 `HEAD^{tree}` `b3d0b3b4…` 差**一个文件**：`tests/e2e/RUN-RECIPE.md`（10 增 9 删） | 差异就是 prettier 对我新写那段的排版重排 + 我随后在 `c5086ca` 把同段改成并列两段。去空白后两侧 **235,298 / 235,297 字符**，逐块对齐 16 处**全部是同一句的改写或换行位置**（`_scratch/b145_dang_cmp.json`），没有任何一行内容只存在于备份里 ⇒ **无内容缺失** |
| `be76113`（`be761132ae9807c4fad2cee9e1f7f2e1a9ab4242`） | `c5086ca` 提交时 | `b3b0cf81…` 与提交前 `git write-tree`、提交后 `HEAD^{tree}` **逐字符相同** | `git diff --name-only be76113 HEAD` = **0 文件** | 结构上不可能携带未提交内容（钩子一字未改） |

归档与登记（**没有做任何不可逆清理**，`git gc --prune` 一律禁止，b86 N-5）：

- `git commit-tree b3b0cf81 -p e7fbe473 -p d02e273` ⇒ `be6090e180d6d4fba95b1677865aac226932870b`；
  再以它为父并入 `be76113` ⇒ `fb57552de21f5572bc0f7c15b6be76f2835ae339`；`refs/archive/lint-staged-backups` 前移到后者，两枚归档提交的 tree 均 = `HEAD^{tree}`（`b3b0cf81…`）。
- 证据逐枚写进 `dangling-audit-baseline.json` 的 `dispositions`（83 → **85** 条，键取**完整 40 位 SHA**——短号会被读成"证据为空"，b89 踩过），`--update-baseline` 走登记通道落盘：先打「ℹ 归档事实待登记：stepby-vue 2 枚（首枚 `be761132a`）⇒ 本轮由 archived 段的自动并集写入」，`archived` **82 → 84 枚**（逐枚 `rev-list` 核对，`/tmp/b145_dang_upd.log`）。
- 复跑两把门禁 ⇒ **`dangsynth` / `dangaudit` PASS 2 / FAIL 0 / UNRUN 0**（`/tmp/b145_dang2.log`，13s），三仓"基线之外的新增不可达提交"归 0。
- ⚠ 本节落笔时**根仓尚未提交**，所以那把 `dangaudit` 看到的根仓 0 枚是"提交前"的断面；根仓本批的两笔提交（含 docs 与两枚 gitlink 的收口笔 + 把根仓树哈希入表的补记笔）产生的对象在 §8 的收口复跑里一并核对——根仓无 pre-commit 改写钩子（§8 给了探针读数），实测仍为 0。

---

## 7. 按实登记的待处置项

| 编号 | 事项 | 为什么本批不做 |
|---|---|---|
| **N-145-A** | `read_error_body(resp, label)` 的 `label` 是自由字符串，用于 WARN 归因而**不是** Prometheus 标签（B.4 的 `stepby_outbound_requests_total{component,outcome}` 仍由 `record_outbound` 那侧管）。新增读点时 label 拼错没有任何锁会响——`WIRED` 表按**文件**计数，不看 label 文本 | 收 label 成常量表并让锁逐条断言在册，需要给 11 处各起一个规范名，且与既有 metrics 的 `component` 词表要么并轨要么刻意不同名（并轨会让"日志归因用串"被误当成"指标标签基数"）。这是口径设计，不是缺陷修复，留给独立批次先答"这一族按什么守恒" |
| **N-145-B** | `MAX_BODY_SNIPPET_BYTES = 480` 与 `MAX_BODY_READ_BYTES = 64 KiB` 是本批拍的数，**没有错误体长度分布的实测支撑** | 立案时只量到"必须有上限、必须截断字符安全"。真要调这两个数，先采一轮真实 4xx/5xx 响应体长度分布再动；按 ⑱ 的纪律，拍数不能同时当判据与结论用 |
| **N-145-C** | multipart 现在能区分"传输故障"（磁盘满 / IO）与"用户形状错误"，但**两者仍回 400**。故障类的诚实结局是 503/500 | 改码值要同时动 `error.file.multipart_parse_failed` 的映射、C.8 契约与 F141 ⑦ 的判据形状（它断的是 400 文案）。属跨层影响面，本批先把"原因不丢 + 路径不泄"落地，码值分流按实登记 |
| **N-145-D** | IP 库"配置未取到"（`config_available=false`）目前只在管理端界面可见，**`/health` 不含这一项** | 加探针要走 `health_probes` 分支 + `[health].external_probes` 档 + ⑧ 的部署态开关钳制登记，并触及 `/health` off 档"逐字段等价"的契约锁（b72）。本批的界面与写侧收口已闭合最贵的损失（冲掉密文），健康面另批做 |
| **N-145-E** | 监听者归因腿的探针是 **Windows 专属**（`netstat -ano` + `Get-CimInstance`）。其它平台上探针取不到 ⇒ 走"未探测"专属文案，判据既不误报也不洗白 | 已知局限按实登记（㉔"不可消除的东西至少必须可归因"）。补 `lsof`/`ss` 分支需要一台对应环境的机器才能证伪，无实测不写代码 |
| **N-145-F** | 本批 deep 7 个模块的证据是**每份日志自打的 `✅ 全部模块通过` + `_scratch/b145_final/SEGMENTS.log` 里逐条 `=== SEG deepN EXIT=0 ===`**，但没有 `run-detached` 落的 `.exit` 文件（退出码与正文两条腿里，前者由启动它的那个 shell 记，不是由被跑的那个进程记） | 分段轮用直接 `node` 启动；全量轮（b150）按 RUN-RECIPE 走 `run-detached.mjs` + `.exit` 落盘，两条腿都齐。此处不假装本轮有它。附带一条按实：**SEGMENTS.log 这一通道就是为收 §4.2 那次"两把共用一份追加日志"（N-145-H）而立的最小版**——每腿独立日志 + 单一凭证行清单；完整版（脱离进程树 + PID 探活）仍只在不可分段的长套件上必要 |
| **N-145-G** | 全量档（main 157 功能整跑 / deep 98 模块整跑 / a11y 56 路由 / 84 把电池整跑 / `seed_diff` 本体 / 两把日志判据的全量断面）**排在 b150** | 轮次节奏（2026-10-27 明示）：每十轮一次全量。本轮为增量档，§4 每一格都写了"跑的是哪一档、断面属哪一批" |
| **N-145-H** | 收口期我自己**并行跑了两把浏览器面**，两把共用一份追加日志：`TaskStop` 只杀掉外壳 bash，脚本树（`bash _scratch/b145_final_browser.sh` → 子 bash → node）活着继续跑完剩下的腿，于是同一份日志里混进两轮的 `=== SEG … EXIT=`，且两把共用**同一份捕获数据集**（`main-clickfails.json` / `deep-e2e-reqstats.incremental.json` 各只有一个路径）⇒ 后写的那把把前一把的证据整份洗掉，而两把各自都报绿。处置：两棵树一起 `taskkill /T` 终止，改成"每腿一份独立日志 + 启动前 `tasklist chrome.exe` 计数非 0 即拒绝启动"，并在那把干净轮上重取全部读数 | 这条不是产品缺陷，是**取证通道的使用纪律**，且已有载体：⑫ 那条"`--log` 目标必须不存在"讲的正是同一个事故面，本批是我绕开 `run-detached.mjs` 自写循环才踩到。纪律落在 RUN-RECIPE §3.133 新增第 3 条（两条硬规矩），不留代码钩子——`run-detached.mjs` 若去探"有没有别的轮次在飞"，会把"上一轮 chrome 崩了没退干净"这种合法场景误判成拒绝启动（⑯(c)：前置条件不成立的判据是负资产） |

---

## 8. 收口复跑（提交后对账）

> 这一节存在的原因：㊲ 那条纪律要求"权威轮测的字节"与"最终提交的字节"用一枚树哈希对上，而**根仓的提交动作本身**也是这条链的一环——它改写的不是工作树内容（根仓没有改写钩子），但它**新建对象**。所以本节把两件事分开：① 树哈希相等（证明钩子一字未改）；② 提交后再跑一遍 `dangaudit`（证明这两笔提交没在根仓留下不可达对象）。

**根仓无改写钩子的实测**（不是推断）：

| 探针 | 读数 |
|---|---|
| `git config core.hooksPath`（根仓） | 未设置（退出码 1，无输出） |
| `ls .git/hooks`（根仓） | 只有 `*.sample` 十四枚，全部不可执行态 ⇒ 无 `pre-commit` |
| 对照：`git config core.hooksPath`（`stepby-vue`） | `.husky/_`，其下有 `pre-commit` 与 `commit-msg`，`package.json` 的 `lint-staged` 对 `*.{ts,tsx,vue,js,mjs,cjs}` 跑 `eslint --fix` + `prettier --write` ⇒ **§6 那两枚备份枚的成因在子仓、不在根仓** |

推论：根仓提交的 `git write-tree` 与提交后的 `HEAD^{tree}` **结构上必然相等**（没有东西能在提交途中改写暂存区），但这句话仍然要实测一遍而不是停在推论——⑬ 那条"锁的输入非空且形状对"与"结论对"是两件事，对推论同样成立。

**提交形状**（沿用 b144）：一笔收口提交同时带 docs（`AGENTS.md` `TESTING.md` `current-baselines.json` `dangling-audit-baseline.json` 台账 `fa-vue-infra.md` `tenant-audit.{json,md}`）与两枚 gitlink，随后一笔补记把根仓树哈希入表（本节）。

提交前实测的两枚 gitlink 前移：

| 子仓 | 上一批收口指针（根仓 HEAD 记录） | 本批提交后 |
|---|---|---|
| `stepby-axum` | `93bf70c8853793e880c200cfab3a81cfac4e7fab`（b144） | `b88dadd0e26a25954cf54b383718e4f406b0f1b4`（b145） |
| `stepby-vue` | `6c85e7be0c1a79e2d123bc2a64fc6d402e1ab54d`（b144） | `c5086caf499ff9f49a6cbe93cd13edc88ba7b59a`（b145，含 §5 末行那条补记） |

**根仓提交断面（实测）**：`git write-tree`（提交前）= `4b49f538bf1e2139412b0fe462f6beb6a32fd24c`；提交后 `HEAD^{tree}`（提交 `bbcd007`，10 文件 / +374 / −31，含两枚 gitlink）= `4b49f538bf1e2139412b0fe462f6beb6a32fd24c`；两者**逐字符相同** ⇒ 钩子一字未改，"跑批读的字节"就是"仓库里落的字节"（㊲）。提交后复跑 `python scripts/dangling_audit.py` ⇒ **根仓 0 枚 / `stepby-axum` 0 枚 / `stepby-vue` 1 枚**（那一枚是基线内已登记的归档提交 `b4cf85f`），`✅ 无新增不可达提交`，归档引用逐枚 `rev-list` 覆盖 `archived` 段的 **84** 枚（`/tmp/b145_dang_post.log`）——这一条把 §6 末尾那句"预期仍为 0"从推断换成实测。

**文档定稿后的静态批**（本节把 §6 引用的 `§7` / `§8` 补成真实标题之后重跑，因为"引用一个不存在的节号"正是 `heading` R2 管的那一族，而我这两处引用是我自己在 §4.2 与 §6 里写下的）：

`python scripts/run-gates.py` 取 16 把（`mdtable` `headingsynth` `heading` `docnumsynth` `docnum` `recover` `assertscan` `flagdisc` `nclaimsynth` `nclaim` `pcdisc` `eolsynth` `eolcheck` `dangsynth` `dangaudit` `linkaudit`）⇒ **PASS 16 / FAIL 0 / UNRUN 0**。两把都要记，因为它们证的是两个断面：`/tmp/b145_docs_final.log`（22s）跑在"§7/§8 标题补上、但根仓树哈希尚未填"的那一份字节上；`/tmp/b145_docs_final5.log` 跑在**本节全部文字定稿之后、提交之前**的那一份字节上（顺序就按这个来：先把文字写完，再跑批，再提交 ⇒ 最后这一把覆盖的就是提交的那一份字节，这也是根仓无改写钩子才能这样断言的原因）。只留后一把会把前一次运行抹掉，只留前一把则等于"文档改完之后没再跑"——这条纪律对文档同样适用（⑩"基线必须与产生它的那一轮同批"的文档面）。其中 `docnum` 一项同时核对 `AGENTS.md` 行首与 `current-baselines.json`（§5 那两处"现行值停在历史断面"改完之后必须重跑它，否则改的就是抄本而不是尺）；`dangsynth` / `dangaudit` 两把在本节落笔前各跑一次，读数是 §6 末尾那两行的断面。

