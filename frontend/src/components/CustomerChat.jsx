import { useCallback, useEffect, useRef, useState } from 'react';
import { api } from '../api.js';

export default function CustomerChat({ initialAwb, onBackToConsole }) {
  const [awbs, setAwbs] = useState([]);
  const [selectedAwb, setSelectedAwb] = useState(initialAwb || '');
  const [session, setSession] = useState(null);
  const [draft, setDraft] = useState('');
  const [sending, setSending] = useState(false);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const bottomRef = useRef(null);

  useEffect(() => {
    api
      .chatList()
      .then((list) => {
        setAwbs(list);
        if (!selectedAwb && list.length > 0) {
          setSelectedAwb(list[0].awb);
        }
      })
      .catch((err) => setError(err.message));
  }, [selectedAwb]);

  const loadSession = useCallback(async (awb, quiet = false) => {
    if (!awb) return;
    if (!quiet) setLoading(true);
    try {
      const data = await api.chatSession(awb);
      setSession(data);
      setError('');
    } catch (err) {
      if (!quiet) setError(err.message);
    } finally {
      if (!quiet) setLoading(false);
    }
  }, []);

  useEffect(() => {
    if (selectedAwb) {
      loadSession(selectedAwb, false);
    }
  }, [selectedAwb, loadSession]);

  // Auto-refresh every 5s so operator replies from the console appear live.
  useEffect(() => {
    if (!selectedAwb) return undefined;
    const timer = setInterval(() => {
      if (document.visibilityState === 'visible') {
        loadSession(selectedAwb, true);
      }
    }, 5000);
    return () => clearInterval(timer);
  }, [selectedAwb, loadSession]);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [session?.messages?.length]);

  async function handleSend(e) {
    e.preventDefault();
    const text = draft.trim();
    if (!text || !selectedAwb || sending) return;
    setSending(true);
    setError('');
    try {
      const data = await api.chatSend(selectedAwb, text);
      setSession(data);
      setDraft('');
    } catch (err) {
      setError(err.message);
    } finally {
      setSending(false);
    }
  }

  function formatTime(iso) {
    try {
      return new Date(iso).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
    } catch {
      return '';
    }
  }

  const blocked = session?.opted_out || (session && session.turn_count >= session.max_turns);

  return (
    <div className="wa-page">
      <div className="wa-shell">
        <header className="wa-header">
          <div className="wa-header-left">
            <div className="wa-avatar" aria-hidden="true">D</div>
            <div>
              <div className="wa-title">
                Dellivery Support{' '}
                {session?.tms_mode && (
                  <span className="wa-mode-pill">{session.tms_mode.toUpperCase()} TMS</span>
                )}
              </div>
              <div className="wa-subtitle">
                {session
                  ? `${session.awb} · ${session.brand_name} · ₹${session.cod_amount} ${session.payment_mode}`
                  : 'Customer WhatsApp-style NDR chat'}
                {session?.human_takeover ? ' · Support specialist joined' : ''}
              </div>
            </div>
          </div>
          <div className="wa-header-actions">
            {awbs.length > 0 && (
              <select
                className="wa-select"
                aria-label="Select order AWB"
                value={selectedAwb}
                onChange={(e) => setSelectedAwb(e.target.value)}
              >
                {awbs.map((item) => (
                  <option key={item.awb} value={item.awb}>
                    {item.awb} ({item.city})
                  </option>
                ))}
              </select>
            )}
            <button className="wa-back-btn" onClick={onBackToConsole}>
              Ops Console
            </button>
          </div>
        </header>

        {error && (
          <div className="wa-banner wa-banner-error" role="alert">
            {error}
          </div>
        )}
        {session?.opted_out && (
          <div className="wa-banner wa-banner-muted">
            You have opted out of automated messages for this shipment.
          </div>
        )}
        {session?.human_takeover && (
          <div className="wa-banner wa-banner-warn">
            Automated replies are paused — a support specialist is chatting with you directly.
          </div>
        )}
        {session?.resolved_outcome && !session?.opted_out && (
          <div className="wa-banner wa-banner-ok">
            Status: {session.resolved_outcome.replaceAll('_', ' ')} · Reply anytime if you have a follow-up question.
          </div>
        )}

        <main className="wa-messages" aria-live="polite">
          {loading && !session && <div className="wa-system-chip">Loading conversation…</div>}
          {session && (
            <div className="wa-system-chip">
              Order {session.awb} · {session.reason_code.replaceAll('_', ' ')} · Masked customer session
            </div>
          )}
          {session?.messages?.map((m) => {
            const isCustomer = m.direction === 'INBOUND';
            const isHuman = m.sender_type === 'HUMAN_AGENT';
            const isSystem = m.sender_type === 'SYSTEM';
            if (isSystem) {
              return (
                <div key={m.id} className="wa-system-chip">
                  {m.content}
                </div>
              );
            }
            return (
              <div
                key={m.id}
                className={`wa-bubble-row ${isCustomer ? 'outgoing' : 'incoming'}`}
              >
                <div className={`wa-bubble ${isCustomer ? 'out' : isHuman ? 'human' : 'in'}`}>
                  {!isCustomer && (
                    <div className="wa-sender">
                      {isHuman ? 'Support Specialist' : 'Dellivery Assistant'}
                      {m.language ? ` · ${m.language}` : ''}
                    </div>
                  )}
                  <div className="wa-text">{m.content}</div>
                  <div className="wa-meta">
                    {formatTime(m.sent_at)}
                    {isCustomer && <span className="wa-ticks"> ✓✓</span>}
                  </div>
                </div>
              </div>
            );
          })}
          <div ref={bottomRef} />
        </main>

        <form className="wa-composer" onSubmit={handleSend}>
          <input
            className="wa-input"
            type="text"
            placeholder={
              blocked
                ? 'Chat closed for automated replies'
                : 'Type in English, Hindi, Hinglish, or Tamil… (e.g. "tomorrow evening" or "STOP")'
            }
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
            disabled={sending || !selectedAwb || Boolean(blocked)}
          />
          <button
            className="wa-send-btn"
            type="submit"
            disabled={sending || !draft.trim() || !selectedAwb || Boolean(blocked)}
          >
            {sending ? 'Sending…' : 'Send'}
          </button>
        </form>
        {session && (
          <footer className="wa-footer">
            Messages used: {session.turn_count}/{session.max_turns} · PII is redacted before AI processing · Auto-refresh every 5s
          </footer>
        )}
      </div>
    </div>
  );
}
