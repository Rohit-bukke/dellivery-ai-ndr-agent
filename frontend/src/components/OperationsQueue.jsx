export function statusBadgeClass(value) {
  if (!value) return 'badge badge-neutral';
  if (['CONFIRMED', 'RESOLVED', 'REATTEMPT_SCHEDULED', 'ADDRESS_UPDATED', 'PREPAID_LINK_SENT'].includes(value)) {
    return 'badge badge-success';
  }
  if (['UNKNOWN', 'PENDING', 'ESCALATED', 'HUMAN_TAKEOVER', 'REMINDER_SENT', 'AWAITING_CONFIRMATION'].includes(value)) {
    return 'badge badge-warn';
  }
  if (['FAILED', 'OPTED_OUT', 'RTO_MARKED'].includes(value)) {
    return 'badge badge-danger';
  }
  return 'badge badge-info';
}

const REASONS = [
  'CUSTOMER_NOT_REACHABLE',
  'ADDRESS_ISSUE',
  'FUTURE_DELIVERY_REQUESTED',
  'CUSTOMER_REFUSED',
  'COD_NOT_READY',
];

const STATUSES = [
  'NDR_OPEN',
  'REATTEMPT_SCHEDULED',
  'ADDRESS_UPDATED',
  'PREPAID_LINK_SENT',
  'RTO_MARKED',
  'OPTED_OUT',
  'ESCALATED',
];

export default function OperationsQueue({
  queue,
  brands,
  filters,
  onFilterChange,
  selectedAwb,
  onSelectAwb,
  onSync,
  syncing,
  canMutate,
  loading,
}) {
  const totalPages = Math.max(1, Math.ceil((queue.total || 0) / filters.limit));
  const currentPage = Math.floor(filters.offset / filters.limit) + 1;

  return (
    <section className="panel" aria-label="NDR Operations Queue">
      <div className="panel-header">
        <div>
          <h2 className="panel-title">NDR Operations Queue</h2>
          <span className="metric-sub">{queue.total} matching shipments</span>
        </div>
        {canMutate && (
          <button id="sync-ndrs-btn" className="btn btn-secondary btn-sm" onClick={onSync} disabled={syncing}>
            {syncing ? 'Syncing…' : 'Sync NDR Feed'}
          </button>
        )}
      </div>

      <div className="filters-bar">
        <input
          id="filter-awb"
          className="input"
          placeholder="Search AWB…"
          value={filters.awb}
          onChange={(e) => onFilterChange({ awb: e.target.value, offset: 0 })}
        />
        <select
          id="filter-reason"
          className="select"
          value={filters.reason_code}
          onChange={(e) => onFilterChange({ reason_code: e.target.value, offset: 0 })}
        >
          <option value="">All reasons</option>
          {REASONS.map((r) => (
            <option key={r} value={r}>{r}</option>
          ))}
        </select>
        <select
          id="filter-status"
          className="select"
          value={filters.status}
          onChange={(e) => onFilterChange({ status: e.target.value, offset: 0 })}
        >
          <option value="">All statuses</option>
          {STATUSES.map((s) => (
            <option key={s} value={s}>{s}</option>
          ))}
        </select>
        <select
          id="filter-language"
          className="select"
          value={filters.language}
          onChange={(e) => onFilterChange({ language: e.target.value, offset: 0 })}
        >
          <option value="">All languages</option>
          <option value="en">English (en)</option>
          <option value="hi">Hindi (hi)</option>
          <option value="hinglish">Hinglish</option>
          <option value="ta">Tamil (ta)</option>
          <option value="unknown">Unknown</option>
        </select>
        <select
          id="filter-brand"
          className="select"
          value={filters.brand}
          onChange={(e) => onFilterChange({ brand: e.target.value, offset: 0 })}
        >
          <option value="">All brands</option>
          {brands.map((b) => (
            <option key={b.id} value={b.brand_name}>{b.brand_name}</option>
          ))}
        </select>
        <div className="filters-dates">
          <label className="metric-sub" htmlFor="filter-date-from">From</label>
          <input
            id="filter-date-from"
            type="date"
            className="input"
            style={{ width: 'auto' }}
            value={filters.date_from}
            onChange={(e) => onFilterChange({ date_from: e.target.value, offset: 0 })}
          />
          <label className="metric-sub" htmlFor="filter-date-to">To</label>
          <input
            id="filter-date-to"
            type="date"
            className="input"
            style={{ width: 'auto' }}
            value={filters.date_to}
            onChange={(e) => onFilterChange({ date_to: e.target.value, offset: 0 })}
          />
          <button
            type="button"
            className="btn btn-secondary btn-sm"
            onClick={() =>
              onFilterChange({
                awb: '',
                reason_code: '',
                status: '',
                language: '',
                brand: '',
                date_from: '',
                date_to: '',
                offset: 0,
              })
            }
          >
            Clear filters
          </button>
        </div>
      </div>

      <div className="table-wrap">
        <table>
          <thead>
            <tr>
              <th>AWB</th>
              <th>Brand</th>
              <th>Reason</th>
              <th>Lang</th>
              <th>Shipment</th>
              <th>Agent / Thread</th>
              <th>TMS Action</th>
            </tr>
          </thead>
          <tbody>
            {loading && (
              <tr>
                <td colSpan={7} style={{ textAlign: 'center', color: 'var(--ink-muted)' }}>
                  Loading queue…
                </td>
              </tr>
            )}
            {!loading && queue.items.length === 0 && (
              <tr>
                <td colSpan={7} style={{ textAlign: 'center', color: 'var(--ink-muted)' }}>
                  No NDR shipments match the current filters.
                </td>
              </tr>
            )}
            {!loading &&
              queue.items.map((item) => (
                <tr
                  key={item.shipment_id}
                  className={selectedAwb === item.awb ? 'selected' : ''}
                  onClick={() => onSelectAwb(item.awb)}
                >
                  <td>
                    <div className="mono" style={{ fontWeight: 500 }}>{item.awb}</div>
                    <div className="metric-sub">{item.address_city} · {item.address_pincode}</div>
                  </td>
                  <td>{item.brand_name}</td>
                  <td><span className="badge badge-neutral">{item.reason_code || '—'}</span></td>
                  <td className="mono">{item.language || '—'}</td>
                  <td><span className={statusBadgeClass(item.current_status)}>{item.current_status}</span></td>
                  <td>
                    {item.agent_state ? (
                      <span className={statusBadgeClass(item.agent_state)}>
                        {item.agent_state}
                      </span>
                    ) : (
                      <span className="metric-sub">Not contacted</span>
                    )}
                    {item.taken_over_by && (
                      <div className="metric-sub">Owner: {item.taken_over_by}</div>
                    )}
                  </td>
                  <td>
                    {item.latest_action_state ? (
                      <span className={statusBadgeClass(item.latest_action_state)}>
                        {item.latest_action_type}: {item.latest_action_state}
                      </span>
                    ) : (
                      <span className="metric-sub">—</span>
                    )}
                  </td>
                </tr>
              ))}
          </tbody>
        </table>
      </div>

      <div className="pagination-bar">
        <span>Page {currentPage} of {totalPages}</span>
        <div style={{ display: 'flex', gap: 8 }}>
          <button
            className="btn btn-secondary btn-sm"
            disabled={filters.offset <= 0}
            onClick={() => onFilterChange({ offset: Math.max(0, filters.offset - filters.limit) })}
          >
            Previous
          </button>
          <button
            className="btn btn-secondary btn-sm"
            disabled={filters.offset + filters.limit >= queue.total}
            onClick={() => onFilterChange({ offset: filters.offset + filters.limit })}
          >
            Next
          </button>
        </div>
      </div>
    </section>
  );
}
