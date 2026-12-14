# v0.9.2 final delivery build. No publication or inference. Run on Windows only.
param(
    [Parameter(Mandatory=$true)][string]$Python,
    [Parameter(Mandatory=$true)][string]$E5,
    [Parameter(Mandatory=$true)][string]$Base,
    [Parameter(Mandatory=$true)][string]$CpuArchive,
    [Parameter(Mandatory=$true)][string]$VcRedist,
    [Parameter(Mandatory=$true)][string]$VendorWheel,
    [Parameter(Mandatory=$true)][string]$TestDeps,
    [Parameter(Mandatory=$true)][string]$ReviewedNotices,
    [Parameter(Mandatory=$true)][string]$RedistributionSources,
    [Parameter(Mandatory=$true)][string]$Out,
    [string]$BuildDeps
)
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$Python = (Resolve-Path -LiteralPath $Python).Path
$E5 = (Resolve-Path -LiteralPath $E5).Path
$Base = (Resolve-Path -LiteralPath $Base).Path
$CpuArchive = (Resolve-Path -LiteralPath $CpuArchive).Path
$VcRedist = (Resolve-Path -LiteralPath $VcRedist).Path
$crtNames = @('msvcp140.dll','vcruntime140.dll','vcruntime140_1.dll')
foreach ($name in $crtNames) {
    if (!(Test-Path -LiteralPath (Join-Path $VcRedist $name) -PathType Leaf)) {
        throw "Missing x64 Visual C++ redistributable file: $name"
    }
}
if ($env:OS -ne 'Windows_NT') { throw 'Windows build required' }
$Go = (Get-Command go.exe -CommandType Application -ErrorAction Stop).Source
$VendorWheel = (Resolve-Path -LiteralPath $VendorWheel).Path
$TestDeps = (Resolve-Path -LiteralPath $TestDeps).Path
$RedistributionSources = (Resolve-Path -LiteralPath $RedistributionSources).Path
if ($BuildDeps) { $BuildDeps = (Resolve-Path -LiteralPath $BuildDeps).Path }
if ($ReviewedNotices) { $ReviewedNotices = (Resolve-Path -LiteralPath $ReviewedNotices).Path }
$old = @{}
foreach ($key in @('Path','PYTHONPATH','PYTHONUTF8','TRANSFORMERS_OFFLINE','HF_HUB_OFFLINE','QT_QPA_PLATFORM','GOOS','GOARCH','CGO_ENABLED')) {
    $old[$key] = [Environment]::GetEnvironmentVariable($key, 'Process')
}
$stamp = Get-Date -Format 'yyyyMMdd_HHmmss_fff'
$out = [IO.Path]::GetFullPath($Out)
if (Test-Path -LiteralPath $out) { throw "Use a fresh output directory" }
$log = Join-Path $out 'logs'
$work = Join-Path $out "work"
$dist = Join-Path $out "dist"
$portable = Join-Path $dist 'SimpleLocalRAG'
$state = [ordered]@{candidate='v0.9.2';engine='legacy';hardware='0294';stage='initial';build_pass=$false}
function Run-Logged([string]$Name, [string[]]$Arguments) {
    $prior = $ErrorActionPreference
    try {
        $ErrorActionPreference = 'Continue'
        & $Python @Arguments 2>&1 | Tee-Object -FilePath (Join-Path $log "$Name.log") | Out-Host
        $exitCode = $LASTEXITCODE
    } finally { $ErrorActionPreference = $prior }
    if ($exitCode -ne 0) { throw "$Name failed (exit $exitCode)" }
}
Push-Location -LiteralPath $root
try {
    New-Item -ItemType Directory -Path $log | Out-Null
    # PyInstaller searches PATH for native dependencies. Host apps can prepend
    # private copies of the Windows CRT and forwarders to the inherited PATH.
    $env:Path = @($VcRedist, (Join-Path $env:SystemRoot 'System32'), $env:SystemRoot) -join ';'
    $env:PYTHONPATH = $BuildDeps
    $env:PYTHONUTF8 = '1'
    $env:TRANSFORMERS_OFFLINE = '1'
    $env:HF_HUB_OFFLINE = '1'
    $env:QT_QPA_PLATFORM = 'offscreen'
    $state.stage = 'preflight'
    $state.patch = (Get-Content -LiteralPath 'PATCH_LEVEL' -Raw).Trim()
    Run-Logged 'python_pin' @('-c','import sys,struct; assert sys.version_info[:3]==(3,12,10) and struct.calcsize("P")==8')
    Run-Logged 'source_manifest' @('-m','tools.verify_source_manifest')
    Run-Logged 'offline' @('-m','tools.offline_audit','src')
    Run-Logged 'build_pin' @('-m','tools.build_pin_0286')
    Run-Logged 'e5_pin' @('-c','import sys; from tools.setup_semantic_e5 import verify_manifest; print(verify_manifest(sys.argv[1]))',$E5)
    Run-Logged 'sqlcipher' @('-m','tools.check_sqlcipher_runtime')
    # ReportLab is exclusively a test dependency, never in the frozen build.
    $env:PYTHONPATH = (@($BuildDeps,$TestDeps) | Where-Object { $_ }) -join ';'
    Run-Logged 'test_dep' @('-c','import importlib.metadata as m; assert m.version("reportlab")=="4.4.9"')
    Run-Logged 'tests' @('-m','unittest','discover','-s','tests','-v')
    $env:PYTHONPATH = $BuildDeps
    $state.stage = 'compile'
    Run-Logged 'compile' @('-m','PyInstaller','--noconfirm','--clean','--onedir','--windowed','--name','SimpleLocalRAG',
        '--distpath',$dist,'--workpath',$work,'--specpath',$work,'--paths',$root,'--hidden-import','sqlcipher3.dbapi2',
        '--exclude-module','tensorflow','--exclude-module','matplotlib','--exclude-module','reportlab','--collect-data','sentence_transformers',
        '--collect-data','transformers','--recursive-copy-metadata','sentence-transformers','--recursive-copy-metadata','torch',
        '--hidden-import','tools.check_sqlcipher_runtime','src\main.py')
    $bridge = Join-Path $portable 'bridge'
    foreach ($helper in @(@{Name='SLR-Loopback';Source='tools\rc_bridge_0287.py'},
                          @{Name='SLR-Provision';Source='provisioning\download_bonsai.py'})) {
        $helperWork = Join-Path $work $helper.Name
        Run-Logged $helper.Name @('-m','PyInstaller','--noconfirm','--clean','--onefile','--console','--name',$helper.Name,
            '--distpath',$bridge,'--workpath',$helperWork,'--specpath',$helperWork,'--paths',$root,$helper.Source)
    }
    $state.stage = 'assemble'
    Run-Logged 'assets' @('-m','tools.assemble_assets_091','--base',$Base,'--portable',$portable,'--e5',$E5,'--cpu-archive',$CpuArchive)
    $internal = Join-Path $portable '_internal'
    # The supported Windows versions supply UCRT and their own API-set forwarders.
    Get-ChildItem -LiteralPath $internal -File | Where-Object {
        $_.Name -eq 'ucrtbase.dll' -or $_.Name -like 'api-ms-win-*.dll'
    } | Remove-Item -Force
    $crtInventory = foreach ($name in $crtNames) {
        $dest = Join-Path $internal $name
        Copy-Item -LiteralPath (Join-Path $VcRedist $name) -Destination $dest -Force
        [ordered]@{
            name = $name
            file_version = (Get-Item -LiteralPath $dest).VersionInfo.FileVersion
            sha256 = (Get-FileHash -LiteralPath $dest).Hash.ToLowerInvariant()
        }
    }
    ConvertTo-Json -InputObject @($crtInventory) | Set-Content -LiteralPath (Join-Path $log 'vc_redist.json') -Encoding UTF8
    Copy-Item -LiteralPath 'settings.example.json' -Destination (Join-Path $portable 'settings.json')
    foreach ($name in @('PATCH_LEVEL','LICENSE','NOTICE','CHANGELOG.md')) {
        Copy-Item -LiteralPath $name -Destination $portable
    }
    foreach ($name in @('LICENSES.md','THIRD_PARTY_NOTICES.md','PRIVACY_SECURITY.md')) {
        Copy-Item -LiteralPath (Join-Path 'release\v0.9.1\docs' $name) -Destination $portable
    }
    Copy-Item -LiteralPath 'docs\RELEASE_092.md' -Destination (Join-Path $portable 'README.md')
    Copy-Item -LiteralPath 'release090\notices' -Destination (Join-Path $portable 'MODEL_NOTICES') -Recurse
    Copy-Item -LiteralPath 'licenses\prism-cpu-091' -Destination (Join-Path $portable 'PRISM_CPU_NOTICES') -Recurse
    if ($ReviewedNotices) {
        Copy-Item -LiteralPath $ReviewedNotices -Destination (Join-Path $portable 'REVIEWED_NOTICES') -Recurse
    }
    $state.reviewed_notices_supplied = [bool]$ReviewedNotices
    [IO.File]::WriteAllText((Join-Path $portable 'VERSION'), '0.9.2', [Text.Encoding]::ASCII)
    [IO.File]::WriteAllText((Join-Path $portable 'PUBLIC_RELEASE.json'), '{"version":"0.9.2","engine":"legacy","hardware":"0294"}', [Text.Encoding]::ASCII)
    Run-Logged 'license_inventory' @('-m','tools.license_inventory_090','--output',(Join-Path $portable 'THIRD_PARTY_LICENSES'))
    $state.stage = 'manifest_and_archive'
    $assets = Join-Path $out 'assets'
    Run-Logged 'package' @('-m','tools.package_release_092','--root',$portable,'--out',$assets,'--wheel',$VendorWheel)
    Run-Logged 'verify_full_stage' @('-m','tools.verify_portable_manifest','--root',$portable)
    # The original installer code stays in the source; generated Go pins stay outside Git.
    $setupWork = Join-Path $work 'setup'
    Copy-Item -LiteralPath (Join-Path $root 'installer\v092') -Destination $setupWork -Recurse
    Run-Logged 'setup_pins' @((Join-Path $setupWork 'generate_pins.py'),$assets,'--output',(Join-Path $setupWork 'pins_generated.go'))
    $setupExe = Join-Path $assets 'SimpleLocalRAG-v0.9.2-Setup.exe'
    Push-Location -LiteralPath $setupWork
    try {
        $env:GOOS='windows'; $env:GOARCH='amd64'; $env:CGO_ENABLED='0'
        & $Go test -v ./... 2>&1 | Tee-Object -FilePath (Join-Path $log 'setup_tests.log') | Out-Host
        if ($LASTEXITCODE -ne 0) { throw 'Setup tests failed' }
        & $Go build -trimpath -ldflags '-H=windowsgui' -o $setupExe .
        if ($LASTEXITCODE -ne 0 -or !(Test-Path -LiteralPath $setupExe -PathType Leaf)) { throw 'Setup build failed' }
    } finally { Pop-Location }
    $state.exe_sha256 = (Get-FileHash -LiteralPath (Join-Path $portable 'SimpleLocalRAG.exe')).Hash.ToLowerInvariant()
    $state.setup_sha256 = (Get-FileHash -LiteralPath $setupExe).Hash.ToLowerInvariant()
    # Reuse the exact approved corresponding Qt source archives; do not rebuild or alter v0.9.1.
    $sourceCount=0
    foreach ($row in Get-Content -LiteralPath 'release\v0.9.1\RELEASE_SHA256SUMS.txt') {
        if ($row -match '^([0-9a-f]{64})  ([A-Za-z0-9.-]+[.]tar[.]xz)$') {
            $digest=$Matches[1]; $name=$Matches[2]; $inputFile=Join-Path $RedistributionSources $name
            if (!(Test-Path -LiteralPath $inputFile -PathType Leaf) -or (Get-FileHash -LiteralPath $inputFile).Hash.ToLowerInvariant() -ne $digest) { throw "Corresponding source missing or mismatched: $name" }
            Copy-Item -LiteralPath $inputFile -Destination (Join-Path $assets $name)
            $sourceCount++
        }
    }
    if ($sourceCount -ne 6) { throw 'Corresponding source inventory mismatch' }
    foreach ($name in @('GO-LICENSE.txt','GO-PATENTS.txt')) { Copy-Item -LiteralPath (Join-Path $setupWork $name) -Destination $assets }
    Copy-Item -LiteralPath 'docs\RELEASE_092.md' -Destination (Join-Path $assets 'README.md')
    $rows = Get-ChildItem -LiteralPath $assets -File | Sort-Object Name | ForEach-Object {
        "{0}  {1}" -f (Get-FileHash -LiteralPath $_.FullName).Hash.ToLowerInvariant(),$_.Name
    }
    [IO.File]::WriteAllLines((Join-Path $assets 'RELEASE_SHA256SUMS.txt'), [string[]]$rows, [Text.Encoding]::ASCII)
    $state.stage = 'windows_delivery_gate_pending'
    $state.build_pass = $true
    Write-Host "Assets ready for delivery gate only: $assets"
} finally {
    try {
        if (Test-Path -LiteralPath $log) {
            $state | ConvertTo-Json | Set-Content -LiteralPath (Join-Path $log 'session.json') -Encoding UTF8
        }
    } finally {
        foreach ($key in $old.Keys) { [Environment]::SetEnvironmentVariable($key, $old[$key], 'Process') }
        Pop-Location
    }
}
