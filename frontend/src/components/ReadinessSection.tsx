import { humanize, type Readiness } from "../api";

export function ReadinessSection({ readiness: r }: { readiness: Readiness }) {
  const pct = Math.round(r.score * 100);
  const threshold = Math.round(r.threshold * 100);
  return (
    <section className="card">
      <div className="card-head">
        <h3>Readiness</h3>
        <span className={r.ready_to_draft ? "badge badge-ok" : "badge"}>
          {r.ready_to_draft ? "Ready to draft" : r.complete ? "Complete, needs agreement" : "Incomplete"}
        </span>
      </div>
      <div className="score">
        <div className="score-bar" aria-label={`Score ${pct}% of threshold ${threshold}%`}>
          <div className={`score-fill${r.score >= r.threshold ? " pass" : ""}`} style={{ width: `${pct}%` }} />
          <div className="score-threshold" style={{ left: `${threshold}%` }} title={`Threshold ${threshold}%`} />
        </div>
        <span className="score-text">
          {pct}% <span className="muted small">/ {threshold}%</span>
        </span>
      </div>
      <ul className="field-list">
        {r.fields.map((f) => (
          <li key={f.name} className="field-row">
            <span className={`dot dot-${f.state}`} title={f.state} />
            <span className="field-name">
              {humanize(f.name)}
              {!f.required && <span className="muted small"> optional</span>}
            </span>
            <span className="field-badges">
              <span className={`state state-${f.state}`}>{f.state}</span>
              {f.state === "present" && (
                <span className={f.agreed ? "badge badge-ok" : "badge badge-proposed"}>
                  {f.agreed ? "Agreed" : "Proposed"}
                </span>
              )}
            </span>
            <span className="field-reason muted small">
              {f.reason}
              {r.invalid[f.name] ? `: ${r.invalid[f.name]}` : ""}
            </span>
          </li>
        ))}
      </ul>
      <details className="collapsible">
        <summary>Why this score</summary>
        <pre className="explain">{r.explain.join("\n")}</pre>
      </details>
    </section>
  );
}
