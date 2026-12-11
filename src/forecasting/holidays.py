"""US holiday adjustments for the weekly forecast.

Holiday weeks follow last year's pattern, so no event calendar is needed:

    break week   last year's same week (52 weeks earlier) had 2 or fewer trading
                 days: factor = last year's units that week / a normal week then
    single days  otherwise, one trading day is removed for each holiday the
                 cafe was closed on last year: factor = open days / 5

Holidays are the US federal holidays plus two break periods: Thanksgiving
week (Monday to Friday) and Christmas Eve to New Year's Day. The owner can
override with planned_closures, planned_open and event_multipliers in the
settings file. holiday_plan() returns one row per week with the factor and
the reason, so every adjustment is visible.
"""
import pandas as pd
from pandas.tseries.holiday import USFederalHolidayCalendar, USThanksgivingDay

from .config import Settings


def _holiday_days(start, end) -> pd.Series:
    """Weekday holiday dates between start and end -> (name, last year's date)."""
    lo, hi = pd.Timestamp(start), pd.Timestamp(end)
    fed = USFederalHolidayCalendar().holidays(lo - pd.Timedelta(days=400), hi, return_name=True)
    days = {}
    for d, name in fed.items():
        if lo <= d <= hi:
            prev = fed[(fed == name) & (fed.index.year == d.year - 1)]
            days[d] = (name, prev.index[0] if len(prev) else None)
    for year in range(lo.year - 1, hi.year + 1):
        tg = USThanksgivingDay.dates(f"{year}-01-01", f"{year}-12-31")[0]
        tg_prev = USThanksgivingDay.dates(f"{year - 1}-01-01", f"{year - 1}-12-31")[0]
        for k in range(-3, 2):                                   # Monday to Friday of that week
            d = tg + pd.Timedelta(days=k)
            if lo <= d <= hi:
                days.setdefault(d, ("Thanksgiving week", tg_prev + pd.Timedelta(days=k)))
        for d in pd.date_range(f"{year}-12-24", f"{year + 1}-01-01"):
            if lo <= d <= hi:
                days.setdefault(d, ("Christmas to New Year", d - pd.DateOffset(years=1)))
    out = pd.Series(days, dtype=object).sort_index()
    return out[[d.weekday() < 5 for d in out.index]] if len(out) else out


def holiday_plan(target_weeks, df: pd.DataFrame, cal: pd.DataFrame, cfg: Settings) -> pd.DataFrame:
    """Factor for each target week (Mondays).

    df:  sales lines from load_sales (open days are dates with any sales)
    cal: week calendar from build_week_calendar (history)
    """
    weeks = [pd.Timestamp(w) for w in target_weeks]
    std = cfg.standard_week_days
    open_dates = set(pd.to_datetime(df["date"]).dt.normalize().unique())
    first, last = pd.to_datetime(df["date"]).min(), pd.to_datetime(df["date"]).max()
    c = cal.set_index("week_start")
    clean = c[c["is_clean"]]["norm_total_qty"]

    closures = {pd.Timestamp(d) for d in cfg.planned_closures}
    opens = {pd.Timestamp(d) for d in cfg.planned_open}
    mults = {pd.Timestamp(d): float(v) for d, v in cfg.event_multipliers.items()}
    hol = _holiday_days(min(weeks), max(weeks) + pd.Timedelta(days=6)) if cfg.use_holidays and weeks else pd.Series(dtype=object)

    rows = []
    for w in weeks:
        days = [w + pd.Timedelta(days=i) for i in range(std)]
        factor, reasons, removed = 1.0, [], set()

        ly = w - pd.Timedelta(weeks=52)
        is_break, trading = False, std
        if cfg.use_holidays and ly in c.index and any(d in hol.index for d in days):
            ly_days = int(c.at[ly, "open_days"])
            if ly_days <= 2:
                normal = clean[clean.index < ly].tail(12).mean()
                if pd.notna(normal) and normal > 0:
                    factor = float(c.at[ly, "total_qty"]) / normal
                    is_break, trading = True, ly_days
                    reasons.append(f"break week: {ly_days} trading day(s) the same week last year")

        if not is_break:
            for d in days:
                if d in hol.index:
                    name, d_ly = hol[d]
                    if (d_ly is not None and first <= d_ly <= last and d_ly.weekday() < 5
                            and d_ly not in open_dates):
                        removed.add(d)
                        reasons.append(f"{name}: closed last year")
            for d in days:
                if d in closures:
                    removed.add(d)
                    reasons.append(f"planned closure {d.date()}")
            for d in days:
                if d in opens and d in removed:
                    removed.discard(d)
                    reasons.append(f"planned open {d.date()}")
            trading = std - len(removed)
            factor = trading / std

        for d in days + [w + pd.Timedelta(days=5), w + pd.Timedelta(days=6)]:
            if d in mults:
                factor *= mults[d]
                reasons.append(f"event x{mults[d]:g} on {d.date()}")

        rows.append({"week_start": w, "trading_days": trading, "factor": round(factor, 3),
                     "reason": "; ".join(reasons) or "normal week"})
    return pd.DataFrame(rows)


def factors(plan: pd.DataFrame) -> dict:
    """{week_start: factor} for forecast_items(events=...)."""
    return dict(zip(plan["week_start"], plan["factor"]))
