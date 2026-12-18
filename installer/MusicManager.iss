; Instalador de Music Manager (Inno Setup 6). Lo compila GitHub Actions: iscc /DMyVersion=x.yy installer\MusicManager.iss
; Se instala para el usuario (sin pedir permisos de administrador) en %LOCALAPPDATA%\Programs\Music Manager,
; así el programa se puede actualizar solo sin ventanas de Windows pidiendo permiso. Si alguien eligió «para todos los
; usuarios» (Archivos de programa), el programa se actualiza con /ALLUSERS (lo detecta en app_mixin.install_scope).
#ifndef MyVersion
  #define MyVersion "0.0"
#endif
; para la prueba de «actualizar» del workflow: otra carpeta de origen y compresión rápida
#ifndef MySource
  #define MySource "..\dist\MusicManager"
#endif
#ifndef MyCompression
  #define MyCompression "lzma2/max"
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
Compression={#MyCompression}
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
; BackupOld se ejecuta justo antes de copiar el primer archivo (ya con el programa cerrado): aparta la versión anterior
; (_internal y el .exe) para que no queden restos viejos; si la copia falla, RestoreOld la vuelve a poner.
Source: "{#MySource}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs; BeforeInstall: BackupOld

; Antes había aquí un [InstallDelete] que borraba {app}\_internal ANTES de copiar: si la copia se cortaba (un archivo
; bloqueado por el antivirus, etc.; con /SUPPRESSMSGBOXES la respuesta es «Abortar») el programa quedaba roto, sin
; _internal. Ahora la carpeta vieja solo se renombra y se borra cuando la instalación terminó bien.

[UninstallDelete]
; restos de una actualización que no pudo borrar la copia vieja (p. ej. porque algo la tenía abierta)
Type: filesandordirs; Name: "{app}\_internal.old"
Type: files; Name: "{app}\{#MyExe}.old"

[Icons]
Name: "{group}\{#MyName}"; Filename: "{app}\{#MyExe}"
Name: "{group}\{cm:UninstallProgram,{#MyName}}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#MyName}"; Filename: "{app}\{#MyExe}"; Tasks: desktopicon

[Run]
; se abre al terminar (también al actualizarse en silencio desde el programa), salvo con /NOLAUNCH (pruebas)
Filename: "{app}\{#MyExe}"; Description: "{cm:LaunchProgram,{#MyName}}"; Flags: nowait postinstall; Check: WantLaunch

[Code]
var
  AppDir: String;
  BackupDone, InstallOk, IntMoved, ExeMoved: Boolean;

procedure BackupOld;
begin
  if BackupDone then
    exit;
  BackupDone := True;
  AppDir := ExpandConstant('{app}');
  // restos de una actualización anterior
  if DirExists(AppDir + '\_internal.old') then
    DelTree(AppDir + '\_internal.old', True, True, True);
  if FileExists(AppDir + '\{#MyExe}.old') then
    DeleteFile(AppDir + '\{#MyExe}.old');
  if DirExists(AppDir + '\_internal') then begin
    IntMoved := RenameFile(AppDir + '\_internal', AppDir + '\_internal.old');
    if IntMoved then
      Log('Music Manager: _internal anterior apartado en _internal.old')
    else
      Log('Music Manager: no se pudo apartar _internal (algo lo usa); se copia encima');
  end;
  if FileExists(AppDir + '\{#MyExe}') then begin
    ExeMoved := RenameFile(AppDir + '\{#MyExe}', AppDir + '\{#MyExe}.old');
    if ExeMoved then
      Log('Music Manager: {#MyExe} anterior apartado en {#MyExe}.old');
  end;
end;

procedure RestoreOld;
begin
  // la instalación no terminó (y Setup ya deshizo lo que había copiado): se vuelve a poner la versión anterior
  if IntMoved and DirExists(AppDir + '\_internal.old') then begin
    if DirExists(AppDir + '\_internal') then
      DelTree(AppDir + '\_internal', True, True, True);
    if RenameFile(AppDir + '\_internal.old', AppDir + '\_internal') then
      Log('Music Manager: restaurado el _internal anterior')
    else
      Log('Music Manager: ERROR: no se pudo restaurar _internal.old');
  end;
  if ExeMoved and FileExists(AppDir + '\{#MyExe}.old') then begin
    if FileExists(AppDir + '\{#MyExe}') then
      DeleteFile(AppDir + '\{#MyExe}');
    if RenameFile(AppDir + '\{#MyExe}.old', AppDir + '\{#MyExe}') then
      Log('Music Manager: restaurado el {#MyExe} anterior');
  end;
end;

procedure CurStepChanged(CurStep: TSetupStep);
begin
  if CurStep = ssPostInstall then begin
    InstallOk := True;
    // todo copiado: ya se puede borrar la versión anterior (si algo la tiene abierta, se borra en la próxima)
    if IntMoved then
      DelTree(AppDir + '\_internal.old', True, True, True);
    if ExeMoved then
      DeleteFile(AppDir + '\{#MyExe}.old');
  end;
end;

procedure DeinitializeSetup;
begin
  if BackupDone and not InstallOk then
    RestoreOld;
end;

function WantLaunch: Boolean;
var
  i: Integer;
begin
  Result := True;
  for i := 1 to ParamCount do
    if CompareText(ParamStr(i), '/NOLAUNCH') = 0 then
      Result := False;
end;
