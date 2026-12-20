"""Daily refresh: what it changes, what it refuses to change, and the freshness rules."""

from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest

from app.db.models import RefreshRun, Scheme
from app.services import daily_refresh
from app.services.daily_refresh import (
    describe_status,
    get_data_status,
    is_stale,
    run_daily_refresh,
)
from app.services.nav_history import FetchResult
from app.services.scheme_master import parse_navall, split_supported

SAMPLE = (Path(__file__).parent / "fixtures" / "navall_sample.txt").read_text(encoding="utf-8")
T1 = datetime(2026, 12, 10, 2, 0, tzinfo=timezone.utc)
T2 = T1 + timedelta(days=1)
T3 = T1 + timedelta(days=2)
SUPPORTED_CODES = [s.scheme_code for s in split_supported(parse_navall(SAMPLE))[0]]


def without(text: str, *codes: str) -> str:
    """The same AMFI file with the data lines for these funds removed."""
    return "\n".join(
        line for line in text.splitlines() if not any(line.startswith(f"{c};") for c in codes)
    )


def refresh(db, text=SAMPLE, at=T1, **kw):
    kw.setdefault("min_supported", 5)
    kw.setdefault("history_limit", 0)
    return run_daily_refresh(db, text=text, now=lambda: at, **kw)


class AnyFetcher:
    """Pretends the price API has history for every fund."""

    def fetch(self, codes):
        data = [{"date": f"2022-01-{day:02d}", "nav": 100 + day} for day in range(1, 29)]
        return FetchResult(payloads={code: {"data": data} for code in codes})


def scheme(db, code):
    return db.query(Scheme).filter_by(amfi_scheme_code=code).one()


# ── A normal run ──────────────────────────────────────────────────────────────


def test_first_run_creates_funds_and_records_what_it_did(db):
    run = refresh(db)
    assert run.status == "success"
    assert run.source_date == date(2026, 12, 9)
    assert run.schemes_created >= 14
    assert run.nav_rows_added >= 14
    assert run.finished_at is not None
    assert scheme(db, "120465").latest_nav_date == date(2026, 12, 9)
    assert db.query(RefreshRun).filter_by(id=run.id).one().status == "success"


def test_running_again_changes_nothing_but_keeps_a_record(db):
    first = refresh(db)
    second = refresh(db, at=T2)
    assert second.status == "success"
    assert second.id != first.id
    assert (second.schemes_created, second.nav_rows_added) == (0, 0)
    assert second.schemes_updated == first.schemes_created + first.schemes_updated


def test_a_newer_file_adds_one_new_price_per_fund(db):
    refresh(db)
    newer = SAMPLE.replace("09-Dec-2026", "10-Dec-2026")
    run = refresh(db, text=newer, at=T2)
    assert run.status == "success" and run.source_date == date(2026, 12, 10)
    assert run.nav_rows_added >= 14
    assert scheme(db, "120465").latest_nav_date == date(2026, 12, 10)


# ── Things it must refuse ─────────────────────────────────────────────────────


def test_a_changed_file_layout_fails_loudly_and_changes_nothing(db):
    run = refresh(db, text=SAMPLE.replace("Plan;Option;", "Option;Plan;", 1))
    assert run.status == "failed"
    assert "layout" in run.note
    assert db.query(Scheme).filter_by(amfi_scheme_code="120465").count() == 0


def test_a_file_with_far_too_few_funds_is_rejected(db):
    run = refresh(db, min_supported=1000)
    assert run.status == "failed"
    assert "only" in run.note and "Nothing was changed" in run.note
    assert db.query(Scheme).filter_by(amfi_scheme_code="120465").count() == 0


def test_a_download_failure_is_recorded(db):
    def broken():
        raise RuntimeError("no network")

    run = run_daily_refresh(db, download=broken, now=lambda: T1)
    assert run.status == "failed"
    assert "no network" in run.note


def test_an_older_file_than_the_data_we_hold_is_skipped(db):
    refresh(db)
    older = SAMPLE.replace("09-Dec-2026", "08-Dec-2026")
    run = refresh(db, text=older, at=T2)
    assert run.status == "skipped"
    assert "older" in run.note
    assert run.schemes_updated == 0 and run.nav_rows_added == 0


# ── Funds that leave AMFI's list ──────────────────────────────────────────────


def test_a_few_missing_funds_are_switched_off_and_come_back_when_listed_again(db):
    refresh(db)
    run = refresh(db, text=without(SAMPLE, "120465", "112277"), at=T2)
    assert run.status == "success" and run.schemes_deactivated == 2
    assert scheme(db, "120465").is_active is False
    assert scheme(db, "135762").is_active is True

    refresh(db, at=T3)  # AMFI lists them again
    assert scheme(db, "120465").is_active is True


def test_a_suspiciously_large_drop_switches_nothing_off(db):
    refresh(db)
    victims = [c for c in SUPPORTED_CODES if c != "120716"][:9]
    run = refresh(db, text=without(SAMPLE, *victims), at=T2)
    assert run.status == "success"
    assert run.schemes_deactivated == 0
    assert "none were switched off" in run.note
    assert all(scheme(db, code).is_active for code in victims)


def test_funds_never_confirmed_by_amfi_are_left_alone(db):
    refresh(db)
    # The seeded test funds were never in AMFI's file, so master_synced_at is empty.
    assert scheme(db, "100001").master_synced_at is None
    assert scheme(db, "100001").is_active is True


# ── New funds get history ─────────────────────────────────────────────────────


def test_history_is_loaded_for_a_limited_number_of_funds_without_any(db):
    run = refresh(db, history_limit=3, fetcher=AnyFetcher())
    assert run.status == "success"
    assert run.history_loaded == 3


def test_history_failures_are_noted_but_do_not_fail_the_refresh(db):
    class Failing:
        def fetch(self, codes):
            return FetchResult(failed={code: "timeout" for code in codes})

    run = refresh(db, history_limit=3, fetcher=Failing())
    assert run.status == "success"
    assert "3 failed" in run.note


def test_a_crash_in_the_history_step_keeps_the_price_counts(db, monkeypatch):
    def boom(*args, **kwargs):
        raise RuntimeError("history exploded")

    monkeypatch.setattr(daily_refresh, "pending_schemes", boom)
    run = refresh(db, history_limit=5)
    assert run.status == "success"
    assert "history step failed" in run.note
    assert run.schemes_created >= 14  # the counts survived the rollback


# ── Freshness rules ───────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "latest, today, expected",
    [
        (None, date(2026, 12, 16), True),  # no price at all
        (date(2026, 12, 16), date(2026, 12, 16), False),
        (date(2026, 12, 11), date(2026, 12, 16), False),  # exactly 5 days old
        (date(2026, 12, 10), date(2026, 12, 16), True),  # 6 days old
    ],
)
def test_is_stale(latest, today, expected):
    assert is_stale(latest, today) is expected


def test_status_messages():
    assert describe_status("fresh", date(2026, 12, 9)) == "Prices are up to date as of 9 Dec 2026."
    assert "may be out of date" in describe_status("stale", date(2026, 12, 9))
    assert describe_status("unknown", None) == "We have no price data yet."


def test_status_after_a_refresh_is_fresh_then_goes_stale_with_time(db):
    refresh(db)
    fresh = get_data_status(db, today=date(2026, 12, 10))
    assert fresh.status == "fresh" and fresh.data_as_of == date(2026, 12, 9)
    assert fresh.last_refresh_status == "success"
    assert fresh.last_refresh_at == T1
    assert fresh.stale_funds == 7  # the seeded 2025 test funds that AMFI's sample does not list

    stale = get_data_status(db, today=date(2026, 12, 20))
    assert stale.status == "stale"
    assert "may be out of date" in stale.message


def test_status_shows_a_failed_latest_run_but_keeps_the_last_good_time(db):
    refresh(db)
    refresh(db, text="Scheme Code;wrong", at=T2)
    status = get_data_status(db, today=date(2026, 12, 10))
    assert status.last_refresh_status == "failed"
    assert status.last_refresh_at == T1
