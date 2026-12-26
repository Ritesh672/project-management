import type { ReactNode } from "react";
import { Link } from "react-router-dom";

/** Title row of every page: optional way back, the title, a short line of context, one main action. */
export function PageHeader({
  title,
  back,
  children,
  actions,
}: {
  title: string;
  back?: { to: string; label: string };
  children?: ReactNode;
  actions?: ReactNode;
}) {
  return (
    <header className="page-header">
      <div className="page-header-text">
        {back && (
          <nav className="breadcrumb" aria-label="Breadcrumb">
            <Link to={back.to}>{back.label}</Link>
          </nav>
        )}
        <h1>{title}</h1>
        {children && <div className="page-header-meta">{children}</div>}
      </div>
      {actions && <div className="head-actions">{actions}</div>}
    </header>
  );
}
