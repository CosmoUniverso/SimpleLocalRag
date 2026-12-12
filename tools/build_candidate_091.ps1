# Local-only CPU/GPU candidate. Requires the validated Windows build environment.
param(
    [Parameter(Mandatory=$true)][string]$Python,
    [Parameter(Mandatory=$true)][string]$E5,
    [Parameter(Mandatory=$true)][string]$Base,
    [Parameter(Mandatory=$true)][string]$CpuArchive,
    [Parameter(Mandatory=$true)][string]$VcRedist,
    [string]$BuildDeps,
    [string]$ReviewedNotices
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
if ($BuildDeps) { $BuildDeps = (Resolve-Path -LiteralPath $BuildDeps).Path }
if ($ReviewedNotices) { $ReviewedNotices = (Resolve-Path -LiteralPath $ReviewedNotices).Path }
$old = @{}
foreach ($key in @('Path','PYTHONPATH','PYTHONUTF8','TRANSFORMERS_OFFLINE','HF_HUB_OFFLINE','QT_QPA_PLATFORM')) {
    $old[$key] = [Environment]::GetEnvironmentVariable($key, 'Process')
}
$stamp = Get-Date -Format 'yyyyMMdd_HHmmss_fff'
$out = Join-Path $root "release\cpu-p0-$stamp"
$log = Join-Path $out 'logs'
$work = Join-Path $root "build\cpu-p0-$stamp"
$dist = Join-Path $root "dist\cpu-p0-$stamp"
$portable = Join-Path $dist 'SimpleLocalRAG'
$state = [ordered]@{candidate='cpu-p0';engine='0287';stage='initial';build_pass=$false}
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
    Run-Logged 'source_manifest' @('-m','tools.verify_source_manifest')
    Run-Logged 'offline' @('-m','tools.offline_audit','src')
    Run-Logged 'build_pin' @('-m','tools.build_pin_0286')
    Run-Logged 'sqlcipher' @('-m','tools.check_sqlcipher_runtime')
    Run-Logged 'tests' @('-m','unittest','discover','-s','tests','-v')
    $state.stage = 'compile'
    Run-Logged 'compile' @('-m','PyInstaller','--noconfirm','--clean','--onedir','--windowed','--name','SimpleLocalRAG',
        '--distpath',$dist,'--workpath',$work,'--specpath',$work,'--paths',$root,'--hidden-import','sqlcipher3.dbapi2',
        '--exclude-module','tensorflow','--exclude-module','matplotlib','--collect-data','sentence_transformers',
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
    foreach ($name in @('PATCH_LEVEL','LICENSE','NOTICE','LICENSES.md','THIRD_PARTY_NOTICES.md','PRIVACY_SECURITY.md')) {
        Copy-Item -LiteralPath $name -Destination $portable
    }
    Copy-Item -LiteralPath 'docs\CPU_P0_091.md' -Destination (Join-Path $portable 'README.md')
    Copy-Item -LiteralPath 'release090\notices' -Destination (Join-Path $portable 'MODEL_NOTICES') -Recurse
    Copy-Item -LiteralPath 'licenses\prism-cpu-091' -Destination (Join-Path $portable 'PRISM_CPU_NOTICES') -Recurse
    if ($ReviewedNotices) {
        Copy-Item -LiteralPath $ReviewedNotices -Destination (Join-Path $portable 'REVIEWED_NOTICES') -Recurse
    }
    $state.reviewed_notices_supplied = [bool]$ReviewedNotices
    [IO.File]::WriteAllText((Join-Path $portable 'VERSION'), '0.9.1-dev', [Text.Encoding]::ASCII)
    [IO.File]::WriteAllText((Join-Path $portable 'PUBLIC_RELEASE.json'), '{"version":"0.9.1-dev","engine":"0287"}', [Text.Encoding]::ASCII)
    Run-Logged 'license_inventory' @('-m','tools.license_inventory_090','--output',(Join-Path $portable 'THIRD_PARTY_LICENSES'))
    $state.stage = 'manifest_and_archive'
    Run-Logged 'portable_manifest' @('-m','tools.generate_portable_manifest','--root',$portable)
    $assets = Join-Path $out 'assets'
    Run-Logged 'archive' @('-m','tools.archive_public_090','--root',$portable,'--out',$assets,'--candidate')
    $clean = Join-Path $out 'extracted'
    Run-Logged 'extract' @('-m','tools.archive_public_090','--extract',$assets,'--out',$clean)
    Run-Logged 'verify_extracted' @('-m','tools.verify_portable_manifest','--root',(Join-Path $clean 'SimpleLocalRAG'))
    $state.exe_sha256 = (Get-FileHash -LiteralPath (Join-Path $portable 'SimpleLocalRAG.exe')).Hash.ToLowerInvariant()
    $state.stage = 'windows_smoke_pending'
    $state.build_pass = $true
    Write-Host "Candidate inputs for smoke: $clean\SimpleLocalRAG"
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
