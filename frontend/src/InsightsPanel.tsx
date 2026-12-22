import { type Extractions, useApi } from "./api";
import { day } from "./format";
import { ErrorMessage, Loading } from "./Status";

const CATEGORIES = [
  ["revenue_driver", "Revenue drivers"],
  ["major_risk", "Major risks"],
  ["capex_commentary", "Capex"],
] as const;

export function InsightsPanel({ url }: { url: string }) {
  const { data, error, retry } = useApi<Extractions>(url);
  return (
    <section aria-labelledby="insights">
      <h2 id="insights">
        Filing insights{" "}
        <small>written by AI; each quote is checked against the 10-K, the summary is not</small>
      </h2>
      {error ? (
        <ErrorMessage message={error} onRetry={retry} />
      ) : !data ? (
        <Loading what="insights" />
      ) : data.status === "not_extracted" ? (
        <p className="status">Not extracted yet for this company.</p>
      ) : (
        <Insights data={data} />
      )}
    </section>
  );
}

function Insights({ data }: { data: Extractions }) {
  return (
    <>
      <div className="insights">
        {CATEGORIES.map(([category, label]) => {
          const items = data.insights.filter((insight) => insight.category === category);
          return (
            <div key={category}>
              <h3>{label}</h3>
              {items.length === 0 && <p className="status">None found.</p>}
              {items.map((insight) => (
                <article key={insight.quote}>
                  <p>{insight.summary}</p>
                  <blockquote>{insight.quote}</blockquote>
                </article>
              ))}
            </div>
          );
        })}
      </div>
      <p className="legend">
        {data.filing_url && data.period_end && (
          <a href={data.filing_url} target="_blank" rel="noreferrer">
            Open the 10-K for the year ended {day(data.period_end)}
          </a>
        )}{" "}
        &middot; {data.model}
        {data.rejected > 0 && ` \u00b7 ${data.rejected} left out because the quote was not found`}
      </p>
    </>
  );
}
