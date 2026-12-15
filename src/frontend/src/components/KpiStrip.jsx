/**
 * KpiStrip — one divided strip of figures.
 *
 * Figures are set as type (label over value), never as icon tiles. Numeric values use the
 * large tabular step; words such as a date or a status use the text step so they never wrap
 * the strip into uneven heights.
 */
export function KpiStrip({ items, className = "" }) {
  return (
    <dl className={`kpi-strip ${className}`.trim()}>
      {items.map(({ label, value, kind = "number" }) => (
        <div key={label} className="kpi-strip-item">
          <dt className="kpi-strip-label">{label}</dt>
          <dd className={kind === "text" ? "kpi-strip-value kpi-strip-value-text" : "kpi-strip-value"}>
            {value}
          </dd>
        </div>
      ))}
    </dl>
  );
}
