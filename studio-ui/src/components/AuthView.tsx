import { useState } from "react";
import { Command, ShieldCheck } from "lucide-react";
import { loginAccount, recoverAccount, registerAccount, setStoredToken } from "../api";
import type { AuthUser } from "../types";

type AuthViewProps = {
  onAuthenticated: (user: AuthUser) => void;
};

type AuthMode = "login" | "register" | "recover";

export function AuthView({ onAuthenticated }: AuthViewProps) {
  const [mode, setMode] = useState<AuthMode>("login");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [displayName, setDisplayName] = useState("");
  const [loading, setLoading] = useState(false);
  const [statusMessage, setStatusMessage] = useState<string | null>(null);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  async function handleSubmit(event: React.FormEvent) {
    event.preventDefault();
    if (loading) return;
    setErrorMessage(null);
    setStatusMessage(null);
    setLoading(true);

    try {
      if (mode === "login") {
        const res = await loginAccount({ email, password });
        setStoredToken(res.access_token);
        onAuthenticated(res.user);
      } else if (mode === "register") {
        const res = await registerAccount({
          email,
          password,
          display_name: displayName.trim() || undefined,
        });
        if (res.access_token) {
          setStoredToken(res.access_token);
          onAuthenticated(res.user);
        } else {
          setStatusMessage(
            "Account created. Check your email to confirm your address before signing in."
          );
          setMode("login");
        }
      } else {
        const res = await recoverAccount(email);
        setStatusMessage(res.message);
      }
    } catch (err) {
      setErrorMessage(err instanceof Error ? err.message : "Authentication failed.");
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className="auth-shell">
      <div className="auth-card">
        <div className="auth-brand">
          <div className="brand-mark" aria-hidden="true">
            <Command size={18} />
          </div>
          <div>
            <h1 className="auth-title" translate="no">
              QORVEX Studio
            </h1>
            <p className="auth-sub">Controlled Beta · Multi-Provider AI & Document Workspace</p>
          </div>
        </div>

        <div className="auth-tabs" role="tablist" aria-label="Authentication mode">
          <button
            type="button"
            role="tab"
            aria-selected={mode === "login"}
            className={`auth-tab ${mode === "login" ? "active" : ""}`}
            onClick={() => {
              setMode("login");
              setErrorMessage(null);
            }}
          >
            Sign In
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={mode === "register"}
            className={`auth-tab ${mode === "register" ? "active" : ""}`}
            onClick={() => {
              setMode("register");
              setErrorMessage(null);
            }}
          >
            Register
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={mode === "recover"}
            className={`auth-tab ${mode === "recover" ? "active" : ""}`}
            onClick={() => {
              setMode("recover");
              setErrorMessage(null);
            }}
          >
            Recover
          </button>
        </div>

        <form className="auth-form" onSubmit={(e) => void handleSubmit(e)}>
          {mode === "register" && (
            <div className="field-group">
              <label htmlFor="auth-name">Display Name (optional)</label>
              <input
                id="auth-name"
                type="text"
                autoComplete="name"
                placeholder="Your name…"
                value={displayName}
                onChange={(e) => setDisplayName(e.target.value)}
              />
            </div>
          )}

          <div className="field-group">
            <label htmlFor="auth-email">Email</label>
            <input
              id="auth-email"
              type="email"
              required
              autoComplete="email"
              spellCheck={false}
              placeholder="name@example.com…"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
            />
          </div>

          {mode !== "recover" && (
            <div className="field-group">
              <label htmlFor="auth-password">Password</label>
              <input
                id="auth-password"
                type="password"
                required
                minLength={8}
                autoComplete={mode === "login" ? "current-password" : "new-password"}
                placeholder="Minimum 8 characters…"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
              />
            </div>
          )}

          {errorMessage && (
            <div className="notice-banner error" role="alert">
              <span>{errorMessage}</span>
            </div>
          )}

          {statusMessage && (
            <div className="notice-banner success" role="status">
              <span>{statusMessage}</span>
            </div>
          )}

          <button type="submit" className="send-btn auth-submit" disabled={loading}>
            {loading
              ? "Working…"
              : mode === "login"
                ? "Sign In"
                : mode === "register"
                  ? "Create Account"
                  : "Send Recovery Email"}
          </button>
        </form>

        <div className="auth-beta-note">
          <ShieldCheck size={15} aria-hidden="true" />
          <p>
            <strong>Beta & Privacy Notice:</strong> QORVEX is in controlled beta. AI outputs
            may contain errors. Conversations, documents, and memory are strictly isolated per
            authenticated user, and paid API spend is blocked by default.
          </p>
        </div>
      </div>
    </div>
  );
}
