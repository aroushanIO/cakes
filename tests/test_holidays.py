"""Small checks for the holiday adjustments (run with: python -m pytest tests)."""
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from forecasting.config import Settings                 # noqa: E402
from forecasting.data_prep import build_week_calendar   # noqa: E402
from forecasting.holidays import holiday_plan           # noqa: E402


def sales(start, end, closed=()):
    """One sale of 10 units every weekday from start to end, except the closed dates."""
    days = [d for d in pd.date_range(start, end) if d.weekday() < 5 and d not in pd.to_datetime(list(closed))]
    df = pd.DataFrame({"date": days, "item": "Item", "qty": 10.0, "category": "C", "net_sales": 30.0})
    df["week_start"] = df["date"] - pd.to_timedelta(df["date"].dt.weekday, unit="D")
    return df


def plan_for(df, week, **settings):
    cfg = Settings(**settings)
    return holiday_plan([pd.Timestamp(week)], df, build_week_calendar(df, cfg), cfg).iloc[0]


def test_break_week_scales_down():
    # last year's Thanksgiving week (25 Nov 2024) had only the Monday open
    df = sales("2024-06-03", "2025-08-29", closed=pd.date_range("2024-11-26", "2024-11-29"))
    row = plan_for(df, "2025-11-24")
    assert row["factor"] < 1
    assert "break week" in row["reason"]


def test_single_holiday_closed_last_year_removes_a_day():
    df = sales("2024-06-03", "2025-08-29", closed=["2024-09-02"])       # Labor Day 2024 closed
    row = plan_for(df, "2025-09-01")                                     # Labor Day 2025
    assert row["trading_days"] == 4 and row["factor"] == 0.8


def test_holiday_open_last_year_is_not_removed():
    df = sales("2024-06-03", "2025-08-29")
    assert plan_for(df, "2025-09-01")["factor"] == 1.0


def test_planned_closure_removes_a_day():
    df = sales("2024-06-03", "2025-08-29")
    row = plan_for(df, "2025-10-13", planned_closures=["2025-10-15"])
    assert row["trading_days"] == 4


def test_planned_open_cancels_a_closure():
    df = sales("2024-06-03", "2025-08-29", closed=["2024-09-02"])
    row = plan_for(df, "2025-09-01", planned_open=["2025-09-01"])
    assert row["factor"] == 1.0
