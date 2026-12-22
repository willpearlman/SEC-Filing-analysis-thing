import { useCallback, useEffect, useState } from "react";

// Amounts arrive as strings so that no digits are lost. The browser only formats them.

export interface Company {
  ticker: string;
  name: string;
  cik: string;
}

export interface Source {
  tag: string;
  unit: string;
  value: string;
  period_start: string | null;
  period_end: string;
  accession_number: string;
  filing_date: string;
  filing_url: string;
}

export interface Figure {
  value: string;
  derived: boolean;
  note: string | null;
  sources: Source[];
}

export interface Cell {
  latest: Figure | null;
  original: Figure | null;
  restated: boolean;
  missing_reason: string | null;
}

export interface Row {
  item: string;
  label: string;
  unit: "USD" | "shares";
  cells: Cell[];
}

export interface Financials {
  company: Company;
  period_ends: string[];
  rows: Row[];
}

export interface DcfInput {
  name: string;
  label: string;
  kind: "assumption" | "reported";
  unit: "fraction" | "USD" | "shares";
  value: string | null;
  default: string | null;
  edited: boolean;
  how: string;
  missing_reasons: string[];
}

export interface ForecastYear {
  year: number;
  growth: string;
  revenue: string;
  ebit: string;
  tax: string;
  d_and_a: string;
  capex: string;
  working_capital_change: string;
  fcff: string;
  present_value: string;
}

export interface GridCell {
  wacc: string;
  terminal_growth: string;
  value_per_share: string | null;
  error: string | null;
}

export interface DcfResult {
  valuation: {
    forecast: ForecastYear[];
    terminal_present_value: string;
    enterprise_value: string;
    equity_value: string;
    value_per_share: string;
    warnings: string[];
  };
  scenarios: { bear: string | null; base: string | null; bull: string | null };
  grid: GridCell[][];
}

export interface Dcf {
  inputs: DcfInput[];
  result: DcfResult | null;
  error: string | null;
  notes: string[];
}

export interface Extractions {
  status: "ready" | "not_extracted";
  filing_url: string | null;
  period_end: string | null;
  model: string | null;
  insights: { category: string; summary: string; quote: string }[];
  rejected: number;
}

async function request<T>(url: string, signal: AbortSignal, body?: string): Promise<T> {
  let response: Response;
  try {
    response = await fetch(url, {
      signal,
      ...(body !== undefined && {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body,
      }),
    });
  } catch (error) {
    if (signal.aborted) throw error;
    throw new Error("Could not reach the server");
  }
  const data = await response.json().catch(() => null);
  if (!response.ok) {
    const detail = data?.detail;
    throw new Error(
      typeof detail === "string" ? detail : `The server returned an error (${response.status})`,
    );
  }
  return data as T;
}

export interface Loadable<T> {
  data: T | null; // stays in place while newer data loads
  error: string | null;
  loading: boolean;
  retry: () => void;
}

/** Load from the API again whenever the URL or body changes, dropping replies that arrive late. */
export function useApi<T>(url: string, body?: string, delay = 0): Loadable<T> {
  const [state, setState] = useState<Omit<Loadable<T>, "retry">>({
    data: null,
    error: null,
    loading: true,
  });
  const [attempt, setAttempt] = useState(0);
  const retry = useCallback(() => setAttempt((n) => n + 1), []);

  useEffect(() => {
    const controller = new AbortController();
    setState((previous) => ({ ...previous, loading: true, error: null }));
    const timer = setTimeout(async () => {
      try {
        const data = await request<T>(url, controller.signal, body);
        if (!controller.signal.aborted) setState({ data, error: null, loading: false });
      } catch (error) {
        if (!controller.signal.aborted) {
          setState((previous) => ({
            ...previous,
            error: (error as Error).message,
            loading: false,
          }));
        }
      }
    }, delay);
    return () => {
      clearTimeout(timer);
      controller.abort();
    };
  }, [url, body, delay, attempt]);

  return { ...state, retry };
}
