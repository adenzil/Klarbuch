# Klarbuch Live Triage

A Python 3.11+ webhook service for the [discovery plan](../analysis/discovery-plan.md). The Vercel AI Gateway classifies a redacted subject and opening message with a strict intent schema. The app answers from the approved FAQ (`faq.json`, written from [the FAQ](../analysis/faq.md)) and trusted records, and answers advisor prices from the customer's advisor's price-list pages after checking the amount, the net or gross basis and "on request" against the cited page. Customer follow-ups always get a reply, a close or an escalation. Unclear or sensitive tickets go to Klarbuch support with the reason, the facts found and the next action in the escalation. The changes follow the [fix plan](../analysis/fix-plan.md).

## Run the app

Run from the repository root. Local mode uses SQLite and the existing read-only `price_rag` search. Build its index separately if needed. See [index setup](../price_rag/README.md).

```sh
export QUEUE=https://weekend-alpha.fdeskool.com
export TEAM_ID=tm_...                   # Team dashboard identifier
export CRM_API_KEY=...                   # Team bearer key
export CRM_WEBHOOK_SECRET=...            # Team webhook signing secret
export AI_GATEWAY_API_KEY=...            # Or VERCEL_OIDC_TOKEN
export TRIAGE_DASHBOARD_PASSWORD=...    # Basic Auth username is support
export POSTHOG_PROJECT_TOKEN=...         # Optional PostHog project token
python3 -m app
```

- The service listens on `127.0.0.1:8000` by default. Put it behind an HTTPS ingress and register `POST /webhook` in the team dashboard. `GET /healthz` checks queue storage. Open `/analytics` for the protected priority worklist, backlog age, in-progress events, proposed drafts, citations and reply counts.
- With `TEAM_ID`, the local queue uses `.triage/<TEAM_ID>.sqlite3`. Without it, it uses `.triage/queue.sqlite3`. Set `TRIAGE_DB` for a different file. Use a fresh queue for a new exercise run that reuses ticket IDs. Vercel supplies inference. Deploy the webhook and worker processes on an always-on host.
- `QUEUE` selects the workshop API origin. The existing `CRM_BASE_URL` setting takes precedence when present. The team ID scopes the default local queue, while `CRM_API_KEY` and `CRM_WEBHOOK_SECRET` authenticate API requests and webhook deliveries. `CRM_POLL_SECONDS` defaults to 30. Set it to 0 to disable polling. `AI_GATEWAY_MODEL` defaults to `openai/gpt-4.1-mini`. `SNAPSHOT_DB`, `PRICE_RAG_DB`, and `ADVISOR_PDF_DIR` can override the local data paths.
- Shadow mode is the default when no write switch is set, so a local run never writes to the CRM by accident. For the pilot run the agent acts alone (fix plan, decision 1): enable the write switches below. Shadow mode processes new events, records proposals, and can use draft FAQs for review. It records the disposition of shadow events without replaying them when write switches are enabled. Enable `CRM_ENABLE_REPLY=1` and `CRM_ENABLE_ESCALATE=1` only for the authorized environment. Handoffs are escalated directly with no acknowledgment reply to the customer; `CRM_ENABLE_ACK` and `CRM_ACK_CHANNELS` no longer send anything. Explicitly enable `CRM_ENABLE_CLOSE=1` if customer-confirmed closure is in scope.
- CRM replies and escalations are tested as CRM actions. Before enabling escalation outside the sandbox, verify that agents monitor the resulting escalations. The workshop API exposes escalation without a named queue or assignee field. The duty lead uses the priority-sorted worklist to assign an agent.

## Run independent webhook and worker replicas

Set the same `TRIAGE_QUEUE_DSN` on each process for a given team. Use a dedicated PostgreSQL database or schema on that connection. Install the PostgreSQL driver with `python3 -m pip install -r app/requirements.txt`.

```sh
python3 -m app --role web --host 0.0.0.0
python3 -m app --role poller
python3 -m app --role worker --workers 8
```

Place the webhook signing secret on web replicas, the CRM key on pollers and workers, and the Vercel key on workers. Run the worker command on additional hosts or in additional processes with the same queue DSN and write switches. The default `all` role starts the web server, a poller and four workers when configured for local development. PostgreSQL uses a connection pool per process. Set `TRIAGE_DB_POOL_SIZE` to fit the database connection budget. Use SQLite on a single host with local storage.

Webhook intake verifies the signature and commits one deduplicated queue insert before returning 200. The endpoint is independent of agent availability and provider latency. Workers claim separate tickets concurrently. Events already in the queue for the same ticket run in sequence, including retries. If an agent disappears, another can reclaim its ticket after a 90-second lease. CRM actions keep the same payload and idempotency key across retries. The poller has a shared reservation and commits each recovered event page with its cursor.

Use webhook latency, oldest pending age, PostHog queue wait, and measured CRM and model latency to size workers. At 200 tickets per minute, a six-second processing time needs about 20 active worker slots before allowing for retries or headroom. Use the database and provider quotas when adding replicas.

## Workshop API checks

- The signed body is the raw POST body. The service uses the documented timestamp and HMAC format and deduplicates by stable event ID. Queue outages return a retryable non-2xx response.
- The poller reads `/events` with `after` and a page size of 500 and advances to the documented `next_after`. Ticket reads use the latest thread. Record lookups use the team bearer token and a single company filter.
- The outbox sends `reply`, `escalate` or `close` using the required `Idempotency-Key` of at most 200 characters. It checks the returned ticket, action ID and status. Changed tickets are held for review.

[Workshop API reference](https://weekend-alpha.fdeskool.com/llms.txt) · [CRM OpenAPI](https://weekend-alpha.fdeskool.com/openapi.json) · [Vercel structured output](https://vercel.com/docs/ai-gateway/sdks-and-apis/openai-chat-completions/structured-outputs)

## Ask historical support questions

Support agents can use the snapshot to prepare an answer for review. Run from the repository root with `AI_GATEWAY_API_KEY` or `VERCEL_OIDC_TOKEN` configured as above. For company records, pass the company ID verified in the CRM. Keep customer names, contact details and bank details out of the question.

```sh
python3 -m app.snapshot_qa "How many users were included in the Business plan?"
python3 -m app.snapshot_qa --company-id '<verified-company-id>' "Who is my tax advisor?"
python3 -m app.snapshot_qa --company-id '<verified-company-id>' \
  "Which invoices were issued in August 2025, and which were from the advisor?"
```

| Tool | Evidence |
| --- | --- |
| `list_plans` | Historical catalog prices, limits and features |
| `get_subscription` | Subscription and plan on a date, the date the state is recorded through, the derived next renewal date and the latest Klarbuch invoice |
| `list_invoices` | Invoice issuer, billing period, due date, and net, VAT and gross amounts |
| `get_invoice_activity` | An invoice with its lines, linked payments and refund history, with an optional date cutoff |
| `list_credits` | Recorded credit dates, percentages and duration |
| `get_tax_advisor` | The company's advisor with title, firm, city, email, phone and languages, the services on active contracts, and whether the contracts confirm the assignment |
| `get_advisor_contracts` | Advisor per service on a date, with each advisor's contact details |
| `list_addon_orders` | Services ordered from the advisor: order, due and delivery dates, status (delivered, overdue, open), prepaid flag, price and advisor contact |
| `list_advisor_requests` | All of the company's earlier advisor requests, whether an answer was recorded and how many days it took |

`SnapshotTools.definitions()` supplies the AI Gateway tool schemas and `SnapshotTools.execute()` runs the named query. Each lookup opens SQLite read-only and uses bound arguments. The operator fixes the company before the model runs. Without a company, the model can only use the plan catalog. Lists show up to 20 records and flag when more exist. For subscription lookups, the latest observed invoice issue or subscription start date bounds the available history. The command returns a draft and the tools and tables consulted. If every lookup is empty, it returns a review reason. For missing or conflicting evidence, support checks the CRM or confirms with the advisor. Use the CRM for current account state and the approved policy for actions.

The CRM records API exposes advisor contracts. Support should confirm the current primary assignment when using the historical name. [Workshop API reference](https://weekend-alpha.fdeskool.com/llms.txt)

The CRM worker uses these tools for eligible handoffs. It binds the company and date from the ticket and passes its own records, so rows the CRM releases live (subscriptions, advisor contracts, add-on orders, invoices, invoice items, payments) are merged over the snapshot. It limits the tools to the reason for the handoff (advisor, price and order reasons included; for unclear, unapproved-FAQ and non-English tickets the classifier intent picks the tools), and shows any draft in the protected worklist under **Draft or evidence**. Support confirms the facts before replying. Set `TRIAGE_SNAPSHOT_DRAFTS=0` to disable draft generation in the worker.

The snapshot includes 10,644 invoices issued between January 1 and September 14, 2025, across both issuers and all companies. The discovery plan found 53 inconsistent or incorrect answers in its 256 billing answers reviewed. For a support review pilot, compare handling time and factual correctness against manual lookup on the same historical questions. Over the first week, aim for 90% factual correctness and a 20% reduction in median evidence lookup time, including review. Track incomplete-evidence cases separately.

## Maintain the FAQ and advisor catalog

- **FAQ.** Use the recurring intents and gaps in Live Triage to propose new articles. Verify each answer against the product or policy source, test any navigation steps, and have Support Operations approve the article. Edit `faq.json` or point `FAQ_PATH` at the reviewed catalog. Each entry needs an ID, title, intent, kind, source and status. Kinds: `static` (fixed `answer`, where `{company_id}` is replaced with the customer's company ID), `seat_limit`, `plan_details`, `cancellation`, `invoice`, `invoice_due`, `payment_reminder` and `two_debits` (answers built from the customer's records). Add a verified HTTPS `public_url` when available and effective dates for time-bound terms. The entries are approved for the pilot run (fix plan, decision 2). The worker loads the catalog at startup.
- **Advisor PDFs.** The catalog ships 16 identity-reviewed seeds from the matching review. Identity review does not approve validity dates or fee terms. Generate a review list from indexed first pages and the historical advisor directory. The command outputs candidates and corroborating signals, keeps competing versions, and flags uncertain or OCR pages for comparison with the rendered originals.

```sh
python3 -m app.catalog > /tmp/klarbuch-advisor-review.json
```

Review the matches and set `review_status` to `identity_reviewed` or `approved` after confirming the advisor, original PDF and SHA-256, document type and `valid_from`. `valid_until` can stay empty: a list then holds until the same advisor's next list, so the agent uses the list with the latest `valid_from` on or before the ticket date. This rule is only safe when the catalog holds every list of the advisor; otherwise an older list can be used. Supply the reviewed catalog through `ADVISOR_CATALOG_PATH`. You can pass the same catalog through `--existing` on later proposal runs to carry forward unchanged identities and approvals. If a document changes, review the new hash. For a price question, the agent retrieves the pages of the customer's advisor's current list, the LLM answers from those pages only (fix plan, decision 3), and the code checks that the amount is on the cited page, that the document states net or gross the same way, and that the line does not say "on request". Any failed check escalates the ticket with the pages attached. Price questions about a past period or a negotiated price go to support.

## Evals and observability

```sh
python3 -m unittest app.test_triage -v
python3 -m app.evals
python3 -m app.evals --live-model
python3 -m app.evals --live-model --posthog
python3 -m app.replay                 # replay over snapshot.db with a rule-based stand-in classifier
python3 -m app.replay --live-model    # replay with the live model
```

To reproduce the queue load test, set `TRIAGE_TEST_POSTGRES_DSN` to an isolated test database with permission to create a temporary schema and run `python3 -m unittest app.test_queue_integration -v`. It starts an independent webhook process and two worker processes, checks ordering and lease recovery, and measures 200 signed requests per burst against a local mock CRM.

The offline suite uses synthetic tickets and fixed classifier results, so it measures routing rules and answer grounding. The live option runs the same synthetic prompts through Vercel. Use `--cases` for additional de-identified holdout cases. The JSON rows use the order `[case_id, subject, description, [intent, topic, confidence, ambiguous, optional_language, optional_service], expected_outcome, expected_excerpt, optional_company]`. The evals block draft FAQ entries, the same as the live run. `app.replay` runs the agent over the 3,633 snapshot tickets and labels its output as replay; it checks payment-reminder answers against the payments table and cancellation dates against the subscription record. A run fails below 95% correct or on any unexpected substantive answer. Neither mode writes to the CRM. The release gate in the discovery work calls for a larger, independently reviewed holdout before enabling replies.

PostHog defaults to the EU ingest host. Set `POSTHOG_HOST` for a different region. The project receives model latency, token counts and error status through `$ai_generation`, plus `klarbuch_ticket_decision`, `klarbuch_crm_action`, `klarbuch_job_retry`, `klarbuch_poll_error` and optionally `klarbuch_eval_run`. These events use anonymous identifiers and omit ticket IDs, prompts, model responses, contact details, amounts and source text. Compare CRM actions with state `sent` or `reconciled` for actual reply counts. Use the SQLite worklist for ticket-level review.

[PostHog capture](https://posthog.com/docs/product-analytics/capture-events) · [PostHog AI Observability](https://posthog.com/docs/ai-observability/installation/manual-capture)
