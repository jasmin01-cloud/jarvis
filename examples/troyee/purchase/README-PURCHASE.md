# Troyee Desktop — Purchase এন্ট্রি গাইড

আপনার প্রথম live use case: **Troyee Enterprise Desktop-এ Purchase এন্ট্রি** —
Excel/PDF থেকে ক্রয়ের বিল (invoice) একে একে Troyee-তে তোলা। এই গাইডে
আছে এখনই যা করা যায়, আর live এন্ট্রি চালু করতে আপনার কাছ থেকে ঠিক কী কী
লাগবে।

> **গুরুত্বপূর্ণ:** JARVIS আপনার Troyee স্ক্রিনের layout, বাটন বা shortcut
> অনুমান করে না। Config-এর placeholder গুলো (`add_line_key`, `save_key`,
> `new_record_key`, কোঅর্ডিনেট ইত্যাদি) আপনার আসল স্ক্রিন দেখেই বসানো হবে।
> **পাসওয়ার্ড/OTP কখনো পাঠাবেন না** — লগইন সবসময় আপনি নিজে করবেন।

## ইনভয়েসের গঠন (JARVIS যেভাবে বোঝে)

একটি purchase invoice = **header** (একবার) + **item line** (যতগুলো আইটেম)।
Excel/CSV-তে প্রতিটি আইটেম এক সারি; একই বিলের সারিগুলো পরপর থাকবে,
header তথ্য প্রতিটি সারিতে বা শুধু প্রথম সারিতে থাকতে পারে।

- **Header:** Bill/Invoice No, Date, Supplier, Warehouse/Godown,
  Payment Type, Payment Ledger, Narration
- **Line:** Item, Unit, Quantity, Rate, Discount, VAT, Line Amount
- **Invoice-level:** Other Charges, Overall Discount, Invoice Total

উদাহরণ দেখুন `purchase-invoices.example.csv`-তে — ২টি ইনভয়েস, প্রথমটি
২ লাইনের (44500 + 5250 + অন্যান্য খরচ 250 = মোট 50000)।

## ধাপ ১ — যাচাই (validation), এখনই চলবে

```bash
python -m jarvis validate examples/troyee/purchase/purchase-invoices.example.csv \
  --entry-type purchase \
  --mapping examples/troyee/purchase/mapping-purchase.json \
  --suppliers-file examples/troyee/purchase/suppliers.example.txt \
  --items-file examples/troyee/purchase/items.example.txt

# ইচ্ছাকৃত ভুল উদাহরণ (total mismatch + duplicate invoice — FAIL হওয়ার কথা):
python -m jarvis validate examples/troyee/purchase/purchase-invoices-bad.example.csv \
  --entry-type purchase \
  --mapping examples/troyee/purchase/mapping-purchase.json
```

যা যা যাচাই হয়: quantity > 0, rate ≥ 0,
`line amount ≈ quantity × rate − discount + VAT`,
`invoice total ≈ লাইনগুলোর যোগফল + other charges − overall discount`
(সহনশীলতা `--tolerance 1.00` দিয়ে বদলানো যায়; Discount/VAT-এ `5%`-এর
মতো শতকরা হারও চলবে), একই supplier + bill no দুইবার এলে duplicate
সতর্কতা/ভুল, এক ইনভয়েসে পরস্পরবিরোধী তারিখ/supplier, ফাঁকা
supplier/item, আর master তালিকা দিলে অজানা supplier/item-এর সতর্কতা।
ভুল থাকলে এন্ট্রি শুরুই হবে না।

## ধাপ ২ — এন্ট্রি পরিকল্পনা দেখা (dry-run simulator)

আসল এন্ট্রির আগে JARVIS ঠিক কোন ক্রমে ক্লিক/টাইপ/কী চাপবে, তা পুরোটা
দেখে নিন — এতে কিছুই টাইপ হয় না:

```bash
python -m jarvis purchase-plan examples/troyee/purchase/purchase-invoices.example.csv \
  --mapping examples/troyee/purchase/mapping-purchase.json \
  --config examples/troyee/purchase/desktop-entry-purchase.json
```

Header একবার, তারপর প্রতিটি item line; দ্বিতীয় লাইন থেকে "নতুন লাইন"
ধাপ, শেষে save, screenshot যাচাই, পরের ইনভয়েস। যেসব ধাপে
`[PLACEHOLDER]` লেখা, সেগুলো আপনার স্ক্রিনশট থেকে config-এ বসাতে হবে।

## ধাপ ৩ — আপনার কাছ থেকে যা লাগবে (live config-এর জন্য)

### ১) Troyee Purchase এন্ট্রি স্ক্রিনের স্ক্রিনশট

- Troyee Desktop খুলে লগইন করে **Purchase এন্ট্রির স্ক্রিনটি** খুলুন,
  পুরো উইন্ডোসহ স্ক্রিনশট নিন যাতে **সব ফিল্ডের লেবেল পড়া যায়** —
  header ফিল্ড, item গ্রিডের কলাম, Save/New বাটন।
- সম্ভব হলে একটি নমুনা ইনভয়েস বসানো অবস্থায় নিন (টাকা/সাপ্লায়ারের নাম
  চাইলে blur করে দিতে পারেন — লেবেল আর বাটন দেখা গেলেই চলবে)।
- জানাবেন: নতুন item line কীভাবে খোলে (Tab চাপলেই? Enter? কোনো বাটন/
  shortcut?), Save কীভাবে হয় (বাটন/shortcut), save-এর পর নতুন ইনভয়েস
  কীভাবে খোলে, তারিখ কোন ফরম্যাটে নেয় (dd/mm/yyyy?)।
- **এটি পেলে যা চালু হবে:** header/line ফিল্ডের আসল Tab-ক্রম,
  add-line/save/new-invoice কী বা ক্লিক, তারিখের ফরম্যাট — অর্থাৎ
  placeholder-মুক্ত live config।

### ২) নমুনা Excel/PDF ফাইল

- যে ফাইল থেকে আসলে এন্ট্রি দিতে হবে তার একটি নমুনা — **কয়েকটি বিল
  (৫–১০ সারি) হলেই চলবে**। আসল কলামের নামগুলো থাকা জরুরি; টাকা/নাম
  চাইলে বদলে দিতে পারেন, কিন্তু গঠনটা আসল রাখুন।
- PDF হলে সেটাই পাঠান যেমনটা আপনি পান (text layer আছে নাকি scan,
  সেটা বোঝা যাবে)।
- **এটি পেলে যা চালু হবে:** আপনার কলাম → Troyee ফিল্ড mapping চূড়ান্ত,
  discount/VAT/total-এর হিসাব আপনার ফাইলের নিয়মে যাচাই, আর আপনার
  আসল ডেটা দিয়ে purchase-plan রিভিউ।

ঐচ্ছিক কিন্তু উপকারী: Troyee থেকে supplier ও item নামের তালিকা
(export/কপি) — তাহলে অজানা নাম আগেই ধরা পড়বে।

## ধাপ ৪ — Calibration (আপনার Windows PC-তে)

স্ক্রিনশট অনুযায়ী config বানানোর পর, Troyee উইন্ডো একই জায়গা/আকারে
রেখে ফিল্ডগুলোর অবস্থান রেকর্ড করুন:

```bash
pip install pyautogui
python -m jarvis calibrate --entry-type purchase \
  --header-fields invoice_no,date,supplier,warehouse,payment_type,payment_ledger,narration \
  --line-fields item,unit,quantity,rate,discount,vat,line_amount \
  --interactive --output my-troyee-purchase.json
# add-line / save / new-invoice কী জানা থাকলে যোগ করুন:
#   --add-line-key <key> --save-key <key> --new-record-key ctrl+n
```

## ধাপ ৫ — Live এন্ট্রি: আগে ১টি ইনভয়েস, তারপর বাকি

```bash
python -m jarvis enter my-purchase.xlsx --target desktop \
  --entry-type purchase \
  --config my-troyee-purchase.json \
  --mapping examples/troyee/purchase/mapping-purchase.json --yes
```

1. প্রথমে **মাত্র ১টি ইনভয়েস** দিয়ে চালান (ফাইলে ১টি বিল রেখে)।
2. এন্ট্রির পর Troyee-তে নিজে যাচাই করুন: ইনভয়েস সেভ হয়েছে কিনা,
   **stock বেড়েছে কিনা, supplier ledger-এ বকেয়া/পেমেন্ট ঠিকমতো
   বসেছে কিনা**, মোট টাকা মিলেছে কিনা। `entry_screenshots/`-এ
   আগে/পরের screenshot থাকবে।
3. সব ঠিক থাকলে পুরো ফাইল চালান। Checkpoint **ইনভয়েস অনুযায়ী** —
   মাঝপথে থামলে সফল ইনভয়েসগুলো আবার এন্ট্রি হবে না; কোনো ইনভয়েস
   আংশিক এন্ট্রি হয়ে গেলে রিপোর্টে সতর্কতা থাকবে, আবার চালানোর আগে
   Troyee-তে সেটি যাচাই করে নেবেন।
4. জরুরি অবস্থায় মাউস স্ক্রিনের **উপরের-বাম কোণে** নিলেই এন্ট্রি
   থেমে যাবে (pyautogui failsafe)।

রিপোর্ট (`jarvis-report.csv`) ইনভয়েস অনুযায়ী: success / failed /
skipped, বিল নম্বর, supplier, লাইন সংখ্যা ও মোট টাকাসহ।

## v0.3.0 — আসল স্ক্রিনশট + Purchase Register থেকে যা নিশ্চিত হলো

আপনার পাঠানো Troyee Enterprise 2.4-এর Purchase Invoice স্ক্রিনশট
(Add ও Edit মোড) এবং Purchase Register `.xls` export দেখে এখন জানা:

**স্ক্রিনের গঠন (নিশ্চিত):**
- Header: Invoice No (Troyee নিজে বানায়, `PI#......` — টাইপ করতে হয় না),
  Date (Add মোডে `DDMMYYYY` আকারে টাইপ; Edit মোডে `DD-MM-YYYY` দেখায়),
  Curr Bal, Party Name, Purchase Ledger, Due Date, Branch (আগে থেকে বসানো),
  Location (আগে থেকে `Main Location`), Buyer (`End of List`),
  Ref. Type (`End of List`), Ref. No. গ্রিড (Ref. No. / Date)।
- Item গ্রিড: Name of Item | Description | Qty (যেমন `100 pcs`) | Rate |
  per (pcs) | Total Amt | Disc. | Net Total | Batch | Bonus Qty
  (যেমন `0 pcs`)।
- Footer: Total Qty, Narration, Total Amount, Less, Add, Net Amount;
  বাটন Day Book / Config / Save / Close; উপরে ডানে Add/Edit মোড লেখা।

এই অনুযায়ী তৈরি config:
`examples/troyee/purchase/troyee-desktop-purchase.config.json` — ফিল্ডের
ক্রম স্ক্রিন অনুযায়ী, Invoice No auto (verify only), Date `DDMMYYYY`,
Due Date default = invoice date, Branch/Location verify-only,
Buyer/Ref. Type skip, Total Amt/Net Total/Total Amount/Net Amount
verify-only, Save বাটনে ক্লিক। কোঅর্ডিনেটগুলো স্ক্রিনশট থেকে অনুমান করা
**relative** মান (উইন্ডোর ভগ্নাংশ) — আপনার PC-তে calibration ছাড়া
live entry চলবে না (JARVIS নিজেই আটকে দেবে)।

**Purchase Register `.xls` (সতর্কতা):** এই ফাইলটি Troyee-তে **আগেই
এন্ট্রি করা** ক্রয়ের রিপোর্ট। JARVIS এখন এটি auto-detect করে
(`preview`/`validate`/`purchase-plan`-এ সতর্কতাসহ ইনভয়েস অনুযায়ী
পড়ে, Sub Total-এর শূন্য উপেক্ষা করে লাইন থেকে মোট হিসাব করে,
Grand Net Total-এর সঙ্গে মেলায়), কিন্তু `enter` **বন্ধ** রাখে —
আবার এন্ট্রি দিলে ডুপ্লিকেট স্টক/লেজার পোস্টিং হবে। শুধু অন্য
কোম্পানি/ডাটাবেসে তোলার উদ্দেশ্য থাকলে স্পষ্টভাবে
`--allow-register-reentry` দিতে হবে। নমুনা (সম্পূর্ণ কাল্পনিক তথ্য):
`purchase-register-synthetic.xls` / `.csv`।

```bash
python -m jarvis preview your-purchase-register.xls
python -m jarvis purchase-plan examples/troyee/purchase/purchase-register-synthetic.csv \
  --config examples/troyee/purchase/troyee-desktop-purchase.config.json
```

**Calibration (আপনার Windows PC-তে):**
1. Troyee খুলে লগইন করে Purchase Invoice (Add) স্ক্রিন খুলুন, উইন্ডো
   একই জায়গা/আকারে রাখুন।
2. Config-এ `window_rect: [x, y, width, height]` বসান (Purchase Invoice
   উইন্ডোর অবস্থান/আকার পিক্সেলে), অথবা `calibrate --interactive` দিয়ে
   প্রতিটি ফিল্ডের আসল কোঅর্ডিনেট রেকর্ড করুন।
3. `purchase-plan` চালিয়ে প্রতিটি ধাপ মিলিয়ে দেখুন; `[PLACEHOLDER]`
   ধাপ থাকলে live entry হবে না।

**এখনো খোলা প্রশ্ন (আপনার স্ক্রিনে দেখে জানাতে হবে):**
1. Party Name / Purchase Ledger / Name of Item বাছাই: পুরো নাম টাইপ করে
   Enter? তালিকা কোন কীতে খোলে? আংশিক নাম লিখলে খুঁজে দেয়?
2. নতুন item line কীভাবে খোলে — Bonus Qty-র পর Tab, Enter, নিচের
   অ্যারো, নাকি পরের সারিতে ক্লিক?
3. Save: Save বাটনে ক্লিকই যথেষ্ট, নাকি shortcut আছে? Save-এর পর
   কোনো confirmation dialog আসে?
4. Save-এর পর নতুন (Add) ইনভয়েস স্ক্রিন নিজে খোলে, নাকি কী/ক্লিক লাগে?
5. Qty/Bonus Qty ঘরে শুধু সংখ্যা টাইপ করলেই হয়, নাকি unit-সহ?
6. Branch/Location/Buyer/Ref. Type সবসময় default-ই থাকে?
7. Ref. No. গ্রিডে supplier-এর বিল নম্বর বসাতে হয়?

এগুলোর উত্তর পেলেই config-এর TODO placeholder পূরণ করে আগে
**১টি ইনভয়েস** টেস্ট এন্ট্রি, তারপর পুরো ফাইল চালানো যাবে।

## v0.3.1 — ভিডিও + আপনার উত্তর থেকে নিশ্চিত workflow

আপনার পাঠানো ভিডিও ও উত্তর অনুযায়ী এখন নিশ্চিত (আগের খোলা প্রশ্নগুলোর
উত্তর পাওয়া গেছে):

1. **Party Name / Name of Item:** দুটোই হয় — লিস্ট থেকে বাছা যায়, আবার
   **ঠিক নামটি যথাযথভাবে লিখে Enter** দিলেই সিলেক্ট হয়। JARVIS দ্বিতীয়
   পদ্ধতি ব্যবহার করে (`type_exact_enter`) এবং সিলেক্ট হওয়া নাম source-এর
   সঙ্গে **হুবহু মিলেছে কিনা যাচাই** করে; যাচাই করা না গেলে বা নাম আলাদা
   হলে ইনভয়েস থামিয়ে রিপোর্ট দেবে — কাছাকাছি নাম অনুমান করে বাছবে না।
2. **নতুন লাইন:** এক আইটেমের **শেষের কলামে Enter** করলেই পরের ধাপে
   যায়। এরপর **Add/Less পপআপ** (Ledger Name | +/- | Amount, Apply বাটন)
   আসতে পারে — ঠিক কোন মুহূর্তে আসে (লাইনের পর নাকি footer-এর আগে) তা
   অনিশ্চিত বলে JARVIS **প্রতিটি লাইনের শেষেই পপআপ আছে কিনা পরীক্ষা** করে।
   Add/Less তথ্য না থাকলে Apply দিয়ে নিশ্চিত করে; থাকলে
   `Add Ledger/Add Amount/Less Ledger/Less Amount` কলাম থেকে সারি বসিয়ে
   Apply করে। পপআপের পর ফোকাস Narration-এ যেতে পারে বলে পরের লাইনের
   জন্য JARVIS পরের খালি **Name of Item ঘরে ক্লিক** করে (আগে screenshot
   যাচাইসহ)।
3. **Save:** Save বাটনে ক্লিক করলে **Yes/No বাটন** আসে — JARVIS Yes
   চাপে। Save-এর পর নতুন Add স্ক্রিন নিজে খোলে কিনা এখনো অজানা, তাই
   default `auto_next_invoice=false`: প্রতিটি ইনভয়েসের পর JARVIS
   **থেমে আপনার নিশ্চিতকরণ** নেবে, তারপর পরের ইনভয়েস।
4. **ভিডিও থেকে বাকি নিয়ম:** Purchase Ledger Party বাছার পর নিজে
   `Purchase A/c` বসে (verify only), Due Date = invoice date (default),
   Branch/Location আগে থেকে বসানো, Buyer ও Ref. Type `End of List`-ই
   থাকে (Ref. Type-এর অন্য অপশন ব্যবহার হয় না), Date `DDMMYYYY` লিখতে
   হয়, Description ফাঁকা থাকে, Qty শুধু সংখ্যা (unit নিজে বসে), Rate
   নিজে বসে কিন্তু **overtyped** করা যায় (JARVIS select-all করে source
   rate বসায়), Disc. টাকার অঙ্কে লেখা হয়, Batch ফাঁকা, Bonus Qty
   default 0, Narration footer-এ লেখা হয়, footer Less/Add পপআপের
   ফলাফল (টাইপ করা হয় না, verify হয়)।
5. **নিরাপত্তা:** Save-এর আগে Troyee-র **Net Amount** source ইনভয়েসের
   মোটের সঙ্গে মেলানো হয়; না মিললে **Save বন্ধ** (abort) হবে।

Source ফাইলে Add/Less কলাম: `Add Ledger`, `Add Amount`, `Less Ledger`,
`Less Amount` (mapping-এ যোগ করা হয়েছে; উদাহরণ
`purchase-invoices.example.csv`)। এগুলো `Other Charges`/`Overall
Discount`-এর সঙ্গে দুটোই থাকলে মিলতে হবে, নাহলে validation error।

### Calibration চেকলিস্ট (আপনার Windows PC-তে, ১টি ইনভয়েস টেস্টের আগে)

1. Troyee খুলে লগইন করে Purchase Invoice (Add) স্ক্রিন খুলুন; উইন্ডো
   নির্দিষ্ট জায়গা/আকারে রাখুন।
2. Config-এ (`troyee-desktop-purchase.config.json` কপি করে নিজেরটা
   বানান) `window_rect: [x, y, width, height]` বসান — সব relative
   কোঅর্ডিনেট অনুমান, এটাই আসল অবস্থানে রূপান্তর করে।
3. প্রথম টেস্টে নিরাপদ সেটিং: `exact_match_verification`,
   `add_less_popup.detection`, `net_amount_verification` — তিনটিতেই
   `"user_confirm"` বসান (JARVIS থেমে জিজ্ঞেস করবে, আপনি চোখে দেখে
   y/n দেবেন)।
4. Add/Less পপআপ ও Yes বাটনের কোঅর্ডিনেট আসল পপআপ দেখে মিলিয়ে নিন
   (`apply_relative_xy`, `ledger/sign/amount_relative_xy`,
   `yes_relative_xy`)।
5. `purchase-plan` চালিয়ে পুরো ধাপের তালিকা মিলিয়ে দেখুন —
   `[PLACEHOLDER]` থাকলে live entry চলবে না।
6. **মাত্র ১টি ইনভয়েস** (সম্ভব হলে ১ লাইনের, Add/Less ছাড়া) দিয়ে
   live টেস্ট: Save → Yes-এর পর Troyee-তে যাচাই করুন ইনভয়েস সেভ
   হয়েছে কিনা, stock বেড়েছে কিনা, Party ledger ঠিক বসেছে কিনা,
   Net Amount মিলেছে কিনা, আর **Save-এর পর স্ক্রিনটা কী অবস্থায় থাকে**
   (নতুন Add স্ক্রিন নিজে আসে কিনা — জানালে `auto_next_invoice`
   চালু করা যাবে)।
7. তারপর Add/Less-সহ ১টি, বহু-লাইনের ১টি টেস্ট করে পুরো ফাইল চালান।
