; Inno Setup script - turns the PyInstaller folder build into a real Setup.exe
; 1) python build_exe.py            (creates dist\CompilerVisualizer\)
; 2) open this file in Inno Setup (https://jrsoftware.org/isinfo.php) and press Compile
; The installer is written to installer_output\CompilerVisualizer_Setup.exe

#define MyAppName "Compiler Visualizer"
#define MyAppVersion "0.8.0"
#define MyAppPublisher "Ammar Jahangir, University of Kotli, AJ&K"
#define MyAppExeName "CompilerVisualizer.exe"

[Setup]
AppId={{7C1D2E4A-5B3F-4E8A-9A61-2D0F6B8C4E15}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
DefaultDirName={autopf}\{#MyAppName}
DefaultGroupName={#MyAppName}
DisableProgramGroupPage=yes
OutputDir=installer_output
OutputBaseFilename=CompilerVisualizer_Setup
SetupIconFile=assets\logo.ico
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
UninstallDisplayIcon={app}\{#MyAppExeName}
ArchitecturesInstallIn64BitMode=x64compatible

[Messages]
WelcomeLabel2=This will install [name/ver] on your computer.%n%nDeveloped by Ammar Jahangir%nSupervised by Dr. Shafina Bibi%nUniversity of Kotli, AJ&K%n%nIt is recommended that you close all other applications before continuing.
FinishedLabel=Setup has finished installing [name] on your computer. The application can be started from the shortcuts that were created.%n%nDeveloped by Ammar Jahangir%nSupervised by Dr. Shafina Bibi%nUniversity of Kotli, AJ&K

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Additional shortcuts:"

[Files]
Source: "dist\CompilerVisualizer\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "Launch {#MyAppName}"; Flags: nowait postinstall skipifsilent
