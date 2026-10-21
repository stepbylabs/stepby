<#
.SYNOPSIS
    Stepby 发布产物本地打包（与 .github/workflows/release.yml 同资产集）。

.DESCRIPTION
    存在理由：release.yml 在推送 v* 标签时构建产物并挂到 GitHub Release，但 Actions
    免费额度耗尽时该流水线不会执行——发布不能因此退化成"只有源码没有产物"。
    本脚本在本机产出**与流水线逐字段一致**的资产集，随后用 gh 挂到同一个 Release。

    资产命名与内部结构是对外契约（用户按 README 里的名字下载、按 checksums 校验），
    改动前必须同步三处：两个子仓的 release.yml、两个子仓 README 的「预编译产物」表、
    docs/RELEASE-PACKAGING.md。口径如下：

      stepby-backend-windows-x86_64-<tag>.tar.gz   bin/stepby-axum.exe + bin/migration.exe + README.md
      stepby-backend-linux-x86_64-<tag>.tar.gz     bin/stepby-axum     + bin/migration     + README.md
      stepby-backend-linux-aarch64-<tag>.tar.gz    同上（ARM64）
      stepby-frontend-<tag>.tar.gz                 dist/（build:prod 反代档，VITE_APP_BASE_API=/prod-api）
      checksums.txt                                sha256sum 格式（两个仓各自一份，只列本仓资产）

    四个阶段的顺序不可调换（同 build-all.ps1 的契约）：
      1. 版本一致性闸：tag 的 semver 必须等于 Cargo.toml / package.json / Chart.yaml appVersion。
         二进制里的 /health version 来自 env!("CARGO_PKG_VERSION")——版本号没升就打包，
         产物会在运行时自报上一版，用户无法从包名分辨自己装的是哪个。这一步先失败比事后发现便宜。
      2. build-all.ps1 -Release：产出嵌入档 frontend-dist、反代档 dist、Windows release 二进制。
         刻意复用而不重写：那边已有"镜像复制 + 文件数对账 + 按 cargo 实际 target dir 找产物"的判据。
      3. Docker 出 Linux 两档：**交叉编译** aarch64 而不是 qemu 仿真编译。
         qemu 下整工作区 release 编译要以小时计（实测本仓 amd64 冷缓存约 30 分钟，仿真再慢一个量级），
         而 x86_64 容器内用 aarch64-linux-gnu-gcc 直出是原生编译速度。
      4. 打包 / 校验和 / 冒烟 / 上传。

    target 目录用**并列的宿主机目录**（.release-target）而不是命名卷：命名卷里的产物在
    Windows 宿主机上拿不到，还得 docker cp 二次搬运；也刻意不与本机 target/ 混用，
    避免 Linux 产物把 Windows 增量缓存判成脏。

.PARAMETER Tag
    发布标签，形如 v0.3.0。必填——资产文件名和 Release 都取它。

.PARAMETER Targets
    要产出哪些资产，默认四档全出。可选值：windows-x86_64 / linux-x86_64 / linux-aarch64 / frontend。
    只出前端时写 -Targets frontend，不会触碰 Docker。

.PARAMETER Jobs
    传给 cargo 的 -j，默认 4（本机 20 核 / 16GB，缺省并行度链接阶段 OOM，表现为 E0463/E0786
    一类的级联假错误）。Docker 内同样用它。

.PARAMETER OutDir
    资产输出目录，默认 <根仓>/release-assets/<Tag>。

.PARAMETER SkipFrontend
    跳过前端构建（dist / frontend-dist 已确认是最新时用），省两趟 vite。

.PARAMETER SkipBuild
    只做打包/校验和，不编译。用于"上次编译已成功、只有打包步骤出错"的重跑。

.PARAMETER Smoke
    对 Windows 产物做零配置冒烟：起服 → /health（version 必须等于 tag 的 semver）→
    嵌入 SPA → /captchaImage。对应 release.yml 的 smoke job。

.PARAMETER Upload
    构建完成后用 gh 把资产挂到对应 Release（--clobber，可重复执行）。
    Release 本体不存在时会提示先按 docs/RELEASE-PACKAGING.md 创建。

.EXAMPLE
    powershell -File scripts/package-release.ps1 -Tag v0.3.0 -Smoke
    powershell -File scripts/package-release.ps1 -Tag v0.3.0 -Targets frontend
    powershell -File scripts/package-release.ps1 -Tag v0.3.0 -SkipBuild -Upload

.NOTES
    兼容 Windows PowerShell 5.1（与 build-all.ps1 同口径）：不用 &&、三元运算符、??。
    Linux 交叉产物在 WSL/Docker 之外无法本机执行，故 -Smoke 只覆盖 Windows 档；
    Linux 档的等价验证由 release.yml 的 smoke job 负责（额度恢复后补跑即可）。
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)]
    [string]$Tag,

    [string[]]$Targets = @('windows-x86_64', 'linux-x86_64', 'linux-aarch64', 'frontend'),

    [int]$Jobs = 4,

    # 只影响 builder 镜像的烘焙（首次一次性成本）：国内网络下 deb.debian.org 实测 8 分钟起步，
    # 传 mirrors.aliyun.com 可降到分钟级。留空 = 用官方源（境外机器/CI 上的默认）。
    [string]$AptMirror = '',

    # 只影响容器内的依赖下载。留空 = crates.io 官方源（境外机器/CI 的默认）；
    # 本机实测需要 https://rsproxy.cn/crates.io-index。registry 内容目录走 named volume，
    # 烘焙与重跑都只下载一次。
    [string]$CratesMirror = '',

    [string]$OutDir,

    [switch]$SkipFrontend,
    [switch]$SkipBuild,
    [switch]$Smoke,
    [switch]$Upload
)

$ErrorActionPreference = 'Stop'

# 同 build-all.ps1：PS 5.1 控制台按 OEM 代码页编码，中文步骤名重定向进日志就成了乱码，
# 而"看日志找失败原因"是发布期唯一的人类通道。
try {
    [Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false)
    $OutputEncoding = New-Object System.Text.UTF8Encoding($false)
} catch { }

function Write-Step([string]$m) { Write-Host "`n==> $m" -ForegroundColor Cyan }
function Write-Ok([string]$m)   { Write-Host "    ok  $m" -ForegroundColor Green }
function Write-Warn2([string]$m){ Write-Host "   warn  $m" -ForegroundColor Yellow }
function Fail([string]$m) {
    Write-Host "[FATAL] $m" -ForegroundColor Red
    exit 1
}

# -SkipArchive：把归档操作数（Windows 绝对路径）改写成"仅基名"。
# 只对归档这一路生效——目录类参数（-C / stage / out）保持原样，位置语义不变。
function Invoke-Native([string]$exe, [string[]]$args_, [string]$what, [string]$SkipArchive) {
    $argv = @($args_)
    $dir = $null
    if ($SkipArchive) {
        # 把归档操作数改写成"仅基名"，并把 cwd 切到它所在目录（tar 的归档按 cwd 解析、不受 -C 影响）。
        # 只对归档这一路生效：目录类参数（-C / stage / out）保持原样，位置语义不变。
        $argv = @($args_ | ForEach-Object {
                if ($_ -eq $SkipArchive) { Split-Path -Leaf $SkipArchive } else { $_ }
            })
        $dir = Split-Path -Parent $SkipArchive
    }
    if ($dir) { Push-Location $dir }
    try {
        # stdout 必须**落到宿主控制台**而不是留在管道里：PowerShell 把 `& exe` 的标准输出并进
        # 函数的返回值，于是 `$made += New-BackendPackage …` 收到的是"包路径 + docker/tar 的
        # 十几行输出"，汇总行报成「资产：14 个包」（实测 round 9，真实 4 个）。数字大了看着无害，
        # 但它正是"两种相反状态满足同一句结论"的那类判据——真少挂一个包时照样打出一个更大的数。
        # 只重定向 stdout：stderr 仍按原路径走（需要静音的地方各自带临时 SilentlyContinue）。
        & $exe @argv | ForEach-Object { Write-Host "$_" }
        if ($LASTEXITCODE -ne 0) { Fail "$what 失败（$exe 退出码 $LASTEXITCODE）" }
    } finally { if ($dir) { Pop-Location } }
}

# tar 专用封装：归档操作数**必须**不带盘符冒号，成员目录**必须**正斜杠。
# 实测（本机 PATH 上第一个 tar 是 Git for Windows 的 GNU tar，C:\Windows\System32\tar.exe 是 bsdtar）：
#   - `-czf D:\a\b.tar.gz` / `-czf D:/a/b.tar.gz` ⇒ GNU tar 把 `D:` 当远程主机，
#     `tar (child): Cannot connect to D: resolve failed` 退出 2（round 5 实测：Linux 产物已取回，就卡在这行）。
#   - `--force-local` 能治 GNU 那一半，但 bsdtar **没有这个选项**（`Option --force-local is not supported` 退出 1），
#     换一台 PATH 顺序不同的机器就当场失败——不能靠某个实现的扩展。
#   - `-C` 反斜杠绝对路径：建包能用、解包报 `Cannot open: No such file or directory`（msys2 对 argv 的
#     路径转换按"选项 + 顺序"而异，不可依赖）；改成正斜杠绝对路径后建包与解包两种 tar 全绿。
# 所以：归档只传基名 + cwd 切到资产目录（tar 的归档操作数按 cwd 解析、不受 -C 影响），目录一律正斜杠。
function Invoke-Tar([string[]]$args_, [string]$Archive, [string]$what) {
    $rewritten = @($args_ | ForEach-Object {
            if ($_ -eq $Archive) { Split-Path -Leaf $Archive } else { $_ -replace '\\', '/' }
        })
    Invoke-Native 'tar' $rewritten $what $Archive
    if (-not (Test-Path -LiteralPath $Archive)) { Fail "$what 宣称成功但 $Archive 不存在" }
}

# 从 Cargo.toml / package.json / Chart.yaml 里取版本号。刻意用正则而不是解析库：
# PS 5.1 无 ConvertFrom-Json 的 -Depth 保证（老版本对深层嵌套会截），而这三处都只要一个标量。
function Read-VersionRegex([string]$path, [string]$pattern, [string]$what) {
    if (-not (Test-Path $path)) { Fail "找不到 $path（$what）" }
    $m = Select-String -Path $path -Pattern $pattern | Select-Object -First 1
    if (-not $m) { Fail "$what 里没匹配到版本号（模式 $pattern，文件 $path）" }
    return $m.Matches[0].Groups[1].Value
}

function Assert-NotDirty([string]$Dir, [string]$What, [string[]]$Paths) {
    # 产物必须能对应到一个确定的提交，否则"这份二进制里是哪版代码"事后无法回答。
    # 只检查发布相关文件（工作区的批次在飞改动属正常状态，由 -Tag 落点决定发布内容）。
    $status = (& git -C $Dir status --porcelain -- $Paths) 2>$null
    if ($LASTEXITCODE -ne 0) { Fail "git status 执行失败（$What）" }
    return @($status | Where-Object { $_ -ne '' })
}

# cargo 实际生效的 target 目录（与 build-all.ps1 同口径）：CARGO_TARGET_DIR 优先，
# 其次 .cargo/config.toml 的 build.target-dir，最后退回 crate 里的 target/。
# 死盯 $AxumDir/target 会把**成功的**构建判成失败（实测踩过：预热缓存跑 -Release 时
# 构建 Finished 了，脚本却报"找不到产物"并 FATAL 退出）。
function Get-CargoTargetDir([string]$ProfileDir) {
    $targetDir = $env:CARGO_TARGET_DIR
    if (-not $targetDir) {
        $cargoCfg = Join-Path $AxumDir '.cargo\config.toml'
        if (Test-Path $cargoCfg) {
            $m = Select-String -Path $cargoCfg -Pattern '^\s*target-dir\s*=\s*"([^"]+)"' | Select-Object -Last 1
            if ($m) {
                $td = $m.Matches[0].Groups[1].Value
                if ([IO.Path]::IsPathRooted($td)) {
                    $targetDir = $td
                } else {
                    $targetDir = (Resolve-Path (Join-Path $AxumDir $td)).Path
                }
            }
        }
    }
    if (-not $targetDir) { $targetDir = Join-Path $AxumDir 'target' }
    return (Join-Path $targetDir $ProfileDir)
}


$Root = Split-Path -Parent $PSScriptRoot
$VueDir = Join-Path $Root 'stepby-vue'
$AxumDir = Join-Path $Root 'stepby-axum'
$ChartYaml = Join-Path $Root 'deploy\helm\stepby\Chart.yaml'
if (-not $OutDir) { $OutDir = Join-Path $Root "release-assets\$Tag" }
$LinuxTarget = Join-Path $Root '.release-target'
$Image = 'rust:1.96-bookworm'
# 脚本作用域定义：`-SkipBuild` 时不走 §3 的烘焙分支，但 Linux 冒烟仍要用这份镜像起容器
$BuilderImage = 'stepby-release-builder:1.96'

# 与 release.yml 的 Stage release assets 同文（改这里必须同步那边，否则本地包与 CI 包
# 里的 README 会分版）
$AssetReadme = @'
# Stepby backend (__TAG__)

预编译发布产物（预构建二进制）。

## 二进制
- `bin/stepby-axum`  —— 后端服务（默认 0.0.0.0:8080）
- `bin/migration`     —— 数据库迁移（仅 up，前向）

## 运行
零配置：直接运行 `bin/stepby-axum`（自动创建 SQLite 库与 data/secret.key）。
默认账号 admin / admin123（首次登录强制改密）。

## 生产环境变量（按需注入）
- `DATABASE_URL`：postgres://... / mysql://... / sqlite://...（缺省 SQLite 零配置）
- `REDIS_URL`：多实例横向扩展时提供（缺省 local 共享态）
- `JWT_SECRET`：生产必改（≥ 32 字符）
- 存储档 `UPLOAD_BACKEND`（local/s3）等见仓库 README 配置说明
'@

# Linux 档冒烟：把交叉编译出来的二进制放进容器**真跑一遍**。
# 本机替代 release.yml 时，这条是 CI `smoke` job 的等价物——缺了它，"三平台产物"里有两个
# 平台从编译成功到上架之间没有任何一次执行证明（链接器/符号表/GLIBC 版本这类错误只会在这里现形，
# 而它们在 Windows 宿主机上永远测不到）。
# 零依赖：HTTP 走 bash 的 /dev/tcp，不依赖容器里有 curl/wget/python。
function Invoke-LinuxSmoke {
    param(
        [string]$Platform,
        [string]$Image,
        [string]$Triple,
        [string]$TargetName,
        # system = 镜像自带系统信任库（走主路径）；bundled = 镜像刻意没有（debian:*-slim），
        # 必须看到"回落到内嵌根证书"那条 WARN 才算测到东西。
        [string]$ExpectRoots = 'system'
    )
    $BinDir = Join-Path $LinuxTarget (Join-Path $Triple 'bin')
    if (-not (Test-Path (Join-Path $BinDir 'stepby-axum'))) {
        Write-Warn2 "$TargetName 冒烟跳过：$BinDir\stepby-axum 不存在（未取回产物？）"
        return
    }
    Write-Step "$TargetName 冒烟：容器内零配置起服（$Platform）→ /health（version 必须为本版本）→ 嵌入 SPA → /captchaImage"
    if ($ExpectRoots -eq 'bundled') {
        Write-Step "    （$Image 无 ca-certificates：本轮同时验回落链路必须真实生效）"
    }
    $smokeLines = @(
        'set -euo pipefail',
        'ver="$1"',
        'roots="${2:-system}"',
        'work=$(mktemp -d)',
        'cp /w/stepby-axum "$work/stepby-axum"',
        'chmod 755 "$work/stepby-axum"',
        'cd "$work"',
        '# 刻意在 mktemp 里跑：SQLite 库与 data/secret.key 都落在容器本地，不污染宿主机取回的产物目录',
        '"$work/stepby-axum" > server.log 2>&1 &',
        'pid=$!',
        'http_get() {',
        '  local path="$1" out',
        '  out=$( (exec 3<>/dev/tcp/127.0.0.1/8080;',
        '        printf "GET %s HTTP/1.0\\r\\nHost: localhost\\r\\nConnection: close\\r\\n\\r\\n" "$path" >&3;',
        '        cat <&3) 2>/dev/null ) || return 1',
        '  printf "%s" "$out"',
        '}',
        'ok=""',
        'for i in $(seq 1 40); do',
        '  if body=$(http_get /health); then ok=1; break; fi',
        '  kill -0 "$pid" 2>/dev/null || { echo "[FATAL] 进程提前退出，日志："; tail -40 server.log; exit 1; }',
        '  sleep 1',
        'done',
        'test -n "$ok" || { echo "[FATAL] 40s 内 /health 无应答"; tail -40 server.log; exit 1; }',
        'echo "$body" | grep -q "\"status\":\"UP\"" || { echo "[FATAL] /health 非 UP: $body"; exit 1; }',
        'echo "$body" | grep -q "\"version\":\"$ver\"" || { echo "[FATAL] /health version 不是 $ver: $body"; exit 1; }',
        'echo "    ok  /health UP version=$ver"',
        'root=$(http_get /)',
        'echo "$root" | head -1 | grep -q "200" || { echo "[FATAL] GET / 不是 200"; exit 1; }',
        'echo "$root" | grep -qi "content-type: text/html" || { echo "[FATAL] GET / 不是 text/html（嵌入前端缺失）"; exit 1; }',
        'echo "    ok  GET / 200 text/html（嵌入 SPA）"',
        'cap=$(http_get /captchaImage)',
        'echo "$cap" | grep -q "\"captchaEnabled\":true" || { echo "[FATAL] /captchaImage 的 captchaEnabled 不为 true"; exit 1; }',
        'echo "    ok  /captchaImage captchaEnabled=true"',
        'kill "$pid" 2>/dev/null || true',
        'if [ "$roots" = "bundled" ]; then',
        # 回落留痕必须是**真发生过**，不是"能起来就算过"：起得来也可能只是镜像里其实有根证书，
        # 那种情况下这条冒烟对本批修复什么都没检验（虚绿）。
        '  grep -q "已回落到内嵌根证书出站" server.log || { echo "[FATAL] 期望走内嵌根证书回落，但日志里没有那条 WARN（说明镜像其实有系统信任库，或回落没生效）"; tail -20 server.log; exit 1; }',
        '  echo "    ok  宿主无系统信任库时按内嵌根证书回落并留下 WARN"',
        'fi',
        'echo "LINUX_SMOKE_OK"'
    ) -join "`n"
    Write-ContainerScript 'smoke-linux.sh' $smokeLines
    $dockerArgs = @(
        'run', '--rm', '--platform', $Platform,
        '-v', ("{0}:/w" -f (Convert-MountPath $BinDir)),
        '-v', ("{0}:/host:ro" -f (Convert-MountPath $LinuxTarget)),
        $Image, 'bash', '/host/smoke-linux.sh', $SemVer, $ExpectRoots
    )
    Invoke-Native 'docker' $dockerArgs "$TargetName 冒烟"
}

# ---------- 0. 前置 ----------
Write-Step '前置检查'

if ($Tag -notmatch '^v(\d+)\.(\d+)\.(\d+)(-[0-9A-Za-z.-]+)?$') {
    Fail "Tag 形如 v0.3.0（可带 -rc.1 预发布后缀），收到的是『$Tag』"
}
$SemVer = $Matches[1] + '.' + $Matches[2] + '.' + $Matches[3]
if ($Matches[4]) { $SemVer = $SemVer + $Matches[4] }
Write-Ok "tag $Tag → 版本 $SemVer"

foreach ($d in @($VueDir, $AxumDir)) {
    if (-not (Test-Path $d)) { Fail "目录不存在：$d（本脚本假设子仓并列在同一根目录下）" }
}
foreach ($tool in @('git', 'tar', 'node', 'pnpm', 'cargo')) {
    if (-not (Get-Command $tool -ErrorAction SilentlyContinue)) { Fail "PATH 里找不到 $tool" }
}
$needDocker = ($Targets -contains 'linux-x86_64') -or ($Targets -contains 'linux-aarch64')
if ($needDocker -and -not (Get-Command 'docker' -ErrorAction SilentlyContinue)) {
    Fail "PATH 里找不到 docker（Linux 档必须经容器编译；只出 Windows/前端档可用 -Targets 绕开）"
}
$unknown = $Targets | Where-Object {
    @('windows-x86_64', 'linux-x86_64', 'linux-aarch64', 'frontend') -notcontains $_
}
if ($unknown) { Fail "未知 target：$($unknown -join ', ')（可选 windows-x86_64 / linux-x86_64 / linux-aarch64 / frontend）" }

# ---------- 1. 版本一致性闸 ----------
Write-Step '版本一致性闸（tag 与三处版本声明必须同值）'
$axumVer = Read-VersionRegex (Join-Path $AxumDir 'Cargo.toml') '^\s*version\s*=\s*"([^"]+)"' 'stepby-axum/Cargo.toml'
$migVer  = Read-VersionRegex (Join-Path $AxumDir 'migration\Cargo.toml') '^\s*version\s*=\s*"([^"]+)"' 'migration/Cargo.toml'
$vueVer  = Read-VersionRegex (Join-Path $VueDir 'package.json') '"version"\s*:\s*"([^"]+)"' 'stepby-vue/package.json'
$chartVer = Read-VersionRegex $ChartYaml '^\s*appVersion\s*:\s*"?([^"#\r\n]+)"?' 'deploy/helm/stepby/Chart.yaml'

$drift = @()
if ($axumVer -ne $SemVer) { $drift += "stepby-axum/Cargo.toml = $axumVer" }
if ($migVer -ne $SemVer)  { $drift += "migration/Cargo.toml = $migVer" }
if ($vueVer -ne $SemVer)  { $drift += "stepby-vue/package.json = $vueVer" }
if ($chartVer -ne $SemVer) { $drift += "Chart.yaml appVersion = $chartVer" }
if ($drift.Count -gt 0) {
    Fail ("版本号与 tag $Tag 不一致：`n  " + ($drift -join "`n  ") +
         "`n先改版本号再打包——/health 与页面版本号取自 CARGO_PKG_VERSION，产物会在运行时自报旧版。")
}
Write-Ok "四处版本声明均为 $SemVer（Cargo / migration / package.json / Chart appVersion）"

# 发布相关文件的未提交改动必须响亮提示：否则"打出去的包"与"tag 指向的提交"不是同一份内容
$ReleaseScopedPaths = @('Cargo.toml', 'Cargo.lock', 'migration/Cargo.toml', 'README.md', 'CHANGELOG.md',
                       '.github/workflows/release.yml')
$VueScopedPaths = @('package.json', 'pnpm-lock.yaml', 'README.md', 'CHANGELOG.md', '.github/workflows/release.yml')
$dirtyA = Assert-NotDirty $AxumDir 'stepby-axum' $ReleaseScopedPaths
$dirtyV = Assert-NotDirty $VueDir 'stepby-vue' $VueScopedPaths
if ($dirtyA.Count -gt 0 -or $dirtyV.Count -gt 0) {
    Write-Warn2 ("发布相关文件存在未提交改动（$($dirtyA.Count + $dirtyV.Count) 项）。" +
                 "打出的产物将不对应任何已提交状态——提交后再打包，或用 -Tag 对准已提交版本。")
    foreach ($l in ($dirtyA + $dirtyV)) { Write-Host "      $l" -ForegroundColor Yellow }
}

# ---------- 2. 前端 + Windows 后端（复用 build-all.ps1 的判据） ----------
if (-not $SkipBuild) {
    $buildAll = Join-Path $PSScriptRoot 'build-all.ps1'
    $baArgs = @('-File', $buildAll, '-Release', '-Jobs', "$Jobs")
    if ($SkipFrontend) { $baArgs += '-SkipFrontend' }
    $needBackend = ($Targets -contains 'windows-x86_64')
    if (-not $needBackend) { $baArgs += '-SkipBackend' }
    Write-Step "build-all.ps1 -Release -Jobs $Jobs$(if ($SkipFrontend) {' -SkipFrontend'} elseif (-not $needBackend) {' -SkipBackend'} else {''})"
    Invoke-Native 'powershell' $baArgs '一体化构建'

    # build-all.ps1 走的是 `cargo build --release`（root package，迭代快），而 CI 是
    # `cargo build --release --workspace`。差别在 `migration` 的**二进制**：它是 workspace 成员，
    # 作为 stepby-axum 的依赖只被编成 lib，所以 target/release 里没有 migration.exe——
    # 而发布资产契约里 Windows 包必须含它（release.yml 的 Stage release assets 明确 cp 两个 bin）。
    # 实测：不加这一步，打包阶段才报「缺二进制 migration.exe」，白付一次构建。
    if ($needBackend) {
        Write-Step 'cargo build --release --workspace（补齐 migration 二进制，与 CI 同参数）'
        Push-Location $AxumDir
        try {
            $cargoArgs = @('build', '--release', '--workspace')
            if ($Jobs -gt 0) { $cargoArgs += @('-j', "$Jobs") }
            Invoke-Native 'cargo' $cargoArgs 'workspace 二进制补齐'
        } finally { Pop-Location }
    }
} else {
    Write-Step '跳过编译（-SkipBuild），只做打包'
}

# ---------- 3. Linux 两档（容器内交叉编译） ----------
# 宿主机路径必须转成正斜杠再交给 docker：PowerShell 传的是 D:\a\b，
# Docker Desktop 对反斜杠挂载串的处理不确定（实测报 invalid reference format）。
function Convert-MountPath([string]$p) { return ($p -replace '\\', '/') }

# 容器脚本落盘：LF + 无 BOM。BOM 会让 bash 把首行当成未知命令
# （`\xEF\xBB\xBFset` → command not found），而 LF 是 shell 的前提（CRLF 会连带 `\r` 进参数）。
function Write-ContainerScript([string]$Name, [string]$Body) {
    if (-not (Test-Path $LinuxTarget)) { New-Item -ItemType Directory -Path $LinuxTarget | Out-Null }
    $path = Join-Path $LinuxTarget $Name
    [System.IO.File]::WriteAllText($path, ($Body -replace "`r`n", "`n") + "`n", (New-Object System.Text.UTF8Encoding($false)))
    # 落点用 Write-Host 播报，**不进返回值**：这个函数在 New-BackendPackage 里被当语句调用，
    # 而函数里任何未被消费的表达式输出都会顺着 `$made += New-BackendPackage …` 混进资产清单
    # （实测 round 10：两个容器档各贡献一条 .sh 路径，汇总变成"6 个包"，被新增的
    #  资产数对账当场拦下）。返回值要么显式消费，要么就地播报——不能既当值又当噪音。
    Write-Host "      容器脚本 → $path" -ForegroundColor DarkGray
}

$LinuxDist = Join-Path $LinuxTarget 'dist'
$LinuxVolume = 'stepby-release-target'
$RegVolume = 'stepby-cargo-registry'
$tripleList = @()
if ($Targets -contains 'linux-x86_64') { $tripleList += 'x86_64-unknown-linux-gnu' }
if ($Targets -contains 'linux-aarch64') { $tripleList += 'aarch64-unknown-linux-gnu' }

if ($needDocker -and -not $SkipBuild) {
    foreach ($d in @($LinuxTarget, $LinuxDist)) {
        if (-not (Test-Path $d)) { New-Item -ItemType Directory -Path $d | Out-Null }
    }
    Write-Step "Docker 构建 Linux 产物 → .release-target（amd64 容器内交叉，非 qemu 仿真）"

    # builder 镜像：交叉工具链与目标 std 各要 8 分钟级下载（实测 deb.debian.org 的 apt 与
    # static.rust-lang.org 的 rustup 在这台机器上都卡在这里）。烘焙成一次性镜像后，后续构建与
    # 重跑都免费；下面的 build-linux.sh 仍保留"缺什么现场补"的回落分支，
    # 所以换一台没烘焙过的机器照样跑得通（只是慢）。
    # 判存在用 `docker images -q`，不用 `docker image inspect`：后者在镜像不存在时往 **stderr**
    # 打 "No such image"，而 $ErrorActionPreference='Stop' 下原生命令的 stderr 会升格成
    # NativeCommandError 直接把脚本打断（实测：Windows 产物已经编完 17m27s，就在这行整场退出）。
    $found = ''
    $ErrorActionPreference = 'SilentlyContinue'
    $found = (& docker images -q --filter "reference=$BuilderImage" 2>$null | Out-String).Trim()
    $ErrorActionPreference = 'Stop'
    if ($found -eq '') {
        $bdir = Join-Path $LinuxTarget 'builder'
        if (-not (Test-Path $bdir)) { New-Item -ItemType Directory -Path $bdir | Out-Null }
        # 构建上下文用只装一个 Dockerfile 的小目录：拿 .release-target 当上下文会把整棵
        # target 树（几十 GB）打成 tar 发给 daemon
        $dockerfile = @(
            "FROM $Image",
            'ARG APT_MIRROR=',
            # dash（Docker RUN 的默认 shell）不认 `pipefail` ⇒ 这里只能 set -eu；
            # build-linux.sh 那侧是 bash 起的，才用得上 -o pipefail
            'RUN set -eu; \'
            '  if [ -n "$APT_MIRROR" ]; then \'
            '    sed -i "s|deb\.debian\.org|$APT_MIRROR|g; s|security\.debian\.org|$APT_MIRROR|g" \'
            '      /etc/apt/sources.list /etc/apt/sources.list.d/debian.sources || true; \'
            '  fi; \'
            '  apt-get update -qq; \'
            # libc6-dev-arm64-cross 提供 aarch64 的 C 头文件与 libc——只装 gcc-aarch64-linux-gnu
            # 会在链接 ring/sqlite 时报目标 sysroot 缺失（crt1.o 一类）
            '  apt-get install -y -qq --no-install-recommends gcc-aarch64-linux-gnu libc6-dev-arm64-cross pkg-config; \'
            '  rustup target add x86_64-unknown-linux-gnu aarch64-unknown-linux-gnu',
            ''
        ) -join "`n"
        [System.IO.File]::WriteAllText((Join-Path $bdir 'Dockerfile'), ($dockerfile -replace "`r`n", "`n"),
            (New-Object System.Text.UTF8Encoding($false)))
        Write-Step "烘焙 builder 镜像 $BuilderImage（apt 镜像源：$(if ($AptMirror) { $AptMirror } else { '官方' })）"
        Invoke-Native 'docker' @('build', '-q', '-t', $BuilderImage,
            '--build-arg', ("APT_MIRROR={0}" -f $AptMirror),
            (Convert-MountPath $bdir)) 'builder 镜像烘焙'
    } else {
        Write-Ok "复用已烘焙的 $BuilderImage"
    }
    # 交给容器的命令**必须走文件而不是 argv**：PowerShell 5.1 传给原生程序时不转义参数里的
    # 双引号（实测 `echo "[FATAL] …"` 的引号提前终止了整串，bash 只收到第一个词，
    # 报 "syntax error: unexpected end of file" + 退出码 2），而中文还会再经 ANSI 代码页转码成乱码。
    # 脚本落进 .release-target/（容器里就是 /src/target/），参数只传纯 ASCII 的路径与数字。
    $buildLines = @(
        'set -euo pipefail',
        # 工具链必须显式钉成镜像里**已安装**的那一份：本仓 rust-toolchain.toml 写 channel="stable"，
        # 而 rust:1.96-bookworm 装的是 1.96.1（不叫 stable）⇒ 在 /src 里任何 rustup/cargo 调用都会
        # 先去下载最新 stable（实测拉到 1.99.1），撞上 DNS 抖动就整场失败（release3.log 即此）。
        # 计算必须站在 /src 之外做，否则解析 rust-toolchain.toml 这一步本身就触发下载。
        'cd /',
        'RUSTUP_TOOLCHAIN="$(rustup toolchain list | sed -n "s/ .*//p" | head -1)"',
        'test -n "$RUSTUP_TOOLCHAIN" || { echo "[FATAL] container has no installed toolchain"; exit 1; }',
        'export RUSTUP_TOOLCHAIN',
        'echo "==> pinned toolchain: $RUSTUP_TOOLCHAIN"',
        'cd /src',
        'jobs="$1"; shift',
        # 回落分支：镜像里已有工具链时一行都不跑；缺了才现场补（首次烘焙失败 / 换了基础镜像时仍可用）
        'if ! command -v aarch64-linux-gnu-gcc >/dev/null 2>&1; then',
        '  apt-get update -qq',
        '  apt-get install -y -qq --no-install-recommends gcc-aarch64-linux-gnu libc6-dev-arm64-cross pkg-config',
        'fi',
        'for t in "$@"; do',
        '  rustup target list --installed | grep -qx "$t" || rustup target add "$t"',
        'done',
        # 交叉链接的三件套缺一不可：linker（rustc 调它收尾）、CC（cc crate 编 ring 与 bundled sqlite）、
        # AR（cc crate 打包 .o）。CC_<triple> 用下划线形式是 cc crate 的约定，不是 cargo 的。
        'export CARGO_TARGET_AARCH64_UNKNOWN_LINUX_GNU_LINKER=aarch64-linux-gnu-gcc',
        'export CC_aarch64_unknown_linux_gnu=aarch64-linux-gnu-gcc',
        'export AR_aarch64_unknown_linux_gnu=aarch64-linux-gnu-ar',
        'export CFLAGS_aarch64_unknown_linux_gnu=-I/usr/aarch64-linux-gnu/include',
        # ring / libsqlite3-sys(bundled) 需要目标三元组的 pkg-config，否则退回宿主 .so 路径
        'export PKG_CONFIG_ALLOW_CROSS=1',
        'for t in "$@"; do',
        '  echo "==> cargo build --release --workspace -j $jobs --target $t"',
        '  cargo build --release --workspace -j "$jobs" --target "$t"',
        'done'
    ) -join "`n"
    Write-ContainerScript 'build-linux.sh' $buildLines

    # --platform 必须显式：本机 Docker Desktop 注册了 arm64 支持，缺省会去拉 arm64 镜像，
    # 于是"交叉编译"变成 qemu 仿真编译（慢一个量级，且交叉工具链装在了错误的架构上）。
    # registry 内容目录挂 named volume（不是整个 CARGO_HOME——那会盖掉镜像里的 cargo 可执行文件），
    # 于是换三轮目标也只下载一次。
    # `--platform linux/amd64` 必须显式：本机 Docker Desktop 注册了 arm64 支持，缺省会去拉 arm64
    # 镜像，于是"交叉编译"变成 qemu 仿真编译（慢一个量级，且交叉工具链装在了错误的架构上）。
    # env 必须排在镜像名**之前**（docker 的参数顺序是 run [flags] image [cmd] [args]，
    # 拼在尾部会被当成命令行的位置参数喂给容器）
    $envArgs = @('-e', 'CARGO_TERM_COLOR=always', '-e', 'CARGO_REGISTRIES_CRATES_IO_PROTOCOL=sparse')
    if ($CratesMirror) {
        # env → config 的映射由 cargo 自己完成：CRATES_IO → source.crates-io，RSROXY → source.rsproxy
        $envArgs += @('-e', 'CARGO_SOURCE_CRATES_IO_REPLACE_WITH=rsproxy',
            '-e', ("CARGO_SOURCE_RSPROXY_REGISTRY={0}" -f $CratesMirror))
    }
    $dockerArgs = @(
        'run', '--rm', '--platform', 'linux/amd64',
        '-v', ("{0}:/src" -f (Convert-MountPath $AxumDir)),
        '-v', ("{0}:/src/target" -f $LinuxVolume),
        '-v', ("{0}:/usr/local/cargo/registry" -f $RegVolume),
        '-v', ("{0}:/host:ro" -f (Convert-MountPath $LinuxTarget)),
        '-w', '/src'
    ) + $envArgs + @($BuilderImage, 'bash', '/host/build-linux.sh', "$Jobs") + $tripleList
    Invoke-Native 'docker' $dockerArgs 'Linux 容器构建'
}

# 取回产物：与编译**解耦**成同级分支，因为一次 Linux 交叉编译实测 x86_64 34m46s + aarch64 45m23s，
# 而打包/校验/冒烟这几步都可能因一个小错需要重跑——重跑不能被迫再付一小时重编的学费
# （`-SkipBuild` 走的就是这条路）。
# named volume 里的文件在 Windows 侧看不见，故用一个小容器把两个二进制复制到 .release-target 下。
# 构建期刻意**不**把 target 直接 bind 到 Windows 目录：cargo 的 target 树是几十万个小文件，
# 走 Docker Desktop 的 9p/gRPC-FUSE 会把编译拖成小时级；named volume 在 VM 内是 ext4，原生速度。
$extractLines = @(
    'set -euo pipefail',
    'triple="$1"; bin="/out/$triple/bin"',
    'rm -rf "/out/$triple"',
    'mkdir -p "$bin"',
    # 只取两个二进制。上一版这里写的是 `cp -a /tgt/$triple/release "$out"`，
    # 而 cp -a 在目标不存在时是"把源目录本身改名成目标"——于是 release/ 整棵树（含 build/ 与
    # deps/，几百 MB～GB 的小文件）被倒进 Windows bind mount，且落点少一层目录，
    # 下一步的 ls 直接判找不到产物（实测：两轮编译都 Finished 了，却卡在这里）
    'cp "/tgt/$triple/release/stepby-axum" "$bin/stepby-axum"',
    'cp "/tgt/$triple/release/migration" "$bin/migration"',
    'chmod 755 "$bin"/*',
    'ls -l "$bin"'
) -join "`n"

if ($needDocker) {
    Write-ContainerScript 'extract-linux.sh' $extractLines
    foreach ($t in $tripleList) {
        $getArgs = @(
            'run', '--rm', '--platform', 'linux/amd64',
            '-v', ("{0}:/tgt" -f $LinuxVolume),
            '-v', ("{0}:/out" -f (Convert-MountPath $LinuxTarget)),
            '-v', ("{0}:/host:ro" -f (Convert-MountPath $LinuxTarget)),
            $BuilderImage, 'bash', '/host/extract-linux.sh', $t
        )
        Invoke-Native 'docker' $getArgs "$t 产物取回"
    }
}

# ---------- 4. 打包 ----------
Write-Step "打包资产 → $OutDir"
if (-not (Test-Path $OutDir)) { New-Item -ItemType Directory -Path $OutDir | Out-Null }
$sw = [System.Diagnostics.Stopwatch]::StartNew()

# 清理上一轮同名资产：checksums 是按目录内容生成的，留着旧包会把已废弃的文件一起签进去
Get-ChildItem -Path $OutDir -Filter '*.tar.gz' -File -ErrorAction SilentlyContinue | Remove-Item -Force

function Write-AssetReadme([string]$Path) {
    # 刻意用 .NET 而不是 Set-Content -Encoding UTF8：PS 5.1 的 UTF8 带 BOM，
    # tar 包里的 README.md 头三个字节是 EF BB BF，编辑器打开会多出一个隐形字符。
    $text = $AssetReadme -replace '__TAG__', $Tag
    [System.IO.File]::WriteAllText($Path, $text, (New-Object System.Text.UTF8Encoding($false)))
}

function New-BackendPackage {
    param(
        [string]$TargetName,
        [string]$BinDir,
        [string]$Suffix,
        # Linux 档的归档必须由容器里的 GNU tar 产出：Windows 文件系统不携带可执行位，
        # 本机 tar 打出来的包解压后 bin/stepby-axum 是 0644，用户 ./bin/stepby-axum 直接
        # Permission denied——而 checksums 完全一致，最难发现的那类"看起来成功了"。
        [switch]$ViaContainer,
        [string]$StageRoot
    )

    if (-not (Test-Path $BinDir)) { Fail "找不到 $TargetName 产物目录：$BinDir" }
    $archive = Join-Path $OutDir "stepby-backend-$TargetName-$Tag.tar.gz"

    if ($ViaContainer) {
        $stage = Join-Path $StageRoot "stage-$TargetName"
        if (Test-Path $stage) { Remove-Item -Recurse -Force $stage }
        New-Item -ItemType Directory -Path (Join-Path $stage 'bin') | Out-Null
    } else {
        $stage = Join-Path $OutDir "stage-$TargetName"
        if (Test-Path $stage) { Remove-Item -Recurse -Force $stage }
        New-Item -ItemType Directory -Path (Join-Path $stage 'bin') | Out-Null
    }

    $exeSuffix = ''
    if ($Suffix) { $exeSuffix = $Suffix }
    foreach ($bin in @("stepby-axum$exeSuffix", "migration$exeSuffix")) {
        $src = Join-Path $BinDir $bin
        if (-not (Test-Path $src)) {
            Fail "$TargetName 缺二进制 $bin（构建宣称成功但产物不在 $BinDir——检查是否只建了 --lib 或 target 目录错配）"
        }
        Copy-Item $src (Join-Path $stage 'bin') -Force
    }
    Write-AssetReadme (Join-Path $stage 'README.md')

    if ($ViaContainer) {
        if (-not (Test-Path $LinuxDist)) { New-Item -ItemType Directory -Path $LinuxDist | Out-Null }
        # 交给容器的命令走文件（同 §3：PS 5.1 不转义 argv 里的双引号，中文还会经 ANSI 代码页转码）
        $pkgLines = @(
            'set -euo pipefail',
            'stage="$1"; out="$2"',
            'cd "$stage"',
            # 权限必须在容器里落定：Windows 文件系统不携带可执行位，本机 tar 会打出没有 x 位的
            # Linux 包（解压后 Permission denied，而 checksums 与 CI 版一致——最难发现的那类
            # "看起来成功了"）。bind mount 把宿主文件一律呈现为 0777，故 chmod 多半是 no-op：
            # bin 的 chmod 保持严格（失败必须中断，否则就是在发不可执行的包），README 尽力而为；
            # 真正的保证由下面"归档里至少两个 -rwx 条目"的断言给出。
            'chmod 755 bin/*',
            'chmod 644 README.md || true',
            'tar -C "$stage" -czf "$out" bin README.md',
            'xcount=$(tar -tzvf "$out" | grep -c "^-rwx" || true)',
            'test "$xcount" -ge 2 || { echo "[FATAL] exec-bit entries in archive: $xcount (need >= 2) -- package unusable"; exit 1; }',
            'tar -tzvf "$out"'
        ) -join "`n"
        Write-ContainerScript 'pkg-linux.sh' $pkgLines
        $cstage = "/work/stage-$TargetName"
        $cout = "/work/dist/stepby-backend-$TargetName-$Tag.tar.gz"
        Invoke-Native 'docker' @('run', '--rm', '--platform', 'linux/amd64',
            '-v', ("{0}:/work" -f (Convert-MountPath $StageRoot)),
            $Image, 'bash', '/work/pkg-linux.sh', $cstage, $cout) "$TargetName 容器内打包"
        $produced = Join-Path $LinuxDist "stepby-backend-$TargetName-$Tag.tar.gz"
        if (-not (Test-Path $produced)) { Fail "容器宣称打包成功但 $produced 不存在" }
        Move-Item -Force $produced $archive
        Remove-Item -Recurse -Force $stage
    } else {
        # -C 到 stage 目录再列 bin README.md：与 CI 的 `tar -C release -czf ... bin README.md` 同结构，
        # 归档根里不出现多余层级（用户解压后应当直接看到 bin/ 与 README.md）
        Invoke-Tar @('-C', $stage, '-czf', $archive, 'bin', 'README.md') $archive "$TargetName 打包"
        Remove-Item -Recurse -Force $stage
    }
    $sizeMB = [math]::Round((Get-Item $archive).Length / 1MB, 1)

    Write-Ok "stepby-backend-$TargetName-$Tag.tar.gz（$sizeMB MB）"
    return $archive
}

$made = @()

if ($Targets -contains 'windows-x86_64') {
    $relDir = Get-CargoTargetDir -ProfileDir 'release'
    $made += New-BackendPackage -TargetName 'windows-x86_64' -BinDir $relDir -Suffix '.exe'
}
if ($Targets -contains 'linux-x86_64') {
    $made += New-BackendPackage -TargetName 'linux-x86_64' -Suffix '' -ViaContainer `
        -StageRoot $LinuxTarget -BinDir (Join-Path $LinuxTarget 'x86_64-unknown-linux-gnu\bin')
}
if ($Targets -contains 'linux-aarch64') {
    $made += New-BackendPackage -TargetName 'linux-aarch64' -Suffix '' -ViaContainer `
        -StageRoot $LinuxTarget -BinDir (Join-Path $LinuxTarget 'aarch64-unknown-linux-gnu\bin')
}
if ($Targets -contains 'frontend') {
    $distDir = Join-Path $VueDir 'dist'
    if (-not (Test-Path (Join-Path $distDir 'index.html'))) {
        Fail "stepby-vue/dist/index.html 不存在——反代档没产出（build:prod 被跳过或失败）"
    }
    $archive = Join-Path $OutDir "stepby-frontend-$Tag.tar.gz"
    # 归档根为 dist/，与 CI 的 `tar -czf stepby-frontend-$TAG.tar.gz dist/`（cwd=stepby-vue）一致
    Invoke-Tar @('-C', $VueDir, '-czf', $archive, 'dist') $archive '前端打包'
    $sizeMB = [math]::Round((Get-Item $archive).Length / 1MB, 1)
    Write-Ok "stepby-frontend-$Tag.tar.gz（$sizeMB MB）"
    $made += $archive
}

# ---------- 5. checksums ----------
Write-Step '生成 checksums.txt（sha256sum 兼容格式）'
# 两个仓各自一份：CI 里 axum 的 checksums 只签 stepby-backend-*，vue 没有该文件。
# 这里给 vue 也补一份（只签前端包）——用户按 README 校验时不该遇到"没有校验和可对"。
foreach ($group in @(
        @{ Key = 'backend'; Repo = 'stepbylabs/stepby-axum'; Filter = 'stepby-backend-*.tar.gz' },
        @{ Key = 'frontend'; Repo = 'stepbylabs/stepby-vue'; Filter = 'stepby-frontend-*.tar.gz' })) {
    $files = @(Get-ChildItem -Path $OutDir -Filter $group.Filter -File -ErrorAction SilentlyContinue |
        Sort-Object Name)
    if ($files.Count -eq 0) { continue }
    $lines = @()
    foreach ($f in $files) {
        $hash = (Get-FileHash -Path $f.FullName -Algorithm SHA256).Hash.ToLowerInvariant()
        $lines += "$hash  $($f.Name)"
    }
    $cs = Join-Path $OutDir "checksums-$($group.Key).txt"
    # sha256sum 的行格式是「hash + 两个空格 + 文件名」，且 -c 在**文件所在目录**执行；
    # 上传后用户会 cd 进下载目录跑 `sha256sum -c checksums.txt`，所以只写基名不写路径。
    # 行尾必须是 LF：PS 5.1 的 Set-Content 写 CRLF，而 sha256sum 把行尾的 \r 算进**文件名**，
    # 于是用户侧报 `…tar.gz': No such file or directory` —— 内容、哈希、两个空格全对，
    # 只有行尾不对，属"校验和看起来正常却校验不了"那一类最难发现的缺陷
    # （round 9 收口验收时实测照出，正是发布前该由脚本自己判住的东西）。CI 侧
    # `sha256sum > checksums.txt` 天然 LF，所以这里对齐它。
    [System.IO.File]::WriteAllText($cs, (($lines -join "`n") + "`n"), (New-Object System.Text.ASCIIEncoding))
    if (@([System.IO.File]::ReadAllBytes($cs)) -contains 13) {
        Fail "checksums-$($group.Key).txt 里出现 CR 字节——sha256sum -c 会把 \\r 当作文件名的一部分"
    }
    # 自我验证：本机有 sha256sum（Git for Windows）就真跑一遍 -c，把"格式对"升级成"验得过"
    if (Get-Command 'sha256sum' -ErrorAction SilentlyContinue) {
        Push-Location $OutDir
        try { Invoke-Native 'sha256sum' @('-c', (Split-Path -Leaf $cs)) "checksums-$($group.Key) 自我验证" }
        finally { Pop-Location }
    } else {
        Write-Warn2 '本机没有 sha256sum，跳过校验和自我验证（发布前请在 Linux/macOS 上跑一次 sha256sum -c）'
    }
    Write-Ok "checksums-$($group.Key).txt（$($files.Count) 条）"
}

# ---------- 6. 冒烟（Windows 产物） ----------
if ($Smoke -and ($Targets -contains 'windows-x86_64')) {
    Write-Step '冒烟：零配置起服 → /health（version 必须为本版本）→ 嵌入 SPA → /captchaImage'
    # 变量名必须区别于脚本参数 $Smoke：PowerShell 变量名**大小写不敏感**，$smoke 就是 $Smoke，
    # 而 $Smoke 首次绑定时已被钉成 [switch]——给它赋字符串当场抛
    # 「无法将 System.String 类型的 …\smoke 值转换为 SwitchParameter」（round 6 实测：四个包与
    # checksums 都已产出，就死在这一行）。这类冲突只在 -Smoke 真正传进来时才现形，编译期与解析期都不报。
    $smokeDir = Join-Path $OutDir 'smoke'
    if (Test-Path $smokeDir) { Remove-Item -Recurse -Force $smokeDir }
    New-Item -ItemType Directory -Path $smokeDir | Out-Null
    $winPkg = Join-Path $OutDir "stepby-backend-windows-x86_64-$Tag.tar.gz"
    Invoke-Tar @('-xzf', $winPkg, '-C', $smokeDir) $winPkg '解包'

    $workdir = Join-Path $smokeDir 'run'
    New-Item -ItemType Directory -Path $workdir | Out-Null
    $exe = Join-Path $smokeDir 'bin\stepby-axum.exe'
    $log = Join-Path $smokeDir 'server.log'

    # 「先证明测的是谁」有两层，缺一不可：
    # ① 端口**不钉死 8080**。本机长期跑着一个 :8080 的后端（e2e 的前提就是它；本轮实测占用者是
    #    target\debug\stepby-axum.exe——另一棵树编出来的产物）。钉死端口等于把判据和环境耦合：
    #    要么假失败，要么更糟——对着别人的服务断言版本号还报绿。所以挑一个当前空闲的高端口，
    #    显式经 SERVER_PORT 交给被测进程（该 env 优先级高于 config.toml，见 settings.rs:2873）。
    # ② 起服后仍断言"监听者就是本次进程"——空闲端口在等待期间被别人抢走，也要抓到而不是洗成通过。
    # （AGENTS.md 测试门禁全景第①条与第④条同形之坑）
    $smokePort = 0
    foreach ($cand in 18080..18099) {
        if (@(Get-NetTCPConnection -LocalPort $cand -State Listen -ErrorAction SilentlyContinue).Count -eq 0) {
            $smokePort = $cand
            break
        }
    }
    if ($smokePort -eq 0) { Fail '18080..18099 全部被监听——冒烟需要一个空闲端口，请停掉占用者后重跑' }
    Write-Ok "冒烟端口 $smokePort 当前空闲（不依赖 :8080 是否被别的构建占用）"
    $base = "http://127.0.0.1:$smokePort"
    $env:SERVER_PORT = "$smokePort"

    $p = Start-Process -FilePath $exe -WorkingDirectory $workdir -RedirectStandardOutput $log `
        -RedirectStandardError "$log.err" -PassThru -WindowStyle Hidden

    try {
        $up = $false
        for ($i = 0; $i -lt 30; $i++) {
            Start-Sleep -Seconds 1
            try {
                $h = Invoke-RestMethod -Uri "$base/health" -TimeoutSec 3
                $up = $true
                break
            } catch { }
        }
        if (-not $up) { Fail "服务 30s 内未就绪，日志：`n$(Get-Content $log -Tail 40 -ErrorAction SilentlyContinue)" }

        # 应答方必须就是刚起的那个进程（端口在等待期间被别人抢走也要抓到，不能只判"有人答了"）
        $own = @(Get-NetTCPConnection -LocalPort $smokePort -State Listen -ErrorAction SilentlyContinue |
            ForEach-Object { $_.OwningProcess } | Sort-Object -Unique)
        if (-not ($own -contains $p.Id)) {
            Fail ":$smokePort 的监听进程是 PID $($own -join ',')，不是本次冒烟启动的 $($p.Id) —— 判据作废"
        }
        Write-Ok "监听者 = 本次启动的进程 PID $($p.Id)（:$smokePort）"

        # /health 的响应是 `AjaxResult<HealthStatus>` ⇒ status/version/db 在 **data 之下**
        # （handler/health.rs:72 返回 AjaxResult::success(core_status)）。顶层取会静默拿到 $null，
        # 于是判据变成"空串 != 0.3.0"——round 7 实测：服务真的起来了、监听者也对，却报
        # `version = ''`。这类"取错嵌套层"的判据比缺检查更糟，因为它把一次正常交付读成缺陷。
        # 对照：/captchaImage 的 CaptchaResult 字段**刻意在顶层**（auth_handler.rs:31 注释写明
        # "对齐前端 CaptchaInfoResult extends AjaxResult"），所以下面 $cap.captchaEnabled 不嵌套。
        $ver = $h.data.version
        $st = $h.data.status
        if ($ver -ne $SemVer) {
            Fail "/health data.version = '$ver'，期望 '$SemVer' —— 产物自报的版本与 tag 不符，这份包不能发（原始响应：$($h | ConvertTo-Json -Compress -Depth 5)）"
        }
        if ($st -ne 'UP') { Fail "/health data.status = '$st'，期望 UP" }
        Write-Ok "/health：status=$st version=$ver db=$($h.data.db) redis=$($h.data.redis)"

        $spa = Invoke-WebRequest -Uri "$base/" -UseBasicParsing -TimeoutSec 10
        if ($spa.StatusCode -ne 200 -or $spa.Headers['Content-Type'] -notmatch 'text/html') {
            Fail "GET / 不是 200 text/html（实际 $($spa.StatusCode) $($spa.Headers['Content-Type'])）—— 嵌入前端不可用"
        }
        Write-Ok 'GET /：200 text/html（嵌入 SPA 可用）'

        $cap = Invoke-RestMethod -Uri "$base/captchaImage" -TimeoutSec 10
        if ($cap.captchaEnabled -ne $true) { Fail '/captchaImage 的 captchaEnabled 不为 true（产物默认安全态被改动）' }
        Write-Ok '/captchaImage：captchaEnabled=true'
    } finally {
        # SERVER_PORT 必须**删除**而不是置空：置成空串后 std::env::var 仍返回 Ok("")，
        # 而纯 env 构造路径（settings.rs:3078）对解析失败是 map_err(...)? 直接让服务起不来，
        # 泄漏给后面的 Linux 冒烟或任何一次 cargo/服务调用都是一个"看起来与本次改动无关"的怪失败。
        Remove-Item Env:SERVER_PORT -ErrorAction SilentlyContinue
        # 刻意用 Stop-Process 而不走优雅关停：冒烟要验的是"起得来、答得出"，
        # 关停路径本身由集成测试覆盖；这里超时就必须留痕而不是卡住整个打包流程。
        # taskkill 的 stderr（进程已退出时必有）不能带 2>&1 进管道——Stop 下会抛成
        # NativeCommandError，把一个"已经停掉了"的事实报成失败。
        $ErrorActionPreference = 'SilentlyContinue'
        & taskkill /PID $p.Id /T /F 2>&1 | Out-Null
        $ErrorActionPreference = 'Stop'
        Start-Sleep -Seconds 2
    }
    Remove-Item -Recurse -Force $smokeDir -ErrorAction SilentlyContinue
}

# Linux 两档各自跑一遍容器内冒烟（与 CI 的 smoke job 同判据）。
# aarch64 档走 --platform linux/arm64 的仿真执行：本机唯一能拿到"这份交叉产物真的起得来"的途径，
# 缺 binfmt 时 docker 直接报错退出（响亮失败，不会被读成"测过了"）。
if ($Smoke) {
    if ($Targets -contains 'linux-x86_64') {
        Invoke-LinuxSmoke -Platform 'linux/amd64' -Image $BuilderImage -Triple 'x86_64-unknown-linux-gnu' -TargetName 'linux-x86_64'
    }
    if ($Targets -contains 'linux-aarch64') {
        # 仿真档换成带 glibc 的 arm64 基础镜像：builder 镜像只有 amd64 一份，
        # 而这里要验的是"目标机的 libc 能不能装载这份二进制"，用一个干净的 arm64 Debian 更贴近用户环境。
        # 顺带它就是本批修复的天然试验台：debian:bookworm-slim 实测 `dpkg -l ca-certificates` 为 un、
        # /etc/ssl/certs 不存在 ⇒ v0.3.0 之前的产物在这上面启动即 panic（冒烟日志原样取证）。
        Invoke-LinuxSmoke -Platform 'linux/arm64' -Image 'debian:bookworm-slim' `
            -Triple 'aarch64-unknown-linux-gnu' -TargetName 'linux-aarch64' -ExpectRoots 'bundled'
    }
}

$sw.Stop()

# ---------- 7. 汇总 / 可选上传 ----------
Write-Step "完成，用时 $([math]::Round($sw.Elapsed.TotalSeconds, 1))s"
# 汇总数由目录内容**导出**并与构建返回值对账，而不是各自打印：两个数不等说明
# 要么有包没落进资产目录，要么目录里混进了上一轮的旧包（打包开头会清 *.tar.gz，
# 但 -Targets 收窄时不会清掉未参与本轮的档），那时必须响亮失败而不是照发不误。
$assetCount = @(Get-ChildItem -Path $OutDir -Filter '*.tar.gz' -File).Count
if ($made.Count -ne $assetCount) {
    Fail "资产数对账不一致：本轮产出 $($made.Count) 个，目录里实际 $assetCount 个 —— 逐条核对 $OutDir 后再发布"
}
Write-Host "    资产：$assetCount 个包" -ForegroundColor Green

Get-ChildItem -Path $OutDir -File | ForEach-Object {
    Write-Host ("      {0}  ({1} MB)" -f $_.Name, [math]::Round($_.Length / 1MB, 1))
}

if ($Upload) {
    # `gh release upload` 没有改名能力，而 `checksums.txt` 这个资产名是对外契约（README 让用户
    # cd 进下载目录跑 `sha256sum -c checksums.txt`）。所以先按仓建暂存目录，把该仓资产与
    # 改名后的校验和放进去，再整目录上传。本地 OutDir 仍保留按组命名的两份——两个仓的
    # checksums.txt 各签各的包，内容不同，不能同放一个目录。
    foreach ($pair in @(
            @{ Key = 'backend'; Repo = 'stepbylabs/stepby-axum'; Filter = 'stepby-backend-*.tar.gz' },
            @{ Key = 'frontend'; Repo = 'stepbylabs/stepby-vue'; Filter = 'stepby-frontend-*.tar.gz' })) {
        $csLocal = Join-Path $OutDir "checksums-$($pair.Key).txt"
        if (-not (Test-Path $csLocal)) { Fail "$($pair.Repo)：缺少 $csLocal——校验和是资产契约的一部分，不能无校验和上传" }

        # 校验和清单与目录内容必须双向对账：漏签的包传出去用户无从校验，而清单里指向不存在的
        # 文件会让 `sha256sum -c` 在用户侧报 NO FILE——两者都是"上传成功了"但契约已破。
        $listed = @()
        foreach ($line in @(Get-Content $csLocal | Where-Object { $_ -match '\S' })) {
            if ($line -notmatch '^([0-9a-f]{64})  (\S+)$') {
                Fail "$($pair.Repo)：checksums 行格式不合 sha256sum 契约（期望「64 位小写 hash + 两个空格 + 基名」）：`n    $line"
            }
            $listed += $Matches[2]
            if (-not (Test-Path -LiteralPath (Join-Path $OutDir $Matches[2]))) {
                Fail "$($pair.Repo)：checksums 里的 $($Matches[2]) 在资产目录中不存在"
            }
        }
        $onDisk = @(Get-ChildItem -Path $OutDir -Filter $pair.Filter -File -ErrorAction SilentlyContinue |
            ForEach-Object { $_.Name })
        $unsigned = @($onDisk | Where-Object { $listed -notcontains $_ })
        if ($unsigned.Count -gt 0) {
            Fail "$($pair.Repo)：资产目录里有未签入校验和的包：$($unsigned -join ', ')——上一轮残留（-Tag 变更后同名旧包不会被覆盖），先清理再上传"
        }

        $stage = Join-Path $OutDir "upload-$($pair.Key)"
        if (Test-Path $stage) { Remove-Item -Recurse -Force $stage }
        New-Item -ItemType Directory -Path $stage | Out-Null
        foreach ($name in $listed) { Copy-Item -LiteralPath (Join-Path $OutDir $name) -Destination $stage }
        Copy-Item -LiteralPath $csLocal -Destination (Join-Path $stage 'checksums.txt')

        $files = @(Get-ChildItem -Path $stage -File | ForEach-Object { $_.FullName })
        Write-Step "gh release upload $Tag → $($pair.Repo)（--clobber，$($files.Count) 个资产）"
        Invoke-Native 'gh' (@('release', 'upload', $Tag) + $files + @('-R', $pair.Repo, '--clobber')) '资产上传'
        Write-Ok "$($pair.Repo) 已挂 $($files.Count) 个资产（校验和以契约名 checksums.txt 上传）"
    }
    Write-Host "`n上传完成。校验：gh release view $Tag -R stepbylabs/stepby-axum --json assets" -ForegroundColor Green
} else {
    Write-Host @'
资产已就绪（未上传）。发布步骤见 docs/RELEASE-PACKAGING.md：
  gh release create <tag> --repo stepbylabs/stepby-axum --title "Stepby <tag>" --notes-file CHANGELOG.md
  powershell -File scripts/package-release.ps1 -Tag <tag> -SkipBuild -Upload
'@ -ForegroundColor Green
}
