; Inno Setup script for the Windows installer of Ghostblood Reliquary.
;
; Built by .github/workflows/windows-build.yml after PyInstaller:
;   iscc /DAppVersion=1.2.11-alpha installer\ghostblood.iss
; The installer takes the folder dist\Ghostblood Reliquary as it is.
;
; It installs for the current user only (no administrator prompt), adds a
; Start menu entry and an uninstaller, and can run silently: the in-app
; updater (ghostblood/app_update.py) runs it with /SILENT /SUPPRESSMSGBOXES
; /NORESTART /CLOSEAPPLICATIONS, and the [Run] entry opens the app again.
; Settings and downloads in %APPDATA% are not touched on update or uninstall.

#ifndef AppVersion
  #define AppVersion "0.0.0-dev"
#endif
#define AppName "Ghostblood Reliquary"
#define AppExe "Ghostblood Reliquary.exe"

[Setup]
; Never change AppId: Windows uses it to recognise an update of the same app.
AppId={{AF014856-3AFF-49A5-A0AE-D2038DE4A8D5}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher=Ghostblood Reliquary
DefaultDirName={localappdata}\Programs\{#AppName}
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=..\dist
OutputBaseFilename=Ghostblood-Reliquary-Setup-{#AppVersion}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
SetupIconFile=..\data\ghostblood.ico
UninstallDisplayIcon={app}\{#AppExe}
CloseApplications=yes
RestartApplications=no

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

[Files]
Source: "..\dist\{#AppName}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[InstallDelete]
; An update replaces the whole program folder, so files a newer version no
; longer ships do not linger.
Type: filesandordirs; Name: "{app}\_internal"

[Icons]
Name: "{autoprograms}\{#AppName}"; Filename: "{app}\{#AppExe}"; IconFilename: "{app}\{#AppExe}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExe}"; IconFilename: "{app}\{#AppExe}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#AppExe}"; Description: "{cm:LaunchProgram,{#AppName}}"; Flags: nowait postinstall
