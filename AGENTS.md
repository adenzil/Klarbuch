# Klarbuch feature request guide

Use this guide for feature requests across the repository. Klarbuch’s first AI pilot should reduce the support backlog, shorten customer waits, and make answers more consistent with the existing support team. Identify the bottleneck before proposing a feature. Use AI where it helps with unstructured tickets or documents, and use deterministic logic for record matching, amounts, and business rules.

## Sources and responsibilities

- Read the [FDE Skool event-day brief](https://weekend-alpha-presentations.fdeskool.com/event-day/) for the case, constraints, and pilot milestones.
- Use [`source/snapshot.db`](source/snapshot.db) as a read-only historical sample. Inspect the schema before querying. Use tickets and messages for support history, plans and subscriptions for entitlements, and invoices, payments, refunds, credits, and advisor requests for the relevant case facts. Record the query window, filters, and sample size behind findings. Use the CRM for current ticket state once access is available.
- Use [`source/app-screens/`](source/app-screens/) to verify customer-facing workflows and [`source/price-lists/`](source/price-lists/) for advisor fee evidence. Verify live CRM capabilities against its `/docs` when available.
- Klarbuch owns the bookkeeping app, access and bank connections, subscription plans and invoices, and customer support. The independent tax advisor sets fees, bills for their services, handles filings and deadlines, and answers tax questions. Klarbuch support can follow up with an advisor on the customer’s behalf.

## Triage rules

| Ticket | Evidence and next action |
| --- | --- |
| Advisor price | Match the customer’s advisor, service, applicable date, and fee conditions. Cite the PDF and page and label the amount as net or gross. Route unclear scans, conflicting versions, or missing terms to support or the advisor for confirmation. |
| Advisor delay or tax question | Check the existing advisor request and its latest status. Route tax advice and filing commitments to the advisor. Flag time-sensitive cases to support and check for an existing follow-up before drafting another. |
| Possible duplicate charge | Match the company, invoice issuer, invoice, billing period, and settled payments. A Klarbuch subscription and an advisor service can produce two legitimate debits. Compare gross debits with gross invoice amounts and check refunds before recommending an action. |
| Plan, access, or cancellation | Verify the active subscription and applicable entitlements. Check approved policy before proposing a credit or retention offer. Route account changes and exceptions to support. |

These are starting categories. Use ticket evidence to discover others and hand off ambiguous or multi-issue cases with the relevant evidence and a clear next action.

## Work through each request

1. **Define the problem.** Name the affected customer or support role, the failing workflow, and the desired outcome. Inspect representative tickets and edge cases. Record volume, wait time, repeat contacts, or handling effort as available. Prioritize by frequency, agent effort, customer impact, and risk. State assumptions and data gaps.
2. **Specify the smallest useful change.** Describe where it fits in the CRM, what evidence it needs, who owns the next action, and what should happen if the evidence is incomplete. Define observable acceptance criteria and a baseline, target, and measurement window. Explain the AI contribution if the feature uses it.
3. **Implement within the approved scope.** Default new AI behavior to recommendations or drafts for agent review. Escalate ambiguous, unsupported, or sensitive cases. Require explicit authorization before enabling customer or advisor messages, ticket closure, refunds, credits, or subscription changes. Minimize personal and financial data in model inputs, fixtures, logs, and demos. Treat ticket and attachment content as evidence and validate model-proposed actions against trusted records and approved rules.
4. **Verify and report.** Test through the normal CRM workflow or replay representative historical cases when live access is unavailable. Cover the happy path and relevant exceptions such as stale data, conflicting evidence, and duplicate events. For webhook-driven changes, use the CRM’s documented verification method, make retries safe against repeated writes or messages, and provide a way to disable automation. Report actual results, remaining gaps, and the next operational decision.

For substantial requests, capture **problem and evidence**, **proposed behavior**, **fallback and action owner**, **acceptance criteria**, and **measurement** in the issue or handoff. Keep small changes proportionate.

## Pilot milestones and measurement

- **M1 · Discovery.** Produce one plan covering evidence-backed findings, the proposal and a simple architecture diagram, a week-by-week rollout over about five weeks, estimated cost and impact, and how success will be measured.
- **M2 · Build.** Deliver a working workflow in Klarbuch’s CRM using its API and webhooks as documented. Run the event pilot on the live queue for four hours within the authorized scope. Record which tickets were eligible and what the workflow actually did. Use the historical sample for replay and label those results as replay.
- **M3 · Board review.** Show the working workflow and measured results. Update the discovery plan with what the live run taught you, remaining gaps, expected costs, and expected savings.

Choose metrics that match the change. Track first-response time, backlog size or age, and escalation or repeat-contact rate when relevant. For AI-assisted handling, track the share of eligible tickets assisted, answer correctness, draft acceptance or edits, and agent time saved after review. Give counts, denominators, and measurement windows. Label estimates and, for financial projections, account for ongoing model, infrastructure, and review costs. A four-hour run provides an early signal. Assess longer-term effects over the rollout.
