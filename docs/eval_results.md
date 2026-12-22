# LLM extraction: evaluation results

Written by `evaluate` on 2026-12-22. Results are reported as they came out, including failures.

- Model: `claude-haiku-5-5`, effort `medium`, 3 runs per filing
- Prompt v1: `cc24e7e93f70` (hash of the files in `prompts/v1/`)
- Prompt v2: `bc048bfd1244` (hash of the files in `prompts/v2/`)
- Total API spending so far, tuning included: $0.4917

## Final scores: companies not used for tuning

Companies: NVDA, HD, PG, UPS, MCD. This is the result to rely on.

| | v1 | v2 |
|---|---|---|
| **Accuracy** | **100.0% (135 of 135)** | **100.0% (135 of 135)** |
| Accuracy in each run | 100.0%, 100.0%, 100.0% | 100.0%, 100.0%, 100.0% |
| Wrong | 0 | 0 |
| Rejected | 0 | 0 |
| Missing | 0 | 0 |
| Failed | 0 | 0 |
| **Insight quotes rejected** | **6.6% (13 of 196)** | **0.0% (0 of 189)** |
| Figure quotes rejected | 0.0% (0 of 135) | 0.0% (0 of 135) |
| Insights kept per filing | 12.2 | 12.6 |
| Failed calls | 0 | 0 |
| **Cost per filing** | **$0.0062** | **$0.0074** |
| Tokens per filing (in / out) | 49,243 / 2,626 | 50,084 / 4,759 |

### Accuracy by figure

| | v1 | v2 |
|---|---|---|
| revenue | 100.0% (45 of 45) | 100.0% (45 of 45) |
| operating income | 100.0% (45 of 45) | 100.0% (45 of 45) |
| capex | 100.0% (45 of 45) | 100.0% (45 of 45) |

## Tuning scores

Companies: AAPL, MSFT, WMT, KO, CAT. v2 was adjusted on these, so expect them to flatter v2.

| | v1 | v2 |
|---|---|---|
| **Accuracy** | **100.0% (135 of 135)** | **100.0% (135 of 135)** |
| Accuracy in each run | 100.0%, 100.0%, 100.0% | 100.0%, 100.0%, 100.0% |
| Wrong | 0 | 0 |
| Rejected | 0 | 0 |
| Missing | 0 | 0 |
| Failed | 0 | 0 |
| **Insight quotes rejected** | **6.7% (13 of 193)** | **0.5% (1 of 194)** |
| Figure quotes rejected | 0.0% (0 of 135) | 0.0% (0 of 135) |
| Insights kept per filing | 12.0 | 12.9 |
| Failed calls | 0 | 0 |
| **Cost per filing** | **$0.0066** | **$0.0081** |
| Tokens per filing (in / out) | 53,672 / 2,489 | 54,513 / 5,348 |

## How to read this

- **Accuracy:** correct figures out of all expected figures: revenue, operating income and capex for 3 years per filing. Rejected, missing and failed figures count against it.
- **Correct:** matches the XBRL value from the same filing, to the filing's own rounding.
- **Rejected:** the quote was not in the text sent, or did not contain the number.
- **Small sample:** 5 companies per set. Repeat runs show how much answers vary, but they are not new evidence, so a gap of a few points between v1 and v2 may be chance.
- **Insights:** a kept quote proves the text exists, not that the insight is useful or that the summary is right. That needs human review: see `docs/insight_review.csv`.
- **Too easy to compare on accuracy:** every version got every figure right, so this test cannot show which is more accurate. The model is sent only the two statements that hold the figures, from large companies with clear labels. Expect lower scores on messier filings.
- **Memory:** the model may have seen some of these filings in training.

## Every error on the final companies

### v1

- Rejected insight: HD run 2, capex_commentary, quote is not in the source text: 'The OBBBA ... contains a broad range of tax provisions, including the allowance to expense 100% of the cost of qualified property and immediate expensing of domestic research and experimental expenditures.'
- Rejected insight: HD run 2, major_risk, quote is not in the source text: 'Unauthorized parties, including criminal threat actors, nation-states, or insiders (including associates or contractors engaged in fraudulent or malicious activities), have in the past gained access, and will continue to attempt to gain access, to these systems and data through technical vulnerabilities, breach of security policies, fraud or other means of deceiving or coercing our associates, contractors or third-party service providers.'
- Rejected insight: HD run 3, major_risk, quote is not in the source text: 'The high interest rate environment that persisted throughout fiscal 2025 and the significant increase in home prices in recent years have impacted housing affordability. Together, these factors have contributed to historically low levels of housing turnover, which has reduced demand for projects and other purchases associated with buying and selling a home.'
- Rejected insight: MCD run 1, major_risk, quote is not in the source text: 'Cybersecurity threats continue to become more sophisticated, including AI-enabled attacks and deepfake technology.'
- Rejected insight: NVDA run 1, major_risk, quote is not in the source text: "Our customers' and partners' ability to secure capital and energy and to build complex datacenter infrastructure timely"
- Rejected insight: NVDA run 1, major_risk, quote is not in the source text: 'We are defending a securities class action lawsuit from multiple shareholders asserting claims that we and certain of our officers made false and/or misleading statements related to channel inventory and the impact of cryptocurrency mining on GPU demand in 2017 and 2018.'
- Rejected insight: NVDA run 2, major_risk, quote is not in the source text: 'Export controls and other restrictions targeting GPUs and semiconductors associated with AI, which have been imposed and are likely to be more restrictive, would further limit our ability to export our technology, products, or services, creating a competitive disadvantage for us and negatively impacting our business and financial results.'
- Rejected insight: PG run 1, capex_commentary, quote is not in the source text: 'Adjusted free cash flow is defined as operating cash flow less capital expenditures and excluding payments for the transitional tax resulting from the 2017 U.S. Tax Act.'
- Rejected insight: PG run 1, major_risk, quote is not in the source text: 'The Gillette indefinite-lived intangible asset is susceptible to impairment risk. Adverse changes in the business or in the macroeconomic environment including foreign currency devaluation, increasing global inflation or market contraction from an economic recession or geopolitical conflicts, could reduce the underlying cash flows'
- Rejected insight: PG run 3, major_risk, quote is not in the source text: 'Our operations outside the U.S. generate more than 50% of our annual net sales. Fluctuations in exchange rates for foreign currencies have and could reduce the U.S. dollar value of sales, earnings and cash flows we receive from non-U.S. markets.'
- Rejected insight: PG run 3, major_risk, quote is not in the source text: 'The Gillette indefinite-lived intangible asset is susceptible to impairment risk. Adverse changes in the business or in the macroeconomic environment including foreign currency devaluation, increasing global inflation or market contraction from an economic recession or geopolitical conflicts, could reduce the underlying cash flows used to estimate the fair value of the Gillette indefinite-lived intangible asset and result in a future impairment charge.'
- Rejected insight: PG run 3, major_risk, quote is not in the source text: 'We may reduce further or discontinue our operations in Russia due to significant and cumulative sanctions and export controls and counter-sanctions, monetary, currency or payment controls, restrictions on data transfers or access to financial institutions and services.'
- Rejected insight: UPS run 3, major_risk, quote is not in the source text: 'Changes in general economic conditions, including geopolitical uncertainty, tensions and/or conflicts, trade policies and tariffs, could adversely affect demand and results.'

### v2

None.
