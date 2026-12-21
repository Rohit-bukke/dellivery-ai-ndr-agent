function formatDuration(seconds) {
  if (seconds === null || seconds === undefined) return '—';
  if (seconds < 60) return `${Math.round(seconds)}s`;
  if (seconds < 3600) return `${(seconds / 60).toFixed(1)}m`;
  return `${(seconds / 3600).toFixed(2)}h`;
}

function formatInr(value) {
  if (value === null || value === undefined) return '—';
  const num = Number(value);
  return Number.isFinite(num) ? `₹${num.toFixed(4)}` : '—';
}

export default function MetricsStrip({ metrics }) {
  if (!metrics) return null;

  return (
    <section aria-label="Live operational metrics">
      <div className="metrics-grid">
        <div className="metric-card">
          <span className="metric-label">Total NDR Shipments</span>
          <span className="metric-value">{metrics.total_ndr_shipments}</span>
          <span className="metric-sub">Pending: {metrics.pending_cases}</span>
        </div>

        <div className="metric-card">
          <span className="metric-label">Contacted</span>
          <span className="metric-value">{metrics.contacted_shipments}</span>
          <span className="metric-sub">Engaged customers: {metrics.engaged_customers}</span>
        </div>

        <div className="metric-card">
          <span className="metric-label">Resolved Threads</span>
          <span className="metric-value">{metrics.resolved_shipments}</span>
          <span className="metric-sub">Escalated: {metrics.escalated_cases}</span>
        </div>

        <div className="metric-card highlight">
          <span className="metric-label">Verified Rescued</span>
          <span className="metric-value">{metrics.verified_rescued_shipments}</span>
          <span className="metric-sub">TMS-confirmed rescues only</span>
        </div>

        <div className="metric-card highlight">
          <span className="metric-label">Rescue Rate</span>
          <span className="metric-value">{metrics.rescue_rate_percent.toFixed(2)}%</span>
          <span className="metric-sub">{metrics.rescue_rate_denominator}</span>
        </div>

        <div className="metric-card">
          <span className="metric-label">Avg Time to Resolve</span>
          <span className="metric-value">{formatDuration(metrics.avg_time_to_resolution_seconds)}</span>
          <span className="metric-sub">Takeovers active: {metrics.human_takeover_cases}</span>
        </div>

        <div className="metric-card">
          <span className="metric-label">AI Cost / Verified Rescue</span>
          <span className="metric-value">{formatInr(metrics.cost_per_verified_rescue_inr)}</span>
          <span className="metric-sub">
            Total: {formatInr(metrics.total_ai_cost_inr)} ({metrics.ai_provider_mode})
          </span>
        </div>
      </div>
      <p className="metric-sub" style={{ marginTop: 6 }}>
        {metrics.cost_note} · TMS mode: <strong className="mono">{metrics.tms_mode}</strong>
      </p>
    </section>
  );
}
