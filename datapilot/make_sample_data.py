"""Generate sample_data/sales_2026.csv (12,480 rows, with unit_cost for profit) with a built-in September Electronics drop in South."""
import logging
from pathlib import Path

import numpy as np
import pandas as pd

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)
rng = np.random.default_rng(42)
PRODUCTS = {
    "Electronics": [("Earbuds X2", 1999), ("Smartwatch Lite", 3499), ("Power Bank 10k", 1299)],
    "Grocery": [("Millet Mix 1kg", 249), ("Cold Pressed Oil 1L", 399), ("Basmati Rice 5kg", 699)],
    "Fashion": [("Cotton Kurta", 899), ("Denim Jeans", 1499), ("Running Shoes", 2499)],
    "Home": [("Steel Bottle", 499), ("Bedsheet Set", 1199), ("Pressure Cooker", 1899)],
}
REGIONS = ["North", "South", "East", "West"]
# Cost as a share of price, per product (fixed, so profit is reproducible).
COST_SHARE = {"Earbuds X2": 0.62, "Smartwatch Lite": 0.70, "Power Bank 10k": 0.55,
              "Millet Mix 1kg": 0.72, "Cold Pressed Oil 1L": 0.68, "Basmati Rice 5kg": 0.75,
              "Cotton Kurta": 0.50, "Denim Jeans": 0.52, "Running Shoes": 0.58,
              "Steel Bottle": 0.45, "Bedsheet Set": 0.55, "Pressure Cooker": 0.64}

rows = []
for _ in range(12480):
    date = pd.Timestamp("2026-01-01") + pd.Timedelta(days=int(rng.integers(0, 273)))
    region, category = rng.choice(REGIONS), rng.choice(list(PRODUCTS))
    product, price = PRODUCTS[category][rng.integers(0, 3)]
    units = int(rng.integers(1, 40))
    # Story: in September, South Electronics (Earbuds, Smartwatch) collapses.
    if date.month == 9 and region == "South" and product in ("Earbuds X2", "Smartwatch Lite"):
        units = max(1, units // 4)
    discount = float(rng.choice([0.0, 0.05, 0.10, 0.15]))
    rows.append((date.date(), region, category, product, units, price,
                 round(price * COST_SHARE[product]), discount))

out = Path(__file__).parent / "sample_data" / "sales_2026.csv"
out.parent.mkdir(exist_ok=True)
df = pd.DataFrame(rows, columns=["order_date", "region", "category", "product", "units", "unit_price",
                                 "unit_cost", "discount"]).sort_values("order_date")
df["profit"] = (df["units"] * (df["unit_price"] * (1 - df["discount"]) - df["unit_cost"])).round(2)
df.to_csv(out, index=False)
logger.info("Wrote %s", out)

# Messy real-world export: DD/MM/YYYY dates, "Rs 1,999" prices, "10%" discounts, some blank units.
messy = pd.read_csv(out).sample(n=800, random_state=7).sort_values("order_date")
messy["order_date"] = pd.to_datetime(messy["order_date"]).dt.strftime("%d/%m/%Y")
messy["unit_price"] = messy["unit_price"].map(lambda v: f"Rs {v:,}")
messy["unit_cost"] = messy["unit_cost"].map(lambda v: f"Rs {v:,}")
messy["profit"] = messy["profit"].map(lambda v: f"Rs {v:,.2f}")
messy["discount"] = (messy["discount"] * 100).round().astype(int).astype(str) + "%"
messy["units"] = messy["units"].astype("Int64").astype(object)
messy.loc[messy.sample(frac=0.03, random_state=8).index, "units"] = None
messy_out = out.parent / "sales_messy.csv"
messy.to_csv(messy_out, index=False)
logger.info("Wrote %s", messy_out)
