import { AlertCircle, FolderKanban, LayoutDashboard, ListChecks, ListTodo, LogOut, Menu, Users, X } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { NavLink, Outlet, useLocation, useNavigate } from "react-router-dom";

import { useLogout, useMe } from "../api/auth";
import { useProjects } from "../api/projects";
import { PHONE, useMediaQuery } from "../hooks/useMediaQuery";
import { NotificationBell } from "./NotificationBell";
import { Avatar } from "./ui/Avatar";

const SIDEBAR_PROJECTS = 8;

/** App shell: the bell, sidebar navigation by role, the person's projects, who is signed in. */
export function Layout() {
  const { data: me } = useMe();
  const isAdmin = me?.role === "admin";
  const logout = useLogout();
  const navigate = useNavigate();
  const location = useLocation();
  const projects = useProjects("", 0).data?.items ?? [];
  const [navOpen, setNavOpen] = useState(false);
  const isPhone = useMediaQuery(PHONE); // one bell: in the phone's top bar, else at the top of the sidebar
  const toggle = useRef<HTMLButtonElement>(null);
  const sidebar = useRef<HTMLElement>(null);
  const main = useRef<HTMLElement>(null);

  useEffect(() => setNavOpen(false), [location.pathname]); // the drawer closes on navigation

  // Turning a phone sideways (or widening the window) leaves the drawer layout: close it, or the
  // page would stay inert with no menu button to reopen and close it.
  useEffect(() => {
    const phone = window.matchMedia("(max-width: 720px)");
    const onChange = () => !phone.matches && setNavOpen(false);
    phone.addEventListener("change", onChange);
    return () => phone.removeEventListener("change", onChange);
  }, []);

  /** Close the drawer and put focus somewhere visible: the page after a link, else the menu button. */
  const closeDrawer = (focus: "content" | "toggle") => {
    setNavOpen(false);
    requestAnimationFrame(() => (focus === "content" ? main.current : toggle.current)?.focus());
  };

  // Phone drawer: focus moves into it, the page behind is inert, Escape closes it.
  useEffect(() => {
    if (main.current) main.current.inert = navOpen;
    if (!navOpen) return;
    sidebar.current?.querySelector<HTMLElement>("a")?.focus();
    const onKey = (event: KeyboardEvent) => {
      if (event.key !== "Escape") return;
      closeDrawer("toggle");
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [navOpen]);

  const signOut = () => logout.mutate(undefined, { onSettled: () => navigate("/login") });

  return (
    <div className="shell" data-nav-open={navOpen || undefined}>
      <a className="skip-link" href="#content">
        Skip to content
      </a>
      <header className="mobile-bar">
        <button
          ref={toggle}
          className="icon-button"
          onClick={() => setNavOpen(!navOpen)}
          aria-label={navOpen ? "Close navigation" : "Open navigation"}
          aria-expanded={navOpen}
          aria-controls="sidebar"
        >
          {navOpen ? <X size={20} /> : <Menu size={20} />}
        </button>
        <span className="brand-name">TaskFlow</span>
        {isPhone && <NotificationBell />}
      </header>

      <aside
        className="sidebar"
        id="sidebar"
        ref={sidebar}
        // a link in the open drawer closes it, even the link to the page already showing
        onClick={(event) => navOpen && (event.target as Element).closest("a") && closeDrawer("content")}
      >
        <div className="sidebar-brand">
          <span className="brand-mark" aria-hidden="true" />
          <span className="brand-name">TaskFlow</span>
          {!isPhone && <NotificationBell />}
        </div>
        <nav className="sidebar-nav" aria-label="Main">
          {isAdmin && (
            <NavLink to="/home" title="Home">
              <LayoutDashboard size={18} aria-hidden="true" />
              <span className="nav-label">Home</span>
            </NavLink>
          )}
          {!isAdmin && (
            <NavLink to="/my-work" title="My work">
              <ListChecks size={18} aria-hidden="true" />
              <span className="nav-label">My work</span>
            </NavLink>
          )}
          <NavLink to="/projects" title="Projects">
            <FolderKanban size={18} aria-hidden="true" />
            <span className="nav-label">Projects</span>
          </NavLink>
          {isAdmin && (
            <NavLink to="/tasks" title="Tasks">
              <ListTodo size={18} aria-hidden="true" />
              <span className="nav-label">Tasks</span>
            </NavLink>
          )}
          {isAdmin && (
            <NavLink to="/people" title="People">
              <Users size={18} aria-hidden="true" />
              <span className="nav-label">People</span>
            </NavLink>
          )}
        </nav>

        {projects.length > 0 && (
          <nav className="sidebar-projects" aria-label={isAdmin ? "Latest projects" : "Your projects"}>
            <p className="sidebar-heading">{isAdmin ? "Latest projects" : "Your projects"}</p>
            {projects.slice(0, SIDEBAR_PROJECTS).map((p) => (
              <NavLink key={p.id} to={`/projects/${p.id}`} title={p.name}>
                {p.stats.overdue > 0 ? (
                  <AlertCircle size={14} className="project-alert" aria-hidden="true" />
                ) : (
                  <span className="project-dot" aria-hidden="true" />
                )}
                <span className="nav-label">{p.name}</span>
                {p.stats.overdue > 0 && (
                  <>
                    <span className="sidebar-count num" aria-hidden="true">
                      {p.stats.overdue}
                    </span>
                    <span className="sr-only">, {p.stats.overdue} overdue</span>
                  </>
                )}
              </NavLink>
            ))}
          </nav>
        )}

        <div className="sidebar-footer who">
          <Avatar name={me?.name ?? ""} />
          <div className="who-text">
            <span className="who-name">{me?.name}</span>
            <span className="who-role">{isAdmin ? "Admin" : me?.job_role}</span>
          </div>
          <button className="icon-button" onClick={signOut} aria-label="Sign out" title="Sign out">
            <LogOut size={18} />
          </button>
        </div>
      </aside>
      {navOpen && <div className="scrim" onClick={() => closeDrawer("toggle")} aria-hidden="true" />}

      <main className="page" id="content" ref={main} tabIndex={-1}>
        <Outlet />
      </main>
    </div>
  );
}
