# v0.3.0 发布台账（2026-10-21）

> 本篇记的是**发布过程本身**暴露出来的东西：产物契约、CI 事实、本机打包路径上的十处缺陷与
> 它们的取证方式。功能变更清单在 `CHANGELOG.md` 的 `[0.3.0]` 章节，不在这里重复。
> 流程规范见 `docs/RELEASE-PACKAGING.md`，可复用脚本是 `scripts/package-release.ps1`。

## 1. 发布落点（逐条可对账）

| 项 | 值 | 取证方式 |
|---|---|---|
| stepby-axum `v0.3.0` | `229fe1a` | `git rev-parse v0.3.0`；父链 `229fe1a → 61afbf5 → 9bec3b1 → 89f7a6c` |
| stepby-vue `v0.3.0` | `6a27de8` | 同上，父链 `6a27de8 → 466a253` |
| 版本一致性闸 | 四处全为 `0.3.0` | `package-release.ps1` 的 §版本一致性闸（Cargo / migration / package.json / Chart appVersion） |
| 三远程标签 | github / gitee / labs 六次推送后逐仓 `ls-remote --tags` 同为上表哈希 | 逐 remote 对账，不是"推了就行" |

标签内容 = **发布相关内容**，不含在飞批次：`89f7a6c` 是版本号 + CHANGELOG + README，
`9bec3b1`/`61afbf5`/`229fe1a` 是发布流水线与产物级缺陷修复（§4）。
批八十/批八十一的业务改动留在各仓 `main`，**没有**进 v0.3.0——这是发布前用户明确定的口径
（"从干净 HEAD 发 v0.3.0，b80 留在工作区"）。

### 1.1 为什么标签被"前移"了两次

工作流文件按**标签自己的版本**执行，`main` 上的修复对本次发布不生效。`c1890af`
（`ref: main` → `ref: ${{ github.ref_name }}`）落在 `main` 且在标签之后，若不动标签，
CI 会用旧工作流构建出"后端=标签、内嵌前端=main"的错配产物。因此把它单独摘到标签分支，
而不是把标签推到 `main` 上（那会顺带把 b80/b81 塞进发布内容）。

同理，`9bec3b1` 之后发现产物级缺陷 P-A（§4.1），修复必须进标签才能出现在资产里；
`CHANGELOG` 条目也必须在标签树上（Release 正文取 `body_path: CHANGELOG.md`）。
两次移动标签都发生在**任何远程之前**（`ls-remote` 先证实三个远程都没有该标签），
所以不存在"重写已发布历史"。

## 2. "Actions 额度用完了"这个前提要先证再信

发布前用户提出的前提是 GitHub Actions 免费额度已耗尽、需要本机打包上传。机械核对的结果：

- 两个仓都是 **public**（`gh api repos/… --jq .private` ⇒ `false`）⇒ 用免费 runner，
  不吃私有分钟数额度。
- 近期 run 全部在跑：`stepby-axum` CI run `395287573080`（dependabot PR，15m14s，success，
  2026-10-20T19:55Z）、`stepby-vue` 多条 CI/Security Scan success。
- 标签推上去之后两条 Release 流水线**真的被触发并执行**（见 §3）。

结论：CI 可用，因此 **CI 产物为 canonical**，本机打包降级为"已验证的备份路径"。
这条判断改变的是"谁当准"，不是工作量——本机路径照样全流程跑通并被 CI 反向对账，
这样下次 CI 真不可用时不是临场摸索（`docs/RELEASE-PACKAGING.md §2.1`）。

## 3. 产物事实

### 3.1 CI（canonical）

| 仓 | run | 结果 |
|---|---|---|
| stepby-vue | `39528734728` | success，1m11s；资产 `stepby-frontend-v0.3.0.tar.gz`（8,538,559 B，sha256 `0076274075c5ab432d4539999d2768ef9f29f60c2a0615bccfe86fc53a6fb933`）+ `checksums.txt`（人工补挂，见 §4.10） |
| stepby-axum | `39528764207` | **success，39m05s**（`01:41:18Z → 02:20:23Z`）；backend×3 + `docker-images`（no push）+ smoke 五个 job 全绿；资产 4 个，见下表 |

`docs/RELEASE-PACKAGING.md §4.6` 的资产契约（axum 4 = 三包 + checksums、vue 2 = 一包 + checksums）
两侧都满足，且校验链在**本机重新跑了一遍**（不是只看 CI 日志）：

| Release 资产 | 大小 | sha256 | 判据 |
|---|---|---|---|
| `stepby-backend-windows-x86_64-v0.3.0.tar.gz` | 37,280,876 B | `73bde5e232e169ea5512bdf4b2e4b9e1a13fedb457c1d2165c753e895bd40585` | `sha256sum -c` OK |
| `stepby-backend-linux-x86_64-v0.3.0.tar.gz` | 35,374,783 B | `fdd5f208501dbb526ce2957bb0060c09e3b382c7909fc1bfa4c7f40c7b86b13c` | `sha256sum -c` OK |
| `stepby-backend-linux-aarch64-v0.3.0.tar.gz` | 33,887,367 B | `3e34c41b20a63c424a340cd6b541056ee3397de7795a247e86a79cafcb77cb03` | `sha256sum -c` OK |
| `stepby-backend-*-checksums.txt` → Release 上名为 `checksums.txt` | 327 B | — | 三行逐条对上 API 的 `asset.digest` |
| `stepby-frontend-v0.3.0.tar.gz` | 8,538,559 B | `0076274075c5ab432d4539999d2768ef9f29f60c2a0615bccfe86fc53a6fb933` | `sha256sum -c` OK |
| `checksums.txt`（vue） | 96 B | — | 同上（人工补挂的那份，§4.10） |

三个后端包内 `bin/stepby-axum(.exe)` 与 `bin/migration(.exe)` 均为 `-rwxr-xr-x`、`README.md` 在册；
Release 正文取的是标签树上的 `CHANGELOG.md`（`body_path`），首行即 `## [0.3.0] - 2026-10-20`。

CI 的字节与本机（§3.2）**不同**且这是预期的：CI 用 `cargo build --release --workspace`
在 ubuntu runner 上编、内嵌前端取自 stepby-vue 同名标签的 Release 资产，本机用容器交叉工具链 +
本机 `frontend-dist`。两边各自自洽，Release 上挂的是 CI 那份；本机 `release-assets/v0.3.0/`
只作备份，**不覆盖**上去（同名不同字节同时挂着比缺一组更糟，同 §3.1 前端的处置）。

**CI 的前端包与本机的前端包不是同一份字节**，且这个差异是**预期的**，逐条对过：

- 文件集合：CI 31 条 vs 本机 30 条，唯一差异 `dist/perf-budget-report.json`
  ——CI 的 "Performance budget gate" 步骤把报告写进了 `dist/`，本机走 `build-all.ps1` 不产它。
- 产物哈希名不同（`index-H9c_EM94.js` vs `index-Ba4MXyEt.js`、CSS 同理）：CI 用
  `node-version: '22'`，本机 `node v24.20.0`，同锁同 vite 8.1.5，但 rolldown 输出受
  node 版本影响。**两份都自洽**（各自的 `index.html` 引用各自的 chunk），语义等价。
- 构建模式一致：CI `npm run build:prod`，本机 `build:prod`（`VITE_APP_BASE_API=/prod-api` 反代档）。

因此 v0.3.0 的前端资产以 CI 那份为准，本机那份只作等价备份，**不覆盖**上去
（两组同名但内容不同的二进制同时挂着，比缺一组更糟）。

### 3.2 本机（备份路径，已跑通并自我验证）

`scripts/package-release.ps1 -Tag v0.3.0 -Jobs 4 -SkipFrontend -AptMirror mirrors.aliyun.com
-CratesMirror https://rsproxy.cn/crates.io-index -OutDir release-assets/v0.3.0 -Smoke`

| 资产 | 大小 | sha256 |
|---|---|---|
| `stepby-backend-windows-x86_64-v0.3.0.tar.gz` | 37,282,021 B | `59031ccf2c3678910de274781fa5bdf4e3d39304202718d74b93854aeb7dde49` |
| `stepby-backend-linux-x86_64-v0.3.0.tar.gz` | 35,572,174 B | `e863b519707ccc271ed023354883d042d6ea5f06913aab68236aa328d9b2c27a` |
| `stepby-backend-linux-aarch64-v0.3.0.tar.gz` | 34,135,810 B | `83ea4da68cefa90a27158cbb0cab664accd37bcebd29e4e3d519d9f578fd0145` |
| `stepby-frontend-v0.3.0.tar.gz` | 8,539,211 B | `3e3bff492da310845d63aacfa95311e19126c51e18c5f3ef726cc287badba07a` |

大小与 sha256 均在收口时对 `release-assets/v0.3.0/` 现打（`ls -l` + `cat checksums-*.txt`），
不是从脚本的 MB 摘要里回推——摘要按 MiB 取一位小数，32.6 MB 既可能是 34,135,810 也可能是邻值。

编译耗时（本机，`-j 4`）：Windows 29m50s；容器内交叉 x86_64 22m18s、aarch64 26m17s
（named volume 里依赖已缓存，付的是 root crate + fat LTO 的链接成本）。

冒烟三条路径全绿（判据见 `docs/RELEASE-PACKAGING.md §4.6`）：

- Windows：端口从 `18080..18099` 里挑空闲的（不钉 :8080），监听 PID == 本次启动 PID，
  `/health` `status=UP version=0.3.0 db=UP redis=UP`，`GET /` 200 text/html，`/captchaImage` `captchaEnabled=true`。
- x86_64 容器：同四条。
- **aarch64 容器（`debian:bookworm-slim`，无 `ca-certificates`）**：同四条，
  且必须出现"已回落到内嵌根证书出站"那条 WARN（§4.1）。

归档内容位也逐条核过：三个后端包内 `bin/migration`、`bin/stepby-axum` 均 `-rwxr-xr-x`，
Windows 包内 `*.exe` 保留可执行位。

### 3.3 产物来源树的证明（不是"大概是这份"）

`target/release/migration.exe` 与主仓共用一个 `CARGO_TARGET_DIR`，所以"它是标签树编的还是
main 树编的"不能靠 mtime 猜。判据取**内容**：main 相对标签多出
`m20261021_000001_notice_read_user_index` 这条迁移，其二进制内字符串
`m20261021_000001_notice_read_user_index` 与 `idx_sys_notice_read_user_tenant_notice`
在 `migration.exe` 里命中 **0 次**，而同代际的其它迁移名命中 8 次 ⇒ 资产来自标签树。

同类"先证明测的是谁"的判断也用在 `stepby-axum.exe` 上：它由 `.release-build` 工作树
（HEAD 即标签）编出，构建日志里的 `Compiling stepby-axum v0.3.0 (D:\…\.release-build\stepby-axum)`
就是落点证据。

## 4. 本批发现并修的缺陷（全部有实测取证，非推断）

### 4.1 P-A｜CA-less 宿主上发布产物**启动即 panic**（产物级，已修）

现象（arm64 容器冒烟日志原样）：

```
2026-10-20T23:31:05.019710Z ERROR panic: src/main.rs:140: panic occurred
  location=src/service/sys_oauth_service.rs:385:18
  payload=oauth 出站 http client 构建失败（不可恢复的编程错误）:
  reqwest::Error { kind: Builder, source: General("No CA certificates were loaded from the system") }
```

环境事实：`docker run --platform linux/arm64 debian:bookworm-slim`
里 `ls /etc/ssl/certs | wc -l` = 1（目录不存在）、`dpkg -l ca-certificates` 为 `un`（未安装）。

根因链：`SysOauthService::new`（以及形状锁上线后照出的第二处 `SysWebHookService::new`，
`state.rs:383`）挂在 **AppState 构造**＝启动路径，而出站 `reqwest::Client` 用
`.expect("不可恢复的编程错误")` 构建。rustls 的 platform-verifier 取不到系统根证书时
`build()` 返回 Err——这不是编程错误，是宿主事实。于是一份宣称"零配置单文件、双击即跑"的产物
在这类宿主上整个起不来（Windows 与 x86_64 冒烟都看不见：那两台都有信任库）。

修法与口径：

1. 构造收进 `common/outbound_client.rs` 单一事实源：主路径系统信任库 → 失败回落到
   **内嵌 Mozilla 根证书**（`webpki-roots` + 显式 `aws-lc-rs` provider，经
   `tls_backend_preconfigured`）→ 仍失败才返回 Err。**能力不砍**：出站在任何宿主都可用，
   校验强度不降；回落一律 WARN 留痕（内嵌集合随版本发布，系统侧轮换/撤销不自动生效）。
2. 8 处构造点（oauth 1、webhook 1、sms 3、im_robot 2、http_debug 1）改为 `Option<Client>`，
   取不到客户端按**各自既有终态**降级：webhook 仍写审计行并记 `rejected`（未发起出站不混进
   `error`），oauth 回 500 + `error.oauth.tls_unavailable`（zh/en 双语新增），调试器回
   `transport_error`。刻意不在插入审计行之后提前 `return`——那会把日志行永久留在
   `status="0"`（进行中），属数据面卡死态。
3. 形状锁 `production_code_has_no_panic_on_client_construction`（全仓生产码 + 体量下限）。
   **第一版是虚锁**：判据只匹配 `Client::builder().build().expect(` 紧凑形态，
   合成违规跑出 0 命中，而真实现场全都夹着 `.connect_timeout().timeout()` 中间链。
   改成"沿链走到 `.build()` 再判尾巴"，并配两条正控（带中间链 / 紧凑）+ 一条合规反例。
4. 冒烟侧把"这个镜像没有信任库"变成判据（`-ExpectRoots bundled`）：
   只断"起得来"无法区分"有系统根证书走了主路径"与"没有而走了回落"这两种相反状态。

验证：`cargo test -j 4 --lib` **1580 passed / 0 failed**（+10 全在本模块），
`cargo clippy --all-targets -- -D warnings`、`cargo fmt --check` 全清；
`outbound_metrics_guard` 登记表按实测重对账（8 个构造点并成 2 条）后全绿。

### 4.2 P-B｜`checksums.txt` 是 CRLF，用户侧 `sha256sum -c` 必然失败（脚本级，已修）

收口验收阶段实跑 `sha256sum -c` 才照出来：`Set-Content -Encoding ASCII`（PS 5.1）写 CRLF，
而 sha256sum 把行尾 `\r` 算进**文件名** ⇒ `…tar.gz': No such file or directory`。
哈希值、两个空格、基名全对，只有行尾不对——"校验和看起来正常却校验不了"最难发现的那一类。
改为 .NET `WriteAllText` 写 LF + 落盘后判"字节里不得含 CR" + **本机有 sha256sum 就真跑一遍
`-c` 自我验证**（把"格式对"升级成"验得过"）。

### 4.3 P-C｜归档操作数写成绝对路径被 GNU tar 当远程主机（脚本级，已修）

`tar -czf D:\…\x.tar.gz` ⇒ `tar (child): Cannot connect to D: resolve failed` 退出 2
（round 5：两个 Linux 交叉编译都已 Finished，就卡在这行）。GNU tar 的 `--force-local` 能治，
但 `C:\Windows\System32\tar.exe`（bsdtar 3.8.9）**没有这个选项**，换 PATH 顺序就当场失败。
统一走 `Invoke-Tar`：归档只传基名 + cwd 切到资产目录，目录参数一律正斜杠
（反斜杠绝对路径在 GNU 解包时会把 `\release` 的 `\r` 当转义吞成 CR，实测 6 格矩阵）。

### 4.4 P-D｜取产物时 `cp -a` 少一层目录（脚本级，已修）

`cp -a /tgt/<triple>/release /out/<triple>` 在目标不存在时语义是"把源目录改名成目标"，
于是几百 MB 的 `build/`+`deps/` 被倒进 Windows bind mount，且下一步按预期路径找不到二进制。
改成只复制两个二进制到 `/out/<triple>/bin`，并把**取回与编译解耦**成同级分支，
`-SkipBuild` 可单独重跑取回+打包+校验+冒烟。

### 4.5 P-E｜发布资产缺 `migration.exe`（脚本级，已修）

`build-all.ps1` 走 `cargo build --release`（只建 root package），`migration` 作为 workspace
成员只被编成依赖 lib ⇒ `target/release` 里没有 `migration.exe`，而 CI 是 `--workspace`、
包契约含两个 bin。不加这一步，要等整个构建跑完才在打包阶段 FATAL。现补一次
`cargo build --release --workspace -j $Jobs`（依赖已缓存，只付链接成本）。

### 4.6 P-F｜冒烟钉死 :8080（判据与环境耦合，已修）

本机长期跑着 :8080 的后端（e2e 的前提，实测占用者是 `target\debug\stepby-axum.exe`，
另一棵树编出来的产物）。原判据是"8080 被占就 FATAL"——那会让冒烟在别人的会话在跑时直接不可用。
改为从 `18080..18099` 挑空闲端口经 `SERVER_PORT` 交给被测进程，保留"监听 PID == 本次进程"，
并在 `finally` 里 `Remove-Item Env:SERVER_PORT`（置空串会让纯 env 构造路径解析失败，泄漏给后续冒烟）。

### 4.7 P-G｜`/health` 判据读错嵌套层（脚本级，已修）

`Invoke-RestMethod` 后取 `$h.version` 拿到空串：响应是 `AjaxResult<HealthStatus>` ⇒
`status/version/db` 在 `data` 之下。round 7 表现为"服务起来了、监听者也对，却判版本不符"。
同一段里 `/captchaImage` 的 `CaptchaResult` 字段**刻意在顶层**（对齐前端
`CaptchaInfoResult extends AjaxResult`），所以那一处不嵌套——两个端点同仓不同形状，
判据必须分别按各自的序列化结果写。

### 4.8 P-H｜`gh release upload` 没有改名能力（脚本级，已修）

`checksums-backend.txt` 直传会让 README 承诺的 `sha256sum -c checksums.txt` 无从执行。
改为按仓建 `upload-backend/`、`upload-frontend/` 暂存目录（资产 + 改名副本）再整目录上传，
上传前把清单与目录内容**双向对账**（漏签的包、指向不存在文件的行都 FATAL）。

### 4.9 P-I｜汇总"资产：14 个包"（判据本身错，已修）

两个来源叠在一起：① `Invoke-Native` 里 `& docker …` 的 stdout 并进函数返回值，
`$made += New-BackendPackage …` 于是收到"包路径 + 十几行输出"；② `Write-ContainerScript`
`return $path` 被当语句调用，返回值同样漏进清单。修法是 stdout 走 `Write-Host`、
函数返回值要么显式消费要么就地播报，并把汇总数改成**由目录内容导出 + 与构建返回值对账**
——这条对账上线当轮就拦下了一次不一致（round 10：6 vs 4）。

### 4.10 P-J｜vue 的 release 资产缺 `checksums.txt`（契约与流水线不一致，已修+补挂）

`stepby-vue/README.md` 承诺了 `checksums.txt`，而 workflow 只传 tar.gz。
v0.3.0 先按 CI 那份资产的**实际 digest** 人工补挂 `checksums.txt`（96 B），
再修工作流：`sha256sum stepby-frontend-*.tar.gz > checksums.txt`（算在归档本身，与
stepby-axum 同口径）并纳入 `upload-artifact` / `files`。

### 4.11 P-K｜PS 5.1 变量名大小写不敏感撞脚本参数（脚本级，已修）

局部变量 `$smoke` 与参数 `[switch]$Smoke` 是**同一个变量**，给它赋字符串当场抛
「无法将 System.String 转换为 SwitchParameter」；`Parser::ParseFile` 不报，
只有真传 `-Smoke` 才现形（round 6：四个包与 checksums 全部产出后死在这行）。
改名 `$smokeDir`，并把"新增局部变量先对照脚本参数名"写进 `docs/RELEASE-PACKAGING.md §6`。

### 4.12 其余（工具与文档层）

- builder 镜像的 `RUN` 用 `set -euo pipefail` 在 dash 下报 `Illegal option`（BuildKit 用
  `/bin/sh`），改 `set -eu`；容器脚本自己 `bash` 起才用 `pipefail`。
- `docker image inspect` 判镜像存在时 stderr 升格成 `NativeCommandError` 打断脚本
  （round 1 在 Windows 产物编完 17m27s 后整场退出）⇒ 改 `docker images -q --filter`。
- `rust-toolchain.toml` 的 `channel = "stable"` 让镜像里已装的 1.96.1 不生效，rustup 每次
  联网拉最新 stable，容器内 DNS 不可用时直接红 ⇒ `rustup override set` +
  `export RUSTUP_TOOLCHAIN`（`--network none` 双向取证）。
- `graphify update .` 报 3 个 vue 测试文件"有语法错误、只部分提取"（`Breadcrumb/index.test.ts`、
  `HeaderSearch/index.test.ts`、`utils/phone.error.test.ts`）。现跑 `npx vitest run <这 3 个文件>`
  ⇒ **3 文件 / 25 例全绿**：语法合法，是 tree-sitter 的 TS 文法吃不下
  `importOriginal<typeof import('libphonenumber-js')>()` 这种"泛型实参里套 `import()` 类型查询"。
  属**工具观察非缺陷**——为哄解析器去改写能跑的测试代码是降级，不动。
  同批另两类告警同样不处置：18 个 `*.json` 基线文件产出 0 节点（本就是数据不是码）、
  `tree_sitter_sql` 未装导致 2 个 `.sql` 未提取（装不装都不影响发布产物）。

## 5. 教训（可以复用的那几条）

1. **"备份路径"必须真跑通，否则它只是安慰剂**：本机打包从 round 1 到 round 11 才全绿，
   11 轮里 8 个是脚本自身的缺陷。若只写文档不跑，下次 CI 真不可用时会在发布现场踩完这些坑。
2. **判据本身要被验**：形状锁的第一版对真实现场 0 命中（§4.1.3）、汇总数与目录不符（§4.9）、
   校验和格式对但验不过（§4.2）——三处都是"绿"的错。正控/反例/真跑一遍 `-c`，
   比再多的口头纪律有用。
3. **同一句结论不能同时被两种相反状态满足**：aarch64 冒烟"起得来"曾经同时容纳
   "有信任库走主路径"与"没有而走回落"；加上 WARN 断言后才只对应后者。
4. **共用的 target 目录要按内容证明来源**（§3.3），mtime 与"我记得没编过"都不算证据。
5. **额度、可用性这类前提先机械核对**（§2），它会改变"谁是 canonical、谁是备份"的决定。

## 6. 遗留清单

- [ ] `main` 未推送：`stepby-axum main`（`c9bd4f7`，含 b80/b81 + 本批修复与 CHANGELOG）与
      `stepby-vue main`（另有在飞的 e2e 改动）按各自纪律（两套件全绿）由批次收口时再推。
      **本轮只推标签**，这是发布内容与在飞工作分离的必然结果。
- [ ] `AGENTS.md` 全局铁律一节仍写 `SENSITIVE_LIMIT_TIERS`「19 条」，HEAD 实测是 **56** 条
      （55 个多行元组 + 1 个单行）；`deploy/README.md` 与限流台账处已按 56 记账。
      属文档订正项，因 b80/b81 会话正在同文件上作业，本批**只报告不动手**。
- [ ] `.release-build/`（两个构建工作树 + 11 份日志，实测 899 MB）与 `_release_run.ps1` 是本轮脚手架，
      已在 `.gitignore` 内；`release-assets/v0.3.0/` 保留作本机备份产物。
      Docker 侧两个命名卷 `stepby-release-target` / `stepby-cargo-registry` **刻意保留**——
      下次发布付的是链接成本而非依赖重编（§3.2 的两个 20+ 分钟即这个热缓存下的实测值）。
      要清：`git -C stepby-axum worktree remove .release-build/stepby-axum`（vue 同理）后 `rm -rf .release-build`。
- [x] **悬挂提交审计**（收口时逐条查，不是"应该没有"）：根仓 `git fsck --dangling` **0** 条、
      `stepby-axum` **0** 条；`stepby-vue` 有 **8** 条，全部形如 `WIP on main: <sha>` = 
      `git stash pop` 之后失去引用的 stash 快照对象（`git stash list` 为空 ⇒ 没有任何 ref 指着它们）。
      逐条取"该 stash 相对其基线改了哪些文件"再回查落点：唯一一条单文件的（`1e15bdc`，改
      `tests/e2e/RUN-RECIPE.md`）新增的 §3.60.8 两支 EP 定位坑**已在 HEAD**（`git show HEAD:… | grep -n '### 3.60'`
      打到 2638 行同标题），它 vs HEAD 的 +98 行差是**之后**的批次又追加了 3.60.9+；另两条 2026-10-21 的
      b81/b82 快照里 5 个文件有 3 个与当前工作树逐字节相同、2 个是工作树随后又改过
      ⇒ **没有一处内容只活在悬挂对象里**。
      处置：**不 apply、不 merge**——这些 stash 的宿主工作树正被在飞批次 dirty 使用（`tests/e2e/*` 六个
      未提交改动 + 三个未跟踪新文件），把陈旧快照盖回别人的在飞改动属于破坏性动作，且收益为零。
      它们会随 `git gc` 的过期窗口自行回收。
      顺带一条结构事实：`v0.3.0` 的标签链与 `main` 是**两条链**（`git cherry` 判 3 支 tag-only），
      但 `git diff v0.3.0 main -- .github/workflows/release.yml` 为空 ⇒ 发布修复在两侧**内容一致**，
      差异全是 b80/b81 的业务改动（`Dockerfile`、`cron_compat`、公告/租户导航等 23 个文件），
      这正是"从干净 HEAD 发、批次留在工作区"想要的形状，不需要合并处理。
- [x] axum CI run `39528764207` 收口验收**已完成**：success（39m05s），4 个资产（三包 + checksums），
      三包 + 前端包逐个 `sha256sum -c` 通过，`asset.digest` 与 `checksums.txt` 逐行对上（§3.1）。
      因此**没有走本机 `-Upload` 路径**——它跑通了但只在本地留档，这正是"备份路径"该有的状态。
