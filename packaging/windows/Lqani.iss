; Inno Setup script -> dist\Lqani-Setup-<version>.exe
; Do not run this by hand: build.bat calls it after building dist\Lqani.
; Per-user install (no admin rights): %LOCALAPPDATA%\Programs\Lqani

#ifndef AppVersion
  #define AppVersion "1.0.0"
#endif
#define Root "..\.."
#define Src Root + "\dist\Lqani"

[Setup]
AppId={{8F3C2A51-6B7D-4E2A-9C1F-FACE5EA2C401}
AppName=Lqani
AppVersion={#AppVersion}
AppVerName=Lqani {#AppVersion}
AppPublisher=AT-ABDO
VersionInfoVersion={#AppVersion}
VersionInfoProductName=Lqani
VersionInfoDescription=Lqani Setup
DefaultDirName={localappdata}\Programs\Lqani
DisableProgramGroupPage=yes
DisableDirPage=auto
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
OutputDir={#Root}\dist
OutputBaseFilename=Lqani-Setup-{#AppVersion}
SetupIconFile={#Root}\face_search.ico
UninstallDisplayIcon={app}\Lqani.exe
UninstallDisplayName=Lqani
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
CloseApplications=yes

[Languages]
Name: "en"; MessagesFile: "compiler:Default.isl"
Name: "fr"; MessagesFile: "compiler:Languages\French.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[Files]
Source: "{#Src}\Lqani.exe"; DestDir: "{app}"; Flags: ignoreversion
Source: "{#Src}\app\*"; DestDir: "{app}\app"; Flags: ignoreversion recursesubdirs createallsubdirs

[InstallDelete]
; the app was called "Face Search" before 1.6.1 (same AppId: an update stays in the folder it had)
Type: files; Name: "{app}\Face Search.exe"
Type: files; Name: "{autoprograms}\Face Search.lnk"
Type: files; Name: "{autodesktop}\Face Search.lnk"

[Icons]
Name: "{autoprograms}\Lqani"; Filename: "{app}\Lqani.exe"; IconFilename: "{app}\app\face_search.ico"; Comment: "Find every photo of someone"
Name: "{autodesktop}\Lqani"; Filename: "{app}\Lqani.exe"; IconFilename: "{app}\app\face_search.ico"; Tasks: desktopicon

[Run]
Filename: "{app}\Lqani.exe"; Description: "{cm:LaunchProgram,Lqani}"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
; files Python creates while running (__pycache__) and the app's settings
Type: filesandordirs; Name: "{app}\app"
Type: filesandordirs; Name: "{localappdata}\FaceSearch"
