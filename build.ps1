<#
방부 집사 빌드 스크립트

  .\build.ps1                         # 테스트 → .exe 빌드 (dist\Bangboo\Bangboo.exe)
  .\build.ps1 -Installer              # + 설치 프로그램 (dist\installer\BangbooButler-Setup-버전.exe, Inno Setup 7 또는 6 필요)
  .\build.ps1 -CertThumbprint ABC...  # + 코드 서명 (인증서가 있을 때, signtool 필요)
  .\build.ps1 -SkipTests              # 테스트 건너뛰기 (권장하지 않음)
#>
param(
    [switch]$Installer,
    [switch]$SkipTests,
    [string]$CertThumbprint = ""
)
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

function Step($text) { Write-Host "`n== $text ==" -ForegroundColor Cyan }

Step "가상환경"
& .\.venv\Scripts\Activate.ps1
python -m pip install --quiet --upgrade pyinstaller
$version = (python -c "from logic_core.version import __version__; print(__version__)").Trim()
Write-Host "방부 집사 v$version"

if (-not $SkipTests) {
    Step "테스트"
    python -m pytest -q tests
    if ($LASTEXITCODE -ne 0) { throw "테스트가 실패해서 빌드를 멈췄어요." }
}

Step "실행 파일 빌드 (PyInstaller)"
# 예전 빌드 폴더(dist\Bangboo)를 지우고 새로 만드는데, 거기서 실행 중인 프로그램이 있으면 '액세스가 거부되었습니다'로 실패함
$distDir = Join-Path $PSScriptRoot "dist\Bangboo"
$busy = Get-Process -ErrorAction SilentlyContinue | Where-Object { $_.Path -and $_.Path.StartsWith($distDir, [StringComparison]::OrdinalIgnoreCase) }
if ($busy) {
    $busy | ForEach-Object { Write-Host "  실행 중: $($_.ProcessName) (PID $($_.Id))" -ForegroundColor Yellow }
    throw "dist\Bangboo 안의 프로그램이 실행 중이라 빌드 폴더를 지울 수 없어요. 방부를 종료하고(BangbooMCP.exe를 쓰는 Claude Desktop도 종료) 다시 빌드해 주세요."
}
pyinstaller bangboo.spec --noconfirm --clean
if ($LASTEXITCODE -ne 0) { throw "빌드에 실패했어요." }
$exe = "dist\Bangboo\Bangboo.exe"
if (-not (Test-Path $exe)) { throw "$exe 가 만들어지지 않았어요." }

Step "묶음 점검 (음성 명령·의미 검색·목소리 등이 .exe에 들어갔는지)"
$report = Join-Path $env:TEMP "bangboo_selftest.txt"
Remove-Item $report -ErrorAction SilentlyContinue
$p = Start-Process -FilePath $exe -ArgumentList "--selftest", "`"$report`"" -Wait -PassThru
if (Test-Path $report) { Get-Content $report -Encoding UTF8 | Write-Host }
if ($p.ExitCode -eq 1) { throw "꼭 필요한 것이 .exe에 빠졌어요 (위 ✖ 줄). 나눠 주기 전에 고쳐야 해요." }
elseif ($p.ExitCode -eq 2) { Write-Host "일부 기능이 빠졌어요 (위 △ 줄). 그 패키지를 설치하고 다시 빌드하면 들어가요." -ForegroundColor Yellow }
elseif ($p.ExitCode -ne 0) { throw "묶음 점검이 실행되지 않았어요 (종료 코드 $($p.ExitCode))." }

Step "방부 MCP 서버 점검 (BangbooMCP.exe가 initialize에 답하는지)"
$mcpExe = "dist\Bangboo\BangbooMCP.exe"
if (-not (Test-Path $mcpExe)) { throw "$mcpExe 가 만들어지지 않았어요." }
$init = '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-06-18"}}'
$answer = $init | & $mcpExe
if ($answer -notmatch '"name": "bangboo"') { throw "BangbooMCP.exe가 제대로 답하지 않았어요: $answer" }
Write-Host "BangbooMCP.exe 응답 정상"

if ($CertThumbprint) {
    Step "코드 서명"
    signtool sign /sha1 $CertThumbprint /fd SHA256 /tr http://timestamp.digicert.com /td SHA256 $exe
    if ($LASTEXITCODE -ne 0) { throw "서명에 실패했어요." }
}

if ($Installer) {
    Step "설치 프로그램 (Inno Setup)"
    # Inno Setup 7(권장) → 6 순서로 찾음. 둘 다 같이 깔려 있어도 됨
    $candidates = @()
    foreach ($ver in 7, 6) {
        foreach ($base in $env:ProgramFiles, ${env:ProgramFiles(x86)}, "$env:LOCALAPPDATA\Programs") {
            if ($base) { $candidates += Join-Path $base "Inno Setup $ver\ISCC.exe" }
        }
    }
    $onPath = Get-Command iscc.exe -ErrorAction SilentlyContinue
    if ($onPath) { $candidates += $onPath.Source }
    # 다른 폴더에 설치했으면 설치 정보(레지스트리)에서 위치를 찾음
    $uninstallKeys = "HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\*",
                     "HKLM:\SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall\*",
                     "HKCU:\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall\*"
    Get-ItemProperty $uninstallKeys -ErrorAction SilentlyContinue |
        Where-Object { $_.DisplayName -like "Inno Setup*" -and $_.InstallLocation } |
        Sort-Object DisplayName -Descending |
        ForEach-Object { $candidates += Join-Path $_.InstallLocation "ISCC.exe" }
    $iscc = $candidates | Where-Object { $_ -and (Test-Path $_) } | Select-Object -First 1
    if (-not $iscc) { throw "Inno Setup(7 또는 6)을 찾지 못했어요. https://jrsoftware.org/isdl.php 에서 설치해 주세요." }
    Write-Host "Inno Setup: $iscc"
    & $iscc "/DAppVersion=$version" installer\bangboo.iss
    if ($LASTEXITCODE -ne 0) { throw "설치 프로그램을 만들지 못했어요." }
    $setup = "dist\installer\BangbooButler-Setup-$version.exe"
    if ($CertThumbprint) {
        signtool sign /sha1 $CertThumbprint /fd SHA256 /tr http://timestamp.digicert.com /td SHA256 $setup
    }
    Write-Host "설치 프로그램: $setup" -ForegroundColor Green
}

Write-Host "`n완료! 실행 파일: $exe" -ForegroundColor Green
