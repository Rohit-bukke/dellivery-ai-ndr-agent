import { useState } from 'react';
import { statusBadgeClass } from './OperationsQueue.jsx';

export default function DetailPanel({
  detail,
  user,
  onStartConversation,
  onTakeover,
  onRelease,
  onHumanReply,
  onSendReminder,
  onReconcile,
  onRevealPii,
  onOpenChat,
  onReplyFocusChange,
  busy,
}) {
  const [replyText, setReplyText] = useState('');

  if (!detail) {
    return (
      <aside className="panel" aria-label="Shipment detail">
        <div className="detail-empty">
          Select an AWB row from the queue to inspect the conversation, event timeline, and TMS write-back status.
        </div>
      </aside>
    );
  }

  const { shipment, brand_name, ndr_events, conversation, messages, tms_actions, timeline } = detail;
  const latestNdr = ndr_events[0];
  const canMutate = user.role === 'OPERATOR' || user.role === 'ADMIN';
  const isAdmin = user.role === 'ADMIN';
  const isTakenOver = conversation?.agent_state === 'HUMAN_TAKEOVER';

  async function submitHumanReply(e) {
    e.preventDefault();
    if (!replyText.trim() || !conversation) return;
    await onHumanReply(conversation.id, replyText.trim());
    setReplyText('');
  }

  return (
    <aside className="panel" aria-label={`Detail for ${shipment.awb}`}>
      <div className="panel-header">
        <div>
          <h2 className="panel-title mono">{shipment.awb}</h2>
          <span className="metric-sub">{brand_name} · ₹{Number(shipment.cod_amount).toFixed(0)} {shipment.payment_mode}</span>
        </div>
        <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap', alignItems: 'center' }}>
          {onOpenChat && (
            <button
              className="btn btn-secondary btn-sm"
              onClick={() => onOpenChat(shipment.awb)}
              title="Open WhatsApp-style customer chat for this order"
            >
              Customer Chat
            </button>
          )}
          <span className={statusBadgeClass(shipment.current_status)}>{shipment.current_status}</span>
          {shipment.opted_out && <span className="badge badge-danger">OPTED OUT</span>}
        </div>
      </div>

      <div className="detail-body">
        {/* Shipment & PII-controlled metadata */}
        <section>
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 8 }}>
            <span className="section-heading" style={{ marginBottom: 0 }}>Shipment & NDR Details</span>
            {isAdmin && !detail.pii_revealed && (
              <button className="btn btn-secondary btn-sm" onClick={() => onRevealPii(shipment.awb)} disabled={busy}>
                Reveal PII (Audited)
              </button>
            )}
          </div>
          <div className="kv-grid">
            <div>
              <div className="kv-label">NDR Reason</div>
              <div className="kv-value">{latestNdr?.reason_code || '—'}</div>
            </div>
            <div>
              <div className="kv-label">City / Pincode</div>
              <div className="kv-value">{shipment.address_city} · <span className="mono">{shipment.address_pincode}</span></div>
            </div>
            <div>
              <div className="kv-label">Language</div>
              <div className="kv-value mono">{conversation?.detected_language || shipment.preferred_language || 'unknown'}</div>
            </div>
            <div>
              <div className="kv-label">Agent State</div>
              <div className="kv-value">{conversation?.agent_state || 'NOT_STARTED'}</div>
            </div>
            <div>
              <div className="kv-label">Customer Contact</div>
              <div className="kv-value mono">
                {detail.pii_revealed && detail.customer_pii
                  ? `${detail.customer_pii.customer_name} · ${detail.customer_pii.customer_phone}`
                  : `Masked (hash ${shipment.customer_phone_hash.slice(0, 10)}…)`}
              </div>
            </div>
            <div>
              <div className="kv-label">Street Address</div>
              <div className="kv-value">
                {detail.pii_revealed && detail.customer_pii
                  ? `${detail.customer_pii.address_line1}${detail.customer_pii.address_landmark ? `, ${detail.customer_pii.address_landmark}` : ''}`
                  : '[REDACTED — ADMIN reveal required]'}
              </div>
            </div>
          </div>
        </section>

        {/* Escalation / Validation alerts */}
        {conversation?.escalation_reason && (
          <div className="alert alert-warn">
            <strong>Escalation reason:</strong> <span className="mono">{conversation.escalation_reason}</span>
          </div>
        )}
        {conversation?.validation_errors_json?.length > 0 && (
          <div className="alert alert-error">
            <strong>Validation issues:</strong> {conversation.validation_errors_json.join(', ')}
          </div>
        )}

        {/* Takeover Controls */}
        <section>
          <div className="section-heading">Conversation & Human Takeover</div>
          {!conversation && canMutate && latestNdr && !shipment.opted_out && (
            <button
              id="start-conv-btn"
              className="btn btn-primary btn-sm"
              style={{ marginBottom: 10 }}
              onClick={() => onStartConversation(latestNdr.ndr_id)}
              disabled={busy}
            >
              Start AI Conversation
            </button>
          )}

          {conversation && (
            <>
              <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', marginBottom: 10, alignItems: 'center' }}>
                {canMutate && !isTakenOver && (
                  <button
                    id="takeover-btn"
                    className="btn btn-warn btn-sm"
                    onClick={() => onTakeover(conversation.id)}
                    disabled={busy}
                  >
                    Take Over Conversation
                  </button>
                )}
                {canMutate && isTakenOver && (
                  <button
                    id="release-btn"
                    className="btn btn-secondary btn-sm"
                    onClick={() => onRelease(conversation.id)}
                    disabled={busy}
                  >
                    Release Back to AI
                  </button>
                )}
                {canMutate && !isTakenOver && !shipment.opted_out && (
                  <button
                    className="btn btn-secondary btn-sm"
                    onClick={() => onSendReminder(conversation.id)}
                    disabled={busy}
                  >
                    Send Reminder ({conversation.reminder_count}/1)
                  </button>
                )}
                {isTakenOver && (
                  <span className="badge badge-warn">
                    AI Paused · Owned by {conversation.taken_over_by}
                  </span>
                )}
              </div>

              <div className="thread" aria-label="Conversation messages">
                {messages.length === 0 && (
                  <p className="metric-sub" style={{ textAlign: 'center' }}>No messages yet.</p>
                )}
                {messages.map((m) => {
                  const cls =
                    m.sender_type === 'CUSTOMER'
                      ? 'customer'
                      : m.sender_type === 'HUMAN_AGENT'
                      ? 'human'
                      : m.sender_type === 'SYSTEM'
                      ? 'system'
                      : 'ai';
                  return (
                    <div key={m.id} className={`bubble ${cls}`}>
                      <div className="bubble-meta">
                        {m.sender_type} {m.detected_language ? `· ${m.detected_language}` : ''}
                      </div>
                      <div>{m.content_redacted}</div>
                    </div>
                  );
                })}
              </div>

              {canMutate && isTakenOver && !shipment.opted_out && (
                <form onSubmit={submitHumanReply} style={{ marginTop: 10, display: 'flex', flexDirection: 'column', gap: 8 }}>
                  <textarea
                    id="human-reply-input"
                    className="textarea"
                    placeholder="Reply directly as human operator…"
                    value={replyText}
                    onChange={(e) => setReplyText(e.target.value)}
                    onFocus={() => onReplyFocusChange?.(true)}
                    onBlur={() => onReplyFocusChange?.(false)}
                  />
                  <button id="human-reply-send" className="btn btn-primary btn-sm" type="submit" disabled={busy || !replyText.trim()}>
                    Send Human Reply
                  </button>
                </form>
              )}
            </>
          )}
        </section>

        {/* TMS Write-Back Actions */}
        <section>
          <div className="section-heading">TMS Write-Back Actions</div>
          {tms_actions.length === 0 ? (
            <p className="metric-sub">No TMS mutations recorded for this shipment yet.</p>
          ) : (
            <div className="action-list">
              {tms_actions.map((act) => (
                <div key={act.id} className="action-row">
                  <div className="action-row-top">
                    <strong>{act.action_type}</strong>
                    <span className={statusBadgeClass(act.state)}>{act.state}</span>
                  </div>
                  <div className="metric-sub mono">Key: {act.idempotency_key}</div>
                  <div className="metric-sub">
                    Attempts: {act.attempt_count} · HTTP: {act.last_http_status ?? '—'}
                    {act.error_code ? ` · Error: ${act.error_code}` : ''}
                  </div>
                  {canMutate && act.state === 'UNKNOWN' && (
                    <button
                      className="btn btn-warn btn-sm"
                      style={{ alignSelf: 'flex-start', marginTop: 4 }}
                      onClick={() => onReconcile(act.id)}
                      disabled={busy}
                    >
                      Reconcile Ambiguous Action
                    </button>
                  )}
                </div>
              ))}
            </div>
          )}
        </section>

        {/* Chronological Event Timeline */}
        <section>
          <div className="section-heading">Chronological Event Timeline ({timeline.length})</div>
          <div className="timeline">
            {timeline.map((evt) => (
              <div key={evt.id} className="timeline-item">
                <span className="timeline-dot" aria-hidden="true" />
                <div>
                  <div>
                    <strong className="mono">{evt.event_type}</strong>{' '}
                    <span className="badge badge-neutral">{evt.actor}</span>
                  </div>
                  <div style={{ color: 'var(--ink-secondary)' }}>{evt.summary}</div>
                  <div className="metric-sub">{new Date(evt.occurred_at).toLocaleString()}</div>
                </div>
              </div>
            ))}
          </div>
        </section>
      </div>
    </aside>
  );
}
