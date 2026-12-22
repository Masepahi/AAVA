; AAVA Windows installer (Inno Setup 6+)
; Builds AAVA-Setup-<version>.exe from dist\AAVA (PyInstaller onedir output).
; The Whisper speech model is not bundled; it is downloaded once on first run.

#define MyAppName "AAVA"
#define MyAppNameFa "آوا"
#define MyAppVersion "1.2.0"
#define MyAppPublisher "Masepahi"
#define MyAppURL "https://github.com/Masepahi/AAVA"
#define MyAppExeName "AAVA.exe"

[Setup]
AppId={{7B3F2C9A-5D0E-4B1F-9E6A-2C7D4A8F1E33}
AppName={#MyAppName} ({#MyAppNameFa})
AppVersion={#MyAppVersion}
AppVerName={#MyAppName} {#MyAppVersion}
AppPublisher={#MyAppPublisher}
AppPublisherURL={#MyAppURL}
AppSupportURL={#MyAppURL}/issues
AppUpdatesURL={#MyAppURL}/releases
VersionInfoVersion=1.2.0.0
VersionInfoDescription=AAVA - Persian Push-to-Talk Speech to Text Setup
VersionInfoCompany={#MyAppPublisher}
VersionInfoCopyright=Copyright (c) 2026 Masepahi. MIT License.
DefaultDirName={autopf}\AAVA
DefaultGroupName=AAVA
DisableProgramGroupPage=yes
DisableWelcomePage=no
PrivilegesRequired=admin
PrivilegesRequiredOverridesAllowed=commandline
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
OutputDir=output
OutputBaseFilename=AAVA-Setup-{#MyAppVersion}
SetupIconFile=..\aava\assets\aava.ico
UninstallDisplayIcon={app}\{#MyAppExeName}
UninstallDisplayName={#MyAppName} ({#MyAppNameFa})
Compression=lzma2/fast
SolidCompression=no
WizardStyle=modern
CloseApplications=yes
RestartApplications=no
AllowNoIcons=yes

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut for AAVA"; GroupDescription: "Additional shortcuts:"; Flags: checkedonce
Name: "startup"; Description: "Start AAVA automatically when I sign in to Windows (recommended)"; GroupDescription: "Startup:"; Flags: checkedonce

[Files]
Source: "..\dist\AAVA\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Registry]
; Pre-register auto-start for the installing user; AAVA's Settings checkbox reads this on first launch.
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "AAVA"; ValueData: """{app}\{#MyAppExeName}"" --hidden"; Flags: uninsdeletevalue; Tasks: startup

[Icons]
Name: "{autoprograms}\AAVA\AAVA"; Filename: "{app}\{#MyAppExeName}"; WorkingDir: "{app}"; Comment: "AAVA - Persian Push-to-Talk"
Name: "{autoprograms}\AAVA\Uninstall AAVA"; Filename: "{uninstallexe}"
Name: "{autodesktop}\AAVA"; Filename: "{app}\{#MyAppExeName}"; WorkingDir: "{app}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "Launch AAVA now"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
Type: filesandordirs; Name: "{app}\_internal\__pycache__"

[Code]
function InitializeSetup(): Boolean;
begin
  Result := True;
end;
