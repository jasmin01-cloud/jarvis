# Changelog — JARVIS

সব উল্লেখযোগ্য পরিবর্তন এই ফাইলে লেখা হয়। সংস্করণ নম্বর
[Semantic Versioning](https://semver.org/) অনুসরণ করে।

## [1.2.0] — 2026-12-23

### Responsive GUI ও Expand/Collapse

- সম্পূর্ণ flexible/responsive GUI: consistent margin/padding,
  grid weights, scrollable tab, দুই দিকের table scroll ও column
  resize, narrow/wide layout, avatar scaling, DPI awareness,
  font scaling, dark/light theme, window/splitter/panel অবস্থা
  সংরক্ষণ।
- সব tab-এ ৩৩টি collapsible section (header click ও keyboard),
  expand-all/collapse-all, অবস্থা persisted।

### অসম্পূর্ণ ফিচার সম্পূর্ণ

- Bank Reconciliation: statement ও book import, auto-match,
  unmatched/duplicate report, balance reconciliation, CSV/PDF।
- দুই লাইনের বেশি voucher: user_confirm সুরক্ষাসহ supervised
  live path (`--confirm-multi-line`)।
- Sales VAT: শতাংশ VAT সঠিকভাবে amount-এ রূপান্তর ও টাইপ,
  amount/percent মিল যাচাই (আগের bug fix)।
- Backup/restore (checksum, secret-সুরক্ষা), update checker,
  PDF report export, master-data editor CLI, optional feature
  status/install নির্দেশনা (`features`/`doctor`), CalDAV
  crash-সুরক্ষা।

- Provider fallback: Gemini 404 হলে flash fallback মডেল ও
  ListModels থেকে উপলব্ধ মডেল; OpenRouter 402 হলে free মডেলে
  স্বয়ংক্রিয় fallback ও ক্রেডিট সতর্কতা; Settings-এ
  "সংযোগ পরীক্ষা করুন" বোতাম, working model সংরক্ষণ।
- Windows installer `JARVIS-Setup.exe`: per-user install,
  desktop/start shortcut (avatar icon), Bengali info pages,
  প্রথমবারের setup wizard, বিদ্যমান `.env` কখনো overwrite নয়।

## [1.1.1] — 2026-12-23

### Windows EXE প্যাকেজিং

- `build_exe.bat` এখন সত্যিকারের এক-ক্লিক: Python খুঁজে, `.venv`
  তৈরি করে, প্যাকেজ + PyInstaller ইনস্টল করে `dist\JARVIS.exe`
  বানায়, পাশে `.env` ও ম্যানুয়াল কপি করে — সব বার্তা বাংলায়।
- Frozen EXE পাথ ঠিক করা: `.env` EXE-র পাশে খোঁজা হয় (শর্টকাট
  থেকেও), লেখা না গেলে `~/.jarvis`-এ ফিরে যায়; অ্যাভাটার সম্পদ
  EXE-র ভেতরে।
- Windowed EXE-তেও CLI আউটপুট: `JARVIS.exe self-test` কনসোলে
  ফল দেখায়, ডাবল-ক্লিকে কনসোল জানালা আসে না।
- EXE-তে সংস্করণ তথ্য (Properties → Details) ও অ্যাভাটার আইকন;
  UPX বন্ধ (অ্যান্টিভাইরাস ভুল সতর্কতা কমাতে)।
- Inno Setup ইনস্টলার: `JARVIS-Setup.iss` + `build_installer.bat`
  → `installer\JARVIS-Setup.exe` (ডেস্কটপ শর্টকাটসহ)।

## [1.1.0] — 2026-12-23

### JARVIS অ্যাভাটার অ্যানিমেশন

- বেছে নেওয়া JARVIS অ্যাভাটার সফটওয়্যারে যুক্ত: `avatar.png`,
  বহু-আকারের `avatar.ico` (উইন্ডো/টাস্কবার/শর্টকাট/EXE আইকন) ও
  idle/waking/connecting/working/making/milestone অ্যানিমেশন
  ফ্রেম (ভ্যারিয়েন্ট ভিডিও থেকে তৈরি)।
- ১১টি অবস্থার অ্যানিমেশন ইঞ্জিন: idle, waking, connecting,
  listening, thinking, speaking, working, making, success,
  milestone, error — ঘূর্ণায়মান বলয়, pulsing glow, waveform বার,
  কক্ষপথের বিন্দু, অগ্রগতি বলয়, কণা-বিস্ফোরণ, লাল error pulse।
- Splash screen, Dashboard hero, Chat ও Data Entry অ্যাভাটার
  (অবস্থা অনুযায়ী বদলায়), ভাসমান ডেস্কটপ মিনি-উইজেট
  (টানা যায়, ক্লিকে মূল উইন্ডো, ডান-ক্লিক মেনু)।
- Settings-এ অ্যানিমেশন চালু/বন্ধ, গতি, আকার, ভাসমান উইজেট ও
  reduced-motion; `.env`-এ সংরক্ষিত।

## [1.0.0] — 2026-12-23

প্রথম পূর্ণাঙ্গ প্রকাশ। ধাপে ধাপে গড়ে ওঠা সব মডিউল একসঙ্গে,
ইনস্টলার, GUI, বাংলা নির্দেশিকা ও EXE বিল্ডসহ।

### Troyee ডেটা এন্ট্রি (ছয়টি মডিউল)

- **Purchase** — supplier বিল থেকে Purchase Invoice এন্ট্রি: বিল +
  supplier অনুযায়ী grouping, লাইন অঙ্ক (পরিমাণ × দর − ছাড় + VAT) ও
  ইনভয়েস মোট যাচাই, ডুপ্লিকেট বিল ধরা, Add/Less পপআপ সামলানো,
  Net Amount মিললেই Save।
- **Sales** — Sales Invoice এন্ট্রি: সোর্স থেকে Rate টাইপ (Rate 0
  সতর্কতা), VATসহ হিসাব যাচাই, স্টক যাচাই, Add/Less পপআপ, Net
  Amount মিললেই Save।
- **Payment / Receipt** — PV/RV ভাউচার: সহজ (Party + Amount + Mode)
  ও স্পষ্ট (Ledger + Debit/Credit) দুই স্টাইল, Debit = Credit যাচাই,
  cheque নিয়ম, mode/cheque তথ্য Narration-এ, contra অঙ্ক যাচাই।
- **Journal** — JV ভাউচার: Dr/Cr লাইন যাচাই, একই ledger দুই দিকে ও
  Cash/Bank-in-Journal সতর্কতা, Dr আগে সাজানো plan।
- **Contra** — CV ভাউচার: শুধু Cash ↔ Bank স্থানান্তর, From (Cr) →
  To (Dr) ক্রম, ledger ধরন যাচাই।
- সব মডিউলে: প্রিভিউ, যাচাই, plan (কিছু টাইপ না করে পুরো ক্রম দেখা),
  অনুমোদনে লাইভ এন্ট্রি, নামের হুবহু মিল যাচাই, ইনভয়েস/ভাউচার
  অনুযায়ী checkpoint/resume, CSV রিপোর্ট, আগে/পরে স্ক্রিনশট,
  মাঝে বিরতি, failsafe (মাউস উপরের-বাম কোণে)।
- Troyee Purchase/Sales Register ও Voucher List রিপোর্ট এক্সপোর্ট
  চেনা ও পড়া; আগেই এন্ট্রি করা তথ্য আবার এন্ট্রি ঠেকানো
  (re-entry guard)।
- **মাস্টার ডেটা আমদানি** (`master-import`): supplier/customer/item/
  ledger/স্টক/বকেয়া তালিকা দিয়ে এন্ট্রির আগেই নাম ও হিসাব যাচাই।
- **ক্যালিব্রেশন wizard** (`calibrate-wizard`, GUI Calibration ট্যাব):
  প্রতিটি মডিউলের ফিল্ড/বাটন আপনার PC-র স্ক্রিন অনুযায়ী ধাপে ধাপে
  রেকর্ড করা; Save-পরবর্তী আচরণ প্রথম এন্ট্রিতে নিশ্চিত করা।

### AI, চ্যাট ও নথি

- Gemini → OpenRouter fallback router, মডেল/provider `.env` থেকে।
- প্রসঙ্গ মনে রাখা চ্যাট, স্থায়ী মেমরি (remember/recall/forget,
  লোকাল SQLite), নথি দিয়ে প্রশ্ন ও সারসংক্ষেপ, অগোছালো PDF থেকে
  AI extraction, বড় কাজের ধাপে ধাপে কমান্ড পরিকল্পনা ও অনুমোদন।
- Excel (.xlsx/.xls), CSV, PDF পড়া; বাংলা সংখ্যা ও তারিখ normalize;
  কলাম mapping ও fuzzy suggestion; স্ক্যান PDF-এর OCR (ঐচ্ছিক);
  স্ক্রিনশট ও Gemini vision প্রশ্ন (ঐচ্ছিক)।

### কম্পিউটার এজেন্ট

- অ্যাপ/URL/ফাইল খোলা, অ্যাপ বন্ধ করা (অনুমোদনসহ), ক্লিপবোর্ড,
  ভলিউম নিয়ন্ত্রণ, ব্রাউজার খোঁজা, ফোল্ডার দেখা, সিস্টেম তথ্য।
- ফাইল খোঁজা ও গোছানো (dry-run আগে, অনুমোদনে প্রয়োগ, undo তথ্য),
  নিরাপদ shell (ধ্বংসাত্মক কমান্ড ব্লক), Recycle Bin-এ মোছা,
  অডিট লগ, skills চালু/বন্ধ।

### ইমেইল, ক্যালেন্ডার, রিমাইন্ডার, ভয়েস

- **ইমেইল** (`mail`): IMAP দিয়ে পড়া/খোঁজা/সারসংক্ষেপ, SMTP দিয়ে
  পাঠানো — খসড়া দেখিয়ে অনুমোদন ছাড়া পাঠানো হয় না।
- **ক্যালেন্ডার** (`calendar`): CalDAV দিয়ে অনুষ্ঠান দেখা ও যোগ
  করা (অনুমোদনসহ)।
- **রিমাইন্ডার ও শিডিউলার** (`remind`/`reminders`, `schedule`,
  `daemon`): বাংলা/ইংরেজি সময়, নিয়মিত কাজ, Windows নোটিফিকেশন।
- **ভয়েস ও wake word**: বাংলা/ইংরেজি কথা শোনা ও বলা, "Jarvis"
  বলে ডাকা (ঐচ্ছিক প্যাকেজ ও মাইক লাগে)।

### GUI ও প্যাকেজিং

- পূর্ণ GUI: Dashboard, Chat, Data Entry, Calibration, Settings,
  Memory, Reminders, Reports, Help ট্যাব; সেটআপ wizard (`setup`)।
- `install.bat` (Python যাচাই, `.venv`, মূল + ঐচ্ছিক প্যাকেজ, `.env`,
  ডেস্কটপ শর্টকাট), `run.bat` (GUI বা কমান্ড), `build_exe.bat` +
  `jarvis.spec` দিয়ে এক ফাইলের `dist\JARVIS.exe`।
- `doctor` ও `self-test` দিয়ে ইনস্টল ও মূল কাজের স্ব-যাচাই।
- সম্পূর্ণ বাংলা ব্যবহার নির্দেশিকা **MANUAL-BN.md**।

### নিরাপত্তা

- লগইন/পাসওয়ার্ড/OTP/CAPTCHA সবসময় ব্যবহারকারীর হাতে; লাইভ কাজে
  স্পষ্ট অনুমোদন; key শুধু `.env`-এ; ডেটা লোকালেই থাকে।

---

## আগের সংস্করণসমূহ (সংক্ষেপে)

- **0.7.x** — Contra ভাউচার মডিউল ও আসল Troyee config; Journal
  keyboard workflow ভিডিও থেকে নিশ্চিত; Payment/Receipt/Journal/
  Contra রিপোর্ট parser ও re-entry guard।
- **0.6.x** — Journal ভাউচার মডিউল, আসল config, Voucher List
  (Narrationসহ) parser।
- **0.5.x** — Payment/Receipt ভাউচার মডিউল, আসল Troyee ডায়ালগ
  config, Receipt keyboard workflow নিশ্চিত, Voucher List parser।
- **0.4.x** — Sales ইনভয়েস মডিউল ও আসল স্ক্রিন config; Sales
  Register parser (VATসহ হিসাব) ও re-entry guard।
- **0.3.x** — Troyee 2.4 Purchase স্ক্রিন অনুযায়ী আসল config;
  নিশ্চিত Purchase workflow (exact নাম, Add/Less পপআপ, Net যাচাই,
  Save → Yes, বিরতি); Purchase Register (.xls) parser।
- **0.2.x** — Purchase ইনভয়েস মডেল, grouping ও যাচাই, dry-run
  entry plan।
- **0.1.x** — ভিত্তি: Gemini/OpenRouter router, Excel/CSV/PDF পড়া,
  field mapping, dry-run/web/desktop এন্ট্রি, checkpoint ও রিপোর্ট,
  কম্পিউটার কমান্ড, মেমরি/রিমাইন্ডার/ফাইল টুল, GUI, voice/vision/OCR
  সংযোগ।
