# 原生 Windows 发布：自包含绿色目录（0.4.0-preview 的未打包形态）
#
# 为什么不是单文件：WinUI 3（Windows App SDK）不支持把 exe 打成单文件自解包，
# 依赖的原生 DLL 必须留在目录里。所以发布物 = 一个可整目录拷走的文件夹。
#
# 为什么用 VS 的 MSBuild 而不是 `dotnet publish`：`dotnet publish -r win-x64` 会触发
# MrtCore 的 PRI 生成，它依赖 VS 才装的 Microsoft.Build.AppxPackage.dll；dotnet SDK
# 里没有这个任务，会报 MSB4062。VS MSBuild 的 -t:Publish 能过。
#
# 用法：
#   pwsh -File app/windows/publish.ps1                 # 输出 app/windows/dist/win-x64
#   pwsh -File app/windows/publish.ps1 -OutDir D:/out  # 指定输出
#
# 前置：app/core/target/release/nf_app_core.dll 已构建（cd app/core; cargo build --release --offline）

param(
    [string]$OutDir = "",
    # 自包含：WinUI 3 未打包形态目前启动即崩（0xC000027B / Microsoft.UI.Xaml.dll），
    # 保留开关但默认关；默认发框架依赖形态（目标机需已装 Windows App Runtime 1.7）。
    [switch]$SelfContained
)

$ErrorActionPreference = "Stop"
$repo = (Resolve-Path (Join-Path $PSScriptRoot "../..")).Path
$proj = Join-Path $repo "app/windows/src/NFStudio.App/NFStudio.App.csproj"
$coreDll = Join-Path $repo "app/core/target/release/nf_app_core.dll"
if (-not $OutDir) { $OutDir = Join-Path $repo "app/windows/dist/win-x64" }

if (-not (Test-Path $coreDll)) {
    throw "缺少 $coreDll；先 cd app/core 跑 cargo build --release --offline"
}

$msbuild = $null
$vswhere = Join-Path ${env:ProgramFiles(x86)} "Microsoft Visual Studio/Installer/vswhere.exe"
if (Test-Path $vswhere) {
    $vsPath = & $vswhere -latest -products * -requires Microsoft.Component.MSBuild -property installationPath
    if ($vsPath) {
        $candidate = Join-Path $vsPath "MSBuild/Current/Bin/MSBuild.exe"
        if (Test-Path $candidate) { $msbuild = $candidate }
    }
}
if (-not $msbuild) {
    $fallback = "C:/Program Files/Microsoft Visual Studio/2022/Community/MSBuild/Current/Bin/MSBuild.exe"
    if (Test-Path $fallback) { $msbuild = $fallback }
}
if (-not $msbuild) { throw "找不到 MSBuild.exe（需要 Visual Studio 的 MSBuild，不是 dotnet build）" }

if (Test-Path $OutDir) { Remove-Item $OutDir -Recurse -Force }
New-Item -ItemType Directory -Path $OutDir -Force | Out-Null

$selfContainedArg = if ($SelfContained) { "true" } else { "false" }
& $msbuild $proj -t:Publish `
    -p:Configuration=Release `
    -p:Platform=x64 `
    -p:RuntimeIdentifier=win-x64 `
    -p:SelfContained=$selfContainedArg `
    -p:WindowsAppSDKSelfContained=$selfContainedArg `
    -p:AppxGeneratePriEnabled=true `
    -p:DebugType=none `
    -p:PublishDir="$OutDir/" `
    -nologo -v:minimal
if ($LASTEXITCODE -ne 0) { throw "MSBuild Publish 失败（exit $LASTEXITCODE）" }

# Publish 目标不会跑 AfterBuild 里的 CopyCoreNative，这里补一次
Copy-Item $coreDll (Join-Path $OutDir "nf_app_core.dll") -Force

# 编译后的 XAML（.xbf）只在 bin 里有，publish 不会带；缺了就是启动即崩（stowed exception）
$binDir = Join-Path $repo "app/windows/src/NFStudio.App/bin/x64/Release/net8.0-windows10.0.19041.0/win-x64"
Get-ChildItem $binDir -Filter *.xbf -File | Copy-Item -Destination $OutDir -Force
$binPages = Join-Path $binDir "Pages"
if (Test-Path $binPages) {
    New-Item -ItemType Directory -Path (Join-Path $OutDir "Pages") -Force | Out-Null
    Get-ChildItem $binPages -Filter *.xbf -File | Copy-Item -Destination (Join-Path $OutDir "Pages") -Force
}

$files = Get-ChildItem $OutDir -Recurse -File
$size = ($files | Measure-Object -Property Length -Sum).Sum
Write-Host ("发布目录：{0}" -f $OutDir)
Write-Host ("文件 {0} 个，合计 {1:N1} MB" -f $files.Count, ($size / 1MB))
Write-Host ("入口：{0}" -f (Join-Path $OutDir "NFStudio.App.exe"))
