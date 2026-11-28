import argparse
import json
import re
import sqlite3
import unicodedata
from contextlib import closing
from datetime import date
from difflib import SequenceMatcher
from pathlib import Path

from price_rag.index import DEFAULT_DB, first_pages


ROOT = Path(__file__).resolve().parents[1]
SEED = Path(__file__).with_name("advisor_documents.json")
SAFE_HASH = re.compile(r"[a-f0-9]{64}")
DOCUMENT_TYPES = ("fee_schedule", "fee_agreement", "newsletter", "unknown")


def normalized(value):
    value = unicodedata.normalize("NFKD", (value or "").casefold())
    value = "".join(char for char in value if not unicodedata.combining(char))
    return re.sub(r"[^a-z0-9 ]+", " ", re.sub(r"([aou])e", r"\1", value)).strip()


def dates(text, selectors):
    values = set()
    for stamp in re.findall(selectors + r"\s*[:–—-]?\s*(\d{4}-\d{2}-\d{2}|\d{1,2}\.\d{1,2}\.\d{4})", text, re.I):
        try:
            if "." in stamp:
                day, month, year = map(int, stamp.split("."))
                values.add(date(year, month, day).isoformat())
            else:
                values.add(date.fromisoformat(stamp).isoformat())
        except ValueError:
            continue
    return next(iter(values)) if len(values) == 1 else None


def document_meta(source, text):
    description = (source + "\n" + text[:1200]).lower()
    if re.search("annex|fee agreement|honorarvereinbarung|fee_agreement", description):
        kind = "fee_agreement"
    elif re.search("newsletter|client_newsletter|mandantenbrief", description):
        kind = "newsletter"
    elif re.search(r"price[ _-]?list|pricelist|fee[ _-]?schedule|services and prices|preisliste", description):
        kind = "fee_schedule"
    else:
        kind = "unknown"
    return {"document_type": kind, "valid_from": dates(text, r"(?:valid from|effective from|gültig ab)"),
            "valid_until": dates(text, r"(?:valid until|effective until|gültig bis)")}


def candidates(source, header, advisors):
    flat = normalized(header).replace(" ", "")
    filename = normalized(source).replace(" ", "")
    words = normalized(header).split()
    email = set(re.findall(r"[\w.+%-]+@[\w.-]+\.[a-z]{2,}", header.casefold()))
    phones = [re.sub(r"\D", "", number) for number in re.findall(r"(?:\+|0)\d[\d ()/-]{7,}\d", header)]
    ranked = []
    for advisor in advisors:
        name = normalized(advisor["name"]).replace(" ", "")
        firm = normalized(advisor["firm"]).replace(" ", "")
        city = normalized(advisor["city"]).replace(" ", "")
        signals = {}
        if city and city in flat:
            signals["city"] = 3
        if len(firm) >= 5 and firm in flat:
            signals["firm"] = 3
        if advisor["email"] and advisor["email"].casefold() in email:
            signals["email"] = 3
        phone = re.sub(r"\D", "", advisor["phone"] or "")
        if len(phone) >= 9 and any(number.endswith(phone[-9:]) for number in phones):
            signals["phone"] = 2
        if len(name) >= 6 and name in flat:
            signals["name"] = 5
        elif len(name) >= 8 and signals:
            windows = ("".join(words[i:i+n]) for n in (2, 3) for i in range(len(words)-n+1))
            if any(abs(len(word)-len(name)) <= 3 and SequenceMatcher(None, name, word).ratio() >= .80
                   for word in windows):
                signals["ocr_name_candidate"] = 2
        if not signals:
            continue
        if (name and name in filename) or (len(firm) >= 5 and firm in filename):
            signals["filename_hint"] = 1
        if "name" in signals and "city" in signals:
            signals["name_and_city"] = 4
        ranked.append({"advisor_id": advisor["advisor_id"], "score": sum(signals.values()),
                       "signals": sorted(signals)})
    return sorted(ranked, key=lambda row: (-row["score"], row["advisor_id"]))


def propose(snapshot, index, existing):
    with closing(sqlite3.connect(snapshot.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        advisors = list(db.execute("SELECT advisor_id,name,firm,city,email,phone FROM advisors"))
    known = {(row["source"], row["sha256"]): row for row in existing}
    for page in first_pages(index):
        source, digest = page["source"], page["sha256"]
        text = page["text"] or ""
        preserved = known.get((source, digest), {})
        matches = candidates(source, text[:1600], advisors)
        lead = matches[0] if matches and (len(matches) == 1 or matches[0]["score"] > matches[1]["score"]) else None
        yield {"source": source, "sha256": digest, **document_meta(source, text),
               "advisor_id": None, "review_status": "unreviewed", **preserved,
               "proposed_advisor_id": lead["advisor_id"] if lead and lead["score"] >= 5 else None,
               "candidates": matches,
               "inspect_original": page["extraction"] != "pdf_text" or not lead or lead["score"] < 7}


def load_catalog(path):
    rows = json.loads(path.read_text())
    if not isinstance(rows, list):
        raise ValueError("Advisor catalog must be a JSON array")
    for row in rows:
        status = row["review_status"]
        if status not in ("unreviewed", "identity_reviewed", "approved", "rejected"):
            raise ValueError("Invalid advisor catalog review status")
        if not SAFE_HASH.fullmatch(row["sha256"]) or row["document_type"] not in DOCUMENT_TYPES:
            raise ValueError("Invalid advisor catalog hash or document type")
        if Path(row["source"]).is_absolute() or ".." in Path(row["source"]).parts:
            raise ValueError("Advisor PDF paths must be relative to the original directory")
        for key in ("valid_from", "valid_until"):
            if row.get(key) is not None:
                date.fromisoformat(row[key])
        if status == "approved":
            # An empty valid_until means the list holds until the same advisor's next list.
            if not row.get("advisor_id") or not row.get("valid_from") or (
                    row.get("valid_until") and row["valid_from"] > row["valid_until"]):
                raise ValueError("Approved PDFs need an advisor and a start date")
    return rows


def main():
    parser = argparse.ArgumentParser(description="Propose advisor PDF matches for manual review")
    parser.add_argument("--snapshot", default=ROOT / "source" / "snapshot.db", type=Path)
    parser.add_argument("--index", default=DEFAULT_DB, type=Path)
    parser.add_argument("--existing", default=SEED, type=Path)
    args = parser.parse_args()
    print(json.dumps(list(propose(args.snapshot, args.index, load_catalog(args.existing))),
                     ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
