# JARVIS v1.1.0

আপনার কম্পিউটারের ব্যক্তিগত সহকারী — বাংলা ও ইংরেজিতে। JARVIS
**Gemini API** ও **OpenRouter API** দিয়ে প্রশ্নের উত্তর দেয়, নথি
পড়ে বোঝে, কম্পিউটারের কাজ করে, ইমেইল ও ক্যালেন্ডার সামলায়,
রিমাইন্ডার ও শিডিউল করা কাজ চালায়, ভয়েসে কথা শোনে ও বলে, এবং
**Excel / CSV / PDF ফাইলের তথ্য Troyee Enterprise Accounting
Software (Desktop)-এ নির্ভরযোগ্যভাবে এন্ট্রি দেয়** — Purchase,
Sales, Payment, Receipt, Journal ও Contra, প্রতিটিতে প্রিভিউ,
হিসাব যাচাই, এন্ট্রি-পরিকল্পনা, আপনার অনুমোদনে লাইভ এন্ট্রি,
checkpoint/resume ও রিপোর্টসহ।

> **ব্যবহার নির্দেশিকা (বাংলা): [MANUAL-BN.md](MANUAL-BN.md)** —
> ইনস্টল থেকে প্রতিটি মডিউলের এন্ট্রি পর্যন্ত সব ধাপ সেখানে আছে।

## ফিচার

| ক্ষেত্র | কী করতে পারে |
|---|---|
| **Troyee ডেটা এন্ট্রি** | Purchase, Sales, Payment, Receipt, Journal, Contra — ফাইল প্রিভিউ → হিসাব যাচাই (লাইন অঙ্ক, মোট, Debit = Credit, ডুপ্লিকেট, অজানা নাম) → plan দেখা → অনুমোদনে লাইভ এন্ট্রি → checkpoint ও CSV রিপোর্ট। নাম হুবহু না মিললে বা মোট না মিললে Save না করে থামে। Troyee Register/Voucher List রিপোর্ট আবার এন্ট্রি ঠেকানো হয়। |
| **নথি** | `.xlsx`, `.xls`, `.csv`, text-layer PDF পড়া; বাংলা সংখ্যা ও তারিখ normalize; কলাম mapping ও auto-suggestion; AI দিয়ে অগোছালো PDF থেকে কাঠামোবদ্ধ তথ্য; স্ক্যান PDF-এর OCR (ঐচ্ছিক)। |
| **AI চ্যাট ও মেমরি** | Gemini → OpenRouter fallback router; প্রসঙ্গ মনে রাখা চ্যাট; স্থায়ী মেমরি (remember/recall/forget); নথি দিয়ে প্রশ্ন; বড় কাজের ধাপে ধাপে পরিকল্পনা ও অনুমোদন। |
| **অ্যাভাটার** | জীবন্ত অ্যানিমেটেড JARVIS অ্যাভাটার — splash, Dashboard, Chat, Data Entry, ভাসমান মিনি-উইজেট ও আইকনে; ১১টি অবস্থা (idle/waking/listening/thinking/speaking/working/success/error…)। |
| **GUI** | Dashboard, Chat, Data Entry, Calibration, Settings, Memory, Reminders, Reports, Help ট্যাব; সেটআপ ও ক্যালিব্রেশন wizard। |
| **কম্পিউটার এজেন্ট** | অ্যাপ/URL/ফাইল খোলা ও অ্যাপ বন্ধ করা, ক্লিপবোর্ড, ভলিউম, ব্রাউজার খোঁজা, ফাইল খোঁজা/গোছানো (dry-run আগে), সিস্টেম তথ্য, নিরাপদ shell (ধ্বংসাত্মক কমান্ড ব্লক), অডিট লগ। |
| **ইমেইল ও ক্যালেন্ডার** | IMAP দিয়ে ইমেইল পড়া/খোঁজা/সারসংক্ষেপ, SMTP দিয়ে পাঠানো (খসড়া দেখিয়ে অনুমোদনসহ); CalDAV ক্যালেন্ডার দেখা ও অনুষ্ঠান যোগ (অনুমোদনসহ)। |
| **রিমাইন্ডার ও শিডিউলার** | বাংলা/ইংরেজি সময়ে রিমাইন্ডার, নিয়মিত শিডিউল করা কাজ, daemon থেকে Windows নোটিফিকেশন। |
| **ভয়েস** | বাংলা/ইংরেজি কথা শোনা ও বলা, "Jarvis" wake word (ঐচ্ছিক প্যাকেজ ও মাইক লাগে)। |
| **মাস্টার ডেটা** | supplier/customer/item/ledger/স্টক/বকেয়া তালিকা আমদানি করে এন্ট্রির আগেই নাম ও হিসাব যাচাই। |
| **ওয়েব এন্ট্রি** | Playwright দিয়ে ওয়েব ফর্মে selector অনুযায়ী এন্ট্রি (ঐচ্ছিক); লগইন সবসময় নিজে। |
| **স্ব-পরীক্ষা** | `doctor` (ইনস্টল/key যাচাই) ও `self-test` (অফলাইনে মূল কাজ চালিয়ে যাচাই)। |

## JARVIS অ্যাভাটার (অ্যানিমেশন)

আপনার বেছে নেওয়া JARVIS অ্যাভাটার (নীল/সবুজ বলয়, জ্বলজ্বলে কেন্দ্র,
সোনালি ছোঁয়া) এখন সফটওয়্যারের সর্বত্র জীবন্ত অ্যানিমেশনসহ আছে:

- **Splash screen** — চালুর সময় অ্যাভাটার জেগে ওঠে (waking)।
- **Dashboard** — বড় অ্যাভাটার ও বর্তমান অবস্থা (প্রস্তুত/কাজ চলছে…)।
- **Chat** — ভাবার সময় thinking, উত্তর দেওয়ার সময় speaking
  (waveform বার), সমস্যা হলে error (লাল pulse)।
- **Data Entry** — এন্ট্রি চলাকালে working + অগ্রগতির বলয়,
  শেষে success/milestone (কণা-বিস্ফোরণ), ব্যর্থ হলে error।
- **ভাসমান মিনি-উইজেট** — Settings থেকে চালু করলে ডেস্কটপে
  সবসময় উপরে ছোট অ্যাভাটার থাকে; টেনে সরানো যায়, ক্লিকে মূল
  উইন্ডো খোলে, ডান-ক্লিকে মেনু (খুলুন / ভয়েস / রিমাইন্ডার / লুকান /
  বন্ধ করুন)।
- **আইকন** — উইন্ডো, টাস্কবার, ডেস্কটপ শর্টকাট ও `JARVIS.exe`-তে
  একই অ্যাভাটার আইকন।

অবস্থাগুলো: idle, waking, connecting, listening, thinking,
speaking, working, making, success, milestone, error — ঘূর্ণায়মান
বলয়, pulsing glow, শ্বাস-নেওয়া আকার, waveform, কক্ষপথের বিন্দু,
অগ্রগতি বলয় ও কণা-বিস্ফোরণসহ। Settings ট্যাবে অ্যানিমেশন
চালু/বন্ধ, গতি, আকার, ভাসমান উইজেট ও reduced-motion (কম
নড়াচড়া) বদলানো যায়; সেটিংস `.env`-এ সংরক্ষিত থাকে
(`JARVIS_AVATAR_*`)।

## দ্রুত শুরু (Windows)

1. Python 3.10+ ইনস্টল করুন ("Add python.exe to PATH"-এ টিক দিন)।
2. এই ফোল্ডারে **`install.bat`** চালান — `.venv` তৈরি, প্যাকেজ
   ইনস্টল, `.env` তৈরি ও চাইলে ডেস্কটপ শর্টকাট হয়ে যাবে।
   Troyee এন্ট্রি ও ভয়েসের জন্য ঐচ্ছিক প্যাকেজে **Y** দিন।
3. `.env` ফাইলে নিজের key বসান (বা GUI-এর Settings ট্যাব /
   `python -m jarvis setup` ব্যবহার করুন):

   ```ini
   GEMINI_API_KEY=আপনার-নিজের-key
   OPENROUTER_API_KEY=আপনার-নিজের-key
   ```

4. **`run.bat`** চালান — GUI খুলবে। যাচাই: `run.bat doctor`।
5. Troyee এন্ট্রির আগে GUI-এর **Calibration** ট্যাব থেকে প্রতিটি
   মডিউলের একবার ক্যালিব্রেশন করুন, তারপর Data Entry ট্যাবে
   প্রিভিউ → যাচাই → plan → ১টি ইনভয়েস/ভাউচার দিয়ে প্রথম লাইভ
   এন্ট্রি, ফল যাচাই করে পুরো ফাইল।

Python ছাড়া চালাতে: **`build_exe.bat` ডাবল-ক্লিক** করুন — Python
খুঁজে, `.venv` বানিয়ে, প্যাকেজ ইনস্টল করে একবারেই
`dist\JARVIS.exe` তৈরি করে দেবে (EXE-র পাশে `.env` ও ম্যানুয়ালসহ)।
EXE-র পাশের `.env`-এ নিজের API key বসান। ডাবল-ক্লিকে GUI,
কমান্ড লাইনে `JARVIS.exe self-test` / `JARVIS.exe doctor` চলবে।
ইনস্টলার চাইলে Inno Setup 6 ইনস্টল করে `build_installer.bat`
চালান → `installer\JARVIS-Setup.exe`।

macOS/Linux-এ:

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env   # নিজের key বসান
python -m jarvis gui
```

## কমান্ড লাইন

সব কমান্ডের অপশন: `python -m jarvis <কমান্ড> --help`।

```bat
python -m jarvis doctor
python -m jarvis setup
python -m jarvis self-test
python -m jarvis ask "আজকের কাজের একটা পরিকল্পনা বানাও"
python -m jarvis preview amar-file.xlsx
python -m jarvis validate amar-purchase.xlsx --entry-type purchase
python -m jarvis purchase-plan amar-purchase.xlsx --config amar-purchase-config.json
python -m jarvis enter amar-purchase.xlsx --target desktop --config amar-purchase-config.json --yes
python -m jarvis calibrate-wizard --help
python -m jarvis master-import --help
python -m jarvis mail --help
python -m jarvis calendar --help
python -m jarvis schedule --help
python -m jarvis daemon --help
```

মডিউল অনুযায়ী validate-এর `--entry-type`: `purchase`, `sales`,
`payment`, `receipt`, `journal`, `contra`। Plan কমান্ড:
`purchase-plan`, `sales-plan`, `payment-plan`, `receipt-plan`,
`journal-plan`, `contra-plan`, `voucher-plan`। এছাড়া `remember`/
`recall`/`forget`, `remind`/`reminders`, `open`/`ls`/`sysinfo`/
`shell`, `files`/`organize`, `voice`, `screenshot`/`vision-ask`/
`ocr`, `chat`, `plan-command`, `doc-extract`, `computer`,
`stop` (জরুরি স্টপ), `audit`, `skills`, `make-samples`। প্রতিটির ব্যাখ্যা
[MANUAL-BN.md](MANUAL-BN.md)-এর ২১ নম্বর অংশে।

টেমপ্লেট ও উদাহরণ ফাইল `examples\` ফোল্ডারে — Troyee-র ছয়টি
মডিউলের টেমপ্লেট, mapping ও config `examples\troyee\`-তে, প্রতিটি
মডিউলের নিজস্ব গাইডসহ (`README-PURCHASE.md`, `README-SALES.md`,
`README-VOUCHER.md`, `README-JOURNAL.md`, `README-CONTRA.md`)।

## নিরাপত্তা

- **লগইন, পাসওয়ার্ড, OTP, CAPTCHA সবসময় আপনি নিজে** — JARVIS
  এগুলো চায় না, রাখে না, bypass করে না।
- লাইভ এন্ট্রি, ইমেইল পাঠানো, ফাইল সরানো/মোছা, অ্যাপ বন্ধ করা —
  প্রতিটিতে স্পষ্ট অনুমোদন লাগে (GUI বোতাম / CLI `--yes`)।
- এন্ট্রির আগে প্রিভিউ ও যাচাই বাধ্যতামূলক ধাপ; error থাকলে বা
  নাম/মোট না মিললে Save না করে থেমে যায়। অনুমানে নাম বাছাই নয়।
- checkpoint থাকায় মাঝপথে থামলেও ডুপ্লিকেট এন্ট্রি হয় না; প্রতিটি
  রানের CSV রিপোর্ট ও স্ক্রিনশট থাকে; সব গুরুত্বপূর্ণ কাজ অডিট লগে।
- API key ও অ্যাকাউন্টের পাসওয়ার্ড শুধু আপনার `.env` ফাইলে;
  মেমরি/রিমাইন্ডার লোকাল SQLite ডেটাবেসে (`~/.jarvis/jarvis.db`)।
- ধ্বংসাত্মক shell কমান্ড সম্পূর্ণ ব্লক; ফাইল মোছা Recycle Bin-এ যায়।

## সীমাবদ্ধতা (সৎভাবে)

- **ক্যালিব্রেশন আপনার PC-তেই করতে হয়** — স্ক্রিন, scaling ও
  Troyee জানালার আকার প্রতিটি কম্পিউটারে আলাদা। রেজোলিউশন/scaling
  বদলালে আবার ক্যালিব্রেশন করুন।
- **প্রতিটি মডিউলের প্রথম লাইভ এন্ট্রিতে** Save-এর পরের আচরণ
  (Yes/No, Print জানালা) নিজে লক্ষ করে wizard-এ জানাতে হয়; তারপর
  থেকে JARVIS নিজে সামলায়।
- AI চ্যাট/নথি-বিশ্লেষণের জন্য আপনার নিজের Gemini/OpenRouter key
  লাগে; ইমেইল/ক্যালেন্ডারের জন্য নিজের অ্যাকাউন্টের app password /
  CalDAV তথ্য লাগে।
- ভয়েসের জন্য ঐচ্ছিক প্যাকেজ ও মাইক্রোফোন, OCR-এর জন্য ঐচ্ছিক
  প্যাকেজসহ Tesseract ও Poppler সিস্টেম টুল লাগে।
- ২ লাইনের বেশি Journal/Contra ভাউচারে লাইভ এন্ট্রি আটকানো থাকে
  যতক্ষণ না আপনার স্ক্রিনে বাড়তি লাইন খোলার পদ্ধতি ক্যালিব্রেশনে
  নিশ্চিত হয়।
- অস্পষ্ট/হাতে লেখা তথ্যে ভুল হতে পারে — তাই প্রিভিউ ও যাচাইয়ের
  সতর্কতা সবসময় চোখে দেখুন।

## প্রজেক্টের গঠন

```text
jarvis/
├── jarvis/                  # মূল কোড (CLI, GUI, এন্ট্রি, AI, এজেন্ট)
├── examples/                # টেমপ্লেট, mapping, config
│   └── troyee/              # ছয়টি মডিউলের টেমপ্লেট ও গাইড
├── tests/                   # অফলাইন unittest
├── install.bat / run.bat    # Windows ইনস্টল ও চালু করা
├── build_exe.bat            # dist\JARVIS.exe তৈরি
├── jarvis.spec              # PyInstaller বিল্ড নির্দেশনা
├── requirements.txt         # মূল প্যাকেজ
├── requirements-optional.txt# ঐচ্ছিক প্যাকেজ (এন্ট্রি/ভয়েস/OCR/…)
├── .env.example             # সেটিংসের নমুনা (কপি করে .env)
├── MANUAL-BN.md             # বাংলা ব্যবহার নির্দেশিকা
├── CHANGELOG.md             # সংস্করণের ইতিহাস
├── ROADMAP.md               # আগামীর পরিকল্পনা
└── README.md
```

## Test

```bash
python -m unittest discover -s tests -v
python -m jarvis self-test
```

## আরও জানুন

- [MANUAL-BN.md](MANUAL-BN.md) — সম্পূর্ণ বাংলা নির্দেশিকা
- [CHANGELOG.md](CHANGELOG.md) — কোন সংস্করণে কী এসেছে
- [ROADMAP.md](ROADMAP.md) — পরবর্তী পরিকল্পনা

## v1.2.0 — Responsive GUI ও সম্পূর্ণ ফিচার

- GUI এখন সম্পূর্ণ responsive: window ছোট/বড় করলে layout মানিয়ে
  নেয়, সব section expand/collapse করা যায় (header-এ click বা
  keyboard), expand-all/collapse-all বোতাম আছে, dark/light theme
  ও font size Settings → Appearance থেকে বদলানো যায়, window ও
  panel-এর অবস্থা মনে থাকে।
- Bank Reconciliation: `bankrec match statement.csv book.csv`
  (CSV/PDF report সহ)।
- দুই লাইনের বেশি voucher supervised entry:
  `enter --confirm-multi-line` (প্রতি বাড়তি লাইনে নিশ্চিতকরণ)।
- Sales VAT শতাংশে দিলে amount হিসাব করে বসায়।
- `backup` / `restore --yes`, `update-check`, `report-pdf`,
  `master list|add|remove`, `features` কমান্ড যোগ হয়েছে।

- Gemini মডেল না পেলে (404) JARVIS নিজে flash fallback মডেল
  চেষ্টা করে; OpenRouter ক্রেডিট না থাকলে (402) free মডেলে
  চলে যায়। Settings → "সংযোগ পরীক্ষা করুন" দিয়ে কোন মডেল
  কাজ করছে দেখা ও সংরক্ষণ করা যায়। API key শুধু নিজের PC-র
  `.env`/setup wizard-এ বসান, কখনো চ্যাটে পাঠাবেন না।
- `JARVIS-Setup.exe` দিয়ে ইনস্টল করা যায় (admin লাগে না);
  desktop/start shortcut তৈরি হয়, প্রথমবার setup wizard খোলে।
