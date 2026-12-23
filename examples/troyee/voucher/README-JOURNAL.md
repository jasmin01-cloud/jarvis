# Troyee Journal Voucher এন্ট্রি — JARVIS গাইড (v1.0.0)

> ✅ **সৎ অবস্থা:** Journal Voucher-এর **Add/Edit স্ক্রিনশট ও
> এন্ট্রির ভিডিও দেখা হয়েছে** — Payment/Receipt-এর মতোই ডায়ালগ,
> ২-লাইনের keyboard flow ভিডিওতে নিশ্চিত (Receipt-এর মতোই, শুধু
> Dr লাইন আগে), config সেই অনুযায়ী পূরণ করা (relative
> কোঅর্ডিনেট আনুমানিক)। ভিডিও Save-এর আগেই শেষ (Close পর্যন্ত)
> বলে Save-পরবর্তী আচরণ এখনো অনুমান; বাড়তি লাইনে Dr/Cr বাছাই ও
> অতিরিক্ত লাইন খোলা অজানা বলে **২ লাইনের বেশি ভাউচারে লাইভ
> এন্ট্রি আটকানো**। Calibration ও **১টি ভাউচার টেস্টের** আগে
> লাইভ এন্ট্রি চালালে JARVIS নিজেই আটকে দেবে।

## যা তৈরি আছে

Journal একই voucher মডিউলের (`jarvis/voucher.py`) তৃতীয় ধরন
(`journal`) — Payment/Receipt-এর grouping, যাচাই, plan, checkpoint
সবই পুনঃব্যবহার হয়। পার্থক্য: Journal-এ cash/bank contra বা payment
mode নেই; **প্রতিটি লাইনেই** ledger + Debit/Credit দিতে হয়।
যাচাইয়ের সময় লাইন সোর্সের ক্রমেই থাকে, কিন্তু entry plan স্ক্রিনের
ক্রমে সাজায়: **Dr লাইন আগে, তারপর Cr লাইন** (সোর্সে interleaved
থাকলে plan-এ note দিয়ে জানিয়ে দেয়)।

- **দুই স্টাইলের সোর্স ফাইল** (Excel/CSV/PDF), একই Voucher No-এর
  সারিগুলো এক ভাউচার:
  1. **Explicit:** `Ledger + Debit/Credit` কলাম
     (`journal-vouchers.example.csv`)।
  2. **Amount + Dr/Cr:** `Ledger + Amount + Dr/Cr` কলাম
     (`Dr`/`Debit`/`Cr`/`Credit` চলবে;
     `journal-vouchers-multiline.example.csv`)।
- **যাচাই (বাংলা বার্তাসহ):** তারিখ আবশ্যক/সঠিক, amount > 0, এক
  লাইনে Debit **অথবা** Credit, **অন্তত একটি Dr ও একটি Cr লাইন**,
  প্রতি ভাউচারে **মোট Dr = মোট Cr**, ডুপ্লিকেট JV নম্বর, একই
  ভাউচারে পরস্পরবিরোধী header মান, ফাঁকা ledger, অজানা ledger
  সতর্কতা (`--ledgers-file`)। আরও দুটি সতর্কতা (আটকায় না):
  একই ledger Debit ও Credit দুই দিকেই থাকলে, আর Journal-এ
  cash/bank ledger থাকলে (নগদ/ব্যাংক লেনদেন সাধারণত
  Payment/Receipt ভাউচারে হয়)।
- **Entry plan (dry-run):** `journal-plan` /
  `voucher-plan --type journal` — নিচের ভিডিও-নিশ্চিত keyboard
  ক্রমে। Dr লাইনের amount টাইপ হয়; ২-লাইন ভাউচারে Cr contra
  amount Troyee নিজে বসায় (ভিডিওতে দেখা) বলে JARVIS শুধু
  **মিলিয়ে দেখে, আবার টাইপ করে না** (না মিললে থামবে)। Calibration বাকি জায়গায়
  `[PLACEHOLDER]`। **২ লাইনের বেশি ভাউচারে** plan সতর্কবার্তা
  দেয় ও লাইভ এন্ট্রি আটকে থাকে (অতিরিক্ত লাইন কীভাবে খোলে
  জানা নেই)।
- **Checkpoint/report ভাউচার অনুযায়ী** — মাঝপথে থামলে সফল ভাউচার
  আবার এন্ট্রি হবে না।
- **Voucher List export parser:** "Voucher List" রিপোর্টে `Journal`
  সেকশন থাকলে JARVIS চিনে পড়বে। **"Voucher List With
  Narration"** variant-ও চলে: header ৫ কলাম
  (`Transaction Date | Vch. Number | Particulars | Debit | Credit`)
  হলেও ডেটা ৩ কলামে সরে থাকে (তারিখ | `JV#...`; ledger |
  debit | credit), প্রতি ভাউচারের লাইনের পর `Narration :` লাইনে
  narration থাকে (ফাঁকাও থাকতে পারে), শেষে Grand Total-এ Debit ও
  Credit দুটোই থাকে। কিন্তু এগুলো **আগেই এন্ট্রি করা ভাউচার**
  বলে এন্ট্রি আটকে দেবে (`--allow-register-reentry` ছাড়া চলবে
  না)। Flat CSV list-এ `Voucher_Type = Journal` হলেও একই guard।
  Synthetic উদাহরণ: `journal-voucher-list-synthetic.csv`,
  `journal-voucher-list-narration-synthetic.csv`।

## স্ক্রিন ও প্রক্রিয়া (স্ক্রিনশট + ভিডিওতে নিশ্চিত)

Payment/Receipt-এর মতোই ডায়ালগ, শিরোনাম **Journal**: Voucher No
`JV#......` অটো, Date (স্ক্রিনে `DD-MM-YYYY`, টাইপ `DDMMYYYY`),
Branch আগে থেকে দেওয়া, গ্রিড `Particulars | Debit | Credit`।
Add মোডে প্রথম লাইন **preset "Dr"**, নিচে `Curr Bal:`; Edit-এ Dr
ledger (Debit amount) তারপর Cr ledger (Credit amount), প্রতিটির
নিচে Curr Bal। Footer-এ Narration ও সমান Debit/Credit মোট,
Day Book / Save / Close বাটন।

নিশ্চিত প্রক্রিয়া (Journal ভিডিও থেকে; Receipt-এর মতোই, Dr আগে):

1. **Accounts → Transactions → Journal** — Add ডায়ালগ খোলে,
   Voucher No অটো, Date আজকের তারিখ, Branch আগে থেকে দেওয়া।
2. Date select-all করে `DDMMYYYY` টাইপ, **Enter** — প্রথম Dr
   লাইনের ledger dropdown খোলে (সব ledger বর্ণানুক্রমে)।
3. নাম টাইপ করলে লিস্ট সেই জায়গায় লাফ দেয়, arrow key দিয়ে
   নড়াচড়া, **Enter**-এ exact ledger সিলেক্ট; নিচে Curr Bal
   দেখায়, focus Debit amount ঘরে যায়। কাছাকাছি নাম কখনো গ্রহণ
   নয় — exact মিল যাচাই না হলে JARVIS থামবে।
4. Dr amount টাইপ, **Enter** — Cr লাইন আসে **amount নিজে থেকে
   সমান বসে** Credit-এ, footer মোটও বসে, ledger লিস্ট খোলে।
   JARVIS contra amount আবার টাইপ করবে না, শুধু যাচাই; না মিললে
   থামবে।
5. Cr ledger সিলেক্ট, Enter, amount ঘর সিলেক্ট থাকে; আবার
   **Enter** — Narration ঘরে যায়, Narration টাইপ।
6. Footer-এ Debit মোট = Credit মোট; যাচাই করে Save → Yes
   (অনুমান) → পরের ভাউচারের আগে pause।

**অজানা বিষয়গুলো** (config-এর `_assumptions_to_verify`-তে আছে):

- বাড়তি লাইনে **Dr/Cr কীভাবে বাছা হয়** — preset চিহ্নের ক্রম?
  Debit/Credit কলামে focus? আলাদা toggle key?
- ২ লাইনের বেশি হলে অতিরিক্ত লাইন কীভাবে খোলে।
- Save-এ Yes/No পপআপ, Print পপআপ, Save-পরবর্তী স্ক্রিন
  (ভিডিও Close পর্যন্ত, Save দেখা যায়নি)।

## উদাহরণ চালিয়ে দেখুন

```bash
python -m jarvis validate examples/troyee/voucher/journal-vouchers.example.csv \
  --entry-type journal \
  --ledgers-file examples/troyee/voucher/ledgers.example.txt
python -m jarvis journal-plan examples/troyee/voucher/journal-vouchers.example.csv \
  --config examples/troyee/voucher/troyee-desktop-journal.config.json
python -m jarvis journal-plan examples/troyee/voucher/journal-vouchers-multiline.example.csv
# ইচ্ছাকৃত ভুল উদাহরণ (FAIL হওয়ার কথা):
python -m jarvis validate examples/troyee/voucher/journal-vouchers-bad.example.csv \
  --entry-type journal
```

নিজের ফাইলের কলামের নাম আলাদা হলে mapping ব্যবহার করুন:
`--mapping examples/troyee/voucher/mapping-journal.json`
(বাম দিকের নাম আপনার Excel-এর header অনুযায়ী বদলে নিন)।

## লাইভ এন্ট্রির আগে যা বাকি

1. **বাড়তি লাইনের তথ্য:** ২ লাইনের বেশি Journal ভাউচারের ছোট
   ভিডিও বা তত্ত্বাবধানে টেস্ট — বাড়তি লাইনে Dr/Cr কীভাবে
   বাছেন, অতিরিক্ত লাইন কীভাবে খোলে দেখা গেলেই >২ লাইনের
   বাধা উঠবে। (Add/Edit স্ক্রিনশট, ২-লাইন এন্ট্রির ভিডিও ও
   "Voucher List With Narration" export ইতিমধ্যে পাওয়া গেছে,
   config ও parser সেই অনুযায়ী সাজানো।)
2. আপনার PC-তে **calibration** (`window_rect`, Save/Yes
   কোঅর্ডিনেট, যাচাই মোড প্রথমে `user_confirm`)।
3. **১টি ভাউচার টেস্ট** (ledger-গুলোর প্রভাব Troyee-তে যাচাই) →
   সব মিললে পুরো ফাইল।

## নিরাপত্তার নিয়ম

- **Ledger কখনো অনুমানে সিলেক্ট নয়** — exact নাম মিলিয়ে যাচাই
  না হলে JARVIS থেমে যাবে, কাছাকাছি নাম বেছে নেবে না।
- **Save-এর আগে মোট যাচাই** — footer Debit মোট = Credit মোট =
  সোর্স ভাউচারের মোট না মিললে Save হবে না।
- **ভাউচারের মাঝে pause** — প্রতিটি ভাউচারের পর আপনার নিশ্চিতকরণ
  ছাড়া পরেরটা শুরু হবে না (প্রথম দিকে)।
- Voucher List/Register export দিয়ে টেস্ট নয় — ডুপ্লিকেট হবে।
- লগইন/পাসওয়ার্ড/OTP সবসময় আপনি নিজে; আসল এন্ট্রিতে `--yes` লাগবে।
