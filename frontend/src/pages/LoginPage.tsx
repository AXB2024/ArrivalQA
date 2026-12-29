import { useState } from "react";
import type { FormEvent } from "react";

import { useAuth } from "../auth/AuthContext";
import { Button, ErrorNotice, Notice, TextField } from "../components/ui";

export function LoginPage({ notice }: { notice: string | null }) {
  const { login } = useAuth();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<unknown>(null);
  const [busy, setBusy] = useState(false);

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await login(email, password); // the router then shows the page that was asked for
    } catch (reason) {
      setError(reason);
      setBusy(false);
    }
  };

  return (
    <main className="mx-auto flex min-h-screen max-w-sm flex-col justify-center gap-5 p-6">
      <header>
        <h1 className="text-2xl font-semibold tracking-tight">Arrival QA</h1>
        <p className="mt-1 text-sm text-muted">Find, investigate and retest navigation arrivals that went wrong.</p>
      </header>
      {notice && <Notice>{notice}</Notice>}
      <form onSubmit={submit} className="space-y-4 rounded-lg border border-line bg-surface p-5">
        <TextField label="Email" type="email" value={email} onChange={(e) => setEmail(e.target.value)} autoComplete="username" required autoFocus />
        <TextField label="Password" type="password" value={password} onChange={(e) => setPassword(e.target.value)} autoComplete="current-password" required />
        {error !== null && <ErrorNotice error={error} />}
        <Button type="submit" variant="primary" busy={busy} className="w-full">
          {busy ? "Logging in…" : "Log in"}
        </Button>
      </form>
      <p className="text-xs text-muted">Independent portfolio project. Vehicle trips are simulated; map data © OpenStreetMap contributors.</p>
    </main>
  );
}
