import { type FormEvent, type ReactNode, useEffect, useState } from "react";
import { ApiError, api, setAccessToken, type SignedInUser } from "./api";

type Status = "loading" | "anonymous" | "required" | "failed";

export function AuthGate({ children }: {
  children: (user: SignedInUser | null, signOut: () => void) => ReactNode;
}) {
  const [status, setStatus] = useState<Status>("loading");
  const [attempt, setAttempt] = useState(0);
  const [user, setUser] = useState<SignedInUser | null>(null);
  const [mode, setMode] = useState<"login" | "register">("login");
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let disposed = false;
    api.me().then(
      (current) => { if (!disposed) setUser(current); },
      (failure: unknown) => {
        if (disposed) return;
        if (failure instanceof ApiError && failure.status === 401) {
          setStatus("required");
        } else if (failure instanceof ApiError && failure.problem.code === "auth_disabled") {
          setStatus("anonymous");
        } else {
          setStatus("failed");
        }
      },
    );
    return () => { disposed = true; };
  }, [attempt]);

  useEffect(() => {
    const expired = () => {
      setUser(null);
      setStatus("required");
      setMode("login");
      setError("Your session expired. Sign in again.");
    };
    window.addEventListener("codebasebrain:session-expired", expired);
    return () => window.removeEventListener("codebasebrain:session-expired", expired);
  }, []);

  function signOut() {
    setAccessToken(null);
    setUser(null);
    setMode("login");
    setError(null);
    setStatus("required");
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (pending) return;
    const fields = new FormData(event.currentTarget);
    setPending(true);
    setError(null);
    try {
      const session = await api.authenticate(
        mode, String(fields.get("username")).trim(), String(fields.get("password")),
      );
      setAccessToken(session.access_token);
      setUser(session.user);
    } catch (failure) {
      setError(failure instanceof ApiError ? failure.message : "Could not reach the API.");
    } finally {
      setPending(false);
    }
  }

  if (user || status === "anonymous") return children(user, signOut);

  const inputClass = "mt-1 w-full rounded-md border border-slate-700 bg-slate-950 px-3 py-2";
  return (
    <main className="grid min-h-screen place-items-center bg-slate-950 p-4 text-slate-100">
      <section className="w-full max-w-sm rounded-xl border border-slate-800 bg-slate-900 p-6">
        <h1 className="text-xl font-semibold">CodebaseBrain</h1>
        {status === "loading" && <p role="status" className="mt-4 text-sm">Connecting…</p>}
        {status === "failed" && (
          <div className="mt-4 space-y-3 text-sm">
            <p role="alert">Could not connect to the API.</p>
            <button className="underline" onClick={() => { setStatus("loading"); setAttempt(attempt + 1); }}>
              Retry connection
            </button>
          </div>
        )}
        {status === "required" && (
          <form className="mt-4 space-y-4 text-sm" onSubmit={submit}>
            <h2 className="text-sm font-medium text-slate-300">{mode === "register" ? "Create a local account" : "Sign in to your workspace"}</h2>
            <label className="block">Username
              <input name="username" autoComplete="username" autoCapitalize="none" spellCheck={false} className={inputClass} required maxLength={80} />
            </label>
            <label className="block">Password
              <input key={mode} name="password" type="password" required maxLength={128}
                minLength={mode === "register" ? 8 : undefined}
                autoComplete={mode === "register" ? "new-password" : "current-password"} className={inputClass} />
            </label>
            {error && <p role="alert" className="text-rose-300">{error}</p>}
            <button type="submit" disabled={pending}
              className="w-full rounded-md bg-indigo-600 px-3 py-2 font-medium hover:bg-indigo-500 disabled:opacity-50">
              {mode === "register" ? "Create account" : "Sign in"}
            </button>
            {pending && <p role="status" className="text-slate-400">{mode === "register" ? "Creating account…" : "Signing in…"}</p>}
            <button type="button" disabled={pending} className="text-indigo-300 underline" onClick={() => {
              setMode(mode === "login" ? "register" : "login");
              setError(null);
            }}>
              {mode === "login" ? "Register an account" : "Use an existing account"}
            </button>
          </form>
        )}
      </section>
    </main>
  );
}
