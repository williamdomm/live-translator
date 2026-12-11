; Inno Setup script, compiled by packaging/build.py with AppVersion, SourceDir and OutputDir defined.
#define AppName "livetrans"

[Setup]
AppId={{6E0C1C55-7E1B-4C0E-9C55-2F6A3F2B7A11}
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher=williamdomm
AppPublisherURL=https://github.com/williamdomm/live-translator
DefaultDirName={autopf}\{#AppName}
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir={#OutputDir}
OutputBaseFilename={#AppName}-{#AppVersion}-windows-x64-setup
Compression=lzma2/max
SolidCompression=yes
DiskSpanning=no
WizardStyle=modern
LicenseFile=..\..\LICENSE
SetupIconFile=livetrans.ico
UninstallDisplayIcon={app}\livetrans-app.exe
UninstallDisplayName={#AppName}

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[Files]
Source: "{#SourceDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\{#AppName}"; Filename: "{app}\livetrans-app.exe"
Name: "{group}\{cm:UninstallProgram,{#AppName}}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\livetrans-app.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\livetrans-app.exe"; Description: "{cm:LaunchProgram,{#AppName}}"; Flags: nowait postinstall skipifsilent
