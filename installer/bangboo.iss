; 방부 집사 설치 프로그램 (Inno Setup 7 권장, 6도 가능) — build.ps1 -Installer 가 사용합니다.
;
; - 관리자 권한 없이 현재 사용자에게만 설치합니다 (%LOCALAPPDATA%\Programs\BangbooButler).
; - 기억·설정은 설치 폴더와 따로 %LOCALAPPDATA%\BangbooButler 에 저장돼서, 업데이트해도 남습니다.
; - 제거하면 프로그램과 '자동 실행' 등록은 지우지만, 기억·설정 폴더는 남겨 둡니다.

#ifndef AppVersion
  #define AppVersion "0.2.0"
#endif

[Setup]
AppId={{8F3C2B1A-6E4D-4C1B-9A57-2D9E0B6A1C33}
AppName=방부 집사
AppVersion={#AppVersion}
AppVerName=방부 집사 {#AppVersion}
AppPublisher=EpenSia
AppPublisherURL=https://github.com/EpenSia/bangboo
DefaultDirName={localappdata}\Programs\BangbooButler
DefaultGroupName=방부 집사
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
; Bangboo.exe가 64비트라서 64비트 Windows에만 설치
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=..\dist\installer
OutputBaseFilename=BangbooButler-Setup-{#AppVersion}
SetupIconFile=..\assets\bangboo.ico
UninstallDisplayIcon={app}\Bangboo.exe
UninstallDisplayName=방부 집사
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
CloseApplications=yes
RestartApplications=no

#if FileExists(AddBackslash(CompilerPath) + "Languages\Korean.isl")
[Languages]
Name: "korean"; MessagesFile: "compiler:Languages\Korean.isl"
#endif

[Tasks]
Name: "desktopicon"; Description: "바탕화면에 바로가기 만들기"; Flags: unchecked

[Files]
Source: "..\dist\Bangboo\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\방부 집사"; Filename: "{app}\Bangboo.exe"
Name: "{userdesktop}\방부 집사"; Filename: "{app}\Bangboo.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\Bangboo.exe"; Description: "방부 깨우기"; Flags: nowait postinstall skipifsilent

[UninstallRun]
; 켜져 있는 방부를 끄고 제거
Filename: "{cmd}"; Parameters: "/C taskkill /IM Bangboo.exe /F"; Flags: runhidden; RunOnceId: "StopBangboo"

[Registry]
; 설정 창에서 켠 'Windows 시작 시 자동 실행' 등록을, 제거할 때 같이 지움 (설치할 때는 만들지 않음)
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: none; ValueName: "BangbooButler"; Flags: uninsdeletevalue dontcreatekey
