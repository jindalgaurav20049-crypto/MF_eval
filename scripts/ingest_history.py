#!/usr/bin/env python3
"""
ingest_history.py — load price history for the supported funds (Day 7).

Run scripts/sync_scheme_master.py first: it creates the funds this script loads history for.

What it does:
  - Picks funds that have no history yet, most important categories first
    (the benchmark index funds, then Large/Flexi/Mid/Small Cap, ELSS, and so on).
  - Fetches history in small batches, in parallel, with retries. A batch that keeps
    failing is split up so one bad fund cannot block the others.
  - Cleans each fund's prices (drops invalid, duplicate and future rows and COUNTS them),
    flags suspicious one-day jumps, and stores the rest.
  - Saves progress after every batch. If you stop it, run it again and it resumes.
  - Records a status per fund: loaded, not_found, failed or too_short.

Usage (from the repo root, with the apps/api virtual environment active):
    python scripts/ingest_history.py --status              # how far along are we?
    python scripts/ingest_history.py --dry-run             # show the plan, fetch nothing
    python scripts/ingest_history.py --limit 50            # try the first 50 funds
    python scripts/ingest_history.py                       # everything pending (asks first)
    python scripts/ingest_history.py --retry-failed        # try the failures again
    python scripts/ingest_history.py --category "Mid Cap"  # one category
    python scripts/ingest_history.py --codes 120465,118778 # specific funds
"""

from __future__ import annotations

import argparse
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

API_APP_ROOT = Path(__file__).resolve().parents[1] / "apps" / "api"
sys.path.insert(0, str(API_APP_ROOT))

from app.db.base import SessionLocal  # noqa: E402
from app.services.nav_history import (  # noqa: E402
    TIGZIG_NAV_URL,
    TigzigFetcher,
    ingest_schemes,
    pending_schemes,
    status_summary,
)


def print_status() -> None:
    with SessionLocal() as db:
        rows = status_summary(db)
    totals: Counter = Counter()
    by_category: dict[str, Counter] = defaultdict(Counter)
    for category, status, count in rows:
        totals[status] += count
        by_category[category][status] += count
    print(f"Active funds: {sum(totals.values()):,}")
    for status, count in totals.most_common():
        print(f"  {count:>6,}  {status}")
    print("\nBy category (loaded / total):")
    ordered = sorted(by_category.items(), key=lambda kv: -sum(kv[1].values()))[:15]
    for category, counts in ordered:
        total = sum(counts.values())
        print(f"  {counts['loaded']:>5,} / {total:<5,}  {category}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Load price history for supported funds.")
    parser.add_argument("--status", action="store_true", help="show progress and exit")
    parser.add_argument("--dry-run", action="store_true", help="show the plan, fetch nothing")
    parser.add_argument("--limit", type=int, help="only the first N funds, in priority order")
    parser.add_argument("--category", help="only this category label, e.g. 'Mid Cap'")
    parser.add_argument("--codes", help="comma-separated scheme codes")
    parser.add_argument("--retry-failed", action="store_true", help="include failed/not found")
    parser.add_argument("--force", action="store_true", help="include loaded funds (adds new dates)")
    parser.add_argument("--chunk-size", type=int, default=6, help="funds per request (default 6)")
    parser.add_argument("--workers", type=int, default=3, help="parallel requests (default 3)")
    parser.add_argument("--api-url", default=TIGZIG_NAV_URL, help="override the data API address")
    parser.add_argument("--yes", action="store_true", help="do not ask for confirmation")
    args = parser.parse_args()

    if args.status:
        print_status()
        return

    codes = [c.strip() for c in args.codes.split(",")] if args.codes else None
    with SessionLocal(expire_on_commit=False) as db:
        schemes = pending_schemes(
            db,
            retry_failed=args.retry_failed,
            force=args.force,
            category=args.category,
            codes=codes,
            limit=args.limit,
        )
        if not schemes:
            print("Nothing to do: every selected fund already has a status. Try --status.")
            return

        categories = Counter(s.sebi_category or "Unknown" for s in schemes)
        batches = -(-len(schemes) // args.chunk_size)
        print(f"Funds to load: {len(schemes):,} in {batches:,} requests "
              f"({args.workers} at a time, {args.chunk_size} funds each)")
        print("Order of work:")
        for category in list(categories)[:8]:
            print(f"  {categories[category]:>5,}  {category}")
        print("First funds:")
        for scheme in schemes[:5]:
            print(f"  {scheme.amfi_scheme_code}  {scheme.scheme_name}")

        if args.dry_run:
            print("\nDry run: nothing fetched.")
            return
        if not args.yes:
            if not sys.stdin.isatty():
                raise SystemExit("Not a terminal: pass --yes to confirm.")
            if input("\nStart loading? [y/N] ").strip().lower() != "y":
                raise SystemExit("Cancelled. Nothing was fetched.")

        started = time.time()
        fetcher = TigzigFetcher(url=args.api_url)
        try:
            report = ingest_schemes(
                db, fetcher, schemes, chunk_size=args.chunk_size, workers=args.workers
            )
        except KeyboardInterrupt:
            db.rollback()
            raise SystemExit("\nStopped. Progress up to the last finished request is saved. "
                             "Run again to resume.") from None

    minutes = (time.time() - started) / 60
    print(f"\nDone in {minutes:.1f} minutes.")
    print(f"  loaded      : {report.loaded:,} funds, {report.rows_inserted:,} new price rows")
    print(f"  no data     : {len(report.not_found)}")
    print(f"  failed      : {len(report.failed)}")
    print(f"  too short   : {len(report.too_short)}")
    if any(report.dropped.values()):
        print(f"  rows dropped: {dict(report.dropped)}")
    if report.not_found:
        print(f"\nNo data from the API for: {', '.join(report.not_found[:30])}"
              f"{' ...' if len(report.not_found) > 30 else ''}")
    if report.failed:
        print("\nFailed (first 10), retry with --retry-failed:")
        for code, reason in list(report.failed.items())[:10]:
            print(f"  {code}: {reason}")
    if report.anomalies:
        print(f"\nFunds with suspicious one-day jumps ({len(report.anomalies)}), "
              "kept in the data, worth a look:")
        for code, notes in list(report.anomalies.items())[:10]:
            print(f"  {code}: {notes[0]}")
    print("\nCheck progress any time with: python scripts/ingest_history.py --status")


if __name__ == "__main__":
    main()
