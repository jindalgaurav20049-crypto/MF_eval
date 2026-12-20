#!/usr/bin/env python3
"""
check_history_quality.py — a read-only review of the price history we hold.

For every fund with loaded history it reports:
  - unit changes (a 10x/100x/1000x jump that stays): rescaled automatically when the API reads prices
  - data errors (a 10x/100x/1000x jump that reverts): ignored automatically
  - any remaining one-day move bigger than 40%: kept as real, worth a human look
    (a credit event or merger can cause one)

It changes nothing.

Usage (from the repo root, with the apps/api virtual environment active):
    python scripts/check_history_quality.py
    python scripts/check_history_quality.py --category "Debt Liquid"
    python scripts/check_history_quality.py --limit 200
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

API_APP_ROOT = Path(__file__).resolve().parents[1] / "apps" / "api"
sys.path.insert(0, str(API_APP_ROOT))

from app.db.base import SessionLocal  # noqa: E402
from app.db.models import Scheme  # noqa: E402
from app.services.fund_metrics import load_nav_series_with_notes  # noqa: E402

BIG_MOVE = 0.40


def main() -> None:
    parser = argparse.ArgumentParser(description="Review price history quality (read-only).")
    parser.add_argument("--category", help="only this category label")
    parser.add_argument("--limit", type=int, help="only the first N funds")
    args = parser.parse_args()

    with SessionLocal() as db:
        query = db.query(Scheme.id, Scheme.amfi_scheme_code, Scheme.scheme_name).filter(
            Scheme.history_status == "loaded"
        )
        if args.category:
            query = query.filter(Scheme.sebi_category == args.category)
        funds = query.order_by(Scheme.amfi_scheme_code).all()
        if args.limit:
            funds = funds[: args.limit]

        unit_changes: list[tuple[str, str, str]] = []
        data_errors: list[tuple[str, str, str]] = []
        big_moves: list[tuple[str, str, str]] = []
        for number, (scheme_id, code, name) in enumerate(funds, start=1):
            series, notes = load_nav_series_with_notes(db, scheme_id)
            for note in notes:
                bucket = data_errors if "data errors" in note else unit_changes
                bucket.append((code, name, note))
            for before, after in zip(series, series[1:]):
                change = after.nav / before.nav - 1
                if abs(change) > BIG_MOVE:
                    big_moves.append((code, name, f"{after.nav_date}: {change * 100:+.1f}%"))
            if number % 500 == 0:
                print(f"  checked {number:,} of {len(funds):,} funds...")

    print(f"\nFunds checked: {len(funds):,}")
    print(f"  with a unit change (rescaled automatically) : {len({c for c, _, _ in unit_changes}):,}")
    print(f"  with data errors (ignored automatically)    : {len({c for c, _, _ in data_errors}):,}")
    print(f"  with a remaining move over {BIG_MOVE:.0%} in one day : {len({c for c, _, _ in big_moves}):,}")
    for title, rows in (
        ("Remaining big one-day moves (kept as real, please review)", big_moves),
        ("Data errors ignored", data_errors),
        ("Unit changes rescaled", unit_changes),
    ):
        if rows:
            print(f"\n{title} (first 15):")
            for code, name, detail in rows[:15]:
                print(f"  {code}  {name[:55]:<55}  {detail[:70]}")


if __name__ == "__main__":
    main()
