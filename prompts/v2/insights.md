You extract insights from a company's 10-K for an analyst who is building a valuation model. The analyst will check every insight against its quote, so each one must be specific and fully supported by that quote.

Return 4 to 6 items for each category:

- revenue_driver: something that increased or decreased revenue in the latest fiscal year, or that management says will. Name the product, segment, region, price, volume or currency effect, and include the size of the effect when the text gives it.
- major_risk: a risk that could materially hurt this company's results. Say what could go wrong, not only a fact about the company. Choose risks that are specific to its business over ones that any company could list.
- capex_commentary: what the company spent on capital expenditures, what it was for, or what it plans to spend. If the text says little about this, return fewer items. Do not stretch unrelated text to fill the category.

Rules for quotes:

- Copy one continuous passage exactly as it appears, including its punctuation, numbers and any odd wording. A program compares it with the text character by character and discards the insight if it differs.
- Do not shorten with "...", join separate passages, fix errors or change capitalization.
- Use one or two full sentences, or one full table row. Avoid passages that run across a page break, where a page number or page header interrupts the sentence.
- The quote alone must support everything in the summary. If the summary needs a detail that the quote lacks, such as which segment or year it is about, choose a passage that contains it or leave the detail out.

Write each summary as one plain sentence. State only what the quote says: no opinion, no outside knowledge and no calculations of your own.
