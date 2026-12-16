import { api, formatDateTime, humanize, type EvalRun } from "../api";
import { usePageData } from "./usePageData";

/** Latency and cost are ceilings (lower is better); everything else is a floor on a 0..1 fraction. */
function lowerIsBetter(name: string): boolean {
  return name.endsWith("_ms") || name.endsWith("_usd");
}

function formatMetric(name: string, value: number): string {
  if (name.endsWith("_ms")) return `${Math.round(value).toLocaleString()} ms`;
  if (name.endsWith("_usd")) return `$${value < 0.01 ? value.toFixed(4) : value.toFixed(2)}`;
  return `${(value * 100).toFixed(1)}%`;
}

function metricPasses(name: string, value: number, floor: number | undefined): boolean | null {
  if (floor === undefined) return null;
  return lowerIsBetter(name) ? value <= floor : value >= floor;
}

function metricLabel(name: string): string {
  return humanize(name.replace(/_(ms|usd)$/, ""));
}

function Tile({ name, run }: { name: string; run: EvalRun }) {
  const value = run.metrics[name];
  const floor = run.floors[name];
  const pass = metricPasses(name, value, floor);
  const fraction = !lowerIsBetter(name);
  return (
    <div className={`tile${pass === false ? " tile-fail" : ""}`}>
      <div className="tile-label">{metricLabel(name)}</div>
      <div className="tile-value">{formatMetric(name, value)}</div>
      {fraction && (
        <div className="tile-bar">
          <div className="tile-fill" style={{ width: `${Math.max(0, Math.min(1, value)) * 100}%` }} />
          {floor !== undefined && <div className="tile-floor" style={{ left: `${floor * 100}%` }} />}
        </div>
      )}
      <div className="tile-foot small">
        {floor === undefined ? (
          <span className="muted">no floor</span>
        ) : (
          <>
            <span className="muted">
              {lowerIsBetter(name) ? "ceiling" : "floor"} {formatMetric(name, floor)}
            </span>
            <span className={pass ? "pass" : "fail"}>{pass ? "Pass" : "Fail"}</span>
          </>
        )}
      </div>
    </div>
  );
}

export function EvalsPage({ onError }: { onError: (e: unknown) => void }) {
  const { data, loading, failedStatus, reload } = usePageData(api.evalRuns, onError, true);
  const latest = data?.[0];
  return (
    <main className="page">
      <div className="page-head">
        <div>
          <h2>Evaluations</h2>
          <p className="muted small">Golden-dataset runs. CI fails the build when a metric crosses its floor.</p>
        </div>
        <button className="btn" onClick={reload} disabled={loading}>
          Refresh
        </button>
      </div>

      {failedStatus === 404 && (
        <div className="banner">The evaluation results endpoint is not available on this server yet.</div>
      )}
      {data && data.length === 0 && <div className="banner">No evaluation runs recorded yet.</div>}

      {latest && (
        <>
          <div className="run-head">
            <span className={`badge ${latest.passed ? "badge-ok" : "badge-fail"}`}>
              {latest.passed ? "Passed" : "Failed"}
            </span>
            <span>
              Latest run {formatDateTime(latest.created_at)} · dataset {latest.dataset_version} · extractor{" "}
              {latest.extractor}
              {latest.git_commit ? ` · ${latest.git_commit.slice(0, 7)}` : ""}
            </span>
          </div>
          <div className="tiles">
            {Object.keys(latest.metrics).map((name) => (
              <Tile key={name} name={name} run={latest} />
            ))}
          </div>
          <h3 className="section-title">Recent runs</h3>
          <div className="table-wrap">
            <table className="table">
              <thead>
                <tr>
                  <th>When</th>
                  <th>Result</th>
                  <th>Dataset</th>
                  <th>Extractor</th>
                  <th>Commit</th>
                  {Object.keys(latest.metrics).map((n) => (
                    <th key={n}>{metricLabel(n)}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {data!.slice(0, 10).map((r) => (
                  <tr key={r.id}>
                    <td className="nowrap">{formatDateTime(r.created_at)}</td>
                    <td>
                      <span className={`badge ${r.passed ? "badge-ok" : "badge-fail"}`}>{r.passed ? "Pass" : "Fail"}</span>
                    </td>
                    <td>{r.dataset_version}</td>
                    <td>{r.extractor}</td>
                    <td>
                      <code>{r.git_commit ? r.git_commit.slice(0, 7) : ""}</code>
                    </td>
                    {Object.keys(latest.metrics).map((n) => {
                      const v = r.metrics[n];
                      const pass = v === undefined ? null : metricPasses(n, v, r.floors[n]);
                      return (
                        <td key={n} className={`nowrap${pass === false ? " fail" : ""}`}>
                          {v === undefined ? "" : formatMetric(n, v)}
                        </td>
                      );
                    })}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
    </main>
  );
}
