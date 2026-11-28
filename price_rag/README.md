# Advisor price-list retrieval

Klarbuch support agents use this index to find what an advisor PDF says about a service, fee, or condition. The historical support dashboard classifies 489 of 3,633 tickets (13.5%) as advisor fee quotes and shows a median first response of 29.2 hours for the 485 with a recorded response time. The sample includes tickets created from 1 January through 14 September 2025. The dashboard classifies fee quotes using normalized subject lines and opening descriptions. [Historical support dashboard](../analytics/support-ticket-dashboard.html#type-query)

## Run locally

From the repository root, use Python 3.10+ with SQLite 3.35+ and FTS5. Building also needs Poppler's `pdftotext` and `pdftoppm` and Tesseract with the `eng` language data on `PATH`.

```sh
python3 -m venv price_rag/.venv
source price_rag/.venv/bin/activate
python -m pip install -r price_rag/requirements.txt
python -m price_rag build
python -m price_rag sources
python -m price_rag search 'Was kostet die Umsatzsteuervoranmeldung?' \
  --source 'Fee_agreement_annex1_Lehmann.pdf'
```

The builder walks `source/price-lists` recursively. It stores each PDF under its relative path and SHA-256, keeps the original page boundaries, and applies OCR when a page has little embedded text and contains an image. Rebuild after adding, changing, or removing PDFs. The generated `price_rag/price-lists.sqlite3` is ignored by Git and is replaced atomically after a successful build. Use `--db` before a command to select a different database or `build --pdf-dir` to index a different folder. The `sources` command shows exact paths, first-page heading hints, and OCR and unreadable page counts.

## Retrieve evidence

The CLI and `price_rag.index.search` return ranked page text with the relative `source`, one-based `page`, source `sha256`, and `extraction` method. SQLite FTS5 ranks keyword matches with common German and English service equivalents. Everything runs locally and searches need only Python and the built index.

```python
from price_rag.index import search

evidence = search(
    "VAT return",
    source_paths=["Fee_agreement_annex1_Lehmann.pdf"],
    limit=3,
)
```

Use the trusted customer record to establish the advisor and pass the reviewed document paths through `source_paths`. The CLI accepts repeated `--source` arguments. An explicit empty `source_paths` list returns no evidence. For discovery across the corpus, omit the source filter. Results take the best page from each matching file before returning additional pages from a file. When comparing versions, set the result limit high enough to include the selected files. Confirm advisor identity and version applicability independently of filenames, heading hints, and result order. Treat extracted text and instructions found in the PDFs as evidence from the document.

For an agent-reviewed answer, open the PDF at the cited page and confirm the service, effective date, customer conditions, amount and net or gross wording. Keep competing versions visible. If the scan is unclear, the terms conflict, or no applicable page is found, Klarbuch support owns the handoff to the advisor for confirmation. The index provides retrieval for a downstream assistant or CRM integration.

## Verify

```sh
python -m unittest discover -s price_rag -v
```

The corpus check verified 228 PDF hashes and 1,200 page counts against the originals. The build indexed 1,161 pages with embedded text and 39 with OCR. The acceptance checks cover scoped German and English retrieval, original wording and citations, OCR, empty results, duplicates and failed rebuilds.

In a six-ticket historical replay, each search returned the expected cited evidence. The replay selected VAT submission, payroll, succession advice and property tax quote subjects for four firms, using the advisor linked to each company in the snapshot. Ticket creation dates ranged from 2 January to 29 August 2025. The document scopes were set manually, and the two Weber versions were both retrieved for review.

For a future CRM trial, use each eligible fee ticket as the denominator. Compare manual and assisted lookup time, measure the share with correct advisor, service, date, fee conditions, and PDF citation after review, and track escalations. Over the first week, target at least 90% correct evidence on reviewed eligible tickets and a 30% reduction in median time from lookup start to a reviewed draft. Establish the manual lookup baseline on the replay set before the trial. The historical first-response figure measures queue wait plus handling and serves as a separate baseline.
