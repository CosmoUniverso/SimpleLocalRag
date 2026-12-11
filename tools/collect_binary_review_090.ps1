# Collect only distribution metadata from the unmodified dist directory, not a live workspace.
param(
 [string]$Portable = "$env:USERPROFILE\Downloads\SimpleLocalRAG_0290\dist\public-090-20261211_220708_350\SimpleLocalRAG",
 [string]$Output = "$env:USERPROFILE\Downloads"
)
$ErrorActionPreference = 'Stop'
$root = (Resolve-Path -LiteralPath $Portable).Path.TrimEnd('\')
$exe = Join-Path $root 'SimpleLocalRAG.exe'
if ((Get-FileHash -LiteralPath $exe -Algorithm SHA256).Hash.ToLowerInvariant() -ne '9df2bc1290e704c5e429f1ebf3c164918b74a8292eb745f2678fb7bc9a4093a1') { throw 'Wrong 0290 executable' }
$manifest = Join-Path $root 'PORTABLE_MANIFEST.sha256'
if (!(Test-Path -LiteralPath $manifest -PathType Leaf)) { throw 'Missing original manifest' }
$stamp = Get-Date -Format 'yyyyMMdd_HHmmss_fff'
$outRoot = (Resolve-Path -LiteralPath $Output).Path
$temp = Join-Path $outRoot "binary_review_090_$stamp"
New-Item -ItemType Directory -Path $temp | Out-Null
Copy-Item -LiteralPath $manifest -Destination $temp
$entries = @(Get-Content -LiteralPath $manifest -Encoding UTF8 | ForEach-Object {
 if ($_ -notmatch '^([a-fA-F0-9]{64})  (.+)$') { throw 'Invalid manifest row' }
 $hash = $Matches[1]; $rel = $Matches[2]
 if ([IO.Path]::IsPathRooted($rel) -or $rel -match '(^|[/\\])\.\.([/\\]|$)') { throw 'Unsafe manifest path' }
 $file = Get-Item -LiteralPath (Join-Path $root $rel)
 if ($file.PSIsContainer -or ($file.Attributes -band [IO.FileAttributes]::ReparsePoint)) { throw 'Unexpected file type' }
 if ($file.Extension -in '.dll','.exe','.pyd') {
  [pscustomobject]@{ path=$rel; size=$file.Length; manifest_sha256=$hash; actual_sha256=(Get-FileHash -LiteralPath $file.FullName -Algorithm SHA256).Hash.ToLowerInvariant(); file_version=$file.VersionInfo.FileVersion; product_version=$file.VersionInfo.ProductVersion; company=$file.VersionInfo.CompanyName; product=$file.VersionInfo.ProductName }
 }
})
$entries | ConvertTo-Json -Depth 4 | Set-Content -LiteralPath (Join-Path $temp 'native_files.json') -Encoding UTF8
$noticeNames = @(Get-Content -LiteralPath $manifest -Encoding UTF8 | Where-Object { $_ -match '(?i)license|licence|notice|copyright|copying|dist-info[/\\]METADATA' })
$noticeNames | Set-Content -LiteralPath (Join-Path $temp 'notice_paths.txt') -Encoding UTF8
$bad = @($entries | Where-Object { $_.actual_sha256 -ne $_.manifest_sha256 })
[ordered]@{patch='0290'; native_files=$entries.Count; native_hash_mismatches=$bad.Count; scope='sealed distribution metadata; no user workspace or binaries copied'} | ConvertTo-Json | Set-Content -LiteralPath (Join-Path $temp 'summary.json') -Encoding UTF8
$zip = "$temp.zip"
Compress-Archive -Path "$temp\*" -DestinationPath $zip
Write-Host "Review report: $zip"
if ($bad.Count) { Write-Warning 'Some native file hashes do not match the baseline manifest.' }
