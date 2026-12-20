# Data sources

## Fund list and latest NAV: AMFI

AMFI (the Association of Mutual Funds in India) publishes one text file with every scheme and its latest NAV:
`https://www.amfiindia.com/spages/NAVAll.txt`. It is updated every business day, usually by about 11 pm.
The layout was checked against the live file on 9 Dec 2026.

### Layout

```
Scheme Code;ISIN Div Payout/ ISIN Growth;ISIN Div Reinvestment;Scheme Name;Plan;Option;Net Asset Value;Date

Open Ended Schemes(Debt Scheme - Banking and PSU Fund)      <- category header

Franklin Templeton Mutual Fund                              <- fund house header

129008;INF090I01KR8;-;Franklin India Banking & PSU Debt Fund;Direct Plan;Growth;25.5126;09-Dec-2026
```

- A category header and a fund house header apply to every row below them.
- Plan and Option are their own columns. The scheme name no longer contains them, so we rebuild a display name such as `Axis Large Cap Fund - Direct Plan - Growth`.
- The file has the **latest NAV only**, no history. Price history comes from the ingestion script.

### Quirks we handle

- Old or merged schemes have an empty Plan and Option.
- Option wording varies: `Growth`, `Growth Option`, `GROWTH`, `Direct Growth`, `Regular Growth`, plus share classes like `Retail Plan Growth` and `Institutional Growth`.
- Segregated portfolios and unclaimed-amount plans appear as schemes, often with a NAV of 0.
- Some schemes stopped years ago and still appear with an old date.
- A category can start with rows and no fund house line.
- Names contain stray spaces (`Bandhan Gilt    Fund`).
- The file is UTF-8 but sent without saying so. The script decodes it as UTF-8 itself, otherwise apostrophes turn into garbage.
- The same category appears under two or three naming styles, depending on the fund: `Equity Scheme - Large Cap Fund` and `Equity Schemes - Large Cap Fund`, `Debt Scheme - Short Duration Fund` and `Income/Debt Oriented Schemes - Short Term Fund`, `Other Scheme - Index Funds` and `Index Funds - Equity Funds`, and so on. About 90 raw names collapse into 48 labels (`tests/fixtures/amfi_categories.txt` holds the real list).
- If a scheme code appears twice, the entry with the newest NAV is kept.
- If AMFI changes the columns, the parser stops with a clear error instead of guessing.

## What v1 supports

A scheme is supported when **all** of these hold:

| Rule | Why |
|---|---|
| Open ended | Closed-ended and interval funds cannot be bought and sold freely |
| Plan is Direct or Regular | Gaurav confirmed both are needed |
| Option is the plain Growth option | IDCW (dividend) options are excluded. Share classes such as Retail or Institutional Growth are also left out, so a handful of funds with unusual wording are missed. Review the "left out" counts if a fund is missing. |
| Not a segregated or unclaimed portfolio | They are not normal investable funds |
| NAV is above 0 | A NAV of 0 means no real data |
| Latest NAV is within 7 days of the newest date in the file | Anything older has stopped or merged |
| A fund house is listed | We need to know who runs it |

## Loading it

From the repo root, with the API virtual environment active and the database migrated (`alembic upgrade head`):

```
python scripts/sync_scheme_master.py --dry-run
python scripts/sync_scheme_master.py
```

The dry run prints how many funds are in scope and why the rest were left out. The real run:

- creates fund houses and schemes, and adds each scheme's latest NAV;
- stores the ISIN and the time of the sync (`master_synced_at`);
- is safe to repeat: nothing is duplicated;
- keeps the name and category of funds already in the database, and reports where AMFI's category differs;
- never changes existing price history.

Category labels come from AMFI's category header, written in the same style as the first funds we loaded
(`Large Cap`, `Debt Short Duration`, `Hybrid - Balanced Advantage`, `Index Fund`).

## Daily refresh

`python scripts/daily_refresh.py` re-reads AMFI's file every day, adds the newest price for each fund, creates new
funds, switches off funds that disappear, and loads history for a few new ones. Details, scheduling and safety
rails are in `docs/operations.md`.

## Category labels

Funds get one clean label however AMFI words it, for example `Large Cap`, `Mid Cap`, `ELSS`, `Sectoral/Thematic`, `Debt Short Duration`, `Hybrid - Balanced Advantage`, `Index Fund`, `FoF Domestic`, `Gold ETF`. Older debt names are mapped to the SEBI names (`Short Term` becomes `Short Duration`, `Floating Interest Rates` becomes `Floater`). Two older debt names have no clear SEBI equivalent and keep their own labels: `Dynamic Term` and `Ultra Short to Short Term`. Index funds are about one fifth of the supported funds, and sectoral/thematic funds about one seventh.

## Price history: Tigzig

AMFI's file has only the latest NAV, so history comes from Tigzig's batch NAV API
(`GET https://api.tigzig.com/mf/v1/nav?schemes=code1,code2,...`, chosen in Session 4).
Batches of 6 funds were reliable for full history. Larger batches timed out.

Run after the fund list is loaded (`sync_scheme_master.py`):

```
python scripts/ingest_history.py --status
python scripts/ingest_history.py --dry-run
python scripts/ingest_history.py --limit 30
python scripts/ingest_history.py
```

- **Order:** the benchmark index funds first, then Large Cap, Flexi Cap, Mid Cap, Small Cap, Large & Mid Cap, Multi Cap, ELSS, Focused, Value, Contra, Dividend Yield, Index Funds, Balanced Advantage, Aggressive Hybrid and the main debt categories. Everything else follows.
- **Safety:** it shows the plan and asks before fetching (`--yes` skips the question). Progress is saved after every batch, so you can stop and run it again.
- **Failures are never silent.** Each fund gets a status in `scheme.history_status`: `loaded`, `not_found` (the API has no data), `failed` (errors or timeouts, try `--retry-failed`) or `too_short` (fewer than 2 usable prices). `history_note` holds the reason. A batch that keeps failing is split in halves, down to single funds, so one bad fund costs only itself.
- **Cleaning:** rows with an unreadable date or a NAV that is not a positive number are dropped and counted, as are duplicate dates and future dates. NAV is stored to 4 decimals. A one-day move bigger than 40% is flagged in `history_note` and in the report, and kept, for a human to review.
- **Repeating is safe:** dates already stored are skipped, so `--force` only adds new dates.
- **Unit changes:** a one-day jump of exactly 10x, 100x or 1000x is a change of unit size, not a return. It is flagged when loading and rescaled when read, and the stored data is never changed. See `docs/contracts.md` section 13 and `scripts/check_history_quality.py`.

## Not done yet

- Marking a fund inactive when it leaves the AMFI list (Day 8, with the daily refresh).
- Expense ratio and AUM, which AMFI publishes separately.
