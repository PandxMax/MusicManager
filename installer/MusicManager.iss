; Instalador de Music Manager (Inno Setup 6). Lo compila GitHub Actions: iscc /DMyVersion=x.yy installer\MusicManager.iss
; Se instala para el usuario (sin pedir permisos de administrador) en %LOCALAPPDATA%\Programs\Music Manager,
; así el programa se puede actualizar solo sin ventanas de Windows pidiendo permiso.
#ifndef MyVersion
  #define MyVersion "0.0"
#endif
#define MyName "Music Manager"
#define MyExe "MusicManager.exe"

[Setup]
AppId={{6E0B7C1A-3F5D-4C8B-9B2E-7A1D4E5F9C21}
AppName={#MyName}
AppVersion={#MyVersion}
AppVerName={#MyName} {#MyVersion}
AppPublisher=PandxMax
AppPublisherURL=https://github.com/PandxMax/MusicManager
AppSupportURL=https://github.com/PandxMax/MusicManager/issues
AppUpdatesURL=https://github.com/PandxMax/MusicManager/releases
DefaultDirName={autopf}\{#MyName}
DefaultGroupName={#MyName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
OutputDir=..\dist
OutputBaseFilename=MusicManager-Setup
SetupIconFile=..\assets\MusicManager.ico
UninstallDisplayIcon={app}\{#MyExe}
UninstallDisplayName={#MyName}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
CloseApplications=force
RestartApplications=no
UsePreviousAppDir=yes
UsePreviousTasks=yes
LicenseFile=..\LICENSE

[Languages]
Name: "es"; MessagesFile: "compiler:Languages\Spanish.isl"
Name: "en"; MessagesFile: "compiler:Default.isl"
Name: "ru"; MessagesFile: "compiler:Languages\Russian.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[Files]
Source: "..\dist\MusicManager\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[InstallDelete]
; al actualizar, quita los archivos internos de la versión anterior para que no queden restos
Type: filesandordirs; Name: "{app}\_internal"

[Icons]
Name: "{group}\{#MyName}"; Filename: "{app}\{#MyExe}"
Name: "{group}\{cm:UninstallProgram,{#MyName}}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#MyName}"; Filename: "{app}\{#MyExe}"; Tasks: desktopicon

[Run]
; se abre al terminar (también al actualizarse en silencio desde el programa), salvo con /NOLAUNCH (pruebas)
Filename: "{app}\{#MyExe}"; Description: "{cm:LaunchProgram,{#MyName}}"; Flags: nowait postinstall; Check: WantLaunch

[Code]
function WantLaunch: Boolean;
var
  i: Integer;
begin
  Result := True;
  for i := 1 to ParamCount do
    if CompareText(ParamStr(i), '/NOLAUNCH') = 0 then
      Result := False;
end;
