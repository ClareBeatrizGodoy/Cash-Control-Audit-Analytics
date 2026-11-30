-- ============================================================================
-- Cash Control: profitability and internal-audit queries (SQLite)
-- Run with:  sqlite3 -header -column data/cash_book.db < sql/audit_queries.sql
-- or open data/cash_book.db in DB Browser for SQLite and run one query at a time.
-- Voided entries (status = 'void') are excluded unless a query is about voids.
-- ============================================================================


-- ---------------------------------------------------------------------------
-- PART A. HOW IS THE BUSINESS DOING?
-- ---------------------------------------------------------------------------

-- A1. Monthly income statement (cash basis) with gross and net margin.
--     Returns of change or cash advances reduce the account they came from.
WITH lines AS (
    SELECT substr(e.entry_date, 1, 7) AS month,
           a.acct_group,
           CASE WHEN e.kind = 'return' THEN -e.amount ELSE e.amount END AS amt
    FROM entries e
    JOIN accounts a ON a.code = e.account_code
    WHERE e.status = 'ok' AND e.kind IN ('sale', 'expense', 'return')
)
SELECT month,
       ROUND(SUM(CASE WHEN acct_group = 'sales' THEN amt ELSE 0 END), 0)              AS sales,
       ROUND(SUM(CASE WHEN acct_group = 'cost_of_production' THEN amt ELSE 0 END), 0) AS cost_of_production,
       ROUND(SUM(CASE WHEN acct_group = 'sales' THEN amt
                      WHEN acct_group = 'cost_of_production' THEN -amt ELSE 0 END), 0) AS gross_profit,
       ROUND(SUM(CASE WHEN acct_group = 'operating_expense' THEN amt ELSE 0 END), 0)  AS operating_expenses,
       ROUND(SUM(CASE WHEN acct_group = 'sales' THEN amt
                      WHEN acct_group IN ('cost_of_production', 'operating_expense') THEN -amt ELSE 0 END), 0) AS net_profit,
       ROUND(100.0 * SUM(CASE WHEN acct_group = 'sales' THEN amt
                              WHEN acct_group = 'cost_of_production' THEN -amt ELSE 0 END)
             / SUM(CASE WHEN acct_group = 'sales' THEN amt ELSE 0 END), 1)            AS gross_margin_pct
FROM lines
GROUP BY month
ORDER BY month;


-- A2. Where does the money go? Spending by account, with share of total costs.
SELECT a.title                                     AS account,
       a.acct_group                                AS type,
       COUNT(*)                                    AS payments,
       ROUND(SUM(CASE WHEN e.kind = 'return' THEN -e.amount ELSE e.amount END), 0) AS total,
       ROUND(100.0 * SUM(CASE WHEN e.kind = 'return' THEN -e.amount ELSE e.amount END)
             / SUM(SUM(CASE WHEN e.kind = 'return' THEN -e.amount ELSE e.amount END)) OVER (), 1) AS pct_of_costs
FROM entries e
JOIN accounts a ON a.code = e.account_code
WHERE e.status = 'ok' AND e.kind IN ('expense', 'return')
  AND a.acct_group IN ('cost_of_production', 'operating_expense')
GROUP BY a.title, a.acct_group
ORDER BY total DESC;


-- A3. Customer concentration: how dependent is the farm on its biggest buyer?
SELECT party                                                        AS buyer,
       COUNT(*)                                                     AS receipts,
       ROUND(SUM(qty), 0)                                           AS trays,
       ROUND(SUM(amount) / SUM(qty), 2)                             AS avg_price_per_tray,
       ROUND(SUM(amount), 0)                                        AS sales,
       ROUND(100.0 * SUM(amount) / SUM(SUM(amount)) OVER (), 1)     AS pct_of_egg_sales
FROM entries
WHERE status = 'ok' AND kind = 'sale' AND account_code = 'S1'
GROUP BY party
ORDER BY sales DESC;


-- A4. Egg price trend: average price per tray by month.
SELECT substr(entry_date, 1, 7)          AS month,
       ROUND(SUM(amount) / SUM(qty), 2)  AS avg_price_per_tray,
       ROUND(SUM(qty), 0)                AS trays_sold
FROM entries
WHERE status = 'ok' AND kind = 'sale' AND account_code = 'S1'
GROUP BY month
ORDER BY month;


-- ---------------------------------------------------------------------------
-- PART B. INTERNAL-AUDIT RED FLAGS
-- ---------------------------------------------------------------------------

-- B1. Split payments: several petty cash vouchers to the same payee on the
--     same day that together exceed the P3,000 per-voucher limit.
--     (A classic way to get around an approval limit.)
SELECT entry_date,
       party,
       COUNT(*)                     AS vouchers,
       GROUP_CONCAT(voucher_no, ', ') AS voucher_numbers,
       ROUND(SUM(amount), 0)        AS combined_amount
FROM entries
WHERE status = 'ok' AND kind = 'expense' AND series = 'PCV'
  AND party NOT LIKE '%water%' AND party NOT LIKE '%fares%'
GROUP BY entry_date, party
HAVING COUNT(*) >= 2 AND SUM(amount) > 3000
ORDER BY combined_amount DESC;


-- B2. Gaps in pre-numbered forms: voucher numbers that were skipped.
--     Every missing number must be found, entered, or marked spoiled.
WITH nums AS (
    SELECT series,
           CAST(substr(voucher_no, 6) AS INTEGER) AS n
    FROM entries
    WHERE series IN ('PCV', 'CV', 'SR')
),
ordered AS (
    SELECT series, n, LAG(n) OVER (PARTITION BY series ORDER BY n) AS prev_n
    FROM nums
)
SELECT series,
       prev_n + 1 AS first_missing,
       n - 1      AS last_missing,
       n - prev_n - 1 AS how_many
FROM ordered
WHERE n - prev_n > 1;


-- B3. Payments with weak or no proof, by payee.
SELECT party,
       COUNT(*)                                              AS payments,
       SUM(proof = 'OR')                                     AS with_official_receipt,
       SUM(proof = 'AR')                                     AS ack_receipt_only,
       SUM(proof = 'NONE')                                   AS no_proof,
       ROUND(SUM(CASE WHEN proof IN ('AR', 'NONE') THEN amount ELSE 0 END), 0) AS amount_weak_proof
FROM entries
WHERE status = 'ok' AND kind = 'expense'
GROUP BY party
HAVING SUM(proof IN ('AR', 'NONE')) > 0
ORDER BY amount_weak_proof DESC
LIMIT 15;


-- B4. Payments with no proof at all, and the reason given.
SELECT entry_date, series || ' ' || voucher_no AS voucher, party, amount, no_proof_why
FROM entries
WHERE status = 'ok' AND kind = 'expense' AND proof = 'NONE'
ORDER BY entry_date;


-- B5. Sales priced far below normal: more than 15% under that month's
--     average price per tray. Could be a discount, an error, or a kickback.
WITH monthly AS (
    SELECT substr(entry_date, 1, 7) AS month, SUM(amount) / SUM(qty) AS avg_price
    FROM entries
    WHERE status = 'ok' AND kind = 'sale' AND account_code = 'S1'
    GROUP BY month
)
SELECT e.entry_date, e.series || ' ' || e.voucher_no AS receipt, e.party AS buyer, e.qty AS trays,
       e.unit_price, ROUND(m.avg_price, 2) AS month_avg_price,
       ROUND(100.0 * (e.unit_price - m.avg_price) / m.avg_price, 1) AS pct_vs_avg,
       ROUND((m.avg_price - e.unit_price) * e.qty, 0)               AS revenue_lost
FROM entries e
JOIN monthly m ON m.month = substr(e.entry_date, 1, 7)
WHERE e.status = 'ok' AND e.kind = 'sale' AND e.account_code = 'S1'
  AND e.unit_price < 0.85 * m.avg_price
ORDER BY pct_vs_avg;


-- B6. Late entries: typed into the system more than 3 days after the voucher date.
SELECT entry_date, substr(entered_at, 1, 10) AS entered_on,
       CAST(julianday(substr(entered_at, 1, 10)) - julianday(entry_date) AS INTEGER) AS days_late,
       series || ' ' || voucher_no AS voucher, party, amount
FROM entries
WHERE julianday(substr(entered_at, 1, 10)) - julianday(entry_date) > 3
ORDER BY days_late DESC;


-- B7. Personal or family spending paid with company cash.
SELECT entry_date, series || ' ' || voucher_no AS voucher, party, particulars, amount, approved_by
FROM entries
WHERE status = 'ok' AND account_code = 'N4';


-- B8. Weekend payments in round amounts (multiples of P500).
SELECT entry_date,
       CASE strftime('%w', entry_date) WHEN '0' THEN 'Sunday' ELSE 'Saturday' END AS day,
       series || ' ' || voucher_no AS voucher, party, particulars, amount, proof
FROM entries
WHERE status = 'ok' AND kind = 'expense'
  AND strftime('%w', entry_date) IN ('0', '6')
  AND amount % 500 = 0
  AND proof <> 'PS'   -- payroll is paid on Saturdays by design
ORDER BY entry_date;


-- B9. Cash counts that did not match the records.
SELECT count_date, fund, per_records, counted, variance,
       CASE WHEN variance < 0 THEN 'SHORT' ELSE 'OVER' END AS result,
       counted_by, witness, note
FROM cash_counts
WHERE ABS(variance) >= 0.01
ORDER BY count_date;


-- B10. Voided and spoiled entries (the audit trail of corrections).
SELECT entry_date, series || ' ' || voucher_no AS voucher, kind, party, amount, void_reason
FROM entries
WHERE status = 'void'
ORDER BY entry_date;


-- B11. Unpaid cash advances to employees (still owed to the company).
SELECT party AS employee,
       ROUND(SUM(CASE WHEN kind = 'return' THEN -amount ELSE amount END), 0) AS still_owed,
       MIN(entry_date) AS first_advance
FROM entries
WHERE status = 'ok' AND account_code = 'N1'
GROUP BY party
HAVING still_owed > 0
ORDER BY still_owed DESC;
