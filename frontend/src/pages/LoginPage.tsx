import { useState, type FormEvent } from "react";
import { Navigate, useLocation } from "react-router-dom";

import { useLogin, useMe } from "../api/auth";
import { ErrorBanner } from "../components/Feedback";

export function LoginPage() {
  const me = useMe();
  const login = useLogin();
  const location = useLocation();
  const from = (location.state as { from?: string } | null)?.from ?? "/";
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");

  // One redirect for both cases: already signed in, or just signed in (login stores the user).
  if (me.data) return <Navigate to={from} replace />;

  const submit = (event: FormEvent) => {
    event.preventDefault();
    login.mutate({ email, password });
  };

  return (
    <div className="auth-page">
      <form className="card auth-card" onSubmit={submit}>
        <div className="auth-brand">
          <span className="brand-mark" aria-hidden="true" />
          <span className="brand-name">TaskFlow</span>
        </div>
        <h1>Sign in</h1>
        <p className="hint">See your projects and tasks.</p>
        <ErrorBanner error={login.error} />
        <label>
          Email
          <input type="email" autoComplete="email" value={email} onChange={(e) => setEmail(e.target.value)} required />
        </label>
        <label>
          Password
          <input
            type="password"
            autoComplete="current-password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            required
          />
        </label>
        <button className="button primary" disabled={login.isPending}>
          {login.isPending ? "Signing in…" : "Sign in"}
        </button>
        <p className="hint">New here or forgot your password? Ask an admin for a link.</p>
      </form>
    </div>
  );
}
