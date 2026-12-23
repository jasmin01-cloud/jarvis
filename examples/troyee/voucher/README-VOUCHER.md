# Troyee Payment / Receipt Voucher এন্ট্রি — JARVIS গাইড (v1.0.0)

> Journal Voucher-এর জন্য আলাদা গাইড: `README-JOURNAL.md`
> (একই মডিউল, ধরন `journal`; Add/Edit স্ক্রিনশট ও এন্ট্রির ভিডিও অনুযায়ী config, ২-লাইনের keyboard flow নিশ্চিত)।
> Contra Voucher-এর জন্য আলাদা গাইড: `README-CONTRA.md`
> (একই মডিউল, ধরন `contra`; Add + ভরা স্ক্রিনশট অনুযায়ী config, প্রথম লাইন Cr/From)।

> ✅ **সৎ অবস্থা:** Troyee 2.4-এর Payment ও Receipt Voucher ডায়ালগের
> Add + Edit স্ক্রিনশট ও Receipt এন্ট্রির ভিডিও দেখা হয়েছে, config
> সেই অনুযায়ী পূরণ করা। Payment-এর ভিডিও দেখা হয়নি — Receipt-এর
> উল্টো (symmetric) ধরে নেওয়া, প্রথম Payment টেস্টে নিশ্চিত করতে হবে।
> ভিডিও Save-এর আগেই শেষ — Save-পরবর্তী আচরণ এখনো অনুমান।
> Relative কোঅর্ডিনেট ডায়ালগের লেআউট থেকে অনুমান — আপনার PC-তে
> **calibration** (`window_rect`, Save/Yes কোঅর্ডিনেট, যাচাই মোড
> প্রথমে `user_confirm`) আর **১টি ভাউচার টেস্ট** বাকি। ততদিন লাইভ
> এন্ট্রি চালালে JARVIS নিজেই আটকে দেবে।

## নিশ্চিত স্ক্রিন (দুই ধরনেই একই ডায়ালগ)

- **Header:** Voucher No (`PV#......` / `RV#......`, Troyee নিজে
  তৈরি করে — যাচাই, টাইপ নয়), Date (`DDMMYYYY` টাইপ, দেখায়
  `DD-MM-YYYY`), Branch (আগে থেকে দেওয়া — শুধু যাচাই)।
- **গ্রিড:** `Particulars | Debit | Credit` — প্রতিটি লেজার লাইনের
  আগে preset **Dr/Cr** চিহ্ন, নিচে `Curr Bal:`।
  - Payment: আগে **Dr** party/expense লাইন, তারপর **Cr Cash**।
  - Receipt: আগে **Cr** party লাইন, তারপর **Dr Cash**।
  - Cash লেজারের নাম হুবহু **"Cash"**; ব্যাংকে হলে contra লাইনেই
    ব্যাংক লেজারের নাম বসবে।
- **Footer:** Narration, ডানদিকে Debit মোট ও Credit মোট;
  বাটন Day Book / Save / Close।
- ⚠️ স্ক্রিনে **Payment Mode / Cheque / Bank-এর কোনো ফিল্ড নেই** —
  সোর্স ফাইলে এসব থাকলে JARVIS Narration-এর শেষে যোগ করে দেয়
  (যেমন `... | Cheque | Cheque No: ... | Bank: ...`), config-এ
  `append_metadata_to_narration` বন্ধ করলে যোগ হবে না। Against
  Invoice নম্বরও একইভাবে Narration-এ যায়।

## যা তৈরি আছে

- **দুই স্টাইলের সোর্স ফাইল** (Excel/CSV/PDF):
  1. **Simple:** `Party + Amount + Payment Mode` — দিক JARVIS নিজে
     বের করে স্ক্রিনের ক্রমে সাজায়। একই Voucher No-এর একাধিক
     simple সারি হলে একাধিক party লাইন + একটি cash/bank লাইন।
  2. **Explicit:** `Ledger + Debit/Credit` সারি — স্ক্রিনের ক্রমে
     (Payment: Dr আগে; Receipt: Cr আগে) সাজিয়ে নেয়।
- **যাচাই (বাংলা বার্তাসহ):** তারিখ আবশ্যক/সঠিক, amount > 0,
  এক লাইনে Debit **অথবা** Credit, প্রতি ভাউচারে **মোট Dr = মোট
  Cr**, cheque mode হলে চেক নম্বর লাগবে (Narration-এর জন্য), bank
  mode হলে bank ledger লাগবে, ডুপ্লিকেট ভাউচার (ধরন+নম্বর),
  অজানা ledger/party সতর্কতা, allocation ও party balance সতর্কতা।
- **Entry plan (dry-run):** `payment-plan` / `receipt-plan` /
  `voucher-plan --type payment|receipt|journal` — নিচের নিশ্চিত keyboard
  ক্রমে। অসম্পূর্ণ calibration জায়গায় `[PLACEHOLDER]`।

## নিশ্চিত এন্ট্রি প্রক্রিয়া (Receipt ভিডিও থেকে)

1. **Accounts → Transactions → Receipt** — Add ডায়ালগ খোলে,
   Voucher No অটো, Date আজকের তারিখ, Branch আগে থেকে দেওয়া।
2. Date select-all করে `DDMMYYYY` টাইপ, **Enter** — প্রথম লাইনের
   ledger dropdown খোলে (সব ledger বর্ণানুক্রমে)।
3. নাম টাইপ করলে লিস্ট সেই জায়গায় লাফ দেয়, arrow key দিয়ে
   নড়াচড়া, **Enter**-এ exact ledger সিলেক্ট; নিচে Curr Bal
   (Dr/Cr) দেখায়, focus amount ঘরে যায়। কাছাকাছি নাম কখনো
   গ্রহণ নয় — exact মিল যাচাই না হলে JARVIS থামবে।
4. প্রথম লাইনে amount টাইপ, **Enter** — contra লাইন আসে
   **amount নিজে থেকে সমান বসে** (JARVIS আবার টাইপ করবে না,
   শুধু যাচাই; না মিললে থামবে), ledger লিস্ট খোলে।
5. Contra ledger (Cash/bank) সিলেক্ট, Enter, amount ঘর সিলেক্ট
   থাকে; আবার **Enter** — Narration ঘরে যায়, Narration টাইপ।
6. Footer-এ Debit মোট = Credit মোট; যাচাই করে Save → Yes
   (অনুমান) → পরের ভাউচারের আগে pause।

Payment-এ একই প্রক্রিয়া উল্টো দিকে ধরা হয়েছে (আগে Dr লাইনে
amount টাইপ, Cr contra amount অটো) — **অনুমান**, ভিডিও দেখা হয়নি।
- **Checkpoint/report ভাউচার অনুযায়ী** — মাঝপথে থামলে সফল ভাউচার
  আবার এন্ট্রি হবে না।

## Voucher List export (আগে এন্ট্রি করা — আবার এন্ট্রি বন্ধ)

দুই ধরনের Troyee export JARVIS চেনে ও পড়ে, কিন্তু এগুলো **আগেই
এন্ট্রি করা ভাউচার** বলে এন্ট্রি আটকে দেয় (`--allow-register-reentry`
ছাড়া চলবে না — শুধু অন্য কোম্পানি/ডাটাবেসে তোলার জন্য):

1. **Flat CSV list:** `Voucher_No, Transaction_Date, Voucher_Type,
   Particulars, Description, Debit_Amount, Credit_Amount, Narration`
   — প্রতি ভাউচারে জোড়া সারি (Dr লেজার, Cr Cash), Narration প্রতি
   সারিতে থাকলেও একবারই নেওয়া হয়। `Particulars` মানেই লেজারের নাম।
2. **"Voucher List" রিপোর্ট (.xls):** শিরোনাম + Receipt/Payment
   সেকশন, তারপর প্রতি ভাউচারে তারিখ + `RV#...`/`PV#...` হেডার সারি
   ও লেজার সারি (অঙ্ক Debit বা Credit কলামে), শেষে `Grand Total :`
   (Credit ঘর 0 থাকতে পারে — মোট লাইন থেকে হিসাব করা হয়)।
   এই export-এ Narration থাকে না।

Synthetic উদাহরণ: `payment-voucher-list-synthetic.csv`,
`receipt-voucher-list-synthetic.csv`।

## উদাহরণ চালিয়ে দেখুন

```bash
python -m jarvis validate examples/troyee/voucher/payment-vouchers.example.csv \
  --entry-type payment \
  --ledgers-file examples/troyee/voucher/ledgers.example.txt \
  --parties-file examples/troyee/voucher/parties.example.txt
python -m jarvis payment-plan examples/troyee/voucher/payment-vouchers.example.csv \
  --config examples/troyee/voucher/troyee-desktop-payment.config.json
python -m jarvis receipt-plan examples/troyee/voucher/receipt-vouchers.example.csv \
  --config examples/troyee/voucher/troyee-desktop-receipt.config.json
python -m jarvis validate examples/troyee/voucher/payment-voucher-list-synthetic.csv
```

নিজের ফাইলের কলামের নাম আলাদা হলে mapping ব্যবহার করুন:
`--mapping examples/troyee/voucher/mapping-payment.json`
(বাম দিকের নাম আপনার Excel-এর header অনুযায়ী বদলে নিন)।

## বাকি অনুমান (প্রথম টেস্টে নিশ্চিত করতে হবে)

- Payment-এর প্রক্রিয়া Receipt-এর symmetric কিনা (ভিডিও দেখা হয়নি)
- **২ লাইনের বেশি ভাউচার:** অতিরিক্ত লাইন কীভাবে খোলে জানা নেই
  (contra amount-এ Enter দিলে আরেক লাইন আসতে পারে) — এমন
  ভাউচারে plan সতর্কবার্তা দেবে ও লাইভ এন্ট্রি আটকে থাকবে
- Save-এ Yes/No পপআপ আসে কিনা, Print পপআপ আছে কিনা,
  Save-এর পর নতুন Add ডায়ালগ নিজে খোলে কিনা (ভিডিও Save-এর
  আগেই শেষ)

## লাইভ এন্ট্রির ধাপ

1. আপনার PC-তে calibration: `window_rect` (ভাউচার ডায়ালগের
   অবস্থান/আকার), Save ও Yes কোঅর্ডিনেট, যাচাই মোড `user_confirm`।
2. **১টি ভাউচার টেস্ট** — নতুন একটি Payment বা Receipt দিয়ে;
   party ও Cash/bank ledger-এর প্রভাব Troyee-তে যাচাই করুন,
   Save-পরবর্তী আচরণ লক্ষ্য করুন।
3. সব মিললে তবেই পুরো ফাইল।

## নিরাপত্তার নিয়ম

- **Ledger কখনো অনুমানে সিলেক্ট নয়** — exact নাম মিলিয়ে যাচাই
  না হলে JARVIS থেমে যাবে, কাছাকাছি নাম বেছে নেবে না।
- **Save-এর আগে মোট যাচাই** — footer Debit মোট = Credit মোট =
  সোর্স ভাউচারের মোট না মিললে Save হবে না।
- **ভাউচারের মাঝে pause** — প্রতিটি ভাউচারের পর আপনার নিশ্চিতকরণ
  ছাড়া পরেরটা শুরু হবে না (প্রথম দিকে)।
- Voucher List/Register export দিয়ে টেস্ট নয় — ডুপ্লিকেট হবে।
- লগইন/পাসওয়ার্ড/OTP সবসময় আপনি নিজে; আসল এন্ট্রিতে `--yes` লাগবে।
