# Benchmarks by fund category

Each fund category has a standard **Tier 1 benchmark** (an index, usually a Total Return Index, TRI).
The list below comes from Gaurav's reference. Large cap, mid cap, flexi cap, ELSS, balanced advantage, aggressive hybrid and arbitrage were spot-checked against AMC factsheets. Verify the rest against AMFI's Tier 1 list before showing them in the app.

## How we use them in v1

- The category of a fund decides its benchmark.
- We do not have index values (TRI history) yet. Until we do, a **proxy** can stand in: a Direct Growth index fund that tracks the same index. A proxy trails its index by costs and tracking error, so the app must label it as a proxy.
- Where no benchmark data exists, the app says "benchmark not available" and shows nothing. It never substitutes a different benchmark silently.

## What is wired in v1

`apps/api/app/services/benchmarks.py` maps a fund's category to a proxy index fund:

| Category | Shown as | Proxy fund | Kind |
|---|---|---|---|
| Mid Cap | Nifty Midcap 150 TRI | 153401 | Tier 1 |
| Small Cap | Nifty Smallcap 250 TRI | 148519 | Tier 1 |
| Large & Mid Cap | Nifty LargeMidcap 250 TRI | 152976 | Tier 1 |
| Large Cap, Flexi Cap, ELSS, Multi Cap | Nifty 50 TRI (additional benchmark) | 120716 | Additional |

Large Cap, Flexi Cap, ELSS and Multi Cap use the additional benchmark because we have no index fund yet for their Tier 1 benchmarks (Nifty 100, Nifty 500, Nifty 500 Multicap 50:25:25). The app says so in `benchmark_note`.
The proxy funds are in `scripts/resolved_schemes.json`. Load them with `python scripts/ingest_nav_data.py`. Until they are loaded, a fund simply shows no benchmark comparison.

## Equity

| Category | Tier 1 benchmark | Proxy found so far (Direct Growth) |
|---|---|---|
| Large Cap | Nifty 100 TRI or BSE 100 TRI | none yet |
| Large & Mid Cap | Nifty LargeMidcap 250 TRI | Mirae Asset Nifty LargeMidcap 250 Index Fund (152976) |
| Mid Cap | Nifty Midcap 150 TRI | Kotak Nifty Midcap 150 Index Fund (153401) |
| Small Cap | Nifty Smallcap 250 TRI | Nippon India Nifty Smallcap 250 Index Fund (148519), SBI Nifty Smallcap 250 Index Fund (150677) |
| Multi Cap | Nifty 500 Multicap 50:25:25 TRI | none yet |
| Flexi Cap / Focused / ELSS | Nifty 500 TRI or BSE 500 TRI | none yet |
| Value / Contra / Dividend Yield | Nifty 500 TRI (Tier 1), plus a style index such as Nifty500 Value 50 TRI or Nifty Dividend Opportunities 50 TRI (Tier 2) | none yet |
| Sectoral / Thematic | The matching sector index (Nifty Bank, IT, Pharma, Infrastructure and others, as TRI) | none yet |

Nifty 50 TRI is also an AMFI additional benchmark for equity schemes. UTI Nifty 50 Index Fund Direct Growth (120716) is already in our data and can serve as that additional benchmark proxy.

## Debt

| Category | Benchmark |
|---|---|
| Overnight and Liquid | CRISIL Liquid Debt Index, or NIFTY Liquid Index |
| Ultra Short, Low Duration, Money Market | CRISIL Ultra Short Duration Debt Index, CRISIL Low Duration Debt Index, or NIFTY Money Market Index |
| Short, Medium and Long Duration | CRISIL Short Duration Debt Index, CRISIL Medium Duration Debt Index, or NIFTY Composite Debt Index |
| Corporate Bond and Banking and PSU | CRISIL Corporate Bond Index, or NIFTY Banking & PSU Debt Index |
| Gilt | CRISIL Dynamic Gilt Index, or NIFTY All Duration G-Sec Index |
| Credit Risk and Dynamic Bond | CRISIL Credit Risk Debt Index, and CRISIL Dynamic Bond Index |

## Hybrid

| Category | Benchmark |
|---|---|
| Aggressive Hybrid | CRISIL Hybrid 35+65 Aggressive Index, or NIFTY 50 Hybrid Composite Debt 65:35 Index |
| Conservative Hybrid | CRISIL Hybrid 85+15 Conservative Index, or NIFTY 50 Hybrid Composite Debt 15:85 Index |
| Balanced Advantage | NIFTY 50 Hybrid Composite Debt 50:50 Index, or CRISIL Hybrid 50+50 Moderate Index |
| Equity Savings | NIFTY Equity Savings Index |
| Arbitrage | NIFTY 50 Arbitrage Index |
| Multi-Asset and Life Cycle | Custom blends, such as Nifty 500, CRISIL Composite Bond and the domestic gold price, matched to the fund's asset mix |

## Open question: where do index values come from?

Fund NAVs come from AMFI. Index values do not. Options to check:
1. Download TRI history from the index providers (NSE Indices, BSE) and store it ourselves.
2. Use index funds as proxies, as above, which needs no new data source.
3. For debt and hybrid categories, where many indices are CRISIL blends, show "benchmark not available" in v1, or compare with the category median once the full fund universe is loaded.

Recommendation: option 2 for equity in v1, option 3 for debt and hybrid, and research option 1 after launch.
