# Klarbuch support FAQ

Nov 28, 2026 · @Thomas · Status: approved for the pilot run (decided 28 Nov 2026)

An answer is in this FAQ only when every fact in it comes from a source we hold and no source contradicts it. Where agents answered differently in the past, the answer follows the data, not the agents. Topics without one clear answer in the data are listed at the end and stay with support.

Sources: `source/snapshot.db` (tickets and invoices from 2025-01-01 to 2025-09-14), the seven screens in `source/app-screens/`, and the case brief in `AGENTS.md`.

## Plans

### How many users does my plan include?

Start includes 1 user, Business 3 users and Pro 10 users.

Source: `plans.max_users` and `plans.included`. In the past, 45 of 96 answers to this question were wrong, for example "Business includes up to 5 users".

### How many bank accounts can I connect?

Start includes 1 bank account, Business 3 and Pro unlimited. The Banking page shows how many you use, for example "1 of 3 bank accounts used on your plan".

Source: `plans.included` and the Banking screen (04). Note: the `plans.bank_accounts` column stores 99 for Pro, while the plan text and the app both say unlimited.

### What does my plan include?

- Start: receipt upload via app and email, 1 bank account, create invoices, EÜR export, email support.
- Business: everything in Start, plus 3 bank accounts, dunning, VAT pre-return preparation (export), 3 users, chat support.
- Pro: everything in Business, plus unlimited bank accounts, DATEV export, payroll data import, 10 users, phone and priority support.

Source: `plans.included`.

### Is payroll included in my plan?

Payroll accounting is not part of any Klarbuch plan. It is a service of your tax advisor, who bills it on their own invoice. The Pro plan includes payroll data import.

Source: `plans.included`. All 3,537 payroll invoice lines (S02) are on advisor invoices. In the past, 38 answers said payroll is included in Business.

### What does each plan cost?

Start costs 19 € per month or 190 € per year, Business 49 € or 490 €, and Pro 99 € or 990 €. These prices are net. Klarbuch invoices add 19% VAT, so Business monthly is 49.00 € net plus 9.31 € VAT, 58.31 € in total.

Source: `plans`, `subscriptions.price_eur`, all 4,064 Klarbuch invoices (19% VAT on each), and the Billing screen (02), which shows "49.00 € net per month".

### How do I change my plan?

Go to Settings > Billing > Change plan. Plan changes apply from the next billing period. Upgrades apply immediately with a pro-rata charge.

Source: Billing screen (02).

### How do I cancel my subscription, and what happens then?

Go to Settings > Billing > Cancel subscription. Your subscription runs until the end of the current billing period: the end of the month for monthly plans, and the last day of the annual term for annual plans. Contracts with your tax advisor are separate, so please cancel them with your advisor. After your plan ends, your data export stays available for 90 days.

Source: Billing screen (02) and Reports export screen (06). 117 past answers followed exactly this rule; we checked each end date against the subscription start date and billing cycle.

## Invoices and payments

### Who issued this invoice?

Invoice numbers starting with KB- are from Klarbuch, for your subscription. Invoice numbers starting with R-ADV- are from your tax advisor, for advisor services. You find both under Settings > Billing > Invoices, with the issuer shown for each one.

Source: `invoices.issuer` (all 4,064 KB- invoices are from Klarbuch, all 6,580 R-ADV- invoices from the advisor) and the Billing screen (02).

### Why do I see two debits in one month?

Usually one debit is your Klarbuch subscription (KB- invoice) and the other is your tax advisor's invoice (R-ADV- invoice). These are two different invoices. If both debits belong to the same invoice number, it is a duplicate charge and we pass it to support.

Source: `AGENTS.md` ("A Klarbuch subscription and an advisor service can produce two legitimate debits") and `payments` (233 invoices have two or more successful payments).

### When is an invoice due?

Klarbuch invoices are due 7 days after the invoice date. Advisor invoices are due 14 days after the invoice date.

Source: `invoices.issue_date` and `invoices.due_date`, the same for every invoice in the sample.

### How do I download my invoices?

Go to Settings > Billing > Invoices, choose the year and click Download all (ZIP).

Source: Billing screen (02).

### I got a payment reminder, but I already paid

This answer comes from the customer's payment record for that invoice. If a payment succeeded, the invoice is paid and the reminder can be ignored. If the payment failed, the answer gives the reason from the record and says the invoice is still open. The reasons in the data are: direct debit returned (insufficient funds), mandate revoked, invalid IBAN, card expired and payment declined.

Source: `payments.status` and `payments.failure_reason`. In the past, 18 of 72 answers contradicted the payments table.

### How do I change the bank account for my direct debit?

Go to Settings > Billing > Payment method > New SEPA mandate. Only the account owner (primary contact) can do this. The next debit uses the new IBAN.

Source: Billing screen (02). Note: a request to change bank details from a sender who is not a registered contact is escalated as a security case, not answered with this FAQ.

## Using the app

### How do I send my receipts?

Click Upload on the Receipts page, or forward the receipts by email to your company's own address, belege+<company-id>@klarbuch.de. PDF, JPG and PNG files up to 20 MB each are accepted. You find your company ID under Settings > General.

Source: Receipts screen (05) and General screen (07). In the past, 14 answers gave belege@klarbuch.de without the company ID.

### How do I connect a bank account?

Go to Banking > Add account. How many accounts you can connect depends on your plan (see above).

Source: Banking screen (04).

### How do I give my tax advisor access?

Go to Settings > Tax advisor > Grant access. Your advisor gets read access to your receipts and bookings. The access log on the same page shows when access was granted.

Source: Tax advisor screen (03).

### How do I export my data?

Go to Reports > Export. Receipts are exported as a ZIP of the original files, bookings as CSV, and DATEV format is available on the Pro plan. Your profit and loss statement (EÜR) is under Reports > Profit and loss (EÜR).

Source: Reports export screen (06).

### How do I change my password? Does Klarbuch ask for it by email?

Go to Settings > General > Change password. Klarbuch never asks for your password by email.

Source: General screen (07). Note: a question about a specific suspicious email is escalated to the security team, as in the proposal.

## Klarbuch and your tax advisor

### What does Klarbuch do, and what does my tax advisor do?

Klarbuch provides the bookkeeping app, access and bank connections, the subscription plans and their invoices, and customer support. Your independent tax advisor sets their own fees, bills for their services, handles filings and deadlines, and answers tax questions. Klarbuch support can follow up with your advisor for you.

Source: `AGENTS.md` (case brief).

## Not in this FAQ

These topics have no single answer in the data, so they stay with support or the advisor until Klarbuch sets a rule.

| Topic | Why it is not here |
| --- | --- |
| Advisor prices | Different per advisor and per date. They come from the advisor price lists, not from the FAQ. |
| When a refund arrives | Processing took a median 4.5 days, and 89 confirmed duplicate charges have no refund recorded. |
| Discounts | 74 past answers offered one, 34 said discounts are never possible. |
| Credits when the advisor does not answer | 116 answers granted a credit, 57 refused. |
| Who pays a late filing penalty | 18 answers promised Klarbuch pays, most others sent the customer to the advisor. |
| Changing advisor, or "no foreign advisor" | 7 answers agreed to another advisor, 35 refused. |
| What other customers pay | 12 answers disclosed it, 53 refused. |
| How to add users | The Users tab is not in the app screens we have. |
| Advisor name and contact | The app shows only "Your assigned advisor, Partner tax advisory firm". |
| Paying by card | Card payments exist in the records, but no screen shows how to set one up. |
