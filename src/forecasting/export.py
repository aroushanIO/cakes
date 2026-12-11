"""Hand-off to the inventory model (README section 4.2).

The inventory framework reads the forecast by recipe (BOM) name, not by the
point-of-sale name. inventory_forecast() renames items with
inventory_name_map (several POS items may map to one recipe, and are summed),
then splits drinks sold hot and iced with drink_splits; low and high are
split the same way. The inventory side then uses:

    daily demand  = weekly forecast / 7
    safety stock  = high - forecast
"""
import pandas as pd

from .config import Settings

_WORST = {"green": 0, "amber": 1, "red": 2}


def _worst(ratings: pd.Series) -> str:
    return max(ratings, key=lambda r: _WORST.get(str(r).split(":")[0], 0))


def name_map(items: list, cfg: Settings) -> pd.DataFrame:
    """One row per (POS name, recipe name, share): the mapping, so it can be checked."""
    rows = []
    for item in items:
        recipe = cfg.inventory_name_map.get(item, item)
        for name, share in cfg.drink_splits.get(recipe, {recipe: 1.0}).items():
            rows.append({"pos_name": item, "recipe_name": name, "share": float(share)})
    return pd.DataFrame(rows)


def inventory_forecast(fc: pd.DataFrame, cfg: Settings) -> pd.DataFrame:
    """fc: week_start, item, forecast_qty, low, high, rating (POS names).
    Returns the same columns with recipe names."""
    m = name_map(sorted(fc["item"].unique()), cfg)
    out = fc.merge(m, left_on="item", right_on="pos_name")
    for col in ("forecast_qty", "low", "high"):
        out[col] = out[col] * out["share"]
    out = (out.groupby(["week_start", "recipe_name"], as_index=False)
           .agg(forecast_qty=("forecast_qty", "sum"), low=("low", "sum"), high=("high", "sum"),
                rating=("rating", _worst))
           .rename(columns={"recipe_name": "item"}))
    out[["forecast_qty", "low", "high"]] = out[["forecast_qty", "low", "high"]].round(1)
    return out[["week_start", "item", "forecast_qty", "low", "high", "rating"]]
