"""Each test builds a few documents by hand and checks the label they produce."""

from datetime import date

import pytest

from edi_match.load import connect, load_text, match, store
from edi_match.rules import label, looks_like_typo
from edi_match.x12 import Invoice, Order, Shipment

SUPPLIER = "SUPP001"


def order(po="45000001", day=date(2024, 3, 1), qty=10, price=24.0, pack=12, item="P1"):
    line = {"line_no": 1, "item": item, "qty": qty, "unit": "CA", "price": price, "pack": pack}
    return Order(po, day, SUPPLIER, [line])


def shipment(number="S1", po="45000001", qty=10):
    line = {"line_no": 1, "item": "P1", "qty": qty, "unit": "CA"}
    return Shipment(number, date(2024, 3, 5), SUPPLIER, po, [line])


def invoice(number="I1", po="45000001", qty=10, price=24.0, unit="CA", item="P1",
            day=date(2024, 3, 6)):
    line = {"line_no": 1, "item": item, "qty": qty, "unit": unit, "price": price}
    return Invoice(number, day, SUPPLIER, po, qty * price, [line])


def labels(*documents):
    db = connect()
    for document in documents:
        store(db, document)
    lines = match(db)
    return dict(zip(lines.invoice_no, label(lines), strict=True))


@pytest.mark.parametrize(
    ("documents", "expected"),
    [
        ([shipment(), invoice()], ""),
        ([shipment(), invoice(qty=120, price=2.0, unit="EA")], ""),
        ([shipment(), invoice(price=24.3)], ""),
        ([shipment(), invoice(po="45000010")], "BAD_PO_NUMBER"),
        ([shipment(), invoice(item="P9")], "BAD_PO_NUMBER"),
        ([invoice()], "ASN_NOT_RECEIVED"),
        ([shipment(), invoice(qty=120, price=2.0)], "UNIT_OF_MEASURE"),
        ([shipment(), invoice(qty=120, unit="EA")], "UNIT_OF_MEASURE"),
        ([shipment(), invoice(price=42.0)], "PRICE_KEYED_WRONG"),
        ([shipment(), invoice(price=240.0)], "PRICE_KEYED_WRONG"),
        ([shipment(), invoice(price=26.1)], "PO_PRICE_OUTDATED"),
        ([shipment(qty=6), invoice()], "BILLED_NOT_SHIPPED"),
        ([shipment(qty=6), invoice(qty=6)], ""),
        ([shipment(), invoice(qty=100)], "QTY_KEYED_WRONG"),
        ([shipment(), invoice(qty=1)], "QTY_KEYED_WRONG"),
    ],
)
def test_single_invoice(documents, expected):
    assert labels(order(), *documents) == {"I1": expected}


def test_wrong_item_when_another_line_does_fit_the_order():
    po, ship, inv = order(), shipment(), invoice()
    for doc, item in ((po, "P2"), (ship, "P2"), (inv, "P3")):
        doc.lines.append({**doc.lines[0], "line_no": 2, "item": item})
    db = connect()
    for doc in (po, ship, inv):
        store(db, doc)
    assert list(label(match(db))) == ["", "WRONG_ITEM"]


def test_supplier_is_behind_when_only_older_orders_used_the_price():
    result = labels(
        order(po="45000000", day=date(2024, 1, 1), price=22.0), order(), shipment(),
        invoice(price=22.0),
    )
    # The latest earlier order also used 22.0, so this order looks like the odd one out.
    assert result == {"I1": "PO_PRICE_OUTDATED"}
    result = labels(
        order(po="44000000", day=date(2024, 1, 1), price=22.0),
        order(po="44000001", day=date(2024, 2, 1), price=24.0),
        order(), shipment(), invoice(price=22.0),
    )
    assert result == {"I1": "SUPPLIER_PRICE_OUTDATED"}


def test_only_the_second_copy_of_a_duplicate_is_flagged():
    copy = invoice("I2", day=date(2024, 3, 20))
    assert labels(order(), shipment(), invoice(), copy) == {"I1": "", "I2": "DUPLICATE_INVOICE"}


def test_two_equal_part_shipments_are_not_a_duplicate():
    result = labels(
        order(), shipment("S1", qty=5), shipment("S2", qty=5),
        invoice("I1", qty=5), invoice("I2", qty=5, day=date(2024, 3, 20)),
    )
    assert result == {"I1": "", "I2": ""}


def test_one_invoice_may_cover_two_shipments():
    documents = [order(), shipment("S1", qty=4), shipment("S2", qty=6), invoice()]
    assert labels(*documents) == {"I1": ""}


def test_rejected_shipment_notice_is_named_as_the_cause():
    db = connect()
    store(db, order())
    store(db, invoice())
    isa = (
        f"ISA*00*{'':10}*00*{'':10}*ZZ*{SUPPLIER:15}*ZZ*{'BUYER01':15}"
        "*240305*0900*U*00401*000000001*0*T*>~"
    )
    load_text(db, isa + "ST*856*0001~BSN*00*S1*20240305*0900~PRF*45000001~SE*9*0001~"
                        "IEA*1*000000001~")
    assert list(label(match(db))) == ["ASN_REJECTED"]


def test_loading_the_same_invoice_twice_is_recorded_not_fatal():
    isa = (
        f"ISA*00*{'':10}*00*{'':10}*ZZ*{SUPPLIER:15}*ZZ*{'BUYER01':15}"
        "*240305*0900*U*00401*000000001*0*T*>~"
    )
    text = isa + ("ST*810*0001~BIG*20240105*INV1*20240101*45000001~IT1*1*4*EA*12.5**VN*P1~"
                  "TDS*5000~CTT*1~SE*6*0001~IEA*1*000000001~")
    db = connect()
    load_text(db, text)
    load_text(db, text)
    assert db.execute("SELECT COUNT(*) FROM invoice_lines").fetchone() == (1,)
    assert "already loaded" in db.execute("SELECT reason FROM rejections").fetchone()[0]


@pytest.mark.parametrize(
    ("price", "expected", "typo"),
    [(42.0, 24.0, True), (2.4, 24.0, True), (26.1, 24.0, False), (24.0, 24.0, False)],
)
def test_looks_like_typo(price, expected, typo):
    assert looks_like_typo(price, expected) is typo
