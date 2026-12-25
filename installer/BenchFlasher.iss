; Inno Setup script for the Bench Flasher desktop tool.

#define AppName "Bench Flasher"
; build_installer.ps1 passes /DAppVersion from APP_VERSION in scripts\bench_flasher.py.
#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif
#define AppExe "BenchFlasher.exe"

[Setup]
AppId={{7C4E9A21-6B18-4F0D-9A33-2E5B8C1D4F60}
AppName={#AppName}
AppVersion={#AppVersion}
VersionInfoVersion={#AppVersion}
AppPublisher=Bench Flasher
DefaultDirName={localappdata}\Programs\Bench Flasher
DefaultGroupName=Bench Flasher
DisableProgramGroupPage=yes
OutputDir=..\dist
OutputBaseFilename=BenchFlasher-Setup
UninstallDisplayName={#AppName} {#AppVersion}
SetupIconFile=bench_flasher.ico
UninstallDisplayIcon={app}\{#AppExe}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
PrivilegesRequired=lowest
CloseApplications=yes
RestartApplications=no

[InstallDelete]
; Upgrades replace the bundled Python libraries completely, so files from an older version cannot linger.
Type: filesandordirs; Name: "{app}\_internal"

[Tasks]
Name: "tools"; Description: "Install offline programming tools (PlatformIO, MCUboot imgtool and pyOCD)"; GroupDescription: "Optional tools:"

Name: "pico"; Description: "Install Pico SDK 2.2.0 and offline build tools for Pico and Pico 2"; GroupDescription: "Optional tools:"

[UninstallDelete]
Type: filesandordirs; Name: "{app}\programming-tools"
Type: filesandordirs; Name: "{app}\programming-addons"

[Files]
Source: "..\dist\BenchFlasher\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

Source: "..\build\pico-kit\*"; DestDir: "{app}\pico-kit"; Tasks: pico; Flags: ignoreversion recursesubdirs createallsubdirs solidbreak

[Icons]
Name: "{autoprograms}\{#AppName}"; Filename: "{app}\{#AppExe}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExe}"

[Run]
Filename: "{app}\{#AppExe}"; Parameters: "--install-tools"; Tasks: tools; StatusMsg: "Installing offline programming tools..."; Flags: waituntilterminated
Filename: "{app}\{#AppExe}"; Description: "Launch Bench Flasher"; Flags: nowait postinstall skipifsilent
; In-app updates run this installer with /SILENT; start the new version when it finishes.
Filename: "{app}\{#AppExe}"; Flags: nowait skipifnotsilent
