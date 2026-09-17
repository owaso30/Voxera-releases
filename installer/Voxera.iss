; Voxera — Inno Setup 6 script
; Prerequisite: scripts\build_windows_installer.ps1（desktop-electron\release\win-unpacked を束ねる）
; Compile: ISCC.exe Voxera.iss
;
; Version: keep in sync with core/updater.py APP_VERSION before shipping.

#define MyAppName "Voxera"
#define MyAppVersion "1.0.0"
#define MyAppPublisher "Voxera"
#define MyAppURL "https://github.com/owaso30/Voxera-releases"
#define MyAppExeName "Voxera.exe"
#define MyShortcutName "Voxera"

[Setup]
AppId={{7F2A9C1E-4B8D-4E3A-9F6C-1D2E3A4B5C6D}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppVerName={#MyAppName} {#MyAppVersion}
AppPublisher={#MyAppPublisher}
AppPublisherURL={#MyAppURL}
AppSupportURL={#MyAppURL}
AppUpdatesURL={#MyAppURL}
; {autopf} = 管理者インストール時は {pf}（Program Files）、ユーザー単体時は {userpf}（%LocalAppData%\Programs 系）
DefaultDirName={autopf}\{#MyAppName}
DefaultGroupName={#MyAppName}
DisableProgramGroupPage=yes
OutputDir=output
OutputBaseFilename=Voxera-Setup-{#MyAppVersion}
SetupIconFile=..\landing\assets\app_icon.ico
UninstallDisplayIcon={app}\{#MyAppExeName}
Compression=lzma2/ultra64
SolidCompression=yes
WizardStyle=modern
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
; サイレント更新（/SILENT）でアプリ内アップデーターからインストーラを起動する際、
; Voxera.exe のみを終了させて、インストール完了後に自動的に再起動する。
CloseApplications=yes
CloseApplicationsFilter=Voxera.exe
RestartApplications=yes
VersionInfoVersion={#MyAppVersion}
VersionInfoCompany={#MyAppPublisher}
VersionInfoDescription={#MyAppName} Setup
VersionInfoProductName={#MyAppName}

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

[Files]
Source: "..\desktop-electron\release\win-unpacked\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "vector\README.txt"; DestDir: "{app}\docs"; Flags: ignoreversion
Source: "vector\README.html"; DestDir: "{app}\docs"; Flags: ignoreversion isreadme

[Icons]
Name: "{autoprograms}\{#MyShortcutName}"; Filename: "{app}\{#MyAppExeName}"
Name: "{autodesktop}\{#MyShortcutName}"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon

[Run]
; 手動インストール時: Finished ページの「Launch Voxera」チェックボックス（デフォルト ON）
Filename: "{app}\{#MyAppExeName}"; Description: "{cm:LaunchProgram,{#StringChange(MyAppName, '&', '&&')}}"; Flags: nowait postinstall skipifsilent
; サイレント更新時: アプリ内アップデーターが /SILENT または /VERYSILENT で起動した場合に Voxera を自動起動
; RestartApplications/CloseApplications は親プロセスが先に app.quit() するため当てにできない
Filename: "{app}\{#MyAppExeName}"; Flags: nowait skipifnotsilent runasoriginaluser

[InstallDelete]
