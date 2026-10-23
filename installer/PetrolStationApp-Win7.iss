#define MyAppName "加油站经营数据系统（Win7）"
#ifndef MyAppVersion
  #define MyAppVersion "3.0.0-r3-test.40"
#endif
#ifndef AppSourceDir
  #define AppSourceDir "..\deliverable\PetrolStationApp-Win7-x86"
#endif
#ifndef InstallerOutputDir
  #define InstallerOutputDir "..\deliverable"
#endif
#define MyAppExeName "PetrolStationApp-Win7-x86.exe"

[Setup]
AppId={{C0A8D2F1-72E3-4FD9-B6AF-1E73D28B7107}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppVerName={#MyAppName} {#MyAppVersion}
AppPublisher=Petrol Station App
DefaultDirName={localappdata}\Programs\PetrolStationApp-Win7
DefaultGroupName={#MyAppName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x86 x64
MinVersion=6.1sp1
OutputDir={#InstallerOutputDir}
OutputBaseFilename=PetrolStationApp-Win7-Setup-{#MyAppVersion}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
SetupLogging=yes
CloseApplications=yes
RestartApplications=no
UninstallDisplayIcon={app}\{#MyAppExeName}
VersionInfoVersion=3.0.0.40
VersionInfoDescription={#MyAppName} 安装程序

[Tasks]
Name: "desktopicon"; Description: "创建桌面快捷方式"; GroupDescription: "快捷方式："; Flags: checkedonce

[Files]
Source: "{#AppSourceDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; WorkingDir: "{app}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; WorkingDir: "{app}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "启动 {#MyAppName}"; Flags: nowait postinstall skipifsilent
