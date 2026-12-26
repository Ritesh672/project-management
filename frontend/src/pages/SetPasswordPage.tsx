import { useState, type FormEvent } from "react";
import { Link, useLocation, useNavigate } from "react-router-dom";

import { useSetPassword } from "../api/auth";
import { ApiError } from "../api/client";
import { ErrorBanner } from "../components/Feedback";

const MIN_LENGTH = 10;

/** Reached from an invite or reset link; setting the password also signs the person in. */
export function SetPasswordPage() {
  // The token is after "#", which browsers never send to the server, so it stays out of logs.
  const token = new URLSearchParams(useLocation().hash.slice(1)).get("token") ?? "";
  const setPassword = useSetPassword();
  const navigate = useNavigate();
  const [password, setValue] = useState("");
  const [repeat, setRepeat] = useState("");

  const mismatch = repeat.length > 0 && password !== repeat;

  const submit = (event: FormEvent) => {
    event.preventDefault();
    if (password !== repeat) return;
    setPassword.mutate({ token, password }, { onSuccess: () => navigate("/", { replace: true }) });
  };

  if (!token) {
    return (
      <div className="auth-page">
        <div className="card auth-card">
          <div className="auth-brand">
            <span className="brand-mark" aria-hidden="true" />
            <span className="brand-name">TaskFlow</span>
          </div>
          <h1>Link incomplete</h1>
          <p>This link is missing its token. Open the full link, or ask an admin for a new one.</p>
          <Link to="/login">Go to sign in</Link>
        </div>
      </div>
    );
  }

  return (
    <div className="auth-page">
      <form className="card auth-card" onSubmit={submit}>
        <div className="auth-brand">
          <span className="brand-mark" aria-hidden="true" />
          <span className="brand-name">TaskFlow</span>
        </div>
        <h1>Set your password</h1>
        <p className="hint">At least {MIN_LENGTH} characters. You'll be signed in straight away.</p>
        <ErrorBanner error={setPassword.error} />
        <label>
          New password
          <input
            type="password"
            autoComplete="new-password"
            minLength={MIN_LENGTH}
            value={password}
            onChange={(e) => setValue(e.target.value)}
            required
          />
        </label>
        <label>
          Repeat it
          <input
            type="password"
            autoComplete="new-password"
            value={repeat}
            onChange={(e) => setRepeat(e.target.value)}
            aria-invalid={mismatch}
            required
          />
          {mismatch && <span className="field-error">The passwords don't match.</span>}
        </label>
        <button className="button primary" disabled={setPassword.isPending || mismatch}>
          Set password and sign in
        </button>
        {setPassword.error instanceof ApiError && setPassword.error.code === "invalid_token" && (
          <p className="hint">
            Already set your password? <Link to="/login">Go to sign in</Link>
          </p>
        )}
      </form>
    </div>
  );
}
