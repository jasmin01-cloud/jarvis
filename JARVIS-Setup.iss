; JARVIS Windows installer (Inno Setup 6)
; বিল্ড: build_installer.bat  (আগে dist\JARVIS.exe থাকতে হবে,
; না থাকলে build_installer.bat নিজে build_exe.bat চালিয়ে নেবে)
; ফলাফল: installer\JARVIS-Setup.exe

#define MyAppName "JARVIS"
#define MyAppVersion "1.1.1"
#define MyAppPublisher "JARVIS"
#define MyAppExeName "JARVIS.exe"

[Setup]
AppId={{8F3A2C41-6B7D-4E2A-9C51-4A4152564953}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
DefaultDirName={autopf}\JARVIS
DefaultGroupName=JARVIS
DisableProgramGroupPage=yes
OutputDir=installer
OutputBaseFilename=JARVIS-Setup
SetupIconFile=jarvis\assets\avatar\avatar.ico
UninstallDisplayIcon={app}\{#MyAppExeName}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
; .env ও ডেটা ব্যবহারকারীর নিজের ফোল্ডারে থাকে, তাই
; Program Files-এ ইনস্টল হলেও key/ডেটা লিখতে সমস্যা হয় না
; (JARVIS নিজে ~/.jarvis-এ ফিরে যায় যখন exe-র পাশে লেখা যায় না)।

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "ডেস্কটপে JARVIS শর্টকাট তৈরি করুন"; GroupDescription: "অতিরিক্ত:"

[Files]
Source: "dist\JARVIS.exe"; DestDir: "{app}"; Flags: ignoreversion
Source: "MANUAL-BN.md"; DestDir: "{app}"; Flags: ignoreversion
Source: "README.md"; DestDir: "{app}"; Flags: ignoreversion
Source: ".env.example"; DestDir: "{app}"; Flags: ignoreversion
; .env শুধু প্রথমবার (আগের key মুছবে না)
Source: ".env.example"; DestDir: "{userappdata}\JARVIS"; DestName: ".env"; Flags: onlyifdoesntexist uninsneveruninstall

[Icons]
Name: "{group}\JARVIS"; Filename: "{app}\{#MyAppExeName}"; IconFilename: "{app}\{#MyAppExeName}"
Name: "{group}\JARVIS ম্যানুয়াল (বাংলা)"; Filename: "{app}\MANUAL-BN.md"
Name: "{autodesktop}\JARVIS"; Filename: "{app}\{#MyAppExeName}"; IconFilename: "{app}\{#MyAppExeName}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "JARVIS চালু করুন"; Flags: nowait postinstall skipifsilent
