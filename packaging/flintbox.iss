; Inno Setup script – build with: iscc packaging\flintbox.iss  (after PyInstaller)
; One installer, five programs (selectable): Flintbox, Flintbox RAG, Flintbox Data Prep, Flintbox Model Builder, Flintbox Serve –
; they share one runtime folder. Flintbox Model Builder replaces Flintbox LoRA and Flintbox LLM Builder (up to 0.15).
#define AppName "Flintbox"
#ifndef AppVersion
  #define AppVersion "1.8.0"
#endif

[Setup]
AppId={{BDEBF2A5-EADB-44C9-95E7-04D24C1805B5}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName=Flintbox {#AppVersion} (Flintbox, Flintbox RAG, Flintbox Data Prep, Flintbox Model Builder, Flintbox Serve)
AppPublisher=Flintbox
VersionInfoProductName=Flintbox
VersionInfoProductVersion={#AppVersion}
VersionInfoVersion={#AppVersion}
VersionInfoDescription=Flintbox setup
AppComments=Agent harness, knowledge bases, training data preparation and model training for local LLMs
; {autopf}: for one user {localappdata}\Programs, as before; "for all users" {commonpf}, which every account can read
DefaultDirName={autopf}\Flintbox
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
Name: "full"; Description: "Everything – all five programs + training environment (downloads ~6 GB during setup)"
Name: "basic"; Description: "Flintbox and Flintbox RAG only – no extra download"
Name: "server"; Description: "Model server only (Flintbox Serve) – no extra download"
Name: "custom"; Description: "Custom selection"; Flags: iscustom

[Components]
Name: "core"; Description: "Flintbox – agent, chat, extensions, models"; Types: full basic custom
Name: "rag"; Description: "Flintbox RAG – knowledge bases, research chat with web search"; Types: full basic
Name: "dataprep"; Description: "Flintbox Data Prep – training data from web sites, files and datasets, cleaned by your local model"; Types: full
Name: "modelbuilder"; Description: "Flintbox Model Builder – adapt models (QLoRA, LoRA, DPO…) or build new small ones, GGUF for Ollama (needs the training environment)"; Types: full
Name: "serve"; Description: "Flintbox Serve – runs models for other computers: access keys, limits, usage"; Types: full server
Name: "trainenv"; Description: "Training environment – Windows: PyTorch with CUDA and the training libraries (+ ~6 GB download during setup)"; Types: full; ExtraDiskSpaceRequired: 7000000000
Name: "trainwsl"; Description: "Training environment – WSL (Linux): Flintbox's own Ubuntu with PyTorch and fast Linux kernels, often faster (+ ~7 GB download, needs WSL 2)"; ExtraDiskSpaceRequired: 1000000000

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[Files]
; shared runtime (needed by any of them)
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
Source: "..\build\dist\Flintbox\Flintbox Serve.exe"; DestDir: "{app}"; Components: serve; Flags: ignoreversion

[Registry]
; "Start the server when I sign in" (set in the program) goes with the program
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: none; ValueName: "Flintbox Serve"; Flags: uninsdeletevalue
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: none; ValueName: "Flintbox Serve"; Flags: deletevalue; Check: not WizardIsComponentSelected('serve')

[UninstallRun]
Filename: "{app}\Flintbox Serve.exe"; Parameters: "--stop"; Flags: runhidden skipifdoesntexist; RunOnceId: "StopServe"

[InstallDelete]
; bundled tools are replaced as a whole (a newer version may drop files)
Type: filesandordirs; Name: "{app}\tools"
; a component unticked on reinstall is removed
Type: files; Name: "{app}\Flintbox RAG.exe"; Check: not WizardIsComponentSelected('rag')
Type: files; Name: "{app}\Flintbox.exe"; Check: not WizardIsComponentSelected('core')
Type: files; Name: "{app}\Flintbox Data Prep.exe"; Check: not WizardIsComponentSelected('dataprep')
Type: files; Name: "{app}\Flintbox Model Builder.exe"; Check: not WizardIsComponentSelected('modelbuilder')
Type: files; Name: "{app}\Flintbox Serve.exe"; Check: not WizardIsComponentSelected('serve')
; and its shortcuts, which would lead nowhere
Type: files; Name: "{autoprograms}\Flintbox RAG.lnk"; Check: not WizardIsComponentSelected('rag')
Type: files; Name: "{autodesktop}\Flintbox RAG.lnk"; Check: not WizardIsComponentSelected('rag')
Type: files; Name: "{autoprograms}\Flintbox.lnk"; Check: not WizardIsComponentSelected('core')
Type: files; Name: "{autodesktop}\Flintbox.lnk"; Check: not WizardIsComponentSelected('core')
Type: files; Name: "{autoprograms}\Flintbox Data Prep.lnk"; Check: not WizardIsComponentSelected('dataprep')
Type: files; Name: "{autodesktop}\Flintbox Data Prep.lnk"; Check: not WizardIsComponentSelected('dataprep')
Type: files; Name: "{autoprograms}\Flintbox Model Builder.lnk"; Check: not WizardIsComponentSelected('modelbuilder')
Type: files; Name: "{autodesktop}\Flintbox Model Builder.lnk"; Check: not WizardIsComponentSelected('modelbuilder')
Type: files; Name: "{autoprograms}\Flintbox Serve.lnk"; Check: not WizardIsComponentSelected('serve')
Type: files; Name: "{autodesktop}\Flintbox Serve.lnk"; Check: not WizardIsComponentSelected('serve')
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
Name: "{autoprograms}\Flintbox Serve"; Filename: "{app}\Flintbox Serve.exe"; AppUserModelID: "Flintbox.serve"; Components: serve
Name: "{autodesktop}\Flintbox"; Filename: "{app}\Flintbox.exe"; AppUserModelID: "Flintbox.core"; Components: core; Tasks: desktopicon
Name: "{autodesktop}\Flintbox RAG"; Filename: "{app}\Flintbox RAG.exe"; AppUserModelID: "Flintbox.rag"; Components: rag; Tasks: desktopicon
Name: "{autodesktop}\Flintbox Data Prep"; Filename: "{app}\Flintbox Data Prep.exe"; AppUserModelID: "Flintbox.dataprep"; Components: dataprep; Tasks: desktopicon
Name: "{autodesktop}\Flintbox Model Builder"; Filename: "{app}\Flintbox Model Builder.exe"; AppUserModelID: "Flintbox.modelbuilder"; Components: modelbuilder; Tasks: desktopicon
Name: "{autodesktop}\Flintbox Serve"; Filename: "{app}\Flintbox Serve.exe"; AppUserModelID: "Flintbox.serve"; Components: serve; Tasks: desktopicon

[Run]
Filename: "{app}\Flintbox.exe"; Description: "{cm:LaunchProgram,Flintbox}"; Components: core; Flags: nowait postinstall skipifsilent
Filename: "{app}\Flintbox RAG.exe"; Description: "{cm:LaunchProgram,Flintbox RAG}"; Components: rag; Flags: nowait postinstall skipifsilent unchecked
Filename: "{app}\Flintbox Data Prep.exe"; Description: "{cm:LaunchProgram,Flintbox Data Prep}"; Components: dataprep; Flags: nowait postinstall skipifsilent unchecked
Filename: "{app}\Flintbox Model Builder.exe"; Description: "{cm:LaunchProgram,Flintbox Model Builder}"; Components: modelbuilder; Flags: nowait postinstall skipifsilent unchecked
Filename: "{app}\Flintbox Serve.exe"; Description: "{cm:LaunchProgram,Flintbox Serve}"; Components: serve and core; Flags: nowait postinstall skipifsilent unchecked
Filename: "{app}\Flintbox Serve.exe"; Description: "{cm:LaunchProgram,Flintbox Serve}"; Components: serve and not core; Flags: nowait postinstall skipifsilent

[Code]
var
  WslPage: TInputDirWizardPage;
  ServeWasRunning: Boolean;

{ The servers of the VS Code extension have no window either. They end when this file is written; each one has a file of
  its own as long as it runs. Those of 0.24.15 and older do not know this and are left to Setup's own check. }
procedure StopHeadless;
var
  Home: String;
  Found: TFindRec;
  I: Integer;
begin
  Home := GetEnv('FLINTBOX_HOME');
  if Home = '' then
    Home := ExpandConstant('{%USERPROFILE}\.flintbox');
  if not DirExists(Home + '\headless') then
    exit;
  SaveStringToFile(Home + '\headless-stop', 'Setup', False);
  for I := 1 to 50 do
  begin
    if not FindFirst(Home + '\headless\*', Found) then
      exit;
    try
      while Found.Attributes and FILE_ATTRIBUTE_DIRECTORY <> 0 do
        if not FindNext(Found) then
          exit;
    finally
      FindClose(Found);
    end;
    Sleep(300);
  end;
end;

{ The same before the files are deleted }
function InitializeUninstall(): Boolean;
begin
  StopHeadless;
  Result := True;
end;

{ Flintbox Serve runs without a window, so Setup cannot ask it to close like the others }
function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  Code: Integer;
begin
  Result := '';
  StopHeadless;
  if FileExists(ExpandConstant('{app}\Flintbox Serve.exe')) and
     Exec(ExpandConstant('{app}\Flintbox Serve.exe'), '--stop', '', SW_HIDE, ewWaitUntilTerminated, Code) then
  begin
    ServeWasRunning := Code = 10;
    if Code = 1 then
      Result := 'Flintbox Serve is running and could not be stopped. Open it, choose "Quit the server", and start Setup again.';
  end;
end;

function TrainEnvSelected: Boolean;
begin
  Result := WizardIsComponentSelected('trainenv') or WizardIsComponentSelected('trainwsl');
end;

function NeedsTrainEnv: Boolean;
begin
  Result := WizardIsComponentSelected('modelbuilder');
end;

{ The WSL distribution's disk is big: by default on the fixed drive (not the system drive) with the most free space }
function DefaultWslDir: String;
var
  L: Integer;
  Root, Sys: String;
  Free, Total, Best: Int64;
begin
  Result := ExpandConstant('{localappdata}\Flintbox\WSL');
  Sys := Uppercase(Copy(ExpandConstant('{sd}'), 1, 1));
  Best := 40 * Int64(1073741824);
  for L := Ord('D') to Ord('Z') do
  begin
    Root := Chr(L) + ':\';
    if (Chr(L) <> Sys) and DirExists(Root) and GetSpaceOnDisk64(Root, Free, Total) and (Free > Best) then
    begin
      Best := Free;
      Result := Root + 'Flintbox\WSL';
    end;
  end;
end;

procedure InitializeWizard;
begin
  WslPage := CreateInputDirPage(wpSelectComponents, 'WSL training environment',
    'Where should Flintbox''s own Linux distribution be stored?',
    'Setup installs Ubuntu 24.04 as a separate WSL distribution named "FlintboxTrain" (your other distributions are not touched) ' +
    'and the training environment inside it. Its disk grows with the environment and the models trained in it – choose a ' +
    'drive with plenty of free space (at least 30 GB).', False, '');
  WslPage.Add('');
  WslPage.Values[0] := DefaultWslDir;
end;

function ShouldSkipPage(PageID: Integer): Boolean;
begin
  Result := (PageID = WslPage.ID) and not WizardIsComponentSelected('trainwsl');
end;

function NextButtonClick(CurPageID: Integer): Boolean;
begin
  Result := True;
  if CurPageID = wpSelectComponents then
  begin
    if WizardIsComponentSelected('trainwsl') and not FileExists(ExpandConstant('{sys}\wsl.exe')) then
    begin
      SuppressibleMsgBox('WSL (Windows Subsystem for Linux) is not available on this PC, so the WSL training environment ' +
        'cannot be installed. It is left out.', mbInformation, MB_OK, IDOK);
      WizardSelectComponents('!trainwsl');
    end;
    if TrainEnvSelected and not NeedsTrainEnv then
    begin
      if SuppressibleMsgBox('The training environments are only used by Flintbox Model Builder, ' +
         'which is not selected.' + #13#10#13#10 + 'Skip the download?', mbConfirmation, MB_YESNO, IDYES) = IDYES then
        WizardSelectComponents('!trainenv,!trainwsl');
    end
    else if NeedsTrainEnv and not TrainEnvSelected then
      SuppressibleMsgBox('Flintbox Model Builder needs a training environment to train.' + #13#10#13#10 +
        'Without it, it offers the download (Windows or WSL) the first time you open it.', mbInformation, MB_OK, IDOK);
  end;
end;

function UpdateReadyMemo(Space, NewLine, MemoUserInfoInfo, MemoDirInfo, MemoTypeInfo, MemoComponentsInfo,
  MemoGroupInfo, MemoTasksInfo: String): String;
begin
  Result := MemoDirInfo + NewLine + NewLine + MemoTypeInfo + NewLine + NewLine + MemoComponentsInfo + NewLine + NewLine;
  if MemoTasksInfo <> '' then
    Result := Result + MemoTasksInfo + NewLine + NewLine;
  Result := Result + 'Download during setup:' + NewLine;
  if WizardIsComponentSelected('trainenv') then
    Result := Result + Space + 'Windows training environment – about 6 GB (PyTorch with CUDA and the training libraries), ' +
      'into %USERPROFILE%\.flintbox\train-env.' + NewLine;
  if WizardIsComponentSelected('trainwsl') then
    Result := Result + Space + 'WSL training environment – Ubuntu 24.04 (~0.4 GB) as "FlintboxTrain" in ' + WslPage.Values[0] +
      ', and about 6 GB inside it.' + NewLine;
  if TrainEnvSelected then
    Result := Result + Space + 'Needs an internet connection; 5–30 minutes.'
  else
    Result := Result + Space + 'none';
  if WizardIsComponentSelected('trainenv') and WizardIsComponentSelected('trainwsl') then
    Result := Result + NewLine + NewLine + 'Both training environments: Flintbox Model Builder lets you choose which one trains.';
end;

procedure CurStepChanged(CurStep: TSetupStep);
var
  Params: String;
  Code, Show: Integer;
begin
  if (CurStep = ssPostInstall) and ServeWasRunning and WizardIsComponentSelected('serve') then
    Exec(ExpandConstant('{app}\Flintbox Serve.exe'), '--server', '', SW_HIDE, ewNoWait, Code);
  if (CurStep = ssPostInstall) and TrainEnvSelected then
  begin
    WizardForm.StatusLabel.Caption := 'Downloading the training environment. This takes 5–30 minutes…';
    WizardForm.FilenameLabel.Caption := 'Progress is shown in the console window.';
    Params := '-NoProfile -ExecutionPolicy Bypass -File "' + ExpandConstant('{app}\tools\setup-train-env.ps1') + '"';
    if WizardIsComponentSelected('trainenv') then
      Params := Params + ' -Windows';
    if WizardIsComponentSelected('trainwsl') then
      Params := Params + ' -Wsl -WslLocation "' + WslPage.Values[0] + '"';
    if WizardIsComponentSelected('modelbuilder') then
      Params := Params + ' -Builder';
    if WizardSilent then Show := SW_HIDE else Show := SW_SHOWNORMAL;
    if not Exec('powershell.exe', Params, '', Show, ewWaitUntilTerminated, Code) or (Code <> 0) then
      SuppressibleMsgBox('The training environment could not be installed (no internet connection?).' + #13#10#13#10 +
        'Flintbox Model Builder offers the download again when you open it.' + #13#10 +
        'Log: %USERPROFILE%\.flintbox\logs\setup-train-env.log', mbError, MB_OK, IDOK);
  end;
end;
