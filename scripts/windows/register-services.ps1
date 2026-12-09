<#
.SYNOPSIS
  NSSM 으로 DaolMES-Collector / DaolMES-Web Windows 서비스를 등록합니다 (관리자 권한 필요, 재실행 안전).
.DESCRIPTION
  NSSM 은 https://nssm.cc 에서 내려받아 압축을 풀고, win64\nssm.exe 경로를 -NssmPath 로 지정합니다.
  서비스를 지우려면 -Uninstall 을 붙입니다.
.EXAMPLE
  .\register-services.ps1 -NssmPath C:\tools\nssm\win64\nssm.exe
  .\register-services.ps1 -NssmPath C:\tools\nssm\win64\nssm.exe -Uninstall
#>
param(
    [string]$InstallDir = 'C:\DaolMES',
    [Parameter(Mandatory = $true)][string]$NssmPath,
    [switch]$Uninstall
)

$ErrorActionPreference = 'Stop'

function Write-Step([string]$msg) { Write-Host "[서비스] $msg" -ForegroundColor Cyan }
function Write-Ok([string]$msg)   { Write-Host "[완료] $msg" -ForegroundColor Green }

function Invoke-Nssm([string[]]$arguments) {
    $prev = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try {
        & $NssmPath @arguments 2>&1 | Out-Null
        $code = $LASTEXITCODE
    } finally { $ErrorActionPreference = $prev }
    if ($code -ne 0) { throw "nssm 실행 실패(종료 코드 $code): nssm $($arguments -join ' ')" }
}

function Remove-ExistingService([string]$name) {
    if (Get-Service -Name $name -ErrorAction SilentlyContinue) {
        Write-Step "기존 서비스 $name 를 중지하고 제거합니다."
        $prev = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
        & $NssmPath stop $name 2>&1 | Out-Null
        $ErrorActionPreference = $prev
        Invoke-Nssm @('remove', $name, 'confirm')
        Write-Ok "$name 제거"
    }
}

try {
    $principal = New-Object Security.Principal.WindowsPrincipal([Security.Principal.WindowsIdentity]::GetCurrent())
    if (-not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
        throw '관리자 권한이 필요합니다. PowerShell 을 "관리자 권한으로 실행" 한 뒤 다시 시도하세요.'
    }
    if (-not (Test-Path -LiteralPath $NssmPath)) {
        throw "nssm.exe 를 찾을 수 없습니다: $NssmPath (https://nssm.cc 에서 내려받아 압축을 푼 뒤 win64\nssm.exe 경로를 지정하세요)"
    }

    $names = @('DaolMES-Collector', 'DaolMES-Web')

    if ($Uninstall) {
        foreach ($n in $names) { Remove-ExistingService $n }
        Write-Ok '서비스를 모두 제거했습니다. (데이터와 설정 파일은 그대로 남아 있습니다)'
        return
    }

    $python = Join-Path $InstallDir '.venv\Scripts\python.exe'
    $config = Join-Path $InstallDir 'config.toml'
    $logs = Join-Path $InstallDir 'logs'
    if (-not (Test-Path -LiteralPath $python)) { throw "가상환경을 찾을 수 없습니다: $python (먼저 install.ps1 을 실행하세요)" }
    if (-not (Test-Path -LiteralPath $config)) { throw "config.toml 을 찾을 수 없습니다: $config (먼저 install.ps1 을 실행하세요)" }
    New-Item -ItemType Directory -Force -Path $logs | Out-Null

    $defs = @(
        @{ Name = 'DaolMES-Collector'; Params = '-m daol_mes.collector'; Display = '다올 MES 수집기 (PLC/저울)' },
        @{ Name = 'DaolMES-Web'; Params = '-m uvicorn daol_mes.web.app:app_factory --factory --host 0.0.0.0 --port 8000'; Display = '다올 MES 웹 서버' }
    )

    foreach ($d in $defs) {
        $n = $d.Name
        Remove-ExistingService $n
        Write-Step "서비스 $n 를 등록합니다."
        Invoke-Nssm @('install', $n, $python, $d.Params)
        Invoke-Nssm @('set', $n, 'AppDirectory', $InstallDir)
        Invoke-Nssm @('set', $n, 'DisplayName', $d.Display)
        Invoke-Nssm @('set', $n, 'AppEnvironmentExtra', "DAOL_MES_CONFIG=$config", 'PYTHONUTF8=1')
        Invoke-Nssm @('set', $n, 'Start', 'SERVICE_AUTO_START')
        Invoke-Nssm @('set', $n, 'AppExit', 'Default', 'Restart')
        Invoke-Nssm @('set', $n, 'AppRestartDelay', '5000')
        Invoke-Nssm @('set', $n, 'AppStdout', (Join-Path $logs "$n.out.log"))
        Invoke-Nssm @('set', $n, 'AppStderr', (Join-Path $logs "$n.err.log"))
        Invoke-Nssm @('set', $n, 'AppRotateFiles', '1')
        Invoke-Nssm @('set', $n, 'AppRotateOnline', '1')
        Invoke-Nssm @('set', $n, 'AppRotateBytes', '10485760')
        # PostgreSQL 서비스가 먼저 시작되도록 (서비스 이름이 다르면 건너뜀)
        $pg = Get-Service -Name 'postgresql-x64-17' -ErrorAction SilentlyContinue
        if ($pg) { Invoke-Nssm @('set', $n, 'DependOnService', 'postgresql-x64-17') }
        Write-Ok "$n 등록 완료"
    }

    foreach ($d in $defs) {
        Write-Step "서비스 $($d.Name) 를 시작합니다."
        Start-Service -Name $d.Name
        Write-Ok "$($d.Name) 시작됨"
    }
    Write-Host ''
    Write-Ok '모든 서비스가 등록되었습니다. 브라우저에서 http://localhost:8000 으로 확인하세요.'
}
catch {
    Write-Host ''
    Write-Host "[오류] 서비스 등록을 중단합니다: $($_.Exception.Message)" -ForegroundColor Red
    exit 1
}
