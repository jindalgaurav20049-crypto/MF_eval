# Metric methodology

How each metric in `packages/analytics-engine` is calculated. Update this file whenever a formula changes.

## Conventions

- The engine works in **decimals**: `0.12` means 12%. The API converts to percent (`_pct` fields).
- Daily NAV data uses 252 periods per year. Monthly data uses 12.
- A metric that cannot be calculated responsibly is `None`, never `0` and never a guess.
- "Too few observations" means fewer than `max(12, periods_per_year // 2)` returns, so 12 for monthly data and 126 (about six months) for daily data. Callers can override with `min_observations`.
- The risk-free rate defaults to 6.5% a year, a rough stand-in for Indian T-bill yields. It is one constant, so the same assumption applies to every fund.

## CAGR

`(ending_nav / beginning_nav) ^ (1 / years) - 1`

## Maximum drawdown

The largest fall from a peak to a later low, as a negative decimal.
For each point, `drawdown = (nav - highest_nav_so_far) / highest_nav_so_far`. The maximum drawdown is the most negative value.
Example: NAVs 100, 120, 90, 110, 80, 130 give a peak of 120 and a low of 80, so `(80 - 120) / 120 = -0.333`.

## Drawdown details (fall, recovery, current)

For the deepest drawdown, `drawdown_details` also reports where it happened. Positions are indexes into the NAV list, so the caller maps them to dates.

- **Peak**: the highest NAV before the deepest fall.
- **Trough**: the lowest point of that fall.
- **Recovery**: the first period after the trough where the NAV is at or above the peak. `None` if that has not happened yet, and then `is_recovered` is false.
- **Fall periods** = trough index - peak index. **Recovery periods** = recovery index - trough index.
- **Current drawdown**: how far the last NAV is below its all-time high. 0 if the fund is at its high.
- If two falls are equally deep, the earlier one is reported.

## Annualized volatility

`sample_standard_deviation(returns) * sqrt(periods_per_year)`

The sample standard deviation divides by `n - 1`. Constant returns give 0, which is a real answer.

## Sharpe ratio

`(mean(return - rf_per_period) / std(return - rf_per_period)) * sqrt(periods_per_year)`, where
`rf_per_period = (1 + rf_annual) ^ (1 / periods_per_year) - 1`. `None` if the standard deviation is 0, or if there are fewer returns than the shared minimum above.

## Sortino ratio

Like Sharpe, but only falls below the target count as risk.

```
target             = (1 + rf_annual) ^ (1 / periods_per_year) - 1
downside_deviation = sqrt( mean( min(0, return - target) ^ 2 ) )     over ALL returns
Sortino            = (mean(return) - target) / downside_deviation * sqrt(periods_per_year)
```

The mean divides by the total number of returns, not only the bad periods. `None` if no return fell below the target.

## Rolling returns

For every NAV date, the return over a window that ends on that date. A window of `years` starts `int(years * 365.25)` days earlier. The start NAV is the last one on or before that day, so weekends and holidays are fine.

- The return is annualized with the real number of days between the two NAV dates: `(end_nav / start_nav) ^ (365.25 / days) - 1`. For a one-year window this is the plain one-year return.
- A window is skipped when the nearest earlier NAV is more than 7 days before the intended start, because the data there is missing.
- Summary: the number of windows, the worst, the best, the median, and the fraction of windows with a return above 0. This is what the app uses to show consistency.
- If the history is shorter than the window, there are no windows and the result is empty.

## Benchmark-relative return

Compares a fund with a benchmark **on their common period only**: the dates present in both series, from the first shared date to the last.
Both CAGRs run over the same days, and `excess_return = fund_cagr - benchmark_cagr`, in decimal (0.02 means 2 percentage points a year).
If the common period is shorter than 360 days, the result is `None`.

## Periods and windows in the API

- A period such as `3Y` starts at the last NAV on or before the intended start date (365.25 days per year, rounded down to whole days), and ends at the fund's latest NAV.
- If the fund has not been around that long, or the nearest earlier NAV is more than 7 days before the intended start, the period is `None`. A 2 year old fund never shows a 2 year number labelled as 5Y.
- `1M`, `3M` and `6M` report only the plain gain (`absolute_return_pct`). `1Y`, `3Y` and `5Y` report the plain gain and the CAGR. `ALL` reports the CAGR only if the history is at least 360 days.
- Risk metrics (volatility, Sharpe, Sortino, maximum drawdown and its details) use the fund's full history.

## Known limitations

- Metrics are historical observations, not predictions.
- Benchmark proxy: until index data is ingested, a Nifty 50 index fund (UTI Nifty 50 Index Fund, Direct Growth, scheme 120716) can stand in. An index fund trails its index by its costs and tracking error, so label it as a proxy wherever it is shown. It suits large cap, flexi cap, ELSS and balanced funds. Mid and small cap funds need their own proxies.
