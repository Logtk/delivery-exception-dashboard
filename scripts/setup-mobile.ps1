# PC起動時に start-with-serve.ps1(streamlit + tailscale serve)を SYSTEM 権限で自動実行する
# タスクスケジューラ登録スクリプト。管理者権限のPowerShellで一度だけ実行する。
#   scripts\setup-mobile.ps1
# 再実行すると既存タスクを上書き登録する(冪等)。

$ErrorActionPreference = "Stop"

$TaskName = "delivery-exception-dashboard-web"
$ProjectRoot = Split-Path -Parent $PSScriptRoot
$ScriptPath = Join-Path $ProjectRoot "scripts\start-with-serve.ps1"

$isAdmin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltinRole]::Administrator)
if (-not $isAdmin) {
    Write-Host "エラー: このスクリプトは管理者権限のPowerShellで実行してください(タスクスケジューラへのSYSTEM権限タスク登録に必要です)。" -ForegroundColor Red
    Write-Host "手順: PowerShellを「管理者として実行」で開き直し、再度 scripts\setup-mobile.ps1 を実行してください。"
    exit 1
}

Write-Host "タスク '$TaskName' を登録します(対象スクリプト: $ScriptPath)"

$existing = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
if ($existing) {
    Write-Host "既存のタスクを解除して再登録します"
    Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
}

$action = New-ScheduledTaskAction -Execute "powershell.exe" `
    -Argument "-NoProfile -ExecutionPolicy Bypass -File `"$ScriptPath`"" `
    -WorkingDirectory $ProjectRoot

# PC起動30秒後に実行(ネットワーク/Tailscaleサービスの初期化待ち)
$trigger = New-ScheduledTaskTrigger -AtStartup
$trigger.Delay = "PT30S"

$principal = New-ScheduledTaskPrincipal -UserId "SYSTEM" -LogonType ServiceAccount -RunLevel Highest

$settings = New-ScheduledTaskSettingsSet `
    -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries `
    -StartWhenAvailable `
    -RestartCount 3 `
    -RestartInterval (New-TimeSpan -Minutes 1) `
    -ExecutionTimeLimit (New-TimeSpan -Seconds 0)

Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger -Principal $principal -Settings $settings `
    -Description "Delivery_exception_dashboard: streamlit run app.py + tailscale serve をPC起動時に自動実行・維持する" | Out-Null

Write-Host "登録完了。次のコマンドで確認・操作できます:" -ForegroundColor Green
Write-Host "  状態確認   : Get-ScheduledTask -TaskName '$TaskName'"
Write-Host "  今すぐ起動 : Start-ScheduledTask -TaskName '$TaskName'"
Write-Host "  ログ確認   : Get-Content '$ProjectRoot\logs\mobile-serve.log' -Tail 30 -Wait"
Write-Host "  登録解除   : Unregister-ScheduledTask -TaskName '$TaskName' -Confirm:`$false"
Write-Host ""
Write-Host "今すぐ動作確認する場合は Start-ScheduledTask を実行してください(次回PC起動時は自動で立ち上がります)。"
