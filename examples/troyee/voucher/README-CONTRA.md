# Troyee Contra Voucher এন্ট্রি — JARVIS গাইড (v1.0.0)

> ✅ **স্ক্রিন নিশ্চিত (v1.0.0):** Contra-র **Add ও ভরা
> স্ক্রিনশট** পাওয়া গেছে। ডায়ালগের শিরোনাম **Contra**, Voucher
> No **`CV#......`** অটো, Date (`DDMMYYYY` টাইপ, `DD-MM-YYYY`
> দেখায়), Branch আগে থেকে দেওয়া, গ্রিড
> `Particulars | Debit | Credit`। **প্রথম লাইন preset `Cr`**
> (From ledger — যেখান থেকে টাকা যাচ্ছে, Credit অঙ্ক, নিচে
> Curr Bal), **দ্বিতীয় লাইন `Dr`** (To ledger — যেখানে টাকা
> যাচ্ছে, Debit অঙ্ক)। Footer-এ Narration ও সমান Debit/Credit
> মোট, Day Book / Save / Close। অর্থাৎ entry-র ক্রম **Cr আগে,
> তারপর Dr** — Receipt-এর মতোই।
>
> ⚠️ **এখনো অনুমান:** keyboard প্রক্রিয়াটা Receipt/Journal
> ভিডিওর মতোই ধরা (Contra-র ভিডিও এখনো নেই), Save-এর পর
> Yes/No/Print আচরণ অজানা, আর **২ লাইনের বেশি ভাউচারে** লাইভ
> এন্ট্রি আটকানো (বাড়তি লাইন কীভাবে খোলে জানা নেই)।
> Calibration + **১টি ভাউচার টেস্টের** আগে লাইভ এন্ট্রি চালালে
> JARVIS নিজেই আটকে দেবে।

## Contra মানে কী

Contra ভাউচার শুধু **Cash ও Bank লেজারের মধ্যে টাকা সরানো**র
জন্য — party/expense/income লেজার এখানে চলবে না। স্ক্রিনে
From লাইন (Cr) আগে আসে বলে plan-ও সেই ক্রমেই সাজায়:

| ধরন | প্রথম লাইন (Cr, From) | দ্বিতীয় লাইন (Dr, To) |
|---|---|---|
| **Deposit** (নগদ ব্যাংকে জমা) | Cash | Bank |
| **Withdrawal** (ব্যাংক থেকে নগদ তোলা) | Bank | Cash |
| **Bank-to-bank** (এক ব্যাংক থেকে অন্য ব্যাংকে) | Bank1 | Bank2 |

## যা তৈরি আছে

Contra একই voucher মডিউলের (`jarvis/voucher.py`) চতুর্থ ধরন
(`contra`) — Payment/Receipt/Journal-এর grouping, যাচাই, plan,
checkpoint সবই পুনঃব্যবহার হয়। যাচাইয়ের সময় লাইন সোর্সের
ক্রমেই থাকে, entry plan স্ক্রিনের ক্রমে সাজায়: **Cr (From)
লাইন আগে, তারপর Dr (To) লাইন** (সাজানো হলে plan-এ note
থাকবে)।

- **তিন স্টাইলের সোর্স ফাইল** (Excel/CSV/PDF), একই Voucher No-এর
  সারিগুলো এক ভাউচার:
  1. **Simple From/To:** `From Ledger + To Ledger + Amount` —
     হিসাবের দিক **Dr To, Cr From**, কিন্তু স্ক্রিনে From (Cr)
     লাইনটাই আগে এন্ট্রি হয়
     (`contra-vouchers.example.csv`)।
  2. **Transfer Type hint:** `Amount + Transfer Type`
     (`Deposit`/`Withdrawal`/`Bank Transfer`) + bank ledger —
     অন্য দিক **Cash** ধরে নেওয়া হয় (সতর্কবার্তাসহ; bank-to-bank
     হলে From ও To দুটো bank ledger-ই দিতে হবে)।
  3. **Explicit:** `Ledger + Debit/Credit` কলাম, অথবা
     `Ledger + Amount + Dr/Cr` চিহ্ন
     (`contra-vouchers-explicit.example.csv`)।
- **যাচাই (বাংলা বার্তাসহ):** তারিখ আবশ্যক/সঠিক, amount > 0,
  এক লাইনে Debit **অথবা** Credit, **অন্তত একটি Dr ও একটি Cr
  লাইন**, প্রতি ভাউচারে **মোট Dr = মোট Cr**, ডুপ্লিকেট ভাউচার
  নম্বর, পরস্পরবিরোধী header মান, ফাঁকা ledger, অজানা ledger
  সতর্কতা (`--ledgers-file`)।
- **শুধু cash/bank লেজার:** প্রতিটি লেজার cash/bank ধরনের হতে
  হবে।
  - `--ledger-types-file` দিয়ে লেজারের ধরন জানালে
    (`ledger-types.example.txt`-এর মতো `Cash = cash`,
    `Bank - Sample = bank`, `Office Rent = expense`) অন্য ধরনের
    লেজার Contra-তে এলে **error** — এন্ট্রি আটকে যাবে।
  - ধরন জানা না থাকলে নাম দেখে অনুমান (নামে Cash/Bank/Mobile
    বা শেষে Account): নিশ্চিত হতে না পারলে শুধু **সতর্কবার্তা**,
    আটকাবে না। নিশ্চিত হতে ledger-types ফাইল দিন (নিচে
    "পরে তথ্য যোগ করা" দেখুন)।
  - **একই লেজার Debit ও Credit দুই দিকেই থাকলে error** (একই
    অ্যাকাউন্ট থেকে একই অ্যাকাউন্টে Contra হয় না; Journal-এ
    এটি শুধু সতর্কবার্তা)।
- **Cheque/bank তথ্য Narration-এ:** স্ক্রিনে আলাদা ফিল্ড নেই
  (স্ক্রিনশটে দেখা গেছে) বলে transfer type, cheque নম্বর/তারিখ,
  bank-এর নাম সোর্সে থাকলে Narration-এর শেষে যোগ হয়
  (`append_metadata_to_narration` বন্ধ করা যায়)। Cheque mode
  হলে cheque নম্বর আবশ্যক।
- **Entry plan (dry-run):** `contra-plan` /
  `voucher-plan --type contra` — নিচের অনুমান করা keyboard
  ক্রমে। ২-লাইন ভাউচারে Cr (From) অঙ্ক টাইপ হয়, Dr (To)
  contra অঙ্ক Troyee নিজে বসায় ধরে JARVIS শুধু **মিলিয়ে
  দেখে, আবার টাইপ করে না** (না মিললে থামবে)। Calibration
  বাকি জায়গায় `[PLACEHOLDER]`।
- **Checkpoint/report ভাউচার অনুযায়ী** — মাঝপথে থামলে সফল
  ভাউচার আবার এন্ট্রি হবে না।
- **Voucher List export parser:** "Voucher List" রিপোর্টে
  `Contra` সেকশন থাকলে JARVIS চিনে পড়বে (সেকশনের লেআউট
  Receipt/Journal-এর মতোই **ধরে নেওয়া** — আসল Contra export
  এখনো দেখা হয়নি)। Flat CSV list-এ `Voucher_Type = Contra`
  হলেও চলবে। কিন্তু এগুলো **আগেই এন্ট্রি করা ভাউচার** বলে
  এন্ট্রি আটকে দেবে (`--allow-register-reentry` ছাড়া চলবে না)।
  Synthetic উদাহরণ: `contra-voucher-list-synthetic.csv`।

## নিশ্চিত স্ক্রিন, অনুমান করা প্রক্রিয়া

স্ক্রিন উপরে নিশ্চিত। প্রক্রিয়াটা Receipt/Journal ভিডিওর মতোই
**ধরে নেওয়া** (Contra ভিডিও এলে নিশ্চিত হবে):

1. **Accounts → Transactions → Contra** — Add ডায়ালগ খোলে,
   Voucher No `CV#......` অটো, Date আজকের, Branch দেওয়া।
2. Date select-all করে `DDMMYYYY` টাইপ, **Enter** — প্রথম
   (Cr/From) লাইনের ledger dropdown খোলে।
3. নাম টাইপ করলে লিস্ট সেই জায়গায় লাফ দেয়, arrow key, **Enter**-এ
   exact cash/bank ledger সিলেক্ট; Curr Bal দেখায়, focus Credit
   amount ঘরে। কাছাকাছি নাম কখনো গ্রহণ নয়।
4. Cr amount টাইপ, **Enter** — Dr (To) লাইন আসে amount নিজে
   থেকে সমান বসে; JARVIS যাচাই করবে, আবার টাইপ নয়।
5. Dr ledger সিলেক্ট, Enter, আবার **Enter** — Narration।
6. Footer মোট যাচাই করে Save → Yes (অনুমান) → পরের ভাউচারের
   আগে pause।

**অজানা বিষয়গুলো** (config-এর `_assumptions_to_verify`-তে আছে):
keyboard flow-টা সত্যিই এমন কিনা, বাড়তি লাইনে Dr/Cr বাছাই ও
অতিরিক্ত লাইন খোলা, Save-এ Yes/No/Print পপআপ ও Save-পরবর্তী
স্ক্রিন।

## পরে তথ্য যোগ করা (ভবিষ্যতের জন্য তৈরি)

এখন আর তথ্য না থাকলেও কাঠামো এমনভাবে তৈরি যে পরে সহজে যোগ
করা যাবে — কোড বদলাতে হবে না:

1. **Bank ledger-এর নাম** পেলে:
   - `bank-ledgers.example.txt`-তে এক লাইনে একটি করে হুবহু
     নাম যোগ করুন (ফাইলের মাথায় নির্দেশনা আছে), **এবং**
   - ledger-types ফাইলে `<হুবহু নাম> = bank` লাইন যোগ করুন
     (`--ledger-types-file`) — তখন cash/bank ছাড়া অন্য ledger
     Contra-তে এলে error দিয়ে আটকাবে, এবং
   - চাইলে config-এর `bank_ledgers_to_add` তালিকাতেও নামগুলো
     বসিয়ে রাখুন (`troyee-desktop-contra.config.json`)।
   Cash-এর নাম ইতিমধ্যে জানা: `Cash`।
2. **Narration-এর ধরন** বদলাতে চাইলে config-এর
   `narration_patterns` (deposit / withdrawal / bank_transfer)
   নিজের লেখার ধরন অনুযায়ী সাজান। সোর্স ফাইলে Narration
   দেওয়া থাকলে সেটাই ব্যবহৃত হবে।
3. **Contra Voucher List/Register export** পেলে পাঠান — parser
   লেআউট নিশ্চিত করা যাবে। তবে সেটা দিয়ে টেস্ট নয়, ডুপ্লিকেট
   হবে (re-entry guard আটকাবে)।
4. **এন্ট্রির ভিডিও** (শুরু থেকে Save পর্যন্ত) পেলে keyboard
   flow, বাড়তি লাইন আর Save/Print আচরণ নিশ্চিত করে অনুমানের
   চিহ্নগুলো তুলে দেওয়া যাবে।

config-এর `_add_later` তালিকাতেও এই চারটি বিষয় লেখা আছে।

## উদাহরণ চালিয়ে দেখুন

```bash
python -m jarvis validate examples/troyee/voucher/contra-vouchers.example.csv \
  --entry-type contra \
  --ledger-types-file examples/troyee/voucher/ledger-types.example.txt
python -m jarvis contra-plan examples/troyee/voucher/contra-vouchers.example.csv \
  --config examples/troyee/voucher/troyee-desktop-contra.config.json \
  --ledger-types-file examples/troyee/voucher/ledger-types.example.txt
python -m jarvis contra-plan examples/troyee/voucher/contra-vouchers-explicit.example.csv
# ইচ্ছাকৃত ভুল উদাহরণ (FAIL হওয়ার কথা):
python -m jarvis validate examples/troyee/voucher/contra-vouchers-bad.example.csv \
  --entry-type contra \
  --ledger-types-file examples/troyee/voucher/ledger-types.example.txt
```

নিজের ফাইলের কলামের নাম আলাদা হলে mapping ব্যবহার করুন:
`--mapping examples/troyee/voucher/mapping-contra.json`
(বাম দিকের নাম আপনার Excel-এর header অনুযায়ী বদলে নিন)।

## লাইভ এন্ট্রির আগে যা লাগবে

1. আপনার PC-তে **calibration** (`window_rect`, Save/Yes
   কোঅর্ডিনেট, যাচাই মোড প্রথমে `user_confirm`)।
2. **১টি ভাউচার টেস্ট** — Cash ও Bank দুই লেজারের প্রভাব
   Troyee-তে যাচাই, Save-পরবর্তী Yes/No/Print আচরণ লক্ষ্য করা
   → সব মিললে পুরো ফাইল।
3. পরে পেলে: bank ledger-এর নাম, Contra export, এন্ট্রির
   ভিডিও (উপরে "পরে তথ্য যোগ করা")। ২ লাইনের বেশি ভাউচারের
   জন্য বাড়তি লাইনের তথ্য লাগবেই।

## নিরাপত্তার নিয়ম

- **Ledger কখনো অনুমানে সিলেক্ট নয়** — exact নাম মিলিয়ে যাচাই
  না হলে JARVIS থেমে যাবে, কাছাকাছি নাম বেছে নেবে না।
- **Save-এর আগে মোট যাচাই** — footer Debit মোট = Credit মোট =
  সোর্স ভাউচারের মোট না মিললে Save হবে না।
- **ভাউচারের মাঝে pause** — প্রতিটি ভাউচারের পর আপনার
  নিশ্চিতকরণ ছাড়া পরেরটা শুরু হবে না (প্রথম দিকে)।
- Voucher List/Register export দিয়ে টেস্ট নয় — ডুপ্লিকেট হবে।
- লগইন/পাসওয়ার্ড/OTP সবসময় আপনি নিজে; আসল এন্ট্রিতে `--yes`
  লাগবে।
