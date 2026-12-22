import { useState } from "react";
import type { Cell, Figure, Financials, Row } from "./api";
import { day, exact, millions } from "./format";

const digits = (row: Row) => (row.unit === "shares" ? 1 : 0);

export function FinancialsTable({ data }: { data: Financials }) {
  const [selected, setSelected] = useState<{ row: number; column: number } | null>(null);
  const row = selected && data.rows[selected.row];
  const cell = selected && row?.cells[selected.column];
  const periodEnd = selected && data.period_ends[selected.column];

  return (
    <section aria-labelledby="financials">
      <h2 id="financials">
        Reported <small>from 10-K filings &middot; $ and shares in millions</small>
      </h2>
      <div className="scroll">
        <table>
          <thead>
            <tr>
              <th scope="col">Fiscal year ended</th>
              {data.period_ends.map((end) => (
                <th key={end} scope="col">
                  {day(end)}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {data.rows.map((r, rowIndex) => (
              <tr key={r.item}>
                <th scope="row">{r.label}</th>
                {r.cells.map((c, column) => {
                  const isSelected = selected?.row === rowIndex && selected.column === column;
                  return (
                    <td key={data.period_ends[column]} className={isSelected ? "selected" : ""}>
                      <button
                        type="button"
                        className="number"
                        aria-expanded={isSelected}
                        title={c.latest ? "Show source" : "Missing: show why"}
                        onClick={() => setSelected(isSelected ? null : { row: rowIndex, column })}
                      >
                        {c.latest ? millions(c.latest.value, digits(r)) : "\u2014"}
                        <sup>
                          {c.restated && "*"}
                          {c.latest?.derived && "\u2020"}
                        </sup>
                      </button>
                    </td>
                  );
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="legend">
        Click a number for its source. * restated since first filed &middot; &dagger; sum of several
        lines &middot; &mdash; missing
      </p>
      {row && cell && periodEnd && (
        <SourcePanel
          row={row}
          cell={cell}
          periodEnd={periodEnd}
          onClose={() => setSelected(null)}
        />
      )}
    </section>
  );
}

function SourcePanel(props: { row: Row; cell: Cell; periodEnd: string; onClose: () => void }) {
  const { row, cell, periodEnd, onClose } = props;
  return (
    <div className="source" role="region" aria-label="Source">
      <button type="button" className="close" onClick={onClose}>
        Close
      </button>
      <h3>
        Source: {row.label}, year ended {day(periodEnd)}
      </h3>
      {cell.latest ? (
        <FigureSources figure={cell.latest} />
      ) : (
        <p>Missing. {cell.missing_reason}</p>
      )}
      {cell.restated && cell.original && (
        <>
          <h3>Originally filed as {millions(cell.original.value, digits(row))}</h3>
          <FigureSources figure={cell.original} />
        </>
      )}
    </div>
  );
}

function FigureSources({ figure }: { figure: Figure }) {
  return (
    <>
      {figure.note && <p>{figure.note}</p>}
      <div className="scroll">
        <table>
          <thead>
            <tr>
              <th scope="col">XBRL tag</th>
              <th scope="col">Value</th>
              <th scope="col">Unit</th>
              <th scope="col">Period</th>
              <th scope="col">Accession number</th>
              <th scope="col">Filing</th>
            </tr>
          </thead>
          <tbody>
            {figure.sources.map((source) => (
              <tr key={source.tag}>
                <th scope="row">{source.tag}</th>
                <td>{exact(source.value)}</td>
                <td>{source.unit}</td>
                <td>
                  {source.period_start
                    ? `${day(source.period_start)} to ${day(source.period_end)}`
                    : `At ${day(source.period_end)}`}
                </td>
                <td>{source.accession_number}</td>
                <td>
                  <a href={source.filing_url} target="_blank" rel="noreferrer">
                    Open filing ({day(source.filing_date)})
                  </a>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </>
  );
}
