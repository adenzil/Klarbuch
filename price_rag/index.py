import hashlib
import os
import re
import sqlite3
import stat
import subprocess
import unicodedata
from collections.abc import Sequence
from contextlib import closing
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory


DEFAULT_PDFS = Path(__file__).resolve().parents[1] / "source" / "price-lists"
DEFAULT_DB = Path(__file__).with_name("price-lists.sqlite3")
APPLICATION_ID = 0x4B425052  # KBPR

SCHEMA = """
CREATE TABLE documents (
    source TEXT PRIMARY KEY,
    sha256 TEXT NOT NULL,
    heading_hint TEXT NOT NULL
);
CREATE TABLE pages (
    id INTEGER PRIMARY KEY,
    source TEXT NOT NULL REFERENCES documents(source),
    page INTEGER NOT NULL CHECK (page > 0),
    extraction TEXT NOT NULL CHECK (extraction IN ('pdf_text', 'ocr', 'unreadable')),
    text TEXT NOT NULL,
    UNIQUE (source, page)
);
CREATE VIRTUAL TABLE page_search USING fts5(
    body, source_hint, content='', tokenize='unicode61 remove_diacritics 2'
);
"""

# These equivalents help with English and German ticket language for common services.
SERVICE_TERMS = (
    ("vat return", "vat returns", "advance vat return", "vat advance return", "vat filing",
     "vat pre return", "ustva", "ust voranmeldung", "umsatzsteuervoranmeldung",
     "umsatzsteuer voranmeldung"),
    ("payroll", "salary accounting", "wage accounting", "salary processing", "lohnabrechnung",
     "lohnbuchhaltung", "gehaltsabrechnung"),
    ("annual statements", "annual financial statements", "year end accounts", "balance sheet",
     "jahresabschluss", "jahresabschlüsse", "bilanz"),
    ("eür", "euer", "cash basis profit statement", "profit determination",
     "einnahmen überschuss rechnung", "einnahmenüberschussrechnung"),
    ("bookkeeping", "ongoing accounting", "financial accounting", "laufende buchhaltung", "buchhaltung",
     "finanzbuchhaltung"),
    ("income tax return", "income tax incl annexes", "private tax return", "einkommensteuererklärung",
     "einkommensteuer"),
    ("cit trade tax returns", "corporate income tax", "corporate and trade tax returns",
     "corporate tax returns", "trade tax return", "körperschaftsteuer", "gewerbesteuer"),
    ("property tax return", "property tax declaration", "property tax value declaration",
     "grundsteuererklärung", "grundsteuer"),
    ("tax audit", "tax audits", "steuerprüfung", "betriebsprüfung"),
    ("cash book", "kassenbuch", "kassenbuchführung"),
    ("asset register", "fixed asset accounting", "anlagenbuchhaltung", "anlagenverzeichnis"),
    ("tax assessment objection", "objection to a tax assessment", "einspruch"),
    ("consultation hour", "planning advice", "tax consultation", "tax advice", "steuerberatung",
     "beratungsstunde"),
    ("succession planning", "succession advice", "nachfolgeberatung"),
    ("expense report", "travel expense report", "reisekostenabrechnung"),
    ("social security audit", "drv audit", "sozialversicherungsprüfung"),
)
QUESTION_WORDS = set("""
    a an and are at can cost costs could do does fee fees for how i in is it me much my of on
    or our pay price prices pricing the to what with would you your am bei das dem den der die
    ein eine für ich im ist kann kosten kostet mein meine mit und vom von was welche wie wird
""".split())


def _open_index(database: Path) -> sqlite3.Connection:
    if not database.is_file():
        raise FileNotFoundError(f"Price-list index not found: {database}")
    conn = sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True)
    try:
        if conn.execute("PRAGMA application_id").fetchone()[0] != APPLICATION_ID:
            raise ValueError(f"Not a price-list index: {database}")
    except (sqlite3.Error, ValueError):
        conn.close()
        raise
    conn.row_factory = sqlite3.Row
    return conn


def _ocr_page(pdf: bytes, number: int) -> str:
    image = subprocess.run(
        ["pdftoppm", "-f", str(number), "-l", str(number), "-r", "260", "-gray",
         "-png", "-singlefile", "-"],
        input=pdf, capture_output=True, timeout=90, check=True,
    ).stdout
    return subprocess.run(
        ["tesseract", "stdin", "stdout", "-l", "eng", "--dpi", "260"],
        input=image, capture_output=True, timeout=90, check=True,
        env={**os.environ, "OMP_THREAD_LIMIT": "1"},
    ).stdout.decode("utf-8").strip()


def _extract_text(pdf: bytes) -> list[str]:
    text = subprocess.run(
        ["pdftotext", "-layout", "-enc", "UTF-8", "-", "-"],
        input=pdf, capture_output=True, timeout=90, check=True,
    ).stdout.decode("utf-8").replace("\0", "")
    if not text.endswith("\f"):
        raise ValueError("Expected PDF page separators from pdftotext")
    return [page.strip() for page in text[:-1].split("\f")]


def build(pdf_dir: Path = DEFAULT_PDFS, database: Path = DEFAULT_DB) -> dict[str, int]:
    """Rebuild from the source directory and publish after all PDFs have been processed."""
    from pypdf import PdfReader
    from pypdf.errors import PdfReadError

    pdfs = sorted(p for p in pdf_dir.rglob("*") if p.suffix.lower() == ".pdf" and p.is_file())
    if not pdfs:
        raise ValueError(f"No PDFs found in {pdf_dir}")
    try:
        existing = database.lstat()
    except FileNotFoundError:
        existing = None
    if existing is not None:
        if not stat.S_ISREG(existing.st_mode):
            raise ValueError(f"Refusing to replace existing file: {database}")
        try:
            with closing(_open_index(database)):
                pass
        except (sqlite3.Error, ValueError) as error:
            raise ValueError(f"Refusing to replace existing file: {database}") from error

    counts = dict(documents=0, pages=0, pdf_text=0, ocr=0, unreadable=0)
    with TemporaryDirectory(prefix=".price-index-", dir=database.parent) as folder:
        staged = Path(folder) / "index.sqlite3"
        with closing(sqlite3.connect(staged)) as conn, conn:
            conn.execute(f"PRAGMA application_id = {APPLICATION_ID}")
            conn.execute("PRAGMA foreign_keys = ON")
            conn.executescript(SCHEMA)
            for path in pdfs:
                source = path.relative_to(pdf_dir).as_posix()
                pages = []
                try:
                    pdf = path.read_bytes()
                    pdf_pages = PdfReader(BytesIO(pdf)).pages
                    for number, (page, body) in enumerate(zip(pdf_pages, _extract_text(pdf), strict=True), 1):
                        extraction = "pdf_text"
                        # The corpus has image-only scans and sparse native title pages.
                        if len(body) < 80 and page.images:
                            scanned = _ocr_page(pdf, number)
                            if scanned:
                                body, extraction = scanned, "ocr"
                        if not any(char.isalnum() for char in body):
                            body, extraction = "", "unreadable"
                        pages.append((source, number, extraction, body))
                except (OSError, PdfReadError, subprocess.SubprocessError, ValueError) as error:
                    detail = getattr(error, "stderr", None)
                    if detail:
                        detail = detail.decode("utf-8", errors="replace").strip()
                    raise RuntimeError(f"{source}: {detail or error}") from error

                heading = next((line for line in pages[0][3].splitlines()
                                if line.strip() and "@" not in line), "") if pages else ""
                heading = re.sub(r"^\s*\w\s{2,}", "", heading).strip()[:160]
                conn.execute("INSERT INTO documents VALUES (?, ?, ?)",
                             (source, hashlib.sha256(pdf).hexdigest(), heading))
                source_hint = unicodedata.normalize("NFKC", f"{heading} {path.stem.replace('_', ' ')}")
                for entry in pages:
                    row = conn.execute("INSERT INTO pages(source, page, extraction, text) VALUES (?, ?, ?, ?)", entry)
                    _, _, extraction, body = entry
                    if body:
                        conn.execute("INSERT INTO page_search(rowid, body, source_hint) VALUES (?, ?, ?)",
                                     (row.lastrowid, unicodedata.normalize("NFKC", body), source_hint))
                    counts[extraction] += 1
                counts["pages"] += len(pages)
                counts["documents"] += 1
        if existing is None:
            os.link(staged, database)
        else:
            if not os.path.samestat(database.lstat(), existing):
                raise ValueError(f"Index path changed during build: {database}")
            os.replace(staged, database)
    return counts


def sources(database: Path = DEFAULT_DB) -> list[dict]:
    with closing(_open_index(database)) as conn:
        return [dict(row) for row in conn.execute("""
            SELECT d.source, d.sha256, d.heading_hint, count(p.id) AS pages,
                   count(*) FILTER (WHERE p.extraction = 'ocr') AS ocr_pages,
                   count(*) FILTER (WHERE p.extraction = 'unreadable') AS unreadable_pages
            FROM documents AS d LEFT JOIN pages AS p USING (source)
            GROUP BY d.source ORDER BY d.source
        """)]


def first_pages(database: Path = DEFAULT_DB) -> list[dict]:
    """Read original document identities and indexed first pages for catalog review."""
    with closing(_open_index(database)) as conn:
        return [dict(row) for row in conn.execute("""
            SELECT d.source, d.sha256, d.heading_hint, p.text, p.extraction
            FROM documents AS d LEFT JOIN pages AS p ON p.source = d.source AND p.page = 1
            ORDER BY d.source
        """)]


def _match_expression(query: str) -> str:
    tokens = re.findall(r"[^\W_]+", unicodedata.normalize("NFKC", query).lower())[:48]
    terms = [f'"{token}"' for token in dict.fromkeys(tokens) if token not in QUESTION_WORDS]
    if not terms:
        raise ValueError("Enter a service or other search terms")
    phrase = f" {' '.join(tokens)} "
    equivalents = [f'"{term}"' for group in SERVICE_TERMS
                   if any(f" {term} " in phrase for term in group) for term in group]
    if not equivalents:
        return " AND ".join(terms)
    service = f"body : ({' OR '.join(equivalents)})"
    # Require a service match in the page body, while using extra terms to improve ranking.
    return f"{service} AND ({service} OR {' OR '.join(terms)})"


def search(query: str, *, database: Path = DEFAULT_DB, source_paths: Sequence[str] | None = None,
           limit: int = 5) -> list[dict]:
    """Return candidate evidence with one-based PDF page numbers and source hashes."""
    if not 1 <= limit <= 100:
        raise ValueError("limit must be between 1 and 100")
    expression = _match_expression(query)
    if source_paths is not None and not source_paths:
        return []
    paths = source_paths or ()
    with closing(_open_index(database)) as conn:
        for path in paths:
            if conn.execute("SELECT 1 FROM documents WHERE source = ?", (path,)).fetchone() is None:
                raise ValueError(f"Unknown source: {path}")
        scope = f"AND p.source IN ({','.join('?' for _ in paths)})" if paths else ""
        rows = conn.execute(f"""
            WITH matches AS MATERIALIZED (
                SELECT p.id, p.source, p.page, bm25(page_search, 1.0, 3.0) AS score
                FROM page_search JOIN pages AS p ON p.id = page_search.rowid
                WHERE page_search MATCH ? {scope}
            )
            SELECT p.source, p.page, d.sha256, p.extraction, p.text
            FROM matches AS m JOIN pages AS p ON p.id = m.id
            JOIN documents AS d ON d.source = p.source
            ORDER BY row_number() OVER (PARTITION BY m.source ORDER BY m.score, m.page),
                     m.score, m.source, m.page
            LIMIT ?
        """, (expression, *paths, limit))
        return [dict(row) for row in rows]
