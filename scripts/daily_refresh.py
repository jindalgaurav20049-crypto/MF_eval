#!/usr/bin/env python3
"""
daily_refresh.py — the daily job that keeps prices current.

What one run does:
  1. Downloads AMFI's NAV file and checks it looks right (layout, enough funds, not older
     than the data we hold). If anything is off it changes NOTHING and says why.
  2. Adds the newest price for every supported fund and creates funds that are new.
  3. Switches off funds AMFI no longer lists (never more than a handful at a time).
  4. Loads price history for a few funds that have none yet.
  5. Writes a record of the run to the refresh_run table.

Safe to run several times a day. Exit code 0 means success (or a harmless skip), 1 means the run
failed, so a scheduler can alert you. See docs/operations.md for scheduling.

Usage (from the repo root, with the apps/api virtual environment active):
    python scripts/daily_refresh.py --status          # how fresh is our data?
    python scripts/daily_refresh.py --dry-run         # check the file, change nothing
    python scripts/daily_refresh.py                   # do the refresh
    python scripts/daily_refresh.py --no-history      # prices only
    python scripts/daily_refresh.py --file NAVAll.txt # use a saved copy of the file
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

API_APP_ROOT = Path(__file__).resolve().parents[1] / "apps" / "api"
sys.path.insert(0, str(API_APP_ROOT))

from app.db.base import SessionLocal  # noqa: E402
from app.db.models import Scheme  # noqa: E402
from app.services.daily_refresh import (  # noqa: E402
    MIN_SUPPORTED_FUNDS,
    get_data_status,
    run_daily_refresh,
    today_ist,
)
from app.services.nav_history import TIGZIG_NAV_URL, TigzigFetcher  # noqa: E402
from app.services.scheme_master import (  # noqa: E402
    download_navall,
    parse_navall,
    split_supported,
)


def print_status() -> None:
    with SessionLocal() as db:
        status = get_data_status(db, today_ist())
    print(status.message)
    print(f"  prices as of      : {status.data_as_of}")
    print(f"  last good refresh : {status.last_refresh_at}")
    print(f"  most recent run   : {status.last_refresh_status}")
    print(f"  active funds      : {status.active_funds:,}")
    print(f"  with history      : {status.funds_with_history:,}")
    print(f"  stale funds       : {status.stale_funds:,}")


def main() -> int:
    parser = argparse.ArgumentParser(description="Refresh prices from AMFI.")
    parser.add_argument("--status", action="store_true", help="show how fresh the data is and exit")
    parser.add_argument("--dry-run", action="store_true", help="check the file, change nothing")
    parser.add_argument("--file", type=Path, help="read this NAVAll.txt instead of downloading")
    parser.add_argument("--history-limit", type=int, default=50, help="new funds to load history for")
    parser.add_argument("--no-history", action="store_true", help="skip loading history")
    parser.add_argument("--api-url", default=TIGZIG_NAV_URL, help="override the history API address")
    args = parser.parse_args()

    if args.status:
        print_status()
        return 0

    try:
        text = args.file.read_text(encoding="utf-8") if args.file else download_navall()
    except RuntimeError as exc:
        print(f"FAILED: {exc}")
        return 1

    if args.dry_run:
        result = parse_navall(text)
        supported, excluded = split_supported(result)
        with SessionLocal() as db:
            known = {code for (code,) in db.query(Scheme.amfi_scheme_code)}
        print(f"File date            : {result.latest_nav_date}")
        print(f"Supported funds      : {len(supported):,} (need at least {MIN_SUPPORTED_FUNDS:,})")
        print(f"New funds to create  : {sum(1 for s in supported if s.scheme_code not in known):,}")
        print(f"Left out             : {sum(excluded.values()):,}")
        print("Dry run: nothing changed.")
        return 0

    fetcher = TigzigFetcher(url=args.api_url)
    with SessionLocal() as db:
        run = run_daily_refresh(
            db,
            text=text,
            history_limit=0 if args.no_history else args.history_limit,
            fetcher=fetcher,
        )
        print(f"Refresh {run.status.upper()} (run {run.id})")
        print(f"  file date           : {run.source_date}")
        print(f"  funds created       : {run.schemes_created:,}")
        print(f"  funds updated       : {run.schemes_updated:,}")
        print(f"  new prices added    : {run.nav_rows_added:,}")
        print(f"  funds switched off  : {run.schemes_deactivated:,}")
        print(f"  history loaded for  : {run.history_loaded:,} new funds")
        if run.note:
            print(f"  note                : {run.note}")
    return 1 if run.status == "failed" else 0


if __name__ == "__main__":
    sys.exit(main())
