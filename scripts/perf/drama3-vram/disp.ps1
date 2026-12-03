$ErrorActionPreference='SilentlyContinue'
Get-CimInstance Win32_BaseBoard | ForEach-Object { "BOARD|" + $_.Manufacturer + "|" + $_.Product + "|" + $_.Version }
Get-CimInstance Win32_BIOS | ForEach-Object { "BIOS|" + $_.SMBIOSBIOSVersion + "|" + $_.ReleaseDate }
Get-CimInstance -Namespace root\wmi WmiMonitorBasicDisplayParams | ForEach-Object { "ACTIVE|" + $_.InstanceName + "|" + $_.Active }
Add-Type -AssemblyName System.Windows.Forms
[System.Windows.Forms.Screen]::AllScreens | ForEach-Object { "SCREEN|" + $_.DeviceName + "|" + $_.Bounds.Width + "x" + $_.Bounds.Height + "|primary=" + $_.Primary + "|bpp=" + $_.BitsPerPixel }
Get-CimInstance Win32_VideoController | ForEach-Object { "VC|" + $_.Name + "|" + $_.CurrentHorizontalResolution + "x" + $_.CurrentVerticalResolution + "@" + $_.CurrentRefreshRate }
$k='HKCU:\Software\Microsoft\DirectX\UserGpuPreferences'
if (Test-Path $k) { (Get-ItemProperty $k).PSObject.Properties | Where-Object { $_.Name -notlike 'PS*' } | ForEach-Object { "PREF|" + $_.Name + "|" + $_.Value } } else { "PREF|none" }
$g='HKLM:\SYSTEM\CurrentControlSet\Control\GraphicsDrivers'
"HAGS|" + (Get-ItemProperty $g -Name HwSchMode -ErrorAction SilentlyContinue).HwSchMode
Get-Process | Where-Object { $_.ProcessName -match 'obs|firefox|dwm|Broadcast|chrome|msedge|Discord|steam|Teams|Code|claude' } | Group-Object ProcessName | ForEach-Object { "RUN|" + $_.Name + "|" + $_.Count }
