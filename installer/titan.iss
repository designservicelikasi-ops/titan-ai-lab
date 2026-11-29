; Inno Setup 6 script. Build: iscc /DAppVersion=0.9.0 installer\titan.iss
#ifndef AppVersion
  #define AppVersion "0.9.0"
#endif
[Setup]
AppId={{7E1C2B54-53D0-4E0E-9C7B-5A2B7C9A41D0}
AppName=TITAN AI LAB
AppVersion={#AppVersion}
AppPublisher=TITAN AI LAB
DefaultDirName={autopf}\TITAN AI LAB
DefaultGroupName=TITAN AI LAB
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
OutputDir=..\dist
OutputBaseFilename=TITAN-AI-LAB-Setup
SetupIconFile=..\assets\icon.ico
UninstallDisplayIcon={app}\TITAN-AI-LAB.exe
LicenseFile=..\LICENSE
Compression=lzma2
SolidCompression=yes
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
CloseApplications=yes
WizardStyle=modern
[Languages]
Name: "french"; MessagesFile: "compiler:Languages\French.isl"
Name: "english"; MessagesFile: "compiler:Default.isl"
[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"
[InstallDelete]
; a clean upgrade or repair: stale program files are removed, user data lives elsewhere
Type: filesandordirs; Name: "{app}\_internal"
[Files]
Source: "..\dist\TITAN-AI-LAB\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion
[Icons]
Name: "{group}\TITAN AI LAB"; Filename: "{app}\TITAN-AI-LAB.exe"
Name: "{group}\{cm:UninstallProgram,TITAN AI LAB}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\TITAN AI LAB"; Filename: "{app}\TITAN-AI-LAB.exe"; Tasks: desktopicon
[Run]
Filename: "{app}\TITAN-AI-LAB.exe"; Description: "{cm:LaunchProgram,TITAN AI LAB}"; Flags: nowait postinstall skipifsilent
