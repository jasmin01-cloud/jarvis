# Troyee Sales এন্ট্রি — JARVIS গাইড (v0.4.1)

> **অবস্থা:** Troyee Enterprise 2.4-এর **Sales Invoice স্ক্রিন দেখা হয়েছে**
> (Add + Edit স্ক্রিনশট), একটি Sales এন্ট্রির **ভিডিও** দেখা হয়েছে
> (Narration পর্যন্ত), আর আসল **Sales Register (VATসহ) export** দিয়ে
> parser-এর হিসাব মেলানো হয়েছে। তাই config এখন আসল স্ক্রিন অনুযায়ী।
> বাকি শুধু আপনার PC-তে **calibration** আর **১টি ইনভয়েস টেস্ট** —
> বিশেষ করে Save-এর পরের আচরণ (Yes/No, Print ডায়ালগ), কারণ ভিডিও
> Save-এর আগেই শেষ হয়েছে। Calibration-এর আগে live entry কোড নিজেই
> আটকে দেবে।

## নিশ্চিত Sales স্ক্রিন ও workflow (স্ক্রিনশট + ভিডিও থেকে)

- **Header:** Invoice No (`SI#......`, Troyee নিজে তৈরি করে — টাইপ নয়),
  Date DDMMYYYY টাইপ (দেখায় DD-MM-YYYY), Curr Bal, **Party Name**
  (dropdown: প্রথম অক্ষর লিখলে list jump/filter হয়, arrow key দিয়ে
  নড়া যায়, **Enter-এ সঠিক পার্টি সিলেক্ট**), **Billing/Shipping
  Address নিজে থেকে পার্টির নাম বসে**, **Sales Ledger** dropdown
  (Sales A/c সিলেক্ট; Sales Return Account-ও আছে), Due Date নিজে থেকে
  ইনভয়েসের তারিখ (“0 Day”), Branch/Location আগে থেকে বসানো,
  **Sales Rep.** dropdown “End of List”, Customer PO#/PO Date/
  Payment Terms (“End of List”)/Ship Via/Price Level বাদ (সোর্সে
  থাকলে তবেই বসবে), **Ref. Type** dropdown “End of List”
  (Sales Order/Delivery Order/Sales Challan ব্যবহার হয় না),
  Ref. No. গ্রিড ফাঁকা।
- **আইটেম গ্রিড:** Name of Item (আংশিক নাম লিখলে list filter হয় —
  Item Name + স্টক Qty দেখায়; arrow + Enter-এ **সঠিক আইটেম**),
  **Description ফাঁকা থাকে** (Add flow-তে), Qty শুধু সংখ্যা (pcs নিজে
  বসে), **Rate(BDT) 0 থেকে শুরু — নিজে বসে না, সোর্স থেকে টাইপ
  করতেই হবে** (তাই validation-এ rate 0 হলে সতর্কতা), per, Amt.(BDT)
  নিজে হিসাব, **Disc. অঙ্কে টাইপ**, **VAT 0** (0 হলে বাদ/যাচাই,
  অঙ্ক থাকলে টাইপ), Net.(BDT) নিজে হিসাব, Batch ফাঁকা,
  Bonus Qty 0 pcs।
- **লাইন শেষে:** শেষ কলামে Enter দিলে **নতুন ফাঁকা লাইন** আসে,
  Name ঘরে focus থাকে, **মাঝের লাইনে কোনো পপআপ আসে না**। শেষ
  লাইনের পর ফাঁকা Name ঘরে **Enter দিলে Add/Less পপআপ** আসে
  (Ledger Name | +/− | Amount, Apply; Add/Less না থাকলে খালি
  Apply)। Apply-এর পর focus **Narration**-এ যায়।
- **Footer:** Total Qty, Narration, Total Amount(BDT), Less(BDT),
  Add(BDT), Net Amount(BDT); Day Book/Config/Save/Close বাটন।
- **Save-এর পর:** ভিডিওতে দেখা যায়নি — Save → Yes/No এবং Print
  ডায়ালগ এখনো **অনুমান/TODO**, প্রথম টেস্টে নিশ্চিত করতে হবে।

## Sales Register export-এর হিসাব (আসল ফাইল দিয়ে মেলানো)

Sales Register কলাম: `Date | Ref. No | Particulars | Qty/Unit |
Bonus Qty | Rate | Per | Other Add. Accounts | VAT Amount |
Total Amount`। যাচাই করা হিসাব:

```
line Total = quantity × rate − Other Add. Accounts + VAT Amount
```

অর্থাৎ **“Other Add. Accounts” আসলে প্রতি লাইনের বাদ (deduction)** —
JARVIS এটাকে Disc./discount হিসেবে ধরে, যোগ হিসেবে নয়। VAT ঘর
ফাঁকা/0 থাকতে পারে। “Sub Total” সারিতে 0 থাকে বলে মোট হিসাব লাইন
থেকে আবার গুনে Grand Net Total-এর সঙ্গে মেলানো হয়।

> **সুরক্ষা:** রেজিস্টার মানে **আগেই এন্ট্রি করা বিক্রি** — তাই
> `--allow-register-reentry` ছাড়া `enter` বন্ধ থাকবে, যাতে ডুপ্লিকেট
> স্টক/লেজার পোস্টিং না হয়। নতুন এন্ট্রির জন্য সোর্স Excel/PDF ব্যবহার
> করুন, রেজিস্টার export নয়।

## যা তৈরি ও টেস্ট করা

- **Sales invoice যাচাই** (`validate --entry-type sales`): grouping
  (invoice no + customer), প্রতি লাইনে
  `quantity × rate − discount + VAT = line amount`,
  `invoice total = লাইনগুলোর যোগফল + Add − Less`, ডুপ্লিকেট,
  পরস্পরবিরোধী header, ফাঁকা customer/item, **rate 0 সতর্কতা**,
  অজানা customer/item/ledger সতর্কতা
  (`--customers-file/--items-file/--ledgers-file`), ঐচ্ছিক স্টক
  যাচাই (`--stock-file`, শুধু সতর্কতা)।
- **Sales Register parser:** উপরের VAT-সহ ফরম্যাট auto-detect করে,
  Other Add.-কে discount ধরে, মোট মিলিয়ে দেখায়, re-entry guardসহ।
- **এন্ট্রি প্ল্যান (dry-run):** `sales-plan`-এ আসল স্ক্রিন অনুযায়ী
  ধাপে-ধাপে পরিকল্পনা — exact নাম যাচাই (না মিললে থামবে), ফাঁকা
  লাইনে Enter → Add/Less পপআপ check, Narration, Net Amount যাচাই
  (না মিললে Save বন্ধ), Save → Yes (অনুমান), পরের ইনভয়েসের আগে
  pause। কিছুই টাইপ হয় না; calibration বাকি ধাপগুলো
  `[PLACEHOLDER]` চিহ্নিত থাকে।
- নমুনা ফাইল: `sales-invoices.example.csv`, `sales-template.xlsx`,
  `sales-invoices-bad.example.csv`, `mapping-sales.json`,
  customer/item/stock/ledger তালিকা, synthetic
  `sales-register-synthetic.csv` (VAT + deductionসহ)।

## কমান্ড

```
python -m jarvis validate examples/troyee/sales/sales-invoices.example.csv --entry-type sales
python -m jarvis sales-plan examples/troyee/sales/sales-invoices.example.csv --config examples/troyee/sales/troyee-desktop-sales.config.json
python -m jarvis enter আপনার-ফাইল.xlsx --entry-type sales --plan-only --config examples/troyee/sales/troyee-desktop-sales.config.json
```

## Calibration + প্রথম টেস্ট (আপনার PC-তে)

1. Troyee Sales Invoice (Add) স্ক্রিন খুলে config-এর `window_rect`
   বসান (relative কোঅর্ডিনেটগুলো স্ক্রিনশট থেকে অনুমান করা)।
2. Add/Less পপআপের Apply, Save বাটন ও (থাকলে) Yes বাটনের
   কোঅর্ডিনেট calibration করুন।
3. যাচাই মোড প্রথমে `user_confirm` রাখুন — JARVIS প্রতিটি
   party/item সিলেকশন ও Net Amount-এর আগে থেমে আপনার
   নিশ্চিতকরণ চাইবে।
4. প্রথমে মাত্র **১টি ইনভয়েস** টেস্ট এন্ট্রি করুন। Save-এর পর কী হয়
   নোট করুন: Yes/No আসে কি, **Print ডায়ালগ** আসে কি, নতুন Add
   স্ক্রিন নিজে খোলে কি।
5. Troyee-তে যাচাই করুন: ইনভয়েস সেভ হয়েছে, **স্টক কমেছে**,
   **customer লেজারে** সঠিক অঙ্ক গেছে।
6. সব মিললে তবেই পুরো ফাইল চালান। মাঝপথে থামলে checkpoint থেকে
   আবার শুরু হবে, ডুপ্লিকেট হবে না।

## বাকি প্রশ্ন

- Save-এর পর **Print ডায়ালগ** আসে কি? নতুন Add স্ক্রিন নিজে খোলে?
- নগদ (Cash) বিক্রিতে Party Name-এ কী বসে?
- VAT কখনো 0-এর বেশি হয় কি? হলে অঙ্কে টাইপ, নাকি শতাংশে?

লগইন/পাসওয়ার্ড/OTP সবসময় আপনি নিজে দেবেন — JARVIS কখনো চাইবে না।
