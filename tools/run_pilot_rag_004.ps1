[CmdletBinding()]
param(
  [Parameter(Mandatory=$true)][string]$Python,
  [Parameter(Mandatory=$true)][string]$Assets,
  [Parameter(Mandatory=$true)][string]$OutputRoot,
  [ValidateSet(8,16)][int]$Cases = 8,
  [ValidateSet('cpu','gpu')][string]$Device = 'cpu',
  [switch]$AllowGPU
)
$ErrorActionPreference = 'Stop'
if ($Device -eq 'gpu' -and -not $AllowGPU) { throw 'GPU requires explicit coordination and -AllowGPU.' }
$Root = Split-Path -Parent $PSScriptRoot
$OutputRoot = [IO.Path]::GetFullPath($OutputRoot)
if (Test-Path -LiteralPath $OutputRoot) { throw 'OutputRoot already exists. Choose a new directory.' }
New-Item -ItemType Directory -Path $OutputRoot | Out-Null
$Log = Join-Path $OutputRoot 'console.txt'
$Run = Join-Path $OutputRoot 'run'
$Zip = "$OutputRoot.zip"
$Code = 2
Push-Location $Root
try {
  & $Python tools/verify_source_manifest.py *>> $Log
  if ($LASTEXITCODE -ne 0) { throw 'Source manifest failed' }
  $Arguments = @('-m','tools.pilot_rag_004','--assets',$Assets,'--out',$Run,'--device',$Device,'--cases',"$Cases")
  if ($AllowGPU) { $Arguments += '--allow-gpu' }
  # Do not retry failed generations or stop processes owned by the other branch.
  & $Python @Arguments 2>&1 | Tee-Object -FilePath $Log -Append
  $Code = $LASTEXITCODE
} catch {
  $_ | Out-String | Add-Content -LiteralPath $Log
  $Code = 2
} finally {
  Pop-Location
  Set-Content -LiteralPath (Join-Path $OutputRoot 'exit_code.txt') -Value $Code
  if (Test-Path -LiteralPath $Zip) { throw "Export already exists: $Zip" }
  Compress-Archive -LiteralPath $OutputRoot -DestinationPath $Zip
  Get-FileHash -LiteralPath $Zip -Algorithm SHA256 | Format-List
  Write-Host "Export: $Zip"
}
exit $Code
