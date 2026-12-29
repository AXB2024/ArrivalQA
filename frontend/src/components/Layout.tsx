import { useState } from "react";
import type { FormEvent } from "react";
import { NavLink, Outlet } from "react-router-dom";

import { useAuth, useUser } from "../auth/AuthContext";
import { can } from "../auth/permissions";
import type { Permission } from "../auth/permissions";
import { label } from "../lib/format";
import { Dialog } from "./Dialog";
import { Button, ErrorNotice, TextField } from "./ui";

const LINKS: { to: string; text: string; needs?: Permission }[] = [
  { to: "/overview", text: "Overview", needs: "view_fleet" },
  { to: "/incidents", text: "Incidents" },
  { to: "/map", text: "Failure map", needs: "view_fleet" },
  { to: "/trips", text: "Trips" },
  { to: "/regression", text: "Regression testing", needs: "view_fleet" },
  { to: "/report", text: "Report an incident", needs: "report_incidents" },
];

export function Layout() {
  const { status, logout } = useAuth();
  const user = useUser();
  const links = LINKS.filter(({ needs }) => !needs || can(user.role, needs));
  return (
    <div className="min-h-screen lg:grid lg:grid-cols-[13.5rem_1fr]">
      <a href="#content" className="sr-only focus:not-sr-only focus:absolute focus:z-10 focus:bg-surface focus:p-2">
        Skip to content
      </a>
      <div className="border-b border-line bg-surface lg:sticky lg:top-0 lg:flex lg:h-screen lg:flex-col lg:border-b-0 lg:border-r">
        <div className="flex items-center justify-between gap-3 px-4 pt-3 lg:block lg:py-5">
          <p className="font-semibold tracking-tight">Arrival QA</p>
          <button type="button" onClick={logout} className="text-sm text-accent underline lg:hidden">
            Log out
          </button>
        </div>
        <nav aria-label="Main" className="flex gap-1 overflow-x-auto px-2 py-2 lg:flex-1 lg:flex-col lg:py-0">
          {links.map(({ to, text }) => (
            <NavLink
              key={to}
              to={to}
              className={({ isActive }) =>
                `whitespace-nowrap rounded-md px-2.5 py-1.5 text-sm ${isActive ? "bg-accent-soft font-medium text-accent" : "hover:bg-canvas"}`
              }
            >
              {text}
            </NavLink>
          ))}
        </nav>
        <div className="hidden border-t border-line p-4 text-sm lg:block">
          <p className="truncate font-medium">{user.full_name}</p>
          <p className="text-muted">{label(user.role)}</p>
          <button type="button" onClick={logout} className="mt-2 text-accent underline">
            Log out
          </button>
        </div>
      </div>
      <main id="content" className="mx-auto w-full min-w-0 max-w-7xl p-4 lg:p-6">
        <Outlet />
      </main>
      {status.kind === "signed_in" && status.expired && <RenewSession email={user.email} />}
    </div>
  );
}

function RenewSession({ email }: { email: string }) {
  const { login, logout } = useAuth();
  const [password, setPassword] = useState("");
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await login(email, password);
    } catch (reason) {
      setError(reason);
      setBusy(false);
    }
  };

  return (
    <Dialog title="Your session expired">
      <form onSubmit={submit} className="space-y-3">
        <p className="text-sm text-muted">Enter your password to continue. Anything you typed on this page is kept.</p>
        <TextField label="Email" type="email" value={email} readOnly autoComplete="username" />
        <TextField label="Password" type="password" value={password} onChange={(e) => setPassword(e.target.value)} autoComplete="current-password" autoFocus required />
        {error !== null && <ErrorNotice error={error} />}
        <div className="flex justify-end gap-2">
          <Button onClick={logout}>Log out</Button>
          <Button type="submit" variant="primary" busy={busy}>
            Log in
          </Button>
        </div>
      </form>
    </Dialog>
  );
}
