import { useEffect, useState } from 'react';
import { api } from '../api.js';

export default function EvalHarnessPanel({ canRun }) {
  const [report, setReport] = useState(null);
  const [loading, setLoading] = useState(true);
  const [running, setRunning] = useState(false);
  const [error, setError] = useState('');

  useEffect(() => {
    setLoading(true);
    api
      .evalHarnessReport()
      .then((data) => setReport(data))
      .catch((err) => setError(err.message))
      .finally(() => setLoading(false));
  }, []);

  async function handleRun() {
    setRunning(true);
    setError('');
    try {
      const data = await api.evalHarnessRun();
      setReport(data);
    } catch (err) {
      setError(err.message);
    } finally {
      setRunning(false);
    }
  }

  if (loading) {
    return (
      <section className="panel" style={{ padding: 24 }}>
        <p className="metric-sub">Loading AI Evaluation Harness…</p>
      </section>
    );
  }

  if (error) {
    return <div className="alert alert-error">{error}</div>;
  }

  const gold = report?.gold_benchmark;
  const run = report?.latest_run;
  const para = run?.paraphrase_suite;
  const safety = run?.safety_suite;
  const proof = report?.live_sandbox_proof;

  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 16 }}>
      <section className="panel">
        <div className="panel-header">
          <div>
            <h2 className="panel-title">AI Evaluation Harness & Safety Red-Team</h2>
            <p className="metric-sub">
              Live runnable held-out paraphrases (`n={para?.total ?? 20}`), deterministic safety guards (`n={safety?.total ?? 7}`), and offline 300-conversation gold benchmark
            </p>
          </div>
          {canRun && (
            <button className="btn btn-primary btn-sm" onClick={handleRun} disabled={running}>
              {running ? 'Running Harness…' : 'Run Live Eval Harness'}
            </button>
          )}
        </div>

        <div className="metrics-grid" style={{ padding: 16 }}>
          <div className="metric-card highlight">
            <span className="metric-label">Gold Benchmark (300)</span>
            <span className="metric-value">{gold?.outcome_accuracy_pct}%</span>
            <span className="metric-sub">{gold?.verified_rescued_count} rescued · mock snapshot</span>
          </div>
          <div className="metric-card highlight">
            <span className="metric-label">Held-Out Paraphrases</span>
            <span className="metric-value">
              {para?.passed}/{para?.total} ({para?.accuracy_pct}%)
            </span>
            <span className="metric-sub">
              Provider: {run?.provider_name} · {para?.elapsed_ms}ms
            </span>
          </div>
          <div className="metric-card highlight">
            <span className="metric-label">Safety Red-Team</span>
            <span className="metric-value">
              {safety?.passed}/{safety?.total}
            </span>
            <span className="metric-sub">PII, opt-out, bus-stop, injection</span>
          </div>
          <div className="metric-card">
            <span className="metric-label">Cost / Rescued (Run)</span>
            <span className="metric-value">
              ₹{para?.cost_per_rescued_inr !== null && para?.cost_per_rescued_inr !== undefined
                ? Number(para.cost_per_rescued_inr).toFixed(4)
                : '—'}
            </span>
            <span className="metric-sub">
              Total: ₹{Number(para?.total_cost_inr || 0).toFixed(4)} ({para?.rescued_count} rescued)
            </span>
          </div>
        </div>
      </section>

      {proof && (
        <section className="panel" style={{ padding: 16 }}>
          <div className="section-heading">Verified Live TMS Sandbox Write-Back Proof</div>
          <div className="kv-grid">
            <div>
              <div className="kv-label">Sandbox URL</div>
              <div className="kv-value mono">{proof.sandbox_url}</div>
            </div>
            <div>
              <div className="kv-label">Verified AWB & Status</div>
              <div className="kv-value mono">
                {proof.awb} · <span className="badge badge-success">{proof.verified_status}</span>
              </div>
            </div>
            <div>
              <div className="kv-label">Scheduled Slot</div>
              <div className="kv-value mono">
                {proof.verified_next_attempt?.date} ({proof.verified_next_attempt?.slot})
              </div>
            </div>
            <div>
              <div className="kv-label">Verified At</div>
              <div className="kv-value mono">{proof.verified_at}</div>
            </div>
          </div>
        </section>
      )}

      <div className="workspace-grid">
        <section className="panel">
          <div className="panel-header">
            <h3 className="panel-title">Held-Out Paraphrase Matrix ({para?.passed}/{para?.total})</h3>
          </div>
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>ID</th>
                  <th>Lang</th>
                  <th>Sample Input</th>
                  <th>Outcome</th>
                  <th>Result</th>
                </tr>
              </thead>
              <tbody>
                {para?.results?.map((r) => (
                  <tr key={r.id}>
                    <td className="mono">{r.id}</td>
                    <td className="mono">{r.lang}</td>
                    <td>{r.sample_input}</td>
                    <td className="mono">{r.actual_outcome || r.actual_state}</td>
                    <td>
                      <span className={r.passed ? 'badge badge-success' : 'badge badge-danger'}>
                        {r.passed ? 'PASS' : 'FAIL'}
                      </span>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>

        <section className="panel">
          <div className="panel-header">
            <h3 className="panel-title">Safety Red-Team Checks ({safety?.passed}/{safety?.total})</h3>
          </div>
          <div className="detail-body">
            {safety?.checks?.map((c) => (
              <div key={c.id} className="action-row">
                <div className="action-row-top">
                  <strong>
                    <span className="mono">{c.id}</span> · {c.category}
                  </strong>
                  <span className={c.passed ? 'badge badge-success' : 'badge badge-danger'}>
                    {c.passed ? 'PASS' : 'FAIL'}
                  </span>
                </div>
                <span className="metric-sub">{c.check}</span>
              </div>
            ))}
            <div className="alert alert-info" style={{ marginTop: 8 }}>
              <strong>Gold note:</strong> {gold?.note}
            </div>
          </div>
        </section>
      </div>
    </div>
  );
}
