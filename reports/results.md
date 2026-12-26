# Results

Written by `edi-match evaluate`. Seeds: 101, 102, 103, 104, 105.
Held-out invoice lines: 20,852, of which 2,510 have a planted problem.
The rules flagged 1,951 lines and missed 701 problems.
"Passed lines" are those the rules accepted; the top 2% (377) were reviewed.

| Measure | Mean | Range across seeds |
| --- | ---: | ---: |
| Rules: flagged lines that are real problems | 92.7% | 91.7% to 94.3% |
| Rules: real problems that are flagged | 72.0% | 70.1% to 73.1% |
| Rules: caught problems given the right cause | 90.3% | 88.3% to 92.2% |
| Isolation forest, same number of flags: precision | 65.4% | 61.3% to 68.8% |
| Isolation forest, same number of flags: recall | 50.8% | 48.5% to 54.5% |
| Passed lines, forest picks: real problems | 75.1% | 72.4% to 78.4% |
| Passed lines, history check picks: real problems | 66.0% | 52.7% to 77.3% |
| Passed lines, random picks: real problems (expected) | 3.7% | 3.4% to 3.9% |
| Passed lines, forest picks: share of missed problems found | 40.4% | 37.9% to 42.3% |
| Passed lines, history check picks: share of missed problems found | 35.5% | 28.1% to 40.0% |

## Rules, by true cause

| True cause | Lines | Flagged | Flagged with the right cause |
| --- | ---: | ---: | ---: |
| ASN_NOT_RECEIVED | 106 | 100% | 100% |
| ASN_REJECTED | 140 | 100% | 100% |
| BAD_PO_NUMBER | 174 | 100% | 100% |
| DUPLICATE_INVOICE | 173 | 100% | 100% |
| QTY_KEYED_WRONG | 148 | 100% | 100% |
| UNIT_OF_MEASURE | 129 | 100% | 100% |
| PO_PRICE_OUTDATED | 206 | 100% | 99% |
| WRONG_ITEM | 105 | 100% | 98% |
| SUPPLIER_PRICE_OUTDATED | 187 | 100% | 90% |
| ASN_QTY_ERROR | 102 | 97% | 0% |
| BILLED_NOT_SHIPPED | 228 | 92% | 92% |
| PRICE_KEYED_WRONG | 180 | 74% | 44% |
| PO_PRICE_ENTRY | 122 | 0% | 0% |
| PO_QTY_ENTRY | 126 | 0% | 0% |
| SMALL_OVERCHARGE | 384 | 0% | 0% |

## Silent problems found in the reviewed 2%

| True cause | Missed by rules | Isolation forest | History check |
| --- | ---: | ---: | ---: |
| PO_PRICE_ENTRY | 122 | 48% | 100% |
| PO_QTY_ENTRY | 126 | 56% | 97% |
| SMALL_OVERCHARGE | 384 | 39% | 1% |
