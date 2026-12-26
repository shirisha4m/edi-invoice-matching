"""Load parsed X12 documents into SQLite and run the match."""

import sqlite3
from importlib.resources import files
from pathlib import Path

import pandas as pd

from .x12 import Invoice, Order, Rejection, Shipment, X12Error, parse_interchange


def _sql(name: str) -> str:
    return files("edi_match").joinpath("sql", name).read_text()


def connect(path: str | Path = ":memory:") -> sqlite3.Connection:
    """Open a new, empty database with the schema in place."""
    db = sqlite3.connect(path)
    db.executescript(_sql("schema.sql"))
    return db


def store(db: sqlite3.Connection, document: Order | Shipment | Invoice) -> None:
    lines = document.lines
    if isinstance(document, Order):
        db.execute(
            "INSERT INTO orders VALUES (?, ?, ?)",
            (document.po_no, document.po_date.isoformat(), document.supplier),
        )
        db.executemany(
            "INSERT INTO order_lines VALUES (:doc, :line_no, :item, :qty, :unit, :price, :pack)",
            [{"doc": document.po_no, **line} for line in lines],
        )
    elif isinstance(document, Shipment):
        db.execute(
            "INSERT INTO shipments VALUES (?, ?, ?, ?)",
            (document.shipment_no, document.ship_date.isoformat(), document.supplier,
             document.po_no),
        )
        db.executemany(
            "INSERT INTO shipment_lines VALUES (:doc, :line_no, :item, :qty, :unit)",
            [{"doc": document.shipment_no, **line} for line in lines],
        )
    else:
        db.execute(
            "INSERT INTO invoices VALUES (?, ?, ?, ?, ?)",
            (document.invoice_no, document.invoice_date.isoformat(), document.supplier,
             document.po_no, document.total),
        )
        db.executemany(
            "INSERT INTO invoice_lines VALUES (:doc, :line_no, :item, :qty, :unit, :price)",
            [{"doc": document.invoice_no, **line} for line in lines],
        )


def load_text(db: sqlite3.Connection, text: str, file_name: str = "") -> None:
    """Load one interchange. Whatever cannot be used is recorded in `rejections`."""
    try:
        documents, rejections = parse_interchange(text)
    except X12Error as error:
        documents, rejections = [], [Rejection("", "", str(error), None)]
    for document in documents:
        db.execute("SAVEPOINT document")
        try:
            store(db, document)
        except sqlite3.IntegrityError as error:
            db.execute("ROLLBACK TO document")
            kind = {Order: "850", Shipment: "856", Invoice: "810"}[type(document)]
            rejections.append(Rejection(kind, "", f"already loaded: {error}", document.po_no))
        db.execute("RELEASE document")
    db.executemany(
        "INSERT INTO rejections VALUES (?, ?, ?, ?, ?)",
        [(file_name, r.doc_type, r.control_no, r.reason, r.po_no) for r in rejections],
    )


def load_folder(db: sqlite3.Connection, folder: Path) -> int:
    """Load every .edi file in a folder and return how many there were."""
    paths = sorted(Path(folder).glob("*.edi"))
    if not paths:
        raise FileNotFoundError(f"no .edi files in {folder}")
    for path in paths:
        load_text(db, path.read_text(), path.name)
    db.commit()
    return len(paths)


def match(db: sqlite3.Connection) -> pd.DataFrame:
    """Build the `matched` table and return it, one row per invoice line."""
    db.executescript(_sql("match.sql"))
    return pd.read_sql("SELECT * FROM matched", db)
