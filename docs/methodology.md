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
`rf_per_period = (1 + rf_annual) ^ (1 / periods_per_year) - 1`. `None` if the standard deviation is 0.

## Sortino ratio

Like Sharpe, but only falls below the target count as risk.

```
target             = (1 + rf_annual) ^ (1 / periods_per_year) - 1
downside_deviation = sqrt( mean( min(0, return - target) ^ 2 ) )     over ALL returns
Sortino            = (mean(return) - target) / downside_deviation * sqrt(periods_per_year)
```

The mean divides by the total number of returns, not only the bad periods. `None` if no return fell below the target.

## Known limitations

- Sharpe still uses a fixed minimum of 12 returns. For daily data that is far too small. Moving it to the shared minimum above is a small follow-up.
- Metrics are historical observations, not predictions.
