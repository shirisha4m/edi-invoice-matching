"""Score invoice lines by how unusual they are, using order history.

Matching compares documents with each other. These features compare a line with
what the same item and supplier normally look like, using earlier records only.
"""

import sqlite3

import numpy as np
import pandas as pd
from sklearn.ensemble import IsolationForest

FEATURES = [
    "price_vs_history",
    "qty_vs_history",
    "price_vs_order",
    "supplier_price_drift",
    "billed_vs_shipped",
    "log_value",
]


def _log_ratio(a: pd.Series, b: pd.Series) -> pd.Series:
    return np.log(a / b).replace([np.inf, -np.inf], np.nan)


def order_history(db: sqlite3.Connection) -> pd.DataFrame:
    """Compare each order line with the median of up to 20 earlier orders of its item."""
    lines = pd.read_sql(
        """
        SELECT po_no, line_no, item, qty, price
        FROM order_lines JOIN orders USING (po_no)
        ORDER BY po_date, po_no, line_no
        """,
        db,
    )
    for column in ("qty", "price"):
        usual = lines.groupby("item")[column].transform(
            lambda s: s.shift(1).rolling(20, min_periods=3).median()
        )
        lines[f"{column}_vs_history"] = _log_ratio(lines[column], usual)
    return lines[["po_no", "line_no", "qty_vs_history", "price_vs_history"]]


def build_features(db: sqlite3.Connection, matched: pd.DataFrame) -> pd.DataFrame:
    """Return FEATURES for each matched line. A comparison that cannot be made is 0."""
    out = matched.merge(order_history(db), on=["po_no", "line_no"], how="left")
    out.index = matched.index
    out["price_vs_order"] = _log_ratio(out.invoice_price_ea, out.order_price_ea)
    out["billed_vs_shipped"] = _log_ratio(out.billed_total_ea, out.shipped_total_ea)
    # Rows are in invoice date order, so the shifted window sees only earlier lines.
    out["supplier_price_drift"] = (
        out.price_vs_order.clip(-0.02, 0.02)
        .groupby(out.supplier)
        .transform(lambda s: s.shift(1).rolling(30, min_periods=5).mean())
    )
    out["log_value"] = np.log1p(out.line_value)
    return out[FEATURES].fillna(0.0)


def forest_score(train: pd.DataFrame, test: pd.DataFrame, seed: int = 0) -> np.ndarray:
    """Isolation forest score. Higher means more unusual."""
    model = IsolationForest(n_estimators=300, random_state=seed).fit(train[FEATURES])
    return -model.score_samples(test[FEATURES])


def history_score(train: pd.DataFrame, test: pd.DataFrame) -> np.ndarray:
    """Simple alternative: the larger of the price and quantity departures from history.

    Each is divided by its 95th percentile in training, so the two are comparable.
    """
    columns = ["price_vs_history", "qty_vs_history"]
    scale = train[columns].abs().quantile(0.95).clip(lower=0.01)
    return (test[columns].abs() / scale).max(axis=1).to_numpy()
