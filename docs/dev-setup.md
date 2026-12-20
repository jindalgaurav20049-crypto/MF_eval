# Daily dev setup

If pasting commands into zsh fails with `command not found: #`, run this once: `echo 'setopt interactivecomments' >> ~/.zshrc && source ~/.zshrc`

Run these in order before starting work. Full first-time install steps are in the README.

## First time only: API virtual environment

Use Python 3.11 or 3.12. Python 3.13 fails on the pinned dependencies, and Python 3.8 is too old for the code.

```bash
cd apps/api
python3.12 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip
pip install -r requirements.txt
pip install -e "../../packages/analytics-engine[dev]"
pip install requests
```

After activating, `which alembic` and `which uvicorn` should point inside `apps/api/.venv`. If they point elsewhere, the venv is not active.

If the database is empty, load the funds from the repo root with the venv active:

```bash
alembic upgrade head
python scripts/sync_scheme_master.py
python scripts/ingest_history.py --limit 30
```

`sync_scheme_master.py` loads the list of supported funds from AMFI (see `docs/data-sources.md`). `ingest_history.py` loads price history (drop `--limit 30` to load every fund; see `docs/data-sources.md`). `alembic upgrade head` must be run from `apps/api`.

To see how fresh your data is, run `python scripts/daily_refresh.py --status`. To bring prices up to date, run `python scripts/daily_refresh.py` (see `docs/operations.md`).

## 1. Start infrastructure

```bash
# Start Docker Desktop first
docker-compose up -d postgres redis
docker ps
```

`docker ps` should list `fundlens_postgres` and `fundlens_redis`.

## 2. Sync code

```bash
git status
git checkout <your-branch>
git fetch && git pull
git merge origin/main
```

`git status` should be clean before you start. Run the last line only if `main` has moved.

## 3. Apply migrations

```bash
cd apps/api && source .venv/bin/activate
alembic upgrade head
```

This does nothing if you are already up to date.

## 4. Start the API (terminal 1)

```bash
cd apps/api && source .venv/bin/activate
uvicorn app.main:app --reload --port 8000
curl localhost:8000/health
curl "localhost:8000/funds/search?q=axis"
```

## 5. Start the web app (terminal 2)

```bash
cd apps/mobile
npm run web
```

Opens the app in your browser, which is the main target for v1.

## 6. Start the worker (terminal 3, only when working on ingestion or refresh)

```bash
cd apps/worker && source .venv/bin/activate
celery -A app.celery_app worker --loglevel=info
```

## 7. Run the tests

```bash
cd apps/api && pytest
cd ../../packages/analytics-engine && pytest
```

The API tests use their own database, `fundlens_test`, which they create and empty by themselves, so they never touch your real data. Postgres must be running. Set `TEST_DATABASE_URL` to use a different test database. Its name must end in `_test`.

## Troubleshooting

| Symptom | Likely cause |
|---|---|
| Connection refused on port 5432 | Docker not running, or Postgres not started |
| 500 error in the browser | The real error is in the uvicorn terminal, not the browser |
| `ModuleNotFoundError` | Virtual environment not activated in that terminal |
| Port 8000 already in use | Old uvicorn still running: `lsof -i :8000` |
| Web app loads but shows no data | Check `EXPO_PUBLIC_API_URL` in `apps/mobile/.env`, then CORS |
| Editor shows import errors but the terminal runs fine | Wrong Python interpreter selected in the editor |
