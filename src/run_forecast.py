"""Run the weekly forecast and its evaluation.

Usage (from the repository root):
    python src/make_synthetic_data.py                    # once, to create the sample data
    python src/run_forecast.py                           # walk-forward test + next weeks
    python src/run_forecast.py --live                    # next weeks only, holidays applied
    python src/run_forecast.py --study-end 2025-08-18    # freeze at that date, score the weeks after
    python src/run_forecast.py --settings data/settings.json --today 2026-11-09

Outputs go to reports/output/ (git-ignored):
    accuracy.csv             error of the model and two benchmarks, by level (walk-forward test)
    coverage.csv             share of past weeks that fell inside the likely range
    forecast.csv             next weeks per item (POS names), with likely range and a planning rating
    holiday_plan.csv         holiday factor and reason for each forecast week
    inventory_forecast.csv   the same forecast with recipe (BOM) names, for the inventory model
    inventory_name_map.csv   POS name -> recipe name and share, so the mapping can be checked
    out_of_sample.csv        with --study-end: forecast vs actual for every scored week
"""
import argparse
import sys
import time
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from forecasting.config import load_settings                                   # noqa: E402
from forecasting.data_prep import (build_panel, build_week_calendar, load_sales,  # noqa: E402
                                   select_items, weekly_series)
from forecasting.evaluation import accuracy_table, nested_coverage, run_folds, wape  # noqa: E402
from forecasting.export import inventory_forecast, name_map                      # noqa: E402
from forecasting.holidays import factors, holiday_plan                           # noqa: E402
from forecasting.model import flat_recursive, forecast_items                     # noqa: E402


def rating(forecast, lo, hi, recent_avg, min_units):
    half_width = (hi - lo) / 2 / max(forecast, 0.1) * 100
    if recent_avg < min_units or half_width > 80:
        return "red: use a par level"
    return "green: plan from the number" if half_width <= 40 else "amber: plan from the range"


def prepare(cfg, until=None):
    """Load, clean and test; with `until`, only data up to that date is used."""
    df = load_sales(cfg)
    if until is not None:
        df = df[df["date"] <= until]
    cal = build_week_calendar(df, cfg)
    items = select_items(df, cfg)
    panel = build_panel(df, items, cal)
    store, rev = weekly_series(df, panel, cal, cfg)
    folds = run_folds(panel, store, rev, items, cfg)
    return dict(df=df, cal=cal, items=items, panel=panel, store=store, rev=rev, folds=folds)


def forecast_weeks(ctx, cfg, weeks):
    """Item forecasts for `weeks` (Mondays) from the end of ctx's data, with holiday factors,
    likely ranges from past misses (scaled by the factor) and a planning rating."""
    plan = holiday_plan(weeks, ctx["df"], ctx["cal"], cfg)
    f = factors(plan)
    store, panel, items = ctx["store"], ctx["panel"], ctx["items"]
    fc = forecast_items(panel, store, items, store.index.max() + pd.Timedelta(days=7), max(weeks),
                        cfg.level_window, cfg.share_window, events=f)
    fc = fc[fc["week_start"].isin(weeks)].copy()
    fc["factor"] = fc["week_start"].map(f).fillna(1.0)
    q = ctx["folds"][ctx["folds"]["level"] == "item"].groupby("name")["resid"].quantile(
        list(cfg.range_quantiles)).unstack()
    q.columns = ["q_lo", "q_hi"]
    fc = fc.join(q, on="item")
    fc["low"] = (fc["forecast_qty"] + fc["q_lo"] * fc["factor"]).clip(lower=0).round(1)
    fc["high"] = (fc["forecast_qty"] + fc["q_hi"] * fc["factor"]).clip(lower=0).round(1)
    wide = panel.pivot(index="week_start", columns="item", values="qty")[items].loc[store.index]
    recent = wide.tail(12).mean()
    fc["rating"] = [rating(r.forecast_qty, r.low, r.high, recent[r.item], cfg.min_weekly_units)
                    for r in fc.itertuples()]
    return fc, plan


def write_forecast(out, fc, plan, items, cfg):
    cols = ["week_start", "item", "forecast_qty", "low", "high", "rating"]
    fc[cols].to_csv(out / "forecast.csv", index=False)
    plan.to_csv(out / "holiday_plan.csv", index=False)
    inventory_forecast(fc[cols], cfg).to_csv(out / "inventory_forecast.csv", index=False)
    name_map(items, cfg).to_csv(out / "inventory_name_map.csv", index=False)


def out_of_sample(cfg, study_end, out):
    """Freeze the model at study_end and score it, without re-running, on every later week."""
    train = prepare(cfg, until=study_end)
    full_df = load_sales(cfg)
    full_cal = build_week_calendar(full_df, cfg)
    last = full_cal.loc[full_cal["open_days"] > 0, "week_start"].max()
    scored = full_cal[(full_cal["week_start"] > study_end) & (full_cal["open_days"] > 0)
                      & ~full_cal["is_trailing_partial"]]["week_start"].tolist()
    if not scored:
        raise SystemExit(f"No complete weeks after {study_end.date()} (data ends {last.date()}).")
    fc, plan = forecast_weeks(train, cfg, scored)

    # actual units as sold (not scaled to 5 days), because the forecast already includes holidays
    items = train["items"]
    sold = full_df[full_df["item"].isin(items)].groupby(["week_start", "item"])["qty"].sum()
    fc["actual"] = [float(sold.get((r.week_start, r.item), 0.0)) for r in fc.itertuples()]
    walkin = full_df[~full_df["item"].isin(cfg.custom_order_items)
                     & ~full_df["category"].isin(cfg.exclude_categories)]
    rev_actual = walkin.groupby("week_start")["net_sales"].sum()

    # benchmark: carry the last training week forward, as sold
    last_train = train["store"].index.max()
    last_sold = train["df"][train["df"]["item"].isin(items)].groupby(["week_start", "item"])["qty"].sum()
    fc["last_week"] = [float(last_sold.get((last_train, i), 0.0)) for i in fc["item"]]
    last_rev = float(rev_actual.get(last_train, np.nan))

    f = factors(plan)
    rev_path = flat_recursive(train["rev"], len(pd.date_range(last_train + pd.Timedelta(days=7),
                                                             max(scored), freq="7D")), cfg.level_window)
    rev_weeks = list(pd.date_range(last_train + pd.Timedelta(days=7), max(scored), freq="7D"))
    rev_fc = pd.Series([p * f.get(w, 1.0) for w, p in zip(rev_weeks, rev_path)], index=rev_weeks)

    tot = fc.groupby("week_start")[["forecast_qty", "low", "high", "actual", "last_week"]].sum()
    s = train["folds"][train["folds"]["level"] == "store"]["resid"].quantile(list(cfg.range_quantiles))
    tot["factor"] = tot.index.map(f).fillna(1.0)
    tot["low"] = (tot["forecast_qty"] + s.iloc[0] * tot["factor"]).clip(lower=0)
    tot["high"] = tot["forecast_qty"] + s.iloc[1] * tot["factor"]
    tot["revenue_forecast"] = rev_fc.reindex(tot.index)
    tot["revenue_actual"] = rev_actual.reindex(tot.index)

    rows = [
        ("total units", wape(tot["forecast_qty"], tot["actual"]), wape(tot["last_week"], tot["actual"]),
         ((tot["actual"] >= tot["low"]) & (tot["actual"] <= tot["high"])).mean()),
        ("walk-in revenue", wape(tot["revenue_forecast"], tot["revenue_actual"]),
         wape([last_rev] * len(tot), tot["revenue_actual"]), np.nan),
        ("single items", wape(fc["forecast_qty"], fc["actual"]), wape(fc["last_week"], fc["actual"]),
         ((fc["actual"] >= fc["low"]) & (fc["actual"] <= fc["high"])).mean()),
    ]
    res = pd.DataFrame(rows, columns=["level", "model_wape", "last_week_wape", "inside_range"])
    res[["model_wape", "last_week_wape", "inside_range"]] *= 100
    by_rating = fc.assign(r=fc["rating"].str.split(":").str[0]).groupby("r").apply(
        lambda g: pd.Series({"items": g["item"].nunique(), "wape_pct": wape(g["forecast_qty"], g["actual"]) * 100}),
        include_groups=False)

    print(f"\nOut-of-sample test: model frozen on {study_end.date()}, scored on {len(scored)} later weeks "
          f"({min(scored).date()} to {max(scored).date()}), never re-run in between")
    print(res.round(1).to_string(index=False))
    print(f"\n{tot['forecast_qty'].sum():,.0f} units forecast vs {tot['actual'].sum():,.0f} sold")
    print("\nError by planning rating:")
    print(by_rating.round(1).to_string())
    held = plan[plan["factor"] != 1]
    if len(held):
        print("\nHoliday adjustments in the scored weeks:")
        print(held.to_string(index=False))

    fc.to_csv(out / "out_of_sample.csv", index=False)
    res.to_csv(out / "out_of_sample_summary.csv", index=False)
    plan.to_csv(out / "holiday_plan.csv", index=False)


def main():
    ap = argparse.ArgumentParser(description="Weekly item-level demand forecast")
    ap.add_argument("--settings", default=None, help="JSON settings file (default: see config.py)")
    ap.add_argument("--today", default=None, help="forecast date, YYYY-MM-DD (default: day after the data ends)")
    ap.add_argument("--weeks", type=int, default=4, help="weeks to forecast after today")
    ap.add_argument("--live", action="store_true", help="skip the printed test; forecast the next weeks only")
    ap.add_argument("--study-end", default=None, help="YYYY-MM-DD: freeze the model then and score the weeks after")
    ap.add_argument("--out", default="reports/output")
    a = ap.parse_args()
    t0 = time.time()
    cfg = load_settings(a.settings)
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)

    if a.study_end:
        out_of_sample(cfg, pd.Timestamp(a.study_end), out)
        print(f"\nWritten to {out}/ ({time.time() - t0:.0f}s)")
        return

    ctx = prepare(cfg)
    cal, store, folds, items = ctx["cal"], ctx["store"], ctx["folds"], ctx["items"]
    print(f"{len(ctx['df']):,} sales lines, {int(cal['is_clean'].sum())} clean weeks of {len(cal)}, {len(items)} items")

    if not a.live:
        acc = accuracy_table(folds)
        cov = nested_coverage(folds, *cfg.range_quantiles, min_weeks=cfg.min_range_weeks)
        cov = (cov.groupby("level")["inside"].mean() * 100).rename("inside_range_pct").to_frame()
        print(f"\nWalk-forward test: {folds['origin'].nunique()} origins, up to {cfg.max_horizon} weeks ahead")
        print(acc.round(1).to_string())
        print("\nShare of later weeks inside the likely range (built only from earlier misses):")
        print(cov.round(1).to_string())
        acc.to_csv(out / "accuracy.csv")
        cov.to_csv(out / "coverage.csv")

    last_clean = store.index.max()
    today = pd.Timestamp(a.today) if a.today else last_clean + pd.Timedelta(days=7)
    next_week = today + pd.Timedelta(days=(7 - today.weekday()) % 7 or 7)
    weeks = list(pd.date_range(next_week, periods=a.weeks, freq="7D"))
    fc, plan = forecast_weeks(ctx, cfg, weeks)
    write_forecast(out, fc, plan, items, cfg)
    held = plan[plan["factor"] != 1]
    if len(held):
        print("\nHoliday adjustments:")
        print(held.to_string(index=False))
    print(f"\nForecast for {weeks[0].date()} to {weeks[-1].date()} written to {out}/ ({time.time() - t0:.0f}s)")


if __name__ == "__main__":
    main()
