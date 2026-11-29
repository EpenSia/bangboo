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
pyinstaller bangboo.spec --noconfirm --clean
if ($LASTEXITCODE -ne 0) { throw "빌드에 실패했어요." }
$exe = "dist\Bangboo\Bangboo.exe"
if (-not (Test-Path $exe)) { throw "$exe 가 만들어지지 않았어요." }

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
