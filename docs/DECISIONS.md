# Decisions

"Will" means Will set it as a requirement. "Will, on Claude's proposal" means Claude laid out the choice and Will approved it. "Claude" means Claude chose it and told Will afterwards, so it is open to change. Phases 1 to 3 were logged during Phase 4.

## Phase 1: data model (2026-12-22)

| Decision | Options | Choice | Reason | Decided by |
|---|---|---|---|---|
| Fact uniqueness | With or without accession number | Company, tag, unit, period and accession number | Keeps restated values | Will |
| Filing URL | On each fact, or once per filing | Once per filing; every fact must link to one | URLs stay consistent | Will, on Claude's proposal |
| Restated values | `is_latest` flag, or choose when reading | Choose when reading | A flag goes wrong if filings load out of order | Will, on Claude's proposal |
| Filing key | Accession number alone, or with company | Company and accession number | One combined 10-K can cover several companies | Will, on Claude's proposal |
| NaN and infinity | Allow or reject | Reject in the database | They are never real reported values | Claude |

## Phase 2: ingestion (2026-12-22)

| Decision | Options | Choice | Reason | Decided by |
|---|---|---|---|---|
| Request rate | Anything under 10 per second | 8 per second, 5 attempts with backoff | Leaves a margin under the SEC limit | Will set the limit, Claude the numbers |
| Cache life | Forever, or expiring | 24 hours, with `--refresh` | New filings appear without manual clearing | Claude |
| Conflicting values in one filing | Pick one, or store null | Null with a reason | Picking one would be a guess | Claude |
| Out-of-scope companies | Load anyway, or refuse | Refuse by SIC code | CLAUDE.md excludes banks, insurers and REITs | Will set the scope, Claude the codes |
| History | 5 years, or everything | Store everything, limit when reading | Older years cost little and may be useful | Claude |
| Transition reports (10-KT) | Include or skip | Skip | They do not cover a full year | Claude |

## Phase 3: statements (2026-12-22)

| Decision | Options | Choice | Reason | Decided by |
|---|---|---|---|---|
| Annual periods | `fy` field, or dates | Dates: 350 to 380 days ending on the fiscal year-end | `fy` describes the filing, not the data | Will set dates, Claude the day range |
| Tag order | See `backend/app/tag_map.py` | Latest filing first, then tag order | A restatement can use a different tag | Will, on Claude's proposal |
| Microsoft D&A | Null, or depreciation + amortization | The sum, labeled derived | Its own total uses a tag missing from the SEC data | Will, on Claude's proposal |
| Finance leases | In or out of total debt | Out | Matches the debt lines on the balance sheet | Will, on Claude's proposal |
| Unreported short-term debt | Null total, or leave it out with a note | Leave it out with a note | Microsoft does not tag it every year | Will, on Claude's proposal |
| Caterpillar capex | With or without equipment bought to lease out | Without, with a note | Matches one line in the 10-K | Will, on Claude's proposal |
| Missing EBIT | Null, or build it from pretax income | Null | A built figure would mean something different | Will, on Claude's proposal |

## Phase 4: DCF (2026-12-22)

| Decision | Options | Choice | Reason | Decided by |
|---|---|---|---|---|
| Cash flow and equity formulas | - | As written in the Phase 4 prompt | Requirement | Will |
| WACC | Per company from market data, or fixed | Fixed 9%, editable | Market prices are out of scope | Will, on Claude's proposal |
| Terminal growth | - | Fixed 2.5%, editable | Below long-run US economic growth | Will, on Claude's proposal |
| Revenue growth | Flat, or fading | 4-year average, in equal steps to the terminal rate | Avoids a sudden drop after year 5 | Will, on Claude's proposal |
| Margin, D&A, capex, working capital | Latest year, 3 years or 5 years | 3-year totals | Recent, but not tied to one year | Will, on Claude's proposal |
| Tax rate | 3 years or 5 years | 5-year totals | Smooths AAPL's one-off 24.1% in 2024 | Will, on Claude's proposal |
| Scenarios | Also move WACC, or operations only | Growth +/- 2 points, margin x 0.9 or 1.1 | The grid already covers WACC and terminal growth | Will, on Claude's proposal |
| Marketable securities | Add to cash, or leave out | Leave out and note it | Follows the Phase 4 formula | Will, on Claude's proposal |
| High capex | Ease toward D&A, or hold | Hold, warn above 1.5 times D&A | Easing would need a guess | Will, on Claude's proposal |
| Unusual tax rate | Reject, or warn | Warn outside 0% to 50% | It can be real, but should be seen | Claude |
| Number type | Float or decimal | Decimal | Keeps reported values exact | Claude |
