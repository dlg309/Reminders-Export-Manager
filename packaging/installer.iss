; Inno Setup recipe. Run through build.ps1, which passes Version, Source and Output.
#define Name "Reminder Splitter"
[Setup]
AppId={{7C1E3C52-5B0E-4E0B-9B57-3B1D3B0E8F21}
AppName={#Name}
AppVersion={#Version}
AppVerName={#Name} {#Version}
VersionInfoVersion={#Version}
DefaultDirName={autopf}\{#Name}
DisableProgramGroupPage=yes
DisableDirPage=auto
; Installs for the current user without an administrator password
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.17763
OutputDir={#Output}
OutputBaseFilename=Reminder Splitter Setup {#Version}
SetupIconFile={#SourcePath}..\splitter\assets\icon.ico
UninstallDisplayIcon={app}\{#Name}.exe
UninstallDisplayName={#Name}
WizardStyle=modern
Compression=lzma2/normal
LZMANumBlockThreads=8
LZMABlockSize=65536
LZMAUseSeparateProcess=yes
CloseApplications=yes

[Tasks]
Name: desktopicon; Description: "Create a desktop shortcut"

[InstallDelete]
; an update must not leave old program files behind
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "{#Source}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\{#Name}"; Filename: "{app}\{#Name}.exe"; AppUserModelID: "ReminderSplitter.App"
Name: "{autodesktop}\{#Name}"; Filename: "{app}\{#Name}.exe"; Tasks: desktopicon; AppUserModelID: "ReminderSplitter.App"

[Run]
Filename: "{app}\{#Name}.exe"; Description: "Open {#Name}"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
; the app's own settings, log and work folder. Saved reminders are never touched.
Type: filesandordirs; Name: "{localappdata}\{#Name}"
