import { useState, type FormEvent } from "react";
import {
  AlertTriangle,
  ArrowRight,
  CheckCircle2,
  Eye,
  EyeOff,
  Loader2,
  Moon,
  ShieldCheck,
  Sparkles,
  Sun,
} from "lucide-react";

import { loginAccount, registerAccount } from "../api/client";
import type { ThemeMode } from "../hooks/useTheme";
import type { UserProfile } from "../types/moa";

interface AuthPageProps {
  theme: ThemeMode;
  initialMode?: "login" | "register";
  onModeChange?: (mode: "login" | "register") => void;
  onToggleTheme: () => void;
  onAuthenticated: (user: UserProfile) => void;
}

export function AuthPage({
  theme,
  initialMode = "login",
  onModeChange,
  onToggleTheme,
  onAuthenticated,
}: AuthPageProps) {
  const [mode, setMode] = useState<"login" | "register">(initialMode);
  const [identifier, setIdentifier] = useState("");
  const [email, setEmail] = useState("");
  const [username, setUsername] = useState("");
  const [fullName, setFullName] = useState("");
  const [password, setPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const switchMode = (nextMode: "login" | "register") => {
    setMode(nextMode);
    setError(null);
    onModeChange?.(nextMode);
  };

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    if (isSubmitting) return;
    setError(null);

    if (mode === "login") {
      if (!identifier.trim() || !password) {
        setError("Please enter your email or username and password.");
        return;
      }
    } else {
      if (!email.trim() || !username.trim() || password.length < 8) {
        setError(
          "Email, username (min 3 chars), and password (min 8 chars) are required.",
        );
        return;
      }
    }

    setIsSubmitting(true);
    try {
      const session =
        mode === "login"
          ? await loginAccount({ identifier: identifier.trim(), password })
          : await registerAccount({
              email: email.trim(),
              username: username.trim(),
              password,
              full_name: fullName.trim() || undefined,
            });
      onAuthenticated(session.user);
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Authentication request failed.",
      );
    } finally {
      setIsSubmitting(false);
    }
  };

  return (
    <div className="auth-split-shell">
      {/* Left Full-Height Brand & Editorial Showcase Panel */}
      <aside className="auth-hero-panel" aria-label="MoA Platform Overview">
        <div className="auth-hero-top">
          <div className="brand-mark" style={{ color: "#ffffff" }}>
            <span className="brand-icon">
              <Sparkles size={16} />
            </span>
            <span>MoA Research</span>
          </div>
        </div>

        <div className="auth-hero-body">
          <div className="auth-hero-badge">
            <span>Multi-Model Mixture-of-Agents</span>
          </div>
          <h2 className="auth-hero-headline">
            Three independent models.{" "}
            <span style={{ color: "#fb923c" }}>
              One critically verified answer.
            </span>
          </h2>
          <p className="auth-hero-copy">
            Query three isolated AI panelists simultaneously, stream every
            original response in real time, and surface consensus,
            contradictions, and blind spots without majority bias.
          </p>

          <ul className="auth-hero-points">
            <li>
              <CheckCircle2 size={16} style={{ color: "#f97316", flexShrink: 0 }} />
              <span>Parallel execution across OpenAI, Anthropic, Gemini, DeepSeek &amp; Perplexity</span>
            </li>
            <li>
              <CheckCircle2 size={16} style={{ color: "#f97316", flexShrink: 0 }} />
              <span>Strict panelist isolation with real-time Server-Sent Events</span>
            </li>
            <li>
              <CheckCircle2 size={16} style={{ color: "#f97316", flexShrink: 0 }} />
              <span>Persistent SQLite workspaces scoped to your account</span>
            </li>
          </ul>
        </div>

        <div className="auth-hero-footer">
          <span>Mixture-of-Agents Research Engine · Local SQLite Persistence</span>
        </div>
      </aside>

      {/* Right Full-Page Clean Sign In / Sign Up Panel */}
      <main className="auth-form-panel" aria-label="Account Authentication">
        <div className="auth-form-topbar">
          <div className="auth-mobile-brand">
            <span className="brand-icon">
              <Sparkles size={15} />
            </span>
            <span style={{ fontWeight: 700, fontSize: "15px" }}>MoA Research</span>
          </div>

          <button
            type="button"
            className="btn btn-ghost"
            onClick={onToggleTheme}
            aria-label={`Switch to ${theme === "dark" ? "light" : "dark"} theme`}
            style={{ marginLeft: "auto" }}
          >
            {theme === "dark" ? <Sun size={15} /> : <Moon size={15} />}
            <span>{theme === "dark" ? "Light" : "Dark"}</span>
          </button>
        </div>

        <div className="auth-form-container">
          <div className="auth-form-box">
            <div className="auth-form-header">
              <h1>
                {mode === "login" ? "Welcome back" : "Create your account"}
              </h1>
              <p>
                {mode === "login"
                  ? "Sign in to continue to your AI research workspace."
                  : "Set up your account to start isolated multi-model investigations."}
              </p>
            </div>

            {error && (
              <div
                role="alert"
                style={{
                  marginBottom: "18px",
                  padding: "11px 13px",
                  borderRadius: "10px",
                  background: "var(--status-error-bg)",
                  border: "1px solid var(--status-error-border)",
                  color: "var(--status-error-text)",
                  fontSize: "13px",
                  display: "flex",
                  alignItems: "center",
                  gap: "8px",
                }}
              >
                <AlertTriangle size={15} style={{ flexShrink: 0 }} />
                <span>{error}</span>
              </div>
            )}

            <form
              onSubmit={handleSubmit}
              style={{ display: "flex", flexDirection: "column", gap: "15px" }}
            >
              {mode === "login" ? (
                <div className="auth-field-full">
                  <label htmlFor="auth-identifier">Email or username</label>
                  <input
                    id="auth-identifier"
                    type="text"
                    autoComplete="username"
                    placeholder="name@example.com or username"
                    value={identifier}
                    onChange={(e) => setIdentifier(e.target.value)}
                    disabled={isSubmitting}
                    required
                  />
                </div>
              ) : (
                <>
                  <div className="auth-field-full">
                    <label htmlFor="auth-email">Email address</label>
                    <input
                      id="auth-email"
                      type="email"
                      autoComplete="email"
                      placeholder="name@example.com"
                      value={email}
                      onChange={(e) => {
                        const val = e.target.value;
                        setEmail(val);
                        if (!username && val.includes("@")) {
                          const prefix = val
                            .split("@")[0]
                            .replace(/[^A-Za-z0-9_.@-]/g, "");
                          if (prefix.length >= 3) {
                            setUsername(prefix);
                          }
                        }
                      }}
                      disabled={isSubmitting}
                      required
                    />
                  </div>
                  <div className="auth-field-full">
                    <label htmlFor="auth-username">Username</label>
                    <input
                      id="auth-username"
                      type="text"
                      autoComplete="username"
                      placeholder="your_username"
                      value={username}
                      onChange={(e) => setUsername(e.target.value)}
                      disabled={isSubmitting}
                      minLength={3}
                      maxLength={64}
                      required
                    />
                  </div>
                  <div className="auth-field-full">
                    <label htmlFor="auth-fullname">Full name (optional)</label>
                    <input
                      id="auth-fullname"
                      type="text"
                      autoComplete="name"
                      placeholder="Ada Lovelace"
                      value={fullName}
                      onChange={(e) => setFullName(e.target.value)}
                      disabled={isSubmitting}
                    />
                  </div>
                </>
              )}

              <div className="auth-field-full">
                <label htmlFor="auth-password">Password</label>
                <div style={{ position: "relative" }}>
                  <input
                    id="auth-password"
                    type={showPassword ? "text" : "password"}
                    autoComplete={
                      mode === "login" ? "current-password" : "new-password"
                    }
                    placeholder={
                      mode === "login"
                        ? "Enter your password"
                        : "Minimum 8 characters"
                    }
                    value={password}
                    onChange={(e) => setPassword(e.target.value)}
                    disabled={isSubmitting}
                    minLength={mode === "register" ? 8 : 1}
                    required
                    style={{ paddingRight: "42px", width: "100%" }}
                  />
                  <button
                    type="button"
                    onClick={() => setShowPassword((s) => !s)}
                    aria-label={showPassword ? "Hide password" : "Show password"}
                    style={{
                      position: "absolute",
                      right: "10px",
                      top: "50%",
                      transform: "translateY(-50%)",
                      background: "transparent",
                      border: "none",
                      color: "var(--text-muted)",
                      cursor: "pointer",
                      padding: "4px",
                      display: "inline-flex",
                    }}
                  >
                    {showPassword ? <EyeOff size={17} /> : <Eye size={17} />}
                  </button>
                </div>
              </div>

              <button
                type="submit"
                className="btn btn-primary auth-submit-btn"
                disabled={isSubmitting}
              >
                {isSubmitting ? (
                  <>
                    <Loader2 size={16} className="spin" />
                    <span>
                      {mode === "login" ? "Signing in..." : "Creating account..."}
                    </span>
                  </>
                ) : (
                  <>
                    <span>
                      {mode === "login" ? "Continue" : "Create account"}
                    </span>
                    <ArrowRight size={16} />
                  </>
                )}
              </button>
            </form>

            <div className="auth-switch-row">
              {mode === "login" ? (
                <>
                  <span>Don&apos;t have an account?</span>
                  <button
                    type="button"
                    className="auth-link-btn"
                    onClick={() => switchMode("register")}
                  >
                    Sign up
                  </button>
                </>
              ) : (
                <>
                  <span>Already have an account?</span>
                  <button
                    type="button"
                    className="auth-link-btn"
                    onClick={() => switchMode("login")}
                  >
                    Log in
                  </button>
                </>
              )}
            </div>
          </div>
        </div>

        <footer className="auth-form-footer">
          <ShieldCheck size={14} style={{ color: "var(--accent-primary)" }} />
          <span>
            Credentials stored in SQLite with salted PBKDF2-HMAC-SHA256 &amp; HttpOnly sessions
          </span>
        </footer>
      </main>
    </div>
  );
}
