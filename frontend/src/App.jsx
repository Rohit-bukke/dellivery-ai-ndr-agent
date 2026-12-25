import { useCallback, useEffect, useState } from 'react';
import { api, getToken, setToken } from './api.js';
import CustomerChat from './components/CustomerChat.jsx';
import DetailPanel from './components/DetailPanel.jsx';
import EvalHarnessPanel from './components/EvalHarnessPanel.jsx';
import LoginPage from './components/LoginPage.jsx';
import MetricsStrip from './components/MetricsStrip.jsx';
import OperationsQueue from './components/OperationsQueue.jsx';

const INITIAL_FILTERS = {
  awb: '',
  reason_code: '',
  status: '',
  language: '',
  brand: '',
  date_from: '',
  date_to: '',
  limit: 25,
  offset: 0,
};

function readInitialView() {
  const params = new URLSearchParams(window.location.search);
  const view = params.get('view');
  const awb = params.get('awb') || '';
  if (view === 'chat' || window.location.pathname === '/chat') {
    return { mode: 'chat', awb };
  }
  return { mode: 'console', awb: '' };
}

export default function App() {
  const initialView = readInitialView();
  const [viewMode, setViewMode] = useState(initialView.mode);
  const [chatAwb, setChatAwb] = useState(initialView.awb);
  const [autoRefresh, setAutoRefresh] = useState(true);
  const [replyFocused, setReplyFocused] = useState(false);

  const [user, setUser] = useState(null);
  const [authChecked, setAuthChecked] = useState(false);
  const [metrics, setMetrics] = useState(null);
  const [brands, setBrands] = useState([]);
  const [queue, setQueue] = useState({ items: [], total: 0 });
  const [filters, setFilters] = useState(INITIAL_FILTERS);
  const [selectedAwb, setSelectedAwb] = useState(null);
  const [detail, setDetail] = useState(null);
  const [loadingQueue, setLoadingQueue] = useState(false);
  const [busy, setBusy] = useState(false);
  const [syncing, setSyncing] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');

  useEffect(() => {
    const existing = getToken();
    if (!existing) {
      setAuthChecked(true);
      return;
    }
    api
      .me()
      .then((profile) => setUser(profile))
      .catch(() => setToken(null))
      .finally(() => setAuthChecked(true));
  }, []);

  const loadDashboard = useCallback(async (quiet = false) => {
    if (!user) return;
    if (!quiet) {
      setLoadingQueue(true);
      setError('');
    }
    try {
      const [m, b, q] = await Promise.all([api.metrics(), api.brands(), api.queue(filters)]);
      setMetrics(m);
      setBrands(b);
      setQueue(q);
    } catch (err) {
      if (err.status === 401) {
        setToken(null);
        setUser(null);
      } else if (!quiet) {
        setError(err.message);
      }
    } finally {
      if (!quiet) setLoadingQueue(false);
    }
  }, [user, filters]);

  useEffect(() => {
    if (viewMode === 'console') {
      loadDashboard(false);
    }
  }, [loadDashboard, viewMode]);

  const loadDetail = useCallback(async (awb, revealPii = false, quiet = false) => {
    if (!awb) return;
    if (!quiet) setError('');
    try {
      const data = await api.shipmentDetail(awb, revealPii);
      setDetail(data);
    } catch (err) {
      if (!quiet) setError(err.message);
    }
  }, []);

  // Auto-refresh queue + open conversation every 10s (paused while typing or tab hidden).
  useEffect(() => {
    if (!user || viewMode !== 'console' || !autoRefresh || replyFocused || busy || syncing) {
      return undefined;
    }
    const id = setInterval(() => {
      if (document.visibilityState !== 'visible') return;
      loadDashboard(true);
      if (selectedAwb && !detail?.pii_revealed) {
        loadDetail(selectedAwb, false, true);
      }
    }, 10000);
    return () => clearInterval(id);
  }, [user, viewMode, autoRefresh, replyFocused, busy, syncing, selectedAwb, detail?.pii_revealed, loadDashboard, loadDetail]);

  function openCustomerChat(awb = '') {
    setChatAwb(awb);
    setViewMode('chat');
    const url = awb ? `/?view=chat&awb=${encodeURIComponent(awb)}` : '/?view=chat';
    window.history.pushState({}, '', url);
  }

  function backToConsole() {
    setViewMode('console');
    window.history.pushState({}, '', '/');
  }

  function handleSelectAwb(awb) {
    setSelectedAwb(awb);
    setNotice('');
    loadDetail(awb, false);
  }

  function handleFilterChange(patch) {
    setFilters((prev) => ({ ...prev, ...patch }));
  }

  function handleAuthenticated(token, profile) {
    setToken(token);
    setUser(profile);
    setError('');
  }

  function handleLogout() {
    setToken(null);
    setUser(null);
    setDetail(null);
    setSelectedAwb(null);
  }

  async function runAction(fn, successMsg) {
    setBusy(true);
    setError('');
    setNotice('');
    try {
      await fn();
      setNotice(successMsg);
      await loadDashboard();
      if (selectedAwb) await loadDetail(selectedAwb, false);
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  }

  async function handleSync() {
    setSyncing(true);
    setError('');
    setNotice('');
    try {
      const res = await api.syncNdrs(1);
      setNotice(
        `Synced ${res.events_created} new NDR events (${res.events_skipped_duplicate} duplicates skipped).`
      );
      await loadDashboard();
    } catch (err) {
      setError(err.message);
    } finally {
      setSyncing(false);
    }
  }

  if (viewMode === 'chat') {
    return <CustomerChat initialAwb={chatAwb} onBackToConsole={backToConsole} />;
  }

  if (!authChecked) {
    return (
      <main className="auth-shell">
        <p className="auth-subtitle">Loading session…</p>
      </main>
    );
  }

  if (!user) {
    return (
      <div className="login-with-chat">
        <LoginPage onAuthenticated={handleAuthenticated} />
        <div style={{ textAlign: 'center', marginTop: 12 }}>
          <button className="btn btn-secondary btn-sm" onClick={() => openCustomerChat('')}>
            Open Customer WhatsApp-Style Chat
          </button>
        </div>
      </div>
    );
  }

  const canMutate = user.role === 'OPERATOR' || user.role === 'ADMIN';
  const tmsModeLabel = (metrics?.tms_mode || 'mock').toUpperCase();

  return (
    <div className="app-shell">
      <header className="topbar">
        <div className="topbar-left">
          <div className="brand-dot" aria-hidden="true">D</div>
          <div>
            <h1>Dellivery NDR Operations Console</h1>
            <p className="metric-sub">Live queue, multilingual conversations, verified TMS write-back</p>
          </div>
        </div>
        <div className="topbar-meta">
          <span className={tmsModeLabel === 'LIVE' ? 'badge badge-success' : 'badge badge-warn'}>
            {tmsModeLabel} TMS
          </span>
          <button
            className="btn btn-secondary btn-sm"
            onClick={() => openCustomerChat(selectedAwb || '')}
          >
            Customer Chat
          </button>
          <button
            className="btn btn-secondary btn-sm"
            onClick={() => setViewMode((m) => (m === 'eval' ? 'console' : 'eval'))}
          >
            {viewMode === 'eval' ? 'Back to Queue' : 'AI Eval Harness'}
          </button>
          <button
            className="btn btn-secondary btn-sm"
            onClick={() => setAutoRefresh((v) => !v)}
            title="Toggle 10-second auto-refresh"
          >
            {autoRefresh ? 'Auto: ON (10s)' : 'Auto: OFF'}
          </button>
          <span className="badge badge-info">{user.role}</span>
          <span className="metric-sub">{user.email}</span>
          <button className="btn btn-secondary btn-sm" onClick={() => loadDashboard(false)} disabled={loadingQueue}>
            Refresh
          </button>
          <button className="btn btn-secondary btn-sm" onClick={handleLogout}>
            Sign out
          </button>
        </div>
      </header>

      <main className="main-container">
        {error && <div className="alert alert-error" role="alert">{error}</div>}
        {notice && <div className="alert alert-info" role="status">{notice}</div>}

        {viewMode === 'eval' ? (
          <EvalHarnessPanel canRun={canMutate} />
        ) : (
        <>
        <MetricsStrip metrics={metrics} />

        <div className="workspace-grid">
          <OperationsQueue
            queue={queue}
            brands={brands}
            filters={filters}
            onFilterChange={handleFilterChange}
            selectedAwb={selectedAwb}
            onSelectAwb={handleSelectAwb}
            onSync={handleSync}
            syncing={syncing}
            canMutate={canMutate}
            loading={loadingQueue}
          />
          <DetailPanel
            detail={detail}
            user={user}
            busy={busy}
            onStartConversation={(ndrId) =>
              runAction(() => api.startConversation(ndrId), 'Conversation started.')
            }
            onTakeover={(convId) =>
              runAction(() => api.takeover(convId), 'Conversation taken over; AI replies paused.')
            }
            onRelease={(convId) =>
              runAction(() => api.release(convId), 'Conversation released back to AI agent.')
            }
            onHumanReply={(convId, text) =>
              runAction(() => api.humanReply(convId, text), 'Human operator reply sent.')
            }
            onSendReminder={(convId) =>
              runAction(() => api.sendReminder(convId), 'Reminder check completed.')
            }
            onReconcile={(actionId) =>
              runAction(() => api.reconcileAction(actionId), 'Reconciliation completed.')
            }
            onRevealPii={(awb) => loadDetail(awb, true)}
            onOpenChat={openCustomerChat}
            onReplyFocusChange={setReplyFocused}
          />
        </div>
        </>
        )}
      </main>
    </div>
  );
}
