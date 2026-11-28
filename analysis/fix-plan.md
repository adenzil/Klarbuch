# Fix plan for the Klarbuch agent (`app/`)

Nov 28, 2026 · @Thomas · Build owner: Alister

Goal: make the build do what the [discovery plan](discovery-plan.md) proposes, with [the FAQ](faq.md) as the agent's source of truth for Klarbuch's own topics. Each fix below comes from the code review of `app/` on 28 Nov 2026. Line numbers refer to the code as of commit `c44f3fc`.

## 1. Decisions

Decided by Thomas on 28 Nov 2026:

1. **The agent acts alone.** In the 4-hour live run it sends replies, escalations and closes itself, as the discovery plan proposes. This replaces the shadow-mode default in the app README and `AGENTS.md`.
2. **The FAQ entries are set to `approved` for the run.**
3. **Advisor prices are answered by the LLM from the retrieved price-list pages.** The hand-checked price table in `advisor_documents.json` is not used for answers. See fix 6.
4. **Charged twice: only escalate.** When the records show the same invoice was paid twice, the agent escalates with the evidence and does not reply to the customer first.

## 2. Fixes, in order

The order follows how many tickets each fix affects and whether the live run can work without it. Ticket shares are from the Person A analysis (3,633 tickets).

### Fix 1. Load the FAQ into the build

**Problem.** `faq.json` has 4 draft entries. In write mode drafts are blocked (`__main__.py` line 255), so no FAQ answer goes out. The evals allow drafts (`evals.py` line 81), so they don't show live behaviour.

**Change.**
- Turn the 19 questions in `faq.md` into entries in `faq.json`, with status `approved` (decision 2).
- Fixed answers (how-to, plan contents, prices, who does what) use `kind: static` with the FAQ text.
- Answers that depend on the customer's records need new kinds in `policy.py`:
  - `cancellation`: end date from the subscription. End of month for monthly plans, day before the start-date anniversary for annual plans.
  - `payment_reminder`: payment status and failure reason for the invoice named.
  - `two_debits`: lists which invoices the debits belong to.
  - `invoice_due`: 7 days for KB- invoices, 14 days for R-ADV- invoices.
- The users and plan-contents entries keep the existing `seat_limit` and `plan_details` kinds.
- Change the classifier instructions (`integrations.py` lines 90 to 96). Cancellation, payment reminders and two debits are no longer "restricted".
- Run the evals with drafts blocked, the same as the live run.

**Done when.**
- Every FAQ question has at least one eval case that answers from the entry and cites it.
- The eval passes with `include_drafts=False`.

### Fix 2. Answer or escalate customer follow-ups

**Problem.** A follow-up message gets no CRM action unless it is an exact close phrase or an urgent case (`policy.py` line 115). In the snapshot, 2,405 of 3,633 tickets (66%) have more than one customer message.

**Change.**
- Run the follow-up message through the same steps as a new ticket: classify it, then check the FAQ and the records.
- If the agent can't answer it, escalate it. Never leave it without an action.

**Done when.**
- A replay of follow-ups never ends with "ignore", except for duplicate events and old messages.
- A sandbox follow-up ticket gets a reply or an escalation.

### Fix 3. Stop sending answerable types straight to a person

**Problem.** A keyword rule escalates charged twice, payment reminders, cancellations, and refund and credit follow-ups before the model runs (`policy.py` lines 21 to 25 and 127 to 132). That is 15.9% of tickets. The rule also catches "credit card" and "I tried twice".

**Change.**
- Remove these words from the rule: cancel, cancellation, twice, duplicate, double charge, payment reminder, mahnung, kündigen.
- Route these tickets to the new FAQ kinds from fix 1.
- Keep discounts, credits, penalties, advisor changes, other customers' data and tax advice going to a person. These have no rule in the data (see "Not in this FAQ").
- Charged twice:
  - If the two debits are for a KB- invoice and an R-ADV- invoice, reply with the `two_debits` answer.
  - If the same invoice was paid twice, escalate with the invoice and both payments in the escalation body, and send no reply (decision 4).
  - If the records don't show which case it is, escalate.
- Bank details: Person A found that all 82 bank detail change requests came from senders who are not registered contacts. So:
  - If the sender is a registered contact (company known) and asks how to change the direct debit account, answer with the SEPA mandate FAQ.
  - If the company is unknown, escalate as a security case.
  - The urgent rule (`policy.py` lines 17 to 20) needs this exception.

**Done when.**
- On a replay of these types, payment reminder answers match the payments table on every ticket.
- Cancellation end dates match the subscription record on every ticket.

### Fix 4. Close when the customer is done

**Problem.** The whole message must match a close phrase (`policy.py` line 111), so "Thanks, that's all, you can close this ticket" does not close. 82 tickets in the snapshot are only "Thanks, all sorted".

**Change.**
- Close when the message contains a close phrase ("all sorted", "that's all", "no further questions", "you can close") and contains no question and no new request.
- Keep the condition that the last action was a real reply, not an acknowledgment.

**Done when.**
- The 82 "Thanks, all sorted" messages close in replay.
- Messages with a new question do not close.

### Fix 5. Send the evidence with every escalation

**Problem.** The escalation text is only the priority and "Klarbuch support review requested." (`service.py` line 116). The reason, the invoice and payment facts, the advisor request status and the price citations stay on the local dashboard.

**Change.**
- Put the reason, the facts found and the next action in the escalation body.
- Keep personal and payment data out, the same as the dashboard does.
- Whether customers can see the escalation text is not stated in the CRM docs. Test it in the sandbox before the live run.

**Done when.**
- A support person can act on a sandbox escalation without opening the dashboard.

### Fix 6. Answer advisor prices (13.5% of tickets, the largest type)

**Problem.**
- The price path always hands off (`policy.py` lines 157 to 159).
- A draft needs a hand-typed price in `advisor_documents.json`. Today all 16 entries there are unapproved and have no prices.
- The price index file is not built in the folder.
- An approved document needs a `valid_until` date (`catalog.py` lines 124 to 125), but price lists only state a start date.

**Change (decision 3: the LLM answers from the retrieved pages).**
- Build the `price_rag` index.
- Allow an empty `valid_until`, meaning "valid until the next list of the same advisor".
- Keep choosing the advisor by contract and service code, and the list by the date of the ticket.
- Retrieve the pages of the customer's own advisor for the current list. The LLM writes the answer from those pages only.
- The code then checks the answer. The amount must appear on a cited page. Net or gross must be stated. The page must not say "on request".
- If any check fails, the ticket is escalated with the pages attached.
- The hand-typed `quotes` in `advisor_documents.json` are no longer needed for an answer.

**Done when.**
- On a replay of the 254 price answers that can be compared with invoices, each price the agent quotes matches what that advisor invoiced for that service.
- The match rate is reported; the target is TBD with Klarbuch.

### Fix 7. Check earlier promises before agreeing

**Problem.** The check runs only on the word "promise" and returns three old ticket IDs (`integrations.py` lines 235 to 242). It never reads the credits table or the agent's own earlier replies, which the architecture says it keeps.

**Change.**
- Detect tickets that refer back to an earlier answer. Use the patterns from the Person A scripts: "promised to refund", "promised us a % credit", "support told me".
- Look up the refunds and credits tables and the agent's own sent replies for that company in the queue database.
- Reply with what the records show. If they don't settle it, escalate with the records attached.

**Done when.**
- In replay of the 53 credit follow-ups and 57 refund follow-ups, the agent's finding (credit or refund recorded, missing, or never promised) matches the records on every ticket.

### Fix 8. Smaller changes

- **Plan mismatch.** When the customer names a plan they don't have, answer with their real plan (`policy.py` lines 187 to 190). This fixes the "Business has 5 users" error.
- **Urgent rule.** Narrow "tax" plus "today", so routine messages are not escalated as urgent (`policy.py` lines 17 to 20).
- **Host.** Run on Python 3.11 or newer. On 3.10, 19 of 29 tests fail.

## 3. Testing before the live run

1. **Replay.** Run the agent on the 3,633 snapshot tickets, using the ticket types and checked answers from the Person A analysis. Report the results as replay, per AGENTS.md:
   - share of tickets answered, escalated and closed
   - answers that match the records
   - wrong answers, which must be zero for FAQ and record-based answers
2. **Sandbox.** Send the 20 practice tickets with the write switches on:
   - check that replies, escalations and closes appear in the CRM as expected
   - check that a resend starts over cleanly
3. **Live run.** Enable writes only after the replay and sandbox checks pass. Record which tickets were eligible and what the agent did.

## 4. Expected coverage after the fixes

The discovery plan counts 48.7% of tickets (1,769) as answerable from data Klarbuch holds. Advisor prices are 13.5% of tickets, so if fix 6 is not done, they move to escalation. How many of these the agent actually answers in the live run is not known until the replay is done.

## 5. Owners and timing

| Fix | Owner | Time |
| --- | --- | --- |
| Decisions 1 to 4 | Thomas | Done, 28 Nov 2026 |
| Fix 1 FAQ content in `faq.json` | Thomas (content), Alister (code) | TBD with Alister |
| Fixes 2 to 8 | Alister | TBD with Alister |
| Replay and sandbox checks | TBD | Before the live run |

## 6. Status, 28 Nov 2026

Fixes 1 to 8 are in `app/`. The tests (45) and evals (45 cases, drafts blocked) pass. The replay is new: `python3 -m app.replay`.

**Replay result.** This is a replay over the 3,633 snapshot tickets, using a rule-based stand-in for the classifier, not the live model.
- New tickets: 658 answered, 82 closed, 2,781 escalated, 112 ignored.
- Follow-ups: 1,716 closed, 13 answered, 676 escalated, none ignored.
- All 72 payment-reminder answers match the payments table.
- All 137 cancellation dates match the subscription record.

**Changes found during the replay.**
- "I cannot work with my advisor any longer, I am thinking of cancelling" matched the cancellation rule. Advisor-change requests now go to a person first.
- The close rule only fires when the message has nothing besides the close phrase and thank-you words.
- `faq.json` has one entry more than the FAQ: `invoice-explanation` lists the lines of the invoice the customer names, from `invoice_items`.

**Open before the live run.**
1. **Price catalog coverage.** Only 39 of 489 price tickets find pages from the customer's own advisor. The catalog has 16 documents, 9 of them with a start date.
   - The agent uses the latest list in the catalog, so a missing newer list means an older price. For example, Hartmann's 2024 list would be used for 2025 tickets.
   - To fix: run `python3 -m app.catalog` and review the documents of the advisors in the run.
   - In the catalog, the "ü" in "Services and prices - Günther Tax Advisors.pdf" is encoded differently than in the index. The file and its hash are the same, but the agent cannot find the file by name.
2. **Not tested yet.** The live model and the CRM sandbox, because there are no keys in this environment.
3. **Not covered by the plan.** The 112 new tickets that only say "Is there anything else I can help you with?" stay without action.
