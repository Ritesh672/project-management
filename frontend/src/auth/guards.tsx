import type { ReactNode } from "react";
import { Navigate, useLocation } from "react-router-dom";

import { useMe } from "../api/auth";
import { Loading } from "../components/Feedback";

/**
 * Renders children for signed-in users and sends signed-out people to the login page. If the
 * API can't be reached it says so and offers a retry: the session may still be fine, so the
 * login page would be the wrong answer.
 */
export function RequireAuth({ children }: { children: ReactNode }) {
  const me = useMe();
  const location = useLocation();
  if (me.isPending) return <Loading />;
  if (me.isError && me.data === undefined) {
    return (
      <div className="auth-page">
        <div className="card auth-card" role="alert">
          <h1>Can't reach TaskFlow</h1>
          <p>The server didn't answer. Check your connection, or try again in a moment.</p>
          <button className="button primary" onClick={() => me.refetch()} disabled={me.isFetching}>
            {me.isFetching ? "Trying…" : "Try again"}
          </button>
        </div>
      </div>
    );
  }
  if (!me.data) return <Navigate to="/login" replace state={{ from: location.pathname }} />;
  return <>{children}</>;
}

/** Admin-only screens. The API enforces this too; the guard just avoids a dead end. */
export function RequireAdmin({ children }: { children: ReactNode }) {
  const me = useMe();
  if (me.isPending) return <Loading />;
  if (me.data?.role !== "admin") return <Navigate to="/" replace />;
  return <>{children}</>;
}

/** Where "/" goes: the admin's Home dashboard, or an employee's own work. */
export function HomeRedirect() {
  const me = useMe();
  return <Navigate to={me.data?.role === "admin" ? "/home" : "/my-work"} replace />;
}
