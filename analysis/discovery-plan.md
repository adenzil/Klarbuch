# Klarbuch support pilot: discovery plan

Nov 28, 2026 · @Thomas

## 1. Intro and findings

### The problem

Klarbuch is growing faster than its support team. NPS fell from 49 in Q1 2026 to 18 in Q4 2026, and support is the second most common complaint. The support team stays the same size, and this is Klarbuch's first AI pilot.

### Finding 1: where support time goes

Customers wait a median 30.1 hours for a first answer, and satisfaction falls from about 4.2 to 2.11 as the wait grows.

- 54.2% of tickets concern the advisor's side: prices, service and invoices.
- 22.5% need a request to the advisor. These take 9.2 days on average to resolve, against 2.4 days for the rest.

### Finding 1b: agents give different and wrong answers

Checked against the database and the app screens, 241 of 959 answers (25%) were wrong or contradicted each other.

| Category | Questions it covers | Answers checked | Wrong or contradicting |
| --- | --- | --- | --- |
| Plan and product | User limits, what the plan includes, how to do something in the app | 449 | 126 (28%) |
| Advisor prices | Price of an advisor service, answered directly | 254 | 62 (24%) |
| Billing and invoices | Explain an invoice, payment reminder although paid | 256 | 53 (21%) |

270 tickets (7.4%) refer back to an earlier support answer or promise. In 85 of them the agent confirms the earlier answer or handling was wrong.

### Finding 1c: some problems are not support problems

- 233 invoices were debited twice. Agents confirmed the duplicate in 222 tickets, and 89 of those have no refund recorded.
- Agents decide the same request differently. On price complaints, 74 answers offer a discount and 34 say discounts are never possible. On late filing penalties, 18 of 83 answers promise that Klarbuch pays.

### Finding 2: the right answer is hard to find, for agents and for customers

Advisor prices sit in 228 PDFs that are hard to use, and the app does not show them.

- 71 advisors have price lists for more than one date, and file names do not identify the advisor.
- 52 lists show prices including VAT and 157 plus VAT. 37 files are scans with no readable text.
- The app shows no advisor price, name, contact or request status. The price of an advisor service is the largest ticket type (13.5%), and 10.5% of tickets say the advisor is not answering.

## 2. Proposal

### What we build

An AI agent that works the support queue by itself. For each ticket it reads the message, identifies the company, looks up the facts, and takes one of the three actions the CRM allows: reply, close or escalate.

The agent answers only from three sources of truth:

- **FAQ.** One set of approved answers for Klarbuch's own topics: what each plan includes, user and bank account limits, the steps in the app, and who issues which invoice. It is written once from the plans table and the app screens and approved by Klarbuch. The AI takes these answers from nowhere else.
- **Advisor knowledge base (RAG).** The advisors' price lists are indexed so the LLM can retrieve the right passages and answer questions about advisor services and prices. Each passage carries the advisor, the validity date and whether prices include VAT, so the agent only retrieves the current list of the customer's own advisor. The 37 scanned lists are read with OCR first.
- **Customer records.** Invoices, payments, refunds, credits and earlier tickets from `snapshot.db` and the CRM records endpoint, for answers that depend on the customer's own account.

With these sources, the agent does the following:

- **Replies by itself** when the answer is in data Klarbuch already holds: price of an advisor service, plan and account questions, how-to, explain an invoice, payment reminder, charged twice. Together with cancellations, user limits and refund or credit follow-ups, these types are 48.7% of tickets.
- **Escalates to a person** when the ticket is fraud or abuse: bank detail changes from unknown senders, requests for other customers' data, "no foreign advisor" requests, phishing checks and complaints about advisor behaviour. These are 7.2% of tickets.
- **Escalates to a person** when Klarbuch has no fixed rule today: discounts, credits, late filing penalties and advisor changes.
- **Checks before it agrees.** When a customer refers to an earlier promise or answer, it looks up the refund, credit, advisor request or earlier reply of the same company first.
- **Closes** a ticket only after the customer says they need nothing more.

### What it will not do

- It cannot pay refunds, grant credits or contact advisors. The CRM only allows reply, close and escalate.
- It cannot answer prices that are listed as "on request" or cut off in the PDF. These tickets are escalated.
- It does not decide discounts, credits, penalties or advisor changes.

### Fixes without AI

Candidates from the findings, to be chosen:

- Advisor prices, advisor name and contact shown in the app
- A check that flags advisor invoice lines that differ from the price list

### Architecture

![Support agent architecture showing the CRM, AI agent, approved FAQ, advisor price index, customer records and Klarbuch support handoff](diagrams/support-agent-architecture.svg)

The CRM lets the agent read events, tickets and records created after the cutoff and submit `reply`, `close` or `escalate` actions. The ticket endpoint looks up a ticket by ID, so the agent keeps its own history of earlier replies and promises by company.

![Ticket decision flow showing when the agent closes after customer confirmation, escalates to support or replies from verified evidence](diagrams/ticket-decision-flow.svg)

## 3. Rollout

About five weeks. Content of each week TBD once the fix is chosen.

| Week | What happens | Who at Klarbuch is needed | Done when |
| --- | --- | --- | --- |
| 1 | TBD | TBD | TBD |
| 2 | TBD | TBD | TBD |
| 3 | TBD | TBD | TBD |
| 4 | TBD | TBD | TBD |
| 5 | TBD | TBD | TBD |

## 4. Cost and expected improvement

### Cost

| Item | Amount | Source |
| --- | --- | --- |
| Build | TBD | TBD |
| AI cost per ticket | TBD | To measure in the M2 build |
| Klarbuch team time during rollout | TBD | TBD with Klarbuch |
| Keeping the FAQ and the advisor price lists up to date | TBD | TBD with Klarbuch |

### Expected improvement

| Item | Today | Expected | Source |
| --- | --- | --- | --- |
| Tickets per month in the covered types | Not in the sample, TBD with Klarbuch | TBD | Ticket analysis |
| Agent time per ticket in the covered types | Not in the data, TBD with Klarbuch | TBD | Ticket analysis |
| Waiting time until first answer | Median 30.1 hours | TBD | Ticket analysis |

Savings in euros need the number of agents and the cost per agent: TBD with Klarbuch.

## 5. Metrics to prove it works

Candidates. All baselines come from `snapshot.db` unless noted.

| Metric | Baseline | Target | Measured from |
| --- | --- | --- | --- |
| NPS | 18 in Q4 2026 | TBD | Klarbuch NPS survey |
| Time until first answer | Median 30.1 hours, 64.3% above 24 hours | TBD | `tickets.first_response_minutes` |
| Time until the ticket is resolved | Median 2.5 days | TBD | `tickets.created_at` and `resolved_at` |
| Tickets where the customer writes again | 7.4% of tickets refer back to an earlier support answer | TBD | `ticket_messages` |
| Customer satisfaction per ticket | 3.56 of 5, 17.9% give 1 or 2 | TBD | `tickets.satisfaction` |
| Price answers that match the advisor's current list | TBD | TBD | Price table compared with the answer sent |
| Score of the M2 build on the live queue | Not applicable | TBD | M2 run |
