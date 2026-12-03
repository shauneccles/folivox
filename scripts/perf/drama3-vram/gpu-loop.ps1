$ErrorActionPreference='SilentlyContinue'
for ($i=0; $i -lt 240; $i++) {
  $c = Get-Counter -Counter '\GPU Adapter Memory(*)\Dedicated Usage','\GPU Process Memory(*)\Dedicated Usage'
  $t = $c.Timestamp.ToString('o')
  $ad = 0; $procs = @{}
  foreach ($s in $c.CounterSamples) {
    $p = $s.Path.ToLower()
    if ($p -like '*gpu adapter memory*') { if ($s.CookedValue -gt $ad) { $ad = $s.CookedValue }; continue }
    if ($s.CookedValue -le 0 -or $s.CookedValue -gt 20GB) { continue }
    if ($s.InstanceName -match 'pid_(\d+)_luid_0x00000000_0x00014c06') {
      $n = (Get-Process -Id ([int]$Matches[1]) -ErrorAction SilentlyContinue).ProcessName
      if (-not $n) { $n = 'pid' + $Matches[1] }
      $procs[$n] = [math]::Round(($procs[$n] + $s.CookedValue/1MB),0)
    }
  }
  $top = ($procs.GetEnumerator() | Sort-Object Value -Descending | Select-Object -First 8 | ForEach-Object { $_.Key + '=' + $_.Value }) -join ' '
  [Console]::Out.WriteLine($t + '|adapter=' + [math]::Round($ad/1MB,0) + '|' + $top); [Console]::Out.Flush()
  Start-Sleep -Seconds 55
}
