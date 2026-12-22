; Inno Setup script – build with: iscc packaging\flintbox.iss  (after PyInstaller)
; One installer, four programs (selectable): Flintbox, Flintbox RAG, Flintbox Data Prep, Flintbox Model Builder –
; they share one runtime folder. Flintbox Model Builder replaces Flintbox LoRA and Flintbox LLM Builder (up to 0.15).
#define AppName "Flintbox"
#ifndef AppVersion
  #define AppVersion "0.15.0"
#endif

[Setup]
AppId={{BDEBF2A5-EADB-44C9-95E7-04D24C1805B5}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName=Flintbox {#AppVersion} (Flintbox, Flintbox RAG, Flintbox Data Prep, Flintbox Model Builder)
AppPublisher=Flintbox
VersionInfoProductName=Flintbox
VersionInfoProductVersion={#AppVersion}
VersionInfoVersion={#AppVersion}
VersionInfoDescription=Flintbox setup
AppComments=Agent harness, knowledge bases, training data preparation and model training for local LLMs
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
Name: "dataprep"; Description: "Flintbox Data Prep – training data from web sites, files and datasets, cleaned by your local model"; Types: full
Name: "modelbuilder"; Description: "Flintbox Model Builder – adapt models (QLoRA, LoRA, DPO…) or build new small ones, GGUF for Ollama (needs the training environment)"; Types: full
Name: "trainenv"; Description: "Training environment for Flintbox Model Builder – + ~6 GB download during setup (PyTorch with CUDA)"; Types: full; ExtraDiskSpaceRequired: 7000000000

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
Source: "..\build\dist\Flintbox\Flintbox Data Prep.exe"; DestDir: "{app}"; Components: dataprep; Flags: ignoreversion
Source: "..\build\dist\Flintbox\Flintbox Model Builder.exe"; DestDir: "{app}"; Components: modelbuilder; Flags: ignoreversion

[InstallDelete]
; bundled tools are replaced as a whole (a newer version may drop files)
Type: filesandordirs; Name: "{app}\tools"
; a component unticked on reinstall is removed
Type: files; Name: "{app}\Flintbox RAG.exe"; Check: not WizardIsComponentSelected('rag')
Type: files; Name: "{app}\Flintbox.exe"; Check: not WizardIsComponentSelected('core')
Type: files; Name: "{app}\Flintbox Data Prep.exe"; Check: not WizardIsComponentSelected('dataprep')
Type: files; Name: "{app}\Flintbox Model Builder.exe"; Check: not WizardIsComponentSelected('modelbuilder')
; Flintbox LoRA and Flintbox LLM Builder (up to 0.15) are now Flintbox Model Builder
Type: files; Name: "{app}\Flintbox LoRA.exe"
Type: files; Name: "{app}\Flintbox LLM Builder.exe"
Type: files; Name: "{autoprograms}\Flintbox LoRA.lnk"
Type: files; Name: "{autoprograms}\Flintbox LLM Builder.lnk"
Type: files; Name: "{autodesktop}\Flintbox LoRA.lnk"
Type: files; Name: "{autodesktop}\Flintbox LLM Builder.lnk"

[Icons]
Name: "{autoprograms}\Flintbox"; Filename: "{app}\Flintbox.exe"; AppUserModelID: "Flintbox.core"; Components: core
Name: "{autoprograms}\Flintbox RAG"; Filename: "{app}\Flintbox RAG.exe"; AppUserModelID: "Flintbox.rag"; Components: rag
Name: "{autoprograms}\Flintbox Data Prep"; Filename: "{app}\Flintbox Data Prep.exe"; AppUserModelID: "Flintbox.dataprep"; Components: dataprep
Name: "{autoprograms}\Flintbox Model Builder"; Filename: "{app}\Flintbox Model Builder.exe"; AppUserModelID: "Flintbox.modelbuilder"; Components: modelbuilder
Name: "{autodesktop}\Flintbox"; Filename: "{app}\Flintbox.exe"; AppUserModelID: "Flintbox.core"; Components: core; Tasks: desktopicon
Name: "{autodesktop}\Flintbox RAG"; Filename: "{app}\Flintbox RAG.exe"; AppUserModelID: "Flintbox.rag"; Components: rag; Tasks: desktopicon
Name: "{autodesktop}\Flintbox Data Prep"; Filename: "{app}\Flintbox Data Prep.exe"; AppUserModelID: "Flintbox.dataprep"; Components: dataprep; Tasks: desktopicon
Name: "{autodesktop}\Flintbox Model Builder"; Filename: "{app}\Flintbox Model Builder.exe"; AppUserModelID: "Flintbox.modelbuilder"; Components: modelbuilder; Tasks: desktopicon

[Run]
Filename: "{app}\Flintbox.exe"; Description: "{cm:LaunchProgram,Flintbox}"; Components: core; Flags: nowait postinstall skipifsilent
Filename: "{app}\Flintbox RAG.exe"; Description: "{cm:LaunchProgram,Flintbox RAG}"; Components: rag; Flags: nowait postinstall skipifsilent unchecked
Filename: "{app}\Flintbox Data Prep.exe"; Description: "{cm:LaunchProgram,Flintbox Data Prep}"; Components: dataprep; Flags: nowait postinstall skipifsilent unchecked
Filename: "{app}\Flintbox Model Builder.exe"; Description: "{cm:LaunchProgram,Flintbox Model Builder}"; Components: modelbuilder; Flags: nowait postinstall skipifsilent unchecked

[Code]
function TrainEnvSelected: Boolean;
begin
  Result := WizardIsComponentSelected('trainenv');
end;

function NeedsTrainEnv: Boolean;
begin
  Result := WizardIsComponentSelected('modelbuilder');
end;

function NextButtonClick(CurPageID: Integer): Boolean;
begin
  Result := True;
  if CurPageID = wpSelectComponents then
  begin
    if TrainEnvSelected and not NeedsTrainEnv then
    begin
      if SuppressibleMsgBox('The training environment (~6 GB download) is only used by Flintbox Model Builder, ' +
         'which is not selected.' + #13#10#13#10 + 'Skip the download?', mbConfirmation, MB_YESNO, IDYES) = IDYES then
        WizardSelectComponents('!trainenv');
    end
    else if NeedsTrainEnv and not TrainEnvSelected then
      SuppressibleMsgBox('Flintbox Model Builder needs the training environment to train.' + #13#10#13#10 +
        'Without it, it offers the download (~6 GB) the first time you open it.', mbInformation, MB_OK, IDOK);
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
    if WizardIsComponentSelected('modelbuilder') then
      Params := Params + ' -Builder';
    if WizardSilent then Show := SW_HIDE else Show := SW_SHOWNORMAL;
    if not Exec('powershell.exe', Params, '', Show, ewWaitUntilTerminated, Code) or (Code <> 0) then
      SuppressibleMsgBox('The training environment could not be installed (no internet connection?).' + #13#10#13#10 +
        'Flintbox Model Builder offers the download again when you open it.' + #13#10 +
        'Log: %USERPROFILE%\.flintbox\logs\setup-train-env.log', mbError, MB_OK, IDOK);
  end;
end;
