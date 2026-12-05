/** CSV files the scan writes (<scan>_rounds.csv, ...), read like Python's csv.DictReader. */
import * as fs from "fs";

export function parseCsv(text: string): string[][] {
  const rows: string[][] = [];
  let row: string[] = [], cell = "", q = false;
  for (let i = 0; i < text.length; i++) {
    const c = text[i];
    if (q) {
      if (c === '"') {
        if (text[i + 1] === '"') (cell += '"'), i++;
        else q = false;
      } else cell += c;
    } else if (c === '"') q = true;
    else if (c === ",") row.push(cell), (cell = "");
    else if (c === "\n" || c === "\r") {
      if (c === "\r" && text[i + 1] === "\n") i++;
      row.push(cell), rows.push(row), (row = []), (cell = "");
    } else cell += c;
  }
  if (cell !== "" || row.length) row.push(cell), rows.push(row);
  return rows.filter((r) => !(r.length === 1 && r[0] === ""));
}

/** Rows as objects by the header; a missing file gives []. Short rows have null for the rest, like
 * DictReader (restval None). */
export function readCsv(file: string): Record<string, string | null>[] {
  let text: string;
  try {
    text = fs.readFileSync(file, "utf8");
  } catch {
    return [];
  }
  if (text.charCodeAt(0) === 0xfeff) text = text.slice(1);
  const [head, ...rows] = parseCsv(text);
  if (!head) return [];
  return rows.map((r) => Object.fromEntries(head.map((h, i) => [h, i < r.length ? r[i] : null])));
}

/** A value as Python's csv module writes it: None "", booleans True/False, numbers as is. */
const cell = (v: any): string => {
  if (v === null || v === undefined) return "";
  if (v === true) return "True";
  if (v === false) return "False";
  const s = typeof v === "object" ? JSON.stringify(v) : String(v);
  return /[",\r\n]/.test(s) ? `"${s.replaceAll('"', '""')}"` : s;
};

/** rows as CSV like cli.write_csv: the header is every key in order of first appearance (or
 * fields, which also writes the header when there are no rows); "\r\n" line ends. */
export function csvText(rows: any[], fields?: string[]): string {
  if (!rows.length && !fields) return "";
  const keys = fields || [...new Set(rows.flatMap((r) => Object.keys(r)))];
  return [keys.map(cell).join(","), ...rows.map((r) => keys.map((k) => cell(r[k])).join(","))].map((l) => l + "\r\n").join("");
}
