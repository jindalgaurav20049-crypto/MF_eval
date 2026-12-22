# Operations: keeping the data fresh

## What runs every day

`python scripts/daily_refresh.py` does the whole daily job:

1. Downloads AMFI's NAV file and checks it. If something is off, it changes **nothing** and says why.
2. Adds the newest price for every supported fund and creates funds that are new.
3. Switches off funds AMFI no longer lists, a few at a time at most.
4. Loads price history for up to 50 funds that have none yet.
5. Records the run in the `refresh_run` table.

It is safe to run several times a day. Exit code 0 means success (or a harmless skip), 1 means failure.

### Why a script and not Celery

This is one short job a day. A scheduler can run a script with nothing else to keep alive. Celery beat would
need a worker, a beat process and Redis running all day just to start one job, and the worker image does not
contain the API code the job needs. Celery stays available for heavier jobs later.

## Commands

From the repo root, with the `apps/api` virtual environment active and Postgres running:

```
python scripts/daily_refresh.py --status      # how fresh is the data?
python scripts/daily_refresh.py --dry-run     # check AMFI's file, change nothing
python scripts/daily_refresh.py               # run the refresh
python scripts/daily_refresh.py --no-history  # prices only
```

To look at past runs:

```
docker exec -it fundlens_postgres psql -U fundlens -d fundlens -c \
  "select id, started_at, status, schemes_created, nav_rows_added, schemes_deactivated, history_loaded, note from refresh_run order by id desc limit 10"
```

## Scheduling

AMFI publishes each day's NAVs in the evening, usually by about 11 pm IST. Run the job **twice a day**: late at
night and again in the morning. The second run catches funds that published late, and repeating costs nothing.

**On your Mac (for now)**, `crontab -e` and add:

```
30 23 * * * cd ~/MF_eval_dec/MF_eval && apps/api/.venv/bin/python scripts/daily_refresh.py >> ~/fundlens_refresh.log 2>&1
30 6 * * * cd ~/MF_eval_dec/MF_eval && apps/api/.venv/bin/python scripts/daily_refresh.py >> ~/fundlens_refresh.log 2>&1
```

A laptop only runs this while it is awake and Docker is running, so treat it as a stopgap. In production the
scheduled GitHub Action `.github/workflows/daily-refresh.yml` runs the same command against the production
database twice a day. See `docs/deployment.md`.

## Safety rails

| Situation | What happens |
|---|---|
| AMFI changes its columns | The run fails with a clear message. Nothing changes. |
| The file has fewer than 1,000 supported funds | The run fails. Nothing changes. |
| The file is older than the data we hold | The run is skipped. Nothing changes. |
| Many funds vanish from the file | Nothing is switched off, and the run says so. The cap is 2% of funds or 5 funds, whichever is larger. |
| The history download fails | The refresh still succeeds. The funds are retried tomorrow. |
| A fund comes back in the file | It is switched on again. |

## How the API reports freshness

- A price older than **5 days** counts as stale. Five covers a weekend plus two market holidays.
- Every fund summary, comparison column and search result includes the date of its newest price. Summaries and
  comparisons also include `is_stale`, which is true when that price is more than 5 days old or missing.
- `GET /data/status` gives the newest price date across all funds, whether the dataset is `fresh`, `stale` or
  `unknown`, when the last successful refresh finished, and how many funds are stale.
- The app shows the date on each fund page and a warning banner when data is stale.

## If it breaks

- **`--status` says stale for more than a day:** run `python scripts/daily_refresh.py` and read its output.
- **The run says AMFI changed the layout:** open AMFI's file, compare with `docs/data-sources.md`, and update
  `EXPECTED_COLUMNS` and the parser in `app/services/scheme_master.py`.
- **A run failed:** the `note` column in `refresh_run` has the reason.
