# Public packaging candidate for v0.9.0. Run only on builder.
param(
 [string]$Python="$env:USERPROFILE\Downloads\SimpleLocalRag_v0.19.8-test1\.venv-gpu\Scripts\python.exe",
 [string]$E5="$env:USERPROFILE\Downloads\SimpleLocalRag_v0.19.8-test1\models\embedding\multilingual-e5-small",
 [string]$Base="$env:LOCALAPPDATA\PrivateAI\Bonsai-demo",
 [string]$BuildDeps='',
 [string]$RuntimeNotices="",
 [string]$AdditionalNotices="",
 [switch]$TestDownload,
 [switch]$ExclusiveGpuConfirmed
)
$ErrorActionPreference='Stop'
$root=Split-Path -Parent $PSScriptRoot
Push-Location -LiteralPath $root
$stamp=Get-Date -Format 'yyyyMMdd_HHmmss_fff';$name="collaudo_public_090_0290_$stamp";$out=Join-Path $root "release\$name"
$state=[ordered]@{patch='0290';engine='0287';kind='v0.9.0 public packaging candidate; not published';stage='initial';success=$false}
$old=@{};foreach($k in @('PYTHONPATH','PYTHONUTF8','HF_HUB_OFFLINE','TRANSFORMERS_OFFLINE','SLR_RC_BONSAI_BASE','SLR_RC_E5_PATH','SLR_RC_SMOKE_REPORT','SLR_STARTUP_INTEGRITY_REPORT')){$old[$k]=[Environment]::GetEnvironmentVariable($k,'Process')}
$rc=2
function Run-Logged([string]$label,[string[]]$argsList){
    $before=$ErrorActionPreference
    try {$ErrorActionPreference='Continue'; & $Python @argsList 2>&1 | Tee-Object -FilePath (Join-Path $out "$label.log") | Out-Host; $code=$LASTEXITCODE}
    finally {$ErrorActionPreference=$before}
    if($code -ne 0){throw "$label failed: $code"}
}
try{
    New-Item -ItemType Directory -Force -Path $out | Out-Null
    if((Get-Content .\PATCH_LEVEL -Raw).Trim() -ne '0290'){throw 'Wrong patch'}
    if(!$ExclusiveGpuConfirmed){throw 'Use -ExclusiveGpuConfirmed after closing personal AI runtimes'}
    $task=Get-ScheduledTask -TaskName 'Bonsai PrivateAI' -ErrorAction SilentlyContinue
    if($task -and $task.State -eq 'Running'){throw 'PrivateAI running; stop explicitly, no process modified'}
    $Python=(Resolve-Path -LiteralPath $Python).Path
    $E5=(Resolve-Path -LiteralPath $E5).Path
    $Base=(Resolve-Path -LiteralPath $Base).Path
    Remove-Item Env:PYTHONPATH -ErrorAction SilentlyContinue
    $env:PYTHONUTF8='1';$env:HF_HUB_OFFLINE='1';$env:TRANSFORMERS_OFFLINE='1'
    $env:SLR_RC_BONSAI_BASE=$Base
    Remove-Item Env:SLR_RC_E5_PATH -ErrorAction SilentlyContinue
    $state.stage='preflight'
    Run-Logged 'manifest' @('-m','tools.verify_source_manifest')
    Run-Logged 'sqlcipher' @('-m','tools.check_sqlcipher_runtime')
    Run-Logged 'offline' @('-m','tools.offline_audit','src')
    Run-Logged 'public_tests' @('-m','unittest','discover','-s','tests','-p','test_public_090.py','-v')
    Run-Logged 'startup_tests' @('-m','unittest','discover','-s','tests','-p','test_startup_0289.py','-v')
    Run-Logged 'integrity_tests' @('-m','unittest','discover','-s','tests','-p','test_portable*py','-v')
    Run-Logged 'rc_tests' @('-m','unittest','discover','-s','tests','-p','test_release_rc_0287.py','-v')
    # Reuse the exact separate target created by the successful build probe.
    & $Python -m tools.build_pin_0286
    if($LASTEXITCODE -ne 0){
        if(!$BuildDeps){
            $candidate=Join-Path $env:USERPROFILE 'Downloads\SimpleLocalRAG_0286_HOTFIX1\release\build-deps-0286-hotfix1-20261211_164425_754'
            if(Test-Path -LiteralPath $candidate -PathType Container){$BuildDeps=$candidate}
        }
        if(!$BuildDeps){throw 'Existing PyInstaller target not found; supply -BuildDeps to previous target. No download performed.'}
        $env:PYTHONPATH=(Resolve-Path -LiteralPath $BuildDeps).Path
    }
    Run-Logged 'pin' @('-m','tools.build_pin_0286')
    Run-Logged 'pip_check' @('-m','pip','check')
    $state.stage='build'
    $work=Join-Path $root "build\public-090-$stamp";$dist=Join-Path $root "dist\public-090-$stamp";$app='SimpleLocalRAG'
    Run-Logged 'compile' @('-m','PyInstaller','--noconfirm','--clean','--onedir','--windowed','--name',$app,'--distpath',$dist,'--workpath',$work,'--specpath',$work,'--paths',$root,'--hidden-import','sqlcipher3.dbapi2','--exclude-module','tensorflow','--exclude-module','matplotlib','--collect-data','sentence_transformers','--collect-data','transformers','--recursive-copy-metadata','sentence-transformers','--recursive-copy-metadata','torch','--hidden-import','tools.check_sqlcipher_runtime','src\main.py')
    $portable=Join-Path $dist $app;$exe=Join-Path $portable "$app.exe"
    if(!(Test-Path -LiteralPath $exe -PathType Leaf)){throw 'Executable missing'}
    $bridgeDir=Join-Path $portable 'bridge';New-Item -ItemType Directory -Force -Path $bridgeDir | Out-Null
    $bridgeWork=Join-Path $root "build\bridge-0287-$stamp"
    Run-Logged 'compile_bridge' @('-m','PyInstaller','--noconfirm','--clean','--onefile','--console','--name','SLR-Loopback','--distpath',$bridgeDir,'--workpath',$bridgeWork,'--specpath',$bridgeWork,'--paths',$root,'tools\rc_bridge_0287.py')
    $bridge=Join-Path $bridgeDir 'SLR-Loopback.exe';if(!(Test-Path -LiteralPath $bridge -PathType Leaf)){throw 'Bridge missing'}
    $state.exe_sha256=(Get-FileHash -LiteralPath $exe -Algorithm SHA256).Hash.ToLowerInvariant()
    $state.bridge_sha256=(Get-FileHash -LiteralPath $bridge -Algorithm SHA256).Hash.ToLowerInvariant()
    $state.compile_pass=$true
    $state.stage='assemble'
    Run-Logged 'compile_provision' @('-m','PyInstaller','--noconfirm','--clean','--onefile','--console','--name','SLR-Provision','--distpath',$bridgeDir,'--workpath',(Join-Path $root "build\provision-090-$stamp"),'--specpath',(Join-Path $root "build\provision-090-$stamp"),'provisioning\download_bonsai.py')
    Run-Logged 'asset_pin' @('-m','tools.assemble_assets_090','--base',$Base,'--portable',$portable,'--e5',$E5)
    Copy-Item -LiteralPath (Join-Path $root 'settings.example.json') -Destination (Join-Path $portable 'settings.json')
    foreach($f in @('PATCH_LEVEL','PRIVACY_SECURITY.md','LICENSES.md','LICENSE','NOTICE','THIRD_PARTY_NOTICES.md','CHANGELOG.md')){Copy-Item -LiteralPath (Join-Path $root $f) -Destination $portable}
    Copy-Item -LiteralPath (Join-Path $root 'release090/README.md') -Destination (Join-Path $portable 'README.md')
    Copy-Item -LiteralPath (Join-Path $root 'release090/THIRD_PARTY.md') -Destination (Join-Path $portable 'THIRD_PARTY.md')
    Copy-Item -LiteralPath (Join-Path $root 'release090/notices') -Destination (Join-Path $portable 'MODEL_NOTICES') -Recurse
    [IO.File]::WriteAllText((Join-Path $portable 'VERSION'),'0.9.0',[Text.Encoding]::ASCII)
    [IO.File]::WriteAllText((Join-Path $portable 'PUBLIC_RELEASE.json'),'{"version":"0.9.0","engine":"0287"}',[Text.Encoding]::ASCII)
    New-Item -ItemType Directory -Force -Path (Join-Path $portable 'pdf_docs') | Out-Null
    if($RuntimeNotices){Copy-Item -LiteralPath (Resolve-Path -LiteralPath $RuntimeNotices).Path -Destination (Join-Path $portable 'RUNTIME_NOTICES') -Recurse}
    $state.runtime_notices_supplied=[bool]$RuntimeNotices
    Run-Logged 'licenses' @('-m','tools.collect_licenses','--output',(Join-Path $portable 'THIRD_PARTY_LICENSES'),'--packages','PySide6','PySide6-Essentials','PySide6-Addons','shiboken6','pdfplumber','python-docx','nltk','sqlcipher3','pyinstaller','torch','sentence-transformers','transformers','safetensors','numpy','scipy','huggingface-hub','tokenizers','pypdfium2')
    Run-Logged 'license_review_inventory' @('-m','tools.license_inventory_090','--output',(Join-Path $root "release\license-review-090-$stamp"))
    Copy-Item -LiteralPath (Join-Path $root "release\license-review-090-$stamp") -Destination (Join-Path $portable 'THIRD_PARTY_LICENSES\BUILDER_NOTICES') -Recurse
    if($AdditionalNotices){Copy-Item -LiteralPath (Resolve-Path -LiteralPath $AdditionalNotices).Path -Destination (Join-Path $portable 'REVIEWED_NOTICES') -Recurse}
    Compress-Archive -Path (Join-Path $root "release\license-review-090-$stamp\*") -DestinationPath (Join-Path $out 'license_review_090.zip') -CompressionLevel Optimal
    Run-Logged 'portable_manifest' @('-m','tools.generate_portable_manifest','--root',$portable)
    Run-Logged 'portable_verify' @('-m','tools.verify_portable_manifest','--root',$portable)
    $state.stage='archive_candidate'
    $assets=Join-Path $root "release\assets-090-$stamp"
    Run-Logged 'archive' @('-m','tools.archive_public_090','--root',$portable,'--out',$assets)
    $state.assets_folder=$assets
    $state.stage='clean_archive_smoke'
    # Test the actual ZIP assets, extracted to a new directory.
    $cleanRoot=Join-Path $root "release\clean-090-$stamp"
    Run-Logged 'extract' @('-m','tools.archive_public_090','--extract',$assets,'--out',$cleanRoot)
    $clean=Join-Path $cleanRoot 'SimpleLocalRAG'
    Run-Logged 'clean_manifest' @('-m','tools.verify_portable_manifest','--root',$clean)
    $modelDir=Join-Path $clean 'models\bonsai\models\bonsai25-gguf\27B'
    New-Item -ItemType Directory -Force -Path $modelDir | Out-Null
    $modelName='Ternary-Bonsai-2.5-27B-PTQ1_0-mtp.gguf'
    $state.stage='model_provision'
    if($TestDownload){
        # Exercise genuine HTTP Range with a 1 MiB prefix from the exact pinned local model.
        Run-Logged 'seed_partial' @('-m','tools.seed_partial_090','--base',$Base,'--root',$clean)
        $downloader=Join-Path $clean 'bridge\SLR-Provision.exe'
        & $downloader 2>&1 | Tee-Object -FilePath (Join-Path $out 'download.log') | Out-Host
        if($LASTEXITCODE -ne 0){throw 'First provisioning helper failed'}
        $state.real_download_pass=$true
        $state.http_range_accepted=[bool](Select-String -LiteralPath (Join-Path $out 'download.log') -Pattern '^RANGE_ACCEPTED$' -Quiet)
    }else{
        Copy-Item -LiteralPath (Join-Path $Base "models\bonsai25-gguf\27B\$modelName") -Destination $modelDir
        $state.real_download_pass=$false
    }
    $state.stage='clean_directory_smoke'
    Remove-Item Env:SLR_RC_BONSAI_BASE -ErrorAction SilentlyContinue
    Remove-Item Env:SLR_RC_E5_PATH -ErrorAction SilentlyContinue
    $env:SLR_RC_SMOKE_REPORT=Join-Path $out 'frozen_rc.json'
    $cleanExe=Join-Path $clean 'SimpleLocalRAG.exe'
    $state.stage='startup_integrity_probe'
    foreach($pass in @('first','second')){
        $env:SLR_STARTUP_INTEGRITY_REPORT=Join-Path $out "startup_integrity_$pass.json"
        $probe=Start-Process -FilePath $cleanExe -ArgumentList '--startup-integrity-0290' -WorkingDirectory $env:TEMP -PassThru
        $probe.WaitForExit()
        if($probe.ExitCode -ne 0){throw "Startup integrity probe $pass failed: $($probe.ExitCode)"}
        $timing=Get-Content -LiteralPath $env:SLR_STARTUP_INTEGRITY_REPORT -Raw -Encoding UTF8 | ConvertFrom-Json
        $expected=if($pass -eq 'first'){'full_initial'}else{'presence_only'}
        if($timing.mode -ne $expected){throw "Startup integrity mode mismatch: $pass"}
        $state["startup_integrity_${pass}_s"]=$timing.seconds
    }
    $state.stage='clean_directory_smoke'
    $proc=Start-Process -FilePath $cleanExe -ArgumentList '--rc-smoke-0289' -WorkingDirectory $env:TEMP -PassThru
    $proc.WaitForExit();$state.frozen_exit=$proc.ExitCode
    $report=Get-Content -LiteralPath $env:SLR_RC_SMOKE_REPORT -Raw -Encoding UTF8 | ConvertFrom-Json
    $state.technical_pass=[bool]$report.technical_pass
    $state.deferred_before_gui=[bool]$report.deferred_before_gui
    $state.deferred_after_gui=[bool]$report.deferred_after_gui
    $state.first_backend_initialization_s=$report.first_backend_initialization_s
    $state.managed_controls_hidden=[bool]$report.managed_controls_hidden
    $state.positive_screen_pass=$report.positive_screen_pass;$state.negative_screen_pass=$report.negative_screen_pass
    if($proc.ExitCode -ne 0 -or !$report.technical_pass -or !$state.deferred_before_gui -or !$state.deferred_after_gui -or !$state.managed_controls_hidden -or $report.positive_screen_pass -ne 6 -or $report.negative_screen_pass -ne 2){throw 'Clean directory smoke failed'}
    $state.candidate_folder=$portable;$state.clean_folder=$clean;$state.assets_folder=$assets
    $state.stage='candidate_ready';$state.success=$true;$rc=0
    Write-Host "Candidate $portable. Assets $assets. NOT published. Complete first-download/manual clean-PC and license review before release."
}catch{$state.error=$_.Exception.Message;Write-Warning $state.error}
finally{
    try{
        $state | ConvertTo-Json -Depth 6 | Set-Content -LiteralPath (Join-Path $out 'session.json') -Encoding UTF8
        $hashes=Get-ChildItem -LiteralPath $out -File | Where-Object {$_.Name -ne 'SHA256_FILES.txt'} | Sort-Object Name | ForEach-Object {"{0}  {1}" -f (Get-FileHash -LiteralPath $_.FullName -Algorithm SHA256).Hash.ToLowerInvariant(),$_.Name}
        $hashes | Set-Content -LiteralPath (Join-Path $out 'SHA256_FILES.txt') -Encoding ascii
        $bundle=Join-Path $root "$name.zip";Compress-Archive -Path (Join-Path $out '*') -DestinationPath $bundle -CompressionLevel Optimal
        Write-Host "Inviare $bundle (anche incompleto). Il candidato rimane locale."
    }finally{foreach($k in $old.Keys){[Environment]::SetEnvironmentVariable($k,$old[$k],'Process')};Pop-Location}
}
exit $rc
