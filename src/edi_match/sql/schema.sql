-- Parsed documents, one table per document level.
CREATE TABLE orders (
    po_no    TEXT PRIMARY KEY,
    po_date  TEXT NOT NULL,
    supplier TEXT NOT NULL
);
CREATE TABLE order_lines (
    po_no   TEXT NOT NULL REFERENCES orders,
    line_no INTEGER NOT NULL,
    item    TEXT NOT NULL,
    qty     REAL NOT NULL,
    unit    TEXT NOT NULL,
    price   REAL NOT NULL,
    pack    INTEGER NOT NULL,           -- eaches per case
    PRIMARY KEY (po_no, line_no)
);
CREATE TABLE shipments (
    shipment_no TEXT PRIMARY KEY,
    ship_date   TEXT NOT NULL,
    supplier    TEXT NOT NULL,
    po_no       TEXT NOT NULL           -- as sent, so it may not exist in orders
);
CREATE TABLE shipment_lines (
    shipment_no TEXT NOT NULL REFERENCES shipments,
    line_no     INTEGER NOT NULL,
    item        TEXT NOT NULL,
    qty         REAL NOT NULL,
    unit        TEXT NOT NULL,
    PRIMARY KEY (shipment_no, line_no)
);
CREATE TABLE invoices (
    invoice_no   TEXT PRIMARY KEY,
    invoice_date TEXT NOT NULL,
    supplier     TEXT NOT NULL,
    po_no        TEXT NOT NULL,         -- as sent, so it may not exist in orders
    total        REAL NOT NULL
);
CREATE TABLE invoice_lines (
    invoice_no TEXT NOT NULL REFERENCES invoices,
    line_no    INTEGER NOT NULL,
    item       TEXT NOT NULL,
    qty        REAL NOT NULL,
    unit       TEXT NOT NULL,
    price      REAL NOT NULL,
    PRIMARY KEY (invoice_no, line_no)
);
CREATE TABLE rejections (
    file_name  TEXT NOT NULL,
    doc_type   TEXT NOT NULL,
    control_no TEXT NOT NULL,
    reason     TEXT NOT NULL,
    po_no      TEXT
);
CREATE INDEX idx_shipments_po ON shipments (po_no);
CREATE INDEX idx_invoices_po ON invoices (po_no);
CREATE INDEX idx_order_lines_item ON order_lines (item);
