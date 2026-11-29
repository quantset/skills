#!/usr/bin/env python3
"""Deterministic scoring for the forensic-red-flags skill. Standard library only.

    python forensic_checks.py checks.json            # scorecard and findings as Markdown
    python forensic_checks.py checks.json --json     # every number as JSON

checks.json holds the rows each call in the skill returned, under these keys. Paste a response
whole or only its `data`; statement figures may stay under `values`. Leave a key out, or null,
when the call failed: that check is then NOT ASSESSED.

{
  "today": "2026-11-28",
  "snapshot": {},               # get_company_snapshot
  "income_annual": [],          # get_financial_statements kind="income" period="annual"
  "cash_flow_annual": [],       # get_financial_statements kind="cash_flow" period="annual"
  "income_quarterly": [],       # get_financial_statements kind="income" period="quarterly"
  "earnings": [],               # get_estimates_and_earnings view="earnings"
  "receivables": [],            # get_sec_filings view="company_facts" concept="AccountsReceivableNetCurrent"
  "inventory": [],              # ... concept="InventoryNet"
  "sbc": [],                    # ... concept="ShareBasedCompensation"
  "debt_maturities": [],        # get_sec_filings view="debt_maturities"
  "insider_transactions": [],   # get_sec_filings view="insider_transactions", every page you read
  "insider_next_cursor": null,  # next_cursor of the last insider page you read
  "segments": [],               # get_sec_filings view="segments"
  "etf_exposures": [],          # get_etf_data view="exposures"
  "etf_profiles": [],           # get_etf_data view="profile": the response for each fund the first run asks for
  "etf_profile_errors": []      # symbols whose profile call failed
}

Check 7 takes two runs. The first run names the funds to profile ("profile_these_funds");
add their profile rows and run again.

Every threshold is a constant below. They are screening lines that say "read the filing",
not proof. Print the ones a score rests on, and use the user's own threshold when they give one.
"""
import json
import sys
from datetime import date, timedelta

FISCAL_YEARS = 4
GROWTH_GAP_PTS = 15.0        # receivables or inventory growing this many points faster than revenue
EPS_SPREAD_PCT = 35.0        # Street EPS above GAAP diluted EPS over four quarters
SBC_OF_OCF_PCT = 20.0        # stock-based compensation as a share of operating cash flow
SHARE_CREEP_PCT = 2.0        # growth in diluted shares, and option exercises since the fiscal year end
FULL_YEAR_DAYS = (350, 380)  # a company_facts row this long covers a fiscal year
SCHEDULE_AGE_DAYS = 274      # nine months after the fiscal year end most of y1 has come due
LEVERAGE_X = 3.5             # net debt to EBITDA
FCF_COVER_X = 1.5            # debt due in two years against cash + this many years of free cash flow
DEBT_GAP_PCT = 20.0          # snapshot debt against the schedule total
INSIDER_WINDOW_DAYS = 365    # trades older than this are not scored
CLUSTER_DAYS = 60            # any span of this many days inside the window
OFF_HIGH_PCT = 35.0          # price this far below the 52-week high with no insider buying
ETF_WEIGHT_PCT = 15.0        # a fund holding more than this share of its assets in the stock
ETF_MAX_AGE_DAYS = 365
ETF_FUNDS = 5
CLEAN, WATCH, RED, NA = "CLEAN", "WATCH", "RED FLAG", "NOT ASSESSED"


def rows(value):
    """The rows of one call or several: whole responses, their `data`, or bare rows; line items lifted out of `values`."""
    if value is None:
        return []
    found = []
    for item in value if isinstance(value, list) else [value]:
        if isinstance(item, dict) and "data" in item:
            found += rows(item["data"])
        elif isinstance(item, dict):
            found.append({**item, **(item.get("values") or {})})
    return found


def day(text):
    return date.fromisoformat(str(text)[:10])


def pct(new, old):
    return (new / old - 1) * 100 if new is not None and old else None


def money(value):
    if value is None:
        return "n/a"
    for size, unit in ((1e9, "B"), (1e6, "M")):
        if abs(value) >= size:
            return f"{value / size:,.2f}{unit}"
    return f"{value:,.0f}"


def fiscal_years(statement_rows):
    """Newest first, one row per fiscal year. Rolling twelve-month rows (`form` 10-Q) are not fiscal years."""
    by_month = {}
    for r in statement_rows:
        if r.get("form") == "10-Q" or not r.get("period_end"):
            continue
        key = r["period_end"][:7]
        if key not in by_month or (r.get("form") and not by_month[key].get("form")):
            by_month[key] = r
    return [by_month[k] for k in sorted(by_month, reverse=True)][:FISCAL_YEARS]


def balance_at(facts, period_end):
    """A balance-sheet fact at a fiscal year end: the row for that month with the latest `filed`."""
    found = [f for f in facts if f.get("period_end", "")[:7] == period_end[:7] and f.get("value") is not None]
    return max(found, key=lambda f: f.get("filed") or "")["value"] if found else None


def result(score, numbers, notes=()):
    return {"score": score, "numbers": numbers, "notes": [n for n in notes if n]}


def cash_conversion(income, cash_flow, receivables, inventory):
    cf = {r["period_end"][:7]: r for r in cash_flow}
    if len(income) < 2:
        return result(NA, "fewer than two fiscal years of income rows")
    years = []
    for index in (0, 1):
        if index + 1 >= len(income):
            break
        now, before = income[index], income[index + 1]
        flows = cf.get(now["period_end"][:7], {})
        ocf, fcf, ni = flows.get("operating_cash_flow"), flows.get("free_cash_flow"), now.get("net_income")
        rev_growth = pct(now.get("revenue"), before.get("revenue"))
        gaps = {}
        for name, facts in (("receivables", receivables), ("inventory", inventory)):
            growth = pct(balance_at(facts, now["period_end"]), balance_at(facts, before["period_end"]))
            gaps[name] = growth - rev_growth if growth is not None and rev_growth is not None else None
        years.append({
            "period_end": now["period_end"], "operating_cash_flow": ocf, "free_cash_flow": fcf, "net_income": ni,
            "revenue_growth_pct": rev_growth, "receivables_gap_pts": gaps["receivables"], "inventory_gap_pts": gaps["inventory"],
            "conditions": {
                "operating cash flow below net income": None if ocf is None or ni is None else ocf < ni,
                "receivables outgrew revenue": None if gaps["receivables"] is None else gaps["receivables"] > GROWTH_GAP_PTS,
                "inventory outgrew revenue": None if gaps["inventory"] is None else gaps["inventory"] > GROWTH_GAP_PTS,
            },
            "negative_fcf_with_profit": None if fcf is None or ni is None else fcf < 0 < ni,
        })
    latest = years[0]
    if latest["conditions"]["operating cash flow below net income"] is None:
        return result(NA, f"operating cash flow or net income missing for {latest['period_end']}")
    held = [name for name, on in latest["conditions"].items() if on]
    repeated = [name for name in held if len(years) > 1 and years[1]["conditions"][name]]
    both_negative = len(years) > 1 and latest["negative_fcf_with_profit"] and years[1]["negative_fcf_with_profit"]
    score = RED if repeated or both_negative else WATCH if held else CLEAN
    untested = [name for name, on in latest["conditions"].items() if on is None]
    gap = lambda v: "n/a" if v is None else f"{v:+.1f} pts"
    numbers = (f"FY to {latest['period_end']}: operating cash flow {money(latest['operating_cash_flow'])} vs net income "
               f"{money(latest['net_income'])}; receivables growth minus revenue growth {gap(latest['receivables_gap_pts'])}, "
               f"inventory {gap(latest['inventory_gap_pts'])}")
    notes = [f"Held in the latest fiscal year: {', '.join(held)}." if held else None,
             f"Held in the year before too: {', '.join(repeated)}." if repeated else None,
             "Free cash flow was negative while net income was positive in both years." if both_negative else None,
             f"Not tested (no rows at the fiscal year end): {', '.join(untested)}." if untested else None]
    return {**result(score, numbers, notes), "years": years}


def eps_spread(quarterly, earnings):
    gaap = {r["period_end"][:7]: r["reported_diluted_eps"] for r in quarterly
            if r.get("period_basis") == "discrete_quarter" and r.get("reported_diluted_eps") is not None and r.get("period_end")}
    street = {r["period_end"][:7]: r["actual_eps"] for r in earnings if r.get("actual_eps") is not None and r.get("period_end")}
    matched = sorted(set(gaap) & set(street), reverse=True)
    if len(matched) < 4:
        return result(NA, f"only {len(matched)} quarters have both a GAAP and a Street EPS")
    windows = []
    for start in (0, 4):
        months = matched[start:start + 4]
        if len(months) < 4:
            break
        g, s = sum(gaap[m] for m in months), sum(street[m] for m in months)
        windows.append({"quarters": [months[-1], months[0]], "street_eps": s, "gaap_eps": g,
                        "spread_pct": (s / g - 1) * 100 if g > 0 else None, "gaap_loss_street_profit": g <= 0 < s})
    wide = [w["gaap_loss_street_profit"] or (w["spread_pct"] is not None and w["spread_pct"] > EPS_SPREAD_PCT) for w in windows]
    score = RED if len(wide) == 2 and all(wide) else WATCH if wide[0] else CLEAN
    show = lambda w: (f"Street {w['street_eps']:.2f} vs GAAP {w['gaap_eps']:.2f} "
                      + ("(GAAP loss, Street profit)" if w["gaap_loss_street_profit"] else f"({w['spread_pct']:+.1f}%)" if w["spread_pct"] is not None else "(both losses)"))
    numbers = "last four quarters: " + show(windows[0]) + ("; four before: " + show(windows[1]) if len(windows) > 1 else "; no earlier window")
    return {**result(score, numbers, ["The data shows the gap, not its cause: the reconciliation is in the earnings release."] if wide[0] else []),
            "windows": windows}


def sbc_and_dilution(income, cash_flow, sbc_facts, insiders):
    if not income:
        return result(NA, "no fiscal-year income rows")
    latest = income[0]
    full_year = []
    for f in sbc_facts:
        if f.get("form") == "10-K" and f.get("period_start") and f.get("period_end") and f.get("value") is not None:
            if FULL_YEAR_DAYS[0] <= (day(f["period_end"]) - day(f["period_start"])).days <= FULL_YEAR_DAYS[1]:
                full_year.append(f)
    sbc = max(full_year, key=lambda f: (f["period_end"], f.get("filed") or "")) if full_year else None
    ocf = next((r.get("operating_cash_flow") for r in cash_flow if sbc and r["period_end"][:7] == sbc["period_end"][:7]), None)
    sbc_pct = sbc["value"] / ocf * 100 if sbc and ocf and ocf > 0 else None
    shares = [r.get("weighted_average_diluted_shares") for r in income[:2]]
    creep = pct(shares[0], shares[1]) if len(shares) == 2 else None
    exercised = sum(r.get("shares") or 0 for r in insiders
                    if r.get("transaction_code") == "M" and r.get("transaction_kind", "non_derivative") == "non_derivative"
                    and r.get("transaction_date") and r["transaction_date"][:10] > latest["period_end"])
    exercised_pct = exercised / shares[0] * 100 if shares and shares[0] else None
    if sbc_pct is None and creep is None:
        return result(NA, "no full-year 10-K stock-based compensation row and no diluted share counts")
    heavy, creeping = sbc_pct is not None and sbc_pct > SBC_OF_OCF_PCT, creep is not None and creep > SHARE_CREEP_PCT
    exercising = exercised_pct is not None and exercised_pct > SHARE_CREEP_PCT
    score = RED if heavy and creeping else WATCH if heavy or creeping or exercising else CLEAN
    part = lambda v, suffix: "n/a" if v is None else f"{v:.1f}%{suffix}"
    numbers = (f"SBC {money(sbc['value']) if sbc else 'n/a'} (FY to {sbc['period_end'] if sbc else 'n/a'}) is "
               f"{part(sbc_pct, ' of operating cash flow')}; diluted shares {part(creep, ' year on year') if creep is None else f'{creep:+.1f}% year on year'}; "
               f"insider exercises and conversions since {latest['period_end']}: {exercised:,.0f} shares ({part(exercised_pct, ' of diluted shares')})")
    notes = ["Exercises and conversions are insider rows with code M (the share leg only) dated after the fiscal year end. They add to basic shares; "
             "a diluted count already holds most in-the-money options, so check the next filing's basic share count before calling this new dilution." if exercising else None,
             "No full-year 10-K SBC row was found." if sbc is None else None]
    return {**result(score, numbers, notes), "sbc": sbc and sbc["value"], "sbc_pct_of_ocf": sbc_pct,
            "share_change_pct": creep, "exercised_shares": exercised, "exercised_pct": exercised_pct}


def debt_wall(schedule, snapshot, income, cash_flow, today):
    row = schedule[0] if schedule else None
    buckets = [row.get(k) for k in ("y1", "y2", "y3", "y4", "y5", "after5")] if row else []
    cash = snapshot.get("cash")
    if not row or all(b is None for b in buckets):
        return result(NA, "no debt maturity schedule was found, which is not the same as no debt")
    if cash is None:
        return result(NA, "snapshot cash is empty")
    y = [b or 0 for b in buckets]
    year_end = next((r["period_end"] for r in income if r["period_end"][:4] == str(row.get("year"))), f"{row.get('year')}-12-31")
    aged = (today - day(year_end)).days > SCHEDULE_AGE_DAYS
    due = y[1] + y[2] if aged else y[0] + y[1]
    total, latest = sum(y), income[0] if income else {}
    fcf = next((r.get("free_cash_flow") for r in cash_flow if latest and r["period_end"][:7] == latest["period_end"][:7]), None)
    ebitda, net_debt = latest.get("ebitda"), total - cash
    leverage = net_debt / ebitda if ebitda and ebitda > 0 else None
    red = fcf is not None and due > cash + FCF_COVER_X * fcf
    watch = due > cash or (leverage is not None and leverage > LEVERAGE_X)
    numbers = (f"due in the next two years ({'y2 + y3' if aged else 'y1 + y2'} of the FY{row.get('year')} schedule) {money(due)} "
               f"vs cash {money(cash)}; "
               + (f"net cash {money(-net_debt)} against the schedule total" if net_debt <= 0
                  else f"schedule net debt {money(net_debt)}" + (f" = {leverage:.1f}x EBITDA" if leverage is not None else ", EBITDA n/a")))
    snap_debt = snapshot.get("total_debt")
    notes = [f"The fiscal year of the schedule ended {year_end}, more than nine months ago, so most of y1 has come due: y2 + y3 is used." if aged else None,
             f"Snapshot total_debt {money(snap_debt)} differs from the schedule total {money(total)} by more than {DEBT_GAP_PCT:.0f}%; the schedule is used."
             if snap_debt and total and abs(snap_debt / total - 1) * 100 > DEBT_GAP_PCT else None,
             "Free cash flow for the latest fiscal year is missing, so the RED FLAG test could not run." if fcf is None else None]
    return {**result(RED if red else WATCH if watch else CLEAN, numbers, notes), "due_two_years": due, "schedule_total": total,
            "net_debt": net_debt, "net_debt_to_ebitda": leverage}


def insider_selling(insiders, next_cursor, snapshot, today):
    if not insiders:
        return result(NA, "no insider transaction rows")
    start = today - timedelta(days=INSIDER_WINDOW_DAYS)
    dated = [r for r in insiders if r.get("transaction_date")]
    window = [r for r in dated if day(r["transaction_date"]) >= start and r.get("transaction_kind", "non_derivative") == "non_derivative"]
    who = lambda r: tuple(sorted(o.get("owner_cik") or o.get("owner_name") or "?" for o in r.get("owners") or [])) or ("?",)
    name = lambda r: ", ".join(o.get("owner_name") or "?" for o in r.get("owners") or []) or "?"
    sales, buys = [r for r in window if r.get("transaction_code") == "S"], [r for r in window if r.get("transaction_code") == "P"]
    totals = {}
    for label, flag in (("scheduled (10b5-1)", True), ("discretionary", False), ("not stated", None)):
        part = [r for r in sales if r.get("is_10b5_1") is flag]
        totals[label] = {"sale_dates": len({(who(r), r["transaction_date"]) for r in part}),
                         "shares": sum(r.get("shares") or 0 for r in part), "value": sum(r.get("transaction_value") or 0 for r in part)}
    discretionary = sorted({(day(r["transaction_date"]), who(r), name(r)) for r in sales if r.get("is_10b5_1") is False})
    sellers, repeats, cluster, repeater = 0, 0, "", ""
    for anchor, _, _ in discretionary:
        span = [d for d in discretionary if anchor <= d[0] <= anchor + timedelta(days=CLUSTER_DAYS)]
        people = {d[1] for d in span}
        if len(people) > sellers:
            sellers = len(people)
            cluster = (f"{sellers} insider{'s' if sellers > 1 else ''} sold outside a 10b5-1 plan between {span[0][0]} and {span[-1][0]} "
                       f"({', '.join(sorted({d[2] for d in span}))})")
        for person in people:
            own = sorted({d[0] for d in span if d[1] == person})
            if len(own) > repeats:
                repeats = len(own)
                repeater = f"{next(d[2] for d in span if d[1] == person)} sold on {repeats} dates between {own[0]} and {own[-1]}"
    price, high = snapshot.get("price"), snapshot.get("high_52w")
    off_high = (1 - price / high) * 100 if price and high else None
    no_buying = not buys and off_high is not None and off_high > OFF_HIGH_PCT
    score = RED if sellers >= 3 else WATCH if sellers >= 2 or repeats >= 2 or no_buying else CLEAN
    first, last = min(r["transaction_date"] for r in dated)[:10], max(r["transaction_date"] for r in dated)[:10]
    numbers = (f"discretionary sales in the last {INSIDER_WINDOW_DAYS} days: {totals['discretionary']['sale_dates']} sale dates, "
               f"{money(totals['discretionary']['value'])}; scheduled: {totals['scheduled (10b5-1)']['sale_dates']} dates, "
               f"{money(totals['scheduled (10b5-1)']['value'])}; open-market buys: {len(buys)} rows")
    codes = {}
    for r in window:
        codes[r.get("transaction_code")] = codes.get(r.get("transaction_code"), 0) + 1
    notes = [f"Most insiders selling within {CLUSTER_DAYS} days: {cluster}." if cluster else None,
             f"Most sale dates by one insider within {CLUSTER_DAYS} days: {repeater}." if repeats >= 2 else None,
             f"No insider bought while the price is {off_high:.0f}% below its 52-week high." if no_buying else None,
             f"Rows read run from {first} to {last}; today is {today}. Trades after {last} are not in the data yet." if (today - day(last)).days > 45 else None,
             f"The page was cut off (next_cursor is set): sales before {first} were not read, so the counts are a floor."
             if next_cursor and day(first) > start else None,
             "Rows by code in the window: " + ", ".join(f"{k} {v}" for k, v in sorted(codes.items(), key=lambda kv: str(kv[0]))) + "."]
    return {**result(score, numbers, notes), "window_start": str(start), "totals": totals, "cluster_insiders": sellers,
            "cluster_sale_dates_by_one": repeats, "cluster": cluster, "repeat_seller": repeater, "buy_rows": len(buys),
            "pct_below_52w_high": off_high, "first_row": first, "last_row": last}


def segment_decay(segments, income):
    yearly = {}
    for r in segments:
        if r.get("flow") == "Y" and r.get("revenue") is not None and r.get("year") is not None:
            yearly.setdefault(int(r["year"]), {})[(r.get("axis"), r.get("segment"))] = r["revenue"]
    years = sorted(yearly, reverse=True)[:3]
    if len(years) < 3 or years[0] - years[2] != 2:
        return result(NA, "fewer than three consecutive fiscal years of annual segment rows")
    key = max(yearly[years[0]], key=lambda k: yearly[years[0]][k])
    series = [yearly[y].get(key) for y in years]
    if None in series:
        return result(NA, f"the largest segment ({key[1]}) is not reported in all three fiscal years")
    fell_latest, fell_before = series[0] < series[1], series[1] < series[2]
    total_grew = len(income) >= 3 and income[0].get("revenue") and income[2].get("revenue") and income[0]["revenue"] > income[2]["revenue"]
    score = RED if fell_latest and fell_before and total_grew else WATCH if fell_latest else CLEAN
    numbers = (f"largest segment {key[1]}: {money(series[2])} (FY{years[2]}) -> {money(series[1])} (FY{years[1]}) -> {money(series[0])} (FY{years[0]}), "
               f"{pct(series[0], series[1]):+.1f}% in the latest year")
    notes = ["It fell in both years, and total revenue was "
             + ("higher at the end of the two years than at the start." if total_grew else "not higher at the end of the two years than at the start, so the decline is not masked.")
             if fell_latest and fell_before else None]
    return {**result(score, numbers, notes), "segment": key[1], "revenue_by_year": dict(zip(years, series))}


def etf_crowding(exposures, profiles, failed, today):
    if not exposures:
        return result(NA, "no ETF exposure rows"), []
    seen, funds = set(), []
    for r in sorted(exposures, key=lambda r: (-(r.get("market_value") or 0), len(r.get("fund_symbol") or ""))):
        weight = r.get("weight_pct")
        if weight is None or weight <= ETF_WEIGHT_PCT or not r.get("as_of") or (today - day(r["as_of"])).days > ETF_MAX_AGE_DAYS:
            continue
        if weight in seen:  # share classes of one fund repeat its weight to the last decimal
            continue
        seen.add(weight)
        funds.append(r)
    qualifying, funds = len(funds), funds[:ETF_FUNDS]
    if not funds:
        return result(CLEAN, f"no fund reports more than {ETF_WEIGHT_PCT:.0f}% of its assets in the stock within the last year"), []
    by_symbol = {(p.get("symbol") or "").upper(): p for p in profiles}
    wanted = [f["fund_symbol"] for f in funds]
    missing = [s for s in wanted if s.upper() not in by_symbol and s not in failed]
    if missing:
        return result(NA, "profile these funds, then run again: " + ", ".join(missing)), missing
    geared = []
    for f in funds:
        p = by_symbol.get(f["fund_symbol"].upper())
        multiple = p and p.get("daily_target_multiple")
        if p and (p.get("is_leveraged_or_inverse_index") or (multiple is not None and multiple != 1)):
            geared.append(f"{f['fund_symbol']} ({multiple:g}x daily, {money(f.get('market_value'))} of the stock, as of {f['as_of']})"
                          if multiple is not None else f"{f['fund_symbol']} (leveraged or inverse, {money(f.get('market_value'))}, as of {f['as_of']})")
    numbers = (f"{qualifying} funds hold more than {ETF_WEIGHT_PCT:.0f}% of their assets in the stock; "
               + (f"the {len(funds)} largest positions: " if qualifying > len(funds) else "largest position first: ") + ", ".join(wanted)
               + ("; leveraged or inverse: " + ", ".join(geared) if geared else "; none is leveraged or inverse"))
    notes = ["Context only: this check never returns RED FLAG. The exposure list is capped, so the largest index funds may be missing; do not total it.",
             "Profile call failed for: " + ", ".join(s for s in wanted if s in failed) + "." if any(s in failed for s in wanted) else None]
    return result(WATCH if geared else CLEAN, numbers, notes), []


CHECKS = ("Cash conversion", "GAAP vs Street EPS", "Stock compensation and dilution", "Debt maturity wall",
          "Insider selling", "Segment decay", "Leveraged ETF crowding")


def run(data):
    today = day(data["today"]) if data.get("today") else date.today()
    snapshot = (rows(data.get("snapshot")) or [{}])[0]
    income, cash_flow = fiscal_years(rows(data.get("income_annual"))), fiscal_years(rows(data.get("cash_flow_annual")))
    insiders = rows(data.get("insider_transactions"))
    etf, profile_these = etf_crowding(rows(data.get("etf_exposures")), rows(data.get("etf_profiles")), data.get("etf_profile_errors") or [], today)
    results = [
        cash_conversion(income, cash_flow, rows(data.get("receivables")), rows(data.get("inventory"))),
        eps_spread(rows(data.get("income_quarterly")), rows(data.get("earnings"))),
        sbc_and_dilution(income, cash_flow, rows(data.get("sbc")), insiders),
        debt_wall(rows(data.get("debt_maturities")), snapshot, income, cash_flow, today),
        insider_selling(insiders, data.get("insider_next_cursor"), snapshot, today),
        segment_decay(rows(data.get("segments")), income),
        etf,
    ]
    checks = [{"number": i, "check": name, **r} for i, (name, r) in enumerate(zip(CHECKS, results), 1)]
    tally = {score: sum(c["score"] == score for c in checks) for score in (RED, WATCH, CLEAN, NA)}
    return {"today": str(today), "fiscal_years": [r["period_end"] for r in income], "tally": tally, "checks": checks,
            "profile_these_funds": profile_these}


def markdown(r):
    out = ["**" + ", ".join(f"{count} {score}" for score, count in r["tally"].items() if count) + f"** across 7 checks (as of {r['today']}).", ""]
    if r["profile_these_funds"]:
        out += ["Check 7 is waiting on fund profiles: " + ", ".join(r["profile_these_funds"]) + ". Add them under `etf_profiles` and run again.", ""]
    out += ["| # | Check | Score | Key numbers |", "|---|---|---|---|"]
    out += [f"| {c['number']} | {c['check']} | {c['score']} | {c['numbers']} |" for c in r["checks"]]
    for c in r["checks"]:
        out += [""] + [f"- **{c['number']}. {c['check']}:** {note}" for note in c["notes"]]
    return "\n".join(line for i, line in enumerate(out) if line or (i and out[i - 1]))


if __name__ == "__main__":
    if len(sys.argv) < 2:
        raise SystemExit(__doc__)
    with open(sys.argv[1]) as handle:
        outcome = run(json.load(handle))
    print(json.dumps(outcome, indent=1) if "--json" in sys.argv else markdown(outcome))
