[CmdletBinding()]
param(
  [Parameter(Mandatory=$true)][string]$Python,
  [Parameter(Mandatory=$true)][string]$Assets,
  [Parameter(Mandatory=$true)][string]$E5,
  [Parameter(Mandatory=$true)][string]$OutputRoot,
  [ValidateSet(8,16)][int]$Cases = 8,
  [ValidateSet('cpu','gpu')][string]$Device = 'cpu',
  [switch]$AllowGPU
)
$ErrorActionPreference = 'Stop'
if ($Device -eq 'gpu' -and -not $AllowGPU) { throw 'GPU requires explicit coordination and -AllowGPU.' }
$Root = Split-Path -Parent $PSScriptRoot
$OutputRoot = [IO.Path]::GetFullPath($OutputRoot)
$Zip = "$OutputRoot.zip"
if ((Test-Path -LiteralPath $OutputRoot) -or (Test-Path -LiteralPath $Zip)) { throw 'Output already exists. Choose a new directory.' }
New-Item -ItemType Directory -Path $OutputRoot | Out-Null
$Log = Join-Path $OutputRoot 'console.txt'
$Run = Join-Path $OutputRoot 'run'
$Code = 2
Push-Location $Root
try {
  & $Python tools/verify_source_manifest.py *> (Join-Path $OutputRoot 'pre_manifest.txt')
  if ($LASTEXITCODE -ne 0) { throw 'Source manifest failed' }
  $Arguments = @('-m','tools.pilot_rag_005','--assets',$Assets,'--e5',$E5,'--out',$Run,'--device',$Device,'--cases',"$Cases")
  if ($AllowGPU) { $Arguments += '--allow-gpu' }
  & $Python @Arguments 2>&1 | Tee-Object -FilePath $Log -Append
  $Code = $LASTEXITCODE
} catch {
  $_ | Out-String | Add-Content -LiteralPath $Log
  $Code = 2
} finally {
  try {
    & $Python tools/verify_source_manifest.py *> (Join-Path $OutputRoot 'post_manifest.txt')
    if ($LASTEXITCODE -ne 0) { $Code = 2 }
  } catch { $_ | Out-String | Add-Content -LiteralPath $Log; $Code = 2 }
  Pop-Location
  Set-Content -LiteralPath (Join-Path $OutputRoot 'exit_code.txt') -Value $Code
  Compress-Archive -LiteralPath $OutputRoot -DestinationPath $Zip
  $Hash = (Get-FileHash -LiteralPath $Zip -Algorithm SHA256).Hash.ToLowerInvariant()
  Set-Content -LiteralPath "$Zip.sha256" -Value "$Hash  $([IO.Path]::GetFileName($Zip))" -Encoding ascii
  Write-Host "Export: $Zip ($Hash)"
}
exit $Code
