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

## Phase 5: LLM extraction (2026-12-22)

| Decision | Options | Choice | Reason | Decided by |
|---|---|---|---|---|
| Model and spend cap | - | `claude-haiku-5-5` by default, both read from `.env` | Requirement; Will approved a $3 total cap | Will |
| Text sent | Whole filing, or sections | Risk Factors and MD&A for insights; income and cash flow statements for numbers | Cheaper, and stays under the 100,000-token price jump | Will, on Claude's proposal |
| Quote matching | Exact, or loose | Word for word, ignoring only spacing and quote or dash style | A looser match would let altered quotes through | Will, on Claude's proposal |
| Units | Model converts, or Python | Model copies the printed number and unit; Python converts | The LLM never calculates | Will, on Claude's proposal |
| `llm_extractions` table | Keep, or change | Migration `0002`: adds run, tokens, cost and outcome; quotes move into the output | One call returns several quotes, and failed calls cost money too | Will, on Claude's proposal |
| Cache key | Filing, prompt version, model | Those, plus the run and a hash of exactly what was sent | An edited prompt must not return an old answer | Will set the first three, Claude added the rest |
| Final companies | - | NVDA, HD, PG, UPS, MCD, fixed before any run | NVDA and MCD have unusual layouts | Will, on Claude's proposal |
| Repeats | 1 run, or 3 | 3 runs, 3 fiscal years per filing | Shows how much answers vary; more numbers to score | Will, on Claude's proposal |
| When to stop tuning v2 | Keep editing, or stop | Stopped after one revision | v2 had no number errors and 1 rejected quote in 60; more edits would fit these five companies only | Claude |
| Page numbers in the text | Leave, or strip | Strip lines holding only a page number, for both versions | They split sentences and caused false rejections | Claude |
| Insight sample for review | Best ones, or random | Random with a fixed seed, 4 per final company | Nobody can pick flattering examples | Will, on Claude's proposal |
| Effort level | low to max | `medium` | The model's default | Claude |

## Phase 6: API and UI (2026-12-22)

| Decision | Options | Choice | Reason | Decided by |
|---|---|---|---|---|
| Where the math runs | - | Only in the API; the page formats numbers | Requirement | Will |
| Page layout | - | One plain, dense page: reported table, DCF, insights | Will asked for a finance-tool look | Will, on Claude's proposal |
| Companies in search | Every ticker, or loaded ones | Loaded ones, with no fixed list, so coverage grows as companies are loaded | A search should not trigger downloads | Will, on Claude's proposal |
| AI calls from the page | Extract on demand, or show saved | Show saved v2 insights only | A page view should never cost money | Will, on Claude's proposal |
| Missing DCF input | Stop, or let the user fill it | Stop and name it; the user can enter a value marked as not reported | Nothing is invented, but the page stays usable | Will, on Claude's proposal |
| Changing reported inputs | Allow or refuse | The API refuses, unless the value is missing | Keeps reported data and estimates apart | Will approved read-only; Claude enforced it in the API |
| P&G and McDonald's gaps | Fix tags now, or later | Later, as a separate proposal | They test the missing-data states | Will, on Claude's proposal |
| Quote check | Trust the saved result, or repeat it | Repeat it against the saved filing before showing anything | An unverified quote can never appear | Claude |
| Frontend tests | Add test libraries, or not | None; checked in a real browser | They would be new dependencies | Will, on Claude's proposal |

## Phase 7: deployment (2026-12-22)

| Decision | Options | Choice | Reason | Decided by |
|---|---|---|---|---|
| Host | Render paid ($7), Render free ($0), Railway, Fly.io | Render free with Neon free | Costs nothing; the app sleeps when idle. Claude had recommended the paid plan | Will |
| Paid AI calls | - | No endpoint makes one, and the server has no key | Requirement: visitors must not trigger paid calls | Will |
| Preloaded data | Download on first start, or keep in the repo | Keep in the repo, 1.5 MB | A clean clone needs no SEC downloads or API key | Will, on Claude's proposal |
| Containers | Page and API apart, or together | One container | One free service, and no cross-site setup | Will, on Claude's proposal |
| Rate limits | A library, or a small one of our own | Our own: 120 a minute per visitor, 300 overall | No new dependency; the overall limit holds even if addresses are faked | Will approved the approach, Claude chose the numbers |
| Visitor's address | Trust a proxy header, or not | Trust `CF-Connecting-IP`, as a setting | Render's docs do not name a header, so it must be checked after deploying | Claude |
| Startup work | Separate steps, or one process | One process updates the database, loads data and serves | Wakes faster on a small server | Claude |
