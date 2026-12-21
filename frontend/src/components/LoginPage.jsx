import { useState } from 'react';
import { api } from '../api.js';

export default function LoginPage({ onAuthenticated }) {
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(false);

  async function handleSubmit(e) {
    e.preventDefault();
    setError('');
    setLoading(true);
    try {
      const res = await api.login(email.trim(), password);
      onAuthenticated(res.access_token, res.user);
    } catch (err) {
      setError(err.message || 'Sign in failed.');
    } finally {
      setLoading(false);
    }
  }

  return (
    <main className="auth-shell">
      <form className="auth-card" onSubmit={handleSubmit} aria-label="Operations console sign in">
        <div className="brand-mark">
          <div className="brand-dot" aria-hidden="true">D</div>
          <div>
            <h1 className="auth-title">Dellivery NDR Ops</h1>
            <p className="auth-subtitle">Gurugram Last-Mile Resolution Console</p>
          </div>
        </div>

        {error && (
          <div className="alert alert-error" role="alert">
            {error}
          </div>
        )}

        <div className="field">
          <label htmlFor="login-email">Work email</label>
          <input
            id="login-email"
            className="input"
            type="email"
            autoComplete="username"
            required
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            placeholder="operator@dellivery.example"
          />
        </div>

        <div className="field">
          <label htmlFor="login-password">Password</label>
          <input
            id="login-password"
            className="input"
            type="password"
            autoComplete="current-password"
            required
            value={password}
            onChange={(e) => setPassword(e.target.value)}
          />
        </div>

        <button id="login-submit" className="btn btn-primary" type="submit" disabled={loading}>
          {loading ? 'Signing in…' : 'Sign in'}
        </button>

        <p className="auth-subtitle">
          Role-based access enforced (VIEWER, OPERATOR, ADMIN). Contact details stay masked unless an
          ADMIN explicitly reveals them.
        </p>
      </form>
    </main>
  );
}
