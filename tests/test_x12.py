import pytest

from edi_match.x12 import Invoice, Order, X12Error, parse_interchange


def envelope(*transactions, sender="SUPP001", receiver="BUYER01", iea="000000007"):
    isa = (
        f"ISA*00*{'':10}*00*{'':10}*ZZ*{sender:15}*ZZ*{receiver:15}"
        "*240105*0900*U*00401*000000007*0*T*>~"
    )
    body = "".join(transactions)
    return f"{isa}GS*IN*{sender}*{receiver}*20240105*0900*7*X*004010~{body}GE*1*7~IEA*1*{iea}~"


def invoice(number="INV1", control="0001", count=6, price="12.5"):
    return (
        f"ST*810*{control}~BIG*20240105*{number}*20240101*45000001~"
        f"IT1*1*4*CA*{price}**VN*P001~TDS*5000~CTT*1~SE*{count}*{control}~"
    )


def test_reads_an_invoice():
    documents, rejections = parse_interchange(envelope(invoice()))
    assert rejections == []
    [doc] = documents
    assert isinstance(doc, Invoice)
    assert (doc.invoice_no, doc.po_no, doc.supplier) == ("INV1", "45000001", "SUPP001")
    assert doc.total == 50.00  # TDS has two implied decimals
    assert doc.lines == [{"line_no": 1, "qty": 4, "unit": "CA", "price": 12.5, "item": "P001"}]


def test_delimiters_come_from_the_isa():
    text = envelope(invoice()).replace("*", "|").replace("~", "'\n")
    documents, _ = parse_interchange(text)
    assert documents[0].lines[0]["price"] == 12.5


def test_order_belongs_to_the_receiver_and_keeps_pack_size():
    order = (
        "ST*850*0001~BEG*00*SA*45000001**20240101~PO1*1*4*CA*12.5**VN*P001~PO4*12*1*EA~"
        "CTT*1~SE*6*0001~"
    )
    documents, _ = parse_interchange(envelope(order, sender="BUYER01", receiver="SUPP001"))
    [doc] = documents
    assert isinstance(doc, Order)
    assert doc.supplier == "SUPP001"
    assert doc.lines[0]["pack"] == 12


def test_a_bad_transaction_is_rejected_and_the_next_one_still_loads():
    text = envelope(invoice("BAD", count=99), invoice("GOOD", control="0002"))
    documents, [rejection] = parse_interchange(text)
    assert [doc.invoice_no for doc in documents] == ["GOOD"]
    assert "SE01" in rejection.reason
    assert rejection.po_no == "45000001"


def test_a_transaction_with_no_end_is_rejected():
    cut = invoice("CUT").split("SE*")[0]
    documents, [rejection] = parse_interchange(envelope(cut, invoice("GOOD", control="0002")))
    assert [doc.invoice_no for doc in documents] == ["GOOD"]
    assert "no SE" in rejection.reason


def test_a_price_that_is_not_a_number_is_rejected():
    _, [rejection] = parse_interchange(envelope(invoice(price="1O.5")))
    assert "IT104 is not a number" in rejection.reason


@pytest.mark.parametrize(
    "text",
    ["", "hello", envelope(invoice()).split("GE*")[0], envelope(invoice(), iea="000000008")],
)
def test_a_broken_envelope_raises(text):
    with pytest.raises(X12Error):
        parse_interchange(text)
