; Inno Setup script – build with: iscc packaging\flintbox.iss  (after PyInstaller)
; One installer, four programs (selectable): Flintbox, Flintbox RAG, Flintbox LoRA, Flintbox LLM Builder – they share one runtime folder.
#define AppName "Flintbox"
#ifndef AppVersion
  #define AppVersion "0.13.8"
#endif

[Setup]
AppId={{6F2C7A1E-4B7D-4E3A-9C55-2B1D0E8A7A0BA}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName=Flintbox {#AppVersion} (Flintbox, Flintbox RAG, Flintbox LoRA, Flintbox LLM Builder)
AppPublisher=Flintbox
VersionInfoProductName=Flintbox
VersionInfoProductVersion={#AppVersion}
VersionInfoVersion={#AppVersion}
VersionInfoDescription=Flintbox setup
AppComments=Agent harness, knowledge bases, LoRA training and a small-model builder for local LLMs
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
Name: "full"; Description: "Everything – all four programs + training environment (downloads ~6 GB during setup)"
Name: "basic"; Description: "Flintbox and Flintbox RAG only – no extra download"
Name: "custom"; Description: "Custom selection"; Flags: iscustom

[Components]
Name: "core"; Description: "Flintbox – agent, chat, extensions, models"; Types: full basic custom
Name: "rag"; Description: "Flintbox RAG – knowledge bases, research chat with web search"; Types: full basic
Name: "lora"; Description: "Flintbox LoRA – LoRA training, evaluation, llama.cpp/Ollama export (needs the training environment)"; Types: full
Name: "builder"; Description: "Flintbox LLM Builder – design and train small models, GGUF for Ollama (needs the training environment)"; Types: full
Name: "trainenv"; Description: "Training environment for Flintbox LoRA and Flintbox LLM Builder – + ~6 GB download during setup (PyTorch with CUDA)"; Types: full; ExtraDiskSpaceRequired: 7000000000

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[Files]
; shared runtime (needed by any of the four)
Source: "..\build\dist\Flintbox\_internal\*"; DestDir: "{app}\_internal"; Flags: ignoreversion recursesubdirs createallsubdirs
; bundled tools: uv, MinGit, Node.js, ripgrep, llama.cpp (Vulkan + CPU), GGUF converters, training env setup
Source: "..\build\dist\Flintbox\tools\*"; DestDir: "{app}\tools"; Flags: ignoreversion recursesubdirs createallsubdirs
; licences: Flintbox (MIT) and every bundled component
Source: "..\build\dist\Flintbox\LICENSE.txt"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\build\dist\Flintbox\THIRD-PARTY-NOTICES.txt"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\build\dist\Flintbox\Flintbox.exe"; DestDir: "{app}"; Components: core; Flags: ignoreversion
Source: "..\build\dist\Flintbox\Flintbox RAG.exe"; DestDir: "{app}"; Components: rag; Flags: ignoreversion
Source: "..\build\dist\Flintbox\Flintbox LoRA.exe"; DestDir: "{app}"; Components: lora; Flags: ignoreversion
Source: "..\build\dist\Flintbox\Flintbox LLM Builder.exe"; DestDir: "{app}"; Components: builder; Flags: ignoreversion

[InstallDelete]
; bundled tools are replaced as a whole (a newer version may drop files)
Type: filesandordirs; Name: "{app}\tools"
; a component unticked on reinstall is removed
Type: files; Name: "{app}\Flintbox RAG.exe"; Check: not WizardIsComponentSelected('rag')
Type: files; Name: "{app}\Flintbox LoRA.exe"; Check: not WizardIsComponentSelected('lora')
Type: files; Name: "{app}\Flintbox.exe"; Check: not WizardIsComponentSelected('core')
Type: files; Name: "{app}\Flintbox LLM Builder.exe"; Check: not WizardIsComponentSelected('builder')
; 0.7.0 renamed "Flintbox LoRa" to "Flintbox LoRA": drop the old exe and shortcuts first so the new spelling is used
Type: files; Name: "{app}\Flintbox LoRa.exe"
Type: files; Name: "{autoprograms}\Flintbox LoRa.lnk"
Type: files; Name: "{autodesktop}\Flintbox LoRa.lnk"

[Icons]
Name: "{autoprograms}\Flintbox"; Filename: "{app}\Flintbox.exe"; AppUserModelID: "Flintbox.core"; Components: core
Name: "{autoprograms}\Flintbox RAG"; Filename: "{app}\Flintbox RAG.exe"; AppUserModelID: "Flintbox.rag"; Components: rag
Name: "{autoprograms}\Flintbox LoRA"; Filename: "{app}\Flintbox LoRA.exe"; AppUserModelID: "Flintbox.lora"; Components: lora
Name: "{autoprograms}\Flintbox LLM Builder"; Filename: "{app}\Flintbox LLM Builder.exe"; AppUserModelID: "Flintbox.builder"; Components: builder
Name: "{autodesktop}\Flintbox"; Filename: "{app}\Flintbox.exe"; AppUserModelID: "Flintbox.core"; Components: core; Tasks: desktopicon
Name: "{autodesktop}\Flintbox RAG"; Filename: "{app}\Flintbox RAG.exe"; AppUserModelID: "Flintbox.rag"; Components: rag; Tasks: desktopicon
Name: "{autodesktop}\Flintbox LoRA"; Filename: "{app}\Flintbox LoRA.exe"; AppUserModelID: "Flintbox.lora"; Components: lora; Tasks: desktopicon
Name: "{autodesktop}\Flintbox LLM Builder"; Filename: "{app}\Flintbox LLM Builder.exe"; AppUserModelID: "Flintbox.builder"; Components: builder; Tasks: desktopicon

[Run]
Filename: "{app}\Flintbox.exe"; Description: "{cm:LaunchProgram,Flintbox}"; Components: core; Flags: nowait postinstall skipifsilent
Filename: "{app}\Flintbox RAG.exe"; Description: "{cm:LaunchProgram,Flintbox RAG}"; Components: rag; Flags: nowait postinstall skipifsilent unchecked
Filename: "{app}\Flintbox LoRA.exe"; Description: "{cm:LaunchProgram,Flintbox LoRA}"; Components: lora; Flags: nowait postinstall skipifsilent unchecked
Filename: "{app}\Flintbox LLM Builder.exe"; Description: "{cm:LaunchProgram,Flintbox LLM Builder}"; Components: builder; Flags: nowait postinstall skipifsilent unchecked

[Code]
function TrainEnvSelected: Boolean;
begin
  Result := WizardIsComponentSelected('trainenv');
end;

function NeedsTrainEnv: Boolean;
begin
  Result := WizardIsComponentSelected('lora') or WizardIsComponentSelected('builder');
end;

function NextButtonClick(CurPageID: Integer): Boolean;
begin
  Result := True;
  if CurPageID = wpSelectComponents then
  begin
    if TrainEnvSelected and not NeedsTrainEnv then
    begin
      if SuppressibleMsgBox('The training environment (~6 GB download) is only used by Flintbox LoRA and Flintbox LLM Builder, ' +
         'which are not selected.' + #13#10#13#10 + 'Skip the download?', mbConfirmation, MB_YESNO, IDYES) = IDYES then
        WizardSelectComponents('!trainenv');
    end
    else if NeedsTrainEnv and not TrainEnvSelected then
      SuppressibleMsgBox('Flintbox LoRA and Flintbox LLM Builder need the training environment to train.' + #13#10#13#10 +
        'Without it, they offer the download (~6 GB) the first time you open them.', mbInformation, MB_OK, IDOK);
  end;
end;

function UpdateReadyMemo(Space, NewLine, MemoUserInfoInfo, MemoDirInfo, MemoTypeInfo, MemoComponentsInfo,
  MemoGroupInfo, MemoTasksInfo: String): String;
begin
  Result := MemoDirInfo + NewLine + NewLine + MemoTypeInfo + NewLine + NewLine + MemoComponentsInfo + NewLine + NewLine;
  if MemoTasksInfo <> '' then
    Result := Result + MemoTasksInfo + NewLine + NewLine;
  if TrainEnvSelected then
    Result := Result + 'Download during setup:' + NewLine + Space +
      'Training environment – about 6 GB (PyTorch with CUDA and the training libraries), 5–20 minutes.' + NewLine +
      Space + 'Needs an internet connection. Installed into %USERPROFILE%\.flintbox\train-env.'
  else
    Result := Result + 'Download during setup:' + NewLine + Space + 'none';
end;

procedure CurStepChanged(CurStep: TSetupStep);
var
  Params: String;
  Code, Show: Integer;
begin
  if (CurStep = ssPostInstall) and TrainEnvSelected then
  begin
    WizardForm.StatusLabel.Caption := 'Downloading the training environment (~6 GB). This takes 5–20 minutes…';
    WizardForm.FilenameLabel.Caption := 'Progress is shown in the console window.';
    Params := '-NoProfile -ExecutionPolicy Bypass -File "' + ExpandConstant('{app}\tools\setup-train-env.ps1') + '"';
    if WizardIsComponentSelected('builder') then
      Params := Params + ' -Builder';
    if WizardSilent then Show := SW_HIDE else Show := SW_SHOWNORMAL;
    if not Exec('powershell.exe', Params, '', Show, ewWaitUntilTerminated, Code) or (Code <> 0) then
      SuppressibleMsgBox('The training environment could not be installed (no internet connection?).' + #13#10#13#10 +
        'Flintbox LoRA and Flintbox LLM Builder offer the download again when you open them.' + #13#10 +
        'Log: %USERPROFILE%\.flintbox\logs\setup-train-env.log', mbError, MB_OK, IDOK);
  end;
end;
