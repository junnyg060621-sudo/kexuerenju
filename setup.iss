[Setup]
AppId={{905B50CC-9939-419B-B2CD-6902E62445D5}
AppName=科学忍具
AppVersion=1.0.4
AppVerName=科学忍具 1.0.4
DefaultDirName={localappdata}\Programs\科学忍具
DisableDirPage=no
DisableWelcomePage=no
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
OutputDir=out
OutputBaseFilename=Kexuerenju-Setup-x64
Compression=zip/1
WizardStyle=modern
SetupIconFile=prototype\ninju.ico
UninstallDisplayIcon={app}\科学忍具.exe
UninstallDisplayName=科学忍具 1.0.4
RestartApplications=no
[Languages]
Name: "zh"; MessagesFile: "ChineseSimplified.isl"
[Tasks]
Name: "desktop"; Description: "创建桌面快捷方式"; Flags: unchecked
[Files]
Source: "stage\科学忍具\runtime\python313._pth"; DestDir: "{app}\runtime"; Flags: onlyifdoesntexist
Source: "stage\科学忍具\*"; Excludes: "runtime\python313._pth"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
[Icons]
Name: "{userprograms}\科学忍具"; Filename: "{app}\科学忍具.exe"; WorkingDir: "{app}"
Name: "{userdesktop}\科学忍具"; Filename: "{app}\科学忍具.exe"; WorkingDir: "{app}"; Tasks: desktop
[Run]
Filename: "{app}\科学忍具.exe"; Description: "启动科学忍具"; Flags: postinstall nowait skipifsilent unchecked
[UninstallRun]
Filename: "{app}\runtime\python.exe"; Parameters: "-B runtime.py --clean"; WorkingDir: "{app}"; Flags: runhidden waituntilterminated
[Code]
function HasFiles(Path: String): Boolean;
var
  Entry: TFindRec;
begin
  Result := False;
  if FindFirst(AddBackslash(Path) + '*', Entry) then
  try
    repeat
      if (Entry.Name <> '.') and (Entry.Name <> '..') then begin
        Result := True;
        Break;
      end;
    until not FindNext(Entry);
  finally
    FindClose(Entry);
  end;
end;
function NextButtonClick(CurPageID: Integer): Boolean;
begin
  Result := True;
  if (CurPageID = wpSelectDir) and DirExists(ExpandConstant('{app}')) and
     (HasFiles(ExpandConstant('{app}'))) and
     (not FileExists(ExpandConstant('{app}\runtime\ready-5'))) and
     (not FileExists(ExpandConstant('{app}\runtime\ready-6'))) then begin
     MsgBox('请为开源版选择新目录，避免覆盖原有版本。', mbError, MB_OK);
     Result := False;
  end;
end;
