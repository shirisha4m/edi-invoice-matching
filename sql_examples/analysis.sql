-- Questions an accounts payable team might ask. Run after `edi-match match`:
--   sqlite3 -header -column edi.db < sql_examples/analysis.sql

-- 1. Which causes hold up the most invoice value?
SELECT r.root_cause,
       COUNT(*)                     AS lines,
       ROUND(SUM(m.line_value), 2)  AS invoice_value_held
FROM matched m
JOIN root_causes r USING (invoice_no, line_no)
WHERE r.root_cause <> ''
GROUP BY r.root_cause
ORDER BY invoice_value_held DESC;

-- 2. What is each supplier's mismatch rate, and its most common cause?
WITH counts AS (
    SELECT m.supplier, r.root_cause, COUNT(*) AS lines,
           ROW_NUMBER() OVER (
               PARTITION BY m.supplier ORDER BY COUNT(*) DESC, r.root_cause
           ) AS position
    FROM matched m
    JOIN root_causes r USING (invoice_no, line_no)
    WHERE r.root_cause <> ''
    GROUP BY m.supplier, r.root_cause
),
totals AS (SELECT supplier, COUNT(*) AS lines FROM matched GROUP BY supplier)
SELECT t.supplier,
       t.lines                                         AS invoice_lines,
       ROUND(100.0 * SUM(c.lines) / t.lines, 1)        AS mismatch_pct,
       MAX(CASE WHEN c.position = 1 THEN c.root_cause END) AS top_cause
FROM totals t
JOIN counts c USING (supplier)
GROUP BY t.supplier
ORDER BY mismatch_pct DESC;

-- 3. Is the mismatch rate improving month by month?
WITH monthly AS (
    SELECT strftime('%Y-%m', m.invoice_date)     AS month,
           100.0 * AVG(r.root_cause <> '')       AS mismatch_pct
    FROM matched m
    JOIN root_causes r USING (invoice_no, line_no)
    GROUP BY month
)
SELECT month,
       ROUND(mismatch_pct, 1)                                             AS mismatch_pct,
       ROUND(mismatch_pct - LAG(mismatch_pct) OVER (ORDER BY month), 1)   AS change_in_points
FROM monthly
ORDER BY month;
