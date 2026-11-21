<#
.SYNOPSIS
    Stepby 双仓联动构建编排（前端 → 后端一体化产物）。

.DESCRIPTION
    契约来源（改这里的顺序前先看这三处）：
      - docs/DECOUPLED-ARCHITECTURE.md：本脚本是"双仓联动构建编排"，仅集成开发/嵌入式
        发布场景使用；两仓独立部署（前端交给 nginx 镜像）时不需要它。
      - stepby-axum/build.rs：编译期强制要求 frontend-dist/ 与其下的 index.html 存在，
        缺失时 panic 并提示执行本脚本。
      - stepby-vue/tests/e2e/RUN-RECIPE.md §3.8：embedded 与 prod 是两种**都合法**的
        部署形态（反向代理去前缀 vs 同源直出），不是"其中一个坏了"。

    为什么是这个顺序（build:embedded → 拷 frontend-dist → build:prod → cargo build）：
      1. `build:embedded` 用 .env.embedded（VITE_APP_BASE_API=''），产物要交给 rust-embed
         在**编译期**打进后端二进制 ⇒ 必须先落到 stepby-axum/frontend-dist/；
      2. 紧接着 `build:prod` 会**覆盖** stepby-vue/dist（baseURL=/prod-api，给 nginx 镜像
         和反代部署用）。先拷走嵌入档、再生成反代档，两个产物都留下且互不污染；
         反过来的话 frontend-dist 里会混进 /prod-api 版前端，浏览器直达后端时全部 404。
      3. `cargo build` 最后跑：rust-embed 扫的是 frontend-dist，必须在它变化之后编译。

    幂等与"不留旧包"：拷贝是**镜像**语义（先清空目标再复制）。带 hash 的 chunk 名字每轮
    都变，只覆盖不删除会让旧 hash 文件堆积在 frontend-dist 里被 rust-embed 一并嵌进二进制
    （体积无谓增大，且排查"线上到底是哪版前端"时看到一堆早已不存在的文件）。

.PARAMETER Release
    后端走 `cargo build --release`（默认 debug，迭代快）。

.PARAMETER Jobs
    传给 cargo 的 -j。默认 4：本机 20 核 / 16GB 内存下，缺省并行度会在链接阶段 OOM
    （表现为 E0463/E0786 一类的**级联假错误**，不是代码问题）。CI/大内存机器可给 0（不限）。

.PARAMETER SkipFrontend
    只重建后端（frontend-dist 已经是最新时用，省掉两趟 vite 构建）。

.PARAMETER SkipBackend
    只重建前端产物（前端改动后给 e2e 准备静态资源时用）。

.PARAMETER ForceInstall
    即使 node_modules 已存在也重跑 pnpm install。

.EXAMPLE
    powershell -File scripts/build-all.ps1
    powershell -File scripts/build-all.ps1 -Release -Jobs 0
    powershell -File scripts/build-all.ps1 -SkipFrontend

.NOTES
    兼容 Windows PowerShell 5.1（build.rs 的提示语就是 `powershell -File …`）：
    不使用 `&&`、三元运算符、`??` 等 7.x 才有的语法。
#>
[CmdletBinding()]
param(
    [switch]$Release,
    [int]$Jobs = 4,
    [switch]$SkipFrontend,
    [switch]$SkipBackend,
    [switch]$ForceInstall
)

$ErrorActionPreference = 'Stop'
$ProgressPreference = 'Continue'

# 输出编码：Windows PowerShell 5.1 的控制台/管道默认按 OEM 代码页(GBK)编码，本脚本的中文步骤名
# 重定向到日志文件时就成乱码（实测 _build_all.log 里 `==> 前置检查` 变成 mojibake，且 grep 把整个
# 日志判成二进制——CI 上"看日志找失败原因"这条就废了）。这里显式把输出流钉成 UTF-8。
try {
    [Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false)
    $OutputEncoding = New-Object System.Text.UTF8Encoding($false)
} catch {
    # 非交互宿主（如某些 CI runner）拿不到 Console，忽略即可：脚本逻辑不依赖它
}

function Write-Step([string]$m) { Write-Host "`n==> $m" -ForegroundColor Cyan }
function Write-Ok([string]$m)   { Write-Host "    ok  $m" -ForegroundColor Green }
function Fail([string]$m) {
    Write-Host "[FATAL] $m" -ForegroundColor Red
    exit 1
}

# 原生命令（pnpm/cargo）的退出码不受 $ErrorActionPreference 管，必须逐条判
function Invoke-Native([string]$exe, [string[]]$args_, [string]$what) {
    & $exe @args_
    if ($LASTEXITCODE -ne 0) { Fail "$what 失败（$exe 退出码 $LASTEXITCODE）" }
}

$Root = Split-Path -Parent $PSScriptRoot
$VueDir = Join-Path $Root 'stepby-vue'
$AxumDir = Join-Path $Root 'stepby-axum'
$DistDir = Join-Path $VueDir 'dist'
$FrontendDist = Join-Path $AxumDir 'frontend-dist'

Write-Step '前置检查'
foreach ($d in @($VueDir, $AxumDir)) {
    if (-not (Test-Path $d)) { Fail "目录不存在：$d（本脚本假设三仓并列在同一根目录下）" }
}
if (-not (Test-Path (Join-Path $VueDir 'package.json'))) { Fail "缺少 $VueDir/package.json" }
if (-not (Test-Path (Join-Path $AxumDir 'Cargo.toml')))  { Fail "缺少 $AxumDir/Cargo.toml" }
# .env.embedded 缺失时 vite 只是"读不到变量"，构建**照样成功**，产物里 baseURL 变成
# undefined —— 这类静默失配只有在这里挡住才不会一路带到运行时。
$embeddedEnv = Join-Path $VueDir '.env.embedded'
if (-not $SkipFrontend -and -not (Test-Path $embeddedEnv)) {
    Fail "缺少 stepby-vue/.env.embedded：build:embedded 会静默产出 VITE_APP_BASE_API=undefined 的包（嵌入形态请求全打到 undefined/…）"
}
# b232：只验"文件存在"挡不住内容被改坏——把 VITE_APP_BASE_API 改成 '/prod-api'（或整行删掉）
# 时构建照样成功，但嵌入产物被 rust-embed 挂在根路径、请求却多了前缀，运行时全 404。
# 这里验的是那条**契约行**仍在且仍是空基址（允许空格/单双引号差异，不允许非空值）。
# b232-B2：只验"存在一行空基址"仍可被后置重复键绕过——dotenv 后写胜出，
# `VITE_APP_BASE_API=''` 之后再写一行 `='/prod-api'` 时正则仍 PASS 但生效值是后者。
# 改为取**最后一个**赋值行（= 实际生效值）判空；同时禁止重复定义（多写本身就是隐患）。
if (-not $SkipFrontend) {
    $envText = Get-Content -Raw -LiteralPath $embeddedEnv
    # 逐行收集所有 VITE_APP_BASE_API 赋值（跳过注释行），dotenv 语义以最后一条为准
    $baseApiLines = @(
        [regex]::Matches($envText, '(?m)^\s*VITE_APP_BASE_API\s*=\s*(.+?)\s*$') |
            ForEach-Object { $_.Groups[1].Value.Trim() }
    )
    if ($baseApiLines.Count -eq 0) {
        Fail "stepby-vue/.env.embedded 缺少 VITE_APP_BASE_API 契约行：嵌入形态会产出 baseURL=undefined 的包"
    }
    if ($baseApiLines.Count -gt 1) {
        Fail "stepby-vue/.env.embedded 的 VITE_APP_BASE_API 定义了 $($baseApiLines.Count) 次：dotenv 后写胜出，重复定义易让生效值漂移，请只保留一条"
    }
    # 生效值必须恰好是空基址（两个单引号或双引号），'/prod-api' 等非空前缀一律拒绝
    $effectiveBaseApi = $baseApiLines[-1]
    if ($effectiveBaseApi -ne "''" -and $effectiveBaseApi -ne '""') {
        Fail "stepby-vue/.env.embedded 的 VITE_APP_BASE_API 必须是空基址（'' 或 \"\"），实测为 '$effectiveBaseApi'：嵌入形态由后端挂在根路径，非空前缀会让所有 API 请求 404"
    }
}
foreach ($tool in @('node', 'pnpm')) {
    if (-not (Get-Command $tool -ErrorAction SilentlyContinue)) { Fail "PATH 里找不到 $tool" }
}
if (-not $SkipBackend -and -not (Get-Command 'cargo' -ErrorAction SilentlyContinue)) {
    Fail "PATH 里找不到 cargo"
}

foreach ($kv in @(@('node', (node -v)), @('pnpm', (pnpm -v)))) {
    Write-Ok "$($kv[0]) $($kv[1])"
}

$sw = [System.Diagnostics.Stopwatch]::StartNew()

# ---------- 1. 依赖 ----------
if (-not $SkipFrontend) {
    $nodeModules = Join-Path $VueDir 'node_modules'
    if ($ForceInstall -or -not (Test-Path $nodeModules)) {
        Write-Step 'pnpm install --frozen-lockfile'
        Push-Location $VueDir
        try { Invoke-Native 'pnpm' @('install', '--frozen-lockfile') '依赖安装' }
        finally { Pop-Location }
        Write-Ok '依赖就绪'
    } else {
        Write-Step 'pnpm install（跳过：node_modules 已存在；要强制重装加 -ForceInstall）'
    }

    # ---------- 2. 嵌入档前端产物 ----------
    Write-Step 'pnpm run build:embedded（baseURL=空，交给 rust-embed 打进后端）'
    Push-Location $VueDir
    try { Invoke-Native 'pnpm' @('run', 'build:embedded') '嵌入档构建' }
    finally { Pop-Location }
    if (-not (Test-Path (Join-Path $DistDir 'index.html'))) {
        Fail "构建宣称成功但 $DistDir/index.html 不存在"
    }
    Write-Ok "dist 就绪（$((Get-ChildItem $DistDir -Recurse -File).Count) 个文件）"

    # ---------- 3. 镜像复制到 frontend-dist ----------
    Write-Step "复制 dist -> frontend-dist（镜像语义：先清空，旧 hash 文件不残留）"
    if (Test-Path $FrontendDist) {
        # 只清**内容**，保留目录本身：删除目录再重建会在其他进程持有句柄时失败，
        # 且 build.rs 检查的就是这个目录存在。
        Get-ChildItem -Path $FrontendDist -Force | Remove-Item -Recurse -Force
    } else {
        New-Item -ItemType Directory -Path $FrontendDist | Out-Null
    }
    Copy-Item -Path (Join-Path $DistDir '*') -Destination $FrontendDist -Recurse -Force
    if (-not (Test-Path (Join-Path $FrontendDist 'index.html'))) {
        Fail "frontend-dist/index.html 不存在 —— 后端 build.rs 会直接 panic，先修这里"
    }
    $srcCount = (Get-ChildItem $DistDir -Recurse -File).Count
    $dstCount = (Get-ChildItem $FrontendDist -Recurse -File).Count
    if ($srcCount -ne $dstCount) {
        Fail "复制后文件数不一致：dist=$srcCount frontend-dist=$dstCount（复制被中断或句柄占用）"
    }
    Write-Ok "frontend-dist 就绪（$dstCount 个文件，与 dist 一致）"

    # ---------- 4. 反代档前端产物（会覆盖 dist）----------
    Write-Step 'pnpm run build:prod（baseURL=/prod-api，给 nginx 镜像/反代部署）'
    Push-Location $VueDir
    try { Invoke-Native 'pnpm' @('run', 'build:prod') '反代档构建' }
    finally { Pop-Location }
    if (-not (Test-Path (Join-Path $DistDir 'index.html'))) {
        Fail "构建宣称成功但 $DistDir/index.html 不存在"
    }
    Write-Ok 'dist 已切换为反代档（嵌入档已在 frontend-dist 里，互不影响）'
}

# ---------- 5. 后端 ----------
if (-not $SkipBackend) {
    Write-Step "cargo build$(if ($Release) { ' --release' })"
    Push-Location $AxumDir
    try {
        $cargoArgs = @('build')
        if ($Release) { $cargoArgs += '--release' }
        if ($Jobs -gt 0) { $cargoArgs += @('-j', "$Jobs") }
        Invoke-Native 'cargo' $cargoArgs '后端构建'
    } finally { Pop-Location }

    $profile = if ($Release) { 'release' } else { 'debug' }
    # 产物目录必须按 cargo **实际生效**的 target dir 找：CARGO_TARGET_DIR 优先，其次
    # .cargo/config.toml 的 build.target-dir，最后才退回 crate 里的 target/。
    # 实测坑：用 CARGO_TARGET_DIR 复用预热缓存跑 -Release 时，构建真的成功
    # （Finished release profile in 27m 27s），脚本却因死盯 $AxumDir/target 报
    # "找不到产物" 并以 FATAL 退出——把一个成功的构建判成失败，比不判更糟。
    $targetDir = $env:CARGO_TARGET_DIR
    if (-not $targetDir) {
        $cargoCfg = Join-Path $AxumDir '.cargo\config.toml'
        if (Test-Path $cargoCfg) {
            $m = Select-String -Path $cargoCfg -Pattern '^\s*target-dir\s*=\s*"([^"]+)"' | Select-Object -Last 1
            if ($m) {
                $td = $m.Matches[0].Groups[1].Value
                $targetDir = if ([IO.Path]::IsPathRooted($td)) { $td } else { (Resolve-Path (Join-Path $AxumDir $td)).Path }
            }
        }
    }
    if (-not $targetDir) { $targetDir = Join-Path $AxumDir 'target' }
    $exe = Join-Path $targetDir "$profile\stepby-axum.exe"
    if (-not (Test-Path $exe)) {
        # Linux/macOS 下没有 .exe：cargo 的产物名不带后缀，这里两种都认一次
        $exeNoExt = Join-Path $targetDir "$profile/stepby-axum"
        if (-not (Test-Path $exeNoExt)) { Fail "构建成功但找不到 $profile 档产物（$targetDir/$profile/stepby-axum[.exe]）" }
        $exe = $exeNoExt
    }
    $sizeMB = [math]::Round((Get-Item $exe).Length / 1MB, 1)
    Write-Ok "后端产物：$exe（$sizeMB MB，含嵌入前端）"
    $mig = Join-Path $targetDir "$profile\migration.exe"
    if (Test-Path $mig) { Write-Ok "迁移工具：$mig" }
}

$sw.Stop()
Write-Step "完成，用时 $([math]::Round($sw.Elapsed.TotalSeconds, 1))s"
Write-Host @'
产物位置：
  stepby-axum/frontend-dist/   嵌入档（已编进后端二进制）
  stepby-vue/dist/             反代档（nginx 镜像 / 静态托管用）
'@ -ForegroundColor Green
