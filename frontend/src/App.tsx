import { useEffect, useState } from "react";
import { type Company, type Financials, useApi } from "./api";
import { DcfPanel } from "./DcfPanel";
import { FinancialsTable } from "./FinancialsTable";
import { InsightsPanel } from "./InsightsPanel";
import { Search } from "./Search";
import { ErrorMessage, Loading } from "./Status";

const tickerFromUrl = () => new URLSearchParams(location.search).get("ticker")?.toUpperCase() ?? "";

export function App() {
  const [ticker, setTicker] = useState(tickerFromUrl);

  useEffect(() => {
    const onBack = () => setTicker(tickerFromUrl());
    addEventListener("popstate", onBack);
    return () => removeEventListener("popstate", onBack);
  }, []);

  function open(company: Company) {
    history.pushState(null, "", `?ticker=${encodeURIComponent(company.ticker)}`);
    setTicker(company.ticker);
  }

  return (
    <>
      <header>
        <strong>SEC filing analysis</strong>
        <Search onSelect={open} />
      </header>
      <main>
        {/* The key gives each company a fresh page, so edits never carry over. */}
        {ticker ? (
          <CompanyPage key={ticker} ticker={ticker} />
        ) : (
          <p className="status">Search for a company to begin.</p>
        )}
      </main>
    </>
  );
}

function CompanyPage({ ticker }: { ticker: string }) {
  const base = `/api/companies/${encodeURIComponent(ticker)}`;
  const financials = useApi<Financials>(`${base}/financials`);
  const company = financials.data?.company;

  useEffect(() => {
    document.title = `${ticker} \u00b7 SEC filing analysis`;
  }, [ticker]);

  if (financials.error) {
    return <ErrorMessage message={financials.error} onRetry={financials.retry} />;
  }
  if (!financials.data) return <Loading what="financials" />;
  return (
    <>
      <h1>
        {company?.name}{" "}
        <small>
          {company?.ticker} &middot; CIK {company?.cik}
        </small>
      </h1>
      <FinancialsTable data={financials.data} />
      <DcfPanel url={`${base}/dcf`} />
      <InsightsPanel url={`${base}/extractions`} />
    </>
  );
}
