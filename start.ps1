# AgentProject Windows 一键启停脚本
param(
    [switch]$Stop,
    [switch]$WithWorker,
    [switch]$Open
)

$ErrorActionPreference = 'Stop'

$ProjectRoot = if ($PSScriptRoot) { $PSScriptRoot } else { Split-Path -Parent $MyInvocation.MyCommand.Path }
$BackendDir = Join-Path $ProjectRoot 'backend'
$FrontendDir = Join-Path $ProjectRoot 'frontend'

$BackendLog = Join-Path $ProjectRoot 'backend_server.log'
$BackendErrLog = Join-Path $ProjectRoot 'backend_server.err.log'
$WorkerLog = Join-Path $ProjectRoot 'celery_worker.log'
$WorkerErrLog = Join-Path $ProjectRoot 'celery_worker.err.log'
$FrontendLog = Join-Path $ProjectRoot 'frontend_server.log'
$FrontendErrLog = Join-Path $ProjectRoot 'frontend_server.err.log'

$script:ManagedProcesses = @()

function Stop-ProcessTree {
    param([int]$ProcessId)
    if ($ProcessId -le 4) { return }
    try {
        & taskkill.exe /PID $ProcessId /T /F 2>$null | Out-Null
    } catch {
        try {
            Stop-Process -Id $ProcessId -Force -ErrorAction SilentlyContinue
        } catch {}
    }
}

function Stop-PortProcesses {
    param([int[]]$Ports)
    foreach ($port in $Ports) {
        $pids = @()
        try {
            $conns = Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue
            if ($conns) {
                $pids = $conns | Select-Object -ExpandProperty OwningProcess -Unique
            }
        } catch {}

        if (-not $pids -or $pids.Count -eq 0) {
            $lines = & netstat.exe -ano -p TCP 2>$null | Select-String -Pattern "[:\.]$port\s+.*LISTENING\s+(\d+)\s*$"
            foreach ($line in $lines) {
                if ($line.Matches.Count -gt 0) {
                    $pids += [int]$line.Matches[0].Groups[1].Value
                }
            }
            $pids = $pids | Select-Object -Unique
        }

        foreach ($procId in $pids) {
            if ($procId -gt 4) {
                Write-Host "  停止端口 $port 占用进程 (PID: $procId)" -ForegroundColor Yellow
                Stop-ProcessTree -ProcessId $procId
            }
        }
    }
}

function Stop-CeleryWorkers {
    try {
        $procs = Get-CimInstance Win32_Process -ErrorAction SilentlyContinue | Where-Object {
            $_.CommandLine -and $_.CommandLine -match 'config\.celery:celery_app'
        }
        foreach ($p in $procs) {
            Write-Host "  停止旧 Celery Worker (PID: $($p.ProcessId))" -ForegroundColor Yellow
            Stop-ProcessTree -ProcessId $p.ProcessId
        }
    } catch {}
}

function Stop-AllServices {
    Write-Host "`n正在停止所有服务..." -ForegroundColor Red
    foreach ($proc in $script:ManagedProcesses) {
        if ($null -ne $proc) {
            try {
                if (-not $proc.HasExited) {
                    Stop-ProcessTree -ProcessId $proc.Id
                }
            } catch {}
        }
    }
    Stop-PortProcesses -Ports @(5173, 8000)
    Stop-CeleryWorkers
    Write-Host "  已停止" -ForegroundColor Green
}

function Test-TcpPort {
    param(
        [string]$TargetHost = '127.0.0.1',
        [int]$Port,
        [int]$TimeoutMs = 500
    )
    $client = New-Object System.Net.Sockets.TcpClient
    try {
        $iar = $client.BeginConnect($TargetHost, $Port, $null, $null)
        $ok = $iar.AsyncWaitHandle.WaitOne($TimeoutMs, $false)
        if ($ok -and $client.Connected) {
            $client.EndConnect($iar)
            return $true
        }
        return $false
    } catch {
        return $false
    } finally {
        $client.Close()
    }
}

function Resolve-PythonExe {
    $candidates = @(
        (Join-Path $BackendDir '.venv\Scripts\python.exe'),
        (Join-Path $BackendDir 'venv\Scripts\python.exe')
    )
    foreach ($c in $candidates) {
        if (Test-Path $c) { return $c }
    }
    $cmd = Get-Command python -ErrorAction SilentlyContinue
    if ($cmd) { return $cmd.Source }
    throw '未找到可用的 Python 解释器，请确认已安装 Python 或配置 backend\.venv。'
}

function Test-HttpReady {
    param([string]$Url)
    try {
        $resp = Invoke-WebRequest -UseBasicParsing -Uri $Url -TimeoutSec 2 -ErrorAction Stop
        return ($resp.StatusCode -ge 200 -and $resp.StatusCode -lt 500)
    } catch {
        return $false
    }
}

function Show-ErrTail {
    param([string]$Path, [string]$Label)
    if (Test-Path $Path) {
        $tail = Get-Content $Path -Tail 20 -ErrorAction SilentlyContinue
        if ($tail) {
            Write-Host "--- $Label 错误日志 ---" -ForegroundColor Red
            $tail | ForEach-Object { Write-Host $_ }
        }
    }
}

if ($Stop) {
    Write-Host "========================================" -ForegroundColor Cyan
    Write-Host "  AgentProject 停止服务" -ForegroundColor Cyan
    Write-Host "========================================" -ForegroundColor Cyan
    Stop-PortProcesses -Ports @(5173, 8000)
    Stop-CeleryWorkers
    Write-Host "完成" -ForegroundColor Green
    exit 0
}

Write-Host ""
Write-Host "========================================" -ForegroundColor Cyan
Write-Host "  AgentProject 启动脚本 (Windows)" -ForegroundColor Cyan
Write-Host "========================================" -ForegroundColor Cyan

# 1. 停止旧进程
Write-Host "[1/4] 清理旧进程..." -ForegroundColor Yellow
Stop-PortProcesses -Ports @(5173, 8000)
Stop-CeleryWorkers
Start-Sleep -Milliseconds 500
Write-Host "  完成" -ForegroundColor Green

# 2. 检查 Redis 与 Python
Write-Host "[2/4] 检查运行环境..." -ForegroundColor Yellow
$PythonExe = Resolve-PythonExe
Write-Host "  Python: $PythonExe" -ForegroundColor DarkGray
$RedisReady = Test-TcpPort -TargetHost '127.0.0.1' -Port 6379 -TimeoutMs 500
if ($RedisReady) {
    Write-Host "  Redis 127.0.0.1:6379 已就绪" -ForegroundColor Green
} elseif ($WithWorker) {
    Write-Host "  未检测到 Redis，仍按 -WithWorker 尝试启动 Celery Worker" -ForegroundColor Yellow
} else {
    Write-Host "  未检测到 Redis (6379)，后端将自动使用 inline 模式执行报告任务" -ForegroundColor DarkGray
}

try {
    # 3. 启动后端与可选 Worker
    Write-Host "[3/4] 启动 Backend :8000..." -ForegroundColor Yellow
    $backendProc = Start-Process -FilePath $PythonExe `
        -ArgumentList @('-m', 'uvicorn', 'main:app', '--host', '127.0.0.1', '--port', '8000', '--reload') `
        -WorkingDirectory $BackendDir `
        -RedirectStandardOutput $BackendLog `
        -RedirectStandardError $BackendErrLog `
        -WindowStyle Hidden `
        -PassThru
    $script:ManagedProcesses += $backendProc
    Write-Host "  Backend 已启动 (PID: $($backendProc.Id))" -ForegroundColor Green

    if ($RedisReady -or $WithWorker) {
        Write-Host "      启动 Celery Worker..." -ForegroundColor Yellow
        $workerProc = Start-Process -FilePath $PythonExe `
            -ArgumentList @('-m', 'celery', '-A', 'config.celery:celery_app', 'worker', '--loglevel=WARNING', '--pool=solo') `
            -WorkingDirectory $BackendDir `
            -RedirectStandardOutput $WorkerLog `
            -RedirectStandardError $WorkerErrLog `
            -WindowStyle Hidden `
            -PassThru
        $script:ManagedProcesses += $workerProc
        Write-Host "  Worker 已启动 (PID: $($workerProc.Id))" -ForegroundColor Green
    }

    # 4. 启动前端
    Write-Host "[4/4] 启动 Frontend :5173..." -ForegroundColor Yellow
    $nodeModules = Join-Path $FrontendDir 'node_modules'
    if (-not (Test-Path $nodeModules)) {
        Write-Host "  未找到 node_modules，正在执行 npm install..." -ForegroundColor Yellow
        Push-Location $FrontendDir
        try {
            & npm.cmd install
            if ($LASTEXITCODE -ne 0) { throw '前端依赖安装失败' }
        } finally {
            Pop-Location
        }
    }

    $frontendProc = Start-Process -FilePath 'npm.cmd' `
        -ArgumentList @('run', 'dev', '--', '--port', '5173') `
        -WorkingDirectory $FrontendDir `
        -RedirectStandardOutput $FrontendLog `
        -RedirectStandardError $FrontendErrLog `
        -WindowStyle Hidden `
        -PassThru
    $script:ManagedProcesses += $frontendProc
    Write-Host "  Frontend 已启动 (PID: $($frontendProc.Id))" -ForegroundColor Green

    Write-Host ""
    Write-Host "等待服务就绪..." -ForegroundColor Cyan
    $backendOk = $false
    $frontendOk = $false
    for ($i = 1; $i -le 30; $i++) {
        if ($backendProc.HasExited) {
            Show-ErrTail -Path $BackendErrLog -Label 'Backend'
            throw "Backend 进程意外退出 (ExitCode: $($backendProc.ExitCode))"
        }
        if ($frontendProc.HasExited) {
            Show-ErrTail -Path $FrontendErrLog -Label 'Frontend'
            throw "Frontend 进程意外退出 (ExitCode: $($frontendProc.ExitCode))"
        }

        if (-not $backendOk) {
            $backendOk = Test-HttpReady -Url 'http://127.0.0.1:8000/health'
        }
        if (-not $frontendOk) {
            $frontendOk = Test-HttpReady -Url 'http://localhost:5173'
        }

        if ($backendOk -and $frontendOk) {
            Write-Host "[$(Get-Date -Format 'HH:mm:ss')] 前后端均已就绪！" -ForegroundColor Green
            break
        }

        Start-Sleep -Seconds 1
        if ($i -eq 30) {
            Write-Host "[警告] 等待超时，请检查日志文件。" -ForegroundColor Yellow
            Show-ErrTail -Path $BackendErrLog -Label 'Backend'
            Show-ErrTail -Path $FrontendErrLog -Label 'Frontend'
        }
    }

    Write-Host ""
    Write-Host "========================================" -ForegroundColor Green
    Write-Host "  前端  http://localhost:5173" -ForegroundColor Green
    Write-Host "  后端  http://127.0.0.1:8000" -ForegroundColor Green
    Write-Host "  文档  http://127.0.0.1:8000/docs" -ForegroundColor DarkGray
    Write-Host "========================================" -ForegroundColor Green
    Write-Host "  日志文件:" -ForegroundColor DarkGray
    Write-Host "    后端:   $BackendLog" -ForegroundColor DarkGray
    Write-Host "    前端:   $FrontendLog" -ForegroundColor DarkGray
    if ($RedisReady -or $WithWorker) {
        Write-Host "    Worker: $WorkerLog" -ForegroundColor DarkGray
    }
    Write-Host ""
    Write-Host "  按 Ctrl+C 停止所有服务（或另开终端运行 .\start.ps1 -Stop）" -ForegroundColor DarkGray
    Write-Host ""

    if ($Open) {
        Start-Process 'http://localhost:5173'
    }

    while ($true) {
        if ($backendProc.HasExited) {
            Show-ErrTail -Path $BackendErrLog -Label 'Backend'
            throw "Backend 已停止运行 (ExitCode: $($backendProc.ExitCode))"
        }
        if ($frontendProc.HasExited) {
            Show-ErrTail -Path $FrontendErrLog -Label 'Frontend'
            throw "Frontend 已停止运行 (ExitCode: $($frontendProc.ExitCode))"
        }
        Start-Sleep -Seconds 2
    }
} finally {
    Stop-AllServices
}
