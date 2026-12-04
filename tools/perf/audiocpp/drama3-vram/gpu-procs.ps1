$ErrorActionPreference='SilentlyContinue'
$c = Get-Counter -Counter '\GPU Process Memory(*)\Dedicated Usage','\GPU Process Memory(*)\Shared Usage','\GPU Adapter Memory(*)\Dedicated Usage','\GPU Adapter Memory(*)\Shared Usage'
$rows = @{}
foreach ($s in $c.CounterSamples) {
  $p = $s.Path.ToLower()
  if ($p -like '*gpu adapter memory*') { "ADAPTER|" + $s.InstanceName + "|" + ($(if ($p.EndsWith('dedicated usage')) {'ded'} else {'sh'})) + "|" + [math]::Round($s.CookedValue/1MB,1); continue }
  if ($s.CookedValue -le 0) { continue }
  if ($s.InstanceName -match 'pid_(\d+)_luid_(0x[0-9a-f]+_0x[0-9a-f]+)') {
    $procId = [int]$Matches[1]; $luid = $Matches[2]
    $k = "$procId|$luid"
    if (-not $rows.ContainsKey($k)) { $rows[$k] = @{ded=0.0; sh=0.0} }
    if ($p.EndsWith('dedicated usage')) { $rows[$k].ded += $s.CookedValue } else { $rows[$k].sh += $s.CookedValue }
  }
}
foreach ($k in $rows.Keys) {
  $procId = [int]$k.Split('|')[0]
  $name = (Get-Process -Id $procId -ErrorAction SilentlyContinue).ProcessName
  "PROC|" + $k + "|" + $name + "|" + [math]::Round($rows[$k].ded/1MB,1) + "|" + [math]::Round($rows[$k].sh/1MB,1)
}
Get-CimInstance -Namespace root\wmi WmiMonitorID | ForEach-Object { "MON|" + (($_.UserFriendlyName | Where-Object { $_ -ne 0 } | ForEach-Object { [char]$_ }) -join '') + "|" + $_.InstanceName }
Get-CimInstance -Namespace root\wmi WmiMonitorConnectionParams | ForEach-Object { "CONN|" + $_.InstanceName + "|" + $_.VideoOutputTechnology }
