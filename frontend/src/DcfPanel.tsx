import { useState } from "react";
import { type Dcf, type DcfInput, type DcfResult, type ForecastYear, useApi } from "./api";
import { dollars, millions, percent, shiftDecimal } from "./format";
import { ErrorMessage, Loading } from "./Status";

// People type percentages and millions; the API takes fractions and whole amounts.
const PLACES = { fraction: -2, USD: 6, shares: 6 };

export function DcfPanel({ url }: { url: string }) {
  const [typed, setTyped] = useState<Record<string, string>>({});
  const [edits, setEdits] = useState<Record<string, string>>({});
  const { data, error, loading, retry } = useApi<Dcf>(url, JSON.stringify(edits), 300);

  const parse = (input: DcfInput, text: string) => shiftDecimal(text, PLACES[input.unit]);
  const isInvalid = (input: DcfInput) => {
    const text = typed[input.name];
    return text !== undefined && parse(input, text) === null;
  };

  function edit(input: DcfInput, text: string) {
    setTyped({ ...typed, [input.name]: text });
    const amount = parse(input, text);
    // While the text is not a number, keep calculating with the last one that was.
    if (amount !== null) setEdits({ ...edits, [input.name]: amount });
  }

  function reset(input: DcfInput) {
    const { [input.name]: _text, ...otherTyped } = typed;
    const { [input.name]: _edit, ...otherEdits } = edits;
    setTyped(otherTyped);
    setEdits(otherEdits);
  }

  if (!data) {
    return (
      <section>
        <h2>DCF</h2>
        {error ? <ErrorMessage message={error} onRetry={retry} /> : <Loading what="DCF" />}
      </section>
    );
  }

  const invalid = data.inputs.some(isInvalid);
  const field = (input: DcfInput) => (
    <InputField
      key={input.name}
      input={input}
      typed={typed[input.name]}
      invalid={isInvalid(input)}
      onEdit={(text) => edit(input, text)}
      onReset={() => reset(input)}
    />
  );
  return (
    <div className="columns">
      <div>
        <section className="assumptions" aria-labelledby="assumptions">
          <h2 id="assumptions">
            DCF assumptions <small>estimates, not reported data</small>
          </h2>
          {data.inputs.filter((i) => i.kind === "assumption").map(field)}
          {Object.keys(typed).length > 0 && (
            <button
              type="button"
              onClick={() => {
                setTyped({});
                setEdits({});
              }}
            >
              Reset all
            </button>
          )}
        </section>
        <section aria-labelledby="reported-inputs">
          <h2 id="reported-inputs">
            Reported inputs <small>from the latest 10-K &middot; millions</small>
          </h2>
          {data.inputs.filter((i) => i.kind === "reported").map(field)}
          {data.notes.length > 0 && (
            <details>
              <summary>Notes on the reported data ({data.notes.length})</summary>
              <ul>
                {data.notes.map((note) => (
                  <li key={note}>{note}</li>
                ))}
              </ul>
            </details>
          )}
        </section>
      </div>
      <section aria-labelledby="results" aria-busy={loading}>
        <h2 id="results">
          Results <small>calculated from the inputs; not investment advice</small>
        </h2>
        {error && <ErrorMessage message={error} onRetry={retry} />}
        {invalid && <ErrorMessage message="Fix the highlighted input to update the results." />}
        {!error && data.error && (
          <div className={loading || invalid ? "stale" : ""}>
            <ErrorMessage message={data.error} />
          </div>
        )}
        {data.result && (
          <div className={loading || error || invalid ? "stale" : ""}>
            <Results result={data.result} />
          </div>
        )}
      </section>
    </div>
  );
}

function display(input: DcfInput, value: string): string {
  if (input.unit === "fraction") return percent(value).replace("%", "");
  return millions(value, input.unit === "shares" ? 1 : 0);
}

function InputField(props: {
  input: DcfInput;
  typed: string | undefined;
  invalid: boolean;
  onEdit: (text: string) => void;
  onReset: () => void;
}) {
  const { input, typed, invalid, onEdit, onReset } = props;
  const isMissing = input.default === null;
  const suffix = input.unit === "fraction" ? "%" : "";
  if (input.kind === "reported" && !isMissing) {
    return (
      <div className="field" title={input.how}>
        <span>{input.label}</span>
        <span className="fixed">{input.default && display(input, input.default)}</span>
      </div>
    );
  }
  return (
    <div className="field" title={input.how}>
      <label htmlFor={input.name}>{input.label}</label>
      <span>
        <input
          id={input.name}
          inputMode="decimal"
          autoComplete="off"
          aria-invalid={invalid}
          placeholder={isMissing ? "missing" : ""}
          value={typed ?? (input.default === null ? "" : display(input, input.default))}
          onChange={(event) => onEdit(event.target.value)}
        />
        <span className="suffix">{suffix}</span>
      </span>
      {typed !== undefined && (
        <small>
          {isMissing
            ? "your value, not reported"
            : `edited; default ${display(input, input.default!)}${suffix}`}{" "}
          <button type="button" className="link" onClick={onReset}>
            {isMissing ? "clear" : "reset"}
          </button>
          {invalid && <span className="error"> Enter a number</span>}
        </small>
      )}
      {isMissing && (
        <details>
          <summary>Why it is missing</summary>
          <ul>
            {input.missing_reasons.map((reason) => (
              <li key={reason}>{reason}</li>
            ))}
          </ul>
        </details>
      )}
    </div>
  );
}

const FORECAST_ROWS: [string, keyof ForecastYear][] = [
  ["Revenue", "revenue"],
  ["EBIT", "ebit"],
  ["Tax on EBIT", "tax"],
  ["D&A", "d_and_a"],
  ["Capex", "capex"],
  ["Increase in working capital", "working_capital_change"],
  ["Free cash flow", "fcff"],
  ["Present value", "present_value"],
];

function Results({ result }: { result: DcfResult }) {
  const { valuation, scenarios, grid } = result;
  const perShare = (value: string | null) => (value === null ? "n/a" : dollars(value));
  return (
    <>
      <dl>
        <div className="headline">
          <dt>Value per share</dt>
          <dd>{dollars(valuation.value_per_share)}</dd>
        </div>
        <div title="Year 1 growth 2 points lower, EBIT margin 10% lower">
          <dt>Bear</dt>
          <dd>{perShare(scenarios.bear)}</dd>
        </div>
        <div title="Year 1 growth 2 points higher, EBIT margin 10% higher">
          <dt>Bull</dt>
          <dd>{perShare(scenarios.bull)}</dd>
        </div>
        <div>
          <dt>Enterprise value, $M</dt>
          <dd>{millions(valuation.enterprise_value)}</dd>
        </div>
        <div>
          <dt>Equity value, $M</dt>
          <dd>{millions(valuation.equity_value)}</dd>
        </div>
      </dl>
      {valuation.warnings.map((warning) => (
        <p key={warning} className="warning">
          Warning: {warning}
        </p>
      ))}
      <h3>Forecast, $ millions</h3>
      <div className="scroll">
        <table>
          <thead>
            <tr>
              <th scope="col" />
              {valuation.forecast.map((year) => (
                <th key={year.year} scope="col">
                  Year {year.year}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            <tr>
              <th scope="row">Revenue growth</th>
              {valuation.forecast.map((year) => (
                <td key={year.year}>{percent(year.growth)}</td>
              ))}
            </tr>
            {FORECAST_ROWS.map(([label, name]) => (
              <tr key={name} className={name === "fcff" ? "total" : ""}>
                <th scope="row">{label}</th>
                {valuation.forecast.map((year) => (
                  <td key={year.year}>{millions(String(year[name]))}</td>
                ))}
              </tr>
            ))}
            <tr>
              <th scope="row">Present value of terminal value</th>
              <td colSpan={valuation.forecast.length}>
                {millions(valuation.terminal_present_value)}
              </td>
            </tr>
          </tbody>
        </table>
      </div>
      <h3>Sensitivity: value per share by WACC (down) and terminal growth (across)</h3>
      <div className="scroll">
        <table className="grid">
          <thead>
            <tr>
              <th scope="col">WACC</th>
              {grid[0]?.map((cell) => (
                <th key={cell.terminal_growth} scope="col">
                  {percent(cell.terminal_growth)}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {grid.map((row, rowIndex) => (
              <tr key={row[0]?.wacc}>
                <th scope="row">{row[0] && percent(row[0].wacc)}</th>
                {row.map((cell, column) => (
                  <td
                    key={cell.terminal_growth}
                    title={cell.error ?? undefined}
                    className={rowIndex === 2 && column === 2 ? "current" : ""}
                  >
                    {perShare(cell.value_per_share)}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </>
  );
}
