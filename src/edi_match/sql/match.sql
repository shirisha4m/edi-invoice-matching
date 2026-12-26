-- Three-way match: one row per invoice line, next to its order and shipments.
-- Quantities and prices are converted to eaches, so 2 cases of 12 equals 24 eaches.

DROP TABLE IF EXISTS shipped;
DROP TABLE IF EXISTS billed;
DROP TABLE IF EXISTS duplicates;
DROP TABLE IF EXISTS matched;

CREATE TABLE shipped AS
SELECT s.po_no, sl.line_no,
       sl.qty * CASE sl.unit WHEN 'CA' THEN ol.pack ELSE 1 END AS qty_ea
FROM shipment_lines sl
JOIN shipments s USING (shipment_no)
JOIN order_lines ol ON ol.po_no = s.po_no AND ol.line_no = sl.line_no;
CREATE INDEX idx_shipped ON shipped (po_no, line_no);

CREATE TABLE billed AS
SELECT il.invoice_no, il.line_no, i.po_no, i.invoice_date,
       il.qty   * CASE il.unit WHEN 'CA' THEN ol.pack ELSE 1 END AS qty_ea,
       il.price / CASE il.unit WHEN 'CA' THEN ol.pack ELSE 1 END AS price_ea
FROM invoice_lines il
JOIN invoices i USING (invoice_no)
JOIN order_lines ol ON ol.po_no = i.po_no AND ol.line_no = il.line_no;
CREATE INDEX idx_billed ON billed (po_no, line_no);

-- A duplicate repeats an earlier invoice line for line AND takes the order's
-- billed quantity above what was shipped. The second test spares an order that
-- really did ship in two equal parts.
CREATE TABLE duplicates AS
WITH signature AS (
    SELECT invoice_no, group_concat(line, '|') AS content
    FROM (
        SELECT invoice_no, line_no || ':' || item || ':' || qty || ':' || price AS line
        FROM invoice_lines
        ORDER BY invoice_no, line_no
    )
    GROUP BY invoice_no
),
po_shipped AS (SELECT po_no, SUM(qty_ea) AS qty_ea FROM shipped GROUP BY po_no),
po_billed  AS (SELECT po_no, SUM(qty_ea) AS qty_ea FROM billed  GROUP BY po_no)
SELECT DISTINCT later.invoice_no
FROM invoices later
JOIN invoices earlier
  ON  earlier.po_no = later.po_no
  AND earlier.supplier = later.supplier
  AND (earlier.invoice_date, earlier.invoice_no) < (later.invoice_date, later.invoice_no)
JOIN signature a ON a.invoice_no = later.invoice_no
JOIN signature b ON b.invoice_no = earlier.invoice_no AND b.content = a.content
LEFT JOIN po_shipped ps ON ps.po_no = later.po_no
LEFT JOIN po_billed  pb ON pb.po_no = later.po_no
WHERE COALESCE(pb.qty_ea, 0) > COALESCE(ps.qty_ea, 0);

CREATE TABLE matched AS
WITH ship_total AS (
    SELECT po_no, line_no, SUM(qty_ea) AS qty_ea FROM shipped GROUP BY po_no, line_no
),
bill_total AS (   -- duplicates are left out, so they do not make the original look wrong
    SELECT po_no, line_no, SUM(qty_ea) AS qty_ea
    FROM billed
    WHERE invoice_no NOT IN (SELECT invoice_no FROM duplicates)
    GROUP BY po_no, line_no
)
SELECT
    il.invoice_no,
    il.line_no,
    i.invoice_date,
    i.supplier,
    i.po_no,
    il.item                                   AS invoice_item,
    ol.item                                   AS order_item,
    il.qty * il.price                         AS line_value,
    ol.pack,
    o.po_date,
    o.po_no IS NOT NULL                       AS po_found,
    EXISTS (                                  -- does anything on the invoice fit the order?
        SELECT 1
        FROM invoice_lines il2
        JOIN order_lines ol2 ON ol2.po_no = i.po_no AND ol2.item = il2.item
        WHERE il2.invoice_no = i.invoice_no
    )                                         AS any_item_on_po,
    d.invoice_no IS NOT NULL                  AS is_duplicate,
    ol.qty * CASE ol.unit WHEN 'CA' THEN ol.pack ELSE 1 END   AS order_qty_ea,
    ol.price / CASE ol.unit WHEN 'CA' THEN ol.pack ELSE 1 END AS order_price_ea,
    b.qty_ea                                  AS invoice_qty_ea,
    b.price_ea                                AS invoice_price_ea,
    st.qty_ea                                 AS shipped_total_ea,
    bt.qty_ea                                 AS billed_total_ea,
    EXISTS (                                  -- does one shipment have exactly this quantity?
        SELECT 1 FROM shipped s
        WHERE s.po_no = i.po_no AND s.line_no = il.line_no AND s.qty_ea = b.qty_ea
    )                                         AS fits_a_shipment,
    EXISTS (
        SELECT 1 FROM rejections r WHERE r.doc_type = '856' AND r.po_no = i.po_no
    )                                         AS asn_was_rejected,
    EXISTS (                                  -- was this item ordered at this price before?
        SELECT 1
        FROM order_lines past
        JOIN orders po ON po.po_no = past.po_no
        WHERE past.item = ol.item
          AND po.po_date < o.po_date
          AND ABS(past.price / CASE past.unit WHEN 'CA' THEN past.pack ELSE 1 END - b.price_ea)
              <= 0.002 * b.price_ea
    )                                         AS price_seen_before,
    (                                         -- price on the item's latest earlier order
        SELECT past.price / CASE past.unit WHEN 'CA' THEN past.pack ELSE 1 END
        FROM order_lines past
        JOIN orders po ON po.po_no = past.po_no
        WHERE past.item = ol.item AND po.po_date < o.po_date
        ORDER BY po.po_date DESC, po.po_no DESC
        LIMIT 1
    )                                         AS last_price_ea
FROM invoice_lines il
JOIN invoices i USING (invoice_no)
LEFT JOIN orders o       ON o.po_no = i.po_no AND o.supplier = i.supplier
LEFT JOIN order_lines ol ON ol.po_no = o.po_no AND ol.line_no = il.line_no
LEFT JOIN billed b       ON b.invoice_no = il.invoice_no AND b.line_no = il.line_no
LEFT JOIN ship_total st  ON st.po_no = i.po_no AND st.line_no = il.line_no
LEFT JOIN bill_total bt  ON bt.po_no = i.po_no AND bt.line_no = il.line_no
LEFT JOIN duplicates d   ON d.invoice_no = i.invoice_no
ORDER BY i.invoice_date, il.invoice_no, il.line_no;
