param(
    [Parameter(Mandatory=$true)][string]$Portable,
    [ValidateSet('auto','cpu','gpu')][string]$Mode = 'auto',
    [ValidateSet('CPU / RAM','GPU NVIDIA')][string]$ExpectedDevice = 'CPU / RAM',
    [switch]$WithoutNvidia,
    [switch]$Provision
)
$ErrorActionPreference = 'Stop'
$portable = (Resolve-Path -LiteralPath $Portable).Path
$exe = Join-Path $portable 'SimpleLocalRAG.exe'
$stamp = Get-Date -Format 'yyyyMMdd_HHmmss_fff'
$out = Join-Path $PWD "cpu-p0-smoke-$Mode-$stamp"
New-Item -ItemType Directory -Path $out | Out-Null
$state = [ordered]@{mode=$Mode;expected_device=$ExpectedDevice;success=$false}
$old = @{}
foreach ($key in @('SLR_RC_SMOKE_REPORT','SLR_STARTUP_INTEGRITY_REPORT')) {
    $old[$key] = [Environment]::GetEnvironmentVariable($key, 'Process')
}
try {
    $state.stage = 'machine'
    $os = Get-CimInstance Win32_OperatingSystem
    $state.windows_build = $os.BuildNumber
    $state.ram_mib = [math]::Round($os.TotalVisibleMemorySize / 1024)
    $display = @(Get-CimInstance Win32_VideoController)
    $gpuPci = @(Get-CimInstance Win32_PnPEntity -Filter "PNPClass='Display'" | Where-Object PNPDeviceID -Match 'VEN_10DE')
    $state.nvidia_detected = [bool](@($display | Where-Object { $_.Name -match 'NVIDIA' -or $_.PNPDeviceID -match 'VEN_10DE' }).Count -or $gpuPci.Count)
    if ($WithoutNvidia -and ($state.nvidia_detected -or $Mode -eq 'gpu')) {
        throw 'Un PC Windows senza NVIDIA e la modalità Auto o CPU sono richiesti per questa prova.'
    }
    $state.without_nvidia_requested = [bool]$WithoutNvidia
    $state.exe_sha256 = (Get-FileHash -LiteralPath $exe -Algorithm SHA256).Hash.ToLowerInvariant()
    $state.stage = 'provision'
    $model = Join-Path $portable 'models\bonsai\models\bonsai25-gguf\27B\Ternary-Bonsai-2.5-27B-PTQ1_0-mtp.gguf'
    if ($Provision) {
        if (Test-Path -LiteralPath $model) { throw 'Per la prova di provisioning usare una copia senza GGUF definitivo.' }
        & (Join-Path $portable 'bridge\SLR-Provision.exe') | Tee-Object -FilePath (Join-Path $out 'provision.log') | Out-Host
        if ($LASTEXITCODE -ne 0) { throw "Provisioning exit $LASTEXITCODE" }
    }
    if (!(Test-Path -LiteralPath $model -PathType Leaf)) { throw 'GGUF mancante; usare -Provision o il modello locale congelato.' }
    $state.provisioned_in_run = [bool]$Provision
    $state.stage = 'startup_receipt'
    foreach ($pass in @('first','second')) {
        $env:SLR_STARTUP_INTEGRITY_REPORT = Join-Path $out "startup_$pass.json"
        $probe = Start-Process -FilePath $exe -ArgumentList '--startup-integrity-0290' -WorkingDirectory $env:TEMP -PassThru -Wait
        if ($probe.ExitCode -ne 0) { throw "Startup probe exit $($probe.ExitCode)" }
    }
    $state.stage = 'smoke'
    $env:SLR_RC_SMOKE_REPORT = Join-Path $out 'frozen.json'
    $proc = Start-Process -FilePath $exe -ArgumentList "--cpu-p0-smoke-$Mode" -WorkingDirectory $env:TEMP -PassThru -Wait
    $state.frozen_exit = $proc.ExitCode
    $report = Get-Content -LiteralPath $env:SLR_RC_SMOKE_REPORT -Raw -Encoding UTF8 | ConvertFrom-Json
    $state.effective_device = $report.effective_device
    if ($proc.ExitCode -ne 0 -or !$report.technical_pass -or $report.effective_device -ne $ExpectedDevice) {
        throw 'Smoke fallito o dispositivo effettivo inatteso.'
    }
    $state.stage = 'smoke_pass'
    $state.success = $true
} finally {
    try {
        $state | ConvertTo-Json | Set-Content -LiteralPath (Join-Path $out 'session.json') -Encoding UTF8
        Get-ChildItem -LiteralPath $out -File | Sort-Object Name | ForEach-Object {
            '{0}  {1}' -f (Get-FileHash -LiteralPath $_.FullName).Hash.ToLowerInvariant(), $_.Name
        } | Set-Content -LiteralPath (Join-Path $out 'SHA256_FILES.txt') -Encoding ascii
        Compress-Archive -Path (Join-Path $out '*') -DestinationPath "$out.zip" -CompressionLevel Optimal
        Write-Host "Risultati: $out.zip"
    } finally {
        foreach ($key in $old.Keys) { [Environment]::SetEnvironmentVariable($key, $old[$key], 'Process') }
    }
}
