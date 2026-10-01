# Streamlitサーバーと tailscale serve を並行起動し、以後も定期ヘルスチェックで維持する常駐スクリプト。
# タスクスケジューラから SYSTEM 権限・PC起動時トリガーで実行される想定(setup-mobile.ps1 が登録する)。
# 単体でも動作確認用に手動実行できる: powershell -ExecutionPolicy Bypass -File scripts/start-with-serve.ps1

$ErrorActionPreference = "Stop"

$ProjectRoot = Split-Path -Parent $PSScriptRoot
$LogDir = Join-Path $ProjectRoot "logs"
$LogFile = Join-Path $LogDir "mobile-serve.log"
$Port = 3018
# 他の常駐PWAと重ならないHTTPSポート(3012=443, 3013=8443, 3014=8444, 3015=8445, 3016=8446, 3017=8447 が使用中)
$ServePort = 8448
# SYSTEM権限のタスクはPATHにpythonが無いことがあるため、絶対パスを scripts/python_path.txt(Git管理外)に1行で書いておく。無ければ PATH 上の python を使う。
$PythonPathFile = Join-Path $PSScriptRoot "python_path.txt"
if (Test-Path $PythonPathFile) { $PythonExe = (Get-Content $PythonPathFile -TotalCount 1).Trim() } else { $PythonExe = "python" }
$TailscaleExe = "C:\Program Files\Tailscale\tailscale.exe"
$HealthCheckIntervalSeconds = 300
$StartupTimeoutSeconds = 60

if (-not (Test-Path $LogDir)) {
    New-Item -ItemType Directory -Path $LogDir | Out-Null
}

function Write-Log {
    param([string]$Message)
    $line = "[{0}] {1}" -f (Get-Date -Format "yyyy-MM-dd HH:mm:ss"), $Message
    Add-Content -Path $LogFile -Value $line
    Write-Host $line
}

function Test-PortOpen {
    param([int]$PortNumber)
    try {
        $client = New-Object System.Net.Sockets.TcpClient
        $result = $client.BeginConnect("127.0.0.1", $PortNumber, $null, $null)
        $success = $result.AsyncWaitHandle.WaitOne(1000)
        if ($success -and $client.Connected) {
            $client.Close()
            return $true
        }
        $client.Close()
        return $false
    } catch {
        return $false
    }
}

function Start-AppServer {
    Write-Log "streamlit run app.py を起動します"
    $process = Start-Process -FilePath $PythonExe -ArgumentList "-m", "streamlit", "run", "app.py", "--server.port", "$Port", "--server.address", "127.0.0.1", "--server.headless", "true", "--browser.gatherUsageStats", "false" `
        -WorkingDirectory $ProjectRoot `
        -RedirectStandardOutput (Join-Path $LogDir "streamlit.out.log") `
        -RedirectStandardError (Join-Path $LogDir "streamlit.err.log") `
        -WindowStyle Hidden -PassThru
    return $process
}

function Wait-ForServerReady {
    param([int]$TimeoutSeconds)
    $elapsed = 0
    while ($elapsed -lt $TimeoutSeconds) {
        if (Test-PortOpen -PortNumber $Port) {
            Write-Log "ポート $Port の起動を確認しました($elapsed 秒)"
            return $true
        }
        Start-Sleep -Seconds 3
        $elapsed += 3
    }
    return $false
}

function Invoke-TailscaleServe {
    Write-Log "tailscale serve を設定します"
    try {
        # 注意: ネイティブexeに 2>&1 を使うと、PowerShell 5.1ではstderrの各行が
        # NativeCommandError(終了扱いのエラー)になり、$ErrorActionPreference="Stop"と
        # 組み合わさった瞬間にスクリプト全体が無言で落ちる罠がある。stderrは素通しにする。
        $output = & $TailscaleExe serve --bg --https=$ServePort "http://localhost:$Port" 2>$null
        $exitCode = $LASTEXITCODE
    } catch {
        Write-Log "警告: tailscale serve の呼び出し自体に失敗しました: $($_.Exception.Message)"
        return
    }
    if ($output) {
        $output | ForEach-Object { Write-Log "  tailscale: $_" }
    }
    if ($exitCode -ne 0) {
        Write-Log "警告: tailscale serve がエラー終了しました(ExitCode=$exitCode)"
    }
}

try {
    Write-Log "===== start-with-serve.ps1 開始 ====="

    $appProcess = Start-AppServer

    if (-not (Wait-ForServerReady -TimeoutSeconds $StartupTimeoutSeconds)) {
        Write-Log "エラー: $StartupTimeoutSeconds 秒待ってもポート $Port が応答しませんでした。streamlit.err.log を確認してください。"
        exit 1
    }

    Invoke-TailscaleServe

    Write-Log "起動完了。以後 $HealthCheckIntervalSeconds 秒ごとにヘルスチェックします。"

    # 維持ループ: Streamlitプロセスが落ちている、またはポートが応答しない場合は再起動する
    while ($true) {
        Start-Sleep -Seconds $HealthCheckIntervalSeconds

        $processAlive = $appProcess -and -not $appProcess.HasExited
        $portOpen = Test-PortOpen -PortNumber $Port

        if ($processAlive -and $portOpen) {
            Write-Log "ヘルスチェックOK(PID=$($appProcess.Id))"
            continue
        }

        Write-Log "ヘルスチェックNG(プロセス生存=$processAlive, ポート応答=$portOpen)。再起動します。"

        if ($appProcess -and -not $appProcess.HasExited) {
            Stop-Process -Id $appProcess.Id -Force -ErrorAction SilentlyContinue
        }

        $appProcess = Start-AppServer

        if (Wait-ForServerReady -TimeoutSeconds $StartupTimeoutSeconds) {
            Invoke-TailscaleServe
        } else {
            Write-Log "エラー: 再起動後もポート $Port が応答しません。次のヘルスチェックで再試行します。"
        }
    }
} catch {
    # 想定外の例外もログに残す(サイレントクラッシュを防ぐ)。タスクスケジューラはコンソール出力を保存しないため。
    Write-Log "致命的エラーでスクリプトが終了します: $($_.Exception.Message)"
    Write-Log $_.ScriptStackTrace
    exit 1
}
