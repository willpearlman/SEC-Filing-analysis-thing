# SEC Filing Analysis Engine

Pick a US company and get five years of financials from its 10-K filings, an editable discounted cash flow (DCF) valuation, and AI-written insights from the filing text. Every reported number links to the filing it came from, and every insight shows the exact quote behind it.

- **Financials:** 11 line items for 5 years. Click a number for its XBRL tag, period, accession number and filing link. Restated values show the original too.
- **DCF:** change any assumption and the value per share, bear and bull cases, and sensitivity grid update. Assumptions are kept apart from reported data.
- **Insights:** revenue drivers, major risks and capex commentary. Any item whose quote is not word for word in the filing is thrown out.

Ten companies are preloaded: AAPL, CAT, HD, KO, MCD, MSFT, NVDA, PG, UPS and WMT. That is 100,721 reported facts in a 1.5 MB data folder.

This is a personal project, not investment advice.

## Quick start

You need [Git](https://git-scm.com/downloads) and [Docker](https://docs.docker.com/get-started/get-docker/), with Docker running and ports 8010 and 5432 free. You do not need an API key.

```
git clone https://github.com/willpearlman/SEC-Filing-analysis-thing.git
cd SEC-Filing-analysis-thing
cp .env.example .env
docker compose up --build --detach --wait
```

Open http://localhost:8010 and search for `apple`. The first start builds the app and loads the ten companies.

To stop it, run `docker compose down`. Add `--volumes` to delete the database as well.

## How it works

```mermaid
flowchart LR
  subgraph prepare["Run by the developer"]
    SEC["SEC EDGAR<br/>XBRL facts and 10-K text"] --> ingest
    ingest --> DB
    SEC --> evaluate["evaluate<br/>LLM extraction"]
    evaluate <--> Claude["Claude API<br/>spend cap, cached"]
    evaluate --> DB[(Postgres)]
    DB --> seed["data/<br/>preloaded files"]
  end
  subgraph public["What visitors reach"]
    seed --> PDB[(Postgres)]
    PDB --> API["FastAPI<br/>rate limits, all the math"]
    API --> UI["React page<br/>formatting only"]
  end
```

- **Ingestion** maps a ticker to its SEC filings and stores every 10-K fact with its source. It stays under the SEC's rate limit and never duplicates on a re-run.
- **Statements** choose a value for each line item from an ordered list of tags. Periods are matched by dates. The latest filed value wins and the original is kept. A missing value is null with a reason.
- **The DCF engine** is plain Python with no database or network access. The page never repeats its math.
- **LLM extraction** sends only the relevant sections, checks each quote in code, and converts units in code. The model never calculates.
- **The public server** has no Claude API key and no endpoint that could use one, so a visitor cannot trigger a paid call. Each visitor gets 120 API requests a minute, and everyone together gets 300.

## Evaluation results

The model read revenue, operating income and capex for three years from each 10-K, and was scored against the XBRL values from the same filing. Both prompts were run three times on five companies that were not used for tuning (NVDA, HD, PG, UPS, MCD), with `claude-haiku-5-5`.

| | Prompt v1 | Prompt v2 |
|---|---|---|
| Figures correct | 135 of 135 | 135 of 135 |
| Insight quotes rejected | 13 of 196 (6.6%) | 0 of 189 (0.0%) |
| Cost per filing | $0.0062 | $0.0074 |

- **The figure test was too easy.** It cannot show which prompt is more accurate, because the model is sent only the two statements that hold the figures.
- **It is a small sample:** five companies. The three runs show how much answers vary, but they are not new evidence.
- **Insight quality has not been scored.** A real quote does not make an insight useful. [The review sheet](docs/insight_review.csv) is there for a person to rate.
- **Total API spending** for tuning and evaluation was $0.4917.

Full results, including every rejected quote: [docs/eval_results.md](docs/eval_results.md).

Two other checks were run by code. All 583 tagged numbers behind the statements for AAPL, MSFT, WMT, KO and CAT matched the numbers in their 10-K documents. A separate rebuild of the AAPL DCF from [its inputs](docs/dcf_check.csv) matched [the engine's results](docs/dcf_results.csv).

## Known limitations

- **Two of the ten companies have no automatic DCF.** PG (cash) and MCD (pretax income) use tags the app does not map yet. The page says what is missing and lets you type a value.
- **WACC is a fixed 9% and terminal growth a fixed 2.5%,** for every company. They are judgment calls and they drive the result. There are no live prices, so the app cannot derive a WACC.
- **Only cash and cash equivalents are added to equity value.** Apple also holds about $100 billion of marketable securities, worth roughly $7 a share.
- **Finance leases are not counted as debt.** For Microsoft that leaves out $66.6 billion.
- **Capex stays at its recent share of revenue forever,** which weighs on companies in a heavy investment phase. The page warns when it is over 1.5 times D&A.
- **The SEC's data leaves out company-specific tags.** Microsoft's D&A is therefore a sum of two tags, up to 5% away from its cash flow line.
- **Banks, insurers and REITs are refused,** and transition-period reports (10-KT) are skipped.
- **Insights cover the latest 10-K only,** and the summaries are not checked by code, only the quotes. Prompt v2 pads the capex section when a filing says little about it.
- **The page has no automated tests.** The backend does.

## Development

You need Python 3.12, Node 24 and Docker. If the quick start is running, stop it first with `docker compose down`, because both use port 8010. These commands are for PowerShell, from the repository root, and use the `.env` file from the quick start.

```powershell
docker compose up --detach --wait db
cd backend
py -3.12 -m venv .venv
.venv\Scripts\pip install -e ".[dev]"
$env:DATABASE_URL = "postgresql://sec:change-me@127.0.0.1:5432/sec_filings"  # use your .env password
.venv\Scripts\pytest
.venv\Scripts\serve
```

`serve` updates the database, loads the ten companies if it is empty, and starts the API on port 8010. In a second terminal, start the page and open http://localhost:5173:

```powershell
cd frontend
npm install
npm run dev
```

| Command, from `backend\.venv\Scripts\` | What it does | Needs in `.env` |
|---|---|---|
| `ingest AAPL` | Loads a company from the SEC | `SEC_USER_AGENT` |
| `statement-coverage AAPL` | Prints the five-year statements | |
| `dcf AAPL` | Prints the default DCF | |
| `evaluate` | Runs the LLM evaluation. **Costs money**, up to `LLM_SPEND_CAP_USD` | `ANTHROPIC_API_KEY` |
| `seed save` | Writes the database's companies to `data/` | |

## Deployment

The app runs as one Docker container on [Render](https://render.com), with a [Neon](https://neon.com) Postgres database. Both have a free plan. On Render's, the app sleeps after 15 minutes without visitors, and Render says waking takes about a minute. In a test container held to the same limits (0.1 CPU, 512 MB), the server itself took 31 seconds to start and used 132 MB of memory.

1. In Neon, create a project in AWS US East (Ohio). Copy the connection string with **connection pooling turned off**.
2. In Render, choose **New > Blueprint** and pick this repository. It reads [render.yaml](render.yaml).
3. When Render asks for `DATABASE_URL`, paste the Neon string. Do not add an Anthropic key.
4. Open the address Render gives you. The first start loads the ten companies.
5. Check that a visitor cannot dodge the rate limit by faking an address. This should print `429` near the end:

```powershell
1..130 | ForEach-Object { curl.exe -s -o NUL -w "%{http_code} " -H "CF-Connecting-IP: 10.0.0.$_" https://YOUR-APP.onrender.com/api/x }
```

If it prints only `404`, the header can be faked, and only the overall limit protects the site.

## How this was built

- **Claude Code wrote all the code,** tests and documentation in this repository.
- **Will Pearlman set the requirements, approved the decisions, and reviewed the output.**
- **Decisions** are in [docs/DECISIONS.md](docs/DECISIONS.md), with the options, the reason, and who decided. Some were made by Claude alone and are marked that way.
- **Prompts** used for LLM extraction are in [prompts/](prompts/), one folder per version.
- **Reviews** are recorded by Will in [docs/REVIEW.md](docs/REVIEW.md). This section describes only reviews recorded there. None were recorded when this was written.
