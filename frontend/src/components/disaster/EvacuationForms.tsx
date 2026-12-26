/** Structured row editor with an optional raw JSON override. */
export interface Field {
  key: string;
  label: string;
  type?: "number" | "text";
  options?: string[];
  initial?: string;
}
export type FormRow = Record<string, string>;

export const DEMAND_FIELDS: Field[] = [
  { key: "name", label: "Name" }, { key: "center_lat", label: "Latitude", type: "number" },
  { key: "center_lon", label: "Longitude", type: "number" },
  { key: "person_count", label: "Persons", type: "number" },
  { key: "vehicle_count", label: "Vehicles", type: "number" },
  { key: "persons_per_vehicle", label: "Persons per vehicle", type: "number", initial: "2.5" },
  { key: "departure_profile", label: "Departure", options: ["IMMEDIATE", "STAGED_LINEAR", "EXPONENTIAL_WAVE"] },
  { key: "departure_window_s", label: "Window (s)", type: "number", initial: "0" },
];
export const SHELTER_FIELDS: Field[] = [
  { key: "name", label: "Name" }, { key: "lat", label: "Latitude", type: "number" },
  { key: "lon", label: "Longitude", type: "number" },
  { key: "capacity_persons", label: "Capacity", type: "number" },
  { key: "approval_status", label: "Approval", options: ["USER_DESIGNATED", "OFFICIAL_SOURCED", "UNAPPROVED_CANDIDATE"] },
  { key: "operational_status", label: "Status", options: ["UNKNOWN", "OPEN", "FULL", "CLOSED", "HAZARD_EXPOSED"] },
];

export const newRow = (fields: Field[]): FormRow =>
  Object.fromEntries(fields.map((f) => [f.key, f.initial ?? f.options?.[0] ?? ""]));

/** Blank values are omitted, so "unknown" is never turned into zero. */
export function toPayload(rows: FormRow[], fields: Field[], idKey: string, prefix: string) {
  return rows.map((row, i) => {
    const out: Record<string, unknown> = { [idKey]: row[idKey] || `${prefix}-${i + 1}` };
    for (const f of fields) {
      const value = (row[f.key] ?? "").trim();
      if (value === "") continue;
      if (f.type === "number" && !Number.isFinite(Number(value))) throw new Error(`Row ${i + 1}: ${f.label} must be a number.`);
      out[f.key] = f.type === "number" ? Number(value) : value;
    }
    return out;
  });
}

export function RowsEditor({ noun, fields, rows, onChange, json, onJson, rowAction }: {
  noun: string;
  fields: Field[];
  rows: FormRow[];
  onChange: (rows: FormRow[]) => void;
  json: string;
  onJson: (text: string) => void;
  rowAction?: (row: FormRow) => React.ReactNode;
}) {
  const set = (i: number, key: string, value: string) =>
    onChange(rows.map((r, j) => (j === i ? { ...r, [key]: value } : r)));
  return (
    <div>
      {rows.map((row, i) => (
        <fieldset key={i} style={{ border: "1px solid #dee2e6", margin: "0 0 6px", padding: 6 }}>
          <legend>{noun} {i + 1}</legend>
          <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 4 }}>
            {fields.map((f) => (
              <label key={f.key} style={{ display: "grid" }}>{f.label}
                {f.options ? (
                  <select value={row[f.key]} onChange={(e) => set(i, f.key, e.target.value)}>
                    {f.options.map((o) => <option key={o} value={o}>{o.toLowerCase().replace(/_/g, " ")}</option>)}
                  </select>
                ) : (
                  <input style={{ minWidth: 0 }} inputMode={f.type === "number" ? "decimal" : "text"}
                    value={row[f.key]} onChange={(e) => set(i, f.key, e.target.value)} />
                )}
              </label>
            ))}
          </div>
          {rowAction?.(row)}
          <button type="button" onClick={() => onChange(rows.filter((_, j) => j !== i))}>Remove {noun.toLowerCase()} {i + 1}</button>
        </fieldset>
      ))}
      <button type="button" onClick={() => onChange([...rows, newRow(fields)])}>Add {noun.toLowerCase()}</button>
      <details>
        <summary>Advanced: JSON (replaces the form, needed for cohorts and polygons)</summary>
        <textarea aria-label={`${noun} JSON`} rows={4} style={{ width: "100%" }} value={json}
          onChange={(e) => onJson(e.target.value)} />
      </details>
    </div>
  );
}
