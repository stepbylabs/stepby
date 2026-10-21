# Stepby 发布产物打包与投放

> 适用范围：`stepby-axum` / `stepby-vue` 两个公开子仓的版本发布。
> 根仓（本仓）不公开推送，只保存跨仓工具与台账。

## 1. 资产契约

用户按名字下载、按 `checksums.txt` 校验，所以**文件名与归档内部结构是对外契约**，改动必须同步
两个子仓的 `release.yml`、两个子仓 README 的「预编译产物」表与本文件。

| 资产 | 挂在 | 归档内容 |
|---|---|---|
| `stepby-backend-windows-x86_64-v<tag>.tar.gz` | stepby-axum | `bin/stepby-axum.exe`、`bin/migration.exe`、`README.md` |
| `stepby-backend-linux-x86_64-v<tag>.tar.gz` | stepby-axum | `bin/stepby-axum`、`bin/migration`、`README.md`（0755） |
| `stepby-backend-linux-aarch64-v<tag>.tar.gz` | stepby-axum | 同上（ARM64） |
| `checksums-backend.txt` → 上传时命名 `checksums.txt` | stepby-axum | 上述三个包的 sha256（`sha256sum -c` 兼容格式） |
| `stepby-frontend-v<tag>.tar.gz` | stepby-vue | `dist/`（`build:prod` 反代档，`VITE_APP_BASE_API=/prod-api`） |
| `checksums-frontend.txt` → 上传时命名 `checksums.txt` | stepby-vue | 前端包的 sha256 |

后端包是**零配置单文件形态**：前端资源经 rust-embed 编进二进制，解压后直接运行 `bin/stepby-axum`
即得完整系统（自动建 SQLite 库与 `data/secret.key`，默认 `admin/admin123` 首登强制改密）。

## 2. 两条构建路径

| 路径 | 何时用 | 入口 |
|---|---|---|
| A. GitHub Actions | **默认先试这条** | 推送 `v*` 标签 → `.github/workflows/release.yml` 构建并自动创建 Release |
| B. 本机构建 | A 不可用（额度/runner/自托管），或发布前需要本机验货 | `scripts/package-release.ps1` 产出同一资产集，再 `gh release upload` |

两条路径产出的资产集**逐字段一致**（第 1 节表）。B 路径不会替你创建 Release，见 §4.5。

### 2.1 "Actions 额度用完了"这个判断要先证再信

v0.3.0 那一轮是本机打包的，事后机械核查发现前提并不成立：

- 两个子仓都是 **public**（`gh api repos/stepbylabs/stepby-axum --jq .visibility` → `public`），
  公开仓用 GitHub 托管 runner 不计费；
- `gh api repos/.../actions/permissions` → `enabled=true / allowed_actions=all`；
- 本机时间 2026-10-20T05:26 前后，stepby-vue 的 CI 在 dependabot PR 上**成功跑完**（`gh run list`）；
- 真正卡住本机构建的是**本地容器**在 `rust-toolchain.toml` 的 `channel = "stable"` 下去下载新工具链
  （见 §6「rust-toolchain.toml 的 stable」一行），与 GitHub 额度无关。

所以顺序是：**先 `gh run list` / `gh api .../actions/permissions` 取证**，确认 A 真的不可用再走 B。
否则会因为一个本地环境问题，把发布长期绑到一条更慢、更易错、且没有 docker 构建与 Linux 冒烟的路径上。

> 触发器口径：`release.yml` 是 `on: push: tags: v*`，`ci.yml` 只在分支 push / PR 上跑。
> 推标签时若 A 不可用，Release 流水线会排队后失败——它失败**不影响**手工建的 Release 与已挂资产，
> 但要在今后的台账里写明"本次产物来自本机 B 路径"，否则下一批会以为 CI 已经验过。

### 2.2 两仓标签的推送顺序（A 路径的硬前提）

`release.yml` 的 backend / docker-images 两个 job 会把 **stepby-vue 的同名标签**编进后端二进制
（rust-embed），因此：**先推 stepby-vue 的标签，再推 stepby-axum 的标签**。顺序反了会 checkout 不到
ref 而整条流水线红——这是有意的（发布本就是两仓的原子动作，配不成对就该红，
而不是悄悄发"新后端 + 旧界面"）。历史上这里取的是 `main`，会产出错配组合，v0.3.0 之后已改。


## 3. 版本号必须先行

产物里的版本号取自 `env!("CARGO_PKG_VERSION")`（`/health`、系统信息页、监控页都读它），
前端取自 `package.json`。**版本号没升就打包，包名是 v0.3.0 而运行时自报 v0.2.0**，用户无法分辨。

`package-release.ps1` 因此把这道检查放在第一位，四处不同值直接 FATAL：

- `stepby-axum/Cargo.toml`、`stepby-axum/migration/Cargo.toml`
- `stepby-vue/package.json`
- `deploy/helm/stepby/Chart.yaml` 的 `appVersion`

同批还要动的（脚本看不见、只能靠人核对）：两份 `CHANGELOG.md` 的链接尾注、三个 README 的
版本行与徽章、`Cargo.lock`（`cargo metadata` 一把刷新）。

## 4. 本机构建全流程

### 4.1 先提交、再打标签

```bash
cd stepby-axum && git add <发布文件> && git commit -m "chore: stepby v0.3.0 发布" && git tag v0.3.0
cd ../stepby-vue && git add <发布文件> && git commit -m "chore: stepby-vue v0.3.0 发布" && git tag v0.3.0
```

### 4.2 从标签拉一棵干净的构建树（关键）

工作区里通常躺着**尚未收口的批次改动**（在飞的 `src/**` 会被编进二进制）。产物必须对应
标签指向的那个提交，所以不得在工作区直接构建：

```bash
cd /d/Projects/stepby
mkdir -p .release-build
git -C stepby-axum worktree add --detach .release-build/stepby-axum v0.3.0
git -C stepby-vue  worktree add --detach .release-build/stepby-vue  v0.3.0
cp -r scripts .release-build/scripts
mkdir -p .release-build/deploy/helm/stepby
cp deploy/helm/stepby/Chart.yaml .release-build/deploy/helm/stepby/
```

`Chart.yaml` 要复制过去是因为版本一致性闸读的是**根仓**那一份，而构建根的相对布局与真根仓一致；
复制前确认它已提交（`git diff --quiet -- deploy/helm` 返回 0），否则闸校验的是一份未入库的副本。

### 4.3 构建 + 打包 + 冒烟

复用既有依赖缓存（`stepby-axum/target` 约 30GB，冷编一遍要以小时计）：

```bash
cd /d/Projects/stepby
powershell -NoProfile -ExecutionPolicy Bypass -Command "
  \$env:CARGO_TARGET_DIR='D:\Projects\stepby\stepby-axum\target'
  & .release-build\scripts\package-release.ps1 -Tag v0.3.0 -Jobs 4 -SkipFrontend `
    -AptMirror mirrors.aliyun.com -CratesMirror https://rsproxy.cn/crates.io-index `
    -OutDir release-assets\v0.3.0 -Smoke"
```

- `-Jobs 4` 是本机铁律：20 核 / 16GB 下缺省并行度在链接阶段 OOM，报出来的是 `E0463/E0786`
  一类的**级联假错误**，不是代码问题。
- `-SkipFrontend` 仅在 `frontend-dist/` 与 `dist/` 已确认是本轮标签的产物时使用；否则必须让
  `build-all.ps1` 走完整的两趟 vite（嵌入档 → 镜像复制 → 反代档）。
- `-AptMirror` / `-CratesMirror` 只影响首次烘焙（默认空 = 官方源，境外机器与 CI 用默认）。
  本机实测：`deb.debian.org` 的 apt 与 `static.rust-lang.org` 的 rustup 各要 8 分钟以上，
  换成 `mirrors.aliyun.com` + `rsproxy.cn` 才是分钟级。两者都只在**烘焙**与**首轮下载**付费。
- Linux 的 target 目录与 crate 缓存都是 **named volume**（`stepby-release-target` /
  `stepby-cargo-registry`），构建完由 `extract-linux.sh` 把两个二进制复制回 `.release-target/<三元组>/`。
  刻意不把 target bind 到 Windows 目录：cargo 的 target 树是几十万个小文件，走 Docker Desktop 的
  9p/gRPC-FUSE 会把编译拖成小时级。

Linux 两档走 `rust:1.96-bookworm` 容器内**交叉编译**（`gcc-aarch64-linux-gnu`），
不是 qemu 仿真编译——后者在本仓工作区上慢一个数量级。`--platform linux/amd64` 必须显式写：
本机 Docker Desktop 注册了 arm64 支持，缺省会去拉 arm64 镜像，交叉工具链就装错了架构。

### 4.4 资产落点

`release-assets/v0.3.0/`：三个后端包 + 前端包 + 两份 checksums。
每个 Linux 包的 `bin/*` 是 0755、`README.md` 是 644——归档动作在容器里用 GNU tar 完成，
因为 Windows 文件系统不携带可执行位，本机打包会产出解压后 `Permission denied` 的 Linux 包，
而 checksums 与 CI 版完全一致，属最难发现的那类"看起来成功了"。

### 4.5 创建 Release 并挂载资产

```bash
gh release create v0.3.0 -R stepbylabs/stepby-axum --title "Stepby v0.3.0" \
  --notes-file stepby-axum/CHANGELOG.md --target main
gh release create v0.3.0 -R stepbylabs/stepby-vue --title "Stepby v0.3.0" \
  --notes-file stepby-vue/CHANGELOG.md --target main

cd /d/Projects/stepby
powershell -NoProfile -File .release-build/scripts/package-release.ps1 -Tag v0.3.0 -SkipBuild -Upload
```

`--notes-file CHANGELOG.md` 与 CI 的 `body_path: CHANGELOG.md` 同口径（整份变更史，不只是本章）。
上传用 `--clobber`，重复执行安全。`gh release upload` **没有改名能力**，所以脚本按仓建
`upload-backend/`、`upload-frontend/` 暂存目录，把该仓资产与 `checksums-<组>.txt` 的副本
（改名 `checksums.txt`）放进去再整目录上传；两个仓各自一份才不会被对方覆盖。
上传前做**双向对账**：清单里每行必须能在资产目录找到文件，目录里匹配该组 `Filter` 的包必须
全部已签入清单——上一轮 `-Tag` 变更留下的旧包若被漏签，传出去用户就无从校验，因此直接 `Fail`
而不是"照常上传"。

### 4.6 验收

```bash
gh release view v0.3.0 -R stepbylabs/stepby-axum --json assets --jq '.assets[].name'
# 逐个下载 → sha256sum -c checksums.txt → 解压 → ./bin/stepby-axum → curl /health 看 version
```

Release 资产数应为：axum 4（三包 + checksums）、vue 2（一包 + checksums）。
少一个就是漏挂，不得用"CI 会补"解释——本路径下 CI 不会跑。

`-Smoke` 除了本机 Windows 产物的零配置起服，还会把**两份 Linux 产物各放进容器真跑一遍**
（x86_64 原生、aarch64 走 arm64 仿真，判据与 CI 的 `smoke` job 同四条：`/health` UP、
`version` 等于本次标签、`GET /` 是 200 text/html 的嵌入 SPA、`/captchaImage` 的
`captchaEnabled=true`）。HTTP 用 bash 的 `/dev/tcp`，不依赖容器里有 curl。
这一条是"本机替代 CI"最容易被省掉的闸门：链接器、符号表、目标 libc 版本这类错误
只在真跑时现形，而在 Windows 宿主机上永远测不到。

aarch64 档刻意用 `debian:bookworm-slim`（实测 `dpkg -l ca-certificates` 为 un、
`/etc/ssl/certs` 不存在）并以 `-ExpectRoots bundled` 跑：除了上面四条，还必须看到
**"已回落到内嵌根证书出站"那条 WARN**。理由与"判据不得与环境耦合"同源——
"这份产物在最小镜像里起得来"可以是两种相反状态的共同结论（宿主有信任库走主路径 /
宿主没有而走回落），只断"起得来"就分不开。v0.3.0 第一轮冒烟正是这一条把
`thread 'main' panicked at src/service/sys_oauth_service.rs:385`（No CA certificates were
loaded from the system）照出来的，见 `docs/optimization/release-v0.3.0-2026-10-21.md`。

### 4.7 推送

**标签是发布，`main` 不是。** 两者分开决定：

```bash
# 1) 先推前端仓的标签（后端 release.yml 要按同名标签取内嵌资产，见 §2.2）
git -C stepby-vue  push github v0.3.0 && git -C stepby-vue  push gitee v0.3.0 && git -C stepby-vue  push labs v0.3.0
# 2) 再推后端仓的标签
git -C stepby-axum push github v0.3.0 && git -C stepby-axum push gitee v0.3.0 && git -C stepby-axum push labs v0.3.0
```

`main` 什么时候推是另一件事：本仓纪律是"两套件零失败 + 窗口零 ERROR 方可 git/推"，
而发布期间 main 上往往躺着下一批的在飞提交（v0.3.0 这轮就是这样：两仓 main 各自已含
批八十的提交）。把标签推出去只发布"那一一对提交"，不牵连在飞工作。
确认要同步 main 时再逐仓 `git push <remote> main`（六个 dry-run 先跑一遍看是否 fast-forward）。

`gitee` / `labs`（GitCode）不跑 GitHub Actions，只收代码与标签；产物一律以 GitHub Release 为准，
两个站的 Release 页需要人工同步时，从 `release-assets/<tag>/` 直接上传同名文件即可。

三个远程到位后逐条对账，不写"应该推上去了"：

```bash
for r in stepby-axum stepby-vue; do for rem in github gitee labs; do
  printf "%-12s %-7s " "$r" "$rem"
  git -C $r ls-remote $rem refs/tags/v0.3.0 refs/heads/main
done; done
```

### 4.8 清理

```bash
cd /d/Projects/stepby
git -C stepby-axum worktree remove --force .release-build/stepby-axum
git -C stepby-vue  worktree remove --force .release-build/stepby-vue
rm -rf .release-build
```

`.release-target/` 与 `release-assets/` 可留作下一轮的增量缓存（两者均已在 `.gitignore` 登记）。

## 5. 发布前核对清单

- [ ] 两个子仓 `git status` 中**发布相关文件**（版本号 / CHANGELOG / README / release.yml）无未提交改动。
      批次在飞的改动可以留着——它们不会进产物，因为产物从 §4.2 的构建树来。
- [ ] 四处版本声明同值（脚本自动判，不靠人记）。
- [ ] CHANGELOG 三份同文，尾注 `[0.3.0]: …/compare/v0.2.0...v0.3.0` 已加。
- [ ] `deploy/scripts/preflight-check.sh --strict` 跑绿（跨仓扫描器的当下载体，见根 `AGENTS.md` 测试门禁全景）。
- [ ] 两套件零失败 + 窗口零 ERROR（AGENTS.md 口径）；本批若含 e2e 判据改动，凭证按台账要求落盘。
- [ ] Release 资产数与 §4.6 对账一致，`checksums.txt` 逐个 `-c` 通过。
- [ ] 三远程的**标签**都到位且指向同一个 commit：逐仓逐远程 `git ls-remote <remote> refs/tags/v<版本>`；
      `main` 是否同步是独立决定（见 §4.7——发布期间 main 上常有下一批的在飞提交）。

## 6. 已知坑（都是踩过的）

| 坑 | 现象 | 处置 |
|---|---|---|
| `rust-toolchain.toml` 的 `channel = "stable"` | 基础镜像 `rust:1.96-bookworm` 装的工具链叫 `1.96.1-x86_64-unknown-linux-gnu`，不叫 stable ⇒ 在项目目录里任何 rustup/cargo 调用都会先去下载最新 stable。实测 `--network none` 双向：不加覆盖 ⇒ `could not download .../channel-rust-stable.toml.sha256` 直接红；加覆盖 ⇒ 离线可编。它同时让"镜像钉 1.96"形同虚设 | 容器侧 `rustup override set "$T"`（`T` 从镜像现取，不写死 patch）；`package-release.ps1` 里则显式 `export RUSTUP_TOOLCHAIN`。目录 override 优先级高于该文件，所以不必改文件本身 |
| `.ps1` 存成 UTF-8 无 BOM | Windows PowerShell 5.1 按 GBK 解码，中文字符串字面量被劈断，报一堆 `缺少终止符` | 发布脚本必须带 BOM；编辑后 `head -c 3` 核对 `efbbbf`（**别重复前置**——双 BOM 会让首行变成未知命令） |
| Dockerfile 的 `RUN` 里写 `set -euo pipefail` | BuildKit 用 `/bin/sh`（Debian 上是 dash），报 `set: Illegal option -o pipefail` 退出 2；`--progress` 缺省时看不到这行，只剩 `exit code: 2` | Dockerfile 侧只用 `set -eu`；容器脚本自己 `bash` 起才用 `pipefail` |
| 把 cargo 的 target bind 到 Windows 目录 | 几十万个小文件走 9p/gRPC-FUSE，编译时长直接进小时级 | target 与 crate 缓存用 named volume，产物再复制回来 |
| `docker image inspect` 判镜像存在 | 镜像不存在时它写 **stderr**，而 `$ErrorActionPreference='Stop'` 下原生命令的 stderr 升格成 `NativeCommandError` 打断脚本（实测：Windows 产物已编完 17m27s，就在这行整场退出） | 用 `docker images -q --filter reference=…` 判空，并在调用处临时降 `$ErrorActionPreference` |
| 往数组字面量尾元素后面写逗号 | PS 5.1 报 `","后面缺少表达式`（PS 7 却接受），脚本在别人的机器上直接解析失败 | `@(...)` 最后一项不带尾逗号 |
| 把带双引号的命令串塞进 `docker … bash -lc "<串>"` | PS 5.1 传原生程序参数时**不转义内嵌双引号**：引号提前终止，bash 只收到第一个词，报 `syntax error: unexpected end of file` + 退出码 2；中文还会再按 ANSI 代码页转成乱码 | 容器命令一律**落成 `.release-target/*.sh` 文件**再 `bash /src/target/xxx.sh <纯ASCII参数>` |
| 本机 `tar` 打 Linux 包 | 归档里的二进制没有可执行位，解压后 `Permission denied`，但 checksums 正常 | 容器内用 GNU tar 打包并显式 `chmod 755`，打包后 `tar -tzvf \| grep -c "^-rwx"` 断言 ≥2（实测正例 755/644、反例判红退出 1） |
| Docker 缺 `--platform` | 拉到 arm64 镜像，交叉编译退化成 qemu 仿真，慢一个量级 | 显式 `--platform linux/amd64` |
| 死盯 `stepby-axum/target` | 用 `CARGO_TARGET_DIR` 预热缓存时，构建成功但脚本报"找不到产物"并 FATAL | 按 cargo 实际生效的 target dir 找（`Get-CargoTargetDir`） |
| `build-all.ps1` 的 `cargo build --release` 当成 workspace 构建 | 它只建 root package，`migration` 作为成员仅被编成依赖 lib，`target/release` 里**没有 migration.exe**；而 CI 是 `--workspace`，Windows 包契约含两个 bin ⇒ 打包阶段才 FATAL，白付一次构建 | 打包脚本在 build-all 之后补一次 `cargo build --release --workspace -j $Jobs`（与 CI 同参数，依赖已缓存故只付链接成本） |
| `cp -a /tgt/<triple>/release /out/<triple>` 取产物 | `cp -a` 在目标不存在时是"把源目录本身改名成目标"，落点少一层且几百 MB 的 `build/`+`deps/` 小文件树被倒进 Windows bind mount；实测两轮交叉编译都 Finished，却卡在这一步报找不到二进制 | 只复制两个二进制到 `/out/<triple>/bin` 并 `chmod 755`；取回与编译**解耦成同级分支**，`-SkipBuild` 可单独重跑取回+打包+冒烟（一次 Linux 交叉编译实测 x86_64 34m46s + aarch64 45m23s，重跑不能被迫再付学费） |
| `gh release upload` 想"上传时改名" | 该命令**没有改名能力**，而 `checksums.txt` 是对外契约名；直接传 `checksums-backend.txt` 会让 README 里 `sha256sum -c checksums.txt` 无从执行 | 按仓建 `upload-backend/`、`upload-frontend/` 暂存目录（资产 + 改名副本）再整目录上传；上传前把清单与目录内容**双向对账**，未签入的旧包直接 FATAL |
| 在工作区直接构建 | 在飞批次的 `src/**` 被编进产物，包名与内容不符 | §4.2 的标签构建树 |
| 冒烟钉死 :8080 | 本机常跑着 :8080 的后端（e2e 的前提，实测占用者是 `target\debug\stepby-axum.exe`），冒烟会对着**另一棵树编出来的进程**断言版本号——判据与环境耦合，比缺检查更坏 | 从 18080..18099 挑**当前空闲**的端口经 `SERVER_PORT` 交给被测进程（该 env 优先级高于 config.toml），应答后再核对监听 PID == 本次启动 PID；`finally` 里 `Remove-Item Env:SERVER_PORT`（置空串会让纯 env 路径解析失败直接起不来，泄漏给后续冒烟） |
| 可选依赖在构造期 `.expect("不会失败")` | 出站 `reqwest::Client` 挂在 AppState 构造里，宿主没有系统信任库（`debian:*-slim` 实测无 `ca-certificates`）时构建返回 Err ⇒ **启动即 panic**，"零配置单文件"变砖。Windows/x86_64 冒烟全绿也看不见（那两台都有信任库） | 构造收进 `common::outbound_client`（主路径系统信任库 → 回落内嵌 webpki 根证书 → Err，全程不 panic），取不到客户端按各自既有终态降级；形状锁 `production_code_has_no_panic_on_client_construction` 沿链判到 `.build()` 尾巴（只匹配紧凑形态的第一版对真实现场 0 命中＝虚锁）；冒烟侧用 `-ExpectRoots bundled` 强制"两条路径必走其一且留痕" |
| 局部变量取名 `$smoke` | PS 变量名**大小写不敏感**，它与脚本参数 `[switch]$Smoke` 是同一个变量；`$Smoke` 首次绑定已被钉成 switch，赋字符串当场抛「无法将 System.String 转换为 SwitchParameter」。只在 `-Smoke` 真的传入时才现形，`Parser::ParseFile` 不报（实测 round 6：四个包 + checksums 全部产出后死在这行） | 冒烟目录一律用 `$smokeDir`；新增局部变量前先对照脚本参数名（`$Tag/$Targets/$Jobs/$OutDir/$Skip*/$Smoke/$Upload/$AptMirror/$CratesMirror`） |
| 把归档操作数写成 `D:\...` 绝对路径 | 本机 PATH 首个 tar 是 Git for Windows 的 GNU tar，它把 `D:` 当**远程主机**：`tar (child): Cannot connect to D: resolve failed` 退出 2（实测 round 5：Linux 产物已取回，卡在这行）。`--force-local` 能治 GNU 那一半，但 `C:\Windows\System32\tar.exe`（bsdtar 3.8.9）**没有这个选项**（实测 `Option --force-local is not supported` 退出 1），换台机器就当场失败 | 统一走 `Invoke-Tar`：归档只传基名 + cwd 切到资产目录（tar 的归档操作数按 cwd 解析、不受 `-C` 影响）；目录参数一律**正斜杠**。实测 6 格矩阵（GNU/bsdtar × {相对、正斜杠绝对、反斜杠绝对} × {建、解}）：前两组 4 格全绿，**GNU + 反斜杠绝对 + 解包 = exit 2**（msys2 把 `\release` 里的 `\r` 当转义吞成 CR，报错串里可见 `\\Projects\release-assets`），bsdtar 三种形态都能解但不可依赖这种实现差异 |
| `NODE_OPTIONS` 残留 | `vite build` 在受限环境下被 safe-delete 守卫拦下 | 构建前置空（`build-all.ps1` 与 release.yml 同口径） |
