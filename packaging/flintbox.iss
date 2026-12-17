; Inno Setup script – build with: iscc packaging\flintbox.iss  (after PyInstaller)
; One installer, three programs (selectable): Flintbox, Flintbox RAG, Flintbox LoRA – they share one runtime folder.
#define AppName "Flintbox"
#ifndef AppVersion
  #define AppVersion "0.8.0"
#endif

[Setup]
AppId={{6F2C7A1E-4B7D-4E3A-9C55-2B1D0E8A7A0BA}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName=Flintbox {#AppVersion} (Flintbox, Flintbox RAG, Flintbox LoRA)
AppPublisher=Flintbox
AppComments=Agent harness, knowledge bases and LoRA training for local LLMs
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
LZMADictionarySize=65536
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
CloseApplications=yes

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Types]
Name: "full"; Description: "All three programs"
Name: "custom"; Description: "Custom selection"; Flags: iscustom

[Components]
Name: "core"; Description: "Flintbox – agent, chat, extensions, models"; Types: full custom
Name: "rag"; Description: "Flintbox RAG – knowledge bases, research chat with web search"; Types: full
Name: "lora"; Description: "Flintbox LoRA – LoRA training, evaluation, llama.cpp/Ollama export"; Types: full

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[Files]
; shared runtime (needed by any of the three)
Source: "..\build\dist\Flintbox\_internal\*"; DestDir: "{app}\_internal"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "..\build\dist\Flintbox\Flintbox.exe"; DestDir: "{app}"; Components: core; Flags: ignoreversion
Source: "..\build\dist\Flintbox\Flintbox RAG.exe"; DestDir: "{app}"; Components: rag; Flags: ignoreversion
Source: "..\build\dist\Flintbox\Flintbox LoRA.exe"; DestDir: "{app}"; Components: lora; Flags: ignoreversion

[InstallDelete]
; a component unticked on reinstall is removed
Type: files; Name: "{app}\Flintbox RAG.exe"; Check: not WizardIsComponentSelected('rag')
Type: files; Name: "{app}\Flintbox LoRA.exe"; Check: not WizardIsComponentSelected('lora')
Type: files; Name: "{app}\Flintbox.exe"; Check: not WizardIsComponentSelected('core')
; 0.7.0 renamed "Flintbox LoRa" to "Flintbox LoRA": drop the old exe and shortcuts first so the new spelling is used
Type: files; Name: "{app}\Flintbox LoRa.exe"
Type: files; Name: "{autoprograms}\Flintbox LoRa.lnk"
Type: files; Name: "{autodesktop}\Flintbox LoRa.lnk"

[Icons]
Name: "{autoprograms}\Flintbox"; Filename: "{app}\Flintbox.exe"; AppUserModelID: "Flintbox.core"; Components: core
Name: "{autoprograms}\Flintbox RAG"; Filename: "{app}\Flintbox RAG.exe"; AppUserModelID: "Flintbox.rag"; Components: rag
Name: "{autoprograms}\Flintbox LoRA"; Filename: "{app}\Flintbox LoRA.exe"; AppUserModelID: "Flintbox.lora"; Components: lora
Name: "{autodesktop}\Flintbox"; Filename: "{app}\Flintbox.exe"; AppUserModelID: "Flintbox.core"; Components: core; Tasks: desktopicon
Name: "{autodesktop}\Flintbox RAG"; Filename: "{app}\Flintbox RAG.exe"; AppUserModelID: "Flintbox.rag"; Components: rag; Tasks: desktopicon
Name: "{autodesktop}\Flintbox LoRA"; Filename: "{app}\Flintbox LoRA.exe"; AppUserModelID: "Flintbox.lora"; Components: lora; Tasks: desktopicon

[Run]
Filename: "{app}\Flintbox.exe"; Description: "{cm:LaunchProgram,Flintbox}"; Components: core; Flags: nowait postinstall skipifsilent
Filename: "{app}\Flintbox RAG.exe"; Description: "{cm:LaunchProgram,Flintbox RAG}"; Components: rag; Flags: nowait postinstall skipifsilent unchecked
Filename: "{app}\Flintbox LoRA.exe"; Description: "{cm:LaunchProgram,Flintbox LoRA}"; Components: lora; Flags: nowait postinstall skipifsilent unchecked
