; Inno Setup script -> dist\FaceSearch-Setup-<version>.exe
; Do not run this by hand: build.bat calls it after building dist\FaceSearch.
; Per-user install (no admin rights): %LOCALAPPDATA%\Programs\Face Search

#ifndef AppVersion
  #define AppVersion "1.0.0"
#endif
#define Root "..\.."
#define Src Root + "\dist\FaceSearch"

[Setup]
AppId={{8F3C2A51-6B7D-4E2A-9C1F-FACE5EA2C401}
AppName=Face Search
AppVersion={#AppVersion}
AppVerName=Face Search {#AppVersion}
AppPublisher=Face Search
VersionInfoVersion={#AppVersion}
VersionInfoProductName=Face Search
VersionInfoDescription=Face Search Setup
DefaultDirName={localappdata}\Programs\Face Search
DisableProgramGroupPage=yes
DisableDirPage=auto
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
OutputDir={#Root}\dist
OutputBaseFilename=FaceSearch-Setup-{#AppVersion}
SetupIconFile={#Root}\face_search.ico
UninstallDisplayIcon={app}\Face Search.exe
UninstallDisplayName=Face Search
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
Source: "{#Src}\Face Search.exe"; DestDir: "{app}"; Flags: ignoreversion
Source: "{#Src}\app\*"; DestDir: "{app}\app"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\Face Search"; Filename: "{app}\Face Search.exe"; IconFilename: "{app}\app\face_search.ico"; Comment: "Find every photo of someone"
Name: "{autodesktop}\Face Search"; Filename: "{app}\Face Search.exe"; IconFilename: "{app}\app\face_search.ico"; Tasks: desktopicon

[Run]
Filename: "{app}\Face Search.exe"; Description: "{cm:LaunchProgram,Face Search}"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
; files Python creates while running (__pycache__) and the app's settings
Type: filesandordirs; Name: "{app}\app"
Type: filesandordirs; Name: "{localappdata}\FaceSearch"
