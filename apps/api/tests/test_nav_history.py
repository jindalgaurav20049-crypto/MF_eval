"""Price history loading: parsing, storing, fetching with retries, and the resumable run."""

from datetime import date, timedelta
from decimal import Decimal

import pytest
import requests

from app.db.models import AMC, NAVHistoryDaily, Scheme
from app.services.nav_history import (
    FAILED,
    INSERT_CHUNK,
    LOADED,
    NOT_FOUND,
    TOO_SHORT,
    FetchResult,
    TigzigFetcher,
    ingest_schemes,
    parse_history,
    pending_schemes,
    status_summary,
    store_history,
)

TODAY = date(2026, 12, 14)


def rows(*pairs):
    return {"data": [{"date": d, "nav": n} for d, n in pairs]}


# ── parse_history ─────────────────────────────────────────────────────────────


def test_parses_iso_and_day_first_dates_and_sorts_oldest_first():
    parsed = parse_history(
        rows(("2024-03-02", 12.5), ("01-03-2024", "12.25"), ("2024-03-03T00:00:00", 13)), TODAY
    )
    assert parsed.points == [
        (date(2024, 3, 1), Decimal("12.2500")),
        (date(2024, 3, 2), Decimal("12.5000")),
        (date(2024, 3, 3), Decimal("13.0000")),
    ]
    assert parsed.invalid_rows == 0


def test_nav_is_rounded_to_four_places():
    parsed = parse_history(rows(("2024-03-01", "10.123456")), TODAY)
    assert parsed.points[0][1] == Decimal("10.1235")


def test_invalid_rows_are_counted_not_hidden():
    parsed = parse_history(
        rows(
            ("2024-03-01", 10),
            ("2024-03-02", 0),
            ("2024-03-03", -5),
            ("2024-03-04", "abc"),
            ("2024-03-05", None),
            ("not a date", 10),
            ("2024-03-06", "NaN"),
            ("2024-03-07", 0.00001),
        ),
        TODAY,
    )
    assert len(parsed.points) == 1
    assert parsed.invalid_rows == 7


def test_non_dict_rows_are_counted():
    parsed = parse_history({"data": [["2024-03-01", 10], None, {"date": "2024-03-02", "nav": 11}]}, TODAY)
    assert len(parsed.points) == 1
    assert parsed.invalid_rows == 2


def test_duplicate_dates_keep_the_last_value():
    parsed = parse_history(rows(("2024-03-01", 10), ("2024-03-01", 11)), TODAY)
    assert parsed.points == [(date(2024, 3, 1), Decimal("11.0000"))]
    assert parsed.duplicate_dates == 1


def test_future_dates_are_dropped_and_counted():
    parsed = parse_history(rows(("2026-12-14", 10), ("2026-12-15", 10), ("2027-01-01", 10)), TODAY)
    assert [d for d, _ in parsed.points] == [date(2026, 12, 14), date(2026, 12, 15)]
    assert parsed.future_dates == 1


def test_big_one_day_jump_is_flagged_but_kept():
    parsed = parse_history(rows(("2024-03-01", 100), ("2024-03-02", 180), ("2024-03-03", 181)), TODAY)
    assert len(parsed.points) == 3
    assert len(parsed.anomalies) == 1
    assert "2024-03-02" in parsed.anomalies[0] and "+80.0%" in parsed.anomalies[0]


def test_a_normal_bad_day_is_not_flagged():
    parsed = parse_history(rows(("2020-03-12", 100), ("2020-03-13", 88)), TODAY)
    assert parsed.anomalies == []


def test_accepts_a_bare_list_and_junk_payloads():
    assert len(parse_history([{"date": "2024-03-01", "nav": 10}], TODAY).points) == 1
    for junk in (None, {}, "oops", {"data": "x"}, 5):
        assert parse_history(junk, TODAY).points == []


# ── Fake HTTP for the fetcher ─────────────────────────────────────────────────


class FakeResponse:
    def __init__(self, status=200, body=None, headers=None, json_error=False):
        self.status_code = status
        self._body = body
        self.headers = headers or {}
        self._json_error = json_error

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(f"HTTP {self.status_code}")

    def json(self):
        if self._json_error:
            raise ValueError("not json")
        return self._body


class FakeHttp:
    """Returns queued responses (or raises queued exceptions) and records the calls."""

    def __init__(self, *queue):
        self.queue = list(queue)
        self.calls = []

    def __call__(self, url, params=None, timeout=None):
        self.calls.append(params["schemes"])
        item = self.queue.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def fetcher(http, **kw):
    delays = []
    f = TigzigFetcher(http_get=http, sleep=delays.append, **kw)
    f.delays = delays
    return f


GOOD = {"data": [{"date": "2024-03-01", "nav": 10}, {"date": "2024-03-02", "nav": 11}]}


# ── TigzigFetcher ─────────────────────────────────────────────────────────────


def test_fetch_reads_the_schemes_and_not_found_shape():
    http = FakeHttp(FakeResponse(body={"schemes": {"1001": GOOD}, "not_found": ["1002"]}))
    result = fetcher(http).fetch(["1001", "1002"])
    assert set(result.payloads) == {"1001"}
    assert result.not_found == ["1002"]
    assert http.calls == ["1001,1002"]


def test_fetch_reads_a_list_of_scheme_objects():
    body = [{"scheme_code": "1001", **GOOD}, {"scheme_code": 1002, **GOOD}]
    result = fetcher(FakeHttp(FakeResponse(body=body))).fetch(["1001", "1002"])
    assert set(result.payloads) == {"1001", "1002"}


def test_a_code_the_api_does_not_mention_counts_as_no_data():
    result = fetcher(FakeHttp(FakeResponse(body={"schemes": {"1001": GOOD}}))).fetch(["1001", "1002"])
    assert result.not_found == ["1002"]


def test_retries_a_server_error_then_succeeds():
    http = FakeHttp(FakeResponse(500), FakeResponse(body={"schemes": {"1001": GOOD}}))
    f = fetcher(http)
    result = f.fetch(["1001"])
    assert "1001" in result.payloads
    assert len(http.calls) == 2
    assert f.delays == [2.0]


def test_retries_timeouts_and_bad_json():
    http = FakeHttp(
        requests.Timeout("slow"),
        FakeResponse(json_error=True),
        FakeResponse(body={"schemes": {"1001": GOOD}}),
    )
    assert "1001" in fetcher(http).fetch(["1001"]).payloads


def test_rate_limit_honours_retry_after():
    http = FakeHttp(
        FakeResponse(429, headers={"Retry-After": "30"}),
        FakeResponse(body={"schemes": {"1001": GOOD}}),
    )
    f = fetcher(http)
    assert "1001" in f.fetch(["1001"]).payloads
    assert f.delays == [30.0]


def test_a_single_fund_that_keeps_failing_is_reported_as_failed():
    http = FakeHttp(FakeResponse(500), FakeResponse(500), FakeResponse(500))
    result = fetcher(http).fetch(["1001"])
    assert list(result.failed) == ["1001"]
    assert "HTTP 500" in result.failed["1001"]
    assert len(http.calls) == 3  # first try plus 2 retries


def test_a_failing_batch_is_split_so_one_bad_fund_costs_only_itself():
    bad = FakeResponse(500)
    http = FakeHttp(
        bad, bad, bad,  # the batch of 3 fails every time
        FakeResponse(body={"schemes": {"1001": GOOD}}),  # first half ["1001"]
        bad, bad, bad,  # second half ["1002", "1003"] fails every time
        FakeResponse(body={"schemes": {"1002": GOOD}}),  # "1002" alone works
        bad, bad, bad,  # "1003" alone keeps failing
    )
    result = fetcher(http).fetch(["1001", "1002", "1003"])
    assert set(result.payloads) == {"1001", "1002"}
    assert list(result.failed) == ["1003"]


# ── Database: storing and the resumable run ───────────────────────────────────


@pytest.fixture()
def make_scheme(db):
    amc = AMC(amfi_code="hist-test-amc", name="History Test Mutual Fund")
    db.add(amc)
    db.flush()

    def _make(code, category="Large Cap", name=None, **kw):
        scheme = Scheme(
            amfi_scheme_code=code,
            amc_id=amc.id,
            scheme_name=name or f"Fund {code}",
            sebi_category=category,
            plan="Direct",
            is_active=True,
            **kw,
        )
        db.add(scheme)
        db.flush()
        return scheme

    return _make


def points(n, start=date(2020, 1, 1)):
    return [(start + timedelta(days=i), Decimal("100") + i) for i in range(n)]


def count_rows(db, scheme):
    return db.query(NAVHistoryDaily).filter_by(scheme_id=scheme.id).count()


def test_store_inserts_and_is_safe_to_repeat(db, make_scheme):
    scheme = make_scheme("910001")
    assert store_history(db, scheme.id, points(10)) == 10
    assert store_history(db, scheme.id, points(10)) == 0
    assert count_rows(db, scheme) == 10


def test_store_only_adds_new_dates(db, make_scheme):
    scheme = make_scheme("910002")
    store_history(db, scheme.id, points(10))
    assert store_history(db, scheme.id, points(15)) == 5


def test_store_handles_more_rows_than_one_insert_chunk(db, make_scheme):
    scheme = make_scheme("910003")
    n = INSERT_CHUNK * 2 + 37
    assert store_history(db, scheme.id, points(n)) == n
    assert count_rows(db, scheme) == n


class FakeFetcher:
    """Stands in for TigzigFetcher: payloads by code, plus codes to report as not found / failed."""

    def __init__(self, payloads=None, not_found=(), failed=None, explode_on=()):
        self.payloads = payloads or {}
        self.not_found = set(not_found)
        self.failed = failed or {}
        self.explode_on = set(explode_on)
        self.calls = []

    def fetch(self, codes):
        self.calls.append(list(codes))
        if self.explode_on & set(codes):
            raise RuntimeError("boom")
        result = FetchResult()
        for code in codes:
            if code in self.failed:
                result.failed[code] = self.failed[code]
            elif code in self.not_found:
                result.not_found.append(code)
            else:
                result.payloads[code] = self.payloads[code]
        return result


def history(n=30, start="2022-01-03"):
    d0 = date.fromisoformat(start)
    return {"data": [{"date": (d0 + timedelta(days=i)).isoformat(), "nav": 100 + i} for i in range(n)]}


def run(db, fetch, schemes, **kw):
    return ingest_schemes(db, fetch, schemes, workers=1, progress=lambda _: None, today=TODAY, **kw)


def test_run_records_a_status_for_every_outcome(db, make_scheme):
    ok = make_scheme("920001")
    missing = make_scheme("920002")
    broke = make_scheme("920003")
    short = make_scheme("920004")
    fake = FakeFetcher(
        payloads={"920001": history(), "920004": history(1)},
        not_found={"920002"},
        failed={"920003": "timeout"},
    )
    report = run(db, fake, [ok, missing, broke, short], chunk_size=10)

    assert (ok.history_status, missing.history_status) == (LOADED, NOT_FOUND)
    assert (broke.history_status, short.history_status) == (FAILED, TOO_SHORT)
    assert broke.history_note == "timeout"
    assert ok.history_synced_at is not None
    assert count_rows(db, ok) == 30
    assert count_rows(db, short) == 0  # one price is not a history
    assert report.loaded == 1 and report.rows_inserted == 30
    assert report.not_found == ["920002"] and list(report.failed) == ["920003"]
    assert report.too_short == ["920004"]


def test_dropped_rows_are_counted_in_the_report(db, make_scheme):
    scheme = make_scheme("920010")
    payload = history(10)
    payload["data"] += [{"date": "2022-01-03", "nav": 5}, {"date": "2022-01-04", "nav": 0}]
    report = run(db, FakeFetcher({"920010": payload}), [scheme])
    assert report.dropped["duplicate dates"] == 1
    assert report.dropped["invalid rows"] == 1


def test_anomalies_are_saved_on_the_scheme_and_reported(db, make_scheme):
    scheme = make_scheme("920011")
    payload = {"data": [{"date": "2022-01-03", "nav": 100}, {"date": "2022-01-04", "nav": 200}]}
    report = run(db, FakeFetcher({"920011": payload}), [scheme])
    assert scheme.history_status == LOADED
    assert "+100.0%" in scheme.history_note
    assert "920011" in report.anomalies


def test_work_is_split_into_chunks_of_the_requested_size(db, make_scheme):
    schemes = [make_scheme(f"93000{i}") for i in range(7)]
    fake = FakeFetcher({s.amfi_scheme_code: history() for s in schemes})
    run(db, fake, schemes, chunk_size=3)
    assert sorted(len(c) for c in fake.calls) == [1, 3, 3]


def test_a_crash_in_one_chunk_fails_only_that_chunk(db, make_scheme):
    schemes = [make_scheme(f"94000{i}") for i in range(4)]
    fake = FakeFetcher({s.amfi_scheme_code: history() for s in schemes}, explode_on={"940003"})
    report = run(db, fake, schemes, chunk_size=2)
    assert [s.history_status for s in schemes] == [LOADED, LOADED, FAILED, FAILED]
    assert "boom" in schemes[3].history_note
    assert report.loaded == 2 and len(report.failed) == 2


def test_default_selection_skips_funds_that_already_have_a_status(db, make_scheme):
    done = make_scheme("950001")
    broken = make_scheme("950002")
    fresh = make_scheme("950003")
    run(db, FakeFetcher({"950001": history()}, failed={"950002": "timeout"}), [done, broken], chunk_size=1)

    codes = {"950001", "950002", "950003"}
    assert {s.amfi_scheme_code for s in pending_schemes(db, codes=list(codes))} == {"950003"}
    retry = pending_schemes(db, codes=list(codes), retry_failed=True)
    assert {s.amfi_scheme_code for s in retry} == {"950002", "950003"}
    forced = pending_schemes(db, codes=list(codes), force=True)
    assert {s.amfi_scheme_code for s in forced} == codes
    assert fresh.history_status is None


def test_running_again_resumes_and_adds_only_new_dates(db, make_scheme):
    scheme = make_scheme("950010")
    run(db, FakeFetcher({"950010": history(20)}), [scheme])
    assert count_rows(db, scheme) == 20
    report = run(db, FakeFetcher({"950010": history(25)}), [scheme])
    assert report.rows_inserted == 5
    assert count_rows(db, scheme) == 25


def test_active_filter_category_and_limit(db, make_scheme):
    make_scheme("960001", "Mid Cap")
    make_scheme("960002", "Mid Cap")
    make_scheme("960003", "Small Cap")
    inactive = make_scheme("960004", "Mid Cap")
    inactive.is_active = False
    db.flush()
    codes = ["960001", "960002", "960003", "960004"]
    assert len(pending_schemes(db, codes=codes)) == 3
    assert len(pending_schemes(db, codes=codes, category="Mid Cap")) == 2
    assert len(pending_schemes(db, codes=codes, limit=1)) == 1


def test_priority_order_puts_benchmarks_then_core_equity_first(db, make_scheme):
    make_scheme("970001", "Debt Gilt", name="Zeta Gilt")
    make_scheme("970002", "Small Cap", name="Beta Small")
    make_scheme("970003", "Large Cap", name="Alpha Large")
    make_scheme("970004", "Hybrid - Arbitrage", name="Arbitrage Fund")
    # 153401 (a benchmark proxy) already exists in the seeded test data.
    order = [s.amfi_scheme_code for s in pending_schemes(
        db, codes=["970001", "970002", "970003", "970004", "153401"]
    )]
    assert order[0] == "153401"  # a benchmark proxy
    assert order[1:3] == ["970003", "970002"]  # Large Cap, then Small Cap
    assert order[-2:] == ["970001", "970004"]  # unranked categories last, by category name


def test_status_summary_counts_by_category_and_status(db, make_scheme):
    a = make_scheme("980001", "Zzz Test Category")
    make_scheme("980002", "Zzz Test Category")
    run(db, FakeFetcher({"980001": history()}), [a])
    summary = {(c, s): n for c, s, n in status_summary(db) if c == "Zzz Test Category"}
    assert summary == {("Zzz Test Category", "loaded"): 1, ("Zzz Test Category", "not attempted"): 1}


def test_threads_give_the_same_result_as_one_worker(db, make_scheme):
    schemes = [make_scheme(f"99000{i}") for i in range(6)]
    fake = FakeFetcher({s.amfi_scheme_code: history() for s in schemes})
    report = ingest_schemes(
        db, fake, schemes, chunk_size=2, workers=3, progress=lambda _: None, today=TODAY
    )
    assert report.loaded == 6
    assert all(count_rows(db, s) == 30 for s in schemes)


def test_worker_threads_never_touch_expired_database_objects(test_engine):
    """Regression test for a real crash. Committing expires every loaded scheme. Worker threads
    that then read an expired scheme reload it through the one shared session at the same time
    as the main thread ("This session is provisioning a new connection; concurrent operations
    are not permitted"). This needs a session with real commits, so it cleans up after itself."""
    import threading
    import time

    from sqlalchemy.orm import Session

    codes = [f"95{i:04d}" for i in range(60)]
    session = Session(test_engine)  # default settings: objects expire on commit
    try:
        amc = AMC(amfi_code="thread-test-amc", name="Thread Test Mutual Fund")
        session.add(amc)
        session.flush()
        schemes = [
            Scheme(
                amfi_scheme_code=code,
                amc_id=amc.id,
                scheme_name=f"Thread test {code}",
                sebi_category="Thread Test",
                plan="Direct",
                is_active=True,
            )
            for code in codes
        ]
        session.add_all(schemes)
        session.commit()  # expires the schemes, like the commit after every finished batch

        class SlowFetcher(FakeFetcher):
            threads = set()

            def fetch(self, fetch_codes):
                assert all(isinstance(code, str) for code in fetch_codes)
                SlowFetcher.threads.add(threading.current_thread().name)
                time.sleep(0.005)  # let several workers overlap with the main thread's commits
                return super().fetch(fetch_codes)

        fake = SlowFetcher({code: history() for code in codes})
        report = ingest_schemes(
            session, fake, schemes, chunk_size=1, workers=6, progress=lambda _: None, today=TODAY
        )
        assert report.loaded == len(codes) and not report.failed
        assert len(SlowFetcher.threads) > 1  # the work really did run on several threads
    finally:
        session.rollback()
        ids = [s.id for s in session.query(Scheme).filter(Scheme.amfi_scheme_code.in_(codes))]
        session.query(NAVHistoryDaily).filter(NAVHistoryDaily.scheme_id.in_(ids)).delete(
            synchronize_session=False
        )
        session.query(Scheme).filter(Scheme.id.in_(ids)).delete(synchronize_session=False)
        session.query(AMC).filter_by(amfi_code="thread-test-amc").delete()
        session.commit()
        session.close()
