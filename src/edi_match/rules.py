"""Label each matched invoice line with its most likely root cause.

Rules run in order and the first that fits wins: a wrong PO number explains every
other difference on the line, so it is tested first.
"""

import pandas as pd

PRICE_TOLERANCE = 0.02
CLOSE = 0.01


def _near(value: float, target: float, tolerance: float = CLOSE) -> bool:
    return abs(value / target - 1) <= tolerance


def looks_like_typo(price: float, expected: float) -> bool:
    """True when digits were swapped or the decimal point moved."""
    if _near(price * 10, expected, 0.002) or _near(price, expected * 10, 0.002):
        return True
    a, b = f"{price:.2f}", f"{expected:.2f}"
    return a != b and len(a) == len(b) and sorted(a) == sorted(b)


def root_cause(row) -> str:
    """Return a root cause label, or an empty string when the line matches."""
    if not row.po_found or not row.any_item_on_po:
        return "BAD_PO_NUMBER"
    if pd.isna(row.order_item) or row.invoice_item != row.order_item:
        return "WRONG_ITEM"
    if row.is_duplicate:
        return "DUPLICATE_INVOICE"
    if pd.isna(row.shipped_total_ea):
        return "ASN_REJECTED" if row.asn_was_rejected else "ASN_NOT_RECEIVED"

    price_ratio = row.invoice_price_ea / row.order_price_ea
    if row.pack > 1 and (_near(price_ratio, row.pack) or _near(price_ratio, 1 / row.pack)):
        return "UNIT_OF_MEASURE"
    if abs(price_ratio - 1) > PRICE_TOLERANCE:
        # Typos are judged on the price as written on the order, which is per case.
        if looks_like_typo(row.invoice_price_ea * row.pack, row.order_price_ea * row.pack):
            return "PRICE_KEYED_WRONG"
        # If the latest earlier order already used the invoice's price, this order is behind.
        # If only older orders used it, the supplier is behind. A price never seen is a new one.
        already_current = pd.notna(row.last_price_ea) and _near(
            row.invoice_price_ea, row.last_price_ea, 0.002
        )
        if row.price_seen_before and not already_current:
            return "SUPPLIER_PRICE_OUTDATED"
        return "PO_PRICE_OUTDATED"

    if row.billed_total_ea != row.shipped_total_ea and not row.fits_a_shipment:
        if row.shipped_total_ea < row.billed_total_ea <= row.order_qty_ea:
            return "BILLED_NOT_SHIPPED"
        return "QTY_KEYED_WRONG"
    return ""


def label(matched: pd.DataFrame) -> pd.Series:
    return pd.Series(
        [root_cause(row) for row in matched.itertuples()], index=matched.index, dtype=str
    )
