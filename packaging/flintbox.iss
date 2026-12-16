; Inno Setup script – build with: iscc packaging\flintbox.iss  (after PyInstaller)
#define AppName "Flintbox"
#ifndef AppVersion
  #define AppVersion "0.3.0"
#endif

[Setup]
AppId={{6F2C7A1E-4B7D-4E3A-9C55-2B1D0E8A7A0BA}
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher=Flintbox
AppComments=Helyi agent harness helyi LLM-ekhez
DefaultDirName={localappdata}\Programs\Flintbox
DefaultGroupName=Flintbox
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
OutputDir=..\build\installer
OutputBaseFilename=Flintbox-Setup-{#AppVersion}
SetupIconFile=flintbox.ico
UninstallDisplayIcon={app}\Flintbox.exe
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
CloseApplications=yes

[Languages]
Name: "hungarian"; MessagesFile: "compiler:Languages\Hungarian.isl"
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[Files]
Source: "..\build\dist\Flintbox\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\Flintbox"; Filename: "{app}\Flintbox.exe"
Name: "{autodesktop}\Flintbox"; Filename: "{app}\Flintbox.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\Flintbox.exe"; Description: "{cm:LaunchProgram,Flintbox}"; Flags: nowait postinstall skipifsilent
