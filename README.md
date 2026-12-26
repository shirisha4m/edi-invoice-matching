# EDI invoice matching

Finds invoices that disagree with the order or the shipment, and names the most likely reason.

It reads raw X12 files, loads them into a SQL database, compares each invoice line with its order
and shipments, and labels every mismatch with a root cause. It then tests whether an anomaly model
adds anything that plain matching rules miss.

All data is synthetic. The suppliers, parts, prices and error rates are invented.

## The problem

When a buyer and a supplier trade by EDI, three documents describe one purchase:

| Document | X12 set | Sent by | Says |
| --- | --- | --- | --- |
| Purchase order | 850 | Buyer | What was ordered, at what price |
| Advance ship notice (ASN) | 856 | Supplier | What was shipped |
| Invoice | 810 | Supplier | What to pay |

An invoice that does not match the other two is held until somebody works out why. Knowing that a
price is wrong is only half of the answer. The fix depends on whether the supplier used an old
price, the buyer's order was out of date, or somebody mistyped a digit.

## Results

Measured on five generated datasets that were not used while writing the rules. Scoring covers
20,852 invoice lines from the last four months of each, 2,510 of them with a planted problem.
Figures are means over the five datasets. The full tables are in
[reports/results.md](reports/results.md).

**The rules are the better first check.** 92.7% of the lines they flag are real problems, and they
flag 72.0% of all problems. An isolation forest allowed the same number of flags reaches 65.4% and
50.8%.

**When the rules catch a problem, they name the right cause 90.3% of the time.**

**The rules cannot see an error that all the documents share.** If the buyer orders 400 instead
of 40, the shipment and invoice agree with the order and everything matches.

![Share of each problem type the rules flag](reports/rules_by_cause.png)

**A small manual review of the lines the rules passed finds many of the rest.** Reviewing the top
2% of those lines:

| How the lines are picked | Picks that are real problems | Share of missed problems found |
| --- | ---: | ---: |
| Isolation forest | 75.1% | 40.4% |
| History check: compare price and quantity with past orders of the item | 66.0% | 35.5% |
| At random (expected) | 3.7% | 2.0% |

The two are close at 2%. With more time to review, the forest pulls well ahead, as the second chart
shows.

**The simple history check beats the model on order entry mistakes.** It finds 97% of wrong order
quantities and all wrong order prices, against 56% and 48% for the forest. The forest finds 39% of
small overcharges that stay inside the price tolerance, where the history check finds 1%. Using
the rules, then the history check, then a separate check on supplier overcharges would be a
sensible next design.

![Share of missed problems found by a review](reports/review_curve.png)

## How it works

```
.edi files -> parser -> SQLite tables -> three-way match (SQL) -> root cause rules -> mismatches.csv
                                                              \-> history features -> anomaly score
```

1. **Parse** ([x12.py](src/edi_match/x12.py)). Delimiters come from the ISA segment. Segment
   counts, control numbers and required fields are checked. A bad document is rejected on its own
   and recorded, and the rest of the file still loads.
2. **Match** ([match.sql](src/edi_match/sql/match.sql)). Quantities and prices are converted to
   single units, so 2 cases of 12 equals 24 eaches. Part shipments and combined invoices are
   handled, and duplicates are set aside so that they do not make the original look wrong.
3. **Label** ([rules.py](src/edi_match/rules.py)). Rules run in order and the first that fits wins.
   Price differences up to 2% are accepted.
4. **Score** ([model.py](src/edi_match/model.py)). Each line is compared with earlier orders of the
   same item and earlier invoices from the same supplier.

| Root cause | What gives it away |
| --- | --- |
| `BAD_PO_NUMBER` | No such order for this supplier, or nothing on the invoice fits it |
| `WRONG_ITEM` | The part number differs from the order line |
| `DUPLICATE_INVOICE` | Repeats an earlier invoice, and more is billed than was shipped |
| `ASN_REJECTED` | A shipment notice arrived but failed validation |
| `ASN_NOT_RECEIVED` | No shipment notice at all |
| `UNIT_OF_MEASURE` | The price is out by exactly the pack size |
| `PRICE_KEYED_WRONG` | Digits swapped, or the decimal point moved |
| `SUPPLIER_PRICE_OUTDATED` | The invoice uses a price that only older orders had |
| `PO_PRICE_OUTDATED` | The invoice price is new, or already used on the latest earlier order |
| `BILLED_NOT_SHIPPED` | Billed more than shipped, but no more than ordered |
| `QTY_KEYED_WRONG` | Any other quantity difference |

## Run it

Needs Python 3.11 or later.

```bash
pip install -e ".[dev]"
edi-match match data/sample        # a small dataset included here
edi-match generate data/generated  # a full year: 2,500 orders, 12 suppliers
edi-match match data/generated
edi-match evaluate                 # rebuild everything in reports/
pytest
```

`match` writes `mismatches.csv` and a database, `edi.db`.
[sql_examples/analysis.sql](sql_examples/analysis.sql) has queries for value held by cause,
mismatch rate by supplier, and the monthly trend.

## Limits

- **Synthetic data flatters the rules.** The same project plants the errors and detects them.
  Causes with a clear signature score 100%, and real files would be messier. The precision figure
  also depends on an assumed rate of price changes agreed outside EDI, the main source of false
  alarms.
- **Some causes cannot be told apart.** If a shipment notice understates the quantity, the
  documents look exactly like goods billed but not shipped. The rules always choose the second.
  Goods receipt data would settle it.
- **Mistyped prices are the weakest label.** 74% are flagged and 44% get the right cause. A single
  wrong digit can look like a price change, or stay within tolerance.
- **One planted problem per line.** Freight, tax and other invoice level charges are not covered.
- **A small part of X12.** Only the 004010 segments used here are read, and only EA and CA units.
  EDIFACT is not supported.
