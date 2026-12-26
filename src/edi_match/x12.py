"""Parse X12 850 (order), 856 (shipment notice) and 810 (invoice) interchanges.

Delimiters are read from the ISA segment, never assumed. A transaction set that
fails validation is rejected on its own, and the rest of the file still loads.
"""

from dataclasses import dataclass, field
from datetime import date, datetime

ISA_LENGTH = 106


class X12Error(ValueError):
    """The interchange or a transaction set breaks the X12 rules we rely on."""


@dataclass
class Order:
    po_no: str
    po_date: date
    supplier: str
    lines: list[dict] = field(default_factory=list)


@dataclass
class Shipment:
    shipment_no: str
    ship_date: date
    supplier: str
    po_no: str
    lines: list[dict] = field(default_factory=list)


@dataclass
class Invoice:
    invoice_no: str
    invoice_date: date
    supplier: str
    po_no: str
    total: float
    lines: list[dict] = field(default_factory=list)


@dataclass
class Rejection:
    doc_type: str
    control_no: str
    reason: str
    po_no: str | None


def split_segments(text: str) -> list[list[str]]:
    """Split an interchange into segments, using the delimiters its ISA declares."""
    text = text.lstrip()
    if not text.startswith("ISA") or len(text) < ISA_LENGTH:
        raise X12Error("file does not start with a complete ISA segment")
    element_sep, terminator = text[3], text[ISA_LENGTH - 1]
    parts = (part.strip("\r\n") for part in text.split(terminator))
    return [part.split(element_sep) for part in parts if part.strip()]


def _get(seg: list[str], position: int) -> str:
    """Return element `position` (1-based, as in the X12 guides) or raise."""
    if len(seg) <= position or seg[position] == "":
        raise X12Error(f"{seg[0]}{position:02d} is missing")
    return seg[position]


def _number(seg: list[str], position: int) -> float:
    value = _get(seg, position)
    try:
        return float(value)
    except ValueError:
        raise X12Error(f"{seg[0]}{position:02d} is not a number: {value!r}") from None


def _date(seg: list[str], position: int) -> date:
    value = _get(seg, position)
    try:
        return datetime.strptime(value, "%Y%m%d").date()
    except ValueError:
        raise X12Error(f"{seg[0]}{position:02d} is not a date: {value!r}") from None


def _one(body: list[list[str]], name: str) -> list[str]:
    for seg in body:
        if seg[0] == name:
            return seg
    raise X12Error(f"required segment {name} is missing")


def _check_line_count(body: list[list[str]], expected: int) -> None:
    stated = int(_number(_one(body, "CTT"), 1))
    if stated != expected:
        raise X12Error(f"CTT01 says {stated} but {expected} were found")


def _parse_850(body: list[list[str]], supplier: str) -> Order:
    beg = _one(body, "BEG")
    order = Order(_get(beg, 3), _date(beg, 5), supplier)
    for seg in body:
        if seg[0] == "PO1":
            order.lines.append(
                {
                    "line_no": int(_number(seg, 1)),
                    "qty": _number(seg, 2),
                    "unit": _get(seg, 3),
                    "price": _number(seg, 4),
                    "item": _get(seg, 7),
                    "pack": 1,
                }
            )
        elif seg[0] == "PO4" and order.lines:
            order.lines[-1]["pack"] = int(_number(seg, 1))
    _check_line_count(body, len(order.lines))
    return order


def _parse_856(body: list[list[str]], supplier: str) -> Shipment:
    bsn = _one(body, "BSN")
    shipment = Shipment(_get(bsn, 2), _date(bsn, 3), supplier, _get(_one(body, "PRF"), 1))
    item = None
    for seg in body:
        if seg[0] == "LIN":
            item = _get(seg, 3)
        elif seg[0] == "SN1":
            if item is None:
                raise X12Error("SN1 has no LIN before it")
            shipment.lines.append(
                {
                    "line_no": int(_number(seg, 1)),
                    "qty": _number(seg, 2),
                    "unit": _get(seg, 3),
                    "item": item,
                }
            )
            item = None
    _check_line_count(body, sum(seg[0] == "HL" for seg in body))
    return shipment


def _parse_810(body: list[list[str]], supplier: str) -> Invoice:
    big = _one(body, "BIG")
    # TDS01 has two implied decimals: 12345 means 123.45.
    total = _number(_one(body, "TDS"), 1) / 100
    invoice = Invoice(_get(big, 2), _date(big, 1), supplier, _get(big, 4), total)
    for seg in body:
        if seg[0] == "IT1":
            invoice.lines.append(
                {
                    "line_no": int(_number(seg, 1)),
                    "qty": _number(seg, 2),
                    "unit": _get(seg, 3),
                    "price": _number(seg, 4),
                    "item": _get(seg, 7),
                }
            )
    _check_line_count(body, len(invoice.lines))
    return invoice


_PARSERS = {"850": _parse_850, "856": _parse_856, "810": _parse_810}
# Where each document carries the PO number, so a rejected one can still be traced.
_PO_ELEMENT = {"850": ("BEG", 3), "856": ("PRF", 1), "810": ("BIG", 4)}


def _find_po(doc_type: str, body: list[list[str]]) -> str | None:
    name, position = _PO_ELEMENT.get(doc_type, ("", 0))
    for seg in body:
        if seg[0] == name and len(seg) > position:
            return seg[position] or None
    return None


def parse_interchange(text: str) -> tuple[list[Order | Shipment | Invoice], list[Rejection]]:
    """Return the accepted documents and the rejected transaction sets."""
    segments = split_segments(text)
    isa, trailer = segments[0], segments[-1]
    if trailer[0] != "IEA":
        raise X12Error("interchange is truncated: no IEA segment")
    if _get(trailer, 2) != _get(isa, 13):
        raise X12Error("ISA13 and IEA02 control numbers differ")

    sender, receiver = isa[6].strip(), isa[8].strip()
    documents, rejections = [], []
    current: list[list[str]] | None = None

    def close(problem: str | None = None) -> None:
        nonlocal current
        doc_type = current[0][1] if len(current[0]) > 1 else ""
        control_no = current[0][2] if len(current[0]) > 2 else ""
        # Orders go to the supplier; shipments and invoices come from it.
        supplier = receiver if doc_type == "850" else sender
        try:
            if problem:
                raise X12Error(problem)
            if doc_type not in _PARSERS:
                raise X12Error(f"unsupported transaction set {doc_type!r}")
            stated = int(_number(current[-1], 1))
            if stated != len(current):
                raise X12Error(f"SE01 says {stated} segments but {len(current)} were found")
            if _get(current[-1], 2) != control_no:
                raise X12Error("ST02 and SE02 control numbers differ")
            documents.append(_PARSERS[doc_type](current, supplier))
        except X12Error as error:
            po_no = _find_po(doc_type, current)
            rejections.append(Rejection(doc_type, control_no, str(error), po_no))
        current = None

    for seg in segments:
        if seg[0] == "ST":
            if current is not None:
                close("no SE segment before the next ST")
            current = [seg]
        elif current is not None:
            if seg[0] in {"GE", "IEA"}:
                close("no SE segment at the end of the transaction set")
                continue
            current.append(seg)
            if seg[0] == "SE":
                close()
    return documents, rejections
