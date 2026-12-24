; JARVIS Windows installer (Inno Setup 6)
; বিল্ড: build_installer.bat  (আগে dist\JARVIS.exe থাকতে হবে;
; না থাকলে build_installer.bat নিজে build_exe.bat চালিয়ে নেবে।
; Inno Setup না থাকলে build_installer.bat নিজে থেকেই
; setup_builder.py দিয়ে fallback ইনস্টলার বানিয়ে নেয়।)
; ফলাফল: installer\JARVIS-Setup.exe
;
; Silent install (Wine smoke / অটোমেশন):
;   JARVIS-Setup.exe /VERYSILENT /SUPPRESSMSGBOXES /NORESTART
;   ঐচ্ছিক: /DIR="C:\path\to\JARVIS"  /TASKS="desktopicon"
;
; সংস্করণ বদলাতে: ISCC /DMyAppVersion=1.2.1 JARVIS-Setup.iss
; (jarvis/__init__.py-এর __version__-এর সঙ্গে মিলিয়ে রাখুন।)
;
; নিরাপত্তা: এই স্ক্রিপ্টে কোনো API key/secret নেই এবং থাকবেও না।
; .env শুধু .env.example থেকে তৈরি হয়, তাও শুধু আগে থেকে না থাকলে।

#ifndef MyAppVersion
  #define MyAppVersion "1.2.0"
#endif
#define MyAppName "JARVIS"
#define MyAppPublisher "JARVIS"
#define MyAppExeName "JARVIS.exe"

[Setup]
; AppId কখনো বদলাবেন না — আপগ্রেড/আনইনস্টল চেনার জন্য এটি স্থির।
AppId={{8F3A2C41-6B7D-4E2A-9C51-4A4152564953}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppVerName={#MyAppName} {#MyAppVersion}
AppPublisher={#MyAppPublisher}
VersionInfoVersion={#MyAppVersion}
VersionInfoProductName={#MyAppName}
VersionInfoDescription=JARVIS Setup
; Per-user ইনস্টল: Administrator লাগবে না, আর exe-র পাশের
; .env ফাইলে JARVIS নিজে key লিখতে পারবে (config.py প্রথমে
; exe-র ফোল্ডারের .env খোঁজে)। Program Files-এ রাখলে তা
; লেখা যেত না।
PrivilegesRequired=lowest
DefaultDirName={localappdata}\Programs\JARVIS
DefaultGroupName=JARVIS
DisableProgramGroupPage=yes
DirExistsWarning=no
OutputDir=installer
OutputBaseFilename=JARVIS-Setup
SetupIconFile=jarvis\assets\avatar\avatar.ico
UninstallDisplayIcon={app}\avatar.ico
UninstallDisplayName={#MyAppName} {#MyAppVersion}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
MinVersion=10.0.17763
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
CloseApplications=yes
RestartIfNeededByRun=no
; ইনস্টলের আগে/পরে বাংলায় নির্দেশনা
InfoBeforeFile=installer\info-before-bn.txt
InfoAfterFile=installer\info-after-bn.txt

[Languages]
; Inno Setup-এর সঙ্গে বাংলা .isl আসে না; উইজার্ডের বোতাম
; ইংরেজিতে থাকলেও সব নির্দেশনা/অপশন বাংলায় দেওয়া হয়েছে।
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "ডেস্কটপে JARVIS শর্টকাট তৈরি করুন"; GroupDescription: "অতিরিক্ত অপশন:"

[Files]
Source: "dist\JARVIS.exe"; DestDir: "{app}"; Flags: ignoreversion
Source: "MANUAL-BN.md"; DestDir: "{app}"; Flags: ignoreversion
Source: "README.md"; DestDir: "{app}"; Flags: ignoreversion
Source: ".env.example"; DestDir: "{app}"; Flags: ignoreversion
Source: "jarvis\assets\avatar\avatar.ico"; DestDir: "{app}"; Flags: ignoreversion
Source: "installer\info-before-bn.txt"; DestDir: "{app}"; DestName: "INSTALL-BN.txt"; Flags: ignoreversion
Source: "installer\info-after-bn.txt"; DestDir: "{app}"; DestName: "FIRST-RUN-BN.txt"; Flags: ignoreversion
; .env শুধু প্রথমবার তৈরি হবে — আগে থেকে থাকলে (আগের API key
; সহ) ইনস্টলার সেটি ছোঁবে না, আনইনস্টলেও মুছবে না।
; জায়গা: exe-র পাশে ({app}\.env) — JARVIS সেখানেই প্রথমে খোঁজে।
Source: ".env.example"; DestDir: "{app}"; DestName: ".env"; Flags: onlyifdoesntexist uninsneveruninstall

[Icons]
Name: "{group}\JARVIS"; Filename: "{app}\{#MyAppExeName}"; WorkingDir: "{app}"; IconFilename: "{app}\avatar.ico"
Name: "{group}\JARVIS প্রথমবারের সেটআপ (API key)"; Filename: "{app}\{#MyAppExeName}"; Parameters: "setup --gui"; WorkingDir: "{app}"; IconFilename: "{app}\avatar.ico"
Name: "{group}\JARVIS ম্যানুয়াল (বাংলা)"; Filename: "{app}\MANUAL-BN.md"
Name: "{userdesktop}\JARVIS"; Filename: "{app}\{#MyAppExeName}"; WorkingDir: "{app}"; IconFilename: "{app}\avatar.ico"; Tasks: desktopicon

[Run]
; প্রথমবারের সেটআপ উইজার্ড (API key বসানো) — ডিফল্টে টিক দেওয়া।
; JARVIS.exe setup --gui কমান্ডটি cli.py-তে আছে।
Filename: "{app}\{#MyAppExeName}"; Parameters: "setup --gui"; Description: "প্রথমবারের সেটআপ উইজার্ড চালু করুন (API key বসানো)"; Flags: nowait postinstall skipifsilent
; সরাসরি JARVIS GUI — চাইলে টিক দিন।
Filename: "{app}\{#MyAppExeName}"; Description: "JARVIS চালু করুন"; Flags: nowait postinstall skipifsilent unchecked

[UninstallDelete]
; শুধু ইনস্টলারের নিজের তৈরি অস্থায়ী ফাইল; .env/ডেটা কখনো নয়।
Type: files; Name: "{app}\INSTALL-BN.txt"
Type: files; Name: "{app}\FIRST-RUN-BN.txt"
