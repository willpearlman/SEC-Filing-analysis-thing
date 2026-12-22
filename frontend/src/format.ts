const MINUS = "\u2212";

function fixed(value: number, digits: number): string {
  const text = Math.abs(value).toLocaleString("en-US", {
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  });
  return value < 0 && /[1-9]/.test(text) ? MINUS + text : text;
}

/** Show dollars or shares in millions. */
export const millions = (value: string, digits = 0) => fixed(Number(value) / 1e6, digits);

export const exact = (value: string) => Number(value).toLocaleString("en-US");

export const dollars = (value: string) => {
  const text = fixed(Number(value), 2);
  return text.startsWith(MINUS) ? `${MINUS}$${text.slice(1)}` : `$${text}`;
};

export const percent = (value: string, digits = 2) => `${fixed(Number(value) * 100, digits)}%`;

export function day(iso: string): string {
  return new Date(`${iso}T00:00:00Z`).toLocaleDateString("en-US", {
    timeZone: "UTC",
    year: "numeric",
    month: "short",
    day: "numeric",
  });
}

/**
 * Move the decimal point of a typed number, as text, so 4.97 becomes exactly 0.0497.
 * Returns null if the text is not a plain number.
 */
export function shiftDecimal(typed: string, places: number): string | null {
  const match = /^([+-]?)(\d*)\.?(\d*)$/.exec(typed.trim().replace(/,/g, "").replace(MINUS, "-"));
  if (!match || !(match[2] || match[3])) return null;
  const [, sign = "", whole = "", decimals = ""] = match;
  const pad = "0".repeat(Math.abs(places));
  const digits = pad + whole + decimals + pad;
  const point = pad.length + whole.length + places;
  return `${sign}${digits.slice(0, point) || "0"}.${digits.slice(point) || "0"}`;
}
