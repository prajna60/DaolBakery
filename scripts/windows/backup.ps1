<#
.SYNOPSIS
  쁘다마래 MES 데이터베이스 백업 (pg_dump) 및 오래된 백업 삭제
.DESCRIPTION
  파일명: daol_mes_YYYYMMDD_HHmm.dump (OutDir 에 저장, KeepDays 일 지난 *.dump 삭제)
  -WhatIf   실제 실행 없이 저장될 파일명과 삭제될 파일만 표시
  -InstallDir 자동 백업 등록 시 스크립트가 있어야 하는 설치 폴더
  -Register 매일 23:30 에 자동 실행하는 작업 스케줄러 작업(SYSTEM 계정)을 등록 (관리자 권한 필요)
  DB 비밀번호는 config.toml 의 [db] url 에서 읽습니다.
#>
param(
    [string]$OutDir = 'C:\DaolMES\backup',
    [int]$KeepDays = 30,
    [string]$PgBin = 'C:\Program Files\PostgreSQL\17\bin',
    [string]$DbName = 'daol_mes',
    [string]$DbUser = 'daol',
    [string]$InstallDir = 'C:\DaolMES',
    [string]$ConfigPath = 'C:\DaolMES\config.toml',
    [switch]$WhatIf,
    [switch]$Register
)

$ErrorActionPreference = 'Stop'
$Utf8NoBom = New-Object System.Text.UTF8Encoding($false)

function Write-Log([string]$msg) {
    $line = '{0:yyyy-MM-dd HH:mm:ss} {1}' -f (Get-Date), $msg
    Write-Host $line
    if (-not $WhatIf) {
        New-Item -ItemType Directory -Force -Path $OutDir | Out-Null
        [System.IO.File]::AppendAllText((Join-Path $OutDir 'backup.log'), $line + "`r`n", $Utf8NoBom)
    }
}

try {
    $fileName = 'daol_mes_{0:yyyyMMdd_HHmm}.dump' -f (Get-Date)
    $target = Join-Path $OutDir $fileName
    $cutoff = (Get-Date).AddDays(-$KeepDays)

    # 작업 스케줄러 등록
    if ($Register) {
        if ($WhatIf) {
            Write-Host "[WhatIf] 작업 'DaolMES-Backup' 을 매일 23:30 에 SYSTEM 계정으로 등록합니다: $PSCommandPath"
        } else {
            $principalCheck = New-Object Security.Principal.WindowsPrincipal([Security.Principal.WindowsIdentity]::GetCurrent())
            if (-not $principalCheck.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
                throw '관리자 권한이 필요합니다. PowerShell 을 "관리자 권한으로 실행" 하세요.'
            }
            $installFull = [System.IO.Path]::GetFullPath($InstallDir).TrimEnd('\') + '\'
            if (-not ([System.IO.Path]::GetFullPath($PSCommandPath)).StartsWith($installFull, [System.StringComparison]::OrdinalIgnoreCase)) {
                throw "자동 백업은 설치 폴더($InstallDir)에 있는 스크립트로만 등록할 수 있습니다. $InstallDir\scripts\windows\backup.ps1 로 다시 실행하세요."
            }
            $argLine = '-NoProfile -ExecutionPolicy Bypass -File "{0}" -OutDir "{1}" -KeepDays {2} -PgBin "{3}" -DbName {4} -DbUser {5} -ConfigPath "{6}"' -f `
                $PSCommandPath, $OutDir, $KeepDays, $PgBin, $DbName, $DbUser, $ConfigPath
            $action = New-ScheduledTaskAction -Execute 'powershell.exe' -Argument $argLine
            $trigger = New-ScheduledTaskTrigger -Daily -At '23:30'
            $principal = New-ScheduledTaskPrincipal -UserId 'SYSTEM' -LogonType ServiceAccount -RunLevel Highest
            $settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -ExecutionTimeLimit (New-TimeSpan -Hours 2)
            Register-ScheduledTask -TaskName 'DaolMES-Backup' -Action $action -Trigger $trigger -Principal $principal -Settings $settings -Force | Out-Null
            Write-Host "[완료] 매일 23:30 자동 백업 작업(DaolMES-Backup)을 등록했습니다. 백업 폴더: $OutDir"
        }
        return
    }

    # 삭제 대상
    $old = @()
    if (Test-Path -LiteralPath $OutDir) {
        $old = @(Get-ChildItem -LiteralPath $OutDir -Filter 'daol_mes_*.dump' -File | Where-Object { $_.LastWriteTime -lt $cutoff })
    }

    if ($WhatIf) {
        Write-Host "[WhatIf] 생성할 파일: $target"
        Write-Host "[WhatIf] 보존 기간: $KeepDays 일 (기준 시각 $('{0:yyyy-MM-dd HH:mm}' -f $cutoff) 이전 파일 삭제)"
        if ($old.Count -eq 0) { Write-Host '[WhatIf] 삭제할 파일: 없음' }
        else { $old | ForEach-Object { Write-Host "[WhatIf] 삭제할 파일: $($_.FullName)" } }
        return
    }

    $pgDump = Join-Path $PgBin 'pg_dump.exe'
    if (-not (Test-Path -LiteralPath $pgDump)) { throw "pg_dump.exe 를 찾을 수 없습니다: $pgDump" }
    if (-not (Test-Path -LiteralPath $ConfigPath)) { throw "config.toml 을 찾을 수 없습니다: $ConfigPath" }

    $cfg = [System.IO.File]::ReadAllText($ConfigPath, [System.Text.Encoding]::UTF8)
    $m = [regex]::Match($cfg, '(?m)^url\s*=\s*"[^:"]+://([^:/@"]+):([^@"]*)@([^:/"]+)(?::(\d+))?/([^"]+)"')
    if (-not $m.Success) { throw 'config.toml 의 [db] url 을 해석할 수 없습니다.' }
    $dbPassword = [Uri]::UnescapeDataString($m.Groups[2].Value)
    $dbHost = $m.Groups[3].Value
    $dbPort = if ($m.Groups[4].Success) { $m.Groups[4].Value } else { '5432' }

    New-Item -ItemType Directory -Force -Path $OutDir | Out-Null
    Write-Log "백업 시작: $target"
    $partial = "$target.partial"
    $env:PGPASSWORD = $dbPassword
    $prev = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try {
        $out = & $pgDump -Fc -h $dbHost -p $dbPort -U $DbUser -f $partial $DbName 2>&1
        $code = $LASTEXITCODE
    } finally {
        Remove-Item Env:\PGPASSWORD -ErrorAction SilentlyContinue
        $ErrorActionPreference = $prev
    }
    if ($code -ne 0) {
        if (Test-Path -LiteralPath $partial) { Remove-Item -LiteralPath $partial -Force }
        throw "pg_dump 실패(종료 코드 $code): $(($out | ForEach-Object { "$_" }) -join ' ')"
    }
    Move-Item -LiteralPath $partial -Destination $target -Force
    $size = [math]::Round((Get-Item -LiteralPath $target).Length / 1MB, 2)
    Write-Log "백업 완료: $fileName ($size MB)"

    # 오래된 백업 삭제 (방금 만든 파일은 제외)
    foreach ($f in $old) {
        if ($f.FullName -ne $target) {
            Remove-Item -LiteralPath $f.FullName -Force
            Write-Log "오래된 백업 삭제: $($f.Name)"
        }
    }
}
catch {
    $msg = "백업 실패: $($_.Exception.Message)"
    Write-Host "[오류] $msg" -ForegroundColor Red
    try { Write-Log $msg } catch { }
    exit 1
}
