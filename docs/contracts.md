# Shared contracts (Phase 0)

These contracts are the agreement between the API, the personalization layer and the mobile app.
Code lives in `apps/api/app/models/contracts.py` (Pydantic) and
`apps/mobile/src/types/contracts.ts` (TypeScript). Change the doc and both files together.

## 1. `scheme_id`

- The canonical fund identifier is the **AMFI scheme code**, as a string of digits (4 to 8), for example `"118778"`.
- It maps to the `amfi_scheme_code` column. The integer primary key `Scheme.id` is never exposed.
- An ISIN is not a `scheme_id`.
- Bad format returns `400 invalid_scheme_id`. A well-formed code that does not exist returns `404 scheme_not_found`.

## 2. Normalized fund model

The canonical fund shape is `FundSearchResult` in `apps/api/app/models/schemas.py`:
`scheme_id`, `scheme_name`, `amc_name`, `category`, `sub_category`, `plan` (`Direct` or `Regular`),
`option` (`Growth` or `IDCW`), `nav`, `aum_cr`.
Every endpoint that describes a fund reuses these field names.

## 3. API response conventions

- JSON keys are `snake_case`. Enum values are lowercase `snake_case`, except period labels (`1Y`, `3Y`, `5Y`, `ALL`), which the API already uses.
- Success responses return the resource directly, with no envelope. Lists use `{ "total": n, "results": [...] }`.
- Fields ending in `_pct` hold a percent number: `12.3` means 12.3%, not `0.123`. Ratios such as Sharpe are unitless. `_cr` means crores of rupees. NAV is in rupees.
- **Missing data is `null`, never `0`.** An unavailable metric is shown as unavailable, not as a fake number.

## 4. Error model

Every error response has this body:

```json
{ "error": { "code": "scheme_not_found", "message": "We could not find that fund.", "details": null } }
```

| code | HTTP | when |
|---|---|---|
| `validation_error` | 422 | request fails general validation |
| `not_found` | 404 | the URL itself does not exist |
| `invalid_scheme_id` | 400 | `scheme_id` is not a valid AMFI code format |
| `scheme_not_found` | 404 | valid format, no such fund |
| `invalid_mode` | 422 | `mode` is not `beginner` or `advanced` |
| `invalid_period` | 422 | period or date range is not supported |
| `insufficient_history` | 422 | the whole request cannot be answered (for example, no common period in a comparison) |
| `data_unavailable` | 503 | data is missing or stale and cannot be served |
| `internal_error` | 500 | unexpected failure |

`message` is safe to show to a user: no stack traces, SQL or internal names.
A single metric without enough history is not an error. Return the fund with that metric as `null`.

## 5. Dates and periods

- NAV dates are calendar dates, `YYYY-MM-DD`, with no timezone, as published.
- Timestamps are ISO 8601 in UTC, for example `2026-12-04T09:20:45Z`.
- Periods are `1M`, `3M`, `6M`, `1Y`, `3Y`, `5Y` and `ALL`. Trailing windows **end at the fund's latest NAV date**, not at today's date.
- Periods shorter than one year report only `absolute_return_pct` (the plain gain over the period). They never report an annualized figure, because annualizing a short period exaggerates it.
- Comparisons use the **common period**: the date range where all selected funds have data. Every fund is computed on that same window.

## 6. Beginner and Advanced mode

- `mode` is `beginner` or `advanced`, default `beginner`.
- Both modes use the **same underlying numbers**. Advanced shows more fields and more detail. Switching modes never changes a value.
- The Knowledge answer sets the starting mode and explanation depth. It is not a permanent label, and the user can switch any time.

| Knowledge | starting mode | explanation depth |
|---|---|---|
| `new` | beginner | simple |
| `comfortable` | beginner | standard |
| `detailed` | advanced | detailed |

(Proposed. See open decisions below.)

## 7. UserContext

What the user told us in onboarding. In v1 it is stored on the device.

```json
{
  "schema_version": 1,
  "goal": "wealth_growth",
  "horizon": "10y_plus",
  "investment_style": "monthly_sip",
  "amount_band": "10k_25k",
  "knowledge": "new",
  "priorities": ["growth", "lower_volatility"]
}
```

- `goal`: `wealth_growth`, `buy_home`, `education`, `retirement`, `safety`, `regular_income`, `tax_planning`, `not_sure`
- `horizon`: `lt_1y`, `1_3y`, `3_5y`, `5_10y`, `10y_plus`
- `investment_style`: `monthly_sip`, `one_time`, `both`, `occasionally`, `just_exploring`
- `amount_band` (optional): `lt_5k`, `5k_10k`, `10k_25k`, `25k_50k`, `50k_plus`, `prefer_not_to_say`
- `knowledge`: `new`, `comfortable`, `detailed`
- `priorities`: 0 to 3 of `growth`, `lower_volatility`, `protecting_capital`, `low_cost`, `income`, `tax_efficiency`, `diversification`. No duplicates.
- "Just explore" means **no UserContext** (null), not an empty one.
- `schema_version` lets us migrate saved data if the shape changes.

## 8. PresentationProfile

Controls what the UI shows and in what order. It never changes a financial value.

```json
{
  "mode": "beginner",
  "priority_metrics": ["goal_fit", "downside", "long_term_return", "consistency", "cost"],
  "explanation_depth": "simple",
  "default_chart": "growth_of_10000",
  "show_advanced_toggle": true
}
```

- `explanation_depth`: `simple`, `standard`, `detailed`
- `priority_metrics`: ordered list of `goal_fit`, `downside`, `long_term_return`, `consistency`, `cost`
- `default_chart`: `growth_of_10000`, `drawdown`, `rolling_returns`
- Users without a UserContext get the default profile (the JSON above).
- The frontend must not invent the methodology behind the ordering. It only renders the profile it is given.

## 9. Supported funds in v1

- **Direct and Regular plans**, **Growth option**, **active schemes**.
- IDCW (dividend) options are excluded.
- The exact rules, and why each exists, are in `docs/data-sources.md`.
- A Direct plan and a Regular plan of the same fund are two separate schemes with two `scheme_id` values. The app can group them later.

## 10. Recommendations follow the fund category

Recommendations are matched to a fund's **category and sub-category** first. The user's goal, horizon and priorities decide which categories are eligible, and funds are ranked **inside** a category.
We never rank a small cap fund against a debt fund on one scale.

## 11. Benchmarks

Each category has a standard Tier 1 benchmark. The mapping is in `docs/benchmarks.md`.

## 12. Data freshness

Prices come from AMFI once a day, so every response that shows a price says how old it is.

- `data_as_of` is the date (`YYYY-MM-DD`) of the newest price used. Search results call it `nav_date`.
- `is_stale` is `true` when that price is more than **5 days** old (a weekend plus two holidays) or there is no price at all. When it is true the app must say so. It never shows old prices as if they were current.
- `GET /data/status` returns `status` (`fresh`, `stale` or `unknown`), `data_as_of`, `last_refresh_at`, `last_refresh_status`, `active_funds`, `funds_with_history`, `stale_funds` and a `message` that is safe to show to a user.
- "Today" is the date in India (IST).

How the refresh works and how to schedule it is in `docs/operations.md`.

## 13. Adjusted prices

Price history can contain a **unit change**: a fund changes the face value of a unit, and the NAV jumps by exactly
10, 100 or 1000 times in one day while the money in the fund is untouched. Left alone, one such day looks like a
+9,900% return and wrecks volatility, drawdown and every full-history metric.

- A jump of about 10x, 100x or 1000x (up or down, within 6%) that **stays** is a unit change. All earlier prices are
  rescaled to the new unit when the data is read, so returns are real. The stored data is never changed.
- A jump of that size that **reverts within 3 prices** is a data error, and those prices are ignored.
- Any other one-day move of more than 40% that is **undone within 3 prices** (the price is back within 10% of where it was) is also a data error, and those prices are ignored. No fund swings +80% and -45% on consecutive days.
- Any other move, however large, that **stays** is left alone. A real crash does not undo itself, and hiding it would be dishonest. A single step of 40% or more that stays can be a real event, or bonus units or a merger. `scripts/check_history_quality.py` lists them for a human to review. A fund whose history keeps such a move gets a `data_notes` entry naming the biggest moves, so users know the risk figures include them.
- Whenever something was adjusted, `data_notes` on the summary lists plain-language notes, and the app shows them.
  It is an empty list for normal funds.

`python scripts/check_history_quality.py` lists the affected funds and any remaining big one-day moves for review.

## Decisions confirmed by Gaurav (Dec 5, 2026)

1. Knowledge sets the starting mode: confirmed (section 6).
2. The backend generates the PresentationProfile: confirmed (section 8).
3. Priorities list: confirmed. Recommendations should align with the fund's category and sub-category (section 10).
4. Percent numbers are in %. Periods confirmed, and short periods were added: `1M`, `3M`, `6M` (section 5).
5. Regular plans are needed. IDCW can be excluded (section 9).
6. Each category has a standard Tier 1 benchmark, including mid and small cap (section 11).

## Still open

- Where we get benchmark index values (TRI history). See `docs/benchmarks.md`.
- Whether "monthly" meant the `1M`, `3M`, `6M` periods we added, or something else, such as monthly return charts.
