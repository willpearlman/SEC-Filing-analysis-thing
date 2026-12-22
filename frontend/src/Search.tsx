import { type FormEvent, useEffect, useState } from "react";
import { type Company, useApi } from "./api";

export function Search({ onSelect }: { onSelect: (company: Company) => void }) {
  const [text, setText] = useState("");
  const [open, setOpen] = useState(false);
  const [submitted, setSubmitted] = useState(false);
  const query = text.trim();
  const { data, error, loading } = useApi<Company[]>(
    `/api/companies?q=${encodeURIComponent(query)}`,
    undefined,
    150,
  );

  function select(company: Company) {
    onSelect(company);
    setText("");
    setOpen(false);
    setSubmitted(false);
  }

  // Enter can come before the results do, so open the first match once they arrive.
  useEffect(() => {
    if (!submitted || loading) return;
    setSubmitted(false);
    if (!error && data?.[0]) select(data[0]);
  }, [submitted, loading, error, data]);

  function submit(event: FormEvent) {
    event.preventDefault();
    if (query) setSubmitted(true);
  }

  return (
    <form
      className="search"
      role="search"
      onSubmit={submit}
      onBlur={(event) => {
        if (!event.currentTarget.contains(event.relatedTarget)) setOpen(false);
      }}
      onKeyDown={(event) => {
        if (event.key === "Escape") setOpen(false);
      }}
    >
      <input
        type="search"
        aria-label="Search by ticker or company name"
        placeholder="Ticker or company name"
        value={text}
        onFocus={() => setOpen(true)}
        onChange={(event) => {
          setText(event.target.value);
          setOpen(true);
          setSubmitted(false);
        }}
      />
      {open && (
        <ul>
          {error && <li className="error">{error}</li>}
          {!error && !data && <li>Loading&hellip;</li>}
          {!error && !loading && data?.length === 0 && (
            <li>No match. This company may not be available yet.</li>
          )}
          {!error &&
            data?.map((company) => (
              <li key={company.cik}>
                <button type="button" onClick={() => select(company)}>
                  <b>{company.ticker}</b> {company.name}
                </button>
              </li>
            ))}
        </ul>
      )}
    </form>
  );
}
