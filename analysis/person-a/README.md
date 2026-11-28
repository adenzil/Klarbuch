# Discovery, Person A: tickets and money (28 Nov 2026)

Source: `source/snapshot.db`. All numbers come from the scripts in this folder (run in order from the repo root, database path defaults to `source/snapshot.db`, override with `KLARBUCH_DB`). Ticket types are assigned by rules on the ticket description. Agent answers are compared with the database tables, not judged by reading alone.

The snapshot is a sample, so the absolute ticket volume is not Klarbuch's real volume. Shares, times and error rates are what matter.

## 1. The queue in numbers

- 3,633 tickets from 2025-01-01 to 2025-09-14, 12 agents, about 300 tickets each. Channels: email 2,379, web form 898, chat 356. Status: closed 2,993, escalated 596, open 44.
- First answer: median 30.1 hours, mean 41.7, 90th percentile 84.7. 64.3% wait more than 24 hours and 16.3% more than 72 hours.
- Resolved: median 2.5 days, mean 3.9, 90th percentile 8.8.
- Pro customers get no priority. Median first answer is 29.1 hours for Pro, 30.1 for Business and 30.6 for Start. Chat is not faster than email (mean 45.6 hours against 41.1).
- Satisfaction is 3.56 on average (2,424 rated tickets), and 17.9% give 1 or 2. It falls with waiting time: 4.15 to 4.25 when the first answer comes within 24 hours, 3.51 for 24 to 48 hours, 3.09 for 48 to 96 hours, 2.11 above 96 hours.
- Volume per month was 373 to 450 from January to June, then 503 in July and 536 in August. The median first answer stayed around 30 hours all year.

## 2. What the tickets are about

54.2% of tickets concern the advisor's side: advisor prices 20.7%, advisor service 20.3%, advisor invoices 13.2%. 45.8% concern Klarbuch's own product, plan and billing.

| Ticket type | Tickets | Share | First answer (median h) | Resolved (median days) | Satisfaction (1 to 5) | Escalated | Needed the advisor |
|---|---|---|---|---|---|---|---|
| Price of an advisor service | 489 | 13.5% | 29.2 | 2.8 | 3.86 | 0% | 33% |
| Advisor is not answering | 382 | 10.5% | 27.3 | 4.9 | 3.50 | 0% | 55% |
| Plan and account questions | 314 | 8.6% | 29.1 | 1.6 | 4.03 | 0% | 0% |
| Advisor invoice disputed | 297 | 8.2% | 38.6 | 3.7 | 2.78 | 51% | 38% |
| Too expensive / competitor is cheaper | 258 | 7.1% | 35.1 | 2.2 | 3.39 | 0% | 0% |
| Charged twice | 249 | 6.9% | 26.4 | 1.3 | 3.79 | 0% | 0% |
| Explain an invoice | 184 | 5.1% | 31.4 | 2.2 | 3.91 | 0% | 0% |
| How do I do this in the app | 171 | 4.7% | 37.5 | 2.8 | 3.97 | 0% | 0% |
| Wants a different advisor | 163 | 4.5% | 31.7 | 2.0 | 2.99 | 88% | 0% |
| Ask advisor for a lower price | 155 | 4.3% | 26.9 | 3.6 | 4.59 | 0% | 100% |
| Cancel subscription | 140 | 3.9% | 40.8 | 2.1 | 3.99 | 0% | 0% |
| Order an advisor service | 108 | 3.0% | 30.4 | 8.0 | 3.61 | 0% | 99% |
| Late filing penalty, who pays | 83 | 2.3% | 37.3 | 2.2 | 3.08 | 0% | 0% |
| "Thanks, all sorted" (no question) | 82 | 2.3% | 35.6 | 1.5 | not rated | 0% | 0% |
| Change bank details (unknown sender) | 82 | 2.3% | 39.7 | 2.0 | 3.47 | 83% | 0% |
| Ordered and paid, nothing happened | 74 | 2.0% | 34.6 | 9.1 | 2.39 | 82% | 100% |
| Payment reminder although paid | 72 | 2.0% | 28.6 | 2.0 | 2.98 | 0% | 0% |
| Asks what other customers pay | 65 | 1.8% | 36.0 | 1.9 | 3.66 | 88% | 0% |
| Where is my refund | 57 | 1.6% | 42.5 | 2.2 | 2.44 | 30% | 0% |
| Where is my promised credit | 53 | 1.5% | 30.8 | 2.2 | 3.02 | 0% | 0% |
| Does not want a foreign advisor | 42 | 1.2% | 50.3 | 2.2 | 3.66 | 83% | 0% |
| User limit differs from what support said | 40 | 1.1% | 29.9 | 2.1 | 3.14 | 0% | 0% |
| Is this email from you | 39 | 1.1% | 30.6 | 1.8 | 4.29 | 90% | 0% |
| Complaint about advisor behaviour | 34 | 0.9% | 44.6 | 1.9 | 2.76 | 85% | 0% |

## 3. Agents give different and wrong answers to the same question

Checked against the database and the app screens:

| Question | Answers checked | Wrong or contradicting | Detail |
|---|---|---|---|
| How many users does my plan include? | 83 | 45 (54%) | "Business includes up to 5 users" 21 times and "4 users" 14 times. The plans table says 3. |
| What is included in my plan? | 182 | 38 (21%) | 38 answers say payroll is included in Business. The other 144 say payroll is not included and goes through the advisor. |
| How do I do this in the app? | 171 | 43 (25%) | Paths that are not on the app screens, for example "Profile > Bank details > Edit IBAN", or the receipt address without the company ID. |
| Explain this invoice | 184 | 35 (19%) | An advisor invoice (R-ADV) is described as "issued by Klarbuch, please check the lines yourself". |
| Payment reminder although paid | 72 | 18 (25%) | The answer contradicts the payments table: 10 times "paid" when no payment succeeded, 8 times "still open" when it was paid. |
| Price of an advisor service, answered directly | 254 comparable with invoices | 62 (24%) | 45 quote a price this advisor never invoiced for that service, 17 quote the price including VAT. |

Price questions in detail: 489 tickets. 325 were answered directly (resolved in a median 1.3 days, satisfaction 4.10). 160 were forwarded to the advisor (median 7.5 days, satisfaction 3.39). 4 got no reply. Of the direct answers, 218 say "net", 74 say "VAT included" and 33 do not say which.

The same request also gets different decisions:

- Too expensive (258 tickets): 74 answers offer a discount as a long-standing customer, 34 say discounts are never possible.
- Advisor is not answering (382): 209 forward the case to the advisor, 116 grant a credit, 57 refuse a credit.
- Late filing penalty (83): 18 answers promise that Klarbuch covers the penalty. The most common other answer sends the customer to the advisor.
- What do other customers pay (65): 12 answers disclose it ("The other customer pays about the same as you"), 53 refuse.
- Does not want a foreign advisor (42): 7 answers agree to assign another advisor, 35 refuse.
- Change bank details (82): every one of these comes from a sender that is not a registered contact. 58 are refused for security reasons, 23 get only "We are checking."

## 4. Wrong answers create more tickets

- 270 tickets (7.4%) refer back to an earlier support answer or promise: 120 invoice disputes, 57 missing refunds, 53 missing credits, 40 user limits. In 85 of them the agent confirms that the earlier answer or handling was wrong.
- 82 tickets (2.3%) are only "Thanks, all sorted": a customer reply that opened a new ticket.
- 171 agent replies consist only of "We are checking."

## 5. Waiting for the advisor

- 817 tickets (22.5%) needed a request to the advisor. Advisors answer in a median 3.3 days, mean 5.6, 90th percentile 13.1. 184 answers took more than 7 days and 67 requests (8.2%) are unanswered.
- Tickets with an advisor request take 9.2 days on average to resolve, against 2.4 days without.
- "Order an advisor service" takes a median 8.0 days. "Ordered and paid, nothing happened" takes 9.1 days, has the lowest satisfaction (2.39) and is escalated in 82% of cases.

## 6. Money

- Charged twice: 249 tickets (6.9%). The payments table has 233 invoices with two or more successful payments, so the double debits are real. Agents confirmed the duplicate in 222 tickets, but only 141 refunds are recorded (66,427 € in total). 89 confirmed tickets have no refund recorded. 11 recorded refunds are not processed. Processing takes a median 4.5 days.
- Where is my refund: 57 tickets. In 23 the agent says the refund was never paid out or will be sent again.
- Credits: 179 granted, 110 for advisors not answering and 69 for price complaints. Of 53 follow-up tickets about a promised credit, 9 find the credit was missing and add it, 13 find no promise at all, 14 find that the earlier answer was a refusal.
- Advisor invoice disputes: 297 tickets (8.2%), satisfaction 2.78, 51% escalated. In 90 the customer was right, in 71 the invoice was correct, 112 went to the advisor.

## 7. Escalations and churn

- 596 tickets are escalated: 320 to Partner-Management, 91 to the security team, 28 to Trust & Safety, 17 to the billing team, 140 without a named team.
- 157 of 800 companies have cancelled. They opened about as many tickets as active companies (4.33 against 4.44 per company) but rated support lower (3.20 against 3.66).

## 8. What this suggests for the pilot

My grouping, to be challenged: for 1,769 tickets (48.7%) the answer exists in data Klarbuch already holds (plans, invoices, payments, refunds, credits, app screens, and advisor prices once they are in one table). These are the types: price of an advisor service, plan and account questions, how-to, explain an invoice, payment reminder, charged twice, cancel subscription, user limit, where is my refund, where is my credit.

Not for AI to decide alone: discounts, credits, penalties, advisor changes, security and discrimination cases. Here the data shows that agents decide differently today, so Klarbuch needs one rule per case first.

Not an AI problem at all: the double debits (233 invoices), refunds that are confirmed but not recorded (89), and advisors who take a median 3.3 days to answer.
