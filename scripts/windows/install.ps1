<#
.SYNOPSIS
  다올 베이커리 MES 설치 스크립트 (재실행해도 안전)
.DESCRIPTION
  전제: PostgreSQL 17 과 Python 3.12 이상이 먼저 설치되어 있어야 합니다.
  수행: 소스 복사 -> 가상환경 -> 패키지 설치 -> config.toml 생성 -> DB/역할 생성 -> 마이그레이션 -> 관리자 계정
.EXAMPLE
  powershell -ExecutionPolicy Bypass -File .\scripts\windows\install.ps1
#>
param(
    [string]$InstallDir = 'C:\DaolMES',
    [string]$PgBin = 'C:\Program Files\PostgreSQL\17\bin',
    [string]$PythonExe = 'py -3.12',
    [string]$DbName = 'daol_mes',
    [string]$DbUser = 'daol',
    [string]$PgSuperUser = 'postgres'
)

$ErrorActionPreference = 'Stop'
$env:PYTHONUTF8 = '1'

function Write-Step([string]$msg) { Write-Host "[설치] $msg" -ForegroundColor Cyan }
function Write-Ok([string]$msg)   { Write-Host "[완료] $msg" -ForegroundColor Green }
function Write-Skip([string]$msg) { Write-Host "[건너뜀] $msg" -ForegroundColor Yellow }

# 외부 프로그램 실행: 종료 코드가 0이 아니면 오류로 중단
function Invoke-Native([string]$exe, [string[]]$arguments) {
    $prev = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try {
        & $exe @arguments 2>&1 | ForEach-Object { Write-Host "$_" }
        $code = $LASTEXITCODE
    } finally { $ErrorActionPreference = $prev }
    if ($code -ne 0) { throw "명령 실패(종료 코드 $code): $exe $($arguments -join ' ')" }
}

function New-RandomString([int]$length) {
    $chars = [char[]]'ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz23456789'
    $bytes = New-Object byte[] $length
    $rng = [System.Security.Cryptography.RandomNumberGenerator]::Create()
    $rng.GetBytes($bytes)
    $rng.Dispose()
    -join ($bytes | ForEach-Object { $chars[$_ % $chars.Length] })
}

$Utf8NoBom = New-Object System.Text.UTF8Encoding($false)

try {
    $SourceDir = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
    $psql = Join-Path $PgBin 'psql.exe'

    # 1. 사전 점검
    Write-Step '사전 조건을 확인합니다 (PostgreSQL, Python).'
    if (-not (Test-Path -LiteralPath $psql)) {
        throw "PostgreSQL 17 을 찾을 수 없습니다. 먼저 설치하거나 -PgBin 경로를 확인하세요. (찾은 경로: $psql)"
    }
    $pyCmd = $null
    $candidates = @($PythonExe, 'python')
    foreach ($cand in $candidates) {
        if (Test-Path -LiteralPath $cand) { $parts = @($cand) } else { $parts = @($cand -split '\s+' | Where-Object { $_ }) }
        if (-not (Get-Command $parts[0] -ErrorAction SilentlyContinue)) { continue }
        $extra = @(); if ($parts.Count -gt 1) { $extra = $parts[1..($parts.Count - 1)] }
        $prev = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
        $ok = & $parts[0] @extra -c "import sys; print(sys.version_info >= (3, 12))" 2>$null
        $ErrorActionPreference = $prev
        if ("$ok".Trim() -eq 'True') { $pyCmd = ,$parts; break }
    }
    if (-not $pyCmd) { throw 'Python 3.12 이상을 찾을 수 없습니다. 설치 후 "Add python.exe to PATH" 를 선택했는지 확인하세요.' }
    $pyParts = $pyCmd[0]
    Write-Ok "Python 확인: $($pyParts -join ' ')"

    # 2. 소스 복사
    Write-Step "프로그램 파일을 $InstallDir 에 배치합니다."
    New-Item -ItemType Directory -Force -Path $InstallDir | Out-Null
    $InstallDir = (Resolve-Path $InstallDir).Path
    if ($InstallDir.TrimEnd('\') -ieq $SourceDir.TrimEnd('\')) {
        Write-Skip '이미 설치 폴더에서 실행 중이므로 복사하지 않습니다.'
    } else {
        $null = robocopy $SourceDir $InstallDir /E /XD .git .venv __pycache__ .superpowers .pytest_cache logs backup /XF config.toml *.pyc /NFL /NDL /NJH /NJS /NP
        if ($LASTEXITCODE -ge 8) { throw "파일 복사에 실패했습니다 (robocopy 코드 $LASTEXITCODE)." }
        $global:LASTEXITCODE = 0
        Write-Ok '파일 복사 완료'
    }
    New-Item -ItemType Directory -Force -Path (Join-Path $InstallDir 'logs') | Out-Null

    # 3. 가상환경
    $venvPy = Join-Path $InstallDir '.venv\Scripts\python.exe'
    Write-Step '파이썬 가상환경을 준비합니다.'
    if (Test-Path -LiteralPath $venvPy) {
        Write-Skip '가상환경이 이미 있습니다.'
    } else {
        $extra = @(); if ($pyParts.Count -gt 1) { $extra = $pyParts[1..($pyParts.Count - 1)] }
        Invoke-Native $pyParts[0] ($extra + @('-m', 'venv', (Join-Path $InstallDir '.venv')))
        Write-Ok '가상환경 생성 완료'
    }

    # 4. 패키지 설치
    Write-Step '필요한 패키지를 설치합니다 (인터넷 연결 필요, 몇 분 걸릴 수 있습니다).'
    Push-Location $InstallDir
    try {
        Invoke-Native $venvPy @('-m', 'pip', 'install', '--upgrade', 'pip')
        Invoke-Native $venvPy @('-m', 'pip', 'install', '-r', 'requirements.lock.txt')
        Invoke-Native $venvPy @('-m', 'pip', 'install', '--force-reinstall', '--no-deps', '.')
    } finally { Pop-Location }
    Write-Ok '패키지 설치 완료'

    # 5. config.toml
    $configPath = Join-Path $InstallDir 'config.toml'
    Write-Step 'config.toml 을 확인합니다.'
    if (Test-Path -LiteralPath $configPath) {
        Write-Skip 'config.toml 이 이미 있어 그대로 사용합니다.'
    } else {
        $dbPassword = New-RandomString 24
        $secretKey = New-RandomString 48
        $text = [System.IO.File]::ReadAllText((Join-Path $InstallDir 'config.example.toml'), [System.Text.Encoding]::UTF8)
        $url = "postgresql+psycopg://${DbUser}:${dbPassword}@localhost:5432/${DbName}"
        $text = [regex]::new('^url\s*=\s*"[^"]*"', 'Multiline').Replace($text, [System.Text.RegularExpressions.MatchEvaluator]{ param($m) "url = `"$url`"" }, 1)
        $text = [regex]::new('^secret_key\s*=\s*"[^"]*"', 'Multiline').Replace($text, [System.Text.RegularExpressions.MatchEvaluator]{ param($m) "secret_key = `"$secretKey`"" }, 1)
        [System.IO.File]::WriteAllText($configPath, $text, $Utf8NoBom)
        Write-Ok 'config.toml 생성 (비밀키·DB 비밀번호 무작위 생성)'
    }
    $cfgText = [System.IO.File]::ReadAllText($configPath, [System.Text.Encoding]::UTF8)
    $m = [regex]::Match($cfgText, '(?m)^url\s*=\s*"[^:"]+://([^:/@"]+):([^@"]*)@([^:/"]+)(?::(\d+))?/([^"]+)"')
    if (-not $m.Success) { throw 'config.toml 의 [db] url 형식을 해석할 수 없습니다.' }
    $dbPasswordCfg = $m.Groups[2].Value
    $dbHost = $m.Groups[3].Value
    $dbPort = if ($m.Groups[4].Success) { $m.Groups[4].Value } else { '5432' }
    if ($dbPasswordCfg -notmatch '^[A-Za-z0-9]+$') { throw 'config.toml 의 DB 비밀번호에 영문/숫자 외 문자가 있어 자동 설정할 수 없습니다. 영문·숫자 비밀번호를 사용하세요.' }

    # 6. DB 역할/데이터베이스
    Write-Step "PostgreSQL 에 역할($DbUser)과 데이터베이스($DbName)를 준비합니다."
    $secure = Read-Host "PostgreSQL 관리자($PgSuperUser) 비밀번호를 입력하세요 (PostgreSQL 설치 때 정한 비밀번호)" -AsSecureString
    $bstr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure)
    try { $superPw = [Runtime.InteropServices.Marshal]::PtrToStringAuto($bstr) }
    finally { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($bstr) }

    function Invoke-Psql([string]$sql, [string]$database = 'postgres') {
        $prev = $ErrorActionPreference
        $ErrorActionPreference = 'Continue'
        $env:PGPASSWORD = $superPw
        try {
            $out = $sql | & $psql -X -q -t -A -v ON_ERROR_STOP=1 -h $dbHost -p $dbPort -U $PgSuperUser -d $database -f - 2>&1
            $code = $LASTEXITCODE
        } finally {
            Remove-Item Env:\PGPASSWORD -ErrorAction SilentlyContinue
            $ErrorActionPreference = $prev
        }
        if ($code -ne 0) { throw "psql 실행 실패: $($out -join ' ') (비밀번호가 맞는지 확인하세요)" }
        return ($out | ForEach-Object { "$_" }) -join "`n"
    }

    $roleExists = (Invoke-Psql "SELECT 1 FROM pg_roles WHERE rolname = '$DbUser';").Trim()
    if ($roleExists -eq '1') {
        Write-Skip "역할 $DbUser 가 이미 있습니다. 비밀번호만 config.toml 과 일치시킵니다."
        $null = Invoke-Psql "ALTER ROLE $DbUser WITH LOGIN PASSWORD '$dbPasswordCfg';"
    } else {
        $null = Invoke-Psql "CREATE ROLE $DbUser WITH LOGIN PASSWORD '$dbPasswordCfg';"
        Write-Ok "역할 $DbUser 생성"
    }
    $dbExists = (Invoke-Psql "SELECT 1 FROM pg_database WHERE datname = '$DbName';").Trim()
    if ($dbExists -eq '1') {
        Write-Skip "데이터베이스 $DbName 가 이미 있습니다."
    } else {
        $null = Invoke-Psql "CREATE DATABASE $DbName OWNER $DbUser ENCODING 'UTF8' TEMPLATE template0 LC_COLLATE 'C' LC_CTYPE 'C';"
        Write-Ok "데이터베이스 $DbName 생성"
    }
    $superPw = $null

    # 7. 마이그레이션
    Write-Step '데이터베이스 테이블을 최신 상태로 만듭니다 (alembic upgrade head).'
    $env:DAOL_MES_CONFIG = $configPath
    Push-Location $InstallDir
    try { Invoke-Native $venvPy @('-m', 'alembic', 'upgrade', 'head') } finally { Pop-Location }
    Write-Ok '마이그레이션 완료'

    # 8. 관리자 계정
    Write-Step '관리자 계정을 만듭니다.'
    $ans = Read-Host '관리자 계정(아이디 admin)을 지금 만드시겠습니까? 이미 만들었다면 N (Y/N)'
    if ($ans -match '^[Yy]') {
        Push-Location $InstallDir
        try {
            $prev = $ErrorActionPreference; $ErrorActionPreference = 'Continue'
            & $venvPy -m daol_mes.cli create-admin --login admin --name 관리자
            $code = $LASTEXITCODE
            $ErrorActionPreference = $prev
        } finally { Pop-Location }
        if ($code -ne 0) { Write-Skip '관리자 계정을 만들지 못했습니다(이미 있을 수 있음). 위 메시지를 확인하세요.' }
        else { Write-Ok '관리자 계정 생성 완료' }
    } else {
        Write-Skip '관리자 계정 생성을 건너뜁니다.'
    }

    Write-Host ''
    Write-Ok '설치가 끝났습니다. 다음 단계: register-services.ps1 (서비스 등록), backup.ps1 -Register (자동 백업)'
}
catch {
    Write-Host ''
    Write-Host "[오류] 설치를 중단합니다: $($_.Exception.Message)" -ForegroundColor Red
    Write-Host '문제를 해결한 뒤 이 스크립트를 다시 실행해도 안전합니다.' -ForegroundColor Red
    exit 1
}
