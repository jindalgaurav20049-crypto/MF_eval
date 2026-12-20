"""Test setup: a separate Postgres database with a small, known set of funds.

Tests never touch the live `fundlens` database. They use `<live name>_test`
(or TEST_DATABASE_URL), which is created on first use and emptied afterwards.
Postgres must be running, same as for development.
"""

from __future__ import annotations

import os
import random
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session, sessionmaker

from app.config import settings
from app.db.base import Base, get_db
from app.db.models import AMC, NAVHistoryDaily, Scheme
from app.main import app
from app.services.daily_refresh import get_today

END_DATE = date(2025, 6, 30)
START_DATE = date(2019, 1, 1)


def _test_database_url():
    explicit = os.environ.get("TEST_DATABASE_URL")
    url = make_url(explicit or settings.database_url)
    if not explicit:
        url = url.set(database=f"{url.database}_test")
    # Safety: tests drop tables, so refuse to run against anything not named *_test.
    if not (url.database or "").endswith("_test"):
        raise RuntimeError(f"Refusing to run tests against database {url.database!r}")
    return url


def _ensure_database_exists(url) -> None:
    admin = create_engine(url.set(database="postgres"), isolation_level="AUTOCOMMIT")
    with admin.connect() as conn:
        exists = conn.execute(
            text("SELECT 1 FROM pg_database WHERE datname = :n"), {"n": url.database}
        ).scalar()
        if not exists:
            conn.execute(text(f'CREATE DATABASE "{url.database}"'))
    admin.dispose()


def _business_days(start: date, end: date) -> list[date]:
    days, d = [], start
    while d <= end:
        if d.weekday() < 5:
            days.append(d)
        d += timedelta(days=1)
    return days


def _nav_walk(days: list[date], seed: int, drift: float, vol: float) -> list[float]:
    rng = random.Random(seed)
    nav, out = 100.0, []
    for _ in days:
        nav *= 1 + rng.gauss(drift, vol)
        out.append(round(nav, 4))
    return out


STALE_END_DATE = date(2025, 5, 2)  # one fund stops updating two months before the others
# "Today" for API tests: two days after the newest price, so most funds are fresh.
TEST_TODAY = date(2025, 7, 2)

REBASED = {"100006": (date(2022, 3, 15), 100)}  # fund code -> (unit change date, factor)
# A real, lasting one-day crash (a credit event, say): the NAV halves on this date and stays there.
CRASHED = {"100007": (date(2023, 3, 15), 0.5)}

# code, name, category, first date, seed, drift, vol[, last date]
FUNDS = [
    ("100001", "Test Large Cap Fund - Direct Plan - Growth", "Large Cap", START_DATE, 1, 0.0006, 0.009),
    ("100002", "Test Mid Cap Fund - Direct Plan - Growth", "Mid Cap", START_DATE, 2, 0.0008, 0.012),
    ("100003", "Test New Small Cap Fund - Direct Plan - Growth", "Small Cap",
     END_DATE - timedelta(days=140), 3, 0.0007, 0.013),
    ("100004", "Test Short Duration Debt Fund - Direct Plan - Growth", "Debt Short Duration",
     START_DATE, 4, 0.0002, 0.001),
    ("100005", "Test Lagging Fund - Direct Plan - Growth", "Flexi Cap",
     START_DATE, 7, 0.0005, 0.010, STALE_END_DATE),
    ("100006", "Test Rebased Liquid Fund - Direct Plan - Growth", "Debt Liquid",
     START_DATE, 8, 0.0002, 0.0003),
    ("100007", "Test Credit Event Fund - Direct Plan - Growth", "Debt Credit Risk",
     START_DATE, 9, 0.0002, 0.0004),
    # Proxy index funds. These codes are the real ones the benchmark mapping points at.
    ("120716", "Test Nifty 50 Index Fund - Direct", "Index Fund", START_DATE, 5, 0.0005, 0.008),
    ("153401", "Test Nifty Midcap 150 Index Fund - Direct", "Index Fund", START_DATE, 6, 0.0007, 0.011),
]


@pytest.fixture(scope="session")
def test_engine():
    url = _test_database_url()
    _ensure_database_exists(url)
    engine = create_engine(url)
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    with Session() as db:
        amc = AMC(amfi_code="test-mutual-fund", name="Test Mutual Fund")
        db.add(amc)
        db.flush()
        rows = []
        for code, name, category, first, seed, drift, vol, *rest in FUNDS:
            last = rest[0] if rest else END_DATE
            days = _business_days(first, last)
            scheme = Scheme(
                amfi_scheme_code=code,
                amc_id=amc.id,
                scheme_name=name,
                sebi_category=category,
                plan="Direct",
                is_active=True,
                latest_nav_date=days[-1],
            )
            db.add(scheme)
            db.flush()
            navs = _nav_walk(days, seed, drift, vol)
            if code in REBASED:  # a unit change: the NAV jumps by the factor and stays there
                when, factor = REBASED[code]
                navs = [round(n * factor, 4) if d >= when else n for d, n in zip(days, navs)]
            if code in CRASHED:
                when, factor = CRASHED[code]
                navs = [round(n * factor, 4) if d >= when else n for d, n in zip(days, navs)]
            for d, nav in zip(days, navs):
                rows.append({"scheme_id": scheme.id, "nav_date": d, "nav": nav})
        db.bulk_insert_mappings(NAVHistoryDaily, rows)
        db.commit()
    yield engine
    Base.metadata.drop_all(engine)
    engine.dispose()


@pytest.fixture()
def client(test_engine):
    Session = sessionmaker(bind=test_engine)

    def override_get_db():
        db = Session()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_today] = lambda: TEST_TODAY
    yield TestClient(app, raise_server_exceptions=False)
    app.dependency_overrides.clear()


@pytest.fixture()
def db(test_engine):
    """A session whose changes are rolled back, so a test leaves no trace in the test database."""
    connection = test_engine.connect()
    transaction = connection.begin()
    session = Session(bind=connection, join_transaction_mode="create_savepoint")
    yield session
    session.close()
    transaction.rollback()
    connection.close()
