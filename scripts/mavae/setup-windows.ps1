<#
  Mavae Home - turn a Windows PC into an always-on Mavae device
  (Surface Pro, laptop, all-in-one, mini PC with a touch screen... anything that runs Edge).

  What it does (for the Windows user you run it as; no admin needed):
    1. Opens Mavae Home full screen in Edge app mode every time you sign in to Windows.
       It uses its own Edge profile (C:\MavaeHome\edge-profile) so the Home Hub sign-in is remembered.
    2. Stops the screen and the PC from sleeping while plugged in.
    3. Dims the screen at night and brightens it in the morning (built-in screens only).
    4. Keeps Edge running in the background, so Mavae messages still pop up as Windows
       notifications when the Mavae Home window is closed.

  Run it from PowerShell on the device:
    powershell -ExecutionPolicy Bypass -File .\setup-windows.ps1
  Options:
    -Url "https://hub.millitop.net/mavae"   page to open
    -NightTime "20:30" -MorningTime "06:30" when to dim / brighten
    -NightBrightness 5 -DayBrightness 70    percent
    -Uninstall                              remove everything this script added
#>
param(
    [string]$Url = "https://hub.millitop.net/mavae",
    [string]$NightTime = "20:30",
    [string]$MorningTime = "06:30",
    [ValidateRange(0, 100)][int]$NightBrightness = 5,
    [ValidateRange(0, 100)][int]$DayBrightness = 70,
    [switch]$Uninstall
)

$ErrorActionPreference = "Stop"
$Root = "C:\MavaeHome"
$Startup = [Environment]::GetFolderPath("Startup")
$Shortcut = Join-Path $Startup "Mavae Home.lnk"
$Desktop = Join-Path ([Environment]::GetFolderPath("Desktop")) "Mavae Home.lnk"
$TaskNight = "Mavae Home - dim at night"
$TaskDay = "Mavae Home - brighten in the morning"

if ($Uninstall) {
    Remove-Item $Shortcut, $Desktop -ErrorAction SilentlyContinue
    Unregister-ScheduledTask -TaskName $TaskNight -Confirm:$false -ErrorAction SilentlyContinue
    Unregister-ScheduledTask -TaskName $TaskDay -Confirm:$false -ErrorAction SilentlyContinue
    powercfg /change monitor-timeout-ac 10 | Out-Null
    powercfg /change standby-timeout-ac 30 | Out-Null
    Remove-ItemProperty -Path 'HKCU:\Software\Policies\Microsoft\Edge' -Name 'BackgroundModeEnabled' -ErrorAction SilentlyContinue
    Write-Host "Removed. (The Edge profile in $Root was kept; delete that folder to forget the sign-in.)"
    return
}

# --- 1. Edge in app mode at sign-in ------------------------------------------
$edge = @(
    "${env:ProgramFiles(x86)}\Microsoft\Edge\Application\msedge.exe",
    "$env:ProgramFiles\Microsoft\Edge\Application\msedge.exe"
) | Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $edge) { throw "Microsoft Edge was not found. Install Edge and run this again." }

New-Item -ItemType Directory -Force -Path "$Root\edge-profile" | Out-Null
# --app: no tabs or address bar. Not --kiosk, because kiosk mode is InPrivate and would forget the sign-in.
$edgeArgs = "--app=`"$Url`" --start-fullscreen --user-data-dir=`"$Root\edge-profile`" " +
            "--autoplay-policy=no-user-gesture-required --no-first-run --disable-features=Translate " +
            "--overscroll-history-navigation=0 --disable-pinch"
$shell = New-Object -ComObject WScript.Shell
foreach ($path in @($Shortcut, $Desktop)) {
    $lnk = $shell.CreateShortcut($path)
    $lnk.TargetPath = $edge
    $lnk.Arguments = $edgeArgs
    $lnk.WorkingDirectory = $Root
    $lnk.Description = "Mavae Home"
    $lnk.Save()
}
Write-Host "OK  Mavae Home opens at sign-in (and there's a 'Mavae Home' icon on the desktop)."

# --- 2. Never sleep while plugged in ------------------------------------------
powercfg /change monitor-timeout-ac 0 | Out-Null
powercfg /change standby-timeout-ac 0 | Out-Null
powercfg /change hibernate-timeout-ac 0 | Out-Null
Write-Host "OK  Screen and PC stay on while plugged in (battery settings unchanged)."

# --- 3. Night / morning brightness ---------------------------------------------
function New-BrightnessTask([string]$Name, [string]$At, [int]$Level) {
    $cmd = "Get-CimInstance -Namespace root/WMI -ClassName WmiMonitorBrightnessMethods -ErrorAction SilentlyContinue | " +
           "ForEach-Object { Invoke-CimMethod -InputObject `$_ -MethodName WmiSetBrightness -Arguments @{ Timeout = 1; Brightness = $Level } }"
    $action = New-ScheduledTaskAction -Execute "powershell.exe" -Argument "-NoProfile -WindowStyle Hidden -Command `"$cmd`""
    $trigger = New-ScheduledTaskTrigger -Daily -At $At
    $settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable
    Register-ScheduledTask -TaskName $Name -Action $action -Trigger $trigger -Settings $settings -Force | Out-Null
}
$hasBuiltInScreen = @(Get-CimInstance -Namespace root/WMI -ClassName WmiMonitorBrightnessMethods -ErrorAction SilentlyContinue).Count -gt 0
if ($hasBuiltInScreen) {
    New-BrightnessTask $TaskNight $NightTime $NightBrightness
    New-BrightnessTask $TaskDay $MorningTime $DayBrightness
    Write-Host "OK  Brightness: $NightBrightness% at $NightTime, $DayBrightness% at $MorningTime."
} else {
    Write-Host "--  This screen doesn't allow brightness control from Windows (external monitor?). Skipped."
    Write-Host "    Mavae Home's own Night mode still turns the page almost black."
}

# --- 4. Edge keeps running in the background (for notifications) -------------------
$edgePolicy = 'HKCU:\Software\Policies\Microsoft\Edge'
New-Item -Path $edgePolicy -Force | Out-Null
New-ItemProperty -Path $edgePolicy -Name 'BackgroundModeEnabled' -Value 1 -PropertyType DWord -Force | Out-Null
Write-Host "OK  Edge keeps running in the background, so Mavae messages arrive even when the window is closed."

Write-Host ""
Write-Host "Next steps:"
Write-Host "  1. Double-click 'Mavae Home' on the desktop and sign in to Home Hub once."
Write-Host "  2. Give the device a name and room when it asks (Settings gear, top right)."
Write-Host "  3. Allow the microphone (voice messages, Hey Mavae) and notifications when asked."
Write-Host "     Check Windows Settings > System > Notifications: Microsoft Edge on, Do not disturb off."
Write-Host "  4. Optional: have Windows sign in by itself after a restart (run 'netplwiz' and untick"
Write-Host "     'Users must enter a user name and password'), and set Windows Update active hours."
