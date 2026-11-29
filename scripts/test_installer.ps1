# Real installation cycle on Windows: install, start, use, restart, upgrade, repair, uninstall.
param([string]$Setup = "dist\TITAN-AI-LAB-Setup.exe", [string]$Report = "test-output\installer.json")
$ErrorActionPreference = "Stop"
$results = @()
function Check($name, [scriptblock]$body) {
  try { $d = & $body; $script:results += @{ name = $name; status = "PASS"; detail = "$d" }; Write-Host "PASS $name $d" }
  catch { $script:results += @{ name = $name; status = "FAIL"; detail = "$_" }; Write-Host "FAIL $name $_" }
}
$dir = "$env:LOCALAPPDATA\Programs\TITAN AI LAB"; $exe = "$dir\TITAN-AI-LAB.exe"
$data = Join-Path $env:LOCALAPPDATA "TITAN AI LAB"
# Nothing from the development toolchain may be reachable by the installed program.
$env:PATH = "$env:SystemRoot\System32;$env:SystemRoot"; Remove-Item Env:PYTHONPATH, Env:PYTHONHOME, Env:VIRTUAL_ENV -ErrorAction SilentlyContinue
Remove-Item Env:QT_QPA_PLATFORM -ErrorAction SilentlyContinue  # the real Windows display, as for a user
function Install { $p = Start-Process $Setup -ArgumentList "/VERYSILENT","/SUPPRESSMSGBOXES","/NORESTART","/CURRENTUSER","/TASKS=desktopicon" -Wait -PassThru; if ($p.ExitCode) { throw "exit $($p.ExitCode)" } }
function Smoke($n) { $o = "$env:TEMP\titan-smoke-$n.json"; $p = Start-Process $exe -ArgumentList "--smoke","`"$o`"" -Wait -PassThru; if ($p.ExitCode) { throw "exit $($p.ExitCode) $(if (Test-Path $o) { Get-Content $o -Raw })" }; Get-Content $o -Raw -Encoding UTF8 | ConvertFrom-Json }
Check "install" { Install; if (!(Test-Path $exe)) { throw "executable missing" }; "{0:N0} MB" -f ((Get-ChildItem $dir -Recurse | Measure-Object Length -Sum).Sum / 1MB) }
Check "desktop shortcut" { if (!(Test-Path "$([Environment]::GetFolderPath('Desktop'))\TITAN AI LAB.lnk")) { throw "missing" } }
Check "start menu" { if (!(Test-Path "$([Environment]::GetFolderPath('Programs'))\TITAN AI LAB\TITAN AI LAB.lnk")) { throw "missing" } }
Check "first start, 19 pages, local agent" { $s = Smoke 1; if ($s.platform -ne "windows") { throw "platform $($s.platform)" }; if (!$s.frozen -or $s.core -ne "rust" -or @($s.pages_ms.PSObject.Properties).Count -ne 19) { throw ($s | ConvertTo-Json) }; $script:name = $s.assistant; "start $($s.startup_ms) ms, RAM $($s.rss_mb) MB, display $($s.platform), font $($s.font)"; Copy-Item "$env:TEMP\titan-smoke-1.png" "test-output\screen-windows.png"; $s | ConvertTo-Json -Depth 6 | Set-Content "test-output\smoke-windows.json" -Encoding UTF8 }
Check "database and brains created" { foreach ($f in "titan.db","brains\titan-one.db","brains\titan-two.db","brains\titan-three.db") { if (!(Test-Path "$data\$f")) { throw "$f missing in $data" } } }
Check "restart keeps data" { $s = Smoke 2; if ($s.assistant -ne $script:name) { throw "assistant changed" } }
Check "upgrade over existing" { Install; $s = Smoke 3; if ($s.assistant -ne $script:name) { throw "data lost" } }
Check "repair after damage" { Remove-Item "$dir\_internal\titan-core.exe" -Force; Remove-Item "$dir\_internal\assets" -Recurse -Force; Install; $s = Smoke 4; if ($s.core -ne "rust") { throw "core not repaired" } }
Check "uninstall" { $p = Start-Process "$dir\unins000.exe" -ArgumentList "/VERYSILENT","/NORESTART" -Wait -PassThru; Start-Sleep 5; if (Test-Path $exe) { throw "executable still present" }; if (!(Test-Path "$data\titan.db")) { throw "user data was removed" }; "program removed, user data kept" }
New-Item (Split-Path $Report) -ItemType Directory -Force | Out-Null
@{ platform = "$([Environment]::OSVersion)"; note = "PC restart is simulated by a new process"; results = $results } | ConvertTo-Json -Depth 5 | Set-Content $Report -Encoding UTF8
if ($results | Where-Object { $_.status -eq "FAIL" }) { exit 1 }
