import argparse
import json
import sqlite3
import subprocess
from pathlib import Path

from .index import DEFAULT_DB, DEFAULT_PDFS, build, search, sources


def main():
    parser = argparse.ArgumentParser(description="Build or query the advisor PDF index.")
    parser.add_argument("--db", type=Path, default=DEFAULT_DB)
    commands = parser.add_subparsers(dest="command", required=True)
    build_command = commands.add_parser("build", help="Rebuild the index from PDFs")
    build_command.add_argument("--pdf-dir", type=Path, default=DEFAULT_PDFS)
    commands.add_parser("sources", help="List PDFs and per-document OCR coverage")
    search_command = commands.add_parser("search", help="Retrieve cited page text as JSON")
    search_command.add_argument("query")
    search_command.add_argument("--source", action="append", help="Exact relative PDF path; repeat to allow multiple")
    search_command.add_argument("--limit", type=int, default=5)

    args = parser.parse_args()
    try:
        if args.command == "build":
            result = build(args.pdf_dir, args.db)
        elif args.command == "sources":
            result = sources(args.db)
        else:
            result = search(args.query, database=args.db, source_paths=args.source, limit=args.limit)
    except (OSError, RuntimeError, ValueError, sqlite3.Error, subprocess.SubprocessError) as error:
        parser.exit(1, f"price_rag: {error}\n")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
