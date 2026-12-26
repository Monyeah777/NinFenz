# Native Windows publish: framework-dependent green directory (0.4.0-preview).
#
# Why not single-file: WinUI 3 / Windows App SDK cannot self-extract into one exe;
# native DLLs must stay next to the app.
#
# Why VS MSBuild instead of `dotnet publish`: `dotnet publish -r win-x64` triggers
# MrtCore PRI generation, which needs Microsoft.Build.AppxPackage.dll from VS and
# fails with MSB4062 in the plain dotnet SDK. VS MSBuild -t:Publish works.
#
# Usage:
#   powershell -File app/windows/publish.ps1                 # output app/windows/dist/win-x64
#   powershell -File app/windows/publish.ps1 -OutDir D:/out  # custom output
#
# Prerequisite: app/core/target/release/nf_app_core.dll is built
#   (cd app/core; cargo build --release --offline)

param(
    [string]$OutDir = "",
    # Self-contained is kept as a switch but OFF by default: WinUI 3 unpackaged
    # self-contained currently crashes on startup (0xC000027B / Microsoft.UI.Xaml.dll).
    # Default output is framework-dependent; target needs Windows App Runtime 1.7.
    [switch]$SelfContained
)

$ErrorActionPreference = "Stop"
$repo = (Resolve-Path (Join-Path $PSScriptRoot "../..")).Path
$proj = Join-Path $repo "app/windows/src/NFStudio.App/NFStudio.App.csproj"
$coreDll = Join-Path $repo "app/core/target/release/nf_app_core.dll"
if (-not $OutDir) { $OutDir = Join-Path $repo "app/windows/dist/win-x64" }

if (-not (Test-Path $coreDll)) {
    throw "missing $coreDll; run: cd app/core && cargo build --release --offline"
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
if (-not $msbuild) { throw "MSBuild.exe not found (need Visual Studio MSBuild, not dotnet build)" }

$finalOutDir = $OutDir
$OutDir = Join-Path (Split-Path $OutDir) ("win-x64.staging-" + [guid]::NewGuid().ToString("N"))
New-Item -ItemType Directory -Path $OutDir -Force | Out-Null

$selfContainedArg = "false"
if ($SelfContained) { $selfContainedArg = "true" }
& $msbuild $proj -t:Publish -restore `
    -p:Configuration=Release `
    -p:Platform=x64 `
    -p:RuntimeIdentifier=win-x64 `
    -p:SelfContained=$selfContainedArg `
    -p:WindowsAppSDKSelfContained=$selfContainedArg `
    -p:AppxGeneratePriEnabled=true `
    -p:DebugType=none `
    -p:PublishDir="$OutDir/" `
    -nologo -v:minimal
if ($LASTEXITCODE -ne 0) { throw "MSBuild Publish failed (exit $LASTEXITCODE)" }

# The Publish target does not run AfterBuild CopyCoreNative; copy it here.
Copy-Item $coreDll (Join-Path $OutDir "nf_app_core.dll") -Force

# Compiled XAML (.xbf) lives only in bin; without it the app crashes on startup (stowed exception).
$binDir = Join-Path $repo "app/windows/src/NFStudio.App/bin/x64/Release/net8.0-windows10.0.19041.0/win-x64"
# Keep MRT Core's compiled language catalog beside the executable in unpackaged builds.
$pri = Join-Path $binDir "NFStudio.App.pri"
if (!(Test-Path -LiteralPath $pri -PathType Leaf) -or (Get-Item -LiteralPath $pri).Length -eq 0) {
    throw "Missing or empty NFStudio.App.pri; localized resources are required"
}
Copy-Item -LiteralPath $pri -Destination $OutDir -Force
Get-ChildItem $binDir -Filter *.xbf -File | Copy-Item -Destination $OutDir -Force
# Nested WinUI controls are loaded on demand. Check names, not only page counts.
$controls = Join-Path $OutDir "Controls"
New-Item -Type Directory -Path $controls -Force | Out-Null
Get-ChildItem (Join-Path $PSScriptRoot "src/NFStudio.App/Controls") -File -Filter *.xaml | ForEach-Object {
    $compiled = Join-Path $binDir ("Controls/" + $_.BaseName + ".xbf")
    if (!(Test-Path -LiteralPath $compiled -PathType Leaf)) { throw "Missing control: $compiled" }
    Copy-Item -LiteralPath $compiled -Destination $controls -Force
}
$binPages = Join-Path $binDir "Pages"
if (Test-Path $binPages) {
    New-Item -ItemType Directory -Path (Join-Path $OutDir "Pages") -Force | Out-Null
    Get-ChildItem $binPages -Filter *.xbf -File | Copy-Item -Destination (Join-Path $OutDir "Pages") -Force

# Validate xbf coverage after copying bin Pages/*.xbf, before swapping into the final directory.
$srcPages = (Get-ChildItem (Join-Path $repo "app/windows/src/NFStudio.App/Pages") -Filter *.xaml -File).Count
$xbfPages = 0
$xbfPagesDir = Join-Path $OutDir "Pages"
if (Test-Path $xbfPagesDir) { $xbfPages = (Get-ChildItem $xbfPagesDir -Filter *.xbf -File).Count }
if ($xbfPages -ne $srcPages) { throw ("xbf coverage mismatch: {0}/{1} (Pages/*.xbf vs Pages/*.xaml); final dir not replaced" -f $xbfPages, $srcPages) }
}

Get-ChildItem (Join-Path $PSScriptRoot "src/NFStudio.App/Pages") -File -Filter *.xaml | ForEach-Object {
    $page = Join-Path $OutDir ("Pages/" + $_.BaseName + ".xbf")
    if (!(Test-Path -LiteralPath $page -PathType Leaf)) { throw "Missing page: $page" }
}

# Optional local OCR adapter (Windows.Media.Ocr); skipped if dotnet or the project is missing.
$ocrProj = Join-Path $repo "app/windows/tools/NFStudio.Ocr/NFStudio.Ocr.csproj"
if (Test-Path $ocrProj) {
    dotnet build $ocrProj -c Release -nologo -v:minimal | Out-Null
    if ($LASTEXITCODE -eq 0) {
        $ocrOut = Join-Path $repo "app/windows/tools/NFStudio.Ocr/bin/Release/net8.0-windows10.0.19041.0/win-x64"
        $ocrDest = Join-Path $OutDir "ocr"
        New-Item -ItemType Directory -Path $ocrDest -Force | Out-Null
        Copy-Item (Join-Path $ocrOut "*") $ocrDest -Recurse -Force
    } else {
        Write-Host "WARN: nf-ocr build failed; OCR adapter not bundled"
    }
}

# Build + copy all succeeded: now (and only now) replace the previous final directory.
if (Test-Path $finalOutDir) { Remove-Item $finalOutDir -Recurse -Force }
Move-Item -Path $OutDir -Destination $finalOutDir
$OutDir = $finalOutDir
$files = Get-ChildItem $OutDir -Recurse -File
$size = ($files | Measure-Object -Property Length -Sum).Sum
Write-Host ("output: {0}" -f $OutDir)
Write-Host ("files: {0}, total {1:N1} MB" -f $files.Count, ($size / 1MB))
Write-Host ("entry: {0}" -f (Join-Path $OutDir "NFStudio.App.exe"))
