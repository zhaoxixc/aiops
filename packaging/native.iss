; Windows AI Assistant - per-user native desktop installation
; AppVersion 由 tools/build_native.py 从根目录 version.json 读取并写入 build/native_version.iss
#include "..\build\native_version.iss"
#ifndef TestBuild
  #define AppGuid "{{85FD6653-B3E3-41C6-87E8-C2F43BE8255D}"
  #define SetupName "Windows AI助手-Setup-" + AppVersion
#else
  #define AppGuid "{{FD8DE89E-347D-4D3F-92C6-F552119A9327}"
  #define SetupName "Windows AI助手-Setup-Native-Test"
#endif
[Setup]
AppId={#AppGuid}
AppName=Windows AI助手
AppPublisher=一颗种子
AppVersion={#AppVersion}
DefaultDirName={localappdata}\Programs\Windows AI助手
DisableDirPage=no
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
DefaultGroupName=Windows AI助手
DisableProgramGroupPage=yes
OutputDir=..\dist
OutputBaseFilename={#SetupName}
SetupIconFile=..\build\app.ico
UninstallDisplayIcon={app}\Windows AI助手-管理端.exe
Compression=lzma2/fast
SolidCompression=yes
WizardStyle=modern
CloseApplications=no
#ifndef TestBuild
AppMutex=Local\WindowsAIAssistant_Controller_v1
#endif
Uninstallable=yes

[Languages]
Name: "chinesesimplified"; MessagesFile: "compiler:Languages\ChineseSimplified.isl"

[Files]
Source: "..\dist\原生管理端\Windows AI助手-管理端.exe"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\dist\原生管理端\Windows AI助手-客户端.exe"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\dist\原生管理端\使用说明.txt"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\dist\原生管理端\backend\*"; DestDir: "{app}\backend"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "..\build\config_template.json"; DestDir: "{app}\data"; DestName: "config.json"; Flags: onlyifdoesntexist uninsneveruninstall

[InstallDelete]
Type: files; Name: "{app}\Microsoft.Web.WebView2.Core.dll"
Type: files; Name: "{app}\Microsoft.Web.WebView2.WinForms.dll"
Type: files; Name: "{app}\WebView2Loader.dll"
Type: files; Name: "{app}\WebView2-LICENSE.txt"
Type: files; Name: "{app}\WebView2-NOTICE.txt"

#ifndef TestBuild
[Tasks]
Name: "desktopicon"; Description: "创建桌面快捷方式"; GroupDescription: "快捷方式"

[Icons]
Name: "{group}\Windows AI助手-管理端"; Filename: "{app}\Windows AI助手-管理端.exe"
Name: "{group}\Windows AI助手-客户端"; Filename: "{app}\Windows AI助手-客户端.exe"
Name: "{autodesktop}\Windows AI助手-管理端"; Filename: "{app}\Windows AI助手-管理端.exe"; Tasks: desktopicon
Name: "{autodesktop}\Windows AI助手-客户端"; Filename: "{app}\Windows AI助手-客户端.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\Windows AI助手-管理端.exe"; Description: "启动 Windows AI助手"; Flags: nowait postinstall skipifsilent
#endif

[Code]
var
  ImportPage: TInputQueryWizardPage;

procedure InitializeWizard;
var Source: String;
begin
  ImportPage := CreateInputQueryPage(wpSelectDir, '迁移原有数据', '导入原便携版配置和历史',
    '如已有安装数据，将完整保留；首次安装可填写旧版 data 文件夹路径。留空将创建新配置。');
  ImportPage.Add('旧版 data 文件夹：', False);
  Source := ExpandConstant('{param:IMPORTDATA|}');
  if (Source = '') and DirExists(ExpandConstant('{src}\data')) then Source := ExpandConstant('{src}\data');
  ImportPage.Values[0] := Source;
end;

function ShouldSkipPage(PageID: Integer): Boolean;
begin
  Result := (PageID = ImportPage.ID) and DirExists(ExpandConstant('{app}\data'));
end;

function CopyTree(Source, Target: String): Boolean;
var Entry: TFindRec; A, B: String;
begin
  Result := ForceDirectories(Target);
  if not Result then Exit;
  if FindFirst(AddBackslash(Source) + '*', Entry) then begin
    try
      repeat
        if (Entry.Name <> '.') and (Entry.Name <> '..') and ((Entry.Attributes and $400) = 0) then begin
          A := AddBackslash(Source) + Entry.Name;
          B := AddBackslash(Target) + Entry.Name;
          if (Entry.Attributes and FILE_ATTRIBUTE_DIRECTORY) <> 0 then begin
            if not CopyTree(A, B) then begin Result := False; Exit; end;
          end else if not FileCopy(A, B, True) then begin Result := False; Exit; end;
        end;
      until not FindNext(Entry);
    finally
      FindClose(Entry);
    end;
  end;
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
var Source, Target, Stage: String;
begin
  Result := '';
  Source := Trim(ImportPage.Values[0]);
  Target := ExpandConstant('{app}\data');
  if (Source <> '') and not DirExists(Target) then begin
    Source := ExpandFileName(Source);
    if not DirExists(Source) then begin Result := '旧版 data 文件夹不存在。'; Exit; end;
    Stage := ExpandConstant('{app}\data-migration-pending');
    if DirExists(Stage) then begin Result := '发现上次未完成的数据迁移，请检查安装目录。'; Exit; end;
    if Pos(Lowercase(AddBackslash(Source)), Lowercase(AddBackslash(Stage))) = 1 then begin
      Result := '旧数据目录不能包含新安装目录。'; Exit;
    end;
    if not CopyTree(Source, Stage) or not RenameFile(Stage, Target) then begin
      Result := '迁移数据失败，原有数据仍保留在原目录。'; Exit;
    end;
  end;
end;

#ifndef TestBuild
procedure CurStepChanged(CurStep: TSetupStep);
var OldKey, OldCommand, OldScript: String;
begin
  if CurStep <> ssPostInstall then Exit;
  if not FileExists(ExpandConstant('{app}\.windows-ai-assistant-installed')) then Exit;
  OldKey := 'Software\Microsoft\Windows\CurrentVersion\Uninstall\WindowsAIHelper';
  OldScript := ExpandConstant('{app}\uninstall.ps1');
  if RegQueryStringValue(HKCU, OldKey, 'UninstallString', OldCommand) then begin
    if Pos(Lowercase(OldScript), Lowercase(OldCommand)) = 0 then Exit;
    RegDeleteKeyIncludingSubkeys(HKCU, OldKey);
  end;
  DeleteFile(OldScript);
  DeleteFile(ExpandConstant('{app}\install.ps1'));
  DeleteFile(ExpandConstant('{app}\安装.cmd'));
  DeleteFile(ExpandConstant('{app}\卸载.cmd'));
  DeleteFile(ExpandConstant('{app}\.windows-ai-assistant-installed'));
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
begin
  // 卸载时移除客户端的开机自启启动项（v3.0.51）
  if CurUninstallStep = usUninstall then
    RegDeleteValue(HKCU, 'Software\Microsoft\Windows\CurrentVersion\Run', 'Windows AI助手-客户端');
end;
#endif
