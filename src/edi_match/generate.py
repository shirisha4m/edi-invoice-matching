"""Generate synthetic X12 orders, shipments and invoices with known problems.

Everything here is invented: suppliers, parts, prices and error rates. The true
cause of each problem goes to ground_truth.csv, which only the evaluation reads.
"""

import csv
import random
from collections import defaultdict
from datetime import date, timedelta
from pathlib import Path

START = date(2024, 1, 1)
DAYS = 366
BUYER = "BUYER01"

# Chance that a problem is planted. Assumed values, not taken from any company.
INVOICE_PROBLEMS = {
    "DUPLICATE_INVOICE": 0.010,
    "BAD_PO_NUMBER": 0.008,
    "ASN_NOT_RECEIVED": 0.006,
    "ASN_REJECTED": 0.006,
}
LINE_PROBLEMS = {
    "PRICE_KEYED_WRONG": 0.010,
    "SUPPLIER_PRICE_OUTDATED": 0.012,
    "PO_PRICE_OUTDATED": 0.012,
    "UNIT_OF_MEASURE": 0.010,
    "BILLED_NOT_SHIPPED": 0.012,
    "ASN_QTY_ERROR": 0.006,
    "QTY_KEYED_WRONG": 0.008,
    "WRONG_ITEM": 0.006,
    # The documents agree with each other, or nearly, so matching cannot see these.
    "PO_QTY_ENTRY": 0.006,
    "PO_PRICE_ENTRY": 0.006,
}
AGREED_SURCHARGE_RATE = 0.008  # agreed by phone or email, so correct but not on the order
SMALL_OVERCHARGE_RATE = 0.15  # only from two suppliers, only in the second half


def _pick(rng: random.Random, rates: dict[str, float]) -> str | None:
    roll = rng.random()
    for name, rate in rates.items():
        if roll < rate:
            return name
        roll -= rate
    return None


def swap_digits(rng: random.Random, text: str) -> str:
    """Swap two neighbouring digits that differ, as a typist might."""
    places = [
        i
        for i in range(len(text) - 1)
        if text[i] != text[i + 1] and text[i].isdigit() and text[i + 1].isdigit()
    ]
    if not places:
        return text
    i = rng.choice(places)
    return text[:i] + text[i + 1] + text[i] + text[i + 2 :]


def _misprice(rng: random.Random, price: float) -> float:
    kind = rng.choice(["swap", "decimal", "digit"])
    if kind == "decimal":
        return round(price * rng.choice([0.1, 10]), 2)
    text = f"{price:.2f}"
    if kind == "swap":
        wrong = float(swap_digits(rng, text))
    else:
        i = rng.choice([i for i, char in enumerate(text) if char != "."])
        wrong = float(text[:i] + rng.choice("123456789") + text[i + 1 :])
    return wrong if wrong > 0 and wrong != price else round(price * 10, 2)


class Item:
    """A part with a normal order size and a price that changes a few times a year."""

    def __init__(self, rng: random.Random, supplier: str, number: int):
        self.supplier = supplier
        self.code = f"P{supplier[-3:]}{number:03d}"
        self.pack = rng.choice([1, 1, 6, 10, 12, 24])
        self.unit = "CA" if self.pack > 1 else "EA"
        self.usual_qty = rng.choice([5, 10, 20, 40, 60, 100])
        price = round(rng.lognormvariate(3.2, 0.9) + 1, 2)
        self.prices = [(START - timedelta(days=1), price)]
        for day in sorted(rng.sample(range(30, DAYS), rng.randint(1, 3))):
            price = round(price * (1 + rng.choice([1, 1, 1, -1]) * rng.uniform(0.03, 0.12)), 2)
            self.prices.append((START + timedelta(days=day), price))

    def price_on(self, day: date, previous: bool = False) -> float:
        known = [price for start, price in self.prices if start <= day]
        return known[-2] if previous and len(known) > 1 else known[-1]


def _seg(*elements) -> str:
    return "*".join(str(e) for e in elements).rstrip("*") + "~"


def _num(value: float) -> str:
    return f"{value:.4f}".rstrip("0").rstrip(".")


def _write_interchange(path: Path, doc_type: str, supplier: str, day: date, control: int, bodies):
    """Wrap transaction bodies in SE/GS/ISA envelopes. bodies: [(segments, corrupt)]."""
    code = {"850": "PO", "856": "SH", "810": "IN"}[doc_type]
    sender, receiver = (BUYER, supplier) if doc_type == "850" else (supplier, BUYER)
    out = [
        f"ISA*00*{'':10}*00*{'':10}*ZZ*{sender:15}*ZZ*{receiver:15}"
        f"*{day:%y%m%d}*0900*U*00401*{control:09d}*0*T*>~",
        _seg("GS", code, sender, receiver, f"{day:%Y%m%d}", "0900", control, "X", "004010"),
    ]
    for number, (body, corrupt) in enumerate(bodies, start=1):
        count = len(body) + 2 + (3 if corrupt else 0)
        out += [_seg("ST", doc_type, f"{number:04d}"), *body, _seg("SE", count, f"{number:04d}")]
    out += [_seg("GE", len(bodies), control), _seg("IEA", 1, f"{control:09d}")]
    path.write_text("\n".join(out) + "\n")


def _order_body(po: dict) -> list[str]:
    body = [
        _seg("BEG", "00", "SA", po["po_no"], "", f"{po['date']:%Y%m%d}"),
        _seg("N1", "BY", "EXAMPLE BUYER"),
        _seg("N1", "SE", po["supplier"]),
    ]
    for line in po["lines"]:
        item = line["item"]
        body.append(
            _seg("PO1", line["line_no"], line["qty"], item.unit, _num(line["price"]), "", "VN",
                 item.code)
        )
        if item.pack > 1:
            body.append(_seg("PO4", item.pack, 1, "EA"))
    return [*body, _seg("CTT", len(po["lines"]))]


def _shipment_body(ship: dict) -> list[str]:
    body = [
        _seg("BSN", "00", ship["no"], f"{ship['date']:%Y%m%d}", "0900"),
        _seg("HL", 1, "", "S"),
        _seg("DTM", "011", f"{ship['date']:%Y%m%d}"),
        _seg("HL", 2, 1, "O"),
        _seg("PRF", ship["po_no"]),
    ]
    for number, line in enumerate(ship["lines"], start=3):
        body += [
            _seg("HL", number, 2, "I"),
            _seg("LIN", line["line_no"], "VN", line["code"]),
            _seg("SN1", line["line_no"], line["qty"], line["unit"]),
        ]
    return [*body, _seg("CTT", len(ship["lines"]) + 2)]


def _invoice_body(inv: dict) -> list[str]:
    total = sum(line["qty"] * line["price"] for line in inv["lines"])
    body = [
        _seg("BIG", f"{inv['date']:%Y%m%d}", inv["no"], f"{inv['po_date']:%Y%m%d}", inv["po_no"]),
        _seg("N1", "RE", inv["supplier"]),
    ]
    for line in inv["lines"]:
        body.append(
            _seg("IT1", line["line_no"], _num(line["qty"]), line["unit"], _num(line["price"]), "",
                 "VN", line["code"])
        )
    return [*body, _seg("TDS", round(total * 100)), _seg("CTT", len(inv["lines"]))]


def _invoice_line(rng, item, po_line, qty, problem, sends_eaches, catalogue, day) -> dict:
    """Build one invoice line, applying its planted problem."""
    price, unit, code = po_line["price"], item.unit, item.code
    if problem == "PRICE_KEYED_WRONG":
        price = _misprice(rng, price)
    elif problem in {"SUPPLIER_PRICE_OUTDATED", "PO_PRICE_OUTDATED"}:
        # For PO_PRICE_OUTDATED the order carried the old price and this one is right.
        price = item.price_on(day, previous=problem == "SUPPLIER_PRICE_OUTDATED")
    elif problem == "QTY_KEYED_WRONG":
        text = str(qty)
        swapped = int(swap_digits(rng, text))
        qty = swapped if swapped not in (0, qty) else qty * 10
    elif problem == "WRONG_ITEM":
        code = rng.choice([other.code for other in catalogue if other is not item])
    elif problem == "SMALL_OVERCHARGE":
        price = round(price * (1 + rng.uniform(0.008, 0.019)), 4)
    elif rng.random() < 0.10:
        price = round(price * (1 + rng.uniform(-0.01, 0.01)), 4)  # harmless rounding
    elif problem is None and rng.random() < AGREED_SURCHARGE_RATE:
        price = round(price * (1 + rng.uniform(0.025, 0.08)), 4)

    if problem == "UNIT_OF_MEASURE":
        if rng.random() < 0.5:
            qty, price = qty * item.pack, round(price / item.pack, 4)  # unit code left as cases
        else:
            qty, unit = qty * item.pack, "EA"  # price left per case
    elif sends_eaches and item.pack > 1:
        qty, price, unit = qty * item.pack, round(price / item.pack, 4), "EA"
    return {"line_no": po_line["line_no"], "qty": qty, "unit": unit, "price": price, "code": code}


def generate(out_dir: Path, seed: int = 1, n_orders: int = 2500, n_suppliers: int = 12) -> None:
    """Write .edi files and ground_truth.csv to out_dir."""
    rng = random.Random(seed)
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    suppliers = [f"SUPP{i:03d}" for i in range(1, n_suppliers + 1)]
    catalogue = {s: [Item(rng, s, n) for n in range(1, 16)] for s in suppliers}
    overchargers = set(rng.sample(suppliers, min(2, n_suppliers)))
    each_senders = set(rng.sample(suppliers, max(1, n_suppliers // 4)))

    batches = defaultdict(list)  # (doc_type, supplier, year, month) -> [(day, body, corrupt)]
    truth = []
    po_no, counter = 45000000, 0

    def post(doc_type, supplier, day, body, corrupt=False):
        batches[doc_type, supplier, day.year, day.month].append((day, body, corrupt))

    for offset in sorted(rng.randrange(DAYS) for _ in range(n_orders)):
        po_date = START + timedelta(days=offset)
        po_no += rng.randint(1, 4)
        supplier = rng.choice(suppliers)
        items = rng.sample(catalogue[supplier], rng.randint(1, 7))
        invoice_problem = _pick(rng, INVOICE_PROBLEMS)
        po = {"po_no": str(po_no), "date": po_date, "supplier": supplier, "lines": []}

        for line_no, item in enumerate(items, start=1):
            problem = None if invoice_problem else _pick(rng, LINE_PROBLEMS)
            if problem == "UNIT_OF_MEASURE" and item.pack == 1:
                problem = None
            if problem in {"SUPPLIER_PRICE_OUTDATED", "PO_PRICE_OUTDATED"} and (
                item.price_on(po_date) == item.price_on(po_date, previous=True)
            ):
                problem = None
            if (
                problem is None
                and not invoice_problem
                and supplier in overchargers
                and offset > DAYS / 2
                and rng.random() < SMALL_OVERCHARGE_RATE
            ):
                problem = "SMALL_OVERCHARGE"

            qty = max(1, round(item.usual_qty * rng.uniform(0.6, 1.5)))
            if rng.random() < 0.02:
                qty *= rng.randint(3, 6)  # a genuine bulk order
            price = item.price_on(po_date, previous=problem == "PO_PRICE_OUTDATED")
            if problem == "PO_QTY_ENTRY":
                qty *= 10
            elif problem == "PO_PRICE_ENTRY":
                price = round(price * rng.uniform(1.3, 3.0), 2)
            po["lines"].append(
                {"line_no": line_no, "item": item, "qty": qty, "price": price, "problem": problem}
            )
        post("850", supplier, po_date, _order_body(po))

        # Some orders ship in two parts, each invoiced separately.
        parts = 2 if rng.random() < 0.15 else 1
        first = {ln["line_no"]: max(1, ln["qty"] // 2) for ln in po["lines"]}
        ship_date = po_date
        for part in range(parts):
            ship_date += timedelta(days=rng.randint(2, 12))
            counter += 1
            ship = {"no": f"S{counter:07d}", "date": ship_date, "po_no": po["po_no"], "lines": []}
            inv = {
                "no": f"INV{counter:07d}",
                "date": ship_date + timedelta(days=rng.randint(0, 6)),
                "supplier": supplier,
                "po_no": po["po_no"],
                "po_date": po_date,
                "lines": [],
            }
            for line in po["lines"]:
                item, line_no = line["item"], line["line_no"]
                due = line["qty"]
                if parts == 2:
                    due = first[line_no] if part == 0 else line["qty"] - first[line_no]
                if due <= 0:
                    continue
                # Wrong order entry shows on every invoice; other problems on the last one.
                on_order = line["problem"] in {"PO_QTY_ENTRY", "PO_PRICE_ENTRY",
                                               "PO_PRICE_OUTDATED"}
                problem = line["problem"] if on_order or part == parts - 1 else None
                shipped = billed = due
                if problem in {"BILLED_NOT_SHIPPED", "ASN_QTY_ERROR"}:
                    if due < 2:
                        problem = None
                    else:
                        shipped = rng.randint(1, due - 1)
                elif rng.random() < 0.04 and due > 1:
                    shipped = billed = rng.randint(1, due - 1)  # short shipment, billed correctly
                ship["lines"].append(
                    {"line_no": line_no, "qty": shipped, "unit": item.unit, "code": item.code}
                )
                inv["lines"].append(
                    _invoice_line(rng, item, line, billed, problem, supplier in each_senders,
                                  catalogue[supplier], po_date)
                )
                truth.append((inv["no"], line_no, invoice_problem or problem or ""))

            if not inv["lines"]:
                continue
            if invoice_problem == "BAD_PO_NUMBER":
                inv["po_no"] = swap_digits(rng, po["po_no"])
            if invoice_problem != "ASN_NOT_RECEIVED":
                post("856", supplier, ship_date, _shipment_body(ship),
                     corrupt=invoice_problem == "ASN_REJECTED")
            post("810", supplier, inv["date"], _invoice_body(inv))
            if invoice_problem == "DUPLICATE_INVOICE":
                # The first copy is fine; only the second is a problem.
                n = len(inv["lines"])
                truth[-n:] = [(no, line_no, "") for no, line_no, _ in truth[-n:]]
                counter += 1
                copy = {**inv, "no": f"INV{counter:07d}",
                        "date": inv["date"] + timedelta(days=rng.randint(3, 20))}
                post("810", supplier, copy["date"], _invoice_body(copy))
                truth += [(copy["no"], ln["line_no"], invoice_problem) for ln in copy["lines"]]

    for control, (key, docs) in enumerate(sorted(batches.items()), start=1):
        doc_type, supplier, year, month = key
        docs.sort(key=lambda doc: doc[0])
        path = out_dir / f"{doc_type}_{supplier}_{year}{month:02d}.edi"
        _write_interchange(path, doc_type, supplier, docs[-1][0], control,
                           [(body, corrupt) for _, body, corrupt in docs])

    with open(out_dir / "ground_truth.csv", "w", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["invoice_no", "line_no", "true_cause"])
        writer.writerows(truth)
