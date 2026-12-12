#!/usr/bin/env python3
"""
sync_scheme_master.py — load the list of supported funds from AMFI's official NAV file.

What it does:
  1. Downloads https://www.amfiindia.com/spages/NAVAll.txt (or reads --file).
  2. Keeps the v1 scope: open-ended, Direct or Regular plan, plain Growth option, active.
  3. Creates or updates fund houses and schemes, and adds each scheme's latest NAV.
  4. Prints a report, including how many funds were left out and why.

It does NOT load price history. That is the next step (scripts/ingest_nav_data.py today,
bulk ingestion on Day 7). It is safe to run again: nothing is duplicated, curated names and
categories of funds already in the database are kept, and existing NAV history is untouched.

Usage (from the repo root, with the apps/api virtual environment active):
    python scripts/sync_scheme_master.py --dry-run     # parse and report only
    python scripts/sync_scheme_master.py               # write to the database
    python scripts/sync_scheme_master.py --file NAVAll.txt
"""

from __future__ import annotations

import argparse
import sys
from collections import Counter
from pathlib import Path

import requests

API_APP_ROOT = Path(__file__).resolve().parents[1] / "apps" / "api"
sys.path.insert(0, str(API_APP_ROOT))

from app.db.base import SessionLocal  # noqa: E402
from app.services.scheme_master import (  # noqa: E402
    apply_scheme_master,
    normalize_category,
    parse_navall,
    split_supported,
)

AMFI_URLS = [
    "https://www.amfiindia.com/spages/NAVAll.txt",
    "https://portal.amfiindia.com/spages/NAVAll.txt",
]


def download_navall() -> str:
    last_error: Exception | None = None
    for url in AMFI_URLS:
        try:
            response = requests.get(url, timeout=90, headers={"User-Agent": "FundLens/0.1"})
            response.raise_for_status()
            # AMFI sends UTF-8 without saying so, and requests would guess Latin-1,
            # which turns apostrophes into garbage. Decode the bytes ourselves.
            text = response.content.decode("utf-8", errors="replace")
            if not text.lstrip().startswith("Scheme Code;"):
                raise ValueError("response does not look like the AMFI NAV file")
            print(f"Downloaded {len(text) / 1_000_000:.1f} MB from {url}")
            return text
        except Exception as exc:  # noqa: BLE001 — try the next address
            last_error = exc
            print(f"  could not use {url}: {exc}")
    raise SystemExit(f"Could not download the AMFI file: {last_error}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Sync the supported fund list from AMFI.")
    parser.add_argument("--file", type=Path, help="read this NAVAll.txt instead of downloading")
    parser.add_argument("--dry-run", action="store_true", help="parse and report, write nothing")
    args = parser.parse_args()

    text = args.file.read_text(encoding="utf-8") if args.file else download_navall()
    result = parse_navall(text)
    supported, excluded = split_supported(result)

    print(f"\nFile date (latest NAV): {result.latest_nav_date}")
    print(f"Rows in file: {len(result.schemes) + result.malformed_lines:,}"
          f"  (unreadable rows: {result.malformed_lines})")
    print(f"Supported funds: {len(supported):,}")
    print("Left out:")
    for reason, count in excluded.most_common():
        print(f"  {count:>7,}  {reason}")

    plans = Counter(s.plan for s in supported)
    print(f"By plan: {dict(plans)}")
    categories = Counter(normalize_category(s.category_raw)[0] for s in supported)
    print("Largest categories:")
    for label, count in categories.most_common(12):
        print(f"  {count:>5,}  {label}")
    unknown = categories.get("Unknown", 0)
    if unknown:
        print(f"WARNING: {unknown} supported funds have no category")

    if args.dry_run:
        print("\nDry run: nothing written.")
        return

    with SessionLocal() as db:
        report = apply_scheme_master(db, supported)

    print("\nWritten to the database:")
    print(f"  fund houses created : {report.amcs_created}")
    print(f"  schemes created     : {report.schemes_created}")
    print(f"  schemes updated     : {report.schemes_updated}")
    print(f"  latest NAV rows added: {report.nav_rows_added}")
    if report.category_differences:
        print(f"\nCategory labels differ from AMFI for {len(report.category_differences)} funds "
              "(kept as they are):")
        for code, kept, amfi in report.category_differences[:20]:
            print(f"  {code}: kept '{kept}', AMFI says '{amfi}'")
    print("\nNext: load price history for these funds (Day 7).")


if __name__ == "__main__":
    main()
