# Deploying FundLens (first public version)

```
Browser  ->  Web app (Render static site)  ->  API (Render web service, Docker)  ->  Database (Neon Postgres)
                                                                                          ^
                                                      GitHub Actions: daily_refresh.py, twice a day
```

## What it costs (checked December 2026)

| Piece | Where | Cost | Catch |
|---|---|---|---|
| Database | Neon | Free plan: 1 GB storage per project, 100 compute-hours a month. Past 1 GB, writes fail on Free. Paid (Launch): about $0.35 per GB-month plus compute, no monthly minimum | Pauses when idle, so the first request after a pause is slower |
| API | Render web service | Free | Sleeps after 15 minutes without traffic. The next request waits about a minute while it wakes. A paid instance never sleeps |
| Web app | Render static site | Free | None |
| Daily refresh | GitHub Actions | Free for the minutes we use | GitHub pauses scheduled workflows in a repo with no activity for 60 days |

Do **not** use Render's free Postgres. It expires after 30 days.
Prices and limits change. Check Neon's and Render's pricing pages before you start.

## Step 1: check the size of your database

```
docker exec -it fundlens_postgres psql -U fundlens -d fundlens -c "select pg_size_pretty(pg_database_size('fundlens')) as database_size;"
```

Under about 0.9 GB: the Neon Free plan fits, with a little room for daily growth (a few MB a month).
Over that: use Neon's Launch plan. At $0.35 per GB-month it is a few dollars a month at most.

## Step 2: create the database on Neon

1. Sign up at neon.com and create a project. Choose the **Singapore** region (AWS ap-southeast-1), the closest to India.
2. Copy the **connection string** (it starts with `postgresql://`). Use the direct one, not the pooled one (its host contains `-pooler`).
3. Keep it secret. Anyone with it can read and change your data. Never commit it.

In your terminal, keep it in a variable for this session (quotes matter):

```
export NEON_URL='postgresql://USER:PASSWORD@HOST/DBNAME?sslmode=require'
```

## Step 3: put your data into Neon

**Option A, copy what you already have (fastest if your upload speed is fine):**

```
docker exec fundlens_postgres pg_dump -U fundlens -Fc --no-owner fundlens > fundlens.dump
docker run --rm -v "$PWD":/dump postgres:17-alpine pg_restore --no-owner --no-privileges -d "$NEON_URL" /dump/fundlens.dump
```

**Option B, rebuild it from the sources (about 45 minutes, nothing to upload):**

```
cd apps/api && DATABASE_URL="$NEON_URL" alembic upgrade head && cd ../..
DATABASE_URL="$NEON_URL" python scripts/sync_scheme_master.py
DATABASE_URL="$NEON_URL" python scripts/ingest_history.py --yes
```

Check it worked:

```
DATABASE_URL="$NEON_URL" python scripts/daily_refresh.py --status
```

You should see about 3,500 active funds, about the same number with history, and `stale funds` near 0.

## Step 4: deploy on Render

`render.yaml` in the repo describes both services. If Render rejects it, create the two services by hand with the
same settings (file contents are the reference).

1. Sign up at render.com and connect your GitHub account.
2. **New > Blueprint**, pick the FundLens repo, and apply `render.yaml`.
3. Render asks for the values marked secret:
   - `DATABASE_URL` for the API: your Neon connection string.
   - `CORS_ORIGINS` for the API: type `*` for now.
   - `EXPO_PUBLIC_API_URL` for the web app: leave it empty for the moment.
4. Wait for **fundlens-api** to finish building. Open `https://<its address>/health`. You should see `"status":"ok"`.
   The first start runs the database migrations automatically.
5. Copy the API's address. In the **fundlens-web** settings, set `EXPO_PUBLIC_API_URL` to it (no trailing slash) and
   redeploy the web app. This variable is baked in when the app is built, so it must be set **before** the build.
6. Open the web app's address. Search for a fund and open it.
7. Lock down CORS: in **fundlens-api** set `CORS_ORIGINS` to the web app's address (for example
   `https://fundlens-web.onrender.com`) and let it redeploy.

## Step 5: schedule the daily refresh

1. On GitHub: repo **Settings > Secrets and variables > Actions > New repository secret**. Name it `DATABASE_URL`, value
   your Neon connection string.
2. **Actions** tab, **Daily refresh**, **Run workflow**. It should finish green in a few minutes, and the log shows
   the same summary as running the script yourself.
3. It then runs by itself at 23:00 and 06:00 India time. A failed run emails you. If the repo is quiet for 60 days,
   GitHub switches scheduled runs off. Re-enable them from the Actions tab.

## Test checklist

- [ ] `https://<api>/health` is ok
- [ ] `https://<api>/data/status` says prices are up to date
- [ ] The web app lists funds and opens a fund page with "Prices as of ..."
- [ ] Compare works
- [ ] The first load after a long idle works, only slower
- [ ] The Daily refresh workflow ran green

## If something goes wrong

| Symptom | Likely cause |
|---|---|
| API build fails | Read the build log. The Dockerfile is `Dockerfile.api` and builds from the repo root |
| API crashes at start with a SECRET_KEY message | `SECRET_KEY` must be a long random value when `APP_ENV=production`. The blueprint generates one |
| `Can't load plugin: sqlalchemy.dialects:postgres` | The URL starts with `postgres://`. The app converts it, so make sure you deployed the latest code |
| Web app shows "Couldn't load" | `EXPO_PUBLIC_API_URL` was empty or wrong when the web app was built. Set it, then redeploy the web app |
| Browser console shows a CORS error | `CORS_ORIGINS` does not match the web app's address exactly (scheme, no trailing slash) |
| First request takes about a minute | The free API was asleep. Normal on the free plan |
| Writes fail on Neon | The Free plan's 1 GB is full. Upgrade to Launch |
| Daily refresh fails | Open the failed run's log. `DATABASE_URL` missing or wrong is the usual cause |

## Security

- Never commit a connection string or `.env` file. If one leaks, reset the database password in Neon and update the Render and GitHub secrets.
- The API has no logins and is read-only, so open CORS is low risk. Setting `CORS_ORIGINS` is still good practice.
