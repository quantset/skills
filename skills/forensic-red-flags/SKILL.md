---
name: forensic-red-flags
description: "Runs a 7-point forensic check from SEC filings: cash conversion against net income, GAAP versus adjusted EPS, stock-based compensation and dilution, the 24-month debt wall, insider selling with Rule 10b5-1 flags, segment decay and ETF crowding. Use when the user asks about accounting red flags, earnings quality, aggressive accounting, dilution, insider selling or a short-seller style audit. Covers 36,000+ companies and 127M+ SEC filing facts. Free to try with mw_demo."
metadata: {"clawdbot":{"emoji":"🔍","os":["darwin","linux","win32"]}}
---

# Forensic Accounting & Red-Flag Audit Skill (Powered by QuantSet)

Audit an issuer across **7 screening checks** from SEC XBRL facts, Form 4 Rule 10b5-1 flags, debt maturity walls, and share counts. Score each check `CLEAN`, `WATCH`, `RED FLAG`, or `NOT ASSESSED` (never score a check `CLEAN` when its inputs are missing). Thresholds are screening lines ("read the filing"), not proof.

## Data Rules

- Statement figures sit under `values`; `period_end`, `period_basis`, `form`, `currency`, `available_at` and `accession` sit on the row. Cite `available_at` only on the newest period.
- Drop `form` `10-Q` rows from `period="annual"` to isolate fiscal years. Use quarterly rows only when `period_basis` is `discrete_quarter`.
- `company_facts` rows arrive unordered and repeat across filings: pass `start` to bound the window and keep the latest `filed` row per period (`10-K` full-year span for flow concepts; point-in-time `period_end` for balance concepts).
- Show `null` as `n/a` (never `0` or memory). On `unsupported_instrument`, mark `NOT ASSESSED (US listings only)`.

## Step 1: Pull the Rows for the 7 Checks

Pass `workflow="forensic-red-flags"` on every call (REST: `X-Workflow-Id: forensic-red-flags`). The dates below are samples: set each `start` to today's date that many years earlier, as its line says.

**Shared (used by several checks):**
- `get_company_snapshot(ticker="us:NVDA")` → `price`, `latest_date`, `high_52w`, `cash`, `total_debt`, `market_cap_b`, `financial_currency`
- `get_financial_statements(tickers=["us:NVDA"], kind="income", period="annual", limit_per_instrument=8)` → `period_end`, `form`, `revenue`, `net_income`, `ebitda`, `weighted_average_diluted_shares`, `available_at`, `accession`
- `get_financial_statements(tickers=["us:NVDA"], kind="cash_flow", period="annual", limit_per_instrument=8)` → `period_end`, `form`, `operating_cash_flow`, `free_cash_flow`

1. **Cash conversion** (operating cash flow against net income; receivables and inventory growth against revenue growth). Set `start` four years back:
   - `get_sec_filings(view="company_facts", ticker="us:NVDA", concept="AccountsReceivableNetCurrent", start="2021-01-01", limit=200)` → `value`, `period_end`, `form`, `filed`
   - `get_sec_filings(view="company_facts", ticker="us:NVDA", concept="InventoryNet", start="2021-01-01", limit=200)` → `value`, `period_end`, `form`, `filed`
2. **GAAP vs. Street EPS** (the Street's EPS against GAAP diluted EPS over the last four quarters and the four before):
   - `get_financial_statements(tickers=["us:NVDA"], kind="income", period="quarterly", limit_per_instrument=12)` → `period_end`, `period_basis`, `reported_diluted_eps`
   - `get_estimates_and_earnings(view="earnings", ticker="us:NVDA", limit=8)` → `period_end`, `actual_eps`, `estimated_eps`
3. **Stock-based compensation and dilution** (SBC against operating cash flow, diluted share growth, option exercises since the fiscal year end). Set `start` three years back:
   - `get_sec_filings(view="company_facts", ticker="us:NVDA", concept="ShareBasedCompensation", start="2022-01-01", limit=200)` → `value`, `period_start`, `period_end`, `form`, `filed`, `accession`
4. **Debt maturity wall** (debt due in the next two years against cash and free cash flow):
   - `get_sec_filings(view="debt_maturities", ticker="us:NVDA", limit=1)` → `year`, `y1`, `y2`, `y3`, `y4`, `y5`, `after5`
5. **Insider selling** (open-market sales outside Rule 10b5-1 plans, clustered in time). Set `start` one year back:
   - `get_sec_filings(view="insider_transactions", ticker="us:NVDA", start="2025-01-15", limit=500)` → `transaction_date`, `transaction_code`, `is_10b5_1`, `shares`, `price_per_share`, `transaction_value`, `owners`, `filing_date`, `accession`
   - Rows arrive newest first. If `next_cursor` is not `null`, the oldest trades in the year are missing: read one more page with `cursor` set to it, and pass the last `next_cursor` to the script.
   - `get_sec_filings(view="form_144", ticker="us:NVDA", start="2025-01-15")` → `seller_name`, `shares_to_be_sold`, `aggregate_market_value_usd`, `approx_sale_date`, `filing_date` (planned sales, not scored: report the notices whose `filing_date` is after the newest `transaction_date`, or say there are none).
6. **Segment decay** (the largest segment's revenue over three fiscal years beside total revenue):
   - `get_sec_filings(view="segments", ticker="us:NVDA", limit=100)` → `segment`, `period`, `flow`, `year`, `quarter`, `revenue`
7. **Leveraged ETF crowding** (context only):
   - `get_etf_data(ticker="us:NVDA", view="exposures", limit=60)` → `fund_symbol`, `fund_name`, `weight_pct`, `market_value`, `as_of`
   - Then, for each fund the script names: `get_etf_data(ticker="us:IVV", view="profile")` → `fund_category`, `is_leveraged_or_inverse_index`, `daily_target_multiple`, `net_assets_usd`

## Step 2: Run `scripts/forensic_checks.py`

Save the rows of each call under the key the script's header names, add today's date, and run `python scripts/forensic_checks.py checks.json` ([scripts/forensic_checks.py](scripts/forensic_checks.py) picks the fiscal years, matches quarters, applies every threshold and window, and returns the score and key numbers for all 7 checks). The first run names the funds to profile for check 7; add those profile rows and run it again. Use its scores as they come: do not rescore a check by eye. Print the thresholds a `WATCH` or `RED FLAG` rests on, and use the user's own threshold when they give one. If you cannot run Python, read the script and apply the same rules by hand.

## Conclusion & Worked Example

Answer in the first sentence with the scorecard tally and the sharpest numeric flags, followed by the 7-row scorecard table, short numeric notes on **`WATCH`/`RED FLAG` checks only** (skip paragraphs on `CLEAN` checks), 3 measurable next-filing tripwires, and a `Sources` table (one row per call: what it supplied, the date the figure describes, and the filing date and SEC `accession` where the row carries them), ending with `Data: QuantSet (https://quantset.dev), retrieved [date]`. *(Not investment advice.)*

> **Worked opening (`us:TSLA`, a run on 2026-11-28; every number and score in yours comes from this run's script output):**
> No red flags, five to watch: Tesla scores **5 WATCH and 2 CLEAN**. Street EPS (`$1.72`) exceeded GAAP diluted EPS (`$0.91`) by **89%** over the last four quarters (**WATCH**; the four before were +26.7%), insider option exercises since the fiscal year end cover 304.1M shares, **8.6%** of diluted shares (**WATCH**), and Automotive revenue fell **6.3%** in FY2025 after falling in FY2024 (**WATCH**), while operating cash flow (`$14.75B`) covered net income (`$3.79B`) almost four times (**CLEAN**).

## Access & Continuation

Result first, offer second (sign-up, MCP OAuth, and checkout steps live in the bundled [../quantset/SKILL.md](../quantset/SKILL.md) and [../quantset/references/mcp.md](../quantset/references/mcp.md)).
- When `insufficient_access` says an endpoint is "not part of the sandbox", mark that check `NOT ASSESSED` and name the call. Hand over the result before saying anything about accounts.
- When `insufficient_access` says the listing is "outside the sandbox" (`403`), stop calling and offer to either run this same analysis right now on a sample company (`us:NVDA`, `us:AAPL`, `us:MSFT`, `us:IVV`, `global:SHEL.L`, `global:1301.T`, `global:RELIANCE.NS`, `crypto:BTCUSDT`, `index:SPX`) or set up a free trial key; do not ask for an email before the user says yes.
- On `402` (`insufficient_credits`), state what was unfinished. Create a checkout link only when the user asks to continue.
