; Windows x64 installer. Compile with Inno Setup 6 on a 64-bit Windows machine.
#define AppVersion "0.1.0"

[Setup]
AppId={{7C2E1A44-9B0D-4E5A-8F31-6A1D0C4B9E22}
AppName=重复区域检测
AppVersion={#AppVersion}
AppPublisher=ImgCopyDetector
DefaultDirName={localappdata}\ImgCopyDetector
DefaultGroupName=重复区域检测
DisableProgramGroupPage=yes
OutputDir=Output
OutputBaseFilename=ImgCopyDetector-Setup-x64
Compression=lzma2
SolidCompression=yes
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
PrivilegesRequired=lowest
WizardStyle=modern
UninstallDisplayIcon={app}\ImgCopyDetector.exe

[Files]
Source: "..\dist\ImgCopyDetector\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\重复区域检测"; Filename: "{app}\ImgCopyDetector.exe"; WorkingDir: "{app}"
Name: "{autodesktop}\重复区域检测"; Filename: "{app}\ImgCopyDetector.exe"; WorkingDir: "{app}"

[Run]
Filename: "{app}\ImgCopyDetector.exe"; Description: "启动重复区域检测"; Flags: nowait postinstall skipifsilent
