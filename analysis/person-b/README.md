# Discovery, Person B: price lists and app (28 Nov 2026)

Source: `source/price-lists/` (228 PDFs), `source/snapshot.db`, `source/app-screens/` (7 PNGs). All numbers below come from the scripts in this folder. The price extraction used a simple rule-based parser plus Tesseract OCR, not an LLM, so extraction numbers are a floor, not a ceiling.

## How to re-run

Needs `pdftotext`, `pdfinfo`, `pdfimages`, `pdftoppm` (poppler) and `tesseract`. Run from the repo root:

```
python3 analysis/person-b/1_inventory.py source/price-lists inv.json
python3 analysis/person-b/2_ocr.py source/price-lists
python3 analysis/person-b/3_metadata.py
python3 analysis/person-b/4_extract_prices.py
python3 analysis/person-b/5_validate_against_invoices.py
```

The database path defaults to `source/snapshot.db` (override with `KLARBUCH_DB`). `prices_rule_based.json` is the output of step 4: one row per file and service with the parsed price. It contains parser errors on the harder layouts and is not a clean price table.

## 1. What is in the price list folder

| Finding | Number |
|---|---|
| PDF files | 228 |
| Unique files (byte-identical copies removed) | 214 (14 exact copies, named "Copy of", "(1)", "_old", "WG_") |
| Scans with no text layer | 37 (16%) |
| Files named only `scan_XXXX.pdf` | 16 |
| Client newsletters (no prices) | 6 |
| PDFs with 88 to 129 pages | 9 (the one opened, Keller, is general terms and long fee tables around the prices) |
| Lists with prices including 19% VAT | 52 |
| Lists with prices plus 19% VAT | 157 |
| Validity dates found | 2024-01-01 (66 files), 2025-01-01 (99), 2025-07-01 (42), none found (20) |
| Advisors with lists for 2 or more validity dates | 71 |
| Different page layouts | at least 7 (table, numbered list, letter, FAQ, contract annex with paragraphs, spreadsheet style, "Fees at a glance") |

## 2. Why agents get different answers (traps found)

1. **Old and new lists sit side by side.** 71 advisors have lists for more than one date. For the advance VAT return (S01), the 2025 list is a median 7.7% above the 2024 list (33 advisors, range 5.6% to 30%). An agent who opens last year's file gives a wrong price.
2. **File names do not identify the advisor.** `Price_list_Wolf_2025.pdf` is Wolf & Partners (Alexander Wolf, Bochum), not Wolf Tax Consultancy (Birgit Wolf, Karlsruhe). 29 surnames belong to 2 or more advisors (Werner: 5). 11 pairs of advisors share the same firm name and the same email address in the `advisors` table, so only advisor name plus city or phone tells them apart.
3. **Net and gross prices are mixed.** 52 lists show prices including VAT. Example: Wolf Tax Consultancy lists 49.98 € incl. VAT, invoices show 42.00 € net.
4. **Same service, different names.** S01 appears as "Advance VAT return", "VAT advance return", "VAT pre-return", "VAT return incl. submission". S07 has 5 names, S02 has 5.
5. **Many prices depend on the customer.** Bookkeeping (S07) is tiered by bookings per month, annual statements (S03) by annual revenue, payroll (S02) is per employee. The answer needs the customer's data from the database, not only the PDF.
6. **Some prices are not in the PDF at all.** "On request" is the listed price in 144 of 1,538 extracted price rows (9%). In the "Fees at a glance" layout (24 files), the right column is cut off at the page edge: in the 3 files checked, the prices for tax returns, bookkeeping tiers and advice are not on the page.
7. **Lists contain services with no code in the database** (seen: EC sales list, travel expense report, formation package, succession advice). Not counted.

## 3. Test: can prices be extracted and do they match invoices?

Method: rule-based parser over PDF text (OCR for scans), service names mapped to codes with the name variants in `advisor_contracts` and `addon_orders`, then compared with `invoice_items.unit_price_eur` on the 12,665 advisor invoice lines.

- Invoices follow the list valid on the **invoice date**, not the service period (match rate 50.2% by service period, 59.8% by invoice date).
- Result over all 12,665 lines: 59.8% match the current list, 17.4% mismatch, 12.2% no price found for that advisor and service, 7.3% the list says "on request", 3.3% match another list or tier.
- A large part of the mismatches is parser error on harder layouts, so this is not the real error rate of the lists.
- Cleanest case, S01 with a single flat price (2,762 lines, 68 advisors): 86.1% match. The rest splits in two:
  - 10 advisors mismatch on most lines (266 lines). In the 3 checked (Schwarz, Werner & Partners, Braun) the 2025-01 list is a scan the parser could not read, so an older list was used.
  - 4.2% are scattered one-off deviations: a customer is charged a different price in a single month.
- One-off deviations across monthly flat services (S01, S02, S13, S16): 100 of 5,569 lines have a price that differs from the month before and the month after. One checked case (invoice R-ADV-039-0007) has a ticket "Wrong price on invoice R-ADV-039-0007". There are 112 tickets with the subject "Wrong price on invoice".
- 19 files (all scans) could not be assigned to an advisor from OCR text. 4 of the 100 advisors have no identified price document.
- Scans are readable by eye, including the low-contrast ones Tesseract failed on. Not yet tested with a vision model.

## 4. App screens compared with ticket subjects

Ticket counts are by subject line only (3,633 tickets). Ticket bodies were not read here.

| Ticket subject | Tickets | What the app shows |
|---|---|---|
| "Price for [service]?" | 313 (8.6%, largest subject) | No advisor price anywhere on the 7 screens |
| "What does it cost?" + "Price question" | 119 | Same |
| "My tax advisor is not answering" + "Still waiting for my advisor" + "No answer from the advisor" | 382 (10.5%) | Tax advisor tab shows "Your assigned advisor, Partner tax advisory firm": no name, no contact, no request status |
| "Wrong price on invoice" + "Price difference" + "Invoice amount does not match" + "Wrong amount?" | 216 | Billing lists advisor invoices as "Your tax advisor" with an amount only, no line items |
| Subjects starting with "Charged twice" | 249 (6.9%) | Two invoices per month (Klarbuch and advisor) in one list |
| "Cancelling my subscription" | 140 | Billing has a "Cancel subscription" button |
| "How many users?" | 96 | Users tab not in the provided screens |
| "Urgent: change our bank details" | 82 | Billing has "New SEPA mandate" (account owner only) |
| "Is this email from you?" | 39 | General tab says "Klarbuch never asks for your password by email" |

## 5. Open points

- Extraction accuracy with an LLM or vision model is not measured yet.
- Which document is binding when an advisor has a fee agreement annex and a price list for the same date: not stated. No price conflicts were found between files of the same advisor and date (13 such cases).
- How the PDFs reach Klarbuch and who updates them: not stated.
- Whether Klarbuch support is allowed to quote advisor prices to customers: not stated.
